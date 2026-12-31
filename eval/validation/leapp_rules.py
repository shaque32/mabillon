"""What each stored record of a LEAPP import should say, worked out from the plain LAVA rows.

The import check's LEAPP field sample (bar I2, eval/validation/import_check.py) compares a seeded
sample of stored rows with these values. This module restates the mapping documented in
docs/ingest/leapp.md ("What is read", "Direction and parties", "Times") for the phone's own
tables, and imports nothing from core/: the rows come from eval/validation/dump_lava.py, which
reads the LAVA database with sqlite3 only.

Covered here:
- the phone's own tables, which an absence check rests on: iLEAPP `sms` (grouped by Message
  Row ID), `callHistory`, `addressBook`; ALEAPP `get_sms_mms`, `get_sms_mms_mms` (grouped by
  MSG ID), `get_googleMessages` (grouped by conversation, time, direction and sender),
  `get_calllog`, `contacts`;
- the app tables (docs "Other chat apps" and "App calls"): each chat artifact in CHATS, read
  through LEAPP's conversation view (ALEAPP Telegram through the columns the docs name), whose
  call notices are calls; each app call table in APP_CALLS.
Any other table the import stores records from is not covered, and the check lists it.

A table that lacks a column its reader needs is not read by the importer (docs: "A table is read
only when it has every column its reader uses"), so none of its records should be stored.

Beside the fields of a message or a call, each expected record says (docs "Threads, attachments
and marks"): the thread, by its key (iLEAPP SMS `chat:<Chat ID>`, titled Chat Name or Chat Contact
ID; ALEAPP SMS and MMS `thread:<Thread ID>`, titled by the other number; Google Messages
`bugle:<Conversation ID>` and an app chat `chat:<conversation>`, titled as the table names it; a
row with none is a thread of its own, an SMS then by its number), the attachments' names, the
record's state (only ALEAPP's call log says it) and which party is the phone's own.

Each expected record is keyed by the importer's locator: `<table>/<column>=<value>`, or
`<table>/rowid=<n>` when the value is empty, with the table as the database spells it.
"""

from __future__ import annotations

import math
import re
import sqlite3
from collections import Counter
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass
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
    """LEAPP's UTC epoch in seconds: UTC, offset 0, the raw value as the cell holds it.
    A value that is no number, or outside years 1-9999, keeps its raw text and no time."""
    if text(v) is None:
        return {"ts_raw": None, "ts_utc": None, "ts_offset_min": None}
    raw = str(v)
    try:
        utc = _EPOCH + timedelta(seconds=float(raw))
    except (ValueError, OverflowError):
        return {"ts_raw": raw, "ts_utc": None, "ts_offset_min": None}
    return {"ts_raw": raw, "ts_utc": utc, "ts_offset_min": 0}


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


# iLEAPP's own words for a message's service and a call's type (docs/ingest/leapp.md); any
# other value is stored as none, and so is a Google Messages row's service.
IOS_SERVICES = {"imessage": "imessage", "sms": "sms", "rcs": "rcs"}
IOS_CALL_KINDS = {"phone call": "voice", "facetime audio": "voice", "facetime video": "video"}


def _message(
    sender: str | None,
    recips: list[str],
    direction: str,
    ts: dict[str, Any],
    body: str,
    app: str = NATIVE_MESSAGES,
    service: str | None = None,
    service_word: str | None = None,  # as the table writes it; none where the table itself says it
    *,
    thread: tuple[str, str | None],
    files: Iterable[str | None] = (),
    owner: str | None = None,
) -> dict[str, Any]:
    # a receiver that is the sender's own account is not stored as a receiver
    to = sorted({r for r in recips if r and r != sender})
    return {
        "party": {"sender": sender, "recipients": to},
        "direction": direction,
        **ts,
        "text": body,
        "app": app,
        "service": service,
        "service_word": service_word if service else None,
        "thread": {"app": app, "key": thread[0], "title": thread[1], "scope": thread[0]},
        "attachments": [{"name": f, "type": None, "path": None} for f in dict.fromkeys(files) if f],
        "state": None,
        "marks": dict.fromkeys(
            ("forwarded", "forwarded_from_raw", "sender_raw", "lang", "bookmarked")
        ),
        "owner": owner,
    }


def _call(app: str, frm: str | None, to: str | None, direction: str, ts: dict[str, Any],
          length: int | None, kind: str | None = None, state: int | None = None,
          owner: str | None = None, kind_word: str | None = None) -> dict[str, Any]:  # fmt: skip
    return {"party": {"caller": frm, "callee": to}, "direction": direction, **ts,
            "duration": length, "app": app, "kind": kind,
            "kind_word": kind_word if kind else None, "state": state, "owner": owner}  # fmt: skip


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
            if (text(r.get("Message Sent")) or "").lower() not in ("yes", "1", "true"):
                direction, sender = "unknown", None  # its row does not say it was sent
        elif from_me == "0":
            direction, sender = "incoming", ident(r.get("Sender"))
            recips = [p for p in members if p != sender] + [owner] if owner else []
        else:
            direction, sender, recips = "unknown", None, []
        body = str(r.get("Message") or "").replace(OBJECT_REPLACEMENT, "")
        chat = text(r.get("Chat ID"))
        yield (
            loc,
            _message(
                sender,
                recips,
                direction,
                time(r.get("Message Timestamp")),
                body,
                service=IOS_SERVICES.get((text(r.get("Service")) or "").lower()),
                service_word=text(r.get("Service")),
                thread=(
                    f"chat:{chat}" if chat else f"row:{loc}",
                    text(r.get("Chat Name")) or text(r.get("Chat Contact ID")),
                ),
                files=[
                    text(x.get("Attachment Name")) or text(x.get("Attachment Path"))
                    for _, x in group
                ],
                # the phone's own line: the one a message names is its owner's account
                owner=owner if from_me in ("0", "1") else None,
            ),
        )


def _sms_direction(v: object) -> str:
    return {"received": "incoming", "sent": "outgoing"}.get((text(v) or "").lower(), "unknown")


def android_sms(table: str, rows: Rows) -> Iterator[tuple[str, dict[str, Any]]]:
    ids = Counter(text(r.get("MSG ID")) for _, r in rows)
    for rowid, r in rows:
        # an id on two rows (an SMS and a spam text) names neither
        mid = r.get("MSG ID") if ids[text(r.get("MSG ID"))] == 1 else None
        loc = locator(table, "msg_id", mid, rowid)
        direction = _sms_direction(r.get("Type"))
        other = ident(r.get("Address"))
        sender = other if direction == "incoming" else None
        recips = [other] if direction != "incoming" and other else []
        chat = text(r.get("Thread ID"))
        key = f"thread:{chat}" if chat else f"sms:{other}" if other else f"row:{loc}"
        yield loc, _message(sender, recips, direction, time(r.get("Date")),
                            str(r.get("Body") or ""), service="sms",
                            thread=(key, other))  # fmt: skip


def android_mms(table: str, rows: Rows) -> Iterator[tuple[str, dict[str, Any]]]:
    for group in _groups(rows, "MSG ID"):
        rowid, r = group[0]
        loc = locator(table, "msg_id", r.get("MSG ID"), rowid)
        direction = _sms_direction(r.get("Direction"))
        frm = ident(r.get("From Address"))
        named = list(dict.fromkeys(p for k in ("To Address", "Cc", "Bcc") for p in split(r.get(k))))
        to = [] if direction == "incoming" else named
        sender = frm if frm and frm.lower() != "insert-address-token" else None
        if direction == "unknown":
            sender = None  # neither sent nor received: a draft, one that failed
        # text parts joined in order; a part's file path ALEAPP wrote as Body is no text
        texts = [str(x["Body"]) for _, x in group
                 if (b := text(x.get("Body"))) and not _MMS_PART_PATH.match(b)]  # fmt: skip
        files = []
        for _, x in group:
            files.append(text(x.get("Media")))
            if (b := text(x.get("Body"))) and _MMS_PART_PATH.match(b):
                files.append(b.rsplit("/", 1)[-1])
        chat = text(r.get("Thread ID"))
        other = frm if direction == "incoming" else ", ".join(to) or None
        want = _message(sender, to, direction, time(r.get("Date")), "\n".join(texts),
                        service="mms", files=files,
                        thread=(f"thread:{chat}" if chat else f"row:{loc}", other))  # fmt: skip
        # leapp 0.4.6 titles a thread that an MMS from the phone opens by that MMS's own From (the
        # phone's line, or Android's placeholder for it): counted by the check, not passed over
        if direction != "incoming":
            want["thread"]["title_by_its_from"] = frm
        yield (
            loc,
            want
            # Android writes the phone's own line as a sent MMS's From, which the importer takes
            # only for a number nobody else is known by: the check accepts either
            | {"may_own": sender if direction == "outgoing" else None},
        )  # fmt: skip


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
        body = "\n".join(str(x["Message"]) for _, x in group if text(x.get("Message")))
        sender_id = ident(r.get("Message Sender"))
        convo = text(r.get("Other Participant/Conversation Name"))
        owner = None
        if direction == "outgoing":
            # the table never says whether a message was sent; who wrote it is the phone's own
            direction, sender, owner = "unknown", None, sender_id
            recips = [ident(convo)] if convo and _HANDLE.match(convo) else []
        elif direction == "incoming":
            sender, recips = sender_id, []
        else:
            sender, recips = None, []
        files = [
            p.rsplit("/", 1)[-1] if (p := text(x.get("Attachment Location"))) else None
            for _, x in group
        ]
        # a part with no file but a type that is no text is held by its type
        files += [
            kind
            for _, x in group
            if not text(x.get("Attachment Location"))
            and (kind := text(x.get("Message Type")))
            and not kind.startswith("text/")
        ]
        chat = text(r.get("Conversation ID"))
        yield loc, _message(sender, [r_ for r_ in recips if r_], direction,
                            time(r.get("Message Timestamp")), body,
                            thread=(f"bugle:{chat}" if chat else f"row:{loc}", convo), files=files,
                            owner=owner)  # fmt: skip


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
        yield (
            loc,
            _call(
                app,
                frm,
                to,
                direction,
                time(r.get("Starting Timestamp")),
                duration(r.get("Call Duration")),
                IOS_CALL_KINDS.get((text(r.get("Call Type")) or "").lower()),
                kind_word=text(r.get("Call Type")),
            ),
        )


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
        yield (
            loc,
            _call(
                NATIVE_CALLS,
                frm,
                to,
                direction,
                time(r.get("Call Date")),
                whole_seconds(r.get("Duration in Secs")),
                "voicemail" if text(r.get("Raw Call Type (as stored)")) == "4" else None,
                None
                if (gone := text(r.get("Deleted"))) is None
                else int(gone not in ("0", "False", "false")),
                owner,
                text(r.get("Raw Call Type (as stored)")),
            ),
        )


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


# ---------------------------------------------------------------- app tables


@dataclass(frozen=True)
class Chat:
    """A chat artifact as docs/ingest/leapp.md ("Other chat apps") says it is read."""

    app: str
    sender_id: str | None = None  # the column holding the sender's account id
    sent_too: bool = False  # that column names the owner on sent rows too ("sent and received")
    view: dict[str, str] | None = None  # the columns, by header, when LEAPP publishes no view
    live: tuple[str, str] | None = None  # (header, value) of a live row; others are recovered
    call_notices: bool = False  # rows whose whole text is a call notice are calls
    state: tuple[str, str] | None = None  # (header, value) of a sent row that was sent
    system: tuple[str, str] | None = None  # (header, value) of a notice the app wrote
    details: str | None = None  # the column whose lines give a message's flags and namespace
    due: str | None = None  # the column holding the time a message was scheduled for


CHATS: dict[tuple[str, str], Chat] = {
    ("ALEAPP", "instagramDirectMessages"): Chat("Instagram", "Sender ID", True),
    ("ALEAPP", "kik_messages"): Chat("Kik Messenger", "Partner JID"),
    ("ALEAPP", "get_snapchat_arroyo_messages"): Chat(
        "Snapchat", "Sender ID", True, live=("Record Origin", "Live"),
        state=("Message State Type", "COMMITTED")),
    ("ALEAPP", "get_tikTok"): Chat("TikTok"),
    ("ALEAPP", "get_whatsapp_one_to_one_messages"): Chat(
        "WhatsApp", "Sending Party JID", system=("Message Type", "System Message")),
    ("ALEAPP", "get_telegramMessages"): Chat(
        "Telegram", "Sender ID", True,
        view={"textColumn": "Message", "directionColumn": "Direction",
              "directionSentValue": "Outgoing", "timeColumn": "Timestamp",
              "conversationDiscriminatorColumn": "Dialog ID", "conversationLabelColumn": "Chat",
              "senderColumn": "Sender", "mediaColumn": "Recorded Media Path"},
        live=("Record Origin", "Live"), call_notices=True),
    ("iLEAPP", "DiscordChatsA"): Chat("Discord", "Sender ID", True),
    ("iLEAPP", "facebookMessengerChats"): Chat("Facebook Messenger", "Sender ID", True),
    ("iLEAPP", "groupMeMessages"): Chat("GroupMe"),
    ("iLEAPP", "instagram_threads"): Chat("Instagram", "Sender ID", True),
    ("iLEAPP", "kikMessages"): Chat("Kik Messenger"),
    ("iLEAPP", "get_signalIOSMessages"): Chat("Signal", "Author"),
    ("iLEAPP", "snapchatMessages"): Chat("Snapchat", "Sender Username", True,
                                         live=("Record Origin", "Live"),
                                         state=("Message State Type", "COMMITTED")),
    ("iLEAPP", "telegramMessages"): Chat("Telegram", details="Media and Action Details"),
    ("iLEAPP", "tiktok_messages"): Chat("TikTok", "Sender", True),
    ("iLEAPP", "viber_chats"): Chat("Viber", "Sender (Phone)"),
    ("iLEAPP", "whatsAppMessages"): Chat(
        "WhatsApp", "From ID", due="Metadata Field 226 (scheduled time, observed)"),
}  # fmt: skip
# the view's keys for the columns a chat table is read through
_VIEW = {"text": "textColumn", "direction": "directionColumn", "time": "timeColumn",
         "sender": "senderColumn", "conversation": "conversationDiscriminatorColumn",
         "label": "conversationLabelColumn", "media": "mediaColumn"}  # fmt: skip
_RECEIVED = {"incoming", "received", "inbound", "in"}
# the whole text of a call notice ALEAPP's Telegram writes; anything else is a message
_NOTICE = re.compile(
    r"\[Phone call \(call id -?\d+"
    r"(?:, outcome (?P<outcome>missed|disconnected|hung up|busy|unknown))?"
    r"(?:, duration seconds (?P<seconds>-?\d+))?\)\]"
)


def chat_columns(chat: Chat, data_views: dict[str, Any], column_map: dict[str, str]
                 ) -> tuple[dict[str, str | None], object] | None:  # fmt: skip
    """({role: header}, the sent value) a chat table is read through; None when its view names
    no text, direction or time column (the table is then not read)."""
    conv = data_views.get("conversation")
    view: dict[str, Any] = chat.view or (conv if isinstance(conv, dict) else {})
    names = {} if chat.view else column_map  # LEAPP's view names columns as the database does
    cols = {role: (names.get(str(view[k]), str(view[k])) if view.get(k) else None)
            for role, k in _VIEW.items()}  # fmt: skip
    if not (cols["text"] and cols["direction"] and cols["time"]):
        return None
    return cols, view.get("directionSentValue")


def chat_needs(chat: Chat, cols: dict[str, str | None]) -> tuple[str, ...]:
    """Every column a chat table must have to be read: its view's, the sender id, the live mark."""
    marks = [x[0] for x in (chat.live, chat.state, chat.system) if x]
    named = [*cols.values(), chat.sender_id, *marks]
    return tuple(h for h in named if h)


def chat_direction(v: object, sent: object) -> str:
    t = text(v)
    if t is None:
        return "unknown"
    if sent is not None and t == str(sent).strip():
        return "outgoing"
    if str(sent).strip() in ("1", "True", "true") and t in ("0", "False", "false"):
        return "incoming"
    return "incoming" if t.lower() in _RECEIVED else "unknown"


def chat_ident(v: object) -> str | None:
    """A sender id; a WhatsApp group's id (@g.us) or a placeholder is no person's account."""
    s = ident(v)
    if s is None or s.endswith("@g.us") or s.lower() in ("signed-in account", "local user"):
        return None
    return s


def not_gone(chat: Chat, r: dict[str, Any], ts: dict[str, Any]) -> bool:
    """A sent row whose own columns say it did not go out: message flags with Unsent, Failed or
    Sending, a namespace but Cloud, Local or SecretIncoming (0 to 2), or a time it was due that is
    not reached (or not read)."""
    in_flags = False
    for part in (
        re.split(r"[;\n]", (text(r.get(chat.details)) or "").lower()) if chat.details else ()
    ):
        name, colon, said = part.partition(":")
        if colon:
            in_flags = name.strip() == "message flags"
        else:
            said = name  # more of the part before
        if in_flags and any(w in said for w in ("unsent", "failed", "sending")):
            return True
        if colon and name.strip() == "message namespace":
            space = "".join(said.split())
            if space not in ("0", "1", "2", "0(cloud)", "1(local)", "2(secretincoming)"):
                return True
    if chat.due is None or (due := text(r.get(chat.due))) is None:
        return False
    at = time(due)["ts_utc"]
    if at is None:
        try:
            at = datetime.fromisoformat(due)
        except ValueError:
            return True
        at = at if at.tzinfo else at.replace(tzinfo=UTC)
    sent = ts["ts_utc"]
    return sent is None or at > sent


_NO_NAME = {"signed-in account", "local user", "instagram user", "facebook user",
            "deleted account", "deleted user"}  # fmt: skip


def shown_name(r: dict[str, Any], chat: Chat, cols: dict[str, str | None]) -> str | None:
    """The name a chat table writes beside a sender's id: its view's sender column, where that is
    not the id itself. iLEAPP writes "Ann Lee (Local User)" for the phone's own side."""
    if not cols["sender"] or cols["sender"] == chat.sender_id:
        return None
    name = re.sub(r"\s*\(local user\)$", "", text(r.get(cols["sender"])) or "", flags=re.I)
    return None if name.lower() in _NO_NAME else name or None


def chat_rows(chat: Chat, cols: dict[str, str | None], sent: object, table: str, rows: Rows
              ) -> Iterator[tuple[str, str, dict[str, Any]]]:  # fmt: skip
    """(kind, locator, want) for each row: a message, or a call for a call notice."""
    for rowid, r in rows:
        loc = f"{table}/rowid={rowid}"
        direction = chat_direction(r.get(cols["direction"]), sent)
        sid = chat_ident(r.get(chat.sender_id)) if chat.sender_id else None
        if direction == "outgoing":
            sender = sid if chat.sent_too else None
        else:
            sender = sid if direction == "incoming" else None
        ts = time(r.get(cols["time"]))
        body = str(r.get(cols["text"]) or "")
        notice = _NOTICE.fullmatch(body) if chat.call_notices else None
        names = {sid: shown_name(r, chat, cols)} if sid and direction != "unknown" else {}
        owner = sender if direction == "outgoing" else None  # whether or not it was sent
        if notice is None:
            unsent = chat.state and direction == "outgoing"
            if (
                (unsent and text(r.get(chat.state[0])) != chat.state[1])
                or (chat.system and text(r.get(chat.system[0])) == chat.system[1])
                or (direction == "outgoing" and not_gone(chat, r, ts))
            ):
                direction, sender = "unknown", None
            convo = text(r.get(cols["conversation"])) if cols["conversation"] else None
            title = text(r.get(cols["label"])) if cols["label"] else None
            media = text(r.get(cols["media"])) if cols["media"] else None
            yield "message", loc, _message(
                sender, [], direction, ts, body, chat.app,
                thread=(f"chat:{convo}" if convo else f"row:{loc}", title or convo),
                files=[media.rsplit("/", 1)[-1] if media else None],
                owner=owner) | {"names": names}  # fmt: skip
            continue
        recovered = chat.live is not None and text(r.get(chat.live[0])) != chat.live[1]
        secs = notice["seconds"]
        answered = notice["outcome"] == "hung up" and secs is not None and secs[0] != "-"
        # only a live notice of an answered call, in a stated direction, with a sender, has a side
        sided = answered and not recovered and sender is not None and direction != "unknown"
        yield "call", loc, _call(chat.app, sender if sided else None, None,
                                 direction if sided else "unknown", ts,
                                 whole_seconds(secs) if answered else None,
                                 owner=owner) | {"names": names}  # fmt: skip


@dataclass(frozen=True)
class AppCalls:
    """An app call table as docs/ingest/leapp.md ("App calls") says it is read."""

    app: str
    time: str
    direction: str
    other: str
    duration: str | None = None
    end: str | None = None  # the length is the end less the start
    owner: str | None = None
    group: str | None = None  # a value makes the call a group call
    call_id: str | None = None  # rows that share one are one group call
    missed: str | None = None  # Yes on an incoming call: missed; any value but No: unknown
    expect: tuple[tuple[str, str], ...] = ()  # (header, value) every read call shows
    empty: tuple[str, ...] = ()  # headers empty on every read call

    def needs(self) -> tuple[str, ...]:
        named = [self.time, self.direction, self.other, self.duration, self.end, self.owner,
                 self.group, self.call_id, self.missed, *self.empty,
                 *(h for h, _ in self.expect)]  # fmt: skip
        return tuple(h for h in named if h)


APP_CALLS: dict[tuple[str, str], AppCalls] = {
    ("ALEAPP", "get_whatsapp_call_logs"): AppCalls(
        "WhatsApp", "Call Start Timestamp", "Call Direction", "Caller JID",
        duration="Call Duration", group="Group Name"),
    ("ALEAPP", "get_Viber"): AppCalls(
        "Viber", "Call Start Time", "Call Direction", "Phone Number",
        end="Call End Time (computed: start + duration)"),
    ("ALEAPP", "get_line_calls"): AppCalls(
        "Line", "Start Time", "Direction", "From ID", end="End Time", empty=("To ID",)),
    ("iLEAPP", "whatsAppCallHistory"): AppCalls(
        "WhatsApp", "Starting Timestamp", "Direction", "Contact ID", duration="Duration H:M:S",
        group="Group JID", call_id="Call ID", missed="Missed"),
    ("iLEAPP", "lineCalls"): AppCalls(
        "Line", "Call Started", "Direction", "Contact MID", duration="Duration (seconds)",
        owner="Account ID", expect=(("Result (as stored)", "NORMAL"),)),
}  # fmt: skip


def app_call_rows(spec: AppCalls, table: str, rows: Rows
                  ) -> Iterator[tuple[str, str, dict[str, Any]]]:  # fmt: skip
    one: dict[str, Rows] = {}
    for rowid, r in rows:
        if spec.call_id and (cid := text(r.get(spec.call_id))):
            one.setdefault(cid, []).append((rowid, r))
    several = {
        rowid: g for g in one.values() if len({ident(x.get(spec.other)) for _, x in g}) > 1
        for rowid, _ in g
    }  # fmt: skip
    for rowid, r in rows:
        loc = locator(table, "rowid", rowid, rowid)
        if group := several.get(rowid):
            if rowid == group[0][0]:  # one call: its earliest start, its longest length, no side
                starts = [time(x.get(spec.time)) for _, x in group]
                dated = [t for t in starts if t["ts_utc"] is not None]
                start = min(dated, key=lambda t: t["ts_utc"]) if dated else starts[0]
                lengths = [n for _, x in group if (n := duration(x.get(spec.duration))) is not None]
                callers = {i: None for _, x in group if (i := ident(x.get(spec.other)))}
                length = max(lengths, default=None)
                want = _call(spec.app, None, None, "unknown", start, length)
                yield "call", loc, want | {"names": callers}
            continue
        d = (text(r.get(spec.direction)) or "").lower()
        direction = d if d in ("incoming", "outgoing") else "unknown"
        if spec.missed:
            missed = (text(r.get(spec.missed)) or "").lower()
            if missed == "yes" and direction == "incoming":
                direction = "missed"
            elif missed != "no":
                direction = "unknown"
        shown = all(text(r.get(h)) == v for h, v in spec.expect)
        shown = shown and not any(text(r.get(h)) for h in spec.empty)
        if not shown or (spec.group and text(r.get(spec.group))):
            direction = "unknown"  # a shape the checks were not shown, or a group call
        other = ident(r.get(spec.other))
        owner = ident(r.get(spec.owner)) if spec.owner else None
        sides = {"outgoing": (owner, other), "unknown": (None, None)}
        frm, to = sides.get(direction, (other, owner))
        start = time(r.get(spec.time))
        length = duration(r.get(spec.duration)) if spec.duration else None
        if spec.end and start["ts_utc"] is not None:
            end = time(r.get(spec.end))["ts_utc"]
            if end is not None and end >= start["ts_utc"]:
                length = _held(int((end - start["ts_utc"]).total_seconds()))
        yield "call", loc, _call(spec.app, frm, to, direction, start, length, owner=owner)


# ---------------------------------------------------------------- a package


Read = Callable[[str, Rows], Iterable[tuple[str, str, dict[str, Any]]]]


def _plan(tool: str, key: str, art: dict[str, Any]) -> tuple[str, tuple[str, ...], Read] | str:
    """(the table's kind, the columns it must have, its reader), or why it is not read."""
    if (tool, key) in TABLES:
        kind, needed = TABLES[(tool, key)]
        phone = READERS[(tool, key)]
        return kind, needed, lambda t, rows: ((kind, loc, w) for loc, w in phone(t, rows))
    if (tool, key) in CHATS:
        chat = CHATS[(tool, key)]
        seen = chat_columns(chat, art.get("data_views") or {}, art["column_map"])
        if seen is None:
            return "its conversation view names no text, direction or time column"
        cols, sent = seen
        return "message", chat_needs(chat, cols), lambda t, rows: chat_rows(chat, cols, sent, t,
                                                                            rows)  # fmt: skip
    spec = APP_CALLS[(tool, key)]
    return "call", spec.needs(), lambda t, rows: app_call_rows(spec, t, rows)


def package_records(lava_dir: Path) -> dict[str, Any]:
    """Every record the covered tables should store, by kind and locator, and what was found of
    each covered table: {"tool", "records": {kind: {locator: want}} (the phone's own tables),
    "app_records": (the same, for the app tables), "tables": {table: {"key", "group" ("phone"
    or "app"), "kind", "rows", "records", "read"}}, "mentions": {locator: the handles its row's
    cells hold}}. "read" is False, with why, for a table the
    importer does not read (missing from the database, lacking a column it needs, or a chat
    table whose view names no text, direction or time column)."""
    records: dict[str, dict[str, dict[str, Any]]] = {"message": {}, "call": {}, "contact": {}}
    app_records: dict[str, dict[str, dict[str, Any]]] = {"message": {}, "call": {}, "contact": {}}
    tables: dict[str, dict[str, Any]] = {}
    mentions: dict[str, set[str]] = {}
    with dump_lava.connect(lava_dir) as conn:
        raw_tool, arts = dump_lava.artifacts(lava_dir, conn)
        tool = TOOLS.get(raw_tool.strip().lower(), raw_tool)
        known = {k.lower(): k for t, k in (*TABLES, *CHATS, *APP_CALLS) if t == tool}
        for art in arts:
            key = known.get(art["key"].lower()) if art["key"].isascii() else None
            if key is None:
                continue
            group = "phone" if (tool, key) in TABLES else "app"
            info: dict[str, Any] = {"key": key, "group": group, "rows": 0, "records": 0}
            name = art["table"] or str(art["key"])
            plan = _plan(tool, key, art)
            if isinstance(plan, str):
                tables[name] = {**info, "kind": "message", "read": False, "why": plan}
                continue
            kind, needed, read = plan
            info["kind"] = kind
            if art["table"] is None:
                tables[name] = {**info, "read": False, "why": "not in the database"}
                continue
            heads = _headers(conn, art["table"], art["column_map"])
            missing = [c for c in needed if c not in heads]
            if missing:
                tables[name] = {**info, "read": False, "why": f"no column {missing[0]}"}
                continue
            # a repeat left by LEAPP reading one file under two names is no record
            copies = dump_lava.read_twice_copies(conn, art["table"], art.get("source_path"))
            rows = [r for r in dump_lava.table_rows(conn, art["table"], art["column_map"])
                    if r[0] not in copies]  # fmt: skip
            into = records if group == "phone" else app_records
            named = _mentions(art["table"], rows)
            got = 0
            for k, loc, want in read(art["table"], rows):
                into[k][loc] = want
                mentions[loc] = named.get(loc, set())
                got += 1
            tables[name] = {**info, "rows": len(rows), "records": got, "read": True,
                            "read_twice_copies": len(copies)}  # fmt: skip
    return {"tool": tool, "records": records, "app_records": app_records, "tables": tables,
            "mentions": mentions}  # fmt: skip


HANDLE_LONGEST = 200  # a longer cell is a text, not a list of handles


def _mentions(table: str, rows: Rows) -> dict[str, set[str]]:
    """The handles in each row's cells, under every locator a record of that row can have."""
    out: dict[str, set[str]] = {}
    for rowid, r in rows:
        cells = [v for x in r.values() if (v := text(x)) and len(v) <= HANDLE_LONGEST]
        held = {h for v in cells for h in split(v)}
        ids = [locator(table, "msg_id", r.get("MSG ID"), rowid),
               locator(table, "message_row_id", r.get("Message Row ID"), rowid)]  # fmt: skip
        for loc in {f"{table}/rowid={rowid}", *ids}:
            out.setdefault(loc, set()).update(held)
    return out


def _headers(conn: sqlite3.Connection, table: str, column_map: dict[str, str]) -> set[str]:
    cols = [r[1] for r in conn.execute(f"PRAGMA table_info({dump_lava.quote(table)})")]
    return {column_map.get(c, c) for c in cols}


def covered_table(loc: str) -> str:
    """The table part of a locator."""
    return loc.split("/", 1)[0]
