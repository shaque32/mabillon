"""The case being set up, as Set up and run (ui/setup_page.py) and its steps read it: what the app
knows of it, how long an audit takes, and its file on this computer: encryption, keys, backup."""

from __future__ import annotations

import sqlite3
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from core.audit.invariants import FORBIDDEN_WORDS
from core.casework import jobs
from core.casework.cases import Ready
from core.casework.cloud import CloudChoice
from core.casework.model_check import ModelCheck
from core.report.fmt import e, typed
from ui import parts as k
from ui import standing as S
from ui.cases_page import PASSPHRASE_HINT
from ui.icons import icon
from ui.pages import Page, link

# the five steps, and the name the address opens each by (/setup?open=files)
OPEN = {
    S.FILES: "files",
    S.AI: "model",
    S.CLAIMS: "claims",
    S.PHONES: "owners",
    S.AUDIT: "run",
}
# the same steps after "Go to step 4: "
_NEXT = {
    S.FILES: "the files",
    S.AI: "where the AI runs",
    S.CLAIMS: "the claims",
    S.PHONES: "who used each phone",
    S.AUDIT: "run the audit",
}


CHECK = "check it now"  # step 2 has the button; step 5 makes these words the way to it


@dataclass(frozen=True)
class Model:
    """The check of the AI model on this computer."""

    note: str = ""  # how it stands, in a sentence
    lines: tuple[tuple[str, str], ...] = ()  # (ok | warn | fail, what it found)
    ok: bool | None = None  # None: none has ended since the case was opened
    name: str | None = None
    off: bool = False  # this screen checks no model


def model(check: ModelCheck | None, job: jobs.Job | None, off: bool) -> Model:
    """The last check since the case was opened, unless one is at work now."""
    if job is not None and job.kind == "model_check":
        return Model("Mabillon is checking it now.", off=off)
    if off and check is None:
        return Model("The model check is off for this screen.", off=True)
    if check is None:
        return Model(
            f"Not checked yet. The audit checks the model before it starts, or {CHECK} (the first "
            "check reads the whole 9 GB file, a minute or two)."
        )
    when = k.clock(check.checked_at_utc)
    note = (
        f"The model passed its check, {when}."
        if check.ok
        else f"The model failed its check, {when}. The audit cannot run until it passes."
    )
    return Model(note, tuple(check.lines), check.ok, check.model_name, off)


@dataclass(frozen=True)
class Refused:
    """A file the last import refused, said again at its field."""

    kind: str  # govdoc | report
    file: str
    why: str  # what is wrong with it, in whole sentences
    unread: bool = False  # Mabillon could not open it

    @property
    def id(self) -> str:
        """The part of step 1 that takes such a file."""
        return "report" if self.kind == "report" else "document"


@dataclass(frozen=True)
class Shown:
    """One step as the page draws it."""

    says: str  # how it stands, after "Step 3 of 5: " (HTML)
    body: str
    act: str = ""  # the page's one solid button, beside those words
    count: str = ""  # a quiet number after them
    waits: bool = False  # a job is at work: the page updates itself, so it holds no field


@dataclass(frozen=True)
class Setup:
    """What the page needs that the case database does not hold: what the app is doing, what it
    has just refused, and what the address asks for."""

    ready: tuple[Ready, ...]  # core/casework/cases.py readiness
    order: tuple[str, ...]  # the claims, in the order the audit runs them
    records: Mapping[str, int]  # by source
    inputs: str  # the folder of the copied files
    cloud: CloudChoice
    choice: Mapping[str, object]  # the saved choice, core/casework/cloud.py case_cloud
    key_problem: str | None = None  # why no AI key can be used; None when one can
    key_from: str | None = None  # core/llm/cloud.py key_source
    model: Model = Model()
    job: jobs.Job | None = None  # at work on this case now
    attempt: Mapping[str, Any] | None = None  # an audit that stopped before its last claim
    audited: bool = False  # an audit finished, and none was started after it and left
    late: frozenset[str] = frozenset()  # phone reports that came in after it (came_after)
    bare: tuple[str, ...] = ()  # documents without a claim yet (ui/setup_claims.py unread)
    unread: int = 0  # paragraphs of the others that the last proposal did not reach
    protection: str = "plain"  # core/casework/protect.py state
    recovery_key: str | None = None  # to write down now
    recovery_unsure: bool = False  # one was made, and nobody said it was written down
    backup_to: str | None = None  # where a backup goes by default; None: none is made here
    open: str = ""
    para: str = ""  # the paragraph whose claims are asked for
    listed: bool = False  # every claim in one list is asked for
    draft: Mapping[str, str] = field(default_factory=dict)  # a refused form, to fill in again
    refused: Refused | None = None
    named: bool = True  # the examiner gave a name, which every form here records under

    # -- the steps

    def done(self, step: int) -> bool:
        if step == S.AUDIT:
            return self.settled
        lines = [r for r in self.ready if r.step == OPEN[step]]
        if step == S.PHONES and not lines:
            return self.done(S.FILES)  # reports that name no phone: nobody to name either
        if step == S.AI and self.model.ok is False and not self.on_cloud:
            return False  # chosen, but the model on this computer failed its check
        return bool(lines) and all(r.ok for r in lines)

    @property
    def shown(self) -> int:
        """The step to open: the one the address names, else the one a job works on, else the
        first that is not done. 0: none, for a case that is audited, whose steps are rows, or one
        whose recovery key has to be written down first."""
        asked = next((n for n, name in OPEN.items() if name == self.open), 0)
        if asked or self.listed or self.para:
            return asked or S.CLAIMS
        if self.recovery_key is not None:
            return 0
        if self.job is not None:
            return {"audit": S.AUDIT, "propose": S.CLAIMS}.get(self.job.kind, S.AI)
        if self.audited:
            return 0
        return next((n for n in OPEN if not self.done(n)), S.AUDIT)

    def after(self, step: int) -> tuple[str, str, str]:
        """Where the examiner goes from a step that is done: the address, the words for it ("go to
        step 4") and the step's name. The first step that still needs them, else all five. An
        audited case needs only its claims decided: where the AI runs is asked before a new run.
        From the files it is on to the claims while a document has none."""
        these = (S.CLAIMS,) if self.settled else OPEN
        to = next((n for n in these if n != step and not self.done(n)), 0)
        if step == S.FILES and self.bare:
            to = S.CLAIMS
        if not to:
            return "/setup", "go back to all five steps", ""
        return at(to), f"go {'to' if to > step else 'back to'} step {to}", _NEXT[to]

    def onward(self, step: int) -> str:
        """The button to the next step: "Go to step 4: who used each phone". None while an audit
        runs, which every step waits for, nor when an audited case needs nothing: the way back to
        its five steps stands over the page."""
        if self.locked:
            return ""
        href, words, name = self.after(step)
        words = f"That is every file: {words}" if step == S.FILES else f"{first(words)}: {name}"
        return k.button(href, words, not self.asks_first) if name else ""

    @property
    def settled(self) -> bool:
        """The case is audited, and its audit searched every phone report it holds."""
        return self.audited and not self.late

    # -- what the app is doing

    @property
    def asks_first(self) -> bool:
        """Something comes before every step (the examiner's name, a new case's recovery key), so
        its button is the page's one solid one."""
        return self.recovery_key is not None or not self.named

    @property
    def locked(self) -> bool:
        """An audit is at work, so nothing it rests on may change."""
        return self.job is not None and self.job.kind == "audit"

    @property
    def wait(self) -> str:
        """When a job lets go of what it keeps shut ("Claude is done"); "" with none at work."""
        if self.job is None:
            return ""
        return {"audit": "the audit is done", "propose": f"{self.ai} is done"}.get(
            self.job.kind, "the model is checked"
        )

    @property
    def on_cloud(self) -> bool:
        """The cloud was chosen for this case and stated to be allowed."""
        return self.choice.get("allowed") is True

    @property
    def ai(self) -> str:
        """Who does this case's AI work, inside a sentence. It names a place only once one was
        chosen."""
        if self.choice.get("chosen") is not True:
            return "the AI"
        return "Claude" if self.on_cloud else "the AI on this computer"


def at(step: int) -> str:
    """A step's own address. No fragment: the page opens at its top."""
    return link("/setup", open=OPEN[step])


def on(address: str) -> str:
    """Where a form goes once it is recorded, when that is not the page it stands on (`next`,
    where a refused one comes back to)."""
    return f"<input type='hidden' name='then' value='{e(address)}'>"


def first(words: str) -> str:
    """The words with a capital: "the AI on this computer" at the start of a sentence."""
    return words[:1].upper() + words[1:]


# ---------------------------------------------------------------- the last audit


def audited_at(conn: sqlite3.Connection, run: Mapping[str, object] | None) -> tuple[str, str]:
    """When the audit started that gave the case its evidence, and when the rules last ran on it
    again ("" when they did not). Both as stored, in UTC."""
    if run is None:
        return "", ""
    started = str(run.get("started_at_utc") or "")
    row = conn.execute(
        "SELECT started_at_utc FROM pipeline_runs WHERE id = ?", (run.get("evidence_from_run"),)
    ).fetchone()
    return (str(row[0]), started) if row is not None else (started, "")


def came_after(conn: sqlite3.Connection, run: Mapping[str, object] | None) -> frozenset[str]:
    """The phone reports that came in after that audit started, by id. No verdict rests on them,
    and running the rules again does not change that: only an audit searches the records."""
    if run is None:
        return frozenset()
    return frozenset(
        id
        for (id,) in conn.execute(
            "SELECT id FROM sources WHERE kind != 'govdoc' AND imported_at_utc > ?",
            (audited_at(conn, run)[0],),
        )
    )


def were_added(late: frozenset[str]) -> str:
    """ "a phone report was added", for the reports no verdict rests on."""
    n = len(late)
    return "a phone report was added" if n == 1 else f"{n:,} phone reports were added"


# ---------------------------------------------------------------- how long an audit takes


@dataclass(frozen=True)
class Estimate:
    """A rough time for an audit, and how it was worked out."""

    claims: int
    takes: str  # "about 27 min"
    how: str  # the calls for each claim, how long one takes and where that was measured
    here: bool  # on this computer

    @property
    def sentence(self) -> str:
        return f"Rough estimate for {k.count(self.claims, 'claim')}: {self.takes} ({self.how})."


def estimate(claims: int, cloud: bool) -> Estimate:
    """How long an audit of so many claims takes, in the cloud or on this computer."""
    seconds, measured = jobs.seconds_per_call()
    calls = "model calls"
    if cloud:
        # a constant from a test run on the synthetic case, whatever this computer's own speed
        # file says about the model on it
        seconds = jobs.CLOUD_SECONDS_PER_CALL
        measured = "measured in a test run on the cloud model; not this computer"
        calls = "cloud model calls"
    return Estimate(
        claims,
        jobs.duration(jobs.estimate_seconds(claims, seconds)),
        f"about {jobs.CALLS_PER_CLAIM} {calls} per claim at {seconds:.0f} s per call, {measured}",
        "not this computer" not in measured,
    )


# ---------------------------------------------------------------- the recovery key


def recovery(page: Page, s: Setup) -> str:
    """The case's recovery key, to write down before anything else, or the warning that the case
    may have none that works. Never in a fold; "" when there is nothing to say."""
    if s.recovery_key is None:
        if not s.recovery_unsure:
            return ""
        return (
            "<div class='k-note err' id='recovery' role='alert'>"
            f"{icon('x-ring')}<div><p><strong>This case may have no usable recovery key.</strong> "
            "One was made, but Mabillon stopped or the case was locked before anyone said it was "
            "written down. If you did not write it down, make a new one now: without it, a lost "
            "passphrase loses the case. <a href='/setup?open=encryption#encryption'>Make a new "
            "recovery key</a></p></div></div>"
        )
    # with a step open too, the page's root carries that step's id, and this one its own
    named = " id='recovery'" if s.shown else ""
    return (
        f"<section class='k-next su-key'{named} aria-labelledby='rk'><h2 id='rk'>Recovery key</h2>"
        "<p><strong>Write down this case's recovery key now.</strong> It opens the case if the "
        "passphrase is lost. Mabillon keeps no copy anywhere: once you press the button below, "
        "it cannot be shown again. Keep it away from this computer (on paper, or in your "
        "password manager). Until then, this case cannot be locked.</p>"
        f"<p class='mono su-code'>{e(s.recovery_key)}</p>"
        "<p>Read your copy against the screen, group by group, before you press.</p>"
        + page.form(
            "/case/recovery/done",
            "<button type='submit' class='primary'>I have written it down</button>",
            "k-acts",
            back=at(s.shown) if s.shown else "/setup",
        )
        + "</section>"
    )


# ---------------------------------------------------------------- the case file


def case_file(page: Page, s: Setup, still: bool = False) -> str:
    """The case's file on this computer. still: the page is about to reload itself, which would
    shut a fold and empty a form, so the rows only say what can be done, and when."""
    rows = _encryption(page, s, still)
    if s.backup_to is not None:
        rows += _backup(page, s, still)
    return (
        "<section class='su-file' aria-labelledby='cf'><h2 id='cf'>Case file</h2>"
        f"<div class='k-folds'>{rows}</div></section>"
    )


def _row(mark: str, name: str, said: str, act: str = "", id: str = "") -> str:
    """One line of the case file that does not fold: its name, what stands, what to do."""
    named = f" id='{id}'" if id else ""
    return (
        f"<div class='su-lock'{named}>{icon(mark)}<span><b>{name}</b><small>{said}</small></span>"
        f"{act}</div>"
    )


def _fold(mark: str, name: str, said: str, body: str, id: str, open: bool) -> str:
    """One line that opens, with what must not be missed in view while it is shut (`said`)."""
    return (
        f"<details id='{id}'{' open' if open else ''}><summary>{icon(mark)}"
        f"<span><b>{name}</b><small>{said}</small></span></summary>"
        f"<div class='in su-forms'>{body}</div></details>"
    )


# the warning beside every place a passphrase is chosen (ui/cases_page.py), and its second sentence
_HINT = e(PASSPHRASE_HINT)
_LOST = e(PASSPHRASE_HINT.split(". ", 1)[1])


def _secret(id: str, name: str, label: str, *, new: bool = False, again: bool = False) -> str:
    """A passphrase's field, never filled in again after a refusal. new: it is being chosen here,
    so its rule and its warning stand with it. again: the new one, typed a second time."""
    known = "new-password" if new or again else "current-password"
    longer = " minlength='12'" if new else ""
    return k.field(
        id,
        label,
        f"<input type='password' id='{id}' name='{name}' required autocomplete='{known}'{longer}>",
        help=_HINT if new else "",
    )


def _refused(s: Setup, form: str) -> str:
    """Why this form was refused, over its button. What it holds is typed again."""
    return k.refused(e(s.draft.get("why", ""))) if s.draft.get("form") == form else ""


def _encryption(page: Page, s: Setup, still: bool) -> str:
    opened = s.open in ("encryption", "passphrase")
    back = "/setup?open=encryption"
    if s.protection == "plain":
        said = f"This case is <strong>not encrypted</strong>. {_LOST}"
        if still:
            wait = _later("encrypt the case", s)
            return _row("unlock", "Encrypt this case", said, wait, "encryption")
        body = (
            "<div><p>Locks the database and the file copies with a passphrase (AES-256). One way; "
            "it can take a few minutes, so keep this page open.</p>"
        )
        if s.wait:
            body += _later("encrypt the case", s)
        else:
            body += page.form(
                "/case/encrypt",
                _secret("p1", "passphrase", "Passphrase", new=True)
                + _secret("p2", "passphrase2", "The passphrase again", again=True)
                + _refused(s, "/case/encrypt")
                + "<button type='submit'>Encrypt this case</button>",
                "",
                back,
                "encryption",
            )
        return _fold("unlock", "Encrypt this case", said, body + "</div>", "encryption", opened)
    if s.protection == "partial":
        # part of the case can still be read on disk: whole and in view, never a row that opens
        form = (
            _later("finish it", s)
            if s.wait
            else page.form(
                "/case/encrypt",
                _secret("p1", "passphrase", "Passphrase or recovery key")
                + _refused(s, "/case/encrypt")
                + "<button type='submit'>Finish encrypting</button>",
                "",
                "/setup",
                "encryption",
            )
        )
        return (
            f"<div class='su-part' id='encryption'>{icon('unlock')}<div>"
            "<p><strong>Encryption did not finish.</strong> Part of this case is still not "
            "encrypted. Enter the passphrase chosen when it started (or the recovery key) to "
            f"finish; nothing is lost either way.</p>{form}</div></div>"
        )
    if s.recovery_key is not None:
        lock = (
            "<p class='su-wait'>Write down the recovery key at the top of this page before you "
            "lock the case.</p>"
        )
    elif s.wait:
        lock = _later("lock the case", s)
    else:
        lock = page.form(
            "/case/lock", "<button type='submit'>Lock this case now</button>", "inline", "/cases"
        )
    row = _row(
        "lock",
        "Encryption",
        "This case is <strong>encrypted</strong>. It stays unlocked until you lock it or stop "
        "Mabillon.",
        lock,
        "encryption",
    )
    said = f"Change the passphrase, or make a new recovery key. {_LOST}"
    if still:
        return row + _row(
            "key", "Passphrase and recovery key", said, _later("change them", s), "passphrase"
        )
    change = page.form(
        "/case/passphrase",
        _secret("cur", "current", "Current passphrase or recovery key")
        + _secret("np", "new", "New passphrase", new=True)
        + _secret("np2", "new2", "The new passphrase again", again=True)
        + _refused(s, "/case/passphrase")
        + "<button type='submit'>Change the passphrase</button>",
        "",
        back,
        "passphrase",
    )
    new = page.form(
        "/case/recovery/new",
        on("/setup#recovery")
        + _secret("rp", "passphrase", "Passphrase")
        + _refused(s, "/case/recovery/new")
        + "<button type='submit'>Make a new recovery key</button>",
        "",
        back,
        "passphrase",
    )
    return row + _fold(
        "key",
        "Passphrase and recovery key",
        said,
        "<div><h3>Change the passphrase</h3><p class='muted'>The recovery key stays the same.</p>"
        f"{change}</div><div><h3>Make a new recovery key</h3><p class='muted'>For a lost or never "
        "written down recovery key. The new key is shown once at the top of this page; the old "
        f"one stops opening the case.</p>{new}</div>",
        "passphrase",
        opened,
    )


def _backup(page: Page, s: Setup, still: bool) -> str:
    """Back up this case (core/casework/backup.py): a verified copy of the whole folder. The line
    keeps in view that the backup is not, or not all, encrypted."""
    kept = {
        "plain": "This case is not encrypted, so neither is its backup.",
        # a key file exists but the database or a copied input is still plain (protect.state)
        "partial": "Encryption of this case did not finish, so part of its backup is not "
        "encrypted either.",
    }.get(s.protection, "")
    said = "A verified copy of this case in a new folder." + (f" {kept}" if kept else "")
    if still:
        return _row("book", "Back up this case", said, _later("back it up", s), "backup")
    kept = kept or (
        "The backup stays encrypted and opens with the same passphrase or recovery key."
    )
    body = (
        "<div><p>Makes a new folder with a verified copy of this case: its database, audit log, "
        f"settings and file copies. {kept} Copy that folder to a drive kept off this computer. To "
        "restore, copy the backup folder whole into the cases folder; it opens as a case.</p>"
    )
    draft = s.draft if s.draft.get("form") == "/case/backup" else {}
    # the folder an empty field stands for: in the field, unless its name holds a word the app
    # never prints (a field cannot mark whose word it is)
    shown = FORBIDDEN_WORDS.search(s.backup_to) is None
    if s.wait:
        body += _later("back it up", s)
    else:
        body += page.form(
            "/case/backup",
            k.field(
                "bf",
                "Folder to make the backup in",
                "<input type='text' id='bf' name='to' autocomplete='off' maxlength='1000'"
                f" placeholder='{e(s.backup_to) if shown else ''}'"
                f" value='{e(draft.get('to', ''))}'>",
                help="" if shown else f"Left empty: {typed(s.backup_to)}",
                error=e(draft.get("why", "")),
            )
            + "<button type='submit'>Back up this case</button>",
            "",
            "/setup?open=backup",
            "backup",
        )
    return _fold("book", "Back up this case", said, body + "</div>", "backup", s.open == "backup")


def _later(what: str, s: Setup) -> str:
    """What a running job keeps shut, and until when."""
    return f"<p class='su-wait'>You can {what} when {e(s.wait)}.</p>"
