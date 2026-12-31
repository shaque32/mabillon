"""Step 5 of Set up and run (ui/setup_page.py): start the audit, or start it again.

It says what will be checked, on which phones, by which AI and for how long, and what is worth
settling first, because a change after an audit asks for a second one. While an audit runs it shows
how far it is (its claims are on /run); after one that stopped, it offers to go on from there, or
to start again when the case has another AI by then."""

from __future__ import annotations

import json
import re
import sqlite3
from collections.abc import Mapping
from typing import Any

from core import pipeline
from core.casework import cases, jobs
from core.report.fmt import e, typed
from core.review.redecide import refused
from core.review.status import edited_after, type_changed_after
from ui import parts as k
from ui import records as screen_records
from ui import setup_ai, setup_claims, zone_question
from ui import standing as S
from ui.icons import icon
from ui.pages import Page
from ui.setup_case import (
    CHECK,
    Estimate,
    Setup,
    Shown,
    at,
    estimate,
    were_added,
)
from ui.setup_phones import others, phones, who_is

_OPTIONS = (
    ("ai_review", "Also run the AI reviewer. It sorts evidence and decides nothing."),
    (
        "label_all",
        "Also label claims a failed check already decides. Their verdict cannot change.",
    ),
    (
        "no_challenge",
        "Skip the challenge step, code's search for what undercuts a claim close to supported.",
    ),
)


def step(page: Page, conn: sqlite3.Connection, s: Setup) -> Shown:
    if s.locked:
        return _running(s)
    short = [r for r in s.ready if not r.ok and r.blocks and r.acknowledge is None]
    if short:
        return _not_yet(conn, s)
    again = s.audited and s.attempt is None
    moved = _moved(s, s.attempt)
    says = "run the full audit again" if again else "run the audit"
    if s.attempt is not None:
        says = "start the audit again" if moved else "go on with the audit"
    takes = estimate(_left(conn, s), s.on_cloud)
    on_ = _options(s)
    return Shown(
        says,
        "<section class='k-card su-step' aria-label='Run the audit'>"
        "<p>Mabillon looks up the phone records behind each claim, the AI labels them, and fixed "
        "rules set each verdict. Then you review what it found.</p>"
        + (_stopped(page, s, moved) if s.attempt is not None else "")
        + (_audited_before(conn, s) if again else "")
        + k.facts(
            [
                ("To check", e(_order(conn, s))),
                ("Phones", "<br>".join(_phones(conn))),
                ("AI", _ai(s)),
                ("Rough estimate", e(_takes(takes, len(s.order)))),
            ],
            "su-run",
        )
        + _failed_check(s)
        + _start(page, s, again, moved)
        + "</section>"
        + _before(conn, s)
        + k.folds(
            k.fold(
                "Options for this run",
                "<div class='su-opts'>"
                + "".join(
                    f"<label><input type='checkbox' name='{name}' value='1'"
                    f"{' checked' if name in on_ else ''} form='start'>"
                    f"<span>{e(words)}</span></label>"
                    for name, words in _OPTIONS
                )
                + "</div>",
                count=f"3, {len(on_)} on" if on_ else "3, all off",
            )
            if s.job is None
            else "",
            k.fold(f"How the {_long(takes.takes)} estimated", f"<p>{e(takes.sentence)}</p>")
            if takes.claims
            else "",
        ),
    )


def fact(conn: sqlite3.Connection, s: Setup, now: bool) -> str:
    """The step's one line in the list of steps, as HTML."""
    if s.locked:
        return _finished(s, "Running")
    if s.attempt is not None:
        return f"Stopped {_where(s.attempt)}"
    if s.audited:
        return (
            f"Audited before {were_added(s.late)}"
            if s.late
            else "Audited. Run it again after a change"
        )
    ready = s.job is None and s.done(S.AI) and all(r.ok or r.acknowledge for r in s.ready)
    if now and ready:
        return "Ready to start"
    return "Each claim checked against the phone records"


def _finished(s: Setup, before: str) -> str:
    """ "Running: 5 of 20 claims finished"."""
    if s.job is None or not s.job.total:
        return before
    return f"{before}: {s.job.done:,} of {k.count(s.job.total, 'claim')} finished"


# ---------------------------------------------------------------- an audit at work, or stopped


def _running(s: Setup) -> Shown:
    done, total = (s.job.done, s.job.total) if s.job is not None else (0, 0)
    said = f"{done:,} of {k.count(total, 'claim')} finished" if total else "Starting"
    return Shown(
        "the audit is running",
        "<section class='k-card su-step' aria-label='Run the audit'><p>Keep Mabillon open. You can "
        "review each claim as soon as it is done.</p>"
        f"<progress class='su-bar' max='{total or 1}' value='{done}' aria-label='Claims finished'>"
        f"{done} of {total}</progress><p class='su-at'><b>{said}</b>"
        "<span class='muted'>This page updates itself.</span></p><div class='su-go'>"
        + k.button("/run", "See its progress", not s.asks_first)
        + "<a href='/claims'>Review the claims that are done</a>" * bool(done)
        + "</div><p class='su-foot'>Locked while the audit runs: the files, the claims, who used "
        "each phone and where the AI runs.</p></section>",
        waits=True,
    )


def _finished_in(attempt: Mapping[str, object]) -> int:
    """How many claims an audit finished before it stopped."""
    done = attempt.get("manifest")
    return len(done) if isinstance(done, Mapping) else 0


def _where(attempt: Mapping[str, object]) -> str:
    """How far an audit came that did not finish: "after 5 of 20 claims"."""
    done, order = _finished_in(attempt), attempt.get("claim_order")
    if not done:
        return "before its first claim was done"
    total = len(order) if isinstance(order, list | tuple) else 0
    return f"after {done:,} of {k.count(total, 'claim')}"


def _asks(config: Mapping[str, Any]) -> tuple[object, object] | None:
    """The cloud model that an audit with these settings asks; None for the AI on this computer."""
    on_ = config.get("cloud") or {}
    return (on_.get("model"), on_.get("effort")) if on_.get("use") else None


def _moved(s: Setup, run: Mapping[str, Any] | None) -> str:
    """How the case came to another AI than this audit asked, for the start of a sentence; "" when
    it asks the same one. One case never mixes two, so nothing the first one answered is used. An
    audit of scripted answers names none, but only one on Claude pauses."""
    if run is None:
        return ""
    config = run.get("config") or {}
    was, now = _asks(config), _asks({"cloud": s.cloud.record()})
    if config.get("fake") and "cloud" not in config:
        paused = str(run.get("note") or "").startswith(_CLAUDE)
        same = now is not None or not paused
    else:
        same = was == now
    if same:
        return ""
    if was is not None and now is not None:
        return "This case uses another Claude model now"
    return f"This case has moved to {'this computer' if now is None else 'Claude'} since"


def _left(conn: sqlite3.Connection, s: Setup) -> int:
    """How many claims the AI is still asked about. An audit that goes on has the answers for the
    claims it finished, or that a try before it did, in the words they still have. In a phone
    report that came in since, it looks for every claim."""
    if s.attempt is None or _moved(s, s.attempt) or S.came_after(conn, s.attempt):
        return len(s.order)
    tries = conn.execute(
        "SELECT id, started_at_utc, note, config_json FROM pipeline_runs"
        " WHERE status != 'completed' AND started_at_utc > COALESCE("
        "(SELECT MAX(started_at_utc) FROM pipeline_runs WHERE status = 'completed'), '')"
    ).fetchall()
    kept: set[str] = set()
    for id, started, note, config in tries:
        if not _moved(s, {"config": json.loads(config), "note": note}):
            done = conn.execute(
                "SELECT claim_id FROM run_claims WHERE pipeline_run_id = ? AND state = 'done'",
                (id,),
            )
            changed = edited_after(conn, started) | type_changed_after(conn, started)
            kept |= {claim for (claim,) in done} - changed
    return sum(claim not in kept for claim in s.order)


def _options(s: Setup) -> frozenset[str]:
    """The options of an audit that stopped (_OPTIONS), to go on under the same ones."""
    config = s.attempt.get("config") if s.attempt is not None else None
    if not config:
        return frozenset()
    reviewer = str((config.get("components") or {}).get("reviewer") or "none")
    on_ = {
        "ai_review": reviewer != "none" and not reviewer.startswith("eval."),  # no stand-in
        "label_all": bool(config.get("label_settled")),
        "no_challenge": "challenge" not in config,
    }
    return frozenset(name for name, is_on in on_.items() if is_on)


# how a run's note begins when a person stopped it (core/casework/jobs.py audit_job), when Claude
# did not answer (core/audit/_local_model.py), and when Mabillon found it cut off
# (core/pipeline.py mark_stale_runs_stopped)
_BY = re.compile(r"stopped by (?P<who>.*) after \d+ of \d+ claims", re.S)
_CLAUDE = "the cloud model stopped answering"
_CUT_OFF = "found still marked running when Mabillon started"


def _stopped(page: Page, s: Setup, moved: str) -> str:
    """The last audit stopped before its last claim: who or what stopped it, and what a resume
    does. A reason that is not one of the known ones stands as the audit stored it."""
    attempt = s.attempt or {}
    note, where = str(attempt.get("note") or ""), _where(attempt)
    by = _BY.fullmatch(note)
    if by is not None:
        you = by["who"] == f"expert:{page.expert}"
        who = "You" if you else typed(screen_records.by(by["who"]))
        said, why = f"{who} stopped the audit {where}.", ""
    elif note.startswith(_CLAUDE):
        what = note.removeprefix(_CLAUDE).strip(" :")
        said = f"The audit paused {where}: Claude stopped answering."
        why = f" The reason: {e(what.rstrip('.'))}." if what else ""
    elif note == _CUT_OFF:
        said = f"The audit stopped {where}."
        why = " Mabillon closed, or this computer shut down, while it ran."
    elif note.startswith(jobs.CASE_CLOSED):
        said = f"The audit stopped {where}."
        why = " The case closed while it ran."
    else:
        said = f"The audit stopped {where}."
        why = f" The reason: {e(note.rstrip('.'))}." if note else ""
    done, n = _finished_in(attempt), len(s.order)
    if moved:
        every = f"all {n:,} claims" if n > 1 else "the claim"
        then = (
            f"{moved}, so the audit reads {every}{' again' if done else ''}: one case never mixes "
            f"two AIs. Your {S.KEPT}. They count where the two AIs agree."
        )
    else:
        kept = ": finished claims reuse their stored model outputs" if done else ""
        then = f"Resume it{kept}."
        if s.on_cloud:
            then += (
                f" Or have the whole case run on this computer: <a href='{e(at(S.AI))}'>change it "
                "in step 2</a>."
            )
    return k.note(f"<p><b>{said}</b>{why} {then}</p>", "you")


# ---------------------------------------------------------------- before it starts


_WAITS = {
    "files": S.FILES,
    "model": S.AI,
    "claims": S.CLAIMS,
    "owners": S.PHONES,
}


def _not_yet(conn: sqlite3.Connection, s: Setup) -> Shown:
    """What stops the audit, step by step, each with the way to it."""
    first_ = next(n for n in _WAITS.values() if not s.done(n))

    def todo(r: cases.Ready) -> str:
        if r.step == "model":
            return setup_ai.still_to_do(s)
        if r.step == "claims":
            return e(setup_claims.still_to_do(conn))
        return e(r.text) + (" The audit can also run without it." if r.acknowledge else "")

    rows = "".join(
        f"<li>{icon('ring')}<a href='{e(at(_WAITS[r.step]))}'>{todo(r)}</a></li>"
        for r in sorted(s.ready, key=lambda r: _WAITS[r.step])
        if not r.ok
    )
    return Shown(
        "not ready yet",
        "<section class='k-card su-step' aria-label='Run the audit'><p>The audit can start when "
        f"these are done.</p><ul class='k-ticks su-todo'>{rows}</ul><div class='su-go'>"
        + k.button(at(first_), f"Go to step {first_}", not s.asks_first)
        + "</div></section>",
    )


def _order(conn: sqlite3.Connection, s: Setup) -> str:
    n = k.count(len(s.order), "claim")
    if len(s.order) < 2:
        return n
    as_written = list(s.order) == cases.document_order(conn)
    return f"{n}, in {"the document's order" if as_written else 'the order you set'}"


def _phones(conn: sqlite3.Connection) -> list[str]:
    each = phones(conn)
    if not each:
        return ["None in these reports"]
    return [
        f"{p.title}, " + (f"used by {typed(p.person)}" if p.used else "no user stated")
        for p in each
    ]


def model_name(model: str) -> str:
    """ "claude-opus-5-5" as Anthropic writes it: "Claude Opus 5.5"."""
    found = re.fullmatch(r"claude-([a-z]+)-(\d+)-(\d+)(?:-\d{8})?", model)
    return f"Claude {found[1].capitalize()} {found[2]}.{found[3]}" if found else model


def _ai(s: Setup) -> str:
    if s.on_cloud:
        named = ""
        if s.cloud.config is not None:
            named = f" {model_name(s.cloud.config.model).removeprefix('Claude ')}"
            if s.cloud.config.effort:
                named += f" ({s.cloud.config.effort} effort)"
        return (
            f"In the cloud: Claude{e(named)}, by Anthropic<br><small>If it stops answering, the "
            "audit pauses rather than mix in local answers.</small>"
        )
    name = f": {e(s.model.name)}" if s.model.name else ""
    # a check that failed stands in full under the facts
    said = "" if s.model.ok is False else e(s.model.note)
    way = f"<a href='{e(at(S.AI))}'>{CHECK}</a>"
    note = f"<br><small>{said.replace(CHECK, way)}</small>" if said else ""
    return f"On this computer{name}{note}"


def _failed_check(s: Setup) -> str:
    """The model on this computer failed its last check. The audit checks it again before it
    starts, so the button stays."""
    if s.on_cloud or s.model.ok is not False:
        return ""
    return k.note(
        f"<p><b>{e(s.model.note)}</b> <a href='{e(at(S.AI))}'>See what it found, in step 2</a></p>",
        "err",
    )


def _takes(x: Estimate, claims: int) -> str:
    """ "about 27 min, not measured on this computer". An audit that goes on says for how many."""
    if not x.claims:
        return f"{x.takes}: every claim has its answers"
    left = "claim" if x.claims == 1 else f"{x.claims:,} claims"
    return (
        x.takes
        + (f" for the {left} left" if x.claims < claims else "")
        + ("" if x.here else ", not measured on this computer")
    )


def _long(takes: str) -> str:
    """ "27 minutes were", "5 h 58 min were": the time in the title of the fold that explains it."""
    time = takes.removeprefix("about ")
    minutes = re.fullmatch(r"(\d+) min", time)
    if minutes is None:
        return f"{time} were"
    return "minute was" if minutes[1] == "1" else f"{minutes[1]} minutes were"


def _start(page: Page, s: Setup, again: bool, moved: str) -> str:
    """The button, and above it what the examiner accepts by starting without a phone's user, and
    the phones whose time zone the audit would leave open."""
    waits = [r for r in s.ready if not r.ok and r.acknowledge]
    if s.job is not None:
        return f"<p class='su-foot'>You can start the audit when {e(s.wait)}.</p>"
    ticks = "".join(
        f"<div class='su-without'><p class='su-you'>{icon('ring')}<span>{e(r.text)} "
        f"<a href='{e(at(_WAITS[r.step]))}'>Do it in step {_WAITS[r.step]}</a></span></p>"
        f"<label class='su-only'><input type='checkbox' name='{e(r.acknowledge or '')}' value='1'"
        " form='start'><span>Run without it: I accept that checks on who sent a message may come "
        "back inconclusive.</span></label></div>"
        for r in waits
    )
    if s.zones:  # open, and it never blocks the audit
        ticks += (
            f"<div class='su-without'><p class='su-you'>{icon('ring')}<span>No answer yet about "
            f"{zone_question.whose(s.zones)}. <a href='{e(at(S.FILES))}'>Answer in step {S.FILES}"
            "</a> first: an answer after the audit can need a second audit.</span></p></div>"
        )
    words = "Run the full audit again" if again else "Start the audit"
    if moved:
        words = f"Start again {'with Claude' if s.on_cloud else 'on this computer'}"
    elif s.attempt is not None:
        words = "Resume the audit"
    solid = "" if s.asks_first else " class='primary'"
    return ticks + page.form(
        "/audit/start",
        f"<button type='submit'{solid}>{words}</button><span class='muted'>Keep Mabillon open. You "
        "can review each claim as soon as it is done.</span>",
        "su-go",
        back="/run",
    ).replace("<form ", "<form id='start' ", 1)


def _audited_before(conn: sqlite3.Connection, s: Setup) -> str:
    """An audit has finished: what running it again does, and what does not need it."""
    run = pipeline.last_run(conn)
    since = f", and {were_added(s.late)} since" if s.late else ""
    longer = "" if s.on_cloud else ", for hours"
    moved = _moved(s, run)
    count = f" {moved}, so they count where the two AIs agree." if moved else ""
    instead = (
        "Re-run verdicts is not enough now: only a full audit brings the verdicts up to date."
        if refused(conn, run)
        else "To apply decisions you made since, use Re-run verdicts instead (rules only, no AI "
        "runs)."
    )
    return k.note(
        f"<p><b>This case was audited on {e(k.day(S.audited_at(conn, run)[0]))}{since}.</b> "
        f"Running it again sends every claim through the AI again{longer}; your {S.KEPT}.{count} "
        f"{instead}</p>"
    )


def _before(conn: sqlite3.Connection, s: Setup) -> str:
    """What is worth settling before the audit, because it cannot be added to it after."""
    rows = [
        f"<li class='you'>{icon('ring')}<span>{missed}. <a href='{e(at(S.CLAIMS))}'>Go to step 3"
        "</a> first: a claim added after the audit needs a second audit.</span></li>"
        for missed in setup_claims.missed(s)
    ]
    if names := others(conn):
        one = len(names) == 1
        has = "has no person yet" if one else "have no person yet"
        rows.append(
            f"<li class='you'>{icon('ring')}<span>{who_is(conn, names)}, {has}. "
            f"<a href='/identities'>Say who "
            f"{'this is' if one else 'they are'}</a> now: a name added after the audit needs a "
            "second audit.</span></li>"
        )
    held = S.held(conn)
    if held.curated:
        n, m = held.curated, held.reports
        which = (
            "The phone report is curated"
            if m == 1
            else "Both phone reports are curated"
            if n == m == 2
            else f"All {m:,} phone reports are curated"
            if n == m
            else f"{n:,} of {m:,} phone reports {'is' if n == 1 else 'are'} curated"
        )
        ask = "extraction" if n == 1 else "extractions"
        rows.append(
            f"<li>{icon('info')}<span>{which}: someone chose which records went in. "
            f"<a href='/request-letter'>Ask for the full {ask}</a></span></li>"
        )
    elif held.unknown:
        rows.append(f"<li>{icon('info')}<span>{e(S.coverage_limit(held))}</span></li>")
    if not rows:
        return ""
    return (
        "<section class='su-know' aria-labelledby='kn'><h2 id='kn'>Before you start</h2>"
        f"<ul class='k-ticks'>{''.join(rows)}</ul></section>"
    )
