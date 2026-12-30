"""The question about each phone's time zone (signed 2026-12-25, core/audit/zone_hold.py), as Set up
and run asks it right after the import (ui/setup_files.py) and Case overview keeps it
(ui/overview_page.py), where the claim page links to it.

A file states one time zone for its phone, and does not say whether the phone was in another one
earlier. A result that another zone would change waits for the examiner's answer. The question,
its three answers and their order are signed words. The three are drawn alike, none is chosen in
advance (not even the one saved: it stands in words over the form), one Save button stores
whichever is picked, and nothing here says which one is usual."""

from __future__ import annotations

import sqlite3
from collections.abc import Collection

from core import pipeline, zones
from core.audit import zone_hold
from core.report.fmt import e, q, typed
from ui import parts as k
from ui import records as screen_records
from ui.pages import ZONE_QUESTION, Page

NAME = "Each phone's time zone"
# why it is asked, over the question while a phone has no answer: the signed line's own words
# (zone_hold.WAITS_LINE), said of every phone
WHY = (
    "A phone's file states one time zone. It does not say whether the phone was in another zone "
    "earlier. A result that another zone would change waits for your answer."
)
# What a saved answer other than "Yes" means, one plain line each (signed rule 4), said of the
# results it concerns, never of a claim's verdict, which other evidence can still decide
# (fidelity reading, overseer's ruling 2026-12-29).
MEANS = {
    zone_hold.OTHER: "Results that another zone would change are not used: Mabillon cannot read "
    "another zone for this phone yet.",
    zone_hold.UNKNOWN: "Results that another zone would change are not used, and the report "
    "lists this phone in its Limitations.",
}


def whose(phones: Collection[str]) -> str:
    """What is asked about: "a phone's time zone", "2 phones' time zones". Plain text."""
    return "a phone's time zone" if len(phones) == 1 else f"{len(phones):,} phones' time zones"


def go(phones: Collection[str]) -> str:
    """The words of the button that leads here."""
    return "Go to the question" if len(phones) == 1 else "Go to the questions"


def unanswered(conn: sqlite3.Connection) -> frozenset[str]:
    """The phones whose zone only their file states and that have no answer yet."""
    given = zone_hold.answers(conn)
    return frozenset(did for did, _label, _zone in zone_hold.asked(conn) if did not in given)


def section(conn: sqlite3.Connection, page: Page, back: str, wait: str = "") -> str:
    """The question for every phone it is asked of, each with its three answers, or with the
    answer given, who gave it and when. "" when no phone is asked. wait: when a job lets go of
    what the answer is about ("the audit is done")."""
    asked = zone_hold.asked(conn)
    if not asked:
        return ""
    given = zone_hold.answers(conn)
    files = zones.device_files(conn)  # the file each phone shown is from, sent with its answer
    left = [did for did, _label, _zone in asked if did not in given]
    applies = (
        "A change applies when you run the audit again."
        if conn.execute("SELECT 1 FROM pipeline_runs LIMIT 1").fetchone() is not None
        else "It applies when you run the audit."
    )
    rows = []
    for did, label, zone in asked:
        question = e(zone_hold.QUESTION.format(zone=zone))
        # once the last phone has its answer, the page opens at its top, which says what is next
        anchor = "" if left == [did] else f"zone-{did}"
        a = given.get(did)
        if wait:
            form = f"<p class='zq-wait'>You can answer when {e(wait)}.</p>" if a is None else ""
        else:
            form = page.form("/device/zone-answer", _pick(did, files), "zq-form", back, anchor)
        rows.append(
            f"<div class='zone-phone' id='zone-{e(did)}'><p class='zq-phone'><b>{q(label)}</b> "
            f"<span class='mono'>{e(did)}</span></p><p class='zq-ask' id='ask-{e(did)}'>{question}"
            f"</p>{form if a is None else _answered(a, label, form, applies)}</div>"
        )
    return (
        f"<section class='zone-question' id='{ZONE_QUESTION}'>"
        + k.group(NAME, line=WHY if left else "")
        + f"<div class='zq-list'>{''.join(rows)}</div></section>"
    )


def _pick(did: str, files: dict[str, str]) -> str:
    """The three answers, of one markup and one size, and the button. autocomplete: without it a
    browser's Back button would bring a pick back, as if one were chosen already."""
    each = "".join(
        f"<label><input type='radio' name='answer' value='{e(v)}' required autocomplete='off'>"
        f"<span>{e(words)}</span></label>"
        for v, words in zone_hold.CHOICES
    )
    return (
        f"<input type='hidden' name='device' value='{e(did)}'>"
        f"<input type='hidden' name='file' value='{e(files.get(did, ''))}'>"
        f"<fieldset class='k-pick zq-pick' aria-labelledby='ask-{e(did)}'>{each}</fieldset>"
        "<button type='submit'>Save</button>"
    )


def _answered(a: zone_hold.Answer, label: str, form: str, applies: str) -> str:
    """The answer given, who gave it and when, and what it means where that limits a result; the
    three answers fold away under it, to change it. label: the phone, which the fold names only
    to a screen reader, since two of them would read the same."""
    means = MEANS.get(a.answer, "")
    return (
        f"<p class='zone-answer'><strong>{e(dict(zone_hold.CHOICES)[a.answer])}</strong>, answered "
        f"by {typed(screen_records.by(a.actor))} on {screen_records.stamp(a.at_utc)}.</p>"
        + (k.limit(e(means)) if means else "")
        + (
            "<details class='zq-change'><summary>Change the answer"
            f"<span class='vh'> for {q(label)}</span></summary>"
            f"<p class='muted'>You can change it. {e(applies)}</p>{form}</details>"
            if form
            else ""
        )
    )


def waits(conn: sqlite3.Connection, run: dict | None, states: tuple) -> frozenset[str]:
    """The phones with no answer yet that a result of the audit on screen waits for: one it holds
    as inconclusive until then, or a near miss it did not offer (zone_hold.held_phones). None
    before an audit has finished: the question then comes with the files."""
    left = unanswered(conn) if run is not None and not run.get("partial") else frozenset()
    if not left or run is None:
        return frozenset()
    ids = {st.claim.id for st in states}
    source = str(run.get("evidence_from_run") or run["run_id"])
    near = [
        did
        for p in pipeline.finished_claims(conn, source)
        if p.get("claim_id") in ids
        for did in p.get(zone_hold.NEAR_HELD, ())
    ]
    return left & zone_hold.held_phones(conn, ((st.assumptions, st.checks) for st in states), near)
