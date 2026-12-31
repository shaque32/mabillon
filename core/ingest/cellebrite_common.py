"""Shared mapping for Cellebrite Excel and PDF reports, also used by the UFDR importer.

Both readers turn their input into `RawTable`s (header text plus rows of cell values, each with a
locator). Everything after that (column mapping, party parsing, times, deleted flags, ids, writing
canonical rows and the coverage record) lives here so the two formats behave identically.

Layout assumptions are documented in docs/ingest/cellebrite_report.md. core/ingest/ufdr.py feeds
the message and call mapping and the writer with rows built from UFDR models instead of cells.
"""

from __future__ import annotations

import json
import re
import sqlite3
from collections import Counter, defaultdict
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, date, datetime, timedelta, timezone
from enum import StrEnum
from itertools import combinations

from core import db
from core.contracts import (
    CallDirection,
    CallKind,
    ExtractionType,
    Fidelity,
    MessageDirection,
    MessageService,
    Source,
    SourceKind,
    Timestamp,
)
from core.enrich.records import TEXTS_APART
from core.ingest import forwarded, rows_digest, tested
from core.ingest.account_codes import encoder
from core.ingest.source_file import SourceFile
from core.review import audit_log

# 0.3.1: devices.timezone holds only the summary's Device time zone, never the report's display
# zone (with none, the phone's zone is unknown). 0.3.2: records the format check
# (core/ingest/tested.py). 0.4.0: an incoming call whose type or status says missed, declined
# or never connected imports as missed, not incoming, and one whose other columns say anything
# not read as connected has no direction (stated_call_direction, `_CONNECTED`). 0.4.1: logs
# import.rows, a digest of the rows it wrote (core/ingest/rows_digest.py). 0.4.2: a call kind
# in Type (Voice, Video) is skipped, and direction columns that disagree (Outgoing with
# Incoming, Missed with Established) leave the call with no direction. 0.4.3: a To that names
# no readable party stores no receivers (never the chat's other members), and a chat member
# with the sender's identifier (party_key) is never a receiver; a message whose record and chat
# mark its sender both as the owner and as not has no direction; a chat record with no id and no
# members is one thread.
# 0.4.4: the sides table (docs/ingest/sides.md): a record whose statements about its sides
# disagree is stored with direction unknown and no side, and counted; a Status alone sets a
# direction only beside an owner mark saying the same; a sender marked not the owner's makes
# the message incoming; parties with no role are placed by the owner's mark (G1).
# 0.5.0: each message's service and each call's kind, where a column of the record states it
# (`stated_service`, `stated_call_kind`; contracts and schema 0.10.0).
# 0.5.1: an app notice (its sender is the tool's "System Message", no one's account) with no
# stated direction has direction unknown, no longer incoming (`app_notice`).
# 0.5.2: a call's Status "Unknown" says nothing, as a blank one does, so it no longer clears the
# direction another column states (`_says_nothing`), and every Direction, Type and Status column
# is read for a call's direction, not only the first of each (`_direction_values`). A notice
# whose party cell holds "System Message" twice, as identifier and name, is one too.
# 0.5.3: a further Direction or Type with a word not read ('Cancelled', 'Busy') leaves an incoming
# call's direction unknown and is listed, in any column order; one naming the network or the
# device ('Phone') says nothing in any column (`_CALL_LABELS`).
# 0.5.4: a message or call that writes one field twice (or in a second column) with two values is
# never settled by the first: every Direction, Folder, Status, time, text, length and sender is
# read (docs/ingest/sides.md, "Written twice").
# 0.5.5: a message whose Direction, Folder, Status or Type holds a word outside the closed list
# (`_KNOWN_STATES`: a draft, one that failed) is not stored as sent (docs/ingest/sides.md, row MU).
IMPORTER_VERSION = "0.5.5"
HEADER_SCAN_ROWS = 10
MAX_LISTED = 50  # cap on ids listed in a coverage payload
FORWARDED_LABEL_RE = re.compile(r"\b(?:auto-?)?forward(?:ed)?\b", re.IGNORECASE)

EXCEL_CELL_LIMIT = 32767  # characters; Excel truncates longer cell text

type Cell = str | int | float | bool | datetime | None

_OFF = r"[+-]\s*\d{1,2}(?::?\d{2})?"  # a UTC offset as written: '+3', '-05:00', '+0530'


class RecordKind(StrEnum):
    CHATS = "chats"
    SMS = "sms"
    CALLS = "calls"
    CONTACTS = "contacts"
    ACCOUNTS = "accounts"


@dataclass(frozen=True)
class Merge:
    """A merged cell range, as 0-based indexes into RawTable.rows and into the row's cells."""

    first_row: int
    last_row: int
    first_col: int
    last_col: int


@dataclass
class RawTable:
    """One sheet (Excel) or one table (PDF) as read, before any interpretation."""

    name: str
    kind_hint: RecordKind | None  # from the sheet name or section title, if recognised
    rows: list[tuple[str, list[Cell]]]  # (locator, cells), header rows included
    reflowed: bool = False  # True for PDF: line breaks in cells may come from page layout
    app_hint: str | None = None  # app named in the sheet or section title ('Chats - WhatsApp')
    merges: list[Merge] = field(default_factory=list)  # merged ranges (Excel only)
    header_notes: list[str] = field(default_factory=list)  # e.g. a two-row header was joined


# ---------------------------------------------------------------- names and aliases

_INVISIBLE_RE = re.compile("[​‌‍⁠﻿]")


def norm(text: object) -> str:
    """Lowercase, whitespace collapsed (no-break spaces included), invisible marks removed."""
    s = _INVISIBLE_RE.sub("", str(text)).replace(" ", " ")
    return re.sub(r"\s+", " ", s).strip().lower()


def header_norm(text: object) -> str:
    """A header name for alias lookup: `norm` plus a trailing ':' or '*' removed and the
    separators in 'Timestamp - Date' / 'Timestamp:Date' written as 'timestamp: date'."""
    n = norm(text).rstrip(":*").strip()
    n = re.sub(r"\s*[:–—]\s*", ": ", n)
    return re.sub(r"^(timestamp|start time|time stamp) - ", r"\1: ", n)


SHEET_KINDS: dict[str, RecordKind] = {
    "chats": RecordKind.CHATS,
    "chat": RecordKind.CHATS,
    "chat messages": RecordKind.CHATS,
    "instant messages": RecordKind.CHATS,
    "instant message": RecordKind.CHATS,
    "sms messages": RecordKind.SMS,
    "sms": RecordKind.SMS,
    "sms/mms": RecordKind.SMS,
    "sms & mms": RecordKind.SMS,
    "mms messages": RecordKind.SMS,
    "mms": RecordKind.SMS,
    "messages": RecordKind.SMS,
    "text messages": RecordKind.SMS,
    "call log": RecordKind.CALLS,
    "call logs": RecordKind.CALLS,
    "calls": RecordKind.CALLS,
    "call history": RecordKind.CALLS,
    "contacts": RecordKind.CONTACTS,
    "address book": RecordKind.CONTACTS,
    "user accounts": RecordKind.ACCOUNTS,
    "accounts": RecordKind.ACCOUNTS,
}
# Report categories Mabillon does not import (yet). The timeline repeats messages and calls, so it
# is never imported. Coverage lists every such sheet or section with its row count.
NOT_IMPORTED_CATEGORIES = {
    "timeline",
    "locations",
    "device locations",
    "web history",
    "web bookmarks",
    "searched items",
    "installed applications",
    "applications usage",
    "cell towers",
    "wireless networks",
    "calendar",
    "notes",
    "emails",
    "images",
    "videos",
    "audio",
    "documents",
    "data files",
    "cookies",
    "passwords",
    "social media",
    "voicemail",
    "recordings",
}
SUMMARY_SHEETS = {
    "summary",
    "extraction summary",
    "case information",
    "report summary",
    "device information",
    "device info",
    "extraction information",
}
# Apps a sheet or section title may name next to its kind ('Chats - WhatsApp',
# 'Instant Messages (Telegram)', 'Signal Chats'). Only these, so a title such as
# 'Chat Statistics' is never read as chats.
KNOWN_APPS = {
    "whatsapp": "WhatsApp",
    "whatsapp business": "WhatsApp Business",
    "telegram": "Telegram",
    "signal": "Signal",
    "instagram": "Instagram",
    "facebook messenger": "Facebook Messenger",
    "messenger": "Messenger",
    "snapchat": "Snapchat",
    "viber": "Viber",
    "wechat": "WeChat",
    "imessage": "iMessage",
    "skype": "Skype",
    "line": "Line",
    "kik": "Kik",
    "discord": "Discord",
    "wickr": "Wickr",
    "threema": "Threema",
    "sms": "SMS",
    "mms": "MMS",
}
_COUNT_SUFFIX_RE = re.compile(r"\s*\(\s*[\d,]+\s*\)$")  # "Chats (1,234)"


def _title_parts(title: str) -> tuple[RecordKind, str | None] | None:
    t = _COUNT_SUFFIX_RE.sub("", norm(title)).strip()
    if "timeline" in t:
        return None  # the timeline repeats messages and calls; never imported
    if t in SHEET_KINDS:
        return SHEET_KINDS[t], None
    candidates: list[tuple[str, str]] = []
    m = re.fullmatch(r"(.+?)\s*(?:-|–|:|\()\s*(.+?)\)?", t)
    if m:
        candidates += [(m.group(1), m.group(2)), (m.group(2), m.group(1))]
    for app in KNOWN_APPS:
        if t.startswith(app + " "):
            candidates.append((t[len(app) + 1 :], app))
    for kind_part, app_part in candidates:
        kind = SHEET_KINDS.get(kind_part.strip())
        app = KNOWN_APPS.get(app_part.strip())
        if kind is not None and app is not None:
            if kind is RecordKind.SMS and app not in ("SMS", "MMS", "iMessage"):
                kind = RecordKind.CHATS  # 'WhatsApp Messages' are chats, not SMS
            return kind, app
    return None


def kind_for_title(title: str) -> RecordKind | None:
    parts = _title_parts(title)
    return parts[0] if parts else None


def app_for_title(title: str) -> str | None:
    parts = _title_parts(title)
    return parts[1] if parts else None


_COMMON = {
    "app": ["source", "application", "app", "service", "app name", "application name"],
    "deleted": [
        "deleted",
        "deleted - instant message",
        "deleted - message",
        "deleted - call",
        "deleted - contact",
        "record status",
        "deleted state",
        "record state",
    ],
}
_TIME = {
    "ts": [
        "timestamp",
        "date/time",
        "time",
        "date",
        "timestamp: date/time",
        "start time",
        "date & time",
        "date and time",
        "datetime",
        "time stamp",
        "message timestamp",
        "message date/time",
    ],
    "ts_date": ["timestamp: date", "date (date)"],
    "ts_time": ["timestamp: time", "time (time)"],
}
TIME_FIELDS = ("ts", "ts_date", "ts_time")
_MSG = {
    **_COMMON,
    **_TIME,
    "from": ["from", "sender", "author", "from (sender)"],
    "to": ["to", "recipients", "recipient", "receiver", "receivers", "recipient(s)"],
    "body": ["body", "message", "text", "content", "message body", "body text", "message text"],
    "direction": ["direction", "message direction"],
    "type": ["type", "message type"],
    "service": ["message service"],
    "folder": ["folder"],
    "status": ["status"],
    "owner_account": ["account", "owner account"],
    "tag": ["tag", "tags", "bookmark", "bookmarked"],
    "label": ["label", "labels", "message label"],
}
FIELD_ALIASES: dict[RecordKind, dict[str, list[str]]] = {
    RecordKind.CHATS: {
        **_MSG,
        "chat_id": [
            "chat #",
            "chat id",
            "chat identifier",
            "identifier",
            "thread",
            "thread id",
            "conversation",
            "conversation id",
        ],
        "chat_name": ["name", "chat name", "description", "conversation name", "group name"],
        "participants": ["participants", "members", "chat participants"],
    },
    RecordKind.SMS: {
        **_MSG,
        "parties": ["parties", "number", "phone number", "party"],
        "participants": ["participants"],
    },
    RecordKind.CALLS: {
        **_COMMON,
        **_TIME,
        "ts_date": [*_TIME["ts_date"], "start time: date", "call date"],
        "ts_time": [*_TIME["ts_time"], "start time: time", "call time"],
        "from": ["from", "caller"],
        "to": ["to", "callee"],
        "parties": ["parties", "number", "phone number", "party"],
        "name": ["name"],
        "direction": ["direction", "call direction"],
        "type": ["type", "call type"],
        "status": ["status"],
        "duration": ["duration", "call duration", "duration (hh:mm:ss)", "duration (seconds)"],
        "video_call": ["video call", "videocall"],
    },
    RecordKind.CONTACTS: {
        **_COMMON,
        "name": ["name", "display name", "contact name", "full name"],
        "entries": ["entries", "entry"],
        "phone": ["phone", "phone number", "phone numbers", "mobile", "number", "telephone"],
        "email": ["email", "e-mail", "emails", "email address", "e-mail address"],
        "username": ["username", "user name", "user id", "identifier"],
    },
    RecordKind.ACCOUNTS: {
        **_COMMON,
        "username": ["username", "user name", "user id", "identifier", "account"],
        "name": ["name", "display name"],
        "entries": ["entries"],
    },
}
# What a table must have to be read as its kind. A sheet titled 'Chats' that holds locations has
# 'Time' and 'Name' columns, which alone would pass a two-alias test; this stops it.
CORE_FIELDS: dict[RecordKind, tuple[set[str], str]] = {
    RecordKind.CHATS: ({"body"}, "message body or attachment column"),
    RecordKind.SMS: ({"body"}, "message body or attachment column"),
    RecordKind.CALLS: ({"duration", "parties", "from", "to"}, "duration or party column"),
    RecordKind.CONTACTS: ({"entries", "phone", "email", "username"}, "number or email column"),
    RecordKind.ACCOUNTS: ({"username", "entries"}, "username or identifier column"),
}  # fmt: skip
# Fields whose merged cells (Excel) are copied down to every row of the range: they label a group
# of rows (one chat, one sender). Bodies, times, attachments, flags and durations are never copied.
FILLABLE_FIELDS = {
    "chat_id",
    "chat_name",
    "participants",
    "app",
    "from",
    "to",
    "parties",
    "owner_account",
    "name",
}
# Present in real reports, deliberately not imported, so not reported as unknown.
IGNORED_COLUMNS = {
    "#",
    "deleted - chat",
    "instant message #",
    "start time: date",
    "start time: time",
    "last activity",
    "last activity: date",
    "last activity: time",
    "number of attachments",
    "tag note",
    "carved",
    "manually decoded",
    "platform",
    "label",
    "source info",
    "source file information",
    "extraction",
    "notes",
    "read",
    "starred message",
    "priority",
    "smsc",
}
ATTACHMENT_RE = re.compile(
    r"^(?:attachments?|attached files?)(?:\s*#?\s*\d+)?(?:\s*:\s*(?:file ?name|name|file))?$"
)
# A fixed-offset qualifier after a time column's name: 'Timestamp (UTC+3)', 'Time - UTC'.
_HEADER_OFFSET_RE = re.compile(
    rf"^(?P<base>.+?)\s*(?:-\s*|\(\s*|\[\s*)(?:UTC|GMT)\s*(?P<off>{_OFF})?\s*[\)\]]?$", re.I
)
_HEADER_QUALIFIER_RE = re.compile(r"^(?P<base>.+?)\s*\((?P<q>[^()]+)\)$")

_ALL_ALIASES: dict[str, str] = {}
for _kind_map in FIELD_ALIASES.values():
    for _field, _names in _kind_map.items():
        for _n in _names:
            _ALL_ALIASES.setdefault(_n, _field)


def known_header(name: object) -> bool:
    """True when `name` is a column name Mabillon knows for some record kind."""
    n = header_norm(name)
    return n in _ALL_ALIASES or bool(ATTACHMENT_RE.match(n)) or n in IGNORED_COLUMNS


@dataclass
class HeaderMap:
    fields: dict[str, int]  # field -> column index; the first matching column wins
    attachments: list[int]
    unknown: list[str]  # header names Mabillon does not know
    # (column, field, column index) for a field already mapped; not read, but for _EVERY_COLUMN
    # and _compared
    duplicates: list[tuple[str, str, int]]
    offsets: dict[str, int]  # time field -> fixed offset stated in its header
    qualifiers: dict[str, str]  # time field -> zone named in its header, not applied
    # columns read beside the one their field is read from, for a service or kind (_EVERY_COLUMN)
    beside: set[str] = field(default_factory=set)
    # columns read beside it and compared with it, record by record (_compared)
    compared: set[int] = field(default_factory=set)
    # column index -> the field it is named beside, where not its own (_split_beside_whole)
    against: dict[int, str] = field(default_factory=dict)

    def also(self, f: str, i: int) -> str:
        """Map one more column of `f`: 'f', else 'f#2', 'f#3' ...; the name given."""
        name, n = f, 2
        while name in self.fields:
            name, n = f"{f}#{n}", n + 1
        self.fields[name] = i
        return name

    @property
    def hits(self) -> int:
        # 'type#2' is among the duplicates, and a Service column is the app's
        mapped = sum(1 for f in self.fields if "#" not in f and f != "service")
        return mapped + len(self.duplicates) + (1 if self.attachments else 0)


def _split_header(n: str, aliases: dict[str, str]) -> tuple[str, int | None, str | None]:
    """(name, fixed offset, other qualifier) for a time column written 'Timestamp (UTC+3)' or
    'Time (Device local)'. Only time columns are split: 'Body (Translated)' stays unknown."""
    if n in aliases:
        return n, None, None
    m = _HEADER_OFFSET_RE.match(n)
    if m and aliases.get(m.group("base")) in TIME_FIELDS:
        return m.group("base"), parse_offset(m.group("off")), None
    q = _HEADER_QUALIFIER_RE.match(n)
    if q and aliases.get(q.group("base")) in TIME_FIELDS:
        return q.group("base"), None, q.group("q").strip()
    return n, None, None


# Fields read from every column of theirs, for the message's service or the call's kind: a second
# one ('Message Type' beside 'Type', 'Call Direction' beside 'Direction') is mapped as 'type#2',
# 'type#3' ..., never read for anything else, so a disagreement is never stored (Row.texts).
_EVERY_COLUMN = {
    RecordKind.CHATS: ("type", "service"),
    RecordKind.SMS: ("type", "service"),
    RecordKind.CALLS: ("direction", "type", "status", "video_call"),
}

# Fields of a message or call read from every column of theirs and compared, record by record
# (docs/ingest/sides.md, "Written twice"): two values that differ are never settled by taking the
# first in silence, and of two parties each is kept. Any other field is compared with a further
# column of the same name only: its other names may hold something else (a chat's Name and
# Description).
_COMPARED_COLUMNS = {
    RecordKind.CHATS: ("direction", "folder", "status", "body", "from", "to"),
    RecordKind.SMS: ("direction", "folder", "status", "body", "from", "to", "parties"),
    RecordKind.CALLS: ("duration", "from", "to", "parties"),
}
# Names of the one time a record has. 'Start Time' (a chat's), 'Date' or 'Time' beside one of
# these may be another time or half of one, so it is listed as a column not read, not compared.
_ONE_TIME = frozenset(
    {"timestamp", "date/time", "timestamp: date/time", "date & time", "date and time", "datetime",
     "time stamp", "message timestamp", "message date/time"}
)  # fmt: skip
# The halves of that time, in columns of their own.
_ITS_HALVES = frozenset({"timestamp: date", "timestamp: time"})


# What a time column's name may say in brackets that leaves it the same time: a zone, or a date
# format. Any other ('Sent', 'Delivered', 'Read') tells one of the record's moments from another.
_ZONE_WORDS_RE = re.compile(
    r"(?:the )?(?:(?:device|phone|system|user|report|case|examiner)(?:'s)? )?"
    r"(?:local|own)?(?: ?time)?(?: ?zone)?"
    r"|device|phone|(?:[a-z.]+ ){1,3}(?:standard|daylight|summer|winter)(?: time)?"
    r"|(?:eastern|central|mountain|pacific|atlantic|alaska|hawaii|moscow)(?: time)?"
    r"|(?:africa|america|antarctica|arctic|asia|atlantic|australia|canada|etc|europe|indian|pacific|us)"
    r"/[a-z0-9_+\-/]+"
)
_ZONE_CODES = frozenset(
    "utc gmt z est edt et cst cdt ct mst mdt mt pst pdt pt akst akdt hst ast adt nst ndt wet west "
    "bst ist cet cest eet eest msk trt gst pkt ict wib hkt sgt jst kst aest aedt acst acdt awst "
    "nzst nzdt sast wat cat eat brt art clt".split()
)


def says_one_time(qualifier: str | None) -> bool:
    """Whether what a time column's name says of it leaves it the record's time: nothing, a zone or
    a date format. Written as a list of those: a word not on it may name another moment."""
    q = " ".join((qualifier or "").casefold().split())
    return not q or is_date_format(q) or q in _ZONE_CODES or _ZONE_WORDS_RE.fullmatch(q) is not None


def _compared(
    kind: RecordKind, f: str, name: str, used: str, qualifiers: tuple[str | None, ...] = ()
) -> bool:
    """Whether a further column `name` of field `f` is read and compared with the one the field
    is read from, `used`. `qualifiers`: what the two names add in brackets, for a time."""
    if kind not in _COMPARED_COLUMNS or not all(says_one_time(q) for q in qualifiers):
        return False
    if name == used or f in _COMPARED_COLUMNS[kind]:
        return True
    return f == "ts" and {name, used} <= _ONE_TIME


def map_headers(kind: RecordKind, headers: list[Cell]) -> HeaderMap:
    """Map header cells to fields by name, never by position."""
    aliases = {n: f for f, names in FIELD_ALIASES[kind].items() for n in names}
    parsed = [
        (i, str(h).strip(), *_split_header(header_norm(h), aliases))
        for i, h in enumerate(headers)
        if h is not None and str(h).strip()
    ]
    names = {p[2] for p in parsed}
    other_ts = {n for n in names if aliases.get(n) in TIME_FIELDS} - {"date", "time"}
    if {"date", "time"} <= names and not other_ts:
        # 'Date' and 'Time' in separate columns: read them together, not the date alone.
        aliases = {**aliases, "date": "ts_date", "time": "ts_time"}
    hm = HeaderMap({}, [], [], [], {}, {})
    used: dict[str, str] = {}  # field -> the name of the column it is read from
    for i, raw, n, offset, qualifier in parsed:
        if n == "service" and "service" in _EVERY_COLUMN.get(kind, ()):
            # read as the app too, below, as it always was: 'Service' may hold either
            hm.also("service", i)
            hm.beside.add(raw)
        if n in aliases:
            f = aliases[n]
            if f in hm.fields:
                hm.duplicates.append((raw, f, i))
                if f in _EVERY_COLUMN.get(kind, ()):
                    hm.also(f, i)
                    hm.beside.add(raw)
                    continue
                if not _compared(kind, f, n, used[f], (hm.qualifiers.get(f), qualifier)):
                    continue
                f = hm.also(f, i)
                hm.compared.add(i)
            else:
                hm.fields[f] = i
                used[f] = n
            if offset is not None:
                hm.offsets[f] = offset
            if qualifier is not None:
                hm.qualifiers[f] = qualifier
        elif ATTACHMENT_RE.match(n) and kind in (RecordKind.CHATS, RecordKind.SMS):
            hm.attachments.append(i)
        elif n not in IGNORED_COLUMNS:
            hm.unknown.append(raw)
    if "ts" in used and used.keys() & {"ts_date", "ts_time"}:
        _split_beside_whole(hm, used, {i: raw for i, raw, *_ in parsed})
    return hm


def _split_beside_whole(hm: HeaderMap, used: dict[str, str], raw: dict[int, str]) -> None:
    """A table with a time in one column and one in a Date or a Time column of their own. The
    halves of the record's own time ('Timestamp: Date' beside 'Timestamp') are read with it and
    compared, record by record. Any other two ('Call Date' beside 'Timestamp') may be two moments:
    one is read, the Date and Time where both are there, and the other is named as not read."""
    halves = [f for f in hm.fields if f.split("#", 1)[0] in ("ts_date", "ts_time")]
    said = {i for _raw, _f, i in hm.duplicates}
    one = used["ts"] in _ONE_TIME and all(says_one_time(q) for q in hm.qualifiers.values())
    if one and {used[f] for f in used if f in halves} <= _ITS_HALVES:
        for f in halves:
            if (i := hm.fields[f]) not in said:
                hm.duplicates.append((raw[i], f, i))
                hm.compared.add(i)
                hm.against[i] = "ts"
        return
    whole = [f for f in hm.fields if f.split("#", 1)[0] == "ts"]
    both = {"ts_date", "ts_time"} <= hm.fields.keys()
    for f in whole if both else halves:
        i = hm.fields.pop(f)
        hm.offsets.pop(f, None)
        hm.qualifiers.pop(f, None)
        hm.compared.discard(i)
        if i not in said:
            hm.duplicates.append((raw[i], f.split("#", 1)[0], i))
    for _raw, f, i in hm.duplicates:
        if f in TIME_FIELDS and f not in hm.fields:
            hm.against[i] = "ts_time" if both else "ts"


def has_core_fields(kind: RecordKind, hm: HeaderMap) -> bool:
    need, _ = CORE_FIELDS[kind]
    return bool(need & hm.fields.keys()) or (
        kind in (RecordKind.CHATS, RecordKind.SMS) and bool(hm.attachments)
    )


def classify(field_names: set[str]) -> RecordKind | None:
    """Pick a record kind from header fields when the sheet or section name did not say."""
    if "body" in field_names:
        return RecordKind.CHATS if {"chat_id", "participants"} & field_names else RecordKind.SMS
    if "duration" in field_names:
        return RecordKind.CALLS
    if {"entries", "phone", "email"} & field_names:
        return RecordKind.CONTACTS
    if "username" in field_names:
        return RecordKind.ACCOUNTS
    return None


def find_header(table: RawTable) -> tuple[RecordKind, int] | None:
    """Index into table.rows of the header row, and the record kind. A header row has at least
    two known column names and the columns its kind cannot do without."""
    for idx, (_loc, cells) in enumerate(table.rows[:HEADER_SCAN_ROWS]):
        if table.kind_hint is not None:
            kind = table.kind_hint
        else:
            names = [header_norm(c) for c in cells if c is not None and str(c).strip()]
            found = {_ALL_ALIASES[n] for n in names if n in _ALL_ALIASES}
            kind = classify(found) if len(found) >= 2 else None
            if kind is None:
                continue
        hm = map_headers(kind, cells)
        if hm.hits >= 2 and has_core_fields(kind, hm):
            return kind, idx
    return None


def header_problem(table: RawTable) -> str:
    """Plain reason a table had no usable header row, for coverage."""
    kind = table.kind_hint
    if kind is not None:
        for _loc, cells in table.rows[:HEADER_SCAN_ROWS]:
            if map_headers(kind, cells).hits >= 2:
                return f"columns do not look like {kind.value}: there is no {CORE_FIELDS[kind][1]}"
    return f"no recognised header row in the first {HEADER_SCAN_ROWS} rows"


def header_preview(table: RawTable, limit: int = 12) -> list[str]:
    """The first row with two or more text cells, trimmed, so the expert can see what the
    table held. Header-like text only; the cells are cut to 40 characters."""
    for _loc, cells in table.rows[:HEADER_SCAN_ROWS]:
        vals = [str(c).strip()[:40] for c in cells if isinstance(c, str) and c.strip()]
        if len(vals) >= 2:
            return vals[:limit]
    return []


# ---------------------------------------------------------------- cell parsing


def text(cell: Cell) -> str | None:
    """Cell as stripped text; None when empty. Not for message bodies (those stay verbatim)."""
    if cell is None:
        return None
    if isinstance(cell, bool):
        s = str(cell)
    elif isinstance(cell, float) and cell.is_integer():
        s = str(int(cell))
    elif isinstance(cell, datetime):
        s = cell.isoformat(sep=" ")
    else:
        s = str(cell)
    s = s.strip()
    return s or None


def body_text(cell: Cell) -> str:
    """Message body exactly as the cell holds it (no stripping); empty string if blank."""
    if cell is None:
        return ""
    if isinstance(cell, str):
        return cell
    return text(cell) or ""


_DELETED_YES = {"deleted", "yes", "y", "trash", "true", "1"}
_DELETED_NO = {"intact", "no", "n", "false", "0", "active"}


def parse_deleted(cell: Cell) -> bool | None:
    t = text(cell)
    if t is None:
        return None
    t = norm(t)
    if t in _DELETED_YES:
        return True
    if t in _DELETED_NO:
        return False
    return None


_MSG_IN = {"incoming", "received", "inbox", "in"}
_MSG_OUT = {"outgoing", "sent", "out"}
_STATUS_IN = {"received", "incoming"}
_STATUS_OUT = {"sent", "outgoing"}
_CALL_DIR = {
    "incoming": CallDirection.INCOMING,
    "received": CallDirection.INCOMING,
    "outgoing": CallDirection.OUTGOING,
    "dialed": CallDirection.OUTGOING,
    "dialled": CallDirection.OUTGOING,
    "missed": CallDirection.MISSED,
}


# What a record's own column says a message went by (contracts 0.10.0, MessageService), compared
# whole, with case, spaces, dashes and underscores set aside. A UFDR writes it in the message's
# Type: 'Sms', 'Mms' or 'IMessage' for a phone's own messages, 'AppMessage' for a chat app's
# (Reader 7.48, three public phones). Any other value is stored as no service, never guessed
# from the app, the sheet title or the record's shape.
_SERVICES = {
    "imessage": MessageService.IMESSAGE,
    "sms": MessageService.SMS,
    "mms": MessageService.MMS,
    "rcs": MessageService.RCS,
}
_IMESSAGE_RE = re.compile(r"(?<![a-z])i[\s_\-]*message")
_SERVICES_ONLY_RE = re.compile(r"i[\s_\-]*message|sms|mms|rcs|and|[\s_\-/\\,;&+|()]")
_APP_ID_RE = re.compile(r"[a-z][\w\-]*(?:\.[\w\-]+)+", re.I)
SERVICE_FIELDS = ("service", "type")
# "kind": every Direction and Type value of a UFDR or AXIOM call (`_direction_values`)
KIND_FIELDS = ("direction", "type", "kind", "status")


def read_service(value: str | None) -> MessageService | None:
    return _SERVICES.get(_squeezed(value)) if value is not None else None


def _service_values(row: Row, app: str) -> list[str]:
    """Every value of the service and type columns, but the app's own name ('Native Messages',
    'GO SMS Pro' in a Service column) unless it is made only of services ('SMS', 'SMS/MMS'), and
    any package or bundle id ('com.android.mms'): that names an app too."""
    return [
        v
        for v in row.texts(*SERVICE_FIELDS)
        if not _APP_ID_RE.fullmatch(v.strip())
        and (norm(v) != norm(app) or not _SERVICES_ONLY_RE.sub("", v.lower()))
    ]


def stated_service(row: Row, app: str) -> tuple[tuple[MessageService, str] | None, bool]:
    """(the service the record's own columns state and the value as written, else None; whether
    they disagree, which is stored as none). Every service or type column is read. One states a
    service only as its whole value; one that names another service inside other words ('SMS/MMS'
    beside 'iMessage') disagrees with it."""
    values = _service_values(row, app)
    said = [(s, v) for v in values if (s := read_service(v))]
    if not said:
        return None, False
    named = {s for s, _v in said}.union(*(_services_named(v) for v in values))
    return (said[0], False) if len(named) == 1 else (None, True)


def _services_named(value: str) -> set[MessageService]:
    """The services a value names anywhere in it ('Incoming SMS', 'SMS/MMS'). iMessage only where
    no letter runs into it: 'Emoji Message' and 'Multi Message' name none."""
    v = value.lower()
    named = {s for word, s in _SERVICES.items() if word in v and s is not MessageService.IMESSAGE}
    if _IMESSAGE_RE.search(v):
        named.add(MessageService.IMESSAGE)
    return named | ({whole} if (whole := read_service(value)) else set())


def service_unread(row: Row, app: str) -> bool:
    """Whether a message with no service stored has a value about one that Mabillon does not
    read, so its service is never lost without a word: a service named inside other words
    ('SMS/MMS', 'Incoming SMS') on any app, or, on the phone's own messaging, any service or
    type value that is no direction ('Text') nor the app's own name. A chat app's own Type is no
    service."""
    own = norm(app) in PHONE_TEXT_APPS
    return any(
        _services_named(v) or (own and _first_word(v) not in _MSG_IN | _MSG_OUT | {"outbox"})
        for v in _service_values(row, app)
    )


def _first_word(value: str) -> str:
    return norm(value).split(" ")[0] if value.strip() else ""


def _message_word(f: str, value: str) -> MessageDirection | None:
    """The direction one value of a message's Direction, Type, Folder or Status is a word for. An
    "Out Box" is an outbox, which states none."""
    if _state_words(value)[:1] == ["outbox"]:
        return None
    w = _first_word(value)
    words_in, words_out = (_STATUS_IN, _STATUS_OUT) if f == "status" else (_MSG_IN, _MSG_OUT)
    if w in words_in:
        return MessageDirection.INCOMING
    return MessageDirection.OUTGOING if w in words_out else None


def stated_message_direction(row: Row) -> tuple[MessageDirection | None, str | None]:
    """Direction from every Direction, Type, Folder and Status column, read together
    (docs/ingest/sides.md), one written twice included: columns saying both sent and received
    disagree, UNKNOWN; else the one direction they state; else None. A value that is no word for
    a direction states nothing. Returns (direction, the first value not read as a direction,
    Status aside: a status that is no direction is not listed)."""
    unmapped = None
    ins = outs = False
    for f in ("direction", "type", "folder", "status"):
        for v in row.texts(f):
            said = _message_word(f, v)
            if said is MessageDirection.INCOMING:
                ins = True
            elif said is MessageDirection.OUTGOING:
                outs = True
            elif f != "status" and not (f == "type" and read_service(v)):
                unmapped = unmapped or v  # a Type of 'SMS' is the message's service, read as such
    if ins and outs:
        return MessageDirection.UNKNOWN, None
    if ins or outs:
        return (MessageDirection.INCOMING if ins else MessageDirection.OUTGOING), None
    return None, unmapped


# What a record says about whether its sender is the phone's owner (docs/ingest/sides.md):
# "yes", "no" (marked not the owner), "other" (not marked, while the record or its chat marks
# another identifier as the owner's: an inference, so it only makes a stated Sent disagree, row
# M4, and never sets a direction; Claude review on #325), "both" (marked both ways) or None
# (nothing said). A UFDR row states it (`sender_owner`); in
# an Excel or AXIOM row only an owner mark on the sender says "yes".
SENDER_OWNER = ("yes", "no", "other", "both")


def sender_owner(row: Row, app: str | None = None) -> str | None:
    said = row.text("sender_owner")
    if said in SENDER_OWNER:
        return said
    app = app or row.text("app") or "unknown"
    senders = row.parties("from")
    if not senders:
        return None
    s = senders[0]
    # the sender's own mark, or the owner's mark on the chat member that is the sender (as a
    # UFDR's members are read; Claude review on #325)
    members = [p for p in row.parties("participants") if p.owner and p.identifier is not None]
    # the mark counts in any From column that names this same sender
    if any(p.owner and _one_party(p, s, app) for p in senders) or (
        s.identifier is not None and any(same_party(p, s, app) for p in members)
    ):
        return "yes"
    return None


# What a tool writes as the sender of a notice the app itself put in a chat ("You called.",
# "X created the group"): Cellebrite writes "System Message" or "System message", and GroupMe's
# own account is "system".
_NOTICE_SENDERS = frozenset({"system message", "system"})
# an Excel or AXIOM party cell holds the identifier and the name in a row, here the same words
_NOTICE_CELLS = _NOTICE_SENDERS | {f"{s} {s}" for s in _NOTICE_SENDERS}


def app_notice(senders: list[Party]) -> bool:
    """The record's sender is the app, not a person: by its identifier, or by its name when it
    has none (a person may take the name "System"; an account named by another id is that
    account's)."""
    if not senders:
        return False
    s = senders[0]
    if s.identifier is not None:
        return " ".join(s.identifier.split()).casefold() in _NOTICE_SENDERS
    return s.name is not None and " ".join(s.name.split()).casefold() in _NOTICE_CELLS


# Every word a Direction, Folder or Status may be made of beside a message shown as sent or
# received (docs/ingest/sides.md, row MU). A closed list: a value with any other word in it
# ("Unsent", "Sent (failed)", "Pending", a word of another language) does not show that the
# message was sent. A read state ("Read", "Unread") says nothing of the sending, and "Unknown" and
# "Default" are the tool's words for a state it does not state.
_KNOWN_STATES = frozenset(
    {
        "sent", "outgoing", "out", "delivered", "received", "incoming", "inbox", "in", "read",
        "unread", "seen", "unseen", "viewed", "opened", "played", "unknown", "default", "none",
        # what may stand beside them ("Sent Items", "Delivered to recipient", "Read by all")
        "message", "messages", "item", "items", "sms", "mms", "rcs", "i", "imessage", "text",
        "texts", "mail", "folder", "and", "by", "to", "from", "all", "recipient",
        "recipients", "device", "phone",
    }
)  # fmt: skip
# A message that is one of these never left the phone, whatever else its record says
_DRAFT_WORDS = frozenset({"draft", "drafts", "unsent", "outbox"})
# Words that say so in a Type, which may also name a kind of message ("SMS", "AppMessage"), so no
# other word there is read as a state
_UNSENT_TYPES = _DRAFT_WORDS | {
    "failed", "failure", "pending", "queued", "sending", "unsendable", "undelivered", "scheduled",
}  # fmt: skip
# Two words that are one, however a tool parts them ("OutBox", "Out Box", "un-sent"). "Box" is no
# word of the list alone: beside "out" it is a folder of what has not been sent
_ONE_WORD = {
    ("out", "box"): "outbox", ("in", "box"): "inbox", ("sent", "box"): "sent",
    ("un", "sent"): "unsent",
}  # fmt: skip
_CAMEL_RE = re.compile(r"(?<=[a-z])(?=[A-Z])")
_LETTERS_RE = re.compile(r"[^\W\d_]+")


def _state_words(value: str) -> list[str]:
    words: list[str] = []
    for w in (w.casefold() for w in _LETTERS_RE.findall(_CAMEL_RE.sub(" ", value))):
        if words and (one := _ONE_WORD.get((words[-1], w))):
            words[-1] = one
        else:
            words.append(w)
    return words


def says_unsent(value: str) -> bool:
    """Whether a value says, by a word of a closed list, that a message was not sent. All that is
    read of a Type, which may also name a kind of message."""
    words = {*_state_words(value)}
    return bool(
        _UNSENT_TYPES & words or ({"not", "never"} & words and {"sent", "delivered"} & words)
    )


def _says_draft(value: str) -> bool:
    words = _state_words(value)
    return bool(_DRAFT_WORDS & {*words}) or (
        "sent" in words and any(w in ("not", "never") for w in words)
    )


def _state_known(value: str) -> bool:
    """Whether a Direction, Folder or Status is made only of `_KNOWN_STATES`; one with no letter
    or digit ("-") states nothing."""
    if not any(ch.isalnum() for ch in value) or _squeezed(value) in ("na", "n/a"):
        return True
    words = _state_words(value)
    return bool(words) and all(w in _KNOWN_STATES for w in words)


def unread_states(row: Row) -> tuple[list[list[str]], bool]:
    """(each [column, value] of a message that does not fit one sent or received, whether one says
    it never left the phone)."""
    odd = [
        [f.capitalize(), v]
        for f in ("direction", "folder", "status")
        for v in row.texts(f)
        if not _state_known(v)
    ]
    # a UFDR's Type comes as `service`: it states no direction (docs/ingest/ufdr.md)
    odd += [["Type", v] for f in ("type", "service") for v in row.texts(f) if says_unsent(v)]
    return odd, any(_says_draft(v) for _f, v in odd)


def plain_state(value: str) -> str | None:
    """A state as the coverage record may hold it, which every bundle carries whole: None for one
    that may name a person (an address, a number of four digits or more) or is no short state."""
    named = "@" in value or sum(ch.isdigit() for ch in value) > 3 or len(value) > 60
    return None if named else value


_WAYS_DISAGREE = "direction_columns_disagree"


def _both_ways(row: Row) -> list[list[str]]:
    """Each [column, value] that states a direction, of a message whose columns say both sent and
    received (row M1): which of them holds is not known, so nor is whether it went out."""
    return [
        [f.capitalize(), v]
        for f in ("direction", "type", "folder", "status")
        for v in row.texts(f)
        if _message_word(f, v)
    ]


def not_shown_as_sent(
    row: Row, direction: MessageDirection | None, owner_said: str | None, to_owner: bool
) -> list[list[str]]:
    """Row MU of docs/ingest/sides.md: what a message's own columns say that does not show it was
    sent, else []. A message the record shows as received (its columns say so, or its sender is
    marked not the owner's or its receiver the owner's) is held only when it is a draft."""
    states, draft = unread_states(row)
    received = direction is MessageDirection.INCOMING or (
        direction is None and owner_said != "yes" and (owner_said in ("no", "other") or to_owner)
    )
    return states if draft or not received else []


def status_only(row: Row) -> bool:
    """True when only the Status column states the message's direction (docs/ingest/sides.md:
    on the public packages Status Sent was written on 32 received messages, so a Status alone
    sets no direction; it counts only beside an owner mark that says the same)."""
    if not row.texts("status") or stated_message_direction(row)[0] is None:
        return False
    return not any(_message_word(f, v) for f in ("direction", "type", "folder")
                   for v in row.texts(f))  # fmt: skip


def _sender_among_receivers(row: Row, app: str) -> bool:
    """Whether any From names an identifier the To names too (a name may stand in the first)."""
    senders = [s for s in row.parties("from") if s.identifier is not None]
    return any(same_party(p, s, app) for p in row.parties("to") if p.identifier for s in senders)


_SIDES_TWICE = "sides_written_twice"


def plain_name(name: str | None) -> str | None:
    """A name as two written on one side of a record are compared: capitals and spaces aside."""
    return None if name is None else " ".join(name.split()).casefold()


def _two_people(a: Party, b: Party, app: str) -> bool:
    """Whether two parties written on one side are not shown to be one: two identifiers
    (party_key), or, in two fields, two names, or a name beside an identifier that does not carry
    that name, or that alone carries the phone owner's mark. A line of one cell that holds no
    identifier may be the rest of the name above it, and so may a word after a comma
    ("Acme, v2")."""
    if _one_cell(a, b) and b.maybe_name:
        return False
    if a.identifier is not None and b.identifier is not None:
        return not same_party(a, b, app)
    if _one_cell(a, b):
        return False
    if _one_number(a, b, app):
        return False
    if plain_name(a.name) != plain_name(b.name):
        return True
    return (a.identifier is None) != (b.identifier is None) and a.owner != b.owner


def _one_number(a: Party, b: Party, app: str) -> bool:
    """Whether two cells write one phone number, of which one is read as a name because it holds a
    space: "(919) 555-0100" beside "+19195550100"."""
    if a.cell is None or b.cell is None:  # a UFDR states which of the two a value is
        return False
    if a.identifier is not None and b.identifier is not None:
        return False  # two identifiers are compared as `same_party` does
    (x, m), (y, n) = (
        (p.identifier, p.name) if p.identifier is not None else _number_led(p.name) for p in (a, b)
    )
    if not (_PHONE_RE.fullmatch(x.strip()) and _PHONE_RE.fullmatch(y.strip())):
        return False
    if m and n and m not in (x, y) and n not in (x, y) and plain_name(m) != plain_name(n):
        return False  # "+19195550100 Sam" beside "(919) 555-0100 Bea"
    return party_key(x, "sms") == party_key(y, "sms")


def _number_led(name: str | None) -> tuple[str, str | None]:
    """The spaced phone number a cell read whole as a name starts with, and the name after it:
    "(919) 555-0100 Sam"."""
    got = re.match(r"(\+?[\d\s().\-]{6,}\d)\s+([^\d\s].*)", name or "")
    return (got[1], got[2]) if got else (name or "", None)


def identified_first(side: list[Party]) -> list[Party]:
    """The senders or callers of a record, the one it stores first: the first written, but where
    that is a name alone and another field gives the name with an identifier, that one."""
    if side and side[0].identifier is None:
        for p in side[1:]:
            same = plain_name(p.name) == plain_name(side[0].name)
            if p.identifier is not None and same and not _one_cell(p, side[0]):
                return [p, *(x for x in side if x is not p)]
    return side


def unsurely(side: list[Party], others: Sequence[Party] = ()) -> bool:
    """Whether only a further field names a side, and anyone on it, or among the `others` who may be
    on it, by a name alone with no owner's mark (`Callee` "Sam" beside a blank `To`). Whose name it
    is is not known, the phone owner's perhaps, so the side stays as empty as the first field
    leaves it: the checks then hold the record open. Its parties are recorded and the record is
    listed."""
    return any(
        p.identifier is None
        and not p.owner
        and not any(q.identifier is not None and plain_name(q.name) == plain_name(p.name)
                    and not _one_cell(p, q) for q in side)
        for p in (*side, *others)
    ) and bool(side) and all(p.further for p in side)  # fmt: skip


def _one_cell(a: Party, b: Party) -> bool:
    """Whether two parties are lines of one text cell, of which the second may be the rest of the
    first: not where each line states its own role."""
    return a.cell is not None and a.cell is b.cell and None in (a.role, b.role)


def _one_party(a: Party, b: Party, app: str) -> bool:
    """`same_party`, two names alone compared as `plain_name` does."""
    if a.identifier is None and b.identifier is None:
        return plain_name(a.name) == plain_name(b.name) or _one_number(a, b, app)
    return same_party(a, b, app) or _one_number(a, b, app)


def sides_written_twice(row: Row, senders: list[Party], app: str) -> bool:
    """Row M1' of docs/ingest/sides.md: the record writes two senders (or callers) that are not
    one, or one party's identifier, role or owner mark twice with two values (`sides_twice`, as a
    UFDR says it): which one is right is not known, so no side is stored."""
    return row.text("sides_twice") is not None or two_people(senders, app)


def two_people(parties: list[Party], app: str) -> bool:
    """Whether any two parties written on one side cannot be one."""
    return any(_two_people(a, b, app) for a, b in combinations(parties, 2))


def thread_parties(senders: list[Party], to: list[Party], app: str) -> list[Party]:
    """The parties a message with no chat id is grouped by: a receiver written twice counts
    once, and so does the sender, by the first of its fields (a name in one and an identifier in
    another may be one sender, whom a reply names once). The lines of one cell all count, as in
    the To cell of a reply."""
    if not (two_people([p for p in senders if p.identifier is not None], app)
            or two_people([p for p in senders if p.name is not None], app)):  # fmt: skip
        senders = [p for p in senders if p is senders[0] or _one_cell(p, senders[0])]
    return _once(senders, app) + _once(to, app)


def _once(parties: list[Party], app: str) -> list[Party]:
    kept: list[Party] = []
    for p in parties:
        if not any(_one_party(p, k, app) for k in kept):
            kept.append(p)
    return kept


def _in_full(side: list[Party], app: str) -> Party:
    """A call's caller or callee: the first party of the side, with the name and the phone
    owner's mark that any further writing of the same party gives."""
    again = [p for p in side if _one_party(p, side[0], app)]
    owner = any(p.owner for p in again)
    # a number read as a name is the account's number again, not its name
    names = (
        p.name
        for p in again
        if p is side[0] or p.identifier is not None or not _one_number(p, side[0], app)
    )
    name = next((x for x in names if x is not None), None)
    return replace(side[0], name=name, owner=owner)


def marked_both_ways(side: list[Party], app: str) -> bool:
    """Whether one party, written twice on a side, is marked the phone owner's in one writing and
    not the owner's in the other."""
    return any(
        ((a.owner and b.not_owner) or (b.owner and a.not_owner)) and _one_party(a, b, app)
        for a, b in combinations(side, 2)
    )


def _others_left_out(parties: list[Party], app: str) -> bool:
    """Whether a side names anyone beside its first party, not only that party again: a name
    in one field may be that of the identifier in another (`_two_people`)."""
    return any(
        not _one_party(parties[0], p, app)
        and (_one_cell(parties[0], p) or _two_people(parties[0], p, app))
        for p in parties[1:]
    )


def written_twice(row: Row, app: str, senders: list[Party], direction: bool = True) -> bool:
    """Whether another field Mabillon reads is written twice in the record with two values, the
    first kept: the record is listed (docs/ingest/sides.md, "Written twice"). `direction`: whether
    its direction columns count (not a call's, which the call table reads in full, nor those of a
    message already listed because they disagree)."""
    if row.text("written_twice") is not None:  # as a UFDR and an AXIOM hit say it
        return True
    for f in ("direction", "folder", "status") if direction else ():
        if len({_message_word(f, v) or _squeezed(v) for v in row.texts(f)}) > 1:
            return True
    if any(
        not _one_party(senders[0], p, app)
        and (p.identifier is not None or plain_name(p.name) != plain_name(senders[0].name))
        for p in senders[1:]
    ):
        return True
    bases = {f.split("#", 1)[0] for f in row.fields if "#" in f} - _READ_IN_FULL
    return any(len({row.compared(v) for v in row.texts(f)}) > 1 for f in bases)


# fields whose further values are read by a rule of their own, or above
_READ_IN_FULL = frozenset(
    {"direction", "folder", "status", "type", "service", "kind", "video_call", "body", "from",
     "duration", *TIME_FIELDS}
)  # fmt: skip


def message_sides_disagree(
    row: Row, app: str | None = None, account_known: bool = False
) -> str | None:
    """Why a message's statements about its sides and direction disagree, or None
    (docs/ingest/sides.md, the message table). When they disagree the message is stored with
    direction unknown and neither its sender nor its receivers: no side is guessed. A sender
    marked not the owner's disagrees with a stated Sent only where the owner is known for the
    app (a party of the record or its chat marked true, or a UserAccount: `account_known`), as
    in M12: a tool may mark every party it has not identified false (Claude review, #325)."""
    stated, _ = stated_message_direction(row)
    if stated is MessageDirection.UNKNOWN:
        return _WAYS_DISAGREE
    of = app or row.text("app") or "unknown"
    if sides_written_twice(row, row.parties("from"), of):
        return _SIDES_TWICE
    owner = sender_owner(row, app)
    if owner == "both":
        return "owner_marks_disagree"
    if _sender_among_receivers(row, app or row.text("app") or "unknown"):
        return "sender_also_receiver"
    to_owner = row.marked_owner("to")
    named = account_known or row.text("owner_named") == "yes"
    if stated is MessageDirection.OUTGOING and (
        (owner == "no" and named) or owner == "other" or (to_owner and owner != "yes")
    ):
        return "direction_disagrees_with_owner_marks"
    if stated is MessageDirection.INCOMING and owner == "yes" and not to_owner:
        return "direction_disagrees_with_owner_marks"
    return None


# A call's status or type saying it came in but was never answered: missed, declined on the
# phone, or never connected. Cellebrite writes these beside Direction 'Incoming' (UFDR 7.48:
# Status 'Missed', 'Rejected', 'NotEstablishedUnknownReason'), so the direction alone reads
# them as answered incoming calls. Compared on the value with spaces, dashes and underscores
# removed, so 'Not Established' and 'NotEstablishedUnknownReason' both match by prefix.
_NOT_ANSWERED = (
    "missed",
    "rejected",
    "declined",
    "notestablished",
    "unanswered",
    "notanswered",
    "noanswer",
)


# An incoming call the phone never put through to its owner: blocked, sent to voicemail or
# answered on another device. LEAPP imports these with direction unknown (core/ingest/leapp.py),
# and so does this mapper: the value is listed as unmapped.
_NOT_PUT_THROUGH = ("blocked", "voicemail", "answeredelsewhere", "answeredexternally")


# What an Incoming call's other columns may say for it to stay an incoming call: the same
# direction again, or a status that it connected (UFDR 7.48 writes 'Established'); a status of
# "Unknown" says nothing (`_says_nothing`). Any other value (Cancelled, Busy, Failed, Hung up, an
# Outgoing type...) leaves the call's direction UNKNOWN and listed as unread: an allow-list, so a
# status Mabillon does not know never reads as a connected call (Grok review on #297). Compared
# with spaces, dashes and underscores removed.
_CONNECTED = frozenset({"incoming", "received", "established", "answered", "connected", "accepted"})
# A status saying the call connected, matched by prefix ('Established (Wi-Fi)', 'Answered on
# this device'), never one in _NOT_PUT_THROUGH ('Answered elsewhere'): beside a Missed column it
# means the columns disagree (Claude review on #318).
_CONNECTED_STATUS = ("established", "answered", "connected", "accepted")


def _says_connected(value: str) -> bool:
    v = _squeezed(value)
    return v.startswith(_CONNECTED_STATUS) and not v.startswith(_NOT_PUT_THROUGH)


# A call's kind, not its direction, as some exports write it in the Type column ('Voice',
# 'Video', 'FaceTime Audio'): skipped when the direction is read, so it neither states nor
# contradicts one (overseer on #297: clearing the direction for it would leave most calls of
# such an export with none). Compared whole, with spaces, dashes and underscores removed, so
# 'Wi-Fi Call Missed' is not a kind. The ones that say voice or video are stored as the call's
# kind (`stated_call_kind`).
_CALL_KINDS = frozenset(
    {
        "voice", "video", "audio", "voicecall", "videocall", "audiocall", "facetime",
        "facetimeaudio", "facetimevideo", "cellular", "voip", "wificall", "vowifi", "volte",
    }
)  # fmt: skip
# What a Direction or Type may name beside those: the network, the device or the sort of call.
# None says which way a call went or how it ended, so each is skipped in whichever column it
# stands. A list of what is known to say nothing: any other word ('Cancelled', 'Busy') is read,
# and leaves an incoming call's direction UNKNOWN (duet review of #394).
_CALL_LABELS = frozenset(
    {
        "phone", "phonecall", "telephone", "telephonecall", "telephony", "cell", "cellphone",
        "cellularcall", "cellularvoice", "cellularvoicecall", "mobile", "mobilecall", "gsm",
        "voipcall", "voltecall", "wifi", "internetcall", "facetimecall", "thirdparty",
        "thirdpartyapp", "call", "groupcall", "conference", "conferencecall",
    }
)  # fmt: skip


# What a column's word says a call was (contracts 0.10.0, CallKind). 'FaceTime', 'Cellular',
# 'VoIP' and the like name a service or a network, which carries both, so they say none.
_CALL_KIND_WORDS = {
    "voice": CallKind.VOICE,
    "voicecall": CallKind.VOICE,
    "audio": CallKind.VOICE,
    "audiocall": CallKind.VOICE,
    "facetimeaudio": CallKind.VOICE,
    "video": CallKind.VIDEO,
    "videocall": CallKind.VIDEO,
    "facetimevideo": CallKind.VIDEO,
}
_VIDEO_CALL_VALUES = {
    "true": CallKind.VIDEO,
    "yes": CallKind.VIDEO,
    "false": CallKind.VOICE,
    "no": CallKind.VOICE,
}
# The app a UFDR gives a call it could not tie to one. It writes VideoCall False on every one of
# them (34 of 34 on the public iOS 15 phone, beside app records stating no kind), so there a
# False says nothing about the call; LEAPP gives its 'Third-Party App' rows no kind either.
_NO_APP_NAMED = "unspecified app call"


def _squeezed(value: str) -> str:
    return re.sub(r"[\s_\-]+", "", value.lower())


def stated_call_kind(row: Row, app: str) -> tuple[tuple[CallKind, str] | None, bool]:
    """(the call's kind its own columns state and the value as written, else None; whether they
    disagree, which is stored as none). Every Direction, Type, Call Type, Status and Video Call
    column is read. One states a kind only as its whole value; one that names another kind
    inside other words ('Missed Video Call', 'Visual Voicemail') disagrees with it.
    - Voicemail: a value of 'Voicemail' with every other one blank, 'Unknown' or a call-kind
      word, as an Android call log's voicemail row reads. Beside a direction, or a word saying
      how the call ended ('Rejected', 'Answered'), it may be a call that was sent to voicemail
      (`not_put_through`), so no kind is stored; one stating voice too disagrees.
    - Voice or video: a word for one (`_CALL_KIND_WORDS`), or a Video Call of yes or no."""
    columns, video = row.texts(*KIND_FIELDS), row.texts("video_call")
    said = [(k, v) for v in columns if (k := _CALL_KIND_WORDS.get(_squeezed(v)))]
    said += [
        (k, v)
        for v in video
        if (k := _VIDEO_CALL_VALUES.get(_squeezed(v)))
        and not (k is CallKind.VOICE and norm(app) == _NO_APP_NAMED)
    ]
    mail = [v for v in columns if _squeezed(v) == "voicemail"]
    if not said and not mail:
        return None, False
    named = {k for k, _v in said}.union(*(_kinds_named(v) for v in (*columns, *video)))
    if mail:
        if CallKind.VIDEO in named:
            return None, True
        if any(_squeezed(v) not in _CALL_KINDS | {"voicemail", "unknown"} for v in columns):
            return None, bool(said)
        return (CallKind.VOICEMAIL, mail[0]), False
    return (said[0], False) if len(named) == 1 else (None, True)


def _kinds_named(value: str) -> set[CallKind]:
    """The kinds a value names anywhere in it ('Incoming Video', 'Voicemail (new)')."""
    v = _squeezed(value)
    words = {"voice": CallKind.VOICE, "audio": CallKind.VOICE, "video": CallKind.VIDEO}
    out = {k for word, k in words.items() if word in v.replace("voicemail", "")}
    return out | ({CallKind.VOICEMAIL} if "voicemail" in v else set())


def call_kind_unread(row: Row) -> bool:
    """Whether a call with no kind stored holds a value about one that Mabillon does not read: a
    Video Call that is not yes or no, or a kind named inside other words."""
    return any(_squeezed(v) not in _VIDEO_CALL_VALUES for v in row.texts("video_call")) or any(
        _kinds_named(v) and _squeezed(v) not in _CALL_KIND_WORDS and _squeezed(v) != "voicemail"
        for v in row.texts(*KIND_FIELDS)
    )


def _says_nothing(field: str, value: str) -> bool:
    """A Status of "Unknown", whole: the tool did not know how the call went, which says no more
    than a blank Status (overseer, 2026-12-25). Only the Status: a Direction or Type of "Unknown"
    is read as before. In a Direction or Type, a label that names no direction (`_CALL_LABELS`)."""
    v = _squeezed(value)
    return v == "unknown" if field == "status" else v in _CALL_LABELS


def _not_answered(value: str) -> bool:
    return _squeezed(value).startswith(_NOT_ANSWERED)


def _direction_values(row: Row) -> list[str]:
    """What a call's columns say about its direction: every Direction, Type and Status, a further
    one included ('Call Type' beside 'Type', a field written twice; `kind` holds a UFDR's and
    AXIOM's), so no column hides what another one says and their order says nothing (reviews of
    #394). A call kind, a label ('Phone', 'Cellular call') and a Status of "Unknown" are skipped
    (`_CALL_KINDS`, `_says_nothing`)."""
    said = [(f, text(row.cell(f))) for f in ("direction", "type")]
    said += [("status", v) for v in row.texts("status")]
    said += [("type", v) for v in row.texts("direction", "type", "kind")]
    return [
        v
        for f, v in said
        if v is not None and _squeezed(v) not in _CALL_KINDS and not _says_nothing(f, v)
    ]


def not_put_through(row: Row) -> bool:
    """An Incoming call whose other columns say blocked, voicemail or answered elsewhere."""
    values = _direction_values(row)
    return any(_CALL_DIR.get(_first_word(v)) is CallDirection.INCOMING for v in values) and any(
        _squeezed(v).startswith(_NOT_PUT_THROUGH) for v in values
    )


def stated_call_direction(row: Row) -> tuple[CallDirection | None, str | None]:
    """A call's direction from every Direction, Type and Status column (`_direction_values`), read
    together so the result never depends on which column holds which value. A call kind such as
    Voice or Video (`_CALL_KINDS`) is skipped: it neither states nor contradicts a direction. So is
    a Status of "Unknown" (`_says_nothing`), whatever the call's length.
    - Columns saying both Outgoing and Incoming (or Received) disagree: UNKNOWN.
    - Outgoing: OUTGOING whatever its status (the phone placed it; 'Missed' then means the other
      side did not answer).
    - A Missed column, or an Incoming call whose other columns say missed, declined or never
      connected, is MISSED, unless a column says it connected (`_says_connected`): then the
      columns disagree, UNKNOWN. LEAPP reads Android's types 3 and 5 the same way.
    - Incoming: blocked, sent to voicemail or answered elsewhere is UNKNOWN, as in LEAPP (counted
      apart by `not_put_through`, never as an unread value); any other column not in
      `_CONNECTED` leaves it UNKNOWN with that value returned as unread (an allow-list); else
      INCOMING.
    - Nothing stating a direction: None, the first value returned as unread (a kind included,
      so the coverage page still names it). 'Rejected' or 'Declined' alone stays unread: an
      export could use it for an outgoing call the other side declined.
    Returns (direction, an unread or disagreeing raw value)."""
    values = _direction_values(row)
    every = row.texts("direction", "type", "status", "kind")
    stated = {v: _CALL_DIR.get(_first_word(v)) for v in values}
    ins = [v for v in values if stated[v] is CallDirection.INCOMING]
    outs = [v for v in values if stated[v] is CallDirection.OUTGOING]
    if outs and ins:
        # name the value that disagrees with the first column stating a direction
        first = next(v for v in values if stated[v] is not None)
        return CallDirection.UNKNOWN, ins[0] if first in outs else outs[0]
    if outs:
        return CallDirection.OUTGOING, None
    missed = [v for v in values if stated[v] is CallDirection.MISSED or (ins and _not_answered(v))]
    if missed:
        connected = [v for v in values if _says_connected(v)]
        return (CallDirection.UNKNOWN, connected[0]) if connected else (CallDirection.MISSED, None)
    if ins:
        others = [v for v in values if stated[v] is not CallDirection.INCOMING]
        if any(_squeezed(o).startswith(_NOT_PUT_THROUGH) for o in others):
            return CallDirection.UNKNOWN, None  # read, and left unknown on purpose
        unread = [o for o in others if _squeezed(o) not in _CONNECTED]
        if unread:
            # a status this mapper does not know
            return CallDirection.UNKNOWN, unread[0]
        return CallDirection.INCOMING, None
    return None, (values or every or [None])[0]


def call_sides_disagree(
    direction: CallDirection | None,
    frm: list[Party],
    to: list[Party],
    unroled: list[Party],
    columns_disagree: bool,
    account_known: bool = False,
    twice: bool = False,
) -> str | None:
    """Why a call's statements about its sides and direction disagree, or None
    (docs/ingest/sides.md, the call table): its direction columns disagree; the phone placed it
    and it writes two callers, or it writes one party's identifier, role or mark twice (`twice`);
    the owner's mark is on both sides, or on more than one party with no role; one identifier is
    both caller and callee; or the owner's marks contradict the direction (the caller marked the
    owner's, or every callee marked not, on an incoming or missed call; the reverse on an outgoing
    one). A
    party marked not the owner's says so only where the owner is known for the call's app: a
    party of the call marked the owner's, or a UserAccount for the app (`account_known`), as
    for messages (row M12; a tool may mark every party it has not identified false)."""
    if columns_disagree:
        return "direction_columns_disagree"
    if twice:
        return _SIDES_TWICE
    from_owner = any(p.owner for p in frm)
    to_owner = any(p.owner for p in to)
    if (from_owner and to_owner) or (
        # one party written twice is one
        not frm and not to and len({p.identifier or (p.name,) for p in unroled if p.owner}) > 1
    ):
        return "owner_marks_disagree"
    if frm and to and frm[0].identifier is not None and frm[0].identifier == to[0].identifier:
        return "one_party_both_sides"  # the two the call stores; a group call may repeat others
    known = account_known or any(p.owner for p in frm + to + unroled)
    received = direction in (CallDirection.INCOMING, CallDirection.MISSED)
    if received and (from_owner or (known and to and all(p.not_owner for p in to))):
        return "direction_disagrees_with_owner_marks"
    placed = direction is CallDirection.OUTGOING
    if placed and (to_owner or (known and frm and all(p.not_owner for p in frm))):
        return "direction_disagrees_with_owner_marks"
    return None


def call_columns_disagree(row: Row) -> bool:
    """Row C1 of docs/ingest/sides.md: the call's Direction, Type and Status state two
    directions (Outgoing beside Incoming or Received), or say missed (or an Incoming call not
    answered) beside a status saying it connected. An Incoming call beside a status this mapper
    does not read ('Established (Wi-Fi)') is not C1: its sides are kept, its direction unknown
    (`incoming_calls_status_not_read`). Claude review on #325."""
    values = _direction_values(row)
    stated = {v: _CALL_DIR.get(_first_word(v)) for v in values}
    ins = any(s is CallDirection.INCOMING for s in stated.values())
    outs = any(s is CallDirection.OUTGOING for s in stated.values())
    if outs:
        return ins
    missed = any(s is CallDirection.MISSED or (ins and _not_answered(v)) for v, s in stated.items())
    return missed and any(_says_connected(v) for v in values)


def _row_duration(row: Row) -> tuple[int | None, bool, bool]:
    """A call's length, whether the record writes two that differ (then none is stored), and
    whether it writes two of which one cannot be read, or neither: the first is then kept, and
    whether they are one length is not known."""
    cells = row.every("duration")
    read = {n for c in cells if (n := parse_duration(c)) is not None}
    unread = {row.compared(str(c)) for c in cells if parse_duration(c) is None}
    if len(read) > 1:
        return None, True, False
    unsure = bool(unread) and len(read) + len(unread) > 1
    return (parse_duration(cells[0]) if cells else None), False, unsure


def direction_columns_disagree(value: str) -> bool:
    """Whether a value `stated_call_direction` returned with UNKNOWN is one it reads (a
    direction, or a status saying the call connected) that another column of the call
    contradicts, rather than one it does not read."""
    return _CALL_DIR.get(_first_word(value)) is not None or _says_connected(value)


def parse_duration(cell: Cell) -> int | None:
    if isinstance(cell, int | float) and not isinstance(cell, bool):
        return int(cell)
    t = text(cell)
    if t is None:
        return None
    if re.fullmatch(r"\d+", t):
        return int(t)
    m = re.fullmatch(r"(?:(\d+):)?(\d{1,2}):(\d{2})", t)
    if m:
        h, mi, s = m.groups()
        return int(h or 0) * 3600 + int(mi) * 60 + int(s)
    return None


# ---------------------------------------------------------------- parties


_IDENT_RE = re.compile(r"\+?\d[\d\-().]{3,}|[^@\s]+@[^@\s]+|@\w[\w.]*|\d{5,}")
# Parties are separated by new lines, ';', or ', ' when the next party starts with an identifier
# (a name like 'Smith, John' is not split).
_PARTY_SPLIT_RE = re.compile(
    r"[\n;]+|,\s*(?=\+?\d|[^\s,]+@|@"
    # a word with a dot, a digit or '_' in it, but no initials or short form that ends the name
    # ('Acme, Inc.'; 'Bob, Dr. Smith' are two)
    r"|(?!(?:[^\W\d_]+\.)+\s*(?:\(owner\)\s*)?(?:$|[\n;,]))[A-Za-z0-9][\w]*[._\d][\w.]*(?:\s|$))"
)
# A lone token with no display name, such as an Instagram username 'm.reyes.auto'.
_BARE_HANDLE_RE = re.compile(r"(?=[\w.]*[._\d])[A-Za-z0-9][\w.]*")
_ROLE_RE = re.compile(r"^(from|to)\s*:\s*", re.I)
_OWNER_RE = re.compile(r"\s*\(owner\)\s*$", re.I)


@dataclass(frozen=True)
class Party:
    identifier: str | None  # None when the report showed only a name
    name: str | None
    owner: bool
    role: str | None  # 'from' / 'to' when a Parties cell prefixed it
    # marked as not the phone's owner (UFDR IsPhoneOwner false); False when not said
    not_owner: bool = False
    # the text cell it is a line of: two parties of one cell are not a field written twice
    cell: object = field(default=None, compare=False, repr=False)
    # a lone word after a comma in a cell that has just given a name: an account, or more of it
    maybe_name: bool = field(default=False, compare=False, repr=False)
    # named only by a further field of its side, not by the one a record has always been read by
    further: bool = field(default=False, compare=False, repr=False)


def _starts_party(line: str) -> bool:
    tok = _ROLE_RE.sub("", line).partition(" ")[0]
    return bool(_ROLE_RE.match(line)) or bool(_IDENT_RE.fullmatch(tok))


def parse_parties(cell: Cell, reflowed: bool = False) -> list[Party]:
    """Parties in a From/To/Participants/Parties cell. With `reflowed` (PDF), a line that does
    not start with an identifier continues the previous line instead of starting a new party."""
    t = text(cell)
    if t is None:
        return []
    if reflowed:
        lines: list[str] = []
        for line in (ln.strip() for ln in t.splitlines()):
            if lines and line and not _starts_party(line):
                lines[-1] = f"{lines[-1]} {line}"
            elif line:
                lines.append(line)
        t = "\n".join(lines)
    out: list[Party] = []
    whole = object()
    ends = [0, *(m.end() for m in _PARTY_SPLIT_RE.finditer(t))]
    for start, piece in zip(ends, _PARTY_SPLIT_RE.split(t), strict=True):
        p = piece.strip()
        if not p:
            continue
        role = None
        m = _ROLE_RE.match(p)
        if m:
            role = m.group(1).lower()
            p = p[m.end() :]
        owner = bool(_OWNER_RE.search(p))
        p = _OWNER_RE.sub("", p).strip()
        if not p:
            continue
        tok, _, rest = p.partition(" ")
        if _IDENT_RE.fullmatch(tok):
            out.append(Party(tok, rest.strip() or None, owner, role, cell=whole))
        elif not rest and _BARE_HANDLE_RE.fullmatch(tok):
            after_name = t[:start].rstrip().endswith(",") and out[-1:] and out[-1].name is not None
            out.append(Party(tok, None, owner, role, cell=whole, maybe_name=bool(after_name)))
        else:
            out.append(Party(None, p, owner, role, cell=whole))
    return out


def _names_rejoined(cells: list[list[Party]]) -> list[Party]:
    """The parties of every column of one side. A cell that breaks one name over its lines, where
    another column writes the name whole ("Maria", "Reyes" beside "Maria Reyes"), names that one
    party. Lines that no other column joins stay apart."""

    def one(i: int, ps: list[Party]) -> list[Party]:
        names = [p.name for p in ps]
        if len(ps) < 2 or None in names or any(p.identifier is not None for p in ps[1:]):
            return ps
        whole = " ".join(str(n) for n in names)
        others = (p for j, c in enumerate(cells) if j != i for p in c)
        if not any(plain_name(p.name) == plain_name(whole) for p in others):
            return ps
        return [replace(ps[0], name=whole, owner=any(p.owner for p in ps))]

    return [p for i, ps in enumerate(cells) for p in one(i, ps)]


# ---------------------------------------------------------------- times


_TS_RE = re.compile(
    rf"""^\s*
    (?P<a>\d{{1,4}})[/.\-](?P<b>\d{{1,2}})[/.\-](?P<c>\d{{1,4}})
    (?:[\sT,]+(?P<H>\d{{1,2}}):(?P<M>\d{{2}})(?::(?P<S>\d{{2}})(?:[.,](?P<f>\d{{1,6}}))?)?
       \s*(?P<ampm>[AaPp]\.?[Mm]\.?)?)?
    \s*(?:[\(\[]?\s*(?:(?P<utc>UTC|GMT|Z)\s*(?P<off>{_OFF})?|(?P<bare>[+-]\d{{2}}:?\d{{2}}))\s*[\)\]]?)?
    \s*$""",
    re.X | re.I,
)
_FIXED_TZ_RE = re.compile(rf"^[\(\[]?\s*(?:UTC|GMT)\s*(?P<off>{_OFF})?\s*[\)\]]?$", re.I)
# A value that parses as a date and time but ends in a zone name or abbreviation ('EST',
# '(Eastern Standard Time)', 'Europe/Moscow'). Named zones are never applied: their offset depends
# on daylight saving and on what the tool meant by the name.
_NAMED_ZONE_RE = re.compile(
    r"^(?P<dt>.*?\d)\s*[\(\[]?\s*(?P<zone>[A-Za-z][A-Za-z_/ ]{1,40})[\)\]]?\s*$"
)
_WEEKDAY_RE = re.compile(r"^\s*(?:mon|tue|wed|thu|fri|sat|sun)[a-z]*\.?,?\s+", re.I)
_MONTHS = {
    m: i
    for i, names in enumerate(
        [
            ("jan", "january"), ("feb", "february"), ("mar", "march"), ("apr", "april"),
            ("may",), ("jun", "june"), ("jul", "july"), ("aug", "august"),
            ("sep", "sept", "september"), ("oct", "october"), ("nov", "november"),
            ("dec", "december"),
        ],
        start=1,
    )
    for m in names
}  # fmt: skip
# '05-Mar-2026 21:31', '5 March 2026 21:31' and 'Mar 5, 2026 9:31 PM'. English month names only.
_DMONY_RE = re.compile(
    r"^\s*(?P<d>\d{1,2})[\s\-/.]+(?P<mon>[A-Za-z]{3,9})\.?[\s\-/.,]+(?P<y>\d{4})(?P<rest>(?:[\sT,].*)?)$"
)
_MONDY_RE = re.compile(
    r"^\s*(?P<mon>[A-Za-z]{3,9})\.?\s+(?P<d>\d{1,2})(?:st|nd|rd|th)?,?\s+(?P<y>\d{4})(?P<rest>(?:[\sT,].*)?)$"
)


class TimeProblem(StrEnum):
    """Why a time value got no UTC instant. Each is counted in coverage; none is guessed."""

    UNPARSED = "unparsed"  # not a date and time Mabillon recognises
    DATE_ONLY = "date_only"  # a date with no time is not a point in time
    TWO_DIGIT_YEAR = "two_digit_year"
    AMBIGUOUS_DAY_MONTH = "ambiguous_day_month"  # 3/4/2026 with no row deciding the order
    NAMED_ZONE = "named_zone"  # 'EST', '(Eastern Standard Time)': not applied
    NUMERIC = "numeric"  # a bare number (an Excel serial date shown as a number)
    NO_OFFSET = "no_offset"  # a valid local time with no offset anywhere in the report
    # A 'Date' column whose date differs from the full date and time in the 'Time' column
    DATE_COLUMN_DISAGREES = "date_column_disagrees"
    WRITTEN_TWICE = "written_twice"  # the record writes two times that differ


def parse_offset(off: str | None) -> int:
    """'+5' -> 300, '-05:00' -> -300, '+0530' -> 330, None -> 0."""
    if not off:
        return 0
    off = off.replace(" ", "")
    sign = -1 if off[0] == "-" else 1
    digits = off[1:].replace(":", "")
    if len(digits) <= 2:
        h, m = int(digits), 0
    else:
        h, m = int(digits[:-2]), int(digits[-2:])
    return sign * (h * 60 + m)


def fixed_report_offset(tz_raw: str | None) -> int | None:
    """A report-level time zone is used only when it is a fixed UTC offset. Named zones
    ('(UTC-05:00) Eastern Time') observe DST, so applying their standard offset could be wrong."""
    if tz_raw is None:
        return None
    m = _FIXED_TZ_RE.match(tz_raw.strip())
    return parse_offset(m.group("off")) if m else None


def _month_name_to_iso(s: str) -> str | None:
    """'05-Mar-2026 21:31' -> '2026-03-05 21:31'. None when there is no English month name."""
    for rx in (_DMONY_RE, _MONDY_RE):
        m = rx.match(s)
        if m and m.group("mon").lower() in _MONTHS:
            mo = _MONTHS[m.group("mon").lower()]
            return f"{m.group('y')}-{mo:02d}-{int(m.group('d')):02d}{m.group('rest')}"
    return None


def _canonical(s: str) -> str:
    """Strip a leading weekday and turn month names into numbers. Day and month order is then
    unambiguous (year first). The raw value is kept separately and never changed."""
    s = _WEEKDAY_RE.sub("", s)
    return _month_name_to_iso(s) or s


@dataclass
class DateOrder:
    """Day/month order, decided only from values that disambiguate (a first number above 12 is
    a day; a second number above 12 is a day). Nothing is assumed when no value decides."""

    dmy_votes: int = 0
    mdy_votes: int = 0

    def observe(self, raw: str) -> None:
        m = _TS_RE.match(_canonical(raw))
        if not m or len(m.group("a")) == 4:
            return
        a, b = int(m.group("a")), int(m.group("b"))
        if a > 12 >= b:
            self.dmy_votes += 1
        elif b > 12 >= a:
            self.mdy_votes += 1

    def merged(self, other: DateOrder) -> DateOrder:
        return DateOrder(self.dmy_votes + other.dmy_votes, self.mdy_votes + other.mdy_votes)

    @property
    def label(self) -> str:
        if self.dmy_votes and self.mdy_votes:
            return "conflict"
        if self.dmy_votes:
            return "dmy"
        if self.mdy_votes:
            return "mdy"
        return "undecided"


@dataclass
class TimeResult:
    ts: Timestamp
    offset_from_fallback: bool = False  # offset came from the column header or report settings
    problem: TimeProblem | None = None

    @property
    def unparsed(self) -> bool:
        return self.problem is not None and self.problem is not TimeProblem.NO_OFFSET


def _no_utc(raw: str | None, problem: TimeProblem | None) -> TimeResult:
    return TimeResult(Timestamp(utc=None, offset_min=None, raw=raw), problem=problem)


def _instant(aware: datetime, raw: str, from_fallback: bool = False) -> TimeResult:
    """A time with an offset, as UTC. A placeholder at the edge of the calendar ('0001-01-01
    00:00:00(UTC+3)') may have no UTC time a date can hold: it is no time, kept as written."""
    offset = int(aware.utcoffset().total_seconds() // 60)  # type: ignore[union-attr]
    try:
        utc = aware.astimezone(UTC)
    except OverflowError:
        return _no_utc(raw, TimeProblem.UNPARSED)
    ts = Timestamp(utc=utc, offset_min=offset, raw=raw)
    return TimeResult(ts, offset_from_fallback=from_fallback)


def _at_offset(naive: datetime, offset_min: int) -> datetime:
    return naive.replace(tzinfo=timezone(timedelta(minutes=offset_min)))


def parse_time(
    value: Cell, order: DateOrder, fallback_offset: int | None, raw_override: str | None = None
) -> TimeResult:
    """One time value. An offset written in the value wins; else `fallback_offset` (a fixed
    offset stated in the column header or the report settings) applies; else no UTC instant."""
    if value is None or (isinstance(value, str) and not value.strip()):
        return _no_utc(None, None)
    if isinstance(value, datetime):
        raw = raw_override or value.isoformat(sep=" ")
        if value.tzinfo is not None:
            return _instant(value, raw)
        return _with_fallback(value, fallback_offset, raw)
    if isinstance(value, int | float) and not isinstance(value, bool):
        return _no_utc(raw_override or text(value), TimeProblem.NUMERIC)
    raw = raw_override or str(value)
    s = _canonical(raw.strip())
    m = _TS_RE.match(s)
    if m:
        return _parse_match(m, raw, order, fallback_offset)
    try:
        iso = datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        return _no_utc(raw, _diagnose(s, order))
    if iso.tzinfo is not None:
        return _instant(iso, raw)
    if len(s) <= 10:
        return _no_utc(raw, TimeProblem.DATE_ONLY)
    return _with_fallback(iso, fallback_offset, raw)


def _diagnose(s: str, order: DateOrder) -> TimeProblem:
    """Why a value did not parse: a readable time with a zone name, or not a time at all."""
    if re.fullmatch(r"\d+(?:\.\d+)?", s):
        return TimeProblem.NUMERIC
    nz = _NAMED_ZONE_RE.match(s)
    if nz:
        inner = _TS_RE.match(nz.group("dt"))
        if inner and inner.group("H") is not None and not inner.group("utc"):
            if _parse_match(inner, s, order, 0).problem is None:
                return TimeProblem.NAMED_ZONE
    return TimeProblem.UNPARSED


def _with_fallback(naive: datetime, fallback_offset: int | None, raw: str) -> TimeResult:
    if fallback_offset is None:
        return _no_utc(raw, TimeProblem.NO_OFFSET)
    return _instant(_at_offset(naive, fallback_offset), raw, from_fallback=True)


def _parse_match(
    m: re.Match[str], raw: str, order: DateOrder, fallback_offset: int | None
) -> TimeResult:
    if m.group("H") is None:
        return _no_utc(raw, TimeProblem.DATE_ONLY)
    a, b, c = m.group("a"), m.group("b"), m.group("c")
    if len(a) == 4:
        y, mo, d = int(a), int(b), int(c)
    elif len(c) == 4:
        x, z = int(a), int(b)
        label = order.label
        if x == z or x > 12 >= z or z > 12 >= x:
            # Unambiguous on its own (or both numbers are the same).
            d, mo = (x, z) if x > 12 else (z, x) if z > 12 else (x, z)
        elif label == "dmy":
            d, mo = x, z
        elif label == "mdy":
            mo, d = x, z
        else:  # undecided or conflicting: never guess the order
            return _no_utc(raw, TimeProblem.AMBIGUOUS_DAY_MONTH)
        y = int(c)
    else:
        return _no_utc(raw, TimeProblem.TWO_DIGIT_YEAR)
    hour, minute = int(m.group("H")), int(m.group("M"))
    sec = int(m.group("S") or 0)
    micro = int((m.group("f") or "0").ljust(6, "0"))
    ampm = (m.group("ampm") or "").lower().replace(".", "")
    if ampm:
        if not 1 <= hour <= 12:
            return _no_utc(raw, TimeProblem.UNPARSED)
        hour = hour % 12 + (12 if ampm == "pm" else 0)
    try:
        naive = datetime(y, mo, d, hour, minute, sec, micro)
    except ValueError:
        return _no_utc(raw, TimeProblem.UNPARSED)
    if m.group("utc"):
        return _instant(_at_offset(naive, parse_offset(m.group("off"))), raw)
    if m.group("bare"):
        return _instant(_at_offset(naive, parse_offset(m.group("bare"))), raw)
    return _with_fallback(naive, fallback_offset, raw)


# ---------------------------------------------------------------- report metadata

SUMMARY_KEYS: dict[str, list[str]] = {
    "extraction_start": [
        "extraction start date/time",
        "extraction start time",
        "extraction start date",
        "extraction date",
        "extraction date/time",
        "extraction end",
        "extraction end date/time",
    ],
    "extraction_type": ["extraction type", "extraction method"],
    "device": ["device", "model", "device model", "device name"],
    "os": ["os version", "os", "operating system"],
    "tool": ["tool", "tool name"],
    "tool_version": [
        "tool version",
        "ufed physical analyzer version",
        "physical analyzer version",
        "ufed reader version",
        "reader version",
        "report version",
        "version",
    ],
    "time_zone": ["report time zone", "time zone", "timezone", "time zone settings"],
    "device_time_zone": ["device time zone"],
}


def summary_entry(pairs: list[tuple[str, str, str]], key: str) -> tuple[str, str] | None:
    """(value, locator) of the first summary pair whose key matches, in alias order."""
    for alias in SUMMARY_KEYS[key]:
        for k, v, loc in pairs:
            if norm(k).rstrip(":") == alias and v.strip():
                return v.strip(), loc
    return None


def summary_field(pairs: list[tuple[str, str, str]], key: str) -> str | None:
    e = summary_entry(pairs, key)
    return e[0] if e else None


def extraction_type(raw: str | None) -> ExtractionType:
    if raw is None:
        return ExtractionType.UNKNOWN
    t = norm(raw)
    if "physical" in t:
        return ExtractionType.PHYSICAL
    if "file system" in t or "filesystem" in t:
        return ExtractionType.FILE_SYSTEM
    if "logical" in t:
        return ExtractionType.LOGICAL
    return ExtractionType.UNKNOWN


# ---------------------------------------------------------------- rows


@dataclass
class Row:
    locator: str
    cells: list[Cell]
    fields: dict[str, int]
    attachment_cols: list[int]
    reflowed: bool = False

    def cell(self, column: str) -> Cell:
        """The cell of one mapped column: 'from', or 'from#2' for a further one of the field."""
        i = self.fields.get(column)
        return self.cells[i] if i is not None and i < len(self.cells) else None

    def get(self, f: str) -> Cell:
        """A field's value: the first of its columns that is filled (a blank one says nothing)."""
        first = self.cell(f)
        return first if text(first) is not None else next(iter(self.every(f)), first)

    def text(self, f: str) -> str | None:
        return text(self.get(f))

    def texts(self, *names: str) -> list[str]:
        """The non-blank value of every column of these fields, a further one of the same field
        ('type#2', map_headers) included."""
        return [str(text(v)) for n in names for v in self.every(n)]

    def every(self, f: str) -> list[Cell]:
        """The non-blank cell of every column of this field, as `texts` finds them."""
        cols = [c for c in self.fields if c.split("#", 1)[0] == f]
        return [v for c in cols if text(v := self.cell(c)) is not None]

    def compared(self, v: str) -> str:
        """A value as two of one field are compared: spaces at its ends aside, and on a PDF page
        its line breaks too, which only the width of a column may have made."""
        return " ".join(v.split()) if self.reflowed else v.strip()

    def has(self, f: str) -> bool:
        return f in self.fields

    def parties(self, f: str) -> list[Party]:
        """The parties a field names, a From or To but for one named `unsurely`."""
        named = self.named(f)
        return [] if f in ("from", "to") and unsurely(named) else named

    def named(self, f: str) -> list[Party]:
        """The parties of every From, To and Parties column, else of the first filled one."""
        cells = self.every(f) if f in ("from", "to", "parties") else [self.get(f)]
        blank = text(self.cell(f)) is None
        named = _names_rejoined([
            [replace(p, further=blank or i > 0) for p in parse_parties(c, self.reflowed)]
            for i, c in enumerate(cells)
        ])  # fmt: skip
        return identified_first(named) if f == "from" else named

    def left_aside(self) -> list[Party]:
        """The senders or receivers, callers or callees `parties` leaves out."""
        return [p for f in ("from", "to") if unsurely(self.named(f)) for p in self.named(f)]

    def further_parties(self) -> bool:
        """Whether a From, To or Parties field is written more than once."""
        return any(len(self.every(f)) > 1 for f in ("from", "to", "parties"))

    def sides_repeated(self) -> bool:
        """Whether a further field that says who is on the record, or which way it went, is
        filled, the first of it blank or not."""
        bases = {"from", "to", "parties", "direction", "type", "folder", "status"}
        return self.further_parties() or any(
            "#" in f and f.split("#", 1)[0] in bases and text(self.cell(f)) is not None
            for f in self.fields
        )

    def lead(self, parties: list[Party]) -> list[Party]:
        """Those of a call's Parties the field read first gives: the first filled column."""
        return [p for p in parties if p.cell is parties[0].cell]

    def written(self, f: str) -> bool:
        """True when the record writes something under this party field, even something that
        names no party Mabillon can read (a To that is only the phone owner's mark)."""
        sure = not unsurely(self.named(f)) or self.marked_owner(f)
        return text(self.get(f)) is not None and sure

    def marked_owner(self, f: str) -> bool:
        """True when this party field carries the phone owner's mark, even on a party it names
        no one by (a To cell of '(owner)' alone)."""
        return any(_OWNER_RE.search(line) for t in self.texts(f) for line in t.splitlines())

    def empty(self) -> bool:
        return all(text(c) is None for c in self.cells)

    def empty_in_known_columns(self) -> bool:
        """True when every mapped column and attachment column is blank (a footer such as
        'Total: 45', or a value only in a column Mabillon does not read). A column read only for
        the kind of a call or a message's service makes no record."""
        aside = ("video_call", "service")
        # a second column of these may be one read only for a kind or a service
        once = (*aside, "kind", "type", "direction", "folder", "status")
        kept = (i for f, i in self.fields.items()
                if f not in aside and ("#" not in f or f.split("#", 1)[0] not in once))  # fmt: skip
        cols = [*kept, *self.attachment_cols]
        return all(text(self.cells[i]) is None for i in cols if i < len(self.cells))


# ---------------------------------------------------------------- coverage


def is_forwarded_label(label: str | None) -> bool:
    """A message label cell or value that marks the message as forwarded ("Forwarded",
    "Forwarded, Starred")."""
    return bool(label) and bool(FORWARDED_LABEL_RE.search(label or ""))


def _listed(d: dict[str, list[str]], key: str, value: str) -> None:
    """Append to a capped list of locators in a coverage payload."""
    items = d.setdefault(key, [])
    if len(items) < MAX_LISTED:
        items.append(value)


# Fields whose absence from a table the expert must see: without them the records are thin.
KEY_FIELDS: dict[RecordKind, list[str]] = {
    RecordKind.CHATS: ["time", "body", "from"],
    RecordKind.SMS: ["time", "body"],
    RecordKind.CALLS: ["time"],
    RecordKind.CONTACTS: ["name"],
    RecordKind.ACCOUNTS: [],
}


def _has_time(hm: HeaderMap) -> bool:
    return bool({"ts", "ts_time"} & hm.fields.keys())


def missing_key_fields(kind: RecordKind, hm: HeaderMap) -> list[str]:
    f = hm.fields
    have = {
        "time": _has_time(hm),
        "body": "body" in f,
        "from": "from" in f,
        "name": "name" in f,
    }
    return [k for k in KEY_FIELDS[kind] if not have[k]]


@dataclass
class TableCoverage:
    name: str
    kind: str | None
    header_locator: str | None = None
    rows_read: int = 0
    rows_imported: int = 0
    rows_skipped: Counter[str] = field(default_factory=Counter)
    skipped_locators: dict[str, list[str]] = field(default_factory=dict)
    unknown_columns: list[str] = field(default_factory=list)
    duplicate_columns: list[dict[str, str]] = field(default_factory=list)
    absent_fields: list[str] = field(default_factory=list)
    missing_key_fields: list[str] = field(default_factory=list)
    header_offsets: dict[str, int] = field(default_factory=dict)  # column -> offset applied
    header_zone_names: dict[str, str] = field(default_factory=dict)  # column -> zone, not applied
    date_order: str | None = None
    # 'this table', 'field name' (its time column's), 'other tables in the report', 'none'
    date_order_basis: str | None = None
    time_problems: Counter[str] = field(default_factory=Counter)
    time_problem_locators: dict[str, list[str]] = field(default_factory=dict)
    app_from_title: str | None = None
    merged_cells_filled: int = 0
    merged_columns_not_filled: list[str] = field(default_factory=list)
    header_notes: list[str] = field(default_factory=list)
    flagged_locators: dict[str, list[str]] = field(default_factory=dict)
    flag_counts: Counter[str] = field(default_factory=Counter)  # flagged_locators is capped
    numbered_copies: set[str] = field(default_factory=set)  # every copy row's locator, uncapped

    def as_dict(self) -> dict[str, object]:
        return {
            "name": self.name,
            "kind": self.kind,
            "header_locator": self.header_locator,
            "rows_read": self.rows_read,
            "rows_imported": self.rows_imported,
            "rows_skipped": dict(self.rows_skipped),
            "skipped_locators": self.skipped_locators,
            "unknown_columns": self.unknown_columns,
            "duplicate_columns": self.duplicate_columns,
            "absent_fields": self.absent_fields,
            "missing_key_fields": self.missing_key_fields,
            "header_offsets": self.header_offsets,
            "header_zone_names": self.header_zone_names,
            "date_order": self.date_order,
            "date_order_basis": self.date_order_basis,
            "time_problems": dict(self.time_problems),
            "time_problem_locators": self.time_problem_locators,
            "app_from_title": self.app_from_title,
            "merged_cells_filled": self.merged_cells_filled,
            "merged_columns_not_filled": self.merged_columns_not_filled,
            "header_notes": self.header_notes,
            "flagged_locators": self.flagged_locators,
            **({"flag_counts": dict(self.flag_counts)} if self.flag_counts else {}),
        }


@dataclass
class Coverage:
    tables: list[TableCoverage] = field(default_factory=list)
    not_imported: list[dict[str, object]] = field(default_factory=list)
    counters: Counter[str] = field(default_factory=Counter)
    unmapped_direction_values: Counter[str] = field(default_factory=Counter)
    notes: list[str] = field(default_factory=list)
    summary_found: bool = True
    hidden_sheets: list[str] = field(default_factory=list)
    multi_name_accounts: list[str] = field(default_factory=list)
    # message ids by reason, in full (core/ingest/forwarded.py reads them downstream)
    forwarded_records: dict[str, list[str]] = field(default_factory=dict)
    # message ids the tool numbered as a copy of another row, in full (count check reads them)
    numbered_copy_records: list[str] = field(default_factory=list)
    two_lengths: dict[str, list[str]] = field(default_factory=dict)  # TWO_LENGTHS_KEY
    # SEVERAL_ON_A_SIDE_KEY
    several_on_a_side: dict[str, dict[str, list[str]]] = field(default_factory=dict)
    lengths_written: dict[str, list[str]] = field(default_factory=dict)  # LENGTHS_WRITTEN_KEY
    not_sent: dict[str, list[list[str | None]]] = field(default_factory=dict)  # NOT_SENT_KEY
    more_receivers: list[str] = field(default_factory=list)  # MORE_RECEIVERS_KEY
    names_a_sender: list[str] = field(default_factory=list)  # NAMES_A_SENDER_KEY
    no_side: dict[str, list[str]] = field(default_factory=dict)  # NO_SIDE_KEY
    # forwarded message id -> its original author as the source wrote it, when it says
    forwarded_from: dict[str, str] = field(default_factory=dict)


# ---------------------------------------------------------------- writer


@dataclass(frozen=True)
class ReportInput:
    """What a reader hands to `write_report`."""

    summary: list[tuple[str, str, str]]  # (key, value, locator)
    tables: list[RawTable]
    coverage: Coverage


def _slug(app: str) -> str:
    """App as it appears in ids: the report's spelling, whitespace-normalised."""
    return re.sub(r"\s+", " ", app).strip()


class _Writer:
    def __init__(self, conn: sqlite3.Connection, source_id: str, device_id: str, cov: Coverage):
        self.conn = conn
        self.src = source_id
        self.dev = device_id
        self.cov = cov
        self.accounts: dict[str, tuple[str, str, str, str | None, str | None]] = {}
        self.account_names: dict[str, list[str]] = defaultdict(list)
        # accounts first named, with no name, beside the party their record stores: the first
        # name any later record gives is theirs, as if that record had been the first
        self.unnamed_beside: set[str] = set()
        self.owner_accounts: set[str] = set()
        self.owner_idents: set[tuple[str, str]] = set()  # (app slug, identifier)
        self.account_apps: set[str] = set()  # apps a UserAccount names the owner on (row M12)
        self.threads: dict[str, tuple[str, str, str | None]] = {}
        self.messages: list[tuple[object, ...]] = []
        self.recipients: list[tuple[str, str]] = []
        self.attachments: list[tuple[object, ...]] = []
        self.calls: list[tuple[object, ...]] = []
        self.contacts: list[tuple[object, ...]] = []
        # (message id, service, raw) and (call id, kind, raw), only where the source says
        # (schema 0.10.0); no row means it did not
        self.message_services: list[tuple[str, str, str | None]] = []
        self.call_kinds: list[tuple[str, str, str | None]] = []
        self.owner_pending: list[_OwnerPending] = []
        self.table_cov: dict[str, TableCoverage] = {}
        # an importer that lists its own records (a UFDR: so a copy dropped as held twice is
        # taken back out) routes listings here: (table, reason, locator)
        self.flag_hook: Callable[[str, str, str], None] | None = None
        # a UFDR lists a message whose sides disagree as it reads the record (_flag_sides)
        self.lists_message_sides = False
        # a UFDR matches held-twice copies: what a record states about its sides, for each
        # message stored with no side or waiting on the owner's accounts (copy_signature)
        self.keeps_copy_sig = False
        self.copy_sig: dict[str, tuple[object, ...]] = {}
        # a top-level SMS's role-less parties (party_key), for matching a copy (UFDR): two SMS
        # to different numbers are two messages, whatever else they hold (Claude review, #325)
        self.copy_others: dict[str, frozenset[str]] = {}
        # row M2: the owner marks a message gives while marking its sender not the owner's, held
        # until every record is read (apply_deferred_owner_marks): (app slug, sender account,
        # owner named) -> how many messages gave each (account, identifier); grouped, so memory
        # follows the parties, not the messages
        self.owner_deferred: dict[
            tuple[str, str | None, bool], Counter[tuple[str, str | None]]
        ] = {}
        # a UFDR takes back what a copy dropped as held twice gave: (key, marks) per message
        # the keys of owner_deferred whose messages the phone contradicts (row M2): set by
        # apply_deferred_owner_marks, read by settle_owner_directions
        self.owner_withheld: set[tuple[str, str | None, bool]] = set()
        self.deferred_journal: list[tuple[tuple[str, str | None, bool], tuple]] | None = None

    def flag(self, tc: TableCoverage, reason: str, locator: str) -> None:
        """List a record the examiner should open, counted per table (coverage attention)."""
        self.table_cov.setdefault(tc.name, tc)
        if self.flag_hook is not None:
            self.flag_hook(tc.name, reason, locator)
        else:
            tc.flag_counts[reason] += 1
            _listed(tc.flagged_locators, reason, locator)

    # accounts ------------------------------------------------------------

    def account(
        self, app: str, party: Party, locator: str, scope: str, beside: bool = False
    ) -> str:
        """Account id for a party. Exact identifier match within this source and app only.
        A name-only party is scoped to `scope` (its thread) so two people who share a
        display name are never collapsed into one account. `beside`: the record names this party
        beside the one it stores (`unnamed_beside`)."""
        slug = _slug(app)
        if party.identifier is not None:
            ident = party.identifier
        else:
            ident = f"name:{scope}:{party.name}"
            self.cov.counters["parties_name_only"] += 1
        aid = f"acct:{self.src}:{slug}:{ident}"
        if aid not in self.accounts:
            self.accounts[aid] = (
                locator,
                app,
                party.identifier if party.identifier is not None else (party.name or ""),
                None,
                party.name,
            )
            if beside and not party.name:
                self.unnamed_beside.add(aid)
        elif party.name and aid in self.unnamed_beside:
            self.unnamed_beside.remove(aid)
            self.fill_name(aid, party.name)
        if party.name and party.name not in self.account_names[aid]:
            self.account_names[aid].append(party.name)
            self.name_added(aid, party.name)
        if party.owner or (slug, party.identifier) in self.owner_idents:
            self.mark_owner(aid)
        return aid

    def name_added(self, aid: str, name: str) -> None:
        """Called when a display name is first seen for an account (UFDR undoes it for a
        message dropped as held twice)."""

    def fill_name(self, aid: str, name: str) -> None:
        self.accounts[aid] = (*self.accounts[aid][:4], name)

    def mark_owner(self, aid: str) -> None:
        loc, app, ident, _dev, name = self.accounts[aid]
        self.accounts[aid] = (loc, app, ident, self.dev, name)
        self.owner_accounts.add(aid)

    def is_owner(self, aid: str | None) -> bool:
        return aid is not None and aid in self.owner_accounts

    # threads -------------------------------------------------------------

    def thread(self, app: str, key: str, locator: str, title: str | None) -> str:
        """Thread for (app, chat key). Its locator and title come from the first row seen."""
        tid = f"thr:{self.src}:{_slug(app)}:{key}"
        if tid not in self.threads:
            self.threads[tid] = (locator, app, title)
        return tid

    # flush ---------------------------------------------------------------

    def flush(self) -> None:
        multi = [a for a, names in self.account_names.items() if len(names) > 1]
        if multi:
            self.cov.counters["accounts_with_multiple_display_names"] = len(multi)
            self.cov.multi_name_accounts = sorted(multi)[:MAX_LISTED]
            self.cov.notes.append(
                "Some accounts appear with more than one display name; the first one seen is "
                "stored. Ids: " + ", ".join(sorted(multi)[:MAX_LISTED])
            )
        apply_deferred_owner_marks(self)
        c = self.conn
        c.executemany(
            "INSERT INTO accounts (id, source_id, locator, device_id, app, identifier,"
            " display_name) VALUES (?, ?, ?, ?, ?, ?, ?)",
            [
                (aid, self.src, loc, dev, app, ident, name)
                for aid, (loc, app, ident, dev, name) in self.accounts.items()
            ],
        )
        c.executemany(
            "INSERT INTO threads (id, source_id, locator, device_id, app, title)"
            " VALUES (?, ?, ?, ?, ?, ?)",
            [(tid, self.src, loc, self.dev, app, t) for tid, (loc, app, t) in self.threads.items()],
        )
        c.executemany(
            "INSERT INTO messages (id, source_id, locator, thread_id, sender_account_id,"
            " direction, ts_utc, ts_offset_min, ts_raw, body, lang, deleted_flag, bookmarked)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, ?, ?)",
            self.messages,
        )
        c.executemany(
            "INSERT OR IGNORE INTO message_recipients (message_id, account_id) VALUES (?, ?)",
            self.recipients,
        )
        c.executemany(
            "INSERT INTO attachments (id, source_id, locator, message_id, file_name, mime_type,"
            " sha256) VALUES (?, ?, ?, ?, ?, NULL, NULL)",
            self.attachments,
        )
        c.executemany(
            "INSERT INTO calls (id, source_id, locator, device_id, app, from_account_id,"
            " to_account_id, direction, ts_utc, ts_offset_min, ts_raw, duration_s, deleted_flag)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            self.calls,
        )
        c.executemany(
            "INSERT INTO contacts (id, source_id, locator, device_id, name, identifier)"
            " VALUES (?, ?, ?, ?, ?, ?)",
            self.contacts,
        )
        self.write_kinds()
        net = settle_owner_directions(self)
        counts = self.cov.counters
        counts["accounts"] = len(self.accounts)
        counts["threads"] = len(self.threads)
        counts["messages"] = len(self.messages)
        counts["message_recipients"] = len(set(self.recipients)) + net
        counts["attachments"] = len(self.attachments)
        counts["calls"] = len(self.calls)
        counts["contacts"] = len(self.contacts)

    def write_kinds(self) -> None:
        """Each message's service and each call's kind the source stated (schema 0.10.0), into
        the side tables, made first in a case from before them (`db.ensure_side_tables`)."""
        if not (self.message_services or self.call_kinds):
            return
        db.ensure_side_tables(self.conn)
        self.conn.executemany(
            "INSERT INTO message_services (message_id, service, raw) VALUES (?, ?, ?)",
            self.message_services,
        )
        self.conn.executemany(
            "INSERT INTO call_kinds (call_id, kind, raw) VALUES (?, ?, ?)", self.call_kinds
        )
        if self.message_services:
            self.cov.counters["messages_with_service"] += len(self.message_services)
        if self.call_kinds:
            self.cov.counters["calls_with_kind"] += len(self.call_kinds)
        self.message_services.clear()
        self.call_kinds.clear()


def _ts_cols(ts: Timestamp) -> tuple[str | None, int | None, str | None]:
    utc = ts.utc.isoformat().replace("+00:00", "Z") if ts.utc else None
    return utc, ts.offset_min, ts.raw


def _db_bool(v: bool | None) -> int | None:
    return None if v is None else int(v)


@dataclass
class TimeContext:
    """What one table's times are read with."""

    order: DateOrder
    report_offset: int | None
    header_offsets: dict[str, int]
    tc: TableCoverage
    # a further time column whose name gives a date format of its own -> the order it is read with
    orders: dict[str, DateOrder] = field(default_factory=dict)
    # time columns whose name gives a zone that is not applied ("Device local"), in a table with
    # another time column: the report's offset is not theirs
    local: frozenset[str] = frozenset()

    def order_of(self, column: str) -> DateOrder:
        return self.orders.get(_time_column(column), self.order)


def _time_column(used: str) -> str:
    """'ts#2.1' is the column 'ts#2' written again, and 'ts#1.1' the first one ('ts')."""
    column = used.split(".", 1)[0]
    return "ts" if column == "ts#1" else column


@dataclass
class _Reading:
    """One time a record writes: the column it is read from, the time, how finely it is written,
    and, when it is no instant, the clock time (with a zone name beside it) or the day alone.
    `midnight`: the day of an Excel date cell at 00:00:00, which may be a date with no time."""

    used: str
    res: TimeResult
    unit: timedelta
    clock: datetime | None = None
    zone: str | None = None
    day: date | None = None
    midnight: date | None = None
    # a time of day whose day another column gives; its raw value is its own cell's
    day_of: str | None = None


# not the '05:30' of an offset
_CLOCK_RE = re.compile(r"(?<![\d+\-−])\d{1,2}:\d{2}(?::\d{2}(?:[.,](\d{1,6}))?)?")


def _unit(raw: str) -> timedelta:
    """How finely a time is written: to the minute, the second or a part of one. One with no
    colon ('20260305T213155Z') is compared exactly."""
    m = _CLOCK_RE.search(raw)
    if m is None:
        return timedelta(microseconds=1)
    if m.group().count(":") == 1:
        return timedelta(minutes=1)
    return timedelta(microseconds=10 ** (6 - len(m.group(1) or "")))


def _cut(at: datetime, unit: timedelta) -> datetime:
    return at - (at - datetime(1, 1, 1, tzinfo=UTC)) % unit


def _reading(
    value: Cell, used: str, tctx: TimeContext, res: TimeResult | None = None, dated: str = ""
) -> _Reading:
    """`used`: the column that gives the offset; `dated`: the one that gives the date, if apart."""
    order = tctx.order_of(dated or used)
    raw = str(text(value) or "")
    read = _Reading(used, res or parse_time(value, order, _fallback(used, tctx)), _unit(raw))
    if read.res.problem is TimeProblem.NAMED_ZONE and (m := _NAMED_ZONE_RE.match(_canonical(raw))):
        half = re.match(r"[AaPp][Mm]\b", m.group("zone"))  # '9:31 PM EST': the PM is the time's
        read.clock = parse_time(f"{m.group('dt')} {half.group() if half else ''}", order, 0).ts.utc
        read.zone = " ".join(m.group("zone")[half.end() if half else 0 :].split()).casefold()
    elif read.res.problem is TimeProblem.NO_OFFSET:
        read.clock = parse_time(value, order, 0).ts.utc
    elif read.res.problem is TimeProblem.DATE_ONLY:
        read.day = _date_column_value(raw, order)
    if isinstance(value, datetime) and value.time() == datetime.min.time():
        read.midnight = value.date()
    return read


def _split(row: Row) -> bool:
    """Whether the table gives the time in a Time column (beside a Date, or alone)."""
    return row.has("ts_time") and (row.has("ts_date") or not row.has("ts"))


def _readings(row: Row, tctx: TimeContext) -> list[_Reading]:
    """Every time a record writes: each filled time column, or each filled Date with each filled
    Time, a column's own offset and date order with it."""

    def filled(f: str) -> list[str]:
        cols = [c for c in row.fields if c.split("#", 1)[0] == f]
        return [c for c in cols if text(row.cell(c)) is not None]

    whole = [_reading(row.cell(c), c, tctx) for c in filled("ts")]
    dates, clocks = filled("ts_date"), filled("ts_time")
    if not row.has("ts_time") or (whole and not clocks):
        return whole + [_day_alone(row.cell(d), d, tctx) for d in dates]
    if whole and not dates:
        return whole + [_clock_beside(row.cell(c), c, whole, tctx) for c in clocks]
    if not row.has("ts_date"):
        return [_reading(row.cell(c), c, tctx) for c in clocks]  # each a full value
    split = [x for d in dates or ["ts_date"]
             for x in _with_date(row, d, clocks or ["ts_time"], tctx)]  # fmt: skip
    return whole + split


def _day_alone(value: Cell, used: str, tctx: TimeContext) -> _Reading:
    """A Date column beside a whole time: a day, whatever clock time an Excel date cell holds."""
    res = _no_utc(str(text(value) or ""), TimeProblem.DATE_ONLY)
    day = _date_column_value(value, tctx.order_of(used))
    return _Reading(used, res, timedelta(days=1), day=day)


def _clock_beside(value: Cell, used: str, whole: list[_Reading], tctx: TimeContext) -> _Reading:
    """A Time column beside a whole time, with no Date: a time of day is read on the day the whole
    time writes, or on the day before or after, where another zone's clock may stand."""
    own = next(((r, at) for r in whole if (at := _as_written(r)) is not None), None)
    if _holds_date_and_time(value) or own is None:
        return _reading(value, used, tctx)
    on = own[1].date()
    near = [on + timedelta(days=n) for n in (0, -1, 1)
            if date.min.toordinal() <= on.toordinal() + n <= date.max.toordinal()]  # fmt: skip
    read = [_reading(f"{day.isoformat()} {text(value)}", used, tctx) for day in near]
    best = next((r for r in read if _agree([*whole, r])[0] is not None), read[0])
    ts = best.res.ts.model_copy(update={"raw": str(text(value))})
    return replace(best, res=replace(best.res, ts=ts), day_of=str(own[0].res.ts.raw))


def _as_written(r: _Reading) -> datetime | None:
    """The date and clock time a reading writes, its offset aside."""
    utc = r.res.ts.utc
    return r.clock if utc is None else utc + timedelta(minutes=r.res.ts.offset_min or 0)


def _with_date(row: Row, d: str, clocks: list[str], tctx: TimeContext) -> list[_Reading]:
    """A Date with each Time of the row. Two Times of two zones may fall on two days, of which the
    one Date is one: a full value need not have that date when another Time is read with it."""
    found = [_date_and_time(row, d, t, tctx) for t in clocks]
    apart = [r.res.problem is TimeProblem.DATE_COLUMN_DISAGREES for r in found]
    day = _date_column_value(row.cell(d), tctx.order_of(d))
    # an instant was checked against the Date, or takes its day from it
    if not any(r.res.ts.utc or (r.clock and r.clock.date() == day) for r in found):
        return found
    return [
        _reading(row.cell(t), t, tctx) if off else r
        for r, t, off in zip(found, clocks, apart, strict=True)
    ]


def _date_and_time(row: Row, dcol: str, tcol: str, tctx: TimeContext) -> _Reading:
    dv, tv = row.cell(dcol), row.cell(tcol)
    if _holds_date_and_time(tv):
        # Physical Analyzer's per-category Excel export writes 'Date' as an Excel serial number
        # and 'Time' as the full value ('2/14/2020 1:09:03 PM(UTC+0)'). The full value is read;
        # the Date column is only a check on it.
        return _reading(tv, tcol, tctx, _time_with_date_check(tv, tcol, dv, dcol, tctx))
    d = dv.date().isoformat() if isinstance(dv, datetime) else text(dv)
    value = f"{d or ''} {text(tv) or ''}".strip() or None
    used = tcol if tcol in {*tctx.header_offsets, *tctx.local} else dcol
    return _reading(value, used, tctx, dated=dcol)


def _agree(found: list[_Reading]) -> tuple[_Reading | None, bool]:
    """(the time a record's readings give, None when two of them cannot be one; whether one of
    them is not shown to be that time). Two are one when they are the same text, the same instant
    or, with no offset, the same clock time, the one written less finely (no seconds) being the
    other cut short: the finer is the time. A time with no offset that some zone makes the
    instant, one with a zone name beside one with none, a day alone near it, and a value that is
    no time Mabillon can read contradict nothing, but are not shown to agree (`_shown_to_be`).
    Several of which none can be read give no time either, for the reason each has."""
    if len({(r.res.ts.utc, str(r.res.ts.raw).strip()) for r in found}) == 1:
        return found[0], False
    placed = [r for r in found if r.res.ts.utc is not None]
    shown = [r for r in found if r.res.ts.utc is None and r.clock is not None]
    zones = {r.zone for r in shown}
    if not (placed or shown):
        return None, len({r.day for r in found} - {None}) < 2  # two days are two times
    if (
        any(r.res.problem is TimeProblem.DATE_COLUMN_DISAGREES for r in found)
        or len(zones - {None}) > 1  # two zone names: two times
    ):
        return None, False
    # the first of the finest; an Excel cell that may be a date alone only when there is no other
    best = min(
        [r for r in placed or shown if r.midnight is None] or placed or shown, key=lambda r: r.unit
    )
    at = best.res.ts.utc or best.clock
    assert at is not None  # noqa: S101 - it is placed or shown
    dated = False
    for r in placed + shown:
        said = r.res.ts.utc or r.clock
        unit = max(r.unit, best.unit)
        one = some_zone_gives if placed and r.res.ts.utc is None else datetime.__eq__
        if said is None or not one(_cut(at, unit), _cut(said, unit)):
            if r.midnight is None or best.midnight is not None:
                return None, False
            r.day, dated = r.midnight, True
    # a day alone must be one that a zone in use, or the clock itself, shows for the time
    back, ahead = (timedelta(hours=-12), timedelta(hours=14)) if placed else (timedelta(),) * 2
    for r in found:
        if r.day is not None:
            start = datetime(r.day.year, r.day.month, r.day.day, tzinfo=UTC)
            if not back - timedelta(days=1) < start - at <= ahead:
                return None, False
    dated = dated or len(zones) > 1 or any(not _shown_to_be(r, placed or shown) for r in found)
    return best, dated


def _whole(r: _Reading) -> bool:
    """Whether a reading is of a column that holds the date and the time."""
    return r.used.split("#", 1)[0] == "ts"


def _shown_to_be(r: _Reading, same: list[_Reading]) -> bool:
    """Whether a reading that agrees is known to be the time of `same`: one of them, or a Date or
    Time column beside a whole time of them that writes its very day or clock time."""
    if any(r is x for x in same) or _whole(r) or r.zone is not None:
        return any(r is x for x in same)
    own = [(x.unit, at) for x in same if _whole(x) and (at := _as_written(x)) is not None]
    if r.day is not None:
        return any(r.day == at.date() for _u, at in own)
    clock = r.clock
    return clock is not None and any(
        _cut(at, max(u, r.unit)) == _cut(clock, max(u, r.unit)) for u, at in own
    )


def _time_unsure(row: Row, tctx: TimeContext) -> bool:
    """Whether the time kept stands beside another that is not shown to be the same."""
    columns = [c for c in row.fields if c.split("#", 1)[0] in TIME_FIELDS]
    # one time, or a Date and a Time of one
    if len(columns) < 2 or sorted(columns) == ["ts_date", "ts_time"]:
        return False
    return _agree(found)[1] if len(found := _readings(row, tctx)) > 1 else False


def some_zone_gives(instant: datetime, local: datetime) -> bool:
    """Whether a zone in use (UTC-12 to UTC+14, in quarter hours) shows `instant` as `local` (a
    clock time, held as if it were UTC)."""
    ahead = local - instant
    return timedelta(hours=-12) <= ahead <= timedelta(hours=14) and not (
        ahead % timedelta(minutes=15)
    )


def _row_time(row: Row, tctx: TimeContext, cov: Coverage) -> Timestamp:
    """The record's time, from the one column its table gives it in. A record that writes it twice
    (one field given twice, a further column of the same name) has one time only when the two can
    be one (`_agree`); else none is set, and both are kept as written."""
    found = _readings(row, tctx)
    if not found:
        return _counted(parse_time(None, tctx.order, None), "ts", row, tctx, cov)
    best, unsure = _agree(found)
    if best is None:
        raw = " | ".join(dict.fromkeys(str(r.res.ts.raw) for r in found))
        used = "ts_time" if _split(row) else "ts"
        why = found[0].res.problem if unsure else TimeProblem.WRITTEN_TWICE
        return _counted(_no_utc(raw, why), used, row, tctx, cov)
    res = best.res
    if best.day_of is not None:  # its day and its time stand in two cells: both are kept
        ts = res.ts.model_copy(update={"raw": f"{best.day_of} | {res.ts.raw}"})
        res = replace(res, ts=ts)
    return _counted(res, best.used, row, tctx, cov)


def _header_offset(used: str, tctx: TimeContext) -> int | None:
    """The offset a time column's header states."""
    return tctx.header_offsets.get(_time_column(used))


def _fallback(used: str, tctx: TimeContext) -> int | None:
    header_off = _header_offset(used, tctx)
    if header_off is not None or _time_column(used) in tctx.local:
        return header_off
    return tctx.report_offset


def _holds_date_and_time(cell: Cell) -> bool:
    """A 'Time' cell written as a whole date and time, not a time of day alone."""
    if not isinstance(cell, str):
        return False
    m = _TS_RE.match(_canonical(cell.strip()))
    return m is not None and m.group("H") is not None


# Excel's 1900 date system: serial 1 is 1900-01-01, counted from 1899-12-30 for serials past
# the leap-day bug at 60. A workbook in the 1904 system gives other dates, and so fails the check.
_EXCEL_EPOCH = datetime(1899, 12, 30)


def _date_column_value(cell: Cell, order: DateOrder) -> date | None:
    """The calendar date a 'Date' cell holds: an Excel date cell, an Excel serial number, or a
    date written as text. None when it holds none of these."""
    if isinstance(cell, datetime):
        return cell.date()
    if isinstance(cell, int | float) and not isinstance(cell, bool):
        if not 61 <= cell < 2958466:  # 1900-03-01 to 9999-12-31
            return None
        return (_EXCEL_EPOCH + timedelta(days=int(cell))).date()
    if isinstance(cell, str):
        res = parse_time(f"{cell.strip()} 00:00", order, 0)
        return res.ts.utc.date() if res.ts.utc is not None else None
    return None


def _time_with_date_check(
    value: Cell, used: str, dv: Cell, date_column: str, tctx: TimeContext
) -> TimeResult:
    """Read the full value in 'Time'. When 'Date' holds a date, it must be the date written in
    'Time' (local, in the value's own offset); when it is another date, or not a date at all,
    no UTC time is set, because Mabillon cannot tell which column is right."""
    res = parse_time(value, tctx.order_of(used), _fallback(used, tctx))
    if res.ts.utc is not None and text(dv) is not None:
        local = res.ts.utc + timedelta(minutes=res.ts.offset_min or 0)
        if _date_column_value(dv, tctx.order_of(date_column)) != local.date():
            return _no_utc(f"{text(dv)} {res.ts.raw}", TimeProblem.DATE_COLUMN_DISAGREES)
    return res


def _counted(res: TimeResult, used: str, row: Row, tctx: TimeContext, cov: Coverage) -> Timestamp:
    header_off = _header_offset(used, tctx)
    if res.problem is not None:
        tctx.tc.time_problems[res.problem.value] += 1
        _listed(tctx.tc.time_problem_locators, res.problem.value, row.locator)
    if res.unparsed:
        cov.counters["times_unparsed"] += 1
    elif res.problem is TimeProblem.NO_OFFSET:
        cov.counters["times_without_offset"] += 1
    if res.offset_from_fallback:
        key = "column_header" if header_off is not None else "report_settings"
        cov.counters[f"times_offset_from_{key}"] += 1
    return res.ts


def _raw_time_values(
    rows: list[Row], columns: tuple[str, ...] = ("ts_date", "ts", "ts_time")
) -> list[str]:
    """The text of these time columns, a further one of a field aside: it has its own order."""
    out = []
    for r in rows:
        for c in columns:
            v = r.cell(c)
            if c.split("#", 1)[0] == "ts_date" and text(v):
                out.append(f"{text(v)} 00:00")
            elif isinstance(v, str):
                out.append(v)
    return out


# a date format in a time column's name ("Date (MM/DD/YYYY)"), not a zone
_DATE_FORMAT_RE = re.compile(
    r"(?:[dmy]{1,4}(?:[\s/.,\-]+[dmy]{1,4}){1,2}|d{1,2}m{1,4}y{2,4}|m{1,4}d{1,2}y{2,4}|y{2,4}mm?dd?|dmy|mdy|ymd)"
    r"(?:[\s,T]+[hmsfat:./]+)*",
    re.I,
)


def is_date_format(qualifier: str) -> bool:
    return _DATE_FORMAT_RE.fullmatch(qualifier.strip()) is not None


def _local_columns(hm: HeaderMap) -> frozenset[str]:
    """The time columns whose name gives a zone that is not applied, where another column gives
    the same time without one."""
    named = {f for f, q in hm.qualifiers.items() if not is_date_format(q)}
    cols = {f for f in hm.fields if f.split("#", 1)[0] in ("ts", "ts_time")}
    return frozenset(cols & named if cols - named else set())


def _named_order(qualifier: str | None) -> str | None:
    """The day/month order a date format in a column's name states: 'DD/MM/YYYY' is 'dmy'."""
    if qualifier is None or not is_date_format(qualifier):
        return None
    order = "".join(dict.fromkeys(re.findall("[dmy]", qualifier.casefold())))
    return order if order in ("dmy", "mdy") else None


def _table_order(rows: list[Row], hm: HeaderMap, cov: Coverage) -> tuple[DateOrder, str]:
    """The day/month order a table's time columns are read with when none was stated at import,
    and what decides it: the values of those whose name states no date format, else the first
    name that states one. A value that can only be read against its column's name is counted."""
    said = {c: o for c in TIME_FIELDS if (o := _named_order(hm.qualifiers.get(c)))}
    votes = {c: DateOrder() for c in TIME_FIELDS}
    for c, own in votes.items():
        for v in _raw_time_values(rows, (c,)):
            own.observe(v)
    for c, o in said.items():
        against = votes[c].mdy_votes if o == "dmy" else votes[c].dmy_votes
        if against:
            cov.counters["values_contradicting_field_date_format"] += against
    order = DateOrder()
    for c in votes.keys() - said.keys():
        order = order.merged(votes[c])
    if said and order.label == "undecided":
        c, o = next(iter(said.items()))
        return DateOrder(int(o == "dmy"), int(o == "mdy")).merged(votes[c]), "field name"
    return order, "this table"


def _further_orders(rows: list[Row], hm: HeaderMap, table: DateOrder,
                    stated: bool) -> dict[str, DateOrder]:  # fmt: skip
    """The day/month order each time column is read with that has one of its own: the date format
    its name states, else, for a further one, its own values', else the table's; the order stated
    at import wins."""
    orders: dict[str, DateOrder] = {}
    for c in hm.fields if not stated else ():
        said = _named_order(hm.qualifiers.get(c)) if c.split("#", 1)[0] in TIME_FIELDS else None
        if said is not None or c.startswith(("ts#", "ts_time#", "ts_date#")):
            own = DateOrder(int(said == "dmy"), int(said == "mdy"))
            for v in _raw_time_values(rows, (c,)):
                own.observe(v)  # one that its name contradicts leaves the unclear dates unread
            orders[c] = own if own.label != "undecided" else table
    return orders


def _deleted(row: Row, cov: Coverage) -> bool | None:
    v = parse_deleted(row.get("deleted"))
    cov.counters["deleted_flag_stated" if v is not None else "deleted_flag_not_stated"] += 1
    return v


def _app(row: Row, default: str) -> str:
    return row.text("app") or default


_PHONE_RE = re.compile(r"\+?[\d\s().\-]{7,}")
# The phone's own messaging, where an identifier is a phone number or an Apple ID e-mail. Any
# other app's identifiers are opaque ids, compared exactly as written (CodeRabbit on #297).
PHONE_TEXT_APPS = frozenset({"native messages", "sms", "mms", "imessage", "messages"})


def party_key(ident: str | None, app: str | None = None) -> str | None:
    """An identifier as two parties of one record are compared. On the phone's own messaging
    (PHONE_TEXT_APPS): a phone number by its digits, with the country code dropped from a
    number written +1 and ten digits ('+19195550100' and '9195550100' are one number; the two
    stores of one Android phone write them both ways), an e-mail address in lower case.
    Anything else, and any other app's identifier, exactly as written. Only parties are
    compared this way: the two accounts stay apart, and no identity link is made."""
    if ident is None:
        return None
    if (app or "").strip().lower() not in PHONE_TEXT_APPS:
        return ident
    if "@" in ident:
        return ident.strip().lower()
    if _PHONE_RE.fullmatch(ident.strip()):
        digits = re.sub(r"\D", "", ident)
        # only a North American number written with its country code (+1) and without it is
        # one number; an 11-digit number written with no + (a Chinese mobile number, say) keeps
        # every digit, and two numbers that merely end alike never match (Claude review on #297)
        plus_one = ident.strip().startswith("+") and len(digits) == 11 and digits[0] == "1"
        return digits[1:] if plus_one else digits
    return ident


def calls_app(app: str | None) -> str:
    """The app two parties of one call are compared under: a phone call, which names no app, has
    phone numbers, compared as the phone's own messages compare them."""
    return "SMS" if (app or "unknown").strip().lower() in ("unknown", "phone") else str(app)


def same_party(a: Party, b: Party, app: str | None) -> bool:
    """Whether a chat member is the message's sender, so not one of its receivers: the same
    identifier (party_key), whatever names the two carry; with no identifier on either, the
    same name. A member named only by a name the sender also carries is not taken as the
    sender (that would be an identity link by name)."""
    if a.identifier is not None and b.identifier is not None:
        return party_key(a.identifier, app) == party_key(b.identifier, app)
    if a.identifier is None and b.identifier is None:
        return a.name == b.name
    return False


@dataclass(frozen=True)
class _OwnerPending:
    """A message whose direction the phone's own accounts settle (rows M7 and M11-M14 of
    docs/ingest/sides.md): decided again once every record has been read (`settle_owner_
    directions`), so where a record sits in the file never changes what is stored."""

    mid: str
    table: str  # the record type or sheet, to list it once settled
    locator: str
    sender: str | None
    recipients: tuple[str, ...]
    counterpart: str | None  # a top-level SMS's role-less party, placed by the direction
    owner_said: str | None
    to_owner: bool
    status_out: bool  # only Status states it, and says sent (row M7)
    direction: MessageDirection
    counter: str
    # a top-level SMS with no role-less party: its app, title and the thread key it takes when
    # settled sent (its written To) or received (its written sender); None for any other
    sms_app: str | None = None
    sms_title: str | None = None
    sms_out: str | None = None
    sms_in: str | None = None
    owner_named: bool = True  # a party of the record or its chat is marked the owner's
    app_slug: str | None = None
    status_in: bool = False  # only Status states it, and says received (row M8)
    notice: bool = False  # its sender is the app itself (`app_notice`, rows M8' and M11')


def _sms_key(parties: list[Party], locator: str) -> str:
    """A top-level SMS's thread key: its first party not marked the owner's, by identifier (a
    name-only one, or none: a thread of its own)."""
    other = [p for p in parties if not p.owner]
    if not other:
        return f"row:{locator}"
    if other[0].identifier is None:
        return f"sms:row:{locator}"  # name-only counterpart: no grouping
    return "sms:" + other[0].identifier


_OWNER_CLASH = "messages_owner_marks_disagree"
_OWNER_UNNAMED = "messages_not_owner_mark_without_known_owner"
_APP_NOTICE = "messages_app_notice_without_direction"
# counters of rows settled after the last record whose records are listed, with their flag
_SETTLED_LISTED = {
    "messages_direction_only_in_status": "direction_only_in_status",
    _OWNER_CLASH: "owner_marks_disagree",
    _OWNER_UNNAMED: "not_owner_mark_without_known_owner",
    _APP_NOTICE: "app_notice_without_direction",
}


def _owner_known_for(w: _Writer, app_slug: str | None) -> bool:
    """A UserAccount names the phone's owner on this app. Only a UserAccount: an owner mark on
    another record's party says nothing about this record (row M12 of docs/ingest/sides.md;
    Claude review on #325)."""
    return app_slug is not None and app_slug in w.account_apps


def _owner_direction(
    w: _Writer, owner_said: str | None, to_owner: bool, status_out: bool,
    sender: str | None, recipients: tuple[str, ...] | list[str],
    owner_named: bool = True, app_slug: str | None = None, status_in: bool = False,
    notice: bool = False,
) -> tuple[MessageDirection, str]:  # fmt: skip
    """Rows M7 and M11-M14 of docs/ingest/sides.md, with the owner's accounts as `w` holds
    them: (direction, the counter it is counted under). A sender marked not the owner's counts
    only where the owner is known for the app (`owner_named`: a party of the record or its chat
    marked the owner's; or a UserAccount for the app): a tool may write false on every party it
    has not identified, so otherwise it is unknown, counted and listed (overseer on #325). Such
    a sender the phone's accounts hold as the owner's is a disagreement (row M2's counter):
    stored with no side (Claude review on #325). With `status_in` (only Status says received,
    row M8) the direction is incoming only beside a mark saying the same: the sender marked not
    the owner's where the owner is known, a To this record marks the owner's, or a receiver
    that is a known owner account while the sender is none; else unknown, counted and listed.
    A `notice` of the app (row M11') was sent by no one, so neither a "not the owner" mark on
    its sender nor the owner among its receivers says which way it went: unknown, counted and
    listed. With `status_in` they are no second word for the Status either (row M8')."""
    if status_in:
        alone = MessageDirection.UNKNOWN, "messages_direction_only_in_status"
        if notice and not w.is_owner(sender):
            return alone  # no mark on a notice says which way it went (row M8')
        if owner_said == "no":
            if not (owner_named or _owner_known_for(w, app_slug)):
                return alone
            if w.is_owner(sender):
                return MessageDirection.UNKNOWN, _OWNER_CLASH
            return MessageDirection.INCOMING, "direction_stated"
        if to_owner:  # a To this record marks the owner's (as before #325)
            return MessageDirection.INCOMING, "direction_stated"
        if owner_said == "yes" or w.is_owner(sender):
            return alone
        if any(w.is_owner(a) for a in recipients):  # a known owner account receives it
            return MessageDirection.INCOMING, "direction_stated"
        return alone
    if owner_said == "no":
        if not (owner_named or _owner_known_for(w, app_slug)):
            # with only Status saying sent, that is row M7's (M4 needs the owner known)
            return MessageDirection.UNKNOWN, (
                "messages_direction_only_in_status" if status_out
                else _APP_NOTICE if notice else _OWNER_UNNAMED
            )  # fmt: skip
        if w.is_owner(sender):
            return MessageDirection.UNKNOWN, _OWNER_CLASH
    if owner_said == "yes" or w.is_owner(sender):
        return MessageDirection.OUTGOING, (
            "direction_stated" if status_out else "direction_derived_from_owner")  # fmt: skip
    if status_out:
        return MessageDirection.UNKNOWN, "messages_direction_only_in_status"
    if notice:
        return MessageDirection.UNKNOWN, _APP_NOTICE
    if owner_said == "no" or (sender and (to_owner or any(w.is_owner(a) for a in recipients))):
        # marked not the owner's: the phone did not send it, so it received it
        return MessageDirection.INCOMING, "direction_derived_from_owner"
    return MessageDirection.UNKNOWN, "direction_unknown"


def _placed(
    direction: MessageDirection, sender: str | None, recipients: list[str], counterpart: str | None
) -> tuple[str | None, list[str]]:
    """Sender and receivers once a top-level SMS's counterpart is placed by the direction."""
    recipients = list(recipients)
    if counterpart is not None:
        if direction is MessageDirection.OUTGOING and counterpart not in recipients:
            recipients.append(counterpart)
        elif direction is MessageDirection.INCOMING and sender is None:
            sender = counterpart
    return sender, recipients


_PENDING_TABLE = "temp.mabillon_owner_pending"
_SEP = "\x1f"  # between account ids in one stashed cell (never in an id)


def stash_owner_pending(w: _Writer) -> None:
    """Move the messages waiting on the phone's own accounts (_OwnerPending) out of memory into
    a temporary table of the import's connection, for an importer that writes as it reads (a
    UFDR): memory then follows one batch, not the package. The case database never holds it."""
    if not w.owner_pending:
        return
    w.conn.execute(
        f"CREATE TABLE IF NOT EXISTS {_PENDING_TABLE} (mid TEXT, tbl TEXT, locator TEXT,"
        " sender TEXT, recipients TEXT, counterpart TEXT, owner_said TEXT, to_owner INTEGER,"
        " status_out INTEGER, direction TEXT, counter TEXT, sms_app TEXT, sms_title TEXT,"
        " sms_out TEXT, sms_in TEXT, owner_named INTEGER, app_slug TEXT, status_in INTEGER,"
        " notice INTEGER)"
    )
    w.conn.executemany(
        f"INSERT INTO {_PENDING_TABLE} VALUES"  # noqa: S608
        " (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        [
            (
                p.mid,
                p.table,
                p.locator,
                p.sender,
                _SEP.join(p.recipients),
                p.counterpart,
                p.owner_said,
                p.to_owner,
                p.status_out,
                p.direction.value,
                p.counter,
                p.sms_app,
                p.sms_title,
                p.sms_out,
                p.sms_in,
                p.owner_named,
                p.app_slug,
                p.status_in,
                p.notice,
            )
            for p in w.owner_pending
        ],  # fmt: skip
    )
    w.owner_pending.clear()


def _all_pending(w: _Writer) -> Iterator[_OwnerPending]:
    yield from w.owner_pending
    stashed = w.conn.execute(
        "SELECT 1 FROM temp.sqlite_master WHERE name = 'mabillon_owner_pending'"
    ).fetchone()
    if stashed is None:
        return
    # read as a stream (the updates below touch other tables only)
    for row in w.conn.execute(f"SELECT * FROM {_PENDING_TABLE}"):  # noqa: S608
        (mid, tbl, loc, sender, recips, counterpart, said, to_owner, status_out, way, counter,
         *sms, named, slug, status_in, notice) = row  # fmt: skip
        yield _OwnerPending(mid, tbl, loc, sender, tuple(r for r in recips.split(_SEP) if r),
                            counterpart, said, bool(to_owner), bool(status_out),
                            MessageDirection(way), counter, *sms, bool(named), slug,
                            bool(status_in), bool(notice))  # fmt: skip


def apply_deferred_owner_marks(w: _Writer) -> None:
    """Give the owner marks of each message that marks its sender not the owner's, unless the
    phone's accounts hold that sender as the owner's (row M2 of docs/ingest/sides.md: the
    record and the phone disagree, so it names no owner). Judged once every record is read,
    against the owners every other mark and UserAccount names and every other such message's
    waiting marks, all at once: no mark given can then make a kept message's sender an owner,
    and where a record sits never changes it (Claude review on #325). Those withheld are
    settled as row M2 (`owner_withheld`). Call before the accounts are written."""
    groups = {key: +marks for key, marks in w.owner_deferred.items()}  # messages still stored
    # how many groups' waiting marks name each account
    giving: Counter[str] = Counter(a for marks in groups.values() for a in {x for x, _i in marks})
    w.owner_withheld = {
        (slug, sender, named)
        for (slug, sender, named), marks in groups.items()
        if (named or slug in w.account_apps)
        and (
            w.is_owner(sender)
            or giving[sender or ""] > any(a == sender for a, _i in marks)  # another group's
        )
    }
    for key, marks in groups.items():
        if key in w.owner_withheld:
            continue
        slug = key[0]
        for aid, ident in marks:
            if ident is not None:
                w.owner_idents.add((slug, ident))
            if aid in w.accounts:
                w.mark_owner(aid)
    w.owner_deferred.clear()


def settle_owner_directions(w: _Writer) -> int:
    """Decide again, with the phone's own accounts every record has named, each message whose
    direction they settle (_OwnerPending), and update the stored rows that change. Call after
    every message is written. Returns the change in the number of receiver rows."""
    net = 0
    for p in _all_pending(w):
        direction, counter = _owner_direction(
            w, p.owner_said, p.to_owner, p.status_out, p.sender, p.recipients,
            p.owner_named, p.app_slug, p.status_in, p.notice,
        )  # fmt: skip
        if p.owner_said == "no" and (p.app_slug, p.sender, p.owner_named) in w.owner_withheld:
            direction, counter = MessageDirection.UNKNOWN, _OWNER_CLASH  # row M2
        same = direction is p.direction and counter == p.counter
        if same and counter not in _SETTLED_LISTED:
            continue
        if w.conn.execute("SELECT 1 FROM messages WHERE id = ?", (p.mid,)).fetchone() is None:
            continue  # a copy dropped as held twice: never stored
        if counter in _SETTLED_LISTED:
            w.flag(w.table_cov[p.table], _SETTLED_LISTED[counter], p.locator)  # rows M7, M2, M12
        if same and counter != _OWNER_CLASH:
            continue
        if counter != p.counter:
            w.cov.counters[p.counter] -= 1
            w.cov.counters[counter] += 1
        sender, recips = _placed(direction, p.sender, list(p.recipients), p.counterpart)
        if counter == _OWNER_CLASH:
            sender, recips = None, []  # the record and the phone's accounts disagree: no side
        w.conn.execute(
            "UPDATE messages SET direction = ?, sender_account_id = ? WHERE id = ?",
            (direction.value, sender, p.mid),
        )
        n = w.conn.total_changes
        w.conn.execute("DELETE FROM message_recipients WHERE message_id = ?", (p.mid,))
        net -= w.conn.total_changes - n
        n = w.conn.total_changes
        w.conn.executemany(
            "INSERT OR IGNORE INTO message_recipients (message_id, account_id) VALUES (?, ?)",
            [(p.mid, a) for a in dict.fromkeys(recips)],
        )
        net += w.conn.total_changes - n
        if p.sms_app is not None:
            _rethread(w, p, direction)
    w.owner_pending.clear()
    w.conn.execute(f"DROP TABLE IF EXISTS {_PENDING_TABLE}")
    return net


def _rethread(w: _Writer, p: _OwnerPending, direction: MessageDirection) -> None:
    """Move a settled top-level SMS to the thread its settled direction gives (its written To
    when sent, its written sender when received), as one read with that direction would be:
    where a record sits never changes its thread either (Claude review on #325). A thread left
    with no message is taken out."""
    key = {MessageDirection.OUTGOING: p.sms_out, MessageDirection.INCOMING: p.sms_in}.get(direction)
    if key is None or p.sms_app is None or forwarded.COPY_STEP in p.locator:
        return  # a message embedded in another stays in its parent's thread (moved with it)
    tid = f"thr:{w.src}:{_slug(p.sms_app)}:{key}"
    (old,) = w.conn.execute("SELECT thread_id FROM messages WHERE id = ?", (p.mid,)).fetchone()
    if old == tid:
        return
    if tid not in w.threads:
        w.threads[tid] = (p.locator, p.sms_app, p.sms_title)
    w.conn.execute(
        "INSERT OR IGNORE INTO threads (id, source_id, locator, device_id, app, title)"
        " VALUES (?, ?, ?, ?, ?, ?)",
        (tid, w.src, *w.threads[tid][:1], w.dev, *w.threads[tid][1:]),
    )
    w.conn.execute("UPDATE messages SET thread_id = ? WHERE id = ?", (tid, p.mid))
    # the copies embedded in it go with it (Claude review on #325: an AXIOM quoted copy)
    step = p.locator + forwarded.COPY_STEP
    w.conn.execute(
        "UPDATE messages SET thread_id = ? WHERE source_id = ? AND thread_id = ?"
        " AND substr(locator, 1, ?) = ?",
        (tid, w.src, old, len(step), step),
    )
    if w.conn.execute("SELECT 1 FROM messages WHERE thread_id = ?", (old,)).fetchone() is None:
        w.conn.execute("DELETE FROM threads WHERE id = ?", (old,))
        w.threads.pop(old, None)


def _side_account(
    w: _Writer, app: str, p: Party, locator: str, scope: str,
    disagree: bool, defer: bool, deferred: list[tuple[str, str | None]],
) -> str:  # fmt: skip
    """The account of a message's side: with no owner mark when the record contradicts itself,
    its owner mark held back (`deferred`) when the record marks its sender not the owner's
    (row M2, apply_deferred_owner_marks)."""
    if disagree or (defer and p.owner):
        aid = w.account(app, replace(p, owner=False), locator, scope)
        if defer and p.owner:
            deferred.append((aid, p.identifier))
        return aid
    return w.account(app, p, locator, scope)


def named_once(to: list[Party], app: str) -> list[Party]:
    """A message's receivers, but for one a further To column gives by name alone (or by a number
    read as a name) that another names with an identifier: one receiver, not two (the record is
    listed). A name of which one only carries the owner's mark stays: which of the two is the
    owner is not known."""

    def again(p: Party) -> bool:
        return p.identifier is None and any(
            q.identifier is not None
            and None not in (p.cell, q.cell)
            and not _one_cell(p, q)
            and (plain_name(p.name) == plain_name(q.name) or _one_number(p, q, app))
            and p.owner == q.owner
            for q in to
        )

    return [p for p in to if not again(p)]


def _messages(
    w: _Writer, kind: RecordKind, rows: list[Row], tctx: TimeContext, app_hint: str | None
) -> None:
    cov = w.cov
    tc = tctx.tc
    for r in rows:
        app = _app(r, app_hint or ("SMS" if kind is RecordKind.SMS else "unknown"))
        senders = r.parties("from")
        to_parties = named_once(r.parties("to"), app)
        participants = r.parties("participants")
        counterpart = named_once(r.parties("parties"), app)
        aside = r.left_aside()
        if theirs := [p for p in counterpart if not p.owner]:
            if unsurely(theirs) or (all(p.further for p in theirs) and two_people(theirs, app)):
                # a Phone Number that names no one, beside a column that names someone unsurely, or
                # several people of whom a text stores one: the other side stays empty
                aside += theirs
                counterpart = [p for p in counterpart if not p.further]
        first = next((p for p in theirs if not p.further), None)
        several = False  # whether the text names someone it is not read with (text_names_several)
        if (
            first is not None
            and senders
            and all(p.further and not p.owner for p in senders)
            and not any(_one_party(p, first, app) for p in senders)
            and stated_message_direction(r)[0] is MessageDirection.INCOMING
        ):
            # a From that only a further column gives, beside the other side's number in the first:
            # the number stays the sender, as where it stands alone. No account is made of the From
            senders = []
            several = True
        owner_acct_parties = r.parties("owner_account")

        # thread key
        if kind is RecordKind.CHATS:
            chat_key = r.text("chat_id")
            if chat_key is None and not participants and r.text("chat_record"):
                # one chat record with no id and no members (a UFDR's iOS Threema chat): its
                # messages are one thread, keyed by the chat record's place in the package
                chat_key = f"chat_record:{r.text('chat_record')}"
                cov.counters["threads_keyed_by_chat_record"] += 1
            if chat_key is None:
                ids = sorted(
                    {
                        p.identifier or f"name:{p.name}"
                        for p in (participants or thread_parties(senders, to_parties, app))
                    }
                )
                chat_key = "participants:" + "|".join(ids) if ids else f"row:{r.locator}"
                cov.counters["threads_keyed_by_participants"] += 1
        else:
            chat_key = None
        scope = chat_key or f"row:{r.locator}"

        for p in owner_acct_parties:
            w.account(app, replace(p, owner=True), r.locator, scope)
        if aside:  # listed, and no account made of one: a check would read them as not on it
            w.flag(tc, "side_named_unsurely", r.locator)

        # the record's statements about its sides disagree: stored with direction unknown and
        # no side, each party's account still recorded (docs/ingest/sides.md)
        why = message_sides_disagree(r, app, _slug(app) in w.account_apps)
        disagree = why is not None
        owner_said = sender_owner(r, app)
        # a record marking its sender not the owner's gives its other owner marks only if the
        # phone's accounts do not hold that sender as the owner's (row M2), known once every
        # record is read: they wait (apply_deferred_owner_marks; Claude review on #325)
        defer = not disagree and owner_said == "no"
        deferred: list[tuple[str, str | None]] = []
        held = (disagree, defer, deferred)
        no_side: set[str] = set()  # everyone the From, To and Phone Number name
        if senders:
            # a record that contradicts itself gives no owner mark (overseer, 2026-12-16)
            first = replace(senders[0], owner=False) if disagree else senders[0]
            sender_id = w.account(app, first, r.locator, scope)
            for p in senders[1:]:
                # every sender named stays in the case when none is stored as the sender, and
                # so does another name the one sender is written with
                if disagree or _one_party(p, senders[0], app):
                    said = replace(p, owner=p.owner and not disagree)
                    no_side.add(w.account(app, said, r.locator, scope, beside=True))
                    if p.owner and not disagree and defer:
                        deferred.append((sender_id, None))
                    elif p.owner and not disagree:  # the mark is the sender's, however written
                        w.mark_owner(sender_id)
        else:
            sender_id = None
        if senders and not disagree and _others_left_out(senders, app):
            cov.counters["messages_with_multiple_senders_first_kept"] += 1

        if to_parties:
            recips = to_parties
        elif r.written("to"):
            # The record writes a To that names no one Mabillon can read (the phone owner's mark
            # with no identifier): its receivers are stated but not known, so none are stored
            # and the checks hold the message open as possibly to anyone. Never the chat's
            # other members instead: in a two-person chat that is the sender again (F1 of the
            # scored import check, 2026-12-16). The owner's mark still says the phone received
            # it, for the direction below.
            recips = []
            cov.counters["recipients_written_without_identifier"] += 1
            # the chat's members are not its receivers, but their owner marks still name the
            # phone's own accounts, as when they were read as receivers
            for p in participants if not disagree else ():
                if p.owner and p.identifier and not (senders and same_party(p, senders[0], app)):
                    aid = f"acct:{w.src}:{_slug(app)}:{p.identifier}"
                    if defer:
                        deferred.append((aid, p.identifier))
                        continue
                    w.owner_idents.add((_slug(app), p.identifier))
                    if aid in w.accounts:
                        w.mark_owner(aid)
        elif participants and senders:
            s = senders[0]
            recips = []
            # a record whose statements disagree gives no owner mark from the member that is
            # its sender (overseer's ruling, 2026-12-16)
            # someone else its one From cell names, whose message this is not, is read as before
            named = [x for x in senders if disagree or _one_party(x, s, app)]
            for p in participants:
                if not any(_one_party(p, x, app) for x in named):
                    recips.append(p)
                elif p.identifier == s.identifier and (p.identifier or p.name == s.name):
                    # the sender's own account: its name and owner mark are kept, as before
                    _side_account(w, app, p, r.locator, scope, *held)
                elif p.owner and sender_id is not None and not disagree and _one_party(p, s, app):
                    # the same number or name written another way, marked as the owner's
                    if defer:
                        deferred.append((sender_id, None))
                    else:
                        w.mark_owner(sender_id)
                else:
                    # the sender written another way, or named by a further From alone: no
                    # receiver, but the member, its number and its name stay in the case
                    _side_account(w, app, p, r.locator, scope, *held)
            cov.counters["recipients_from_participants"] += 1
        else:
            recips = []
        # the phone received it when a receiver it writes carries the owner's mark, stored or not
        to_owner = r.marked_owner("to")
        recip_ids = [_side_account(w, app, p, r.locator, scope, *held) for p in recips]

        direction, unmapped = stated_message_direction(r)
        if unmapped:
            cov.unmapped_direction_values[unmapped] += 1
        # a UFDR says whether the record or its chat marks anyone as the owner; another format
        # gives no "not the owner" mark, so it never needs it
        owner_named = r.text("owner_named") == "yes" or r.text("sender_owner") is None
        written_sender, written_recips = sender_id, tuple(recip_ids)
        no_side |= {*([sender_id] if sender_id else []), *recip_ids}
        way = direction  # as the record states it
        alone = not disagree and direction is not None and status_only(r)
        notice = app_notice(senders)
        status_out = alone and direction is MessageDirection.OUTGOING
        pending: tuple[MessageDirection, str] | None = None
        # what a record says of a draft holds whatever its sides say; where they do not agree, no
        # side shows it was received either
        unsent = (
            unread_states(r)[0] or (_both_ways(r) if why == _WAYS_DISAGREE else [])
            if disagree
            else not_shown_as_sent(r, direction, owner_said, to_owner)
        )
        if unsent:
            cov.counters["messages_not_shown_as_sent"] += 1
            if why != _WAYS_DISAGREE or unread_states(r)[0]:  # else its own flag says it
                w.flag(tc, "not_shown_as_sent", r.locator)
        if not disagree and not unsent and unread_states(r)[0]:
            w.flag(tc, "status_not_read", r.locator)
        if disagree:
            # the package contradicts itself on who sent it or which way it went: direction
            # unknown, and neither side stored (overseer's ruling, 2026-12-16)
            direction = MessageDirection.UNKNOWN
            cov.counters[f"messages_{why}"] += 1
            if not w.lists_message_sides:  # a UFDR lists it as it reads it (_flag_sides)
                w.flag(tc, why, r.locator)
            sender_id, recip_ids = None, []
        elif unsent:
            # row MU: nobody is stored as having sent it, whoever wrote it; its receivers stay
            direction, sender_id = MessageDirection.UNKNOWN, None
        elif direction is None or alone:
            # rows M7, M8, M11-M14: the phone's own accounts settle it, decided again once
            # every record is read (settle_owner_directions); a Status alone saying received
            # too, beside a receiver the owner's (Claude review on #325)
            direction, counter = _owner_direction(
                w, owner_said, to_owner, status_out, sender_id, recip_ids,
                owner_named, _slug(app), alone and not status_out, notice,
            )  # fmt: skip
            cov.counters[counter] += 1
            pending = (direction, counter)
        else:
            cov.counters["direction_stated"] += 1
        base_sender, base_recips = sender_id, list(recip_ids)
        counterpart_id: str | None = None

        sms_keys: tuple[str, str | None, str, str] | None = None
        named_beside = counterpart
        if kind is RecordKind.SMS:
            asides = [p for p in named_beside if not p.owner]
            if (
                asides
                and asides[0].further
                and senders
                and direction is not MessageDirection.OUTGOING
                and not any(_one_party(asides[0], x, app) for x in (*senders, *to_parties))
            ):
                # beside the sender the From gives, someone only a further column names is on no
                # side: listed, with no account, or a check would read them as not on the record.
                # Its conversation is the sender's, as if that column were not there
                several, counterpart = True, []
            other = counterpart or (
                to_parties if direction is MessageDirection.OUTGOING else senders
            )
            other = [p for p in other if not p.owner]
            if not other and not counterpart and direction is not MessageDirection.INCOMING:
                # a direction not known when read (row M7 waiting on the owner's accounts, or
                # no side): grouped by the written To when no sender is written (Claude review
                # on #325: a Status-only SMS with no From went to a thread of its own)
                other = [p for p in to_parties if not p.owner]
            if not counterpart:
                # the keys a direction settled after the last record gives (_rethread)
                title0 = r.text("chat_name") or r.text("participants")
                out_key, in_key = _sms_key(to_parties, r.locator), _sms_key(senders, r.locator)
                sms_keys = (app, title0, out_key, in_key)
            if other:
                p = other[0]
                chat_key = "sms:" + (p.identifier or f"name:{p.name}")
                if p.identifier is None:
                    chat_key = f"sms:row:{r.locator}"  # name-only counterpart: no grouping
                if counterpart:
                    if any(
                        not any(_one_party(q, x, app) for x in (p, *senders, *to_parties))
                        for q in other[1:]
                    ):
                        # who sent it, and who else received it, is not read (its own change)
                        several = True
                    counterpart_id = w.account(app, p, r.locator, scope)
                    sender_id, recip_ids = _placed(direction, sender_id, recip_ids, counterpart_id)
            else:
                chat_key = f"row:{r.locator}"
        if several:
            w.flag(tc, "text_names_several", r.locator)

        title = r.text("chat_name") or r.text("participants")
        tid = w.thread(app, chat_key, r.locator, title)
        ts = _row_time(r, tctx, cov)
        mid = f"msg:{w.src}:{r.locator}"
        if unsent:
            cov.not_sent[mid] = [[f, plain_state(v)] for f, v in unsent]
        others = frozenset(  # the owner's own party is no counterpart (Claude review, #325)
            party_key(p.identifier, app) or f"name:{p.name}" for p in named_beside if not p.owner
        )
        if (why == _SIDES_TWICE or (why and r.sides_repeated())) and (counterpart_id or no_side):
            # sent by no one, or to no one, that it names: a check holds it open beside anyone
            whole = (written_sender or (counterpart_id and way is MessageDirection.INCOMING)) and (
                written_recips or (counterpart_id and way is MessageDirection.OUTGOING)
            )
            cov.no_side[mid] = sorted(
                {
                    *no_side,
                    *([counterpart_id] if counterpart_id else []),
                    *(() if whole else (UNREAD,)),
                }
            )
        if w.keeps_copy_sig and others:
            w.copy_others[mid] = others
        if w.keeps_copy_sig and (disagree or unsent or pending is not None):
            # a copy is matched on what the record states, not on a side or direction stored
            # before every record is read, or left out because the record contradicts itself
            # (with its role-less parties: two SMS to different numbers are two messages)
            w.copy_sig[mid] = (written_sender, written_recips, stated_message_direction(r)[0],
                               status_only(r), owner_said, to_owner, disagree, others,
                               owner_named, _slug(app), repr(unsent))  # fmt: skip
        if deferred:
            dkey = (_slug(app), base_sender, owner_named)
            w.owner_deferred.setdefault(dkey, Counter()).update(deferred)
            if w.deferred_journal is not None:
                w.deferred_journal.append((dkey, tuple(deferred)))
        if pending is not None:
            w.table_cov.setdefault(tc.name, tc)
            w.owner_pending.append(_OwnerPending(
                mid, tc.name, r.locator, base_sender, tuple(base_recips), counterpart_id,
                owner_said, to_owner, status_out, *pending,
                *(sms_keys or (None, None, None, None)), owner_named, _slug(app),
                alone and not status_out, notice))  # fmt: skip
        service, disagree_service = stated_service(r, app)
        if service is not None:
            w.message_services.append((mid, service[0].value, service[1]))
        elif disagree_service:
            w.flag(tc, "service_columns_disagree", r.locator)
        elif service_unread(r, app):
            w.flag(tc, "service_not_read", r.locator)
        if r.locator in tc.numbered_copies:
            cov.numbered_copy_records.append(mid)
        if is_forwarded_label(r.text("label")):
            cov.forwarded_records.setdefault("forwarded", []).append(mid)
            cov.counters["messages_marked_forwarded"] += 1
            tc.flag_counts["forwarded"] += 1
            _listed(tc.flagged_locators, "forwarded", r.locator)
        body, two_bodies = _row_body(r)
        if two_bodies:
            w.flag(tc, "body_written_twice", r.locator)
        if _time_unsure(r, tctx) or written_twice(
            r, app, senders if why != _SIDES_TWICE else [], why != "direction_columns_disagree"
        ):
            w.flag(tc, "field_written_twice", r.locator)
        if any(len(t) >= EXCEL_CELL_LIMIT for t in body.split(TEXTS_APART)):
            cov.counters["bodies_at_excel_cell_limit"] += 1
            _listed(tc.flagged_locators, "body_at_excel_cell_limit", r.locator)
        w.messages.append(
            (
                mid,
                w.src,
                r.locator,
                tid,
                sender_id,
                direction.value,
                *_ts_cols(ts),
                body,
                _db_bool(_deleted(r, cov)),
                1 if r.text("tag") else None,  # examiner tag; blank means not stated
            )
        )
        w.recipients.extend((mid, a) for a in dict.fromkeys(recip_ids))
        n_before = len(w.attachments)
        n = 0
        for col in r.attachment_cols:
            name = text(r.cells[col]) if col < len(r.cells) else None
            for fname in (name or "").splitlines():
                if fname.strip():
                    n += 1
                    w.attachments.append(
                        (f"att:{w.src}:{r.locator}:{n}", w.src, r.locator, mid, fname.strip())
                    )
        if not body.strip() and len(w.attachments) == n_before:
            cov.counters["messages_without_body_or_attachment"] += 1
            _listed(tc.flagged_locators, "no_body_or_attachment", r.locator)


# Between two texts of one record: a line of its own with a bar, as between two times, so that no
# quotation matches words that run from one text into the next.


def _row_body(row: Row) -> tuple[str, bool]:
    """A message's text exactly as written, and whether the record writes two that differ: both
    are then kept, one under the other in the order written with a bar between them, so neither
    is lost to a search or hidden from the reader."""
    bodies = [body_text(c) for c in row.every("body")]
    if len({row.compared(b) for b in bodies}) > 1:
        return TEXTS_APART.join(bodies), True
    return (bodies[0] if bodies else body_text(row.get("body"))), False


def call_places(
    frm: list[Party], to: list[Party], parties: list[Party], lead: list[Party],
    direction: CallDirection,
) -> tuple[list[Party], list[Party], list[Party]]:  # fmt: skip
    """A call's callers, its callees and its parties with no role, of whom none is on a side yet.
    `lead`: the Parties the field read first gives."""
    callers = [*frm, *(p for p in parties if p.role == "from")]
    callees = [*to, *(p for p in parties if p.role == "to")]
    unroled = [p for p in parties if p.role is None]
    columns = any(not p.further for p in (*frm, *to))
    if (callers or callees) and not columns and lead and all(p.role is None for p in lead):
        # a Phone Number, say, beside a further To or a Parties column that gives roles: the
        # number is the other side of the phone's, and the one stored, as where it stands alone
        # (rows C8 to C11); with no direction, its side is not known, and none is stored
        placed = sides_by_direction(lead, direction)
        callers, callees = ([*placed[0], *callers], [*placed[1], *callees]) if placed else ([], [])
    return callers, callees, unroled


def sides_by_direction(
    unroled: list[Party], direction: CallDirection
) -> tuple[list[Party], list[Party]] | None:
    """The callers and callees among a call's parties with no role (rows C8 to C11 of
    docs/ingest/sides.md), None when no direction is stated. Where the phone's owner is marked
    among them (UFDR Role General), the owner placed an outgoing call and the others received it
    (G1 of the scored import check); with none marked, all are the other side."""
    owners = [p for p in unroled if p.owner]
    others = [p for p in unroled if not p.owner]
    if direction is CallDirection.OUTGOING:
        return owners, others
    if direction in (CallDirection.INCOMING, CallDirection.MISSED):
        return others, owners
    return None


def _calls(w: _Writer, rows: list[Row], tctx: TimeContext, app_hint: str | None) -> None:
    cov = w.cov
    for r in rows:
        app = _app(r, app_hint or "unknown")
        scope = f"row:{r.locator}"
        direction, unmapped = stated_call_direction(r)
        if unmapped:
            cov.unmapped_direction_values[unmapped] += 1
        columns_disagree = direction is CallDirection.UNKNOWN and call_columns_disagree(r)
        if direction is CallDirection.UNKNOWN and not_put_through(r):
            cov.counters["incoming_calls_blocked_or_sent_elsewhere"] += 1
        elif columns_disagree:
            # e.g. Direction Outgoing with Type Incoming, or Missed with Status Established
            cov.counters["calls_direction_columns_disagree"] += 1
        elif direction is CallDirection.UNKNOWN and unmapped:
            # stated Incoming, with a status or type not read as connected
            cov.counters["incoming_calls_status_not_read"] += 1
        direction = direction or CallDirection.UNKNOWN
        parties = r.named("parties")
        name = r.text("name")
        nameless = all(p.name is None for p in parties)
        alone = len(r.lead(parties)) == 1 and parties[0].name is None
        if name and (alone or (parties and nameless and not two_people(parties, calls_app(app)))):
            parties = [replace(parties[0], name=name), *parties[1:]]
        # a party only a further field names gets its name from a later record that gives one
        more = r.further_parties()
        written = (r.named("from"), r.named("to"), parties)
        frm, to, unroled = call_places(*written, r.lead(parties), direction)
        unplaced = [p for p in unroled if not p.owner and not any(p is q for q in (*frm, *to))]
        if any(unsurely(s, unplaced) for s in ((frm, to) if frm or to else (unplaced,))):
            # the call is read by its first fields alone, as if the further ones were not there.
            # No account is made of one they name: a check would read them as not on the call
            w.flag(tctx.tc, "side_named_unsurely", r.locator)
            firsts = [[p for p in ps if not p.further] for ps in written]
            frm, to, unroled = call_places(*firsts, firsts[2], direction)
        # someone on a side whom the first fields leave out and a further one gives
        filled = any(p.further for side in (frm, to) for p in side)
        frm, to = identified_first(frm), identified_first(to)
        callers = list(frm)  # as the record writes them
        # UserAccounts are read before any call (a UFDR reads them first; Excel and AXIOM
        # write no "not the owner" mark), so this is the same wherever the call sits
        why = call_sides_disagree(
            direction, frm, to, unroled, columns_disagree, _slug(app) in w.account_apps,
            # only a call the phone placed cannot have two callers: any other is read by row C13
            sides_written_twice(
                r, frm if direction is CallDirection.OUTGOING else [], calls_app(app)
            )
            or any(marked_both_ways(side, calls_app(app)) for side in (frm, to, unroled)),
        )  # fmt: skip
        unattributed = False
        if why is not None:
            # the record contradicts itself on who called whom: direction unknown, no side
            # stored, each party's account recorded with no owner mark (docs/ingest/sides.md)
            if why != "direction_columns_disagree":  # counted above, with its values
                cov.counters[f"calls_{why}"] += 1
            w.flag(tctx.tc, "call_sides_disagree", r.locator)
            # a caller or callee it does not name is the phone's owner where its direction says so
            # (the checks read it that way), and may be anyone where it does not
            placed = (frm, to) if frm or to else sides_by_direction(unroled, direction)
            whole = placed is None or (
                (placed[0] or direction is CallDirection.OUTGOING)
                and (placed[1] or direction in (CallDirection.INCOMING, CallDirection.MISSED))
            )
            direction = CallDirection.UNKNOWN
            named = {
                w.account(app, replace(p, owner=False), r.locator, scope, beside=True)
                for side in (frm, to, unroled)
                for p in side
            }
            if (why == _SIDES_TWICE or r.sides_repeated()) and named:
                cov.no_side[f"call:{w.src}:{r.locator}"] = sorted(
                    named if whole else {*named, UNREAD}
                )
            frm, to, unattributed = [], [], True
        elif unroled and not frm and not to:
            sides = sides_by_direction(unroled, direction)
            if sides is not None:
                frm, to = sides
            else:
                named = {w.account(app, p, r.locator, scope) for p in unroled} | {
                    w.account(app, replace(p, owner=False), r.locator, scope, beside=True)
                    for ps in written
                    for p in ps
                    if not any(p is q for q in unroled)
                }
                if r.sides_repeated():
                    cov.no_side[f"call:{w.src}:{r.locator}"] = sorted(named)
                cov.counters["calls_party_unattributed"] += 1
                w.flag(tctx.tc, "call_party_unattributed", r.locator)
                unattributed = True
        # one with no role, where only a further field gives a side: they may be on either
        loose = _once([p for p in unroled if filled and why is None and not p.owner
                       and not any(_one_party(p, q, calls_app(app)) for q in (*frm, *to))],
                      calls_app(app))  # fmt: skip
        several = any(two_people(side, calls_app(app)) for side in (frm, to))
        if several or loose:
            # e.g. a group call, or a name in one To and a number in another: a call stores one
            # party on each side, the first. Each one's account is recorded and listed with the
            # call, so no check reads the others as not on it (row C13); one who may be on either
            # side is listed on both
            w.flag(tctx.tc, "call_side_names_several", r.locator)
            cov.several_on_a_side[f"call:{w.src}:{r.locator}"] = {
                name: sorted(
                    {w.account(app, p, r.locator, scope, more or p is not side[0]) for p in side}
                    | {w.account(app, p, r.locator, scope, beside=True) for p in loose}
                    # one who may be on either side does not make an empty side whole
                    | ({UNREAD} if loose and not side else set())
                )
                for name, side in (("callers", frm), ("callees", to))
            }
        from_id, to_id = (
            w.account(app, _in_full(side, calls_app(app)), r.locator, scope, more) if side else None
            for side in (frm, to)
        )
        if from_id is None and to_id is None and not unattributed:
            # No caller or callee at all (an iOS Teams call with no Party element): kept, but no
            # check can tie it to anyone, so the expert is told (overseer 12-15).
            cov.counters["calls_with_no_party"] += 1
        if any(side and _others_left_out(side, calls_app(app)) for side in (frm, to)):
            cov.counters["calls_with_extra_parties_dropped"] += 1
        kind, disagree_kind = stated_call_kind(r, app)
        if kind is not None:
            w.call_kinds.append((f"call:{w.src}:{r.locator}", kind[0].value, kind[1]))
        elif disagree_kind:
            w.flag(tctx.tc, "call_kind_columns_disagree", r.locator)
        elif call_kind_unread(r):
            w.flag(tctx.tc, "call_kind_not_read", r.locator)
        ts = _row_time(r, tctx, cov)
        duration, two_durations, beside_unread = _row_duration(r)
        if two_durations:
            w.flag(tctx.tc, "duration_written_twice", r.locator)
            above = all((parse_duration(c) or 0) > 0 for c in r.every("duration"))
            cov.two_lengths.setdefault("answered" if above else "open", []).append(
                f"call:{w.src}:{r.locator}"
            )
            seconds = (parse_duration(c) for c in r.every("duration"))
            cov.lengths_written[f"call:{w.src}:{r.locator}"] = list(
                dict.fromkeys(f"{s} s" for s in seconds if s is not None)
            )
        if (
            _time_unsure(r, tctx)
            or beside_unread
            or written_twice(r, calls_app(app), [] if several or why else callers, direction=False)
        ):
            w.flag(tctx.tc, "field_written_twice", r.locator)
        w.calls.append(
            (
                f"call:{w.src}:{r.locator}",
                w.src,
                r.locator,
                w.dev,
                app,
                from_id,
                to_id,
                direction.value,
                *_ts_cols(ts),
                duration,
                _db_bool(_deleted(r, cov)),
            )
        )


def _entry_values(cell: Cell) -> list[str]:
    """Identifiers from a multi-line cell. 'Phone-Mobile: +15551230001' gives '+15551230001';
    a line without a 'Label:' prefix is kept whole."""
    t = text(cell)
    if t is None:
        return []
    out = []
    for line in (ln.strip() for ln in t.splitlines()):
        if not line:
            continue
        label, sep, value = line.partition(":")
        if sep and value.strip() and re.fullmatch(r"[A-Za-z][A-Za-z \-_]*", label):
            if label.lower() not in ("http", "https", "mailto", "tel"):
                line = value.strip()
        out.append(line)
    return out


def _contacts(w: _Writer, rows: list[Row]) -> None:
    for r in rows:
        name = r.text("name")
        idents: list[str] = []
        for f in ("entries", "phone", "email", "username"):
            idents.extend(_entry_values(r.get(f)))
        idents = list(dict.fromkeys(idents))
        if not idents:
            idents = [""]
            w.cov.counters["contacts_without_identifier"] += 1
        for n, ident in enumerate(idents, start=1):
            w.contacts.append(
                (f"contact:{w.src}:{r.locator}#{n}", w.src, r.locator, w.dev, name, ident)
            )


def _accounts(w: _Writer, rows: list[Row], tc: TableCoverage, app_hint: str | None) -> None:
    for r in rows:
        app = _app(r, app_hint or "unknown")
        idents = _entry_values(r.get("username")) or _entry_values(r.get("entries"))
        if not idents:
            tc.rows_skipped["account_without_identifier"] += 1
            tc.rows_imported -= 1
            continue
        aid = w.account(app, Party(idents[0], r.text("name"), True, None), r.locator, "")
        w.owner_idents.add((_slug(app), idents[0]))
        w.account_apps.add(_slug(app))
        w.mark_owner(aid)


KIND_ORDER = [RecordKind.ACCOUNTS, RecordKind.CONTACTS, RecordKind.CHATS, RecordKind.SMS,
              RecordKind.CALLS]  # fmt: skip


def default_source_id(sf: SourceFile) -> str:
    """The file stem (`item1.xlsx` -> `item1`) when it is a plain token, else `src_<sha12>`."""
    stem = sf.path.stem
    if re.fullmatch(r"[A-Za-z0-9_\-]{1,64}", stem):
        return stem
    return f"src_{sf.sha256[:12]}"


def _fill_merges(table: RawTable, hidx: int, hm: HeaderMap, tc: TableCoverage) -> None:
    """Copy a merged cell's value down its range, for columns that label a group of rows (chat,
    sender, app). Other merged columns are left blank and named in coverage."""
    by_col = {i: f for f, i in hm.fields.items()}
    headers = table.rows[hidx][1]
    for mg in table.merges:
        if mg.last_row <= hidx or mg.last_row == mg.first_row:
            continue  # header rows, or a merge across columns only
        top = table.rows[mg.first_row][1]
        value = top[mg.first_col] if mg.first_col < len(top) else None
        f = by_col.get(mg.first_col)
        if value is None or (isinstance(value, str) and not value.strip()):
            continue  # an empty merged cell: there is nothing to copy or lose
        if (f or "").split("#", 1)[0] in FILLABLE_FIELDS and mg.first_row >= hidx + 1:
            for r in range(mg.first_row + 1, mg.last_row + 1):
                cells = table.rows[r][1]
                if mg.first_col < len(cells) and cells[mg.first_col] is None:
                    cells[mg.first_col] = value
                    tc.merged_cells_filled += 1
        elif mg.first_row >= hidx + 1:
            name = str(headers[mg.first_col]).strip() if mg.first_col < len(headers) else "?"
            if name not in tc.merged_columns_not_filled:
                tc.merged_columns_not_filled.append(name)


def _header_like(cells: list[Cell]) -> bool:
    """Two or more filled cells, every one a known column name."""
    vals = [c for c in cells if text(c) is not None]
    return len(vals) >= 2 and all(isinstance(c, str) and known_header(c) for c in vals)


# Physical Analyzer numbers a record it lists again '3(1)' after '3': in a rooted Android
# extraction the same database is read twice, at its own path and under /sbin/.magisk/mirror/.
NUMBERED_COPIES_KEY = "numbered_copy_records"
# calls whose record writes two different lengths: `answered`, both above 0, and `open`
TWO_LENGTHS_KEY = "calls_with_two_lengths"
# calls whose record names several callers or several callees, of whom the first is stored, and the
# accounts of everyone the record names on each side: {call id: {callers: [...], callees: [...]}},
# each written as a code (core/ingest/account_codes.py)
SEVERAL_ON_A_SIDE_KEY = "calls_naming_several_on_a_side"
# messages and calls stored with no side because the record writes two senders or callers, or one
# party in two ways (rows M1', C1'), or writes a side or its direction more than once and its
# statements disagree, and the accounts of everyone its From and To name, as codes, with UNREAD
# where it names no sender or no receiver
NO_SIDE_KEY = "records_with_sides_written_twice"
# stands in either list for someone on the record whom Mabillon could not read. It is no account, so
# the checks hold the record open beside anyone (`naming_both`, `calls_also_naming`)
UNREAD = "someone who could not be read from it"
# call id -> each length it writes, of which none is stored
LENGTHS_WRITTEN_KEY = "call_lengths_written"
# message id -> each [column, value] by which its record does not show it was sent (row MU); []
# where the source has no column that says whether a message was sent
NOT_SENT_KEY = "messages_not_shown_as_sent"
# what Android writes as an MMS's From where the phone's own line belongs
PHONES_LINE = "insert-address-token"
# messages stored with no direction and no sender whose record does name a sender (an MMS)
NAMES_A_SENDER_KEY = "messages_with_no_direction_that_name_a_sender"
# messages whose source writes one receiver and may have left others out (ALEAPP's sent MMS)
MORE_RECEIVERS_KEY = "messages_that_may_have_more_receivers"
# A source that imported only some apps' records (LEAPP output, core/ingest/leapp.py) lists the
# apps whose records it read in full under this key, and the absence check treats every other app,
# and a search on every channel, as not covered by that source.
APPS_READ_KEY = "apps_read_in_full"
_COPY_NUMBER_RE = re.compile(r"^(\d+)\s*\(\d+\)$")


def _flag_numbered_copies(rows: list[Row], header_norms: list[str], tc: TableCoverage) -> None:
    """List rows numbered as a further copy of another row in the table. Each stays a record
    of its own: whether two rows are one message is the expert's call, never Mabillon's."""
    col = next((i for i, h in enumerate(header_norms) if h == "#"), None)
    if col is None:
        return
    numbers = {text(r.cells[col]) for r in rows if col < len(r.cells)}
    for r in rows:
        m = _COPY_NUMBER_RE.match(text(r.cells[col]) or "") if col < len(r.cells) else None
        if m and m.group(1) in numbers:
            tc.flag_counts["numbered_as_copy"] += 1
            tc.numbered_copies.add(r.locator)
            _listed(tc.flagged_locators, "numbered_as_copy", r.locator)


def _table_rows(
    table: RawTable, cov: Coverage
) -> tuple[RecordKind, list[Row], DateOrder, HeaderMap, TableCoverage, RawTable] | None:
    tc = TableCoverage(name=table.name, kind=table.kind_hint)
    found = find_header(table)
    if found is None:
        cov.not_imported.append(
            {
                "name": table.name,
                "reason": header_problem(table),
                "rows": sum(1 for _l, c in table.rows if any(text(x) is not None for x in c)),
                "columns": header_preview(table),
            }
        )
        return None
    rkind, hidx = found
    tc.kind = rkind.value
    tc.app_from_title = table.app_hint
    tc.header_notes = list(table.header_notes)
    hloc, headers = table.rows[hidx]
    tc.header_locator = hloc
    hm = map_headers(rkind, headers)
    tc.unknown_columns = hm.unknown
    tc.duplicate_columns = [
        {"column": col, "field": f, "used": str(headers[hm.fields[hm.against.get(i, f)]]).strip()}
        # read for the service or kind alone (_EVERY_COLUMN), as coverage says
        | ({"read_for": "kind"} if col in hm.beside else {})
        | ({"read_for": "compare"} if i in hm.compared else {})
        for col, f, i in hm.duplicates
    ]
    tc.header_offsets = {str(headers[hm.fields[f]]).strip(): o for f, o in hm.offsets.items()}
    tc.header_zone_names = {
        str(headers[hm.fields[f]]).strip(): q
        for f, q in hm.qualifiers.items()
        if not is_date_format(q)
    }
    expected = {"deleted", "app"} | (
        {"ts"} if rkind not in (RecordKind.CONTACTS, RecordKind.ACCOUNTS) else set()
    )
    has_time = _has_time(hm)
    tc.absent_fields = sorted(
        f
        for f in expected
        if f not in hm.fields
        and not (f == "ts" and has_time)
        and not (f == "app" and table.app_hint)
    )
    tc.missing_key_fields = missing_key_fields(rkind, hm)
    _fill_merges(table, hidx, hm, tc)
    rows: list[Row] = []
    header_norms = [norm(h) for h in headers]
    h0 = next((i for i, h in enumerate(headers) if text(h) is not None), 0)
    for loc, cells in table.rows[hidx + 1 :]:
        tc.rows_read += 1
        row = Row(loc, cells, hm.fields, hm.attachments, table.reflowed)
        if row.empty():
            tc.rows_skipped["empty"] += 1
            continue
        first = cells[h0] if h0 < len(cells) else None
        if (
            isinstance(first, str)
            and norm(first) == header_norms[h0]
            and [norm(c) for c in cells] == header_norms
        ):
            tc.rows_skipped["repeated_header"] += 1
            continue
        if _header_like(cells):
            # A second header row Mabillon could not join (a group name over its columns).
            tc.rows_skipped["header_like_row"] += 1
            _listed(tc.skipped_locators, "header_like_row", loc)
            continue
        if row.empty_in_known_columns():
            # Not a record Mabillon can read: a footer ('Total: 45'), a sub-heading, or values only
            # in columns it does not know. Listed so the expert can open the row.
            tc.rows_skipped["no_values_in_known_columns"] += 1
            _listed(tc.skipped_locators, "no_values_in_known_columns", loc)
            continue
        rows.append(row)
    tc.rows_imported = len(rows)
    _flag_numbered_copies(rows, header_norms, tc)
    order = DateOrder()
    for v in _raw_time_values(rows):
        order.observe(v)
    cov.tables.append(tc)
    return rkind, rows, order, hm, tc, table


def write_report(
    conn: sqlite3.Connection,
    sf: SourceFile,
    kind: SourceKind,
    importer_name: str,
    source_id: str | None,
    imported_at: datetime,
    report: ReportInput,
    date_order: str | None = None,
) -> Source:
    """Write a parsed report as canonical rows, one source_coverage row and one coverage entry
    in the audit log, in one transaction.

    `date_order` ('mdy' or 'dmy') is the day/month order a person stated at import, from the
    report's date format. Without it, the order comes only from values that decide it."""
    if date_order not in (None, "mdy", "dmy"):
        raise ValueError(f"date_order must be 'mdy' or 'dmy', not {date_order!r}")
    src = source_id or default_source_id(sf)
    if conn.execute("SELECT 1 FROM sources WHERE id = ?", (src,)).fetchone():
        raise ValueError(f"source {src} is already in this case database")
    cov = report.coverage
    summary = report.summary
    tz_raw = summary_field(summary, "time_zone")
    rep_off = fixed_report_offset(tz_raw)
    if tz_raw is not None and rep_off is None:
        cov.notes.append(
            f"Report time zone {tz_raw!r} is not a fixed UTC offset; it was not applied to "
            "times that lack their own offset."
        )

    # Parse tables into rows grouped by kind. Day/month order is decided per table from the
    # values that disambiguate; a table with none borrows the order the rest of the report
    # shows (one report, one date format). With no deciding value anywhere, ambiguous dates
    # stay unread.
    parsed = [t for t in (_table_rows(table, cov) for table in report.tables) if t is not None]
    report_order = DateOrder()
    for p in parsed:
        report_order = report_order.merged(p[2])
    grouped: dict[RecordKind, list[tuple[list[Row], TimeContext, str | None]]] = defaultdict(list)
    for rkind, rows, order, hm, tc, table in parsed:
        effective = order
        own, basis = _table_order(rows, hm, cov) if date_order is None else (order, "")
        if rkind not in (RecordKind.CONTACTS, RecordKind.ACCOUNTS) and "time" not in (
            tc.missing_key_fields
        ):
            if date_order is not None:
                effective = DateOrder(int(date_order == "dmy"), int(date_order == "mdy"))
                tc.date_order_basis = "stated at import"
                if order.label not in ("undecided", date_order):
                    # Some values can only be read the other way; each is still read as written.
                    cov.counters["values_contradicting_stated_date_order"] += (
                        order.mdy_votes if date_order == "dmy" else order.dmy_votes
                    )
            elif own.label != "undecided":
                effective, tc.date_order_basis = own, basis
            elif report_order.label in ("dmy", "mdy"):
                effective = report_order
                tc.date_order_basis = "other tables in the report"
            else:
                tc.date_order_basis = "none"
            tc.date_order = effective.label
        orders = _further_orders(rows, hm, effective, date_order is not None)
        tctx = TimeContext(effective, rep_off, hm.offsets, tc, orders, _local_columns(hm))
        grouped[rkind].append((rows, tctx, table.app_hint))

    tool_version = summary_field(summary, "tool_version")
    extracted_raw = summary_field(summary, "extraction_start")
    extracted_utc = None
    if extracted_raw:
        order = report_order if report_order.label in ("dmy", "mdy") else DateOrder()
        if date_order is not None:
            order = DateOrder(int(date_order == "dmy"), int(date_order == "mdy"))
        extracted_utc = parse_time(extracted_raw, order, rep_off).ts.utc
        if extracted_utc is None:
            cov.counters["extraction_time_unread"] += 1
    source = Source(
        id=src,
        kind=kind,
        fidelity=Fidelity.CURATED_REPORT,
        extraction_type=extraction_type(summary_field(summary, "extraction_type")),
        file_name=sf.path.name,
        sha256=sf.sha256,
        tool_name=summary_field(summary, "tool")
        or "Cellebrite" + (" Physical Analyzer" if tool_version else ""),
        tool_version=tool_version,
        extracted_at_utc=extracted_utc,
        imported_at_utc=imported_at,
    )
    dev = f"dev:{src}"

    w = _Writer(conn, src, dev, cov)
    with conn:
        conn.execute(
            "INSERT INTO sources (id, kind, fidelity, extraction_type, file_name, sha256,"
            " tool_name, tool_version, extracted_at_utc, imported_at_utc)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                source.id,
                source.kind.value,
                source.fidelity.value,
                source.extraction_type.value,
                source.file_name,
                source.sha256,
                source.tool_name,
                source.tool_version,
                _iso(source.extracted_at_utc),
                _iso(source.imported_at_utc),
            ),
        )
        conn.execute(
            "INSERT INTO devices (id, source_id, locator, label, model, os_version, timezone)"
            " VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                dev,
                src,
                (summary_entry(summary, "device") or ("", "Summary"))[1],
                summary_field(summary, "device") or f"Device in {sf.path.name}",
                summary_field(summary, "device"),
                summary_field(summary, "os"),
                # The phone's own zone only. The report's time zone is the examiner's display
                # setting (kept in the coverage notes), never the phone's.
                summary_field(summary, "device_time_zone"),
            ),
        )
        for rkind in KIND_ORDER:
            for rows, tctx, app_hint in grouped.get(rkind, []):
                if rkind is RecordKind.ACCOUNTS:
                    _accounts(w, rows, tctx.tc, app_hint)
                elif rkind is RecordKind.CONTACTS:
                    _contacts(w, rows)
                elif rkind is RecordKind.CALLS:
                    _calls(w, rows, tctx, app_hint)
                else:
                    _messages(w, rkind, rows, tctx, app_hint)
        w.flush()
        forwarded.mark(conn, cov.forwarded_records, cov.forwarded_from)
        code_listed_accounts(conn, source.id, cov)
        payload = coverage_payload(
            source, importer_name, tz_raw, rep_off, cov, sorted(grouped), report_order, date_order
        )
        check = tested.at_import(importer_name, source.id, source.file_name, source.tool_version)
        payload["format_check"] = check.payload()
        conn.execute(
            "INSERT INTO source_coverage (source_id, importer, importer_version, payload_json)"
            " VALUES (?, ?, ?, ?)",
            (source.id, importer_name, IMPORTER_VERSION, json.dumps(payload, sort_keys=True)),
        )
        audit_log.append(conn, imported_at, "system", "import", payload)
        audit_log.append(conn, imported_at, "system", tested.ACTION, check.payload())
        rows_digest.log(conn, imported_at, source.id)  # after the last write
    return source


def _iso(dt: datetime | None) -> str | None:
    return dt.astimezone(UTC).isoformat().replace("+00:00", "Z") if dt else None


def code_listed_accounts(conn: sqlite3.Connection, source_id: str, cov: Coverage) -> None:
    """Write the accounts listed by record as codes, once every account is stored: the coverage
    record holds no phone number of a record a bundle leaves out (core/ingest/account_codes.py)."""
    if not (cov.several_on_a_side or cov.no_side):
        return
    encode = encoder(conn, source_id)

    def codes(ids: list[str]) -> list[str]:
        return [*encode(x for x in ids if x != UNREAD), *(x for x in ids if x == UNREAD)]

    cov.no_side = {i: codes(ids) for i, ids in cov.no_side.items()}
    cov.several_on_a_side = {
        i: {side: codes(ids) for side, ids in sides.items()}
        for i, sides in cov.several_on_a_side.items()
    }


def coverage_payload(
    source: Source,
    importer: str,
    tz_raw: str | None,
    rep_off: int | None,
    cov: Coverage,
    kinds_read: list[RecordKind] | None = None,
    report_order: DateOrder | None = None,
    stated_date_order: str | None = None,
) -> dict[str, object]:
    """The coverage record for one import. Shape: docs/ingest/coverage.md."""
    read = set(kinds_read or [])
    payload: dict[str, object] = {
        "importer": importer,
        "importer_version": IMPORTER_VERSION,
        "source_id": source.id,
        "sha256": source.sha256,
        "file_name": source.file_name,
        "fidelity": source.fidelity.value,
        "fidelity_reason": (
            "Examiner-generated report: the examiner chooses what it contains, so it cannot "
            "support a claim that something is absent from the device."
        ),
        "report_time_zone_raw": tz_raw,
        "report_offset_min_applied": rep_off,
        "report_date_order": report_order.label if report_order else None,
        "date_order_stated_at_import": stated_date_order,
        "summary_found": cov.summary_found,
        "hidden_sheets": cov.hidden_sheets,
        "accounts_with_multiple_display_names": cov.multi_name_accounts,
        "categories_read": [k.value for k in KIND_ORDER if k in read],
        "categories_not_found": [k.value for k in KIND_ORDER if k not in read],
        "tables": [t.as_dict() for t in cov.tables],
        "not_imported": cov.not_imported,
        "counts": dict(sorted(cov.counters.items())),
        "unmapped_direction_values": dict(cov.unmapped_direction_values),
        "notes": cov.notes,
    }
    if cov.forwarded_records:
        payload[forwarded.PAYLOAD_KEY] = {
            k: list(dict.fromkeys(v)) for k, v in sorted(cov.forwarded_records.items())
        }
    if cov.two_lengths:
        payload[TWO_LENGTHS_KEY] = {k: cov.two_lengths.get(k, []) for k in ("answered", "open")}
    if cov.several_on_a_side:
        payload[SEVERAL_ON_A_SIDE_KEY] = dict(sorted(cov.several_on_a_side.items()))
    if cov.no_side:
        payload[NO_SIDE_KEY] = dict(sorted(cov.no_side.items()))
    if cov.lengths_written:
        payload[LENGTHS_WRITTEN_KEY] = dict(sorted(cov.lengths_written.items()))
    if cov.not_sent:
        payload[NOT_SENT_KEY] = dict(sorted(cov.not_sent.items()))
    if cov.names_a_sender:
        payload[NAMES_A_SENDER_KEY] = sorted(set(cov.names_a_sender))
    if cov.more_receivers:
        payload[MORE_RECEIVERS_KEY] = sorted(set(cov.more_receivers))
    if cov.numbered_copy_records:
        payload[NUMBERED_COPIES_KEY] = list(dict.fromkeys(cov.numbered_copy_records))
    return payload
