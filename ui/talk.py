"""A conversation from the phone records, drawn one way for the four plain pages that show one: an
exhibit, one line of it, the quotes of a paragraph, and one message (ui/restore_pages.py,
ui/context_pages.py).

In view stand the messages sent close together around what the page is about: no pause longer
than an hour, the exchange the selection audit counts by (core/selection/audit.py). Older and
newer ones fold above and below, under their number and dates. What the files hold for every
message drawn (its time in UTC and as printed, its row, the account that sent it) is in one
table, stored(), which each page keeps in its last fold.

Nothing here counts or decides: the pages say what was found, and ui/around.py what else the
case holds near by. Text from a source goes through q(), so the word check can tell it from
Mabillon's own (core/audit/invariants.py).
"""

from __future__ import annotations

import re
import sqlite3
from collections import Counter, defaultdict
from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from functools import cached_property
from itertools import groupby

from core.audit.context import context_ids
from core.audit.invariants import FORBIDDEN_WORDS
from core.enrich.local_time import parse_utc
from core.ingest import forwarded, tested
from core.report.fmt import e, q
from core.report.restore import highlighted
from core.restore.view import Line, ThreadInfo, identifier_key, thread_info
from core.selection.audit import EXCHANGE_GAP, gap_text
from ui import parts as k
from ui import records
from ui.pages import link

MONTHS = (
    "January February March April May June July August September October November December"
).split()
NUMBERS = "no one two three four five six seven eight nine".split()
OWN = " (this phone)"  # how core/restore/view.py marks the phone's own account
SERVER = "@s.whatsapp.net"  # what WhatsApp writes after a number, no part of it
NEAR = 20  # messages in view on either side of one the page is about, all sent close together
FEW = 3  # as few as this between two stretches in view do not fold
SIDE = 100  # messages drawn in one fold; a link goes on from there

_MODEL = re.compile(r"\s*\([^()]*\)\s*$")  # "Apple iPhone 13 (A2482)"
_SHEET_ROW = re.compile(r"^(?P<sheet>.+)!(?P<row>\d+)$")

Spans = tuple[tuple[int, int], ...]


# ---------------------------------------------------------------- words and times


def number(n: int) -> str:
    """A number inside a sentence: "two", "12", "1,954"."""
    return NUMBERS[n] if n < len(NUMBERS) else f"{n:,}"


def short(text: str, limit: int = 90) -> str:
    """A source's words for a heading or a link, as HTML: on one line, cut at a word when they
    are long. The whole text stands in the conversation or the page's last fold."""
    words = " ".join(text.split())
    if len(words) <= limit:
        return q(words)
    cut = words[:limit].rsplit(" ", 1)[0] if " " in words[:limit] else words[:limit]
    return f"{q(cut.rstrip())}…"


def browser_title(text: str, instead: str) -> str:
    """A source's words as a browser title, which has no way to cite them: `instead` when they
    hold a word Mabillon never prints as its own, because the page would be refused."""
    words = " ".join(text.split())
    if FORBIDDEN_WORDS.search(words):
        return instead
    return words if len(words) <= 80 else words[:80].rstrip() + "…"


def month_day(at: datetime) -> str:
    return f"{MONTHS[at.month - 1]} {at.day}"


def day(at: datetime) -> str:
    return f"{month_day(at)}, {at.year}"


def clock(at: datetime) -> str:
    return f"{at.hour % 12 or 12}:{at:%M} {'AM' if at.hour < 12 else 'PM'}"


def dates(first: datetime, last: datetime, year: int = 0) -> str:
    """The days from first to last: "March 2", "February 20 to March 10"; with the year when it
    is not `year`, that of the messages in view."""
    if first.year != last.year:
        return f"{day(first)} to {day(last)}"
    of = "" if first.year == year else f", {first.year}"
    if first.date() == last.date():
        return month_day(first) + of
    return f"{month_day(first)} to {month_day(last)}{of}"


def upper(html: str) -> str:
    """A clause as a sentence: its first letter raised, past the link it may open with. A
    source's own words (a <span>) stay as they are."""
    at = html.index(">") + 1 if html.startswith("<a ") else 0
    return html[:at] + html[at : at + 1].upper() + html[at + 1 :]


def _utc(stored: str | None) -> datetime | None:
    """A stored time; None for none, and for one that cannot be read."""
    try:
        return parse_utc(stored)
    except records.UNREAD:
        return None


# ---------------------------------------------------------------- the case's files and phones


@dataclass(frozen=True)
class File:
    """One phone report of the case, and what bounds what it can show."""

    id: str
    name: str
    kind: str
    fidelity: str  # curated_report, full_extraction or unknown
    sha256: str
    tested: bool

    @property
    def coverage(self) -> str:
        """What a message missing from the file may mean, as HTML."""
        name = q(self.name)
        if self.fidelity == "curated_report":
            return (
                f"Whoever made {name} chose which records went in, so a message missing here may "
                "have been left out."
            )
        if self.fidelity == "full_extraction":
            return f"{name} is recorded as a full extraction."
        return (
            f"Nothing in {name} says whether it is a full extraction, so a message missing here "
            "may have been left out."
        )


@dataclass(frozen=True)
class Msg:
    """One message as drawn, with everything the file holds for it."""

    line: Line
    utc: datetime | None  # None: no time, or one that cannot be read
    at: datetime | None  # on the phone's clock, UTC when its zone is not known; None: no time
    files: tuple[str | None, ...]  # its attachments, None for one the file gives no name
    app: str
    title: str
    device: str

    @property
    def id(self) -> str:
        return self.line.record_id

    @property
    def sent(self) -> bool:
        return self.line.direction == "outgoing"


class Files:
    """The case's phone reports as these pages name them, and the messages drawn on one page,
    each read once."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self.conn = conn
        self.sources = records.Sources(conn)
        known = {c.source_id: c.tested for c in tested.all_sources(conn)}
        self.all = {
            r[0]: File(*r, tested=known.get(r[0], False))
            for r in conn.execute(
                "SELECT id, file_name, kind, fidelity, sha256 FROM sources"
                " WHERE kind != 'govdoc' ORDER BY id"
            )
        }
        self._short = {d: _MODEL.sub("", n) or n for d, (n, _) in self.sources.labels.items()}
        self._alike = Counter(self._short.values())
        self._seen: dict[str, Msg] = {}
        self._talks: dict[str, Talk] = {}

    def talk(self, record_id: str) -> Talk:
        """The conversation a message is in. LookupError when the case holds no such message."""
        row = self.conn.execute(
            "SELECT thread_id FROM messages WHERE id = ?", (record_id,)
        ).fetchone()
        if row is None:
            raise LookupError(f"message {record_id} is not in this case")
        if row[0] not in self._talks:
            self._talks[row[0]] = Talk(self, row[0], record_id)
        return self._talks[row[0]]

    def phone(self, device: str) -> str:
        """A phone by the name its file gives it, as HTML, without the model number in brackets.
        When two phones of the case share that name: with the number if it tells them apart, and
        else with the file, which may be another file of the same phone."""
        if device not in self.sources.labels:
            return ""
        whole, file = self.sources.labels[device]
        if self._alike[self._short[device]] == 1:
            return q(self._short[device])
        if sum(name == whole for name, _ in self.sources.labels.values()) == 1:
            return q(whole)
        return f"{q(self._short[device])} in {q(file)}"

    def zone(self, device: str) -> str:
        """How a phone's times read: "New York time", or "UTC"."""
        zone = self.sources.zones.get(device)
        if zone is None or zone.key in ("UTC", "Etc/UTC", "GMT", "Etc/GMT"):
            return "UTC"
        place = zone.key if zone.key.startswith("Etc/") else zone.key.rsplit("/", 1)[-1]
        return f"{e(place.replace('_', ' '))} time"

    def local(self, at: datetime | None, device: str) -> datetime | None:
        """A time on a phone's own clock, UTC when its zone is not known."""
        try:
            return at.astimezone(self.sources.zones.get(device) or UTC) if at else None
        except OverflowError:  # a date at the edge of the calendar
            return None

    def messages(self, ids: Sequence[str]) -> list[Msg]:
        """Messages in the order given."""
        new = [i for i in dict.fromkeys(ids) if i not in self._seen]
        known = records._of_messages(self.conn, new)
        times = dict(_each(self.conn, "SELECT id, ts_utc FROM messages WHERE id", new))
        names: dict[str, list[str | None]] = defaultdict(list)
        attached = "SELECT message_id, file_name FROM attachments WHERE message_id"
        for mid, name in _each(self.conn, attached, new, " ORDER BY id"):
            names[mid].append(name)
        for ln in records._lines(self.conn, new, self.sources):
            _, app, title, _, device = known.get(ln.record_id, ("", "", "", "", ""))
            utc = self.sources.usable(ln.source_id, _utc(times.get(ln.record_id)))
            files = tuple(names.get(ln.record_id, ()))
            self._seen[ln.record_id] = Msg(
                ln, utc, self.local(utc, device), files, app, title, device
            )
        return [self._seen[i] for i in ids if i in self._seen]


def _each(conn: sqlite3.Connection, sql: str, ids: list[str], order: str = "") -> Iterator[tuple]:
    """The rows of a query that ends at the column to look the ids up in."""
    for at in range(0, len(ids), records.CHUNK):
        part = ids[at : at + records.CHUNK]
        yield from conn.execute(f"{sql} IN ({','.join('?' * len(part))}){order}", part)


# ---------------------------------------------------------------- one conversation


@dataclass(frozen=True)
class Call:
    """A call between the phone and one other account."""

    id: str
    source_id: str
    locator: str
    app: str
    direction: str
    at: datetime | None  # on the phone's clock, as Msg.at
    utc: datetime | None
    raw: str | None
    seconds: int | None
    number: str  # the other account, as the file writes it
    named: bool = False  # say whom it was made to: the page is not about that account
    two_lengths: bool = False  # its record writes two different ones, so none is stored

    @property
    def by(self) -> str:
        if self.direction == "outgoing":
            return "This phone"
        told = self.direction in ("incoming", "missed")
        return q(self.number.removesuffix(SERVER)) + ("" if told else ", direction not known")

    @property
    def words(self) -> str:
        kind = "Phone call" if self.app == "Phone" else f"{q(self.app)} call"
        if self.named and self.direction == "outgoing":
            kind += f" to {q(self.number.removesuffix(SERVER))}"
        if self.direction == "missed":
            return f"{kind}, missed"
        return f"{kind}, {call_length(self.seconds, self.two_lengths)}"


def call_length(seconds: int | None, two_lengths: bool) -> str:
    """How long a call was, or why the case has no length for it."""
    if two_lengths:
        return "two different lengths"
    return "length not given" if seconds is None else gap_text(seconds)


class Talk:
    """One conversation in time order, the order core/audit/context.py gives it: messages with
    no time come last."""

    def __init__(self, files: Files, thread_id: str, record_id: str) -> None:
        """record_id: any message of it."""
        conn = files.conn
        self.files = files
        info = thread_info(conn, thread_id)
        assert info is not None  # noqa: S101 - messages.thread_id is a foreign key
        self.info: ThreadInfo = info
        row = conn.execute("SELECT device_id FROM threads WHERE id = ?", (thread_id,)).fetchone()
        self.device: str = row[0] or ""
        self.ids = context_ids(conn, record_id, 10**9, include_target=True)
        stored = dict(
            conn.execute("SELECT id, ts_utc FROM messages WHERE thread_id = ?", (info.id,))
        )
        usable = files.sources.usable
        self.times = [usable(info.source_id, _utc(stored[i])) for i in self.ids]
        self.pos = {r: i for i, r in enumerate(self.ids)}

    @cached_property
    def others(self) -> tuple[str, ...]:
        """The accounts in it that are not the phone's own, as the file writes them."""
        return tuple(
            r[0]
            for r in self.files.conn.execute(
                "SELECT a.identifier, a.id FROM messages m JOIN accounts a"
                " ON a.id = m.sender_account_id WHERE m.thread_id = ? AND a.device_id IS NULL"
                " UNION SELECT a.identifier, a.id FROM messages m JOIN message_recipients r"
                " ON r.message_id = m.id JOIN accounts a ON a.id = r.account_id"
                " WHERE m.thread_id = ? AND a.device_id IS NULL",
                (self.info.id, self.info.id),
            )
        )

    @property
    def other(self) -> str:
        """The one other account, without WhatsApp's server; "" in a group."""
        return self.others[0].removesuffix(SERVER) if len(self.others) == 1 else ""

    @cached_property
    def calls(self) -> list[Call]:
        """The phone's calls with the one other account, in time order: numbers are compared by
        their digits. None for a group, whose members' calls are not its own."""
        if not self.other or not self.device:
            return []
        key = identifier_key(self.others[0], self.info.app)
        twice = self.files.sources.two_lengths
        out = []
        for rid, sid, loc, app, way, ts, raw, seconds, a, b in self.files.conn.execute(
            "SELECT c.id, c.source_id, c.locator, c.app, c.direction, c.ts_utc, c.ts_raw,"
            " c.duration_s, f.identifier, t.identifier FROM calls c"
            " LEFT JOIN accounts f ON f.id = c.from_account_id"
            " LEFT JOIN accounts t ON t.id = c.to_account_id"
            " WHERE c.device_id = ? ORDER BY c.ts_utc, c.id",
            (self.device,),
        ):
            party = next((x for x in (a, b) if x and identifier_key(x, app) == key), None)
            if party is not None:
                utc = self.files.sources.usable(sid, _utc(ts))
                at = self.files.local(utc, self.device)
                out.append(
                    Call(
                        rid, sid, loc, app, way, at, utc, raw, seconds, party,
                        two_lengths=rid in twice,
                    )
                )  # fmt: skip
        return out

    def msgs(self, positions: Iterable[int]) -> list[Msg]:
        return self.files.messages([self.ids[i] for i in positions])

    def local(self, i: int) -> datetime | None:
        return self.files.local(self.times[i], self.device)

    def pause(self, i: int) -> float | None:
        """Seconds from message i to the next one, when both have a time."""
        if not 0 <= i < len(self.ids) - 1:
            return None
        a, b = self.times[i], self.times[i + 1]
        return None if a is None or b is None else (b - a).total_seconds()

    def close(self, i: int) -> bool:
        """Message i and the next one were sent close together."""
        gap = self.pause(i)
        return gap is not None and gap <= EXCHANGE_GAP.total_seconds()

    def together(self, i: int) -> tuple[int, int]:
        """The first and last message sent close together with message i: its exchange."""
        a = b = i
        while self.close(a - 1):
            a -= 1
        while self.close(b):
            b += 1
        return a, b

    @property
    def name(self) -> str:
        """The app and who it is with, as HTML: "Telegram with @northstar"."""
        who = self.info.title or self.other
        return q(self.info.app) + (f" with {q(who)}" if who else ", a conversation with no name")

    @property
    def phone(self) -> str:
        """The phone it is on, as HTML; the file when that names no phone."""
        return self.files.phone(self.device) or q(self.info.file_name)

    @property
    def where(self) -> str:
        return f"{self.name}, on {self.phone}, {self.files.zone(self.device)}"

    def link(self, i: int) -> str:
        """The address of the page about message i."""
        return link("/selection/context", id=self.ids[i])


@dataclass(frozen=True)
class View:
    """What of a conversation a page draws: the stretches in view (first and last position of
    each), and how far the folds above, between and below them reach."""

    talk: Talk
    runs: tuple[tuple[int, int], ...]
    first: int
    last: int

    @property
    def folded(self) -> list[tuple[int, int]]:
        """The stretch before each one in view, and the one after the last; empty ones too."""
        starts = [self.first, *(b + 1 for _, b in self.runs)]
        ends = [*(a - 1 for a, _ in self.runs), self.last]
        return list(zip(starts, ends, strict=True))

    @cached_property
    def year(self) -> int:
        """The year of the first message in view, which its folds need not repeat."""
        at = next(
            (t for t in (self.talk.local(i) for a, b in self.runs for i in (a, b)) if t), None
        )
        return at.year if at else 0

    @property
    def calls(self) -> list[Call]:
        """The calls that came between two messages in view sent close together."""
        ends = [
            (self.talk.local(i), self.talk.local(i + 1))
            for a, b in self.runs
            for i in range(a, b)
            if self.talk.close(i)
        ]
        if not ends:
            return []
        return [
            c for c in self.talk.calls if c.at and any(a <= c.at <= b for a, b in ends if a and b)
        ]


def around(talk: Talk, about: Iterable[int], whole: bool = True) -> View:
    """The messages a page is about, each with those sent close together with it: at most NEAR
    on either side, so a very long exchange does not bury them. The rest folds; with whole, the
    rest of the conversation, else only the rest of the exchanges."""
    about = sorted(about)
    runs: list[tuple[int, int]] = []
    for i in about:
        lo, hi = talk.together(i)
        a, b = max(lo, i - NEAR), min(hi, i + NEAR)
        if runs and a <= runs[-1][1] + 1 + FEW:
            runs[-1] = (runs[-1][0], max(b, runs[-1][1]))
        else:
            runs.append((a, b))
    if whole:
        return View(talk, tuple(runs), 0, len(talk.ids) - 1)
    return View(talk, tuple(runs), talk.together(about[0])[0], talk.together(about[-1])[1])


# ---------------------------------------------------------------- drawing it


def account(ln: Line, app: str, whole: bool = False) -> str:
    """The account that sent a message, as HTML: the name the file prints with it, if any, and
    its identifier always. "" when the file names none. whole: the identifier as stored; else a
    WhatsApp account is its number."""
    if ln.sender in records.UNKNOWN_SENDERS:
        return q(ln.shown_as) if ln.shown_as else ""
    ident = ln.sender.removesuffix(OWN).removeprefix(f"{app} ")
    ident = ident if whole else ident.removesuffix(SERVER)
    return q(ident) if ln.shown_as in (None, "", ident) else f"{q(ln.shown_as)} ({q(ident)})"


def when(files: Files, m: Msg) -> str:
    """When a message was sent, as the end of a sentence: " on March 12, 2026, at 8:03 PM", on the
    phone's clock. "" when it has no time (untimed())."""
    if m.at is None:
        return ""
    zone = " UTC" if files.zone(m.device) == "UTC" else ""
    return f" on {day(m.at)}, at {clock(m.at)}{zone}"


def untimed(m: Msg) -> str:
    """Why a message has no time, as a sentence; "" when it has one."""
    if m.at is not None:
        return ""
    if m.line.raw:
        return f"The file prints “{q(m.line.raw)}”, which is not a time Mabillon can use."
    return "The file gives it no time."


def sender(m: Msg) -> str:
    """Who sent a message, for its row: "This phone", or the account. The direction is said only
    when the two do not already tell it."""
    ln = m.line
    who = "This phone" if ln.sender.endswith(OWN) else account(ln, m.app)
    if m.sent:
        return f"{who}, marked sent" if who and who != "This phone" else "This phone"
    if ln.direction == "incoming":
        return "This phone, marked received" if who == "This phone" else who or "Sender not known"
    return f"{who or 'Sender not known'}, direction not known"


def _sent_files(files: Sequence[str | None], also: str = "") -> str:
    """The files sent with a message, by the names the phone report gives them."""
    n, names = len(files), [q(name) for name in files if name]
    what = ("File" if n == 1 else f"{n} files") + ("" if names else " with no name") + also
    if names and len(names) < n:
        names.append(f"{number(n - len(names))} with no name")
    head = f"<span class='file'>{what}{':' if names else ''}</span>"
    return f"{head} {', '.join(names)}" if names else head


def words(m: Msg, spans: Spans = ()) -> str:
    """A message's words, those the page is about marked, and the files sent with it."""
    ln = m.line
    if ln.body.strip():
        out = highlighted(ln.body, spans) if spans else q(ln.body)
        out += f"<br>{_sent_files(m.files)}" if m.files else ""
    elif m.files:
        out = _sent_files(m.files, ", no text")
    else:
        out = "<span class='file'>No text</span>"
    notes = forwarded.copy_label(ln.locator), records.two_texts(ln.body, bool(spans))
    return out + "".join(f"<br><span class='file'>{e(x)}</span>" for x in notes if x)


def joined(spans: Iterable[tuple[int, int]]) -> Spans:
    """Spans in order, those that share or touch a character made one: two quotes may both hold
    the same words of a message."""
    out: list[tuple[int, int]] = []
    for a, b in sorted(spans):
        if out and a <= out[-1][1]:
            out[-1] = (out[-1][0], max(out[-1][1], b))
        else:
            out.append((a, b))
    return tuple(out)


@dataclass(frozen=True)
class Shown:
    """What a page adds to the messages it draws: a note at the right of a message, the words it
    marks in it, and the one message it was opened for."""

    notes: Mapping[str, str] = field(default_factory=dict)  # message id -> HTML
    marks: Mapping[str, Spans] = field(default_factory=dict)
    here: str = ""


PLAIN = Shown()
_HEAD = "<thead class='vh'><tr><th>Time</th><th>From</th><th>Message</th><th>Note</th></tr></thead>"


Row = tuple[datetime | None, str]  # when a message or a call was, and its row


def _row(m: Msg, shown: Shown) -> Row:
    here = " class='here' id='here'" if m.id == shown.here else ""
    return m.at, (
        f"<tr{here}><td class='t'>{clock(m.at) if m.at else 'No time'}</td>"
        f"<td class='f'>{sender(m)}</td><td class='w'>{words(m, shown.marks.get(m.id, ()))}</td>"
        f"<td class='n'>{shown.notes.get(m.id, '')}</td></tr>"
    )


def call_row(c: Call, note: str = "") -> Row:
    return c.at, (
        f"<tr><td class='t'>{clock(c.at) if c.at else 'No time'}</td><td class='f'>{c.by}</td>"
        f"<td class='w'><span class='file'>{c.words}</span></td><td class='n'>{note}</td></tr>"
    )


def days(
    msgs: Sequence[Msg], shown: Shown = PLAIN, beside: str = "", calls: Sequence[Call] = ()
) -> str:
    """Messages as one plain table a day, under its date. beside: what stands next to the first
    date, the conversation and its phone. calls: calls to put in their place among them."""
    rows = [_row(m, shown) for m in msgs]
    for c in calls:
        if c.at is not None:
            later = (i for i, (at, _) in enumerate(rows) if at is None or at > c.at)
            rows.insert(next(later, len(rows)), call_row(c))
    return by_day(rows, beside)


def by_day(rows: Iterable[Row], beside: str = "") -> str:
    out = []
    for date, group in groupby(rows, key=lambda r: day(r[0]) if r[0] else "No usable time"):
        out.append(
            f"<p class='pl-day'><b>{date}</b>{f'<span>{beside}</span>' if beside else ''}</p>"
            f"<table class='pl-talk'>{_HEAD}<tbody>{''.join(row for _, row in group)}</tbody>"
            "</table>"
        )
        beside = ""
    return "".join(out)


def _nearest(view: View, i: int) -> range:
    """The messages the i-th fold of a view draws: the SIDE nearest to those in view."""
    a, b = view.folded[i]
    return range(max(a, b + 1 - SIDE), b + 1) if i == 0 else range(a, min(b + 1, a + SIDE))


def _fold(view: View, i: int, shown: Shown) -> str:
    """Older or newer messages, or those between two stretches in view, under their number and
    dates. Around a message with no time, nothing is known to be older or newer."""
    talk, (a, b) = view.talk, view.folded[i]
    if a > b:
        return ""
    first, last = i == 0, i == len(view.runs)
    way = "earlier " if first else "later " if last else ""
    if (first or last) and talk.times[view.runs[0 if first else -1][0]] is None:
        way = "other "
    times = [t for t in map(talk.local, range(a, b + 1)) if t is not None]
    untimed = b + 1 - a - len(times)
    if times:
        named = f"{len(times):,} {way}message{'' if len(times) == 1 else 's'}"
        named += "" if way else " in between"
        if not way and times[0].date() == times[-1].date():
            named += f", {clock(times[0])} to {clock(times[-1])}"
        else:
            named += f", {dates(times[0], times[-1], view.year)}"
        named += f", and {number(untimed)} with no usable time" if untimed else ""
    else:
        named = f"{untimed:,} {way}message{'' if untimed == 1 else 's'} with no usable time"
    drawn = _nearest(view, i)
    body = days(talk.msgs(drawn), shown)
    if len(drawn) < b + 1 - a:
        end = drawn[0] if first else drawn[-1]
        at = talk.local(end)
        more = (
            f"<p>The {len(drawn):,} nearest are here. <a href='{e(talk.link(end))}'>Read on"
            f"{f' from {day(at)}' if at else ''}</a></p>"
        )
        body = more + body if first else body + more
    return f"<details><summary>{named}</summary>{body}</details>"


def card(views: Sequence[View], shown: Shown) -> str:
    """The messages a page is about, in their conversations, in one card."""
    out = []
    for view in views:
        beside = view.talk.where
        calls = view.calls
        for i, (a, b) in enumerate(view.runs):
            out.append(_fold(view, i, shown))
            msgs = view.talk.msgs(range(a, b + 1))
            lo, hi = msgs[0].at, msgs[-1].at
            here = [c for c in calls if lo and hi and c.at and lo <= c.at <= hi]
            out.append(days(msgs, shown, beside, here))
            beside = ""
        out.append(_fold(view, len(view.runs), shown))
    label = "The conversation" if len(views) == 1 else "The messages"
    return f"<section class='pl-card' aria-label='{label}'>{''.join(out)}</section>"


def drawn(views: Iterable[View]) -> list[Msg]:
    """Every message card() draws, folded or not, in the order of the conversation."""
    out: dict[str, Msg] = {}
    for v in views:
        at = {i for a, b in v.runs for i in range(a, b + 1)}
        at.update(i for n in range(len(v.runs) + 1) for i in _nearest(v, n))
        out.update((m.id, m) for m in v.talk.msgs(sorted(at)))
    return list(out.values())


# ---------------------------------------------------------------- what the files hold


def stored(
    files: Files,
    msgs: Iterable[Msg],
    calls: Iterable[Call] = (),
    *,
    named: bool = False,
    told: str = "",
) -> str:
    """Every value the files hold for these messages, one table a file, with what bounds that
    file under it. calls: those drawn among them, in their own table. named: a column for the
    conversation, when they are from more than one. told: a file whose limits the page gives
    elsewhere."""
    by_file: dict[str, list[Msg]] = defaultdict(list)
    for m in msgs:
        by_file[m.line.source_id].append(m)
    out = []
    for source, ms in by_file.items():
        file = files.all[source]
        out.append(_table(files, file, [_values(files, m, named) for m in ms], named))
        rows = [_call_values(files, c) for c in calls if c.source_id == source]
        if rows:
            out.append(f"<p>{k.count(len(rows), 'call')} among them, from the call log:</p>")
            out.append(_table(files, file, rows, False))
        if source != told:
            out.append(limits(files, file, ms))
    return "".join(out)


@dataclass(frozen=True)
class _Values:
    """One record of a file, as its row in the table of stored values."""

    locator: str
    at: datetime | None
    utc: datetime | None
    raw: str  # HTML
    named: str
    by: str
    way: str
    what: str
    zoned: bool


_WAYS = {"outgoing": "Sent", "incoming": "Received", "missed": "Missed"}


def _values(files: Files, m: Msg, named: bool) -> _Values:
    ln = m.line
    return _Values(
        ln.locator,
        m.at,
        m.utc,
        q(ln.raw) + e(ln.raw_note) if ln.raw else "not given",
        f"{q(m.app)} with {records.titled(m.title)}" if named else "",
        account(ln, m.app, whole=True) or "not known",
        _WAYS.get(ln.direction, "Direction not known"),
        words(m),
        files.sources.zones.get(m.device) is not None,
    )


def _call_values(files: Files, c: Call) -> _Values:
    raw = q(c.raw) if c.raw else "not given"
    by = "This phone" if c.direction == "outgoing" else q(c.number)
    way = _WAYS.get(c.direction, "Direction not known")
    zoned = c.at is not None and c.at.tzinfo is not UTC
    return _Values(c.locator, c.at, c.utc, raw, "", by, way, c.words, zoned)


def _table(files: Files, file: File, rows: list[_Values], named: bool) -> str:
    excel = file.kind == records.EXCEL
    years = {r.at.year for r in rows if r.at}
    year = years.pop() if len(years) == 1 else 0
    zoned = any(r.zoned for r in rows)
    heads = [
        "Row" if excel else "Place",
        *([f"Phone's time{f', {year}' if year else ''}"] if zoned else []),
        "UTC",
        "As printed",
        *(["Conversation"] if named else []),
        "From",
        "Direction",
        "Message",
    ]
    out = []
    for r in rows:
        place = _SHEET_ROW.match(r.locator) if excel else None
        cells = [
            e(place["row"]) if place else f"<span class='mono'>{e(r.locator)}</span>",
            *([_moment(r.at, year)] if zoned else []),
            r.utc.replace(tzinfo=None).isoformat(" ", "seconds") if r.utc else "none",
            r.raw,
            *([r.named] if named else []),
            r.by,
            r.way,
        ]
        out.append(f"<tr>{''.join(f'<td>{c}</td>' for c in cells)}<td class='w'>{r.what}</td></tr>")
    return k.wide(
        f"<table><thead><tr>{''.join(f'<th>{h}</th>' for h in heads)}</tr></thead>"
        f"<tbody>{''.join(out)}</tbody></table>",
        "Each record's stored values",
    )


def _moment(at: datetime | None, year: int) -> str:
    """A time to the second, "Mar 12, 8:03:27 PM EDT", with its year when the column's head does
    not give it."""
    if at is None:
        return "none"
    date = f"{records.MONTHS[at.month - 1]} {at.day}, " + ("" if year else f"{at.year}, ")
    half = "AM" if at.hour < 12 else "PM"
    return f"{date}{at.hour % 12 or 12}:{at:%M:%S} {half} {e(at.tzname() or '')}"


def bounds(file: File) -> str:
    """What bounds what a file can show, and its hash, in sentences."""
    untested = " Its export format is untested: check results against the source tool."
    return (
        f"{file.coverage}{'' if file.tested else untested} SHA-256 "
        f"<span class='mono'>{e(file.sha256)}</span>"
    )


def limits(files: Files, file: File, msgs: Sequence[Msg]) -> str:
    """A file's name, the phone it is from and what bounds it. msgs: its rows on the page."""
    out = q(file.name)
    rows = (_SHEET_ROW.match(m.line.locator) for m in msgs if file.kind == records.EXCEL)
    sheets = sorted({r["sheet"] for r in rows if r})
    if sheets:
        out += f", {k.listed(map(q, sheets))} sheet{'' if len(sheets) == 1 else 's'}"
    whole = {files.sources.labels[m.device][0] for m in msgs if m.device in files.sources.labels}
    if whole:
        out += f", from {k.listed(q(n) for n in sorted(whole))}"
    own = " A row number is the spreadsheet's own." if sheets else ""
    return f"<p>{out}.{own} {bounds(file)}</p>"


def observed(files: Files, msgs: Iterable[Msg]) -> str:
    """Where the values in the table come from: read as they stand, and the one worked out."""
    zones = {m.device: files.sources.zones.get(m.device) for m in msgs}
    names = {z.key for z in zones.values() if z is not None}
    out = "Read straight from the file (observed)."
    if len(names) == 1:
        out += (
            " The phone's time is worked out from UTC and its time zone, "
            f"{e(next(iter(names)))} (derived)."
        )
    elif names:
        each = "; ".join(f"{files.phone(d)}: {e(z.key)}" for d, z in zones.items() if z)
        out += f" A phone's time is worked out from UTC and its own time zone (derived). {each}."
    if None in zones.values():
        out += " Where the file gives no time zone for the phone, the times are UTC."
    return f"<p>{out}</p>"
