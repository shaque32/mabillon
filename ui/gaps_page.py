"""Gaps in the records (/gaps). A pure function of the case database and the case's timeline
settings (core/timeline/settings.py), which it shares with Timeline. The findings are the ones
the report prints (core/report/timeline.py); a card's in-view Searched line is the screen's short
form of the report's line, which is in the card's Read more.
"""

from __future__ import annotations

import sqlite3

from core.report.timeline import NOT_FOUND, compute
from core.timeline.gaps import MIN_EXPECTED
from core.timeline.settings import Settings
from ui import records as screen_records
from ui.pages import Page, e
from ui.timeline_pages import _folds, _settings_form
from ui.timeline_rows import gap_lists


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
