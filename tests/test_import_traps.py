"""Known import traps found on the three public Cellebrite Reader 7.48 test-phone packages
(Hickman Android 12, Android 13, iOS 15.3.1; Digital Corpora), each rebuilt here as a synthetic
package with the same shape. Each test failed before its fix (plan: baker/plans/
ingestion-solid.md in project files).

1. A call the package writes as Direction 'Incoming' with Status 'Missed', 'Rejected' or
   'NotEstablishedUnknownReason' imported as an answered incoming call (Android 13: 63 of its
   101 phone calls).
2. A phone text held twice imported as two messages, so a count could hold one message twice:
   Google Messages' copy of a message-store row (Android 13: 159), and the same message id in
   two chats (iOS 15: 30). A copy whose text differs (an MMS store row with its emoji written
   '????') was not even a look-alike to the count check.
"""

from __future__ import annotations

import itertools
import json
import sqlite3
from pathlib import Path

import pytest

from core.contracts import CallDirection
from core.db import apply_schema
from core.ingest import ufdr_check
from core.ingest.cellebrite_common import stated_call_direction
from core.ingest.ufdr import UfdrImporter, _row
from eval.synthetic.ufdr import (
    field,
    many,
    model,
    one,
    party,
    report_xml,
    ts_field,
    write_package,
)

OWNER = ("+15550100001", None, True)
SAM = ("+15550100003", "Sam", False)
T = "2026-03-05T21:31:00.000-05:00"


def _db() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    conn.execute("PRAGMA foreign_keys = ON")
    apply_schema(conn)
    return conn


def _call(direction: str | None, status: str | None, kind: str | None = None) -> str:
    """A phone call as a Reader 7.48 package writes it: Direction, then Status."""
    caller, callee = (OWNER, SAM) if direction in ("Outgoing", "Dialed") else (SAM, OWNER)
    return model(
        "Call",
        field("Direction", direction),
        field("Type", kind),
        field("Status", status),
        ts_field("TimeStamp", T),
        field("Duration", "00:00:00", "TimeSpan"),
        many("Parties", [party(*caller, role="From"), party(*callee, role="To")]),
    )


# (Direction, Status, Type) as written -> direction Mabillon stores
CALLS = [
    (("Incoming", "Missed", None), "missed"),
    (("Incoming", "Rejected", None), "missed"),
    (("Incoming", "NotEstablishedUnknownReason", None), "missed"),
    (("Incoming", "Established", None), "incoming"),
    (("Incoming", None, None), "incoming"),
    (("Incoming", None, "Missed"), "missed"),
    (("Outgoing", "NotEstablishedUnknownReason", None), "outgoing"),
    (("Outgoing", "Missed", None), "outgoing"),  # the phone placed it
    (("Outgoing", "Established", None), "outgoing"),
    (("Unknown", "Voicemail", None), "unknown"),
    # no Incoming direction: it could be an outgoing call the other side declined
    (("Unknown", "Rejected", None), "unknown"),
]


@pytest.fixture
def calls_package(tmp_path: Path) -> Path:
    xml = report_xml({"Call": [_call(d, s, k) for (d, s, k), _want in CALLS]})
    return write_package(tmp_path / "calls.ufdr", xml)


def test_an_unanswered_incoming_call_imports_as_missed(calls_package):
    conn = _db()
    UfdrImporter(source_id="u1").import_source(calls_package, conn)
    got = dict(conn.execute("SELECT locator, direction FROM calls"))
    want = {f"Call[{i}]": w for i, (_written, w) in enumerate(CALLS, start=1)}
    assert got == want
    # the caller of a missed call is the other side, never the phone
    (frm,) = conn.execute("SELECT from_account_id FROM calls WHERE locator = 'Call[1]'").fetchone()
    assert frm == "acct:u1:unknown:+15550100003"


def test_ufdr_check_reads_the_status_on_its_own_and_agrees(calls_package):
    d = ufdr_check.run(calls_package).shareable
    assert d["imported"] and d["differences"] == 0
    (check,) = [c for c in d["checks"] if c["record"] == "calls" and c["check"] == "direction"]
    # 'Unknown' is not a stated direction, so those two are not compared
    assert check["compared"] == len(CALLS) - 2 and check["differ"] == 0


@pytest.mark.parametrize(
    ("values", "want"),
    [
        ({"direction": "Incoming", "status": "Not Established"}, CallDirection.MISSED),
        ({"direction": "Incoming", "status": "not_answered"}, CallDirection.MISSED),
        ({"direction": "Incoming", "status": "Declined"}, CallDirection.MISSED),
        ({"direction": "Incoming", "status": "Connected"}, CallDirection.INCOMING),
        ({"type": "Rejected"}, None),  # no Incoming direction: not guessed
        ({"type": "Incoming", "status": "Missed"}, CallDirection.MISSED),
        ({"direction": "Dialed", "status": "Missed"}, CallDirection.OUTGOING),
        ({"status": "Established"}, None),
    ],
)
def test_the_shared_mapper_reads_an_unanswered_status(values, want):
    """Excel and AXIOM imports use the same mapper (core/ingest/cellebrite_common.py)."""
    direction, _unmapped = stated_call_direction(_row("Call[1]", values, {}))
    assert direction == want


# ---------------------------------------------------------------- 2. texts held twice

JO = ("+15550100002", "Jo", False)
_ids = itertools.count(1)


def _text(
    body: str,
    ts: str,
    ident: str | None = None,
    kind: str = "Sms",
    frm=JO,
    to=(OWNER,),
    folder: str = "Inbox",
    **extra: str,
) -> str:
    return model(
        "InstantMessage",
        field("Source", "Native Messages"),
        one("From", party(*frm)) if frm else "",
        many("To", [party(*p) for p in to]),
        field("Body", body),
        field("Identifier", ident),
        ts_field("TimeStamp", ts),
        field("Type", kind),
        field("Folder", folder),
        id=f"m{next(_ids)}",
        **extra,
    )


def _native_chat(
    key: str, *messages: str, app: str = "Native Messages", members: tuple = (OWNER, JO)
) -> str:
    return model(
        "Chat",
        field("Source", app),
        field("Id", key),
        many("Participants", [party(*m) for m in members]),
        many("Messages", messages, "InstantMessage"),
        id=f"c{next(_ids)}",
    )


def _import(tmp_path: Path, *chats: str) -> tuple[sqlite3.Connection, Path, dict]:
    path = write_package(tmp_path / "texts.ufdr", report_xml({"Chat": list(chats)}))
    conn = _db()
    UfdrImporter(source_id="u1").import_source(path, conn)
    (payload,) = conn.execute("SELECT payload_json FROM source_coverage").fetchone()
    return conn, path, json.loads(payload)


def _bodies(conn: sqlite3.Connection) -> list[tuple[str, str]]:
    return conn.execute("SELECT locator, body FROM messages ORDER BY locator").fetchall()


T1 = "2022-11-08T19:13:49.316+00:00"
T1B = "2022-11-08T19:13:49.317+00:00"


def test_a_google_messages_copy_of_a_store_sms_is_imported_once(tmp_path):
    """Android 13 shape: the store row (no Identifier) in one chat, Google Messages' copy
    (content://sms/48) in another chat with the same Id, a millisecond apart."""
    conn, path, p = _import(
        tmp_path,
        _native_chat("53", _text("How are you?", T1B, "content://sms/48")),
        _native_chat("53", _text("How are you?", T1B)),
    )
    assert _bodies(conn) == [("Chat[1]/Messages[1]", "How are you?")]
    assert p["ufdr"]["held_twice"] == {"Chat[2]/Messages[1]": "Chat[1]/Messages[1]"}
    assert p["counts"]["messages_held_twice_imported_once"] == 1
    (chat,) = [t for t in p["tables"] if t["name"] == "Chat"]
    assert chat["rows_skipped"] == {"held_twice": 1}
    assert chat["rows_imported"] == 1 and chat["rows_read"] == 2
    d = ufdr_check.run(path).shareable
    assert d["differences"] == 0
    (held,) = [c for c in d["checks"] if c["check"] == "held_twice"]
    assert held["compared"] == 1 and held["differ"] == 0


def test_the_same_number_written_two_ways_is_still_one_copy(tmp_path):
    """The store writes '9195550100', Google Messages '+19195550100' (Android 13)."""
    jo10 = ("5550100002", "Jo", False)
    conn, _path, p = _import(
        tmp_path,
        _native_chat(
            "55",
            _text("I know. Lol.", T1, frm=None, to=(jo10,), folder="Sent"),
            _text("I know. Lol.", T1, "content://sms/52", frm=None, to=(JO,), folder="Sent"),
        ),
    )
    assert len(_bodies(conn)) == 1 and len(p["ufdr"]["held_twice"]) == 1


def test_the_same_message_id_in_two_chats_is_imported_once(tmp_path):
    """iOS 15 shape: each iMessage in two chats, the same GUID, a tenth of a second apart."""
    guid = "FCC6E2AA-C913-4988-9A00-000000000001"
    conn, _path, p = _import(
        tmp_path,
        _native_chat("+15550100002", _text("iMessages!", T1, guid, "IMessage", folder="")),
        _native_chat("x", _text("iMessages!", "2022-11-08T19:13:49.416+00:00", guid, "IMessage")),
    )
    assert _bodies(conn) == [("Chat[1]/Messages[1]", "iMessages!")]
    assert p["ufdr"]["held_twice"] == {"Chat[2]/Messages[1]": "Chat[1]/Messages[1]"}


T_MMS = "2022-11-05T23:20:10.782+00:00"


def test_an_mms_copy_whose_text_differs_is_kept_and_holds_a_count_open(tmp_path):
    """Android 13 shape: the store's MMS row 53 writes the emoji as '????'; Google Messages'
    copy (content://mms/53) has it. Both stay, both are listed, so no count passes on them."""
    conn, path, p = _import(
        tmp_path,
        _native_chat(
            "50",
            _text("Sleep better ????\n", "2022-11-05T23:20:10.000+00:00", "53", "Mms"),
            _text("Sleep better \U0001f4a4", T_MMS, "content://mms/53", "Mms"),
        ),
    )
    assert len(_bodies(conn)) == 2 and p["ufdr"]["held_twice"] == {}
    assert set(p["numbered_copy_records"]) == {
        "msg:u1:Chat[1]/Messages[1]",
        "msg:u1:Chat[1]/Messages[2]",
    }
    (chat,) = [t for t in p["tables"] if t["name"] == "Chat"]
    assert chat["flagged_locators"]["may_be_held_twice"] == ["Chat[1]/Messages[2]"]
    assert ufdr_check.run(path).shareable["differences"] == 0


def test_a_text_sent_twice_in_one_second_stays_two_messages(tmp_path):
    """Two store rows (no Identifier) with the same words are two messages: a copy needs
    Google Messages' row on the other side."""
    conn, _path, p = _import(
        tmp_path,
        _native_chat("53", _text("ok", T1), _text("ok", T1B)),
    )
    assert len(_bodies(conn)) == 2 and p["ufdr"]["held_twice"] == {}
    assert "numbered_copy_records" not in p


def test_a_google_messages_row_saying_something_else_is_not_a_copy(tmp_path):
    conn, _path, p = _import(
        tmp_path,
        _native_chat("53", _text("ok", T1), _text("ok!", T1B, "content://sms/9")),
    )
    assert len(_bodies(conn)) == 2 and p["ufdr"]["held_twice"] == {}
    assert "numbered_copy_records" not in p


def test_one_store_row_pairs_with_one_google_messages_copy(tmp_path):
    """A message really sent twice is two store rows and two copies: each pair matches once."""
    conn, _path, p = _import(
        tmp_path,
        _native_chat(
            "53",
            _text("ok", T1),
            _text("ok", T1B),
            _text("ok", T1, "content://sms/1"),
            _text("ok", T1B, "content://sms/2"),
        ),
    )
    assert len(_bodies(conn)) == 2 and len(p["ufdr"]["held_twice"]) == 2


def test_an_app_message_number_in_two_chats_is_two_messages(tmp_path):
    """Apps number messages per chat (Telegram's 5 in two chats are two messages)."""
    conn, _path, p = _import(
        tmp_path,
        _native_chat("a", _text("hi", T1, "5", "Text"), app="Telegram"),
        _native_chat("b", _text("hi", T1, "5", "Text"), app="Telegram"),
    )
    assert len(_bodies(conn)) == 2 and p["ufdr"]["held_twice"] == {}


def test_ufdr_check_catches_a_copy_the_import_lists_wrongly(tmp_path, monkeypatch):
    """Planted fault: the import drops a message as a copy of one that says something else."""
    from core.ingest import ufdr

    def wrong(self, keys, me):
        for k in keys:
            for c in self.copy_index.get(k, ()):
                return c, None
        others = [c for v in self.copy_index.values() for c in v]
        return (others[0] if others else None), None

    monkeypatch.setattr(ufdr._RecordMapper, "_find_copy", wrong)
    path = write_package(
        tmp_path / "w.ufdr",
        report_xml({"Chat": [_native_chat("53", _text("one", T1), _text("two", T1B))]}),
    )
    d = ufdr_check.run(path).shareable
    (held,) = [c for c in d["checks"] if c["check"] == "held_twice"]
    assert held["differ"] == 1 and d["differences"] >= 1


# ---------------------------------------------------------------- 2b. review fixes (#297)


def _table(p: dict, name: str) -> dict:
    (t,) = [t for t in p["tables"] if t["name"] == name]
    return t


@pytest.mark.parametrize(
    "marks",
    [
        {"deleted_state": "Deleted"},  # the only copy that says it was deleted
        {"deleted_state": "Unknown"},  # an unknown state matches only an unknown one
        {"decoding_confidence": "Low"},
        {"carved": "True"},
    ],
)
def test_a_copy_whose_record_state_differs_is_kept_and_flagged(tmp_path, marks):
    """The record state and recovery marks are evidence: the kept row would not show them."""
    conn, path, p = _import(
        tmp_path,
        _native_chat(
            "53",
            _text("How are you?", T1),
            _text("How are you?", T1B, "content://sms/48", **marks),
        ),
    )
    assert len(_bodies(conn)) == 2 and p["ufdr"]["held_twice"] == {}
    assert _table(p, "Chat")["flagged_locators"]["may_be_held_twice"] == ["Chat[1]/Messages[2]"]
    assert len(p["numbered_copy_records"]) == 2
    assert ufdr_check.run(path).shareable["differences"] == 0


def test_a_dropped_copy_leaves_no_count_or_flag_behind(tmp_path):
    """Counters and flag lists describe the messages imported: a dropped copy is taken out."""
    empty = "2022-11-08T19:13:50.316+00:00"
    _conn, _path, p = _import(
        tmp_path,
        _native_chat(
            "53",
            _text("", empty),
            _text("", empty, "content://sms/7"),
            _text("hi", T1),
            _text("hi", T1B, "content://sms/8"),
        ),
    )
    assert len(p["ufdr"]["held_twice"]) == 2
    c = p["counts"]
    assert c["messages_without_body_or_attachment"] == 1
    assert (
        c.get("direction_stated", 0)
        + c.get("direction_derived_from_owner", 0)
        + c.get("direction_unknown", 0)
        == 2
    )
    assert c.get("deleted_flag_stated", 0) + c.get("deleted_flag_not_stated", 0) == 2
    assert p["ufdr"]["deleted_state_values"] == {"Intact": 2}
    flagged = _table(p, "Chat")["flagged_locators"]
    assert flagged.get("no_body_or_attachment") == ["Chat[1]/Messages[1]"]


def test_a_chat_holding_only_copies_is_flagged(tmp_path):
    """iOS 15 shape: the second chat's only message is a copy, so that chat is left empty."""
    guid = "FCC6E2AA-C913-4988-9A00-000000000002"
    conn, _path, p = _import(
        tmp_path,
        _native_chat("+15550100002", _text("iMessages!", T1, guid, "IMessage", folder="")),
        _native_chat("x", _text("iMessages!", T1B, guid, "IMessage")),
    )
    assert len(_bodies(conn)) == 1
    assert p["counts"]["threads_holding_only_messages_held_twice"] == 1
    flagged = _table(p, "Chat")["flagged_locators"]
    assert flagged["thread_holds_only_messages_held_twice"] == ["Chat[2]/Messages[1]"]


def test_a_chat_keeping_a_message_is_not_flagged(tmp_path):
    guid = "FCC6E2AA-C913-4988-9A00-000000000003"
    _conn, _path, p = _import(
        tmp_path,
        _native_chat("+15550100002", _text("iMessages!", T1, guid, "IMessage", folder="")),
        _native_chat("x", _text("iMessages!", T1B, guid, "IMessage"), _text("more", T1)),
    )
    assert "threads_holding_only_messages_held_twice" not in p["counts"]


def _store(type_: str, body: str, ts: str, ident: str | None = None) -> str:
    """A standalone SMS or MMS model, as Android's message store is written outside chats."""
    return model(
        type_,
        field("Source", "Native Messages"),
        one("From", party(*JO)),
        many("To", [party(*OWNER)]),
        field("Body", body),
        field("Identifier", ident),
        ts_field("TimeStamp", ts),
        field("Folder", "Inbox"),
        id=f"s{next(_ids)}",
    )


@pytest.mark.parametrize(
    ("type_", "store_ident", "mirror"),
    [
        ("MMS", "53", "content://mms/53"),  # an MMS model with no Type field
        ("SMS", "48", "content://sms/48"),  # an SMS store row that writes its row number
    ],
)
def test_a_standalone_store_row_pairs_with_its_google_messages_copy(
    tmp_path, type_, store_ident, mirror
):
    xml = report_xml(
        {
            type_: [
                _store(type_, "See you", T1, store_ident),
                _store(type_, "See you", T1B, mirror),
            ]
        }
    )
    path = write_package(tmp_path / "s.ufdr", xml)
    conn = _db()
    UfdrImporter(source_id="u1").import_source(path, conn)
    (payload,) = conn.execute("SELECT payload_json FROM source_coverage").fetchone()
    p = json.loads(payload)
    assert conn.execute("SELECT count(*) FROM messages").fetchone()[0] == 1
    assert p["ufdr"]["held_twice"] == {f"{type_}[2]": f"{type_}[1]"}
    assert ufdr_check.run(path).shareable["differences"] == 0


def test_a_copy_across_a_two_second_slot_is_still_found(tmp_path):
    """Copies are indexed by 2-second slot: one 1.5 s later, in the next slot, still matches."""
    conn, _path, p = _import(
        tmp_path,
        _native_chat(
            "53",
            _text("ok", "2022-11-08T19:13:49.900+00:00"),
            _text("ok", "2022-11-08T19:13:51.400+00:00", "content://sms/3"),
        ),
    )
    assert len(_bodies(conn)) == 1 and len(p["ufdr"]["held_twice"]) == 1


# ---------------------------------------------------------------- 3. call length: absent is NULL

# P1 (PR D, signed 12-09) fails an "answered" claim when every call between the two sides has a
# recorded length under 1 s, so a length the source does not state must be stored NULL, never 0.
# Measured 12-15: Android 12/13 Reader 7.48 write no Duration field on Missed and Rejected rows
# (stored NULL); iOS 15 writes '00:00:00' on Missed and NotEstablished rows (stored 0).


def _ufdr_call(duration: str | None) -> str:
    return model(
        "Call",
        field("Direction", "Incoming"),
        field("Status", "Missed"),
        ts_field("TimeStamp", T),
        field("Duration", duration, "TimeSpan") if duration is not None else "",
        many("Parties", [party(*SAM, role="From"), party(*OWNER, role="To")]),
    )


def test_a_ufdr_call_with_no_length_stores_null_and_a_stated_zero_stores_zero(tmp_path):
    xml = report_xml({"Call": [_ufdr_call(None), _ufdr_call(""), _ufdr_call("00:00:00")]})
    path = write_package(tmp_path / "len.ufdr", xml)
    conn = _db()
    UfdrImporter(source_id="u1").import_source(path, conn)
    got = dict(conn.execute("SELECT locator, duration_s FROM calls"))
    assert got == {"Call[1]": None, "Call[2]": None, "Call[3]": 0}


@pytest.mark.parametrize(("cell", "want"), [(None, None), ("", None), ("  ", None), ("0", 0),
                                            ("00:00:00", 0), (0, 0), ("00:01:04", 64)])  # fmt: skip
def test_every_importer_reads_an_absent_length_as_unknown(cell, want):
    """Cellebrite Excel and PDF (shared parse_duration), AXIOM and LEAPP: blank is None."""
    from core.ingest import axiom, leapp
    from core.ingest.cellebrite_common import parse_duration

    assert parse_duration(cell) == want
    assert axiom._duration(cell) == want
    assert leapp._seconds(cell) == want
    if cell is None or (isinstance(cell, str) and (cell == "" or cell.isdecimal())):
        assert leapp._whole_seconds(cell) == want  # seconds-only columns


# ---------------------------------------------------------------- 2c. review round 2 (#297)


def test_a_third_copy_of_a_store_row_is_held_twice_too(tmp_path):
    """Android 13 writes some Google Messages rows twice: store row, copy, copy again."""
    conn, path, p = _import(
        tmp_path,
        _native_chat(
            "53",
            _text("How are you?", T1),
            _text("How are you?", T1B, "content://sms/48"),
            _text("How are you?", T1B, "content://sms/48"),
        ),
    )
    assert _bodies(conn) == [("Chat[1]/Messages[1]", "How are you?")]
    assert p["ufdr"]["held_twice"] == {
        "Chat[1]/Messages[2]": "Chat[1]/Messages[1]",
        "Chat[1]/Messages[3]": "Chat[1]/Messages[1]",
    }
    assert ufdr_check.run(path).shareable["differences"] == 0


def test_a_dropped_copy_takes_its_attachment_flags_with_it(tmp_path):
    guid = "FCC6E2AA-C913-4988-9A00-000000000004"
    att = model("Attachment", field("Filename", "a.jpg"), field("LocalPath", "files/a.jpg"))

    def msg(ts: str) -> str:
        return model(
            "InstantMessage",
            field("Source", "Native Messages"),
            one("From", party(*JO)),
            many("To", [party(*OWNER)]),
            field("Body", "look"),
            field("Identifier", guid),
            ts_field("TimeStamp", ts),
            field("Type", "IMessage"),
            many("Attachments", [att], "Attachment"),
            id=f"m{next(_ids)}",
        )

    _conn, _path, p = _import(tmp_path, _native_chat("a", msg(T1)), _native_chat("b", msg(T1B)))
    assert len(p["ufdr"]["held_twice"]) == 1
    assert p["counts"]["attachment_files_not_in_package"] == 1
    assert _table(p, "Chat")["flag_counts"]["attachment_file_not_in_package"] == 1


def test_an_account_only_a_dropped_copy_named_is_not_kept(tmp_path):
    """The store writes '5550100002', Google Messages '+15550100002': once the copy is dropped,
    nothing names the second account, so it is not stored."""
    jo10 = ("5550100002", "Jo", False)
    conn, _path, p = _import(
        tmp_path,
        _native_chat(
            "55",
            _text("I know. Lol.", T1, frm=None, to=(jo10,), folder="Sent"),
            _text("I know. Lol.", T1, "content://sms/52", frm=None, to=(JO,), folder="Sent"),
        ),
    )
    idents = {i for (i,) in conn.execute("SELECT identifier FROM accounts")}
    assert "5550100002" in idents and "+15550100002" not in idents
    assert p["counts"]["accounts_only_on_messages_held_twice"] == 1
    orphans = conn.execute(
        "SELECT count(*) FROM accounts a WHERE NOT EXISTS (SELECT 1 FROM messages m WHERE"
        " m.sender_account_id = a.id) AND NOT EXISTS (SELECT 1 FROM message_recipients r"
        " WHERE r.account_id = a.id)"
    ).fetchone()[0]
    assert orphans == 0


@pytest.mark.parametrize(
    ("values", "want"),
    [
        ({"direction": "Incoming", "status": "Blocked"}, CallDirection.UNKNOWN),
        ({"direction": "Incoming", "status": "Voicemail"}, CallDirection.UNKNOWN),
        ({"direction": "Incoming", "status": "Answered elsewhere"}, CallDirection.UNKNOWN),
        ({"type": "Not Established", "status": "Incoming"}, CallDirection.MISSED),
        ({"type": "Rejected", "status": "Incoming"}, CallDirection.MISSED),
    ],
)
def test_an_incoming_call_not_put_through_has_no_direction(values, want):
    """As LEAPP: blocked, voicemail or answered elsewhere is not an answered incoming call; a
    not-answered word counts in any column order."""
    direction, _unmapped = stated_call_direction(_row("Call[1]", values, {}))
    assert direction == want


# ---------------------------------------------------------------- 2d. review round 3 (#297)


def _guid_msg(guid: str, ts: str, *atts: str) -> str:
    return model(
        "InstantMessage",
        field("Source", "Native Messages"),
        one("From", party(*JO)),
        many("To", [party(*OWNER)]),
        field("Body", "look"),
        field("Identifier", guid),
        ts_field("TimeStamp", ts),
        field("Type", "IMessage"),
        many(
            "Attachments", [model("Attachment", field("Filename", a)) for a in atts], "Attachment"
        ),
        id=f"m{next(_ids)}",
    )


def test_a_copy_with_another_attachment_file_is_kept_and_flagged(tmp_path):
    """Attachments are compared by name, MIME type and file hash, not only by count."""
    guid = "FCC6E2AA-C913-4988-9A00-000000000005"
    conn, path, p = _import(
        tmp_path,
        _native_chat("a", _guid_msg(guid, T1, "a.jpg")),
        _native_chat("b", _guid_msg(guid, T1B, "b.jpg")),
    )
    assert len(_bodies(conn)) == 2 and p["ufdr"]["held_twice"] == {}
    assert _table(p, "Chat")["flagged_locators"]["may_be_held_twice"] == ["Chat[2]/Messages[1]"]
    assert ufdr_check.run(path).shareable["differences"] == 0


def test_a_copy_kept_in_another_chat_is_flagged_in_the_chat_that_lost_it(tmp_path):
    guid = "FCC6E2AA-C913-4988-9A00-000000000006"
    _conn, _path, p = _import(
        tmp_path,
        _native_chat("a", _guid_msg(guid, T1)),
        _native_chat("b", _guid_msg(guid, T1B), _text("more", T1)),
    )
    assert p["counts"]["messages_held_twice_kept_in_another_chat"] == 1
    flagged = _table(p, "Chat")["flagged_locators"]
    assert flagged["held_twice_kept_in_another_chat"] == ["Chat[2]/Messages[1]"]
    assert "thread_holds_only_messages_held_twice" not in flagged


def test_numbers_that_only_end_alike_are_two_parties(tmp_path):
    """+44 20 7946 0958 and (207) 946-0958 share ten digits but are two numbers."""
    uk = ("+442079460958", "Al", False)
    us = ("2079460958", "Bo", False)
    conn, _path, p = _import(
        tmp_path,
        _native_chat(
            "53",
            _text("hi", T1, frm=uk),
            _text("hi", T1B, "content://sms/9", frm=us),
        ),
    )
    assert len(_bodies(conn)) == 2 and p["ufdr"]["held_twice"] == {}


def test_ufdr_check_needs_the_same_app_and_a_matching_id(tmp_path, monkeypatch):
    """Planted fault: the import drops a message from another chat with no id as a copy."""
    from core.ingest import ufdr

    def wrong(self, keys, me):
        others = [c for v in self.copy_index.values() for c in v]
        return (others[0] if others else None), None

    monkeypatch.setattr(ufdr, "_indexed", lambda ident, kind: True)
    monkeypatch.setattr(ufdr._RecordMapper, "_find_copy", wrong)
    path = write_package(
        tmp_path / "w.ufdr",
        report_xml(
            {"Chat": [_native_chat("a", _text("ok", T1)), _native_chat("b", _text("ok", T1B))]}
        ),
    )
    d = ufdr_check.run(path).shareable
    (held,) = [c for c in d["checks"] if c["check"] == "held_twice"]
    assert held["differ"] == 1


def test_a_blocked_incoming_call_is_counted_apart_not_as_an_unread_value(tmp_path):
    xml = report_xml({"Call": [_call("Incoming", "Blocked")]})
    path = write_package(tmp_path / "b.ufdr", xml)
    conn = _db()
    UfdrImporter(source_id="u1").import_source(path, conn)
    (payload,) = conn.execute("SELECT payload_json FROM source_coverage").fetchone()
    p = json.loads(payload)
    assert conn.execute("SELECT direction FROM calls").fetchone()[0] == "unknown"
    assert p["counts"]["incoming_calls_blocked_or_sent_elsewhere"] == 1
    assert p["unmapped_direction_values"] == {}


# ---------------------------------------------------------------- 2d. calls naming nobody (#297)


def test_a_call_naming_no_party_is_kept_and_counted_for_the_expert(tmp_path):
    # overseer 12-15: the public iOS 15 UFDR holds a Teams call with no Parties element; it
    # imported with both sides empty and nothing on the coverage page said so.
    nobody = model(
        "Call",
        field("Source", "Microsoft Teams"),
        field("Direction", "Unknown"),
        ts_field("TimeStamp", T),
        field("Duration", "00:00:10", "TimeSpan"),
    )
    voicemail = model(
        "Call",
        field("Direction", "Unknown"),
        field("Status", "Voicemail"),
        ts_field("TimeStamp", T),
        many("Parties", [party(*SAM)]),
    )
    path = write_package(tmp_path / "n.ufdr", report_xml({"Call": [nobody, voicemail]}))
    conn = _db()
    UfdrImporter(source_id="u1").import_source(path, conn)
    sides = conn.execute("SELECT from_account_id, to_account_id FROM calls").fetchall()
    assert sides == [(None, None), (None, None)]  # kept, never a guessed side
    (payload,) = conn.execute("SELECT payload_json FROM source_coverage").fetchone()
    counts = json.loads(payload)["counts"]
    assert counts["calls_with_no_party"] == 1
    assert counts["calls_party_unattributed"] == 1  # the voicemail names Sam, with no side
    from core.ingest import coverage

    shown = " ".join(i.plain for i in coverage.summary(conn, "u1").attention)
    assert "name no party at all" in shown
    assert "naming a party without saying whether it called" in shown


# ---------------------------------------------------------------- 2e. CodeRabbit round 4 (#297)


def _att(name: str | None = None, path: str | None = None, mime: str = "image/jpeg") -> str:
    parts = [field("Filename", name) if name else "", field("ContentType", mime)]
    if path:
        parts.append(field("attachment_extracted_path", path))
    return model("Attachment", *parts)


def _guid_att_msg(
    guid: str,
    ts: str,
    *atts: str,
    frm=JO,
    source: str | None = "Native Messages",
    direction: str | None = None,
):
    return model(
        "InstantMessage",
        field("Source", source) if source else "",
        one("From", party(*frm)),
        many("To", [party(*OWNER)]),
        field("Body", "look"),
        field("Identifier", guid),
        ts_field("TimeStamp", ts),
        field("Type", "IMessage"),
        field("Direction", direction) if direction else "",
        many("Attachments", list(atts), "Attachment"),
        id=f"m{next(_ids)}",
    )


def test_a_dropped_copy_never_marks_an_account_as_the_phone_owner(tmp_path):
    """The copy says Jo is the phone's owner on a message it says was received: its statements
    disagree (docs/ingest/sides.md), so it is kept with no side and listed, never dropped as a
    copy, and gives no owner mark: Jo stays a non-owner and a later message from Jo with no
    stated direction is not read as sent by the phone."""
    guid = "FCC6E2AA-C913-4988-9A00-000000000011"
    jo_owner = (JO[0], JO[1], True)
    later = model(
        "InstantMessage",
        field("Source", "Native Messages"),
        one("From", party(*JO)),
        field("Body", "later"),
        ts_field("TimeStamp", "2022-11-08T20:00:00.000+00:00"),
        id=f"m{next(_ids)}",
    )
    conn, _path, p = _import(
        tmp_path,
        _native_chat("a", _guid_att_msg(guid, T1, direction="Incoming")),
        _native_chat("b", _guid_att_msg(guid, T1B, frm=jo_owner, direction="Incoming"), later),
    )
    assert p["ufdr"]["held_twice"] == {}
    flagged = _table(p, "Chat")["flagged_locators"]
    assert flagged["owner_marks_disagree"] == ["Chat[2]/Messages[1]"]  # its member says not
    (dev,) = conn.execute(
        "SELECT device_id FROM accounts WHERE identifier = ? AND app = 'Native Messages'",
        (JO[0],),
    ).fetchone()
    assert dev is None
    (direction,) = conn.execute("SELECT direction FROM messages WHERE body = 'later'").fetchone()
    assert direction == "incoming"  # never outgoing, as if the phone had sent it


def test_a_copy_with_an_attachment_that_names_nothing_is_kept_and_flagged(tmp_path):
    guid = "FCC6E2AA-C913-4988-9A00-000000000012"
    conn, path, p = _import(
        tmp_path,
        _native_chat("a", _guid_att_msg(guid, T1)),
        _native_chat("b", _guid_att_msg(guid, T1B, _att())),
    )
    assert len(_bodies(conn)) == 2 and p["ufdr"]["held_twice"] == {}
    flagged = _table(p, "Chat")["flagged_locators"]
    assert flagged["may_be_held_twice"] == ["Chat[2]/Messages[1]"]
    assert flagged["attachment_without_name"] == ["Chat[2]/Messages[1]"]
    assert ufdr_check.run(path).shareable["differences"] == 0


def test_a_store_row_pairs_with_the_copy_that_says_the_same(tmp_path):
    """content://mms/48 saying A, store row 48 saying B, then content://mms/48 saying B: the
    first pair only may be one message, so the B pair is still matched."""
    mms = "content://mms/48"
    conn, _path, p = _import(
        tmp_path,
        _native_chat(
            "48",
            _text("A", T1, mms, "MMS"),
            _text("B", T1, "48", "MMS"),
            _text("B", T1B, mms, "MMS"),
        ),
    )
    assert p["ufdr"]["held_twice"] == {"Chat[1]/Messages[3]": "Chat[1]/Messages[2]"}
    assert len(_bodies(conn)) == 2


def test_a_dropped_copy_never_takes_a_listed_place(tmp_path, monkeypatch):
    from core.ingest import cellebrite_common

    monkeypatch.setattr(cellebrite_common, "MAX_LISTED", 2)
    gone = _att("a.jpg", "files/gone.jpg")  # names a file the package does not hold: flagged
    g = "FCC6E2AA-C913-4988-9A00-00000000002"
    _conn, _path, p = _import(
        tmp_path,
        _native_chat(
            "a",
            _guid_att_msg(f"{g}1", T1, gone),
            _guid_att_msg(f"{g}1", T1B, gone),  # a copy, dropped
            _guid_att_msg(f"{g}2", T1, gone),
        ),
    )
    assert p["ufdr"]["held_twice"] == {"Chat[1]/Messages[2]": "Chat[1]/Messages[1]"}
    assert _table(p, "Chat")["flagged_locators"]["attachment_file_not_in_package"] == [
        "Chat[1]/Messages[1]",
        "Chat[1]/Messages[3]",
    ]


def test_an_app_user_id_is_compared_exactly_as_written(tmp_path):
    """In an app that is not the phone's own messaging, '9195550100' and '19195550100' are
    two user ids, not one phone number."""
    guid = "FCC6E2AA-C913-4988-9A00-000000000013"
    conn, _path, p = _import(
        tmp_path,
        _native_chat(
            "a",
            _guid_att_msg(guid, T1, frm=("9195550100", "A", False), source=None),
            _guid_att_msg(guid, T1B, frm=("19195550100", "B", False), source=None),
            app="Signal",
        ),
    )
    assert len(_bodies(conn)) == 2 and p["ufdr"]["held_twice"] == {}


def test_ufdr_check_reads_a_message_app_from_its_chat(tmp_path):
    """The kept message states its Source, the copy takes it from its chat: one app."""
    guid = "FCC6E2AA-C913-4988-9A00-000000000014"
    _conn, path, p = _import(
        tmp_path,
        _native_chat("a", _guid_att_msg(guid, T1)),
        _native_chat("b", _guid_att_msg(guid, T1B, source=None)),
    )
    assert len(p["ufdr"]["held_twice"]) == 1
    assert ufdr_check.run(path).shareable["differences"] == 0


def test_ufdr_check_resolves_attachment_names_and_compares_file_bytes(tmp_path, monkeypatch):
    from core.ingest import ufdr

    guid = "FCC6E2AA-C913-4988-9A00-000000000015"
    xml = report_xml(
        {
            "Chat": [
                _native_chat("a", _guid_att_msg(guid, T1, _att(None, "files/a.jpg"))),
                _native_chat("b", _guid_att_msg(guid, T1B, _att("a.jpg", "other/a.jpg"))),
            ]
        }
    )
    same = write_package(tmp_path / "s.ufdr", xml, {"files/a.jpg": b"x", "other/a.jpg": b"x"})
    d = ufdr_check.run(same).shareable
    (held,) = [c for c in d["checks"] if c["check"] == "held_twice"]
    assert held["compared"] == 1 and d["differences"] == 0
    # planted fault: the import holds a copy whose file has other bytes
    monkeypatch.setattr(ufdr._Copy, "same_as", lambda self, o: True)
    other = write_package(tmp_path / "o.ufdr", xml, {"files/a.jpg": b"x", "other/a.jpg": b"y"})
    d = ufdr_check.run(other).shareable
    (held,) = [c for c in d["checks"] if c["check"] == "held_twice"]
    assert held["differ"] == 1


def test_ufdr_check_never_matches_an_app_message_number_across_chats(tmp_path, monkeypatch):
    """Planted fault: Telegram's message 5 in two chats listed as one message."""
    from core.ingest import ufdr

    def wrong(self, keys, me):
        others = [c for v in self.copy_index.values() for c in v]
        return (others[0] if others else None), None

    monkeypatch.setattr(ufdr, "_indexed", lambda ident, kind: True)
    monkeypatch.setattr(ufdr._RecordMapper, "_find_copy", wrong)
    tg = [
        _native_chat(c, _text("ok", t, "5", "Text"), app="Telegram")
        for c, t in (("a", T1), ("b", T1B))
    ]
    path = write_package(tmp_path / "w.ufdr", report_xml({"Chat": tg}))
    d = ufdr_check.run(path).shareable
    (held,) = [c for c in d["checks"] if c["check"] == "held_twice"]
    assert held["differ"] == 1


def test_ufdr_check_counts_a_listed_copy_that_was_imported_as_a_difference(tmp_path, monkeypatch):
    path = write_package(
        tmp_path / "i.ufdr", report_xml({"Chat": [_native_chat("a", _text("ok", T1))]})
    )
    monkeypatch.setattr(
        ufdr_check, "_held_twice", lambda conn, src: {"Chat[1]/Messages[1]": "Chat[1]/Messages[1]"}
    )
    d = ufdr_check.run(path).shareable
    (held,) = [c for c in d["checks"] if c["check"] == "held_twice"]
    assert held["differ"] == 1


# ---------------------------------------------------------------- 2f. Claude review on 41d8370


def _owner_case(tmp_path, kept_frm, copy_frm, name="o"):
    """Chats that list only the owner as a member, so the copy's own owner mark on its sender
    is not contradicted by a member's (that would make its statements disagree)."""
    guid = "FCC6E2AA-C913-4988-9A00-000000000031"
    path = write_package(
        tmp_path / f"{name}.ufdr",
        report_xml(
            {
                "Chat": [
                    _native_chat(
                        "a",
                        _guid_att_msg(guid, T1, frm=kept_frm, direction="Incoming"),
                        members=(OWNER,),
                    ),
                    _native_chat(
                        "b",
                        _guid_att_msg(guid, T1B, frm=copy_frm, direction="Incoming"),
                        members=(OWNER,),
                    ),
                ]
            }
        ),
    )
    conn = _db()
    UfdrImporter(source_id="u1").import_source(path, conn)
    (payload,) = conn.execute("SELECT payload_json FROM source_coverage").fetchone()
    return conn, json.loads(payload)


def _device_of(conn, ident):
    return conn.execute(
        "SELECT device_id FROM accounts WHERE identifier = ? AND app = 'Native Messages'",
        (ident,),
    ).fetchall()


def test_an_owner_mark_a_dropped_copy_alone_gave_is_never_written(tmp_path, monkeypatch):
    """The kept message's batch is written first (so the account is in the database), then
    the copy marks it as the owner's and is dropped: the mark must not reach the database."""
    from core.ingest import ufdr

    monkeypatch.setattr(ufdr, "BATCH", 1)
    conn, p = _owner_case(tmp_path, JO, (JO[0], JO[1], True))
    assert len(p["ufdr"]["held_twice"]) == 1
    assert _device_of(conn, JO[0]) == [(None,)]
    assert p["counts"]["owner_marks_only_on_messages_held_twice"] == 1


def test_an_account_only_a_dropped_copy_names_as_the_owner_is_not_stored(tmp_path):
    """The copy alone names the sender as +1 555 010 0002 written another way and marks it the
    owner's: that account is not stored at all."""
    conn, p = _owner_case(tmp_path, JO, ("5550100002", "Jo", True))
    assert len(p["ufdr"]["held_twice"]) == 1
    assert _device_of(conn, "5550100002") == []
    assert p["counts"]["accounts_only_on_messages_held_twice"] == 1
    # counted once, as not stored, never also as stored without its owner mark (Claude review)
    assert "owner_marks_only_on_messages_held_twice" not in p["counts"]


def test_an_owner_mark_a_kept_message_also_gives_survives(tmp_path):
    jo_owner = (JO[0], JO[1], True)
    conn, p = _owner_case(tmp_path, jo_owner, jo_owner)
    assert len(p["ufdr"]["held_twice"]) == 1
    assert _device_of(conn, JO[0]) != [(None,)]
    assert "owner_marks_only_on_messages_held_twice" not in p["counts"]


def test_a_display_name_only_a_dropped_copy_gave_is_taken_back(tmp_path):
    conn, p = _owner_case(tmp_path, JO, (JO[0], "Joseph", False), name="n")
    assert len(p["ufdr"]["held_twice"]) == 1
    assert "accounts_with_multiple_display_names" not in p["counts"]


def _encrypt_member(path: Path, member: str) -> None:
    """Set the 'encrypted' bit on one zip member, as an encrypted UFDR entry carries it."""
    data = bytearray(path.read_bytes())
    name = member.encode()
    # (header signature, offset of its flag bits, of its name length, of its name)
    for sig, flags, size, start in ((b"PK\x03\x04", 6, 26, 30), (b"PK\x01\x02", 8, 28, 46)):
        i = data.find(sig)
        while i != -1:
            n = int.from_bytes(data[i + size : i + size + 2], "little")
            if bytes(data[i + start : i + start + n]) == name:
                data[i + flags] |= 0x1
            i = data.find(sig, i + 4)
    path.write_bytes(bytes(data))


def test_ufdr_check_leaves_an_encrypted_attachment_unhashed(tmp_path):
    guid = "FCC6E2AA-C913-4988-9A00-000000000032"
    att = _att("a.jpg", "files/a.jpg")
    xml = report_xml(
        {
            "Chat": [
                _native_chat("a", _guid_att_msg(guid, T1, att)),
                _native_chat("b", _guid_att_msg(guid, T1B, att)),
            ]
        }
    )
    path = write_package(tmp_path / "e.ufdr", xml, {"files/a.jpg": b"x"})
    _encrypt_member(path, "files/a.jpg")
    d = ufdr_check.run(path).shareable
    (held,) = [c for c in d["checks"] if c["check"] == "held_twice"]
    assert held["compared"] == 1 and held["differ"] == 0


# ------------------------------------------- ufdr-check after the Claude review on ca2c2d6


def test_ufdr_check_compares_a_received_call_the_status_says_was_missed(tmp_path):
    path = write_package(
        tmp_path / "r.ufdr",
        report_xml({"Call": [_call("Received", "Missed"), _call("Dialed", "Established")]}),
    )
    conn = _db()
    UfdrImporter(source_id="u1").import_source(path, conn)
    got = [d for (d,) in conn.execute("SELECT direction FROM calls ORDER BY locator")]
    assert got == ["missed", "outgoing"]
    d = ufdr_check.run(path).shareable
    (check,) = [c for c in d["checks"] if c["record"] == "calls" and c["check"] == "direction"]
    assert check["compared"] == 2 and check["differ"] == 0


def test_held_copies_whose_times_have_no_offset_are_both_kept_and_the_check_agrees(tmp_path):
    """The UFDR import reads no report zone, so a time without an offset has no UTC time and is
    never matched as a copy: both are imported, and ufdr-check finds no difference."""
    naive = "2022-11-08 19:13:49.317"
    conn, path, p = _import(
        tmp_path,
        _native_chat("53", _text("How are you?", naive, "content://sms/48")),
        _native_chat("53", _text("How are you?", naive)),
    )
    assert len(_bodies(conn)) == 2 and p["ufdr"]["held_twice"] == {}
    assert p["counts"]["times_without_offset"] == 2
    assert ufdr_check.run(path).shareable["differences"] == 0


def test_ufdr_check_never_pairs_an_mms_row_with_an_sms_copy(tmp_path, monkeypatch):
    """Planted fault: Google Messages' content://sms/5 listed as a copy of the store's MMS row 5."""
    from core.ingest import ufdr

    def wrong(self, keys, me):
        others = [c for v in self.copy_index.values() for c in v]
        return (others[0] if others else None), None

    monkeypatch.setattr(ufdr, "_indexed", lambda ident, kind: True)
    monkeypatch.setattr(ufdr._RecordMapper, "_find_copy", wrong)
    path = write_package(
        tmp_path / "k.ufdr",
        report_xml(
            {
                "Chat": [
                    _native_chat("53", _text("ok", T1, "5", "Mms")),
                    _native_chat("53", _text("ok", T1B, "content://sms/5")),
                ]
            }
        ),
    )
    d = ufdr_check.run(path).shareable
    (held,) = [c for c in d["checks"] if c["check"] == "held_twice"]
    assert held["differ"] == 1


def test_ufdr_check_reads_an_app_sender_exactly_as_written(tmp_path, monkeypatch):
    """Planted fault: a Telegram message from 'jo' listed as a copy of one from 'Jo'. Only the
    phone's own messaging reads numbers and addresses loosely, as the import does."""
    from core.ingest import ufdr

    def wrong(self, keys, me):
        others = [c for v in self.copy_index.values() for c in v]
        return (others[0] if others else None), None

    monkeypatch.setattr(ufdr, "_indexed", lambda ident, kind: True)
    monkeypatch.setattr(ufdr._RecordMapper, "_find_copy", wrong)
    tg = _native_chat(
        "a",
        _text("ok", T1, "5", "Text", frm=("Jo", "Jo", False)),
        _text("ok", T1B, "5", "Text", frm=("jo", "Jo", False)),
        app="Telegram",
    )
    path = write_package(tmp_path / "s.ufdr", report_xml({"Chat": [tg]}))
    d = ufdr_check.run(path).shareable
    (held,) = [c for c in d["checks"] if c["check"] == "held_twice"]
    assert held["differ"] == 1


# ------------------------------------------- Grok review on c13f4b8: unknown statuses fail closed

_NOT_READ_AS_CONNECTED = [
    {"direction": "Incoming", "status": s}
    for s in (
        "Cancelled",
        "Busy",
        "Failed",
        "NoReply",
        "Hung up",
        "Unknown error",
        "Wi-Fi Call Missed",
    )
] + [
    {"direction": "Incoming", "type": "Outgoing"},
    {"direction": "Incoming", "status": "Dialed"},
    # only a Status says nothing with "Unknown"; a Type is read as before
    {"direction": "Incoming", "type": "Unknown"},
]


@pytest.mark.parametrize("values", _NOT_READ_AS_CONNECTED)
def test_an_incoming_call_with_a_status_not_read_as_connected_has_no_direction(values):
    direction, unmapped = stated_call_direction(_row("Call[1]", values, {}))
    assert direction is CallDirection.UNKNOWN
    assert unmapped == (values.get("type") or values.get("status"))


@pytest.mark.parametrize(
    "values",
    [
        {"direction": "Incoming", "status": "Established"},
        {"direction": "Incoming", "type": "Incoming", "status": "Established"},
        {"direction": "Incoming", "status": "Answered"},
        {"direction": "Received", "status": "Connected"},
        {"direction": "Incoming", "status": "Accepted"},
        {"direction": "Incoming"},
        # a Status "Unknown" says no more than a blank one (overseer, 2026-12-25)
        {"direction": "Incoming", "status": "Unknown"},
        {"direction": "Incoming", "status": " unknown "},
        {"type": "Incoming", "status": "Unknown"},
        {"direction": "Incoming", "type": "Voice", "status": "Unknown"},
    ],
)
def test_an_incoming_call_stated_connected_stays_incoming(values):
    assert stated_call_direction(_row("Call[1]", values, {})) == (CallDirection.INCOMING, None)


def test_the_import_counts_an_unread_incoming_status_and_ufdr_check_agrees(tmp_path):
    calls = [_call("Incoming", s) for s in ("Failed", "Cancelled", "Busy")]
    calls += [_call("Incoming", "Established", "Outgoing"), _call("Incoming", "Established")]
    path = write_package(tmp_path / "u.ufdr", report_xml({"Call": calls}))
    conn = _db()
    UfdrImporter(source_id="u1").import_source(path, conn)
    got = [d for (d,) in conn.execute("SELECT direction FROM calls ORDER BY locator")]
    assert got == ["unknown"] * 4 + ["incoming"]
    (payload,) = conn.execute("SELECT payload_json FROM source_coverage").fetchone()
    p = json.loads(payload)
    # Type Outgoing on an Incoming call is a direction the import reads: the columns disagree
    assert p["counts"]["incoming_calls_status_not_read"] == 3
    assert p["counts"]["calls_direction_columns_disagree"] == 1
    assert set(p["unmapped_direction_values"]) == {"Failed", "Cancelled", "Busy", "Outgoing"}
    d = ufdr_check.run(path).shareable
    assert d["differences"] == 0
    (check,) = [c for c in d["checks"] if c["record"] == "calls" and c["check"] == "direction"]
    # the three unread statuses state no direction; the Type Outgoing one disagrees, so it is
    # checked as unknown with no side (docs/ingest/sides.md)
    assert check["compared"] == 2 and check["differ"] == 0


# ------------------------------------ follow-up to #297: call kinds, disagreeing direction columns


@pytest.mark.parametrize(
    ("values", "want"),
    [
        # a call's kind neither states nor contradicts a direction (overseer on #297)
        ({"direction": "Incoming", "type": "Voice", "status": "Established"}, "incoming"),
        ({"direction": "Incoming", "type": "Video"}, "incoming"),
        ({"direction": "Outgoing", "type": "FaceTime Audio"}, "outgoing"),
        ({"direction": "Incoming", "type": "Video", "status": "Missed"}, "missed"),
        ({"direction": "Incoming", "type": "Wi-Fi Call Missed"}, "unknown"),  # not a kind
        # direction columns that disagree (Grok review on #297)
        ({"direction": "Outgoing", "type": "Incoming"}, "unknown"),
        ({"direction": "Outgoing", "status": "Received"}, "unknown"),
        ({"direction": "Missed", "status": "Established"}, "unknown"),
        # the same facts in any column give the same direction (Claude review on #318)
        ({"direction": "Incoming", "type": "Outgoing", "status": "Missed"}, "unknown"),
        ({"direction": "Outgoing", "type": "Incoming", "status": "Missed"}, "unknown"),
        ({"type": "Outgoing", "status": "Missed"}, "outgoing"),
        ({"type": "Missed", "status": "Outgoing"}, "outgoing"),
        # a connected status however it is written, never 'answered elsewhere'
        ({"direction": "Missed", "status": "Established (Wi-Fi)"}, "unknown"),
        ({"direction": "Missed", "status": "Answered on this device"}, "unknown"),
        ({"direction": "Missed", "status": "Connected HD"}, "unknown"),
        ({"direction": "Incoming", "type": "Missed", "status": "Established"}, "unknown"),
        ({"direction": "Missed", "status": "Answered elsewhere"}, "missed"),
        # columns that agree, or a status on a call the phone placed
        ({"direction": "Outgoing", "type": "Outgoing", "status": "Established"}, "outgoing"),
        ({"direction": "Outgoing", "status": "Missed"}, "outgoing"),
        ({"direction": "Missed", "type": "Incoming"}, "missed"),
    ],
)
def test_call_kinds_are_skipped_and_disagreeing_columns_leave_no_direction(values, want):
    direction, _value = stated_call_direction(_row("Call[1]", values, {}))
    assert direction is CallDirection(want)


def test_a_voice_call_keeps_its_direction_and_ufdr_check_agrees(tmp_path):
    calls = [
        _call("Incoming", "Established", "Voice"),
        _call("Outgoing", "Established", "Video"),
        _call("Outgoing", "Established", "Incoming"),
    ]
    path = write_package(tmp_path / "k.ufdr", report_xml({"Call": calls}))
    conn = _db()
    UfdrImporter(source_id="u1").import_source(path, conn)
    got = [d for (d,) in conn.execute("SELECT direction FROM calls ORDER BY locator")]
    assert got == ["incoming", "outgoing", "unknown"]
    (payload,) = conn.execute("SELECT payload_json FROM source_coverage").fetchone()
    p = json.loads(payload)
    assert p["counts"]["calls_direction_columns_disagree"] == 1
    assert "incoming_calls_status_not_read" not in p["counts"]
    assert set(p["unmapped_direction_values"]) == {"Incoming"}
    d = ufdr_check.run(path).shareable
    assert d["differences"] == 0
    (check,) = [c for c in d["checks"] if c["record"] == "calls" and c["check"] == "direction"]
    assert check["compared"] == 3 and check["differ"] == 0  # the disagreeing one as unknown


def test_a_call_stating_only_its_kind_still_names_the_value_not_read():
    # Claude review on #318: the coverage page must still say why the direction is unknown
    assert stated_call_direction(_row("Call[1]", {"type": "Voice"}, {})) == (None, "Voice")
    assert stated_call_direction(_row("Call[1]", {"type": "Video", "status": "Busy"}, {})) == (
        None,
        "Busy",
    )


def test_ufdr_check_agrees_with_the_import_on_every_mix_of_call_columns(tmp_path):
    """Every Direction, Type and Status mix below: the import and ufdr-check, which reads the
    columns on its own, give the same direction or both give none."""
    directions = ["Incoming", "Outgoing", "Missed", "Unknown", None]
    kinds = [None, "Voice", "Incoming", "Outgoing", "Missed"]
    statuses = [None, "Established", "Missed", "Rejected", "Unknown", "Busy",
                "Answered on this device", "Voicemail", "Received"]  # fmt: skip
    calls = [_call(d, s, k) for d in directions for k in kinds for s in statuses]
    path = write_package(tmp_path / "mix.ufdr", report_xml({"Call": calls}))
    d = ufdr_check.run(path).shareable
    (check,) = [c for c in d["checks"] if c["record"] == "calls" and c["check"] == "direction"]
    assert check["differ"] == 0 and check["compared"] > 100


# ---------------------------------------------------------------- 3. scored import check (12-16)
# Found by the first scored run of eval/validation/import_check.py on the public packages
# (baker/validation/ingestion/import-check-2026-12-16/RESULTS.md, "Failures, as found"), rebuilt
# here from the shapes it names. Each test failed before its fix.

OWNER_MARK_ONLY = (None, None, True)  # To: only IsPhoneOwner, no Identifier and no Name


def _recipients(conn: sqlite3.Connection, locator: str) -> list[str]:
    return sorted(
        ident
        for (ident,) in conn.execute(
            "SELECT a.identifier FROM message_recipients r JOIN accounts a ON a.id = r.account_id"
            " JOIN messages m ON m.id = r.message_id WHERE m.locator = ?",
            (locator,),
        )
    )


def _chat(key: str, app: str, people, *messages: str, **fields: str) -> str:
    return model(
        "Chat",
        field("Source", app),
        field("Id", key),
        *(field(k, v) for k, v in fields.items()),
        many("Participants", [party(*p) for p in people]),
        many("Messages", messages, "InstantMessage"),
        id=f"c{next(_ids)}",
    )


def _app_msg(body: str, frm, to=(), source: str | None = None, **fields: str) -> str:
    return model(
        "InstantMessage",
        field("Source", source),
        one("From", party(*frm)) if frm else "",
        many("To", [party(*p) for p in to]) if to else "",
        field("Body", body),
        ts_field("TimeStamp", T1),
        *(field(k, v) for k, v in fields.items()),
        id=f"m{next(_ids)}",
    )


def test_f1_a_to_naming_only_the_owner_never_falls_back_to_the_sender(tmp_path):
    """a12 Chat[49]: an incoming SMS whose To is only the owner's mark, in a chat that writes the
    sender's number without +1. It stored the sender's own number as the receiver."""
    sender = ("+19198887386", "This Is DFIR Two", False)
    chat = _chat("17", "Native Messages", [OWNER_MARK_ONLY, ("9198887386", "This Is DFIR Two",
                 False)], _text("Agreed. ", T1, frm=sender, to=(OWNER_MARK_ONLY,)))  # fmt: skip
    conn, _path, p = _import(tmp_path, chat)
    assert _recipients(conn, "Chat[1]/Messages[1]") == []
    assert p["counts"]["recipients_written_without_identifier"] == 1
    (d,) = conn.execute("SELECT direction FROM messages").fetchone()
    assert d == "incoming"  # Folder Inbox, as before


def test_f1_a_member_with_the_senders_number_without_plus_one_is_not_a_receiver(tmp_path):
    """The same chat with no To at all: the members other than the sender receive it, and
    '9198887386' is the sender '+19198887386' (one North American number, two spellings)."""
    sender = ("+19198887386", "Two", False)
    chat = _chat("17", "Native Messages", [OWNER, ("9198887386", "Two", False)],
                 _text("hi", T1, frm=sender, to=()))  # fmt: skip
    conn, _path, _p = _import(tmp_path, chat)
    assert _recipients(conn, "Chat[1]/Messages[1]") == [OWNER[0]]


def test_f2_a_member_with_the_senders_id_and_a_name_is_not_a_receiver(tmp_path):
    """ios Clubhouse Chat[112]: From is the owner's id with no name and no IsPhoneOwner; the
    chat's member with that id carries a name and the owner's mark. The sender was stored among
    its own receivers. The member dropped as the sender still marks it as the owner's: sent."""
    frm = model("Party", field("Identifier", "981982138"), field("Role", "From", "PartyRole"))
    msg = model("InstantMessage", one("From", frm), field("Body", "Have you watched any?"),
                ts_field("TimeStamp", T1), field("SourceApplication", "Clubhouse"),
                id=f"m{next(_ids)}")  # fmt: skip
    me = ("981982138", "ThisIs Deefer", True)
    chat = _chat("103601a9", "Clubhouse", [("660948054", None, False), me], msg,
                 Account="981982138")  # fmt: skip
    conn, _path, _p = _import(tmp_path, chat)
    assert _recipients(conn, "Chat[1]/Messages[1]") == ["660948054"]
    assert conn.execute("SELECT direction FROM messages").fetchone() == ("outgoing",)


def test_f2_a_member_with_the_senders_number_another_way_still_marks_the_owner(tmp_path):
    me = ("9198887386", "Me", True)
    frm = model("Party", field("Identifier", "+19198887386"))  # no owner mark either way
    msg = model("InstantMessage", field("Source", "Native Messages"), one("From", frm),
                field("Body", "hi"), ts_field("TimeStamp", T1), id=f"m{next(_ids)}")  # fmt: skip
    chat = _chat("17", "Native Messages", [me, JO], msg)
    conn, _path, _p = _import(tmp_path, chat)
    assert _recipients(conn, "Chat[1]/Messages[1]") == [JO[0]]
    assert conn.execute("SELECT direction FROM messages").fetchone() == ("outgoing",)


def test_a_to_carrying_only_the_owners_mark_still_says_the_phone_received_it(tmp_path):
    """No Folder or Direction: the owner's mark on the To is what says the message came in,
    though the To names no one Mabillon can store."""
    chat = _chat("w", "WhatsApp", [OWNER, JO],
                 _app_msg("a", JO, to=(OWNER_MARK_ONLY,), source="WhatsApp"),
                 _app_msg("b", JO, to=(SAM, OWNER_MARK_ONLY), source="WhatsApp"))  # fmt: skip
    conn, _path, _p = _import(tmp_path, chat)
    assert _recipients(conn, "Chat[1]/Messages[1]") == []
    assert _recipients(conn, "Chat[1]/Messages[2]") == [SAM[0]]
    got = [d for (d,) in conn.execute("SELECT direction FROM messages ORDER BY locator")]
    assert got == ["incoming", "incoming"]


def test_a_top_level_sms_marked_owner_and_not_owner_has_no_direction(tmp_path):
    """The same ruling as TikTok for an SMS outside any chat: its From says not the owner,
    a role-less party with the same number says the owner."""
    x = ("+15550100009", "X", False)
    sms = model("SMS", field("Source", "Native Messages"), one("From", party(*x)),
                many("Parties", [party(x[0], "X", True)]), field("Body", "z"),
                ts_field("TimeStamp", T1), id=f"m{next(_ids)}")  # fmt: skip
    path = write_package(tmp_path / "s.ufdr", report_xml({"SMS": [sms]}))
    conn = _db()
    UfdrImporter(source_id="u1").import_source(path, conn)
    (payload,) = conn.execute("SELECT payload_json FROM source_coverage").fetchone()
    p = json.loads(payload)
    assert conn.execute("SELECT direction FROM messages").fetchone() == ("unknown",)
    assert p["counts"]["messages_owner_marks_disagree"] == 1


def test_other_apps_ids_stay_exact_and_a_to_naming_the_sender_stores_no_side(tmp_path):
    """Only the phone's own messaging reads +1 numbers as one; a WhatsApp member '19195550111'
    is not the sender '+19195550111'. A To that names the sender (ios imo Chat[40] writes
    From = To) makes the message's statements disagree (docs/ingest/sides.md, row M7): no
    direction, no side, counted and listed."""
    chat = _chat("w", "WhatsApp", [OWNER, ("19195550111", None, False)],
                 _app_msg("a", ("+19195550111", None, False), source="WhatsApp"),
                 _app_msg("b", ("(919) 888-7386", "Two", False), to=(("(919) 888-7386", "Two",
                          False),), source="WhatsApp"))  # fmt: skip
    conn, _path, p = _import(tmp_path, chat)
    assert _recipients(conn, "Chat[1]/Messages[1]") == ["+15550100001", "19195550111"]
    assert _recipients(conn, "Chat[1]/Messages[2]") == []
    row = conn.execute(
        "SELECT direction, sender_account_id FROM messages WHERE locator = 'Chat[1]/Messages[2]'"
    ).fetchone()
    assert row == ("unknown", None)
    assert p["counts"]["messages_sender_also_receiver"] == 1
    assert _table(p, "Chat")["flagged_locators"]["sender_also_receiver"] == ["Chat[1]/Messages[2]"]


def test_a_sender_marked_owner_and_not_owner_has_no_direction(tmp_path):
    """a13 TikTok Chat[151]: the message's From says IsPhoneOwner False, its chat marks the same
    id as the owner. Ruled: no direction, counted, never a guessed side."""
    me = ("6789", "Me", True)
    chat = _chat("t", "TikTok", [me, ("1234", "Al", False)],
                 _app_msg("x", ("6789", "Me", False), source="TikTok"),
                 _app_msg("y", ("6789", "Me", True), source="TikTok"))  # fmt: skip
    conn, _path, p = _import(tmp_path, chat)
    got = dict(conn.execute("SELECT locator, direction FROM messages"))
    assert got == {"Chat[1]/Messages[1]": "unknown", "Chat[1]/Messages[2]": "outgoing"}
    assert p["counts"]["messages_owner_marks_disagree"] == 1
    from core.ingest import coverage

    words = coverage.format_text(coverage.summary(conn, "u1"))
    assert "sent by the phone's owner and as not" in words and "Chat[1]/Messages[1]" in words


def test_a_service_id_with_no_source_is_counted_never_silent(tmp_path):
    chat = model("Chat", field("ServiceIdentifier", "net.whatsapp.WhatsApp"), field("Id", "s"),
                 many("Participants", [party(*OWNER), party(*JO)]),
                 many("Messages", [_app_msg("hi", JO)], "InstantMessage"))  # fmt: skip
    sms = model("SMS", field("ServiceIdentifier", "com.apple.MobileSMS"), one("From", party(*JO)),
                field("Body", "s"), ts_field("TimeStamp", T1), id=f"m{next(_ids)}")  # fmt: skip
    call = model("Call", field("ServiceIdentifier", "com.apple.InCallService"),
                 field("Direction", "Incoming"), ts_field("TimeStamp", T1),
                 many("Parties", [party(*JO, role="From")]))  # fmt: skip
    path = write_package(
        tmp_path / "s.ufdr", report_xml({"Chat": [chat], "SMS": [sms], "Call": [call]})
    )
    conn = _db()
    UfdrImporter(source_id="u1").import_source(path, conn)
    (payload,) = conn.execute("SELECT payload_json FROM source_coverage").fetchone()
    p = json.loads(payload)
    assert p["counts"]["records_app_given_only_as_service_id"] == 2  # the SMS below is not one
    assert conn.execute("SELECT app FROM calls").fetchone() == ("unknown",)
    sql = "SELECT t.app FROM messages m JOIN threads t ON t.id = m.thread_id WHERE m.locator = ?"
    assert conn.execute(sql, ("SMS[1]",)).fetchone() == ("SMS",)
    from core.ingest import coverage

    words = coverage.format_text(coverage.summary(conn, "u1"))
    assert "give a service id" in words or "gives a service id" in words, words


def test_a_chat_with_no_id_and_no_members_is_one_thread(tmp_path):
    """ios Threema Chat[99]: no Id and no participants; each message had a thread of its own."""
    chat = model("Chat", field("Source", "Threema"),
                 many("Messages", [_app_msg("a", JO), _app_msg("b", OWNER),
                                   _app_msg("c", SAM)], "InstantMessage"))  # fmt: skip
    conn, _path, p = _import(tmp_path, chat)
    assert conn.execute("SELECT COUNT(DISTINCT thread_id) FROM messages").fetchone() == (1,)
    assert p["counts"]["threads_keyed_by_chat_record"] == 3  # counted per message, worded so


def test_a_contradicted_owner_mark_never_makes_the_sender_the_owner_for_later_messages(tmp_path):
    """The member's mark is the side the record contradicts: it must not mark the account as the
    owner's, or a later message from it with nothing stated would be guessed as sent."""
    unmarked = model("Party", field("Identifier", "6789"))
    later = model("InstantMessage", field("Source", "TikTok"), one("From", unmarked),
                  field("Body", "y"), ts_field("TimeStamp", T1), id=f"m{next(_ids)}")  # fmt: skip
    chat1 = _chat("t", "TikTok", [("6789", "Me", True), ("1234", "Al", False)],
                  _app_msg("x", ("6789", "Me", False), source="TikTok"))  # fmt: skip
    chat2 = _chat("u", "TikTok", [("1234", "Al", False)], later)
    conn, _path, p = _import(tmp_path, chat1, chat2)
    got = [d for (d,) in conn.execute("SELECT direction FROM messages ORDER BY locator")]
    assert got == ["unknown", "unknown"]
    assert conn.execute("SELECT device_id FROM accounts WHERE identifier = '6789'").fetchone() == (
        None,
    )


def test_owner_marks_disagree_across_two_spellings_of_one_number(tmp_path):
    chat = _chat("n", "Native Messages", [("9195550100", "Me", True), JO],
                 _text("x", T1, frm=("+19195550100", None, False), to=(), folder=None))  # fmt: skip
    conn, _path, p = _import(tmp_path, chat)
    assert conn.execute("SELECT direction FROM messages").fetchone() == ("unknown",)
    assert p["counts"]["messages_owner_marks_disagree"] == 1


def test_every_disagreeing_message_is_counted_past_the_listed_cap(tmp_path):
    from core.ingest.cellebrite_common import MAX_LISTED

    n = MAX_LISTED + 10
    msgs = [_app_msg(f"x{i}", ("6789", "Me", False), source="TikTok") for i in range(n)]
    chat = _chat("t", "TikTok", [("6789", "Me", True), ("1234", "Al", False)], *msgs)
    conn, _path, p = _import(tmp_path, chat)
    assert _table(p, "Chat")["flag_counts"]["owner_marks_disagree"] == n
    assert len(_table(p, "Chat")["flagged_locators"]["owner_marks_disagree"]) == MAX_LISTED
    assert p["counts"]["messages_owner_marks_disagree"] == n


def test_the_excel_and_axiom_mapper_reads_receivers_the_same_way(tmp_path):
    """The shared mapper (cellebrite_common._messages) is what PA Excel and AXIOM use too."""
    from core.ingest.cellebrite_excel import CellebriteExcelImporter
    from eval.synthetic.variants import excel as xl

    head = ["#", "Chat #", "Source", "Participants", "From", "To", "Body", "Timestamp"]
    t = "3/5/2026 9:31:00 PM(UTC+0)"
    rows = [
        head,
        [1, 1, "Native Messages", "+15550100001 (owner)\n9198887386 Two", "+19198887386 Two",
         None, "a", t],
        [2, 1, "Native Messages", "+15550100001 (owner)\n9198887386 Two", "+19198887386 Two",
         "(owner)", "b", t],
        [3, 2, "Clubhouse", "660948054\n981982138 Deefer (owner)", "981982138", None, "c", t],
    ]  # fmt: skip
    path = tmp_path / "r.xlsx"
    xl.write(path, [xl.summary("UTC"), xl.SheetSpec("Chats", rows)])
    conn = _db()
    CellebriteExcelImporter(source_id="x1").import_source(path, conn)
    locs = [loc for (loc,) in conn.execute("SELECT locator FROM messages ORDER BY rowid")]
    assert [_recipients(conn, loc) for loc in locs] == [["+15550100001"], [], ["660948054"]]
    # row 2's To is only '(owner)': it still says the phone received it
    got = dict(conn.execute("SELECT locator, direction FROM messages"))
    assert got[locs[1]] == "incoming"


def test_ufdr_check_expects_no_direction_where_owner_marks_disagree(tmp_path):
    """Its From says the owner, its chat's member says not: stored with no direction, and
    ufdr-check expects that instead of outgoing."""
    chat = _chat("t", "TikTok", [("6789", "Me", False), ("1234", "Al", False)],
                 _app_msg("x", ("6789", "Me", True), source="TikTok"))  # fmt: skip
    conn, path, _p = _import(tmp_path, chat)
    assert conn.execute("SELECT direction FROM messages").fetchone() == ("unknown",)
    d = ufdr_check.run(path).shareable
    (check,) = [c for c in d["checks"] if c["record"] == "messages" and c["check"] == "direction"]
    assert check["differ"] == 0 and check["compared"] == 1, check


def test_a_dropped_copy_never_names_an_owner_through_its_chats_members(tmp_path):
    """The copy's To names no one readable and its chat marks X as the owner's; the copy is
    dropped, so X stays a non-owner and a later unmarked message from X has no direction."""
    guid = "FCC6E2AA-C913-4988-9A00-000000000041"
    x = "+15550100077"

    def msg(ts):
        return model("InstantMessage", field("Source", "Native Messages"), one("From", party(*JO)),
                     many("To", [party(*OWNER_MARK_ONLY)]), field("Body", "look"),
                     field("Identifier", guid), ts_field("TimeStamp", ts),
                     field("Type", "IMessage"), id=f"m{next(_ids)}")  # fmt: skip

    later = model("InstantMessage", field("Source", "Native Messages"),
                  one("From", model("Party", field("Identifier", x))), field("Body", "later"),
                  ts_field("TimeStamp", T1), id=f"m{next(_ids)}")  # fmt: skip
    chats = [
        _chat("a", "Native Messages", [JO], msg(T1)),
        _chat("b", "Native Messages", [JO, (x, "X", True)], msg(T1B)),
        _chat("c", "Native Messages", [SAM], later),
    ]
    conn, _path, p = _import(tmp_path, *chats)
    assert len(p["ufdr"]["held_twice"]) == 1
    got = dict(conn.execute("SELECT locator, direction FROM messages"))
    assert got["Chat[3]/Messages[1]"] == "unknown"


def test_ufdr_check_reads_a_top_level_chat_message_as_the_importer_does(tmp_path):
    """A top-level InstantMessage is not an SMS: its Participants are not its own parties, so
    marks there do not make its owner marks disagree."""
    frm = ("+19195550100", None, False)
    msg = model("InstantMessage", one("From", party(*frm)), many("To", [party(*OWNER)]),
                many("Participants", [party("9195550100", None, True)]), field("Body", "z"),
                ts_field("TimeStamp", T1), id=f"m{next(_ids)}")  # fmt: skip
    path = write_package(tmp_path / "t.ufdr", report_xml({"InstantMessage": [msg]}))
    conn = _db()
    UfdrImporter(source_id="u1").import_source(path, conn)
    assert conn.execute("SELECT direction FROM messages").fetchone() == ("incoming",)
    d = ufdr_check.run(path).shareable
    (check,) = [c for c in d["checks"] if c["record"] == "messages" and c["check"] == "direction"]
    assert check["differ"] == 0 and check["compared"] == 1, check
