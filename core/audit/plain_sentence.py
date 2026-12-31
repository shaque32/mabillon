"""The whole sentences in which code reads a claim's date and a call's length.

A date or a length can belong to something else in the sentence: a photo taken that day, a talk
with a third person, a phone seized that day. A list of such words always misses some (five
reviews of PR 394 each named one more), so this module turns it round. `GRAMMAR` writes out the
sentences code reads, from the first word to the last. One act of the named parties, its quote, its
app, its times, and nothing else:

- the date first, then at once who did what: "On June 2, 2026, at 9 p.m., REYES texted DIAZ ...";
- the act first, then only the parties, the quote, the app and the time around the date:
  "REYES called DIAZ on WhatsApp on June 2, 2026";
- the message, the call or the contact first: "The call from REYES to DIAZ was placed on ...";
- and, after a call, how long it lasted and that it was answered.

A word that is on no list below fits no sentence, so the date and the length beside it stay
unread and no check tests them. A name is any word written with a capital letter, a number or an
@. The readers are `own_date.py` and `own_length.py`.

The caller blanks the quotes (same length), so a message's own words never count.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from functools import cache
from typing import Any

from core.audit.document_zone import CITY_TIME

# --- the words -------------------------------------------------------------------------------

# Each kind of word the grammar names. A word is of one kind.
_WORDS: dict[str, str] = {
    "a": "a an",
    "the": "the his their its this these those",
    "her": "her",
    "him": "him them himself herself themselves",
    "they": "he she they it both",
    "that": "that which",
    "no": "no any",
    "not": "not never",
    "num": (
        "one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen "
        "sixteen seventeen eighteen nineteen twenty thirty forty fifty several multiple many some "
        "few exactly just only least most than total fewer"
    ),
    "more": "more other further another additional",
    "about": "about approximately around roughly",
    "hedge": (
        "nearly almost over under below above barely slightly little bit hair touch less longer "
        "shorter upward upwards excess exceeding shy much marginally well far quite"
    ),
    "nth": "first second third last single",
    "way": "incoming outgoing inbound outbound cell cellular mobile direct private encrypted",
    "kind": "voice video audio brief short unanswered",
    "joined": "connected",
    "phone": "phone phones telephone cellphone app application",
    "holder": "number numbers account accounts user username device handset id identifier",
    "contact": "contact",
    "party": "party",
    "adv": "also then",
    "long": "long",
    "duration": "duration length",
    "saved": "saved displayed shown listed known named",
    "as": "as",
    "app": (
        "whatsapp signal telegram viber skype facetime instagram snapchat messenger facebook wickr "
        "discord groupme threema teams wechat kik tiktok twitter zoom session"
    ),
    "message": (
        "message messages text texts sms mms imessage imessages email emails e-mail e-mails"
    ),
    "chat": "chat chats group",
    "call": "call",
    "calls": "calls",
    "contacts": "communication communications",
    "to": "to",
    "from": "from",
    "with": "with",
    "by": "by",
    "at": "at",
    "of": "of",
    "on": "on",
    "in": "in",
    "via": "via through",
    "using": "using",
    "during": "during throughout",
    "between": "between",
    "for": "for",
    "and": "and",
    "or": "or",
    "either": "either",
    "before": "before after until till since",
    "prior": "prior",
    "opens": "starting beginning commencing",
    "period": "period",
    "night": "night",
    "part": "day date evening morning afternoon hour hours month start end",
    "early": "early late",
    "later": "later thereafter afterwards afterward",
    "shortly": "shortly soon moments minutes seconds",
    "inclusive": "inclusive",
    "days": "days weeks",
    "small": "back briefly directly",
    "times": "times twice once",
    # the acts
    "told": "told",
    "wrote": "wrote texted messaged emailed e-mailed replied responded asked written",
    "said": "said",
    "sent": "sent",
    "send": "send",
    "called": "called phoned telephoned dialed",
    "placed": "placed made initiated",
    "received": "received got",
    "answered": "answered",
    "missed": "missed declined rejected",
    "exchanged": "exchanged",
    "spoke": "spoke talked",
    "stayed": "stayed remained",
    "line": "line",
    "contacted": "contacted",
    "communicated": "communicated corresponded",
    "communicate": "communicate correspond exchange speak",
    "had": "had has have",
    "was": "was were",
    "did": "did",
    "there": "there",
    "used": "used",
    "records": "recorded logged",
    "record": "record records logs",
    "shows": "contain contains show shows hold holds",
    "log": "log history",
    "dump": "extraction data",
    "took": "took",
    "place": "place",
    "receive": "receive make",
    "began": "began started",
    "ended": "ended",
    "arrived": "arrived came passed",
    "lasted": "lasted",
    "lasting": "lasting",
    "hung": "hung",
    "left": "left",
    "voicemail": "voicemail",
    "dated": "dated",
    "up": "up",
    "words": "words address question",
    "names": "names",
    "is": "is",
    "entry": "entry",
    "share": "part full",
    "sort": "kind type sort",
    "reading": "reading saying stating asking writing read stated containing",
}
_KIND = {word: kind for kind, words in _WORDS.items() for word in words.split()}
# apps and messages whose name is in capitals, never "HOLD" or "FIRST" of a person's label
_CAPITALS = frozenset({"SMS", "MMS", "RCS", "ID", "PHONE"})
_KIND["rcs"] = "message"
# where a listed word with a capital is somebody's name: "told Said on June 2", "to DAY, (quote)"
_BEFORE_A_NAME = frozenset({"told", "wrote", "sent", "to", "and", "or", "with", "from"})
_AFTER_A_NAME = frozenset(
    "comma colon stop quote and or on at in by for from to with during that about via using".split()
)
# a noun of the lists in full capitals, with no "the" before it: "sent DAY a message"
_SURNAMES = frozenset(
    "part night party long place shows early small line days times words names share sort period "
    "duration saved dump voicemail".split()
)
_ACTS = frozenset("told wrote said sent called exchanged spoke contacted communicated".split())
# every word for an act that a name right after it did not do: "sent DIAZ (quote)", "answered DIAZ"
DONE_TO = tuple(w for w, k in _KIND.items() if k in _ACTS | {"answered", "send"})
_NO_NAMES = frozenset(  # "by Text", "to Him", "from Mobile": things and pronouns
    "app message chat phone holder call calls record records log contacts entry way kind him her "
    "they".split()
)

_ZONE = (
    r"(?:UTC|GMT)(?:\s?[+\u2212-]\s?\d{1,2}(?::?\d{2})?)?|AK[SD]T|HST|[ECMP][SD]?T|"
    rf"{CITY_TIME}|"
    r"(?i:(?:eastern|central|mountain|pacific)(?:\s+(?:standard|daylight))?(?:\s+(?:time|zone))?|"
    r"(?:(?:local|phone(?:['\u2019]s)?|device(?:['\u2019]s)?)\s+time))"
)
_NUMBER = (
    r"(?:\d{1,3}|an?|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|"
    r"fourteen|fifteen|sixteen|seventeen|eighteen|nineteen|twenty|thirty|forty|fifty|half|ninety|"
    r"sixty|seventy|eighty|hundred)"
)
_UNIT = r"(?:seconds?|secs?\b\.?|minutes?|mins?\b\.?|hours?|hrs?\b\.?)"
_LENGTH = (
    rf"(?!an?\s+second\b){_NUMBER}(?:[\s-]+(?:and\s+)?{_NUMBER}){{0,5}}[\s-]+{_UNIT}"
    rf"(?:,?\s+(?:and\s+)?{_NUMBER}(?:[\s-]+{_NUMBER}){{0,2}}(?:[\s-]+{_UNIT})?(?=[\s.,;]|$)){{0,2}}"
)
_MONTH = (
    r"(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|"
    r"sept?(?:ember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)"
)
_WEEKDAY = r"(?:mon|tues|wednes|thurs|fri|satur|sun)day"
_HOLIDAY = (
    r"(?:christmas|thanksgiving|easter|halloween|independence|labor|memorial|"
    r"new\s+year['\u2019]s|valentine['\u2019]s)"
)
_POSSESSIVE = r"['\u2019\u2018\u02bc\u00b4`\u2032\uff07]"
_ITEM = r"(?:Item|Exhibit|Phone|Device)"

# a claim's parts that are more than one word, first match wins
_PARTS: tuple[tuple[str, str], ...] = (
    ("quote", r"\s{3,}"),
    ("space", r"\s+"),
    ("him", r"(?i:each\s+other|one\s+another)\b"),
    ("none", r"(?i:whatsoever|at\s+all|by\s+any\s+means)\b"),
    (
        "clock",
        r"(?i:\d{1,2}(?::\d{2}){1,2}(?:\s*[ap]\.?m\b\.?)?|\d{1,2}\s*[ap]\.?m\b\.?|noon\b|midnight\b|"
        r"\d{1,2}(?=\s*(?:and|to|[-\u2013])\s*\d{1,2}(?::\d{2})?\s*[ap]\.?m\b))",
    ),
    (
        "date2",
        rf"(?i:{_MONTH}\b\.?\s+\d{{1,2}}(?:st|nd|rd|th)?\b(?:,?\s+\d{{4}}\b)?|{_MONTH}\b\.?,?\s+\d{{4}}\b|"
        # "In March and April 2026": a month in a run of months, never a person (find W30)
        rf"\b(?-i:March|May)\b(?=(?:\s*(?:,\s*and|,|and|through|thru|to|[-\u2013])\s*{_MONTH}\b)+"
        rf"\.?,?\s+(?:19|20)\d{{2}}\b(?![\d-]))|"
        r"\b(?-i:January|February|April|June|July|August|September|October|November|December)\b|"
        r"\b(?:19|20)\d{2}\b(?![\d-])|\b\d{1,4}[/-]\d{1,2}[/-]\d{1,4}\b)",
    ),
    ("length", rf"(?i:\b{_LENGTH}\b)"),
    ("weekday", rf"(?![A-Z]{{2}})(?i:{_WEEKDAY})\b"),
    ("holiday", rf"(?i:{_HOLIDAY}(?:\s+eve)?)\b"),
    (
        "address",
        r"\+?(?:\(\d{3}\)|\d)(?:[\s().-]{0,2}\d){5,}\b(?![@_]|\.\w)|#\d+\b|\b\d{4,}\b(?![@_]|\.\w)",
    ),
    ("zone", rf"(?:{_ZONE})(?![\w'\u2019-])"),
    ("app", r"(?:LINE|Line|(?i:microsoft\s+teams|facebook\s+messenger|wickr\s+(?:pro|me)))\b"),
    ("item", rf"{_ITEM}\s+\d{{1,3}}\b"),
    ("name", r"(?:Person|Account|Unit)\s+\d{1,3}\b|(?:Mr|Mrs|Ms|Dr|St|Jr|Sr)\."),
    ("about", r"(?i:approx)\."),
    (
        "num",
        r"(?i:\b(?:twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety)-\w+)\b|\b\d{1,3}(?:,\d{3})*\b(?![\w@._-]*[\w@])",
    ),
    ("poss", rf"{_POSSESSIVE}(?i:s\b)?"),
    ("comma", r","),
    ("colon", r":"),
    ("stop", r"[.!?;]"),
    ("lp", r"[(\[]"),
    ("rp", r"[)\]]"),
    ("word", r"(?!\u02bc)[\w@+&#](?:(?!\u02bc)[\w@+&#]|[.:/_+-](?=[\w@.:/_]))*"),
)
_NEXT_RE = re.compile(r"\s+(?:The\s+(?:call|two)|They|It)\b")
_PART_RE = re.compile("|".join(f"(?P<p{i}>{rx})" for i, (_, rx) in enumerate(_PARTS)))


@dataclass(frozen=True)
class Token:
    """One part of a sentence: its kind and where it stands."""

    kind: str
    start: int
    end: int


def _of_a_word(word: str) -> str:
    low = word.casefold()
    if len(word) > 1 and word.isupper() and word not in _CAPITALS and _KIND.get(low) != "app":
        return "name"  # "the SECOND PHONE", "the WORK NUMBER"
    if (kind := _KIND.get(low)) is not None:
        return kind
    if any(c.isupper() for c in word):
        return "name"
    return "address" if re.search(r"[\d@_]|[a-z]\.[a-z]", word) else "other"


def tokens(text: str, marked: tuple[int, int, str]) -> list[Token]:
    """The parts of the text. `marked` is the span the caller reads and the kind the
    grammar knows it by; whatever else is a date is `date2` and a length `length`."""
    out: list[Token] = []
    at, end = 0, len(text)
    while at < end:
        if at == marked[0] and marked[0] < marked[1]:
            out.append(Token(marked[2], *marked[:2]))
            at = marked[1]
            continue
        limit = marked[0] if at < marked[0] < end else end
        m = _PART_RE.match(text, at, limit)
        if m is None:
            out.append(Token("other", at, at + 1))
            at += 1
            continue
        kind = _PARTS[int((m.lastgroup or "p0")[1:])][0]
        if kind == "word":
            kind = _of_a_word(m.group(0))
        if kind != "space":
            out.append(Token(kind, m.start(), m.end()))
        if kind == "clock" and m.group(0)[-1] == "." and _NEXT_RE.match(text, m.end()):
            out.append(Token("stop", m.end() - 1, m.end()))  # "at 9 p.m. The call lasted ..."
        at = m.end()
    return out


# --- the sentences ---------------------------------------------------------------------------

# Each line is a name and what it is made of. A word in small letters is a kind of token, a name
# in capitals another line; "?" is once or not at all, "*" any number of times, "|" is or.
GRAMMAR = """
THE = the | a
KIND = kind | way | nth
WHO = him
    | THE? KIN* (saved as? | as)? ID ALSO*
    | (OWNER | THE | her) LINE (comma ID)? ALSO*
    | THE party saved? as? ID ALSO*
    | THE party at THE? KIN* address
KIN = app | phone | holder | contact
LINE = KIN* (phone | holder | contact)
OWNER = THE? (name+ phone? | item | address) poss | her
ID = name+ phone? | item | address | quote address?
ALSO = (comma | at) THE? KIN* colon? address comma?
     | lp quote? THE? KIN* colon? (address | name | quote) rp
     | KIN+ colon? (address | name) comma?
     | comma THE KIN+ (saved as? | THE call log names) (name+ | quote) comma?
WHOM = WHO ((comma | and | or | comma and) WHO)*

HEDGE = (about | more | hedge | KIND | num | THE | in | of | not hedge)*
LEN = HEDGE length | own
CLOCK = (about | hedge)* clock (zone | comma zone | lp zone rp)?
TIME = at? CLOCK
     | about? between CLOCK and CLOCK
     | about? from CLOCK (to | before) CLOCK
     | shortly? before CLOCK (and before CLOCK)?
     | num before CLOCK
     | by CLOCK
SOON = (HEDGE length | shortly) later comma?
PART = THE? that? early* (part | night)+ of
DAY = (weekday comma?)? date
OPEN = (weekday comma?)? openday
RANGE = (weekday comma?)? range
ON = (on | in | during) PART? DAY
   | on? that num? (part | night)+ comma DAY
   | on THE? holiday (part | night)? comma DAY
   | (between | from | during | in | on | for)? RANGE
   | (between | from) CLOCK on RANGE
   | (during | in | for | via) THE (KIND | num)* period (of | from | between)? RANGE
   | (on | in) PART? OPEN
   | prior to OPEN
   | (on or)? (before | by | from | opens | opens (on | in)) OPEN
   | opens on RANGE
DATED = SOON? (TIME comma?)? ON AFTER_DATE
BARE = PART? DAY AFTER_DATE
AFTER_DATE = (comma THE weekday comma?)? (comma? TIME)?
             (comma? zone | lp zone rp)? (comma? in THE? zone)? (comma? inclusive)? (FALLS | comma)?
FALLS = comma FALL comma | comma later that part comma
FALL = (THE | num | about)* (part | night | days) (before | of) THING
THING = (THE | her | name+ poss) (name | other)
WHEN = DATED | lp (DATED | BARE) rp | TIME

APP = (on | by | via | using | in) either? THE? her? KIND* OWNER?
      (app | phone | way* message | chat | call | calls | log | dump | record)+
      ((comma | or | and) on? either? (app | message))* ID?
    | (on | via) (THE | her)? OWNER? (KIND? name+ phone? | item | KIN+ | address)
# where a message is: never "by phone" or "on a call", which say it was spoken
MAPP = (on | by | via | using | in) either? THE? her? KIND* OWNER?
       (app | way* message | chat | log | dump | record)+
       ((comma | or | and) on? either? (app | message))* ID?
     | (on | via) (THE | her)? OWNER?
       (KIND? name+ phone? | item | KIN* (holder | contact) | address)
     | (on | via) OWNER KIN* phone
QTY = (num | nth | no | about num | hedge num | at num | no more num | not more num)+
COUNT = (THE | OWNER)? QTY?
TEXTS = (OWNER QTY?)? NOTES
NOTES = THE? NOTE
NOTE = (QTY | more)? MESSAGES
MESSAGES = CLOCK? (way | records)* app* way* message+
CALLS = COUNT more? CLOCK?
        (KIND | joined | records | app | phone | own | length | early | part | night | weekday)*
        (call | calls) (of LEN)?
CONTACT = COUNT app* (contact | contacts) (of no num? sort)? none?
HISTORY = COUNT (call | calls) log
QUOTE = (that | and)? (reading | said)? (comma? in share)?
        THE? (words | holder)? comma? colon? quote
# what may stand around an act: who, where, on what app and when
BIT = comma? (to | from | with | by | between) WHOM | comma? at DEVICE
    | comma? (small | num? times | APP | WHEN | (via | using) WHO comma)
BITS = BIT* comma?
# and, for a message, its own words; words said on a call are no message's
SAID = (comma? (to | from | with | by | between) WHOM | comma? at DEVICE | comma? QUOTE
     | colon quote | comma? (small | num? times | MAPP | WHEN | (via | using) WHO comma))* comma?

# what a sender's own message says of itself. "Sent DIAZ the messages from ORLOV" passes on
# someone else's, so after the message only a phone, a number or an account follows "from"
SENDS = WHOM ((with | from) WHOM)? OUT (from WHO OUT)? OWN?
      | ((with | from) WHOM)? OUT (from WHO OUT)? TO? OWN? TO? (from DEVICE OUT)?
TO = to WHOM OUT
OWN = (a | her)? NOTE OUT (from DEVICE OUT)? | the NOTE OUT (from (the | her) DEVICE OUT)?
OUT = (comma? QUOTE | colon quote | comma? by THE (app | KIND)* message to WHOM
    | comma? (small | num? times | MAPP | WHEN | (via | using) WHO comma))* comma?
DEVICE = (THE | her)? OWNER? (KIN+ | name+ phone) ALSO* | item | address

WROTE = WHOM ADV* (wrote | told | said | sent) SENDS
      | WHOM ADV* did not (message | send) SENDS
      | WHOM ADV* used (WHO | app) to (message | send) SENDS
      | WHOM ADV* answered WHOM APP? (comma | colon) quote SAID
GOT = WHOM ADV* was ADV* (sent | wrote | told) FROM NOTES? FROM
    | WHOM ADV* received SAID (TEXTS | colon? THE? quote) SAID ((sent | wrote) SAID)?
FROM = (comma? (from | by) WHOM)? OUT (comma? (from | by) WHOM OUT)?
CALLED = WHOM ADV* called small? WHOM? BITS THEN?
       | WHOM ADV* was ADV* called BITS THEN?
       | WHOM ADV* did not call WHOM? BITS
       | WHOM ADV* used (WHO | app) to call WHOM? BITS THEN?
       | WHOM ADV* (placed | received | answered | missed | had | exchanged)
         BITS CALLS BITS SPLIT? THEN?
       | WHOM ADV* did not (receive | place) BITS CALLS BITS
       | WHOM ADV* spoke BITS THEN?
SHARED = WHOM ADV* exchanged WHOM? SAID TEXTS SAID
       | WHOM ADV* did not receive SAID TEXTS SAID
       | WHOM DID* contacted WHOM BITS
       | WHOM ADV* communicated BITS
       | WHOM ADV* did not communicate BITS TEXTS? BITS
       | WHOM DID* placed (num | THE)* app* contact BITS
       | WHOM ADV* had BITS (no NOTE SAID | (CONTACT | HISTORY) BITS)
THERE = there was BITS (QTY MESSAGES SAID | CALLS BITS SPLIT? | (CONTACT | HISTORY) BITS)
LOGGED = LOGS SAID TEXTS SAID ((exchanged | sent | received) SAID)?
       | LOGS BITS CALLS BITS ((exchanged | received | placed) BITS)? SPLIT? THEN?
       | LOGS BITS (CONTACT | HISTORY) BITS
       | LOGS no record of (TEXTS SAID | CALLS BITS | CONTACT BITS)
LOGS = LOG ADV* (records | record | shows) | DUMP ADV* shows
LOG = DEVICE | THE? name+ | they phone
    | (THE? OWNER | THE)? (call | calls | app | phone | name | KIND)* (log | record)
DUMP = (THE? OWNER | THE)? (call | calls | app | phone | name | KIND)* log? dump
NOUN = TEXTS SAID (WAS | took place | arrived)? SAID
     | (CALLS | CONTACT) BITS (WAS | took place | arrived)? BITS
     | (THE | OWNER)? (KIND | app | phone)* call BITS began BITS
     | OF_THE_DAY message+ SAID WAS? SAID
     | OF_THE_DAY call BITS WAS? BITS THEN?
     | CALLS BITS that? LASTED BITS HUNG?
     | THE (KIND | app)* (message | call) of DAY BITS WAS BITS THEN?
WAS = was ADV* (answered | missed | KIND | joined | sent | received | placed | exchanged
          | records | wrote)?
OF_THE_DAY = (THE | OWNER) date (KIND | app | phone)*
SPLIT = (comma | colon) num KIND and num KIND
      | comma num of him (CALLS | placed by WHOM)
# how long a call lasted, that it was answered, and how it ended
THEN = comma? (that | and)? (was? (answered | joined) and)? LASTED BITS HUNG?
     | comma? and THE call LASTED BITS HUNG?
     | comma? and THE duration was LEN
     | for LEN BITS HUNG?
     | comma? and (THEY | WHOM)? SPOKE WITH? for LEN WITH? APP? (comma? ON)? HUNG?
     | comma? and WHOM answered APP?
     | comma? that was? (answered | missed | KIND | joined)
     | comma? and left THE KIND* voicemail
     | comma? HUNG
THEY = they | THE num
SPOKE = (small | num)* spoke | was? joined | stayed? on THE (line | phone | call)
WITH = (to | with | between) NAMED ((comma | and) NAMED)* | small
NAMED = him | THE? KIN* (saved as? | as)? ID ALSO* | THE? (name+ phone? | item) poss KIN+
LASTED = (lasted | lasting) LEN
HUNG = and hung up | and ended TIME
DID = small | num | nth | KIND | adv
ADV = more | not | small | num | KIND | adv | comma using WHO comma

ACT = WROTE | GOT | CALLED | SHARED | THERE | LOGGED | NOUN
FRAME = LOGS that
ONE = FRAME? (DATED | BARE) (colon | APP comma)? ACT
    | FRAME? (APP comma)? ACT (comma? DAY | comma FALL)?
    | in THE (app | KIND)* message (sent ON AFTER_DATE | dated DAY comma?) WROTE
    | between WHOM comma? THERE
    | THE KIND entry in THE? OWNER? call? (log | record) is CALLS BITS
    | OWNER date (app | KIND)* message SAID told WHOM that any+
    | DATED
# a second sentence tells only how that call went: no day, no time, no app and nobody new
AFTER = (THE call | they) ((joined | was joined | answered | was answered) and)? LASTED HUNG?
      | THEY SPOKE WITH? for LEN HUNG?
      | THE call was (answered | missed | KIND | joined)
WHOLE = ONE (stop AFTER)* stop?
"""


def _lines(source: str) -> dict[str, str]:
    out: dict[str, str] = {}
    name = ""
    for raw in source.strip().splitlines():
        if raw.startswith("#"):
            continue
        if (m := re.match(r"([A-Z_]+)\s+=(.*)", raw)) is not None:
            name = m[1]
            out[name] = m[2]
        else:
            out[name] += raw
    return out


class _Line:
    """One line of the grammar as nested tuples: ("or", ...), ("seq", ...), ("?", x), ("*", x),
    ("+", x), ("is", kind) and ("line", name)."""

    def __init__(self, text: str) -> None:
        self.parts = [*re.findall(r"\w+|\S", text), ""]
        self.at = 0

    def _take(self) -> str:
        self.at += 1
        return self.parts[self.at - 1]

    def read(self) -> tuple[Any, ...]:
        sides = [self._seq()]
        while self.parts[self.at] == "|":
            self._take()
            sides.append(self._seq())
        return ("or", *sides)

    def _seq(self) -> tuple[Any, ...]:
        out: list[tuple[Any, ...]] = []
        while (part := self.parts[self.at]) not in ("", "|", ")"):
            self._take()
            if part == "(":
                item = self.read()
                if self._take() != ")":
                    raise ValueError(f"an open bracket in {self.parts}")
            else:
                item = ("line" if part.isupper() else "is", part)
            while self.parts[self.at] in ("?", "*", "+"):
                item = (self._take(), item)
            out.append(item)
        return ("seq", *out)


@cache
def _grammar() -> dict[str, tuple[Any, ...]]:
    return {name: _Line(text).read() for name, text in _lines(GRAMMAR).items()}


# never among the words a message told somebody: another date or quote, or a new sentence
_NEVER_FREE = frozenset({"date", "date2", "quote", "stop", "openday", "range", "own"})


MAX_PARTS = 400  # a claim is a sentence or two; reading grows with the square of its length


class _Reader:
    """Every place each line can end from each place it can start, worked out once each: the
    time grows with the length of the sentence, never with the ways to read it."""

    def __init__(self, kinds: Sequence[str]) -> None:
        self.kinds = kinds
        self.lines = _grammar()
        self.known: dict[tuple[str, int], frozenset[int]] = {}
        self.furthest = 0

    def line(self, name: str, at: int) -> frozenset[int]:
        if (got := self.known.get((name, at))) is None:
            got = self.known[name, at] = self._ends(self.lines[name], at)
        return got

    def _ends(self, item: tuple[Any, ...], at: int) -> frozenset[int]:
        what = item[0]
        if what == "is":
            if item[1] == "any":  # what a message told: any words, but no date and no quote
                free = at < len(self.kinds) and self.kinds[at] not in _NEVER_FREE
                return frozenset((at + 1,)) if free else frozenset()
            if at < len(self.kinds) and self.kinds[at] == item[1]:
                self.furthest = max(self.furthest, at + 1)
                return frozenset((at + 1,))
            return frozenset()
        if what == "line":
            return self.line(item[1], at)
        if what == "or":
            return frozenset().union(*(self._ends(side, at) for side in item[1:]))
        if what == "seq":
            ends = frozenset((at,))
            for part in item[1:]:
                ends = frozenset().union(*(self._ends(part, e) for e in ends))
            return ends
        if what == "?":
            return self._ends(item[1], at) | {at}
        seen: set[int] = set()
        new = {at} if what == "*" else set(self._ends(item[1], at))
        while new:
            seen |= new
            new = {e for n in new for e in self._ends(item[1], n)} - seen
        return frozenset(seen)


def listed(word: str) -> bool:
    """True for a word on the lists, in any case."""
    return word.casefold() in _KIND


def names(text: str) -> list[tuple[int, int]]:
    """Where the text writes a name: words the grammar takes for one by their capitals. A word on
    the lists ("Said", "DAY") is one only where a person stands: "told Said on June 2"."""
    parts = tokens(text, (0, 0, ""))
    kinds = ["start", *(t.kind for t in parts), "stop"]
    out = []
    for i, t in enumerate(parts, 1):
        word = text[t.start : t.end]
        before, after = kinds[i - 1], kinds[i + 1]
        if listed(word):
            person = (
                word[0].isupper()
                and word not in _CAPITALS
                and _KIND[word.casefold()] not in _NO_NAMES
                and (
                    (before in _BEFORE_A_NAME and (after in _AFTER_A_NAME or after in _ACTS))
                    # "told DIAZ, DAY, and ORLOV", "On June 2, DAY told DIAZ", "DIAZ (DAY)"
                    or (
                        before == "comma"
                        and (after in ("comma", "and") or after in _ACTS)
                        and _KIND[word.casefold()] != "reading"
                    )
                    or (
                        word.isupper()
                        and _KIND[word.casefold()] in _SURNAMES
                        and before not in ("the", "a", "her", "poss", "name")
                    )
                    # "sent SAID the message (quote)", beside a word in small letters
                    or (
                        word.isupper()
                        and _KIND[word.casefold()] in _ACTS
                        and before in ("told", "sent", "to")
                        and not text[parts[i - 2].start : parts[i - 2].end].isupper()
                    )
                    # "SAID asked REYES, (quote)": two acts cannot open a sentence
                    or (
                        word.isupper()
                        and _KIND[word.casefold()] in _ACTS
                        and before == "start"
                        and after in _ACTS
                        and not text[parts[i].start : parts[i].end].isupper()
                    )
                    or (before == "lp" and after == "rp")
                )
            )
        else:
            person = t.kind == "name"
        if person:
            out.append((t.start, t.end))
    return out


def unread(text: str, parts: Sequence[Token]) -> str | None:
    """The first words no whole sentence of the grammar holds at their place, or None when the
    whole text is one of them."""
    if len(parts) > MAX_PARTS:
        return "a claim this long"
    kinds = [t.kind for t in parts]
    if "quote" in kinds and "not" in kinds[: kinds.index("quote")]:
        return "not"  # "did not send DIAZ (quote)": the words were sent some other day, or never
    reader = _Reader(kinds)
    if len(parts) in reader.line("WHOLE", 0):
        return None
    for t in parts:
        if t.kind == "other":
            return text[t.start : t.end]
    first = min(reader.furthest, len(parts) - 1)
    if first < 0:
        return "the claim"
    return " ".join(text[parts[max(0, first - 1)].start : parts[first].end].split()) or "the quote"
