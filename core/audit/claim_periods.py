"""The days that a claim counts over when it names them another way than by a first and a last day.

"In March 2026", "the week beginning March 2", "the four days after the STOP", "early March": each
is read as its first and last day. Where the words allow more than one reading ("the week of March
2") every one of them is given, and a count may fit any. Words that this file does not read are
left to the days the search asked for, as before.
"""

from __future__ import annotations

import re
from calendar import monthrange
from datetime import date, timedelta

from core.audit.claim_counts import NUMBER, number

Span = tuple[date, date]

_MONTHS = "january february march april may june july august september october november december"
_NUMBER_OF = {m: n for n, m in enumerate(_MONTHS.split(), 1)}
_NAMED = "|".join(m.capitalize() for m in _MONTHS.split())
# a month by itself: "in March 2026", "from February to April 2026", not "March 7"
_MONTH = re.compile(
    rf"\b(?P<m>{_NAMED}|{_NAMED.upper()})\b(?!\.?,? \d{{1,2}}(?!\d))"
    r"(?:,? (?:of )?(?P<y>\d{4})\b)?"
)
_OVER = re.compile(  # what may stand before it when it is a period
    r"\b(?:(?P<part>early|mid|middle|late|beginning|start|end|first half|second half)[- ]?"
    r"(?:part )?(?:in |of |to )?(?:(?:early|mid|late)[- ])?"
    rf"|(?P<nth>first|second|third|fourth|last|final) (?:(?P<n>{NUMBER}) )?"
    r"(?P<u>days?|weeks?) (?:of|in) |(?:in|during|throughout|within|over|across|for|of|from"
    r"|between|to|through|and|until) )(?:the )?(?:(?:entire |whole |full |calendar )?month of )?$",
    re.I,
)
# what else may stand before "of March 2026" where the whole month is meant; after any other word,
# "the close of March", "the latter part of March", how much of it is meant is not read
_ALL_OF = re.compile(
    r"\b(?:month|all|whole|entirety|calls?|messages?|imessages?|texts?|voicemails?|e-?mails?|sms"
    r"|contacts?|conversations?|records?|entries|exchanges?) of (?:the )?$",
    re.I,
)
_SOME_OF = re.compile(  # "one week in March", "a few days in March"
    r"\b(?:nights?|days?|weeks?|weekends?|weekdays|(?:mon|tues|wednes|thurs|fri|satur|sun)days"
    r"|mornings?|afternoons?|evenings?|fortnights?|period|stretch|span|window|time|point|part"
    r"|parts|half|spell|run) (?:in|during|within|of) $",
    re.I,
)
_ON_SO_MANY = re.compile(  # "on two Tuesdays in March", which are counted themselves
    rf"\bon (?:{NUMBER}) (?:\w+ )?\w+ (?=(?:in|during) $)", re.I
)
_ONE_END = re.compile(r"\b(?:to|through|and|until|from|between) (?:the )?$", re.I)
_BEGINS = re.compile(  # "starting in March 2026": nothing says how long it went on
    r"\b(?:start|beginn|commenc|end|resum|continu)(?:ing|s|ed) (?:in|with|during) (?:the )?$", re.I
)
_LESS = re.compile(  # "in March 2026, mostly at the start", "in March 2026 up to the 10th"
    r"^,? (?:(?:mostly|mainly|chiefly|largely|early|late|especially) "
    r"|(?:up to|until|till|before|after) (?:the )?(?:mid\w*|\d+(?:st|nd|rd|th))\b"
    r"|(?:on|in|at|by|toward|towards) (?:the )?(?:\w+ )?(?:start|end|days?|weeks?|beginning"
    r"|middle|half|part|weekends?|weekdays|\d+(?:st|nd|rd|th))\b)",
    re.I,
)
_IN = re.compile(r"\b(?:in|during|throughout|early|mid|late|weeks? of|days of)[ -]$", re.I)
NO_YEAR = 4  # stands for a year the words do not give; it has a February 29
_TO = re.compile(r"^(?: to | through | and | until | ?[–-] ?)(?:early |mid-? ?|late )?$", re.I)

_UNIT = r"(?P<u>day|week|fortnight|month)(?P<many>s)?"
_BEFORE_DAY = re.compile(  # "the four days beginning on Monday, March 2": what stands before a day
    rf"(?:\b(?P<over>in|during|over|within|throughout|for|across) (?:the |a |an )?"
    r"(?:(?:first|next|last|following|whole|entire|full) )?)?"
    rf"(?:\b(?P<n>{NUMBER}|a)[ -])?(?:(?:consecutive|full|whole|calendar|straight) )?\b{_UNIT}"
    r"(?:[- ](?:period|span|window|stretch))?"
    r" (?:(?P<on>of|beginning|starting|commencing|(?:that|which) (?:began|started)|from)"
    r"|(?P<after>(?:immediately )?(?:after|following)|that followed|since)"
    r"|(?P<before>(?:immediately )?(?:before|preceding)|prior to|leading up to|that preceded)"
    r"|(?P<end>ending|(?:that|which) ended))"
    r"(?: (?:with|on))?(?: (?:mon|tues|wednes|thurs|fri|satur|sun)day,?)?(?: the)? $",
    re.I,
)
_AFTER_DAY = re.compile(  # "March 2 and over the following three days", what stands after one
    r"^,? and (?:also )?(?:(?:on|over|in|during|for|through|throughout) )?(?:the )?"
    r"(?:day (?P<one>after|before)\b"
    rf"|(?:(?P<n>{NUMBER}) )?(?:following|next|succeeding|subsequent) (?:(?P<n2>{NUMBER}) )?"
    rf"{_UNIT}\b"
    rf"|(?P<n3>{NUMBER}) (?P<u3>day|week)s (?:after|that followed|thereafter)\b)",
    re.I,
)


def _month(y: int, m: int) -> Span:
    return date(y, m, 1), date(y, m, monthrange(y, m)[1])


def _days(n: int) -> timedelta:
    return timedelta(days=n)


def _weeks_of(d: date) -> list[Span]:
    """The calendar weeks a day stands in, from a Monday and from a Sunday."""
    monday, sunday = d - _days(d.weekday()), d - _days((d.weekday() + 1) % 7)
    return [(monday, monday + _days(6)), (sunday, sunday + _days(6))]


def names_a_month(text: str) -> bool:
    """Whether a text names a month as when something was: "in March 2026", not "may have"."""
    return any(m["y"] or _IN.search(text[: m.start()]) for m in _MONTH.finditer(text))


def months(text: str) -> list[Span]:
    """The first and the last day of the month, or the months, that a text names as a period, once
    for each fair reading; none when it names no such period with a year."""
    found = list(_MONTH.finditer(text))
    years = [int(m["y"]) for m in found if m["y"]]
    over = [m for m in found if _OVER.search(text[: m.start()])]
    if not years and len(over) == 1 and _IN.search(text[: over[0].start()]):
        years = [NO_YEAR]  # "in March": of whatever year the files hold
    if not over or not years or len(over) > 2:
        return []
    if len(over) == 2 and not _TO.search(text[over[0].end() : over[1].start()]):
        return []
    last_y = int(over[-1]["y"] or years[0])
    last_m, first_m = (_NUMBER_OF[x["m"].casefold()] for x in (over[-1], over[0]))
    first_y = int(over[0]["y"] or last_y - (first_m > last_m))
    if years != [NO_YEAR] and not (1900 < first_y < 2100 and 1900 < last_y < 2100):
        return []
    a, b = _month(first_y, first_m)[0], _month(last_y, last_m)[1]
    if a > b:
        return []
    if len(over) == 1:
        before = text[: over[0].start()]
        if _BEGINS.search(before):
            return []
        if _ONE_END.search(before) or _LESS.search(text[over[0].end() :]):
            return []
        return _within(before, a, b)
    # "from late February to early March": each end as its own words give it
    head = _within(text[: over[0].start()], *_month(first_y, first_m))
    tail = _within(text[over[0].end() : over[1].start()], *_month(last_y, last_m))
    return list(dict.fromkeys((x, y) for x, _ in head for _, y in tail if x <= y))


def some_of(before: str) -> bool:
    """Whether the words before a month say that some of it is meant, "at the close of", and code
    does not read how much."""
    said = _OVER.search(before)
    if said and (said["part"] or said["nth"]):
        return False
    return bool(re.search(r"\bof (?:the )?$", before, re.I)) and not _ALL_OF.search(before)


def _within(before: str, a: date, b: date) -> list[Span]:
    """How much of a month, from `a` to `b`, the words right before its name mean, once for each
    fair reading, or none when they are not read."""
    said = _OVER.search(before)
    part = (said["part"] or "").casefold() if said else ""
    if part in ("early", "beginning", "start"):
        return [(a, a + _days(n - 1)) for n in (10, 7, 15)]
    if part in ("mid", "middle"):
        return [(a + _days(x - 1), a + _days(y - 1)) for x, y in ((10, 20), (11, 20), (13, 17))]
    if part in ("late", "end"):
        return [(b - _days(n - 1), b) for n in (11, 10, 7, 15)]
    if part:
        return [(a, a + _days(14)) if part[0] == "f" else (a + _days(15), b)]
    if said and said["nth"]:
        return _nth(said, a, b)
    if some_of(before):
        return []
    return [] if _SOME_OF.search(_ON_SO_MANY.sub(" ", before)) else [(a, b)]


def _nth(said: re.Match[str], a: date, b: date) -> list[Span]:
    """ "The first week of March", "the last ten days of March"."""
    nth, n = said["nth"].casefold(), number(said["n"]) if said["n"] else 1
    if not said["n"] and said["u"].casefold().endswith("s"):  # "the first days of March"
        few = [_days(k) for k in (6, 9, 14)]
        return [(b - k, b) if nth in ("last", "final") else (a, a + k) for k in few]
    size = n * (7 if said["u"].casefold().startswith("week") else 1)
    if nth in ("last", "final"):
        if size % 7:
            return [(max(a, b - _days(size - 1)), b)]
        return [(max(a, b - _days(size - 1)), b), (max(a, _weeks_of(b)[0][0] - _days(size - 7)), b)]
    at = ("first", "second", "third", "fourth").index(nth)
    if at and n > 1:
        return []
    first = a + _days(at * size)
    out = [(first, min(b, first + _days(size - 1)))]
    if not size % 7:
        for week, _ in _weeks_of(a):  # by the calendar: from its first day, or its first whole one
            starts = (week, week + _days(7)) if a - week < _days(5) else (week + _days(7),)
            for start in starts if week < a else ():
                x = start + _days(7 * at)
                out.append((max(a, x), min(b, x + _days(size - 1))))
    return list(dict.fromkeys(x for x in out if x[0] <= x[1]))


def around(text: str, a: int, b: int, first: date, last: date) -> list[Span]:
    """The days that the words around a day or an event count from it, once for each fair reading:
    it stands from `a` to `b` in the text and lasted from `first` to `last`. None when they count
    none, or when what they count is not read."""
    try:
        return _around(text, a, b, first, last)
    except (OverflowError, ValueError):  # "ninety thousand days after"
        return []


def phrase(text: str, a: int, b: int) -> tuple[int, int]:
    """Where the words that count days from a day or an event begin and end."""
    m, n = _BEFORE_DAY.search(text[:a]), _AFTER_DAY.match(text[b:])
    return m.start() if m else a, b + n.end() if n else b


_EARLY = re.compile(
    r"\b(?:early|late|during|within)"
    rf"(?= (?:(?:early|late) )?(?:in |of |the month of )?(?:{_NAMED})\b)",
    re.I,
)


def unloosed(text: str) -> str:
    """The text without "early", "late" and "during" where they stand with a month, and no hour."""
    return _EARLY.sub(lambda m: " " * len(m[0]), text)


def _around(text: str, a: int, b: int, first: date, last: date) -> list[Span]:
    if m := _AFTER_DAY.match(text[b:]):
        if m["one"]:
            return [(first, last + _days(1)) if m["one"] == "after" else (first - _days(1), last)]
        n = next((number(m[k]) for k in ("n", "n2", "n3") if m[k]), 1)
        size = n * _size(m["u"] or m["u3"])
        if m["many"] and not (m["n"] or m["n2"]):
            return []
        return [(first, last + _days(size))]
    m = _BEFORE_DAY.search(text[:a])
    if not m or m["many"] and not m["n"]:
        return []
    n = number(m["n"]) if m["n"] else 1
    size, day = n * _size(m["u"]), _days(1)
    if m["on"]:
        if m["on"].casefold() == "of" and m["u"].casefold() != "day":
            weeks = _weeks_of(first) if size == 7 else []
            return [(first, first + _days(size - 1)), *weeks]
        if m["u"].casefold() == "month":
            return [(first, first + _days(n)) for n in (29, 30)]
        return [(first, first + _days(size - 1))] if m["n"] or m["on"] != "from" else []
    if m["end"]:
        return [(last - _days(size - 1), last)]
    if not m["over"] and m["n"]:  # "two weeks after March 2" is one day
        near = 1 if size > 6 else 0
        x = last + _days(size) if m["after"] else first - _days(size)
        return [(x - _days(near), x + _days(near))]
    if size == 1:  # "the day after March 2"
        return [(last + day, last + day) if m["after"] else (first - day, first - day)]
    if m["after"]:
        return [(last + day, last + _days(size)), (last, last + _days(size)),
                (last, last + _days(size - 1))]  # fmt: skip
    return [(first - _days(size), first - day), (first - _days(size), first),
            (first - _days(size - 1), first)]  # fmt: skip


def _size(unit: str) -> int:
    return {"day": 1, "week": 7, "fortnight": 14, "month": 31}[unit.casefold()]


# Words that may say when, however they do: a claim with none of them names no time at all
_ANY_TIME = re.compile(
    rf"\b(?:{_NAMED}|{_NAMED.upper()})\b"
    r"|\b(?:19|20)\d\d\b"
    r"|\b(?:seconds?|minutes?|hours?|days?|nights?|weeks?|weekends?|months?|years?|period"
    r"|time ?frame|morning|afternoon|evening|noon|midnight|today|yesterday|tomorrow"
    r"|(?:mon|tues|wednes|thurs|fri|satur|sun)days?|after\w*|before|until|till|since|then|during|while|when|within|later|earlier"
    r"|between (?:the|his|her)|following|next|again|prior|preceding|subsequent\w*|previous\w*"
    r"|same|that|those|these|this|dates?|recent\w*|first|last)\b",
    re.I,
)


def timeless(text: str) -> bool:
    """Whether a claim says in no way when."""
    return not _ANY_TIME.search(text)
