"""The answer the claim search gives for one claim, and the checks code runs on it.

The model copies the claim into parts and says what the records it found show about each part
(core/audit/record_search.py runs its searches). Nothing it says is taken on trust: every word of
the claim must stand in a part, every quote in its record, every search is run again, and every
clock time, day, number, length and quoted word of a part called "shown" is compared with the
records it rests on. A check only refuses. It never repairs an answer, and an answer is never a
verdict: the examiner reads the records and decides.
"""

from __future__ import annotations

import re
import sqlite3
import unicodedata
from collections.abc import Iterable
from datetime import date, datetime, timedelta
from typing import Any, Literal
from zoneinfo import ZoneInfo, available_timezones

from pydantic import BaseModel, ConfigDict, Field

from core.audit.invariants import FORBIDDEN_WORDS
from core.audit.record_search import Found, RecordSearch, SearchError
from core.enrich.records import get_record

VERSION = "0.5.0"


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class CitedRecord(_Strict):
    id: str
    quote: str = ""  # copied from a message's text; empty for a call, a contact or a blank message


class SearchUsed(_Strict):
    search: str
    filters: dict[str, str] = Field(default_factory=dict)
    found: int  # how many it said it found


class ToConfirm(_Strict):
    """The one thing outside the records an examiner would have to confirm."""

    account: str | None = None
    person: str | None = None
    phone: str | None = None
    zone: str | None = None
    because: str


class Part(_Strict):
    words: str
    finding: Literal["shown", "differs", "confirm", "open"]
    records: list[CitedRecord] = Field(default_factory=list)
    searches: list[SearchUsed] = Field(default_factory=list)
    confirm: ToConfirm | None = None
    why: str


class ClaimAnswer(_Strict):
    parts: list[Part] = Field(min_length=1)


_MONTHS = "january february march april may june july august september october november december"
_MONTH = {m[:3]: n for n, m in enumerate(_MONTHS.split(), 1)}
_DAY = re.compile(
    r"\b(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.? (\d{1,2})(?:st|nd|rd|th)?\b"
    r"(?:,? (\d{4})\b)?|\b(\d{1,2})/(\d{1,2})/(\d{2,4})\b|\b(\d{4})-(\d\d)-(\d\d)\b",
    re.I,
)
_CLOCK = re.compile(
    r"\b(\d{1,2})(?::(\d\d))?(?::\d\d)? ?([ap])\.? ?m\b\.?|\b(\d{1,2}):(\d\d)\b", re.I
)
_PHONE = re.compile(r"(?<![\d:.])\+?\(?\d[\d() .-]{5,}\d(?![\d:])")
_QUOTED = re.compile(r"[\"“]([^\"“”]+)[\"”]")
_ONES = (
    "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen"
    " sixteen seventeen eighteen nineteen"
).split()
_TENS = {
    t: 10 * n
    for n, t in enumerate("twenty thirty forty fifty sixty seventy eighty ninety".split(), 2)
}
_NUMBER = (
    r"(?:\d{1,3}(?:,\d{3})+|\d+|(?:"
    + "|".join((*_TENS, *_ONES[1:]))
    + r")(?:[- ](?:"
    + "|".join(_ONES[1:10])
    + "))?)"
)
_LENGTH = re.compile(
    rf"(?<!\bwithin )\b(?:({_NUMBER}|an?)[ -]minutes?(?:,? (?:and )?({_NUMBER})[ -]seconds?)?"
    rf"|({_NUMBER})[ -]seconds?)\b"
    r"(?! (?:later|after|before|earlier|apart|of|past|to|from))",
    re.I,
)
_COUNTED = re.compile(
    # not the number in "Item 3", and no second number between a count and what it counts
    r"(?<!\bitem )(?<!\bexhibit )(?<!\bphone )(?<!\bdevice )(?<!\breport )(?<!\bline )(?<!\bcase )"
    rf"(?<![\w,-])({_NUMBER})\s+(?:(?!\d)[\w-]+\s+){{0,3}}?"
    r"(?:messages?|texts?|calls?|entries|voicemails?|pictures?"
    r"|images?|links?|attempts?|times)\b",
    re.I,
)
_LOG_SAYS = re.compile(
    r"\b(?:logs?|logged|records? (?:shows?|holds?|contains?|lists?)|recorded|holds?|contains?"
    r"|stores?|lists?|history|extraction|entries)\b",
    re.I,
)
_WHO_IS = re.compile(
    r"^\W*(?:and |who )?(?:is|was|were|are)(?: also| actually| in fact)?(?: used by| operated by"
    r"| run by| held by| the account of)? [A-Z]|^.{0,60}\b(?:operates?|operated|controls?"
    r"|controlled|belongs? to|belonged to|is the user of|was the user of)\b",
)
_EACH_OTHER = re.compile(r"\b(?:each other|one another|between (?:them|the two))\b", re.I)
_HAPPENED = re.compile(r"\b(?:did not|didn't|never) (?:happen|occur|take place)", re.I)
# "before March 7", "after 10:00 a.m.": a bound, not the time of a record.
_BOUND = re.compile(
    r"\b(?:before|after|until|till|since|by|prior to|following|through)(?: the)? $", re.I
)
# What only a reader can say of a message, never one record itself. The first kind a chat can say
# outright, when one side asks and the other answers; the second and third no record holds. That a
# reply agreed to something is a reading of it (ruled on the signed key of the public phones).
_MEANT = r"means?|meant|meaning"
_MOOD = (
    r"slang|refer(?:s|red|ring)? to|refer(?:ence|ring)|impl(?:y|ies|ied|ying)"
    r"|suggest(?:s|ed|ing)?|intend(?:s|ed|ing)?|hint(?:s|ed|ing)?|agree[sd]?|agreeing"
    r"|teas(?:es?|ed|ing)|jok(?:es?|ed|ing)|threaten(?:s|ed|ing)?|warn(?:s|ed|ing)?"
)
_WHOSE = (
    r"belong(?:s|ed|ing)? to(?! (?:one|the same|a single) (?:account|number|contact|user id)\b)"
    r"|operate[sd]?|control(?:s|led)?|used by|on behalf of|at the direction of"
)
_READING = re.compile(rf"\b(?:{_MEANT}|{_MOOD}|{_WHOSE})\b", re.I)
_SAID_OUT = re.compile(rf"\b(?:{_MEANT})\b", re.I)
_OWNS = re.compile(_WHOSE, re.I)
_TALKED = re.compile(r"\b(?:spoke|spoken|speak(?:s|ing)?|talk(?:s|ed|ing))\b", re.I)
_NONE = re.compile(r"\b(?:no|not|never|none|nothing|neither|without)\b|n['’]t\b", re.I)
# "13 texts, the last on March 7": a day that ends the count, not the day it covers.
_END_OF = re.compile(r"\b(?:last|latest|first|earliest|most recent)\b", re.I)
_LOOSE = re.compile(
    r"\b(?:more than|at least|over|fewer than|less than|under|up to|about|around|approximately"
    r"|roughly|nearly|almost|some|no more than|exceed(?:s|ed|ing)?)(?: \w+)? $",
    re.I,
)
_DID = re.compile(
    r"(?<!was )(?<!were )(?<!been )\b(?:called|phoned|texted|messaged|wrote|sent|told|asked)\b"
)
_STOPPED = re.compile(r"\b(?:stopped|ceased|only)\b", re.I)
_MONTH_ONLY = re.compile(
    r"\b(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?,? (\d{4})\b", re.I
)
_BETWEEN = re.compile(r"^,? (?:and|to|through|thru|until|till|–|-) (?:the )?$|^ ?[–-] ?$", re.I)
_WEEKDAYS = "monday tuesday wednesday thursday friday saturday sunday".split()
_DAY_WORD = re.compile(
    r"\b(?:(mon|tues?|wed(?:nes)?|thu(?:rs?)?|fri|sat(?:ur)?|sun)(?:day)?"
    r"|(tomorrow|tmrw|tmr|tomo)|(today|tonight|2nite))\b",
    re.I,
)
_CLOCK_WORD = re.compile(
    r"(?<![\d:.$])(\d{1,2})(?::(\d\d))? ?(?:([ap])\.?m?\b)?(?![\d:]|\.\d)", re.I
)
# A zone the claim itself names for its times.
_NAMED_ZONE = (
    (re.compile(r"\b(?:EST|EDT|ET|Eastern)\b"), "America/New_York"),
    (re.compile(r"\b(?:CST|CDT|CT|Central)\b(?! Park)"), "America/Chicago"),
    (re.compile(r"\b(?:MST|MDT|MT|Mountain)\b"), "America/Denver"),
    (re.compile(r"\b(?:PST|PDT|PT|Pacific)\b"), "America/Los_Angeles"),
)
_EASTERN_TO_PACIFIC = ("America/New_York", "America/Los_Angeles")


def _plain(s: str) -> str:
    s = unicodedata.normalize("NFKC", s).replace("’", "'").replace("‘", "'")
    s = s.replace("“", '"').replace("”", '"')
    return " ".join(s.casefold().split())


def _words(s: str) -> str:
    """The words alone: marks, spaces and line breaks between them do not count."""
    s = re.sub(r"\\[nrt]", " ", _plain(s)).replace("'", "")
    return " ".join(re.findall(r"[^\W_]+", s)) or _plain(s)


def _unescaped(s: str) -> str:
    """The text with a link's %20 and the like read as the characters they stand for."""
    return re.sub(
        r"(?:%[0-9A-Fa-f]{2})+",
        lambda m: bytes.fromhex(m[0].replace("%", "")).decode("utf-8", "replace"),
        s,
    )


def _number(word: str) -> int:
    w = word.casefold()
    if w in ("a", "an"):
        return 1
    if w[0].isdigit():
        return int(w.replace(",", ""))
    return sum(_TENS.get(x) or _ONES.index(x) for x in re.split(r"[- ]", w) if x)


def _blank(s: str) -> str:
    """The text with its quotes blanked, every other character in its place."""
    return _QUOTED.sub(lambda m: " " * len(m[0]), s)


_Date = tuple[int, int, int]  # year (0: not said), month, day
_DayRange = tuple[int, int, _Date, _Date]  # where it stands in the claim, its first and last day


def _date(m: re.Match[str], year: int | None) -> _Date | None:
    if m[1]:
        return int(m[3]) if m[3] else year or 0, _MONTH[m[1].lower()], int(m[2])
    if m[4]:
        y = int(m[6])
        return y + 2000 if y < 100 else y, int(m[4]), int(m[5])
    return int(m[7]), int(m[8]), int(m[9])


def _year_near(days: list[re.Match[str]], d: re.Match[str]) -> int | None:
    """The year the nearest day that names one gives: "March 1 and March 7, 2026"."""
    said = [x for x in days if x[3] or x[6] or x[7]]
    if not said:
        return None
    near = _date(min(said, key=lambda x: abs(x.start() - d.start())), None)
    return near[0] if near else None


def _day_ranges(text: str) -> list[_DayRange]:
    """The periods a text names by their first and last day: "between March 1 and March 7, 2026",
    "from March 10 through 14, 2025"."""
    out: list[_DayRange] = []
    days = list(_DAY.finditer(text))
    for n, d in enumerate(days):
        first = _date(d, _year_near(days, d))
        if first is None:
            continue
        opens = re.search(r"\bbetween (?:[a-z]+, )?$", text[: d.start()], re.I)
        after = re.compile(
            r",? (and|to|through|thru|until|till|–|-) (\d{1,2})(?:st|nd|rd|th)?(?:, (\d{4}))?\b"
            r"(?![:\d]| ?[ap]\.?m)",
            re.I,
        ).match(text, d.end())
        if after and d[1] and (opens or after[1].lower() != "and"):
            year = int(after[3]) if after[3] else first[0]
            last = (year, first[1], int(after[2]))
            out.append((d.start(), after.end(), (year, *first[1:]), last))
            continue
        if n + 1 == len(days):
            continue
        e = days[n + 1]
        joint = re.sub(
            r"(?:mon|tues|wednes|thurs|fri|satur|sun)day,? ",
            "",
            text[d.end() : e.start()],
            flags=re.I,
        )
        last_ = _date(e, _year_near(days, e))
        if last_ and _BETWEEN.match(joint) and (opens or " and " not in joint):
            out.append((d.start(), e.end(), first, last_))
    return out


def _minutes(m: re.Match[str]) -> set[int]:
    """The minutes of the day a clock time may be; a bare 7:05 may be either half of the day."""
    hour, minute = int(m[1] or m[4]), int(m[2] or m[5] or 0)
    if m[3]:
        hour = hour % 12 + (12 if m[3].lower() == "p" else 0)
    if hour > 23 or minute > 59:
        return set()
    both = not m[3] and hour < 12
    return {hour * 60 + minute} | ({(hour + 12) * 60 + minute} if both else set())


def _clock_ranges(text: str) -> list[tuple[int, int, int, int]]:
    """The periods of the day a text names: where each stands, its first and last minute."""
    out = []
    times = list(_CLOCK.finditer(text))
    for a, b in zip(times, times[1:], strict=False):
        opens = re.search(
            r"\b(?:between|from)(?: (?:about|approximately|around))? $", text[: a.start()], re.I
        )
        if opens and _BETWEEN.match(text[a.end() : b.start()]) and _minutes(a) and _minutes(b):
            out.append((a.start(), b.end(), min(_minutes(a)), min(_minutes(b))))
    return out


def _inside(x: Any, lo: Any, hi: Any) -> bool:
    """Whether x lies from lo to hi, on a round that may pass midnight or the new year."""
    return bool(lo <= x <= hi if lo <= hi else x >= lo or x <= hi)


def _minute_of(t: datetime) -> float:
    return t.hour * 60 + t.minute + t.second / 60


def _real_day(y: int, m: int, d: int) -> date | None:
    try:
        return date(y, m, d)
    except ValueError:
        return None


def uncovered(claim: str, parts: Iterable[str]) -> list[str]:
    """The words of the claim that stand in no part, each part taking its own place once."""
    left = claim
    for words in sorted(parts, key=len, reverse=True):
        at = left.find(words)
        if at >= 0:
            left = left[:at] + "\n" * len(words) + left[at + len(words) :]
    return re.findall(r"[\w$€£%@#+]+(?:[.'’:-]\w+)*", left)


class AnswerCheck:
    """The checks on answers over one open case."""

    def __init__(self, conn: sqlite3.Connection, search: RecordSearch | None = None) -> None:
        self.conn = conn
        self.search = search or RecordSearch(conn)

    def problems(self, claim: str, answer: ClaimAnswer) -> list[str]:
        """Why an answer is refused; empty when every check passed."""
        out: list[str] = []
        for p in answer.parts:
            if not p.words.strip() or p.words not in claim:
                out.append(f"these words are not in the claim as written: {p.words!r}")
        out += self._two_wrong(claim, answer)
        missing = uncovered(claim, [p.words for p in answer.parts])
        if missing:
            out.append(f"claim words in no part: {' '.join(missing)}")
        for p in answer.parts:
            out += [f"part {p.words[:60]!r}: {x}" for x in self._part(claim, p)]
        return out

    def _two_wrong(self, claim: str, answer: ClaimAnswer) -> list[str]:
        """A message whose words are not those the claim quotes, and which differs in another
        detail too, is not plainly the one meant when the claim gives no time of day."""
        wrong = [p for p in answer.parts if p.finding == "differs"]
        if len(wrong) < 2 or _CLOCK.search(_blank(claim)):
            return []
        for p in wrong:
            # run together, since an app may glue a quoted line to the name before it
            held = "".join(_words(self.search.line(c.id)).replace(" ", "") for c in p.records)
            quotes = [_words(q).replace(" ", "") for q in _QUOTED.findall(claim)]
            rows = [r for c in p.records if (r := self.search.row(c.id)) and r.text.strip()]
            if quotes and rows and not any(q in held for q in quotes):
                return [
                    "the message it cites has other words than the claim quotes and differs in"
                    " another detail too, and the claim gives no time of day, so it may not be the"
                    " message the claim means: those parts are open"
                ]
        return []

    def _part(self, claim: str, p: Part) -> list[str]:
        out: list[str] = []
        said = _QUOTED.sub(" ", " ".join((p.why, p.confirm.because if p.confirm else "")))
        if FORBIDDEN_WORDS.search(said) or _HAPPENED.search(said):
            out.append("the reason uses a word Mabillon never uses of its own")
        if (p.finding == "confirm") != (p.confirm is not None):
            out.append("'confirm' is filled in exactly when the finding is confirm")
        for r in p.records:
            rec = get_record(self.conn, r.id)
            if rec is None:
                out.append(f"no record {r.id!r}")
                continue
            is_message = r.id.startswith("msg:")
            if r.quote and " ".join(r.quote.split()) not in " ".join(rec.text.split()):
                out.append(f"the quote is not in {r.id}: {r.quote!r}")
            if is_message and rec.text.strip() and not r.quote.strip() and p.finding != "open":
                out.append(f"{r.id} is cited with no quote")
        again: list[Found] = []
        for s in p.searches:
            try:
                f = self.search.run(s.search, s.filters)
            except (SearchError, TypeError, ValueError) as e:
                out.append(f"a search it rests on cannot be run: {e}")
                continue
            again.append(f)
            if f.total != s.found:
                out.append(f"a search it rests on finds {f.total}, not {s.found}")
        if out or p.finding == "open":
            return out
        if not p.records and not p.searches:
            return ["it rests on no record and no search"]
        if m := self._read_into(p):
            return [m]
        if p.finding == "differs":
            return self._differs(claim, p, again)
        ids = {r.id for r in p.records} | {i for f in again for i in f.ids}
        if p.finding == "shown":
            for f in again:
                if f.total == 0 and f.absence_gaps:
                    out.append(
                        "an empty search cannot carry it, so it is open: "
                        + "; ".join(f.absence_gaps)
                    )
            out += self._none_period(claim, p, again) + self._writer(p)
            if out or not ids:
                return out
        out += self._confirm(claim, p)
        return out or self._details(claim, p, ids)

    def _read_into(self, p: Part) -> str:
        """Why a part that says what somebody meant, or whose an account is, stays open: no record
        holds that. A meaning the chat itself says is another thing: then the part cites at least
        two messages, from both sides of it."""
        said = [m for m in _READING.finditer(_blank(p.words))]
        if p.finding == "confirm":  # whose an account is may wait to be confirmed, a meaning not
            said = [m for m in said if not _OWNS.fullmatch(m[0])]
        if not said:
            if p.finding == "shown" and (m := _TALKED.search(_blank(p.words))):
                on = [r for c in p.records if (r := self.search.row(c.id))]
                if on and not any(r.group for r in on):
                    return (
                        f"{m[0]!r} says that people talked. A call log shows a connected call and"
                        " its length, not who was on it or whether anyone spoke: that part is open"
                    )
            return ""
        if p.finding == "shown" and all(_SAID_OUT.fullmatch(m[0]) for m in said):
            rows = [r for c in p.records if (r := self.search.row(c.id)) and r.group]
            if len({r.id for r in rows}) > 1 and len({r.direction for r in rows}) > 1:
                return ""
            return (
                f"{said[0][0]!r} says what a person meant. That is shown only when the chat says it"
                " outright, with the message that asks or explains and the other side's message"
                " both cited; otherwise that part is open"
            )
        return (
            f"{said[0][0]!r} says what a person meant or whose an account is, which no record"
            " holds: that part is open"
        )

    def _differs(self, claim: str, p: Part, again: list[Found]) -> list[str]:
        if not p.records:
            return ["it says the records differ and cites none of them"]
        ids = [r.id for r in p.records]
        chosen = all(self.search.curated(i) for i in ids)
        if chosen and all(i.startswith("contact:") for i in ids):
            return [
                "a contact saved another way does not rule out the claimed entry in a report whose"
                " maker chose what it holds, so it is open"
            ]
        timed = _CLOCK.search(_blank(claim))
        if (
            chosen
            and all(i.startswith("call:") or i.startswith("contact:") for i in ids)
            and not timed
            and not _COUNTED.search(_blank(p.words))
            and not _NONE.search(_blank(p.words))
            and not _STOPPED.search(_blank(p.words))
        ):
            return [
                "the claim gives this call no time of day, and in a report whose maker chose what"
                " it holds the claimed call may be another one, so its details are open"
            ]
        if said := self._read_as_utc(claim, p):
            return [said]
        quoted = [_words(q) for q in _QUOTED.findall(p.words) or _QUOTED.findall(claim)]
        if chosen and quoted and not _CLOCK.search(_blank(claim)):
            texts = [_words(r.text) for i in ids if (r := self.search.row(i)) and r.group]
            if any(f" {q} " in f" {t} " and q != t for q in quoted for t in texts):
                return [
                    "the words the claim quotes are only part of the message it cites, the claim"
                    " gives no time of day, and in a report whose maker chose what it holds the"
                    " quoted message may be another one, so it is open"
                ]
        if _EACH_OTHER.search(_blank(p.words)):
            rows = [r for i in ids if (r := self.search.row(i))]
            if rows and all(self.search.untied(r) for r in rows):
                return [
                    f"no expert tied one side of {rows[0].id} to anyone, so it may be the very"
                    " phone or person the claim means, and it is open"
                ]
        m = _COUNTED.search(_QUOTED.sub(" ", p.words))
        if m and any(f.total < _number(m[1]) and f.unnamed for f in again):
            return [
                f"{max(f.unnamed for f in again)} other records of the same phone, app and days do"
                " not name the other side, so a count below the one claimed is open"
            ]
        if m and again and not _LOG_SAYS.search(_QUOTED.sub(" ", claim)):
            most = max(f.total for f in again)
            if most < _number(m[1]):
                return [
                    f"the files hold {most}, fewer than the {m[1]} claimed; a missing one may not"
                    " be in these files, so it is open"
                ]
        if m and any(f.least <= _number(m[1]) <= f.total and f.least < f.total for f in again):
            return [
                f"the search finds {m[1]} with, and fewer without, what may be second entries or an"
                " app's notes of calls: it is shown if the claim can count them, else open"
            ]
        if (
            m
            and re.search(r"\bmissed\b", _blank(p.words), re.I)
            and any(self.search.lumps_missed(i) for f in again for i in f.ids)
        ):
            return [
                "this report has more than one word for a call nobody took, and the import reads"
                " them all as missed, so a count of missed calls is open"
            ]
        return []

    def _read_as_utc(self, claim: str, p: Part) -> str:
        """Why a detail other than the time stays open: the claimed clock time, read as UTC, is
        that of another record between the same two sides, so the claim may mean that one."""
        plain = _blank(claim)
        here = _blank(p.words)
        if _CLOCK.search(here) or _DAY.search(here) or re.search(r"\b(?:UTC|GMT)\b", plain):
            return ""
        wanted = {w for m in _CLOCK.finditer(plain) for w in _minutes(m)}
        for c in p.records:
            r = self.search.row(c.id)
            if (
                r is None
                or r.ts is None
                or r.group
                or not wanted
                or not self.search.zone(r.device_id)
            ):
                continue
            for o in self.search.between_same(r):
                if o.ts is None or o.id == r.id or o.direction == r.direction:
                    continue
                if abs(o.ts - r.ts) > timedelta(hours=26):
                    continue
                t = r.ts.astimezone(self.search.zone(r.device_id))
                own = min(abs(_minute_of(t) - w) for w in wanted)
                if min(abs(_minute_of(o.ts) - w) for w in wanted) <= min(3, own):
                    return (
                        f"read as UTC, the claimed time is that of {o.id}, a call between the same"
                        " two sides the other way, so which one the claim means is not settled and"
                        " this part is open"
                    )
        return ""

    def _none_period(self, claim: str, p: Part, again: list[Found]) -> list[str]:
        """A "none" is carried only over a period the claim itself names from end to end: files
        cannot show what came before their first record or after their last one."""
        if not _NONE.search(_blank(p.words)):
            return []
        plain = _blank(claim)
        days = list(_DAY.finditer(plain))
        named = [x for d in days if (x := _date(d, _year_near(days, d)))]
        named += [y for _, _, a, b in _day_ranges(plain) for y in (a, b)]
        ends = {d.toordinal() for y, m, n in named if y and (d := _real_day(y, m, n))}
        for m in _MONTH_ONLY.finditer(plain):
            first = date(int(m[2]), _MONTH[m[1].lower()], 1)
            ends |= {first.toordinal(), (first + timedelta(days=31)).replace(day=1).toordinal() - 1}
        for s, f in zip(p.searches, again, strict=False):
            if f.total:
                continue
            for k in ("after", "before"):
                try:
                    d = date.fromisoformat(s.filters.get(k, "").strip()[:10]).toordinal()
                except ValueError:
                    d = -1  # no such end was searched
                if not any(abs(d - e) <= 1 for e in ends):
                    return [
                        "the claim names no period with both a start and an end that the empty"
                        " search covers, and these files cannot show what lies outside them, so"
                        " it is open"
                    ]
        return []

    def _writer(self, p: Part) -> list[str]:
        """Who wrote or called is not shown by a record sent while somebody else was using the
        phone or the account."""
        said = _plain(_blank(p.words))
        for c in p.records:
            r = self.search.row(c.id)
            w = self.search.another_writer(c.id) if r else ""
            if not w or r is None:
                continue
            for name in self.search.names_of(r.sides[0]):
                # "orlov.detailing" is an account, not Orlov
                if re.search(rf"(?<![\w.@]){re.escape(_plain(name))}(?!\w|\.\w)", said):
                    return [
                        f"{w} says that somebody else was using the phone or the account that sent"
                        f" {c.id}, so that it was {name} is its own part, and open"
                    ]
        return []

    def _confirm(self, claim: str, p: Part) -> list[str]:
        c = p.confirm
        if c is None:
            return []
        if bool(c.account and c.person) == bool(c.phone and c.zone):
            return ["'confirm' names either an account and a person or a phone and a zone"]
        if c.account:
            held = " ".join(
                [
                    *(self.search.line(r.id) for r in p.records),
                    *(
                        self.search.run(s.search, s.filters).text
                        for s in p.searches
                        if s.search in ("members", "contacts")
                    ),
                ]
            )
            numbers = {re.sub(r"\D", "", n)[-10:] for n in _PHONE.findall(held)}
            asked = {re.sub(r"\D", "", n)[-10:] for n in _PHONE.findall(c.account)}
            named = f" {_words(c.account)} " in f" {_words(held)} "
            if not named and not (asked and asked <= numbers):
                return [f"the account to confirm, {c.account!r}, is not in the records it cites"]
            if _words(c.person or "") not in _words(claim):
                return [f"the person to confirm, {c.person!r}, is not one the claim names"]
            if _WHO_IS.search(p.words):
                return ["who the account belongs to is what this part itself claims, so it is open"]
            return []
        if c.zone not in available_timezones():
            return [f"{c.zone!r} is not a time zone name such as America/New_York"]
        if c.zone in ("UTC", "GMT", "Etc/UTC", "Etc/GMT") and not re.search(
            r"\b(UTC|GMT)\b", claim
        ):
            return ["the claim does not say its time is in UTC, so fitting only UTC is not a match"]
        return []

    # ------------------------------------------------------------------ details of a shown part

    def _details(self, claim: str, p: Part, ids: set[str]) -> list[str]:
        """Clock times, days, numbers, lengths and quoted words of a part, each against the
        records it rests on."""
        out: list[str] = []
        if p.finding == "shown":
            out += self._wider(claim, p, ids) + self._counted(p) + self._who_to_whom(p)
        # only quoted words and phone numbers are looked for in the lines themselves
        reads = _QUOTED.search(p.words) or _PHONE.search(_QUOTED.sub(" ", p.words))
        lines = {i: self.search.line(i) for i in ids} if reads else {}
        seen = _plain(" ".join(lines.values()))
        held = (
            f" {_words(' '.join(lines.values()))} {_words(_unescaped(' '.join(lines.values())))} "
        )
        digits = " ".join(re.sub(r"\D", "", x) for x in re.split(r"[|:;,]", seen))
        for q in _QUOTED.findall(p.words):
            word = _words(q)
            if not re.search(r"[^\W_]", word):  # marks alone, such as "?"
                if word not in seen:
                    out.append(f"the quoted words {q!r} are not in the records it cites")
                continue
            word = re.sub(r"^the (?=.)", "", word)  # "the coils": a message says "coils"
            label = " " not in word and word.isalpha() and f" {word}" in held  # "like": "Liked"
            if f" {word} " not in held and not label:
                out.append(f"the quoted words {q!r} are not in the records it cites")
        plain = _QUOTED.sub(" ", p.words)
        for n in _PHONE.findall(plain):
            d = re.sub(r"\D", "", n)
            if 7 <= len(d) <= 11 and d[-10:] not in digits and not _DAY.search(n):
                out.append(f"the number {n.strip()} is not in the records it cites")
        zone = ZoneInfo(p.confirm.zone) if p.confirm and p.confirm.zone else None
        asked = " ".join(v for s in p.searches for v in s.filters.values())
        moments = self._moments(ids, zone, claim)
        if moments:
            at = max(0, claim.find(p.words))
            blank = _blank(claim)
            days, clocks = _day_ranges(blank), _clock_ranges(blank)
            inside = blank[at : at + len(p.words)] if p.words in claim else _blank(p.words)
            told = self._told(p)
            out += self._days(inside, moments, asked, at, days, told[0])
            out += self._clocks(claim, inside, moments, asked, at, clocks, told[1])
        out += self._lengths(plain, ids)
        return out

    def _counted(self, p: Part) -> list[str]:
        """A count is one its searches found, one its cited records make up, or one a search
        prints."""
        plain = _PHONE.sub(" ", _QUOTED.sub(" ", p.words))
        m = _COUNTED.search(plain)
        if not m or not p.searches or _LOOSE.search(plain[: m.start()]):
            return []
        n = _number(m[1])
        found = [self.search.run(s.search, s.filters) for s in p.searches]
        if (
            n <= len({c.id for c in p.records})
            or any(f.least <= n <= f.total for f in found)
            or sum(f.least for f in found) <= n <= sum(f.total for f in found)
            or any(
                re.search(rf"(?<![\d:.-]){n} (?:\S+ )?(?:messages|calls)\b", f.text) for f in found
            )
        ):
            return []
        return [f"the claim counts {m[1]}, and the searches it rests on find {found[0].total}"]

    def _who_to_whom(self, p: Part) -> list[str]:
        """ "NOOR called QUILL" is not shown by a record that went from Quill to Noor."""
        plain = _plain(_blank(p.words))
        m = _DID.search(plain)
        if not m or not p.records:
            return []
        before, after = plain[: m.start()], plain[m.end() :]

        def named(aid: str | None, text: str) -> bool:
            return any(
                re.search(rf"(?<![\w.@]){re.escape(_plain(n))}(?!\w|\.\w)", text)
                for n in self.search.names_of(aid)
            )

        for c in p.records:
            r = self.search.row(c.id)
            if r is None:
                return []
            first, others = r.sides
            turned = any(named(x, before) and not named(x, after) for x in others)
            if not (turned and named(first, after) and not named(first, before)):
                return []
        return [f"every record it cites went the other way: {p.records[0].id}"]

    def _wider(self, claim: str, p: Part, ids: set[str]) -> list[str]:
        """A count rests on records of the days the claim names, and no others."""
        m = _COUNTED.search(_PHONE.sub(" ", _QUOTED.sub(" ", p.words)))
        plain = _QUOTED.sub(" ", claim)
        if not m or not p.searches or _number(m[1]) < 2 or _END_OF.search(plain):
            return []
        days = list(_DAY.finditer(plain))
        if not days or any(_BOUND.search(plain[: d.start()]) for d in days):
            ranges = [r for r in _day_ranges(plain) if r[2] and r[3]]
            if not ranges or len(days) > 2:
                return []
        named = [x for d in days if (x := _date(d, _year_near(days, d)))]
        named += [y for _, _, a, b in _day_ranges(plain) for y in (a, b) if y]
        if not named or not all(x[0] for x in named):  # a day with no year bounds nothing here
            return []
        found = {i for s in p.searches for i in self.search.run(s.search, s.filters).ids}
        for i in sorted(found):
            r = self.search.row(i)
            if r is None or r.ts is None:
                continue
            z = self.search.zone(r.device_id)
            if z is None:
                return []
            t = r.ts.astimezone(z)
            if not min(named) <= (t.year, t.month, t.day) <= max(named):
                return [f"the search it counts goes outside the days the claim names ({i})"]
        return []

    def _moments(
        self, ids: Iterable[str], zone: ZoneInfo | None, claim: str
    ) -> list[tuple[datetime, bool]]:
        """The local start (and a call's end) of each record, and whether its zone is known."""
        out = []
        utc = bool(re.search(r"\b(UTC|GMT)\b", claim))
        plain = _QUOTED.sub(" ", claim)
        named = next((ZoneInfo(z) for rx, z in _NAMED_ZONE if rx.search(plain)), None)
        for i in ids:
            r = self.search.row(i)
            if r is None or r.ts is None:
                continue
            z = zone or self.search.zone(r.device_id) or named
            for t in {r.ts, r.ts + timedelta(seconds=r.duration_s or 0)}:
                if utc:  # the claim names UTC, so its times may be in it
                    out.append((t, True))
                if z:
                    out.append((t.astimezone(z), True))
                else:
                    out += [(t.astimezone(ZoneInfo(x)), False) for x in _EASTERN_TO_PACIFIC]
        return out

    def _told(self, p: Part) -> tuple[set[tuple[int, int, int]], set[int]]:
        """The days and the minutes of the day that the words of the messages a part cites name
        themselves: "sunday 9pm" in a message of Friday, March 20 is March 22 and 21:00."""
        days: set[tuple[int, int, int]] = set()
        minutes: set[int] = set()
        for c in p.records:
            r = self.search.row(c.id)
            if r is None or not r.group:
                continue
            for m in _CLOCK_WORD.finditer(r.text):
                hour, minute = int(m[1]), int(m[2] or 0)
                if hour > 23 or minute > 59:
                    continue
                halves = {hour % 12, hour % 12 + 12} if hour < 13 else {hour}
                if m[3]:
                    halves = {hour % 12 + (12 if m[3].lower() == "p" else 0)}
                minutes |= {h * 60 + minute for h in halves}
            zone = self.search.zone(r.device_id)
            if r.ts is None or zone is None:
                continue
            sent = r.ts.astimezone(zone).date()
            for m in _DAY_WORD.finditer(r.text):
                if m[1]:
                    want = next(n for n, w in enumerate(_WEEKDAYS) if w[:3] == m[1][:3].lower())
                    ahead = (want - sent.weekday()) % 7
                    steps = (ahead, ahead + 7) if ahead == 0 else (ahead,)
                else:
                    steps = (1,) if m[2] else (0,)
                for n in steps:
                    d = sent + timedelta(days=n)
                    days.add((d.year, d.month, d.day))
        return days, minutes

    @staticmethod
    def _days(
        words: str,
        moments: list[tuple[datetime, bool]],
        asked: str,
        at: int,
        ranges: list[_DayRange],
        told: set[tuple[int, int, int]],
    ) -> list[str]:
        out = []
        for m in _DAY.finditer(words):
            named = _date(m, None)
            if named is None:
                continue
            year, month, day = named
            if _BOUND.search(words[: m.start()]) or f"-{month:02}-{day:02}" in asked:
                continue
            span = next((r for r in ranges if r[0] <= at + m.start() < r[1]), None)
            if span:  # either end of a period: a record inside it is enough
                lo, hi = span[2][1:], span[3][1:]
                if any(_inside((t.month, t.day), lo, hi) for t, _ in moments):
                    continue
            if any((mo, d) == (month, day) and year in (0, y) for y, mo, d in told):
                continue
            if not any(
                (t.month, t.day) == (month, day) and year in (0, t.year) for t, _ in moments
            ):
                out.append(f"no record it rests on is dated {m[0]}")
        return out

    @staticmethod
    def _clocks(
        claim: str,
        words: str,
        moments: list[tuple[datetime, bool]],
        asked: str,
        at: int,
        ranges: list[tuple[int, int, int, int]],
        told: set[int],
    ) -> list[str]:
        out = []
        for m in _CLOCK.finditer(words):
            wanted = _minutes(m)
            if not wanted:
                continue
            if wanted & told:
                continue
            if not any(known for _, known in moments):
                if not re.search(r"\b(UTC|GMT)\b", claim):
                    out.append(
                        f"{m[0]} needs the phone's time zone, which is not known: confirm or open"
                    )
                continue
            hour, minute = divmod(min(wanted), 60)
            if _BOUND.search(words[: m.start()]) or any(
                f"{w // 60:02}:{w % 60:02}" in asked for w in wanted
            ):
                continue
            times = [t.hour * 60 + t.minute + t.second / 60 for t, known in moments if known]
            span = next((r for r in ranges if r[0] <= at + m.start() < r[1]), None)
            if span and any(_inside(t, span[2], span[3]) for t in times):
                continue
            if min(abs(t - w) for w in wanted for t in times) > 15:
                out.append(f"no record it rests on is within 15 minutes of {m[0]}")
        return out

    def _lengths(self, words: str, ids: set[str]) -> list[str]:
        held = [r.duration_s for i in ids if (r := self.search.row(i)) and r.duration_s is not None]
        if not held or not re.search(
            r"\b(?:call|spoke|talk|last|long|ran|for|minute)", words, re.I
        ):
            return []
        out = []
        for m in _LENGTH.finditer(words):
            if m[3]:
                want, slack = _number(m[3]), 10
            else:
                want = _number(m[1]) * 60 + (_number(m[2]) if m[2] else 0)
                slack = 2 if m[2] else max(45, want // 4)
            if not any(abs(h - want) <= slack for h in held):
                out.append(f"no call it rests on lasted {m[0]}")
        return out
