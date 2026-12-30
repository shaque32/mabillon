"""The Timeline page of the review screen (Gaps: ui/gaps_page.py). A pure function of the case
database and the case's timeline settings. The rows are the screen's own (ui/timeline_rows.py):
the same findings the report prints (core/report/timeline.py), in reading words, with the
report's values one fold away, so the screen and the report never disagree. Changing a setting
goes through core/timeline/settings.py, which writes the audit log.
"""

from __future__ import annotations

import sqlite3

from core.report.timeline import DATES_AS_WRITTEN, compute, timeline_summary
from core.timeline.check import FLAGGED, STATUS_TEXT, TimelineRow
from core.timeline.settings import GAP_RANGE, TOLERANCE_RANGE, Settings
from ui import records as screen_records
from ui.pages import Page, e, read_more
from ui.timeline_rows import (
    TIMELINE_TIERS,
    reading_note,
    shown_records,
    timeline_rows,
)


def _settings_form(page: Page, s: Settings, back: str) -> str:
    form = page.form(
        "/timeline/settings",
        "<div class='fields'>"
        "<label class='field'>Time tolerance<span class='unit-input'>"
        f"<input type='number' name='tolerance_min' required inputmode='numeric' "
        f"min='{TOLERANCE_RANGE[0]}' max='{TOLERANCE_RANGE[1]}' value='{s.tolerance_min}'>"
        "<span class='unit'>min</span></span></label>"
        "<label class='field'>Shortest quiet stretch<span class='unit-input'>"
        f"<input type='number' name='gap_hours' required inputmode='numeric' "
        f"min='{GAP_RANGE[0]}' max='{GAP_RANGE[1]}' value='{s.gap_hours}'>"
        "<span class='unit'>hours</span></span></label>"
        "</div><div class='actions'><button type='submit' class='primary'>Save settings</button>"
        "</div>",
        cls="box settings",
        back=back,
    )
    return (
        "<details class='case-settings'><summary>Case settings: tolerance "
        f"{s.tolerance_min} min, shortest quiet stretch {s.gap_hours} h</summary>{form}</details>"
    )


def counts_line(rows: list[TimelineRow]) -> str:
    """The page's summary in one line: each status as its chip names it, with its count, so
    the words read the same for one row and for many: "19 dates or times: Not at
    the stated time 1, Order differs 1, At the stated time 6, No record tied 11." The full
    sentence (timeline_summary) is in the Read more under it."""
    n = len(rows)
    each = [
        f"{STATUS_TEXT[status]} {k}"
        for status in STATUS_TEXT
        if (k := sum(1 for r in rows if r.status == status))
    ]
    return f"{n} {'date or time' if n == 1 else 'dates or times'}: {', '.join(each)}."


def _count(n: int) -> str:
    return f" <span class='n'>{n}</span>"


def _folds(*details: str) -> str:
    """The page's explanation and its settings, folded side by side; an open one takes the row."""
    return f"<div class='tl-folds'>{''.join(details)}</div>"


def timeline_page(conn: sqlite3.Connection, page: Page, s: Settings) -> str:
    views = compute(conn, s, gaps=False)
    rows = views.rows
    folds = _folds(
        "<details class='more'><summary>How Mabillon reads the dates</summary><p>Code reads the "
        "dates and ties a record to a statement only by the quoted words or call number in the "
        "same sentence. Times without a zone are read in the phone's own zone, never in the "
        "offset a report printed.</p></details>",
        _settings_form(page, s, "/timeline"),
    )
    out = [
        "<div class='pg-timeline'><h1>Timeline</h1>",
    ]
    if not rows:
        out.append(folds)
        documents = conn.execute("SELECT COUNT(*) FROM govdocs").fetchone()[0]
        none = {
            0: "No date or time to show. Import the government document on "
            "<a href='/setup'>Set up and run</a>.",
            1: "The document states no date or time Mabillon can read.",
        }.get(documents, "The documents state no date or time Mabillon can read.")
        out.append(f"<p class='muted'>{none}</p></div>")
        return page.wrap("Timeline check", "".join(out), wide=True)
    flagged = [r for r in rows if r.status in FLAGGED]
    sources = screen_records.Sources(conn)
    data = views.data
    # the counts in one line; the full summary under Read more; then the page's note as it
    # was: the tiers, how to read the records' times (each phone's zone by its full name) and
    # what an Excel row is
    shown = shown_records(rows)
    note = " ".join(x for x in (e(TIMELINE_TIERS), reading_note(shown, data, sources)) if x)
    out.append(
        f"<p class='tl-summary'>{e(counts_line(rows))}</p>"
        + read_more("", f"<p>{e(timeline_summary(rows, s))}</p>", "about the comparisons")
        + f"<p class='muted'>{e(DATES_AS_WRITTEN)}</p>"
        + f"<p class='muted cited-note'>{note}</p>"
    )
    out.append(folds)
    if flagged:
        out.append(
            f"<h2>Differences{_count(len(flagged))}</h2>" + timeline_rows(flagged, data, sources)
        )
    rest = [r for r in rows if r.status not in FLAGGED and r.status != "not_compared"]
    if rest:
        out.append(
            f"<h2>In time order{_count(len(rest))}</h2>" + timeline_rows(rest, data, sources)
        )
    skipped = [r for r in rows if r.status == "not_compared"]
    if skipped:
        out.append(
            f"<h2>Not compared{_count(len(skipped))}</h2><p class='muted'>Dates and times "
            "with no one reading. Each says why. Mabillon never picks a month and day order.</p>"
            + timeline_rows(skipped, data, sources)
        )
    out.append("</div>")
    return page.wrap("Timeline check", "".join(out), wide=True)
