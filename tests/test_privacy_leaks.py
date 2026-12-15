"""Leak audit: what an encrypted case leaves outside its own folder, and what goes on the wire.

docs/SECURITY_PRIVACY.md promises that an encrypted case keeps its content in the case folder,
encrypted; that a case on this computer sends nothing; that cloud AI is used only for a case the
expert opted in; and that no log, bug report or crash file carries case content. The tests in
test_encryption.py look inside the case folder. These look everywhere else a run can write:
the error and output streams (which the Mac app and the Windows shortcuts keep in a plain
Mabillon.log), the home folder, the temporary folder, and the network.

The run goes through the real screen server on 127.0.0.1, as an examiner's browser would:
a new encrypted case, three uploads, claims, owners, a full audit on the stand-in labeler,
every page, the report and the bug report, then lock. Every socket connect and name lookup to
anywhere but that server is refused and recorded.
"""

from __future__ import annotations

import html
import http.client
import json
import logging
import os
import socket
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

import pytest

from core.casework import cases, jobs
from core.claims.propose import load_paragraphs
from core.contracts import GoldClaim
from core.db import connect
from core.llm import cloud as cloud_llm
from eval import run_pipeline
from eval.run_eval import load_jsonl
from tests.test_start_case import (
    Supports,
    _spec,
    components_for,
    extractor_for,
    inputs,  # noqa: F401 - the module fixture
    multipart,
    wait,
)
from ui.server import make_server

ROOT = Path(__file__).resolve().parents[1]
PASS = "correct horse battery staple"
CASE_NAME = "Synthetic leak audit"
MIN_MARKER = 20  # shorter texts can occur by chance in page markup or library output
WINDOW = 24  # every 24-character run of a marker is searched too, to catch cut-short excerpts


class Refused(OSError):
    pass


@pytest.fixture
def sandbox(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict[str, Path]:
    """A home folder and a temporary folder of the test's own, so every file a run writes
    outside the case can be found; jobs.SPEED_FILE was resolved at import, so it moves too."""
    home, tmp = tmp_path / "home", tmp_path / "tmp"
    home.mkdir()
    tmp.mkdir()
    for var in ("HOME", "USERPROFILE"):
        monkeypatch.setenv(var, str(home))
    monkeypatch.setenv("LOCALAPPDATA", str(home / "AppData" / "Local"))
    for var in ("TMPDIR", "TEMP", "TMP"):
        monkeypatch.setenv(var, str(tmp))
    monkeypatch.setattr(tempfile, "tempdir", str(tmp))
    monkeypatch.setattr(jobs, "SPEED_FILE", home / ".mabillon" / "speed.json")
    return {"home": home, "tmp": tmp}


@pytest.fixture
def no_network(monkeypatch: pytest.MonkeyPatch) -> tuple[list[object], set[tuple[str, int]]]:
    """Refuse and record every connect and lookup except to the loopback addresses in
    `allowed` (the screen server, added once it is bound)."""
    attempts: list[object] = []
    allowed: set[tuple[str, int]] = set()
    real_connect = socket.socket.connect
    real_getaddrinfo = socket.getaddrinfo

    def connect(self: socket.socket, address: object) -> None:
        if isinstance(address, tuple) and tuple(address[:2]) in allowed:
            return real_connect(self, address)
        attempts.append(("connect", address))
        raise Refused(f"network call attempted: {address!r}")

    def connect_ex(self: socket.socket, address: object) -> int:
        attempts.append(("connect_ex", address))
        raise Refused(f"network call attempted: {address!r}")

    def getaddrinfo(host: object, port: object, *args: object, **kw: object) -> object:
        if (host, port) in allowed:
            return real_getaddrinfo(host, port, *args, **kw)
        attempts.append(("getaddrinfo", host, port))
        raise Refused(f"name lookup attempted: {host!r}")

    monkeypatch.setattr(socket.socket, "connect", connect)
    monkeypatch.setattr(socket.socket, "connect_ex", connect_ex)
    monkeypatch.setattr(socket, "getaddrinfo", getaddrinfo)
    return attempts, allowed


class Browser:
    """A minimal browser for the screen: keeps the launch cookie, sends the form token."""

    def __init__(self, server: object) -> None:
        self.server = server
        self.port = server.server_address[1]  # type: ignore[attr-defined]
        self.app = server.app  # type: ignore[attr-defined]
        key = server.key  # type: ignore[attr-defined]
        self.cookie = f"{key.cookie_name}={key.value}"

    def send(self, method: str, path: str, body: bytes = b"", ctype: str = "") -> tuple[int, bytes]:
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=60)
        headers = {"Cookie": self.cookie}
        if ctype:
            headers["Content-Type"] = ctype
        try:
            c.request(method, path, body=body or None, headers=headers)
            r = c.getresponse()
            return r.status, r.read()
        finally:
            c.close()

    def get(self, path: str) -> tuple[int, bytes]:
        return self.send("GET", path)

    def post(self, path: str, **form: str) -> tuple[int, bytes]:
        from urllib.parse import urlencode

        form.setdefault("token", self.app.token)
        body = urlencode(form).encode()
        return self.send("POST", path, body, "application/x-www-form-urlencoded")

    def upload(self, path: Path, kind: str) -> int:
        body, ctype = multipart(
            {"token": self.app.token, "kind": kind}, path.name, path.read_bytes()
        )
        return self.send("POST", "/case/import", body, ctype)[0]


def _markers(case: cases.Case) -> set[bytes]:
    """Case content that must never appear outside the encrypted case: message and other record
    text, the government document's paragraphs and the claims' words."""
    conn = connect(case.db)
    try:
        texts = [
            *(r[0] for r in conn.execute("SELECT body FROM messages WHERE body IS NOT NULL")),
            *(r[0] for r in conn.execute("SELECT text FROM govdoc_paragraphs")),
            *(r[0] for r in conn.execute("SELECT text FROM claims")),
        ]
    finally:
        conn.close()
    out: set[bytes] = set()
    for t in texts:
        t = (t or "").strip()
        if len(t) < MIN_MARKER:
            continue
        # The text as stored, and as it would look in JSON or a web page; and windows of it,
        # so a cut-short excerpt in a log line is caught too.
        for form in (t, json.dumps(t)[1:-1], html.escape(t)):
            out.add(form.encode("utf-8"))
            for start in range(0, max(len(form) - WINDOW, 0) + 1, WINDOW):
                out.add(form[start : start + WINDOW].encode("utf-8"))
    out.add(CASE_NAME.encode("utf-8"))  # case.json holds it by design; nothing else may
    assert len(out) > 50, "too few markers to make the scan meaningful"
    return out


def _found(raw: bytes, markers: set[bytes]) -> list[str]:
    return sorted(m.decode("utf-8")[:60] for m in markers if m in raw)


def _files(folder: Path, skip: Path | None = None) -> list[Path]:
    return [f for f in folder.rglob("*") if f.is_file() and (skip is None or skip not in f.parents)]


def test_an_encrypted_local_case_leaves_nothing_outside_its_folder_and_sends_nothing(
    capfd,  # first: pytest keeps what it captures in a temporary file, made before the sandbox
    sandbox,
    no_network,
    inputs,  # noqa: F811 - the module fixture
    monkeypatch,
):
    home, tmp = sandbox["home"], sandbox["tmp"]
    attempts, allowed = no_network
    # A key in the environment and in the settings file, as an examiner who also runs Fast cases
    # would have: a case on this computer must still never build a cloud client.
    monkeypatch.setenv(cloud_llm.KEY_ENV, "sk-ant-test-not-a-real-key")
    settings = home / ".mabillon"
    settings.mkdir()
    (settings / "cloud.json").write_text(json.dumps({"api_key": "sk-ant-test-file-key"}))
    built: list[object] = []
    monkeypatch.setattr(cloud_llm.ClaudeModel, "__init__", lambda *a, **k: built.append(a))

    server = make_server(
        home=home / "Mabillon" / "cases", port=0, name_file=settings / "reviewer.json"
    )
    app = server.app  # type: ignore[attr-defined]
    app.components_for = components_for(Supports())
    app.extractor_for = extractor_for
    app.model_check = None
    port = server.server_address[1]
    allowed.add(("127.0.0.1", port))
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()
    try:
        b = Browser(server)
        assert b.post("/expert", name="Test Expert")[0] == 303
        status, _ = b.post(
            "/case/new", name=CASE_NAME, encrypt="1", passphrase=PASS, passphrase2=PASS
        )
        assert status == 303 and app.case is not None
        case: cases.Case = app.case
        b.post("/case/recovery/done", next="/setup")
        b.post("/cloud/case", mode="local", next="/setup")
        assert b.upload(inputs["affidavit"], "govdoc") == 303
        for sid in ("item1", "item2"):
            assert b.upload(inputs[sid], "report") == 303

        conn = connect(case.db)
        try:
            paras = load_paragraphs(conn)
            gold = load_jsonl(ROOT / "eval/gold/case01/gold.jsonl", GoldClaim)
        finally:
            conn.close()
        for gc in gold:
            para = run_pipeline.paragraph_for(paras, gc)
            b.post(
                "/claim/add", id=gc.claim_id, paragraph=para.id, type=gc.claim_type, text=gc.text
            )
        meta = json.loads((run_pipeline.synthetic_dir("case01") / "case.json").read_text())
        for d in meta["devices"]:
            b.post("/stipulate", device=f"dev:{d['source_id']}", person=d["owner"], next="/setup")
        assert _spec().exists()
        b.post("/audit/start", next="/run")
        job = app.jobs.current
        assert job is not None and job.kind == "audit", app.flash
        wait(job, timeout=120)
        assert job.state == "done", job.message

        markers = _markers(case)
        pages = [
            "/", "/claims", "/claim?id=C05", "/claim/new", "/identities", "/exhibits",
            "/selection", "/timeline", "/gaps", "/log", "/activity", "/activity.csv",
            "/report", "/report.html", "/setup", "/run", "/request-letter",
            "/request-letter.txt", "/flags/summary.json", "/help",
        ]  # fmt: skip
        for path in pages:
            status, _ = b.get(path)
            assert status < 500, path
        status, report = b.get("/help/bug-report.json")
        assert status == 200
        assert _found(report, markers) == [], "the bug report holds case text"
        # While the case is open, before lock and shutdown could tidy anything away.
        for f in _files(home, skip=case.folder) + _files(tmp):
            assert _found(f.read_bytes(), markers) == [], f"{f.name} holds case text while open"
        assert b.post("/case/lock")[0] == 303 and app.case is None
    finally:
        server.shutdown()
        server.server_close()
        t.join(10)

    # 1. Nothing went anywhere but the screen, and no cloud client was ever built.
    assert attempts == []
    assert built == []
    # 2. The streams the apps keep in Mabillon.log hold no case text.
    out, err = capfd.readouterr()
    assert "mabillon serve: GET /claim" in (out + err).splitlines()  # the request log was captured
    streams = (out + err).encode("utf-8")
    assert _found(streams, markers) == []
    # 3. No file outside the case folder holds case text: settings, temporary files, anything.
    outside = _files(home, skip=case.folder) + _files(tmp)
    assert outside, "expected the screen's settings files"
    for f in outside:
        assert _found(f.read_bytes(), markers) == [], f"{f.relative_to(f.anchor)} holds case text"
    # 4. Inside the (now locked) case folder only case.json is readable: it names the case (by
    # design, docs/encryption.md) and holds no other case text.
    for f in _files(case.folder):
        allowed = {CASE_NAME.encode("utf-8")} if f.name == "case.json" else set()
        assert _found(f.read_bytes(), markers - allowed) == [], f"{f.name} holds plain case text"


# ---------------------------------------------------------------- the cloud SDK's own logs


def test_quiet_sdk_logs_raises_a_lowered_level_and_keeps_a_higher_one():
    names = cloud_llm.SDK_LOGGERS
    before = {n: logging.getLogger(n).level for n in names}
    try:
        for n in names:
            logging.getLogger(n).setLevel(logging.DEBUG)  # what ANTHROPIC_LOG=debug does
        logging.getLogger("httpcore").setLevel(logging.ERROR)
        logging.getLogger("httpx2").setLevel(logging.NOTSET)  # would inherit the root's level
        cloud_llm.quiet_sdk_logs()
        for n in names:
            want = logging.ERROR if n == "httpcore" else logging.WARNING
            assert logging.getLogger(n).level == want, n
    finally:
        for n, level in before.items():
            logging.getLogger(n).setLevel(level)


_SDK_RUN = r"""
import sys
import anthropic
try:
    import httpx2 as hx
except ImportError:
    import httpx as hx
from core.llm import cloud

MARKER = "CASE-EXCERPT-MARKER-4471 meet at the north gate"
ANSWER = {"id": "msg_test", "type": "message", "role": "assistant", "model": "claude-opus-5-5",
          "content": [{"type": "text", "text": '{"ok": true}'}], "stop_reason": "end_turn",
          "stop_sequence": None, "usage": {"input_tokens": 1, "output_tokens": 1}}
seen = []

def handler(request):
    seen.append(MARKER in request.content.decode("utf-8"))
    return hx.Response(200, json=ANSWER)

client = anthropic.Anthropic(api_key="sk-ant-test", base_url=cloud.API_BASE_URL, max_retries=0,
                             http_client=hx.Client(transport=hx.MockTransport(handler)))
model = cloud.ClaudeModel(cloud.CloudConfig(api_key="sk-ant-test"), client=client)
out = model.generate_json(MARKER, {"type": "object"})
assert seen == [True] and out.parsed == {"ok": True}, (seen, out)
print("sent and answered")
"""


@pytest.mark.parametrize("level", ["debug", "info"])
def test_anthropic_log_never_writes_a_request_body_to_the_streams(level):
    """ANTHROPIC_LOG is read when the SDK is imported, so this runs in a fresh interpreter. The
    request still goes out (to a stand-in transport) carrying the excerpt; only the logs lose it."""
    pytest.importorskip("anthropic")
    env = {**os.environ, "ANTHROPIC_LOG": level, "PYTHONPATH": str(ROOT)}
    proc = subprocess.run(  # noqa: S603 - this interpreter, a fixed script
        [sys.executable, "-c", _SDK_RUN],
        capture_output=True,
        text=True,
        env=env,
        cwd=ROOT,
        timeout=120,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    assert "sent and answered" in proc.stdout
    assert "CASE-EXCERPT-MARKER-4471" not in proc.stdout + proc.stderr


# ---------------------------------------------------------------- a cloud case, byte for byte

CANARY = "ostrich-ledger canary 7731: this record is in no claim's search"


def _plant_unretrieved_record(conn: object) -> None:
    """A message in a chat of its own, years before anything else in the case: no claim's
    search reaches it, so no request may ever carry it."""
    for table, values in (
        ("threads", {"id": "thr:canary"}),
        (
            "messages",
            {
                "id": "msg:canary",
                "thread_id": "thr:canary",
                "locator": "Chats!canary",
                "ts_utc": "1999-01-01T00:00:00Z",
                "ts_raw": "1/1/1999 0:00:00",
                "body": CANARY,
            },
        ),  # fmt: skip
    ):
        cols = [r[1] for r in conn.execute(f'PRAGMA table_info("{table}")')]  # type: ignore[attr-defined]
        row = dict(
            zip(cols, conn.execute(f'SELECT * FROM "{table}" LIMIT 1').fetchone(), strict=True)
        )  # type: ignore[attr-defined]  # noqa: S608, E501
        row.update(values)
        marks = ", ".join("?" for _ in cols)
        conn.execute(f'INSERT INTO "{table}" VALUES ({marks})', [row[c] for c in cols])  # type: ignore[attr-defined]  # noqa: S608
    conn.commit()  # type: ignore[attr-defined]


def test_a_cloud_case_sends_only_to_anthropic_exactly_what_it_logged_first(tmp_path):
    """The real SDK and ClaudeModel, with a stand-in transport in place of the network (no
    spend): every request goes to api.anthropic.com, its body is the one already in the audit
    log when it leaves, and a record no claim's search reached is never in one."""
    anthropic = pytest.importorskip("anthropic")
    from core import pipeline
    from core.audit import stance as stance_mod
    from core.audit._local_model import SENT_ACTION
    from core.review.audit_log import verify_chain

    base = anthropic._base_client  # the SDK's HTTP library: httpx2 in newer SDKs, else httpx
    hx = getattr(base, "httpx2", None) or base.httpx
    conn = run_pipeline.build_case("case01", tmp_path / "case01.db")
    _plant_unretrieved_record(conn)
    gold = load_jsonl(run_pipeline.gold_path("case01"), GoldClaim)
    sent: list[tuple[str, str, dict]] = []
    unlogged: list[str] = []

    def transport(request: object) -> object:
        body = json.loads(request.content)  # type: ignore[attr-defined]
        logged = [
            json.loads(p)["request"]
            for (p,) in conn.execute(
                "SELECT payload_json FROM audit_log WHERE action = ?", (SENT_ACTION,)
            )
        ]
        if body not in logged:
            unlogged.append(body["messages"][0]["content"][:80])
        sent.append((request.url.host, request.url.path, body))  # type: ignore[attr-defined]
        answer = '{"stance": "unrelated", "quote": "", "rationale": "No."}'
        return hx.Response(
            200,
            json={"id": f"msg_{len(sent)}", "type": "message", "role": "assistant",
                  "model": cloud_llm.DEFAULT_MODEL, "content": [{"type": "text", "text": answer}],
                  "stop_reason": "end_turn", "stop_sequence": None,
                  "usage": {"input_tokens": 1, "output_tokens": 1}},
        )  # fmt: skip

    client = anthropic.Anthropic(
        api_key="sk-ant-test",
        base_url=cloud_llm.API_BASE_URL,
        max_retries=0,
        http_client=hx.Client(transport=hx.MockTransport(transport)),
    )
    model = cloud_llm.ClaudeModel(cloud_llm.CloudConfig(api_key="sk-ant-test"), client=client)
    comps = run_pipeline.model_free_components(conn, run_pipeline.assumption_sheet("case01"), gold)
    comps.labeler = stance_mod.create(conn, cloud_model=model)
    comps.model_runs = (
        *[m for m in comps.model_runs if m.purpose != "stance"],
        *comps.labeler.model_runs,
    )
    pipeline.run_audit(conn, comps)

    assert len(sent) > 100, "the audit should ask the cloud model about many records"
    assert {(host, path) for host, path, _ in sent} == {("api.anthropic.com", "/v1/messages")}
    assert unlogged == [], "a request left before its audit-log entry was written"
    logged = [
        json.loads(p)["request"]
        for (p,) in conn.execute(
            "SELECT payload_json FROM audit_log WHERE action = ? ORDER BY seq", (SENT_ACTION,)
        )
    ]
    assert logged == [body for _, _, body in sent]  # byte for byte, in order, nothing extra
    assert not any(CANARY in json.dumps(body) for _, _, body in sent)
    assert "sk-ant-test" not in json.dumps(logged)  # the key travels in a header only
    assert verify_chain(conn)


def test_the_cloud_client_ignores_a_certificate_file_named_in_the_environment(monkeypatch):
    """SSL_CERT_FILE lets whoever sets it choose which certificates the connection trusts, so a
    proxy could read the requests. The client is built without it (a missing file named there
    would stop the SDK's default client from building at all)."""
    pytest.importorskip("anthropic")
    monkeypatch.setenv("SSL_CERT_FILE", str(ROOT / "no-such-folder" / "proxy-ca.pem"))
    monkeypatch.setenv("SSL_CERT_DIR", str(ROOT / "no-such-folder"))
    model = cloud_llm.ClaudeModel(cloud_llm.CloudConfig(api_key="sk-ant-test"))
    model.prepare()  # builds the client; a CloudError here means the variable was read


def test_the_cloud_client_trusts_the_computers_certificate_store():
    """The docs say certificates come from the computer's own store. httpx2 before 2.3 used a
    bundled certifi file instead, so pyproject.toml asks for 2.3 or later; on a Mac or Windows
    PC the context the client builds is the operating system's (truststore)."""
    pytest.importorskip("anthropic")
    import importlib.metadata
    import platform

    import httpx2

    major, minor = (int(part) for part in importlib.metadata.version("httpx2").split(".")[:2])
    assert (major, minor) >= (2, 3)
    context = httpx2.create_ssl_context(trust_env=False)
    if platform.system() in ("Windows", "Darwin"):
        import truststore

        assert isinstance(context, truststore.SSLContext)


def test_a_proxy_set_in_https_proxy_is_still_used_for_the_tunnel(monkeypatch):
    """Ignoring SSL_CERT_FILE must not also drop the firm's proxy: with HTTPS_PROXY pointing at
    a stand-in proxy on this computer, the client asks it for a tunnel to api.anthropic.com.
    The stand-in refuses, so nothing goes further and the call fails as a pause, never silently."""
    pytest.importorskip("anthropic")
    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    listener.bind(("127.0.0.1", 0))
    listener.listen(1)
    seen: list[bytes] = []

    def proxy() -> None:
        try:
            conn, _ = listener.accept()
        except OSError:
            return  # nobody came: `seen` stays empty and the test fails below
        with conn:
            conn.settimeout(10)
            data = b""
            while b"\r\n\r\n" not in data:
                chunk = conn.recv(4096)
                if not chunk:
                    break
                data += chunk
            seen.append(data)
            conn.sendall(b"HTTP/1.1 502 Bad Gateway\r\nContent-Length: 0\r\n\r\n")

    listener.settimeout(15)  # a client that never comes to the proxy fails the test, not hangs
    t = threading.Thread(target=proxy, daemon=True)
    t.start()
    real_getaddrinfo = socket.getaddrinfo

    def loopback_only(host: object, *args: object, **kw: object) -> object:
        if host != "127.0.0.1":  # a client that skipped the proxy would look up the API here
            raise OSError(f"name lookup attempted: {host!r}")
        return real_getaddrinfo(host, *args, **kw)

    monkeypatch.setattr(socket, "getaddrinfo", loopback_only)
    for var in ("NO_PROXY", "no_proxy", "ALL_PROXY", "all_proxy", "http_proxy", "https_proxy"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("HTTPS_PROXY", f"http://127.0.0.1:{listener.getsockname()[1]}")
    model = cloud_llm.ClaudeModel(cloud_llm.CloudConfig(api_key="sk-ant-test"))
    try:
        with pytest.raises(cloud_llm.CloudError):
            model.generate_json("no case data", {"type": "object"})
    finally:
        t.join(10)
        listener.close()
    assert seen and seen[0].startswith(b"CONNECT api.anthropic.com:443 "), seen
