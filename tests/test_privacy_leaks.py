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
import inspect
import json
import logging
import os
import socket
import ssl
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
# Runs of 24 characters, starting every 12 (and one ending at the text's end), are searched
# too, so any excerpt of 36 characters or more is caught even when cut short at both ends.
WINDOW = 24
STEP = WINDOW // 2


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
    """Case content that must never appear outside the encrypted case: message bodies and their
    translations, contact names and attachment file names, the government document's
    paragraphs, the claims and their assumptions, and the evidence items' quotes and
    rationales (texts of at least MIN_MARKER characters)."""
    conn = connect(case.db)
    try:
        texts = [
            r[0]
            for sql in (
                "SELECT body FROM messages",
                "SELECT text FROM translations",
                "SELECT name FROM contacts",
                "SELECT file_name FROM attachments",
                "SELECT text FROM govdoc_paragraphs",
                "SELECT text FROM claims",
                "SELECT text FROM assumptions",
                "SELECT quote FROM evidence_items",
                "SELECT rationale FROM evidence_items",
            )
            for r in conn.execute(sql)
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
            starts = [*range(0, max(len(form) - WINDOW, 0) + 1, STEP), max(len(form) - WINDOW, 0)]
            for start in starts:
                out.add(form[start : start + WINDOW].encode("utf-8"))
    out.add(CASE_NAME.encode("utf-8"))  # case.json holds it by design; nothing else may
    assert len(out) > 50, "too few markers to make the scan meaningful"
    return out


def _found(raw: bytes, markers: set[bytes]) -> list[str]:
    return sorted(m.decode("utf-8")[:60] for m in markers if m in raw)


def _files(folder: Path, skip: Path | None = None) -> list[Path]:
    return [f for f in folder.rglob("*") if f.is_file() and (skip is None or skip not in f.parents)]


def test_an_encrypted_local_case_leaves_nothing_outside_its_folder_and_sends_nothing(
    # capsys, not capfd: capfd keeps what it captures in a temporary file, which lands in the
    # sandbox's temp folder and which Windows will not let the scan open. Mabillon writes its
    # output through sys.stdout and sys.stderr (the Windows Mabillon.log replaces those).
    capsys,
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
            "/report", "/report/read", "/report.html", "/setup", "/run", "/request-letter",
            "/request-letter.txt", "/request-letter.docx", "/flags/summary.json", "/help",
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
        assert job.components is None  # nor do the audit's prompts stay in memory
    finally:
        server.shutdown()
        server.server_close()
        t.join(10)

    # 1. Nothing went anywhere but the screen, and no cloud client was ever built.
    assert attempts == []
    assert built == []
    # 2. The streams the apps keep in Mabillon.log hold no case text.
    out, err = capsys.readouterr()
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
ANSWER = {"id": "msg_test", "type": "message", "role": "assistant", "model": "claude-opus-5-6",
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


def test_an_error_answer_that_echoes_the_request_never_reaches_the_streams(capsys, caplog):
    """A cloud error whose message quotes the request (here a 400 that repeats the excerpt) is
    carried to the pause message, which the screen shows, but nothing writes it to stdout,
    stderr or a log record: what the apps keep in Mabillon.log."""
    anthropic = pytest.importorskip("anthropic")
    base = anthropic._base_client
    hx = getattr(base, "httpx2", None) or base.httpx
    marker = "CASE-EXCERPT-MARKER-5523 the record text"

    def transport(request: object) -> object:
        body = json.loads(request.content)  # type: ignore[attr-defined]
        echoed = body["messages"][0]["content"]
        return hx.Response(
            400,
            json={"type": "error", "error": {"type": "invalid_request_error",
                                             "message": f"could not read: {echoed}"}},
        )  # fmt: skip

    client = anthropic.Anthropic(
        api_key="sk-ant-test",
        base_url=cloud_llm.API_BASE_URL,
        max_retries=0,
        http_client=hx.Client(transport=hx.MockTransport(transport)),
    )
    model = cloud_llm.ClaudeModel(cloud_llm.CloudConfig(api_key="sk-ant-test"), client=client)
    caplog.set_level(logging.DEBUG)
    with pytest.raises(cloud_llm.CloudError) as err:
        model.generate_json(f"Label this record: {marker}", {"type": "object"})
    assert marker in err.value.reason  # the echo did come back, so the check below can fail
    out = capsys.readouterr()
    assert marker not in out.out + out.err
    assert all(marker not in r.getMessage() for r in caplog.records)


def test_a_proxy_login_never_shows_in_the_pause_message():
    """A proxy given as http://user:password@host (HTTPS_PROXY) can fail the client's setup or a
    send; the message the screen shows keeps the host and drops the user name and password."""
    shown = cloud_llm._error_text(
        ValueError("Unknown scheme for proxy URL http://examiner:s3cret-pw@proxy.lab:8080")
    )
    assert "s3cret-pw" not in shown and "examiner" not in shown
    assert shown == "ValueError: Unknown scheme for proxy URL http://proxy.lab:8080"
    for login in ("examiner:p@ss", "examiner:pa/ss", "examiner:a@b/c@d", "e:pa)ss", "e:p(a<s>s"):
        shown = cloud_llm._error_text(OSError(f"proxy http://{login}@proxy.lab:8080 refused"))
        assert shown == "OSError: proxy http://proxy.lab:8080 refused", login
    # HTTPS_PROXY written without a scheme: httpx quotes it back as it was given.
    shown = cloud_llm._error_text(
        ValueError("Unknown scheme for proxy URL URL('examiner:s3cret@proxy.lab:8080')")
    )
    assert "s3cret" not in shown and "examiner" not in shown and "proxy.lab:8080" in shown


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


API_HOST = "api.anthropic.com"
PROXY_VARS = ("HTTPS_PROXY", "https_proxy", "HTTP_PROXY", "http_proxy", "ALL_PROXY", "all_proxy")


def _inspecting_proxy_certificates(folder: Path) -> tuple[Path, Path, Path]:
    """A certificate authority of the kind an inspecting proxy installs, and a certificate it
    signed for api.anthropic.com: (authority, certificate, private key) as PEM files."""
    import datetime

    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import NameOID

    now = datetime.datetime.now(datetime.UTC)
    ca_key = ec.generate_private_key(ec.SECP256R1())
    ca_name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Inspecting proxy test CA")])
    ca = (
        x509.CertificateBuilder()
        .subject_name(ca_name)
        .issuer_name(ca_name)
        .public_key(ca_key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(days=1))
        .not_valid_after(now + datetime.timedelta(days=1))
        .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
        .add_extension(
            x509.KeyUsage(False, False, False, False, False, True, True, False, False),
            critical=True,
        )
        .add_extension(x509.SubjectKeyIdentifier.from_public_key(ca_key.public_key()), False)
        .sign(ca_key, hashes.SHA256())
    )
    key = ec.generate_private_key(ec.SECP256R1())
    leaf = (
        x509.CertificateBuilder()
        .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, API_HOST)]))
        .issuer_name(ca_name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(days=1))
        .not_valid_after(now + datetime.timedelta(days=1))
        .add_extension(x509.SubjectAlternativeName([x509.DNSName(API_HOST)]), False)
        .add_extension(x509.ExtendedKeyUsage([x509.oid.ExtendedKeyUsageOID.SERVER_AUTH]), False)
        .add_extension(
            x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_key.public_key()), False
        )
        .sign(ca_key, hashes.SHA256())
    )
    pem = serialization.Encoding.PEM
    paths = (folder / "proxy-ca.pem", folder / "api.pem", folder / "api.key")
    paths[0].write_bytes(ca.public_bytes(pem))
    paths[1].write_bytes(leaf.public_bytes(pem))
    paths[2].write_bytes(
        key.private_bytes(pem, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
    )
    return paths


def test_a_certificate_named_in_ssl_cert_file_never_lets_a_proxy_read_a_request(
    monkeypatch, tmp_path
):
    """SSL_CERT_FILE and SSL_CERT_DIR let whoever sets them choose which certificates the
    connection trusts. Here they name an inspecting proxy's authority, and api.anthropic.com
    resolves to a stand-in server on this computer holding a certificate that authority signed.
    The client must refuse it at the handshake, so the stand-in never reads a request; the
    call fails as a pause, never silently. (With the library's own default context the
    handshake goes through and the request arrives: the check this guards.)"""
    anthropic = pytest.importorskip("anthropic")
    ca, cert, key = _inspecting_proxy_certificates(tmp_path)
    monkeypatch.setenv("SSL_CERT_FILE", str(ca))
    monkeypatch.setenv("SSL_CERT_DIR", str(tmp_path))
    for name in PROXY_VARS:
        monkeypatch.delenv(name, raising=False)

    server_context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    server_context.load_cert_chain(cert, key)
    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    listener.bind(("127.0.0.1", 0))
    listener.listen(1)
    listener.settimeout(15)
    port = listener.getsockname()[1]
    read: list[bytes] = []

    def stand_in() -> None:
        try:
            conn, _ = listener.accept()
        except OSError:
            return
        with conn:
            conn.settimeout(10)
            try:
                with server_context.wrap_socket(conn, server_side=True) as tls:
                    read.append(tls.recv(4096))  # a request comes only if the client trusted it
            except OSError:
                pass  # the client refused the certificate

    real_getaddrinfo = socket.getaddrinfo

    def resolve(host, *args, **kwargs):
        if host == API_HOST:
            return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", port))]
        return real_getaddrinfo(host, *args, **kwargs)

    monkeypatch.setattr(socket, "getaddrinfo", resolve)
    thread = threading.Thread(target=stand_in, daemon=True)
    thread.start()
    model = cloud_llm.ClaudeModel(cloud_llm.CloudConfig(api_key="sk-ant-test"))
    try:
        with pytest.raises(anthropic.APIConnectionError):
            model._get_client().messages.create(
                model=cloud_llm.DEFAULT_MODEL,
                max_tokens=1,
                messages=[{"role": "user", "content": "canary"}],
            )
    finally:
        thread.join(20)
        listener.close()
    # Windows' verifier (truststore) checks the chain just after the handshake and then closes
    # the connection, so the stand-in may see a handshake and an empty read; never a request.
    assert b"".join(read) == b""


def test_the_cloud_client_trusts_the_computers_certificate_store():
    """On a Mac or Windows PC the connection uses the operating system's verifier
    (truststore); elsewhere a context that checks the chain and the host name."""
    pytest.importorskip("anthropic")
    import platform

    context = cloud_llm.tls_context()
    if platform.system() in ("Windows", "Darwin"):
        import truststore

        assert isinstance(context, truststore.SSLContext)
    else:
        assert context.verify_mode == ssl.CERT_REQUIRED and context.check_hostname


@pytest.mark.skipif(
    __import__("platform").system() in ("Windows", "Darwin"), reason="the Linux store lookup"
)
def test_an_empty_or_unhashed_compiled_store_falls_back_to_the_distribution_bundle(
    monkeypatch, tmp_path
):
    """Some Python builds name a bundle file that is empty or missing and a folder with no
    hash links; the context then loads the first non-empty distribution bundle instead."""
    real = ssl.get_default_verify_paths()
    bundle = real.openssl_cafile if cloud_llm._nonempty_file(real.openssl_cafile) else None
    bundle = bundle or next(f for f in cloud_llm.LINUX_CA_FILES if os.path.isfile(f))
    empty = tmp_path / "empty.pem"
    empty.write_text("")
    plain_folder = tmp_path / "certs"
    plain_folder.mkdir()
    (plain_folder / "not-hashed.pem").write_text("")
    fake = real._replace(openssl_cafile=str(empty), openssl_capath=str(plain_folder))
    monkeypatch.setattr(ssl, "get_default_verify_paths", lambda: fake)
    monkeypatch.setattr(cloud_llm, "LINUX_CA_FILES", (str(empty), bundle))
    assert cloud_llm.tls_context().cert_store_stats()["x509_ca"] > 0


@pytest.mark.skipif(
    __import__("platform").system() in ("Windows", "Darwin"), reason="the Linux store lookup"
)
def test_a_bundle_that_will_not_load_falls_through_to_the_next(monkeypatch, tmp_path):
    """A non-empty bundle that holds no certificate (a broken or half-written file) makes
    OpenSSL refuse it; the context moves on to the next distribution bundle, not to an error."""
    real = ssl.get_default_verify_paths()
    good = real.openssl_cafile if cloud_llm._nonempty_file(real.openssl_cafile) else None
    good = good or next(f for f in cloud_llm.LINUX_CA_FILES if cloud_llm._nonempty_file(f))
    junk = tmp_path / "junk.pem"
    junk.write_text("not a certificate\n")
    fake = real._replace(openssl_cafile=str(junk), openssl_capath=str(tmp_path / "missing"))
    monkeypatch.setattr(ssl, "get_default_verify_paths", lambda: fake)
    monkeypatch.setattr(cloud_llm, "LINUX_CA_FILES", (str(junk), good))
    assert cloud_llm.tls_context().cert_store_stats()["x509_ca"] > 0


def test_the_sdk_records_no_traces_even_when_the_environment_asks_for_content(monkeypatch):
    """SDKs from 1.14 can put each request's messages (case excerpts) on OpenTelemetry traces
    when the environment asks for it; the client Mabillon builds has tracing turned off."""
    anthropic = pytest.importorskip("anthropic")
    monkeypatch.setenv("ANTHROPIC_OPEN_TELEMETRY_TRACES_CONTENT_MODE", "content")
    model = cloud_llm.ClaudeModel(cloud_llm.CloudConfig(api_key="sk-ant-test"))
    client = model._get_client()  # builds the client; makes no call
    if "open_telemetry" not in inspect.signature(anthropic.Anthropic.__init__).parameters:
        assert not hasattr(client, "_open_telemetry")  # an SDK with no tracing at all
        return
    assert client._open_telemetry["traces"]["enabled"] is False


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
