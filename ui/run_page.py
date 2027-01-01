"""Audit progress (/run): how far the audit is, where the claims stand and what to do next.

One page for every moment of an audit: none yet, running, paused because Claude stopped
answering, stopped, ended on an error, finished. What it says comes from what the audit stored
(pipeline_runs, run_claims, the audit log), so it reads the same after Mabillon is closed and
opened again. A job adds only what nothing stores: the model check, whether the computer stays
awake, that Stop was pressed, the speed measured so far. What to do next, and on which claim,
comes from ui/standing.py, as on every page that names it. Nothing here changes a case.

While the audit runs the page loads itself again, which would shut an open fold. So its folds are
links then: each opens at an address of its own (`open`), and there the page holds still.
"""

from __future__ import annotations

import json
import re
import sqlite3
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from functools import cached_property

from core import pipeline
from core.audit._local_model import ModelConfigError, load_config
from core.casework import jobs
from core.casework.awake import NOT_HELD
from core.casework.cases import Ready
from core.casework.cloud import CloudChoice
from core.contracts import Stance
from core.enrich.local_time import parse_utc
from core.llm.cloud import NEEDS_NO_APPROVAL, NOT_APPROVED, model_name
from core.report.fmt import e, q, typed, value
from core.review.status import NO_ANSWER_SHOWN, ClaimState, claim_name, claim_sort_key
from ui import parts as k
from ui import standing as S
from ui import zone_question
from ui.icons import icon
from ui.overview_page import OVERRIDDEN, OVERRIDDEN_EACH, SUPPORTED, UNPROVEN
from ui.pages import (
    VERDICT_GROUPS,
    Page,
    _vcls,
    _verdict_group,
    _verdict_icon,
    format_notices,
    goes_against,
    grounds,
    link,
    needs_you,
)
from ui.records import UNREAD

PURPOSE = "How far the audit is, where the claims stand, and what to do next."
REFRESH = 10  # seconds between two loads of the page while the audit runs; the page says so
# above this many claims the bar has a mark for each with no name under it, and a list names only
# this many
MANY = 40
FOLDS = ("claims", "facts")  # what `open` in the address may name

# what an audit can be started with (the names _start_audit in ui/app.py takes), in words
OPTIONS = {
    "ai_review": "The AI reviewer ran too",
    "label_all": "It asked the AI also where a check decides",
    "no_challenge": "Without the challenge step",
}

# how a pause begins in the run's note (core/audit/_local_model.py CloudPort, SentLog): it is
# stored as a failed run, so the note is what tells a pause from an error
STOPPED_ANSWERING = "the cloud model stopped answering"
NOT_SENT = "the request could not be recorded in the audit log ("
NOT_USED = "the answer could not be recorded in the audit log ("
CUT_OFF = "found still marked running when Mabillon started"  # pipeline.mark_stale_runs_stopped
NO_MODEL = "could not load "  # the model file of this computer (core/audit/_local_model.py)
# how a job says that the AI could not be set up (core/casework/jobs.py audit_job)
NOT_STARTED = "The audit did not start: "
_STOPPED_BY = re.compile(r"stopped by expert:(?P<who>.*) after \d+ of \d+ claims", re.S)
# the pauses only another cloud key, or a higher limit on this one, ends (core/llm/cloud.py)
_KEY_CAUSES = ("did not accept the cloud key", "refused this key", "spending limit")


# ---------------------------------------------------------------- what an audit stored


@dataclass(frozen=True)
class Line:
    """One claim of an audit (run_claims)."""

    claim_id: str
    state: str = "queued"  # queued, labeling, done or failed
    total: int | None = None  # the questions it needs; None until its records are looked up
    asked: int = 0
    calls: int = 0  # new ones: an answer saved from an earlier audit is no call


@dataclass(frozen=True)
class Audit:
    """One audit of the claims as its run recorded it; never a re-run of the rules alone."""

    id: str
    status: str
    started: str
    ended: str
    note: str
    rules: str
    config: dict
    lines: tuple[Line, ...]
    entries: tuple[dict, ...]  # the audit log's entry for each claim it finished

    @cached_property
    def split(self) -> bool:
        """Whether the log counts the irrelevant answers apart from those Mabillon could not use:
        audits before pipeline 0.2.4 logged one number for both."""
        return all("irrelevant_labels" in x for x in self.entries)

    @cached_property
    def unusable(self) -> dict[str, int]:
        """How many answers of the AI Mabillon could not use, for each claim that has some; before
        `split`, the irrelevant ones too. The log keeps a running total, so a claim's own number is
        what its entry adds."""
        out: dict[str, int] = {}
        before = 0
        for x in self.entries:
            now = int(x.get("dropped_labels") or 0)
            if now > before:
                out[str(x["claim_id"])] = now - before
            before = now
        return out

    @property
    def errored(self) -> list[str]:
        """The claims Mabillon's own code failed on, each left not tested (pipeline.ERRORED)."""
        return [
            str(x["claim_id"])
            for x in self.entries
            if str(x.get("not_tested") or "").startswith(pipeline.ERRORED)
        ]

    @property
    def paused(self) -> bool:
        return self.status == "failed" and self.note.startswith(
            (STOPPED_ANSWERING, NOT_SENT, NOT_USED)
        )

    @property
    def options(self) -> list[str]:
        """What it was started with beside or without the usual, by the names in OPTIONS."""
        reviewer = str((self.config.get("components") or {}).get("reviewer") or "none")
        on = {
            "ai_review": reviewer != "none" and not reviewer.startswith("eval."),  # no stand-in
            "label_all": bool(self.config.get("label_settled")),
            "no_challenge": "challenge" not in self.config,
        }
        return [name for name in OPTIONS if on[name]]


@dataclass(frozen=True)
class Ai:
    """The AI an audit asks."""

    cloud: bool
    model: str = ""
    effort: str = ""
    scripted: bool = False  # the demo case: its labels were written beforehand


def _runs(conn: sqlite3.Connection) -> list[tuple]:
    """Every audit's row with its settings read, the latest first."""
    rows = conn.execute(
        "SELECT id, status, started_at_utc, finished_at_utc, note, rule_version, config_json"
        " FROM pipeline_runs ORDER BY started_at_utc DESC, id DESC"
    )
    each = [(*r[:6], json.loads(r[6])) for r in rows]
    return [r for r in each if r[6].get("mode") != "rules_only"]


def _audit(conn: sqlite3.Connection, row: tuple) -> Audit:
    run_id, status, started, ended, note, rules, config = row
    lines = conn.execute(
        "SELECT claim_id, state, candidates_total, candidates_labeled, model_calls FROM run_claims"
        " WHERE pipeline_run_id = ? ORDER BY position",
        (run_id,),
    )
    return Audit(
        id=run_id,
        status=status,
        started=started,
        ended=ended or "",
        note=note or "",
        rules=rules,
        config=config,
        lines=tuple(Line(c, s, total, n or 0, m or 0) for c, s, total, n, m in lines),
        entries=tuple(pipeline.finished_claims(conn, run_id)),
    )


def _own(audit: Audit | None, job: jobs.Job) -> bool:
    """This audit is the one the job runs or ran. A job writes its run only once it reads the
    claims: until then, and when it never got there, the latest audit is an earlier one."""
    if audit is None:
        return False
    if audit.status == "running":
        return True
    try:
        return parse_utc(audit.started) >= job.started_at
    except UNREAD:
        return False


def _asks(config: dict) -> tuple | None:
    """What tells the AI of one run's settings from another's; None for the one on this
    computer."""
    on = config.get("cloud") or {}
    return (on.get("model"), on.get("effort")) if on.get("use") else None


def _ai(conn: sqlite3.Connection, audit: Audit | None, cloud: CloudChoice | None) -> Ai:
    """The AI of an audit as its run recorded it. A run of stand-ins records none, and a notice
    over the page says so: then, as for an audit that has no run yet, the case's own choice. Only
    an audit on Claude pauses."""
    config = audit.config if audit is not None else {}
    if pipeline.scripted_demo(config):
        return Ai(False, scripted=True)
    chosen = config.get("cloud") or {}
    if not chosen and (audit is None or config.get("fake")) and cloud is not None:
        chosen = cloud.record()
    if chosen.get("use") or (audit is not None and audit.paused):
        return Ai(True, str(chosen.get("model") or ""), str(chosen.get("effort") or ""))
    if audit is None or config.get("fake"):
        return Ai(False)
    row = conn.execute(
        "SELECT model_name FROM model_runs WHERE pipeline_run_id = ? AND purpose = 'stance'",
        (audit.id,),
    ).fetchone()
    return Ai(False, str(row[0]) if row is not None else "")


def _saved(conn: sqlite3.Connection, older: list[tuple], config: dict) -> frozenset[str]:
    """The claims that unfinished tries before this audit got through, with the same AI: their
    answers are in the case, so a resumed audit reads them in seconds."""
    ids = []
    for run_id, status, *_, theirs in older:
        if status == "completed":
            break
        if _asks(theirs) == _asks(config):
            ids.append(run_id)
    marks = ",".join("?" * len(ids))
    sql = f"SELECT claim_id FROM run_claims WHERE state = 'done' AND pipeline_run_id IN ({marks})"  # noqa: S608
    return frozenset(c for (c,) in conn.execute(sql, ids))


# ---------------------------------------------------------------- what the page reads, once


@dataclass(frozen=True)
class View:
    page: Page
    now: datetime
    job: jobs.Job | None
    running: bool  # it ran when the page began to read the case
    audit: Audit | None  # what the page is about; None when a job has not begun to read
    before: tuple | None  # the row of the latest finished audit older than that one
    lines: tuple[Line, ...]  # its claims, in the order they are read
    order: tuple[str, ...]  # the claims an audit started now would read
    st: S.Standing
    states: dict[str, ClaimState]  # the claims whose verdict on screen comes from this audit
    ai: Ai
    cloud: CloudChoice | None  # where the case's AI runs now
    saved: frozenset[str]  # the claims whose answers an earlier try of this audit saved
    names: dict[str, str]
    words: dict[str, str]  # each claim's own text
    opened: frozenset[str]

    @cached_property
    def done(self) -> tuple[Line, ...]:
        return tuple(x for x in self.lines if x.state == "done")

    @cached_property
    def at(self) -> Line | None:
        """The claim being read, or the one an audit left half read when it ended."""
        now = next((x for x in self.lines if x.state in ("labeling", "failed")), None)
        if now is None and self.running and self.audit is not None:
            now = next((x for x in self.lines if x.state == "queued"), None)  # between two claims
        return now

    @property
    def reads(self) -> Line | None:
        """The claim Stop waits for: the one being read, or the first when none is yet."""
        return self.at or next(iter(self.lines), None)

    @cached_property
    def waiting(self) -> tuple[ClaimState, ...]:
        """The claims this audit finished that need the examiner, the next one first."""
        return tuple(st for st in self.st.to_review if st.claim.id in self.states)

    def name(self, claim_id: str) -> str:
        return typed(self.names.get(claim_id, claim_id))

    def short(self, claim_id: str, otherwise: str) -> str:
        """The claim's name for a button; `otherwise` when it is too long for one."""
        name = self.names.get(claim_id, claim_id)
        return typed(name) if len(name) <= 14 else otherwise

    @cached_property
    def room(self) -> str:
        """The class of a list of claims whose names need more room than "¶10.1" does."""
        each = (self.names.get(x.claim_id, x.claim_id) for x in self.lines)
        return " long" if any(len(name) > 5 for name in each) else ""


def run_page(
    conn: sqlite3.Connection,
    page: Page,
    *,
    job: jobs.Job | None = None,
    order: Sequence[str] = (),
    cloud: CloudChoice | None = None,
    ready: Iterable[Ready] = (),
    opened: str = "",
    now: datetime | None = None,
) -> str:
    """job: the audit this screen started, running or over. order: the claims an audit started now
    would read, in the examiner's order. cloud: where the case's AI runs (core/casework/cloud.py).
    ready: the set-up lines (core/casework/cases.py readiness). opened: the folds the address
    keeps open, with commas between them."""
    # Asked once, before the case is read: the search a finished audit goes on with, if it does
    searching = job.searched if job is not None and job.running else None
    v = _read(conn, page, job, tuple(order), cloud, tuple(ready), opened, now or datetime.now(UTC))
    if v.running:
        title, body = _running(v)
    elif job is not None and not _own(v.audit, job):
        title, body = _not_started(v, job)
    elif v.audit is None:
        title, body = _none(v)
    elif v.audit.status == "completed":
        title, body = _finished(v, v.audit, searching)
    else:
        title, body = _unfinished(v, v.audit)
    return page.wrap(
        title,
        f"<div class='pg-run'>{body}</div>",
        format_notices(conn),
        refresh=REFRESH if (v.running or searching) and not v.opened else None,
    )


def _read(
    conn: sqlite3.Connection,
    page: Page,
    job: jobs.Job | None,
    order: tuple[str, ...],
    cloud: CloudChoice | None,
    ready: tuple[Ready, ...],
    opened: str,
    now: datetime,
) -> View:
    # Asked before the case is read, and once: an audit that ends in between has stored how it
    # ended by then. The other way round it would look broken off.
    running = job is not None and job.running
    rows = _runs(conn)
    audit = _audit(conn, rows[0]) if rows else None
    if running and not _own(audit, job):  # type: ignore[arg-type]
        audit = None  # nothing is read yet: what is stored is the audit before this one
    elif audit is not None and audit.status != "running":
        running = False  # its end is stored, and its job has only to wind up
    older = rows if audit is None else rows[1:]
    config = audit.config if audit is not None else {"cloud": cloud.record() if cloud else None}
    st = S.standing(conn, ready, busy=running)
    shown = st.run if st.run is not None else {}
    mine = audit is not None and audit.id in (shown.get("run_id"), shown.get("evidence_from_run"))
    lines = audit.lines if audit is not None else tuple(Line(c) for c in order)
    names = {x.claim.id: x.name for x in st.states}
    words = {x.claim.id: x.claim.text for x in st.states}
    if any(x.claim_id not in names for x in lines):  # a claim taken out of the case since
        for c, para, text in conn.execute("SELECT id, paragraph_id, text FROM claims").fetchall():
            if c not in names:
                names[c], words[c] = claim_name(conn, c, para), text
    return View(
        page=page,
        now=now,
        job=job,
        running=running,
        audit=audit,
        before=next((r for r in older if r[1] == "completed"), None),
        lines=lines,
        order=order,
        st=st,
        states={x.claim.id: x for x in st.states if x.decision is not None} if mine else {},
        ai=_ai(conn, audit, cloud),
        cloud=cloud,
        saved=_saved(conn, older, config),
        names=names,
        words=words,
        opened=frozenset(opened.split(",")) & frozenset(FOLDS),
    )


# ---------------------------------------------------------------- times


def _hm(at: datetime | str, *, seconds: bool = False) -> str:
    """The time of day on this computer's clock, held on one line."""
    return k.clock(at, seconds=seconds).rpartition(", ")[2].replace(" ", "&nbsp;")


def _until(now: datetime, minutes: int) -> str:
    """The time so many minutes from now, to the nearest minute, with its day when not today."""
    end = (now + timedelta(minutes=minutes, seconds=30)).astimezone()
    days = (end.date() - now.astimezone().date()).days
    day = "" if not days else " tomorrow" if days == 1 else f" on {k.day(end)}"
    return f"{_hm(end)}{day}"


def _ended(v: View, audit: Audit) -> str:
    """When the audit ended, as words after "Paused": the day too when it was not today."""
    same = k.day(audit.ended) == k.day(v.now)
    return f"at {_hm(audit.ended)}" if same else f"on {k.day(audit.ended)} at {_hm(audit.ended)}"


def _rate(cloud: bool, job: jobs.Job | None = None) -> tuple[float, str]:
    """Seconds for one question to the AI an audit asks, and where the number comes from: this
    audit's own, once it has asked a few; else the cloud model's, or this computer's."""
    measured = job.seconds_per_call() if job is not None else None
    if measured:
        return measured, "measured in this audit"
    return (jobs.CLOUD_SECONDS_PER_CALL, "") if cloud else jobs.seconds_per_call()


def _rough(source: str) -> str:
    other = "not this computer" in source
    return "a rough estimate from another computer" if other else "a rough estimate"


def _about(seconds: float) -> str:
    """ "About 20 min": the start of a sentence."""
    words = jobs.duration(seconds)
    return words[:1].upper() + words[1:]


# ---------------------------------------------------------------- the parts of several states


def _head(words: str, action: str = "", *, you: bool = False) -> str:
    return k.head("Audit progress", PURPOSE, k.state(words, action, you=you) if words else "")


def _review(v: View, primary: bool = False) -> str:
    """The button that opens the next claim that needs the examiner; "" when none does."""
    if not v.waiting:
        return ""
    st = v.waiting[0]
    return k.button(S.claim_href(st), f"Review {v.short(st.claim.id, 'the next claim')}", primary)


def _pill(st: ClaimState) -> str:
    """The claim's status with its whole label (the Claims list shortens three of them)."""
    return (
        f"<span class='verdict {_vcls(st)}'>{icon(_verdict_icon(st))}"
        f"<span class='w'>{e(st.label)}</span></span>"
    )


def _records(st: ClaimState, stance: Stance | None = None) -> int:
    """The records that wait on the examiner on this claim, or those read one way; one that backs
    two parts of the claim is one record."""
    return len({x.record_id for x in S.open_items(st) if stance in (None, x.stance)})


def _need(n: int) -> str:
    return "needs" if n == 1 else "need"


def _place(v: View, x: Line) -> tuple[str, str]:
    """Where the audit is with a claim: the piece's class in the bar, and the words."""
    if x.state == "done":
        return "done", "done"
    if x is v.at:
        return "now", "being read now" if v.running else "stopped here, starts over"
    return "", "to come"


def _progress(v: View, left: str, foot: str, now: str = "") -> str:
    """How far the audit is: the count, one bar with a piece for each claim, what is read now and
    what can be done about it."""
    done, total = len(v.done), len(v.lines)
    bar = _marks(v) if total > MANY else _strip(v)
    return (
        "<section class='k-card' aria-label='Progress'>"
        f"<div class='rn-top'><p class='rn-count'>{done} of {k.count(total, 'claim')} done</p>"
        f"<p class='rn-left'>{left}</p></div>"
        f"{bar}{now}<div class='rn-foot'>{foot}</div></section>"
    )


def _strip(v: View) -> str:
    """The claims as one bar, each piece named under it; a finished one opens its claim."""
    pieces = []
    for x in v.lines:
        cls, what = _place(v, x)
        name, plain = v.name(x.claim_id), e(v.names.get(x.claim_id, x.claim_id))
        said = f"{name}<span class='vh'> {what}</span>"
        if cls == "done":
            href = e(link("/claim", id=x.claim_id))
            pieces.append(f"<li class='done'><a href='{href}' title='{plain}'>{said}</a></li>")
        elif cls == "now":
            pieces.append(
                f"<li class='now' aria-current='step'>{_asked_bar(x, plain)}"
                f"<span title='{plain}'>{said}</span></li>"
            )
        else:
            pieces.append(f"<li><span title='{plain}'>{said}</span></li>")
    n = len(v.lines)
    return (
        f"<ol class='rn-strip{v.room}' aria-label='"
        f"{f'The {n} claims' if n != 1 else 'The claim'}, in the order the audit reads them'>"
        f"{''.join(pieces)}</ol>"
    )


def _asked_bar(x: Line, name: str) -> str:
    if not x.total:  # its records are still being looked up, so nothing can be counted
        return "<progress max='1' value='0' aria-hidden='true'></progress>"
    return (
        f"<progress max='{x.total}' value='{x.asked}' aria-label='Questions asked for {name}'>"
        f"{x.asked} of {x.total}</progress>"
    )


def _marks(v: View) -> str:
    """The bar of a long audit: a small mark for each claim, its name under the pointer. A screen
    reader hears one line; the claims are named in the list below."""
    marks, left = [], 0
    for x in v.lines:
        cls, what = _place(v, x)
        left += not cls
        name = e(v.names.get(x.claim_id, x.claim_id))
        marks.append(f"<span{f' class={cls}' if cls else ''} title='{name}: {what}'></span>")
    said = [f"{len(v.done)} done"]
    if v.at is not None:
        said.append(f"{v.names.get(v.at.claim_id, v.at.claim_id)} {_place(v, v.at)[1]}")
    said.append(f"{left} to come")
    label = f"{len(v.lines)} claims: {k.listed(said)}"
    return f"<div class='rn-marks' role='img' aria-label='{e(label)}'>{''.join(marks)}</div>"


# ---------------------------------------------------------------- while it runs


def _running(v: View) -> tuple[str, str]:
    done, total, need = len(v.done), len(v.lines), len(v.waiting)
    waits = f"{k.count(need, 'claim')} already {_need(need)} you."
    lead = (
        f"The audit stops after {v.name(v.reads.claim_id)}."
        if _stopping(v) and v.reads is not None
        else "The audit is running."
        if done
        else "The audit has started."
    )
    return f"{done} of {total} done", (
        _head(
            f"{lead} {waits if need else 'Nothing needs you yet.'}", _review(v, True), you=need > 0
        )
        + _progress(v, _left(v), _foot(v), _now(v))
        + _awake(v)
        + f"<div class='k-aside'>{_meanwhile(v)}{_so_far(v)}</div>"
        + _folds(v)
    )


def _stopping(v: View) -> bool:
    """Stop was pressed and there is a claim left to stop before: on the last one the audit just
    ends (core/casework/jobs.py audit_job)."""
    return v.job is not None and v.job.stop.is_set() and len(v.done) + 1 < len(v.lines)


def _on_this(v: View) -> float:
    """The seconds the claim being read still takes: the questions left on it, or as many as a
    claim usually needs while its records are looked up; 0 for one whose answers are saved."""
    x = v.reads
    if x is None or x.claim_id in v.saved:
        return 0
    asks = jobs.CALLS_PER_CLAIM if x.total is None else max(x.total - x.asked, 0)
    return asks * _rate(v.ai.cloud, v.job)[0]


def _left(v: View) -> str:
    """How long it will still take, and when it should end: both rough. A claim whose answers are
    saved takes seconds, so it does not count."""
    rate, source = _rate(v.ai.cloud, v.job)
    if _stopping(v):
        seconds = _on_this(v)
        if not seconds:
            return "It stops when this claim is done"
        return f"It stops in {jobs.duration(seconds)} <small>{_rough(source)}</small>"
    togo = sum(1 for x in v.lines if x.state != "done" and x.claim_id not in v.saved)
    seconds = max(_on_this(v), jobs.estimate_seconds(togo, rate))
    minutes = max(1, round(seconds / 60))
    return (
        f"{_about(seconds)} left, <span>until around {_until(v.now, minutes)}</span> "
        f"<small>{_rough(source)}</small>"
    )


def _now(v: View) -> str:
    """What the audit does at this moment: the claim it reads and how far, or what comes first."""
    job, x = v.job, v.at
    if job is None or (x is None and v.audit is not None):
        return ""
    if x is None:
        check = job.hashed if job.check is None else None
        if check is None:
            return "<div class='rn-now'><p><b>Getting ready to read the first claim</b></p></div>"
        return (
            "<div class='rn-now'><p><b>Checking that the AI model file is the right one: "
            f"{check[0] * 100 // max(check[1], 1)}%</b></p><p class='rn-how'>Mabillon compares "
            "the file's SHA-256 with the one it was set up with. The first claim comes after "
            "that.</p></div>"
        )
    asked = (
        "looking up its phone records"
        if x.total is None
        else "with no question for the AI"
        if not x.total
        else f"{x.asked} of {k.count(x.total, 'question')} asked"
    )
    again = (
        "<p class='rn-how'>It was done before the audit stopped. Its answers are saved, so it "
        "takes seconds.</p>"
        if x.claim_id in v.saved
        else ""
    )
    return (
        f"<div class='rn-now'><p><b>Now on {v.name(x.claim_id)}</b>, {asked}</p>"
        f"<p>{q(v.words.get(x.claim_id, ''))}</p>{again}<p class='rn-how'>{_how(v.ai)}</p></div>"
    )


def _how(ai: Ai) -> str:
    """How the AI and the rules share the work."""
    named = f"{e(ai.model)}, " if ai.model else ""
    who = (
        f"Claude ({named}in the cloud)"
        if ai.cloud
        else f"the AI on this computer{f' ({e(ai.model)})' if ai.model else ''}"
    )
    stops = (
        " If Claude stops answering, the audit pauses: no other AI fills in." if ai.cloud else ""
    )
    return (
        f"Each question asks {who} whether one phone record supports a part of the claim or goes "
        f"against it. Fixed rules, not the AI, then set the claim's status.{stops}"
    )


def _foot(v: View) -> str:
    """Stop, with what it costs, and when the page last looked."""
    x = v.reads
    if x is None:
        return ""
    name = v.short(x.claim_id, "this claim")
    seconds = _on_this(v)
    takes = f", {jobs.duration(seconds)}" if seconds else ""
    if len(v.done) + 1 >= len(v.lines):
        way = (
            f"<p>{v.name(x.claim_id)} is the last claim. The audit ends when it is done{takes}.</p>"
        )
    elif _stopping(v):
        way = (
            f"<p>Stop is pressed. It finishes {name} first{takes}. Finished claims are kept, and "
            "you can resume.</p>"
        )
    else:
        way = v.page.form(
            "/audit/stop",
            f"<button type='submit'>Stop after {name}</button><small>It finishes {name} first"
            f"{takes}. Finished claims are kept, and you can resume.</small>",
            "rn-act",
            "/run",
        )
    at = f"Updated {_hm(v.now, seconds=True)}"
    looks = (
        f"{at}. It holds still while a list below is open."
        if v.opened
        else f"{at}, again every {REFRESH} seconds"
    )
    return f"{way}<p>{looks}</p>"


def _awake(v: View) -> str:
    if v.job is None or v.job.awake != NOT_HELD:
        return ""
    return k.note(
        "<p><b>Turn off sleep on this computer until the audit ends.</b> Mabillon could not keep "
        "it awake.</p>",
        "you",
    )


def _meanwhile(v: View) -> str:
    """What to know and to do while it runs. Closing Mabillon stops the audit (ui/window.py); a
    closed lid puts the computer to sleep whatever Mabillon asks of it (core/casework/awake.py);
    what is locked is NEEDS_NO_JOB in ui/app.py."""
    held = v.job is not None and v.job.awake and v.job.awake != NOT_HELD
    confirm = any(st.contradiction_found for st in v.waiting)
    rows = [
        "<b>You can leave this page.</b> The audit goes on, and every page shows how far it is.",
        "<b>Keep Mabillon and the laptop open.</b> Closing either one stops the audit.",
        "<b>This computer stays awake.</b> Mabillon keeps it from going to sleep by itself."
        if held
        else "",
        "<b>Lock your screen if you walk away.</b> The case stays unlocked while the audit runs.",
        "<b>Your decisions are saved now.</b> They count when you re-run the verdicts, after the "
        "audit." + (" Only confirming a contradiction waits until it ends." if confirm else ""),
        "<b>Files, claims, and who used each phone or account</b> are locked until it ends.",
    ]
    items = "".join(f"<li>{x}</li>" for x in rows if x)
    return (
        "<section class='rn-side' aria-labelledby='while'><h2 id='while'>While it runs</h2>"
        f"<ul class='rn-do'>{items}</ul></section>"
    )


def _so_far(v: View) -> str:
    """The claims that are done, each with where it stands and what it asks of the examiner."""
    if not v.done:
        still = (
            f" Claims still shows the audit of {k.day(v.before[2])}."
            if v.before is not None
            else ""
        )
        return (
            "<section class='rn-main' aria-label='Done so far'>"
            + k.empty(
                "No claim is done yet",
                "Each one appears here when it is done, and you can review it at once. Until then "
                "you can type in the government's exhibits, or see what the document leaves out "
                f"around its quotes.{still}",
                f"<div class='k-acts'>{k.button('/exhibits', 'Add an exhibit')}"
                "<a href='/selection'>Quoted messages</a></div>",
            )
            + "</section>"
        )
    each = [v.states[x.claim_id] for x in v.done if x.claim_id in v.states]
    waits = {st.claim.id for st in v.waiting}
    n = len(waits)
    # a claim the code checks alone support is Supported without a record accepted
    held = any(_verdict_group(st) == "sup" for st in each)
    counts = (
        "What the AI read as support counts only once you accept its records."
        if held
        else "Nothing counts as support until you accept its records."
    )
    line = f"{n} {_need(n)} you. {counts}" if n else f"None needs you yet. {counts}"
    shown = each
    if len(each) > MANY:
        first = [st for st in each if st.claim.id in waits] or each
        shown = first[:MANY]
        line += f" These are the first {len(shown)}{' that do' if n else ''}."
    rows = "".join(
        f"<li><a href='{e(S.claim_href(st))}'>{typed(st.name)}</a>{q(st.claim.text)}"
        f"<div class='rn-st'>{_pill(st)}{_under(st, st.claim.id in waits)}</div></li>"
        for st in shown
    )
    return (
        "<section class='rn-main' aria-labelledby='done'>"
        + k.group(
            "Done so far", len(v.done), line, end="<a href='/claims'>All claims</a>", id="done"
        )
        + f"<ul class='k-claims rn-done{v.room}'>{rows}</ul></section>"
    )


def _under(st: ClaimState, waits: bool) -> str:
    """The line under a finished claim's status: what it asks, else what it rests on."""
    if waits:
        words = _to_do(st)
    elif st.decided_after_run:
        words = "Your decisions are saved"
    elif st.css == "v-con":
        words = _by(st)[:1].upper() + _by(st)[1:]
    elif st.css == "v-supchk":
        words = "Nobody has confirmed it"
    else:
        words = ", ".join(topic for topic, _ in st.explain_lines())
    return f"<small>{e(words)}</small>" if words else ""


def _to_do(st: ClaimState) -> str:
    """What a finished claim asks: records to review, and the near misses to answer."""
    n = _records(st)
    if not n:
        return S.ask(st)
    return k.listed(x for x in (f"{k.count(n, 'record')} to review", S.near_misses(st)) if x)


def _by(st: ClaimState) -> str:
    """What a Contradicted verdict rests on."""
    return k.listed(f"by {words}" for words in grounds(st))


# ---------------------------------------------------------------- paused, stopped, ended early


def _after(v: View) -> str:
    """ "after 6 of 20 claims"."""
    if not v.done:
        return "before its first claim was done"
    return f"after {len(v.done)} of {k.count(len(v.lines), 'claim')}"


def _unfinished(v: View, audit: Audit) -> tuple[str, str]:
    """An audit that ended before its last claim. Every finished claim is kept, and the audit can
    go on from there."""
    if audit.paused and not _moved(v, audit):
        return "Audit paused", _paused(v, audit)
    by = _STOPPED_BY.fullmatch(audit.note)
    cause = "" if by is not None or audit.paused else _cause(v, audit)
    if by is not None:
        who = "You" if by["who"] == v.page.expert else typed(by["who"])
        words = f"{who} stopped the audit {_after(v)}."
    else:
        words = f"The audit {'is paused' if audit.paused else 'stopped'} {_after(v)}."
    action, note = _go_on(v, audit)
    togo = _togo(v, audit)
    seconds, source = _takes(togo, _next_cloud(v, audit))
    again = "to read again" if _moved(v, audit) else "left"
    return "Audit paused" if audit.paused else "Audit stopped", (
        _head(words, action, you=True)
        + (k.note(cause, "err") if cause else "")
        + note
        + _progress(
            v,
            f"{togo} {again}, {jobs.duration(seconds)} <small>{_rough(source)}</small>",
            _wait_here(v),
        )
        + k.note(
            "<p>To change files, claims or phone users, open <a href='/setup'>Set up and run</a> "
            "before you resume.</p>"
        )
        + _folds(v)
    )


def _cause(v: View, audit: Audit) -> str:
    """Why an audit nobody stopped ended early; what the log holds of it is in the last fold."""
    more = ""
    if audit.note == CUT_OFF or (audit.status == "running" and v.job is None):
        why = "Mabillon closed, or this computer shut down, while the audit ran."
    elif audit.note.startswith(jobs.CASE_CLOSED):
        why = "The case closed while the audit ran."
    elif audit.note.startswith(NO_MODEL):
        why = "Mabillon could not load the AI model file on this computer."
        more = f" Check it in <a href='{S.HREF[S.AI]}'>step {S.AI} of Set up and run</a> first."
    else:
        why = "An error ended the audit."
        more = (
            " If it happens again, <a href='/help#bug-report'>send a bug report</a>. The error's "
            "own words are in the last list on this page."
        )
    return f"<p><b>{why}</b> {_kept(v)}{more}</p>"


def _kept(v: View) -> str:
    """What is not lost, and the one claim that starts over."""
    done = len(v.done)
    kept = [
        ""
        if not done
        else "The finished claim is kept."
        if done == 1
        else f"The {done} finished claims are kept.",
        f"{v.name(v.at.claim_id)} starts over when you resume." if v.at is not None else "",
    ]
    return " ".join(x for x in kept if x)


def _moved(v: View, audit: Audit) -> bool:
    """The case asks another AI now than this audit did. A case whose AI cannot run has not moved:
    its set-up line says what to fix. Stand-ins record no AI, but only an audit on Claude pauses."""
    if v.cloud is None or not v.st.done(S.AI):
        return False
    now = _asks({"cloud": v.cloud.record()})
    if "cloud" not in audit.config:
        return audit.paused and now is None
    return _asks(audit.config) != now


def _next_cloud(v: View, audit: Audit) -> bool:
    """Whether the audit, once resumed, asks Claude."""
    return v.cloud.use if v.cloud is not None and _moved(v, audit) else v.ai.cloud


def _togo(v: View, audit: Audit) -> int:
    """How many claims a resumed audit asks about: every one for another AI, since one case never
    mixes two; else those without saved answers, and those reworded since."""
    if _moved(v, audit):
        return len(v.order)
    saved = v.saved | {x.claim_id for x in v.done}
    again = {c for c, st in v.states.items() if st.edited_after_run}
    return sum(1 for c in v.order if c not in saved or c in again)


def _takes(claims: int, cloud: bool) -> tuple[float, str]:
    """The time so many claims take, in seconds, and where the speed comes from."""
    rate, source = _rate(cloud)
    return jobs.estimate_seconds(claims, rate), source


def _wait_here(v: View) -> str:
    """What can be done with the finished claims while the audit waits."""
    done, n = len(v.done), len(v.waiting)
    close = "close Mabillon: the audit waits here."
    if not done:
        said = f"You can {close}"
    elif not n:
        which = "The finished claim needs" if done == 1 else "The finished claims need"
        said = f"{which} nothing from you now. You can {close}"
    else:
        which = (
            "The finished claim needs"
            if done == 1
            else f"All {done} finished claims need"
            if n == done
            else f"{n} of the {done} finished claims {_need(n)}"
        )
        said = f"{which} you. You can review {'it' if n == 1 else 'them'} now, or {close}"
    return f"<div class='rn-act'>{_review(v)}<small>{said}</small></div>"


def _blocked(v: View) -> tuple[str, str] | None:
    """What has to be done before any audit can start: the button that leads there, and why."""
    if not v.page.expert:
        return (
            k.button("/", "Enter your name", True),
            "Enter your name. It is recorded with every audit you start.",
        )
    unmet = [r for r in v.st.ready if not r.ok and not r.acknowledge]
    if not unmet:
        return None
    step = S._READY[unmet[0].step]
    waits = step == S.CLAIMS and v.st.undecided
    why = f"{v.st.undecided_wait}." if waits else e(unmet[0].text)
    return k.button(S.HREF[step], f"Go to step {step}, {S.STEPS[step]}", True), why


def _resume(v: View, audit: Audit) -> tuple[str, str]:
    """The form that goes on with the audit under the options it was started with, and the words to
    show above it: a phone without a named user needs the examiner's word, as on Set up."""
    unnamed = next((r for r in v.st.ready if not r.ok and r.acknowledge), None)
    tick = (
        f"<p><label><input type='checkbox' name='{e(unnamed.acknowledge)}' value='1' required> "
        "Run without it: I accept that checks on who sent a message may come back inconclusive."
        "</label></p>"
        if unnamed is not None
        else ""
    )
    words = (
        "Resume the audit"
        if not _moved(v, audit)
        else "Start again with Claude"
        if _next_cloud(v, audit)
        else "Start again on this computer"
    )
    form = v.page.form(
        "/audit/start",
        "".join(f"<input type='hidden' name='{name}' value='1'>" for name in audit.options)
        + f"{tick}<button type='submit' class='primary'>{words}</button>",
        "rn-go",
        "/run",
    )
    return form, "" if unnamed is None else (
        f"<p>{e(unnamed.text)} <a href='{S.HREF[S.PHONES]}'>Say who used it</a>, or:</p>"
    )


def _go_on(v: View, audit: Audit) -> tuple[str, str]:
    """The head's button that resumes the audit, and the notice under it when something has to be
    known or done first."""
    blocked = _blocked(v)
    if blocked is not None:
        button, why = blocked
        return button, k.note(f"<p><b>The audit cannot resume yet.</b> {why}</p>", "you")
    form, first = _resume(v, audit)
    moved = ""
    if _moved(v, audit):
        seconds, source = _takes(len(v.order), _next_cloud(v, audit))
        where = "to Claude" if _next_cloud(v, audit) else "to this computer"
        head = f"This case has moved {where} since."
        if _next_cloud(v, audit) and _asks(audit.config) is not None:
            head = "This case uses another Claude model now."  # as ui/setup_run.py says it
        takes = f"{jobs.duration(seconds)} by {_rough(source)}"
        moved = (
            f"<p><b>{head}</b> The audit reads all "
            f"{k.count(len(v.order), 'claim')} again, {takes}: one case never mixes two AIs. Your "
            f"{S.KEPT}. They count where the two AIs agree.</p>"
        )
    if first:
        return "", k.note(f"{moved}{first}{form}", "you")
    return form, k.note(moved) if moved else ""


# ---------------------------------------------------------------- paused: two ways on


def _paused(v: View, audit: Audit) -> str:
    """Claude stopped answering. The examiner asks it again, or moves the whole case to the AI on
    this computer; neither happens by itself."""
    blocked = _blocked(v)
    return (
        _head(f"The audit is paused {_after(v)}. Choose how to go on.", you=True)
        + k.note(_why_paused(v, audit.note), "err")
        + (k.note(f"<p><b>It cannot resume yet.</b> {blocked[1]}</p>", "you") if blocked else "")
        + f"<div class='rn-ways'>{_ask_again(v, audit, blocked)}{_switch(v)}</div>"
        + _progress(v, f"Paused {_ended(v, audit)}", _wait_here(v))
        + _folds(v)
    )


def _why_paused(v: View, note: str) -> str:
    """The pause in plain words. The run's note (core/llm/cloud.py plain_failure) says what
    happened, then what to do, then in brackets what support needs; whole in the last fold."""
    kept = "No other AI filled in" + (
        "."
        if not v.done
        else ", and the finished claim is kept."
        if len(v.done) == 1
        else f", and the {len(v.done)} finished claims are kept."
    )
    disk = "Check that the disk is not full and that no other program holds the case's file."
    if note.startswith(NOT_SENT):
        why = "Mabillon could not write to the case's audit log, so it sent Claude nothing more."
        return f"<p><b>{why}</b> {disk} {kept}</p>"
    if note.startswith(NOT_USED):
        why = (
            "Mabillon could not write Claude's answer to the case's audit log, so it was not used."
        )
        return f"<p><b>{why}</b> {disk} {kept}</p>"
    said = note.removeprefix(STOPPED_ANSWERING).removeprefix(":").strip()
    said = re.sub(r"\s*\([^()]*\)$", "", said)
    if said.startswith("the cloud call failed"):  # then the service's own words, if it gave any
        what, _, answer = said.partition(": ")
        todo = f" The answer was: {q(answer)}." if answer else ""
    else:
        what, _, fix = said.partition("; ")
        fix = fix.removesuffix(", then resume")
        todo = f" {e(fix[:1].upper() + fix[1:])}." if fix else ""
    head = f"Claude stopped answering{f': {e(what)}' if what else ''}."
    return f"<p><b>{head}</b>{todo} {kept}</p>"


def _ask_again(v: View, audit: Audit, blocked: tuple[str, str] | None) -> str:
    n, done = _togo(v, audit), len(v.done)
    seconds, source = _takes(n, True)
    over = f" {v.name(v.at.claim_id)} starts over." if v.at is not None else ""
    key = any(x in audit.note for x in _KEY_CAUSES) or (v.cloud is not None and not v.cloud.use)
    other = model_name(NEEDS_NO_APPROVAL)
    facts = [
        ("Reads", f"{'The one claim' if n == 1 else f'The {n} claims'} left.{over}"),
        ("Takes", f"{_about(seconds)}, {_rough(source)}"),
        ("Sends", "Questions to Anthropic, as before"),
        (
            "Needs",
            "A cloud key that works. <a href='/setup?open=model#cloud'>Change the key</a>"
            if key
            else "Anthropic's approval of this account for this model"
            if f"{other} {NOT_APPROVED}" in audit.note  # the other model is the one refused
            else "Anthropic's approval of this account for this model, or <a "
            f"href='/setup?open=model#claude'>choose {other}</a>"
            if NOT_APPROVED in audit.note
            else "An internet connection",
        ),
        (
            "Keeps",
            "Your decisions"
            if not done
            else "The finished claim and your decisions"
            if done == 1
            else f"The {done} finished claims and your decisions",
        ),
    ]
    if blocked is not None:
        act = blocked[0]
    else:
        form, first = _resume(v, audit)
        act = f"{first}{form}"
    return _way("Try Claude again", facts, act)


def _switch(v: View) -> str:
    n = len(v.order)
    seconds, source = _takes(n, False)
    facts = [
        (
            "Reads",
            f"{'The claim' if n == 1 else f'All {n} claims'}{' again' if v.done else ''}. "
            "One case never mixes two AIs.",
        ),
        ("Takes", f"{_about(seconds)}, {_rough(source)}"),
        ("Sends", "Nothing more to Anthropic"),
        ("Needs", _model_file()),
        ("Keeps", "Your decisions. They count where the two AIs agree."),
    ]
    act = (
        k.button(S.HREF[S.AI], "Switch to this computer")
        + f"<small>Opens step {S.AI} of Set up and run. Nothing starts yet.</small>"
    )
    return _way("Switch this case to this computer", facts, act)


def _way(title: str, facts: list[tuple[str, str]], act: str) -> str:
    return (
        f"<section class='k-card'><h2>{title}</h2>{k.facts(facts)}<div class='rn-act'>{act}</div>"
        "</section>"
    )


def _model_file() -> str:
    try:
        size = load_config().path.stat().st_size
    except (ModelConfigError, OSError):
        return "The AI model file, about 9 GB. This computer does not have it yet."
    return f"The AI model file on this computer, {max(1, round(size / 1e9))} GB"


# ---------------------------------------------------------------- it did not start, or never ran


def _none(v: View) -> tuple[str, str]:
    """No audit on this case yet. The button opens the set-up step that comes next."""
    return "Audit progress", _head("") + k.empty(
        "No audit has run on this case",
        "While one runs, this page shows how far it is and which claims are done. When it ends, "
        "where every claim stands and what to do next.",
        k.button(S.HREF[v.st.next_step], "Go to Set up", True),
    )


def _not_started(v: View, job: jobs.Job) -> tuple[str, str]:
    """The job ended before it read a claim. An audit from before it stays as it was, below."""
    check, step = job.check, S.AI
    if check is not None and not check.ok:
        lines = "".join(
            f"<li>{f'<b>{value(m)}</b>' if level == 'fail' else value(m)}</li>"
            for level, m in check.lines
        )
        why = (
            "<p><b>The AI model on this computer failed its check, so no claim was read.</b> Once "
            f"it is fixed, check it again in step {S.AI} of Set up and run, then start the audit."
            f"</p><ul>{lines}</ul>"
        )
    else:
        # the AI is not set up right, or an error Mabillon did not expect
        said = job.message.removeprefix(NOT_STARTED)
        step = S.AI if said != job.message else S.AUDIT
        why = (
            f"<p><b>{value(said[:1].upper() + said[1:])}</b> No claim was read. If it happens "
            "again, <a href='/help#bug-report'>send a bug report</a>.</p>"
        )
    earlier = ""
    if v.audit is not None:
        earlier = k.group(
            "The audit before this one",
            line=f"From {e(k.clock(v.audit.started, seconds=False))}, {len(v.done)} of "
            f"{k.count(len(v.lines), 'claim')} done. They stand as they did.",
            end="<a href='/claims'>See all claims</a>",
        ) + _folds(v)
    return "Audit did not start", (
        _head(
            "The audit did not start.",
            k.button(S.HREF[step], f"Go to step {step}, {S.STEPS[step]}", True),
            you=True,
        )
        + k.note(why, "err")
        + earlier
    )


# ---------------------------------------------------------------- finished


def _searching(v: View, at: tuple[int, int]) -> str:
    """The claim search (core/audit/claim_search.py), which begins once every verdict is stored:
    how far it is, what it is for, and how to stop it. No time is given: how many replies a
    claim's search takes was never measured."""
    done, total = at
    stopping = v.job is not None and v.job.stop.is_set()
    way = (
        "<p>Stop is pressed. It finishes the claim it is on first.</p>"
        if stopping
        else v.page.form(
            "/audit/stop",
            "<button type='submit'>Stop after the current claim</button><small>Every verdict and "
            "every finished search is kept.</small>",
            "rn-act",
            "/run",
        )
    )
    return (
        "<section class='k-card' aria-label='Searching the records'><div class='rn-top'>"
        f"<p class='rn-count'>{done} of {k.count(total, 'claim')} searched</p></div>"
        f"<div class='rn-strip'><progress max='{total}' value='{done}' aria-label='Claims "
        f"searched'>{done} of {total}</progress></div><div class='rn-now'><p class='rn-how'>For "
        "each claim the rules left Unproven, the AI looks for what the records show. It changes no "
        "verdict.</p></div>"
        f"<div class='rn-foot'>{way}<p>Updated {_hm(v.now, seconds=True)}</p></div></section>"
        + _awake(v)
    )


def _searched(v: View) -> str:
    """How the claim search of the audit this screen ran ended; "" when there was none."""
    if v.job is None or v.job.running or v.job.searched is None:
        return ""
    return k.note(f"<p>{e(v.job.message)}</p>", "" if v.job.state == "done" else "you")


def _finished(v: View, audit: Audit, searching: tuple[int, int] | None = None) -> tuple[str, str]:
    if v.st.empty:
        return "Audit finished", (
            _head("")
            + k.empty(
                "This case has no claims left",
                "Every claim this audit read was removed after it. Put one back, or add one "
                "yourself, then run the audit again.",
                k.button(S.HREF[S.CLAIMS], "Go to Claims in Set up", True),
            )
            + _folds(v)
        )
    n = len(v.st.states)
    title = "Where the claim stands" if n == 1 else f"Where the {n} claims stand"
    words, action = _what_now(v)
    if searching is not None:  # what changes the case waits until the job ends
        words, action = "Every verdict is done. Mabillon is searching the records.", ""
    rerun = ""
    if v.st.run is not None and v.st.run.get("mode") == "rules_only":
        at = e(k.clock(str(v.st.run["started_at_utc"]), seconds=False))
        rerun = k.limit(f"With the decisions made before the verdicts were re-run on {at}.")
    return "Audit finished", (
        _head(words, action, you=searching is None and v.st.next_step != S.SAVE)
        + (_searching(v, searching) if searching is not None else _searched(v))
        + "<div class='k-aside'><section class='rn-main' aria-labelledby='stand'>"
        f"<h2 id='stand'>{title}</h2>{rerun}{_stand(v)}{_errored(v, audit)}"
        f"{_unusable(v, audit)}</section>"
        "<section class='rn-side' aria-labelledby='next'><h2 id='next'>What happens next</h2>"
        f"{_steps(v)}</section></div>" + _folds(v)
    )


def _what_now(v: View) -> tuple[str, str]:
    """The next step in words, with its button (ui/standing.py next_step)."""
    st, see = v.st, "<a href='/claims'>See all claims</a>"
    done = "The audit is finished"
    if st.next_step == S.REVIEW:
        n = len(st.to_review)
        return f"{done}. {k.count(n, 'claim')} {_need(n)} you.", _review(v, True) + see
    if st.next_step == S.RERUN:
        form = v.page.form(
            "/redecide",
            "<button type='submit' class='primary'>Re-run verdicts</button>",
            "",
            "/run",
        )
        return (
            f"{done}. Your latest decisions are not in the verdicts yet.",
            (form if v.page.expert else k.button("/", "Enter your name", True)) + see,
        )
    if st.next_step == S.CONFIRM and st.next_claim is not None:
        n = len(st.to_confirm)
        settled = "no claim waits for a decision" if st.open_records else "every record is decided"
        return (
            f"{done} and {settled}. {k.count(n, 'verdict')} "
            f"{'waits' if n == 1 else 'wait'} for you to confirm {'it' if n == 1 else 'them'}.",
            k.button(f"{S.claim_href(st.next_claim)}#verdict", "Confirm the next verdict", True)
            + see,
        )
    if st.next_step == S.SAVE:
        return (
            f"{done} and every verdict is confirmed.",
            k.button(S.HREF[S.SAVE], "Go to the report", True) + see,
        )
    if st.next_step == S.CLAIMS:
        go = k.button(S.HREF[S.CLAIMS], "Check the claims", True)
        return f"{done}. {st.undecided_wait}.", go + see
    if st.zones:
        return (
            f"{done}. {e(st.why_again)}",
            k.button(S.ZONES, zone_question.go(st.zones), True) + see,
        )
    return (
        f"{done}. {e(st.why_again)} Run it again.",
        k.button(S.HREF[S.AUDIT], "Go to Run the audit", True) + see,
    )


def _stand(v: View) -> str:
    """Every claim under the status it carries: how many, what the status means, which claims. A
    status whose claims need the examiner comes first, the one of the next claim on top; then the
    verdicts in the order Claims lists them."""
    turn = {st.claim.id: n for n, st in enumerate(v.st.to_review)}
    verdicts = [g for g, _ in VERDICT_GROUPS]
    groups: dict[str, list[ClaimState]] = {}
    for st in sorted(v.st.states, key=lambda x: claim_sort_key(x.claim.id)):
        groups.setdefault(st.label, []).append(st)

    def place(each: list[ClaimState]) -> tuple[int, int]:
        first = min(turn.get(st.claim.id, len(turn)) for st in each)
        return first, verdicts.index(_verdict_group(each[0]))

    rows = []
    for each in sorted(groups.values(), key=place):
        # a group is only as green as its weakest claim: one that is not current earns none
        mark = next((st for st in each if st.stale), each[0])
        rows.append(
            f"<li><b class='n'>{len(each)}</b><div class='k-plain'>{_pill(mark)}"
            f"<p>{_means(v, each)}</p><p class='cl'>{_which(each)}</p></div></li>"
        )
    if not any(_verdict_group(st) == "sup" for st in v.st.states):
        rows.append(
            "<li class='none'><b class='n'>0</b><div class='k-plain'><span class='verdict'>"
            f"{icon('check-ring')}<span class='w'>Supported</span></span>"
            "<p>None yet. The AI's word alone never makes a claim Supported.</p></div></li>"
        )
    return f"<ul class='k-list rn-stand'>{''.join(rows)}</ul>"


def _which(each: list[ClaimState]) -> str:
    """The claims of one status, each a link; a single one with its words."""
    names = "\n".join(f"<a href='{e(S.claim_href(st))}'>{typed(st.name)}</a>" for st in each[:MANY])
    if len(each) == 1:
        return names + q(each[0].claim.text)
    more = len(each) - MANY
    return names + (f"\n<a href='/claims'>and {more} more</a>" if more > 0 else "")


def _means(v: View, each: list[ClaimState]) -> str:
    """What one status means for the claims that carry it, and which still need the examiner where
    the status itself does not say so."""
    st, one = each[0], len(each) == 1
    who = "The demo's scripted labels" if v.ai.scripted else "The AI"
    if st.decision is not None and st.decision.override_note is not None:
        return OVERRIDDEN if one else OVERRIDDEN_EACH
    if st.css == "v-confirm":
        by_records = [x for x in each if x.open_contradicts]
        n = len({x.record_id for x in st.evidence if st.to_confirm(x)})
        what = (
            "A check on a part the AI proposed failed."
            if not by_records
            else f"{who} read {k.count(n, 'record')} as going against this claim."
            if one
            else f"{who} read records as going against these claims."
            if len(by_records) == len(each)
            else f"{who} read records as going against these claims, or a check on a part the AI "
            "proposed failed."
        )
        return f"{what} {'It' if one else 'Each'} stays Unproven until you confirm."
    if st.css == "v-await":
        n = _records(st, Stance.SUPPORTS)
        return (
            f"{who} read {k.count(n, 'record')} as support. The claim stays Unproven until you "
            f"accept {'it' if n == 1 else 'them'}."
            if one
            else f"{who} read records as support. Each claim stays Unproven until you accept its "
            "records."
        )
    if st.untested:
        which = "this claim" if one else "these claims"
        return f"No check Mabillon could set up settles {which}.{_still(each)}"
    group = _verdict_group(st)
    if group == "con":
        return _against(each) + _still(each)
    if group == "sup":
        return SUPPORTED[st.css] + _still(each)
    if group == "not":
        return f"No verdict yet: this audit did not read {'it' if one else 'them'}."
    return UNPROVEN + _still(each)


def _against(each: list[ClaimState]) -> str:
    """What Contradicted rests on, and whether the AI was asked: a claim a check decides is not
    sent to it (core/pipeline.py settled_by_check)."""
    asked = "" if any(st.unlabeled is None for st in each) else " The AI was not asked."
    return goes_against(each) + asked


def _still(each: list[ClaimState]) -> str:
    """The claims of a finding that need the examiner all the same, and for what."""
    waits = [st for st in each if needs_you(st)]
    if not waits:
        return ""
    if len(waits) > 3:
        return f" {'They all' if len(waits) == len(each) else f'{len(waits)} of them'} need you."
    said = []
    for st in waits:
        ask = _to_do(st).removeprefix("Not tested: ")  # what the status above says already
        said.append(f"{typed(st.name)} needs you: {e(ask[:1].lower() + ask[1:])}.")
    return " " + " ".join(said)


def _errored(v: View, audit: Audit) -> str:
    """The claims Mabillon could not finish because its own code failed on them."""
    left = sorted(audit.errored, key=claim_sort_key)
    if not left:
        return ""
    each = [v.name(c) for c in left[:5]]
    if len(left) > 5:
        each.append(k.count(len(left) - 5, "other claim"))
    was, they = ("It was", "It stays") if len(left) == 1 else ("They were", "They stay")
    return k.limit(
        f"<b>Mabillon hit an error of its own on {k.count(len(left), 'claim')}: {k.listed(each)}."
        f"</b> {was} not tested. {they} Unproven. The other claims were checked as usual."
    )


def _unusable(v: View, audit: Audit) -> str:
    """How many of the AI's answers called a record irrelevant, how many could not be used, and
    for which claims."""
    left = sorted(audit.unusable.items(), key=lambda x: claim_sort_key(x[0]))
    each = [f"{m} for {v.name(c)}" for c, m in left[:5]]
    more = sum(m for _, m in left[5:])
    if more:
        each.append(f"{more} for {k.count(len(left) - 5, 'other claim')}")
    n = sum(m for _, m in left)
    if not audit.split:
        if not left:
            return ""
        asked = f"{max(n, sum(x.total or 0 for x in audit.lines)):,}"
        whose = f"the demo's {asked} scripted" if v.ai.scripted else f"the AI's {asked}"
        why = "Each called the record irrelevant or failed Mabillon's checks"
        return k.limit(f"<b>{n:,} of {whose} answers were not kept.</b> {why}: {k.listed(each)}.")
    last = audit.entries[-1] if audit.entries else {}
    aside = int(last.get("irrelevant_labels") or 0)
    # a question asks about one record and one part of a claim, so a record can have an answer on
    # one part and none on another: these lines count questions, never records
    put = f"{k.count(int(last.get('questions_asked') or 0), 'question')} put to " + (
        "the demo's script" if v.ai.scripted else "the AI"
    )
    said = (
        f"<p class='muted'>For {aside:,} of the {put}, it called the record irrelevant to the part "
        "of the claim asked about.</p>"
        if aside
        else ""
    )
    if not left:
        return said
    why = "It was missing or" if n == 1 else "Each answer was missing or"
    page = "The claim's page names" if len(left) == 1 else "Each claim's page names"
    most = max(len(x.get("no_answer") or ()) for x in audit.entries)
    if most > NO_ANSWER_SHOWN:
        where = (
            f"A claim's page names the first {NO_ANSWER_SHOWN} of its records; the audit "
            "log names all of them."
        )
    else:
        where = f"{page} the record{'' if n == 1 else 's'}."
    return said + k.limit(
        f"<b>{n:,} of the {put} got no usable answer.</b> {why} failed Mabillon's checks: "
        f"{k.listed(each)}. {where}"
    )


def _review_line(st: S.Standing) -> str:
    """What the review asks: records to read, or else the near misses to answer and the claims
    nothing could test. While nothing waits yet, what it will ask."""
    if read := sum(_records(x) for x in st.to_review):
        return (
            f"{read:,} to read, counted claim by claim. Accept or dismiss each one, with your "
            "reason."
        )
    yourself = sum(1 for x in st.to_review if not x.near_waiting)
    own = f"{k.count(yourself, 'claim')} to check yourself" if yourself else ""
    waits = k.listed(x for x in (S.near_misses(*st.to_review), own) if x)
    if waits:
        return f"{waits}, with your reason."
    return "Accept or dismiss each record Mabillon finds, with your reason."


def _steps(v: View) -> str:
    """The steps from here on, numbered as on Case overview, with a line each."""
    st = v.st
    follow = {
        S.CLAIMS: (S.CLAIMS, S.AUDIT, S.REVIEW),
        S.AUDIT: (S.AUDIT, S.REVIEW, S.RERUN),
        S.REVIEW: (S.REVIEW, S.RERUN, S.CONFIRM),
        S.RERUN: (S.RERUN, S.REVIEW, S.CONFIRM) if st.to_review else (S.RERUN, S.CONFIRM, S.SAVE),
        S.CONFIRM: (S.CONFIRM, S.SAVE),
        S.SAVE: (S.SAVE,),
    }[st.next_step]
    lines = {
        S.CLAIMS: "Accept, reword or remove each proposed one. No audit can start before that.",
        S.AUDIT: "Answer first, then run it again once: an answer counts only in an audit."
        if st.zones
        else "Only an audit looks up the records again. Make every change first, then run it once.",
        S.REVIEW: _review_line(st),
        S.RERUN: "One press counts your decisions. Fixed rules do it, no AI.",
        S.CONFIRM: "Agree with each one, or set your own. Then save the report.",
        S.SAVE: "One file for the lawyer: every claim, its verdict and the records behind it.",
    }
    rows = "".join(
        f"<li{' aria-current=step' if n == st.next_step else ''}>"
        f"{k.mark(n, 'now' if n == st.next_step else '')}"
        f"<div><b>{S.STEPS[n]}</b><p>{lines[n]}</p></div></li>"
        for n in follow
    )
    return f"<ol class='rn-next'>{rows}</ol>"


# ---------------------------------------------------------------- the two lists at the end


def _folds(v: View) -> str:
    """Every claim with its counts, and the record of the audit itself."""
    each = [
        _fold(v, "claims", "Every claim with its counts", _table, count=len(v.lines)),
        _fold(v, "facts", "Times, AI, rules and run number", _facts),
    ]
    return f"<div class='rn-more'>{k.folds(*each)}</div>"


def _fold(
    v: View, key: str, title: str, body: Callable[[View], str], count: int | None = None
) -> str:
    """One fold; while the audit runs, a link that opens it at its own address or shuts it."""
    if not v.running:
        return k.fold(title, body(v), count=count, open=key in v.opened, id=key)
    on = key in v.opened
    then = ",".join(x for x in FOLDS if (x in v.opened) != (x == key))
    href = link("/run", open=then) if then else "/run"
    return (
        f"<section class='rn-fold' id='{key}'>"
        f"<a href='{e(href)}{'' if on else f'#{key}'}' aria-expanded='{'true' if on else 'false'}'>"
        f"{title}{f' <small>{count}</small>' if count is not None else ''}</a>"
        + (f"<div class='in'>{body(v)}</div>" if on else "")
        + "</section>"
    )


def _table(v: View) -> str:
    stand_in = v.audit is not None and bool(v.audit.config.get("fake"))
    none = stand_in and not any(x.calls for x in v.lines)
    why = (
        ""
        if not none
        else " They read 0 here because the demo's labels are scripted."
        if v.ai.scripted
        else " They read 0 here because a stand-in answered in this test run."
    )
    bad = v.audit.unusable if v.audit is not None else {}
    what = "not usable" if v.audit is None or v.audit.split else "not kept"
    rows = []
    for n, x in enumerate(v.lines, 1):
        begun = x.state != "queued"
        small = f"<small>{bad[x.claim_id]} {what}</small>" if x.claim_id in bad else ""
        # a claim still to come has nothing on its page yet, so its name is no link
        name = (
            f"<a href='{e(link('/claim', id=x.claim_id))}'>{v.name(x.claim_id)}</a>"
            if x.state == "done"
            else v.name(x.claim_id)
        )
        rows.append(
            f"<tr><td>{n}</td><th scope='row'>{name}</th>"
            f"<td>{q(v.words.get(x.claim_id, ''))}</td>"
            f"<td data-label='Questions asked'>{_questions(v, x)}{small}</td>"
            f"<td data-label='New calls'>{x.calls if begun else ''}</td>"
            f"<td class='k-plain'>{_stands(v, x)}</td></tr>"
        )
    return (
        "<p class='muted'>A question asks the AI about one phone record and one part of the claim. "
        f"New calls leave out answers saved from an earlier audit.{why}</p>"
        f"<table class='rn-table{v.room}'><thead><tr><th>#</th><th>Claim</th><th>What it says</th>"
        "<th>Questions asked</th><th>New calls to the AI</th><th>Where it stands</th></tr></thead>"
        f"<tbody>{''.join(rows)}</tbody></table>"
    )


def _questions(v: View, x: Line) -> str:
    if x.state == "queued" or x.total is None:
        return ""
    if x.total:
        return f"{x.asked} of {x.total}"
    st = v.states.get(x.claim_id)
    if st is not None and st.unlabeled:
        return "None: a check decided it"
    return "None: nothing to check" if st is not None and st.untested else "None"


def _stands(v: View, x: Line) -> str:
    """Where a claim stands: its status once it is done, else where the audit is with it."""
    if x.state != "done":
        return "Waiting" if x is not v.at else _place(v, x)[1].capitalize()
    st = v.states.get(x.claim_id)
    if st is not None:
        return _pill(st)
    live = {s.claim.id for s in v.st.states}
    return "Done" if x.claim_id in live else "No longer one of the case's claims"


def _facts(v: View) -> str:
    """The record of the audit: when, how it ended, which AI, which rules, its number."""
    a = v.audit
    started = a.started if a is not None else v.job.started_at if v.job is not None else ""
    pairs = [("Started", _both(started))]
    if a is not None and a.ended:
        word = "Finished" if a.status == "completed" else "Paused" if a.paused else "Stopped"
        by = _STOPPED_BY.fullmatch(a.note)
        pairs.append((word, _both(a.ended) + (f", by {typed(by['who'])}" if by else "")))
    if a is not None:
        how = " (how a pause is stored)" if a.paused else ""
        pairs.append(("Status in the log", f"{e(a.status)}{how}"))
        if a.note and not _STOPPED_BY.fullmatch(a.note):
            pairs.append(("Note in the log", q(a.note)))
    pairs.append(("AI", _which_ai(v.ai)))
    if a is not None:
        pairs.append(("Rules", f"version {e(a.rules)}"))
        pairs += [("Options", OPTIONS[name]) for name in a.options]
    if v.running:
        pairs.append(("Time left", _counted(v)))
    if a is not None:
        pairs.append(("Run", f"<span class='mono'>{e(a.id)}</span>"))
        run = v.st.run
        if run is not None and v.states and run["run_id"] != a.id:
            at = _both(str(run["started_at_utc"]))
            pairs.append(("Verdicts re-run", f"{at}, <span class='mono'>{e(run['run_id'])}</span>"))
    if v.before is not None:
        pairs.append(
            (
                "Audit before it",
                f"{_both(v.before[2])}, <span class='mono'>{e(v.before[0])}</span>. It is kept"
                + (", and Claims and the report show the latest one." if v.states else "."),
            )
        )
    return k.facts(pairs)


def _both(at: datetime | str) -> str:
    """A time on this computer's clock, and in UTC as the log keeps it."""
    return f"{e(k.clock(at))} · {e(k.utc(at))}"


def _which_ai(ai: Ai) -> str:
    if ai.scripted:
        return "No AI ran in this demo: its labels are scripted"
    if ai.cloud:
        which = ", ".join(x for x in (ai.model, f"{ai.effort} effort" if ai.effort else "") if x)
        return f"Claude, by Anthropic, in the cloud{f': {e(which)}' if which else ''}"
    return f"On this computer{f': {e(ai.model)}' if ai.model else ''}"


def _counted(v: View) -> str:
    """How the time left was worked out."""
    rate, source = _rate(v.ai.cloud, v.job)
    speed = f"at {rate:.1f}".removesuffix(".0") + " seconds a question"
    where = f", {e(source)}" if source else ""
    saved = sum(1 for x in v.lines if x.state != "done" and x.claim_id in v.saved)
    known = f". It leaves out {k.count(saved, 'claim')} with saved answers" if saved else ""
    return f"counts {jobs.CALLS_PER_CLAIM} questions for each claim left, {speed}{where}{known}"
