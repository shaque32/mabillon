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

from core.contracts import CheckOutcome
from core.ingest.ufdr import UfdrImporter
from eval.synthetic.ufdr import field, model, one, report_xml, ts_field, write_package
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
    if full:  # no UFDR is one today: what the check would say if it were
        conn.execute("UPDATE sources SET fidelity = 'full_extraction'")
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
