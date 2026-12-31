"""Every date and time the government document states, read again from its paragraphs.

Part of the citation tracer (read_timeline.py uses it); imports nothing from core/ or ui/. It
reads the forms a page says Mabillon reads: a date in words with or without its weekday, a range
of dates, one open side ("before March 12"), and a time of day beside a date, exact or "about".
A date in digits, or any form the page reads and this does not, comes out as a difference
between the two lists, which fails the run.
"""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field, replace
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from eval.fidelity.case_facts import LONG_MONTHS
from eval.fidelity.case_words import CaseWords, Paragraph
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
DAYS = "Monday Tuesday Wednesday Thursday Friday Saturday Sunday".split()
_NOON = r"[ap]\.?\s?m\.?(?![a-z])"
_DATE = re.compile(
    rf"(?:\b(?P<wd>{'|'.join(DAYS)}),?\s+)?\b(?P<mon>{'|'.join(LONG_MONTHS)})\s+(?P<d>\d{{1,2}})"
    rf"(?:st|nd|rd|th)?(?![\d:/])(?!\s*{_NOON})(?:,?\s+(?P<y>\d{{4}})(?!\d))?",
    re.I,
)
_CLOCK = re.compile(
    r"(?:\b(?P<about>about|approximately|approx\.|around|roughly|circa)\s+)?"
    rf"(?:\b(?P<h>\d{{1,2}})(?::(?P<m>[0-5]\d))?\s*(?P<ap>{_NOON})"
    rf"|\b(?P<H>[01]?\d|2[0-3]):(?P<M>[0-5]\d)(?![\d:])(?!\s*{_NOON})"
    r"|\b(?P<w>noon|midnight)\b)"
    rf"(?:\s*[(\[]?\s*(?P<z>{ZONE})\b[)\]]?(?:\s+time\b)?)?",
    re.I,
)
_FIRST = re.compile(r"\b(\d{1,2})(?::([0-5]\d))?\s+(?:and|to|-|–)\s+$")
_TO = re.compile(r"\s*(?:-|–|—|to|through|thru|until|till|(and))\s*", re.I)
_OPEN = re.compile(
    r"\b(on or about|on or before|on or after|before|prior to|until|up to|after|since|from)\s+$",
    re.I,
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
    weekday: tuple[str, date] | None = None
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
        return self.weekday is not None and DAYS[self.weekday[1].weekday()] != self.weekday[0]

    def utc(self, zone: str) -> tuple[datetime | None, datetime | None]:
        z = ZoneInfo(self.zone or zone)
        a, b = (t and t.replace(tzinfo=z).astimezone(UTC) for t in (self.start, self.end))
        return a, b


@dataclass
class _Clock:
    a: int
    b: int
    at: time
    to: time | None
    about: bool
    zone: str | None
    used: bool = field(default=False)


def sentences(text: str) -> list[tuple[int, int]]:
    """Where each sentence stands: a stop after "p.m.", a title or an initial ends none, and
    neither does one inside a quoted message."""
    inside = []
    for m in _QUOTES.finditer(text):
        before, after = text[m.start() - 1 : m.start()], text[m.end() : m.end() + 1]
        if (not before or before in " \t\n([") and (not after or after in " \t\n.,;:!?)]"):
            inside.append((m.start() + 1, m.end() - 1))
    out, at = [], 0
    stop = re.compile(
        r"(?:\b[ap]\.\s?m\.|\b(?:Mr|Mrs|Ms|Dr|No|St|Jr|Sr|Inc|Co|Ave|approx)\.|\b[A-Z]\.)[\"”]?\s*$",
        re.I,
    )
    for m in re.finditer(r"(?<=[.!?])[\"”]?\s+(?=[\"“(]?[A-Z0-9])", text):
        i = m.start()
        if stop.search(text[max(at, i - 8) : i + 1]) or any(a <= i < b for a, b in inside):
            continue
        out.append((at, i + len(m[0].rstrip())))
        at = m.end()
    return [(a, b) for a, b in [*out, (at, len(text))] if text[a:b].strip()]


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
    dates = [m for m in _DATE.finditer(text) if not any(a <= m.start("mon") < b for a, b in quoted)]
    clocks = _clocks(text, quoted)
    spans = sentences(text)
    here = years_of(text)

    def day(m: re.Match[str], other: re.Match[str] | None = None) -> tuple[date | None, str]:
        y = m["y"] or (other and other["y"])
        if not y:
            pool = here or doc_years
            if len(pool) != 1:
                return None, (
                    "no year beside it, and the paragraph names more than one"
                    if pool
                    else "no year stated"
                )
            (y,) = pool
        month = [x.lower() for x in LONG_MONTHS].index(m["mon"].lower()) + 1
        try:
            return date(int(y), month, int(m["d"])), ""
        except ValueError:
            return None, "not a calendar date"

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
        nxt = dates[i + 1] if i + 1 < len(dates) else None
        i += 1
        lead = re.search(r"\b(?:between|from)\s+$", text[max(0, m.start() - 24) : m.start()], re.I)
        join = nxt and _TO.fullmatch(text[m.end() : nxt.start()])
        a, b = m.start(), m.end()
        got: dict[str, object]
        if nxt and join and (not join[1] or lead):
            i += 1
            a, b = a - (len(lead[0]) if lead else 0), nxt.end()
            (d1, why1), (d2, why2) = day(m, nxt), day(nxt, m)
            if not d1 or not d2:
                got = {"why": why1 or why2}
            elif d2 < d1:
                got = {"why": "the range ends before it starts"}
            else:
                got = {"kind": "range", "start": _midnight(d1), "end": _midnight(d2, 1)}
        else:
            d1, why1 = day(m)
            if not d1:
                out.append(said(a, b, why=why1))
                continue
            got = {"kind": "day", "start": _midnight(d1), "end": _midnight(d1, 1)}
            for t in clocks:
                if t.used:
                    continue
                if t.b <= m.start() and re.fullmatch(
                    r"\s*,?\s*(?:on\s+)?", text[t.b : m.start()], re.I
                ):
                    at = re.search(r"\bat\s+$", text[max(0, t.a - 4) : t.a], re.I)
                    a = min(a, t.a - (len(at[0]) if at else 0))
                elif t.a >= m.end() and re.fullmatch(
                    r"\s*,?\s*(?:at\s+)?", text[m.end() : t.a], re.I
                ):
                    b = max(b, t.b)
                else:
                    continue
                t.used = True
                if odd_beside(text, t.a, t.b):
                    got = {"why": "the time zone beside it is one Mabillon does not read"}
                    break
                start = datetime.combine(d1, t.at)
                end = datetime.combine(d1, t.to) if t.to else start + timedelta(minutes=1)
                pad = ABOUT if t.about else timedelta(0)
                got = {"kind": "moment", "start": start - pad, "end": end + pad,
                       "about": t.about, "zone": t.zone}  # fmt: skip
                break
            if m["wd"]:
                got["weekday"] = (m["wd"].capitalize(), d1)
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
