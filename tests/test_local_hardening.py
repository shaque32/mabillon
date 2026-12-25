"""The local screen and the case folder are this account's alone.

- Every route of the screen refuses a request without this launch's cookie (a sweep of every
  path the screen and sign-in code name, not a sample), and the screen binds 127.0.0.1 only.
- A case folder, its inputs, its key file and a backup of it are owner-only on Mac and Linux.
- A key file whose key-derivation settings cost more than Mabillon's own is refused unread.
- A connection that stops sending is dropped, so another program cannot hold the screen.
- The API key saved in a case and the recovery key appear in no stream, bug report, backup,
  bundle or case-folder file.
"""

from __future__ import annotations

import http.client
import json
import re
import socket
import stat
import sys
import threading
import time
from datetime import UTC, datetime
from pathlib import Path

import pytest

from core import encryption
from core.bundle.export import export_bundle
from core.casework import backup, cases
from core.db import connect
from core.llm import cloud as cloud_llm
from eval import run_pipeline
from tests.test_encryption import (
    PASS,
    _import,
    inputs,  # noqa: F401 - the module fixture
)
from ui.app import App, Request
from ui.screen_key import OPEN_PATH
from ui.server import make_server

ROOT = Path(__file__).resolve().parents[1]
EXPERT = "expert:Test Expert"
NOW = datetime(2026, 12, 15, tzinfo=UTC)
POSIX = pytest.mark.skipif(sys.platform == "win32", reason="Windows ignores POSIX modes")


def _mode(p: Path) -> int:
    return stat.S_IMODE(p.stat().st_mode)


# ---------------------------------------------------------------- every route needs the cookie


def _routes() -> set[str]:
    """Every path literal the screen and sign-in code name: "/x" or "/x/y"."""
    found: set[str] = set()
    for folder in ("ui", "account"):
        for py in (ROOT / folder).rglob("*.py"):
            text = py.read_text(encoding="utf-8")
            found |= set(re.findall(r"""["'](/[a-z][a-z0-9._/-]*)["']""", text))
    return {r for r in found if not r.startswith("/static/") or r.count("/") > 2}


def test_every_route_refuses_a_request_without_the_launch_cookie(tmp_path):
    routes = _routes()
    assert {"/", "/claims", "/case/new", "/report", "/report/read", "/report.html"} <= (
        routes | {"/"}
    )
    assert {"/help/bug-report.json", "/cloud/key"} <= routes
    server = make_server(home=tmp_path / "cases", port=0)
    host, port = server.server_address[:2]
    assert host == "127.0.0.1"
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()
    let_through: list[tuple[str, str, int]] = []
    try:
        for path in sorted(routes | {"/"}):
            for method in ("GET", "POST"):
                c = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
                headers = {"Host": f"127.0.0.1:{port}"}
                body = None
                if method == "POST":
                    body = b"token=guess&name=x"
                    headers["Content-Type"] = "application/x-www-form-urlencoded"
                c.request(method, path, body=body, headers=headers)
                r = c.getresponse()
                r.read()
                c.close()
                # 403 everywhere; the sign-in return path answers 404 while sign-in is off
                # (it shows nothing from a case and holds no form token, ui/server.py).
                if r.status not in (403, 404) or (r.status == 404 and path != "/signin/done"):
                    let_through.append((method, path, r.status))
        # a guessed key on the one path that sets the cookie is refused too
        c = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
        c.request("GET", f"{OPEN_PATH}?key=guess", headers={"Host": f"127.0.0.1:{port}"})
        assert c.getresponse().status == 403
        c.close()
    finally:
        server.shutdown()
        server.server_close()
        t.join(10)
    assert let_through == []
    assert len(routes) > 60, "the sweep should cover the whole route table"


def test_a_connection_that_stops_sending_cannot_hold_the_screen(tmp_path, monkeypatch, capsys):
    server = make_server(home=tmp_path / "cases", port=0)
    assert server.RequestHandlerClass.timeout == 30
    monkeypatch.setattr(server.RequestHandlerClass, "timeout", 1)
    port = server.server_address[1]
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()
    idle = socket.create_connection(("127.0.0.1", port))
    try:
        idle.sendall(b"GET /claims HT")  # half a request line, then nothing
        time.sleep(0.2)
        start = time.monotonic()
        c = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
        c.request("GET", "/claims")
        assert c.getresponse().status == 403  # answered (refused: no cookie), not stuck
        assert time.monotonic() - start < 5
        c.close()
        time.sleep(1.5)  # the idle connection times out before its request line is complete
        err = capsys.readouterr().err
        assert "Traceback" not in err, err  # one plain line, never a traceback in Mabillon.log
    finally:
        idle.close()
        server.shutdown()
        server.server_close()
        t.join(10)


def test_a_request_that_drips_in_cannot_hold_the_screen(tmp_path, monkeypatch, capsys):
    """A program that sends its request a byte at a time, never pausing long enough to trip the
    idle timeout, is cut off at the header deadline; a refused POST whose body drips in is
    answered without waiting for all of it."""
    from core.support import errors as support_errors

    server = make_server(home=tmp_path / "cases", port=0)
    handler = server.RequestHandlerClass
    monkeypatch.setattr(handler, "timeout", 1)
    monkeypatch.setattr(handler, "header_deadline", 2.0)
    monkeypatch.setattr(handler, "refused_body_deadline", 1.0)
    port = server.server_address[1]
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()
    stop = threading.Event()

    def drip(first: bytes) -> None:
        s = socket.create_connection(("127.0.0.1", port))
        try:
            s.sendall(first)
            while not stop.wait(0.5):
                s.sendall(b"x")
        except OSError:
            pass  # cut off, as it should be
        finally:
            s.close()

    try:
        support_errors.clear()
        for first in (
            b"GET /claims HTTP/1.1\r\nX-Slow: ",  # headers that never end
            b"GET /claims HT",  # a request line that never ends
            b"GET /",  # cut where the line would parse as an old HTTP/0.9 request
            b"POST /case/claims HTTP/1.1\r\nHost: 127.0.0.1\r\nContent-Length: 60000\r\n\r\n",
        ):
            dripper = threading.Thread(target=drip, args=(first,), daemon=True)
            dripper.start()
            time.sleep(0.3)
            start = time.monotonic()
            c = http.client.HTTPConnection("127.0.0.1", port, timeout=15)
            c.request("GET", "/claims")
            assert c.getresponse().status == 403  # answered (refused: no cookie), not stuck
            c.close()
            assert time.monotonic() - start < 5, first
            stop.set()
            dripper.join(5)
            stop.clear()
        time.sleep(0.3)
        err = capsys.readouterr().err
        assert "Traceback" not in err and "unexpected error" not in err, err
        assert support_errors.recent() == []  # a cut connection is not a Mabillon error
    finally:
        stop.set()
        server.shutdown()
        server.server_close()
        t.join(10)


def test_the_idle_timeout_bounds_reading_a_request_never_sending_an_answer(tmp_path, monkeypatch):
    """A browser that stops reading a large download for a while (a Save dialog) still gets all
    of it: the answer is sent with no timeout, and the next request is read with one again."""
    server = make_server(home=tmp_path / "cases", port=0)
    handler = server.RequestHandlerClass
    seen: list[float | None] = []
    real = handler.send_response

    def send_response(self, *a, **kw):  # noqa: ANN001, ANN002, ANN003, ANN202
        seen.append(self.connection.gettimeout())
        return real(self, *a, **kw)

    monkeypatch.setattr(handler, "send_response", send_response)
    port = server.server_address[1]
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()
    try:
        c = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
        c.request("GET", "/claims")
        c.getresponse().read()
        c.close()
    finally:
        server.shutdown()
        server.server_close()
        t.join(10)
    assert seen and all(timeout is None for timeout in seen)


def test_an_upload_that_stalls_is_not_filed_as_a_mabillon_error(tmp_path, monkeypatch):
    """An upload whose body stops coming for `timeout` seconds is a browser that went quiet,
    not a Mabillon failure: nothing goes into the bug report's error list."""
    from core.support import errors as support_errors

    case = cases.create_case(tmp_path / "cases", "Synthetic stalled upload", EXPERT)
    server = make_server(case.db, port=0, expert=EXPERT)  # an open case takes uploads
    monkeypatch.setattr(server.RequestHandlerClass, "timeout", 1)
    port = server.server_address[1]
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()
    support_errors.clear()
    try:
        c = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
        c.request("GET", f"{OPEN_PATH}?key={server.key.value}")  # type: ignore[attr-defined]
        r = c.getresponse()
        r.read()
        cookie = r.getheader("Set-Cookie", "").split(";", 1)[0]
        c.close()
        raw = socket.create_connection(("127.0.0.1", port))
        raw.settimeout(10)
        raw.sendall(
            b"POST /case/import HTTP/1.1\r\nHost: 127.0.0.1:%d\r\nCookie: %s\r\n"
            b"Content-Type: multipart/form-data; boundary=b\r\nContent-Length: 100000\r\n\r\n"
            b'--b\r\nContent-Disposition: form-data; name="file"; filename="x.xlsx"\r\n\r\nPK'
            % (port, cookie.encode())
        )
        start = time.monotonic()
        try:
            answer = raw.recv(65536)  # whatever the screen answers, once it gives up on the body
        except OSError:
            answer = b""
        raw.close()
        time.sleep(0.2)
        assert time.monotonic() - start >= 0.9, answer[:200]  # it did wait for the body
        assert support_errors.recent() == []
    finally:
        server.shutdown()
        server.server_close()
        t.join(10)


@POSIX
def test_tightening_never_stops_the_screen_on_a_folder_it_cannot_read(tmp_path, monkeypatch):
    """Tightening is best effort: a backups folder or case this account cannot read leaves the
    screen starting as before."""
    home = tmp_path / "Mabillon" / "cases"
    cases.create_case(home, "Synthetic readable", EXPERT)
    (tmp_path / "Mabillon" / "backups" / "x-backup-1").mkdir(parents=True)
    real_is_file = Path.is_file

    def refused(self: Path, *a, **kw) -> bool:  # noqa: ANN002, ANN003
        if "backup" in self.name or self.parent.name.endswith("-backup-1"):
            raise PermissionError("synthetic: this account cannot search it")
        return real_is_file(self, *a, **kw)

    monkeypatch.setattr(Path, "is_file", refused)
    App(home=home, port=8765, model_check=None)  # starts; nothing raised


# ---------------------------------------------------------------- owner-only case folders


@POSIX
def test_a_case_its_inputs_key_file_and_backup_are_this_accounts_alone(
    tmp_path,
    inputs,  # noqa: F811
    monkeypatch,
):
    monkeypatch.setenv("HOME", str(tmp_path))  # ~/Mabillon/cases is Mabillon's own folder
    home = tmp_path / "Mabillon" / "cases"
    case = cases.create_case(home, "Synthetic owner only", EXPERT, passphrase=PASS)
    _import(case, inputs["item1"], "report")
    assert _mode(case.folder) == 0o700
    assert _mode(case.inputs) == 0o700
    assert _mode(encryption.key_path(case.db)) == 0o600
    for f in case.inputs.iterdir():
        assert _mode(f) == 0o400, f.name
    made = backup.back_up(case, EXPERT, clock=lambda: NOW)
    assert _mode(made.folder) == 0o700 and _mode(made.folder.parent) == 0o700
    assert _mode(home) == 0o700  # no other account lists the case names


@POSIX
def test_cases_and_backups_made_before_are_tightened_when_the_screen_starts(
    tmp_path,
    inputs,  # noqa: F811
    monkeypatch,
):
    """Cases and backups made before folders were owner-only, listed or never opened, are
    tightened when the screen starts: folders 0700, key file 0600, inputs 0400."""
    monkeypatch.setenv("HOME", str(tmp_path))
    home = tmp_path / "Mabillon" / "cases"
    case = cases.create_case(home, "Synthetic older case", EXPERT, passphrase=PASS)
    _import(case, inputs["item1"], "report")
    made = backup.back_up(case, EXPERT, clock=lambda: NOW)
    key = encryption.key_path(case.db)
    for folder in (home, case.folder, case.inputs, made.folder, made.folder.parent):
        folder.chmod(0o755)  # as an older version left them
    key.chmod(0o644)
    for f in case.inputs.iterdir():
        f.chmod(0o444)
    App(home=home, port=8765, model_check=None)  # the screen starts; nothing is opened
    for folder in (home, case.folder, case.inputs, made.folder, made.folder.parent):
        assert _mode(folder) == 0o700, folder
    assert _mode(key) == 0o600
    assert all(_mode(f) == 0o400 for f in case.inputs.iterdir())


@POSIX
def test_folders_mabillon_does_not_own_keep_their_permissions(tmp_path, inputs, monkeypatch):  # noqa: F811
    """`serve --db` on a database in a shared folder, a cases folder the expert named (empty or
    not), a backup folder the expert named, and a folder a case link points to are never made
    owner-only."""
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    shared = tmp_path / "shared"
    shared.mkdir(mode=0o755)
    shared.chmod(0o755)
    run_pipeline.build_case("case01", shared / "case01.db").close()
    app = App(shared / "case01.db", port=8765, model_check=None)
    assert app.case is not None and _mode(shared) == 0o755

    home = tmp_path / "Documents"
    home.mkdir()
    (home / "notes.txt").write_text("not a case")
    home.chmod(0o755)
    case = cases.create_case(home, "Synthetic in documents", EXPERT)
    App(home=home, port=8765, model_check=None)
    assert _mode(home) == 0o755 and _mode(case.folder) == 0o700

    team = tmp_path / "Shared" / "Cases"  # empty, meant for the team
    team.mkdir(parents=True)
    team.chmod(0o755)
    older = cases.create_case(team, "Synthetic team case", EXPERT)
    older.folder.chmod(0o755)  # shared on purpose, before this version
    App(home=team, port=8765, model_check=None)
    assert _mode(team) == 0o755 and _mode(older.folder) == 0o755

    own = tmp_path / "home" / "Mabillon" / "cases"  # Mabillon's own folder, with a linked case
    cases.create_case(own, "Synthetic own", EXPERT)
    elsewhere = tmp_path / "external" / "linked-case"
    linked = cases.create_case(tmp_path / "external", "Synthetic linked", EXPERT)
    linked.folder.rename(elsewhere)
    elsewhere.chmod(0o755)
    (own / "linked-case").symlink_to(elsewhere, target_is_directory=True)
    App(home=own, port=8765, model_check=None)
    assert _mode(own) == 0o700 and _mode(elsewhere) == 0o755

    named = tmp_path / "Desktop"
    named.mkdir()
    (named / "photo.jpg").write_bytes(b"synthetic")
    named.chmod(0o755)
    made = backup.back_up(case, EXPERT, root=named, clock=lambda: NOW)
    assert _mode(named) == 0o755 and _mode(made.folder) == 0o700


def test_an_encrypted_import_whose_copy_cannot_be_renamed_says_so(tmp_path, inputs, monkeypatch):  # noqa: F811
    """If the random rename of an encrypted case's copy fails, the import still stands, and the
    examiner is told the copy kept its uploaded name, instead of the name sitting there unseen."""
    case = cases.create_case(tmp_path / "cases", "Synthetic rename", EXPERT, passphrase=PASS)
    real_replace = cases.os.replace

    def refuse_hidden(src, dst, *a, **kw):
        if Path(dst).name.startswith(cases.HIDDEN_PREFIX):
            raise PermissionError("synthetic: the rename is refused")
        return real_replace(src, dst, *a, **kw)

    monkeypatch.setattr(cases.os, "replace", refuse_hidden)
    got = _import(case, inputs["item1"], "report")
    assert got.path.name == "item1.xlsx" and got.path.exists()
    assert "kept its name (item1.xlsx)" in got.summary


def test_the_no_window_fallback_prints_no_screen_key(tmp_path, monkeypatch, capsys):
    """With no window, the app prints the screen's address. The apps keep what it prints in
    Mabillon.log, so the printed address carries no launch key; only the browser gets the keyed
    link."""
    from cli import main as cli_main
    from ui import window

    server = make_server(home=tmp_path / "cases", port=0)
    opened: list[str] = []
    monkeypatch.setattr(window, "show", lambda *a, **kw: False)
    monkeypatch.setattr(cli_main, "_no_console_on_windows", lambda: False)
    monkeypatch.setattr(cli_main, "_open_in_browser", opened.append)
    monkeypatch.setattr(cli_main, "_serve_until_stopped", lambda *a, **kw: None)
    try:
        assert cli_main._serve_in_window(server, server.key, "test") == 0  # type: ignore[attr-defined]
    finally:
        server.server_close()
    out = capsys.readouterr()
    secret = server.key.value  # type: ignore[attr-defined]
    assert opened and secret in opened[0]
    assert secret not in out.out + out.err


def test_the_no_window_fallback_prints_the_link_when_no_browser_opens(
    tmp_path, monkeypatch, capsys
):
    """With no browser either (a headless or WSL session), the keyed link is the only way in,
    so it is printed; an address without the key would only be refused."""
    from cli import main as cli_main
    from ui import window

    server = make_server(home=tmp_path / "cases", port=0)
    monkeypatch.setattr(window, "show", lambda *a, **kw: False)
    monkeypatch.setattr(cli_main, "_no_console_on_windows", lambda: False)
    monkeypatch.setattr(cli_main, "_open_in_browser", lambda link: False)
    monkeypatch.setattr(cli_main, "_serve_until_stopped", lambda *a, **kw: None)
    try:
        assert cli_main._serve_in_window(server, server.key, "test") == 0  # type: ignore[attr-defined]
    finally:
        server.server_close()
    assert server.key.value in capsys.readouterr().out  # type: ignore[attr-defined]


def test_a_key_file_asking_for_costlier_key_derivation_is_refused_unread(tmp_path):
    db = tmp_path / "case.db"
    encryption.create_key(db, PASS)
    kf = encryption.read_key_file(encryption.key_path(db))
    assert encryption.open_key_file(kf, PASS)  # Mabillon's own settings open
    for costly in ({"n": 1 << 24}, {"r": 64}, {"p": 16}, {"n": 3}):
        bad = kf.model_copy(
            update={
                "wraps": [
                    w.model_copy(update={"kdf": w.kdf.model_copy(update=costly)}) for w in kf.wraps
                ]
            }
        )
        with pytest.raises(encryption.EncryptionError, match="settings Mabillon never writes"):
            encryption.open_key_file(bad, PASS)


# ---------------------------------------------------------------- the keys stay put


def _get(app: App, path: str, **query: str):  # noqa: ANN202
    return app.handle(Request("GET", path, dict(query), {"host": "127.0.0.1:8765"}))


def test_the_api_key_and_recovery_key_appear_nowhere_outside_their_sealed_places(
    tmp_path,
    inputs,  # noqa: F811 - the module fixture
    capfd,
):
    api_key = "sk-ant-test-" + "q7Zx" * 10
    case = cases.create_case(tmp_path / "cases", "Synthetic keys", EXPERT, passphrase=PASS)
    recovery = cases.recovery_key_for(case)
    assert recovery
    cloud_llm.save_key(api_key, path=tmp_path / "cloud.json", case_db=case.db)
    assert not (tmp_path / "cloud.json").exists()  # sealed in the case, not the plain file
    assert cloud_llm.case_key(case.db) == api_key
    _import(case, inputs["item1"], "report")
    made = backup.back_up(case, EXPERT, root=tmp_path / "backups", clock=lambda: NOW)
    # A bundle needs a finished audit: synthetic case01, encrypted, with its own sealed key.
    audited = tmp_path / "audited"
    audited.mkdir()
    encryption.create_key(audited / "case01.db", PASS)
    spec = run_pipeline.assumption_sheet("case01")
    run_pipeline.run_once("case01", "model-free", "none", audited, spec, "simulated")
    cloud_llm.save_key(api_key, path=tmp_path / "cloud.json", case_db=audited / "case01.db")
    conn = connect(audited / "case01.db")
    try:
        bundle = export_bundle(
            conn,
            tmp_path / "bundle.mabillon",
            EXPERT,
            counsel_confirmed=True,
            encrypted_case=True,
            passphrase=PASS,
            clock=lambda: NOW,
        )
    finally:
        conn.close()
    app = App(home=tmp_path / "cases", port=8765, model_check=None)
    app.case = case
    report = _get(app, "/help/bug-report.json").body
    out, err = capfd.readouterr()
    secrets_ = {
        "API key": api_key.encode(),
        "recovery key": recovery.encode(),
        "recovery key, bare": recovery.replace("-", "").encode(),
    }
    places = {
        "streams": (out + err).encode(),
        "bug report": report,
        **{
            str(f.relative_to(tmp_path)): f.read_bytes() for f in tmp_path.rglob("*") if f.is_file()
        },
    }
    assert bundle.path.exists() and made.folder.is_dir()
    hits = [
        (what, where) for what, s in secrets_.items() for where, raw in places.items() if s in raw
    ]
    assert hits == []
    sealed = encryption.secret_path(case.db, cloud_llm.CASE_SECRET)
    assert sealed.exists() and json.loads(sealed.read_text())["sealed"]
