"""Timeline check and Gaps pages of the review screen. Pure functions of the case database and
the case's timeline settings. The rows are the screen's own (ui/timeline_rows.py): the same
findings the report prints (core/report/timeline.py), in reading words, with the report's values
one fold away, so the screen and the report never disagree. Changing a setting goes through
core/timeline/settings.py, which writes the audit log.
"""

from __future__ import annotations

import sqlite3

from core.report.timeline import NOT_FOUND, compute, timeline_summary
from core.timeline.check import FLAGGED, STATUS_TEXT, TimelineRow
from core.timeline.gaps import MIN_EXPECTED
from core.timeline.settings import GAP_RANGE, TOLERANCE_RANGE, Settings
from ui import records as screen_records
from ui.pages import Page, e, read_more
from ui.timeline_rows import (
    TIMELINE_TIERS,
    excel_note,
    gap_lists,
    one_zone,
    shown_records,
    timeline_rows,
    times_note,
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
    """The page's summary in one line, in the status chips' own words: "19 dates or times: 1
    differs, 1 order differs, 6 matches, 11 no record tied." The full sentence
    (timeline_summary) is in the Read more under it."""
    n = len(rows)
    each = [
        f"{k} {STATUS_TEXT[status].lower()}"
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
        out.append(
            "<p class='muted'>No date or time to show. Import the government document on "
            "<a href='/setup'>Set up and run</a>.</p></div>"
        )
        return page.wrap("Timeline check", "".join(out), wide=True)
    flagged = [r for r in rows if r.status in FLAGGED]
    sources = screen_records.Sources(conn)
    data = views.data
    # said once for the page: the counts, the tiers and what an Excel row is in view; the
    # full summary in one Read more, with how to read the records' times when every time reads
    # in one known zone (with two zones, or a phone that states none, that note stays in view)
    shown = shown_records(rows)
    excel = excel_note(shown, sources)
    times = times_note(shown, data)
    folded = f"<p>{times}</p>" if times and one_zone(shown, data) else ""
    in_view = [e(TIMELINE_TIERS), "" if folded else times, excel]
    out.append(
        f"<p class='tl-summary'>{e(counts_line(rows))}</p>"
        "<div class='cited-note'>"
        + read_more(
            " ".join(x for x in in_view if x),
            f"<p>{e(timeline_summary(rows, s))}</p>{folded}",
            "about the comparisons and the times" if folded else "about the comparisons",
        )
        + "</div>"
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
            f"<h2>Not compared{_count(len(skipped))}</h2><p class='muted'>Dates that read more "
            "than one way. Mabillon never picks a month and day order.</p>"
            + timeline_rows(skipped, data, sources)
        )
    out.append("</div>")
    return page.wrap("Timeline check", "".join(out), wide=True)


def gaps_page(conn: sqlite3.Connection, page: Page, s: Settings) -> str:
    views = compute(conn, s, rows=False)
    out = [
        f"<div class='pg-gaps'><h1>Gaps</h1><p class='caveat'>{e(NOT_FOUND)}</p>",
        _folds(
            "<details class='more'><summary>When a stretch is listed</summary><p>A stretch is "
            "listed when it lasts at least the shortest quiet stretch in the case settings "
            f"({s.gap_hours} h) and the series' pace would put at least {MIN_EXPECTED} records "
            "in it.</p></details>",
            _settings_form(page, s, "/gaps"),
        ),
    ]
    if not views.data.phones:
        out.append(
            "<p class='muted'>No extraction report is imported yet. Import one on "
            "<a href='/setup'>Set up and run</a>.</p>"
        )
    else:
        out.append(gap_lists(views, screen_records.Sources(conn)))
    out.append("</div>")
    return page.wrap("Gaps", "".join(out), wide=True)
