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
    MMS also reads Participants). Recipients: To and Parties with role To, Cc or Bcc; when none,
    a chat message's recipients are the chat's Participants other than the sender (same
    identifier and name). A top-level SMS or MMS with a party of no role (the counterpart):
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
  incoming when there is a sender and a recipient is the owner, else unknown. The owner is a
  party marked IsPhoneOwner, or one whose app and identifier are the phone's own (`owners`):
  a UserAccount's (its Username, else its first UserID entry, else its first other entry, with
  the account's Source as app), or those of any party the file marks IsPhoneOwner anywhere.
  The importer meets a flagged party only as it reads the file, so a message whose owner only
  a later record names may be stored as unknown: that is accepted (and counted), with the
  party values worked out for an unknown direction; never a direction the other way. Without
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


def first_word(value: str) -> str:
    return value.strip().lower().split()[0] if value.strip() else ""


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
    """The phone's own accounts as (app, identifier), from the plain rows alone: those of its
    UserAccount records (`accounts`, known before any record is mapped), and those of any party
    the file marks IsPhoneOwner (`flagged`), with the place in the file (`order`) of the first
    record the importer makes an account from it in: a message's sender or recipients, a call's
    caller or callee. A flag on any other party (a chat participant who is no recipient) has no
    place: the importer may never meet it, so it never makes "unknown" wrong."""

    def __init__(
        self, accounts: set[tuple[str, str]], flagged: dict[tuple[str, str], tuple | None]
    ) -> None:
        self.accounts = accounts
        self.flagged = flagged

    def __contains__(self, item: object) -> bool:
        return item in self.accounts or item in self.flagged

    def known_before(self, item: tuple[str, str], order: tuple) -> bool:
        """Whether the importer has met this owner before the record at `order`."""
        if item in self.accounts:
            return True
        first = self.flagged.get(item)
        return first is not None and first < order


def owners(rows: dict[str, list[dict[str, Any]]]) -> Owners:
    """The phone's own accounts, from the plain rows alone."""
    accounts: set[tuple[str, str]] = set()
    for a in rows.get("accounts", []):
        ident = account_ident(a)
        if ident is not None:
            accounts.add((slug(text(a.get("fields") or {}, "source") or "unknown"), ident))
    flagged: dict[tuple[str, str], tuple | None] = {}

    def saw(app: str, ps: list[dict[str, Any]], order: tuple | None) -> None:
        for p in ps:
            if p["owner"] and p["ident"] is not None:
                k = (slug(app), p["ident"])
                was = flagged.get(k)
                if k not in flagged or (order is not None and (was is None or order < was)):
                    flagged[k] = order

    chats = {c["locator"]: c for c in rows.get("chats", [])}
    for r in rows.get("messages", []):
        chat = chats.get(r["locator"].split("/", 1)[0]) if "/" in r["locator"] else None
        app = message_app(r, chat)
        order = tuple(r.get("order") or ())
        sender, recips, _counterpart = _sides(r, chat)
        saw(app, ([sender] if sender else []) + recips, order)
        saw(app, parties(r, "from", "to", "parties", "participants"), None)
        if chat:
            saw(app, parties(chat, "participants"), None)
    for r in rows.get("calls", []):
        app = text(r.get("fields") or {}, "source") or "unknown"
        order = tuple(r.get("order") or ())
        caller, callee = _call_sides(r, call_direction(r.get("fields") or {}))
        saw(app, [p for p in (caller, callee) if p], order)
        saw(app, parties(r, "from", "to", "parties"), None)
    return Owners(accounts, flagged)


def _sides(
    row: dict[str, Any], chat: dict[str, Any] | None
) -> tuple[dict[str, Any] | None, list[dict[str, Any]], list[dict[str, Any]]]:
    """A message's sender, recipients (before an SMS counterpart is added) and counterparts."""
    sms = is_top_sms(row)
    senders = parties(row, "from")
    to = parties(row, "to")
    counterpart: list[dict[str, Any]] = []
    for p in parties(row, "parties", "participants") if sms else parties(row, "parties"):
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
    elif participants and sender:
        recips = [
            p for p in participants if (p["ident"], p["name"]) != (sender["ident"], sender["name"])
        ]
    else:
        recips = []
    return sender, recips, counterpart


def message(
    row: dict[str, Any],
    chat: dict[str, Any] | None,
    own: Owners | None = None,
) -> dict[str, Any]:
    """Expected values of one message (not an embedded one) from its dump row, for a chat's
    message its chat's dump row, and the phone's own accounts (`owners`). When only a party
    flagged elsewhere in the file makes the direction, "if_unknown" holds what the message
    should say if the importer stored it as unknown (Owners)."""
    full = _message(row, chat, own, early=False)
    if own is not None:
        early = _message(row, chat, own, early=True)
        if early["direction"] == "unknown" and full["direction"] != "unknown":
            full["if_unknown"] = early
    return full


def _message(
    row: dict[str, Any], chat: dict[str, Any] | None, own: Owners | None, early: bool
) -> dict[str, Any]:
    """With `early`, the owner is only what the importer had met before this record."""
    f = row.get("fields") or {}
    app = message_app(row, chat)
    order = tuple(row.get("order") or ())

    def is_owner(p: dict[str, Any]) -> bool:
        if p["owner"]:
            return True
        if own is None:
            return False
        k = (slug(app), p["ident"])
        return own.known_before(k, order) if early else k in own

    sender, recips, counterpart = _sides(row, chat)

    direction: str = message_direction(f) or ""
    if not direction:
        if sender and is_owner(sender):
            direction = "outgoing"
        elif sender and any(is_owner(p) for p in recips):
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
