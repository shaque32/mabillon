"""A planted cloud key is never written anywhere but where the expert chose to save it.

The key is the expert's or, for a pilot, Mabillon's (#302). These tests plant one distinctive key
and then search every output of a full cloud run and of the screen for it: the case folder and
database, the audit log, the report, the results zip, the run's progress log and run.json, the
error and output streams (which the Mac and Windows apps keep in Mabillon.log), the bug report,
every Set up, Settings and Help page, and the message a paused audit shows. The only place it
may be is the file it was saved to (owner-only cloud.json, or the case's sealed key file, where
it is encrypted and so never appears as text).
"""

from __future__ import annotations

import json
import sqlite3
import zipfile
from pathlib import Path
from types import SimpleNamespace

import pytest

from eval.synthetic.generate import generate
from eval.synthetic.ufdr import write_case01
from eval.validation import hickman_run

PLANTED = "sk-ant-PLANTED-" + "q7Zr" * 10
PASS = "correct horse battery staple"


def _holds_key(data: bytes) -> bool:
    return PLANTED.encode() in data or PLANTED.encode("utf-16-le") in data


def _files_holding_key(root: Path, allowed: set[Path]) -> list[str]:
    """Every file under root that holds the key as text, including inside zip files."""
    found = []
    for p in sorted(root.rglob("*")):
        if not p.is_file() or p in allowed:
            continue
        data = p.read_bytes()
        if _holds_key(data):
            found.append(str(p.relative_to(root)))
        if zipfile.is_zipfile(p):
            with zipfile.ZipFile(p) as z:
                found += [f"{p.name}:{n}" for n in z.namelist() if _holds_key(z.read(n))]
    return found


# ---------------------------------------------------------------- a full cloud run


@pytest.fixture(scope="module")
def ufdr(tmp_path_factory) -> Path:
    out = tmp_path_factory.mktemp("case01")
    generate(out)
    return write_case01(out)[0]


CLAIMS = [
    {"claim_id": "C01", "page": 1, "para_no": 1, "claim_type": "communication",
     "text": "On April 28, 2023, the TARGET PHONE exchanged Signal messages with (919) 888-7386."},
    {"claim_id": "C02", "page": 1, "para_no": 2, "claim_type": "content",
     "text": 'SUBJECT-1 wrote "I\'m here!" to SUBJECT-2 on April 28, 2023.'},
]  # fmt: skip


class _Declines:
    """An Anthropic client that answers every request, each time declining. Every label is
    dropped, so the run goes to the end and writes every output."""

    class messages:  # noqa: N801 - the SDK's attribute name
        @staticmethod
        def create(**kw):  # noqa: ANN003, ANN205
            usage = SimpleNamespace(input_tokens=10, output_tokens=1)
            return SimpleNamespace(model=kw["model"], content=[], stop_reason="refusal",
                                   id="msg_test", _request_id="req_test", usage=usage)  # fmt: skip


class _RejectsKey:
    """An Anthropic client whose every call fails, with an error that repeats the key: the worst
    case for a pause message, the progress log and the streams."""

    class messages:  # noqa: N801
        @staticmethod
        def create(**kw):  # noqa: ANN003, ANN205
            err = RuntimeError(f"Error code: 401 - invalid x-api-key {PLANTED}")
            err.status_code = 401  # type: ignore[attr-defined]
            raise err


@pytest.mark.parametrize("client", [_Declines, _RejectsKey], ids=["finished", "paused"])
def test_a_full_cloud_run_writes_the_key_nowhere(ufdr, tmp_path, monkeypatch, capfd, client):
    from core.llm import cloud

    monkeypatch.delenv(cloud.KEY_ENV, raising=False)
    monkeypatch.delenv("BAKER_ANTHROPIC_API_KEY", raising=False)
    config = tmp_path / "settings" / "cloud.json"
    config.parent.mkdir()
    cloud.save_key(PLANTED, config)
    monkeypatch.setenv("MABILLON_CLOUD_CONFIG", str(config))
    monkeypatch.setattr(cloud.ClaudeModel, "_get_client", lambda self: client())
    claims = tmp_path / "claims.jsonl"
    claims.write_text("".join(json.dumps(r) + "\n" for r in CLAIMS), encoding="utf-8")
    out = tmp_path / "out"
    rc = hickman_run.main(
        ["--ufdr", str(ufdr), "--claims", str(claims), "--out", str(out),
         "--cloud", "claude-opus-5-5"]
    )  # fmt: skip
    streams = capfd.readouterr()
    conn = sqlite3.connect(out / "case.db")
    sent = conn.execute("SELECT COUNT(*) FROM audit_log WHERE action = 'cloud.sent'").fetchone()[0]
    conn.close()
    assert sent >= 1  # requests really went to the (stand-in) API with the key
    if client is _RejectsKey:
        assert rc == 3  # paused
        log = (out / "progress.log").read_text(encoding="utf-8")
        assert "did not accept the cloud key" in log
    else:
        assert (out / "report.html").is_file() and (out / "results.zip").is_file()
    assert PLANTED not in streams.out and PLANTED not in streams.err
    assert _files_holding_key(tmp_path, allowed={config}) == []
    assert _holds_key(config.read_bytes())  # the one place it was saved


# ---------------------------------------------------------------- the screen


def _app(tmp_path: Path, monkeypatch):  # noqa: ANN202
    from core.llm import cloud
    from ui.app import App, Request

    monkeypatch.delenv(cloud.KEY_ENV, raising=False)
    monkeypatch.delenv("BAKER_ANTHROPIC_API_KEY", raising=False)
    config = tmp_path / "settings" / "cloud.json"
    app = App(home=tmp_path / "cases", port=8765, model_check=None, cloud_config=config)
    host = {"host": "127.0.0.1:8765"}

    def get(path: str):  # noqa: ANN202
        return app.handle(Request("GET", path, {}, dict(host)))

    def post(path: str, **form: str):  # noqa: ANN202
        form.setdefault("token", app.token)
        return app.handle(Request("POST", path, {}, dict(host), form))

    post("/expert", name="Test Expert")
    post("/case/new", name="Sweep case", encrypt="1", passphrase=PASS, passphrase2=PASS)
    post("/case/recovery/done", next="/setup")
    return app, config, get, post


@pytest.mark.parametrize("scope", ["computer", "case"])
def test_a_pasted_key_shows_on_no_page_and_sits_only_where_it_was_saved(
    tmp_path, monkeypatch, capfd, scope
):
    from core import encryption
    from core.llm import cloud

    app, config, get, post = _app(tmp_path, monkeypatch)
    post("/cloud/key", api_key=PLANTED, scope=scope)
    post("/cloud/case", mode="fast", allowed="1")
    assert cloud.load_config(config, case_db=app.case.db).api_key == PLANTED
    sealed = encryption.secret_path(app.case.db, cloud.CASE_SECRET)
    paths = ("/setup", "/account", "/help", "/help/bug-report.json", "/cases", "/")
    pages = [get(p).text for p in paths]
    assert not any(PLANTED in page for page in pages)
    streams = capfd.readouterr()
    assert PLANTED not in streams.out and PLANTED not in streams.err
    if scope == "computer":
        assert _holds_key(config.read_bytes()) and not sealed.exists()
    else:
        assert sealed.exists() and not config.exists()
    # the sealed file holds it encrypted, so no file at all holds it as text but cloud.json
    assert _files_holding_key(tmp_path, allowed={config}) == []


def test_a_pause_message_never_repeats_the_key():
    from core.audit._llm_json import CloudPaused
    from core.llm import cloud

    err = RuntimeError(f"Error code: 401 - invalid x-api-key {PLANTED}")
    err.status_code = 401  # type: ignore[attr-defined]
    plain = cloud.plain_failure(err)
    assert PLANTED not in plain and "did not accept the cloud key" in plain
    paused = CloudPaused(f"the cloud model stopped answering: {plain}")
    assert PLANTED not in str(paused)
