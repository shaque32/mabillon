"""A field a record writes twice with two values: the first is never kept in silence
(docs/ingest/sides.md, "Written twice"). Each synthetic record is imported and compared with what
the page says, and the UFDR ones also with ufdr-check and the import check's rules, which read
the package on their own."""

from __future__ import annotations

import hashlib
import itertools
import re
import sqlite3
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import pytest
from openpyxl import Workbook

from core.audit.checks._common import holds_quote, sentence_aligned
from core.audit.invariants import check_report_text
from core.audit.quotes import verify_record_quote
from core.audit.record_index import Records
from core.audit.retrieval import _message_mirrors
from core.contracts import EvidenceItem, ExcerptSplit
from core.enrich.records import TEXTS_APART
from core.ingest import coverage, ufdr, ufdr_check
from core.ingest.account_codes import decoder, encoder
from core.ingest.axiom import AxiomImporter
from core.ingest.cellebrite_common import Row, _row_body, written_twice
from core.ingest.cellebrite_excel import CellebriteExcelImporter
from core.ingest.ufdr import UfdrImporter
from core.report.html import item_note
from core.report.paired import _what
from core.report.restore import match_notes
from core.restore.match import Index, around, find, find_every, verify
from core.restore.store import add_exhibit, load_excerpts, load_matches
from core.restore.view import Line
from core.selection.audit import Row as SelectionRow
from core.selection.paired import _records, match
from core.selection.picks import facts, same_message
from core.timeline.records import CaseRecords
from eval.fidelity import check_totals, import_lines
from eval.fidelity.case_facts import Facts as TracerFacts
from eval.fidelity.read_words import PageReader
from eval.synthetic.axiom import report_xml as axiom_report_xml
from eval.synthetic.axiom import write_xml
from eval.synthetic.ufdr import field, many, model, one, report_xml, ts_field, write_package
from tests.test_sides_table import _db, _import, _p, _plain_expectations

T = "2026-03-05T21:31:00.000-05:00"
SAME = "2026-03-06T02:31:00.000+00:00"  # T, written in UTC
LATER = "2026-03-05T22:31:00.000-05:00"
A, ME, B = "sam-id", "me-id", "bea-id"
IN = field("Direction", "Incoming")
FROM = one("From", _p(A, False))
TO = many("To", [_p(ME, True)])


def _party(*parts: str) -> str:
    return model("Party", *parts)


# name -> (parts of the message, what is stored: direction, sender, text, time kept or not, the
# flag that lists it)
STORED = ("incoming", A, "hello", True)
NO_SIDES = ("unknown", None, "hello", True)
BODY, TIME = field("Body", "hello"), ts_field("TimeStamp", T)
MESSAGES: dict[str, tuple[list[str], tuple, str | None]] = {
    "same direction": ([FROM, TO, IN, IN, BODY, TIME], STORED, None),
    "two directions": (
        [FROM, TO, IN, field("Direction", "Outgoing"), BODY, TIME],
        NO_SIDES,
        "direction_columns_disagree",
    ),
    "a further direction not known": (
        [FROM, TO, IN, field("Direction", "Sideways"), BODY, TIME],
        STORED,
        "field_written_twice",
    ),
    "a blank direction, then one": (
        [FROM, TO, field("Direction", ""), IN, BODY, TIME],
        STORED,
        None,
    ),
    "two folders": (
        [FROM, TO, field("Folder", "Inbox"), field("Folder", "Sent"), BODY, TIME],
        NO_SIDES,
        "direction_columns_disagree",
    ),
    "a second status": (
        [FROM, TO, IN, field("Status", "Read"), field("Status", "Sent"), BODY, TIME],
        NO_SIDES,
        "direction_columns_disagree",
    ),
    "one instant twice": ([FROM, TO, IN, BODY, TIME, ts_field("TimeStamp", SAME)], STORED, None),
    "two times": (
        [FROM, TO, IN, BODY, TIME, ts_field("TimeStamp", LATER)],
        ("incoming", A, "hello", False),
        None,
    ),
    "one text twice": ([FROM, TO, IN, BODY, BODY, TIME], STORED, None),
    "a blank text, then one": ([FROM, TO, IN, field("Body", ""), BODY, TIME], STORED, None),
    "two texts": (
        [FROM, TO, IN, BODY, field("Body", "bye"), TIME],
        ("incoming", A, "hello\n‖\nbye", True),
        "body_written_twice",
    ),
    "one sender twice": ([FROM, FROM, TO, IN, BODY, TIME], STORED, None),
    "two senders": (
        [FROM, one("From", _p(B, False)), TO, IN, BODY, TIME],
        NO_SIDES,
        "sides_written_twice",
    ),
    "a sender's name, then an identifier without it": (
        [one("From", _party(field("Name", "Sam"))), one("From", _p(A)), TO, IN, BODY, TIME],
        NO_SIDES,
        "sides_written_twice",
    ),
    "an identifier, then a sender's name": (
        [one("From", _p(A)), one("From", _party(field("Name", "Sam"))), TO, IN, BODY, TIME],
        NO_SIDES,
        "sides_written_twice",
    ),
    "a sender's name, then the same name with an identifier": (
        [
            one("From", _party(field("Name", "Sam"))),
            one("From", _party(field("Identifier", A), field("Name", "sam"))),
            TO,
            IN,
            BODY,
            TIME,
        ],
        STORED,
        None,
    ),
    "two senders in one field": (
        [many("From", [_p(A, False), _p(B, False)]), TO, IN, BODY, TIME],
        NO_SIDES,
        "sides_written_twice",
    ),
    "two owner marks": (
        [
            FROM,
            many(
                "To",
                [
                    _party(
                        field("Identifier", ME),
                        field("IsPhoneOwner", "True"),
                        field("IsPhoneOwner", "False"),
                    )
                ],
            ),
            IN,
            BODY,
            TIME,
        ],
        NO_SIDES,
        "sides_written_twice",
    ),
    "two identifiers": (
        [
            one("From", _party(field("Identifier", A), field("Identifier", B))),
            TO,
            IN,
            BODY,
            TIME,
        ],
        NO_SIDES,
        "sides_written_twice",
    ),
    "a time, and one with no offset that can be it": (
        [FROM, TO, IN, BODY, TIME, ts_field("TimeStamp", "2026-03-05T21:31:00.000")],
        STORED,
        "field_written_twice",
    ),
    "a time with no offset, then the time": (
        [FROM, TO, IN, BODY, ts_field("TimeStamp", "2026-03-05T21:31:00.000"), TIME],
        STORED,
        "field_written_twice",
    ),
    "a time, and one with no offset that cannot be it": (
        [FROM, TO, IN, BODY, TIME, ts_field("TimeStamp", "2026-03-05T21:36:07.000")],
        ("incoming", A, "hello", False),
        None,
    ),
    "one time with no offset, written two ways": (
        [
            FROM,
            TO,
            IN,
            BODY,
            ts_field("TimeStamp", "2026-03-05T21:31:00.000"),
            ts_field("TimeStamp", "2026-03-05 21:31:00"),
        ],
        ("incoming", A, "hello", False),
        None,
    ),
    "one phone number written two ways": (
        [
            field("Source", "Native Messages"),
            TO,
            IN,
            BODY,
            TIME,
            one(
                "From",
                _party(field("Identifier", "+19195550100"), field("Identifier", "9195550100")),
            ),
        ],
        ("incoming", "+19195550100", "hello", True),
        None,
    ),
    "two ids that differ only in case": (
        [
            one("From", _party(field("Identifier", "AbC"), field("Identifier", "aBc"))),
            TO,
            IN,
            BODY,
            TIME,
        ],
        NO_SIDES,
        "sides_written_twice",
    ),
    "an owner mark written two ways": (
        [
            FROM,
            IN,
            BODY,
            TIME,
            many(
                "To",
                [
                    _party(
                        field("Identifier", ME),
                        field("IsPhoneOwner", "True"),
                        field("IsPhoneOwner", "1"),
                    )
                ],
            ),
        ],
        STORED,
        None,
    ),
    "a name, then two other senders": (
        [
            one("From", _party(field("Name", "Sam"))),
            FROM,
            one("From", _p(B, False)),
            TO,
            IN,
            BODY,
            TIME,
        ],
        NO_SIDES,
        "sides_written_twice",
    ),
    "two apps": (
        [field("Source", "Signal"), field("Source", "Wire"), FROM, TO, IN, BODY, TIME],
        STORED,
        "field_written_twice",
    ),
}


def _package(path: Path, parts: dict[str, list[str]]) -> Path:
    chats = [
        model(
            "Chat",
            field("Source", "Signal"),
            field("Id", f"c{n}"),
            many("Messages", [model("InstantMessage", *p, id=f"m{n}")], "InstantMessage"),
            id=f"c{n}",
        )
        for n, p in enumerate(parts.values())
    ]
    return write_package(path, report_xml({"Chat": chats}))


def _rows(conn: sqlite3.Connection) -> list[tuple]:
    return conn.execute(
        "SELECT m.direction, a.identifier, m.body, m.ts_utc, m.ts_raw FROM messages m"
        " LEFT JOIN accounts a ON a.id = m.sender_account_id ORDER BY m.locator"
    ).fetchall()


def _flags(payload: dict) -> dict[str, list[str]]:
    return {k: v for t in payload["tables"] for k, v in (t.get("flagged_locators") or {}).items()}


@pytest.mark.parametrize("name", MESSAGES)
def test_a_message_field_written_twice_is_read_in_full_by_all_three_readers(tmp_path, name):
    parts, want, flag = MESSAGES[name]
    path = _package(tmp_path / "m.ufdr", {name: parts})
    conn, payload = _import(path)
    (got,) = _rows(conn)
    assert (*got[:3], got[3] is not None) == want
    listed = set(_flags(payload)) & {
        "direction_columns_disagree", "sides_written_twice", "body_written_twice",
        "field_written_twice",
    }  # fmt: skip
    assert listed == ({flag} if flag else set())
    expected = _plain_expectations(path, tmp_path / "plain")["Chat[1]/Messages[1]"]
    assert expected["direction"] == want[0]
    assert expected["party"]["sender"] == want[1]
    assert expected["text"] == want[2]
    assert (expected["ts_utc"] is not None) == want[3]
    assert expected["ts_raw"] == got[4]
    assert ufdr_check.run(path).shareable["differences"] == 0


def test_two_times_are_both_kept_as_written_and_listed(tmp_path):
    conn, payload = _import(_package(tmp_path / "t.ufdr", {"t": MESSAGES["two times"][0]}))
    ((*_x, utc, raw),) = _rows(conn)
    assert utc is None and raw == f"{T} | {LATER}"
    (table,) = [t for t in payload["tables"] if t.get("time_problems")]
    assert table["time_problems"] == {"written_twice": 1}
    assert "written_twice" in table["time_problem_locators"]
    words = " ".join(i.plain for i in coverage.summaries(conn)[0].items)
    assert "two different times" in words


CALL = [field("Source", "Signal"), IN, many("Parties", [_p(A, False, "From"), _p(ME, True, "To")])]
CALLS: dict[str, tuple[list[str], tuple, str | None]] = {
    "one length twice": (
        [TIME, field("Duration", "65"), field("Duration", "00:01:05")],
        ("incoming", A, 65, True),
        None,
    ),
    "two lengths": (
        [TIME, field("Duration", "0"), field("Duration", "65")],
        ("incoming", A, None, True),
        "duration_written_twice",
    ),
    "a length not read": (
        [TIME, field("Duration", "65"), field("Duration", "a while")],
        ("incoming", A, 65, True),
        "field_written_twice",
    ),
    "two times": (
        [TIME, ts_field("TimeStamp", LATER), field("Duration", "65")],
        ("incoming", A, 65, False),
        None,
    ),
    "a start some seconds after the time": (
        [TIME, ts_field("StartTime", "2026-03-05T21:31:07.000-05:00"), field("Duration", "65")],
        ("incoming", A, 65, True),
        None,
    ),
    "two starts and no other time": (
        [ts_field("StartTime", T), ts_field("StartTime", LATER), field("Duration", "65")],
        ("incoming", A, 65, False),
        None,
    ),
    "a caller's name, then an identifier without it": (
        [TIME, one("From", _party(field("Name", "Sam"))), field("Duration", "65")],
        ("incoming", "Sam", 65, True),  # an account of the name alone
        "call_side_names_several",
    ),
    "two starts beside the time": (
        [TIME, ts_field("StartTime", T), ts_field("StartTime", LATER), field("Duration", "65")],
        ("incoming", A, 65, True),
        "field_written_twice",
    ),
    "one start twice beside the time": (
        [TIME, ts_field("StartTime", T), ts_field("StartTime", T), field("Duration", "65")],
        ("incoming", A, 65, True),
        None,
    ),
    "two callers": (
        [TIME, field("Duration", "65"), one("From", _p(B, False))],
        ("incoming", B, 65, True),  # the last of them, as before
        "call_side_names_several",
    ),
    "one caller marked not the owner's, then the owner's": (
        [TIME, field("Duration", "65"), one("From", _p(A, False)), one("From", _p(A, True))],
        ("unknown", None, 65, True),
        "call_sides_disagree",
    ),
    "one callee marked not the owner's, then the owner's": (
        [TIME, field("Duration", "65"), one("To", _p(ME, False)), one("To", _p(ME, True))],
        ("unknown", None, 65, True),
        "call_sides_disagree",
    ),
}


@pytest.mark.parametrize("name", CALLS)
def test_a_call_field_written_twice_is_read_in_full_by_all_three_readers(tmp_path, name):
    parts, want, flag = CALLS[name]
    path = write_package(
        tmp_path / "c.ufdr", report_xml({"Call": [model("Call", *CALL, *parts, id="k")]})
    )
    conn, payload = _import(path)
    (got,) = conn.execute(
        "SELECT c.direction, a.identifier, c.duration_s, c.ts_utc FROM calls c"
        " LEFT JOIN accounts a ON a.id = c.from_account_id"
    ).fetchall()
    assert (*got[:3], got[3] is not None) == want
    assert set(_flags(payload)) == ({flag} if flag else set())
    expected = _plain_expectations(path, tmp_path / "plain")["Call[1]"]
    assert expected["direction"] == want[0]
    assert expected["party"]["caller"] == want[1]
    assert expected["duration"] == want[2]
    assert (expected["ts_utc"] is not None) == want[3]
    assert ufdr_check.run(path).shareable["differences"] == 0


def test_a_message_with_two_texts_is_never_dropped_as_a_copy(tmp_path):
    """Two rows of one message id, one of them writing a second text: both are kept."""
    ident = field("Identifier", "content://sms/7")
    twice = [FROM, TO, IN, BODY, field("Body", "bye"), TIME, ident]
    path = _package(tmp_path / "copy.ufdr", {"a": twice, "b": list(twice)})
    conn, payload = _import(path)
    assert len(_rows(conn)) == 2 and not payload["ufdr"]["held_twice"]
    assert ufdr_check.run(path).shareable["differences"] == 0


# ---------------------------------------------------------------- Excel and AXIOM

XL_HEAD = ["Chat #", "From", "To", "Body", "Timestamp", "Direction"]
XL_ROW = ["1", "+15550001 Sam", "+15550002 Me (owner)", "hello", "2026-03-05 21:31:00(UTC-5)",
          "Incoming"]  # fmt: skip
SAM = "+15550001"
XL: list[tuple[str, str, tuple, str | None]] = [
    ("Message Direction", "Outgoing", ("unknown", None, "hello", True),
     "direction_columns_disagree"),
    ("Message Direction", "Incoming", ("incoming", SAM, "hello", True), None),
    ("Timestamp", "2026-03-05 22:31:00(UTC-5)", ("incoming", SAM, "hello", False), None),
    ("Date/Time", "2026-03-06 02:31:00(UTC+0)", ("incoming", SAM, "hello", True), None),
    # a chat's own start, not a second time of the message
    ("Start Time", "2026-03-01 02:31:00(UTC+0)", ("incoming", SAM, "hello", True), None),
    ("Sender", "+15550009 Bea", ("unknown", None, "hello", True), "sides_written_twice"),
    ("Sender", "Sam", ("incoming", SAM, "hello", True), None),
    ("To", "+15550003", ("incoming", SAM, "hello", True), "field_written_twice"),
    ("Message Text", "bye", ("incoming", SAM, "hello\n‖\nbye", True), "body_written_twice"),
    ("Chat #", "2", ("incoming", SAM, "hello", True), "field_written_twice"),
]  # fmt: skip


@pytest.mark.parametrize(("name", "value", "want", "flag"), XL)
def test_a_second_excel_column_of_one_field_is_never_passed_over(tmp_path, name, value, want, flag):
    wb = Workbook()
    ws = wb.active
    ws.title = "Chats"
    ws.append([*XL_HEAD, name])
    ws.append([*XL_ROW, value])
    path = tmp_path / "x.xlsx"
    wb.save(path)
    conn = _db()
    CellebriteExcelImporter(source_id="x1").import_source(path, conn)
    (got,) = _rows(conn)
    assert (*got[:3], got[3] is not None) == want
    assert set(_flags(_payload(conn))) == ({flag} if flag else set())


def _payload(conn: sqlite3.Connection) -> dict:
    import json

    return json.loads(conn.execute("SELECT payload_json FROM source_coverage").fetchone()[0])


def test_a_second_excel_call_duration_is_never_passed_over(tmp_path):
    wb = Workbook()
    ws = wb.active
    ws.title = "Call Log"
    ws.append(["From", "To", "Timestamp", "Direction", "Duration", "Call Duration"])
    ws.append([SAM, "+15550002", "2026-03-05 21:31:00(UTC-5)", "Incoming", "00:01:05", "65"])
    ws.append([SAM, "+15550002", "2026-03-05 21:41:00(UTC-5)", "Incoming", "00:00:00", "65"])
    path = tmp_path / "c.xlsx"
    wb.save(path)
    conn = _db()
    CellebriteExcelImporter(source_id="x1").import_source(path, conn)
    assert conn.execute("SELECT duration_s FROM calls ORDER BY ts_utc").fetchall() == [
        (65,),
        (None,),
    ]
    assert _flags(_payload(conn)) == {"duration_written_twice": ["Call Log!3"]}


AX_TS = "Message Date/Time - UTC+00:00 (M/d/yyyy)"
AX_HIT = [("Sender", SAM), ("Recipient", "+15550002"), ("Message", "hello"),
          (AX_TS, "3/6/2026 2:31:00 AM"), ("Direction", "Incoming")]  # fmt: skip
AX: list[tuple[str, str, tuple, str | None]] = [
    ("Direction", "Outgoing", ("unknown", None, "hello", True), "direction_columns_disagree"),
    (AX_TS, "3/6/2026 3:31:00 AM", ("incoming", SAM, "hello", False), None),
    # the same instant in a field of the same name with another offset
    ("Message Date/Time - UTC-05:00 (M/d/yyyy)", "3/5/2026 9:31:00 PM",
     ("incoming", SAM, "hello", True), None),
    ("Message Date/Time - UTC-05:00 (M/d/yyyy)", "3/5/2026 9:41:00 PM",
     ("incoming", SAM, "hello", False), None),
    ("Sender", "+15550009", ("unknown", None, "hello", True), "sides_written_twice"),
    ("Message", "bye", ("incoming", SAM, "hello\n‖\nbye", True), "body_written_twice"),
    # another field's identifier: the app's own number of the account, or another person
    ("Sender ID", "+15550009", ("incoming", SAM, "hello", True), "field_written_twice"),
    ("Sender ID", SAM, ("incoming", SAM, "hello", True), None),
]  # fmt: skip


def _excel(tmp_path: Path, head: list[str], *rows: list[str]) -> sqlite3.Connection:
    wb = Workbook()
    ws = wb.active
    ws.title = "Chats"
    ws.append(head)
    for row in rows:
        ws.append(row)
    wb.save(tmp_path / "x.xlsx")
    conn = _db()
    CellebriteExcelImporter(source_id="x1").import_source(tmp_path / "x.xlsx", conn)
    return conn


def _axiom(tmp_path: Path, *hits: list[tuple[str, str]]) -> sqlite3.Connection:
    path = write_xml(
        tmp_path / "a.xml", axiom_report_xml([("Android WhatsApp Messages", list(hits))])
    )
    conn = _db()
    AxiomImporter(source_id="ax1").import_source(path, conn)
    return conn


def _receivers(conn: sqlite3.Connection) -> list[str]:
    return [r[0] for r in conn.execute(
        "SELECT a.identifier FROM message_recipients r JOIN accounts a ON a.id = r.account_id"
        " ORDER BY 1")]  # fmt: skip


def test_a_device_local_column_beside_the_utc_one_keeps_the_utc_time(tmp_path):
    head = [*XL_HEAD[:4], "Timestamp (UTC+0)", "Direction", "Timestamp (Device local)"]
    row = [*XL_ROW[:4], "2026-03-06 02:31:00", "Incoming", "2026-03-05 21:31:00"]
    other = [*row[:-1], "2026-03-05 21:36:07"]
    conn = _excel(tmp_path, head, row, other)
    (kept, not_kept) = _rows(conn)
    assert kept[3] == "2026-03-06T02:31:00Z" and kept[4] == "2026-03-06 02:31:00"
    assert not_kept[3] is None and " | " in not_kept[4]
    # not shown to be the same moment, so the record is listed
    assert _flags(_payload(conn)) == {"field_written_twice": ["Chats!2"]}


def test_the_owners_mark_in_a_second_sender_column_counts(tmp_path):
    row = [XL_ROW[0], SAM, "+15550002", *XL_ROW[3:], SAM + " (owner)"]
    conn = _excel(tmp_path, [*XL_HEAD, "Sender"], row)
    assert _rows(conn)[0][:2] == ("unknown", None)
    assert set(_flags(_payload(conn))) == {"direction_disagrees_with_owner_marks"}


def test_a_message_and_its_reply_share_a_thread_beside_a_second_sender_column(tmp_path):
    head = ["From", "To", "Body", "Timestamp", "Direction", "Sender"]
    one_way = [SAM, "+15550002", "hi", "2026-03-05 21:31:00(UTC-5)", "Incoming", SAM]
    back = ["+15550002", SAM, "yo", "2026-03-05 21:32:00(UTC-5)", "Outgoing", "+15550002"]
    conn = _excel(tmp_path, head, one_way, back)
    assert conn.execute("SELECT count(DISTINCT thread_id) FROM messages").fetchone() == (1,)


def _senders(conn: sqlite3.Connection) -> list[tuple]:
    return conn.execute(
        "SELECT a.identifier, a.display_name FROM messages m"
        " JOIN accounts a ON a.id = m.sender_account_id"
    ).fetchall()


def test_a_senders_name_in_one_column_and_an_id_in_the_other_are_not_joined(tmp_path):
    """Mabillon links no identities itself: whether the two are one sender is not known, so no
    side is stored, and both stay in the case."""
    head = ["From", *XL_HEAD[2:], "Sender"]
    conn = _excel(tmp_path, head, ["Sam", *XL_ROW[2:], SAM])
    assert _rows(conn)[0][:2] == ("unknown", None)
    assert set(_flags(_payload(conn))) == {"sides_written_twice"}
    assert {("Sam", "Sam", 0), (SAM, None, 0)} <= set(_accounts(conn))
    # one of the two is marked the phone owner's: who sent it is not known
    conn = _excel(tmp_path, head, ["Me (owner)", *XL_ROW[2:5], "", SAM])
    assert _rows(conn)[0][:2] == ("unknown", None)
    assert set(_flags(_payload(conn))) == {"sides_written_twice"}
    owners = conn.execute("SELECT identifier FROM accounts WHERE device_id IS NOT NULL").fetchall()
    assert (SAM,) not in owners


def test_a_second_to_column_keeps_every_receiver_and_the_owners_mark(tmp_path):
    row = [XL_ROW[0], SAM, "+15550003", *XL_ROW[3:5], "", "+15550002 (owner)"]
    conn = _excel(tmp_path, [*XL_HEAD, "To"], row)
    assert _receivers(conn) == ["+15550002", "+15550003"]
    assert _rows(conn)[0][0] == "incoming"  # a receiver is marked the owner's
    assert set(_flags(_payload(conn))) == {"field_written_twice"}


@pytest.mark.parametrize(
    ("name", "at", "value", "kept"),
    [("To", 2, "+15550003 Bob", "+15550003"), ("Chat #", 0, "7", None)],
)
def test_a_blank_first_column_never_hides_the_filled_second(tmp_path, name, at, value, kept):
    row = list(XL_ROW)
    row[at] = ""
    conn = _excel(tmp_path, [*XL_HEAD, name, "Participants"], [*row, value, "+15550008\n+15550009"])
    if kept:
        assert _receivers(conn) == [kept]
    else:
        assert "7" in conn.execute("SELECT id FROM threads").fetchone()[0]
    assert not _flags(_payload(conn))


def test_both_columns_of_a_second_date_or_time_stay_in_the_time_as_written(tmp_path):
    head = ["From", "To", "Body", "Direction", "Date", "Time"]
    row = [SAM, "+15550002", "hi", "Incoming", "2026-03-05", "21:31:00(UTC-5)"]
    conn = _excel(tmp_path, [*head, "Time"], [*row, "21:32:00(UTC-5)"])
    assert _rows(conn)[0][3:] == (
        None,
        "2026-03-05 21:31:00(UTC-5) | 2026-03-05 21:32:00(UTC-5)",
    )
    conn = _excel(tmp_path, [*head, "Date"], [*row[:4], "", row[5], "2026-03-05"])
    assert _rows(conn)[0][3:] == ("2026-03-06T02:31:00Z", "2026-03-05 21:31:00(UTC-5)")


def test_two_senders_both_stay_in_the_case_and_are_not_called_first_kept(tmp_path):
    conn = _excel(tmp_path, [*XL_HEAD, "Sender"], [*XL_ROW, "+15550009 Bea"])
    accounts = dict(conn.execute("SELECT identifier, display_name FROM accounts"))
    assert accounts["+15550009"] == "Bea" and SAM in accounts
    assert "messages_with_multiple_senders_first_kept" not in _payload(conn)["counts"]
    # one sender written twice is one sender
    conn = _excel(tmp_path, [*XL_HEAD, "Sender"], [*XL_ROW, SAM])
    assert "messages_with_multiple_senders_first_kept" not in _payload(conn)["counts"]


def test_one_caller_written_twice_is_not_an_extra_party(tmp_path):
    parts = [*CALL, one("From", _p(A, False)), TIME]
    path = write_package(tmp_path / "c.ufdr", report_xml({"Call": [model("Call", *parts, id="k")]}))
    _conn, payload = _import(path)
    assert "calls_with_extra_parties_dropped" not in payload["counts"]


def test_an_axiom_time_is_read_in_its_own_fields_date_format(tmp_path):
    day_first = "Message Date/Time - UTC+00:00 (d/M/yyyy)"
    rest = [h for h in AX_HIT if h[0] != AX_TS]
    only = [*rest, (AX_TS, ""), (day_first, "6/3/2026 2:31:00 AM")]
    both = [*AX_HIT, (day_first, "6/3/2026 2:31:00 AM")]
    conn = _axiom(tmp_path, only, both)
    assert [r[3] for r in _rows(conn)] == ["2026-03-06T02:31:00Z"] * 2
    assert not any(t.get("time_problems") for t in _payload(conn)["tables"])


def test_an_axiom_sender_id_beside_a_name_adds_no_second_sender(tmp_path):
    rest = [h for h in AX_HIT if h[0] != "Sender"]
    conn = _axiom(tmp_path, [("Sender", "Sam Smith"), ("Sender ID", SAM), *rest])
    assert [name for _ident, name in _senders(conn)] == ["Sam Smith"]
    assert _rows(conn)[0][0] == "incoming"
    # its number is not stored, so the record is listed
    assert set(_flags(_payload(conn))) == {"field_written_twice"}


def test_an_axiom_blank_recipient_never_hides_the_filled_one(tmp_path):
    rest = [h for h in AX_HIT if h[0] != "Recipient"]
    conn = _axiom(tmp_path, [*rest, ("Recipient", ""), ("Recipient", "+15550002")])
    assert _receivers(conn) == ["+15550002"]
    assert not _flags(_payload(conn))


@pytest.mark.parametrize(("name", "value", "want", "flag"), AX)
def test_an_axiom_field_written_twice_is_never_passed_over(tmp_path, name, value, want, flag):
    path = write_xml(
        tmp_path / "a.xml",
        axiom_report_xml([("Android WhatsApp Messages", [[*AX_HIT, (name, value)]])]),
    )
    conn = _db()
    AxiomImporter(source_id="ax1").import_source(path, conn)
    (got,) = _rows(conn)
    assert (*got[:3], got[3] is not None) == want
    assert set(_flags(_payload(conn))) == ({flag} if flag else set())


def test_ufdr_check_catches_a_second_direction_left_unread(tmp_path, monkeypatch):
    from core.ingest import cellebrite_common

    path = _package(tmp_path / "d.ufdr", {"d": MESSAGES["two directions"][0]})
    assert ufdr_check.run(path).shareable["differences"] == 0
    monkeypatch.setattr(
        cellebrite_common.Row, "texts", lambda row, *names: [v for n in names if (v := row.text(n))]
    )
    assert ufdr_check.run(path).shareable["differences"] > 0


@pytest.mark.parametrize("name", ["two texts", "two times"])
def test_ufdr_check_catches_a_second_text_or_time_left_unread(tmp_path, monkeypatch, name):
    from core.ingest import ufdr

    path = _package(tmp_path / "b.ufdr", {"b": MESSAGES[name][0]})
    monkeypatch.setattr(ufdr._Model, "raws", lambda m, *names: [m.raw(*names) or ""])
    assert ufdr_check.run(path).shareable["differences"] > 0


@pytest.mark.parametrize("name", ["two owner marks", "two identifiers", "two senders"])
def test_ufdr_check_catches_a_side_written_twice_and_kept(tmp_path, monkeypatch, name):
    from core.ingest import cellebrite_common

    path = _package(tmp_path / "s.ufdr", {"s": MESSAGES[name][0]})
    monkeypatch.setattr(cellebrite_common, "sides_written_twice", lambda *_a: False)
    assert ufdr_check.run(path).shareable["differences"] > 0


def test_a_chat_member_marked_both_ways_leaves_the_chat_without_sides(tmp_path):
    marks = (field("IsPhoneOwner", "True"), field("IsPhoneOwner", "False"))
    chat = model(
        "Chat",
        field("Source", "Signal"),
        field("Id", "c"),
        many("Participants", [_p(A), _party(field("Identifier", ME), *marks)]),
        many("Messages", [model("InstantMessage", FROM, IN, BODY, TIME, id="m")], "InstantMessage"),
        id="c",
    )
    path = write_package(tmp_path / "member.ufdr", report_xml({"Chat": [chat]}))
    conn, payload = _import(path)
    assert _rows(conn)[0][:2] == ("unknown", None)
    assert set(_flags(payload)) == {"sides_written_twice"}
    assert ufdr_check.run(path).shareable["differences"] == 0


@pytest.mark.parametrize("ext", ["xml", "xlsx"])
def test_an_axiom_call_written_twice_is_read_in_full(tmp_path, ext):
    ts = "Call Date/Time - UTC+00:00 (M/d/yyyy)"
    hit = [("Caller", SAM), ("Callee", "+15550002"), (ts, "3/6/2026 2:31:00 AM"),
           ("Direction", "Incoming"), ("Duration", "00:00:00"), ("Duration", "65")]  # fmt: skip
    arts = [("Android Call Logs", [hit])]
    if ext == "xml":
        path = write_xml(tmp_path / "a.xml", axiom_report_xml(arts))
    else:
        wb = Workbook()
        ws = wb.active
        ws.title = "Android Call Logs"
        ws.append([k for k, _v in hit])
        ws.append([v for _k, v in hit])
        path = tmp_path / "a.xlsx"
        wb.save(path)
    conn = _db()
    AxiomImporter(source_id="ax1").import_source(path, conn)
    assert conn.execute("SELECT direction, duration_s FROM calls").fetchall() == [
        ("incoming", None)
    ]
    assert set(_flags(_payload(conn))) == {"duration_written_twice"}


def test_a_column_compared_is_named_on_the_coverage_page(tmp_path):
    wb = Workbook()
    ws = wb.active
    ws.title = "Chats"
    ws.append([*XL_HEAD, "Date/Time", "Start Time"])
    ws.append([*XL_ROW, XL_ROW[4], "2026-03-01 02:31:00(UTC+0)"])
    path = tmp_path / "x.xlsx"
    wb.save(path)
    conn = _db()
    CellebriteExcelImporter(source_id="x1").import_source(path, conn)
    items = [i for i in coverage.summaries(conn)[0].items if i.code == "duplicate_column"]
    assert [i.level for i in items] == ["info", "attention"]
    assert "was compared, record by record, with" in items[0].plain
    assert "was not read" in items[1].plain


@pytest.mark.parametrize(
    ("head", "cells", "utc", "listed"),
    [
        # the second column's own offset, not the first's
        (["Date", "Time (UTC+0)", "Time (UTC-5)"], ["2026-03-05", "", "21:31:00"], True, False),
        # one moment in two zones
        (["Date", "Time (UTC-5)", "Time (UTC-4)"], ["2026-03-05", "21:31:00", "22:31:00"],
         True, False),
        (["Date", "Time (UTC-5)", "Time (Device local)"],
         ["2026-03-05", "21:31:00", "21:31:00"], True, True),
        # one clock text under two offsets is two times
        (["Date", "Time (UTC-5)", "Time (UTC+0)"], ["2026-03-05", "21:31:00", "21:31:00"],
         False, False),
        # a value that states no other time
        (["Timestamp", "Date/Time"], ["2026-03-05 21:31:00(UTC-5)", "2026-03-05"], True, True),
        (["Timestamp", "Date/Time"], ["2026-03-05 21:31:00(UTC-5)", "N/A"], True, True),
        (["Timestamp", "Date/Time"], ["2026-03-05 21:31:00(UTC-5)", "2024-07-01"], False, False),
        (["Timestamp", "Date/Time"],
         ["2026-03-05 21:31:00(UTC-5)", "2026-03-05 9:31 PM EST"], True, True),
        (["Timestamp", "Date/Time"],
         ["2026-03-05 21:31:00(UTC-5)", "2024-07-01 3:00 PM EST"], False, False),
    ],
)  # fmt: skip
def test_two_time_columns_are_each_read_as_their_header_says(tmp_path, head, cells, utc, listed):
    names = ["From", "To", "Body", "Direction", *head]
    conn = _excel(tmp_path, names, [SAM, "+15550002", "hi", "Incoming", *cells])
    assert _rows(conn)[0][3] == ("2026-03-06T02:31:00Z" if utc else None)
    assert set(_flags(_payload(conn))) == ({"field_written_twice"} if listed else set())


def test_a_second_time_column_in_the_other_date_format_keeps_its_own_order(tmp_path):
    row = [SAM, "+15550002", "hi", "Incoming"]
    conn = _excel(
        tmp_path,
        ["From", "To", "Body", "Direction", "Timestamp", "Date/Time"],
        [*row, "25/3/2026 21:31(UTC+0)", "3/25/2026 21:31(UTC+0)"],
        [*row, "4/3/2026 21:31(UTC+0)", "3/4/2026 21:31(UTC+0)"],
    )
    assert [r[3] for r in _rows(conn)] == ["2026-03-25T21:31:00Z", "2026-03-04T21:31:00Z"]


def test_a_reply_shares_the_thread_beside_a_second_to_column(tmp_path):
    head = ["From", "To", "Body", "Timestamp", "To"]
    at = "2026-03-05 21:31:00(UTC-5)"
    there = [SAM, "+15550002", "hi", at, "+15550002"]
    conn = _excel(tmp_path, head, there, ["+15550002", SAM, "yo", at, SAM])
    assert conn.execute("SELECT count(DISTINCT thread_id) FROM messages").fetchone() == (1,)


def test_the_same_parties_written_twice_leave_a_call_as_it_is(tmp_path):
    listed = many("Parties", [_p(A), _p(ME, True)])
    call = model("Call", field("Source", "Signal"), IN, TIME, listed, listed, id="k")
    path = write_package(tmp_path / "c.ufdr", report_xml({"Call": [call]}))
    conn, payload = _import(path)
    assert conn.execute(
        "SELECT c.direction, a.identifier, b.identifier FROM calls c"
        " JOIN accounts a ON a.id = c.from_account_id JOIN accounts b ON b.id = c.to_account_id"
    ).fetchall() == [("incoming", A, ME)]
    assert not _flags(payload)
    expected = _plain_expectations(path, tmp_path / "plain")["Call[1]"]
    assert (expected["direction"], expected["party"]["caller"]) == ("incoming", A)
    assert ufdr_check.run(path).shareable["differences"] == 0


def test_a_second_account_column_marks_no_one_as_the_owner(tmp_path):
    head = [*XL_HEAD, "Account", "Account"]
    conn = _excel(tmp_path, head, [XL_ROW[0], SAM, "+15550002", *XL_ROW[3:], "+15550002", SAM])
    owners = conn.execute("SELECT identifier FROM accounts WHERE device_id IS NOT NULL").fetchall()
    assert owners == [("+15550002",)]
    assert set(_flags(_payload(conn))) == {"field_written_twice"}


def test_a_related_copy_with_another_second_text_is_listed(tmp_path):
    def said(second: str, *rest: str) -> str:
        return model("InstantMessage", FROM, TO, IN, BODY, field("Content", second), TIME, *rest,
                     id=f"m-{second}")  # fmt: skip

    for n, second in enumerate(("bye", "something else")):
        held = said("bye", f"<RelatedModels>{said(second)}</RelatedModels>")
        path = write_package(tmp_path / f"{n}.ufdr", report_xml({"InstantMessage": [held]}))
        _conn, payload = _import(path)
        assert ("related_copy_unmatched" in _flags(payload)) == bool(n)
        assert ufdr_check.run(path).shareable["differences"] == 0


# ---------------------------------------------------------------- found by the third review

TWO_TS = ["Timestamp (UTC+0)", "Timestamp (Device local)"]


def _two_columns(tmp_path: Path, head: tuple[str, str], cells: tuple[str, str], zone: str = ""):
    book = Workbook()
    sheet = book.active
    sheet.title = "Chats"
    sheet.append(["Chat #", "From", "To", "Body", "Direction", "Source", *head])
    sheet.append(["1", "+15550001", "+15550002", "hello", "Incoming", "Signal", *cells])
    if zone:
        summary = book.create_sheet("Summary", 0)
        for row in (("Property", "Value"), ("Report time zone", zone)):
            summary.append(row)
    book.save(tmp_path / "t.xlsx")
    conn = _db()
    CellebriteExcelImporter(source_id="x").import_source(tmp_path / "t.xlsx", conn)
    return conn


@pytest.mark.parametrize(
    ("cells", "utc", "raw", "flags"),
    [
        # two zone names, three hours apart: no time, and both kept
        (("2026-03-05 21:31:00 EST", "2026-03-05 21:31:00 PST"), None,
         "2026-03-05 21:31:00 EST | 2026-03-05 21:31:00 PST", set()),
        # a zone name beside none: not shown to be one
        (("2026-03-05 21:31:00 EST", "2026-03-05 21:31:00"), None,
         "2026-03-05 21:31:00 EST", {"field_written_twice"}),
        # one written without its seconds: the finer one is the time, in either order
        (("2026-03-05 21:31:27(UTC-5)", "2026-03-05 21:31(UTC-5)"), "2026-03-06T02:31:27Z",
         "2026-03-05 21:31:27(UTC-5)", set()),
        (("2026-03-05 21:31(UTC-5)", "2026-03-05 21:31:27(UTC-5)"), "2026-03-06T02:31:27Z",
         "2026-03-05 21:31:27(UTC-5)", set()),
        (("2026-03-05 21:32(UTC-5)", "2026-03-05 21:31:27(UTC-5)"), None,
         "2026-03-05 21:32(UTC-5) | 2026-03-05 21:31:27(UTC-5)", set()),
    ],
)  # fmt: skip
def test_two_times_are_compared_with_their_zone_names_and_precision(
    tmp_path, cells, utc, raw, flags
):
    conn = _two_columns(tmp_path, ("Timestamp", "Date/Time"), cells)
    assert _rows(conn)[0][3:] == (utc, raw)
    assert set(_flags(_payload(conn))) == flags
    problems = _payload(conn)["tables"][0]["time_problems"]
    assert ("written_twice" in problems) == (" | " in raw)


@pytest.mark.parametrize("turned", [False, True])
def test_the_reports_offset_is_not_given_to_a_device_local_column(tmp_path, turned):
    head, cells = TWO_TS, ["2026-03-06 02:31:00", "2026-03-05 21:31:00"]
    if turned:
        head, cells = head[::-1], cells[::-1]
    conn = _two_columns(tmp_path, head, cells, "UTC+0")
    assert _rows(conn)[0][3:] == ("2026-03-06T02:31:00Z", "2026-03-06 02:31:00")
    # with the UTC column blank there is no time to give it
    conn = _two_columns(tmp_path, head, ["" if "02:31" in c else c for c in cells], "UTC+0")
    assert _rows(conn)[0][3:] == (None, "2026-03-05 21:31:00")


UFDR_TIMES = {
    "a part of a second left out": (["21:31:00.412-05:00", "21:31:00-05:00"], 0),
    "the seconds left out": (["21:31-05:00", "21:31:27-05:00"], 1),
    "one time twice beside another": (
        ["21:31:00-05:00", "22:31:00-05:00", "21:31:00-05:00"],
        None,
    ),
}


@pytest.mark.parametrize("name", UFDR_TIMES)
def test_ufdr_times_are_compared_at_the_precision_written(tmp_path, name):
    values, kept = UFDR_TIMES[name]
    times = [f"2026-03-05T{v}" for v in values]
    parts = [FROM, TO, IN, BODY, *(ts_field("TimeStamp", v) for v in times)]
    path = _package(tmp_path / "p.ufdr", {"p": parts})
    conn, _payload_ = _import(path)
    (row,) = _rows(conn)
    assert row[4] == (" | ".join(times[:2]) if kept is None else times[kept])
    assert (row[3] is None) == (kept is None)
    assert ufdr_check.run(path).shareable["differences"] == 0
    expected = _plain_expectations(path, tmp_path / "plain")["Chat[1]/Messages[1]"]
    assert expected["ts_raw"] == row[4]
    assert (expected["ts_utc"] is None) == (kept is None)


@pytest.mark.parametrize("record", ["message", "call"])
def test_a_ufdr_name_not_the_owners_beside_an_id_that_is_has_no_sides(tmp_path, record):
    froms = [one("From", _party(field("Name", "Maria"), field("IsPhoneOwner", "False"))),
             one("From", _p(ME, True))]  # fmt: skip
    if record == "message":
        path = _package(tmp_path / "o.ufdr", {"o": [*froms, BODY, TIME]})
    else:
        call = model("Call", field("Source", "Signal"), *froms, IN, TIME, id="k")
        path = write_package(tmp_path / "o.ufdr", report_xml({"Call": [call]}))
    conn, payload = _import(path)
    table, sender = ("messages", "sender") if record == "message" else ("calls", "from")
    assert conn.execute(f"SELECT direction, {sender}_account_id FROM {table}").fetchall() == [  # noqa: S608
        ("unknown", None)
    ]
    assert set(_flags(payload)) & {"sides_written_twice", "call_sides_disagree"}
    assert ufdr_check.run(path).shareable["differences"] == 0
    expected = _plain_expectations(path, tmp_path / "plain")
    assert next(iter(expected.values()))["direction"] == "unknown"


def test_a_reply_shares_the_thread_beside_a_name_and_an_id(tmp_path):
    head = ["From", "Sender", "To", "Body", "Direction", "Source", "Timestamp"]
    when = "2026-03-05 21:31:00(UTC-5)"
    book = Workbook()
    sheet = book.active
    sheet.title = "Chats"
    for row in (
        head,
        ["Maria", "+15550001", "+15550002", "hello", "Incoming", "Signal", when],
        ["+15550002", "", "Maria", "bye", "Outgoing", "Signal", when],
    ):
        sheet.append(row)
    book.save(tmp_path / "t.xlsx")
    conn = _db()
    CellebriteExcelImporter(source_id="x").import_source(tmp_path / "t.xlsx", conn)
    assert len(conn.execute("SELECT DISTINCT thread_id FROM messages").fetchall()) == 1


def test_one_name_in_other_capitals_is_one_sender(tmp_path):
    parts = [one("From", _party(field("Name", n))) for n in ("Maria Reyes", "maria  reyes")]
    path = _package(tmp_path / "n.ufdr", {"n": [*parts, TO, IN, BODY, TIME]})
    conn, payload = _import(path)
    assert _rows(conn)[0][0] == "incoming"
    assert not _flags(payload)
    assert "messages_with_multiple_senders_first_kept" not in payload["counts"]
    assert ufdr_check.run(path).shareable["differences"] == 0
    head = [*XL_HEAD, "Sender"]
    conn = _excel(tmp_path, head, [XL_ROW[0], "+15550001 Maria Reyes", *XL_ROW[2:], "maria reyes"])
    assert _rows(conn)[0][:2] == ("incoming", "+15550001")
    assert not _flags(_payload(conn))


@pytest.mark.parametrize("sender", ["Maria Reyes", "+15550001", "mreyes"])
def test_the_owners_mark_on_an_axiom_sender_id_counts(tmp_path, sender):
    rest = [h for h in AX_HIT if h[0] not in ("Sender", "Direction")]
    conn = _axiom(tmp_path, [*rest, ("Sender", sender), ("Sender ID", "+15550001 (owner)"),
                             ("Direction", "Incoming")])  # fmt: skip
    assert _rows(conn)[0][:2] == ("unknown", None)


def test_a_received_call_with_two_parties_is_not_one_written_twice(tmp_path):
    call = model("Call", field("Source", "Signal"), IN, TIME, many("Parties", [_p(A), _p(B)]),
                 id="k")  # fmt: skip
    path = write_package(tmp_path / "c.ufdr", report_xml({"Call": [call]}))
    assert "field_written_twice" not in _flags(_import(path)[1])


def test_another_field_written_twice_is_listed_beside_directions_that_disagree(tmp_path):
    two_apps = [field("Source", "WhatsApp"), field("Source", "Telegram")]
    out = field("Direction", "Outgoing")
    path = _package(tmp_path / "m.ufdr", {"m": [FROM, TO, IN, out, BODY, TIME, *two_apps]})
    assert set(_flags(_import(path)[1])) == {"direction_columns_disagree", "field_written_twice"}
    call = model("Call", FROM, TO, IN, out, TIME, *two_apps, id="k")
    path = write_package(tmp_path / "c.ufdr", report_xml({"Call": [call]}))
    assert set(_flags(_import(path)[1])) == {"call_sides_disagree", "field_written_twice"}


@pytest.mark.parametrize("name", ["Id", "Source", "Name"])
def test_a_chats_field_written_twice_lists_its_messages(tmp_path, name):
    chat = model(
        "Chat",
        *([] if name == "Source" else [field("Source", "Signal")]),
        *([] if name == "Id" else [field("Id", "c")]),
        *(field(name, v) for v in ("WhatsApp", "Telegram")),
        many("Messages", [model("InstantMessage", FROM, TO, IN, BODY, TIME, id="m")],
             "InstantMessage"),
        id="c",
    )  # fmt: skip
    path = write_package(tmp_path / "c.ufdr", report_xml({"Chat": [chat]}))
    assert set(_flags(_import(path)[1])) == {"field_written_twice"}


def test_a_party_with_an_identifier_and_two_names_is_listed(tmp_path):
    party = _party(field("Identifier", A), field("Name", "Sam"), field("Name", "Rosa"))
    path = _package(tmp_path / "p.ufdr", {"p": [one("From", party), TO, IN, BODY, TIME]})
    conn, payload = _import(path)
    assert _rows(conn)[0][:2] == ("incoming", A)
    assert set(_flags(payload)) == {"field_written_twice"}


def test_an_axiom_field_not_read_is_not_said_to_be_compared(tmp_path):
    other = "Message Received Date/Time - UTC+00:00 (M/d/yyyy)"
    twice = [("Foo", "1"), ("Foo", "2"), (other, "3/6/2026 5:00:00 AM"),
             (other, "3/6/2026 6:00:00 AM"), ("Message", "hello")]  # fmt: skip
    (table,) = _payload(_axiom(tmp_path, [*AX_HIT, *twice]))["tables"]
    said = {d["field"]: d.get("read_for") for d in table["duplicate_columns"]}
    assert said["foo"] is None
    assert [v for k, v in said.items() if "received" in k] == [None]
    assert said["message"] == "compare"


def test_a_chat_messages_own_participants_name_no_second_sender(tmp_path):
    other = many("Participants", [_p(B, role="From")])
    path = _package(tmp_path / "p.ufdr", {"p": [FROM, TO, IN, other, BODY, TIME]})
    assert _rows(_import(path)[0])[0][:2] == ("incoming", A)
    assert ufdr_check.run(path).shareable["differences"] == 0


# ---------------------------------------------------------------- found by the fourth review


def test_the_reports_offset_is_not_given_to_a_device_local_time_beside_a_date(tmp_path):
    head = ("Date", "Time (UTC+0)", "Time (Device local)")
    conn = _two_columns(tmp_path, head, ("2026-03-05", "", "21:31:00"), "UTC+0")
    assert _rows(conn)[0][3:] == (None, "2026-03-05 21:31:00")


def test_two_times_in_compact_form_are_compared_to_the_second(tmp_path):
    cells = ("20260305T213100Z", "20260305T213155Z")
    conn = _two_columns(tmp_path, ("Timestamp", "Date/Time"), cells)
    assert _rows(conn)[0][3:] == (None, " | ".join(cells))


@pytest.mark.parametrize("name", ["again", "another zone"])
def test_an_axiom_sent_time_after_a_blank_one_comes_before_the_received_time(tmp_path, name):
    sent = "Message Sent Date/Time - UTC{} (M/d/yyyy)"
    rest = [h for h in AX_HIT if h[0] != AX_TS]
    second = {
        "again": (sent.format("+00:00"), "3/6/2026 2:31:00 AM"),
        "another zone": (sent.format("-05:00"), "3/5/2026 9:31:00 PM"),
    }[name]
    got = ("Message Received Date/Time - UTC+00:00 (M/d/yyyy)", "3/6/2026 5:00:00 AM")
    conn = _axiom(tmp_path, [*rest, (sent.format("+00:00"), ""), second, got])
    assert _rows(conn)[0][3] == "2026-03-06T02:31:00Z"


@pytest.mark.parametrize("second", ["carl-id", None])
def test_a_message_with_a_second_sender_is_never_dropped_as_a_copy(tmp_path, second):
    def said(n: int, *senders: str) -> str:
        return model("InstantMessage", field("Source", "Native Messages"), *senders, TO, IN, BODY,
                     TIME, field("Identifier", "content://sms/7"), id=f"m{n}")  # fmt: skip

    other = one("From", _p(second) if second else _party(field("Name", "Sam")))
    first = [FROM, one("From", _p(B))] if second else [FROM]
    path = write_package(
        tmp_path / "c.ufdr",
        report_xml({"InstantMessage": [said(1, *first), said(2, FROM, other)]}),
    )
    assert len(_rows(_import(path)[0])) == 2
    assert ufdr_check.run(path).shareable["differences"] == 0


def test_the_owners_mark_on_one_name_in_other_capitals_counts(tmp_path):
    marked = [one("From", _party(field("Name", n), field("IsPhoneOwner", o)))
              for n, o in (("Dana Reyes", "False"), ("dana reyes", "True"))]  # fmt: skip
    path = _package(tmp_path / "o.ufdr", {"o": [*marked, TO, IN, BODY, TIME]})
    conn, payload = _import(path)
    assert _rows(conn)[0][:2] == ("unknown", None)
    assert set(_flags(payload)) == {"owner_marks_disagree"}
    assert ufdr_check.run(path).shareable["differences"] == 0
    expected = _plain_expectations(path, tmp_path / "plain")["Chat[1]/Messages[1]"]
    assert expected["direction"] == "unknown"
    row = [XL_ROW[0], "Dana Reyes", "+15550002", *XL_ROW[3:], "dana reyes (owner)"]
    conn = _excel(tmp_path, [*XL_HEAD, "Sender"], row)
    assert _rows(conn)[0][:2] == ("unknown", None)


def test_an_axiom_reply_to_a_name_shares_the_thread_beside_a_sender_id(tmp_path):
    rest = [h for h in AX_HIT if h[0] not in ("Sender", "Recipient")]
    conn = _axiom(
        tmp_path,
        [*rest, ("Sender", "Maria Reyes"), ("Sender ID", SAM), ("Recipient", "+15550002")],
        [*rest, ("Sender", "+15550002"), ("Recipient", "Maria Reyes")],
    )
    # one account of hers, whether she sends or receives
    hers = (
        "SELECT id FROM accounts WHERE identifier = 'Maria Reyes' OR display_name = 'Maria Reyes'"
    )
    assert len(conn.execute(hers).fetchall()) == 1
    assert len(conn.execute("SELECT DISTINCT thread_id FROM messages").fetchall()) == 1


# ---------------------------------------------------------------- found by the fifth review


@pytest.mark.parametrize("owner", [" (owner)", ""])
def test_an_axiom_sender_with_an_id_is_no_receiver_of_the_message(tmp_path, owner):
    rest = [h for h in AX_HIT if h[0] not in ("Sender", "Recipient", "Direction")]
    names = ("Participants", f"Al Smith{owner}\nBo Jones")
    conn = _axiom(tmp_path, [*rest, ("Sender", "Al Smith"), ("Sender ID", SAM), names])
    assert [name for _ident, name in _senders(conn)] == ["Al Smith"]
    assert _receivers(conn) == ["Bo Jones"]
    assert _rows(conn)[0][0] == ("outgoing" if owner else "unknown")


def test_axiom_messages_with_only_ids_and_names_group_by_the_ids(tmp_path):
    rest = [h for h in AX_HIT if h[0] not in ("Sender", "Recipient")]

    def said(ident: str, name: str, to: str) -> list[tuple[str, str]]:
        return [*rest, ("Sender ID", ident), ("Sender Name", name), ("Recipient", to)]

    conn = _axiom(tmp_path, said("a1", "Al", "b1"), said("b1", "Bo", "a1"), said("c1", "Al", "b1"))
    threads = [t for (t,) in conn.execute("SELECT thread_id FROM messages ORDER BY locator")]
    assert threads[0] == threads[1] != threads[2]


def test_a_date_format_in_a_columns_name_is_no_zone(tmp_path):
    head, cells = ("Date (MM/DD/YYYY)", "Time"), ("3/13/2026", "18:05")
    assert _rows(_two_columns(tmp_path, head, cells, "UTC+0"))[0][3] == "2026-03-13T18:05:00Z"
    head = ("Timestamp (MM/DD/YYYY)", "Date/Time")
    conn = _two_columns(tmp_path, head, ("3/13/2026 18:05", "3/13/2026 18:05"), "UTC+0")
    assert _rows(conn)[0][3] == "2026-03-13T18:05:00Z"


def test_a_second_date_column_is_read_in_its_own_order_beside_an_offset(tmp_path):
    book = Workbook()
    sheet = book.active
    sheet.title = "Chats"
    for row in (
        ["Chat #", "From", "To", "Body", "Direction", "Source", "Date", "Date", "Time (UTC+0)"],
        ["1", "a", "b", "one", "Incoming", "Signal", "03/25/2026", "25/03/2026", "10:00:00"],
        ["1", "a", "b", "two", "Incoming", "Signal", "03/04/2026", "03/04/2026", "10:00:00"],
        ["1", "a", "b", "six", "Incoming", "Signal", "03/04/2026", "04/03/2026", "10:00:00"],
    ):
        sheet.append(row)
    book.save(tmp_path / "t.xlsx")
    conn = _db()
    CellebriteExcelImporter(source_id="x").import_source(tmp_path / "t.xlsx", conn)
    assert dict(conn.execute("SELECT body, ts_utc FROM messages")) == {
        "one": "2026-03-25T10:00:00Z", "two": None, "six": "2026-03-04T10:00:00Z"}  # fmt: skip


@pytest.mark.parametrize("edge", ["0001-01-01 00:00:00", "9999-12-31 23:59:59"])
def test_a_placeholder_time_at_the_edge_of_the_calendar_stops_nothing(tmp_path, edge):
    assert len(_rows(_two_columns(tmp_path, TWO_TS, (edge, edge)))) == 1
    assert len(_rows(_two_columns(tmp_path, TWO_TS, (edge, edge[:10])))) == 1


def test_the_owners_mark_beside_one_number_written_two_ways_is_the_senders(tmp_path):
    book = Workbook()
    sheet = book.active
    sheet.title = "SMS Messages"
    when = "2026-03-05 21:31:00(UTC-5)"
    for row in (
        ["From", "Sender", "To", "Body", "Timestamp"],
        ["+19195550100", "9195550100 (owner)", "+15550002", "hello", when],
        ["+19195550100", "", "+15550002", "bye", when],
    ):
        sheet.append(row)
    book.save(tmp_path / "t.xlsx")
    conn = _db()
    CellebriteExcelImporter(source_id="x").import_source(tmp_path / "t.xlsx", conn)
    assert [r[:2] for r in _rows(conn)] == [("outgoing", "+19195550100")] * 2


def test_the_import_checks_rules_do_not_check_a_time_that_is_no_date(tmp_path):
    times = [ts_field("TimeStamp", v) for v in ("0000-00-00T00:00:00", "2026-03-05T21:31:00")]
    path = _package(tmp_path / "z.ufdr", {"z": [FROM, TO, IN, BODY, *times]})
    expected = _plain_expectations(path, tmp_path / "plain")["Chat[1]/Messages[1]"]
    assert expected["ts_utc"] == "not checked"
    assert ufdr_check.run(path).shareable["differences"] == 0


@pytest.mark.parametrize(
    ("ident", "name", "want", "listed"),
    [
        (SAM, "Al", (SAM, "Al"), False),
        (f"{SAM} Al", "al", (SAM, "Al"), False),
        (f"{SAM} Al", "Bo", (SAM, "Al"), True),
    ],
)
def test_an_axiom_sender_name_beside_a_sender_id_alone_is_read_as_before(
    tmp_path, ident, name, want, listed
):
    rest = [h for h in AX_HIT if h[0] != "Sender"]
    conn = _axiom(tmp_path, [*rest, ("Sender ID", ident), ("Sender Name", name)])
    assert _senders(conn) == [want]
    assert ("field_written_twice" in _flags(_payload(conn))) is listed


# ---------------------------------------------------------------- found by the sixth review


@pytest.mark.parametrize("record", ["message", "call"])
def test_a_record_to_oneself_has_no_sides_whichever_from_names_the_person(tmp_path, record):
    froms = [one("From", _party(field("Name", "Bob"))), one("From", _p(A))]
    if record == "message":
        path = _package(tmp_path / "o.ufdr", {"o": [*froms, one("To", _p(A)), IN, BODY, TIME]})
    else:
        call = model("Call", field("Source", "Signal"), *froms, one("To", _p(A)), IN, TIME, id="k")
        path = write_package(tmp_path / "o.ufdr", report_xml({"Call": [call]}))
    conn, _payload_ = _import(path)
    table = "messages" if record == "message" else "calls"
    assert conn.execute(f"SELECT direction FROM {table}").fetchall() == [("unknown",)]  # noqa: S608
    assert ufdr_check.run(path).shareable["differences"] == 0
    (expected,) = _plain_expectations(path, tmp_path / "plain").values()
    assert expected["direction"] == "unknown"


@pytest.mark.parametrize(
    ("first", "second", "utc"),
    [
        ("2026-03-05 21:31:00(UTC-5)", datetime(2026, 3, 5), "2026-03-06T02:31:00Z"),
        (datetime(2026, 3, 5), "2026-03-05 21:31:00(UTC-5)", "2026-03-06T02:31:00Z"),
        ("2026-03-05 21:31:00(UTC-5)", datetime(2026, 3, 9), None),
    ],
)
def test_an_excel_date_cell_with_no_time_is_a_day_alone(tmp_path, first, second, utc):
    conn = _two_columns(tmp_path, ("Timestamp", "Date/Time"), (first, second))
    assert _rows(conn)[0][3] == utc
    assert ("field_written_twice" in _flags(_payload(conn))) is (utc is not None)


@pytest.mark.parametrize("turned", [False, True])
@pytest.mark.parametrize(("name", "second"), [("Bob", f"{SAM} Bob"), ("bob roy", "Bob Roy")])
def test_no_name_of_the_sender_is_a_receiver_among_the_members(tmp_path, name, second, turned):
    pair = (second, name) if turned else (name, second)
    head = ["Chat #", "From", "Sender", "Participants", "Body", "Timestamp"]
    row = ["1", *pair, f"{second}\n+15550002", "hello", XL_ROW[4]]
    assert _receivers(_excel(tmp_path, head, row)) == ["+15550002"]


@pytest.mark.parametrize(
    ("froms", "member", "direction"),
    [
        # one name in other capitals is one person, so the member's owner mark is the sender's
        ([field("Name", "Sam")], [field("Name", "sam ")], "outgoing"),
        ([field("Name", "Sam")], [field("Name", "Sam")], "outgoing"),
        # an identifier in a second From is never joined to the name in the first
        ([field("Name", "Bob"), field("Identifier", A)], [field("Identifier", A)], "unknown"),
    ],
)
def test_a_members_owner_mark_is_the_senders_only_when_they_are_one(
    tmp_path, froms, member, direction
):
    members = [_party(*member, field("IsPhoneOwner", "true")), _p(B)]
    messages = [
        model("InstantMessage", *(one("From", _party(f)) for f in froms), BODY, TIME, id="m")
    ]
    chat = model(
        "Chat",
        field("Source", "Signal"),
        many("Participants", members),
        many("Messages", messages, "InstantMessage"),
        id="c",
    )
    path = write_package(tmp_path / "w.ufdr", report_xml({"Chat": [chat]}))
    conn, _payload_ = _import(path)
    assert conn.execute("SELECT direction FROM messages").fetchall() == [(direction,)]
    assert ufdr_check.run(path).shareable["differences"] == 0
    (expected,) = _plain_expectations(path, tmp_path / "plain").values()
    assert expected["direction"] == direction


# ---------------------------------------------------------------- found by the seventh review

PEER_CELL = "+15550002"


def test_one_cell_of_an_identifier_and_the_owners_name_is_not_two_senders(tmp_path):
    """One From cell with the number on one line and "Sam (owner)" on the next is one field: its
    first line is the sender, as before, and a reply to it is in the same thread."""
    head = [h for h in XL_HEAD if h != "Chat #"]
    cell = f"{SAM}\nSam (owner)"
    out = [cell, PEER_CELL, "hello", XL_ROW[4], "Outgoing"]
    back = [PEER_CELL, cell, "hi", XL_ROW[4], "Incoming"]
    conn = _excel(tmp_path, head, out, back)
    assert conn.execute("SELECT direction FROM messages").fetchall() == [
        ("outgoing",),
        ("incoming",),
    ]
    sent = "SELECT a.identifier FROM messages m JOIN accounts a ON a.id = m.sender_account_id"
    assert conn.execute(sent).fetchone() == (SAM,)
    assert "sides_written_twice" not in _flags(_payload(conn))
    assert conn.execute("SELECT count(DISTINCT thread_id) FROM messages").fetchone() == (1,)


def _dated(tmp_path: Path, head: list[str], cells: list[str]) -> list[tuple]:
    first = ["From", "To", "Body", "Direction"]
    return _rows(_excel(tmp_path, first + head, [SAM, PEER_CELL, "hello", "Incoming", *cells]))


@pytest.mark.parametrize(
    ("times", "utc"),
    [
        # one instant that is the 15th in one zone and the 16th in the other
        (("3/15/2026 11:00:00 PM(UTC-5)", "3/16/2026 4:00:00 AM(UTC+0)"), "2026-03-16T04:00:00Z"),
        (("3/16/2026 4:00:00 AM(UTC+0)", "3/15/2026 11:00:00 PM(UTC-5)"), "2026-03-16T04:00:00Z"),
        # neither on the date: the Date column still disagrees
        (("3/17/2026 11:00:00 PM(UTC-5)", "3/18/2026 4:00:00 AM(UTC+0)"), None),
        # two instants
        (("3/15/2026 11:00:00 PM(UTC-5)", "3/16/2026 5:00:00 AM(UTC+0)"), None),
    ],
)
def test_a_date_is_the_day_of_one_of_two_full_times(tmp_path, times, utc):
    row = _dated(tmp_path, ["Date", "Time (UTC-5)", "Time (UTC)"], ["3/15/2026", *times])
    assert row[0][3] == utc


def test_a_date_beside_two_clocks_on_two_days_gives_no_time(tmp_path):
    """Which of the two clocks the date belongs to is not written, so the day is not known."""
    head = ["Date", "Time (UTC-5)", "Time (UTC)"]
    (tmp_path / "night").mkdir()
    assert _dated(tmp_path / "night", head, ["2026-03-15", "23:00:00", "04:00:00"])[0][3] is None
    assert _dated(tmp_path, head, ["2026-03-15", "10:00:00", "15:00:00"])[0][3] == (
        "2026-03-15T15:00:00Z"
    )


def test_an_offset_is_not_read_as_the_clock_of_a_compact_time(tmp_path):
    cells = ("20260305T213155+05:30", "20260305T213110+05:30")
    assert _rows(_two_columns(tmp_path, ("Timestamp", "Date/Time"), cells))[0][3] is None


@pytest.mark.parametrize("zone", ["Addis Ababa", "Nairobi", "MST", "Device local"])
def test_a_zone_name_with_date_letters_is_not_a_date_format(tmp_path, zone):
    head = ("Timestamp (UTC)", f"Timestamp ({zone})")
    cells = ("2026-03-05 21:31:55", "2026-03-06 00:31:55")
    conn = _two_columns(tmp_path, head, cells, "UTC")
    assert _rows(conn)[0][3] == "2026-03-05T21:31:55Z"


@pytest.mark.parametrize(
    "shape", ["MM/DD/YYYY", "yyyy-MM-dd HH:mm:ss", "d.M.yyyy", "DD-MMM-YYYY", "MMDDYYYY",
              "M/d/yyyy h:mm:ss tt", "MMM d, yyyy"]
)  # fmt: skip
def test_a_date_format_in_a_time_columns_name_is_not_a_zone(shape):
    from core.ingest.cellebrite_common import is_date_format

    assert is_date_format(shape)
    assert not any(map(is_date_format, ("Addis Ababa", "MST", "Day", "Sydney", "MYT", "my time")))


@pytest.mark.parametrize(
    ("again", "copies"),
    [
        ([TIME], 1),
        ([field("DateTime", T)], 1),
        ([field("Folder", "")], 1),
        ([many("Parties", [_party(field("Identifier", A), field("Role", "From"))])], 1),
        ([field("Body", "hello ")], 1),
        ([field("Body", "bye")], 2),
        ([field("DateTime", "2026-03-05T21:32:00.000-05:00")], 2),
        ([many("Parties", [_party(field("Identifier", B), field("Role", "From"))])], 2),
    ],
)
def test_a_copy_that_only_repeats_what_it_says_is_still_a_copy(tmp_path, again, copies):
    one_row = [FROM, TO, IN, BODY, TIME, field("Identifier", "content://sms/7")]
    path = _package(tmp_path / "copy.ufdr", {"a": [*one_row, *again], "b": [*one_row, *again]})
    conn, payload = _import(path)
    assert len(_rows(conn)) == copies
    assert len(payload["ufdr"]["held_twice"]) == 2 - copies
    assert ufdr_check.run(path).shareable["differences"] == 0


@pytest.mark.parametrize("offset", ["+05:30", "+0530", "Z"])
def test_two_compact_times_in_a_ufdr_are_two(tmp_path, offset):
    times = [
        ts_field(n, f"20260305T2131{s}{offset}") for n, s in (("TimeStamp", 55), ("DateTime", 10))
    ]
    path = _package(tmp_path / "t.ufdr", {"t": [FROM, TO, IN, BODY, *times]})
    conn, _payload_ = _import(path)
    assert _rows(conn)[0][3] is None
    assert ufdr_check.run(path).shareable["differences"] == 0
    (expected,) = _plain_expectations(path, tmp_path / "plain").values()
    assert expected["ts_utc"] == "not checked"  # it reads only a time written with colons


# ---------------------------------------------------------------- found by the eighth review


def test_an_axiom_notice_with_a_sender_id_is_still_sent_by_no_one(tmp_path):
    rest = [h for h in AX_HIT if h[0] not in ("Sender", "Recipient", "Direction")]
    notice = [("Sender", "System Message"), ("Sender ID", "0"), ("Recipient", "+15550002 (owner)")]
    assert _rows(_axiom(tmp_path, [*rest, *notice]))[0][0] == "unknown"


@pytest.mark.parametrize(("app", "one_party"), [(None, True), ("Phone", True), ("Signal", False)])
def test_a_phone_calls_caller_written_with_and_without_the_country_code_is_one(
    tmp_path, app, one_party
):
    """On another app they may be two: two callers are listed and the first kept; one party that
    writes two identifiers leaves the call no side."""
    froms = [one("From", _p("+19195550100")),
             many("Parties", [_p("9195550100", role="From")])]  # fmt: skip
    twice = _party(field("Identifier", "+19195550100"), field("Identifier", "9195550100"))
    source = [field("Source", app)] if app else []
    calls = [
        model("Call", *source, *who, IN, TIME, id=f"k{n}")
        for n, who in enumerate((froms, [one("From", twice)]))
    ]
    path = write_package(tmp_path / "k.ufdr", report_xml({"Call": calls}))
    conn, payload = _import(path)
    want = ["incoming", "incoming" if one_party else "unknown"]
    assert [d for (d,) in conn.execute("SELECT direction FROM calls ORDER BY locator")] == want
    assert ("call_side_names_several" in _flags(payload)) is not one_party
    assert ufdr_check.run(path).shareable["differences"] == 0
    plain = _plain_expectations(path, tmp_path / "plain")
    assert [plain[loc]["direction"] for loc in sorted(plain)] == want


@pytest.mark.parametrize("turned", [False, True])
def test_two_excel_date_cells_of_two_days_give_no_time(tmp_path, turned):
    cells = (datetime(2026, 3, 6), datetime(2026, 3, 5))
    head = ("Timestamp (UTC)", "Date/Time (UTC)")
    conn = _two_columns(tmp_path, head, cells[::-1] if turned else cells)
    assert _rows(conn)[0][3] is None


@pytest.mark.parametrize("kind", ["Phone", "Cellular call"])
def test_a_blank_type_beside_a_call_type_leaves_the_calls_direction(tmp_path, kind):
    book = Workbook()
    book.active.title = "Call Log"
    book.active.append(["From", "To", "Direction", "Type", "Call Type", "Date/Time"])
    book.active.append([SAM, "+15550002", "Incoming", "", kind, XL_ROW[4]])
    book.save(tmp_path / "c.xlsx")
    conn = _db()
    CellebriteExcelImporter(source_id="x").import_source(tmp_path / "c.xlsx", conn)
    assert conn.execute("SELECT direction FROM calls").fetchall() == [("incoming",)]


# ---------------------------------------------------------------- found by the ninth review


def test_words_that_run_over_two_texts_are_in_neither(tmp_path):
    """No quotation, by a model or a claim, may match words that run from one text into the next."""
    head, row = [*XL_HEAD, "Text"], [*XL_ROW[:3], "send the money", *XL_ROW[4:], "tomorrow"]
    conn = _excel(tmp_path, head, row)
    ((mid, body),) = conn.execute("SELECT id, body FROM messages").fetchall()
    for own in ("send the money", "tomorrow"):
        assert sentence_aligned(own, body)
        assert verify_record_quote(conn, mid, own)
    for over in ("send the money tomorrow", "send the money\ntomorrow", "money tomorrow"):
        assert not sentence_aligned(over, body)
        assert not verify_record_quote(conn, mid, over)


def test_an_axiom_further_time_no_value_decides_is_read_in_the_first_ones_order(tmp_path):
    rest = [h for h in AX_HIT if h[0] != AX_TS]
    first, further = (f"Message Date/Time - UTC+0{n}:00" for n in (0, 2))
    conn = _axiom(
        tmp_path,
        [*rest, (first, "02/13/2026 10:00:00 AM"), (further, "02/12/2026 12:00:00 PM")],
        [*rest, (first, "03/05/2026 10:00:00 AM"), (further, "03/07/2026 12:00:00 PM")],
    )
    assert _rows(conn)[1][3] is None


@pytest.mark.parametrize(
    ("lengths", "flagged"), [(("3 min", "5 min"), True), (("3 min", "3 min"), False)]
)
def test_two_lengths_that_cannot_be_read_are_listed(tmp_path, lengths, flagged):
    book = Workbook()
    book.active.title = "Call Log"
    book.active.append(["From", "To", "Direction", "Date/Time", "Duration", "Duration"])
    book.active.append([SAM, "+15550002", "Incoming", XL_ROW[4], *lengths])
    book.save(tmp_path / "c.xlsx")
    conn = _db()
    CellebriteExcelImporter(source_id="x").import_source(tmp_path / "c.xlsx", conn)
    assert conn.execute("SELECT duration_s FROM calls").fetchall() == [(None,)]
    assert ("field_written_twice" in _flags(_payload(conn))) is flagged


def test_one_text_wrapped_two_ways_on_a_pdf_page_is_one():
    fields = {"body": 0, "body#2": 1, "chat_id": 2, "chat_id#2": 3}
    cells = ["send the money\ntomorrow", "send the\nmoney tomorrow", "thread\n12", "thread 12"]
    page = Row("Chats!2", cells, fields, [], reflowed=True)
    assert _row_body(page) == ("send the money\ntomorrow", False)
    assert not written_twice(page, "Signal", [])
    sheet = Row("Chats!2", cells, fields, [])
    assert _row_body(sheet)[1] and written_twice(sheet, "Signal", [])


# ---------------------------------------------------------------- found by the tenth review


@pytest.mark.parametrize("second", ["N/A", "-", "3/18/2026 1:00:00 PM EST"])
def test_a_date_that_no_time_bears_out_still_disagrees(tmp_path, second):
    times = ["3/18/2026 1:00:00 PM(UTC+0)", second]
    assert _dated(tmp_path, ["Date", "Time", "Time"], ["3/15/2026", *times])[0][3] is None


@pytest.mark.parametrize("kind", ["Chats", "Call Log"])
@pytest.mark.parametrize(
    ("cell", "people"),
    [
        (f"{SAM} Sam Smith\nSmith Plumbing", 1),  # a name with a line break
        ("Sam Smith\nSmith Plumbing", 1),
        (f"{SAM} Sam\n+15550009 Bea", 2),
    ],
)
def test_a_name_with_a_line_break_in_one_cell_is_one_sender(tmp_path, kind, cell, people):
    book = Workbook()
    book.active.title = kind
    book.active.append(["From", "To", "Direction", "Date/Time", "Body"])
    book.active.append([cell, "+15550002", "Incoming", XL_ROW[4], "hello"])
    book.save(tmp_path / "c.xlsx")
    conn = _db()
    CellebriteExcelImporter(source_id="x").import_source(tmp_path / "c.xlsx", conn)
    table = "messages" if kind == "Chats" else "calls"
    want = "unknown" if (kind, people) == ("Chats", 2) else "incoming"
    assert conn.execute(f"SELECT direction FROM {table}").fetchall() == [(want,)]  # noqa: S608
    listed = "call_side_names_several" in _flags(_payload(conn))
    assert listed is ((kind, people) == ("Call Log", 2))  # and it stores the first


@pytest.mark.parametrize("second", ["hello", "bye"])
def test_the_tracer_expects_the_lines_the_page_prints_for_a_field_written_twice(tmp_path, second):
    path = _package(tmp_path / "t.ufdr", {"t": [FROM, TO, IN, BODY, field("Body", second), TIME]})
    conn, payload = _import(path)
    (page,) = coverage.summaries(conn)
    drawn = [x for x in page.attention if x.code != "format_unverified"]
    assert len(import_lines.lines(payload)) == len(drawn) == (second == "bye")


def test_the_tracer_expects_the_lines_the_page_prints_for_a_group_call(tmp_path):
    parties = many("Parties", [_p(A, False, "To"), _p(B, False, "To")])
    call = model("Call", field("Source", "Signal"), one("From", _p(ME, True)), parties,
                 field("Direction", "Outgoing"), TIME, id="k")  # fmt: skip
    conn, payload = _import(write_package(tmp_path / "c.ufdr", report_xml({"Call": [call]})))
    (page,) = coverage.summaries(conn)
    drawn = [x for x in page.attention if x.code != "format_unverified"]
    said = import_lines.lines(payload)
    assert len(said) == len(drawn) == 2
    assert not any("cannot read" in str(x) for x in said)
    (counted,) = [x for x in drawn if x.code == "calls_with_extra_parties_dropped"]
    assert check_totals._IMPORT_NOTES[counted.code] in counted.plain


# ---------------------------------------------------------------- found by the eleventh review


@pytest.mark.parametrize("sender", ["(owner)", ";"])
def test_an_axiom_sender_that_names_no_one_leaves_the_sender_id(tmp_path, sender):
    rest = [h for h in AX_HIT if h[0] not in ("Sender", "Direction")]
    conn = _axiom(tmp_path, [*rest, ("Sender", sender), ("Sender ID", SAM)])
    assert _rows(conn)[0][:2] == ("outgoing" if "owner" in sender else "unknown", SAM)


@pytest.mark.parametrize("turned", [False, True])
@pytest.mark.parametrize("side", ["From", "To"])
def test_the_owners_mark_on_either_writing_of_a_calls_party_counts(tmp_path, side, turned):
    other = {"From": "Caller", "To": "To"}[side]
    cells = [SAM, f"{SAM} Sam (owner)"]
    way = "Outgoing" if side == "From" else "Incoming"
    book = Workbook()
    book.active.title = "Call Log"
    book.active.append([side, other, "Direction", "Date/Time"])
    book.active.append([*(cells[::-1] if turned else cells), way, XL_ROW[4]])
    book.save(tmp_path / "c.xlsx")
    conn = _db()
    CellebriteExcelImporter(source_id="x").import_source(tmp_path / "c.xlsx", conn)
    ((device, name),) = conn.execute("SELECT device_id, display_name FROM accounts").fetchall()
    assert device is not None and name == "Sam"


@pytest.mark.parametrize(
    ("cells", "problem"),
    [
        (("03/04/2026 9:31 PM", "03/04/2026 21:31"), "ambiguous_day_month"),
        (("2026-03-05", "05-Mar-2026"), "date_only"),
        (("2026-03-05", "2026-03-06"), "written_twice"),
    ],
)
def test_two_times_not_known_to_differ_keep_their_own_reason(tmp_path, cells, problem):
    payload = _payload(_two_columns(tmp_path, ("Timestamp", "Date/Time"), cells))
    (table,) = [t for t in payload["tables"] if t.get("time_problems")]
    assert table["time_problems"] == {problem: 1}
    assert ("field_written_twice" in _flags(payload)) is (problem != "written_twice")


# ---------------------------------------------------------------- found by the fidelity thread

STAMP = "2026-03-05 21:31:00(UTC-5)"
AT = "2026-03-06T02:31:00Z"


@pytest.mark.parametrize(
    ("columns", "cells", "utc", "listed"),
    [
        # the day of the Timestamp, as it writes it or in another zone in use, or another day
        (["Date"], ["2026-03-05"], AT, False),
        (["Date"], [datetime(2026, 3, 5)], AT, False),
        (["Date"], ["2026-03-06"], AT, True),
        (["Date"], ["2026-03-09"], None, False),
        (["Date", "Date"], ["2026-03-05", "2026-03-05"], AT, False),
        (["Date", "Date"], ["2026-03-05", "2026-03-09"], None, False),
        # the same time split over two columns, with no offset of its own
        (["Date", "Time"], ["2026-03-05", "21:31:00"], AT, False),
        (["Date", "Time"], ["2026-03-06", "02:31:00"], AT, True),
        (["Date", "Time"], ["2026-03-07", "10:00:00"], None, False),
        (["Date", "Time"], ["", ""], AT, False),
        # the clock alone
        (["Time"], ["21:31:00"], AT, False),
        (["Time", "Time"], ["21:31:00", "21:32:10"], None, False),
        (["Time"], [STAMP], AT, False),
    ],
)
def test_a_date_or_a_time_column_beside_a_timestamp_is_read_with_it(
    tmp_path, columns, cells, utc, listed
):
    names = [f"Timestamp: {c}" for c in columns]
    conn = _excel(tmp_path, [*XL_HEAD[:4], "Timestamp", *names], [*XL_ROW[:4], STAMP, *cells])
    payload = _payload(conn)
    assert _rows(conn)[0][3] == utc
    assert ("field_written_twice" in _flags(payload)) is listed
    (table,) = [t for t in payload["tables"] if t["name"] == "Chats"]
    assert (table.get("time_problems") or {}) == ({} if utc else {"written_twice": 1})


def test_a_split_time_stands_where_the_timestamp_is_blank(tmp_path):
    head = [*XL_HEAD[:4], "Timestamp", "Timestamp: Date", "Timestamp: Time"]
    row = [*XL_ROW[:4], "", "2026-03-05", STAMP]
    assert _rows(_excel(tmp_path, head, row))[0][3] == AT


@pytest.mark.parametrize("zone", ["PST", "(Pacific Standard Time)"])
def test_a_zone_name_beside_an_offset_is_listed(tmp_path, zone):
    cells = (STAMP, f"2026-03-05 21:31:00 {zone}")
    conn = _two_columns(tmp_path, ("Timestamp", "Date/Time"), cells)
    assert _rows(conn)[0][3] == AT and "field_written_twice" in _flags(_payload(conn))


@pytest.mark.parametrize(
    ("head", "cells", "utc", "unread"),
    [
        # a chat's or a call's start may be another moment: the Date and Time stand, as before
        (["Start Time", "Timestamp: Date", "Timestamp: Time"],
         ["2026-03-01 01:00:00(UTC+0)", "2026-03-05", STAMP], AT, ["Start Time"]),
        (["Timestamp: Date", "Timestamp: Date", "Start Time"],
         ["3/1/2026", "3/2/2026", STAMP], AT, ["Timestamp: Date", "Timestamp: Date"]),
    ],
)  # fmt: skip
def test_a_time_column_that_may_be_another_moment_is_named_as_not_read(
    tmp_path, head, cells, utc, unread
):
    conn = _excel(tmp_path, [*XL_HEAD[:4], *head], [*XL_ROW[:4], *cells])
    assert _rows(conn)[0][3] == utc
    (page,) = coverage.summaries(conn)
    said = [i.plain for i in page.attention if i.code == "duplicate_column"]
    assert [x.split("column ")[1].split(" was not read")[0] for x in said] == unread
    assert not _flags(_payload(conn))


# ---------------------------------------------------------------- found by the twelfth review


@pytest.mark.parametrize(
    ("first", "second", "compared"),
    [
        ("Timestamp (Sent)", "Timestamp (Delivered)", False),
        ("Date/Time (Sent)", "Date/Time (Read)", False),
        ("Timestamp", "Timestamp (Delivered)", False),
        ("Timestamp (Delivery time)", "Timestamp (Read time)", False),
        ("Timestamp", "Timestamp (Device local)", True),
        ("Timestamp", "Timestamp (Eastern Standard Time)", True),
        ("Timestamp", "Timestamp (EST)", True),
        ("Timestamp", "Timestamp (America/New_York)", True),
        ("Timestamp (UTC)", "Timestamp (Local time)", True),
        ("Timestamp", "Timestamp (MM/dd/yyyy)", True),
    ],
)
def test_a_time_column_of_another_moment_is_not_the_time_written_twice(
    tmp_path, first, second, compared
):
    """'Timestamp (Delivered)' names another moment of the message than 'Timestamp (Sent)': the
    first is the time, as before, and the second is a column not read."""
    late = STAMP.replace("21:31:00", "21:31:07")
    conn = _two_columns(tmp_path, (first, second), (STAMP, late))
    assert _rows(conn)[0][3] == (None if compared else AT)
    (page,) = coverage.summaries(conn)
    (said,) = [i.plain for i in page.attention + page.info if i.code == "duplicate_column"]
    assert ("was compared" in said, "was not read" in said) == (compared, not compared)


def test_a_date_column_of_another_moment_is_not_half_of_the_time(tmp_path):
    head = [*XL_HEAD[:4], "Timestamp", "Timestamp: Date (Delivered)"]
    conn = _excel(tmp_path, head, [*XL_ROW[:4], STAMP, "2026-03-09"])
    assert _rows(conn)[0][3] == AT and not _flags(_payload(conn))


def test_an_axiom_time_of_another_moment_is_not_the_time_written_twice(tmp_path):
    hit = [(n, v) for n, v in AX_HIT if "Date/Time" not in n]
    times = [
        ("Message Date/Time - UTC+00:00 (yyyy-MM-dd)", "2026-03-06 02:31:00"),
        ("Message Date/Time - Delivered (yyyy-MM-dd)", "2026-03-06 02:31:07"),
    ]
    conn = _axiom(tmp_path, [*hit, *times])
    assert _rows(conn)[0][3] == AT and not _flags(_payload(conn))
    (page,) = coverage.summaries(conn)
    (said,) = [i.plain for i in page.attention + page.info if i.code == "duplicate_column"]
    assert "Delivered (yyyy-MM-dd) was not read: another column, " in said


@pytest.mark.parametrize(
    ("name", "stored"),
    [("Acme, Inc.", "Acme, Inc."), ("Reyes, M.", "Reyes, M."), ("Acme, S.A.", "Acme, S.A."),
     ("Acme, v2", "Acme")],
)  # fmt: skip
def test_a_name_with_a_comma_is_one_sender(tmp_path, name, stored):
    """What follows a comma in one cell may be the rest of the name: one sender, as before."""
    row = [f"{SAM} {name}" if h == "From" else v for h, v in zip(XL_HEAD, XL_ROW, strict=True)]
    conn = _excel(tmp_path, XL_HEAD, row)
    assert _rows(conn)[0][:2] == ("incoming", SAM)
    assert "sides_written_twice" not in _flags(_payload(conn))
    names = conn.execute(
        "SELECT display_name FROM accounts WHERE identifier = ?", (SAM,)
    ).fetchone()
    assert names == (stored,)
    # what may be another account is listed
    assert ("field_written_twice" in _flags(_payload(conn))) == (stored != name)


def test_a_comma_between_two_accounts_still_names_two_senders(tmp_path):
    for n, cell in enumerate(
        (f"{SAM}, {PEER_CELL}", "ana.r, ben_k", f"{SAM} Ana, {PEER_CELL} Ben")
    ):
        d = tmp_path / str(n)
        d.mkdir()
        row = [cell if h == "From" else v for h, v in zip(XL_HEAD, XL_ROW, strict=True)]
        conn = _excel(d, XL_HEAD, row)
        assert _rows(conn)[0][:2] == ("unknown", None)
        assert "sides_written_twice" in _flags(_payload(conn))


# ---------------------------------------------------------------- found by the thirteenth review


@pytest.mark.parametrize(
    ("head", "cells", "utc", "raw", "listed"),
    [
        # the local evening of a UTC time that is past midnight
        (("Timestamp", "Timestamp: Time"), ("2026-03-06 02:31:00(UTC+0)", "21:31:00"),
         AT, "2026-03-06 02:31:00(UTC+0)", True),
        (("Timestamp", "Timestamp: Time (UTC-5)"), ("2026-03-06 02:31:00(UTC+0)", "21:31:00"),
         AT, "2026-03-06 02:31:00(UTC+0)", False),
        # the finer of the two, each cell as written
        (("Timestamp (UTC-5)", "Timestamp: Time (UTC-5)"), ("2026-03-05 21:31", "21:31:27"),
         "2026-03-06T02:31:27Z", "2026-03-05 21:31 | 21:31:27", False),
        # no zone shows the one as the other
        (("Timestamp", "Timestamp: Time"), ("2026-03-06 02:31:00(UTC+0)", "21:33:00"),
         None, "2026-03-06 02:31:00(UTC+0) | 21:33:00", False),
    ],
)  # fmt: skip
def test_a_time_of_day_beside_a_timestamp_may_stand_on_the_next_day(
    tmp_path, head, cells, utc, raw, listed
):
    conn = _two_columns(tmp_path, head, cells)
    assert _rows(conn)[0][3:] == (utc, raw)
    assert ("field_written_twice" in _flags(_payload(conn))) == listed


@pytest.mark.parametrize(
    ("cell", "stored"),
    [
        ("Bob Reyes, Dr. Smith", ["Bob Reyes", "Dr. Smith"]),
        ("+15550002 Bob, bea.k", ["+15550002", "bea.k"]),
        ("+15550002 Bob, Dr. Smith", ["+15550002", "Dr. Smith"]),
        ("+15550002 Acme, Inc.; +15550003 Bea", ["+15550002", "+15550003"]),
        ("+15550002 Acme, Inc., bea.k", ["+15550002", "bea.k"]),
        ("+15550002 Acme, Inc. (owner)", ["+15550002"]),
    ],
)
def test_receivers_in_one_cell(tmp_path, cell, stored):
    row = [cell if h == "To" else v for h, v in zip(XL_HEAD, XL_ROW, strict=True)]
    assert _receivers(_excel(tmp_path, XL_HEAD, row)) == stored


def _accounts(conn: sqlite3.Connection) -> list[tuple]:
    sql = "SELECT identifier, display_name, device_id IS NOT NULL FROM accounts ORDER BY identifier"
    return conn.execute(sql).fetchall()


def test_a_member_only_a_further_from_names_stays_in_the_case(tmp_path):
    head = ["From", "Sender", "Participants", "Body", "Timestamp"]
    row = ["Alice", "+15550001", "+15550001 Alice (owner)\n+15550002 Bob", "hello", STAMP]
    conn = _excel(tmp_path, head, row)
    assert {ident for ident, _name, _owner in _accounts(conn)} == {
        "+15550001",
        "+15550002",
        "Alice",
    }
    assert _receivers(conn) == []  # whether Alice is +15550001 is not known: no side
    assert "sides_written_twice" in _flags(_payload(conn))


def test_a_member_written_another_way_in_the_from_keeps_its_number_and_name(tmp_path):
    """Review of 10e460b9: the member was in no account, so no one could link it."""
    head = ["From", "Participants", "Body", "Timestamp"]
    members = "+19195550101 Sam Reyes\n+19195550100 Owner (owner)"
    conn = _excel(tmp_path, head, ["(919) 555-0101", members, "hello", STAMP])
    assert {(ident, name) for ident, name, _owner in _accounts(conn)} == {
        ("+19195550100", "Owner"),
        ("+19195550101", "Sam Reyes"),
        ("(919) 555-0101", "(919) 555-0101"),
    }
    assert _receivers(conn) == ["+19195550100"]


def test_a_second_person_in_one_from_cell_is_still_the_chats_member(tmp_path):
    """Only the first is stored as the sender, so the owner still received the message."""
    head = ["From", "Participants", "Body", "Timestamp", "Direction"]
    row = ["+19195550101\nOwner (owner)", "Owner (owner)\n+19195550103", "hi", STAMP, "Incoming"]
    conn = _excel(tmp_path, head, row)
    assert sorted(_receivers(conn)) == ["+19195550103", "Owner"]


def test_a_text_stays_in_its_senders_conversation_beside_a_further_partys_name(tmp_path):
    """Review of ffc42fde: it was filed in the conversation of the person beside its sender."""
    head = ["From", "Phone Number", "Parties", "Body", "Timestamp", "Direction"]
    a, b = "+19195550101", "+19195550102"
    rows = [[a, None, b, "one", STAMP, way] for way in ("Incoming", None)]
    conn = _sheet(tmp_path, "SMS Messages", head, *rows, [a, None, None, "two", STAMP, "Incoming"])
    assert len(conn.execute("SELECT DISTINCT thread_id FROM messages").fetchall()) == 1


def test_no_quotation_takes_in_the_bar_between_two_texts(tmp_path):
    head = [*XL_HEAD, "Text"]
    conn = _excel(
        tmp_path, head, ["1", SAM, "+15550002", "send the money", STAMP, "Incoming", "tomorrow"]
    )
    ((mid, body),) = conn.execute("SELECT id, body FROM messages").fetchall()
    assert body == "send the money\n‖\ntomorrow"
    for quote in ("send the money", "the money", "tomorrow"):
        assert verify_record_quote(conn, mid, quote)
    for quote in (body, "money\n‖\ntomorrow", "money\n‖", "‖\ntomorrow", "money\n"):
        assert not verify_record_quote(conn, mid, quote)


def test_a_further_time_column_is_read_in_the_date_format_its_name_states(tmp_path):
    head = [*XL_HEAD[:4], "Timestamp (MM/DD/YYYY)", "Timestamp (DD/MM/YYYY)"]
    conn = _excel(
        tmp_path, head,
        [*XL_ROW[:4], "03/13/2026 10:00:00(UTC+0)", ""],
        [*XL_ROW[:4], "03/05/2026 10:00:00(UTC+0)", "05/03/2026 10:00:00(UTC+0)"],
    )  # fmt: skip
    assert [r[3] for r in _rows(conn)] == ["2026-03-13T10:00:00Z", "2026-03-05T10:00:00Z"]
    assert not _flags(_payload(conn))


def test_a_receiver_a_further_to_column_repeats_by_name_is_one(tmp_path):
    head = ["From", "To", "To", "Body", "Timestamp"]
    sent = ["+15550001 Alice", "+15550002 Bob", "Bob", "hello", STAMP]
    back = ["+15550002 Bob", "+15550001 Alice", "", "hi", STAMP]
    conn = _excel(tmp_path, head, sent, back)
    assert _receivers(conn) == ["+15550001", "+15550002"]
    assert conn.execute("SELECT count(DISTINCT thread_id) FROM messages").fetchone() == (1,)
    assert "field_written_twice" in _flags(_payload(conn))
    # which of the two is the owner is not known: both stay
    (tmp_path / "o").mkdir()
    conn = _excel(tmp_path / "o", head, [*sent[:2], "Bob (owner)", *sent[3:]])
    assert len(_receivers(conn)) == 2


# ---------------------------------------------------------------- found by the second PR review


@pytest.mark.parametrize(
    ("whole", "clock"),
    [
        ("0001-01-01 00:00:00(UTC+0)", "00:00:00"),
        ("0001-01-01 00:00:00(UTC+0)", "23:00:00"),
        ("9999-12-31 23:59:59(UTC+0)", "23:59:59"),
    ],
)
def test_a_placeholder_date_beside_a_time_of_day_stops_nothing(tmp_path, whole, clock):
    assert len(_rows(_two_columns(tmp_path, ("Timestamp", "Timestamp: Time"), (whole, clock)))) == 1


@pytest.mark.parametrize(
    ("edge", "zone"), [("0001-01-01 00:00:00", "UTC+3"), ("9999-12-31 23:59:59", "UTC-3")]
)
def test_a_placeholder_time_no_utc_time_can_hold_is_kept_as_written(tmp_path, edge, zone):
    conn = _two_columns(tmp_path, ("Timestamp (UTC+0)", f"Timestamp ({zone})"), (edge, edge))
    assert _rows(conn)[0][4].startswith(edge)
    (tmp_path / "one").mkdir()
    conn = _excel(tmp_path / "one", XL_HEAD, [*XL_ROW[:4], f"{edge}({zone})", *XL_ROW[5:]])
    assert _rows(conn)[0][3:] == (None, f"{edge}({zone})")
    (tmp_path / "ax").mkdir()
    rest = [h for h in AX_HIT if h[0] != AX_TS]
    sign = zone[3]
    conn = _axiom(tmp_path / "ax", [*rest, (f"Message Date/Time - UTC{sign}03:00", edge)])
    assert _rows(conn)[0][3:] == (None, edge)


def test_no_claim_quotes_the_bar_between_two_texts(tmp_path):
    head, row = [*XL_HEAD, "Text"], [*XL_ROW[:3], "send the money", *XL_ROW[4:], "tomorrow"]
    conn = _excel(tmp_path, head, row)
    ((body,),) = conn.execute("SELECT body FROM messages").fetchall()
    assert holds_quote("send the  money", body)
    assert holds_quote("tomorrow", body)
    assert not holds_quote("send the money | tomorrow", body)
    assert not sentence_aligned("send the money | tomorrow", body)
    assert sentence_aligned("yes | no", "yes | no")  # a message that writes a bar itself
    # a whole sentence of either text, not words from inside a longer one
    two = "bring the money now\n‖\nsee you at 5. ok"
    assert sentence_aligned("bring the money now", two)
    assert sentence_aligned("see you at 5", two)
    assert not sentence_aligned("bring the money", two)
    # one text that writes a line with only a bar is split too: words across it match nothing
    assert not holds_quote("a | b", "a\n‖\nb")


def test_the_first_time_column_too_is_read_in_the_date_format_its_name_states(tmp_path):
    head = [*XL_HEAD[:4], "Timestamp (DD/MM/YYYY)", "Timestamp (MM/DD/YYYY)"]
    row = [*XL_ROW[:4], "05/03/2026 10:00:00(UTC+0)", "03/05/2026 10:00:00(UTC+0)"]
    conn = _excel(tmp_path, head, row)
    assert _rows(conn)[0][3] == "2026-03-05T10:00:00Z"
    assert not _flags(_payload(conn))
    # and the first alone, whatever the other tables of the report show
    (tmp_path / "one").mkdir()
    conn = _excel(tmp_path / "one", head[:5], row[:5])
    assert _rows(conn)[0][3] == "2026-03-05T10:00:00Z"


@pytest.mark.parametrize("turned", [False, True])
def test_a_name_broken_over_two_lines_is_the_one_another_column_writes_whole(tmp_path, turned):
    two = ["Maria\nReyes", "Maria Reyes"]
    cells = two[::-1] if turned else two
    conn = _excel(
        tmp_path,
        ["From", "Sender", "To", "Body", "Timestamp", "Direction"],
        [*cells, "+15550002", "hello", STAMP, "Incoming"],
        [*[f"+15550001 {c}" for c in cells[:1]], cells[1], "+15550002", "hi", STAMP, "Incoming"],
    )
    assert [r[0] for r in _rows(conn)] == ["incoming", "incoming"]
    assert {name for _i, name in _senders(conn)} == {"Maria Reyes"}
    # two names of which neither writes the other's lines are two people still
    (tmp_path / "o").mkdir()
    conn = _excel(tmp_path / "o", ["From", "Sender", *XL_HEAD[2:]],
                  ["Maria\nReyes", "Maria Lopez", *XL_ROW[2:]])  # fmt: skip
    assert _rows(conn)[0][0] == "unknown"


def test_an_axiom_quoted_copy_names_its_author_as_the_message_does(tmp_path):
    rest = [h for h in AX_HIT if h[0] not in ("Sender", "Recipient")]
    sides = [("Sender", "Maria Reyes"), ("Recipient", "+15550002 Bob"), ("Recipient", "Bob")]
    quoted = [("Quoted Message", "bye"), ("Quoted Message Sender", "Maria Reyes")]
    conn = _axiom(tmp_path, [*rest, *sides, *quoted])
    said = "SELECT count(DISTINCT sender_account_id), count(*) FROM messages"
    assert conn.execute(said).fetchone() == (1, 2)
    assert conn.execute("SELECT count(*) FROM threads").fetchone() == (1,)


# ---------------------------------------------------------------- found by the third PR review


def test_a_caller_named_first_and_then_with_a_number_is_stored_by_the_number(tmp_path):
    froms = [
        one("From", _party(field("Name", "Sam"))),
        one("From", _party(field("Identifier", A), field("Name", "Sam"))),
    ]
    call = model("Call", field("Source", "Signal"), *froms, TO, IN, TIME, id="k")
    path = write_package(tmp_path / "c.ufdr", report_xml({"Call": [call]}))
    conn, _p_ = _import(path)
    sql = "SELECT direction, a.identifier FROM calls c JOIN accounts a ON a.id = c.from_account_id"
    assert conn.execute(sql).fetchall() == [("incoming", A)]
    (expected,) = _plain_expectations(path, tmp_path / "plain").values()
    assert expected["party"]["caller"] == A
    assert ufdr_check.run(path).shareable["differences"] == 0


@pytest.mark.parametrize("further", [False, True])
def test_a_date_format_its_own_values_contradict_places_no_unclear_date(tmp_path, further):
    name = "Timestamp (DD/MM/YYYY)"
    head = [*XL_HEAD[:4], *(["Timestamp"] if further else []), name]
    first = [""] if further else []
    days = ("3/25/2026", "3/28/2026", "3/5/2026")
    conn = _excel(tmp_path, head, *([*XL_ROW[:4], *first, f"{d} 21:31(UTC+0)"] for d in days))
    assert [r[3] for r in _rows(conn)] == ["2026-03-25T21:31:00Z", "2026-03-28T21:31:00Z", None]


def test_an_exhibit_is_matched_in_one_text_of_a_record_that_writes_two(tmp_path):
    first, second = "bring the money tonight", "dont bring it to the dock"
    conn = _excel(tmp_path, [*XL_HEAD, "Text"], [*XL_ROW[:3], first, *XL_ROW[4:], second])
    index = Index.from_db(conn)
    ((body,),) = conn.execute("SELECT body FROM messages").fetchall()
    for excerpt, method in ((first, "exact"), (second, "exact"), (second.upper(), "tolerant")):
        out = find(excerpt, index)
        (m,) = out.found
        assert (out.total, m.method.value) == (1, method)
        ((a, b),) = m.spans
        assert body[a:b].casefold() == excerpt.casefold()
        assert around(body, m.spans) == ("", "")  # the whole of that text
        assert verify(excerpt, body, m)
    assert not find("bring the money ... to the dock", index).found
    assert not find("tonight dont bring it", index).found
    # a time printed after the words counts at the end of their own text
    assert find(f"{first} 8:03 PM", index).total == 1
    ex = add_exhibit(conn, "Exhibit 1", first, ExcerptSplit.LINE, "expert:dana")
    ((x, m),) = [(x, m) for x in load_excerpts(conn, ex.id) for m in load_matches(conn, x.id)]
    notes = " ".join(match_notes(x, m, body))
    assert "This record holds two texts" in notes
    assert "quotes only part of this message" not in notes


# ---------------------------------------------------------------- found by the fourth PR review

SAM_ALONE, BEA = _party(field("Name", "Sam")), _p(B, False)
CALLEES = {
    # of a side written in two fields the last is the call's, as before
    "a name, then an identifier": ([one("To", SAM_ALONE), one("To", BEA)], B, {"Sam", B}),
    "an identifier, then a name": ([one("To", BEA), one("To", SAM_ALONE)], "Sam", {"Sam", B}),
    "two identifiers": ([one("To", _p(A, False)), one("To", BEA)], B, {A, B}),
    "two lists": ([many("To", [BEA]), many("To", [_p(A, False), BEA])], A, {A, B}),
    "a list, then a party": ([many("To", [_p(A, False), BEA]), one("To", BEA)], A, {A, B}),
    "one list": ([many("To", [_p(A, False), BEA])], A, {A, B}),
    "a group call": ([many("Parties", [_p(A, False, "To"), _p(B, False, "To")])], A, {A, B}),
    "one identifier twice": ([one("To", BEA), one("To", BEA)], B, {B}),
    "a name, then that name with an identifier": (
        [one("To", SAM_ALONE), one("To", _party(field("Identifier", A), field("Name", "Sam")))],
        A,
        {A},
    ),
}


@pytest.mark.parametrize("name", CALLEES)
def test_a_call_to_more_than_one_person_stores_the_first_and_lists_everyone(tmp_path, name):
    """The list holds "no contact" open for the others, whom the call names too."""
    to, callee, known = CALLEES[name]
    caller, out = one("From", _p(ME, True)), field("Direction", "Outgoing")
    call = model("Call", field("Source", "Signal"), caller, *to, out, TIME, id="k")
    path = write_package(tmp_path / "c.ufdr", report_xml({"Call": [call]}))
    conn, payload = _import(path)
    sql = (
        "SELECT direction, f.identifier, COALESCE(t.identifier, t.display_name) FROM calls c"
        " LEFT JOIN accounts f ON f.id = c.from_account_id"
        " LEFT JOIN accounts t ON t.id = c.to_account_id"
    )
    assert conn.execute(sql).fetchall() == [("outgoing", ME, callee)]
    accounts = {i for (i,) in conn.execute("SELECT identifier FROM accounts")}
    assert accounts == {ME, *known}
    several = len(known) > 1
    assert set(_flags(payload)) == ({"call_side_names_several"} if several else set())
    assert payload["counts"].get("calls_with_extra_parties_dropped", 0) == int(several)
    ((cid,),) = conn.execute("SELECT id FROM calls").fetchall()
    ids = dict(conn.execute("SELECT COALESCE(identifier, display_name), id FROM accounts"))
    everyone = {"callers": [ids.pop(ME)], "callees": sorted(ids.values())}
    listed = _several(conn, payload) or None
    assert listed == ({cid: everyone} if several else None)
    (expected,) = _plain_expectations(path, tmp_path / "plain").values()
    assert expected["party"] == {"caller": ME, "callee": callee}
    assert expected["direction"] == "outgoing"
    assert ufdr_check.run(path).shareable["differences"] == 0


@pytest.mark.parametrize("turned", [False, True])
def test_the_report_names_everyone_beside_a_cited_group_call(tmp_path, turned):
    """The call shows the first caller only: a claim that rests on it shows both, as the tracer
    reads them from the import's list."""
    two = [_p(A, False, "From"), _p(B, False, "From")]
    said = many("Parties", [*(two[::-1] if turned else two), _p(ME, True, "To")])
    plain = many("Parties", [_p(A, False, "From"), _p(ME, True, "To")])
    calls = [
        model("Call", field("Source", "Signal"), x, IN, TIME, id=f"k{n}")
        for n, x in enumerate((said, plain))
    ]
    path = write_package(tmp_path / "c.ufdr", report_xml({"Call": calls}))
    on_disk = sqlite3.connect(tmp_path / "case.db")
    _import(path)[0].backup(on_disk)
    group, one_ = [r for (r,) in on_disk.execute("SELECT id FROM calls ORDER BY locator")]
    item = EvidenceItem.model_construct(record_id=group, assumption_id="none", quote="call")
    note = item_note(on_disk, item)
    spans = ", ".join(f'<span class="q">{x}</span>' for x in (B, ME, A))
    assert note.endswith(f"The callers and callees read on it, in no order: {spans}.")
    note = re.sub("<[^>]+>", "", note)
    assert item_note(on_disk, item.model_copy(update={"record_id": one_})) == ""
    traced = SimpleNamespace(facts=TracerFacts(tmp_path / "case.db", {}))
    for cid, want in ((group, note), (one_, "")):
        assert PageReader.group_call(traced, traced.facts.recs[cid]) == want


@pytest.mark.parametrize("way", ["Incoming", "Missed", "Outgoing", None])
def test_a_call_two_people_are_named_as_placing(tmp_path, way):
    """A group call a tool lists with two callers keeps its direction and stores the first, as
    before; one the phone's owner placed cannot have two callers, so it has no side."""
    said = [_p(A, False, "From"), _p(B, False, "From"), _p(ME, True, "To")]
    parts = [many("Parties", said), *([field("Direction", way)] if way else []), TIME]
    call = model("Call", field("Source", "Signal"), *parts, id="k")
    path = write_package(tmp_path / "c.ufdr", report_xml({"Call": [call]}))
    conn, payload = _import(path)
    sql = "SELECT direction, f.identifier, t.identifier FROM calls LEFT JOIN accounts f"
    sql += " ON f.id = from_account_id LEFT JOIN accounts t ON t.id = to_account_id"
    none = way == "Outgoing"
    direction = "unknown" if none or way is None else way.lower()
    assert conn.execute(sql).fetchall() == [(direction, None, None) if none else (direction, A, ME)]
    assert set(_flags(payload)) == {"call_sides_disagree" if none else "call_side_names_several"}
    ids = dict(conn.execute("SELECT identifier, id FROM accounts"))
    listed = _several(conn, payload) or None
    assert listed == (
        None if none else {conn.execute("SELECT id FROM calls").fetchone()[0]:
                           {"callers": sorted((ids[A], ids[B])), "callees": [ids[ME]]}}
    )  # fmt: skip
    (expected,) = _plain_expectations(path, tmp_path / "plain").values()
    assert expected["party"] == {"caller": None if none else A, "callee": None if none else ME}
    assert expected["direction"] == direction
    assert ufdr_check.run(path).shareable["differences"] == 0


def test_an_incoming_call_with_two_others_and_no_role_stores_the_first(tmp_path):
    parties = many("Parties", [_p(A, False), _p(ME, True), _p(B, False)])
    call = model("Call", field("Source", "Signal"), parties, IN, TIME, id="k")
    path = write_package(tmp_path / "c.ufdr", report_xml({"Call": [call]}))
    conn, _payload_ = _import(path)
    sql = "SELECT direction, f.identifier, a.identifier FROM calls JOIN accounts a"
    sql += " ON a.id = to_account_id JOIN accounts f ON f.id = from_account_id"
    assert conn.execute(sql).fetchall() == [("incoming", A, ME)]
    (expected,) = _plain_expectations(path, tmp_path / "plain").values()
    assert expected["party"] == {"caller": A, "callee": ME}
    assert ufdr_check.run(path).shareable["differences"] == 0


@pytest.mark.parametrize(
    ("lengths", "kept"),
    [
        (("00:01:00", "00:01:15"), {"answered": ["call:u1:Call[1]"], "open": []}),
        (("0", "65"), {"answered": [], "open": ["call:u1:Call[1]"]}),
        (("65", "65"), None),
    ],
)
def test_a_call_with_two_lengths_says_whether_both_are_above_none(tmp_path, lengths, kept):
    call = model("Call", *CALL, TIME, *(field("Duration", v) for v in lengths), id="k")
    path = write_package(tmp_path / "c.ufdr", report_xml({"Call": [call]}))
    conn, payload = _import(path)
    ((cid,),) = conn.execute("SELECT id FROM calls").fetchall()
    want = kept and {k: [cid for _ in v] for k, v in kept.items()}
    assert payload.get("calls_with_two_lengths") == want


@pytest.mark.parametrize(
    ("sender_id", "listed"), [(SAM, True), (f"{SAM} Sam Smith", False), ("Sam Smith", False)]
)
def test_an_axiom_sender_id_that_does_not_name_the_sender_lists_the_record(
    tmp_path, sender_id, listed
):
    rest = [h for h in AX_HIT if h[0] != "Sender"]
    conn = _axiom(tmp_path, [("Sender", "Sam Smith"), ("Sender ID", sender_id), *rest])
    assert [name for _ident, name in _senders(conn)] == ["Sam Smith"]
    assert ("field_written_twice" in _flags(_payload(conn))) == listed


@pytest.mark.parametrize(
    ("body", "spans", "partial"),
    [
        ("bring the money", ((0, 15),), False),
        ("bring the money", ((0, 5),), True),
        ("bring the money", ((0, 5), (10, 15)), True),
        ("bring ... money", ((0, 5), (10, 15)), False),
        ("bring the money\n‖\nsee you at 5", ((0, 15),), False),
        ("see you at 5\n‖\nbring the money", ((15, 30),), False),
        ("see you at 5\n‖\nbring the money", ((15, 20),), True),
        ("bring it\n‖\nBring it", ((0, 8), (11, 19)), False),  # the words found in both
        ("bring it\n‖\nBring it now", ((0, 8), (11, 19)), False),  # the whole of the first
        ("bring it on\n‖\nBring it now", ((0, 8), (14, 22)), True),
    ],
)
def test_a_quote_of_one_whole_text_of_two_is_not_part_of_a_message(body, spans, partial):
    line = Line("msg:1", "u1", "x", "Sam", None, "incoming", "", "", None, body, "observed")
    row = SelectionRow("picked", line, spans=spans)
    assert row.partial is partial
    assert row.two_texts is (TEXTS_APART in body)


def test_the_report_and_the_page_say_when_a_cited_record_holds_two_texts(tmp_path):
    conn = _excel(tmp_path, [*XL_HEAD, "Text"], [*XL_ROW, "bye"], [*XL_ROW, "hello"])
    two, one_ = [r for (r,) in conn.execute("SELECT id FROM messages ORDER BY locator")]
    item = EvidenceItem.model_construct(record_id=two, assumption_id="none", quote="hello")
    assert "holds two different texts" in item_note(conn, item)
    assert item_note(conn, item.model_copy(update={"record_id": one_})) == ""


@pytest.mark.parametrize("further", [False, True])
def test_an_axiom_date_format_its_own_values_contradict_places_no_unclear_date(tmp_path, further):
    """One day in the 13th "month" shows the name is wrong of this field: 3/5/2026 is then a day
    in March or in May."""
    name = "Message Date/Time - UTC+00:00 (d/M/yyyy)"
    rest = [h for h in AX_HIT if h[0] != AX_TS]
    first = [(AX_TS, "")] if further else []
    days = ("3/25/2026", "28/3/2026", "3/5/2026")
    conn = _axiom(tmp_path, *([*rest, *first, (name, f"{d} 9:31:00 PM")] for d in days))
    got = {r[4]: r[3] for r in _rows(conn)}
    assert got == {
        "3/25/2026 9:31:00 PM": "2026-03-25T21:31:00Z",
        "28/3/2026 9:31:00 PM": "2026-03-28T21:31:00Z",
        "3/5/2026 9:31:00 PM": None,
    }
    assert _payload(conn)["counts"]["values_contradicting_field_date_format"] == 1


# ---------------------------------------------------------------- found by the fifth PR review

AX_CALL_TS = "Call Date/Time - UTC+00:00 (M/d/yyyy)"
OTHER, THIRD = "+15550002", "+15550009"


def _axiom_calls(tmp_path: Path, *sides: tuple[str, str]) -> sqlite3.Connection:
    hit = [*sides, (AX_CALL_TS, "3/6/2026 2:31:00 AM"), ("Direction", "Outgoing")]
    path = write_xml(tmp_path / "a.xml", axiom_report_xml([("Android Call Logs", [hit])]))
    conn = _db()
    AxiomImporter(source_id="ax1").import_source(path, conn)
    return conn


def _idents(conn: sqlite3.Connection) -> set[str]:
    return {i for (i,) in conn.execute("SELECT identifier FROM accounts") if i}


@pytest.mark.parametrize(
    "names", [("Callee", "To"), ("Partner", "Phone Number"), ("Partners", "Number")]
)
@pytest.mark.parametrize("second", [OTHER, THIRD])
def test_an_axiom_calls_other_party_is_read_under_every_name(tmp_path, names, second):
    first, further = names
    conn = _axiom_calls(tmp_path, (first, OTHER), (further, second))
    ((callee,),) = conn.execute(
        "SELECT a.identifier FROM calls LEFT JOIN accounts a ON a.id = to_account_id"
    ).fetchall()
    same = second == OTHER
    assert callee == OTHER
    assert _idents(conn) == {OTHER, second}
    assert ("call_side_names_several" in _flags(_payload(conn))) is not same
    (table,) = _payload(conn)["tables"]
    (listed,) = [d for d in table["duplicate_columns"] if d["column"] == further]
    assert (listed["used"], listed["read_for"]) == (first, "compare")


@pytest.mark.parametrize("second", [OTHER, THIRD])
def test_an_axiom_receiver_is_read_under_every_name(tmp_path, second):
    conn = _axiom(tmp_path, [*AX_HIT, ("To", second)])
    assert _receivers(conn) == sorted({OTHER, second})
    assert set(_flags(_payload(conn))) == (set() if second == OTHER else {"field_written_twice"})


def test_an_axiom_field_filled_under_a_name_not_read_is_named_on_the_page(tmp_path):
    conn = _axiom(tmp_path, [*AX_HIT, ("Chat ID", "c1"), ("Thread ID", "77")])
    (table,) = _payload(conn)["tables"]
    said = {d["column"]: (d["used"], d.get("read_for")) for d in table["duplicate_columns"]}
    assert said == {"Thread ID": ("Chat ID", None)}


@pytest.mark.parametrize("sender_id", [None, SAM])
def test_an_axiom_sender_named_first_and_then_with_a_number_is_stored_by_the_number(
    tmp_path, sender_id
):
    rest = [h for h in AX_HIT if h[0] != "Sender"]
    further = [("Sender ID", sender_id)] if sender_id else []
    conn = _axiom(tmp_path, [("Sender", "Sam"), ("From", f"{SAM} Sam"), *further, *rest])
    assert _senders(conn) == [(SAM, "Sam")]


@pytest.mark.parametrize("further", ["To", "Recipients"])
def test_a_second_excel_receiver_is_read_under_every_name(tmp_path, further):
    conn = _excel(tmp_path, [*XL_HEAD, further], [*XL_ROW, THIRD])
    assert _receivers(conn) == [OTHER, THIRD]
    assert set(_flags(_payload(conn))) == {"field_written_twice"}


def _sheet(tmp_path: Path, title: str, head: list[str], *rows: list[str]) -> sqlite3.Connection:
    wb = Workbook()
    wb.active.title = title
    for row in (head, *rows):
        wb.active.append(row)
    wb.save(tmp_path / "s.xlsx")
    conn = _db()
    CellebriteExcelImporter(source_id="x1").import_source(tmp_path / "s.xlsx", conn)
    return conn


@pytest.mark.parametrize("second", [OTHER, f"{OTHER} Bob", THIRD])
@pytest.mark.parametrize("way", ["Outgoing", "Incoming"])
def test_a_second_parties_column_of_a_call_is_read(tmp_path, second, way):
    head = ["Parties", "Party", "Timestamp", "Direction"]
    conn = _sheet(tmp_path, "Call Log", head, [OTHER, second, XL_ROW[4], way])
    side = "to_account_id" if way == "Outgoing" else "from_account_id"
    ((party,),) = conn.execute(
        f"SELECT a.identifier FROM calls LEFT JOIN accounts a ON a.id = {side}"  # noqa: S608
    ).fetchall()
    several = second == THIRD
    assert party == OTHER
    assert _idents(conn) == ({OTHER, THIRD} if several else {OTHER})
    assert ("call_side_names_several" in _flags(_payload(conn))) is several


@pytest.mark.parametrize("line", ["|", "||", "-"])
def test_a_text_with_a_line_of_its_own_bar_is_one_text(tmp_path, line):
    conn = _excel(tmp_path, XL_HEAD, [*XL_ROW[:3], f"left\n{line}\nright", *XL_ROW[4:]])
    ((mid, body),) = conn.execute("SELECT id, body FROM messages").fetchall()
    item = EvidenceItem.model_construct(record_id=mid, assumption_id="none", quote="left")
    assert item_note(conn, item) == ""
    assert holds_quote(f"left {line} right", body)


# ---------------------------------------------------------------- found by the sixth PR review


def test_two_lines_of_one_cell_that_each_state_a_role_are_two_people(tmp_path):
    cell = "To: Bob Smith\nTo: Carol Jones"
    head = ["Parties", "Timestamp", "Direction"]
    conn = _sheet(tmp_path, "Call Log", head, [cell, XL_ROW[4], "Outgoing"])
    sql = "SELECT display_name FROM calls JOIN accounts a ON a.id = to_account_id"
    assert conn.execute(sql).fetchall() == [("Bob Smith",)]
    names = {n for (n,) in conn.execute("SELECT display_name FROM accounts")}
    assert names == {"Bob Smith", "Carol Jones"}
    assert set(_flags(_payload(conn))) == {"call_side_names_several"}


def test_an_axiom_quoted_copy_shares_the_thread_beside_a_member_named_twice(tmp_path):
    rest = [h for h in AX_HIT if h[0] not in ("Sender", "Recipient")]
    members = [("Partner", OTHER), ("Participants", f"{OTHER}\n{SAM}")]
    quoted = [("Quoted Message", "bye"), ("Quoted Message Sender", "Jo Lee")]
    conn = _axiom(tmp_path, [("Sender", "Jo Lee"), *members, *rest, *quoted])
    assert conn.execute("SELECT count(DISTINCT sender_account_id) FROM messages").fetchone() == (1,)
    assert conn.execute("SELECT count(*) FROM threads").fetchone() == (1,)


@pytest.mark.parametrize("name", ["Text", "To", "From"])
def test_an_undated_axiom_hit_filled_under_another_name_is_kept(tmp_path, name):
    value = "bye" if name == "Text" else THIRD
    conn = _axiom(tmp_path, [*AX_HIT, (name, "")], [(name, value)])
    assert conn.execute("SELECT count(*) FROM messages").fetchone() == (2,)
    (table,) = _payload(conn)["tables"]
    assert not table["rows_skipped"]


@pytest.mark.parametrize("turned", [False, True])
def test_a_whole_text_is_preferred_to_the_start_of_the_other(tmp_path, turned):
    whole, longer = "need 2 more by friday", "need 2 more by friday or else"
    first, second = (whole, longer) if turned else (longer, whole)
    conn = _excel(tmp_path, [*XL_HEAD, "Text"], [*XL_ROW[:3], first, *XL_ROW[4:], second])
    ((body,),) = conn.execute("SELECT body FROM messages").fetchall()
    index = Index.from_db(conn)
    for out in (find(whole, index), find_every(whole, index)):
        (m,) = out.found
        assert around(body, m.spans) == ("", "")


# -------------------------------------------------------------- found by the seventh PR review


@pytest.mark.parametrize("edge", ["0001-01-01T00:00:00.000+03:00", "9999-12-31T23:59:59.000-05:00"])
@pytest.mark.parametrize("alone", [False, True])
def test_a_time_past_the_calendars_edge_does_not_stop_the_check(tmp_path, edge, alone):
    """A tool may write such a placeholder for "no time"; in UTC it is in no year."""
    times = [] if alone else [field("TimeStamp", "2026-03-05T21:31:00.000-05:00")]
    sms = model(
        "SMS", field("Source", "SMS"), field("Body", "hello"), *times,
        field("DateTime" if times else "TimeStamp", edge), id="s1",
    )  # fmt: skip
    path = write_package(tmp_path / "p.ufdr", report_xml({"SMS": [sms]}))
    conn, _payload_ = _import(path)
    assert conn.execute("SELECT count(*) FROM messages").fetchone() == (1,)
    assert ufdr_check.run(path).shareable["differences"] == 0


# ------------------------------------------------------------- found by the eighth PR review


def test_a_date_format_in_a_time_columns_name_is_not_called_a_zone(tmp_path):
    head = [*XL_HEAD]
    head[4] = "Timestamp (DD/MM/YYYY)"
    conn = _excel(tmp_path, head, XL_ROW)
    (table,) = _payload(conn)["tables"]
    assert table["header_zone_names"] == {}
    head[4] = "Timestamp (Eastern)"
    (tmp_path / "z").mkdir()
    (table,) = _payload(_excel(tmp_path / "z", head, XL_ROW))["tables"]
    assert table["header_zone_names"] == {"Timestamp (Eastern)": "eastern"}


NAMED = {  # the Parties cells of a text -> who is stored, and whether the text is listed
    "one": ([OTHER], OTHER, False),
    "two in one cell": ([f"{OTHER}\n{THIRD}"], OTHER, True),
    "two cells": ([OTHER, THIRD], OTHER, True),
    "one, written again": ([OTHER, OTHER], OTHER, False),
    "beside the owner": ([f"{SAM} (owner)\n{OTHER}"], OTHER, False),
}


@pytest.mark.parametrize("way", ["Outgoing", "Incoming"])
@pytest.mark.parametrize("name", NAMED)
def test_a_text_that_names_several_people_stores_the_first_and_is_listed(tmp_path, name, way):
    cells, first, listed = NAMED[name]
    head = ["Parties", "Party", "Body", "Timestamp", "Direction"]
    row = [*(cells + [""])[:2], "hello", XL_ROW[4], way]
    conn = _sheet(tmp_path, "SMS Messages", head, row)
    sender, receivers = (None, [first]) if way == "Outgoing" else (first, [])
    assert _rows(conn)[0][:2] == (way.lower(), sender)
    assert _receivers(conn) == receivers
    payload = _payload(conn)
    assert ("text_names_several" in _flags(payload)) is listed
    (said,) = coverage.summaries(conn)
    drawn = [coverage.render(x, str, str) for x in said.attention if x.code != "format_unverified"]
    assert drawn == import_lines.lines(payload)


def test_a_text_whose_two_parties_are_its_sender_and_receiver_is_not_listed(tmp_path):
    head = ["From", "To", "Parties", "Body", "Timestamp", "Direction"]
    row = [SAM, OTHER, f"{OTHER}\n{SAM}", "hello", XL_ROW[4], "Outgoing"]
    assert not _flags(_payload(_sheet(tmp_path, "SMS Messages", head, row)))


@pytest.mark.parametrize("way", ["Sent", "Read"])
def test_a_ufdr_text_that_names_several_people_stores_the_first_and_is_listed(tmp_path, way):
    parties = many("Parties", [_p(ME, True), _p(A, False), _p(B, False)])
    folder = field("Folder", "Sent" if way == "Sent" else "Inbox")
    sms = model("SMS", field("Source", "Native Messages"), parties, folder, BODY, TIME, id="s")
    path = write_package(tmp_path / "s.ufdr", report_xml({"SMS": [sms]}))
    conn, payload = _import(path)
    sender, receivers = (None, [A]) if way == "Sent" else (A, [])
    assert _rows(conn)[0][1] == sender and _receivers(conn) == receivers
    assert set(_flags(payload)) == {"text_names_several"}
    (expected,) = _plain_expectations(path, tmp_path / "plain").values()
    assert (expected["party"]["sender"] is None) is (way == "Sent")
    assert len(expected["party"]["recipients"]) == len(receivers)
    assert ufdr_check.run(path).shareable["differences"] == 0


def test_the_paired_audit_finds_a_record_written_with_two_texts_or_two_lengths(tmp_path):
    """The report prints one of the two; the larger source holds both in one record."""
    at = field("TimeStamp", "2026-03-05T21:31:00.000-05:00")
    path = write_package(tmp_path / "p.ufdr", report_xml({
        "SMS": [model("SMS", field("Source", "SMS"), field("Body", "see you at five"),
                      field("Body", "see you at 5"), at, id="s1")],
        "Call": [model("Call", *CALL, *CALLS["two lengths"][0], id="k1")],
    }))  # fmt: skip
    conn, payload = _import(path)
    ((sid,),) = conn.execute("SELECT id FROM sources").fetchall()
    (text, call) = (r for r in _records(conn, sid) if r.kind != "contact")
    assert call.two_lengths and call.duration_s is None
    for body in ("see you at five", "see you at 5"):
        ((m,), state, _why) = match([replace(text, id="r1", text=body)], [text, call])
        assert (m.state, state[text.id]) == ("matched", "in_report")
    for seconds in (60, 75):
        r = replace(call, id="r2", duration_s=seconds, two_lengths=False)
        ((m,), state, _why) = match([r], [text, call])
        assert (m.state, state[call.id]) == ("matched", "in_report")
    other = replace(text, id="r1", text="see you")
    assert match([other], [text, call])[0][0].state == "unmatched"


# ---------------------------------------------------------------- tenth review


@pytest.mark.parametrize("written", ["(919) 555-0100", "+1 919-555-0100", "919 555 0100"])
def test_a_number_written_with_spaces_beside_the_same_number_is_one_party(tmp_path, written):
    """It reads as a name, for the space in it; the record keeps its side, as one From gives it."""
    number = "+19195550100"
    head = ["From", "From", "To", "Direction", "Date/Time"]
    row = [number, written, SAM, "Incoming", XL_ROW[4]]
    for title, more, table, side in (
        ("Call Log", (["Duration"], ["60"]), "calls", "from_account_id"),
        ("Call Log", (["Duration", "Source"], ["60", "WhatsApp"]), "calls", "from_account_id"),
        ("SMS Messages", (["Body"], ["hello"]), "messages", "sender_account_id"),
    ):
        conn = _sheet(tmp_path, title, head + more[0], row + more[1])
        q = (
            f"SELECT direction, identifier, display_name FROM {table} x"  # noqa: S608
            f" JOIN accounts a ON a.id = {side}"
        )
        assert conn.execute(q).fetchall() == [("incoming", number, None)], title
        assert "sides_written_twice" not in _flags(_payload(conn))


def test_a_name_beside_another_number_is_still_two_parties(tmp_path):
    head = ["From", "From", "To", "Direction", "Date/Time", "Duration"]
    row = ["+19195550100", "(919) 555-0199", SAM, "Incoming", XL_ROW[4], "60"]
    conn = _sheet(tmp_path, "Call Log", head, row)
    sql = "SELECT identifier FROM calls c JOIN accounts a ON a.id = from_account_id"
    assert conn.execute(sql).fetchall() == [("+19195550100",)]
    assert "call_side_names_several" in _flags(_payload(conn))


@pytest.mark.parametrize(
    ("lengths", "stored"), [(("00:03:20", "3 min 20"), 200), (("3 min 20", "00:00:30"), None)]
)
def test_beside_a_length_that_cannot_be_read_the_first_is_kept_and_listed(
    tmp_path, lengths, stored
):
    """A claim of 3 min 20 is never contradicted by the 30 seconds beside it."""
    head = ["From", "To", "Direction", "Date/Time", "Duration", "Duration"]
    conn = _sheet(tmp_path, "Call Log", head, [SAM, OTHER, "Incoming", XL_ROW[4], *lengths])
    assert conn.execute("SELECT duration_s FROM calls").fetchall() == [(stored,)]
    flags = _flags(_payload(conn))
    assert "field_written_twice" in flags and "duration_written_twice" not in flags


def test_a_ufdr_length_beside_one_that_cannot_be_read_is_kept_and_listed(tmp_path):
    call = model("Call", *CALL, TIME, field("Duration", "00:03:20"), field("Duration", "long"),
                 id="k")  # fmt: skip
    path = write_package(tmp_path / "c.ufdr", report_xml({"Call": [call]}))
    conn, payload = _import(path)
    assert conn.execute("SELECT duration_s FROM calls").fetchall() == [(200,)]
    assert "field_written_twice" in _flags(payload)
    assert ufdr_check.run(path).shareable["differences"] == 0
    (expected,) = _plain_expectations(path, tmp_path / "plain").values()
    assert expected["duration"] == 200


@pytest.mark.parametrize(("size", "cut"), [(20_000, False), (32_767, True)])
def test_each_of_two_texts_is_held_to_excels_cell_limit_on_its_own(tmp_path, size, cut):
    head = ["From", "To", "Direction", "Date/Time", "Body", "Body"]
    row = [SAM, OTHER, "Incoming", XL_ROW[4], "a" * size, "b" * 20_000]
    conn = _sheet(tmp_path, "SMS Messages", head, row)
    assert any("cell_limit" in f or "limit" in f for f in _flags(_payload(conn))) is cut


def _two_phones(tmp_path: Path) -> tuple[sqlite3.Connection, str, str, str]:
    """One phone's record of a message writes two texts; the other phone's writes the second."""
    conn = _db()
    at = field("TimeStamp", "2026-03-05T21:31:00.000-05:00")

    def sms(k: str, *bodies: str) -> str:
        return model("SMS", field("Source", "SMS"), *(field("Body", b) for b in bodies), at, id=k)

    for sid, records in (
        ("p1", [sms("s1", "see you at five", "see you at 5")]),
        ("p2", [sms("s1", "see you at 5"), sms("s2", "see you")]),
    ):
        path = write_package(tmp_path / f"{sid}.ufdr", report_xml({"SMS": records}))
        UfdrImporter(source_id=sid).import_source(path, conn)
    q = "SELECT id FROM messages ORDER BY source_id, locator"
    one_, two_, three_ = (i for (i,) in conn.execute(q))
    return conn, one_, two_, three_


def test_a_message_on_another_phone_is_a_copy_by_either_of_its_two_texts(tmp_path):
    conn, twice, once, other = _two_phones(tmp_path)
    f = facts(conn, [twice, once, other])
    assert same_message(f[twice], f[once]) and not same_message(f[twice], f[other])
    records = Records.read(conn)
    rows = {i: conn.execute("SELECT ts_utc, body FROM messages WHERE id = ?", (i,)).fetchone()
            for i in (twice, once, other)}  # fmt: skip
    assert _message_mirrors(records, twice, *rows[twice]) == [once]
    assert _message_mirrors(records, once, *rows[once]) == [twice]
    assert _message_mirrors(records, other, *rows[other]) == []


def test_every_page_says_a_call_of_two_lengths_writes_two(tmp_path):
    """The Timeline, the paired audit and the tracer's own reading of the Timeline line."""
    call = model("Call", *CALL, *CALLS["two lengths"][0], id="k1")
    path = write_package(tmp_path / "p.ufdr", report_xml({"Call": [call]}))
    conn, _payload_ = _import(path)
    (line,) = [r.what for r in CaseRecords(conn).records if r.kind == "call"]
    assert line.endswith(", two different lengths")
    ((sid,),) = conn.execute("SELECT id FROM sources").fetchall()
    (rec,) = [r for r in _records(conn, sid) if r.kind == "call"]
    assert _what(rec).endswith("call, two different lengths")
    disk = sqlite3.connect(tmp_path / "case.db")
    conn.commit()
    conn.backup(disk)
    disk.close()
    known = TracerFacts(tmp_path / "case.db", {})
    (fact,) = [f for f in known.recs.values() if f.kind == "call"]
    assert "two different lengths" in known.said(fact) and "two different lengths" in known.said(
        fact, screen=False
    )


@pytest.mark.parametrize("cells", [("Bob", f"{OTHER} Bob"), (f"{OTHER} Bob", "Bob")])
def test_a_name_beside_the_identifier_that_carries_it_is_not_counted_as_another(tmp_path, cells):
    """The coverage page says that a further sender or caller was left out: none was."""
    for title, more in (("SMS Messages", ("Body", "hello")), ("Call Log", ("Duration", "60"))):
        head = ["From", "From", "To", "Direction", "Date/Time", more[0]]
        conn = _sheet(tmp_path, title, head, [*cells, SAM, "Incoming", XL_ROW[4], more[1]])
        (said,) = coverage.summaries(conn)
        assert not [x for x in said.attention if "than one" in coverage.render(x, str, str)]


def test_two_callers_in_one_cell_are_still_counted(tmp_path):
    head = ["From", "To", "Direction", "Date/Time", "Body"]
    row = [f"{OTHER} Bob\nAmy", SAM, "Incoming", XL_ROW[4], "hello"]
    (said,) = coverage.summaries(_sheet(tmp_path, "SMS Messages", head, row))
    assert [x for x in said.attention if "than one" in coverage.render(x, str, str)]


# ---------------------------------------------------------------- found by the review of 891fc086


@pytest.mark.parametrize("way", ["Incoming", "Missed"])
def test_a_further_caller_who_is_also_the_callee_leaves_the_call_its_sides(tmp_path, way):
    parts = [many("From", [_p(A), _p(ME)]), one("To", _p(ME)), field("Direction", way), TIME]
    path = write_package(tmp_path / "c.ufdr", report_xml({"Call": [model("Call", *parts, id="k")]}))
    conn, _payload_ = _import(path)
    assert _call(conn) == (way.lower(), A, ME)
    (expected,) = _plain_expectations(path, tmp_path / "plain").values()
    assert (expected["direction"], *expected["party"].values()) == (way.lower(), A, ME)
    assert ufdr_check.run(path).shareable["differences"] == 0


@pytest.mark.parametrize("two", [(A, B), (B, A)])
@pytest.mark.parametrize("role", ["To", None])
def test_of_two_parties_fields_the_last_is_the_calls(tmp_path, two, role):
    fields = [many("Parties", [_p(x, None, role)]) for x in two]
    owner = [one("From", _p(ME))] if role else []
    parts = [*owner, *fields, field("Direction", "Outgoing"), TIME]
    path = write_package(tmp_path / "c.ufdr", report_xml({"Call": [model("Call", *parts, id="k")]}))
    conn, payload = _import(path)
    assert _call(conn) == ("outgoing", ME if role else None, two[1])
    assert set(_flags(payload)) == {"call_side_names_several"}
    (expected,) = _plain_expectations(path, tmp_path / "plain").values()
    assert expected["party"] == {"caller": ME if role else None, "callee": two[1]}
    assert ufdr_check.run(path).shareable["differences"] == 0


def test_a_name_in_the_line_on_a_group_call_is_the_records_word(tmp_path):
    """A contact named "Leader" is no word of Mabillon's: the claim is still printed."""
    leader = _party(field("Identifier", A), field("Name", "Leader"), field("Role", "From"))
    said = many("Parties", [leader, _p(B, None, "From"), _p(ME, True, "To")])
    call = model("Call", field("Source", "Signal"), said, IN, TIME, id="k")
    path = write_package(tmp_path / "c.ufdr", report_xml({"Call": [call]}))
    conn, _payload_ = _import(path)
    ((cid,),) = conn.execute("SELECT id FROM calls").fetchall()
    note = item_note(
        conn, EvidenceItem.model_construct(record_id=cid, assumption_id="none", quote="call")
    )
    assert "Leader" in note
    check_report_text(f"<p>{note}</p>")


@pytest.mark.parametrize("batch", [1, 5000])
def test_a_name_a_later_record_gives_someone_on_a_group_call_is_kept(tmp_path, monkeypatch, batch):
    """As before, when only the call's first person had an account."""
    monkeypatch.setattr(ufdr, "BATCH", batch)
    group = many("Parties", [_p(A, None, "From"), _p(B, None, "From"), _p(ME, True, "To")])
    named = _party(field("Identifier", B), field("Name", "Bob"))
    calls = [
        model("Call", field("Source", "Signal"), *x, IN, TIME, id=f"k{n}")
        for n, x in enumerate(([group], [one("From", named), one("To", _p(ME, True))]))
    ]
    path = write_package(tmp_path / "c.ufdr", report_xml({"Call": calls}))
    names = "SELECT identifier, display_name FROM accounts"
    assert dict(_import(path)[0].execute(names).fetchall()) == {A: None, B: "Bob", ME: None}

    head = ["From", "To", "Direction", "Date/Time"]
    rows = [
        ["+15550001\n+15550009", "+15550002", "Incoming", XL_ROW[4]],
        ["+15550009 Bob", "+15550002", "Incoming", XL_ROW[4]],
    ]
    conn = _sheet(tmp_path, "Call Log", head, *rows)
    assert dict(conn.execute(names).fetchall())["+15550009"] == "Bob"


@pytest.mark.parametrize(
    ("way", "cells", "want"),
    [
        ("Incoming", ["+15550001", "To: +15550002"], ("incoming", "+15550001", "+15550002")),
        ("Outgoing", ["+15550001", "From: +15550002"], ("outgoing", "+15550002", "+15550001")),
        ("Incoming", ["+15550001", "From: +15550009"], ("incoming", "+15550001", None)),
        # with no direction the number's side is not known, and no side is stored
        ("", ["+15550001", "To: +15550002"], ("unknown", None, None)),
    ],
)
def test_a_number_beside_a_column_that_gives_roles_is_still_on_the_call(tmp_path, way, cells, want):
    head = ["Phone Number", "Parties", "Direction", "Date/Time"]
    conn = _sheet(tmp_path, "Call Log", head, [*cells, way, XL_ROW[4]])
    assert _call(conn) == want
    accounts = {i for (i,) in conn.execute("SELECT identifier FROM accounts")}
    assert accounts == {"+15550001", cells[1].split()[-1]}


def _several(conn: sqlite3.Connection, payload: dict) -> dict[str, dict[str, list[str]]]:
    """The calls the import lists as naming several, with the accounts of each side."""
    ((src,),) = conn.execute("SELECT id FROM sources").fetchall()
    accounts = decoder(conn, src)
    return {
        i: {side: sorted(accounts(codes)) for side, codes in sides.items()}
        for i, sides in (payload.get("calls_naming_several_on_a_side") or {}).items()
    }


def _call(conn: sqlite3.Connection) -> tuple:
    (got,) = conn.execute(
        "SELECT direction, f.identifier, t.identifier FROM calls LEFT JOIN accounts f"
        " ON f.id = from_account_id LEFT JOIN accounts t ON t.id = to_account_id"
    ).fetchall()
    return got


# found by the review of 30f54c9e, and by comparing the checks' answers on random records with
# those of the version before 0.5.4

UNSURE_CALLS = [
    # columns, cells, direction -> direction, caller, callee
    (["Phone Number", "Parties"], ["+15550001", "From: Sam Reyes\nTo: Bob"], "Outgoing",
     ("outgoing", None, "+15550001")),
    (["Phone Number", "Parties"], ["+15550001", "To: Sam Reyes"], "Incoming",
     ("incoming", "+15550001", None)),
    (["From", "To", "Callee"], ["+15550001", "", "Sam Reyes"], "Incoming",
     ("incoming", "+15550001", None)),
    (["From", "Caller", "To"], ["", "Sam Reyes", "+15550001"], "Outgoing",
     ("outgoing", None, "+15550001")),
    (["Parties", "Party"], ["From: +15550001", "To: Sam Reyes\nFrom: +15550001"], "Incoming",
     ("incoming", "+15550001", None)),
    (["Number", "Phone Number"], ["+15550009 (owner)", "Bob\n+15550001 Bob"], "Outgoing",
     ("outgoing", "+15550009", None)),
    # one name alone, whoever else that column names: the call is read without the column
    (["Phone Number", "Parties"], ["", "From: +15550001\nTo: Sam Reyes"], "Incoming",
     ("incoming", None, None)),
]  # fmt: skip


@pytest.mark.parametrize(("head", "cells", "way", "want"), UNSURE_CALLS)
def test_a_name_alone_in_a_further_column_leaves_a_calls_side_empty(
    tmp_path, head, cells, way, want
):
    """It may be the phone owner's: stored, the call would no longer read as the owner's, and "no
    contact" with the other person would pass."""
    conn = _sheet(tmp_path, "Call Log", [*head, "Direction", "Date/Time"], [*cells, way, XL_ROW[4]])
    assert _call(conn) == want
    assert "side_named_unsurely" in _flags(_payload(conn))
    # no account of the case: "no calls with Sam Reyes" would pass on this very call
    names = {i or n for i, n in conn.execute("SELECT identifier, display_name FROM accounts")}
    assert not names & {"Sam Reyes", "Bob"}
    (said,) = coverage.summaries(conn)
    drawn = [coverage.render(x, str, str) for x in said.attention if x.code != "format_unverified"]
    assert drawn == import_lines.lines(_payload(conn))


@pytest.mark.parametrize("status", ["Blocked", "Established (Wi-Fi)"])
def test_a_number_of_a_call_with_no_direction_read_leaves_both_sides_empty(tmp_path, status):
    head = ["Phone Number", "Parties", "Direction", "Status", "Date/Time"]
    row = ["+15550001", "From: Bob\nTo: +15550009 (owner)", "Incoming", status, XL_ROW[4]]
    conn = _sheet(tmp_path, "Call Log", head, row)
    assert _call(conn) == ("unknown", None, None)
    assert "call_party_unattributed" in _flags(_payload(conn))
    accounts = {i for (i,) in conn.execute("SELECT identifier FROM accounts")}
    assert {"+15550001", "+15550009"} <= accounts


UNSURE_TEXTS = [
    # columns, cells, direction -> sender, receivers
    (["Phone Number", "Parties"], ["", "+15550001\n+15550002"], "Incoming", None, []),
    (["Phone Number", "Parties"], ["", "+15550001\n+15550002"], "Outgoing", None, []),
    (["From", "To", "Recipient"], ["+15550001", "", "Sam Reyes"], "Incoming", "+15550001", []),
    (["From", "Sender", "To"], ["", "Sam Reyes", "+15550001"], "Outgoing", None, ["+15550001"]),
    (["From", "To", "Phone Number", "Parties"], ["+15550001", "", "", "Sam Reyes"], "Outgoing",
     "+15550001", []),
]  # fmt: skip


@pytest.mark.parametrize(("head", "cells", "way", "sender", "receivers"), UNSURE_TEXTS)
def test_a_text_leaves_a_side_only_a_further_column_names_unsurely_empty(
    tmp_path, head, cells, way, sender, receivers
):
    head = [*head, "Body", "Timestamp", "Direction"]
    conn = _sheet(tmp_path, "SMS Messages", head, [*cells, "hello", XL_ROW[4], way])
    assert _rows(conn)[0][:2] == (way.lower(), sender)
    assert _receivers(conn) == receivers
    assert set(_flags(_payload(conn))) == {"side_named_unsurely"}
    names = {i or n for i, n in conn.execute("SELECT identifier, display_name FROM accounts")}
    assert names == {x for x in (sender, *receivers) if x}


@pytest.mark.parametrize(
    ("head", "cells", "way", "want", "listed"),
    [
        # a blank To, a Callee and a Phone Number: the number is the callee, as before 0.5.4
        (["To", "Callee", "Phone Number"], ["", "+15550002", "+15550001"], "Outgoing",
         ("outgoing", None, "+15550001"), ([], ["+15550001", "+15550002"])),
        (["From", "Caller", "Phone Number"], ["", "+15550002", "+15550001"], "Incoming",
         ("incoming", "+15550001", None), (["+15550001", "+15550002"], [])),
        (["From", "Caller", "Phone Number"], ["", "+15550009 (owner)", "+15550001"], "Outgoing",
         ("outgoing", "+15550009", "+15550001"), None),
        (["To", "Callee", "Phone Number"], ["", "+15550002", "+15550001"], "",
         ("unknown", None, None), None),
    ],
)  # fmt: skip
def test_a_phone_number_keeps_its_side_beside_a_further_column(
    tmp_path, head, cells, way, want, listed
):
    conn = _sheet(tmp_path, "Call Log", [*head, "Direction", "Date/Time"], [*cells, way, XL_ROW[4]])
    assert _call(conn) == want
    named = _several(conn, _payload(conn))
    idents = dict(conn.execute("SELECT id, identifier FROM accounts"))
    got = [tuple(sorted(idents[i] for i in s[k]) for k in ("callers", "callees"))
           for s in named.values()]  # fmt: skip
    assert got == ([tuple(listed)] if listed else [])


def test_one_person_a_further_column_names_for_certain_is_still_the_side(tmp_path):
    head = ["From", "To", "Callee", "Direction", "Date/Time"]
    for name, stored in (
        ("+15550002", "+15550002"),
        ("+15550002 Bob", "+15550002"),
        ("Sam Reyes (owner)", "Sam Reyes"),
    ):
        row = ["+15550001", "", name, "Incoming", XL_ROW[4]]
        conn = _sheet(tmp_path, "Call Log", head, row)
        assert _call(conn) == ("incoming", "+15550001", stored)
        assert not _flags(_payload(conn))


UFDR_CALLS = {
    # the last Parties field gives the call's sides; what a further one adds by a name alone is
    # left out
    "a name alone": (
        [many("Parties", [_party(field("Name", "Bob"), field("Role", "To"))]),
         many("Parties", [_p(ME, True, "From")])],
        (ME, None), "side_named_unsurely", None),
    "a name alone with no role": (
        [many("Parties", [_party(field("Name", "Bob")), _p(A, None, "To")]),
         many("Parties", [_p(ME, True, "From")])],
        (ME, None), "side_named_unsurely", None),
    # with no role beside others that have one: they may be on either side
    "an identifier with no role": (
        [many("Parties", [_p(B, None, "General"), _p(A, None, "To")]),
         many("Parties", [_p(ME, True, "From")])],
        (ME, A), "call_side_names_several", ([ME, B], [A, B])),
    # the last Parties field gives a number with no role: it keeps the side it had before 0.5.4
    "a further To beside a number": (
        [one("To", _p(B, None)), one("To", _party(field("IsPhoneOwner", "false"))),
         one("Parties", _p(A, None))],
        (None, A), "call_side_names_several", ([], [A, B])),
    # as before 0.5.4 where one field says it all: the one with no role is on neither side
    "one field": (
        [many("Parties", [_p(ME, True, "From"), _p(A, None, "To"), _p(B, None, "General")])],
        (ME, A), None, None),
    # the last To names no one: only the owner's mark
    "an owner's mark alone last": (
        [one("From", _p(ME, None)), one("To", _party(field("Name", "Bob"))),
         one("To", _party(field("IsPhoneOwner", "false")))],
        (ME, None), "side_named_unsurely", None),
}  # fmt: skip


@pytest.mark.parametrize("name", UFDR_CALLS)
def test_a_ufdr_call_side_only_a_further_field_names(tmp_path, name):
    parts, (caller, callee), flag, listed = UFDR_CALLS[name]
    call = model(
        "Call", field("Source", "Signal"), *parts, field("Direction", "Outgoing"), TIME, id="k"
    )
    path = write_package(tmp_path / "c.ufdr", report_xml({"Call": [call]}))
    conn, payload = _import(path)
    assert _call(conn) == ("outgoing", caller, callee)
    assert flag is None or flag in _flags(payload)
    named = _several(conn, payload)
    idents = dict(conn.execute("SELECT id, identifier FROM accounts"))
    got = [
        {side: {idents[i] for i in ids} for side, ids in sides.items()} for sides in named.values()
    ]
    assert got == ([{"callers": set(listed[0]), "callees": set(listed[1])}] if listed else [])
    (expected,) = _plain_expectations(path, tmp_path / "plain").values()
    assert expected["party"] == {"caller": caller, "callee": callee}
    assert ufdr_check.run(path).shareable["differences"] == 0


def test_an_axiom_side_only_a_further_name_names_stays_empty(tmp_path):
    """`Recipient` blank and `To` a name alone: whose it is is not known."""
    hit = [("Sender", SAM), ("Recipient", ""), ("To", "Sam Reyes"), ("Message", "hello"),
           ("Direction", "Incoming")]  # fmt: skip
    conn = _axiom(tmp_path, hit)
    assert _rows(conn)[0][:2] == ("incoming", SAM) and _receivers(conn) == []
    assert "side_named_unsurely" in _flags(_payload(conn))
    hit[2] = ("To", OTHER)
    assert _receivers(_axiom(tmp_path, hit)) == [OTHER]


# found by the outside review of 30f54c9e


NO_SIDE = "writes who is on it, or which way it went, more than once"


@pytest.mark.parametrize(
    ("sheet", "head", "cells", "who"),
    [
        ("Chats", ["From", "Sender", "To"], ["+15550001 Sam", "+15550009 Bea", "+15550002"],
         ["+15550001 (Sam)", "+15550002", "+15550009 (Bea)"]),
        ("SMS Messages", ["From", "Sender", "Phone Number"],
         ["+15550001", "+15550009", "+15550002"], ["+15550001", "+15550002", "+15550009"]),
        ("Call Log", ["From", "Caller", "To"], ["+15550001 Sam", "+15550009", "+15550002"],
         ["+15550001 (Sam)", "+15550002", "+15550009"]),
    ],
)  # fmt: skip
def test_everyone_named_by_a_record_with_no_side_stands_beside_it(
    tmp_path, sheet, head, cells, who
):
    """It stores no side, so without the import's list neither the report nor a bundle of the
    claim's records alone would say who the record names."""
    call = sheet == "Call Log"
    head = [*head, "Direction", "Timestamp", *([] if call else ["Body"])]
    row = [*cells, "Outgoing", XL_ROW[4], *([] if call else ["hello"])]
    plain = [cells[0], None, cells[2], *row[3:]]
    conn = _sheet(tmp_path, sheet, head, row, plain)
    twice, once = [i for (i,) in conn.execute(
        f"SELECT id FROM {'calls' if call else 'messages'} ORDER BY id"  # noqa: S608
    )]  # fmt: skip
    ((src,),) = conn.execute("SELECT id FROM sources").fetchall()
    codes = _payload(conn)["records_with_sides_written_twice"]
    listed = {i: decoder(conn, src)(x) for i, x in codes.items()}
    names = {i: f"{n} ({d})" if d and d != n else n for i, n, d in conn.execute(
        "SELECT id, identifier, display_name FROM accounts")}  # fmt: skip
    assert {k: sorted(names[a] for a in v) for k, v in listed.items()} == {twice: who}
    on_disk = sqlite3.connect(tmp_path / "case.db")
    conn.backup(on_disk)
    item = EvidenceItem.model_construct(record_id=twice, assumption_id="none", quote="x")
    note = item_note(on_disk, item)
    spans = ", ".join(f'<span class="q">{x}</span>' for x in who)
    assert NO_SIDE in note and note.endswith(f"Those read on it, in no order: {spans}.")
    assert item_note(on_disk, item.model_copy(update={"record_id": once})) == ""
    traced = SimpleNamespace(facts=TracerFacts(tmp_path / "case.db", {}))
    for rid, want in ((twice, re.sub("<[^>]+>", "", note)), (once, "")):
        assert PageReader.no_side(traced, traced.facts.recs[rid]) == want


def test_both_lengths_of_a_call_stand_beside_it(tmp_path):
    """None is stored, so the case has to say what the record writes."""
    call = model("Call", field("Source", "Signal"), one("From", _p(A, None)), IN, TIME,
                 field("Duration", "00:01:05"), field("Duration", "00:02:00"), id="k")  # fmt: skip
    path = write_package(tmp_path / "c.ufdr", report_xml({"Call": [call]}))
    conn, payload = _import(path)
    ((cid,),) = conn.execute("SELECT id FROM calls").fetchall()
    assert payload["call_lengths_written"] == {cid: ["65 s", "120 s"]}
    on_disk = sqlite3.connect(tmp_path / "case.db")
    conn.backup(on_disk)
    note = item_note(
        on_disk, EvidenceItem.model_construct(record_id=cid, assumption_id="none", quote="x")
    )
    plain = re.sub("<[^>]+>", "", note)
    assert plain == ("This call writes two different lengths, and none is stored: 65 s, 120 s.")
    traced = SimpleNamespace(facts=TracerFacts(tmp_path / "case.db", {}))
    assert PageReader.lengths(traced, traced.facts.recs[cid]) == plain


@pytest.mark.parametrize("name", ["(919) 555-0100 Sam", "919 555 0100 Sam", "+1 919 555 0100 sam"])
@pytest.mark.parametrize("other", ["+19195550100 Sam", "+19195550100"])
def test_a_spaced_number_and_name_in_one_cell_is_the_party_beside_it(tmp_path, name, other):
    head = ["From", "Sender", "To", "Body", "Timestamp", "Direction"]
    row = [other, name, "+19195550199", "hello", XL_ROW[4], "Incoming"]
    conn = _sheet(tmp_path, "SMS Messages", head, row)
    assert _rows(conn)[0][:2] == ("incoming", "+19195550100")
    for another in ("(919) 555-0101 Sam", "(919) 555-0100 Bea" if "Sam" in other else "Bea 5"):
        row[1] = another
        assert _rows(_sheet(tmp_path, "SMS Messages", head, row))[0][:2] == ("unknown", None)


def test_the_coverage_record_holds_no_number_of_the_people_it_lists(tmp_path):
    """It and its copy in the audit log go into every bundle, whatever calls the bundle ships."""
    numbers = ["+15550001", "+15550009", "+15550002"]
    head = ["From", "Caller", "To", "Direction", "Date/Time"]
    sheet = _sheet(tmp_path, "Call Log", head, [*numbers, "Incoming", XL_ROW[4]],
                   [*numbers, "Outgoing", XL_ROW[4]])  # fmt: skip
    call = model("Call", field("Source", "Signal"), many("From", [_p(A, None), _p(B, None)]),
                 IN, TIME, id="k")  # fmt: skip
    package = write_package(tmp_path / "c.ufdr", report_xml({"Call": [call]}))
    hit = [("Sender", "sam@x.org"), ("From", "bea@x.org"), ("Recipient", "cy@x.org"),
           ("Message", "hello"), ("Direction", "Incoming")]  # fmt: skip
    for conn, names, key in (
        (sheet, numbers, "calls_naming_several_on_a_side"),
        (sheet, numbers, "records_with_sides_written_twice"),
        (_import(package)[0], [A, B], "calls_naming_several_on_a_side"),
        (_axiom(tmp_path, hit), ["sam@x.org", "bea@x.org"], "records_with_sides_written_twice"),
    ):
        for table in ("source_coverage", "audit_log"):
            said = " ".join(p for (p,) in conn.execute(f"SELECT payload_json FROM {table}"))  # noqa: S608
            assert key in said
            assert not [n for n in names if n in said], table


def test_an_account_code_is_short_and_turns_back_into_the_account():
    conn = _db()
    conn.execute(
        "INSERT INTO sources (id, kind, fidelity, extraction_type, file_name, sha256,"
        " imported_at_utc) VALUES ('s', 'ufdr', 'unknown', 'logical', 'x', 'x', 'x')"
    )
    ids = [f"acct:s:SMS:+1919555{n:04d}" for n in range(2000)]

    def add(i):
        conn.execute(
            "INSERT INTO accounts (id, source_id, locator, app, identifier)"
            " VALUES (?, 's', 'x', 'SMS', ?)",
            (i, i),
        )

    for i in ids:
        add(i)
    codes = {i: encoder(conn, "s")([i])[0] for i in ids[:50]}
    # about 11 bits tell 2,000 accounts apart; a phone number has more than 30
    assert max(map(len, codes.values())) <= 7
    for i, code in codes.items():
        assert decoder(conn, "s")([code]) == {i}
    # one stored later that fits the same code is given too
    first, code = ids[0], codes[ids[0]]
    late = next(x for x in (f"acct:s:SMS:x{n}" for n in range(10**7))
                if hashlib.sha256(x.encode()).hexdigest().startswith(code))  # fmt: skip
    add(late)
    assert decoder(conn, "s")([code]) == {first, late}


# ---------------------------------------------------------------- a chat held twice


GUID = "ABCD1234-0000-4000-8000-00000000AAAA"
_IDS = itertools.count(1)


def _imessage(guid: str, *parts: str, kind: str = "iMessage") -> str:
    return model("InstantMessage", field("Source", kind), *parts, field("Identifier", guid),
                 field("Type", kind), id=f"m{next(_IDS)}")  # fmt: skip


def _chats(*chats: tuple[list[str], list[str]]) -> dict[str, list[str]]:
    return {"Chat": [
        model("Chat", field("Source", "iMessage"), field("Id", f"c{n}"),
              many("Participants", members), many("Messages", said, "InstantMessage"), id=f"c{n}")
        for n, (members, said) in enumerate(chats, 1)
    ]}  # fmt: skip


TWO_IDS = _party(field("Identifier", "x-id"), field("Identifier", "y-id"))


def test_a_dropped_copy_of_a_message_with_no_side_is_not_listed(tmp_path):
    """The accounts made for it alone go with it: the import stopped at the list of them."""
    chat = [([TWO_IDS], [_imessage(GUID, one("From", _party(field("Name", "Bea"))), BODY, TIME)])
            for _ in range(2)]  # fmt: skip
    path = write_package(tmp_path / "c.ufdr", report_xml(_chats(*chat)))
    conn, payload = _import(path)
    ((mid,),) = conn.execute("SELECT id FROM messages").fetchall()
    assert len(payload["ufdr"]["held_twice"]) == 1
    assert list(payload["records_with_sides_written_twice"]) == [mid]


def test_an_account_a_kept_message_with_no_side_names_stays_when_a_copy_goes(tmp_path):
    """The copy read first made it, and the message kept names it on no side but in the list."""
    bea = one("From", _party(field("Name", "Bea")))  # an account of each chat's own
    other = field("Body", "another"), ts_field("TimeStamp", LATER)
    first, again = (_imessage(GUID, bea, BODY, TIME) for _ in range(2))
    later = _imessage(GUID[:-1] + "B", bea, one("From", _p("z-id", None)), *other)
    path = write_package(
        tmp_path / "c.ufdr",
        report_xml(_chats(([_p(ME, True)], [first]), ([_p(ME, True)], [again, later]))),
    )
    conn, payload = _import(path)
    ((mid,),) = conn.execute("SELECT id FROM messages WHERE body = 'another'").fetchall()
    ((src,),) = conn.execute("SELECT id FROM sources").fetchall()
    held = {i for (i,) in conn.execute("SELECT id FROM accounts")}
    named = decoder(conn, src)(payload["records_with_sides_written_twice"][mid])
    assert named <= held and {i.rsplit(":", 1)[-1] for i in named} == {"Bea", "z-id", "me-id"}


def test_a_name_read_beside_a_dropped_owners_mark_is_still_stored(tmp_path, monkeypatch):
    monkeypatch.setattr(ufdr, "BATCH", 3)
    source = field("Source", "iMessage")
    calls = [
        model("Call", source, one("From", _p(ME, None)),
              many("To", [_p(A, None), _p("x-id", None)]), field("Direction", "Outgoing"),
              TIME, id=f"k{n}")
        for n in range(3)]  # fmt: skip

    def to_x(*mark: str) -> str:
        x = _party(field("Identifier", "x-id"), field("Name", "Xavier"), *mark)
        return _imessage(GUID, one("From", _p(A, None)), one("To", x), IN, BODY, TIME)

    members = [_p(A, None), _p("x-id", None)]
    chats = _chats((members, [to_x()]), (members, [to_x(field("IsPhoneOwner", "true"))]))
    path = write_package(tmp_path / "c.ufdr", report_xml({"Call": calls} | chats))
    conn, payload = _import(path)
    sql = "SELECT display_name, device_id FROM accounts WHERE identifier = 'x-id'"
    assert (conn.execute(sql).fetchall(), len(payload["ufdr"]["held_twice"])) == (
        [("Xavier", None)], 1
    )  # fmt: skip


def test_an_account_the_case_does_not_hold_still_gets_a_code():
    """So a fault elsewhere never stops an import: the code then fits nobody, and holds open."""
    conn = _db()
    (code,) = encoder(conn, "s")(["acct:s:SMS:+19195550100"])
    assert code and decoder(conn, "s")([code]) == {code}


# ---------------------------------------------------------------- found by the review of bb5b2ac6


@pytest.mark.parametrize(
    ("head", "cells", "way", "who"),
    [
        (["Phone Number", "Parties"], ["+15550004", "From: +15550001\nTo: +15550002"], None,
         {"+15550001", "+15550002", "+15550004"}),
        (["Parties", "Party"], [None, "+15550001\n+15550002"], None, {"+15550001", "+15550002"}),
        (["From", "To", "Callee"], ["+15550001", None, "+15550001\n+15550002"], "Incoming",
         {"+15550001", "+15550002"}),
    ],
)  # fmt: skip
def test_a_call_a_further_column_leaves_with_no_side_lists_everyone(
    tmp_path, head, cells, way, who
):
    """A call with no side is passed over on a phone that is neither person's, but for this list."""
    row = [*cells, way, XL_ROW[4], "00:01:05"]
    conn = _sheet(tmp_path, "Call Log", [*head, "Direction", "Timestamp", "Duration"], row)
    ((cid, *sides),) = conn.execute("SELECT id, from_account_id, to_account_id FROM calls")
    ((src,),) = conn.execute("SELECT id FROM sources").fetchall()
    assert sides == [None, None]
    named = decoder(conn, src)(_payload(conn)["records_with_sides_written_twice"][cid])
    assert {i for a in named for (i,) in conn.execute(
        "SELECT identifier FROM accounts WHERE id = ?", (a,))} == who  # fmt: skip


def test_a_texts_phone_number_stays_its_sender_beside_a_from_only_a_further_column_gives(tmp_path):
    """As where the first From column alone is read: the number is not passed over for another."""
    head = ["Sender", "Phone Number", "From", "To", "Direction", "Timestamp", "Body"]
    row = [None, "+15550004", "+15550001", "+15550002", "Incoming", XL_ROW[4], "hello"]
    conn = _sheet(tmp_path, "SMS Messages", head, row)
    sql = "SELECT identifier FROM accounts JOIN messages ON sender_account_id = accounts.id"
    assert conn.execute(sql).fetchall() == [("+15550004",)]
    assert set(_flags(_payload(conn))) == {"text_names_several"}
    # no account of the other: a claim about them stays open, as one about somebody not in the case
    assert "+15550001" not in {i for (i,) in conn.execute("SELECT identifier FROM accounts")}
    # one person in both columns is one sender
    same = _sheet(tmp_path, "SMS Messages", head, [None, "+15550001", *row[2:]])
    assert same.execute(sql).fetchall() == [("+15550001",)] and not _flags(_payload(same))


def test_someone_only_a_texts_further_parties_column_names_beside_its_sender_gets_no_account(
    tmp_path,
):
    """They are on no side, so "no contact" with them would pass on this very text."""
    head = ["Phone Number", "Parties", "From", "To", "Direction", "Timestamp", "Body"]
    row = [None, "From: +15550001", "+15550004", "+15550002", "Incoming", XL_ROW[4], "hello"]
    conn = _sheet(tmp_path, "SMS Messages", head, row)
    held = {i for (i,) in conn.execute("SELECT identifier FROM accounts")}
    assert held == {"+15550002", "+15550004"}
    assert set(_flags(_payload(conn))) == {"text_names_several"}


@pytest.mark.parametrize(
    ("hit", "who"),
    [
        ([("Caller", OTHER), ("Callee", THIRD), ("Direction", "Incoming"),
          ("Call Direction", "Outgoing")], {OTHER, THIRD}),
        ([("Partner", OTHER), ("Phone Number", THIRD)], {OTHER, THIRD}),
        ([("Caller", OTHER), ("Callee", OTHER), ("To", THIRD), ("Direction", "Incoming")],
         {OTHER, THIRD}),
    ],
    ids=["two directions", "two partners, no direction", "the caller among the callees"],
)  # fmt: skip
def test_an_axiom_call_a_further_field_leaves_with_no_side_lists_everyone(tmp_path, hit, who):
    hit = [*hit, (AX_CALL_TS, "3/6/2026 2:31:00 AM")]
    path = write_xml(tmp_path / "a.xml", axiom_report_xml([("Android Call Logs", [hit])]))
    conn = _db()
    AxiomImporter(source_id="ax1").import_source(path, conn)
    ((cid, *sides),) = conn.execute("SELECT id, from_account_id, to_account_id FROM calls")
    assert sides == [None, None]
    named = decoder(conn, "ax1")(_payload(conn)["records_with_sides_written_twice"][cid])
    assert {i for a in named for (i,) in conn.execute(
        "SELECT identifier FROM accounts WHERE id = ?", (a,))} == who  # fmt: skip


# ---------------------------------------------------------------- found by the review of ed49f7c5


def test_two_lengths_no_one_can_read_are_not_said_to_be_two(tmp_path):
    """ "1 min 5 s" and "65 seconds" are one length, and Mabillon reads neither."""
    head = ["From", "To", "Timestamp", "Direction", "Duration", "Call Duration"]
    row = [SAM, "+15550002", XL_ROW[4], "Incoming", "1 min 5 s", "65 seconds"]
    conn = _sheet(tmp_path, "Call Log", head, row)
    payload = _payload(conn)
    flags = _flags(payload)
    assert "field_written_twice" in flags and "duration_written_twice" not in flags
    assert "calls_with_two_lengths" not in payload and "call_lengths_written" not in payload


def test_one_text_that_names_people_twice_over_is_listed_once(tmp_path):
    head = ["Sender", "Phone Number", "From", "To", "Direction", "Timestamp", "Body"]
    row = [None, "+15550004\n+15550003", "+15550001", "+15550002", "Incoming", XL_ROW[4], "hello"]
    payload = _payload(_sheet(tmp_path, "SMS Messages", head, row))
    (table,) = payload["tables"]
    assert table["flag_counts"]["text_names_several"] == 1
    assert _flags(payload)["text_names_several"] == ["SMS Messages!2"]
