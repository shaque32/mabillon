"""The day of a paragraph that writes none: a model names the earlier sentence, code checks it.

"At 9:14 p.m. he texted ROSS" stands in one paragraph and its date in an earlier one. Word lists
cannot tell whether that date is this paragraph's day: strict enough to be never wrong, they found
one day in four (2026-12-24). So the case's model reads the document once, before any claim is
proposed, and names for such a paragraph the earlier paragraph that writes its day, the date, and
the words that tie the two.

Code keeps an answer only when
- the paragraph writes no date itself, and is named once;
- the other one stands before it in the same document and writes that date word for word, outside
  quoted words. It is the only date there, with its year, and nothing else in that paragraph could
  be a day, a list, a range or another choice ("or March 6", "before", "about", "the next day").
  A second date may stand in another sentence when the times show which one is meant;
- the tie is the paragraph's own words;
- the paragraph holds nothing that could move the day ("on Monday", "the 7th", "later", "that
  week"), and where words of time stand, in either sentence, only words known to keep to the day
  ("possibly on", "usually at" are not among them: core/claims/day_words.py); and
- no time told since the date may lie past a midnight, by the clock or by a length ("within four
  hours of that call"), and each can be placed ("1:15" cannot). Times are read in the order they
  are told (`_past_a_midnight`): one earlier than the last is another day, unless the words go
  back, and after 10 p.m. nothing without a time of its own keeps the day.
Everything else is dropped, right days among them: a wrong day is worse than none. The claim then
says no day, and Set up points that out (core/claims/pointers.py). The dated sentence goes to the
claim model as the paragraph's one earlier place (core/claims/places.py). That model may still
leave the date out, and the claim page names the paragraph a date came from.

The job runs only when its signed prompt is there, and only in a case on the cloud model: no local
model has passed the test for it. When the call fails, or the document is too long for one call,
it goes on without days and the end of the proposal says so. A key, credit, rate or network
failure stops the proposal as in every other job. It never proposes, changes or judges a claim.
"""

from __future__ import annotations

import re
import sqlite3
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, StrictInt, StrictStr, ValidationError

from core.audit._llm_json import (
    PROMPTS_DIR,
    BadModelOutput,
    CallRecorder,
    JsonModel,
    fill_prompt,
    load_prompt,
    model_run_id,
    required_placeholders,
    run_json_call,
)
from core.audit._local_model import open_job_run
from core.claims import day_words, places, pointers
from core.claims.extract import span_in, span_pattern
from core.claims.places import Place
from core.contracts import GovDocParagraph, ModelRun
from core.timeline import stated

DAY_RULES_VERSION = "1.0.0"
PROMPT_FILE = "claim_days.md"
PURPOSE = "claim days"
MAX_DAYS = 400
# The longest prompt sent. Opus 5.5 reads 1,000,000 tokens, about 2.5 million characters, and the
# API takes 32 MB (Anthropic's documentation, 2026-12-24). At one token for every character, far
# worse than any text, this still fits.
MAX_PROMPT_CHARS = 600_000
# The most paragraphs without a date asked about at once. An answer may hold 16,000 tokens, the
# model's thinking included. A day takes up to 170 characters, about 150 tokens at the 0.88 tokens
# a character billed on 2026-12-24 (claim proposal, medium effort), so about 107 days fit. On 11
# development documents the model named a day for 17% of these paragraphs (headings, footnotes and
# table rows count too), so at 600 the answer is about full. An answer cut off before that ends the
# same way: no days, and the proposal says so.
MAX_UNDATED = 600
MAX_ANSWER_CHARS = 80_000
# 16,000 tokens took about 160 seconds at that run's speed; every other call gives up after 120.
TIMEOUT_SECONDS = 600.0

DAYS_SCHEMA: dict[str, object] = {
    "type": "object",
    "properties": {
        "days": {
            "type": "array",
            "maxItems": MAX_DAYS,
            "items": {
                "type": "object",
                "properties": {
                    "paragraph": {"type": "integer"},
                    "from": {"type": "integer"},
                    "date": {"type": "string", "minLength": 1, "maxLength": 60},
                    "tie": {"type": "string", "minLength": 1, "maxLength": 300},
                },
                "required": ["paragraph", "from", "date", "tie"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["days"],
    "additionalProperties": False,
}


class _DayOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    paragraph: StrictInt
    source: StrictInt = Field(alias="from")
    date: StrictStr = Field(min_length=1, max_length=60)
    tie: StrictStr = Field(min_length=1, max_length=300)


class _DaysOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    days: list[_DayOut] = Field(max_length=MAX_DAYS)


def _validate(obj: dict[str, Any]) -> list[_DayOut]:
    try:
        return _DaysOut.model_validate(obj).days
    except ValidationError as e:
        raise BadModelOutput(f"wrong shape: {e.errors(include_url=False)}", None) from None


@dataclass(frozen=True)
class NotKept:
    """A day or a link the model named that code did not keep."""

    paragraph_id: str | None  # None when the whole answer was unusable
    reason: str
    model_call_id: str | None


# ---------------------------------------------------------------- one certain day

# Two questions, asked of whole paragraphs and not of one wording at a time. Does the earlier one
# write exactly one full calendar date, and nothing else that could be a day? Does the undated one
# hold nothing that could put it on another day? What code cannot place counts against the day.

_PART = r"(?:morning|afternoon|evening|night)"
_DAY = rf"(?:day|date|{_PART})"
_NTH = (
    r"(?:first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth|eleventh|twelfth|"
    r"(?:thir|four|fif|six|seven|eigh|nine)teenth|twentieth|thirtieth|(?:twenty|thirty)[\s-]\w+)"
)
_SMALL = r"(?<![\w-])(?:[2-9]|1[01]|two|three|four|five|six|seven|eight|nine|ten|eleven)"
# Words that keep to the day, or measure from it in minutes or a few hours: "later that night",
# "the night of the robbery", "the evening he left", "ten minutes later", "later identified as"
_KEEPS = re.compile(
    r"\b(?:(?:later|earlier)\s+(?:on\s+|in\s+)?)?(?:the\s+same|that(?:\s+same)?)\s+"
    rf"(?:{_DAY}|occasion)\b"
    rf"|\b(?:in|during)\s+the\s+(?:early\s+|late\s+)?{_PART}(?:\s+hours)?\b"
    rf"|\bthe\s+(?:early\s+|late\s+)?{_DAY}(?:\s+hours)?\s+(?:of\s+)?(?!the\s+{_NTH}\b)"
    r"(?=(?:the|his|her|their|its|an?|he|she|they|it|I|we)\b|#|(?-i:[A-Z]))"
    r"|\b(?:minutes?|seconds?|moments?|(?:an|one)\s+hour)\s+(?:later|earlier|before|after|prior)\b"
    rf"|{_SMALL}\s+hours(?:\s+(?:later|earlier|before|after))?\b"
    r"|\b(?:later|subsequently|afterwards?)\s+(?:identified|determined|learned|confirmed|known)\b"
    r"|\bno\s+(?:later|earlier)\s+than\b|\byears?[\s-]old\b|\byears?\s+of\s+age\b",
    re.IGNORECASE,
)
_MONTH = (
    r"(?i:january|february|april|june|july|august|september|october|november|december)|March|MARCH"
    r"|May|MAY|(?:Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sept?|Oct|Nov|Dec"
    r"|JAN|FEB|MAR|APR|JUN|JUL|AUG|SEPT?|OCT|NOV|DEC)"
)
_WEEKDAY = (
    r"(?:(?i:(?:mon|tues|wednes|thurs|fri|satur|sun)days?)"
    r"|Mon|Tues?|Wed|Thu(?:rs?)?|Fri|Sat|Sun|MON|TUES?|WED|THU(?:RS?)?|FRI|SAT|SUN)"
)
_MOVES_ON = re.compile(
    r"\b(?:(?:next|following|previous|preceding)\s+(?:day|night|morning|evening|afternoon|week"
    r"|month|year)s?|(?:last|another)\s+time"
    r"|(?:the|his|her|their|its)\s+next\s+(?!(?:\w+\s+)?(?:messages?|texts?|calls?|replies|reply"
    r"|e-?mails?|photos?|photographs?|minutes)\b)\w+"  # "his next visit"
    r"|(?:days?|nights?|weeks?|months?|years?|hours)\s+(?:later|after|before|earlier|ago|prior)"
    r"|tomorrow|yesterday|overnight|later|earlier|afterwards?|subsequent(?:ly)?|thereafter"
    r"|eventually|previous(?:ly)?|prior\s+to|ago|before\s+long)\b",
    re.IGNORECASE,
)
# Anything else that could name a day, or a stretch of them
_A_DAY = re.compile(
    r"\b(?i:(?:week|work|birth|holi|pay|to|every)?days?|(?:to|fort|week)?nights?(?!\s+(?:clerk|guard|manager|watchman|porter|club)\b)|mornings?"
    r"|afternoons?|evenings?|dates?|weekends?|weeks?|months?|years?|daily|nightly|weekly|monthly"
    r"|yearly|anniversary|occasions?)\b"
    r"|(?<!\d{4} )(?<!:\d\d )\b(?i:hours|hrs)\b"  # "48 hours on", but not "1712 hours"
    r"|\bprior\b"  # not the surname
    rf"|\b{_WEEKDAY}\b|\b(?:{_MONTH})\b"
    r"|\b(?i:(?:on|by|at|over|until|since|before|after)\s+(?:christmas|thanksgiving|easter|halloween"
    r"|new\s+year)|(?:christmas|new\s+year\S*)\s+eve"
    r"|(?:in|during|over|that|this|last|next)\s+(?:the\s+)?(?:spring|summer|autumn|fall|winter))\b"
    # "the 7th", but not "7th Street"; "on the 7"
    r"|\b\d{1,2}(?i:st|nd|rd|th)\b(?!\s+(?i:st|street|ave|avenue|road|floor|circuit|district"
    r"|precinct|place|grade)\b)"
    r"|\b(?i:on)\s+the\s+\d{1,2}(?=\s*(?:[,.;)]|$|at\b)|\s+[A-Z])"
    # "on the seventh", but not "on the second phone"
    rf"|\b(?i:on|of|by|until|till|through|since|from|before|after|between|about)\s+the\s+(?i:{_NTH})"
    r"(?=\s*(?:[^\w\s]|$)|\s+(?:[A-Z]|(?:he|she|they|it|there|the|an?|his|her|their|we|at|around"
    r"|about|between|and|or|to|when|while|of|in|with|was|were)\b))"
    rf"|\b(?i:the\s+(?!first|second|third){_NTH})(?=\s*(?:[^\w\s]|$)|\s+[A-Z])"
    # "3/7", "on 3.7", "2026.03.07", "in 2025"
    r"|\b(?i:on)\s+\d{1,2}[.-]\d{1,2}(?![\d:])"
    r"|(?<![\d/.-])(?:\d{1,4}/\d{1,2}(?:/\d{1,4})?|\d{1,4}[.-]\d{1,2}[.-]\d{2,4}|20\d{6})"
    r"(?![\d/-]|\.\d)"
    # "9MAR2026", "09 MAR26", "MAR9"
    r"|(?:\d|(?<![^\W\d_]))(?i:jan|feb|mar|apr|may|jun|jul|aug|sept?|oct|nov|dec)(?=\d)"
    r"|\d(?i:jan|feb|mar|apr|may|jun|jul|aug|sept?|oct|nov|dec)\b"
    r"|\b(?i:in|of|since|during|from|until|by|early|late|mid|before|after|or|and|to|through)[\s-]+"
    r"(?:19|20)\d\d\b(?!\s*(?i:hours|hrs)|\s+[A-Z])"
)


def _could_move(text: str) -> bool:
    """True when the text, quoted words aside, holds anything that could be a day of its own."""
    kept = _KEEPS.sub(" _ ", " ".join(pointers._unquoted(text).split()))
    return (_MOVES_ON.search(kept) or _A_DAY.search(kept)) is not None


_OF_ITS_DAY = re.compile(
    rf"(?:\b(?:the\s+)?(?:early\s+|late\s+)?(?:{_DAY})(?:\s+hours)?\s+of\s*"
    rf"|\b{_WEEKDAY}(?:\s+{_PART})?\s*,?\s*)$",
    re.IGNORECASE,
)
# "before March 5", "not on March 5", "by 9 p.m. on March 5": not that day, or not only that day
_HEDGE = re.compile(
    r"\b(?:before|after|since|until|till|through|from|by|to|prior|about|around|approximately|near|or"
    r"|nor|and|not|than|except|between|either|neither|as|for"
    r"|starting|beginning|commencing|ending|effective)\s*$"
    r"|\b(?:before|after|since|until|till|through|from|by|prior\s+to|than)\s+(?:about\s+|around\s+"
    r"|approximately\s+)?(?:\d{1,2}(?::?\d\d)?\s*(?:[ap]\.?\s?m\b\.?|hours|hrs)?|noon|midnight)"
    r",?\s*$",
    re.IGNORECASE,
)
_OPENS = re.compile(
    r"(?:^|[.;:!?,()\[\]\"”]|\b[ap]\.?\s?m\b\.?|\b(?:hours|hrs))\s*$", re.IGNORECASE
)
_GOES_ON = re.compile(
    r"\s*\(\s*(?:est|approx|sic)\b"
    r"|\s*[,(]?\s*(?:(?:and/)?or\b|through\b|thru\b|until\b|till\b|onwards?\b|forward\b|\?|\+"
    r"|to\s+(?:the\s+)?(?:present|date|now)\b|and\s+(?:on|onwards?|after|before)\b(?!\s+[A-Z])"
    r"|(?:and\b|to\b|[-–—&/])\s*(?:the\s+)?\d{1,2}(?![\d:]|\s*[ap]\.?\s?m\b|\s+[a-z]))",
    re.IGNORECASE,
)


# "that voicemail", "that text": told of by one of these words
_KINDS = (
    (r"calls?|voicemails?", r"call\w*|rang|rung|phoned|telephoned|dial\w*|voicemails?"),
    (
        r"(?:\w+\s+)?(?:messages?|texts?|e-?mails?)",
        r"\w*messag\w*|text\w*|e-?mail\w*|wrote|written|repl\w+|post\w*|chat\w*",
    ),
)


def _told_before(
    own: str, since: Sequence[GovDocParagraph], doc: Sequence[GovDocParagraph]
) -> bool:  # noqa: E501
    """True when "that voicemail" cannot be what the dated paragraph or one after it tells of: no
    word there speaks of one, and a paragraph before them does."""
    plain = pointers._unquoted(own)
    for noun, words in _KINDS:
        if re.search(
            rf"\b(?:after|before|to|of|answered)\s+that\s+(?:{noun})\b", plain, re.IGNORECASE
        ):
            tells = re.compile(rf"\b(?:{words})\b", re.IGNORECASE)
            if not any(tells.search(p.text) for p in since) and any(
                tells.search(p.text) for p in doc
            ):
                return True
    return False


# "after that second call", "during the robbery", "on his visit": what the tie's words point at
_POINTED = re.compile(
    r"\b(?i:that|this|those|these|the|same|his|her|their|its)\s+"
    r"((?:(?!(?:that|this|the|same|and|or|to|of|at|on|in|by|from|with|before|after|when|while|who"
    r"|had|was|were|is)\b)[a-z][a-z'’-]+\s*){1,3})"
)


def _tells_of(tie: str) -> re.Pattern[str] | None:
    """What finds, in another paragraph, the kind of record or act the tie points at: any word for
    a call or for a message, or the tie's own words. None when it names nothing ("while there")."""
    plain = pointers._unquoted(tie)
    said = " ".join(m.group(1) for m in _POINTED.finditer(plain)) or plain
    out = [
        w for noun, w in _KINDS if re.search(rf"\b(?:{noun})\b|\b(?:{w})\b", said, re.IGNORECASE)
    ]
    if not out:
        own = {w for w in re.findall(r"\b[a-z]{3,}\b", said) if day_words.names_a_thing(w)}
        # "robbery", "robbed" and "robbers" by the letters they open with
        out = [rf"{re.escape(w[: max(4, len(w) - 3)])}\w*" for w in sorted(own)]
    return re.compile(rf"\b(?:{'|'.join(out)})\b", re.IGNORECASE) if out else None


# Another dated sentence that takes nothing from the day: it tells of an arrest, a report, a
# warrant, in one of these words, gives no time, and does not count itself to the first.
_ELSEWHERE = re.compile(
    r"\b(?:signed|dated|arrested|interviewed|examined|born|issued|seized|charged|booked|obtained"
    r"|opened|rented|leased|reviewed|extracted|subpoenaed|executed|sworn|sent\s+to\s+the\s+(?:\w+\s+)?lab(?:oratory)?|report\s+(?:was|is))\b",
    re.IGNORECASE,
)
_TELLS_A_RECORD = re.compile(
    r"\b(?:messages?|messaged|texts?|texted|calls?|called|voicemails?|e-?mail\w*|wrote|repl(?:y|ied)"
    r"|answer\w*|chat\w*|phoned|telephoned|contacted|sent|received)\b",
    re.IGNORECASE,
)
_SAME_DAY = re.compile(
    r"\b(?:that|same)\s+(?:\w+\s+)?(?:day|date|night|morning|afternoon|evening|weekend|\w+day)\b",
    re.IGNORECASE,
)
_COUNTS_ON = re.compile(
    r"\b(?:again|same|so|too|also|as\s+well|likewise|both|twice|another|each|every|either|other"
    r"|did|repeat\w*|messages?|messaged|texts?|texted|calls?|called|voicemails?|e-?mail\w*|wrote"
    r"|repl\w+|answer\w*|chat\w*)\b",
    re.IGNORECASE,
)


def _proved(own: str, text: str, full: places._Day, days: Sequence[places._Day]) -> bool:
    """True when the times show which of the paragraph's dated sentences the undated paragraph
    goes on from, and the other dates belong to sentences that take no part in it: beside "On May
    4, 2026, at 3:10 p.m.", "the 3:10 p.m. text" or "At 3:19 p.m., nine minutes after that text"."""
    s, e = places._statement(text, full.s)
    plain, then = pointers._unquoted(text), places._clocks(text[s:e]) or []
    if len(then) != 1 or any(s <= d.s < e and not places._same(d.key, full.key) for d in days):
        return False
    named = places.names_a_record_of(own, text[s:e])
    for d in days:
        a, b = places._statement(text, d.s)
        if a == s:
            continue
        times = places._clocks(text[a:b])
        if times is None or any(t.at == then[0].at for t in times):
            return False
        if times and not named:
            return False
        if not times and (not _ELSEWHERE.search(plain, a, b) or _COUNTS_ON.search(plain, a, b)):
            return False
    if named:
        return True
    for a, b in places._parts(own):
        now, gaps = places._clocks(own[a:b]) or [], _lengths(pointers._unquoted(own)[a:b])
        if len(now) == len(gaps) == 1 and gaps[0] == now[0].at - then[0].at:
            return _AFTER_IT.search(own, a, b) is not None
    return False


# "On May 4, 2026, after a week without a word, VANN texted ROSS": the week lies before the date
_SILENCE = re.compile(
    r"#\s*,\s*after\s+[\w-]+\s+(?:days|weeks?|months?|years?)\s+(?:without|of)\b", re.IGNORECASE
)


def _single_day(text: str, date: str, own: str = "") -> places._Day | str:
    """Where the paragraph writes that date, its one full calendar date; or why it is not that."""
    spans = [m.span() for m in re.finditer(span_pattern(date, text), text)]
    if not spans:
        return "date not written in the earlier paragraph"
    days = places._days(text)
    here = [d for d in days if any(s < d.e and d.s < e for s, e in spans)]
    full = next((d for d in here if d.key[-1] is not None and len(d.key) == 3), None)
    if full is None:
        return "not one calendar day"
    if not all(places._same(d.key, full.key) for d in days) and not _proved(own, text, full, days):
        return "not one calendar day"
    if not stated.on_calendar(text[full.s : full.e], *full.key):  # type: ignore[arg-type]
        return "not one calendar day"
    plain, rest, at = pointers._unquoted(text), "", 0
    for d in days:
        before = " ".join(plain[: d.s].split())
        bare = _OF_ITS_DAY.sub("", before)
        on = re.sub(r"\b(?:on(?:\s+the)?|in|during)\s*$", "", bare, flags=re.IGNORECASE)
        if _HEDGE.search(on) or (on == before and not _OPENS.search(on)):
            return "the date is an end of a period or an estimate"
        if _GOES_ON.match(plain, d.e):
            return "the date is an end of a period or an estimate"
        rest += re.sub(rf"\b{_WEEKDAY}(?:\s+{_PART})?\s*,?\s*$", " ", plain[at : d.s]) + " # "
        at = d.e
    if _could_move(_SILENCE.sub("#", rest + plain[at:])):
        return "the earlier paragraph tells of more than one day"
    if not day_words.says_one_date(text):
        return "the date is an end of a period or an estimate"
    return full


_MORNING = re.compile(
    r"\b(?:morning|dawn|daybreak|sunrise|sunup|breakfast|first\s+light|(?:small|wee)\s+hours)\b",
    re.IGNORECASE,
)
_EVENING = re.compile(r"\b(?:night|evening|dusk|sunset|sundown|nightfall|supper)\b", re.IGNORECASE)
# A time code cannot place: "half past two", "at nine", "a quarter to one", "three o'clock"
_HOUR = r"(?:one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|\d{1,2})"
_UNPLACED = re.compile(
    # "ten to twelve" can be a vote or a count, "at ten to twelve" is a time
    rf"\b(?:half|quarter|(?:at|by|around|about|near|until|till|was)\s+(?:{_HOUR}|twenty(?:-five)?)"
    rf"|(?:{_HOUR}|twenty(?:-five)?)(?=\s+past\b))\s+(?:past|to|after|before|of)\s+{_HOUR}"
    r"\b(?!\s*(?::|[ap]\.?\s?m\b))"
    rf"|\bminutes?\s+(?:past|to|after|before|of)\s+{_HOUR}\b(?!\s*(?::|[ap]\.?\s?m\b|\w))"
    rf"|\b{_HOUR}\s+o\W?clock\b|\b(?:clock|bells?|it)\s+struck\b|\bhalf\s+{_HOUR}\b"
    rf"|\b(?:at|by|around|about|near|until|till)\s+{_HOUR}(?:[\s-](?:thirty|fifteen|forty-five))?"
    r"(?=\s*(?:[,.;]|$)|\s+(?:sharp|that|this|on\s+the\s+dot|exactly|he|she|they|in\s+the)\b)",
    re.IGNORECASE,
)
_ZONE = re.compile(
    rf"\b(?:{stated._ZONE_WORDS}|{day_words.ZONES}|Zulu|local\s+time)\b", re.IGNORECASE
)


@dataclass(frozen=True)
class _Hours:
    """When in the day a paragraph's words fall."""

    at: tuple[int, ...] | None  # minutes of the day; None when a time cannot be placed ("at 1:15")
    afternoon: bool
    evening: bool
    morning: bool
    zones: frozenset[str]


def _hours(text: str) -> _Hours:
    clocks, plain = places._clocks(text), pointers._unquoted(text)
    at = None if clocks is None or _UNPLACED.search(plain) else tuple(c.at for c in clocks)
    zones = {
        z.group(0).lower()
        for c in clocks or ()
        if (z := _ZONE.match(plain, re.compile(r"[\s(]*").match(plain, c.e).end()))  # type: ignore[union-attr]
    }
    return _Hours(
        at,
        any(t >= 12 * 60 for t in at or ()) or re.search(r"\bafternoon\b", plain, re.I) is not None,
        any(t >= 18 * 60 for t in at or ()) or _EVENING.search(plain) is not None,
        any(t < 12 * 60 for t in at or ()) or _MORNING.search(plain) is not None,
        frozenset("utc" if z in ("gmt", "zulu") else z for z in zones),
    )


_ONES = "one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split()  # noqa: E501
_TENS = {
    w: 10 * i
    for i, w in enumerate("twenty thirty forty fifty sixty seventy eighty ninety".split(), 2)
}
_LENGTH = re.compile(
    r"\b(?P<open>(?:more\s+than|over|at\s+least|upwards?\s+of|no\s+less\s+than|hundred(?:\s+and)?)"
    r"\s+)?(?:(?P<part>half(?:\s+an?)?|(?:a\s+)?quarter\s+of\s+an|three[\s-]quarters\s+of\s+an)"
    r"[\s-]+(?P<of>minute|hour)|(?P<n>\d+(?:[./]\d+)?)[\s-]*(?P<short>sec|min|hour|hr|h)(?:ond|ute)?s?"
    r"(?=\b|\d)|(?:(?P<tens>twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety)\s+)?(?P<word>[a-z]+(?:-[a-z]+)?)[\s-]+"
    r"(?P<unit>second|minute|hour)s?\b)(?P<more>\s+(?:and\s+(?:a\s+half|a\s+quarter|[\w-]+\s+min)"
    r"|or\s+\w+)|\d)?",
    re.IGNORECASE,
)
_AFTER_IT = re.compile(
    rf"\bafter\s+(?:that|the|his|her)\s+(?:{_KINDS[0][0]}|{_KINDS[1][0]})\b", re.I
)
_BEFORE_IT = re.compile(r"\b(?:before|earlier|prior|previous(?:ly)?|preced\w+)\b", re.IGNORECASE)
_FOLLOWS = re.compile(
    r"\b(?:after|later|then|back|since|repl(?:y|ied|ies)|answer(?:ed|s)?|respon\w+|return\w*"
    r"|follow\w*|reacted)\b",
    re.IGNORECASE,
)


def _number(word: str) -> int | None:
    word = word.lower()
    if word.isdigit() and len(word) < 20:  # int() has a limit
        return int(word)
    if word in ("a", "an"):
        return 1
    if word in _ONES:
        return _ONES.index(word) + 1
    tens, _, one = word.partition("-")
    if tens in _TENS and (not one or one in _ONES[:9]):
        return _TENS[tens] + (_ONES.index(one) + 1 if one else 0)
    return None


def _minutes(m: re.Match[str]) -> int | None:
    """A length in whole minutes, rounded up; None when it can be hours and cannot be read."""
    part = (m.group("part") or "").lower()
    if part:
        n = 30 if part.startswith("half") else 45 if part.startswith("three") else 15
        return None if m.group("more") else n if m.group("of").lower() == "hour" else 1
    unit = (m.group("unit") or m.group("short"))[0].lower()
    number = _number(m.group("n") or m.group("word"))
    if m.group("open") and "hundred" in m.group("open").lower() or (m.group("n") and not number):
        return None
    if unit == "h":
        return None if number is None or m.group("open") or m.group("more") else number * 60
    tens = _TENS.get((m.group("tens") or "").lower(), 0)
    if number is None and (tens or _BIG.search(m.group("word") or "")):
        return None
    number = 59 if number is None else number + tens
    if unit == "s":
        number = -(-number // 60)
    return max(number, 59) if m.group("open") or m.group("more") else number


# words that make a number of minutes an hour or more, or one that code cannot read
_BIG = re.compile(
    r"hundred|thousand|dozen|score|many|(?:twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety)-",
    re.IGNORECASE,
)
# "1712 hours" is a time, "the second hearing" an order, "the minutes" of a meeting a paper
_NO_LENGTH = re.compile(
    r"\d{4}\s+h(?:ou)?rs?\b|the\s+second\b|the\s+minutes\b(?!\s+(?:after|before|that)\b)",
    re.IGNORECASE,
)
_AND_A = re.compile(r"\band\s+(?:a\s+)?$", re.IGNORECASE)


def _lengths(plain: str) -> list[int | None]:
    """Each length the words give, in minutes. "Two and a half hours" is not read."""
    return [
        None if m["part"] and _AND_A.search(plain[: m.start()]) else _minutes(m)
        for m in _LENGTH.finditer(plain)
        if not _NO_LENGTH.match(plain, m.start())
    ]


LATE = 22 * 60  # what is told with no time of its own after this may lie past midnight


def _midnight_between(own: str, told: Sequence[_Hours]) -> bool:
    """True when a midnight may lie between what was told and a sentence of the paragraph that
    gives no time of its own: "within fifteen minutes of that voicemail", left at 11:55 p.m."""
    plain = pointers._unquoted(own)
    then = [t for h in told for t in h.at or ()]
    evening = any(h.evening for h in told)
    here = [c.at for c in places._clocks(own) or ()]
    if not here and (max(then, default=0) >= LATE or (evening and not then and _lengths(plain))):
        return True
    return False


_LEADS_UP = re.compile(  # "thirty minutes later, at 9:50 p.m.": the clock gives the length's end
    r"\s*(?:(?:later|earlier),?\s*(?:and\s+)?|(?:after|before|prior|into)\b[^,;.\d]{0,40},\s*)"
    r"(?:(?:at|around|about|by|approximately)\s+){0,2}",
    re.IGNORECASE,
)
_LEADS_BACK = re.compile(r"\s*(?:before|earlier|prior)\b", re.IGNORECASE)
_LATER = re.compile(
    r"\b(?:later|afterwards?|thereafter|subsequently|after\s+that(?=\s*[,.;]))\b"
    r"(?!\s+(?:that|the\s+same)\s+(?:day|evening|afternoon)\b)",
    re.IGNORECASE,
)
# "the 9:20 p.m. call", "after 9:20 p.m.": a time told of before, not when this happened
_THE = re.compile(
    r"\b(?:the|that|this|those|these|his|her|their|its|same|earlier)\s+$", re.IGNORECASE
)
_NOT_ITS_TIME = re.compile(
    r"(?:\b(?:the|that|this|those|these|his|her|their|its|same|earlier|after|since|from|until|till"
    r"|past|before|following|by)|['\u2019]s)\s+(?:about\s+|around\s+|approximately\s+)?$"
    r"|\b(?:after|having|once|since|following|because|when)\b[^,;]*$",  # "Having called at 11:55"
    re.IGNORECASE,
)
# after a late time: something else that happened, with no time of its own
_THEN_TOO = re.compile(
    r"\b(?:then|soon|shortly|next|moments?|once|until|till|before|follow\w*|and\s+after|while|when|who|which"
    r"|prompting|causing|leading|triggering"
    r"|and(?!\s+[A-Z][\w'-]*\s*(?:[,.;]|$)))\b|;",
)
_ONLY_LASTED = re.compile(
    r"\W*(?:\d{1,3}[.)]\s*)?(?:The|That|This)\s+(?:\w+\s+)?(?:call|conversation|voicemail)\s+lasted\b[^,;]*$"
)


def _laters(said: str) -> list[re.Match[str]]:
    """Each "later" with no length before it: "ten minutes later" is read as a length."""
    ends = {m.end() for m in _LENGTH.finditer(said) if not _NO_LENGTH.match(said, m.start())}
    return [m for m in _LATER.finditer(said) if len(said[: m.start()].rstrip()) not in ends]


@dataclass(frozen=True)
class _Told:
    """One sentence, as the walk below reads it."""

    clocks: tuple[places._Clock, ...]
    again: tuple[bool, ...]  # by clock: "the 9:20 p.m. call", maybe told of before
    timed: bool  # it gives a time of its own
    halves: bool  # a time in it has a.m. or p.m.
    lengths: tuple[tuple[int, int | None, bool], ...]  # where, minutes, "before" right after it
    back: bool  # "earlier", "before"
    same_day: bool  # "that day"
    later: bool  # a "later" with no length, and no time after it
    lasted: bool  # "The call lasted two minutes."
    goes_on: bool  # something else follows its last time: "and then VANN texted"


def _sentences(text: str) -> tuple[_Told, ...]:
    out, plain = [], pointers._unquoted(text)
    for s, e in places._parts(text):
        said = plain[s:e]
        clocks = tuple(places._clocks(text[s:e]) or ())
        before = [said[max(0, c.s - 200) : c.s] for c in clocks]
        lengths, tail = [], clocks[-1].e if clocks else 0
        for m in _LENGTH.finditer(said):
            after = next((c for c in clocks if c.s >= m.end()), None)
            if _NO_LENGTH.match(said, m.start()) or (
                after and _LEADS_UP.fullmatch(said[m.end() : after.s])
            ):
                continue
            n = None if m["part"] and _AND_A.search(said[: m.start()]) else _minutes(m)
            tail = max(tail, m.end())  # "and five minutes later VANN texted" has its time
            lengths.append((m.start(), n, _LEADS_BACK.match(said, m.end()) is not None))
        out.append(
            _Told(
                clocks,
                tuple(_THE.search(b) is not None for b in before),
                any(not _NOT_ITS_TIME.search(b) for b in before),
                re.search(r"\d\s*[ap]\.?\s?m\b", said, re.IGNORECASE) is not None,
                tuple(lengths),
                _BEFORE_IT.search(said) is not None,
                _SAME_DAY.search(said) is not None,
                any(not any(c.s > m.start() for c in clocks) for m in _laters(said)),
                _ONLY_LASTED.match(said) is not None,
                bool(clocks) and _THEN_TOO.search(said, tail) is not None,
            )
        )
    return tuple(out)


def _which_half(said: Sequence[_Told]) -> bool:
    """True when a time may be noon or midnight, morning or evening: "At 12:15" with no a.m. or
    p.m., where another time has one, or where none is past 13:00 on a 24-hour clock."""
    each = [c for x in said for c in x.clocks]
    if any(x.halves for x in said):
        return any(c.bare for c in each)
    twelve = any(c.bare and c.at >= 10 * 60 for c in each)  # "09:55" is a morning
    return twelve and not any(c.at >= 13 * 60 for c in each)


def _past_a_midnight(told: Sequence[_Told], own: Sequence[_Told]) -> bool:
    """True when a midnight may lie between the dated words and what the paragraph tells. Every
    time is read in the order it is told, and a length is counted on from the times before it.
    A midnight may have passed
    - at a morning time told after a later one, or at any time earlier than the one before it,
      unless the words go back ("earlier", "that day");
    - at a length that leads past midnight, on or back;
    - in the paragraph itself, at anything told with no time of its own once it is late."""
    if _which_half([*told, *own]):
        return True
    low, high, last = 24 * 60, -1, -1  # the first, the latest and the newest time known so far
    seen: set[int] = set()
    for i, x in enumerate([*told, *own]):
        for c, again in zip(x.clocks, x.again, strict=True):
            if again and c.at in seen:
                continue
            if c.at < last and (c.at < 12 * 60 <= last or not (x.back or x.same_day)):
                return True
            last = c.at
            seen.add(c.at)
            low, high = min(low, c.at), max(high, c.at)
        here = max((c.at for c in x.clocks), default=None)
        for at, n, before in x.lengths:
            base = max((c.at for c in x.clocks if c.s < at), default=here)
            base = high if base is None else base
            if n is None or (n >= 60 and base < 0):
                return True
            if base < 0:
                continue
            if x.back:
                low = min(low, min((c.at for c in x.clocks), default=low) - n)
                if low < 0:
                    return True
            if not before:
                if base + n >= 24 * 60:
                    return True
                high = max(high, base + n)
        if x.back and not x.clocks and low < 2 * 60:
            return True
        if x.later and high >= 21 * 60:
            return True
        if i < len(told) or x.lasted:
            continue
        if not x.timed and not x.lengths and high >= LATE:
            return True
        if x.goes_on and here is not None and here >= LATE:
            return True
    return False


def _past_midnight(own: str, told: str) -> bool:
    then = [_hours(told)]
    return (
        _crosses(_hours(own), then)
        or _midnight_between(own, then)
        or _past_a_midnight(_sentences(told), _sentences(own))
    )


def _goes_back(own: str, source: str) -> bool:
    """True when words say the paragraph comes after what the source tells, and its time is
    earlier than any time there: "ROSS replied to that text at 9:10 a.m.", a text of 11:20 a.m."""
    then = [c.at for c in places._clocks(source) or ()]
    if not then:
        return False
    plain = pointers._unquoted(own)
    for s, e in places._parts(own):
        now = [c.at for c in places._clocks(own[s:e]) or ()]
        if now and max(now) < min(then) and _FOLLOWS.search(plain[s:e]):
            if not _BEFORE_IT.search(plain[s:e]):
                return True
    return False


def _crosses(own: _Hours, told: Sequence[_Hours]) -> bool:
    """True when a time of the paragraph may fall on the day after what was told before it, or the
    day before: a morning after an afternoon or evening, an evening after the small hours, a time
    nobody can place, or a time in another zone."""
    if own.at is None or any(t.at is None for t in told):
        return True
    then = [t for h in told for t in h.at or ()]
    zones = frozenset[str]().union(*(t.zones for t in told))
    if own.zones and (len(own.zones) > 1 or own.zones - zones) and then:
        return True
    if own.morning and any(h.afternoon or h.evening for h in told):
        return True
    if own.evening and min((*own.at, *then), default=12 * 60) < 6 * 60:
        return True
    return any(a >= 12 * 60 > b for a, b in zip(own.at, own.at[1:], strict=False))


_THAT_WEEKDAY = re.compile(
    rf"\b(?:(?:later|earlier)\s+)?(?:on\s+)?that\s+(?:very\s+)?(?:same\s+)?(?P<w>{_WEEKDAY})\b"
    r"(?!\s+(?:after|before|following|week|or|and)\b)",
    re.IGNORECASE,
)


def _same_weekday(own: str, day: places._Day) -> str:
    """The paragraph, same length, with "that same Monday" read as "that day" when the date is a
    Monday. "Before that Monday" stays as it is."""
    month, number, year = day.key
    when = stated._try_date(year, month, number)  # type: ignore[arg-type]
    plain = pointers._unquoted(own)
    for m in _THAT_WEEKDAY.finditer(plain):
        opens = re.search(
            r"(?:^|[.,;:(]|\b[ap]\.?\s?m\b|\bhours)\s*$", plain[: m.start()], re.IGNORECASE
        )
        if when and opens and when.weekday() == stated.WEEKDAYS[m.group("w").lower().rstrip("s")]:
            own = own[: m.start()] + "that day".ljust(m.end() - m.start()) + own[m.end() :]
    return own


def _without_other_days(text: str, day: places._Day) -> str:
    """The dated paragraph, same length, without the sentences that write another date."""
    for d in places._days(text):
        if not places._same(d.key, day.key):
            s, e = places._statement(text, d.s)
            text = text[:s] + " " * (e - s) + text[e:]
    return text


def check(answers: Sequence[_DayOut], doc: Sequence[GovDocParagraph]) -> dict[str, Place | str]:
    """By paragraph id: the dated sentence, or why the model's answer is not kept."""
    out: dict[str, Place | str] = {}
    read: dict[int, _Hours] = {}
    moves: dict[int, bool] = {}
    walked: dict[int, tuple[_Told, ...]] = {}

    def told(first: int, last: int) -> list[_Hours]:
        """The dated paragraph and those after it: a night may pass between them."""
        for i in range(first, last):
            if i not in read:
                read[i] = _hours(doc[i].text)
        return [read[i] for i in range(first, last)]

    def between(first: int, last: int) -> list[_Told]:
        for i in range(first, last):
            if i not in walked:
                walked[i] = _sentences(doc[i].text)
        return [x for i in range(first, last) for x in walked[i]]

    def another_day(first: int, last: int) -> bool:
        """True when a paragraph between the two tells of another day."""
        for i in range(first, last):
            if i not in moves:
                moves[i] = bool(places._days(doc[i].text)) or _could_move(doc[i].text)
        return any(moves[i] for i in range(first, last))

    def nearer(first: int, last: int, day: places._Day, tie: str) -> bool:
        """True when another day is told of between the two and the tie's words may point there:
        "that call" is the nearer one, unless a call is told of on the first day and not since."""
        tells = _tells_of(tie)
        moved = False
        for i in range(first, last):
            written = places._days(doc[i].text)
            moved = moved or any(not places._same(d.key, day.key) for d in written)
            moved = moved or not written and _could_move(doc[i].text)
            if moved and (tells is None or tells.search(pointers._unquoted(doc[i].text))):
                return True
        return moved and not (tells and tells.search(pointers._unquoted(doc[first - 1].text)))

    def of_no_record(source: str, day: places._Day, tie: str) -> bool:
        """The date is of an arrest, a warrant or an interview, no call or message is told of with
        it, and the paragraph does not say "that day"."""
        plain = pointers._unquoted(source)
        said = plain[slice(*places._statement(source, day.s))]
        return bool(
            _ELSEWHERE.search(said)
            and not _TELLS_A_RECORD.search(said)
            and not _SAME_DAY.search(tie)
        )

    named = [a.paragraph for a in answers]
    for a in answers:
        if not 1 <= a.paragraph <= len(doc):
            continue
        own = doc[a.paragraph - 1]
        if named.count(a.paragraph) > 1:
            out[own.id] = "named more than once"
        elif not 1 <= a.source < a.paragraph:
            out[own.id] = "not an earlier paragraph"
        elif places._days(own.text) or pointers._dated(own.text):
            out[own.id] = "the paragraph writes a date itself"
        elif not span_in(a.tie, own.text):
            out[own.id] = "tie not verbatim in paragraph"
        else:
            source = doc[a.source - 1]
            day = _single_day(source.text, a.date, own.text)
            if isinstance(day, str):
                out[own.id] = day
                continue
            text = _same_weekday(own.text, day)
            # after a paragraph of another day, "that Monday" may be the one told of there, and
            # "At 3:40 p.m. ROSS called VANN" goes on from it, unless its words point further back
            unsure = text != own.text or not day_words.points_at_something(a.tie)
            tie = re.search(span_pattern(a.tie, own.text), own.text)
            whole_words = re.compile(r"[\w'\u2019-]*").match(own.text, tie.end()) if tie else None
            pointing = own.text[tie.start() : whole_words.end()] if tie and whole_words else a.tie
            then = told(a.source - 1, a.paragraph - 1)
            opening = source.text
            if any(not places._same(d.key, day.key) for d in places._days(source.text)):
                opening = _without_other_days(source.text, day)
                then[0] = _hours(opening)
            if _told_before(text, doc[a.source - 1 : a.paragraph - 1], doc[: a.source - 1]):
                out[own.id] = "the record it follows is told of before that date"
            elif (unsure and another_day(a.source, a.paragraph - 1)) or nearer(
                a.source, a.paragraph - 1, day, pointing
            ):
                out[own.id] = "another day is told of between the two paragraphs"
            elif _could_move(text):
                out[own.id] = "the paragraph tells of another day"
            elif (
                _crosses(_hours(text), then)
                or _midnight_between(text, then)
                or _goes_back(text, source.text)
                or _past_a_midnight(
                    [*_sentences(opening), *between(a.source, a.paragraph - 1)], _sentences(text)
                )
            ):
                out[own.id] = "a time may be past midnight"
            elif not day_words.keeps_to_the_day(text, tie.start() if tie else None, source.text):
                out[own.id] = "the paragraph may tell of another day"
            elif of_no_record(source.text, day, pointing):
                out[own.id] = "the date is of something else"
            else:
                out[own.id] = places._date_place(source, places._statement(source.text, day.s), day)
    return out


def numbered(doc: Sequence[GovDocParagraph]) -> str:
    """The document as the prompt shows it. The numbers in brackets are code's own: printed ones
    can be missing or repeat."""
    return "\n".join(f"[{i}] {' '.join(p.text.split())}" for i, p in enumerate(doc, 1))


class DocumentJob[Answer: BaseModel]:
    """One call for each document, before any claim of it is proposed. Its checked answers are kept
    for the paragraphs read after it."""

    schema: dict[str, object]

    def __init__(
        self, model: JsonModel, template: str, recorder: CallRecorder | None = None
    ) -> None:
        if "document" not in required_placeholders(template):
            raise ValueError("the prompt lacks the {document} placeholder")
        self.model = model
        self.template = template
        self.recorder = recorder if recorder is not None else CallRecorder()
        self.model_runs: tuple[ModelRun, ...] = ()
        self.drops: list[NotKept] = []
        self.failed: set[str] = set()  # documents whose call failed or gave nothing usable
        self.too_long: set[str] = set()  # those of them too long to read or answer for at once
        self._found: dict[str, dict[str, tuple[Place, ...]]] = {}

    def needed(self, doc: Sequence[GovDocParagraph]) -> bool:
        raise NotImplementedError

    def read(self, obj: dict[str, Any]) -> list[Answer]:
        raise NotImplementedError

    def kept(
        self, answers: Sequence[Answer], doc: Sequence[GovDocParagraph]
    ) -> list[tuple[str, Place | str]]:
        """By paragraph id: each place code keeps, or why it does not."""
        raise NotImplementedError

    def answer_fits(self, doc: Sequence[GovDocParagraph]) -> bool:
        return True

    def places(self, own: GovDocParagraph, doc: Sequence[GovDocParagraph]) -> tuple[Place, ...]:
        doc = [p for p in doc if p.govdoc_id == own.govdoc_id and p.text.strip()]
        if own.govdoc_id not in self._found:
            self._found[own.govdoc_id] = self._ask(doc) if self.needed(doc) else {}
        return self._found[own.govdoc_id].get(own.id, ())

    def _ask(self, doc: Sequence[GovDocParagraph]) -> dict[str, tuple[Place, ...]]:
        run_id = model_run_id(self.model)
        if run_id is None:
            self.failed.add(doc[0].govdoc_id)
            self.drops.append(NotKept(None, "model has no run id", None))
            return {}
        prompt = fill_prompt(self.template, {"document": numbered(doc)})
        if len(prompt) > MAX_PROMPT_CHARS or not self.answer_fits(doc):
            self.failed.add(doc[0].govdoc_id)
            self.too_long.add(doc[0].govdoc_id)
            self.drops.append(NotKept(None, "document too long for one call; not sent", None))
            return {}
        try:
            answers, call = run_json_call(
                self.model,
                self.recorder,
                run_id,
                (doc[0].govdoc_id,),
                prompt,
                self.schema,
                self.read,
                MAX_ANSWER_CHARS,
            )
        except BadModelOutput as e:
            self.failed.add(doc[0].govdoc_id)
            if getattr(e.__cause__, "too_large", False):
                self.too_long.add(doc[0].govdoc_id)
            self.drops.append(NotKept(None, e.reason, e.call.id if e.call is not None else None))
            return {}
        found: dict[str, tuple[Place, ...]] = {}
        for pid, got in self.kept(answers, doc):
            if isinstance(got, Place):
                found[pid] = (*found.get(pid, ()), got)
            else:
                self.drops.append(NotKept(pid, got, call.id))
        return found


class DayFinder(DocumentJob[_DayOut]):
    schema = DAYS_SCHEMA

    @staticmethod
    def _undated(doc: Sequence[GovDocParagraph]) -> int:
        """How many paragraphs after the first one with a date write none."""
        dated = [bool(places._days(p.text)) for p in doc]
        return dated[dated.index(True) :].count(False) if True in dated else 0

    def needed(self, doc: Sequence[GovDocParagraph]) -> bool:
        return self._undated(doc) > 0

    def answer_fits(self, doc: Sequence[GovDocParagraph]) -> bool:
        return self._undated(doc) <= MAX_UNDATED

    def read(self, obj: dict[str, Any]) -> list[_DayOut]:
        return _validate(obj)

    def kept(
        self, answers: Sequence[_DayOut], doc: Sequence[GovDocParagraph]
    ) -> list[tuple[str, Place | str]]:
        return list(check(answers, doc).items())

    def day(self, own: GovDocParagraph, doc: Sequence[GovDocParagraph]) -> Place | None:
        return next(iter(self.places(own, doc)), None)


def opened(
    conn: sqlite3.Connection,
    job: type[DocumentJob[Any]],
    purpose: str,
    template: str | None,
    *,
    reuse: bool = True,
    cloud: Any = None,
    cloud_model: Any = None,
) -> Any:
    """The job on the case's cloud model; None on a local one, or without a prompt."""
    if template is None or (cloud is None and cloud_model is None):
        return None
    run = open_job_run(
        conn,
        purpose,
        template,
        cloud=cloud,
        cloud_model=cloud_model,
        schema=job.schema,
        reuse=reuse,
        timeout=TIMEOUT_SECONDS,
        drop_too_large=True,
    )
    finder = job(run.port, template, run.recorder)
    finder.model_runs = (run.run,)
    return finder


def create(conn: sqlite3.Connection, **on: Any) -> DayFinder | None:
    """None while the days prompt is not signed: its file is then not there."""
    signed = (PROMPTS_DIR / PROMPT_FILE).is_file()
    template = load_prompt(PROMPT_FILE, PROMPTS_DIR) if signed else None
    return opened(conn, DayFinder, PURPOSE, template, **on)
