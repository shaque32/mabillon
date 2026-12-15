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
        {"Chat": chats, "InstantMessage": standalone, "SMS": sms, "MMS": mms, "Call": calls,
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
    return import_check.check_ufdr(package, tmp_path / "out", n=n, after_import=after)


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
    assert not any(k.startswith("not_checked") for v in per.values() for k in v), per
    assert per["call"]["records"] == 7 and per["contact"]["records"] == 2


def test_the_rules_read_the_traps_from_the_plain_rows(tmp_path, traps):
    rows = import_check.plain_dump(traps, tmp_path / "plain")
    by = {r["locator"]: r for r in rows["messages"] + rows["calls"] + rows["contacts"]}
    chats = {r["locator"]: r for r in rows["chats"]}
    calls = {loc: import_rules.call(by[loc]) for loc in by if loc.startswith("Call[")}
    assert [calls[f"Call[{i}]"]["direction"] for i in range(1, 6)] == [
        "missed", "outgoing", "missed", "incoming", "unknown",
    ]  # fmt: skip
    assert [calls[f"Call[{i}]"]["duration"] for i in range(1, 5)] == [None, 0, 93784, 65]
    assert calls["Call[5]"]["party"] == {"caller": None, "callee": None}
    assert calls["Call[4]"]["party"] == {"caller": SAM[0], "callee": None}
    g = import_rules.message(by["Chat[3]/Messages[1]"], chats["Chat[3]"])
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

    def look(db: Path, sample: dict[str, list[str]]) -> None:
        seen.append(json.loads((tmp_path / "out" / "sample.json").read_text("utf-8")))

    r = _run(tmp_path, package, look)
    (first,) = seen
    assert first["seed"] == import_check.SEED and first["n_per_kind"] == 300
    assert len(first["sample"]["message"]) == 300  # 1,031 messages: 300 drawn
    assert len(first["sample"]["call"]) == r["i1"]["types"]["Call"]["plain"]  # fewer: all
    rows = import_check.plain_dump(package, tmp_path / "again")
    assert import_check.draw(rows, import_check.SEED, 300) == first["sample"]
    assert import_check.draw(rows, import_check.SEED + 1, 300) != first["sample"]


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


# ---------------------------------------------------------------- LEAPP: I1 and I6


def test_a_leapp_package_gets_counts_and_timing(tmp_path):
    lv: Lava = _android()
    zipped = lv.write_zip(tmp_path / "and.zip")
    out = tmp_path / "out"
    out.mkdir()
    r = import_check.check_leapp(zipped, out, import_check.Path(import_check.__file__).with_name(
        "lava_kinds.json"))  # fmt: skip
    assert r["i1"]["pass"], r["i1"]
    assert r["i2"]["pass"] is None and r["i6"]["import_seconds"] >= 0


def test_the_command_writes_its_result_and_refuses_a_used_folder(tmp_path, traps):
    out = tmp_path / "cli"
    assert import_check.main(["ufdr", str(traps), str(out)]) == 0
    result = json.loads((out / "result.json").read_text("utf-8"))
    assert result["pass"] and result["seed_is_preregistered"]
    assert result["fields"]["message"] == list(import_check.FIELDS["message"])
    with pytest.raises(SystemExit):
        import_check.main(["ufdr", str(traps), str(out)])
