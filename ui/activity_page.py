"""Examiner activity (/activity)."""

from __future__ import annotations

import sqlite3

from core.report.fmt import e, q, typed
from core.review import activity
from ui import log_words
from ui import records as screen_records
from ui.pages import Page, link

# ---------------------------------------------------------------- activity

ACTIVITY_NEWEST = 500


# The intro is one line. What it used to add (the trail stays out of the report unless included,
# and once included anyone who reads the report sees it) is said beside the report switch, where
# the choice is made.
ACTIVITY_LEDE = "Which claims and evidence you opened, and for how long."


def _step_item(s: activity.Step) -> str:
    p = s.payload
    if not s.is_view:
        item = s.evidence_id or s.claim_id
        return f"<span class='mono'>{e(item)}</span>" if item else ""
    bits = []
    ident = p.get("id")
    # ids, locators and query values come from the address or the case, not Mabillon's own words,
    # so they are shown as cited text (q), which the forbidden-word check leaves alone
    if p.get("page") == "/claim" and ident:
        bits.append(f"<a href='{e(link('/claim', id=str(ident)))}'>{q(str(ident))}</a>")
    elif p.get("page") == "/evidence" and ident:
        bits.append(f"<a href='{e(link('/evidence', id=str(ident)))}'>{q(str(ident))}</a>")
        if p.get("record_id"):
            bits.append(
                f"record {q(str(p['record_id']))} at {q(str(p.get('source_id', '')))} "
                f"{q(str(p.get('locator', '')))}"
            )
    elif ident:
        bits.append(q(str(ident)))
    listed = len(p.get("listed", [])) + int(p.get("listed_left_out", 0) or 0)
    if listed:
        bits.append(f"listed {listed} evidence item{'s' if listed != 1 else ''}")
    for k, v in (p.get("query") or {}).items():
        bits.append(f"{e(k)}={q(str(v))}")
    return "; ".join(bits)


def _report_switch(conn: sqlite3.Connection, page: Page) -> str:
    """The per-case switch for the report's Examiner activity table (off by default)."""
    on = activity.in_report(conn)
    # the warning sits where the choice is made
    state = (
        "<strong>In the report: included.</strong> Anyone who reads the report sees it."
        if on
        else "<strong>In the report: left out.</strong> Once included, anyone who reads the "
        "report sees it."
    )
    return page.form(
        "/activity/report",
        f"<p>{state}</p>"
        f"<input type='hidden' name='include' value='{'0' if on else '1'}'>"
        "<button type='submit'>"
        + ("Leave activity out of the report" if on else "Include activity in the report")
        + "</button>",
        "reportswitch",
        back="/activity",
    )


def activity_page(conn: sqlite3.Connection, page: Page, claim: str, show_all: bool) -> str:
    """The examiner's activity trail: page views and logged actions, per claim and in order."""
    trail = activity.steps(conn)
    total = activity.summary(trail)
    per = activity.by_claim(trail)
    claims = [
        cid
        for (cid,) in conn.execute("SELECT id FROM claims WHERE status != 'removed' ORDER BY id")
    ]
    idle = int(activity.IDLE.total_seconds() // 60)
    if total["views"]:
        seen = (
            f"{total['views']} page views in {total['sessions']} screen session"
            f"{'s' if total['sessions'] != 1 else ''}, by {typed(', '.join(total['examiners']))}, "
            f"from {screen_records.stamp(total['first_at'])} to "
            f"{screen_records.stamp(total['last_at'])}."
        )
    else:
        seen = "No page views are recorded for this case yet."
    out = [
        "<div class='pg-activity'>",
        "<h1>Activity</h1>",
        f"<p class='lede'>{e(ACTIVITY_LEDE)}</p>",
        "<details class='howcounted'><summary>How time on page is counted</summary>"
        "<p class='muted'>Time on page runs from opening a page to the next page opened. "
        "The screen runs no scripts, so Mabillon cannot tell what was on screen or read; a "
        f"stretch over {idle} minutes may include time away, and a page whose end was not "
        "recorded (the screen closed, or the next step came from elsewhere) is not timed; both "
        "are counted apart from totals. "
        "\u201cListed\u201d means the page linked to the item, not that it was opened.</p>"
        "</details>",
        # what was seen and the download on one line; the report switch under it
        f"<div class='actbar'><p>{seen}</p>"
        "<a class='dl' href='/activity.csv'>Download the trail (CSV)</a></div>",
        _report_switch(conn, page),
    ]
    out.append(
        "<h2>By claim</h2><table class='byclaim'><thead><tr><th>Claim</th>"
        "<th class='n'>Times opened</th><th>First opened (UTC)</th><th>Last opened (UTC)</th>"
        "<th class='n'>Time on its pages</th><th class='n'>Evidence items opened</th>"
        "<th class='n'>Evidence items listed</th><th class='n'>Actions</th></tr></thead>"
    )
    for cid in claims:
        a = per.get(cid)
        if a is None or not (a.opened or a.evidence_opened):
            out.append(
                f"<tr class='unopened'><td><a href='{e(link('/activity', claim=cid))}'>"
                f"{e(cid)}</a></td>"
                "<td>0</td><td colspan='5' class='muted'>not opened</td>"
                f"<td>{a.actions if a else 0}</td></tr>"
            )
            continue
        out.append(
            f"<tr><td><a href='{e(link('/activity', claim=cid))}'>{e(cid)}</a></td>"
            f"<td>{a.opened}</td><td class='when'>{screen_records.stamp(a.first_at)}</td>"
            f"<td class='when'>{screen_records.stamp(a.last_at)}</td>"
            f"<td>{e(activity.time_on_pages(a))}</td>"
            f"<td>{len(a.evidence_opened)}</td><td>{e(activity.listed_count(a))}</td>"
            f"<td>{a.actions}</td></tr>"
        )
    out.append("</table>")
    shown = [s for s in trail if not claim or s.claim_id == claim]
    cut = 0 if show_all else max(0, len(shown) - ACTIVITY_NEWEST)
    known = claim in claims  # an id typed into the address is shown as cited text, never linked
    head = f"Trail for claim {e(claim) if known else q(claim)}" if claim else "Trail"
    out.append(f"<h2>{head}</h2>")
    bar = []  # the trail's filter and paging links, as one row of controls
    if claim:
        bar.append("<a href='/activity'>Show every claim</a>")
        if known:
            bar.append(f"<a href='{e(link('/claim', id=claim))}'>Open claim {e(claim)}</a>")
        else:
            bar.append("<span class='muted'>No such claim in this case.</span>")
    if cut:
        more = {"claim": claim} if known else {}
        bar.append(
            f"<span class='muted'>Newest {ACTIVITY_NEWEST} of {len(shown)} shown.</span>"
            f"<a href='{e(link('/activity', all='1', **more))}'>Show all</a>"
        )
    if bar:
        out.append(f"<div class='trailbar'>{''.join(bar)}</div>")
    out.append(
        "<table class='trail'><thead><tr><th>#</th><th>When (UTC)</th><th>Examiner</th>"
        "<th>Page or action</th><th>Item</th><th class='n'>Time on page</th></tr></thead>"
    )
    for s in shown[cut:]:
        when = activity.duration(s.seconds, s.away) if s.is_view else ""
        # a page by its name; an action as the Audit log says it, without the reason given
        # (the log has it), or its id where it has no sentence
        said = "" if s.is_view else log_words.sentence(s.action, s.payload, brief=True)
        what = said or e(s.where)
        # only a page view has a time on the page: an action's item takes that cell's room too
        last = f"<td>{_step_item(s)}</td><td class='dur'>{e(when)}</td>"
        if not s.is_view:
            last = f"<td colspan='2'>{_step_item(s)}</td>"
        out.append(
            f"<tr><td>{s.seq}</td><td class='when'>{screen_records.stamp(s.at_utc)}</td>"
            f"<td>{typed(s.examiner)}</td><td>{what}</td>{last}</tr>"
        )
    out.append("</table></div>")
    return page.wrap("Activity", "".join(out), wide=True)
