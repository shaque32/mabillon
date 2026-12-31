"""The import check over every stored row (eval/validation/import_whole.py).

Each fault below is planted in the case database of a clean import, with the import's own row digest
and counts made to agree, as a wrong importer would leave them. The recheck of 2026-12-30 planted
them by hand and import check 1.4.4 passed 20 of the 37; here every one must fail. One import is
made per package and each fault runs on a copy of it.
"""

import json
import shutil
import sqlite3
from collections.abc import Callable
from contextlib import closing
from pathlib import Path

import pytest

import core
from core.ingest import rows_digest
from core.review import audit_log
from eval.synthetic.ufdr import field, many, model, one, party, report_xml, ts_field, write_package
from eval.validation import (
    import_check,
    import_file,
    import_rules,
    import_whole,
    leapp_rules,
)
from tests import test_ufdr_same_id as same_id
from tests.test_import_check import A_ALICE, A_OWNER, _android_apps, _android_edges, _ios_edges

KINDS = Path(import_check.__file__).with_name("lava_kinds.json")

ME, AL, BO, CY = (
    ("me1", "Owner", True),
    ("al1", "Al", False),
    ("bo1", "Bo", False),
    ("cy1", "Cy", False),
)
LINE, AL_NO = ("+15550100001", "Owner", True), ("+15550100002", "Al", False)
PICTURE = b"synthetic picture bytes"


def _ts(n: int) -> str:
    return f"2026-03-{1 + n // 20:02d}T{n % 20:02d}:10:00.000-05:00"


def _msg(i: str, app: str, frm, to, body: str, n: int, *more: str, **attrs: str) -> str:
    return model(
        "InstantMessage", field("Source", app), one("From", party(*frm)),
        *([many("To", [party(*t) for t in to])] if to else []), field("Body", body),
        ts_field("TimeStamp", _ts(n)), *more, id=i, **attrs,
    )  # fmt: skip


def _chat(cid: str, app: str, name: str | None, members, messages: list[str]) -> str:
    return model(
        "Chat", field("Source", app), field("Id", cid), *([field("Name", name)] if name else []),
        many("Participants", [party(*m) for m in members]),
        many("Messages", messages, "InstantMessage"), id=cid,
    )  # fmt: skip


def phone(path: Path, *more_chats: str) -> Path:
    """Chats in two apps with an attachment held in the package, a record state, an embedded
    message, a forward with its author, two people of one name, SMS threads, calls and accounts."""
    picture = many(
        "Attachments",
        [
            model("Attachment", field("Filename", "p.jpg"), field("ContentType", "image/jpeg"),
                  file_id="f1"),
            model("Attachment", file_id="f2"),  # no name: its file's
        ],
        "Attachment",
    )  # fmt: skip
    quoted = many(
        "EmbeddedInstantMessage",
        [_msg("e1", "WhatsApp", AL, [ME], "the quoted words", 2, deleted_state="Deleted")],
        "InstantMessage",
    )
    forward = many("MessageExtraData", [model("MessageLabel", field("Label", "Forwarded"))])
    ms = [
        _msg(f"m{n}", "WhatsApp", ME if n % 2 else AL, [AL if n % 2 else ME], f"one to one {n}", n)
        for n in range(8)
    ]
    ms[3] = _msg("m3", "WhatsApp", ME, [AL], "with pictures", 3, picture)
    ms[4] = _msg("m4", "WhatsApp", AL, [ME], "was removed", 4, deleted_state="Deleted")
    ms[5] = _msg("m5", "WhatsApp", ME, [AL], "holds another", 5, quoted)
    ms[6] = _msg("m6", "WhatsApp", AL, [ME], "passed on", 6, forward, quoted.replace("e1", "e2"))
    ms[7] = _msg("m7", "WhatsApp", ME, [AL], "state not said", 7, deleted_state="Unknown")
    people = (ME, AL, BO, CY)
    group = [_msg(f"g{n}", "WhatsApp", people[n % 4], [], f"group {n}", 20 + n) for n in range(8)]
    mum = (None, "Mum", False)
    texts = [
        _msg(f"n{n}", "Native Messages", LINE if n % 2 else AL_NO, [AL_NO if n % 2 else LINE],
             f"text {n}", 40 + n, field("Type", ["SMS", "iMessage"][n % 2]))
        for n in range(6)
    ]  # fmt: skip
    chats = [
        _chat("c1", "WhatsApp", "Al", [ME, AL], ms),
        _chat("c2", "WhatsApp", "Group", people, group),
        _chat("c3", "Native Messages", None, [LINE, AL_NO], texts),
        _chat("c4", "Signal", None, [ME, mum], [_msg("u1", "Signal", mum, [ME], "one mum", 50)]),
        _chat("c5", "Signal", None, [ME, mum], [_msg("u2", "Signal", mum, [ME], "another", 51)]),
        *more_chats,
    ]
    calls = [
        model("Call", field("Source", "WhatsApp"),
              field("Direction", ["Incoming", "Outgoing"][n % 2]),
              field("VideoCall", "False"), ts_field("TimeStamp", _ts(60 + n)),
              field("Duration", f"00:01:0{n}"),
              many("Parties", [party(*(ME if n % 2 else AL), "From"),
                               party(*(AL if n % 2 else ME), "To")]), id=f"k{n}")
        for n in range(4)
    ]  # fmt: skip
    contact = model("Contact", field("Source", "Phone"), field("Name", "Al"),
                    many("Entries", [model("PhoneNumber", field("Value", "+15550100002")),
                                     model("EmailAddress", field("Value", "al@x.test"))],
                         "ContactEntry"), id="ct1")  # fmt: skip
    sms = [
        model("SMS", many("Parties", [party(f"+1555010000{n}", None, None, "From")]),
              field("Folder", "Inbox"), field("Body", f"standalone {n}"),
              ts_field("TimeStamp", _ts(70 + n)), id=f"s{n}")
        for n in (8, 9)
    ]  # fmt: skip
    x = {
        "UserAccount": [
            model("UserAccount", field("Source", "WhatsApp"), field("Username", "me1"),
                  field("Name", "Owner"), id="ua")
        ],
        "Contact": [contact], "Chat": chats, "Call": calls, "SMS": sms,
        "Email": [model("Email", field("Body", "an email"), id="em")],
    }  # fmt: skip
    tagged = "".join(
        f'<file id="{i}"><metadata section="File"><item name="Local Path">files\\{n}</item>'
        "</metadata></file>"
        for i, n in (("f1", "a1b2.jpg"), ("f2", "voice.m4a"))
    )
    xml = report_xml(x, extra=f"<taggedFiles>{tagged}</taggedFiles>")
    return write_package(path, xml, {"files/a1b2.jpg": PICTURE})


Check = Callable[..., dict]


REDO = ("rows", "coverage", "chain")


def _relog(conn: sqlite3.Connection, redo: tuple[str, ...]) -> None:
    """The log made to agree with the planted case, as a wrong importer would leave it: the row
    digest, the coverage record it repeats, and the hash chain."""
    for part, action in (("rows", "import.rows"), ("coverage", "import")):
        if part not in redo:
            continue
        payload = (
            json.dumps(rows_digest.digest(conn, "checked")) if part == "rows"
            else conn.execute("SELECT payload_json FROM source_coverage"
                              " WHERE source_id = 'checked'").fetchone()[0]
        )  # fmt: skip
        conn.execute("UPDATE audit_log SET payload_json = ? WHERE action = ? AND seq <= 3",
                     (payload, action))  # fmt: skip
    if "chain" in redo:
        before = ""
        for seq, *words in conn.execute(
            "SELECT seq, at_utc, actor, action, payload_json FROM audit_log ORDER BY seq"
        ).fetchall():
            own = audit_log.entry_hash(before, *words)
            conn.execute(
                "UPDATE audit_log SET prev_hash = ?, hash = ? WHERE seq = ?", (before, own, seq)
            )
            before = own


def _held(
    monkeypatch, clean: Path, check: Check, package: Path, plant, out: Path, redo=REDO
) -> dict:
    """The check on a copy of a clean import, with `plant` done to it and the log redone."""

    def imported(_fmt: str, _package: Path, db: Path) -> dict:
        shutil.copy(clean / "case.db", db)
        return {"import_seconds": 0.0, "peak_memory_bytes": 1}

    def planted(db: Path, _order: dict) -> None:
        with closing(sqlite3.connect(db)) as conn:
            for (name,) in conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'trigger'"
            ).fetchall():
                conn.execute(f"DROP TRIGGER {name}")
            before = conn.total_changes
            plant(conn)
            assert conn.total_changes > before, "the fault changed nothing"
            _relog(conn, redo)
            conn.commit()

    monkeypatch.setattr(import_check, "run_import", imported)
    return check(package, out, after_import=planted)


def _ufdr(package: Path, out: Path, **k) -> dict:
    # a sample of one record per kind: what the sample misses, every row must catch
    return import_check.check_ufdr(package, out, import_check.TEST_SEED, n=1, **k)


def _leapp(package: Path, out: Path, **k) -> dict:
    return import_check.check_leapp(package, out, KINDS, import_check.TEST_SEED, n=1, **k)


@pytest.fixture(scope="module")
def clean(tmp_path_factory) -> tuple[Path, Path, dict]:
    d = tmp_path_factory.mktemp("whole")
    package = phone(d / "phone.ufdr")
    return package, d / "out", _ufdr(package, d / "out")


def _case(clean) -> sqlite3.Connection:
    return sqlite3.connect(clean[1] / "case.db")


def test_a_clean_import_passes_with_every_row_compared(clean):
    r = clean[2]
    assert r["i1"]["pass"], r["i1"]
    every = r["i2"]["every_row"]
    assert r["i2"]["pass"], every
    compared = [every[k]["records"] for k in ("message", "embedded message", "call", "contact")]
    assert compared == [26, 2, 4, 1]
    for kind in ("message", "call"):
        fields = every[kind]["fields"]
        assert set(fields) >= set(import_check.FIELDS[kind]), fields
        assert all(set(n) == {"right"} for n in fields.values()), fields
    # the one it uses in WhatsApp, in Signal and for texts
    assert every["accounts"]["phones_own"] == 3
    # me2, marked the owner's only inside a forward's original: a mark the rules do not restate
    assert every["accounts"]["may_be_the_phones_own"] == 1
    assert r["i1"]["types_read_here_not_imported"] == {"Email": 1}


def test_the_clean_case_holds_what_the_faults_change(clean):
    """The faults below are worth planting only on rows that hold something."""
    with closing(_case(clean)) as conn:
        assert conn.execute(
            "SELECT file_name, mime_type, sha256 IS NOT NULL FROM attachments ORDER BY id"
        ).fetchall() == [("p.jpg", "image/jpeg", 1), ("voice.m4a", None, 0)]
        states = conn.execute(
            "SELECT deleted_flag, COUNT(*) FROM messages GROUP BY 1 ORDER BY 1"
        ).fetchall()
        assert states == [(None, 1), (0, 24), (1, 3)]
        said = conn.execute(
            "SELECT locator, forwarded, forwarded_from_raw FROM messages WHERE forwarded = 1"
            " ORDER BY locator"
        ).fetchall()
        assert said == [
            ("Chat[1]/Messages[6]/Embedded[1]", 1, "al1 Al"),
            ("Chat[1]/Messages[7]", 1, "al1 Al"),
            ("Chat[1]/Messages[7]/Embedded[1]", 1, "al1 Al"),
        ]


M1, G1 = "Chat[1]/Messages[2]", "Chat[2]/Messages[1]"
INNER = "Chat[1]/Messages[6]/Embedded[1]"


def _of(ident: str, app: str = "WhatsApp") -> str:
    return f"(SELECT id FROM accounts WHERE identifier = '{ident}' AND app = '{app}')"


def _thread_of(loc: str) -> str:
    return f"(SELECT thread_id FROM messages WHERE locator = '{loc}')"


def _id(loc: str) -> str:
    return f"msg:checked:{loc}"


# the fault, its SQL, and where the result names it (a field, or a list of import_whole's)
FAULTS: dict[str, tuple[list[str], str]] = {
    "a message in another chat's thread": (
        [f"UPDATE messages SET thread_id = {_thread_of(G1)} WHERE locator = '{M1}'"], "thread"),
    "two chats merged": (
        [f"UPDATE messages SET thread_id = {_thread_of(G1)} WHERE locator LIKE 'Chat[1]%'"],
        "thread"),
    "two SMS threads swapped": (
        [f"UPDATE messages SET thread_id = {_thread_of('SMS[2]')} WHERE locator = 'SMS[1]'"],
        "thread"),
    "a thread's title": (
        ["UPDATE threads SET title = 'Someone else' WHERE title = 'Group'"], "wrong_title"),
    "a thread's app": (
        ["UPDATE threads SET app = 'Signal' WHERE title = 'Group'"], "app"),
    "a state lost": (
        [f"UPDATE messages SET deleted_flag = 0 WHERE locator = '{'Chat[1]/Messages[5]'}'"],
        "state"),
    "a state not said, stored as intact": (
        ["UPDATE messages SET deleted_flag = 0 WHERE deleted_flag IS NULL"], "state"),
    "a state invented on every message": (["UPDATE messages SET deleted_flag = 1"], "state"),
    "a state invented on a call": (
        ["UPDATE calls SET deleted_flag = 1 WHERE locator = 'Call[3]'"], "state"),
    "an attachment lost": (
        ["DELETE FROM attachments WHERE file_name = 'voice.m4a'"], "attachments"),
    "an attachment on another message": (
        [f"UPDATE attachments SET message_id = '{_id(M1)}' WHERE file_name = 'p.jpg'"],
        "attachments"),
    "an attachment's name": (
        ["UPDATE attachments SET file_name = 'q.jpg' WHERE file_name = 'p.jpg'"], "attachments"),
    "an attachment's hash": (
        ["UPDATE attachments SET sha256 = lower(hex(zeroblob(32))) WHERE file_name = 'p.jpg'"],
        "attachments"),
    "an embedded message's text": (
        [f"UPDATE messages SET body = 'other words' WHERE locator = '{INNER}'"], "text"),
    "an embedded message's sender": (
        [f"UPDATE messages SET sender_account_id = {_of('bo1')} WHERE locator = '{INNER}'"],
        "party"),
    "an embedded message given a time": (
        [f"UPDATE messages SET ts_raw = '{_ts(2)}' WHERE locator = '{INNER}'"], "time.ts_raw"),
    "a forward invented": (
        [f"UPDATE messages SET forwarded = 1 WHERE locator = '{M1}'"], "marks"),
    "a forward lost": (
        ["UPDATE messages SET forwarded = NULL, forwarded_from_raw = NULL"
         " WHERE locator = 'Chat[1]/Messages[7]'"], "marks"),
    "another original author": (
        ["UPDATE messages SET forwarded_from_raw = 'bo1 Bo' WHERE locator = 'Chat[1]/Messages[7]'"],
        "marks"),
    "a sender's text from nowhere": (
        [f"UPDATE messages SET sender_raw = 'bo1 Bo' WHERE locator = '{M1}'"], "marks"),
    "a party of another app": (
        ["INSERT INTO accounts SELECT 'acct:checked:Signal:al1', source_id, locator, device_id,"
         f" 'Signal', identifier, display_name FROM accounts WHERE id = {_of('al1')}",
         "UPDATE message_recipients SET account_id = 'acct:checked:Signal:al1'"
         f" WHERE message_id = '{_id(M1)}'"], "party"),
    "a namesake of another chat": (
        ["UPDATE messages SET sender_account_id = (SELECT sender_account_id FROM messages WHERE"
         " locator = 'Chat[4]/Messages[1]') WHERE locator = 'Chat[5]/Messages[1]'"], "party"),
    "a caller of another app": (
        ["INSERT INTO accounts SELECT 'acct:checked:Signal:al1', source_id, locator, device_id,"
         f" 'Signal', identifier, display_name FROM accounts WHERE id = {_of('al1')}",
         "UPDATE calls SET from_account_id = 'acct:checked:Signal:al1' WHERE locator = 'Call[1]'"],
        "party"),
    "an account's name": (
        ["UPDATE accounts SET display_name = 'Bo' WHERE identifier = 'al1'"], "wrong_name"),
    "an account's name lost": (
        ["UPDATE accounts SET display_name = NULL WHERE identifier = 'bo1'"], "wrong_name"),
    "the phone's own account not marked": (
        ["UPDATE accounts SET device_id = NULL WHERE identifier = 'me1'"],
        "own_account_not_marked"),
    "another's account made the phone's own": (
        ["UPDATE accounts SET device_id = (SELECT id FROM devices) WHERE identifier = 'al1'"],
        "marked_but_not_the_phones_own"),
    "a call on no phone": (
        ["UPDATE calls SET device_id = NULL WHERE locator = 'Call[2]'"], "not_on_the_phone"),
    "one wrong direction": (
        ["UPDATE messages SET direction = 'incoming' WHERE locator = 'Chat[2]/Messages[5]'"],
        "direction"),
    "one text cut short": (
        ["UPDATE messages SET body = substr(body, 1, 4) WHERE locator = 'SMS[2]'"], "text"),
    "one call's length": (
        ["UPDATE calls SET duration_s = duration_s + 1 WHERE locator = 'Call[4]'"], "duration"),
    "a service's word as the source wrote it": (
        ["UPDATE message_services SET raw = 'Planted' WHERE rowid ="
         " (SELECT MIN(rowid) FROM message_services)"], "service"),
    "a call kind's word as the source wrote it": (
        ["UPDATE call_kinds SET raw = 'Planted' WHERE rowid ="
         " (SELECT MIN(rowid) FROM call_kinds)"], "kind"),
    "a receiver's text from nowhere": (
        ["UPDATE message_recipients SET raw = 'Planted' WHERE rowid ="
         " (SELECT MIN(rowid) FROM message_recipients)"], "party"),
    "one receiver of a group lost": (
        [f"DELETE FROM message_recipients WHERE message_id = '{_id(G1)}'"
         f" AND account_id = {_of('cy1')}"], "party"),
}  # fmt: skip


def _named(every: dict) -> set[str]:
    """Every field and list of a result that holds a fault."""
    out: set[str] = set()
    for part in every.values():
        if not isinstance(part, dict):
            continue
        out |= {w["field"] for w in part.get("wrong", [])}
        out |= {k for k, v in part.items() if isinstance(v, dict) and v.get("count")}
        if "phone" in every:
            out |= _named(part)
    return out


@pytest.mark.parametrize("fault", FAULTS)
def test_a_fault_in_one_stored_row_is_caught_and_named(tmp_path, monkeypatch, clean, fault):
    statements, where = FAULTS[fault]

    def plant(conn: sqlite3.Connection) -> None:
        for sql in statements:
            conn.execute(sql)

    r = _held(monkeypatch, clean[1], _ufdr, clean[0], plant, tmp_path / "out")
    assert r["i1"]["pass"], "planted so that only the comparison can see it"
    assert not r["i2"]["pass"]
    assert where in _named(r["i2"]["every_row"]), r["i2"]["every_row"]


# every table an import stores records in, and its columns' types that take no free text
RECORD_TABLES = ("messages", "message_recipients", "message_services", "threads", "accounts",
                 "attachments", "calls", "call_kinds", "contacts")  # fmt: skip
WAYS = ("incoming", "outgoing", "unknown")


def _other_value(column: str, kind: str, now: object) -> object:
    """Another value the column could hold than the one it holds."""
    if column == "direction":
        return next(w for w in WAYS if w != now)
    if column == "service":
        return next(w for w in ("sms", "rcs") if w != now)
    if column == "kind":
        return next(w for w in ("voice", "video") if w != now)
    if column == "fidelity":  # one that lets an absence or a count be shown, and one that does not
        return next(w for w in ("full_extraction", "unknown") if w != now)
    if column == "extraction_type":
        return next(w for w in ("physical", "logical") if w != now)
    if column == "timezone":
        return next(w for w in ("Asia/Tokyo", "UTC") if w != now)
    if column == "payload_json":
        return json.dumps({**json.loads(str(now)), "apps_read_in_full": ["Planted"]})
    if column == "seq":
        return 99
    if kind == "INTEGER":
        return 1 if now != 1 else 0
    return f"{now}x" if now is not None else "x"


def _tables(conn: sqlite3.Connection) -> list[str]:
    return [t for (t,) in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'"
                                       " AND name NOT LIKE 'sqlite_%' ORDER BY name")]  # fmt: skip


def _cells(conn: sqlite3.Connection) -> list[tuple[str, str, str, int, tuple[str, ...]]]:
    """Every column of every table that holds a row: (table, column, its type, the row to change,
    what of the log to redo). One row, but of the log each."""
    out = []
    for table in _tables(conn):
        rows = [r for (r,) in conn.execute(f"SELECT rowid FROM {table} ORDER BY rowid DESC")]
        for _n, column, kind, *_ in conn.execute(f"PRAGMA table_info({table})").fetchall():
            # a changed entry is chained again, but its hash; a changed coverage record is not
            # repeated in the log (what the two say alike has a test of its own)
            redo = REDO
            if table == "audit_log":
                redo = () if column in ("prev_hash", "hash") else ("chain",)
            elif (table, column) == ("source_coverage", "payload_json"):
                redo = ("rows", "chain")
            of = rows if table == "audit_log" else rows[:1]
            out += [(table, column, kind, row, redo) for row in of]
    return out


def _missed(monkeypatch, out: Path, check: Check, package: Path, tmp: Path, i2) -> list[str]:
    """The columns of which one row's value can change with the check still passing."""
    with closing(sqlite3.connect(out / "case.db")) as conn:
        cells = _cells(conn)
    missed = []
    for n, (table, column, kind, row, redo) in enumerate(cells):

        def plant(conn: sqlite3.Connection, table=table, column=column, kind=kind, row=row) -> None:
            conn.execute("PRAGMA foreign_keys = OFF")
            conn.execute("PRAGMA ignore_check_constraints = ON")
            (now,) = conn.execute(
                f"SELECT {column} FROM {table} WHERE rowid = ?", (row,)
            ).fetchone()
            conn.execute(f"UPDATE {table} SET {column} = ? WHERE rowid = ?",
                         (_other_value(column, kind, now), row))  # fmt: skip

        if (table, column) in (("sources", "id"), ("source_coverage", "source_id")):
            with pytest.raises(SystemExit, match=f"{table} table has no row for the import"):
                _held(monkeypatch, out, check, package, plant, tmp / f"o{n}", redo=())
            continue
        r = _held(monkeypatch, out, check, package, plant, tmp / f"o{n}", redo)
        if r["i1"]["pass"] and i2(r):
            missed.append(f"{table}.{column} of row {row}")
    return missed


NOWHERE = "Nowhere[1]"
OWN_ROW = "an account marking another's number as the phone's own"


def _stray_rows(conn: sqlite3.Connection) -> dict[str, tuple[str, dict[str, object]]]:
    """One new row for each record table, a copy of a stored one under its own id: at the same
    locator, and at one no record has; and the account that would make a contact the owner."""
    conn.row_factory = sqlite3.Row
    phone = dict(conn.execute("SELECT * FROM devices").fetchone())
    out = {"a second phone": ("devices", {**phone, "id": f"{phone['id']}#2"})}
    for table in RECORD_TABLES:
        found = conn.execute(f"SELECT * FROM {table} LIMIT 1").fetchone()
        if found is None:
            continue
        row = dict(found)
        if "locator" in row:
            new = {**row, "id": f"{row['id']}#2"}
            places = [row["locator"], NOWHERE, "get_not_a_table/row=1"]
            out |= {f"{table} at {p}": (table, {**new, "locator": p}) for p in places}
            if table == "attachments":
                out["attachments of no message"] = (table, {**new, "message_id": None})
            if table == "accounts":
                other = dict(conn.execute(
                    "SELECT * FROM accounts WHERE device_id IS NULL").fetchone())  # fmt: skip
                other |= {"id": f"{other['id']}#2", "device_id": phone["id"]}
                app = other["app"]
                out["the same account in another app"] = (table, {
                    **other, "id": f"acct:checked:Signalx:{other['identifier']}",
                    "app": "Signalx", "device_id": None})  # fmt: skip
                out["a name its record does not write"] = (table, {
                    **other, "id": f"acct:checked:{app}:name:x:Zed", "device_id": None,
                    "identifier": "Zed", "display_name": "Zed"})  # fmt: skip
                out |= {f"{OWN_ROW} at {p}": (table, {**other, "locator": p})
                        for p in (other["locator"], NOWHERE)}  # fmt: skip
                other |= {"id": f"acct:other:x:{other['identifier']}", "source_id": "other"}
                out[f"{OWN_ROW}, of another source"] = (table, other)
            out[f"{table} of another source"] = (table, {**new, "source_id": "other"})
        else:  # it hangs on a message or a call: one that is not stored
            out[f"{table} of no record"] = (table, {**row, next(iter(row)): "nobody"})
    conn.row_factory = None
    return out


def _with_a_second_source(conn: sqlite3.Connection) -> None:
    columns = [c[1] for c in conn.execute("PRAGMA table_info(sources)")]
    rest = ", ".join(c for c in columns if c != "id")
    conn.execute(f"INSERT INTO sources (id, {rest}) SELECT 'other', {rest} FROM sources")


def _unseen_strays(monkeypatch, out: Path, check: Check, package: Path, tmp: Path, i2) -> list[str]:
    with closing(sqlite3.connect(out / "case.db")) as conn:
        strays = _stray_rows(conn)
        assert len(strays) > 12 and f"{OWN_ROW} at {NOWHERE}" in strays
        of_others = {k: v for k, v in strays.items() if v[1].get("source_id") == "other"}
        # every table an import never writes, each with one row
        for table in set(_tables(conn)) - import_whole.IMPORTED:
            columns = [c[1] for c in conn.execute(f"PRAGMA table_info({table})")]
            strays[f"a row of {table}"] = (table, dict.fromkeys(columns, 1))
        # the audit reads the log too: an answer on the phone's zone, an accepted proposal; and
        # an import's own entries written twice or for another file
        entry = conn.execute("SELECT * FROM audit_log WHERE action = 'import'")
        logged = dict(zip((c[0] for c in entry.description), entry.fetchone(), strict=True))
        logged["seq"] = 99
        for action in ("device.zone_answer", "testability.accept", "near_miss.confirm"):
            strays[f"log: {action}"] = ("audit_log", {**logged, "action": action})
        strays["log: a second import"] = ("audit_log", logged)
        strays["log: an expert's import"] = ("audit_log", {**logged, "actor": "expert:x"})
    assert len(of_others) == 7
    listed = [(k, *v, False) for k, v in strays.items()]
    listed += [(f"{k}, the source stored", *v, True) for k, v in of_others.items()]
    unseen = []
    for n, (what, table, row, second) in enumerate(listed):

        def plant(conn: sqlite3.Connection, table=table, row=row, second=second) -> None:
            conn.execute("PRAGMA foreign_keys = OFF")
            conn.execute("PRAGMA ignore_check_constraints = ON")
            if second:
                _with_a_second_source(conn)
            conn.execute(f"INSERT INTO {table} ({', '.join(row)}) VALUES"
                         f" ({', '.join('?' * len(row))})", tuple(row.values()))  # fmt: skip

        r = _held(monkeypatch, out, check, package, plant, tmp / f"s{n}")
        if r["i1"]["pass"] and i2(r):
            unseen.append(what)
    return unseen


def test_no_row_can_be_added_to_a_ufdr_case_unseen(tmp_path, monkeypatch, clean):
    package, out, _r = clean
    unseen = _unseen_strays(monkeypatch, out, _ufdr, package, tmp_path, lambda r: r["i2"]["pass"])
    assert unseen == []


def test_no_column_of_a_stored_ufdr_record_can_change_unseen(tmp_path, monkeypatch, clean):
    package, out, _r = clean
    assert _missed(monkeypatch, out, _ufdr, package, tmp_path, lambda r: r["i2"]["pass"]) == []


def test_every_table_and_column_of_the_schema_is_compared(clean):
    """With the two sweeps above: a table the made-up phone holds no row of is one no import
    writes, and any row in it fails; every column of the others is changed in turn. A new table or
    column in core/schema.sql is swept without a change here."""
    _package, out, _r = clean
    with (
        closing(sqlite3.connect(out / "case.db")) as conn,
        closing(sqlite3.connect(":memory:")) as empty,
    ):
        empty.executescript((Path(core.__file__).parent / "schema.sql").read_text("utf-8"))
        for t in _tables(empty):
            info = f"PRAGMA table_info({t})"
            assert conn.execute(info).fetchall() == empty.execute(info).fetchall(), t
        assert _tables(conn) == _tables(empty)
        held = {t for t in _tables(conn) if conn.execute(f"SELECT 1 FROM {t}").fetchone()}
        assert held == import_whole.IMPORTED
        swept = {(t, c) for t, c, *_ in _cells(conn)}
        assert swept == {(t, c[1]) for t in held for c in conn.execute(f"PRAGMA table_info({t})")}


def _coverage_of(out: Path) -> dict:
    with closing(sqlite3.connect(out / "case.db")) as conn:
        return json.loads(conn.execute("SELECT payload_json FROM source_coverage").fetchone()[0])


def _unseen_words(monkeypatch, out: Path, check: Check, package: Path, tmp: Path, i2) -> list[str]:
    """The keys of the coverage record that can change with the check still passing, the log
    changed alike, but those listed as not compared; and one that check does not know."""
    said = _coverage_of(out)
    unseen = []
    for n, key in enumerate(sorted({*said, "a new key"} - set(import_file.NOT_COMPARED))):

        def plant(conn: sqlite3.Connection, key=key) -> None:
            again = json.dumps({**said, key: "Planted"})
            conn.execute("UPDATE source_coverage SET payload_json = ?", (again,))

        r = _held(monkeypatch, out, check, package, plant, tmp / f"w{n}")
        if r["i1"]["pass"] and i2(r):
            unseen.append(key)
    return unseen


def test_the_coverage_record_is_compared_but_for_what_is_listed(tmp_path, monkeypatch, clean):
    package, out, _r = clean
    assert not import_file.COMPARED & set(import_file.NOT_COMPARED)
    unseen = _unseen_words(monkeypatch, out, _ufdr, package, tmp_path, lambda r: r["i2"]["pass"])
    assert unseen == []


def test_the_result_names_what_is_not_compared(clean):
    facts = clean[2]["i2"]["every_row"]["the file and its phone"]
    assert facts["not_compared"] == import_file.NOT_COMPARED


@pytest.mark.parametrize("key", ["tested", "stated_version", "notice", "format"])
def test_a_changed_word_of_the_format_entry_is_listed(tmp_path, monkeypatch, clean, key):
    package, out, _r = clean

    def plant(conn: sqlite3.Connection) -> None:
        conn.execute("UPDATE audit_log SET payload_json = json_set(payload_json, ?, 'x')"
                     " WHERE action = 'import.format'", (f"$.{key}",))  # fmt: skip

    r = _held(monkeypatch, out, _ufdr, package, plant, tmp_path / "out")
    facts = r["i2"]["every_row"]["the file and its phone"]
    assert facts["log_entries_not_the_imports"] == [
        "audit_log 2 import.format", "audit_log has no import.format"]  # fmt: skip


ZONE = "DeviceInfoTimeZone"


@pytest.fixture(scope="module")
def zoned(tmp_path_factory) -> tuple[Path, Path]:
    """A report that says all it can of itself and its phone, the phone's zone too."""
    d = tmp_path_factory.mktemp("zoned")
    about = [(ZONE, "America/New_York"), ("DeviceInfoSelectedManufacturer", "Google"),
             ("DeviceInfoSelectedDeviceName", "Pixel 3"), ("DeviceInfoOSVersion", "12"),
             ("Physical Analyzer Version", "7.50"),
             ("DeviceInfoExtractionStartDateTime", "2026-03-05 17:19:08(UTC-4)")]  # fmt: skip
    text = _msg("m1", "WhatsApp", AL, [ME], "one", 1)
    xml = report_xml({"InstantMessage": [text]}, about, [{"type": "File System"}])
    package = write_package(d / "phone.ufdr", xml)
    r = _ufdr(package, d / "out")
    assert r["i2"]["pass"], r["i2"]["every_row"]["the file and its phone"]
    return package, d / "out"


def test_no_column_of_the_file_or_its_phone_can_change_unseen(tmp_path, monkeypatch, zoned):
    package, out = zoned
    with closing(sqlite3.connect(out / "case.db")) as conn:
        assert conn.execute(
            "SELECT extraction_type, tool_version, extracted_at_utc FROM sources").fetchone() == (
            "file_system", "7.50", "2026-03-05T21:19:08Z")  # fmt: skip
        assert conn.execute(
            "SELECT locator, label, model, os_version, timezone FROM devices").fetchone() == (
            "metadata[3]", "Google Pixel 3", "Google Pixel 3", "12", "America/New_York",
        )  # fmt: skip
    assert _missed(monkeypatch, out, _ufdr, package, tmp_path, lambda r: r["i2"]["pass"]) == []


def test_an_answer_on_the_phones_zone_added_to_the_log_is_listed(tmp_path, monkeypatch, zoned):
    package, out = zoned
    with closing(sqlite3.connect(out / "case.db")) as conn:
        dev = conn.execute("SELECT id FROM devices").fetchone()[0]

    def plant(conn: sqlite3.Connection) -> None:
        said = json.dumps({"device_id": dev, "answer": "yes", "timezone": "America/New_York"})
        conn.execute("INSERT INTO audit_log VALUES (4, 'x', 'expert:x', 'device.zone_answer', ?,"
                     " '', '')", (said,))  # fmt: skip

    r = _held(monkeypatch, out, _ufdr, package, plant, tmp_path / "out")
    facts = r["i2"]["every_row"]["the file and its phone"]
    assert facts["log_entries_not_the_imports"] == ["audit_log 4 device.zone_answer"]
    assert not r["i2"]["pass"]


def test_what_a_report_says_of_itself_is_read_as_documented():
    def facts(items=(), extractions=({"type": "Logical"},)) -> dict:
        about = {"items": [list(i) for i in items], "extractions": list(extractions)}
        return import_file.ufdr_facts(about, "p.ufdr")[0]

    assert facts()["devices"] == {
        "locator": {"extractionInfo[1]"}, "label": {"Device in p.ufdr"}, "model": {None},
        "os_version": {None}, "timezone": {None}}  # fmt: skip
    two = facts(extractions=({"type": "Physical"}, {"type": "FileSystem"}))
    assert two["sources"]["extraction_type"] == {"unknown"}
    assert two["sources"]["fidelity"] == {"unknown"}
    zones = facts([(ZONE, "America/New_York"), (ZONE, "Asia/Tokyo")])["devices"]["timezone"]
    assert zones == {"America/New_York", None}
    for said, may in (
        ("12/16/2021 1:50:14 PM(UTC-5)", {"2021-12-16T18:50:14Z"}),
        ("12/16/2021 1:50:14 PM", {None}),  # no offset: no time is known
        ("03/04/2026 01:00:00(UTC+0)", {"2026-03-04T01:00:00Z", "2026-04-03T01:00:00Z", None}),
        ("soon", {None}),
        ("2026-03-04", {None}),
    ):
        got = facts([("ExtractionStartDateTime", said)])["sources"]["extracted_at_utc"]
        assert got == may, said


@pytest.mark.parametrize(
    ("run", "want"),
    [
        ({}, ("full_extraction", "file_system")),
        ({"profile_used": True}, ("curated_report", "file_system")),
        ({"processing_status": "In Progress"}, ("unknown", "file_system")),
        ({"param_type": "itunes"}, ("unknown", "logical")),
        ({"param_type": "other"}, ("curated_report", "unknown")),
    ],
)
def test_how_leapp_was_run_sets_what_its_output_can_show(run, want):
    manifest = {"param_type": "zip", "profile_used": False, "processing_status": "Complete"}
    assert import_file.leapp_kind(manifest | run) == want


def test_a_leapp_phone_has_a_zone_only_when_its_tables_name_one():
    battery, log = ("ALEAPP", "turbo_battery"), import_file.CHANGE_LOG
    ny, tokyo = {"Timezone": "America/New_York"}, {"Timezone": "Asia/Tokyo"}
    may = {"America/New_York", None}
    read = import_file.leapp_zone
    assert read({battery: [ny]}) == may
    assert read({battery: [ny, tokyo]}) == {None} == read({})
    assert read({battery: [ny, {"Timezone": "US/Eastern"}]}) == {*may, "US/Eastern"}
    assert read({battery: [ny, {"Timezone": "Nowhere/X"}]}) == {None}
    assert read({log: [{"Previous Timezone": "America/New_York"}]}) == may
    assert read({battery: [ny], log: [{"New Timezone": "US/Eastern"}]}) == {
        *may,
        "US/Eastern",
    }  # one clock
    assert read({battery: [ny], log: [{"New Timezone": "Asia/Tokyo"}]}) == {None}
    fact = {"Fact": "Time zone used for UTC values", "Origin": "derived", "Value": "Asia/Tokyo"}
    assert read({import_file.REPORT: [fact]}) == {None}  # never on its own
    assert read({battery: [ny], import_file.REPORT: [fact]}) == {None}
    power, changed = ("iLEAPP", "powerlogtimezone"), ("iLEAPP", "diagnosticlogdevents")
    zone = {"Time Zone Name": "America/New_York"}
    assert read({power: [zone]}) == may
    assert read({power: [zone], changed: [{"Event": "Time zone changed"}]}) == {None}


def test_a_report_of_two_zones_lists_both(tmp_path, monkeypatch):
    about = [(ZONE, "America/New_York"), (ZONE, "Asia/Tokyo")]
    xml = report_xml({"InstantMessage": [_msg("m1", "WhatsApp", AL, [ME], "one", 1)]}, about)
    package, out = write_package(tmp_path / "phone.ufdr", xml), tmp_path / "out"
    assert _ufdr(package, out)["i2"]["pass"]
    assert _coverage_of(out)["device_zones_stated"] == ["America/New_York", "Asia/Tokyo"]

    def plant(conn: sqlite3.Connection) -> None:
        conn.execute("UPDATE source_coverage SET payload_json ="
                     " json_remove(payload_json, '$.device_zones_stated')")  # fmt: skip

    assert not _held(monkeypatch, out, _ufdr, package, plant, tmp_path / "o")["i2"]["pass"]


def _renamed(xml: str, old: str, new: str) -> str:
    assert xml.count(f'id="{old}"') == 1
    return xml.replace(f'id="{old}"', f'id="{new}"')


@pytest.fixture(scope="module")
def one_id(tmp_path_factory) -> tuple[Path, Path, set[str], dict[str, str]]:
    """A package with every way two records under one model id say the same or something else
    (the importer's own table of them, tests/test_ufdr_same_id.py): (its clean import, the
    package, the seconds that say no more, each other second with the first of its id)."""
    tmp = tmp_path_factory.mktemp("one_id")
    held, loose, calls = [], [], []
    more: set[str] = set()
    others: dict[str, str] = {}
    texts = [(x, True) for x in same_id.SAYS_ANOTHER.values()]
    texts += [(x, False) for x in same_id.SAYS_NO_MORE.values()]
    for n, (second, other) in enumerate(texts, 1):
        held.append(same_id.text(mid=f"t{n}"))
        loose.append(_renamed(second, "m1", f"t{n}"))
        if other:
            others[f"InstantMessage[{n}]"] = f"Chat[1]/Messages[{n}]"
        else:
            more.add(f"InstantMessage[{n}]")
    pairs = [(x, True) for x in same_id.CALLS_ANOTHER.values()]
    pairs += [(x, False) for x in same_id.CALLS_NO_MORE.values()]
    for n, (second, other) in enumerate(pairs, 1):
        calls += [_renamed(x, "c1", f"k{n}") for x in (same_id.call(), second)]
        if other:
            others[f"Call[{2 * n}]"] = f"Call[{2 * n - 1}]"
        else:
            more.add(f"Call[{2 * n}]")
    # a call under a message's id, a third record that says what the second said, and a fourth
    # that says something neither did
    calls.append(_renamed(same_id.call(), "c1", "t1"))
    others[f"Call[{len(calls)}]"] = "Chat[1]/Messages[1]"
    for body, other in (("at ten", True), ("at ten", False), ("at six", True)):
        loose.append(same_id.text(body=body, mid="three"))
        if other:
            others[f"InstantMessage[{len(loose)}]"] = f"Chat[1]/Messages[{len(held) + 1}]"
        else:
            more.add(f"InstantMessage[{len(loose)}]")
    held.append(same_id.text(mid="three"))
    chat = model("Chat", field("Source", "WhatsApp"), field("Id", "c1"),
                 many("Participants", [party(*same_id.ME), party(*same_id.JO)]),
                 many("Messages", held, "InstantMessage"))  # fmt: skip
    package = write_package(
        tmp / "p.ufdr", report_xml({"Chat": [chat], "InstantMessage": loose, "Call": calls})
    )
    r = _ufdr(package, tmp / "clean")
    assert r["i1"]["pass"] and r["i2"]["pass"], (r["i1"], r["i2"]["every_row"])
    return tmp / "clean", package, more, others


def test_of_two_records_under_one_id_the_second_is_left_out_only_when_it_says_no_more(one_id):
    clean, _package, more, others = one_id
    # as the clean run read them (its import passed, so the importer kept and left out the same)
    rows = import_check.Plain(clean / "plain", "report.xml")
    assert import_check.repeats(rows) == (more, others)


SECOND = "InstantMessage[1]"  # other words than Chat[1]/Messages[1], under its id


def _coverage_edit(edit: Callable[[dict], None]) -> Callable[[sqlite3.Connection], None]:
    def plant(conn: sqlite3.Connection) -> None:
        ((payload,),) = conn.execute("SELECT payload_json FROM source_coverage").fetchall()
        cov = json.loads(payload)
        edit(cov)
        conn.execute("UPDATE source_coverage SET payload_json = ?", (json.dumps(cov),))

    return plant


def _table(cov: dict, name: str) -> dict:
    return next(t for t in cov["tables"] if t["name"] == name)


def _unflagged(cov: dict) -> None:
    t = _table(cov, "InstantMessage")
    t["flagged_locators"][import_check.OTHER_RECORD].remove(SECOND)
    t["flag_counts"][import_check.OTHER_RECORD] -= 1


def _not_beside_the_first(cov: dict) -> None:
    cov["numbered_copy_records"].remove(f"msg:checked:{SECOND}")


def _first_not_listed(cov: dict) -> None:
    cov["numbered_copy_records"].remove("call:checked:Call[1]")


def _left_out(conn: sqlite3.Connection) -> None:
    """As an importer that keeps the first record of an id and lists the second as a repeat."""
    for table in ("message_recipients", "messages"):
        key = "id" if table == "messages" else "message_id"
        conn.execute(f"DELETE FROM {table} WHERE {key} = 'msg:checked:{SECOND}'")  # noqa: S608

    def edit(cov: dict) -> None:
        _unflagged(cov)
        t = _table(cov, "InstantMessage")
        t["rows_imported"] -= 1
        t["rows_skipped"]["same_id_as_an_earlier_record"] += 1
        t["skipped_locators"]["same_id_as_an_earlier_record"].append(SECOND)

    _coverage_edit(edit)(conn)


@pytest.mark.parametrize(
    "plant",
    [_left_out, _coverage_edit(_unflagged), _coverage_edit(_not_beside_the_first),
     _coverage_edit(_first_not_listed)],
    ids=["left out as a repeat", "not flagged", "not listed", "the first not listed"],
)  # fmt: skip
def test_a_second_record_of_one_id_lost_or_unmarked_fails(tmp_path, monkeypatch, one_id, plant):
    r = _held(monkeypatch, one_id[0], _ufdr, one_id[1], plant, tmp_path / "out")
    assert not r["i1"]["pass"]
    assert r["i1"]["repeats_that_say_something_else"]["problems"]


def test_a_message_listed_again_on_its_own_is_the_same_message(tmp_path):
    """Its chat's members are not said there, so what it leaves out is no difference."""
    first = _msg("both", "WhatsApp", AL, [], "one record", 80)
    alone = model("InstantMessage", field("Body", "one record"), one("From", party(*AL)),
                  ts_field("TimeStamp", _ts(80)), id="both")  # fmt: skip
    chat = _chat("c9", "WhatsApp", "Al", [ME, AL], [first])
    package = write_package(
        tmp_path / "p.ufdr", report_xml({"Chat": [chat], "InstantMessage": [alone]})
    )
    r = _ufdr(package, tmp_path / "out")
    assert r["i1"]["types"]["InstantMessage"]["repeats_found_here"] == 1
    assert r["i1"]["pass"] and r["i2"]["pass"], r["i1"]


def test_a_type_that_says_draft_or_failed_is_not_shown_as_sent():
    """Row MU of docs/ingest/sides.md: a received message is held only by a draft's words."""

    def row(frm, to, said: str) -> dict:
        def one_party(p) -> dict:
            f = {"Identifier": p[0], "Name": p[1], "IsPhoneOwner": str(p[2])}
            return {"many": None, "one": [{"type": "Party", "models": {}, "fields": f}]}

        return {"locator": "Chat[1]/Messages[1]", "fields": {"Source": "X", "Type": said},
                "further": {}, "models": {"From": one_party(frm), "To": one_party(to)}}  # fmt: skip

    for said, sent, received in (
        ("Draft", True, True), ("Outbox", True, True), ("SMS failed", True, False),
        ("Pending", True, False), ("AppMessage", False, False), ("Sms", False, False),
    ):  # fmt: skip
        assert import_rules.unsent(row(ME, AL, said), None) is sent, said
        assert import_rules.unsent(row(AL, ME, said), None) is received, said


def test_a_draft_type_and_each_way_a_forward_is_marked_pass_as_the_import_stores_them(tmp_path):
    """Row MU of docs/ingest/sides.md for a Type, and docs/ingest/ufdr.md "Forwarded messages"."""

    def data(*inside: str) -> str:
        made = model("ForwardedMessageData", *inside)
        return many("MessageExtraData", [made], "ForwardedMessageData")

    chat = _chat("c9", "WhatsApp", "Al", [ME, AL], [
        _msg("d1", "WhatsApp", ME, [AL], "never sent", 80, field("Type", "Draft")),
        _msg("d2", "WhatsApp", ME, [AL], "did not go", 81, field("MessageType", "SMS failed")),
        _msg("d3", "WhatsApp", AL, [ME], "came in", 82, field("Type", "Pending")),
        _msg("f1", "WhatsApp", ME, [AL], "by a label", 83, field("Label", "Forwarded")),
        _msg("f2", "WhatsApp", ME, [AL], "by its data", 84, data()),
        _msg("f3", "WhatsApp", ME, [AL], "and its author", 85,
             data(one("OriginalSender", party(*BO)))),
        _msg("f4", "WhatsApp", ME, [AL], "marked otherwise", 86, field("Label", "Starred")),
    ])  # fmt: skip
    r = _ufdr(phone(tmp_path / "p.ufdr", chat), tmp_path / "out")
    assert r["i1"]["pass"] and r["i2"]["pass"], (r["i1"], r["i2"]["every_row"])
    with closing(sqlite3.connect(tmp_path / "out" / "case.db")) as conn:
        got = conn.execute(
            "SELECT direction, sender_account_id IS NULL, forwarded, forwarded_from_raw"
            " FROM messages WHERE locator LIKE 'Chat[6]/%' ORDER BY locator"
        ).fetchall()
    assert got == [
        ("unknown", 1, None, None), ("unknown", 1, None, None), ("incoming", 0, None, None),
        ("outgoing", 0, 1, None), ("outgoing", 0, 1, None), ("outgoing", 0, 1, "bo1 Bo"),
        ("outgoing", 0, None, None),
    ]  # fmt: skip


def test_a_thread_that_an_embedded_message_opens_is_worked_out_from_that_message(tmp_path):
    """An original of another app, and one embedded in a message outside any chat whose party has
    no role, each open a thread of their own."""
    other_app = many("EmbeddedInstantMessage", [
        _msg("o1", "Instagram", AL, [ME], "from elsewhere", 2)], "InstantMessage")  # fmt: skip
    loose = many("EmbeddedInstantMessage", [
        _msg("o2", "Signal", BO, [ME], "an original", 3)], "InstantMessage")  # fmt: skip
    x = {
        "Chat": [_chat("c1", "WhatsApp", "Al", [ME, AL],
                       [_msg("m1", "WhatsApp", ME, [AL], "look", 4, other_app)])],
        "InstantMessage": [
            model("InstantMessage", field("Source", "Signal"), many("Parties", [party(*CY)]),
                  field("Body", "outside a chat"), ts_field("TimeStamp", _ts(5)), loose, id="m2")],
    }  # fmt: skip
    r = _ufdr(write_package(tmp_path / "p.ufdr", report_xml(x)), tmp_path / "out")
    every = r["i2"]["every_row"]
    assert every["embedded message"]["records"] == 2
    assert every["pass"], every
    with closing(sqlite3.connect(tmp_path / "out/case.db")) as conn:
        opened = {loc for (loc,) in conn.execute("SELECT locator FROM threads")}
    assert sum(import_check.EMBEDDED in loc for loc in opened) == 2


def _loose(i: str, frm, to, body: str, n: int, *originals: str) -> str:
    """A message outside any chat that holds these originals."""
    held = many("EmbeddedInstantMessage", list(originals), "InstantMessage")
    return _msg(i, "WhatsApp", frm, to, body, n, held)


def test_an_original_outside_a_chat_takes_no_side_from_the_message_that_holds_it(tmp_path):
    """Its holder's parties are its thread's members; whose phone it is they do not say for it."""
    originals = [
        _msg("o1", "WhatsApp", AL, None, "his, to nobody named", 2),
        _msg("o2", "WhatsApp", BO, None, "another's, passed on", 2),
        _msg("o3", "WhatsApp", AL, [CY], "to a third", 2),
        _msg("o4", "WhatsApp", AL, None, "in a sent folder", 2, field("Folder", "Sent")),
        _msg("o5", "WhatsApp", ME, [AL], "the owner's own", 2),
        _msg("o6", "WhatsApp", ("me1", "Owner", None), None, "no mark", 2),
    ]
    x = [_loose(f"m{n}", *((ME, [AL]) if way else (AL, [ME])), f"look {n}{way}", 3 + n,
                o.replace('id="o', f'id="{way}o'))
         for n, o in enumerate(originals) for way in (0, 1)]  # fmt: skip
    x = [_renamed(m, f"m{n // 2}", f"h{n}") for n, m in enumerate(x)]
    package = write_package(tmp_path / "p.ufdr", report_xml({"InstantMessage": x}))
    every = _ufdr(package, tmp_path / "out")["i2"]["every_row"]
    assert every["embedded message"]["records"] == 12
    assert every["pass"], every


# what the second of two originals writes that the first does not (or how it writes it), and
# whether the importer compares it (docs/ingest/ufdr.md, copies)
MARK = many("Parties", [model("Party", field("IsPhoneOwner", "True"))])
NO_ROLE = [many("Parties", [party(*p) for p in ps]) for ps in ((BO, CY), (CY, BO))]
TWO_FROM = [many("Parties", [party(*p, "From") for p in ps]) for ps in ((BO, CY), (CY, BO))]
ORIGINALS: dict[str, tuple[tuple, tuple, dict, bool]] = {
    # what: (the first's extra models, the second's, the second's attributes, another record)
    "nothing": ((), (), {}, False),
    "a field no import reads": ((), (field("SomethingNew", "x"),), {}, False),
    "a call's fields": ((), (field("VideoCall", "False"), field("Duration", "5")), {}, False),
    "high confidence": ((), (), {"decoding_confidence": "High"}, False),
    "a type spelled apart": (
        (field("Type", "AppMessage"),), (field("Type", "App Message"),), {}, False),
    "another type": ((field("Type", "SMS"),), (field("Type", "MMS"),), {}, True),
    "a status": ((), (field("Status", "Read"),), {}, True),
    "a state": ((), (), {"deleted_state": "Deleted"}, True),
    "carved": ((), (), {"isCarved": "True"}, True),
    "low confidence": ((), (), {"decoding_confidence": "Low"}, True),
    "an owner's mark alone": ((), (MARK,), {}, True),
    "people of no role, in another order": ((NO_ROLE[0],), (NO_ROLE[1],), {}, True),
    "senders in another order": ((TWO_FROM[0],), (TWO_FROM[1],), {}, True),
    "a body written twice": ((), (field("Body", "other words"),), {}, True),
}  # fmt: skip


def test_two_originals_say_the_same_when_the_importer_compares_them_as_the_same(tmp_path):
    records, others = [], set()
    for n, (first, second, attrs, other) in enumerate(ORIGINALS.values()):
        for more, its in ((first, {}), (second, attrs)):
            inner = _msg(f"o{n}", "WhatsApp", AL, [ME], "the words", 2, *more, **its)
            records.append(_loose(f"m{n}", ME, [AL], f"look {n}", 3, inner))
        if other:
            others.add(f"InstantMessage[{len(records)}]")
    for body in ("the words", "the words "):  # as written, the spaces at its ends too
        inner = _msg("last", "WhatsApp", AL, [ME], body, 2)
        records.append(_loose("m99", ME, [AL], "look", 3, inner))
    others.add(f"InstantMessage[{len(records)}]")
    package = write_package(tmp_path / "p.ufdr", report_xml({"InstantMessage": records}))
    r = _ufdr(package, tmp_path / "out")
    rows = import_check.Plain(tmp_path / "out/plain", "report.xml")
    assert set(import_check.repeats(rows)[1]) == others
    assert r["i1"]["pass"] and r["i2"]["every_row"]["pass"], (r["i1"], r["i2"]["every_row"])


def test_a_state_attribute_left_empty_gives_way_to_what_says_the_state(tmp_path):
    x = [
        _msg("m1", "WhatsApp", AL, [ME], "a", 1, field("DeletedState", "Deleted"),
             deleted_state=""),
        _msg("m2", "WhatsApp", AL, [ME], "b", 2, deleted_state="", deleted="Deleted"),
        _msg("m3", "WhatsApp", AL, [ME], "c", 3, deleted_state=""),
    ]  # fmt: skip
    package = write_package(tmp_path / "p.ufdr", report_xml({"InstantMessage": x}))
    r = _ufdr(package, tmp_path / "out")
    assert r["i2"]["every_row"]["pass"], r["i2"]["every_row"]
    with closing(sqlite3.connect(tmp_path / "out/case.db")) as conn:
        said = conn.execute("SELECT deleted_flag FROM messages ORDER BY locator").fetchall()
    assert said == [(1,), (1,), (None,)]


def test_an_account_written_with_and_without_a_name_may_take_a_later_one(tmp_path):
    """The record an account points to writes its id with no name, as a second sender, and with
    another name in an original's own original, which is not imported: it takes a later name."""
    not_imported = _msg("o2", "WhatsApp", ("al1", "Alan", False), [ME], "oldest", 1)
    held = many("EmbeddedInstantMessage", [not_imported], "InstantMessage")
    first = _msg(
        "m1", "WhatsApp", BO, [ME], "first", 1,
        many("Parties", [party("al1", None, False, "From")]),
        many("EmbeddedInstantMessage", [_msg("o1", "WhatsApp", BO, [ME], "older", 1, held)],
             "InstantMessage"),
    )  # fmt: skip
    x = [first, _msg("m2", "WhatsApp", AL, [ME], "later", 2)]
    package = write_package(tmp_path / "p.ufdr", report_xml({"InstantMessage": x}))
    every = _ufdr(package, tmp_path / "out")["i2"]["every_row"]
    assert every["accounts"]["pass"], every["accounts"]
    with closing(sqlite3.connect(tmp_path / "out/case.db")) as conn:
        assert conn.execute(
            "SELECT locator, display_name FROM accounts WHERE identifier = 'al1'"
        ).fetchall() == [("InstantMessage[1]", "Al")]


def test_a_field_the_rules_cannot_work_out_fails_and_says_where():
    right = {"right": ["text"], "wrong": [], "not_checked": []}
    unread = {"right": ["text"], "wrong": [], "not_checked": ["time"]}
    r = import_whole.every_row(
        {"message": [("a", lambda: right)], "call": [("b", lambda: right), ("c", lambda: unread)]}
    )
    assert r["message"]["pass"] and not r["message"]["not_checked"]
    assert not r["call"]["pass"] and r["call"]["not_checked"] == {"time": ["c"]}


def test_a_name_in_an_app_chat_is_the_one_its_table_writes_beside_the_id():
    view = leapp_rules.Chat("X", "ID")
    cols = {"sender": "Who"}
    for cell, name in (
        ("Ann Lee", "Ann Lee"), ("Ann Lee (Local User)", "Ann Lee"), ("Local User", None),
        ("Instagram User", None), ("Deleted Account", None), (" ", None), (None, None),
    ):  # fmt: skip
        assert leapp_rules.shown_name({"Who": cell, "ID": "1"}, view, cols) == name, cell
    assert leapp_rules.shown_name({"ID": "1"}, view, {"sender": "ID"}) is None
    assert leapp_rules.shown_name({"ID": "1"}, view, {"sender": None}) is None


def _threads(rows: dict[str, tuple[dict, dict | None, str]]) -> dict[str, tuple]:
    out = {}
    for name, (row, chat, way) in rows.items():
        t = import_rules.thread({"locator": "X[1]", "further": {}, **row}, chat, way)
        out[name] = (t["key"], t["title"])
    return out


def test_the_thread_rules_read_a_record_as_the_docs_say():
    """docs/ingest/ufdr.md and cellebrite_report.md, "chat key"."""

    def p(ident, name=None, role=None, owner=None) -> dict:
        f = {"Identifier": ident, "Name": name, "Role": role, "IsPhoneOwner": owner}
        return {"type": "Party", "models": {}, "fields": {k: v for k, v in f.items() if v}}

    def held(**named) -> dict:
        return {k: {"many": v, "one": None} for k, v in named.items()}

    sms = {"model": "SMS", "fields": {}}
    me, al, bo = p("1", "Me", owner="True"), p("2", "Al"), p("3")
    chat = {"locator": "Chat[4]", "fields": {}, "models": held(Participants=[me, al, bo])}
    plain = {"fields": {}, "models": held(From=[al])}
    got = _threads(
        {
            "id": (plain, {**chat, "fields": {"Id": " c1 ", "Name": "Us"}}, "incoming"),
            "members": (plain, chat, "incoming"),
            "no members": (plain, {**chat, "models": {}}, "incoming"),
            "no chat": ({"fields": {}, "models": held(From=[al], To=[me, p(None, "Cy"), me])},
                        None, "incoming"),
            "nobody": ({"fields": {}, "models": {}}, None, "unknown"),
            "sms in": ({**sms, "models": held(From=[al], To=[me])}, None, "incoming"),
            "sms out": ({**sms, "models": held(From=[me], To=[bo])}, None, "outgoing"),
            "sms, a party of no role": ({**sms, "models": held(Parties=[me, bo], From=[al])}, None,
                                        "unknown"),
            "sms to one, way unknown": ({**sms, "models": held(To=[bo])}, None, "unknown"),
            "sms, a name alone": ({**sms, "models": held(From=[p(None, "Al")])}, None, "incoming"),
            "sms, nobody": ({**sms, "models": held(From=[me])}, None, "incoming"),
        }
    )  # fmt: skip
    assert got == {
        "id": ("c1", "Us"),
        "members": ("participants:1|2|3", "1 Me\n2 Al\n3"),
        "no members": ("chat_record:Chat[4]", None),
        "no chat": ("participants:1|2|name:Cy", None),
        "nobody": ("row:X[1]", None),
        "sms in": ("sms:2", None),
        "sms out": ("sms:3", None),
        "sms, a party of no role": ("sms:3", None),
        "sms to one, way unknown": ("sms:3", None),
        "sms, a name alone": ("sms:row:X[1]", None),
        "sms, nobody": ("row:X[1]", None),
    }


def test_a_file_is_found_by_either_slash_and_never_guessed_by_its_capitals(tmp_path):
    package = write_package(
        tmp_path / "p.ufdr", "<project/>", {"files/A.jpg": b"1", "files/b.jpg": b"2",
                                            "files/B.jpg": b"3"})  # fmt: skip
    files = import_whole.Files(package, {})
    one_byte = files.sha256("files/A.jpg")
    assert one_byte and files.sha256("\\files\\a.JPG") == one_byte
    assert files.sha256("files/b.jpg") != files.sha256("files/B.jpg")
    assert files.sha256("FILES/B.JPG") is None  # two members differ by capitals alone
    assert files.sha256("files/none.jpg") is None and files.sha256(None) is None
    files.close()


def test_the_package_is_opened_once_however_many_attachments_it_holds(tmp_path, monkeypatch):
    package = write_package(
        tmp_path / "p.ufdr", "<project/>", {f"files/{n}.jpg": bytes([n]) for n in range(5)}
    )
    opened = []
    real = import_whole.zipfile.ZipFile
    monkeypatch.setattr(
        import_whole.zipfile, "ZipFile", lambda *a, **k: opened.append(a) or real(*a, **k)
    )
    with closing(import_whole.Files(package, {})) as files:
        assert len({files.sha256(f"files/{n}.jpg") for n in range(5)}) == 5
    assert len(opened) == 1


# ---------------------------------------------------------------- LEAPP


@pytest.fixture(scope="module", params=["android", "android apps", "ios"])
def leapp(request, tmp_path_factory) -> tuple[str, Path, Path, dict]:
    d = tmp_path_factory.mktemp("leapp")
    build = {"android": _android_edges, "android apps": _android_apps, "ios": _ios_edges}
    lv = build[request.param]()
    if request.param != "ios":  # a voicemail: the one call kind an Android call log states
        lv.add("get_calllog", **{
            "Phone Account Address": A_OWNER, "Partner": A_ALICE, "Deleted": "0",
            "Call Date": "2024-03-01T17:00:00Z", "Phone Account Package": "com.android.phone",
            "Raw Call Type (as stored)": "4", "Duration in Secs": "12"})  # fmt: skip
    if request.param == "android":  # what LEAPP's tables say of the phone itself
        lv.add("Turbo_Battery", **{
            "Timestamp": "2024-03-01T17:00:00Z", "Timezone": "America/New_York"})  # fmt: skip
        lv.add("usagestatsVersion", **{"Property": "Android Version", "Property Value": "14"})
    package = lv.write_zip(d / "p.zip")
    return request.param, package, d / "out", _leapp(package, d / "out")


LEAPP_FAULTS = {
    "every message in one thread": (
        ["UPDATE messages SET thread_id = (SELECT MIN(id) FROM threads)"], "thread"),
    "a thread's title": (
        ["UPDATE threads SET title = 'x' WHERE id = (SELECT MIN(id) FROM threads)"],
        "wrong_title"),
    "a state on every message": (["UPDATE messages SET deleted_flag = 1"], "state"),
    "a sender's text from nowhere": (["UPDATE messages SET sender_raw = 'X'"], "marks"),
    "an attachment from nowhere": (
        ["INSERT INTO attachments (id, source_id, locator, message_id, file_name)"
         " SELECT 'att:' || id, source_id, locator, id, 'x.jpg' FROM messages LIMIT 1"],
        "attachments"),
    "a name from nowhere": (["UPDATE accounts SET display_name = 'Al'"], "wrong_name"),
    "an account that points to a record not naming it": (
        ["UPDATE accounts SET locator = (SELECT MIN(locator) FROM calls)"
         " WHERE identifier = 'bob@example.com'"], "wrong_name"),
    "a service's word as the source wrote it": (
        ["UPDATE message_services SET raw = 'Planted' WHERE rowid ="
         " (SELECT MIN(rowid) FROM message_services)"], "service"),
    "a call kind's word as the source wrote it": (
        ["UPDATE call_kinds SET raw = 'Planted' WHERE rowid ="
         " (SELECT MIN(rowid) FROM call_kinds)"], "kind"),
    "a receiver's text from nowhere": (
        ["UPDATE message_recipients SET raw = 'Planted' WHERE rowid ="
         " (SELECT MIN(rowid) FROM message_recipients)"], "party"),
    "an account no record names": (
        ["INSERT INTO accounts (id, source_id, locator, app, identifier)"
         " SELECT 'acct:checked:x:invented', source_id, locator, app, 'invented'"
         " FROM accounts LIMIT 1"], "wrong_name"),
    "every account the phone's own": (
        ["UPDATE accounts SET device_id = (SELECT id FROM devices)"],
        "marked_but_not_the_phones_own"),
}  # fmt: skip


def test_a_clean_leapp_import_passes_with_every_row_compared(leapp):
    _name, _package, _out, r = leapp
    every = r["i2"]["every_row"]
    assert every["phone"]["pass"] and every["app"]["pass"], every
    assert every["phone"]["message"]["records"] + every["app"]["message"]["records"]


@pytest.mark.parametrize("fault", LEAPP_FAULTS)
def test_a_fault_in_a_leapp_case_is_caught_and_named(tmp_path, monkeypatch, leapp, fault):
    _name, package, out, _r = leapp
    statements, where = LEAPP_FAULTS[fault]

    def plant(conn: sqlite3.Connection) -> None:
        for sql in statements:
            conn.execute(sql)

    r = _held(monkeypatch, out, _leapp, package, plant, tmp_path / "out")
    i2 = r["i2"]
    assert not (i2["phone_tables_pass"] and i2["app_tables_pass"]), i2["every_row"]
    assert where in _named(i2["every_row"]), i2["every_row"]


def test_a_name_first_written_in_a_call_notice_is_the_accounts_name(tmp_path):
    lv = _android_apps()
    lv.add("get_telegramMessages", **{
        "Timestamp": "2024-03-06T09:00:00Z", "Direction": "Incoming", "Sender ID": "888",
        "Sender": "Dee", "Dialog ID": "43", "Chat": "Dee", "Record Origin": "Live",
        "Message": "[Phone call (call id 700, outcome hung up, duration seconds 5)]"})  # fmt: skip
    r = _leapp(lv.write_zip(tmp_path / "p.zip"), tmp_path / "out")
    accounts = r["i2"]["every_row"]["phone"]["accounts"]
    assert accounts["pass"], accounts
    with closing(sqlite3.connect(tmp_path / "out/case.db")) as conn:
        assert conn.execute(
            "SELECT display_name FROM accounts WHERE identifier = '888'"
        ).fetchall() == [("Dee",)]


@pytest.mark.parametrize("frm", [A_OWNER, "insert-address-token", None])
def test_a_thread_a_sent_mms_opens_is_counted_as_titled_by_the_phones_own_side(
    tmp_path, monkeypatch, frm
):
    lv = _android_edges()
    lv.add("get_sms_mms_mms", **{
        "Date": "2024-03-02T10:00:00Z", "Direction": "Sent", "From Address": frm,
        "To Address": A_ALICE, "Body": "first", "MSG ID": "77", "Thread ID": "77"})  # fmt: skip
    package = lv.write_zip(tmp_path / "p.zip")
    threads = _leapp(package, tmp_path / "out")["i2"]["every_row"]["phone"]["threads"]
    assert threads["pass"], threads
    loc = "get_sms_mms_mms/msg_id=77"
    assert loc in threads["titled_by_the_phones_own_side"]["first"]

    def plant(conn: sqlite3.Connection) -> None:
        conn.execute("UPDATE threads SET title = 'x' WHERE locator = ?", (loc,))

    r = _held(monkeypatch, tmp_path / "out", _leapp, package, plant, tmp_path / "again")
    assert r["i2"]["every_row"]["phone"]["threads"]["wrong_title"]["first"] == [loc]


def _leapp_passes(r: dict) -> bool:
    return r["i2"]["phone_tables_pass"] and r["i2"]["app_tables_pass"]


def test_no_row_can_be_added_to_a_leapp_case_unseen(tmp_path, monkeypatch, leapp):
    _name, package, out, _r = leapp
    assert _unseen_strays(monkeypatch, out, _leapp, package, tmp_path, _leapp_passes) == []


def test_no_column_of_a_stored_leapp_record_can_change_unseen(tmp_path, monkeypatch, leapp):
    _name, package, out, _r = leapp
    assert _missed(monkeypatch, out, _leapp, package, tmp_path, _leapp_passes) == []


def test_the_coverage_record_of_a_leapp_file_is_compared_but_for_what_is_listed(
    tmp_path, monkeypatch, leapp
):
    _name, package, out, _r = leapp
    assert _unseen_words(monkeypatch, out, _leapp, package, tmp_path, _leapp_passes) == []


def test_when_a_leapp_phone_recorded_its_zone_is_compared(tmp_path, monkeypatch):
    lv = _android_edges()
    for at in ("2024-03-01T17:00:00Z", "2024-03-02T16:00:00Z", "2024-03-09T16:00:00Z"):
        lv.add("Turbo_Battery", Timestamp=at, Timezone="America/New_York")
    package, out = lv.write_zip(tmp_path / "p.zip"), tmp_path / "out"
    assert _leapp_passes(_leapp(package, out))
    assert _coverage_of(out)["leapp"]["device"]["zone_stretches"] == [
        ["2024-03-01T17:00:00Z", "2024-03-02T16:00:00Z"],
        ["2024-03-09T16:00:00Z", "2024-03-09T16:00:00Z"]]  # fmt: skip
    for n, (key, value) in enumerate((
        ("zone_stretches", [["2024-03-01T17:00:00Z", "2024-03-09T16:00:00Z"]]),
        ("zone_stretches", []), ("zone_spans", []), ("timezone", None), ("os_version", "9"),
    )):  # fmt: skip

        def plant(conn: sqlite3.Connection, key=key, value=value) -> None:
            conn.execute("UPDATE source_coverage SET payload_json = json_set(payload_json, ?,"
                         " json(?))", (f"$.leapp.device.{key}", json.dumps(value)))  # fmt: skip

        r = _held(monkeypatch, out, _leapp, package, plant, tmp_path / f"o{n}")
        assert not _leapp_passes(r), key
        named = r["i2"]["every_row"]["phone"]["the file and its phone"]["wrong"]
        assert [w["field"] for w in named] == [f"source_coverage.payload_json leapp.device.{key}"]
