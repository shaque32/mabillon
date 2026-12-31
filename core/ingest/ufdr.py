"""Cellebrite UFDR package importer. UNVERIFIED format support.

A UFDR ("Universal Forensic Data Reader" package, opened with Cellebrite Reader) is a zip file
holding `report.xml`, the decoded data of one extraction, plus the extracted files it points to.
This importer was built from Cellebrite's public descriptions of that structure, tested on
synthetic packages (eval/synthetic/ufdr.py) and run on three public test-phone packages whose
report.xml states reportVersion 7.48 (#117, #130). Its counts have not been compared with
Cellebrite Reader's own, so the coverage record still says `format_support: unverified`. Each
import records its reportVersion as written, and the format notice (core/ingest/tested.py) says
on the case screen, the claim pages and in the report whether that version is in the tested set.
Layout assumptions: docs/ingest/ufdr.md.

What it shares with the Excel and PDF importers (core/ingest/cellebrite_common.py): the record
mapping for messages and calls (threads, senders, recipients, direction, owner accounts), time
parsing (no guessed day/month order, no guessed zone), the deleted-flag reading, the stable id
scheme and the coverage record. What differs: records come from XML models instead of table rows,
parties come with their own identifier, name, owner flag and role instead of a text cell, and
the package is streamed, never loaded into memory whole.

Streaming: the package is hashed in chunks, report.xml is read twice in chunks through expat
(first the device details, the phone's own accounts and the date order; then the records), and
rows go to the database in batches inside one transaction. Only one chat's messages and the
account and thread lists are held in memory at a time.
"""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import zipfile
from collections import Counter
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath
from typing import IO, NamedTuple
from xml.parsers import expat

from core.contracts import (
    ExtractionType,
    Fidelity,
    Source,
    SourceKind,
)
from core.encryption import open_input
from core.ingest import forwarded, rows_digest, tested
from core.ingest.cellebrite_common import (
    MAX_LISTED,
    PHONE_TEXT_APPS,
    Cell,
    Coverage,
    DateOrder,
    Party,
    RecordKind,
    Row,
    TableCoverage,
    TimeContext,
    _calls,
    _listed,
    _messages,
    _slug,
    _Writer,
    apply_deferred_owner_marks,
    calls_app,
    code_listed_accounts,
    coverage_payload,
    identified_first,
    is_forwarded_label,
    message_sides_disagree,
    norm,
    parse_time,
    party_key,
    plain_name,
    settle_owner_directions,
    stash_owner_pending,
)
from core.ingest.source_file import require_sha256
from core.review import audit_log
from core.zones import SEVERAL_ZONES, stated_zones

IMPORTER_NAME = "ufdr"
# 0.3.2: records the format check (core/ingest/tested.py). 0.4.0: an unanswered incoming call is
# missed (cellebrite 0.4.0); a message held twice (the same message id, or Google Messages' copy
# of a message-store row) is imported once, and one that may be held twice is flagged (_Copy).
# 0.4.1: logs import.rows, a digest of the rows it wrote (core/ingest/rows_digest.py). 0.4.2:
# call kinds skipped and disagreeing direction columns read as no direction (shared mapper).
# 0.4.3: a To naming only the owner, with no identifier, stores no receivers instead of the chat's
# other members, and a chat member with the sender's identifier is never a receiver (shared
# mapper; F1 and F2 of the scored import check). 0.4.4: shared mapper (cellebrite 0.4.4): the
# sides table, docs/ingest/sides.md; the record's own and its chat's owner marks on the sender
# are read together (sender_owner).
# 0.5.0: a message's service from its Type and a call's kind from its VideoCall, Type and Status
# (shared mapper, cellebrite 0.5.0); a copy stating another service is listed, never dropped.
# 0.5.1: an app notice with no stated direction is no longer incoming (shared mapper,
# cellebrite 0.5.1).
# 0.5.2: a call's Status "Unknown" no longer clears the direction it states, and every
# Direction, Type and Status is read for one (shared mapper, cellebrite 0.5.2).
# 0.5.3: a second Type of Cancelled or Busy is no longer passed over (cellebrite 0.5.3).
# 0.5.4: a field, From or To written twice is read in full, never the first (or last) alone
# (shared mapper, cellebrite 0.5.4).
# 0.5.5: a message not shown as sent has no sender (cellebrite 0.5.5); a forward is read from a
# plain Label, the ForwardedMessageData model and OriginalSender too; every field not read is
# listed by name.
# 0.5.6: a file that states two different time zones for the phone sets neither, and the import
# lists both (0.5.4 stored the first and dropped the second unsaid).
IMPORTER_VERSION = "0.5.6"
# Becomes "verified" only after a real UFDR has been checked against Cellebrite Reader
# (docs/ingest/ufdr.md, "Before calling it verified"). Every import records it.
FORMAT_SUPPORT = "unverified"
KNOWN_NAMESPACE = "http://pa.cellebrite.com/report/2.0"
CHUNK = 1 << 20
BATCH = 5000  # canonical rows written per batch
MAX_FIELD_NAMES = 200  # field names listed per record type in coverage, with a last line for more
MORE_FIELDS = "and more field names than are listed here"

FIDELITY_REASON = (
    "UFDR package. A UFDR may hold a whole extraction or only what the examiner selected, and "
    "Mabillon's UFDR reader is not yet verified against a real package, so its coverage is "
    "treated as not known: it cannot support a claim that something is absent from the device."
)

# ---------------------------------------------------------------- model types

TABLE_KIND: dict[str, RecordKind] = {
    "Chat": RecordKind.CHATS,
    "InstantMessage": RecordKind.CHATS,
    "SMS": RecordKind.SMS,
    "MMS": RecordKind.SMS,
    "Call": RecordKind.CALLS,
    "Contact": RecordKind.CONTACTS,
    "UserAccount": RecordKind.ACCOUNTS,
}
MESSAGE_TYPES = {"InstantMessage", "Message", "SMS", "MMS"}  # message models inside a chat
COPY_KINDS = {"Call", "Contact", "UserAccount"}  # other records whose copies are matched
COPY_TYPES = MESSAGE_TYPES | COPY_KINDS
_CHAT_MESSAGE_LOC = re.compile(r"Chat\[\d+\]/[^/\[]+\[\d+\]")  # holder: a chat's message
# Model types Mabillon knows and deliberately does not import (yet). Listed in coverage as
# categories not imported; any other type is listed as not recognised.
NOT_IMPORTED_TYPES = {
    "Location",
    "Email",
    "WebBookmark",
    "VisitedPage",
    "SearchedItem",
    "InstalledApplication",
    "ApplicationUsage",
    "CalendarEntry",
    "Note",
    "CellTower",
    "WirelessNetwork",
    "Cookie",
    "Password",
    "SocialMediaActivity",
    "Voicemail",
    "Recording",
    "DeviceEvent",
    "Notification",
    "FileDownload",
    "Autofill",
    "DeviceConnectivity",
    "Journey",
    "PoweringEvent",
    "Dictionary",
    "UserWord",
    "Timeline",
}

# Field names, compared case-insensitively. The first name present wins.
TS_FIELDS = ("timestamp", "datetime")
CALL_TS_FIELDS = (*TS_FIELDS, "starttime")
BODY_FIELDS = ("body", "text", "message", "content")
CHAT_ID_FIELDS = ("id", "chatid", "threadid", "identifier")
CHAT_NAME_FIELDS = ("name", "title")
ATT_NAME_FIELDS = ("filename", "name", "file name")
ATT_MIME_FIELDS = ("contenttype", "mimetype", "content type")
ATT_PATH_FIELDS = ("attachment_extracted_path", "localpath", "local path", "extractedpath", "path")
ATT_HASH_FIELDS = ("sha256", "sha-256", "hash")
# Fields each type reads (beyond those above) or knowingly ignores; any other field name is
# listed in coverage as a field Mabillon does not read.
_KNOWN = {
    "Chat": {
        *CHAT_ID_FIELDS, *CHAT_NAME_FIELDS, "source", "serviceidentifier", "participants",
        "messages", "starttime", "lastactivity", "account", "chattype", "photos", "isrelated",
    },
    "message": {
        *TS_FIELDS, *BODY_FIELDS, "source", "serviceidentifier", "from", "to", "parties",
        "participants", "status",
        "direction", "folder", "attachments", "attachment", "dateread", "datedelivered",
        "label", "position", "identifier", "smsc", "messagetype", "type", "subject",
    },
    "Call": {
        *CALL_TS_FIELDS, "source", "serviceidentifier", "parties", "from", "to", "duration",
        "direction", "type",
        "status", "videocall", "account", "countrycode", "networkcode", "networkname",
    },
    "Contact": {"name", "source", "entries", "account", "group", "notes", "photos", "type"},
    "UserAccount": {"name", "username", "source", "entries", "servicetype", "serviceidentifier"},
}  # fmt: skip
# A message 'Type' names how it went (Sms, Mms, IMessage, AppMessage) or its content kind, never
# its direction.
# Fields known by name that no record keeps: listed as not read wherever one is filled. A
# message's Subject is not its text, so it is not stored, and each message with one is listed.
_NOT_KEPT = {
    "message": {"subject", "position", "smsc", "dateread", "datedelivered"},
    "Contact": {"account", "group", "notes", "type"},
}
# what an attachment is read for; its Title, Transcript, URL and the like are listed as not read
_ATT_KNOWN = {
    *ATT_NAME_FIELDS, *ATT_MIME_FIELDS, *ATT_PATH_FIELDS, *ATT_HASH_FIELDS, "source",
}  # fmt: skip
_ATT_WORDS = ("transcript", "transcription")  # words said in a recording, written beside it

# Metadata items (anywhere outside decodedData), keyed by their name with everything but
# letters and digits removed, lowercased. First alias present wins.
META_KEYS: dict[str, tuple[str, ...]] = {
    "extraction_start": (
        "deviceinfoextractionstartdatetime",
        "extractionstartdatetime",
        "extractionstartdate",
        "extractiondate",
        "deviceinfoextractionenddatetime",
        "extractionenddatetime",
    ),
    "device": (
        "deviceinfoselecteddevicename",
        "deviceinfodetectedmodel",
        "deviceinfoselectedmodel",
        "devicename",
        "devicemodel",
        "model",
    ),
    "manufacturer": ("deviceinfoselectedmanufacturer", "deviceinfodetectedmanufacturer"),
    "os": ("deviceinfoosversion", "deviceinfodetectedosversion", "osversion", "os"),
    "tool_version": (
        "ufedphysicalanalyzerversion",
        "physicalanalyzerversion",
        "deviceinfopaversion",
        "paversion",
    ),
    "device_time_zone": ("deviceinfotimezone", "devicetimezone", "timezone"),
}

_TIMESPAN_RE = re.compile(r"^(?:(\d+)\.)?(\d{1,2}):(\d{2}):(\d{2})(?:\.\d+)?$")
_TRUE = {"true", "1", "yes"}
_FALSE = {"false", "0", "no"}
PICTURE_TYPE_RE = re.compile(r"picture|photo", re.IGNORECASE)


def _key(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", name.lower())


# ---------------------------------------------------------------- XML elements and models


@dataclass(slots=True)
class _El:
    tag: str
    attrs: dict[str, str]
    children: list[_El] = field(default_factory=list)
    text: list[str] | None = None  # collected for <value> and <item> only
    locator: str = ""
    pending: list[tuple[str, _Model]] | None = None  # a chat's messages, read as they close
    seen: dict[str, int] | None = None  # messages read so far per field of the chat
    key: bytes | None = None  # content key of a copied chat's message, read as it closed

    def joined(self) -> str:
        return "".join(self.text or ())


@dataclass
class _Model:
    """One decoded model: its attributes, simple fields (first filled value), and nested models."""

    type: str
    attrs: dict[str, str]
    fields: dict[str, str] = field(default_factory=dict)  # lowercased name -> first value
    field_names: list[str] = field(default_factory=list)  # names as written, in order
    duplicates: list[str] = field(default_factory=list)  # a field name given twice
    # lowercased name -> the values after the first, of a field written twice
    more: dict[str, list[str]] = field(default_factory=dict)
    # lowercased name -> the models of every modelField and multiModelField of it, as written
    held: dict[str, list[_Model]] = field(default_factory=dict)
    # which field of the record holding it this model is in: a list or not, then its place
    place: tuple[bool, int] = (False, 0)
    multi_values: dict[str, list[str]] = field(default_factory=dict)  # multiField

    def raw(self, *names: str) -> str | None:
        """The first named field's value exactly as written; None when absent."""
        for n in names:
            if n in self.fields:
                return self.fields[n]
        return None

    def text(self, *names: str) -> str | None:
        """The first named field with a non-blank value, stripped."""
        for n in names:
            v = self.fields.get(n)
            if v is not None and v.strip():
                return v.strip()
        return None

    def every(self, *names: str) -> list[str]:
        """The non-blank value of each of these fields, one written twice included, stripped."""
        found = [v for n in names for v in (self.fields.get(n), *self.more.get(n, ()))]
        return [v.strip() for v in found if v is not None and v.strip()]

    def raws(self, *names: str) -> list[str]:
        """The non-blank value of each of these fields exactly as written, one written twice
        included; with none, the first one written, blank as it is."""
        found = [v for n in names for v in (self.fields.get(n), *self.more.get(n, ()))]
        filled = [v for v in found if v is not None and v.strip()]
        first = self.raw(*names)
        return filled or ([first] if first is not None else [])

    def models(self, *names: str) -> list[_Model]:
        """Every model of these fields, in the order written, one written twice included."""
        return [m for n in names for m in self.held.get(n, ())]

    def side(self, name: str) -> list[_Model]:
        """Every model of a call's From, To or Parties, those the call has always been read from
        first, for it stores one party on each side: the last list of that name, then the last
        single party; any other field's follow."""
        held = self.models(name)
        return sorted(held, key=lambda m: (self.read_first(name, m), m.place), reverse=True)

    def read_first(self, name: str, m: _Model) -> bool:
        """Whether this party stands in the last list, or is the last single one, of its field."""
        return m.place == max(x.place for x in self.models(name) if x.place[0] is m.place[0])

    def filled(self, name: str) -> bool:
        """Whether this field, of one value or a list of them, holds anything."""
        return bool(self.every(name)) or any(v.strip() for v in self.multi_values.get(name, ()))

    def differs(self, name: str) -> bool:
        """Whether the record writes this field twice with two values."""
        return len(set(self.every(name))) > 1


def _model(el: _El) -> _Model:
    m = _Model(type=el.attrs.get("type", ""), attrs=el.attrs)
    for at, ch in enumerate(el.children):
        name = ch.attrs.get("name", "")
        key = name.lower()
        if ch.tag == "field":
            m.field_names.append(name)
            values = [v for v in ch.children if v.tag == "value"]
            if key in m.fields:
                m.duplicates.append(name)
                if values:
                    again = values[0].joined()
                    if not m.fields[key].strip() and again.strip():
                        # a blank value says nothing: the first filled one is the field's
                        m.fields[key], again = again, m.fields[key]
                    m.more.setdefault(key, []).append(again)
                continue
            if values:
                m.fields[key] = values[0].joined()
        elif ch.tag == "multiField":
            m.field_names.append(name)
            values = [v.joined() for v in ch.children if v.tag == "value"]
            if key == "labels":  # every Labels field: any of them can mark the message forwarded
                m.multi_values.setdefault(key, []).extend(values)
            else:
                m.multi_values[key] = values
        elif ch.tag in ("modelField", "multiModelField"):
            # every model of every field of this name, in the order written: the reader numbers
            # embedded messages that way (/Embedded[n]), any extra data can mark a forward, and a
            # second From never hides the first
            m.field_names.append(name)
            models = [_model(c) for c in ch.children if c.tag == "model"]
            for x in models:
                x.place = (ch.tag == "multiModelField", at)
            m.held.setdefault(key, []).extend(models)
        elif name:
            # Any other named child (a nodeField, say) is not read; naming it puts it among the
            # fields Mabillon does not read in coverage instead of passing it over in silence.
            m.field_names.append(name)
    return m


# ---------------------------------------------------------------- streaming reader


class _Reader:
    """Feeds report.xml through expat and hands over each top-level decoded model as it closes.

    `build(type)` says which top-level models to build; `on_model(el)` receives each built one.
    With `stream_chats`, each message inside a Chat's Messages field is turned into a _Model
    when it closes and kept on the chat (`el.pending`), so the chat's XML is never held whole.
    A RelatedModels element inside a built model (copies of other records, as Cellebrite Reader
    7.48 writes them) is never part of its holder: it goes to `on_related(holder locator, el)`
    when it closes. Without building, the reader still counts models per type and the messages
    of every chat, collects metadata items and extraction details, and observes record times for
    the date order.
    """

    def __init__(
        self,
        build: Callable[[str], bool],
        on_model: Callable[[_El], None],
        stream_chats: bool,
        on_related: Callable[[str, _El], None] | None = None,
    ) -> None:
        self.build = build
        self.on_model = on_model
        self.stream_chats = stream_chats
        self.on_related = on_related
        # messages directly in a chat's Messages field (or any field of message models),
        # counted on every read so the two reads of one file can be compared
        self.chat_messages = 0
        self._top_depth = 0
        self.path: list[str] = []
        self.attr_stack: list[dict[str, str]] = []
        self.building: list[_El] = []
        self.namespace: str | None = None
        self.root: str | None = None
        self.project_attrs: dict[str, str] = {}
        self.counts: Counter[str] = Counter()
        self.extractions: list[dict[str, str]] = []
        self.metadata: list[tuple[str, str, str, str]] = []  # (section, name, value, locator)
        self.tagged_files = 0
        # taggedFiles file id -> its "Local Path" in the package; an Attachment may name its
        # file only through file_id (seen in a third-party sample, docs/ingest/ufdr.md)
        self.tagged_paths: dict[str, str] = {}
        self.tagged_conflicts: set[str] = set()  # ids listed twice with different paths
        self._tagged: tuple[str, list[str]] | None = None
        self._tagged_id: str | None = None
        self.votes: dict[str, DateOrder] = {}
        # ids two messages or calls have (_RecordMapper._repeat), noted by the first read alone
        self.ids: set[str] = set()
        self.repeated_ids: set[str] = set()
        self._top_type: str | None = None
        self._ts_text: list[str] | None = None
        self._item: tuple[str, str, list[str]] | None = None

    # expat handlers ------------------------------------------------------

    def start(self, name: str, attrs: dict[str, str]) -> None:
        ns, _, local = name.rpartition(" ")
        parent = self.path[-1] if self.path else None
        if not self.path:
            self.root, self.namespace, self.project_attrs = local, ns or None, dict(attrs)
        self.path.append(local)
        self.attr_stack.append(attrs)
        depth = len(self.path)
        if (
            local == "model"
            and self._top_type == "Chat"
            and parent == "multiModelField"
            and depth == self._top_depth + 2
            and (
                self.attr_stack[-2].get("name", "").lower() == "messages"
                or attrs.get("type") in MESSAGE_TYPES
            )
        ):
            self.chat_messages += 1
            self._note_id(attrs)
        if self.building:
            el = _El(local, attrs)
            if local == "value":
                el.text = []
            # a RelatedModels element is handed over on its own when it closes; one inside a
            # copy stays with that copy, so the copy's own copies are matched to it
            if local != "RelatedModels" or self._in_related():
                self.building[-1].children.append(el)
            self.building.append(el)
            return
        if local == "model" and parent == "modelType" and depth >= 3:
            if self.path[-3] != "decodedData":
                return
            mtype = attrs.get("type") or self.attr_stack[-2].get("type", "")
            self.counts[mtype] += 1
            self._top_type = mtype
            self._top_depth = depth
            if mtype in MESSAGE_TYPES or mtype == "Call":
                self._note_id(attrs)
            if self.build(mtype):
                el = _El(local, attrs, locator=f"{mtype}[{self.counts[mtype]}]")
                if self.stream_chats and mtype == "Chat":
                    el.pending, el.seen = [], {}
                self.building.append(el)
            return
        if local == "extractionInfo":
            self.extractions.append(dict(attrs))
        elif local == "file" and parent == "taggedFiles":
            self.tagged_files += 1
            self._tagged_id = attrs.get("id") or None
        elif local == "item" and "taggedFiles" in self.path and "decodedData" not in self.path:
            if self._tagged_id and _key(attrs.get("name", "")) == "localpath":
                self._tagged = (self._tagged_id, [])
        elif local == "item" and "decodedData" not in self.path and "taggedFiles" not in self.path:
            section = next(
                (a.get("section", "") for a in reversed(self.attr_stack) if "section" in a), ""
            )
            self._item = (section, attrs.get("name", ""), [])
        elif local == "value" and self._top_type in TABLE_KIND and parent == "field":
            if self.attr_stack[-2].get("name", "").lower() in CALL_TS_FIELDS:
                self._ts_text = []

    def end(self, name: str) -> None:
        local = self.path.pop()
        self.attr_stack.pop()
        if self.building:
            el = self.building.pop()
            if el.tag == "RelatedModels":
                if self.on_related is not None and not self._in_related():
                    self.on_related(self._holder(), el)
                return
            if not self.building:
                self.on_model(el)
                self._top_type = None
            elif (
                el.tag == "model"
                and len(self.building) == 2
                and (pending := self.building[0].pending) is not None
                and (seen := self.building[0].seen) is not None
                and self.building[-1].tag == "multiModelField"
                and (
                    self.building[-1].attrs.get("name", "").lower() == "messages"
                    or el.attrs.get("type") in MESSAGE_TYPES
                )
            ):
                # A message of a chat, under 'Messages' or any field holding message models
                # (never left inside the chat unread).
                fname = self.building[-1].attrs.get("name", "")
                seen[fname] = seen.get(fname, 0) + 1
                self.building[-1].children.pop()  # free the message's XML
                pending.append((f"{self.building[0].locator}/{fname}[{seen[fname]}]", _model(el)))
            elif (
                el.tag == "model"
                and len(self.building) >= 3
                and self.building[-1].tag == "multiModelField"
                and self.building[-2].attrs.get("type") == "Chat"
                and self.building[-3].tag == "RelatedModels"
                and (
                    self.building[-1].attrs.get("name", "").lower() == "messages"
                    or el.attrs.get("type") in MESSAGE_TYPES
                )
            ):
                # a message of a copied chat: only its content key is kept (and any copies it
                # holds), so a long copied chat is never held whole
                el.key = _content_key(_model(el))
                el.children = [
                    c for c in el.children
                    if c.tag == "RelatedModels" or _is_embedded_field(c)
                ]  # fmt: skip
            return
        if local == "model" and self.path and self.path[-1] == "modelType":
            self._top_type = None
        elif local == "item" and self._tagged is not None:
            fid, parts = self._tagged
            path = "".join(parts).strip()
            if path:
                _add_tagged(self.tagged_paths, self.tagged_conflicts, fid, path)
            self._tagged = None
        elif local == "file" and self._tagged_id is not None:
            self._tagged_id = None
        elif local == "item" and self._item is not None:
            section, nm, parts = self._item
            n = len(self.metadata) + 1
            self.metadata.append((section, nm, "".join(parts), f"metadata[{n}]"))
            self._item = None
        elif local == "value" and self._ts_text is not None:
            table = self._top_type or ""
            self.votes.setdefault(table, DateOrder()).observe("".join(self._ts_text))
            self._ts_text = None

    def chars(self, data: str) -> None:
        if self.building:
            top = self.building[-1]
            if top.text is not None:
                top.text.append(data)
        elif self._item is not None:
            self._item[2].append(data)
        elif self._tagged is not None:
            self._tagged[1].append(data)
        elif self._ts_text is not None:
            self._ts_text.append(data)

    def _note_id(self, attrs: dict[str, str]) -> None:
        if (mid := attrs.get("id")) and not self.stream_chats:
            (self.repeated_ids if mid in self.ids else self.ids).add(mid)

    def _in_related(self) -> bool:
        return any(e.tag == "RelatedModels" for e in self.building)

    def _holder(self) -> str:
        """Locator of the model holding a RelatedModels element that just closed: the record,
        the chat message being read (its place once it closes), or a message embedded in
        either (its place as an imported row, at the message's locator + /Embedded[n])."""
        return self._locator(self.building[0], self.building[1:])

    def _locator(self, top: _El, inner: list[_El]) -> str:
        if (
            len(inner) >= 2
            and inner[-1].tag == "model"
            and inner[-2].attrs.get("name", "").lower() == "embeddedinstantmessage"
        ):
            msg = inner[-3] if len(inner) >= 3 else top
            # numbered across all of the message's embedded fields, as message_rows() does
            n = sum(
                1 for f in msg.children if _is_embedded_field(f)
                for c in f.children if c.tag == "model"
            )  # fmt: skip
            return f"{self._locator(top, inner[:-2])}{EMBEDDED_STEP}{n}]"
        if (
            len(inner) == 2
            and top.seen is not None
            and inner[0].tag == "multiModelField"
            and (
                inner[0].attrs.get("name", "").lower() == "messages"
                or inner[1].attrs.get("type") in MESSAGE_TYPES
            )
        ):
            fname = inner[0].attrs.get("name", "")
            return f"{top.locator}/{fname}[{top.seen.get(fname, 0) + 1}]"
        return "/".join([top.locator, *(e.attrs.get("name") or e.tag for e in inner)])

    # driving -------------------------------------------------------------

    def read(self, stream: IO[bytes]) -> None:
        p = expat.ParserCreate(namespace_separator=" ")
        p.buffer_text = True
        p.StartElementHandler = self.start
        p.EndElementHandler = self.end
        p.CharacterDataHandler = self.chars
        p.StartDoctypeDeclHandler = _refuse_doctype
        p.EntityDeclHandler = _refuse_entity
        p.SetParamEntityParsing(expat.XML_PARAM_ENTITY_PARSING_NEVER)
        try:
            while chunk := stream.read(CHUNK):
                p.Parse(chunk, False)
            p.Parse(b"", True)
        except expat.ExpatError as err:
            raise ValueError(f"report.xml is not well-formed XML ({err})") from err
        if self.root != "project":
            raise ValueError(
                f"report.xml has root element {self.root!r}, not 'project'; it is not a "
                "Cellebrite UFDR report Mabillon can read"
            )


def _refuse_doctype(*_a: object) -> None:
    raise ValueError("report.xml declares a document type; Mabillon does not read such XML")


def _refuse_entity(*_a: object) -> None:
    raise ValueError("report.xml declares an entity; Mabillon does not read such XML")


class _HashingReader:
    """A read-only stream that SHA-256 hashes what passes through it."""

    def __init__(self, raw: IO[bytes]) -> None:
        self.raw = raw
        self.h = hashlib.sha256()
        self.size = 0

    def read(self, n: int = -1) -> bytes:
        b = self.raw.read(n)
        self.h.update(b)
        self.size += len(b)
        return b


# ---------------------------------------------------------------- package


def sha256_file(path: Path) -> str:
    """SHA-256 of the package's plain bytes (decrypted as read, in an encrypted case)."""
    h = hashlib.sha256()
    with open_input(path) as f:
        while chunk := f.read(CHUNK):
            h.update(chunk)
    return h.hexdigest()


def _norm_member(name: str) -> str:
    return re.sub(r"^(?:\./|/)+", "", name.replace("\\", "/"))


def find_report(z: zipfile.ZipFile) -> zipfile.ZipInfo:
    found = [
        i
        for i in z.infolist()
        if not i.is_dir() and PurePosixPath(_norm_member(i.filename)).name.lower() == "report.xml"
    ]
    if not found:
        raise ValueError("the package holds no report.xml, so it is not a UFDR Mabillon can read")
    depth = min(_norm_member(i.filename).count("/") for i in found)
    top = [i for i in found if _norm_member(i.filename).count("/") == depth]
    if len(top) > 1:
        raise ValueError(
            "the package holds more than one report.xml at the same level ("
            + ", ".join(i.filename for i in top)
            + "); Mabillon cannot tell which one is the report"
        )
    if top[0].flag_bits & 0x1:
        raise ValueError("report.xml is encrypted in the package; Mabillon cannot read it")
    return top[0]


class _Package:
    """The zip's member names, to find attachment files, and SHA-256 of members on request."""

    def __init__(self, z: zipfile.ZipFile, report: zipfile.ZipInfo) -> None:
        self.z = z
        self.members: dict[str, zipfile.ZipInfo] = {}
        self.folded: dict[str, zipfile.ZipInfo | None] = {}
        for i in z.infolist():
            if i.is_dir() or i is report:
                continue
            n = _norm_member(i.filename)
            self.members[n] = i
            k = n.lower()
            self.folded[k] = None if k in self.folded else i  # None: two members differ by case
        self.hashed: set[str] = set()

    def lookup(self, path: str) -> zipfile.ZipInfo | None:
        n = _norm_member(path.strip())
        return self.members.get(n) or self.folded.get(n.lower())

    def sha256(self, info: zipfile.ZipInfo) -> str | None:
        if info.flag_bits & 0x1:
            return None  # encrypted
        h = hashlib.sha256()
        with self.z.open(info) as f:
            while chunk := f.read(CHUNK):
                h.update(chunk)
        self.hashed.add(info.filename)
        return h.hexdigest()


# ---------------------------------------------------------------- rows


@dataclass
class _ModelRow(Row):
    """A Row whose parties come from Party models, not from a text cell."""

    party_lists: dict[str, list[Party]] = field(default_factory=dict)
    # party fields the record writes, readable or not (a To that is only the owner's mark)
    written_parties: frozenset[str] = frozenset()
    further: bool = False  # a call that writes its From, To or Parties field more than once
    repeated: bool = False  # it writes who is on it, or which way it went, in more than one field
    leading: int = 0  # how many of a call's Parties the last field of that name gives

    def lead(self, parties: list[Party]) -> list[Party]:
        return parties[: self.leading]

    def further_parties(self) -> bool:
        return self.further

    def sides_repeated(self) -> bool:
        return self.repeated

    def named(self, f: str) -> list[Party]:
        return list(self.party_lists.get(f, []))

    def written(self, f: str) -> bool:
        return bool(self.party_lists.get(f)) or f in self.written_parties

    def marked_owner(self, f: str) -> bool:
        return f"{f}:owner" in self.written_parties


def _row(
    locator: str,
    values: dict[str, Cell],
    parties: dict[str, list[Party]],
    attachments: list[str] | None = None,
    written: frozenset[str] = frozenset(),
) -> _ModelRow:
    cells: list[Cell] = [*values.values(), *(attachments or [])]
    return _ModelRow(
        locator,
        cells,
        {k: i for i, k in enumerate(values)},
        list(range(len(values), len(cells))),
        party_lists=parties,
        written_parties=written,
    )


def _sides_repeated(m: _Model) -> bool:
    """Whether the record writes a From, To or Parties field, or one that states its direction, more
    than once."""
    return any(len({x.place for x in m.models(f)}) > 1 for f in ("from", "to", "parties")) or any(
        len(m.every(f)) > 1 for f in ("direction", "type", "folder", "status")
    )


_RECEIVER_ROLES = ("to", "cc", "bcc")


def _party_twice(parties: list[_Model], app: str) -> str | None:
    """'yes' when one of these parties writes its identifier, role or owner mark (or, with no
    identifier, its name) twice with two values: the record then says two things about its sides
    (row M1' of docs/ingest/sides.md). Each is compared as it is read: an identifier as
    party_key compares two in `app`, a mark by whether it says true or false."""
    for x in parties:
        idents = {party_key(v, app) for v in x.every("identifier")}
        marks = {m in _TRUE if m in _TRUE | _FALSE else m
                 for m in (v.lower() for v in x.every("isphoneowner"))}  # fmt: skip
        roles = {v.lower() for v in x.every("role")}
        if len(idents) > 1 or len(marks) > 1 or len(roles) > 1:
            return "yes"
        if not idents and len({plain_name(v) for v in x.every("name")}) > 1:
            return "yes"
    return None


# Fields of a message or call the mapper reads in full, by a rule of their own; any other field it
# reads that is written twice with two values is listed (`_other_twice`)
_BY_RULE = frozenset(
    {"direction", "folder", "status", "type", "messagetype", "videocall", "duration",
     *BODY_FIELDS, *CALL_TS_FIELDS}
)  # fmt: skip


def _other_twice(known_key: str, m: _Model, chat: _Model | None = None) -> str | None:
    """'yes' when another field Mabillon knows is written twice with two values: the record's own,
    its chat's (id, name or app), a name of one of its parties, or a call's StartTime beside the
    time that is read (`_time`)."""
    names = m.more.keys() & _KNOWN[known_key] - _BY_RULE
    of_chat = ("source", *CHAT_ID_FIELDS, *CHAT_NAME_FIELDS)
    return (
        "yes"
        if any(m.differs(n) for n in names)
        or (known_key == "Call" and m.differs("starttime") and bool(m.every(*TS_FIELDS)))
        or (chat is not None and any(chat.differs(n) for n in of_chat))
        or any(
            len({plain_name(v) for v in x.every("name")}) > 1
            for x in m.models("from", "to", "parties", "participants")
        )
        else None
    )


def _sender_owner(
    m: _Model, chat: _Model | None, senders: list[Party], app: str, *own: str
) -> str | None:
    """What the record says about whether its sender is the phone's owner
    (docs/ingest/sides.md): the IsPhoneOwner marks on the sender's identifier (compared as
    party_key compares two parties of one record in `app`) across the message's own parties
    (`own` party fields) and its chat's members: "both" when marked true and false (a TikTok
    message on the public Android 13 phone: its From says false, its chat says true), "yes" or
    "no" when marked one way; with no mark on the sender, "other" when another identifier there is
    marked as the owner's (a received Line message on the public Android 12 phone whose Status
    says Sent), but not on the phone's own messaging (PHONE_TEXT_APPS), where one owner writes
    from two ids; else None."""
    said: set[bool] = set()
    # the sender's own entries say it even when they name no one by an identifier (a From of
    # only the owner's mark, or a name); with a sender named by an identifier, a From naming
    # another identifier is not the sender's (its mark is another id's, below), nor is a From
    # naming none beside other Froms (Claude review on #325: a second From marked the owner's
    # made the first From's message outgoing)
    roled = [y for y in m.models(*own) if (y.text("role") or "").lower() == "from"]
    froms = list({id(y): y for y in m.models("from") + roled}.values())
    first = senders[0] if senders else None
    for x in froms:
        ident = x.text("identifier")
        if len(froms) > 1 and first is not None:
            # several Froms: only the sender's own (by identifier, or by name when the sender
            # has none) says it (Claude review on #325, rounds 2 and 7)
            if first.identifier is not None:
                if ident is None or party_key(ident, app) != party_key(first.identifier, app):
                    continue
            elif ident is not None or plain_name(x.text("name")) != plain_name(first.name):
                continue
        mark = (x.text("isphoneowner") or "").lower()
        if mark in _TRUE:
            said.add(True)
        elif mark in _FALSE:
            said.add(False)
    models = m.models(*own) + (chat.models("participants") if chat else [])
    if not senders or senders[0].identifier is None:
        if said:
            return "both" if said == {True, False} else ("yes" if True in said else "no")
        # a sender named only by name, with no mark, beside an identifier marked the owner's:
        # "other" as for a sender with an identifier (Claude review on #325)
        other = senders and any(
            x.text("identifier") is not None and (x.text("isphoneowner") or "").lower() in _TRUE
            for x in models
        )
        return "other" if other and (app or "").strip().lower() not in PHONE_TEXT_APPS else None
    key = party_key(senders[0].identifier, app)
    other_owner = False
    for x in models:
        mark = (x.text("isphoneowner") or "").lower()
        ident = x.text("identifier")
        if ident is None or party_key(ident, app) != key:
            other_owner = other_owner or (ident is not None and mark in _TRUE)
            continue
        if mark in _TRUE:
            said.add(True)
        elif mark in _FALSE:
            said.add(False)
    if said == {True, False}:
        return "both"
    if said:
        return "yes" if True in said else "no"
    # another id marked as the owner's: "other", an inference that only makes a stated Sent
    # disagree (row M4), never a direction; not on the phone's own messaging, where the owner
    # writes from a number and an Apple ID e-mail alike (Claude review on #325)
    if other_owner and (app or "").strip().lower() not in PHONE_TEXT_APPS:
        return "other"
    return None


def _owner_named(m: _Model, chat: _Model | None, *own: str) -> bool:
    """Whether the record's own parties or its chat's members mark anyone as the phone's owner:
    the owner is then identified for this record, so a party marked false is not the owner's
    (row M12 of docs/ingest/sides.md). A tool may write false on every party it has not
    identified (overseer on #325)."""
    models = m.models(*own) + (chat.models("participants") if chat else [])
    return any((x.text("isphoneowner") or "").lower() in _TRUE for x in models)


def _to_written(m: _Model, *roled_in: str) -> frozenset[str]:
    """{"to"} when the record has a To party, or a party in `roled_in` with a receiver's role,
    even one that names no one (only the owner's mark): its receivers are then stated, never the
    chat's members. Also "to:owner" when such a party carries the owner's mark."""
    written = m.models("to") + [x for x in m.models(*roled_in)
                                if (x.text("role") or "").lower() in _RECEIVER_ROLES]  # fmt: skip
    if not written:
        return frozenset()
    marked = any((x.text("isphoneowner") or "").lower() in _TRUE for x in written)
    return frozenset({"to", "to:owner"}) if marked else frozenset({"to"})


def _party(m: _Model) -> Party | None:
    ident = m.text("identifier")
    name = m.text("name")
    if ident is None and name is None:
        return None
    role = (m.text("role") or "").lower()
    mark = (m.text("isphoneowner") or "").lower()
    return Party(ident, name, mark in _TRUE, role if role in ("from", "to") else None,
                 not_owner=mark in _FALSE)  # fmt: skip


def _parties(models: list[_Model]) -> Iterator[tuple[Party, str]]:
    """Each party with its role as written ('from', 'to', 'cc', ... or '')."""
    for m in models:
        p = _party(m)
        if p is not None:
            yield p, (m.text("role") or "").lower()


def _duration(raw: str | None) -> int | None:
    if raw is None or not raw.strip():
        return None
    t = raw.strip()
    if re.fullmatch(r"\d+", t):
        return int(t)
    m = _TIMESPAN_RE.match(t)
    if not m:
        return None
    d, h, mi, s = m.groups()
    return int(d or 0) * 86400 + int(h) * 3600 + int(mi) * 60 + int(s)


# ---------------------------------------------------------------- writer


class _StreamWriter(_Writer):
    """The shared writer, flushed in batches: accounts and threads go in when first seen, an
    account later found to be the phone's own is updated, and record lists are cleared after
    each batch."""

    def __init__(self, conn: sqlite3.Connection, source_id: str, device_id: str, cov: Coverage):
        super().__init__(conn, source_id, device_id, cov)
        self.new_accounts: list[str] = []
        self.dirty_accounts: set[str] = set()
        self.written_accounts: set[str] = set()
        self.new_threads: list[str] = []
        self.att_meta: dict[str, tuple[str | None, str | None]] = {}  # att id -> (mime, sha)
        self.totals: Counter[str] = Counter()
        # display names first seen while mapping one message that may be dropped as a copy
        self.names_journal: list[tuple[str, str]] | None = None

    def name_added(self, aid: str, name: str) -> None:
        if self.names_journal is not None:
            self.names_journal.append((aid, name))

    def account(
        self, app: str, party: Party, locator: str, scope: str, beside: bool = False
    ) -> str:
        known = len(self.accounts)
        aid = super().account(app, party, locator, scope, beside)
        if len(self.accounts) != known:
            self.new_accounts.append(aid)
        return aid

    def fill_name(self, aid: str, name: str) -> None:
        super().fill_name(aid, name)
        if aid in self.written_accounts:
            self.dirty_accounts.add(aid)

    def mark_owner(self, aid: str) -> None:
        super().mark_owner(aid)
        if aid in self.written_accounts:
            self.dirty_accounts.add(aid)

    def thread(self, app: str, key: str, locator: str, title: str | None) -> str:
        known = len(self.threads)
        tid = super().thread(app, key, locator, title)
        if len(self.threads) != known:
            self.new_threads.append(tid)
        return tid

    def pending(self) -> int:
        return len(self.messages) + len(self.calls) + len(self.contacts)

    def write_pending(self) -> None:
        c = self.conn
        c.executemany(
            "INSERT INTO accounts (id, source_id, locator, device_id, app, identifier,"
            " display_name) VALUES (?, ?, ?, ?, ?, ?, ?)",
            [(aid, self.src, *self._acct(aid)) for aid in self.new_accounts],
        )
        self.written_accounts.update(self.new_accounts)
        self.new_accounts.clear()
        c.executemany(
            "UPDATE accounts SET device_id = ?, display_name = ? WHERE id = ?",
            [(*self.accounts[aid][3:], aid) for aid in sorted(self.dirty_accounts)],
        )
        self.dirty_accounts.clear()
        c.executemany(
            "INSERT INTO threads (id, source_id, locator, device_id, app, title)"
            " VALUES (?, ?, ?, ?, ?, ?)",
            [(tid, self.src, *self._thr(tid)) for tid in self.new_threads],
        )
        self.new_threads.clear()
        c.executemany(
            "INSERT INTO messages (id, source_id, locator, thread_id, sender_account_id,"
            " direction, ts_utc, ts_offset_min, ts_raw, body, lang, deleted_flag, bookmarked)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, ?, ?)",
            self.messages,
        )
        stash_owner_pending(self)  # memory follows one batch (settled in flush)
        before = c.total_changes
        c.executemany(
            "INSERT OR IGNORE INTO message_recipients (message_id, account_id) VALUES (?, ?)",
            self.recipients,
        )
        self.totals["message_recipients"] += c.total_changes - before
        c.executemany(
            "INSERT INTO attachments (id, source_id, locator, message_id, file_name, mime_type,"
            " sha256) VALUES (?, ?, ?, ?, ?, ?, ?)",
            [(*a, *self.att_meta.pop(str(a[0]), (None, None))) for a in self.attachments],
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
        for key, rows in (
            ("messages", self.messages),
            ("attachments", self.attachments),
            ("calls", self.calls),
            ("contacts", self.contacts),
        ):
            self.totals[key] += len(rows)
            rows.clear()
        self.recipients.clear()

    def _acct(self, aid: str) -> tuple[object, ...]:
        loc, app, ident, dev, name = self.accounts[aid]
        return loc, dev, app, ident, name

    def _thr(self, tid: str) -> tuple[object, ...]:
        loc, app, title = self.threads[tid]
        return loc, self.dev, app, title

    def flush(self) -> None:
        apply_deferred_owner_marks(self)  # row M2: before the accounts' owner marks are written
        self.write_pending()
        # every record read: messages the phone's own accounts settle are decided again
        self.totals["message_recipients"] += settle_owner_directions(self)
        multi = [a for a, names in self.account_names.items() if len(names) > 1]
        if multi:
            self.cov.counters["accounts_with_multiple_display_names"] = len(multi)
            self.cov.multi_name_accounts = sorted(multi)[:MAX_LISTED]
            self.cov.notes.append(
                "Some accounts appear with more than one display name; the first one seen is "
                "stored. Ids: " + ", ".join(sorted(multi)[:MAX_LISTED])
            )
        counts = self.cov.counters
        counts["accounts"] = len(self.accounts)
        counts["threads"] = len(self.threads)
        for k in ("messages", "message_recipients", "attachments", "calls", "contacts"):
            counts[k] = self.totals[k]


# ---------------------------------------------------------------- the importer


@dataclass
class _Copies:
    """Copies under one RelatedModels holder that must match it: `one` copies each say what
    the record at `holder` says (or `want`, for copies inside a copy); `chat` copies are the
    messages of a copied chat, matched one to one to the messages of the chat at `holder`."""

    table: str
    kind: str  # "one" or "chat"
    holder: str
    want: bytes | list[bytes] | None
    keys: list[tuple[bytes, str]]  # content key, locator of each copy
    message: bool


@dataclass
class _Scan:
    """What the first pass learns before any record is written."""

    namespace: str | None
    project_attrs: dict[str, str]
    counts: Counter[str]
    extractions: list[dict[str, str]]
    metadata: list[tuple[str, str, str, str]]
    tagged_files: int
    tagged_paths: dict[str, str]
    tagged_conflicts: set[str]
    votes: dict[str, DateOrder]
    accounts: list[_El]
    chat_messages: int = 0
    related: list[tuple[str, _El]] = field(default_factory=list)  # under UserAccounts
    repeated_ids: set[str] = field(default_factory=set)


class UfdrImporter:
    """Implements core.contracts.EvidenceImporter for Cellebrite UFDR packages (.ufdr or .zip).

    Format support is UNVERIFIED (see the module docstring); each import records that."""

    name = IMPORTER_NAME

    def __init__(
        self,
        source_id: str | None = None,
        now: datetime | None = None,
        date_order: str | None = None,
        expected_sha256: str | None = None,
    ) -> None:
        """`date_order` ('mdy' or 'dmy'): the day/month order a person states for times that
        are not ISO 8601. UFDR times are normally ISO 8601 (year first), which is never
        ambiguous; any other form is read only when the package or the stated order decides."""
        if date_order not in (None, "mdy", "dmy"):
            raise ValueError(f"date_order must be 'mdy' or 'dmy', not {date_order!r}")
        self.source_id = source_id
        self.now = now
        self.date_order = date_order
        self.expected_sha256 = expected_sha256  # refuse other bytes (source_file.require_sha256)

    def import_source(self, path: Path, conn: sqlite3.Connection) -> Source:
        sha = sha256_file(path)
        # The package is read again below; _write re-hashes it before committing, so the
        # bytes stored are these.
        require_sha256(path.name, self.expected_sha256, sha)
        with open_input(path) as raw:
            if not zipfile.is_zipfile(raw):
                raise ValueError(f"{path.name} is not a zip package, so it is not a UFDR")
        with open_input(path) as raw, zipfile.ZipFile(raw) as z:
            report = find_report(z)
            scan = _scan(z, report)
            return self._write(path, sha, conn, z, report, scan)

    # ------------------------------------------------------------------

    def _write(
        self,
        path: Path,
        sha: str,
        conn: sqlite3.Connection,
        z: zipfile.ZipFile,
        report: zipfile.ZipInfo,
        scan: _Scan,
    ) -> Source:
        src = self.source_id or _source_id(path, sha)
        if conn.execute("SELECT 1 FROM sources WHERE id = ?", (src,)).fetchone():
            raise ValueError(f"source {src} is already in this case database")
        cov = Coverage()
        cov.summary_found = bool(scan.metadata)
        meta = _meta(scan.metadata)
        said = _zones_stated(scan.metadata)
        devices = sorted({e.get("deviceName", "").strip() for e in scan.extractions} - {""})
        if len(devices) > 1:
            raise ValueError(
                "this UFDR holds extractions from more than one device ("
                + ", ".join(repr(d) for d in devices)
                + "); Mabillon imports one device per file, so its records cannot be attributed. "
                "Ask for one package per device"
            )

        report_order = DateOrder()
        for v in scan.votes.values():
            report_order = report_order.merged(v)
        stated = (
            DateOrder(int(self.date_order == "dmy"), int(self.date_order == "mdy"))
            if self.date_order
            else None
        )
        extracted_utc = None
        if "extraction_start" in meta:
            order = stated or (
                report_order if report_order.label in ("dmy", "mdy") else DateOrder()
            )
            extracted_utc = parse_time(meta["extraction_start"][0], order, None).ts.utc
            if extracted_utc is None:
                cov.counters["extraction_time_unread"] += 1
        types = sorted({_extraction_type(e.get("type")) for e in scan.extractions}, key=str)
        ext_type = types[0] if len(types) == 1 else ExtractionType.UNKNOWN
        if len(types) > 1:
            cov.notes.append(
                "The package holds extractions of more than one type, so the source's extraction "
                "type is recorded as unknown; the types are listed in the coverage record."
            )
        device_label = _device_label(meta, devices)
        tool_version = meta.get("tool_version", (None, ""))[0]
        source = Source(
            id=src,
            kind=SourceKind.UFDR,
            fidelity=Fidelity.UNKNOWN,
            extraction_type=ext_type,
            file_name=path.name,
            sha256=sha,
            tool_name="Cellebrite (UFDR package)",
            tool_version=tool_version,
            extracted_at_utc=extracted_utc,
            imported_at_utc=self.now or datetime.now(UTC),
        )
        dev = f"dev:{src}"
        tables: dict[str, TableCoverage] = {}
        tctx: dict[str, TimeContext] = {}
        for t, kind in TABLE_KIND.items():
            if not scan.counts.get(t):
                continue
            tc = TableCoverage(name=t, kind=kind.value, header_locator=None)
            tables[t] = tc
            own = scan.votes.get(t, DateOrder())
            if kind in (RecordKind.CONTACTS, RecordKind.ACCOUNTS):
                eff = own
            elif stated is not None:
                eff = stated
                tc.date_order_basis = "stated at import"
                if own.label not in ("undecided", self.date_order):
                    cov.counters["values_contradicting_stated_date_order"] += (
                        own.mdy_votes if self.date_order == "dmy" else own.dmy_votes
                    )
            elif own.label != "undecided":
                eff = own
                tc.date_order_basis = "this table"
            elif report_order.label in ("dmy", "mdy"):
                eff = report_order
                tc.date_order_basis = "other tables in the report"
            else:
                eff = own
                tc.date_order_basis = "none"
            if kind not in (RecordKind.CONTACTS, RecordKind.ACCOUNTS):
                tc.date_order = eff.label
            tctx[t] = TimeContext(eff, None, {}, tc)
        for t, n in sorted(scan.counts.items()):
            if t in TABLE_KIND:
                continue
            cov.not_imported.append(
                {
                    "name": t,
                    "reason": (
                        "category not imported"
                        if t in NOT_IMPORTED_TYPES
                        else "model type not recognised"
                    ),
                    "records": n,
                }
            )

        w = _StreamWriter(conn, src, dev, cov)
        pkg = _Package(z, report)
        rd = _RecordMapper(w, pkg, tables, tctx, scan.tagged_paths, scan.tagged_conflicts)
        rd.repeated_ids = scan.repeated_ids
        w.flag_hook = rd._flag  # the shared mapper's listings, as the reader's own
        w.lists_message_sides = True
        w.keeps_copy_sig = True
        if scan.tagged_conflicts:
            cov.counters["tagged_file_ids_repeated"] = len(scan.tagged_conflicts)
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
                    meta["device"][1] if "device" in meta else "extractionInfo[1]",
                    device_label or f"Device in {path.name}",
                    device_label,
                    meta.get("os", (None, ""))[0],
                    None if len(said) > 1 else meta.get("device_time_zone", (None, ""))[0],
                ),
            )
            for holder, el in scan.related:  # first: the accounts holding copies are known
                rd.related(holder, el)
            for el in scan.accounts:
                rd.user_account(el)
            rd.settle_related()
            reader = _Reader(
                lambda t: t in TABLE_KIND and t != "UserAccount", rd.model, True, rd.related
            )
            with z.open(report) as f:
                hashing = _HashingReader(f)
                reader.read(hashing)
            rd.finish_related()
            rd.finish_held_twice()
            w.flush()
            chat_read = tables["Chat"].rows_read if "Chat" in tables else 0
            if not scan.chat_messages == reader.chat_messages == chat_read:
                raise ValueError(  # a chat message was skipped or counted twice: store nothing
                    f"report.xml gave {scan.chat_messages} chat messages on the first read, "
                    f"{reader.chat_messages} on the second and {chat_read} imported or listed; "
                    "nothing was imported"
                )
            for t, tc in tables.items():
                if t not in ("Chat", "UserAccount") and tc.rows_read != scan.counts[t]:
                    raise ValueError(  # the two passes over one file disagree: store nothing
                        f"report.xml gave {scan.counts[t]} {t} records on the first read and "
                        f"{tc.rows_read} on the second; nothing was imported"
                    )
            code_listed_accounts(conn, source.id, cov)
            payload = coverage_payload(
                source,
                IMPORTER_NAME,
                None,
                None,
                cov,
                sorted({TABLE_KIND[t] for t in tables}),
                report_order,
                self.date_order,
            )
            cov.tables = list(tables.values())
            payload["tables"] = [_table_dict(tc, rd) for tc in cov.tables]
            if len(said) > 1:
                payload[SEVERAL_ZONES] = said
            payload.update(
                importer_version=IMPORTER_VERSION,
                fidelity_reason=FIDELITY_REASON,
                format_support=FORMAT_SUPPORT,
                layout="xml",
                ufdr={
                    "report_member": report.filename,
                    "report_sha256": hashing.h.hexdigest(),
                    "report_bytes": hashing.size,
                    "namespace": scan.namespace,
                    "namespace_known": scan.namespace == KNOWN_NAMESPACE,
                    "report_version": scan.project_attrs.get("reportVersion"),
                    "extractions": [_extraction(e) for e in scan.extractions],
                    "partial_extractions": [
                        e.get("name") or e.get("id", "")
                        for e in scan.extractions
                        if (e.get("IsPartialData") or "").lower() in _TRUE
                    ],
                    "metadata_items": len(scan.metadata),
                    "metadata_read": {k: v[1] for k, v in sorted(meta.items())},
                    "tagged_files": scan.tagged_files,
                    "package_files": len(pkg.members),
                    "package_files_hashed": len(pkg.hashed),
                    "model_counts": dict(sorted(scan.counts.items())),
                    "deleted_state_values": dict(sorted(rd.deleted_states.items())),
                    "related_copies_by_type": dict(sorted(rd.related_counts.items())),
                    # every message not imported because it is held twice: its locator -> the
                    # locator of the message imported (uncapped; ufdr-check verifies each)
                    "held_twice": dict(rd.held_twice),
                },
            )
            forwarded.mark(conn, cov.forwarded_records, cov.forwarded_from)
            payload["counts"] = dict(sorted(cov.counters.items()))
            payload["unmapped_direction_values"] = dict(cov.unmapped_direction_values)
            payload["notes"] = cov.notes
            check = tested.at_import(
                IMPORTER_NAME, source.id, source.file_name, scan.project_attrs.get("reportVersion")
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
            if sha256_file(path) != sha:  # the package changed while it was read: store nothing
                raise ValueError(
                    f"{path.name} changed while Mabillon read it; nothing was imported. Nothing "
                    "should change a copied input, so check the case folder"
                )
        return source


def _scan(z: zipfile.ZipFile, report: zipfile.ZipInfo) -> _Scan:
    accounts: list[_El] = []
    related: list[tuple[str, _El]] = []
    reader = _Reader(
        lambda t: t == "UserAccount", accounts.append, False, lambda h, el: related.append((h, el))
    )
    with z.open(report) as f:
        reader.read(f)
    return _Scan(
        namespace=reader.namespace,
        project_attrs=reader.project_attrs,
        counts=reader.counts,
        extractions=reader.extractions,
        metadata=reader.metadata,
        tagged_files=reader.tagged_files,
        tagged_paths=reader.tagged_paths,
        tagged_conflicts=reader.tagged_conflicts,
        votes=reader.votes,
        accounts=accounts,
        chat_messages=reader.chat_messages,
        related=related,
        repeated_ids=reader.repeated_ids,
    )


# ---------------------------------------------------------------- models -> canonical rows


# A message held twice in one package (found on the public Reader 7.48 test phones, 2026-12-15):
# - the same message id twice: iOS 15 writes each iMessage and SMS in two chats with the same
#   GUID; Android 13 writes some Google Messages rows twice with the same content:// id;
# - Google Messages' copy of a row in Android's message store: an Identifier
#   'content://sms/N' or 'content://mms/N' names the store's row N (an MMS store row's
#   Identifier is N; an SMS store row has none, so it is matched by its words).
# The later one is imported only when it says what the earlier one says (_Copy.same_as); one
# that may be the same message but differs is imported and flagged, so a count over it stays
# open (count check: numbered copies).
_GUID_RE = re.compile(r"[0-9A-Fa-f]{8}(?:-[0-9A-Fa-f]{4}){3}-[0-9A-Fa-f]{12}")
_STORE_ROW_RE = re.compile(r"content://(sms|mms)/(\d+)")
COPY_WITHIN_S = 2  # seconds: as LEAPP matches Google Messages copies (core/ingest/leapp.py)


@dataclass(slots=True)
class _Copy:
    """What a message says, as imported, for matching a later copy of it."""

    mid: str
    locator: str
    sender: str | None
    direction: str
    ts: datetime | None
    body: bytes  # blake2b of the body as imported
    # each attachment as imported: (file name, MIME type, SHA-256 of the file found), sorted
    attachments: tuple[tuple[str, str | None, str | None], ...]
    recipients: frozenset[str]
    state: str | None  # deleted state as written, lower case
    # forwarded, carrying an embedded message, recovered by carving or decoded with less than
    # high confidence: never dropped as a copy, since the kept row would not show it
    marked: bool
    mirror: bool  # Google Messages' copy (content:// id), not the message store's row
    thread: str = ""
    matched: bool = False  # a store row and its Google Messages copy pair once
    # what the record states about its sides (sender and receivers as written, the direction
    # its columns state and whether only Status states it, owner marks, whether it contradicts
    # itself), for a message stored with no side or waiting on the owner's accounts: two such
    # copies are compared on it instead of the stored sides (Claude review on #325)
    written: tuple[object, ...] | None = None
    others: frozenset[str] = frozenset()  # a top-level SMS's role-less parties (copy_others)
    service: tuple[str, ...] = ()  # what it says about its service (_service_said)

    def same_as(self, o: _Copy) -> bool:
        """Whether `o` says exactly what this message says, record state included (an unknown
        state matches only an unknown one): only then is it dropped as a copy."""
        mixed = (self.written is None) != (o.written is None)
        both = self.written is not None and o.written is not None
        return (
            self.others == o.others  # role-less parties differ: listed at most, never dropped
            and not (self.marked or o.marked)
            and self.state == o.state
            # one that says anything else about its service, read or not, is listed, never
            # dropped: the kept row would not show it (Claude review on #364)
            and self.service == o.service
            and self.same_words(o)
            and (not mixed or self._same_stored(o))
            # both wait on the owner or contradict themselves: dropped only when they state the
            # same; else listed (they may settle alike: Claude review on #325)
            and (not both or self.written == o.written)
        )

    def _same_stored(self, o: _Copy) -> bool:
        return (
            self.sender == o.sender
            and self.direction == o.direction
            and self.recipients == o.recipients
        )

    def same_words(self, o: _Copy) -> bool:
        """Whether `o` says what this message says, apart from its record state and marks."""
        if self.ts is None or o.ts is None:
            return False
        a, b = self.others, o.others
        if not (a <= b or b <= a):
            return False  # role-less parties to different people: two messages
        if self.written is not None or o.written is not None:
            # one copy waits on the owner's accounts or contradicts itself and the other does
            # not: dropped only when both hold the same sides when read (same_as), else listed
            # as one that may be held twice, so a count over it holds open (Claude review, #325);
            # the direction stays open, but the parties one names (wherever they are placed) must
            # all be among the other's, as written where both wait (rounds 3, 11 and 13)
            waits, read = (self, o) if self.written is not None else (o, self)
            said = waits.written or (None, ())
            named = {said[0], *said[1]} | waits.others  # type: ignore[misc]
            if read.written is not None:
                rsaid = read.written
                stored = {rsaid[0], *rsaid[1]} | read.others  # type: ignore[misc]
            else:
                stored = {read.sender, *read.recipients} | read.others
            named.discard(None)
            stored.discard(None)
            sides = named <= stored or stored <= named
        else:
            sides = self._same_stored(o)
        return (
            sides
            and self.body == o.body
            and self.attachments == o.attachments
            and abs((self.ts - o.ts).total_seconds()) <= COPY_WITHIN_S
        )


@dataclass(slots=True)
class _Added:
    """What reading and mapping one message that may be a copy added, taken back if dropped."""

    counters: Counter[str]
    unmapped: Counter[str]
    flags: list[tuple[str, str, str]]  # (record type, flag reason, locator), listed if kept
    accounts: list[str]  # accounts first made for it
    owners: list[str]  # accounts it first marked as the phone owner's
    names: list[tuple[str, str]]  # (account, display name) it first gave an account
    # (app slug, identifier) it first named as the phone owner's (a chat member's mark beside a
    # To that names no one readable)
    owner_idents: list[tuple[str, str]] = field(default_factory=list)
    # the owner marks it holds back until every record is read (row M2; deferred_journal)
    deferred: list[tuple[tuple[str, str | None, bool], tuple]] = field(default_factory=list)


@dataclass(slots=True)
class _Ident:
    """What _note_ident reads from a message for the copy match."""

    ident: str | None  # the Identifier field
    kind: str  # its Type, else the model type, lower case
    state: str | None  # deleted state as written
    marked: bool  # see _Copy.marked
    service: tuple[str, ...] = ()  # what it says about its service (_service_said)


# The fields read for a message's service and for a call's kind
_SERVICE_NAMES = ("type", "messagetype")
_CALL_KIND_NAMES = ("direction", "type", "status")
_READ_IN_FULL = {"message": _SERVICE_NAMES, "Call": (*_CALL_KIND_NAMES, "videocall")}


def _numbered(key: str, values: Sequence[Cell]) -> dict[str, Cell]:
    """key, key#2, key#3 ... -> each value (Row.texts reads them all)."""
    return {key if n == 1 else f"{key}#{n}": v for n, v in enumerate(values, 1)}


def _service_said(m: _Model) -> tuple[str, ...]:
    """What a message says about its service, read or not: two copies that differ here do not
    say the same (case, spaces, dashes and underscores set aside; one value in two fields is
    said once)."""
    said = {re.sub(r"[\s_\-]+", "", v.lower()) for v in m.every(*_SERVICE_NAMES)}
    return tuple(sorted(said))


def _kind(m: _Model) -> str:
    """A message's Type, else its model type for a standalone SMS or MMS, lower case."""
    return (m.text("type") or (m.type if m.type in ("SMS", "MMS") else "")).strip().lower()


def _indexed(ident: str | None, kind: str) -> bool:
    """Whether a message is matched as a copy at all (see _copy_keys)."""
    return kind in ("sms", "mms") or bool(
        ident and (_GUID_RE.fullmatch(ident) or ident.startswith("content://"))
    )


def _copy_keys(
    app: str, thread: str, ident: str | None, kind: str, c: _Copy
) -> list[tuple[str, tuple[object, ...]]]:
    """The keys a message is indexed under as a copy: ('id', ...) for its message id (the
    thread too, unless the id is a GUID or a content:// row, which name one message wherever
    they are), ('row', ...) for the store row it is or copies, ('text', ...) for an SMS by its
    words and the 2-second slot of its time (_lookup_keys also looks in the slots beside it).
    An app's own message numbers are per chat in many apps, so they never match across
    threads. Only the phone's own texts (SMS, MMS) and messages with a GUID or a content://
    id are indexed: the index holds one small entry per such message (docs/ingest/ufdr.md)."""
    keys: list[tuple[str, tuple[object, ...]]] = []
    if not _indexed(ident, kind):
        return keys
    if ident:
        row = _STORE_ROW_RE.fullmatch(ident)
        if row or _GUID_RE.fullmatch(ident):
            keys.append(("id", (app, ident)))
        else:
            keys.append(("id", (app, thread, ident)))
        if row:
            keys.append(("row", (app, row[1], row[2])))
        elif kind in ("sms", "mms") and ident.isdigit():
            keys.append(("row", (app, kind, ident)))
    if kind == "sms" and c.ts is not None and (not ident or ident.startswith("content://sms/")):
        slot = int(c.ts.timestamp()) // COPY_WITHIN_S
        # sides, direction and thread are left to same_as / same_words: a copy whose direction
        # waits on the owner's accounts, threaded by what it wrote, is found beside one that
        # states it (Claude review on #325)
        keys.append(("text", (app, c.body, slot)))
    return keys


_CopyKey = tuple[str, tuple[object, ...]]


def _lookup_keys(keys: list[_CopyKey]) -> list[_CopyKey]:
    """The keys an earlier copy may be indexed under: a 'text' key in its own 2-second slot and
    the slots on either side, so any copy within COPY_WITHIN_S is found without scanning every
    earlier message with the same words."""
    out: list[_CopyKey] = []
    for kind, key in keys:
        slot = key[-1]
        if kind == "text" and isinstance(slot, int):
            out += [(kind, (*key[:-1], slot + d)) for d in (0, -1, 1)]
        else:
            out.append((kind, key))
    return out


_party_key_for_copy = party_key  # the copy match compares accounts as parties are


def _utc(value: object) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


class _RecordMapper:
    def __init__(
        self,
        w: _StreamWriter,
        pkg: _Package,
        tables: dict[str, TableCoverage],
        tctx: dict[str, TimeContext],
        tagged_paths: dict[str, str] | None = None,
        tagged_conflicts: set[str] | None = None,
    ) -> None:
        self.w = w
        self.pkg = pkg
        self.tagged_paths = tagged_paths or {}
        self.tagged_conflicts = tagged_conflicts or set()
        self.tables = tables
        self.tctx = tctx
        self.cov = w.cov
        self.deleted_states: Counter[str] = Counter()
        self.unknown_fields: dict[str, list[str]] = {}
        self.flag_counts: dict[str, Counter[str]] = {}
        self.model_ids: set[str] = set()
        # an id the first read saw twice -> each record imported under it, with what it says
        self.repeated_ids: set[str] = set()
        self.said_under: dict[str, list[tuple[str, _Said]]] = {}
        self.differs: set[str] = set()  # the second of two that differ: never dropped as a copy
        # Copies under RelatedModels: how many of each type, and for messages, calls, contacts
        # and accounts their content key (_content_key), matched to the record holding them
        self.related_counts: Counter[str] = Counter()
        # the copies of the record being read: matched (settle_related) once it is mapped, and
        # dropped, so nothing grows with the number of copies in the package
        self.related_copies: list[_Copies] = []
        self.copies_seen = 0
        self.copies_matched = 0
        # content keys only of records holding copies: a record's RelatedModels closes before
        # the record is mapped, so its holders are known by then and nothing else is kept
        self.holders: set[str] = set()
        self.related_seen: dict[str, int] = {}  # holder -> copies numbered so far
        self.chat_context: dict[str, bytes] = {}  # holder chat locator -> _chat_context
        self.record_keys: dict[str, bytes] = {}  # holder locator -> its content key
        self.chat_keys: dict[str, list[bytes]] = {}  # holder chat locator -> its messages' keys
        # messages held twice (_Copy): what each message read so far says, by key, and each
        # copy not imported -> the message it copies
        self.msg_ident: dict[str, _Ident] = {}  # locator -> what _note_ident read
        self.copy_index: dict[tuple[str, tuple[object, ...]], list[_Copy]] = {}
        self.held_twice: dict[str, str] = {}
        # threads that keep a message, and each thread a copy was dropped from -> that copy:
        # a thread whose every message was held twice is flagged (finish_held_twice)
        self.threads_kept: set[str] = set()
        self.threads_of_copies: dict[str, str] = {}
        # what reading each such message's row added (_begin_row): counters, then its flags
        self.row_added: dict[str, tuple[Counter[str], list[tuple[str, str, str]]]] = {}
        self.row_flags: list[tuple[str, str, str]] | None = None
        # messages with an attachment that names no file and no name: no copy match can
        # compare it, so such a message is never dropped as a copy (CodeRabbit on #297)
        self.att_unrepresented: set[str] = set()

    def _repeat(self, table: str, m: _Model, locator: str, chat: _Model | None = None) -> bool:
        """True for a message or call whose model id an earlier record already had and that says
        nothing the earlier one does not: the same record listed twice (say, inside a chat and
        on its own) is imported once. One that says anything else is imported too, and flagged:
        nothing shows which of the two is right."""
        mid = m.attrs.get("id")
        if not mid:
            return False
        self.model_ids.add(mid)
        if mid not in self.repeated_ids:
            return False
        said, earlier = _said(m, chat), self.said_under.setdefault(mid, [])
        if all(_adds(first, said) for _rid, first in earlier):
            rid = f"{'call' if table == 'Call' else 'msg'}:{self.w.src}:{locator}"
            if earlier:
                self._flag(table, "same_id_says_something_else", locator)
                self.cov.numbered_copy_records += [earlier[0][0], rid]
                self.cov.counters["records_with_an_earlier_id_that_say_something_else"] += 1
                self.differs.add(locator)
            earlier.append((rid, said))
            return False
        self._record_key(locator, m)  # its copies still match it, though not imported again
        self._record_embedded(locator, m)
        tc = self.tables[table]
        tc.rows_read += 1
        tc.rows_skipped["same_id_as_an_earlier_record"] += 1
        _listed(tc.skipped_locators, "same_id_as_an_earlier_record", locator)
        return True

    def _count_pictures(self, m: _Model) -> None:
        n = sum(1 for e in m.models("entries") if _is_picture(e))
        if n:
            self.cov.counters["picture_entries_not_identifiers"] += n

    def _flag(self, table: str, reason: str, locator: str) -> None:
        """A record the expert should open: counted per record type, first locators listed. A
        message that may be dropped as a copy lists its locator only once it is kept
        (_held_twice), so a dropped copy never takes one of the listed places (CodeRabbit on
        #297)."""
        self.flag_counts.setdefault(table, Counter())[reason] += 1
        if self.row_flags is not None:
            self.row_flags.append((table, reason, locator))
        else:
            _listed(self.tables[table].flagged_locators, reason, locator)

    # bookkeeping ---------------------------------------------------------

    def _not_read(self, table: str, name: str) -> None:
        seen = self.unknown_fields.setdefault(table, [])
        if name not in seen and len(seen) <= MAX_FIELD_NAMES:
            seen.append(name if len(seen) < MAX_FIELD_NAMES else MORE_FIELDS)

    def _fields(self, table: str, known_key: str, m: _Model) -> None:
        known = _KNOWN[known_key]
        for n in m.field_names:
            low = n.lower()
            if low in _NOT_KEPT.get(known_key, ()):
                if not m.filled(low):
                    continue
            elif low in known or (
                low == "labels" and all(map(is_forwarded_label, m.multi_values.get(low, ["-"])))
            ):
                continue
            self._not_read(table, n)
        tc = self.tables[table]
        for n in m.duplicates:
            if all(d["column"] != n for d in tc.duplicate_columns):
                every, name = _READ_IN_FULL.get(known_key, ()), n.lower()
                compare = known_key in ("message", "Call") and name in known
                tc.duplicate_columns.append(
                    {"column": n, "field": name, "used": n}
                    | ({"read_for": "compare"} if compare else {})
                    | ({"read_for": "kind"} if name in every else {})
                )

    def _flags(
        self, table: str, m: _Model, locator: str, embedded_in: _Model | None = None
    ) -> str | None:
        """The record's deleted state as the package wrote it, and its recovery flags."""
        state = _deleted_state(m)
        if state is not None:
            self.deleted_states[state] += 1
        carved, conf_not_high = _recovery(m.attrs, m.text("carved", "iscarved"))
        if carved:
            self.cov.counters["records_recovered_by_carving"] += 1
            self._flag(table, "carved", locator)
        if conf_not_high:
            self.cov.counters["records_decoding_confidence_not_high"] += 1
            self._flag(table, "decoding_confidence_not_high", locator)
        if table != "Contact" and table != "Call":
            if m.text("subject"):
                self._flag(table, "subject_not_stored", locator)
            # The message stays the forwarder's (sender, direction); it is marked forwarded, with
            # the original author when the package names one, and core/ingest/forwarded.py keeps
            # it from supporting or contradicting a claim, and the expert is told which ones.
            mid = f"msg:{self.w.src}:{locator}"
            if embedded_in is not None:
                # An original carried inside another message, imported as a record of its own:
                # always forwarded (someone else passed these words on), with its own sender as
                # the original author only when it names exactly one and is not itself forwarded.
                self.cov.counters["embedded_messages_imported"] += 1
                self.cov.forwarded_records.setdefault("embedded_copy", []).append(mid)
                author = None if _forwarded(m) else _sole_sender(m)
                if author:
                    self.cov.forwarded_from[mid] = author
                self._flag(table, "embedded_original_imported", locator)
            elif _forwarded(m):
                self.cov.counters["messages_marked_forwarded"] += 1
                self.cov.forwarded_records.setdefault("forwarded", []).append(mid)
                author = _original_author(m)
                if author:
                    self.cov.forwarded_from[mid] = author
                self._flag(table, "forwarded", locator)
            if m.models("embeddedinstantmessage"):
                self.cov.forwarded_records.setdefault("embedded", []).append(mid)
                if embedded_in is None:
                    # one level is imported: see embedded_rows
                    self.cov.counters["messages_with_embedded_message_imported_separately"] += 1
                    self._flag(table, "embedded_message_imported_separately", locator)
                else:
                    # a message nested inside an embedded one is not imported
                    self.cov.counters["messages_with_embedded_message_not_imported"] += 1
                    self._flag(table, "embedded_message_not_imported", locator)
        return state

    def _time(self, table: str, m: _Model, locator: str, names: tuple[str, ...]) -> dict[str, Cell]:
        """The record's time as written, every one when it writes several; a record with none is
        listed, never given one. A call's StartTime is read only where it writes no other time: it
        may be another moment of the call, not its time written twice."""
        raws = m.raws(*TS_FIELDS)
        if not any(v.strip() for v in raws):
            raws = m.raws(*names)
        if not any(v.strip() for v in raws):
            self._flag(table, "no_time", locator)
        return _numbered("ts", raws)

    def _maybe_write(self) -> None:
        if self.w.pending() >= BATCH:
            self.w.write_pending()

    # copies under RelatedModels --------------------------------------------

    def related(self, holder: str, rel: _El) -> None:
        """Models a record holds under RelatedModels. On public Reader 7.48 packages each one is
        a copy of the record holding it (the same record decoded again from another source:
        same text, time, parties, deleted state and attachments, new id), so none is imported
        again. Each is counted and, once the read ends (finish_related), matched to its holder:
        a copied message, call, contact or account to the holder itself, and the messages of a
        copied chat one to one to the holder chat's messages. One that does not match is
        listed for review."""
        table = holder.split("[", 1)[0]
        message_holder = (
            (table in MESSAGE_TYPES and "/" not in holder)
            or _CHAT_MESSAGE_LOC.fullmatch(holder) is not None
            or holder.rpartition("/")[2].startswith(EMBEDDED_STEP[1:])
        )
        self.holders.add(holder)
        models = [c for c in rel.children if c.tag == "model"]
        for el in models:
            # numbered across all of the holder's RelatedModels elements, as ufdr-check does
            i = self.related_seen[holder] = self.related_seen.get(holder, 0) + 1
            t = el.attrs.get("type", "")
            loc = f"{holder}/Related[{i}]"
            self.related_counts[t] += 1
            m = _model(el)
            if t == "Chat":
                keys: list[tuple[bytes, str]] = []
                ctx = _chat_context(m)
                for key, where, x in _chat_copy_messages(loc, el):
                    keys.append((_in_chat(ctx, key), where))
                    self._nested(table, where, key, x, True)
                self.related_copies.append(_Copies(table, "chat", holder, None, keys, True))
                self._nested_chats(table, loc, [k for k, _w in keys], el)
            elif t in COPY_TYPES or message_holder or (table in COPY_KINDS and "/" not in holder):
                # a message's copy (top-level, in a chat or embedded) is a message whatever
                # its type is named, as its holder; a call's, contact's or account's copy of
                # another type is matched to it too, and so listed (it never says the same)
                key = _content_key(m)
                is_message = t in MESSAGE_TYPES or message_holder
                self.related_copies.append(
                    _Copies(table, "one", holder, None, [(key, loc)], is_message)
                )
                self._nested(table, loc, key, el, is_message)

    def _nested_chats(self, table: str, loc: str, want: list[bytes], chat: _El) -> None:
        """Chats copied inside a copied chat: their messages match that copy's one to one."""
        i = 0  # numbered across all of the copy's RelatedModels elements
        for rel in (c for c in chat.children if c.tag == "RelatedModels"):
            for x in (c for c in rel.children if c.tag == "model"):
                i += 1
                t = x.attrs.get("type", "")
                self.related_counts[t] += 1
                where = f"{loc}/Related[{i}]"
                if t != "Chat":
                    if t in COPY_TYPES:  # another kind than the chat holding it: listed
                        key = _content_key(_model(x))
                        is_message = t not in COPY_KINDS
                        own = _content_key(_model(chat))
                        self.related_copies.append(
                            _Copies(table, "one", loc, own, [(key, where)], is_message)
                        )
                        self._nested(table, where, key, x, is_message)
                    continue
                msgs = list(_chat_copy_messages(where, x))
                ctx = _chat_context(_model(x))
                keys = [(_in_chat(ctx, k), w) for k, w, _el in msgs]
                self.related_copies.append(_Copies(table, "chat", loc, want, keys, True))
                for k, w, y in msgs:
                    self._nested(table, w, k, y, True)
                self._nested_chats(table, where, [k for k, _w in keys], x)

    def _nested(self, table: str, loc: str, want: bytes, el: _El, message: bool) -> None:
        """Copies inside a copy (a RelatedModels element in a copied record), at any depth:
        each must say what the copy holding it says (`want`). A copy held by a message
        (`message`) is a message whatever its type is named, as at the top level."""
        i = 0  # numbered across all of the copy's RelatedModels elements
        for rel in (c for c in el.children if c.tag == "RelatedModels"):
            for x in (c for c in rel.children if c.tag == "model"):
                i += 1
                t = x.attrs.get("type", "")
                where = f"{loc}/Related[{i}]"
                self.related_counts[t] += 1
                if t == "Chat":
                    # a chat copied under another kind of record: none of its messages can
                    # match one of the holder's, so each is listed, as at the top level
                    msgs = list(_chat_copy_messages(where, x))
                    ctx = _chat_context(_model(x))
                    keys = [(_in_chat(ctx, k), w) for k, w, _el in msgs]
                    self.related_copies.append(_Copies(table, "chat", loc, [], keys, True))
                    for k, w, y in msgs:
                        self._nested(table, w, k, y, True)
                    self._nested_chats(table, where, [k for k, _w in keys], x)
                elif (
                    t in COPY_TYPES
                    or t == el.attrs.get("type")
                    or message
                    or el.attrs.get("type") in COPY_KINDS
                ):
                    key = _content_key(_model(x))
                    is_message = t in MESSAGE_TYPES or message
                    self.related_copies.append(
                        _Copies(table, "one", loc, want, [(key, where)], is_message)
                    )
                    self._nested(table, where, key, x, is_message)
        # a message embedded in this one can hold copies too, at its /Embedded[n] locator
        embedded = (e for f in el.children if _is_embedded_field(f) for e in f.children)
        for n, e in enumerate((e for e in embedded if e.tag == "model"), 1):
            self._nested(table, f"{loc}{EMBEDDED_STEP}{n}]", _content_key(_model(e)), e, True)

    def finish_related(self) -> None:
        self.settle_related()
        if self.copies_seen:
            self.cov.counters["related_copies"] = self.copies_seen
        if self.copies_matched:
            self.cov.counters["related_copies_matching_a_record"] = self.copies_matched

    def settle_related(self) -> None:
        """Match the copies held so far to their holders, all of which are mapped by now (a
        record's copies are all inside it), then drop the copies and the holders' keys."""
        for c in self.related_copies:
            self.copies_seen += len(c.keys)
            if c.kind == "chat":
                left = Counter(
                    c.want if isinstance(c.want, list) else self.chat_keys.get(c.holder, ())
                )
            else:
                want = c.want if c.want is not None else self.record_keys.get(c.holder)
                left = Counter({want: len(c.keys)}) if want is not None else Counter()
            for key, loc in c.keys:
                if left[key] > 0:
                    left[key] -= 1
                    self.copies_matched += 1
                    continue
                self.cov.counters["related_copies_matching_no_record"] += 1
                # ufdr-check accounts for these by count past the locators listed
                if c.message:
                    self.cov.counters["related_message_copies_matching_no_record"] += 1
                else:
                    self.cov.counters["related_record_copies_matching_no_record"] += 1
                self._flag(c.table, "related_copy_unmatched", loc)
        self.related_copies.clear()
        self.holders.clear()
        self.related_seen.clear()
        self.chat_context.clear()
        self.record_keys.clear()
        self.chat_keys.clear()

    def _record_key(self, locator: str, m: _Model) -> None:
        chat, _, _ = locator.rpartition("/")
        if locator not in self.holders and chat not in self.holders:
            return
        key = _content_key(m)
        if locator in self.holders:
            self.record_keys[locator] = key
        if chat in self.holders:
            ctx = self.chat_context.get(chat, b"")
            self.chat_keys.setdefault(chat, []).append(_in_chat(ctx, key))

    def _record_embedded(self, locator: str, m: _Model) -> None:
        """Keys of the messages embedded in a message, at every level, at their /Embedded[n]
        locators: a copy one of them holds is matched to it."""
        for n, e in enumerate(m.models("embeddedinstantmessage"), 1):
            eloc = f"{locator}{EMBEDDED_STEP}{n}]"
            self._record_key(eloc, e)
            self._record_embedded(eloc, e)

    # dispatch ------------------------------------------------------------

    def model(self, el: _El) -> None:
        t = el.attrs.get("type", "")
        m = _model(el)
        if t == "Chat":
            self.chat(el, m)
        elif t == "InstantMessage":
            if not self._repeat(t, m, el.locator):
                self.messages(t, RecordKind.CHATS, self.message_rows(None, el.locator, m))
        elif t in ("SMS", "MMS"):
            if not self._repeat(t, m, el.locator):
                self.messages(t, RecordKind.SMS, [self.sms_row(t, el.locator, m)])
        elif t == "Call":
            if not self._repeat(t, m, el.locator):
                self.call(el.locator, m)
        elif t == "Contact":
            self.contact(el.locator, m)
        self.settle_related()  # every holder in this record is mapped now
        self._maybe_write()

    def messages(self, table: str, kind: RecordKind, rows: list[_ModelRow]) -> None:
        # an embedded original is not one of the extraction's records: counted apart, in
        # embedded_messages_imported, so these totals stay the extraction's own
        n = sum(1 for r in rows if EMBEDDED_STEP not in r.locator)
        tc = self.tables[table]
        tc.rows_read += n
        tc.rows_imported += n
        w = self.w
        cov = self.cov
        plain: list[_ModelRow] = []

        def map_plain() -> None:
            if plain:
                starts = self._starts()
                _messages(w, kind, plain, self.tctx[table], None)
                self._held_twice(*starts, {})
                plain.clear()

        for r in rows:
            meta = self.msg_ident.get(r.locator)
            if meta is None or not _indexed(meta.ident, meta.kind):
                plain.append(r)
                continue
            map_plain()
            # A message that may be a copy is mapped and kept or dropped before the next row
            # is mapped: what it added (counters, accounts, an account it marked as the phone
            # owner's) is taken back before any later message reads it (CodeRabbit on #297).
            starts = self._starts()
            c0, u0 = Counter(cov.counters), Counter(cov.unmapped_direction_values)
            n_accounts = len(w.new_accounts)
            owners0 = set(w.owner_accounts)
            idents0 = set(w.owner_idents)
            w.names_journal = []
            w.deferred_journal = []
            self.row_flags = []  # what the shared mapper lists goes with a dropped copy too
            _messages(w, kind, [r], self.tctx[table], None)
            mapped, self.row_flags = self.row_flags, None
            names, w.names_journal = w.names_journal, None
            waiting, w.deferred_journal = w.deferred_journal, None
            read, flags = self.row_added.pop(r.locator, (Counter(), []))
            added = _Added(
                (cov.counters - c0) + read,
                cov.unmapped_direction_values - u0,
                [*flags, *mapped],
                w.new_accounts[n_accounts:],
                sorted(w.owner_accounts - owners0),
                names,
                sorted(w.owner_idents - idents0),
                waiting,
            )
            self._held_twice(*starts, {r.locator: added})
        map_plain()

    def _starts(self) -> tuple[int, int, int, int]:
        """Where the next message's rows start in the writer's lists."""
        w = self.w
        return len(w.messages), len(w.recipients), len(w.attachments), len(w.message_services)

    def _held_twice(self, m0: int, r0: int, a0: int, s0: int, added: dict[str, _Added]) -> None:
        """Drop each message just mapped that is a copy of one read earlier (_Copy), with its
        recipients and attachments, and take it back out of the counters and flag lists;
        flag each that may be one but says something else."""
        w = self.w
        recips: dict[str, set[str]] = {}
        for mid, aid in w.recipients[r0:]:
            recips.setdefault(mid, set()).add(aid)
        atts: dict[str, list[tuple[str, str | None, str | None]]] = {}
        for a in w.attachments[a0:]:
            mime, sha = w.att_meta.get(str(a[0]), (None, None))
            atts.setdefault(str(a[3]), []).append((str(a[4]), mime, sha))
        drop: set[str] = set()
        for t in w.messages[m0:]:
            mid, loc, tid, direction = str(t[0]), str(t[2]), str(t[3]), str(t[5])
            sig = w.copy_sig.pop(mid, None)
            others = w.copy_others.pop(mid, frozenset())
            meta = self.msg_ident.pop(loc, None)
            if meta is None or not _indexed(meta.ident, meta.kind):
                self.threads_kept.add(tid)  # an embedded original, or never a copy
                continue
            ident = meta.ident
            app = w.threads[tid][1]
            body = (t[9] or "") if isinstance(t[9], str) else ""
            sender = self._copy_party(t[4])
            me = _Copy(
                mid, loc, sender, direction, _utc(t[6]),
                hashlib.blake2b(body.encode(), digest_size=16).digest(),
                tuple(sorted(atts.get(mid, ()), key=repr)),
                frozenset(self._copy_party(a) for a in recips.get(mid, ())),
                meta.state.strip().lower() if meta.state is not None else None,
                meta.marked or loc in self.att_unrepresented,
                bool(ident and ident.startswith("content://")), tid,
                written=None if sig is None else (
                    self._copy_party(sig[0]) if sig[0] else None,
                    frozenset(self._copy_party(a) for a in sig[1]), *sig[2:]),
                others=others,
                service=meta.service,
            )  # fmt: skip
            self.att_unrepresented.discard(loc)
            keys = _copy_keys(app, tid, ident, meta.kind, me)
            hit, possible = self._find_copy(keys, me)
            if hit is not None:
                drop.add(mid)
                self._unmap(loc, meta, added.get(loc))
                self.held_twice[loc] = hit.locator
                self.threads_of_copies.setdefault(tid, loc)
                if hit.thread != tid:
                    # the message stays in the chat that held it first, not in this one
                    self.cov.counters["messages_held_twice_kept_in_another_chat"] += 1
                    self._flag(loc.split("[", 1)[0], "held_twice_kept_in_another_chat", loc)
                # a further copy with this one's id is a copy of the message kept
                for k in keys:
                    if k[0] == "id" and hit not in self.copy_index.setdefault(k, []):
                        self.copy_index[k].append(hit)
                continue
            self.threads_kept.add(tid)
            for table_, reason, loc_ in added[loc].flags if loc in added else ():
                _listed(self.tables[table_].flagged_locators, reason, loc_)
            if possible is not None:
                self._flag(loc.split("[", 1)[0], "may_be_held_twice", loc)
                self.cov.numbered_copy_records += [possible.mid, mid]
                self.cov.counters["messages_that_may_be_held_twice"] += 1
            for k in keys:
                self.copy_index.setdefault(k, []).append(me)
        if not drop:
            return
        w.messages[m0:] = [t for t in w.messages[m0:] if t[0] not in drop]
        w.recipients[r0:] = [r for r in w.recipients[r0:] if r[0] not in drop]
        w.message_services[s0:] = [s for s in w.message_services[s0:] if s[0] not in drop]
        kept = []
        for a in w.attachments[a0:]:
            if a[3] in drop:
                w.att_meta.pop(str(a[0]), None)
            else:
                kept.append(a)
        w.attachments[a0:] = kept
        for mid in drop:
            self.cov.no_side.pop(mid, None)
            self.cov.not_sent.pop(mid, None)
        # a dropped copy is never forwarded or carrying an embedded message (_Copy.marked), so
        # no forwarded list names one
        # an account first made for a dropped copy, which no message kept names, goes too
        dropped = [x for loc, x in added.items() if f"msg:{w.src}:{loc}" in drop]
        made = {a for x in dropped for a in x.accounts}
        used = {t[4] for t in w.messages[m0:]} | {r[1] for r in w.recipients[r0:]}
        gone = made - used
        # a dropped copy's waiting mark (row M2) never counts
        for key, marks in (d for x in dropped for d in x.deferred):
            w.owner_deferred[key].subtract(marks)
        # an account a dropped copy alone marked as the phone owner's is not the owner's; one
        # that is not stored at all is counted only as such, below (Claude review on #297). One
        # a kept message's waiting mark (row M2) names is given back once every record is read:
        # taken back here, but not counted
        waiting = {aid for c in w.owner_deferred.values() for (aid, _i), n in c.items() if n > 0}
        for aid in {a for x in dropped for a in x.owners} - gone:
            w.owner_accounts.discard(aid)
            # taken back below, so the next batch writes no mark (Claude review on #297); the
            # account stays in `dirty_accounts` for a name another record gave it
            if aid in w.accounts:
                loc_, app_, ident_, _dev, name_ = w.accounts[aid]
                w.accounts[aid] = (loc_, app_, ident_, None, name_)
            if aid not in waiting:
                self.cov.counters["owner_marks_only_on_messages_held_twice"] += 1
        # an identifier a dropped copy alone named as the owner's is not the owner's either
        for key in {k for x in dropped for k in x.owner_idents}:
            w.owner_idents.discard(key)
        # a display name only a dropped copy gave an account that stays is taken back, so it
        # never makes an account look as if it had several names (Claude review on #297)
        for aid, name in (n for x in dropped for n in x.names):
            names_ = w.account_names.get(aid)
            if names_ and name in names_:
                names_.remove(name)
        if gone:
            for aid in gone:
                w.accounts.pop(aid, None)
                w.account_names.pop(aid, None)
                w.owner_accounts.discard(aid)
            w.new_accounts[:] = [a for a in w.new_accounts if a not in gone]
            self.cov.counters["accounts_only_on_messages_held_twice"] += len(gone)

    def _unmap(self, loc: str, meta: _Ident, added: _Added | None) -> None:
        """Count a dropped copy as skipped, held twice, and take back what reading and mapping
        it added: its deleted state, the mapper's counters and any flag list naming it (a copy
        that is forwarded, carved or the like is never dropped, so those flags never name
        one)."""
        table = loc.split("[", 1)[0]
        tc = self.tables[table]
        tc.rows_imported -= 1
        tc.rows_skipped["held_twice"] += 1
        _listed(tc.skipped_locators, "held_twice", loc)
        for listed in tc.flagged_locators.values():
            if loc in listed:
                listed.remove(loc)
        for table_, reason, _loc in added.flags if added else ():
            counts = self.flag_counts[table_]
            counts[reason] -= 1
            if counts[reason] <= 0:
                del counts[reason]
        if meta.state is not None:
            self.deleted_states[meta.state] -= 1
            if self.deleted_states[meta.state] <= 0:
                del self.deleted_states[meta.state]
        cov = self.cov
        for have, minus in zip(
            (cov.counters, cov.unmapped_direction_values),
            (added.counters, added.unmapped) if added else (Counter(), Counter()),
            strict=True,
        ):
            for k, n in minus.items():
                have[k] -= n
                if have[k] <= 0:
                    del have[k]
        cov.counters["messages_held_twice_imported_once"] += 1

    def finish_held_twice(self) -> None:
        """Flag each thread whose every message was a copy dropped as held twice: the chat is
        still there, empty, and its messages are imported in the chat that held them first
        (the payload's held_twice names both locators)."""
        for tid, loc in self.threads_of_copies.items():
            if tid not in self.threads_kept:
                self.cov.counters["threads_holding_only_messages_held_twice"] += 1
                self._flag(loc.split("[", 1)[0], "thread_holds_only_messages_held_twice", loc)
        self.threads_of_copies.clear()

    def _copy_party(self, aid: object) -> str | None:
        """A party as the copy match compares it: its identifier (else name), or, with
        neither, the account itself, so two unnamed parties are never taken for one."""
        if not isinstance(aid, str) or aid not in self.w.accounts:
            return None
        acc = self.w.accounts[aid]
        return _party_key_for_copy(acc[2], acc[1]) or aid

    def _find_copy(
        self, keys: list[tuple[str, tuple[object, ...]]], me: _Copy
    ) -> tuple[_Copy | None, _Copy | None]:
        """(the earlier message this one copies, else None; one it may copy, else None). A
        message id names one message, so any number of copies match it; a store row and its
        Google Messages copy pair once, and only across the two."""
        possible: _Copy | None = None
        for k in _lookup_keys(keys):
            for c in self.copy_index.get(k, ()):
                if k[0] != "id" and (c.matched or c.mirror == me.mirror):
                    continue
                if c.same_as(me):
                    if k[0] != "id":
                        c.matched = me.matched = True
                    return c, None
                if possible is None and (k[0] != "text" or c.same_words(me)):
                    # the same id or store row saying something else, or the same words in
                    # another record state
                    # it does not use up the store row's one pairing: only a confirmed copy does
                    # (CodeRabbit on #297)
                    possible = c
        return None, possible

    # chats ---------------------------------------------------------------

    def chat(self, el: _El, chat: _Model) -> None:
        self._fields("Chat", "Chat", chat)
        if el.locator in self.holders:
            self.chat_context[el.locator] = _chat_context(chat)
        pending = el.pending or []
        if not pending:
            self.cov.counters["chats_without_messages"] += 1
        pending = [(loc, m) for loc, m in pending if not self._repeat("Chat", m, loc, chat)]
        for i in range(0, len(pending), BATCH):
            rows = [r for loc, m in pending[i : i + BATCH] for r in self.message_rows(chat, loc, m)]
            self.messages("Chat", RecordKind.CHATS, rows)
            self._maybe_write()

    def message_rows(self, chat: _Model | None, locator: str, m: _Model) -> list[_ModelRow]:
        """The message, then each message embedded in it (one level) as a row of its own in the
        same thread, at locator + "/Embedded[n]". An embedded message whose model id an earlier
        record already had is not imported twice."""
        rows = [self.message_row(chat, locator, m)]
        self._record_embedded(locator, m)  # their copies match them, imported here or not
        for n, e in enumerate(m.models("embeddedinstantmessage"), 1):
            eloc = f"{locator}{EMBEDDED_STEP}{n}]"
            mid = e.attrs.get("id")
            if mid and mid in self.model_ids:
                # the original is already a record of its own: not imported twice
                self.cov.counters["embedded_messages_already_imported"] += 1
                continue
            # never claims the id: a later standalone record with it still imports
            rows.append(self.message_row(chat, eloc, e, embedded_in=m))
        return rows

    def message_row(
        self, chat: _Model | None, locator: str, m: _Model, embedded_in: _Model | None = None
    ) -> _ModelRow:
        """One message row. `embedded_in` is the message carrying this one: the row then takes
        that message's app and, outside a chat, its parties as the thread's participants, so it
        lands in the same thread; never its sender or direction."""
        table = "Chat" if chat is not None else "InstantMessage"
        snap = self._begin_row(m) if embedded_in is None else None
        self._fields(table, "message", m)
        state = self._flags(table, m, locator, embedded_in)
        senders = [p for p, _r in _parties(m.models("from"))]
        to = [p for p, _r in _parties(m.models("to"))]
        for p, role in _parties(m.models("parties")):
            if role == "from":
                senders.append(p)
            elif role in ("to", "cc", "bcc"):
                to.append(p)
        senders = identified_first(senders)
        participants = [p for p, _r in _parties(chat.models("participants"))] if chat else []
        if embedded_in is not None and chat is None:
            participants = [p for p, _r in _parties(embedded_in.models("from", "to", "parties"))]
        holders = [x for x in (m, embedded_in, chat) if x is not None]
        app = next((x.text("source") for x in holders if x.text("source")), None)
        if app is None:
            self._app_not_stated(table, locator, holders)
        own = ("from", "to", "parties")
        owner = _sender_owner(m, chat, senders, app or "unknown", *own)
        values: dict[str, Cell] = {
            "app": app,
            "chat_id": chat.text(*CHAT_ID_FIELDS) if chat else None,
            # read only for a chat with no id and no members: its messages are one thread
            "chat_record": locator.split("/", 1)[0] if chat is not None else None,
            "sender_owner": owner,
            "owner_named": "yes" if _owner_named(m, chat, *own) else None,
            "chat_name": chat.text(*CHAT_NAME_FIELDS) if chat else None,
            "participants": "\n".join(_party_text(p) for p in participants) or None,
            **_numbered("body", m.raws(*BODY_FIELDS)),
            # an embedded copy takes no time: the original's time is not when this phone held
            # it, and it must not sit on the timeline as if sent then; and never a stated
            # direction: the shared mapper decides
            **({} if embedded_in is not None else self._time(table, m, locator, TS_FIELDS)),
            **_numbered("direction", [] if embedded_in is not None else m.every("direction")),
            **_numbered("folder", m.every("folder")),
            **_numbered("status", m.every("status")),
            "sides_twice": _party_twice(
                m.models(*own) + (chat.models("participants") if chat else []), app or "unknown"
            ),
            "written_twice": _other_twice("message", m, chat),
            "deleted": state,
            **_numbered("service", m.every(*_SERVICE_NAMES)),
        }
        parties = {"from": senders, "to": to, "participants": participants}
        if embedded_in is None:
            self._record_key(locator, m)
            self._note_ident(locator, m)
        row = _row(locator, values, parties, self.attachments(table, locator, m),
                   _to_written(m, "parties"))  # fmt: skip
        row.repeated = _sides_repeated(m)
        self._flag_sides(table, row)
        self._end_row(locator, snap)
        return row

    def _flag_sides(self, table: str, row: _ModelRow) -> None:
        """List a message the mapper stores with no side and direction unknown because its
        statements disagree (message_sides_disagree), under the reason; through _flag, so a
        copy dropped as held twice is taken back out of the count."""
        # the app the shared mapper reads the record under (a top-level SMS or MMS: SMS)
        app = row.text("app") or ("SMS" if TABLE_KIND.get(table) is RecordKind.SMS else "unknown")
        why = message_sides_disagree(row, app, _slug(app) in self.w.account_apps)
        if why is not None:
            self._flag(table, why, row.locator)  # rows M7 and M8: listed once settled

    def _app_not_stated(self, table: str, locator: str, holders: list[_Model]) -> None:
        """A record that names no app but gives a service id (ServiceIdentifier, such as
        net.whatsapp.WhatsApp): imported under app unknown, and counted so it never reads
        silently as no app (overseer's ruling, 2026-12-16). The id is not mapped to an app."""
        if any(x.text("serviceidentifier") for x in holders):
            self.cov.counters["records_app_given_only_as_service_id"] += 1
            self._flag(table, "app_given_only_as_service_id", locator)

    def _begin_row(self, m: _Model) -> Counter[str] | None:
        """For a message that may be a copy (_indexed): the counters before its row is read,
        and from now its flags, so a dropped copy is taken back out of both (_unmap)."""
        if not _indexed(m.text("identifier"), _kind(m)):
            return None
        self.row_flags = []
        return Counter(self.cov.counters)

    def _end_row(self, locator: str, snap: Counter[str] | None) -> None:
        if snap is not None:
            self.row_added[locator] = (self.cov.counters - snap, self.row_flags or [])
            self.row_flags = None

    def _note_ident(self, locator: str, m: _Model) -> None:
        """What the copy match (_held_twice) needs that the mapped row does not keep."""
        kind = _kind(m)
        marked = (
            locator in self.differs
            or _forwarded(m)
            or bool(m.models("embeddedinstantmessage"))
            or any(_recovery(m.attrs, m.text("carved", "iscarved")))
            # writes something twice with two values: the kept row might not show it
            or bool(_said_twice(m))
        )
        self.msg_ident[locator] = _Ident(
            m.text("identifier"), kind, _deleted_state(m), marked, _service_said(m)
        )

    def sms_row(self, table: str, locator: str, m: _Model) -> _ModelRow:
        snap = self._begin_row(m)
        self._fields(table, "message", m)
        state = self._flags(table, m, locator)
        senders = [p for p, _r in _parties(m.models("from"))]
        to = [p for p, _r in _parties(m.models("to"))]
        counterpart: list[Party] = []
        for p, role in _parties(m.models("parties", "participants")):
            if role == "from":
                senders.append(p)
            elif role in ("to", "cc", "bcc"):
                to.append(p)
            else:
                counterpart.append(p)
        senders = identified_first(senders)
        # no _app_not_stated here: a top-level SMS or MMS naming no app is stored under SMS
        own = ("from", "to", "parties", "participants")
        owner = _sender_owner(m, None, senders, m.text("source") or "SMS", *own)
        values: dict[str, Cell] = {
            "app": m.text("source"),
            "sender_owner": owner,
            "owner_named": "yes" if _owner_named(m, None, *own) else None,
            **_numbered("body", m.raws(*BODY_FIELDS)),
            **self._time(table, m, locator, TS_FIELDS),
            **_numbered("direction", m.every("direction")),
            **_numbered("folder", m.every("folder")),
            **_numbered("status", m.every("status")),
            "sides_twice": _party_twice(m.models(*own), m.text("source") or "SMS"),
            "written_twice": _other_twice("message", m),
            "deleted": state,
            **_numbered("service", m.every(*_SERVICE_NAMES)),
        }
        parties = {"from": senders, "to": to, "parties": counterpart}
        self._record_key(locator, m)
        self._note_ident(locator, m)
        self._record_embedded(locator, m)  # their copies match them, as in message_rows
        row = _row(locator, values, parties, self.attachments(table, locator, m),
                   _to_written(m, "parties", "participants"))  # fmt: skip
        row.repeated = _sides_repeated(m)
        self._flag_sides(table, row)
        self._end_row(locator, snap)
        return row

    def attachments(self, table: str, locator: str, m: _Model) -> list[str]:
        """File names for the shared mapper, in order; the MIME type and SHA-256 of each go to
        the writer under the attachment id the mapper will give it."""
        names: list[str] = []
        for a in m.models("attachments", "attachment"):
            for n in a.field_names:
                if n.lower() not in _ATT_KNOWN and a.filled(n.lower()):
                    self._not_read(table, f"{n} (of an attachment)")
            if a.text(*_ATT_WORDS):
                self._flag(table, "attachment_transcript_not_stored", locator)
            fid = a.attrs.get("file_id", "")
            path = a.text(*ATT_PATH_FIELDS)
            if path is None and fid in self.tagged_conflicts:
                # the package names two files for this id: link neither, never guess
                self.cov.counters["attachments_with_ambiguous_file_id"] += 1
                self._flag(table, "attachment_file_ambiguous", locator)
            elif path is None:
                path = self.tagged_paths.get(fid)
            info = self.pkg.lookup(path) if path else None
            name = a.text(*ATT_NAME_FIELDS) or (
                PurePosixPath(_norm_member(path)).name if path else None
            )
            if not name:
                self.cov.counters["attachments_without_name_or_file"] += 1
                self._flag(table, "attachment_without_name", locator)
                meta = self.msg_ident.get(locator)
                if meta is not None and _indexed(meta.ident, meta.kind):
                    self.att_unrepresented.add(locator)
                continue
            name = " ".join(name.splitlines()).strip()
            sha = None
            if info is not None:
                sha = self.pkg.sha256(info)
                self.cov.counters[
                    "attachment_files_hashed" if sha else "attachment_files_encrypted_not_hashed"
                ] += 1
                stated = a.text(*ATT_HASH_FIELDS)
                if sha and stated and re.fullmatch(r"[0-9A-Fa-f]{64}", stated):
                    if stated.lower() != sha:
                        self.cov.counters["attachment_hash_differs_from_package"] += 1
                        self._flag(table, "attachment_hash_differs", locator)
            elif path:
                self.cov.counters["attachment_files_not_in_package"] += 1
                self._flag(table, "attachment_file_not_in_package", locator)
            else:
                self.cov.counters["attachments_without_file_reference"] += 1
            names.append(name)
            self.w.att_meta[f"att:{self.w.src}:{locator}:{len(names)}"] = (
                a.text(*ATT_MIME_FIELDS),
                sha,
            )
        return names

    # calls, contacts, accounts -------------------------------------------

    def call(self, locator: str, m: _Model) -> None:
        table = "Call"
        self._fields(table, "Call", m)
        state = self._flags(table, m, locator)
        tc = self.tables[table]
        # one not read stays unread, so it never passes for the same length as another
        lengths: list[Cell] = [
            f"not read: {v}" if (d := _duration(v)) is None else d for v in m.every("duration")
        ]
        if lengths and all(isinstance(v, str) for v in lengths):
            self.cov.counters["call_durations_unread"] += 1
            self._flag(table, "duration_unread", locator)

        def side(name: str) -> list[Party]:
            """Its parties, those of any but the field the call is read by marked `further`."""
            return [
                replace(p, further=not m.read_first(name, x))
                for x in m.side(name)
                if (p := _party(x)) is not None
            ]

        video = m.every("videocall")
        if m.text("source") is None:
            self._app_not_stated(table, locator, [m])
            if m.text("serviceidentifier"):
                # an app's call whose app is not named, like an 'Unspecified App Call', where
                # VideoCall False is written on every one and says nothing (_NO_APP_NAMED)
                video = [v for v in video if v.lower() not in ("false", "no")]
        values: dict[str, Cell] = {
            "app": m.text("source"),
            **self._time(table, m, locator, CALL_TS_FIELDS),
            **_numbered("duration", lengths),
            "direction": m.text("direction"),
            "type": m.text("type"),
            **_numbered("status", m.every("status")),
            "deleted": state,
            **_numbered("kind", m.every("direction", "type")),  # every Status is above
            **_numbered("video_call", video),
            "sides_twice": _party_twice(
                m.models("from", "to", "parties"), calls_app(m.text("source"))
            ),
            "written_twice": _other_twice("Call", m),
        }
        parties = {
            "from": side("from"),
            "to": side("to"),
            "parties": side("parties"),
        }
        tc.rows_read += 1
        tc.rows_imported += 1
        self._record_key(locator, m)
        row = _row(locator, values, parties)
        row.further = any(
            len({x.place for x in m.models(f)}) > 1 for f in ("from", "to", "parties")
        )
        row.repeated = _sides_repeated(m)
        row.leading = sum(not p.further for p in parties["parties"])
        _calls(self.w, [row], self.tctx["Call"], None)

    def contact(self, locator: str, m: _Model) -> None:
        self._fields("Contact", "Contact", m)
        self._flags("Contact", m, locator)
        tc = self.tables["Contact"]
        tc.rows_read += 1
        tc.rows_imported += 1
        self._record_key(locator, m)
        self._count_pictures(m)
        idents = _entries(m)
        if not idents:
            idents = [""]
            self.cov.counters["contacts_without_identifier"] += 1
        for n, ident in enumerate(idents, start=1):
            self.w.contacts.append(
                (f"contact:{self.w.src}:{locator}#{n}", self.w.src, locator, self.w.dev,
                 m.text("name"), ident)
            )  # fmt: skip

    def user_account(self, el: _El) -> None:
        m = _model(el)
        self._fields("UserAccount", "UserAccount", m)
        tc = self.tables["UserAccount"]
        tc.rows_read += 1
        self._count_pictures(m)
        self._record_key(el.locator, m)  # a copy of one skipped here is no new record
        ident = m.text("username") or _account_identifier(m)
        if not ident:
            tc.rows_skipped["account_without_identifier"] += 1
            _listed(tc.skipped_locators, "account_without_identifier", el.locator)
            return
        tc.rows_imported += 1
        app = m.text("source") or "unknown"
        aid = self.w.account(app, Party(ident, m.text("name"), True, None), el.locator, "")
        self.w.owner_idents.add((_slug(app), ident))
        self.w.account_apps.add(_slug(app))
        self.w.mark_owner(aid)


def _add_tagged(paths: dict[str, str], conflicts: set[str], fid: str, path: str) -> None:
    """Record a taggedFiles id's Local Path; an id given two different paths links to neither."""
    if fid in conflicts:
        return
    if fid in paths and paths[fid] != path:
        del paths[fid]
        conflicts.add(fid)
    else:
        paths.setdefault(fid, path)


_FORWARD_DATA = "forwardedmessagedata"


def _forwarded(m: _Model) -> bool:
    """The package marks the message forwarded: a Forwarded label in its Label or Labels, or on a
    model in its MessageExtraData (MessageLabel, QuotedMessageData), as seen in public samples, or
    a ForwardedMessageData model there, which older Physical Analyzer versions write for a
    forwarded message, with no label (IPED's reader takes its presence as the mark)."""
    if any(x.type.lower() == _FORWARD_DATA for x in m.models("messageextradata")):
        return True
    labels = [*m.every("label"), *m.multi_values.get("labels", [])]
    labels += [x.text("label") or "" for x in m.models("messageextradata")]
    labels += [v for x in m.models("messageextradata") for v in x.multi_values.get("labels", [])]
    return any(is_forwarded_label(v) for v in labels)


EMBEDDED_STEP = forwarded.COPY_STEP  # locator step of a message embedded in another


def _said_twice(m: _Model) -> list[tuple[str, tuple[str, ...]]]:
    """Every field the record, or a party of it, writes again with another value, with its values
    after the first; a text or a time in two fields of its own (Body and Content) and a second
    sender included. One that only repeats the first, or is blank, says nothing more."""
    parties = m.models("from", "to", "parties", "participants")
    said = [
        (k, tuple(v[1:])) for x in (m, *parties) for k in x.more if len(v := _apart(x.raws(k))) > 1
    ]
    for names in (BODY_FIELDS, TS_FIELDS):
        if len(again := _apart(m.raws(*names))) > 1:
            said.append((names[0], tuple(again[1:])))
    froms = [p for p, _r in _parties(m.models("from"))]
    froms += [p for p, role in _parties(m.models("parties")) if role == "from"]
    said += [
        ("from", (p.identifier or "", p.name or "", str(p.owner)))
        for p in froms[1:]
        if p.identifier != froms[0].identifier
        or p.name not in (None, froms[0].name)
        # a mark the first does not carry
        or (p.owner, p.not_owner) not in ((False, False), (froms[0].owner, froms[0].not_owner))
    ]
    return sorted(said)


def _apart(values: list[str]) -> list[str]:
    """These values as written, one of each: two that differ only in the spaces at their ends are
    one."""
    one: dict[str, str] = {}
    for v in values:
        one.setdefault(v.strip(), v)
    return list(one.values())


def _content_key(m: _Model) -> bytes:
    """What a record says, as one hash: a copy under RelatedModels with the same key says the
    same thing. Every field the record's mapper reads is in it, as written: messages: app,
    text, time, direction, folder and status, service, parties (with their side and IsPhoneOwner;
    those with no sender or recipient role in order), deleted state, attachments (how many,
    their names and MIME types), whether it is marked forwarded, and any message embedded in it;
    calls: app, time, duration, direction, type, status and VideoCall, parties (each side in
    order) and deleted state; contacts: name and entries; accounts: app, identifier and name.
    Messages, calls and contacts also carry their recovery marks (carved, decoding confidence not
    High), which the importer flags for review."""
    if m.type == "Call":
        # each party with its side, in the order written: the mapper takes the first party
        # on each side, so a copy that swaps caller and callee, or reorders one side, differs
        parties = (
            [_party_key(p) for p, _r in _parties(m.models("from"))],
            [_party_key(p) for p, _r in _parties(m.models("to"))],
            [(r, _party_key(p)) for p, r in _parties(m.models("parties"))],
        )
        key: tuple[object, ...] = (
            m.type,
            m.raw("source"),
            _apart(m.raws(*CALL_TS_FIELDS)),
            m.raw("duration"),
            # every field the call mapper reads a direction from (stated_call_direction)
            # or a kind from (stated_call_kind)
            (m.raw("direction"), m.raw("type"), m.raw("status"), m.raw("videocall")),
            m.every(*_CALL_KIND_NAMES, "videocall"),  # one written twice included
            parties,
            _unnamed_marks(m),
            _deleted_state(m),
            _recovery(m.attrs, m.text("carved", "iscarved")),
        )
    elif m.type == "Contact":
        recovery = _recovery(m.attrs, m.text("carved", "iscarved"))
        key = (m.type, m.raw("name"), _entries(m), _deleted_state(m), recovery)
    elif m.type == "UserAccount":
        key = (
            m.type,
            m.raw("source"),
            m.text("username") or _account_identifier(m),
            m.raw("name"),
        )
    else:
        listed = list(_parties(m.models("parties", "participants")))
        senders = [_party_key(p) for p, _r in _parties(m.models("from"))]
        senders += [_party_key(p) for p, r in listed if r == "from"]
        to = [_party_key(p) for p, _r in _parties(m.models("to"))]
        to += [_party_key(p) for p, r in listed if r in ("to", "cc", "bcc")]
        to.sort(key=repr)
        # a party with no sender or recipient role: an SMS's counterpart, say, in the order
        # written (the mapper takes the first one that is not the phone's owner)
        others = [(r, _party_key(p)) for p, r in listed if r not in ("from", "to", "cc", "bcc")]
        # attachments by name and MIME type as written: a copy decoded from another source
        # points at its own file (another path or file id), so the reference is not compared
        attachments = sorted(
            ((a.raw(*ATT_NAME_FIELDS) or "", a.raw(*ATT_MIME_FIELDS))
             for a in m.models("attachments", "attachment")),
            key=repr,
        )  # fmt: skip
        key = (
            m.type,  # SMS and chat messages map differently
            m.raw("source"),
            _apart(m.raws(*BODY_FIELDS)),  # the mapper reads every one of these
            _apart(m.raws(*TS_FIELDS)),
            # every field the message mapper reads a direction from (stated_message_direction)
            (m.raw("direction"), m.raw("folder"), m.raw("status")),
            _service_said(m),
            senders,
            to,
            others,
            _unnamed_marks(m),
            _deleted_state(m),
            attachments,
            _forwarded(m),  # the record is marked forwarded from this
            # a message embedded in it is imported as a row of its own
            [_content_key(e) for e in m.models("embeddedinstantmessage")],
            _recovery(m.attrs, m.text("carved", "iscarved")),
        )
    key = (*key, _said_twice(m))  # what it writes twice, whatever the field
    return hashlib.blake2b(repr(key).encode("utf-8", "surrogatepass"), digest_size=16).digest()


class _Said(NamedTuple):
    """What a message or call says, to compare two under one model id (_repeat)."""

    fields: tuple[object, ...]  # each empty where the record leaves it out
    to: frozenset[str]
    members: frozenset[str]  # of the chat holding it


def _said(m: _Model, chat: _Model | None) -> _Said:
    sides = [(f, p) for f in ("from", "to") for p, _r in _parties(m.models(f))]
    sides += [("to" if r in ("cc", "bcc") else r, p)
              for p, r in _parties(m.models("parties", "participants"))]  # fmt: skip

    def who(parties: Iterator[Party]) -> frozenset[str]:
        return frozenset((p.identifier or p.name or "").strip() for p in parties)

    fields = (
        "a call" if m.type == "Call" else "a message",
        m.text("source") or (chat.text("source") if chat else None),
        _apart(m.every(*BODY_FIELDS)),
        _apart(m.every(*(CALL_TS_FIELDS if m.type == "Call" else TS_FIELDS))),
        *(m.every(n) for n in ("duration", "direction", "folder", "status", "type", "videocall")),
        _service_said(m),
        *(who(p for r, p in sides if r == role) for role in ("from", "")),
        frozenset((r, p.owner) for r, p in sides if p.owner or p.not_owner),
        _deleted_state(m),
        sorted((a.raw(*ATT_NAME_FIELDS) or "", a.raw(*ATT_MIME_FIELDS) or "")
               for a in m.models("attachments", "attachment")),
        _forwarded(m),
        [_content_key(e) for e in m.models("embeddedinstantmessage")],
        any(_recovery(m.attrs, m.text("carved", "iscarved"))),
        _said_twice(m),
    )  # fmt: skip
    members = who(p for p, _r in _parties(chat.models("participants"))) if chat else frozenset()
    return _Said(fields, who(p for r, p in sides if r == "to"), members)


def _adds(first: _Said, second: _Said) -> bool:
    """Whether the second says anything the first does not: a field it leaves out says nothing,
    and a chat's message that names no receiver went to the chat's members."""
    pairs = zip(first.fields, second.fields, strict=True)
    return (
        any(b and not (b <= a if isinstance(b, frozenset) else a == b) for a, b in pairs)
        or not second.to <= (first.to or first.members)
        or bool(second.members and second.members != first.members)
    )


def _recovery(attrs: dict[str, str], carved_field: str | None) -> tuple[bool, bool]:
    """Whether a record was recovered by carving, and whether its decoding confidence is stated
    and not High: the reliability marks the importer flags for review."""
    carved = any(
        k.lower() in ("carved", "iscarved") and v.strip().lower() in _TRUE | {"carved"}
        for k, v in attrs.items()
    ) or (carved_field or "").lower() in _TRUE | {"carved"}
    conf = attrs.get("decoding_confidence")
    return carved, conf is not None and conf.strip().lower() != "high"


def _chat_copy_messages(loc: str, chat: _El) -> Iterator[tuple[bytes, str, _El]]:
    """The messages of a copied chat, in order: content key, locator, element."""
    seen: dict[str, int] = {}  # per field name, across the chat's fields, as the reader counts
    for f in (c for c in chat.children if c.tag == "multiModelField"):
        fname = f.attrs.get("name", "")
        msgs = [
            x for x in f.children if x.tag == "model"
            and (fname.lower() == "messages" or x.attrs.get("type") in MESSAGE_TYPES)
        ]  # fmt: skip
        for x in msgs:
            seen[fname] = seen.get(fname, 0) + 1
            key = x.key if x.key is not None else _content_key(_model(x))
            yield key, f"{loc}/{fname}[{seen[fname]}]", x


def _chat_context(chat: _Model) -> bytes:
    """What a chat says around its messages, as written: the message mapper reads its app,
    id, name and participants."""
    parts = [_party_key(p) for p, _r in _parties(chat.models("participants"))]
    # a member of only the owner's mark names the owner for its messages (row M12)
    unnamed = [x for x in _unnamed_marks(chat) if x[0] == "participants"]
    ctx = (chat.raw("source"), chat.raw(*CHAT_ID_FIELDS), chat.raw(*CHAT_NAME_FIELDS), parts,
           unnamed, _said_twice(chat))  # fmt: skip
    return repr(ctx).encode("utf-8", "surrogatepass")


def _in_chat(ctx: bytes, key: bytes) -> bytes:
    """A chat message's key with its chat's context: a copied chat's messages match the holder
    chat's only when the two chats also say the same around them."""
    return hashlib.blake2b(ctx + key, digest_size=16).digest()


def _is_embedded_field(el: _El) -> bool:
    return el.tag != "model" and el.attrs.get("name", "").lower() == "embeddedinstantmessage"


def _deleted_state(m: _Model) -> str | None:
    """The record's deleted state as written: an attribute, else a field."""
    state = m.attrs.get("deleted_state") or m.attrs.get("deleted")
    return state if state is not None else m.text("deleted_state", "deletedstate", "recordstatus")


def _sole_sender(m: _Model) -> str | None:
    """The message's sender as written, when it names exactly one; never guessed."""
    authors = {_party_text(p) for p, _r in _parties(m.models("from"))}
    authors.discard("")
    return authors.pop() if len(authors) == 1 else None


def _original_author(m: _Model) -> str | None:
    """The sender of the forwarded original, when the package embeds it and names exactly one
    (as written); never guessed. An embedded message that is itself forwarded names only an
    intermediate forwarder, so then no author is recorded."""
    embedded = m.models("embeddedinstantmessage")
    if any(_forwarded(e) for e in embedded):
        return None
    authors = {_party_text(p) for e in embedded for p, _r in _parties(e.models("from"))}
    # or on the mark itself
    marks = [x for x in m.models("messageextradata") if x.type.lower() == _FORWARD_DATA]
    authors |= {_party_text(p) for x in marks for p, _r in _parties(x.models("originalsender"))}
    authors.discard("")
    return authors.pop() if len(authors) == 1 else None


def _is_picture(m: _Model) -> bool:
    """A picture entry (ProfilePicture, ContactPhoto): its value is an image link, never an
    identifier of the person or account."""
    return bool(PICTURE_TYPE_RE.search(m.type))


def _account_identifier(m: _Model) -> str | None:
    """A UserAccount without a Username: its first UserID entry, else its first other
    identifier entry."""
    user_ids = [e for e in m.models("entries") if _key(e.type) == "userid"]
    for e in user_ids:
        v = e.text("value", "identifier", "number", "address")
        if v:
            return v
    return next(iter(_entries(m)), None)


def _entries(m: _Model) -> list[str]:
    """Identifiers in a contact's or account's Entries (phone numbers, emails, user ids), as
    written, first seen first. Picture entries are not identifiers and are skipped."""
    out: list[str] = []
    for e in m.models("entries"):
        if _is_picture(e):
            continue
        v = e.text("value", "identifier", "number", "address")
        if v and v not in out:
            out.append(v)
    return out


def _party_key(p: Party) -> tuple[str | None, str | None, bool]:
    """A party in a content key: identifier and name kept apart, as written, and whether it
    says it is the phone's owner (the mapper reads direction and accounts from that)."""
    return (p.identifier, p.name, p.owner, p.not_owner)


def _unnamed_marks(m: _Model) -> list[tuple[str, str | None, str | None]]:
    """The IsPhoneOwner of each party that names no one, with its holder and role: a From or
    To of only the owner's mark changes what the sides table stores (Claude review on #325)."""
    return [
        (holder, x.raw("role"), x.raw("isphoneowner"))
        for holder in ("from", "to", "parties", "participants")
        for x in m.models(holder)
        if x.text("identifier") is None and x.text("name") is None
    ]


def _party_text(p: Party) -> str:
    return " ".join(x for x in (p.identifier, p.name) if x)


def _table_dict(tc: TableCoverage, rd: _RecordMapper) -> dict[str, object]:
    d = tc.as_dict()
    d["unknown_columns"] = rd.unknown_fields.get(tc.name, [])
    d["record_type"] = tc.name
    d["flag_counts"] = dict(rd.flag_counts.get(tc.name, {}))
    return d


# ---------------------------------------------------------------- metadata


def _meta(items: list[tuple[str, str, str, str]]) -> dict[str, tuple[str, str]]:
    """key -> (value, locator) for the metadata Mabillon reads, first alias present wins."""
    by_name: dict[str, tuple[str, str]] = {}
    for _section, name, value, loc in items:
        k = _key(name)
        if k not in by_name and value.strip():
            by_name[k] = (value.strip(), loc)
    out: dict[str, tuple[str, str]] = {}
    for key, aliases in META_KEYS.items():
        for a in aliases:
            if a in by_name:
                out[key] = by_name[a]
                break
    return out


def _zones_stated(items: list[tuple[str, str, str, str]]) -> list[str]:
    """The different time zones the file states for the phone, each as written: a report of two
    extractions states one for each, and two that differ leave the phone with no one zone (find
    I18 of 2026-12-30: the second was dropped unsaid). Read under the one name `_meta` reads."""
    values: dict[str, list[str]] = {}
    for _section, name, value, _loc in items:
        if value.strip():
            values.setdefault(_key(name), []).append(value.strip())
    first = next((a for a in META_KEYS["device_time_zone"] if a in values), None)
    return stated_zones(values[first]) if first is not None else []


def _device_label(meta: dict[str, tuple[str, str]], devices: list[str]) -> str | None:
    model = meta["device"][0] if "device" in meta else (devices[0] if devices else None)
    make = meta.get("manufacturer", (None, ""))[0]
    if model and make and not norm(model).startswith(norm(make)):
        return f"{make} {model}"
    return model


def _extraction_type(raw: str | None) -> ExtractionType:
    t = _key(raw or "")
    if "physical" in t:
        return ExtractionType.PHYSICAL
    if "filesystem" in t:
        return ExtractionType.FILE_SYSTEM
    if "logical" in t:
        return ExtractionType.LOGICAL
    return ExtractionType.UNKNOWN


def _extraction(e: dict[str, str]) -> dict[str, str | None]:
    return {
        k: e.get(a)
        for k, a in (
            ("id", "id"),
            ("name", "name"),
            ("type", "type"),
            ("device_name", "deviceName"),
            ("partial", "IsPartialData"),
        )
    }


def _source_id(path: Path, sha: str) -> str:
    """The file stem when it is a plain token, else `src_<sha12>` (as the report importers)."""
    if re.fullmatch(r"[A-Za-z0-9_\-]{1,64}", path.stem):
        return path.stem
    return f"src_{sha[:12]}"


def _iso(dt: datetime | None) -> str | None:
    return dt.astimezone(UTC).isoformat().replace("+00:00", "Z") if dt else None
