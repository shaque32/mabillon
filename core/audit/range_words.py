"""Which of a claim's date and time words the range a row searches really holds (`whole_claim`).

A row carries its range as two instants and as words. The words are the model's or the claim's,
and may not be what the instants say: "before March 12" beside the range of March 12 itself, or
"at 9:00 p.m." beside a range that ends a day late. So the instants decide here. Every date, clock
time, month and year the claim writes is read as the span it means, with the word before it
("before", "from", "until"), and is held only when it accounts for an edge of the range while both
edges are accounted for. What is not held is left over, and the claim is not decided by code.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Iterator, Mapping
from dataclasses import dataclass, field, replace
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from core.contracts import TimeWindow

Span = tuple[int, int]
_DAY = timedelta(days=1)
_MINUTE = timedelta(minutes=1)
_SECOND = timedelta(seconds=1)
_ABOUT = timedelta(minutes=15)  # "at roughly 9:00 p.m.": as wide as any row reads it
# and what the signed case01 sheet reads "about" as: a record further off contradicts the claim
_SIGNED_ABOUT = timedelta(minutes=8)


@dataclass(frozen=True)
class Reader:
    """How the filler reads the dates, clock times and zones a claim writes."""

    dates: Callable[[str], list[tuple[Span, list[tuple[int, int, int | None]]]]]
    times: Callable[[str], list[tuple[Span, list[time]]]]
    zones: Mapping[str, timedelta | str]  # a zone's words in lower case: its offset or its place


@dataclass
class Held:
    """What one range holds: the words it accounts for, and the "before" or "after" whose other
    end nobody stated (`guessed`): a record inside such a range fits the claim, but one outside
    it does not contradict it. `unread` is every date and time word when it holds none of them.
    `others` is each other range the same words may mean, by the words that leave it open: "since
    March 12" with that day or without it. The outcome must be the same for each. `each` is where
    the words name two days one by one ("on March 15 and March 16"), and `no_year` a day written
    without its year."""

    used: list[Span] = field(default_factory=list)
    guessed: list[Span] = field(default_factory=list)
    unread: list[Span] = field(default_factory=list)
    others: list[tuple[Span, datetime, datetime, str]] = field(default_factory=list)
    each: list[Span] = field(default_factory=list)
    no_year: list[Span] = field(default_factory=list)


@dataclass(frozen=True)
class _Mention:
    span: Span  # with "about", a weekday or "the day of" before it
    first: datetime
    after: datetime
    role: str  # at, from, to, before, upto, after, since
    opener: Span | None
    slack: timedelta = timedelta(0)
    clock: bool = False
    till: bool = False  # "until March 12", which may leave that day out
    last: datetime | None = None  # where its last day begins, when it names days
    each: bool = False  # "March 15 and March 16"
    no_year: bool = False


_FAR = timedelta(days=3650)  # past either end of any record, where nobody stated the other end
_HEDGE_RE = re.compile(
    r"(?:\b(?:about|approximately|approx\.?|around|roughly)\s+)+$", re.IGNORECASE
)
_WEEKDAY = r"(?:mon|tues|wednes|thurs|fri|satur|sun)day"
_LEAD_RE = re.compile(
    rf"\b(?:{_WEEKDAY},?\s+(?:the\s+)?|that\s+(?:same\s+)?day,\s+|(?:the\s+)?(?:day|date|month|year)\s+of\s+)$",
    re.IGNORECASE,
)
_WEEKDAY_AFTER_RE = re.compile(rf",?\s+(?:\(?(?:an?\s+)?{_WEEKDAY}\b\)?)", re.IGNORECASE)
_ROLES = {
    "before": "before",
    "prior to": "before",
    "on or before": "upto",
    "no later than": "upto",
    "not later than": "upto",
    "by": "upto",
    "until": "to",
    "till": "to",
    "through": "to",
    "thru": "to",
    "to": "to",
    "and": "and",
    "-": "to",
    "\u2013": "to",
    "after": "after",
    "on or after": "since",
    "since": "since",
    "from": "from",
    "between": "between",
    "during": "at",
    "throughout": "at",
}
_ROLE_RE = re.compile(
    r"(?:\b(?P<w>on\s+or\s+before|on\s+or\s+after|prior\s+to|(?:no|not)\s+later\s+than|before|after"
    r"|since|until|till|through|thru|from|between|during|throughout|by|to|and)\s+|(?P<d>[-\u2013])\s*)"
    r"(?:the\s+)?$",
    re.IGNORECASE,
)
_PERIOD_RE = re.compile(
    r"\b(?:in|during|over|for|within)\s+(?:the|a)\s+(?:time\s+)?(?:period|time|timeframe|span)\s+$",
    re.IGNORECASE,
)
_INCLUSIVE_RE = re.compile(r"\s*,?\s*\(?inclusive\b\)?", re.IGNORECASE)
_HOLIDAY_RE = re.compile(
    r"\b(?:New\s+Year['’]s(?:\s+(?:Day|Eve))?|Valentine['’]s\s+Day|Memorial\s+Day|Independence\s+Day"
    r"|Labor\s+Day|Halloween|Veterans\s+Day|Thanksgiving(?:\s+Day)?|Christmas(?:\s+(?:Day|Eve))?)"
    r"\s*,?\s*$",
)
# "from March 12 on", "March 12 or later": open in a way the word before it does not say
_OPEN_AFTER_RE = re.compile(
    r"\s*,?\s*(?:onwards?\b|on\b(?!\s+\S)|on(?=\s*,)|forward\b|(?:or|and)\s+(?:later|earlier|after|before"
    r"|since|thereafter)\b(?!\s+(?:(?:about|approximately|around|roughly)\s+)?\d))",
    re.IGNORECASE,
)
_NO_HALF_RE = re.compile(r"[1-9](?::\d\d)?|1[0-2](?::\d\d)?")
_BARE_RE = re.compile(
    r"(?<![\w.,:/])(?P<h>\d{1,2})(?::(?P<m>\d{2}))?\s*(?:and|to|until|till|through|thru|-|\u2013)\s*"
    r"(?:(?:about|approximately|around|roughly)\s+)?$",
    re.IGNORECASE,
)
_PART_RE = re.compile(
    r"\b(?:(?:the|that)\s+)?(?P<w>morning|afternoon|evening|night)s?\b", re.IGNORECASE
)
# "the night of March 12, at 1:30 a.m." may be March 13, so a night ends at midnight here
_PART_HOURS = {"morning": (0, 12), "afternoon": (12, 18), "evening": (17, 24), "night": (18, 24)}
_MONTHS = {
    m: i for i, m in enumerate("jan feb mar apr may jun jul aug sep oct nov dec".split(), start=1)
}
_MONTH = (
    r"(?:january|february|march|april|may|june|july|august|september|october|november|december"
    r"|jan|feb|mar|apr|jun|jul|aug|sept?|oct|nov|dec)\b\.?"
)
_JOIN = r"\s*(?:,\s*and\b|,|\b(?:and|to|through|thru)\b|-|\u2013)\s*"
_MONTH_RE = re.compile(
    rf"(?:\b(?P<m>{_MONTH})(?:{_JOIN}{_MONTH})*?(?:{_JOIN}(?P<m2>{_MONTH}))?,?\s+(?:of\s+)?)?"
    r"\b(?P<y>(?:19|20)\d\d)\b",
    re.IGNORECASE,
)


def held(
    text: str,
    window: TimeWindow,
    read: Reader,
    tied: Iterable[tuple[Span, date]] = (),
    *,
    until: bool = False,
    absent: bool = False,
) -> Held:
    """The date and time words of `text` that this range holds. `tied` is where the claim writes a
    day by a defined event ("the day after the RAID"), with that day. With `until`, the range must
    end where the day the claim names begins ("first made contact on March 12"). `absent` is a
    range in which the claim says there was nothing."""
    tz = ZoneInfo(window.tz)
    start = window.start_utc.astimezone(tz).replace(tzinfo=None)
    last = window.end_utc.astimezone(tz).replace(tzinfo=None)
    # both ends are inclusive: the range of March 12 may end 23:59:59 or at the next midnight
    end = (last if last.second == 0 else last + _SECOND).replace(microsecond=0)
    edges = "the extraction's own" in window.raw
    days = [*_days(text, read, start, end, tied)]
    named = {d for m in days for d in (m.first.date(), (m.after - _SECOND).date())}
    if (
        until
        and len(days) > 1
        and any(m.role != "at" for m in days)
        or any(until and m.after - m.first > _DAY for m in days)
    ):
        # "first made contact between March 10 and March 12": nothing came before the first of them
        first = min(m.first for m in days)
        if end == first and not any(m.role in ("before", "after", "open") for m in days):
            return Held(
                [sp for m in days for sp in (m.span, m.opener) if sp is not None],
                no_year=[m.span for m in days if m.no_year],
            )
        return Held(unread=[m.span for m in days])
    if until:
        days = [replace(m, role="before") if m.role == "at" else m for m in days]
    clocks = [*_clocks(text, read, start, end, named)]
    mentions = [*days, *clocks]
    if not mentions:
        return Held()
    best = Held()
    for used, guessed in _accounts(mentions, start, end, edges, named, absent):
        spans = [sp for m in used for sp in (m.span, m.opener) if sp is not None]
        if (lead := used[0].opener) and (w := _PERIOD_RE.search(text[: lead[0]])):
            spans.append(w.span())
        if w := _INCLUSIVE_RE.match(text, used[-1].span[1]):
            spans.append(w.span())
        for m in used:
            spans += _zone_after(text, m, tz, read)
            if not m.clock and (w := _WEEKDAY_AFTER_RE.match(text, m.span[1])):
                spans.append(w.span())
        # the same day written twice: "On March 21, 2026, the day after the RAID"
        spans += [
            m.span
            for m in days
            if m not in used
            and m.role in ("at", "before")
            and any((m.first, m.after) == (n.first, n.after) for n in used)
        ]
        if any(m.clock for m in used):
            on = {start.date(), (end - _SECOND).date()}
            spans += [
                sp
                for m in days
                if m.first.date() in on and m.after - m.first == _DAY and m.role in ("at", "from")
                for sp in [m.span, *_zone_after(text, m, tz, read)]
            ]
        if len(set(spans)) > len(set(best.used)):
            best = Held(
                spans,
                [m.opener or m.span for m in used if guessed],
                others=[*_others(used, start, end, guessed, absent)],
                each=[m.span for m in used if m.each],
                no_year=[m.span for m in [*used, *days] if m.no_year],
            )
    if not best.used:
        return Held(unread=[m.span for m in mentions])
    if end - start < _DAY:
        best.used += _parts(text, start, end)
    return best


def loose(text: str, window: TimeWindow, read: Reader, words: Span) -> Held | None:
    """What a range holds whose words leave room ("shortly after 9:00 p.m. on March 12", "at
    midnight on March 12", "on the night of March 12, at 1:30 a.m."), when it lies where one of
    their readings does, or None. The checks try the other readings (`loose_time.others`)."""
    tz = ZoneInfo(window.tz)
    start = window.start_utc.astimezone(tz).replace(tzinfo=None)
    end = window.end_utc.astimezone(tz).replace(tzinfo=None)
    days = [*_days(text, read, start, end, ())]
    if len({(m.first, m.after) for m in days}) != 1 or days[0].after - days[0].first != _DAY:
        return None
    first, near = days[0].first, timedelta(minutes=75)
    spans = [m.span for m in days] + [m.opener for m in days if m.opener is not None]
    at = []
    for span, clocks in read.times(text):
        spans.append(span)
        if text[slice(*span)].strip().casefold() == "midnight":
            at += [first, first + _DAY]
        elif clocks:
            t = datetime.combine(first.date(), clocks[-1])
            at += [t, t + _DAY] if t.hour < 6 else [t]
    if not any(abs(start - t) <= near and abs(end - t) <= near for t in at):
        return None
    for m in days:
        spans += _zone_after(text, m, tz, read)
        if w := _WEEKDAY_AFTER_RE.match(text, m.span[1]):
            spans.append(w.span())
    for span, _ in read.times(text):
        spans += _zone_after(text, replace(days[0], span=span), tz, read)
    return Held([words, *spans], no_year=[m.span for m in days if m.no_year])


def _accounts(
    mentions: list[_Mention],
    start: datetime,
    end: datetime,
    edges: bool,
    named: set[date],
    absent: bool = False,
) -> Iterator[tuple[list[_Mention], bool]]:
    """Each way the claim's words account for both edges, and whether one end is a guess."""
    for m in mentions:
        begins = m.first - m.slack <= start <= m.first
        ends = m.after <= end <= m.after + m.slack
        day_start = start.time() == time(0) and start.date() in named
        day_end = end.time() == time(0) and (end - _DAY).date() in named
        several = m.role == "between" and m.after - m.first > _DAY  # "between March 3 and 9"
        if (m.role in ("at", "from") or several) and begins and ends:
            yield [m], False
        if m.role in ("before", "upto", "to"):
            at = m.first if m.role == "before" or m.clock else m.after
            if at <= end <= at + (_MINUTE if m.clock else timedelta(0)) + m.slack:
                if m.clock and day_start or edges:
                    yield [m], False
                elif not m.clock and start < m.first:
                    yield [m], True
        if m.role in ("after", "since", "from"):
            at = m.after if m.role == "after" and not m.clock else m.first
            wide = _MINUTE if m.clock and m.role == "after" else timedelta(0)
            if at - m.slack <= start <= at + wide:
                if m.clock and day_end or edges:
                    yield [m], False
                elif not m.clock and m.role != "from" and end > m.after:
                    yield [m], True
        after = m.clock and m.role == "after" and m.first <= start <= m.first + _MINUTE
        if m.role in ("from", "between", "since") and begins or after:
            for n in mentions:
                joins = n.role == "to" or n.role == "and" and m.role == "between"
                # "after 9:05 p.m. and before 9:20 p.m."
                joins |= m.role in ("after", "since") and n.role in ("before", "upto") and n.clock
                if not joins or n.span[0] < m.span[1]:
                    continue
                low = n.first if n.clock or n.till and absent else n.after
                # "between approximately 2:06 p.m. and 2:22 p.m." is about at both ends
                if low <= end <= n.after + max(m.slack, n.slack):
                    yield [m, n], False


def _others(
    used: list[_Mention], start: datetime, end: datetime, guessed: bool, absent: bool
) -> Iterator[tuple[Span, datetime, datetime, str]]:
    """Each other range these words may mean, as wide or as narrow as they can be read,
    and "minute" or "day" where the two differ by the one that opens or closes the range alone."""
    about = max((m.slack for m in used if m.clock), default=timedelta(0))
    for m in used:
        words = m.opener or m.span
        exact = m.clock and about and len(used) > 1 and not m.slack
        if exact and used[0].role == "between" and used[0].slack:
            m = replace(m, slack=about)  # "between approximately 9:00 and 10:00 p.m."
            exact = False
        begins = m.role in ("at", "from", "between", "since", "after")
        ends = m.role not in ("from", "between", "since", "after")
        if exact and begins:  # "between 9:00 and about 10:00 p.m.": about at that end alone
            yield words, m.first, end, ""
        if m.clock:
            if begins and m.slack:
                yield m.span, m.first - _SIGNED_ABOUT, end, ""
            if ends and m.slack:
                yield m.span, start, m.first + _SIGNED_ABOUT, ""
            if m.slack and m.role == "before":  # and no later than the time itself
                yield m.span, start, m.first, ""
            if m.slack and m.role == "after":
                yield m.span, m.first, end, ""
            if not m.slack and m.role == "after":  # the minute itself, or from its end
                edge = "minute" if start >= m.first else ""
                yield m.span, m.first, end, edge
                yield m.span, m.after, end, edge
            if not m.slack and ends and m.role != "at":
                edge = "minute" if end <= m.after else ""
                yield m.span, start, m.first, edge
                yield m.span, start, m.after, edge
        elif absent and m.role == "since":
            yield m.span, m.after, end, "day"
        elif absent and m.till:
            yield m.span, start, m.last or m.first, "day"
        if guessed and begins:
            yield words, start, end + _FAR, ""
        elif guessed:
            yield words, start - _FAR, end, ""


def _till(words: str) -> bool:
    return re.search(r"(?i)\b(?:until|till?)\b", words) is not None


def _role(text: str, begin: int, end: int) -> tuple[str, Span | None]:
    if _OPEN_AFTER_RE.match(text, end):
        return "open", None  # no edge of a range is ever read from it
    m = _ROLE_RE.search(text[:begin])
    if m is None:
        return "at", None
    word = " ".join((m["w"] or m["d"]).casefold().split())
    if word == "throughout":
        return "at", None  # read by an absence alone (`whole_claim`): one call is not throughout
    return _ROLES[word], m.span()


def _mention(
    text: str, span: Span, first: datetime, after: datetime, *, clock: bool = False
) -> _Mention:
    begin, slack = span[0], timedelta(0)
    if m := _HEDGE_RE.search(text[:begin]):
        begin = m.start()
        slack = _ABOUT if clock else timedelta(0)
        # "between approximately 2:06 and 2:22 p.m." is about at both ends
    while m := _LEAD_RE.search(text[:begin]):
        begin = m.start()
    role, opener = _role(text, begin, span[1])
    if role == "and" and not re.search(r"(?i)\bbetween\b", text[:begin]):
        role = "at"
    if (m := _HOLIDAY_RE.search(text[:begin])) and not clock:
        begin = m.start()
        role, opener = _role(text, begin, span[1])
    till = opener is not None and _till(text[slice(*opener)])
    return _Mention((begin, span[1]), first, after, role, opener, slack, clock, till)


def _days(
    text: str, read: Reader, start: datetime, end: datetime, tied: Iterable[tuple[Span, date]]
) -> Iterator[_Mention]:
    taken: list[Span] = []
    for span, written in read.dates(text):
        taken.append(span)
        for year in dict.fromkeys((start.year, end.year)):  # "March 12", its year in the row
            found = [_date(y or year, m, d) for m, d, y in written]
            if None in found or not found:
                continue
            first, final = found[0], found[-1]
            if first > final or len(found) > 1 and _apart(text, span, first, final):
                continue
            midnight = datetime.combine(final, time(0))
            found_one = _mention(text, span, datetime.combine(first, time(0)), midnight + _DAY)
            yield replace(
                found_one,
                each=len(found) > 1 and _joined(text, span),
                till=found_one.till or len(found) > 1 and _till(text[slice(*span)]),
                last=midnight,
                no_year=not any(y for _, _, y in written),
            )
            if all(y for _, _, y in written):
                break
    for span, day in tied:
        yield _mention(
            text, span, datetime.combine(day, time(0)), datetime.combine(day, time(0)) + _DAY
        )
    for m in _MONTH_RE.finditer(text):
        if any(a < m.end() and m.start() < b for a, b in taken):
            continue
        year = int(m["y"])
        months = [_MONTHS[x[:3].casefold()] for x in (m["m"], m["m2"]) if x] or [1, 12]
        after = datetime(year + months[-1] // 12, months[-1] % 12 + 1, 1)
        yield _mention(text, m.span(), datetime(year, months[0], 1), after)


def _apart(text: str, span: Span, first: date, final: date) -> bool:
    """Whether "March 12 and 14" names two days, not the days from one to the other."""
    return _joined(text, span) and final - first > _DAY


def _joined(text: str, span: Span) -> bool:
    """Whether "March 12 and 13" names two days one by one: no "between" before them."""
    joined = re.search(r"(?i)\band\b", text[slice(*span)])
    return bool(joined) and not re.search(r"(?i)\bbetween\s+(?:\w+day,?\s+)?$", text[: span[0]])


def _clocks(
    text: str, read: Reader, start: datetime, end: datetime, named: set[date]
) -> Iterator[_Mention]:
    on = sorted({start.date(), (end - _SECOND).date(), end.date()})
    if named:
        on = [d for d in on if d in named or d - _DAY in named and d == end.date()]
    for span, read_as in read.times(text):
        clocks = read_as
        written = text[slice(*span)].strip()
        if _NO_HALF_RE.fullmatch(written) and not re.match(r"\s*(?:hours|hrs)\b", text[span[1] :]):
            half = {m["w"].casefold() for m in _PART_RE.finditer(text)}
            if len(half) == 1 and not written.startswith("12"):  # "on the morning of ..., at 9:14"
                clocks = [t for t in clocks if (t.hour < 12) == (half == {"morning"})]
            if len(half) != 1 or written.startswith("12") or not clocks:
                # "at 9:00": morning or evening; "between 2:06 and 2:22 p.m." is read below
                continue
        midnight = written.casefold() == "midnight"
        for clock in clocks[-1:]:
            for d in on:
                at = datetime.combine(d, clock)
                if d not in named and named and at != datetime.combine(d, time(0)):
                    continue
                m = _mention(text, span, at, at + _MINUTE, clock=True)
                if midnight and (m.role not in ("to", "and") or not start < at <= start + _DAY):
                    continue  # "at midnight on March 12" may start that day or end it
                yield m
                bare = _BARE_RE.search(text[: m.span[0]] if m.slack else text[: span[0]])
                if bare is None:
                    continue
                hour, minute = int(bare["h"]), int(bare["m"] or 0)
                if not 1 <= hour <= 12 or minute > 59:
                    continue
                before = at.replace(hour=hour % 12, minute=minute)
                before += timedelta(hours=12) if before + timedelta(hours=12) < at else timedelta(0)
                if before < at:
                    b = _mention(text, bare.span("h"), before, before + _MINUTE, clock=True)
                    stop = bare.end("m") if bare["m"] else bare.end("h")
                    yield _Mention(
                        (b.span[0], stop), b.first, b.after, b.role, b.opener, b.slack, True
                    )
                    if b.slack:  # "between approximately 2:06 and 2:22 p.m."
                        yield _Mention(m.span, at, at + _MINUTE, m.role, m.opener, _ABOUT, True)


def _zone_after(text: str, m: _Mention, tz: ZoneInfo, read: Reader) -> list[Span]:
    """The zone written right after a date or time, when the range was read in that zone."""
    for n in (3, 2, 1):  # "Eastern Standard Time", "Eastern Time", "EST" or "Eastern"
        words = rf"(?:[A-Za-z]+\s+){{{n - 1}}}[A-Za-z]+"
        zone = re.match(rf"\W{{0,3}}(?:in\s+\(?)?({words})\b", text[m.span[1] :])
        if zone and _same_zone(zone.group(1), m.first.replace(tzinfo=tz), read.zones):
            return [(m.span[1] + zone.start(1), m.span[1] + zone.end(1))]
    return []


def _same_zone(words: str, at: datetime, zones: Mapping[str, timedelta | str]) -> bool:
    """Whether these words name the zone the range was read in: the same offset that day."""
    said = " ".join(words.split()).casefold()
    zone = zones.get(said, zones.get(f"{said} time"))
    if zone is None:
        return False
    if isinstance(zone, str):
        return at.astimezone(ZoneInfo(zone)).utcoffset() == at.utcoffset()
    return zone == at.utcoffset()


def _parts(text: str, start: datetime, end: datetime) -> list[Span]:
    """ "that evening" beside a range that lies in the evening of its day."""
    midnight = datetime.combine(start.date(), time(0))
    low, high = ((x - midnight).total_seconds() / 3600 for x in (start, end))
    return [
        m.span()
        for m in _PART_RE.finditer(text)
        if _PART_HOURS[m["w"].casefold()][0] <= low + 0.25
        and high - 0.3 <= _PART_HOURS[m["w"].casefold()][1]
    ]


def _date(year: int, month: int, day: int) -> date | None:
    try:
        return date(year, month, day)
    except ValueError:
        return None
