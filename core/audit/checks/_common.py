"""Shared plumbing for the deterministic checks: parties, records, sources and local time.

Nothing here decides an outcome. It finds rows and converts times; each check states what it
searched and decides pass, fail or inconclusive on its own terms.
"""

from __future__ import annotations

import json
import re
import sqlite3
import unicodedata
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from core.audit.quotes import find_quote, find_quotes
from core.contracts import (
    AssumptionParams,
    CallKind,
    CheckOutcome,
    CheckResult,
    Fidelity,
    MessageService,
    TimeWindow,
    check_id,
)
from core.ingest import forwarded as forwarded_records
from core.ingest.cellebrite_common import APPS_READ_KEY, NUMBERED_COPIES_KEY
from core.zones import device_zones, resolve_zone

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
}
# A stored service a source's own word gave, and that word may mean another service too: iOS
# (iLEAPP's `Service`) writes "SMS" for an MMS as well. Such a row is never counted as that
# service for certain; under it the row is `channel_maybe` (Grok review on #289). A service a
# table gives for all its rows (raw NULL: ALEAPP's SMS or MMS table) is certain.
_UNSURE_SERVICE_WORDS: frozenset[tuple[str, str]] = frozenset({(MessageService.SMS.value, "sms")})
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

type Key = tuple[str, str]


def namespace(app: str) -> str:
    a = app.strip().lower()
    return "tel" if a in _TEL_APPS else a


def norm_identifier(ns: str, identifier: str) -> str:
    ident = unicodedata.normalize("NFC", identifier.strip())
    if ns == "tel":
        return re.sub(r"[\s().\-]", "", ident)
    return ident.lower() if ns in {"instagram", "email"} else ident


def key(app: str, identifier: str) -> Key:
    ns = namespace(app)
    return ns, norm_identifier(ns, identifier)


def fmt_key(k: Key) -> str:
    return f"{k[0]} {k[1]}"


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
        return key(self.app, self.identifier)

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


class CaseData:
    """Small lookups, loaded once per check run. Read-only."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self.conn = conn
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        devices: dict[str, list[tuple[str, str | None]]] = {}
        zones = device_zones(conn)
        for did, sid in conn.execute("SELECT id, source_id FROM devices ORDER BY id"):
            devices.setdefault(sid, []).append((did, resolve_zone(zones.get(did))))
        self.sources: dict[str, SourceInfo] = {}
        for sid, fidelity in conn.execute(
            "SELECT id, fidelity FROM sources WHERE kind != 'govdoc' ORDER BY id"
        ):
            devs = devices.get(sid, [])
            tz = next((t for _, t in devs if t), None)
            self.sources[sid] = SourceInfo(sid, Fidelity(fidelity), tz, tuple(d for d, _ in devs))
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
        # sources that store a service for some message, so tell the phone's services apart
        self.service_sources: set[str] = (
            {
                str(sid)
                for (sid,) in conn.execute(
                    "SELECT DISTINCT m.source_id FROM message_services s"
                    " JOIN messages m ON m.id = s.message_id"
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

    def tz_for(self, source_id: str) -> ZoneInfo | None:
        source = self.sources.get(source_id)
        if source is None or source.tz is None:
            return None
        try:
            return ZoneInfo(source.tz)
        except (ZoneInfoNotFoundError, ValueError):
            return None


# ---------------------------------------------------------------- parties


@dataclass
class Party:
    label: str
    keys: set[Key] = field(default_factory=set)
    notes: list[str] = field(default_factory=list)  # how each key was found
    record_ids: list[str] = field(default_factory=list)  # rows a handle resolution relied on
    # keys `_fold_numbers` added: another spelling of one of the party's own numbers
    folded: set[Key] = field(default_factory=set)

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
# "9198887386" (area code and exchange start 2-9). Nothing else folds.
_NANP_RE = re.compile(r"(?:\+?1)?([2-9]\d{2}[2-9]\d{6})", re.ASCII)
_LOCAL_DIGITS = 7  # a number written without its area code


def number_of(acc: Account) -> str | None:
    """The North American number a phone app's account writes, as its ten digits, or None.
    "+19198887386", "19198887386" and "9198887386" on SMS, a phone's messages app or its call
    log are one number. Never folded: another country's number, a seven-digit or short code,
    eleven bare digits not starting with 1, digits on a chat app (a user id there), or digits
    in another script ("\u0669\u0661\u0669...": `other_forms` holds those open instead)."""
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


# Time zones of the countries and territories that dial one ("+1") as their own, the North
# American Numbering Plan: a number written without "+1" is read as a +1 number only on a
# phone set to one of these (Claude duet on d7e8fbc: on a phone in Mexico City "5512345678" is
# a local line, and in Shanghai "13125551234" a mobile). A closed list; anything else, and a
# phone with no zone, folds no bare spelling.
_NANP_ZONES = frozenset(
    {
        # United States
        "America/New_York", "America/Detroit", "America/Chicago", "America/Denver",
        "America/Phoenix", "America/Los_Angeles", "America/Anchorage", "America/Juneau",
        "America/Sitka", "America/Metlakatla", "America/Yakutat", "America/Nome",
        "America/Adak", "America/Boise", "America/Menominee",
        "America/Indiana/Indianapolis", "America/Indiana/Knox", "America/Indiana/Marengo",
        "America/Indiana/Petersburg", "America/Indiana/Tell_City", "America/Indiana/Vevay",
        "America/Indiana/Vincennes", "America/Indiana/Winamac",
        "America/Kentucky/Louisville", "America/Kentucky/Monticello",
        "America/North_Dakota/Beulah", "America/North_Dakota/Center",
        "America/North_Dakota/New_Salem", "Pacific/Honolulu",
        "US/Eastern", "US/Central", "US/Mountain", "US/Pacific", "US/Alaska", "US/Hawaii",
        "US/Arizona", "US/Michigan", "US/East-Indiana", "US/Indiana-Starke", "US/Aleutian",
        "EST5EDT", "CST6CDT", "MST7MDT", "PST8PDT",
        # Canada
        "America/St_Johns", "America/Halifax", "America/Glace_Bay", "America/Moncton",
        "America/Goose_Bay", "America/Toronto", "America/Nipigon", "America/Thunder_Bay",
        "America/Iqaluit", "America/Pangnirtung", "America/Atikokan", "America/Winnipeg",
        "America/Rainy_River", "America/Resolute", "America/Rankin_Inlet", "America/Regina",
        "America/Swift_Current", "America/Edmonton", "America/Cambridge_Bay",
        "America/Yellowknife", "America/Inuvik", "America/Creston", "America/Dawson_Creek",
        "America/Fort_Nelson", "America/Whitehorse", "America/Dawson", "America/Vancouver",
        "America/Blanc-Sablon", "America/Montreal",
        "Canada/Newfoundland", "Canada/Atlantic", "Canada/Eastern", "Canada/Central",
        "Canada/Saskatchewan", "Canada/Mountain", "Canada/Pacific", "Canada/Yukon",
        # US territories and the Caribbean and Atlantic members
        "America/Puerto_Rico", "America/St_Thomas", "Pacific/Guam", "Pacific/Saipan",
        "Pacific/Pago_Pago", "America/Anguilla", "America/Antigua", "America/Barbados",
        "America/Cayman", "America/Dominica", "America/Grenada", "America/Jamaica",
        "America/Montserrat", "America/St_Kitts", "America/St_Lucia", "America/St_Vincent",
        "America/Tortola", "America/Nassau", "America/Port_of_Spain",
        "America/Santo_Domingo", "America/Grand_Turk", "America/Lower_Princes",
        "Atlantic/Bermuda",
    }
)  # fmt: skip


def _written_with_plus_one(acc: Account) -> bool:
    """True when the account writes its number with "+1" (spaces and punctuation aside)."""
    return re.sub(r"[\s().\-]", "", _visible(acc.identifier).strip()).startswith("+1")


def _key_sources(data: CaseData) -> dict[Key, set[str]]:
    """Each account key -> the sources holding an account with it; built once per CaseData."""
    cached = data.__dict__.get("_key_sources")
    if cached is None:
        cached = {}
        for a in data.accounts.values():
            cached.setdefault(a.key, set()).add(a.source_id)
        data.__dict__["_key_sources"] = cached
    return cached


def _ties(data: CaseData) -> dict[Key, set[str]]:
    """`tied_people`, built once per CaseData (`_receivers` reads it on every message row)."""
    cached = data.__dict__.get("_ties")
    if cached is None:
        cached = tied_people(data)
        data.__dict__["_ties"] = cached
    return cached


def _nanp_sure(data: CaseData, acc: Account) -> bool:
    """True when the number `number_of` reads is a +1 number beyond doubt: written with "+1",
    or written bare and every source holding an account with this key is a phone set to a
    North American zone (`_NANP_ZONES`). Account keys span sources, so it is judged per key."""
    if _written_with_plus_one(acc):
        return True
    sources = _key_sources(data).get(acc.key, set())
    return bool(sources) and all(
        (src := data.sources.get(sid)) is not None and src.tz in _NANP_ZONES for sid in sources
    )


def _numbers(data: CaseData) -> dict[Key, str]:
    """Each account key -> the number `number_of` reads for it; built once per CaseData."""
    cached = data.__dict__.get("_numbers")
    if cached is None:
        cached = {a.key: n for a in data.accounts.values() if (n := number_of(a))}
        data.__dict__["_numbers"] = cached
    return cached


def _sure_keys(data: CaseData) -> set[Key]:
    """The keys whose number is a +1 number beyond doubt (`_nanp_sure`); built once."""
    cached = data.__dict__.get("_sure_keys")
    if cached is None:
        cached = {
            a.key for a in data.accounts.values() if a.key in _numbers(data) and _nanp_sure(data, a)
        }
        data.__dict__["_sure_keys"] = cached
    return cached


Line = Literal["same", "apart", "unsure"]


def line_match(data: CaseData, a: Account, b: Account) -> Line | None:
    """Whether two accounts are one phone line: the one place the checks decide it (validation
    overseer on 96c4722: the fold and the receiver guard had each decided it their own way).
    - "same": the same key, or both write one number (`number_of`), both for sure a +1 number
      (`_nanp_sure`: written with "+1", or bare on phones set to North American zones), and no
      confirmed fact ties them to different people;
    - "apart": they write one number but a confirmed fact ties them to different people;
    - "unsure": they write the same ten digits but one may be another country's number;
    - None: different numbers, or no number.
    Every comparison of `number_of` values goes through here (tests/checks/
    test_number_forms.py checks the source for any other)."""
    if a.key == b.key:
        return "same"
    numbers = _numbers(data)
    n = numbers.get(a.key)
    if n is None or n != numbers.get(b.key):
        return None
    ties = _ties(data)
    mine, theirs = ties.get(a.key), ties.get(b.key)
    if mine and theirs and not mine & theirs:
        return "apart"
    sure = _sure_keys(data)
    return "same" if a.key in sure and b.key in sure else "unsure"


def _fold_numbers(data: CaseData, party: Party, person: str | None = None) -> None:
    """Every account that writes one of the party's phone numbers in another spelling joins
    the party (`number_of`), and the party's notes name each one: one number, written two
    ways, shown as such. Nothing in the case changes: no account, person or link is merged.
    A spelling an expert confirmed as another person's (a link, or a phone stipulated to
    someone else) never joins: the notes name the conflict, and `other_forms` holds an absence
    or an "at most" count open on it instead.

    A phone's own line never joins by the fold, nor does another spelling of one (Claude duet
    review on e4cd532): a copy from such a spelling may be the owner's act or a received copy
    the import wrote with the phone's own number, and no direction rule settled that in three
    rounds. Such spellings stay out of the party, so `other_forms` holds their rows open in
    every check; a party's own accounts are read as before. A plain account that shares its
    key with another phone's own line is such a spelling too: folding its key would bring
    that phone's line into the party through `account_ids` (Claude duet review on 43b2388)."""
    own = [a for a in data.accounts.values() if a.key in party.keys and a.key in _numbers(data)]
    if not own:
        return
    tied = _ties(data)
    mine = {person} if person else set().union(*(tied.get(k, set()) for k in party.keys))
    lines = [d for d in data.accounts.values() if d.device_id is not None]
    extra: set[Key] = set()
    conflicts: list[str] = []
    held: list[str] = []
    for a in data.accounts.values():
        if a.key in party.keys or a.key in extra or a.key not in _numbers(data):
            continue
        matches = {line_match(data, a, o) for o in own}
        if "same" not in matches and "apart" not in matches:
            continue  # another number, or a bare spelling that may be another country's
        if a.device_id is not None or any(
            d.id != a.id and line_match(data, a, d) in ("same", "unsure") for d in lines
        ):
            held.append(
                f"{fmt_key(a.key)} writes the same phone number as an account of {party.label},"
                " but it is a phone's own line or another spelling of one, so the checks do not"
                f" read it as {party.label}'s and hold its records open"
            )
            continue
        others = tied.get(a.key, set())
        if "same" not in matches or (others and not others & mine):
            conflicts.append(
                f"{fmt_key(a.key)} writes the same phone number as an account of {party.label},"
                f" but a confirmed fact ties it to {', '.join(sorted(others))}, so the checks"
                f" do not read it as {party.label}'s"
            )
            continue
        extra.add(a.key)
    # Postcondition (validation overseer on 43b2388): a folded key never resolves to a phone's
    # own line, nor to an account that is another spelling of one, compared by account id.
    for k in sorted(extra):
        resolved = [data.accounts[i] for i in data.account_ids({k})]
        if any(
            r.device_id is not None
            or any(d.id != r.id and line_match(data, r, d) in ("same", "unsure") for d in lines)
            for r in resolved
        ):
            extra.discard(k)
            held.append(
                f"{fmt_key(k)} writes the same phone number as an account of {party.label}, but"
                " it is a phone's own line or another spelling of one, so the checks do not"
                f" read it as {party.label}'s and hold its records open"
            )
    # Runtime guard: if a folded key still reached a phone's own line, fold nothing (fail closed:
    # every other spelling is then held by `other_forms`).
    if any(data.accounts[i].device_id is not None for i in data.account_ids(extra)):
        held.append(
            f"{party.label}'s other spellings are held, not folded: one would reach a phone's own"
            " line"
        )
        extra = set()
    if extra:
        ordered = sorted(extra)
        party.notes.append(
            f"{', '.join(fmt_key(k) for k in ordered)} "
            f"{'writes' if len(ordered) == 1 else 'write'} the same phone number as an account of "
            f"{party.label}, so the checks read {'it' if len(ordered) == 1 else 'them'} as "
            f"{party.label}'s too (one number in another spelling; no account or link is changed)"
        )
    party.notes += sorted(set(conflicts)) + sorted(set(held))
    party.keys |= extra
    party.folded |= extra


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
            if len(d := "".join(groups[i:j])) == _LOCAL_DIGITS and d[0] in _AREA_OR_EXCHANGE
        }
        return digits, tens, {t[-_LOCAL_DIGITS:] for t in tens} | chunks
    span = range(len(digits) - _LOCAL_DIGITS + 1)
    return (
        digits,
        set(),
        {digits[i : i + _LOCAL_DIGITS] for i in span if digits[i] in _AREA_OR_EXCHANGE},
    )


def other_forms(data: CaseData, keys: set[Key]) -> set[str]:
    """Accounts, on any app, that may write one of these accounts' phone numbers in a form
    `number_of` does not fold, read by digit runs both ways (`_party_numbers`): the other
    account's digits hold a party's ten-digit number or its seven-digit local number as a run,
    or a party's digits hold the other account's ten-digit number or its local number
    ("tel:+19198887386", "+19198887386;ext=4", "sip:+19198887386@carrier.example",
    "+44 919 888 7386", "8887386", the number on a chat app; and a party's own account
    written any of those ways). They may be the same line or not; an absence or an "at most"
    count never passes over their rows. The fold stays strict; this hold is loose on purpose.
    A party account of seven digits or more that gives no number at all (never, by the rule
    above) holds every account of seven digits or more instead (runtime guard)."""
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
        theirs = _tens(d)
        if any(
            any(t in d for t in tens)
            or any(x in d for x in locals_)
            or any(t in digits or t[-_LOCAL_DIGITS:] in locals_ for t in theirs)
            for digits, tens, locals_ in parties
        ):
            out.add(a.id)
    return out


def form_accounts(data: CaseData, found: list[Party], party_ids: list[set[str]]) -> set[str]:
    """Every account `other_forms` finds for any of the parties, less their own: a record on
    one may be the parties' in a spelling the checks do not fold."""
    every = set().union(*party_ids) if party_ids else set()
    return set().union(*(other_forms(data, x.keys) for x in found)) - every if found else set()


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
    names: they may be contact between the two in a form of a number the checks do not fold,
    so an absence or an "at most" count does not pass over them. A row is read on the channels
    as the parties' own rows are: `channel_ok`, or `channel_maybe` (a message that may be on the
    service named), since such a row holds them open too. Returns them and the line that says
    so ("" when none). Rows in `skip` are left out."""
    forms = (other_forms(data, sides[0]) - side_ids[0], other_forms(data, sides[1]) - side_ids[1])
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
            r.accounts & forms[i]
            and (r.accounts & side_ids[1 - i] or r.accounts & forms[1 - i] or incomplete(r))
            for i in (0, 1)
        )
    ]
    if not found:
        return [], ""
    named = sorted(fmt_key(data.accounts[x].key) for x in every if x in data.accounts)
    return found, (
        f"{len(found)} rows name {', '.join(named)}, which may write a party's phone number in "
        "a form the checks do not read as the same number (seven digits, another country's "
        "prefix, or a chat app), so they may be contact between the two: "
        + ", ".join(r.id for r in found)
    )


def parties(data: CaseData, p: AssumptionParams) -> list[Party]:
    """Each person is one party; all account ids and handles together are one more.

    A handle joins the party only if the data resolves it to exactly one account, on the one
    app named in channels if there is one. Otherwise the whole party is left without accounts,
    so the check comes out inconclusive rather than searching the wrong account.
    """
    out = [person_party(data, pid) for pid in p.person_ids]
    if p.account_ids or p.handles:
        party = account_party(data, p.account_ids)
        apps = [c for c in p.channels if c.strip().lower() != CALL_CHANNEL]
        app = apps[0] if len(apps) == 1 else None
        unresolved = False
        for h in p.handles:
            r = resolve_handle(data, h, app)
            party.notes += r.notes
            party.record_ids += r.record_ids
            if len(r.keys) == 1:
                party.keys |= r.keys
            else:
                unresolved = True
                party.notes.append(f'"{h}" does not resolve to exactly one account')
        if unresolved:
            party.keys.clear()
        party.label = "/".join((*p.account_ids, *p.handles))
        out.append(party)
    for i, party in enumerate(out):
        _fold_numbers(data, party, p.person_ids[i] if i < len(p.person_ids) else None)
    return out


def resolve_handle(data: CaseData, handle: str, app: str | None) -> Party:
    """Accounts a display name was seen on, and where. A handle is a name, not an identity:
    this reports every account it was seen on, and how."""
    out = Party(handle)
    ns_wanted = {namespace(app)} if app else None
    if app and app.strip().lower() in SERVICE_CHANNELS:
        # a phone message service ('imessage'): its accounts are on an app named for a
        # service or one holding several ("Native Messages") (CodeRabbit on #289)
        ns_wanted |= {namespace(a) for a in _MIXED_PHONE_APPS}

    def take(acc: Account, how: str, rid: str) -> None:
        if acc.is_owner or (ns_wanted is not None and namespace(acc.app) not in ns_wanted):
            return
        if acc.key not in out.keys:
            out.notes.append(f'"{handle}" -> {fmt_key(acc.key)} ({how})')
        out.keys.add(acc.key)
        out.record_ids.append(rid)

    for acc in data.accounts.values():
        if _same_text(acc.display_name, handle):
            take(acc, f"account name in {acc.source_id}", acc.id)
    # A thread titled with the handle: its non-owner participants carry that name.
    for tid, title in data.conn.execute(
        "SELECT id, title FROM threads WHERE title IS NOT NULL ORDER BY id"
    ):
        if not _same_text(title, handle):
            continue
        for (aid,) in data.conn.execute(
            "SELECT sender_account_id FROM messages WHERE thread_id = ?"  # noqa: S608  (constant SQL; values are bound)
            " AND sender_account_id IS NOT NULL AND "
            + NOT_COPY.replace("m.", "")
            + " UNION SELECT r.account_id FROM message_recipients r"  # noqa: S608  (constant SQL; values are bound)
            " JOIN messages m ON m.id = r.message_id WHERE m.thread_id = ?"
            f" AND {NOT_COPY} ORDER BY 1",
            (tid, tid),
        ):
            acc = data.accounts.get(aid)
            if acc is not None:
                take(acc, f"participant of thread {tid}, titled {title!r}", tid)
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
        out.notes.append(f'"{handle}" matched no account, thread, sender or contact')
    return out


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


def _receivers(data: CaseData, sender: str | None, recipients: list[str]) -> tuple[str, ...]:
    """The recipients a check may read as receivers. Another account that writes the sender's
    own phone number (`number_of`) is no receiver: a UFDR import stored an incoming SMS to the
    phone with its sender, written without "+1", as the recipient (import check 2026-12-16,
    F1), so the phone's own side is missing. With no other receiver left the row is
    `incomplete`: absence and count hold it open, and the time check cannot fail on it. The
    same account listed as both sides (a note to self) is left as written.

    A recipient is read as the sender's number as `_fold_numbers` reads it (Claude duet review
    on 96c4722: on a phone in Mexico City "5512345678" is a local line, and a different
    person's "+15512345678" must not be taken off the row):
    - a confirmed fact ties the two keys to different people: a different line, kept;
    - the same key, or both spellings a +1 number for sure (`_nanp_sure`): the sender's own
      number, dropped;
    - the same digits but not sure they are one number (a bare spelling off a North American
      phone, or on a phone with no zone): who received it is not known, so the row keeps no
      receiver at all and is `incomplete`. Keeping the recipient could pass an absence or a
      quote on the F1 row, and dropping it alone could leave another receiver to pass or fail
      a time or weekday check on a row that may also be the other line's."""
    sent = data.accounts.get(sender or "")
    if sent is None or sent.key not in _numbers(data):
        return tuple(recipients)
    kept: list[str] = []
    for r in recipients:
        acc = data.accounts.get(r)
        match = None if r == sender or acc is None else line_match(data, sent, acc)
        if match == "same":
            continue
        if match == "unsure":
            return ()
        kept.append(r)
    return tuple(kept)


def _message_row(r: tuple, data: CaseData) -> Row:
    mid, sid, app, sender, ts, raw, body, deleted, recips, direction = r
    return Row(
        id=mid,
        kind="message",
        source_id=sid,
        app=app,
        sender=sender,
        recipients=_receivers(data, sender, json.loads(recips or "[]")),
        ts_utc=_ts(ts),
        ts_raw=raw,
        text=body,
        deleted=None if deleted is None else bool(deleted),
        direction=direction,
        service=data.services.get(mid),
        service_sure=mid not in data.services_unsure,
        source_tells_services=sid in data.service_sources,
    )


def messages_for_accounts(data: CaseData, account_ids: set[str]) -> list[Row]:
    """Every message an account in the set sent or received, across all sources."""
    if not account_ids:
        return []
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


def incomplete(row: Row) -> bool:
    """True when the row records no sender or no receiver: it may be contact between any two
    parties, so a check never treats it as no contact (LEAPP names the other side of a phone's
    message or call but often not the phone's own line, and a chat app's rows name a sender
    only)."""
    return row.sender is None or not row.recipients


def may_be_between(row: Row, a: set[str], b: set[str]) -> bool:
    """True when a row that names no sender or no receiver (`incomplete`) may still be a
    message or call between a side in `a` and one in `b`: its known sender is on one side, or
    it has none and its known receivers, if any, include a side."""
    if row.sender is not None:
        return row.sender in a or row.sender in b
    recips = set(row.recipients)
    return not recips or bool(recips & (a | b))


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


def incomplete_beside(data: CaseData, account_ids: set[str]) -> list[Row]:
    """Every message with no sender or no receiver in a chat that holds a message an account in
    the set sent or received: a phone's own message in that chat often names neither side. Also
    every message in a chat where no message names any side (such as an iOS chat whose rows do
    not say who sent them): nothing places it, so it may be between anyone (CodeRabbit on #264).
    """
    if not account_ids:
        return []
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
        "   OR EXISTS (SELECT 1 FROM message_recipients r WHERE r.message_id = x.id))))"
        f" AND {NOT_COPY} ORDER BY m.id",
        (ids, ids),
    )
    return [_message_row(r, data) for r in rows]


# A claim types I'm where the phone stored I’m, and one space where the export kept two. The
# checks' text match reads curly quotes as straight ones and any run of spaces as one space;
# every other character must match exactly. Quote verification (core/audit/quotes.py) stays
# exact: this fold is only for finding the record a claim quotes.
_TYPOGRAPHIC = str.maketrans({"\u2018": "'", "\u2019": "'", "\u201c": '"', "\u201d": '"'})
_SPACES = re.compile(r"\s+")
_FOLDED_AWAY = re.compile(r"[\s'\"\u2018\u2019\u201c\u201d]+")
TEXT_MATCH = "verbatim, with curly quotes read as straight and runs of spaces as one"


def fold_text(text: str) -> str:
    """The text as the checks match it: curly quotes straight, each run of spaces one space."""
    return _SPACES.sub(" ", text.translate(_TYPOGRAPHIC))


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


def sentence_aligned(quote: str, body: str) -> bool:
    """True when some place the quote sits in the body (folded, word-aligned) begins and ends
    where a sentence or clause may: the whole message always does ("ok see you at 5"), as do
    "Let's make this quick" in "I am. Let's make this quick. I'll send you a picture." and
    "got the money" in "got the money, come get it". A quote that stops before more words with
    no mark between ("ok see you at 5" in "ok see you at 5 bring the stuff"), or starts inside
    a clause ("text me about it" in "dont text me about it"), does not: code cannot tell whether
    the words left out change what the quoted ones say."""
    want, text = fold_text(quote).strip(), fold_text(body)
    # The same fold with each run of spaces that holds a line break kept as one line break: one
    # character for each run either way, so a match in one sits at the same place in the other.
    breaks = _SPACES.sub(
        lambda m: "\n" if "\n" in m.group(0) or "\r" in m.group(0) else " ",
        body.translate(_TYPOGRAPHIC),
    )
    return any(
        _starts_sentence(breaks[:start]) and _ends_sentence(want, breaks[end:])
        for start, end in find_quotes(want, text)
    )


def messages_with_text(data: CaseData, text: str) -> list[Row]:
    """Messages whose original body contains the text word-aligned, verbatim but for the fold
    (fold_text). Embedded copies stay in: a copy carrying the words makes a quote-picked check
    rest on a forwarded record, so it comes out inconclusive and names the copy, never a
    changed holds or fails."""
    want = fold_text(text)
    # The longest piece the fold never changes narrows the scan; it sits in every match as is.
    piece = max(_FOLDED_AWAY.split(text), key=len, default="")
    if piece:
        rows = data.conn.execute(_MSG_SQL + " WHERE instr(m.body, ?) > 0 ORDER BY m.id", (piece,))
    else:
        rows = data.conn.execute(_MSG_SQL + " ORDER BY m.id")
    return [
        row
        for row in (_message_row(r, data) for r in rows)
        if find_quote(want, fold_text(row.text or ""))
    ]


def calls_for_accounts(data: CaseData, account_ids: set[str]) -> list[Row]:
    if not account_ids:
        return []
    ids = json.dumps(sorted(account_ids))
    rows = data.conn.execute(
        "SELECT id, source_id, app, from_account_id, to_account_id, ts_utc, ts_raw, duration_s,"
        " deleted_flag FROM calls"
        " WHERE from_account_id IN (SELECT value FROM json_each(?))"
        " OR to_account_id IN (SELECT value FROM json_each(?)) ORDER BY id",
        (ids, ids),
    )
    return [
        Row(
            id=cid,
            kind="call",
            source_id=sid,
            app=app,
            sender=frm,
            recipients=(to,) if to else (),
            ts_utc=_ts(ts),
            ts_raw=raw,
            text=None,
            duration_s=dur,
            deleted=None if deleted is None else bool(deleted),
            call_kind=data.call_kinds.get(cid),
        )
        for cid, sid, app, frm, to, ts, raw, dur, deleted in rows
    ]


SIDELESS_SHOWN = 10  # calls naming neither side that a finding names and cites


def calls_with_no_side(
    data: CaseData,
    source_ids: Iterable[str],
    device_ids: Iterable[str] = (),
    pids: Iterable[str | None] = (),
) -> list[Row]:
    """Every call in the sources that names neither side: no account is stored on either side
    of the row, though the source row may state a number (an Android voicemail row in a LEAPP
    export). It may be a call between any two parties. Only on the devices
    named, if any; and when every party is a person (`pids` holds no None), not on a phone
    whose one confirmed device_owner is none of them and none of whose own accounts a
    confirmed link ties to one of them (a shared or borrowed phone; Claude review on #308)."""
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
        if (not wanted or dev in wanted) and not elsewhere(dev)
    ]
    return [
        Row(
            id=cid,
            kind="call",
            source_id=sid,
            app=app,
            sender=None,
            recipients=(),
            ts_utc=_ts(ts),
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
    lower-case value ('sms'); under the service they are `channel_maybe` (CodeRabbit on #289)."""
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
        and row.service_sure  # one stored by a word that may mean another is `channel_maybe`
    ):
        return True
    app = row.app.strip().lower()
    if row.kind == "message" and app in SERVICE_CHANNELS:
        return any(c.lower() == app and c not in SERVICE_CHANNELS for c in given)
    return app in wanted


def phone_message_app(app: str) -> bool:
    """True for an app of a phone's own messages: one named for a service ("SMS",
    "iMessage") or one that holds several ("Native Messages")."""
    return namespace(app) == "tel" or app.strip().lower() in _MIXED_PHONE_APPS


def channel_maybe(row: Row, channels: Iterable[str]) -> bool:
    """True when a message `channel_ok` does not admit may still be on a channel named: the
    channels name a phone message service, and the row has no stored service and is on an app
    that reads like a phone's own messages, or on any app but a known third-party one of a source
    that stores no service; or its stored service was given by a word that may mean another (an
    iOS "SMS" may be an MMS), or is one the claim's word may also mean. A check that reads every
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
    not theirs. None when the row records no calling side and is not read as the owner's."""
    if row.sender is not None:
        return row.sender in caller_ids
    if row.id in owner_rows:
        return not row.accounts & caller_ids
    return None


# ---------------------------------------------------------------- time


def in_window(ts: datetime, window: TimeWindow) -> bool:
    """The contract's windows are inclusive at both ends."""
    return window.start_utc <= ts <= window.end_utc


def local_str(data: CaseData, row: Row) -> str:
    """'2026-03-04 21:31:00 EST (printed 3/5/2026 2:31:00 AM(UTC+0))', in the phone's zone."""
    printed = f" (printed {row.ts_raw})" if row.ts_raw else ""
    if row.ts_utc is None:
        return f"no usable time{printed}"
    tz = data.tz_for(row.source_id)
    if tz is None:
        return f"{row.ts_utc:%Y-%m-%d %H:%M:%S} UTC, phone zone unknown{printed}"
    local = row.ts_utc.astimezone(tz)
    return f"{local:%Y-%m-%d %H:%M:%S} {local.tzname()}{printed}"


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
