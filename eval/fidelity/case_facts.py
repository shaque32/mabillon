"""What the case holds, and how each record must read in every form a page prints it.

Part of the citation tracer (trace_citations.py); imports nothing from core/ or ui/ on purpose.
The case database is read with sqlite3 only. Each record is one `Fact`: its place, time, app,
direction, parties, words and conversation as stored (the tracer's `fields` compares those with
the original files). The functions below give the whole line a page must print for it, so a line
is compared as a whole: a time, a side, a party or a place that belongs to another record makes
a line no record has.
"""

from __future__ import annotations

import json
import re
import sqlite3
import unicodedata
from bisect import bisect_left
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from eval.fidelity.import_lines import (
    lengths_written,
    more_receivers,
    no_side,
    not_sent,
    several_on_a_side,
    two_lengths,
)
from eval.fidelity.page_tree import fold
from eval.fidelity.usable import Usable

MONTHS = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()
LONG_MONTHS = (
    "January February March April May June July August September October November December"
).split()
CALLS = "Calls"
UNTITLED = "(untitled)"


@dataclass(eq=False)
class Fact:
    id: str
    kind: str  # message, call, contact, attachment
    source: str
    locator: str
    utc: datetime | None  # None too for a date that cannot be the record's own (usable.py)
    ts_utc: str | None  # the same, in the stored form
    raw: str | None
    words: str  # a message's text, or the record line of a call, a contact or an attachment
    app: str = ""
    direction: str = ""
    sender: str | None = None  # the sending account's id
    ident: str = ""
    sender_app: str = ""
    own: bool = False  # the sender is an account of the phone itself
    name: str = ""  # the sending account's display name
    shown_as: str = ""  # the sender as the message's own row prints it, when the case keeps that
    receiver: str = ""
    seconds: int | None = None
    two_lengths: bool = False  # the import lists its record as writing two
    to: list[str] = field(default_factory=list)  # recipients: "app identifier"
    thread: str | None = None
    title: str = ""
    side: tuple[str, str, str | None] | None = None  # ("service", stored, as the source wrote it)
    carrier: str | None = None  # an attachment's message
    stored: datetime | None = None  # its stored time, whether or not it can be its own
    phone: str | None = None  # the device whose clock its time is read on

    @property
    def seconds_note(self) -> str:
        """What stands beside a printed time that is a bare count of seconds giving this time."""
        if self.raw is None or self.stored is None:
            return ""
        if not re.fullmatch(r"\s*-?\d{1,12}(\.\d+)?\s*", self.raw):
            return ""
        near = abs(float(self.raw) - self.stored.timestamp()) < 1
        return " (UTC epoch seconds)" if near else ""


@dataclass
class Phone:
    id: str
    source: str
    label: str
    os: str
    model: str
    names: list[str]


@dataclass
class Source:
    id: str
    file: str
    kind: str
    fidelity: str
    extraction: str
    sha: str
    tool: str
    version: str


def utc(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        t = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return t.astimezone(UTC) if t.utcoffset() is not None else None


def length_words(s: int) -> str:
    """A call's length in reading words: "2 min 3 s"."""
    h, m, x = s // 3600, s % 3600 // 60, s % 60
    out = ([f"{h} h"] if h else []) + ([f"{m} min"] if m else [])
    return " ".join(out + ([f"{x} s"] if x or not out else []))


BY_NAME = " (shown by name only)"
_NUMBER = re.compile(r"\+?[\d\s().-]+")
_ADDRESS = re.compile(r"[^\s@]+@[^\s@]+\.[^\s@]+")


def by_name_only(aid: str, ident: str, shown: str | None) -> bool:
    """The import gave the account a name for its id, as its file writes no identifier: a name
    that is all a phone number or an address is an identifier, whichever column holds it."""
    x = ident.strip()
    number = _NUMBER.fullmatch(x) and len(re.sub(r"\D", "", x)) >= 7
    return (
        ":name:" in aid
        and aid.endswith(ident)
        and unicodedata.normalize("NFC", (shown or "").strip()) == unicodedata.normalize("NFC", x)
        and not number
        and _ADDRESS.fullmatch(x) is None
    )


_JID = re.compile(r"(\d{8,15})@s\.whatsapp\.net")
# the apps on which bare digits are a phone number: a phone's own, and its call log
_NUMBERS_ON = frozenset("sms mms phone call calls imessage rcs unknown".split())


def _telephone(ident: str) -> str | None:
    """A phone number's digits with the country code, however it is written: a WhatsApp id is one,
    and ten digits alone are a North American number."""
    x = unicodedata.normalize("NFC", ident.strip())
    if m := _JID.fullmatch(x):
        return m[1]
    d = re.sub(r"\D", "", x)
    if re.search(r"[A-Za-z@]", x) or not 8 <= len(d) <= 15:
        return None
    return f"1{d}" if len(d) == 10 and not x.startswith("+") else d


def ways(ident: str) -> set[str]:
    """What an identifier is looked up by: its number's digits, and its own letters."""
    x = unicodedata.normalize("NFC", ident.strip()).casefold()
    return {_telephone(ident) or x, x}


def entry_for(entry: str, app: str, ident: str) -> str | None:
    """What a contact list's entry is to an account: its "number", however either is written;
    its "id", letter for letter, where the list does not say for which app; or neither. Bare
    digits on an app other than the phone's own are a user id and never a number."""
    x, y = (unicodedata.normalize("NFC", z.strip()) for z in (entry, ident))
    number = _telephone(x)
    if number is None or x.isdigit():
        if (x.casefold(), y.casefold()) == (x, y) or "@" in x:
            same = x.casefold() == y.casefold()
        else:
            same = x == y
        if same:
            return "number" if app.strip().lower() in _NUMBERS_ON - {"unknown"} else "id"
    if number is None or (y.isdigit() and app.strip().lower() not in _NUMBERS_ON):
        return None
    return "number" if _telephone(y) == number else None


class Facts:
    def __init__(self, case_db: Path, zones: dict[str, str]) -> None:
        c = sqlite3.connect(f"file:{case_db}?mode=ro", uri=True)
        self.db, self.path = c, case_db
        self.case = case_db.stem
        self.zone_names = dict(zones)
        self.zones = {k: ZoneInfo(v) for k, v in zones.items()}
        self.held = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        self.sources = {
            r[0]: Source(r[0], r[1], r[2], r[3], r[4], r[5] or "", r[6] or "", r[7] or "")
            for r in c.execute(
                "SELECT id, file_name, kind, fidelity, extraction_type, sha256, tool_name,"
                " tool_version FROM sources"
            )
        }
        given: dict[str, list[str]] = {}
        for (p,) in c.execute(
            "SELECT payload_json FROM audit_log WHERE action = 'device.names' ORDER BY seq"
        ):
            d = json.loads(p)
            given[str(d["device_id"])] = [str(n) for n in d.get("names") or []]
        self.phones = {
            r[0]: Phone(r[0], r[1], r[2], r[3] or "", r[4] or "", given.get(r[0], []))
            for r in c.execute(
                "SELECT id, source_id, label, os_version, model FROM devices ORDER BY id"
            )
        }
        self.phone_of: dict[str, Phone] = {}
        for p in self.phones.values():
            self.phone_of.setdefault(p.source, p)
        self.people = dict(c.execute("SELECT id, name FROM persons"))
        self.experts = {
            a.removeprefix("expert:")
            for (a,) in c.execute("SELECT DISTINCT actor FROM audit_log")
            if a.startswith("expert:")
        }
        # account id -> (app, identifier, display name, whether it is the phone's own)
        self.accounts = {
            r[0]: (r[1], r[2], r[3] or "", r[4] is not None)
            for r in c.execute("SELECT id, app, identifier, display_name, device_id FROM accounts")
        }
        self.account_place = {
            r[0]: (r[1], r[2]) for r in c.execute("SELECT id, source_id, locator FROM accounts")
        }
        self._lower = {k.lower(): k for k in self.accounts}
        self._read_records()

    def close(self) -> None:
        self.db.close()

    def _read_records(self) -> None:
        c = self.db
        self.recs: dict[str, Fact] = {}
        self.offsets = {
            i: off
            for table in ("messages", "calls")
            for i, off in c.execute(f"SELECT id, ts_offset_min FROM {table}")  # noqa: S608
        }
        self._timed: dict[str, list[Fact]] = {}
        self._files: dict[str | None, list[str]] | None = None
        self._threads: dict[str, list[Fact]] = {}
        to: dict[str, list[str]] = defaultdict(list)
        for m, a in c.execute("SELECT message_id, account_id FROM message_recipients"):
            to[m].append(a)
        self.thread_place = {
            r[0]: (r[1], r[2]) for r in c.execute("SELECT id, source_id, locator FROM threads")
        }
        self.threads = {
            r[0]: (r[1], fold(r[2] or ""), r[3], r[4])
            for r in c.execute("SELECT id, app, title, device_id, source_id FROM threads")
        }
        usable = Usable(c)
        for i, src, loc, th, snd, way, ts, raw, body, shown in c.execute(
            "SELECT id, source_id, locator, thread_id, sender_account_id, direction, ts_utc,"
            " ts_raw, body, sender_raw FROM messages"
        ):
            app, title, dev, _ = self.threads.get(th, ("", "", None, src))
            f = Fact(i, "message", src, loc, utc(own := usable(src, ts)), own, raw, body, app, way)
            f.stored = utc(ts)
            f.thread, f.title, f.phone, f.sender = th, title or UNTITLED, dev, snd
            f.to, f.shown_as = to[i], fold(shown or "")
            if snd in self.accounts:
                f.sender_app, f.ident, f.name, f.own = self.accounts[snd]
            self.recs[i] = f
        twice, self.several = two_lengths(c), several_on_a_side(c)
        self.no_side = no_side(c)
        self.lengths = lengths_written(c)
        self.not_sent, self.more_to = not_sent(c), more_receivers(c)
        for i, src, loc, dev, app, a, b, way, ts, raw, dur in c.execute(
            "SELECT id, source_id, locator, device_id, app, from_account_id, to_account_id,"
            " direction, ts_utc, ts_raw, duration_s FROM calls"
        ):
            f = Fact(i, "call", src, loc, utc(own := usable(src, ts)), own, raw, "", app, way)
            f.stored = utc(ts)
            f.sender, f.phone, f.seconds = a, dev, dur
            f.two_lengths = i in twice
            f.sender_app, f.ident, f.name, f.own = self.accounts.get(a, ("", "", "", False))
            f.receiver = self.accounts[b][1] if b in self.accounts else ""
            f.to = [b] if b in self.accounts else []
            f.words = (
                f"{way} {app} call from {f.ident or 'unknown'} to {f.receiver or 'unknown'},"
                f" duration {'unknown' if dur is None else f'{dur} s'}"
            )
            self.recs[i] = f
        for i, src, loc, dev, name, ident in c.execute(
            "SELECT id, source_id, locator, device_id, name, identifier FROM contacts"
        ):
            f = Fact(i, "contact", src, loc, None, None, None, f"{name or '(no name)'}: {ident}")
            f.phone, f.name, f.ident = dev, name or "", ident
            self.recs[i] = f
        if "attachments" in self.held:
            for i, src, loc, mid, name in c.execute(
                "SELECT id, source_id, locator, message_id, file_name FROM attachments"
            ):
                m = self.recs.get(mid)
                f = Fact(i, "attachment", src, loc, None, None, None, name or "(no file name)")
                if m is not None:
                    f.utc, f.ts_utc, f.raw, f.phone = m.utc, m.ts_utc, m.raw, m.phone
                    f.stored = m.stored
                    f.carrier, f.app, f.thread, f.title = mid, m.app, m.thread, m.title
                    f.direction = m.direction
                self.recs[i] = f
        for table, key, col, what in (
            ("message_services", "message_id", "service", "service"),
            ("call_kinds", "call_id", "kind", "kind"),
        ):
            if table in self.held:
                for i, v, raw in c.execute(f"SELECT {key}, {col}, raw FROM {table}"):  # noqa: S608
                    if i in self.recs:
                        self.recs[i].side = (what, v, raw)
        self.at: dict[tuple[str, str], list[Fact]] = defaultdict(list)
        self.placed: dict[tuple[str, str], list[Fact]] = defaultdict(list)
        for f in self.recs.values():
            self.placed[self.sources[f.source].file, f.locator].append(f)
            if f.kind in ("message", "call"):
                self.at[f.source, self.local(f)].append(f)

    # ---- names

    def file(self, source: str) -> str:
        return self.sources[source].file

    def account(self, aid: str) -> str:
        """An account as a page names it: its app and identifier."""
        a = self.accounts.get(self._lower.get(aid.lower(), aid))
        if a is not None:
            return f"{a[0]} {a[1]}"
        parts = aid.split(":", 3)
        return f"{parts[2]} {parts[3]}" if len(parts) == 4 else aid

    def by_name(self, aid: str) -> bool:
        """The file shows the account by a name and writes no identifier for it."""
        return by_name_only(aid, *self.accounts[aid][1:3])

    def labelled(self, aid: str) -> str:
        """An account as a lead or the People page names it, which says so when a name is all the
        file shows of it."""
        return self.account(aid) + (BY_NAME if self.by_name(aid) else "")

    def name(self, token: str) -> str | None:
        """The name a page shows for a person, a phone or one or more joined accounts, by id;
        None for an id the case does not hold."""
        low = token.lower()
        if low.startswith("acct:"):
            ids = re.split(r"/(?=acct:)", token, flags=re.IGNORECASE)
            return fold(" / ".join(dict.fromkeys(self.account(a) for a in ids)))
        if low.startswith("person:"):
            hit = next((k for k in self.people if k.lower() == low), None)
            same = [n for n in self.people.values() if hit and n == self.people[hit]]
            shown = self.people.get(hit or "")
        elif low.startswith("dev:"):
            hit = next((k for k in self.phones if k.lower() == low), None)
            shown = self.phones[hit].label if hit else None
            same = [p for p in self.phones.values() if p.label == shown]
        else:
            return None
        if not shown:
            return None
        return fold(f"{shown} ({token})" if len(same) > 1 else shown)

    def called(self, source: str) -> str:
        """A phone as the document calls it, when the examiner said how; else its label."""
        p = self.phone_of.get(source)
        return source if p is None else p.names[0] if p.names else p.label

    # ---- times

    def zone(self, f: Fact) -> ZoneInfo | None:
        return self.zones.get(f.source)

    def local(self, f: Fact) -> str:
        """The time a page gives: the phone's own clock, to the second, with its offset."""
        if f.utc is None:
            return f"time unknown (source shows {f.raw!r})" if f.raw else "time unknown"
        z = self.zone(f)
        if z is None:
            return f"{f.utc:%Y-%m-%d %H:%M:%S} UTC (device zone unknown)"
        t = f.utc.astimezone(z)
        off = t.strftime("%z")
        return f"{t:%Y-%m-%d %H:%M:%S} {t.tzname()} (UTC{off[:3]}:{off[3:]})"

    def when(self, f: Fact) -> str:
        """The same without its offset: "2024-07-27 17:40:04 EDT"."""
        s = self.local(f)
        return s if f.utc is None or self.zone(f) is None else s.rsplit(" (", 1)[0]

    def clock(self, f: Fact) -> str:
        return "" if f.utc is None else f"⟦{self.local(f)}⟧{reading(self.when(f))}"

    def stamp(self, f: Fact) -> str:
        """A bubble's or a line's time: the reading words with the full value as its title."""
        return self.clock(f) or self.local(f)

    def files_on(self, m: Fact) -> list[str]:
        """The names of a message's attachments, as the source lists them."""
        if self._files is None:
            self._files = defaultdict(list)
            for i in sorted(i for i, f in self.recs.items() if f.kind == "attachment"):
                self._files[self.recs[i].carrier].append(self.recs[i].words)
        return self._files.get(m.id, [])

    # ---- the conversation around a record

    def around(self, f: Fact, window: int) -> list[Fact]:
        """The record among the messages next to it: a message (or the message an attachment is
        on) in its own thread, a call among its phone's messages by time; [] for a contact."""
        if f.kind == "attachment":
            f = self.recs[f.carrier] if f.carrier in self.recs else f
        if f.kind == "message":
            row = self.in_thread(f.thread or "")
            i = row.index(f)
            return row[max(0, i - window) : i + 1 + window]
        if f.kind != "call" or f.ts_utc is None:
            return []
        if f.source not in self._timed:
            self._timed[f.source] = sorted(
                (
                    r
                    for r in self.recs.values()
                    if r.kind == "message" and r.source == f.source and r.ts_utc is not None
                ),
                key=lambda r: (r.ts_utc, r.id),
            )
        row = self._timed[f.source]
        i = bisect_left(row, f.ts_utc, key=lambda r: r.ts_utc)
        return [*row[max(0, i - window) : i], f, *row[i : i + window]]

    def in_thread(self, thread: str) -> list[Fact]:
        """A thread's messages in time order, those with no time last, as the file has them."""
        if thread not in self._threads:
            self._threads[thread] = sorted(
                (r for r in self.recs.values() if r.kind == "message" and r.thread == thread),
                key=lambda r: (r.ts_utc is None, r.ts_utc or "", order(r.locator), r.id),
            )
        return self._threads[thread]

    # ---- a record's lines (« » cited, ⟦ ⟧ a title), as page_tree marks them

    def sender_words(self, f: Fact, app: str | None = None) -> tuple[str, bool]:
        """Who sent a message, and whether it is the phone itself; the app left off when the
        conversation's header gives it."""
        if not f.ident:
            return "unknown", False
        who = f"{f.sender_app} {f.ident}"
        return (who[len(app) + 1 :] if app and who.startswith(app + " ") else who), f.own

    def follows(self, f: Fact) -> bool:
        """Whether the direction is what the sender already says."""
        return bool(f.ident) and f.direction == ("outgoing" if f.own else "incoming")

    def exported(self, f: Fact) -> str:
        """The "As exported:" line."""
        side = ""
        if f.side is not None:
            what, stored, raw = f.side
            side = f"; stored {what} {stored}" + (f", source wrote «{raw}»" if raw else "")
        if f.kind == "message":
            who = f.ident + (f" ({f.name})" if f.name else "") if f.ident else "unknown sender"
            head = f"{f.app} message from «{who}» in thread «{f.title}»"
        elif f.kind == "call":
            head = f"«{f.words}»"
        else:
            return f"«{fold(f.words)}»"
        when = f"UTC {f.ts_utc or 'not given'}" if f.utc or not f.stored else "no usable time"
        return fold(f"{head}; {when}, as printed «{f.raw or 'not given'}»{f.seconds_note}{side}")

    def place(self, f: Fact) -> str:
        return f"«{self.file(f.source)}», at {f.locator}"

    def record_line(self, f: Fact, quoted: str | None = None) -> str:
        """The line under an evidence item: who, when and where."""
        if f.kind == "message":
            who, own = self.sender_words(f, f.app)
            said = f"«{who}»"
            if f.name and f.ident:
                said += f" (account name «{f.name}»{', this phone' if own else ''})"
            elif own:
                said += " (this phone)"
            if not self.follows(f):
                way = f.direction
                said += f" ({way if way in ('incoming', 'outgoing') else f'direction {way}'})"
            head = f"{said} in «{f.app}» thread «{f.title}»"
            return fold(f"{head} · {self.stamp(f)} · {self.place(f)}")
        parts = [] if quoted is not None and fold(quoted) == fold(f.words) else [f"«{f.words}»"]
        if f.kind != "contact":
            at = self.stamp(f)
            carried = f.carrier is not None and (f.utc is not None or f.raw)
            parts.append(at + (" (the time of the message it is attached to)" if carried else ""))
        return fold(" · ".join([*parts, self.place(f)]))

    def said(self, f: Fact, screen: bool = True) -> str:
        """A record's words on the Timeline: a message's text in quotes, a call's side, parties
        and length ("Outgoing call from A to B, 2 min 3 s" on the screen, "outgoing call from A
        to B, 123 s" in the report)."""
        if f.kind == "message":
            return fold(f"\u201c«{f.words}»\u201d")
        call = f"{f.direction} call from {self.party(f.sender)} to {self.party(*f.to)}"
        none = "two different lengths" if f.two_lengths else "duration not given"
        if not screen:
            length = none if f.seconds is None else f"{f.seconds} s"
            return fold(f"«{call}, {length}»")
        length = none if f.seconds is None else length_words(f.seconds)
        return fold(f"«{call[:1].upper()}{call[1:]}, {length}»")

    def party(self, aid: str | None = None) -> str:
        """An account as a call names it on the Timeline."""
        if aid not in self.accounts:
            return "unknown"
        _app, ident, name, _own = self.accounts[aid]
        if name and ident and name != ident:
            return f"{ident} ({name})"
        return ident or name or "unknown"

    def link(self, f: Fact, timed: bool) -> str:
        """A record as a sentence links it: "call on TARGET PHONE, 5:40 PM on July 27, 2024"."""
        kind = {"contact": "contact entry", "attachment": "record"}.get(f.kind, f.kind)
        name = f" \u201c«{f.name}»\u201d" if f.kind == "contact" and f.name else ""
        out = f"{kind}{name} on «{self.called(f.source)}»"
        if timed and f.utc is not None and f.kind != "attachment":  # its message holds the time
            out += f", {self.spoken(f)}"
        return fold(out)

    def links(self, f: Fact) -> list[str]:
        """Every way a sentence may link this record: without its time, with it on the phone's
        clock, or with it in UTC and said to be."""
        out = [self.link(f, False), self.link(f, True)]
        if out[1] != out[0]:
            assert f.utc is not None  # noqa: S101 - only a timed record's two differ
            out.append(f"{out[0]}, {spoken(f.utc)} UTC")
        return [fold(x.replace("«", "").replace("»", "")) for x in out]

    def spoken(self, f: Fact) -> str:
        z = self.zone(f)
        assert f.utc is not None  # noqa: S101 - the caller asks for a timed record's
        return spoken(f.utc.astimezone(z)) if z else spoken(f.utc) + " UTC"


def order(locator: str) -> tuple[tuple[bool, int | str], ...]:
    """A place in a file in reading order: "Chat[9]" before "Chat[10]"."""
    return tuple((p.isdigit(), int(p) if p.isdigit() else p) for p in re.split(r"(\d+)", locator))


def spoken(t: datetime) -> str:
    """ "5:40 PM on July 27, 2024"."""
    half = "AM" if t.hour < 12 else "PM"
    return (
        f"{t.hour % 12 or 12}:{t.minute:02d} {half} on {LONG_MONTHS[t.month - 1]} {t.day}, {t.year}"
    )


_WHEN = re.compile(r"(\d{4})-(\d\d)-(\d\d) (\d\d):(\d\d):(\d\d) (\S+)")


def reading(when: str) -> str:
    """ "Jul 27, 2024, 5:40:04 PM EDT" for "2024-07-27 17:40:04 EDT"."""
    m = _WHEN.match(when)
    if m is None:
        return when
    y, mo, d, h, mi, s, zone = m.groups()
    half = "AM" if int(h) < 12 else "PM"
    return f"{MONTHS[int(mo) - 1]} {int(d)}, {y}, {int(h) % 12 or 12}:{mi}:{s} {half} {zone}"


def day_and_clock(when: str) -> tuple[str, str]:
    """The date and the clock of `reading`, for a table that keeps them apart."""
    m = re.fullmatch(r"(\w{3} \d+, \d{4}), (.*)", reading(when))
    return (m[1], m[2]) if m else ("", when)
