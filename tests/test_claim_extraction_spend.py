"""The paid claim re-test (eval/probe/claim_extraction.py): every send counts inside the spend cap,
retries and sends with no answer included, and the document's days are asked for as the app does.
No network: a stand-in takes the place of Anthropic's client."""

from __future__ import annotations

import functools
import json
import sys
from pathlib import Path

import pytest

from core.audit import _local_model
from core.audit._llm_json import CloudPaused, ModelUnavailable
from core.claims import days
from core.claims.extract import CLAIMS_SCHEMA
from core.llm import cloud
from eval.bench.cloud_steps import Metered
from eval.probe import claim_extraction as ce
from eval.synthetic import govdocs
from tests.test_cloud import FakeClient, _Obj

CC = cloud.CloudConfig(api_key="sk-ant-test")
LONGEST = 16_000 * 20 / 1_000_000  # the longest answer, in dollars


class APITimeoutError(Exception):
    """Named like the SDK's: no status and no tokens."""


class APIConnectionError(Exception):
    pass


class ConnectError(Exception):
    pass


class ReadError(Exception):
    pass


class ApiStatusError(Exception):
    def __init__(self, status: int) -> None:
        super().__init__(f"status {status}")
        self.status_code = status


def _under(outer: Exception, inner: Exception) -> Exception:
    outer.__cause__ = inner
    return outer


def _answer(text: str = '{"claims": []}', stop: str = "end_turn", tokens=(1000, 100), model=None):  # noqa: ANN001, ANN202
    return _Obj(
        model=model or CC.model,
        stop_reason=stop,
        content=[_Obj(type="text", text=text)],
        usage=_Obj(input_tokens=tokens[0], output_tokens=tokens[1]),
    )


class Client(FakeClient):
    """Each reply in turn, then the last one for ever; answers every job when it is None."""

    def __init__(self, *replies: object) -> None:
        super().__init__(None)
        self.replies = list(replies)

    def create(self, **kw: object) -> object:
        reply = self.replies.pop(0) if len(self.replies) > 1 else self.replies[0]
        if reply is None:
            key = kw["output_config"]["format"]["schema"]["required"][0]
            reply = _answer(json.dumps({key: []}))
        self.reply = reply
        return super().create(**kw)


def _model(client: Client, max_usd: float, ledger: Path | None = None) -> ce.Capped:
    api = ce.PerJob(CC)
    api._usual._client = api._long._client = client
    return ce.Capped(Metered(api), max_usd, ledger)


@pytest.fixture(autouse=True)
def no_waiting(monkeypatch):  # noqa: ANN001, ANN201
    monkeypatch.setattr(
        _local_model,
        "SentLog",
        functools.partial(_local_model.SentLog, sleep=lambda _s: None),
    )


@pytest.fixture
def pdf(tmp_path) -> bytes:  # noqa: ANN001
    return next(iter(govdocs.FIXTURES.values()))(tmp_path / "doc").read_bytes()


def test_a_model_that_only_times_out_stops_inside_the_cap(tmp_path, pdf) -> None:
    """Three sends for each call, none with an answer: each counts at the most it can cost."""
    client, ledger = Client(APITimeoutError("timed out")), tmp_path / "n0.spend"
    model = _model(client, 1.0, ledger)
    with pytest.raises(ce.SpendCapReached, match="spend cap"):
        ce.propose_pdf(model, "n0", pdf, tmp_path)
    assert len(client.requests) == 2  # a third could have passed $1
    assert model.usage()["sends_counted_at_most"] == 2
    assert 2 * LONGEST < float(ledger.read_text()) <= 1.0
    assert (tmp_path / "n0.db.aborted").exists() and not (tmp_path / "n0.db").exists()


def test_all_three_sends_of_a_call_count(tmp_path, pdf) -> None:
    client = Client(APITimeoutError("timed out"))
    model = _model(client, 100.0)
    with pytest.raises(CloudPaused):
        ce.propose_pdf(model, "n0", pdf, tmp_path)
    assert len(client.requests) == 3
    assert model.usage()["cost_usd"] > 3 * LONGEST


@pytest.mark.parametrize("cap", [0.1, 0.5, 0.75, 1.0, 2.0, 5.0])
@pytest.mark.parametrize("every", [1, 2, 3])
def test_what_can_have_been_charged_never_passes_the_cap(cap, every) -> None:
    """Answers at their dearest and lost sends, mixed. Charged here is the worst case: a lost send
    was served in full."""
    dear = (12_000, 16_000)
    charged = 0.0

    class Dear(Client):
        def create(self, **kw: object) -> object:
            nonlocal charged
            charged += (dear[0] * 4 + dear[1] * 20) / 1_000_000
            self.requests.append(kw)
            if len(self.requests) % every == 0:
                raise APITimeoutError("timed out")
            return _answer(tokens=dear)

    model = _model(Dear(None), cap)
    prompt = "x" * 12_000  # a token a byte, the most there can be
    for _ in range(200):
        try:
            model.generate_json(prompt, CLAIMS_SCHEMA)
        except ce.SpendCapReached:
            break
        except cloud.CloudError:
            continue
    else:
        pytest.fail("the cap never stopped it")
    assert charged <= model.spent() <= cap


@pytest.mark.parametrize(
    ("error", "counts"),
    [
        (APITimeoutError("t"), True),
        (_under(APITimeoutError("t"), ReadError("r")), True),
        (_under(APIConnectionError("c"), ReadError("dropped")), True),
        (APIConnectionError("c"), True),
        (ValueError("an answer that could not be read"), True),
        (KeyboardInterrupt(), True),
        (ApiStatusError(408), True),
        (ApiStatusError(500), True),
        (ApiStatusError(502), True),
        (ApiStatusError(504), True),
        (_under(APIConnectionError("c"), ConnectError("no route")), False),
        (ApiStatusError(400), False),
        (ApiStatusError(401), False),
        (ApiStatusError(413), False),
        (ApiStatusError(429), False),
        (ApiStatusError(529), False),
    ],
)
def test_a_send_with_no_tokens_reported_counts_unless_no_model_can_have_run(error, counts) -> None:
    model = _model(Client(error), 10.0)
    with pytest.raises((cloud.CloudError, KeyboardInterrupt)):
        model.generate_json("p", CLAIMS_SCHEMA)
    assert (model.spent() > LONGEST) is counts
    assert model.usage()["sends_counted_at_most"] == int(counts)


@pytest.mark.parametrize(
    "reply",
    [
        _answer(stop="max_tokens", tokens=(5000, 16_000)),
        _answer(stop="refusal", tokens=(5000, 16_000)),
        _answer(model="another-model", tokens=(5000, 16_000)),
    ],
)
def test_an_answer_mabillon_refuses_counts_at_the_tokens_it_reports(reply) -> None:
    model = _model(Client(reply), 10.0)
    with pytest.raises(cloud.CloudError):
        model.generate_json("p", CLAIMS_SCHEMA)
    assert model.usage()["cost_usd"] == 0.34 and model.unreported == 0


def test_an_answer_that_reports_no_tokens_counts_at_its_most() -> None:
    model = _model(Client(_answer(tokens=(0, 0))), 10.0)
    model.generate_json("p", CLAIMS_SCHEMA)
    assert model.usage()["cost_usd"] > LONGEST


def test_the_spend_is_on_disk_before_each_send(tmp_path) -> None:
    """A run killed while it waits has written that send down at its most."""
    ledger = tmp_path / "run.spend"
    seen: list[float] = []

    class Looks(Client):
        def create(self, **kw: object) -> object:
            seen.append(float(ledger.read_text()))
            return super().create(**kw)

    model = _model(Looks(None), 10.0, ledger)
    assert float(ledger.read_text()) == 0
    model.generate_json("p", CLAIMS_SCHEMA)
    settled = float(ledger.read_text())
    model.generate_json("p", CLAIMS_SCHEMA)
    assert seen[0] > LONGEST > settled and seen[1] > settled + LONGEST


def test_only_the_calls_that_read_the_whole_document_get_the_long_limit() -> None:
    api = ce.PerJob(CC)
    assert api.for_job(CLAIMS_SCHEMA).timeout == cloud.REQUEST_TIMEOUT_SECONDS
    assert api.for_job(days.DAYS_SCHEMA).timeout == days.TIMEOUT_SECONDS
    assert api.request("p", {}) == cloud.ClaudeModel(CC).request("p", {})


AS_SHIPPED_AND_ON = pytest.mark.parametrize("on", [False, True], ids=["as shipped", "days on"])


@AS_SHIPPED_AND_ON
def test_a_run_from_the_command_line_uses_those_limits_and_keeps_its_spend(
    tmp_path, monkeypatch, pdf, on
) -> None:
    """The whole command, as the app ships: no days call, a paragraph's call on the usual limit.
    With the days call switched on, that one goes out on the long limit."""
    assert days.ON is False
    monkeypatch.setattr(days, "ON", on)
    limits: dict[str, set[float]] = {}

    def client(self):  # noqa: ANN001, ANN202
        class Notes(Client):
            def create(inner, **kw: object) -> object:  # noqa: N805
                key = kw["output_config"]["format"]["schema"]["required"][0]
                limits.setdefault(key, set()).add(self.timeout)
                return super().create(**kw)

        return Notes(None)

    monkeypatch.setattr(cloud, "load_config", lambda: CC)
    monkeypatch.setattr(cloud.ClaudeModel, "_get_client", client)
    monkeypatch.setattr(ce, "check_fresh_doc", lambda _n, _p: pdf)
    monkeypatch.setitem(ce.FRESH_DOCS, "n0", "0" * 64)
    out, spend = tmp_path / "out", tmp_path / "n0.spend"
    args = ["run", "--out", str(out), "--cases", "", "--max-usd", "5", "--doc", "n0=x.pdf",
            "--spend", str(spend)]  # fmt: skip
    assert ce.main(args) == 0
    assert limits == {"claims": {120.0}} | ({"days": {600.0}} if on else {})
    res = json.loads((out / "run.json").read_text())
    assert res["cases"]["n0"]["days"] == ("ran" if on else "off")
    assert float(spend.read_text()) >= res["usage_total"]["cost_usd"] > 0
    (out / "run.json").unlink()
    with pytest.raises(SystemExit, match="already holds a run's spend"):
        ce.main(args)


@AS_SHIPPED_AND_ON
def test_a_bar_case_is_proposed_as_a_cloud_case(tmp_path, monkeypatch, on) -> None:
    """The days job runs for it only when it does in the app, and run.json says which."""
    monkeypatch.setattr(days, "ON", on)
    client = Client(None)
    res = ce.run(["case03"], _model(client, 100.0), tmp_path, {"model": CC.model})
    sent = [r["output_config"]["format"]["schema"]["required"][0] for r in client.requests]
    assert sent.count("days") == on
    assert sent.count("claims") == res["case03"]["usage"]["calls"] - on
    said = "ran" if on else "off"
    assert res["case03"]["days"] == said
    listed = json.loads((tmp_path / "run.json").read_text())["cases"]["case03"]
    assert listed["days"] == said


def test_a_local_model_is_asked_for_no_days(tmp_path) -> None:
    from eval.probe.claim_recall import recall_for
    from tests.test_cloud import FakeLocal

    class Local(FakeLocal):
        def generate_json(self, prompt, schema, params=None):  # noqa: ANN001, ANN201
            self.replies = ['{"claims": []}']
            return super().generate_json(prompt, schema, params)

    model = Local([])
    assert recall_for(model, "case03", tmp_path)["days"] == "off"
    assert model.prompts


@AS_SHIPPED_AND_ON
def test_a_bar_case_whose_first_call_is_down_is_set_aside(tmp_path, monkeypatch, on) -> None:
    """The first call is a paragraph's, or the days call when that is switched on."""
    monkeypatch.setattr(days, "ON", on)
    with pytest.raises(ModelUnavailable):
        ce.run(["case03"], _model(Client(ApiStatusError(401)), 100.0), tmp_path)
    assert (tmp_path / "case03.db.aborted").exists() and not (tmp_path / "case03.db").exists()


def test_a_stopped_run_goes_on_without_paying_again(tmp_path, monkeypatch, pdf) -> None:
    """The answers paid before the stop are reused, the spend cap holds for both runs together,
    and what is proposed is what one whole run proposes."""
    sent: list[str] = []
    stop_at = [4]

    def client(self):  # noqa: ANN001, ANN202
        class Counted(Client):
            def create(inner, **kw: object) -> object:  # noqa: N805
                if len(sent) + 1 == stop_at[0]:
                    raise ApiStatusError(401)
                sent.append(kw["messages"][0]["content"])
                return super().create(**kw)

        return Counted(None)

    monkeypatch.setattr(cloud, "load_config", lambda: CC)
    monkeypatch.setattr(cloud.ClaudeModel, "_get_client", client)
    monkeypatch.setattr(ce, "check_fresh_doc", lambda _n, _p: pdf)
    monkeypatch.setitem(ce.FRESH_DOCS, "n0", "0" * 64)

    def args(name: str, *more: str) -> list[str]:
        return ["run", "--out", str(tmp_path / name), "--cases", "", "--max-usd", "5",
                "--doc", "n0=x.pdf", "--spend", str(tmp_path / f"{name}.spend"), *more]  # fmt: skip

    with pytest.raises((CloudPaused, ModelUnavailable)):
        ce.main(args("a"))
    first = len(sent)
    spent = float((tmp_path / "a.spend").read_text())
    assert first == 3 and spent > 0 and (tmp_path / "a" / "n0.db.aborted").exists()

    with pytest.raises(SystemExit, match="--spend"):
        ce.main([*args("a")[:-1], str(tmp_path / "other.spend"), "--resume"])

    stop_at[0] = 0
    if sys.platform != "win32":  # a second run beside one that is still going
        other = ce._alone(tmp_path / "a.spend")
        with pytest.raises(SystemExit, match="another run"):
            ce.main(args("a", "--resume"))
        other.close()
    assert ce.main(args("a", "--resume")) == 0
    assert len(set(map(str, sent))) == len(sent)  # nothing was sent twice
    whole = len(sent)
    entry = json.loads((tmp_path / "a" / "run.json").read_text())["cases"]["n0"]
    assert entry["reused_answers"] == first
    assert float((tmp_path / "a.spend").read_text()) > spent

    sent.clear()
    assert ce.main(args("b")) == 0
    assert len(sent) == whole
    other = json.loads((tmp_path / "b" / "run.json").read_text())["cases"]["n0"]
    assert {k: entry[k] for k in ("proposed", "dropped", "days")} == {
        k: other[k] for k in ("proposed", "dropped", "days")
    }
