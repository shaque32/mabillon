"""What each stored record of a LEAPP import should say, worked out from the plain LAVA rows.

The import check's LEAPP field sample (bar I2, eval/validation/import_check.py) compares a seeded
sample of stored rows with these values. This module restates the mapping documented in
docs/ingest/leapp.md ("What is read", "Direction and parties", "Times") for the phone's own
tables, and imports nothing from core/: the rows come from eval/validation/dump_lava.py, which
reads the LAVA database with sqlite3 only.

Covered here (the phone's own tables, which an absence check rests on):
- iLEAPP `sms` (grouped by Message Row ID), `callHistory`, `addressBook`;
- ALEAPP `get_sms_mms`, `get_sms_mms_mms` (grouped by MSG ID), `get_googleMessages` (grouped
  by conversation, time, direction and sender), `get_calllog`, `contacts`.
The app chat and call tables (CHAT_SPECS, CALL_SPECS) are not restated yet: the check lists
the records stored from them as not covered.

A table that lacks a column its reader needs is not read by the importer (docs: "A table is read
only when it has every column its reader uses"), so none of its records should be stored.

Each expected record is keyed by the importer's locator: `<table>/<column>=<value>`, or
`<table>/rowid=<n>` when the value is empty, with the table as the database spells it.
"""

from __future__ import annotations

import math
import re
import sqlite3
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from eval.validation import dump_lava

NATIVE_MESSAGES = "Native Messages"
NATIVE_CALLS = "unknown"  # the app every importer gives the phone's own call log
TOOLS = {"ileapp": "iLEAPP", "aleapp": "ALEAPP"}
IOS_CALL_APPS = {"com.apple.telephony": NATIVE_CALLS, "com.apple.facetime": "FaceTime"}
ANDROID_CALL_DIRECTIONS = {"1": "incoming", "2": "outgoing", "3": "missed", "5": "missed"}
ANDROID_TELEPHONY = "com.android.phone"
OBJECT_REPLACEMENT = "￼"
MAX_SQLITE_INT = 2**63 - 1
_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)
_ACCOUNT_PREFIX = re.compile(r"^(?:[EePp]:|tel:|mailto:)")
_MMS_PART_PATH = re.compile(r"^/\S*/(?:app_parts|parts)/\S+$")
_HANDLE = re.compile(r"^(?:\+?[\d\s().-]{5,}|[^@\s]+@[^@\s]+)$")  # a number or an email

# (tool, artifact key) -> (kind, the columns its reader needs; a table lacking one is not read)
TABLES: dict[tuple[str, str], tuple[str, tuple[str, ...]]] = {
    ("iLEAPP", "sms"): ("message", (
        "Message Row ID", "Message Timestamp", "From Me", "Sender", "Message", "Chat ID",
        "Chat Participants", "Destination Caller ID", "Account", "Attachment Name")),
    ("iLEAPP", "callHistory"): ("call", (
        "Starting Timestamp", "Call Direction", "Answered", "Phone Number", "Service Provider",
        "Call Duration")),
    ("iLEAPP", "addressBook"): ("contact", ()),
    ("ALEAPP", "get_sms_mms"): ("message", (
        "Date", "Type", "Address", "Body", "MSG ID", "Thread ID")),
    ("ALEAPP", "get_sms_mms_mms"): ("message", (
        "Date", "Direction", "From Address", "To Address", "Cc", "Bcc", "Body", "Media", "MSG ID",
        "Thread ID")),
    ("ALEAPP", "get_googleMessages"): ("message", (
        "Message Timestamp", "Direction", "Message Sender", "Message", "Conversation ID",
        "Other Participant/Conversation Name", "Attachment Location", "Message Type")),
    ("ALEAPP", "get_calllog"): ("call", (
        "Call Date", "Raw Call Type (as stored)", "Partner", "Phone Account Address",
        "Phone Account Package", "Duration in Secs")),
    ("ALEAPP", "contacts"): ("contact", ()),
}  # fmt: skip


# ---------------------------------------------------------------- values


def text(v: object) -> str | None:
    """A value as stripped text; None when empty."""
    if v is None:
        return None
    s = str(v).strip()
    return s or None


def ident(v: object) -> str | None:
    """A handle without an iMessage account prefix (E:, P:) or a tel:/mailto: scheme."""
    s = text(v)
    return (_ACCOUNT_PREFIX.sub("", s).strip() or None) if s else None


def split(v: object) -> list[str]:
    """Handles listed with commas or line breaks."""
    s = text(v)
    if s is None:
        return []
    return [p for p in (ident(x) for x in re.split(r"[,\r\n]+", s)) if p]


def locator(table: str, column: str, value: object, rowid: int) -> str:
    v = text(value)
    return f"{table}/{column}={v}" if v is not None else f"{table}/rowid={rowid}"


def time(v: object) -> dict[str, Any]:
    """LEAPP's UTC epoch in seconds: UTC, offset 0, the raw value marked `(LEAPP UTC epoch)`.
    A value that is no number, or outside years 1-9999, keeps its raw text and no time."""
    raw = text(v)
    if raw is None:
        return {"ts_raw": None, "ts_utc": None, "ts_offset_min": None}
    try:
        utc = _EPOCH + timedelta(seconds=float(raw))
    except (ValueError, OverflowError):
        return {"ts_raw": raw, "ts_utc": None, "ts_offset_min": None}
    return {"ts_raw": f"{raw} (LEAPP UTC epoch)", "ts_utc": utc, "ts_offset_min": 0}


def _clock(t: str) -> int | None:
    """Whole seconds from '104' or '[h:]mm:ss'; None for any other form."""
    if re.fullmatch(r"\d+", t):
        return int(t)
    m = re.fullmatch(r"(?:(\d+):)?(\d{1,2}):(\d{2})", t)
    if m:
        h, mi, s = m.groups()
        return int(h or 0) * 3600 + int(mi) * 60 + int(s)
    return None


def duration(v: object) -> int | None:
    """A call length in whole seconds: '104', '00:01:44' or '83.0' (iLEAPP)."""
    t = text(v)
    if t is None:
        return None
    try:
        n = _clock(t)
    except ValueError:  # more digits than int() reads
        return None
    if n is None:
        try:
            f = float(t)
        except ValueError:
            return None
        n = int(f) if math.isfinite(f) and f >= 0 else None
    return _held(n)


def whole_seconds(v: object) -> int | None:
    """ALEAPP's Duration in Secs: digits only."""
    t = text(v)
    if not t or not t.isdecimal():
        return None
    try:
        return _held(_clock(t))
    except ValueError:
        return None


def _held(n: int | None) -> int | None:
    """A length SQLite cannot hold is stored as unknown."""
    return n if n is None or 0 <= n <= MAX_SQLITE_INT else None


def _message(
    sender: str | None, recips: list[str], direction: str, ts: dict[str, Any], body: str
) -> dict[str, Any]:
    # a receiver that is the sender's own account is not stored as a receiver
    to = sorted({r for r in recips if r and r != sender})
    return {
        "party": {"sender": sender, "recipients": to},
        "direction": direction,
        **ts,
        "text": body,
        "app": NATIVE_MESSAGES,
    }


def _call(app: str, frm: str | None, to: str | None, direction: str, ts: dict[str, Any],
          length: int | None) -> dict[str, Any]:  # fmt: skip
    return {"party": {"caller": frm, "callee": to}, "direction": direction, **ts,
            "duration": length, "app": app}  # fmt: skip


def _contact(name: str | None, idents: list[str]) -> dict[str, Any]:
    idents = list(dict.fromkeys(i for i in idents if i)) or [""]
    return {"name": name, "identifiers": idents}


# ---------------------------------------------------------------- tables

Rows = list[tuple[int, dict[str, Any]]]


def _groups(rows: Rows, column: str) -> list[Rows]:
    out: dict[str, Rows] = {}
    for rowid, r in rows:
        out.setdefault(text(r.get(column)) or f"rowid:{rowid}", []).append((rowid, r))
    return list(out.values())


def ios_sms(table: str, rows: Rows) -> Iterator[tuple[str, dict[str, Any]]]:
    for group in _groups(rows, "Message Row ID"):
        rowid, r = group[0]
        loc = locator(table, "message_row_id", r.get("Message Row ID"), rowid)
        owners = [i for i in (ident(r.get("Destination Caller ID")), ident(r.get("Account"))) if i]
        owner = owners[0] if owners else None
        members = split(r.get("Chat Participants"))
        from_me = text(r.get("From Me"))
        if from_me == "1":
            direction, sender, recips = "outgoing", owner, members
        elif from_me == "0":
            direction, sender = "incoming", ident(r.get("Sender"))
            recips = [p for p in members if p != sender] + [owner] if owner else []
        else:
            direction, sender, recips = "unknown", None, []
        body = str(r.get("Message") or "").replace(OBJECT_REPLACEMENT, "")
        yield loc, _message(sender, recips, direction, time(r.get("Message Timestamp")), body)


def _sms_direction(v: object) -> str:
    return {"received": "incoming", "sent": "outgoing"}.get((text(v) or "").lower(), "unknown")


def android_sms(table: str, rows: Rows) -> Iterator[tuple[str, dict[str, Any]]]:
    for rowid, r in rows:
        loc = locator(table, "msg_id", r.get("MSG ID"), rowid)
        direction = _sms_direction(r.get("Type"))
        other = ident(r.get("Address"))
        sender = other if direction == "incoming" else None
        recips = [other] if direction != "incoming" and other else []
        yield loc, _message(sender, recips, direction, time(r.get("Date")),
                            str(r.get("Body") or ""))  # fmt: skip


def android_mms(table: str, rows: Rows) -> Iterator[tuple[str, dict[str, Any]]]:
    for group in _groups(rows, "MSG ID"):
        rowid, r = group[0]
        loc = locator(table, "msg_id", r.get("MSG ID"), rowid)
        direction = _sms_direction(r.get("Direction"))
        frm = ident(r.get("From Address"))
        named = list(dict.fromkeys(p for k in ("To Address", "Cc", "Bcc") for p in split(r.get(k))))
        to = [] if direction == "incoming" else named
        sender = frm if frm and frm.lower() != "insert-address-token" else None
        # text parts joined in order; a part's file path ALEAPP wrote as Body is no text
        texts = [b for b in (text(x.get("Body")) for _, x in group)
                 if b and not _MMS_PART_PATH.match(b)]  # fmt: skip
        yield loc, _message(sender, to, direction, time(r.get("Date")), "\n".join(texts))


def google_messages(table: str, rows: Rows) -> Iterator[tuple[str, dict[str, Any]]]:
    keys = ("Conversation ID", "Message Timestamp", "Direction", "Message Sender")
    groups: dict[tuple[str, ...], Rows] = {}
    for rowid, r in rows:
        groups.setdefault(tuple(text(r.get(k)) or "" for k in keys), []).append((rowid, r))
    for group in groups.values():
        rowid, r = group[0]
        loc = f"{table}/rowid={rowid}"
        d = (text(r.get("Direction")) or "").lower()
        direction = d if d in ("incoming", "outgoing") else "unknown"
        body = "\n".join(t for t in (text(x.get("Message")) for _, x in group) if t)
        sender_id = ident(r.get("Message Sender"))
        convo = text(r.get("Other Participant/Conversation Name"))
        if direction == "outgoing":
            sender, recips = sender_id, [ident(convo)] if convo and _HANDLE.match(convo) else []
        elif direction == "incoming":
            sender, recips = sender_id, []
        else:
            sender, recips = None, []
        yield loc, _message(sender, [r_ for r_ in recips if r_], direction,
                            time(r.get("Message Timestamp")), body)  # fmt: skip


def ios_calls(table: str, rows: Rows) -> Iterator[tuple[str, dict[str, Any]]]:
    for rowid, r in rows:
        loc = locator(table, "rowid", rowid, rowid)
        provider = text(r.get("Service Provider")) or ""
        app = IOS_CALL_APPS.get(provider.lower(), provider or NATIVE_CALLS)
        other = ident(r.get("Phone Number"))
        d = (text(r.get("Call Direction")) or "").lower()
        if d == "outgoing":
            direction, frm, to = "outgoing", None, other
        elif d == "incoming":
            missed = (text(r.get("Answered")) or "").lower() == "no"
            direction, frm, to = "missed" if missed else "incoming", other, None
        else:
            direction, frm, to = "unknown", None, None
        yield loc, _call(app, frm, to, direction, time(r.get("Starting Timestamp")),
                         duration(r.get("Call Duration")))  # fmt: skip


def android_calls(table: str, rows: Rows) -> Iterator[tuple[str, dict[str, Any]]]:
    for rowid, r in rows:
        loc = locator(table, "rowid", rowid, rowid)
        other, owner = ident(r.get("Partner")), ident(r.get("Phone Account Address"))
        direction = ANDROID_CALL_DIRECTIONS.get(text(r.get("Raw Call Type (as stored)")) or "",
                                                "unknown")  # fmt: skip
        package = text(r.get("Phone Account Package"))
        another_app = bool(package) and package != ANDROID_TELEPHONY
        # a call of unknown direction, or another app's call, is stored with neither side
        if another_app or direction == "unknown":
            frm, to = None, None
        elif direction == "outgoing":
            frm, to = owner, other
        else:
            frm, to = other, owner
        yield loc, _call(NATIVE_CALLS, frm, to, direction, time(r.get("Call Date")),
                         whole_seconds(r.get("Duration in Secs")))  # fmt: skip


def _entries(v: object) -> list[str]:
    """'Mobile: +1 555 0100' lines -> the values."""
    s = text(v)
    if s is None:
        return []
    out = []
    for line in (ln.strip() for ln in s.splitlines()):
        if not line:
            continue
        _label, sep, value = line.partition(": ")
        out.append(value.strip() if sep and value.strip() else line)
    return out


def ios_contacts(table: str, rows: Rows) -> Iterator[tuple[str, dict[str, Any]]]:
    for rowid, r in rows:
        parts = (text(r.get(k)) for k in ("First Name", "Middle Name", "Last Name"))
        name = text(r.get("Display Name")) or " ".join(p for p in parts if p) or text(
            r.get("Company"))  # fmt: skip
        idents = _entries(r.get("Phone Numbers")) + _entries(r.get("Email addresses"))
        yield locator(table, "rowid", rowid, rowid), _contact(name or None, idents)


def android_contacts(table: str, rows: Rows) -> Iterator[tuple[str, dict[str, Any]]]:
    for rowid, r in rows:
        found = text(r.get("Phone Number")) or text(r.get("Email Address"))
        yield (locator(table, "rowid", rowid, rowid),
               _contact(text(r.get("Display Name")), [found] if found else []))  # fmt: skip


READERS = {
    ("iLEAPP", "sms"): ios_sms,
    ("iLEAPP", "callHistory"): ios_calls,
    ("iLEAPP", "addressBook"): ios_contacts,
    ("ALEAPP", "get_sms_mms"): android_sms,
    ("ALEAPP", "get_sms_mms_mms"): android_mms,
    ("ALEAPP", "get_googleMessages"): google_messages,
    ("ALEAPP", "get_calllog"): android_calls,
    ("ALEAPP", "contacts"): android_contacts,
}


# ---------------------------------------------------------------- a package


def phone_records(lava_dir: Path) -> dict[str, Any]:
    """Every record the phone's own tables should store, by kind and locator, and what was
    found of each covered table: {"tool", "records": {kind: {locator: want}}, "tables":
    {table: {"key", "kind", "rows", "records", "read"}}}. "read" is False, with why, for a table
    the importer does not read (missing from the database, or lacking a column it needs)."""
    records: dict[str, dict[str, dict[str, Any]]] = {"message": {}, "call": {}, "contact": {}}
    tables: dict[str, dict[str, Any]] = {}
    with dump_lava.connect(lava_dir) as conn:
        raw_tool, arts = dump_lava.artifacts(lava_dir, conn)
        tool = TOOLS.get(raw_tool.strip().lower(), raw_tool)
        known = {k.lower(): k for t, k in TABLES if t == tool}
        for art in arts:
            key = known.get(art["key"].lower()) if art["key"].isascii() else None
            if key is None:
                continue
            kind, needed = TABLES[(tool, key)]
            info: dict[str, Any] = {"key": key, "kind": kind, "rows": 0, "records": 0}
            if art["table"] is None:
                tables[str(art["key"])] = {**info, "read": False, "why": "not in the database"}
                continue
            heads = _headers(conn, art["table"], art["column_map"])
            missing = [c for c in needed if c not in heads]
            if missing:
                tables[art["table"]] = {**info, "read": False, "why": f"no column {missing[0]}"}
                continue
            rows = list(dump_lava.table_rows(conn, art["table"], art["column_map"]))
            got = dict(READERS[(tool, key)](art["table"], rows))
            records[kind].update(got)
            tables[art["table"]] = {**info, "rows": len(rows), "records": len(got), "read": True}
    return {"tool": tool, "records": records, "tables": tables}


def _headers(conn: sqlite3.Connection, table: str, column_map: dict[str, str]) -> set[str]:
    cols = [r[1] for r in conn.execute(f"PRAGMA table_info({dump_lava.quote(table)})")]
    return {column_map.get(c, c) for c in cols}


def covered_table(loc: str) -> str:
    """The table part of a locator."""
    return loc.split("/", 1)[0]
