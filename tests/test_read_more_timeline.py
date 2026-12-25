"""The demo text trim (2026-12-09) on Timeline: the page shows one short line where it showed a
paragraph, and the full wording sits in a native "Read more" fold on the same page. Nothing is
cut. (Gaps in the records folds its detail in its own way: tests/test_gaps_page.py.) Synthetic
demo case only."""

from __future__ import annotations

import html
import re

import pytest

from core.db import connect
from core.report import timeline as report
from core.report.fmt import q
from core.timeline.check import STATUS_TEXT
from tests.test_read_more import FOLD, app, folds, get, visible  # noqa: F401
from ui import pages, timeline_rows
from ui import records as screen_records
from ui.timeline_pages import counts_line


@pytest.fixture(scope="module")
def views(app):  # noqa: ANN001, ANN201, F811
    conn = connect(app._open().db)
    try:
        return report.compute(conn, app._timeline())
    finally:
        conn.close()


def _plain(markup: str) -> str:
    """Markup as words: tags off, entities read, spaces collapsed."""
    words = " ".join(html.unescape(re.sub(r"<[^>]+>", " ", markup)).split())
    return re.sub(r"\( ", "(", re.sub(r" ([,.;:)])", r"\1", words))


def _row(page: str, stated_id: str) -> str:
    rest = page.split(f"id='{stated_id}'>", 1)[1]
    return re.split(r"</li>(?:<li(?: class='flag')? id='|</ol>)", rest, maxsplit=1)[0]


# ---------------------------------------------------------------- timeline


def test_the_timeline_head_is_one_line_of_counts_and_folds_the_summary(app, views) -> None:  # noqa: F811
    page = get(app, "/timeline")
    head = page.split("<h1>Timeline</h1>", 1)[1].split("<div class='tl-folds'>", 1)[0]
    shown, folded = _plain(visible(head)), _plain(" ".join(folds(head)))
    line = counts_line(views.rows)
    assert line == (
        "19 dates or times: Not at the stated time 1, Order differs 1, At the stated time 6, "
        "No record tied 11."
    )
    assert line in shown and report.DATES_AS_WRITTEN in shown
    # the 48-word summary, every word, in the fold and no longer in view
    summary = report.timeline_summary(views.rows, app._timeline())
    assert summary in folded and summary not in shown
    # the page's note stays in view, whole: the tiers, each phone's zone by its full name and
    # what an Excel row is
    assert timeline_rows.TIMELINE_TIERS in shown
    assert "Times are the phone's local time (America/New_York)" in shown
    assert screen_records.EXCEL_ROW_NOTE in shown


def test_a_counts_line_reads_the_same_for_one_row_and_for_many(views) -> None:
    line = counts_line(views.rows)
    total = sum(int(n) for n in re.findall(r" (\d+)[,.]", line.split(": ", 1)[1]))
    assert total == len(views.rows)
    for status in {r.status for r in views.rows}:
        assert STATUS_TEXT[status] in line
    differs = [r for r in views.rows if r.status == "differs"]
    assert counts_line(differs * 2) == "2 dates or times: Not at the stated time 2."
    assert counts_line(differs) == "1 date or time: Not at the stated time 1."


def test_a_row_keeps_its_explanation_and_notes_in_view(app, views) -> None:  # noqa: F811
    # a row is already short: a Read more there would hide why it has its status
    page = get(app, "/timeline")
    for row in views.rows:
        mine = _row(page, row.stated.id)
        assert "class='readmore'" not in mine
        shown = _plain(visible(mine))
        assert STATUS_TEXT[row.status] in shown
        assert _plain(timeline_rows._summary(row)) in shown
        if row.notes:
            assert _plain(timeline_rows._notes(row)) in shown


def test_every_record_keeps_its_file_row_and_zoned_time_in_view(app, views) -> None:  # noqa: F811
    page = get(app, "/timeline")
    checked = 0
    for row in views.rows:
        mine = _row(page, row.stated.id)
        in_view = re.sub(r"<details\b.*?</details>", "", mine, flags=re.S)
        lines = [_plain(x) for x in re.findall(r"<li>.*?</li>", in_view, flags=re.S)]
        for c in [c for lk in row.links for c in lk.shown] + list(row.nearby):
            if row.status == "matches" and c.status not in ("inside", "within"):
                continue  # further than the tolerance: in the row's "N more" fold already
            r = c.record
            where = f"{views.data.phone(r.source_id).file_name}, "
            row_no = f"Excel row {r.locator.rsplit('!', 1)[-1]}"
            # this record's own line: its file, its Excel row and its time with the zone
            mine_ = [x for x in lines if where in x and x.endswith(row_no)]
            assert mine_, (row.stated.id, r.id)
            assert all(re.search(r"\d{1,2}:\d\d:\d\d [AP]M E[SD]T", x) for x in mine_)
            checked += 1
    assert checked >= 15


def test_a_folds_name_can_end_in_cited_source_text() -> None:
    cited = q("item1.xlsx")  # source text keeps its citation mark inside the name
    out = pages.read_more("", "<p>x</p>", "about the stretch on", cited=f" {cited}")
    assert f"<summary>Read more<span class='vh'>: about the stretch on {cited}</span>" in out
    # and is not dropped when it is the whole name
    assert f"<span class='vh'>: {cited}</span>" in pages.read_more("", "<p>x</p>", cited=cited)
