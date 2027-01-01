"""The expert review screen's request handling, independent of any socket.

App.handle(Request) -> Response does everything: it checks the request came from this
machine's own pages, reads or changes the case database, and renders a page. App.handle_upload
does the same for a file upload, streamed to disk (ui/upload.py). ui/server.py wraps both in the
standard library's HTTP server bound to 127.0.0.1; tests call them directly.

Starting a case. Started on a cases folder (`mabillon serve`), the screen lists the cases and makes
new ones (core/casework/cases.py). "Set up and run" imports files into the case folder (copied,
read-only, SHA-256 hashed), proposes claims with the local model, takes the expert's claim
decisions, claim order and device-owner stipulations, checks the model, and runs the audit in
the background (core/casework/jobs.py). While it runs, finished claims can be reviewed; claims
it has not finished say "Labeling incomplete", and nothing that would make the run inconsistent
(new files, claim changes, stipulations, re-running the verdicts) is accepted until it ends.

Every change goes through core/review/actions.py (evidence, verdicts, claims, stipulations), so
the hash-chained audit log records it with the reviewing expert's name. "Re-run verdicts" goes
through core/review/redecide.py, which calls core/audit/rules.py and the invariants; the screen
never sets a verdict itself. Nothing here makes a network call.

Each case page the examiner opens is recorded in the same audit log as a `view` entry, with the
time, the examiner's name, the page and the evidence it listed (core/review/activity.py).
Examiner activity adds them up, one person at a time; a view never changes a verdict.

Local-server protections. Every request first needs this launch's screen key, which ui/server.py
checks before handle() runs (ui/screen_key.py), so another account on the computer cannot read
the screen. Another web page open in the same browser can send requests to 127.0.0.1, so:
- the Host header must name this server (127.0.0.1 or localhost on its port), which blocks DNS
  rebinding;
- every POST carries a random token that only this server's own pages contain, and its Origin
  (when the browser sends one) must be this server;
- every response forbids scripts, framing and outside loads (Content-Security-Policy) and is
  never cached.
"""

from __future__ import annotations

import contextlib
import functools
import hmac
import html
import json
import os
import re
import secrets
import shutil
import sqlite3
from collections.abc import Callable
from contextlib import suppress
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, BinaryIO
from urllib.parse import parse_qs, quote, urlsplit

from core import db, encryption, pipeline
from core.audit import search_card, zone_hold
from core.audit.invariants import FORBIDDEN_WORDS, InvariantViolation, check_report_text
from core.casework import backup, cases, jobs, protect
from core.casework import cloud as cloud_policy
from core.casework.model_check import ModelCheck, check_model
from core.casework.remove import wipe_removed
from core.claims.left_out import Proposals, why_alone
from core.contracts import (
    ClaimStatus,
    ClaimType,
    EvidenceStatus,
    ExcerptSplit,
    IdentityLinkStatus,
    PartAction,
    PartFinding,
    Verdict,
)
from core.db import CaseFileMissing, CaseLocked, connect_existing
from core.encryption import EncryptionError
from core.identity import set_aside
from core.identity.links import propose_links
from core.llm import cloud as cloud_llm
from core.report.fmt import value
from core.report.html import Header as ReportHeader
from core.report.html import render_report
from core.report.record_names import Labels, RecordNames
from core.restore.store import (
    ExhibitError,
    add_exhibit,
    load_exhibit,
    match_exhibits,
    remove_exhibit,
)
from core.review import actions, activity, audit_log, flags, withheld
from core.review.actions import ReviewError
from core.review.redecide import redecide
from core.review.status import ClaimState, claim_names, claim_state
from core.review.status import claim_states as claim_states_now
from core.support import bug_report
from core.support import errors as support_errors
from core.timeline import settings as timeline_settings
from ui import (
    account_page,
    activity_page,
    cases_page,
    claim_new_page,
    context_pages,
    error_pages,
    exhibits_page,
    gaps_page,
    help_pages,
    identity_pages,
    letter_file,
    letter_page,
    log_page,
    overview_page,
    pages,
    record_page,
    report_page,
    restore_pages,
    run_page,
    selection_pages,
    setup_case,
    setup_claims,
    setup_forms,
    setup_page,
    standing,
    theme,
    timeline_pages,
    upload,
    zone_question,
)
from ui.identity_facts import account_label, linked_label
from ui.identity_records import ANSWERED
from ui.parts import count

if TYPE_CHECKING:
    from account.session import SignIn

CSP = (
    "default-src 'none'; style-src 'unsafe-inline'; font-src 'self'; img-src 'none'; "
    "form-action 'self'; "
    "frame-ancestors 'none'; base-uri 'none'"
)
FONT_PREFIX = "/static/fonts/"
REPORT_SAID_CSS = (
    ".screen-said,.screen-back{margin:0 0 12px}.screen-said{font-size:.9em}"
    ".screen-said.err{color:#b3261e}"
    "@media print{.screen-said{display:none}}"
    "@media print{.screen-back{display:none}}"  # the screen's links never print
)


def report_said(flash: tuple[str, bool] | None) -> str:
    """On the on-screen report, what the last action said: in Mabillon's own window, where
    "Save this report" put the file, or why it was not saved. Never printed or saved."""
    if flash is None:
        return ""
    message, error = flash
    role = "alert" if error else "status"
    cls = "screen-said err" if error else "screen-said"
    return f"<p class='{cls}' role='{role}'>{html.escape(message)}</p>"


# The report itself: on screen, and as a file, as /report?download=1 also is. /report is the page
# in front of it (ui/report_page.py).
REPORT_ITSELF = ("/report/read", "/report.html")
MAX_BODY = 1_000_000
TEXTAREA = re.compile(r"<textarea([^>]*)>[^<]*</textarea>")
# What opens the answer to the last form (`pages.Page.wrap`, `report_said`).
ANSWER = re.compile(
    r"""<div class="flash toast(?: err)?" role="status">"""
    r"""|<p class='screen-said(?: err)?' role='[a-z]+'>"""
)
# The form fields the answer to a form may repeat (`App._keep_typed`), so never a passphrase, a key
# or the token.
TYPED = ("name", "alias", "label", "file", "aliases", "names", "text", "reason", "note") + (
    "claim",  # a claim added by hand has the id its examiner typed
    "to",  # a backup's folder
)
MAX_UPLOAD = 16 * 1024**3  # a full Cellebrite PDF report can run to gigabytes

# What each action needs: an open case, and no background job of these kinds running.
NEEDS_NO_JOB: dict[str, tuple[str, ...]] = {
    "/claim/edit": ("audit",),
    "/claim/type": ("audit", "propose"),
    "/claim/add": ("audit", "propose"),
    "/claims/accept": ("audit",),
    "/claims/move": ("audit",),
    "/claims/accept_all": ("audit", "propose"),
    "/stipulate": ("audit",),
    "/stipulation/withdraw": ("audit",),
    "/device/names": ("audit",),
    "/device/zone": ("audit",),
    "/device/zone-answer": ("audit",),
    "/person/add": ("audit",),
    "/person/remove": ("audit",),
    "/person/aliases": ("audit",),
    "/event/add": ("audit",),
    "/event/remove": ("audit",),
    "/identity/decide": ("audit",),
    "/identity/link": ("audit",),
    "/identity/look": ("audit",),
    "/redecide": ("audit",),
    "/evidence/confirm": ("audit",),
    "/testability/decide": ("audit",),
    "/testability/confirm": ("audit",),
    "/near-miss/answer": ("audit",),
    "/claim-search/decide": ("audit",),
    "/claim-search/same-event": ("audit",),
    "/claims/propose": ("audit", "propose", "model_check"),
    "/model/check": ("audit", "propose", "model_check"),
    "/audit/start": ("audit", "propose", "model_check"),
    "/cloud/case": ("audit", "propose"),  # a running job keeps the model it started on
    "/cloud/key": ("audit", "propose"),  # a running job keeps the model it started on
    "/cloud/key/remove": ("audit", "propose"),  # a running job keeps the model it started on
    "/case/import": ("audit", "propose", "model_check"),
    "/case/remove_file": ("audit", "propose", "model_check"),
    "/case/new": ("audit", "propose", "model_check"),
    "/case/open": ("audit", "propose", "model_check"),
    "/case/encrypt": ("audit", "propose", "model_check"),
    "/case/lock": ("audit", "propose", "model_check"),
    "/case/backup": ("audit", "propose", "model_check"),
}
# What a refused form says it did not do, where that is not "Not recorded"
NOT_DONE = {"/case/open": "Not opened", "/case/new": "Not made yet", "/claim/add": "Not added yet"}
# What the audit's two buttons answer. Both lead to Audit progress, which says it itself, so the
# message shows only when the examiner opens another page first.
AUDIT_STARTED = "The audit has started."
AUDIT_STOPPING = "The audit stops after the claim it reads now. Finished claims are kept."
SEARCH_STOPPING = "The search stops after the claim it is on now. Every verdict stands."
NO_CASE_GET = {"/cases", account_page.HERE}
HELP_GET = {"/help", "/help/bug-report.json"}  # with or without a case open
NO_CASE_POST = {"/expert", "/case/new", "/case/open"}
# Sign-in (account/session.py): answered with or without a case, and only while sign-in is on
ACCOUNT_POST = {"/signin/start", "/signout"}
# The key's forms. Settings has them for every case on this computer, Set up for the open case
KEY_POST = {"/cloud/key", "/cloud/key/remove"}
# Posts that must not have the case database open while they run: encrypting replaces the
# database file (Windows cannot replace an open file), and locking forgets its key.
OWN_DB_POST = {"/case/encrypt", "/case/lock", "/case/recovery/done", "/case/backup"}


_EVIDENCE_HREF = re.compile(r"""href=['"](/evidence\?[^'"]*)['"]""")


def listed_evidence(html_text: str) -> list[str]:
    """The evidence items a rendered page links to (its /evidence?id= links), in page order,
    each once. A link stands for an item the page listed, not one the examiner opened."""
    seen: dict[str, None] = {}
    for m in _EVIDENCE_HREF.finditer(html_text):
        for v in parse_qs(urlsplit(html.unescape(m.group(1))).query).get("id", []):
            seen.setdefault(v, None)
    return list(seen)


def _real_components(
    conn: sqlite3.Connection, ai_review: bool, cloud: cloud_policy.CloudChoice | None = None
) -> pipeline.Components:
    return pipeline.real_components(conn, ai_review=ai_review, cloud=cloud)


def _real_extractor(
    conn: sqlite3.Connection, cloud: cloud_policy.CloudChoice | None = None
) -> object:
    """The claim extractor on the case's model: the cloud model when the case's cloud choice
    allows it (CLAUDE.md: every model job runs on the case's model), else the local model."""
    from core.claims import extract

    if cloud is not None and cloud.use:
        return extract.create(conn, cloud=cloud.config)
    return extract.create(conn)


class _Refused(Exception):
    pass


class _Counting:
    """Counts what a parser read, so the rest of a refused upload can be drained."""

    def __init__(self, stream: BinaryIO) -> None:
        self.stream, self.read_bytes = stream, 0

    def read(self, n: int = -1) -> bytes:
        b = self.stream.read(n)
        self.read_bytes += len(b)
        return b


@dataclass
class Request:
    method: str
    path: str
    query: dict[str, str] = field(default_factory=dict)
    headers: dict[str, str] = field(default_factory=dict)  # lower-case names
    form: dict[str, str] = field(default_factory=dict)
    window: bool = False  # from Mabillon's own window, which saves downloads itself (ui/server.py)


@dataclass
class Response:
    status: int
    body: bytes
    headers: list[tuple[str, str]] = field(default_factory=list)
    # Mabillon's own window saves a download itself, then calls this with the file it wrote, or
    # None when it could not (ui/server.py)
    on_saved: Callable[[Path | None], None] | None = None

    @property
    def text(self) -> str:
        return self.body.decode("utf-8")

    def header(self, name: str) -> str | None:
        return next((v for k, v in self.headers if k.lower() == name.lower()), None)


@dataclass(frozen=True)
class _Gone:
    """The case that was open, closed because its database was not where it was."""

    case: cases.Case
    name: str  # as it was: with its folder gone, its name cannot be read
    job: str  # the kind of background work that was running on it, or ""


class App:
    """One screen. Either on one case database (`db_path`, as `mabillon serve --db`) or on a cases
    folder (`home`), where the expert makes and opens cases.

    components_for, extractor_for and model_check build the real local-model parts by default;
    tests pass stand-ins. model_check=None skips the model check (a test without a model)."""

    def __init__(
        self,
        db_path: Path | None = None,
        expert: str | None = None,
        port: int = 0,
        *,
        home: Path | None = None,
        components_for: jobs.ComponentsFor | None = None,
        extractor_for: jobs.ExtractorFor | None = None,
        model_check: jobs.ModelCheckFn | None = check_model,
        cloud_config: Path | None = None,
        name_file: Path | None = None,
    ) -> None:
        if db_path is None and home is None:
            raise ValueError("give a case database or a cases folder")
        if db_path is not None and not Path(db_path).exists():
            raise FileNotFoundError(f"no case database at {db_path}")
        self.home = None if db_path is not None else Path(home)  # type: ignore[arg-type]
        self.single = None if db_path is None else cases.Case(Path(db_path))
        if self.home is not None:
            # Cases and backups made before folders were owner-only, listed or not, in
            # Mabillon's own ~/Mabillon/cases and ~/Mabillon/backups only.
            cases.tighten_home(self.home)
            backup.tighten_backups(cases.paths.user_folder(backup.BACKUPS_FOLDER))
        self.case: cases.Case | None = None
        self._case_name = ""  # its name when it was opened
        self._gone: _Gone | None = None  # set until it opens again, or another case does
        self.recovery: tuple[Path, str] | None = None  # a recovery key to show once
        self.token = secrets.token_urlsafe(32)
        self.expert: str | None = None
        self.flash: tuple[str, bool] | None = None
        self.flash_link: tuple[str, str] | None = None  # its one link: the words, the address
        # the flash and its link that this request's page took, for a page shown in its place
        self._said: tuple[tuple[str, bool] | None, tuple[str, str] | None] = (None, None)
        self._typed: list[str] = []  # see `_keep_typed`
        self.port = port
        self.path = ""  # the request being answered, so a page can mark its tab
        self._stand_in = ""  # the open case's demo or test-run banner, set per request
        self._open_conn: sqlite3.Connection | None = None  # the case, while a request reads it
        # what the open case's audit log said of questions sent to the cloud, for the bar
        self._sent: tuple[Path | None, cloud_policy.Sent] = (None, cloud_policy.Sent())
        self._busy = False  # this request found the open case busy: its page waits only once
        self._added: str | None = None
        self._correction: dict[str, str] | None = None  # a refused correction of an exhibit
        # the claims whose verdict the last re-run changed, for the next page only, so their
        # rows are marked once (ui/theme.py, .changed): (case database, claim ids)
        self._changed: tuple[str, frozenset[str]] | None = None
        # Set up and run's last refused form, to refill, and the last file it did not add, each
        # with the case it was sent for (ui/setup_forms.py)
        self._setup_draft: dict[str, str] | None = None
        self._not_added: tuple[Path, setup_case.Refused] | None = None
        self.jobs = jobs.Jobs()
        self._reported: jobs.Job | None = None  # the finished job whose result Set up showed
        self._at_work: jobs.Job | None = None  # the job that ran when the page being drawn began
        self._claim_draft: dict[str, str] | None = None  # a refused Add a claim, to refill
        self._exhibit_draft: exhibits_page.Draft | None = None  # the same for Add an exhibit
        self._record_form: record_page.Draft | None = None  # the same for a form of One record
        # what a refused form of a claim's page held: (its case, the claim), box by box
        self._claim_typed: tuple[tuple[str, str], error_pages.Typed] | None = None
        self._onward: str | None = None  # where a decision recorded on One record leads
        self._refused: account_page.Refused | None = None  # what Settings just refused
        # a refused form of the Cases page, said again at its field the next time only
        self._not_opened: cases_page.NotOpened | None = None
        self._not_made: cases_page.NotMade | None = None
        # each case as the list last read it, by what `_stamp` said then
        self._listed: dict[Path, tuple[tuple[object, ...] | None, cases_page.Row]] = {}
        # a refused answer on People and accounts, to refill (ui/identity_pages.py KEPT)
        self._people_draft: dict[str, str] | None = None
        # a refused shortest gap, shown once more in its form: (case database, as typed)
        self._gap_draft: tuple[str, str] | None = None
        self.components_for = components_for or _real_components
        self.extractor_for = extractor_for or self._case_extractor
        self.model_check = model_check
        self.last_check: ModelCheck | None = None
        self.session = secrets.token_hex(8)  # names this screen's page views in the trail
        self._last_view: tuple[tuple, datetime] | None = None  # the last page loaded, and when
        # the last report Mabillon's own window was given to save: its case, when it was made, and
        # whether it was saved. In a browser, nothing tells Mabillon (ui/report_page.py last_copy)
        self._report_saved: tuple[str, datetime, bool] | None = None
        self._unrecorded: list[str] = []  # views that could not be written, not yet shown
        self.clock: Callable[[], datetime] = lambda: datetime.now(UTC)
        self.signin: SignIn | None = None  # cli/main.py hands it over; None: no sign-in
        self.cloud_config = (
            cloud_config  # None: $MABILLON_CLOUD_CONFIG, else ~/.mabillon/cloud.json
        )
        # The examiner's name is remembered on this computer (the server passes the settings
        # file; tests and one-off screens do not), so a restart does not ask for it again.
        self.name_file = name_file
        if not expert and name_file is not None:
            try:
                expert = json.loads(name_file.read_text(encoding="utf-8")).get("name")
            except (OSError, ValueError, AttributeError):
                expert = None
        if expert:
            try:
                self.set_expert(expert)
            except ReviewError:
                self.expert = None
        if self.single is not None and not protect.is_locked(self.single):
            try:
                self.open_case(self.single)
            except audit_log.ChainBroken as err:  # the screen starts, the case stays shut
                self.flash = (f"Not opened: {err}", True)

    def _open(self) -> cases.Case:
        if self.case is None:
            raise ReviewError("open or make a case first")
        return self.case

    @property
    def db_path(self) -> Path | None:
        return None if self.case is None else self.case.db

    def open_case(self, case: cases.Case) -> None:
        if protect.is_locked(case):
            raise CaseLocked("this case is locked: open it with its passphrase or recovery key")
        conn = connect_existing(case.db)
        anchors = audit_log.anchors_path(case.db)
        try:
            # a broken or cut-short log fails closed: no review, no writes
            audit_log.require_intact(conn, anchors)
            audit_log.anchor(conn, anchors)  # first, so an unwritable anchor changes nothing
            job = self.jobs.current
            runs = job is not None and job.running and job.kind == "audit" and job.db == case.db
            # nothing in this process runs them, unless an audit still ends on a case that was
            # gone and is back (_look_again)
            if not runs and pipeline.mark_stale_runs_stopped(conn):
                audit_log.anchor(conn, anchors)
            if not runs and cases.take_back_refused(case, conn, self.clock):
                audit_log.anchor(conn, anchors)
            if wipe_removed(conn, self.clock):  # a file removed before the case could be rewritten
                audit_log.anchor(conn, anchors)
        except audit_log.ChainBroken:
            if self.case is not None and self.case.db == case.db:  # re-opened after tampering
                self._close_broken(case)
            raise
        finally:
            conn.close()
        if (
            self.home is not None
            and cases.is_mabillons_own(self.home, "cases")
            and case.folder.parent.resolve() == self.home.resolve()
        ):  # a case made before folders were owner-only, in Mabillon's own folder only
            cases.tighten_case_folder(case.folder)
        self.case, self._case_name, self._gone = case, case.name, None
        self.last_check = None

    def _close_broken(self, case: cases.Case) -> None:
        """Close the open case whose log no longer verifies, with a recovery key not yet written
        down."""
        self.recovery = None
        self._shut(case)

    @staticmethod
    def _forget(case: cases.Case) -> bool:
        """Lock the case if it is encrypted, True then: its key and its text leave memory. A key
        file that cannot be read stops neither, and opening the case again reports it."""
        try:
            return protect.lock(case)
        except EncryptionError:
            return True
        except OSError:  # nothing tells whether it has a key file, and no key of it was in memory
            return False

    def _shut(self, case: cases.Case) -> None:
        """Close the open case, stop a background job on it (it stops after the claim or paragraph
        in hand), and lock it if it is encrypted, also when its key file is gone: then neither its
        key nor anything typed into it stays in memory."""
        job = self.jobs.current
        if job is not None and job.running and job.db == case.db:
            if not job.stop.is_set():
                job.stopped = jobs.CASE_CLOSED
            job.stop.set()
            job.closed = True
        self.case = self.last_check = None
        self._listed.pop(case.db, None)
        if self._forget(case):
            self._claim_draft = self._exhibit_draft = self._correction = self._people_draft = None
            self._setup_draft = self._record_form = self._gap_draft = self._not_added = None
            self._claim_typed = None
            self._typed, self._last_view = [], None  # and with it the words searched for

    def _close_missing(self) -> bool:
        """Close the open case if its database is no longer where it was: the folder was moved, or
        a drive was unplugged (_look_again answers from then on). An encrypted case is locked. True
        when this closed it."""
        if self.case is None or not _lost(self.case.db):
            return False
        case, recovery, job = self.case, self.recovery, self.jobs.current
        on_it = job is not None and job.running and job.db == case.db
        self._gone = _Gone(case, self._case_name, job.kind if on_it else "")
        self._close_broken(case)
        self.recovery = recovery  # not yet written down, it is the only copy: shown again there
        return True

    def _look_again(
        self, req: Request, gone: _Gone, *, caseless: bool, told: bool
    ) -> Response | None:
        """While the case that was open is gone. A page or a button of the case looks for it
        again: when it is back it opens, and the request goes on (None); else the page that says
        where Mabillon looked. Cases (caseless) works, and says why the case was closed unless a
        page has told it; on one case database it always does, with the only way back to it."""
        if self.home is not None and req.path in ("/case/new", "/case/open"):
            self._gone = None  # the examiner goes on with another case
            return None
        lost = _lost(gone.case.db)
        if caseless and (lost or self.home is not None):
            if lost and req.method == "GET" and (self.home is None or not told):
                why = f"{CaseFileMissing(gone.case.db)}. Mabillon put no file in its place"
                if lost == "shut":
                    why = f"Mabillon cannot read the folder {gone.case.folder}"
                self.flash = (f"Case closed: {why}.", True)
                self.flash_link = ("Try again", "/")
            return None
        if lost:
            return self._moved(req, gone.name, gone.case, lost, job=gone.job)
        try:
            self.open_case(gone.case)
        except (CaseLocked, EncryptionError, audit_log.ChainBroken) as err:
            self._gone = None
            self._forget(gone.case)  # not opened, so its key does not stay in memory
            self._typed = []  # nor a form sent to it
            unsaved = "Nothing was saved. " if req.method == "POST" else ""
            self.flash = (f"{unsaved}Not opened: {err}", True)
            return self._redirect("/cases")
        except (*db.Error, OSError) as err:
            return self._moved(req, gone.name, gone.case, "shut", said=str(err))
        if self.flash is None:
            self.flash = (f"Opened {self._case_name}.", False)
        return None

    def _moved(
        self, req: Request, name: str, case: cases.Case, lost: str, *, job: str = "", said: str = ""
    ) -> Response:
        """The page about a case whose database is gone, or does not open (lost: _lost)."""
        self._last_view = None  # not a view of the page asked for
        step = req.method == "POST"
        body = error_pages.moved(
            self._page(),
            name,
            case.db,
            lost,
            self._again(req),
            typed=error_pages.typed_in(req.path, req.form) if step else (),
            step=step,
            job=job,
            said=said,
        )
        drawn = self._html(body, 500 if lost == "shut" else 404)
        if step and self.case is None:  # shown now, and nothing tells if that case was encrypted
            self._typed = []
        return drawn

    # -- identity

    def set_expert(self, name: str) -> None:
        self.expert = _person_name(name)

    @property
    def actor(self) -> str:
        if not self.expert:
            raise ReviewError("enter your name on the case page before reviewing")
        return f"expert:{self.expert}"

    # -- request checks

    def allowed_hosts(self) -> set[str]:
        return {f"127.0.0.1:{self.port}", f"localhost:{self.port}"}

    def _origin_ok(self, req: Request) -> bool:
        origin = req.headers.get("origin")
        if origin is not None and origin not in {f"http://{h}" for h in self.allowed_hosts()}:
            return False
        site = req.headers.get("sec-fetch-site")
        return site in (None, "same-origin", "none")

    # -- entry point

    def handle(self, req: Request) -> Response:
        self.path = req.path
        self._stand_in = ""
        self._open_conn = None
        self._said = (None, None)
        if req.headers.get("host") not in self.allowed_hosts():
            return self._plain(400, "This screen only answers requests from this computer.")
        if req.method not in ("GET", "POST"):
            return self._plain(405, "method not allowed")
        if req.method == "GET" and req.path.startswith(FONT_PREFIX):
            return self._font(req.path[len(FONT_PREFIX) :])
        if req.method == "POST" and not self._origin_ok(req):
            return self._html(error_pages.not_ours(self._page()), 403)
        if req.method == "POST" and not hmac.compare_digest(req.form.get("token", ""), self.token):
            return self._stale_page(req)
        if req.method == "POST":
            self._last_view = None  # whatever the post did, the next page is a new view
            self._keep_typed(req.form)
            self._refused = None
        if req.method == "POST" and req.path in ACCOUNT_POST:
            return self._account(req)
        if req.method == "POST" and req.path in KEY_POST and _from_settings(req.form):
            return self._post(None, req)  # no case is read or changed, whichever one is open
        if req.method == "GET" and req.path in HELP_GET:
            if self._opened_here(req):
                self._last_view = None  # the examiner left the case pages
            return self._help(req)
        missing = self._close_missing()
        caseless = req.path in (NO_CASE_GET if req.method == "GET" else NO_CASE_POST)
        if self._gone is not None:
            answer = self._look_again(req, self._gone, caseless=caseless, told=not missing)
            if answer is not None:
                return answer
        if self.case is None:
            if req.method == "GET" and req.path not in NO_CASE_GET:
                return self._redirect("/cases")
            if req.method == "POST" and req.path not in NO_CASE_POST:
                self._typed = []  # the form is not kept
                self.flash = ("Open or make a case first.", True)
                return self._redirect("/cases")
            if req.method == "GET":
                if req.path == account_page.HERE:
                    return self._settings(None)
                return self._cases(req.query.get("new") == "1")
            return self._post(None, req)
        shut = ""
        try:
            if protect.is_locked(self.case):
                shut = "The case is locked. Open it with its passphrase."
                encryption.read_key_file(encryption.key_path(self.case.db))
        except EncryptionError:  # no passphrase opens it: its row in the list says what to do
            shut = "Case closed: its key file cannot be used."
        except OSError as err:  # e.g. its key file cannot be read
            shut = f"Case closed: it cannot be read ({err.strerror or err})."
        if shut:
            self._shut(self.case)
            self.flash = (shut, True)
            return self._redirect("/cases")
        if req.method == "POST" and req.path not in NO_CASE_POST:  # opening a case is fine
            stale = self._stale_case(req.form)
            if stale is not None:
                self.flash = (stale, True)
                return self._redirect("/")
        if req.method == "POST" and req.path in OWN_DB_POST:
            return self._post(None, req)
        try:
            conn = connect_existing(self.case.db)
            conn.execute("PRAGMA busy_timeout = 10000")  # an audit may be saving a claim
        except (CaseLocked, EncryptionError, OSError) as err:  # e.g. its key file is gone
            self._shut(self.case)
            self.flash = (str(err), True)
            return self._redirect("/cases")
        except db.Error as err:
            # It is there and does not open now. The case is not closed, so an audit on it goes
            # on; Cases still works.
            self._busy = "locked" in str(err)
            try:
                if caseless:
                    return self._cases() if req.method == "GET" else self._post(None, req)
                return self._moved(req, self._case_name, self.case, "shut", said=str(err))
            finally:
                self._busy = False
        self._open_conn = conn  # whose names a page may hold (`_html`)
        try:  # the log may have changed since the case opened: every page checks it again
            audit_log.require_intact(conn, audit_log.anchors_path(self.case.db))
        except audit_log.ChainBroken as err:
            self._open_conn = None
            conn.close()
            self._close_broken(self.case)
            what = "No report" if req.path in ("/report", *REPORT_ITSELF) else "Case closed"
            self.flash = (f"{what}: {err}", True)
            return self._redirect("/cases")
        try:
            self._stand_in = pages.stand_in_note(conn)
        except (*db.Error, InvariantViolation):
            # the banner never stops a request: a run the case cannot read shows none here, and
            # the page the request opens says what is wrong with it
            self._stand_in = ""
        try:
            if req.method == "GET":
                if req.path in activity.RECORD_FIRST:  # it shows the trail up to itself
                    self._note_view(conn, req, None)
                    return self._unrecorded_warning(self._get(conn, req))
                resp = self._get(conn, req)
                self._note_view(conn, req, resp)
                return self._unrecorded_warning(resp)
            return self._post(conn, req)
        except pipeline.StoredVerdictInvalid as err:  # a GET only: _post flashes it
            self._last_view = None  # not a view of the page asked for
            return self._html(
                error_pages.stored_verdict_page(self._page_again(), str(err), self._again(req)), 409
            )
        finally:
            self._open_conn = None
            conn.close()

    def _setup_files(self) -> str:
        """Where an upload comes back to: Set up with the Files step drawn open, so the file
        just added (or the reason it was not) is beside the form that sent it."""
        return "/setup?open=files#files"

    def _stale_page(self, req: Request | None = None) -> Response:
        """A post whose token this screen never issued: almost always a tab left open from
        before Mabillon was restarted (each start makes a new token). Nothing was saved, so the
        page shows what was typed, to copy, and leads back to where it was pressed. req None: an
        upload, which comes from the Files step."""
        self._stand_in = self._read(pages.stand_in_note, "")
        page = self._page()
        if req is None:
            return self._html(error_pages.old(page, self._to_files()), 403)
        drawn_for = "" if req.path in NO_CASE_POST | ACCOUNT_POST else req.form.get("for_case", "")
        other = None  # that page's case, when it is not the open one
        if drawn_for and (self.case is None or drawn_for != _case_key(self.case)):
            other = self._case_named(drawn_for)
        if other is None:
            back = self._way_back(page, req)
        else:
            back = error_pages.to_cases(page) if self.home is not None else error_pages.home(page)
        typed = error_pages.typed_in(req.path, req.form)
        return self._html(error_pages.old(page, back, typed, other), 403)

    def _came_from(self, req: Request) -> str:
        """The page a form was on: the one the form goes back to, else the one the browser names;
        "" when neither is a page of this screen."""
        back = req.form.get("next", "")
        if not back:
            sent = req.headers.get("referer", "")
            own = (f"http://{h}" for h in self.allowed_hosts())
            back = next((sent[len(o) :] for o in own if sent.startswith(f"{o}/")), "")
        return back if re.split("[?#]", back)[0] in error_pages.PAGES else ""

    def _way_back(self, page: pages.Page, req: Request) -> error_pages.Way:
        """The link back to the page a form was on, by its name; a claim by its own."""
        back = self._came_from(req)
        path = re.split("[?#]", back)[0]
        if path == "/cases":
            return error_pages.to_cases(page)
        if not back or (self.case is None and path not in NO_CASE_GET | HELP_GET):
            return error_pages.home(page)
        name = error_pages.PAGES[path]
        if path == "/claim":
            claim = "".join(parse_qs(urlsplit(back).query).get("id", [])[:1])
            name = value(self._read(lambda conn: _name_of(conn, claim), name))
        return (back, f"Go back to {name}") if name else ("/claims", "Go to Claims")

    def _to_files(self) -> error_pages.Way:
        """The way back of an upload, which names no page to go back to."""
        return self._setup_files(), f"Go back to {error_pages.PAGES['/setup']}"

    def _again(self, req: Request) -> str:
        """The address that asks for the same page again. A button is not pressed again, nor a
        file saved: that is the page it was on, or is saved from."""
        if req.method == "POST":
            return self._came_from(req) or "/"
        if req.path not in error_pages.PAGES:
            return error_pages.FILES.get(req.path, "/")
        return error_pages.address(req.path, {} if "download" in req.query else req.query)

    def _read[T](self, ask: Callable[[sqlite3.Connection], T], unread: T) -> T:
        """What `ask` reads of the open case, for a page drawn before the request opens it;
        `unread` when the case cannot be read."""
        if self.case is None:
            return unread
        try:
            conn = connect_existing(self.case.db)
        except (*db.Error, OSError, CaseLocked, EncryptionError):
            return unread
        try:
            audit_log.require_intact(conn, audit_log.anchors_path(self.case.db))
            return ask(conn)
        except (*db.Error, OSError, audit_log.ChainBroken, InvariantViolation):
            return unread
        finally:
            conn.close()

    def failed(self, req: Request) -> Response:
        """The page after an unexpected error, in Mabillon's own frame (ui/server.py keeps the
        error for the bug report, and has a plain page for when this one fails too)."""
        self._last_view = None
        page = self._page_again()
        if req.method == "POST":
            back = self._setup_files() if req.path == "/case/import" else self._again(req)
            body = error_pages.broken_step(page, back, error_pages.typed_in(req.path, req.form))
        else:
            saving = req.path == "/report" and "download" in req.query
            path = "/report.html" if saving else req.path
            body = error_pages.broken(page, path, self._again(req))
        return self._html(body, 500)

    def too_large(self, req: Request, stream: BinaryIO, length: int) -> Response:
        """The page after a form of more than MAX_BODY, or a file of more than MAX_UPLOAD: nothing
        of it is kept."""
        _drain(stream, length)  # else the browser shows a reset, not this page
        self.path = req.path
        self._stand_in = self._read(pages.stand_in_note, "")
        page = self._page()
        file = req.path == "/case/import"
        back = self._to_files() if file else self._way_back(page, req)
        return self._html(error_pages.too_large(page, back, file=file), 413)

    def _case_named(self, key: str) -> str:
        """The name of the case that forms name by this key (_case_key); "" when none here is, or
        when the cases folder cannot be read."""
        try:
            here = cases.list_cases(self.home) if self.home is not None else [self.single]
        except OSError:
            return ""
        return next((c.name for c in here if c is not None and _case_key(c) == key), "")

    def _stale_case(self, form: dict[str, str]) -> str | None:
        """Why a post must be refused because its page was drawn for another case (a second tab
        opened a different case since), or None. A form names its case in for_case; a post
        that does not (an older test client) is taken as meant for the open case."""
        sent = form.get("for_case", "")
        if not sent or self.case is None or sent == _case_key(self.case):
            return None
        meant = self._case_named(sent) or sent
        return (
            f"Nothing was saved: that page was for the case {meant}, but {self.case.name} is "
            "open now (it was opened in another tab or window). Open the right case from Cases "
            "and make the change there."
        )

    def _note_view(self, conn: sqlite3.Connection, req: Request, resp: Response | None) -> None:
        """Record the page the examiner just opened in the case's audit log (core/review/
        activity.py), with the evidence the rendered page links to. A page that shows the trail
        or the log (resp None) is recorded before it renders, so it includes itself. A reload of
        the same page within activity.REFRESH of the last load, with nothing posted between, is
        the same view and is not recorded again (the audit progress page refreshes itself every
        few seconds); a later reload, such as the page reopened after the screen was closed, is
        a new view."""
        if not self._opened_here(req):
            return  # another site's request (an image tag, a fetch) is not the examiner's view
        if (resp is not None and resp.status != 200) or req.path not in activity.PAGES:
            self._last_view = None  # the examiner went elsewhere, so the next page is new
            return
        if self.case is None:
            return
        # the card a conversation was opened from is the screen's way back, not part of the
        # view: it is neither stored nor counted as a field the page does not read
        # the same holds for `claims` on Set up, which a form in the folded claims table comes
        # back with so the table is drawn open: a view of /setup is stored as before; and for
        # `open` on Audit progress, the folds its page keeps open
        query = {
            k: v
            for k, v in req.query.items()
            if (req.path, k)
            not in (("/selection/context", "from"), ("/setup", "claims"), ("/run", "open"))
        }
        key = (str(self.case.db), self.expert, req.path, tuple(sorted(query.items())))
        now = self.clock()
        if self._last_view is not None and self._last_view[0] == key:
            if now - self._last_view[1] <= activity.REFRESH:
                self._last_view = (key, now)  # a page refreshing itself stays one view
                return
        listed: list[str] = []
        if resp is not None and (resp.header("Content-Type") or "").startswith("text/html"):
            listed = listed_evidence(resp.text)
        try:
            activity.record_view(
                conn,
                now,
                f"expert:{self.expert}" if self.expert else None,
                req.path,
                session=self.session,
                query=query,
                listed=listed,
            )
        except db.Error as err:  # busy past the timeout, or a full disk: say so, never hide it
            page = activity.PAGES.get(req.path, req.path)
            self._unrecorded.append(f"{page} ({err})")
            self._last_view = None  # the examiner left the last recorded page all the same
            return
        self._last_view = (key, now)

    def _linked_from(self, req: Request) -> str:
        """The page of this screen the examiner followed a link on, as a path and its query; ""
        when the browser named none, or one that is not of this screen."""
        try:
            at = urlsplit(req.headers.get("referer", ""))
        except ValueError:  # not an address
            return ""
        return f"{at.path}?{at.query}" if at.netloc in self.allowed_hosts() else ""

    def _opened_here(self, req: Request) -> bool:
        """A page the examiner opened in this screen: a document load from this server, or one
        typed or bookmarked. Browsers send Sec-Fetch headers; one that sends none is taken at
        its word, as for the forms."""
        dest = req.headers.get("sec-fetch-dest")
        return self._origin_ok(req) and dest in (None, "document")

    def _unrecorded_warning(self, resp: Response) -> Response:
        """Put the views Mabillon could not record at the top of this page, if it is a page shown
        on screen; a download carries none, so the warning waits for the next page shown."""
        if not self._unrecorded or resp.status != 200 or resp.header("Content-Disposition"):
            return resp
        if not (resp.header("Content-Type") or "").startswith("text/html"):
            return resp
        text = resp.text
        at = text.find("<main")
        at = text.find(">", at if at >= 0 else text.find("<body")) + 1
        if at <= 0:
            return resp
        warning = (
            "<div class='flash err' role='alert'>Mabillon could not record that you opened these "
            "pages, so they are not in the activity trail: "
            + html.escape("; ".join(self._unrecorded))
            + ".</div>"
        )
        self._unrecorded = []
        resp.body = (text[:at] + warning + text[at:]).encode("utf-8")
        return resp

    # -- GET

    def _job(self, *kinds: str) -> jobs.Job | None:
        job = self.jobs.current
        if job is None or (kinds and job.kind not in kinds):
            return None
        if self.case is None or job.db != self.case.db:
            return None
        return job

    def _page(self) -> pages.Page:
        flash, self.flash = self.flash, None
        flash_link, self.flash_link = self.flash_link, None
        self._said = flash, flash_link
        marked, self._changed = self._changed, None
        changed = (
            marked[1]
            if marked is not None and self.case is not None and marked[0] == str(self.case.db)
            else frozenset()
        )
        notice, busy = "", False
        job = self._job()
        # asked once for a page, before it reads the case: the page then says one thing throughout,
        # and a job that ends in between has stored how it ended
        self._at_work = job if job is not None and job.running else None
        if job is not None and self._at_work is not None:
            busy = job.kind == "audit"
            searched = job.searched  # read once: the job's thread moves it
            what = {
                "audit": (
                    f"The audit is running: {job.done} of {job.total} claims finished."
                    if searched is None
                    else "The audit's verdicts are done. It is searching the records: "
                    f"{searched[0]} of {searched[1]} claims searched."
                )
                + " <a href='/run'>See its progress</a>.",
                "propose": f"The model is proposing claims: {job.done} of {job.total} "
                "paragraphs. <a href='/setup'>See the claims</a>.",
                "model_check": "Checking the model. <a href='/setup'>See the result</a>.",
            }
            # Audit progress is about the audit: it says all of this itself
            notice = "" if busy and self.path == "/run" else what[job.kind]
        on_cloud, used = self._where_the_ai_ran()
        return pages.Page(
            self.token,
            self.expert,
            flash,
            case_name=None if self.case is None else self.case.name,
            notice=notice,
            busy=busy,
            many_cases=self.home is not None,
            path=self.path,
            cloud=on_cloud,
            cloud_used=used,
            case_key="" if self.case is None else _case_key(self.case),
            stand_in=self._stand_in if self.case is not None else "",
            account=self._signin_on(),
            changed=changed,
            flash_link=flash_link,
        )

    def _page_again(self) -> pages.Page:
        """The frame for a page shown in place of one that failed: it still says what the last
        form did."""
        if self.flash is None:
            self.flash, self.flash_link = self._said
        return self._page()

    def _get(self, conn: sqlite3.Connection, req: Request) -> Response:
        p = req.path
        if p == "/cases":
            return self._cases(req.query.get("new") == "1")
        if p == account_page.HERE:
            return self._settings(conn)
        if p == "/setup":
            return self._html(self._setup(conn, req.query))
        if p == "/run":
            return self._html(self._run(conn, req.query.get("open", "")))
        if p == "/evidence" and "to" in req.query:  # its pager: previous or next
            there = record_page.neighbour(conn, req.query.get("id", ""), req.query["to"])
            return self._redirect(pages.link("/evidence", id=there))
        page = self._page()
        if p == "/":
            cloud = self._cloud_choice(conn)
            ready = cases.readiness(self._open(), conn, cloud)
            return self._html(
                overview_page.overview(conn, page, tuple(ready), cloud, self._timeline())
            )
        if p == "/claims":
            return self._html(
                pages.claims_queue(conn, page, self._next_step(conn), req.query.get("q", ""))
            )
        if p == "/claim":
            held = self._claim_typed
            if held is not None and held[0] == (str(self.case.db), req.query.get("id", "")):
                page.kept, self._claim_typed = error_pages.kept(held[1]), None  # given back once
            body = pages.claim_page(conn, page, req.query.get("id", ""), req.query.get("item", ""))
            return self._html(body) if body else self._not_found(page, "no such claim")
        if p == "/claim/new":
            return self._new_claim(conn, page, req.query)
        if p == "/evidence":
            draft, self._record_form = self._record_form, None  # a refused form refills once
            if draft is not None and draft.case != str(self.case.db):
                draft = None  # typed in another case: never shown here
            body = record_page.evidence_page(conn, page, req.query.get("id", ""), draft)
            return self._html(body) if body else self._not_found(page, "no such evidence item")
        if p == "/identities":
            # a refused answer opens its question again, once, with what was typed; while nothing
            # can be recorded (no name yet, an audit running) it is kept for when it can
            draft = self._people_draft
            if draft is not None and draft.get("case") != str(self.case.db):
                draft = self._people_draft = None  # typed in another case: never shown here
            if self._takes_answers():
                self._people_draft = None
            return self._html(identity_pages.identities_page(conn, page, req.query, draft))
        if p == "/exhibits":
            # an exhibit not saved refills the form as a claim does, above
            back = self._exhibit_draft
            back = back and back.now(str(self.case.db), self.expert)
            self._exhibit_draft = None if self.expert else back
            if back is not None and back.said:
                page.flash = None  # the page says it, beside the field it is about
            return self._html(exhibits_page.exhibits_page(conn, page, back))
        if p == "/exhibit":
            ex_id = req.query.get("id", "")
            body = restore_pages.exhibit_page(conn, page, ex_id, self._typed_for(ex_id))
            return self._html(body) if body else self._not_found(page, "no such exhibit")
        if p == "/exhibit/match":
            body = restore_pages.match_page(conn, page, req.query.get("id", ""))
            return self._html(body) if body else self._not_found(page, "no such match")
        if p == "/selection":
            return self._html(selection_pages.selection_page(conn, page))
        if p == "/selection/context":
            body = context_pages.context_page(
                conn,
                page,
                req.query.get("id", ""),
                req.query.get("from", ""),
                self._timeline(),
                self._linked_from(req),
            )
            return self._html(body) if body else self._not_found(page, "no such message")
        if p == "/request-letter":
            return self._html(letter_page.letter_page(conn, page))
        if p == "/timeline":
            return self._html(timeline_pages.timeline_page(conn, page, self._timeline()))
        if p == "/gaps":
            draft, self._gap_draft = self._gap_draft, None
            typed = draft[1] if draft and draft[0] == str(self.case.db) else None
            return self._html(gaps_page.gaps_page(conn, page, self._timeline(), typed))
        if p in letter_file.FILES:
            return self._letter_file(conn, page, p)
        if p == "/flags/summary.json":
            body = flags.summary_json(conn, req.query.get("pilot", ""))
            return Response(
                200,
                body.encode("utf-8"),
                [
                    ("Content-Type", "application/json; charset=utf-8"),
                    ("Content-Disposition", 'attachment; filename="mabillon-flag-summary.json"'),
                    *self._security_headers(),
                ],
            )
        if p == "/log":
            q, before = req.query, req.query.get("before", "")
            body = log_page.log_page(
                conn,
                page,
                q.get("all") == "1",
                q.get("views") == "1",
                q.get("q", ""),
                int(before) if activity.entry_number(before) else 0,
            )
            return self._html(body)
        if p == "/activity":
            q = req.query
            return self._html(
                activity_page.activity_page(
                    conn, page, q.get("claim", ""), q.get("who", ""), q.get("claims") == "1"
                )
            )
        if p == "/activity.csv":
            return Response(
                200,
                activity.csv_text(activity.steps(conn)).encode("utf-8"),
                [
                    ("Content-Type", "text/csv; charset=utf-8"),
                    ("Content-Disposition", 'attachment; filename="mabillon-activity.csv"'),
                    *self._security_headers(),
                ],
            )
        download = p == "/report.html" or (p == "/report" and req.query.get("download") == "1")
        if p == "/report" and not download:
            return self._html(self._report_page(conn, page, req.window))
        if p == "/report/read" or download:
            case = self._open()
            try:  # handle() checked the log; anchor its newest entry before the report goes out
                audit_log.anchor(conn, audit_log.anchors_path(case.db))
            except audit_log.ChainBroken as err:
                self._close_broken(case)
                self.flash = (f"No report: {err}", True)
                return self._redirect("/cases")
            made = self.clock()
            header = ReportHeader(case.name, self.expert, made)
            try:
                body = render_report(conn, timeline=self._timeline(), header=header)
            except InvariantViolation as err:  # no report: the page it was asked from says why
                return self._html(self._report_page(conn, page, req.window, str(err)), 500)
            if not download:  # on screen, the vendored fonts; a saved copy uses system fonts
                body = body.replace("<style>", f"<style>{theme.FONT_CSS}{REPORT_SAID_CSS}", 1)
                # On screen only: a way back into the app and a way to save it, at the top and
                # again at the end, so a reader at the foot of a long report need not scroll up.
                links = (
                    "<p class='screen-only screen-back'><a href='/'>Back to the "
                    "case</a> · <a href='/report?download=1'>Save this report (HTML)</a></p>"
                )
                body = body.replace(
                    "<h1>Mabillon claims report</h1>",
                    f"{links}{report_said(page.flash)}<h1>Mabillon claims report</h1>",
                    1,
                )
                head, end, tail = body.rpartition("</body>")
                body = f"{head}{links}{end}{tail}" if end else body
            resp = self._html(body)
            if download:
                name = _report_file_name(case.name, made)
                resp.headers.append(("Content-Disposition", f'attachment; filename="{name}"'))
                resp.on_saved = functools.partial(self._note_saved, str(case.db), made)
            return resp
        return self._not_found(page, "no such page")

    def _note_saved(self, db_path: str, made: datetime, path: Path | None) -> None:
        """What Mabillon's own window did with a report it was given. The message names the file
        and its folder; a file name with a word Mabillon never prints (the case's name is in it)
        is left to the page, which cites it."""
        from ui.downloads import downloads_folder  # it imports this module

        self._report_saved = (db_path, made, path is not None)
        if path is not None:
            ours = path.parent == downloads_folder()
            name = "the report" if FORBIDDEN_WORDS.search(path.name) else path.name
            where = "your Downloads folder" if ours else str(path.parent)
            self.flash = (f"Saved {name} in {where}.", False)
        elif self.flash is not None and FORBIDDEN_WORDS.search(self.flash[0]):
            self.flash = ("The report was not saved: Mabillon could not write the file.", True)

    def _report_page(
        self, conn: sqlite3.Connection, page: pages.Page, window: bool, refused: str = ""
    ) -> str:
        """The page in front of the report. refused: why the report just asked for was not made."""
        case = self._open()
        ours = self._report_saved
        made, saved = ours[1:] if ours is not None and ours[0] == str(case.db) else (None, False)
        save = report_page.Save(
            _report_file_name(case.name, self.clock()),
            window,
            report_page.last_copy(conn, made, saved),
        )
        ready = cases.readiness(case, conn, self._cloud_choice(conn))
        page.path = "/report"  # its place in the bar, also when a refused report brought it up
        return report_page.report_page(conn, page, save, tuple(ready), self._timeline(), refused)

    # -- POST

    def _post(self, conn: sqlite3.Connection | None, req: Request) -> Response:
        f = req.form
        back = f.get("next", "")
        if not back.startswith("/") or back.startswith("//"):
            back = "/"
        settings = _from_settings(f)
        # refused, these two come back to their own form, never to the case that is open
        back = {"/case/open": "/cases", "/case/new": "/cases?new=1"}.get(req.path, back)
        verb = NOT_DONE.get(req.path, "Not recorded")
        if settings:
            verb = "Not removed" if req.path == "/cloud/key/remove" else "Not saved"
        handlers: dict[str, Callable[[], str]] = {
            "/expert": lambda: (self._save_name if settings else self._set_expert)(conn, f),
            "/case/new": lambda: self._new_case(f),
            "/case/open": lambda: self._open_case(f),
            "/case/encrypt": lambda: self._encrypt(f),
            "/case/lock": lambda: self._lock(),
            "/case/backup": lambda: self._backup(f),
            "/case/passphrase": lambda: self._change_passphrase(f),
            "/case/recovery/done": lambda: self._recovery_done(),
            "/case/recovery/new": lambda: self._new_recovery(f),
            "/case/remove_file": lambda: self._remove_file(conn, f),  # type: ignore[arg-type]
            "/evidence/decide": lambda: self._decide(conn, f),  # type: ignore[arg-type]
            "/evidence/confirm": lambda: self._confirm(conn, f),  # type: ignore[arg-type]
            "/verdict": lambda: self._verdict(conn, f),  # type: ignore[arg-type]
            "/rationale/acknowledge": lambda: self._acknowledge(conn, f),  # type: ignore[arg-type]
            "/claim/edit": lambda: self._edit_claim(conn, f),  # type: ignore[arg-type]
            "/claims/accept": lambda: self._accept_paragraph(conn, f),  # type: ignore[arg-type]
            "/claim/type": lambda: self._set_type_back(conn, f),  # type: ignore[arg-type]
            "/claims/accept_all": lambda: self._accept_all(conn, f),  # type: ignore[arg-type]
            "/claim/add": lambda: self._add_claim(conn, f),  # type: ignore[arg-type]
            "/claims/move": lambda: self._move_claim(conn, f),  # type: ignore[arg-type]
            "/claims/propose": lambda: self._propose(),
            "/stipulate": lambda: self._stipulate(conn, f),  # type: ignore[arg-type]
            "/stipulation/withdraw": lambda: self._withdraw(conn, f),  # type: ignore[arg-type]
            "/device/names": lambda: self._name_device(conn, f),  # type: ignore[arg-type]
            "/device/zone": lambda: self._set_zone(conn, f),  # type: ignore[arg-type]
            "/device/zone-answer": lambda: self._answer_zone(conn, f),  # type: ignore[arg-type]
            "/person/add": lambda: self._add_person(conn, f),  # type: ignore[arg-type]
            "/person/remove": lambda: self._remove_person(conn, f),  # type: ignore[arg-type]
            "/person/aliases": lambda: self._set_aliases(conn, f),  # type: ignore[arg-type]
            "/event/add": lambda: self._add_event(conn, f),  # type: ignore[arg-type]
            "/event/remove": lambda: self._remove_event(conn, f),  # type: ignore[arg-type]
            "/identity/decide": lambda: self._decide_link(conn, f),  # type: ignore[arg-type]
            "/identity/link": lambda: self._link_account(conn, f),  # type: ignore[arg-type]
            "/identity/look": lambda: self._look_for_links(conn),  # type: ignore[arg-type]
            "/redecide": lambda: self._redecide(conn),  # type: ignore[arg-type]
            "/testability/decide": lambda: self._decide_repair(conn, f),  # type: ignore[arg-type]
            "/near-miss/answer": lambda: self._answer_near_miss(conn, f),  # type: ignore[arg-type]
            "/testability/confirm": lambda: self._confirm_agent_fail(conn, f),  # type: ignore[arg-type]
            "/claim-search/decide": lambda: self._decide_claim_part(conn, f),  # type: ignore[arg-type]
            "/claim-search/same-event": lambda: self._answer_same_event(conn, f),  # type: ignore[arg-type]
            "/model/check": lambda: self._check_model(),
            "/audit/start": lambda: self._start_audit(conn, f),  # type: ignore[arg-type]
            "/audit/stop": lambda: self._stop_audit(),
            "/cloud/case": lambda: self._cloud_case(conn, f),  # type: ignore[arg-type]
            "/cloud/key": lambda: (self._save_key if settings else self._cloud_key)(f),
            "/cloud/key/remove": self._remove_key if settings else self._cloud_key_remove,
            "/exhibit/add": lambda: self._add_exhibit(conn, f),  # type: ignore[arg-type]
            "/exhibit/remove": lambda: self._remove_exhibit(conn, f),  # type: ignore[arg-type]
            "/exhibit/rematch": lambda: self._rematch(conn, f),  # type: ignore[arg-type]
            "/exhibit/correct": lambda: self._correct_exhibit(conn, f),  # type: ignore[arg-type]
            "/timeline/settings": lambda: self._timeline_settings(conn, f),  # type: ignore[arg-type]
            "/flag/add": lambda: self._add_flag(conn, f),  # type: ignore[arg-type]
            "/flag/withdraw": lambda: self._withdraw_flag(conn, f),  # type: ignore[arg-type]
            "/activity/report": lambda: self._activity_in_report(conn, f),  # type: ignore[arg-type]
        }
        handler = handlers.get(req.path)
        if handler is None:
            page = self._page()
            back, typed = self._way_back(page, req), error_pages.typed_in(req.path, f)
            return self._html(error_pages.no_such_step(page, back, typed), 404)
        try:
            if req.path == "/exhibit/correct" and self.case is not None:
                self._correction = {k: f.get(k, "") for k in ("id", "label", "text")}
                self._correction["case"] = str(self.case.db)
            if req.path == "/claim/add" and self.case is not None:
                back = self._keep_claim(conn, f, back)  # type: ignore[arg-type]
            if req.path == "/exhibit/add" and self.case is not None:
                self._exhibit_draft = exhibits_page.draft(f, str(self.case.db))
            # a form of One record, kept the same way, but only until the next form is sent; a
            # link left from a message nobody saw goes too, so no other message carries it
            self._record_form = self._onward = self.flash_link = self._claim_typed = None
            if "asks" in f and self.case is not None:
                self._record_form = record_page.Draft(str(self.case.db), f)
            if req.path in identity_pages.KEPT and self.case is not None:
                kept = {k: v for k, v in f.items() if k not in ("token", "for_case", "next")}
                self._people_draft = {**kept, "path": req.path, "case": str(self.case.db)}
            self._guard(req.path)
            msg = handler()
            self.flash = (msg, False)
            if "asks" in f:
                self._record_form = None
            if req.path in identity_pages.KEPT:
                self._people_draft = None
            if self._onward:  # a decision there leads on, and its message leads back to it
                self.flash_link = ("Change", back)
                back = self._onward
            if req.path in ("/case/new", "/case/open"):
                back = "/setup#recovery" if self._recovery_for_open() else self._landing()
            if req.path == "/case/encrypt":
                back = "/setup#recovery"
            if req.path == "/case/lock":
                back = "/cases"
            if req.path in ("/exhibit/add", "/exhibit/correct") and self._added:
                back = pages.link("/exhibit", id=self._added)
            back = setup_forms.onward(f) or back
            if not msg:  # the page it leads to says it
                self.flash = None
        except (
            ReviewError,
            audit_log.ChainBroken,
            CaseFileMissing,
            CaseLocked,
            EncryptionError,
            ExhibitError,
            InvariantViolation,
            ValueError,
            *db.IntegrityError,
        ) as err:
            people = req.path.startswith(("/person/", "/identity/"))
            said = identity_pages.plainly(str(err)) if people else str(err)
            if req.path == "/case/new":
                self._not_made, said = cases_page.not_made(f, err)
            self.flash = (f"{verb}: {said}", True)
            if req.path in identity_pages.KEPT and self._people_draft and self._takes_answers():
                self._people_draft["error"] = said
                if req.path != "/person/aliases":  # that one goes back to its person
                    back = "/identities#answer"  # what was typed, and why it was refused
            if req.path == "/timeline/settings" and "tolerance_min" not in f:
                back = "/gaps#shortest"  # the form, open, with the number as it was typed
            if (
                isinstance(err, audit_log.ChainBroken)
                and self.case is not None
                and req.path not in ("/case/open", "/case/new")  # not the open case's log
            ):
                self._close_broken(self.case)  # e.g. encrypting a case blocked since it opened
                back = "/cases"
            if isinstance(err, setup_forms.FieldError):
                self.flash_link = err.link
            self._give_back(req.path, f, back)
            draft = setup_forms.kept(req.path, f, err) if back.startswith("/setup") else None
            if draft is not None and self.case is not None:
                self._setup_draft = {**draft, "case": str(self.case.db)}
        except db.OperationalError as err:  # the audit held the database too long
            self.flash = (f"{verb}, the case database was busy ({err}). Try again.", True)
        return self._redirect(back)

    def _give_back(self, path: str, f: dict[str, str], back: str) -> None:
        """What a refused form of a claim's page held, for that page to give back."""
        at = urlsplit(back)
        claim = "".join(parse_qs(at.query).get("id", [])[:1])
        held = error_pages.typed_in(path, f)
        if at.path == "/claim" and claim and held and self.case is not None:
            self._claim_typed = (str(self.case.db), claim), held

    def _takes_answers(self) -> bool:
        """Whether an answer about a person or an account can be recorded now."""
        job = self._job("audit")
        return bool(self.expert) and not (job is not None and job.running)

    def _guard(self, path: str) -> None:
        job = self.jobs.current
        if job is not None and job.running and job.kind in NEEDS_NO_JOB.get(path, ()):
            what = {
                "audit": "the audit",
                "propose": "claim proposal",
                "model_check": "the model check",
            }[job.kind]
            raise ReviewError(f"wait until {what} finishes (or stop it)")
        if path == "/redecide" and self.case is not None:
            conn = connect_existing(self.case.db)
            try:
                if pipeline.view_run(conn) != pipeline.last_run(conn):
                    raise ReviewError(
                        "the latest audit has not finished; resume it before re-running the "
                        "verdicts"
                    )
            finally:
                conn.close()

    def _timeline(self) -> timeline_settings.Settings:
        return timeline_settings.from_case(self._open().settings)

    def _timeline_settings(self, conn: sqlite3.Connection, f: dict[str, str]) -> str:
        """Both settings, from the Timeline; from Gaps in the records only the shortest gap, the
        one number that page shows and sends, and the tolerance stays as it is."""
        case, old, gap = self._open(), self._timeline(), f.get("gap_hours", "")
        if "tolerance_min" not in f:
            self._gap_draft = (str(case.db), gap)
            s = timeline_settings.save(case, conn, self.actor, str(old.tolerance_min), gap)
            self._gap_draft = None
            return gaps_page.saved(old, s)
        s = timeline_settings.save(case, conn, self.actor, f["tolerance_min"], gap)
        return (
            f"Saved: time tolerance {s.tolerance_min} min, shortest quiet stretch "
            f"{s.gap_hours} h. Findings only; no verdict changes."
        )

    def _activity_in_report(self, conn: sqlite3.Connection, f: dict[str, str]) -> str:
        include = f.get("include") == "1"
        if not activity.set_in_report(
            conn, self.clock(), self.actor, include, session=self.session
        ):
            return (
                "No change: the report already "
                + ("includes" if include else "leaves out")
                + (" examiner activity.")
            )
        if include:
            return "The report now includes examiner activity, with time on page, for this case."
        return "The report now leaves out examiner activity for this case."

    def _set_expert(self, conn: sqlite3.Connection | None, f: dict[str, str]) -> str:
        before = self.expert
        self._take_name(conn, f.get("name", ""))
        if before is not None and before != self.expert and conn is not None:
            return (
                f"Reviewing as {self.expert} (was {before}). The change is in the audit log; "
                "decisions from now on carry the new name."
            )
        return f"Reviewing as {self.expert}. Your name is recorded with every decision."

    def _take_name(self, conn: sqlite3.Connection | None, typed: str) -> bool:
        """The name decisions carry from now on, remembered on this computer. False when it could
        not be written there, so it holds for this launch only."""
        name, before = _person_name(typed), self.expert
        if before is not None and before != name and conn is not None:
            # A change of name mid-case is on the record: decisions before and after it carry
            # different names, and the log says they came from one screen. It is logged first, so
            # a name the log could not take is not used either.
            who = f"expert:{name}"
            cases._logged(
                conn,
                self.clock(),
                who,
                "reviewer.rename",
                {"from": f"expert:{before}", "to": who, "session": self.session},
            )
        self.expert = name
        if self.name_file is None:
            return True
        try:
            self.name_file.parent.mkdir(parents=True, exist_ok=True)
            self.name_file.write_text(json.dumps({"name": name}), encoding="utf-8")
        except OSError:
            return False
        return True

    def _decide(self, conn: sqlite3.Connection, f: dict[str, str]) -> str:
        if "asks" in f:
            done = self._decide_record(conn, f)
            return f"Recorded: {done.what}. {done.then}"
        status = EvidenceStatus(f.get("status", ""))
        if status == EvidenceStatus.AI_ACCEPTED:
            raise ReviewError("an expert accepts, dismisses or reopens")
        eid, seen = f.get("id", ""), f.get("seen", "")
        actions.decide_evidence(conn, eid, status, self.actor, f.get("reason", ""), seen=seen)
        st = _claim_of(conn, eid)
        if st is not None and st.needs_audit:
            then = "The verdict waits for the next full audit"
        else:
            then = "Re-run the verdicts when you are ready"
        return f"Recorded: {status.value}. {then}; the verdict does not change until then."

    def _decide_record(self, conn: sqlite3.Connection, f: dict[str, str]) -> record_page.Recorded:
        """A form of One record: every part of the claim it asks about, or none."""
        done = record_page.decide(conn, f, self.actor)
        self._onward = done.onward
        return done

    def _decide_repair(self, conn: sqlite3.Connection, f: dict[str, str]) -> str:
        """The claim page's card: accept or reject one testability proposal."""
        choice = f.get("decision", "")
        if choice not in ("accept", "reject"):
            raise ReviewError("accept or reject the agent's proposal")
        try:
            attempt = int(f.get("attempt", ""))
        except ValueError:
            raise ReviewError("no agent proposal named") from None
        actions.decide_repair(
            conn,
            f.get("claim", ""),
            f.get("run", ""),
            attempt,
            choice == "accept",
            self.actor,
            f.get("reason", ""),
        )
        if choice == "reject":
            return "Recorded: rejected. No later audit uses the agent's proposal."
        return (
            "Recorded: accepted. The next audit tests the claim with these assumptions, if the "
            "agent gives them again for this claim's text; nothing changes until then."
        )

    def _decide_claim_part(self, conn: sqlite3.Connection, f: dict[str, str]) -> str:
        """The claim page's card: the expert's decision on one part the claim search proposed
        (rule 5, rules 0.12.0). The verdicts are re-run when it gives the claim another one."""
        choice = f.get("decision", "")
        if choice not in {a.value for a in PartAction}:
            raise ReviewError("accept, reject or decide this part yourself")
        action = PartAction(choice)
        own = action is PartAction.OVERRULE
        moves = actions.decide_claim_part(
            conn,
            f.get("claim", ""),
            f.get("part", ""),
            action,
            self.actor,
            f.get("reason", ""),
            says=PartFinding(f["says"]) if own and f.get("says") else None,
            on_record=(f.get("on_record") or None) if own else None,
            seen=f.get("seen", ""),
        )
        done = {
            PartAction.ACCEPT: "Recorded: accepted",
            PartAction.REJECT: "Recorded: rejected",
            PartAction.REOPEN: "Taken back",
        }.get(action, "Recorded: your own finding")
        return self._after_part(conn, f.get("claim", ""), done, moves)

    def _answer_same_event(self, conn: sqlite3.Connection, f: dict[str, str]) -> str:
        """Rule 5's one question about records that nothing links."""
        if f.get("same") not in ("yes", "no"):
            raise ReviewError("answer yes or no")
        claim = f.get("claim", "")
        moves = actions.answer_same_event(
            conn,
            claim,
            [f"part:{claim}|{x}" for x in f.get("parts", "").split()],
            f["same"] == "yes",
            self.actor,
            f.get("reason", ""),
            seen=f.get("seen", ""),
        )
        return self._after_part(conn, claim, "Answer recorded", moves)

    def _after_part(self, conn: sqlite3.Connection, claim: str, done: str, moves: bool) -> str:
        if moves:
            try:
                return f"{done}. {self._redecide(conn)}"
            except audit_log.ChainBroken:
                raise  # _post closes the case
            except Exception as err:  # noqa: BLE001 - the decision is recorded either way
                return f"{done}. The verdicts were not re-run: {err}."
        left = search_card.shown(conn, pipeline.view_run(conn), claim)
        n = left.undecided if left else 0
        waits = f" {n} part{'' if n == 1 else 's'} of this claim left to decide." if n else ""
        return f"{done}. The verdict stays as it is.{waits}"

    def _confirm_agent_fail(self, conn: sqlite3.Connection, f: dict[str, str]) -> str:
        """Rules 0.4.0's step: confirm a failed check on an assumption the testability agent
        proposed, with the expert's reason in the audit log, then re-run the verdicts so the
        claim shows the result."""
        if pipeline.view_run(conn) != pipeline.last_run(conn):
            raise ReviewError(
                "the latest audit has not finished; resume it before confirming a contradiction"
            )
        actions.confirm_agent_fail(
            conn,
            f.get("claim", ""),
            f.get("check", ""),
            self.actor,
            f.get("reason", ""),
            seen=f.get("seen", ""),
        )
        done = "Failed check confirmed"
        try:
            return f"{done}. {self._redecide(conn)}"
        except audit_log.ChainBroken:
            raise  # _post closes the case
        except Exception as err:  # noqa: BLE001 - the confirm is recorded either way
            return f"{done} and recorded. The verdicts were not re-run: {err}."

    def _answer_near_miss(self, conn: sqlite3.Connection, f: dict[str, str]) -> str:
        """Rule 1c's step (rules 0.9.0): the expert says whether the claim is about a near miss
        and wrong about it, with the reason in the audit log, then the verdicts re-run so the
        claim shows the result."""
        answer = f.get("answer", "")
        if answer not in ("yes", "no"):
            raise ReviewError("answer yes or no")
        if pipeline.view_run(conn) != pipeline.last_run(conn):
            raise ReviewError("the latest audit has not finished; resume it before answering")
        actions.answer_near_miss(
            conn,
            f.get("claim", ""),
            f.get("check", ""),
            answer == "yes",
            self.actor,
            f.get("reason", ""),
            seen=f.get("seen", ""),
        )
        done = "Answer recorded"
        try:
            return f"{done}. {self._redecide(conn)}"
        except audit_log.ChainBroken:
            raise  # _post closes the case
        except Exception as err:  # noqa: BLE001 - the answer is recorded either way
            return f"{done}. The verdicts were not re-run: {err}."

    def _confirm(self, conn: sqlite3.Connection, f: dict[str, str]) -> str:
        """Rule 1b's one-click step: decide a contradiction waiting for the expert, with the
        expert's reason in the audit log, then re-run the verdicts so the claim shows the result."""
        if pipeline.view_run(conn) != pipeline.last_run(conn):
            raise ReviewError(
                "the latest audit has not finished; resume it before confirming a contradiction"
            )
        if "asks" in f:
            what = self._decide_record(conn, f).what
            done = f"{what[:1].upper()}{what[1:]}"
        else:
            done = self._confirm_item(conn, f)
        try:
            return f"{done}. {self._redecide(conn)}"
        except audit_log.ChainBroken:
            raise  # _post closes the case
        except Exception as err:  # noqa: BLE001 - the decision is recorded either way (Codex on #98)
            return f"{done} and recorded. The verdicts were not re-run: {err}."

    def _confirm_item(self, conn: sqlite3.Connection, f: dict[str, str]) -> str:
        """The claim page's confirm, which asks about one item."""
        status = EvidenceStatus(f.get("status", ""))
        if status not in (EvidenceStatus.ACCEPTED, EvidenceStatus.DISMISSED):
            raise ReviewError("confirm or dismiss the contradiction")
        eid = f.get("id", "")
        # A page left open across a later audit may post an item that is no longer the one
        # waiting on this claim (Codex on #98): only an item the latest run shows as waiting.
        st = _claim_of(conn, eid)
        item = next((x for x in st.evidence if x.id == eid), None) if st else None
        if st is None or item is None or not (st.contradiction_found and st.to_confirm(item)):
            raise ReviewError(
                "this contradiction is not waiting for you in the latest audit; reload the claim"
            )
        seen = f.get("seen", "")
        actions.decide_evidence(conn, eid, status, self.actor, f.get("reason", ""), seen=seen)
        return "Contradiction confirmed" if status == EvidenceStatus.ACCEPTED else "Dismissed"

    def _verdict(self, conn: sqlite3.Connection, f: dict[str, str]) -> str:
        claim, note, seen = f.get("claim", ""), f.get("note", ""), f.get("seen", "")
        if f.get("action") == "confirm":
            override = actions.confirm_verdict(conn, claim, self.actor, note, seen=seen)
            stays = " It stays an expert override, with its note." if override else ""
            return f"Verdict on {_named(conn, claim)} confirmed.{stays}"
        verdict = Verdict(f.get("verdict", ""))
        actions.override_verdict(conn, claim, verdict, self.actor, note, seen=seen)
        return f"Verdict on {_named(conn, claim)} overridden: {verdict.value}."

    def _acknowledge(self, conn: sqlite3.Connection, f: dict[str, str]) -> str:
        """The expert has seen that an item's rationale is withheld (core/review/withheld.py)."""
        w, new = withheld.acknowledge(conn, f.get("id", ""), self.actor)
        if not new:
            return f"Already acknowledged, by {w.acknowledged_by}."
        return "Acknowledged. The audit log records the item, the word and the rationale's SHA-256."

    def _edit_claim(self, conn: sqlite3.Connection, f: dict[str, str]) -> str:
        status = ClaimStatus(f.get("status", ""))
        text = f.get("text") if status == ClaimStatus.EDITED else None
        if text is not None:
            text = text.strip()
            if not text:
                raise ReviewError("the claim text is empty")
        actions.set_claim_status(conn, f.get("claim", ""), status, self.actor, text)
        if setup_forms.onward(f):  # the last one of its paragraph: the page goes to the next
            self.flash_link = ("Go back", f.get("next", ""))
        return f"Claim {_named(conn, f.get('claim', ''))} is {status.value}."

    def _accept_paragraph(self, conn: sqlite3.Connection, f: dict[str, str]) -> str:
        with db.together(conn) as one:
            done, self.flash_link = setup_forms.accept_claims(one, f, self.actor)
        return done

    def _set_type_back(self, conn: sqlite3.Connection, f: dict[str, str]) -> str:
        cid = f.get("claim", "")
        back = actions.set_type_back(conn, cid, self.actor).value.replace("_", " ")
        return f"{_named(conn, cid)} is listed as {back} again. Its words are unchanged."

    def _accept_all(self, conn: sqlite3.Connection, f: dict[str, str]) -> str:
        """Accept, as written, the proposed claims the page listed (only those: a claim
        proposed after the page was drawn was not read, so it waits), except each claim that
        does not say which record it means, leaves out or changes a limit its paragraph gives,
        gives a date, time or count that may be another record's, writes a name or number its
        paragraph does not, or takes a detail from the earlier place sent with it
        (core/claims/left_out.py), which wait to be decided one by one. Each of those says why
        beside its paragraph, so the answer leads to the first."""
        shown = list(dict.fromkeys(c for c in f.get("claims", "").split(",") if c))
        still = {
            r[0]
            for r in conn.execute("SELECT id FROM claims WHERE status = 'proposed'")
            if r[0] in shown
        }
        if not still:
            raise ReviewError("no proposed claim from that list is still waiting")
        held: list[str] = []  # to be decided one by one
        log = Proposals(conn)
        with db.together(conn) as one:
            for cid in (c for c in shown if c in still):
                text, kind, para = one.execute(
                    "SELECT text, claim_type, paragraph_id FROM claims WHERE id = ?", (cid,)
                ).fetchone()
                if why_alone(one, para, text, kind, log):
                    held.append(cid)
                else:
                    actions.set_claim_status(one, cid, ClaimStatus.ACCEPTED, self.actor)
        done = len(still) - len(held)
        left = conn.execute("SELECT COUNT(*) FROM claims WHERE status = 'proposed'").fetchone()[0]
        out = "No claim was accepted."
        if done:
            out = f"Accepted {done} claim{'s' if done != 1 else ''} as written."
        if held:
            it = len(held) == 1
            out += (
                f" {len(held)} left for you to decide one by one:"
                f" {', '.join(_named(conn, c) for c in held)}."
                f" {'Its paragraph shows' if it else 'Their paragraphs show'} why."
            )
            if where := setup_claims.beside(conn, held[0]):
                self.flash_link = ("Go to it" if it else "Go to the first", where)
        if (newer := left - len(held)) > 0:
            out += f" {newer} more proposed since that page was drawn; decide on them below."
        return out

    def _new_claim(
        self, conn: sqlite3.Connection, page: pages.Page, query: dict[str, str]
    ) -> Response:
        """Add a claim, with a refused one back in its paragraph's form. It is kept while no form
        can take it (a job is running) and until the examiner has given a name. Once a form has
        shown it, it stays there for a reload or a way back, and goes when the examiner moves on
        to the list or to another paragraph."""
        here = query.get("paragraph", "")
        job = self._at_work
        if job is not None and job.kind not in ("audit", "propose"):
            job = None
        draft = self._claim_draft
        if draft is not None and (
            draft["case"] != str(self.case.db)  # type: ignore[union-attr]  # never shown here
            or ("shown" in draft and draft["paragraph"] != here)
        ):
            draft = self._claim_draft = None
        if draft is not None:
            its = claim_new_page.paragraph(claim_new_page.document(conn), draft["paragraph"])
            draft["paragraph"] = "" if its is None else its.id  # its document may be gone
        body = claim_new_page.new_claim_page(
            conn,
            page,
            draft,
            paragraph_id=here,
            find=query.get("q", ""),
            unclaimed=query.get("show") == "unclaimed",
            job=job,
        )
        if body is None:
            return self._not_found(page, "no such paragraph")
        in_a_form = here and job is None and self.expert
        if draft is not None and in_a_form and draft["paragraph"] in ("", here):
            draft.update(paragraph=here, shown="1")
        return self._html(body)

    def _keep_claim(self, conn: sqlite3.Connection, f: dict[str, str], back: str) -> str:
        """Keep what the examiner typed for the form, in case anything refuses it, a running job
        included. It belongs to this case and is shown in no other. Returns where the answer goes:
        the page the claim was written on."""
        x = claim_new_page.paragraph(claim_new_page.document(conn), f.get("paragraph", ""))
        kept = {k: f.get(k, "") for k in ("text", "id", "type", "as_written", "name")}
        here = "" if x is None else x.id
        self._claim_draft = {**kept, "paragraph": here, "case": str(self.case.db)}  # type: ignore[union-attr]
        return claim_new_page.address(here) if back == "/" or x is None else back

    def _add_claim(self, conn: sqlite3.Connection, f: dict[str, str]) -> str:
        """Add a claim the examiner wrote. A name typed in the same form is taken first: the claim
        is recorded under it."""
        x = claim_new_page.paragraph(claim_new_page.document(conn), f.get("paragraph", ""))
        if x is None:
            raise ReviewError("choose the paragraph the claim comes from.")
        if self.expert is None:
            with suppress(ReviewError):  # stops() says what is in the way, a name included
                self._set_expert(conn, f)
        found = claim_new_page.stops(conn, x, f, self.expert is not None)
        if found:
            if found[0].twin is not None:
                self.flash_link = ("Open it", pages.link("/claim", id=found[0].twin[1].id))
            raise ReviewError(found[0].says)
        cid = f["id"].strip()
        kind = ClaimType(f["type"])  # stops() has read it
        actions.add_claim(conn, cid, x.id, f["text"].strip(), kind, self.actor)
        self._claim_draft = None
        return f"Added {_named(conn, cid)} from {x.where}."

    def _name_device(self, conn: sqlite3.Connection, f: dict[str, str]) -> str:
        with db.together(conn) as one:
            kept = setup_forms.name_phones(one, f, self.actor)
        if kept is None:
            return "No name was changed."
        if not kept:
            return "Names cleared." + _applies(conn, " Run the audit again to apply it.")
        return f"Saved {', '.join(kept)}." + _applies(
            conn, " Run the audit again so claims that name it are tested."
        )

    def _set_zone(self, conn: sqlite3.Connection, f: dict[str, str]) -> str:
        if f.get("zone", "").strip():  # an empty one clears the zone given before
            setup_forms.check_zone(f.get("device", ""), f["zone"])
        zone = actions.set_device_zone(
            conn, f.get("device", ""), f.get("zone", ""), self.actor, shown_file=f.get("file")
        )
        if zone is None:
            return "Time zone cleared." + _applies(conn, " Run the audit again to apply it.")
        return f"Saved {zone}." + _applies(
            conn, " Run the audit again so time ranges on this phone are read in it."
        )

    def _answer_zone(self, conn: sqlite3.Connection, f: dict[str, str]) -> str:
        """The examiner's one answer for a phone to the phone-zone question (zone_hold)."""
        got = actions.answer_zone_question(
            conn, f.get("device", ""), f.get("answer", ""), self.actor, shown_file=f.get("file")
        )
        return f"Saved \u201c{dict(zone_hold.CHOICES)[got]}\u201d." + _applies(
            conn, " Run the audit again to apply it."
        )

    def _stipulate(self, conn: sqlite3.Connection, f: dict[str, str]) -> str:
        with db.together(conn) as one:
            said = setup_forms.say_of_phones(one, f, self.actor)
            propose_links(one)  # a renamed owner may carry other names now
        return said

    # -- people and accounts

    def _add_person(self, conn: sqlite3.Connection, f: dict[str, str]) -> str:
        """The answer to "Who is NAME?" (ui/identity_pages.py): a new person, another name for
        somebody here, or a name to set aside or to take back. A form with none is refused."""
        name, who = " ".join(f.get("name", "").split()), f.get("who", "")
        if who == "other":
            return self._same_person(conn, name, f.get("same_as", ""))
        if who in ("none", "alike"):
            why = set_aside.NOBODY if who == "none" else set_aside.ALIKE
            name = set_aside.set_aside(conn, name, why, self.actor)
            self.flash_link = ("Change", pages.link("/identities", name=name))
            return f"Set aside: {name} is {why}."
        if who == "back":
            return f"{set_aside.take_back(conn, name, self.actor)} is a name to place again."
        if who != "new":
            raise ReviewError("choose an answer")
        with db.together(conn) as one:
            pid = actions.add_person(one, name, self.actor)
            n = sum(lid.endswith(f"|{pid}") for lid in propose_links(one).added)
        carry = f"{n:,} accounts carry" if n > 1 else f"{'1' if n else 'No'} account carries"
        return f"Added {name}. {carry} a part of the name."

    def _same_person(self, conn: sqlite3.Connection, name: str, person: str) -> str:
        from core.identity import aliases

        if not person:
            raise ReviewError("choose who it is")
        have = [a.alias for a in aliases.stored(conn) if a.person_id == person]
        actions.set_aliases(conn, person, [*have, name], self.actor)
        row = conn.execute("SELECT name FROM persons WHERE id = ?", (person,)).fetchone()
        self.flash_link = ("Change", f"/identities#{quote(person, safe='')}")
        return f"{name} is another name for {row[0]}." + _applies(
            conn, " It counts from the next full audit."
        )

    def _remove_person(self, conn: sqlite3.Connection, f: dict[str, str]) -> str:
        actions.remove_person(conn, f.get("id", ""), self.actor)
        return "Person removed." + _applies(conn, " It counts from the next full audit.")

    def _set_aliases(self, conn: sqlite3.Connection, f: dict[str, str]) -> str:
        names = [n for n in f.get("aliases", "").split(",") if n.strip()]
        kept = actions.set_aliases(conn, f.get("id", ""), names, self.actor)
        if not kept:
            return "Other names cleared." + _applies(conn, " It applies on the next audit run.")
        return f"Saved {', '.join(kept)}." + _applies(
            conn, " Run the audit again so claims that use them are tested."
        )

    def _add_event(self, conn: sqlite3.Connection, f: dict[str, str]) -> str:
        first = f.get("first_day", "")
        name = actions.add_event(
            conn,
            f.get("name", ""),
            first,
            f.get("last_day", "") or first,
            f.get("paragraph", ""),
            f.get("defined_as", ""),
            self.actor,
        )
        return f"Saved the event {name}." + _applies(
            conn, " Run the audit again so claims dated by it are tested."
        )

    def _remove_event(self, conn: sqlite3.Connection, f: dict[str, str]) -> str:
        actions.remove_event(conn, f.get("name", ""), self.actor)
        return "Event removed. It applies on the next audit run."

    def _decide_link(self, conn: sqlite3.Connection, f: dict[str, str]) -> str:
        """The answer to "Did NAME use ACCOUNT?" for a link the case holds. Only the answer the
        expert chose is recorded: a form with none is refused."""
        answer, lid = f.get("status", ""), f.get("id", "")
        if answer not in ANSWERED:
            raise ReviewError("choose an answer")
        actions.decide_identity_link(
            conn, lid, IdentityLinkStatus(answer), self.actor, f.get("note", "")
        )
        self.flash_link = ("Change", pages.link("/identities", link=lid))
        return f"Recorded for {linked_label(conn, lid)}: {ANSWERED[answer]}."

    def _link_account(self, conn: sqlite3.Connection, f: dict[str, str]) -> str:
        """The same answer for an account and a person the expert picked: a yes ties them, and
        anything else records nothing."""
        account, answer = f.get("account", ""), f.get("use", "")
        if answer == "no":
            return f"Nothing recorded for {account_label(conn, account)}."
        if answer != "yes":
            raise ReviewError("choose an answer")
        lid = actions.link_account(
            conn, account, f.get("person", ""), self.actor, f.get("note", "")
        )
        self.flash_link = ("Change", pages.link("/identities", link=lid))
        return f"Recorded for {account_label(conn, account)}: confirmed."

    def _look_for_links(self, conn: sqlite3.Connection) -> str:
        found = propose_links(conn)
        said = []
        if n := len(found.added):
            said.append(f"{count(n, 'new account')} to decide")
        if n := len(found.removed):
            said.append(f"{count(n, 'account')} no longer proposed: the names no longer match")
        return f"Looked again: {'; '.join(said) or 'nothing new'}."

    def _add_flag(self, conn: sqlite3.Connection, f: dict[str, str]) -> str:
        if "asks" in f:  # One record: a flag for each part that carries the label
            return record_page.flag(conn, f, self.actor)
        flags.add_flag(
            conn,
            f.get("claim", ""),
            f.get("kind", ""),
            self.actor,
            evidence_id=f.get("evidence") or None,
            should_be=f.get("should_be", flags.NOT_SURE),
            record=f.get("record", ""),
            note=f.get("note", ""),
            seen_run=f.get("seen_run") if "seen_run" in f else None,
        )
        return "Flag saved for your error log. It changes no verdict and nothing is sent."

    def _withdraw_flag(self, conn: sqlite3.Connection, f: dict[str, str]) -> str:
        flags.withdraw_flag(conn, f.get("flag", ""), self.actor)
        return "Flag withdrawn. It stays in the audit log and no longer counts."

    def _withdraw(self, conn: sqlite3.Connection, f: dict[str, str]) -> str:
        actions.withdraw_stipulation(conn, f.get("id", ""), self.actor, seen=f.get("user"))
        return "Stipulation withdrawn." + _applies(conn, setup_forms.to_apply(conn))

    # -- cases

    def _cases(self, new: bool = False) -> Response:
        """The list of cases, or the form that makes one: asked for (`new`), or there is no case
        yet."""
        page = self._page()
        page.notice = page.stand_in = ""  # its case's own row says what runs and what is scripted
        job = self.jobs.current if self.jobs.busy() else None
        not_opened, self._not_opened = self._not_opened, None
        not_made, self._not_made = self._not_made, None
        if self.home is None:
            case = self.single or self._open()
            row = self._row(case, job)
            return self._html(
                cases_page.single_page(
                    page, case.db, row, open_now=self.case is not None, not_opened=not_opened
                )
            )
        listed, unread = [], ""
        try:
            listed = cases.list_cases(self.home)
        except OSError as err:
            unread = _unread(err)
        waits = ""
        if job is not None:
            waits = cases_page.waits_for(job, next((c.name for c in listed if c.db == job.db), ""))
        if (new or not listed) and not unread:
            return self._html(
                cases_page.new_case_page(
                    page, self.home, first=not listed, waits=waits, refused=not_made
                )
            )
        return self._html(
            cases_page.cases_page(
                page,
                self.home,
                [self._row(c, job) for c in listed],
                open_now="" if self.case is None else self.case.folder.name,
                waits=waits,
                not_opened=not_opened,
                unread=unread,
            )
        )

    def _row(self, case: cases.Case, job: jobs.Job | None = None) -> cases_page.Row:
        """One case of the list. Reading a case goes through every claim it has, so one that is
        not open is read again only when a file of it has changed. The list decides nothing:
        opening a case checks its audit log again."""
        here = self.case is not None and self.case.db == case.db
        key_shown = self.recovery is not None and self.recovery[0] == case.db
        job = job if job is not None and job.db == case.db else None
        stamp = None if here or key_shown or job is not None else self._stamp(case)
        seen = self._listed.get(case.db)
        if stamp is not None and seen is not None and seen[0] == stamp:
            return seen[1]
        row = cases_page.read(
            case,
            lambda: cloud_llm.load_config(self.cloud_config, case_db=case.db),
            here=here,
            job=job,
            key_shown=key_shown,
            busy=here and self._busy,
        )
        if row.opens or row.blocked:  # why another did not open can end with no file changed
            self._listed[case.db] = (stamp, row)
        return row

    def _stamp(self, case: cases.Case) -> tuple[object, ...] | None:
        """What a case's row rests on: each file of its folder and the cloud settings, by date
        and size, and whether its key is in memory. None when they cannot be read."""
        settings = self.cloud_config or cloud_llm.config_path()
        try:
            seen = {f.name: f.stat() for f in case.folder.iterdir()}
            if settings.is_file():
                seen["settings"] = settings.stat()
            unlocked = encryption.is_unlocked(case.db)
        except OSError:
            return None
        files = sorted((name, st.st_mtime_ns, st.st_size) for name, st in seen.items())
        return (*files, unlocked)

    def _new_case(self, f: dict[str, str]) -> str:
        if self.home is None:
            raise ReviewError("this screen was started on one case database")
        before = self.expert
        try:
            if "expert" in f:  # the form asks for the examiner's name while none is given
                try:
                    self.set_expert(f["expert"])
                except ReviewError as err:
                    said = "Enter your name, in up to 60 characters."
                    raise cases_page.FormRefused(str(err), "expert", said) from err
            case = self._make_case(self.home, f)
        except BaseException:
            self.expert = before  # nothing was made, so the form asks for the name again
            raise
        if "expert" in f:
            self._set_expert(None, {"name": f["expert"]})  # remembered on this computer
        key = cases.recovery_key_for(case)
        if key is not None:
            self.recovery = (case.db, key)
            return f"Made the encrypted case {case.name}."
        return f"Made the case {case.name}. Import its files below."

    def _make_case(self, home: Path, f: dict[str, str]) -> cases.Case:
        """The new case, open, or nothing: a case that cannot be opened is not kept."""
        passphrase = cases_page.check_new_case(f)
        try:
            case = cases.create_case(home, f.get("name", ""), self.actor, passphrase=passphrase)
        except (OSError, *db.OperationalError) as err:  # no right to write there, a full disk
            why = getattr(err, "strerror", None) or err
            raise ReviewError(f"Mabillon cannot make a case in {home} ({why})") from err
        try:
            self.open_case(case)
        except BaseException as err:
            cases.recovery_key_for(case)  # drop its keys from memory with the case
            self._forget(case)
            shutil.rmtree(case.folder, ignore_errors=True)  # made just now; nothing else in it
            if isinstance(err, audit_log.ChainBroken):  # e.g. its anchor file cannot be written
                raise ReviewError(err.problem) from err
            raise
        return case

    def _next_step(self, conn: sqlite3.Connection) -> str | None:
        """Before the first audit, the setup step that comes next, in its own words."""
        if self.case is None or pipeline.view_run(conn) is not None:
            return None
        todo = [r for r in cases.readiness(self.case, conn) if not r.ok]
        return todo[0].text if todo else "start the audit."

    def _landing(self) -> str:
        """Where opening a case lands: an audited case on its Case page, with what waits on the
        expert; a case still being set up on Set up and run."""
        if self.case is None:
            return "/setup"
        conn = connect_existing(self.case.db)
        try:
            return "/" if pipeline.view_run(conn) is not None else "/setup"
        finally:
            conn.close()

    def _open_case(self, f: dict[str, str]) -> str:
        if self.home is None:
            if self.single is None:
                raise ReviewError("this screen was started on one case database")
            target = self.single
        else:
            slug = f.get("case", "")
            try:
                match = [c for c in cases.list_cases(self.home) if c.folder.name == slug]
            except OSError as err:
                raise ReviewError("the cases folder cannot be read") from err
            if not match:
                raise ReviewError("no such case")
            target = match[0]
        unlocked = False
        folder = target.folder.name
        try:
            if protect.is_locked(target):
                secret = f.get("passphrase", "")
                try:
                    encryption.unlock(target.db, secret)
                except encryption.WrongSecret as err:
                    if not secret.strip():
                        said = "Type this case's passphrase or its recovery key."
                        self._not_opened = cases_page.NotOpened(folder, said)
                        raise ReviewError("enter the case's passphrase or recovery key") from err
                    self._not_opened = cases_page.NotOpened(folder, cases_page.WRONG_SECRET)
                    # no message holds a name with a word Mabillon never prints: the row shows it
                    name = "this case" if FORBIDDEN_WORDS.search(target.name) else target.name
                    raise ReviewError(
                        f"that passphrase or recovery key does not open {name}."
                    ) from err
                unlocked = True
            self.open_case(target)
        except BaseException as err:
            if unlocked:
                self._forget(target)  # not opened, so its key does not stay in memory
                if isinstance(err, audit_log.ChainBroken) and not isinstance(
                    err, audit_log.AnchorUnwritable
                ):
                    # a locked case is not read for its row, which says this until a file changes
                    row = cases_page.broken(self._row(target), err)
                    self._listed[target.db] = (self._stamp(target), row)
            if isinstance(err, OSError):
                why = err.strerror or err
                raise ReviewError(f"the case cannot be read ({why}). Is its drive there?") from err
            raise
        return f"Unlocked and opened {target.name}." if unlocked else f"Opened {target.name}."

    # -- encryption

    def _recovery_for_open(self) -> str | None:
        if self.recovery is None or self.case is None or self.recovery[0] != self.case.db:
            return None
        return self.recovery[1]

    def _encrypt(self, f: dict[str, str]) -> str:
        case = self._open()
        partial = protect.state(case) == "partial"
        done = protect.encrypt_case(
            case,
            f.get("passphrase", ""),
            self.actor,
            again=None if partial else f.get("passphrase2", ""),
        )
        self.recovery = (case.db, done.recovery_key)
        n = done.files
        what = f"the database and {n:,} copied file{'' if n == 1 else 's'}" if n else "the database"
        return (
            f"Encrypted {case.name}: {what}. Write down its recovery key, shown at the top of "
            "this page."
        )

    def _backup(self, f: dict[str, str]) -> str:
        case = self._open()
        to = f.get("to", "").strip()
        try:
            done = backup.back_up(case, self.actor, root=Path(to) if to else None)
        except (OSError, RuntimeError) as err:  # RuntimeError: "~name" of nobody here
            # a fault of that place, not of Mabillon; nothing of it is kept
            if os.path.isdir(os.path.expanduser(to) if to else backup.default_root(case)):
                why = "the backup did not finish, so nothing of it was kept. Check for free space"
            else:
                why = "Mabillon cannot make a folder there. Check that the drive is connected"
            raise ReviewError(f"{why}, or choose another place") from err
        self._keep_typed({"to": str(done.folder.parent)})  # the answer says where it went
        return (
            f"Backed up {case.name} to {done.folder} ({done.files} files, verified). Copy that "
            "folder to a drive kept off this computer."
        )

    def _lock(self) -> str:
        case = self._open()
        # its key file may be gone, or its database unreadable: a key in memory is enough to lock
        if (
            not encryption.holds_key(case.db)
            and protect.state(case) == "plain"
            and not encryption.database_needs_key(case.db)
        ):
            raise ReviewError("this case is not encrypted, so there is nothing to lock")
        if self._recovery_for_open() is not None:
            raise ReviewError(
                'write down the recovery key at the top of this page and press "I have written '
                'it down" first. Locking now would lose the only copy of it'
            )
        self._shut(case)
        self.recovery = None
        if not encryption.is_encrypted_case(case.db):  # no key file: no passphrase opens it
            missing = (
                f"Closed {case.name} and dropped its key, but its key file case.key is missing"
            )
            with contextlib.suppress(OSError):  # it is closed all the same
                if encryption.database_is_plain(case.db):
                    if protect.has_encrypted_files(case):
                        return f"{missing}. Put it back beside the database: some files need it."
                    return f"{missing} and its database is not encrypted: no passphrase needed."
            return f"{missing}. Put it back beside the database to open the case again."
        return f"Locked {case.name}. Its passphrase or recovery key opens it again."

    def _change_passphrase(self, f: dict[str, str]) -> str:
        protect.change_passphrase(
            self._open(), f.get("current", ""), f.get("new", ""), f.get("new2", ""), self.actor
        )
        return "Passphrase changed. The recovery key is the same as before."

    def _recovery_done(self) -> str:
        if self.case is not None and self.recovery is not None and self.recovery[0] == self.case.db:
            protect.recovery_pending(self.case, False)
        self.recovery = None
        return "Recovery key hidden. Mabillon keeps no copy of it."

    def _remove_file(self, conn: sqlite3.Connection, f: dict[str, str]) -> str:
        from core.casework.remove import remove_file

        name = remove_file(self._open(), conn, f.get("source", ""), self.actor, f.get("reason", ""))
        return f"Removed {name} from the case. Your original file is not touched."

    def _new_recovery(self, f: dict[str, str]) -> str:
        case = self._open()
        key = protect.new_recovery_key(case, f.get("passphrase", ""), self.actor)
        self.recovery = (case.db, key)
        return (
            "Made a new recovery key. Write it down now: it is shown at the top of this page, "
            "and the old one no longer opens the case."
        )

    # -- set up and run

    def _setup(self, conn: sqlite3.Connection, asked: dict[str, str]) -> str:
        """Set up and run (ui/setup_page.py). asked: the address's fields, which name a step
        (open), a paragraph of the document (para) or every claim in one list (claims)."""
        case, page, job = self._open(), self._page(), self._job()
        at_work = self._at_work
        if (
            job is not None
            and at_work is None
            and job.kind in ("propose", "model_check")
            and self._reported is not job
            and page.flash is None
        ):  # how it ended, said once, and never over the answer to a form
            page.flash = (job.message, job.state != "done")
            self._reported = job
        auditing = at_work is not None and at_work.kind == "audit"
        attempt = pipeline.latest_attempt(conn)
        if auditing or (attempt is not None and attempt["status"] == "running"):
            attempt = None
        check = self.last_check if job is None or job.check is None else job.check
        cloud = self._cloud_choice(conn)
        draft, refused = self._setup_draft, self._not_added
        self._not_added = None
        if self.expert:  # with no name yet a form is kept: the name is asked for first
            self._setup_draft = None
        audited = attempt is None and not auditing and _audited(conn)
        proposing = at_work is not None and at_work.kind == "propose"  # it is still reading
        bare, unread = ((), 0) if proposing else setup_claims.unread(conn)
        return setup_page.setup_page(
            conn,
            page,
            setup_case.Setup(
                ready=tuple(cases.readiness(case, conn, cloud)),
                order=tuple(cases.claim_order(case, conn)),
                records=cases.source_counts(conn),
                inputs=str(case.inputs),
                cloud=cloud,
                cloud_used=bool(page.cloud_used),
                choice=cloud_policy.case_cloud(conn),
                key_problem=self._cloud_key_state(),
                key_from=self._cloud_key_source(),
                model=setup_case.model(check, at_work, off=self.model_check is None),
                job=at_work,
                attempt=attempt,
                audited=audited,
                late=standing.came_after(conn, pipeline.last_run(conn) if audited else None),
                bare=bare,
                unread=unread,
                zones=zone_question.unanswered(conn),
                protection=protect.state(case),
                recovery_key=self._recovery_for_open(),
                recovery_unsure=protect.recovery_unconfirmed(case),
                backup_to=str(backup.default_root(case)) if case.db.name == cases.DB_NAME else None,
                open=asked.get("open", ""),
                para=asked.get("para", ""),
                listed=asked.get("claims") == "1",
                draft=draft if draft is not None and draft["case"] == str(case.db) else {},
                refused=refused[1] if refused is not None and refused[0] == case.db else None,
                named=bool(self.expert),
            ),
        )

    def _move_claim(self, conn: sqlite3.Connection, f: dict[str, str]) -> str:
        delta = -1 if f.get("delta") == "-1" else 1
        order = cases.move_claim(self._open(), conn, f.get("claim", ""), delta, self.actor)
        cid = f.get("claim", "")
        return f"{_named(conn, cid)} now runs at position {order.index(cid) + 1}."

    def _case_extractor(self, conn: sqlite3.Connection) -> object:
        return _real_extractor(conn, self._cloud_choice(conn))

    def _propose(self) -> str:
        _ = self.actor  # a named expert starts model work on the case
        case = self._open()
        job = jobs.Job("propose", case.db)
        try:
            conn = connect_existing(case.db)
        except (*db.Error, CaseLocked, EncryptionError):
            pass
        else:
            try:
                choice = self._cloud_choice(conn)
                where = cases.where_ai_runs(conn, choice)
                job.cloud = choice.use
            finally:
                conn.close()
            if not where.ok:  # claims are proposed on the case's model, so it is chosen first
                raise ReviewError(where.text[0].lower() + where.text[1:] + " See step 2.")
        self.jobs.start(job, jobs.propose_job(extractor_for=self.extractor_for))
        return ""  # step 3 says that it is at work, and how far it is

    def _check_model(self) -> str:
        if self.model_check is None:
            raise ReviewError("the model check is off for this screen")
        check = self.model_check

        def run(job: jobs.Job) -> None:
            jobs.model_check_job(check)(job)
            self.last_check = job.check

        self.jobs.start(jobs.Job("model_check", self._open().db), run)
        return ""  # step 2 says that it is at work, and how far it is

    # -- cloud

    def _cloud_load(self) -> cloud_llm.CloudConfig:
        case_db = self.case.db if self.case is not None else None
        return cloud_llm.load_config(self.cloud_config, case_db=case_db)

    def _cloud_choice(self, conn: sqlite3.Connection) -> cloud_policy.CloudChoice:
        return cloud_policy.choose(conn, self._cloud_load)

    def _where_the_ai_ran(self) -> tuple[bool, bool | None]:
        """For the bar on every page: whether the open case's next model step runs on the cloud,
        and whether a question of it was ever sent there. None: no case is open, or its log could
        not be read, and then the bar says nothing of it."""
        if self.case is None:
            return False, None
        if self._sent[0] != self.case.db:
            self._sent = (self.case.db, cloud_policy.Sent())
        job = self._job("audit")
        if job is not None and job.running and job.cloud:
            return True, True  # the running audit keeps the choice it started with
        if self._busy:
            return False, None
        try:
            conn = connect_existing(self.case.db)
        except (*db.Error, OSError, CaseLocked, EncryptionError):
            return False, None
        try:
            on_cloud = self._cloud_choice(conn).use
            try:
                return on_cloud, self._sent[1].any(conn)
            except db.Error:  # busy
                return on_cloud, None
        finally:
            conn.close()

    def _cloud_key_state(self) -> str | None:
        """None when a key is set up; otherwise why not, in a few words."""
        try:
            self._cloud_load()
        except cloud_llm.CloudConfigError as err:
            return str(err)
        return None

    def _cloud_key_ready(self) -> bool:
        """For the bug report: a broken or unreadable cloud setup reads as no key."""
        try:
            return self._cloud_key_state() is None
        except OSError:
            return False

    def _cloud_case(self, conn: sqlite3.Connection, f: dict[str, str]) -> str:
        """Where the case's AI runs, with the examiner's statement and, when the form has its
        field (ui/setup_ai.py), the AI key. Refused, nothing of it is saved. A choice that stands
        already is not recorded again, so a statement keeps the name and the day it was made; one
        sent with another key is made anew, because it speaks of the key."""
        _ = self._open()
        cloud = setup_forms.check_place(f)
        key, said = f.get("api_key", "").strip() if cloud else "", ""
        if key:
            key = setup_forms.check_key(key)
        elif cloud and "api_key" in f and self._cloud_key_source() is None:
            raise setup_forms.FieldError(
                "api_key",
                "the cloud needs an AI key: paste it, or choose on this computer. Nothing was "
                "saved.",
            )
        minor, had = f.get("csam") == "1", cloud_policy.case_cloud(conn)
        used = had.get("model") or self._cloud_choice(conn).record().get("model")
        model = (setup_forms.check_model(f) if cloud else None) or used or cloud_llm.DEFAULT_MODEL
        claude = f"{cloud_llm.model_name(model)}, in the cloud"
        same = (had.get("chosen"), had.get("allowed"), had.get("csam")) == (True, cloud, minor)
        same = same and (not cloud or (had.get("attested_by"), used) == (self.actor, model))
        if same and not key:
            place = claude if cloud else "the AI on this computer"
            return f"No change: this case uses {place}."
        with db.together(conn) as one:
            cloud_policy.set_cloud(one, self.actor, allowed=cloud, csam=minor, model=model)
            if key:  # last, so a case that cannot take the choice leaves no key behind
                scope = "case" if f.get("scope") == "case" else "computer"
                said = self._cloud_key({"api_key": key, "scope": scope})
        if same:
            return said
        if minor:
            return (
                f"Saved: this case concerns {cloud_policy.MINOR_CONTENT}, so from now on "
                "every model step runs on this computer."
            )
        if cloud:
            return f"Saved: this case uses {claude}. If it stops answering, the audit pauses."
        return "Saved: from now on this case uses the AI on this computer."

    def _cloud_key_remove(self) -> str:
        _ = self.actor
        case_db = self.case.db if self.case is not None else None
        where = cloud_llm.remove_key(self.cloud_config, case_db=case_db)
        if where == "case":
            return "Removed the Anthropic key saved in this case."
        if where == "file":
            return "Removed the Anthropic key saved on this computer."
        raise ReviewError("no saved Anthropic key to remove")

    def _cloud_key_source(self) -> str | None:
        case_db = self.case.db if self.case is not None else None
        try:
            return cloud_llm.key_source(self.cloud_config, case_db=case_db)
        except OSError:
            return None

    def _cloud_key(self, f: dict[str, str]) -> str:
        _ = self.actor  # a named expert sets the key
        key = f.get("api_key", "").strip()
        fault = _key_fault(key)
        if fault == "kind":
            raise ReviewError("that does not look like an Anthropic API key (it starts sk-ant-)")
        if fault:
            raise ReviewError("that key is too short or has a space in it: paste the whole key")
        case_db = self.case.db if self.case is not None else None
        # An encrypted case asks where the key goes; every case on this computer is the default,
        # so a pilot examiner pastes the key Mabillon gave them once, not once per case. A case
        # that already holds a sealed key keeps sealing unless "every case" is chosen, so a key
        # replaced without a choice never moves out of the case's encryption.
        sealed_now = self._cloud_key_source() == "case"
        every_case = f.get("scope", "case" if sealed_now else "computer") == "computer"
        try:
            where = cloud_llm.save_key(
                key, self.cloud_config, case_db=case_db, every_case=every_case
            )
        except cloud_llm.CloudConfigError as err:
            raise ReviewError(str(err)) from err
        if case_db is not None and where == encryption.secret_path(
            Path(case_db), cloud_llm.CASE_SECRET
        ):
            return (
                "Saved the key in this case only, encrypted with the case's key: it can be read"
                " only while the case is unlocked."
            )
        return (
            "Saved the key on this computer, readable by your user account only. Every case"
            " without a key of its own uses it."
        )

    # -- settings: the name and the key for every case on this computer

    def _settings(self, conn: sqlite3.Connection | None) -> Response:
        """Settings (ui/account_page.py), with or without a case open."""
        signin = None
        if self.signin is not None and self.signin.on:
            note = self.signin.renew_if_due()
            signin = account_page.SignIn(self.signin.status(), self.signin.waiting, note)
        key, case = self._computer_key(), None
        if conn is not None:
            choice, own_key = self._cloud_choice(conn), self._cloud_key_source() == "case"
            unread = bool(key.problem) and not key.source and not own_key  # saving one mends it
            case = account_page.open_case(
                conn,
                self.expert,
                choice,
                no_key=cloud_llm.NO_KEY in choice.why or unread,
                own_key=own_key,
            )
        refused, self._refused = self._refused, None
        place = self.home or (self.single.db if self.single is not None else "")
        return self._html(
            account_page.settings_page(self._page(), str(place), key, case, signin, refused)
        )

    def _computer_key(self) -> account_page.Key:
        """The key for every case on this computer: where it is and why it cannot be used, never
        the key. A key kept inside the open case is not this one."""
        job, source, problem = self.jobs.current, None, ""
        try:
            source = cloud_llm.key_source(self.cloud_config)
            cloud_llm.load_config(self.cloud_config)
        except (cloud_llm.CloudConfigError, OSError) as err:
            problem = "" if str(err).startswith(cloud_llm.NO_KEY) else str(err)
        held = job is not None and job.running and job.kind in NEEDS_NO_JOB["/cloud/key"]
        return account_page.Key(
            source,
            cloud_llm.key_env_in_use() if source == "environment" else "",
            problem,
            job.kind if job is not None and held else "",
        )

    def _refuse(self, field: str, why: str, mend: str, typed: str = "") -> ReviewError:
        """Settings' answer to a form it refuses: why, in the message; under the field, why and
        how to put it right. typed: the name as typed. A key is never handed over."""
        self._refused = account_page.Refused(field, f"{why[:1].upper()}{why[1:]} {mend}", typed)
        return ReviewError(why)

    def _save_name(self, conn: sqlite3.Connection | None, f: dict[str, str]) -> str:
        """The name decisions carry. A name refused is told apart by its fault and goes back in
        the field as typed."""
        typed = " ".join(f.get("name", "").split())
        seen = "".join(ch for ch in typed if ch.isprintable())
        if not typed:
            raise self._refuse("name", "the name is empty.", "Type it in full.")
        if seen != typed:  # copied along from another program; nobody can see it to remove it
            mend = "It is left out here: check the name, then save it again."
            raise self._refuse("name", "the name held a hidden character.", mend, seen)
        if len(typed) > 60:
            why = f"the name has {len(typed)} characters."
            raise self._refuse("name", why, "Use 60 or fewer.", typed)
        try:
            kept = self._take_name(conn, typed)
        except db.Error:  # an audit held the log too long, or the disk is full
            why = "the case's audit log could not take the change."
            self._refuse("name", why, "Press Save name again.", typed)
            raise
        said = f"Decisions from now on are recorded as {self.expert}."
        if kept:
            return f"Name saved. {said}"
        return (
            "Name saved until you close Mabillon: this computer did not let it write its settings "
            f"file. {said}"
        )

    def _save_key(self, f: dict[str, str]) -> str:
        """It needs no open case and no name: it is kept on this computer, not in a case, and no
        audit log records a key. One kept inside the open case stays there."""
        key = f.get("api_key", "").strip()
        fault = _key_fault(key)
        if fault:
            why = (
                "that is not an Anthropic key: one starts with sk-ant-."
                if fault == "kind"
                else "that key is too short, or has a space in it."
            )
            raise self._refuse("key", why, "Copy the whole key and paste it again.")
        try:
            cloud_llm.save_key(key, self.cloud_config)
        except cloud_llm.CloudConfigError as err:
            raise ReviewError(str(err)) from err
        except OSError as err:
            raise self._refuse("key", _not_written(err), "Then save the key again.") from err
        return (
            "AI key saved on this computer. Cases whose AI runs in the cloud use it from now on, "
            "except a case with a key of its own."
        )

    def _remove_key(self) -> str:
        """Remove the key saved on this computer. One kept inside the open case stays there."""
        if cloud_llm.key_from_environment():
            raise ReviewError(
                f"the key in use comes from {cloud_llm.key_env_in_use()}. Unset it there."
            )
        try:
            gone = cloud_llm.remove_key(self.cloud_config)
        except OSError as err:
            raise ReviewError(_not_written(err)) from err
        if gone is None:
            raise ReviewError("no AI key is saved on this computer.")
        return (
            "AI key removed from this computer. Cases that used it wait until you save a key again."
        )

    # -- the audit

    def _start_audit(self, conn: sqlite3.Connection, f: dict[str, str]) -> str:
        case = self._open()
        actor = self.actor
        if self.signin is not None:  # sign-in off: always allowed (account/session.py)
            allowed, why = self.signin.may_start_audit()
            if not allowed:
                raise ReviewError(why)
        ready = cases.readiness(case, conn, self._cloud_choice(conn))
        todo = [
            r for r in ready if not r.ok and not (r.acknowledge and f.get(r.acknowledge) == "1")
        ]
        if todo:
            raise ReviewError("not ready: " + " ".join(r.text for r in todo))
        order = cases.claim_order(case, conn)
        job = jobs.Job("audit", case.db, total=len(order))
        choice = self._cloud_choice(conn)
        job.cloud = choice.use
        check = self.model_check
        components_for = self.components_for
        if components_for is _real_components:
            components_for = functools.partial(_real_components, cloud=choice)

        def model_check_once(progress: object = None) -> ModelCheck:
            result = check(progress=progress)  # type: ignore[misc]
            self.last_check = result
            return result

        self.jobs.start(
            job,
            jobs.audit_job(
                actor=actor,
                order=order,
                components_for=components_for,
                # A case on the cloud model loads no local model, so it needs no local check.
                model_check=model_check_once if check is not None and not choice.use else None,
                cloud_opt_in=choice.use,
                ai_review=f.get("ai_review") == "1",
                label_all=f.get("label_all") == "1",
                challenge=f.get("no_challenge") != "1",
            ),
        )
        return AUDIT_STARTED

    def _stop_audit(self) -> str:
        job = self._job("audit")
        if job is None or not job.running:
            raise ReviewError("no audit is running")
        job.stop.set()
        if job.searched is not None:
            return SEARCH_STOPPING
        return AUDIT_STOPPING

    def _run(self, conn: sqlite3.Connection, opened: str) -> str:
        page, case, cloud = self._page(), self._open(), self._cloud_choice(conn)
        if page.flash is not None and page.flash[0] in (
            AUDIT_STARTED,
            AUDIT_STOPPING,
            SEARCH_STOPPING,
        ):
            page.flash = None  # the page says it, and how far that has come by now
        return run_page.run_page(
            conn,
            page,
            job=self._job("audit"),
            order=cases.claim_order(case, conn),
            cloud=cloud,
            ready=cases.readiness(case, conn, cloud),
            opened=opened,
            now=self.clock(),
        )

    # -- upload

    def handle_upload(self, req: Request, stream: BinaryIO, length: int | None) -> Response:
        """POST /case/import as multipart/form-data, streamed into the case's inputs folder."""
        if req.headers.get("host") not in self.allowed_hosts():
            return self._plain(400, "This screen only answers requests from this computer.")
        if req.path != "/case/import":
            return self._plain(404, "no such upload")
        if not self._origin_ok(req):
            return self._plain(403, "This form did not come from this review screen.")
        if length is None:
            return self._plain(411, "the upload has no length")
        if length > MAX_UPLOAD:
            return self.too_large(req, stream, length)
        self._close_missing()
        if self._gone is not None:
            _drain(stream, length)
            self.flash = ("Not imported: the case was closed.", True)
            return self._redirect(self._setup_files())  # which says where Mabillon looked
        if self.case is None:
            self.flash = ("Open or make a case first.", True)
            return self._redirect("/cases")
        self._keep_typed({})
        case = self.case
        try:  # uploads skip handle(), so they check the log here, before a byte is written
            conn = connect_existing(case.db)
            try:
                audit_log.require_intact(conn, audit_log.anchors_path(case.db))
            finally:
                conn.close()
        except (audit_log.ChainBroken, CaseLocked, EncryptionError, OSError) as err:
            if isinstance(err, audit_log.ChainBroken):  # stop a job first, then drain
                self._close_broken(case)
            else:
                self._shut(case)
            _drain(stream, length)
            self.flash = (f"Not added: {err}", True)
            return self._redirect("/cases")
        except db.Error as err:  # e.g. busy: an audit is saving a claim
            _drain(stream, length)
            self.flash = (f"Not added: {err}. Try again in a moment.", True)
            return self._redirect(self._setup_files())
        counted = _Counting(stream)
        written: list[Path] = []

        def open_file() -> Path:
            written.append(cases.upload_path(case))
            return written[-1]

        def before_file(fields: dict[str, str]) -> None:
            if not hmac.compare_digest(fields.get("token", ""), self.token):
                raise _Refused
            stale = self._stale_case(fields)
            if stale is not None:
                raise ReviewError(stale.removeprefix("Nothing was saved: "))
            self._last_view = None  # an accepted post: the page it returns to is a new view
            self._guard("/case/import")
            _ = self.actor

        try:
            wrap = cases.input_writer(case)
        except (CaseLocked, EncryptionError) as err:
            _drain(stream, length)
            self._shut(case)
            self.flash = (f"Not added: {err}", True)
            return self._redirect("/cases")
        try:
            up = upload.parse(
                counted,
                length,
                req.headers.get("content-type", ""),
                open_file,
                before_file,
                wrap=wrap,
            )
        except _Refused:
            for p in written:
                cases.discard(p)
            _drain(stream, length - counted.read_bytes)  # else the browser shows a reset
            return self._stale_page()
        except (upload.UploadError, ReviewError, OSError) as err:
            for p in written:
                cases.discard(p)
            _drain(stream, length - counted.read_bytes)
            self.flash = (f"Not added: {err}", True)
            return self._redirect(self._setup_files())
        _drain(stream, length - counted.read_bytes)
        self._keep_typed({"file": up.file_name or ""})
        kind = up.fields.get("kind", "")
        try:
            conn = connect_existing(case.db)
            conn.execute("PRAGMA busy_timeout = 10000")
        except (*db.Error, CaseLocked, EncryptionError, OSError) as err:  # the next page says more
            cases.discard(up.path)  # type: ignore[arg-type]
            self.flash = (f"Not added: {err}", True)
            return self._redirect(self._setup_files())
        try:
            got = cases.import_upload(
                case,
                conn,
                up.path,  # type: ignore[arg-type]
                up.sha256,  # type: ignore[arg-type]
                up.file_name or "",
                kind,
                self.actor,
                date_order=up.fields.get("date_order") or None,
            )
            self.flash = (setup_forms.imported(conn, got, kind), False)
        except cases.StillHeld as err:  # refused, and in the case: not "Not added"
            self.flash = (str(err), True)
        except Exception as err:  # noqa: BLE001 - any parser failure: nothing stored, say why
            bad, why = setup_forms.refused(kind, up.file_name or "", err)
            self._not_added = (case.db, bad)
            self.flash = (f"Not added: {why}", True)
            if bad.unread:
                self.flash_link = ("See why", f"/setup?open=files#{bad.id}")
        finally:
            conn.close()
        return self._redirect(self._setup_files())

    # -- Context Restore

    def _add_exhibit(self, conn: sqlite3.Connection, f: dict[str, str]) -> str:
        """Save an exhibit and search for its messages. The form comes back instead when something
        is missing in it, or when lines look like who sent a message and when: the examiner then
        leaves out the lines the form showed, or has them all searched as typed."""
        self._added = None
        d = self._exhibit_draft or exhibits_page.draft(f, "")
        text, split, go = d.text, ExcerptSplit(d.split), f.get("go", "")
        odd = [] if go == "typed" else exhibits_page.not_messages(conn, text, split)
        if go == "leave" and {o.key for o in odd} <= set(f.get("odd", "").split()):
            text, odd = exhibits_page.without(text, odd), []
        refused = exhibits_page.refusal(conn, self.expert, d.label, text, split)
        if refused is not None or odd:
            self._exhibit_draft = replace(d, refused=refused, check=bool(odd))
            raise ReviewError("the exhibit is not saved yet: see its form on the Exhibits page")
        ex = add_exhibit(conn, d.label, text, split, self.actor, d.paragraph or None)
        self._exhibit_draft = None
        if d.another:
            self.flash_link = ("Open it", pages.link("/exhibit", id=ex.id))
        else:
            self._added = ex.id
        return exhibits_page.added(conn, ex, d.text)

    def _remove_exhibit(self, conn: sqlite3.Connection, f: dict[str, str]) -> str:
        remove_exhibit(conn, f.get("id", ""), self.actor)
        return "Exhibit removed."

    def _correct_exhibit(self, conn: sqlite3.Connection, f: dict[str, str]) -> str:
        """Save an exhibit as corrected and take the old one out. A stored exhibit is never
        edited, so the audit log shows both."""
        self._added = None
        old = load_exhibit(conn, f.get("id", ""))
        if old is None:
            raise ExhibitError("no such exhibit")
        label = " ".join(f.get("label", "").split())
        text = f.get("text", "").replace("\r\n", "\n")
        if (label, text.strip()) == (old.label, old.text.strip()):
            raise ExhibitError("nothing was changed")
        with db.together(conn) as one:
            new = add_exhibit(one, label, text, old.split, self.actor, old.paragraph_id)
            remove_exhibit(one, old.id, self.actor)
        self._correction, self._added = None, new.id
        return "Corrected, and searched again."

    def _typed_for(self, ex_id: str) -> dict[str, str] | None:
        """A correction of this exhibit that was refused, shown once more as typed, as a refused
        claim is: in the case it was typed in and in no other, and kept while no name is given."""
        typed = self._correction
        if typed is not None and self.case is not None and typed["case"] != str(self.case.db):
            typed = self._correction = None
        if typed is None or typed["id"] != ex_id:
            return None
        if self.expert:
            self._correction = None
        return typed

    def _rematch(self, conn: sqlite3.Connection, f: dict[str, str]) -> str:
        n = match_exhibits(conn, [f["id"]] if f.get("id") else None)
        return exhibits_page.searched_again(conn, n, f.get("id", ""))

    def _letter_file(self, conn: sqlite3.Connection, page: pages.Page, path: str) -> Response:
        """The request letter as a file, text or Word, from the one text the page draws."""
        letter = letter_file.drafted(conn)
        if letter is None:
            return self._not_found(page, "no request is drafted for this case")
        text, names = letter
        try:
            check_report_text(html.escape(text))
        except InvariantViolation as err:
            back = "/request-letter", "Go back to Request letter"
            return self._withheld("the letter", err, back)
        kind, write = letter_file.FILES[path]
        name = letter_file.NAME + path[path.rindex(".") :]
        return Response(
            200,
            write(text, names),
            [
                ("Content-Type", kind),
                ("Content-Disposition", f'attachment; filename="{name}"'),
                *self._security_headers(),
            ],
        )

    def _redecide(self, conn: sqlite3.Connection) -> str:
        before = _shown_verdicts(conn)
        result = redecide(conn, self.actor)
        msg = f"Verdicts re-run with the rules ({len(result.decisions)} claims)."
        after = _shown_verdicts(conn)
        # a claim the re-run left out (edited or added since the audit) was not decided again:
        # its status moves to not audited, which is no verdict change
        changed = (
            frozenset(cid for cid, label in after.items() if before.get(cid) != label)
            - set(result.skipped)
            if before is not None and after is not None
            else frozenset()
        )
        if result.carried:
            n = len(result.carried)
            msg += f" Your verdict decision{'s' if n > 1 else ''} on {n} unchanged claim" + (
                "s carry over." if n > 1 else " carries over."
            )
        ends = "your earlier confirmation or override no longer applies: confirm again."
        same = [cid for cid in result.lapsed if before is not None and cid not in changed]
        moved = [cid for cid in result.lapsed if cid not in same]
        if moved:
            msg += f" The verdict changed on {', '.join(claim_names(conn, moved))}, so {ends}"
        if same:
            msg += (
                f" The verdict on {', '.join(claim_names(conn, same))} is the same but rests on "
                f"something else, so {ends}"
            )
        if result.skipped:
            msg += " Needs a full audit: " + ", ".join(claim_names(conn, result.skipped)) + "."
        if result.older_checks:
            msg += " " + result.older_checks
        if changed - set(result.lapsed):  # in words too: the row's mark fades
            msg += (
                " Verdict changed on "
                + ", ".join(claim_names(conn, sorted(changed - set(result.lapsed))))
                + "."
            )
        if changed and self.case is not None:
            self._changed = (str(self.case.db), changed)
        return msg

    # -- help and the bug report

    def _bug_report(self) -> str:
        """The bug report text for this screen, checked clean (raises NotClean)."""
        case = self.case if self.case is not None and not protect.is_locked(self.case) else None
        conn = None
        if case is not None and case.db.exists():  # never create an empty database here
            try:
                conn = connect_existing(case.db)
                conn.execute("PRAGMA busy_timeout = 10000")
            except (*db.Error, CaseLocked, EncryptionError):
                conn = None
        try:
            job = self._job() if case is not None else None  # only the open case's job
            count = None
            if self.home is not None:
                try:
                    count = len(cases.list_cases(self.home))
                except OSError:
                    count = None
            report = bug_report.build(
                case=case,
                conn=conn,
                job=job,
                last_check=self.last_check,
                cloud_key_ready=self._cloud_key_ready(),
                many_cases=self.home is not None,
                case_count=count,
            )
            return bug_report.render(report, bug_report.sensitive_values(case, conn))
        finally:
            if conn is not None:
                conn.close()

    def _signin_on(self) -> bool:
        return self.signin is not None and self.signin.on

    def _account(self, req: Request) -> Response:
        """Settings' two buttons while sign-in is on. Nothing here touches a case, so they work
        with or without one open."""
        signin = self.signin
        if signin is None or not signin.on:
            return self._not_found(self._page(), "no such page")
        if req.path == "/signin/start":
            said = signin.start()
            self.flash = (said, not signin.waiting)  # nothing waits when no browser opened
        else:
            self.flash = (signin.sign_out(), False)
        return self._redirect(account_page.HERE)

    def _help(self, req: Request) -> Response:
        """Help, the words on one page, what Find found, and the bug report's file. Help opens
        with or without a case, so what it says about one is left out when none can be read."""
        if req.path == "/help/bug-report.json":
            return self._bug_report_file()
        conn = self._help_conn()
        self._open_conn = conn  # whose names a page may hold (`_html`)
        try:
            if conn is not None:
                try:
                    self._stand_in = pages.stand_in_note(conn)
                except (*db.Error, InvariantViolation):
                    self._stand_in = ""  # as on every page (`handle`)
            page = self._page()
            if req.query.get("words") == "1":
                return self._html(help_pages.words_page(page))
            here = self._help_case(conn, page.busy) if conn is not None else None
            typed = " ".join(req.query.get("q", "").split())[: help_pages.FIND_MAX]
            if typed:
                return self._html(help_pages.found_page(page, typed, here))
            try:
                text, withheld = self._bug_report(), None
            except bug_report.NotClean as err:
                text, withheld = None, str(err)
            self._previewed_report = (self.case, text) if text is not None else None
            back = help_pages.way_back(req.headers.get("referer"), self.allowed_hosts(), here)
            return self._html(
                help_pages.help_page(page, text, withheld, self.case is not None, here, back)
            )
        finally:
            self._open_conn = None
            if conn is not None:
                conn.close()

    def _help_conn(self) -> sqlite3.Connection | None:
        """The open case for Help to read. None when no case is open, or when the one that is
        cannot be read: its database is locked or gone, or its audit log does not check out. Every
        other page says so; Help says nothing about such a case."""
        if self.case is None or protect.is_locked(self.case):
            return None
        conn = None
        try:
            conn = connect_existing(self.case.db)
            conn.execute("PRAGMA busy_timeout = 10000")  # an audit may be saving a claim
            audit_log.require_intact(conn, audit_log.anchors_path(self.case.db))
            return conn
        except (*db.Error, CaseLocked, EncryptionError, audit_log.ChainBroken):
            if conn is not None:
                conn.close()
            return None

    def _help_case(self, conn: sqlite3.Connection, busy: bool) -> help_pages.Here | None:
        """Where the open case stands, for Help; None when what it stores cannot be read."""
        try:
            ready = cases.readiness(self._open(), conn, self._cloud_choice(conn))
            return help_pages.here(conn, ready, busy=busy)
        except (*db.Error, InvariantViolation):
            return None

    def _bug_report_file(self) -> Response:
        """The bug report to save: exactly the text Help showed last for this case, not a newer
        build of it."""
        previewed = getattr(self, "_previewed_report", None)
        if previewed and previewed[0] is self.case:
            text = previewed[1]
        else:
            try:
                text = self._bug_report()
            except bug_report.NotClean as err:
                return self._plain(500, f"Bug report withheld: {err}. Nothing was saved.")
        stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
        return Response(
            200,
            text.encode("utf-8"),
            [
                ("Content-Type", "application/json; charset=utf-8"),
                (
                    "Content-Disposition",
                    f'attachment; filename="mabillon-bug-report-{stamp}.json"',
                ),
                *self._security_headers(),
            ],
        )

    # -- responses

    @staticmethod
    def _security_headers() -> list[tuple[str, str]]:
        return [
            ("Content-Security-Policy", CSP),
            ("X-Content-Type-Options", "nosniff"),
            ("X-Frame-Options", "DENY"),
            # same-origin, not no-referrer: under no-referrer a browser sends "Origin: null"
            # with this screen's own forms, and the Origin check refuses every one of them.
            ("Referrer-Policy", "same-origin"),
            ("Cache-Control", "no-store"),
        ]

    def _keep_typed(self, form: dict[str, str]) -> None:
        """What this form typed that holds one of the four words, until the next form: whole, and
        each name of a list. A field of several phones says which after a dot ("names.dev:1"). A
        backup's folder also as the answer prints it, with its full path."""
        held = [
            said
            for field in TYPED
            for k, said in form.items()
            if k.partition(".")[0] == field and FORBIDDEN_WORDS.search(said)
        ]
        if FORBIDDEN_WORDS.search(to := form.get("to", "").strip()):
            held.append(os.path.realpath(os.path.expanduser(to.replace("\0", ""))))
        self._typed = [n for text in held for n in dict.fromkeys((text, *text.split(",")))]

    def _named(self) -> list[tuple[str, str]]:
        """The names a person chose that a page may print and the case may not hold, each with what
        it is: the examiner's, and each case's with its place on this computer."""
        names = [(self.expert or "", "examiner"), (str(self.home or ""), "folder")]
        listed: list[cases.Case] = []
        with contextlib.suppress(OSError):  # a folder that cannot be read names no case
            listed = cases.list_cases(self.home) if self.home is not None else []
        held = [self.case, self.single]
        if self._gone is not None:  # no list holds it, and its own name can no longer be read
            names.append((self._gone.name, "case name"))
            held.append(self._gone.case)
        for c in (*listed, *(x for x in held if x is not None)):
            names += [(c.name, "case name"), (c.folder.name, "folder")]
            names += [(str(c.folder), "folder"), (str(c.db), "file name")]
        return names

    def _html(self, body: str, status: int = 200) -> Response:
        try:
            return self._checked(body, status)
        except InvariantViolation as err:
            return self._withheld("this page", err)

    def _withheld(
        self, what: str, err: InvariantViolation, back: error_pages.Way | None = None
    ) -> Response:
        """A check stopped this page or the letter before it was shown: the page that says so, with
        what the check found."""
        support_errors.note("screen", err)
        page = self._page_again()
        body = error_pages.held_back(page, self.path, what, str(err), back)
        try:
            return self._checked(body, 500)
        except InvariantViolation:
            return self._plain(500, f"page withheld: {err}")

    def _checked(self, body: str, status: int) -> Response:
        """A page, once a check has read it for the four words (raises InvariantViolation)."""
        if FORBIDDEN_WORDS.search(body):  # a page with none of the four words is as it was
            names, answer = self._named(), None
            if self._typed and ANSWER.search(body):
                answer = (ANSWER, RecordNames(self._open_conn, names, self._typed))
            body = Labels(RecordNames(self._open_conn, names), answer).page(body)
        # A textarea holds cited claim text for the expert to edit; it cannot carry the
        # cited-text span, so its contents are left out of the check like any cited span.
        check_report_text(TEXTAREA.sub("<textarea></textarea>", body))
        return Response(
            status,
            body.encode("utf-8"),
            [("Content-Type", "text/html; charset=utf-8"), *self._security_headers()],
        )

    def _font(self, name: str) -> Response:
        """One of the vendored fonts, by exact file name; nothing else is served from disk."""
        if name not in theme.FONT_FILES:
            return self._plain(404, "no such file")
        headers = [h for h in self._security_headers() if h[0] != "Cache-Control"]
        return Response(
            200,
            (theme.FONT_DIR / name).read_bytes(),
            [("Content-Type", "font/woff2"), ("Cache-Control", "max-age=86400"), *headers],
        )

    def _redirect(self, location: str) -> Response:
        return Response(303, b"", [("Location", location), *self._security_headers()])

    def _not_found(self, page: pages.Page, message: str) -> Response:
        return self._html(error_pages.not_found(page, self.path, message), 404)

    def _plain(self, status: int, message: str) -> Response:
        return Response(
            status,
            message.encode("utf-8"),
            [("Content-Type", "text/plain; charset=utf-8"), *self._security_headers()],
        )


def _from_settings(form: dict[str, str]) -> bool:
    """A name or a key sent from Settings. Other pages have the same two forms: there the name
    is asked for before something else, and the key is for the open case."""
    return form.get("next", "").partition("#")[0] == account_page.HERE


def _unread(err: OSError) -> str:
    """Why the cases folder cannot be read, and what to do."""
    return (
        f"The cases folder cannot be read ({err.strerror or err}). Check that its drive is "
        "connected, then open this page again."
    )


def _not_written(err: OSError) -> str:
    """Why the file that holds the key could not be written. It leaves out the file's path."""
    return (
        f"this computer did not let Mabillon write the file that holds the key ({err.strerror}). "
        "Check the free disk space and who may write in your user folder."
    )


def _person_name(typed: str) -> str:
    """An examiner's name as every decision carries it, or ReviewError."""
    name = " ".join(typed.split())
    if not name or len(name) > 60 or any(not ch.isprintable() for ch in name):
        raise ReviewError("enter your name (up to 60 characters)")
    return name


def _key_fault(key: str) -> str:
    """Why this is no Anthropic key: "kind" (another key or another text), "whole" (cut short, or
    with a space in it), or "" when it can be one."""
    if not key.startswith("sk-ant-"):
        return "kind"
    return "whole" if len(key) < 20 or any(c.isspace() for c in key) else ""


def _shown_verdicts(conn: sqlite3.Connection) -> dict[str, str] | None:
    """Each claim's status as the screen shows it, to tell which ones a verdict re-run changed.
    None when the statuses cannot be read (the stored verdicts the re-run repairs, or any other
    error): nothing is marked then. The mark is best effort, so a failure here never blocks a
    re-run or makes one that committed read as not run."""
    try:
        return {st.claim.id: st.label for st in claim_states_now(conn)}
    except Exception:  # noqa: BLE001 - only the mark is lost
        return None


def _claim_of(conn: sqlite3.Connection, evidence_id: str) -> ClaimState | None:
    """The claim an evidence item stands on, as the audit on screen has it."""
    row = conn.execute(
        "SELECT a.claim_id FROM evidence_items e JOIN assumptions a ON a.id = e.assumption_id"
        " WHERE e.id = ?",
        (evidence_id,),
    ).fetchone()
    return claim_state(conn, row[0]) if row else None


def _named(conn: sqlite3.Connection, claim_id: str) -> str:
    """A claim as messages name it ("¶6.2", as on screen), not by its internal id."""
    return (claim_names(conn, [claim_id]) or [claim_id])[0]


def _name_of(conn: sqlite3.Connection, claim_id: str) -> str:
    """The same for a claim that may not be in the case: "" then."""
    known = conn.execute("SELECT 1 FROM claims WHERE id = ?", (claim_id,)).fetchone()
    return _named(conn, claim_id) if known else ""


def _audited(conn: sqlite3.Connection) -> bool:
    """Whether the case's last full audit finished."""
    run = pipeline.last_run(conn)
    return run is not None and not run.get("partial") and run.get("status") in (None, "completed")


def _applies(conn: sqlite3.Connection, after_a_run: str) -> str:
    """The second half of a setup change's message: before any audit it simply applies when
    the audit runs; after one, what to run again."""
    if conn.execute("SELECT 1 FROM pipeline_runs LIMIT 1").fetchone() is None:
        return " It applies when you run the audit."
    return after_a_run


def _report_file_name(case_name: str, made: datetime) -> str:
    """A saved report's file name, so two cases' reports never share one:
    mabillon-report-us-v-alvarez-2026-11-05.html (letters, digits and dashes only)."""
    slug = re.sub(r"[^a-z0-9]+", "-", case_name.lower()).strip("-")[:60].strip("-") or "case"
    return f"mabillon-report-{slug}-{made.strftime('%Y-%m-%d')}.html"


def _case_key(case: cases.Case) -> str:
    """Names a case in its forms: its folder in a cases folder, else its database file."""
    return case.folder.name if case.db.name == cases.DB_NAME else case.db.name


def _drain(stream: BinaryIO, n: int) -> None:
    """Read and drop the rest of a refused upload so the browser sees the answer, not a reset."""
    try:
        while n > 0:
            chunk = stream.read(min(n, 1 << 20))
            if not chunk:
                return
            n -= len(chunk)
    except OSError:
        return  # the browser stopped sending (TimeoutError included): the answer still goes


def _lost(database: Path) -> str:
    """What is not where a case was: "" when its database is there, "file" when only that is
    gone, "folder", or "shut" when the folder is there and does not let Mabillon look in it."""
    try:
        if database.is_file():
            return ""
        return "file" if database.parent.is_dir() else "folder"
    except OSError:  # a drive that does not answer, or a folder that may not be read
        try:
            return "shut" if database.parent.is_dir() else "folder"
        except OSError:
            return "folder"
