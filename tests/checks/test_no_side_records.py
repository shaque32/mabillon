"""A call or text stored with no side, for what its record writes twice, names everyone read on it
in the import's list. Where that is a party of each side of a claim, the claim stays open, whoever
owns the phone: "exactly 0 calls between them" never passes over a record that names them both
(review of f406a6cf). Invented data."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime
from pathlib import Path

import pytest
from openpyxl import Workbook

from core.contracts import CheckOutcome
from core.ingest.cellebrite_common import UNREAD
from core.ingest.cellebrite_excel import CellebriteExcelImporter
from core.ingest.ufdr import UfdrImporter
from core.report.html import group_call_note, written_twice_note
from eval.synthetic.ufdr import field, many, model, one, report_xml, ts_field, write_package
from tests.checks.helpers import check, stipulate, window
from tests.test_sides_table import _db

PASS, OPEN = CheckOutcome.PASS, CheckOutcome.INCONCLUSIVE
OWNER, A, B, C, D = (f"+1919555010{n}" for n in range(5))
PEOPLE = {A: "person:a", B: "person:b", C: "person:c", D: "person:d"}
BOTH = ["person:a", "person:b"]
ON_4TH = window(datetime(2026, 3, 4), datetime(2026, 3, 5), "March 4", tz="UTC")
OUT, IN = field("Direction", "Outgoing"), field("Direction", "Incoming")


def party(number: str, *more: str) -> str:
    return model("Party", field("Identifier", number), *more)


def side(name: str, number: str, *more: str) -> str:
    return one(name, party(number, *more))


def owner(yes: bool) -> str:
    return field("IsPhoneOwner", str(yes).lower())


def call(*parts: str, day: int = 4, hour: int = 13) -> str:
    when = ts_field("TimeStamp", f"2026-03-{day:02}T{hour}:00:00.000+00:00")
    return model("Call", field("Source", "Phone"), *parts, when, field("Duration", "00:01:00"),
                 id=f"k{day}.{hour}")  # fmt: skip


def phone(path: Path, models: dict[str, list[str]], full: bool = False) -> sqlite3.Connection:
    """The owner's phone with these records, everyone else linked to a person."""
    package = write_package(path / "p.ufdr", report_xml(models))
    conn = _db()
    UfdrImporter(source_id="s").import_source(package, conn)
    return people(conn, full)  # no UFDR is full today: what the check would say if one were


def people(conn: sqlite3.Connection, full: bool = False) -> sqlite3.Connection:
    """The phone's owner, and everyone else linked to a person."""
    if full:
        conn.execute("UPDATE sources SET fidelity = 'full_extraction'")
    if not conn.execute("SELECT 1 FROM devices").fetchone():  # an Excel file states none
        conn.execute("INSERT INTO devices VALUES ('dev:s','s','x','phone',NULL,NULL,'UTC')")
        for table in ("threads", "calls"):
            conn.execute(f"UPDATE {table} SET device_id = 'dev:s'")  # noqa: S608
    stipulate(conn, "person:owner", "Owner", conn.execute("SELECT id FROM devices").fetchone()[0])
    for person in PEOPLE.values():
        conn.execute("INSERT INTO persons VALUES (?, ?, 'expert:test')", (person, person))
    for aid, number in conn.execute("SELECT id, identifier FROM accounts").fetchall():
        if number in PEOPLE:
            conn.execute(
                "INSERT INTO identity_links VALUES (?, ?, ?, 'confirmed', 'confirmed', 'x',"
                " 'expert:test', '2026-10-07T00:00:00Z')",
                (f"link:{aid}", aid, PEOPLE[number]),
            )
    return conn


def calls(path: Path, *models: str, full: bool = False) -> sqlite3.Connection:
    """With a plain call on days before and after, so that the records span the window."""
    around = [call(side("From", x), side("To", OWNER, owner(True)), IN, day=day)
              for x, day in ((A, 1), (B, 2), (D, 8))]  # fmt: skip
    return phone(path, {"Call": [*around, *models]}, full)


def counted(conn, op, n, channels=("call",), **more):
    (device,) = conn.execute("SELECT id FROM devices").fetchone()
    return check(conn, "message_count", person_ids=BOTH, device_ids=[device], window=ON_4TH,
                 channels=list(channels), expected_count=n, count_op=op, **more)  # fmt: skip


def absent(conn, *channels, who=BOTH):
    return check(conn, "no_contact", person_ids=who, window=ON_4TH, channels=list(channels))


def no_side_id(conn, table="calls"):
    ((rid,),) = conn.execute(
        f"SELECT id FROM {table} WHERE ts_utc LIKE '2026-03-04T13%'"  # noqa: S608
    ).fetchall()
    return rid


NAMING_BOTH = {
    "two callers": [side("From", C), side("From", A), side("To", B), OUT],
    "two callers, the other first": [side("From", A), side("From", C), side("To", B), OUT],
    "a caller with two numbers": [side("From", A, field("Identifier", D)), side("To", B), IN],
    "a second callee marked the owner": [
        side("From", B, owner(False)), side("To", OWNER, owner(True)), side("To", A), OUT],
    "two directions": [side("From", A), side("To", B), IN, OUT],
}  # fmt: skip


@pytest.mark.parametrize("full", [False, True], ids=["as imported", "if it were full"])
@pytest.mark.parametrize("record", NAMING_BOTH.values(), ids=NAMING_BOTH)
def test_a_call_with_no_side_that_names_both_holds_their_claims_open(tmp_path, record, full):
    conn = calls(tmp_path, call(*record), full=full)
    rid = no_side_id(conn)
    for result in (
        counted(conn, "eq", 0),
        counted(conn, "le", 0),
        absent(conn),
        absent(conn, "call"),
    ):
        assert result.outcome is OPEN and rid in result.detail
        assert "names both parties" not in result.detail


def test_exactly_two_stays_open_beside_a_third_that_names_both(tmp_path):
    plain = [call(side("From", A), side("To", B), IN, hour=h) for h in (15, 17)]
    conn = calls(tmp_path, call(*NAMING_BOTH["two callers"]), *plain)
    assert counted(conn, "eq", 2).outcome is OPEN
    assert counted(conn, "ge", 2).outcome is PASS  # already met


def test_who_called_whom_stays_open_beside_a_call_that_names_both(tmp_path):
    """Its record does not say which of them placed it."""
    other_way = call(side("From", B), side("To", A), IN, hour=15)
    conn = calls(tmp_path, call(*NAMING_BOTH["two callers"]), other_way)
    asked = {"person_ids": BOTH, "sent_by": ("person:a",), "window": ON_4TH, "channels": ["call"]}
    assert check(conn, "caller", **asked).outcome is OPEN


@pytest.mark.parametrize("full", [False, True], ids=["as imported", "if it were full"])
def test_a_call_with_no_side_that_names_a_stranger_beside_one_changes_nothing(tmp_path, full):
    stranger = call(side("From", C), side("From", D), side("To", B), OUT)
    conn = calls(tmp_path, stranger, full=full)
    assert counted(conn, "eq", 0).outcome is PASS
    result = absent(conn)
    assert result.outcome is (PASS if full else OPEN) and no_side_id(conn) not in result.detail


def test_without_the_list_the_checks_read_as_before(tmp_path):
    conn = calls(tmp_path, call(*NAMING_BOTH["two callers"]))
    ((payload,),) = conn.execute("SELECT payload_json FROM source_coverage").fetchall()
    kept = {k: v for k, v in json.loads(payload).items() if "written_twice" not in k}
    conn.execute("UPDATE source_coverage SET payload_json = ?", (json.dumps(kept),))
    assert counted(conn, "eq", 0).outcome is PASS


def test_the_claims_own_day_and_app_still_choose_the_call(tmp_path):
    record = NAMING_BOTH["two callers"]
    assert counted(calls(tmp_path, call(*record, day=5)), "eq", 0).outcome is PASS
    conn = calls(tmp_path, call(*record))
    assert no_side_id(conn) not in counted(conn, "eq", 0, ["call", "WhatsApp"]).detail


@pytest.mark.parametrize(("kind", "held"), [("voicemail", False), ("video", True), (None, True)])
def test_a_call_of_a_kind_the_claim_does_not_name_holds_nothing(tmp_path, kind, held):
    conn = calls(tmp_path, call(*NAMING_BOTH["two callers"]))
    rid = no_side_id(conn)
    if kind:
        conn.execute("INSERT INTO call_kinds VALUES (?, ?, ?)", (rid, kind, kind))
    assert (rid in counted(conn, "eq", 0, call_kinds=["video"]).detail) is held


@pytest.mark.parametrize(
    ("second", "held"),
    [([side("From", A)], True), ([side("From", D)], False),
     ([side("From", A), side("To", OWNER, owner(True))], True)],
    ids=["two senders", "two senders, one a stranger", "sent, with the owner among the receivers"],
)  # fmt: skip
def test_a_text_with_no_side_in_other_peoples_chat_holds_their_claims_open(tmp_path, second, held):
    """No other message of its chat names either of them, so only the list ties it to them."""

    def text(day: int, *parts: str) -> str:
        when = ts_field("TimeStamp", f"2026-03-{day:02}T13:00:00.000+00:00")
        return model("InstantMessage", field("Source", "Signal"), *parts, when,
                     field("Body", f"day {day}"), id=f"m{day}")  # fmt: skip

    def chat(name: str, *texts: str) -> str:
        inside = f'<multiModelField name="Messages" type="InstantMessage">{"".join(texts)}'
        return model("Chat", field("Source", "Signal"), field("Id", name),
                     f"{inside}</multiModelField>", id=name)  # fmt: skip

    to_owner = side("To", OWNER, owner(True))
    first = [side("From", C)] if len(second) == 1 else []
    chats = [
        chat("c1", text(1, side("From", C), to_owner, IN),
             text(4, *first, *second, side("To", B), OUT)),
        chat("c2", text(2, side("From", A), to_owner, IN)),
        chat("c3", text(8, side("From", D), to_owner, IN)),
    ]  # fmt: skip
    conn = phone(tmp_path, {"Chat": chats}, full=True)
    if not conn.execute("SELECT 1 FROM identity_links WHERE person_id = 'person:b'").fetchone():
        pytest.fail("B has no account")
    rid = no_side_id(conn, "messages")
    for result in (counted(conn, "eq", 0, ["Signal"]), absent(conn, "Signal")):
        assert result.outcome is (OPEN if held else PASS)
        assert (rid in result.detail) is held


@pytest.mark.parametrize("full", [False, True], ids=["as imported", "if it were full"])
@pytest.mark.parametrize(
    ("record", "held"),
    [([side("From", A), side("From", C), OUT], True),
     ([side("From", C), side("From", D), OUT], False),
     ([one("From", party(A, field("Identifier", C))), IN], False)],
    ids=["two callers", "two callers, neither the claim's", "received, so the owner was called"],
)  # fmt: skip
def test_a_call_with_no_side_that_names_no_one_called_may_be_to_anyone(
    tmp_path, record, held, full
):
    """As the same call with one caller (review of 10e460b9). Of a call the phone received, the
    owner is the one called."""
    conn = calls(tmp_path, call(*record), full=full)
    rid = no_side_id(conn)
    listed = json.loads(conn.execute("SELECT payload_json FROM source_coverage").fetchone()[0])
    assert (UNREAD in listed["records_with_sides_written_twice"][rid]) is (OUT in record)
    for result in (counted(conn, "eq", 0), absent(conn)):
        assert (rid in result.detail) is held
        if held or full:
            assert result.outcome is (OPEN if held else PASS)


def chats_of(path: Path, *rows: tuple, members: str | None = None) -> sqlite3.Connection:
    """An Excel sheet of one chat: (day, From, Sender, To)."""
    sheet = Workbook()
    ws = sheet.active
    ws.title = "Chats"
    ws.append(["Chat #", "Source", "Participants", "From", "Sender", "To", "Date/Time", "Body"])
    around = [(d, n, None, OWNER) for d, n in ((1, A), (1, B), (1, C), (9, D))]
    for i, (day, *sides) in enumerate((*around, *rows)):
        chat = (1, members) if day in range(2, 9) else (10 + i, None)
        when = f"3/{day}/2026 1:0{i}:00 PM(UTC+0)"
        ws.append([chat[0], "WhatsApp", chat[1], *sides, when, f"text {i}"])
    sheet.save(path / "c.xlsx")
    conn = _db()
    CellebriteExcelImporter(source_id="s").import_source(path / "c.xlsx", conn)
    return people(conn, full=True)


@pytest.mark.parametrize("members", [None, "\n".join((A, B, C, D))], ids=["no members", "members"])
@pytest.mark.parametrize("second", [None, C], ids=["one sender", "two senders"])
def test_a_message_with_two_senders_and_no_to_holds_what_one_with_one_does(
    tmp_path, second, members
):
    """To anyone, or to the chat's members (review of 10e460b9)."""
    conn = chats_of(tmp_path, (2, D, None, OWNER), (4, A, second, None), members=members)
    for result in (counted(conn, "eq", 0, ["WhatsApp"]), absent(conn, "WhatsApp")):
        assert result.outcome is not PASS


def test_the_note_beside_it_says_someone_on_it_could_not_be_read(tmp_path):
    conn = calls(tmp_path, call(side("From", A), side("From", C), OUT))
    note = written_twice_note(conn, no_side_id(conn))
    assert A in note and C in note
    assert note.endswith(f", and {UNREAD}.") and "unknown" not in note


def call_log(path: Path, head: list[str], *cells: str | None) -> sqlite3.Connection:
    """An Excel call log: a plain call before and after, and on March 4 the row of these cells."""
    sheet = Workbook()
    ws = sheet.active
    ws.title = "Call Log"
    ws.append([*head, "Direction", "Date/Time", "Duration"])
    plain = [dict.fromkeys(head) | {"Phone Number": n} for n in (A, B, C, D)]
    for day, row in zip((1, 1, 1, 20), plain, strict=True):
        ws.append([*row.values(), "Incoming", f"3/{day}/2026 1:00:00 PM(UTC+0)", "00:01:00"])
    ws.append([*cells, "3/4/2026 1:00:00 PM(UTC+0)", "00:01:00"])
    sheet.save(path / "l.xlsx")
    conn = _db()
    CellebriteExcelImporter(source_id="s").import_source(path / "l.xlsx", conn)
    people(conn, full=True)
    own = ("acct:own", "s", "x", "dev:s", "unknown", OWNER, None)
    conn.execute("INSERT INTO accounts VALUES (?, ?, ?, ?, ?, ?, ?)", own)
    return conn


def test_a_call_with_no_direction_lists_who_a_further_callee_names(tmp_path):
    """Review of ffc42fde: B was in no list, and "no contact" with A passed over the call."""
    conn = call_log(tmp_path, ["To", "Callee", "Phone Number"], None, B, A, None)
    rid = no_side_id(conn)
    assert B in written_twice_note(conn, rid) and A in written_twice_note(conn, rid)
    assert absent(conn).outcome is OPEN and rid in absent(conn).detail


@pytest.mark.parametrize("callee", [None, A, B])
def test_a_person_a_further_parties_column_names_is_listed_beside_a_callee(tmp_path, callee):
    head = ["To", "Callee", "Phone Number", "Parties"]
    conn = call_log(tmp_path, head, None, callee, A, C, "Outgoing")
    result = absent(conn, who=["person:owner", "person:c"])
    assert result.outcome is OPEN and no_side_id(conn) in result.detail


def test_someone_on_either_side_does_not_say_who_the_phone_called(tmp_path):
    """The call names no callee, so B may have placed it to the phone's owner."""
    several = many("Parties", [party(B, field("Role", "General"))])
    caller = many("Parties", [party(C, field("Role", "From")), party(C, field("Role", "From"))])
    conn = calls(tmp_path, call(side("From", C), caller, several, IN), full=True)
    asked = {"person_ids": ["person:owner", "person:b"], "window": ON_4TH, "channels": ["call"]}
    result = check(conn, "no_contact", called_by=["person:b"], **asked)
    assert result.outcome is OPEN and no_side_id(conn) in result.detail
    assert group_call_note(conn, no_side_id(conn)).endswith(f", and {UNREAD}.")
