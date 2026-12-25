"""The screen's record rows (ui/records.py): a record reads as one calm row, and every value the
longer line showed (the UTC time, the time as printed, the record id, the spreadsheet row and
what that row number means, the tier, the direction) is still on the same page, one fold away.
Synthetic demo case only."""

from __future__ import annotations

import html
import re
from dataclasses import replace

import pytest

from core.audit.context import ContextLine
from core.casework import cases
from core.contracts import ProvenanceTier
from core.db import connect
from core.report.fmt import q
from core.report.html import record_line
from core.restore.view import Line, context_view, related_threads
from core.review.status import ClaimState, claim_state
from eval import demo
from ui import records, talk
from ui.app import App, Request

PORT = 8766
HOST = {"host": f"127.0.0.1:{PORT}"}
M948 = "msg:item1:Chats!948"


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


def _get(app: App, path: str, **query: str) -> str:
    return app.handle(Request("GET", path, query, dict(HOST))).body.decode()


def _text(markup: str) -> str:
    """HTML as the reader sees it: tags off, entities read."""
    return html.unescape(re.sub(r"<[^>]+>", "", markup))


def _folds(body: str, cls: str) -> list[str]:
    """The inside of every <details class=cls> on a page (none of them nests another)."""
    return re.findall(rf"<details class='{cls}'>(.*?)</details>", body, re.S)


def _stored(body: str) -> dict[str, list[str]]:
    """The table of stored values in the last fold of a page that shows a conversation: each
    row's cells as the reader sees them, by its row in the file."""
    record = body.split("<summary>For the record</summary>", 1)[1]
    table = record.split("<div class='pl-recs'>", 1)[1].split("</table>", 1)[0]
    rows = [
        [_text(cell) for cell in re.findall(r"<td[^>]*>(.*?)</td>", row, re.S)]
        for row in table.split("<tr>")[2:]
    ]
    return {row[0]: row for row in rows}


def _line(sender: str, direction: str, **kw: object) -> Line:
    base = {
        "record_id": "msg:x:Chats!2",
        "source_id": "x",
        "locator": "Chats!2",
        "shown_as": None,
        "utc": "2026-03-10 15:16:44 UTC",
        "local": "2026-03-10 11:16:44 EDT (UTC-04:00)",
        "raw": "3/10/2026 3:16:44 PM(UTC+0)",
        "body": "ok",
        "tier": ProvenanceTier.OBSERVED,
    }
    return Line(sender=sender, direction=direction, **{**base, **kw})  # type: ignore[arg-type]


# ---------------------------------------------------------------- one time format


@pytest.mark.parametrize(
    ("local", "date", "clock", "caveat"),
    [
        ("2026-03-10 11:16:44 EDT (UTC-04:00)", "Mar 10, 2026", "11:16:44 AM EDT", ""),
        ("2026-02-20 19:02:11 EST (UTC-05:00)", "Feb 20, 2026", "7:02:11 PM EST", ""),
        ("2026-03-13 00:03:27 EDT (UTC-04:00)", "Mar 13, 2026", "12:03:27 AM EDT", ""),
        ("2026-12-01 12:00:00 +03 (UTC+03:00)", "Dec 1, 2026", "12:00:00 PM +03", ""),
        (
            "2026-03-10 15:16:44 UTC (device zone unknown)",
            "Mar 10, 2026",
            "3:16:44 PM UTC",
            "device zone unknown",
        ),
    ],
)
def test_a_local_time_reads_in_words(local, date, clock, caveat) -> None:
    r = records.reading(local)
    assert r is not None and (r.date, r.clock, r.caveat) == (date, clock, caveat)


def test_the_full_time_with_its_offset_stays_in_the_hover_title() -> None:
    full = "2026-03-10 11:16:44 EDT (UTC-04:00)"
    assert records.when(full) == (
        f"<span class='lt' title='{full}'>Mar 10, 2026, 11:16:44 AM EDT</span>"
    )
    assert records.when(full, date=False).endswith(">11:16:44 AM EDT</span>")


def test_a_time_shown_in_utc_says_the_zone_is_unknown_in_view() -> None:
    assert records.when("2026-03-10 15:16:44 UTC (device zone unknown)").endswith(
        "3:16:44 PM UTC</span> (device zone unknown)"
    )


@pytest.mark.parametrize(
    "text", ["time unknown", "time unknown (source shows '3/10')", "", "2026-13-01 10:00:00 X (y)"]
)
def test_a_time_that_cannot_be_read_prints_as_stored(text) -> None:
    assert records.reading(text) is None
    assert records.when(text) == text.replace("'", "&#x27;")


ZONED = "2026-03-10 11:16:44 EDT (UTC-04:00)"
UTC_ONLY = "2026-03-10 15:16:44 UTC (device zone unknown)"


def test_the_note_on_times_says_utc_where_the_phones_zone_is_unknown() -> None:
    assert _text(records.time_note([ZONED, ZONED])) == (
        "Times are the phone's local time, derived from UTC and the phone's time zone."
    )
    assert _text(records.time_note([UTC_ONLY, ""])) == (
        "Times are UTC: the phone's time zone is unknown."
    )
    assert "except those marked device zone unknown, which are UTC" in records.time_note(
        [ZONED, UTC_ONLY]
    )
    assert records.time_note(["", "time unknown"]) == ""


def test_the_note_names_the_phones_zone_in_full(conn) -> None:
    # a time in view ends in the zone's short name; the full name settles which zone it is
    sources = records.Sources(conn)
    assert records.zone_names(sources) == "America/New_York"
    assert _text(records.time_note([ZONED], "America/New_York")) == (
        "Times are the phone's local time (America/New_York), derived from UTC and the phone's "
        "time zone."
    )
    assert "(America/New_York)" in records.note(records.record_rows(conn, [M948]), sources)


def test_the_note_names_only_the_zones_of_the_phones_the_rows_are_from(conn) -> None:
    conn.execute("UPDATE devices SET timezone = 'America/Chicago' WHERE id = 'dev:item2'")
    try:
        sources = records.Sources(conn)
        both = records.zone_names(sources)
        assert "America/New_York" in both and "America/Chicago" in both
        assert records.zone_names(sources, {"dev:item1"}) == "America/New_York"
        assert records.zone_names(sources, ()) == ""
        note = records.note(records.record_rows(conn, [M948], sources=sources), sources)
        assert "(America/New_York)" in note and "Chicago" not in note
        # with both phones' rows, each zone is named with its phone and its file, and both
        # names are cited as the source's text, never said in the tool's own words
        assert "in item1.xlsx: America/New_York" in _text(both)
        assert "in item2.xlsx: America/Chicago" in _text(both)
        assert '<span class="q">item2.xlsx</span>' in both
        assert '<span class="q">Samsung Galaxy S22 (SM-S901U)</span>' in both
    finally:
        conn.rollback()


def test_the_note_is_left_out_when_no_row_has_a_time_or_an_excel_row(conn) -> None:
    sources = records.Sources(conn)
    (row,) = records.record_rows(conn, [M948], sources=sources)
    assert records.note([replace(row, local="", source_id="")], sources) == ""
    # a row in an Excel report says, in view, what its row number is
    assert _text(records.note([replace(row, local="")], sources)) == records.EXCEL_ROW_NOTE
    assert _text(records.note([row], sources)).endswith(records.EXCEL_ROW_NOTE)


def test_a_row_with_no_time_does_not_read_as_the_day_above(conn) -> None:
    rows = records.record_rows(conn, [M948, "msg:item1:Chats!949"])
    untimed = [
        rows[0],
        replace(rows[1], local="time unknown (source shows '3/12')"),
        replace(rows[1], local=""),
    ]
    out = records.table(untimed, records.Sources(conn))
    # a value the source printed but Mabillon did not read as a time is not "no date"
    assert "<td class='d'>date not read</td><td class='t'>time unknown (source" in out
    assert "<td class='d'>no date</td><td class='t'></td>" in out
    # a message the source gives no time for at all has no date to read
    bare = records.table([rows[0], replace(rows[1], local="time unknown")], records.Sources(conn))
    assert "<td class='d'>no date</td><td class='t'>time unknown</td>" in bare


def test_an_attachment_takes_its_messages_time(conn) -> None:
    att, msg = conn.execute("SELECT id, message_id FROM attachments LIMIT 1").fetchone()
    (a, m) = records.record_rows(conn, [att, msg])
    assert a.local == m.local and records.reading(a.local) is not None
    assert a.device == m.device == "dev:item1" and a.carrier == msg and not m.carrier
    # the time is not the attachment's own, and the row and the one-line form both say so
    sources = records.Sources(conn)
    table = records.table([a], sources)
    assert "no date" not in table and records.CARRIED_TIME_NOTE in table
    # with no time on its message, the row shows none and does not say whose it is
    bare = replace(a, local="time unknown")
    assert records.CARRIED_TIME_NOTE not in records.table([bare, m], sources)
    assert "attached to" not in records.line(conn, att, sources, row=bare)
    assert records.CARRIED_TIME_NOTE not in records.table([m], sources)
    assert "(the time of the message it is attached to)" in records.line(conn, att, sources)


def test_an_attachments_fold_gives_its_messages_exported_time(app, conn) -> None:
    from ui import pages

    att, msg = conn.execute("SELECT id, message_id FROM attachments LIMIT 1").fetchone()
    (row,) = records.record_rows(conn, [att])
    fold = pages._carrier_line(conn, row)
    assert record_line(conn, msg) in fold and f"<span class='mono'>{msg}</span>" in fold
    assert pages._carrier_line(conn, records.record_rows(conn, [msg])[0]) == ""
    # with no time read for its message, the fold keeps that message's exported line and
    # does not speak of a time the row does not show
    assert records.CARRIED_TIME_NOTE in fold
    bare = pages._carrier_line(conn, replace(row, local="time unknown"))
    assert records.CARRIED_TIME_NOTE not in bare and record_line(conn, msg) in bare
    # a value the source printed for the message, not read as a time, is still the message's
    unread = replace(row, local="time unknown (source shows '3/15/2026 25:61')")
    assert records.CARRIED_TIME_NOTE in pages._carrier_line(conn, unread)
    assert records.CARRIED_TIME_NOTE in records.table([unread], records.Sources(conn))
    assert records.CARRIED_TIME_NOTE not in records.table(
        [replace(row, local="time unknown")], records.Sources(conn)
    )
    # on the attachment's own page its message's time stands in view, in UTC and as printed,
    # under the attachment's place in the file, and is named as the message's
    item = conn.execute("SELECT id FROM evidence_items WHERE record_id = ? LIMIT 1", (att,))
    item = item.fetchone()
    assert item is not None
    page = _get(app, "/evidence", id=item[0])
    filed = page.split("<dt>In the file</dt>", 1)[1].split("</dd>", 1)[0]
    utc, raw = conn.execute("SELECT ts_utc, ts_raw FROM messages WHERE id = ?", (msg,)).fetchone()
    assert f"<small>Its message: {utc[:10]} {utc[11:19]} UTC</small>" in filed
    assert f"<small>Printed {q(raw)}</small>" in filed
    assert f"Its message's record id {msg}</small>" in filed


def test_a_message_whose_stored_time_is_not_a_time_keeps_its_row(conn) -> None:
    sources = records.Sources(conn)
    (before,) = records.record_rows(conn, [M948], sources=sources)
    conn.execute("UPDATE messages SET ts_utc = 'not a time' WHERE id = ?", (M948,))
    try:
        bad, good = records.record_rows(conn, [M948, "msg:item1:Chats!949"], sources=sources)
        assert bad.local.startswith("time unknown (source shows")
        assert records.reading(good.local) is not None
        # only the time is unread: the sender, direction, thread and text are as before
        assert replace(bad, local=before.local) == before and bad.who
        assert "date not read" in records.table([bad, good], sources)
        assert records.line(conn, M948, sources).startswith('<span class="q">7001001</span> (')
    finally:
        conn.rollback()


def test_a_call_whose_stored_time_cannot_be_read_says_so(conn) -> None:
    call = conn.execute("SELECT id FROM calls LIMIT 1").fetchone()[0]
    conn.execute("UPDATE calls SET ts_utc = 'not a time' WHERE id = ?", (call,))
    try:
        (row,) = records.record_rows(conn, [call])
        assert row.local.startswith("time unknown")
    finally:
        conn.rollback()


def test_the_row_a_page_was_opened_for_always_shows_its_date(conn) -> None:
    rows = records.record_rows(conn, [M948, "msg:item1:Chats!949"])  # both on Mar 12
    sources = records.Sources(conn)
    plain = records.table(rows, sources)
    assert plain.count("<td class='d'>Mar 12, 2026</td>") == 1
    marked = records.table([rows[0], replace(rows[1], target=True)], sources)
    assert marked.count("<td class='d'>Mar 12, 2026</td>") == 2


def test_a_thread_with_no_title_is_not_cited_as_one() -> None:
    assert records.titled("@northstar") == '<span class="q">@northstar</span>'
    assert records.titled(None) == records.titled("(untitled)") == "(untitled)"


def test_a_table_of_utc_times_is_not_headed_local_time(conn) -> None:
    rows = records.record_rows(conn, [M948, "msg:item1:Chats!949"])
    utc = [replace(r, local=UTC_ONLY) for r in rows]
    out = records.table(utc, records.Sources(conn))
    assert "<th>Time (UTC)</th>" in out and "Phone's local time" not in out
    assert "(device zone unknown)" in out
    assert "<th>Phone's local time</th>" in records.table(rows, records.Sources(conn))


def test_a_day_is_on_the_phones_calendar_or_says_it_is_utc(conn) -> None:
    # the demo phone is on New York time: 02:30 UTC on Mar 11 is still Mar 10 there
    late = "2026-03-11T02:30:00Z"
    sources = records.Sources(conn)
    assert records.local_day(sources, late, "dev:item1") == "Mar 10, 2026"
    assert records.local_day(sources, late, None) == "Mar 11, 2026 (UTC)"
    assert records.local_day(sources, None, "dev:item1") == ""


# ---------------------------------------------------------------- sender and direction


def test_a_direction_that_does_not_follow_from_the_sender_is_said_in_words() -> None:
    assert "outgoing" not in records.who(_line("Telegram 7001001 (this phone)", "outgoing"))
    assert "incoming" not in records.who(_line("Telegram 5551234", "incoming"))
    assert records.who(_line("Telegram 7001001 (this phone)", "incoming")).endswith(" · incoming")
    # an unknown direction says what is unknown, so it does not read as an unknown sender
    assert records.who(_line("Telegram 5551234", "unknown")).endswith(" · direction unknown")
    assert records.who(_line("unknown", "unknown")).endswith(" · direction unknown")
    assert records.way_words("outgoing") == "outgoing"


def test_a_direction_said_in_a_one_line_record_is_bracketed(conn) -> None:
    # " · " parts the line, so "· incoming in Telegram thread" would read as one part
    (row,) = records.record_rows(conn, [M948])
    assert row.way == ""
    line = records.line(conn, M948, records.Sources(conn))
    assert " · incoming" not in line and " · outgoing" not in line
    conn.execute("UPDATE messages SET direction = 'incoming' WHERE id = ?", (M948,))
    try:
        (row,) = records.record_rows(conn, [M948])
        assert row.way == "incoming" and row.who.endswith(" · incoming")
        line = records.line(conn, M948, records.Sources(conn))
        assert "this phone) (incoming) in " in line
    finally:
        conn.rollback()


def test_a_message_with_no_sender_account_always_says_its_direction() -> None:
    # CodeRabbit on #277: "unknown" is no account, so it cannot stand in for the direction
    assert records.who(_line("unknown", "incoming")).endswith(" · incoming")
    assert records.who(_line("unknown", "outgoing")).endswith(" · outgoing")
    assert records.who(_line("unknown sender", "incoming")).endswith(" · incoming")


def test_a_cited_table_names_the_app_its_senders_leave_off(app, conn) -> None:
    # CodeRabbit on #277: senders drop "Telegram" when every cited message is from it, so the
    # line above the table has to say it
    body = _get(app, "/claim", id="C04")
    block = body.split("Records the failed check cites", 1)[1]
    note, table = block.split("<table class='recs'>", 1)
    table = table.split("</table>", 1)[0]
    assert "Telegram" not in table
    assert 'Observed <span class="q">Telegram</span> messages in thread ' in note
    assert "@northstar" in note  # one thread: said once, so no row repeats it
    assert "in thread" not in table
    # and when the cited messages are from more than one app, each sender keeps its own
    mixed = records.record_rows(conn, [M948, "msg:item1:Chats!857"])
    assert records.shared(mixed, records.Sources(conn)).app is None
    assert all(
        r.who.startswith(('<span class="q">Telegram ', '<span class="q">SMS ')) for r in mixed
    )


def test_a_sender_keeps_the_account_and_gains_the_name_the_source_gives() -> None:
    own = _line("Telegram 7001001 (this phone)", "outgoing")
    # worded as the account's name: the source can print another name on a later message
    assert records.who(own, "Telegram", "Dan P") == (
        '<span class="q">7001001</span> (account name <span class="q">Dan P</span>, this phone)'
    )
    # a name printed on the message's own row leads, as on the rest of the screen
    printed = _line("Telegram 5551234", "incoming", shown_as="Sasha")
    assert records.who(printed, "Telegram", "@alex92") == (
        '<span class="q">Sasha</span> (<span class="q">5551234</span>)'
    )


def test_a_table_row_says_only_what_the_messages_own_row_gives(app, conn) -> None:
    # the account 5551234 is named @alex92 in the case, and the source prints @northstar on
    # its later messages: a table row gives the account, and no name the row may not carry
    table = records.table(records.record_rows(conn, [M948, "msg:item1:Chats!949"]),
                          records.Sources(conn))  # fmt: skip
    assert "alex92" not in table and "Dan P" not in table and "account name" not in table
    rows = _get(app, "/claim", id="C04").split("<table class='recs'>", 1)[1].split("</table>", 1)[0]
    assert "alex92" not in rows and "Dan P" not in rows
    # nor does a conversation, in its rows or in the table of what the file holds for them
    body = _get(app, "/selection/context", id=M948).split("<div class='pl pg-context'>", 1)[1]
    assert "alex92" not in body and "Dan P" not in body
    # the one-line record names it as the account's name
    line = records.line(conn, "msg:item1:Chats!949", records.Sources(conn))
    assert 'account name <span class="q">@alex92</span>' in line


def test_rows_that_differ_in_tier_or_file_say_so_in_each_row(conn) -> None:
    sources = records.Sources(conn)
    rows = records.record_rows(conn, [M948, "msg:item1:Chats!949"])
    same = records.table(rows, sources)
    assert "<th>Tier</th>" not in same and "<th>Excel row</th>" in same
    assert "<td class='src'>948</td>" in same
    mixed = [rows[0], replace(rows[1], tier=ProvenanceTier.DERIVED)]
    out = records.table(mixed, sources)
    assert "<th>Tier</th>" in out and "<td class='tier'>derived</td>" in out
    two_files = records.record_rows(conn, [M948, "msg:item2:Chats!918"])
    out = records.table(two_files, sources)
    assert "<th>Row in the file</th>" in out
    assert 'item2.xlsx</span>, <span class="q">Chats</span> sheet, Excel row 918' in out


def test_a_source_that_is_not_an_excel_report_gives_a_place_not_a_row(conn) -> None:
    """Only an Excel report has rows. Any other source's locator is a place in the file, and a
    table cell under that heading does not start with "at"."""
    conn.execute("UPDATE sources SET kind = 'ufdr' WHERE id = 'item1'")
    try:
        sources = records.Sources(conn)
        rows = records.record_rows(conn, [M948, "msg:item1:Chats!949"], sources=sources)
        out = records.table(rows, sources)
        assert "<th>Place in the file</th>" in out
        assert "Excel row" not in out and "Row in the file" not in out
        assert "<td class='src'><span class='mono'>Chats!948</span></td>" in out
        # the one-line form is a phrase, so it keeps the "at"
        assert "at <span class='mono'>Chats!948</span>" in sources.row("item1", "Chats!948")
        # rows from two files name each file, then the place
        two = records.record_rows(conn, [M948, "msg:item2:Chats!918"], sources=sources)
        mixed = records.table(two, sources)
        assert "<th>Place in the file</th>" in mixed
        assert "item1.xlsx</span>, at <span class='mono'>Chats!948</span>" in mixed
    finally:
        conn.rollback()


def test_a_record_that_is_gone_keeps_its_row(conn) -> None:
    gone = "msg:item1:Chats!999999"
    (row,) = records.record_rows(conn, [gone])
    assert row.what == "record not found"
    assert "record not found" in records.table([row], records.Sources(conn))
    # nothing was observed, so it carries no tier and does not count toward the shared one
    assert row.tier is None
    rows = records.record_rows(conn, [M948, gone])
    assert records.shared(rows, records.Sources(conn)).tier is ProvenanceTier.OBSERVED
    # and it does not hide the app the found messages share (CodeRabbit on #277)
    assert records.shared(rows, records.Sources(conn)).app == "Telegram"
    # a caller that holds its own reference to the record still places it
    line = records.line(conn, gone, records.Sources(conn), place=("item1", "Chats!999999"))
    assert line.startswith("record not found · ") and "Excel row 999999" in line


# ---------------------------------------------------------------- the claim page


def test_cited_messages_from_several_threads_each_say_their_thread(app, conn) -> None:
    # an outgoing row's counterparty is its thread: C14 cites two phones' SMS and Telegram
    block = _get(app, "/claim", id="C14").split("Records the failed check cites", 1)[1]
    note, table = block.split("<table class='recs'>", 1)
    table = table.split("</table>", 1)[0]
    cited = [rid for ch in claim_state(conn, "C14").checks for rid in ch.record_ids]
    messages = [rid for rid in cited if rid.startswith("msg:")]
    assert len(messages) > 1 and "in thread" not in note
    assert table.count("<span class='muted'>in thread ") == len(messages)


def test_one_cited_record_is_said_in_the_singular(app) -> None:
    block = _get(app, "/claim", id="C11").split("Records the failed check cites (1)", 1)[1]
    assert 'Observed <span class="q">Telegram</span> message in thread' in block
    assert "<summary>Exported values for this record (UTC" in block
    assert "these 1 record" not in block


def test_an_undecided_card_keeps_the_senders_name_from_the_source(app, conn) -> None:
    # the messages drawn around the record give the account; the record's own bubble gives the
    # display name the source has for it too
    body = _get(app, "/claim", id="C05")
    item = next(x for x in claim_state(conn, "C05").evidence if x.record_id == M948)
    card = _card(body, item.id)
    target = card.split("<li class='msg out target'>", 1)[1].split("</li>", 1)[0]
    assert (
        '<span class="q">7001001</span> (account name <span class="q">Dan P</span>, this phone)'
        in target
    )
    assert "This record</span>" in target and target.count("class='lt'") == 1  # its time, once


def test_the_cited_records_are_a_table_and_their_exported_values_fold_under_it(app, conn) -> None:
    body = _get(app, "/claim", id="C04")
    st = claim_state(conn, "C04")
    cited = [rid for ch in st.checks for rid in ch.record_ids]
    assert cited and "Records the failed check cites" in body
    block = body.split("Records the failed check cites", 1)[1]
    table = block.split("</table>", 1)[0]
    assert "<table class='recs'>" in table and "UTC 20" not in table
    assert "messages in" in block.split("<table", 1)[0]
    above = html.unescape(block.split("<table", 1)[0])
    assert "derived from UTC and the phone's time zone" in above
    assert records.EXCEL_ROW_NOTE in above  # in view, not only in the fold
    assert table.count("<tr") == len(cited) + 1
    assert "/selection/context?id=msg%3Aitem1%3AChats%21938" in table
    assert table.count("title='Open this message in its conversation'") == len(cited)
    assert "aria-label" not in table  # the row number stays the link's name
    (fold,) = _folds(block.split("Rules' working", 1)[0], "exported")
    assert "not the report's # column" in html.unescape(fold)
    for rid in cited:
        assert record_line(conn, rid) in fold, rid  # the line the report prints, whole
        assert f"<span class='mono'>{rid}</span>" in fold


def _card(body: str, item_id: str) -> str:
    """The viewer's card for an item that waits on the expert."""
    return body.split(f"<article class='v-item' id='{item_id}'", 1)[1].split("</article>", 1)[0]


def _row(body: str, item_id: str) -> str:
    """An item the expert decided: its row under "Already decided", fold included."""
    return body.split(f"<li id='{item_id}'>", 1)[1].split("</details></li>", 1)[0]


def _record_card(body: str, item_id: str) -> str:
    """The record's card under "Already decided" that holds the item's row: the record, said
    once, then one row for each part it was judged for."""
    decided = body.split("<section class='decided' id='decided'>", 1)[1].split("</section>", 1)[0]
    (card,) = [c for c in decided.split("<div class='d-card'>")[1:] if f"<li id='{item_id}'>" in c]
    return card


def _record(body: str, item_id: str) -> str:
    """What that card says of the record in view: above its rows, its folded neighbours off."""
    return _record_card(body, item_id).split("<ol class='d-rows'>", 1)[0].split("<details", 1)[0]


def _decided(st: ClaimState) -> set[str]:
    return {
        x.id
        for x in st.evidence
        if st.last_reviewer.get(x.id) == "expert" and x.status.value != "open"
    }


def test_an_open_card_says_the_record_once_and_keeps_the_report_line_in_its_fold(app, conn) -> None:
    body = _get(app, "/claim", id="C16")
    st = claim_state(conn, "C16")
    decided = _decided(st)
    items = [x for x in st.evidence if x.stance.value != "irrelevant" and x.id not in decided]
    assert items
    for item in items:
        visible, fold = _card(body, item.id).split("<details class='more'>", 1)
        fold = fold.split("</details>", 1)[0]
        # in view: the record in its conversation, its tier and its place in the file
        assert visible.count("This record</span>") == 1
        assert "<span class='v-src'>" in visible and "Excel row" in visible
        assert "UTC 20" not in visible and "as printed" not in visible
        # every tier badge is still on its card
        assert "<div class='v-facts'><span class='badge b-open'>observed</span>" in visible
        assert fold.startswith("<summary>Exported values and model note</summary>")
        assert record_line(conn, item.record_id) in fold
        assert "spreadsheet row" in fold and "not the report's # column" in fold
        assert item.record_id in fold
    # the note on how to read the times follows the decided rows, under the two columns
    rest = body.split("<div class='c-rest'>", 1)[1]
    sources = records.Sources(conn)
    carded = [x.record_id for x in st.evidence if x.stance.value != "irrelevant"]
    how = records.note(records.record_rows(conn, carded), sources)
    assert "(America/New_York)" in how and _text(how).endswith(records.EXCEL_ROW_NOTE)
    assert how in rest


def test_a_decided_item_is_one_row_and_its_details_keep_everything_the_card_had(app, conn) -> None:
    body = _get(app, "/claim", id="C03")
    st = claim_state(conn, "C03")
    items = [x for x in st.evidence if x.id in _decided(st)]
    assert len(items) == 12
    # all 12 were judged for the claim's one part: its wording is said once, under the heading
    # and above the cards, not again on each row
    (part,) = {x.assumption_id for x in items}
    wording = body.split("<div class='ttl'>", 1)[1].split("</div>", 1)[0]
    decided = body.split("<section class='decided' id='decided'>", 1)[1].split("</section>", 1)[0]
    assert decided.count(f"<p class='d-part'>All 12 judged for: {wording}</p>") == 1
    assert decided.index("<p class='d-part'>") < decided.index("<div class='d-card'>")
    assert "<span class='nm'>" not in decided
    for item in items:
        visible, fold = _row(body, item.id).split("<details class='why'>", 1)
        summary, fold = fold.split("</summary>", 1)
        # in view on the row: stance, tier, and who decided it
        assert "<span class='tags'>" in visible
        assert "confirmed: accepted by an expert" in visible
        assert summary.count("<span class='by'>Accepted by an expert: Demo expert") == 1
        assert "Dismissed" not in summary and "dismissed by an expert" not in visible
        # the record in short, once, above the rows judged on it
        record = _record(body, item.id)
        assert "<p class='ev-q'>" in record and "<p class='ev-rec'>" in record
        assert "Excel row" in record and "UTC 20" not in record
        # folded: the reason, the decision form, the values as exported, the ids, the model note
        assert "<p class='reason'>“" in fold and "name='status' value='open'" in fold
        assert record_line(conn, item.record_id) in fold
        assert "spreadsheet row" in fold and "not the report's # column" in fold
        assert item.record_id in fold and "Labeled " in fold
        assert "Open this item on its own page" in fold


def test_a_decided_row_marks_a_quote_that_is_part_of_its_message(app, conn, monkeypatch) -> None:
    from ui import pages

    decided = _decided(claim_state(conn, "C03"))

    def rows() -> list[str]:
        body = _get(app, "/claim", id="C03")
        return [_record(body, i) for i in decided]

    # the demo's quotes are whole messages: no mark
    assert all("Quoted:" not in r for r in rows())
    real = pages.build_context

    def longer(*args: object, **kw: object) -> list[ContextLine]:
        return [replace(ln, body=ln.body + " and more") for ln in real(*args, **kw)]

    monkeypatch.setattr(pages, "build_context", longer)
    assert all("<p class='ev-q'><span class='muted'>Quoted:</span> " in r for r in rows())

    # a message alone in its thread is judged the same way: one line is enough
    def alone(*args: object, **kw: object) -> list[ContextLine]:
        return [ln for ln in longer(*args, **kw) if ln.is_target]

    monkeypatch.setattr(pages, "build_context", alone)
    assert all("<p class='ev-q'><span class='muted'>Quoted:</span> " in r for r in rows())


def test_an_open_item_marks_a_quote_that_is_part_of_its_message(app, conn, monkeypatch) -> None:
    from ui import pages

    st = claim_state(conn, "C05")
    item = next(x for x in st.evidence if x.record_id == M948)
    assert "Quoted:" not in _card(_get(app, "/claim", id="C05"), item.id)
    real = pages.build_context

    def longer(*args: object, **kw: object) -> list[ContextLine]:
        return [replace(ln, body=ln.body + " and more") for ln in real(*args, **kw)]

    monkeypatch.setattr(pages, "build_context", longer)
    card = _card(_get(app, "/claim", id="C05"), item.id)
    assert "<p class='quoted'><span class='muted'>Quoted:</span> " in card


def test_a_call_or_an_attachment_whose_quote_is_its_whole_text_is_not_marked_quoted(
    app, conn
) -> None:
    seen = set()
    for claim in ("C09", "C20"):
        st = claim_state(conn, claim)
        body = _get(app, "/claim", id=claim)
        for x in st.evidence:
            if x.id in _decided(st) and not x.record_id.startswith("msg:"):
                assert "Quoted:" not in _record(body, x.id)
                seen.add(x.record_id.split(":", 1)[0])
    assert {"call", "att"} <= seen


def test_every_decided_row_says_who_decided_it_once(app, conn) -> None:
    body = _get(app, "/claim", id="C03")
    decided = _decided(claim_state(conn, "C03"))
    for i in decided:
        row = _row(body, i)
        # the decision, with the reviewer's role and name, is in view on the row itself
        assert row.count("<span class='by'>Accepted by an expert: Demo expert") == 1
        assert row.count("<p class='reason'>") == 1
    # and no summary above the rows stands in for them
    assert "Review of the 12 items" not in body
    assert body.count("<span class='by'>") == len(decided)


def test_a_dismissed_row_says_so_and_never_reads_as_confirmed(app, conn) -> None:
    body = _get(app, "/claim", id="C16")
    st = claim_state(conn, "C16")
    gone = [x for x in st.evidence if x.id in _decided(st) and x.status.value == "dismissed"]
    assert gone
    for x in gone:
        row = _row(body, x.id)
        assert row.count("<span class='by'>Dismissed by an expert: Demo expert") == 1
        assert "Accepted" not in row.split("</summary>", 1)[0]
        assert "confirmed: accepted by an expert" not in row
        assert "<span class='badge b-open'>observed</span>" in row  # its tier is unchanged


def test_a_message_judged_for_several_parts_is_drawn_once_with_a_row_for_each(app, conn) -> None:
    body = _get(app, "/claim", id="C16")
    st = claim_state(conn, "C16")
    by_record: dict[str, list[str]] = {}
    for x in st.evidence:
        if x.id in _decided(st):
            by_record.setdefault(x.record_id, []).append(x.id)
    repeats = {rid: ids for rid, ids in by_record.items() if len(ids) > 1}
    assert repeats
    for rid, ids in repeats.items():
        (card,) = {_record_card(body, i) for i in ids}  # one card holds every row
        assert card.count("<li id='") == len(ids)
        # the record and the messages around it are drawn once, above the rows
        top, rows = card.split("<ol class='d-rows'>", 1)
        assert top.count("The messages around it") == 1 and top.count("<ol class='msgs'>") == 1
        assert "<ol class='msgs'>" not in rows
        parts = set()
        for i in ids:
            row = _row(body, i)
            assert record_line(conn, rid) in row  # each keeps its exported values
            assert row.count("<span class='by'>") == 1  # and says who decided it, once
            assert "name='status' value='open'" in row
            parts.add(row.split("<span class='nm'>", 1)[1].split("<span class='tags'>", 1)[0])
        assert len(parts) == len(ids)  # each row names its own part


def test_a_repeated_call_is_not_called_a_message(app, conn) -> None:
    body = _get(app, "/claim", id="C09")
    st = claim_state(conn, "C09")
    calls = [x for x in st.evidence if x.id in _decided(st) and x.record_id.startswith("call:")]
    cards = {_record_card(body, x.id) for x in calls}
    assert len(cards) < len(calls)  # the demo decides one call twice: one card, two rows
    for x in calls:
        assert "message" not in _text(_record(body, x.id))
    assert "The same message" not in body


def test_an_irrelevant_row_is_short_and_opens_the_item_with_its_exported_values(app, conn) -> None:
    body = _get(app, "/claim", id="C16")
    rows = body.split("<details class='fold' id='irrelevant'>", 1)[1].split("</details>", 1)[0]
    assert "labeled irrelevant</span>" in rows.split("</summary>", 1)[0]
    assert "Open, or flag this label" in rows
    assert "as printed" not in rows and "Excel row" in rows
    hidden = [x for x in claim_state(conn, "C16").evidence if x.stance.value == "irrelevant"]
    sources = records.Sources(conn)
    how = records.note(records.record_rows(conn, [x.record_id for x in hidden]), sources)
    assert _text(how).endswith(records.EXCEL_ROW_NOTE)
    assert f"Tier: observed, for every record. {how}" in rows  # the rows' tier, said once
    item = hidden[0]
    # the item's own page gives its exported values in view: who sent it, its UTC time and the
    # time as printed, its file and row, and its id
    page = _get(app, "/evidence", id=item.id)
    filed = page.split("<dt>In the file</dt>", 1)[1].split("</dd>", 1)[0]
    utc, raw = conn.execute(
        "SELECT ts_utc, ts_raw FROM messages WHERE id = ?", (item.record_id,)
    ).fetchone()
    assert f"<small>{utc[:10]} {utc[11:19]} UTC</small>" in filed
    assert f"<small>Printed {q(raw)}</small>" in filed
    assert f"row {item.record_id.rsplit('!', 1)[1]}" in filed
    assert f"Record id {item.record_id}</small>" in filed
    # and says how to read its time and the times of the messages around it
    talk = html.unescape(page.split("<section class='cv", 1)[1].split("</section>", 1)[0])
    assert "Times: this phone's local time, <b>America/New_York</b>" in talk
    assert "Local times are derived from UTC and the phone's time zone." in talk
    assert "A row number is the spreadsheet's own, not the report's # column." in talk


def test_a_page_with_no_time_in_view_prints_no_note_on_times(app, conn) -> None:
    item = next(x for x in claim_state(conn, "C16").evidence if x.stance.value == "irrelevant")
    # the screen reads the case through its own connection, so the change is committed and
    # then put back
    kept = conn.execute("SELECT ts_utc, ts_raw, id FROM messages").fetchall()
    conn.execute("UPDATE messages SET ts_utc = NULL, ts_raw = NULL")
    conn.commit()
    try:
        page = html.unescape(_get(app, "/evidence", id=item.id))
        assert "Times: " not in page and "Local times" not in page
        assert "A row number is the spreadsheet's own" in page
        rows = _get(app, "/claim", id="C16").split("<details class='fold' id='irrelevant'>", 1)[1]
        assert "Times are" not in rows.split("</details>", 1)[0]
    finally:
        conn.executemany("UPDATE messages SET ts_utc = ?, ts_raw = ? WHERE id = ?", kept)
        conn.commit()


def test_the_evidence_note_speaks_for_the_messages_drawn_around_a_record(app, conn) -> None:
    # C05's items are both on one message. With that message's time gone, the two messages
    # drawn around it still show times, so the note still says how to read them.
    kept = conn.execute("SELECT ts_utc, ts_raw, id FROM messages WHERE id = ?", (M948,)).fetchall()
    conn.execute("UPDATE messages SET ts_utc = NULL, ts_raw = NULL WHERE id = ?", (M948,))
    conn.commit()
    try:
        body = _get(app, "/claim", id="C05")
        # the items sit in the viewer; the note follows, under the two columns
        viewer, after = body.split("<aside class='viewer", 1)[1].split("</aside>", 1)
        assert "class='lt'" in viewer
        note = after.split("<p class='muted cited-note'>", 1)[1].split("</p>", 1)[0]
        assert "Times are the phone's local time (America/New_York)" in html.unescape(note)
    finally:
        conn.executemany("UPDATE messages SET ts_utc = ?, ts_raw = ? WHERE id = ?", kept)
        conn.commit()


def test_the_items_own_page_shows_a_forwarded_copys_caution_as_the_claim_page_does(
    app, conn, monkeypatch
) -> None:
    from ui import pages

    item = next(x for x in claim_state(conn, "C05").evidence if x.record_id == M948)
    monkeypatch.setattr(pages.forwarded, "affected", lambda _conn: {M948: "forwarded"})
    card = _card(_get(app, "/claim", id="C05"), item.id)
    in_view = card.split("<details class='more'>", 1)[0]
    caution = in_view.split("<strong class='warn'>", 1)[1].split("</strong>", 1)[0].strip(". ")
    assert caution.startswith("Forwarded: shown as sent by whoever forwarded it")
    # on the item's own page it stands between the record and the form that decides
    page = _get(app, "/evidence", id=item.id)
    record, rest = page.split("<div class='rc-msg'>", 1)[1].split("<div class='k-note'>", 1)
    note, form = rest.split("</div>", 1)
    assert "class='part'" not in record and caution in note and "class='part'" in form


def test_the_match_page_says_once_how_to_read_the_times(app, conn) -> None:
    (match,) = conn.execute("SELECT id FROM exhibit_matches LIMIT 1").fetchone()
    page = html.unescape(_get(app, "/exhibit/match", id=match))
    # by the note that knows whether they are local or UTC, above the table of stored values
    assert page.count("Read straight from the file (observed).") == 1
    assert page.count("The phone's time is worked out from UTC and its time zone") == 1
    assert page.index("Read straight from the file") < page.index("<th>As printed</th>")


def test_a_cited_id_that_is_not_a_record_is_not_described_with_the_others(
    app, conn, monkeypatch
) -> None:
    from ui import pages

    real = pages.screen_records.record_rows

    def with_one_gone(conn, ids, **kw):  # noqa: ANN001, ANN003, ANN202
        return real(conn, [*ids, "msg:item1:Chats!999999"], **kw)

    monkeypatch.setattr(pages.screen_records, "record_rows", with_one_gone)
    block = _get(app, "/claim", id="C11").split("Records the failed check cites", 1)[1]
    above, table = block.split("<table class='recs'>", 1)
    above = html.unescape(above)
    # the line claims no thread, file or tier for the id that is not among the records
    assert "1 of the 2 is not among the case's records." in above
    assert "in thread" not in above and "item1.xlsx" not in above and "Observed" not in above
    assert "record not found" in table and "<th>Tier</th>" in table
    # nothing was read for that id, so its row claims nothing about a date either
    assert "no date" not in table


def test_one_message_in_a_fold_of_a_conversation_is_said_in_the_singular(conn) -> None:
    convo = talk.Files(conn).talk(M948)
    last = len(convo.ids) - 1
    view = talk.View(convo, ((1, 1), (3, last - 1)), 0, last)  # one message in each fold
    assert re.findall(r"<summary>(.*?)</summary>", talk.card([view], talk.PLAIN)) == [
        "1 earlier message, February 20",
        "1 message in between, 7:07 PM to 7:07 PM",
        "1 later message, March 28",
    ]


def test_a_cited_account_or_thread_is_not_called_a_missing_record(app, conn, monkeypatch) -> None:
    from ui import pages

    acct = conn.execute("SELECT id FROM accounts LIMIT 1").fetchone()[0]
    thread = conn.execute("SELECT id FROM threads LIMIT 1").fetchone()[0]
    assert acct.startswith("acct:") and thread.startswith("thr:")
    real = pages.screen_records.record_rows

    def with_two_more(conn, ids, **kw):  # noqa: ANN001, ANN003, ANN202
        return real(conn, [*ids, acct, thread], **kw)

    monkeypatch.setattr(pages.screen_records, "record_rows", with_two_more)
    block = _get(app, "/claim", id="C11").split("Records the failed check cites", 1)[1]
    above, table = block.split("<table class='recs'>", 1)
    above = html.unescape(above)
    assert "2 of the 3 are an account or a thread, not a record." in above
    assert "; the message is from" in above and "the messages are" not in above  # one message
    assert "not among the case's records" not in above
    table = table.split("</table>", 1)[0]
    assert "record not found" not in table
    assert f"<span class='mono'>{acct}</span> is an account, not a record" in table
    assert f"<span class='mono'>{thread}</span> is a thread, not a record" in table
    # the fold counts the one record and says what the two other ids are
    fold = block.split("<details class='exported'>", 1)[1].split("</details>", 1)[0]
    assert "Exported values for this record" in fold and "record not found" not in fold
    assert f"<li><span class='mono'>{acct}</span> is an account, not a record</li>" in fold


def test_a_list_of_accounts_and_threads_alone_is_not_called_records(app, conn, monkeypatch) -> None:
    from ui import pages

    acct = conn.execute("SELECT id FROM accounts LIMIT 1").fetchone()[0]
    thread = conn.execute("SELECT id FROM threads LIMIT 1").fetchone()[0]
    real = pages.screen_records.record_rows
    cited: list[str] = [acct, thread]
    monkeypatch.setattr(
        pages.screen_records, "record_rows", lambda conn, ids, **kw: real(conn, cited, **kw)
    )

    def block(heading: str) -> str:
        body = _get(app, "/claim", id="C11")
        assert "Records the failed check cites" not in body
        return body.split(f"{heading} the failed check cites", 1)[1].split("<h2", 1)[0]

    def above(heading: str) -> str:
        note = block(heading).split("<p class='muted cited-note'>")[-1].split("</p>", 1)[0]
        return html.unescape(re.sub(r"<[^>]+>", "", note))

    assert above("Accounts or threads").startswith(
        "The 2 cited ids are accounts or threads, not records."
    )
    assert "of the 2" not in above("Accounts or threads")
    assert "Record" not in above("Accounts or threads")
    # the column is not headed Record, and no fold offers exported values for ids that have none
    both = block("Accounts or threads")
    assert "<th>Cited id</th>" in both and "<th>Record</th>" not in both
    # an account or a thread has no tier and no place in a file: neither column is drawn empty
    assert "<th>Tier</th>" not in both and "in the file</th>" not in both
    assert "<td class='tier'>" not in both and "<td class='src'>" not in both
    assert "record not found" not in both and "Exported values for" not in both
    cited.pop()
    assert above("Account or thread").startswith(
        "The cited id is an account or a thread, not a record."
    )


def test_a_date_too_far_to_move_into_the_phones_zone_reads_as_time_unknown(conn) -> None:
    # year 1 parses, but New York is west of UTC: the local time would fall before year 1
    far = "0001-01-01T00:00:00Z"
    sources = records.Sources(conn)
    assert records.local_day(sources, far, "dev:item1") == ""
    call = conn.execute("SELECT id FROM calls LIMIT 1").fetchone()[0]
    conn.execute("UPDATE messages SET ts_utc = ? WHERE id = ?", (far, M948))
    conn.execute("UPDATE calls SET ts_utc = ? WHERE id = ?", (far, call))
    try:
        message, called = records.record_rows(conn, [M948, call], sources=sources)
        assert message.local.startswith("time unknown (source shows") and message.who
        assert called.local.startswith("time unknown")
        # a conversation draws it with no time, and says what the file prints
        (m,) = talk.Files(conn).messages([M948])
        assert m.at is None and "is not a time Mabillon can read" in talk.untimed(m)
        assert "<td class='t'>No time</td>" in talk.days([m])
    finally:
        conn.rollback()


def test_a_case_from_before_the_sender_text_column_still_gets_its_rows(conn) -> None:
    sources = records.Sources(conn)
    (before,) = records.record_rows(conn, [M948], sources=sources)
    conn.execute("BEGIN")
    try:
        conn.execute("ALTER TABLE messages DROP COLUMN sender_raw")
        (row,) = records.record_rows(conn, [M948], sources=sources)
        assert row.local == before.local and row.what == before.what and row.who
    finally:
        conn.rollback()
    assert records.record_rows(conn, [M948], sources=sources) == [before]


def test_a_long_cited_list_is_described_over_every_record_it_counts(app, conn, monkeypatch) -> None:
    from ui import pages

    # C14's failed check cites twelve records from three threads on two phones; its first
    # three are from one thread in one file. Drawing only three must not say "in thread ..."
    # or name one file for all twelve.
    monkeypatch.setattr(pages, "FAILED_CITED_SHOWN", 3)
    block = _get(app, "/claim", id="C14").split("Records the failed check cites (12)", 1)[1]
    above, table = block.split("<table class='recs'>", 1)
    table = table.split("</table>", 1)[0]
    assert table.count("<tr") == 4 and "and 9 more" in block
    assert "in thread" not in above and "item1.xlsx" not in above
    assert table.count('in thread <span class="q">Marc Garage</span>') == 3
    assert table.count("item1.xlsx") == 3  # each row names its own file


def test_bubble_times_use_the_same_reading_format(app) -> None:
    body = _get(app, "/claim", id="C16")
    times = re.findall(
        r"<div class='t'>(?:<span class='cited'>This record</span>)?(.*?)</div>", body
    )
    assert times
    for t in times:
        assert re.fullmatch(
            r"<span class='lt' title='\d{4}-\d\d-\d\d \d\d:\d\d:\d\d \S+ \(UTC[+-]\d\d:\d\d\)'>"
            r"[A-Z][a-z]{2} \d{1,2}, \d{4}, \d{1,2}:\d\d:\d\d [AP]M \S+</span>",
            t,
        ), t


# ---------------------------------------------------------------- the conversation table


def test_the_conversation_is_plain_rows_and_every_stored_value_is_in_the_last_fold(
    app, conn
) -> None:
    body = _get(app, "/selection/context", id=M948)
    view = context_view(conn, M948)
    card = body.split("<section class='pl-card'", 1)[1].split("</section>", 1)[0]
    # when, by whom, what it says and a note: the messages of the whole conversation, once each
    heads = "<tr><th>Time</th><th>From</th><th>Message</th><th>Note</th></tr>"
    assert card.count(heads) == card.count("<table class='pl-talk'>")
    assert card.count("<td class='w'>") == len(view.lines)
    assert "<tr class='here' id='here'><td class='t'>8:03 PM</td>" in card
    assert "need 2 more by friday" in card
    # the values behind them: the row, the time on the phone's clock, in UTC and as printed, the
    # account, the direction and the words
    stored = _stored(body)
    assert len(stored) == len(view.lines)
    for ln in view.lines:
        row = stored[ln.locator.rsplit("!", 1)[1]]
        assert row[2] == ln.utc.removesuffix(" UTC") and row[3] == ln.raw + ln.raw_note
        account = ln.sender.removeprefix("Telegram ").removesuffix(" (this phone)")
        way = {"outgoing": "Sent", "incoming": "Received"}[ln.direction]
        assert row[4:7] == [account, way, ln.body]
    assert stored["948"][1] == "Mar 12, 8:03:27 PM EDT"
    record = html.unescape(body.split("<summary>For the record</summary>", 1)[1])
    assert "Read straight from the file (observed)." in record
    assert "The phone's time is worked out from UTC and its time zone" in record
    assert "A row number is the spreadsheet's own." in record


def test_related_threads_get_the_same_rows_and_their_stored_values(app, conn) -> None:
    rid = "msg:item1:Chats!1011"
    body = _get(app, "/selection/context", id=rid)
    # what was sent there at the time of the two messages in view, 1011 and the one after it
    thread = context_view(conn, rid).thread
    ends = ("2026-03-05T02:31:00Z", "2026-03-05T02:33:12Z")
    related = related_threads(conn, thread.id, *ends)
    title = "<summary>3 other conversations between the same two numbers</summary>"
    assert len(related) == 3 and title in body
    fold = body.split(title, 1)[1].split("<summary>For the record</summary>", 1)[0]
    stored = _stored(body)
    (here,) = [r for r in related if r.thread.source_id == thread.source_id]
    assert here.nearest and len(here.lines) == 2 == fold.count("<td class='w'>")
    assert "none from the same days. The nearest before and after:" in fold
    for ln in here.lines:
        assert ln.body in html.unescape(fold)
        row = stored[ln.locator.rsplit("!", 1)[1]]
        assert row[2] == ln.utc.removesuffix(" UTC") and row[7] == ln.body
    # the other phone's own copies of this conversation are named and counted, not drawn again
    there = [r for r in related if r is not here]
    assert [r.thread.app for r in there] == ["SMS", "WhatsApp"]
    for r, name in zip(there, ("15 {}", "10 {} messages"), strict=True):
        app_name = f'<span class="q">{r.thread.app}</span>'
        assert r.thread.messages == int(name.split()[0])
        assert f">the same {name.format(app_name)}</a>" in fold


# ---- claim page layout (2026-12-09): each line of "What has to be true" carries its evidence


def _lines(body: str) -> list[str]:
    """The lines of "What has to be true", each with the evidence drawn under it."""
    truths = body.split("<section class='truths'>", 1)[1].split("</section>", 1)[0]
    # the checklist's own rows carry a mark class; evidence under a row can hold lists too
    return re.split(
        r"<li class='(?=(?:ok|con|no|na)[ '])", truths.split("<ul class='checklist'>", 1)[1]
    )[1:]


def test_each_assumption_is_written_once_and_every_item_names_its_own(app, conn) -> None:
    body = _get(app, "/claim", id="C09")
    st = claim_state(conn, "C09")
    lines = _lines(body)
    assert len(lines) == len(st.assumptions)
    wording = {
        a.id: ln.split("<div class='ttl'>", 1)[1].split("</div>", 1)[0]
        for a, ln in zip(sorted(st.assumptions, key=lambda a: not a.is_core), lines, strict=True)
    }
    assert len(set(wording.values())) == len(wording)
    decided = _decided(st)
    for x in st.evidence:
        if x.stance.value == "irrelevant":
            continue
        # a decided item's row, or an open item's card, says the part it is judged for in full
        assert x.id in decided
        assert f"<span class='nm'>{wording[x.assumption_id]}</span>" in _row(body, x.id)
    # no "Assumption:" line repeats a line's text, and nothing is left for an Evidence heading
    assert "class='ev-asm'" not in body and "<h2 id='evidence'>" not in body
    c05 = _get(app, "/claim", id="C05")
    st = claim_state(conn, "C05")
    lines = _lines(c05)
    core_first = sorted(st.assumptions, key=lambda a: not a.is_core)
    for x in st.evidence:
        if x.stance.value == "irrelevant":
            continue
        (line,) = [ln for a, ln in zip(core_first, lines, strict=True) if a.id == x.assumption_id]
        part = line.split("<div class='ttl'>", 1)[1].split("</div>", 1)[0]
        assert f"<span class='lbl'>Judged for</span> <b>{part}</b>" in _card(c05, x.id)


def test_the_failed_checks_records_sit_beside_the_line_it_failed_on(app, conn) -> None:
    body = _get(app, "/claim", id="C10")
    (failed,) = [ln for ln in _lines(body) if "Contradicted by the records" in ln]
    # the line stays in the checklist; the records its check cites fill the viewer beside it,
    # under the assumption's own words
    viewer = body.split("<aside class='viewer", 1)[1].split("</aside>", 1)[0]
    assert "Records the failed check cites (2)" in viewer and "item1.xlsx" in viewer
    wording = failed.split("<div class='ttl'>", 1)[1].split("</div>", 1)[0]
    assert f"<p class='muted cited-note'>Assumption: {wording}" in viewer
    assert "Assumption:" not in body.split("<section class='truths'>", 1)[1].split("</section>")[0]
    assert "The records that check cites, below, are the evidence" in viewer


def test_the_why_lines_show_under_the_verdict_and_backed_parts_fold(app, conn) -> None:
    c10 = _get(app, "/claim", id="C10")
    shown = c10.split("<div class='why'>", 1)[1].split("</ul>", 1)[0]
    assert "Both phones record the message at 9:31 PM" in html.unescape(_text(shown))
    c09 = _get(app, "/claim", id="C09")
    why = c09.split("<div class='why'>", 1)[1]
    shown, rest = why.split("</ul>", 1)
    assert "Every part of the claim that has to be true is backed" in _text(shown)
    assert "Shown by a check of the phone records" not in shown
    parts = rest.split("<details class='why-tech why-parts'>", 1)[1].split("</details>", 1)[0]
    assert "<summary>How each part is shown (2)</summary>" in parts
    assert parts.count("Shown by a check of the phone records") == 2


def test_a_review_names_the_expert_as_entered_and_quotes_the_reason(app, conn) -> None:
    body = _get(app, "/claim", id="C09")
    assert "expert:Demo expert" not in body
    assert "Accepted by Demo expert (scripted from the answer key): “" in html.unescape(body)


def test_the_messages_around_a_record_count_only_its_neighbours(app, conn) -> None:
    body = _get(app, "/claim", id="C09")
    st = claim_state(conn, "C09")
    first = next(x for x in st.evidence if x.record_id.startswith("call:") and x.id in body)
    # one message either side: two neighbours, the record itself not counted
    assert "The messages around it (2)" in _record_card(body, first.id)


def test_a_contact_repeated_under_another_assumption_is_called_a_contact(app, conn) -> None:
    from ui.pages import _kind_word

    assert _kind_word("contact:item1:Contacts!3#1") == "contact"
    assert _kind_word("call:item1:Call Log!9") == "call"
    assert _kind_word("acct:item1:Phone:+1") == "record"


def test_a_counsel_review_says_counsel_not_an_expert() -> None:
    import sqlite3
    from types import SimpleNamespace

    from ui.pages import review_words

    db = sqlite3.connect(":memory:")
    db.execute(
        "CREATE TABLE evidence_reviews (evidence_id TEXT, seq INTEGER, reviewer_kind TEXT,"
        " reviewer TEXT, status TEXT, reason TEXT)"
    )
    db.execute(
        "INSERT INTO evidence_reviews VALUES ('ev:1', 1, 'counsel', 'counsel:Lee',"
        " 'counsel_accepted', 'fits the timeline')"
    )
    words = _text(review_words(db, SimpleNamespace(id="ev:1")))  # type: ignore[arg-type]
    assert words == "Accepted by counsel Lee, not an expert: “fits the timeline”"


def test_a_part_folds_on_its_stored_tier_never_on_words_in_its_assumption(app, conn) -> None:
    """Grok on #306: an assumption whose own text quotes "covered at tier derived by" must not
    fold a part the AI reviewer covered, and the line must name the AI reviewer, on the claim
    page and in the report's plain lines."""
    from core.audit import rules
    from core.contracts import AssumptionCoverage
    from core.report import why
    from ui.pages import _why

    st = claim_state(conn, "C09")
    d = st.decision
    a = next(x for x in st.assumptions if x.is_core)
    text = "Marc' covered at tier derived by x"
    a2 = a.model_copy(update={"text": text})
    reason = f"Rule 2: '{text}' covered at tier ai_reviewed by ev:1"
    d2 = d.model_copy(
        update={
            "reasons": (reason,),
            "coverage": (
                AssumptionCoverage(
                    assumption_id=a.id, covered=True, tier=ProvenanceTier.AI_REVIEWED
                ),
            ),
        }
    )
    st2 = replace(st, assumptions=[a2], decision=d2)
    page = _why(conn, st2, d2)
    shown = page.split("<ul class='why-lines'>", 1)[1].split("</ul>", 1)[0]
    assert "AI reviewer" in shown and "How each part is shown" not in page
    plain = why.lines(conn, d2.reasons, st2.assumptions, st2.checks, st2.evidence)
    assert any("AI reviewer" in ln.html for ln in plain)
    assert not any("check of the phone records" in ln.html for ln in plain)
    assert rules.RULE_VERSION  # the rules themselves are untouched


def test_a_claim_with_nothing_to_decide_fills_the_viewer_with_what_it_has(app, conn) -> None:
    """With no open item the right column is never a blank: an absence claim says nothing
    waits, an untested claim shows the agent's proposal with its Accept and Reject, a failed
    check shows the records it cites, and a decided claim shows what the expert accepted, read
    only, with the change form on the item's row."""

    def viewer(claim: str) -> str:
        body = _get(app, "/claim", id=claim)
        return body.split("<aside class='viewer", 1)[1].split("</aside>", 1)[0]

    d01 = viewer("D01")
    assert "No evidence item to decide." in d01
    assert "<article class='v-item'" not in d01
    # the line speaks of evidence items only: on C03 every item is decided, but the verdict
    # still waits for the expert to confirm or override it, so the claim is not done
    c03 = viewer("C03")
    assert "No evidence item to decide." in c03 and "Nothing to decide" not in c03
    assert any("Verdict not yet confirmed" in text for _, text in claim_state(conn, "C03").needs())
    d03 = viewer("D03")
    assert "<section class='agent' id='agent'>" in d03 and "Proposed by agent" in d03
    assert 'action="/testability/decide"' in d03 and "value='reject'>Reject</button>" in d03
    assert "No evidence item to decide" not in d03  # the proposal waits on the examiner
    c04 = viewer("C04")
    assert "Records the failed check cites" in c04 and "<table class='recs'>" in c04
    c03 = viewer("C03")
    st = claim_state(conn, "C03")
    accepted = [x for x in st.evidence if x.id in _decided(st) and x.status.value == "accepted"]
    assert c03.count("<article class='v-item' aria-label='Item ") == len(accepted)
    assert c03.count("<span class='badge b-decided'>Accepted by an expert</span>") == len(accepted)
    # read only: no decision form in the viewer; each links to its row, where the form is
    assert 'action="/evidence/decide"' not in c03
    assert c03.count(">Change your decision</a>, under Already decided.") == len(accepted)


def test_the_untested_format_limit_is_a_chip_that_opens_the_notice_in_full(app, conn) -> None:
    from core.report.html import claim_format_notices

    body = _get(app, "/claim", id="C16")
    verdict = body.split("<section class='vcard' id='verdict' aria-label='Verdict'>", 1)[1]
    verdict = verdict.split("</section>", 1)[0]
    chip = verdict.split("<details class='limit'>", 1)[1].split("</details>", 1)[0]
    assert "Limit: untested export format" in chip.split("</summary>", 1)[0]
    # every notice, word for word as the report prints it, inside the chip
    assert claim_format_notices(conn, claim_state(conn, "C16")) in chip


def test_the_claim_page_keeps_the_pages_rules_no_script_no_inline_style(app) -> None:
    for claim in ("C16", "C05", "C04", "D01", "D03"):
        main = _get(app, "/claim", id=claim).split("<main", 1)[1]
        assert "<script" not in main and " style=" not in main and "<img" not in main
        assert " popover" not in main and " onclick" not in main
