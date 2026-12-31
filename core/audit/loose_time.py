"""A claim whose words for its time leave room: "shortly after 9 p.m.", "at midnight on March 12",
"on the night of March 12, at 1:30 a.m.", "after 9 p.m. on March 12", "before March 12".

The range a check reads is one reading of such words, so a record outside it can still be the one
the claim means. So (finds W17 and W18, the overseer's rulings of 2026-12-30):

1. The range stays the one the words give. A check that passes on it passes.
2. A check that fails on it is run on the other readings (`others`). Where one of them passes, the
   result stays open and its line names the record (`core/audit/checks/base.py`). A record that fits
   none still contradicts the claim: "at midnight on March 12" and a message at 3 p.m.
3. "Before", "after" and the like have no other end. The filler gives it none of the model's: an
   open date runs to the phone's own first or last record, an open time to its day's edge.

How each is read:

- "shortly", "soon", "just" or "moments" after or before a time: up to `SHORTLY` on that side.
- "midnight" on a day: the start or the end of that day.
- a time before 6 a.m. in "the night of", "the evening of" or "late on" a day: that day or the next.
- "after 9 p.m. on March 12": any later time. "On March 12, after 9 p.m.": that night too, until
  6 a.m. The same for "before", which never reaches back past the day in the second form.
- "before March 12", "since March 12": any earlier or later day.

`NEAR` is allowed on each side of the first three.

"About", "approximately" or "around" a time: a record up to `ABOUT` from the time written leaves a
fail open, only at the end that says so (`about`; "between approximately 9:00 and 10:00 p.m." says
it of both). What passes stays what the range holds. A count or an absence is read the same way
where it fails, and a pass of one stands.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import UTC, datetime, time, timedelta
from zoneinfo import ZoneInfo

from core.contracts import TimeWindow

# the templates whose range a check compares with a record's time
TEMPLATES = frozenset({"record_time", "caller", "message_count", "no_contact"})
NEAR = timedelta(minutes=15)
SHORTLY = timedelta(hours=1)
ABOUT = timedelta(minutes=30)
SMALL_HOURS = time(6)
_DAY = timedelta(days=1)
_US = timedelta(microseconds=1)
# how far an open side reaches: past any record of a phone
_FAR = timedelta(days=366 * 60)
# what a range run to the phone's own records says of its two ends (`assumption_filler._open_range`)
FIRST_RECORD = "the extraction's first dated record"
LAST_RECORD = "its last dated record"

_MONTH = (
    r"(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|"
    r"sept?(?:ember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\.?"
)
_WEEKDAY = r"(?:mon|tues|wednes|thurs|fri|satur|sun)day"
_DATE = (
    rf"(?:(?:{_WEEKDAY},?\s+)?{_MONTH}\s+\d{{1,2}}(?:st|nd|rd|th)?\b(?!:)"
    rf"(?:,?\s+\d{{4}}\b)?|{_MONTH},?\s+\d{{4}}\b)"
)
_CLOCK = r"(?:\d{1,2}(?::\d{2})?\s*[ap]\.?\s?m\b\.?|(?:[01]?\d|2[0-3]):[0-5]\d\b|noon\b|midnight\b)"
_ABOUT = r"(?:(?:about|approximately|around|roughly)\s+)?"
_AFTER = (
    r"(?:(?:on\s+or\s+)?after|since|(?:starting|beginning|commencing)(?:\s+(?:at|on|in))?|"
    r"as\s+of|no\s+earlier\s+than)"
)
_BEFORE = r"(?:(?:on\s+or\s+)?before|prior\s+to|until|till|up\s+to|by|no\s+later\s+than)"
# "two days after March 12", "the evening after": a distance from the day, not an open range
_NO_DISTANCE = "".join(
    rf"(?<!\b{w}\s)"
    for w in (
        "second", "seconds", "minute", "minutes", "hour", "hours", "day", "days", "night",
        "nights", "evening", "evenings", "morning", "mornings", "afternoon", "week", "weeks",
        "weekend", "month", "months", "year", "years",
    )
)  # fmt: skip
_ONWARD = r"\s*,?\s*(?:(?:and|or)\s+(?:later|after(?:wards?)?|thereafter)|onwards?|thereafter)\b"
_AND_EARLIER = r"\s*,?\s*(?:and|or)\s+(?:earlier|before)\b"

_DATE_RE = re.compile(_DATE, re.IGNORECASE)
_DAY_RE = re.compile(rf"\b{_MONTH}\s+(\d{{1,2}})(?!\d|:)", re.IGNORECASE)
_MONTH_DAY_RE = re.compile(r"\b([a-z]{3})[a-z]*\.?\s+(\d{1,2})(?!\d|:)")
# "June 2 through 5, 2026", "June 2-5", "June 2, 2026 through the 5th": the range has both ends.
# Never a number of things: "since June 2 and 5 calls later", "June 2 and at 5 Main Street"
_SECOND_DAY_RE = re.compile(
    rf"{_DATE}\s*,?\s*(?:to|through|thru|and|until|till|-|\u2013|\u2014)\s*(?:the\s+)?"
    r"(?:\d{1,2}(?:st|nd|rd|th)\b|\d{1,2}(?=\s*(?:$|[,.;:)]|(?:19|20)\d\d\b))(?!:\d))",
    re.IGNORECASE,
)
_CLOCK_RE = re.compile(_CLOCK, re.IGNORECASE)
_SHORTLY_RE = re.compile(
    r"\b(?:shortly|soon|just|right|immediately|(?:a\s+few\s+|some\s+)?(?:moments|minutes|seconds)|"
    r"a\s+(?:moment|little)|not\s+long)\s+(?P<side>after|before)\s+"
    rf"{_ABOUT}{_CLOCK}",
    re.IGNORECASE,
)
_MIDNIGHT_RE = re.compile(r"\b(?:(?:at|around|about|approximately)\s+)*midnight\b", re.IGNORECASE)
_NIGHT_RE = re.compile(
    rf"\b(?:on\s+)?(?:the\s+)?(?:late\s+)?(?:night|evening)\b(?:\s+of\s+{_DATE})?|"
    rf"\blate\s+on\s+{_DATE}|\blate\s+(?:that|at)\s+night\b|\bovernight\b",
    re.IGNORECASE,
)
# "ten minutes after 9 p.m." names a minute; "minutes after 9 p.m." does not
_NUMBERED_RE = re.compile(
    r"(?:\d|\b(?:one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|fifteen|twenty|"
    r"thirty|forty|fifty))\s+$",
    re.IGNORECASE,
)
_SMALL_RE = re.compile(r"\b(?:12|[1-5])(?::\d{2})?\s*a\.?\s?m\b", re.IGNORECASE)
_AFTER_TIME_RE = re.compile(
    rf"\b{_NO_DISTANCE}{_AFTER}\s+{_ABOUT}{_CLOCK}|{_CLOCK}{_ONWARD}", re.IGNORECASE
)
_BEFORE_TIME_RE = re.compile(
    rf"\b{_NO_DISTANCE}{_BEFORE}\s+{_ABOUT}{_CLOCK}|{_CLOCK}{_AND_EARLIER}", re.IGNORECASE
)
_AFTER_DATE_RE = re.compile(rf"\b{_NO_DISTANCE}{_AFTER}\s+{_DATE}|{_DATE}{_ONWARD}", re.IGNORECASE)
_BEFORE_DATE_RE = re.compile(
    rf"\b{_NO_DISTANCE}{_BEFORE}\s+{_DATE}|{_DATE}{_AND_EARLIER}", re.IGNORECASE
)


_HEDGED_RE = re.compile(
    r"\b(?:about|approximately|approx\.?|around|roughly|circa|or\s+about)\s+(?:at\s+)?"
    rf"(?P<t>{_CLOCK}|\d{{1,2}}(?=\s*(?:and|to|until|through|-|\u2013)\s*{_CLOCK}))",
    re.IGNORECASE,
)
# the second time of "between approximately 9:00 and 10:00 p.m." is as rough as the first
_AND_TIME_RE = re.compile(rf"\s*and\s*(?P<t>{_CLOCK})", re.IGNORECASE)
_BETWEEN_RE = re.compile(r"\bbetween\s+$", re.IGNORECASE)
# each time of day a range writes: "between 9 and 9:05 p.m." has two
_WRITTEN_RE = re.compile(
    rf"{_CLOCK}|\b\d{{1,2}}(?::\d{{2}})?(?=\s*(?:and|to|until|through|-|\u2013)\s*{_ABOUT}{_CLOCK})",
    re.IGNORECASE,
)
_HOUR_RE = re.compile(r"(\d{1,2})(?::(\d{2}))?\s*(?:([ap])\.?\s?m)?", re.IGNORECASE)


@dataclass(frozen=True)
class Loose:
    """Words of a time that leave room: what kind they are, the words, and where they stand."""

    kind: str  # shortly after, shortly before, midnight, night, after, before
    words: str
    start: int
    end: int
    of_a_date: bool = False  # an open date ("after March 12"), not an open time of day
    that_day: bool = False  # an open time after its day: "On March 12, after 9 p.m."

    @property
    def is_open(self) -> bool:
        return self.kind in ("after", "before")


def _found(kind: str, m: re.Match[str], **more: bool) -> Loose:
    return Loose(kind, " ".join(m.group(0).split()), m.start(), m.end(), **more)


def _dates(text: str) -> int:
    """How many dates the text writes. "Monday, June 2, 2026" and "June 2" are one; June 2 of two
    years is two, and so is "June 2 through 5"."""
    years: dict[str, set[str]] = {}
    for d in _DATE_RE.finditer(text):
        written = d.group(0).lower()
        m = _MONTH_DAY_RE.search(written)
        year = re.search(r"\d{4}$", written)
        years.setdefault(" ".join(m.groups()) if m is not None else written, set()).update(
            [year.group(0)] if year is not None else []
        )
    more = 1 if _SECOND_DAY_RE.search(text) else 0
    return sum(max(1, len(y)) for y in years.values()) + more


def read(text: str) -> Loose | None:
    """The words in `text` (a range's own words, or a claim with its quoted words blanked) that
    leave room, or None. Two times or two dates close a range: "after 9 p.m. and before 11 p.m."
    has both ends."""
    if FIRST_RECORD in text or LAST_RECORD in text:
        return None  # code's own reading, run to the phone's records
    clocks, days = list(_CLOCK_RE.finditer(text)), list(_DATE_RE.finditer(text))
    times = {re.sub(r"[\s.]", "", m.group(0)).lower() for m in clocks}
    dates = _dates(text)
    if m := _SHORTLY_RE.search(text):
        if _NUMBERED_RE.search(text[: m.start()]):
            return None
        return _found(f"shortly {m['side'].lower()}", m) if len(times) == 1 else None
    if len(times) == 1 and dates <= 1:
        for kind, rx in (("after", _AFTER_TIME_RE), ("before", _BEFORE_TIME_RE)):
            if m := rx.search(text):
                return _found(kind, m, that_day=bool(days) and days[0].start() < m.start())
    if m := _MIDNIGHT_RE.search(text):
        return _found("midnight", m)
    if dates == 1 and _SMALL_RE.search(text) and (m := _NIGHT_RE.search(text)):
        return _found("night", m)
    if not clocks and dates == 1:
        for kind, rx in (("after", _AFTER_DATE_RE), ("before", _BEFORE_DATE_RE)):
            if m := rx.search(text):
                return _found(kind, m, of_a_date=True)
    return None


def fixed_ends(raw: str) -> tuple[bool, bool]:
    """Whether the range's start and its end are the phone's own first and last record (an open
    date, or "never"): an instant the file gives, which no time zone moves (find W27)."""
    it = read(raw)
    open_date = it is not None and it.of_a_date
    return (
        FIRST_RECORD in raw or (open_date and it.kind == "before"),
        LAST_RECORD in raw or (open_date and it.kind == "after"),
    )


def _hedged(text: str) -> list[tuple[str, str]]:
    """Each time of day the text calls approximate: its words, and the time in them."""
    out = []
    for m in _HEDGED_RE.finditer(text):
        out.append((" ".join(m.group(0).split()), m["t"]))
        n = _AND_TIME_RE.match(text, m.end())
        if n and _BETWEEN_RE.search(text[: m.start()]):
            out.append((" ".join(text[m.start() : n.end()].split()), n["t"]))
    return out


def _minutes(clock: str) -> tuple[int, int] | None:
    """A time of day in minutes from midnight, and how often it comes round: 12 hours where it
    does not say which half of the day."""
    word = clock.strip().lower()
    if word in ("noon", "midnight"):
        return (720 if word == "noon" else 0), 1440
    m = _HOUR_RE.match(word)
    if m is None:
        return None
    hour, minute = int(m[1]), int(m[2] or 0)
    if m[3]:
        return hour % 12 * 60 + 720 * (m[3] == "p") + minute, 1440
    return hour * 60 + minute, 1440 if hour > 12 else 720


def _off(end: datetime, read_as: tuple[int, int]) -> int:
    """How many minutes this time of day lies from the end of a range, the nearest time round."""
    off = (read_as[0] - end.hour * 60 - end.minute) % read_as[1]
    return off - read_as[1] if off > read_as[1] / 2 else off


def about(window: TimeWindow) -> tuple[str, TimeWindow, TimeWindow] | None:
    """The words that call an end of the range approximate, and the range with each such end moved
    `ABOUT` out from the time written and `ABOUT` in from it. An end takes the time written nearest
    to it: "between 9:00 and about 9:10 p.m." is exact at 9:00. None where no words do, or where
    neither end stands by such a time. The narrow one ends before it starts for one time alone."""
    zone, said = ZoneInfo(window.tz), []
    first, final = [window.start_utc, window.start_utc], [window.end_utc, window.end_utc]
    written = [t for m in _WRITTEN_RE.finditer(window.raw) if (t := _minutes(m.group(0)))]
    for words, clock in _hedged(window.raw):
        read_as = _minutes(clock)
        if read_as is None:
            continue
        for ends, end in ((first, window.start_utc), (final, window.end_utc)):
            local = end.astimezone(zone)
            off = _off(local, read_as)
            nearest = min((abs(_off(local, t)) for t in written), default=abs(off))
            if abs(off) > NEAR / timedelta(minutes=1) or nearest < abs(off):
                continue
            at = end.replace(second=0, microsecond=0) + timedelta(minutes=off)
            step = ABOUT if ends is first else -ABOUT
            ends[0], ends[1] = at - step, at + step
            said.append(words)
    if not said:
        return None
    wide = {"start_utc": min(first[0], window.start_utc), "end_utc": max(final[0], window.end_utc)}
    narrow = {"start_utc": max(first), "end_utc": min(final)}
    return (
        max(said, key=len),
        window.model_copy(update=wide),
        window.model_copy(update=narrow),
    )


def marked(window: TimeWindow, claim: str) -> TimeWindow:
    """The range with the claim's own loose words after its words, where a model copied less of the
    claim ("1:30 a.m." of "on the night of March 12, at 1:30 a.m.", "9:00 p.m." of "at about 9:00
    p.m."). `claim` has its quoted words blanked. Only for a claim with one date and one time, so
    the words are this range's."""
    window = _marked(window, claim)
    if _hedged(window.raw) or len(_DATE_RE.findall(claim)) > 1:
        return window
    clocks = [m.group(0) for m in _CLOCK_RE.finditer(claim)]
    said = _hedged(claim)
    if not said or len(clocks) > len(said):
        return window
    words = said[-1][0]
    if about(window.model_copy(update={"raw": words})) is None:
        return window  # they say another time than this range's
    return window.model_copy(update={"raw": f"{window.raw} ({words})"})


def _marked(window: TimeWindow, claim: str) -> TimeWindow:
    if read(window.raw) is not None or FIRST_RECORD in window.raw or LAST_RECORD in window.raw:
        return window
    it = read(claim)
    if it is None or len(_DATE_RE.findall(claim)) != 1 or len(_CLOCK_RE.findall(claim)) > 1:
        return window
    return window.model_copy(update={"raw": f"{window.raw} ({it.words})"})


def next_clock(text: str) -> int | None:
    """Where the first clock time in the text starts, or None."""
    m = _CLOCK_RE.search(text)
    return m.start() if m is not None else None


def copied(raw: str, claim: str) -> str:
    """The range's words as the model copied them: without the words in brackets the filler put
    after them (`marked`, `about_a_day.marked`), where the claim does not hold them as they are."""
    while raw not in claim and (m := re.fullmatch(r"(.*\S)\s+\([^()]*\)", raw, re.DOTALL)):
        raw = m.group(1)
    return raw


def _wider(w: TimeWindow, before: timedelta, after: timedelta) -> TimeWindow:
    return w.model_copy(update={"start_utc": w.start_utc - before, "end_utc": w.end_utc + after})


def _days_later(w: TimeWindow, days: int) -> TimeWindow:
    """The range the same clock times later, where it is read."""
    zone, by = ZoneInfo(w.tz), timedelta(days=days)
    a, b = w.start_utc.astimezone(zone), (w.end_utc + _US).astimezone(zone)
    return w.model_copy(
        update={
            "start_utc": (a + by).astimezone(UTC),
            "end_utc": (b + by).astimezone(UTC) - _US,
        }
    )


def others(window: TimeWindow) -> list[TimeWindow]:
    """The other readings the range's words leave room for, or [] when they leave none."""
    it = read(window.raw)
    if it is None:
        return []
    zone = ZoneInfo(window.tz)
    start, end = window.start_utc.astimezone(zone), window.end_utc.astimezone(zone)
    if it.kind == "after":
        if it.that_day:
            until = datetime.combine(start.date() + _DAY, SMALL_HOURS, tzinfo=zone).astimezone(UTC)
            return [window.model_copy(update={"end_utc": max(window.end_utc, until - _US)})]
        return [_wider(window, timedelta(0), _FAR)]
    if it.kind == "before":
        if it.that_day:
            since = datetime.combine(end.date(), time(0), tzinfo=zone).astimezone(UTC)
            return [window.model_copy(update={"start_utc": min(window.start_utc, since)})]
        return [_wider(window, _FAR, timedelta(0))]
    before = SHORTLY if it.kind == "shortly before" else NEAR
    after = SHORTLY if it.kind == "shortly after" else NEAR
    out = [_wider(window, before, after)]
    if window.end_utc - window.start_utc > SHORTLY:
        return out  # "between 10 p.m. and midnight": its other end says which midnight
    if "midnight" in it.words.lower():
        # the midnight that starts a day the words name, or the one that ends it
        named = {int(d) for d in _DAY_RE.findall(window.raw)}
        middle = (window.start_utc + (window.end_utc - window.start_utc) / 2).astimezone(zone)
        at = (middle + _DAY / 2).date()  # the day the midnight starts
        for k in (-1, 1):
            day = at + k * _DAY
            if not named or named & {day.day, (day - _DAY).day}:
                out.append(_wider(_days_later(window, k), before, after))
    elif it.kind == "night" and start.time() < SMALL_HOURS:
        out.append(_wider(_days_later(window, 1), before, after))
    return out


def reach(window: TimeWindow) -> TimeWindow:
    """The range that holds every reading its words leave room for."""
    every = [window, *others(window)]
    return window.model_copy(
        update={
            "start_utc": min(w.start_utc for w in every),
            "end_utc": max(w.end_utc for w in every),
        }
    )
