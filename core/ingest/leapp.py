"""iLEAPP and ALEAPP output importer (the LAVA manifest and database). UNVERIFIED format support.

iLEAPP (iPhone) and ALEAPP (Android) are free, open-source (MIT) parsers that read a raw phone
extraction. Each run writes, beside its HTML and TSV reports, a LAVA pair: `_lava_data.lava`, a
JSON manifest naming every artifact it parsed (category, name, table, column names as written,
record count, the source path it read), and `_lava_artifacts.db`, a SQLite database with one
table per artifact. The examiner zips the run's output folder (or just that pair) and hands
Mabillon the zip.

Mabillon reads, from that pair only:

- iLEAPP: SMS and iMessage messages (`sms`), call history (`callHistory`), contacts
  (`addressBook`);
- ALEAPP: SMS messages (`get_sms_mms`), MMS messages (`get_sms_mms_mms`), Google Messages
  (`get_googleMessages`, for RCS and other messages the phone's SMS and MMS store does not hold),
  the call log (`get_calllog`), contacts (`contacts`);
- the chat tables in `CHAT_SPECS` and the app call tables in `CALL_SPECS`, each added only after
  it matched Mabillon's UFDR import of the same public test phone record by record.

A table missing any column its reader uses is not read at all, and is listed as not read.

Every message from these tables takes the app every importer gives a phone's own messages,
"Native Messages" (what a UFDR calls iMessage, SMS, MMS and RCS together), so a claim that names
texts or iMessages is searched across all of them and never passes an absence check because the
message was stored under another of the phone's message services.

Every other artifact in the manifest is listed in the coverage record as not imported, with its
name and record count, so an app Mabillon did not read is never taken as absent. Built from
LEAPP's published source (github.com/abrignoni/iLEAPP and ALEAPP) and run on public test phones
only, never on case data, so every import says it was read with an unverified reader.

What the tables say, and how it is read:

- Times are LEAPP's own conversion of the phone's value to a UTC epoch, so each time is stored
  as UTC with offset 0 and the epoch exactly as LEAPP stored it as the raw value. The phone's
  own value (Cocoa or Unix milliseconds) is in the source path LEAPP names, not in LAVA.
- iLEAPP writes one SMS row per attachment, so rows are grouped by the message's row id into
  one message with its attachments. ALEAPP writes one MMS row per part, grouped by the MMS id;
  the text parts, in order, are the body. A media part whose file LEAPP did not find is written
  as its path in the Body column; that path is read as the attachment, never as text.
- Google Messages (bugle_db) holds most of the same SMS and MMS a second time. ALEAPP writes one
  row per part with no message id, so parts are grouped by conversation, time, direction and
  sender. A message that matches an SMS or MMS already imported (the same direction, text,
  number of attachments and other party, within two seconds, each SMS or MMS matched once) is
  skipped and counted; the others (RCS, chiefly) are imported. One that may be a copy but cannot
  be told for sure is imported, flagged and listed as a possible copy, so a count over it is
  inconclusive.
- Direction is read from what the table states (iLEAPP's `From Me`, ALEAPP's `Type` and
  `Direction`); a draft, queued, outbox or failed message is imported with direction unknown and
  flagged, never as sent. An iLEAPP incoming call not answered is a missed call, and so is an
  ALEAPP rejected call (type 5, declined on the phone); any other ALEAPP call type (voicemail,
  blocked, answered elsewhere) is imported with direction unknown.
- The phone's own line or account is read from iLEAPP's `Destination Caller ID` (and `Account`
  on sent rows), from ALEAPP's `Phone Account Address` and from a sent ALEAPP MMS's `From
  Address`, and marked as the owner's. A sent MMS's From is read so only when it is a number of
  7 or more digits, no SMS, MMS or Google Messages row names it as a party (the same number
  however it is written), the sent MMS give at most two such numbers, and every messages table
  and manifest entry that may hold records was read; otherwise it is flagged and left unmarked.
- A message's service is stored where the table says it (contracts and schema 0.10.0,
  `message_services`): iLEAPP's `Service` ("iMessage", "SMS", "RCS"; iOS writes "SMS" for an
  MMS too), and SMS or MMS for a row of ALEAPP's SMS or MMS table, which hold only that service.
  A Google Messages row, and an iLEAPP value not listed, get no service: no check counts such a
  row toward a stated one. A call's kind is stored where the table says it (`call_kinds`):
  iLEAPP's `Call Type` ("Phone Call" and "FaceTime Audio" are voice, "FaceTime Video" video) and
  ALEAPP's raw type 4, voicemail. ALEAPP exports no column for video, so no other Android call
  gets a kind. The value is kept as the source wrote it (`raw`; none for a table-wide service).

A message, call or contact's locator is `<table>/<column>=<value>`: the LAVA table and the
row id that ties it to the phone's database (iLEAPP's message row id, ALEAPP's message id), or
`<table>/rowid=<n>` for a table with no such id. The input is hashed, read from a seekable
read-only handle and hashed again before anything is stored.
"""

from __future__ import annotations

import hashlib
import io
import json
import math
import os
import re
import shutil
import sqlite3
import tempfile
import time
import zipfile
import zlib
from collections import Counter, defaultdict
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from functools import cache
from pathlib import Path, PurePosixPath
from typing import Any, BinaryIO
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from core import db as db_errors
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
from core.encryption import open_input
from core.ingest import rows_digest, tested
from core.ingest.cellebrite_common import (
    APPS_READ_KEY,
    MAX_LISTED,
    PHONES_LINE,
    UNREAD,
    Coverage,
    Party,
    RecordKind,
    TableCoverage,
    _db_bool,
    _listed,
    _ts_cols,
    _Writer,
    code_listed_accounts,
    coverage_payload,
    parse_duration,
    plain_state,
)
from core.ingest.source_file import require_sha256, sha256_input
from core.review import audit_log
from core.zones import no_spans_reason, record_stretches, same_clock, zone_spans

IMPORTER_NAME = "leapp"
# 0.3.2: logs import.rows, a digest of the rows it wrote (core/ingest/rows_digest.py).
# 0.3.3: an ALEAPP phone whose zone tables recorded no zone takes it from Samsung Digital
# Wellbeing's zone change log when that log names one zone only (ZONE_CHANGE_LOGS).
# 0.4.0: each message's service and each call's kind, where the table states it (contracts and
# schema 0.10.0).
# 0.4.1: a table LEAPP filled by reading one database twice, under two paths that name one file
# (`times_read`), keeps one row of each set of copies (`Lava.copies`).
# 0.4.2: a sent MMS's From is the phone's own account, only when it is a number no SMS, MMS or
# Google Messages row on the phone names as a party, at most two of them, and every messages
# table was read (#307)
# 0.4.3: a time's raw value is LEAPP's cell with nothing added; an MMS or Google Messages text
# keeps the spaces at its ends; an output where one message id names two messages is refused in
# plain words (`_refuse_two_stores`): two SMS stopped it on a database error, MMS or iOS were joined
# 0.4.4 (after #369's 0.4.3): reads every zone source of the pinned LEAPP commits (Biome
# Device.TimeZone, Device Health Services, bug reports, logd zone changes), checks powerlog's
# stated offset, keeps zone_runs, and records the zone spans of a phone with no one zone
# (core.zones.zone_spans).
# 0.4.5 (v6 amendment 8, signed 2026-12-25): a blank cell of Samsung's Digital Wellbeing zone
# change log is not another zone; a log whose non-blank cells all hold one zone names it.
# 0.4.6: a message its table does not show as sent has no direction and no sender (iLEAPP's empty
# Message Sent, a Google Messages row, a Snapchat state); one call on several rows is one group
# call; a sent MMS may leave out receivers; an SMS id on two rows is no longer refused; a module
# LEAPP says did not finish leaves its app not read in full; usernames are kept.
# 0.4.7: keeps when the phone recorded its zone (device.zone_stretches), so the phone-zone hold
# can tell a window its records cover from one between two records far apart
# (core.zones.stretches_cover).
# 0.4.8: LEAPP run on one file (param_type "file") is no full extraction, so it shows no absence.
IMPORTER_VERSION = "0.4.8"
# The app every importer gives a phone's own messages (a UFDR's name for iMessage, SMS, MMS and
# RCS together; assumption_filler APP_ALIASES and WIDER_APPS).
NATIVE_MESSAGES_APP = "Native Messages"
# UNVERIFIED: built from LEAPP's published source and run on public test phones only.
FORMAT_SUPPORT = "unverified"
MANIFEST_NAMES = ("_lava_data.lava", "_lava_data.json")  # LAVA accepts both names
DEFAULT_DB_NAME = "_lava_artifacts.db"
# The most the manifest and the database may unpack to; a zip member that claims more is refused
# before it is expanded. The public iOS 15 test phone's database is 1.4 GB and a public iOS 17
# phone's 5.6 GB, most of it file system events the import does not read.
MAX_MANIFEST_BYTES = 256 * 1024 * 1024
MAX_DB_BYTES = 64 * 1024 * 1024 * 1024
# A database up to this size is read into memory and never written out. SQLite takes a database
# it loads into memory as one allocation and refuses one above SQLITE_MAX_ALLOCATION_SIZE
# (2,147,483,391 bytes in a default build), so a larger one is copied to a temporary file,
# opened read-only, and removed when the import closes it (Lava.close).
IN_MEMORY_DB_BYTES = 2_000_000_000
# Free space a temporary copy must leave on its disk, beyond its own size.
TEMP_HEADROOM_BYTES = 512 * 1024 * 1024
TEMP_PREFIX = "mabillon-lava-"
# A temporary copy's folder this old was left by an import that stopped; the next large import
# removes it. Copying even a 64 GiB database takes far less.
STALE_COPY_SECONDS = 6 * 60 * 60
DB_IN_MEMORY = "memory"
DB_IN_TEMP_FILE = "temporary_file"
LEAPP_NAMES = {"ileapp": "iLEAPP", "aleapp": "ALEAPP"}
# LEAPP input types that are a phone's file system (fs, tar, zip, gz); an iTunes backup is not, and
# nor is one file ("file"): a database alone may lack the log that holds its newest records.
FILE_SYSTEM_INPUTS = {"fs", "tar", "zip", "gz", "tgz"}

FIDELITY_REASON = (
    "LEAPP parsed a file system extraction with every module it has, so the tables it read are "
    "whole for the databases it parsed. It cannot show that something is absent from an app it "
    "did not parse, and those apps are listed as not imported."
)
FIDELITY_REASON_INCOMPLETE = (
    "LEAPP's manifest does not say the run completed, so any table may have been cut short and "
    "it cannot support a claim that something is absent from the phone."
)
RUN_COMPLETE = "Complete"  # processing_status LEAPP's lavafuncs.py writes when a run ends
FIDELITY_REASON_PROFILE = (
    "LEAPP ran only the modules a profile selected, or read an input that is not a file system "
    "extraction, so it cannot support a claim that something is absent from the phone."
)

# Service providers iLEAPP's call history names, and the app Mabillon gives them. The phone's
# own calls take the app every importer gives a call with no source app (assumption_filler
# NATIVE_CALL_APP); other providers keep their name as stored.
IOS_CALL_APPS = {"com.apple.telephony": "unknown", "com.apple.facetime": "FaceTime"}
_ACCOUNT_PREFIX_RE = re.compile(r"^(?:[EePp]:|tel:|mailto:)")
_SMS_IN = {"received"}
_SMS_OUT = {"sent"}
# What iLEAPP's `Service` says a message went by (contracts 0.10.0, MessageService). iOS
# writes "SMS" for an MMS too, so an "SMS" row may be either; the checks read it that way.
# Any other value is stored as no service, so no check counts it toward a stated one.
_IOS_SERVICES = {"imessage": MessageService.IMESSAGE, "sms": MessageService.SMS,
                 "rcs": MessageService.RCS}  # fmt: skip
# What iLEAPP's `Call Type` says a call was. "Third-Party App" and any other value are stored
# as no kind.
_IOS_CALL_KINDS = {
    "phone call": CallKind.VOICE,
    "facetime audio": CallKind.VOICE,
    "facetime video": CallKind.VIDEO,
}
# Android's call log type 4 (CallLog.Calls.VOICEMAIL_TYPE). ALEAPP exports no column for
# video, so no other type says whether a call was voice or video, and none gets a kind.
_ANDROID_VOICEMAIL = "4"
_ANDROID_CALL_DIR = {
    "1": CallDirection.INCOMING,
    "2": CallDirection.OUTGOING,
    "3": CallDirection.MISSED,
    "5": CallDirection.MISSED,  # rejected: declined on the phone, so placed by the other side
}
# ALEAPP writes a media part's path in the MMS Body column when it did not find the file.
_MMS_PART_PATH_RE = re.compile(r"^/\S*/(?:app_parts|parts)/\S+$")
OBJECT_REPLACEMENT = "\ufffc"
# Seconds within which a Google Messages message is the same as an SMS or MMS one.
SAME_MESSAGE_SECONDS = 2


# ---------------------------------------------------------------- reading the pair


@dataclass
class Artifact:
    """One manifest entry: what LEAPP says it wrote."""

    category: str
    name: str
    key: str  # LEAPP's function name for it (artifact_key)
    table: str
    module: str
    column_map: dict[str, str]  # column in the database -> the header as LEAPP wrote it
    record_count: int | None
    source_path: str | None
    data_views: dict[str, Any] = field(default_factory=dict)


# The prefix a rooted phone's Magisk mirror puts before a path it also holds at its own place
# (/sbin/.magisk/mirror/data/..., or under another root on newer Magisk), and Android's own second
# name for an app's private folder (data/user/0/<app> is data/data/<app>).
_MIRROR = ".magisk/mirror/"
_USER_0_RE = re.compile(r"(^|/)data/user/0/")


def _plain_path(path: str) -> str:
    """A listed path with either slash, no surrounding space and no leading slash."""
    return path.strip().replace("\\", "/").lstrip("/")


def _one_name(path: str) -> tuple[str, bool]:
    """(the path with data/user/0/ written data/data/, and for a Magisk mirror path only the part
    after the mirror prefix; whether it was a mirror path)."""
    p = _plain_path(path)
    at = p.rfind(_MIRROR)
    mirror = at >= 0
    if mirror:
        p = p[at + len(_MIRROR) :].lstrip("/")
    return _USER_0_RE.sub(r"\1data/data/", p), mirror


def file_names(source_path: str | None) -> dict[str, str]:
    """Each different path an artifact lists (one per line, as `_plain_path` writes it) -> a name
    for the file it names, shared by every listed path that names the same file. Two plain paths
    name one file when they are equal with data/user/0/ written data/data/ (Android's two names
    for an app's folder, under the same extraction folder). A Magisk mirror path names the file of
    a plain path that is, or ends with /, the part after its mirror prefix, so an extraction
    folder before either (even one called data) is no matter. Only whole listed paths are
    matched: no other text is read as a path (Claude review on #341)."""
    lines = sorted({_plain_path(x) for x in re.split(r"[\r\n]+", source_path or "") if x.strip()})
    named = {line: _one_name(line) for line in lines}
    group = {line: line for line in lines}

    def root(x: str) -> str:
        while group[x] != x:
            x = group[x]
        return x

    for a in lines:
        base_a, mirror_a = named[a]
        for b in lines:
            base_b, mirror_b = named[b]
            if a >= b:
                continue
            if mirror_a or mirror_b:
                m, other = (base_a, base_b) if mirror_a else (base_b, base_a)
                same = other == m or other.endswith("/" + m)
            else:
                same = base_a == base_b
            if same:
                group[root(b)] = root(a)
    return {line: root(line) for line in lines}


def times_read(source_path: str | None) -> int:
    """How many of the different paths an artifact lists (one per line) name one file
    (`file_names`), at most: 2 when LEAPP read a database at its own place and again through a
    second name for it. The ALEAPP run on the public Android 13 development phone lists
    data/user/0/<app> beside data/data/<app> for four tables (Google call screen, Session, a Kik
    FCM queue), each holding every row twice; a Magisk mirror path is the same shape. One path
    written twice the same way is one read."""
    names = file_names(source_path)
    return max(Counter(names.values()).values(), default=1)


def _row_key(vals: tuple[Any, ...], names: dict[str, str]) -> bytes:
    """A fixed-size key for a row's values as `copies` compares them: a value that is one of the
    artifact's listed paths as the file it names (`file_names`), any other value as stored. Only
    a digest is kept, so a large table read twice holds row ids, not every value."""
    vals = tuple(names.get(_plain_path(v), v) if isinstance(v, str) else v for v in vals)
    return hashlib.sha256(repr(vals).encode()).digest()


@dataclass
class ReadTwice:
    """A table whose listed paths name one file `times` times. `copies` (copy rowid -> the rowid
    kept) are set aside only when every distinct row is there a multiple of `times` times;
    otherwise none is, and `unsure` lists every rowid of the table: a copy may differ from its row
    in a value not compared as a path, so any row may be one."""

    table: str
    times: int
    copies: dict[int, int] = field(default_factory=dict)
    unsure: set[int] = field(default_factory=set)


@dataclass
class Lava:
    manifest: dict[str, Any]
    db: sqlite3.Connection
    manifest_member: str
    db_member: str
    leapp_name: str
    leapp_version: str | None
    artifacts: list[Artifact]
    # Google Messages messages skipped as the same as an SMS or MMS, each with the one it matched
    dropped: list[dict[str, Any]] = field(default_factory=list)
    # calls stored with neither side, by app: no check finds them, so that app's calls are not
    # held in full
    calls_without_sides: Counter[str] = field(default_factory=Counter)
    # rows of the phone's own call table that keep it from being held in full: stored with
    # neither side (under whichever app the row names), or naming no package on ALEAPP
    native_calls_not_held: int = 0
    # ALEAPP call log rows written by a package other than the phone's own telephony
    calls_from_other_packages: int = 0
    # artifacts refused for their shape (ctx.failed): never read, never used as a copy source
    refused: set[int] = field(default_factory=set)
    # manifest entries that name no table: never read, listed as not imported (Claude review)
    tableless: list[dict[str, Any]] = field(default_factory=list)
    # each table's columns as stored, read once per table (read_lava refuses two entries it
    # reads on one table; an entry it never reads may still name a table another one reads)
    _columns: dict[str, list[str]] = field(default_factory=dict, repr=False)
    # each table's rows probe (_may_hold_records), asked once per table (Claude review on #269)
    _has_rows: dict[str, bool | None] = field(default_factory=dict, repr=False)
    # record kinds stored from a table read as another kind (a chat table's call notices)
    extra_kinds: set[RecordKind] = field(default_factory=set)
    # the folder holding the temporary copy of a database too large for memory, else None
    temp_dir: Path | None = None
    # each read table whose listed paths name one file twice (`times_read`), worked out once
    read_twice: dict[str, ReadTwice] = field(default_factory=dict)
    # locators of records built from several rows (a message's parts) that hold a row listed as
    # unsure in `read_twice`, by table: the record carries one part's locator, so a lookup by
    # the unsure rows alone may miss it (Claude review on #341)
    read_twice_groups: dict[str, set[str]] = field(default_factory=dict)

    @property
    def read_from(self) -> str:
        """Where the database was read: in memory, or from a temporary copy (DB_IN_TEMP_FILE)."""
        return DB_IN_MEMORY if self.temp_dir is None else DB_IN_TEMP_FILE

    def close(self) -> None:
        """Close the database and remove its temporary copy, if it has one."""
        _discard(self.db, self.temp_dir)

    def has_table(self, art: Artifact) -> bool:
        return _find_table(self.db, art.table) is not None

    def headers(self, art: Artifact) -> set[str]:
        """The artifact's columns, as LEAPP wrote their headers (none when the table is missing)."""
        if art.table not in self._columns:
            quoted = art.table.replace(chr(34), chr(34) * 2)
            info = self.db.execute(f'PRAGMA table_info("{quoted}")')
            self._columns[art.table] = [r[1] for r in info]
        return {art.column_map.get(c, c) for c in self._columns[art.table]}

    def _raw(self, art: Artifact) -> Iterator[tuple[int, list[str], tuple[Any, ...]]]:
        """(rowid, column names as stored, values) for each row of the artifact's table."""
        quoted = art.table.replace(chr(34), chr(34) * 2)
        real = {r[1].lower() for r in self.db.execute(f'PRAGMA table_info("{quoted}")')}
        alias = next((a for a in ("_rowid_", "rowid", "oid") if a not in real), None)
        if alias is None:
            # Every name for SQLite's row id is a real column here, so no row could be cited.
            raise ValueError(f"LEAPP table {art.table} has columns that hide its row ids")
        cur = self.db.execute(f'SELECT {alias}, * FROM "{quoted}"')  # noqa: S608  (a table the manifest names, quoted)
        cols = [d[0] for d in cur.description][1:]
        for row in cur:
            yield int(row[0]), cols, tuple(row[1:])

    def copies(self, art: Artifact) -> ReadTwice | None:
        """For a table LEAPP filled from one database read twice (`times_read`): its rows that
        repeat another row in every value (a value that is one of its listed paths compared as
        the file it names, `file_names`), each mapped to the row kept. Set aside only when every
        distinct row is held a multiple of that many times, as reading one file twice leaves it;
        else nothing is set aside and every row is listed as unsure: the listed paths say the
        file was read twice, and a copy that differs from its row in any value shows no repeat,
        so it fails closed (Claude review on #341)."""
        times = times_read(art.source_path)
        if times < 2 or not self.has_table(art):
            return None
        if art.table not in self.read_twice:
            names = file_names(art.source_path)
            groups: dict[bytes, list[int]] = defaultdict(list)
            for rowid, _cols, vals in self._raw(art):
                groups[_row_key(vals, names)].append(rowid)
            rt = ReadTwice(art.table, times)
            if groups and all(len(g) % times == 0 for g in groups.values()):
                for g in groups.values():
                    g.sort()
                    kept = len(g) // times
                    for i, rowid in enumerate(g[kept:]):
                        rt.copies[rowid] = g[i % kept]
            else:
                rt.unsure = {r for g in groups.values() for r in g}
            self.read_twice[art.table] = rt
        return self.read_twice[art.table]

    def rows(self, art: Artifact) -> Iterator[tuple[int, dict[str, Any]]]:
        """(rowid, {header as LEAPP wrote it: value}) for each row of the artifact's table, but a
        copy left by reading one database twice (`copies`); none when the table is missing (the
        importer lists such an artifact as not read)."""
        if not self.has_table(art):
            return
        rt = self.copies(art)
        skip = rt.copies if rt is not None else {}
        names: list[str] | None = None
        for rowid, cols, vals in self._raw(art):
            if rowid in skip:
                continue
            if names is None:
                names = [art.column_map.get(c, c) for c in cols]
            yield rowid, dict(zip(names, vals, strict=True))


def _member(names: list[str], wanted: tuple[str, ...]) -> list[str]:
    return [n for n in names if PurePosixPath(n).name in wanted and not n.startswith("__MACOSX/")]


def _check_size(z: zipfile.ZipFile, member: str, limit: int, file_name: str) -> None:
    """Refuse a member that unpacks to more than `limit` bytes. zipfile reads no more than the
    size the member's header states, so the header's size bounds what is expanded."""
    size = z.getinfo(member).file_size
    if size > limit:
        raise ValueError(
            f"{member} in {file_name} unpacks to {size:,} bytes, more than the {limit:,} Mabillon "
            "reads from a LEAPP output"
        )


def _known_key(leapp: str, key: object) -> object:
    """A phone call log key (NATIVE_CALL_KEYS), or a key Mabillon knows for this LEAPP (one it
    reads, or one it names as holding the same records as another), in any ASCII case, as its
    own spelling; any other key unchanged. SQLite
    ignores ASCII case in table names, so a call log keyed GET_CALLLOG is still the call log,
    read and checked as one, and so is every other key it reads (CodeRabbit and Claude review
    on #269)."""
    if isinstance(key, str) and key.isascii():
        return _key_spellings(leapp).get(key.lower(), key)
    return key


@cache
def _key_spellings(leapp: str) -> dict[str, str]:
    """{key in lower case: Mabillon's own spelling} for this LEAPP, built once (Claude review
    on #269). A phone call log key is the call log under either LEAPP, as the run's check reads
    it; the first spelling listed wins."""
    out: dict[str, str] = {}
    for k in NATIVE_CALL_KEYS:
        out.setdefault(k.lower(), k)
    # the zone and OS tables too, so a zone table keyed in another case is still read (Claude
    # review on #336)
    for lp, k in (
        *SPECS, *CHAT_SPECS, *CALL_SPECS, *SAME_RECORDS, *ZONE_SOURCES, *ZONE_CHANGE_LOGS,
        *OS_SOURCES,
    ):  # fmt: skip
        if lp == leapp:
            out.setdefault(k.lower(), k)
    return out


def _find_table(db: sqlite3.Connection, table: str) -> str | None:
    """The table matching this name the way SQLite resolves names (ASCII letters in any case),
    as the database spells it; None when there is none. The one case-folding lookup, for
    _db_spelling and Lava.has_table alike (CodeRabbit and Claude review on #269)."""
    row = db.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name = ? COLLATE NOCASE", (table,)
    ).fetchone()
    return str(row[0]) if row else None


def _db_spelling(db: sqlite3.Connection, table: str) -> str:
    """The table name as the database spells it, else the manifest's name. Locators then name
    the LAVA table itself (CodeRabbit on #269)."""
    return _find_table(db, table) or table


def read_lava(data: io.BufferedIOBase | io.BytesIO, file_name: str) -> Lava:
    """Read the LAVA pair from a zip of a LEAPP output folder. Refuses a zip that holds no
    manifest, more than one, or no database beside it."""
    try:
        z = zipfile.ZipFile(data)
    except zipfile.BadZipFile as err:
        raise ValueError(f"{file_name} is not a zip file") from err
    names = z.namelist()
    found = _member(names, MANIFEST_NAMES)
    if not found:
        raise ValueError(
            f"{file_name} holds no LEAPP manifest ({MANIFEST_NAMES[0]}); zip the whole iLEAPP or "
            "ALEAPP output folder"
        )
    if len(found) > 1:
        raise ValueError(
            f"{file_name} holds {len(found)} LEAPP manifests; zip one LEAPP run's output folder"
        )
    man_member = found[0]
    _check_size(z, man_member, MAX_MANIFEST_BYTES, file_name)
    try:
        manifest = json.loads(_read_member(z, man_member, file_name).decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as err:
        raise ValueError(f"{man_member} in {file_name} is not a LEAPP manifest") from err
    if not isinstance(manifest, dict) or not isinstance(manifest.get("artifacts"), dict):
        raise ValueError(f"{man_member} in {file_name} is not a LEAPP manifest (no artifacts)")
    db_name = str(manifest.get("lava_db_name") or DEFAULT_DB_NAME)
    parent = str(PurePosixPath(man_member).parent)
    db_member = db_name if parent == "." else f"{parent}/{db_name}"
    if db_member not in names:
        raise ValueError(f"{file_name} holds {man_member} but not {db_name} beside it")
    _check_size(z, db_member, MAX_DB_BYTES, file_name)
    db, temp_dir = _open_database(z, db_member, file_name)
    try:
        return _lava(manifest, db, temp_dir, man_member, db_member, file_name)
    except BaseException:
        _discard(db, temp_dir)
        raise


def _open_database(
    z: zipfile.ZipFile, member: str, file_name: str
) -> tuple[sqlite3.Connection, Path | None]:
    """The LAVA database, read-only, and the folder of its temporary copy (None when it was read
    into memory). A database over IN_MEMORY_DB_BYTES, or one this computer has too little memory
    to load, is streamed to a new temporary folder (owner-only on Linux and macOS; on Windows it
    takes TEMP's permissions) and opened read-only there. Where the system allows (Linux; macOS
    unverified) the copy's name is removed once it is open; the folder is removed when the import
    closes it, and a folder left by an import that was stopped is removed by a later large import
    (_sweep_stale_copies). Every removal is best effort."""
    size = z.getinfo(member).file_size
    if size <= IN_MEMORY_DB_BYTES:
        try:
            mem = _in_memory(_read_member(z, member, file_name))
        except MemoryError:
            pass  # too little free memory for this one: read it from a temporary copy instead
        except (*db_errors.DatabaseError, OverflowError) as err:
            raise ValueError(f"{member} in {file_name} is not a SQLite database") from err
        else:
            return _checked(mem, None, member, file_name), None
    _sweep_stale_copies()
    temp_dir: Path | None = None
    db: sqlite3.Connection | None = None
    try:
        try:
            temp_dir = Path(tempfile.mkdtemp(prefix=TEMP_PREFIX))  # 0700 on Linux and macOS
            free = shutil.disk_usage(temp_dir).free
            if free < size + TEMP_HEADROOM_BYTES:
                raise ValueError(
                    f"{member} in {file_name} unpacks to {size:,} bytes, too large to read in "
                    f"memory, and the temporary folder {temp_dir.parent} has {free:,} bytes free; "
                    f"free at least {size + TEMP_HEADROOM_BYTES - free:,} bytes there, or set "
                    "TMPDIR (TEMP on Windows) to a folder on a disk with room, and import it again"
                )
            path = temp_dir / "lava.db"
            flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0)
            fd = os.open(path, flags, 0o600)
            # the descriptor is owned first, so it is closed even if the member cannot be opened
            with os.fdopen(fd, "wb") as dst:
                _copy_member(z, member, file_name, dst, temp_dir)
        except OSError as err:
            # no gettempdir() here: when mkdtemp found no usable folder, it would raise again
            folder = temp_dir.parent if temp_dir is not None else "the system's temporary folder"
            raise ValueError(
                f"Mabillon could not write its temporary copy of {member} from {file_name} in "
                f"{folder} ({err}); free space there, or set TMPDIR (TEMP on Windows) to a "
                "folder on a disk with room, and import it again"
            ) from err
        try:
            # read-only, and immutable: no journal, no lock, nothing written beside it
            db = sqlite3.connect(f"{path.as_uri()}?mode=ro&immutable=1", uri=True)
        except db_errors.DatabaseError as err:
            raise ValueError(
                f"Mabillon could not open its temporary copy of {member} from {file_name} in "
                f"{temp_dir.parent} ({err})"
            ) from err
        db = _checked(db, temp_dir, member, file_name)
        _touch(temp_dir)
    except BaseException:
        _discard(db, temp_dir)
        raise
    _unlink_open_copy(temp_dir)
    return db, temp_dir


# zipfile's errors for a member it cannot unpack: an unsupported method such as Deflate64
# (NotImplementedError), a password (RuntimeError), or damage: a bad CRC or header
# (BadZipFile), a broken compressed stream (zlib.error) or a cut-off member (EOFError)
ZIP_MEMBER_ERRORS: tuple[type[Exception], ...] = (
    RuntimeError,
    zipfile.BadZipFile,
    zlib.error,
    EOFError,
)


def _unpack_error(z: zipfile.ZipFile, member: str, file_name: str, err: Exception) -> ValueError:
    """The examiner's message for a member zipfile cannot unpack."""
    method = z.getinfo(member).compress_type
    if isinstance(err, NotImplementedError) or (
        type(err) is RuntimeError and "password" in str(err).lower()
    ):
        return ValueError(
            f"{member} in {file_name} cannot be unpacked ({err}; zip compression method "
            f"{method}); zip the LEAPP output folder again with standard (Deflate) compression "
            "and no password"
        )
    return ValueError(
        f"{member} in {file_name} cannot be unpacked: the zip is damaged ({type(err).__name__}: "
        f"{err}); copy the LEAPP output zip again from its source, check its SHA-256, and "
        "import it again"
    )


def _read_member(z: zipfile.ZipFile, member: str, file_name: str) -> bytes:
    try:
        return z.read(member)
    except ZIP_MEMBER_ERRORS as err:
        if isinstance(err, RecursionError):  # a RuntimeError, but not zipfile's
            raise
        raise _unpack_error(z, member, file_name, err) from err


# zip methods whose reads zipfile does not bound on every Python 3.12 release
UNBOUNDED_METHODS = {zipfile.ZIP_BZIP2: "bzip2", zipfile.ZIP_LZMA: "LZMA"}

# a copy in progress refreshes its folder's time this often, so a slow copy is never swept
TOUCH_EVERY_BYTES = 256 * 1024 * 1024
COPY_CHUNK_BYTES = 1024 * 1024


def _copy_member(
    z: zipfile.ZipFile, member: str, file_name: str, dst: BinaryIO, temp_dir: Path
) -> None:
    """Stream the member into dst, refreshing the folder's time as it goes. A failure reading
    the input names the input; a failure writing dst is an OSError for the caller. A bzip2 or
    LZMA member is refused: zipfile does not bound how much one read of those unpacks on every
    Python 3.12 release, so a small read could need gigabytes of memory."""
    method = z.getinfo(member).compress_type
    if method in UNBOUNDED_METHODS:
        raise ValueError(
            f"{member} in {file_name} is too large to read in memory and uses zip compression "
            f"method {method} ({UNBOUNDED_METHODS[method]}), which Mabillon does not stream; zip "
            "the LEAPP output folder again with standard (Deflate) compression"
        )
    since = 0
    try:
        try:
            src = z.open(member)  # reads the member's local header from the input
        except OSError as err:
            raise _input_error(member, file_name, err) from err
        with src:
            while True:
                try:
                    chunk = src.read(COPY_CHUNK_BYTES)
                except OSError as err:
                    raise _input_error(member, file_name, err) from err
                if not chunk:
                    break
                dst.write(chunk)
                since += len(chunk)
                if since >= TOUCH_EVERY_BYTES:
                    _touch(temp_dir)
                    since = 0
    except ZIP_MEMBER_ERRORS as err:
        if isinstance(err, RecursionError):  # a RuntimeError, but not zipfile's
            raise
        raise _unpack_error(z, member, file_name, err) from err


def _input_error(member: str, file_name: str, err: OSError) -> ValueError:
    return ValueError(
        f"Mabillon could not read {member} from {file_name} ({err}); check the disk that holds "
        "the input and import it again"
    )


def _touch(temp_dir: Path) -> None:
    """Mark the folder as in use now, so _sweep_stale_copies leaves it alone."""
    try:
        os.utime(temp_dir)
    except OSError:
        pass


def _checked(
    db: sqlite3.Connection, temp_dir: Path | None, member: str, file_name: str
) -> sqlite3.Connection:
    """The database, made query-only, once SQLite reads its schema; else ValueError (and the
    database closed and its copy removed)."""
    try:
        db.execute("PRAGMA query_only = ON")
        db.execute("SELECT count(*) FROM sqlite_master").fetchone()
    except db_errors.DatabaseError as err:
        _discard(db, temp_dir)
        raise ValueError(f"{member} in {file_name} is not a SQLite database") from err
    return db


def _sweep_stale_copies(now: float | None = None) -> None:
    """Remove temporary copies left by an import that was stopped (killed, crashed, power lost)
    before it closed its copy. Only folders untouched for STALE_COPY_SECONDS are removed (a copy
    in progress refreshes its folder's time), and on Linux and macOS only this user's own. Windows
    has no user id here: its TEMP is the user's own folder unless TEMP was pointed elsewhere."""
    cutoff = (time.time() if now is None else now) - STALE_COPY_SECONDS
    try:
        found = list(Path(tempfile.gettempdir()).glob(f"{TEMP_PREFIX}*"))
    except OSError:
        return
    for d in found:
        try:
            st = d.lstat()
            if not d.is_dir() or d.is_symlink() or st.st_mtime > cutoff:
                continue
            if hasattr(os, "getuid") and st.st_uid != os.getuid():
                continue
        except OSError:
            continue
        shutil.rmtree(d, ignore_errors=True)


def _in_memory(data: bytes) -> sqlite3.Connection:
    """A database read into memory: deserialize copies the bytes into SQLite, so the read is not
    kept past this call."""
    db = sqlite3.connect(":memory:")
    try:
        db.deserialize(data)
    except BaseException:
        db.close()
        raise
    return db


def _unlink_open_copy(temp_dir: Path) -> None:
    """Remove the open copy's name where the system allows it (Linux; macOS unverified): the
    open database keeps reading it, and the system frees it when the database closes or Mabillon
    stops. Windows refuses while it is open; the copy is then removed at close. Freed blocks are
    not wiped."""
    try:
        for f in temp_dir.iterdir():
            f.unlink()
        temp_dir.rmdir()
    except OSError:
        pass


def _discard(db: sqlite3.Connection | None, temp_dir: Path | None) -> None:
    """Close the database, then remove its temporary copy's folder, if it has one."""
    if db is not None:
        db.close()
    if temp_dir is not None:
        shutil.rmtree(temp_dir, ignore_errors=True)


def _lava(
    manifest: dict[str, Any],
    db: sqlite3.Connection,
    temp_dir: Path | None,
    man_member: str,
    db_member: str,
    file_name: str,
) -> Lava:
    """The Lava for a manifest and its open database. The caller closes the database if this
    raises."""
    info = manifest.get("parser_info") if isinstance(manifest.get("parser_info"), dict) else {}
    raw_name = str(info.get("leapp_name") or "")
    leapp = LEAPP_NAMES.get(raw_name.strip().lower())
    if leapp is None:
        raise ValueError(
            f"{file_name}'s manifest names {raw_name or 'no tool'}; Mabillon reads iLEAPP and "
            "ALEAPP output only"
        )
    version = info.get("leapp_version")
    arts: list[Artifact] = []
    tableless: list[dict[str, Any]] = []
    for category, entries in manifest["artifacts"].items():
        for e in entries if isinstance(entries, list) else []:
            if not isinstance(e, dict):
                continue
            raw = e.get("record_count")
            # a count below 0, a bool or a non-integer states nothing: unknown (CodeRabbit on #269)
            rc = raw if isinstance(raw, int) and not isinstance(raw, bool) and raw >= 0 else None
            # a phone call log key in any ASCII case is the call log, read and checked as one
            key = _known_key(leapp, e.get("artifact_key"))
            if not isinstance(key, str) or not key.strip():
                # a key of only spaces, or one that is not text (a list, a number), names
                # nothing: as no key, so the table name names the artifact (CodeRabbit on #269)
                key = None
            if not e.get("tablename"):
                # an entry with no table to read is listed as not imported, so the coverage
                # (and a run's call-log check) shows it was never read; unless the manifest
                # counts it empty it may hold records (CodeRabbit and Claude review on #269)
                tableless.append(
                    {"name": str(e.get("name") or key or f"an unnamed {category} entry"),
                     "category": str(category),
                     "key": key, "records": rc}
                )  # fmt: skip
                continue
            table = _db_spelling(db, str(e["tablename"]))
            arts.append(
                Artifact(
                    category=str(category),
                    name=str(e.get("name") or e["tablename"]),
                    # with no key, the table as the database spells it names the artifact
                    key=str(key or _known_key(leapp, table)),
                    table=table,
                    module=str(e.get("module") or ""),
                    column_map={str(k): str(v) for k, v in (e.get("column_map") or {}).items()},
                    record_count=rc,
                    source_path=str(e["source_path"]) if e.get("source_path") else None,
                    data_views=e["data_views"] if isinstance(e.get("data_views"), dict) else {},
                )
            )
    tableless += _modules_stopped(leapp, manifest)
    # Each entry names its table as the database spells it (SQLite matches ASCII case only), so
    # two entries for one table, in any case, are the same name here: each row would be stored
    # twice. No LEAPP output seen lists a table twice, so such a manifest is refused, not
    # guessed at (CodeRabbit on #269).
    # Only entries Mabillon reads count: a table shared by entries it never reads stores no row
    # (Claude review on #269).
    seen: set[str] = set()
    for art in arts:
        if not _reads(leapp, art.key) or _find_table(db, art.table) is None:
            continue  # a table it never reads, or one not in the database, stores no row
        if art.table in seen:
            raise ValueError(
                f"{file_name}'s manifest names table {art.table!r} twice; each table is read"
                " once, so the import stops"
            )
        seen.add(art.table)
    return Lava(
        manifest=manifest,
        db=db,
        manifest_member=man_member,
        db_member=db_member,
        leapp_name=leapp,
        leapp_version=str(version) if version else None,
        artifacts=arts,
        tableless=tableless,
        temp_dir=temp_dir,
    )


# what LEAPP writes of a module that ended as it should (its lava_add_module)
_MODULE_ENDED = {"complete", "no files found"}


def _modules_stopped(leapp: str, manifest: dict[str, Any]) -> list[dict[str, Any]]:
    """The modules the manifest says did not end as they should ("Error"), as entries with no
    table: LEAPP lists no artifact for one, and its run still ends "Complete". What they would
    have read is not known, so the app or the phone's own messages or calls they read are never
    held in full."""
    modules = manifest.get("modules")
    out = []
    for m in modules if isinstance(modules, list) else []:
        if not isinstance(m, dict):
            continue
        status = str(m.get("module_status") or "").strip()
        if status.lower() in _MODULE_ENDED:
            continue
        module, name = str(m.get("module_name") or ""), str(m.get("artifact_name") or "")
        key = _known_key(leapp, name) if name else None
        said = f"{module} {name}".lower()
        # the app whose records it may read, by its name in the module's ("get_snapchat_feeds")
        apps = [v.app for t in (CHAT_SPECS, CALL_SPECS) for (tool, _k), v in t.items()
                if tool == leapp and v.app.split()[0].lower() in said]  # fmt: skip
        ended = f'ended with "{status}"' if status else "has no status"
        out.append(
            {"name": name or module or "an unnamed module",
             "category": apps[0] if apps else module, "key": key, "records": None,
             "module_stopped": True,
             "reason": f"{leapp} says its module {module or name} {ended}, so what it reads is "
             "missing here"}
        )  # fmt: skip
    return out


def _spec_for(leapp: str, key: str) -> Spec | None:
    """How the import reads an artifact of this key (SPECS, CHAT_SPECS or CALL_SPECS), or None
    when it does not read it."""
    k = (leapp, key)
    if k in SPECS:
        return SPECS[k]
    if k in CHAT_SPECS:
        return Spec(RecordKind.CHATS, _chat_messages)
    if k in CALL_SPECS:
        return Spec(RecordKind.CALLS, _app_calls)
    return None


def _reads(leapp: str, key: str) -> bool:
    """Whether the import reads an artifact of this key."""
    return _spec_for(leapp, key) is not None


def looks_like_leapp_zip(path: Path) -> bool:
    """True when a .zip holds a LEAPP manifest (a UFDR never does)."""
    try:
        with open_input(path) as f, zipfile.ZipFile(f) as z:
            return bool(_member(z.namelist(), MANIFEST_NAMES))
    except (zipfile.BadZipFile, OSError, ValueError):
        return False


# ---------------------------------------------------------------- values


def _text(v: object) -> str | None:
    if v is None:
        return None
    s = str(v).strip()
    return s or None


def _ident(v: object) -> str | None:
    """A handle as stored, without an iMessage account prefix ('E:', 'P:') or a URI scheme."""
    s = _text(v)
    return _ACCOUNT_PREFIX_RE.sub("", s).strip() or None if s else None


_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)


def _time(v: object) -> Timestamp:
    """LEAPP's UTC epoch (seconds); anything else has no time. The raw value is the cell as
    LEAPP wrote it, with nothing added."""
    if _text(v) is None:
        return Timestamp(utc=None, offset_min=None, raw=None)
    raw = str(v)
    try:
        sec = float(raw)
    except ValueError:
        return Timestamp(utc=None, offset_min=None, raw=raw)
    # The epoch plus the seconds, not the platform's fromtimestamp: Windows refuses times before
    # 1970 or after year 3000 that Linux and macOS read, so one file stored different rows on
    # different systems. One rule everywhere: any time in datetime's range (years 1-9999),
    # rounded to the microsecond as fromtimestamp rounds it.
    try:
        utc = _EPOCH + timedelta(seconds=sec)
    except (OverflowError, ValueError):  # outside years 1-9999, NaN or infinite
        return Timestamp(utc=None, offset_min=None, raw=raw)
    return Timestamp(utc=utc, offset_min=0, raw=raw)


def _split(v: object) -> list[str]:
    s = _text(v)
    if s is None:
        return []
    return [p for p in (_ident(x) for x in re.split(r"[,\r\n]+", s)) if p]


def _loc(table: str, column: str, value: object, rowid: int) -> str:
    v = _text(value)
    return f"{table}/{column}={v}" if v is not None else f"{table}/rowid={rowid}"


# ---------------------------------------------------------------- mappers


@dataclass
class _Ctx:
    w: _Writer
    tc: TableCoverage
    art: Artifact
    lava: Lava
    flags: Counter[str] = field(default_factory=Counter)
    failed: str | None = None  # why the table could not be read; set by its mapper

    def flag(self, reason: str, locator: str) -> None:
        self.tc.flag_counts[reason] += 1
        _listed(self.tc.flagged_locators, reason, locator)

    def note_parts(self, rows: list[tuple[int, dict[str, Any]]], locator: str) -> None:
        """Note a record built from these rows when any of them is held more than once in a
        table read twice whose copies were not set aside (`_list_unsure_copies` flags it)."""
        rt = self.lava.read_twice.get(self.art.table)
        if rt is not None and rt.unsure and any(r in rt.unsure for r, _ in rows):
            self.lava.read_twice_groups.setdefault(self.art.table, set()).add(locator)


def _not_shown_as_sent(
    c: _Ctx, reason: str, loc: str, says: list[list[str]], app: str, scope: str, who: Party | None
) -> None:
    """Row MU of docs/ingest/sides.md for LEAPP's tables: the message is stored with no direction
    and no sender, listed, and what its row says of its state is kept. The account of whoever
    wrote it is still recorded, as for a record whose sides are not read."""
    c.flag(reason, loc)
    _state_open(c, loc, says)
    if who is not None and who.identifier:
        c.w.account(app, who, loc, scope)


def _state_open(c: _Ctx, loc: str, says: list[list[str]]) -> None:
    """List a message stored with no direction because its row does not show that it went out,
    with what each column says of it ("" for an empty one): no check takes its time."""
    c.w.cov.counters["messages_not_shown_as_sent"] += 1
    c.w.cov.not_sent[f"msg:{c.w.src}:{loc}"] = [[col, plain_state(v)] for col, v in says]


def _party(ident: str | None, owner: bool = False, name: str | None = None) -> Party:
    return Party(ident, name, owner, None)


def _add_message(
    c: _Ctx,
    app: str,
    locator: str,
    chat_key: str,
    title: str | None,
    sender: Party | None,
    recips: list[Party],
    direction: MessageDirection,
    ts: Timestamp,
    body: str,
    attachments: list[str],
    service: tuple[MessageService, str | None] | None = None,
) -> None:
    w = c.w
    scope = chat_key
    sender_id = w.account(app, sender, locator, scope) if sender and sender.identifier else None
    recip_ids = [w.account(app, p, locator, scope) for p in recips if p.identifier]
    tid = w.thread(app, chat_key, locator, title)
    mid = f"msg:{w.src}:{locator}"
    w.messages.append(
        (mid, w.src, locator, tid, sender_id, direction.value, *_ts_cols(ts), body, None, None)
    )
    w.recipients.extend((mid, a) for a in dict.fromkeys(recip_ids) if a != sender_id)
    if service is not None:
        w.message_services.append((mid, service[0].value, service[1]))
    for n, fname in enumerate(dict.fromkeys(a for a in attachments if a), start=1):
        w.attachments.append((f"att:{w.src}:{locator}:{n}", w.src, locator, mid, fname))
    if not body.strip() and not attachments:
        c.flag("no_body_or_attachment", locator)
    if ts.utc is None:
        c.flag("no_time", locator)
    c.tc.rows_imported += 1


def _ios_sms(c: _Ctx) -> None:
    """iLEAPP `sms`: one row per attachment, grouped by Message Row ID."""
    groups: dict[str, list[tuple[int, dict[str, Any]]]] = defaultdict(list)
    for rowid, r in c.lava.rows(c.art):
        c.tc.rows_read += 1
        key = _text(r.get("Message Row ID")) or f"rowid:{rowid}"
        groups[key].append((rowid, r))
    for rows in groups.values():
        rowid, r = rows[0]
        loc = _loc(c.art.table, "message_row_id", r.get("Message Row ID"), rowid)
        c.note_parts(rows, loc)
        owner_ids = [
            i
            for i in (_ident(r.get("Destination Caller ID")), _ident(r.get("Account")))
            if i is not None
        ]
        owner = _party(owner_ids[0], owner=True) if owner_ids else None
        from_me = _text(r.get("From Me"))
        participants = _split(r.get("Chat Participants"))
        if from_me == "1":
            direction = MessageDirection.OUTGOING
            sender = owner
            recips = [_party(p) for p in participants]
            if sender is None:
                c.flag("sent_without_own_account", loc)
            sent = _text(r.get("Message Sent"))
            if (sent or "").lower() not in ("yes", "1", "true"):
                # iLEAPP leaves it empty when the phone's own is_sent is 0: the message shows as
                # "Not Delivered", or was never sent
                scope = _text(r.get("Chat ID"))
                _not_shown_as_sent(
                    c, "message_sent_is_empty", loc, [["Message Sent", sent or ""]],
                    NATIVE_MESSAGES_APP, f"chat:{scope}" if scope else f"row:{loc}", owner,
                )  # fmt: skip
                direction, sender = MessageDirection.UNKNOWN, None
        elif from_me == "0":
            direction = MessageDirection.INCOMING
            s = _ident(r.get("Sender"))
            sender = _party(s) if s else None
            # The phone's own line received it. When the row does not name that line, the
            # receivers are not all known, so none are stored and the checks hold the row open
            # as possibly to anyone, never as to the other members only (Claude review, #264).
            recips = ([_party(p) for p in participants if p != s] + [owner]) if owner else []
            if owner is None:
                c.flag("received_without_own_account", loc)
            if s is None:
                c.flag("received_without_sender", loc)
        else:
            direction, sender, recips = MessageDirection.UNKNOWN, None, []
            c.flag("direction_not_stated", loc)
            _state_open(c, loc, [["From Me", from_me or ""]])
        chat = _text(r.get("Chat ID"))
        chat_key = f"chat:{chat}" if chat else f"row:{loc}"
        title = _text(r.get("Chat Name")) or _text(r.get("Chat Contact ID"))
        # iOS writes U+FFFC (the object replacement character) where an attachment sits; the
        # attachment is recorded below, so the character is not part of the text
        body = str(r.get("Message") or "").replace(OBJECT_REPLACEMENT, "")
        atts = [
            _text(x.get("Attachment Name")) or _text(x.get("Attachment Path")) or ""
            for _, x in rows
        ]
        raw_service = _text(r.get("Service"))
        known = _IOS_SERVICES.get((raw_service or "").casefold())
        if raw_service is not None and known is None:
            c.flag("service_not_read", loc)  # stored with no service, never as a known one
        _add_message(
            c, NATIVE_MESSAGES_APP, loc, chat_key, title, sender, recips, direction,
            _time(r.get("Message Timestamp")), body, [a for a in atts if a],
            (known, raw_service) if known is not None else None,
        )  # fmt: skip
        if len(rows) > 1:
            c.tc.flag_counts["rows_grouped_into_one_message"] += len(rows) - 1


def _android_direction(c: _Ctx, value: object, loc: str, count: bool = True) -> MessageDirection:
    v = (_text(value) or "").lower()
    if v in _SMS_IN:
        return MessageDirection.INCOMING
    if v in _SMS_OUT:
        return MessageDirection.OUTGOING
    if count:
        c.flag("not_sent_or_received" if v else "direction_not_stated", loc)
        if v:
            c.w.cov.unmapped_direction_values[str(value)] += 1
    return MessageDirection.UNKNOWN


def _ids_twice(c: _Ctx, art: Artifact) -> set[str | None]:
    """The MSG IDs two rows of ALEAPP's SMS table have: such rows are named by their place."""
    ids = Counter(_text(r.get("MSG ID")) for _, r in c.lava.rows(art))
    return {mid for mid, n in ids.items() if mid is not None and n > 1}


def _android_sms(c: _Ctx) -> None:
    """ALEAPP `get_sms_mms`: one row per SMS. A row whose id another row has too is named by its
    place in the table: which of the two the id means is not written."""
    twice = _ids_twice(c, c.art)
    written: dict[tuple[str | None, ...], str] = {}
    for rowid, r in c.lava.rows(c.art):
        c.tc.rows_read += 1
        mid = _text(r.get("MSG ID"))
        loc = _loc(c.art.table, "msg_id", None if mid in twice else mid, rowid)
        if mid in twice:
            c.flag("message_id_of_another_row", loc)
            row = tuple(_text(r.get(k)) for k in ("MSG ID", "Date", "Type", "Address", "Body"))
            if row in written:
                # the same words, time and number under one id: maybe one message kept twice
                c.w.cov.numbered_copy_records += [f"msg:{c.w.src}:{x}" for x in (written[row], loc)]
                c.flag("same_text_under_one_id", loc)
            written.setdefault(row, loc)
        direction = _android_direction(c, r.get("Type"), loc)
        other = _ident(r.get("Address"))
        if direction is MessageDirection.UNKNOWN:
            _state_open(c, loc, [["Type", _text(r.get("Type")) or ""]])
        sender = _party(other) if direction is MessageDirection.INCOMING and other else None
        recips = [_party(other)] if direction is not MessageDirection.INCOMING and other else []
        thread = _text(r.get("Thread ID"))
        chat_key = f"thread:{thread}" if thread else f"sms:{other}" if other else f"row:{loc}"
        # the phone's SMS table holds SMS only: the table says the service, no column does
        _add_message(
            c, NATIVE_MESSAGES_APP, loc, chat_key, other, sender, recips, direction,
            _time(r.get("Date")), str(r.get("Body") or ""), [], (MessageService.SMS, None),
        )  # fmt: skip


def _android_mms(c: _Ctx) -> None:
    """ALEAPP `get_sms_mms_mms`: one row per MMS part, grouped by MSG ID."""
    groups: dict[str, list[tuple[int, dict[str, Any]]]] = defaultdict(list)
    for rowid, r in c.lava.rows(c.art):
        c.tc.rows_read += 1
        groups[_text(r.get("MSG ID")) or f"rowid:{rowid}"].append((rowid, r))
    # Every party the phone's SMS and MMS name as the other side: a sent MMS whose From is one
    # of them is not read as the phone's own line (Claude review and Grok review on #307).
    others = _native_correspondents(c)
    unread = others is None
    others = others or set()
    # The numbers sent MMS give as their From: two at most (a dual-SIM phone) are read as the
    # phone's own lines; more say the column holds something else, and none is (Grok review
    # on fcdd721, #307).
    sent_from = {
        _same_number_key(k)
        for rows in groups.values()
        if _android_direction(c, rows[0][1].get("Direction"), "", count=False)
        is MessageDirection.OUTGOING
        and (k := _party_key(rows[0][1].get("From Address")))
    }
    too_many = len(sent_from - others) > 2
    for rows in groups.values():
        rowid, r = rows[0]
        loc = _loc(c.art.table, "msg_id", r.get("MSG ID"), rowid)
        c.note_parts(rows, loc)
        direction = _android_direction(c, r.get("Direction"), loc)
        frm = _ident(r.get("From Address"))
        # Every receiver the MMS names: To, Cc and Bcc (Greptile on #264).
        named = [p for k in ("To Address", "Cc", "Bcc") for p in _split(r.get(k))]
        to = [_party(p) for p in dict.fromkeys(named)]
        if direction is MessageDirection.INCOMING:
            # ALEAPP does not say which number is the phone's own line, so a received MMS that
            # names receivers may leave it out; like a received SMS, it stores none and the
            # checks hold it open as possibly to anyone (Claude review, #264).
            to = []
        # A sent MMS's From is the phone's own line (Android writes it there, or the token
        # below), so its account is one of the phone's own, as iLEAPP's Destination Caller ID is
        # for a sent iMessage; the device_owner stipulation then reads it as the owner's. Only
        # a number (a display name such as "Mom" never is), never one the phone's SMS or MMS
        # name as the other side anywhere (`_native_correspondents`, the same number however it
        # is written), and only while sent MMS give at most two such numbers. Otherwise the From
        # is flagged and left unmarked (Claude review and Grok review on #307). Each From read
        # as the phone's own is counted (`sent_mms_from_read_as_own`).
        own = False
        if direction is MessageDirection.OUTGOING and frm and frm.lower() != PHONES_LINE:
            key = _party_key(frm)
            if key is None or "@" in key or len(key.lstrip("+")) < 7:
                # a display name, an email or a short code (Grok review on 82d1cbb)
                c.flag("sent_mms_from_not_a_number", loc)
            elif unread:
                c.flag("sent_mms_from_messages_not_read", loc)
            elif _is_correspondent(_same_number_key(key), others):
                c.flag("sent_mms_from_is_also_a_correspondent", loc)
            elif too_many:
                c.flag("sent_mms_from_more_than_two_numbers", loc)
            else:
                own = True
                c.flag("sent_mms_from_read_as_own", loc)
        sender = _party(frm, owner=own) if frm and frm.lower() != PHONES_LINE else None
        thread = _text(r.get("Thread ID"))
        chat_key = f"thread:{thread}" if thread else f"row:{loc}"
        if direction is not MessageDirection.INCOMING and to:
            # ALEAPP writes one receiver of an MMS sent to several, in no way that shows it
            c.flag("mms_may_have_more_receivers", loc)
            c.w.cov.more_receivers.append(f"msg:{c.w.src}:{loc}")
        if direction is MessageDirection.UNKNOWN:
            # neither sent nor received (a draft, a failed MMS): nobody is stored as its sender
            _state_open(c, loc, [["Direction", _text(r.get("Direction")) or ""]])
            if sender is not None:
                # it may be another party's, whatever box the phone keeps it in
                c.w.cov.names_a_sender.append(f"msg:{c.w.src}:{loc}")
                c.w.account(NATIVE_MESSAGES_APP, sender, loc, chat_key)
                sender = None
        body, media = _mms_parts(c, rows, loc)
        # the phone's MMS table holds MMS only: the table says the service, no column does
        _add_message(
            c, NATIVE_MESSAGES_APP, loc, chat_key, frm, sender, to, direction,
            _time(r.get("Date")), body, media, (MessageService.MMS, None),
        )  # fmt: skip
        if len(rows) > 1:
            c.tc.flag_counts["rows_grouped_into_one_message"] += len(rows) - 1


def _same_number_key(key: str) -> str:
    """A party key as compared for one phone line: a number's last ten digits ("+15550000003"
    and "5550000003" are one line), an email or a short code as it is."""
    if "@" in key:
        return key
    digits = key.lstrip("+")
    return digits[-10:] if len(digits) >= 10 else digits


def _is_correspondent(key: str, others: set[str]) -> bool:
    """True when `key` (a `_same_number_key`) is one of `others`, or when one of the two is
    written with 7 to 9 digits and is the end of the other (a number stored without its area
    code, on either side; Grok reviews on 82d1cbb and 495a8b6)."""

    def short(x: str) -> bool:
        return x.isdigit() and 7 <= len(x) <= 9

    return key in others or any(
        o.isdigit()
        and key.isdigit()
        and ((short(o) and key.endswith(o)) or (short(key) and o.endswith(key)))
        for o in others
    )


def _native_correspondents(c: _Ctx) -> set[str] | None:
    """`_same_number_key` of every party the phone's messages name, but a sent MMS's From:
    each SMS's Address in either direction, a received MMS's From, To, Cc and Bcc, a sent
    MMS's To, Cc and Bcc (Grok review on fcdd721, #307), and Google Messages' sender of a
    received message and its Other Participant/Conversation Name when that is a number or an
    email (Grok review on 82d1cbb). A received MMS that lists the phone's own line among its
    receivers leaves that line unmarked: the safe side, since a group member's number sits in
    the same columns. None when the phone's messages are not read in full: one of these tables
    could not be read, or a manifest entry for the phone's messages names no table and may hold
    records (a key of `_NATIVE_MESSAGE_KEYS` or of these tables, or no key at all). No From is
    then read as the phone's own."""
    out: set[str] = set()
    probe = _Ctx(c.w, TableCoverage(name="", kind=None), c.art, c.lava)

    def add(into: set[str], values: list[str]) -> None:
        for v in values:
            if v.lower() != PHONES_LINE and (k := _party_key(v)):
                into.add(_same_number_key(k))

    gm = ("Direction", "Message Sender", "Other Participant/Conversation Name")
    # the columns read from each table; a table that may hold records but is not there, was
    # refused, or lacks one of them is a table not read, so no From is marked (Claude duet on
    # cb5344a, #307)
    reads = {
        "get_sms_mms": ("Address",),
        "get_sms_mms_mms": ("Direction", "From Address", "To Address", "Cc", "Bcc"),
        "get_googleMessages": gm,
    }
    # an entry with no table to read: unless the manifest counts it empty, it may hold the
    # very message that names the From as a correspondent (Claude duet on 855aeb7, #307). An
    # entry with no key cannot be told apart from a messages entry, whatever its category, so
    # it counts as one (Claude duet on e89d864, #307).
    for t in c.lava.tableless:
        if t["records"] != 0 and (
            t["key"] is None or t["key"] in _NATIVE_MESSAGE_KEYS | set(reads)
        ):
            return None
    try:
        for art in c.lava.artifacts:
            cols = reads.get(art.key)
            if cols is None:
                continue
            if (
                not c.lava.has_table(art)
                or id(art) in c.lava.refused
                or not set(cols) <= c.lava.headers(art)
            ):
                if _may_hold_records(c.lava, art):
                    return None
                continue
            if art.key == "get_sms_mms":
                for _, r in c.lava.rows(art):
                    add(out, _split(r.get("Address")))
            elif art.key == "get_sms_mms_mms":
                for _, r in c.lava.rows(art):
                    d = _android_direction(probe, r.get("Direction"), "", count=False)
                    named = [p for k in ("To Address", "Cc", "Bcc") for p in _split(r.get(k))]
                    add(out, named)
                    if d is not MessageDirection.OUTGOING:
                        add(out, _split(r.get("From Address")))
            elif art.key == "get_googleMessages":
                for _, r in c.lava.rows(art):
                    convo = _text(r.get("Other Participant/Conversation Name"))
                    if convo and _IDENT_RE.match(convo):
                        add(out, [convo])
                    if (_text(r.get("Direction")) or "").lower() != "outgoing":
                        add(out, [s] if (s := _ident(r.get("Message Sender"))) else [])
    except (ValueError, *db_errors.Error):
        return None
    return out


def _mms_parts(c: _Ctx, rows: list[tuple[int, dict[str, Any]]], loc: str) -> tuple[str, list[str]]:
    """(text parts joined in order, media) for one MMS's part rows."""
    texts: list[str] = []
    media: list[str] = []
    for _, x in rows:
        b, m = _text(x.get("Body")), _text(x.get("Media"))
        if m:
            media.append(m)
        if b and _MMS_PART_PATH_RE.match(b):
            media.append(PurePosixPath(b).name)
            c.flag("media_file_not_in_extraction", loc)
        elif b:
            texts.append(str(x["Body"]))  # as written, the spaces at its ends included
    return "\n".join(texts), media


def _norm(body: str) -> str:
    return " ".join(body.split())


def _party_key(v: object) -> str | None:
    """A handle as compared across message stores: an email casefolded, a number as its digits;
    None for a display name or nothing."""
    s = _ident(v)
    if s is None or not _IDENT_RE.match(s):
        return None
    if "@" in s:
        return s.casefold()
    digits = re.sub(r"\D", "", s)
    if not digits:
        return None
    # An explicit international prefix ("+" or "00") is kept as "+", so two numbers that both
    # carry their country code are never matched by suffix (CodeRabbit on #264).
    if s.startswith("+"):
        return "+" + digits
    if digits.startswith("00") and len(digits) > 2:
        return "+" + digits[2:]
    return digits


def _same_party(a: str, b: str) -> bool:
    """True when two party keys name one handle: equal, or one number is the other with a
    country code of up to three digits in front of at least ten digits ("+19195550111" and
    "(919) 555-0111"). The longer one must carry its country code explicitly ("+" or "00"):
    without it, "17912345678" may be another national number, not "7912345678" with a country
    code (CodeRabbit on #264). Two numbers that both carry one match only when equal."""
    if a == b:
        return True
    if "@" in a or "@" in b or (a.startswith("+") and b.startswith("+")):
        return False
    short, long = sorted((a, b), key=lambda k: len(k.lstrip("+")))
    return long.startswith("+") and _suffix_of(short, long)


def _suffix_of(short: str, long: str) -> bool:
    """True when `long`'s digits are `short`'s (at least ten) after one to three more."""
    s, l_ = short.lstrip("+"), long.lstrip("+")
    return len(s) >= 10 and l_.endswith(s) and 1 <= len(l_) - len(s) <= 3


def _maybe_same_party(a: str, b: str) -> bool:
    """True when two numbers that `_same_party` keeps apart may still be one handle: one is the
    other after one to three digits that may be a country code but are not marked as one
    ("17912345678" and "7912345678"), or a national number written with its trunk 0
    ("07911 123456") whose rest of at least seven digits is the other number after a country
    code of up to three digits ("+44 7911 123456"). Never enough for a copy, only for a
    possible copy (CodeRabbit on #264)."""
    if "@" in a or "@" in b or (a.startswith("+") and b.startswith("+")) or _same_party(a, b):
        return False
    if _suffix_of(*sorted((a, b), key=lambda k: len(k.lstrip("+")))):
        return True
    for nat, intl in ((a, b), (b, a)):
        rest, full = nat[1:], intl.lstrip("+")
        if (
            nat.startswith("0")
            and not nat.startswith("00")
            and len(rest) >= 7
            and full.endswith(rest)
            and 1 <= len(full) - len(rest) <= 3
        ):
            return True
    return False


@dataclass(frozen=True)
class _Native:
    """An SMS or MMS as the Google Messages reader compares it."""

    locator: str
    party: str | None  # the one other party it names; None when it names none or several
    media: int  # attachments


def _one_party(idents: list[str]) -> str | None:
    keys = {k for k in (_party_key(i) for i in idents) if k}
    return next(iter(keys)) if len(keys) == 1 and len(idents) == 1 else None


def _native_keys(c: _Ctx) -> dict[tuple[int, str, str], list[_Native]]:
    """(epoch second, direction, text) of every SMS and MMS in the output, as read above, to the
    messages that have it, in table order."""
    keys: dict[tuple[int, str, str], list[_Native]] = defaultdict(list)
    probe = _Ctx(c.w, TableCoverage(name="", kind=None), c.art, c.lava)
    for art in c.lava.artifacts:
        spec = SPECS.get((c.lava.leapp_name, art.key))
        if spec is None or not c.lava.has_table(art):
            continue
        if id(art) in c.lava.refused or not set(spec.required) <= c.lava.headers(art):
            # a table refused is not imported, so it never stands for a copy (CodeRabbit and
            # Claude review on #268); the column test covers a table read after this one
            continue
        if art.key == "get_sms_mms":
            twice = _ids_twice(c, art)
            for rowid, r in c.lava.rows(art):
                mid = _text(r.get("MSG ID"))
                ts = _time(r.get("Date")).utc
                d = _android_direction(probe, r.get("Type"), f"rowid={rowid}", count=False)
                if ts is not None:
                    keys[(int(ts.timestamp()), d.value, _norm(str(r.get("Body") or "")))].append(
                        _Native(
                            _loc(art.table, "msg_id", None if mid in twice else mid, rowid),
                            _one_party(_split(r.get("Address"))),
                            0,
                        )
                    )
        elif art.key == "get_sms_mms_mms":
            groups: dict[str, list[tuple[int, dict[str, Any]]]] = defaultdict(list)
            for rowid, r in c.lava.rows(art):
                groups[_text(r.get("MSG ID")) or f"rowid:{rowid}"].append((rowid, r))
            for rows in groups.values():
                rowid, r = rows[0]
                ts = _time(r.get("Date")).utc
                d = _android_direction(probe, r.get("Direction"), "", count=False)
                if ts is None:
                    continue
                text, media = _mms_parts(probe, rows, "")
                if d is MessageDirection.INCOMING:
                    frm = _ident(r.get("From Address"))
                    named = [frm] if frm and frm.lower() != PHONES_LINE else []
                elif d is MessageDirection.OUTGOING:
                    cols = ("To Address", "Cc", "Bcc")
                    named = list(dict.fromkeys(p for k in cols for p in _split(r.get(k))))
                else:
                    named = []
                keys[(int(ts.timestamp()), d.value, _norm(text))].append(
                    _Native(
                        _loc(art.table, "msg_id", r.get("MSG ID"), rowid),
                        _one_party(named),
                        len(media),
                    )
                )
    return keys


@dataclass(frozen=True)
class _GmMessage:
    """A Google Messages message as compared with the SMS and MMS tables."""

    ts: Timestamp
    direction: MessageDirection
    body: str
    party: str | None  # its other party (_party_key); None when it cannot be told
    media: int  # attachments
    inferred: bool = False  # party taken from the chat's one sender, not stated or a contact
    several: bool = False  # more than one text in one second: may be several messages joined


def _match_copies(
    msgs: list[_GmMessage], native: dict[tuple[int, str, str], list[_Native]]
) -> list[tuple[tuple[str, int] | None, str | None]]:
    """For each Google Messages message, (match, possible).

    A candidate is an SMS or MMS within SAME_MESSAGE_SECONDS with the same direction, text and
    number of attachments. It is a copy when both name their other party and the two are the
    same (`_same_party`). Copies are paired nearest in time first (then in table order), each
    SMS or MMS and each Google Messages message at most once (CodeRabbit on #264). The two
    stores name an attachment's file differently (a Google Messages cache path, an MMS part
    file), so attachments cannot be compared one to one: a message with attachments is paired
    only when it has one copy and that SMS or MMS is a copy of no other Google Messages message.
    A message whose party was inferred, or that joins several texts sent in one second, is never
    paired.

    match is (locator, seconds apart) of its pair. possible, when it has no pair, is the
    locator of the nearest candidate it may be a copy of: one whose other party cannot be
    compared or may be the same number written another way (`_maybe_same_party`), or a copy
    left unpaired because attachments could not tell which is which or its SMS or MMS was
    paired with another Google Messages message. Any candidate counts, paired or not, so a
    count over both is inconclusive (CodeRabbit on #264)."""
    cands: list[list[tuple[int, int, _Native]]] = []
    for m in msgs:
        out: list[tuple[int, int, _Native]] = []
        if m.ts.utc is not None:
            sec = int(m.ts.utc.timestamp())
            for dt in range(-SAME_MESSAGE_SECONDS, SAME_MESSAGE_SECONDS + 1):
                for n in native.get((sec + dt, m.direction.value, _norm(m.body)), []):
                    if n.media == m.media:
                        out.append((abs(dt), dt, n))
        cands.append(sorted(out, key=lambda x: (x[0], x[1])))

    def copy(m: _GmMessage, n: _Native) -> bool:
        return m.party is not None and n.party is not None and _same_party(m.party, n.party)

    # A party taken only from the chat's one sender may be a group's one sender so far, and a
    # group of texts sent in one second may be several messages joined, so neither ever
    # confirms a copy (CodeRabbit on #264): such a match is a possible copy.
    copies = [
        [x for x in cs if copy(m, x[2])] if not (m.inferred or m.several) else []
        for m, cs in zip(msgs, cands, strict=True)
    ]
    claimants = Counter(x[2].locator for cs in copies for x in cs)
    result: list[tuple[tuple[str, int] | None, str | None]] = [(None, None)] * len(msgs)
    used: set[str] = set()
    paired: set[int] = set()
    for _a, i, j in sorted((x[0], i, j) for i, cs in enumerate(copies) for j, x in enumerate(cs)):
        _, dt, n = copies[i][j]
        if i in paired or n.locator in used:
            continue
        if msgs[i].media and (len(copies[i]) > 1 or claimants[n.locator] > 1):
            continue
        paired.add(i)
        used.add(n.locator)
        result[i] = ((n.locator, dt), None)
    for i, (m, cs) in enumerate(zip(msgs, cands, strict=True)):
        if i in paired:
            continue
        possible = next(
            (
                n.locator
                for _a, _dt, n in cs
                if copy(m, n)
                or m.party is None
                or n.party is None
                or _maybe_same_party(m.party, n.party)
            ),
            None,
        )
        result[i] = (None, possible)
    return result


def _contact_numbers(lava: Lava) -> dict[str, list[str]]:
    """ALEAPP contacts: display name -> the party keys of its phone numbers."""
    out: dict[str, list[str]] = defaultdict(list)
    for art in lava.artifacts:
        if art.key == "contacts":
            for _rowid, r in lava.rows(art):
                name, k = _text(r.get("Display Name")), _party_key(r.get("Phone Number"))
                if name and k:
                    out[name].append(k)
    return out


def _sent_party(
    r: dict[str, Any], heard: set[str], named: dict[str, list[str]]
) -> tuple[str | None, bool]:
    """(other party, inferred) of a sent Google Messages message. `Other Participant/
    Conversation Name` when it is a number or email; else, when it is a display name, the one
    number the phone's contacts give that name, if every sender heard in the chat is that number
    too; else the chat's one sender, inferred (it may be a group's one sender so far)."""
    label = r.get("Other Participant/Conversation Name")
    if k := _party_key(label):
        return k, False
    nums = named.get(_text(label) or "", [])
    if nums and all(_same_party(nums[0], x) for x in nums[1:]):
        if all(_same_party(nums[0], h) for h in heard):
            return nums[0], False
        return None, False
    if len(heard) == 1:
        return next(iter(heard)), True
    return None, False


def _android_google_messages(c: _Ctx) -> None:
    """ALEAPP `get_googleMessages` (bugle_db): one row per part, no message id. Parts are grouped
    by conversation, time, direction and sender; a message the SMS and MMS tables already hold is
    skipped and counted. One that may be such a message, but whose other party cannot be compared,
    is kept and flagged."""
    groups: dict[tuple[str, ...], list[tuple[int, dict[str, Any]]]] = defaultdict(list)
    for rowid, r in c.lava.rows(c.art):
        c.tc.rows_read += 1
        key = tuple(
            _text(r.get(k)) or ""
            for k in ("Conversation ID", "Message Timestamp", "Direction", "Message Sender")
        )
        groups[key].append((rowid, r))
    native = _native_keys(c)
    # A sent message names the phone as its sender and the chat by display name, so its other
    # party is the one sender of the chat's received messages, when the chat has exactly one.
    heard: dict[str, set[str]] = defaultdict(set)
    for (cid, _t, d, who), _rows in groups.items():
        if d.lower() == "incoming" and (k := _party_key(who)):
            heard[cid].add(k)
    named = _contact_numbers(c.lava)
    msgs: list[_GmMessage] = []
    medias: list[list[str]] = []
    for rows in groups.values():
        r = rows[0][1]
        ts = _time(r.get("Message Timestamp"))
        d = (_text(r.get("Direction")) or "").lower()
        direction = {"incoming": MessageDirection.INCOMING, "outgoing": MessageDirection.OUTGOING}
        mdir = direction.get(d, MessageDirection.UNKNOWN)
        # as written, the spaces at its ends included; a part of only spaces is no text
        texts = [str(x["Message"]) for _, x in rows if _text(x.get("Message"))]
        body = "\n".join(texts)
        media = [
            PurePosixPath(a).name if "/" in a else a
            for a in (_text(x.get("Attachment Location")) for _, x in rows)
            if a
        ]
        media += [
            mt
            for _, x in rows
            if not _text(x.get("Attachment Location"))
            and (mt := _text(x.get("Message Type")) or "")
            and not mt.startswith("text/")
        ]
        inferred = False
        if mdir is MessageDirection.INCOMING:
            party = _party_key(r.get("Message Sender"))
        elif mdir is MessageDirection.OUTGOING:
            cid = _text(r.get("Conversation ID")) or ""
            party, inferred = _sent_party(r, heard[cid], named)
        else:
            party = None
        msgs.append(_GmMessage(ts, mdir, body, party, len(media), inferred, len(texts) > 1))
        medias.append(media)
    matches = _match_copies(msgs, native)
    for rows, m, media, (match, possible) in zip(
        groups.values(), msgs, medias, matches, strict=True
    ):
        rowid, r = rows[0]
        loc = f"{c.art.table}/rowid={rowid}"
        c.note_parts(rows, loc)
        ts, mdir, body = m.ts, m.direction, m.body
        if m.several:
            # Parts are grouped by the whole second, with no message id, so two texts from one
            # sender in one second may be two messages joined: a count over it never passes
            # (Claude review on #264).
            c.flag("may_be_several_messages", loc)
            c.w.cov.numbered_copy_records.append(f"msg:{c.w.src}:{loc}")
        if possible is not None:
            c.flag("may_be_same_as_an_sms_or_mms_message", loc)
            # Both may be one message, so a count over them never passes (count check).
            c.w.cov.numbered_copy_records += [f"msg:{c.w.src}:{loc}", f"msg:{c.w.src}:{possible}"]
        if match is not None:
            c.tc.rows_skipped["same_as_an_sms_or_mms_message"] += 1
            _listed(c.tc.skipped_locators, "same_as_an_sms_or_mms_message", loc)
            c.lava.dropped.append(
                {"locator": loc, "rows": [i for i, _ in rows], "same_as": match[0],
                 "seconds_apart": match[1]}
            )  # fmt: skip
            continue
        sender_ident = _ident(r.get("Message Sender"))
        convo = _text(r.get("Other Participant/Conversation Name"))
        if mdir is MessageDirection.OUTGOING:
            sender = _party(sender_ident, owner=True) if sender_ident else None
            recips = [_party(_ident(convo))] if convo and _IDENT_RE.match(convo) else []
            cid = _text(r.get("Conversation ID"))
            # a draft, or a text that failed, is Outgoing here too: the table has no column that
            # says whether a message was sent, and the phone's own message tables hold no copy
            _not_shown_as_sent(
                c, "sent_not_stated", loc, [], NATIVE_MESSAGES_APP,
                f"bugle:{cid}" if cid else f"row:{loc}", sender,
            )  # fmt: skip
            sender, mdir = None, MessageDirection.UNKNOWN
        elif mdir is MessageDirection.INCOMING:
            sender = _party(sender_ident) if sender_ident else None
            recips = []
            if sender is None:
                c.flag("received_without_sender", loc)
        else:
            sender, recips = None, []
            c.flag("direction_not_stated", loc)
            _state_open(c, loc, [["Direction", _text(r.get("Direction")) or ""]])
        cid = _text(r.get("Conversation ID"))
        chat_key = f"bugle:{cid}" if cid else f"row:{loc}"
        _add_message(
            c, NATIVE_MESSAGES_APP, loc, chat_key, convo, sender, recips, mdir, ts, body, media
        )
        if len(rows) > 1:
            c.tc.flag_counts["rows_grouped_into_one_message"] += len(rows) - 1


# ---------------------------------------------------------------- other chat apps


def _has_columns(c: _Ctx, wanted: list[str]) -> bool:
    """True when the table has every column its mapper reads. Otherwise nothing is read and the
    table is listed as not read: a LEAPP version that writes another shape is never read in part
    (a missing column would read as empty on every row)."""
    missing = sorted(set(wanted) - c.lava.headers(c.art))
    if missing:
        named = ", ".join(missing)
        c.tc.header_notes.append(f"The table has no column {named}, so nothing was read.")
        c.failed = f"its table has no column {named}, a shape Mabillon has not checked"
        return False
    return True


@dataclass(frozen=True)
class ChatSpec:
    """A chat app's LEAPP artifact, read through the conversation view LEAPP itself publishes
    for it (the manifest's data_views.conversation: which columns hold the conversation, text,
    direction, time, sender and media). Only artifacts checked record by record against a UFDR
    of the same public test phone are listed (docs/ingest/leapp.md)."""

    app: str  # the app name every importer gives it (as a UFDR names it)
    sender_id: str | None = None  # header holding the sender's account id, checked on the UFDR
    sender_id_outgoing: bool = False  # True when that header also names the owner on sent rows
    # The columns to read, by header, for a table LEAPP publishes no conversation view for
    # (the same keys as the view's). None reads LEAPP's own view.
    view: dict[str, Any] | None = None
    # (header, value) a live row shows; any other row was recovered from free space and may
    # repeat a live one, so it is flagged and listed as a possible copy
    live: tuple[str, str] | None = None
    # True when the table writes the app's calls as rows whose text is a call notice (ALEAPP
    # Telegram's "[Phone call (call id ...)]"): such a row is read as a call, not a message
    call_notices: bool = False
    # (header, the values of a message that was sent) of a table that says how far a message
    # got; one the phone's user wrote with any other value is not shown as sent
    state: tuple[str, frozenset[str]] | None = None
    # (header, value) of a row the app wrote itself (a notice, no person's message)
    system: tuple[str, str] | None = None
    # (how a header begins, what its cell and the row's time say of a sent row that had not gone
    # out, else None); a table without the column says nothing of it
    waiting: tuple[str, Callable[[object, Timestamp], str | None]] | None = None


# iLEAPP Telegram's "Media and Action Details" is a list of "name: value" parts. The flags of a
# message that had not gone out, and the namespaces of one a person sent or got: Telegram also keeps
# scheduled messages, the texts saved as quick replies and more in namespaces of their own
_TELEGRAM_FLAGS = re.compile(r"(?i)message flags:([^;:\n]*(?:[;\n][^;:\n]*(?=[;\n]|$))*)")
_TELEGRAM_UNSENT = re.compile(r"(?i)unsent|failed|sending")
_TELEGRAM_SPACE = re.compile(r"(?i)message namespace:[^;\n]*")
_TELEGRAM_SENT_SPACE = re.compile(
    r"(?i)message namespace:\s*"
    r"(?:0(?:\s*\(cloud\))?|1(?:\s*\(local\))?|2(?:\s*\(secretincoming\))?)\s*"
)


def _telegram_waiting(cell: object, _at: Timestamp) -> str | None:
    """What iLEAPP Telegram's "Media and Action Details" says of a message that did not go out: a
    flag of unsent, failed or being sent, or a namespace other than the three it may have."""
    said = _text(cell) or ""
    for flags in _TELEGRAM_FLAGS.findall(said):
        if words := _TELEGRAM_UNSENT.findall(flags):
            return f"Message flags: {', '.join(words)}"
    for space in _TELEGRAM_SPACE.findall(said):
        if not _TELEGRAM_SENT_SPACE.fullmatch(space):
            return space.strip()
    return None


def _whatsapp_waiting(cell: object, at: Timestamp) -> str | None:
    """The time iLEAPP's WhatsApp says a message was scheduled for, unless the message's own time
    is that time or later: until then it had not gone out."""
    said = _text(cell)
    if said is None:
        return None
    due = _time(cell).utc
    if due is None:
        try:
            due = datetime.fromisoformat(said)
        except ValueError:
            return said
        due = due if due.tzinfo else due.replace(tzinfo=UTC)
    return None if at.utc is not None and due <= at.utc else said


# arroyo.db's own states: PREPARING, SENDING, COMMITTED, FAILED and the like. Every message on
# the public Android 13 and iOS 15 phones is COMMITTED.
_SNAPCHAT_SENT = ("Message State Type", frozenset({"COMMITTED"}))

CHAT_SPECS: dict[tuple[str, str], ChatSpec] = {
    ("ALEAPP", "instagramDirectMessages"): ChatSpec("Instagram", "Sender ID", True),
    ("ALEAPP", "kik_messages"): ChatSpec("Kik Messenger", "Partner JID"),
    ("ALEAPP", "get_snapchat_arroyo_messages"): ChatSpec(
        "Snapchat", "Sender ID", True, live=("Record Origin", "Live"), state=_SNAPCHAT_SENT
    ),
    ("ALEAPP", "get_tikTok"): ChatSpec("TikTok"),
    ("ALEAPP", "get_whatsapp_one_to_one_messages"): ChatSpec(
        "WhatsApp", "Sending Party JID", system=("Message Type", "System Message")
    ),
    ("iLEAPP", "DiscordChatsA"): ChatSpec("Discord", "Sender ID", True),
    ("iLEAPP", "facebookMessengerChats"): ChatSpec("Facebook Messenger", "Sender ID", True),
    ("iLEAPP", "groupMeMessages"): ChatSpec("GroupMe"),
    ("iLEAPP", "instagram_threads"): ChatSpec("Instagram", "Sender ID", True),
    ("iLEAPP", "kikMessages"): ChatSpec("Kik Messenger"),
    ("iLEAPP", "get_signalIOSMessages"): ChatSpec("Signal", "Author"),
    ("iLEAPP", "telegramMessages"): ChatSpec(
        "Telegram", waiting=("Media and Action Details", _telegram_waiting)
    ),
    ("iLEAPP", "tiktok_messages"): ChatSpec("TikTok", "Sender", True),
    ("iLEAPP", "viber_chats"): ChatSpec("Viber", "Sender (Phone)"),
    ("iLEAPP", "whatsAppMessages"): ChatSpec(
        "WhatsApp", "From ID", waiting=("Metadata Field 226", _whatsapp_waiting)
    ),
    # Added after #264, each checked against the UFDR import of the same public phone.
    ("ALEAPP", "get_telegramMessages"): ChatSpec(
        "Telegram",
        "Sender ID",
        sender_id_outgoing=True,
        view={
            "textColumn": "Message",
            "directionColumn": "Direction",
            "directionSentValue": "Outgoing",
            "timeColumn": "Timestamp",
            "conversationDiscriminatorColumn": "Dialog ID",
            "conversationLabelColumn": "Chat",
            "senderColumn": "Sender",
            "mediaColumn": "Recorded Media Path",
        },
        live=("Record Origin", "Live"),
        call_notices=True,
    ),
    ("iLEAPP", "snapchatMessages"): ChatSpec(
        "Snapchat", "Sender Username", True, live=("Record Origin", "Live"), state=_SNAPCHAT_SENT
    ),
}
# Direction values that mean received, beside the view's own sent value.
_CHAT_IN = {"incoming", "received", "inbound", "in"}


def _chat_direction(value: object, sent: object) -> MessageDirection:
    v = _text(value)
    if v is None:
        return MessageDirection.UNKNOWN
    if v == str(sent).strip():
        return MessageDirection.OUTGOING
    if str(sent).strip() in ("1", "True", "true") and v in ("0", "False", "false"):
        return MessageDirection.INCOMING
    return MessageDirection.INCOMING if v.lower() in _CHAT_IN else MessageDirection.UNKNOWN


# what LEAPP writes for the phone's own side, no name of anyone
_OWN_LABELS = ("signed-in account", "local user")
# what an app writes for an account it no longer names, which any number of people may share
_NO_NAMES = "instagram user, facebook user, deleted account, deleted user".split(", ")


def _chat_ident(v: object) -> str | None:
    """A sender id as stored; a group's id (WhatsApp '@g.us') or a placeholder is not a
    person's account."""
    s = _ident(v)
    if s is None or s.endswith("@g.us") or s.lower() in _OWN_LABELS:
        return None
    return s


def _chat_messages(c: _Ctx) -> None:
    """A chat app's messages through LEAPP's conversation view: one message per row."""
    spec = CHAT_SPECS[(c.lava.leapp_name, c.art.key)]
    view = spec.view or c.art.data_views.get("conversation") or {}
    col = {} if spec.view else c.art.column_map

    def header(key: str) -> str | None:
        name = view.get(key)
        return col.get(str(name), str(name)) if name else None

    h_text, h_dir, h_time = header("textColumn"), header("directionColumn"), header("timeColumn")
    h_sender, h_convo = header("senderColumn"), header("conversationDiscriminatorColumn")
    h_label, h_media = header("conversationLabelColumn"), header("mediaColumn")
    if not (h_text and h_dir and h_time):
        c.tc.header_notes.append("LEAPP's conversation view for this table names no text, "
                                 "direction or time column, so nothing was read.")  # fmt: skip
        c.failed = "LEAPP's conversation view for it names no text, direction or time column"
        return
    wanted = [h_text, h_dir, h_time, h_sender, h_convo, h_label, h_media, spec.sender_id]
    wanted += [x[0] for x in (spec.live, spec.system) if x]
    if not _has_columns(c, [h for h in wanted if h]):
        return
    heads = c.lava.headers(c.art)
    has_state = spec.state is not None and spec.state[0] in heads
    h_waiting = sorted(h for h in heads if spec.waiting and h.startswith(spec.waiting[0]))
    for rowid, r in c.lava.rows(c.art):
        c.tc.rows_read += 1
        loc = f"{c.art.table}/rowid={rowid}"
        direction = _chat_direction(r.get(h_dir), view.get("directionSentValue"))
        if direction is MessageDirection.UNKNOWN:
            c.flag("direction_not_stated", loc)
        # the view's sender column, when it is not the id column itself, is a display name
        name = _text(r.get(h_sender)) if h_sender and h_sender != spec.sender_id else None
        if name is not None:  # iLEAPP writes "Ann Lee (Local User)" for the phone's own side
            name = re.sub(r"(?i)\s*\(local user\)$", "", name)
            name = None if name.lower() in ("", *_OWN_LABELS) else name
        kept = None if (name or "").lower() in _NO_NAMES else name
        sid = _chat_ident(r.get(spec.sender_id)) if spec.sender_id else None
        if direction is MessageDirection.OUTGOING:
            sid = sid if spec.sender_id_outgoing else None
            sender = _party(sid, owner=True, name=kept) if sid else None
        elif direction is MessageDirection.INCOMING:
            # a display name alone is not taken as an account: two people can share one
            sender = _party(sid, name=kept) if sid else None
            if sender is None:
                c.flag("sender_name_only" if name else "received_without_sender", loc)
        else:
            sender = None
        recovered = bool(spec.live) and _text(r.get(spec.live[0])) != spec.live[1]
        text = str(r.get(h_text) or "")
        if spec.call_notices and (notice := _CALL_NOTICE_FORM.match(text)):
            _call_notice(c, spec.app, loc, notice, direction, sender, recovered, r.get(h_time))
            continue
        if spec.call_notices and _CALL_NOTICE_LEAD.match(text):
            c.flag("call_notice_shape_not_checked", loc)
            c.lava.calls_without_sides[spec.app] += 1
        convo = _text(r.get(h_convo)) if h_convo else None
        chat_key = f"chat:{convo}" if convo else f"row:{loc}"
        if spec.system and _text(r.get(spec.system[0])) == spec.system[1]:
            # a notice the app wrote itself: no person sent it
            c.flag("system_row", loc)
            if sender is not None:
                c.w.account(spec.app, sender, loc, chat_key)
            direction, sender = MessageDirection.UNKNOWN, None
        elif spec.state and direction is MessageDirection.OUTGOING:
            said = _text(r.get(spec.state[0]))
            if not has_state:  # a table without the column cannot say
                _not_shown_as_sent(c, "sent_not_stated", loc, [], spec.app, chat_key, sender)
            elif said not in spec.state[1]:
                _not_shown_as_sent(
                    c, "not_shown_as_sent", loc, [[spec.state[0], said or ""]], spec.app, chat_key,
                    sender,
                )  # fmt: skip
            if not has_state or said not in spec.state[1]:
                direction, sender = MessageDirection.UNKNOWN, None
        elif direction is MessageDirection.UNKNOWN:
            _state_open(c, loc, [[h_dir, _text(r.get(h_dir)) or ""]])
        elif spec.waiting and direction is MessageDirection.OUTGOING:
            ts = _time(r.get(h_time))
            if says := [[h, v] for h in h_waiting if (v := spec.waiting[1](r.get(h), ts))]:
                _not_shown_as_sent(c, "not_shown_as_sent", loc, says, spec.app, chat_key, sender)
                direction, sender = MessageDirection.UNKNOWN, None
        title = (_text(r.get(h_label)) if h_label else None) or convo
        media = _text(r.get(h_media)) if h_media else None
        _add_message(
            c, spec.app, loc, chat_key, title, sender, [], direction,
            _time(r.get(h_time)), text,
            [PurePosixPath(media).name if "/" in media else media] if media else [],
        )  # fmt: skip
        if recovered:
            # A row recovered from the database's free space or journal can repeat a live
            # one (Telegram on the public Android 13 phone): a count over it never passes.
            c.flag("recovered_record_may_repeat_another", loc)
            c.w.cov.numbered_copy_records.append(f"msg:{c.w.src}:{loc}")


# A row is a call notice only when its whole text has the form ALEAPP writes for one (its
# telegramAndroid.py at ed1b63d: the call id, then an outcome and a length when the record holds
# them), so a message someone typed that only starts like one stays a message (Claude review and
# CodeRabbit on #268). The chat table names no service rows, so a typed text in exactly this form
# cannot be told from a notice.
_CALL_NOTICE_FORM = re.compile(
    r"^\[Phone call \(call id -?\d+"
    r"(?:, outcome (?P<outcome>missed|disconnected|hung up|busy|unknown))?"
    r"(?:, duration seconds (?P<seconds>-?\d+))?\)\]$"
)
# Text that opens like a notice: one not in the whole form above is kept as a message, flagged,
# and keeps the app's calls from being held in full (Claude review on #268).
_CALL_NOTICE_LEAD = re.compile(r"^\[Phone call \(call id -?\d+\b")
# Only a notice of a call that was answered and hung up, with its length, was checked: on the
# public Android 13 phone each one matched a UFDR Telegram call on time, direction, caller and
# length.
_CHECKED_OUTCOME = "hung up"


def _call_notice(
    c: _Ctx,
    app: str,
    loc: str,
    notice: re.Match[str],
    direction: MessageDirection,
    sender: Party | None,
    recovered: bool,
    raw_time: object,
) -> None:
    """A chat row that records a call: stored as a call of the app, never as a message. Only a
    live notice of a call that was answered and hung up, in a stated direction, keeps its sides:
    the sender places the call. Any other notice is stored with no sides and flagged, so the
    app's calls are not held in full."""
    seconds = notice["seconds"]
    checked = (
        notice["outcome"] == _CHECKED_OUTCOME
        and seconds is not None
        and not seconds.startswith("-")
    )
    kind = {MessageDirection.OUTGOING: CallDirection.OUTGOING,
            MessageDirection.INCOMING: CallDirection.INCOMING}.get(direction)  # fmt: skip
    frm: Party | None = sender
    if recovered:
        c.flag("recovered_record_may_repeat_another", loc)
        c.w.cov.numbered_copy_records.append(f"call:{c.w.src}:{loc}")
    if not checked or kind is None or recovered or sender is None:
        if not checked:
            # a notice with no direction is flagged direction_not_stated with the chat's rows
            c.flag("call_not_incoming_outgoing_or_missed", loc)
        elif sender is None and kind is CallDirection.OUTGOING:
            # an incoming one is flagged received_without_sender with the chat's rows
            c.flag("sent_without_own_account", loc)
        if sender is not None and sender.identifier:
            c.w.account(app, sender, loc, f"row:{loc}")
        kind, frm = CallDirection.UNKNOWN, None
    c.flag("call_notice_read_as_call", loc)
    # a stated length int() refuses or SQLite cannot hold is unknown and flagged, never a crash
    # of the import (CodeRabbit on #269); an unchecked notice's length is not taken at all
    length = _whole_seconds(seconds) if checked else None
    _add_call(c, app, loc, frm, None, kind, _time(raw_time), length, None,
              seconds if checked else None)  # fmt: skip
    c.lava.extra_kinds.add(RecordKind.CALLS)


# A conversation name that is a phone number or an address, so it names the other party.
_IDENT_RE = re.compile(r"^(?:\+?[\d\s().-]{5,}|[^@\s]+@[^@\s]+)$")


_MAX_SQLITE_INT = 2**63 - 1


def _whole_seconds(text: str | None) -> int | None:
    """A duration in whole seconds, or None when the text is not one: not isdigit, since int()
    refuses '²', and more digits than int() reads is unknown too; _add_call drops a value past
    SQLite's range (CodeRabbit on #269)."""
    return _hms(text) if text and text.isdecimal() else None  # seconds only, never h:mm:ss


def _add_call(
    c: _Ctx,
    app: str,
    loc: str,
    frm: Party | None,
    to: Party | None,
    direction: CallDirection,
    ts: Timestamp,
    duration: int | None,
    deleted: bool | None,
    raw_duration: object = None,
    kind: tuple[CallKind, str | None] | None = None,
) -> None:
    w = c.w
    if duration is not None and not 0 <= duration <= _MAX_SQLITE_INT:
        duration = None  # SQLite cannot hold it; the call is kept (CodeRabbit on #269)
    if duration is None and _text(raw_duration) is not None:
        # a length the row states but Mabillon could not read: say why it is unknown
        # (Claude review and CodeRabbit on #269)
        c.flag("duration_not_readable", loc)
    scope = f"row:{loc}"
    from_id = w.account(app, frm, loc, scope) if frm and frm.identifier else None
    to_id = w.account(app, to, loc, scope) if to and to.identifier else None
    if from_id is None and to_id is None:
        # No check can find a call that names neither side (no direction, or no number on
        # either end), so the call log is then not held in full (CodeRabbit on #264).
        c.lava.calls_without_sides[app] += 1
        if c.art.key in NATIVE_CALL_KEYS:
            # whichever app the row names (CallKit providers on iOS): the phone's own call
            # table is then not held in full (Claude review on #268)
            c.lava.native_calls_not_held += 1
    w.calls.append(
        (f"call:{w.src}:{loc}", w.src, loc, w.dev, app, from_id, to_id, direction.value,
         *_ts_cols(ts), duration, _db_bool(deleted))
    )  # fmt: skip
    if kind is not None:
        w.call_kinds.append((f"call:{w.src}:{loc}", kind[0].value, kind[1]))
    if ts.utc is None:
        c.flag("no_time", loc)
    c.tc.rows_imported += 1


def _ios_calls(c: _Ctx) -> None:
    """iLEAPP `callHistory`: one row per call."""
    for rowid, r in c.lava.rows(c.art):
        c.tc.rows_read += 1
        loc = _loc(c.art.table, "rowid", rowid, rowid)
        provider = _text(r.get("Service Provider")) or ""
        app = IOS_CALL_APPS.get(provider.lower(), provider or "unknown")
        other = _party(_ident(r.get("Phone Number")))
        d = (_text(r.get("Call Direction")) or "").lower()
        answered = (_text(r.get("Answered")) or "").lower()
        if d == "outgoing":
            direction, frm, to = CallDirection.OUTGOING, None, other
        elif d == "incoming":
            missed = answered == "no"
            direction = CallDirection.MISSED if missed else CallDirection.INCOMING
            frm, to = other, None
        else:
            direction, frm, to = CallDirection.UNKNOWN, None, None
            c.flag("direction_not_stated", loc)
            if other.identifier:
                c.w.account(app, other, loc, f"row:{loc}")
        raw_kind = _text(r.get("Call Type"))
        kind = _IOS_CALL_KINDS.get((raw_kind or "").casefold())
        _add_call(
            c, app, loc, frm, to, direction, _time(r.get("Starting Timestamp")),
            _seconds(r.get("Call Duration")), None, r.get("Call Duration"),
            (kind, raw_kind) if kind is not None else None,
        )  # fmt: skip


_ANDROID_TELEPHONY = "com.android.phone"


def _call_sides(
    c: _Ctx,
    app: str,
    loc: str,
    direction: CallDirection,
    other: Party | None,
    owner: Party | None,
) -> tuple[Party | None, Party | None]:
    """(from, to) of a call. A call of unknown direction stores neither side, since either may
    have placed it, but both accounts are still recorded."""
    if direction is CallDirection.OUTGOING:
        return owner, other
    if direction is CallDirection.UNKNOWN:
        for p in (other, owner):
            if p and p.identifier:
                c.w.account(app, p, loc, f"row:{loc}")
        return None, None
    return other, owner


def _android_calls(c: _Ctx) -> None:
    """ALEAPP `get_calllog`: one row per call."""
    for rowid, r in c.lava.rows(c.art):
        c.tc.rows_read += 1
        loc = _loc(c.art.table, "rowid", rowid, rowid)
        other = _party(_ident(r.get("Partner")))
        own = _ident(r.get("Phone Account Address"))
        owner = _party(own, owner=True) if own else None
        raw_type = _text(r.get("Raw Call Type (as stored)"))
        direction = _ANDROID_CALL_DIR.get(raw_type or "", CallDirection.UNKNOWN)
        if direction is CallDirection.UNKNOWN:
            c.flag("call_type_not_incoming_outgoing_or_missed", loc)
            c.w.cov.unmapped_direction_values[str(raw_type)] += 1
        package = _text(r.get("Phone Account Package"))
        other_app = False
        if package != _ANDROID_TELEPHONY:
            # An app that places calls through Android's telecom service (a VoIP app) can write
            # them here, so no app's own call table holds every call it made; a row that names
            # no package may be one too.
            c.lava.calls_from_other_packages += 1
            if package:
                # Another app's call is not a phone call: it is kept with neither side, so no
                # check reads it as one, and the call log is not held in full (Claude review).
                other_app = True
                c.flag("call_placed_by_another_app", loc)
            else:
                # kept as a phone call, but the call log is not held in full (Claude review)
                c.lava.native_calls_not_held += 1
                c.flag("call_package_not_stated", loc)
        frm, to = _call_sides(
            c, "unknown", loc, CallDirection.UNKNOWN if other_app else direction, other, owner
        )
        dur = _text(r.get("Duration in Secs"))
        deleted = _text(r.get("Deleted"))
        _add_call(
            c, "unknown", loc, frm, to, direction, _time(r.get("Call Date")),
            _whole_seconds(dur),
            None if deleted is None else deleted not in ("0", "False", "false"),
            dur,
            (CallKind.VOICEMAIL, raw_type) if raw_type == _ANDROID_VOICEMAIL else None,
        )  # fmt: skip


@dataclass(frozen=True)
class CallSpec:
    """A chat app's call log as LEAPP writes it: one row per call. Only tables checked call by
    call against a UFDR of the same public test phone are listed (docs/ingest/leapp.md)."""

    app: str  # the app name every importer gives it (as a UFDR names it)
    time: str  # header of the call's start (LEAPP UTC epoch)
    direction: str  # header saying Incoming or Outgoing
    other: str  # header holding the other party's account id
    duration: str | None = None  # header holding the length (seconds or H:M:S)
    end: str | None = None  # header holding the end time, when no length is given
    owner: str | None = None  # header holding the phone's own account id
    group: str | None = None  # header naming a group call: its parties are not known
    # header of the call's own id, where the table writes a row for each other party of one call
    call_id: str | None = None
    missed: str | None = None  # header that is "Yes" on a missed call
    # (header, value) every call must show to be read; another value is a shape not checked
    expect: tuple[tuple[str, str], ...] = ()
    empty: tuple[str, ...] = ()  # headers empty on every checked call; a value is not read
    # False when a call with more than one other party cannot be told from a two-party call, so
    # the table never holds every party of the app's calls and the app is never read in full
    all_parties: bool = True

    def columns(self) -> list[str]:
        named = [self.time, self.direction, self.other, self.duration, self.end, self.owner,
                 self.group, self.call_id, self.missed,
                 *(h for h, _ in self.expect), *self.empty]  # fmt: skip
        return [h for h in named if h]


CALL_SPECS: dict[tuple[str, str], CallSpec] = {
    ("ALEAPP", "get_whatsapp_call_logs"): CallSpec(
        "WhatsApp",
        "Call Start Timestamp",
        "Call Direction",
        "Caller JID",
        duration="Call Duration",
        group="Group Name",
        # Group Name is the subject of the group chat a call was placed from; a group call
        # started outside a group chat has none, and ALEAPP does not read its participants
        # (Claude review on #268), so it reads as a call with the caller alone.
        all_parties=False,
    ),  # fmt: skip
    ("ALEAPP", "get_Viber"): CallSpec(
        "Viber",
        "Call Start Time",
        "Call Direction",
        "Phone Number",
        end="Call End Time (computed: start + duration)",
    ),  # fmt: skip
    # ALEAPP writes the other party in From ID on both incoming and outgoing calls; To ID was
    # empty on every checked call.
    ("ALEAPP", "get_line_calls"): CallSpec(
        "Line",
        "Start Time",
        "Direction",
        "From ID",
        end="End Time",
        empty=("To ID",),
    ),  # fmt: skip
    ("iLEAPP", "whatsAppCallHistory"): CallSpec(
        "WhatsApp",
        "Starting Timestamp",
        "Direction",
        "Contact ID",
        duration="Duration H:M:S",
        group="Group JID",
        call_id="Call ID",
        missed="Missed",
    ),  # fmt: skip
    ("iLEAPP", "lineCalls"): CallSpec(
        "Line",
        "Call Started",
        "Direction",
        "Contact MID",
        duration="Duration (seconds)",
        owner="Account ID",
        expect=(("Result (as stored)", "NORMAL"),),
    ),  # fmt: skip
}


def _hms(t: str | None) -> int | None:
    """parse_duration, with a value int() refuses (more digits than Python reads) unknown, so
    the call is kept and the import goes on (CodeRabbit on #269)."""
    try:
        return parse_duration(t)
    except ValueError:
        return None


def _seconds(v: object) -> int | None:
    """A length in whole seconds: '104', '00:01:44' or '83.0'."""
    t = _text(v)
    if t is None:
        return None
    try:
        n = parse_duration(t)
    except ValueError:
        return None  # digits int() refuses: unknown, never a rounded float (CodeRabbit)
    if n is not None:
        return n
    try:
        f = float(t)
    except ValueError:
        return None
    return int(f) if math.isfinite(f) and f >= 0 else None


def _app_calls(c: _Ctx) -> None:
    """A chat app's call log (CALL_SPECS): one call per row. A call whose direction, group or
    other columns are not what was checked is imported with direction unknown and no sides, and
    flagged, so the app's calls are not held in full."""
    spec = CALL_SPECS[(c.lava.leapp_name, c.art.key)]
    if not _has_columns(c, spec.columns()):
        return
    several = _group_calls(c, spec) if spec.call_id else set()
    for rowid, r in c.lava.rows(c.art):
        c.tc.rows_read += 1
        loc = _loc(c.art.table, "rowid", rowid, rowid)
        if spec.call_id and _text(r.get(spec.call_id)) in several:
            continue  # stored by _group_calls
        d = (_text(r.get(spec.direction)) or "").lower()
        direction = {"incoming": CallDirection.INCOMING, "outgoing": CallDirection.OUTGOING}.get(
            d, CallDirection.UNKNOWN
        )
        if spec.missed:
            # only "No", and "Yes" on an incoming call, were checked (CodeRabbit on #268)
            missed = (_text(r.get(spec.missed)) or "").lower()
            if missed == "yes" and direction is CallDirection.INCOMING:
                direction = CallDirection.MISSED
            elif missed != "no":
                direction = CallDirection.UNKNOWN
        unchecked = [h for h, v in spec.expect if _text(r.get(h)) != v]
        unchecked += [h for h in spec.empty if _text(r.get(h))]
        if spec.group and _text(r.get(spec.group)):
            c.flag("group_call_parties_not_read", loc)
            direction = CallDirection.UNKNOWN
        elif direction is CallDirection.UNKNOWN or unchecked:
            c.flag("call_not_incoming_outgoing_or_missed", loc)
            direction = CallDirection.UNKNOWN
        other = _party(_ident(r.get(spec.other)))
        own = _ident(r.get(spec.owner)) if spec.owner else None
        owner = _party(own, owner=True) if own else None
        frm, to = _call_sides(c, spec.app, loc, direction, other, owner)
        start = _time(r.get(spec.time))
        raw = r.get(spec.duration) if spec.duration else None
        length = _seconds(raw)
        if spec.end and start.utc is not None:
            end = _time(r.get(spec.end))
            if end.utc is not None and end.utc >= start.utc:
                length = int((end.utc - start.utc).total_seconds())
        _add_call(c, spec.app, loc, frm, to, direction, start, length, None, raw)


def _group_calls(c: _Ctx, spec: CallSpec) -> set[str]:
    """Store each call the table writes on several rows, one for each other party, all with its id
    (iLEAPP's WhatsApp calls, where only the row of whoever started it is Incoming): one group
    call, with no direction and no side, and everyone its rows name listed. Returns their ids."""
    rows: dict[str, list[tuple[int, dict[str, Any]]]] = defaultdict(list)
    for rowid, r in c.lava.rows(c.art):
        if call_id := _text(r.get(spec.call_id or "")):
            rows[call_id].append((rowid, r))
    several: dict[str, list[tuple[int, dict[str, Any]]]] = {}
    for call_id, group in rows.items():
        if len({_ident(r.get(spec.other)) for _, r in group}) > 1:
            several[call_id] = group
        elif len(group) > 1:  # one other party: maybe one call held twice, each with its sides
            locs = [_loc(c.art.table, "rowid", rowid, rowid) for rowid, _ in group]
            c.w.cov.numbered_copy_records += [f"call:{c.w.src}:{x}" for x in locs]
            for x in locs[1:]:
                c.flag("call_id_of_another_row", x)
    for group in several.values():
        loc = _loc(c.art.table, "rowid", group[0][0], group[0][0])
        c.note_parts(group, loc)
        named = {
            c.w.account(spec.app, _party(who), loc, f"row:{loc}")
            for _, r in group
            for h in (spec.other, spec.owner)
            if h and (who := _ident(r.get(h)))
        }
        starts = [t for _, r in group if (t := _time(r.get(spec.time))).utc is not None]
        start = min(starts, key=lambda t: t.utc or datetime.max) if starts else _time(None)
        raw = [r.get(spec.duration) for _, r in group] if spec.duration else []
        lengths = {n for x in raw if (n := _seconds(x)) is not None}
        c.flag("rows_of_one_group_call", loc)
        c.tc.flag_counts["rows_grouped_into_one_call"] += len(group) - 1
        mid = f"call:{c.w.src}:{loc}"
        c.w.cov.no_side[mid] = sorted({*named, UNREAD})
        # each party's row may state its own length: the longest is the call's
        _add_call(c, spec.app, loc, None, None, CallDirection.UNKNOWN, start,
                  max(lengths, default=None), None, next(filter(None, raw), None))  # fmt: skip
    return {*several}


def _entries(v: object) -> list[str]:
    """'Mobile: +1 555 0100' lines (iLEAPP joins them with carriage returns) -> the values."""
    s = _text(v)
    if s is None:
        return []
    out = []
    for line in (ln.strip() for ln in s.splitlines()):
        if not line:
            continue
        label, sep, value = line.partition(": ")
        out.append(value.strip() if sep and value.strip() else line)
    return out


def _add_contact(c: _Ctx, loc: str, name: str | None, idents: list[str]) -> None:
    w = c.w
    idents = list(dict.fromkeys(i for i in idents if i))
    if not idents:
        idents = [""]
        w.cov.counters["contacts_without_identifier"] += 1
    for n, ident in enumerate(idents, start=1):
        w.contacts.append((f"contact:{w.src}:{loc}#{n}", w.src, loc, w.dev, name, ident))
    c.tc.rows_imported += 1


def _ios_contacts(c: _Ctx) -> None:
    """iLEAPP `addressBook`: one row per contact; numbers and addresses one per line."""
    for rowid, r in c.lava.rows(c.art):
        c.tc.rows_read += 1
        loc = _loc(c.art.table, "rowid", rowid, rowid)
        name = _text(r.get("Display Name")) or " ".join(
            p for p in (_text(r.get(k)) for k in ("First Name", "Middle Name", "Last Name")) if p
        ) or _text(r.get("Company"))  # fmt: skip
        idents = _entries(r.get("Phone Numbers")) + _entries(r.get("Email addresses"))
        _add_contact(c, loc, name or None, idents)


def _android_contacts(c: _Ctx) -> None:
    """ALEAPP `contacts`: one row per number or address, with the contact's display name."""
    for rowid, r in c.lava.rows(c.art):
        c.tc.rows_read += 1
        loc = _loc(c.art.table, "rowid", rowid, rowid)
        ident = _text(r.get("Phone Number")) or _text(r.get("Email Address"))
        _add_contact(c, loc, _text(r.get("Display Name")), [ident] if ident else [])


@dataclass(frozen=True)
class Spec:
    kind: RecordKind
    read: Callable[[_Ctx], None]
    # Columns the mapper reads for time, direction, parties or text. A table without one of them
    # is not read: an empty column would read as no sender, no text or no direction on every row.
    required: tuple[str, ...] = ()


# (tool, LEAPP's function name for the artifact) -> how Mabillon reads it
SPECS: dict[tuple[str, str], Spec] = {
    ("iLEAPP", "sms"): Spec(
        RecordKind.CHATS,
        _ios_sms,
        (
            "Message Row ID",
            "Message Timestamp",
            "From Me",
            "Sender",
            "Message",
            "Chat ID",
            "Chat Participants",
            "Destination Caller ID",
            "Account",
            "Attachment Name",
        ),
    ),
    ("iLEAPP", "callHistory"): Spec(
        RecordKind.CALLS,
        _ios_calls,
        (
            "Starting Timestamp",
            "Call Direction",
            "Answered",
            "Phone Number",
            "Service Provider",
            "Call Duration",
        ),
    ),
    ("iLEAPP", "addressBook"): Spec(RecordKind.CONTACTS, _ios_contacts),
    ("ALEAPP", "get_sms_mms"): Spec(
        RecordKind.SMS, _android_sms, ("Date", "Type", "Address", "Body", "MSG ID", "Thread ID")
    ),
    ("ALEAPP", "get_sms_mms_mms"): Spec(
        RecordKind.SMS,
        _android_mms,
        (
            "Date",
            "Direction",
            "From Address",
            "To Address",
            "Cc",
            "Bcc",
            "Body",
            "Media",
            "MSG ID",
            "Thread ID",
        ),
    ),
    ("ALEAPP", "get_googleMessages"): Spec(
        RecordKind.SMS,
        _android_google_messages,
        (
            "Message Timestamp",
            "Direction",
            "Message Sender",
            "Message",
            "Conversation ID",
            "Other Participant/Conversation Name",
            "Attachment Location",
            "Message Type",
        ),
    ),
    ("ALEAPP", "get_calllog"): Spec(
        RecordKind.CALLS,
        _android_calls,
        (
            "Call Date",
            "Raw Call Type (as stored)",
            "Partner",
            "Phone Account Address",
            "Phone Account Package",
            "Duration in Secs",
        ),
    ),
    ("ALEAPP", "contacts"): Spec(RecordKind.CONTACTS, _android_contacts),
}
# Read elsewhere: listed as not imported with this reason instead of the general one.
SAME_RECORDS = {
    ("ALEAPP", "get_sms_mms_combined"): "the same messages as SMS Messages and MMS Messages",
}
ORDER = [RecordKind.CONTACTS, RecordKind.CHATS, RecordKind.SMS, RecordKind.CALLS]


# ---------------------------------------------------------------- the device


@dataclass(frozen=True)
class ZoneSource:
    """Where a LEAPP artifact writes the phone's time zone, as its parser at the pinned commit
    writes it (only the parser's query and headers are read, never its notes).

    A row table holds one zone per row in `zone`, with the time the phone recorded it in `time`
    (LEAPP's UTC epoch, or `time_text`: a 'YYYY-MM-DD HH:MM:SS' UTC text). A property table
    holds the zone as the value of one property (`prop` names the property header and the
    value header, `prop_name` the property); `time_prop` names the property holding its time,
    in the same `group` (a column naming the report the two rows came from). `offset` is a
    column stating the phone's seconds from UTC beside the name: a row whose name does not have
    that offset at that time is a clash (counted, and the phone then gets no zone). A value in
    `no_zone` states that the phone recorded none (not a zone, not a value that cannot be read);
    with `raw_prop` it may also stand for a zone the parser could not name: the raw property
    settles it, and when none does it is a value that cannot be read."""

    zone: str = "Timezone"
    time: str | None = "Timestamp"
    time_text: bool = False
    prop: tuple[str, str] | None = None
    prop_name: str | None = None
    time_prop: str | None = None
    group: str | None = None
    offset: str | None = None
    no_zone: tuple[str, ...] = ()
    # property tables: (column, value) every row read must hold, e.g. the bug report's Origin
    origin: tuple[str, str] | None = None
    # a column that must hold a value for the row's time to be used: else the row is undated
    time_needs: str | None = None
    # (column, value): rows that only say the zone changed at their time, naming no zone; each
    # cuts the spans at its time and never counts as a zone or a value that cannot be read
    cut_event: tuple[str, str] | None = None
    # property tables: (property, origin) of the raw value read in place of a `no_zone` value
    # of the same group, since the parser writes that sentence also for a value it cannot name
    raw_prop: tuple[str, str] | None = None
    # (column, value): a row that holds it records the zone right after a change: it is a zone
    # point and also a cut at its time, like a logd change line
    change_trigger: tuple[str, str] | None = None
    # a zone recorded only at one moment late in the phone's life (a bug report, often taken at
    # extraction, where the phone may have changed zone to the lab's): it never sets the phone's
    # one zone on its own
    alone_sets_no_zone: bool = False


# Every artifact of the pinned LEAPP commits (ALEAPP ed1b63d, iLEAPP fb05694) that writes the
# phone's own zone. Zones that are not the phone's clock are never read: a weather or world
# clock city, a calendar's or an app account's zone, a fitness app's activity zone. Samsung's
# ContextLog `time_zone` column is not read either: its form is not stated by its parser. ALEAPP
# powerOffReset's Timezone Offset is an offset, not a zone, and is not read. iLEAPP's
# Ph087UFEDdevcievaluesplist TimeZone is not read: its parser reads any file named
# device_values.plist, whatever its origin, so nothing ties it to the phone. Samsung Digital
# Wellbeing's zone changes are read by their own change (#337), not here.
ZONE_SOURCES: dict[tuple[str, str], ZoneSource] = {
    # PowerLog's PLLocaleAgent_EventForward_TimeZone, with the offset the phone stated
    # A row's time is the log's clock corrected by its time-offset entries; with none, Time
    # Offset (seconds) is empty and the time is the uncorrected clock, so the row is undated
    # (powerlog.py _corrected_utc at fb05694; Claude review on #336).
    ("iLEAPP", "powerlogTimeZone"): ZoneSource(
        zone="Time Zone Name",
        offset="Seconds From GMT (as stored)",
        time_needs="Time Offset (seconds)",
        # a row PowerLog wrote on the system's zone-change notification (powerlog.py at
        # fb05694 writes Trigger as stored; Claude review on #336)
        change_trigger=("Trigger", "kCFTimeZoneSystemTimeZoneDidChangeNotification"),
    ),
    # Biome Device.TimeZone stream: the zone with its SEGB record time
    ("iLEAPP", "get_biomeDevTimeZone"): ZoneSource(time="SEGB Timestamp"),
    # com.apple.AppStore.plist lastBootstrapTimeZone (no time)
    ("iLEAPP", "timezone_info"): ZoneSource(
        zone="Property Value",
        time=None,
        prop=("Property", "Property Value"),
        prop_name="Last Bootstrap Timezone",
    ),  # fmt: skip
    # diagnostics logd: a "Time zone changed" line says the zone changed at its time and names
    # no zone; it only cuts spans
    ("iLEAPP", "diagnosticLogdEvents"): ZoneSource(
        zone="Event", time="Timestamp (UTC)", cut_event=("Event", "Time zone changed")
    ),
    ("ALEAPP", "get_battery_usage_v4"): ZoneSource(),
    # Android 14 keeps battery usage in com.android.settings' battery-usage-db-v9; ALEAPP
    # battery_usage_v9.py at ed1b63d writes the zone from each row's protobuf under "Timezone"
    ("ALEAPP", "get_battery_usage_v9"): ZoneSource(),
    # Device Health Services (turbo.db): battery_event and the Bluetooth battery table, each row
    # with the zone text it was stored with
    ("ALEAPP", "Turbo_Battery"): ZoneSource(),
    ("ALEAPP", "Turbo_Bluetooth"): ZoneSource(),
    # An Android bug report's persist.sys.timezone, as the zone the report's clock was read in,
    # at the report's time
    ("ALEAPP", "bugreport_device_facts"): ZoneSource(
        zone="Value",
        time=None,
        prop=("Fact", "Value"),
        prop_name="Time zone used for UTC values",
        time_prop="Report time (UTC)",
        group="Source File",
        time_text=True,
        no_zone=("none: the report records no usable time zone",),
        # bugreportDevice.py writes both rows with Origin 'derived', the zone from
        # dumpstate_reader's persist.sys.timezone only (no fallback): any other origin is not
        # this fact as that parser writes it, and is not read
        origin=("Origin", "derived"),
        # the "none" sentence is printed both when the property is missing and when it names a
        # zone the parser does not know (bugreportDevice.py at ed1b63d): the same report's
        # getprop persist.sys.timezone row then holds the value as recorded (Claude review)
        raw_prop=("persist.sys.timezone", "getprop"),
        alone_sets_no_zone=True,
    ),
}
# A log of the phone's zone changes: (tool, artifact) -> (time header, previous zone header, new
# zone header). ALEAPP swellbeing.py at ed1b63d writes `samsung_wellbeing_timezone` ("Samsung
# Digital Wellbeing - Timezone Changes") from dwbCommon.db's Logging rows for
# UsageDataManager::timeZoneChanged(). Read only when ZONE_SOURCES recorded no zone value at all
# (`_zone_from_change_log`).
ZONE_CHANGE_LOGS: dict[tuple[str, str], tuple[str, str, str]] = {
    ("ALEAPP", "samsung_wellbeing_timezone"): ("Timestamp", "Previous Timezone", "New Timezone"),
}
# Where LEAPP writes the phone's OS version: (tool, artifact) -> (property header, value header,
# properties joined in order).
OS_SOURCES: dict[tuple[str, str], tuple[str, str, tuple[str, ...]]] = {
    ("iLEAPP", "last_build"): ("Property", "Property Value", ("ProductName", "ProductVersion")),
    ("ALEAPP", "usagestatsVersion"): ("Property", "Property Value", ("Android Version",)),
}


def _zone(name: str | None) -> str | None:
    """A zone name the standard library knows ("America/New_York", "UTC"), else None. A value
    that names a folder of the zone database ("America") or is too long for a file name is no
    zone either (it raises OSError, not ZoneInfoNotFoundError: Claude review on #336)."""
    if not name or not name.strip() or name != name.strip():
        return None
    try:
        ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError, OSError):
        return None
    return name


def _text_utc(v: object) -> datetime | None:
    """A 'YYYY-MM-DD HH:MM:SS' text read as UTC, else None."""
    s = _text(v)
    try:
        return datetime.strptime(s, "%Y-%m-%d %H:%M:%S").replace(tzinfo=UTC) if s else None
    except ValueError:
        return None


# What _zone_rows yields for a row that only says the zone changed at its time (cut_event).
CUT = "\x00zone changed"
_JUST_BEFORE = timedelta(microseconds=1)


def _zone_rows(
    lava: Lava, art: Artifact, src: ZoneSource
) -> Iterator[tuple[str, datetime | None, str | None]]:
    """(zone text as stored, its UTC time or None, offset text or None) for each row of the
    artifact that records the phone's zone."""
    # A table with rows that lacks a column its source names is never read in part (a missing
    # column reads as empty on every row): it is refused here and listed as not read (Claude
    # review on #336).
    if lava.has_table(art):
        # the offset and the time-offset columns are optional: an older shape without them has
        # no clash check and undated rows (Claude review on #336)
        named = (src.zone, src.time, src.group, *(src.prop or ()))
        wanted = {c for c in (*named, *(src.origin[:1] if src.origin else ())) if c}
        missing = sorted(wanted - lava.headers(art))
        if missing and next(lava.rows(art), None) is not None:
            raise ValueError(
                f"its table has no column {', '.join(missing)}, a shape Mabillon has not checked"
            )
    if src.prop is not None:
        # A zone takes its time only from the one time row of its own group (the report it
        # came from): a group with no name, or with two times, leaves its zones undated.
        times: dict[str, set[datetime | None]] = defaultdict(set)
        raw_values: dict[str | None, list[str]] = defaultdict(list)
        if (src.time_prop is not None and src.group is not None) or src.raw_prop is not None:
            for _rowid, r in lava.rows(art):
                g = _text(r.get(src.group)) if src.group else None
                prop = _text(r.get(src.prop[0]))
                if src.raw_prop is not None and prop == src.raw_prop[0]:
                    if _text(r.get(src.origin[0] if src.origin else "")) == src.raw_prop[1]:
                        value = _text(r.get(src.prop[1]))
                        # a row of no named report belongs to no report: unrelated reports
                        # with an empty Source File never share their values (CodeRabbit on
                        # #388)
                        if value is not None and (g is not None or not src.group):
                            raw_values[g].append(value)
                    continue
                if src.origin and _text(r.get(src.origin[0])) != src.origin[1]:
                    continue
                if g is not None and prop == src.time_prop:
                    times[g].add(_text_utc(r.get(src.prop[1])))
        for _rowid, r in lava.rows(art):
            if _text(r.get(src.prop[0])) != src.prop_name:
                continue
            if src.origin and _text(r.get(src.origin[0])) != src.origin[1]:
                continue
            raw = _text(r.get(src.prop[1]))
            if raw is None:
                continue
            g = _text(r.get(src.group)) if src.group else None
            at = times.get(g, set()) if g is not None else set()
            when = next(iter(at)) if len(at) == 1 else None
            if raw in src.no_zone and (g is not None or not src.group) and raw_values.get(g):
                # the report recorded a zone the parser could not name: read the value as
                # recorded (a name this reader knows, or a value it cannot read)
                for value in raw_values[g]:
                    yield value, when, None
                continue
            yield raw, when, None
        return
    for _rowid, r in lava.rows(art):
        if src.cut_event is not None and _text(r.get(src.cut_event[0])) != src.cut_event[1]:
            continue
        raw = CUT if src.cut_event is not None else _text(r.get(src.zone))
        trig = src.change_trigger
        changed = trig is not None and _text(r.get(trig[0])) == trig[1]
        if raw is None and not changed:
            continue
        if src.time is None or (src.time_needs and _text(r.get(src.time_needs)) is None):
            # (a table without the time_needs column reads None here too: undated)
            when = None
        elif src.time_text:
            when = _text_utc(r.get(src.time))
        else:
            when = _time(r.get(src.time)).utc
        if changed:
            # the zone changed just before this row (a change row with no zone name still cuts:
            # Claude review on #336), which records the new zone: the cut goes a
            # microsecond earlier, so the row stays a point of its zone (Claude review on #336)
            try:
                cut_at = when - _JUST_BEFORE if when is not None else None
            except OverflowError:  # a row at the calendar's very first instant
                cut_at = None
            yield CUT, cut_at, None
        if raw is not None:
            yield raw, when, (_text(r.get(src.offset)) if src.offset else None)


def _offset_clashes(name: str, when: datetime | None, stated: str | None) -> bool:
    """True when the row states a whole number of seconds from UTC (written as an integer or a
    whole real, "-18000" or "-18000.0", at most 18 hours) that the named zone has neither at the
    row's time nor within an hour of it. A
    row with no time, an offset that is not a whole number, or a time at the calendar's edge
    (where no offset can be computed) is not checked."""
    if when is None or stated is None:
        return False
    try:
        seconds = float(stated)
    except ValueError:
        return False
    # no zone is more than 18 hours from UTC: a larger stated offset is not an offset to check
    # (and too large for a timedelta: Claude review on #336)
    if not math.isfinite(seconds) or seconds != int(seconds) or abs(seconds) > 18 * 3600:
        return False
    # The zone's offset at the row's time or within an hour of it: a row logged as the clock
    # changed for daylight time may state the offset of either side (Claude review on #336).
    try:
        z = ZoneInfo(name)
        had = {(when + timedelta(hours=h)).astimezone(z).utcoffset() for h in (-1, 0, 1)}
    except (OverflowError, ValueError):
        return False
    return timedelta(seconds=int(seconds)) not in had


def _zone_runs(found: list[tuple[str, str | None, datetime | None]]) -> list[dict[str, Any]]:
    """Each table's rows in time order, cut where the zone changes: (table, zone, first, last,
    rows) runs, undated rows as one run per table and zone with no times. A zone of None is a
    row this reader could not use (a value it cannot read, or a name beside an offset it lacks):
    it cuts the runs around it. The order a phone's zones came in, listed for the reader; the
    spans are built from every row (core.zones.zone_spans), not from these runs."""
    runs: list[dict[str, Any]] = []
    by_table: dict[str, list[tuple[datetime | None, str | None]]] = defaultdict(list)
    for table, name, when in found:
        by_table[table].append((when, name))
    for table, rows in sorted(by_table.items()):
        undated = Counter(name for when, name in rows if when is None)
        for name, n in sorted(undated.items(), key=lambda x: x[0] or ""):
            runs.append({"table": table, "zone": name, "first": None, "last": None, "rows": n})
        cur: dict[str, Any] | None = None
        dated = sorted(((w, n) for w, n in rows if w is not None), key=lambda x: (x[0], x[1] or ""))
        for when, name in dated:
            w = _iso(when)
            if cur is None or cur["zone"] != name:
                cur = {"table": table, "zone": name, "first": w, "last": w, "rows": 0}
                runs.append(cur)
            cur["last"] = w
            cur["rows"] += 1
    return sorted(runs, key=lambda r: (r["first"] or "", r["table"], r["zone"] or ""))


# A blank cell of a zone change log (ALEAPP's samsung_wellbeing_timezone splits Samsung's
# "prevTimezone( ), newTimezone( X)" into an empty Previous Timezone): it names no zone.
BLANK_CELL = ""


def _zone_from_change_log(
    log_rows: list[tuple[str, datetime | None, str | None, str | None]],
) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    """(the one zone the phone's zone change logs (ZONE_CHANGE_LOGS) name, as a zones_seen entry,
    else None; what the logs read when they named a zone but set none, else None), from the
    log rows `_change_log_rows` read. A change log names a zone it changed from and one it
    changed to, so it fails closed: no zone when no log row is there, when any value in either
    column is missing or not a zone name `_zone` reads, or when more than one zone appears across
    both columns. The second value says which (the tables, every zone name read and how many
    values were not read), so the coverage line says what was found instead of that nothing
    was; it never sets a zone."""
    if not log_rows:
        return None, None
    # a blank cell is no zone and no value not read: the log's non-blank cells decide
    names = {n for _t, _w, *pair in log_rows for n in pair if n is not None and n != BLANK_CELL}
    not_read = sum(1 for _t, _w, *pair in log_rows for n in pair if n is None)
    tables = list(dict.fromkeys(t for t, *_rest in log_rows))
    dated = [_iso(w) for _t, w, *_pair in log_rows if w is not None]
    if not_read or len(names) != 1:
        log = {"tables": tables, "rows": len(log_rows), "zones": sorted(names),
               "values_not_read": not_read}  # fmt: skip
        return None, log
    found = {"zone": next(iter(names)), "rows": len(log_rows),
             "first": min(dated) if dated else None, "last": max(dated) if dated else None,
             "tables": tables}  # fmt: skip
    return found, None


def _change_log_rows(
    lava: Lava, art: Artifact, src: tuple[str, str, str]
) -> Iterator[tuple[str, datetime | None, str | None, str | None]]:
    """(table, UTC time or None, zone changed from, zone changed to) for every row of one zone
    change log (ZONE_CHANGE_LOGS); a value `_zone` cannot read is None, and a blank cell is
    BLANK_CELL: a blank cell names no zone, so it is not another zone (v6 amendment 8, signed
    2026-12-25)."""

    # a missing column reads as empty on every row, which would now read as blank cells: a table
    # with rows that lacks a column is refused, as _zone_rows refuses one, and listed as not read
    # (review of #394)
    missing = sorted(set(src) - lava.headers(art))
    if missing and next(lava.rows(art), None) is not None:
        raise ValueError(
            f"its table has no column {', '.join(missing)}, a shape Mabillon has not checked"
        )

    def cell(v: object) -> str | None:
        text = _text(v)
        return BLANK_CELL if text is None else _zone(text)

    for _rowid, r in lava.rows(art):
        yield (art.table, _time(r.get(src[0])).utc, cell(r.get(src[1])), cell(r.get(src[2])))


# How far either side of a zone change log's dated rows two names must keep one clock to be
# read as one zone (a tzdata rename): over a year, so zones that differ only in summer (Denver
# and Phoenix, London and Reykjavik) are told apart in any season (Claude review on #336).
_LOG_CLOCK_MARGIN = timedelta(days=400)


def _log_one_clock(
    log_rows: list[tuple[str, datetime | None, str | None, str | None]],
) -> Callable[[set[str | None]], bool]:
    """A test, for sets of zone names, of whether they are one zone, or one clock from a year
    before the log's first dated row to a year after its last (never for a name that could
    not be read, and never over more than _LONGEST_SPAN). Results are kept per set."""
    dated = [w for _t, w, *_pair in log_rows if w is not None]
    window: tuple[datetime, datetime] | None = None
    if dated:
        try:
            window = (min(dated) - _LOG_CLOCK_MARGIN, max(dated) + _LOG_CLOCK_MARGIN)
        except OverflowError:  # a row at the very edge of the calendar
            window = None
    if window is not None and window[1] - window[0] > _LONGEST_SPAN:
        window = None
    seen: dict[frozenset[str | None], bool] = {}

    def one(names: set[str | None]) -> bool:
        key = frozenset(n for n in names if n != BLANK_CELL)  # a blank cell names no zone
        if key not in seen:
            if None in key:
                seen[key] = False
            elif len(key) <= 1:  # one zone, or none named: no other zone
                seen[key] = True
            elif window is None:
                seen[key] = False
            else:
                try:
                    seen[key] = same_clock(sorted(n for n in key if n), *window)
                except (OverflowError, ValueError):  # a window at the calendar's very edge
                    seen[key] = False
        return seen[key]

    return one


def device_facts(lava: Lava) -> dict[str, Any]:
    """The phone's time zone and OS as LEAPP's device tables state them. The zone is set only
    when every zone the phone recorded is the same one; a phone that recorded two or more gets
    none, since no one zone places all its records, and the expert enters it. So does a phone
    that recorded a zone value this reader cannot read beside the one it can (Greptile on
    #264), or a name beside an offset it does not have at that time: either may be another
    zone. zone_runs keeps every table's zones in time order."""
    zones: dict[str, dict[str, Any]] = {}
    invalid: Counter[str] = Counter()
    clashes: Counter[str] = Counter()
    tables_failed: dict[str, str] = {}
    cuts: list[datetime] = []
    cuts_undated = 0
    cut_tables: set[str] = set()
    report_tables: set[str] = set()
    found: list[tuple[str, str | None, datetime | None]] = []
    os_parts: dict[str, str] = {}
    os_from: str | None = None
    log_rows: list[tuple[str, datetime | None, str | None, str | None]] = []
    for art in lava.artifacts:
        lsrc = ZONE_CHANGE_LOGS.get((lava.leapp_name, art.key))
        if lsrc is not None and not lava.has_table(art):
            if _may_hold_records(lava, art):
                # listed with rows but not in the database: it may hold a change of zone
                tables_failed[art.table] = "its table is not in the database"
                found.append((art.table, None, None))
        elif lsrc is not None:
            try:
                log_rows += list(_change_log_rows(lava, art, lsrc))
            except (*db_errors.DatabaseError, ValueError) as e:
                tables_failed[art.table] = str(e)
                found.append((art.table, None, None))
        src = ZONE_SOURCES.get((lava.leapp_name, art.key))
        if src is not None and not lava.has_table(art) and _may_hold_records(lava, art):
            # listed with rows but not in the database: it may hold another zone
            tables_failed[art.table] = "its table is not in the database"
            found.append((art.table, None, None))
            src = None
        if src is not None:
            # A zone table that cannot be read is listed and may hold another zone, so the
            # phone then gets no zone; the import of its records goes on (Claude review on
            # #336).
            try:
                zone_rows = list(_zone_rows(lava, art, src))
            except (*db_errors.DatabaseError, ValueError) as e:
                # a change-log table may hold a change, a zone table another zone: both leave
                # the phone with no one zone
                tables_failed[art.table] = str(e)
                found.append((art.table, None, None))
                zone_rows = []
            if src.alone_sets_no_zone:
                report_tables.add(art.table)
            for raw, when, stated in zone_rows:
                # a sentence saying the source recorded no zone is skipped; one that may also
                # stand for a zone the parser could not name, and that its raw property did not
                # settle, is a value that cannot be read (Claude review on #336)
                if raw in src.no_zone and src.raw_prop is None:
                    continue
                if raw == CUT:
                    # an undated change line is a change at some unknown moment: it blocks the
                    # one zone and every span (Claude review on #336)
                    cut_tables.add(art.table)
                    if when is not None:
                        cuts.append(when)
                    else:
                        cuts_undated += 1
                    found.append((art.table, None, when))
                    continue
                name = _zone(raw)
                if name is None:
                    invalid[raw] += 1
                    found.append((art.table, None, when))
                    continue
                clash = _offset_clashes(name, when, stated)
                if clash:
                    clashes[f"{name} at {_iso(when)}, stated {stated} s from UTC"] += 1
                # a clashing row is no point in time a zone can be read from, but the phone did
                # record that name: it stays among the zones seen
                found.append((art.table, None if clash else name, when))
                z = zones.setdefault(
                    name, {"zone": name, "rows": 0, "first": None, "last": None, "tables": []}
                )
                z["rows"] += 1
                if art.table not in z["tables"]:
                    z["tables"].append(art.table)
                if when is not None:
                    w = _iso(when)
                    z["first"] = min(filter(None, (z["first"], w)))
                    z["last"] = max(filter(None, (z["last"], w)))
        osrc = OS_SOURCES.get((lava.leapp_name, art.key))
        if osrc is not None:
            for _rowid, r in lava.rows(art):
                prop, value = _text(r.get(osrc[0])), _text(r.get(osrc[1]))
                if prop in osrc[2] and value and prop not in os_parts:
                    os_parts[prop] = value
                    os_from = art.table
    for t in lava.tableless:
        key = (lava.leapp_name, t["key"])
        if (key in ZONE_SOURCES or key in ZONE_CHANGE_LOGS) and t["records"] != 0:
            tables_failed[t["name"]] = "the manifest names no table for it"
            found.append((t["name"], None, None))
    change_log: dict[str, Any] | None = None
    # A log row whose names, with every zone the tables name, are one clock around its time (one
    # zone, or a tzdata rename such as Asia/Calcutta and Asia/Kolkata) says no more than that
    # zone; any other log row is a change of zone at its time, cut like a logd line, so a
    # travelling phone's spans never run over a trip its log records (Claude review on #336).
    table_zones = set(zones)
    one_clock = _log_one_clock(log_rows)
    change_rows = [row for row in log_rows if not one_clock({row[2], row[3], *table_zones})]
    log_changed = bool(change_rows)
    logged, change_log = _zone_from_change_log(log_rows)
    logged_counts = False  # whether the log's rows are among the phone's zone records
    if change_log is not None and change_log["zones"]:
        # whether the log's names are one clock (a rename), for the validation driver
        change_log["one_clock"] = not change_log["values_not_read"] and one_clock(
            set(change_log["zones"])
        )
    if logged is not None and not zones:
        # no zone source named a zone: a change log that names one zone only gives it, unless
        # a zone value or table could not be read or a zone change was logged (each may be
        # another zone: the log's one zone is then not the phone's one zone)
        why = (
            "a zone table could not be read" if tables_failed
            else "a zone table recorded a value this reader cannot read" if invalid
            else "a zone change was logged" if cuts or cuts_undated
            else None
        )  # fmt: skip
        if why is None:
            zones[logged["zone"]] = logged
            logged_counts = True
        else:
            # kept, with why it set no zone, for the coverage page and the validation driver
            change_log = {"tables": logged["tables"], "rows": logged["rows"],
                          "zones": [logged["zone"]], "values_not_read": 0,
                          "not_used_because": why}  # fmt: skip
    elif zones:
        change_log = None  # beside the tables' own zones the log is read as changes only
        if logged is not None and table_zones == {logged["zone"]}:
            # the log agrees with the tables' one zone: it is one of that zone's sources (so a
            # bug report beside it is no longer the zone's only source: Claude review on #336)
            z = zones[logged["zone"]]
            z["tables"] += [t for t in logged["tables"] if t not in z["tables"]]
            # and its rows and dates, so the coverage line counts what the zone rests on
            # (CodeRabbit on #388)
            z["rows"] += logged["rows"]
            logged_counts = True
            z["first"] = min(filter(None, (z["first"], logged["first"])), default=None)
            z["last"] = max(filter(None, (z["last"], logged["last"])), default=None)
    if log_changed and (zones or invalid):
        for table, when, *_names in change_rows:
            if when is not None:
                cuts.append(when)
            else:
                cuts_undated += 1
            cut_tables.add(table)
            found.append((table, None, when))
    found_names = sorted(zones)
    # every zone named only by a source that never sets the zone alone (a bug report)
    only_report = bool(found_names) and all(
        set(zones[n]["tables"]) <= report_tables for n in found_names
    )
    os_props = next((o[2] for k, o in OS_SOURCES.items() if k[0] == lava.leapp_name), ())
    os_version = " ".join(os_parts[k] for k in os_props if k in os_parts) or None
    if lava.leapp_name == "ALEAPP" and os_version:
        os_version = f"Android {os_version}"
    device: dict[str, Any] = {
        "timezone": (
            found_names[0]
            if len(found_names) == 1
            and not invalid
            and not clashes
            and not tables_failed
            and not cuts
            and not cuts_undated
            and not only_report
            else None
        ),
        "zones_seen": [zones[n] for n in found_names],
        # when the phone recorded its zone: stretches of dated records at most a day apart. The
        # phone-zone hold asks them whether a claim's dates are covered (core.zones), which the
        # first and last record alone do not say.
        "zone_stretches": [
            [_iso(a), _iso(b)]
            for a, b in record_stretches(
                [w for _t, name, w in found if name is not None and w is not None]
                + [w for _t, w, *_pair in log_rows if logged_counts and w is not None]
            )
        ],
        # a zone found only in a bug report, at its time: never the phone's one zone alone
        "zone_only_from_report": only_report,
        "zones_not_read": dict(invalid),
        "zone_offset_clashes": dict(clashes),
        "zone_tables_not_read": tables_failed,
        # lines saying the zone changed (diagnostics logd, or a zone change log's rows)
        "zone_changes_logged": (
            {
                "tables": sorted(cut_tables),
                "count": len(cuts) + cuts_undated,
                "undated": cuts_undated,
                "first": _iso(min(cuts)) if cuts else None,
                "last": _iso(max(cuts)) if cuts else None,
            }
            if cuts or cuts_undated
            else None
        ),
        "zone_runs": _zone_runs(found),
        "os_version": os_version,
        "os_version_table": os_from,
    }
    if len(found_names) > 1 or cuts or cuts_undated or log_changed:
        # A phone that recorded two or more zones, or that logged a zone change,
        # changed zone (or recorded one clock under two names, which _one_clock settles
        # later): the spans it is known to have kept one zone in, from every dated row. []
        # when none can be known; the key's presence says the phone is known not to have kept
        # one zone, so an expert's one zone never fills it.
        points = [(when, name) for _t, name, when in found]
        spans = zone_spans(points) if found_names else None
        device["zone_spans"] = spans or []
        if not found_names:
            # logged changes and no zone name: nothing to place in time (Grok review on #336)
            device["zone_spans_none_because"] = {"why": "no_names"}
        elif spans is None:
            device["zone_spans_none_because"] = no_spans_reason(points)
    if change_log is not None:
        # a change log that named zones but set none, for the coverage line only: it is never
        # in zones_seen, so _one_clock never reads it
        device["zone_change_log"] = change_log
    return device


def names_one_clock(conn: sqlite3.Connection, source_id: str, device: dict[str, Any]) -> bool:
    """True when a phone recorded two or more zone names, logged no change of zone, and the
    names keep the same UTC offset at every instant from its earliest dated record to its latest
    (messages, calls, locations and the zone rows, a day wider at each end; core.zones.same_clock).
    Such a phone did not change zone, whatever else it recorded: a value this reader cannot read
    stays in zones_not_read, set aside and listed, and the phone's one zone is set only by
    _one_clock. Sets device["one_clock_span"]."""
    names = [z["zone"] for z in device["zones_seen"]]
    if len(names) < 2 or device.get("zone_changes_logged"):
        return False
    ends: list[str] = [w for z in device["zones_seen"] for w in (z["first"], z["last"]) if w]
    for table in _DATED_TABLES:
        lo, hi = conn.execute(
            f"SELECT MIN(ts_utc), MAX(ts_utc) FROM {table} WHERE source_id = ?",  # noqa: S608  (a fixed table name)
            (source_id,),
        ).fetchone()
        ends += [w for w in (lo, hi) if w]
    times = [t for t in (_parse_utc(w) for w in ends) if t is not None]
    if not times:
        return False
    try:
        first, last = min(times) - _DAY, max(times) + _DAY
    except OverflowError:  # a record dated at the very edge of the calendar (year 1 or 9999)
        return False
    # a span over 100 years holds a bad time, not a span to read zones over: the zone stays
    # unset, as before, and the check never walks centuries (Claude review on #297)
    if last - first > _LONGEST_SPAN or not same_clock(names, first, last):
        return False
    device["one_clock_span"] = (first, last)
    return True


def _one_clock(conn: sqlite3.Connection, source_id: str, device: dict[str, Any]) -> bool:
    """Set the zone of a phone that recorded several zone names when they are one clock over
    its records: every name keeps the same UTC offset at every instant from the phone's earliest
    dated record to its latest (messages, calls, locations and the zone rows themselves, a day
    wider at each end), checked by core.zones.same_clock on offsets, not on which names this
    tzdata build lists as links. Names that differ at any instant in that span, a zone value
    this reader cannot read, or a phone with no dated record keep the zone unset, as before.

    The name stored is the one the phone recorded last (its latest dated zone row; a tie, or
    a name with no dated row, sends it to the name first in alphabetical order). Every name stays in
    zones_seen, and device["same_clock"] says the zone was set this way, for the coverage page.
    True when the zone was set."""
    if (
        device["timezone"] is not None
        or device["zones_not_read"]
        or device.get("zone_offset_clashes")
        or device.get("zone_tables_not_read")
        or device.get("zone_only_from_report")
        or not names_one_clock(conn, source_id, device)
    ):
        return False
    names = [z["zone"] for z in device["zones_seen"]]
    first, last = device["one_clock_span"]
    # The name on the latest dated zone row, when every name has a dated row and one is
    # latest; else the first name in alphabetical order. A name seen only undated (iOS's Last
    # Bootstrap Timezone) may be the latest, so no name is called the last then (Claude review
    # on #297).
    by_name = sorted(device["zones_seen"], key=lambda z: z["zone"])
    latest = max((z["last"] or "" for z in by_name), default="")
    at_latest = [z for z in by_name if z["last"] == latest]
    by_time = all(z["last"] for z in by_name) and len(at_latest) == 1
    device["timezone"] = (at_latest[0] if by_time else by_name[0])["zone"]
    device["same_clock"] = {
        "names": sorted(names),
        "first": _iso(first),
        "last": _iso(last),
        "chosen_by": "recorded_last" if by_time else "first_by_name",
    }
    return True


_DAY = timedelta(days=1)
# The longest span of dated records _one_clock reads zones over (since 1970 is 57 years).
_LONGEST_SPAN = timedelta(days=100 * 366)
# Every table in core/schema.sql with a record time (ts_utc). A check passes or fails only on a
# stored record, so every record a check can cite lies inside the span (Grok review on #297);
# tests/test_zone_same_clock.py fails if a table with ts_utc is added and not listed here.
_DATED_TABLES = ("messages", "calls", "locations")


def _parse_utc(text: str) -> datetime | None:
    """A stored UTC time ('2024-03-01T15:00:00Z', fractions allowed), else None."""
    try:
        t = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    return t.astimezone(UTC) if t.tzinfo else t.replace(tzinfo=UTC)


# ---------------------------------------------------------------- importer


def _may_hold_records(lava: Lava, art: Artifact) -> bool:
    """False only when the artifact is known to be empty: the manifest counts no records and
    its table has no rows, or the table is not there and the manifest states 0 (CodeRabbit on
    #264). A table that is there is read for a row even when the manifest states 0: a count can
    be wrong, and a refused call log with rows must not pass as empty (CodeRabbit on #269)."""
    if art.record_count is not None and art.record_count > 0:
        return True
    if art.table not in lava._has_rows:
        lava._has_rows[art.table] = _table_has_rows(lava, art)
    held = lava._has_rows[art.table]
    return art.record_count is None if held is None else held


def _table_has_rows(lava: Lava, art: Artifact) -> bool | None:
    """None when the table is not there; else whether a row can be read from it (a table that
    cannot be read is not known to be empty; CodeRabbit on #269)."""
    if not lava.has_table(art):
        return None
    quoted = art.table.replace(chr(34), chr(34) * 2)
    try:
        return lava.db.execute(f'SELECT 1 FROM "{quoted}" LIMIT 1').fetchone() is not None  # noqa: S608  (a table the manifest names, quoted)
    except db_errors.DatabaseError:
        return True


def _not_read(lava: Lava, art: Artifact, why: str) -> dict[str, Any]:
    return {"name": art.name, "category": art.category, "table": art.table, "key": art.key,
            "records": art.record_count, "reason": why, "read_failed": True,
            "may_hold_records": _may_hold_records(lava, art)}  # fmt: skip


_NATIVE_MESSAGE_KEYS = {"sms", "get_sms_mms", "get_sms_mms_mms", "get_googleMessages"}
# the phone's own call log, by artifact key (the validation driver's call-log check reads it too)
NATIVE_CALL_KEYS = frozenset({"callHistory", "get_calllog"})


def apps_read_in_full(lava: Lava, read: list[tuple[Spec, Artifact]]) -> list[str]:
    """The apps whose records this import holds in full, from the artifacts read through: the
    phone's own messages, and its calls, when every such table that holds records was read (and,
    for calls, every call's direction could be read), and
    a chat app when no artifact LEAPP wrote for it (by its category's first word) holds records
    Mabillon did not read. Every other app, and a search on every channel, is not covered by
    this source (the absence and count checks read this list)."""
    # By manifest entry, not by key: two entries can share a key, and one read through must not
    # hide another that was not (CodeRabbit on #264).
    done = {id(a) for _, a in read}
    keys = {a.key for _, a in read}
    unread = [a for a in lava.artifacts if id(a) not in done and _may_hold_records(lava, a)]
    # an entry naming no table holds records Mabillon did not read unless counted empty
    no_table = [t for t in lava.tableless if t["records"] != 0]
    unread_keys = {a.key for a in unread} | {t["key"] for t in no_table}
    apps: set[str] = set()
    if keys & _NATIVE_MESSAGE_KEYS and not unread_keys & _NATIVE_MESSAGE_KEYS:
        apps.add(NATIVE_MESSAGES_APP)
    # A call whose type names no direction is stored with neither side, so no check can find
    # it: the call log is then not held in full (Claude review on #264).
    if (
        keys & NATIVE_CALL_KEYS
        and not unread_keys & NATIVE_CALL_KEYS
        and not lava.native_calls_not_held
    ):
        apps.add("unknown")  # the phone's own call log (assumption_filler NATIVE_CALL_APP)
    if lava.leapp_name == "iLEAPP":
        # On the public iOS 15 phone the UFDR holds WhatsApp, Viber and other app calls from the
        # phone's own call records (CallKit) that iLEAPP lists under no app, so no table read
        # here holds every call of a chat app: none counts as read in full.
        return sorted(apps)
    if lava.calls_from_other_packages or "get_calllog" not in keys or "get_calllog" in unread_keys:
        # A VoIP app can write its calls to Android's call log too, where they are stored under
        # the call log, not the app (Claude review on #268): when the call log holds a row from
        # another package, or was not read (absent included), or one of its entries holds
        # records that were not read (CodeRabbit on #268), no chat app counts as read in full.
        return sorted(apps)
    # A chat app is read in full only when one of its chat tables was read and every call
    # table listed for it on this platform was read too: a call table alone holds none of its
    # messages, and a chat table alone none of its calls (Claude review on #268). An app
    # whose listed call table cannot hold every party of a call is never read in full,
    # whether or not that table was in this extraction.
    name = lava.leapp_name
    read_keys = {(name, a.key) for _, a in read}
    unread_words = {c.split()[0].lower() for c in [a.category for a in unread]
                    + [t["category"] for t in no_table] if c.split()}  # fmt: skip
    # an unread entry of a key Mabillon reads for an app marks that app, whatever its category
    # (CodeRabbit on #269)
    unread_apps = {v.app for specs in (CHAT_SPECS, CALL_SPECS) for k, v in specs.items()
                   if k[0] == name and k[1] in unread_keys}  # fmt: skip
    chat_read = {v.app for k, v in CHAT_SPECS.items() if k[0] == name and k in read_keys}
    calls_unread = {v.app for k, v in CALL_SPECS.items() if k[0] == name and k not in read_keys}
    partial = {v.app for k, v in CALL_SPECS.items() if k[0] == name and not v.all_parties}
    for app in chat_read - calls_unread - partial:
        if (
            app not in unread_apps
            and app.split()[0].lower() not in unread_words
            and not lava.calls_without_sides.get(app)
        ):
            apps.add(app)
    return sorted(apps)


_MMS_RECEIVERS = ("To Address", "Cc", "Bcc")  # columns of several names, in no fixed order
# The phone's own message tables, and what every row of one message id states alike there. An SMS
# is one row, so its id is not repeated at all. iLEAPP's Chat ID is left out: a message held in
# two chats has a row for each.
_ONE_MESSAGE: dict[str, tuple[str, tuple[str, ...]]] = {
    "sms": ("Message Row ID", ("Message Timestamp", "From Me", "Sender", "Message")),
    "get_sms_mms": ("MSG ID", ()),
    "get_sms_mms_mms": (
        "MSG ID",
        ("Date", "Direction", "Thread ID", "From Address", *_MMS_RECEIVERS),
    ),
}


_PHONE_STORE_RE = re.compile(r"(^|/)data/(?:user/0|user_de/0|data)/(?=[^/]+/databases/)")


def _one_store(source_path: str | None) -> bool:
    """Whether an artifact lists one file only, under any of Android's names for the first user's
    copy of it (data/data, data/user/0, data/user_de/0)."""
    names = {file for file in file_names(source_path).values()}
    return len({_PHONE_STORE_RE.sub(r"\1data/data/", x) for x in names}) == 1


def _refuse_two_stores(lava: Lava, read: list[tuple[Spec, Artifact]], file_name: str) -> None:
    """Refuse the output when one of the phone's own message tables gives one message id to two
    messages (or to two SMS rows, which are one row each). A phone's store never does, so the
    output may hold two stores: two users of one phone, or a store and a copy of it (a file read
    twice whose rows are not all held twice, `Lava.copies`). Reading it would join two people's
    words in one message or conversation, and its calls may be two people's too. A table that is
    not read anyway (missing, short of a column, unreadable) says nothing here."""
    for spec, art in read:
        if art.key not in _ONE_MESSAGE or not lava.has_table(art):
            continue
        if not set(spec.required) <= lava.headers(art):
            continue
        if art.key == "get_sms_mms" and _one_store(art.source_path):
            # ALEAPP reads two tables of one store, sms and Samsung's spam_sms, each with row ids
            # of its own, so an id may come twice: every row is a message (`_android_sms`)
            continue
        id_column, stated = _ONE_MESSAGE[art.key]
        seen: dict[str, int] = {}
        twice: str | None = None
        try:
            for _, r in lava.rows(art):
                mid = _text(r.get(id_column))
                if mid is None:
                    continue  # a row with no message id is a message of its own
                # a digest, so a large table is not held in memory
                details = hash(
                    tuple(
                        tuple(sorted(_split(r.get(k)))) if k in _MMS_RECEIVERS else _text(r.get(k))
                        for k in stated
                    )
                )
                if mid in seen and (not stated or seen[mid] != details):
                    twice = mid
                    break
                seen[mid] = details
        except (ValueError, *db_errors.Error):
            continue
        if twice is not None:
            raise ValueError(
                f"{file_name} was not imported: its table {art.name} gives message id {twice} to "
                "more than one message, so it may hold two message stores (two users of the "
                "phone, or one store and a copy of it) that cannot be told apart. What to do: run "
                f"{lava.leapp_name} again on one user's data only, with no copy of it, and import "
                "that, or import the phone's UFDR."
            )


def _fidelity(m: dict[str, Any]) -> tuple[Fidelity, ExtractionType, str]:
    kind = str(m.get("param_type") or "").strip().lower()
    if m.get("processing_status") != RUN_COMPLETE:
        # LEAPP writes "In Progress" when a run starts and "Complete" when it ends, so any other
        # value is a run that stopped part way, whose tables may be cut short (CodeRabbit on #264).
        ext = ExtractionType.FILE_SYSTEM if kind in FILE_SYSTEM_INPUTS else ExtractionType.UNKNOWN
        return Fidelity.UNKNOWN, ext, FIDELITY_REASON_INCOMPLETE
    if kind == "itunes":
        return Fidelity.UNKNOWN, ExtractionType.LOGICAL, FIDELITY_REASON_PROFILE
    if kind in FILE_SYSTEM_INPUTS and not m.get("profile_used"):
        return Fidelity.FULL_EXTRACTION, ExtractionType.FILE_SYSTEM, FIDELITY_REASON
    ext = ExtractionType.FILE_SYSTEM if kind in FILE_SYSTEM_INPUTS else ExtractionType.UNKNOWN
    return Fidelity.CURATED_REPORT, ext, FIDELITY_REASON_PROFILE


def _source_id(path: Path, sha: str) -> str:
    if re.fullmatch(r"[A-Za-z0-9_\-]{1,64}", path.stem):
        return path.stem
    return f"src_{sha[:12]}"


def _iso(dt: datetime | None) -> str | None:
    return dt.astimezone(UTC).isoformat().replace("+00:00", "Z") if dt else None


# rows_skipped reason for a copy left by LEAPP reading one database twice (`Lava.copies`)
READ_TWICE = "same_database_read_twice"


# The id columns a mapper may cite a row by (`_loc`): an Android SMS or MMS by its MSG ID (an
# MMS's parts share one), an iOS message by its Message Row ID; any other row by its rowid.
_ROW_ID_COLUMNS = (("MSG ID", "msg_id"), ("Message Row ID", "message_row_id"))


def _row_locators(lava: Lava, table: str, rowids: set[int]) -> list[str]:
    """Every locator a record stored from one of these rows of the table may carry: its rowid
    form, and the form for each id column it holds (`_loc`), so a message cited by its MSG ID is
    found as well as a call cited by its rowid."""
    locs = {f"{table}/rowid={r}" for r in rowids}
    art = next((a for a in lava.artifacts if a.table == table), None)
    if art is None or not lava.has_table(art):
        return sorted(locs)
    for rowid, cols, vals in lava._raw(art):
        if rowid not in rowids:
            continue
        row = dict(zip((art.column_map.get(c, c) for c in cols), vals, strict=True))
        for header, name in _ROW_ID_COLUMNS:
            if header in row:
                locs.add(_loc(table, name, row[header], rowid))
    return sorted(locs)


def _list_unsure_copies(
    conn: sqlite3.Connection,
    src: str,
    cov: Coverage,
    lava: Lava,
    by_table: dict[str, TableCoverage],
) -> None:
    """A table whose listed paths name one file twice but whose rows are not all held that many
    times keeps every row: each message or call stored from it is flagged `may_be_read_twice` and
    listed as a possible copy, so a count over it is inconclusive."""
    for table, rt in sorted(lava.read_twice.items()):
        tc = by_table.get(table)
        if tc is None or not rt.unsure:
            continue
        locs = sorted(
            set(_row_locators(lava, table, rt.unsure)) | lava.read_twice_groups.get(table, set())
        )
        for kind in ("messages", "calls"):
            for i in range(0, len(locs), 500):
                part = locs[i : i + 500]
                for rid, loc in conn.execute(
                    f"SELECT id, locator FROM {kind} WHERE source_id = ? AND locator IN "  # noqa: S608  (a fixed table name)
                    f"({', '.join('?' * len(part))})",
                    (src, *part),
                ):
                    tc.flag_counts["may_be_read_twice"] += 1
                    _listed(tc.flagged_locators, "may_be_read_twice", loc)
                    cov.numbered_copy_records.append(rid)


class LeappImporter:
    """Implements core.contracts.EvidenceImporter for a zip of an iLEAPP or ALEAPP output
    folder. Format support is UNVERIFIED (module docstring); each import records that."""

    name = IMPORTER_NAME

    def __init__(
        self,
        source_id: str | None = None,
        now: datetime | None = None,
        date_order: str | None = None,
        expected_sha256: str | None = None,
    ) -> None:
        """`date_order` is accepted for the importers' common signature and unused: LEAPP
        stores times as epochs, which have no day/month order."""
        self.source_id = source_id
        self.now = now
        self.expected_sha256 = expected_sha256

    def import_source(self, path: Path, conn: sqlite3.Connection) -> Source:
        sha = sha256_input(path)
        require_sha256(path.name, self.expected_sha256, sha)
        with open_input(path) as f:
            lava = read_lava(f, path.name)
        try:
            source = self._write(path, sha, conn, lava)
        finally:
            lava.close()
        return source

    def _write(self, path: Path, sha: str, conn: sqlite3.Connection, lava: Lava) -> Source:
        src = self.source_id or _source_id(path, sha)
        if conn.execute("SELECT 1 FROM sources WHERE id = ?", (src,)).fetchone():
            raise ValueError(f"source {src} is already in this case database")
        fidelity, ext, reason = _fidelity(lava.manifest)
        source = Source(
            id=src,
            kind=SourceKind.LEAPP,
            fidelity=fidelity,
            extraction_type=ext,
            file_name=path.name,
            sha256=sha,
            tool_name=lava.leapp_name,
            tool_version=lava.leapp_version,
            extracted_at_utc=None,
            imported_at_utc=self.now or datetime.now(UTC),
        )
        dev = f"dev:{src}"
        cov = Coverage()
        w = _Writer(conn, src, dev, cov)
        read: list[tuple[Spec, Artifact]] = []
        for art in lava.artifacts:
            spec = _spec_for(lava.leapp_name, art.key)
            if spec is None:
                why = SAME_RECORDS.get((lava.leapp_name, art.key), "Mabillon does not read it")
                cov.not_imported.append(
                    {"name": art.name, "category": art.category, "table": art.table,
                     "key": art.key, "records": art.record_count, "reason": why,
                     "may_hold_records": _may_hold_records(lava, art)}
                )  # fmt: skip
                continue
            read.append((spec, art))
        for t in lava.tableless:
            cov.not_imported.append(
                {"reason": "the manifest names no table for it", **t, "table": None,
                 "may_hold_records": t["records"] != 0,
                 "read_failed": _reads(lava.leapp_name, str(t.get("key") or ""))}
            )  # fmt: skip
        _refuse_two_stores(lava, read, path.name)  # before anything is stored
        with conn:
            conn.execute(
                "INSERT INTO sources (id, kind, fidelity, extraction_type, file_name, sha256,"
                " tool_name, tool_version, extracted_at_utc, imported_at_utc)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (source.id, source.kind.value, source.fidelity.value,
                 source.extraction_type.value, source.file_name, source.sha256,
                 source.tool_name, source.tool_version, _iso(source.extracted_at_utc),
                 _iso(source.imported_at_utc)),
            )  # fmt: skip
            device = device_facts(lava)
            conn.execute(
                "INSERT INTO devices (id, source_id, locator, label, model, os_version, timezone)"
                " VALUES (?, ?, ?, ?, ?, ?, ?)",
                (dev, src, lava.manifest_member, f"Device in {path.name}", None,
                 device["os_version"], device["timezone"]),
            )  # fmt: skip
            # Only a table read through counts as read (CodeRabbit on #264): a missing table, or
            # a chat view that names no text, direction or time, is listed as not read and its
            # app is not read in full.
            done: list[tuple[Spec, Artifact]] = []
            by_table: dict[str, TableCoverage] = {}
            for kind in ORDER:
                for spec, art in read:
                    if spec.kind is not kind:
                        continue
                    if not lava.has_table(art):
                        cov.not_imported.append(
                            _not_read(lava, art, "its table is not in the database")
                        )
                        continue
                    tc = TableCoverage(name=art.name, kind=kind.value)
                    tc.header_locator = art.table
                    cov.tables.append(tc)
                    ctx = _Ctx(w, tc, art, lava)
                    if _has_columns(ctx, list(spec.required)):
                        spec.read(ctx)
                    if ctx.failed:
                        # listed only as not read, never as a table read with 0 rows
                        cov.tables.pop()
                        lava.refused.add(id(art))
                        cov.not_imported.append(_not_read(lava, art, ctx.failed))
                        continue
                    done.append((spec, art))
                    by_table[art.table] = tc
                    rt = lava.read_twice.get(art.table)
                    copies = rt.copies if rt is not None else {}
                    for rowid in sorted(copies):
                        tc.rows_skipped[READ_TWICE] += 1
                        _listed(tc.skipped_locators, READ_TWICE, f"{art.table}/rowid={rowid}")
                    held = tc.rows_read + len(copies)
                    if art.record_count is not None and art.record_count != held:
                        tc.header_notes.append(
                            f"The manifest states {art.record_count} records; the table holds "
                            f"{held} rows."
                        )
            w.flush()
            code_listed_accounts(conn, src, cov)
            _list_unsure_copies(conn, src, cov, lava, by_table)
            if _one_clock(conn, src, device):
                conn.execute(
                    "UPDATE devices SET timezone = ? WHERE id = ?", (device["timezone"], dev)
                )
            elif device["timezone"] is None and "one_clock_span" not in device:
                names_one_clock(conn, src, device)
            if device.pop("one_clock_span", None) is not None:
                # one clock under several names, no change logged: no change of zone, so no
                # spans, even when a value could not be read and no one zone is set (#364
                # review on #336); the unread value stays in zones_not_read
                device.pop("zone_spans", None)
                device.pop("zone_spans_none_because", None)
            payload = coverage_payload(
                source,
                IMPORTER_NAME,
                None,
                None,
                cov,
                sorted({s.kind for s, _ in done} | lava.extra_kinds),
            )
            payload.update(
                importer_version=IMPORTER_VERSION,
                fidelity_reason=reason,
                format_support=FORMAT_SUPPORT,
                **{APPS_READ_KEY: apps_read_in_full(lava, done)},
                leapp={
                    "leapp_name": lava.leapp_name,
                    "leapp_version": lava.leapp_version,
                    "lava_schema_version": lava.manifest.get("lava_schema_version"),
                    "input_type": lava.manifest.get("param_type"),
                    "profile_used": bool(lava.manifest.get("profile_used")),
                    "processing_status": lava.manifest.get("processing_status"),
                    "manifest_member": lava.manifest_member,
                    "database_member": lava.db_member,
                    # memory, or a temporary copy removed at close (too large for memory)
                    "database_read_from": lava.read_from,
                    "artifacts_read": [
                        {
                            "key": a.key,
                            "name": a.name,
                            "table": a.table,
                            "records": a.record_count,
                            "source_path": a.source_path,
                        }
                        for _, a in done
                    ],  # fmt: skip
                    "artifacts_in_manifest": len(lava.artifacts),
                    # every skipped Google Messages message: its locator, its part rows (LAVA
                    # rowids), the SMS or MMS it matched and how many seconds apart
                    "google_messages_skipped": lava.dropped,
                    # each read table whose listed paths name one file twice: how many copies
                    # were set aside, the first MAX_LISTED of them (its row -> the row kept),
                    # and how many rows were unsure (capped: duet review on #341)
                    "rows_read_twice": [
                        {
                            "table": t,
                            "times": rt.times,
                            "copies_set_aside": len(rt.copies),
                            "copies": {
                                f"{t}/rowid={c}": f"{t}/rowid={k}"
                                for c, k in sorted(rt.copies.items())[:MAX_LISTED]
                            },
                            "unsure": len(rt.unsure),
                        }
                        for t, rt in sorted(lava.read_twice.items())
                        if t in by_table
                    ],  # fmt: skip
                    # the device's zone and OS, and every zone its tables recorded
                    "device": device,
                },
            )
            check = tested.at_import(
                IMPORTER_NAME, source.id, source.file_name, source.tool_version, lava.leapp_name
            )
            payload["format_check"] = check.payload()
            conn.execute(
                "INSERT INTO source_coverage (source_id, importer, importer_version, payload_json)"
                " VALUES (?, ?, ?, ?)",
                (source.id, IMPORTER_NAME, IMPORTER_VERSION, json.dumps(payload, sort_keys=True)),
            )
            audit_log.append(conn, source.imported_at_utc, "system", "import", payload)
            audit_log.append(conn, source.imported_at_utc, "system", tested.ACTION, check.payload())
            rows_digest.log(conn, source.imported_at_utc, source.id)  # after the last write
            if sha256_input(path) != sha:
                raise ValueError(
                    f"{path.name} changed while Mabillon read it; nothing was imported. Nothing "
                    "should change a copied input, so check the case folder"
                )
        return source
