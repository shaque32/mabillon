"""The import check (eval/validation/import_check.py, bars I1, I2, I6) on synthetic packages only:
a clean import passes, and each fault planted in the stored rows or in the importer is caught.
It is never run here on a public or held-out package."""

from __future__ import annotations

import ast
import itertools
import json
import sqlite3
from collections.abc import Callable
from contextlib import closing
from pathlib import Path

import pytest

from core.db import apply_schema
from eval.synthetic.leapp import Lava
from eval.synthetic.ufdr import (
    field,
    many,
    model,
    one,
    party,
    related_package,
    report_xml,
    ts_field,
    write_case01,
    write_package,
)
from eval.validation import import_check, import_rules
from tests.test_leapp import _android

OWNER = ("+15550100001", None, True)
ME_TG = ("tg-owner", "Me", False)  # the owner only by the UserAccount record
JO_TG = ("tg-jo", "Jo", False)
JO = ("+15550100002", "Jo", False)
SAM = ("+15550100003", "Sam", False)
T1 = "2022-11-08T19:13:49.316+00:00"
T1B = "2022-11-08T19:13:49.317+00:00"
T2 = "2026-03-05T21:31:00.000-05:00"
_ids = itertools.count(1)


def _msg(body: str | None, ts: str | None, frm=JO, to=(OWNER,), mid: str | None = None,
         **fields: str | None) -> str:  # fmt: skip
    parts = [
        one("From", party(*frm)) if frm else "",
        many("To", [party(*p) for p in to]) if to else "",
        field("Body", body),
        ts_field("TimeStamp", ts),
        *(field(k, v) for k, v in fields.items()),
    ]
    return model("InstantMessage", *parts, id=mid or f"m{next(_ids)}")


def _chat(key: str, app: str | None, people, *messages: str) -> str:
    return model(
        "Chat",
        field("Source", app),
        field("Id", key),
        many("Participants", [party(*p) for p in people]),
        many("Messages", messages, "InstantMessage"),
        id=f"c{next(_ids)}",
    )


def _call(*parts: str, cid: str | None = None) -> str:
    return model("Call", field("Source", "Phone"), ts_field("TimeStamp", T2), *parts,
                 id=cid or f"k{next(_ids)}")  # fmt: skip


def _roled(caller, callee) -> str:
    return many("Parties", [party(*caller, role="From"), party(*callee, role="To")])


def _entry(kind: str, value: str) -> str:
    return model(kind, field("Category", "Mobile"), field("Value", value))


def trap_package(path: Path) -> Path:
    """Every trap the checker must read the way the importer should: a message held twice, a
    repeated model id, Source only on the chat, recipients from the chat's participants, a
    direction from the owner flag, SMS and MMS counterparts, a time without an offset, no time,
    a carriage return and characters past ASCII, call columns read together, no Duration
    against 00:00:00, and a contact's picture entry and repeated number."""
    chats = [
        _chat("53", "Native Messages", [OWNER, JO],
              _msg("How are you?", T1B, Identifier="content://sms/48", Type="Sms", Folder="Inbox"),
              _msg("café \U0001f4a4  ", T1, frm=OWNER, to=(JO,), Folder="Sent"),
              _msg("line one\r\nline two", "2026-03-05T21:31:00", Folder="Inbox"),
              _msg("", None, Folder="Inbox", mid="repeated-id")),
        _chat("53", "Native Messages", [OWNER, JO], _msg("How are you?", T1B, Type="Sms",
                                                      Folder="Inbox")),
        _chat("g1", "WhatsApp", [OWNER, JO, SAM], _msg("hi all", T2, to=None),
              _msg("from me", T2, frm=OWNER, to=None)),
        _chat("j", "Signal", [OWNER, JO], _msg("ok", T2, Type="Sent", Folder="Inbox")),
        _chat("s", "Signal", [OWNER, SAM], _msg("ok", T2, frm=SAM)),
        _chat("u", "Telegram", [ME_TG, JO_TG], _msg("by account", T2, frm=ME_TG, to=(JO_TG,))),
    ]  # fmt: skip
    standalone = [_msg("again", T2, mid="repeated-id")]
    sms = [
        model("SMS", field("Body", "sms in"), ts_field("TimeStamp", T2), field("Folder", "Inbox"),
              many("Parties", [party(*OWNER), party(*SAM)]), id="s1"),
    ]  # fmt: skip
    mms = [
        model("MMS", field("Body", "mms out"), ts_field("TimeStamp", T2),
              field("Direction", "Outgoing"), one("From", party(*OWNER)),
              many("Parties", [party(*SAM)]), id="s2"),
    ]  # fmt: skip
    calls = [
        _call(field("Direction", "Incoming"), field("Status", "Missed"), _roled(SAM, OWNER)),
        _call(field("Direction", "Outgoing"), field("Status", "Established"),
              field("Duration", "00:00:00", "TimeSpan"), _roled(OWNER, SAM)),
        _call(field("Direction", "Incoming"), field("Status", "Rejected"),
              field("Duration", "1.02:03:04.5", "TimeSpan"), _roled(JO, OWNER)),
        _call(field("Type", "Voice"), field("Direction", "Incoming"),
              field("Status", "Established"), field("Duration", "65"),
              many("Parties", [party(*SAM)])),
        _call(field("Status", "Unknown"), many("Parties", [party(*SAM), party(*OWNER)])),
        _call(field("Direction", "Outgoing"), _roled(OWNER, JO), cid="call-twice"),
        _call(field("Direction", "Outgoing"), _roled(OWNER, JO), cid="call-twice"),
    ]  # fmt: skip
    contacts = [
        model("Contact", field("Name", " Jo "),
              many("Entries", [_entry("ProfilePicture", "file://pic.jpg"),
                               _entry("PhoneNumber", "+15550100002"),
                               _entry("PhoneNumber", "+15550100002"),
                               _entry("EmailAddress", "jo@example.com")], "ContactEntry"),
              id="p1"),
        model("Contact", field("Name", "No Number"), id="p2"),
    ]  # fmt: skip
    xml = report_xml(
        {"UserAccount": [model("UserAccount", field("Source", "Telegram"),
                               field("Username", "tg-owner"), id="ua1")],
         "Chat": chats, "InstantMessage": standalone, "SMS": sms, "MMS": mms, "Call": calls,
         "Contact": contacts},
        project={"reportVersion": "7.48"},
    )  # fmt: skip
    return write_package(path, xml)


def _run(
    tmp_path: Path,
    package: Path,
    after: Callable[[Path, dict[str, list[str]]], None] | None = None,
    n: int = import_check.N_PER_KIND,
) -> dict:
    return import_check.check_ufdr(
        package, tmp_path / "out", import_check.TEST_SEED, n=n, after_import=after
    )


@pytest.fixture(scope="module")
def traps(tmp_path_factory) -> Path:
    return trap_package(tmp_path_factory.mktemp("traps") / "traps.ufdr")


# ---------------------------------------------------------------- clean imports pass


def test_the_trap_package_passes_and_each_trap_is_read_as_the_rules_say(tmp_path, traps):
    r = _run(tmp_path, traps)
    assert r["i1"]["pass"], r["i1"]
    assert r["i2"]["pass"], [x for x in r["i2"]["records"] if x["wrong"]]
    chat = r["i1"]["types"]["Chat"]
    assert chat["skipped"] == {"held_twice": 1}
    assert r["i1"]["types"]["InstantMessage"]["repeats_found_here"] == 1
    assert r["i1"]["types"]["Call"]["repeats_found_here"] == 1
    by = {x["locator"]: x for x in r["i2"]["records"]}
    assert by["InstantMessage[1]"]["outcome"] == "repeat"
    assert by["Call[7]"]["outcome"] == "repeat"
    held = [x for x in by.values() if x["outcome"] == "held_twice"]
    assert len(held) == 1 and held[0]["right"] == ["source_ref"]
    # the time without an offset is checked (no UTC); nothing here is left unchecked
    per = r["i2"]["per_kind"]
    assert r["i2"]["not_met"] == [], per
    assert all(f["not_checked"] == 0 for v in per.values() for f in v["fields"].values())
    assert per["call"]["compared"] == 6 and per["call"]["repeats_and_copies_met"] == 1
    assert per["contact"]["compared"] == 2 and per["message"]["compared"] == 11
    assert per["message"]["repeats_and_copies_met"] == 2  # the repeated id and the copy


def test_the_rules_read_the_traps_from_the_plain_rows(tmp_path, traps):
    plain = import_check.plain_dump(traps, tmp_path / "plain")
    rows = {k: list(plain.full[k]) for k in ("messages", "calls", "contacts", "chats", "accounts")}
    by = {r["locator"]: r for r in rows["messages"] + rows["calls"] + rows["contacts"]}
    assert by == plain.at(set(by))  # the one-pass read gives the same whole rows
    # only what the counts need is held for every record
    assert all(set(r) <= {"locator", "order", "id", "embedded"} for r in plain["messages"])
    assert [r["locator"] for r in plain["calls"]] == [r["locator"] for r in rows["calls"]]
    chats = {r["locator"]: r for r in rows["chats"]}
    calls = {loc: import_rules.call(by[loc]) for loc in by if loc.startswith("Call[")}
    assert [calls[f"Call[{i}]"]["direction"] for i in range(1, 6)] == [
        "missed", "outgoing", "missed", "incoming", "unknown",
    ]  # fmt: skip
    assert [calls[f"Call[{i}]"]["duration"] for i in range(1, 5)] == [None, 0, 93784, 65]
    assert calls["Call[5]"]["party"] == {"caller": None, "callee": None}
    assert calls["Call[4]"]["party"] == {"caller": SAM[0], "callee": None}
    own = import_rules.owners(rows)
    assert ("Telegram", "tg-owner") in own.accounts and ("Native Messages", OWNER[0]) in own.first
    tg = import_rules.message(by["Chat[6]/Messages[1]"], chats["Chat[6]"], own)
    assert tg["direction"] == "outgoing"  # the owner only by its UserAccount
    assert import_rules.message(by["Chat[6]/Messages[1]"], chats["Chat[6]"])["direction"] == (
        import_rules.NOT_CHECKED
    )
    # a message's Type is never read for its direction: Type Sent, Folder Inbox is incoming
    assert (
        import_rules.message(by["Chat[4]/Messages[1]"], chats["Chat[4]"], own)["direction"]
        == "incoming"
    )
    g = import_rules.message(by["Chat[3]/Messages[1]"], chats["Chat[3]"], own)
    assert g["app"] == "WhatsApp" and g["direction"] == "incoming"
    assert g["party"] == {"sender": JO[0], "recipients": sorted([OWNER[0], SAM[0]])}
    sms = import_rules.message(by["SMS[1]"], None)
    assert (sms["app"], sms["direction"]) == ("SMS", "incoming")
    assert sms["party"] == {"sender": SAM[0], "recipients": []}
    mms = import_rules.message(by["MMS[1]"], None)
    assert mms["party"] == {"sender": OWNER[0], "recipients": [SAM[0]]}
    cr = import_rules.message(by["Chat[1]/Messages[3]"], chats["Chat[1]"])
    assert cr["text"] == "line one\r\nline two"
    assert (cr["ts_utc"], cr["ts_offset_min"], cr["ts_raw"]) == (None, None, "2026-03-05T21:31:00")
    assert import_rules.contact(by["Contact[1]"]) == {
        "name": "Jo", "identifiers": ["+15550100002", "jo@example.com"],
    }  # fmt: skip
    assert import_rules.contact(by["Contact[2]"]) == {"name": "No Number", "identifiers": [""]}


@pytest.mark.parametrize("make", ["case01", "related", "related_unmatched"])
def test_synthetic_packages_pass(tmp_path, make):
    if make == "case01":
        package = write_case01(tmp_path / "pkgs")[0]
    else:
        package = related_package(tmp_path / "r.ufdr", unmatched=make == "related_unmatched")
    r = _run(tmp_path, package)
    assert r["i1"]["pass"] and r["i2"]["pass"], r["i1"]
    assert r["i6"]["import_seconds"] >= 0 and r["i6"]["process_seconds"] >= 0
    assert r["i6"]["peak_memory_measured"] and r["i6"]["peak_memory_bytes"] > 0
    assert r["i6"]["machine_memory_bytes"]


def test_the_sample_is_fixed_by_seed_and_drawn_before_anything_is_compared(tmp_path):
    package = write_case01(tmp_path / "pkgs")[0]
    seen: list[dict] = []

    def look(db: Path, order: dict[str, list[str]]) -> None:
        seen.append(json.loads((tmp_path / "out" / "sample.json").read_text("utf-8")))

    r = _run(tmp_path, package, look)
    (first,) = seen
    assert first["seed"] == import_check.TEST_SEED and first["n_per_kind"] == 300
    assert len(first["order"]["message"]) == 1031  # every message, in the seeded order
    assert r["i2"]["per_kind"]["message"]["compared"] == 300  # walked until 300 compared
    assert r["i2"]["per_kind"]["call"]["compared"] == 18  # fewer: all
    assert first["hand_read"][:10] == first["order"]["message"][:10]
    rows = import_check.plain_dump(package, tmp_path / "again")
    # 30 drawn, then one more for each app and kind the 30 do not reach
    apps = import_check.record_apps(rows)
    want = {(k, apps.get(loc)) for k in import_check.KINDS for loc in first["order"][k]}
    got = {(k, apps.get(loc)) for k in import_check.KINDS for loc in first["order"][k]
           if loc in first["hand_read"]}  # fmt: skip
    assert got == want and len(first["hand_read"]) == 30 + len(want - {
        (k, apps.get(loc)) for k in import_check.KINDS for loc in first["order"][k]
        if loc in first["hand_read"][:30]})  # fmt: skip
    assert import_check.draw(rows, import_check.TEST_SEED) == first["order"]
    assert import_check.draw(rows, import_check.TEST_SEED + 1) != first["order"]


def test_the_scored_seed_comes_from_a_merge_commit_nobody_knows_early(tmp_path, traps):
    assert import_check.seed_from_commit("d3acf22aa") == int("d3acf22a", 16)
    with pytest.raises(SystemExit):  # no seed given
        import_check.main(["ufdr", str(traps), str(tmp_path / "a")])
    with pytest.raises(SystemExit):  # not a commit id
        import_check.main(["ufdr", str(traps), str(tmp_path / "b"), "--seed-commit", "main"])


def test_a_field_left_unchecked_is_not_met(tmp_path):
    """A time the rules cannot read (not ISO 8601) is not checked, so time is not met."""
    xml = report_xml({"Call": [model("Call", ts_field("TimeStamp", "05/03/2026 21:31"),
                                     field("Direction", "Incoming"), id="k")]})  # fmt: skip
    r = _run(tmp_path, write_package(tmp_path / "odd.ufdr", xml))
    call = r["i2"]["per_kind"]["call"]
    assert call["fields"]["time"] == {"checked": 0, "right": 0, "wrong": 0, "not_checked": 1,
                                      "met": False}  # fmt: skip
    assert r["i2"]["not_met"] == ["call.time"] and not r["i2"]["pass"]
    assert r["i2"]["wrong_records"] == 0


def test_the_plain_side_imports_nothing_from_mabillon():
    here = Path(import_check.__file__).parent
    for name in ("dump_ufdr.py", "import_rules.py"):
        tree = ast.parse((here / name).read_text("utf-8"))
        mods = {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
        mods |= {n.module or "" for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
        assert not {m for m in mods if m.split(".")[0] in ("core", "ui", "eval", "tests")}, name


# ---------------------------------------------------------------- planted faults are caught


def _sql(db: Path, *statements: tuple[str, tuple]) -> None:
    with closing(sqlite3.connect(db)) as conn:
        for sql, args in statements:
            conn.execute(sql, args)
        conn.commit()


def _wrong(r: dict, locator: str) -> list[str]:
    (rec,) = [x for x in r["i2"]["records"] if x["locator"] == locator]
    return [w["field"] for w in rec["wrong"]]


MSG = "Chat[1]/Messages[2]"
OTHER = "Chat[3]/Messages[1]"
CALL = "Call[1]"


@pytest.mark.parametrize(
    ("sql", "locator", "field_"),
    [
        ("UPDATE messages SET body = rtrim(body) WHERE locator = ?", MSG, "text"),
        ("UPDATE messages SET direction = 'incoming' WHERE locator = ?", MSG, "direction"),
        (
            "UPDATE messages SET ts_raw = '2022-11-08 19:13:49' WHERE locator = ?",
            MSG,
            "time.ts_raw",
        ),
        (
            "UPDATE messages SET ts_utc = '2022-11-08T19:13:50.316000Z' WHERE locator = ?",
            MSG,
            "time.ts_utc",
        ),
        ("UPDATE messages SET ts_offset_min = 60 WHERE locator = ?", MSG, "time.ts_offset_min"),
        ("UPDATE messages SET sender_account_id = NULL WHERE locator = ?", MSG, "party"),
        (
            "DELETE FROM message_recipients WHERE message_id IN"
            " (SELECT id FROM messages WHERE locator = ?)",
            OTHER,
            "party",
        ),
        ("UPDATE messages SET locator = locator || 'x' WHERE locator = ?", MSG, "source_ref"),
        ("UPDATE calls SET direction = 'incoming' WHERE locator = ?", CALL, "direction"),
        ("UPDATE calls SET duration_s = 0 WHERE locator = ?", CALL, "duration"),
        ("UPDATE calls SET app = 'Phone ' WHERE locator = ?", CALL, "app"),
        ("UPDATE calls SET from_account_id = to_account_id WHERE locator = ?", CALL, "party"),
        ("UPDATE contacts SET identifier = '15550100002' WHERE id LIKE ?", "Contact[1]", "party"),
    ],
)
def test_a_value_planted_in_a_stored_row_is_caught(tmp_path, traps, sql, locator, field_):
    arg = f"contact:%:{locator}#1" if locator.startswith("Contact") else locator
    r = _run(tmp_path, traps, lambda db, _s: _sql(db, (sql, (arg,))))
    assert not r["i2"]["pass"]
    assert field_ in _wrong(r, locator)
    assert r["i2"]["wrong_records"] == 1
    text = json.dumps(r)  # the result is written as JSON, and never holds a message's words
    assert "caf\u00e9" not in text and "café" not in text
    # the stored rows no longer hash to the digest the import logged
    assert not r["i1"]["row_digest"]["pass"]


def test_an_app_planted_on_a_thread_is_caught(tmp_path, traps):
    sql = (
        "UPDATE threads SET app = 'Signal'"
        " WHERE id = (SELECT thread_id FROM messages WHERE locator = ?)"
    )
    r = _run(tmp_path, traps, lambda db, _s: _sql(db, (sql, (OTHER,))))
    assert "app" in _wrong(r, OTHER)


def test_a_dropped_record_fails_the_counts(tmp_path, traps):
    r = _run(tmp_path, traps, lambda db, _s: _sql(db, ("DELETE FROM calls WHERE locator = ?",
                                                      (CALL,))))  # fmt: skip
    assert not r["i1"]["pass"] and not r["i1"]["types"]["Call"]["pass"]
    assert _wrong(r, CALL) == ["source_ref"]


def test_a_copy_listed_as_held_twice_that_is_stored_anyway_is_caught(tmp_path, traps):
    def keep_copy(db: Path, _s) -> None:
        with closing(sqlite3.connect(db)) as conn:
            (payload,) = conn.execute("SELECT payload_json FROM source_coverage").fetchone()
            p = json.loads(payload)
            ((copy, kept),) = p["ufdr"]["held_twice"].items()
            conn.execute(
                "INSERT INTO messages (id, source_id, locator, thread_id, direction, body)"
                " SELECT id || 'copy', source_id, ?, thread_id, direction, body FROM messages"
                " WHERE locator = ?",
                (copy, kept),
            )
            conn.commit()

    r = _run(tmp_path, traps, keep_copy)
    assert not r["i1"]["pass"]
    assert [p["why"] for p in r["i1"]["held_twice_problems"]] == ["the copy is stored too"]
    assert any(x["outcome"] == "held_twice" and x["wrong"] for x in r["i2"]["records"])


def test_a_copy_dropped_with_another_sender_is_caught(tmp_path, traps):
    """Jo's "ok" and Sam's "ok" in the same second: an importer that dropped Sam's as a copy
    of Jo's would keep its counts consistent; the plain rows show the senders differ."""

    def drop_sams(db: Path, _s) -> None:
        with closing(sqlite3.connect(db)) as conn:
            (payload,) = conn.execute("SELECT payload_json FROM source_coverage").fetchone()
            p = json.loads(payload)
            p["ufdr"]["held_twice"]["Chat[5]/Messages[1]"] = "Chat[4]/Messages[1]"
            for t in p["tables"]:
                if t["name"] == "Chat":
                    t["rows_imported"] -= 1
                    t["rows_skipped"]["held_twice"] += 1
            conn.execute("UPDATE source_coverage SET payload_json = ?", (json.dumps(p),))
            conn.execute("DELETE FROM messages WHERE locator = 'Chat[5]/Messages[1]'")
            conn.commit()

    r = _run(tmp_path, traps, drop_sams)
    why = {x["copy"]: x["why"] for x in r["i1"]["held_twice_problems"]}
    assert why["Chat[5]/Messages[1]"] == "the senders or recipients differ"
    assert not r["i1"]["pass"]


def test_a_count_the_importer_misstates_is_caught(tmp_path, traps):
    def misstate(db: Path, _s) -> None:
        with closing(sqlite3.connect(db)) as conn:
            (payload,) = conn.execute("SELECT payload_json FROM source_coverage").fetchone()
            p = json.loads(payload)
            for t in p["tables"]:
                if t["name"] == "Call":
                    t["rows_read"] -= 1
                    t["rows_skipped"]["same_id_as_an_earlier_record"] = 0
            conn.execute("UPDATE source_coverage SET payload_json = ?", (json.dumps(p),))
            conn.commit()

    r = _run(tmp_path, traps, misstate)
    assert not r["i1"]["types"]["Call"]["pass"] and not r["i1"]["pass"]


def test_an_importer_fault_its_own_digest_agrees_with_is_still_caught(tmp_path, traps, monkeypatch):
    """A body the importer itself stripped: its logged digest matches its rows, so only the
    field sample can catch it."""
    from core.ingest import cellebrite_common

    real = cellebrite_common.body_text
    monkeypatch.setattr(cellebrite_common, "body_text", lambda cell: real(cell).rstrip())
    monkeypatch.setattr(
        import_check,
        "run_import",
        lambda fmt, package, db: {"import_seconds": import_check.import_into(fmt, package, db),
                                  "process_seconds": 0, "peak_memory_bytes": None},
    )  # fmt: skip
    r = _run(tmp_path, traps)
    assert r["i1"]["row_digest"]["pass"]
    assert _wrong(r, MSG) == ["text"] and r["i2"]["wrong_records"] == 1


def test_a_time_shifted_by_the_importer_is_caught(tmp_path, traps, monkeypatch):
    from core.ingest import cellebrite_common

    real = cellebrite_common._ts_cols

    def shifted(ts):
        utc, off, raw = real(ts)
        return (utc.replace("19:13", "18:13") if utc else utc), off, raw

    monkeypatch.setattr(cellebrite_common, "_ts_cols", shifted)
    monkeypatch.setattr(
        import_check,
        "run_import",
        lambda fmt, package, db: {"import_seconds": import_check.import_into(fmt, package, db),
                                  "process_seconds": 0, "peak_memory_bytes": None},
    )  # fmt: skip
    r = _run(tmp_path, traps)
    assert "time.ts_utc" in _wrong(r, MSG)


# ---------------------------------------------------------------- LEAPP: I1, I2 (phone tables), I6

A_OWNER, A_ALICE, A_BOB = "+19195550100", "+19195550111", "bob@example.com"


def _android_edges() -> Lava:
    """_android() plus the rows the phone-table rules must read the way the importer should,
    and an app's call table, which the LEAPP field sample does not cover yet."""
    lv = _android()
    sms = {"Thread ID": "2", "Address": A_ALICE}
    lv.add("get_sms_mms", **sms, **{"Date": 1e300, "Type": "Received", "Body": "a",
           "MSG ID": "8"})  # fmt: skip
    lv.add("get_sms_mms", **sms, **{"Date": "2024-03-01T12:09:00Z", "Type": "Outbox",
           "Body": "queued", "MSG ID": None})  # fmt: skip
    for body in ("one", "two"):
        lv.add("get_sms_mms_mms", **{
            "Date": "2024-03-02T10:00:00Z", "Direction": "Sent", "From Address":
            "insert-address-token", "To Address": f"{A_ALICE},{A_BOB}", "Cc": A_OWNER,
            "Bcc": A_ALICE, "Body": body, "MSG ID": "41", "Thread ID": "3"})  # fmt: skip
    gm = {"Conversation ID": "10", "Message Type": "text/plain"}
    lv.add("get_googleMessages", **gm, **{"Message Timestamp": "2024-03-04T08:00:00Z",
           "Direction": "Outgoing", "Message Sender": A_OWNER,
           "Other Participant/Conversation Name": "Alice Ames", "Message": "by name"})  # fmt: skip
    lv.add("get_googleMessages", **gm, **{"Message Timestamp": "2024-03-04T08:01:00Z",
           "Direction": "Unknown", "Message Sender": A_ALICE, "Message": "?"})  # fmt: skip
    call = {"Phone Account Address": A_OWNER, "Partner": A_ALICE, "Deleted": "0"}
    for t, pkg, kind, secs in (
        ("2024-03-01T16:00:00Z", "com.whatsapp", "2", "30"),  # another app's call
        ("2024-03-01T16:05:00Z", None, "2", "1.5"),  # no package; a length that is no digits
        ("2024-03-01T16:10:00Z", "com.android.phone", "3", None),  # missed, no length
    ):
        lv.add("get_calllog", **call, **{"Call Date": t, "Phone Account Package": pkg,
               "Raw Call Type (as stored)": kind, "Duration in Secs": secs})  # fmt: skip
    lv.add("contacts", **{"Display Name": "No Number"})
    lv.add("get_whatsapp_call_logs", **{"Call Start Timestamp": "2024-03-05T10:00:00Z",
           "Call Direction": "Incoming", "Caller JID": "19195550111@s.whatsapp.net",
           "Call Duration": "65"})  # fmt: skip
    return lv


def _ios_edges() -> Lava:
    from tests.test_leapp import _ios

    lv = _ios()
    row = {"Chat Participants": A_ALICE, "Chat ID": "3", "Service": "SMS"}
    lv.add("sms", **row, **{"Message Timestamp": "2024-02-03T09:00:00Z", "From Me": None,
           "Message": "no side", "Message Row ID": "14"})  # fmt: skip
    lv.add("sms", **row, **{"Message Timestamp": "2024-02-03T09:01:00Z", "From Me": "0",
           "Sender": f"E:{A_BOB}", "Message": "no own line", "Message Row ID": "15"})  # fmt: skip
    for provider, direction, answered, length in (
        ("com.apple.FaceTime", "Incoming", "Yes", "83.0"),
        ("com.apple.Telephony", "Unknown", "Yes", None),
        ("net.whatsapp.WhatsApp", "Outgoing", "Yes", "1:02:03"),
    ):
        lv.add("callHistory", **{"Starting Timestamp": "2024-02-03T10:00:00Z",
               "Service Provider": provider, "Call Direction": direction,
               "Phone Number": A_ALICE, "Answered": answered, "Call Duration": length})  # fmt: skip
    lv.add("addressBook", **{"Display Name": "Only A Name"})
    return lv


def _leapp(tmp_path: Path, lv: Lava, n: int = import_check.N_PER_KIND,
           after: Callable[[Path, dict[str, list[str]]], None] | None = None) -> dict:  # fmt: skip
    zipped = lv.write_zip(tmp_path / "lava.zip")
    return import_check.check_leapp(
        zipped, tmp_path / "out", import_check.Path(import_check.__file__).with_name(
            "lava_kinds.json"), import_check.TEST_SEED, n, after)  # fmt: skip


@pytest.mark.parametrize("build", [_android_edges, _ios_edges])
def test_a_clean_leapp_import_passes_on_the_phone_tables_only(tmp_path, build):
    r = _leapp(tmp_path, build())
    assert r["i1"]["pass"], r["i1"]
    i2 = r["i2"]
    assert i2["scope"] == import_check.LEAPP_SCOPE and i2["pass"] is None
    assert i2["phone_tables_pass"], [x for x in i2["records"] if x["wrong"] or x["not_checked"]]
    # every record of the phone's own tables compared, every field checked
    assert all(not x["not_checked"] for x in i2["records"])
    assert all(t["read"] for t in r["i1"]["phone_tables_by_locator"]["tables"].values())


def test_the_leapp_verdict_names_its_scope_and_what_it_does_not_cover(tmp_path):
    zipped = _android_edges().write_zip(tmp_path / "and.zip")
    out = tmp_path / "out"
    assert import_check.main(["leapp", str(zipped), str(out), "--seed", "7"]) == 0
    r = json.loads((out / "result.json").read_text("utf-8"))
    assert r["pass"] is None and r["i2"]["pass"] is None and r["seed"] == 7
    assert r["verdict"].startswith("LEAPP I2: phone tables only; pass")
    assert "get_whatsapp_call_logs (1 calls)" in r["verdict"]
    assert r["i2"]["not_covered"] == {"get_whatsapp_call_logs": {"call": 1}}
    # the Google Messages copy of SMS 5 is met as a skipped copy, never compared
    copies = [x for x in r["i2"]["records"] if x["outcome"] == "copy_skipped"]
    assert [x["locator"] for x in copies] == ["get_googlemessages/rowid=1"]
    sample = json.loads((out / "sample.json").read_text("utf-8"))
    assert sample["scope"] == import_check.LEAPP_SCOPE and sample["hand_read"]
    with pytest.raises(SystemExit, match="seed"):
        import_check.main(["leapp", str(zipped), str(tmp_path / "out2")])
    with pytest.raises(SystemExit, match="zip"):
        import_check.main(["leapp", str(tmp_path), str(tmp_path / "out3"), "--seed", "7"])


PLANTED = {
    # a text one byte off
    "text": ("UPDATE messages SET body = body || ' ' WHERE locator = 'get_sms_mms/msg_id=6'",
             "get_sms_mms/msg_id=6", "text"),
    # a missed call stored as incoming
    "direction": ("UPDATE calls SET direction = 'incoming' WHERE locator = 'get_calllog/rowid=2'",
                  "get_calllog/rowid=2", "direction"),
    # an absent length stored as 0: NULL and 0 stay two values
    "duration": ("UPDATE calls SET duration_s = 0 WHERE locator = 'get_calllog/rowid=6'",
                 "get_calllog/rowid=6", "duration"),
    # another app's call given a side
    "party": ("UPDATE calls SET from_account_id = (SELECT id FROM accounts LIMIT 1)"
              " WHERE locator = 'get_calllog/rowid=4'", "get_calllog/rowid=4", "party"),
    # the raw time without its mark
    "time": ("UPDATE messages SET ts_raw = replace(ts_raw, ' (LEAPP UTC epoch)', '')"
             " WHERE locator = 'get_sms_mms/msg_id=5'", "get_sms_mms/msg_id=5", "time.ts_raw"),
    "app": ("UPDATE calls SET app = 'Phone' WHERE locator = 'get_calllog/rowid=1'",
            "get_calllog/rowid=1", "app"),
    "contact": ("UPDATE contacts SET identifier = 'x' WHERE locator = 'contacts/rowid=2'",
                "contacts/rowid=2", "party"),
}  # fmt: skip


@pytest.mark.parametrize("fault", sorted(PLANTED))
def test_each_planted_fault_in_a_phone_table_is_caught(tmp_path, fault):
    sql, loc, field_ = PLANTED[fault]
    r = _leapp(tmp_path, _android_edges(), after=lambda db, _o: _sql(db, (sql, ())))
    assert not r["i2"]["phone_tables_pass"]
    rec = next(x for x in r["i2"]["records"] if x["locator"] == loc)
    assert field_ in [w["field"] for w in rec["wrong"]], rec


PLANTED_IOS = {
    # the attachment mark iOS writes kept as text
    "text": ("UPDATE messages SET body = body || char(65532)"
             " WHERE locator = 'sms/message_row_id=12'",
             "sms/message_row_id=12", "text"),
    # a FaceTime call stored under the phone's own call app
    "app": ("UPDATE calls SET app = 'unknown' WHERE locator = 'callhistory/rowid=3'",
            "callhistory/rowid=3", "app"),
    # a received message with no own line given one receiver
    "party": ("INSERT INTO message_recipients (message_id, account_id) SELECT id, sender_account_id"
              " FROM messages"
              " WHERE locator = 'sms/message_row_id=15'", "sms/message_row_id=15", "party"),
}  # fmt: skip


@pytest.mark.parametrize("fault", sorted(PLANTED_IOS))
def test_each_planted_fault_in_an_ios_phone_table_is_caught(tmp_path, fault):
    sql, loc, field_ = PLANTED_IOS[fault]
    r = _leapp(tmp_path, _ios_edges(), after=lambda db, _o: _sql(db, (sql, ())))
    assert not r["i2"]["phone_tables_pass"]
    rec = next(x for x in r["i2"]["records"] if x["locator"] == loc)
    assert field_ in [w["field"] for w in rec["wrong"]], rec


def test_a_missing_record_or_a_stored_copy_fails_i1_and_i2(tmp_path):
    def plant(db: Path, _order: dict) -> None:
        loc = ("get_sms_mms/msg_id=6",)
        recips = "DELETE FROM message_recipients WHERE message_id IN (SELECT id FROM messages"
        _sql(db, (f"{recips} WHERE locator = ?)", loc),
             ("DELETE FROM messages WHERE locator = ?", loc))  # fmt: skip
        # the skipped Google Messages copy stored after all
        with closing(sqlite3.connect(db)) as conn:
            conn.row_factory = sqlite3.Row
            sql = "SELECT * FROM messages WHERE locator = 'get_sms_mms/msg_id=5'"
            row = dict(conn.execute(sql).fetchone())
            row.update(id="msg:checked:copy", locator="get_googlemessages/rowid=1")
            conn.execute(f"INSERT INTO messages ({', '.join(row)}) VALUES"  # noqa: S608
                         f" ({', '.join('?' * len(row))})", list(row.values()))  # fmt: skip
            conn.commit()

    r = _leapp(tmp_path, _android_edges(), after=plant)
    by_loc = r["i1"]["phone_tables_by_locator"]
    assert by_loc["records_not_stored"]["first"] == ["get_sms_mms/msg_id=6"]
    assert by_loc["records_stored_not_expected"]["first"] == ["get_googlemessages/rowid=1"]
    assert not r["i1"]["pass"] and not r["i2"]["phone_tables_pass"]
    outcome = {x["locator"]: x for x in r["i2"]["records"]}
    assert outcome["get_googlemessages/rowid=1"]["wrong"]
    assert outcome["get_sms_mms/msg_id=6"]["wrong"][0]["field"] == "source_ref"


def test_a_table_lacking_a_column_it_needs_stores_nothing(tmp_path, monkeypatch):
    from eval.synthetic import leapp as synthetic

    headers = tuple(
        h
        for h in synthetic.HEADERS["get_calllog"]
        if (h if isinstance(h, str) else h[0]) != "Partner"
    )
    monkeypatch.setitem(synthetic.HEADERS, "get_calllog", headers)
    lv = _android_edges()
    for row in lv.tables["get_calllog"]:
        row.pop("Partner", None)
    r = _leapp(tmp_path, lv)
    tables = r["i1"]["phone_tables_by_locator"]["tables"]
    assert tables["get_calllog"]["read"] is False
    assert tables["get_calllog"]["why"] == "no column Partner"
    assert r["i1"]["phone_tables_by_locator"]["pass"]
    assert r["i2"]["per_kind"]["call"]["records_in_package"] == 0


def test_the_sweep_runs_on_leapp_phone_tables_and_counts_other_tables_apart(tmp_path):
    """A call in the phone's call log given one party on both sides fails the phone tables; the
    same shape on a table the sample does not cover is counted as outside_scope, never failed."""
    for d in ("clean", "phone", "app"):
        (tmp_path / d).mkdir()
    clean = _leapp(tmp_path / "clean", _android_edges())
    assert clean["i2"]["sweep"]["pass"] and clean["i2"]["sweep"]["outside_scope"] == 0
    assert set(clean["i2"]["number_forms"]) == {"count", "first"}
    sample = json.loads((tmp_path / "clean" / "out" / "sample.json").read_text("utf-8"))
    phone = import_check.leapp_rules.phone_records(tmp_path / "clean" / "out" / "lava")
    apps = import_check.leapp_apps(phone)
    want = {(k, apps[loc]) for k, locs in sample["order"].items() for loc in locs}
    got = {(k, apps[loc]) for k, locs in sample["order"].items() for loc in locs
           if loc in sample["hand_read"]}  # fmt: skip
    assert got == want and len(set(sample["hand_read"])) == len(sample["hand_read"])

    def one_party(where: str) -> Callable[[Path, dict], None]:
        sql = f"UPDATE calls SET to_account_id = from_account_id WHERE locator = '{where}'"
        return lambda db, _o: _sql(db, ("UPDATE calls SET from_account_id = (SELECT id FROM"
                                        " accounts LIMIT 1) WHERE from_account_id IS NULL"
                                        f" AND locator = '{where}'", ()), (sql, ()))  # fmt: skip

    phone = _leapp(tmp_path / "phone", _android_edges(), after=one_party("get_calllog/rowid=1"))
    sw = phone["i2"]["sweep"]
    assert sw["calls_both_sides_one_party"]["first"] == ["get_calllog/rowid=1"]
    assert not phone["i2"]["phone_tables_pass"]
    with closing(sqlite3.connect(tmp_path / "clean" / "out" / "case.db")) as conn:
        (other,) = conn.execute(
            "SELECT locator FROM calls WHERE locator LIKE 'get_whatsapp_call_logs/%'"
        ).fetchone()
    app = _leapp(tmp_path / "app", _android_edges(), after=one_party(other))
    assert app["i2"]["sweep"]["outside_scope"] == 1 and app["i2"]["sweep"]["pass"]


def test_the_leapp_walk_stops_at_n_per_kind(tmp_path):
    r = _leapp(tmp_path, _android_edges(), n=2)
    per = r["i2"]["per_kind"]
    assert per["message"]["compared"] == 2 and per["call"]["compared"] == 2
    assert r["i2"]["phone_tables_pass"]


def test_the_command_writes_its_result_and_refuses_a_used_folder(tmp_path, traps, monkeypatch):
    monkeypatch.chdir(tmp_path)  # a relative out folder, outside the repository
    assert import_check.main(["ufdr", str(traps), "cli", "--seed", "7"]) == 0
    result = json.loads((tmp_path / "cli" / "result.json").read_text("utf-8"))
    assert result["pass"] and result["verdict"] == "pass" and result["seed"] == 7
    assert result["fields"]["message"] == list(import_check.FIELDS["message"])
    assert result["common_mode_limit"] and result["plain_python"]
    assert result["plain_report_member"].endswith("report.xml")
    assert result["checker_peak_memory_bytes"] > 0
    with pytest.raises(SystemExit):
        import_check.main(["ufdr", str(traps), "cli", "--seed", "7"])


def test_the_plain_side_reads_records_as_the_importer_numbers_them(tmp_path):
    """A chat's messages under a lower-case "messages" field and under another field holding
    message models; a TimeStamp field with no value before a StartTime; and an owner the file
    names only in a later record."""
    calls = [
        _call(field("Direction", "Incoming"), _roled(SAM, OWNER)),
        model("Call", field("TimeStamp", None, "TimeStamp"), ts_field("StartTime", T2),
              field("Direction", "Incoming"), _roled(JO, OWNER), id="k-start"),
    ]  # fmt: skip
    me_late = ("+15550100009", None, False)  # flagged as the owner only in the second chat
    chats = [
        model("Chat", field("Source", "Signal"), field("Id", "x"),
              many("Participants", [party(*me_late), party(*JO)]),
              many("messages", [_msg("lower case field", T2, frm=me_late, to=(JO,))],
                   "InstantMessage"),
              many("Extra", [_msg("in another field", T2)], "InstantMessage"), id="cx"),
        model("Chat", field("Source", "Signal"), field("Id", "y"),
              many("Messages", [_msg("flagged here", T2, frm=("+15550100009", None, True),
                                     to=(JO,))], "InstantMessage"), id="cy"),
    ]  # fmt: skip
    package = write_package(tmp_path / "edge.ufdr", report_xml({"Chat": chats, "Call": calls}))
    r = _run(tmp_path, package)
    assert r["i1"]["pass"], r["i1"]["types"]
    assert r["i2"]["pass"], [x for x in r["i2"]["records"] if x["wrong"] or x["not_checked"]]
    locs = {x["locator"] for x in r["i2"]["records"]}
    assert {"Chat[1]/messages[1]", "Chat[1]/Extra[1]", "Call[2]"} <= locs
    # the owner is named only in a later record: the importer settles such directions once
    # every record is read (docs/ingest/sides.md), so it is stored outgoing, as the rules say
    assert r["i2"]["per_kind"]["message"]["notes"] == {}
    (rec,) = [x for x in r["i2"]["records"] if x["locator"] == "Chat[1]/messages[1]"]
    assert "direction" in rec["right"]


def test_a_model_without_a_type_takes_its_model_types(tmp_path):
    """Numbered as the importer counts it (its modelType's type), so later locators line up.
    (The importer itself refuses such a package today: its two reads count it differently.)"""
    untyped = '<model deleted_state="Intact">' + field("Direction", "Outgoing") + "</model>"
    xml = report_xml({"Call": [untyped, _call(field("Direction", "Incoming"))]})
    rows = import_check.plain_dump(write_package(tmp_path / "u.ufdr", xml), tmp_path / "plain")
    assert [r["locator"] for r in rows["calls"]] == ["Call[1]", "Call[2]"]


def test_a_stored_record_under_another_locator_fails_the_counts(tmp_path, traps):
    """Counts alone would agree: the call is stored, under a locator the file does not have."""
    sql = "UPDATE calls SET locator = 'Call[99]' WHERE locator = ?"
    r = _run(tmp_path, traps, lambda db, _s: _sql(db, (sql, (CALL,))))
    assert r["i1"]["records_not_stored"]["first"] == [CALL]
    assert r["i1"]["records_stored_not_expected"]["first"] == ["Call[99]"]
    assert not r["i1"]["pass"]


def test_a_contact_fault_is_written_to_the_result(tmp_path, traps, monkeypatch):
    sql = "DELETE FROM contacts WHERE id LIKE 'contact:%:Contact[1]#2'"
    r = _run(tmp_path, traps, lambda db, _s: _sql(db, (sql, ())))
    assert "source_ref" in _wrong(r, "Contact[1]")
    json.dumps(r)  # a set or tuple never reaches the JSON writer


def test_an_unknown_direction_is_wrong_when_an_earlier_record_named_the_owner(tmp_path):
    flagged = ("+15550100009", None, True)
    plain_me = ("+15550100009", None, False)
    chats = [
        _chat("a", "Signal", [flagged, JO], _msg("first, flagged", T2, frm=flagged, to=(JO,))),
        _chat("b", "Signal", [plain_me, JO], _msg("later, not flagged", T2, frm=plain_me,
                                                   to=(JO,))),
    ]  # fmt: skip
    package = write_package(tmp_path / "o.ufdr", report_xml({"Chat": chats}))
    sql = "UPDATE messages SET direction = 'unknown' WHERE locator = 'Chat[2]/Messages[1]'"
    r = _run(tmp_path, package, lambda db, _s: _sql(db, (sql, ())))
    assert _wrong(r, "Chat[2]/Messages[1]") == ["direction"]


def test_a_date_that_cannot_be_is_not_checked_and_never_stops_the_run(tmp_path):
    calls = [_call(field("Direction", "Incoming"), _roled(SAM, OWNER))]
    calls.append(model("Call", ts_field("TimeStamp", "2022-02-30T10:00:00+00:00"),
                       field("Direction", "Outgoing"), _roled(OWNER, SAM), id="k-bad"))  # fmt: skip
    r = _run(tmp_path, write_package(tmp_path / "d.ufdr", report_xml({"Call": calls})))
    assert r["i2"]["per_kind"]["call"]["fields"]["time"]["not_checked"] == 1
    assert r["i2"]["not_met"] == ["call.time"]


def test_a_plain_reader_failure_keeps_the_timing_and_runs_nothing_else(tmp_path, traps,
                                                                       monkeypatch):  # fmt: skip
    monkeypatch.setattr(import_check, "DUMP", tmp_path / "no_such_reader.py")
    out = tmp_path / "out"
    assert import_check.main(["ufdr", str(traps), str(out), "--seed", "1"]) == 1
    r = json.loads((out / "result.json").read_text("utf-8"))
    assert r["pass"] is None and r["verdict"].startswith("I6 only; I1 and I2 not run")
    assert r["i6"]["import_seconds"] >= 0 and r["i1"]["pass"] is None


def _owner_case(tmp_path: Path, *chats: str) -> dict:
    return _run(tmp_path, write_package(tmp_path / "w.ufdr", report_xml({"Chat": list(chats)})))


def test_owner_marks_the_importer_meets_another_way_are_accepted(tmp_path):
    """A name-only party flagged once, and an owner flagged only on an embedded original: the
    importer may store the later unflagged messages as outgoing; accepted, counted as weak."""
    me_named, me_plain = (None, "Me", True), (None, "Me", False)
    embedded = model("InstantMessage", one("From", party("tg-me", None, True)),
                     field("Body", "original"), id="e1")  # fmt: skip
    holder = model("InstantMessage", one("From", party(*JO_TG)), field("Body", "fwd"),
                   ts_field("TimeStamp", T2),
                   one("EmbeddedInstantMessage", embedded, "InstantMessage"), id="h1")  # fmt: skip
    r = _owner_case(
        tmp_path,
        _chat("n", "Telegram", [JO_TG], _msg("named", T2, frm=me_named, to=(JO_TG,)),
              _msg("again", T2, frm=me_plain, to=(JO_TG,))),
        _chat("e", "Telegram", [JO_TG], holder,
              _msg("from me", T2, frm=("tg-me", None, False), to=(JO_TG,))),
    )  # fmt: skip
    assert r["i2"]["pass"], [x for x in r["i2"]["records"] if x["wrong"]]


def test_a_copy_written_with_and_without_plus_one_is_one_message(tmp_path):
    """The Android stores write one number both ways; the importer drops the copy, and the
    check agrees it says what the message kept says. Record states compare in any case."""
    jo_plain = ("5550100002", "Jo", False)
    r = _owner_case(
        tmp_path,
        _chat("53", "Native Messages", [OWNER, JO],
              _msg("same", T1B, Identifier="content://sms/48", Type="Sms", Folder="Inbox")),
        _chat("53", "Native Messages", [OWNER, jo_plain],
              model("InstantMessage", one("From", party(*jo_plain)),
                    many("To", [party(*OWNER)]), field("Body", "same"),
                    ts_field("TimeStamp", T1B), field("Type", "Sms"), field("Folder", "Inbox"),
                    id="m-copy", deleted_state="intact ")),
    )  # fmt: skip
    assert r["i1"]["types"]["Chat"]["skipped"] == {"held_twice": 1}, r["i1"]["types"]["Chat"]
    assert r["i1"]["held_twice_problems"] == [] and r["i1"]["pass"]


def test_a_mark_on_a_dropped_copy_never_makes_unknown_wrong(tmp_path):
    flagged = (OWNER[0], None, True)
    unflagged = (OWNER[0], None, False)
    r = _owner_case(
        tmp_path,
        _chat("53", "Native Messages", [JO],
              _msg("hi", T1B, frm=unflagged, to=(JO,), Identifier="content://sms/9", Type="Sms",
                   Folder="Sent")),
        _chat("53", "Native Messages", [JO],
              _msg("hi", T1B, frm=flagged, to=(JO,), Type="Sms", Folder="Sent")),
        _chat("x", "Native Messages", [JO], _msg("later", T2, frm=unflagged, to=(JO,))),
    )  # fmt: skip
    assert r["i2"]["pass"], [x for x in r["i2"]["records"] if x["wrong"]]


# ---------------------------------------------------------------- review round 5


def _embedded_package(path: Path) -> Path:
    """A forward carrying three originals in two fields: one whose id an earlier message has
    (not imported again), one whose id only a later chat's message has (imported here, and the
    later message still is), and one with no id."""

    def orig(body: str, mid: str | None) -> str:
        attrs = {"id": mid} if mid else {}
        return model("InstantMessage", one("From", party(*SAM)), field("Body", body), **attrs)

    holder = model(
        "InstantMessage", one("From", party(*JO_TG)), field("Body", "fwd"),
        ts_field("TimeStamp", T2),
        one("EmbeddedInstantMessage", orig("seen before", "early"), "InstantMessage"),
        many("embeddedInstantMessage", [orig("seen later", "late"), orig("no id", None)],
             "InstantMessage"),
        id="h1",
    )  # fmt: skip
    chats = [
        _chat("a", "Telegram", [JO_TG], _msg("early one", T2, frm=JO_TG, to=None, mid="early")),
        _chat("b", "Telegram", [JO_TG], holder),
        _chat("c", "Telegram", [JO_TG], _msg("late one", T2, frm=JO_TG, to=None, mid="late")),
    ]  # fmt: skip
    return write_package(path, report_xml({"Chat": chats}))


def test_embedded_rows_are_checked_by_locator(tmp_path):
    package = _embedded_package(tmp_path / "e.ufdr")
    r = _run(tmp_path, package)
    emb = r["i1"]["embedded_messages"]
    assert emb == {"expected": 2, "stored": 2, "not_stored": [], "stored_not_expected": [],
                   "pass": True}, emb  # fmt: skip
    assert r["i1"]["pass"], r["i1"]
    # the importer drops one it should keep, or keeps one it should not
    for sql, key in (
        ("DELETE FROM messages WHERE locator = 'Chat[2]/Messages[1]/Embedded[3]'", "not_stored"),
        ("UPDATE messages SET locator = 'Chat[2]/Messages[1]/Embedded[1]' "
         "WHERE locator = 'Chat[2]/Messages[1]/Embedded[2]'", "stored_not_expected"),
    ):  # fmt: skip
        bad = _run(tmp_path / key, package, lambda db, _s, q=sql: _sql(db, (q, ())))
        assert bad["i1"]["embedded_messages"][key], bad["i1"]["embedded_messages"]
        assert not bad["i1"]["pass"]


def test_the_phones_own_accounts_are_counted(tmp_path, traps):
    ok = _run(tmp_path, traps)
    assert ok["i1"]["accounts"]["plain"] == 1 and ok["i1"]["accounts"]["pass"]

    def misfile(db: Path, _s) -> None:
        with closing(sqlite3.connect(db)) as conn:
            (payload,) = conn.execute("SELECT payload_json FROM source_coverage").fetchone()
            p = json.loads(payload)
            for t in p["tables"]:
                if t["name"] == "UserAccount":
                    t["rows_imported"] -= 1
                    t["rows_skipped"] = {"account_without_identifier": 1}
            conn.execute("UPDATE source_coverage SET payload_json = ?", (json.dumps(p),))
            conn.commit()

    bad = _run(tmp_path / "bad", traps, misfile)
    assert not bad["i1"]["accounts"]["pass"] and not bad["i1"]["pass"]
    # an account with no identifier is skipped, and the check agrees
    xml = report_xml(
        {
            "UserAccount": [model("UserAccount", field("Source", "Signal"), id="u0")],
            "Call": [_call(field("Direction", "Incoming"), _roled(SAM, OWNER))],
        }
    )
    r = _run(tmp_path / "none", write_package(tmp_path / "none.ufdr", xml))
    acc = r["i1"]["accounts"]
    assert acc["skipped"] == {"account_without_identifier": 1} and acc["pass"], acc


def test_a_malformed_stored_value_is_wrong_and_never_stops_the_run(tmp_path, traps):
    r = _run(tmp_path, traps, lambda db, _s: _sql(
        db, ("UPDATE messages SET ts_utc = 'garbage' WHERE locator = ?", (OTHER,)),
        ("UPDATE contacts SET id = 'contact:checked:Contact[1]#x' WHERE id LIKE ?",
         ("contact:%:Contact[1]#2",))))  # fmt: skip
    assert "time.ts_utc" in _wrong(r, OTHER)
    assert "source_ref" in _wrong(r, "Contact[1]")
    json.dumps(r)


def test_the_report_is_picked_as_the_importer_picks_it(tmp_path):
    import zipfile

    def pick(*names: str) -> str:
        p = tmp_path / f"z{next(_ids)}.zip"
        with zipfile.ZipFile(p, "w") as z:
            for n in names:
                z.writestr(n, "" if n.endswith("/") else "<x/>")
        with zipfile.ZipFile(p) as z:
            return import_check._report_member(z).filename

    # zipfile itself turns \\ into / on Windows, so compare the names as normalised
    assert import_check._member_name(pick("Report\\report.xml", "a/b/report.xml")) == (
        "Report/report.xml"
    )
    assert pick("/report.xml", "x/report.xml") == "/report.xml"
    assert pick("report.xml/", "a/REPORT.XML") == "a/REPORT.XML"
    with pytest.raises(import_check.PlainReaderFailed):
        pick("a/report.xml", "./b/report.xml")


def test_a_missing_plain_interpreter_keeps_the_timing(tmp_path, traps):
    out = tmp_path / "out"
    argv = ["ufdr", str(traps), str(out), "--seed", "1", "--plain-python", "/no/such/python"]
    assert import_check.main(argv) == 1
    r = json.loads((out / "result.json").read_text("utf-8"))
    assert r["verdict"].startswith("I6 only") and r["i6"]["import_seconds"] >= 0
    assert r["plain_python"] is None


def test_a_leapp_plain_failure_keeps_the_timing(tmp_path, monkeypatch):
    from eval.validation import score_leapp

    def broken(_zip: Path, _folder: Path) -> None:
        raise SystemExit("score: no manifest")

    monkeypatch.setattr(score_leapp, "_extract", broken)
    zipped = _android().write_zip(tmp_path / "and.zip")
    out = tmp_path / "out"
    assert import_check.main(["leapp", str(zipped), str(out), "--seed", "7"]) == 1
    r = json.loads((out / "result.json").read_text("utf-8"))
    assert r["verdict"].startswith("I6 only") and "no manifest" in r["verdict"]
    assert r["i6"]["import_seconds"] >= 0 and r["pass"] is None


# ---------------------------------------------------------------- review round 7


def test_direction_words_are_read_past_invisible_marks():
    assert import_rules.first_word("​Sent") == "sent"
    assert import_rules.first_word("﻿Incoming call") == "incoming"
    assert import_rules.first_word("​") == ""
    assert import_rules.message_direction({"Folder": "​Sent"}) == "outgoing"


def test_a_copy_the_rules_can_name_the_owner_for_on_one_side_only_is_accepted(tmp_path):
    """The owner is flagged only on an embedded original first (the importer marks it then),
    and on a sender only between the message kept and its copy: the rules allow outgoing for
    the kept one and give it for the copy, and the importer stored outgoing."""
    flagged, unflagged = (OWNER[0], None, True), (OWNER[0], None, False)
    original = model("InstantMessage", one("From", party(*flagged)), field("Body", "orig"),
                     id="e-own")  # fmt: skip
    holder = model("InstantMessage", one("From", party(*JO)), many("To", [party(*unflagged)]),
                   field("Body", "fwd"), ts_field("TimeStamp", T2),
                   one("EmbeddedInstantMessage", original, "InstantMessage"),
                   id="h-own")  # fmt: skip
    r = _owner_case(
        tmp_path,
        _chat("x", "Native Messages", [JO], holder),
        _chat("53", "Native Messages", [JO],
              _msg("hi", T1B, frm=unflagged, to=(JO,), Identifier="content://sms/9", Type="Sms")),
        _chat("y", "Native Messages", [JO], _msg("mark", T2, frm=flagged, to=(JO,))),
        _chat("53", "Native Messages", [JO], _msg("hi", T1B, frm=unflagged, to=(JO,), Type="Sms")),
    )  # fmt: skip
    assert r["i1"]["types"]["Chat"]["skipped"] == {"held_twice": 1}, r["i1"]["types"]["Chat"]
    assert r["i1"]["held_twice_problems"] == [] and r["i1"]["pass"], r["i1"]


def test_the_plain_keys_are_written_only_for_the_import_check(tmp_path, traps):
    import zipfile

    from eval.validation import dump_ufdr

    xml = tmp_path / "report.xml"
    with zipfile.ZipFile(traps) as z:
        xml.write_bytes(z.read(import_check._report_member(z)))
    dump_ufdr.main([str(xml), str(tmp_path / "d")])
    row = json.loads((tmp_path / "d" / "calls.jsonl").read_text("utf-8").splitlines()[0])
    assert not {"locator", "fields", "models", "embedded"} & set(row)


# ---------------------------------------------------------------- Grok round 1


def _selection_edge_xml() -> str:
    """A chat with a lower-case messages field and a message model in another field, a call
    outside decodedData, and a call model without a type attribute."""
    chat = model(
        "Chat", field("Source", "Signal"), field("Id", "z"),
        many("Messages", [_msg("in Messages", T2)], "InstantMessage"),
        many("messages", [_msg("in messages", T2)], "InstantMessage"),
        many("PinnedMessages", [_msg("pinned", T2)], "InstantMessage"),
        id="cz",
    )  # fmt: skip
    untyped = '<model deleted_state="Intact" id="k-untyped">' + field("Direction", "Outgoing")
    xml = report_xml({"Chat": [chat], "Call": [_call(field("Direction", "Incoming")),
                                               untyped + "</model>"]})  # fmt: skip
    outside = '<model type="Call" deleted_state="Intact" id="k-outside"></model>'
    return xml.replace("<decodedData>", f"<sections2>{outside}</sections2><decodedData>")


def test_the_default_dump_keeps_the_rows_the_keys_cite(tmp_path):
    """Without --import-check the dump selects records as it did before this checker (the
    validation keys cite those rows); with it, as the importer does. accounts.jsonl is a new
    file either way."""
    from eval.validation import dump_ufdr

    xml = tmp_path / "report.xml"
    xml.write_text(_selection_edge_xml(), "utf-8")

    def rows(out: str, *flag: str) -> dict[str, list[dict]]:
        dump_ufdr.main([str(xml), str(tmp_path / out), *flag])
        return {k: [json.loads(x) for x in (tmp_path / out / f"{k}.jsonl").read_text(
            "utf-8").splitlines()] for k in ("messages", "calls")}  # fmt: skip

    old = rows("default")
    assert [m["body"] for m in old["messages"]] == ["in Messages"]
    # the typed call in decodedData and the one outside it; the untyped one is not read
    assert len(old["calls"]) == 2 and "k-outside" in {c["id"] for c in old["calls"]}
    assert "k-untyped" not in {c["id"] for c in old["calls"]}
    new = rows("check", "--import-check")
    assert [m["body"] for m in new["messages"]] == ["in Messages", "in messages", "pinned"]
    assert sorted(c["locator"] for c in new["calls"]) == ["Call[1]", "Call[2]"]
    assert "k-outside" not in {c["id"] for c in new["calls"]}


# ---------------------------------------------------------------- scored run 2026-12-16: F1, F2


def receivers_package(path: Path) -> Path:
    """The shapes behind F1 and F2 of the first scored run, and the two it ruled on: an incoming
    SMS whose To is only the owner's mark, in a chat writing the sender's number without +1
    (F1); a chat message with no To from the owner's id, whose chat member carries a name (F2);
    a sender marked owner and not owner (TikTok); a From written again as the To (imo)."""
    mark_only = (None, None, True)
    dfir = ("+19198887386", "Two", False)
    me_ch = ("981982138", "Deefer", True)
    tik_me = ("6789", "Me", True)
    imo = ("(919) 888-7386", "Two", False)
    chats = [
        _chat("17", "Native Messages", [mark_only, ("9198887386", "Two", False)],
              _msg("Agreed. ", T1, frm=dfir, to=(mark_only,), Folder="Inbox"),
              _msg("no to", T1B, frm=dfir, to=None)),
        _chat("ch", "Clubhouse", [("660948054", None, False), me_ch],
              model("InstantMessage", one("From", model("Party", field("Identifier",
                    "981982138"))), field("Body", "World Cup?"), ts_field("TimeStamp", T2),
                    id="f2")),
        _chat("tt", "TikTok", [tik_me, ("1234", "Al", False)],
              _msg("x", T2, frm=("6789", "Me", False), to=None)),
        _chat("im", "imo", [("2000", "Two", False), imo], _msg("", T2, frm=imo, to=(imo,))),
        # a To carrying only the owner's mark, no Folder: received, no receiver stored
        _chat("wa", "WhatsApp", [OWNER, JO], _msg("mark", T2, frm=JO, to=(mark_only,))),
        # imo's From = To on a message embedded in another
        _chat("im2", "imo", [("2000", "Two", False), imo],
              model("InstantMessage", one("From", party(*imo)), field("Body", "see"),
                    ts_field("TimeStamp", T2), many("EmbeddedInstantMessage",
                    [_msg("fwd", T2, frm=imo, to=(imo,))], "InstantMessage"), id="emb-holder")),
        # after TikTok's contradicted mark: the account is not the owner's, so unknown
        _chat("tt2", "TikTok", [("1234", "Al", False)],
              model("InstantMessage", one("From", model("Party", field("Identifier", "6789"))),
                    field("Body", "later"), ts_field("TimeStamp", T2), id="tik-later")),
        # marks that disagree across two spellings of one number
        _chat("nm", "Native Messages", [("9195550100", "Me", True), JO],
              _msg("spell", T2, frm=("+19195550100", None, False), to=None)),
    ]  # fmt: skip
    x = ("+15550100009", "X", False)
    sms = [
        # sent, its role-less party the sender's own number: the package names it twice
        model("SMS", field("Source", "Native Messages"), field("Folder", "Sent"),
              one("From", party(*OWNER)),
              many("Parties", [model("Party", field("Identifier", OWNER[0]))]), field("Body", "s"),
              ts_field("TimeStamp", T2), id="sms-twice"),
        # its From says not the owner, its role-less party says the owner
        model("SMS", field("Source", "Native Messages"), one("From", party(*x)),
              many("Parties", [party(x[0], "X", True)]), field("Body", "d"),
              ts_field("TimeStamp", T2), id="sms-marks"),
    ]  # fmt: skip
    call = _call(field("Direction", "Outgoing"), _roled(OWNER, OWNER))
    return write_package(path, report_xml({"Chat": chats, "SMS": sms, "Call": [call]}))


@pytest.fixture(scope="module")
def receivers(tmp_path_factory) -> Path:
    return receivers_package(tmp_path_factory.mktemp("receivers") / "receivers.ufdr")


_AT = ((1, 1), (1, 2), (2, 1), (3, 1), (4, 1), (5, 1), (6, 1))
F1, F1B, F2, TIK, IMO, WA, HOLDER = (f"Chat[{c}]/Messages[{m}]" for c, m in _AT)
EMB, SMS_TWICE, SMS_MARKS = f"{HOLDER}/Embedded[1]", "SMS[1]", "SMS[2]"


def test_the_receiver_shapes_pass_and_the_package_written_ones_are_explained(tmp_path, receivers):
    r = _run(tmp_path, receivers)
    assert r["i1"]["pass"], r["i1"]
    assert r["i2"]["pass"], [x for x in r["i2"]["records"] if x["wrong"]]
    sw = r["i2"]["sweep"]
    # an SMS names its sender again as its counterpart; imo's From written again as its To
    # (also inside another message) and the call naming the owner on both sides now store no
    # side at all (docs/ingest/sides.md, rows M3 and C2), so the sweep never meets them
    assert sw["messages_sender_among_recipients"] == {
        "count": 1, "written_so": 1, "not_written_so": 0, "first": []}  # fmt: skip
    assert sw["calls_both_sides_one_party"]["count"] == 0 and sw["pass"]
    with closing(sqlite3.connect(tmp_path / "out" / "case.db")) as conn:
        got = dict(conn.execute("SELECT locator, direction FROM messages"))
        sides = conn.execute(
            "SELECT sender_account_id, (SELECT COUNT(*) FROM message_recipients r"
            " WHERE r.message_id = m.id) FROM messages m WHERE locator = ?",
            (IMO,),
        ).fetchone()
    assert got[IMO] == "unknown" and sides == (None, 0)
    assert (got[TIK], got[SMS_MARKS], got[WA], got[F2]) == ("unknown", "unknown", "incoming",
                                                            "outgoing")  # fmt: skip
    assert {IMO, EMB, SMS_TWICE} <= set(got)
    assert (got["Chat[7]/Messages[1]"], got["Chat[8]/Messages[1]"]) == ("unknown", "unknown")
    assert set(r["i2"]["number_forms"]) == {"count", "first"}  # listed, never part of the pass


def _add_recipient(ident: str, app: str, locator: str) -> Callable[[Path, dict], None]:
    def plant(db: Path, _order: dict) -> None:
        aid = f"acct:{import_check.SOURCE_ID}:{app}:{ident}"
        _sql(db, ("INSERT OR IGNORE INTO accounts (id, source_id, locator, app, identifier)"
                  " VALUES (?, ?, ?, ?, ?)", (aid, import_check.SOURCE_ID, locator, app, ident)),
             ("INSERT INTO message_recipients (message_id, account_id) VALUES (?, ?)",
              (f"msg:{import_check.SOURCE_ID}:{locator}", aid)))  # fmt: skip

    return plant


@pytest.mark.parametrize(
    ("plant", "locator"),
    [
        # F1 as stored by the old importer: the sender's own number, as the chat writes it
        (_add_recipient("9198887386", "Native Messages", F1B), F1B),
        # F2: the sender's own account among its recipients
        (_add_recipient("981982138", "Clubhouse", F2), F2),
    ],
)
def test_each_receiver_defect_planted_is_caught_by_the_field_check_and_the_sweep(
    tmp_path, receivers, plant, locator
):
    r = _run(tmp_path, receivers, plant)
    assert "party" in _wrong(r, locator)
    sw = r["i2"]["sweep"]["messages_sender_among_recipients"]
    assert sw["first"] == [locator] and not r["i2"]["sweep"]["pass"] and not r["i2"]["pass"]


def test_a_call_given_one_party_on_both_sides_is_caught_by_the_sweep(tmp_path, receivers):
    def plant(db: Path, _order: dict) -> None:
        _sql(db, ("UPDATE calls SET to_account_id = (SELECT id FROM accounts WHERE identifier ="
                  " '660948054'), from_account_id = (SELECT id FROM accounts WHERE identifier ="
                  " '660948054')", ()))  # fmt: skip

    r = _run(tmp_path, receivers, plant)
    assert r["i2"]["sweep"]["calls_both_sides_one_party"]["first"] == ["Call[1]"]
    assert not r["i2"]["pass"]


def _exact(a, b, app) -> bool:
    return (a.identifier, a.name) == (b.identifier, b.name)


@pytest.mark.parametrize(("defects", "wrong"), [(("exact",), F2), (("exact", "to"), F1)])
def test_the_old_importer_fails_the_check(tmp_path, receivers, monkeypatch, defects, wrong):
    """The importer as it was before the fix, run in this process: the check fails it. (F1 needs
    both old steps: the dropped To, then the sender's number kept among the members.)"""
    from core.ingest import cellebrite_common, ufdr

    monkeypatch.setattr(cellebrite_common, "same_party", _exact)
    if "to" in defects:
        monkeypatch.setattr(ufdr._ModelRow, "written", lambda self, f: bool(self.parties(f)))
    monkeypatch.setattr(
        import_check,
        "run_import",
        lambda fmt, package, db: {"import_seconds": import_check.import_into(fmt, package, db),
                                  "process_seconds": 0, "peak_memory_bytes": None},
    )  # fmt: skip
    r = _run(tmp_path, receivers)
    assert "party" in _wrong(r, wrong) and not r["i2"]["pass"]
    assert wrong in r["i2"]["sweep"]["messages_sender_among_recipients"]["first"]


def test_each_apps_extra_hand_read_record_is_drawn_by_the_seed_not_the_chats_first():
    """The record added for an app the 30 miss is the earliest in the seeded order, so a chat's
    first message (often a system row) is never a fixed, knowable target."""
    drawn = [f"Chat[1]/Messages[{i}]" for i in range(1, 31)]
    apps = {loc: "WhatsApp" for loc in drawn}
    late = ["Chat[2]/Messages[5]", "Chat[2]/Messages[1]"]
    apps |= {loc: "Signal" for loc in late}
    for tail in (late, late[::-1]):
        order = {"message": drawn + tail, "call": [], "contact": []}
        assert import_check.hand_read(order, apps) == [*drawn, tail[0]]


def test_numbers_stored_in_two_written_forms_are_listed_as_a_fact():
    conn = sqlite3.connect(":memory:")
    apply_schema(conn)
    conn.execute("PRAGMA foreign_keys = OFF")  # accounts only: no source row needed
    rows = [
        ("Native Messages", "+19198887386"), ("Native Messages", "9198887386"),
        ("Phone", "(919) 888-7386"), ("WhatsApp", "+19198887386"),
        ("Native Messages", "+15550100002"), ("WhatsApp", "15550100002@s.whatsapp.net"),
        ("Clubhouse", "981982138"), ("Phone", "22000"),
    ]  # fmt: skip
    conn.executemany(
        "INSERT INTO accounts (id, source_id, locator, app, identifier) VALUES (?, ?, 'x', ?, ?)",
        [(f"a{i}", import_check.SOURCE_ID, app, ident) for i, (app, ident) in enumerate(rows)],
    )
    got = import_check.number_forms(conn)
    assert got == {"count": 1, "first": [{"number": "9198887386", "forms": {
        "(919) 888-7386": ["Phone"], "+19198887386": ["Native Messages", "WhatsApp"],
        "9198887386": ["Native Messages"]}}]}  # fmt: skip


def test_the_sweep_never_reads_a_name_only_account_as_the_sender():
    """A name-only account keeps its display name in accounts.identifier: a recipient named
    'Mike' is not the sender whose id is 'Mike'."""
    conn = sqlite3.connect(":memory:")
    apply_schema(conn)
    conn.execute("PRAGMA foreign_keys = OFF")  # the rows the sweep reads, nothing else
    src = import_check.SOURCE_ID
    ids = (f"acct:{src}:x:Mike", f"acct:{src}:x:name:thr:Mike")
    conn.executemany(
        "INSERT INTO accounts (id, source_id, locator, app, identifier) VALUES (?, ?, 'l', 'x', ?)",
        [(a, src, "Mike") for a in ids],
    )
    conn.execute(
        "INSERT INTO messages (id, source_id, locator, thread_id, sender_account_id, direction,"
        " body) VALUES ('m1', ?, 'Chat[1]/Messages[1]', 't', ?, 'unknown', '')",
        (src, ids[0]),
    )
    conn.execute(
        "INSERT INTO message_recipients (message_id, account_id) VALUES ('m1', ?)", (ids[1],)
    )
    got = import_check.sweep(conn, lambda hits: set())
    assert got["messages_sender_among_recipients"]["count"] == 0 and got["pass"]
    assert import_check.number_forms(conn)["count"] == 0


def test_a_name_only_party_written_as_both_from_and_to_is_explained(tmp_path):
    bob = (None, "Bob", False)
    chat = _chat("nb", "Signal", [bob, ("2000", "Al", False)], _msg("hi", T2, frm=bob, to=(bob,)))
    package = write_package(tmp_path / "nb.ufdr", report_xml({"Chat": [chat]}))
    r = _run(tmp_path, package)
    sw = r["i2"]["sweep"]["messages_sender_among_recipients"]
    assert sw["count"] == 1 and sw["written_so"] == 1 and r["i2"]["sweep"]["pass"]


def test_an_unread_to_still_lets_the_chats_owner_member_name_the_owner(tmp_path):
    """A To of only the owner's mark: the chat's members are not receivers, but the member
    marked as the owner's still names the phone's own account; a later unmarked message from
    that number is then sent. The checker reads the owner the same way."""
    me = ("9195550100", "Me", True)
    later = model("InstantMessage", one("From", model("Party", field("Identifier", "9195550100"))),
                  field("Body", "later"), ts_field("TimeStamp", T2), id="ur-later")  # fmt: skip
    chats = [
        _chat("u1", "Native Messages", [me, JO], _msg("in", T1, frm=JO, to=((None, None, True),))),
        _chat("u2", "Native Messages", [SAM], later),
    ]
    package = write_package(tmp_path / "ur.ufdr", report_xml({"Chat": chats}))
    r = _run(tmp_path, package)
    assert r["i2"]["pass"], [x for x in r["i2"]["records"] if x["wrong"]]
    with closing(sqlite3.connect(tmp_path / "out" / "case.db")) as conn:
        got = dict(conn.execute("SELECT locator, direction FROM messages"))
    assert got == {"Chat[1]/Messages[1]": "incoming", "Chat[2]/Messages[1]": "outgoing"}


# ---------------------------------------------------------------- side and direction table


def test_planted_g1_and_g2_rows_are_caught(tmp_path):
    """The two failure families of scored run 2 (docs/ingest/sides.md), planted back into a
    clean import of their synthetic shapes: G2, a received Line message stored outgoing with its
    sender (the package's Status says Sent, its chat marks the owner's own id); G1, an Instagram
    call with Role General parties stored with the owner as callee and no caller."""
    from tests.test_sides_table import _shapes_package

    package = _shapes_package(tmp_path / "shapes.ufdr")
    acct = "(SELECT id FROM accounts WHERE identifier = ?)"
    plant = [
        (f"UPDATE messages SET direction = 'outgoing', sender_account_id = {acct}"  # noqa: S608
         " WHERE locator = 'Chat[1]/Messages[1]'", ("line-ann",)),
        (f"UPDATE calls SET from_account_id = NULL, to_account_id = {acct}"  # noqa: S608
         " WHERE locator = 'Call[1]'", ("ig-me",)),
    ]  # fmt: skip
    clean = _run(tmp_path / "clean", package)
    assert clean["i2"]["pass"], [x for x in clean["i2"]["records"] if x["wrong"]]
    r = _run(tmp_path / "planted", package, lambda db, _o: _sql(db, *plant))
    assert sorted(_wrong(r, "Chat[1]/Messages[1]")) == ["direction", "party"]
    assert _wrong(r, "Call[1]") == ["party"]
    assert not r["i2"]["pass"]
