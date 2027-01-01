"""Every date and time the government document states, read again from its paragraphs.

Part of the citation tracer (read_timeline.py uses it); imports nothing from core/ or ui/. It
reads the forms a page says Mabillon reads: a date in words with or without its weekday, a range
or a list of days (day_phrases.py), one open side ("before March 12"), and a time of day beside a
date, exact or "about".
A date in digits, or any form the page reads and this does not, comes out as a difference
between the two lists, which fails the run.
"""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field, replace
from datetime import UTC, date, datetime, time, timedelta
from itertools import pairwise
from zoneinfo import ZoneInfo

from eval.fidelity.case_words import CaseWords, Paragraph
from eval.fidelity.day_phrases import MONTH, NOON, Dated, dated, is_day, one_phrase
from eval.fidelity.doc_zone import (
    APPROXIMATE,
    SET_TO,
    ZONE,
    odd_beside,
    of_sentences,
    phones_in,
    plain,
    zone_called,
)

ABOUT = timedelta(minutes=8)  # "approximate; it is read as 8 minutes either side"
_CLOCK = re.compile(
    r"(?:\b(?P<about>about|approximately|approx\.|around|roughly|circa)\s+)?"
    rf"(?:\b(?P<h>\d{{1,2}})(?::(?P<m>[0-5]\d))?\s*(?P<ap>{NOON})"
    rf"|\b(?P<H>[01]?\d|2[0-3]):(?P<M>[0-5]\d)(?![\d:])(?!\s*{NOON})"
    r"|\b(?P<w>noon|midnight)\b)"
    rf"(?:\s*[(\[]?\s*(?P<z>{ZONE})\b[)\]]?(?:\s+time\b)?)?",
    re.I,
)
MIXED = "a list of days with a range in it; not read"
_PHONE = re.compile(r"\d(?:[\s().+-]*\d){9,}")
_FIRST = re.compile(r"\b(\d{1,2})(?::([0-5]\d))?\s+(?:and|to|-|–)\s+$")
_TO = re.compile(r"\s*(?:-|–|—|to|through|thru|until|till|(and))\s*", re.I)
_OPEN = re.compile(
    r"\b(on or about|on or before|on or after|before|prior to|until|up to|after|since|from)\s+$",
    re.I,
)
# words a full stop shortens, which end no sentence: titles, ranks, the names of an exhibit's or a
# law's parts, offices, streets, companies' endings
SHORT = frozenset(
    "mr mrs ms dr prof hon rev sen rep gov det dets sgt lt col gen maj capt cmdr cpl ofc insp supt"
    " asst assoc dep dept exs exh exhs exec no nos vol vols sec secs sect para paras attach pp vs v"
    " cf eg ie st ave blvd rd hwy ln bldg apt apts ste jr sr inc co corp ltd llc bros approx att"
    " atty attn agt agts ex ref resp seq supp stat reg regs misc mr messrs univ dist dir div doc"
    " docs est ext tel veh ver ass acct amt cert ct cts def pl pltf jt ft mt pt pres sup inv invest"
    " comm conn calif colo ariz okla tenn minn mich wis fla va ga la ky md pa nev neb kan mo mont"
    " ibid viz al avg bur civ crim proc".split()
)
# of these, the ones after which a name or a number has to come: no sentence can end there
_NEVER_LAST = frozenset(
    "mr mrs ms dr det sgt lt capt cpl ofc insp prof no nos st jr sr inc co ave approx".split()
)
_MONTH_CUT = re.compile(r"(?:jan|feb|mar|apr|jun|jul|aug|sept?|oct|nov|dec)", re.I)
# cut short only before a number, a letter or a month: they are words or names of their own too
_EITHER = frozenset(
    "app apps art arts miss me mass wash ill par pen tab fig figs off op ops ed com del fed cal fri"
    " sat sun mon tue tues wed thu thur thurs etc id max min int temp am mos pos".split()
)
_AMOUNT = re.compile(
    r"\d\s*(?:[ap]m|hrs?|mins?|secs?|yrs?|wks?|mos?|lbs?|kgs?|oz|ft|yds?|km|mph)\.\W*$", re.I
)
_WORD_CUT = re.compile(r"(?<![^\W\d_])([^\W\d_]+(?:['’][^\W\d_]{1,2})?)\.[\"'”’)\]]*\s*$")
_LABEL = re.compile(r"[\"“'‘(\[]*(?:[\d§¶#]|(?![AI]\s+[a-z])[A-Z](?![^\W\d_])|[IVXLC]{2,}\b)")
_OPENER = re.compile(
    r"(?:On|At|In|By|From|Between|After|Before|During|Since|The|Then|He|She|They|It|His|Her|Their"
    r"|This|That|These|Those|When|While|However|There)\b"
)
_QUOTES = re.compile(r"\"[^\"]+\"|“[^”]+”")


@dataclass(eq=False)
class Said:
    """One stated time: its words, and the wall clock range they mean."""

    paragraph: str
    page: int
    label: str
    a: int  # its place in the paragraph
    b: int
    text: str
    kind: str = "unread"  # moment, day, range, open
    start: datetime | None = None
    end: datetime | None = None  # exclusive
    about: bool = False
    on_or_about: bool = False
    zone: str | None = None  # the zone the document names beside it, or for all its times
    of_document: bool = False  # the zone is the one it states for all its times
    weekdays: tuple[tuple[str, date], ...] = ()
    days: tuple[date, ...] = ()  # the days of a list that is compared with nothing
    clock: tuple[datetime, ...] = ()  # the times of day as written, before "about" or "after"
    why: str = ""  # why it is not compared
    sentence: tuple[int, int] = (0, 0)
    id: str = ""

    @property
    def compared(self) -> bool:
        return self.kind != "unread"

    @property
    def words(self) -> str:
        return " ".join(self.text.split())

    @property
    def where(self) -> str:
        return f"page {self.page}, ¶{self.label}"

    @property
    def weekday_wrong(self) -> bool:
        return any(not is_day(name, d) for name, d in self.weekdays)

    @property
    def each_day(self) -> list[Said]:
        """The time, or the days of a list one by one."""
        return [
            replace(self, kind="day", start=_midnight(d), end=_midnight(d, 1), days=())
            for d in self.days
        ] or [self]

    def utc(self, zone: str, fold: int = 0) -> tuple[datetime | None, datetime | None]:
        """fold: 1 for the second of the two hours a night the clocks go back holds."""
        z = ZoneInfo(self.zone or zone)
        ends = (self.start, self.end)
        a, b = (t and t.replace(tzinfo=z, fold=fold).astimezone(UTC) for t in ends)
        return a, b

    def changed(self, zones: list[str]) -> str:
        """Why a time of day is no one time: on the day the clocks changed they showed it twice or
        never, in the zone it is read in or in that of one of the phones."""
        for name in [self.zone] if self.zone else sorted(zones):
            z = ZoneInfo(name)
            each = [
                {t.replace(tzinfo=z, fold=k).astimezone(UTC) for k in (0, 1)} for t in self.clock
            ]
            came = [
                sum(x.astimezone(z).replace(tzinfo=None) == t for x in xs)
                for t, xs in zip(self.clock, each, strict=True)
            ]
            if 2 in came:
                return (
                    f"the clocks in {name} were set back that day, so this time came twice and the"
                    " document does not say which one it means"
                )
            if 0 in came:
                return f"the clocks in {name} were set forward that day and never showed this time"
        return ""


@dataclass
class _Clock:
    a: int
    b: int
    at: time
    to: time | None
    about: bool
    zone: str | None
    used: bool = field(default=False)


def sentences(text: str, apart: bool = False) -> list[tuple[int, int]]:
    """Where each sentence stands: a stop after "p.m.", a title or an initial ends none, and
    neither does one inside a quoted message. apart: a stop that may end one does ("met JONES in
    Tenn. SMITH texted ..."), for what must not be tied across two."""
    inside = []
    for m in _QUOTES.finditer(text):
        before, after = text[m.start() - 1 : m.start()], text[m.end() : m.end() + 1]
        if (not before or before in " \t\n([") and (not after or after in " \t\n.,;:!?)]"):
            inside.append((m.start() + 1, m.end() - 1))
    out, at = [], 0
    for m in re.finditer(r"(?<=[.!?])[\"”]?\s+(?=[\"“(]?[A-Z0-9])", text):
        i = m.start()
        if _goes_on(text[at:i] + m[0], text[m.end() : m.end() + 24], apart):
            continue
        if any(a <= i < b for a, b in inside):
            continue
        out.append((at, i + len(m[0].rstrip())))
        at = m.end()
    return [(a, b) for a, b in [*out, (at, len(text))] if text[a:b].strip()]


def _goes_on(before: str, after: str, apart: bool) -> bool:
    """Whether the full stop between two pieces of a text is an abbreviation's and ends nothing."""
    if re.search(r"(?:\b[ap]\.\s?m\.|\b[A-Z]\.)[\"”]?\s*$", before, re.I):
        return True
    m = _WORD_CUT.search(before)
    if m is None:
        return False
    word, low = m[1], m[1].lower()
    if _MONTH_CUT.fullmatch(word):
        return after[:1].isdigit()
    if apart:
        return low in _NEVER_LAST
    if low in _EITHER:
        return bool(_LABEL.match(after) or re.match(rf"{MONTH}\b", after, re.I))
    named = word.isupper() and len(word) > 1
    cut = (
        low in SHORT
        or re.fullmatch(r"[A-Z]\w*(?<!n)['’](?:t|l|n|y|rs?)", word)
        or not (named or re.search(r"[aeiouy]", low) or before[: m.start()][-1:].isdigit())
        or (len(word) <= 5 and _LABEL.match(after))
    )
    if not cut or after[:1].isdigit():
        return bool(cut)
    return not (_AMOUNT.search(before) or (_OPENER.match(after) and low not in ("v", "vs")))


def read_times(words: CaseWords, phones: Iterable[str]) -> list[Said]:
    """Every stated time of every document, in the document's order. `phones`: the zones the
    case's phones are read in."""
    wholes: dict[tuple[str, int], list[Paragraph]] = defaultdict(list)
    for p in words.paragraphs.values():
        wholes[p.doc, p.number].append(p)
    years: dict[str, set[int]] = defaultdict(set)
    for (doc, _), parts in wholes.items():
        years[doc] |= years_of(parts[0].whole)
    zones = document_zones(words)
    out: list[Said] = []
    for (doc, _), parts in sorted(wholes.items()):
        found = sorted(_read(parts, years[doc]), key=lambda s: (s.a, s.b))
        found = in_zone(found, zones[doc], phones)
        out += [replace(s, id=f"st:{parts[0].id}#{k}") for k, s in enumerate(found, 1)]
    return out


Zones = tuple[str | None, str, set[str]]


def document_zones(words: CaseWords) -> dict[str, Zones]:
    """Each document: the zone it states for all its times, why the page says its times are not
    read, and the zones it says its phones were set to."""
    texts: dict[str, dict[int, str]] = defaultdict(dict)
    for p in words.paragraphs.values():
        texts[p.doc][p.number] = p.whole
    out = {}
    for doc, wholes in texts.items():
        said = [plain(t)[a:b] for t in wholes.values() for a, b in sentences(t)]
        out[doc] = (*of_sentences(said), phones_in(said))
    return out


def in_zone(said: list[Said], stated: Zones, phones: Iterable[str]) -> list[Said]:
    """Times with no zone beside them, in the one their document states for all its times. With
    none, each is read in the phones' own, unless the document says a phone kept another clock."""
    zone, why, kept = stated
    if why:
        return [
            replace(s, kind="unread", start=None, end=None, why=why)
            if s.compared and (not s.zone or why == APPROXIMATE)
            else s
            for s in said
        ]
    if zone is None and kept:
        return [
            replace(s, kind="unread", start=None, end=None, why=SET_TO)
            if s.compared
            and not s.zone
            and not all(
                _same_clock(t, a, b) for t in (s.start, s.end) if t for a in kept for b in phones
            )
            else s
            for s in said
        ]
    return [
        replace(s, zone=zone, of_document=True) if zone and s.compared and not s.zone else s
        for s in said
    ]


def _same_clock(t: datetime, a: str, b: str) -> bool:
    """Whether a wall-clock time can be one instant in both zones."""
    one, two = (
        {t.replace(tzinfo=ZoneInfo(z), fold=f).astimezone(UTC) for f in (0, 1)} for z in (a, b)
    )
    return not one.isdisjoint(two)


def times_in(name: str, text: str, years: set[int]) -> list[Said]:
    """The times a claim's own words state. years: the paragraph's or the document's, for a date
    the claim gives no year."""
    p = Paragraph(name, "", 0, 0, None, text, text, (0,))
    return sorted(_read([p], years), key=lambda s: (s.a, s.b))


def years_of(text: str) -> set[int]:
    return {int(y) for y in re.findall(r"(?<!\d)((?:19|20)\d\d)(?!\d)", text)}


def _clocks(text: str, quoted: list[tuple[int, int]]) -> list[_Clock]:
    out: list[_Clock] = []
    for m in _CLOCK.finditer(text):
        if any(a <= m.start() < b for a, b in quoted):
            continue
        if m["w"]:
            at = time(12 if m["w"].lower() == "noon" else 0)
        elif m["H"] is not None:
            at = time(int(m["H"]), int(m["M"]))
        elif 1 <= int(m["h"]) <= 12:
            at = _twelve(m["h"], m["m"], m["ap"])
        else:
            continue
        zone = zone_called(m["z"]) if m["z"] else None
        t = _Clock(m.start(), m.end(), at, None, bool(m["about"]), zone)
        first = _FIRST.search(text[max(0, t.a - 16) : t.a])
        prev = out[-1] if out else None
        if first and m["ap"] and 1 <= int(first[1]) <= 12:
            a = _twelve(first[1], first[2], m["ap"])
            if a < at:
                t = _Clock(t.a - len(first[0]), t.b, a, at, t.about, zone)
        elif prev and prev.to is None and _TO.fullmatch(text[prev.b : t.a]):
            out.pop()
            t = _Clock(prev.a, t.b, prev.at, at, prev.about or t.about, zone or prev.zone)
        out.append(t)
    return out


def _twelve(h: str, m: str | None, half: str) -> time:
    return time(int(h) % 12 + (12 if half[0] in "pP" else 0), int(m or 0))


def _read(parts: list[Paragraph], doc_years: set[int]) -> list[Said]:
    p, text = parts[0], parts[0].whole
    quoted = [(m.start() + 1, m.end() - 1) for m in _QUOTES.finditer(text)]
    dates = dated(text, quoted)
    clocks = _clocks(text, quoted)
    spans = sentences(text)
    here = years_of(text)

    def day(d: Dated, k: int = 0, other: Dated | None = None) -> tuple[date | None, str]:
        """One of the days of a date, and why it is none. The year may stand beside another."""
        y = d.year or (other and other.year)
        if not y:
            pool = here or doc_years
            if len(pool) != 1:
                more = "no year beside it, and the paragraph names more than one"
                return None, more if pool else "no year stated"
            (y,) = pool
        if y in (1, 9999):  # no day before the one, none after the other
            return None, f"the year {y:04d}; not read"
        try:
            return date(y, d.month, d.days[k]), ""
        except ValueError:
            return None, "not a calendar date"

    def follow(run: list[Dated]) -> bool:
        one = next((x for x in reversed(run) if x.year), None)
        on = [day(x, k, one)[0] for x in run for k in range(len(x.days) if x.how == "list" else 1)]
        return all(x and y and y - x == timedelta(1) for x, y in pairwise(on))

    def names_record(d: Dated) -> bool:
        """Whether the sentence quotes words or gives a phone number: its days are then those of
        one record, and never each compared with it."""
        a, b = next((x for x in spans if x[0] <= d.a < x[1]), (0, len(text)))
        return any(a <= q < b for q, _ in quoted) or bool(_PHONE.search(text, a, b))

    def beside(a: int, b: int) -> list[_Clock]:
        """The times of day that stand right by a date, before or after it."""
        return [
            t
            for t in clocks
            if (t.b <= a and re.fullmatch(r"\s*,?\s*(?:on\s+)?", text[t.b : a], re.I))
            or (t.a >= b and re.fullmatch(r"\s*,?\s*(?:at\s+)?", text[b : t.a], re.I))
        ]

    def from_at(i: int) -> int:
        """The start of a time of day, with the "at" before it."""
        at = re.search(r"\bat\s+$", text[max(0, i - 4) : i], re.I)
        return i - (len(at[0]) if at else 0)

    def listed(run: list[Dated]) -> tuple[int, int, dict[str, object]]:
        """Several days as one time: from the first to the last where they follow each other."""
        a, b = run[0].a, run[-1].b
        one = next((x for x in reversed(run) if x.year), None)
        each = [
            (x, k, *day(x, k, one))
            for x in run
            if x.how != "mixed"
            for k in range(1 if x.how == "range" else len(x.days))
        ]
        on = [d for *_, d, _ in each if d]
        why = next((no for *_, no in each if no), "")
        if any(x.how == "mixed" for x in run) or not why and any(x.how == "range" for x in run):
            why = MIXED
        near = beside(a, b)
        if near and not why:
            why = "one time of day for several days"
        got: dict[str, object]
        if why:
            got = {"why": why}
        elif any(y - x != timedelta(1) for x, y in pairwise(on)):
            got = {
                "why": "several days that do not follow each other, and the document does not say"
                " which one is meant",
                "days": (*on,),
            }
        else:
            got = {"kind": "range", "start": _midnight(on[0]), "end": _midnight(on[-1], 1)}
        for t in near:
            t.used = True
            a, b = min(a, from_at(t.a)), max(b, t.b)
        got["weekdays"] = tuple((x.weekday, d) for x, k, d, _ in each if x.weekday and not k and d)
        return a, b, got

    def said(a: int, b: int, **more: object) -> Said:
        over = [s for s in spans if s[0] < b and a < s[1]] or [(0, len(text))]
        at, page = 0, p.page
        for part in parts:
            page = part.page if at <= a else page
            at += len(part.text) + 1
        return Said(p.id, page, p.label or str(p.number), a, b, text[a:b],
                    sentence=(over[0][0], over[-1][1]), **more)  # type: ignore[arg-type]  # fmt: skip

    out, i = [], 0
    while i < len(dates):
        m = dates[i]
        lead = re.search(r"\b(between|from)\s+(?:the\s+)?$", text[max(0, m.a - 24) : m.a], re.I)
        between = lead and lead[1].lower() == "between"
        both = re.search(r"\d(?:st|nd|rd|th)?\s+and\s", text[m.a : m.b], re.I)
        if between and both and m.how == "list" and len(m.days) == 2:
            m = dates[i] = replace(m, how="range")  # "between March 17 and 19": its two ends
        nxt = dates[i + 1] if i + 1 < len(dates) else None
        join = nxt and _TO.fullmatch(text[m.b : nxt.a])
        run = one_phrase(text, dates[i:])
        a, b = m.a, m.b
        got: dict[str, object]
        some = any(x.how in ("list", "mixed") for x in run)
        if m.how == "list" or (
            len(run) > 1 and not between and (some or names_record(m) or follow(run))
        ):
            i += len(run)
            a, b, got = listed(run)
        elif nxt and join and (not join[1] or between):
            i += 2
            a, b = a - (len(lead[0]) if lead else 0), nxt.b
            (d1, why1), (d2, why2) = day(m, 0, nxt), day(nxt, 0, m)
            if "mixed" in (m.how, nxt.how):
                got = {"why": MIXED}
            elif not d1 or not d2:
                got = {"why": why1 or why2}
            elif (m.how, nxt.how) != ("one", "one"):
                got = {"why": MIXED}
            elif d2 < d1:
                got = {"why": "the range ends before it starts"}
            else:
                got = {"kind": "range", "start": _midnight(d1), "end": _midnight(d2, 1)}
        else:
            i += 1
            d1, why1 = day(m)
            if m.how == "mixed":
                d1, why1 = None, MIXED
            if not d1:
                out.append(said(a, b, why=why1))
                continue
            if m.how == "range":
                d2, _ = day(m, 1)
                got = {"why": "the range does not read as dates"}
                if d2 and d2 >= d1:
                    got = {"kind": "range", "start": _midnight(d1), "end": _midnight(d2, 1)}
            else:
                got = {"kind": "day", "start": _midnight(d1), "end": _midnight(d1, 1)}
            for t in beside(m.a, m.b) if m.how == "one" else ():
                if t.used:
                    continue
                t.used = True
                a, b = min(a, from_at(t.a) if t.b <= m.a else a), max(b, t.b)
                if odd_beside(text, t.a, t.b):
                    got = {"why": "the time zone beside it is one Mabillon does not read"}
                    break
                start = datetime.combine(d1, t.at)
                end = datetime.combine(d1, t.to) if t.to else start + timedelta(minutes=1)
                pad = ABOUT if t.about else timedelta(0)
                got = {"kind": "moment", "start": start - pad, "end": end + pad,
                       "clock": (start, end) if t.to else (start,), "about": t.about,
                       "zone": t.zone}  # fmt: skip
                break
            if m.weekday:
                got["weekdays"] = ((m.weekday, d1),)
        if "kind" in got and (w := _OPEN.search(text[max(0, a - 20) : a])):
            word = " ".join(w[1].lower().split())
            if word == "on or about":
                got["on_or_about"] = True
                a -= len(w[0])
            elif not (word == "from" and got["kind"] == "range"):
                s, e = got["start"], got["end"]
                got["kind"] = "open"
                got["start"], got["end"] = {
                    "before": (None, s), "prior to": (None, s), "on or before": (None, e),
                    "until": (None, e), "up to": (None, e), "after": (e, None),
                }.get(word, (s, None))  # fmt: skip
                a -= len(w[0])
        out.append(said(a, b, **got))
    out += [
        said(t.a, t.b, why="a time of day with no date beside it") for t in clocks if not t.used
    ]
    return out


def _midnight(d: date, more: int = 0) -> datetime:
    return datetime.combine(d + timedelta(days=more), time())
