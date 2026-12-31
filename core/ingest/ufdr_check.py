"""UFDR self-check: does what Mabillon imported from a UFDR match the package's own report.xml?

Mabillon's UFDR reader (core/ingest/ufdr.py) was built from public descriptions of the format and
has not yet been compared with a real package. This check is what an expert runs, offline, on
their first real UFDR. It:

1. reads report.xml a second time with its own small reader, independent of the importer's
   record mapping: every model, field and attribute is counted, and for each record Mabillon should
   import it notes the body (as a hash), time, sender, recipients, record state, attachments,
   call duration and contact entries;
2. imports the package with Mabillon's importer into a throwaway in-memory database (nothing is
   written to a case, nothing leaves the computer);
3. compares the two record by record, by locator.

It writes two files:

- `ufdr-check.md` and `ufdr-check.json`: SHAREABLE. Counts, field names, record positions
  (locators such as `Chat[3]/Messages[17]`) and value shapes (`9999-99-99A99:99:99.999-99:99`)
  only. No message text, name, phone number, identifier, file name, hash or device detail.
  Every string written to them is either built by this module or passes `_safe_name`, and a
  test plants marker strings in every value of a package and checks none comes out.
- `ufdr-check-private.md`: STAYS ON THE COMPUTER. A sample of records with what Mabillon read for
  each, to open side by side in Cellebrite Reader, and blanks for the counts Reader shows. The
  expert copies the yes/no totals into the shareable file.

The check reads nothing but the package and writes nothing but those files.
"""

from __future__ import annotations

import hashlib
import json
import random
import re
import sqlite3
import zipfile
from collections import Counter
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path, PurePosixPath
from typing import IO
from xml.parsers import expat

from core.db import apply_schema
from core.encryption import open_input
from core.ingest import ufdr
from core.ingest.cellebrite_common import is_forwarded_label

# 0.4.0: an incoming call whose Type or Status says it was not answered is checked as missed.
# 0.4.2: a message whose owner marks disagree for its sender is checked as direction unknown.
# 0.5.0: the sides table (docs/ingest/sides.md): a message or call whose statements about its
# sides disagree is checked as direction unknown with no side; parties with no role are placed
# by the owner's mark.
# 0.6.0: the message service a Type states and the call kind VideoCall, Type and Status state,
# read apart from the importer (package_service, package_call_kind).
# 0.6.1: an app notice with no stated direction is checked as direction unknown (row M11').
# 0.6.2: a call's Status "Unknown" is read as a blank one, and every Direction, Type and Status a
# call writes is read for its direction.
# 0.6.3: so is a further Direction or Type with a word not read; only a listed label is skipped.
# 0.6.4: every Direction, Folder, Status, time, text, length and sender a record writes is read
# (row M1' of docs/ingest/sides.md, "Written twice"); a Status alone saying received counts beside
# the owner among the chat's members where no To is written; a receiver named only by a name
# another record marks the owner's is not checked.
# 0.6.5: a message whose record does not show it as sent has no sender (row MU); a forward is read
# from a plain Label, the ForwardedMessageData model and OriginalSender.
CHECK_VERSION = "0.6.5"
SHAREABLE_MD = "ufdr-check.md"
SHAREABLE_JSON = "ufdr-check.json"
PRIVATE_MD = "ufdr-check-private.md"
SOURCE_ID = "ufdrcheck"
MAX_LOCATORS = 10  # first differing locators listed per check
MAX_SHAPES = 25  # value shapes listed per field
MAX_SCHEMA_FIELDS = 60  # field names listed per model kind

PARTY_HOLDERS = {"from", "to", "parties", "participants"}  # fields holding parties, any type
TOP_MESSAGE_TYPES = {"InstantMessage", "Message", "SMS", "MMS"}
# "imported" counts copies matching a message Mabillon imported; "repeats" those matching none
# that Mabillon lists for review instead
RELATED_RECORD = "message copies under RelatedModels (matched to an imported message)"
COPY_KINDS = ("Call", "Contact", "UserAccount")  # records whose copies have rows of their own
RELATED_KIND_RECORDS = {
    "Call": "call copies under RelatedModels (matched to the call holding them)",
    "Contact": "contact copies under RelatedModels (matched to the contact holding them)",
    "UserAccount": "account copies under RelatedModels (matched to the account holding them)",
}
CHAT_MESSAGE_TYPES = ufdr.MESSAGE_TYPES
BODY = ("body", "text", "message", "content")
TS = ("timestamp", "datetime")
CALL_TS = (*TS, "starttime")
ATT_NAME = ("filename", "name", "file name")
ATT_PATH = ("attachment_extracted_path", "localpath", "local path", "extractedpath", "path")
# Fields whose values are a closed vocabulary in Cellebrite's schema. Their values are reported
# only when they are in VOCABULARY; anything else is reported by shape (letters as A or a).
ENUM_FIELDS = {"direction", "type", "status", "folder", "role", "isphoneowner", "source"}
VOCABULARY = {
    w.lower()
    for w in (
        "Incoming Outgoing Missed Rejected Declined Cancelled Canceled Blocked Unknown None "
        "Inbox Sent Outbox Draft Drafts Trash Deleted Archived Read Unread Delivered Sending "
        "Failed Received Seen Pending Error From To CC BCC General Owner Participant True False "
        "Intact High Medium Low Video Voice Audio Text Picture Image Location Contact Sticker "
        "Undefined Normal Group Private Broadcast Channel SMS MMS iMessage RCS WhatsApp Telegram "
        "Signal Viber Messenger Facebook Instagram Snapchat WeChat Line Skype Kik Discord "
        "TikTok Twitter Threema Wickr Native Phone Cellular FaceTime Duo Teams Zoom Gmail "
        "Logical Physical FileSystem File System Full Advanced AdvancedLogical FullFileSystem "
        "Cloud Backup Extraction Partial"
    ).split()
}
_SAFE_NAME = re.compile(r"[A-Za-z][A-Za-z0-9_\-]{0,63}")
_VERSION = re.compile(r"\d{1,4}(?:\.\d{1,6}){0,4}")
_ISO = re.compile(
    r"\s*\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}(?::\d{2}(?:\.\d{1,7})?)?(?:Z|[+-]\d{2}:?\d{2})\s*", re.I
)
_TIMESPAN = re.compile(r"(?:(\d+)\.)?(\d{1,2}):(\d{2}):(\d{2})(?:\.\d+)?")
_SHAPE_WORDS = {"t", "z", "am", "pm", "utc", "gmt"}
_TRUE = {"true", "1", "yes"}
_FALSE = {"false", "0", "no"}


# ---------------------------------------------------------------- content-free strings


def _safe_name(s: str | None) -> str:
    """A schema name (model type, field, attribute) as written when it looks like one; else its
    shape, so nothing free-form reaches the shareable report."""
    if s is None:
        return "(none)"
    return s if _SAFE_NAME.fullmatch(s) else f"(shape {shape(s)})"


def shape(value: str, keep_words: bool = True) -> str:
    """'2026-03-05T21:31:00.000-05:00' -> '9999-99-99T99:99:99.999-99:99'. Digits become 9;
    letter runs become A/a by case, except T, Z, AM, PM, UTC and GMT when `keep_words`."""
    v = value.strip()
    if len(v) > 48:
        v = v[:48] + "..."

    def letters(m: re.Match[str]) -> str:
        w = m.group(0)
        if keep_words and w.lower() in _SHAPE_WORDS:
            return w
        return "".join("A" if c.isupper() else "a" for c in w)

    v = re.sub(r"\d", "9", v)
    v = re.sub(r"[^\W\d_]+", letters, v)
    return re.sub(r"[^\x20-\x7e]", "?", v)


def _enum_value(value: str) -> str:
    v = value.strip()
    if not v:
        return "(blank)"
    if all(w in VOCABULARY for w in v.lower().split()):
        return v
    return f"(shape {shape(v, keep_words=False)})"


def _digest(s: str | None) -> bytes:
    return hashlib.blake2b((s or "").encode("utf-8", "surrogatepass"), digest_size=16).digest()


# ---------------------------------------------------------------- the independent reader


@dataclass
class _Frame:
    type: str
    attrs: dict[str, str]
    depth: int  # len(path) when the model element opened
    key: str  # schema key: 'Chat', 'Chat.Messages>InstantMessage', ...
    locator: str | None
    top: bool
    fields: dict[str, str] = field(default_factory=dict)  # lowercased name -> first value
    # lowercased name -> the values after the first, of a field written twice
    more: dict[str, list[str]] = field(default_factory=dict)
    child: int = 0  # how many direct children have opened, and the last one a value came from
    valued: int = 0
    parties: dict[str, list[_Wrote]] = field(default_factory=dict)
    places: dict[str, list[tuple[bool, int]]] = field(default_factory=dict)  # of each of them
    # the places of every party field, one whose party has no name or identifier included
    holds: dict[str, set[tuple[bool, int]]] = field(default_factory=dict)
    # (named, path, file_id): a file_id is resolved through taggedFiles once the read ends
    attachments: list[tuple[bool, str | None, str | None]] = field(default_factory=list)
    # attachment names and MIME types as written
    att_written: list[tuple[str, str | None]] = field(default_factory=list)
    # each attachment's (name, path, file id, MIME type) as read, to resolve its name and file
    # as the importer does (held copies)
    att_full: list[tuple[str | None, str | None, str | None, str | None]] = field(
        default_factory=list
    )
    entries: list[str] = field(default_factory=list)
    user_ids: list[str] = field(default_factory=list)  # UserID entries, for a UserAccount
    msg_seen: Counter[str] = field(default_factory=Counter)
    related_seen: int = 0
    # a copy under some record's RelatedModels, or inside one: never part of its holder, and
    # never one of the package's own records (it is matched to them by content instead)
    related: bool = False
    is_message: bool = False  # a message record: top-level, in a chat, or a copy of one
    # a copy of a call, contact or account, or one a call, contact or account holds (any type):
    # matched to the record holding it, in the row of `record_kind`
    record_copy: bool = False
    record_kind: str | None = None
    embedded: bool = False  # a message embedded in a message (EmbeddedInstantMessage)
    embedded_seen: int = 0
    embedded_said: list[tuple[object, ...]] = field(default_factory=list)  # _said() of each
    labels: list[str] = field(default_factory=list)  # Labels values, and MessageExtraData's
    # (holder, identifier, says owner) of each party with an identifier and IsPhoneOwner written
    # true or false (not empty), for the owner-marks ruling
    marks: list[tuple[str, str, bool]] = field(default_factory=list)
    # IsPhoneOwner true/false on each From party (or party with Role From), even one naming no
    # one, with its identifier: what the sender's own entries say; and how many From parties
    from_marks: list[tuple[str | None, str | None, bool]] = field(default_factory=list)
    from_count: int = 0
    # a To (or party with a receiver's role) marked IsPhoneOwner true, even one naming no one
    to_owner_mark: bool = False
    # (holder, Role, IsPhoneOwner) as written of each party naming no one: a From or To of only
    # a mark changes what the sides table stores, so a copy must match it too (ufdr's key)
    unnamed_marks: list[tuple[str, str | None, str | None]] = field(default_factory=list)
    # the holders (from, to, parties, participants, ...) of every party marked IsPhoneOwner
    # true, named or not: which of them name the owner depends on the record (_owner_named)
    true_holders: set[str] = field(default_factory=set)
    # the holders of every party writing its role or mark twice with two values (or, with no
    # identifier, its name); each party's identifiers when it writes several, compared once the
    # app is known (_says_two); and what its parties write again, whatever the field
    party_twice: set[str] = field(default_factory=set)
    party_idents: list[tuple[str, tuple[str, ...]]] = field(default_factory=list)
    parties_again: list[tuple[str, tuple[str, ...]]] = field(default_factory=list)


@dataclass
class _Kind:
    """What the reader saw for one model kind."""

    count: int = 0
    fields: Counter[str] = field(default_factory=Counter)  # 'Body (field)'
    attributes: Counter[str] = field(default_factory=Counter)
    other_elements: Counter[str] = field(default_factory=Counter)
    value_types: Counter[str] = field(default_factory=Counter)  # 'TimeStamp: TimeStamp'
    value_attributes: Counter[str] = field(default_factory=Counter)


@dataclass
class MessageRec:
    locator: str
    type: str
    model_id: str | None
    body: bytes  # blake2b of the body as written ('' when absent)
    body_present: bool
    ts_raw: str | None
    sender: str | None  # identifier, else name, of the stated sender
    sender_owner: bool  # the sender party says IsPhoneOwner
    recipient_owner: bool  # a stated recipient says IsPhoneOwner
    recipients: list[str]  # identifiers (else names) of stated recipients
    # each filled Direction, Folder and Status as written
    directions: tuple[str, ...]
    folders: tuple[str, ...]
    statuses: tuple[str, ...]
    state: str | None
    att_refs: list[tuple[bool, str | None, str | None]]
    attachments: int = 0  # set when the read ends (file ids need taggedFiles)
    attachment_files: int = 0  # attachments naming a path that is in the package
    # identifiers only: Mabillon links a party to the phone's own account by identifier, never by
    # a name that happens to read like one
    sender_ident: str | None = None
    recipient_idents: list[str] = field(default_factory=list)
    times: tuple[str, ...] = ()  # each filled time as written
    party_twice: frozenset[str] = frozenset()  # _Frame.party_twice
    party_idents: tuple[tuple[str, tuple[str, ...]], ...] = ()  # _Frame.party_idents
    again: tuple[object, ...] = ()  # every field it or a party of it writes again (_again)
    att_written: tuple[tuple[str, str | None], ...] = ()  # sorted (name, MIME), as written
    ident: str | None = None  # the Identifier field (message id, GUID or content:// row)
    # its Type field, else "sms" or "mms" for a standalone SMS or MMS model, lower case (as the
    # importer's _kind reads it)
    kind: str = ""
    service: str | None = None  # the message service it states (package_service)
    service_said: tuple[str, ...] = ()  # all it says about one, read or not
    types_written: tuple[str, ...] = ()  # the same, as written
    # stated senders, sorted recipients (as (identifier, name, says phone owner)), then other
    # parties with role
    parties_written: tuple[object, ...] = ()
    froms: tuple[_Named, ...] = ()  # its senders
    # app, then Direction, Folder and Status, each as written
    meta_written: tuple[str | None, ...] = ()
    marks: tuple[tuple[str, str, bool], ...] = ()  # _Frame.marks of its own parties
    from_marks: tuple[tuple[str | None, str | None, bool], ...] = ()  # _Frame.from_marks
    from_count: int = 0  # _Frame.from_count
    # _Frame.unnamed_marks: (holder, Role, IsPhoneOwner) of its parties naming no one
    unnamed_marks: tuple[tuple[str, str | None, str | None], ...] = ()
    true_holders: frozenset[str] = frozenset()  # _Frame.true_holders
    embedded_written: tuple[tuple[object, ...], ...] = ()  # _said() of each embedded message
    forwarded: bool = False  # a Forwarded label, as the importer reads one
    body_written: bool = False  # a body field is there, even an empty one
    # carved, and decoding confidence stated and not High: the marks the importer flags
    recovery: tuple[bool, bool] = (False, False)
    att_full: list[tuple[str | None, str | None, str | None, str | None]] = field(
        default_factory=list
    )
    # each attachment as (name, its file's path in the package or None, MIME type), the name
    # read as the importer reads it: the stated name, else the file name of its path ("" when
    # it has neither), set when the read ends
    att_resolved: tuple[tuple[str, str | None, str | None], ...] = ()


@dataclass(frozen=True)
class _CallWords:
    """What a call's direction is read from, as CallRec holds it."""

    statuses: tuple[str, ...]
    stated: tuple[str, ...]


@dataclass
class CallRec:
    locator: str
    model_id: str | None
    ts_raw: str | None
    times: tuple[str, ...]  # each filled time and each filled length as written
    durations: tuple[str, ...]
    # one of its parties says two things of itself; its callers and its callees
    party_twice: bool
    callers: tuple[_Named, ...]
    callees: tuple[_Named, ...]
    statuses: tuple[str, ...]  # each Status, as written
    stated: tuple[str, ...]  # each Direction and Type, as written
    sender: str | None
    recipient: str | None
    state: str | None
    # the owner's mark on the stated caller and callee, and the parties with no role, in the
    # order written
    sender_owner: bool = False
    recipient_owner: bool = False
    unroled: tuple[_Named, ...] = ()
    # the stated caller and callee written IsPhoneOwner false
    sender_not_owner: bool = False
    recipient_not_owner: bool = False
    sender_ident: str | None = None
    recipient_ident: str | None = None
    app: str | None = None  # its Source as written
    app_not_named: bool = False  # 'Unspecified App Call', or a service id with no Source
    video: tuple[str, ...] = ()  # each VideoCall it writes, and each Direction, Type and Status
    words: tuple[str, ...] = ()  # (_word)


@dataclass
class ContactRec:
    locator: str
    name: bytes
    entries: int


class Tally:
    """Streams report.xml once through expat and keeps counts, value shapes and one small
    summary per record; never the record text itself (bodies are kept as hashes)."""

    def __init__(self, members: set[str]) -> None:
        self.members = members  # lowercased package member paths, for attachment files
        # SHA-256 of each package file an attachment of a held copy or its kept message names,
        # read by run() from the package itself (lowercased member path -> hex digest)
        self.file_digests: dict[str, str] = {}
        self.path: list[str] = []
        self.attr_stack: list[dict[str, str]] = []
        self.frames: list[_Frame] = []
        self.root: str | None = None
        self.namespace: str | None = None
        self.project_attrs: dict[str, str] = {}
        self.extraction_types: Counter[str] = Counter()
        self.partial_extractions = 0
        self.metadata_items = 0
        self.metadata_names: set[str] = set()
        self.meta_values: dict[str, str] = {}  # metadata name key -> value (kept in memory only)
        self.tagged_files = 0
        self.tagged_paths: dict[str, str] = {}  # taggedFiles file id -> its "Local Path"
        self.tagged_conflicts: set[str] = set()  # ids listed twice with different paths
        self._tagged: tuple[str, list[str]] | None = None
        self._tagged_id: str | None = None
        self.kinds: dict[str, _Kind] = {}
        self.top_counts: Counter[str] = Counter()
        self.shapes: dict[str, Counter[str]] = {}  # 'InstantMessage.TimeStamp' -> shape counts
        self.enums: dict[str, Counter[str]] = {}
        self.messages: dict[str, MessageRec] = {}
        self.calls: dict[str, CallRec] = {}
        self.contacts: dict[str, ContactRec] = {}
        self.user_accounts: dict[str, str | None] = {}  # locator -> expected identifier
        # (app slug, identifier) of each UserAccount: the phone's own accounts, within their
        # app as the importer marks them (Claude review on #325)
        self.owner_keys: set[tuple[str, str]] = set()
        # every identifier any party marks IsPhoneOwner true: the importer may hold it as the
        # owner's once every record is read (rows M7, M11-M14 of docs/ingest/sides.md)
        self.owner_marked: set[str] = set()
        self.owner_marked_names: set[str] = set()  # names of parties with no identifier
        # a UserAccount naming the same app and identifier as an earlier one: Mabillon keeps one
        # account for both, at the earlier locator
        self.account_repeats: set[str] = set()
        self._account_keys: set[tuple[str, str]] = set()
        self.ids: Counter[str] = Counter()  # model ids of messages and calls
        self.repeats: set[str] = set()  # locators whose model id an earlier record had
        self.related_roots: Counter[str] = Counter()  # models under RelatedModels, by type
        # copies of messages under RelatedModels (at a record's locator + /Related[n]): matched
        # by content to the package's own messages, never counted as one of them
        self.related_messages: dict[str, MessageRec] = {}
        # messages embedded in a record's message (at its locator + /Embedded[n]), by content
        self.embedded: dict[str, MessageRec] = {}
        # what each call, contact and account says (see _record_said), and each copy of one,
        # or held by one (with the row it is counted in)
        self.record_said: dict[str, tuple[object, ...]] = {}
        self.related_records: dict[str, tuple[str, tuple[object, ...]]] = {}
        # what each chat (or copied chat) says around its messages: app, id, name, participants
        self.chat_context: dict[str, tuple[object, ...]] = {}
        # each chat's members with IsPhoneOwner written true or false: (identifier, says owner)
        self.chat_marks: dict[str, tuple[tuple[str, bool], ...]] = {}
        self._capture: tuple[_Frame, str, list[str]] | None = None
        self._label: tuple[_Frame, list[str]] | None = None  # a Labels value being read
        self._item: list[str] | None = None
        self._item_name = ""

    # expat handlers ------------------------------------------------------

    def start(self, name: str, attrs: dict[str, str]) -> None:
        ns, _, local = name.rpartition(" ")
        parent = self.path[-1] if self.path else None
        if not self.path:
            self.root, self.namespace, self.project_attrs = local, ns or None, dict(attrs)
        self.path.append(local)
        self.attr_stack.append(attrs)
        depth = len(self.path)
        frame = self.frames[-1] if self.frames else None

        if local == "model" and "decodedData" in self.path:
            mtype = attrs.get("type", "")
            if parent == "modelType" and depth >= 3 and self.path[-3] == "decodedData":
                mtype = mtype or self.attr_stack[-2].get("type", "")
                self.top_counts[mtype] += 1
                f = _Frame(mtype, dict(attrs), depth, mtype, f"{mtype}[{self.top_counts[mtype]}]",
                           True, is_message=mtype in TOP_MESSAGE_TYPES)  # fmt: skip
            elif frame is not None and parent == "RelatedModels":
                # a copy of another record, kept by the package beside the record holding it
                frame.related_seen += 1
                loc = f"{frame.locator or frame.key}/Related[{frame.related_seen}]"
                key = f"{frame.type}.RelatedModels>{mtype}"
                f = _Frame(mtype, dict(attrs), depth, key, loc, False, related=True)
                # a copy of a message is a message, whatever its type is named, as its holder
                f.is_message = mtype in TOP_MESSAGE_TYPES or (
                    (frame.is_message or frame.embedded) and mtype != "Chat"
                )
                # a copy of a call, contact or account, or any copy one of them holds (one of
                # another type never says the same, so it is listed); not one under a message,
                # which is a message itself
                if not f.is_message and mtype != "Chat":
                    f.record_copy = (
                        mtype in COPY_KINDS
                        and (frame.top or frame.record_copy or frame.type == "Chat")
                        or (frame.type in COPY_KINDS and (frame.top or frame.record_copy))
                        or (frame.record_copy and mtype == frame.type)
                    )
                    if f.record_copy:
                        f.record_kind = (
                            mtype if mtype in COPY_KINDS else frame.record_kind or (frame.type)
                        )
                self.related_roots[mtype] += 1
            elif frame is not None and parent in ("modelField", "multiModelField"):
                fname = self.attr_stack[-2].get("name", "")
                loc = None
                if (
                    (frame.top or (frame.related and frame.key.endswith("RelatedModels>Chat")))
                    and frame.type == "Chat"
                    and frame is self.frames[-1]
                    and parent == "multiModelField"
                    and depth == frame.depth + 2
                    and (fname.lower() == "messages" or mtype in CHAT_MESSAGE_TYPES)
                ):
                    frame.msg_seen[fname] += 1
                    loc = f"{frame.locator}/{fname}[{frame.msg_seen[fname]}]"
                embedded = (
                    # a copy of another type than a call, contact or account is keyed as the
                    # importer keys a message, embedded messages and all
                    (
                        frame.is_message
                        or frame.embedded
                        or (frame.record_copy and frame.type not in COPY_KINDS)
                    )
                    and frame is self.frames[-1]
                    and depth == frame.depth + 2
                    and fname.lower() == "embeddedinstantmessage"
                )
                if embedded:
                    frame.embedded_seen += 1
                    if frame.locator is not None:
                        loc = f"{frame.locator}{ufdr.EMBEDDED_STEP}{frame.embedded_seen}]"
                key = f"{frame.type}.{fname}>{mtype}"
                f = _Frame(mtype, dict(attrs), depth, key, loc, False, related=frame.related,
                           is_message=loc is not None and not embedded,
                           embedded=embedded)  # fmt: skip
            else:
                return
            kind = self.kinds.setdefault(f.key, _Kind())
            kind.count += 1
            kind.attributes.update(attrs.keys())
            for a in ("deleted_state", "decoding_confidence"):
                if a in attrs:
                    self.enums.setdefault(f"{f.key}@{a}", Counter())[_enum_value(attrs[a])] += 1
            self.frames.append(f)
            return

        if frame is not None and depth == frame.depth + 1:  # a direct child of a model
            frame.child += 1
            kind = self.kinds[frame.key]
            if local in ("field", "multiField", "modelField", "multiModelField") or "name" in attrs:
                kind.fields[f"{attrs.get('name', '')} ({local})"] += 1
            else:
                kind.other_elements[local] += 1
            return
        if (
            frame is not None
            and local == "value"
            and parent == "field"
            and depth == frame.depth + 2
        ):
            fname = self.attr_stack[-2].get("name", "")
            kind = self.kinds[frame.key]
            kind.value_types[f"{fname}: {attrs.get('type', '')}"] += 1
            kind.value_attributes.update(attrs.keys())
            # the first value of each field, one written twice included
            if self._capture is None and frame.valued != frame.child:
                self._capture = (frame, fname, [])
                frame.valued = frame.child
            return
        if (
            frame is not None
            and local == "value"
            and parent == "multiField"
            and depth == frame.depth + 2
            and self.attr_stack[-2].get("name", "").lower() == "labels"
        ):
            self._label = (frame, [])
            return
        if frame is not None:
            return

        if local == "extractionInfo":
            self.extraction_types[attrs.get("type", "")] += 1
            if (attrs.get("IsPartialData") or "").lower() in _TRUE:
                self.partial_extractions += 1
        elif local == "file" and parent == "taggedFiles":
            self.tagged_files += 1
            self._tagged_id = attrs.get("id") or None
        elif local == "item" and "taggedFiles" in self.path:
            if self._tagged_id and ufdr._key(attrs.get("name", "")) == "localpath":
                self._tagged = (self._tagged_id, [])
        elif local == "item" and "decodedData" not in self.path and "taggedFiles" not in self.path:
            self.metadata_items += 1
            self._item, self._item_name = [], attrs.get("name", "")

    def end(self, name: str) -> None:
        local = self.path.pop()
        self.attr_stack.pop()
        if self._label is not None and local == "value":
            self._label[0].labels.append("".join(self._label[1]))
            self._label = None
            return
        if self._capture is not None and local == "value":
            frame, fname, parts = self._capture
            if len(self.path) == frame.depth + 1:
                if (low := fname.lower()) in frame.fields:
                    again = "".join(parts)
                    if again.strip() and not frame.fields[low].strip():
                        # the first value that is not blank is the field's
                        frame.fields[low], again = again, frame.fields[low]
                    frame.more.setdefault(low, []).append(again)
                else:
                    frame.fields[fname.lower()] = "".join(parts)
                    self._observe(frame, fname, "".join(parts))
                self._capture = None
            return
        if local == "item" and self._tagged is not None:
            fid, parts = self._tagged
            if path := "".join(parts).strip():
                ufdr._add_tagged(self.tagged_paths, self.tagged_conflicts, fid, path)
            self._tagged = None
            return
        if local == "file" and self._tagged_id is not None and "taggedFiles" in self.path[-1:]:
            self._tagged_id = None
            return
        if local == "item" and self._item is not None:
            key = ufdr._key(self._item_name)
            self.metadata_names.add(key)
            self.meta_values.setdefault(key, "".join(self._item).strip())
            self._item = None
            return
        if local == "model" and self.frames and len(self.path) + 1 == self.frames[-1].depth:
            f = self.frames.pop()
            holder = self.attr_stack[-1].get("name", "") if self.path else ""
            self._close(f, holder.lower())

    def chars(self, data: str) -> None:
        if self._label is not None:
            self._label[1].append(data)
        elif self._capture is not None:
            self._capture[2].append(data)
        elif self._item is not None:
            self._item.append(data)
        elif self._tagged is not None:
            self._tagged[1].append(data)

    # records -------------------------------------------------------------

    def _observe(self, frame: _Frame, fname: str, value: str) -> None:
        low = fname.lower()
        label = f"{frame.key}.{fname}"
        if low in (*CALL_TS, "duration", "dateread", "datedelivered", "lastactivity"):
            self.shapes.setdefault(label, Counter())[shape(value)] += 1
        elif low in ENUM_FIELDS and frame.type != "Attachment":
            self.enums.setdefault(label, Counter())[_enum_value(value)] += 1

    def _close(self, f: _Frame, holder: str) -> None:
        parent = self.frames[-1] if self.frames else None
        if (
            f.related
            and (f.is_message or f.record_copy)
            and f.locator is not None
            and f.locator.rpartition("/")[2].startswith("Related[")
        ):
            # a copy is a record of its own whatever its type is named (a Party, say), never
            # part of the record holding it
            self._related(f)
            return
        if parent is not None and holder in ("attachments", "attachment"):
            name = _first(f.fields, ATT_NAME)
            path = _first(f.fields, ATT_PATH)
            parent.attachments.append((bool(name) or bool(path), path, f.attrs.get("file_id")))
            # name and MIME type as written: the importer stores both for the record
            written = _first_raw(f.fields, ATT_NAME) or ""
            parent.att_written.append((written, _first_raw(f.fields, ufdr.ATT_MIME_FIELDS)))
            parent.att_full.append(
                (name, path, f.attrs.get("file_id"), _first_raw(f.fields, ufdr.ATT_MIME_FIELDS))
            )
            return
        if parent is not None and holder == "messageextradata":
            # labels the importer reads to mark its message forwarded; an older package writes a
            # model of this type for one, with no label
            if f.type.lower() == "forwardedmessagedata":
                parent.labels.append("Forwarded")
            parent.labels.append(_text(f.fields.get("label")) or "")
            parent.labels.extend(f.labels)
            return
        if parent is not None and holder == "entries":
            if ufdr.PICTURE_TYPE_RE.search(f.type):  # an image link, not an identifier
                return
            v = _first(f.fields, ("value", "identifier", "number", "address"))
            if v and v not in parent.entries:
                parent.entries.append(v)
            if v and ufdr._key(f.type) == "userid":
                parent.user_ids.append(v)
            return
        if parent is not None and (f.type == "Party" or holder in PARTY_HOLDERS):
            ident = _text(f.fields.get("identifier"))
            name = _text(f.fields.get("name"))
            role = (_text(f.fields.get("role")) or "").lower()
            if holder in _MARK_HOLDERS:
                parent.parties_again += _differing(f)
                # one party saying two things of itself (row M1' of docs/ingest/sides.md)
                if (
                    len({v.lower() for v in _written(f, "role")}) > 1
                    or len({_mark(v) for v in _written(f, "isphoneowner")}) > 1
                    or (ident is None and len({_plain(v) for v in _written(f, "name")}) > 1)
                ):
                    parent.party_twice.add(holder)
                if len(idents := _written(f, "identifier")) > 1:
                    parent.party_idents.append((holder, tuple(idents)))
            said = (_text(f.fields.get("isphoneowner")) or "").lower()
            # a Participants of its own names a side only in a top-level SMS or MMS
            placed = holder != "participants" or (parent.top and parent.type in ("SMS", "MMS"))
            if holder == "from" or (placed and role == "from"):
                parent.from_count += 1
                if said in _TRUE or said in _FALSE:
                    parent.from_marks.append((ident, name, said in _TRUE))
            if (holder == "to" or (placed and role in ("to", "cc", "bcc"))) and said in _TRUE:
                parent.to_owner_mark = True  # R of docs/ingest/sides.md (Claude review, #325)
            if said in _TRUE:
                parent.true_holders.add(holder)
            if said in _TRUE and ident is not None:
                self.owner_marked.add(ident)
            elif said in _TRUE and name is not None:
                self.owner_marked_names.add(name)  # a name-only party's account holds the name
            if ident is None and name is None and holder in _MARK_HOLDERS:
                raw_role, raw_mark = f.fields.get("role"), f.fields.get("isphoneowner")
                parent.unnamed_marks.append((holder, raw_role, raw_mark))
            place = (self.path[-1] == "multiModelField", parent.child)
            parent.holds.setdefault(holder, set()).add(place)
            if ident is not None or name is not None:
                owner = said in _TRUE
                # (identifier, name, role, marked true, marked false)
                parent.parties.setdefault(holder, []).append(
                    (ident, name, role, owner, said in _FALSE)
                )
                # the field of the holder it is in: a list or not, then its place
                parent.places.setdefault(holder, []).append(place)
                if ident is not None and (owner or said in _FALSE):
                    parent.marks.append((holder, ident, owner))
            return
        if f.embedded:
            # part of what its message says; a record of its own only to its copies
            rec = self._message_rec(f)
            if parent is not None:
                parent.embedded_said.append(_said(rec))
            if f.locator is not None:
                self.embedded[f.locator] = rec
            return
        if f.locator is None:
            return
        if f.type == "Chat":
            self.chat_marks[f.locator] = tuple((i, o) for h, i, o in f.marks if h == "participants")
            self.chat_context[f.locator] = (
                _first_raw(f.fields, ("source",)),
                _first_raw(f.fields, ufdr.CHAT_ID_FIELDS),
                _first_raw(f.fields, ufdr.CHAT_NAME_FIELDS),
                # IsPhoneOwner false too, and members of only a mark, as the importer's key
                tuple((p[0], p[1], p[3], p[4]) for p in f.parties.get("participants", [])),
                tuple(x for x in f.unnamed_marks if x[0] == "participants"),
                # any member marked the owner's, named, unnamed or name-only (row M12)
                "participants" in f.true_holders,
                (
                    "participants" in f.party_twice,
                    tuple(i for h, i in f.party_idents if h == "participants"),
                ),
                _again(f),
            )
        if f.related:
            if f.is_message or f.record_copy:
                self._related(f)
            return
        if f.top and f.type in COPY_KINDS:
            self.record_said[f.locator] = _record_said(f)
        if f.top and f.type == "UserAccount":
            u = _text(f.fields.get("username"))
            ident = u or next(iter(f.user_ids), None) or next(iter(f.entries), None)
            if ident is not None:  # one with no identifier is skipped, and listed
                self.user_accounts[f.locator] = ident
                key = (ufdr._slug(_text(f.fields.get("source")) or "unknown"), ident)
                self.owner_keys.add(key)  # the importer marks this account as the owner's
                if key in self._account_keys:
                    self.account_repeats.add(f.locator)
                self._account_keys.add(key)
        elif (f.top and f.type in TOP_MESSAGE_TYPES) or not f.top:
            self._message(f)
        elif f.type == "Call":
            self._call(f)
        elif f.type == "Contact":
            self.contacts[f.locator] = ContactRec(
                f.locator, _digest(_text(f.fields.get("name"))), len(f.entries)
            )

    def _related(self, f: _Frame) -> None:
        loc = f.locator or ""
        if f.is_message:
            self.related_messages[loc] = self._message_rec(f)
        else:
            said = (
                _record_said(f)
                if f.type in COPY_KINDS
                # another type: the importer keys it as it keys a message
                else ("another type", _said(self._message_rec(f)))
            )
            self.related_records[loc] = (f.record_kind or f.type, said)

    def _repeat(self, f: _Frame) -> None:
        mid = f.attrs.get("id")
        if mid:
            self.ids[mid] += 1
            if self.ids[mid] > 1 and f.locator:
                self.repeats.add(f.locator)

    def _message(self, f: _Frame) -> None:
        if f.locator is None:
            return
        self._repeat(f)
        self.messages[f.locator] = self._message_rec(f)

    def _message_rec(self, f: _Frame) -> MessageRec:
        said = _placed(f, True)  # all it writes: two copies of a message are compared by it
        # its sides: a Participants of its own names them only in a top-level SMS or MMS
        senders, recips, _others = _placed(f, f.top and f.type in ("SMS", "MMS"))
        body = _whole_body(f)
        s = _first_named(senders)
        return MessageRec(
            locator=f.locator or "",
            type=f.type,
            model_id=f.attrs.get("id"),
            body=_digest(body),
            body_present=body is not None and body != "",
            ts_raw=_first_raw(f.fields, TS),
            times=_filled(f, TS),
            sender=(s[0] or s[1]) if s else None,
            sender_owner=bool(s and s[3]),
            recipient_owner=any(p[3] for p in recips) or f.to_owner_mark,
            recipients=[p[0] or p[1] or "" for p in recips],
            sender_ident=s[0] if s else None,
            recipient_idents=[p[0] for p in recips if p[0]],
            directions=tuple(_written(f, "direction")),
            folders=tuple(_written(f, "folder")),
            statuses=tuple(_written(f, "status")),
            state=_state(f),
            att_refs=list(f.attachments),
            att_written=tuple(sorted(f.att_written, key=repr)),
            att_full=list(f.att_full),
            ident=_text(f.fields.get("identifier")),
            kind=(_text(f.fields.get("type")) or (f.type if f.type in ("SMS", "MMS") else ""))
            .strip()
            .lower(),
            service=package_service(_written(f, "type", "messagetype")),
            service_said=tuple(sorted(set(_every(f, "type", "messagetype")))),
            types_written=tuple(_written(f, "type", "messagetype")),
            body_written=body is not None,
            # IsPhoneOwner false too, and the marks of parties naming no one: the importer's
            # copy key holds both (Claude review on #325)
            parties_written=(
                tuple((p[0], p[1], p[3], p[4]) for p in said[0]),
                tuple(sorted(((p[0], p[1], p[3], p[4]) for p in said[1]), key=repr)),
                # in the order written: the mapper takes the first one not the phone's owner
                tuple((p[2], (p[0], p[1], p[3], p[4])) for p in said[2]),
                tuple(f.unnamed_marks),
            ),
            embedded_written=tuple(f.embedded_said),
            unnamed_marks=tuple(f.unnamed_marks),
            true_holders=frozenset(f.true_holders),
            forwarded=any(is_forwarded_label(v) for v in [*f.labels, *_every(f, "label")]),
            recovery=ufdr._recovery(f.attrs, _first(f.fields, ("carved", "iscarved"))),
            meta_written=tuple(
                _first_raw(f.fields, (n,)) for n in ("source", "direction", "folder", "status")
            ),
            marks=tuple(f.marks),
            from_marks=tuple(f.from_marks),
            from_count=f.from_count,
            party_twice=frozenset(f.party_twice),
            party_idents=tuple(f.party_idents),
            again=_again(f),
            froms=tuple((p[0], p[1], bool(p[3])) for p in senders),
        )

    def _finish(self) -> None:
        """Count each message's attachments once taggedFiles (which may follow the records)
        has been read: an attachment may name its file only through file_id."""
        for x in self.messages.values():
            paths = [
                p or (self.tagged_paths.get(fid) if fid else None) for _n, p, fid in x.att_refs
            ]
            x.attachments = sum(
                1 for (named, _p, _f), p in zip(x.att_refs, paths, strict=True) if named or p
            )
            x.attachment_files = sum(1 for p in paths if p and _member(p) in self.members)
            resolved = []
            for name, path, fid, mime in x.att_full:
                p = path or (self.tagged_paths.get(fid) if fid else None)
                n = name or (PurePosixPath(p.strip().replace("\\", "/")).name if p else "")
                member = _member(p) if p and _member(p) in self.members else None
                resolved.append((" ".join(n.splitlines()).strip(), member, mime))
            x.att_resolved = tuple(resolved)

    def _call(self, f: _Frame) -> None:
        if f.locator is None:
            return
        self._repeat(f)
        statuses, stated = tuple(_written(f, "status")), tuple(_written(f, "direction", "type"))
        way = call_direction(_CallWords(statuses, stated))
        frm, to, unroled = _call_places(f, way)
        others = [p for p in unroled if not p[3] and not any(p is q for q in frm + to)]
        read = [p for h in ("from", "to", "parties") for p in _of_last_field(f, h)]
        if any(_not_known(side, others, read) for side in ((frm, to) if frm or to else (others,))):
            frm, to, unroled = _call_places(f, way, read)
        caller, callee = _first_named(frm), _first_named(to)
        self.calls[f.locator] = CallRec(
            locator=f.locator,
            model_id=f.attrs.get("id"),
            ts_raw=_first_raw(f.fields, CALL_TS),
            times=_filled(f, TS) or _filled(f, CALL_TS),
            durations=_filled(f, ("duration",)),
            party_twice=_says_two(
                bool(f.party_twice & {"from", "to", "parties"}),
                [i for h, i in f.party_idents if h in ("from", "to", "parties")],
                _calls_app(_text(f.fields.get("source"))),
            )
            or any(
                _marks_clash(side, _calls_app(_text(f.fields.get("source"))))
                for side in (
                    frm,
                    to,
                    unroled,
                )
            ),
            callers=tuple((p[0], p[1], bool(p[3])) for p in frm),
            callees=tuple((p[0], p[1], bool(p[3])) for p in to),
            statuses=statuses,
            stated=stated,
            sender=(caller[0] or caller[1]) if caller else None,
            recipient=(callee[0] or callee[1]) if callee else None,
            state=_state(f),
            sender_owner=any(p[3] for p in frm),
            recipient_owner=any(p[3] for p in to),
            unroled=tuple((p[0], p[1], bool(p[3])) for p in unroled),
            # a group call's other callees carry the mark: only a side with none left for the
            # owner disagrees (docs/ingest/sides.md, row C5/C6)
            sender_not_owner=bool(frm) and all(p[4] for p in frm),
            recipient_not_owner=bool(to) and all(p[4] for p in to),
            sender_ident=caller[0] if caller else None,
            recipient_ident=callee[0] if callee else None,
            app=_text(f.fields.get("source")),
            app_not_named=(_text(f.fields.get("source")) or "").lower() == "unspecified app call"
            or not _text(f.fields.get("source"))
            and bool(_text(f.fields.get("serviceidentifier"))),
            video=tuple(_every(f, "videocall")),
            words=tuple(_every(f, "direction", "type", "status")),
        )

    # driving -------------------------------------------------------------

    def read(self, stream: IO[bytes]) -> None:
        p = expat.ParserCreate(namespace_separator=" ")
        p.buffer_text = True
        p.StartElementHandler = self.start
        p.EndElementHandler = self.end
        p.CharacterDataHandler = self.chars
        p.StartDoctypeDeclHandler = ufdr._refuse_doctype
        p.EntityDeclHandler = ufdr._refuse_entity
        p.SetParamEntityParsing(expat.XML_PARAM_ENTITY_PARSING_NEVER)
        try:
            while chunk := stream.read(ufdr.CHUNK):
                p.Parse(chunk, False)
            p.Parse(b"", True)
        except expat.ExpatError as err:
            raise ValueError(f"report.xml is not well-formed XML ({err})") from err
        self._finish()


def _placed(f: _Frame, participants: bool) -> tuple[list[_Wrote], list[_Wrote], list[_Wrote]]:
    """A message's senders, its receivers and its parties with neither role, in the order
    written; `participants`: whether its own Participants count."""
    senders, recips = list(f.parties.get("from", [])), list(f.parties.get("to", []))
    others = []
    for p in f.parties.get("parties", []) + (
        f.parties.get("participants", []) if participants else []
    ):
        if p[2] == "from":
            senders.append(p)
        elif p[2] in ("to", "cc", "bcc"):
            recips.append(p)
        else:
            others.append(p)
    return senders, recips, others


def _last_field_first(f: _Frame, side: str) -> list[_Wrote]:
    """A call's From, To or Parties: of one written in several fields the last is the call's (a list
    before a single party), as before 0.5.4; the others follow."""
    places = f.places.get(side, [])
    last = _last_fields(f.holds.get(side, set()))
    written = sorted(zip(places, f.parties.get(side, []), strict=True),
                     key=lambda x: (x[0] in last, x[0]), reverse=True)  # fmt: skip
    return [p for _place, p in written]


def _of_last_field(f: _Frame, side: str) -> list[_Wrote]:
    """The parties of the last field (list, and single party) of that name."""
    places = f.places.get(side, [])
    last = _last_fields(f.holds.get(side, set()))
    return [p for at, p in zip(places, f.parties.get(side, []), strict=True) if at in last]


def _call_places(
    f: _Frame, way: str, only: list[_Wrote] | None = None
) -> tuple[list[_Wrote], list[_Wrote], list[_Wrote]]:
    """A call's callers, callees and parties with no role; `only`: of these parties alone."""

    def named(side: str) -> list[_Wrote]:
        held = _last_field_first(f, side)
        return held if only is None else [p for p in held if any(p is q for q in only)]

    frm, to, parties = named("from"), named("to"), named("parties")
    first = [*_of_last_field(f, "from"), *_of_last_field(f, "to")]
    columns = any(p is q for p in frm + to for q in first)
    frm += [p for p in parties if p[2] == "from"]
    to += [p for p in parties if p[2] == "to"]
    unroled = [p for p in parties if p[2] not in ("from", "to")]
    lead = _lead(f)
    if (frm or to) and lead and not columns:
        # the last Parties field gives no role and another does: read as if alone (C8 to C11)
        mine, theirs = [p for p in lead if p[3]], [p for p in lead if not p[3]]
        if way == "outgoing":
            frm, to = [*mine, *frm], [*theirs, *to]
        elif way in ("incoming", "missed"):
            frm, to = [*theirs, *frm], [*mine, *to]
        else:  # no direction says which side they are on: none is stored
            frm, to = [], []
    return frm, to, unroled


def _not_known(side: list[_Wrote], others: list[_Wrote], read: list[_Wrote]) -> bool:
    """Whether the fields a call is read by name nobody on this side of it, and another field
    does, with anyone on it (or one of the `others`, whose side is not said) a name with no
    identifier and no owner's mark: whose it is is not known, and the call is read by those
    fields alone."""
    named = {_plain(p[1] or "") for p in side if p[0]}
    alone = (not p[0] and not p[3] and _plain(p[1] or "") not in named for p in side + others)
    return bool(side) and any(alone) and not any(p is q for p in side for q in read)


def _last_fields(places: set[tuple[bool, int]]) -> set[tuple[bool, int]]:
    """Of the fields of one name, the last list and the last that holds one party."""
    return {max(p for p in places if p[0] is many) for many in {p[0] for p in places}}


def _lead(f: _Frame) -> list[_Wrote]:
    """The parties of a call's last Parties fields, where none has a From or To role."""
    last = _of_last_field(f, "parties")
    return [] if any(p[2] in ("from", "to") for p in last) else last


def _first_named(side: list[_Wrote]) -> _Wrote | None:
    """The sender or caller to be stored: the first written, or, where that is a name with no
    identifier, the first that writes the same name with one."""
    if side and not side[0][0]:
        name = _plain(side[0][1] or "")
        return next((p for p in side if p[0] and _plain(p[1] or "") == name), side[0])
    return side[0] if side else None


def _state(f: _Frame) -> str | None:
    """The record state as the package writes it: an attribute, else a field, in the
    importer's order (a blank deleted_state falls through to deleted)."""
    state = f.attrs.get("deleted_state") or f.attrs.get("deleted")
    return (
        state
        if state is not None
        else _first(f.fields, ("deleted_state", "deletedstate", "recordstatus"))
    )


# a party as _Frame.parties holds it: identifier, name, role, marked the owner's, marked not
_Wrote = tuple[str | None, str | None, str, bool, bool]

# a party as two of one side are compared: identifier, name, marked the phone owner's
_Named = tuple[str | None, str | None, bool]

_MARK_HOLDERS = ("from", "to", "parties", "participants")  # as ufdr._unnamed_marks reads


def _record_said(f: _Frame) -> tuple[object, ...]:
    """What a call, contact or account says, field by field as written: the fields the
    importer maps for it."""
    recovery = ufdr._recovery(f.attrs, _first(f.fields, ("carved", "iscarved")))
    if f.type == "Call":
        ps = f.parties
        return (
            f.type,
            _first_raw(f.fields, ("source",)),
            _unlike(_filled(f, CALL_TS)),
            _first_raw(f.fields, ("duration",)),
            tuple(_first_raw(f.fields, (n,)) for n in ("direction", "type", "status", "videocall")),
            tuple(_every(f, "direction", "type", "status", "videocall")),
            # each side in the order written: the mapper takes the first party on each
            tuple((p[0], p[1], p[3], p[4]) for p in ps.get("from", [])),
            tuple((p[0], p[1], p[3], p[4]) for p in ps.get("to", [])),
            tuple((p[2], (p[0], p[1], p[3], p[4])) for p in ps.get("parties", [])),
            tuple(f.unnamed_marks),
            _state(f),
            recovery,
            _again(f),
        )
    if f.type == "Contact":
        return (
            f.type,
            _first_raw(f.fields, ("name",)),
            tuple(f.entries),
            _state(f),
            recovery,
            _again(f),
        )
    if f.type == "UserAccount":
        ident = _text(f.fields.get("username")) or next(iter(f.user_ids), None)
        return (
            f.type,
            _first_raw(f.fields, ("source",)),
            ident or next(iter(f.entries), None),
            _first_raw(f.fields, ("name",)),
            _again(f),
        )
    raise ValueError(f.type)


def _text(v: str | None) -> str | None:
    return v.strip() if v is not None and v.strip() else None


def _first(fields: dict[str, str], names: tuple[str, ...]) -> str | None:
    for n in names:
        v = _text(fields.get(n))
        if v is not None:
            return v
    return None


def _first_raw(fields: dict[str, str], names: tuple[str, ...]) -> str | None:
    for n in names:
        if n in fields:
            return fields[n]
    return None


def _mark(value: str) -> str:
    """What an IsPhoneOwner value says: true, false, or the word itself."""
    low = value.lower()
    return "true" if low in _TRUE else "false" if low in _FALSE else low


def _calls_app(app: str | None) -> str:
    """The app a call's parties are compared under. One that names none, or "Phone", is a phone
    call: its numbers are compared as those of a text message."""
    named = (app or "").strip()
    return named if named.lower() not in ("", "unknown", "phone") else "Messages"


def _says_two(twice: bool, idents: Iterable[tuple[str, ...]], app: str) -> bool:
    """Whether a party says two things of itself: `twice`, or two identifiers that are not one
    in `app`."""
    return twice or any(len({ufdr.party_key(i, app) for i in some}) > 1 for some in idents)


def _marks_clash(side: list[_Wrote], app: str) -> bool:
    """Whether one party of a side is marked the owner's in one place and not in another."""
    said: dict[object, set[str]] = {}
    for ident, name, _role, owner, not_owner in side:
        who = ("id", ufdr.party_key(ident, app)) if ident else ("name", _plain(name or ""))
        said.setdefault(who, set()).update(["yes"] * owner + ["no"] * not_owner)
    return {"yes", "no"} in said.values()


def _again(f: _Frame) -> tuple[object, ...]:
    """Every field a record, or a party of it, writes again with another value, those values
    after the first. One said twice alike says nothing more."""
    own = _differing(f)
    # a text or a time in two fields of its own (Body and Content) is one written twice too
    own += [(names[0], v[1:]) for names in (BODY, TS) if len(v := _unlike(_filled(f, names))) > 1]
    for i, (ident, name, _role, owner, not_owner) in enumerate(froms := _placed(f, False)[0]):
        same = ident == froms[0][0] and (name is None or name == froms[0][1])
        # a mark the first carries, or none
        if i and not (same and ((owner, not_owner) in ((False, False), froms[0][3:]))):
            own.append(("from", (ident or "", name or "", str(owner))))
    return tuple(sorted(own + f.parties_again))


def _differing(f: _Frame) -> list[tuple[str, tuple[str, ...]]]:
    """(field, its values after the first) of each field written again with another value."""
    said = ((k, _unlike(_filled(f, (k,)))) for k in f.more)
    return [(k, v[1:]) for k, v in said if len(v) > 1]


def _unlike(values: tuple[str, ...]) -> tuple[str, ...]:
    """The values that are not an earlier one again, spaces at the ends aside."""
    seen = [v.strip() for v in values]
    return tuple(v for i, v in enumerate(values) if v.strip() not in seen[:i])


def _filled(f: _Frame, names: tuple[str, ...]) -> tuple[str, ...]:
    """Each value of these fields that is not blank, exactly as written."""
    values = (v for n in names for v in (f.fields.get(n), *f.more.get(n, ())))
    return tuple(v for v in values if v is not None and v.strip())


def _whole_body(f: _Frame) -> str | None:
    """The text a message should be stored with: as written, or, where it writes two that differ,
    both, one under the other with a bar on a line between them."""
    texts = _filled(f, BODY)
    if len({v.strip() for v in texts}) > 1:
        return "\n‖\n".join(texts)
    return texts[0] if texts else _first_raw(f.fields, BODY)


def _one_time(times: tuple[str, ...], first: str | None) -> tuple[str | None, bool | None]:
    """(the time as it should be stored, whether the record writes two that differ, so with no
    UTC time; None when one of several is not a full ISO date and time, so neither is checked).
    Two are one when both are the same instant, the same text or, with no offset, the same clock
    time, at the precision of the one written less finely (the finer is the time); one with no
    offset beside an instant agrees when some zone in use (UTC-12 to UTC+14, in quarter hours)
    shows that instant so, and the instant is the time."""
    if len({v.strip() for v in times}) < 2:
        return (times[0] if times else first), False
    both = " | ".join(dict.fromkeys(times))
    instants = {v: iso_utc(v) for v in times}
    known = [v for v in times if instants[v] is not None]
    read = {v: instants[v] or iso_utc(f"{v.strip()}Z") for v in times}
    if None in read.values():
        return None, None
    best = min(known or times, key=_step)
    for v in times:
        step = max(_step(v), _step(best))
        ahead = _micros(read[v]) // step * step - _micros(read[best]) // step * step
        if instants[v] is None and known:  # a clock time beside an instant
            if ahead % (900 * 10**6) or not -12 * 3600 * 10**6 <= ahead <= 14 * 3600 * 10**6:
                return both, True
        elif ahead:
            return both, True
    return best, False


def _step(raw: str) -> int:
    """How finely a time is written, in microseconds: the minute, the second or a part of one."""
    m = re.search(r"\d\d:\d\d(:\d\d(?:\.(\d+))?)?", raw)
    if m is None or m[1] is None:
        return 60 * 10**6
    return 10 ** (6 - len((m[2] or "")[:6]))


def _micros(utc: str | None) -> int:
    since = datetime.fromisoformat((utc or "").replace("Z", "+00:00")) - datetime(
        1, 1, 1, tzinfo=UTC
    )
    return since // timedelta(microseconds=1)


def _plain(name: str) -> str:
    return re.sub(r"\s+", " ", name.strip()).casefold()


def _two_people(people: list[_Named], app: str) -> bool:
    """Whether any two of a side's parties are not shown to be one: two identifiers, two names
    (capitals and spaces aside), a name and an identifier written without it, or the two not
    marked the phone owner's alike."""
    for n, (first_ident, first_name, first_owner) in enumerate(people):
        for ident, name, owner in people[n + 1 :]:
            if ident is not None and first_ident is not None:
                if ufdr.party_key(ident, app) != ufdr.party_key(first_ident, app):
                    return True
            elif _plain(name or "") != _plain(first_name or ""):
                return True
            elif (ident is None) != (first_ident is None) and owner != first_owner:
                return True
    return False


def _member(path: str) -> str:
    return re.sub(r"^(?:\./|/)+", "", path.strip().replace("\\", "/")).lower()


# ---------------------------------------------------------------- independent value readings


def iso_utc(raw: str | None) -> str | None:
    """UTC for an ISO 8601 value with an offset, read independently of the importer."""
    if raw is None or not _ISO.fullmatch(raw):
        return None
    s = raw.strip().replace(" ", "T", 1)
    s = re.sub(r"[Zz]$", "+00:00", s)
    s = re.sub(r"([+-]\d{2})(\d{2})$", r"\1:\2", s)
    s = re.sub(r"\.(\d+)", lambda m: "." + m.group(1)[:6].ljust(6, "0"), s)
    try:
        dt = datetime.fromisoformat(s).astimezone(UTC)
    except (ValueError, OverflowError):
        # '2026-02-30T...', or a placeholder whose UTC time is in no year ('0001-01-01...+03:00'):
        # not a real time; the importer lists it, unread
        return None
    return dt.isoformat().replace("+00:00", "Z")


# Call statuses that say an incoming call was never answered, read separately from the
# importer (core/ingest/cellebrite_common.py, stated_call_direction): the Status as written,
# lower case with spaces, dashes and underscores removed, must start with one of these.
_UNANSWERED_STATUS = (
    "missed",
    "rejected",
    "declined",
    "notestablished",
    "unanswered",
    "notanswered",
    "noanswer",
)


_NOT_PUT_THROUGH = ("blocked", "voicemail", "answeredelsewhere", "answeredexternally")


# What an Incoming call's Type and Status may say for it to stay an answered incoming call,
# read separately from the importer: an allow-list, so any other value states no direction.
_CONNECTED_WORDS = frozenset(
    {"incoming", "received", "established", "answered", "connected", "accepted"}
)


_CALL_WORDS = {
    "incoming": "incoming",
    "received": "incoming",
    "outgoing": "outgoing",
    "dialed": "outgoing",
    "dialled": "outgoing",
    "missed": "missed",
}


# A call's kind written where a direction may be ('Voice', 'Video'), read separately from the
# importer: skipped, it neither states nor contradicts a direction.
_CALL_KIND_WORDS = frozenset(
    {
        "voice", "video", "audio", "voicecall", "videocall", "audiocall", "facetime",
        "facetimeaudio", "facetimevideo", "cellular", "voip", "wificall", "vowifi", "volte",
    }
)  # fmt: skip


# What a Direction or Type may name that says nothing of the call's direction or how it ended,
# read separately from the importer: the network, the device, the sort of call.
_NO_DIRECTION = frozenset(
    {
        "phone", "phonecall", "telephone", "telephonecall", "telephony", "cell", "cellphone",
        "cellularcall", "cellularvoice", "cellularvoicecall", "mobile", "mobilecall", "gsm",
        "voipcall", "voltecall", "wifi", "internetcall", "facetimecall", "thirdparty",
        "thirdpartyapp", "call", "groupcall", "conference", "conferencecall",
    }
)  # fmt: skip


def _squeeze(v: str) -> str:
    return re.sub(r"[\s_\-]+", "", v.lower())


_CONNECTED_PREFIXES = ("established", "answered", "connected", "accepted")


def _call_values(x: CallRec | _CallWords) -> list[str]:
    """Each value a call's direction is read from: every Direction and Type but one that only
    names a network, a device or a sort of call ('Phone'), and every Status but one that is only
    "Unknown". Never a call kind."""
    values = [v for v in x.stated if _squeeze(v) not in _NO_DIRECTION]
    values += [v for v in x.statuses if _squeeze(v).strip() != "unknown"]
    return [v.strip() for v in values if _squeeze(v) not in _CALL_KIND_WORDS]


def call_direction(x: CallRec | _CallWords) -> str | None:
    """The direction a call's Direction, Type and Status state together (`_call_values`), read
    separately from the importer and whatever column holds which value; a call kind (Voice, Video)
    is skipped, and so is a Status that is only "Unknown".
    Outgoing beside Incoming or Received states none (they disagree); Outgoing otherwise is
    outgoing whatever its status. Missed, or Incoming with a status saying missed, declined or
    never connected, is missed, unless a value says it connected (established, answered,
    connected or accepted, not answered elsewhere): then none. Incoming blocked, sent to
    voicemail or answered elsewhere, or with any value not in `_CONNECTED_WORDS`, states none.
    None when nothing states one."""
    values = _call_values(x)
    said = [_CALL_WORDS.get(v.lower().split(" ")[0]) for v in values]
    squeezed = [_squeeze(v) for v in values]
    if "outgoing" in said:
        return None if "incoming" in said else "outgoing"
    connected = any(
        v.startswith(_CONNECTED_PREFIXES) and not v.startswith(_NOT_PUT_THROUGH) for v in squeezed
    )
    if "missed" in said or (
        "incoming" in said and any(v.startswith(_UNANSWERED_STATUS) for v in squeezed)
    ):
        return None if connected else "missed"
    if "incoming" not in said:
        return None
    others = [v for v, d in zip(squeezed, said, strict=True) if d != "incoming"]
    if any(v.startswith(_NOT_PUT_THROUGH) for v in others):
        return None  # blocked, voicemail, answered elsewhere: no direction, as in LEAPP
    if any(v not in _CONNECTED_WORDS for v in others):
        return None  # a status or type not read as connected (Grok review on #297)
    return "incoming"


def call_columns_disagree(x: CallRec) -> bool:
    """A call's Direction, Type and Status state two directions: Outgoing beside Incoming or
    Received, or missed (or an Incoming call not answered) beside a status saying it connected
    (docs/ingest/sides.md)."""
    values = _call_values(x)
    said = [_CALL_WORDS.get(v.lower().split(" ")[0]) for v in values]
    squeezed = [_squeeze(v) for v in values]
    if "outgoing" in said:
        return "incoming" in said
    connected = any(
        v.startswith(_CONNECTED_PREFIXES) and not v.startswith(_NOT_PUT_THROUGH) for v in squeezed
    )
    missed = "missed" in said or (
        "incoming" in said and any(v.startswith(_UNANSWERED_STATUS) for v in squeezed)
    )
    return missed and connected


def call_sides(
    x: CallRec, owner_keys: set[tuple[str, str]] | None = None
) -> tuple[str, str | None, str | None] | None:
    """The call table of docs/ingest/sides.md, read apart from the importer: (direction,
    caller, callee) when the call's statements disagree (no side, direction unknown) or its
    parties have no role (each placed by the owner's mark and the direction); None when the
    stated caller and callee are compared as written. A party marked not the owner's says so
    only where the owner is known for the call's app: a party of the call marked the owner's,
    or a UserAccount for the app (`owner_keys`), as for messages (row M12)."""
    slug = ufdr._slug(x.app or "unknown")
    known = (
        x.sender_owner
        or x.recipient_owner
        or any(o for _i, _n, o in x.unroled)
        or any(s == slug for s, _i in owner_keys or ())
    )
    stated = call_direction(x)
    disagree = call_columns_disagree(x) or (x.sender_owner and x.recipient_owner)
    disagree = disagree or x.party_twice
    # a call the phone placed has one caller; any other that names several is read by row C13
    if stated == "outgoing" and _two_people(list(x.callers), _calls_app(x.app)):
        disagree = True
    roled = x.sender is not None or x.recipient is not None
    # one party written twice is one
    if not roled and len({i or n for i, n, o in x.unroled if o}) > 1:
        disagree = True
    if x.recipient_ident is not None and x.recipient_ident == x.sender_ident:
        disagree = True  # one identifier on both sides, of the two the call stores
    if (x.sender_owner or (known and x.recipient_not_owner)) and stated in ("incoming", "missed"):
        disagree = True
    if (x.recipient_owner or (known and x.sender_not_owner)) and stated == "outgoing":
        disagree = True
    if disagree:
        return "unknown", None, None
    if roled:
        return None
    owners = [p for p in x.unroled if p[2]]
    others = [p for p in x.unroled if not p[2]]
    theirs, phones = _only(others), _only(owners)
    if x.unroled and stated == "outgoing":
        return stated, phones, theirs
    if x.unroled and stated in ("incoming", "missed"):
        return stated, theirs, phones
    return None


def _only(side: list[_Named]) -> str | None:
    """The party a call stores on a side, the first (row C13): none where it names nobody."""
    if not side:
        return None
    ident, name, _owner = side[0]
    return ident or name or ""


# Stated message directions, read separately from the importer: Direction, Folder and Status,
# the first word of each, with the words docs/ingest/sides.md names (Claude review on #325:
# narrower sets missed a disagreement the importer reads). A message's Type is not read here:
# on a UFDR it names the kind, Sms or Mms.
_IN = dict.fromkeys(("incoming", "received", "inbox", "in"), "incoming")
_OUT = dict.fromkeys(("outgoing", "sent", "out"), "outgoing")
_DIRECTION_WORDS = {**_IN, **_OUT}
_FOLDER_WORDS = _DIRECTION_WORDS
_STATUS_WORDS = {"received": "incoming", "incoming": "incoming", "sent": "outgoing",
                 "outgoing": "outgoing"}  # fmt: skip


def _ways(values: tuple[str, ...], words: dict[str, str]) -> set[str]:
    """The directions these values, each by its first word, are words for; an outbox for none."""
    return {
        words[w]
        for v in values
        if (w := v.strip().lower().split(" ")[0]) in words and not re.match("outbox", _apart(v))
    }


def status_alone(x: MessageRec) -> bool:
    """Only the Status states the message's direction: it then sets one only beside an owner
    mark saying the same (docs/ingest/sides.md)."""
    if _ways(x.directions, _DIRECTION_WORDS) or _ways(x.folders, _FOLDER_WORDS):
        return False
    return bool(_ways(x.statuses, _STATUS_WORDS))


def from_the_app(x: MessageRec) -> bool:
    """The sender written is the tool's word for the app itself, no person (row M11' of
    docs/ingest/sides.md), read apart from the importer: "System Message", or "system"."""
    return re.fullmatch(r"\s*system(\s+message)?\s*", x.sender or "", re.IGNORECASE) is not None


def message_direction(x: MessageRec) -> str | None:
    """The direction a message's Direction, Folder and Status state together: "unknown" when
    one says sent and another received (docs/ingest/sides.md), else the one stated, else
    None."""
    said = (
        _ways(x.directions, _DIRECTION_WORDS)
        | _ways(x.folders, _FOLDER_WORDS)
        | _ways(x.statuses, _STATUS_WORDS)
    )
    if len(said) > 1:
        return "unknown"
    return next(iter(said), None)


# Row MU of docs/ingest/sides.md, read separately from the importer: the words a message's
# Direction, Folder and Status may be made of, and those that say it never left the phone.
_STATES = (
    "sent outgoing out delivered received incoming inbox in read unread seen unseen viewed opened"
    " played unknown default none message messages item items sms mms rcs i imessage text texts"
    " mail folder and by to from all recipient recipients device phone"
).split()
_NEVER_LEFT = re.compile(r"\b(?:drafts?|unsent|outbox)\b|\b(?:not|never)\b.*\bsent\b")


# a Type names the kind of message too, so only these words of it are read
_TYPE_UNSENT = re.compile(
    r"\b(?:drafts?|unsent|outbox|fail(?:ed|ure)|pending|queued|sending|unsendable|undelivered"
    r"|scheduled)\b|\b(?:not|never)\b.*\b(?:sent|delivered)\b"
)


def _apart(value: str) -> str:
    """The words of a value in lower case, apart ("NotSent", "not_sent"), its digits left out. An
    outbox, an inbox and "unsent" are one word each, however written ("OutBox", "Out-box")."""
    said = re.sub(r"[\W\d_]+", " ", re.sub(r"([a-z])([A-Z])", r"\1 \2", value)).lower().strip()
    return re.sub(r"\bsent box\b", "sent", re.sub(r"\b(?:(out|in) (?=box\b)|un (?=sent\b))",
                  lambda m: m.group().strip(), said))  # fmt: skip


def _state_fits(value: str) -> bool:
    if not re.search(r"[^\W_]", value) or re.fullmatch(r"\s*n\s*/?\s*a\s*", value.lower()):
        return True  # "-", "N/A": nothing stated
    words = _apart(value).split()
    return words != [] and set(words) <= set(_STATES)


def not_shown_as_sent(x: MessageRec, stated: str | None, owner: str | None) -> bool:
    """Row MU: a value of the message's Direction, Folder or Status that no sent or received
    message has, or a Type that says it was not sent. One the record shows as received
    is held only when it never left the phone."""
    odd = [v for v in (*x.directions, *x.folders, *x.statuses) if not _state_fits(v)]
    odd += [v for v in x.types_written if _TYPE_UNSENT.search(_apart(v))]
    if not odd:
        return False
    came = stated == "incoming" or (
        stated is None and owner != "yes" and (owner in ("no", "other") or x.recipient_owner)
    )
    return not came or any(_NEVER_LEFT.search(_apart(v)) for v in odd)


def seconds(raw: str | None) -> int | None:
    if raw is None:
        return None
    t = raw.strip()
    if re.fullmatch(r"\d+", t):
        return int(t)
    m = _TIMESPAN.fullmatch(t)
    if not m:
        return None
    d, h, mi, s = m.groups()
    return int(d or 0) * 86400 + int(h) * 3600 + int(mi) * 60 + int(s)


def state_flag(state: str | None) -> int | None:
    s = (state or "").strip().lower()
    return 0 if s == "intact" else 1 if s in ("deleted", "trash") else None


def _same_raw(stored: str | None, written: str | None) -> bool:
    """The importer keeps a time as written; a blank one is stored as no time."""
    if not (written or "").strip():
        return stored is None or not stored.strip()
    return stored == written


def _same_utc(a: str | None, b: str | None) -> bool:
    if a is None or b is None:
        return a == b
    pa = datetime.fromisoformat(a.replace("Z", "+00:00"))
    pb = datetime.fromisoformat(b.replace("Z", "+00:00"))
    return pa == pb


# ---------------------------------------------------------------- comparison


@dataclass
class Check:
    """One comparison over many records: how many were compared and which differed."""

    record: str
    name: str
    what: str
    compared: int = 0
    differ: int = 0
    not_checked: int = 0
    locators: list[str] = field(default_factory=list)

    def see(self, same: bool, locator: str) -> None:
        self.compared += 1
        if not same:
            self.differ += 1
            if len(self.locators) < MAX_LOCATORS:
                self.locators.append(locator)

    def as_dict(self) -> dict[str, object]:
        return {
            "record": self.record,
            "check": self.name,
            "what": self.what,
            "compared": self.compared,
            "differ": self.differ,
            "not_checked": self.not_checked,
            "first_differing_locators": [safe_locator(x) for x in self.locators],
        }


@dataclass
class Count:
    record: str
    in_report: int
    imported: int
    expected_not_imported: int  # same model id as an earlier record (imported once)
    missing: list[str]  # locators in report.xml Mabillon has no record for
    extra: list[str]  # Mabillon records with no model at that locator

    def as_dict(self) -> dict[str, object]:
        return {
            "record": self.record,
            "in_report_xml": self.in_report,
            "imported_by_baker": self.imported,
            "repeats_imported_once": self.expected_not_imported,
            "missing": len(self.missing),
            "first_missing_locators": [safe_locator(x) for x in self.missing[:MAX_LOCATORS]],
            "extra": len(self.extra),
            "first_extra_locators": [safe_locator(x) for x in self.extra[:MAX_LOCATORS]],
        }


@dataclass
class Result:
    shareable: dict[str, object]
    sample: list[dict[str, object]]  # private: records to compare in Cellebrite Reader
    import_error: str | None


def _counts(record: str, xml: dict, db: set[str], repeats: set[str]) -> Count:
    want = set(xml)
    rep = want & repeats
    missing = sorted(want - db - rep, key=_loc_key)
    extra = sorted(db - want, key=_loc_key)
    return Count(record, len(want), len(db), len(rep - db), missing, extra)


def _listed_copies(conn: sqlite3.Connection, src: str) -> tuple[set[str], int, int]:
    """The copies Mabillon's import listed for review as matching no record: the locators its
    coverage record lists (capped, any type) and how many message copies, and how many other
    copies, there were."""
    row = conn.execute(
        "SELECT payload_json FROM source_coverage WHERE source_id = ?", (src,)
    ).fetchone()
    if row is None:
        return set(), 0, 0
    p = json.loads(row[0])
    listed = {
        loc
        for tb in p.get("tables", []) or []
        if isinstance(tb, dict)
        for loc in (tb.get("flagged_locators") or {}).get("related_copy_unmatched", [])
    }
    counts = p.get("counts") or {}
    return (
        listed,
        int(counts.get("related_message_copies_matching_no_record", 0)),
        int(counts.get("related_record_copies_matching_no_record", 0)),
    )


def _held_twice(conn: sqlite3.Connection, src: str) -> dict[str, str]:
    """The messages the import lists as held twice: locator -> the locator it kept."""
    row = conn.execute(
        "SELECT payload_json FROM source_coverage WHERE source_id = ?", (src,)
    ).fetchone()
    if row is None:
        return {}
    held = (json.loads(row[0]).get("ufdr") or {}).get("held_twice") or {}
    return {str(k): str(v) for k, v in held.items()} if isinstance(held, dict) else {}


# The phone's own messaging, where an identifier is a phone number or an Apple ID e-mail; any
# other app's identifiers are compared exactly as written, as the import does.
_PHONE_TEXT_APPS = frozenset({"native messages", "sms", "mms", "imessage", "messages"})


def _party(ident: str | None, app: str | None) -> str | None:
    """An identifier as a copy must repeat it, by the import's rule, read independently: on the
    phone's own messaging a phone number by its digits (a number written +1 and ten digits
    without its country code 1) and an e-mail address in lower case; anything else, and any
    other app's identifier, exactly as written."""
    if ident is None:
        return None
    if (app or "").strip().lower() not in _PHONE_TEXT_APPS:
        return ident
    if "@" in ident:
        return ident.strip().lower()
    if re.fullmatch(r"\+?[\d\s().\-]{7,}", ident.strip()):
        digits = re.sub(r"\D", "", ident)
        plus_one = ident.strip().startswith("+") and len(digits) == 11 and digits[0] == "1"
        return digits[1:] if plus_one else digits
    return ident


_STORE_ROW = re.compile(r"content://(sms|mms)/(\d+)")


def _same_id(x: MessageRec, k: MessageRec) -> bool:
    """Whether two messages' Identifiers can name one message, as the import keys them: the
    same id; Google Messages' content://sms/N or content://mms/N and the store's SMS or MMS row
    N (sms with SMS, mms with MMS); or content://sms/N and a store SMS that writes no id. Two
    messages with no id at all are never a copy (the import never pairs them)."""
    a, b = x.ident, k.ident
    if a is None and b is None:
        return False
    if a is None or b is None:
        row = _STORE_ROW.fullmatch(a or b or "")
        bare = x if a is None else k
        return row is not None and row[1] == "sms" and bare.kind == "sms"
    if a == b:
        return True
    return any(
        r is not None and r[2] == other.ident and other.kind == r[1]
        for r, other in ((_STORE_ROW.fullmatch(a), k), (_STORE_ROW.fullmatch(b), x))
    )


def _norm_state(state: str | None) -> str | None:
    return state.strip().lower() if state is not None else None


_GUID = re.compile(r"[0-9A-Fa-f]{8}(?:-[0-9A-Fa-f]{4}){3}-[0-9A-Fa-f]{12}")


def _chat_of(locator: str) -> str:
    """The chat a message sits in ('Chat[3]' for 'Chat[3]/Messages[17]'), '' for a message
    outside any chat."""
    head, sep, _ = locator.rpartition("/Messages[")
    return head if sep else ""


def _thread_of(t: Tally, x: MessageRec) -> str:
    """The conversation a message is filed in: its chat's stated Id (two chats with one Id are
    one conversation, as Android 13 writes a store chat and its Google Messages twin), else the
    chat itself."""
    chat = _chat_of(x.locator)
    cid = (t.chat_context.get(chat) or (None, None))[1]
    return f"id:{cid.strip()}" if isinstance(cid, str) and cid.strip() else f"chat:{chat}"


def _app_of(t: Tally, x: MessageRec) -> str | None:
    """The app the importer files a message under: its own Source, else its chat's."""
    own = (x.meta_written[:1] or (None,))[0]
    if own is not None and own.strip():
        return own.strip()
    chat = (t.chat_context.get(_chat_of(x.locator)) or (None,))[0]
    return chat.strip() if isinstance(chat, str) and chat.strip() else None


def _att_signature(t: Tally, x: MessageRec) -> tuple[object, ...] | None:
    """Each attachment as (name, MIME type, SHA-256 of its file or None), sorted; None when
    one has no name and no file, which no copy match can compare."""
    out = []
    for name, member, mime in x.att_resolved:
        if not name:
            return None
        out.append((name, mime, t.file_digests.get(member) if member else None))
    return tuple(sorted(out, key=repr))


def _same_message(t: Tally, x: MessageRec, k: MessageRec) -> bool:
    """Whether two messages in report.xml say the same, as a copy must (see compare)."""
    # a UTC time on both sides, as the import compares them: the UFDR import reads no report
    # zone, so a time written without an offset has none and is never matched as a copy
    tx, tk = iso_utc(x.ts_raw), iso_utc(k.ts_raw)
    if tx is None or tk is None:
        return False
    gap = abs((datetime.fromisoformat(tx[:-1]) - datetime.fromisoformat(tk[:-1])).total_seconds())
    dx, dk = message_direction(x), message_direction(k)
    # a message number that is not a GUID or a content:// row is the app's own, per
    # conversation: it names one message only within it (CodeRabbit on #297)
    ids = (x.ident or "", k.ident or "")
    scoped = not any(_GUID.fullmatch(i) or _STORE_ROW.fullmatch(i) for i in ids)
    sig_x = _att_signature(t, x)
    app = _app_of(t, x)
    return (
        # the record state and recovery marks are evidence: a copy that differs in them, or
        # was recovered by carving or decoded with less than high confidence, is kept
        _norm_state(x.state) == _norm_state(k.state)
        and x.recovery == k.recovery == (False, False)
        and not (x.again or k.again)  # the kept row might not show what one writes twice
        and not (x.forwarded or k.forwarded or x.embedded_written or k.embedded_written)
        and app == _app_of(t, k)  # the same app, a chat's Source included
        and _same_id(x, k)
        and x.service_said == k.service_said  # one that says more about its service is kept
        # an app's own message number, or a match with no id on one side (by its words, as the
        # import's text key), holds only within one conversation (Claude review on #297)
        and (
            not (scoped or x.ident is None or k.ident is None)
            or _thread_of(t, x) == _thread_of(t, k)
        )
        and x.body == k.body
        and _party(x.sender, app) == _party(k.sender, app)
        # the stated recipients, all of them, as the import compares them
        and sorted(_party(r, app) or "" for r in x.recipients)
        == sorted(_party(r, app) or "" for r in k.recipients)
        # attachments by name as the importer reads it, MIME type and the file's own bytes
        and sig_x is not None
        and sig_x == _att_signature(t, k)
        and gap <= 2
        and (dx is None or dk is None or dx == dk)
    )


def _said(x: MessageRec) -> tuple[object, ...]:
    """What a message says, field by field as written (see compare)."""
    return (
        x.type,
        x.body,
        x.body_written,
        _unlike(x.times) or x.ts_raw,
        x.meta_written,
        x.service_said,
        x.parties_written,
        x.state,
        x.att_written,
        x.forwarded,
        x.embedded_written,
        x.recovery,
        x.again,
    )


def _unmatched_copies(
    t: Tally, db_msgs: set[str], said: Callable[[MessageRec], tuple[object, ...]]
) -> list[str]:
    """Locators of message copies that do not match their holder (see compare)."""
    out: list[str] = []
    chats: dict[str, list[str]] = {}  # copied chat -> its messages' locators, in order
    for loc, x in t.related_messages.items():
        head, _, last = loc.rpartition("/")
        if last.startswith("Related["):  # a copy of the message (or copy) holding it
            # the holder: a message Mabillon imported, or one it imported once under an earlier id
            if head in db_msgs or head in t.repeats:
                twin = t.messages.get(head)
            elif head in t.embedded:  # a message embedded in another
                twin = t.embedded[head]
            else:
                twin = t.related_messages.get(head)
            if twin is None or said(twin) != said(x):
                out.append(loc)
        else:  # a message of a copied chat
            chats.setdefault(head, []).append(loc)
    for chat, locs in chats.items():
        holder = chat.rpartition("/Related[")[0]
        if "/Related[" in holder:  # a chat copied inside a copied chat: matches that copy
            own = [x for loc, x in t.related_messages.items() if loc.rpartition("/")[0] == holder]
        else:
            # the holder chat's messages Mabillon imported, and those it imported once under an
            # earlier id (the importer keys those too)
            own = [x for loc, x in t.messages.items()
                   if (loc in db_msgs or loc in t.repeats)
                   and loc.rpartition("/")[0] == holder]  # fmt: skip
        # the two chats must also say the same around their messages
        mine = t.chat_context.get(holder)
        left = Counter((mine, said(x)) for x in own)
        for loc in locs:
            k = (t.chat_context.get(chat), said(t.related_messages[loc]))
            if left[k] > 0:
                left[k] -= 1
            else:
                out.append(loc)
    return sorted(out, key=_loc_key)


def _copy_count(
    record: str, copies: set[str], unmatched: list[str], listed: set[str], n_listed: int
) -> Count:
    """A row of copies: each that does not match its holder must be one the importer lists
    for review (related_copy_unmatched), else it is missing; one the importer lists that
    matches here is a disagreement too (extra)."""
    listed = listed & copies
    wrong = sorted(listed - set(unmatched), key=_loc_key)
    rest = [loc for loc in unmatched if loc not in listed]
    # the coverage record lists the first locators only; past that list (and only then), its
    # count stands in for the rest
    capped = len(listed) < n_listed
    missing = rest[max(0, n_listed - len(listed & set(unmatched))) :] if capped else rest
    n = len(copies)
    return Count(record, n, n - len(unmatched), len(unmatched) - len(missing), missing, wrong)


def _loc_key(loc: str) -> tuple[object, ...]:
    return tuple(int(p) if p.isdigit() else p for p in re.split(r"(\d+)", loc))


def _sender_owner(t: Tally, x: MessageRec) -> str | None:
    """What the message says about whether its sender is the phone's owner, read apart from the
    importer (docs/ingest/sides.md): "both", "yes" or "no" from the IsPhoneOwner marks on the
    sender's identifier across the message's own From, To and Parties (a top-level SMS or MMS
    also its Participants) and its chat's members, one number written two ways being one
    identifier on the phone's own messaging (ufdr.party_key); with none on the sender, "other" when
    another identifier there is marked as the owner's; else None."""
    chat = x.locator.split("/", 1)[0] if "/" in x.locator else None
    # as the importer reads it: a top-level SMS or MMS (sms_row) also its Participants, its app
    # its Source or SMS; any other message (message_row) its own Source, else its chat's, else
    # unknown, an empty Source being none
    sms = chat is None and x.type in ("SMS", "MMS")
    app = (x.meta_written[0] if x.meta_written else None) or None
    if app is None and chat is not None:
        said_app = (t.chat_context.get(chat) or (None,))[0]
        app = said_app if isinstance(said_app, str) and said_app else None
    app = app or ("SMS" if sms else "unknown")
    own = {"from", "to", "parties"} | ({"participants"} if sms else set())
    marks = [(i, o) for h, i, o in x.marks if h in own] + list(t.chat_marks.get(chat or "", ()))
    phone_text = app.strip().lower() in ufdr.PHONE_TEXT_APPS
    if x.sender_ident is None:
        # several Froms and a sender named only by name: only that name's own From says it
        own_said = {
            o
            for i, n, o in x.from_marks
            if x.from_count == 1
            or x.sender is None
            or (i is None and _plain(n or "") == _plain(x.sender))
        }
        if own_said == {True, False}:
            return "both"
        if own_said:
            return "yes" if True in own_said else "no"
        # with no mark, an identifier marked the owner's makes it "other" (Claude review, #325)
        other = x.sender is not None and not phone_text and any(o for _i, o in marks)
        return "other" if other else None
    key = ufdr.party_key(x.sender_ident, app)
    # a From naming another identifier, or naming none beside other Froms, is not the sender's
    own_said = {
        o
        for i, _n, o in x.from_marks
        if (ufdr.party_key(i, app) == key if i is not None else x.from_count == 1)
    }
    said = {o for i, o in marks if ufdr.party_key(i, app) == key} | own_said
    if said == {True, False}:
        return "both"
    if said:
        return "yes" if True in said else "no"
    if phone_text:
        return None  # the owner writes from a number and an Apple ID e-mail alike
    return "other" if any(o for i, o in marks if ufdr.party_key(i, app) != key) else None


def _owner_named(t: Tally, x: MessageRec) -> bool:
    """The record's own parties or its chat's members mark someone as the phone's owner, or a
    UserAccount names the owner on the message's app: only then does a party marked false say
    "not the owner" (row M12 of docs/ingest/sides.md; overseer on #325)."""
    chat = x.locator.split("/", 1)[0] if "/" in x.locator else None
    slug = ufdr._slug(_message_app(t, x))
    ctx = t.chat_context.get(chat or "")
    # the holders the importer reads (a party naming no one counts too): a chat message's own
    # From, To and Parties, a top-level SMS or MMS also its Participants (Claude review, #325)
    sms = chat is None and x.type in ("SMS", "MMS")
    own = {"from", "to", "parties"} | ({"participants"} if sms else set())
    return (
        bool(x.true_holders & own)
        or bool(ctx and ctx[5])  # a chat member marked the owner's (Claude review, #325)
        or any(s == slug for s, _i in t.owner_keys)
    )


def _owner_among_members(t: Tally, x: MessageRec) -> bool:
    """A chat message with a sender that writes no To: its receivers are the chat's other
    members, and one of them is marked the phone owner's."""
    ctx = t.chat_context.get(x.locator.split("/", 1)[0]) if "/" in x.locator else None
    to_written = bool(x.recipients) or any(
        h == "to" or (role or "").strip().lower() in ("to", "cc", "bcc")
        for h, role, _mark in x.unnamed_marks
    )
    if not ctx or to_written or x.sender is None:
        return False
    app = _message_app(t, x)
    # the sender by any From: an identifier, or a name with none
    idents = {ufdr.party_key(i, app) for i, _name, _owner in x.froms if i is not None}
    names = {_plain(n) for i, n, _owner in x.froms if i is None and n}
    return any(
        marked and not (ufdr.party_key(ident, app) in idents if ident else _plain(name) in names)
        for ident, name, marked, _not in ctx[3]  # type: ignore[attr-defined]
    )


def _message_app(t: Tally, x: MessageRec) -> str:
    """The app the importer reads a message under: its own Source, else (a chat's message)
    its chat's, else SMS for a top-level SMS or MMS, else unknown."""
    chat = x.locator.split("/", 1)[0] if "/" in x.locator else None
    sms = chat is None and x.type in ("SMS", "MMS")
    app = (x.meta_written[0] if x.meta_written else None) or None
    if app is None and chat is not None:
        said_app = (t.chat_context.get(chat) or (None,))[0]
        app = said_app if isinstance(said_app, str) and said_app else None
    return app or ("SMS" if sms else "unknown")


def sides_disagree(t: Tally, x: MessageRec) -> bool:
    """The message table of docs/ingest/sides.md, read apart from the importer: its direction
    columns disagree, its sender is marked both as the owner and as not, it says sent but its
    sender is not the owner (or a receiver is and its sender is not marked so), or it says
    received from a sender marked as the owner to no receiver marked so."""
    stated = message_direction(x)
    if stated == "unknown":
        return True
    chat = x.locator.split("/", 1)[0] if "/" in x.locator else None
    held = {"from", "to", "parties"} | (
        {"participants"} if chat is None and x.type in ("SMS", "MMS") else set()
    )
    ctx = t.chat_context.get(chat or "")
    app = _message_app(t, x)
    own_idents = [i for h, i in x.party_idents if h in held]
    member_twice, member_idents = ctx[6] if ctx else (False, ())  # type: ignore[misc]
    if _says_two(
        bool(x.party_twice & held) or member_twice, [*own_idents, *member_idents], app
    ) or _two_people(list(x.froms), app):
        return True  # row M1': a party, or the sender, written two ways
    owner = _sender_owner(t, x)
    if owner == "both":
        return True
    # the sender, by any From, also written as a receiver (imo), one number two ways too
    keys = {ufdr.party_key(i, app) for i, _name, _owner in x.froms if i is not None}
    if any(ufdr.party_key(r, app) in keys for r in x.recipient_idents):
        return True

    if stated == "outgoing":
        # marked not the owner's: only where the owner is known for the app (M4, as M12)
        no = owner == "no" and _owner_named(t, x)
        return no or owner == "other" or (x.recipient_owner and owner != "yes")
    return stated == "incoming" and owner == "yes" and not x.recipient_owner


def _word(value: str | None) -> str:
    """A value as compared for a service or a call kind: lower case, no spaces, dashes or
    underscores."""
    return re.sub(r"[\s_\-]+", "", value or "").lower()


def _written(f: _Frame, *names: str) -> list[str]:
    """Each filled value of these fields as written, one written twice included."""
    return [v for n in names for v in (f.fields.get(n), *f.more.get(n, ())) if v and _word(v)]


def _every(f: _Frame, *names: str) -> list[str]:
    """The same, as compared (_word)."""
    return [_word(v) for v in _written(f, *names)]


# iMessage inside a longer value, where no letter runs into it ('Emoji Message' names none)
_IMESSAGE_IN = re.compile(r"(?:^|[^a-z])i[\s_\-]*message", re.I)


def package_service(values: list[str]) -> str | None:
    """The message service a message's Type and MessageType values name: iMessage, SMS, MMS or
    RCS, however it is spaced or cased; None for any other value (AppMessage, a content kind) or
    none, or when between them they name two, even inside other words. An app's package id
    ('com.android.mms') names none."""
    values = [v for v in values if "." not in v.strip(". ") or re.search(r"\s", v.strip())]
    whole = {_word(v) for v in values} & {"imessage", "sms", "mms", "rcs"}
    named = whole | {s for s in ("sms", "mms", "rcs") for v in values if s in v.lower()}
    if any(_IMESSAGE_IN.search(v) for v in values):
        named.add("imessage")
    return named.pop() if len(named) == 1 and whole else None


def package_call_kind(x: CallRec) -> str | None:
    """What a call record says it was: a voicemail (its Direction, Type or Status says so and
    none says a direction or how the call ended), else a video call or not (VideoCall, or one of
    the three naming voice or video). None when nothing says, when any of them names a second
    kind, even inside other words, or when VideoCall False sits on a call the package ties to no
    app ('Unspecified App Call')."""
    stated = set()
    for w in x.words:
        if w in ("video", "videocall", "facetimevideo"):
            stated.add("video")
        elif w in ("voice", "voicecall", "audio", "audiocall", "facetimeaudio"):
            stated.add("voice")
        elif w == "voicemail":
            stated.add("voicemail")
    if {"true", "yes"} & set(x.video):
        stated.add("video")
    if {"false", "no"} & set(x.video) and not x.app_not_named:
        stated.add("voice")
    if not stated:
        return None
    named = set(stated)
    for w in (*x.words, *x.video):
        rest = w.replace("voicemail", "")
        named |= {"voicemail"} if rest != w else set()
        named |= {"video"} if "video" in rest else set()
        named |= {"voice"} if "voice" in rest or "audio" in rest else set()
    if "voicemail" in stated:
        # any other word (a direction, or how the call ended) says it was a call
        plain = all(w in _BESIDE_VOICEMAIL for w in x.words)
        return "voicemail" if plain and "video" not in named else None
    return named.pop() if len(named) == 1 else None


_BESIDE_VOICEMAIL = frozenset(
    {
        "", "voicemail", "unknown", "voice", "video", "audio", "voicecall", "videocall",
        "audiocall", "facetime", "facetimeaudio", "facetimevideo", "cellular", "voip",
        "wificall", "vowifi", "volte",
    }
)  # fmt: skip


def compare(t: Tally, conn: sqlite3.Connection, src: str) -> tuple[list[Count], list[Check]]:
    checks: list[Check] = []

    def check(record: str, name: str, what: str) -> Check:
        c = Check(record, name, what)
        checks.append(c)
        return c

    # messages --------------------------------------------------------------
    rows = conn.execute(
        "SELECT m.id, m.locator, m.body, m.ts_raw, m.ts_utc, m.deleted_flag, m.direction,"
        " a.identifier, a.device_id FROM messages m"
        " LEFT JOIN accounts a ON a.id = m.sender_account_id WHERE m.source_id = ?",
        (src,),
    ).fetchall()
    recips: dict[str, list[str]] = {}
    for mid, ident in conn.execute(
        "SELECT r.message_id, a.identifier FROM message_recipients r"
        " JOIN accounts a ON a.id = r.account_id JOIN messages m ON m.id = r.message_id"
        " WHERE m.source_id = ?",
        (src,),
    ):
        recips.setdefault(mid, []).append(ident)
    atts: dict[str, tuple[int, int]] = {}
    for mid, n, hashed in conn.execute(
        "SELECT message_id, COUNT(*), COUNT(sha256) FROM attachments WHERE source_id = ?"
        " GROUP BY message_id",
        (src,),
    ):
        atts[mid] = (n, hashed)

    body = check("messages", "body", "message text, exactly as written in report.xml")
    ts_raw = check("messages", "time_as_written", "time value kept exactly as written")
    ts_utc = check(
        "messages", "time_utc", "UTC time, for ISO 8601 times with an offset (read separately)"
    )
    sender = check("messages", "sender", "stated sender's identifier (else name)")
    to = check("messages", "recipients", "every stated recipient is among Mabillon's recipients")
    direction = check(
        "messages",
        "direction",
        "stated Direction, else outgoing from the phone's owner and incoming to them",
    )
    state = check("messages", "record_state", "deleted_state Intact or Deleted/Trash")
    att = check("messages", "attachments", "number of attachments with a name or a file")
    att_files = check("messages", "attachment_files_hashed", "attachment files in the package")
    service = check("messages", "service", "Type naming iMessage, SMS, MMS or RCS, else none")
    services = dict(
        conn.execute(
            "SELECT s.message_id, s.service FROM message_services s"
            " JOIN messages m ON m.id = s.message_id WHERE m.source_id = ?",
            (src,),
        )
    )
    db_msgs: set[str] = set()
    for mid, loc, b, raw, utc, flag, dirn, ident, _dev in rows:
        if ufdr.EMBEDDED_STEP in loc:
            # a message embedded in another, imported as its own record: not one of the
            # package's own records, so not compared here (the coverage count
            # embedded_messages_imported lists how many)
            continue
        db_msgs.add(loc)
        x = t.messages.get(loc)
        if x is None:
            continue
        body.see(_digest(b) == x.body, loc)
        service.see(services.get(mid) == x.service, loc)
        when, two_times = _one_time(x.times, x.ts_raw)
        if two_times is None:
            ts_raw.not_checked += 1
        else:
            ts_raw.see(_same_raw(raw, when), loc)
        want = iso_utc(when)
        if two_times:
            ts_utc.see(utc is None, loc)  # neither is taken for the time
        elif want is not None:
            ts_utc.see(_same_utc(want, utc), loc)
        else:
            ts_utc.not_checked += 1
        disagree = sides_disagree(t, x)
        stated = message_direction(x)
        unsent = not disagree and not_shown_as_sent(x, stated, _sender_owner(t, x))
        alone = stated is not None and status_alone(x)
        owner = _sender_owner(t, x)
        slug = ufdr._slug(_message_app(t, x))
        known = x.sender_ident is not None and (slug, x.sender_ident) in t.owner_keys
        # the importer decides rows M7 and M11-M14 once every record is read, also from an owner
        # mark on another record (docs/ingest/sides.md): when such a mark names this record's
        # sender or a receiver, those rows are not checked here (Claude review, #325)
        sender_marked_elsewhere = owner != "yes" and (
            (x.sender_ident is not None and x.sender_ident in t.owner_marked and not known)
            # a sender named only by name: its account (scoped to the chat) can take the
            # owner's mark from another record under that name (Claude review on #325)
            or (x.sender_ident is None and x.sender in t.owner_marked_names)
        )
        marked_elsewhere = sender_marked_elsewhere or (
            not x.recipient_owner
            and (
                any(
                    r in t.owner_marked and (slug, r) not in t.owner_keys
                    for r in x.recipient_idents
                )
                # a receiver named only by name, as a sender above
                or any(
                    r in t.owner_marked_names and r not in x.recipient_idents for r in x.recipients
                )
            )
        )
        # a sender this record marks not the owner's that a UserAccount makes the owner's: the
        # record and the phone's accounts disagree, no side (Claude review on #325); marked so
        # only on another record, the importer may find the same: not checked
        # no direction stated, or only Status says received (M8 reads the same marks)
        unstated_no = (
            not disagree and (stated is None or (alone and stated == "incoming")) and owner == "no"
        )
        unnamed = unstated_no and not _owner_named(t, x)  # M12 needs the owner known
        # the app's own notice, with no direction stated (M11') or only Status saying received (M8')
        notice = from_the_app(x) and (stated is None or (alone and stated == "incoming"))
        clash = unstated_no and known and not unnamed and not unsent
        if disagree or clash:
            # the package contradicts itself: no side stored, direction unknown
            sender.see(ident is None, loc)
            to.see(not recips.get(mid), loc)
        elif unsent:
            # row MU: nobody stored as having sent it, its receivers as written
            sender.see(ident is None, loc)
            to.see(set(x.recipients) <= set(recips.get(mid, [])), loc)
        elif unstated_no and sender_marked_elsewhere:
            sender.not_checked += 1
            to.not_checked += 1
        else:
            if x.sender is not None:
                sender.see(ident == x.sender, loc)
            else:
                sender.not_checked += 1
            if x.recipients:
                got = set(recips.get(mid, []))
                to.see(all(r in got for r in x.recipients), loc)
            else:
                to.not_checked += 1
        if alone:
            # a Status alone counts only beside an owner mark saying the same: for received, a
            # To marked the owner's, or a known owner account receiving it from no known owner
            # (M8; the sender marked not the owner's is read above with M12)
            agrees = (
                owner == "yes" or known
                if stated == "outgoing"
                else not notice  # the marks beside a notice say nothing of its way (M8')
                and (
                    owner == "no"
                    or x.recipient_owner
                    or (
                        owner != "yes"
                        and not known
                        and (
                            _owner_among_members(t, x)
                            or any((slug, r) in t.owner_keys for r in x.recipient_idents)
                        )
                    )
                )
            )
            stated = stated if agrees else "unknown"
        if disagree or clash or unnamed or unsent:
            direction.see(dirn == "unknown", loc)
        elif (sender_marked_elsewhere if notice else marked_elsewhere) and (
            alone or stated is None
        ):
            direction.not_checked += 1
        elif stated is not None:
            direction.see(dirn == stated, loc)
        elif owner == "yes" or (x.sender is not None and known):
            direction.see(dirn == "outgoing", loc)
        elif notice:
            direction.see(dirn == "unknown", loc)  # the app's own notice (M11')
        elif owner == "no" or (
            x.sender is not None
            and (x.recipient_owner or any((slug, r) in t.owner_keys for r in x.recipient_idents))
        ):
            direction.see(dirn == "incoming", loc)
        else:
            direction.not_checked += 1
        f = state_flag(x.state)
        if f is not None:
            state.see(flag == f, loc)
        else:
            state.not_checked += 1
        n, hashed = atts.get(mid, (0, 0))
        att.see(n == x.attachments, loc)
        if x.attachment_files:
            att_files.see(hashed == x.attachment_files, loc)
        else:
            att_files.not_checked += 1

    # calls -----------------------------------------------------------------
    crow = conn.execute(
        "SELECT c.locator, c.ts_raw, c.ts_utc, c.duration_s, c.direction, c.deleted_flag,"
        " f.identifier, t.identifier, k.kind FROM calls c"
        " LEFT JOIN accounts f ON f.id = c.from_account_id"
        " LEFT JOIN accounts t ON t.id = c.to_account_id"
        " LEFT JOIN call_kinds k ON k.call_id = c.id WHERE c.source_id = ?",
        (src,),
    ).fetchall()
    c_raw = check("calls", "time_as_written", "time value kept exactly as written")
    c_utc = check("calls", "time_utc", "UTC time, for ISO 8601 times with an offset")
    c_dur = check("calls", "duration", "duration in seconds (whole seconds, or [d.]hh:mm:ss)")
    c_dir = check(
        "calls",
        "direction",
        "stated Direction or Type: Incoming, Outgoing, Missed; an Incoming call whose Type or"
        " Status is Missed, Rejected, Declined, NotEstablished..., Unanswered, Not answered or"
        " No answer is missed",
    )
    c_from = check("calls", "caller", "stated caller's identifier (else name)")
    c_to = check("calls", "callee", "stated callee's identifier (else name)")
    c_state = check("calls", "record_state", "deleted_state Intact or Deleted/Trash")
    c_kind = check(
        "calls",
        "kind",
        "voicemail by Type or Status, else video or voice by VideoCall or Type, else none",
    )
    db_calls: set[str] = set()
    for loc, raw, utc, dur, dirn, flag, fid, tid, kind in crow:
        db_calls.add(loc)
        x = t.calls.get(loc)
        if x is None:
            continue
        when, two_times = _one_time(x.times, x.ts_raw)
        if two_times is None:
            c_raw.not_checked += 1
        else:
            c_raw.see(_same_raw(raw, when), loc)
        c_kind.see(kind == package_call_kind(x), loc)
        want = iso_utc(when)
        if two_times:
            c_utc.see(utc is None, loc)
        elif want is not None:
            c_utc.see(_same_utc(want, utc), loc)
        else:
            c_utc.not_checked += 1
        lengths = [seconds(v) for v in x.durations]
        secs = lengths[0] if lengths else None
        if len({n for n in lengths if n is not None}) > 1:
            c_dur.see(dur is None, loc)  # two that differ: neither is taken
        elif secs is not None:
            c_dur.see(dur == secs, loc)
        else:
            c_dur.not_checked += 1
        placed = call_sides(x, t.owner_keys)
        stated = call_direction(x) if placed is None else placed[0]
        if stated is not None:
            c_dir.see(dirn == stated, loc)
        else:
            c_dir.not_checked += 1
        if placed is not None:
            # a disagreement (no side) or parties with no role, placed by the owner's mark
            c_from.see(fid == placed[1], loc)
            c_to.see(tid == placed[2], loc)
        else:
            for chk, want_id, got in ((c_from, x.sender, fid), (c_to, x.recipient, tid)):
                if want_id is not None:
                    chk.see(got == want_id, loc)
                else:
                    chk.not_checked += 1
        f = state_flag(x.state)
        if f is not None:
            c_state.see(flag == f, loc)
        else:
            c_state.not_checked += 1

    # contacts --------------------------------------------------------------
    k_entries = check("contacts", "entries", "one Mabillon row per distinct entry value")
    k_name = check("contacts", "name", "contact name")
    db_contacts: set[str] = set()
    names: dict[str, list[str | None]] = {}
    for loc, name in conn.execute("SELECT locator, name FROM contacts WHERE source_id = ?", (src,)):
        names.setdefault(loc, []).append(name)
    for loc, stored in names.items():
        db_contacts.add(loc)
        x = t.contacts.get(loc)
        if x is None:
            continue
        k_entries.see(len(stored) == max(1, x.entries), loc)
        k_name.see(all(_digest(n) == x.name for n in stored), loc)

    accounts: set[str] = set()
    acct_ident = check(
        "phone's own accounts",
        "identifier",
        "Username, else the first UserID entry, else the first entry that is not a picture",
    )
    for loc, ident in conn.execute(
        "SELECT locator, identifier FROM accounts WHERE source_id = ? AND locator LIKE"
        " 'UserAccount[%'",
        (src,),
    ):
        accounts.add(loc)
        if (want := t.user_accounts.get(loc)) is not None:
            acct_ident.see(ident == want, loc)
    # A message the import lists as held twice (not imported; the same message as one it did
    # import) must say what that message says here, read on its own: app, id, text, sender and
    # recipients, record state, time within two seconds, each attachment's name, MIME type and
    # file bytes, and the direction when both state one. Each that does counts as imported
    # once; one that does not, or that is not in the package or was imported after all, is a
    # difference.
    held = check(
        "messages",
        "held_twice",
        "a message the import lists as held twice is in the package, not imported, and says"
        " what the message it kept says (app, id, text, sender, recipients, record state, time"
        " within 2 s, attachment names, MIME types and file bytes, stated direction)",
    )
    for copy, kept in _held_twice(conn, src).items():
        x, k = t.messages.get(copy), t.messages.get(kept)
        # a listed copy that is not one of the package's messages, or that was imported after
        # all, is a difference too: a zero-difference run then means every listed entry was
        # checked (CodeRabbit on #297)
        ok = (
            x is not None
            and copy not in db_msgs
            and k is not None
            and kept in db_msgs
            and _same_message(t, x, k)
        )
        held.see(ok, copy)
        if ok:
            t.repeats.add(copy)
    counts = [
        _counts("messages", t.messages, db_msgs, t.repeats),
        _counts("calls", t.calls, db_calls, t.repeats),
        _counts("contacts", t.contacts, db_contacts, set()),
        _counts("phone's own accounts (UserAccount)", t.user_accounts, accounts, t.account_repeats),
    ]

    # a copy under RelatedModels is a copy of the record holding it: a copied message must say
    # what its holder says (text, time, sender, recipients, deleted state, and attachments by
    # count and name as written; a copy's file path or id is its own source's reference), and
    # the messages of a copied chat match the holder chat's imported messages one to one. One
    # that does not match must be one Mabillon lists for review (related_copy_unmatched);
    # otherwise it is missing
    unmatched = _unmatched_copies(t, db_msgs, _said)
    all_listed, n_listed, n_rec_listed = _listed_copies(conn, src)
    counts.append(_copy_count(RELATED_RECORD, set(t.related_messages), unmatched,
                              all_listed, n_listed))  # fmt: skip
    # a copy of a call, contact or account (or one held by one) must say what the record
    # holding it says, field by field as the importer maps it; checked apart from the
    # importer's own keys, in one row per kind
    rec_unmatched = []
    for loc, (_kind, said) in t.related_records.items():
        head = loc.rpartition("/")[0]
        twin = t.record_said.get(head)
        if twin is None and head in t.related_records:
            twin = t.related_records[head][1]
        if twin != said:
            rec_unmatched.append(loc)
    rec_unmatched.sort(key=_loc_key)
    rec_counts = _copy_count("", set(t.related_records), rec_unmatched, all_listed, n_rec_listed)
    for kind, record in RELATED_KIND_RECORDS.items():
        mine = {loc for loc, (k, _s) in t.related_records.items() if k == kind}
        if not mine:
            continue
        n = len(mine)
        unm = [loc for loc in rec_unmatched if loc in mine]
        missing = [loc for loc in rec_counts.missing if loc in mine]
        extra = [loc for loc in rec_counts.extra if loc in mine]
        counts.append(Count(record, n, n - len(unm), len(unm) - len(missing), missing, extra))
    xml_atts = sum(m.attachments for m in t.messages.values() if m.locator in db_msgs)
    (db_atts,) = conn.execute(
        "SELECT COUNT(*) FROM attachments WHERE source_id = ?", (src,)
    ).fetchone()
    counts.append(Count("attachments", xml_atts, db_atts, 0, [], []))
    return counts, checks


# ---------------------------------------------------------------- running it


def _hash_held_files(package: Path, t: Tally, held: dict[str, str]) -> None:
    """SHA-256 of each package file an attachment of a listed held copy, or of the message it
    kept, names: read here from the package, never from the import (CodeRabbit on #297)."""
    want = {
        member
        for loc in {*held, *held.values()}
        if (x := t.messages.get(loc)) is not None
        for _n, member, _m in x.att_resolved
        if member
    }
    if not want:
        return
    with open_input(package) as raw, zipfile.ZipFile(raw) as z:
        for info in z.infolist():
            if info.flag_bits & 0x1:
                continue  # encrypted: left unhashed, as the importer leaves it
            if not info.is_dir() and (m := _member(info.filename)) in want:
                h = hashlib.sha256()
                with z.open(info) as f:
                    for chunk in iter(lambda f=f: f.read(1 << 20), b""):
                        h.update(chunk)
                t.file_digests[m] = h.hexdigest()


def run(package: Path, sample_size: int = 20, date_order: str | None = None) -> Result:
    """Check one UFDR package. Raises ValueError only when it is not a readable UFDR at all."""
    with open_input(package) as raw:
        if not zipfile.is_zipfile(raw):
            raise ValueError(f"{package.name} is not a zip package, so it is not a UFDR")
    with open_input(package) as raw, zipfile.ZipFile(raw) as z:
        report = ufdr.find_report(z)
        members = {_member(i.filename) for i in z.infolist() if not i.is_dir() and i is not report}
        tally = Tally(members)
        with z.open(report) as f:
            tally.read(f)
        n_files, report_bytes = len(members), report.file_size

    conn = sqlite3.connect(":memory:")
    conn.execute("PRAGMA foreign_keys = ON")
    apply_schema(conn)
    import_error = None
    coverage: dict[str, object] = {}
    try:
        ufdr.UfdrImporter(source_id=SOURCE_ID, date_order=date_order).import_source(package, conn)
        row = conn.execute(
            "SELECT payload_json FROM source_coverage WHERE source_id = ?", (SOURCE_ID,)
        ).fetchone()
        coverage = json.loads(row[0]) if row else {}
    except ValueError as e:
        import_error = str(e)
    _hash_held_files(package, tally, _held_twice(conn, SOURCE_ID))
    counts, checks = compare(tally, conn, SOURCE_ID)
    sample = _sample(tally, conn, SOURCE_ID, sample_size)
    conn.close()
    shareable = _shareable(tally, counts, checks, coverage, import_error, n_files, report_bytes)
    return Result(shareable, sample, import_error)


_REFUSALS = (
    ("not well-formed", "report.xml is not well-formed XML"),
    ("root element", "report.xml's root element is not 'project'"),
    ("document type", "report.xml declares a document type"),
    ("entity", "report.xml declares an entity"),
    ("more than one device", "the package holds extractions from more than one device"),
    ("on the first read", "the two reads of report.xml counted different records"),
    ("changed while", "the package changed while it was read"),
)


def _refusal(msg: str) -> str:
    """The importer's refusal without its details (which can name the device)."""
    for needle, text in _REFUSALS:
        if needle in msg:
            return text
    return "Mabillon's importer refused the package (the reason is in the private file)"


def _shareable(
    t: Tally,
    counts: list[Count],
    checks: list[Check],
    cov: dict[str, object],
    import_error: str | None,
    n_files: int,
    report_bytes: int,
) -> dict[str, object]:
    differences = sum(c.differ for c in checks) + sum(len(c.missing) + len(c.extra) for c in counts)
    tables = cov.get("tables", []) if isinstance(cov.get("tables"), list) else []
    unread = {
        _safe_name(tb.get("record_type")): sorted(_safe_name(n) for n in tb["unknown_columns"])
        for tb in tables
        if isinstance(tb, dict) and tb.get("unknown_columns")
    }
    flags = {
        _safe_name(tb.get("record_type")): {_safe_name(k): v for k, v in tb["flag_counts"].items()}
        for tb in tables
        if isinstance(tb, dict) and tb.get("flag_counts")
    }
    time_problems = {
        _safe_name(tb.get("record_type")): dict(tb["time_problems"])
        for tb in tables
        if isinstance(tb, dict) and tb.get("time_problems")
    }
    not_imported = [
        {"type": _safe_name(str(x.get("name"))), "records": x.get("records"),
         "reason": str(x.get("reason"))}
        for x in cov.get("not_imported", []) or []
        if isinstance(x, dict)
    ]  # fmt: skip
    counters = cov.get("counts", {}) if isinstance(cov.get("counts"), dict) else {}
    tool = t.meta_values.get("ufedphysicalanalyzerversion") or t.meta_values.get(
        "physicalanalyzerversion"
    )
    version = t.project_attrs.get("reportVersion")
    return {
        "baker_ufdr_check": CHECK_VERSION,
        "importer": f"{ufdr.IMPORTER_NAME} {ufdr.IMPORTER_VERSION}",
        "format_support": ufdr.FORMAT_SUPPORT,
        "checked_at_utc": datetime.now(UTC).strftime("%Y-%m-%dT%H:%MZ"),
        "differences": differences,
        "imported": import_error is None,
        "import_refused_because": _refusal(import_error) if import_error else None,
        "package": {
            "files_besides_report": n_files,
            "report_xml_bytes": report_bytes,
            "root_element": _safe_name(t.root),
            "namespace_known": t.namespace == ufdr.KNOWN_NAMESPACE,
            "report_version": version
            if version and _VERSION.fullmatch(version)
            else (f"(shape {shape(version)})" if version else None),
            "physical_analyzer_version": tool
            if tool and _VERSION.fullmatch(tool)
            else (f"(shape {shape(tool)})" if tool else None),
            "extraction_types": {
                _enum_value(k) if k else "(none)": v for k, v in sorted(t.extraction_types.items())
            },
            "partial_extractions": t.partial_extractions,
            "metadata_items": t.metadata_items,
            "metadata_baker_reads_found": sorted(
                k
                for k, aliases in ufdr.META_KEYS.items()
                if any(a in t.metadata_names for a in aliases)
            ),
            "tagged_files": t.tagged_files,
        },  # fmt: skip
        "records": [c.as_dict() for c in counts],
        "copies_under_related_models": {
            _safe_name(k): v for k, v in sorted(t.related_roots.items())
        },
        "checks": [c.as_dict() for c in checks],
        "value_shapes": {
            _safe_label(k): dict(v.most_common(MAX_SHAPES)) for k, v in sorted(t.shapes.items())
        },
        "values": {
            _safe_label(k): dict(v.most_common(MAX_SHAPES)) for k, v in sorted(t.enums.items())
        },
        "model_kinds": {
            _safe_label(k): {
                "count": kd.count,
                "fields": {_safe_field(n): c for n, c in kd.fields.most_common(MAX_SCHEMA_FIELDS)},
                "attributes": {_safe_name(n): c for n, c in sorted(kd.attributes.items())},
                "other_elements": {_safe_name(n): c for n, c in sorted(kd.other_elements.items())},
                "value_types": {
                    _safe_field(n): c for n, c in kd.value_types.most_common(MAX_SCHEMA_FIELDS)
                },
                "value_attributes": {
                    _safe_name(n): c for n, c in sorted(kd.value_attributes.items())
                },
            }
            for k, kd in sorted(t.kinds.items())
        },
        "baker_coverage": {
            "types_not_imported": not_imported,
            "fields_baker_does_not_read": unread,
            "records_listed_for_review": flags,
            "time_problems": time_problems,
            "counters": {
                _safe_name(k): v for k, v in sorted(counters.items()) if isinstance(v, int)
            },
            "record_states_seen": {
                _enum_value(k): v
                for k, v in (cov.get("ufdr", {}) or {}).get("deleted_state_values", {}).items()
            }
            if isinstance(cov.get("ufdr"), dict)
            else {},
        },  # fmt: skip
    }


def safe_locator(loc: str) -> str:
    """'Chat[3]/Messages[17]' as written; a model type or field name in it that does not look
    like a schema name becomes its shape."""
    return re.sub(r"[^/\[\]]+(?=\[)", lambda m: _safe_name(m.group(0)), loc)


def _safe_label(label: str) -> str:
    """'Chat.Messages>InstantMessage.TimeStamp@deleted_state': each name part made safe."""
    return re.sub(r"[^.>@]+", lambda m: _safe_name(m.group(0)), label)


def _safe_field(label: str) -> str:
    """'Body (field)' or 'TimeStamp: TimeStamp': each name part made safe."""
    m = re.fullmatch(r"(.*) \((\w+)\)", label)
    if m:
        return f"{_safe_name(m.group(1))} ({m.group(2)})"
    a, sep, b = label.partition(": ")
    return f"{_safe_name(a)}{sep}{_safe_name(b) if b else ''}"


# ---------------------------------------------------------------- the private sample


def _sample(t: Tally, conn: sqlite3.Connection, src: str, n: int) -> list[dict[str, object]]:
    """Up to n records of each kind, picked with a fixed seed, with what Mabillon stored."""
    rng = random.Random(20261014)  # noqa: S311 - a reproducible sample, not a secret
    out: list[dict[str, object]] = []
    ids = [r[0] for r in conn.execute(
        "SELECT id FROM messages WHERE source_id = ? ORDER BY id", (src,)
    )]  # fmt: skip
    picked = [
        conn.execute(
            "SELECT m.id, m.locator, m.ts_utc, m.ts_offset_min, m.ts_raw, m.direction,"
            " m.deleted_flag, m.body, a.identifier, a.display_name, th.app FROM messages m"
            " LEFT JOIN accounts a ON a.id = m.sender_account_id"
            " LEFT JOIN threads th ON th.id = m.thread_id WHERE m.id = ?",
            (i,),
        ).fetchone()
        for i in rng.sample(ids, min(n, len(ids)))
    ]
    for row in sorted(picked, key=lambda r: _loc_key(r[1])):
        mid, loc, utc, off, raw, dirn, flag, body, ident, name, app = row
        to = [
            r[0] or r[1]
            for r in conn.execute(
                "SELECT a.identifier, a.display_name FROM message_recipients r"
                " JOIN accounts a ON a.id = r.account_id WHERE r.message_id = ?",
                (mid,),
            )
        ]
        files = [
            r[0]
            for r in conn.execute("SELECT file_name FROM attachments WHERE message_id = ?", (mid,))
        ]
        x = t.messages.get(loc)
        out.append(
            {
                "kind": "message",
                "locator": loc,
                "model_id": x.model_id if x else None,
                "app": app,
                "time_utc": utc,
                "offset_min": off,
                "time_as_written": raw,
                "from": " ".join(v for v in (ident, name) if v) or None,
                "to": ", ".join(to) or None,
                "direction": dirn,
                "deleted_flag": flag,
                "text": (body or "")[:80],
                "attachments": ", ".join(files) or None,
            }
        )
    calls = conn.execute(
        "SELECT c.locator, c.app, c.ts_utc, c.ts_offset_min, c.ts_raw, c.direction,"
        " c.duration_s, c.deleted_flag, f.identifier, t.identifier FROM calls c"
        " LEFT JOIN accounts f ON f.id = c.from_account_id"
        " LEFT JOIN accounts t ON t.id = c.to_account_id WHERE c.source_id = ? ORDER BY c.id",
        (src,),
    ).fetchall()
    for row in sorted(rng.sample(calls, min(n, len(calls))), key=lambda r: _loc_key(r[0])):
        loc, app, utc, off, raw, dirn, dur, flag, frm, to_ = row
        x = t.calls.get(loc)
        out.append(
            {
                "kind": "call",
                "locator": loc,
                "model_id": x.model_id if x else None,
                "app": app,
                "time_utc": utc,
                "offset_min": off,
                "time_as_written": raw,
                "from": frm,
                "to": to_,
                "direction": dirn,
                "duration_s": dur,
                "deleted_flag": flag,
            }
        )
    contacts = conn.execute(
        "SELECT locator, MIN(name), GROUP_CONCAT(identifier, ', ') FROM contacts"
        " WHERE source_id = ? GROUP BY locator ORDER BY locator",
        (src,),
    ).fetchall()
    for loc, name, idents in sorted(
        rng.sample(contacts, min(n, len(contacts))), key=lambda r: _loc_key(r[0])
    ):
        out.append({"kind": "contact", "locator": loc, "name": name, "entries": idents})
    return out


# ---------------------------------------------------------------- writing


def write(result: Result, out_dir: Path) -> list[Path]:
    """The shareable Markdown and JSON, and the private sample. Never overwrites a file."""
    out_dir.mkdir(parents=True, exist_ok=True)
    paths = [out_dir / SHAREABLE_MD, out_dir / SHAREABLE_JSON, out_dir / PRIVATE_MD]
    for p in paths:
        if p.exists():
            raise ValueError(f"{p} already exists; choose an empty folder for the check")
    paths[0].write_text(shareable_markdown(result.shareable), encoding="utf-8")
    paths[1].write_text(json.dumps(result.shareable, indent=2, sort_keys=True), encoding="utf-8")
    paths[2].write_text(private_markdown(result), encoding="utf-8")
    return paths


def _cell(v: object) -> str:
    s = "" if v is None else str(v)
    return s.replace("\\", "\\\\").replace("|", "\\|").replace("\r", " ").replace("\n", " ")


def shareable_markdown(d: dict) -> str:
    pkg = d["package"]
    lines = [
        "# Mabillon UFDR self-check",
        "",
        "**Shareable.** This file holds counts, field names, record positions and value shapes "
        "only: no message text, names, numbers, file names or device details. Read it before "
        "you send it.",
        "",
        f"- Check {d['baker_ufdr_check']}, importer {d['importer']} "
        f"(format support: {d['format_support']}), run {d['checked_at_utc']}",
        f"- Differences found: **{d['differences']}**"
        + (
            ""
            if d["imported"]
            else f" (Mabillon refused the package: {d['import_refused_because']})"
        ),
        f"- Package: {pkg['files_besides_report']} files besides report.xml, report.xml "
        f"{pkg['report_xml_bytes']} bytes, report version {pkg['report_version']}, "
        f"Physical Analyzer {pkg['physical_analyzer_version']}, "
        f"namespace {'known' if pkg['namespace_known'] else 'NOT the one Mabillon expects'}",
        f"- Extractions: {_inline(pkg['extraction_types'])}; partial: "
        f"{pkg['partial_extractions']}; tagged files: {pkg['tagged_files']}",
        "",
        "## Records: report.xml against Mabillon",
        "",
        "| Record | In report.xml | Imported by Mabillon | Repeats imported once | Missing "
        "| Extra |",
        "|---|---|---|---|---|---|",
    ]
    for r in d["records"]:
        lines.append(
            f"| {r['record']} | {r['in_report_xml']} | {r['imported_by_baker']} | "
            f"{r['repeats_imported_once']} | {r['missing']} | {r['extra']} |"
        )
    if any(r["record"] in (RELATED_RECORD, *RELATED_KIND_RECORDS.values()) for r in d["records"]):
        lines.append(
            '\nFor copies under RelatedModels, "Repeats imported once" counts copies that match '
            "no record and that Mabillon lists for review instead of importing."
        )
    if d.get("copies_under_related_models"):
        lines.append(
            "\nCopies under RelatedModels (records the package holds again inside another "
            "record; not counted as its own records): " + _inline(d["copies_under_related_models"])
        )
    for r in d["records"]:
        for key, label in (("first_missing_locators", "missing"), ("first_extra_locators",
                                                                     "extra")):  # fmt: skip
            if r[key]:
                lines.append(f"\nFirst {label} {r['record']}: {', '.join(r[key])}")
    lines += [
        "",
        "## Field checks, record by record",
        "",
        "| Record | Check | Compared | Differ | Not checked | First differing |",
        "|---|---|---|---|---|---|",
    ]
    for c in d["checks"]:
        lines.append(
            f"| {c['record']} | {c['what']} | {c['compared']} | {c['differ']} | "
            f"{c['not_checked']} | {', '.join(c['first_differing_locators'])} |"
        )
    lines += [
        "",
        "## Compared in Cellebrite Reader (fill in)",
        "",
        "Copy the totals from ufdr-check-private.md.",
        "",
        "| Record | Count Cellebrite Reader shows | Records opened | Matched | Differed |",
        "|---|---|---|---|---|",
        "| Chats (messages) |  |  |  |  |",
        "| SMS / MMS |  |  |  |  |",
        "| Calls |  |  |  |  |",
        "| Contacts |  |  |  |  |",
        "",
        "What differed, in your words (no case content):",
        "",
        "",
        "## What Mabillon did not read",
        "",
    ]
    cov = d["baker_coverage"]
    for x in cov["types_not_imported"]:
        lines.append(f"- {x['type']}: {x['records']} records ({x['reason']})")
    for k, names in cov["fields_baker_does_not_read"].items():
        lines.append(f"- {k} fields not read: {', '.join(names)}")
    for k, v in cov["records_listed_for_review"].items():
        lines.append(f"- {k} records listed for review: {_inline(v)}")
    for k, v in cov["time_problems"].items():
        lines.append(f"- {k} times without a UTC instant: {_inline(v)}")
    if cov["record_states_seen"]:
        lines.append(f"- Record states seen: {_inline(cov['record_states_seen'])}")
    lines += ["", "## Value shapes", ""]
    for k, v in d["value_shapes"].items():
        lines.append(f"- {k}: {_inline(v)}")
    lines += ["", "## Values of fixed-vocabulary fields", ""]
    for k, v in d["values"].items():
        lines.append(f"- {k}: {_inline(v)}")
    lines += ["", "## Model kinds in report.xml", ""]
    for k, kd in d["model_kinds"].items():
        lines.append(f"### {k} ({kd['count']})")
        lines.append(f"- fields: {_inline(kd['fields'])}")
        if kd["other_elements"]:
            lines.append(f"- other elements: {_inline(kd['other_elements'])}")
        lines.append(f"- attributes: {_inline(kd['attributes'])}")
        lines.append(f"- value types: {_inline(kd['value_types'])}")
        lines.append("")
    lines.append("The same content, for a program, is in ufdr-check.json.")
    return "\n".join(lines) + "\n"


def _inline(d: dict) -> str:
    return ", ".join(f"{_cell(k)} {v}" for k, v in d.items()) or "none"


def private_markdown(result: Result) -> str:
    lines = [
        "# Mabillon UFDR self-check: records to compare in Cellebrite Reader",
        "",
        "**PRIVATE. This file holds case content. Keep it on this computer; do not send it.**",
        "",
        "1. Open the same UFDR in Cellebrite Reader.",
        "2. For each record below, find it in Reader (by time and party) and compare sender, "
        "recipients, time and offset, text, record state and attachments.",
        "3. Mark each row yes or no, and note what differed.",
        "4. Copy the totals, and the counts Reader shows per category, into ufdr-check.md.",
        "",
        "The locator is the record's position in report.xml: `Chat[3]/Messages[17]` is the 17th "
        "message of the 3rd chat.",
        "",
    ]
    if result.import_error:
        lines += [f"Mabillon refused the package: {result.import_error}", ""]
    groups: dict[str, list[dict[str, object]]] = {}
    for rec in result.sample:
        groups.setdefault(str(rec["kind"]), []).append(rec)
    for kind, recs in groups.items():
        keys = [k for k in recs[0] if k != "kind"]
        lines += [f"## {kind.capitalize()}s ({len(recs)})", ""]
        lines.append("| " + " | ".join(keys) + " | Matches Reader? | What differed |")
        lines.append("|" + "---|" * (len(keys) + 2))
        for rec in recs:
            lines.append("| " + " | ".join(_cell(rec[k]) for k in keys) + " |  |  |")
        lines.append("")
    if not groups:
        lines.append("Mabillon imported no records to sample.")
    return "\n".join(lines) + "\n"
