"""Which Claude model a case uses: chosen per case, kept in its audit log, and what the examiner is
told when Anthropic has not approved the key's account for it. The API is a stand-in behind
Anthropic's own client; nothing leaves this computer."""

from __future__ import annotations

import html
import json
import re
from pathlib import Path

import pytest

from core import pipeline
from core.audit import stance as stance_mod
from core.audit._local_model import SENT_ACTION
from core.casework import cloud as cloud_policy
from core.contracts import GoldClaim
from core.db import connect
from core.llm import cloud
from eval import run_pipeline as rp
from eval.run_eval import load_jsonl
from tests.fake_model import make_assumption
from tests.test_cloud import (
    KEY,
    _cand,
    _cloud_entry,
    _resp,
    _screen,
    _stated,
)
from ui import log_words

NEW, OLD = "claude-opus-5-6", "claude-opus-5-5"
# what the API answers an account with zero data retention that is not approved for the model
# (platform.claude.com/docs, API and data retention, read 2026-12-31)
REFUSAL = {
    "type": "error",
    "error": {
        "type": "invalid_request_error",
        "message": "In order to access this model, your organization or workspace must have data "
        "retention enabled.",
    },
}
SAYS = (
    "this Anthropic account cannot use Claude Opus 5.6 with zero data retention until Anthropic "
    "approves it; choose Claude Opus 5.5 or this computer in step 2 of Set up and run"
)


def _key(model: str = cloud.DEFAULT_MODEL) -> cloud.CloudConfig:
    return cloud.CloudConfig(api_key=KEY, model=model)


def _api(refuses: str = NEW) -> tuple[object, list[str]]:
    """Anthropic's client on a stand-in API that refuses one model and answers for the others."""
    anthropic = pytest.importorskip("anthropic")
    base = anthropic._base_client
    hx = getattr(base, "httpx2", None) or base.httpx
    asked: list[str] = []

    def answer(request: object) -> object:
        model = json.loads(request.content)["model"]  # type: ignore[attr-defined]
        asked.append(model)
        if model == refuses:
            return hx.Response(400, json=REFUSAL, headers={"request-id": "req_1"})
        text = '{"stance": "irrelevant", "quote": "", "rationale": "No."}'
        return hx.Response(
            200,
            json={"id": "msg_1", "type": "message", "role": "assistant", "model": model,
                  "content": [{"type": "text", "text": text}], "stop_reason": "end_turn",
                  "stop_sequence": None, "usage": {"input_tokens": 1, "output_tokens": 1}},
        )  # fmt: skip

    client = anthropic.Anthropic(
        api_key=KEY,
        base_url=cloud.API_BASE_URL,
        max_retries=0,
        http_client=hx.Client(transport=hx.MockTransport(answer)),
    )
    return client, asked


def _models_of(app) -> list[str | None]:  # noqa: ANN001
    conn = connect(app.case.db)
    try:
        rows = conn.execute(
            "SELECT payload_json FROM audit_log WHERE action = ? ORDER BY seq",
            (cloud_policy.ACTION,),
        ).fetchall()
    finally:
        conn.close()
    return [json.loads(p).get("model") for (p,) in rows]


def _picked(page: str) -> list[str]:
    return re.findall(r"name='model' value='([^']+)' checked", page)


# ---------------------------------------------------------------- the choice, per case


def test_both_models_can_be_chosen_and_the_new_one_is_recommended():
    assert cloud_policy.models() == (NEW, OLD)
    assert cloud.DEFAULT_MODEL == NEW


def test_a_case_uses_the_model_chosen_for_it_whatever_the_default(case_db):
    for model, other in ((OLD, NEW), (NEW, OLD)):
        cloud_policy.set_cloud(case_db, "expert:Ana", allowed=True, csam=False, model=model)
        choice = cloud_policy.choose(case_db, lambda other=other: _key(other))
        assert choice.use and choice.config.model == choice.record()["model"] == model
        assert f"Cloud model {model} " in choice.why


def test_a_case_from_before_the_choice_stays_on_the_model_that_answered_it(case_db):
    cloud_policy.set_cloud(case_db, "expert:Ana", allowed=True, csam=False)  # names no model
    assert cloud_policy.choose(case_db, _key).config.model == NEW  # nobody asked it anything
    insert = (
        "INSERT INTO model_runs (id, purpose, model_name, model_sha256, prompt_version,"
        " params_json, started_at_utc) VALUES (?, 'stance', ?, ?, 'v', '{}', ?)"
    )
    case_db.execute(insert, ("mr:1", OLD, f"api:{OLD}", "2026-12-01T00:00:00Z"))
    case_db.execute(insert, ("mr:2", "Qwen3-14B", "f" * 64, "2026-12-02T00:00:00Z"))
    assert cloud_policy.choose(case_db, _key).config.model == OLD
    # a choice that names one goes before what answered
    cloud_policy.set_cloud(case_db, "expert:Ana", allowed=True, csam=False, model=NEW)
    assert cloud_policy.choose(case_db, _key).config.model == NEW


def test_a_model_not_on_the_signed_list_never_runs(case_db):
    cloud_policy.set_cloud(case_db, "expert:Ana", allowed=True, csam=False, model="claude-x-1-0")
    choice = cloud_policy.choose(case_db, _key)
    assert not choice.use and "claude-x-1-0 (medium effort) has not passed" in choice.why


@pytest.fixture
def screen(tmp_path, monkeypatch):
    return _screen(tmp_path, monkeypatch)


def test_step_2_asks_which_model_and_the_case_keeps_it(screen):
    app, get, post = screen
    page = get("/setup", open="model").text
    said = html.unescape(re.sub(r"<[^>]+>", " ", page))
    assert _picked(page) == [NEW]
    assert "Which Claude model?" in said
    assert "has not yet approved your key's account for Opus 5.6 with zero" in said

    post("/cloud/case", mode="fast", allowed="1", api_key=KEY, model=OLD)
    assert _cloud_entry(app)["model"] == OLD
    assert app.flash[0].startswith("Saved: this case uses Claude Opus 5.5, in the cloud.")
    assert _picked(get("/setup", open="model").text) == [OLD]
    # the same again records nothing; the other model is another choice
    post("/cloud/case", mode="fast", allowed="1", model=OLD)
    assert app.flash == ("No change: this case uses Claude Opus 5.5, in the cloud.", False)
    assert _stated(app) == 1
    post("/cloud/case", mode="fast", allowed="1", model=NEW)
    assert _models_of(app) == [OLD, NEW]
    # on this computer no model is kept
    post("/cloud/case", mode="local", model=NEW)
    assert _models_of(app) == [OLD, NEW, None]


def test_a_form_that_names_no_model_keeps_the_case_s(screen):
    app, _get, post = screen
    post("/cloud/case", mode="fast", allowed="1", api_key=KEY, model=OLD)
    post("/cloud/case", mode="fast", allowed="1", api_key=KEY + "-another")
    assert _models_of(app) == [OLD, OLD]


@pytest.mark.parametrize("between", [{"mode": "local"}, {"mode": "local", "csam": "1"}])
def test_a_time_on_this_computer_does_not_change_the_case_s_model(screen, between):
    app, get, post = screen
    post("/cloud/case", mode="fast", allowed="1", api_key=KEY, model=OLD)
    post("/cloud/case", **between)
    assert _models_of(app) == [OLD, None]
    assert _picked(get("/setup", open="model").text) == [OLD]
    post("/cloud/case", mode="fast", allowed="1")  # a form that names none
    assert _models_of(app) == [OLD, None, OLD]


def test_an_older_case_keeps_its_model_through_a_time_on_this_computer(case_db):
    case_db.execute(
        "INSERT INTO model_runs (id, purpose, model_name, model_sha256, prompt_version,"
        " params_json, started_at_utc) VALUES ('mr:1', 'stance', ?, ?, 'v', '{}', ?)",
        (OLD, f"api:{OLD}", "2026-12-01T00:00:00Z"),
    )
    cloud_policy.set_cloud(case_db, "expert:Ana", allowed=True, csam=False)
    cloud_policy.set_cloud(case_db, "expert:Ana", allowed=False, csam=False)
    assert cloud_policy.case_cloud(case_db)["model"] == OLD
    assert not cloud_policy.choose(case_db, _key).use


def test_a_model_the_page_does_not_list_is_refused_and_the_form_comes_back(screen):
    app, get, post = screen
    post("/cloud/case", mode="fast", allowed="1", api_key=KEY, model="claude-x-1-0")
    assert app.flash[1] is True and "choose one of the Claude models" in app.flash[0]
    assert _cloud_entry(app) == {}
    # a form refused for another reason comes back with the model picked in it
    post("/cloud/case", mode="fast", model=OLD, api_key=KEY, next="/setup?open=model")
    assert _picked(get("/setup", open="model").text) == [OLD]


def test_the_log_names_the_model_when_the_entry_does():
    entry = {"allowed": True, "csam": False, "attestation": "I state it."}
    said = log_words._set_cloud({**entry, "model": OLD}, None)
    assert said.head == "Allowed cloud AI for this case: Claude Opus 5.5, through Anthropic."
    said = log_words._set_cloud(entry, None)
    assert said.head == "Allowed cloud AI for this case: Claude, through Anthropic."


# ---------------------------------------------------------------- an account not approved for it


def _audit(tmp_path: Path, model: str, client: object):  # noqa: ANN202
    conn = rp.build_case("case01", tmp_path / f"{model}.db")
    gold = load_jsonl(rp.gold_path("case01"), GoldClaim)
    comps = rp.model_free_components(conn, rp.assumption_sheet("case01"), gold)
    up = cloud.ClaudeModel(_key(model), client=client)
    comps.labeler = stance_mod.create(conn, cloud_model=up)
    comps.model_runs = (
        *[m for m in comps.model_runs if m.purpose != "stance"],
        *comps.labeler.model_runs,
    )
    return conn, comps


def test_an_audit_on_an_account_not_approved_pauses_at_its_first_question(tmp_path):
    client, asked = _api()
    conn, comps = _audit(tmp_path, NEW, client)
    with pytest.raises(Exception, match="stopped answering") as caught:  # noqa: PT011
        pipeline.run_audit(conn, comps)
    assert str(caught.value).startswith(f"the cloud model stopped answering: {SAYS} (")
    assert str(caught.value).endswith("(BadRequestError, HTTP 400, request req_1)")
    assert asked == [NEW]  # one question, never sent again
    sent = "SELECT COUNT(*) FROM audit_log WHERE action = ?"
    assert conn.execute(sent, (SENT_ACTION,)).fetchone()[0] == 1
    assert conn.execute("SELECT COUNT(*) FROM model_calls WHERE outcome = 'ok'").fetchone()[0] == 0


def test_the_same_account_runs_the_whole_audit_on_the_other_model(tmp_path):
    client, asked = _api()
    conn, comps = _audit(tmp_path, OLD, client)
    pipeline.run_audit(conn, comps)
    assert len(asked) > 100 and set(asked) == {OLD}


def test_the_refusal_never_advises_to_turn_retention_on():
    client, _asked = _api(refuses=OLD)
    with pytest.raises(cloud.CloudError) as caught:
        cloud.ClaudeModel(_key(OLD), client=client).generate_json("p", {"type": "object"})
    assert caught.value.sticky and not caught.value.retryable
    assert "Claude Opus 5.5 with zero data retention" in caught.value.plain
    assert "choose this computer in step 2" in caught.value.plain  # never the model it refused
    assert "enable" not in caught.value.plain


# ---------------------------------------------------------------- an answer the API calls broken


def test_an_answer_the_api_says_missed_the_schema_is_never_read(case_db):
    """It can still be whole JSON of the right shape; the label is dropped and nothing pauses."""

    class Client:
        messages = property(lambda self: self)

        def create(self, **_kw: object) -> object:
            return _resp(stop="schema_enforcement_failed")

    up = cloud.ClaudeModel(_key(), client=Client())
    lab = stance_mod.create(case_db, cloud_model=up)
    got = lab.try_label(make_assumption("They met at the garage."), _cand())
    assert got.label is None and got.call.outcome.value == "error"
    assert "did not keep to the asked form" in got.call.error
