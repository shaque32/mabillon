"""Cloud AI by per-case opt-in: the cloud stance labeler, its fallback and the per-case choice.

No network: the API is a stand-in client and the local model a scripted fake.
"""

from __future__ import annotations

import html
import json
import os
import re
import ssl
import stat
import sys
import types
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

import pytest

from core.audit import stance as stance_mod
from core.audit._llm_json import CloudPaused, ModelUnavailable
from core.casework import cases
from core.casework import cloud as cloud_policy
from core.contracts import EvidenceCandidate, ProvenanceTier, SourceRef
from core.llm import cloud
from core.llm.runtime import ModelOutput
from core.report.html import labelled_by
from tests.fake_model import make_assumption

SHA = "ab" * 32
SUPPORTS = '{"stance": "supports", "quote": "garage", "rationale": "Says so."}'
KEY = "sk-ant-test-0123456789abcdef"


# ---------------------------------------------------------------- stand-ins


@dataclass
class _Out:
    raw_text: str


@dataclass
class FakeLocal:
    replies: list[str]
    name: str = "fake-14b"
    sha256: str = SHA
    prompts: list[str] = field(default_factory=list)

    def generate_json(self, prompt, schema, params=None):  # noqa: ANN001, ANN201
        self.prompts.append(prompt)
        return _Out(self.replies.pop(0))


@dataclass
class FakeCloud:
    """Answers like core.llm.cloud.ClaudeModel: text, or a CloudError."""

    replies: list[object]
    name: str = "claude-opus-5-6"
    sha256: str = "api:claude-opus-5-6"
    where: str = "cloud"
    params: cloud.CloudParams = field(
        default_factory=lambda: cloud.CloudParams("claude-opus-5-6", "medium")
    )
    prompts: list[str] = field(default_factory=list)

    def request(self, prompt, schema):  # noqa: ANN001, ANN201
        return {"model": self.name, "messages": [{"role": "user", "content": prompt}]}

    def generate_json(self, prompt, schema, params=None):  # noqa: ANN001, ANN201
        self.prompts.append(prompt)
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return _Out(str(reply))


class _Obj:
    def __init__(self, **kw: object) -> None:
        self.__dict__.update(kw)


class FakeClient:
    def __init__(self, reply: object) -> None:
        self.messages = self
        self.reply = reply
        self.requests: list[dict] = []

    def create(self, **kw: object) -> object:
        self.requests.append(kw)
        if isinstance(self.reply, Exception):
            raise self.reply
        return self.reply


def _resp(text: str = SUPPORTS, stop: str = "end_turn", model: str = "claude-opus-5-6") -> object:
    usage = _Obj(input_tokens=100, output_tokens=20)
    content = [_Obj(type="text", text=text)]
    return _Obj(model=model, stop_reason=stop, content=content, usage=usage)


@pytest.fixture(autouse=True)
def probe_passed(monkeypatch):  # noqa: ANN001, ANN201
    """These tests cover what happens once a model passes the signed stance test; the gate
    itself, and the shipped list, are tested on their own."""
    version = cloud_policy._stance_prompt_version()
    monkeypatch.setattr(
        cloud, "PROBE_PASSED", frozenset({(cloud.DEFAULT_MODEL, cloud.DEFAULT_EFFORT, version)})
    )


@pytest.fixture
def fake_context(monkeypatch):  # noqa: ANN001, ANN201
    ctx = types.ModuleType("core.audit.context")
    ctx.render_for = lambda conn, rid, names=None: f">> CONTEXT FOR {rid}"
    monkeypatch.setitem(sys.modules, "core.audit.context", ctx)


def _cand(rid: str = "msg:7") -> EvidenceCandidate:
    return EvidenceCandidate(
        record_id=rid,
        ref=SourceRef(source_id="s", locator="l"),
        text="meet me at the garage",
        tier=ProvenanceTier.OBSERVED,
        retrieval_score=1.0,
    )


def _cloud_run(lab):  # noqa: ANN001, ANN202
    (run,) = lab.model_runs  # a cloud case has one stance run: labels never mix models
    assert run.model_sha256.startswith("api:")
    return run


# ---------------------------------------------------------------- config and key


def test_config_reads_the_key_from_the_environment_first(tmp_path, monkeypatch):
    p = tmp_path / "cloud.json"
    p.write_text(json.dumps({"api_key": "sk-ant-file", "effort": "high"}))
    monkeypatch.setenv(cloud.KEY_ENV, "sk-ant-env")
    cfg = cloud.load_config(p)
    assert cfg.api_key == "sk-ant-env" and cfg.effort == "high"
    assert cfg.model == "claude-opus-5-6" and cfg.base_url == "https://api.anthropic.com"
    assert "sk-ant" not in repr(cfg)


@pytest.mark.parametrize(
    "raw",
    [
        {},
        {"api_key": "k", "effort": "turbo"},
        {"api_key": "k", "base_url": "http://x"},
        {"api_key": "k", "base_url": "https://proxy.example.com"},
    ],
)
def test_bad_or_missing_config_is_refused(tmp_path, monkeypatch, raw):
    monkeypatch.delenv(cloud.KEY_ENV, raising=False)
    p = tmp_path / "cloud.json"
    p.write_text(json.dumps(raw))
    with pytest.raises(cloud.CloudConfigError):
        cloud.load_config(p)


def _encrypted_case(tmp_path: Path, name: str = "a") -> Path:
    from core import encryption

    dbp = tmp_path / name / "case.db"
    dbp.parent.mkdir()
    encryption.create_key(dbp, "correct horse battery staple")
    return dbp


def test_an_encrypted_case_keeps_the_key_sealed_under_the_case_key(tmp_path, monkeypatch):
    from core import encryption

    monkeypatch.delenv(cloud.KEY_ENV, raising=False)
    plain = tmp_path / "cloud.json"
    dbp = _encrypted_case(tmp_path)
    where = cloud.save_key(KEY, plain, case_db=dbp)
    assert where == dbp.with_suffix(".cloud-key") and not plain.exists()
    assert KEY.encode() not in where.read_bytes()
    assert stat.S_IMODE(os.stat(where).st_mode) == 0o600 or os.name == "nt"
    assert cloud.load_config(plain, case_db=dbp).api_key == KEY
    encryption.forget_all()  # Mabillon stopped: every case is locked
    with pytest.raises(cloud.CloudConfigError, match="cannot be read"):
        cloud.load_config(plain, case_db=dbp)


def test_a_plain_case_and_the_environment_keep_their_old_behaviour(tmp_path, monkeypatch):
    monkeypatch.delenv(cloud.KEY_ENV, raising=False)
    plain = tmp_path / "cloud.json"
    (tmp_path / "p").mkdir()
    plain_case = tmp_path / "p" / "case.db"
    assert cloud.save_key(KEY, plain, case_db=plain_case) == plain
    assert cloud.load_config(plain, case_db=plain_case).api_key == KEY
    dbp = _encrypted_case(tmp_path)
    assert cloud.load_config(plain, case_db=dbp).api_key == KEY  # none sealed: the file's
    cloud.save_key("sk-ant-sealed-0123456789", plain, case_db=dbp)
    assert cloud.load_config(plain, case_db=dbp).api_key == "sk-ant-sealed-0123456789"
    monkeypatch.setenv(cloud.KEY_ENV, "sk-ant-env-0123456789abcdef")
    assert cloud.load_config(plain, case_db=dbp).api_key == "sk-ant-env-0123456789abcdef"
    with pytest.raises(cloud.CloudConfigError, match="is the one in use"):
        cloud.save_key(KEY, plain, case_db=dbp)


def test_a_sealed_key_from_another_case_is_refused(tmp_path, monkeypatch):
    monkeypatch.delenv(cloud.KEY_ENV, raising=False)
    a, b = _encrypted_case(tmp_path, "a"), _encrypted_case(tmp_path, "b")
    cloud.save_key(KEY, tmp_path / "cloud.json", case_db=a)
    a.with_suffix(".cloud-key").replace(b.with_suffix(".cloud-key"))
    with pytest.raises(cloud.CloudConfigError, match="does not belong"):
        cloud.load_config(tmp_path / "cloud.json", case_db=b)


@pytest.mark.parametrize("field", ["nonce", "sealed"])
def test_a_damaged_sealed_key_reads_as_a_config_error(tmp_path, monkeypatch, field):
    monkeypatch.delenv(cloud.KEY_ENV, raising=False)
    dbp = _encrypted_case(tmp_path)
    where = cloud.save_key(KEY, tmp_path / "cloud.json", case_db=dbp)
    data = json.loads(where.read_text(encoding="utf-8"))
    data[field] = "not base64!"
    where.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(cloud.CloudConfigError, match="altered"):
        cloud.load_config(tmp_path / "cloud.json", case_db=dbp)


def test_saved_key_is_readable_by_its_owner_only(tmp_path, monkeypatch):
    monkeypatch.delenv(cloud.KEY_ENV, raising=False)
    p = cloud.save_key(KEY, tmp_path / "cloud.json")
    assert cloud.load_config(p).api_key == KEY
    if os.name != "nt":
        assert stat.S_IMODE(p.stat().st_mode) == 0o600


# ---------------------------------------------------------------- the API model


def _model(reply: object) -> tuple[cloud.ClaudeModel, FakeClient]:
    client = FakeClient(reply)
    return cloud.ClaudeModel(cloud.CloudConfig(api_key=KEY), client=client), client


def test_cloud_model_answers_and_sends_the_schema_without_length_limits():
    model, client = _model(_resp())
    out = model.generate_json("p", stance_mod.STANCE_SCHEMA)
    assert isinstance(out, ModelOutput) and out.parsed["stance"] == "supports"
    sent = client.requests[0]
    assert sent["model"] == "claude-opus-5-6"
    assert sent["output_config"]["effort"] == "medium"
    assert "maxLength" not in json.dumps(sent["output_config"]["format"]["schema"])
    assert model.sha256 == "api:claude-opus-5-6" and model.params.as_record()["where"] == "cloud"


def test_an_api_error_is_a_sticky_cloud_error():
    model, _ = _model(ConnectionError("no network"))
    with pytest.raises(cloud.CloudError) as err:
        model.generate_json("p", stance_mod.STANCE_SCHEMA)
    assert err.value.sticky


@pytest.mark.parametrize("served", ["another-model", None])
def test_an_answer_from_any_other_model_pauses_the_run(served):
    # claude-opus-5-6 is a pinned snapshot (Anthropic's models overview), and the API names the
    # model that answered; anything else is never taken as a label.
    model, _ = _model(_resp(model=served))
    with pytest.raises(cloud.CloudError) as err:
        model.generate_json("p", stance_mod.STANCE_SCHEMA)
    assert err.value.sticky and repr(served) in err.value.reason


@pytest.mark.parametrize("stop", ["refusal", "max_tokens", "schema_enforcement_failed"])
def test_a_refusal_or_cut_off_answer_falls_back_for_that_call_only(stop):
    model, _ = _model(_resp("", stop))
    with pytest.raises(cloud.CloudError) as err:
        model.generate_json("p", stance_mod.STANCE_SCHEMA)
    assert not err.value.sticky


def test_the_api_address_is_pinned_whatever_the_environment_says(monkeypatch):
    pytest.importorskip("anthropic")
    monkeypatch.setenv("ANTHROPIC_BASE_URL", "https://elsewhere.example")
    model = cloud.ClaudeModel(cloud.CloudConfig(api_key=KEY))
    client = model._get_client()  # builds the client; makes no call
    assert str(client.base_url).startswith("https://api.anthropic.com")


# ---------------------------------------------------------------- the labeler: no mixed labels


def test_cloud_labels_and_the_item_names_the_cloud_run(case_db, fake_context):
    up, local = FakeCloud([SUPPORTS]), FakeLocal([])
    lab = stance_mod.create(case_db, model=local, cloud_model=up)
    run = _cloud_run(lab)
    label = lab.label(make_assumption("They met at the garage."), _cand())
    assert label.model_run_id == run.id and not local.prompts
    assert ">> CONTEXT FOR msg:7" in up.prompts[0]


def test_a_sticky_failure_pauses_the_run_and_never_asks_the_local_model(case_db, fake_context):
    up = FakeCloud([cloud.CloudError("ConnectionError: down", sticky=True)])
    local = FakeLocal([SUPPORTS])
    lab = stance_mod.create(case_db, model=local, cloud_model=up)
    with pytest.raises(CloudPaused, match="stopped answering"):
        lab.label(make_assumption("They met at the garage."), _cand())
    assert not local.prompts
    assert isinstance(CloudPaused("x"), ModelUnavailable)  # the pipeline stops, never drops


def test_a_refusal_drops_that_label_and_the_next_call_stays_on_the_cloud(case_db, fake_context):
    up = FakeCloud([cloud.CloudError("declined", sticky=False), SUPPORTS])
    local = FakeLocal([SUPPORTS])
    lab = stance_mod.create(case_db, model=local, cloud_model=up)
    run = _cloud_run(lab)
    a = make_assumption("They met at the garage.")
    first = lab.try_label(a, _cand("msg:1"))
    assert first.label is None and first.call.outcome.value == "error"
    assert lab.label(a, _cand("msg:2")).model_run_id == run.id
    assert not local.prompts


def test_a_cloud_label_whose_quote_fails_is_dropped_not_relabeled(
    case_db, fake_context, monkeypatch
):
    from core import pipeline

    made_up = '{"stance": "supports", "quote": "at the warehouse", "rationale": "Says so."}'
    local = FakeLocal([SUPPORTS])
    lab = stance_mod.create(case_db, model=local, cloud_model=FakeCloud([made_up]))
    monkeypatch.setattr(
        pipeline.invariants, "record_text", lambda conn, rid: "meet me at the garage"
    )
    run = pipeline._Run.__new__(pipeline._Run)
    run.conn, run.result = case_db, pipeline.RunResult("run:test", False)
    run.c = types.SimpleNamespace(labeler=lab, verify_quote=lambda q, text: q in text)
    run.flush_calls = lambda quote_failed=frozenset(): None
    assert run._label(make_assumption("They met at the garage."), _cand()) is None
    assert run.result.dropped_labels == 1 and not local.prompts


def test_a_cloud_model_reads_the_cloud_prompt_and_the_local_model_keeps_its_own(
    case_db, fake_context
):
    # Arsh's "Opus only" (2026-10-19): v1.2 for a cloud model, v1.1 for the local 14B.
    from core.audit._llm_json import load_prompt, prompt_version

    local_v = prompt_version(load_prompt(stance_mod.PROMPT_FILE))
    cloud_v = prompt_version(load_prompt(stance_mod.CLOUD_PROMPT_FILE))
    assert local_v != cloud_v
    lab = stance_mod.create(case_db, cloud_model=FakeCloud([SUPPORTS]))
    assert lab.prompt_version == _cloud_run(lab).prompt_version == cloud_v
    assert stance_mod.create(case_db, model=FakeLocal([])).prompt_version == local_v
    # The cloud benchmarks pass a cloud model as the labeler's model: it reads the cloud prompt.
    assert stance_mod.create(case_db, model=FakeCloud([])).prompt_version == cloud_v
    assert stance_mod.prompt_file(None) == stance_mod.PROMPT_FILE
    # The gate checks the version a cloud case would send.
    assert cloud_policy._stance_prompt_version() == cloud_v


def test_a_cloud_case_needs_no_local_stance_model(case_db, fake_context, monkeypatch):
    monkeypatch.setenv("BAKER_MODEL_CONFIG", "/nonexistent/model.json")
    lab = stance_mod.create(case_db, cloud_model=FakeCloud([SUPPORTS]))
    run = _cloud_run(lab)
    assert lab.label(make_assumption("They met at the garage."), _cand()).model_run_id == run.id


def test_every_request_is_in_the_audit_log_before_it_is_sent(case_db, fake_context):
    from core.audit._local_model import SENT_ACTION
    from core.review.audit_log import verify_chain

    up = FakeCloud([SUPPORTS, cloud.CloudError("ConnectionError: down", sticky=True)])
    lab = stance_mod.create(case_db, cloud_model=up)
    a = make_assumption("They met at the garage.")
    lab.label(a, _cand("msg:1"))
    with pytest.raises(CloudPaused):
        lab.label(a, _cand("msg:2"))  # a request that got no answer was still sent
    rows = case_db.execute(
        "SELECT actor, payload_json FROM audit_log WHERE action = ? ORDER BY seq", (SENT_ACTION,)
    ).fetchall()
    assert len(rows) == 2 and verify_chain(case_db)
    sent = [json.loads(p)["request"]["messages"][0]["content"] for _, p in rows]
    assert sent == up.prompts and all(actor == "system" for actor, _ in rows)
    assert KEY not in json.dumps([p for _, p in rows])


def test_without_cloud_the_labeler_is_the_local_model_alone(case_db, fake_context):
    local = FakeLocal([SUPPORTS])
    lab = stance_mod.create(case_db, model=local)
    (run,) = lab.model_runs
    assert lab.label(make_assumption("They met at the garage."), _cand()).model_run_id == run.id
    assert not case_db.execute("SELECT 1 FROM audit_log WHERE action = 'cloud.sent'").fetchall()


def test_a_rules_only_redecide_keeps_the_cloud_decision_for_the_report():
    src = (Path(__file__).resolve().parents[1] / "core" / "review" / "redecide.py").read_text(
        encoding="utf-8"
    )
    assert 'cfg["cloud"] = src["config"]["cloud"]' in src


def test_the_report_shows_who_attested_and_the_words_they_agreed_to(tmp_path):
    from core.report.html import render_report
    from eval import run_pipeline as rp

    conn = rp.build_case("case01", tmp_path / "case01.db")
    cloud_policy.set_cloud(conn, "expert:Ana", allowed=True, csam=False)
    page = render_report(conn)
    assert "expert:Ana" in page and "set_cloud" in page
    assert "excerpts of its evidence to be sent to Anthropic for AI processing" in page
    assert "zero data retention in writing" in page and "informed consent" in page
    assert "or someone presented as a minor" in page


def test_a_cloud_estimate_runs_every_call_at_the_cloud_speed():
    from core.casework import jobs

    local_only = jobs.estimate_seconds(20, 40.0)
    on_cloud = jobs.estimate_seconds(20, 40.0, jobs.CLOUD_SECONDS_PER_CALL)
    assert on_cloud == 20 * jobs.CALLS_PER_CLAIM * jobs.CLOUD_SECONDS_PER_CALL < local_only


def test_a_stalled_cloud_request_gives_up_in_minutes():
    assert cloud.REQUEST_TIMEOUT_SECONDS * (cloud.MAX_RETRIES + 1) <= 6 * 60


# ---------------------------------------------------------------- the case's choice


def _key() -> cloud.CloudConfig:
    return cloud.CloudConfig(api_key=KEY)


def _no_key() -> cloud.CloudConfig:
    raise cloud.CloudConfigError("no Anthropic key")


@pytest.mark.parametrize(
    ("entries", "load", "use"),
    [
        ([], _key, False),  # never attested
        ([{"allowed": True, "csam": False}], _key, True),
        ([{"allowed": True, "csam": True}], _key, False),  # CSAM wins over the attestation
        ([{"allowed": True, "csam": False}], _no_key, False),  # no key: local
        ([{"allowed": True, "csam": False}, {"allowed": False, "csam": False}], _key, False),
    ],
)
def test_cloud_is_used_only_when_attested_not_csam_and_keyed(case_db, entries, load, use):
    for e in entries:
        cloud_policy.set_cloud(case_db, "expert:Ana", **e)
    choice = cloud_policy.choose(case_db, load)
    assert choice.use is use
    assert choice.why.startswith("Cloud model" if use else "Local model")


def _shipped_probe_passed() -> frozenset[tuple[str, str, str]]:
    # The fixture patches PROBE_PASSED, so read the shipped value from the source:
    # `PROBE_PASSED: ... = frozenset({...})` with a literal set inside.
    import ast

    tree = ast.parse(Path(cloud.__file__).read_text(encoding="utf-8"))
    (node,) = [
        n
        for n in tree.body
        if isinstance(n, ast.AnnAssign) and getattr(n.target, "id", None) == "PROBE_PASSED"
    ]
    assert isinstance(node.value, ast.Call) and getattr(node.value.func, "id", "") == "frozenset"
    return frozenset(ast.literal_eval(node.value.args[0]) if node.value.args else ())


def test_only_opus_at_medium_with_the_cloud_prompt_has_passed_the_signed_stance_test():
    # Each entry is signed by Arsh. A change to the cloud prompt changes its version, which drops
    # them and fails here, until the new prompt passes again and Arsh signs new entries.
    version = cloud_policy._stance_prompt_version()
    assert version == "sha256:2863d8dbf66960f6"
    assert _shipped_probe_passed() == {
        (model, cloud.DEFAULT_EFFORT, version) for model in ("claude-opus-5-5", "claude-opus-5-6")
    }


@pytest.mark.parametrize(
    ("name", "right", "new_sets"),
    [
        ("2026-10-15-opus-5-5", 10, (("new-24", 22), ("new-26", 26))),
        ("2026-12-31-opus-5-6", 11, (("new-56", 56),)),
    ],
)
def test_each_entry_s_committed_answers_meet_the_signed_bars(name, right, new_sets):
    # The per-item answers behind each entry (core/llm/cloud.py names the file): the signed set
    # as it is in the repo now, and the new sets with no wrong "contradicts".
    import hashlib

    root = Path(__file__).resolve().parents[1]
    results = root / f"eval/probe/results/{name}-medium-stance-v1-2.jsonl"
    rows = [json.loads(line) for line in results.read_text(encoding="utf-8").splitlines()]
    signed = [r for r in rows if r["set"] == "signed"]
    probe = (root / "eval/gold/probe/probe.jsonl").read_bytes()
    assert {r["set_sha256"] for r in signed} == {hashlib.sha256(probe).hexdigest()[:16]}
    gated = [r for r in signed if r["scored"]]
    assert len(gated) == 95
    supports = [r for r in gated if r["gold"] == "supports"]
    said = [r for r in gated if r["first"] == "contradicts"]
    assert sum(r["first"] == "supports" for r in supports) == len(supports) == 33
    assert sum(r["gold"] == "contradicts" for r in said) == len(said) == right
    assert not [r for r in gated if r["gold"] == "contradicts" and r["first"] == "supports"]
    for new_set, n in new_sets:
        new = [r for r in rows if r["set"] == new_set and r["scored"]]
        assert len(new) == n
        assert not [r for r in new if r["first"] == "contradicts" and r["gold"] != "contradicts"]
        assert not [r for r in new if r["gold"] == "contradicts" and r["first"] == "supports"]


def test_the_shipped_entry_lets_an_attested_case_use_opus_at_medium(case_db, monkeypatch):
    monkeypatch.setattr(cloud, "PROBE_PASSED", _shipped_probe_passed())
    cloud_policy.set_cloud(case_db, "expert:Ana", allowed=True, csam=False)
    assert cloud_policy.choose(case_db, _key).use
    high = cloud.CloudConfig(api_key=KEY, effort="high")
    assert not cloud_policy.choose(case_db, lambda: high).use


def test_a_case_on_a_model_that_has_not_passed_the_signed_test_waits(case_db, monkeypatch):
    monkeypatch.setattr(cloud, "PROBE_PASSED", frozenset())
    cloud_policy.set_cloud(case_db, "expert:Ana", allowed=True, csam=False)
    choice = cloud_policy.choose(case_db, _key)
    assert not choice.use
    assert "has not passed Mabillon's signed stance test" in choice.why
    where = cases.where_ai_runs(case_db, choice)
    assert not where.ok and where.text.startswith("Fast is chosen, but it cannot run: ")
    assert where.text.endswith("the cloud stance prompt. Fix that, or choose on this computer.")
    assert "local model" not in where.text.lower()  # the case waits; nothing labels it


def test_a_pass_on_another_stance_prompt_does_not_count(case_db, monkeypatch):
    old = (cloud.DEFAULT_MODEL, cloud.DEFAULT_EFFORT, "sha256:old")
    monkeypatch.setattr(cloud, "PROBE_PASSED", frozenset({old}))
    cloud_policy.set_cloud(case_db, "expert:Ana", allowed=True, csam=False)
    assert not cloud_policy.choose(case_db, _key).use


def test_a_pass_at_another_effort_does_not_count(case_db):
    cloud_policy.set_cloud(case_db, "expert:Ana", allowed=True, csam=False)
    low = cloud.CloudConfig(api_key=KEY, effort="low")
    choice = cloud_policy.choose(case_db, lambda: low)
    assert not choice.use and "low effort" in choice.why


def test_a_client_that_cannot_be_built_pauses_rather_than_drops(monkeypatch):
    def broken(**kw):  # noqa: ANN003, ANN202
        raise ValueError("bad proxy URL")

    stub = types.SimpleNamespace(Anthropic=broken, DefaultHttpxClient=lambda **kw: None)
    monkeypatch.setitem(sys.modules, "anthropic", stub)
    monkeypatch.setattr(cloud, "tls_context", ssl.create_default_context)  # not this PC's store
    model = cloud.ClaudeModel(cloud.CloudConfig(api_key=KEY))
    with pytest.raises(
        cloud.CloudError, match=r"could not be set up \(ValueError: bad proxy"
    ) as err:
        model.prepare()
    assert err.value.sticky


def _log(conn, actor: str, payload: dict) -> None:  # noqa: ANN001
    from core.review import audit_log

    audit_log.append(conn, datetime(2026, 10, 15, tzinfo=UTC), actor, "set_cloud", payload)


def test_a_bare_allowed_flag_without_the_attestation_is_not_cloud(case_db):
    _log(case_db, "expert:Ana", {"allowed": True, "csam": False})  # no attestation text
    assert not cloud_policy.choose(case_db, _key).use
    _log(case_db, "system", {"allowed": True, "csam": False,
                             "attestation": cloud_policy.ATTESTATION})  # fmt: skip
    assert not cloud_policy.choose(case_db, _key).use  # only an expert attests


def test_the_choice_is_logged_under_the_expert_and_nowhere_readable(case_db):
    at = datetime(2026, 10, 15, tzinfo=UTC)
    entry = cloud_policy.set_cloud(
        case_db, "expert:Ana", allowed=True, csam=False, clock=lambda: at
    )
    assert entry == {"allowed": True, "csam": False, "chosen": True, "attested_by": "expert:Ana",
                     "attested_at": "2026-10-15T00:00:00Z"}  # fmt: skip
    choice = cloud_policy.choose(case_db, _key)
    assert "attested by Ana on 2026-10-15" in choice.why
    entry = cloud_policy.set_cloud(case_db, "expert:Ana", allowed=True, csam=True)
    assert entry == {"allowed": False, "csam": True, "chosen": True}
    rows = case_db.execute("SELECT actor, action, payload_json FROM audit_log").fetchall()
    assert [(a, b) for a, b, _ in rows] == [("expert:Ana", "set_cloud")] * 2
    assert json.loads(rows[0][2])["attestation"] == cloud_policy.ATTESTATION
    assert json.loads(rows[1][2])["csam"] is True


def test_only_a_named_expert_sets_the_choice(case_db):
    from core.review.actions import ReviewError

    with pytest.raises(ReviewError):
        cloud_policy.set_cloud(case_db, "system", allowed=True, csam=False)


# The attestation #254 shipped (approved 2026-11-10 07:27Z), before its sentence on minors.
_BEFORE_MINORS = (
    "This case's protective order (or the court's or the government's written consent) allows "
    "excerpts of its evidence to be sent to Anthropic for AI processing. The Anthropic key used "
    "for it belongs to an organization with zero data retention in writing. My client has given "
    "informed consent."
)


def test_any_sexual_case_involving_a_minor_stays_local_with_the_words_ticked(case_db):
    """The stay-local box covers enticement, sextortion and trafficking as well as CSAM, and an
    officer presented as a minor; a provider must report all of them to NCMEC (18 U.S.C. 2258A).
    The texts are pinned to what Arsh signed (2026-11-10 19:12Z) so they cannot drift."""
    assert cloud_policy.ATTESTATION == (
        f"{_BEFORE_MINORS} This case does not concern sexual material or conduct involving a "
        "minor, or someone presented as a minor."
    )
    for words in ("someone presented as a minor", "child sexual abuse material", "enticement",
                  "sextortion", "trafficking"):  # fmt: skip
        assert words in cloud_policy.CSAM_NOTE
    entry = cloud_policy.set_cloud(case_db, "expert:Ana", allowed=False, csam=True)
    assert entry == {"allowed": False, "csam": True, "chosen": True}
    choice = cloud_policy.choose(case_db, _key)
    assert not choice.use
    assert choice.why == ("Local model: the case is marked as concerning sexual material or "
                          "conduct involving a minor, so it never uses cloud AI.")  # fmt: skip
    (payload,) = [json.loads(p) for (p,) in case_db.execute("SELECT payload_json FROM audit_log")]
    assert payload["csam_note"] == cloud_policy.CSAM_NOTE  # the words the expert ticked


def test_a_case_marked_under_the_earlier_box_still_stays_local(case_db):
    earlier = "This case may contain child sexual abuse material."
    _log(case_db, "expert:Ana", {"allowed": False, "csam": True, "csam_note": earlier})
    assert cloud_policy.case_cloud(case_db) == {"allowed": False, "csam": True, "chosen": True}
    assert not cloud_policy.choose(case_db, _key).use


def test_a_case_attested_before_the_sentence_on_minors_must_choose_again(case_db):
    _log(case_db, "expert:Ana",
         {"allowed": True, "csam": False, "attestation": _BEFORE_MINORS})  # fmt: skip
    assert cloud_policy.case_cloud(case_db) == {"allowed": False, "csam": False, "chosen": False}
    assert not cloud_policy.chosen(case_db)
    assert not cloud_policy.choose(case_db, _key).use


# ---------------------------------------------------------------- what the expert reads


def test_each_item_says_which_model_labeled_it(case_db, fake_context):
    up = stance_mod.create(case_db, model=FakeLocal([]), cloud_model=FakeCloud([]))
    down = stance_mod.create(case_db, model=FakeLocal([]))
    case_db.execute("PRAGMA foreign_keys = OFF")
    for m in (*up.model_runs, *down.model_runs):
        case_db.execute(
            "INSERT INTO model_runs (id, pipeline_run_id, purpose, model_name, model_sha256,"
            " prompt_version, prompt_sha256, params_json, seed, started_at_utc)"
            " VALUES (?, 'run:x', 'stance', ?, ?, 'v', 's', '{}', NULL, '2026-10-15T00:00:00Z')",
            (m.id, m.model_name, m.model_sha256),
        )
    cloud_run, (local_run,) = _cloud_run(up), down.model_runs
    assert labelled_by(case_db, cloud_run.id) == "Labeled by claude-opus-5-6 (cloud)"
    assert labelled_by(case_db, local_run.id) == "Labeled by fake-14b (local)"


def test_only_the_cloud_file_in_core_imports_a_network_client():
    root = Path(__file__).resolve().parents[1] / "core"
    users = [
        p.relative_to(root).as_posix()
        for p in root.rglob("*.py")
        if "import anthropic" in p.read_text(encoding="utf-8")
    ]
    assert users == ["llm/cloud.py"]


# ---------------------------------------------------------------- the setup screen


def _screen(tmp_path: Path, monkeypatch):  # noqa: ANN001, ANN202
    from ui.app import App, Request

    monkeypatch.delenv(cloud.KEY_ENV, raising=False)
    host = {"host": "127.0.0.1:8765"}
    app = App(home=tmp_path / "cases", port=8765, model_check=None,
              cloud_config=tmp_path / "cloud.json")  # fmt: skip

    def get(path: str, **query: str):  # noqa: ANN202
        return app.handle(Request("GET", path, query, dict(host)))

    def post(path: str, **form: str):  # noqa: ANN202
        form.setdefault("token", app.token)
        return app.handle(Request("POST", path, {}, dict(host), form))

    post("/expert", name="Test Expert")
    post("/case/new", name="Cloud case")
    return app, get, post


def test_the_setup_page_attests_per_case_and_keeps_the_key_local(tmp_path, monkeypatch):
    app, get, post = _screen(tmp_path, monkeypatch)
    page = get("/setup", open="model").text
    assert "Where should this case's AI run?" in html.unescape(page)
    assert "Step 2 of 5: choose where the AI runs" in page and "On this computer" in page
    # no key is saved, so the field for one stands open
    assert re.search(r"<h2><label for='aikey'>AI key</label></h2>.*id='aikey'", page, re.S)

    for wrong in ("not a key", "sk-ant-short", "sk-ant-with a space in it"):
        post("/cloud/case", mode="fast", allowed="1", api_key=wrong)
        assert not (tmp_path / "cloud.json").exists() and _cloud_entry(app) == {}
        assert wrong not in get("/setup", open="model").text  # a key is never shown, right or not
    post("/cloud/case", mode="fast", allowed="1", api_key=KEY)
    assert cloud.load_config(tmp_path / "cloud.json").api_key == KEY
    page = get("/setup", open="model").text
    assert KEY not in page and "<b>Saved on this computer</b>" in page
    assert "Not encrypted. Every case without a key of its own uses it." in page

    assert "cloud" not in app.case.settings  # kept in the case database, not case.json
    page = get("/setup").text
    assert "In the cloud: Claude, by Anthropic" in page and "Fast: Opus</a>" in page

    post("/cloud/case", mode="local", csam="1")
    page = get("/setup").text
    assert "On this computer</span>" in page
    assert "Offline" not in page  # CLAUDE.md: never describe Mabillon as offline


def test_a_key_saved_with_the_statement_makes_the_statement_anew(tmp_path, monkeypatch):
    """The statement says whose the key is, so another key is another statement, dated then; the
    same choice sent again is not, and keeps the day it was made."""
    app, get, post = _screen(tmp_path, monkeypatch)
    post("/cloud/case", mode="fast", allowed="1", api_key=KEY)
    first = _cloud_entry(app)["attested_at"]
    post("/cloud/case", mode="fast", allowed="1")
    assert _cloud_entry(app)["attested_at"] == first and _stated(app) == 1
    assert app.flash == ("No change: this case uses Claude Opus 5.6, in the cloud.", False)
    post("/cloud/case", mode="fast", allowed="1", api_key=KEY + "-another")
    assert _cloud_entry(app)["attested_at"] > first and _stated(app) == 2
    # without the statement a key is not saved either
    post("/cloud/case", mode="fast", api_key=KEY + "-third")
    assert cloud.load_config(tmp_path / "cloud.json").api_key == KEY + "-another"
    assert _stated(app) == 2


def _stated(app) -> int:  # noqa: ANN001
    """How many times the choice was recorded in the case's audit log."""
    from core.db import connect

    conn = connect(app.case.db)
    try:
        return conn.execute(
            "SELECT COUNT(*) FROM audit_log WHERE action = ?", (cloud_policy.ACTION,)
        ).fetchone()[0]
    finally:
        conn.close()


def _cloud_entry(app) -> dict:  # noqa: ANN001
    from core.db import connect

    conn = connect(app.case.db)
    try:
        return cloud_policy.case_cloud(conn)
    finally:
        conn.close()


def _choice(page: str) -> str:
    """The choice of where the case's AI runs: the two places, the statement and the box about a
    minor. The card holds forms of its own (the key's Remove, the model check), so the choice's
    fields sit outside their form and name it; each must, or the browser would not send it."""
    box = page.split("id='cloud'", 1)[1]
    fields, form = box.split("<form id='cloud-choice' ", 1)
    assert form.startswith('method="post" action="/cloud/case"')
    assert re.search(r"<button type='submit'[^>]*>Save( and go (back )?to step \d)?</button>",
                     form.split("</form>", 1)[0])  # fmt: skip
    for name in ("mode", "allowed", "csam", "api_key"):
        tags = re.findall(rf"<input [^>]*name='{name}'[^>]*>", fields)
        assert tags and all("form='cloud-choice'" in t for t in tags), name
    assert len(re.findall(r"<input [^>]*name='mode'", fields)) == 2
    # the statement and the box are whole and in view: neither sits in a fold
    for words in (cloud_policy.ATTESTATION, cloud_policy.CSAM_NOTE):
        before = fields.split(html.escape(words), 1)[0]
        assert before.count("<details") == before.count("</details>")
    # what the card folds (how the times were worked out, another key) is not part of the choice
    return re.sub(r"<details\b.*?</details>", "", fields, flags=re.S)


def test_a_new_case_has_no_choice_made_and_nothing_is_pre_ticked(tmp_path, monkeypatch):
    app, get, post = _screen(tmp_path, monkeypatch)
    form = _choice(get("/setup", open="model").text)
    # neither side, nor the attestation, is chosen for the expert; the model starts on the
    # recommended one
    ticked = re.findall(r"<input[^>]* checked[^>]*>", form)
    assert len(ticked) == 1 and "name='model' value='claude-opus-5-6'" in ticked[0]
    assert cloud_policy.ATTESTATION in html.unescape(form)
    assert _cloud_entry(app) == {}


def test_fast_needs_the_attestation_ticked_and_never_takes_a_csam_case(tmp_path, monkeypatch):
    app, get, post = _screen(tmp_path, monkeypatch)
    post("/cloud/case", allowed="1")  # no side chosen
    post("/cloud/case", mode="fast")  # Fast without the expert's statement
    post("/cloud/case", mode="fast", allowed="1", csam="1")
    assert _cloud_entry(app) == {}  # nothing was saved
    post("/cloud/case", mode="fast", allowed="1")
    assert _cloud_entry(app)["allowed"] is True
    # it stands ticked for the examiner who made it, with the name and the day
    form = _choice(get("/setup", open="model").text)
    assert "name='allowed' value='1' checked form='cloud-choice'>" in form
    assert re.search(r"<small>Stated by Test Expert, [A-Z][a-z]{2} \d+, \d{4}</small>", form)
    # and unticked for anyone else, who states it anew or leaves it
    post("/expert", name="Another Expert")
    form = _choice(get("/setup", open="model").text)
    assert "name='allowed' value='1' form='cloud-choice'>" in form
    assert "<small>Stated by Test Expert, " in form
    post("/cloud/case", mode="fast")
    assert _cloud_entry(app)["attested_by"] == "expert:Test Expert"
    post("/cloud/case", mode="fast", allowed="1")
    assert _cloud_entry(app)["attested_by"] == "expert:Another Expert"
    post("/cloud/case", mode="local")
    entry = _cloud_entry(app)
    assert entry["chosen"] is True and entry["allowed"] is False
    # withdrawn, it is not ticked again for anybody
    form = _choice(get("/setup", open="model").text)
    assert "name='allowed' value='1' form='cloud-choice'>" in form and "Stated by" not in form


def test_the_setup_box_keeps_any_sexual_case_involving_a_minor_on_this_computer(
    tmp_path, monkeypatch
):
    app, get, post = _screen(tmp_path, monkeypatch)
    form = html.unescape(_choice(get("/setup", open="model").text))
    said = form.split("<h2>Your statement, needed for the cloud</h2>", 1)[1]
    assert said.split("<span>", 1)[1].startswith(f"{cloud_policy.ATTESTATION}</span></label>")
    assert (
        f"{cloud_policy.CSAM_NOTE} This case then runs only on this computer. If unsure, tick it."
        in form
    )
    # asked before the places it closes
    assert form.index(cloud_policy.CSAM_NOTE) < form.index("name='mode'")
    post("/cloud/case", mode="fast", allowed="1", csam="1")
    assert _cloud_entry(app) == {}  # refused, nothing saved
    assert app.flash is not None and app.flash[1] is True
    assert f"a case that concerns {cloud_policy.MINOR_CONTENT} never uses cloud AI" in app.flash[0]
    for mode in ({}, {"mode": "local"}):  # the box alone says it: no place needs picking
        post("/cloud/case", csam="1", **mode)
        assert _cloud_entry(app)["csam"] is True and _cloud_entry(app)["allowed"] is False
    assert _stated(app) == 1
    page = get("/setup", open="model").text
    assert "This case stays on this computer." in page
    post("/cloud/case", mode="local")
    post("/cloud/case", mode="local", csam="1")
    assert app.flash == (
        "Saved: this case concerns sexual material or conduct involving a minor, so from "
        "now on every model step runs on this computer.",
        False,
    )


def test_the_fast_explanation_names_what_each_step_sends(tmp_path, monkeypatch):
    """The setup page says what Fast sends before the examiner chooses it, as the signed prompts
    fill it (docs/SECURITY_PRIVACY.md section 5). A prompt that gains a field fails here, so the
    explanation is read again."""
    from core.audit import assumption_filler, review
    from core.claims import extract

    assert extract.PLACEHOLDERS == {"paragraph"}  # claim proposal
    assert assumption_filler.PLACEHOLDERS == {"claim", "paragraph", "templates", "channels"}
    assert stance_mod.PLACEHOLDERS == {"assumption", "record", "context", "claim"}
    assert review.PLACEHOLDERS == {"assumption", "quote", "context"}
    explained = cloud_policy.FAST_EXPLAINED
    for words in ("each paragraph of the government's document on its own",
                  "the earlier sentences or table rows it cites", "the claim and its paragraph",
                  "the assumption being tested", "one record and the messages around it",
                  "the names of the case's apps", "its member list"):  # fmt: skip
        assert words in explained
    assert "Never your files" not in explained  # the document's paragraphs are sent
    app, get, post = _screen(tmp_path, monkeypatch)
    page = html.unescape(get("/setup", open="model").text)
    means = page.split("<h2>What the cloud means for this case</h2>", 1)[1].split("</dl>", 1)[0]
    # each part stands under what it answers; read one after the other they are the signed text
    assert " ".join(re.findall(r"<dd>(.*?)</dd>", means)) == explained
    # and before the cloud is picked, its own card says what is sent
    card = page.split("value='fast'", 1)[1].split("</label>", 1)[0]
    assert "Anthropic the document's paragraphs and excerpts of the phone records" in card


def test_claims_and_the_audit_wait_for_the_choice(tmp_path, monkeypatch):
    from core.casework import cases
    from core.db import connect

    app, get, post = _screen(tmp_path, monkeypatch)
    post("/claims/propose", next="/setup")
    assert app.jobs.current is None  # nothing proposed on a model nobody chose
    assert app.flash and "choose where the ai runs" in app.flash[0].lower()
    conn = connect(app.case.db)
    try:
        todo = [r.text for r in cases.readiness(app.case, conn) if not r.ok]
    finally:
        conn.close()
    assert any("Choose where the AI runs" in t for t in todo)


def test_fast_chosen_without_a_key_waits_rather_than_running_locally(tmp_path, monkeypatch):
    from core.casework import cases
    from core.db import connect

    app, get, post = _screen(tmp_path, monkeypatch)
    post("/cloud/case", mode="fast", allowed="1")  # no key on this computer
    conn = connect(app.case.db)
    try:
        choice = app._cloud_choice(conn)
        where = cases.where_ai_runs(conn, choice)
    finally:
        conn.close()
    assert not choice.use and not where.ok and "Fast is chosen, but it cannot run" in where.text
    post("/claims/propose", next="/setup")
    assert app.jobs.current is None


def test_a_case_attested_under_the_old_text_must_choose_again(tmp_path):
    from eval import run_pipeline as rp

    conn = rp.build_case("case01", tmp_path / "case01.db")
    from core.casework.cases import _logged

    old = "This case's protective order allows its evidence to be sent to a cloud AI service."
    _logged(conn, datetime.now(UTC), "expert:Ana", cloud_policy.ACTION,
            {"allowed": True, "csam": False, "attestation": old})  # fmt: skip
    assert cloud_policy.case_cloud(conn) == {"allowed": False, "csam": False, "chosen": False}
    assert not cloud_policy.chosen(conn)


def test_a_key_from_the_environment_is_not_silently_replaced(tmp_path, monkeypatch):
    app, get, post = _screen(tmp_path, monkeypatch)
    monkeypatch.setenv(cloud.KEY_ENV, "sk-ant-env-0123456789abcdef")
    step = get("/setup", open="model").text.split("<main", 1)[1]
    assert f"comes from <span class='mono'>{cloud.KEY_ENV}</span>" in step
    post("/cloud/key", api_key=KEY)
    assert not (tmp_path / "cloud.json").exists()
    with pytest.raises(cloud.CloudConfigError):
        cloud.save_key(KEY, tmp_path / "cloud.json")


def test_the_cli_audit_applies_the_case_choice():
    src = (Path(__file__).resolve().parents[1] / "cli" / "main.py").read_text(encoding="utf-8")
    assert "cloud=choice" in src and "cloud_policy.choose(conn, load)" in src
    assert "except CloudPaused" in src  # a cloud failure pauses with the expert's choices


def test_a_real_audit_pauses_on_a_cloud_failure_with_every_request_logged(tmp_path):
    """Synthetic case01 through the real pipeline: the run stops as failed with the reason, no
    claim after the failure is labeled by anything else, and the log holds every request."""
    from core import pipeline
    from core.audit._local_model import SENT_ACTION
    from core.contracts import GoldClaim
    from core.review.audit_log import verify_chain
    from eval import run_pipeline as rp
    from eval.run_eval import load_jsonl

    conn = rp.build_case("case01", tmp_path / "case01.db")
    gold = load_jsonl(rp.gold_path("case01"), GoldClaim)
    comps = rp.model_free_components(conn, rp.assumption_sheet("case01"), gold)
    unrelated = '{"stance": "unrelated", "quote": "", "rationale": "No."}'
    up = FakeCloud([unrelated] * 40 + [cloud.CloudError("ConnectionError: down", sticky=True)])
    comps.labeler = stance_mod.create(conn, cloud_model=up)
    comps.model_runs = (
        *[m for m in comps.model_runs if m.purpose != "stance"],
        *comps.labeler.model_runs,
    )
    with pytest.raises(CloudPaused):
        pipeline.run_audit(conn, comps)
    status, note = conn.execute("SELECT status, note FROM pipeline_runs").fetchone()
    assert status == "failed" and "stopped answering" in note
    sent = conn.execute("SELECT COUNT(*) FROM audit_log WHERE action = ?", (SENT_ACTION,))
    assert sent.fetchone()[0] == len(up.prompts) == 41 and verify_chain(conn)


class _Quoter:
    """Answers "supports" quoting the first three words of the record, like any model would."""

    def __init__(self, base: object) -> None:
        self.base = base

    def __getattr__(self, name: str) -> object:
        return getattr(self.base, name)

    def generate_json(self, prompt, schema, params=None):  # noqa: ANN001, ANN201
        record = prompt.split("[RECORD START]\n", 1)[1].split("\n[RECORD END]", 1)[0]
        quote = " ".join(record.split()[:3])
        self.base.prompts.append(prompt)
        return _Out(json.dumps({"stance": "supports", "quote": quote, "rationale": self.why}))


def test_an_item_relabeled_by_another_model_names_the_model_of_the_latest_run(tmp_path):
    from core import pipeline
    from core.contracts import GoldClaim
    from eval import run_pipeline as rp
    from eval.run_eval import load_jsonl

    conn = rp.build_case("case01", tmp_path / "case01.db")
    gold = load_jsonl(rp.gold_path("case01"), GoldClaim)
    claims = [g.claim_id for g in gold][:3]

    def audit(labeler) -> None:  # noqa: ANN001
        comps = rp.model_free_components(conn, rp.assumption_sheet("case01"), gold)
        comps.labeler = labeler
        comps.model_runs = (
            *[m for m in comps.model_runs if m.purpose != "stance"],
            *labeler.model_runs,
        )
        pipeline.run_audit(conn, comps, claim_ids=claims)

    local = _Quoter(FakeLocal([]))
    local.why = "local"
    audit(stance_mod.create(conn, model=local))
    up = _Quoter(FakeCloud([]))
    up.why = "cloud"
    cloud_lab = stance_mod.create(conn, cloud_model=up)
    audit(cloud_lab)
    rows = conn.execute("SELECT model_run_id, rationale FROM evidence_items").fetchall()
    # the model's own rationale, after any note code puts in front of it (subject_label)
    notes = (stance_mod.NEAR_MISS, stance_mod.NOT_THE_MESSAGE_SUPPORT, stance_mod.NOT_THE_MESSAGE)
    seen = set()
    for run_id, why in rows:
        for note in notes:
            why = why.removeprefix(note)
        seen.add((run_id, why))
    assert rows and seen == {(_cloud_run(cloud_lab).id, "cloud")}


class _Misquoter(_Quoter):
    """Answers "supports" with a quote that is not in the record."""

    def generate_json(self, prompt, schema, params=None):  # noqa: ANN001, ANN201
        self.base.prompts.append(prompt)
        bad = {"stance": "supports", "quote": "words nobody wrote", "rationale": "x"}
        return _Out(json.dumps(bad))


def test_a_cloud_answer_that_failed_its_quote_check_is_asked_again(tmp_path):
    from core import pipeline
    from core.contracts import GoldClaim
    from eval import run_pipeline as rp
    from eval.run_eval import load_jsonl

    conn = rp.build_case("case01", tmp_path / "case01.db")
    gold = load_jsonl(rp.gold_path("case01"), GoldClaim)
    claims = [g.claim_id for g in gold][:3]

    def audit(labeler) -> None:  # noqa: ANN001
        comps = rp.model_free_components(conn, rp.assumption_sheet("case01"), gold)
        comps.labeler = labeler
        comps.model_runs = (
            *[m for m in comps.model_runs if m.purpose != "stance"],
            *labeler.model_runs,
        )
        pipeline.run_audit(conn, comps, claim_ids=claims)

    bad = _Misquoter(FakeCloud([]))
    audit(stance_mod.create(conn, cloud_model=bad))
    assert bad.base.prompts
    assert not conn.execute("SELECT 1 FROM evidence_items").fetchone()
    good = _Quoter(FakeCloud([]))
    good.why = "second try"
    audit(stance_mod.create(conn, cloud_model=good))
    assert len(good.base.prompts) == len(bad.base.prompts)  # asked again, nothing reused
    assert conn.execute("SELECT 1 FROM evidence_items").fetchone()


def test_nothing_is_logged_as_sent_when_the_client_cannot_be_built(case_db, monkeypatch):
    from core.audit._local_model import SENT_ACTION, SentLog

    monkeypatch.setitem(sys.modules, "anthropic", None)  # the cloud extra is not installed
    model = cloud.ClaudeModel(cloud.CloudConfig(api_key=KEY))
    with pytest.raises(cloud.CloudError, match="not installed"):
        SentLog(model, case_db).generate_json("p", {"type": "object"})
    sent = case_db.execute("SELECT 1 FROM audit_log WHERE action = ?", (SENT_ACTION,))
    assert sent.fetchone() is None


def test_a_retryable_failure_is_sent_again_and_every_send_is_logged(case_db):
    from core.audit._local_model import SENT_ACTION, SentLog

    down = cloud.CloudError("APIConnectionError: reset", sticky=True, retryable=True)
    up = FakeCloud([down, down, SUPPORTS])
    waits: list[float] = []
    log = SentLog(up, case_db, sleep=waits.append)
    assert log.generate_json("the prompt", {"type": "object"}).raw_text == SUPPORTS
    attempts = [
        json.loads(p)["attempt"]
        for (p,) in case_db.execute(
            "SELECT payload_json FROM audit_log WHERE action = ? ORDER BY seq", (SENT_ACTION,)
        )
    ]
    assert attempts == [1, 2, 3] and len(up.prompts) == 3 and waits == [2.0, 4.0]
    up = FakeCloud([down, down, down])
    with pytest.raises(cloud.CloudError):  # the third failure ends the retries
        SentLog(up, case_db, sleep=waits.append).generate_json("p", {"type": "object"})
    assert len(up.prompts) == 3


def test_a_request_that_cannot_be_logged_is_not_sent(case_db):
    from core.audit._local_model import SentLog

    up = FakeCloud([SUPPORTS])
    case_db.execute("BEGIN")  # an open write transaction: the log entry cannot be written
    with pytest.raises(CloudPaused, match="was not sent"):
        SentLog(up, case_db).generate_json("p", {"type": "object"})
    assert not up.prompts


@pytest.mark.parametrize(
    ("status", "name", "retry"),
    [
        (429, "RateLimitError", True),
        (529, "OverloadedError", True),
        (408, "X", True),
        (401, "AuthenticationError", False),
        (400, "BadRequestError", False),
        (None, "APIConnectionError", True),
        (None, "APITimeoutError", True),
        (None, "ValueError", False),
    ],  # fmt: skip
)
def test_which_failures_are_retried(status, name, retry):
    err = type(name, (Exception,), {"status_code": status})()
    assert cloud.is_retryable(err) is retry


def test_the_sdk_does_not_retry_unlogged():
    model, _ = _model(_resp())
    model._client = None
    pytest.importorskip("anthropic")
    assert model._get_client().max_retries == 0


def test_the_pill_stays_on_while_a_cloud_audit_runs_after_the_key_goes(tmp_path, monkeypatch):
    from core.casework import jobs

    app, get, post = _screen(tmp_path, monkeypatch)
    post("/cloud/key", api_key=KEY)
    post("/cloud/case", mode="fast", allowed="1")
    job = jobs.Job("audit", app.case.db)
    job.cloud = True
    app.jobs.current = job  # a cloud audit started with the key in place
    (tmp_path / "cloud.json").unlink()  # then the key file goes
    assert "Fast: Opus</a>" in get("/setup").text
    job.end("done", "finished")
    assert "On this computer</span>" in get("/setup").text


# ---------------------------------------------------------------- every job on the case's model


ACCEPT = '{"decision": "accept", "reason": "Plainly says so."}'


def _review_item(n: int, assumption_id: str) -> object:
    from core.contracts import EvidenceItem, EvidenceStatus, Stance

    return EvidenceItem(
        id=f"ev:{n}",
        assumption_id=assumption_id,
        record_id=f"msg:{n}",
        ref=SourceRef(source_id="s", locator="l"),
        stance=Stance.SUPPORTS,
        quote="meet me at the garage",
        quote_verified=True,
        rationale="",
        tier=ProvenanceTier.OBSERVED,
        status=EvidenceStatus.OPEN,
        model_run_id="r",
    )


def test_every_model_job_opens_its_run_on_the_cloud_model(case_db, fake_context):
    """CLAUDE.md: every model job runs on the case's model. No local model is handed in, so a
    job that fell back to it would fail to load one."""
    from core.audit import assumption_filler, review, testability
    from core.claims import extract

    filler = assumption_filler.create(case_db, cloud_model=FakeCloud([]))
    jobs_on_cloud = [
        stance_mod.create(case_db, cloud_model=FakeCloud([])),
        review.create(case_db, cloud_model=FakeCloud([])),
        filler,
        extract.create(case_db, cloud_model=FakeCloud([])),
        testability.create(case_db, filler, None, 3, cloud_model=FakeCloud([])),
    ]
    runs = [r for job in jobs_on_cloud for r in job.model_runs]
    assert {r.purpose for r in runs} == {"stance", "review", "assumptions", "claims", "testability"}
    assert {(r.model_name, r.model_sha256) for r in runs} == {
        ("claude-opus-5-6", "api:claude-opus-5-6")
    }


def test_the_ai_reviewer_on_the_cloud_logs_each_request_and_pauses_when_it_stops(case_db):
    from core.audit import review
    from core.audit._local_model import SENT_ACTION
    from core.contracts import EvidenceStatus

    case_db.execute("PRAGMA foreign_keys = OFF")
    up = FakeCloud([ACCEPT, cloud.CloudError("ConnectionError: down", sticky=True)])
    rev = review.create(case_db, cloud_model=up)
    assert rev.reviewer == "ai:claude-opus-5-6"
    a = make_assumption("The sender asked to meet at the garage.")
    assert rev.review(a, _review_item(1, a.id), ">> line").status is EvidenceStatus.AI_ACCEPTED
    with pytest.raises(CloudPaused):
        rev.review(a, _review_item(2, a.id), ">> line")
    sent = case_db.execute("SELECT COUNT(*) FROM audit_log WHERE action = ?", (SENT_ACTION,))
    assert sent.fetchone()[0] == len(up.prompts) == 2


def test_a_sticky_cloud_failure_pauses_assumption_filling(tmp_path):
    from core.audit import assumption_filler
    from core.audit._local_model import SENT_ACTION
    from core.audit.assumptions import TEMPLATES
    from core.contracts import Claim, ClaimStatus, ClaimType
    from eval import run_pipeline as rp

    conn = rp.build_case("case01", tmp_path / "case01.db")
    claim = Claim(
        id="X",
        paragraph_id="para:1",
        text="PETROV texted REYES on March 3 to meet at the garage.",
        claim_type=ClaimType.COMMUNICATION,
        status=ClaimStatus.ACCEPTED,
    )
    up = FakeCloud([cloud.CloudError("ConnectionError: down", sticky=True)])
    filler = assumption_filler.create(conn, cloud_model=up)
    with pytest.raises(CloudPaused):
        filler(claim, list(TEMPLATES.values()))
    sent = conn.execute("SELECT COUNT(*) FROM audit_log WHERE action = ?", (SENT_ACTION,))
    assert sent.fetchone()[0] == len(up.prompts) == 1


def test_a_cloud_case_builds_every_model_part_on_the_cloud_model(tmp_path, monkeypatch):
    from core import pipeline
    from eval import run_pipeline as rp

    conn = rp.build_case("case01", tmp_path / "case01.db")
    monkeypatch.setattr(cloud, "ClaudeModel", lambda cfg: FakeCloud([]))
    choice = cloud_policy.CloudChoice(True, "allowed", cloud.CloudConfig(api_key=KEY))
    comps = pipeline.real_components(conn, ai_review=True, cloud=choice)
    by_job = {r.purpose: r.model_sha256 for r in comps.model_runs}
    assert {"stance", "assumptions", "review"} <= set(by_job)
    assert set(by_job.values()) == {"api:claude-opus-5-6"}


def test_a_cloud_choice_without_its_settings_never_falls_back_to_the_local_model(tmp_path):
    from core import pipeline
    from eval import run_pipeline as rp

    conn = rp.build_case("case01", tmp_path / "case01.db")
    choice = cloud_policy.CloudChoice(True, "allowed", None)
    with pytest.raises(pipeline.ComponentsMissing):
        pipeline.real_components(conn, ai_review=True, cloud=choice)


def test_the_cli_proposes_claims_on_the_case_model():
    src = (Path(__file__).resolve().parents[1] / "cli" / "main.py").read_text(encoding="utf-8")
    assert "extract.create(conn, cloud=choice.config)" in src


def test_the_cloud_choice_and_key_cannot_change_while_claims_are_proposed(tmp_path, monkeypatch):
    """A running claim proposal keeps the model it started on, so withdrawing cloud permission
    or marking the case CSAM mid-proposal must wait for it, as it does for an audit."""
    from core.casework import jobs

    app, get, post = _screen(tmp_path, monkeypatch)
    post("/cloud/key", api_key=KEY)
    post("/cloud/case", mode="fast", allowed="1")
    job = jobs.Job("propose", app.case.db)
    app.jobs.current = job  # a cloud proposal is running
    post("/cloud/case", mode="local", csam="1")
    post("/cloud/key/remove")
    entry = _cloud_entry(app)
    assert entry["allowed"] is True and entry["csam"] is False  # nothing changed mid-proposal
    assert cloud.load_config(tmp_path / "cloud.json").api_key == KEY
    page = get("/setup", open="model").text
    box = page.split("id='cloud'", 1)[1].split("</section>", 1)[0]
    assert "You can change this when Claude is done." in box
    assert "<form" not in box  # no Save, no Remove, no model check
    fields = re.findall(r"<input [^>]*>", box)
    assert len(fields) >= 5 and all(" disabled" in f for f in fields)
    job.end("done", "finished")
    post("/cloud/case", mode="local", csam="1")
    assert _cloud_entry(app)["csam"] is True


class _ApiError(Exception):
    """Stands in for an Anthropic SDK error: a class name and an HTTP status, as the SDK's have."""

    def __init__(self, msg: str, status: int | None = None) -> None:
        super().__init__(msg)
        self.status_code = status


def _named(name: str, msg: str, status: int | None = None) -> Exception:
    return type(name, (_ApiError,), {})(msg, status)


@pytest.mark.parametrize(
    ("err", "words"),
    [
        (_named("AuthenticationError", "invalid x-api-key", 401), "did not accept the cloud key"),
        (_named("PermissionDeniedError", "no access", 403), "refused this key"),
        (
            _named("BadRequestError", "You have reached your specified API usage limits", 400),
            "reached its spending limit",
        ),
        (_named("BadRequestError", "Your credit balance is too low", 400), "spending limit"),
        (_named("RateLimitError", "rate_limit_error", 429), "limiting how fast"),
        (_named("InternalServerError", "overloaded", 529), "busy or down"),
        (_named("APIConnectionError", "Connection error."), "could not reach Anthropic"),
        (_named("APITimeoutError", "Request timed out."), "could not reach Anthropic"),
    ],
)
def test_a_failed_call_reads_in_plain_words_without_the_api_body(err, words, monkeypatch):
    monkeypatch.delenv(cloud.KEY_ENV, raising=False)
    monkeypatch.delenv("BAKER_ANTHROPIC_API_KEY", raising=False)
    plain = cloud.plain_failure(err)
    assert words in plain
    assert str(err) not in plain  # a known failure's body never reaches the screen
    assert plain.endswith(
        f"({type(err).__name__}"
        + (f", HTTP {err.status_code})" if err.status_code is not None else ")")
    )


def test_a_pause_shows_the_plain_reason(case_db, fake_context):
    err = cloud.CloudError(
        "AuthenticationError: Error code: 401 - {'type': 'error'}",
        sticky=True,
        plain=cloud.plain_failure(_named("AuthenticationError", "bad key", 401)),
    )
    lab = stance_mod.create(case_db, model=FakeLocal([]), cloud_model=FakeCloud([err]))
    with pytest.raises(CloudPaused) as caught:
        lab.label(make_assumption("They met at the garage."), _cand())
    msg = str(caught.value)
    assert "did not accept the cloud key" in msg and "Error code" not in msg


def test_no_key_names_no_variable_or_file(tmp_path, monkeypatch):
    monkeypatch.delenv(cloud.KEY_ENV, raising=False)
    monkeypatch.delenv("BAKER_ANTHROPIC_API_KEY", raising=False)
    with pytest.raises(cloud.CloudConfigError) as caught:
        cloud.load_config(tmp_path / "cloud.json")
    msg = str(caught.value)
    assert msg.startswith(cloud.NO_KEY)
    assert cloud.KEY_ENV not in msg and "cloud.json" not in msg and "api_key" not in msg


def test_a_key_saved_for_every_case_replaces_the_one_sealed_in_this_case(tmp_path, monkeypatch):
    monkeypatch.delenv(cloud.KEY_ENV, raising=False)
    plain = tmp_path / "cloud.json"
    dbp = _encrypted_case(tmp_path)
    sealed = cloud.save_key("sk-ant-sealed-0123456789", plain, case_db=dbp)
    assert sealed.exists()
    assert cloud.save_key(KEY, plain, case_db=dbp, every_case=True) == plain
    assert not sealed.exists()
    assert cloud.load_config(plain, case_db=dbp).api_key == KEY
    assert cloud.load_config(plain, case_db=_encrypted_case(tmp_path, "b")).api_key == KEY


def test_a_stale_temporary_file_never_lends_the_key_its_mode(tmp_path, monkeypatch):
    monkeypatch.delenv(cloud.KEY_ENV, raising=False)
    path = tmp_path / "cloud.json"
    stale = tmp_path / ".cloud.json.tmp"
    stale.write_text("{}")
    os.chmod(stale, 0o644)  # left by a crash, readable by everyone
    cloud.save_key(KEY, path)
    assert cloud.load_config(path).api_key == KEY
    if os.name != "nt":
        assert stat.S_IMODE(path.stat().st_mode) == 0o600


def test_an_unknown_failure_keeps_the_apis_message_with_any_key_blanked(monkeypatch):
    err = _named("NotFoundError", "model: claude-old not found for sk-ant-api03-SECRET_x", 404)
    err.request_id = "req_011abc"  # type: ignore[attr-defined]
    plain = cloud.plain_failure(err)
    assert "the cloud call failed: model: claude-old not found" in plain
    assert "SECRET" not in plain and "sk-ant-..." in plain
    assert plain.endswith("(NotFoundError, HTTP 404, request req_011abc)")
    long = _named("BadRequestError", "x" * 500, 400)
    assert len(cloud.plain_failure(long)) < 300
    proxy = _named("OddError", "via http://ana:hunter2@proxy.firm:8080 refused")
    assert "hunter2" not in cloud.plain_failure(proxy)


def test_a_rejected_key_from_the_environment_says_where_to_change_it(monkeypatch):
    monkeypatch.setenv(cloud.KEY_ENV, "sk-ant-env-0123456789abcdef")
    plain = cloud.plain_failure(_named("AuthenticationError", "bad", 401))
    assert f"change the key in {cloud.KEY_ENV}" in plain and "Set up" not in plain
    monkeypatch.delenv(cloud.KEY_ENV)
    monkeypatch.delenv("BAKER_ANTHROPIC_API_KEY", raising=False)
    assert "save a new key in Set up" in cloud.plain_failure(
        _named("AuthenticationError", "b", 401)
    )


def test_saves_never_share_a_temporary_file(tmp_path, monkeypatch):
    monkeypatch.delenv(cloud.KEY_ENV, raising=False)
    path = tmp_path / "cloud.json"
    a, b = cloud._new_owner_only(path), cloud._new_owner_only(path)
    try:
        assert a[1] != b[1] and a[1].parent == b[1].parent == tmp_path
        if os.name != "nt":
            assert stat.S_IMODE(a[1].stat().st_mode) == 0o600
    finally:
        for fd, name in (a, b):
            os.close(fd)
            name.unlink()
    cloud.save_key(KEY, path)
    assert sorted(p.name for p in tmp_path.iterdir()) == ["cloud.json"]  # no temporary file left


def test_a_failed_save_leaves_no_temporary_copy_of_the_key(tmp_path, monkeypatch):
    monkeypatch.delenv(cloud.KEY_ENV, raising=False)
    path = tmp_path / "cloud.json"

    def broken(*a, **kw):  # noqa: ANN002, ANN003, ANN202
        raise OSError("disk full")

    monkeypatch.setattr(cloud.os, "replace", broken)
    with pytest.raises(OSError, match="disk full"):
        cloud.save_key(KEY, path)
    assert list(tmp_path.iterdir()) == []  # neither cloud.json nor a .tmp holding the key


# ---------------------------------------------------------------- the command-line no-key hint


def _cli_case(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, key: str | None) -> Path:
    """A synthetic case allowed on cloud AI, not marked, with no local model, and a key saved
    (or none at all: no variable and no cloud.json)."""
    from core.db import apply_schema, connect

    monkeypatch.delenv(cloud.KEY_ENV, raising=False)
    monkeypatch.delenv("BAKER_ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setenv("MABILLON_MODEL_CONFIG", str(tmp_path / "no-model.json"))
    config = tmp_path / "cloud.json"
    if key is not None:
        cloud.save_key(key, config)
    monkeypatch.setenv(cloud.CONFIG_ENV, str(config))
    db = tmp_path / "case.db"
    conn = connect(str(db))
    apply_schema(conn)
    cloud_policy.set_cloud(conn, "expert:Ana", allowed=True, csam=False)
    conn.commit()
    conn.close()
    return db


@pytest.mark.parametrize("key", [None, "sk-ant-FAKE-cli-key-0000"], ids=["no key", "key"])
@pytest.mark.parametrize("command", ["audit", "claims propose"])
def test_the_command_line_names_the_key_variable_only_when_no_key_is_saved(
    tmp_path, monkeypatch, capsys, key, command
):
    from cli.main import main as cli_main
    from core import pipeline

    db = _cli_case(tmp_path, monkeypatch, key)

    def _stop(*a: object, **kw: object) -> object:
        raise pipeline.ComponentsMissing("stopped by the test")

    monkeypatch.setattr(pipeline, "real_components", _stop)  # never run a model
    argv = ["audit", "--db", str(db)] if command == "audit" else [
        "claims", "propose", "--db", str(db)
    ]  # fmt: skip
    assert cli_main(argv) == 2  # no local model, no paragraphs, or the stand-in stop
    err = capsys.readouterr().err
    if key is None:
        assert cloud.NO_KEY in err
        assert f"{command.split()[-1]}: {cloud.NO_KEY_CLI}" in err
    else:
        assert cloud.NO_KEY not in err and cloud.NO_KEY_CLI not in err


@pytest.mark.parametrize("command", ["audit", "claims propose"])
@pytest.mark.parametrize("missing", ["key", "signed test"])
def test_a_case_set_to_the_cloud_waits_on_the_command_line_too(
    tmp_path, monkeypatch, capsys, command, missing
):
    from cli.main import main as cli_main
    from core import pipeline
    from core.claims import extract
    from core.db import connect

    db = _cli_case(tmp_path, monkeypatch, None if missing == "key" else "sk-ant-FAKE-cli-key-0000")
    if missing == "signed test":
        monkeypatch.setattr(cloud, "PROBE_PASSED", frozenset())
    asked: list[str] = []

    def no_model(*a: object, **kw: object) -> object:
        asked.append(command)
        raise pipeline.ComponentsMissing("a model was asked for")

    monkeypatch.setattr(pipeline, "real_components", no_model)
    monkeypatch.setattr(extract, "create", no_model)

    def stored() -> list[str]:
        conn = connect(str(db))
        try:
            return list(conn.iterdump())
        finally:
            conn.close()

    before = stored()
    assert cli_main([*command.split(), "--db", str(db)]) == 2
    assert asked == [] and stored() == before
    err = capsys.readouterr().err
    assert f"{command}: Fast is chosen, but it cannot run: cloud AI is allowed for this case" in err
    assert "Fix that, or choose on this computer." in err and "ocal model" not in err

    # once the expert chooses this computer, the same command goes on to the local model
    conn = connect(str(db))
    cloud_policy.set_cloud(conn, "expert:Ana", allowed=False, csam=False)
    conn.commit()
    conn.close()
    try:
        cli_main([*command.split(), "--db", str(db)])
    except pipeline.ComponentsMissing:
        pass
    assert asked == [command]


def _hickman_cloud(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, config_text: str | None) -> str:
    """Run hickman_run --cloud on synthetic case01 with the given cloud.json (None: no file);
    return the message it exits with."""
    from eval.synthetic.generate import generate
    from eval.synthetic.ufdr import write_case01
    from eval.validation import hickman_run

    monkeypatch.delenv(cloud.KEY_ENV, raising=False)
    monkeypatch.delenv("BAKER_ANTHROPIC_API_KEY", raising=False)
    config = tmp_path / "cloud.json"
    if config_text is not None:
        config.write_text(config_text, encoding="utf-8")
    monkeypatch.setenv(cloud.CONFIG_ENV, str(config))
    data = tmp_path / "case01"
    generate(data)
    ufdr = write_case01(data)[0]
    claims = tmp_path / "claims.jsonl"
    row = {"claim_id": "C01", "page": 1, "para_no": 1, "claim_type": "communication",
           "text": "On April 28, 2023, the TARGET PHONE exchanged Signal messages."}  # fmt: skip
    claims.write_text(json.dumps(row) + "\n", encoding="utf-8")
    argv = ["--ufdr", str(ufdr), "--claims", str(claims), "--out", str(tmp_path / "out"),
            "--cloud", "claude-opus-5-5"]  # fmt: skip
    with pytest.raises(SystemExit) as exit_:
        hickman_run.main(argv)
    return str(exit_.value.code)


def test_hickman_run_cloud_with_no_key_exits_with_the_variable_hint(tmp_path, monkeypatch):
    message = _hickman_cloud(tmp_path, monkeypatch, None)
    assert message.startswith(f"--cloud: {cloud.NO_KEY}")
    assert message.endswith(cloud.NO_KEY_CLI)


def test_hickman_run_cloud_with_a_bad_saved_setting_exits_without_the_hint(tmp_path, monkeypatch):
    bad = json.dumps({"api_key": "sk-ant-FAKE-hickman-0000", "effort": "maximum-please"})
    message = _hickman_cloud(tmp_path, monkeypatch, bad)
    assert message.startswith("--cloud: ")
    assert cloud.NO_KEY_CLI not in message and cloud.NO_KEY not in message
    assert "sk-ant-FAKE" not in message
