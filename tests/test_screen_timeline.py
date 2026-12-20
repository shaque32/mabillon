"""The screen's Timeline rows and Gaps cards (ui/timeline_rows.py): each reads shorter than the
report's, and every value the report prints for it (how the date was read, each record's time
as stored and as printed, its locator and record id, what was searched) is still on the same
page, in view or one fold away. Each finding is in the report's own words. Synthetic demo case
only."""

from __future__ import annotations

import dataclasses
import html
import re
from datetime import UTC

import pytest

from core.casework import cases
from core.db import connect
from core.report import timeline as report
from core.report.fmt import e, q
from core.timeline import check
from core.timeline.check import FLAGGED, STATUS_TEXT
from core.timeline.settings import Settings
from eval import demo
from ui import records, timeline_rows
from ui.app import App, Request

PORT = 8766
HOST = {"host": f"127.0.0.1:{PORT}"}
S = Settings()


@pytest.fixture(scope="module")
def app(tmp_path_factory) -> App:
    root = tmp_path_factory.mktemp("demo")
    demo.reset(root)
    (case,) = cases.list_cases(demo.cases_dir(root))
    a = App(home=demo.cases_dir(root), port=PORT, model_check=None)
    a.open_case(case)
    a.case_db = case.db  # type: ignore[attr-defined]
    return a


@pytest.fixture()
def conn(app):  # noqa: ANN201
    c = connect(app.case_db)
    yield c
    c.close()


@pytest.fixture()
def views(conn):  # noqa: ANN201
    return report.compute(conn, S)


def _get(app: App, path: str, **query: str) -> str:
    return app.handle(Request("GET", path, query, dict(HOST))).body.decode()


def _text(markup: str) -> str:
    """HTML as the reader sees it: tags off, entities read."""
    return html.unescape(re.sub(r"<[^>]+>", "", markup))


def _row(page: str, stated_id: str) -> str:
    """One stated time's row on the Timeline page."""
    rest = page.split(f"id='{e(stated_id)}'>", 1)[1]
    return re.split(r"</li>(?:<li(?: class='flag')? id='|</ol>)", rest, maxsplit=1)[0]


def _noted(row, c) -> bool:  # noqa: ANN001
    """The row carries this record's note on its printed clock."""
    return bool(c.printed_parts) and c.printed_note in row.notes


def _far(row, c) -> bool:  # noqa: ANN001
    """A record the screen may fold in a row that matches: known to be further off, and not
    one a note about its printed clock speaks of."""
    return c.status == "differs" and not c.order_conflict and not _noted(row, c)


def _own_zone(row, data) -> bool:  # noqa: ANN001
    """The stated time was not read in the one zone the row's records are shown in."""
    st = row.stated
    return (st.zone is not None and st.zone != data.shared_zone()) or not report.read_as(st, data)


def _shown(row) -> list:  # noqa: ANN001
    return [c for lk in row.links for c in lk.shown] + list(row.nearby)


# ---------------------------------------------------------------- reading words


@pytest.mark.parametrize(
    ("seconds", "words"),
    [
        (0, "0 s"),
        (45, "45 s"),
        (60, "1 min"),
        (123, "2 min 3 s"),
        (3600, "1 h"),
        (3725, "1 h 2 min 5 s"),
    ],
)
def test_a_calls_length_reads_to_the_second(seconds, words) -> None:
    assert timeline_rows.duration(seconds) == words


def test_a_call_reads_as_a_sentence_and_keeps_every_field() -> None:
    said = timeline_rows.call_words("outgoing call from +12125550111 to +12125550122 (Marc), 123 s")
    assert said == "Outgoing call from +12125550111 to +12125550122 (Marc), 2 min 3 s"
    # a call with no length, or any text that is not the timeline's, keeps its own words
    assert (
        timeline_rows.call_words("missed call from A to B, duration not given")
        == "Missed call from A to B, duration not given"
    )
    assert timeline_rows.call_words("") == ""


def test_a_sentences_times_read_as_the_rows_do() -> None:
    said = timeline_rows.reading_times("is 5 h before it (2026-03-04 21:31:00 EST).")
    assert said == "is 5 h before it (Mar 4, 2026, 9:31:00 PM EST)."
    assert timeline_rows.reading_times("at 2026-03-05 00:00:09 UTC") == (
        "at Mar 5, 2026, 12:00:09 AM UTC"
    )
    # a zone with no letters (Asia/Dubai is "+04") reads the same way
    assert timeline_rows.reading_times("before it (2026-03-10 03:58:02 +04).") == (
        "before it (Mar 10, 2026, 3:58:02 AM +04)."
    )
    assert timeline_rows.reading_times("at 2026-03-10 03:58:02 -0330,") == (
        "at Mar 10, 2026, 3:58:02 AM -0330,"
    )
    # not a time, or not followed by a zone (the next word of the sentence): left as it is
    for text in (
        "page 2, ¶8",
        "2026-13-05 21:31:00 EST",
        "3/5/2026 2:31:00 AM(UTC+0)",
        "2026-03-04 21:31:00 and then",
        "2026-03-04 24:31:00 EST",
        "2026-03-04 21:61:00 EST",
        "2026-03-00 21:31:00 EST",
    ):
        assert timeline_rows.reading_times(text) == text


# ---------------------------------------------------------------- timeline


def test_a_row_is_short_and_says_its_columns_and_tiers_once(app, views) -> None:
    page = _get(app, "/timeline")
    lede = page.split("<h1>Timeline</h1>", 1)[1].split("<div class='tl-folds'>", 1)[0]
    assert timeline_rows.TIMELINE_TIERS in _text(lede)
    assert "Times are the phone's local time (America/New_York)" in _text(lede)
    assert records.EXCEL_ROW_NOTE in _text(lede)
    assert page.count("<div class='tl-head'>") == page.count("<ol class='tl'>") == 2
    for row in views.rows:
        mine = _row(page, row.stated.id)
        assert "<div class='meta'>Phone records</div>" not in mine
        assert "<div class='meta'>derived</div>" not in mine and " · document" not in mine
        # the status, in the report's words (the screen adds only a mark, no words)
        assert f"<div class='st'>{report.status_chip(row)}</div>" in re.sub(
            r"<svg class='i'.*?</svg>", "", mine
        )
        assert STATUS_TEXT[row.status] in mine
        in_view = re.sub(r"<details.*?</details>", "", mine, flags=re.S)
        for c in _shown(row):
            # no record id and no printed time in view; both in the row's fold
            assert e(c.record.id) not in in_view
            assert e(c.record.id) in mine


def test_how_a_date_was_read_is_in_view_only_where_it_explains_the_result(app, views) -> None:
    page = _get(app, "/timeline")
    seen = {True: 0, False: 0}
    for row in views.rows:
        read = e(report.read_as(row.stated, views.data)) or e(row.zone_label)
        mine = _row(page, row.stated.id)
        if not read:  # a date that could not be read has no "Read as" line to place
            continue
        assert mine.count(read) == 1  # on the row once: in view or in the sentence's fold
        in_view = re.sub(r"<details.*?</details>", "", mine, flags=re.S)
        needed = row.status in FLAGGED or _own_zone(row, views.data)
        assert (read in in_view) is needed
        assert ("The sentence and how its date was read</summary>" in mine) is not needed
        assert q(" ".join(row.stated.sentence.split())) in mine  # the sentence, always folded
        seen[needed] += 1
    assert seen[True] and seen[False]


def test_a_time_read_in_another_zone_than_its_records_says_so_in_view(views, conn) -> None:
    # a row that matches, with its stated time moved to UTC and said in UTC: the record still
    # sits inside it, and its line reads in the phone's zone, hours from the document's clock
    data, sources = views.data, records.Sources(conn)
    tz = check.zone(data.shared_zone())
    assert tz is not None
    row = next(
        r
        for r in views.rows
        if r.status == "matches" and r.stated.kind == "moment" and r.stated.zone is None
    )
    st = row.stated
    assert st.start is not None and st.end is not None
    start, end = (
        t.replace(tzinfo=tz).astimezone(UTC).replace(tzinfo=None) for t in (st.start, st.end)
    )
    said = dataclasses.replace(st, start=start, end=end, zone="UTC", zone_words="UTC")
    (drawn,) = check.timeline(data, [said], S)
    assert drawn.status in ("matches", "not_tied")
    read = e(report.read_as(said, data))
    assert read.startswith("Read as ") and " UTC (" in read
    mine = timeline_rows.timeline_rows([drawn], data, sources)
    in_view = re.sub(r"<details.*?</details>", "", mine, flags=re.S)
    assert mine.count(read) == 1 and read in in_view
    assert "<summary>The sentence</summary>" in mine
    # the same zone as the phones', stated by the document: one clock, so the line folds
    same = dataclasses.replace(st, zone=data.shared_zone(), zone_words="local time")
    (drawn,) = check.timeline(data, [same], S)
    mine = timeline_rows.timeline_rows([drawn], data, sources)
    in_view = re.sub(r"<details.*?</details>", "", mine, flags=re.S)
    assert e(report.read_as(same, data)) not in in_view
    assert "The sentence and how its date was read</summary>" in mine


def test_every_value_the_report_prints_for_a_record_is_on_its_row(app, views) -> None:
    page = _get(app, "/timeline")
    checked = 0
    for row in views.rows:
        mine = _row(page, row.stated.id)
        in_report = report.timeline_rows([row], views.data)
        for c in _shown(row):
            r = c.record
            # how far off, word for word as the report says it
            how = report.compared_how(c)
            assert how in in_report and how in mine
            # the stored time, the time as printed, the file, the locator and the record id
            assert e(r.when()) in mine and e(r.id) in mine and e(r.locator) in mine
            if r.ts_raw:
                assert f", printed {q(r.ts_raw)}" in mine
            # the UTC value Mabillon stores, beside the phone-local time the report prints
            assert r.ts_utc is not None
            assert f"{e(r.when())} (stored as {r.ts_utc:%Y-%m-%d %H:%M:%S} UTC)" in mine
            assert q(views.data.phone(r.source_id).file_name) in mine
            checked += 1
        for lk in row.links:
            assert report.link_head(lk) in in_report and report.link_head(lk) in mine
    assert checked >= 20


def test_a_row_that_matches_folds_the_records_further_off(app, views) -> None:
    page = _get(app, "/timeline")
    folded = 0
    for row in views.rows:
        mine = _row(page, row.stated.id)
        for lk in row.links:
            off = [c for c in lk.shown if _far(row, c)]
            at = [c for c in lk.shown if c not in off]
            if row.status != "matches" or lk.relation != "at" or not lk.ok or not off:
                continue
            n = lk.total - len(at)
            fold = mine.split(f"<details><summary>{n} more, {timeline_rows.FURTHER}</summary>", 1)
            assert len(fold) == 2
            inside = fold[1].split("</details>", 1)[0]
            for c in off:  # each is still listed, in the fold
                assert report.compared_how(c) in inside
            for c in at:
                assert report.compared_how(c) in fold[0]
            folded += 1
    assert folded
    # a flagged row keeps every record it lists in view
    for row in (r for r in views.rows if r.status in FLAGGED):
        assert f"more, {timeline_rows.FURTHER}</summary>" not in _row(page, row.stated.id)


def test_a_row_that_was_not_compared_says_why_and_has_no_read_as_line(views, conn) -> None:
    # the demo case has no such row: one of its stated times as a date that reads two ways
    st = dataclasses.replace(
        views.rows[-1].stated, kind="ambiguous", note="the date reads two ways"
    )
    (row,) = check.timeline(views.data, [st], S)
    assert row.status == "not_compared" and not row.zone_label
    assert not report.read_as(st, views.data)
    mine = timeline_rows.timeline_rows([row], views.data, records.Sources(conn))
    assert "Not compared: the date reads two ways." in _text(mine)
    assert STATUS_TEXT["not_compared"] in mine
    # nothing says how the date was read, in view or folded, and no empty line stands for it
    assert "Read as" not in mine and "<div class='meta'></div>" not in mine
    assert "<summary>The sentence</summary>" in mine
    assert q(" ".join(st.sentence.split())) in mine


def _matching_at_link(views):  # noqa: ANN001, ANN202
    """A demo row that matches, with a link that folds records further off."""
    for row in views.rows:
        for lk in row.links:
            far = [c for c in lk.shown if _far(row, c)]
            if row.status == "matches" and lk.relation == "at" and lk.ok and far:
                return row, lk, far
    raise AssertionError("the demo case has no matching row with a record further off")


def test_only_a_record_known_to_be_further_off_folds(views, conn) -> None:
    row, lk, far = _matching_at_link(views)
    sources = records.Sources(conn)
    summary = f"more, {timeline_rows.FURTHER}</summary>"
    assert summary in timeline_rows.link_block(row, lk, sources)
    # a link that states an order tests which side a record is on, not how close it is:
    # every record it lists stays in view
    for relation in ("after", "before", "sequence"):
        ordered = dataclasses.replace(lk, relation=relation)
        block = timeline_rows.link_block(row, ordered, sources)
        assert summary not in block
        for c in lk.shown:
            assert report.compared_how(c) in block
    # a record with no usable time, or on a phone with no zone, is not known to be further off
    for status in ("no_time", "no_zone"):
        unknown = dataclasses.replace(far[0], status=status, delta_s=None)
        swapped = tuple(unknown if c is far[0] else c for c in lk.shown)
        block = timeline_rows.link_block(row, dataclasses.replace(lk, shown=swapped), sources)
        in_view = re.sub(r"<details.*?</details>", "", block, flags=re.S)
        assert report.compared_how(unknown) in in_view
        n = lk.total - len(lk.shown) + len(far) - 1
        assert (f"<summary>{n} more, {timeline_rows.FURTHER}</summary>" in block) is (n > 0)
        if status == "no_time" and unknown.record.ts_raw:
            # with no time read, the line leads with the value the source printed
            lone = dataclasses.replace(unknown.record, ts_utc=None)
            line = timeline_rows.compared_line(dataclasses.replace(unknown, record=lone), sources)
            assert line.startswith(f"<li>Printed {q(lone.ts_raw)}: ")
    # a record the row's note about a printed clock speaks of stays in view, with that value
    parts = (("The report printed another clock.", False),)
    noted = dataclasses.replace(far[0], printed_parts=parts)
    swapped = tuple(noted if c is far[0] else c for c in lk.shown)
    speaks = dataclasses.replace(
        row, notes=(*row.notes, noted.printed_note), note_parts=(*row.note_parts, parts)
    )
    line = f", printed {q(noted.record.ts_raw)}: {report.compared_how(noted)}"
    block = timeline_rows.link_block(speaks, dataclasses.replace(lk, shown=swapped), sources)
    assert line in re.sub(r"<details.*?</details>", "", block, flags=re.S)
    # with no such note on the row, nothing explains a second clock: the value stays folded
    block = timeline_rows.link_block(row, dataclasses.replace(lk, shown=swapped), sources)
    assert line not in block


def test_a_phone_with_no_zone_is_marked_one_way_on_the_page(views, conn) -> None:
    data, sources = views.data, records.Sources(conn)
    known = next(c.record for row in views.rows for c in _shown(row))
    bare = dataclasses.replace(known, tz=None)
    assert bare.when().endswith("UTC (phone zone unknown)")  # the report's lines
    # the row's time in view, a summary's time and the page's note all say it that way
    assert _text(timeline_rows.clock(bare)).endswith(" UTC (phone zone unknown)")
    assert "device zone unknown" not in timeline_rows.clock(bare)
    assert timeline_rows.reading_times(bare.when()).endswith(" UTC (phone zone unknown)")
    note = _text(timeline_rows.reading_note([known, bare], data, sources))
    assert "except those marked phone zone unknown, which are UTC." in note
    assert "device zone unknown" not in note


def test_one_record_left_unlisted_reads_in_the_singular() -> None:
    assert timeline_rows._others(1) == "1 other is"
    assert timeline_rows._others(3) == "The other 3 are"


def test_the_demos_printed_clock_note_has_its_printed_value_beside_the_record(app, views) -> None:
    page = _get(app, "/timeline")
    seen = quiet = 0
    for row in views.rows:
        mine = _row(page, row.stated.id)
        in_view = re.sub(r"<details.*?</details>", "", mine, flags=re.S)
        said = {c.record.id for c in _shown(row) if _noted(row, c) and c.record.ts_raw}
        for c in _shown(row):
            # a record can be on the row twice (tied, and near it): noted once is noted
            printed = f", printed {q(c.record.ts_raw)}: "
            assert (printed in in_view) is (c.record.id in said) or not c.record.ts_raw
            seen += _noted(row, c)
        # a record that is only near the stated time has no such note, so no second clock
        if not any(_noted(row, c) for c in _shown(row)):
            assert ", printed " not in in_view
            quiet += any(c.printed_parts for c in row.nearby)
    assert seen and quiet


def test_a_message_opens_in_its_conversation_and_a_call_reads_in_words(app, views) -> None:
    page = _get(app, "/timeline")
    kinds = set()
    for row in views.rows:
        mine = _row(page, row.stated.id)
        for c in _shown(row):
            r = c.record
            kinds.add(r.kind)
            if r.kind == "message":
                assert f"id={r.id.replace(':', '%3A').replace('!', '%21')}" in mine
            else:
                assert q(timeline_rows.call_words(r.what)) in mine
                assert f"Call {q(r.what)}" not in mine
    assert kinds == {"message", "call"}
    assert "Open this message in its conversation" in page


def test_the_timeline_summary_gives_its_time_in_reading_words(app, views) -> None:
    page = _get(app, "/timeline")
    row = next(r for r in views.rows if r.status == "differs")
    assert "2026-03-04 21:31:00 EST" in row.summary  # what the report prints
    mine = _row(page, row.stated.id)
    summary = mine.split("<div class='recs'><div>", 1)[1].split("</div>", 1)[0]
    assert "(Mar 4, 2026, 9:31:00 PM EST)" in summary and "2026-03-04" not in summary
    assert 'the message &quot;<span class="q">its done</span>&quot;' in summary  # still cited


# ---------------------------------------------------------------- quiet stretches


def test_a_quiet_stretch_says_what_and_how_long_then_when(app, views) -> None:
    page = _get(app, "/gaps")
    assert views.gaps
    for g in views.gaps:
        head = (
            f"<div class='stmt'>No {report.gap_what(g)} for "
            f"{e(report.fmt_delta(g.seconds))}</div><div class='span'>"
            f"{timeline_rows.clock(g.before)} to {timeline_rows.clock(g.after)}</div>"
        )
        assert head in page
    assert "<div class='meta'>app · derived</div>" not in page


def test_every_card_keeps_what_was_searched_and_the_sources_coverage(app, views) -> None:
    page = _get(app, "/gaps")
    cards = page.split("<div class='gap'>")[1:]
    assert len(cards) == len(views.gaps)
    for card in cards:
        assert "<dt>Searched</dt><dd>" in card and " imported from " in card
        assert "it holds only what the examiner chose to include" in card
    for g in views.gaps:  # the report's own rows, word for word
        assert report.gap_facts(g, views.data) in page
        assert report.gap_facts(g, views.data) in report.gap_card(g, views.data)
    assert page.count(e(report.NOT_FOUND)) == 1  # the page's caveat, in view above every card


def test_a_cards_fold_keeps_the_stored_times_and_record_ids(app, views) -> None:
    page = _get(app, "/gaps")
    for g in views.gaps:
        either = (
            f"Last before: {e(g.before.when())} <span class='mono'>{e(g.before.id)}</span>; "
            f"first after: {e(g.after.when())} <span class='mono'>{e(g.after.id)}</span>."
        )
        assert either in report.gap_card(g, views.data)  # the report's sentence
        # under a plain head in the card's Read more; in its own fold on a card in the
        # threads fold, as before
        lead = (
            "<details class='exported'><summary>Exported values for these 2 records</summary>"
            if g.series.scope == "thread"
            else "<p class='meta'>Exported values for these 2 records</p>"
        )
        assert f"{lead}<p>{either}</p>" in page
        for r in (g.before, g.after):  # and the UTC value Mabillon stores
            assert r.ts_utc is not None
            assert f"{e(r.when())} (stored as {r.ts_utc:%Y-%m-%d %H:%M:%S} UTC)" in page
    in_view = re.sub(r"<details class='(?:exported|readmore)'>.*?</details>", "", page, flags=re.S)
    for g in views.gaps:
        assert e(g.before.id) not in in_view


def test_the_pace_caveat_and_the_tier_are_said_once_a_phone(app, views) -> None:
    page = _get(app, "/gaps")
    phones = {g.series.source_id for g in views.gaps}
    assert page.count(e(timeline_rows.PACE_NOTE)) == len(phones)
    assert page.count(e(timeline_rows.GAP_TIERS)) == len(phones)
    assert "That is a rate, not a count of missing records." not in page
    for g in views.gaps:
        assert (
            f"<dt>Pace</dt><dd>{g.per_day:.1f} a day; about {g.expected:.0f} would fall in this "
            "stretch at that pace.</dd>"
        ) in page
    note = page.split(e(timeline_rows.GAP_TIERS), 1)[1].split("</p>", 1)[0]
    assert "Times are the phone's local time (America/New_York)" in _text(note)


def test_the_report_is_what_it_was(conn, views) -> None:
    """The screen's rows are its own; the report's fragments still print every value in full."""
    section = report.report_section(conn, S)
    assert "<div class='tl-head'>" not in section and "Exported values" not in section
    row = next(r for r in views.rows if r.status == "differs")
    assert "Read as 2026-03-05 02:31 to 2026-03-05 02:32 America/New_York" in section
    assert "<div class='meta'>Phone records</div>" in section
    assert "That is a rate, not a count of missing records." in section
    assert e(row.summary) in _text(section) or row.summary in _text(section)
