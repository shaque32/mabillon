"""Messages the checks never take as more than they say: one with no words and no attachment is
no message for a count or an absence, one the phone does not show as sent never dates a claim,
and a sent MMS whose export writes one receiver may have gone to others too
(docs/ingest/leapp.md, docs/ingest/sides.md). Invented data."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest

from core.contracts import CheckOutcome
from core.ingest.leapp import LeappImporter
from core.ingest.ufdr import UfdrImporter
from core.report.html import MORE_RECEIVERS as MAY_HAVE_GONE
from core.report.html import held_message_note
from eval.synthetic.leapp import Lava
from eval.synthetic.ufdr import field, many, model, one, party, report_xml, ts_field, write_package
from tests.checks.helpers import check, stipulate, window
from tests.test_sides_table import _db

PASS, FAIL, OPEN = CheckOutcome.PASS, CheckOutcome.FAIL, CheckOutcome.INCONCLUSIVE
OWNER, DIAZ, REYES = "+19195550100", "+19195550111", "+19195550122"
ON_4TH = window(datetime(2026, 3, 4), datetime(2026, 3, 5), "March 4", tz="UTC")
WHO = ["person:owner", "person:diaz"]


def imported(path: Path, lv: Lava) -> sqlite3.Connection:
    """The owner's phone, Diaz's and Reyes's numbers linked to them."""
    conn = _db()
    LeappImporter(source_id="s").import_source(lv.write_zip(path / "p.zip"), conn)
    return linked(conn)


def linked(conn: sqlite3.Connection) -> sqlite3.Connection:
    ((device,),) = conn.execute("SELECT id FROM devices").fetchall()
    stipulate(conn, "person:owner", "Owner", device)
    for person, number in (("person:diaz", DIAZ), ("person:reyes", REYES)):
        conn.execute("INSERT INTO persons VALUES (?, ?, 'expert:test')", (person, person))
        for (aid,) in conn.execute(
            "SELECT id FROM accounts WHERE identifier = ?", (number,)
        ).fetchall():
            conn.execute(
                "INSERT INTO identity_links VALUES (?, ?, ?, 'confirmed', 'confirmed', 'x',"
                " 'expert:test', '2026-10-07T00:00:00Z')",
                (f"link:{aid}", aid, person),
            )
    return conn


def text(n: int, day: int, body: str = "hi", frm: str = DIAZ, **more: Any) -> dict[str, Any]:
    return {"Message Timestamp": f"2026-03-{day:02}T13:{n:02}:00Z", "From Me": "0", "Sender": frm,
            "Message": body, "Chat ID": frm, "Chat Contact ID": frm, "Chat Participants": frm,
            "Message Row ID": str(n), "Destination Caller ID": OWNER, **more}  # fmt: skip


def iphone(path: Path, *rows: dict[str, Any]) -> sqlite3.Connection:
    """With a message days before and after, so that the records span the window."""
    lv = Lava()
    for r in (text(50, 1), text(51, 8), *rows):
        lv.add("sms", **r)
    return imported(path, lv)


def counted(conn: sqlite3.Connection, op: str, n: int, **more: Any):  # noqa: ANN201
    (device,) = conn.execute("SELECT id FROM devices").fetchone()
    said = {"channels": ["Native Messages"], **more}
    return check(conn, "message_count", person_ids=WHO, device_ids=[device], window=ON_4TH,
                 expected_count=n, count_op=op, **said)  # fmt: skip


def absent(conn: sqlite3.Connection):  # noqa: ANN201
    return check(conn, "no_contact", person_ids=WHO, window=ON_4TH, channels=["Native Messages"])


# ---------------------------------------------------------------- no words, no attachment

NOTHING = [{"body": ""}, {"body": " \n"}, {"body": "\ufffc"}]
SOMETHING = [
    {"body": "", "Attachment Name": "a.jpg"},
    {"body": "\ufffc", "Attachment Name": "a.jpg"},
    {"body": "."},
    {"body": "👍"},
]


@pytest.mark.parametrize("row", NOTHING)
def test_a_row_with_no_words_and_no_attachment_is_no_message(tmp_path: Path, row: dict) -> None:
    conn = iphone(tmp_path, text(1, 4, "one"), text(2, 4, **row))
    (empty,) = (i for (i,) in conn.execute("SELECT id FROM messages") if i.endswith("=2"))
    for op, n, want in (("ge", 1, PASS), ("ge", 2, OPEN), ("eq", 1, OPEN), ("eq", 2, OPEN),
                        ("le", 1, OPEN), ("le", 0, FAIL)):  # fmt: skip
        r = counted(conn, op, n)
        assert r.outcome is want, (op, n, r.detail)
        assert empty not in r.record_ids  # never given as one of the messages counted
        assert "no words and no attachment stored" in r.detail
        assert empty in r.detail


@pytest.mark.parametrize("row", NOTHING)
def test_it_shows_no_contact_and_does_not_rule_it_out(tmp_path: Path, row: dict) -> None:
    r = absent(iphone(tmp_path, text(2, 4, **row)))
    assert r.outcome is OPEN
    assert "no words and no attachment stored" in r.detail
    assert absent(iphone(tmp_path / "..", text(2, 5, **row))).outcome is PASS  # another day


def ufdr(path: Path, *messages: tuple[str, str, str, str, str | None], **ids: str):  # noqa: ANN201
    """Chats of one package, each message (app, from, to, day, words) in a chat of its own."""
    chats = []
    span = [("WhatsApp", DIAZ, OWNER, day, "hi") for day in ("01", "08")]
    for n, (app, frm, to, day, body) in enumerate((*span, *messages)):
        names = [party(x, None, x == OWNER) for x in (frm, to)]
        said = field("Body", body) if body else ""
        when = ts_field("TimeStamp", f"2026-03-{day}T13:{n:02}:00Z") if day else ""
        held = model("InstantMessage", field("Source", app), one("From", names[0]),
                     many("To", [names[1]]), said, when,
                     id=ids.get(f"m{n - 2}", f"id{n}"))  # fmt: skip
        chats.append(model("Chat", field("Source", app), field("Id", f"c{n}"),
                           many("Participants", names),
                           many("Messages", [held], "InstantMessage")))  # fmt: skip
    conn = _db()
    UfdrImporter(source_id="s").import_source(
        write_package(path / "p.ufdr", report_xml({"Chat": chats})), conn
    )
    conn.execute("UPDATE sources SET fidelity = 'full_extraction', extraction_type = 'file_system'")
    return linked(conn)


ONE_TEXT = ("WhatsApp", DIAZ, OWNER, "04", "one")
FITS = {
    "in the window": ("WhatsApp", DIAZ, OWNER, "04", None),
    "no time": ("WhatsApp", DIAZ, OWNER, "", None),
}
RULED_OUT = {
    "another app": ("Signal", DIAZ, OWNER, "04", None),
    "another chat": ("WhatsApp", REYES, OWNER, "04", None),
    "another day": ("WhatsApp", DIAZ, OWNER, "05", None),
    "the other direction": ("WhatsApp", OWNER, DIAZ, "04", None),
}


@pytest.mark.parametrize("row", [*FITS, *RULED_OUT])
def test_an_empty_row_holds_a_count_open_only_where_it_may_belong(tmp_path: Path, row: str) -> None:
    """Diaz sent the owner one WhatsApp message on March 4, beside one empty row."""
    conn = ufdr(tmp_path, ONE_TEXT, FITS.get(row) or RULED_OUT[row])
    said = {"channels": ["WhatsApp"], "sent_by": ["person:diaz"]}
    for op in ("eq", "le"):
        r = counted(conn, op, 1, **said)
        assert r.outcome is (OPEN if row in FITS else PASS), (op, r.detail)
    assert counted(conn, "ge", 1, **said).outcome is PASS


@pytest.mark.parametrize("row", [*FITS, *RULED_OUT])
def test_an_empty_row_holds_an_absence_open_only_where_it_may_belong(
    tmp_path: Path, row: str
) -> None:
    """The claim names no direction, so an empty row either way may be the contact."""
    conn = ufdr(tmp_path, FITS.get(row) or RULED_OUT[row])
    r = check(conn, "no_contact", person_ids=WHO, window=ON_4TH, channels=["WhatsApp"])
    fits = row in FITS or row == "the other direction"
    assert r.outcome is (OPEN if fits else PASS), r.detail


def test_two_messages_under_one_record_id_hold_a_count_open(tmp_path: Path) -> None:
    """docs/ingest/ufdr.md: the second says other words, so both are kept and either may be the
    record."""
    two = (ONE_TEXT, ("WhatsApp", DIAZ, OWNER, "04", "two"))
    said = {"channels": ["WhatsApp"]}
    assert counted(ufdr(tmp_path, *two), "eq", 2, **said).outcome is PASS
    conn = ufdr(tmp_path, *two, m0="x", m1="x")
    for op, n in (("eq", 1), ("eq", 2), ("le", 1), ("ge", 2)):
        assert counted(conn, op, n, **said).outcome is OPEN, (op, n)


def test_two_calls_that_may_be_one_hold_a_count_of_calls_open(tmp_path: Path) -> None:
    """iLEAPP rows with one call id and one other party, minutes apart; two ids are two calls."""
    for ids, want in (("ab", PASS), ("aa", OPEN)):
        lv = Lava()
        for r in (text(50, 1), text(51, 8)):
            lv.add("sms", **r)
        for n, call_id in enumerate(ids):
            lv.add("whatsAppCallHistory", **{
                "Starting Timestamp": f"2026-03-04T13:{n * 5:02}:00Z", "Duration H:M:S": "0:02:00",
                "Direction": "Outgoing", "Contact ID": f"{DIAZ[1:]}@s.whatsapp.net",
                "Missed": "No", "Call ID": call_id})  # fmt: skip
        conn = imported(tmp_path, lv)
        for (aid,) in conn.execute("SELECT id FROM accounts WHERE app = 'WhatsApp'").fetchall():
            conn.execute(
                "INSERT INTO identity_links VALUES (?, ?, 'person:diaz', 'confirmed', 'confirmed',"
                " 'x', 'expert:test', '2026-10-07T00:00:00Z')", (f"link:{aid}", aid)
            )  # fmt: skip
        r = counted(conn, "ge", 2, channels=["call", "WhatsApp"])
        assert r.outcome is want, r.detail
        assert ("possible copy" in r.detail) == (want is OPEN)


def test_two_messages_under_one_record_id_and_an_absence(tmp_path: Path) -> None:
    """The second names Diaz and the first Reyes: main dropped the second and passed."""
    to = [("WhatsApp", x, OWNER, "04", "one") for x in (REYES, DIAZ)]
    conn = ufdr(tmp_path, *to, m0="x", m1="x")
    r = check(conn, "no_contact", person_ids=WHO, window=ON_4TH, channels=["WhatsApp"])
    assert r.outcome is not PASS


@pytest.mark.parametrize("row", SOMETHING)
def test_a_photo_or_a_mark_alone_is_a_message(tmp_path: Path, row: dict) -> None:
    conn = iphone(tmp_path, text(1, 4, **row))
    assert counted(conn, "eq", 1).outcome is PASS
    assert absent(conn).outcome is FAIL


# ---------------------------------------------------------------- not shown as sent


def test_an_unsent_message_never_dates_a_claim(tmp_path: Path) -> None:
    out = {"From Me": "1", "Sender": None}
    for sent, want in (("Yes", PASS), ("", OPEN)):
        conn = iphone(tmp_path, text(1, 4, "got the money", **{**out, "Message Sent": sent}))
        for who in (WHO, ["person:diaz"], []):
            r = check(conn, "record_time", person_ids=who, window=ON_4TH,
                      quoted_text="got the money")  # fmt: skip
            assert r.outcome is want, (sent, who, r.detail)
        assert absent(conn).outcome is (FAIL if sent else OPEN)
        assert counted(conn, "ge", 1).outcome is want


@pytest.mark.parametrize("kind", ["fs", "tar", "zip", "gz", "tgz", "file", "itunes", "raw", ""])
def test_only_a_whole_file_system_shows_no_contact(tmp_path: Path, kind: str) -> None:
    """LEAPP run on one file, such as the message database without the log beside it that holds
    its newest messages, is no extraction of the phone (docs/ingest/leapp.md)."""
    lv = Lava()
    lv.input_type = kind
    for r in (text(50, 1), text(51, 8), text(52, 4, frm=REYES)):
        lv.add("sms", **r)
    conn = imported(tmp_path, lv)
    whole = kind in ("fs", "tar", "zip", "gz", "tgz")
    assert absent(conn).outcome is (PASS if whole else OPEN)
    assert counted(conn, "le", 1).outcome is (PASS if whole else OPEN)
    ((fidelity, taken),) = conn.execute("SELECT fidelity, extraction_type FROM sources")
    assert (fidelity == "full_extraction", taken == "file_system") == (whole, whole)


def test_an_unsent_message_never_passes_a_weekday(tmp_path: Path) -> None:
    out = {"From Me": "1", "Sender": None}
    friday = window(datetime(2026, 3, 6), datetime(2026, 3, 7), "Friday, March 6", tz="UTC")
    for sent, want in (("Yes", PASS), ("", OPEN)):
        conn = iphone(tmp_path, text(1, 4, "see you friday", **{**out, "Message Sent": sent}))
        conn.execute("UPDATE devices SET timezone = 'UTC'")
        r = check(conn, "weekday_date", window=friday, quoted_text="see you friday")
        assert r.outcome is want, (sent, r.detail)


WORDS, AT = "see you friday", "2026-03-04T13:10:00Z"
KEY = "messages_not_shown_as_sent"


def from_ufdr(path: Path, *fields: tuple[str, str]) -> sqlite3.Connection:
    """One WhatsApp message from the owner to Diaz with these fields."""
    sides = [party(OWNER, None, True), party(DIAZ, None, False)]
    held = model("InstantMessage", field("Source", "WhatsApp"), one("From", sides[0]),
                 many("To", [sides[1]]), field("Body", WORDS), ts_field("TimeStamp", AT),
                 *(field(k, v) for k, v in fields), id="m1")  # fmt: skip
    chat = model(
        "Chat",
        field("Source", "WhatsApp"),
        field("Id", "c1"),
        many("Participants", sides),
        many("Messages", [held], "InstantMessage"),
    )
    conn = _db()
    UfdrImporter(source_id="s").import_source(
        write_package(path / "p.ufdr", report_xml({"Chat": [chat]})), conn
    )
    return linked(conn)


def from_leapp(path: Path, tool: str, table: str, **row: Any) -> sqlite3.Connection:
    lv = Lava(leapp=tool)
    lv.add(table, **row)
    return imported(path, lv)


SMS = {"Date": AT, "Address": DIAZ, "Body": WORDS, "MSG ID": "6", "Thread ID": "2"}
MMS = {"Date": AT, "To Address": DIAZ, "Body": WORDS, "MSG ID": "7", "Thread ID": "2"}
TEXT = {"Message Timestamp": AT, "Message": WORDS, "Chat ID": DIAZ, "Chat Participants": DIAZ,
        "Message Row ID": "1", "Destination Caller ID": OWNER}  # fmt: skip
GOOGLE = {"Message Timestamp": AT, "Message": WORDS, "Conversation ID": "1"}
APP = {"Timestamp": AT, "Message": WORDS, "Chat ID": "7"}
FLAGS, DUE = "Media and Action Details", "Metadata Field 226 (scheduled time, observed)"
OUT = {**APP, "Direction": "Outgoing"}


def state(table: str, cell: str, value: str) -> tuple[Any, ...]:
    return ("iLEAPP", table, {**OUT, cell: value})


# each message is one that never left, or whose record does not say whether it did
STATE_OPEN: dict[str, tuple[Any, ...]] = {
    **{f"ufdr {word}, Incoming": (("Status", word), ("Direction", "Incoming"))
       for word in ("Draft", "Failed", "Outbox", "Scheduled", "Unsent", "Not sent")},
    "ufdr Drafts, two directions": (
        ("Folder", "Drafts"), ("Direction", "Incoming"), ("Direction", "Outgoing")),
    "ufdr type Draft, Inbox": (("Type", "Draft"), ("Direction", "Outgoing"), ("Folder", "Inbox")),
    "ufdr both ways": (("Folder", "Sent"), ("Direction", "Incoming")),
    "ufdr Out Box, Incoming": (("Folder", "Out Box"), ("Direction", "Incoming")),
    "sms blank": ("ALEAPP", "get_sms_mms", {**SMS, "Type": ""}),
    "sms spaces": ("ALEAPP", "get_sms_mms", {**SMS, "Type": "  "}),
    "sms missing": ("ALEAPP", "get_sms_mms", SMS),
    "sms Draft": ("ALEAPP", "get_sms_mms", {**SMS, "Type": "Draft"}),
    "mms blank": ("ALEAPP", "get_sms_mms_mms", {**MMS, "Direction": ""}),
    "mms missing": ("ALEAPP", "get_sms_mms_mms", {**MMS, "From Address": OWNER}),
    "google blank": ("ALEAPP", "get_googleMessages", {**GOOGLE, "Direction": ""}),
    "google Draft": ("ALEAPP", "get_googleMessages", {**GOOGLE, "Direction": "Draft"}),
    "iphone blank": ("iLEAPP", "sms", {**TEXT, "From Me": ""}),
    "app blank": ("iLEAPP", "telegramMessages", {**APP, "Direction": ""}),
    **{f"telegram {said}": state("telegramMessages", FLAGS, said) for said in (
        "Message flags: Unsent", "Message flags: Failed", "Message flags: Sending",
        "Media: photo\nMessage flags: Muted, Sending",
        "Message namespace: 4 (ScheduledLocal)", "Message namespace: 3 (ScheduledCloud)",
        "Message namespace: 5 (QuickReplyCloud)", "Message namespace: 6 (QuickReplyLocal)",
        "Media: photo; Message namespace: 5 (QuickReplyCloud); Message flags: Muted",
        "Media: photo; Message flags: Muted, Unsent; File: a.jpg", "Message namespace: 7",
        "Message namespace: 6", "Message namespace: 12", "Message namespace: 1 (QuickReplyLocal)",
        "Message namespace: Drafts")},
    "whatsapp later": state("whatsAppMessages", DUE, "2026-03-05T09:00:00Z"),
    "whatsapp later, a number": state("whatsAppMessages", DUE, "1772701200"),
    "whatsapp not read": state("whatsAppMessages", DUE, "tomorrow"),
}  # fmt: skip
STATE_SENT: dict[str, tuple[Any, ...]] = {
    "ufdr Sent": (("Status", "Sent"), ("Folder", "Sent"), ("Direction", "Outgoing")),
    "sms Sent": ("ALEAPP", "get_sms_mms", {**SMS, "Type": "Sent"}),
    "mms Sent": ("ALEAPP", "get_sms_mms_mms", {**MMS, "Direction": "Sent"}),
    "iphone": ("iLEAPP", "sms", {**TEXT, "From Me": "1", "Message Sent": "Yes"}),
    "app incoming": ("iLEAPP", "telegramMessages",
                     {**APP, "Direction": "Incoming", FLAGS: "Message flags: Incoming"}),
    "telegram": state("telegramMessages", FLAGS, "Message namespace: 0 (Cloud)"),
    **{f"telegram {said}": state("telegramMessages", FLAGS, said) for said in (
        "Message namespace: 1 (Local)", "Message namespace: 2 (SecretIncoming)",
        "Media: photo; Message namespace: 1 (Local); Message flags: Muted; File: failed.jpg")},
    "telegram file": state("telegramMessages", FLAGS, "File: Unsent draft.pdf"),
    "telegram, empty": state("telegramMessages", FLAGS, ""),
    "whatsapp": ("iLEAPP", "whatsAppMessages", OUT),
    "whatsapp, sent when due": state("whatsAppMessages", DUE, "2026-03-04T13:10:00Z"),
    "whatsapp, due before": state("whatsAppMessages", DUE, "2026-03-04 09:00:00+00:00"),
}  # fmt: skip


@pytest.mark.parametrize("name", [*STATE_OPEN, *STATE_SENT])
def test_only_a_message_that_went_out_dates_a_claim(tmp_path: Path, name: str) -> None:
    held = name in STATE_OPEN
    case = STATE_OPEN[name] if held else STATE_SENT[name]
    if name.startswith("ufdr"):
        conn = from_ufdr(tmp_path, *case)
    else:
        conn = from_leapp(tmp_path, case[0], case[1], **case[2])
    conn.execute("UPDATE devices SET timezone = 'UTC'")
    ((mid, way, sender),) = conn.execute("SELECT id, direction, sender_account_id FROM messages")
    ((payload,),) = conn.execute("SELECT payload_json FROM source_coverage").fetchall()
    cov = json.loads(payload)
    assert (mid in (cov.get(KEY) or {})) is held
    assert cov["counts"].get(KEY, 0) == held
    assert bool(held_message_note(conn, mid).replace(MAY_HAVE_GONE, "")) is held
    if held:
        assert (way, sender) == ("unknown", None)
    friday = window(datetime(2026, 3, 6), datetime(2026, 3, 7), "Friday, March 6", tz="UTC")
    for r in (check(conn, "record_time", person_ids=[], window=ON_4TH, quoted_text=WORDS),
              check(conn, "weekday_date", window=friday, quoted_text=WORDS)):  # fmt: skip
        assert r.outcome is (OPEN if held else PASS), r.detail
        assert not (held and " sent 2026" in r.detail), r.detail
        assert not held or "not shown as sent" in r.detail
    for who in (["person:diaz"], WHO) if held else ():
        r = check(conn, "record_time", person_ids=who, window=ON_4TH, quoted_text=WORDS)
        assert r.outcome is OPEN, (who, r.detail)


# ---------------------------------------------------------------- one receiver of several


def mms(
    day: int, direction: str = "Sent", other: str = REYES, body: str = "party at six"
) -> dict[str, Any]:
    frm, to = (OWNER, other) if direction == "Sent" else (other, None)
    return {"Date": f"2026-03-{day:02}T13:00:00Z", "Direction": direction, "From Address": frm,
            "Body": body, "MSG ID": f"{day}", "Thread ID": "2", "To Address": to}  # fmt: skip


def android(path: Path, *rows: dict[str, Any]) -> sqlite3.Connection:
    lv = Lava(leapp="ALEAPP")
    for n, day in ((1, 1), (2, 8)):
        lv.add("get_sms_mms", **{"Date": f"2026-03-{day:02}T13:00:00Z", "Type": "Received",
               "Address": DIAZ, "Body": f"text {n}", "MSG ID": f"{n}",
               "Thread ID": "2"})  # fmt: skip
    # a sent MMS names the phone's own line, so that the owner has an account
    for r in (mms(1), mms(8), *rows):
        lv.add("get_sms_mms_mms", **r)
    return imported(path, lv)


ONE = "may leave out others"


def test_a_sent_mms_to_another_may_have_gone_to_the_party_too(tmp_path: Path) -> None:
    conn = android(tmp_path, mms(4))
    r = absent(conn)
    assert r.outcome is OPEN and ONE in r.detail, r.detail
    for op, n, want in (("eq", 0, OPEN), ("le", 0, OPEN), ("ge", 1, OPEN)):
        r = counted(conn, op, n)
        assert r.outcome is want, (op, n, r.detail)
        assert ONE in r.detail


def test_a_sent_mms_whose_sender_is_not_written_holds_the_same(tmp_path: Path) -> None:
    """ALEAPP writes a placeholder for the phone's own line where the phone stored none."""
    conn = android(tmp_path, {**mms(4), "From Address": "insert-address-token"})
    r = absent(conn)
    assert r.outcome is OPEN, r.detail
    for more in ({}, {"sent_by": ["person:owner"]}):
        for op in ("eq", "le"):
            r = counted(conn, op, 0, **more)
            assert r.outcome is OPEN, (op, r.detail)
    assert (
        absent(android(tmp_path, {**mms(5), "From Address": "insert-address-token"})).outcome
        is PASS
    )


def test_the_phones_own_mms_is_never_the_other_partys(tmp_path: Path) -> None:
    """ "Diaz sent no messages": the phone's owner sent the MMS, whether or not it says so."""
    for to in (DIAZ, REYES):
        mine = {**mms(4, other=to), "From Address": "insert-address-token"}
        for op, channel in (("eq", "Native Messages"), ("le", "Native Messages"), ("eq", "sms")):
            r = counted(android(tmp_path, mine), op, 0, sent_by=["person:diaz"], channels=[channel])
            assert r.outcome is PASS, (to, op, channel, r.detail)


@pytest.mark.parametrize("frm", ["insert-address-token", None])
@pytest.mark.parametrize("way", ["Draft", "Outbox", "Failed"])
def test_a_draft_on_the_phone_is_never_the_other_partys(
    tmp_path: Path, way: str, frm: str | None
) -> None:
    """The phone wrote it, though nothing shows it was sent."""
    conn = android(tmp_path, {**mms(4), "Direction": way, "From Address": frm})
    assert counted(conn, "eq", 0, sent_by=["person:diaz"]).outcome is PASS
    assert counted(conn, "eq", 0, sent_by=["person:owner"]).outcome is OPEN


@pytest.mark.parametrize("way", ["Draft", "Outbox", "Failed"])
def test_an_unsent_mms_that_names_a_sender_stays_open(tmp_path: Path, way: str) -> None:
    conn = android(tmp_path, {**mms(4), "Direction": way, "From Address": DIAZ})
    assert counted(conn, "eq", 0, sent_by=["person:diaz"]).outcome is OPEN


def test_an_mms_whose_way_is_not_written_may_be_the_other_partys(tmp_path: Path) -> None:
    """Its From names Diaz, but with no direction no sender is stored: never passed over."""
    for way in ("", "Unknown"):
        conn = android(
            tmp_path, {**mms(4, "Received", DIAZ), "Direction": way, "To Address": REYES}
        )
        r = counted(conn, "eq", 0, sent_by=["person:diaz"])
        assert r.outcome is OPEN, (way, r.detail)


def test_a_received_mms_from_another_is_no_message_to_the_party(tmp_path: Path) -> None:
    conn = android(tmp_path, mms(4, "Received"))
    assert absent(conn).outcome is PASS
    assert ONE not in counted(conn, "eq", 0).detail


def test_an_mms_that_names_both_is_contact(tmp_path: Path) -> None:
    conn = android(tmp_path, mms(4, other=DIAZ))
    assert absent(conn).outcome is FAIL
    assert counted(conn, "eq", 1).outcome is PASS


def test_a_time_or_sender_claim_on_a_group_mms_does_not_fail_for_its_unnamed_receiver(
    tmp_path: Path,
) -> None:
    """ "The owner sent "party at six" to Diaz on March 4", and the export names only Reyes."""
    # the same words went to Diaz alone on another day: that copy is not shown to be the claim's
    conn = android(tmp_path, mms(4), mms(6, other=DIAZ))
    r = check(conn, "record_time", person_ids=WHO, window=ON_4TH, quoted_text="party at six")
    assert r.outcome is OPEN and ONE in r.detail, r.detail
    r = check(conn, "sender", person_ids=["person:owner"], quoted_text="party at six")
    assert r.outcome is PASS, r.detail  # who sent it does not rest on the receiver
