"""`mabillon serve`: the expert review screen on this computer only.

The standard library's HTTP server, bound to 127.0.0.1 and nothing else, handling one request
at a time (one SQLite connection per request). Every request must carry this launch's screen key
(ui/screen_key.py) before ui/app.py sees it. A background audit or claim proposal runs in its
own thread with its own connection (core/casework/jobs.py). It never opens an outbound
connection; ui/app.py does all the work. File uploads (multipart/form-data) are streamed to the
case folder, never held in memory (ui/upload.py).
"""

from __future__ import annotations

import sys
import threading
import time
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import parse_qsl, urlsplit

from account.flow import DONE_PATH
from account.session import SignIn
from core.support import errors as support_errors
from ui import downloads
from ui.account_page import done_page
from ui.app import MAX_BODY, App, Request, Response
from ui.screen_key import OPEN_PATH, REFUSED, ScreenKey

HOST = "127.0.0.1"  # never anything else: the screen is for this computer only
DEFAULT_PORT = 8765
_SECURITY = App._security_headers()
_PLAIN = ("Content-Type", "text/plain; charset=utf-8")
# Both directions, socket.SHUT_RDWR on every platform (Windows calls it SD_BOTH). Named here
# so the screen code never imports a network module (tests/test_review_screen.py checks).
_SHUT_BOTH = 2
WRONG_HOST = "This screen only answers requests from this computer."
UNEXPECTED = (
    "Mabillon hit an unexpected error and did not finish this request. Open /help to save a bug "
    "report (it holds no case data) and send it to support."
)
_UNEXPECTED_PAGE = (
    "<!doctype html><html lang='en'><head><meta charset='utf-8'><title>Unexpected error"
    "</title></head><body style='font-family:system-ui,sans-serif;max-width:40rem;margin:3rem "
    "auto;padding:0 1rem;line-height:1.5'><h1>Something went wrong</h1><p>"
    + UNEXPECTED
    + "</p><p>If you were saving something, check whether it was saved before you do it "
    "again.</p><p><a href='/help'>Save a"
    " bug report</a> &middot; <a href='/'>Back to Mabillon</a> (or use your browser's Back"
    " button)</p></body></html>"
)


class _Handler(BaseHTTPRequestHandler):
    app: App
    key: ScreenKey
    download_folder: Path | None = None  # in Mabillon's own window: where downloads are saved
    server_version = "Mabillon"
    sys_version = ""
    # The screen answers one request at a time, so a connection that stops sending (another
    # program, or another account, that never finishes its request) is dropped after this long
    # rather than holding the screen. It bounds each wait for data, not a whole upload.
    timeout = 30
    # A request line and headers must arrive within this, however slowly they drip in (a byte
    # every few seconds never trips `timeout`); a refused request's body likewise.
    header_deadline = 60.0
    refused_body_deadline = 10.0
    refused_body_max = 64 * 1024
    # The request in hand, once it is let in and read: what the page about an error is drawn from.
    asked: Request | None = None

    def handle_one_request(self) -> None:
        self._was_cut_off = False
        timer = threading.Timer(self.header_deadline, self._cut_off)
        timer.daemon = True
        self._header_timer = timer
        timer.start()
        try:
            super().handle_one_request()
        except OSError:
            if not self._was_cut_off:
                raise
            self.close_connection = True  # the cut connection: nothing to answer, nothing to log
        finally:
            timer.cancel()

    def parse_request(self) -> bool:
        """A request whose line or headers were cut off at the deadline is never answered: what
        was read before the cut is not a request."""
        parsed = not getattr(self, "_was_cut_off", False) and super().parse_request()
        if getattr(self, "_was_cut_off", False):  # also when the cut came while reading headers
            self.close_connection = True
            return False
        return parsed

    def _headers_read(self) -> None:
        timer = getattr(self, "_header_timer", None)
        if timer is not None:
            timer.cancel()

    def _cut_off(self) -> None:
        """Past the deadline: end the connection, so the read in hand returns and the screen
        answers the next request."""
        self._was_cut_off = True
        try:
            self.connection.shutdown(_SHUT_BOTH)
        except OSError:
            pass

    def _request(self, method: str) -> Request | None:
        parts = urlsplit(self.path)
        form: dict[str, str] = {}
        if method == "POST":
            length = int(self.headers.get("Content-Length") or 0)
            if length > MAX_BODY:
                self.close_connection = True
                headers = {k.lower(): v for k, v in self.headers.items()}
                req = Request(method, parts.path, headers=headers)
                self._send(self.app.too_large(req, self.rfile, length))
                return None
            raw = self.rfile.read(length).decode("utf-8", errors="replace")
            form = dict(parse_qsl(raw, keep_blank_values=True))
        return Request(
            method=method,
            path=parts.path,
            query=dict(parse_qsl(parts.query, keep_blank_values=True)),
            headers={k.lower(): v for k, v in self.headers.items()},
            form=form,
            window=self.download_folder is not None,
        )

    def _send(self, resp: Response) -> None:
        # `timeout` bounds waiting for a request, not sending an answer: a browser that stops
        # reading a large download for a while (a Save dialog) still gets all of it.
        self.connection.settimeout(None)
        try:
            self.send_response(resp.status)
            for k, v in resp.headers:
                self.send_header(k, v)
            self.send_header("Content-Length", str(len(resp.body)))
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(resp.body)
        finally:
            self.connection.settimeout(self.timeout)  # the next request on this connection

    def do_GET(self) -> None:  # noqa: N802 - http.server naming
        self._headers_read()
        self._guarded(self._get, "screen")

    def do_POST(self) -> None:  # noqa: N802 - http.server naming
        self._headers_read()
        multipart = (self.headers.get("Content-Type") or "").lower().startswith("multipart/")
        self._guarded(self._post, "upload" if multipart else "screen")

    def _guarded(self, answer: Callable[[], None], where: str) -> None:
        """Answer; an unexpected error is kept for the bug report (type and Mabillon's file and
        line, never its message) and the browser gets a 500 that says where to go."""
        self.asked = None
        try:
            answer()
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, TimeoutError):
            # The browser went away mid-answer, or stopped sending its request for `timeout`
            # seconds: not a Mabillon failure, kept out of the report.
            return
        except Exception as err:  # noqa: BLE001 - one bad request never stops the screen
            event = support_errors.note(where, err)
            # One line in the Terminal window: the error's type, never its message (which can
            # hold case data), so whoever runs Mabillon sees that something failed.
            print(  # noqa: T201
                f"Mabillon: unexpected error ({'/'.join(event.types) or 'unknown'}) while "
                "answering the screen. Open /help to save a bug report.",
                file=sys.stderr,
            )
            try:
                self._send(self._failed())
            except OSError:
                pass  # the browser went away

    def _failed(self) -> Response:
        """The page after an unexpected error, in Mabillon's own frame (ui/app.py failed()); the
        plain page when the request was never read, or when the frame cannot be drawn either."""
        if self.asked is not None:
            try:
                return self.app.failed(self.asked)
            except Exception:  # noqa: BLE001, S110 - the first error is the one kept
                pass
        headers = [("Content-Type", "text/html; charset=utf-8")]
        return Response(500, _UNEXPECTED_PAGE.encode("utf-8"), headers + _SECURITY)

    def _deliver(self, resp: Response) -> Response:
        """In the window (download_folder set), the screen saves a download into that folder and
        the expert goes back to the page they asked from, which says where it went
        (ui/downloads.py). In a browser, the browser saves it."""
        folder = self.download_folder
        name = None if folder is None else downloads.attachment_name(resp)
        if folder is None or name is None:
            return resp
        try:
            path = downloads.save(resp, name, folder)
            self.app.flash = (f"Saved {path.name} in {folder}.", False)
        except OSError as err:
            path = None
            self.app.flash = (f"Not saved in {folder}: {err}", True)
        if resp.on_saved is not None:
            resp.on_saved(path)
        back = downloads.back_to(self.headers.get("Referer"), self.app.allowed_hosts())
        return Response(303, b"", [("Location", back), *_SECURITY])

    def _gate(self) -> Response | None:
        """The per-launch key: GET /open?key=<key> sets it as a cookie and goes to the screen;
        any other request without it is refused here. A request must name this server in exactly
        one Host header: the app reads the headers as a dictionary (the last value wins), so a
        second Host header must never let a request past this gate on the first one's value."""
        hosts = self.headers.get_all("Host") or []
        if len(hosts) != 1 or hosts[0] not in self.app.allowed_hosts():
            return Response(400, WRONG_HOST.encode("utf-8"), [_PLAIN, *_SECURITY])
        parts = urlsplit(self.path)
        if parts.path == DONE_PATH and self.command == "GET":
            return self._signin_done(parts.query)
        if parts.path == OPEN_PATH:
            given = dict(parse_qsl(parts.query)).get("key")
            if self.command == "GET" and self.key.matches(given):
                cookie = ("Set-Cookie", self.key.set_cookie())
                return Response(303, b"", [("Location", "/"), cookie, *_SECURITY])
        elif self.key.admits(self.headers.get("Cookie")):
            return None
        return Response(403, REFUSED.encode("utf-8"), [_PLAIN, *_SECURITY])

    def _signin_done(self, query: str) -> Response:
        """Where the browser comes back from the sign-in page (account/flow.py). The system
        browser does not hold this launch's screen key, so this one path is let in without it:
        it acts only for the one sign-in this screen started (its one-use state, within 10
        minutes), and its page shows nothing from a case and holds no form token."""
        signin = self.app.signin
        if signin is None or not signin.on:
            return Response(404, b"no such page", [_PLAIN, *_SECURITY])
        q = dict(parse_qsl(query))
        ok, message = signin.finish(q.get("code"), q.get("state"))
        headers = [h for h in _SECURITY if h[0] != "Referrer-Policy"]
        headers += [
            ("Content-Type", "text/html; charset=utf-8"),
            ("Referrer-Policy", "no-referrer"),  # the code in its address goes nowhere
        ]
        return Response(200 if ok else 400, done_page(ok, message).encode("utf-8"), headers)

    def _refuse(self, resp: Response) -> None:
        """Answer a refused request; a small body is read first, so the browser sees the answer
        rather than a reset connection. A body that is large or comes too slowly is not waited
        for: the connection closes after the answer, so no program without the key holds the
        screen."""
        raw = self.headers.get("Content-Length") or ""
        if self.command == "POST" and raw.isdigit() and int(raw):
            left = int(raw)
            stop = time.monotonic() + self.refused_body_deadline
            while left > 0 and left <= self.refused_body_max and time.monotonic() < stop:
                chunk = self.rfile.read1(min(left, 8192))  # type: ignore[attr-defined]
                if not chunk:
                    break
                left -= len(chunk)
            if left:
                self.close_connection = True
        self._send(resp)

    def _get(self) -> None:
        refused = self._gate()
        if refused is not None:
            self._refuse(refused)
            return
        req = self.asked = self._request("GET")
        if req is not None:
            self._send(self._deliver(self.app.handle(req)))

    def _post(self) -> None:
        refused = self._gate()
        if refused is not None:
            self._refuse(refused)
            return
        ctype = self.headers.get("Content-Type") or ""
        if ctype.lower().startswith("multipart/form-data"):
            parts = urlsplit(self.path)
            raw = self.headers.get("Content-Length")
            length = int(raw) if raw and raw.isdigit() else None
            req = self.asked = Request(
                method="POST",
                path=parts.path,
                headers={k.lower(): v for k, v in self.headers.items()},
            )
            self._send(self.app.handle_upload(req, self.rfile, length))
            return
        req = self.asked = self._request("POST")
        if req is not None:
            self._send(self._deliver(self.app.handle(req)))

    def log_message(self, format: str, *args: object) -> None:  # noqa: A002
        # Also called for a connection that timed out before its request line, when neither
        # is set yet; one plain line then, never a traceback.
        command = getattr(self, "command", None) or "-"
        path = urlsplit(getattr(self, "path", "") or "").path
        sys.stderr.write(f"mabillon serve: {command} {path}\n")


class _Server(HTTPServer):
    # On Windows SO_REUSEADDR lets a second server bind a port another one holds, so a second
    # Mabillon would bind without an error; there, the port is not reused and the bind fails.
    allow_reuse_address = sys.platform != "win32"


def make_server(
    db: Path | None = None,
    port: int = DEFAULT_PORT,
    expert: str | None = None,
    home: Path | None = None,
    name_file: Path | None = None,
    download_folder: Path | None = None,
    signin_for: Callable[[int], SignIn] | None = None,
) -> HTTPServer:
    """Bind 127.0.0.1:port (0 picks a free port). Nothing else is ever bound. On one case
    database (db) or on a cases folder (home). The server's screen key is new on every call;
    only launch_url(server) opens the screen. name_file remembers the examiner's name between
    launches (the command passes ~/.mabillon/reviewer.json). With download_folder (Mabillon's
    own window), the screen saves downloads into that folder itself. signin_for builds the
    sign-in (account/session.py) for the port bound, with its license client."""
    app = App(db, expert=expert, home=home, name_file=name_file)
    handler = type("Handler", (_Handler,), {"app": app, "download_folder": download_folder})
    server = _Server((HOST, port), handler)
    app.port = server.server_address[1]
    handler.key = ScreenKey(app.port)
    if signin_for is not None:
        app.signin = signin_for(app.port)
    server.app = app  # type: ignore[attr-defined]
    server.key = handler.key  # type: ignore[attr-defined]
    return server


def url(server: HTTPServer) -> str:
    return f"http://{HOST}:{server.server_address[1]}/"


def launch_url(server: HTTPServer) -> str:
    """The one link that opens this launch's screen: it sets the screen key in the browser."""
    return server.key.launch_url()  # type: ignore[attr-defined]
