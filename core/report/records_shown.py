"""Records near a claim Mabillon could not test: what an examiner would look up first.

A claim the filler refuses gets no assumption, so no check runs and the page had nothing to
show. This module reads the claim loosely, finds the records nearest to what it read, and says
both: what it looked for, and every word of the claim it did not use.

Loose reading is safe here only because nothing rests on it. A misreading costs a useless row,
never a verdict: nothing is stored, no assumption, check, evidence item or verdict is made or
changed, and no model is called. The panel never says that a record matches the claim or
differs from it, and gives no order of merit: the examiner reads the records.

- A party is a person the expert created, a number, or an account's or contact's name or id,
  as the claim writes it. A number is looked up on every account that writes it, in any
  spelling; that finds rows to show and joins no identities.
- A time is the claim's own (core/timeline/stated.py), in the zone the claim gives, else in
  the zone of the phone each record is from.
- A limit it does not use ("only", "never", "first", "sent", "missed") is listed as not used.
  It gives no count and no "none": those need the checks, which read a source's coverage.
"""

from __future__ import annotations

import re
import sqlite3
from bisect import bisect_right
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, time, timedelta
from difflib import SequenceMatcher
from heapq import nsmallest
from itertools import accumulate
from math import log
from zoneinfo import ZoneInfo

from core import db
from core.audit.assumption_filler import APP_ALIASES, NATIVE_CALL_APP
from core.audit.checks._common import CaseData, Key, person_party
from core.contracts import Claim
from core.identity.aliases import either_spans, person_names
from core.ingest.govdoc import whole_text
from core.review import account_names, device_names
from core.timeline import stated
from core.timeline.records import parse_utc

VERSION = "0.3.0"
_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)
_MICRO = timedelta(microseconds=1)
_LAST = 1 << 62  # sorts a row with no time after every other
SHOWN = 5  # records in view per claim
LEAST_NAME = 4  # a shorter account or contact name, not in quotation marks, may be a word
_QUOTE_MARKS = frozenset('"“”')
LEAST_FIT = 2.5  # one party, or one time or quote, is the least that shows a record
QUOTE_FIT = 0.6  # share of the quoted words found in order in the closest run of a message
SAME_ITEM = timedelta(seconds=2)  # one message stored by two of a phone's databases
AT_THE_TIME = 90  # seconds from the stated time that still count as at it
A_STEP = 150  # seconds: off by whole hours or days, and no more than this besides

CONTENT = "content"
# what the claim says the record is; the words are the ones a claim uses for it
_KINDS: tuple[tuple[str, str, str], ...] = (
    (
        "call",
        "call",
        r"call\s+logs?|(?:tele)?phone\s+calls?|"
        # "asking for a call back", "would call later": a call spoken of, not one on record
        r"(?<!would )(?<!will )(?<!could )(?<!can )(?<!should )(?<!might )calls?"
        r"(?!\s+(?:back|later)\b)|called|by\s+(?:tele)?phone|"
        r"calling|phoned|voicemails?|dial(?:l?ed)?",
    ),
    (
        "message",
        "message",
        r"text\s+messages?|messages?|messaged|texted|texts|(?:by|a|the)\s+text"
        r"(?!\s+(?:of|file))|wrote|replied|reply|chats?",
    ),
    (CONTENT, "image", r"pictures?|photos?|photographs?|images?|screenshots?"),
    (CONTENT, "link", r"links?|urls?|web\s+address(?:es)?"),
    (CONTENT, "file", r"files?|documents?|attachments?|pdfs?"),
    (CONTENT, "video", r"videos?(?!\s+calls?)"),
    (
        "contact",
        "contact",
        r"contacts|(?:a|the|saved|phone)\s+contact|contact(?=\s*[\"“]|\s+(?:name|card|list|entry))|"
        r"address\s+book|saved?|stored|listed",
    ),
)
_KIND_RES = [
    (kind, what, re.compile(rf"(?<![\w.])(?:{rx})\b", re.IGNORECASE)) for kind, what, rx in _KINDS
]
# words of a phone's own messages that name a kind of record, not an app
_NOT_AN_APP = frozenset({"text", "texts", "texted", "texting"})
# what an import calls the phone's own call log: "TARGET PHONE" and "by phone" name no app
_PHONE_ITSELF = frozenset({NATIVE_CALL_APP, "phone", "calls", "call log"})
_APP_CAPITALS = re.compile(
    r"(?:Signal|Line|Wire|Teams|Session|Element|Messenger|Duo|Meet|Slack|Outlook|Yahoo|Hinge|"
    r"Bumble|Imo|Briar|Twitch|Steam)",
    re.IGNORECASE,
)
# apps a claim may name that the case holds nothing under
_APP_WORD = re.compile(
    r"\b(?:WhatsApp|Telegram|Viber|FaceTime|Skype|Zoom|Snapchat|Instagram|Facebook(?:\s+Messenger)?|"
    r"Kik|Wickr|Threema|Discord|WeChat|TextNow|Hangouts|Google\s+(?:Voice|Chat|Duo|Meet)|TikTok|"
    r"GroupMe|Gmail|Twitter|Reddit|Tinder|Grindr|LinkedIn|KakaoTalk|ProtonMail|Voxer|Zello|"
    r"Venmo|Cash\s?App|PayPal|Signal|SIGNAL|Line|LINE|Wire|WIRE|(?:Microsoft\s+)?Teams|Session|"
    r"Element|Messenger|Duo|Slack|Outlook|Hinge|Bumble|Imo|Briar|Twitch|Steam)\b"
)
_FILE_NAME = re.compile(
    r"(?<![\w./@])[\w\-]+(?:\.[\w\-]+)*\.(?:jpe?g|png|heic|gif|webp|pdf|docx?|xlsx?|pptx?|csv|txt|"
    r"mov|mp4|m4a|mp3|opus|ogg|vcf|zip)\b",
    re.IGNORECASE,
)
_FILE_NAMES = {
    "image": re.compile(r"\.(?:jpe?g|png|heic|heif|gif|webp)\b", re.IGNORECASE),
    "video": re.compile(r"\.(?:mov|mp4|m4v|3gp|webm)\b", re.IGNORECASE),
}
# words that carry no limit of their own; every other word the finder does not use is named
_PLAIN = frozenset(
    "a an the of to from by with on in at and that this these those was were is are be been being"
    " or between it its his her hers their theirs he she they him them as for did does do had has"
    " have which who whom whose".split()
)
# words of the claim's own telling, which a message holds by chance
_WHEN = frozenset(
    "after before during while when then later earlier within about around until since same day"
    " days week weeks month months hour hours minute minutes morning afternoon evening night today"
    " tonight tomorrow yesterday sent received told said asked answered replied records record"
    " shows show number account user name phone any all only never not first last each both other"
    " two three four five six seven eight nine ten would could should will can may must also there"
    " here what where how why who one more than some you your our and but because".split()
)
_NUMBER = re.compile(
    r"(?<![\w+])\+?1?[\s.\-]?\(?\d{3}\)?[\s.\-]?\d{3}[\s.\-]?\d{4}(?:@s\.whatsapp\.net)?(?!\w)"
)
_DIRECTION = re.compile(r"\b(?:incoming|outgoing|missed)\b", re.IGNORECASE)
_ORDINAL = re.compile(r"\b(?:first|last|latest|earliest|began|ended)\b", re.IGNORECASE)
_MONTH = (
    r"(?:January|February|March|April|May|June|July|August|September|October|November|December)"
)
_MONTH_RUN = re.compile(  # "October and November 2022", "between August and November 2022"
    rf"(?:\b(?:between|from)\s+)?\b{_MONTH}(?:\s+20\d\d)?(?:(?:,\s*(?:and\s+)?|\s+(?:and|to|through|"
    rf"until)\s+|\s*[-–]\s*){_MONTH}(?:\s+20\d\d)?)+",
)
_OPEN_MONTH = re.compile(r"\b(before|prior\s+to|until|after|since|from|by)\s+$", re.IGNORECASE)
_MONTH_YEAR = re.compile(rf"\b{_MONTH}\s+20\d\d\b")
_WORD = re.compile(r"\w+(?:['’]\w+)*")
_TOKEN = re.compile(
    r"\d{1,3}(?:,\d{3})+|\w+(?:['’.:/\-]\w+)*"
)  # "3:29", "zoom.us" and "a-1.jpg" stay whole
_CLOCK_LEAD = re.compile(
    r"(?:\b(?:at|between|from)\s+)?(?:\b(?:about|approximately|around|roughly)\s+)?$", re.IGNORECASE
)
_COUNTS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7}
_COUNTS |= {str(n): n for n in range(1, 11)}
_OFFSET = re.compile(  # what may stand right before "after March 5"
    r"\b(?:(?P<one>(?:the|a|one)\s+day)|(?P<n>\w+)\s+days|(?:\w+\s+)?(?:seconds?|minutes?|hours?|"
    r"mornings?|evenings?|nights?|weeks?|months?|years?|shortly|soon|long|just|right))\s+$",
    re.IGNORECASE,
)
_NAME_TAIL = re.compile(r"[\"”]?\s*\(?\s*(?:user\s+id|username|id\s+\d)", re.IGNORECASE)
_NAME_LEAD = re.compile(
    r"\b(?:contacts?|users?|accounts?|usernames?|handles?|names?|named|displayed\s+as|"
    r"saved\s+as|under|called|with|as|number|code)\s*[\"“]?$",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class Shown:
    """What the finder looked for and what it found, for one claim. Never a verdict."""

    looked_for: tuple[tuple[str, tuple[str, ...]], ...]  # ("Time", ("July 26, 2024 at 4:45 p.m.",))
    not_used: tuple[str, ...]  # the claim's other words, in its order
    record_ids: tuple[str, ...]
    copies: int  # rows left out as another stored copy of one shown
    source_ids: tuple[str, ...]  # the files searched
    searched: bool = True  # False when the claim gave nothing that could pick a record
    namesakes: tuple[tuple[str, str, str], ...] = ()  # (in the claim, account name, account id)
    quotes_missed: tuple[str, ...] = ()  # quoted words no message searched holds word for word


@dataclass
class _Item:
    id: str
    source_id: str
    kind: str  # 'call' or 'message'
    app: str
    ts: datetime | None
    direction: str
    text: str
    accounts: frozenset[str]
    files: tuple[tuple[str, str], ...] = ()  # (mime type, file name)
    words: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class _Side:
    """What many rows share: one conversation's rows from one sender on one app."""

    kind: str
    source_id: str
    app: str
    direction: str
    named: frozenset[str]  # the accounts the row itself names
    thread: str | None  # its conversation, whose other members count too


# (start, end, zone, as written): wall clock, end exclusive, an open end None
_Span = tuple[datetime | None, datetime | None, str | None, str]


@dataclass
class _Reading:
    text: str
    used: list[tuple[int, int]] = field(default_factory=list)
    devices: dict[str, str] = field(default_factory=dict)  # device id -> as written
    parties: list[tuple[str, set[str], set[str]]] = field(default_factory=list)
    # (as written, account ids, device ids whose confirmed owner this is)
    people: list[tuple[str, set[str], str]] = field(default_factory=list)
    # (as written, every name of that person in lower case, person id)
    names: set[str] = field(default_factory=set)  # contact names and ids the claim writes
    apps: dict[str, str] = field(default_factory=dict)  # app -> as written
    kinds: set[str] = field(default_factory=set)
    contents: set[str] = field(default_factory=set)
    kind_words: list[str] = field(default_factory=list)
    quotes: list[str] = field(default_factory=list)
    moments: list[tuple[datetime, str | None, str]] = field(default_factory=list)
    spans: list[_Span] = field(default_factory=list)
    # a run of a day's hours, inside a span: "between 4:06 and 4:57 p.m."
    ranges: list[_Span] = field(default_factory=list)
    no_apps: list[str] = field(default_factory=list)  # apps no record of the case is under
    files: list[str] = field(default_factory=list)  # file names, as written
    direction: str = ""  # "incoming", "outgoing" or "missed", when the claim writes one of them
    only: bool = False
    ordinal: bool = False
    no_number: bool = False  # a number no account or contact of the case writes
    not_used: list[str] = field(default_factory=list)

    def free(self, s: int, e: int) -> bool:
        return not any(a < e and s < b for a, b in self.used)

    def bare(self) -> str:
        """The claim with every part already read blanked out, positions kept."""
        out = self.text
        for a, b in self.used:
            out = out[:a] + " " * (b - a) + out[b:]
        return out


def _words(text: str) -> list[str]:
    return [w.replace("’", "'").lower() for w in _WORD.findall(text)]


def _ten(text: str | None) -> str | None:
    """The ten digits of a North American number, however it is written; None for anything
    else. A lookup key for rows to show, never a statement that two accounts are one."""
    head = (text or "").removesuffix("@s.whatsapp.net")
    if not re.fullmatch(r"[+()\d\s.\-]+", head):
        return None
    digits = re.sub(r"\D", "", head)
    if len(digits) == 11 and digits[0] == "1":
        digits = digits[1:]
    return digits if len(digits) == 10 and digits.isascii() else None


def _days_beside(m: re.Match[str], st: stated.StatedTime) -> tuple[datetime, datetime] | None:
    """The one day "the day after March 5" or "two days before March 5" names."""
    n = 1 if m.group("one") else _COUNTS.get((m.group("n") or "").lower())
    if n is None or (edge := st.start or st.end) is None or edge.time() != time(0, 0):
        return None
    day = edge + timedelta(days=n - 1) if st.start else edge - timedelta(days=n)
    return day, day + timedelta(days=1)


def _next_month(day: datetime) -> datetime:
    return (day + timedelta(days=32)).replace(day=1)


def _long_enough(name: str) -> bool:
    """One character names nobody; the claim's own quotation marks decide for the short ones."""
    return len(name.strip()) >= (3 if name.strip().isdigit() else 2)


def _spans_of(name: str, text: str) -> Iterator[tuple[int, int]]:
    if name in text:
        for m in re.finditer(rf"(?<!\w){re.escape(name)}(?!\w)", text):
            yield m.span()


def _quote_fit(quote: list[str], words: list[str]) -> float:
    """The share of the quoted words found in order in the closest run of a message."""
    if not quote or not words:
        return 0.0
    have = Counter(words)
    if sum(min(n, have[w]) for w, n in Counter(quote).items()) < QUOTE_FIT * len(quote):
        return 0.0
    best, n = 0.0, len(quote)
    for i in range(max(1, len(words) - n + 1)):
        run = words[i : i + n]
        same = sum(
            b.size for b in SequenceMatcher(None, quote, run, autojunk=False).get_matching_blocks()
        )
        best = max(best, 2 * same / (n + len(run)))
        if best == 1.0:
            break
    return best


class Rows:
    """Every message and call of a case, in the shape the finder goes through. It holds only
    what the messages, calls, conversations, recipients and attachments tables say: names,
    links, ownership and time zones are read again for every claim."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self.stamp = _stamp(conn)
        self.ids: list[str] = []
        self.side: list[int] = []  # index into sides
        self.times: list[datetime | None] = []
        self.micros: list[int | None] = []  # the same time, as whole microseconds
        self.bodies: list[str] = []
        self.sides: list[_Side] = []
        self.members: dict[str, set[str]] = defaultdict(set)  # conversation -> its accounts
        self.files: dict[int, tuple[tuple[str, str], ...]] = {}
        sides: dict[tuple, int] = {}
        sent_to: dict[str, tuple[str, ...]] = {}
        for mid, aid in conn.execute("SELECT message_id, account_id FROM message_recipients"):
            sent_to[mid] = (*sent_to[mid], aid) if mid in sent_to else (aid,)

        def add(rid: str, key: tuple, ts: str | None, body: str) -> bool:
            n = sides.get(key)
            if new := n is None:
                kind, source_id, app, direction, sender, to, tid = key
                n = sides[key] = len(self.sides)
                named = frozenset(x for x in (sender, *to) if x)
                self.sides.append(_Side(kind, source_id, app, direction, named, tid))
            at = parse_utc(ts)
            self.ids.append(rid)
            self.side.append(n)
            self.times.append(at)
            self.micros.append(None if at is None else (at - _EPOCH) // _MICRO)
            self.bodies.append(body)
            return new

        for mid, sid, app, tid, sender, direction, ts, body in conn.execute(
            "SELECT m.id, m.source_id, t.app, m.thread_id, m.sender_account_id, m.direction,"
            " m.ts_utc, m.body FROM messages m JOIN threads t ON t.id = m.thread_id"
        ):
            to = sent_to.get(mid, ())
            if add(mid, ("message", sid, app, direction, sender, to, tid), ts, body or ""):
                self.members[tid].update(to if sender is None else (sender, *to))
        self.messages = len(self.ids)
        for cid, sid, app, a, b, direction, ts in conn.execute(
            "SELECT id, source_id, app, from_account_id, to_account_id, direction, ts_utc"
            " FROM calls"
        ):
            add(cid, ("call", sid, app, direction, a, (b,), None), ts, "")
        self.blank = {n for n in range(self.messages) if not self.bodies[n].strip()}
        # the text of every message in one string: a word is looked for once, not per message
        folded = [_fold(x) for x in self.bodies[: self.messages]]
        self.text = "\n".join(folded)
        self.starts = [0, *accumulate(len(x) + 1 for x in folded)]
        named: dict[str, list[tuple[str, str]]] = defaultdict(list)
        for mid, name, mime in conn.execute(
            "SELECT message_id, file_name, mime_type FROM attachments"
            " WHERE message_id IS NOT NULL ORDER BY id"
        ):
            named[mid].append(((mime or "").lower(), name or ""))
        if named:
            self.files = {
                n: tuple(named[mid])
                for n, mid in enumerate(self.ids[: self.messages])
                if mid in named
            }

    def holding(self, part: str) -> set[int]:
        """The messages whose text holds these characters, in any case."""
        part, found, at = _fold(part), set(), 0
        while part and (at := self.text.find(part, at)) >= 0:
            n = bisect_right(self.starts, at) - 1
            found.add(n)
            at = self.starts[n + 1]
        return found


def _fold(text: str) -> str:
    """As _words writes a word, and with the one letter whose small form turns on its place."""
    return text.replace("’", "'").lower().replace("ς", "σ")


def _stamp(conn: sqlite3.Connection) -> tuple:
    """Changes when a file is added or removed or any row Rows holds is written again."""
    return (
        *conn.execute("SELECT id, sha256, imported_at_utc FROM sources ORDER BY id"),
        *(
            conn.execute(f"SELECT count(*), max(rowid), {sums} FROM {table}").fetchone()  # noqa: S608
            for table, sums in (
                ("messages", "total(length(body)), total(julianday(ts_utc))"),
                ("calls", "total(julianday(ts_utc)), total(length(direction))"),
                ("threads", "total(length(app))"),
                ("message_recipients", "total(length(account_id))"),
                ("attachments", "total(length(file_name))"),
            )
        ),
    )


class Kept:
    """The rows of the one open case, kept between pages so a large phone is read once. Read
    again when the case or any of its rows changes; dropped when the case is closed or locked."""

    def __init__(self) -> None:
        self._held: tuple[str, Rows] | None = None

    def rows(self, conn: sqlite3.Connection) -> Rows:
        path = next((r[2] for r in conn.execute("PRAGMA database_list") if r[1] == "main"), "")
        held = self._held
        if held and path and held[0] == path and held[1].stamp == _stamp(conn):
            return held[1]
        self._held = None
        rows = Rows(conn)
        if path:
            self._held = (path, rows)
        return rows

    def forget(self) -> None:
        self._held = None


class Finder:
    """The case's records, for any number of claims. Read-only."""

    def __init__(self, conn: sqlite3.Connection, rows: Rows | None = None) -> None:
        self.conn = conn
        self.data = CaseData(conn)
        self.owner_of = {
            did: pid for _, did, pid, status in self.data.stipulations if status == "confirmed"
        }
        self.by_number: dict[str, set[str]] = defaultdict(set)
        self.by_name: dict[str, set[str]] = defaultdict(set)
        self.by_key: dict[Key, set[str]] = defaultdict(set)
        for a in self.data.accounts.values():
            self.by_key[a.key].add(a.id)
            if number := _ten(a.identifier):
                self.by_number[number].add(a.id)
            local = (a.identifier or "").removesuffix("@talk.kik.com")
            for name in dict.fromkeys((a.identifier, a.display_name, local)):
                if name and _long_enough(name):
                    self.by_name[name.strip()].add(a.id)
        self.contacts = list(
            conn.execute("SELECT id, source_id, name, identifier FROM contacts ORDER BY id")
        )
        self.rows = rows if rows is not None else Rows(conn)
        self.apps = sorted({side.app for side in self.rows.sides})
        # each side's accounts: a row that names no recipient still sits in a conversation, so
        # its other members count. Worked out here, since whose account it is can change
        accounts = self.data.accounts
        others = {
            tid: frozenset(a for a in ids if a in accounts and not accounts[a].is_owner)
            for tid, ids in self.rows.members.items()
        }
        self.protos = [
            _Item(
                "",
                x.source_id,
                x.kind,
                x.app,
                None,
                x.direction,
                "",
                x.named | others.get(x.thread or "", frozenset()),
            )
            for x in self.rows.sides
        ]

    def _item(self, n: int) -> _Item:
        """Row n, whole."""
        body = self.rows.bodies[n]
        return replace(
            self.protos[self.rows.side[n]],
            id=self.rows.ids[n],
            ts=self.rows.times[n],
            text=body,
            files=self.rows.files.get(n, ()),
            words=_words(body),
        )

    # -- reading the claim

    def read(self, claim: Claim) -> _Reading:
        r = _Reading(claim.text)
        names = self._names_written(claim.text)
        for x in stated.quotes(claim.text):
            inner = x.text.strip(" .,")
            if any(s >= x.start and e <= x.end for s, e, _ in names if inner == claim.text[s:e]):
                continue  # a name in quotation marks is a party, not a message's words
            if (
                len(_words(x.text)) <= 4
                and not re.search(r"[.!?]$", x.text)
                and (
                    _NAME_LEAD.search(claim.text[: x.start])
                    or _NAME_TAIL.match(claim.text[x.end :])
                )
            ):
                continue  # 'the contact "ma"': a name the case does not hold
            r.quotes.append(x.text)
            r.used.append((x.start, x.end))
        # 'wrote "Want to meet me there?", "there" meant ...': the word is the longer quote's
        whole = [x for x in r.quotes if len(_words(x)) > 1]
        r.quotes = [
            x
            for x in r.quotes
            if not any(x != w and set(_words(x)) <= set(_words(w)) for w in whole)
        ] or r.quotes
        for m in _FILE_NAME.finditer(r.bare()):
            r.files.append(m.group())
            r.kinds.add("message")
            r.used.append(m.span())
        self._phones(r)
        self._people(r)
        self._numbers(r)
        self._names(r, names)
        self._times(r, claim)
        self._apps(r)
        for kind, what, rx in _KIND_RES:
            for m in rx.finditer(r.bare()):
                if what == "video" and re.match(r"\s+calls?\b", r.text[m.end() :], re.IGNORECASE):
                    continue  # "a video call": no call record says video, so the word is named
                (r.contents if kind == CONTENT else r.kinds).add(what)
                r.kind_words.append(what)
                r.used.append(m.span())
        if r.contents or r.quotes:
            r.kinds.add("message")
            if r.quotes:
                r.kinds.discard("call")  # "asked to call": a quoted message is the record
        ways = list(_DIRECTION.finditer(r.bare()))
        if len({w.group().lower() for w in ways}) == 1:
            r.direction = ways[0].group().lower()
            r.used += [w.span() for w in ways]
        r.only = bool(
            re.search(r"\bonly\s+(?:through|on|over|by|via|using|in)\b", r.bare(), re.IGNORECASE)
        )
        r.ordinal = bool(_ORDINAL.search(r.bare()))
        r.not_used = self._left(r)
        return r

    def _names_written(self, text: str) -> list[tuple[int, int, str]]:
        """Every account or contact name or id the claim writes, the longest where two overlap."""
        apps = {a.lower() for a in self.data_apps()}
        apps |= {w.lower() for a in apps for w in APP_ALIASES.get(a, ())}
        every = set(self.by_name) | {
            x.strip()
            for _, _, name, ident in self.contacts
            for x in (name, ident)
            if x and _long_enough(x)
        }
        found = [
            (s, e, n)
            for n in every
            if n.lower() not in apps and not _APP_WORD.fullmatch(n) and any(map(str.isalnum, n))
            for s, e in _spans_of(n, text)
            # one ordinary word at the start of the claim, or in lower case, is likely that word
            if (text[:s][-1:] in _QUOTE_MARKS and text[e:].lstrip(".,")[:1] in _QUOTE_MARKS)
            or len(n) >= (3 if n.isdigit() else LEAST_NAME)
            and (
                any(c in n for c in " @_")
                or (any(c.isdigit() for c in n) and len(n) >= LEAST_NAME)
                or (s > 0 and not n.islower() and not n.isdigit())
                or _NAME_LEAD.search(text[:s])
            )
        ]
        return sorted(
            f
            for f in found
            if not any(o[0] <= f[0] and f[1] <= o[1] and o[:2] != f[:2] for o in found)
        )

    def data_apps(self) -> set[str]:
        return {a.app for a in self.data.accounts.values()}

    def _phones(self, r: _Reading) -> None:
        text = r.bare()
        named = device_names.logged_names(self.conn)
        found = []
        for did, label in self.conn.execute("SELECT id, label FROM devices ORDER BY id"):
            for form in [*named.get(did, []), *([label] if label else [])]:
                bare = re.sub(r"^the\s+", "", form, flags=re.IGNORECASE)
                found += [(s, e, did) for s, e in _spans_of(bare, text) if len(bare) > 2]
        for s, e, did in found:
            if any(o[:2] != (s, e) and o[0] <= s and e <= o[1] for o in found):
                continue
            if len({d for a, b, d in found if (a, b) == (s, e)}) > 1:
                continue  # two phones by one name: neither is picked, and the words are named
            r.devices.setdefault(did, r.text[s:e])
            r.used.append((s, e))

    def _people(self, r: _Reading) -> None:
        text = r.bare()
        found: list[tuple[int, int, str]] = []
        names = person_names(self.conn)
        for pid, (full, aliases) in names.items():
            for form in dict.fromkeys(x for x in (full, *aliases) if x and x.strip()):
                found += [(s, e, pid) for s, e in either_spans(form, text)]
            last = (full or "").split()[-1:]
            if last and len(last[0]) >= LEAST_NAME:
                found += [(s, e, pid) for s, e in _spans_of(last[0], text)]
                found += [(s, e, pid) for s, e in _spans_of(last[0].upper(), text)]
        for s, e, pid in sorted(set(found)):
            if any((a, b) != (s, e) and a <= s and e <= b for a, b, _ in found):
                continue
            if len({p for a, b, p in found if (a, b) == (s, e)}) > 1:
                continue
            ids = self.data.account_ids(person_party(self.data, pid).keys)
            phones = {d for d, p in self.owner_of.items() if p == pid}
            self._party(r, s, e, ids, phones)
            full, aliases = names[pid]
            forms = {f.lower() for f in (full, *aliases, *(full or "").split()) if f and len(f) > 1}
            r.people.append((r.text[s:e], forms, pid))

    def _numbers(self, r: _Reading) -> None:
        for ident, s, e in account_names.written(self.conn, r.bare()):
            self._party(r, s, e, set(account_names.holders(self.conn, ident)))
        for m in _NUMBER.finditer(r.bare()):
            if number := _ten(m.group().strip()):
                s = m.end() - len(m.group().lstrip())
                holders = set(self.by_number.get(number, ()))
                self._party(r, s, m.end(), holders)
                held = {i for _, _, _, i in self.contacts if _ten(i) == number}
                r.no_number |= not holders and not held
                r.names |= held | ({r.text[s : m.end()]} if held else set())

    def _names(self, r: _Reading, names: list[tuple[int, int, str]]) -> None:
        for s, e, name in names:
            if not r.free(s, e):
                continue
            r.names.add(name)
            self._party(r, s, e, set(self.by_name.get(name, ())))

    def _party(
        self, r: _Reading, s: int, e: int, ids: set[str], phones: set[str] | None = None
    ) -> None:
        """One party as the claim writes it. A number the claim gives beside a person who holds
        it ("SUBJECT-2's number, (919) ...") is that party written twice, not two."""
        r.used.append((s, e))
        numbers = {n for a in ids if (n := _ten(self.data.accounts[a].identifier))}
        ids = ids | {a for n in numbers for a in self.by_number[n]}
        # a number that is a phone's own account is that phone's owner, as the checks read it
        phones = (phones or set()) | {
            d for a in ids if (d := self.data.accounts[a].device_id) is not None
        }
        for n, (written, theirs, owned) in enumerate(r.parties):
            if (ids & theirs) or (phones and phones & owned) or written == r.text[s:e]:
                words = written if r.text[s:e] in written else f"{written} / {r.text[s:e]}"
                r.parties[n] = (words, theirs | ids, owned | phones)
                return
        r.parties.append((r.text[s:e], ids, phones))

    def _times(self, r: _Reading, claim: Claim) -> None:
        text = r.text
        para = whole_text(self.conn, claim.paragraph_id) or text
        years = {int(y) for y in re.findall(r"\b(20\d\d)\b", para)}
        for st in stated.read_paragraph(claim.paragraph_id, 0, 0, None, text, years):
            if not st.compared or not r.free(st.start_i, st.end_i):
                continue
            if st.kind == "open" and (beside := _OFFSET.search(text[: st.start_i])):
                if (span := _days_beside(beside, st)) is not None:
                    at = beside.start()
                    r.spans.append((*span, st.zone, " ".join(text[at : st.end_i].split())))
                    r.used.append((at, st.end_i))
                continue  # "an hour after X", "weeks before X": not read, so it is named
            lead = _CLOCK_LEAD.search(text[: st.start_i]) if st.kind == "moment" else None
            r.used.append((lead.start() if lead else st.start_i, st.end_i))
            words = " ".join(text[slice(*r.used[-1])].split())
            most = timedelta(minutes=2 * stated.ABOUT_MINUTES if st.approx else 0)
            if (
                st.kind == "moment"
                and st.start
                and st.end
                and st.end - st.start > most + timedelta(minutes=1)
            ):
                r.ranges.append((st.start, st.end, st.zone, words))
            elif st.kind == "moment" and st.start is not None:
                mid = st.start + (st.end - st.start) / 2 if st.end else st.start
                r.moments.append((mid, st.zone, words))
            else:
                r.spans.append((st.start, st.end, st.zone, st.text))
        self._clocks(r)
        if r.moments or r.spans or r.ranges:
            return
        for run in _MONTH_RUN.finditer(r.bare()):  # "October and November 2022"
            months = re.findall(rf"({_MONTH})(?:\s+(20\d\d))?", run.group())
            if not (year := months[-1][1]):
                continue
            first = datetime.strptime(f"{months[0][0]} {months[0][1] or year}", "%B %Y")
            last = datetime.strptime(f"{months[-1][0]} {year}", "%B %Y")
            if first < last:
                r.spans.append((first, _next_month(last), None, " ".join(run.group().split())))
                r.used.append(run.span())
        if r.spans:
            return
        month = list(_MONTH_YEAR.finditer(r.bare()))
        if len(month) != 1:
            years = list(re.finditer(r"\b[Ii]n\s+(20\d\d)\b", r.bare()))
            if not month and len(years) == 1:
                y = int(years[0].group(1))
                r.spans.append((datetime(y, 1, 1), datetime(y + 1, 1, 1), None, str(y)))
                r.used.append(years[0].span())
            return
        m = month[0]
        start = datetime.strptime(" ".join(m.group().split()), "%B %Y")
        end = _next_month(start)
        lead = _OPEN_MONTH.search(text[: m.start()])
        word = " ".join(lead.group(1).lower().split()) if lead else ""
        if word == "by":
            return  # up to and including, or before: not read
        if word in ("before", "prior to", "until"):
            span = (None, start)
        elif word == "after":
            span = (end, None)
        elif word in ("since", "from"):
            span = (start, None)
        else:
            span = (start, end)
        at = lead.start() if lead else m.start()
        r.spans.append((*span, None, " ".join(text[at : m.end()].split())))
        r.used.append((at, m.end()))

    def _clocks(self, r: _Reading) -> None:
        """Times of day written apart from the claim's one date ("On April 30, 2023, between
        4:06 and 4:57 p.m."), read on that date. With two dates, or none, they are left."""
        days = {m.date() for m, _, _ in r.moments}
        whole = [x for x in r.spans if x[0] and x[1] and x[1] - x[0] == timedelta(days=1)]
        days |= {x[0].date() for x in whole if x[0]}
        if len(days) != 1 or len(whole) != len(r.spans):
            return
        day = days.pop()
        zones = {z for _, z, _ in r.moments if z}
        for s, e, at, end_at, zone in stated.clock_times(r.text):
            if not r.free(s, e):
                continue
            lead = _CLOCK_LEAD.search(r.text[:s])
            s = lead.start() if lead else s
            zone = zone or (next(iter(zones)) if len(zones) == 1 else None)
            start = datetime.combine(day, at)
            words = " ".join(r.text[s:e].split())
            if end_at is None:
                r.moments.append((start + timedelta(seconds=30), zone, words))
            else:
                end = datetime.combine(day, end_at) + timedelta(minutes=1)
                end += timedelta(days=1) if end <= start else timedelta(0)
                r.ranges.append((start, end, zone, words))
            r.used.append((s, e))

    def _apps(self, r: _Reading) -> None:
        for app in self.apps:
            if app.lower() in _PHONE_ITSELF:
                continue
            words = [app, *(w for w in APP_ALIASES.get(app.lower(), ()) if w not in _NOT_AN_APP)]
            for w in sorted(words, key=len, reverse=True):
                # an app named by an ordinary word ("Line", "Signal") needs its capitals
                forms = f"{re.escape(w)}|{re.escape(w.upper())}"
                plain = _APP_CAPITALS.fullmatch(w)
                rx = re.compile(
                    rf"(?<![\w.\-@])(?:{forms})(?![\w\-@]|\.\w)", 0 if plain else re.IGNORECASE
                )
                for m in rx.finditer(r.bare()):
                    r.apps.setdefault(app, r.text[m.start() : m.end()])
                    if re.search(r"message|sms|mms", m.group(), re.IGNORECASE):
                        r.kinds.add("message")
                        r.kind_words.append("message")
                    r.used.append(m.span())
        for m in _APP_WORD.finditer(r.bare()):
            word = r.text[m.start() : m.end()]
            wider = [a for a in self.apps if word.lower() in a.lower() or a.lower() in word.lower()]
            for app in wider:  # "Facebook" where the case holds "Facebook Messenger"
                r.apps.setdefault(app, word)
            if not wider:
                r.no_apps.append(word)
            r.used.append(m.span())

    def _left(self, r: _Reading) -> list[str]:
        """The claim's words nothing above used, neighbours kept together, in the claim's order.
        A plain word stays inside a run but never makes one."""
        bare = r.bare()
        runs: list[list[re.Match[str]]] = []
        for m in _TOKEN.finditer(bare):
            word = m.group().lower().replace("’", "'")
            if word in ("s", "'s"):
                continue
            joined = runs and not re.search(r"[^\s]", r.text[runs[-1][-1].end() : m.start()])
            if joined:
                runs[-1].append(m)
            else:
                runs.append([m])
        out = []
        for run in runs:
            while run and run[0].group().lower() in _PLAIN:
                run.pop(0)
            while run and run[-1].group().lower() in _PLAIN:
                run.pop()
            if run:
                out.append(" ".join(r.text[run[0].start() : run[-1].end()].split()))
        return list(dict.fromkeys(out))

    # -- finding records

    def find(self, claim: Claim) -> Shown:
        r = self.read(claim)
        sources = self._sources(r)
        contacts = self._contacts(r, sources)
        lex = {
            w
            for run in r.not_used
            for w in _words(run)
            if len(w) > 2 and w not in _PLAIN and w not in _WHEN and not w.isdigit()
        }
        quotes = [_words(x) for x in r.quotes]
        fit = self._fits(r, quotes, lex, sources) if self._specific(r) else {}
        micros, ids = self.rows.micros, self.rows.ids

        def best(found: Iterable[int]) -> list[_Item]:
            def key(n: int) -> tuple:
                at = micros[n]
                return (-round(fit[n], 3), _LAST if at is None else at, ids[n])

            return [self._item(n) for n in nsmallest(SHOWN * 8, found, key=key)]

        # nothing close: whatever still holds to the claim's people, kind and app, or its day
        # and on an app where the claim's person has no account tied to them, that app's records
        side = self.rows.side
        ranked = best(n for n, f in fit.items() if f >= LEAST_FIT)
        if not ranked:
            ranked = best(self._anchored(r, fit))
        if not ranked and r.apps:
            fine = {x for x, i in enumerate(self.protos) if i.app in r.apps and self._kind(r, i)}
            ranked = best(n for n in fit if side[n] in fine)
        kept = self._kept_places(r, sources)
        if r.no_number and not (r.quotes or r.moments or r.spans or r.ranges or r.files):
            ranked = kept = []  # the claim's other names alone would only bring up other people
        shown, copies = _once(ranked, SHOWN - len(contacts))
        extra = [i for i in kept if all(not _same_item(i, s) for s in shown)]
        room = SHOWN - len(contacts)
        shown = [*shown[: max(room - len(extra), 0)], *extra][:room]
        if not shown and not contacts:
            contacts = self._contacts(r, sources, any_kind=True)
        shown.sort(key=lambda i: (i.ts is None, i.ts, i.id))
        looked = [
            ("Phone", tuple(dict.fromkeys(r.devices.values()))),
            (
                "Party",
                tuple(
                    f"{p}{self._no_app_account(r, p, ids)}"
                    if ids or phones
                    else f"{p} (a saved contact; no account in this case)"
                    if any(n in p.split(" / ") for n in r.names)
                    else f"{p} (tied to no account in this case)"
                    for p, ids, phones in r.parties
                ),
            ),
            (
                "App",
                (
                    *dict.fromkeys(r.apps.values()),
                    *(
                        f"{a} (no message or call in this case is filed under this app)"
                        for a in dict.fromkeys(r.no_apps)
                    ),
                ),
            ),
            ("Time", tuple(dict.fromkeys(t[-1] for t in (*r.spans, *r.moments, *r.ranges)))),
            ("Words", tuple(r.quotes)),
            ("File", tuple(dict.fromkeys(r.files))),
            ("Direction", (r.direction,) if r.direction else ()),
            ("Kind of record", tuple(dict.fromkeys(r.kind_words))),
        ]
        return Shown(
            tuple((k, v) for k, v in looked if v),
            tuple(r.not_used),
            (*contacts, *(i.id for i in shown)),
            copies,
            tuple(s for s in self.data.sources if s in sources),
            self._specific(r) or bool(contacts),
            self._namesakes(r, shown),
            tuple(
                x
                for x, words in zip(r.quotes, quotes, strict=True)
                if len(words) > 1 and 1.0 not in self._quoted(words, sources).values()
            ),
        )

    def _namesakes(self, r: _Reading, shown: list[_Item]) -> tuple[tuple[str, str, str], ...]:
        """Accounts in the records shown that carry a name of one of the claim's people and are
        not tied to that person: (as the claim writes them, the account's name, its id). Two
        contacts may both be "Dez"; the panel says so and never picks."""
        out = []
        for written, forms, pid in r.people:
            theirs = self.data.account_ids(person_party(self.data, pid).keys)
            theirs |= {a for a in self.data.accounts if self._owner(a) == pid}
            numbers = {_ten(self.data.accounts[a].identifier) for a in theirs} - {None}
            for aid in sorted({a for i in shown for a in i.accounts} - theirs):
                acc = self.data.accounts.get(aid)
                name = (acc.display_name or "").strip() if acc else ""
                if acc and name.lower() in forms and _ten(acc.identifier) not in numbers:
                    out.append((written, name, acc.identifier or ""))
        return tuple(dict.fromkeys(out))

    def _no_app_account(self, r: _Reading, written: str, ids: set[str]) -> str:
        """Said beside a person who has accounts, but none on an app the claim names."""
        if not any(p in written.split(" / ") for p, _, _ in r.people):
            return ""
        without = [
            word
            for app, word in r.apps.items()
            if not any(self.data.accounts[a].app == app for a in ids)
        ]
        return (
            f" (no {' or '.join(without)} account is tied to them in this case)" if without else ""
        )

    def _owner(self, account_id: str) -> str | None:
        return self.owner_of.get(self.data.accounts[account_id].device_id or "")

    def _whole_phone(self, r: _Reading) -> bool:
        """The claim names a phone or its owner and nobody on the other side, so every record of
        that phone is one of "ORLOV's Telegram messages"."""
        owned = bool(r.devices) or any(phones for _, _, phones in r.parties)
        return owned and not self._with_someone(r)

    @staticmethod
    def _with_someone(r: _Reading) -> bool:
        """The claim gives another side: a party that owns none of the phones, or two owners."""
        known = [phones for _, ids, phones in r.parties if ids or phones]
        return len(known) > 1 or any(not phones for phones in known)

    def _anchored(self, r: _Reading, among: Iterable[int]) -> list[int]:
        def held(item: _Item) -> bool | None:
            """Whether every row of a side counts; None when its time decides."""
            if not self._kind(r, item) or (r.apps and item.app not in r.apps):
                return False
            if self._others(r, item) or (self._whole_phone(r) and self._on(r, item)):
                return bool(r.kinds or r.apps or self._others(r, item))
            return None if not r.parties else False

        sides = [held(i) for i in self.protos]
        near = self._near(r)
        away = self._away(r.spans or r.ranges)
        side, micros = self.rows.side, self.rows.micros

        def timed(n: int) -> bool:
            # nothing names a person or phone: the same day, or the claim's own span
            at, source_id = micros[n], self.protos[side[n]].source_id
            if at is None:
                return False
            return any(o < 86400 for o in near(source_id, at)) or away(source_id, at) == 0

        return [n for n in among if (h := sides[side[n]]) or (h is None and timed(n))]

    def _on(self, r: _Reading, item: _Item) -> bool:
        info = self.data.sources.get(item.source_id)
        here = set(info.device_ids) if info else set()
        return bool(here & (set(r.devices) | {d for _, _, phones in r.parties for d in phones}))

    def _specific(self, r: _Reading) -> bool:
        """Something that can pick a record: a time, quoted words, a file, someone on the other
        side, or a phone or its owner with a kind of record or an app."""
        return bool(
            r.quotes
            or r.moments
            or r.spans
            or r.ranges
            or r.files
            or self._with_someone(r)
            or (self._whole_phone(r) and (r.kinds or r.apps))
        )

    def _sources(self, r: _Reading) -> set[str]:
        """The files of the phones the claim names; every extraction when it names none, since
        the record may be on a phone the claim does not mention."""
        return set(self.data.sources_for(set(r.devices)))

    def _hits(self, r: _Reading, item: _Item) -> int:
        """How many of the claim's parties a record names. The owner of the phone it is on is on
        every record of that phone."""
        info = self.data.sources.get(item.source_id)
        here = set(info.device_ids) if info else set()
        return sum(1 for _, ids, phones in r.parties if ids & item.accounts or phones & here)

    def _others(self, r: _Reading, item: _Item) -> int:
        """The same, leaving out the owner of the phone the record is on."""
        info = self.data.sources.get(item.source_id)
        here = set(info.device_ids) if info else set()
        return sum(1 for _, ids, phones in r.parties if not phones & here and ids & item.accounts)

    def _at(self, wall: datetime, zone: str | None, source_id: str) -> datetime:
        tz = ZoneInfo(zone) if zone else self.data.tz_for(source_id) or UTC
        return wall.replace(tzinfo=tz).astimezone(UTC)

    def _near(self, r: _Reading) -> Callable[[str, int], list[float]]:
        """Seconds between a time on one source and each moment the claim states."""
        at = {
            sid: [(self._at(m, z, sid) - _EPOCH) // _MICRO for m, z, _ in r.moments]
            for sid in {x.source_id for x in self.rows.sides}
        }
        return lambda source_id, us: [abs(us - m) / 10**6 for m in at[source_id]]

    def _reach(self, r: _Reading) -> dict[str, tuple[int, int]]:
        """On each source, the times that can count as near a moment the claim states: up to
        the longest step _step reads. A row outside them is only "far"."""
        most = (31 * 86400 + A_STEP) * 10**6
        out = {}
        for sid in {x.source_id for x in self.rows.sides}:
            at = [(self._at(m, z, sid) - _EPOCH) // _MICRO for m, z, _ in r.moments]
            out[sid] = (min(at) - most, max(at) + most) if at else (0, 0)
        return out

    def _away(self, spans: list[_Span]) -> Callable[[str, int], float]:
        """Days between a time on one source and the closest of the claim's spans; 0 inside."""
        ends = {
            sid: [
                (
                    (self._at(start, zone, sid) - _EPOCH) // _MICRO if start else None,
                    (self._at(end, zone, sid) - _EPOCH) // _MICRO if end else None,
                )
                for start, end, zone, _ in spans
            ]
            for sid in {x.source_id for x in self.rows.sides}
        }

        def away(source_id: str, us: int) -> float:
            least = float("inf")
            for a, b in ends[source_id]:
                if a is not None and us < a:
                    days = (a - us) / 10**6 / 86400
                elif b is not None and us > b - 10**6:
                    days = ((us - b) / 10**6 + 1) / 86400
                else:
                    return 0.0
                if days < least:
                    least = days
            return least

        return away

    def _kind(self, r: _Reading, item: _Item) -> bool:
        kinds = r.kinds & {"call", "message"}
        return not kinds or item.kind in kinds

    def _quoted(self, quote: list[str], sources: set[str]) -> dict[int, float]:
        """How well each message holds the quoted words, for those that hold enough of them."""
        # a message may miss a share of the words, so it holds one of any few more than that
        least = int(len(quote) - QUOTE_FIT * len(quote) + 1e-9) + 1
        may = set().union(
            *(self.rows.holding(w) for w in sorted(quote, key=len, reverse=True)[:least])
        )
        fits = {
            n: _quote_fit(quote, _words(self.rows.bodies[n]))
            for n in may
            if self.protos[self.rows.side[n]].source_id in sources
        }
        return {n: f for n, f in fits.items() if f}

    def _common(self, word: str) -> tuple[set[int], int]:
        """The messages that hold a word, and how many do."""
        held = {n for n in self.rows.holding(word) if word in _words(self.rows.bodies[n])}
        return held, len(held)

    def _fits(
        self, r: _Reading, quotes: list[list[str]], lex: set[str], sources: set[str]
    ) -> dict[int, float]:
        """How close each row of these sources is to what the claim names, by row number.

        What a side fixes (kind, people, app, direction) is worked out once per side, what the
        words and files fix only for the rows that hold them, and the time for every row."""
        rows = self.rows
        words: dict[int, float] = {}  # from the quotes: the first one that fits
        for quote in quotes:
            for n, f in self._quoted(quote, sources).items():
                if n not in words and (f == 1.0 or (f >= QUOTE_FIT and len(quote) >= 2)):
                    words[n] = 6 * f if len(quote) >= 2 else 4
        wanted = {f.lower() for f in r.files}
        filed = {n for n, fs in rows.files.items() if any(x.lower() in wanted for _, x in fs)}
        last: dict[int, float] = defaultdict(float)  # contents and the claim's other words
        links = rows.holding("http") if "link" in r.contents else set()
        for n in links:
            last[n] += 1
        for n, fs in rows.files.items():
            last[n] += sum(_holds(fs, c) for c in r.contents if c != "link")
        shared: dict[int, list[float]] = defaultdict(list)
        in_files = {n: {w for _, x in fs for w in _words(x)} for n, fs in rows.files.items()}
        for w in lex:
            held, count = self._common(w)
            for n in held | {n for n, ws in in_files.items() if w in ws}:
                shared[n].append(1 / (1 + log(1 + count)))
        named = sum(1 for _, ids, phones in r.parties if ids or phones)
        with_someone, whole = self._with_someone(r), self._whole_phone(r)

        def side(i: _Item) -> tuple[float, bool, float, bool, float]:
            others, hits = self._others(r, i), self._hits(r, i)
            who = 0.0
            if others:
                who = 2.5 + 0.25 * (others - 1)
                if named > 1:  # both sides of "SKIP called the HAULER" before one of them
                    who += 0.75 if hits > 1 else -0.75
            elif whole and self._on(r, i):
                who = 2.4  # "HAL reported ...": any record of HAL's phone
            elif hits:
                who = 0.5
            rest = 0.0
            if r.apps:
                rest += 1.5 if i.app in r.apps else -1.5
            if r.direction:
                same = {r.direction, "missed"} if r.direction == "incoming" else {r.direction}
                rest += 1 if i.direction in same else -1
            kind = 0.0 if self._kind(r, i) else -4.5
            # someone else's record, on a claim that says who it was with
            return kind, bool(others), who, not others and with_someone, rest

        sides = [side(i) if i.source_id in sources else None for i in self.protos]
        sourced = [i.source_id for i in self.protos]
        near, away = self._near(r), self._away(r.spans or r.ranges)
        within, reach = self._away(r.ranges), self._reach(r)
        unnamed = not r.parties
        out: dict[int, float] = {}
        for n, (s, at) in enumerate(zip(rows.side, rows.micros, strict=True)):
            if (fixed := sides[s]) is None:
                continue
            kind, others, who, stranger, rest = fixed
            source_id = sourced[s]
            fit = kind
            if n in words:
                fit += words[n]
            if n in filed:
                fit += 5
            if at is None:
                pass
            elif r.moments and not reach[source_id][0] <= at <= reach[source_id][1]:
                fit -= 1.0
            elif r.moments:
                off = near(source_id, at)
                d = min(off)
                if d < 86400:
                    fit += 5.0 if d < A_STEP else 4.0 if d < 600 else 2.5 if d < 3600 else 1.0
                    fit -= d / 86400
                    if unnamed:
                        fit += 2.5  # a claim that names nobody: what is closest in time
                else:
                    fit -= 1.0
                if others and d >= 600 and _step(off) is not None:
                    fit += 2.0
            elif r.ranges and within(source_id, at) == 0:
                fit += 5
            elif r.spans or r.ranges:
                days = away(source_id, at)
                fit += 3 if not days else 1 - min(days, 60.0) / 30
            fit += who
            if stranger and fit < 4:
                fit -= 1.5
            fit += rest
            if n in rows.blank and n not in rows.files:
                fit -= 0.5  # an app's own notice, stored as a message with no text
            if n in last:
                fit += 1.2 * last[n]
            if n in shared:
                fit += min(2.5, sum(shared[n]))
            out[n] = fit
        return out

    def _kept_places(self, r: _Reading, sources: set[str]) -> list[_Item]:
        """The records an examiner looks for when a claim is wrong, each given one place whatever
        else fits: the one at the stated time whoever it is with, the same party's off by whole
        hours or days, and, for a claim about the first or last, the ends of what is in range."""
        out: list[_Item] = []
        if not (r.moments or (r.only and r.apps) or r.ordinal):
            return out
        rows, protos = self.rows, self.protos

        def one(found: Iterable[tuple[int, tuple]]) -> None:
            best = min(found, key=lambda x: (*x[1], rows.ids[x[0]]), default=None)
            if best is None:
                return
            item = self._item(best[0])
            if all(not _same_item(item, o) for o in out):
                out.append(item)

        def content(n: int) -> int:
            files = rows.files.get(n, ())
            return -sum(
                "http" in rows.bodies[n].lower() if c == "link" else _holds(files, c)
                for c in r.contents
            )

        right = {s for s, i in enumerate(protos) if i.source_id in sources and self._kind(r, i)}
        with_them = {s for s in right if self._others(r, protos[s])}
        timed = [
            (n, s, at)
            for n, (s, at) in enumerate(zip(rows.side, rows.micros, strict=True))
            if at is not None and s in right
        ]
        spanned = self._away(r.spans)

        def inside(s: int, at: int) -> bool:
            return not r.spans or spanned(protos[s].source_id, at) == 0

        if r.moments:
            near, reach = self._near(r), self._reach(r)
            ends = [reach[i.source_id] for i in protos]
            offs = [
                (n, s, near(protos[s].source_id, at))
                for n, s, at in timed
                if ends[s][0] <= at <= ends[s][1]
            ]
            one((n, (content(n), min(off))) for n, _, off in offs if min(off) < AT_THE_TIME)
            one(
                (n, (content(n), step))
                for n, s, off in offs
                if s in with_them and (step := _step(off)) is not None
            )
        if r.only and r.apps:  # "communicated only through WhatsApp": the same people elsewhere
            one(
                (n, (at,))
                for n, s, at in timed
                if s in with_them
                and protos[s].app not in r.apps
                and (protos[s].kind == "call" or n in rows.files or n not in rows.blank)
                and inside(s, at)
            )
        if r.ordinal:
            anyone = not any(ids for _, ids, _ in r.parties)
            fine = {
                s
                for s in right
                if (s in with_them or anyone) and (not r.apps or protos[s].app in r.apps)
            }
            scope = [(n, at) for n, s, at in timed if s in fine and inside(s, at)]
            one((n, (at,)) for n, at in scope)
            one((n, (-at,)) for n, at in scope)
        return out

    def _contacts(self, r: _Reading, sources: set[str], any_kind: bool = False) -> list[str]:
        if not (any_kind or "contact" in r.kinds) or not r.names:
            return []
        fits = []
        for cid, sid, name, ident in self.contacts:
            if sid in sources:
                n = (ident in r.names) * 2 + (name in r.names)
                if n:
                    fits.append((-n, cid))
        most = SHOWN if r.kinds == {"contact"} else SHOWN - 2
        return [cid for _, cid in sorted(fits)[:most]]


def _step(off: list[float]) -> float | None:
    """How far a record is from a stated time when that is a whole number of days (to a month),
    or of the hours a zone or a.m. for p.m. moves it; None otherwise."""
    steps = [
        k * unit
        for o in off
        for unit, ks in ((86400, range(1, 32)), (3600, (1, 4, 5, 12)))
        for k in ks
        if abs(o - k * unit) < A_STEP
    ]
    return min(steps, default=None)


def _holds(files: tuple[tuple[str, str], ...], content: str) -> bool:
    if content == "file":
        return bool(files)
    return any(
        mime.startswith(f"{content}/") or _FILE_NAMES[content].search(name) for mime, name in files
    )


def _same_item(a: _Item, b: _Item) -> bool:
    """One message a phone's two databases both hold: the same words, side and app within two
    seconds, on one extraction. Calls are always listed apart."""
    if a.id == b.id:
        return True
    return (
        a.kind == b.kind == "message"
        and a.source_id == b.source_id
        and a.app == b.app
        and a.direction == b.direction
        and a.words == b.words
        and len(a.files) == len(b.files)
        and a.ts is not None
        and b.ts is not None
        and abs(a.ts - b.ts) <= SAME_ITEM
    )


def _once(ranked: list[_Item], room: int) -> tuple[list[_Item], int]:
    out: list[_Item] = []
    copies = 0
    for i in ranked:
        if any(_same_item(i, o) for o in out):
            copies += 1
        elif len(out) < room:
            out.append(i)
    return out, copies


def file_names(conn: sqlite3.Connection, record_ids: Iterable[str]) -> dict[str, list[str]]:
    """The name of each file a message carries, as its source gives it: a message that is only
    a file has no words to show."""
    out: dict[str, list[str]] = {}
    for rid in record_ids:
        rows = conn.execute(
            "SELECT DISTINCT file_name FROM attachments WHERE message_id = ? ORDER BY file_name",
            (rid,),
        )
        if names := [r[0] for r in rows if r[0]]:
            out[rid] = names
    return out


def find(conn: sqlite3.Connection, claim: Claim, kept: Kept | None = None) -> Shown | None:
    """The records near one claim; None when the case holds no extraction, or an older case
    file lacks a table this reads. With `kept`, the case's rows are read once and kept."""
    try:
        finder = Finder(conn, kept.rows(conn) if kept else None)
    except db.OperationalError:
        return None
    return finder.find(claim) if finder.data.sources else None
