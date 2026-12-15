"""The demo text trim (2026-12-09) on Timeline and Gaps: each page shows one short line where it
showed a paragraph, and the full wording sits in a native "Read more" fold on the same page.
Nothing is cut, and the limits stay in view: every quiet stretch keeps what was searched and
the source's coverage, a curated report's limit in short form, and the page's not-found caveat.
Synthetic demo case only."""

from __future__ import annotations

import dataclasses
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


@pytest.fixture(scope="module")
def sources(app):  # noqa: ANN001, ANN201, F811
    conn = connect(app._open().db)
    try:
        yield screen_records.Sources(conn)
    finally:
        conn.close()


class _OnePhone:
    """The case's records with one phone's row swapped, for a coverage the demo does not have."""

    def __init__(self, data, source_id: str, phone) -> None:  # noqa: ANN001
        self._data, self._sid, self._phone = data, source_id, phone

    def phone(self, source_id: str):  # noqa: ANN201
        return self._phone if source_id == self._sid else self._data.phone(source_id)


def _plain(markup: str) -> str:
    """Markup as words: tags off, entities read, spaces collapsed."""
    words = " ".join(html.unescape(re.sub(r"<[^>]+>", " ", markup)).split())
    return re.sub(r"\( ", "(", re.sub(r" ([,.;:)])", r"\1", words))


def _in_view(page: str) -> str:
    """The page without what any fold holds, a fold inside a fold included (the threads fold
    holds each card's exported values in a fold of its own)."""
    out, depth, at = [], 0, 0
    for m in re.finditer(r"<details\b|</details>", page):
        if depth == 0:
            out.append(page[at : m.start()])
        depth += 1 if m[0] != "</details>" else -1
        at = m.end()
    return html.unescape("".join(out) + page[at:])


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


def test_the_times_note_stays_in_view_unless_every_time_reads_in_one_zone(views) -> None:
    data = views.data
    recs = timeline_rows.shown_records(views.rows)
    assert timeline_rows.one_zone(recs, data)  # the demo: both phones in America/New_York
    bare = dataclasses.replace(recs[0], tz=None)  # a phone that states no zone
    assert not timeline_rows.one_zone([*recs, bare], data)
    assert timeline_rows.one_zone([], data) is False  # nothing to read: nothing to fold


# ---------------------------------------------------------------- gaps


def _cards(page: str) -> list[str]:
    # a card ends where the next card, or the next phone's heading, starts
    return [c.split("<h2>", 1)[0] for c in page.split("<div class='gap'>")[1:]]


def _in_page_order(views):  # noqa: ANN001, ANN202
    """The cards as the page lists them: each phone's widest first, then its threads."""
    out = []
    for sid in views.data.phones:
        mine = [g for g in views.gaps if g.series.source_id == sid]
        out += sorted((g for g in mine if g.series.scope != "thread"), key=lambda g: -g.expected)
        out += sorted((g for g in mine if g.series.scope == "thread"), key=lambda g: -g.expected)
    return out


def test_every_card_shows_what_was_searched_and_the_curated_limit(app, views) -> None:  # noqa: F811
    page = get(app, "/gaps")
    cards = _cards(page)
    assert len(cards) == len(views.gaps)
    short = 0
    for g, card in zip(_in_page_order(views), cards, strict=True):
        phone = views.data.phone(g.series.source_id)
        # the report's full Searched line, word for word, on every card
        assert report.gap_facts(g, views.data) in card
        if g.series.scope == "thread":  # inside the threads fold: the card as it was, said once
            assert card.count("<dt>Searched</dt>") == 1 and "class='readmore'" not in card
            continue
        shown = _plain(re.sub(r"<details class='readmore'>.*?</details>", "", card, flags=re.S))
        assert f"Searched {_plain(report.gap_what(g))} in {phone.file_name}, " in shown
        assert "a quiet stretch may only reflect the examiner's choice" in shown
        assert "it holds only what the examiner chose to include" not in shown
        short += 1
    assert short >= 3
    # the page's not-found caveat stays in view, once, above every card
    assert _in_view(page).count(report.NOT_FOUND) == 1


def test_a_source_with_no_short_wording_shows_the_reports_coverage_words(views) -> None:
    g = views.gaps[0]
    phone = views.data.phone(g.series.source_id)
    full = dataclasses.replace(phone, fidelity="full_extraction")
    data = _OnePhone(views.data, g.series.source_id, full)
    assert "full_extraction" not in timeline_rows.SHORT_FIDELITY
    line = _plain(timeline_rows.searched(g, data))
    assert line.endswith(f"{_plain(report.FIDELITY['full_extraction'])}.")


def test_records_with_no_usable_time_stay_in_view_on_the_card(views, sources) -> None:
    g = next(x for x in views.gaps if x.series.scope != "thread")
    assert timeline_rows.untimed(g) == ""  # the demo has none
    some = dataclasses.replace(g, series=dataclasses.replace(g.series, untimed=12))
    limit = timeline_rows.untimed(some)
    assert limit in report.gap_facts(some, views.data)  # the report's row, word for word
    card = timeline_rows.gap_card(some, views.data, sources)
    shown = re.sub(r"<details class='readmore'>.*?</details>", "", card, flags=re.S)
    assert "12 records in this series have no usable time and could fall in this stretch" in shown
    assert card.count(limit) == 1  # said once: in view, not again in the fold
    # a card inside the threads fold shows the report's rows whole
    assert limit in timeline_rows.gap_card(some, views.data, sources, folded=False)


def test_a_cards_detail_is_in_its_read_more_and_never_a_fold_in_a_fold(app, views) -> None:  # noqa: F811
    page = get(app, "/gaps")
    shown = _plain(_in_view(page))
    for g in views.gaps:
        pace = f"{g.per_day:.1f} a day; about {g.expected:.0f} would fall in this stretch"
        assert pace not in shown and pace in _plain(page)
    # the old card's long coverage wording is no longer in view
    assert "it holds only what the examiner chose to include" not in shown
    # each card's fold is named by the card's own first time
    for g in views.gaps:
        if g.series.scope != "thread":
            when = _plain(timeline_rows.clock(g.before))
            assert f"Read more: about the quiet stretch from {when}" in _plain(page)
    # a Read more holds no fold, and none sits inside another fold
    for fold in folds(page):
        assert "<details" not in fold
    assert "class='readmore'" not in "".join(
        re.findall(r"<details>.*?</details>", page.split("<h1>Gaps</h1>", 1)[1], flags=re.S)
    )


def test_the_strip_keeps_its_caption_and_the_pace_note_stays_in_view(app, views) -> None:  # noqa: F811
    page = get(app, "/gaps")
    shown = _plain(_in_view(page))
    phones = {g.series.source_id for g in views.gaps}
    # the pace figures at the right of the strip are labelled, and said to be a rate, in view
    assert shown.count("at the right, each app's pace between its first and last record") == len(
        views.strips
    )
    assert shown.count(timeline_rows.PACE_NOTE) == len(phones)
    assert shown.count(timeline_rows.GAP_TIERS) == len(phones)
    # how to read the times is in the phone's Read more (one zone on the demo)
    assert "Times are the phone's local time" not in shown
    assert any(
        "Times are the phone's local time (America/New_York)" in _plain(f) for f in folds(page)
    )
