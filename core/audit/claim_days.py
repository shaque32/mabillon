"""When a claim says things happened: the order of two records, the time or the days between them,
the part of the day, the month, and the days counted from an event of the document.

A date or a clock time is compared with its record in core/audit/claim_answer.py. What a claim says
in words, "then", "moments later", "the next day", "two days after the STOP", "that evening", is
compared here, against the records of the very clause that says it. A reading that cannot be told
with certainty says nothing; one that needs a second record asks for it.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta, timezone, tzinfo
from itertools import pairwise
from typing import Any, NamedTuple
from zoneinfo import ZoneInfo

from core.audit import claim_agrees, claim_figures, claim_marks, claim_periods, claim_times
from core.audit import claim_answer as ca
from core.audit.claim_counts import NUMBER, number
from core.audit.claim_who import EITHER, GOT, SENT, Someone, fits

US_ZONES = tuple(
    ZoneInfo(f"America/{z}")
    for z in ("New_York", "Chicago", "Denver", "Phoenix", "Los_Angeles", "Anchorage")
) + (ZoneInfo("Pacific/Honolulu"),)

_MONTHS = "january february march april may june july august september october november december"
_MON = (
    r"jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?"
    r"|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?"
)
_WEEKDAYS = "monday tuesday wednesday thursday friday saturday sunday".split()
_WEEKDAY = "|".join(_WEEKDAYS)
_PART = "morning|afternoon|evening|night"


def month(word: str) -> int:
    return 1 + next(n for n, m in enumerate(_MONTHS.split()) if m[:3] == word[:3].casefold())


def next_day(sent: date, weekday: int) -> int:
    """How many days after a day the next such weekday is; the same weekday is a week away."""
    return (weekday - sent.weekday() - 1) % 7 + 1


# ---------------------------------------------------------------- the part of the day

# Minutes of the day, with generous edges; a span that ends before it starts passes midnight.
_HOURS = (
    (r"(?:early|small) (?:morning )?hours|before dawn|pre-?dawn(?: hours)?", (0, 480)),
    (r"early[- ]morning(?: hours)?", (0, 555)),
    (r"(?:late|mid)[- ]morning", (510, 750)),
    (r"morning(?: hours)?", (0, 750)),
    (r"early[- ]afternoon", (690, 945)),
    (r"(?:late|mid)[- ]afternoon", (810, 1140)),
    (r"afternoon(?: hours)?", (690, 1110)),
    (r"evening(?: hours)?", (960, 1440)),
    (
        r"late (?:at |that |in the |on the |the same )?night|dead of night|late[- ]night",
        (1200, 330),
    ),
    (r"overnight|night(?:time)?(?: hours)?", (1050, 390)),
)
_DAY_PART = re.compile(
    r"\b(?<!all )(?<!every )(?<!each )(?<!good )(?<!any )(?:"
    + "|".join(f"(?P<h{n}>{rx})" for n, (rx, _) in enumerate(_HOURS))
    + r")\b(?!'s|’s|-| (?:before|shift|guard|market|train|bus|run)\b)"
)
# what makes it say when: "on the evening of", "that same night", "Friday morning"
_SAYS_WHEN = re.compile(
    r"(?:\b(?:the|that|this|same|next|following|previous|preceding|prior|one|at|in|on|by|during"
    rf"|{_WEEKDAY})|\d(?:st|nd|rd|th)?,?) $|^$"
)


def in_part(span: tuple[int, int], minute: float) -> bool:
    lo, hi = span
    return lo <= minute <= hi if lo <= hi else minute >= lo or minute <= hi


# ---------------------------------------------------------------- a time of day in words

_HOUR_WORDS = "one two three four five six seven eight nine ten eleven twelve".split()
_HOUR = "|".join(_HOUR_WORDS)
_WORD_CLOCK = re.compile(
    rf"\b(?:(?P<n>{NUMBER}|half|(?:a )?quarter)(?: minutes?)?"
    r" (?P<way>past|to|till|before|after|short of|shy of) )?"
    rf"(?:(?P<h>{_HOUR})(?P<oc> o'?clock)?|(?P<noon>noon|midday)|(?P<mid>midnight))\b"
    r"(?: (?:in the|that)(?: same| following| next)? (?P<part>morning|afternoon|evening|night)"
    r"| (?P<night>at night))?"
)
_LOOSE = re.compile(
    r"\b(?:shortly|just|soon|a (?:little|bit)|(?:a few |some |several )?(?:minutes?|moments)"
    r"|a (?:minute|couple of minutes)|barely|right|immediately)(?: \w+)? $"
)
_ABOUT = re.compile(r"\b(?:about|around|approximately|roughly|near(?:ly)?|almost|or so) (?:\w+ )?$")
_SIDE = re.compile(r"\b(?P<w>after|past|before|until|till|by|since|to|through|from|between|and) $")


@dataclass(frozen=True)
class Clock:
    """A time of day written in words, and how far on either side of it a record may stand."""

    at: int
    end: int
    minutes: tuple[int, ...]
    before: int
    after: int

    def fits(self, minute: float) -> bool:
        return any(
            -self.before - 1 <= (minute - m + 720) % 1440 - 720 <= self.after + 1
            for m in self.minutes
        )


def word_clocks(text: str) -> list[Clock]:
    """The times of day that a text writes in words, "a little after nine in the morning", "a
    quarter to midnight", "around noon"; a bare "nine" is none."""
    out = []
    for m in _WORD_CLOCK.finditer(text):
        head = text[: m.start()]
        if m["h"]:
            alone = m["n"] and m["h"] != "one" and re.match(r"\W*$|[,.;:)]", text[m.end() :])
            if not (m["oc"] or m["part"] or m["night"] or m["way"] in ("past", "to") or alone):
                continue  # "two minutes after one that asked"
            hour = _HOUR_WORDS.index(m["h"]) + 1
            late = m["night"] or m["part"] in ("afternoon", "evening", "night")
            if m["part"] or m["night"]:
                hours = {hour % 12 + (12 if late and not (hour == 12 and "night" in m[0]) else 0)}
                if "night" in m[0] and hour < 6:
                    hours = {hour}
            else:
                hours = {hour % 12, hour % 12 + 12}
        else:
            hours = {12 if m["noon"] else 0}
        off = 0
        if m["n"]:
            k = m["n"].split()[-1]
            off = 30 if k == "half" else 15 if k == "quarter" else int(number(k))
            if k == "half" and m["way"] not in ("past", "after") or off > 59:
                continue
            off *= 1 if m["way"] in ("past", "after") else -1
        side = _SIDE.search(head)
        if side and side["w"] not in ("after", "past", "before"):
            continue  # an end of a period
        loose = _LOOSE.search(head[: side.start()] if side else head)
        before, after = (25, 25) if _ABOUT.search(head) else (15, 15)
        if m["n"]:
            before, after = 7, 7
        if side:
            reach = 75 if loose else 720
            before, after = (reach, 0) if side["w"] == "before" else (0, reach)
        out.append(
            Clock(m.start(), m.end(), tuple((h * 60 + off) % 1440 for h in hours), before, after)
        )
    return out


def sentence(text: str, at: int) -> tuple[int, int]:
    """Where the sentence around a place in a text stands."""
    ends = [0, *(m.end() for m in claim_times.SENTENCE.finditer(text)), len(text)]
    return next(((a, b) for a, b in pairwise(ends) if a <= at < b), (0, len(text)))


# ---------------------------------------------------------------- the zone of a clause

_CITIES = {"new york": "New_York", "chicago": "Chicago", "denver": "Denver",
           "los angeles": "Los_Angeles"}  # fmt: skip
_ZONE_NAMES = {"eastern": "New_York", "central": "Chicago", "mountain": "Denver",
               "pacific": "Los_Angeles"}  # fmt: skip
_ZONE_SAID = re.compile(
    r"\b(?:(?P<region>eastern|central|mountain|pacific)(?:[- ](?:standard|daylight))?[- ]time"
    r"|(?P<city>new york|chicago|denver|los angeles)(?:'s)?(?: local)? time"
    r"|(?P<utc>(?-i:UTC|GMT)|coordinated universal time|greenwich mean time)"
    r"(?: ?(?P<off>[+-]\d{1,2})(?::?(?P<om>[0-5]\d))?)?(?! ?(?:[+-]\d|minus\b|plus\b))"
    r"|(?P<short>(?-i:[ECMP][SD]?T)))\b",
    re.I,
)
_LOCAL = re.compile(r"\b(?:local|phone's|device's|handset's)\b", re.I)
_ANOTHER_WAY = re.compile(
    r"\b(?:when|which|that|being|or|equals|already|corresponding|converted|while|and)\b|\d|=", re.I
)
_ALL_TIMES = re.compile(
    r"\ball (?:(?:dates|days) and )?(?:(?:clock )?times|timestamps)\b[^.;\n]{0,60}", re.I
)


def _zone(m: re.Match[str]) -> tzinfo:
    if m["utc"]:
        if not m["off"]:
            return UTC
        hours = max(-14, min(14, int(m["off"])))
        extra = int(m["om"] or 0) * (-1 if hours < 0 else 1)
        return timezone(timedelta(hours=hours, minutes=extra))
    if m["city"]:
        return ZoneInfo(f"America/{_CITIES[m['city'].casefold()]}")
    first = (m["region"] or m["short"])[0].casefold()
    return ZoneInfo(f"America/{next(z for n, z in _ZONE_NAMES.items() if n[0] == first)}")


def zone_of(claim: str, at: int, clocks: Sequence[int]) -> tzinfo | None:
    """The zone that its sentence, or "all times are in ..." elsewhere, gives the clock time
    that ends at a place and has none written right after it. None when it names none, two, or
    the phone's own as well. `claim` has its quotes blanked, `clocks` are where its times end."""
    a, b = sentence(claim, at)
    said: list[re.Match[str]] = [
        m for m in _ZONE_SAID.finditer(claim, a, b)
        if not any(0 <= m.start() - c <= 3 for c in clocks)
    ]  # fmt: skip
    if not said and not _ZONE_SAID.search(claim, a, b):
        said = [z for m in _ALL_TIMES.finditer(claim) if (z := _ZONE_SAID.search(m[0]))]
    zones = {str(_zone(m)): _zone(m) for m in said}
    if len(zones) != 1 or _LOCAL.search(claim, a, b):
        return None
    undated = ca._undated(claim)
    if any(_ANOTHER_WAY.search(undated, at, m.start()) for m in said if a <= m.start() < b):
        return None  # "11:00 p.m., when it was already April 1 in UTC"
    return next(iter(zones.values()))


# ---------------------------------------------------------------- what a message itself names

_CUE = r"(?:at|by|around|about|until|till|til|before|after|make it|@|from|say|closer to)"
_SAID_CLOCK = re.compile(
    rf"(?P<cue>\b{_CUE} |@ ?|~)?(?<![\d:.$#/-])(?P<h>\d{{1,2}})(?:[:.](?P<m>\d\d))?"
    r"(?! ?(?:%|x\b))(?: ?(?P<ap>[ap])\.?m?\b\.?)?(?![\d:/-]|\.\d)"
    r"(?P<ish> ?(?:ish|o'?clock|sharp))?",
    re.I,
)
_SAID_DIGITS = re.compile(
    r"\b(?:at|by|around|until|till|til|make it|@) (?P<h>\d{1,2})(?P<m>[0-5]\d)"
    r"(?: ?(?P<ap>[ap])\.?m?\b)?(?![\d:/-]|\.\d)",
    re.I,
)
_DAY_BESIDE = (
    r"(?:mon|tues?|wed(?:nes)?|thu(?:rs?)?|fri|sat(?:ur)?|sun)(?:day)?|tomorrow|tmrw|tmr|tomo"
    r"|today|tonight|2nite|tonite|morning|evening|afternoon"
)
_HOUR_ALONE = re.compile(  # "yes 8 works", "8?", "sunday 9": a small number that is an hour
    rf"(?:^(?:(?:yes|yeah|yea|ya|yep|ok|okay|k|sure|no|nah|cool|how about|what about|lets do"
    rf"|let's do|maybe|like)\W+)*|\b(?:{_DAY_BESIDE})\W+)$",
    re.I,
)
_HOUR_GOES_ON = re.compile(
    rf"\W*(?:$|[.!?,;\n]|(?:works?|is|good|fine|ok|okay|then|instead|sharp|on|at|and|or|but|for|if|so"
    rf"|by|near|in|the|with|to|pls|please|i|ill|u|you|we|be|its|his|her|my|{_DAY_BESIDE})\b)",
    re.I,
)
_SAID_DAY = re.compile(
    r"\b(?:(?P<which>last|next|this) )?(?:(?P<wd>mon|tues?|wed(?:nes)?|thu(?:rs?)?|fri|sat(?:ur)?"
    r"|sun)(?:day)?|(?P<over>day after tomorrow)|(?P<next>tomorrow|tmrw|tmr|tomo)"
    r"|(?P<now>today|tonight|2nite|tonite)|(?P<past>yesterday|last night)"
    r"|in (?P<n>\d|a|two|three|four|five|six) days?|(?:the )?(?P<nth>\d{1,2})(?:st|nd|rd|th))\b"
    r"(?! (?:of|floor|st(?:reet)?|ave(?:nue)?|and|time|one)\b)",
    re.I,
)


class Told(NamedTuple):
    """The days and the minutes of the day that the words of some messages name themselves."""

    days: set[tuple[int, int, int]]
    past: set[tuple[int, int, int]]  # the last such day, for what somebody says they had done
    minutes: set[int]

    def near(self, had: bool) -> set[tuple[int, int, int]]:
        return self.days | self.past if had else self.days


def _halves(m: re.Match[str]) -> set[int]:
    hour, minute = int(m["h"]), int(m["m"] or 0)
    if hour > 23 or minute > 59:
        return set()
    if m["ap"]:
        hours = {hour % 12 + (12 if m["ap"].lower() == "p" else 0)}
    else:
        hours = {hour % 12, hour % 12 + 12} if hour < 13 else {hour}
    return {h * 60 + minute for h in hours}


def told(messages: Iterable[tuple[str, datetime | None]]) -> Told:
    """What messages say of a time, each text with its local time of sending, if that is known. A
    day counts from the sending: "sunday", written on a Saturday, is the next day, and written on
    a Sunday that day or a week later. An hour with no a.m. or p.m. and no day beside it is the
    next one to come."""
    out = Told(set(), set(), set())
    for text, sent in messages:
        low = text.casefold()
        named = bool(_SAID_DAY.search(low)) or bool(re.search(rf"\b(?:{_DAY_BESIDE})\b", low))
        for rx in (_SAID_CLOCK, _SAID_DIGITS):
            for m in rx.finditer(low):
                hours = _halves(m)
                if rx is _SAID_CLOCK and not (m["m"] or m["ap"] or m["ish"]):  # a bare number
                    cued = m["cue"] or _HOUR_ALONE.search(low[: m.start()])
                    if not cued or not _HOUR_GOES_ON.match(low, m.end()):
                        continue
                if len(hours) == 2 and sent and not named:
                    now = sent.hour * 60 + sent.minute
                    hours = {min(hours, key=lambda h: (h - now) % 1440)}
                out.minutes.update(hours)
        for m in ca._CLOCK.finditer(text):  # "1pm-3pm"
            out.minutes.update(ca._minutes(m))
        for m in re.finditer(r"\b(?:(noon|midday)|(midnight))\b", low):
            out.minutes.add(720 if m[1] else 0)
        if sent is None:
            continue
        day = sent.date()

        def add(n: int, past: bool = False, day: date = day) -> None:
            d = day + timedelta(days=n)
            (out.past if past else out.days).add((d.year, d.month, d.day))

        for m in ca._DAY.finditer(text):  # "lands march 12"
            if (d := ca._date(m, day.year)) and ca._real_day(*d):  # no "open 24/7"
                out.days.add(d)
        for m in claim_figures.A_DATE.finditer(claim_figures.whole(text)):  # "pickup 3/14"
            if ca._real_day(day.year, int(m[1]), int(m[2])):
                out.days.add((day.year, int(m[1]), int(m[2])))
        for m in _SAID_DAY.finditer(low):
            if m["wd"]:
                want = next(n for n, w in enumerate(_WEEKDAYS) if w[:3] == m["wd"][:3])
                ahead = next_day(day, want)
                if m["which"] != "last":
                    add(ahead)
                    if ahead == 7 and m["which"] != "next":
                        add(0)
                    if m["which"] == "next":
                        add(ahead + 7)
                add(ahead - 7, True)
            elif m["nth"]:
                n = int(m["nth"])
                for k in range(-31, 32):
                    if (day + timedelta(days=k)).day == n:
                        add(k, k < 0)
            elif m["past"]:
                add(-1)
                if "night" in m["past"]:
                    add(0)
            else:
                add(2 if m["over"] else 1 if m["next"] else 0 if m["now"]
                    else 1 if m["n"] == "a" else int(number(m["n"])))  # fmt: skip
    return out


# ---------------------------------------------------------------- the time between two records

_WORDY = tuple(
    (re.compile(rf"\b(?:{rx})\b"), lo * 60, hi * 60)
    for rx, lo, hi in (  # minutes; generous, but no word means all day
        (r"within seconds|(?:just |only |mere )?seconds", 0, 3),
        (r"(?:just |only |mere |a few )?moments?|(?:almost )?immediately|right|directly", 0, 10),
        (r"shortly|soon|not long|a little while", 0, 180),
        (r"within (?:a few |a matter of )?minutes", 0, 30),
        (r"a couple(?: of)? minutes", 0.5, 5.5),
        (r"a few minutes|just minutes|only minutes|mere minutes", 0.5, 20),
        (r"(?:several |some )?minutes", 0.5, 60),
        (r"within (?:an|the|that)(?: same)? hour", 0, 61),
        (r"within hours|within a few hours", 0, 720),
        (r"a couple(?: of)? hours", 75, 210),
        (r"a few hours", 90, 540),
        (r"several hours", 120, 1080),
        (r"(?:some |many )?hours", 60, 1440),
    )
)
_WAY = re.compile(r" (?P<w>later|after(?:wards?)?|thereafter|earlier|before(?:hand)?|prior)\b")
_OF = re.compile(r" (?P<w>of)\b")  # "within ten minutes of her call": on either side of it
_ADVERBS = re.compile(
    r"\b(?P<w>promptly|immediately|at once|right away|straight away|without delay|within the hour"
    r"|within minutes|within seconds|within a few minutes)\b(?! (?:after|before|of)\b)"
)
_CLOSE = re.compile(
    r"\b(?:in|within) (?:quick|rapid|close|short) succession\b|\bback[- ]to[- ]back\b"
)
_TO_A_CLOCK = re.compile(rf"\W+(?:about |around )?(?:\d|(?:{_HOUR}|noon|midnight|midday)\b)")

# ---------------------------------------------------------------- the days between two records

_FEW = {"few": (2, 7), "several": (2, 14), "couple": (2, 3), "couple of": (2, 3), "some": (2, 21)}
_COUNT = (
    r"\b(?P<hedge>about |around |approximately |roughly |some |nearly |almost |just over "
    r"|a little over |over |more than |less than |under |within |in |inside )?"
    rf"(?:(?:the |a )?(?P<few>few|several|couple of|couple) |(?P<n>{NUMBER}|an?|(?<!to )the) )?"
    r"(?P<unit>days?|weeks?|months?)"
)
_DAYS = re.compile(
    rf"{_COUNT}(?: to the day)? (?P<w>later|after(?:wards?)?|thereafter|earlier|before(?:hand)?"
    r"|prior(?: to)?|of|apart)\b"
)
_WINDOW = re.compile(r"\b(?:in|during|over|within|throughout|for) the (?:first |last )?$")
_DAYS_TO = re.compile(rf"(?P<the>\b(?:in|during|over|on) the (?:last |first )?)?{_COUNT} $")
_NEXT_DAY = re.compile(
    rf"\bthe (?:very )?(?P<which>next|following|previous|preceding|prior) (?P<unit>day|{_PART})\b"
)
_SAME_DAY = re.compile(
    r"\b(?:(?P<w>later|earlier) (?:on )?)?(?:that|the)(?P<same> same| very)?"
    rf" (?P<unit>day|{_PART})\b(?! (?:of|before|after|the|when|that)\b)"
)


def days_said(m: re.Match[str]) -> tuple[int, int] | None:
    """The least and the most days that "two days later", "a week before" and "within three days
    of" stand for."""
    unit = m["unit"].rstrip("s")
    size = {"day": 1, "week": 7, "month": 30}[unit]
    hedge = (m["hedge"] or "").strip()
    if m["few"]:
        lo, hi = _FEW[m["few"]]
        lo, hi = lo * size, hi * size
    elif m["n"]:
        n = 1.0 if m["n"] in ("a", "an", "the") else number(m["n"])
        lo = hi = round(n * size)
    elif m["unit"].endswith("s"):
        lo, hi = {"day": (2, 31), "week": (10, 90), "month": (45, 400)}[unit]
    else:
        return None
    more = {"day": 0, "week": 1, "month": 4}[unit] * (1 if size * 3 >= lo else 2)
    if hedge in ("less than", "under", "within", "in", "inside"):
        return 0, hi
    if hedge in ("more than", "over", "just over", "a little over"):
        return lo, hi * 2 if "just" in hedge or "little" in hedge else 10**6
    if hedge:
        more += max(1, lo // 10)
    return max(0, lo - more), hi + more


# ---------------------------------------------------------------- the document's events

_LABEL = r"[A-Z][A-Z0-9&'’-]*(?: [A-Z0-9&][A-Z0-9&'’-]*)*"
_DEFINED = re.compile(rf"\(?(?:(?:the|as the|as) )?[\"“](?:the )?({_LABEL})[\"”]\)?")
_HAPPENED = re.compile(
    rf"\bThe ({_LABEL}) (?:(?:took place|occurred|happened|was (?:carried out|made|executed)"
    r"|began|was)(?: at [^,;]{1,30})?,?) on\b"
)
_THE_DAY = re.compile(
    rf"\b(?:the|that) (?:(?P<wd>{_WEEKDAY})(?: (?:{_PART}))?|day|date|(?P<part>{_PART})) $"
)
_EVENTS = (
    r"(?:thefts?|burglary|burglaries|robbery|robberies|shooting|stabbing|homicide|murder|assault"
    r"|stop|search|arrest|seizure|raid|fire|meeting|surveillance|transfer|recovery|delivery"
    r"|purchase|buy|sale|deal|crash|collision|accident|incident|kidnapping|abduction|visit|trip"
    r"|interview|encounter|pursuit|chase|exchange|operation|drop|pickup|break-in|event)"
)


@dataclass(frozen=True)
class Event:
    """An event a document names: its first and last day, and its time when it gives just one."""

    first: date
    last: date
    minute: int | None = None


def _full_dates(text: str) -> list[tuple[int, int, date]]:
    """Where a text writes a date, and which day it is; a year may stand with another date."""
    days = list(ca._DAY.finditer(text))
    out = []
    for m in days:
        d = ca._date(m, ca._year_near(days, m))
        if d and d[0] and (real := ca._real_day(*d)):
            out.append((*m.span(), real))
    return out


def document_events(document: str) -> dict[str, Event]:
    """The day of every event a document gives a name to, "(the "STOP")", "The STOP took place on
    March 11, 2026": the date or the two joined dates of the sentence that names it, or, when that
    has none, of the sentence before it. A name with two different days has none."""
    found: dict[str, set[Event]] = {}
    for para in document.split("\n"):
        ends = [0, *(m.end() for m in re.finditer(r"(?<!\b[ap]\.m)(?<!\b\w)\.\s+(?=[A-Z])", para))]
        spans = [*zip(ends, [*ends[1:], len(para)], strict=True)]
        for n, (a, b) in enumerate(spans):
            here = para[a:b]
            named = [(m.start(), m[1]) for m in _DEFINED.finditer(here)]
            named += [(m.end(), m[1]) for m in _HAPPENED.finditer(here)]
            start = 0
            for at, name in sorted(named):
                told = bool(re.search(r"\bon$", here[:at]))
                text = here[at:] if told else here[start:at]
                days = _full_dates(text)
                if not days and not told and n and not start:
                    text = para[slice(*spans[n - 1])]
                    days = _full_dates(text)
                start = at
                if not days or len(days) > 2 or told and len(days) > 1:
                    continue
                first, last = days[0][2], days[-1][2]
                if not 0 <= (last - first).days <= 60:
                    continue
                clocks = [x for m in ca._CLOCK.finditer(ca._undated(text)) for x in ca._minutes(m)]
                one = clocks[0] if len(clocks) == 1 and first == last else None
                found.setdefault(name.casefold(), set()).add(Event(first, last, one))
    return {
        name: next(iter(sorted(e, key=lambda x: x.minute is None)))
        for name, e in found.items()
        if len({(x.first, x.last) for x in e}) == 1
    }


# ---------------------------------------------------------------- the clauses of a claim

_ITEM = (
    r"(?:calls?|texts?|messages?|voicemails?|chats?|exchanges?|conversations?|posts?|reply|replies)"
)
_UNDER = re.compile(r"\b(?P<w>after|before|following|prior to|upon|once|in response to)\b(?= \S)")
_AN_ITEM = r"(?:call|text|message|voicemail|exchange|conversation)"
_IT = re.compile(  # "after that", "after that call ended": the clause before
    rf"\W*(?:(?:which|it)\b|(?:that|this)\b(?! (?:\w+ )?{_AN_ITEM}\b)|(?:that|this)(?: \w+)?"
    rf" {_AN_ITEM}\b(?! (?:to|from|with|of|between|in|at|that)\b))"
)
_THEN = re.compile(
    r"\b(?:then|later|subsequently|afterwards?|thereafter|next|in response|in turn"
    r"|(?:after|before) which"
    r"|(?:after|following) (?:that|this|which)(?: (?:call|text|message)(?: ended)?)?)\b"
    r"(?! than\b| (?:of|day|morning|afternoon|evening|night|week|month|year)\b)"
)
_NO_THEN = re.compile(  # "the next call", "since then", "two minutes later": read elsewhere
    r"\b(?:until|a|the|no|or|not|by|since|much|even|its|her|his|their|days?|weeks?|hours?|minutes?"
    r"|seconds?|moments?|'s) $"
)
_REPLIED = re.compile(
    r"\b(?:replied|responded|wrote back|texted back|called (?:\w+ )?back|returned the call"
    r"|answered(?=[,:]? ?(?:\0|that\b|yes\b|no\b)))"
)
_PRECEDED = re.compile(  # "followed within seconds by"
    r"\b(?P<w>preceded|followed)\b(?:(?P<by>(?: [\w-]+){0,5}? by\b)"
    r"|(?= (?:the|an?|his|her|their|that|this|[\w-]+['’]s)\b))"
)
_NOT_SO = re.compile(
    r"\b(?:no|not|never|none|nothing|neither|without|nobody|last|first|only|until|ever|every|each"
    r"|again|both)\b|n't\b"
)
_CALLS = re.compile(r"\b(?:call(?:s|ed|ing)?|(?:tele)?phoned|dial\w*|rang|voicemails?|missed)\b")
_TEXTS = re.compile(
    r"\0|\b(?:text(?:s|ed|ing)?|messag\w+|wrote|writing|sent|sending|told|asked|replied|responded"
    r"|post\w*|said)\b"
)
_ON_NEXT = re.compile(
    r"\b(?P<own>'s )?(?:the )?(?:next|following) (?:(?:known|recorded|logged|phone|telephone) )*"
    r"(?P<kind>calls?|texts?|(?:text )?messages?|contacts?|communications?|called|phoned|texted"
    r"|wrote|messaged|in (?:contact|touch))\b"
)
_ANY_SIDE = re.compile(r"\b(?:on|in) the (?:phone|log|call log|device|[a-z ]*phone)\b")


@dataclass
class Clause:
    """A stretch of the claim that tells of one message or call."""

    spans: list[tuple[int, int]]
    under: bool = False  # it stands after an "after" or a "before"
    rows: list[Any] = field(default_factory=list)  # the records it speaks of
    wide: list[Any] = field(default_factory=list)  # and those its days and times do not leave out
    dated: list[Any] = field(default_factory=list)  # and those its clock times do not leave out

    def has(self, at: int) -> bool:
        return any(a <= at < b for a, b in self.spans)


@dataclass(frozen=True)
class Reading:
    """One thing a part says of when, and whether its records bear it out. `why` is why not."""

    at: int
    end: int
    why: str = ""


def _apart(a: Any, b: Any) -> list[float]:
    """The seconds from one record to another: from its start or, for a call, its end, and as the
    clock's minutes give it."""
    out = [(b.ts - a.ts).total_seconds()]
    if a.duration_s and a.duration_s < 10**6:
        out.append(max(out[0] - a.duration_s, 0) if out[0] >= 0 else out[0] + a.duration_s)
    x, y = (t.replace(second=0, microsecond=0) for t in (a.ts, b.ts))
    return [*out, (y - x).total_seconds()]


class Days:
    """What the parts of one answer say of when, against the records they cite. `check` is the
    AnswerCheck that reads the claim."""

    def __init__(
        self, check: Any, claim: str, parts: Sequence[Any], zone: ZoneInfo | None = None
    ) -> None:
        self.zone = zone  # the one to read an unknown zone as
        self.check, self.search, self.who = check, check.search, check.who
        self.claim, self.plain = claim, ca._blank(claim)
        self.read = check.who.reading(claim)
        self.text = self.read.text
        self.dates = [x for x in _full_dates(self.plain) if not self._told(*x[:2])]
        self.parts = [
            (check._span(claim, p), rows)
            for p in parts
            if (rows := [r for c in p.records if (r := self.search.row(c.id)) and r.ts])
        ]
        self.every = list({r.id: r for _, rows in self.parts for r in rows}.values())
        self.clauses = self._clauses()
        for c in self.clauses:
            self._find_rows(c)

    def _told(self, a: int, b: int) -> bool:
        """Whether a place in the claim stands in what a message is said to say."""
        return any(x <= a < y for x, y in self.read.told_at) or claim_times.is_told(
            self.plain, a, b, ()
        )

    # ------------------------------------------------------------------ clauses and their records

    def _sentence(self, at: int) -> tuple[int, int]:
        return sentence(self.plain, at)

    def _acts(self, a: int, b: int) -> bool:
        """Whether a stretch tells of a message or a call."""
        return any(
            a <= v.start < b and v.kind in ("tell", "write", "send", "call", "take", "both")
            for v in self.read.verbs
        ) or bool(re.search(rf"\b{_ITEM}\b", self.text[a:b]))

    def _does(self, c: Clause) -> bool:
        """Whether a clause says that a message or a call was sent, made or got, by a verb."""
        return any(c.has(v.start) and v.kind != "keep" for v in self.read.verbs) or bool(
            re.search(rf"\b{_ITEM}\b[^.;]{{0,40}} (?:came|went|followed|arrived|was|were)\b",
                      " ".join(self.text[a:b] for a, b in c.spans))
        )  # fmt: skip

    def _under_end(self, m: re.Match[str]) -> int:
        """Where what an "after" or a "before" governs ends."""
        _, end = self._sentence(m.start())
        for c in re.compile(r"[,;]").finditer(self.text, m.end(), end):
            if not any(a <= c.start() < b for a, b, _ in self.dates) and not re.match(
                r", (?:\d{4}\b|\0)", self.text[c.start() :]
            ):
                return c.start() + 1
        cut = next((a for a, _ in self.read.events if a > m.end() + 3), end)
        acts = [v.start for v in self.read.verbs if m.end() <= v.start < cut]
        return min(end, cut) if acts else end

    def _clauses(self) -> list[Clause]:
        t, under = self.text, []
        for m in _UNDER.finditer(t):
            if self._told(*m.span()) or _IT.match(t, m.end()) or _TO_A_CLOCK.match(t, m.end()):
                continue
            b = self._under_end(m)
            # "two days after Christmas to ask for work": nothing was sent or made there
            to = re.search(r" to [a-z]+\b", t[m.end() : b])
            acts = self._acts(m.end(), m.end() + to.start() if to else b)
            if acts and not re.match(rf" (?:the )?(?:{_MON}|\d)", t[m.end() : b]):
                under.append((m.start(), b))
        if not self._acts(0, len(t)):
            return [Clause([(0, len(t))])]
        events = {a for a, _ in self.read.events if not any(x < a < y for x, y in under)}
        cuts = {0, len(t)} | events | {x for s in under for x in s}
        out: list[Clause] = []
        lead: list[tuple[int, int]] = []
        for a, b in pairwise(sorted(cuts)):
            if (inside := any(x <= a < y for x, y in under)) or self._acts(a, b):
                out.append(Clause([*([] if inside else lead), (a, b)], inside))
                lead = lead if inside else []
            elif out and not lead and (
                not re.search(r"[^\W_]", t[a:b]) or re.match(r"\W*and\b", t[a:b])
            ):  # fmt: skip
                out[-1].spans.append((a, b))
            else:
                lead.append((a, b))
        if lead and out:
            out[-1].spans += lead
        return out

    def _local(self, r: Any) -> list[datetime]:
        """A record's time where the phone was: in its own zone and those the claim names, or, when
        none is known, in every zone of the United States."""
        named = ca._named_zones(self.plain)
        zones = [z for z in (self.search.zone(r.device_id), *named) if z]
        zones = zones or ([self.zone] if self.zone else [*US_ZONES])
        return [r.ts.astimezone(z) for z in zones]

    def _find_rows(self, c: Clause) -> None:
        """Finds the cited records that a clause speaks of: those of the parts that hold its
        words, as far as its people, its kind, its quotes, its day and its clock times single them
        out."""
        t = self.text
        rows = {
            r.id: r
            for (a, b), cited in self.parts
            for x, y in c.spans
            if re.search(r"\w|\0", t[max(a, x) : min(b, y)])
            for r in cited
        }
        # "after the call" may speak of what another part cites
        out = self.every if c.under else list(rows.values())

        def keep(test: Callable[[Any], bool]) -> None:
            nonlocal out
            out = [r for r in out if test(r)] or out

        said = " ".join(t[a:b] for a, b in c.spans)
        calls, texts = bool(_CALLS.search(said)), bool(_TEXTS.search(said))
        if calls != texts:
            keep(lambda r: bool(r.group) != calls)
        for x in self._people(c):
            keep(lambda r, x=x: fits(x, self.who.on([r])[0]))
        quotes = [q[1] for q in ca._QUOTED.finditer(self.claim)
                  if c.has(q.start())]  # fmt: skip
        keep(lambda r: any(claim_marks.holds(r.text, q) for q in quotes))
        c.wide = out
        days = {d for a, _, d in self.dates if c.has(a)}
        keep(lambda r: any(x.date() in days for x in self._local(r)))
        c.dated = out
        minutes = [
            w for m in ca._CLOCK.finditer(ca._undated(self.plain))
            if c.has(m.start()) and not self._told(*m.span())
            and not claim_times.bound(self.plain[: m.start()])
            for w in ca._minutes(m)
        ]  # fmt: skip
        keep(
            lambda r: any(
                abs(x.hour * 60 + x.minute - w) <= 3 for x in self._local(r) for w in minutes
            )
        )
        c.rows = out

    def _people(self, c: Clause) -> list[Someone]:
        """Those a clause itself puts on a side, by name or as whose act its verb is."""
        out = [
            x for x in self.read.people
            if x.named and x.side in (SENT, GOT, EITHER) and c.has(x.start)
            and (x.verb == "than" or c.has(x.at or x.start))
        ]  # fmt: skip
        for v in self.read.verbs:
            who = v.subject
            if (
                c.has(v.start)
                and isinstance(who, Someone)
                and who.named
                and not v.passive
                and v.kind in ("tell", "write", "send", "call", "take")
                and not self._told(v.start, v.end)
            ):
                out.append(
                    Someone(who.start, who.end, who.pieces, GOT if v.kind == "take" else SENT,
                            v.word, v.start)
                )  # fmt: skip
        return out

    def _own(self, at: int) -> list[Any]:
        """The records that the part a word stands in cites."""
        return [r for (a, b), rows in self.parts if a <= at < b for r in rows]

    def _rows_at(self, at: int, c: Clause, timed: bool = False) -> list[Any]:
        """The records that a word of a clause speaks of: of those its own part cites, the ones
        the clause singles out, when any is; with `timed`, whatever its clock times."""
        own, rows = self._own(at), c.dated if timed else c.rows
        ids = {r.id for r in own}
        return [r for r in rows if r.id in ids] or own or rows

    def _clause(self, at: int) -> Clause | None:
        return next((c for c in self.clauses if c.has(at)), None)

    def _before(self, c: Clause) -> Clause | None:
        """The clause that tells of what came up last before this one."""
        n = self.clauses.index(c)
        return next((x for x in reversed(self.clauses[:n]) if x.rows), None)

    def _uncited(self, c: Clause) -> Clause | None:
        """The clause just before, when it tells of a message or a call and no record is cited."""
        n = self.clauses.index(c)
        return self.clauses[n - 1] if n and self._does(self.clauses[n - 1]) else None

    def _main(self, c: Clause) -> Clause | None:
        """The clause that an "after ..." or "before ..." belongs to."""
        n, a = self.clauses.index(c), c.spans[0][0]
        head = self.text[self._sentence(a)[0] : a]
        opens = not self._acts(self._sentence(a)[0], a) or re.search(
            r"\b(?:and|but|that),? (?:(?:[\w-]+ ){0,4}?(?:seconds?|minutes?|hours?|days?) "
            r"|(?:shortly|just|soon) )?$",
            head,
        )
        others = self.clauses[n + 1 :] if opens else reversed(self.clauses[:n])
        here = self._sentence(a)
        return next(
            (
                x
                for x in others
                if not x.under and any(here in (self._sentence(i), self._sentence(j - 1))
                                       for i, j in x.spans)
            ),
            None,
        )  # fmt: skip

    def _main_rows(self, main: Clause, sub: Clause) -> list[Any]:
        """The records of what stands before or after something else; "the message came two
        minutes after one that asked" speaks of the clause before."""
        ids, under = ({r.id for r in x.rows} for x in (main, sub))
        if ids <= under and len(ids) == 1 and (prior := self._before(main)):
            return [*prior.rows, *(main.rows if under - ids else [])]
        return main.rows

    # ------------------------------------------------------------------ order

    def _different(self, a: Any, b: Any) -> bool:
        return not self.search.same_event(a, b)

    def _in_order(self, first: Sequence[Any], then: Sequence[Any], word: str) -> str:
        """Why some records do not stand before some others, or ""."""
        pairs = [(a, b) for a in first for b in then if self._different(a, b)]
        if not pairs or any((b.ts - a.ts).total_seconds() >= -2 for a, b in pairs):
            return ""
        a, b = pairs[0]
        return f"{word!r} puts {a.id} before {b.id}, and it came after it"

    def _orders(self) -> list[Reading]:
        t, out = self.text, []
        for c in self.clauses:
            if not c.under or not c.rows:
                continue
            m = _UNDER.match(t, c.spans[0][0])
            main = self._main(c)
            if m is None or main is None or not main.rows or not self._does(main):
                continue
            said = " ".join(t[a:b] for x in (c, main) for a, b in x.spans)
            if _NOT_SO.search(re.sub(r"\bmissed\b", "", said)):
                continue
            rows = self._main_rows(main, c)
            pair = (rows, c.rows) if m["w"] in ("before", "prior to") else (c.rows, rows)
            out.append(Reading(m.start(), m.end(), self._in_order(*pair, m["w"])))
        for rx in (_THEN, _REPLIED):
            for m in rx.finditer(t):
                c = self._clause(m.start())
                if (
                    c is None
                    or c.under
                    or self._told(m.start(), m.end())
                    or rx is _THEN
                    and _NO_THEN.search(t[: m.start()])
                    or not (prior := self._before(c) or self._uncited(c))
                    or _NOT_SO.search(" ".join(t[a:b] for a, b in c.spans))
                    or rx is _REPLIED
                    and re.match(r" to\b", t[m.end() :])
                ):
                    continue
                rows, before = self._rows_at(m.start(), c), prior.rows
                if rx is _REPLIED:  # it may answer any record that is cited
                    rows, before = self._own(m.start()), self.every
                if m[0].startswith("before"):
                    rows, before = before, rows
                out.append(Reading(m.start(), m.end(), self._in_order(before, rows, m[0])))
        return out

    def _precedes(self) -> list[Reading]:
        """ "His call preceded her text", "the call was followed by a text"."""
        t, out = self.text, []
        for m in _PRECEDED.finditer(t):
            a, b = self._sentence(m.start())
            left, right = Clause([(a, m.start())]), Clause([(m.end(), b)])
            if self._told(*m.span()) or _NOT_SO.search(t[a:b]):
                continue
            if not (self._acts(a, m.start()) and self._acts(m.end(), b)):
                continue
            for c in (left, right):
                self._find_rows(c)
            pair = (left.rows, right.rows)
            if (m["w"] == "preceded") == bool(m["by"]):
                pair = pair[::-1]
            out.append(Reading(m.start(), m.end(), self._in_order(*pair, m[0])))
        return out

    # ------------------------------------------------------------------ gaps

    def _pairs(self, at: int, end: int, way: str) -> tuple[list[tuple[Any, Any]], bool]:
        """The records a gap stands between, the earlier and the later by the claim's words, and
        whether the claim tells of both. "After" and "before" may name what it counts from."""
        c = self._clause(at)
        if c is None:
            return [], False
        back = way.startswith(("earlier", "before", "prior"))
        sub = next((x for x in self.clauses if x.under and x.spans[0][0] in (at, end, end + 1,
                    end - len(way))), None)  # fmt: skip
        if sub is not None:
            main = self._main(sub)
            here, there = (self._main_rows(main, sub) if main else []), sub.rows
        else:
            here = self._rows_at(at, c)
            there = [r for x in self.clauses[: self.clauses.index(c) + 1] for r in x.rows]
            if not any(self._different(a, b) for a in there for b in here):
                here, there = self._own(at) or c.wide, self.every
        pairs = [(b, a) if back else (a, b) for a in there for b in here if self._different(a, b)]
        return pairs, len(self.clauses) > 1 or len(self.every) > 1

    def _told_before(self, at: int) -> bool:
        """Whether the clause of a gap tells of a time or a quote before it, so that its records may
        be those the gap counts from: "is dated 12:03 a.m., and a minute later she asked"."""
        c = self._clause(at)
        head = self.text[c.spans[0][0] : at] if c and c.has(at) else ""
        return "\0" in head or bool(ca._CLOCK.search(head))

    def _any_two(self, at: int) -> list[tuple[Any, Any]]:
        """Each record of the part a word stands in beside each that the answer cites, the earlier
        first: whatever the clauses are read as, a gap stands between two of these."""
        return [
            (a, b) for x in self._own(at) for y in self.every if self._different(x, y)
            for a, b in [sorted((x, y), key=lambda r: r.ts)]
        ]  # fmt: skip

    def _gap(
        self, at: int, end: int, way: str, said: str, fits_: Callable[[float], bool]
    ) -> Reading | None:
        """Whether two cited records stand as far apart as the claim's words say."""
        pairs, both = self._pairs(at, end, way)
        if way == "of":
            pairs += [(b, a) for a, b in pairs]
        pairs = pairs or self._any_two(at)
        if not pairs:
            return Reading(at, end, f"{said!r} stands between two records: cite both") if both \
                else None  # fmt: skip
        if self._told_before(at):
            pairs += self._any_two(at)
        if any(fits_(g) for a, b in pairs for g in _apart(a, b)):
            return Reading(at, end)
        return Reading(at, end, f"no two records it cites stand {said!r} apart, in that order")

    def _gaps(self) -> list[Reading]:
        t, out = self.text, []
        for x in claim_times.amounts(ca._flat(self.claim).casefold()):
            way = _WAY.match(t, x.end) or (_OF.match(t, x.end) if x.side == "most" else None)
            if x.use != "gap" or not way or x.beyond or self._told(x.at, x.end):
                continue
            if any(y.seconds == x.seconds for r in self._own(x.at) if r.group
                   for y in claim_times.amounts(r.text)):  # fmt: skip
                continue  # "at 92% about an hour ago": the message's own words
            if _TO_A_CLOCK.match(t, way.end()) or self._outside(way):
                continue
            r = self._gap(x.at, way.end(), way["w"], x.said, lambda g, x=x: g >= -2 and
                          claim_times.fits_gap(x, [max(g, 0)]))  # fmt: skip
            out += [r] if r else []
        taken: list[tuple[int, int]] = [(r.at, r.end) for r in out]
        for rx, lo, hi in _WORDY:
            for m in rx.finditer(t):
                way = _WAY.match(t, m.end()) or (
                    _OF.match(t, m.end()) if m[0].startswith("within") else None
                )
                if way is None or any(a < way.end() and m.start() < b for a, b in taken):
                    continue
                if self._told(m.start(), m.end()) or _TO_A_CLOCK.match(t, way.end()):
                    continue
                if any(rx.search(r.text.casefold()) for r in self._own(m.start()) if r.group):
                    continue
                if self._outside(way) or re.search(rf"\b(?:{NUMBER}|half|an?) $", t[: m.start()]):
                    continue
                taken.append((m.start(), way.end()))
                r = self._gap(
                    m.start(),
                    way.end(),
                    way["w"],
                    m[0] + way[0],
                    lambda g, lo=lo, hi=hi: lo <= g <= hi or lo == 0 and -2 <= g <= hi,
                )
                out += [r] if r else []
        for m in _ADVERBS.finditer(t):
            if any(a < m.end() and m.start() < b for a, b in taken) or self._told(*m.span()):
                continue
            c = self._clause(m.start())
            if c is None or c.under:
                continue
            most = 65 if "hour" in m[0] else 5 if "second" in m[0] else 30 if "min" in m[0] else 15
            if not self._before(c):  # what came before is not told: all of them came that soon
                times = sorted(r.ts for r in self._rows_at(m.start(), c))
                if times and (times[-1] - times[0]).total_seconds() > (most + 1) * 60:
                    why = f"the records it cites do not all stand {m[0]!r} of one another"
                    out.append(Reading(m.start(), m.end(), why))
                continue
            r = self._gap(m.start(), m.end(), "later", m[0], lambda g, n=most: -2 <= g <= n * 60)
            out += [r] if r else []
        for m in _CLOSE.finditer(t):
            rows = sorted((c.rows if (c := self._clause(m.start())) else []), key=lambda r: r.ts)
            far = [min(_apart(a, b)) for a, b in pairwise(rows)]
            why = f"the records it cites do not stand {m[0]!r}" if max(far, default=0) > 900 else ""
            out += [Reading(m.start(), m.end(), why)] if far else []
        return out

    def _outside(self, way: re.Match[str]) -> bool:
        """Whether what "after" or "before" counts from is no record: "minutes after the theft"."""
        if way["w"] not in ("after", "before", "prior", "of"):
            return False
        rest = self.text[way.end() : self._sentence(way.start())[1]]
        rest = re.split(r"[,;.]", rest)[0]
        if not re.search(r"\w", rest) or _IT.match(rest):
            return False
        return not self._acts(way.end(), way.end() + len(rest))

    # ------------------------------------------------------------------ days

    def _day_of(self, r: Any, night: bool = True) -> set[date]:
        """The days a record may be said to be of: what comes before six in the morning is also of
        the night before."""
        out = set()
        for x in self._local(r):
            out |= {x.date(), (x - timedelta(hours=6 if night else 0)).date()}
        return out

    def _anchors(self, at: int, end: int, way: str) -> tuple[list[date], list[Any]]:
        """The days a count of days starts from, and the records of the clause that counts."""
        c = self._clause(at)
        if c is None or not (here := self._rows_at(at, c)):
            return [], []
        _, stop = self._sentence(at)
        if way in ("after", "before", "prior to", "of"):  # "three days after their call of March 9"
            rest = re.split(r",(?! \d{4})|;", self.plain[end:stop])[0]
            if days := [d for a, _, d in self.dates if end <= a < end + len(rest)]:
                return days, here
            sub = next((x for x in self.clauses if x.under and x.has(end - 1)), None)
            if sub is not None:
                main = self._main(sub)
                return [d for r in sub.rows for d in self._day_of(r)], (
                    self._main_rows(main, sub) if main else []
                )
            if re.search(r"\w", rest) and not _IT.match(rest):
                return [], []
        n = self.clauses.index(c)
        prior = [r for x in self.clauses[:n] for r in x.rows]
        days = [d for r in prior for d in self._day_of(r)]
        ids = {r.id for r in prior}
        here = [r for r in here if r.id not in ids] or here
        days += [d for a, _, d in self.dates if a < at and not (c.has(a) and c.has(at) and n)]
        rows = here if prior else self._own(at) or c.wide
        if not prior and len(rows) > 1 and not days:
            days = [d for r in rows for d in self._day_of(r)]
        return days, rows

    def _count(self, at: int, end: int, way: str, lo: int, hi: int) -> Reading | None:
        days, rows = self._anchors(at, end, way)
        if not days or not rows:
            return None
        if way == "of":  # "wrote again within a week of March 6" is not met by March 6 itself
            rows = [r for r in rows if not self._day_of(r) & set(days)] or rows
        sign = -1 if way.startswith(("before", "earlier", "prior", "prev", "prec")) else 1
        if not self._acts(*self._sentence(at)) and any(  # "Pickup today, return the next day"
            lo <= sign * (date(*d) - x.date()).days <= hi
            for r in rows if r.group for x in self._local(r) for d in told([(r.text, x)]).days
        ):  # fmt: skip
            return None
        apart = {(d - x).days for r in rows for d in self._day_of(r) for x in days}
        said = self.claim[at:end].strip()
        if (
            any(lo <= sign * n <= hi for n in apart)
            or way in ("apart", "of")
            and any(lo <= abs(n) <= hi for n in apart)
        ):
            return Reading(at, end)
        return Reading(at, end, f"no record it rests on stands at {said!r}: count the days")

    def _day_counts(self) -> list[Reading]:
        t, out = self.text, []
        for m in _DAYS.finditer(t):
            if self._told(*m.span()) or self._event_after(m.end()) or not (n := days_said(m)):
                continue
            if m["w"] == "of" and (m["hedge"] or "").strip() not in ("within", "inside"):
                continue
            if _WINDOW.search(t[: m.start()]):  # "in the three days after March 2": any of them
                n = 0, n[1]
            r = self._count(m.start(), m.end(), m["w"], *n)
            out += [r] if r else []
        for m in _NEXT_DAY.finditer(t):
            back = m["which"][:4] in ("prev", "prec", "prio")
            if self._told(*m.span()):
                out += self._told_day(m, -1 if back else 1)
                continue
            if t[: m.start()].endswith("by "):
                continue  # "wants it out by the next day": a term that is set, and no record's day
            r = self._count(m.start(), m.end(), "before" if back else "later", 1, 1)
            out += [r] if r else []
        for m in _SAME_DAY.finditer(t):
            if not (m["same"] or m["w"] or t[m.start() :][:4] == "that"):
                continue
            if self._told(*m.span()):
                out += self._told_day(m, 0) if m["same"] else []
                continue
            c = self._clause(m.start())
            r = self._count(m.start(), m.end(), "later", 0, 0)
            if r and not r.why and m["w"] and c and not c.under and (prior := self._before(c)):
                rows = self._rows_at(m.start(), c)
                pair = (prior.rows, rows) if m["w"] == "later" else (rows, prior.rows)
                r = Reading(r.at, r.end, self._in_order(*pair, m[0]))
            out += [r] if r else []
        return out

    def _told_day(self, m: re.Match[str], n: int) -> list[Reading]:
        """ "Asked her to come the next day": a day that the message names, if it names any,
        counted from its sending or from another day it names."""
        c = self._clause(m.start())
        for r in self._rows_at(m.start(), c) if c else []:
            sent = self._local(r)[0]
            days = {date(*d) for d in told([(r.text, sent)]).near(True)} if r.group else set()
            if not days or any(d + timedelta(days=n) in days for d in (sent.date(), *days) if n
                               or d == sent.date()):  # fmt: skip
                return []
        return [Reading(*m.span(), f"the message it cites names another day than {m[0]!r}")]

    # ------------------------------------------------------------------ the document's events

    def _event_name(self, text: str) -> str:
        """The name of an event of the document that opens a text, "the STOP", or ""."""
        for name in sorted(self.events, key=len, reverse=True):
            m = re.match(rf"\W*the {re.escape(name)}\b(?: ({_EVENTS})\b)?", text, re.I)
            # "the BIKE SHOP" is a place, and only its theft is an event
            if m and (m[1] or re.search(rf"\b{_EVENTS}$", name)):
                return name
        return ""

    @property
    def events(self) -> dict[str, Event]:
        """The events the document dates, and those the claim itself does, "the STOP on March 11,
        2026", when the document does not."""
        if self._events is None:
            self._events = document_events(self.who.document or "")
            for a, _, d in self.dates:
                m = re.search(rf"\bthe ({_LABEL}) (?:on|of) (?:(?:{_WEEKDAY}), )?$", self.claim[:a],
                              re.I)  # fmt: skip
                if m and m[1].isupper():
                    self._events.setdefault(m[1].casefold(), Event(d, d))
        return self._events

    _events: dict[str, Event] | None = None

    def _event_after(self, end: int) -> str:
        return self._event_name(self.claim[end:])

    def _by_event(self) -> list[Reading]:
        """Days and hours counted from an event of the document."""
        out: list[Reading] = []
        if not self.events:
            return out
        t = self.text
        rx = re.compile(r"\b(?P<w>after|before|prior to|following|during|of|since|until)(?= the )")
        for m in rx.finditer(t):
            name = self._event_after(m.end())
            c = self._clause(m.start())
            if not name or c is None or not c.rows or self._told(*m.span()):
                continue
            e = self.events[name]
            end = self.claim.casefold().index(name, m.end()) + len(name)
            head = t[: m.start()]
            if re.search(r"\b(?:starting|beginning|from|since|until|by)(?: \w+){1,3} $", head):
                continue  # the start or the end of a period
            fits_ = self._event_test(e, m["w"], head)
            if fits_ is None or (_NOT_SO.search(" ".join(t[a:b] for a, b in c.spans))):
                continue
            at, holds = fits_
            ok = holds and any(holds(r) for r in self._rows_at(m.start(), c))
            said = " ".join(self.claim[at:end].split())
            why = "" if ok else (
                f"the document gives no hour of the {name.upper()}, so {said!r} is open"
            ) if holds is None else (
                f"no record it rests on stands at {said!r}: by the document the {name.upper()} was"
                f" on {e.first:%B} {e.first.day}, {e.first.year}"
            )  # fmt: skip
            out.append(Reading(at, end, why))
        return out

    def _event_test(
        self, e: Event, way: str, head: str
    ) -> tuple[int, Callable[[Any], bool] | None] | None:
        """Where what is counted from an event begins, by the words before its name, and how a
        record is told to stand there, which nothing tells when the document gives no hour of it;
        None for words that say no more than its name."""
        head = re.sub(r" to the day $", " ", head)  # "two weeks to the day after"
        back = way in ("before", "prior to")
        sign = -1 if back else 1

        def days(lo: int, hi: int) -> Callable[[Any], bool]:  # from its first or its last day
            return lambda r: any(
                lo <= sign * (d - x).days <= hi for d in self._day_of(r) for x in (e.first, e.last)
            )

        def eve(r: Any) -> bool:  # of the event's own day, only what stands late on it
            return bool(days(1, 1)(r)) or any(x.hour >= 17 and x.date() == e.first
                                              for x in self._local(r))  # fmt: skip

        def gap(test: Callable[[float], bool]) -> Callable[[Any], bool]:
            start = datetime.combine(e.first, time(0)) + timedelta(minutes=e.minute or 0)
            return lambda r: any(
                test(sign * (x.replace(tzinfo=None) - start).total_seconds())
                for x in self._local(r)
            )

        if way == "during" and e.first == e.last and e.minute is None:
            return len(head), None  # nobody knows when that day it began or ended
        if way == "during" or way == "of" and (m := _THE_DAY.search(head)):
            at = len(head) if way == "during" else m.start()
            return at, lambda r: any(e.first <= d <= e.last for d in self._day_of(r))
        if way in ("following", "since"):
            return len(head), days(0, 10**6)
        if way == "of" and re.search(r"\bwithin (?:[\w-]+ ){1,4}$", head) and e.minute is None:
            if soon := next((x for x in claim_times.amounts(head) if x.end >= len(head) - 1), None):
                return soon.at, None  # "within an hour of the STOP"
        if way not in ("after", "before", "prior to"):
            return None
        if m := _DAYS_TO.search(head):
            # "during the week before": any day of it
            n = (0, 8 if m["unit"] == "week" else 32) if m["the"] else None
            n = days_said(m) if n is None or m["n"] or m["few"] else n
            if n is None:
                return None
            return m.start(), days(*((0, n[1]) if m["the"] else n))
        if m := _THE_DAY.search(head):
            # the evening before a night's theft may be that very day's
            if back and m["part"] in ("night", "evening") and e.first == e.last:
                return m.start(), eve
            same = back and m["part"] or e.first != e.last
            return m.start(), days(*((1, 7) if m["wd"] else (0 if same else 1, 1)))
        # "within an hour after": only when the document says at what time it was
        many = next((x for x in claim_times.amounts(head) if x.end >= len(head) - 1), None)
        for rx, _, hi in _WORDY:
            if many is None and (m := re.search(rf"(?:{rx.pattern}) $", head)):
                if e.minute is None:  # "in the hours before" may still be told by the day
                    return (m.start(), None) if hi <= 3600 else None
                return m.start(), gap(lambda g, hi=hi: -300 <= g <= hi + 300)
        if many:
            if e.minute is None:
                return many.at, None
            return many.at, gap(lambda g: g >= -300 and claim_times.fits_gap(many, [max(g, 0)]))
        return len(head), days(0, 10**6)

    # ------------------------------------------------------------------ part of the day, month

    def _parts_of_day(self) -> list[Reading]:
        t, out = self.text, []
        clocks = word_clocks(self.search.without_names(t))
        for x in clocks:
            c = self._clause(x.at)
            if c is None or not c.rows or self._told(x.at, x.end) or self._ranged(x.at, x.end):
                continue
            if any(map(x.fits, self._hours_told(x.at, c))):
                continue
            ok = any(x.fits(m.hour * 60 + m.minute + m.second / 60)
                     for r in self._rows_at(x.at, c, True) for m in self._ends(r))  # fmt: skip
            out.append(
                Reading(
                    x.at,
                    x.end,
                    "" if ok else f"no record it rests on is of {self.claim[x.at : x.end]!r}",
                )
            )
        for m in _DAY_PART.finditer(t):
            c = self._clause(m.start())
            if (
                c is None
                or not c.rows
                or any(x.at <= m.start() < x.end for x in clocks)
                or not _SAYS_WHEN.search(t[max(0, m.start() - 14) : m.start()])
                and not re.match(r" (?:of|on)\b", t[m.end() :])
                and not re.match(r"early|late|before|pre|over|mid|small", m[0])
                or self._told(*m.span())
            ):
                continue
            hours = next(h for n, (_, h) in enumerate(_HOURS) if m[f"h{n}"])
            if any(in_part(hours, x) for x in self._hours_told(m.start(), c)):
                continue  # "for six in the morning": the message's own hour
            # "the next morning" is of another day than its clause names
            moved = re.search(r"\b(?:next|following|previous|preceding) $", t[: m.start()])
            rows = self._own(m.start()) if moved else self._rows_at(m.start(), c, True)
            ok = any(in_part(hours, x.hour * 60 + x.minute) for r in rows for x in self._ends(r))
            why = "" if ok else f"no record it rests on is of the {m[0]}, in the phone's time"
            out.append(Reading(m.start(), m.end(), why))
        return out

    def _hours_told(self, at: int, c: Clause) -> set[int]:
        """The minutes of the day that the messages a word speaks of name themselves."""
        rows = [r for r in self._rows_at(at, c, True) if r.group]
        return told([(r.text, self._local(r)[0]) for r in rows]).minutes

    def _ends(self, r: Any) -> list[datetime]:
        """The local start and, for a call, the end of a record."""
        long = r.duration_s if r.duration_s and r.duration_s < 10**5 else 0
        return [y for x in self._local(r) for y in (x, x + timedelta(seconds=long))]

    def _ranged(self, a: int, b: int) -> bool:
        """Whether a time is one end of a period: "between nine and midnight"."""
        return bool(re.search(r"\b(?:between|from|to|until|and|through) $", self.text[:a])) or bool(
            re.match(r" (?:to|until|through|and) (?:about )?(?:\d|\w+ (?:in the|o'clock))",
                     self.text[b:])
        )  # fmt: skip

    def _months(self) -> list[Reading]:
        out = []
        for m in _COARSE.finditer(self.plain):
            c = self._clause(m.start())
            if c is None or not c.rows or self._told(*m.span()):
                continue
            head, tail = self.plain[: m.start()], self.plain[m.end() :]
            if _OPEN_ENDED.search(head) or _OPEN_ENDED_AFTER.match(tail):
                continue
            word, year = m["mon"] or m["mon2"], int(m["y"] or m["y2"] or m["y3"] or 0)
            if word and (not word[0].isupper() or not re.match(r"\W*(?:in|during)\b", m[0], re.I)
                         and not (year or m["nth"] or m["part"])):  # fmt: skip
                continue  # "may", "a March trip"
            lo, hi = 1, 31
            if m["nth"]:
                lo = hi = _nth(m["nth"])
            elif part := (m["part"] or "").casefold():
                lo, hi = (
                    (1, 13)
                    if re.match(r"early|(?:the )?(?:beg|start|first)", part)
                    else (17, 31)
                    if re.match(r"late|(?:the )?(?:end|last)", part)
                    else (8, 23)
                )
            elif m[0][:3].casefold() == "of " and claim_periods.some_of(head + "of "):
                why = f"which days {' '.join(m[0].split())!r} means here is not read"
                out.append(Reading(*m.span(), why))
                continue
            if not lo:
                continue
            want = month(word) if word else 0
            ok = any(
                (not want or x.month == want) and (not year or x.year == year)
                and (not want or lo <= x.day <= hi)
                for r in self._rows_at(m.start(), c) for x in self._day_of(r)
            )  # fmt: skip
            said = " ".join(m[0].split())
            out.append(Reading(*m.span(), "" if ok else f"no record it rests on is of {said!r}"))
        return out

    def _hours_of_days(self) -> list[Reading]:
        """ "At 9:12 a.m. on August 20": one record stands at that hour of that very day, not one
        at the hour and another on the day."""
        out = []
        for m in ca._CLOCK.finditer(ca._undated(self.plain)):
            days = [
                d for a, b, d in self.dates
                if re.fullmatch(r",? on (?:\w+day, )?", self.plain[m.end() : a])
                or re.fullmatch(r",? at ", self.plain[b : m.start()])
            ]  # fmt: skip
            head = self.plain[: m.start()]
            days = claim_agrees.in_turn(self.plain, m, self.dates) or days
            if len(days) != 1 or self._told(*m.span()) or claim_times.bound(head):
                continue
            if re.search(r"\bbetween\b|\bfrom\b|\b(?:to|until|through) $", head[-60:]):
                continue
            minutes = ca._minutes(m)
            here = [x for r in self._own(m.start()) for x in self._local(r)]
            stands = [x for x in here if any(abs(x.hour * 60 + x.minute - w) <= 3 for w in minutes)]
            # none of that day at all: the day itself is what differs, and its part says so
            mixed = stands and any(x.date() == days[0] for x in here)
            if mixed and not any(x.date() == days[0] for x in stands):
                why = f"what it cites at {m[0]} is of another day than {days[0]:%B} {days[0].day}"
                out.append(Reading(*m.span(), why))
        return out

    # ------------------------------------------------------------------ the next one

    def _nexts(self) -> list[Reading]:
        """ "The next call": a look at the phone finds none of that kind between the two."""
        out = []
        for m in _ON_NEXT.finditer(self.text):
            c = self._clause(m.start())
            if c is None or not c.rows or self._told(*m.span()):
                continue
            word = m[0].strip(" '")
            prior = self._before(c)
            before = prior.rows if prior and not prior.under else self.every
            pairs = [
                (a, b) for b in self._rows_at(m.start(), c) for a in before if self._different(a, b)
            ]
            pairs = [(a, b) for a, b in pairs if a.ts <= b.ts]
            if not pairs:
                continue
            kind = m["kind"]
            calls, texts = (
                kind.startswith(("call", "phon")),
                bool(re.match("text|mess|wrote", kind)),
            )
            between = [self._between(a, b, c, m, calls, texts) for a, b in pairs]
            why = "" if None in between else f"{word!r} is not so: {between[0]} stands between"
            out.append(Reading(*m.span(), why))
        return out

    def _between(
        self, a: Any, b: Any, c: Clause, m: re.Match[str], calls: bool, texts: bool
    ) -> str | None:
        rows = [
            *(() if texts else self.search._calls),
            *(() if calls else self.search._messages),
        ]
        rows = [r for r in rows if r.ts and a.ts < r.ts < b.ts and r.device_id == b.device_id
                and self._different(a, r) and self._different(r, b)]  # fmt: skip
        if not _ANY_SIDE.search(self.text, m.end()):
            whose = [x for x in self.read.people if x.named and x.end == m.start() and m["own"]]
            if whose:
                caller = Someone(whose[0].start, whose[0].end, whose[0].pieces, SENT)
                rows = [r for r in rows if fits(caller, self.who.on([r])[0])]
            else:
                same = self.search._keys(b)
                people = [Someone(x.start, x.end, x.pieces, EITHER) for x in self._people(c)]
                rows = [
                    r for r in rows
                    if self.search._keys(r) & same
                    or people and len({x.start for x in people}) > 1
                    and all(fits(x, self.who.on([r])[0]) for x in people)
                ]  # fmt: skip
        return min(rows, key=lambda r: r.ts).id if rows else None

    # ------------------------------------------------------------------ the answer's parts

    @property
    def readings(self) -> list[Reading]:
        if self._readings is None:
            self._readings = [
                *self._orders(), *self._precedes(), *self._gaps(), *self._day_counts(),
                *self._by_event(), *self._parts_of_day(), *self._months(), *self._hours_of_days(),
                *self._nexts(),
            ]  # fmt: skip
        return self._readings

    _readings: list[Reading] | None = None

    def problems(self, p: Any) -> list[str]:
        """Why a part called shown or to confirm does not say when, as its records have it."""
        a, b = self.check._span(self.claim, p)
        if a < 0 or not self.every:
            return []
        return list(dict.fromkeys(r.why for r in self.readings if r.why and a <= r.at < b))

    def all_so(self, p: Any) -> tuple[bool | None, str]:
        """Whether everything read here in a part is as the records have it, None when nothing is
        read, and what is left of the part's words without it."""
        a, b = self.check._span(self.claim, p)
        here = [r for r in self.readings if a <= r.at < b]
        rest = self.plain[a:b]
        for r in here:
            x, y = r.at - a, min(r.end - a, len(rest))
            rest = rest[:x] + " " * (y - x) + rest[y:]
        return (not any(r.why for r in here) if here else None), rest


_ORDINALS = (
    "first second third fourth fifth sixth seventh eighth ninth tenth eleventh twelfth thirteenth"
    " fourteenth fifteenth sixteenth seventeenth eighteenth nineteenth twentieth"
).split()
_ORDINAL = "|".join(
    [*_ORDINALS, *(f"twenty-{x}" for x in _ORDINALS[:9]), "thirtieth", "thirty-first"]
)
_COARSE = re.compile(
    rf"\b(?:(?:the )?(?P<nth>{_ORDINAL}) (?:day )?of (?P<mon>{_MON})(?:,? (?P<y>(?:19|20)\d\d))?"
    r"|(?:(?P<part>early|mid|late|(?:the )?(?:beginning|start|middle|end|first (?:half|part|week)"
    r"|last week) of|(?:late|early) in)[- ])?"
    r"(?:(?:in|during|of|throughout) )?"
    rf"(?P<mon2>{_MON})(?:,? (?P<y3>(?:19|20)\d\d))?(?! ?\d|\.? \d)"
    r"|(?:in|during) (?P<y2>(?:19|20)\d\d)(?! ?h(?:ou)?rs|\d))\b",
    re.I,
)
_OPEN_ENDED = re.compile(
    r"\b(?:between|from|since|until|till|through|to|by|and|after|before|or|for|of|\d+(?:st|nd|rd|th)?"
    r")\W* $",
    re.I,
)
_OPEN_ENDED_AFTER = re.compile(
    rf"\W*(?:to|through|until|and|or|–|-)\W+(?:{_MON}|\d)"
    r"|(?:'s)? (?:\w+ )?(?:extraction|examination|search|warrant|arrest|report|seizure)\b",
    re.I,
)


def _nth(word: str) -> int:
    tens, _, ones = word.casefold().rpartition("-")
    if word.casefold() == "thirtieth":
        return 30
    return _ORDINALS.index(ones) + 1 + (20 if tens == "twenty" else 30 if tens else 0)
