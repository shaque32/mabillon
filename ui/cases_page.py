"""Cases (/cases): the cases on this computer and what each one needs first, the form that makes a
case, and the first page after installing, where that form stands alone.

A row is read from its case (`read`), with the next step ui/standing.py names on every other page.
A locked case is not opened, so its row says nothing of what it holds. A case that cannot be opened
says why and what to do about it, and has no button: it could only refuse.
"""

from __future__ import annotations

import re
import sqlite3
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import Path

from core import db, encryption
from core.audit.invariants import InvariantViolation
from core.casework import cases, jobs, protect
from core.casework import cloud as cloud_policy
from core.db import CaseLocked, connect_existing
from core.encryption import EncryptionError
from core.llm.cloud import CloudConfig
from core.pipeline import StoredVerdictInvalid
from core.report.fmt import e, q, value
from core.report.html import stand_in_banner
from core.review import audit_log
from core.review.actions import ReviewError
from core.support import errors as support_errors
from ui import parts as k
from ui import standing as S
from ui.icons import icon
from ui.pages import Page

NO_RECOVERY = "Mabillon cannot recover a lost passphrase."
PASSPHRASE_HINT = f"At least {encryption.MIN_PASSPHRASE} characters. {NO_RECOVERY}"
NAME_HELP = "In full, as it should read on the report. It goes on every decision you make."

# How a case is kept: the drawing beside it (an open padlock while any of the case is readable on
# disk) and the words.
LOCK = {
    "plain": ("unlock", "Not encrypted"),
    "locked": ("lock", "Encrypted, locked"),
    "open": ("lock", "Encrypted"),
    "partial": ("unlock", "Partly encrypted"),
    "partial-locked": ("unlock", "Partly encrypted, locked"),
    "unknown": ("info", "Encrypted or damaged"),
}
LOCKED = ("locked", "partial-locked")
UNFINISHED = "Encryption not finished: part of this case is still readable on disk."
UNLOCK = "Unlock it to see what needs you."
LOCKED_CASE = f"Locked. {UNLOCK}"
WAY_OUT = "Restore it from a backup, or make a new case from the original files."
WRONG_SECRET = (
    "That does not open this case. In a passphrase, capital letters and spaces count: check caps "
    "lock, then type it again."
)


class FormRefused(ReviewError):
    """A refused form of this page. `field`: where the page says it again, in `words` (plain
    text)."""

    def __init__(self, why: str, field: str, words: str) -> None:
        super().__init__(why)
        self.field = field
        self.words = words


@dataclass(frozen=True)
class NotOpened:
    """The passphrase the last form had was refused: what the next list says at its field."""

    folder: str
    words: str


@dataclass(frozen=True)
class NotMade:
    """A refused form for a new case, to draw once more: what is wrong and the names it had. Never
    a passphrase."""

    field: str
    words: str
    expert: str
    name: str
    encrypt: bool


@dataclass(frozen=True)
class Row:
    """One case in the list, as it was read."""

    folder: str  # its folder's name, which its form sends
    name: str
    titled: bool = True  # the name is the examiner's own, not the database file's
    lock: str = "plain"  # a key of LOCK, or "" when nothing of the case could be read
    says: tuple[str, ...] = ()  # HTML: what the case needs first, one line each
    opens: bool = True
    blocked: str = ""  # all that is wrong with its audit log, when that is why it stays shut
    lands: str = "/"  # the page that opens it: one still being set up opens on Set up and run
    used: float = 0.0  # when its database file last changed, in seconds
    audited: str = ""  # when the audit on screen started, UTC
    partial: bool = False  # that audit has not finished every claim
    notice: str = ""  # HTML: a demo's or a test run's notice


# ---------------------------------------------------------------- reading a case


def _lock_state(case: cases.Case) -> str:
    """plain, locked, open, or for an encryption that did not finish (part of the case still
    readable on disk) partial-locked or partial."""
    state = protect.state(case)
    if state == "plain":
        return "plain"
    locked = protect.is_locked(case)
    if state == "partial":
        return "partial-locked" if locked else "partial"
    return "locked" if locked else "open"


def _start(case: cases.Case) -> Row:
    """What a case's row says before the case is opened."""
    return Row(
        case.folder.name,
        case.name,
        titled=bool(case.settings.get("name")),
        lock=_lock_state(case),
        used=case.db.stat().st_mtime,
    )


def broken(row: Row, err: audit_log.ChainBroken) -> Row:
    """The row of a case nothing opens for review: its audit log no longer verifies."""
    return replace(row, says=(blocked(err.problem),), opens=False, blocked=str(err))


def read(
    case: cases.Case,
    load_cloud: Callable[[], CloudConfig],
    *,
    here: bool = False,
    job: jobs.Job | None = None,
    key_shown: bool = False,
    busy: bool = False,
) -> Row:
    """One case as the list shows it. `here`: it is the open one. `job`: what runs on it now.
    `key_shown`: its new recovery key waits to be written down, on Set up and run. `busy`: this
    request has already waited for its database in vain, so it does not wait again."""
    row = Row(case.folder.name, case.name, titled=bool(case.settings.get("name")), lock="")
    try:
        row = _start(case)
        if row.lock == "plain" and encryption.database_needs_key(case.db):
            return _without_key(case, row)
        if row.lock != "plain" and not _reads_encrypted():
            return _shut(
                row,
                "This copy of Mabillon cannot open encrypted cases.",
                "Run Mabillon's installer again.",
            )
        if row.lock in LOCKED:
            return _read_locked(case, row)
        if busy:
            return _busy(row)
        conn = connect_existing(case.db)
        try:
            audit_log.require_intact(conn, audit_log.anchors_path(case.db))
            row = replace(row, says=_alert(case, row.lock, key_shown))
            row = _read_open(case, conn, row, load_cloud, job, here)
            return replace(row, lands="/setup#recovery") if key_shown else row
        finally:
            conn.close()
    except audit_log.ChainBroken as err:
        return broken(row, err)
    except StoredVerdictInvalid:  # the case opens, on the page that puts it right
        said = _you(
            "A stored verdict cannot be shown.",
            "Next: open the case and re-run the verdicts. No AI runs.",
        )
        return replace(row, says=(*row.says, said))
    except OSError as err:
        return _shut(
            row,
            "This case cannot be read.",
            "Check that its folder is still there, and that your account on this computer may "
            "open it.",
            err.strerror or str(err),
        )
    except (*db.Error, InvariantViolation, CaseLocked, EncryptionError) as err:
        if isinstance(err, db.OperationalError) and "locked" in str(err):
            return _busy(row)
        return _shut(row, "This case cannot be read.", WAY_OUT, str(err))
    except Exception as err:  # noqa: BLE001 - one case never keeps the others off the list
        support_errors.note("screen", err)  # for the bug report, as ui/server.py keeps the rest
        said = _stop("Where this case stands cannot be read.", "Open it to go on.")
        return replace(row, says=(*row.says, f"{said} <a href='/help'>Save a bug report</a>"))


def _busy(row: Row) -> Row:
    return _shut(
        row,
        "This case is busy: something is writing to it.",
        "Wait a moment, then open this page again.",
    )


def _reads_encrypted() -> bool:
    try:
        encryption.require()
    except EncryptionError:
        return False
    return True


def _read_locked(case: cases.Case, row: Row) -> Row:
    """What can be said without its key: how it is kept, and whether its key file is whole."""
    try:
        encryption.read_key_file(encryption.key_path(case.db))
    except EncryptionError as err:
        if isinstance(err.__cause__, OSError):  # not damaged: it cannot be read now
            raise err.__cause__ from None
        return _shut(
            row,
            "Its key file is damaged, so neither the passphrase nor the recovery key opens this "
            "case.",
            "Put back case.key from a backup of the case.",
        )
    return replace(row, says=_alert(case, row.lock) or (LOCKED_CASE,))


def _without_key(case: cases.Case, row: Row) -> Row:
    """A database only a key opens, with no key file beside it. It was encrypted if Mabillon ever
    made it a recovery key or a copied file is encrypted. If not, it may as well be damaged."""
    encrypted = cases.RECOVERY_UNCONFIRMED in case.settings or (
        case.inputs.is_dir()
        and any(f.is_file() and encryption.is_encrypted_file(f) for f in case.inputs.iterdir())
    )
    return _shut(
        replace(row, lock="open" if encrypted else "unknown"),
        "Its key file is missing, so nothing opens this case."
        if encrypted
        else "This case cannot be read: it is damaged, or its key file is missing.",
        "Put case.key back in the case's folder, or restore the case from a backup.",
    )


def _read_open(
    case: cases.Case,
    conn: sqlite3.Connection,
    row: Row,
    load_cloud: Callable[[], CloudConfig],
    job: jobs.Job | None,
    here: bool,
) -> Row:
    auditing = job is not None and job.kind == "audit"
    ready = cases.readiness(case, conn, cloud_policy.choose(conn, load_cloud))
    st = S.standing(conn, ready, busy=auditing)
    says = [*row.says]
    if job is not None:
        says.append(_working(job, here))
    if not auditing:
        says.append(needs(st))
    if st.run is None:
        return replace(row, says=tuple(says), lands="/setup")
    return replace(
        row,
        says=tuple(says),
        audited=S.audited_at(conn, st.run)[0],
        partial=st.partial,
        notice=_stand_in(st.run) if st.run.get("fake") else "",
    )


# ---------------------------------------------------------------- what a case needs first


def _you(words: str, then: str = "") -> str:
    """A line that waits on the examiner: a ring, its first words in bold, then what to do."""
    return f"<b class='k-you'>{e(words)}</b>" + (f" {e(then)}" if then else "")


def _sentence(words: str) -> str:
    return f"{words[:1].upper()}{words[1:]}{'' if words.endswith('.') else '.'}"


def _stop(words: str, then: str, answer: str = "") -> str:
    """A line in red: what is wrong, what the computer answered, and what to do."""
    answered = f" {value(_sentence(answer))}" if answer else ""
    return f"<b class='cs-stop'>{e(words)}</b>{answered} {e(then)}"


def _shut(row: Row, words: str, then: str, answer: str = "") -> Row:
    """A case no button on this page opens, and why."""
    return replace(row, says=(_stop(words, then, answer),), opens=False)


def blocked(problem: str) -> str:
    """The line of a case whose audit log no longer verifies: what was found (core/review/
    audit_log.py ChainBroken.problem) and the ways out."""
    entry = re.fullmatch(r"the audit log's hash chain is broken at entry (\d+)", problem)
    why = (
        f"Its audit log breaks at entry {entry[1]}, so it cannot be opened for review or reported."
        if entry
        else f"{_sentence(problem)} It cannot be opened for review or reported."
    )
    return _stop("Review blocked: this case was changed outside Mabillon.", WAY_OUT, why)


def _alert(case: cases.Case, lock: str, key_shown: bool = False) -> tuple[str, ...]:
    """What the case's encryption waits for. Finishing one that stopped makes a new recovery key,
    so that comes first."""
    if lock in ("partial", "partial-locked"):
        return (
            _you(
                UNFINISHED,
                "Unlock it, then finish on Set up and run."
                if lock in LOCKED
                else "Finish it on Set up and run.",
            ),
        )
    if not protect.recovery_unconfirmed(case):
        return ()
    if key_shown:
        return (
            _you(
                "Its recovery key is not written down yet.",
                "Write it down now, on Set up and run. It is shown only once.",
            ),
        )
    return (
        _you(
            "This case may have no usable recovery key.",
            "Unlock it, then make a new one on Set up and run."
            if lock in LOCKED
            else "Make a new one on Set up and run.",
        ),
    )


def needs(st: S.Standing) -> str:
    """The next step of an unlocked case, the one its Case overview names, with how many claims
    need the examiner."""
    n = len(st.waiting)
    claims = f"{k.count(n, 'claim')} {'needs' if n == 1 else 'need'} you"
    also = f" {claims}." if n else ""
    if st.run is None:
        return _set_up(st)
    if not st.states:
        return _you("No claims are left in this case.", "Next: add the claims to check.")
    if st.partial:
        first = "resume it"
        if st.undecided:
            first = f"check {k.count(st.undecided, 'proposed claim')}, then resume it"
        return _you(
            f"The audit stopped after {len(st.judged)} of {k.count(len(st.states), 'claim')}.",
            f"Next: {first} on Set up and run.{also}",
        )
    if st.next_step == S.AUDIT and st.zones:
        return _you(f"{st.zones_wait}.", f"Next: answer on Case overview.{also}")
    if st.next_step == S.CLAIMS:
        them = "it" if st.undecided == 1 else "them"
        return _you(f"{st.undecided_wait}.", f"Next: check {them} on Set up and run.{also}")
    if st.next_step == S.AUDIT:
        new = len(st.states) - len(st.judged)
        return _you(
            f"{k.count(new, 'claim')} {'has' if new == 1 else 'have'} no verdict yet."
            if new
            else "The verdicts need a new audit.",
            f"Next: run the audit again on Set up and run.{also}",
        )
    if st.next_step == S.RERUN:
        return _you("The verdicts are out of date.", f"Next: re-run them.{also}")
    if st.next_step == S.REVIEW:
        return _you(claims)
    if st.next_step == S.CONFIRM:
        left = len(st.to_confirm)
        return _you(
            f"{k.count(left, 'verdict')} {'waits' if left == 1 else 'wait'} for you to confirm "
            f"{'it' if left == 1 else 'them'}"
        )
    return "Every verdict is confirmed. Next: save the report."


def _set_up(st: S.Standing) -> str:
    """Before any audit: the first set-up step that is not done."""
    if st.next_step == S.AUDIT:
        return _you("Ready for the audit.", "Next: start it on Set up and run.")
    # the document's line comes before the phone reports' (core/casework/cases.py readiness)
    document = next((r.ok for r in st.ready if r.step == "files"), False)
    then = {
        S.FILES: "import at least one phone report"
        if document
        else "import the government's document",
        S.AI: "choose where the AI runs",
        S.CLAIMS: f"check {k.count(st.undecided, 'proposed claim')}"
        if st.undecided
        else "add the claims to check",
        S.PHONES: "say who used each phone",
    }[st.next_step]
    return _you("Set-up not finished.", f"Next: {then}.")


def _working(job: jobs.Job, here: bool) -> str:
    """What runs on the case now, with the page that shows it when the case is open."""
    if job.kind == "propose":
        done = f": {job.done} of {k.count(job.total, 'paragraph')}" if job.total else ""
        said, see = f"The AI is proposing claims{done}.", ("/setup?open=claims#claims", "claims")
    elif job.kind == "model_check":
        said, see = "The AI model is being checked.", ("/setup", "result")
    else:
        now = "stopping" if job.stop.is_set() else "running"
        done = f": {job.done} of {k.count(job.total, 'claim')} finished" if job.total else ""
        said, see = f"The audit is {now}{done}.", ("/run", "progress")
    link = f" <a href='{see[0]}'>See the {see[1]}</a>" if here else ""
    return f"<b>{e(said)}</b>{link}"


def waits_for(job: jobs.Job, name: str) -> str:
    """Why no other case opens, and none is made, while something runs on the case of this name."""
    of = f" for {q(name)}" if name else ""
    what, when = {
        "audit": (f"An audit is running{of}.", "when it finishes, or after you stop it"),
        "propose": (f"The AI is proposing claims{of}.", "when it finishes"),
        "model_check": (f"The AI model is being checked{of}.", "when that is done"),
    }[job.kind]
    return f"<b>{what}</b> You can open another case, or make a new one, {when}."


def _stand_in(run: dict) -> str:
    """The demo's or a test run's notice, word for word, under its first sentence. Every other
    page of the case prints it above the page; here it stands in the case's own row."""
    first, rest = stand_in_banner(run).split("</strong>", 1)
    first = first.removeprefix("<div class='banner'><strong>").removesuffix(".")
    return (
        f"<details class='cs-demo'><summary>{first}</summary>"
        f"<p>{rest.removesuffix('</div>').strip()}</p></details>"
    )


# ---------------------------------------------------------------- the list


def cases_page(
    page: Page,
    home: Path,
    rows: Iterable[Row],
    *,
    open_now: str = "",
    waits: str = "",
    not_opened: NotOpened | None = None,
    unread: str = "",
) -> str:
    """The cases: the open one first (`open_now`, its folder), then the one used last. `waits`
    (HTML): what has to end before another case can be opened, "" when nothing runs. `unread`:
    why the cases folder cannot be read, said in place of the list and of a way to make a case."""
    return page.wrap(
        "Cases",
        "<div class='pg-cases'>"
        + k.head(
            "Cases",
            "The cases on this computer, last used first. Open one to go on with it.",
            acts=k.button("/account", "Settings")
            + ("" if unread else k.button("/cases?new=1", f"{icon('plus')}New case")),
        )
        + _wait(waits)
        + _ask_name(page)
        + (
            k.note(f"<p>{e(unread)}</p>", mark="warn")
            if unread
            else _list(page, rows, open_now, bool(waits), not_opened)
        )
        + "<div class='k-read cs-foot'>"
        f"<p>Cases folder: <span class='mono'>{value(home)}</span>. Each case has its own folder "
        "there, named after the case.</p>"
        "<p>An encrypted case stays unlocked until you lock it or close Mabillon.</p></div></div>",
    )


def single_page(
    page: Page, path: Path, row: Row, *, open_now: bool, not_opened: NotOpened | None = None
) -> str:
    """The same list for a screen started on one case database (`mabillon serve --db`): that one
    case, no cases folder, and no way to make another."""
    row = replace(row, titled=True)  # the path under the list tells it from any other
    if row.lock == "locked" and row.opens:
        said = f"This case is encrypted and locked. {UNLOCK}"
        row = replace(row, says=(said, *(line for line in row.says if line != LOCKED_CASE)))
    if row.blocked:
        row = replace(
            row,
            says=(f"<b class='cs-stop'>Review blocked.</b> {value(_sentence(row.blocked))}",),
        )
    return page.wrap(
        "Cases",
        "<div class='pg-cases'>"
        + k.head("Cases", acts=k.button("/account", "Settings"))
        + _ask_name(page)
        + _list(page, [row], row.folder if open_now else "", False, not_opened)
        + "<div class='k-read cs-foot'>"
        "<p>This screen was started on one case database: "
        f"<span class='mono'>{value(path)}</span>. Start <span class='mono cs-cmd'>mabillon serve"
        "</span> without <span class='mono cs-cmd'>--db</span> to make and open cases in a cases "
        "folder.</p>"
        "</div></div>",
    )


def _wait(waits: str) -> str:
    return k.note(f"<p>{waits}</p>") if waits else ""


def _ask_name(page: Page) -> str:
    """The examiner's name, asked for once, above a list that has cases already."""
    if page.expert:
        return ""
    return page.form(
        "/expert",
        f"<div><label for='who'>Your name</label><small id='who-help'>{e(NAME_HELP)}</small></div>"
        "<div class='cs-put'><input type='text' id='who' name='name' required maxlength='60' "
        "autocomplete='name' aria-describedby='who-help'>"
        "<button type='submit'>Save my name</button></div>",
        "cs-who",
        "/cases",
    )


def _list(
    page: Page,
    rows: Iterable[Row],
    open_now: str,
    waits: bool,
    not_opened: NotOpened | None,
) -> str:
    refused = {not_opened.folder: not_opened.words} if not_opened else {}
    order = sorted(rows, key=lambda r: (r.folder != open_now, -r.used, r.name.casefold()))
    names = [r.name.casefold() for r in order]
    acts = [r.folder for r in order if r.folder == open_now or (r.opens and not waits)]
    # one button is solid: the case the last form did not open, else the one to go on with
    solid = next((f for f in acts if f in refused), acts[0] if acts else "")
    return (
        "<ul class='k-list'>"
        + "".join(
            _row(
                page,
                row,
                f"case-{n}",
                here=row.folder == open_now,
                acts=row.folder in acts,
                solid=row.folder == solid,
                wrong=refused.get(row.folder, ""),
                show_folder=not row.titled or names.count(row.name.casefold()) > 1,
            )
            for n, row in enumerate(order, 1)
        )
        + "</ul>"
    )


def _row(
    page: Page,
    row: Row,
    id: str,
    *,
    here: bool,
    acts: bool,
    solid: bool,
    wrong: str,
    show_folder: bool,
) -> str:
    act = ""
    if here:
        act = k.button(row.lands, "Go to this case", solid)
    elif acts:
        act = _open_form(page, row, id, solid, wrong)
    return (
        f"<li class='cs-row'{" aria-current='true'" if here else ''}><div>"
        f"<div class='cs-nm'><h2 id='{id}'>{q(row.name)}</h2>"
        + ("<span>Open now</span>" if here else "")
        + "</div>"
        + "".join(f"<p class='cs-st'>{line}</p>" for line in row.says)
        + f"<p class='cs-facts'>{_facts(row, here, show_folder)}</p>{row.notice}</div>{act}</li>"
    )


def _facts(row: Row, here: bool, show_folder: bool) -> str:
    """How it is kept, when it was audited and last used (on this computer's clock), and its
    folder when the name alone does not tell it from another."""
    # a row that says it is locked does not say so twice
    said = any(UNLOCK in line for line in row.says)
    out = []
    if row.lock:
        drawing, kept = LOCK["open" if said else row.lock]
        out.append(f"{icon(drawing)}{e(kept)}")
    if row.audited:
        out.append(f"{'Audit started' if row.partial else 'Audited'} {e(k.day(row.audited))}")
    if row.used and not here:
        at = k.clock(datetime.fromtimestamp(row.used, UTC), seconds=False)
        out.append(f"Last used {e(at)}")
    if show_folder:
        out.append(f"Folder <span class='mono'>{value(row.folder)}</span>")
    return "".join(f"<span>{fact}</span>" for fact in out)


def _open_form(page: Page, row: Row, id: str, solid: bool, wrong: str) -> str:
    """What opens a case that is not open: its passphrase and a button, or the button alone. Both
    are described by the case's name, for a screen reader. wrong: what was wrong with the
    passphrase the last form sent, "" when it sent none."""
    folder = f"<input type='hidden' name='case' value='{e(row.folder)}'>"
    button = f"<button type='submit'{" class='primary'" if solid else ''} aria-describedby='{id}'>"
    if row.lock not in LOCKED:
        return page.form("/case/open", f"{folder}{button}Open this case</button>", "cs-open")
    more, after = f" aria-describedby='{id}'", ""
    if wrong:
        more = f" aria-describedby='{id} {id}-wrong' aria-invalid='true' autofocus"
        after = (
            f"<div id='{id}-wrong'>{k.refused(e(wrong))}</div><p class='cs-help'>Lost the "
            "passphrase? Type the recovery key you wrote down when you made the case. "
            f"{e(NO_RECOVERY)}</p>"
        )
    return page.form(
        "/case/open",
        f"{folder}<label for='{id}-key'>Passphrase or recovery key</label>"
        f"<input type='password' id='{id}-key' name='passphrase' required "
        f"autocomplete='current-password'{more}>"
        f"{button}Unlock and open</button>{after}",
        "cs-unlock",
    )


# ---------------------------------------------------------------- making a case


def check_new_case(f: Mapping[str, str]) -> str | None:
    """A new case's name and passphrase, each refused at its own field. Returns the passphrase, or
    None for a case without encryption."""
    try:
        cases.check_case_name(f.get("name", ""))
    except ReviewError as err:
        raise FormRefused(str(err), "name", "Name the case, in up to 80 characters.") from err
    if f.get("encrypt") != "1":
        return None
    first = encryption.normalize_passphrase(f.get("passphrase", ""))
    if first != encryption.normalize_passphrase(f.get("passphrase2", "")):
        raise FormRefused(
            "the two passphrases are different",
            "passphrase",
            "The two passphrases are different. Type both again.",
        )
    if len(first) < encryption.MIN_PASSPHRASE:
        raise FormRefused(
            "the passphrase is too short",
            "passphrase",
            f"Use at least {encryption.MIN_PASSPHRASE} characters. A few words in a row is "
            "easiest.",
        )
    try:
        encryption.check_new_passphrase(first)
    except ValueError as err:
        raise FormRefused(
            str(err),
            "passphrase",
            "It has characters that cannot be typed back reliably. Use letters, digits and spaces.",
        ) from err
    try:
        encryption.require()
    except EncryptionError as err:
        raise FormRefused(str(err), "encrypt", _sentence(str(err))) from err
    return first


def not_made(f: Mapping[str, str], err: Exception) -> tuple[NotMade, str]:
    """A refused form for a new case: what the page draws once more, and the message with what was
    kept. A passphrase never is."""
    at = err if isinstance(err, FormRefused) else FormRefused("", "", "")
    kept = NotMade(
        at.field, at.words, f.get("expert", ""), f.get("name", ""), f.get("encrypt") == "1"
    )
    names = [
        what
        for what, typed in (("your name", kept.expert), ("the case name", kept.name))
        if typed.strip()
    ]
    said = [str(err).removesuffix(".") + "."]
    if names:
        said.append(_sentence(f"{k.listed(names)} {'are' if len(names) > 1 else 'is'} kept"))
    if kept.encrypt and kept.field != "passphrase":
        said.append("Type the passphrase again.")
    return kept, " ".join(said)


STEP_SAYS = {
    S.FILES: "The document and the phone reports",
    S.AI: "On this computer, or in the cloud",
    S.CLAIMS: "The AI suggests, you check each one",
    S.PHONES: "You name each person, as a stipulation",
    S.AUDIT: "Mabillon looks up the records behind each claim. You see a rough time first",
    S.REVIEW: "You accept or dismiss each, and say why",
    S.RERUN: "Fixed rules set them, never the AI",
    S.CONFIRM: "Supported, Contradicted or Unproven",
    S.SAVE: "For the lawyer, with the records cited",
}

HAVE_READY = (
    "<ul class='cs-ready'>"
    "<li><b>The government's document</b>, as a PDF: the one whose claims you want to check.</li>"
    "<li><b>At least one phone report.</b> Cellebrite: UFDR, Excel or PDF. Magnet AXIOM: Excel or "
    "XML. The report your tool exports, not the phone's image.<small>Tested: UFDR report version "
    "7.48 only. Any other gets a notice to check results against the source tool.</small></li>"
    "<li><b>Only for AI in the cloud:</b> an Anthropic key, and a protective order that allows it. "
    "Set up and run lists every condition. Otherwise the AI runs on this computer, more slowly."
    "</li></ul>"
)


def new_case_page(
    page: Page,
    home: Path,
    *,
    first: bool,
    waits: str = "",
    refused: NotMade | None = None,
) -> str:
    """The form that makes a case. `first`: there is no case yet, so this is the first page after
    installing, and it says what Mabillon does and what follows. `waits`: as in the list."""
    title = "Start your first case" if first else "New case"
    head = (
        k.head(
            title,
            "Mabillon checks the government's claims about phones against the phone records.",
        )
        if first
        else k.head(
            title,
            "One case for one matter: the government's document and the phone reports that go with "
            "it.",
            back=k.back("/cases", "All cases"),
        )
    )
    steps = "".join(
        f"<li>{k.mark(n)}<b>{e(name)}</b><small>{e(STEP_SAYS[n])}</small></li>"
        for n, name in S.STEPS.items()
    )
    after = f"<h2>What happens next</h2><ol class='cs-steps'>{steps}</ol>" if first else ""
    return page.wrap(
        title,
        f"<div class='pg-cases'>{head}{_wait(waits)}"
        f"<div class='cs-start'>{_form(page, refused)}"
        f"<div class='cs-side'><h2>Have these ready</h2>{HAVE_READY}{after}</div></div>"
        "<div class='k-read cs-foot'><p><b>Your files stay on this computer.</b> Mabillon works on "
        f"its own copies, in <span class='mono'>{value(home)}</span>. If you choose AI in the "
        "cloud for a case, the text of its document and excerpts of its records go to Anthropic, "
        "never the files.</p></div></div>",
    )


def _form(page: Page, refused: NotMade | None) -> str:
    """One form saves the examiner's name, when none is given yet, and makes the case. What stands
    under the tick, and the button's last words, follow the tick by CSS (ui/css/cases.py). A
    browser that cannot do that shows both parts, and the second says when it holds."""
    was = refused or NotMade("", "", "", "", True)
    asks = not page.expert
    # the cursor starts in the field to put right, else in the first one
    start = was.field or ("expert" if asks else "name")
    error = f"<div id='wrong' class='cs-wrong'>{k.refused(e(was.words))}</div>"

    def control(kind: str, field: str, more: str, typed: str = "", part: str = "") -> str:
        """An input, tied to its help, and to what is wrong when that is in it. part: the field a
        refusal names, when two inputs share one."""
        part = part or field
        wrong = was.field == part
        return (
            f"<input type='{kind}' id='{field}' name='{field}'{more}"
            + (f" value='{e(typed)}'" if typed else "")
            + f" aria-describedby='{part}-help{' wrong' if wrong else ''}'"
            + (" aria-invalid='true'" if wrong else "")
            + (" autofocus" if start == field else "")
            + ">"
        )

    def named(field: str, name: str, help: str, more: str, typed: str) -> str:
        return k.field(
            field,
            name,
            control("text", field, f" required {more}", typed)
            + (error if was.field == field else ""),
            help=f"<span id='{field}-help'>{e(help)}</span>",
        )

    def secret(field: str, name: str) -> str:
        return k.field(
            field,
            name,
            control("password", field, " autocomplete='new-password'", part="passphrase"),
        )

    who = named("expert", "Your name", NAME_HELP, "maxlength='60' autocomplete='name'", was.expert)
    case = named(
        "name",
        "Case name",
        "As it should read on the report. It cannot be changed later, and it is never encrypted: "
        "leave out anything private.",
        "maxlength='80' autocomplete='off'",
        was.name,
    )
    return page.form(
        "/case/new",
        f"{who if asks else ''}{case}"
        "<label class='cs-tick'><input type='checkbox' name='encrypt' value='1'"
        f"{' checked' if was.encrypt else ''}><b>Encrypt this case <span>(recommended)</span></b>"
        f"</label>{error if was.field == 'encrypt' else ''}"
        "<div class='cs-sub cs-on'><small id='passphrase-help'>Choose a passphrase of at least "
        f"{encryption.MIN_PASSPHRASE} characters. A few words in a row is easiest.</small>"
        f"<div class='cs-two'>{secret('passphrase', 'Passphrase')}"
        f"{secret('passphrase2', 'The passphrase again')}</div>"
        f"{error if was.field == 'passphrase' else ''}"
        f"<div class='cs-keep'>{icon('key')}<p><b>{e(NO_RECOVERY)}</b> The next page shows a "
        "recovery key, once: write it down. It opens the case if the passphrase is lost.</p></div>"
        "</div>"
        f"<div class='cs-sub cs-off'><div class='cs-keep'>{icon('unlock')}<p>"
        "<span class='cs-if'>Without the tick: </span><b>Not encrypted.</b> Anyone using your "
        "login on this computer can read this case. You can encrypt it later, on Set up and run."
        "</p></div></div>"
        "<button type='submit' class='primary'><span>Make the case<span class='cs-off'> without "
        "encryption</span></span></button>",
        "k-card cs-form",
    )
