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
from dataclasses import dataclass, field, replace
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from eval.fidelity.case_facts import LONG_MONTHS
from eval.fidelity.case_words import CaseWords, Paragraph
from eval.fidelity.doc_zone import ZONE, odd_beside, of_sentences, zone_called

ABOUT = timedelta(minutes=8)  # "approximate; it is read as 8 minutes either side"
DAYS = "Monday Tuesday Wednesday Thursday Friday Saturday Sunday".split()
_NOON = r"[ap]\.?\s?m\.?(?![a-z])"
_DATE = re.compile(
    rf"(?:\b(?P<wd>{'|'.join(DAYS)}),?\s+)?\b(?P<mon>{'|'.join(LONG_MONTHS)})\s+(?P<d>\d{{1,2}})"
    rf"(?:st|nd|rd|th)?(?![\d:])(?!/(?!\d{{1,2}}(?![\d/])))(?!\s*{_NOON})"
    r"(?:,?\s+(?P<y>\d{4})(?!\d))?",
    re.I,
)
# more days of the same month: "March 17 and 18, 2026", "March 5, 7 and 9", "March 17/18"; or a
# range of them, "March 17-18, 2026"
_DAY = (
    rf"\d{{1,2}}(?:st|nd|rd|th)?(?![\d:])(?!\s*{_NOON})(?!\s+(?:of\s+)?(?:{'|'.join(LONG_MONTHS)})\b)"
    r"(?!\s+(?:minute|hour|day|week|month|year|message|call|text|time|other|more|people|men)s?\b)"
)
_AND = r"\s*(?:,\s*)?(?:\band/or\b|\band\b|\bor\b|&|/)\s*(?:the\s+)?"
_MORE = re.compile(
    rf"(?P<days>(?:\s*,\s*{_DAY})*(?:{_AND}{_DAY})+|(?:\s*,\s*{_DAY})+(?=,?\s+\d{{4}}(?!\d)))"
    r"(?:,?\s+(?P<y>\d{4})(?!\d))?",
    re.I,
)
_LAST = re.compile(
    rf"\s*[-–—]\s*(?P<d>\d{{1,2}})(?![\d:/])(?!\s*{_NOON})(?:,?\s+(?P<y>\d{{4}})(?!\d))?", re.I
)
# the day first: "17 March 2026", "the 17th of March, 2026"
_DAY_FIRST = re.compile(
    rf"(?<![\w:/.,-])(?P<d>\d{{1,2}})(?:st|nd|rd|th)?\s+(?:of\s+)?(?-i:(?P<mon>{'|'.join(LONG_MONTHS)}))"
    r"\b(?:,?\s+(?P<y>\d{4})(?!\d))?(?!\s+\d{1,2}(?!\d))",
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
# words a full stop shortens, which end no sentence: titles, ranks, the names of an exhibit's or a
# law's parts, companies' endings
SHORT = (
    "Mr|Mrs|Ms|Dr|Prof|Hon|Rev|Sen|Rep|Gov|Det|Sgt|Lt|Col|Gen|Maj|Capt|Cmdr|Cpl|Ofc|Off|Insp|Supt"
    "|Dep|Ex|Exs|Exh|Fig|Figs|No|Nos|Vol|Sec|Art|Para|Attach|App|pp|vs|v|cf|e\\.g|i\\.e|St|Ave|Blvd|Rd"
    "|Jr|Sr|Inc|Co|Corp|Ltd|Dept|approx|Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sept?|Oct|Nov|Dec"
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

    def utc(self, zone: str, fold: int = 0) -> tuple[datetime | None, datetime | None]:
        """fold: 1 for the second of the two hours a night the clocks go back holds."""
        z = ZoneInfo(self.zone or zone)
        ends = (self.start, self.end)
        a, b = (t and t.replace(tzinfo=z, fold=fold).astimezone(UTC) for t in ends)
        return a, b

    def skipped(self, zone: str) -> bool:
        """Whether the clocks went forward past this time of day, so that no clock showed it."""
        if self.kind != "moment" or self.about or self.start is None:
            return False
        t = self.start.replace(tzinfo=ZoneInfo(self.zone or zone))
        return t.astimezone(UTC).astimezone(t.tzinfo).replace(tzinfo=None) != self.start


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
    stop = re.compile(rf"(?:\b[ap]\.\s?m\.|\b(?:{SHORT})\.|\b[A-Z]\.)[\"”]?\s*$", re.I)
    for m in re.finditer(r"(?<=[.!?])[\"”]?\s+(?=[\"“(]?[A-Z0-9])", text):
        i = m.start()
        if stop.search(text[max(at, i - 12) : i + 1]) or any(a <= i < b for a, b in inside):
            continue
        out.append((at, i + len(m[0].rstrip())))
        at = m.end()
    return [(a, b) for a, b in [*out, (at, len(text))] if text[a:b].strip()]


def read_times(words: CaseWords) -> list[Said]:
    """Every stated time of every document, in the document's order."""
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
        found = in_zone(found, zones[doc])
        out += [replace(s, id=f"st:{parts[0].id}#{k}") for k, s in enumerate(found, 1)]
    return out


def document_zones(words: CaseWords) -> dict[str, tuple[str | None, bool]]:
    """Each document: the zone it states for all its times, and whether it states one the page
    says is not read."""
    texts: dict[str, dict[int, str]] = defaultdict(dict)
    for p in words.paragraphs.values():
        texts[p.doc][p.number] = p.whole
    return {
        doc: of_sentences(
            _QUOTES.sub(lambda m: " " * len(m[0]), t)[a:b]
            for t in wholes.values()
            for a, b in sentences(t)
        )
        for doc, wholes in texts.items()
    }


def in_zone(said: list[Said], stated: tuple[str | None, bool]) -> list[Said]:
    """Times with no zone beside them, in the one their document states for all its times."""
    zone, unread = stated
    if unread:
        why = "the document states a time zone for its times in words Mabillon does not read"
        return [
            replace(s, kind="unread", start=None, end=None, why=why)
            if s.compared and not s.zone
            else s
            for s in said
        ]
    return [
        replace(s, zone=zone, of_document=True) if zone and s.compared and not s.zone else s
        for s in said
    ]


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

    def plain_day(month: str, d: str, y: str | None) -> dict[str, object]:
        """A day of its own, and why it is none."""
        pool = {int(y)} if y else here or doc_years
        if len(pool) != 1:
            several = "no year beside it, and the paragraph names more than one"
            return {"why": several if pool else "no year stated"}
        k = [x.lower() for x in LONG_MONTHS].index(month.lower()) + 1
        try:
            on = date(next(iter(pool)), k, int(d))
        except ValueError:
            return {"why": "not a calendar date"}
        return {"kind": "day", "start": _midnight(on), "end": _midnight(on, 1)}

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
        if not m["y"] and (more := _MORE.match(text, m.end())):
            # each day the document writes is a time it states
            y = more["y"]
            out.append(said(a, b, **plain_day(m["mon"], m["d"], y)))
            days = [*re.finditer(r"\d{1,2}", more["days"])]
            for k, d in enumerate(days, 1):
                to = more.end() if k == len(days) else more.start() + d.end()
                out.append(said(more.start() + d.start(), to, **plain_day(m["mon"], d[0], y)))
            continue
        if not m["y"] and (last := _LAST.match(text, m.end())):
            one, two = (plain_day(m["mon"], x, last["y"]) for x in (m["d"], last["d"]))
            got = one
            if "why" not in one:
                ok = "why" not in two and one["start"] <= two["start"]
                got = (
                    {"kind": "range", "start": one["start"], "end": two["end"]}
                    if ok
                    else {"why": "the range does not read as dates"}
                )
            out.append(said(a, last.end(), **got))
            continue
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
    for m in _DAY_FIRST.finditer(text):
        free = not any(m.start() < s.b and s.a < m.end() for s in out)
        if free and not any(a <= m.start("mon") < b for a, b in quoted):
            out.append(said(m.start(), m.end(), **plain_day(m["mon"], m["d"], m["y"])))
    out += [
        said(t.a, t.b, why="a time of day with no date beside it") for t in clocks if not t.used
    ]
    return out


def _midnight(d: date, more: int = 0) -> datetime:
    return datetime.combine(d + timedelta(days=more), time())
