"""A claim that dates its act near a day: "on or about March 13, 2026", "from on or about March 10,
2026 to on or about March 21, 2026".

Affidavits write it often, and it means the day or one near it. So (the overseer's rules,
2026-12-25):

1. The day, or the range, stays the one the claim writes. A check that passes on it passes.
2. A check that fails or finds nothing on it stays open: a record a day away is no contradiction.
   Its line says the date is approximate and names the nearest record that would pass, with its day
   (`core/audit/checks/base.py`).
3. The records an expert is shown reach `REACH` on each side (`core/audit/retrieval.py`), so the
   expert can accept one that is a day off.
4. No contact, and "at most", are never read from such a date: a record on the next day would break
   them.

The words are set aside once, before anything else reads the claim (`plain`), and put back in the
words of every time range on that date (`Near.put_back`). `words` reads them there, so the claim
page, the report and a bundle show what was read.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from core.contracts import TimeWindow

REACH = timedelta(days=3)
_DAY = timedelta(days=1)
# the templates whose range may be such a date; an event's too, which no check reads
TEMPLATES = frozenset({"record_time", "caller", "message_count", "event"})

_WEEKDAY = r"(?:mon|tues|wednes|thurs|fri|satur|sun)day"
_WORDS = r"on\s+or\s+(?:about|around)|(?:on\s+)?(?:about|around|approximately)"
_MONTHS = ("jan(?:uary)?", "feb(?:ruary)?", "mar(?:ch)?", "apr(?:il)?", "may", "june?", "july?",
           "aug(?:ust)?", "sept?(?:ember)?", "oct(?:ober)?", "nov(?:ember)?",
           "dec(?:ember)?")  # fmt: skip
_MONTH = rf"(?:{'|'.join(_MONTHS)})\.?"
_DATE = rf"(?:{_MONTH}\s+\d{{1,2}}(?:st|nd|rd|th)?\b|\d{{1,2}}/\d{{1,2}}/\d{{4}}\b)"
_NEAR_RE = re.compile(
    rf"\b(?P<words>{_WORDS})\s+(?P<weekday>{_WEEKDAY},?\s+)?(?P<date>{_DATE})", re.IGNORECASE
)
# A word that already says how the date is used, so nothing takes the place of "on or about":
# "from March 10", "between March 10 and March 21". Never "to about June 2" or "and about June 2"
# on their own: "spoke to X and about June 2" may give a subject.
_FULL = rf"{_DATE}(?:,?\s+\d{{4}}\b)?,?"
_ENDS_RE = re.compile(
    r"\b(?:from|between|since|until|till|through|by|before|after|than)\s*$|"
    rf"{_FULL}\s+(?:to|until|till|through)\s*$|\bbetween\b[^.;]*{_FULL}\s+and\s*$",
    re.IGNORECASE,
)
_TO_RE = re.compile(r"\bto\s*$", re.IGNORECASE)
# What may stand right before "around March 13" or "approximately March 13": the start of a
# clause, or the party, number or act the date goes with. Never "days", "the week", "within".
_BARE_LEAD_RE = re.compile(
    r"(?:^|[.;:,(]|[\"\u201d)]|\d|@[\w.]+|\b(?-i:[A-Z])[\w.'-]*|"
    r"\b(?:calls?|i?messages?|texts?|conversations?|voicemails?|e-?mails?))\s*$",
    re.IGNORECASE,
)
_TIME_NOUN_RE = re.compile(
    r"\b(?:days?|dates?|nights?|evenings?|mornings?|afternoons?|weeks?|weekends?|weekdays?|"
    rf"months?|years?|hours?|minutes?|times?|period|{_WEEKDAY}s?)\s*$",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class Near:
    """One date the claim writes with such words."""

    words: str  # as the claim writes them: "On or about"
    said: str  # what stands in their place while the claim is read: "On", or "" in a range
    date: str  # the date after them, no weekday: "June 2"

    @property
    def _date(self) -> str:
        return (
            rf"(?P<date>(?:{_WEEKDAY},?\s+)?"
            + r"\s+".join(re.escape(x) for x in self.date.split())
            + r"(?!\d))"
        )

    def set_aside(self, text: str) -> str:
        """A model's copy of the claim's words, also one cut from them ("about June 2"), as the
        plain claim writes them."""
        words = rf"\b(?:{_WORDS}|or\s+(?:about|around))\s+"
        put = f"{self.said} " if self.said else ""
        return re.sub(words + self._date, lambda m: put + m["date"], text, flags=re.IGNORECASE)

    def put_back(self, text: str) -> str:
        """A time range's words with this date's own words before it again."""
        if words(text) and re.search(rf"(?:{_WORDS})\s+{self._date}", text, re.IGNORECASE):
            return text
        return re.sub(
            rf"(?:\bon\s+)?(?<![\w/]){self._date}",
            lambda m: f"{self.words} {m['date']}",
            text,
            flags=re.IGNORECASE,
        )

    def on(self, day: datetime) -> bool:
        """Whether this date is that day of a year."""
        month, _, number = self.date.partition(" ")
        if not number:
            m, d, y = self.date.split("/")
            return (int(m), int(d), int(y)) == (day.month, day.day, day.year)
        return day.day == int(re.sub(r"\D", "", number)) and bool(
            re.fullmatch(_MONTHS[day.month - 1] + r"\.?", month, re.IGNORECASE)
        )


def _instead(bare: str, at: int, said: str) -> str | None:
    """What the words at `at` leave when they are set aside, or None when they may say something
    else: "about March 13" dates an act only at the start of a clause or in a range, since "a
    message about March 13" is a message on a subject."""
    before = bare[:at]
    if _ENDS_RE.search(before) or (said.startswith("on or") and _TO_RE.search(before)):
        return ""
    if said.startswith("on "):
        return "on"
    if said == "about":
        return "on" if re.search(r"(?:^|[.;:,(])\s*$", before) else None
    return "on" if _BARE_LEAD_RE.search(before) and not _TIME_NOUN_RE.search(before) else None


def plain(text: str, bare: str) -> tuple[str, tuple[Near, ...]]:
    """The text with those words set aside, and each date that had them. `bare` is the text with
    its quoted words blanked out, same length: words in a quoted message stay as they are."""
    out: list[str] = []
    found: list[Near] = []
    done = 0
    for m in _NEAR_RE.finditer(bare):
        put = _instead(bare, m.start(), " ".join(m["words"].lower().split()))
        if put is None:
            continue
        written = " ".join(text[m.start("words") : m.end("words")].split())
        put = put.capitalize() if written[0].isupper() else put
        rest = m.start("weekday") if m["weekday"] else m.start("date")
        out += [text[done : m.start()], f"{put} " if put else ""]
        done = rest
        found.append(Near(written, put, " ".join(m["date"].split())))
    return "".join([*out, text[done:]]), tuple(dict.fromkeys(found))


def marked(window: TimeWindow, near: Iterable[Near]) -> TimeWindow:
    """The range with "on or about" back in its words, when one of its own dates has them. A range
    whose words leave out the date it starts or ends on gets them after its words."""
    near = tuple(near)
    raw = window.raw
    for n in near:
        raw = n.put_back(raw)
    if near and words(raw) is None:
        zone = ZoneInfo(window.tz)
        first = window.start_utc.astimezone(zone)
        last = window.end_utc.astimezone(zone) - timedelta(microseconds=1)
        for n in near:
            if n.on(first) or n.on(last):
                raw = f"{raw} ({n.words} {n.date})"
                break
    return window.model_copy(update={"raw": raw}) if raw != window.raw else window


def words(raw: str) -> str | None:
    """The words that make the range's date approximate ("on or about"), or None."""
    m = _NEAR_RE.search(raw)
    return " ".join(m.group("words").lower().split()) if m else None


def days_near(window: TimeWindow) -> list[TimeWindow]:
    """Each day within `REACH` of the range, the nearest first and the day before ahead of the day
    after, by the clock of the zone it is read in. A range of hours is moved whole."""
    zone = ZoneInfo(window.tz)
    start, end = window.start_utc.astimezone(zone), window.end_utc.astimezone(zone)
    size = min(end - start, _DAY)
    out = []
    for k in range(1, REACH.days + 1):
        for a in (start - k * _DAY, end - size + k * _DAY):
            b = {"start_utc": a.astimezone(UTC), "end_utc": (a + size).astimezone(UTC)}
            out.append(window.model_copy(update=b))
    return out


def reach(window: TimeWindow) -> TimeWindow:
    """The range with `REACH` added on each side."""
    return window.model_copy(
        update={"start_utc": window.start_utc - REACH, "end_utc": window.end_utc + REACH}
    )


def days_off(window: TimeWindow, at: datetime) -> str | None:
    """How far the record's day is from the day or range the claim writes, where it is read: "1 day
    after the day the claim writes"; None when it is on a day of it."""
    zone = ZoneInfo(window.tz)
    first = window.start_utc.astimezone(zone).date()
    last = (window.end_utc - timedelta(seconds=1)).astimezone(zone).date()
    day = at.astimezone(zone).date()
    if first <= day <= last:
        return None
    off = (first - day).days if day < first else (day - last).days
    side, end = ("before", "first") if day < first else ("after", "last")
    which = "day" if first == last else f"{end} day"
    return f"{off} day{'' if off == 1 else 's'} {side} the {which} the claim writes"


def record_note(window: TimeWindow | None, at: datetime | None) -> str | None:
    """What the claim page and the report say beside a record from another day than an approximate
    date writes, or None."""
    said = words(window.raw) if window is not None else None
    if window is None or at is None or said is None or (off := days_off(window, at)) is None:
        return None
    day = at.astimezone(ZoneInfo(window.tz))
    return (
        f"This record is from {day:%B} {day.day}, {day.year}, {off}. "
        f"The claim's date is approximate ({said})."
    )
