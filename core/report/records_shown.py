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
from functools import cached_property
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

VERSION = "0.4.0"
NEAR_IT = 600  # seconds from a stated clock time a record may be and still be "found by" it
RARE = 3  # a quoted word this few messages hold picks a message out by itself
HOUR = 3600 * 10**6  # microseconds, as Rows keeps its times
HALF_DAY = 12 * HOUR
OFF_DAY = 31 * 24 * HOUR  # how far off the stated day a row may be and still be shown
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

_MONTH = (
    r"(?:January|February|March|April|May|June|July|August|September|October|November|December)"
)
CONTENT = "content"
ANOTHER_TIME = "that day, at another time"
BY_OWNER = "by the phone's owner, not by this number"
# what the claim says the record is; the words are the ones a claim uses for it
_KINDS: tuple[tuple[str, str, str], ...] = (
    (
        "call",
        "call",
        r"call\s+(?:logs?|data|records?|history)|(?:tele)?phone\s+calls?|"
        # "asking for a call back", "would call later": a call spoken of, not one on record
        r"(?<!not )(?<!would )(?<!will )(?<!could )(?<!can )(?<!should )(?<!might )calls?"
        r"(?!\s+(?:back|later|it|him|her|them|off|out|for|sign|cent(?:er|re)|\w+self|\w+selves)\b)|"
        r"by\s+(?:tele)?phone|phoned|voicemails?|dial(?:l?ed)?",
    ),
    (
        "message",
        "message",
        r"text\s+messages?|messages?|messaged|texted|texts|(?:by|a|the)\s+text"
        r"(?!\s+(?:of|file))|wrote|replied|reply|chats?",
    ),
    (CONTENT, "image", r"pictures?|photos?|photographs?|images?|screenshots?"),
    (CONTENT, "link", r"links?(?!\s+(?:the|this|him|her|them)\b)|urls?|web\s+address(?:es)?"),
    (
        CONTENT,
        "file",
        r"files?|attachments?|pdfs?|documents?(?!\s+(?:that|the|a|an|how|his|her|their|this|these|"
        r"several|multiple|calls?|messages?|contacts?|communications?)\b)",
    ),
    (CONTENT, "video", r"videos?(?!\s+(?:calls?|cards?|games?|chats?|stores?|conferenc\w+)\b)"),
    (
        "contact",
        "contact",
        r"contacts|(?:saved|phone|as\s+a)\s+contact|contact(?=\s+(?:name|card|list|entry))|"
        r"address\s+book|(?:saved|stored)(?!\s+(?:his|her|their|the|it|a|an)\b)|listed",
    ),
)
_APP_LIST = r"(?:[A-Z][\w ]{1,20}(?:,\s*(?:and\s+|or\s+)?|\s+and\s+|\s+or\s+))*"
_APP_RECORD = re.compile(
    r"\s+(?:direct\s+|group\s+|voice\s+|video\s+|audio\s+)?(?:messages?|chats?|calls?|texts?|threads?|"
    r"conversations?|exchanges?|accounts?|activity|traffic|app\b|groups?|channels?|users?|DMs?)\b"
)
_APP_ACTS = re.compile(
    r"(?:['’]s)?\s+(?:alert|notif|transfer|payment|code|verification|charge|deposit|purchase|"
    r"notice|reported|informed|sent|told|confirmed|declined|warned)\w*"
)
_ABOUT_APP = re.compile(
    r"(?:\b(?:codes?\s+for|install\w*|download\w*|link(?:ed)?\s+to|connected\s+to|care\s+of|"
    r"handl\w+|about|signed\s+up\s+for|person['’]s|joined|join)\s+(?:the\s+|an?\s+)?)"
    + _APP_LIST
    + "$"
)
_ONLY = re.compile(  # a claim that limits itself to an app
    r"\b(?:only|exclusively|solely|entirely)\s+(?:through|on|over|by|via|using|in|with)\b|"
    r"\bno\s+other\s+(?:messaging\s+)?(?:app|platform|service)s?\b",
    re.IGNORECASE,
)
_CALLED = re.compile(r"(?<![\w.])(?:called|calling)\b", re.IGNORECASE)
_CALLED_THEN = re.compile(
    r"\s+(?:again|back\s+at|once|twice|\w+\s+times|each\s+other|one\s+another|at\s+\W?\d|"
    r"on\s+(?:\d|(?:Mon|Tues|Wednes|Thurs|Fri|Satur|Sun)day|" + _MONTH + r"))",
)
_NAMING = re.compile(  # "a contact called Rocco": a name, not a call
    r"\b(?:contacts?|accounts?|users?|groups?|chats?|apps?|numbers?|person|people|someone|man|"
    r"woman|is|are|was|were|be|been|also|so|commonly)\s+$",
    re.IGNORECASE,
)
_COULD = re.compile(
    r"\b(?:options?|abilit(?:y|ies)|able|unable|ways?|feature|button|how|asked|wants?|wanted)\b"
    r"[^.,;]{0,20}\bto\s+(?:\w+\s+){0,4}$",
    re.IGNORECASE,
)
_CALLS = re.compile(  # calls on record, beside quoted words
    r"\b(?:an?|the|missed|incoming|outgoing|unanswered|phone|voice|\w+)(?<!\bto)(?<!\bwould)"
    r"(?<!\bwill)(?<!\bshould)\s+calls?\b(?!\s+(?:back|later|it|him|her|them|off|out|for)\b)",
    re.IGNORECASE,
)
_ROW_KINDS = ("call", "message")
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
_PART_OF_DAY = re.compile(r"\s+(?:in\s+the\s+|that\s+)(morning|afternoon|evening)\b", re.IGNORECASE)


def _either_half(text: str, s: int, e: int, at: datetime) -> tuple[list[datetime], int]:
    """A clock time with no "a.m." or "p.m." is looked for in both halves of the day, or in the
    one the words after it give ("in the afternoon"): the times, and how much more was read."""
    clock = re.search(r"(?<!\d)(\d{1,2}):\d\d(?!.*\d:\d\d)", text[s:e], re.DOTALL)
    if not clock or clock.group(1).startswith("0") or not 1 <= int(clock.group(1)) <= 12:
        return [at], 0
    if re.search(r"[ap]\.?\s?m\b|\bhours\b", text[s:e], re.IGNORECASE):
        return [at], 0
    early = at.replace(hour=at.hour % 12)
    part = _PART_OF_DAY.match(text[e:])
    if part is None:
        return [early, early + timedelta(hours=12)], 0
    late = part.group(1).lower() != "morning"
    return [early + timedelta(hours=12 if late else 0)], part.end()


_EVENT_AFTER = re.compile(  # "a 1:00 PM pickup": the event's time, not a record's
    r"\s*(?:pick[\s\-]?up|meeting|meet|appointment|reservation|flight|departure|arrival|deadline|"
    r"delivery|check[\s\-]?in|start|show|game|court|hearing)\b",
    re.IGNORECASE,
)
_EVENT_BEFORE = re.compile(  # "was set for 6 p.m. on", "supplied the date of June 15th"
    r"\b(?:date\s+(?:of|was|is)|(?:set|scheduled|planned|slated|arranged|booked|due)(?:\s+(?:for|on|at))?|"
    r"releas\w+(?:\s+(?:on|for))?|for\s+an?)\s+$",
    re.IGNORECASE,
)
_OTHER_EVENT = re.compile(  # between a date and a clock time: the time is another day's or event's
    r"\b(?:following|next|previous|prior|later\s+that\s+(?:week|month)|days?\s+(?:later|before|after)|"
    r"(?:Mon|Tues|Wednes|Thurs|Fri|Satur|Sun)day|meet(?:ing)?|pick(?:ed)?[\s\-]?up|scheduled|planned|"
    r"appointment|would|will|until|to\s+(?!the\b|an?\b|his\b|her\b|their\b)[a-z]{2,})\b"
)
_WEEK_OF = re.compile(r"\bweek\s+(?:of|beginning|starting)\s+(?:the\s+)?$", re.IGNORECASE)
_DAY_FIRST = re.compile(  # "27 July 2024", "the 1st of May"
    r"(?<![\d:/.\-])(?P<day>[0-3]?\d)(?:st|nd|rd|th)?\s+(?:of\s+)?(?P<month>"
    + "|".join(sorted((x.title() for x in stated.MONTHS), key=len, reverse=True))
    + r")\b\.?"
    r"(?:,?\s+(?P<year>20\d\d))?"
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
_ALSO_KNOWN = re.compile(
    r"[\"”]?\s*[,(]?\s*(?:a/k/a|aka|a\.k\.a\.|also\s+known\s+as)\s*[\"“]?", re.IGNORECASE
)
_BESIDE = re.compile(  # what may stand between a name and its own number
    r"[\"”]?(?:['’]s?\s+(?:[\w\-]+\s+){0,3}(?:number|account|phone|cell|line|handle|username|id))?"
    r"\s*[,:(]*\s*(?:(?:at|on|using|number|whose\s+number\s+is|is)\s*)?[\"“(]?",
    re.IGNORECASE,
)
_NAME_TAIL = re.compile(r"[\"”]?\s*\(?\s*(?:user\s+id|username|id\s+\d)", re.IGNORECASE)
_NAME_LEAD = re.compile(
    r"\b(?:contacts?|users?|accounts?|usernames?|handles?|names?|named|displayed\s+as|"
    r"saved\s+as|under|called|with|(?:known|listed|stored|labell?ed|identified|entered|named)\s+as|"
    r"number|code)\s*[\"“]?$",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class Term:
    """One thing the panel names: words quoted from the claim or the evidence, each cited on its
    own, and Mabillon's own words about them. A page marks only the first as quoted."""

    cited: tuple[str, ...] = ()
    own: str = ""


@dataclass(frozen=True)
class Why:
    """Why the search brought up one record and what the record lacks of what was looked for.
    About the search, never about the claim."""

    found: tuple[Term, ...] = ()
    words: tuple[str, ...] = ()  # other words of the claim that the record also holds
    not_with: tuple[Term, ...] = ()  # parties no account on the record is tied to
    not_on: tuple[Term, ...] = ()  # days and times
    not_under: tuple[Term, ...] = ()  # apps
    not_a: tuple[Term, ...] = ()  # a kind of record, or a direction
    not_held: tuple[Term, ...] = ()  # the quoted words
    other_side: tuple[tuple[str, tuple[str, ...]], ...] = ()  # each id, and its names here


@dataclass(frozen=True)
class Shown:
    """What the finder looked for and what it found, for one claim. Never a verdict."""

    looked_for: tuple[tuple[str, tuple[Term, ...]], ...]  # ("Time", (Term(("May 1",)),))
    not_used: tuple[str, ...]  # the claim's other words, in its order
    record_ids: tuple[str, ...]
    copies: int  # rows left out as another stored copy of one shown
    source_ids: tuple[str, ...]  # the files searched
    searched: bool = True  # False when the claim gave nothing that could pick a record
    namesakes: tuple[tuple[str, str, str], ...] = ()  # (in the claim, account name, account id)
    quotes_missed: tuple[str, ...] = ()  # quoted words no message searched holds word for word
    # a name in the claim that more than one number or id carries: (as written, each name and id)
    shared_names: tuple[tuple[str, tuple[tuple[str, str], ...]], ...] = ()
    apps_not_held: tuple[str, ...] = ()  # apps the claim names and no record is under
    why: tuple[Why, ...] = ()  # one for each of record_ids, in the same order
    unmet: tuple[Term, ...] = ()  # what was looked for that no record shown has
    doubles: tuple[tuple[str, str], ...] = ()  # two calls shown that may be one stored twice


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
    apps: dict[str, list[str]] = field(default_factory=dict)  # app -> each way it is written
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
    # each place a party is written: (start, end, as written, account ids, device ids, whether
    # only a name ties those accounts to it)
    mentions: list[tuple[int, int, str, set[str], set[str], bool]] = field(default_factory=list)
    no_year: set[str] = field(default_factory=set)  # times the claim gives no year for
    ordinal: bool = False
    only: bool = False  # the claim limits itself to an app: "only through WhatsApp"
    no_number: bool = False  # a number no account or contact of the case writes
    not_used: list[str] = field(default_factory=list)

    def timed(self) -> bool:
        return bool(self.moments or self.spans or self.ranges)

    def free(self, s: int, e: int) -> bool:
        return not any(a < e and s < b for a, b in self.used)

    def sides(self) -> list[tuple[tuple[str, ...], set[str], set[str]]]:
        """The parties as the panel lists them: (each way it is written, account ids, device ids).
        Two names stand together only where the claim writes one beside the other as one party
        ("Dez, at 773-555-0164"); that the case ties them to one person is never enough. A name
        with its number beside it is that number's accounts, not every account of that name."""
        out: list[tuple[list[str], list[tuple[set[str], set[str], bool]]]] = []
        last = -1
        for s, e, words, ids, phones, by_name in sorted(self.mentions, key=lambda m: m[:2]):
            same = next((x for x in out if words in x[0]), None)
            if same is None and out and _one_party(out[-1][0][-1], self.text[last:s], words):
                same = out[-1]
            if same is None:
                same = ([], [])
                out.append(same)
            if words not in same[0]:
                same[0].append(words)
            same[1].append((ids, phones, by_name))
            last = e
        sides = []
        for written, held in out:
            sure = [x for x in held if not x[2] and (x[0] or x[1])] or held
            ids = set().union(*(x[0] for x in sure))
            sides.append((tuple(written), ids, set().union(*(x[1] for x in sure))))
        return sides

    def bare(self) -> str:
        """The claim with every part already read blanked out, positions kept."""
        out = self.text
        for a, b in self.used:
            out = out[:a] + " " * (b - a) + out[b:]
        return out


def _where(text: str, s: int, e: int) -> bool:
    """Whether an app the claim names is where its record would be, and not what the record is
    about: "codes for LINE and Signal", "a Cash App alert", "take care of Instagram"."""
    if _APP_RECORD.match(text[e:]):
        return True
    return not (_APP_ACTS.match(text[e:]) or _ABOUT_APP.search(text[:s]))


def _one_party(before: str, between: str, after: str) -> bool:
    """Whether a claim writes two names side by side as one party: a name with its number or id
    ("Dez, at 773-555-0164", "SUBJECT-1's number, (919) ..."), or "HAL, also known as OWEN"."""
    if _ALSO_KNOWN.fullmatch(between):
        return True
    ids = [bool(re.search(r"@|\d{5}|\d{3}\W+\d{4}", x)) for x in (before, after)]
    return ids[0] != ids[1] and bool(_BESIDE.fullmatch(between))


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

    @cached_property
    def years(self) -> list[int]:
        """The years its records fall in, for a claim that writes a day with no year. More than a
        few (a clock never set gives 1970) and such a day is left unread."""
        found = sorted({t.year for t in self.times if t is not None})
        return found if len(found) <= 5 else []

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
    """Changes when a file is added to the case or removed from it.

    That is enough: the tables Rows reads are written only while a file is imported
    (core/ingest) or removed (core/casework/remove.py), and both change the sources table. A
    test fails if any other code writes them. The counts are a second guard, and cheap."""
    return (
        *conn.execute("SELECT id, sha256, imported_at_utc FROM sources ORDER BY id"),
        *(
            conn.execute(f"SELECT count(*), max(rowid) FROM {table}").fetchone()  # noqa: S608
            for table in ("messages", "calls", "threads", "message_recipients", "attachments")
        ),
    )


class Kept:
    """The rows of the one open case, kept between pages so a large phone is read once. Read
    again when a file is added or removed (_stamp); dropped when the case is closed or locked."""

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
        self.by_folded: dict[str, set[str]] = defaultdict(set)  # name or id, in any letter case
        self.by_key: dict[Key, set[str]] = defaultdict(set)
        for a in self.data.accounts.values():
            self.by_key[a.key].add(a.id)
            if number := _ten(a.identifier):
                self.by_number[number].add(a.id)
            local = (a.identifier or "").removesuffix("@talk.kik.com")
            for name in dict.fromkeys((a.identifier, a.display_name, local)):
                if name and (_long_enough(name) or name.strip().isalpha()):
                    self.by_name[name.strip()].add(a.id)
                    self.by_folded[name.strip().lower()].add(a.id)
        every = conn.execute(
            "SELECT id, source_id, name, identifier, locator FROM contacts ORDER BY id"
        ).fetchall()
        self.contacts = [row[:4] for row in every]
        # the saved entry each belongs to: one contact may hold several numbers and ids
        self.entry = {cid: (source_id, locator) for cid, source_id, _, _, locator in every}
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
        for m in _CALLED.finditer(r.bare()):
            # "called Rocco", "called at 9:41" is a call; "called it off", "called himself Kirill",
            # "an app called Signal" and "what they called a bad message" are not
            by = re.match(r"\s+by\s+", r.text[m.end() :])
            at = m.end() + (by.end() if by else 1)
            whom = any(a - 4 <= at <= a for a, *_ in r.mentions)
            when = _CALLED_THEN.match(r.text[m.end() :])
            if (whom and (by or not _NAMING.search(r.text[: m.start()]))) or when:
                r.kinds.add("call")
                r.kind_words.append("call")
                r.used.append(m.span())
        for kind, what, rx in _KIND_RES:
            for m in rx.finditer(r.bare()):
                if not rx.match(r.text, m.start()):
                    continue  # "video" of "video calls", whose second word is read already
                if what == "call" and _COULD.search(r.text[: m.start()]):
                    continue  # "an option there to place an audio call": no call was made
                (r.contents if kind == CONTENT else r.kinds).add(what)
                r.kind_words.append(what)
                r.used.append(m.span())
        if r.contents or r.quotes:
            r.kinds.add("message")
            if r.quotes and not _CALLS.search(r.text):
                r.kinds.discard("call")  # "asked to call": a quoted message is the record
        ways = list(_DIRECTION.finditer(r.bare()))
        if len({w.group().lower() for w in ways}) == 1:
            r.direction = ways[0].group().lower()
            r.used += [w.span() for w in ways]
        r.only = bool(_ONLY.search(r.bare()))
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
            if x and (_long_enough(x) or x.strip().isalpha())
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
        every = "SELECT id, label, model FROM devices ORDER BY id"
        for did, label, model in self.conn.execute(every):
            for form in [*named.get(did, []), *([label] if label else []), *_model_names(model)]:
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
            # an account under this name, or under another number or id of a contact saved with it
            low = name.lower()
            entries = {
                self.entry[c]
                for c, _, n, i in self.contacts
                if low in ((n or "").strip().lower(), (i or "").strip().lower())
            }
            theirs = set(self.by_name.get(name, ())) | self.by_folded.get(low, set())
            for c, _, _, i in self.contacts:
                if i and self.entry[c] in entries:
                    theirs |= self.by_folded.get(i.strip().lower(), set())
                    theirs |= self.by_number.get(_ten(i) or "", set())
            self._party(r, s, e, theirs, by_name=True)

    def _party(
        self,
        r: _Reading,
        s: int,
        e: int,
        ids: set[str],
        phones: set[str] | None = None,
        by_name: bool = False,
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
        r.mentions.append((s, e, r.text[s:e], set(ids), set(phones), by_name))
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
        if years:
            self._stated(r, claim, years)
        else:  # no year anywhere: that day in each year the records cover, and the panel says so
            before, after = list(r.used), []
            for year in self.rows.years:
                r.used = list(before)
                self._stated(r, claim, {year})
                after += r.used[len(before) :]
            r.used = [*before, *dict.fromkeys(after)]
            r.no_year = {x[-1] for x in (*r.spans, *r.moments, *r.ranges)}
        self._clocks(r)
        if r.timed():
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

    def _stated(self, r: _Reading, claim: Claim, years: set[int]) -> None:
        """The dates and times core/timeline/stated.py reads in the claim, and days written day
        first ("27 July 2024"), which it does not."""
        text = r.text
        last = None  # the date read just before, and where it is among r.spans
        for st in stated.read_paragraph(claim.paragraph_id, 0, 0, None, text, years):
            if not st.compared or not r.free(st.start_i, st.end_i):
                continue
            if _EVENT_BEFORE.search(text[: st.start_i]) or _EVENT_AFTER.match(text[st.end_i :]):
                continue  # when something was to happen, not when a record was made
            before, last = last, None
            if (
                before and st.kind == "day" and st.end
            ):  # "from March 17, 2025, through March 19, 2025"
                first, at = before
                lead = re.search(r"\bbetween\s+$", text[: first.start_i], re.IGNORECASE)
                join = r",?\s+and\s+" if lead else r",?\s+(?:through|to|until|till|thru)\s+"
                if (lead or first.kind == "open") and re.fullmatch(
                    join, text[first.end_i : st.start_i], re.IGNORECASE
                ):
                    s = lead.start() if lead else first.start_i
                    words = " ".join(text[s : st.end_i].split())
                    r.spans[at] = (first.start, st.end, st.zone, words)
                    r.used.append((s, st.end_i))
                    continue
            if st.kind == "open" and (beside := _OFFSET.search(text[: st.start_i])):
                if (span := _days_beside(beside, st)) is not None:
                    at = beside.start()
                    r.spans.append((*span, st.zone, " ".join(text[at : st.end_i].split())))
                    r.used.append((at, st.end_i))
                continue  # "an hour after X", "weeks before X": not read, so it is named
            lead = _CLOCK_LEAD.search(text[: st.start_i]) if st.kind == "moment" else None
            week = _WEEK_OF.search(text[: st.start_i]) if st.kind != "open" else None
            if week and st.start:  # "during the week of November 14"
                day = datetime.combine(st.start.date(), time(0, 0))
                words = " ".join(text[week.start() : st.end_i].split())
                r.spans.append((day, day + timedelta(days=7), None, words))
                r.used.append((week.start(), st.end_i))
                continue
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
                moments, more = _either_half(text, st.start_i, st.end_i, mid)
                if more:  # "around 2:31 in the afternoon"
                    r.used[-1] = (r.used[-1][0], st.end_i + more)
                    words = " ".join(text[slice(*r.used[-1])].split())
                r.moments += [(at, st.zone, words) for at in moments]
            else:
                r.spans.append((st.start, st.end, st.zone, st.text))
                last = (st, len(r.spans) - 1)
        for m in _DAY_FIRST.finditer(r.bare()):
            year = int(m["year"]) if m["year"] else next(iter(years)) if len(years) == 1 else None
            try:
                day = datetime(year or 0, stated.MONTHS[m["month"].lower()], int(m["day"]))
            except ValueError:
                continue
            words = " ".join(text[m.start() : m.end()].split())
            r.spans.append((day, day + timedelta(days=1), None, words))
            r.used.append(m.span())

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
            before = [
                x for _, x in r.used if x <= s and re.search(r"\d", r.text[max(0, x - 9) : x])
            ]
            if (
                not r.free(s, e)
                or _OTHER_EVENT.search(r.text[max(before, default=0) : s])
                or _EVENT_BEFORE.search(r.text[:s])
                or _EVENT_AFTER.match(r.text[e:])
            ):
                continue  # "the following night, at", "to meet him Thursday at 8 p.m."
            lead = _CLOCK_LEAD.search(r.text[:s])
            s = lead.start() if lead else s
            zone = zone or (next(iter(zones)) if len(zones) == 1 else None)
            start = datetime.combine(day, at)
            words = " ".join(r.text[s:e].split())
            if end_at is None:
                moments, more = _either_half(r.text, s, e, start + timedelta(seconds=30))
                e += more
                words = " ".join(r.text[s:e].split())
                r.moments += [(at, zone, words) for at in moments]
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
                    if not _where(r.text, m.start(), m.end()):
                        continue
                    r.apps.setdefault(app, []).append(r.text[m.start() : m.end()])
                    if re.search(r"message|sms|mms", m.group(), re.IGNORECASE):
                        r.kinds.add("message")
                        r.kind_words.append("message")
                    r.used.append(m.span())
        for m in _APP_WORD.finditer(r.bare()):
            if not _where(r.text, m.start(), m.end()):
                continue
            word = r.text[m.start() : m.end()]
            wider = [a for a in self.apps if word.lower() in a.lower() or a.lower() in word.lower()]
            for app in wider:  # "Facebook" where the case holds "Facebook Messenger"
                r.apps.setdefault(app, []).append(word)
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
        may = self._allowed(r, quotes, sources)
        fit = self._fits(r, quotes, lex, sources, may) if self._specific(r) else {}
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
        kept = self._kept_places(r, sources, may)
        if r.no_number and not (r.quotes or r.moments or r.spans or r.ranges or r.files):
            ranked = kept = []  # the claim's other names alone would only bring up other people
        shown, copies = _once(ranked, SHOWN - len(contacts))
        sides = r.sides()
        if ranked:
            kept = [*self._uncovered(r, sides, shown, fit), *kept]
        extra = [i for i in _once(kept, SHOWN)[0] if all(not _same_item(i, s) for s in shown)]
        room = SHOWN - len(contacts)
        shown = [*shown[: max(room - len(extra), 0)], *extra][:room]
        if not (shown or contacts or r.kinds or r.apps or r.no_apps or r.timed()):
            contacts = self._contacts(r, sources, any_kind=True)
        shown.sort(key=lambda i: (i.ts is None, i.ts, i.id))
        times = dict.fromkeys(t[-1] for t in (*r.spans, *r.moments, *r.ranges))
        years = " or ".join(str(y) for y in self.rows.years)
        looked = [
            ("Phone", [Term((w,)) for w in dict.fromkeys(r.devices.values())]),
            ("Party", [Term(p, self._tied(r, p, ids, phones)) for p, ids, phones in sides]),
            (
                "App",
                [
                    *(Term((w,)) for ws in r.apps.values() for w in ws),
                    *(
                        Term((a,), "no message or call in this case is filed under this app")
                        for a in r.no_apps
                    ),
                ],
            ),
            (
                "Time",
                [
                    Term((w,), f"no year in the claim; looked in {years}" if w in r.no_year else "")
                    for w in times
                ],
            ),
            ("Words", [Term((w,)) for w in r.quotes]),
            ("File", [Term((w,)) for w in r.files]),
            ("Direction", [Term((r.direction,))] if r.direction else []),
            ("Kind of record", [Term(own=w) for w in r.kind_words]),
        ]
        on_record = any(1.0 in self._quoted(x, sources).values() for x in quotes)
        why = (
            *(self._why_contact(r, c) for c in contacts),
            *(self._why(r, sides, quotes, lex, i) for i in shown),
        )
        return Shown(
            tuple((k, tuple(dict.fromkeys(v))) for k, v in looked if v),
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
            self._shared_names(r, shown, contacts),
            tuple(dict.fromkeys(r.no_apps)),
            why,
            self._unmet(r, sides, why, on_record, bool(shown)) if why else (),
            self._doubles(shown),
        )

    def _uncovered(
        self,
        r: _Reading,
        sides: list[tuple[tuple[str, ...], set[str], set[str]]],
        shown: list[_Item],
        fit: dict[int, float],
    ) -> list[_Item]:
        """The best record for each day, party or direction the claim names that none of the
        records chosen has, where one that may be shown does: "missed on March 3 ... until March
        16" needs both. Two at most, so that the best fits keep their places."""
        side, micros, protos = self.rows.side, self.rows.micros, self.protos
        days = self._days(r) or {}
        out: list[_Item] = []

        def best(has: Callable[[_Item, int | None], bool]) -> None:
            if len(out) == 2 or any(
                has(i, None if i.ts is None else (i.ts - _EPOCH) // _MICRO) for i in [*shown, *out]
            ):
                return
            found = (n for n in fit if has(protos[side[n]], micros[n]))
            if (
                n := max(found, key=lambda n: (fit[n], self.rows.ids[n]), default=None)
            ) is not None:
                out.append(self._item(n))

        for words in dict.fromkeys(x[-1] for x in (*r.spans, *r.moments, *r.ranges)):
            best(
                lambda i, at, words=words: (
                    at is not None
                    and any(a <= at < b for a, b, w in days.get(i.source_id, ()) if w == words)
                )
            )
        if r.direction:
            best(lambda i, _: i.direction == r.direction)
        for _, ids, phones in sides:
            if ids and not phones:
                best(lambda i, _, ids=ids: bool(ids & i.accounts))
        return out

    def _unmet(
        self,
        r: _Reading,
        sides: list[tuple[tuple[str, ...], set[str], set[str]]],
        why: tuple[Why, ...],
        quoted: bool,
        rows: bool,
    ) -> tuple[Term, ...]:
        """What was looked for that no record shown has: a day, a time, a party with an account,
        an app the case holds, a direction, a kind, or quoted words some message holds. When
        only saved contacts are shown, each name and number the claim gives is asked for, and no
        app, which every contact says for itself."""
        met = {t for w in why for t in w.found}
        met |= {Term(t.cited) for t in met if t.own and t.own != ANOTHER_TIME}
        said = {x for t in met for x in t.cited}
        parties = [Term(p) for p, ids, phones in sides if ids or phones]
        if not rows:
            parties = [Term((x,)) for p, *_ in sides for x in p]
        asked = [
            *(Term((w,)) for w in r.devices.values()),
            *(t for t in parties if not said & set(t.cited)),
            *(Term((ws[0],)) for ws in r.apps.values() if rows),
            *(Term((x[-1],)) for x in (*r.spans, *r.moments, *r.ranges)),
            *([Term((r.direction,))] if r.direction else []),
            *(Term(own=k) for k in dict.fromkeys(r.kind_words) if k in _ROW_KINDS),
            *([Term(own="the quoted words")] if quoted else []),
        ]
        return tuple(t for t in dict.fromkeys(asked) if t not in met)

    def _doubles(self, shown: list[_Item]) -> tuple[tuple[str, str], ...]:
        """Pairs of calls shown that may be one call its phone stored twice: the same app and
        direction, and one starting before the other ended, or as it ended with the same length."""
        ids = [i.id for i in shown if i.kind == "call"]
        lengths = {
            c: d
            for c in ids
            for (d,) in self.conn.execute("SELECT duration_s FROM calls WHERE id = ?", (c,))
        }
        calls = sorted((i for i in shown if lengths.get(i.id) and i.ts), key=lambda i: (i.ts, i.id))
        return tuple(
            (a.id, b.id)
            for n, a in enumerate(calls)
            for b in calls[n + 1 :]
            if a.source_id == b.source_id
            and a.app == b.app
            and a.direction == b.direction
            and (gap := (b.ts - a.ts).total_seconds()) <= lengths[a.id] + 2
            and (abs(lengths[a.id] - lengths[b.id]) <= 2 or gap < lengths[a.id] - 5)
        )

    def _allowed(self, r: _Reading, quotes: list[list[str]], sources: set[str]) -> set[int]:
        """The rows that may be shown at all, before how close they are is worked out.

        A row that holds the quoted words word for word always may. Any other must be with
        everyone the claim names that an account is tied to, and may lack one thing at most: the
        stated day, the claim's app, or its kind of record. Rows off the stated day come in only
        when none on it has everything else, and only within a month of it. Where the case holds
        the claim's app, other apps come in only when the claim limits itself to that app ("only
        through WhatsApp"), as what would answer it."""
        rows = self.rows
        whole: set[int] = set()
        for quote in quotes:
            held = {n for n, f in self._quoted(quote, sources).items() if f == 1.0}
            if len(quote) > 1 or (len(quote[0]) > 5 and len(held) <= RARE if quote else False):
                whole |= held
        known = [(ids, phones) for _, ids, phones in r.sides() if ids or phones]
        used: dict[str, set[str]] = defaultdict(set)  # app -> accounts with a record there
        for i in self.protos:
            if i.source_id in sources:
                used[i.app] |= i.accounts

        def with_(i: _Item) -> tuple[int, int]:
            """How many of the claim's people a side is with, and how many it could be with: one
            with no record on the claim's app cannot be asked of that app's own records."""
            here = self._here(i.source_id)
            ask = [
                (ids, phones)
                for ids, phones in known
                if i.app not in r.apps or phones & here or ids & used[i.app]
            ]
            return sum(1 for ids, phones in ask if ids & i.accounts or phones & here), len(ask)

        sides = [with_(i) if i.source_id in sources else None for i in self.protos]
        # three names or more ("calls from NADIA, and to ROCCO and HAL"), or two that a named phone
        # wrote to apart: no record has them all, so one with any but the phone's own owner will do
        together = any(x and x[0] == len(known) for x in sides)
        apart = len(known) > 2 or (len(known) == 2 and bool(r.devices) and not together)
        near, reach = self._near(r), self._reach(r)
        lacks: list[int | None] = []  # for each side: how many it lacks, None when it may not show
        for i, x in zip(self.protos, sides, strict=True):
            other_app = bool(r.apps) and i.app not in r.apps
            need = 0 if x is None else x[1]
            if x is not None and apart and self._others(r, i):
                need = 1
            if x is None or x[0] < need or (other_app and not r.only):
                lacks.append(None)
                continue
            n = int(other_app or (bool(r.no_apps) and not r.apps)) + int(not self._kind(r, i))
            lacks.append(n if n < 2 else None)
        days = self._days(r)
        ends = [days.get(i.source_id, []) if days else [] for i in self.protos]
        beside: dict[str, list[int]] = defaultdict(list)  # where the quoted words are, by source
        for n in whole:
            if (at := rows.micros[n]) is not None:
                beside[self.protos[rows.side[n]].source_id].append(at)
        close = [beside.get(i.source_id, []) for i in self.protos]
        # at the very time the claim states, with one of its people and someone it does not name:
        # what an examiner needs when the claim has the wrong person
        partly = {
            n
            for n, (i, x) in enumerate(zip(self.protos, sides, strict=True))
            if r.moments and x and x[0] and self._kind(r, i) and (not r.apps or i.app in r.apps)
        }
        at_time: set[int] = set()
        right: set[int] = set()
        off: set[int] = set()
        on_day = False  # whether a row on the stated day lacks nothing else
        for n, (s, at) in enumerate(zip(rows.side, rows.micros, strict=True)):
            if (lack := lacks[s]) is None:
                if s in partly and at is not None:
                    source_id = self.protos[s].source_id
                    if reach[source_id][0] <= at <= reach[source_id][1]:
                        if min(near(source_id, at)) < A_STEP:
                            at_time.add(n)
                continue
            if days is None and not whole:
                right.add(n)
            elif at is None:
                continue
            elif any(a <= at < b for a, b, _ in ends[s]):
                right.add(n)
                on_day = on_day or not lack
            elif lack:
                continue
            elif whole:  # the quoted words are on record: only what was said around them
                if any(abs(at - x) < HALF_DAY for x in close[s]):
                    right.add(n)
            elif any(a - OFF_DAY <= at < b + OFF_DAY for a, b, _ in ends[s]):
                off.add(n)
        return whole | at_time | right | (set() if on_day else off)

    def _here(self, source_id: str) -> set[str]:
        info = self.data.sources.get(source_id)
        return set(info.device_ids) if info else set()

    def _days(self, r: _Reading) -> dict[str, list[tuple[int, int, str]]] | None:
        """The times the claim states, on each source: the day of a stated moment (and an hour
        either side of the moment, past midnight), or a stated span, each with its words. None
        when the claim states no time."""
        if not r.timed():
            return None
        ends: dict[str, list[tuple[int, int, str]]] = {}
        for sid in {x.source_id for x in self.rows.sides}:

            def at(wall: datetime, zone: str | None, sid: str = sid) -> int:
                return (self._at(wall, zone, sid) - _EPOCH) // _MICRO

            ends[sid] = [
                (at(a, z) if a else -_LAST, at(b, z) if b else _LAST, words)
                for a, b, z, words in (*r.spans, *r.ranges)
            ]
            for m, z, words in r.moments:
                day = datetime.combine(m.date(), time(0, 0))
                a, b = at(day, z), at(day + timedelta(days=1), z)
                ends[sid].append((min(a, at(m, z) - HOUR), max(b, at(m, z) + HOUR), words))
        return ends

    def _why_contact(self, r: _Reading, contact_id: str) -> Why:
        source_id, name, ident = next(row[1:] for row in self.contacts if row[0] == contact_id)
        number = _ten(ident)
        its = self.by_folded.get((ident or "").strip().lower(), set())
        its = its | (self.by_number[number] if number else set())
        here = self._here(source_id)
        same, owner = [], []
        for w, ids, phones in r.sides():
            on_it = tuple(x for x in w if x in (name, ident) or (number and number == _ten(x)))
            if on_it or its & ids:
                same.append(Term(w if its & ids else on_it))
            elif phones & here:
                owner.append(Term(w, "this phone's owner"))
        return Why(
            (
                *(Term((w,)) for d, w in r.devices.items() if d in here),
                *(same or [Term((name or ident,))]),
                *owner,
                *([Term(own="contact")] if "contact" in r.kinds else []),
            ),
            not_under=tuple(
                dict.fromkeys(
                    Term((w,), "a contact is shown whatever app it is from")
                    for ws in r.apps.values()
                    for w in ws
                )
            ),
        )

    def _why(
        self,
        r: _Reading,
        sides: list[tuple[tuple[str, ...], set[str], set[str]]],
        quotes: list[list[str]],
        lex: set[str],
        item: _Item,
    ) -> Why:
        here = self._here(item.source_id)
        found = [Term((w,)) for d, w in r.devices.items() if d in here]
        not_with, not_under, not_a = [], [], []
        for words, ids, phones in sides:
            if ids & item.accounts:
                found.append(Term(words))
            elif phones & here:  # the phone is theirs; which of their numbers it used is not said
                number = any(_ten(w) for w in words)
                found.append(Term(words, BY_OWNER if number else "this phone's owner"))
            elif ids or phones:
                called = {
                    tuple(_words(n)[: len(_words(w))])
                    for w in words
                    for a in item.accounts
                    if a in self.data.accounts
                    for n in self._called(a, item.source_id)[1]
                }
                by_name = any(_words(w) and tuple(_words(w)) in called for w in words)
                (found if by_name else not_with).append(
                    Term(words, "by name only" if by_name else "")
                )
        on, not_on = self._when(r, item)
        found += on
        if item.app in r.apps:
            found += [Term((w,)) for w in r.apps[item.app]]
        else:
            named = [*(w for ws in r.apps.values() for w in ws), *r.no_apps]
            not_under += [Term((w,)) for w in named]
        fits = [_quote_fit(quote, item.words) for quote in quotes]
        not_held = []
        if 1.0 in fits:
            found.append(Term(own="the quoted words"))
        elif quotes:
            not_held.append(Term(own="the quoted words"))
            if any(f >= QUOTE_FIT and len(x) >= 2 for f, x in zip(fits, quotes, strict=True)):
                found.append(Term(own="some of the quoted words"))
        lacks = [
            c
            for c in sorted(r.contents)
            if not ("http" in item.text.lower() if c == "link" else _holds(item.files, c))
        ]
        not_held += [Term(own=c) for c in lacks]
        names = {name.lower() for _, name in item.files}
        found += [Term((f,)) for f in r.files if f.lower() in names]
        found += [
            Term(own=c)
            for c in sorted(r.contents)
            if ("http" in item.text.lower() if c == "link" else _holds(item.files, c))
        ]
        kinds = {k for k in r.kind_words if k in _ROW_KINDS}
        if item.kind in kinds:
            found.append(Term(own=item.kind))
        elif kinds:
            not_a += [Term(own=k) for k in sorted(kinds)]
        if r.direction:
            same = {r.direction, "missed"} if r.direction == "incoming" else {r.direction}
            (found if item.direction in same else not_a).append(Term((r.direction,)))
        held = {*item.words, *(w for _, name in item.files for w in _words(name))}
        written = {w: y for x in r.not_used for y in x.split() for w in _words(y)}
        words = [written.get(w, w).strip(".,;:()") for w in sorted(lex & held)]
        others = [
            self._called(a, item.source_id)
            for a in sorted(item.accounts)
            if a in self.data.accounts and self.data.accounts[a].device_id not in here
        ]
        return Why(
            *(
                tuple(dict.fromkeys(x))
                for x in (found, words, not_with, not_on, not_under, not_a, not_held, others)
            )
        )

    def _when(self, r: _Reading, item: _Item) -> tuple[list[Term], list[Term]]:
        """The stated days and times one record is on, and else all of them. A record on the day
        of a stated clock time but away from it says so: the day fits, the time does not."""
        spans, clocks = [*r.spans, *r.ranges], r.moments
        every = [Term((w,)) for w in dict.fromkeys(x[-1] for x in (*r.spans, *clocks, *r.ranges))]
        if item.ts is None:
            return [], every
        us = (item.ts - _EPOCH) // _MICRO
        days = [w for a, b, w in (self._days(r) or {}).get(item.source_id, ()) if a <= us < b]
        near = {
            w
            for m, z, w in clocks
            if any(
                abs((self._at(m.replace(fold=f), z, item.source_id) - item.ts).total_seconds())
                <= NEAR_IT
                for f in (0, 1)  # an hour the clocks go back over happens twice
            )
        }
        on = [w for w in days if w in near or any(w == x[-1] for x in spans)]
        if on:
            return [Term((w,)) for w in dict.fromkeys(on)], []
        if days:
            return [Term((days[0],), ANOTHER_TIME)], []
        return [], every

    def _called(self, account_id: str, source_id: str) -> tuple[str, tuple[str, ...]]:
        """An account as its file names it, with the names its number is saved under there."""
        acc = self.data.accounts[account_id]
        ident, number = acc.identifier or "", _ten(acc.identifier)
        saved = [
            n
            for _, sid, n, i in self.contacts
            if n and sid == source_id and (i == ident or (number and _ten(i) == number))
        ]
        names = dict.fromkeys(x.strip() for x in (acc.display_name or "", *saved) if x.strip())
        names.pop(ident, None)
        return ident, tuple(names)

    def _shared_names(
        self, r: _Reading, shown: list[_Item], contacts: list[str]
    ) -> tuple[tuple[str, tuple[tuple[str, str], ...]], ...]:
        """Each name the claim writes that the case holds under more than one number or id, where
        a record shown is with one of them. The claim may mean only one."""
        accounts = self.data.accounts
        seen = {_same_id(accounts[a].identifier) for i in shown for a in i.accounts}
        seen |= {_same_id(i) for c, _, _, i in self.contacts if c in contacts}
        every = [(a.display_name, a.identifier) for a in accounts.values()]
        every += [(n, i) for _, _, n, i in self.contacts]
        out = []
        for written, *_ in r.sides():
            if any(_ten(x) for x in written):
                continue  # the claim gives the number: which one it means is settled
            for part in written:
                words, same = _words(part), {}
                for name, ident in every:
                    if words and name and ident and _words(name)[: len(words)] == words:
                        same.setdefault(_same_id(ident), (name.strip(), ident))
                if len(same) > 1 and seen & set(same):
                    out.append((part, tuple(sorted(same.values()))))
        return tuple(dict.fromkeys(out))

    def _namesakes(self, r: _Reading, shown: list[_Item]) -> tuple[tuple[str, str, str], ...]:
        """Accounts in the records shown whose name begins as a name of one of the claim's
        people does ("Owen upstairs" for Owen Halloran) and which are not tied to that person:
        (as the claim writes them, the account's name, its id). Two contacts may both be "Dez";
        the panel says so and never picks."""
        out = []
        for written, forms, pid in r.people:
            theirs = self.data.account_ids(person_party(self.data, pid).keys)
            theirs |= {a for a in self.data.accounts if self._owner(a) == pid}
            numbers = {_ten(self.data.accounts[a].identifier) for a in theirs} - {None}
            for aid in sorted({a for i in shown for a in i.accounts} - theirs):
                acc = self.data.accounts.get(aid)
                name = (acc.display_name or "").strip() if acc else ""
                first = (_words(name) or [""])[0]
                if acc and {first, name.lower()} & forms and _ten(acc.identifier) not in numbers:
                    out.append((written, name, acc.identifier or ""))
        return tuple(dict.fromkeys(out))

    def _tied(self, r: _Reading, written: tuple[str, ...], ids: set[str], phones: set[str]) -> str:
        """Said beside a party no account is tied to, or none on an app the claim names."""
        if not (ids or phones):
            if any(n in written for n in r.names):
                return "a saved contact or group name; tied to no account in this case"
            return "tied to no account in this case"
        if not any(p in written for p, _, _ in r.people):
            return ""
        without = [
            word
            for app, (word, *_) in r.apps.items()
            if not any(self.data.accounts[a].app == app for a in ids)
        ]
        return f"no {' or '.join(without)} account is tied to them in this case" if without else ""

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
        here = self._here(item.source_id)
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
        here = self._here(item.source_id)
        return sum(1 for _, ids, phones in r.parties if ids & item.accounts or phones & here)

    def _others(self, r: _Reading, item: _Item) -> int:
        """The same, leaving out the owner of the phone the record is on."""
        here = self._here(item.source_id)
        return sum(1 for _, ids, phones in r.parties if not phones & here and ids & item.accounts)

    def _at(self, wall: datetime, zone: str | None, source_id: str) -> datetime:
        tz = ZoneInfo(zone) if zone else self.data.tz_for(source_id) or UTC
        return wall.replace(tzinfo=tz).astimezone(UTC)

    def _near(self, r: _Reading) -> Callable[[str, int], list[float]]:
        """Seconds between a time on one source and each moment the claim states."""
        at = {
            sid: [
                (self._at(m.replace(fold=f), z, sid) - _EPOCH) // _MICRO
                for m, z, _ in r.moments
                for f in (0, 1)  # an hour the clocks go back over happens twice
            ]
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
        self, r: _Reading, quotes: list[list[str]], lex: set[str], sources: set[str], may: set[int]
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
            if n not in may or (fixed := sides[s]) is None:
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
                fit += 2.0 if r.spans and not away(source_id, at) else -1.0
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
                if d >= 3600 and r.spans and not away(source_id, at):
                    fit += 2.0  # on another of the days the claim states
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
                fit -= 2.0  # an app's own notice, stored as a message with no text
            if n in last:
                fit += 1.2 * last[n]
            if n in shared:
                fit += min(2.5, sum(shared[n]))
            out[n] = fit
        return out

    def _kept_places(self, r: _Reading, sources: set[str], may: set[int]) -> list[_Item]:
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
            if at is not None and s in right and n in may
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
        held: dict[tuple[str, str], set[str]] = defaultdict(set)  # entry -> the claim's names on it
        numbers = {n for x in r.names if (n := _ten(x))}
        for cid, sid, name, ident in self.contacts:
            if sid in sources:
                held[self.entry[cid]] |= {x for x in (name, ident) if x in r.names}
                held[self.entry[cid]] |= {n for n in (_ten(ident),) if n in numbers}
        fits = []
        for cid, sid, name, ident in self.contacts:
            if sid in sources:
                n = (ident in r.names or _ten(ident) in numbers) * 2 + (name in r.names)
                if n:  # the entry that holds most of what the claim names, then its own rows
                    fits.append((-len(held[self.entry[cid]]), -n, cid))
        most = SHOWN if r.kinds == {"contact"} else SHOWN - 2
        return [cid for *_, cid in sorted(fits)[:most]]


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


def _model_names(model: str | None) -> list[str]:
    """How a claim may write a phone's model: "iPhone 12 mini" for "Apple iPhone 12 mini (A2176)".
    One with no number in it ("Motorola") could be any of several phones, so it is left out."""
    whole = re.sub(r"\s*\([^)]*\)", "", model or "").strip()
    forms = [whole, whole.partition(" ")[2]]
    return [f for f in forms if len(f) > 4 and re.search(r"[A-Za-z].*\d", f)]


def _same_id(ident: str | None) -> str:
    """An id to compare by: its ten digits when it is a phone number."""
    return _ten(ident) or (ident or "").strip().lower()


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
