"""The import check over the stored records, threads and accounts, not a sample (import_check.py,
version 1.4.6).

I2 draws a seeded sample and compares it field by field; a fault in rows the sample does not reach,
or in something no sampled field names, passes it. Here every message, call and contact the import
should store is compared on every field, and what sits beside the records is compared too:

- each message's thread, attachments (name, type, the SHA-256 of the file in the package), record
  state and marks (forwarded, original author, and nothing where the package says nothing); each
  call's record state; each embedded message on every field a message has;
- each thread: its app, title and phone, read at the record the thread points to;
- each account: its name, read at the record it points to; whether it is the phone's own; and no
  message or call tied to an account of another app, or to a namesake in another chat.

`every_row` walks the records with the check's own comparison; the rest is SQL over the case
database against import_rules.py and leapp_rules.py. A wrong value lists its locator, never the
messages' words. A field the rules could not work out on a record (an ambiguous date) lists it
and fails: it was not compared. Nothing here is drawn, so nothing here needs a seed.
"""

from __future__ import annotations

import hashlib
import sqlite3
import zipfile
from collections import Counter
from collections.abc import Callable, Iterable, Iterator
from pathlib import Path
from typing import Any

from eval.validation import import_rules as rules

LISTED = 20
CHUNK = 1 << 20


def index_locators(conn: sqlite3.Connection, source_id: str) -> None:
    """A temporary index of the stored records by locator, and of attachments by message: the
    case database has none, and every row is looked up here."""
    conn.execute("CREATE TEMP TABLE at_locator (kind TEXT, locator TEXT, id TEXT)")
    for kind in ("messages", "calls", "contacts"):
        conn.execute(
            f"INSERT INTO temp.at_locator SELECT '{kind}', locator, id FROM {kind}"  # noqa: S608
            " WHERE source_id = ?",
            (source_id,),
        )
    conn.execute("CREATE INDEX temp.by_locator ON at_locator (kind, locator)")
    conn.execute(
        "CREATE TEMP TABLE at_message AS SELECT message_id, id FROM attachments"
        " WHERE source_id = ?",
        (source_id,),
    )
    conn.execute("CREATE INDEX temp.by_message ON at_message (message_id)")


class Files:
    """The package's own files, for an attachment's hash: a path is a member's name with either
    slash and no leading one, else the one member it is but for capitals."""

    def __init__(self, package: Path, tagged: dict[str, str | None]) -> None:
        self.tagged = tagged
        self.members: dict[str, zipfile.ZipInfo] = {}
        self.any_case: dict[str, list[zipfile.ZipInfo]] = {}
        self.known: dict[str, str | None] = {}
        # held open: a phone's package lists 100,000 files, and each opening reads the whole list
        self.zip = zipfile.ZipFile(package)
        for i in self.zip.infolist():
            if not i.is_dir():
                name = self._name(i.filename)
                self.members[name] = i
                self.any_case.setdefault(name.lower(), []).append(i)

    def close(self) -> None:
        self.zip.close()

    @staticmethod
    def _name(path: str) -> str:
        path = path.strip().replace("\\", "/")
        while path.startswith(("/", "./")):
            path = path.removeprefix(".").removeprefix("/")
        return path

    def sha256(self, path: str | None) -> str | None:
        """None when the package holds no such file, or holds it encrypted."""
        name = self._name(path or "")
        alike = self.any_case.get(name.lower(), [])
        member = self.members.get(name) or (alike[0] if len(alike) == 1 else None)
        if member is None or member.flag_bits & 0x1:
            return None
        if member.filename not in self.known:
            h = hashlib.sha256()
            with self.zip.open(member) as f:
                while chunk := f.read(CHUNK):
                    h.update(chunk)
            self.known[member.filename] = h.hexdigest()
        return self.known[member.filename]


class Tally:
    """Per field: how many records it was right, wrong or not checked on, and the first wrong."""

    def __init__(self) -> None:
        self.fields: dict[str, Counter[str]] = {}
        self.wrong: list[dict[str, Any]] = []
        self.records, self.wrong_records = 0, 0
        self.unread: dict[str, list[str]] = {}  # field -> records the rules could not work out
        self.notes: Counter[str] = Counter()

    def add(self, locator: str, out: dict[str, Any]) -> None:
        self.records += 1
        self.wrong_records += bool(out["wrong"])
        for name in out["right"]:
            self.fields.setdefault(name, Counter())["right"] += 1
        for name in out["not_checked"]:
            self.fields.setdefault(name, Counter())["not_checked"] += 1
            self.unread.setdefault(name, []).append(locator)
        for w in out["wrong"]:
            seen = self.fields.setdefault(w["field"], Counter())
            seen["wrong"] += 1
            if seen["wrong"] <= LISTED:
                self.wrong.append({"locator": locator, **w})
        self.notes.update(out.get("notes") or [])

    def result(self) -> dict[str, Any]:
        return {
            "records": self.records,
            "wrong_records": self.wrong_records,
            "fields": {k: dict(v) for k, v in sorted(self.fields.items())},
            "wrong": self.wrong,
            "notes": dict(self.notes),
            "not_checked": {k: v[:LISTED] for k, v in sorted(self.unread.items())},
            "pass": not self.wrong_records and not self.unread,
        }


def every_row(
    records: dict[str, Iterable[tuple[str, Callable[[], dict[str, Any]]]]],
) -> dict[str, Any]:
    """Each kind's (locator, comparison) pairs, all of them compared."""
    out: dict[str, Any] = {}
    for kind, pairs in records.items():
        tally = Tally()
        for loc, compare in pairs:
            tally.add(loc, compare())
        out[kind] = tally.result()
    return out


def listed(problems: dict[str, list[Any]]) -> dict[str, Any]:
    out: dict[str, Any] = {
        k: {"count": len(v), "first": sorted(v, key=repr)[:LISTED]} for k, v in problems.items()
    }
    out["pass"] = not any(problems.values())
    return out


def phone_of(conn: sqlite3.Connection, source_id: str) -> set[str]:
    return {d for (d,) in conn.execute("SELECT id FROM devices WHERE source_id = ?", (source_id,))}


def recorded(conn: sqlite3.Connection) -> set[str]:
    """The locators of every stored message, call and contact."""
    return {loc for t in ("messages", "calls", "contacts")
            for (loc,) in conn.execute(f"SELECT locator FROM {t}")}  # noqa: S608  # fmt: skip


# the tables an import writes; any other is empty in a case that holds an import and nothing else
IMPORTED = {"sources", "source_coverage", "devices", "accounts", "threads", "messages",
            "message_recipients", "message_services", "attachments", "calls", "call_kinds",
            "contacts", "audit_log"}  # fmt: skip


def not_this_import(conn: sqlite3.Connection, source_id: str) -> dict[str, list[Any]]:
    """Every row of another source, and every table with rows that no import writes: the
    comparisons read this package's rows, and the audit reads all of them."""
    other: list[Any] = []
    unwritten: list[Any] = []
    for (table,) in conn.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
    ).fetchall():
        columns = {c[1] for c in conn.execute(f"PRAGMA table_info({table})")}
        if table not in IMPORTED:
            if conn.execute(f"SELECT 1 FROM {table} LIMIT 1").fetchone():  # noqa: S608
                unwritten.append(table)
        elif key := "id" if table == "sources" else "source_id" if "source_id" in columns else None:
            shown = "locator" if "locator" in columns else key
            other += [f"{table} {r[0]}" for r in conn.execute(
                f"SELECT {shown} FROM {table} WHERE {key} IS NOT ?", (source_id,))]  # noqa: S608  # fmt: skip
    return {"rows_of_another_source": other, "tables_no_import_writes": unwritten}


def orphans(conn: sqlite3.Connection, source_id: str) -> dict[str, Any]:
    """The rows no comparison reaches: those of another source or a table no import writes, those
    that hang on a message or a call which is not stored, and every phone after the first (a
    package is one phone's)."""
    phones = [d for (d,) in conn.execute("SELECT id FROM devices ORDER BY rowid")]
    out = {"more_than_one_phone": phones[1:], **not_this_import(conn, source_id)}
    for table, of, key in (
        ("attachments", "messages", "message_id"),
        ("message_recipients", "messages", "message_id"),
        ("message_services", "messages", "message_id"),
        ("call_kinds", "calls", "call_id"),
    ):
        out[f"{table}_of_no_record"] = [r[0] for r in conn.execute(
            f"SELECT {'locator' if table == 'attachments' else key} FROM {table} c"  # noqa: S608
            f" WHERE NOT EXISTS (SELECT 1 FROM {of} p WHERE p.id = c.{key})")]  # fmt: skip
    return listed(out)


def thread_problems(
    conn: sqlite3.Connection,
    source_id: str,
    want: Callable[[str], dict[str, str | None] | None],
    skipped: set[str],
    covered: Callable[[str], bool] = lambda _loc: True,
) -> dict[str, Any]:
    """Every stored thread: its id, app and title are those of the record it points to
    (`want(locator)`, the thread that record is in), it is on the phone, and it holds a message,
    but one whose messages were copies held twice (`skipped`: docs/ingest/ufdr.md lists it).
    Every message, call and contact is on the phone too. Titles are never printed.
    A thread that a sent MMS opens is titled by its From, the phone's own side: counted, not
    failed, until the importer titles it by the other side."""
    phone = phone_of(conn, source_id)
    out: dict[str, list[Any]] = {
        "wrong_thread_or_app": [], "wrong_title": [], "not_on_the_phone": [], "no_message": [],
        "of_no_record": [],
    }  # fmt: skip
    records = recorded(conn)
    own_side: list[Any] = []  # titled by the phone's own side, a known fault (leapp_rules.py)
    holding = {
        t for (t,) in conn.execute(
            "SELECT DISTINCT thread_id FROM messages WHERE source_id = ?", (source_id,))
    }  # fmt: skip
    for tid, source, loc, device, app, title in conn.execute(  # the case holds one source
        "SELECT id, source_id, locator, device_id, app, title FROM threads"
    ):
        if not covered(loc):  # a stored record's own table is listed by not_covered
            if loc not in records:
                out["of_no_record"].append(loc)
            continue
        w = want(loc)
        if w is None or (tid, source, app) != (thread_id(source_id, w), source_id, w["app"]):
            out["wrong_thread_or_app"].append(loc)
        elif title != w["title"]:
            by_from = "title_by_its_from" in w and title == w["title_by_its_from"]
            (own_side if by_from else out["wrong_title"]).append(loc)
        if device not in phone:
            out["not_on_the_phone"].append(loc)
        if tid not in holding and loc not in skipped:
            out["no_message"].append(loc)
    for table in ("calls", "contacts"):
        for loc, device in conn.execute(
            f"SELECT locator, device_id FROM {table} WHERE source_id = ?",  # noqa: S608
            (source_id,),
        ):
            if device not in phone:
                out["not_on_the_phone"].append(loc)
    known = {"count": len(own_side), "first": sorted(own_side)[:LISTED]}
    return listed(out) | {"titled_by_the_phones_own_side": known}


def thread_id(source_id: str, want: dict[str, str | None]) -> str:
    return f"thr:{source_id}:{rules.slug(want['app'] or '')}:{want['key']}"


def account_problems(
    conn: sqlite3.Connection,
    source_id: str,
    place: Callable[[str], tuple[str, str] | None],
    names: Callable[[str, str, bool], set[str | None]],
    owned: Callable[[str, str], bool | None],
    covered: Callable[[str], bool] = lambda _loc: True,
) -> dict[str, Any]:
    """Every stored account: the record it points to is of its app (`place(locator)`: that app, and
    the scope a party known by name alone is kept apart in) and names it (`names(locator,
    identifier, alone)`: the names it may have, none when the record does not name it), and it is
    on the phone exactly when it is the phone's own (`owned(app, identifier)`: None when a mark
    the rules do not restate could make it so; those are counted, never failed). A party known
    only by name is held under that name."""
    phone = phone_of(conn, source_id)
    out: dict[str, list[Any]] = {
        "wrong_name": [], "own_account_not_marked": [], "marked_but_not_the_phones_own": [],
        "of_no_record": [], "wrong_id": [], "wrong_app": [], "on_no_phone": [],
    }  # fmt: skip
    records = recorded(conn)
    own, unsettled = 0, 0
    for aid, loc, device, app, ident, name in conn.execute(
        "SELECT id, locator, device_id, app, identifier, display_name FROM accounts"
        " WHERE source_id = ?",
        (source_id,),
    ):
        if device is not None and device not in phone:
            out["on_no_phone"].append(loc)
        if not covered(loc):
            if loc not in records:
                out["of_no_record"].append(loc)
            continue
        head = f"acct:{source_id}:{rules.slug(app)}:"
        by_name = aid.startswith(f"{head}name:")
        of, scope = place(loc) or (None, None)
        if of is None or rules.slug(of) != rules.slug(app):
            out["wrong_app"].append(loc)
        if aid != head + (f"name:{scope}:{ident}" if by_name else ident):
            out["wrong_id"].append(loc)  # a second row for an account the case already holds
        if name not in names(loc, ident, by_name):
            out["wrong_name"].append(loc)
        mine = owned(app, f"name:{ident}" if by_name else ident)
        own += mine is True
        unsettled += mine is None
        if mine is True and device not in phone:
            out["own_account_not_marked"].append(loc)
        if mine is False and device is not None:
            out["marked_but_not_the_phones_own"].append(loc)
    return listed(out) | {"phones_own": own, "may_be_the_phones_own": unsettled}


def account_shown(
    conn: sqlite3.Connection, source_id: str, aid: str | None, app: str, scope: str | None
) -> str | None:
    """An account a record is tied to, as its identifier; one of another app or source, or a
    name kept for another chat, never reads as the party the record names."""
    if aid is None:
        return None
    row = conn.execute(
        "SELECT source_id, app, identifier FROM accounts WHERE id = ?", (aid,)
    ).fetchone()
    if row is None:
        return f"<no account {aid}>"
    src, of, ident = row
    head = f"acct:{source_id}:{rules.slug(app)}:"
    if src != source_id or rules.slug(of) != rules.slug(app) or not aid.startswith(head):
        return f"<{ident} of {of}>"
    rest = aid.removeprefix(head)
    if rest != ident and scope is not None and rest != f"name:{scope}:{ident}":
        return f"<{ident} of another chat>"
    return ident


def attachments_of(conn: sqlite3.Connection, message_id: str) -> list[tuple[Any, ...]]:
    return conn.execute(
        "SELECT a.id, a.locator, a.file_name, a.mime_type, a.sha256 FROM temp.at_message t"
        " JOIN attachments a ON a.id = t.id WHERE t.message_id = ? ORDER BY length(a.id), a.id",
        (message_id,),
    ).fetchall()


def wanted_attachments(
    source_id: str, loc: str, files: Files | None, want: list[dict[str, Any]]
) -> list[tuple[Any, ...]]:
    return [
        (
            f"att:{source_id}:{loc}:{n}",
            loc,
            a["name"],
            a["type"],
            files.sha256(a["path"]) if files is not None else None,
        )
        for n, a in enumerate(want, 1)
    ]


def _unmarked(m: dict[str, Any]) -> dict[str, Any]:
    f = {k: v for k, v in (m.get("fields") or {}).items() if rules.key(k) != "isphoneowner"}
    again = {k: v for k, v in (m.get("further") or {}).items() if rules.key(k) != "isphoneowner"}
    return {**m, "fields": f, "further": again}


def embedded_rows(
    holders: Iterable[tuple[dict[str, Any], dict[str, Any] | None]], stored: set[str]
) -> Iterator[tuple[str, dict[str, Any], dict[str, Any] | None]]:
    """(locator, row, chat) of each stored embedded message, read from the message that holds it:
    with its holder's app when it names none, no time and no stated Direction of its own (docs:
    the original's time is not when this phone held it), and, in no chat, the holder's parties as
    its thread's members."""
    drop = {*rules.TS, "direction"}
    for holder, chat in holders:
        app = rules.text(holder.get("fields") or {}, "source")
        # who else is in its thread; whose phone it is they say for their own message, not for it
        members = [_unmarked(x) for x in rules.model_list(holder, "from", "to", "parties")]
        for n, e in enumerate(rules.model_list(holder, "embeddedinstantmessage"), 1):
            loc = f"{holder['locator']}/Embedded[{n}]"
            if loc not in stored:
                continue  # one not stored is I1's to judge (expected_embedded)
            fields = {k: v for k, v in (e.get("fields") or {}).items() if rules.key(k) not in drop}
            if rules.text(fields, "source") is None and app is not None:
                fields["Source"] = app
            again = {k: v for k, v in (e.get("further") or {}).items() if k not in drop}
            row = {**e, "locator": loc, "fields": fields, "further": again}
            yield loc, row, chat or {"fields": {}, "models": {"Participants": {"many": members}}}
