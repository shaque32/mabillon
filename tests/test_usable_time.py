"""A date outside 1990 to the import day plus two days is no usable time (core/usable_time.py): the
pages, the report and the checks read the record as one with no time. All data is synthetic."""

from __future__ import annotations

import json
import re
from datetime import UTC, datetime, timedelta
from html import unescape

import pytest

from core.audit.checks._common import CaseData, messages_for_accounts
from core.audit.checks.absence import _coverage_gaps
from core.audit.context import build_context, context_ids
from core.contracts import TimeWindow
from core.db import connect
from core.ingest import coverage
from core.report.html import record_line, render_report
from core.restore.store import searched_sources
from core.restore.view import thread_info
from core.selection.audit import _Thread
from core.timeline.gaps import strips
from core.timeline.records import CaseRecords
from core.usable_time import UsableTimes, usable_sql, usable_time
from tests.test_import_dead_ends import HOST, post, send
from tests.test_removed_file import ALEX, OWNER
from ui.app import App, Request

IMPORTED = datetime(2026, 12, 30, 23, 59, tzinfo=UTC)
YEAR_1, YEAR_9999 = "1/1/0001 12:00:00 AM(UTC+0)", "12/31/9999 11:59:59 PM(UTC+0)"
ODD = [YEAR_1, YEAR_9999, "1/1/1970 12:00:00 AM(UTC+0)", "1/1/2150 9:00:00 AM(UTC+0)"]


@pytest.mark.parametrize(
    ("at", "kept"),
    [
        (datetime(1989, 12, 31, 23, 59, 59, tzinfo=UTC), False),
        (datetime(1990, 1, 1, tzinfo=UTC), True),
        (datetime(2027, 1, 1, 23, 59, 59, tzinfo=UTC), True),
        (datetime(2027, 1, 2, tzinfo=UTC), False),
        (datetime(1, 1, 1, tzinfo=UTC), False),
        (datetime(9999, 12, 31, 23, 59, 59, tzinfo=UTC), False),
    ],
)
def test_the_first_and_the_last_day(case_db, at, kept):
    assert usable_time(at, IMPORTED) == (at if kept else None)
    # a case's file and the same rule in SQL, on times as they are stored
    case_db.execute(
        "INSERT INTO sources (id, kind, file_name, sha256, fidelity, extraction_type,"
        " imported_at_utc) VALUES ('s', 'cellebrite_excel', 'a.xlsx', 'x', 'unknown', 'unknown',"
        " '2026-12-30T23:59:00Z')"
    )
    assert UsableTimes(case_db)("s", at) == (at if kept else None)
    stored = at.isoformat().replace("+00:00", "Z")
    sql = f"SELECT {usable_sql('?', 'imported_at_utc')} FROM sources"  # noqa: S608
    assert bool(case_db.execute(sql, (stored, stored)).fetchone()[0]) is kept


def test_no_time_stays_none():
    assert usable_time(None, IMPORTED) is None


def report(make_xlsx, odd: list[str], zone: str):
    head = ["#", "Chat #", "Source", "Participants", "From", "To", "Body", "Timestamp", "Direction"]
    said = [(f"ordinary message {d}", f"3/{d}/2026 9:31:00 PM(UTC-5)") for d in range(2, 14)]
    said += [(f"message with an odd date {i}", at) for i, at in enumerate(odd, 1)]
    rows = [
        [i, "c1", "WhatsApp", f"{OWNER}\n{ALEX}", ALEX, OWNER, body, at, "Incoming"]
        for i, (body, at) in enumerate(said, 1)
    ]
    summary = [
        ["Extraction Summary"],
        ["Extraction type", "Advanced Logical"],
        ["Device", "X1"],
        ["Time zone", zone],
    ]
    return make_xlsx(
        {"Summary": summary, "Chats": [[f"Chats ({len(rows)})"], head, *rows]}, "phone.xlsx"
    )


def build(tmp_path, make_xlsx, zone: str) -> App:
    app = App(home=tmp_path / "cases", port=8765, model_check=None)
    post(app, "/expert", name="Test Expert")
    post(app, "/case/new", name="Odd dates")
    said = send(app, report(make_xlsx, ODD, zone), "report")
    assert "Imported phone.xlsx" in said, said
    app.flash = None
    return app


@pytest.fixture(params=["(UTC-05:00) New_York (America)", "(UTC+09:00) Tokyo (Asia)"])
def app(request, tmp_path, make_xlsx) -> App:
    return build(tmp_path, make_xlsx, request.param)


@pytest.fixture
def conn(app):
    c = connect(app.case.db)
    yield c
    c.close()


def page(app: App, path: str, **query: str) -> str:
    r = app.handle(Request("GET", path, query, dict(HOST)))
    assert r.status == 200, path
    text = re.sub(r"</?(?:bdi|span|b|em)\b[^>]*>", "", r.text)
    text = unescape(re.sub(r"<[^>]+>", " ", text)).translate(dict.fromkeys(range(0x2066, 0x206A)))
    return " ".join(text.split())


def ids(conn, like: str) -> list[str]:
    sql = "SELECT id FROM messages WHERE body LIKE ? ORDER BY rowid"
    return [r[0] for r in conn.execute(sql, (like,))]


def test_the_dates_are_stored_as_the_file_writes_them(conn):
    odd = ids(conn, "message with an odd date%")
    assert len(odd) == 4
    raw = [
        conn.execute("SELECT ts_raw FROM messages WHERE id = ?", (i,)).fetchone()[0] for i in odd
    ]
    assert raw == ODD


def test_every_page_and_the_report_open(app, conn):
    for path in ("/", "/selection", "/timeline", "/gaps", "/identities", "/exhibits", "/report"):
        page(app, path)
    assert "4 records have no usable time and are in no gap, pace or chart" in page(app, "/gaps")
    page(app, "/report/read")
    for i, raw in zip(ids(conn, "message with an odd date%"), ODD, strict=True):
        shown = page(app, "/selection/context", id=i)
        assert f"The file prints “{raw}”, which is not a time Mabillon can use." in shown
        assert "No usable time" in shown and "No time in the file" not in shown


def test_no_such_date_is_in_a_pace_a_span_or_a_chart(conn):
    data = CaseRecords(conn)
    assert len(data.records) == 16 and len(data.timed) == 12
    (strip,) = strips(data)
    assert sum(strip.rows[0][1]) == 12 and strip.unit == "day" and len(strip.labels) == 12
    assert strip.pace[0] == pytest.approx(1.0)
    first, last = searched_sources(conn)[0][5:7]
    assert (first[:10], last[:10]) == ("2026-03-03", "2026-03-14")
    (thread,) = conn.execute("SELECT id FROM threads").fetchone()
    assert (thread_info(conn, thread).first_utc, thread_info(conn, thread).last_utc) == (
        first,
        last,
    )


def test_no_such_date_widens_what_an_absence_was_searched_in(conn):
    """1970 to 9999 would say that the phone's records span any range."""
    data = CaseData(conn)

    def said(first: datetime, days: int) -> str:
        w = TimeWindow(start_utc=first, end_utc=first + timedelta(days=days), tz="UTC", raw="then")
        return " ".join(_coverage_gaps(data, w, (), list(data.sources)))

    assert "do not span the window" in said(datetime(2025, 5, 1, tzinfo=UTC), 2)
    assert "do not span the window" in said(datetime(2026, 5, 1, tzinfo=UTC), 2)
    assert "do not span the window" not in said(datetime(2026, 3, 5, tzinfo=UTC), 2)


def test_a_check_reads_the_record_as_one_with_no_time(conn):
    data = CaseData(conn)
    (alex,) = conn.execute("SELECT id FROM accounts WHERE identifier = '+15550000002'").fetchone()
    rows = messages_for_accounts(data, {alex})
    untimed = [r.id for r in rows if r.ts_utc is None]
    assert sorted(untimed) == sorted(ids(conn, "message with an odd date%"))
    # and names it with what the file prints
    assert {r.ts_raw for r in rows if r.ts_utc is None} == set(ODD)
    assert json.dumps([str(r.ts_utc)[:4] for r in rows if r.ts_utc]).count("2026") == 12


def test_they_are_listed_after_the_messages_that_have_a_time(conn):
    """As the report says of a picked one. By the stored date two of the four came first."""
    timed, odd = ids(conn, "ordinary message%"), ids(conn, "message with an odd date%")
    assert list(context_ids(conn, odd[2], 99, include_target=True)) == timed + odd
    (thread,) = conn.execute("SELECT id FROM threads").fetchone()
    assert [m.id for m in _Thread(conn, thread).msgs] == timed + odd
    lines = build_context(conn, odd[2])
    assert [ln.record_id for ln in lines] == timed + odd
    assert lines[-2].local_time == f"time unknown (source shows '{ODD[2]}')"


def test_the_report_gives_such_a_record_no_utc_time(conn):
    for i, raw in zip(ids(conn, "message with an odd date%"), ODD, strict=True):
        line = unescape(re.sub(r"<[^>]+>", "", record_line(conn, i)))
        assert "no usable time, as printed" in line and raw in line and "UTC 1970" not in line
    good = record_line(conn, ids(conn, "ordinary message 3")[0])
    assert "UTC 2026-03-04T02:31:00Z, as printed" in good


def test_no_message_is_near_a_call_with_such_a_date(conn):
    add = (
        "INSERT INTO calls (id, source_id, locator, device_id, app, direction, ts_utc, ts_raw)"
        " SELECT ?, s.id, ?, d.id, 'WhatsApp', 'incoming', ?, ? FROM sources s, devices d"
    )
    for n, at in enumerate(("2150-01-01T00:00:00Z", "2026-03-05T00:00:00Z")):
        conn.execute(add, (f"call:{n}", f"Calls!{n}", at, at))
    assert context_ids(conn, "call:0") == ()
    assert list(context_ids(conn, "call:1", 99)) == ids(conn, "ordinary message%")


def test_the_import_lists_how_many_there_are(conn):
    """So nobody wonders why a claim about a time stays open. They were read: the import has
    nothing to review for them, and one with no time at all is not among them."""
    conn.execute("UPDATE messages SET ts_utc = NULL WHERE body = 'ordinary message 2'")
    add = (
        "INSERT INTO calls (id, source_id, locator, app, direction, ts_utc)"
        " SELECT 'call:0', id, 'Calls!2', 'WhatsApp', 'incoming', '1970-01-01T00:00:00Z'"
        " FROM sources"
    )
    before = coverage.summary(conn, "phone")
    assert before.unusable_time.plain == (
        "4 messages have a date before 1990 or more than two days after the import. Mabillon does "
        "not use it as their time, so a claim about a time can stay open."
    )
    assert coverage.where(before.unusable_time).startswith("see Chats!")
    assert before.unusable_time not in before.attention
    conn.execute(add)
    (after,) = coverage.summaries(conn)
    assert after.headline == before.headline
    assert after.unusable_time.plain.startswith("4 messages and 1 call have a date before 1990")
    assert "4 messages and 1 call" in coverage.format_text(after)
    report = unescape(re.sub(r"<[^>]+>", "", render_report(conn)))
    assert re.search(r"In \S*phone\.xlsx\S*, 4 messages and 1 call have a date before 1990", report)
    conn.commit()
    conn.execute("PRAGMA foreign_keys = OFF")
    conn.execute("DELETE FROM calls")
    conn.execute("DELETE FROM messages WHERE ts_utc > '1970-01-02' OR ts_utc < '1970'")
    one = coverage.summary(conn, "phone").unusable_time.plain
    assert one.startswith("1 message has a date") and "as its time" in one
    conn.execute("DELETE FROM messages")
    assert coverage.summary(conn, "phone").unusable_time is None


def test_set_up_says_it_beside_the_file(tmp_path, make_xlsx):
    app = build(tmp_path, make_xlsx, "(UTC-05:00) New York (America)")
    page = app.handle(Request("GET", "/setup", {"open": "files"}, dict(HOST))).text
    assert "4 messages have a date before 1990 or more than two days after the import" in page
