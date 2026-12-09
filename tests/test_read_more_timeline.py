"""The demo text trim (2026-12-09) on Timeline and Gaps: each page shows one short line where it
showed a paragraph, and the full wording sits in a native "Read more" fold on the same page.
Nothing is cut, and the limits stay in view: every quiet stretch keeps what was searched and
the source's coverage, a curated report's limit in short form, and the page's not-found caveat.
Synthetic demo case only."""

from __future__ import annotations

import html
import re

import pytest

from core.db import connect
from core.report import timeline as report
from core.timeline.check import STATUS_TEXT
from tests.test_read_more import app, folds, get, visible  # noqa: F401
from ui import records as screen_records
from ui import timeline_rows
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
    assert line == "19 dates or times: 1 differs, 1 order differs, 6 matches, 11 no record tied."
    assert line in shown
    # the 48-word summary, every word, in the fold and no longer in view
    summary = report.timeline_summary(views.rows, app._timeline())
    assert summary in folded and summary not in shown
    # the tiers and what an Excel row is stay in view; how to read the times is in the fold
    assert timeline_rows.TIMELINE_TIERS in shown
    assert screen_records.EXCEL_ROW_NOTE in shown
    assert "Times are the phone's local time (America/New_York)" in folded


def test_a_counts_line_uses_the_status_words_and_counts_every_row(views) -> None:
    line = counts_line(views.rows)
    total = sum(int(n) for n in re.findall(r"(\d+) [a-z]", line.split(": ", 1)[1]))
    assert total == len(views.rows)
    for status in {r.status for r in views.rows}:
        assert STATUS_TEXT[status].lower() in line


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
        shown = _plain(visible(_row(page, row.stated.id)))
        for c in [c for lk in row.links for c in lk.shown] + list(row.nearby):
            folded_off = row.status == "matches" and c.status not in ("inside", "within")
            if folded_off:  # further than the tolerance: in the row's "N more" fold already
                continue
            r = c.record
            assert f"{views.data.phone(r.source_id).file_name}, " in shown
            row_no = r.locator.rsplit("!", 1)[-1]
            assert f"Excel row {row_no}" in shown
            assert re.search(r"\d{1,2}:\d\d:\d\d [AP]M E[SD]T", shown)  # a time with its zone
            checked += 1
    assert checked >= 15


# ---------------------------------------------------------------- gaps


def test_every_card_shows_what_was_searched_and_the_curated_limit(app, views) -> None:  # noqa: F811
    page = get(app, "/gaps")
    cards = page.split("<div class='gap'>")[1:]
    assert len(cards) == len(views.gaps)
    for g, card in zip(_in_page_order(views), cards, strict=True):
        card = card.split("<div class='gap'>", 1)[0]
        phone = views.data.phone(g.series.source_id)
        shown = _plain(re.sub(r"<details class='readmore'>.*?</details>", "", card, flags=re.S))
        assert f"Searched {_plain(report.gap_what(g))} in {phone.file_name}, " in shown
        assert "a quiet stretch may only reflect the examiner's choice" in shown
        # the report's full Searched line, word for word, one click away on the same card
        assert report.gap_facts(g, views.data) in card
        assert _plain(report.FIDELITY["curated_report"]) in _plain(card)
    # the page's not-found caveat stays in view, once, above every card
    assert visible(page).count(report.NOT_FOUND) == 1


def _in_page_order(views):  # noqa: ANN001, ANN202
    """The cards as the page lists them: each phone's widest first, then its threads."""
    out = []
    for sid in views.data.phones:
        mine = [g for g in views.gaps if g.series.source_id == sid]
        out += sorted((g for g in mine if g.series.scope != "thread"), key=lambda g: -g.expected)
        out += sorted((g for g in mine if g.series.scope == "thread"), key=lambda g: -g.expected)
    return out


def test_a_cards_detail_is_in_its_read_more_and_never_a_fold_in_a_fold(app, views) -> None:  # noqa: F811
    page = get(app, "/gaps")
    shown = _plain(visible(page))
    for g in views.gaps:
        assert _plain(timeline_rows.pace(g)) not in shown
        assert _plain(timeline_rows.pace(g)) in _plain(page)
    # the repeated lines of the old card are no longer in view
    assert "That is a rate, not a count of missing records." not in shown
    assert "it holds only what the examiner chose to include" not in shown
    # no <details> opens inside another one
    depth = 0
    for tag in re.findall(r"</?details\b", page):
        depth += 1 if tag == "<details" else -1
        assert depth <= 1


def test_the_strip_caption_is_short_and_whole_in_the_phones_read_more(app, views) -> None:  # noqa: F811
    page = get(app, "/gaps")
    full = (
        "records per local day, America/New_York; shaded: a quiet stretch listed below; at the "
        "right, each app's pace between its first and last record, as the cards give it"
    )
    shown = _plain(visible(page))
    assert "records per local day, America/New_York; shaded: a quiet stretch listed below" in shown
    assert "as the cards give it" not in shown
    assert any(full in _plain(f) for f in folds(page))
    assert full in _plain(report.strip_block(views.strips[0], views.gaps, views.data))
    assert shown.count(timeline_rows.GAP_TIERS) == len(views.data.phones)
