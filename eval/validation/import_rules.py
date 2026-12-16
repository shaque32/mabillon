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
  with no value is passed over, and of a field written twice the first with a value counts.
  Of a model field written twice, the last multiModelField counts, and the last modelField
  holding a model; a name's models are its multiModelField's, then its modelField's.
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
  - Message sender: the first party of From, then of Parties with role From (a top-level SMS or
    MMS also reads Participants). Recipients: To and Parties with role To, Cc or Bcc. When the
    record has such a model but none is a party (a To that is only IsPhoneOwner, with no
    Identifier or Name), it has no recipients. When it has none at all, a chat message's
    recipients are the chat's Participants other than the sender: a member is the sender when
    both have an Identifier and the two are the same (on the phone's own messaging, PHONE_APPS,
    a number by its digits with the 1 of a +1 eleven-digit number dropped, an e-mail in lower
    case), or when neither has one and their Names are the same. A top-level SMS or MMS with a
    party of no role (the counterpart):
    the first such party not marked IsPhoneOwner is a recipient of an outgoing message and the
    sender of an incoming one that names none.
  - Call: caller = first party of From, then Parties with role From; callee = first of To, then
    Parties with role To. A call with neither, but with parties of any other role, gives them to
    the caller side when the call is incoming or missed and to the callee side when outgoing;
    with no direction, to neither.
- direction (message): the first of Direction, Folder, Status whose first word (lower case)
  states one: incoming, received, inbox, in / outgoing, sent, outbox, out (for Status only
  received, incoming / sent, outgoing). A message's Type is not read for its direction (its
  Type is the kind of message, Sms or Mms). Else outgoing when the sender is the phone's owner,
  incoming when there is a sender and a recipient is the owner, else unknown (also unknown,
  with no alternative, when the record's parties and its chat's Participants mark the sender's
  Identifier IsPhoneOwner both true and false), with the owner
  as the importer has met it by this record (Owners): a UserAccount's app and identifier (its
  Username, else its first UserID entry, else its first other entry), a party this record marks
  IsPhoneOwner, or one an earlier record marks on a sender, recipient, caller or callee side.
  When that leaves it unknown but a mark elsewhere in the file could make a side the owner, each
  direction such a mark allows is accepted, and the record counted as weakly checked. Without
  `owners`, a direction only other records could settle is not checked.
- direction (call): Direction, Type and Status read together; a call kind (Voice, Video,
  FaceTime Audio...: CALL_KINDS) is skipped. A first word incoming or received states incoming,
  outgoing, dialed or dialled outgoing, missed missed. Outgoing beside incoming: unknown.
  Outgoing: outgoing. Missed, or incoming beside a value starting (spaces, dashes and
  underscores removed) missed, rejected, declined, notestablished, unanswered, notanswered or
  noanswer: missed, unless a value starts established, answered, connected or accepted (and not
  answeredelsewhere or answeredexternally): unknown. Incoming beside blocked, voicemail,
  answeredelsewhere or answeredexternally: unknown. Incoming beside any value other than
  incoming, received, established, answered, connected or accepted: unknown. Incoming: incoming.
  Nothing stated: unknown.
- duration (call): Duration stripped; blank or absent is None (never 0); whole seconds; or
  [d.]hh:mm:ss[.fff] with the fraction dropped; anything else None.
- contact: its Name (stripped), and one row per identifier: each Entries model's first non-blank
  Value, Identifier, Number or Address (stripped), first seen first, skipping an entry whose
  model type names a picture or photo; a contact with none has one row with "".
"""

from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta, timezone
from typing import Any

NOT_CHECKED = "not checked"

TS = ("timestamp", "datetime")
CALL_TS = (*TS, "starttime")
BODY = ("body", "text", "message", "content")
_TRUE = {"true", "1", "yes"}
_PICTURE = re.compile(r"picture|photo", re.IGNORECASE)

MSG_IN = {"incoming", "received", "inbox", "in"}
MSG_OUT = {"outgoing", "sent", "outbox", "out"}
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
    many: dict[str, list[dict[str, Any]]] = {}
    one: dict[str, dict[str, Any]] = {}
    for n, slot in (row.get("models") or {}).items():
        if slot.get("many") is not None:
            many[key(n)] = slot["many"]
        if slot.get("one") is not None:
            one[key(n)] = slot["one"]
    out: list[dict[str, Any]] = []
    for n in names:
        out += many.get(n, [])
        if n in one:
            out.append(one[n])
    return out


def party(m: dict[str, Any]) -> dict[str, Any] | None:
    f = m.get("fields") or {}
    ident, name = text(f, "identifier"), text(f, "name")
    if ident is None and name is None:
        return None
    return {
        "ident": ident,
        "name": name,
        "owner": (text(f, "isphoneowner") or "").lower() in _TRUE,
        "role": (text(f, "role") or "").lower(),
    }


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


def time(fields: dict[str, Any], names: tuple[str, ...]) -> dict[str, Any]:
    """ts_raw, and ts_utc (an aware datetime) and ts_offset_min or NOT_CHECKED."""
    value = raw(fields, *names)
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


def duration(fields: dict[str, Any]) -> int | None:
    t = text(fields, "duration")
    if t is None:
        return None
    if re.fullmatch(r"\d+", t):
        return int(t)
    m = _SPAN.fullmatch(t)
    if not m:
        return None
    d, h, mi, s = m.groups()
    return int(d or 0) * 86400 + int(h) * 3600 + int(mi) * 60 + int(s)


def message_direction(fields: dict[str, Any]) -> str | None:
    """The direction the record states, or None."""
    for name in ("direction", "folder", "status"):
        v = text(fields, name)
        if v is None:
            continue
        w = first_word(v)
        ins, outs = (STATUS_IN, STATUS_OUT) if name == "status" else (MSG_IN, MSG_OUT)
        if w in ins:
            return "incoming"
        if w in outs:
            return "outgoing"
    return None


def _connected(v: str) -> bool:
    s = squeezed(v)
    return s.startswith(CONNECTED_STATUS) and not s.startswith(NOT_PUT_THROUGH)


def call_direction(fields: dict[str, Any]) -> str:
    values = [v for n in ("direction", "type", "status") if (v := text(fields, n)) is not None]
    values = [v for v in values if squeezed(v) not in CALL_KINDS]
    said = {v: CALL_WORDS.get(first_word(v)) for v in values}
    ins = [v for v in values if said[v] == "incoming"]
    outs = [v for v in values if said[v] == "outgoing"]
    if ins and outs:
        return "unknown"
    if outs:
        return "outgoing"
    missed = [
        v for v in values if said[v] == "missed" or (ins and squeezed(v).startswith(NOT_ANSWERED))
    ]
    if missed:
        return "unknown" if any(_connected(v) for v in values) else "missed"
    if ins:
        others = [v for v in values if said[v] != "incoming"]
        if any(squeezed(o).startswith(NOT_PUT_THROUGH) for o in others):
            return "unknown"
        if any(squeezed(o) not in CONNECTED for o in others):
            return "unknown"
        return "incoming"
    return "unknown"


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
      callee), with the place (`order`) of the first record, not a repeat or a listed copy,
      that does so: from there on the importer knows it.
    - `anywhere`: every identifier, and name ("name:" + name) of a party with none, the file
      marks IsPhoneOwner anywhere, copies, embedded messages and chat participants included,
      in any app: who could be the owner by a mark the importer meets in a way not restated
      here (a name-only party's account, an embedded original, a copy taken back)."""

    def __init__(
        self,
        accounts: set[tuple[str, str]],
        first: dict[tuple[str, str], tuple],
        anywhere: set[str],
    ) -> None:
        self.accounts = accounts
        self.first = first
        self.anywhere = anywhere

    def known_before(self, item: tuple[str, str], order: tuple) -> bool:
        """Whether the importer has met this owner before the record at `order`."""
        if item in self.accounts:
            return True
        at = self.first.get(item)
        return at is not None and at < order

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
        for x in [*(slot.get("many") or []), *([slot["one"]] if slot.get("one") else [])]:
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
    for c in chats.values():
        mark(_all_parties(c))
    for r in rows.get("messages", []):
        mark(_all_parties(r))
        if r["locator"] in skip:
            continue
        chat = chats.get(r["locator"].split("/", 1)[0]) if "/" in r["locator"] else None
        sender, recips, _counterpart = _sides(r, chat)
        app = message_app(r, chat)
        saw(app, ([sender] if sender else []) + recips + unread_to_owner_members(r, chat),
            tuple(r["order"]))  # fmt: skip
    for r in rows.get("calls", []):
        mark(_all_parties(r))
        if r["locator"] in skip:
            continue
        caller, callee = _call_sides(r, call_direction(r.get("fields") or {}))
        app = text(r.get("fields") or {}, "source") or "unknown"
        saw(app, [p for p in (caller, callee) if p], tuple(r["order"]))
    return Owners(accounts, first, anywhere)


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
        return member["name"] == sender["name"]
    return False


def owner_marks_disagree(row: dict[str, Any], chat: dict[str, Any] | None) -> bool:
    """The sender's Identifier marked IsPhoneOwner true and false across the record's From, To
    and Parties (a top-level SMS or MMS also its Participants) and its chat's Participants."""
    sender = _sides(row, chat, marks=False)[0]
    if sender is None or sender["ident"] is None:
        return False
    app = message_app(row, chat)
    key = member_key(sender["ident"], app)
    said = set()
    own = (
        ("from", "to", "parties", "participants") if is_top_sms(row) else ("from", "to", "parties")
    )
    models = model_list(row, *own)
    models += model_list(chat, "participants") if chat else []
    for m in models:
        f = m.get("fields") or {}
        ident = text(f, "identifier")
        if ident is None or member_key(ident, app) != key:
            continue
        mark = (text(f, "isphoneowner") or "").lower()
        if mark in _TRUE:
            said.add(True)
        elif mark in {"false", "0", "no"}:
            said.add(False)
    return said == {True, False}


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
    sender = senders[0] if senders else None
    if to:
        recips = list(to)
    elif to_written:
        recips = []  # a To that names no one readable: receivers stated, not known
    elif participants and sender:
        app = message_app(row, chat)
        recips = [p for p in participants if not is_sender(p, sender, app)]
        if (
            marks
            and any(p["owner"] for p in participants if is_sender(p, sender, app))
            and not owner_marks_disagree(row, chat)
        ):
            # a member that is the sender and marked as the owner's makes the sender the owner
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
    if own is None or m["direction"] != "unknown" or owner_marks_disagree(row, chat):
        return m
    sender, recips, _counterpart = _sides(row, chat)
    alts = {"unknown": m["party"]}
    if sender and own.possible(sender):
        alts["outgoing"] = _message(row, chat, own, force="outgoing")["party"]
    if sender and any(own.possible(p) for p in recips):
        alts["incoming"] = _message(row, chat, own, force="incoming")["party"]
    if len(alts) > 1:
        m["alternatives"] = alts
    return m


def _message(
    row: dict[str, Any],
    chat: dict[str, Any] | None,
    own: Owners | None,
    force: str | None = None,
) -> dict[str, Any]:
    f = row.get("fields") or {}
    app = message_app(row, chat)
    order = tuple(row.get("order") or ())

    def is_owner(p: dict[str, Any]) -> bool:
        if p["owner"]:
            return True
        return own is not None and own.known_before((slug(app), p["ident"]), order)

    sender, recips, counterpart = _sides(row, chat)

    direction: str = force or message_direction(f) or ""
    if not direction and owner_marks_disagree(row, chat):
        direction = "unknown"  # the package contradicts itself: no side is guessed
    if not direction:
        if sender and is_owner(sender):
            direction = "outgoing"
        elif sender and (to_marked_owner(row) or any(is_owner(p) for p in recips)):
            direction = "incoming"
        else:
            # with the phone's own accounts known, no owner on either side reads as unknown
            direction = "unknown" if own is not None else NOT_CHECKED

    party_value: Any
    sender_id = account(sender) if sender else None
    recip_ids = [account(p) for p in recips]
    other = [p for p in counterpart if not p["owner"]]
    if other and direction == NOT_CHECKED:
        party_value = NOT_CHECKED  # where the counterpart goes depends on the direction
    else:
        if other:
            if direction == "outgoing" and account(other[0]) not in recip_ids:
                recip_ids.append(account(other[0]))
            elif direction == "incoming" and sender_id is None:
                sender_id = account(other[0])
        party_value = {"sender": sender_id, "recipients": sorted(set(recip_ids))}
    body = raw(f, *BODY)
    return {
        "app": app,
        "text": body if body is not None else "",
        "direction": direction,
        "party": party_value,
        **time(f, TS),
    }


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


def record_state(row: dict[str, Any]) -> str | None:
    """The record's state as written (attribute, else field), stripped, lower case."""
    attrs = row.get("attrs") or {}
    state = attrs.get("deleted_state")
    if state is None:
        state = attrs.get("deleted")
    if state is None:
        state = text(row.get("fields") or {}, "deleted_state", "deletedstate", "recordstatus")
    return None if state is None else state.strip().lower()


def _call_sides(
    row: dict[str, Any], direction: str
) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    frm = parties(row, "from")
    to = parties(row, "to")
    unroled = []
    for p in parties(row, "parties"):
        if p["role"] == "from":
            frm.append(p)
        elif p["role"] == "to":
            to.append(p)
        else:
            unroled.append(p)
    if unroled and not frm and not to:
        if direction in ("incoming", "missed"):
            frm = unroled
        elif direction == "outgoing":
            to = unroled
    return (frm[0] if frm else None), (to[0] if to else None)


def call(row: dict[str, Any]) -> dict[str, Any]:
    f = row.get("fields") or {}
    direction = call_direction(f)
    caller, callee = _call_sides(row, direction)
    return {
        "app": text(f, "source") or "unknown",
        "direction": direction,
        "party": {
            "caller": account(caller) if caller else None,
            "callee": account(callee) if callee else None,
        },
        "duration": duration(f),
        **time(f, CALL_TS),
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
