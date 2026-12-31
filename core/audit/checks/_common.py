"""Shared plumbing for the deterministic checks: parties, records, sources and local time.

Nothing here decides an outcome. It finds rows and converts times; each check states what it
searched and decides pass, fail or inconclusive on its own terms.
"""

from __future__ import annotations

import copy
import json
import re
import sqlite3
import unicodedata
from collections import defaultdict, deque
from collections.abc import Callable, Collection, Iterable, Iterator, Sequence
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from functools import partial
from itertools import accumulate
from typing import Any, NamedTuple
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from core.audit.channels import any_service, named_channels
from core.audit.checks import _trace
from core.audit.quotes import find_quote, find_quotes, searchable
from core.contracts import (
    AssumptionParams,
    CallKind,
    CheckOutcome,
    CheckResult,
    Fidelity,
    MessageService,
    SourceKind,
    TimeWindow,
    check_id,
)
from core.enrich.local_time import epoch_note
from core.enrich.records import TEXTS_APART
from core.ingest import forwarded as forwarded_records
from core.ingest.account_codes import decoder
from core.ingest.cellebrite_common import (
    APPS_READ_KEY,
    MORE_RECEIVERS_KEY,
    NAMES_A_SENDER_KEY,
    NO_SIDE_KEY,
    NOT_SENT_KEY,
    NUMBERED_COPIES_KEY,
    SEVERAL_ON_A_SIDE_KEY,
    TWO_LENGTHS_KEY,
    says_unsent,
)
from core.restore.fold import QUOTE_MARKS
from core.restore.match import cuts_short
from core.review import account_names
from core.usable_time import UsableTimes
from core.zones import device_zones, reading_as, reading_phones, resolve_zone, zone_info

# Accounts are matched across phones by (namespace, identifier). SMS and phone calls share a
# number space; every other app is its own.
_TEL_APPS = {"sms", "mms", "phone", "call", "calls", "imessage", "rcs"}
CALL_CHANNEL = "call"
# A phone message service, written as a channel ("imessage"), admits a message whose stored
# service is that one, on any app (contracts and schema 0.10.0, message_services).
SERVICE_CHANNELS = frozenset(s.value for s in MessageService)
# Apps that hold a phone's own messages of several services together (iOS and LEAPP "Native
# Messages", as the filler's WIDER_APPS): a row there whose service the source did not say may
# be of any of them.
_MIXED_PHONE_APPS = frozenset({"native messages"})
# Services one word may also mean on a record, for the checks that read every record: iOS
# writes "SMS" for an MMS too, and a claim's "SMS" may be an MMS (and the reverse).
_NEAR_SERVICES: dict[str, frozenset[str]] = {
    MessageService.SMS.value: frozenset({MessageService.MMS.value}),
    MessageService.MMS.value: frozenset({MessageService.SMS.value}),
    # Android keeps some RCS chats in its MMS store, which an export then calls "Mms"
    MessageService.RCS.value: frozenset({MessageService.MMS.value}),
}
# A stored service a source's own word gave, and that word may mean another service too: iOS
# (iLEAPP's `Service`) writes "SMS" for an MMS as well. Such a row is never counted as that
# service for certain; under it the row is `channel_maybe` (Grok review on #289). A service a
# table gives for all its rows (raw NULL: ALEAPP's SMS or MMS table) is certain.
_UNSURE_SERVICE_WORDS: frozenset[tuple[str, str]] = frozenset(
    {(MessageService.SMS.value, "sms"), (MessageService.MMS.value, "mms")}
)
# Third-party apps whose messages are never a phone's own SMS, MMS, iMessage or RCS. A message
# with no stored service on any other app may be of a service a claim names when the app's name
# reads like a phone's own messages (a report's "Messages", "Text Messages", "unknown", an
# "...MobileSMS" bundle id: `phone_like_app`), or its source stores no service for any message
# (so it tells none apart), and a check that reads every record holds open on it (Grok review on
# #289). A source that stores services keeps the phone's own messages on its named app ("Native
# Messages"), so another app there ("Kik Messenger") holds none of them.
_NEVER_PHONE_SERVICE_APPS = frozenset(
    {
        "whatsapp", "whatsapp business", "signal", "telegram", "instagram", "messenger",
        "facebook messenger", "facebook", "snapchat", "wickr", "wickr me", "kik", "discord",
        "viber", "line", "wechat", "skype", "threema", "slack", "microsoft teams", "teams",
        "email", "gmail", "outlook",
    }
)  # fmt: skip

# Microsoft documents "8:" as the mark before a user's id ("8:orgid:", "8:acs:"), "4:" before a
# phone number (learn.microsoft.com/azure/communication-services/concepts/identifiers). So
# "8:live:.cid.1a2b" is the Skype id "live:.cid.1a2b" with that mark: one store of a phone writes
# the id with it and another without. Read off "live:" ids on Skype alone, where it can only be
# the mark.
_SKYPE_USER_RE = re.compile(r"^8:(?=live:)")

type Key = tuple[str, str]


def namespace(app: str) -> str:
    a = app.strip().lower()
    return "tel" if a in _TEL_APPS else a


def norm_identifier(ns: str, identifier: str) -> str:
    ident = unicodedata.normalize("NFC", identifier.strip())
    if ns == "tel":
        # the spaces, dots and dashes of a number are only its layout; those of an address
        # ("j.smith@icloud.com"), a name or a word id ("WELLS-FARGO") are part of it
        return re.sub(r"[\s().\-]", "", ident) if _is_number(ident) else ident
    if ns == "skype":
        return _SKYPE_USER_RE.sub("", ident)
    return ident.lower() if ns in {"instagram", "email"} else ident


def _is_number(ident: str) -> bool:
    """True for a phone number as a phone app writes one, whatever follows it ("(919) 555-0102",
    "919-555-0102 ext 4"), and a short code ("262-66")."""
    if "@" in ident:
        return False
    return len(_DIGIT_RE.findall(ident)) >= (_LOCAL_DIGITS if _LETTER_RE.search(ident) else 1)


_DIGIT_RE = re.compile(r"\d")
_LETTER_RE = re.compile(r"[^\W\d_]")
_LOCAL_DIGITS = 7  # a number written without its area code
_ADDRESS_RE = re.compile(r"[^\s@]+@[^\s@]+\.[^\s@]+")
_WHOLE_NUMBER_RE = re.compile(r"\+?[\d\s().\-]+")


def key(app: str, identifier: str) -> Key:
    ns = namespace(app)
    return ns, norm_identifier(ns, identifier)


# Between the name and the account's own id in the key of an account shown by name only.
_NAME_ONLY = "\x1f"
_NO_CHAT_RE = re.compile(r":name:(?:sms:)?row:.*", re.DOTALL)  # the record, then the name
BY_NAME_ONLY = " (shown by name only)"  # after such an account's name, wherever one is printed


def shown_by_name_only(
    account_id: str, app: str, identifier: str, display_name: str | None
) -> bool:
    """True for an account the export shows by a name and no identifier: the import keeps one for
    each chat ("acct:item1:snapchat:name:<chat>:Alex") and writes the name in both columns. A
    name that is all an address or a phone number is an identifier, whichever column holds it."""
    name = identifier.strip()
    return (
        ":name:" in account_id
        and account_id.endswith(identifier)
        and _same_text(display_name, identifier)
        and _ADDRESS_RE.fullmatch(name) is None
        and not (
            _WHOLE_NUMBER_RE.fullmatch(name)
            and len(_DIGIT_RE.findall(name))
            >= (1 if namespace(app) == "tel" else _LOCAL_DIGITS if name[0] == "+" else 10)
        )
    )


def account_key(account_id: str, app: str, identifier: str, display_name: str | None) -> Key:
    """What makes two stored accounts one account: the app and the identifier (`key`). An account
    shown by name only is itself alone: two people called "Alex" in two chats are two accounts. A
    record in no chat (a call) has no chat to tell them apart by, and the import gives each such
    record an account of its own, so those of one name on one app of one file are one account."""
    k = key(app, identifier)
    if shown_by_name_only(account_id, app, identifier, display_name):
        alone = _NO_CHAT_RE.sub(":name:row:", account_id) if ":row:" in account_id else account_id
        return k[0], f"{k[1]}{_NAME_ONLY}{alone}"
    return k


def name_only(k: Key) -> bool:
    """True for the key of an account shown by name only."""
    return _NAME_ONLY in k[1]


def in_no_chat(k: Key) -> bool:
    """True for a key that stands for every record in no chat a file shows by one name."""
    return name_only(k) and k[1].endswith(":name:row:")


def fmt_key(k: Key) -> str:
    shown, by_name, _ = k[1].partition(_NAME_ONLY)
    return f"{k[0]} {shown}" + (BY_NAME_ONLY if by_name else "")


def _same_text(a: str | None, b: str) -> bool:
    if a is None:
        return False
    return unicodedata.normalize("NFC", a.strip()) == unicodedata.normalize("NFC", b.strip())


# ---------------------------------------------------------------- case data


@dataclass(frozen=True)
class SourceInfo:
    id: str
    fidelity: Fidelity
    tz: str | None  # the phone's zone (devices.timezone), if the source said
    device_ids: tuple[str, ...]


@dataclass(frozen=True)
class Account:
    id: str
    source_id: str
    device_id: str | None  # set only on the phone's own accounts
    app: str
    identifier: str
    display_name: str | None

    @property
    def key(self) -> Key:
        return account_key(self.id, self.app, self.identifier, self.display_name)

    @property
    def is_owner(self) -> bool:
        return self.device_id is not None


def apps_read_in_full(conn: sqlite3.Connection) -> dict[str, frozenset[str]]:
    """Source id -> the apps (lowercase) whose records it read in full, for each source that
    imported only some apps (APPS_READ_KEY). A source missing here read every app it holds."""
    out: dict[str, frozenset[str]] = {}
    for sid, payload_json in conn.execute("SELECT source_id, payload_json FROM source_coverage"):
        try:
            apps = json.loads(payload_json).get(APPS_READ_KEY)
        except (ValueError, AttributeError, TypeError):
            continue
        if isinstance(apps, list):
            out[sid] = frozenset(str(a).strip().lower() for a in apps)
    return out


def numbered_copies(conn: sqlite3.Connection) -> set[str]:
    """Every message id an import listed as numbered by the tool as a copy of another row."""
    out: set[str] = set()
    for (payload_json,) in conn.execute("SELECT payload_json FROM source_coverage"):
        try:
            out.update(json.loads(payload_json).get(NUMBERED_COPIES_KEY) or [])
        except (ValueError, AttributeError, TypeError):
            continue
    return out


def listed_messages(conn: sqlite3.Connection, key: str) -> set[str]:
    """Every message id an import lists under `key` of its coverage record (a list, or a record
    of more by id)."""
    out: set[str] = set()
    for (payload_json,) in conn.execute("SELECT payload_json FROM source_coverage"):
        try:
            out.update(json.loads(payload_json).get(key) or [])
        except (ValueError, AttributeError, TypeError):
            continue
    return out


def written_not_sent(conn: sqlite3.Connection) -> set[str]:
    """The messages an import lists as not shown as sent by a word that says so (a draft, one
    waiting or failed) and that name nobody else as their sender: written on the phone, whoever
    they were for."""
    out: set[str] = set()
    for (payload_json,) in conn.execute("SELECT payload_json FROM source_coverage"):
        try:
            listed = json.loads(payload_json).get(NOT_SENT_KEY) or {}
            out |= {i for i, said in listed.items() if any(v and says_unsent(v) for _, v in said)}
        except (ValueError, AttributeError, TypeError):
            continue
    return out - listed_messages(conn, NAMES_A_SENDER_KEY)


# what a stored text can hold and still have no words: white space, marks with no width, and the
# character a phone puts where an attachment sits
_NO_WORDS = "".join(map(chr, (*range(9, 14), 32, 160, *range(0x200B, 0x2010), 0xFEFF, 0xFFFC)))


def messages_with_no_words(conn: sqlite3.Connection) -> set[str]:
    """The messages stored with no words and no attachment: a notice an app wrote with no text (a
    member added, a chat made), an item the export does not hold (a location, a poll, a deleted
    message), or an empty row. Which of them it is the case does not say, so none is a message
    for a count, and none shows or rules out contact."""
    return {
        mid
        for (mid,) in conn.execute(
            "SELECT id FROM messages WHERE trim(body, ?) = ''"
            " EXCEPT SELECT message_id FROM attachments",
            (_NO_WORDS,),
        )
    }


def calls_with_two_lengths(conn: sqlite3.Connection) -> dict[str, set[str]]:
    """The calls whose record writes two different lengths, so that none is stored, as the import
    listed them: `answered`, each above 0, and `open`, one of them 0 or not read."""
    out: dict[str, set[str]] = {"answered": set(), "open": set()}
    for (payload_json,) in conn.execute("SELECT payload_json FROM source_coverage"):
        try:
            listed = json.loads(payload_json).get(TWO_LENGTHS_KEY) or {}
            for k, ids in out.items():
                ids.update(listed.get(k) or [])
        except (ValueError, AttributeError, TypeError):
            continue
    return out


def calls_naming_several(conn: sqlite3.Connection) -> dict[str, tuple[set[str], set[str]]]:
    """The calls whose record names several callers or several callees, as the import listed them,
    with the accounts of every caller and every callee: the call itself stores the first of each."""
    out: dict[str, tuple[set[str], set[str]]] = {}
    for source_id, payload_json in conn.execute(
        "SELECT source_id, payload_json FROM source_coverage"
    ).fetchall():
        try:
            listed = json.loads(payload_json).get(SEVERAL_ON_A_SIDE_KEY) or {}
            named = decoder(conn, source_id) if listed else set
            out |= {i: (named(x["callers"]), named(x["callees"])) for i, x in listed.items()}
        except (ValueError, AttributeError, KeyError, TypeError):
            continue
    return out


def named_with_no_side(conn: sqlite3.Connection) -> dict[str, set[str]]:
    """The messages and calls stored with no side because what they write twice does not agree, as
    the import listed them, with the accounts of everyone read on each."""
    out: dict[str, set[str]] = {}
    for source_id, payload_json in conn.execute(
        "SELECT source_id, payload_json FROM source_coverage"
    ).fetchall():
        try:
            listed = json.loads(payload_json).get(NO_SIDE_KEY) or {}
            named = decoder(conn, source_id) if listed else set
            out |= {i: named(codes) for i, codes in listed.items()}
        except (ValueError, AttributeError, TypeError):
            continue
    return out


def read_sources(conn: sqlite3.Connection) -> dict[str, SourceInfo]:
    """Every evidence source, with its phones and the zone their times are read in (the one
    part of CaseData that `zones.read_as` changes)."""
    devices: dict[str, list[tuple[str, str | None]]] = {}
    zones = device_zones(conn)
    for did, sid in conn.execute("SELECT id, source_id FROM devices ORDER BY id"):
        devices.setdefault(sid, []).append((did, resolve_zone(zones.get(did))))
    out: dict[str, SourceInfo] = {}
    for sid, fidelity in conn.execute(
        "SELECT id, fidelity FROM sources WHERE kind != 'govdoc' ORDER BY id"
    ):
        devs = devices.get(sid, [])
        tz = next((t for _, t in devs if t), None)
        out[sid] = SourceInfo(sid, Fidelity(fidelity), tz, tuple(d for d, _ in devs))
    return out


ANY_LENGTH_S = 86_400  # the end of a range with no longest length ("at least two minutes")


class CaseData:
    """Small lookups, loaded once per check run. Read-only."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self.conn = conn
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        self.sources: dict[str, SourceInfo] = read_sources(conn)
        self.usable = UsableTimes(conn)
        self.accounts: dict[str, Account] = {
            r[0]: Account(*r)
            for r in conn.execute(
                "SELECT id, source_id, device_id, app, identifier, display_name FROM accounts"
            )
        }
        # message id -> 'forwarded' or 'embedded' (core/ingest/forwarded.py): who first wrote
        # those words is not recorded, so no check may rest on them
        self.forwarded: dict[str, str] = (
            forwarded_records.affected(conn) if "source_coverage" in tables else {}
        )
        # message ids the extraction tool numbered as a further copy of another row ('3(1)'
        # after '3', core/ingest/cellebrite_common.py): a count over them may hold one message
        # twice, so no count may pass or fail on them
        self.numbered_copies: set[str] = (
            numbered_copies(conn) if "source_coverage" in tables else set()
        )
        self.no_words: set[str] = messages_with_no_words(conn)
        # messages the source does not show as sent (a draft, a failed or unsent message): its
        # words went to nobody that a record shows, so no time or contact rests on it
        self.not_sent: set[str] = (
            listed_messages(conn, NOT_SENT_KEY) if "source_coverage" in tables else set()
        )
        self.written_not_sent: set[str] = (
            written_not_sent(conn) if "source_coverage" in tables else set()
        )
        # messages whose source writes one receiver and may leave out others (ALEAPP's sent MMS)
        self.more_receivers: set[str] = (
            listed_messages(conn, MORE_RECEIVERS_KEY) if "source_coverage" in tables else set()
        )
        self.two_lengths: dict[str, set[str]] = (
            calls_with_two_lengths(conn)
            if "source_coverage" in tables
            else {"answered": set(), "open": set()}
        )
        self.several_on_a_side: dict[str, tuple[set[str], set[str]]] = (
            calls_naming_several(conn) if "source_coverage" in tables else {}
        )
        self.named_with_no_side: dict[str, set[str]] = (
            named_with_no_side(conn) if "source_coverage" in tables else {}
        )
        # source id -> the apps it read in full, for a source that read only some apps
        self.apps_read: dict[str, frozenset[str]] = (
            apps_read_in_full(conn) if "source_coverage" in tables else {}
        )
        # message id -> its service, call id -> its kind, where the source said (schema 0.10.0);
        # a case made before those tables reads as saying none
        stored = (
            list(conn.execute("SELECT message_id, service, raw FROM message_services"))
            if "message_services" in tables
            else []
        )
        self.services: dict[str, str] = {mid: sv for mid, sv, _ in stored}
        # sources that store a service for some message and keep every phone text on one named
        # app, so tell the phone's services apart: LEAPP output only. A Cellebrite or AXIOM import
        # keeps the source app's name, so an SMS app such as Textra may hold any of them
        self.service_sources: set[str] = (
            {
                str(sid)
                for (sid,) in conn.execute(
                    "SELECT DISTINCT m.source_id FROM message_services s"
                    " JOIN messages m ON m.id = s.message_id"
                    " JOIN sources src ON src.id = m.source_id WHERE src.kind = ?",
                    (SourceKind.LEAPP.value,),
                )
            }
            if stored
            else set()
        )
        # messages whose stored service came from a source word that may mean another service
        self.services_unsure: set[str] = {
            mid
            for mid, sv, raw in stored
            if raw is not None and (sv, str(raw).strip().casefold()) in _UNSURE_SERVICE_WORDS
        }
        self.call_kinds: dict[str, str] = (
            dict(conn.execute("SELECT call_id, kind FROM call_kinds"))
            if "call_kinds" in tables
            else {}
        )
        self.has_sender_raw = any(
            r[1] == "sender_raw" for r in conn.execute("PRAGMA table_info(messages)")
        )
        self.stipulations: list[tuple[str, str, str, str]] = []  # (id, device, person, status)
        if "stipulations" in tables:
            self.stipulations = list(
                conn.execute(
                    "SELECT id, subject_id, person_id, status FROM stipulations"
                    " WHERE kind = 'device_owner' ORDER BY id"
                )
            )
        self.links: list[tuple[str, str, str]] = list(  # (link id, account, person)
            conn.execute(
                "SELECT id, account_id, person_id FROM identity_links WHERE status = 'confirmed'"
                " ORDER BY id"
            )
        )

    def account_ids(self, keys: Iterable[Key]) -> set[str]:
        wanted = set(keys)
        return {a.id for a in self.accounts.values() if a.key in wanted}

    def sources_for(self, device_ids: Iterable[str]) -> list[str]:
        """Sources holding these devices; every evidence source if none are named."""
        wanted = set(device_ids)
        if not wanted:
            return list(self.sources)
        return [s.id for s in self.sources.values() if wanted & set(s.device_ids)]

    def time(self, source_id: str, stored: str | None) -> datetime | None:
        """A record's stored time; None when it has none, or no usable one (core/usable_time.py)."""
        return self.usable(source_id, _ts(stored))

    def tz_for(self, source_id: str) -> ZoneInfo | None:
        source = self.sources.get(source_id)
        return zone_info(source.tz) if source is not None else None


# ---------------------------------------------------------------- reads kept for one audit


class _Cursor:
    """The rows one query gave, read again as a cursor gives them."""

    def __init__(self, rows: list[Any]) -> None:
        self._rows, self._at = rows, 0

    def __iter__(self) -> Iterator[Any]:
        while self._at < len(self._rows):
            self._at += 1
            yield self._rows[self._at - 1]

    def fetchone(self) -> Any:
        if self._at >= len(self._rows):
            return None
        self._at += 1
        return self._rows[self._at - 1]

    def fetchall(self) -> list[Any]:
        out, self._at = self._rows[self._at :], len(self._rows)
        return out


class _KeptConn:
    """A connection whose queries are each run once while reads are kept (`reads_kept`)."""

    def __init__(self, conn: sqlite3.Connection, kept: dict[object, list[Any]]) -> None:
        self.raw, self._kept = conn, kept

    def execute(self, sql: str, params: Any = ()) -> _Cursor | sqlite3.Cursor:
        try:
            k = ("sql", sql, tuple(params) if isinstance(params, list | tuple) else params)
            hash(k)
        except TypeError:
            return self.raw.execute(sql, params)
        if k not in self._kept:
            self._kept[k] = self.raw.execute(sql, params).fetchall()
        return _Cursor(self._kept[k])

    def __getattr__(self, name: str) -> Any:
        return getattr(self.raw, name)


@dataclass
class _Kept:
    conn: sqlite3.Connection
    # (zone read as, phones moved) or None -> data
    data: dict[tuple[str, frozenset[str]] | None, CaseData] = field(default_factory=dict)
    rows: dict[object, Any] = field(default_factory=dict)


_KEPT: ContextVar[_Kept | None] = ContextVar("check_reads_kept", default=None)


@contextmanager
def reads_kept(conn: sqlite3.Connection) -> Iterator[None]:
    """Inside this block the checks read the case once: each query, each list of rows and the
    case's lookups (CaseData) are kept and given again, so the phone-zone hold can run a check
    many times over without reading the database again. Nothing may write to the tables the
    checks read inside it; the pipeline opens it around one claim's checks. Results are those
    of reading the database each time."""
    kept = _KEPT.get()
    if kept is not None and kept.conn is conn:
        yield
        return
    token = _KEPT.set(_Kept(conn))
    try:
        yield
    finally:
        _KEPT.reset(token)


def case_data(conn: sqlite3.Connection) -> CaseData:
    """CaseData(conn), kept while reads are kept (`reads_kept`): one per zone every phone reads
    as (`zones.read_as`), sharing every lookup but the sources' zones. A traced run (the
    phone-zone hold, core/audit/checks/_trace.py) gets the phones' zones traced."""
    kept = _KEPT.get()
    if kept is None or kept.conn is not conn:
        data = CaseData(conn)
    else:
        forced = reading_as()
        zone = None if forced is None else (str.__str__(forced), reading_phones())
        with _trace.paused():
            data = kept.data.get(zone)
            if data is None:
                other = next(iter(kept.data.values()), None)
                if other is None:
                    data = CaseData(conn)
                    data.conn = _KeptConn(conn, kept.rows)  # type: ignore[assignment]
                    data.__dict__["_line_numbers"] = {}  # shared by every copy
                    data.__dict__["_other_forms"] = {}
                    _ties(data)
                    _numbers(data)
                else:  # every lookup but the sources' zones is read alike in every zone
                    data = copy.copy(other)
                    data.sources = read_sources(conn)
                kept.data[zone] = data
    trace = _trace.tracing()
    if trace is None:
        return data
    with _trace.paused():
        out = copy.copy(data)
        out.sources = {
            sid: s if s.tz is None else replace(s, tz=_trace.Zone(s.tz, trace))
            for sid, s in data.sources.items()
        }
    return out


def keep[T](data: CaseData, k: tuple, make: Callable[[], T]) -> T:
    """make(), kept under k while reads are kept (`reads_kept`), else made each time. Only for a
    value read alike in every zone and for every window: make reads neither (no Row holds a
    zone). The value is shared: never change it."""
    kept = _KEPT.get()
    conn = getattr(data.conn, "raw", data.conn)
    if kept is None or kept.conn is not conn:
        return make()
    if k not in kept.rows:
        with _trace.paused():
            kept.rows[k] = make()
    return kept.rows[k]


def keep_rows(data: CaseData, k: tuple, make: Callable[[], list[Row]]) -> list[Row]:
    """A list of rows `keep` keeps, as a list of its own."""
    return list(keep(data, k, make))


def length_fits(data: CaseData, call_id: str, seconds: int | None, length: tuple[int, int]) -> bool:
    """Whether a call is shown to have lasted `length`. One that writes two lengths, both above 0,
    stores none: it is shown to have been answered (a length from one second, with no longest),
    and nothing else about its length."""
    if seconds is None:
        any_length = length[0] <= 1 and length[1] >= ANY_LENGTH_S
        return any_length and call_id in data.two_lengths["answered"]
    return length[0] <= seconds <= length[1]


def writes_two_lengths(data: CaseData, call_id: str) -> bool:
    """Whether the call's record writes two different lengths, so that none is stored."""
    return any(call_id in ids for ids in data.two_lengths.values())


# ---------------------------------------------------------------- parties


@dataclass
class Party:
    label: str
    keys: set[Key] = field(default_factory=set)
    notes: list[str] = field(default_factory=list)  # how each key was found
    record_ids: list[str] = field(default_factory=list)  # rows a handle resolution relied on
    # other accounts a name the claim writes may be on, each with the name and where the case
    # gives it (`also_named`). Never read as the party's: a check whose answer they would change
    # stays open (`TemplateCheck._other_accounts`)
    also: dict[Key, tuple[str, str]] = field(default_factory=dict)
    # those of `keys` such a name gave: the claim may mean the others in their place
    unsure: set[Key] = field(default_factory=set)

    def describe(self) -> str:
        ids = ", ".join(sorted(fmt_key(k) for k in self.keys)) or "no accounts"
        return f"{self.label} ({ids})"


def person_party(data: CaseData, person_id: str) -> Party:
    """A person's accounts: the owner accounts of each phone an expert-confirmed device_owner
    stipulation gives them, plus accounts an expert confirmed as theirs. A proposed
    stipulation is not ownership yet: it is named in the notes and never used."""
    out = Party(person_id)
    for stip_id, device_id, pid, status in data.stipulations:
        if pid != person_id:
            continue
        if status != "confirmed":
            out.notes.append(
                f"stipulation {stip_id} ({device_id}) is {status}, not confirmed, so it is not used"
            )
            continue
        owned = [a for a in data.accounts.values() if a.device_id == device_id]
        out.keys.update(a.key for a in owned)
        out.notes.append(
            f"{person_id} = owner accounts of {device_id}, per confirmed stipulation {stip_id}"
        )
    for link_id, account_id, pid in data.links:
        acc = data.accounts.get(account_id)
        if pid == person_id and acc is not None:
            out.keys.add(acc.key)
            out.notes.append(f"{person_id} uses {fmt_key(acc.key)}, per confirmed link {link_id}")
    if not out.keys:
        out.notes.append(
            f"no confirmed stipulation or confirmed link ties {person_id} to any account"
        )
    return out


def account_party(data: CaseData, account_ids: Iterable[str]) -> Party:
    ids = list(account_ids)
    out = Party("/".join(ids))
    for aid in ids:
        acc = data.accounts.get(aid)
        if acc is None:
            out.notes.append(f"account {aid} is not in this case")
        else:
            out.keys.add(acc.key)
    return out


# Apps whose identifiers are phone numbers: SMS and call apps (the tel namespace), a phone's
# messages app and its call log. On any other app a run of digits may be a user id.
_NUMBER_APPS = {"native messages", "unknown"}
# One North American number as a phone app writes it: "+1 919-888-7386", "19198887386" or
# "9198887386" (area code and exchange start 2-9).
_NANP_RE = re.compile(r"(?:\+?1)?([2-9]\d{2}[2-9]\d{6})", re.ASCII)


def number_of(acc: Account) -> str | None:
    """The North American number a phone app's account writes, as its ten digits, or None:
    "+19198887386", "19198887386" and "9198887386" on SMS, a phone's messages app or its call
    log all give "9198887386". None for another country's number, a seven-digit or short code,
    eleven bare digits not starting with 1, digits on a chat app (a user id there), or digits
    in another script. The checks never read two spellings as one party's (#323 drops the
    fold for v6): this only finds the number, for `_sides` and the hold (`other_forms`)."""
    if namespace(acc.app) != "tel" and acc.app.strip().lower() not in _NUMBER_APPS:
        return None
    return _nanp(acc.identifier)


def _visible(text: str) -> str:
    """The text as a number is read: without Unicode format characters (category Cf), such as
    the direction marks a phone wraps a contact's number in ("\u202a+1 (919) 555-0102\u202c"),
    then NFKC-normalized, so full-width "\uff0b\uff11\uff19..." reads as "+19...". Only the
    number reading uses it: account keys stay on NFC (`key`, `norm_identifier`)."""
    shown = "".join(ch for ch in text if unicodedata.category(ch) != "Cf")
    return unicodedata.normalize("NFKC", shown)


def _ascii_digits(text: str) -> str:
    """Every decimal digit in the text, in any script, as an ASCII digit ("\u0669" -> "9")."""
    return "".join(str(unicodedata.decimal(ch)) for ch in text if unicodedata.category(ch) == "Nd")


def _nanp(identifier: str) -> str | None:
    """The ten digits of a North American number written alone ("+1 (919) 555-0102",
    "19195550102", "9195550102"), or None."""
    m = _NANP_RE.fullmatch(re.sub(r"[\s().\-]", "", _visible(identifier).strip()))
    return m.group(1) if m else None


def tied_people(data: CaseData) -> dict[Key, set[str]]:
    """Each account key a confirmed fact ties to a person: an expert-confirmed identity link,
    or a confirmed device_owner stipulation (the owner accounts of that phone)."""
    out: dict[Key, set[str]] = {}
    for _, account_id, pid in data.links:
        acc = data.accounts.get(account_id)
        if acc is not None:
            out.setdefault(acc.key, set()).add(pid)
    for _, device_id, pid, status in data.stipulations:
        if status != "confirmed":
            continue
        for acc in data.accounts.values():
            if acc.device_id == device_id:
                out.setdefault(acc.key, set()).add(pid)
    return out


def several_users(k: Key, users: Iterable[str]) -> str:
    """The line for an account confirmed facts tie to more than one person."""
    who = sorted(users)
    return (
        f"{fmt_key(k)} has {len(who)} confirmed users, {', '.join(who[:-1])} and {who[-1]}, and the"
        " record does not show which of them it was, so an expert must decide"
    )


def on_shared_accounts(
    data: CaseData,
    person_ids: Iterable[str],
    record_ids: Iterable[str],
    senders: Collection[str] = (),
) -> dict[Key, set[str]]:
    """The accounts with several confirmed users that alone put one of these people on one of these
    records, each with its users. The record shows the account and not which of them it was. A side
    the record leaves blank is the phone's own account. For `senders`, who the claim says sent the
    records, an account of theirs among the receivers says nothing of who sent it."""
    shared = {k: who for k, who in _ties(data).items() if len(who) > 1}
    if not shared:
        return {}
    theirs = [(person_party(data, pid).keys, pid in senders) for pid in person_ids]
    out: dict[Key, set[str]] = {}
    for source, device, app, way, frm, others in data.conn.execute(
        "WITH cited(id) AS (SELECT value FROM json_each(?))"
        " SELECT m.source_id, NULL, t.app, m.direction, m.sender_account_id,"
        " (SELECT json_group_array(r.account_id) FROM message_recipients r"
        " WHERE r.message_id = m.id) FROM messages m JOIN cited USING (id)"
        " JOIN threads t ON t.id = m.thread_id UNION ALL"
        " SELECT c.source_id, c.device_id, c.app, c.direction, c.from_account_id,"
        " CASE WHEN c.to_account_id IS NULL THEN '[]' ELSE json_array(c.to_account_id) END"
        " FROM calls c JOIN cited USING (id)",
        (json.dumps(sorted(set(record_ids))),),
    ):
        to = json.loads(others)
        on = {data.accounts[x].key for x in (frm, *to) if x in data.accounts}
        sent = {data.accounts[frm].key} if frm in data.accounts else set()
        if (frm is None and way == "outgoing") or (not to and way in ("incoming", "missed")):
            phones = {device} if device else set(data.sources[source].device_ids)
            own = {
                a.key
                for a in data.accounts.values()
                if a.device_id in phones
                and (
                    a.key[0] == namespace(app)
                    or not any(
                        b.device_id in phones and b.key[0] == namespace(app)
                        for b in data.accounts.values()
                    )
                )
            }
            on |= own
            sent |= own if frm is None and way == "outgoing" else set()
        for keys, wrote in theirs:
            for side in (on, sent) if wrote else (on,):
                if (mine := side & keys) and mine <= shared.keys():
                    out.update({k: shared[k] for k in mine})
    return out


def doubtful_names(data: CaseData) -> dict[Key, list[Key]]:
    """The accounts tied to someone by a confirmed link although they stand for calls and messages
    in no chat that a file shows only by a name (`in_no_chat`), and another account on the app is
    shown by that name too, each with those others: two people may be behind the name. One confirmed
    as the same person's is no second one."""
    ties = _ties(data)
    out: dict[Key, list[Key]] = {}
    if not any(in_no_chat(k) for k in ties):
        return out
    for held in _shown_by_name(data).values():
        keys = {a.key for a in held}
        for k in (k for k in keys if in_no_chat(k) and k in ties):
            if others := {o for o in keys if o != k and ties.get(o) != ties[k]}:
                out[k] = sorted(others | set(out.get(k, ())))
    return out


def doubtful_name(k: Key, others: Sequence[Key]) -> str:
    return (
        f"{fmt_key(k)} stands for calls and messages in no chat that the file shows only by that"
        f" name, and the case holds {len(others)} other account{'s' if len(others) > 1 else ''} on"
        f" the app shown by it ({', '.join(fmt_key(o) for o in others[:3])}"
        f"{', and more' if len(others) > 3 else ''}), so its confirmed link does not settle who was"
        " on them"
    )


def covered_by_name(conn: sqlite3.Connection, account_id: str) -> str | None:
    """What a link on this account covers, when it stands for every record in no chat its file
    shows by one name: 'all 7 calls that WhatsApp in item1.xlsx shows only as "Alex"'. None for
    another account."""
    keys = {
        aid: account_key(aid, app, ident, shown)
        for aid, app, ident, shown in conn.execute(
            "SELECT id, app, identifier, display_name FROM accounts"
        )
    }
    if account_id not in keys or not in_no_chat(keys[account_id]):
        return None
    ids = json.dumps([a for a, k in keys.items() if k == keys[account_id]])
    calls, messages = conn.execute(
        "WITH a(id) AS (SELECT value FROM json_each(?)) SELECT"
        " (SELECT COUNT(*) FROM calls WHERE from_account_id IN a OR to_account_id IN a),"
        " (SELECT COUNT(*) FROM messages m WHERE sender_account_id IN a OR EXISTS (SELECT 1 FROM"
        " message_recipients r WHERE r.message_id = m.id AND r.account_id IN a))",
        (ids,),
    ).fetchone()
    app, name, file = conn.execute(
        "SELECT a.app, a.identifier, s.file_name FROM accounts a JOIN sources s"
        " ON s.id = a.source_id WHERE a.id = ?",
        (account_id,),
    ).fetchone()
    held = [
        f"{n:,} {noun}{'' if n == 1 else 's'}"
        for n, noun in ((calls, "call"), (messages, "message"))
        if n
    ]
    some = "the" if calls + messages == 1 else "all"
    return f'{some} {" and ".join(held) or "records"} that {app} in {file} shows only as "{name}"'


def apart_from_shared(
    data: CaseData, people: set[str], doubtful: Collection[Key] = ()
) -> tuple[CaseData, set[Key]]:
    """The case read with none of these people using any account that others use too, and those
    accounts: what it holds if every record on them is another user's. The accounts of `doubtful`
    are read as tied to no one."""
    shared = {k for k, who in _ties(data).items() if len(who) > 1 and who & people}
    other = CaseData(data.conn)
    other.sources = data.sources  # with the zones this read puts on them (`zones.read_as`)
    held = {a.id for a in data.accounts.values() if a.key in shared}
    phones = {data.accounts[x].device_id for x in held} - {None}
    other.links = [
        x
        for x in data.links
        if not (x[1] in held and x[2] in people)
        and not (x[1] in data.accounts and data.accounts[x[1]].key in doubtful)
    ]
    other.stipulations = [x for x in data.stipulations if not (x[1] in phones and x[2] in people)]
    return other, shared


def _ties(data: CaseData) -> dict[Key, set[str]]:
    """`tied_people`, built once per CaseData (`_sides` reads it on every row)."""
    cached = data.__dict__.get("_ties")
    if cached is None:
        cached = tied_people(data)
        data.__dict__["_ties"] = cached
    return cached


def _numbers(data: CaseData) -> dict[Key, str]:
    """Each account key -> the number `number_of` reads for it; built once per CaseData."""
    cached = data.__dict__.get("_numbers")
    if cached is None:
        cached = {a.key: n for a in data.accounts.values() if (n := number_of(a))}
        data.__dict__["_numbers"] = cached
    return cached


_DIGIT_GROUP_RE = re.compile(r"\d+")
_AREA_OR_EXCHANGE = "23456789"  # a North American area code or exchange never starts 0 or 1


def _tens(digits: str, *, exchange: bool = True) -> set[str]:
    """Every run of ten digits that reads as a North American number: its area code, and with
    `exchange` its exchange too, start 2 to 9."""
    return {
        digits[i : i + 10]
        for i in range(len(digits) - 9)
        if digits[i] in _AREA_OR_EXCHANGE and (not exchange or digits[i + 3] in _AREA_OR_EXCHANGE)
    }


# a number at the start of an identifier, after an optional "tel:" or "sip:" and an optional
# international prefix ("+", "00", "011"): the prefix and the number-like characters after it
_NUMBER_HEAD_RE = re.compile(r"(?:tel:|sip:)?\s*(\+|00|011)?([\d\s().\-]+)")
# a number written alone: digits, spaces, dots and dashes, and one group in parentheses before
# its last digits ("010 1234 5678", "(030) 1234567", "+43 (1) 234567"); never "9195550102 (2)",
# a contact's second entry (Claude duet on a56885a)
_ALONE_RE = re.compile(r"\+?[\d .\-]*(?:\(\d+\)[\d .\-]*)?\d")
_NATIONAL_DIGITS = 10  # digits a line is matched on
_LONGEST_NUMBER = 15  # digits in the longest international number (ITU-T E.164)
_EXTENSION = 3  # digits in groups after a number that are read as no part of it, at most
_LONGEST_CODE = 3  # digits in the longest country code (ITU-T E.164)
# a whole North American number in its own groups, then more ("919 555 0102 4", an extension)
_NANP_THEN_MORE_RE = re.compile(
    r"\+?(?:1[ .\-]*)?\(?[2-9]\d\d\)?[ .\-]*[2-9]\d\d[ .\-]*\d{4}[ .\-]+\d"
)


def _international_digits(acc: Account) -> str | None:
    """The digits of a number with another country's code than 1, written at the start of the
    identifier: ten digits or more after "+", "00" or "011" ("+44 7700 900100", "0049 151
    23456700"), or more than ten digits alone ("447700900100", the WhatsApp id
    "447700900100@s.whatsapp.net"); a "1" then more than ten digits, written solid, is
    no North American number either. None for any other identifier."""
    head = _visible(acc.identifier).strip().lower().split("@")[0]
    m = _NUMBER_HEAD_RE.match(head)
    if m is None:
        return None
    plain = _ALONE_RE.fullmatch(head) is not None or m.end() == len(head) and m.group(2).isdigit()
    if _NANP_THEN_MORE_RE.match(head) or (m.group(1) is None and not plain):
        return None
    digits = _ascii_digits(m.group(2))
    if len(digits) > _LONGEST_NUMBER and not m.group(2).isdigit():
        return None  # two numbers in one field ("555-0102 2125550188")
    if digits.startswith("1"):
        # written solid, such digits are a number of their own ("+191955501027"); in groups, "1"
        # is North America's code and the rest a number, then more ("011 1 919-555-0102 7",
        # "1 91955501027"), but for Australia's prefix ("0011 44 ...": no area code starts "1")
        prefixed = m.group(1) is not None
        abroad = m.group(2).isdigit() or (prefixed and digits[1] not in _AREA_OR_EXCHANGE)
        return digits if plain and len(digits) > 11 and abroad else None
    # after a prefix, ten digits are a whole number too ("+6591234567;ext=4")
    return digits if len(digits) > 10 or (m.group(1) and len(digits) == 10) else None


def _party_numbers(acc: Account) -> tuple[str, set[str], set[str]]:
    """How the hold reads a party's own account, by digit runs and no list of separators:
    its digits (before any "@", else all of them, in any script), the ten-digit numbers it may
    write, and the seven-digit local numbers. A number `number_of` or `_nanp` reads is the one
    ten; any other identifier gives every ten-digit run in it that reads as a number
    ("9195550102p4", "+19195550102:5060", "1-919-555-0102/2", "001 919 555 0102"; with none,
    a run whose area code alone reads so) and, with no ten, every seven-digit run whose
    exchange reads so ("5550102p4") (validation overseer on f26c12b: a list of separators
    always missed one)."""
    n = number_of(acc) or _nanp(acc.identifier.split("@")[0])
    if n:
        return n, {n}, {n[-_LOCAL_DIGITS:]}
    # another country's number gives its national number, the last ten digits: a run across
    # the country code is no number of its own (Claude duet on eddd24f)
    if intl := _international_digits(acc):
        return intl, {intl[-10:]}, {intl[-_LOCAL_DIGITS:]}
    shown = _visible(acc.identifier)
    digits = _ascii_digits(shown.split("@")[0]) or _ascii_digits(shown)
    tens = _tens(digits) or _tens(digits, exchange=False)  # "+1 555 000 0002"
    if tens:
        # seven digits written as their own group or groups, beside a ten, count too: "555-0102
        # or 2125550188", "555 0102 / 2125550188" (validation overseer run 3 on 625ce28)
        groups = [_ascii_digits(g) for g in _DIGIT_GROUP_RE.findall(shown.split("@")[0])]
        chunks = {
            d
            for i in range(len(groups))
            for j in range(i + 1, len(groups) + 1)
            if len(digits) > 10  # ten digits are the one number ("69 516 81 536")
            and len(d := "".join(groups[i:j])) == _LOCAL_DIGITS
            and d[0] in _AREA_OR_EXCHANGE
        }
        return digits, tens, {t[-_LOCAL_DIGITS:] for t in tens} | chunks
    if _ALONE_RE.fullmatch(shown.strip().split("@")[0]) and len(digits) >= _LOCAL_DIGITS:
        # a number written alone, seven to ten digits: the local number is the last seven, not
        # every run (neighbours "83454182" and "83454181" share "8345418": validation overseer,
        # neighbour numbers probe on eddd24f; "8345 4182", "+43 1 234567": duet on a56885a)
        return digits, set(), {digits[-_LOCAL_DIGITS:]}
    span = range(len(digits) - _LOCAL_DIGITS + 1)
    return (
        digits,
        set(),
        {digits[i : i + _LOCAL_DIGITS] for i in span if digits[i] in _AREA_OR_EXCHANGE},
    )


def other_forms(data: CaseData, keys: set[Key]) -> set[str]:
    """Accounts, on any app, that may write one of these accounts' phone numbers in another
    spelling or form ("+1" or not, too), read by digit runs both ways (`_party_numbers`): the other
    account's digits hold a party's ten-digit number or its seven-digit local number as a run,
    or a party's digits hold the other account's ten-digit number or its local number
    ("tel:+19198887386", "+19198887386;ext=4", "sip:+19198887386@carrier.example",
    "+44 919 888 7386", "8887386", the number on a chat app; and a party's own account
    written any of those ways). They may be the same line or not; an absence or an "at most"
    count never passes over their rows. No spelling joins a party; this hold is loose on purpose.
    A party account of seven digits or more that gives no number at all (never, by the rule
    above) holds every account of seven digits or more instead (runtime guard).
    With them, the accounts shown only by a name a party's account is shown by too
    (`_same_shown_name`)."""
    held: dict[frozenset[Key], set[str]] = data.__dict__.setdefault("_other_forms", {})
    wanted = frozenset(keys)
    if wanted not in held:
        held[wanted] = _other_forms(data, keys) | _same_shown_name(data, keys)
    return set(held[wanted])


def _shown_by_name(data: CaseData) -> dict[tuple[str, str], list[Account]]:
    """The accounts of each app by each name they carry, where one of them has no identifier (a
    name only accounts with an identifier carry tells nothing); built once per CaseData."""
    named = data.__dict__.get("_by_name")
    if named is None:
        named = {}
        for a in data.accounts.values():
            for name in {a.identifier, a.display_name or ""}:
                if name := fold_text(name).strip().casefold():
                    named.setdefault((a.key[0], name), []).append(a)
        named = {k: v for k, v in named.items() if any(name_only(a.key) for a in v)}
        data.__dict__["_by_name"] = named
    return named


def _same_shown_name(data: CaseData, keys: set[Key]) -> set[str]:
    """The accounts on a party's app that carry a name one of the party's accounts does, where
    the export shows one of the two by name only: nothing says they are one account, and nothing
    tells them apart, so no check passes over the other's records."""
    out: set[str] = set()
    ties = _ties(data)
    for held in _shown_by_name(data).values():
        mine = [a for a in held if a.key in keys]
        alone = any(name_only(a.key) for a in mine)
        users = [ties.get(a.key, set()) for a in mine]
        out |= {
            a.id
            for a in held
            if mine
            and a.key not in keys
            and (alone or name_only(a.key))
            # one confirmed as someone else's is told apart by that fact
            and not (all(users) and (t := ties.get(a.key)) and not t & set().union(*users))
        }
    return out


def _other_forms(data: CaseData, keys: set[Key]) -> set[str]:
    parties = []
    guard = False
    for a in data.accounts.values():
        if a.key not in keys:
            continue
        digits, tens, locals_ = _party_numbers(a)
        if len(digits) < _LOCAL_DIGITS:
            continue  # a short code or a name: no number
        if not tens and not locals_:
            guard = True
            continue
        parties.append((digits, tens, locals_))
    if not parties and not guard:
        return set()
    out: set[str] = set()
    for a in data.accounts.values():
        if a.key in keys:
            continue
        d = _ascii_digits(_visible(a.identifier))
        if guard and len(d) >= _LOCAL_DIGITS:
            out.add(a.id)
            continue
        theirs = {intl[-10:]} if (intl := _international_digits(a)) else _tens(d)
        their_locals = {t[-_LOCAL_DIGITS:] for t in theirs} | (
            {d} if len(d) == _LOCAL_DIGITS else set()
        )
        if any(
            any(t in d for t in tens)
            or any(x in d for x in locals_)
            or any(t in digits or t[-_LOCAL_DIGITS:] in locals_ for t in theirs)
            # a party's local number with more after it ("555-0102 4") has no ten of its own
            or (not tens and any(x in digits for x in their_locals))
            for digits, tens, locals_ in parties
        ):
            out.add(a.id)
    return out


# digits in a row, or letters in a row; any sign may stand between two of them
_PIECE_RE = re.compile(r"\d+|[^\W\d_]+")
# WhatsApp ids that are no phone number: a group's, which begins with its maker's number, a list's,
# a channel's, and the code of a person whose number is hidden
_NO_NUMBER_RE = re.compile(r"@(?:g\.us|broadcast|newsletter|lid)$", re.IGNORECASE)
# one number with its country's code: after a "+", or as a WhatsApp id, with a device or without
_WHOLE_RE = re.compile(
    r"(?:(?:tel|sms):)?\+([\d\s().\-]+)|(\d+)(?:[.:]\d+)*@(?:s\.whatsapp\.net|c\.us)",
    re.IGNORECASE,
)
# one North American number, in groups or not ("1/919/555-0103"), but never "555-2103 919"
_NANP_ALONE_RE = re.compile(
    r"[\W_]*(?:1[\W_]*)?([2-9]\d\d)[\W_]*([2-9]\d\d)[\W_]*(\d{4})[\W_]*", re.ASCII
)
# the 9 that Brazil has put into mobile numbers, which WhatsApp leaves out of older ones
_BRAZIL_RE = re.compile(r"(?<=^55\d\d)9(?=\d{8}$)")
_SHORTEST = 6  # digits in the shortest local number read: five are a service's short code
_KNOWN = 10  # digits at the end that two numbers known to be one share, or all of the shorter
_LOOK_ALIKE = str.maketrans("OoIl", "0011")  # letters typed for digits
_KEYPAD = str.maketrans("ABCDEFGHIJKLMNOPQRSTUVWXYZ", "22233344455566677778889999")


class WrittenNumber(NamedTuple):
    """The phone numbers an identifier may write, with any sign, word or letter before, between or
    after their digits, and more than one of them in it."""

    numbers: frozenset[str]  # the last ten digits of each, or all it has after its first zeros
    cut: frozenset[str]  # the last seven of one written as another's end ("555-0102/03")
    lines: tuple[str, ...]  # all its digits in one line, then with its letters read as digits
    whole: str | None  # the digits of one number written with its country's code
    nanp: str | None  # the ten digits of one North American number

    def may_be(self, other: WrittenNumber) -> bool:
        """False where the two are known not to write one phone number. They may where the last
        seven digits of one stand anywhere in the other, so as it is dialled at home ("07700
        900123" for "+447700900123") and with no area code as well. It holds a claim open or keeps
        two records from being told apart, and never makes two spellings one party's. About one id
        of 18 digits in a million holds a number's last seven digits by chance, and one code of 32
        digits and letters in a hundred thousand."""
        known = self._whole_ones(other)
        if known is None:
            known = self._holds(other.numbers | other.cut, _LOCAL_DIGITS)
            known = known or other._holds(self.numbers | self.cut, _LOCAL_DIGITS)
        return known

    def is_one(self, other: WrittenNumber) -> bool:
        """True where the two are known to write one phone number: the last ten digits of one, or
        all of one that has fewer, stand in the other."""
        known = self._whole_ones(other)
        if known is None:
            known = self._holds(other.numbers, _KNOWN) or other._holds(self.numbers, _KNOWN)
        return known

    @property
    def parts(self) -> set[str]:
        """Two may be one number only where they share one of these, so of many only a few are
        compared: every seven digits in a row, and how each number ends."""
        n = _LOCAL_DIGITS
        inside = {line[i : i + n] for line in self.lines for i in range(len(line) - n + 1)}
        ends = {x[-n:] for x in self.numbers | self.cut} | {x[-_SHORTEST:] for x in self.numbers}
        return inside | ends

    def _whole_ones(self, other: WrittenNumber) -> bool | None:
        """Whether two whole numbers are one, or None where that is not known, as where one of the
        two may not be whole."""
        if self.nanp and other.nanp:
            return self.nanp == other.nanp
        # with an extension after it ("+44 20 7555 0103 12") one ends otherwise
        if self.whole and other.whole and self.whole[-7:] == other.whole[-7:]:
            return _one_whole(self.whole, other.whole)
        return None

    def _holds(self, numbers: frozenset[str], last: int) -> bool:
        """Whether the last digits of one of these numbers stand in this identifier, those of a
        local number of six at the end of a number."""
        return any(
            any(n[-last:] in line for line in self.lines)
            if len(n) >= _LOCAL_DIGITS
            else any(own.endswith(n) for own in self.numbers)
            for n in numbers
        )


def _one_whole(a: str, b: str) -> bool | None:
    """Whether two whole numbers that end alike are one: digit for digit, or but for the 9 of
    `_BRAZIL_RE`. None for two of one country and of two lengths otherwise, which may be one: other
    countries have put digits into numbers too ("+229 97 12 00 02", "+229 01 97 12 00 02")."""
    a, b = sorted((a, b), key=len)
    if a in (b, _BRAZIL_RE.sub("", b)):
        return True
    one_country = a[:2] == b[:2] or a[0] == b[0] == "7"  # Russia's code has one digit
    return None if one_country and len(a) != len(b) else False


def written_number(identifier: str) -> WrittenNumber:
    """The phone numbers an identifier may write (`WrittenNumber`)."""
    text = _visible(identifier).strip()
    if _NO_NUMBER_RE.search(text):
        text = ""
    runs: list[list[str]] = [[]]  # the groups of digits with no word between them
    for piece in _PIECE_RE.findall(text):
        if piece[0].isdecimal():
            runs[-1].append(_ascii_digits(piece))
        else:
            runs.append([])
    line = ""
    numbers: set[str] = set()
    cut: set[str] = set()
    ends: deque[str] = deque(maxlen=8)  # the last seven digits before each of the last few breaks
    for groups in runs:
        for group in groups:
            if len(group) < _LOCAL_DIGITS:
                cut.update(end[: -len(group)] + group for end in ends)
            line += group
            if len(line) >= _LOCAL_DIGITS:
                ends.append(line[-_LOCAL_DIGITS:])
        run = "".join(groups)
        numbers |= {run, line}
        # a number may end before another one that no word comes before
        numbers.update(
            run[:n]
            for n in accumulate(len(group) for group in groups)
            if n >= _NATIONAL_DIGITS and len(run) - n >= _LOCAL_DIGITS
        )
    lines = [line]
    # not "s.whatsapp.net", whose letters every id there has; but all of "919-555-0103 @home, ..."
    name = re.sub(r"@\D*$", "", text)
    if len(line) >= 3 and re.search("[A-Za-z]", name):  # three digits: "1-800-MY-APPLE" has four
        lines += [_ascii_digits(name.translate(_LOOK_ALIKE)),
                  _ascii_digits(name.upper().translate(_KEYPAD))]  # fmt: skip
    m = _WHOLE_RE.fullmatch(text)
    alone = (m.group(1) or m.group(2)) if m else name
    nanp = _NANP_ALONE_RE.fullmatch(alone)
    whole = _ascii_digits(alone) if m else ""
    # no country's code begins with 0, and 1 is North America's
    if not (_LOCAL_DIGITS < len(whole) <= _LONGEST_NUMBER and (nanp or whole[0] not in "01")):
        whole = ""
    numbers.add(whole)  # a WhatsApp id may have a device's number after it
    return WrittenNumber(
        frozenset(x[-_KNOWN:] for n in numbers if len(x := n.lstrip("0")) >= _SHORTEST),
        frozenset(cut),
        tuple(lines),
        whole or None,
        "".join(nanp.groups()) if nanp else None,
    )


def form_accounts(data: CaseData, found: list[Party], party_ids: list[set[str]]) -> set[str]:
    """Every account `other_forms` finds for any of the parties, less their own: a record on
    one may be the parties' in another spelling, which the checks never read as theirs."""
    every = set().union(*party_ids) if party_ids else set()
    return set().union(*(other_forms(data, x.keys) for x in found)) - every if found else set()


def side_forms(
    data: CaseData, sides: tuple[set[Key], set[Key]], side_ids: tuple[set[str], set[str]]
) -> tuple[set[str], set[str]]:
    """The accounts `other_forms` finds for each of two sides, less that side's own."""
    return (other_forms(data, sides[0]) - side_ids[0], other_forms(data, sides[1]) - side_ids[1])


def naming_both(
    data: CaseData,
    sides: tuple[set[Key], set[Key]],
    side_ids: tuple[set[str], set[str]],
    kinds: Iterable[CallKind | str] = (),
) -> set[str]:
    """The records stored with no side, for what they write twice, that name a party of each side
    among all they name (`CaseData.named_with_no_side`), in any spelling `other_forms` finds. An
    account listed that the case does not hold may be anyone's, beside a party of one side. Each may
    be contact between the two, whoever owns the phone, so no check passes over it; who placed such
    a call is not known. With `kinds`, not a call of a kind the source gives and the claim does not
    name."""
    if not data.named_with_no_side:
        return set()
    forms = side_forms(data, sides, side_ids)
    wanted = [side_ids[i] | forms[i] for i in (0, 1)]
    of_kind = {str(k) for k in kinds}
    out = set()
    for i, named in data.named_with_no_side.items():
        on = [bool(named & w) for w in wanted]
        if not (all(on) or (any(on) and named - data.accounts.keys())):
            continue
        kind = data.call_kinds.get(i)
        if not of_kind or kind is None or kind in of_kind:
            out.add(i)
    return out


def other_form_rows(
    data: CaseData,
    sides: tuple[set[Key], set[Key]],
    side_ids: tuple[set[str], set[str]],
    sources: Iterable[str],
    channels: Iterable[str],
    window: TimeWindow,
    *,
    messages: bool = True,
    calls: bool = True,
    skip: Iterable[str] = (),
) -> tuple[list[Row], str]:
    """Rows on the sources and channels, in the window or undated, that hold an account
    `other_forms` finds for one side beside the other side, or beside nothing either side
    names: they may be contact between the two in another spelling of a number,
    so an absence or an "at most" count does not pass over them. A row is read on the channels
    as the parties' own rows are: `channel_ok`, or `channel_maybe` (a message that may be on the
    service named), since such a row holds them open too. Returns them and the line that says
    so ("" when none). Rows in `skip` are left out."""
    forms = side_forms(data, sides, side_ids)
    every = forms[0] | forms[1]
    if not every:
        return [], ""
    wanted = set(sources)
    pool = (messages_for_accounts(data, every) if messages else []) + (
        calls_for_accounts(data, every) if calls else []
    )
    skipped = set(skip)  # rows the check already reads as between the two
    found = [
        r
        for r in pool
        if r.id not in skipped
        and r.source_id in wanted
        # read through the same channel read as the parties' own rows: one that may be on the
        # channel named holds too, so a held form never passes where the linked account's row
        # would not (overseer grid on ecb575b)
        and (channel_ok(r, channels) or channel_maybe(r, channels))
        and (r.ts_utc is None or in_window(r.ts_utc, window))
        and any(
            (r.accounts | set(r.same_line)) & forms[i]
            and (
                r.accounts & side_ids[1 - i]
                or r.accounts & forms[1 - i]
                or incomplete(r)
                or r.more_receivers
            )
            for i in (0, 1)
        )
    ]
    return found, ". ".join(
        form_lines(data, found, every, side_ids, "rows", "they may be contact between the two")
    )


def calls_also_naming(
    data: CaseData,
    sides: tuple[set[Key], set[Key]],
    side_ids: tuple[set[str], set[str]],
    sources: Iterable[str],
    channels: Iterable[str],
    window: TimeWindow,
    *,
    pids: list[str | None],
    caller: int | None = None,
    kinds: Iterable[CallKind | str] = (),
    skip: Iterable[str] = (),
) -> tuple[list[Row], str]:
    """The calls on the sources and channels, in the window or undated, whose record names several
    callers or callees and a party of each side among all it names, or of one side where it names
    no one on the other. The call stores the first only, so a check that reads the stored sides
    would pass over a call with the others. With `caller`, the side the claim says placed the call,
    only one the record may say that side placed: a caller it names, or one it does not name, and
    the other side among its callees. Where a person of the claim (`pids`) is the phone's owner, and
    the record names them beside someone else among the callers of a call the phone received, or the
    callees of one it placed, and no one on the other side, that other side is theirs: the call
    names no one more. With `kinds`, not one of a kind the source gives and the claim does not
    name. Returns them and the line that says so ("" when none).
    Rows in `skip`, already read as between the two, are left out."""
    if not data.several_on_a_side:
        return [], ""
    forms = side_forms(data, sides, side_ids)
    wanted = [side_ids[i] | forms[i] for i in (0, 1)]
    listed, skipped = data.several_on_a_side, set(skip)
    kept = set(sources)
    found = []
    everyone = {i for sides_named in listed.values() for side in sides_named for i in side}
    devices = call_devices(data, list(listed))
    ways = dict(
        data.conn.execute(
            "SELECT id, direction FROM calls WHERE id IN (SELECT value FROM json_each(?))",
            (json.dumps(sorted(listed)),),
        )
    )
    for r in calls_for_accounts(data, everyone):
        if r.id not in listed or r.id in skipped or r.source_id not in kept:
            continue
        if not (kind_ok(r, kinds) or kind_maybe(r, kinds)):
            continue
        if not channel_ok(r, channels) or not (r.ts_utc is None or in_window(r.ts_utc, window)):
            continue
        callers, callees = listed[r.id]
        # the phone owner's number among those on the side its direction says is the other's
        at, way = phone_side(data, devices.get(r.id), pids), ways.get(r.id)
        own, whole = wanted[at] if at is not None else set[str](), False
        if way in ("incoming", "missed") and not callees and callers & own and callers - own:
            callers, callees, whole = callers - own, callers & own, True
        elif way == "outgoing" and not callers and callees & own and callees - own:
            callers, callees, whole = callees & own, callees - own, True
        # an account listed that the case does not hold may be anyone's
        gone = [bool(side - data.accounts.keys()) for side in listed[r.id]]
        if caller is not None and r.side_sure:
            placed = not callers or callers & wanted[caller] or gone[0]
            if not placed or (callees and not callees & wanted[1 - caller] and not gone[1]):
                continue
        on = [bool((callers | callees | r.accounts) & w) for w in wanted]
        if all(on) or (any(on) and (any(gone) or (incomplete(r) and not whole))):
            found.append(r)
    if not found:
        return [], ""
    shown = "; ".join(f"{r.id} at {local_str(data, r)}" for r in found[:SIDELESS_SHOWN])
    more = f" and {len(found) - SIDELESS_SHOWN} more" if len(found) > SIDELESS_SHOWN else ""
    one = len(found) == 1
    return found, (
        f"{len(found)} {'call names' if one else 'calls name'}, or may name, several people on one "
        f"side, of whom only the first is stored, so {'it' if one else 'each'} may be a call "
        f"between the parties: {shown}{more}"
    )


def form_lines(
    data: CaseData,
    rows: list[Row],
    forms: set[str],
    side_ids: tuple[set[str], set[str]],
    what: str,
    so: str,
) -> list[str]:
    """What to say of rows held because they are on an account of `forms`. A party's own number
    is never named as another spelling the checks cannot read: two parties whose numbers end in
    the same digits are in each other's forms. A row held on that alone, whoever else is on it,
    gets its own line, which says only that (Claude review on #372)."""
    own = side_ids[0] | side_ids[1]
    others = confirmed_others(data, forms, own)
    unsure = forms - own - others
    spelled = [r for r in rows if (r.accounts | set(r.same_line)) & unsure]
    seen = {r.id for r in spelled}
    by_name = named_alike(data, unsure, own)
    named = [r for r in spelled if not (r.accounts | set(r.same_line)) & (unsure - by_name)]
    spelled = [r for r in spelled if r not in named]
    known = [r for r in rows if r.id not in seen and (r.accounts | set(r.same_line)) & others]
    seen |= {r.id for r in known}
    alike = [r for r in rows if r.id not in seen]
    out = []
    if spelled:
        out.append(
            f"{len(spelled)} {what} name {names_on(data, spelled, unsure)}, which may write a "
            "party's phone number in a form the checks do not read as the same number (seven "
            f"digits, another country's prefix, or a chat app), so {so}: "
            + ", ".join(r.id for r in spelled)
        )
    out += _named_line(data, named, by_name, what, so)
    out += _others_line(data, known, others, what)
    if alike:
        out.append(
            f"{len(alike)} {what} are on a party's own number ({names_on(data, alike, forms)}), "
            "and the two parties' numbers are written so like each other that the checks do not "
            f"rule them out: {', '.join(r.id for r in alike)}"
        )
    return out


def named_alike(data: CaseData, forms: set[str], own: set[str]) -> set[str]:
    """The accounts of `forms` held for a shown name (`_same_shown_name`) and for no number."""
    keys = {data.accounts[x].key for x in own if x in data.accounts}
    return (forms & _same_shown_name(data, keys)) - _other_forms(data, keys)


def confirmed_others(data: CaseData, forms: set[str], own: set[str]) -> set[str]:
    """The accounts of `forms` a confirmed fact ties to people none of the parties' accounts
    (`own`) is tied to: someone else's numbers. They are held with the rest, but no line says
    they may be a party's. Empty when a party's account has no confirmed person: whose number
    the claim means is then not known (`may_be_same_line` reads ties the same way)."""
    ties = _ties(data)
    mine = [ties.get(data.accounts[x].key) for x in own if x in data.accounts]
    if not mine or not all(mine):
        return set()
    people = set().union(*(m for m in mine if m))
    return {x for x in forms - own if (t := ties.get(data.accounts[x].key)) and not t & people}


def only_on_others(data: CaseData, row: Row, own: set[str]) -> bool:
    """True for a row whose every stored account is someone else's by a confirmed fact: with
    both sides of the claim named, no line says it may be between them."""
    return bool(row.accounts) and row.accounts <= confirmed_others(data, row.accounts, own)


def _others_line(data: CaseData, rows: list[Row], others: set[str], what: str) -> list[str]:
    """What to say of rows held on a number of `confirmed_others` (Claude review on #372)."""
    if not rows:
        return []
    return [
        f"{len(rows)} {what} are on a number confirmed as someone else's "
        f"({names_on(data, rows, others)}), written so like a party's number that the checks do "
        f"not rule them out: {', '.join(r.id for r in rows)}"
    ]


def _named_line(
    data: CaseData, rows: list[Row], by_name: set[str], what: str, so: str
) -> list[str]:
    """What to say of rows held on an account of `named_alike`."""
    if not rows:
        return []
    return [
        f"{len(rows)} {what} name {names_on(data, rows, by_name)}, another account with the "
        "name a party's account is shown by, and the export does not say whether they are one,"
        f" so {so}: " + ", ".join(r.id for r in rows)
    ]


def names_on(data: CaseData, rows: Iterable[Row], among: set[str]) -> str:
    """The accounts of `among` that are on these rows, named as the case stores them. A line
    about rows names only what is on them: a big phone holds many look-alike numbers that no
    row in the window is on (fidelity check, 2026-12-22)."""
    on = set().union(*(r.accounts | set(r.same_line) for r in rows)) & among
    return ", ".join(sorted({fmt_key(data.accounts[x].key) for x in on if x in data.accounts}))


def names_line_twice(row: Row) -> bool:
    """True for a row read with no side because both its accounts may be one phone line in two
    spellings (`_sides`): the source did store both, so no line says it names no sender."""
    return row.sender is None and bool(row.same_line)


def may_be_on(row: Row | None, channels: Iterable[str]) -> str:
    """The services of the claim's channels a `channel_maybe` message may have gone by, to print:
    SMS or MMS for one stored as either, any service named for one with none stored."""
    near = set(_NEAR_SERVICES) if row is not None and row.service else SERVICE_CHANNELS
    return " or ".join(c for c in channels if c.strip().lower() in near)


def why_held(calls: list[Row], kinds: Iterable[CallKind | str], what: str, so: str) -> list[str]:
    """What to say of calls between the two sides that may be ones the claim means but are not
    certain to be: those whose kind the source did not give (`kind_maybe`) apart from those that
    do not say for certain who placed them (`placed_by`)."""
    unsaid = [r.id for r in calls if kind_maybe(r, kinds)]
    unplaced = [r.id for r in calls if r.id not in set(unsaid)]
    out = []
    if unsaid:
        out.append(
            f"{len(unsaid)} calls {what} do not say their kind, so they {so}: {', '.join(unsaid)}"
        )
    if unplaced:
        out.append(
            f"{len(unplaced)} calls {what} do not say for certain who placed them (the direction "
            f"stored is missing or does not fit the two numbers), so they {so}: "
            + ", ".join(unplaced)
        )
    return out


def two_words(row: Row, channels: Iterable[str]) -> bool:
    """True when the row's stored service is SMS or MMS and a channel is one of the two, which
    one word can mean on a record. False for a message stored as another service on the app
    named: an iMessage an AXIOM or Cellebrite export files under "SMS"."""
    either = {MessageService.SMS.value, MessageService.MMS.value}
    return row.service in either and bool({c.strip().lower() for c in channels} & either)


def why_service(rows: list[Row], channels: Iterable[str], what: str) -> list[str]:
    """What to say of messages that may be on a service named but are not certain to be
    (`channel_maybe`): those with no service stored apart from those stored as SMS or MMS, which
    do state one, and can only be the other of the two (Claude review on #372), and from those
    on the app named but stored as another service."""
    unsaid = [r for r in rows if r.service is None]
    other = [r for r in rows if r.service is not None and not two_words(r, channels)]
    stated = [r for r in rows if r.service is not None and two_words(r, channels)]
    out = []
    if unsaid:
        out.append(
            f"{len(unsaid)} {what} have no message service stored, so they may have gone by "
            f"{may_be_on(None, channels)}: " + ", ".join(r.id for r in unsaid)
        )
    if stated:
        out.append(
            f"{len(stated)} {what} are stored as "
            f"{' or '.join(sorted({(r.service or '').upper() for r in stated}))}, and SMS and MMS"
            f" can be written for each other, so they may have gone by "
            f"{may_be_on(stated[0], channels)}: " + ", ".join(r.id for r in stated)
        )
    for kept in sorted({r.service or "" for r in other}):
        on = [r for r in other if r.service == kept]
        out.append(
            f"{len(on)} {what} are on {' or '.join(sorted({r.app for r in on}))} but stored as"
            f" {kept.upper()}, so they may not be what the claim means: "
            + ", ".join(r.id for r in on)
        )
    return out


def why_unplaced(
    data: CaseData,
    rows: list[Row],
    forms: set[str],
    party_ids: list[set[str]],
    what: str,
    so: str,
    lacks: str,
) -> list[str]:
    """Why rows that may be the claim's could not be tied to its sides, one line for each reason
    that is so, each naming its rows: `lacks` says a row stores no account on a side, for rows
    that do not; a row may name one line twice; a row is on an account of `forms`, which may
    write a party's number in another spelling, or is confirmed as someone else's; a row that
    names every party (`party_ids`, the accounts of each) is on such an account beside them. A
    row that lacks a side and is on such an account is in both lines (Claude review on #372)."""
    own = set().union(*party_ids)
    others = confirmed_others(data, forms, own)
    # a sent MMS that names a receiver who is no party
    more = [
        r
        for r in rows
        if r.more_receivers and not incomplete(r) and not (party_ids and involves_all(r, party_ids))
    ]
    left = {r.id for r in more if not r.accounts & forms}
    rows = [r for r in rows if r.id not in left]
    twice = [r for r in rows if names_line_twice(r)]
    lacking = [
        r
        for r in rows
        if incomplete(r)
        and not names_line_twice(r)
        # with one party named, a message from anyone may be to that party
        and not (len(party_ids) > 1 and r.accounts & forms and only_on_others(data, r, own))
    ]
    # a group message between the parties that a look-alike number is on too
    beside = [r for r in rows if party_ids and not incomplete(r) and involves_all(r, party_ids)]
    seen = {r.id for r in beside}
    on_forms = [r for r in rows if r.id not in seen and (not incomplete(r) or (r.accounts & forms))]
    unsure = forms - others
    known = [r for r in on_forms if r.accounts & others and not r.accounts & unsure]
    seen = {r.id for r in known}
    by_name = named_alike(data, unsure, own)
    named = [
        r
        for r in on_forms
        if r.id not in seen and (on := (r.accounts | set(r.same_line)) & unsure) and on <= by_name
    ]
    seen |= {r.id for r in named}
    spelled = [r for r in on_forms if r.id not in seen]
    ids = {k: ", ".join(r.id for r in v) for k, v in (("t", twice), ("l", lacking))}
    out = []
    if more:
        out.append(f"{len(more)} {what} {MAY_LEAVE_OUT}, so {so}: {', '.join(r.id for r in more)}")
    if lacking:
        out.append(f"{len(lacking)} {what} {lacks}, so {so}: {ids['l']}")
    if twice:
        out.append(
            f"{len(twice)} {what} may name one phone line twice, in two spellings, so who was on "
            f"them is not known and {so}: {ids['t']}"
        )
    if spelled:
        out.append(
            f"{len(spelled)} {what} name {names_on(data, spelled, unsure)}, which may write a "
            "party's phone number in a spelling the checks do not read as the same number, so "
            f"{so}: {', '.join(r.id for r in spelled)}"
        )
    out += _named_line(data, named, by_name, what, so)
    if beside:
        every = "the party" if len(party_ids) == 1 else "every party"
        out.append(
            f"{len(beside)} {what} name {every} the claim names, and also "
            f"{names_on(data, beside, forms)}, written so like a party's number that the checks "
            f"hold them open: {', '.join(r.id for r in beside)}"
        )
    return out + _others_line(data, known, others, what)


def parties(data: CaseData, p: AssumptionParams) -> list[Party]:
    """Each person is one party; all account ids and handles together are one more.

    A handle joins the party only if the data resolves it to exactly one account, on the one
    app named in channels if there is one. Otherwise the whole party is left without accounts,
    so the check comes out inconclusive rather than searching the wrong account.
    """
    out = [person_party(data, pid) for pid in p.person_ids]
    if p.account_ids or p.handles:
        party = account_party(data, p.account_ids)
        apps = [c for c in named_channels(p.channels) if c.strip().lower() != CALL_CHANNEL]
        app = apps[0] if len(apps) == 1 else None
        unresolved = False
        for h in p.handles:
            r = resolve_handle(data, h, app)
            party.notes += r.notes
            party.record_ids += r.record_ids
            party.also |= r.also
            if len(r.keys) == 1:
                party.keys |= r.keys
                party.unsure |= r.keys if r.also else set()
            else:
                unresolved = True
                party.notes.append(f'"{h}" does not resolve to exactly one account')
        party.also = {k: v for k, v in party.also.items() if k not in party.keys}
        if unresolved:
            party.keys.clear()
        party.label = "/".join((*p.account_ids, *p.handles))
        out.append(party)
    return out


def _on_thread(data: CaseData, thread_id: str) -> list[str]:
    """The accounts that wrote or got a message on a chat, but for copies inside other messages."""
    found = data.conn.execute(
        "SELECT sender_account_id FROM messages WHERE thread_id = ?"  # noqa: S608  (constant SQL; values are bound)
        " AND sender_account_id IS NOT NULL AND "
        + NOT_COPY.replace("m.", "")
        + " UNION SELECT r.account_id FROM message_recipients r"  # noqa: S608  (constant SQL; values are bound)
        " JOIN messages m ON m.id = r.message_id WHERE m.thread_id = ?"
        f" AND {NOT_COPY} ORDER BY 1",
        (thread_id, thread_id),
    )
    return [aid for (aid,) in found if aid in data.accounts]


def resolve_handle(data: CaseData, handle: str, app: str | None) -> Party:
    """Accounts a display name was seen on, or whose own identifier the handle is, and where. A
    handle is a name, not an identity: this reports every account it was seen on, and how."""
    out = Party(handle)
    ns_wanted = {namespace(app)} if app else None
    if app and app.strip().lower() in SERVICE_CHANNELS:
        # a phone message service ('imessage'): its accounts are on an app named for a
        # service or one holding several ("Native Messages") (CodeRabbit on #289)
        ns_wanted |= {namespace(a) for a in _MIXED_PHONE_APPS}

    shown: set[Key] = set()

    def take(acc: Account, how: str, rid: str) -> None:
        if acc.is_owner or (ns_wanted is not None and namespace(acc.app) not in ns_wanted):
            return
        # a Skype id as each store wrote it ("8:live:..." and "live:..."): read as one id, shown
        # as two spellings
        k = acc.key if acc.key[0] != "skype" else ("skype", acc.identifier.strip())
        if k not in shown:
            shown.add(k)
            out.notes.append(f'"{handle}" -> {fmt_key(k)} ({how})')
        out.keys.add(acc.key)
        out.record_ids.append(rid)

    for acc in data.accounts.values():
        if _same_text(acc.display_name, handle):
            take(acc, f"account name in {acc.source_id}", acc.id)
        elif bare_key(acc.app, handle) == bare_key(acc.app, acc.identifier) and not name_only(
            acc.key
        ):
            # "the Telegram accounts 'marcus_r' and ...": the handle is the account's own id
            take(acc, f"account identifier in {acc.source_id}", acc.id)
    # A thread titled with the handle: its non-owner participants carry that name.
    for tid, title in data.conn.execute(
        "SELECT id, title FROM threads WHERE title IS NOT NULL ORDER BY id"
    ):
        if not _same_text(title, handle):
            continue
        for aid in _on_thread(data, tid):
            take(data.accounts[aid], f"participant of thread {tid}, titled {title!r}", tid)
    # The sender text a report printed on each row, where the importer kept it.
    if data.has_sender_raw:
        for mid, aid, raw in data.conn.execute(
            "SELECT id, sender_account_id, sender_raw FROM messages"  # noqa: S608  (constant SQL; values are bound)
            " WHERE sender_raw IS NOT NULL AND sender_account_id IS NOT NULL AND "
            + NOT_COPY.replace("m.", "")
            + " ORDER BY id"
        ):
            acc = data.accounts.get(aid)
            if acc is not None and _ends_with_name(raw, handle):
                take(acc, f"sender shown as {raw!r}", mid)
    # A saved contact with that name. Contact lists do not say which app an entry is for, so
    # only phone numbers are taken, and only into the phone-number space.
    for cid, name, ident in data.conn.execute(
        "SELECT id, name, identifier FROM contacts ORDER BY id"
    ):
        if _same_text(name, handle) and ident.strip().startswith("+"):
            k = key("Phone", ident)
            if ns_wanted is None or k[0] in ns_wanted:
                if k not in out.keys:
                    out.notes.append(f'"{handle}" -> {fmt_key(k)} (saved contact {cid})')
                out.keys.add(k)
                out.record_ids.append(cid)
    if not out.keys:
        saved = [
            f"{cid} ({ident.strip() or 'no number or id'})"
            for cid, name, ident in data.conn.execute(
                "SELECT id, name, identifier FROM contacts ORDER BY id"
            )
            if _same_text(name, handle)
        ]
        out.notes.append(
            f'"{handle}" matched no account, thread or sender. Only the contact list has it: '
            f"{first_few(saved)}"
            if saved
            else f'"{handle}" matched no account, thread, sender or contact'
        )
    out.also = {
        k: (handle, how)
        for k, how in also_named(data, handle, out.keys).items()
        if ns_wanted is None or k[0] in ns_wanted
    }
    return out


def also_lines(party: Party) -> list[str]:
    """What to say of the other accounts a name may be on (`Party.also`), a line for each name."""
    given: dict[str, list[str]] = {}
    for k, (name, where) in sorted(party.also.items()):
        given.setdefault(name, []).append(f"{fmt_key(k)} ({where})")
    return [f'"{name}" -> also {first_few(on)}' for name, on in given.items()]


def also_apart(party: Party) -> list[set[Key]]:
    """The accounts the claim may mean in the place of those a name gave (`Party.unsure`), which it
    may be on too (`Party.also`): those known to be on one phone number together, with the party's
    other accounts. None on the party's own number, as a claim that means one of those means the
    party. One that may be on either of two numbers, as with no area code it can, stands alone."""
    written = {k: written_number(k[1]) for k in sorted(party.unsure | party.also.keys())}
    one = {k: {x for x, m in written.items() if x == k or n.is_one(m)} for k, n in written.items()}
    clear = {k for k, on in one.items() if all(on <= one[x] for x in on)}
    out: list[set[Key]] = []
    for k, on in one.items():
        keys = on & clear if k in clear else {k}
        if not keys & party.unsure and keys not in out:
            out.append(keys)
    return [keys | (party.keys - party.unsure) for keys in out]


def first_few(items: list[str], most: int = 3) -> str:
    more = len(items) - most
    return ", ".join(items[:most]) + (f" and {more} more" if more > 0 else "")


def name_form(name: str) -> str:
    """A name as two are compared to see whether they may be one: any letter case, curly quotes as
    straight ones and runs of spaces as one."""
    return fold_text(unicodedata.normalize("NFC", name)).strip().casefold()


def also_named(data: CaseData, name: str, taken: Collection[Key]) -> dict[Key, str]:
    """The accounts of the case a name may be on beside those `taken`, each with where the case
    gives it. A contact saved by the name gives every account that holds its number or id
    (`account_names.Holders`) and every one that may hold the number (`written_number`); and an
    account, or a chat with one other person, may show the name in other letters. Never a phone's
    own account."""
    out: dict[Key, str] = {}
    saved: list[tuple[str, str]] = []

    def put(ids: Iterable[str], how: str) -> None:
        for acc in (data.accounts[x] for x in ids if x in data.accounts):
            if not acc.is_owner and acc.key not in taken:
                out.setdefault(acc.key, how)

    for table, rid in keep(data, ("names_given",), lambda: _names_given(data)).get(
        name_form(name), ()
    ):
        if table == "accounts":
            put([rid], f"account name in {data.accounts[rid].source_id}")
        elif table == "threads":
            on = _on_thread(data, rid)
            if len({data.accounts[x].key for x in on if not data.accounts[x].is_owner}) == 1:
                put(on, f"participant of thread {rid}")
        else:
            saved += data.conn.execute("SELECT id, identifier FROM contacts WHERE id = ?", (rid,))
    if saved:
        holders = keep(data, ("holders",), lambda: _holders(data))
        numbers = keep(data, ("written numbers",), lambda: _written_numbers(data))
        for rid, ident in saved:
            put(holders.of(ident), f"saved contact {rid}")
        for rid, ident in saved:
            may = keep(data, ("may hold", ident), partial(_may_hold, numbers, ident))
            put(may, f"saved contact {rid}, whose number may be this one")
    return out


def _names_given(data: CaseData) -> dict[str, list[tuple[str, str]]]:
    """Every name the case gives an account, a chat or a saved contact (`name_form`), with the
    table and id of each row that gives it."""
    out: dict[str, list[tuple[str, str]]] = {}
    for table, column in (("accounts", "display_name"), ("threads", "title"), ("contacts", "name")):
        for rid, name in data.conn.execute(
            f"SELECT id, {column} FROM {table} WHERE {column} IS NOT NULL ORDER BY id"  # noqa: S608
        ):
            if form := name_form(name):
                out.setdefault(form, []).append((table, rid))
    return out


def _holders(data: CaseData) -> account_names.Holders[str]:
    out = account_names.Holders[str]()
    for acc in data.accounts.values():
        out.add(acc.id, acc.identifier, acc.app)
    return out


def bare_key(app: str, identifier: str) -> Key:
    """The key of an account's own id without the "@" some apps and documents write before it."""
    return key(app, identifier.strip().removeprefix("@"))


def _written_numbers(data: CaseData) -> dict[str, dict[str, WrittenNumber]]:
    """The accounts that may write a phone number, with the number, by each of its `parts`."""
    out: dict[str, dict[str, WrittenNumber]] = defaultdict(dict)
    for acc in data.accounts.values():
        number = written_number(acc.identifier)
        for part in number.parts:
            out[part][acc.id] = number
    return out


def _may_hold(numbers: dict[str, dict[str, WrittenNumber]], identifier: str) -> list[str]:
    """The accounts whose number may be the one a saved contact gives."""
    saved = written_number(identifier)
    near = {aid: n for part in saved.parts for aid, n in numbers.get(part, {}).items()}
    return sorted(aid for aid, n in near.items() if n.may_be(saved))


def _ends_with_name(raw: str, handle: str) -> bool:
    raw_n = unicodedata.normalize("NFC", raw.strip())
    h = unicodedata.normalize("NFC", handle.strip())
    return raw_n == h or raw_n.endswith(" " + h)


# ---------------------------------------------------------------- records


@dataclass(frozen=True)
class Row:
    """A message or call, reduced to what the checks compare."""

    id: str
    kind: str  # 'message' or 'call'
    source_id: str
    app: str
    sender: str | None  # account id (calls: the calling side)
    recipients: tuple[str, ...]
    ts_utc: datetime | None
    ts_raw: str | None
    text: str | None
    duration_s: int | None = None
    deleted: bool | None = None
    direction: str | None = None  # messages: as the phone recorded it, else None
    service: str | None = None  # messages: the service the source stated (MessageService)
    service_sure: bool = True  # False: the source's word for it may mean another service too
    # messages: True when the row's source stores a service for some message (schema 0.10.0)
    source_tells_services: bool = False
    call_kind: str | None = None  # calls: the kind the source stated (CallKind)
    # recipients set aside as maybe the sender's line in another spelling; a row with none
    # left names one line twice and holds all its accounts here, read as no side (`_sides`)
    same_line: tuple[str, ...] = ()
    no_words: bool = False  # messages: no words and no attachment stored (`CaseData.no_words`)
    more_receivers: bool = False  # messages: the source may leave out some of its receivers
    side_sure: bool = True  # calls: False when the direction stored does not bear the sides out

    @property
    def accounts(self) -> set[str]:
        return {a for a in (self.sender, *self.recipients) if a}


def _ts(value: str | None) -> datetime | None:
    if not value:
        return None
    t = datetime.fromisoformat(value.replace("Z", "+00:00"))
    return t if t.tzinfo else t.replace(tzinfo=UTC)


# A forwarded or quoted copy imported from inside another message (core/ingest/forwarded.py,
# embedded_copy) is left out of every check's inputs: its words fail closed anyway, and counting
# it beside the message that carried it, or beside its own standalone record, would count twice.
NOT_COPY = f"m.locator NOT LIKE '{forwarded_records.COPY_LIKE}'"

_MSG_SQL = (
    "SELECT m.id, m.source_id, t.app, m.sender_account_id, m.ts_utc, m.ts_raw, m.body,"
    " m.deleted_flag, (SELECT json_group_array(r.account_id) FROM message_recipients r"
    " WHERE r.message_id = m.id), m.direction"
    " FROM messages m JOIN threads t ON t.id = m.thread_id"
)


# the prefix a number starts with, as `_NUMBER_HEAD_RE` reads it, Australia's "0011" too
_PREFIX_RE = re.compile(r"\s*(?:tel:|sip:)?\s*(\+|0011|011|00)?", re.IGNORECASE)


def _whole_group_numbers(acc: Account) -> set[str]:
    """Every run of whole digit groups that makes exactly ten digits, so that an extension in
    its own group leaves the number before it readable ("+44 7700 900300 2" writes
    "7700900300"). After an international prefix the first group holds the country code, alone
    or with what follows it ("+447700 900300"), so it joins no later group, but may be the whole
    number ("+6591234567 (2)"); and no run starts with "0", a trunk digit that is no part of the
    number. With no prefix a run may start with "0" when one digit at most follows it
    ("06 12 34 56 78 2"), since a national number of more than ten digits goes on
    ("0151 23 45 67 89"), and after Italy's code, whose numbers keep their "0" abroad.

    A run of whole groups from the number's start, eleven to fifteen digits with three at most
    after it, gives its last ten too: a national number may be longer than ten digits or carry a
    trunk "0" ("07700 900300 2", "+49 151 23456700 2"; Claude duet on de4dc111). Four digits
    more may be the number's own: "+20513493-044-9538" and "+20513493-044-9838" are two lines.
    The start is the first group after the country code's, and the country code's own group when
    more shares it ("+447700900300 2").

    A run that ended inside a group would join neighbours: "447700900100"
    and "447700900101" share "4477009001" (validation overseer on the duet's prompt for
    8810dd9a)."""
    shown = _visible(acc.identifier).split("@")[0]
    m = _PREFIX_RE.match(shown)
    prefixed = m is not None and m.group(1) is not None
    groups = [_ascii_digits(g) for g in _DIGIT_GROUP_RE.findall(shown[m.end() if m else 0 :])]
    out: set[str] = set()
    first = 1 if prefixed else 0
    starts = [first, 0] if prefixed and groups and len(groups[0]) > _LONGEST_CODE else [first]
    for i in starts:
        for j in range(i + 1, len(groups) + 1):
            run = "".join(groups[i:j])
            more = len("".join(groups[j:]))
            if _NATIONAL_DIGITS < len(run) <= _LONGEST_NUMBER and more <= _EXTENSION:
                out.add(run[-_NATIONAL_DIGITS:])
    italy = prefixed and groups[:1] == ["39"]
    for i in range(len(groups)):
        for j in range(i + 1, 2 if prefixed and i == 0 else len(groups) + 1):
            run = "".join(groups[i:j])
            trunk = run[:1] == "0" and (prefixed or len("".join(groups[j:])) > 1)
            trunk = trunk and not (italy and i == 1)
            if len(run) == _NATIONAL_DIGITS and not trunk:
                out.add(run)
    return out


def _line_numbers(data: CaseData, acc: Account) -> frozenset[str]:
    """The ten-digit numbers an account may write as its own line, read by digit runs
    (`_party_numbers`) and by whole digit groups (`_whole_group_numbers`); built once per
    account per CaseData. A number with another country's code than 1
    (`_international_digits`) gives only its last ten digits and its group runs: a run that
    starts inside the country code is no line, and two neighbours ("+447700900100",
    "+447700900101") share one (Claude duet on eddd24f). "+449195550101" still gives
    "9195550101", and "+447700900100" and "07700900100" share "7700900100"."""
    cache = data.__dict__.setdefault("_line_numbers", {})
    if acc.id not in cache:
        cache[acc.id] = frozenset(_party_numbers(acc)[1] | _whole_group_numbers(acc))
    return cache[acc.id]


def may_be_one_account(data: CaseData, a: Key, b: Key) -> str | None:
    """Why two keys may be one account although the records write them apart, or None: a name with
    no identifier, one spelling in two letter cases, one phone line written two ways, or a number
    and an address on a phone's own messages, which one user can hold together."""
    if name_only(a) or name_only(b):
        return "the export shows at least one of them by name only, with no identifier"
    if a[0] != b[0]:
        return None
    if a[1].casefold().removeprefix("@") == b[1].casefold().removeprefix("@"):
        return "they differ only in capital letters or an @ sign"
    if a[0] == "tel" and ("@" in a[1]) != ("@" in b[1]):
        return "one is a phone number and the other an address, which one user can hold together"
    if data.account_ids({b}) & other_forms(data, {a}) or data.account_ids({a}) & other_forms(
        data, {b}
    ):
        return "they may be one phone number written two ways"
    # a saved contact's number need not be on any account
    (x, x10, x7), (y, y10, y7) = (
        _party_numbers(Account(k[1], "", None, k[0], k[1], None)) for k in (a, b)
    )
    if x10 & y10 or (not (x10 and y10) and x7 & y7):
        return "they may be one phone number written two ways"
    if a[0] == "tel" and "@" in a[1]:
        return "they are two addresses, which one user can hold together"
    one, other = _id_kind(a), _id_kind(b)
    if one == other == _USERNAME and not _in_one_source(data, a, b):
        return (
            "no one file holds both, and an account whose user changed its name can be under the "
            "old one in one file and the new one in another"
        )
    if a[0] != "tel" and one != other:
        return f"one is {one} and the other {other}, and one account can have both"
    return None


def _in_one_source(data: CaseData, a: Key, b: Key) -> bool:
    """Whether one extraction holds both accounts. It keeps an account under the name it had then,
    so two names side by side in it are two accounts."""
    on = [{x.source_id for x in data.accounts.values() if x.key == k} for k in (a, b)]
    return bool(on[0] & on[1])


# The apps whose accounts are phone numbers, written with or without the "+".
_NUMBER_IDS = frozenset({"whatsapp", "whatsapp business", "whatsappbusiness", "signal", "viber"})
_USERNAME = "a username"
_UUID_RE = re.compile(r"[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}", re.IGNORECASE)


def _id_kind(k: Key) -> str:
    """What kind of id an app's account is written by. An app can keep one account under several
    (Telegram's username, phone number and id number)."""
    ident, _, host = k[1].removeprefix("@").partition("@")
    digits = re.sub(r"[\s().\-]", "", ident)
    if host == "lid" or _UUID_RE.fullmatch(ident):
        return "an id the app made"
    if host and host not in ("s.whatsapp.net", "c.us"):
        return "an address"
    if digits.removeprefix("+").isdigit():
        phone = digits.startswith("+") or host or k[0] in _NUMBER_IDS
        # Telegram's id numbers are shorter than a phone number with its country code
        phone = phone or (k[0] == "telegram" and len(digits) >= _NATIONAL_DIGITS + 1)
        return "a phone number" if phone and len(digits) >= _LOCAL_DIGITS else "an id number"
    if k[1].startswith("live:.cid."):
        return "an id the app made"  # Skype's, beside a name such as "live:marcus.reyes"
    if re.search(r"#\d{4}$", k[1]):
        return "a username with a number after it"  # Discord's older form
    return _USERNAME


def may_be_same_line(data: CaseData, a: Account, b: Account) -> bool:
    """True when two accounts on different keys may be one phone line written two ways, and no
    confirmed fact ties them to different people: they share a ten-digit number, read by
    digit runs both ways as the hold reads them (`_party_numbers`: "+19195550101",
    "9195550101", "tel:+19195550101", "+19195550101;ext=4", "9195550101p4", "+449195550101",
    a WhatsApp id built on it). The checks never read them as one; this only reads the row as
    naming one line (`_sides`, the caller check's own-side read). Ten-digit runs only: a
    seven-digit run also sits inside other numbers, so matching on it makes wrong FAILs
    (validation overseer ruling on a24ab57); a seven-digit spelling of a line is the named
    limit. The one place two accounts' numbers are compared for a line (tests/checks/
    test_number_forms.py checks the source)."""
    if a.key == b.key or not _line_numbers(data, a) & _line_numbers(data, b):
        return False
    ties = _ties(data)
    mine, theirs = ties.get(a.key), ties.get(b.key)
    return not (mine and theirs and not mine & theirs)


def _sides(
    data: CaseData, sender: str | None, recipients: list[str]
) -> tuple[str | None, tuple[str, ...], tuple[str, ...]]:
    """The sender and recipients a check may read on a message or a call, and the recipients
    set aside as maybe the sender's line (`same_line`). A recipient that may be the sender's
    line in another spelling (`may_be_same_line`) is set aside: the import may have written
    the lost side as a copy of the sender (a UFDR import stored an incoming SMS with its
    sender, written without "+1", as the recipient: import check 2026-12-16, F1), or a group
    list holds the sender's own line spelled another way. The sender and the other recipients
    stay, as on main (validation overseer on 43fa6ee, Claude duet on 60b09be finding 2).
    With no recipient left the row names one line twice and who was on it is not known (a
    call between a line and another spelling of it: Claude duet review on 8262f6d). Such a row
    reads with no side at all, so no one-party path claims it for the phone's owner (validation
    overseer on 60b09be) and it is `incomplete`: absence and count hold it open, the caller
    check holds it, and the call-length time check and its untied-number guard read its
    accounts from `same_line` (Claude duet on 43fa6ee). Its accounts stay on the row in
    `same_line`, where `other_form_rows` still finds them. A recipient a confirmed fact ties to
    a different person is another line, and a recipient on the sender's own key (a note to
    self) is left as written, as on main."""
    sent = data.accounts.get(sender or "")
    if sent is None:
        return sender, tuple(recipients), ()
    same = [
        r
        for r in recipients
        if (acc := data.accounts.get(r)) is not None and may_be_same_line(data, sent, acc)
    ]
    if not same:
        return sender, tuple(recipients), ()
    kept = tuple(r for r in recipients if r not in same)
    if not kept:
        return None, (), (sent.id, *recipients)
    return sender, kept, tuple(same)


def _message_row(r: tuple, data: CaseData) -> Row:
    mid, sid, app, sender, ts, raw, body, deleted, recips, direction = r
    sender, recipients, same_line = _sides(data, sender, json.loads(recips or "[]"))
    return Row(
        id=mid,
        kind="message",
        source_id=sid,
        app=app,
        sender=sender,
        recipients=recipients,
        same_line=same_line,
        ts_utc=data.time(sid, ts),
        ts_raw=raw,
        text=body,
        deleted=None if deleted is None else bool(deleted),
        direction=direction,
        service=data.services.get(mid),
        service_sure=mid not in data.services_unsure,
        source_tells_services=sid in data.service_sources,
        no_words=mid in data.no_words,
        more_receivers=mid in data.more_receivers,
    )


def messages_for_accounts(data: CaseData, account_ids: set[str]) -> list[Row]:
    """Every message an account in the set sent or received, across all sources."""
    if not account_ids:
        return []
    return keep_rows(
        data,
        ("messages_for_accounts", frozenset(account_ids)),
        lambda: _messages_for_accounts(data, account_ids),
    )


def _messages_for_accounts(data: CaseData, account_ids: set[str]) -> list[Row]:
    ids = json.dumps(sorted(account_ids))
    rows = data.conn.execute(
        _MSG_SQL  # noqa: S608  (constant SQL; values are bound)
        + " WHERE (m.sender_account_id IN (SELECT value FROM json_each(?))"  # noqa: S608  (constant SQL; values are bound)
        " OR m.id IN (SELECT r.message_id FROM message_recipients r"
        "  WHERE r.account_id IN (SELECT value FROM json_each(?))))"
        f" AND {NOT_COPY} ORDER BY m.id",
        (ids, ids),
    )
    return [_message_row(r, data) for r in rows]


def messages_by_id(data: CaseData, message_ids: Iterable[str]) -> list[Row]:
    """These messages as the checks read them, in id order. Embedded copies stay out, as in
    messages_for_accounts."""
    wanted = frozenset(message_ids)
    return keep_rows(data, ("messages_by_id", wanted), lambda: _messages_by_id(data, wanted))


def _messages_by_id(data: CaseData, message_ids: Iterable[str]) -> list[Row]:
    rows = data.conn.execute(
        _MSG_SQL  # noqa: S608  (constant SQL; values are bound)
        + " WHERE m.id IN (SELECT value FROM json_each(?))"  # noqa: S608  (constant SQL; values are bound)
        f" AND {NOT_COPY} ORDER BY m.id",
        (json.dumps(sorted(set(message_ids))),),
    )
    return [_message_row(r, data) for r in rows]


def incomplete(row: Row) -> bool:
    """True when the row records no sender or no receiver: it may be contact between any two
    parties, so a check never treats it as no contact (LEAPP names the other side of a phone's
    message or call but often not the phone's own line, and a chat app's rows name a sender
    only)."""
    return row.sender is None or not row.recipients


def may_be_between(row: Row, a: set[str], b: set[str]) -> bool:
    """True when a row that names no sender or no receiver (`incomplete`) may still be a
    message or call between a side in `a` and one in `b`: its known sender is on one side, or
    it has none and its known receivers, if any, include a side or may not be all of them."""
    if row.sender is not None:
        return row.sender in a or row.sender in b
    recips = set(row.recipients)
    return not recips or row.more_receivers or bool(recips & (a | b))


def may_name_more(row: Row, party_accounts: list[set[str]]) -> bool:
    """True when a message that does not name every party may still be one between them: its
    source writes one receiver and may leave out others (ALEAPP's sent MMS), and its sender is
    one of the parties."""
    if not row.more_receivers or row.sender is None or involves_all(row, party_accounts):
        return False
    return any(row.sender in ids for ids in party_accounts)


NO_WORDS = "no words and no attachment stored"
MAY_LEAVE_OUT = "are sent MMS whose source writes one receiver and may leave out others"


def read_apps_for(data: CaseData, source_id: str, channels: Iterable[str]) -> set[str]:
    """The apps (lowercase) whose full read a source needs for these channels: each app as
    named, and for a phone message service ('imessage', SERVICE_CHANNELS) every app among the
    source's threads whose name reads like a phone's own messages ("Native Messages", "SMS",
    "Google Messages", "unknown"), any of which may hold a message of that service. A service on
    a source with no such app needs none: the source then holds no record of it, which the
    checks report on their own."""
    out: set[str] = set()
    for c in channels:
        name = c.strip().lower()
        if name not in SERVICE_CHANNELS:
            out.add(name)
            continue
        out |= {
            str(app).strip().lower()
            for (app,) in data.conn.execute(
                "SELECT DISTINCT t.app FROM threads t JOIN messages m ON m.thread_id = t.id"
                " WHERE m.source_id = ? AND t.app IS NOT NULL",
                (source_id,),
            )
            # an app whose name reads like a phone's own messages (`phone_like_app`, Grok on #289)
            if phone_like_app(str(app)) and not never_phone_service_app(str(app))
        }
    return out


def apps_not_read(data: CaseData, source_id: str, apps: set[str]) -> str | None:
    """Why the source cannot hold every record on the named apps (lowercase; every app when
    empty), when it read only some apps in full (APPS_READ_KEY); None when it can."""
    read = data.apps_read.get(source_id)
    if read is None:
        return None
    if not apps:
        return (
            f"{source_id} holds the records of only some apps ({', '.join(sorted(read)) or 'none'}"
            "), so records on any other app were not counted"
        )
    missing = sorted(apps - read)
    if missing:
        return (
            f"{source_id} did not read every {', '.join(missing)} record (only some apps' "
            "records were imported from it), so some may not have been counted"
        )
    return None


def incomplete_beside(
    data: CaseData, account_ids: set[str], *, also: Iterable[str] = ()
) -> list[Row]:
    """Every message with no sender or no receiver in a chat that holds a message an account in
    the set sent or received: a phone's own message in that chat often names neither side. Also
    every message in a chat where no message names any side (such as an iOS chat whose rows do
    not say who sent them): nothing places it, so it may be between anyone (CodeRabbit on #264).
    And the messages in `also` (`naming_both`), and a sent MMS that may leave out receivers and
    names no sender, whatever their chat holds."""
    if not account_ids:
        return []
    also = frozenset(also) | data.more_receivers
    return keep_rows(
        data,
        ("incomplete_beside", frozenset(account_ids), also),
        lambda: _incomplete_beside(data, account_ids, also),
    )


def _incomplete_beside(data: CaseData, account_ids: set[str], also: Collection[str]) -> list[Row]:
    ids = json.dumps(sorted(account_ids))
    rows = data.conn.execute(
        _MSG_SQL  # noqa: S608  (constant SQL; values are bound)
        + " WHERE ((m.thread_id IN"  # noqa: S608  (constant SQL; values are bound)
        " (SELECT x.thread_id FROM messages x"
        "  WHERE x.sender_account_id IN (SELECT value FROM json_each(?))"
        "  OR x.id IN (SELECT r.message_id FROM message_recipients r"
        "   WHERE r.account_id IN (SELECT value FROM json_each(?))))"
        " AND (m.sender_account_id IS NULL"
        "  OR NOT EXISTS (SELECT 1 FROM message_recipients r WHERE r.message_id = m.id)))"
        " OR NOT EXISTS (SELECT 1 FROM messages x WHERE x.thread_id = m.thread_id"
        "  AND (x.sender_account_id IS NOT NULL"
        "   OR EXISTS (SELECT 1 FROM message_recipients r WHERE r.message_id = x.id)))"
        " OR m.id IN (SELECT value FROM json_each(?)))"
        f" AND {NOT_COPY} ORDER BY m.id",
        (ids, ids, json.dumps(sorted(also))),
    )
    return [_message_row(r, data) for r in rows]


# A claim types I'm where the phone stored I’m, and one space where the export kept two. The
# checks' text match reads curly quotes as straight ones and any run of spaces as one space;
# every other character must match exactly, and a match that cuts a number or a word of the
# record short is none ("meet me at 5" in "meet me at 5:30"). Quote verification
# (core/audit/quotes.py) stays exact: this fold is only for finding the record a claim quotes.
# An emoji's style mark (U+FE0F), which one phone stores and another leaves out, is left out.
# A backtick and an acute accent are other characters, though the exhibits' search reads them alike.
_ONE_MARK = {k: v for k, v in QUOTE_MARKS.items() if k not in "`\u00b4"}
_TYPOGRAPHIC = str.maketrans({**_ONE_MARK, "\ufe0e": None, "\ufe0f": None})
_SPACES = re.compile(r"\s+")
_FOLDED_AWAY = re.compile(rf"[\s'\"{re.escape(''.join(_ONE_MARK))}\ufe0e\ufe0f]+")
TEXT_MATCH = (
    "verbatim, with curly quotes read as straight and runs of spaces as one, "
    "and cutting no number or word short"
)


def text_match(quote: str) -> str:
    """How the checks match a quote, to print."""
    if any(_is_emoji(ch) or ch in "\ufe0e\ufe0f" for ch in quote):
        spaces = "" if _has_words(quote) else ", with or without spaces between"
        return f"{TEXT_MATCH}, and an emoji in either style as the same{spaces}"
    return TEXT_MATCH


def fold_text(text: str) -> str:
    """The text as the checks match it: curly quotes straight, each run of spaces one space."""
    return _SPACES.sub(" ", text.translate(_TYPOGRAPHIC))


def _fold_places(body: str) -> list[int]:
    """Where each character of fold_text(body) stands in the body. A character the fold drops ends
    no run of spaces."""
    at: list[int] = []
    space = False
    for i, ch in enumerate(body):
        if not ch.translate(_TYPOGRAPHIC):
            continue
        run, space = space, ch.isspace()
        if not (run and space):
            at.append(i)
    return at


def _find_folded(want: str, body: str, folded: str) -> Iterator[tuple[int, int]]:
    """Every place the folded quote sits in the folded body (find_quotes), cutting nothing short
    of the body as stored."""

    at: list[int] = []

    def cuts(start: int, end: int) -> bool:
        if not at:
            at.extend(_fold_places(body))
        return cuts_short(body, at[start], at[end - 1] + 1)

    return find_quotes(want, folded, cuts)


# Where a quote may begin and end inside a longer message: at the end of a sentence or a clause
# (". ", "! ", "? ", an ellipsis, a comma, a semicolon, a colon, a dash), a line break, or an
# emoji. Anywhere else, inside a clause, the words left out may change what the quoted ones say
# ("dont text me about it" quoted as "text me about it"), so a check never passes or fails on
# such a match. A clause cut at a comma is taken: affidavits quote them ('he was "driving
# tonight"' from "driving tonight, back late"), and a negation sits inside its clause.
_SENTENCE_ENDS = ".!?\u2026,;:\u2013\u2014"  # and a hyphen with a space after it, as a dash
_FULL_STOPS = ".!?\u2026"
_MARKS = "\"'()[]{}\u00ab\u00bb"
_JOINERS = "\ufe0f\u200d"
# A clause mark starts a quote only when the clause before it does not govern what follows: a
# denial or a report ("never say: bring the cash", "I didnt tell him, bring the cash", "he said,
# bring the cash") puts the quoted words in another mouth or denies them (Greptile on #257). The
# cue is read in the last three words before the mark, apostrophes optional, so a whole clause
# that only holds a denial ("dont text me about it, use telegram") still starts one.
_GOVERNING_RE = re.compile(
    r"\b(?:not|never|no|nobody|nothing|neither|nor|without|stop|quit|deny|denied|denies"
    r"|(?:do|does|did|is|was|are|were|wo|ca|could|should|would|must|have|has|had)n'?t|cannot"
    r"|dont|wont|cant|say|says|said|saying|tell|tells|told|telling|ask|asks|asked|asking"
    r"|write|writes|wrote|writing|text|texts|texted|texting|quote|quotes|quoted|like|goes"
    r"|went|reply|replied|replies|answer|answered|claim|claimed|claims|supposedly|allegedly)\b",
    re.IGNORECASE,
)


def _is_emoji(ch: str) -> bool:
    return unicodedata.category(ch) in {"So", "Sk"} or ord(ch) >= 0x1F000


def _starts_sentence(head: str) -> bool:
    """True when the folded text before a quote ends where a sentence or clause may begin."""
    stripped = head.rstrip()
    if "\n" in head[len(stripped) :] or "\r" in head[len(stripped) :]:
        return True
    core = stripped.rstrip(_MARKS + _JOINERS)
    if not core:
        return True  # the message's start, or only opening marks before the quote
    if core[-1] in _FULL_STOPS or _is_emoji(core[-1]):
        return True
    dash = core == "-" or core.endswith((" -", " --"))  # a dash, not the hyphen of "re-send"
    if not dash and core[-1] not in _SENTENCE_ENDS:
        return False
    clause = re.split(r"[.!?\u2026\n\r]", core)[-1].rstrip(_SENTENCE_ENDS + "- " + _MARKS)
    return not _GOVERNING_RE.search(" ".join(clause.split()[-3:]))


def _ends_sentence(quote: str, tail: str) -> bool:
    """True when the folded quote, followed by this folded text, ends where a sentence or clause
    may."""
    last = quote.rstrip(_MARKS + _JOINERS)[-1:]
    if last and (last in _SENTENCE_ENDS or _is_emoji(last)):
        return True
    stripped = tail.lstrip()
    if "\n" in tail[: len(tail) - len(stripped)] or "\r" in tail[: len(tail) - len(stripped)]:
        return True
    rest = stripped.lstrip(_MARKS)
    if rest == "-" or rest.startswith(("- ", "-- ")):
        return True  # a dash
    first = rest[:1]
    return not first or first in _SENTENCE_ENDS or _is_emoji(first)


def _has_words(quote: str) -> bool:
    return any(ch.isalnum() for ch in quote)


def _signs(text: str) -> str:
    """Text as a quote of emoji alone is matched: folded, and without the spaces between them."""
    return fold_text(text).replace(" ", "")


def holds_quote(quote: str, body: str) -> bool:
    """Whether the body contains the quote word-aligned, verbatim but for the fold (fold_text), with
    no number or word of the body cut short (cuts_short). A
    record that writes two texts is stored with both, a bar between them (TEXTS_APART): the quote
    must sit in one of them."""
    if not _has_words(quote):  # emoji alone cut no number and no word
        want = _signs(quote)
        return any(find_quote(want, _signs(t)) is not None for t in body.split(TEXTS_APART))
    want = fold_text(quote)
    return any(
        next(_find_folded(want, t, fold_text(t)), None) is not None for t in body.split(TEXTS_APART)
    )


def two_texts(row: Row) -> str | None:
    """Why a message's words settle nothing, when its record writes two different texts
    (TEXTS_APART): which of them it said is not known, so no check on quoted words passes or fails
    on it. None for a record with one text."""
    if TEXTS_APART not in (row.text or ""):
        return None
    return f"{row.id} holds two different texts, so what it said is open; it reads {row.text!r}"


def not_shown_as_sent(row: Row) -> str:
    """Why a message's time settles nothing, when its source does not show it as sent."""
    return f"{row.id} is not shown as sent by its source, so its time is not used"


def sentence_aligned(quote: str, body: str) -> bool:
    """True when some place the quote sits in the body (folded, word-aligned) begins and ends
    where a sentence or clause may: the whole message always does ("ok see you at 5"), as do
    "Let's make this quick" in "I am. Let's make this quick. I'll send you a picture." and
    "got the money" in "got the money, come get it". A quote that stops before more words with
    no mark between ("ok see you at 5" in "ok see you at 5 bring the stuff"), or starts inside
    a clause ("text me about it" in "dont text me about it"), does not: code cannot tell whether
    the words left out change what the quoted ones say. Of two texts (holds_quote), one."""
    return any(_aligned_in(quote, t) for t in body.split(TEXTS_APART))


def only_inside(quote: str) -> str:
    """How a message that fails `sentence_aligned` holds the quote, to print."""
    if _has_words(quote):
        return "holds the words only inside a longer sentence"
    return "holds the quoted emoji beside something else"


def _aligned_in(quote: str, body: str) -> bool:
    if not _has_words(quote):
        # an emoji sent alone is another message than one before or after other words
        return _signs(quote) == _signs(body)
    want, text = fold_text(quote).strip(), fold_text(body)
    # The same fold with each run of spaces that holds a line break kept as one line break: one
    # character for each run either way, so a match in one sits at the same place in the other.
    breaks = _SPACES.sub(
        lambda m: "\n" if "\n" in m.group(0) or "\r" in m.group(0) else " ",
        body.translate(_TYPOGRAPHIC),
    )
    return any(
        _starts_sentence(breaks[:start]) and _ends_sentence(want, breaks[end:])
        for start, end in _find_folded(want, body, text)
    )


def none_found(quoted: str | None) -> str:
    """What a check that found no message with the words says first: that there is none, or that
    a quote of punctuation alone ("?") was never looked for."""
    if searchable(fold_text(quoted or "")):
        return "None found"
    return "Not searched: the quoted text has no letter, digit or emoji to look for"


def messages_with_text(data: CaseData, text: str) -> list[Row]:
    """Messages whose original body contains the text word-aligned, verbatim but for the fold
    (fold_text). Embedded copies stay in: a copy carrying the words makes a quote-picked check
    rest on a forwarded record, so it comes out inconclusive and names the copy, never a
    changed holds or fails."""
    return keep_rows(data, ("messages_with_text", text), lambda: _messages_with_text(data, text))


def _messages_with_text(data: CaseData, text: str) -> list[Row]:
    # The longest piece the fold never changes narrows the scan; it sits in every match as is.
    piece = max(_FOLDED_AWAY.split(text), key=len, default="")
    if not _has_words(text):
        piece = piece[:1]  # a record may write spaces between the emoji
    if piece:
        rows = data.conn.execute(_MSG_SQL + " WHERE instr(m.body, ?) > 0 ORDER BY m.id", (piece,))
    else:
        rows = data.conn.execute(_MSG_SQL + " ORDER BY m.id")
    return [
        row for row in (_message_row(r, data) for r in rows) if holds_quote(text, row.text or "")
    ]


def _side_borne_out(way: str, frm: str | None, to: str | None, own: set[str]) -> bool:
    """Whether the direction stored for a call agrees with the sides stored for it, `own` being
    the phone's own accounts: the phone calls on an outgoing call and is called on an incoming
    or missed one. A side the source left blank is the phone's. A call of unknown direction, or
    one marked incoming but stored as from the phone's own account, does not say who placed it,
    as in the caller check."""
    if way == "outgoing":
        return frm is None or frm in own or (to is not None and to not in own)
    if way in ("incoming", "missed"):
        return frm is not None and frm not in own
    return False


def calls_for_accounts(data: CaseData, account_ids: set[str]) -> list[Row]:
    if not account_ids:
        return []
    return keep_rows(
        data,
        ("calls_for_accounts", frozenset(account_ids)),
        lambda: _calls_for_accounts(data, account_ids),
    )


def _calls_for_accounts(data: CaseData, account_ids: set[str]) -> list[Row]:
    ids = json.dumps(sorted(account_ids))
    rows = data.conn.execute(
        "SELECT id, source_id, app, from_account_id, to_account_id, ts_utc, ts_raw, duration_s,"
        " deleted_flag, device_id, direction FROM calls"
        " WHERE from_account_id IN (SELECT value FROM json_each(?))"
        " OR to_account_id IN (SELECT value FROM json_each(?)) ORDER BY id",
        (ids, ids),
    )
    own: dict[str, set[str]] = defaultdict(set)
    for acct in data.accounts.values():
        if acct.device_id:
            own[acct.device_id].add(acct.id)
    return [
        Row(
            id=cid,
            kind="call",
            source_id=sid,
            app=app,
            # a call that may name one line twice reads with no side (`_sides`)
            sender=sides[0],
            recipients=sides[1],
            same_line=sides[2],
            ts_utc=data.time(sid, ts),
            ts_raw=raw,
            text=None,
            duration_s=dur,
            deleted=None if deleted is None else bool(deleted),
            call_kind=data.call_kinds.get(cid),
            side_sure=_side_borne_out(way, frm, to, own[dev]),
        )
        for cid, sid, app, frm, to, ts, raw, dur, deleted, dev, way in rows
        for sides in [_sides(data, frm, [to] if to else [])]
    ]


SIDELESS_SHOWN = 10  # calls naming neither side that a finding names and cites


def calls_with_no_side(
    data: CaseData,
    source_ids: Iterable[str],
    device_ids: Iterable[str] = (),
    pids: Iterable[str | None] = (),
    *,
    also: Iterable[str] = (),
) -> list[Row]:
    """Every call in the sources that names neither side: no account is stored on either side
    of the row, though the source row may state a number (an Android voicemail row in a LEAPP
    export). It may be a call between any two parties. Only on the devices
    named, if any; and when every party is a person (`pids` holds no None), not on a phone
    whose one confirmed device_owner is none of them and none of whose own accounts a
    confirmed link ties to one of them (a shared or borrowed phone; Claude review on #308), but
    for the calls in `also`, whose record names a party of each side (`naming_both`)."""
    args = (tuple(source_ids), tuple(device_ids), tuple(pids), frozenset(also))
    return keep_rows(data, ("calls_with_no_side", *args), lambda: _calls_with_no_side(data, *args))


def _calls_with_no_side(
    data: CaseData,
    source_ids: Iterable[str],
    device_ids: Iterable[str],
    pids: Iterable[str | None],
    both: Collection[str],
) -> list[Row]:
    ids = json.dumps(sorted(set(source_ids)))
    wanted = set(device_ids)
    people = list(pids)
    owners: dict[str, set[str]] = {}
    for _stip, device_id, person_id, status in data.stipulations:
        if status == "confirmed":
            owners.setdefault(device_id, set()).add(person_id)

    def elsewhere(device_id: str | None) -> bool:
        mine = owners.get(device_id or "", set())
        if not (bool(people) and None not in people and len(mine) == 1 and not mine & set(people)):
            return False
        own = {a.id for a in data.accounts.values() if a.device_id == device_id}
        return not any(acc in own and pid in people for _, acc, pid in data.links)

    rows = [
        (cid, sid, app, ts, raw, dur, deleted)
        for cid, sid, dev, app, ts, raw, dur, deleted in data.conn.execute(
            "SELECT id, source_id, device_id, app, ts_utc, ts_raw, duration_s, deleted_flag"
            " FROM calls WHERE from_account_id IS NULL AND to_account_id IS NULL"
            " AND source_id IN (SELECT value FROM json_each(?)) ORDER BY id",
            (ids,),
        )
        if (not wanted or dev in wanted) and (cid in both or not elsewhere(dev))
    ]
    return [
        Row(
            id=cid,
            kind="call",
            source_id=sid,
            app=app,
            sender=None,
            recipients=(),
            ts_utc=data.time(sid, ts),
            ts_raw=raw,
            text=None,
            duration_s=dur,
            deleted=None if deleted is None else bool(deleted),
        )
        for cid, sid, app, ts, raw, dur, deleted in rows
    ]


def phone_side(data: CaseData, device_id: str | None, pids: list[str | None]) -> int | None:
    """Which side (0 or 1) is the phone's owner by the one confirmed device_owner stipulation
    on the device; None when the device has no one confirmed owner, or it is not exactly one
    of the two sides. `pids` holds each side's person id, None for the accounts' side."""
    if device_id is None:
        return None
    owners = {
        pid
        for _, did, pid, status in data.stipulations
        if did == device_id and status == "confirmed"
    }
    if len(owners) != 1:
        return None
    at = [i for i, pid in enumerate(pids) if pid is not None and pid in owners]
    return at[0] if len(at) == 1 else None


def call_devices(data: CaseData, call_ids: list[str]) -> dict[str, str | None]:
    """The device each call row is on."""
    ids = json.dumps(sorted(set(call_ids)))
    return dict(
        data.conn.execute(
            "SELECT id, device_id FROM calls WHERE id IN (SELECT value FROM json_each(?))", (ids,)
        )
    )


def owners_calls(
    data: CaseData, p: AssumptionParams, rows: list[Row], party_ids: list[set[str]]
) -> set[str]:
    """Calls between two parties, one of them the phone's owner, on rows that leave the
    phone's own side blank: the row is on a phone whose one confirmed device_owner stipulation
    makes one party its owner, and its one named side is an account of the other party only."""
    pids: list[str | None] = [*p.person_ids, *([None] if p.account_ids or p.handles else [])]
    if len(pids) != 2 or not all(party_ids):
        # a side with no accounts in the data is never given a row, as in the caller check
        # (Claude review on #273)
        return set()
    blank = [r for r in rows if r.kind == "call" and (r.sender is None) != (not r.recipients)]
    devices = call_devices(data, [r.id for r in blank])
    out: set[str] = set()
    for r in blank:
        owner_at = phone_side(data, devices.get(r.id), pids)
        if owner_at is None:
            continue
        named = r.accounts
        other = party_ids[1 - owner_at]
        if len(named) == 1 and named <= other and not named & party_ids[owner_at]:
            out.add(r.id)
    return out


def owners_messages(
    data: CaseData, p: AssumptionParams, rows: list[Row], party_ids: list[set[str]]
) -> set[str]:
    """Messages between two parties, one of them the phone's owner, on rows that store no
    receiver: an incoming message on a phone's own extraction was received there, so the phone's
    owner is one of its receivers when the phone's one confirmed device_owner stipulation makes
    one party its owner and the row's sender is an account of the other party only (LEAPP never
    names the phone's own line on a received SMS or MMS). A group message still has the owner
    among its receivers, so it is between the two as `involves_all` reads it. Only LEAPP's
    phone messages (Native Messages on a LEAPP source), where that holds; another importer's
    blank receiver is left as it is (Claude review on #307)."""
    pids: list[str | None] = [*p.person_ids, *([None] if p.account_ids or p.handles else [])]
    if len(pids) != 2 or not all(party_ids):
        return set()
    leapp = {sid for (sid,) in data.conn.execute("SELECT id FROM sources WHERE kind = 'leapp'")}
    blank = [
        r
        for r in rows
        if r.kind == "message"
        and r.source_id in leapp
        and r.app == "Native Messages"
        and r.direction == "incoming"
        and r.sender is not None
        and not r.recipients
    ]
    if not blank:
        return set()
    phones: dict[str, list[str]] = defaultdict(list)
    for did, sid in data.conn.execute("SELECT id, source_id FROM devices"):
        phones[sid].append(did)
    out: set[str] = set()
    for r in blank:
        on = phones.get(r.source_id, [])
        # a source that holds more than one phone does not say which one received it
        owner_at = phone_side(data, on[0], pids) if len(on) == 1 else None
        if owner_at is None:
            continue
        other = party_ids[1 - owner_at]
        if r.sender in other and r.sender not in party_ids[owner_at]:
            out.add(r.id)
    return out


def involves_all(row: Row, party_accounts: list[set[str]]) -> bool:
    """True if every party has an account on the row. Two parties must be on opposite sides
    (one sends, the other receives), so a group message between two others does not count."""
    if len(party_accounts) == 2:
        a, b = party_accounts
        recips = set(row.recipients)
        if row.sender is None:
            return False
        return (row.sender in a and bool(recips & b)) or (row.sender in b and bool(recips & a))
    return all(row.accounts & p for p in party_accounts)


def channel_ok(row: Row, channels: Iterable[str]) -> bool:
    """Empty channels means every channel. 'call' admits every call; an app name admits that
    app's messages and calls; a phone message service ('imessage', 'sms', SERVICE_CHANNELS)
    admits a message whose stored service is that one, never one whose service is unknown or
    was stored by a word that may mean another service too (an iOS "SMS", `service_sure`).
    An app named for a service ("SMS", "iMessage": an AXIOM "SMS" app holds MMS too) admits
    its messages only when a channel names it as an app, as written, not as the service's own
    lower-case value ('sms'); under the service they are `channel_maybe` (CodeRabbit on #289).
    So is one there stored as any other service: an AXIOM export files an iMessage or an MMS
    under "SMS" too, and neither proves a claim of an SMS (Claude reviews on #364)."""
    given = [c.strip() for c in channels]
    wanted = {c.lower() for c in given}
    if not wanted:
        return True
    if row.kind == "call" and CALL_CHANNEL in wanted:
        return True
    if (
        row.kind == "message"
        and row.service is not None
        and row.service in wanted
        # one stored by a word that may mean another is `channel_maybe`, unless any will do
        and (row.service_sure or any_service(given))
    ):
        return True
    app = row.app.strip().lower()
    if row.kind == "message" and app in SERVICE_CHANNELS:
        return _names_service_app(app, given) and row.service in (None, app)
    return app in wanted


def _names_service_app(app: str, channels: Iterable[str]) -> bool:
    """Whether a channel names an app called after a service ("SMS") as an app, as written."""
    return any(c.lower() == app and c not in SERVICE_CHANNELS for c in channels)


def phone_message_app(app: str) -> bool:
    """True for an app of a phone's own messages: one named for a service ("SMS",
    "iMessage") or one that holds several ("Native Messages")."""
    return namespace(app) == "tel" or app.strip().lower() in _MIXED_PHONE_APPS


def channel_maybe(row: Row, channels: Iterable[str]) -> bool:
    """True when a message `channel_ok` does not admit may still be on a channel named: the
    channels name a phone message service, and the row has no stored service and is on an app
    that reads like a phone's own messages, or on any app but a known third-party one of a source
    that stores no service; or its stored service was given by a word that may mean another (an
    iOS "SMS" may be an MMS), or is one the claim's word may also mean; or the app it is on is
    named, but not for the service stored (an iMessage on an app "SMS"). A check that reads every
    record (a count, an absence) holds open on such a row, and one that looks for a record never
    takes it as found (fail closed)."""
    wanted = {c.strip().lower() for c in channels}
    services = wanted & SERVICE_CHANNELS
    if not services or row.kind != "message" or channel_ok(row, channels):
        return False
    if row.service is None:
        # no stored service (Grok review on #289: "Messages", "unknown", a bundle id)
        return not never_phone_service_app(row.app) and (
            phone_like_app(row.app) or not row.source_tells_services
        )
    if row.service in services:
        return True  # stored as it, by a word that may mean another service too
    if _names_service_app(row.app.strip().lower(), [c.strip() for c in channels]):
        return True  # on the app named, stored as another service
    return any(row.service in _NEAR_SERVICES.get(s, frozenset()) for s in services)


_PHONE_LIKE_RE = re.compile(r"sms|mms|imessage|\brcs\b|messag(?:e|es|ing)\b|\btexts?\b")


def phone_like_app(app: str) -> bool:
    """True for an app whose name reads like a phone's own messages: one `phone_message_app`
    names, "unknown" or no name, or a name with a messaging word ("Messages", "Text Messages",
    "com.apple.MobileSMS", "Google Messages"). "Kik Messenger" or "TikTok" is not."""
    a = app.strip().casefold()
    return phone_message_app(app) or a in ("", "unknown") or bool(_PHONE_LIKE_RE.search(a))


def never_phone_service_app(app: str) -> bool:
    """True for a third-party app whose messages are never a phone's own SMS, MMS, iMessage or
    RCS (`_NEVER_PHONE_SERVICE_APPS`)."""
    return app.strip().casefold() in _NEVER_PHONE_SERVICE_APPS


def phones_own_app(app: str) -> bool:
    """True for every name tools give a phone's own messages and calls ("SMS", "Native Messages",
    "Android Messages", "Phone", "unknown", none at all), where an account is a phone number.
    "WhatsApp Messages" is not one."""
    return phone_like_app(app) and not any(map(never_phone_service_app, app.split()))


def kind_ok(row: Row, kinds: Iterable[CallKind | str]) -> bool:
    """True when a call is of a kind named (`AssumptionParams.call_kinds`; none named: any). A
    call whose kind the source did not give is never of a stated kind."""
    wanted = {str(k) for k in kinds}
    return not wanted or (row.call_kind is not None and row.call_kind in wanted)


def kind_maybe(row: Row, kinds: Iterable[CallKind | str]) -> bool:
    """True when a call `kind_ok` does not admit may still be of a kind named: the source did
    not give its kind."""
    return bool(set(kinds)) and row.call_kind is None


def placed_by(row: Row, caller_ids: set[str], owner_rows: set[str]) -> bool | None:
    """Whether a call between the two sides was placed by the side whose accounts are
    `caller_ids` (`AssumptionParams.called_by`): by its calling side; for a call
    `owners_calls` reads as the phone owner's (`owner_rows`: only the other side is named), by
    the owner when the named side received it, so by `caller_ids` when the one named account is
    not theirs. None when the row records no calling side and is not read as the owner's, and
    when the direction stored does not bear its sides out (`_side_borne_out`)."""
    if not row.side_sure:
        return None
    if row.sender is not None:
        return row.sender in caller_ids
    if row.id in owner_rows:
        return not row.accounts & caller_ids
    return None


# ---------------------------------------------------------------- time


def in_window(ts: datetime, window: TimeWindow) -> bool:
    """The contract's windows are inclusive at both ends."""
    return window.start_utc <= ts <= window.end_utc


@_trace.text_only
def local_str(data: CaseData, row: Row) -> str:
    """'2026-03-04 21:31:00 EST (printed 3/5/2026 2:31:00 AM(UTC+0))', in the phone's zone."""
    note = epoch_note(row.ts_raw, row.ts_utc)
    printed = f" (printed {row.ts_raw}{note})" if row.ts_raw else ""
    if row.ts_utc is None:
        return f"no usable time{printed}"
    tz = data.tz_for(row.source_id)
    if tz is None:
        return f"{row.ts_utc:%Y-%m-%d %H:%M:%S} UTC, phone zone unknown{printed}"
    local = row.ts_utc.astimezone(tz)
    return f"{local:%Y-%m-%d %H:%M:%S} {local.tzname()}{printed}"


@_trace.text_only
def window_str(window: TimeWindow) -> str:
    try:
        zone = ZoneInfo(window.tz)
    except (ZoneInfoNotFoundError, ValueError):
        zone = ZoneInfo("UTC")  # the UTC bounds below are what the checks compare anyway
    start = window.start_utc.astimezone(zone)
    end = window.end_utc.astimezone(zone)
    return (
        f'"{window.raw}" = {start:%Y-%m-%d %H:%M:%S} to {end:%Y-%m-%d %H:%M:%S} {window.tz}'
        f" ({window.start_utc:%Y-%m-%d %H:%M:%S} to {window.end_utc:%Y-%m-%d %H:%M:%S} UTC)"
    )


@_trace.text_only
def zone_notes(data: CaseData, window: TimeWindow, source_ids: Iterable[str]) -> list[str]:
    """Flag a phone whose own zone differs from the zone the window was stated in."""
    out = []
    for sid in source_ids:
        src = data.sources.get(sid)
        if src is None:
            continue
        if src.tz is None:
            out.append(f"{sid} does not say its phone's time zone")
        elif src.tz != window.tz:
            out.append(f"{sid}'s phone is set to {src.tz}, not {window.tz}")
    return out


# ---------------------------------------------------------------- results


def result(
    assumption_id: str,
    name: str,
    version: str,
    outcome: CheckOutcome,
    searched: str,
    detail: str,
    record_ids: Iterable[str] = (),
    source_ids: Iterable[str] = (),
) -> CheckResult:
    return CheckResult(
        id=check_id(assumption_id, name, version),
        assumption_id=assumption_id,
        check_name=name,
        check_version=version,
        outcome=outcome,
        searched=searched,
        record_ids=tuple(dict.fromkeys(record_ids)),
        source_ids=tuple(dict.fromkeys(source_ids)),
        detail=detail,
    )


def sentences(*parts: str | Iterable[str]) -> str:
    """Join fragments into sentences, each ending in one full stop."""
    out: list[str] = []
    for part in parts:
        for s in [part] if isinstance(part, str) else part:
            s = s.strip()
            if s:
                out.append(s if s.endswith((".", "?", "!")) else s + ".")
    return " ".join(out)
