"""What Mabillon should store for one UFDR record, worked out from the plain reader's row alone.

The import check (eval/validation/import_check.py, bar I2 in baker/plans/validation-master.md)
compares a seeded sample of imported records with the rows eval/validation/dump_ufdr.py reads
from report.xml with ElementTree. This module turns such a row into the values the record should
have in the case database. Like the plain readers, it imports nothing from core/ on purpose: the
rules below are restated from the format and from the importer's documented behaviour
(docs/ingest/ufdr.md, docs/ingest/cellebrite_report.md), never imported from the importer, so
a change to the importer cannot also change what it is checked against.

A value these rules cannot work out from the record alone is returned as NOT_CHECKED with a
reason, and counted as not checked, never as a match.

Rules, field by field:
- Field names are compared lower case. A field's value is its first value as written; a field
  with no value is passed over, and of a field written twice the first that is not blank counts,
  but where a rule below reads them all. A call's StartTime counts only where it writes no
  TimeStamp or DateTime. A model field written twice gives the models of both,
  in the order written.
- Written twice with two values: two texts are kept, a line holding ‖ between them; two times
  that are not one instant (at the precision of the one written less finely; the finer counts) give
  no UTC time, and both as written, joined by " | " (one with no offset agrees with an instant that
  a zone from UTC-12 to UTC+14, in quarter hours, shows as it); two lengths give none; two senders
  (or callers) that are not one party, or a party whose Identifiers are not one party's, whose
  Roles differ or whose IsPhoneOwner says both, give no direction and no side.
- app: the message's Source, else (a chat's message) its chat's Source, else "SMS" for a
  top-level SMS or MMS and "unknown" for anything else; a call's Source, else "unknown".
  Stripped of surrounding white space.
- text: the first of Body, Text, Message, Content the record has, exactly as written (an
  empty value is ""); "" when it has none. Compared byte for byte.
- time: the first of TimeStamp, DateTime (a call also StartTime) the record has. ts_raw is that
  value exactly as written (None when blank). An ISO 8601 date and time with an offset (or Z)
  gives ts_utc (compared as an instant) and ts_offset_min; without an offset, both are None.
  Any other form is not checked (the importer may read a day/month order the package states).
- party: a party is a model with an Identifier or a Name (stripped); an account is stored under
  its Identifier, else its Name. Its role is its Role field, lower case.
  - Sides and direction of messages and calls: the tables of docs/ingest/sides.md, restated
    here from that page (rows M1-M14 and C1-C12, named in the code below), not from the
    importer. In short: a record whose statements disagree (direction columns, owner marks,
    the sender also a receiver, one call party on both sides, a stated direction against the
    owner's marks) has direction unknown and no side; a direction only Status states counts
    only beside an owner mark saying the same; else the stated direction, else the one the
    owner's marks give.
  - Message sender: the first party of From, then of Parties with role From (a top-level SMS or
    MMS also reads Participants). Recipients: To and Parties with role To, Cc or Bcc. When the
    record has such a model but none is a party (a To that is only IsPhoneOwner, with no
    Identifier or Name), it has no recipients. When it has none at all, a chat message's
    recipients are the chat's Participants other than the sender: a member is the sender when
    both have an Identifier and the two are the same (on the phone's own messaging, PHONE_APPS,
    a number by its digits with the 1 of a +1 eleven-digit number dropped, an e-mail in lower
    case), or when neither has one and their Names are the same. A top-level SMS or MMS with a
    party of no role (the counterpart): the first such party not marked IsPhoneOwner is a
    recipient of an outgoing message and the sender of an incoming one that names none.
  - The owner's accounts (Owners), wherever in the file they are named: a UserAccount's app
    and identifier (its Username, else its first UserID entry, else its first other entry), or
    a party a record, not one whose statements disagree, marks IsPhoneOwner on a sender,
    recipient, caller or callee side. When the direction is left to the owner's marks (M7,
    M12-M14) and a mark elsewhere in the file could make a side the owner, each direction such a
    mark allows is accepted, and the record counted as weakly checked. Without `owners`, a
    direction only other records could settle is not checked.
  - Call direction columns: every Direction, Type and Status read together; a call kind (Voice,
    Video, FaceTime Audio...: CALL_KINDS) is skipped, and so are a Direction or Type that names
    the network, the device or the sort of call (Phone: CALL_LABELS) and a Status that is only
    "Unknown". A first word incoming or received states
    incoming, outgoing, dialed or dialled outgoing, missed missed. Outgoing beside incoming:
    the columns disagree (C1). Outgoing: outgoing. Missed, or incoming beside a value starting
    (spaces, dashes and underscores removed) missed, rejected, declined, notestablished,
    unanswered, notanswered or noanswer: missed, unless a value starts established, answered,
    connected or accepted (and not answeredelsewhere or answeredexternally): the columns
    disagree (C1). Incoming beside blocked, voicemail, answeredelsewhere or answeredexternally:
    unknown. Incoming beside any value other than incoming, received, established, answered,
    connected or accepted: unknown. Incoming: incoming. Nothing stated: unknown.
- duration (call): Duration stripped; blank or absent is None (never 0); whole seconds; or
  [d.]hh:mm:ss[.fff] with the fraction dropped; anything else None.
- message direction columns: every Direction, Folder and Status, by its first word.
- service (message): its Type or MessageType, with case, spaces, dashes and underscores set
  aside, when it is imessage, sms, mms or rcs; None when neither is, when between them they name
  two, even inside other words ('SMS/MMS'). A field written twice counts with both values. Never
  from the app or the record's shape.
- kind (call): voicemail when Direction, Type or Status is voicemail and each other one is blank,
  Unknown or a word for a kind of call or its network; none when another word stands beside it;
  else video or voice, by VideoCall (True or Yes, False or No; False says nothing on
  an 'Unspecified App Call') and a Direction, Type or Status that is one's word; None when nothing
  says, when any of them names a second kind, even inside other words ('Missed Video Call',
  'Visual Voicemail'). A field written twice counts with both values.
- thread (message): the id `thr:<source>:<app>:<chat key>`. The chat key is the chat's Id, ChatId,
  ThreadId or Identifier; a chat with neither an id nor a member is keyed by its own place in the
  file (`chat_record:Chat[n]`); one with members and no id by them, and a message in no chat by its
  sender and receivers (`participants:` and each identifier, or `name:` and the name, sorted, a
  bar between). A top-level SMS or MMS has one thread per counterpart (`sms:<identifier>`): its
  first party that is not the owner's, of those with no role if it has any, else of To when it
  was sent and of From when received (with no direction From, else To); one named only by name, or
  naming nobody, is a thread of its own. An embedded message sits in its holder's thread. The
  thread's title is its chat's Name or Title, else its members, one to a line; its app the
  message's.
- state (message, call): deleted_state as the package gives it: Deleted or Trash 1, Intact 0,
  anything else, or nothing, None.
- attachments (message): one per Attachments model that names a file (Filename, Name, else the
  last part of the path it gives or its file_id's Local Path), in the order written, with its
  ContentType or MimeType and the SHA-256 of that file when the package holds it.
- marks (message): forwarded when a Labels value, or a label in its MessageExtraData, says
  forwarded, and always on an embedded message; then the original author, when one is named: the
  only sender of the message it embeds (of itself, when embedded), unless that is forwarded too.
  Nothing else is ever written beside a message: no sender text, no bookmark, no language.
- name (account): one written beside it by the record the account points to, or by that record's
  chat; none where one of the two also writes it with no name.
- contact: its Name (stripped), and one row per identifier: each Entries model's first non-blank
  Value, Identifier, Number or Address (stripped), first seen first, skipping an entry whose
  model type names a picture or photo; a contact with none has one row with "".
"""

from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta, timezone
from pathlib import PurePosixPath
from typing import Any

NOT_CHECKED = "not checked"

TS = ("timestamp", "datetime")
CALL_TS = (*TS, "starttime")
BODY = ("body", "text", "message", "content")
_TRUE = {"true", "1", "yes"}
_PICTURE = re.compile(r"picture|photo", re.IGNORECASE)

MSG_IN = {"incoming", "received", "inbox", "in"}
MSG_OUT = {"outgoing", "sent", "out"}
STATUS_IN = {"received", "incoming"}
STATUS_OUT = {"sent", "outgoing"}

CALL_WORDS = {
    "incoming": "incoming",
    "received": "incoming",
    "outgoing": "outgoing",
    "dialed": "outgoing",
    "dialled": "outgoing",
    "missed": "missed",
}
CALL_KINDS = frozenset(
    {
        "voice", "video", "audio", "voicecall", "videocall", "audiocall", "facetime",
        "facetimeaudio", "facetimevideo", "cellular", "voip", "wificall", "vowifi", "volte",
    }
)  # fmt: skip
VOICE_WORDS = {"voice", "voicecall", "audio", "audiocall", "facetimeaudio"}
VIDEO_WORDS = {"video", "videocall", "facetimevideo"}
# what may stand beside Voicemail: nothing said, or a word for a kind of call or its network
BESIDE_VOICEMAIL = VOICE_WORDS | VIDEO_WORDS | {
    "voicemail", "unknown", "facetime", "cellular", "voip", "wificall", "vowifi", "volte",
}  # fmt: skip
SERVICES = {"imessage", "sms", "mms", "rcs"}
# a Direction or Type that names the network, the device or the sort of call, no direction
CALL_LABELS = frozenset(
    {
        "phone", "phonecall", "telephone", "telephonecall", "telephony", "cell", "cellphone",
        "cellularcall", "cellularvoice", "cellularvoicecall", "mobile", "mobilecall", "gsm",
        "voipcall", "voltecall", "wifi", "internetcall", "facetimecall", "thirdparty",
        "thirdpartyapp", "call", "groupcall", "conference", "conferencecall",
    }
)  # fmt: skip
NOT_ANSWERED = (
    "missed", "rejected", "declined", "notestablished", "unanswered", "notanswered", "noanswer",
)  # fmt: skip
NOT_PUT_THROUGH = ("blocked", "voicemail", "answeredelsewhere", "answeredexternally")
CONNECTED = frozenset({"incoming", "received", "established", "answered", "connected", "accepted"})
CONNECTED_STATUS = ("established", "answered", "connected", "accepted")

_ISO = re.compile(
    r"(\d{4})-(\d{2})-(\d{2})[T ](\d{2}):(\d{2})(?::(\d{2})(?:\.(\d+))?)?"
    r"\s*(Z|[+-]\d{2}:?\d{2})?"
)
_SPAN = re.compile(r"(?:(\d+)\.)?(\d{1,2}):(\d{2}):(\d{2})(?:\.\d+)?")


def key(name: str | None) -> str:
    """A field's name as compared."""
    return (name or "").lower()


def type_key(name: str | None) -> str:
    """A model type as compared: lower case, letters and digits only ("User ID" is "userid")."""
    return re.sub(r"[^a-z0-9]", "", (name or "").lower())


def _valued(fields: dict[str, Any]) -> dict[str, str]:
    """Each field name (lower case) with the first value written for it."""
    by: dict[str, str] = {}
    for n, v in fields.items():
        if v is not None and key(n) not in by:
            by[key(n)] = v
    return by


def raw(fields: dict[str, Any], *names: str) -> str | None:
    """The first named field the record has with a value, as written (a blank value included;
    a field written with no value element is passed over)."""
    by = _valued(fields)
    for n in names:
        if n in by:
            return by[n]
    return None


def text(fields: dict[str, Any], *names: str) -> str | None:
    """The first named field with a non-blank value, stripped."""
    by = _valued(fields)
    for n in names:
        v = by.get(n)
        if v is not None and v.strip():
            return v.strip()
    return None


def model_list(row: dict[str, Any], *names: str) -> list[dict[str, Any]]:
    """Every model of these model fields, in the order written, one written twice included."""
    slots = [(key(n), slot) for n, slot in (row.get("models") or {}).items()]
    return [
        m
        for n in names
        for name, slot in slots
        if name == n
        for m in slot.get("all") or [*(slot.get("many") or []), *(slot.get("one") or [])]
    ]


def party(m: dict[str, Any]) -> dict[str, Any] | None:
    f = m.get("fields") or {}
    ident, name = text(f, "identifier"), text(f, "name")
    if ident is None and name is None:
        return None
    return {
        "ident": ident,
        "name": name,
        "owner": (text(f, "isphoneowner") or "").lower() in _TRUE,
        "not_owner": (text(f, "isphoneowner") or "").lower() in {"false", "0", "no"},
        "role": (text(f, "role") or "").lower(),
    }


def last_field_first(row: dict[str, Any], side: str) -> list[dict[str, Any]]:
    """The parties of a call's From, To or Parties: of one written in several fields those of
    the last first (a list before a single party), which is the call's; the others after."""
    last = last_fields(row, side)
    held = sorted(
        model_list(row, side),
        key=lambda m: (m.get("place") in last, m.get("place") or []),
        reverse=True,
    )
    return [p | {"read_first": m.get("place") in last} for m in held
            if (p := party(m)) is not None]  # fmt: skip


def last_fields(row: dict[str, Any], side: str) -> list[Any]:
    """The places of the last list of that name and of the last field that holds one party,
    whether or not that party has a name or an identifier."""
    named = [m.get("place") for m in model_list(row, side)]
    kinds = [[at for at in named if at and at[0] is many] for many in (True, False)]
    return [max(k) for k in kinds if k] or [None]


def parties(row: dict[str, Any], *names: str) -> list[dict[str, Any]]:
    return [p for m in model_list(row, *names) if (p := party(m)) is not None]


def account(p: dict[str, Any]) -> str:
    """The identifier an account is stored under."""
    return p["ident"] if p["ident"] is not None else (p["name"] or "")


# marks a word can carry that are never part of it (zero-width space, non-joiner, joiner, word
# joiner, byte-order mark), removed before a direction word is read, as the importer does
_INVISIBLE = re.compile("[\u200b\u200c\u200d\u2060\ufeff]")


def first_word(value: str) -> str:
    if not value.strip():
        return ""
    words = _INVISIBLE.sub("", value).replace("\u00a0", " ").lower().split()
    return words[0] if words else ""


def squeezed(value: str) -> str:
    return re.sub(r"[\s_\-]+", "", value.lower())


# ---------------------------------------------------------------- values


def time(row: dict[str, Any], names: tuple[str, ...]) -> dict[str, Any]:
    """ts_raw, and ts_utc (an aware datetime) and ts_offset_min or NOT_CHECKED. Two times that
    cannot be one give no UTC time, and both as written."""
    values = written(row, *TS) or written(row, *names)
    read = [one_time(v) for v in values]
    if len({v.strip() for v in values}) < 2:
        return read[0] if read else one_time(raw(row.get("fields") or {}, *names))
    if any(NOT_CHECKED in (t["ts_utc"], clock_of(v)) for v, t in zip(values, read, strict=True)):
        return {k: NOT_CHECKED for k in ("ts_raw", "ts_utc", "ts_offset_min")}
    two = {"ts_raw": " | ".join(dict.fromkeys(values)), "ts_utc": None, "ts_offset_min": None}
    placed = [t for t in read if t["ts_utc"] is not None]
    # the time written most finely, of those that say an instant if any does
    best = min(placed or read, key=lambda t: grain(t["ts_raw"]))
    at = best["ts_utc"] or clock_of(best["ts_raw"])
    zones = {timedelta(minutes=m) for m in range(-12 * 60, 14 * 60 + 1, 15)}
    for t in read:
        # compared at the precision of the one written less finely
        less = max(best, t, key=lambda x: grain(x["ts_raw"]))
        apart = short(t["ts_utc"] or clock_of(t["ts_raw"]), less) - short(at, less)
        if apart not in (zones if placed and t["ts_utc"] is None else {timedelta(0)}):
            return two
    return best


def clock_of(value: str) -> Any:
    """A time with no offset, as the clock showed it (None for one that has an offset)."""
    at = one_time(value)["ts_utc"]
    return one_time(value.strip() + "Z")["ts_utc"] if at is None else None


def grain(value: str) -> int:
    """How finely a time is written: 0 with a part of a second (less with more digits), 1 to the
    second, 2 to the minute."""
    m = re.search(r"\d\d:\d\d(?P<s>:\d\d)?(?P<f>[.]\d+)?", value)
    if m is None or m["s"] is None:
        return 2
    return 1 if m["f"] is None else 1 - min(len(m["f"]) - 1, 6)


def short(at: Any, t: dict[str, Any]) -> Any:
    """`at` cut to the precision `t` is written with."""
    g = grain(t["ts_raw"])
    if g == 2:
        return at.replace(second=0, microsecond=0)
    keep = 10 ** (6 - (1 - g))
    return at.replace(microsecond=at.microsecond // keep * keep if g < 1 else 0)


def one_time(value: str | None) -> dict[str, Any]:
    if value is None or not value.strip():
        return {"ts_raw": None, "ts_utc": None, "ts_offset_min": None}
    m = _ISO.fullmatch(value.strip())
    if not m:
        return {"ts_raw": value, "ts_utc": NOT_CHECKED, "ts_offset_min": NOT_CHECKED}
    y, mo, d, h, mi, s, frac, off = m.groups()
    if off is None:
        return {"ts_raw": value, "ts_utc": None, "ts_offset_min": None}
    if off == "Z":
        minutes = 0
    else:
        digits = off[1:].replace(":", "")
        minutes = int(digits[:2]) * 60 + int(digits[2:])
        minutes = -minutes if off[0] == "-" else minutes
    micro = int((frac or "0")[:6].ljust(6, "0"))
    try:
        local = datetime(int(y), int(mo), int(d), int(h), int(mi), int(s or 0), micro)
        utc = local.replace(tzinfo=timezone(timedelta(minutes=minutes))).astimezone(UTC)
    except (ValueError, OverflowError):  # no such date (Feb 30, year 0) or out of range
        return {"ts_raw": value, "ts_utc": NOT_CHECKED, "ts_offset_min": NOT_CHECKED}
    return {"ts_raw": value, "ts_utc": utc, "ts_offset_min": minutes}


def duration(row: dict[str, Any]) -> int | None:
    """The call's length as its first value gives it; None when two that can be read differ."""
    lengths = [one_duration(v.strip()) for v in written(row, "duration")]
    return lengths[0] if lengths and len({*lengths} - {None}) == 1 else None


def one_duration(t: str) -> int | None:
    if re.fullmatch(r"\d+", t):
        return int(t)
    m = _SPAN.fullmatch(t)
    if not m:
        return None
    d, h, mi, s = m.groups()
    return int(d or 0) * 86400 + int(h) * 3600 + int(mi) * 60 + int(s)


def written(row: dict[str, Any], *names: str) -> list[str]:
    """Each filled value of these fields as written, one written twice included."""
    f, further = row.get("fields") or {}, row.get("further") or {}
    values = [v for n in names for v in (further.get(n) or [raw(f, n)])]
    return [v for v in values if v and v.strip()]


def body_of(row: dict[str, Any]) -> str:
    """The text as written; two that differ, both, a line holding a bar between them."""
    texts = written(row, *BODY)
    if len({t.strip() for t in texts}) > 1:
        return "\n‖\n".join(texts)
    return texts[0] if texts else raw(row.get("fields") or {}, *BODY) or ""


def party_twice(models: list[dict[str, Any]], app: str) -> bool:
    """A party that writes its Identifier, Role or IsPhoneOwner (with no Identifier, its Name)
    twice with two values: row M1' of docs/ingest/sides.md. Identifiers are compared as two
    members of a chat in `app` are, marks by what they say."""
    for m in models:
        idents = {member_key(v.strip(), app) for v in written(m, "identifier")}
        marks = {v.strip().lower() for v in written(m, "isphoneowner")}
        says = {"yes" if v in _TRUE else "no" if v in _FALSE else v for v in marks}
        roles = {v.strip().lower() for v in written(m, "role")}
        names = set() if idents else {plain(v) for v in written(m, "name")}
        if max(len(idents), len(says), len(roles), len(names)) > 1:
            return True
    return False


def plain(name: str | None) -> str:
    return " ".join((name or "").split()).lower()


def two_people(people: list[dict[str, Any]], app: str) -> bool:
    """Whether any two parties written on one side are not shown to be one: two identifiers, two
    names (capitals and spaces aside), an identifier and a name it is written without, or the two
    told apart by IsPhoneOwner."""
    for n, a in enumerate(people):
        for b in people[n + 1 :]:
            if a["ident"] is not None and b["ident"] is not None:
                if member_key(a["ident"], app) != member_key(b["ident"], app):
                    return True
            elif plain(a["name"]) != plain(b["name"]):
                return True
            elif {a["ident"], b["ident"]} != {None} and a["owner"] != b["owner"]:
                return True
    return False


def with_identifier(side: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """A side whose first party is a name alone, that name's own identifier written elsewhere on
    the side put first; any other side as it is."""
    if not side or side[0]["ident"] is not None:
        return side
    named = [
        p for p in side if p["ident"] is not None and plain(p["name"]) == plain(side[0]["name"])
    ]
    return named[:1] + [p for p in side if p is not (named[0] if named else None)]


def owner_and_not(people: list[dict[str, Any]], app: str) -> bool:
    """Whether a side writes one party twice, IsPhoneOwner true once and false once."""

    def who(p: dict[str, Any]) -> tuple[bool, Any]:
        known = p["ident"] is not None
        return known, member_key(p["ident"], app) if known else plain(p["name"])

    yes = {who(p) for p in people if p["owner"]}
    return any(p["not_owner"] and who(p) in yes for p in people)


def every(row: dict[str, Any], *names: str) -> list[str]:
    """The same, as compared for a service or a call kind (`squeezed`)."""
    return [s for v in written(row, *names) if (s := squeezed(v))]


def named_in(value: str) -> set[str]:
    """The services a value names, whole or inside other words. The i of iMessage must start a
    word: 'Emoji Message' names none."""
    v = value.lower()
    out = {s for s in SERVICES if s != "imessage" and s in v} | ({squeezed(value)} & set(SERVICES))
    return out | ({"imessage"} if re.search(r"(?<![a-z])i[-_\s]*message", v) else set())


def service(row: dict[str, Any]) -> str | None:
    # an app's package id ('com.android.mms') names no service
    values = [
        v
        for v in written(row, "type", "messagetype")
        if not re.fullmatch(r"\w[\w-]*(\.[\w-]+)+", v.strip())
    ]
    named = set().union(*(named_in(v) for v in values))
    stated = any(squeezed(v) in SERVICES for v in values)
    return next(iter(named)) if len(named) == 1 and stated else None


def service_word(row: dict[str, Any]) -> str | None:
    """The value a stored service was read from, as written: the first that is one whole."""
    if service(row) is None:
        return None
    return next(v.strip() for v in written(row, "type", "messagetype") if squeezed(v) in SERVICES)


def service_said(row: dict[str, Any]) -> set[str]:
    """All a message says about its service, read or not, as two copies are compared."""
    return set(every(row, "type", "messagetype"))


def call_kind(row: dict[str, Any]) -> str | None:
    named, video = every(row, "direction", "type", "status"), every(row, "videocall")
    kinds = {"voice" for w in named if w in VOICE_WORDS}
    kinds |= {"video" for w in named if w in VIDEO_WORDS}
    if "true" in video or "yes" in video:
        kinds.add("video")
    f = row.get("fields") or {}
    app = (text(f, "source") or "").lower()
    no_app = app == "unspecified app call" or (not app and bool(text(f, "serviceidentifier")))
    if ("false" in video or "no" in video) and not no_app:
        kinds.add("voice")
    mail = "voicemail" in named
    if not kinds and not mail:
        return None
    for w in (*named, *video):  # a kind named inside other words
        rest = w.replace("voicemail", "")
        if rest != w:
            kinds.add("voicemail")
        if "video" in rest:
            kinds.add("video")
        if "voice" in rest or "audio" in rest:
            kinds.add("voice")
    if mail:
        plain = all(w in BESIDE_VOICEMAIL for w in named)
        return "voicemail" if plain and "video" not in kinds else None
    return kinds.pop() if len(kinds) == 1 else None


def call_kind_word(row: dict[str, Any]) -> str | None:
    """The value a stored kind was read from, as written: the first of Direction, Type and Status
    that is a word for it whole, else the VideoCall's."""
    kind = call_kind(row)
    if kind is None:
        return None
    words = {"voice": VOICE_WORDS, "video": VIDEO_WORDS, "voicemail": {"voicemail"}}[kind]
    marks = {"voice": {"false", "no"}, "video": {"true", "yes"}, "voicemail": set()}[kind]
    said = [v for v in written(row, "direction", "type", "status") if squeezed(v) in words]
    said += [v for v in written(row, "videocall") if squeezed(v) in marks]
    return said[0].strip()


def message_direction(row: dict[str, Any]) -> str | None:
    """The direction every Direction, Folder and Status states, read together
    (docs/ingest/sides.md, S): "unknown" when one says sent and another received, else the one
    stated, else None."""
    said = set()
    for name in ("direction", "folder", "status"):
        ins, outs = (STATUS_IN, STATUS_OUT) if name == "status" else (MSG_IN, MSG_OUT)
        for v in written(row, name):
            if first_word(v) in ins:
                said.add("incoming")
            elif state_words(v)[:1] == ["outbox"]:
                continue  # it holds what has not been sent
            elif first_word(v) in outs:
                said.add("outgoing")
    if len(said) > 1:
        return "unknown"
    return next(iter(said), None)


def status_alone(row: dict[str, Any]) -> bool:
    """Only the Status states the message's direction (docs/ingest/sides.md, rows M7 and M8)."""
    if any(
        first_word(v) in MSG_IN | MSG_OUT and state_words(v)[:1] != ["outbox"]
        for v in written(row, "direction", "folder")
    ):
        return False
    return any(first_word(v) in STATUS_IN | STATUS_OUT for v in written(row, "status"))


# Row MU of docs/ingest/sides.md, restated from that page: what a Direction, Folder or Status may
# say of a message shown as sent or received
STATES = frozenset(
    {
        "sent", "outgoing", "out", "delivered", "received", "incoming", "inbox", "in", "read",
        "unread", "seen", "unseen", "viewed", "opened", "played", "unknown", "default", "none",
        "message", "messages", "item", "items", "sms", "mms", "rcs", "i", "imessage", "text",
        "texts", "mail", "folder", "and", "by", "to", "from", "all", "recipient",
        "recipients", "device", "phone",
    }
)  # fmt: skip


TYPE_UNSENT = frozenset(
    {
        "draft", "drafts", "unsent", "outbox", "failed", "failure", "pending", "queued", "sending",
        "unsendable", "undelivered", "scheduled",
    }
)  # fmt: skip


def state_words(v: str) -> list[str]:
    spaced = "".join(
        f" {ch}" if ch.isupper() and i and v[i - 1].islower() else ch if ch.isalpha() else " "
        for i, ch in enumerate(v)
    )
    said = f" {' '.join(spaced.lower().split())} "
    for parted, whole in (("out box", "outbox"), ("in box", "inbox"), ("un sent", "unsent")):
        said = said.replace(f" {parted} ", f" {whole} ")  # one word, however a tool parts it
    return said.replace(" sent box ", " sent ").split()


def unsent(row: dict[str, Any], chat: dict[str, Any] | None) -> bool:
    """Row MU: a Direction, Folder or Status that no sent or received message has. A message the
    record shows as received is held only by a word saying it never left the phone."""
    held = False
    stated, o = message_direction(row), sender_owner(row, chat)
    came = stated == "incoming" or (
        stated is None and o != "yes" and (o in ("no", "other") or to_marked_owner(row))
    )
    said = [(v, False) for v in written(row, "direction", "folder", "status")]
    said += [(v, True) for v in written(row, "type", "messagetype")]
    for v, is_type in said:
        words = state_words(v)
        if is_type and not (
            set(words) & TYPE_UNSENT
            or ({"not", "never"} & set(words) and {"sent", "delivered"} & set(words))
        ):
            continue  # a Type names the kind of message too
        if not any(ch.isalnum() for ch in v) or squeezed(v) in ("na", "n/a"):
            continue  # nothing stated
        if words and set(words) <= STATES:
            continue
        never = {"draft", "drafts", "unsent", "outbox"} & set(words) or (
            "sent" in words and {"not", "never"} & set(words)
        )
        held = held or bool(never) or not came
    return held


def _connected(v: str) -> bool:
    s = squeezed(v)
    return s.startswith(CONNECTED_STATUS) and not s.startswith(NOT_PUT_THROUGH)


def call_reading(row: dict[str, Any]) -> tuple[str, bool]:
    """(direction, whether the columns disagree: row C1 of docs/ingest/sides.md)."""
    # every Direction, Type and Status; a label of the network or the device, and a Status of
    # "Unknown", say nothing
    values = [
        v.strip() for v in written(row, "direction", "type") if squeezed(v) not in CALL_LABELS
    ]
    values += [v.strip() for v in written(row, "status") if squeezed(v) != "unknown"]
    values = [v for v in values if squeezed(v) not in CALL_KINDS]
    said = {v: CALL_WORDS.get(first_word(v)) for v in values}
    ins = [v for v in values if said[v] == "incoming"]
    outs = [v for v in values if said[v] == "outgoing"]
    if ins and outs:
        return "unknown", True
    if outs:
        return "outgoing", False
    missed = [
        v for v in values if said[v] == "missed" or (ins and squeezed(v).startswith(NOT_ANSWERED))
    ]
    if missed:
        return ("unknown", True) if any(_connected(v) for v in values) else ("missed", False)
    if ins:
        others = [v for v in values if said[v] != "incoming"]
        if any(squeezed(o).startswith(NOT_PUT_THROUGH) for o in others):
            return "unknown", False
        if any(squeezed(o) not in CONNECTED for o in others):
            return "unknown", False
        return "incoming", False
    return "unknown", False


def call_direction(row: dict[str, Any]) -> str:
    return call_reading(row)[0]


# ---------------------------------------------------------------- records


def is_top_sms(row: dict[str, Any]) -> bool:
    return row.get("model") in ("SMS", "MMS")


def slug(app: str) -> str:
    return re.sub(r"\s+", " ", app).strip()


def message_app(row: dict[str, Any], chat: dict[str, Any] | None) -> str:
    return (
        text(row.get("fields") or {}, "source")
        or (text(chat.get("fields") or {}, "source") if chat else None)
        or ("SMS" if is_top_sms(row) else "unknown")
    )


def account_ident(row: dict[str, Any]) -> str | None:
    """A UserAccount's identifier: its Username, else its first UserID entry's value, else its
    first other entry's (a picture entry is never one)."""
    f = row.get("fields") or {}
    if (u := text(f, "username")) is not None:
        return u
    entries = [e for e in model_list(row, "entries") if not _PICTURE.search(e.get("type") or "")]
    ordered = [e for e in entries if type_key(e.get("type")) == "userid"] + entries
    for e in ordered:
        v = text(e.get("fields") or {}, "value", "identifier", "number", "address")
        if v:
            return v
    return None


class Owners:
    """The phone's own accounts, from the plain rows alone.

    - `accounts`: (app, identifier) of its UserAccount records, known before any record is
      mapped.
    - `first`: (app, identifier) of each party the file marks IsPhoneOwner on a side the
      importer makes an account from (a message's sender or recipients, a call's caller or
      callee), with the place (`order`) of the first record, not a repeat, a listed copy or a
      record whose statements disagree, that does so. The importer decides the directions the
      owner settles once every record is read (docs/ingest/sides.md), so such a mark counts
      wherever it sits in the file.
    - `anywhere`: every identifier, and name ("name:" + name) of a party with none, the file
      marks IsPhoneOwner anywhere, copies, embedded messages and chat participants included,
      in any app: who could be the owner by a mark the importer meets in a way not restated
      here (a name-only party's account, an embedded original, a copy taken back)."""

    def __init__(
        self,
        accounts: set[tuple[str, str]],
        first: dict[tuple[str, str], tuple],
        anywhere: set[str],
        withheld: set[tuple] | None = None,
    ) -> None:
        self.accounts = accounts
        self.first = first
        self.anywhere = anywhere
        # (app slug, sender identifier, owner named) of messages marking their sender not the
        # owner's that the phone contradicts (row M2): their marks are never given
        self.withheld = withheld or set()

    def known(self, item: tuple[str, str]) -> bool:
        """Whether the importer holds this account as the phone's own once every record is
        read (where the marking record sits does not matter)."""
        return item in self.accounts or item in self.first

    def possible(self, p: dict[str, Any]) -> bool:
        """Whether some mark in the file could make this party the owner."""
        if p["owner"]:
            return True
        if p["ident"] is not None:
            return p["ident"] in self.anywhere or any(p["ident"] == i for _a, i in self.accounts)
        return p["name"] is not None and f"name:{p['name']}" in self.anywhere


def _all_parties(m: dict[str, Any]) -> list[dict[str, Any]]:
    """Every party in a model and the models it holds, at any depth."""
    out: list[dict[str, Any]] = []
    for slot in (m.get("models") or {}).values():
        for x in [*(slot.get("many") or []), *(slot.get("one") or [])]:
            if (pt := party(x)) is not None:
                out.append(pt)
            out += _all_parties(x)
    return out


def owners(rows: Any, skip: frozenset[str] = frozenset()) -> Owners:
    """The phone's own accounts, from `rows`: lists of whole plain rows by kind, or anything
    with the same `get` (import_check.Plain.full streams them). `skip`: locators of records
    the importer does not map as records of their own (repeats, listed copies), whose marks it
    never keeps."""
    accounts: set[tuple[str, str]] = set()
    for a in rows.get("accounts", []):
        ident = account_ident(a)
        if ident is not None:
            accounts.add((slug(text(a.get("fields") or {}, "source") or "unknown"), ident))
    first: dict[tuple[str, str], tuple] = {}
    anywhere: set[str] = set()

    def saw(app: str, ps: list[dict[str, Any]], order: tuple) -> None:
        for p in ps:
            if p["owner"] and p["ident"] is not None:
                k = (slug(app), p["ident"])
                if k not in first or order < first[k]:
                    first[k] = order

    def mark(ps: list[dict[str, Any]]) -> None:
        for p in ps:
            if p["owner"]:
                anywhere.add(p["ident"] if p["ident"] is not None else f"name:{p['name']}")

    chats = {c["locator"]: c for c in rows.get("chats", [])}
    deferred: list[tuple[str, dict[str, Any] | None, bool, list[dict[str, Any]], tuple]] = []
    for c in chats.values():
        mark(_all_parties(c))
    for r in rows.get("messages", []):
        mark(_all_parties(r))
        if r["locator"] in skip:
            continue
        chat = chats.get(r["locator"].split("/", 1)[0]) if "/" in r["locator"] else None
        if sides_disagree(r, chat, frozenset(a for a, _i in accounts)):
            continue  # a record that contradicts itself gives no owner mark
        sender, recips, _counterpart = _sides(r, chat)
        app = message_app(r, chat)
        marked = ([sender] if sender else []) + recips + unread_to_owner_members(r, chat)
        if sender_owner(r, chat) == "no":
            # row M2: its marks count only if the sender is no owner the phone's accounts hold,
            # judged once every other mark is read (apply_deferred_owner_marks)
            deferred.append((app, sender, owner_named(r, chat), marked, tuple(r["order"])))
            continue
        saw(app, marked, tuple(r["order"]))
    for r in rows.get("calls", []):
        mark(_all_parties(r))
        if r["locator"] in skip:
            continue
        caller, callee = _call_sides(r, call_direction(r), frozenset(a for a, _i in accounts))
        app = text(r.get("fields") or {}, "source") or "unknown"
        saw(app, [p for p in (caller, callee) if p], tuple(r["order"]))
    # judged at once against every other mark and every waiting one of another group (app,
    # sender, owner named), as apply_deferred_owner_marks: the order never matters
    account_apps = {a for a, _i in accounts}

    def key(app: str, sender: dict[str, Any] | None, named: bool) -> tuple:
        return (slug(app), sender["ident"] if sender else None, named)

    giving: dict[tuple[str, str], set[tuple]] = {}
    for app, sender, named, marked, _o in deferred:
        for p in marked:
            if p["owner"] and p["ident"] is not None:
                giving.setdefault((slug(app), p["ident"]), set()).add(key(app, sender, named))
    withheld = {
        key(app, sender, named)
        for app, sender, named, _m, _o in deferred
        if sender is not None
        and sender["ident"] is not None
        and (named or slug(app) in account_apps)
        and (
            (slug(app), sender["ident"]) in accounts
            or (slug(app), sender["ident"]) in first
            or bool(giving.get((slug(app), sender["ident"]), set()) - {key(app, sender, named)})
        )
    }
    for app, sender, named, marked, order in deferred:
        if key(app, sender, named) not in withheld:
            saw(app, marked, order)
    return Owners(accounts, first, anywhere, withheld)


# the phone's own messaging: numbers and e-mail addresses are compared as one party written two
# ways there; any other app's identifiers exactly as written
PHONE_APPS = {"native messages", "sms", "mms", "imessage", "messages"}
_RECEIVER_ROLES = {"to", "cc", "bcc"}


def member_key(ident: str, app: str) -> str:
    if app.strip().lower() not in PHONE_APPS:
        return ident
    if "@" in ident:
        return ident.strip().lower()
    if re.fullmatch(r"\+?[\d\s().\-]{7,}", ident.strip()):
        digits = re.sub(r"\D", "", ident)
        plus_one = ident.strip().startswith("+") and len(digits) == 11 and digits[0] == "1"
        return digits[1:] if plus_one else digits
    return ident


def is_sender(member: dict[str, Any], sender: dict[str, Any], app: str) -> bool:
    """Whether a chat member is the message's sender (so not a recipient)."""
    if member["ident"] is not None and sender["ident"] is not None:
        return member_key(member["ident"], app) == member_key(sender["ident"], app)
    if member["ident"] is None and sender["ident"] is None:
        return plain(member["name"]) == plain(sender["name"])
    return False


_FALSE = {"false", "0", "no"}


def _mark(m: dict[str, Any]) -> bool | None:
    """A model's IsPhoneOwner: True, False, or None when not said."""
    v = (text(m.get("fields") or {}, "isphoneowner") or "").lower()
    return True if v in _TRUE else False if v in _FALSE else None


def _roled(row: dict[str, Any], roles: set[str]) -> list[dict[str, Any]]:
    """Models of the record's Parties (a top-level SMS or MMS also Participants) with a role."""
    roled_in = ("parties", "participants") if is_top_sms(row) else ("parties",)
    return [m for m in model_list(row, *roled_in)
            if (text(m.get("fields") or {}, "role") or "").lower() in roles]  # fmt: skip


def sender_owner(row: dict[str, Any], chat: dict[str, Any] | None) -> str | None:
    """O of docs/ingest/sides.md: "yes", "no", "other", "both" or None. The marks of every
    From model (and Parties with role From), even one naming no one (with a sender named by an
    identifier, only a From naming it, or the one From naming none); then those on the sender's
    identifier across the record's own From, To and Parties (a top-level SMS or MMS also
    Participants) and its chat's members. With no mark on the sender (one named only by name
    too), "other" when another identifier there is marked as the owner's, except on
    PHONE_APPS."""
    said: set[bool] = set()
    sender = _sides(row, chat, marks=False)[0]
    app = message_app(row, chat)
    k = member_key(sender["ident"], app) if sender is not None and sender["ident"] else None
    froms = list({id(m): m for m in model_list(row, "from") + _roled(row, {"from"})}.values())
    for m in froms:
        ident = text(m.get("fields") or {}, "identifier")
        # several Froms: only the sender's own (by identifier, or by name when the sender has
        # none) says it
        if len(froms) > 1 and sender is not None:
            if k is not None and (not ident or member_key(ident, app) != k):
                continue
            name = text(m.get("fields") or {}, "name")
            if k is None and (ident or plain(name) != plain(sender.get("name"))):
                continue
        if (v := _mark(m)) is not None:
            said.add(v)
    own = ("from", "to", "parties", "participants") if is_top_sms(row) else (
        "from", "to", "parties")  # fmt: skip
    other_owner = False
    for m in model_list(row, *own) + (model_list(chat, "participants") if chat else []):
        ident = text(m.get("fields") or {}, "identifier")
        if ident is None or k is None or member_key(ident, app) != k:
            other_owner = other_owner or (ident is not None and _mark(m) is True)
            continue
        if (v := _mark(m)) is not None:
            said.add(v)
    # not on the phone's own messaging (PHONE_APPS), where one owner writes from a number and
    # an Apple ID e-mail alike (docs/ingest/sides.md, O)
    if sender is not None and not said and other_owner and app.strip().lower() not in PHONE_APPS:
        return "other"  # an inference: only makes a stated Sent disagree (M4)
    if said == {True, False}:
        return "both"
    return ("yes" if True in said else "no") if said else None


def owner_named(row: dict[str, Any], chat: dict[str, Any] | None) -> bool:
    """A party of the record (a top-level SMS or MMS also its Participants) or a member of its
    chat is marked as the phone's owner (docs/ingest/sides.md, row M12)."""
    own = ("from", "to", "parties", "participants") if is_top_sms(row) else (
        "from", "to", "parties")  # fmt: skip
    models = model_list(row, *own) + (model_list(chat, "participants") if chat else [])
    return any(_mark(m) is True for m in models)


def _senders(row: dict[str, Any]) -> list[dict[str, Any]]:
    """Every party the record names as its sender."""
    return [p for m in model_list(row, "from") + _roled(row, {"from"}) if (p := party(m))]


def sender_also_receiver(row: dict[str, Any], chat: dict[str, Any] | None) -> bool:
    """An identifier a From names is a written To party's (docs/ingest/sides.md, row M3)."""
    app = message_app(row, chat)
    to = parties(row, "to") + [p for m in _roled(row, _RECEIVER_ROLES) if (p := party(m))]
    named = {member_key(p["ident"], app) for p in _senders(row) if p["ident"] is not None}
    return any(p["ident"] is not None and member_key(p["ident"], app) in named for p in to)


def sides_disagree(
    row: dict[str, Any], chat: dict[str, Any] | None, account_apps: frozenset[str] = frozenset()
) -> str | None:
    """Rows M1-M6 of docs/ingest/sides.md: why the message's statements disagree, or None.
    `account_apps`: the apps a UserAccount names the owner on (O No counts in M4 only where
    the owner is known for the app, as in M12)."""
    stated = message_direction(row)
    if stated == "unknown":
        return "direction_columns_disagree"  # M1
    own = ("from", "to", "parties", "participants") if is_top_sms(row) else (
        "from", "to", "parties")  # fmt: skip
    members = model_list(chat, "participants") if chat else []
    froms = _senders(row)
    app = message_app(row, chat)
    if party_twice(model_list(row, *own) + members, app) or two_people(froms, app):
        return "sides_written_twice"  # M1'
    o = sender_owner(row, chat)
    if o == "both":
        return "owner_marks_disagree"  # M2
    if sender_also_receiver(row, chat):
        return "sender_also_receiver"  # M3
    r = to_marked_owner(row)
    no = o == "no" and (owner_named(row, chat) or slug(message_app(row, chat)) in account_apps)
    if stated == "outgoing" and (no or o == "other" or (o is None and r)):
        return "direction_disagrees_with_owner_marks"  # M4, M5
    if stated == "incoming" and o == "yes" and not r:
        return "direction_disagrees_with_owner_marks"  # M6
    return None


def _sides(
    row: dict[str, Any], chat: dict[str, Any] | None, marks: bool = True
) -> tuple[dict[str, Any] | None, list[dict[str, Any]], list[dict[str, Any]]]:
    """A message's sender, recipients (before an SMS counterpart is added) and counterparts.
    `marks`: a member that is the sender gives it the owner's mark, unless the record's owner
    marks disagree."""
    sms = is_top_sms(row)
    senders = parties(row, "from")
    to = parties(row, "to")
    roled_in = ("parties", "participants") if sms else ("parties",)
    written = model_list(row, "to") + [
        m for m in model_list(row, *roled_in)
        if (text(m.get("fields") or {}, "role") or "").lower() in _RECEIVER_ROLES
    ]  # fmt: skip
    to_written = bool(written)
    counterpart: list[dict[str, Any]] = []
    for p in parties(row, *roled_in):
        if p["role"] == "from":
            senders.append(p)
        elif p["role"] in ("to", "cc", "bcc"):
            to.append(p)
        elif sms:
            counterpart.append(p)
    participants = parties(chat, "participants") if chat else []
    sender = next(iter(with_identifier(senders)), None)
    if to:
        recips = list(to)
    elif to_written:
        recips = []  # a To that names no one readable: receivers stated, not known
    elif participants and sender:
        app = message_app(row, chat)
        own = [p for p in participants if any(is_sender(p, s, app) for s in senders)]
        recips = [p for p in participants if all(p is not o for o in own)]
        if marks and any(p["owner"] for p in own if is_sender(p, sender, app)):
            # a member that is the sender and marked as the owner's makes the sender the owner
            # (a record whose marks disagree is decided before this is read: sides_disagree)
            sender = {**sender, "owner": True}
    else:
        recips = []
    return sender, recips, counterpart


def unread_to_owner_members(
    row: dict[str, Any], chat: dict[str, Any] | None
) -> list[dict[str, Any]]:
    """For a record whose written To names no one readable (so its chat's members are not its
    receivers): the members other than the sender marked as the owner's. The importer still
    takes their marks as naming the phone's own accounts."""
    if chat is None or parties(row, "to"):
        return []
    sender, _recips, _c = _sides(row, chat)
    sms = is_top_sms(row)
    roled_in = ("parties", "participants") if sms else ("parties",)
    if any(p["role"] in _RECEIVER_ROLES for p in parties(row, *roled_in)):
        return []
    written = model_list(row, "to") + [
        m for m in model_list(row, *roled_in)
        if (text(m.get("fields") or {}, "role") or "").lower() in _RECEIVER_ROLES
    ]  # fmt: skip
    if not written:
        return []
    app = message_app(row, chat)
    return [p for p in parties(chat, "participants") if p["owner"] and p["ident"] is not None
            and not (sender and is_sender(p, sender, app))]  # fmt: skip


def to_marked_owner(row: dict[str, Any]) -> bool:
    """A To (or a party with a receiver's role) the record writes carries IsPhoneOwner true,
    even one that names no party: the phone received it."""
    sms = is_top_sms(row)
    roled_in = ("parties", "participants") if sms else ("parties",)
    written = model_list(row, "to") + [
        m for m in model_list(row, *roled_in)
        if (text(m.get("fields") or {}, "role") or "").lower() in _RECEIVER_ROLES
    ]  # fmt: skip
    return any(
        (text(m.get("fields") or {}, "isphoneowner") or "").lower() in _TRUE for m in written
    )


def message(
    row: dict[str, Any],
    chat: dict[str, Any] | None,
    own: Owners | None = None,
) -> dict[str, Any]:
    """Expected values of one message (not an embedded one) from its dump row, for a chat's
    message its chat's dump row, and the phone's own accounts (`owners`).

    The direction is the one stated, else the one the owner the importer has met by then makes
    (UserAccount records, this record's marks, marks on earlier records' sides). When those
    leave it unknown but a mark elsewhere could make the sender or a recipient the owner,
    "alternatives" maps each direction the importer may then store (unknown, and outgoing or
    incoming as such a mark allows) to the parties the message should have with it: the check
    accepts any of them and counts the record as weakly checked."""
    m = _message(row, chat, own)
    apps = frozenset(a for a, _i in own.accounts) if own is not None else frozenset()
    if (
        own is None
        or m["direction"] == "outgoing"
        or sides_disagree(row, chat, apps)
        or unsent(row, chat)
    ):
        return m  # M1-M6, MU, or the owner said or known to have sent it
    stated = message_direction(row)
    if stated and not status_alone(row):
        return m  # M9, M10: stated
    if stated == "incoming":
        # M8: also a receiver a mark elsewhere may make a known owner account
        sender, recips, _counterpart = _sides(row, chat)
        if (
            m["direction"] == "unknown"
            and sender_owner(row, chat) not in ("no", "yes")
            and not app_notice(sender)  # M8': whoever received it, unknown
            and any(own.possible(p) for p in recips)
        ):
            m["alternatives"] = {
                "unknown": m["party"],
                "incoming": _message(row, chat, own, force="incoming")["party"],
            }
        return m
    # M7, M12-M14: an owner the importer met another way (a mark elsewhere) may make it the
    # sender's (M11) or, with nothing stated, a receiver's (M13)
    sender, recips, _counterpart = _sides(row, chat)
    alts = {m["direction"]: m["party"]}
    marked_not = stated is None and sender_owner(row, chat) == "no"
    if sender and own.possible(sender):
        if marked_not:
            # marked not the owner's here: never sent by the owner (rows M2, M12, M12'); an
            # owner mark elsewhere can make the two disagree (Claude review on #325)
            if m["direction"] != "unknown":
                alts["unknown"] = {"sender": None, "recipients": []}
        else:
            alts["outgoing"] = _message(row, chat, own, force="outgoing")["party"]
    if (
        stated is None
        and not marked_not  # M12' or M2: unknown whatever else the importer meets
        and m["direction"] == "unknown"
        and sender
        and not app_notice(sender)  # M11': no person sent it
        and any(own.possible(p) for p in recips)
    ):
        alts["incoming"] = _message(row, chat, own, force="incoming")["party"]
    if len(alts) > 1:
        m["alternatives"] = alts
    return m


def app_notice(sender: dict[str, Any] | None) -> bool:
    """Rows M8' and M11': the sender is the app itself, no person: "System Message" or
    "system", as its identifier or, with none, its name."""
    said = (sender["ident"] or sender["name"] or "") if sender else ""
    return said.lower().split() in (["system", "message"], ["system"])


def _withheld(
    own: Owners | None,
    app: str,
    sender: dict[str, Any],
    row: dict[str, Any],
    chat: dict[str, Any] | None,
    is_owner: Any,
) -> bool:
    """Row M2: a sender this record marks not the owner's that the phone holds as the owner's
    (an owner account, or one of the records whose waiting marks were withheld)."""
    if is_owner(sender):
        return True
    key = (slug(app), sender["ident"], owner_named(row, chat))
    return own is not None and key in own.withheld


def _message(
    row: dict[str, Any],
    chat: dict[str, Any] | None,
    own: Owners | None,
    force: str | None = None,
) -> dict[str, Any]:
    """The message table of docs/ingest/sides.md, rows in order (`force`: a direction an
    owner mark elsewhere allows, for `message`'s alternatives)."""
    app = message_app(row, chat)

    def is_owner(p: dict[str, Any]) -> bool:
        if p["owner"]:
            return True
        return own is not None and own.known((slug(app), p["ident"]))

    common = {
        "app": app,
        "text": body_of(row),
        "service": service(row),
        "service_word": service_word(row),
        **time(row, TS),
    }
    apps = frozenset(a for a, _i in own.accounts) if own is not None else frozenset()
    if force is None and sides_disagree(row, chat, apps):
        # M1-M6: the record contradicts itself, so no direction and no side
        return {**common, "direction": "unknown", "party": {"sender": None, "recipients": []}}

    sender, recips, counterpart = _sides(row, chat)
    if force is None and unsent(row, chat):  # MU: no direction, no sender, receivers as written
        ids = sorted({account(p) for p in recips})
        return {**common, "direction": "unknown", "party": {"sender": None, "recipients": ids}}
    stated = message_direction(row)
    o = sender_owner(row, chat)
    r = to_marked_owner(row)
    unsettled = "unknown" if own is not None else NOT_CHECKED
    direction: str
    if force:
        direction = force
    elif stated and status_alone(row):
        if stated == "outgoing":  # M7 unless the owner is said or known to have sent it
            # one this record marks not the owner's is never sent by the owner, whatever another
            # record marks (M7, as M2)
            known = o == "yes" or bool(o != "no" and sender and is_owner(sender))
            direction = "outgoing" if known else "unknown" if o == "no" else unsettled
        elif app_notice(sender) and not (
            sender and _withheld(own, app, sender, row, chat, is_owner)
        ):  # M8': a notice's marks are no second word for its Status
            direction = "unknown"
        elif o == "no":  # M8 unless marked not the owner's where the owner is known (M12)
            known_for_app = owner_named(row, chat) or (
                own is not None and any(a == slug(app) for a, _i in own.accounts)
            )
            if known_for_app and sender and _withheld(own, app, sender, row, chat, is_owner):
                # the phone holds the sender as the owner's: the two disagree (M2)
                return {**common, "direction": "unknown",
                        "party": {"sender": None, "recipients": []}}  # fmt: skip
            direction = "incoming" if known_for_app else "unknown"
        elif r:  # the To carries the owner's mark
            direction = "incoming"
        elif not (o == "yes" or (sender and is_owner(sender))) and any(is_owner(p) for p in recips):
            direction = "incoming"  # a known owner account receives it (Claude review, #325)
        else:
            direction = "unknown"
    elif stated:
        direction = stated  # M9, M10
    elif o == "no" and not (
        owner_named(row, chat)
        or (own is not None and any(a == slug(app) for a, _i in own.accounts))
    ):
        # M12 needs the owner known for the app: a tool may mark every party it has not
        # identified false (overseer on #325), so otherwise unknown (M14), sides as written
        direction = "unknown" if own is not None else NOT_CHECKED
    elif o == "no" and sender and _withheld(own, app, sender, row, chat, is_owner):
        # marked not the owner's here, held as the owner's by the phone's accounts: the two
        # disagree, so no direction and no side (Claude review on #325)
        return {**common, "direction": "unknown", "party": {"sender": None, "recipients": []}}
    elif o == "yes" or (sender and is_owner(sender)):
        direction = "outgoing"  # M11
    elif app_notice(sender):
        direction = "unknown" if own is not None else NOT_CHECKED  # M11'
    elif o == "no":
        # M12; without the owner's accounts, a sender that may be a known owner is M11's
        direction = "incoming" if own is not None or not sender else NOT_CHECKED
    elif sender and (r or any(is_owner(p) for p in recips)):
        direction = "incoming"  # M13
    else:
        direction = unsettled  # M14: with the owner's accounts known, unknown

    party_value: Any
    sender_id = account(sender) if sender else None
    recip_ids = [account(p) for p in recips]
    other = [p for p in counterpart if not p["owner"]]
    if other and direction == NOT_CHECKED:
        party_value = NOT_CHECKED  # where the counterpart goes depends on the direction
    else:
        if other:
            if direction == "outgoing":
                recip_ids.append(account(other[0]))
            elif direction == "incoming" and sender_id is None:
                sender_id = account(other[0])
        party_value = {"sender": sender_id, "recipients": sorted(set(recip_ids))}
    return {**common, "direction": direction, "party": party_value}


def copy_key(ident: str | None) -> str | None:
    """An identifier as a held-twice copy is matched (docs/ingest/ufdr_check.md): an e-mail in
    lower case; a phone number by its digits, the 1 dropped from one written + and 11 digits
    starting 1; anything else as written. (The importer does this on SMS and native apps only;
    here on every app, which can only accept more pairs, never fail one it made.)"""
    if ident is None:
        return None
    if "@" in ident:
        return ident.strip().lower()
    if re.fullmatch(r"\+?[\d\s().-]+", ident.strip()):
        digits = re.sub(r"\D", "", ident)
        plus_one = ident.strip().startswith("+") and len(digits) == 11 and digits[0] == "1"
        return digits[1:] if plus_one else digits
    return ident


def state_written(row: dict[str, Any]) -> str | None:
    """The record's state as written: an attribute that is not empty, else a field."""
    attrs = row.get("attrs") or {}
    if state := attrs.get("deleted_state") or attrs.get("deleted"):
        return state
    return text(row.get("fields") or {}, "deleted_state", "deletedstate", "recordstatus")


def record_state(row: dict[str, Any]) -> str | None:
    """The same as compared: stripped, lower case."""
    state = state_written(row)
    return None if state is None else state.strip().lower()


STATE_YES = {"deleted", "trash", "yes", "y", "true", "1"}
STATE_NO = {"intact", "active", "no", "n", "false", "0"}


def state(row: dict[str, Any]) -> int | None:
    """What the package says of the record's state, as stored: 1, 0, or None when it does not
    say one of the two."""
    said = " ".join((record_state(row) or "").split())
    return 1 if said in STATE_YES else 0 if said in STATE_NO else None


# ---------------------------------------------------------------- threads, attachments, marks

CHAT_ID = ("id", "chatid", "threadid", "identifier")
CHAT_NAME = ("name", "title")
FILE_NAME = ("filename", "name", "file name")
FILE_TYPE = ("contenttype", "mimetype", "content type")
FILE_PATH = ("attachment_extracted_path", "localpath", "local path", "extractedpath", "path")
_FORWARDED = re.compile(r"\b(?:auto-?)?forward(?:ed)?\b", re.IGNORECASE)


def party_text(p: dict[str, Any]) -> str:
    return " ".join(x for x in (p["ident"], p["name"]) if x)


def _named(p: dict[str, Any]) -> str:
    return p["ident"] if p["ident"] is not None else f"name:{p['name']}"


def _written_sides(
    row: dict[str, Any],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    """Every sender and receiver the record writes, and a top-level SMS's parties of no role."""
    senders, to = parties(row, "from"), parties(row, "to")
    other = []
    for p in parties(row, *(("parties", "participants") if is_top_sms(row) else ("parties",))):
        if p["role"] == "from":
            senders.append(p)
        elif p["role"] in _RECEIVER_ROLES:
            to.append(p)
        elif is_top_sms(row):
            other.append(p)
    return with_identifier(senders), to, other


def _each_once(people: list[dict[str, Any]], app: str) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for p in people:
        if not any(
            (p["ident"] is None) == (q["ident"] is None) and not two_people([p, q], app)
            for q in out
        ):
            out.append(p)
    return out


def thread(
    row: dict[str, Any], chat: dict[str, Any] | None, direction: str
) -> dict[str, str | None]:
    """The thread a message stored with `direction` sits in: its app, chat key and title, and the
    scope a party known only by name is kept apart in (the chat; for a top-level SMS its own
    record)."""
    app, loc = message_app(row, chat), row["locator"]
    senders, to, other = _written_sides(row)
    if is_top_sms(row):
        counterparts = [p for p in other if not p["owner"]]
        if not other:
            sent, received = ([p for p in ps if not p["owner"]] for ps in (to, senders))
            counterparts = sent if direction == "outgoing" else received
            if not counterparts and direction != "incoming":
                counterparts = sent
        if not counterparts:
            key = f"row:{loc}"
        elif counterparts[0]["ident"] is None:
            key = f"sms:row:{loc}"
        else:
            key = "sms:" + counterparts[0]["ident"]
        return {"app": app, "key": key, "title": None, "scope": f"row:{loc}"}
    members = parties(chat, "participants") if chat else []
    chat_fields = (chat.get("fields") or {}) if chat else {}
    title = text(chat_fields, *CHAT_NAME) or "\n".join(party_text(p) for p in members) or None
    key = text(chat_fields, *CHAT_ID) or ""
    if not key and not members and chat is not None and chat.get("locator"):
        key = f"chat_record:{chat['locator']}"
    if not key:
        known = [[p for p in senders if p[k] is not None] for k in ("ident", "name")]
        if not any(two_people(ps, app) for ps in known):
            senders = senders[:1]
        people = members or [*_each_once(senders, app), *_each_once(to, app)]
        ids = sorted({_named(p) for p in people})
        key = "participants:" + "|".join(ids) if ids else f"row:{loc}"
    return {"app": app, "key": key, "title": title, "scope": key}


def attachments(row: dict[str, Any], files: dict[str, str | None]) -> list[dict[str, Any]]:
    """Each attachment that names a file, in order: its name, type, and path in the package.
    `files`: a tagged file's id to its Local Path, None when the package gives it two."""
    out = []
    for a in model_list(row, "attachments", "attachment"):
        f = a.get("fields") or {}
        path = text(f, *FILE_PATH) or files.get((a.get("attrs") or {}).get("file_id") or "")
        name = text(f, *FILE_NAME) or (PurePosixPath(path.replace("\\", "/")).name if path else "")
        name = " ".join(name.splitlines()).strip()
        if name:
            out.append({"name": name, "type": text(f, *FILE_TYPE), "path": path})
    return out


def _forward_data(row: dict[str, Any]) -> list[dict[str, Any]]:
    extra = model_list(row, "messageextradata")
    return [x for x in extra if type_key(x.get("type")) == "forwardedmessagedata"]


def says_forwarded(row: dict[str, Any]) -> bool:
    if _forward_data(row):
        return True
    said = [*(row.get("labels") or []), *written(row, "label")]
    for x in model_list(row, "messageextradata"):
        said += [text(x.get("fields") or {}, "label") or "", *(x.get("labels") or [])]
    return any(_FORWARDED.search(v) for v in said)


def _one_author(rows: list[dict[str, Any]], data: list[dict[str, Any]]) -> str | None:
    said = {party_text(p) for r in rows for p in parties(r, "from")}
    said |= {party_text(p) for x in data for p in parties(x, "originalsender")}
    said -= {""}
    return said.pop() if len(said) == 1 else None


def marks(row: dict[str, Any], embedded: bool) -> dict[str, Any]:
    """What is stored beside the message: `forwarded` and the original author; nothing else."""
    out = dict.fromkeys(("forwarded", "forwarded_from_raw", "sender_raw", "lang", "bookmarked"))
    inner = [row] if embedded else model_list(row, "embeddedinstantmessage")
    if embedded or says_forwarded(row):
        out["forwarded"] = 1
        if not any(says_forwarded(r) for r in inner):
            out["forwarded_from_raw"] = _one_author(inner, [] if embedded else _forward_data(row))
    return out


# ---------------------------------------------------------------- two records under one model id


def _original(m: dict[str, Any]) -> list[Any]:
    """What a message embedded in another says, as docs/ingest/ufdr.md compares a copy with its
    holder: every field the importer reads, as written, and nothing it does not read."""
    f = m.get("fields") or {}

    def people(ps: list[dict[str, Any]], role: bool = False) -> list[tuple[Any, ...]]:
        return [
            (*([p["role"]] if role else []), p["ident"], p["name"], p["owner"], p["not_owner"])
            for p in ps
        ]

    listed = parties(m, "parties", "participants")
    holders = ("from", "to", "parties", "participants")
    to = [*parties(m, "to"), *(p for p in listed if p["role"] in _RECEIVER_ROLES)]
    carved, unsure = _recovery_marks(m)
    return [
        m.get("type"),
        raw(f, "source"),
        # a text or a time of blanks alone is one that says so, unlike one left out
        *(_each_as_written(m, *names) or [raw(f, *names)] for names in (BODY, TS)),
        [raw(f, n) for n in ("direction", "folder", "status")],
        service_said(m),
        people([*parties(m, "from"), *(p for p in listed if p["role"] == "from")]),
        sorted(people(to), key=repr),
        people([p for p in listed if p["role"] not in _RECEIVER_ROLES | {"from"}], role=True),
        # a party that names no one still says whose side is the owner's
        [
            (side, raw(x.get("fields") or {}, "role"), raw(x.get("fields") or {}, "isphoneowner"))
            for side in holders
            for x in model_list(m, side)
            if party(x) is None
        ],
        state_written(m),
        sorted(
            (
                raw(a.get("fields") or {}, *FILE_NAME) or "",
                raw(a.get("fields") or {}, *FILE_TYPE) or "",
            )
            for a in model_list(m, "attachments", "attachment")
        ),
        says_forwarded(m),
        [_original(e) for e in model_list(m, "embeddedinstantmessage")],
        (carved, unsure),
        sorted(
            (key(n), v[1:])
            for x in (m, *model_list(m, *holders))
            for n in x.get("further") or {}
            if len(v := _each_as_written(x, key(n))) > 1
        ),
    ]


def _each_as_written(m: dict[str, Any], *names: str) -> list[str]:
    """Each value of these fields once: two that differ only in the spaces at their ends are one."""
    one: dict[str, str] = {}
    for v in written(m, *names):
        one.setdefault(v.strip(), v)
    return list(one.values())


def _recovery_marks(row: dict[str, Any]) -> tuple[bool, bool]:
    """Whether the record says it was carved, and whether its decoding confidence is not High."""
    attrs = {k.lower(): (v or "").strip().lower() for k, v in (row.get("attrs") or {}).items()}
    carved = [attrs.get("carved"), attrs.get("iscarved"),
              (text(row.get("fields") or {}, "carved", "iscarved") or "").lower()]  # fmt: skip
    return bool({*carved} & (_TRUE | {"carved"})), attrs.get(
        "decoding_confidence", "high"
    ) != "high"


def says(row: dict[str, Any], chat: dict[str, Any] | None) -> dict[str, Any]:
    """What a message or call says, as docs/ingest/ufdr.md compares two under one model id: as
    written, each entry empty where the record leaves it out."""
    called = row["locator"].startswith("Call[")

    def people(ps: list[dict[str, Any]]) -> frozenset[str]:
        return frozenset(p["ident"] or p["name"] for p in ps)

    others = parties(row, "parties", "participants")
    to = [*parties(row, "to"), *(p for p in others if p["role"] in _RECEIVER_ROLES)]
    senders = [*parties(row, "from"), *(p for p in others if p["role"] == "from")]
    rest = [p for p in others if p["role"] not in _RECEIVER_ROLES | {"from"}]

    def each(*names: str, of: dict[str, Any] = row) -> list[str]:
        return list(dict.fromkeys(v.strip() for v in written(of, *names)))

    return {
        "record": "call" if called else "message",
        "app": text(row.get("fields") or {}, "source")
        or (text(chat.get("fields") or {}, "source") if chat else None),
        "words": each(*BODY),
        "time": each(*(CALL_TS if called else TS)),
        **{n: each(n) for n in ("direction", "folder", "status", "duration", "videocall")},
        "type": each("type", "messagetype"),
        "sender": people(senders),
        "others": people(rest),
        "owner marks": frozenset(
            (side, p["owner"])
            for side, ps in (("from", senders), ("to", to), ("", rest))
            for p in ps if p["owner"] or p["not_owner"]),
        "state": record_state(row),
        "attachments": sorted(
            (raw(a.get("fields") or {}, *FILE_NAME) or "",
             raw(a.get("fields") or {}, *FILE_TYPE) or "")
            for a in model_list(row, "attachments", "attachment")),
        "forwarded": says_forwarded(row),
        "original": [_original(e) for e in model_list(row, "embeddedinstantmessage")],
        "recovered": any(_recovery_marks(row)),
        "written again": [
            (key(n), v[1:])
            for m in (row, *model_list(row, "from", "to", "parties", "participants"))
            for n in (m.get("further") or {}) if len(v := each(n, of=m)) > 1],
        "to": people(to),
        "members": people(parties(chat, "participants")) if chat else frozenset(),
    }  # fmt: skip


def says_more(first: dict[str, Any], second: dict[str, Any]) -> list[str]:
    """What the second record says that the first does not. One left out says nothing, naming
    fewer people says nothing more, and a chat's message that names no receiver went to the
    chat's members."""
    more = [
        k for k, v in second.items()
        if k not in ("to", "members") and v
        and not (v <= first[k] if isinstance(v, frozenset) else v == first[k])
    ]  # fmt: skip
    if not second["to"] <= (first["to"] or first["members"]):
        more.append("to")
    if second["members"] and second["members"] != first["members"]:
        more.append("members")
    return more


def named_parties(m: dict[str, Any]) -> list[tuple[str, str]]:
    """(identifier, name) of every party in a record that has both."""
    return [(p["ident"], p["name"]) for p in _all_parties(m) if p["ident"] and p["name"]]


def names_beside(row: dict[str, Any], chat: dict[str, Any] | None, ident: str) -> set[str | None]:
    """Every name the record, or its chat, writes beside this identifier, and None when it
    also writes it with no name."""
    return {p["name"] for m in (row, chat or {}) for p in _all_parties(m) if p["ident"] == ident}


def names_alone(row: dict[str, Any], chat: dict[str, Any] | None) -> set[str | None]:
    """The names the record, or its chat, writes for a party with no identifier."""
    return {p["name"] for m in (row, chat or {}) for p in _all_parties(m) if p["ident"] is None}


def _call_parties(
    row: dict[str, Any], direction: str | None = None
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    """A call's callers (From, Parties with role From), callees (To, Parties with role To) and
    parties with no From or To role. Where only a further field names a side, and by a name
    alone, the call is read by the last fields only."""

    def not_known(side: list[dict[str, Any]], others: list[dict[str, Any]]) -> bool:
        by_name = {plain(p["name"]) for p in side if p["ident"] is not None}
        return bool(side) and not any(p["read_first"] for p in side) and any(
            p["ident"] is None and not p["owner"] and plain(p["name"]) not in by_name
            for p in side + others
        )  # fmt: skip

    frm, to, unroled = _places(row, direction, False)
    # those with no role that no side holds: which one they are on is not said
    others = [p for p in unroled if not p["owner"] and not any(p is q for q in frm + to)]
    if any(not_known(side, others) for side in ([frm, to] if frm or to else [others])):
        frm, to, unroled = _places(row, direction, True)
    return with_identifier(frm), with_identifier(to), unroled


def _places(
    row: dict[str, Any], direction: str | None, last_only: bool
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    frm, to, both = (
        [p for p in last_field_first(row, side) if p["read_first"] or not last_only]
        for side in ("from", "to", "parties")
    )
    columns = any(p["read_first"] for p in frm + to)
    frm += [p for p in both if p["role"] == "from"]
    to += [p for p in both if p["role"] == "to"]
    unroled = [p for p in both if p["role"] not in ("from", "to")]
    lead = [p for p in both if p["read_first"]]
    if (frm or to) and lead and not columns and not any(p["role"] in ("from", "to") for p in lead):
        # the last Parties field gives no role and another does: it is read as if alone (C8-C11)
        mine, theirs = [p for p in lead if p["owner"]], [p for p in lead if not p["owner"]]
        if direction == "outgoing":
            frm, to = [*mine, *frm], [*theirs, *to]
        elif direction in ("incoming", "missed"):
            frm, to = [*theirs, *frm], [*mine, *to]
        else:  # no direction says which side they are on: none is stored
            frm, to = [], []
    return frm, to, unroled


def call_app(row: dict[str, Any]) -> str:
    """The app a call's parties are compared as: a phone call names none, and its numbers are
    compared as the phone's own texts compare them."""
    app = text(row.get("fields") or {}, "source") or "unknown"
    return "sms" if app.strip().lower() in ("unknown", "phone") else app


def call_sides_disagree(
    row: dict[str, Any], account_apps: frozenset[str] = frozenset()
) -> str | None:
    """Rows C1-C6 of docs/ingest/sides.md: why the call's statements disagree, or None.
    `account_apps`: the apps a UserAccount names the owner on. A party marked not the owner's
    says so only where the owner is known for the call's app (a party of the call marked the
    owner's, or such an account), as for messages (row M12)."""
    f = row.get("fields") or {}
    direction, columns = call_reading(row)
    if columns:
        return "direction_columns_disagree"  # C1
    frm, to, unroled = _call_parties(row, direction)
    numbers = call_app(row)
    both = model_list(row, "from", "to", "parties")
    if party_twice(both, numbers) or (direction == "outgoing" and two_people(frm, numbers)):
        return "sides_written_twice"  # C1'
    if any(owner_and_not(side, numbers) for side in (frm, to, unroled)):
        return "sides_written_twice"  # C1': one party, marked true and false
    known = any(p["owner"] for p in frm + to + unroled) or (
        slug(text(f, "source") or "unknown") in account_apps
    )
    if any(p["owner"] for p in frm) and any(p["owner"] for p in to):
        return "owner_marks_disagree"  # C2
    if not frm and not to and len({account(p) for p in unroled if p["owner"]}) > 1:
        return "owner_marks_disagree"  # C3
    if frm and to and to[0]["ident"] is not None and to[0]["ident"] == frm[0]["ident"]:
        return "one_party_both_sides"  # C4
    if direction in ("incoming", "missed") and (
        any(p["owner"] for p in frm) or (known and to and all(p["not_owner"] for p in to))
    ):
        return "direction_disagrees_with_owner_marks"  # C5
    if direction == "outgoing" and (
        any(p["owner"] for p in to) or (known and frm and all(p["not_owner"] for p in frm))
    ):
        return "direction_disagrees_with_owner_marks"  # C6
    return None


def _call_sides(
    row: dict[str, Any], direction: str, account_apps: frozenset[str] = frozenset()
) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    """Caller and callee by rows C7-C13 (none on a call rows C1-C6 decide)."""
    if call_sides_disagree(row, account_apps):
        return None, None

    def only(side: list[dict[str, Any]]) -> dict[str, Any] | None:
        """C13: of a side that names several, the first."""
        return side[0] if side else None

    frm, to, unroled = _call_parties(row, direction)
    if frm or to or not unroled:
        return only(frm), only(to)  # C7
    owners = [p for p in unroled if p["owner"]]
    others = [p for p in unroled if not p["owner"]]
    if direction == "outgoing":
        return only(owners), only(others)  # C8, C10
    if direction in ("incoming", "missed"):
        return only(others), only(owners)  # C9, C11
    return None, None  # C12


def call(row: dict[str, Any], own: Owners | None = None) -> dict[str, Any]:
    f = row.get("fields") or {}
    apps = frozenset(a for a, _i in own.accounts) if own is not None else frozenset()
    direction = "unknown" if call_sides_disagree(row, apps) else call_direction(row)
    caller, callee = _call_sides(row, direction, apps)
    return {
        "app": text(f, "source") or "unknown",
        "direction": direction,
        "party": {
            "caller": account(caller) if caller else None,
            "callee": account(callee) if callee else None,
        },
        "duration": duration(row),
        "kind": call_kind(row),
        "kind_word": call_kind_word(row),
        **time(row, CALL_TS),
    }


def contact(row: dict[str, Any]) -> dict[str, Any]:
    idents: list[str] = []
    for e in model_list(row, "entries"):
        if _PICTURE.search(e.get("type") or ""):
            continue
        v = text(e.get("fields") or {}, "value", "identifier", "number", "address")
        if v and v not in idents:
            idents.append(v)
    return {"name": text(row.get("fields") or {}, "name"), "identifiers": idents or [""]}
