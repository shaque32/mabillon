"""The Timeline's rows, worked out again: each time the document states, the records its own
sentence names, and how each record's time sits against it.

Part of the citation tracer (read_timeline.py uses it); imports nothing from core/ or ui/. The
rules are the ones the page prints: a record is tied to a time by the quoted words or the call
number in the same sentence, a time with no zone is read in the phone's own zone, and the case's
tolerance decides what is at the stated time.
"""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

from eval.fidelity.case_facts import CALLS, Fact, Facts
from eval.fidelity.case_words import CaseWords
from eval.fidelity.check_counts import Counts
from eval.fidelity.doc_times import DAYS, Said, read_times

NEAREST = 4  # records shown for each quote or number
AROUND = 6  # records shown around a time nothing is tied to
_CALLED = re.compile(r"\b(?:call|calls|called|calling|phoned|dialed|dialled|rang)\b", re.I)
_NUMBER = re.compile(
    r"(?:\(\d{3}\)[\s.\-]*\d[\d ().\-]{4,}"
    r"|(?<![\w])(?:(?<=\()(?!\d{3}\))|(?<!\())\+?\d[\d ().\-]{7,})\d(?![\w])"
)
_LATER = re.compile(r"\b(?:after|afterwards?|later|then|following|subsequently)\b", re.I)
_EARLIER = re.compile(r"\b(?:before|earlier|prior|previously)\b", re.I)
_QUOTES = re.compile(r"\"([^\"]+)\"|“([^”]+)”")


def far(seconds: float) -> str:
    """ "5 min", "3 h 5 min", "2 days 4 h"."""
    s = round(abs(seconds))
    if s < 60:
        return f"{s} s"
    d, rest = divmod(s, 86400)
    h, m = rest // 3600, rest % 3600 // 60
    parts = [f"{d} day{'' if d == 1 else 's'}" if d else "", f"{h} h" if h else ""]
    return " ".join(x for x in [*parts, f"{m} min" if m and not d else ""] if x)


def _at(f: Fact) -> str:
    """Where a sentence holds a record's time: each page writes it in its own form."""
    return f"\ufdd6{f.id}\ufdd7"


@dataclass(eq=False)
class Beside:
    """A record beside a stated time: how many seconds before (-) or after it."""

    fact: Fact
    off: float | None  # None when it has no usable time or its phone has no zone
    near: bool = False
    clash: bool = False  # the document puts it on the other side
    printed: tuple[str, ...] = ()  # the note on the clock the source printed


@dataclass(eq=False)
class Tied:
    words: str
    quote: bool  # quoted words, else a call's number
    order: str  # at, after, before, sequence
    shown: list[Beside]
    total: int

    @property
    def ok(self) -> bool:
        return any(x.near for x in self.shown)


@dataclass(eq=False)
class Row:
    said: Said
    status: str = ""
    summary: str = ""
    tied: list[Tied] = field(default_factory=list)
    around: list[Beside] = field(default_factory=list)
    around_total: int = 0
    held: dict[tuple[str, str], int] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)
    printed: set[str] = field(default_factory=set)  # records whose printed clock a note names
    at: datetime | None = None


FLAGGED = ("Differs", "Order differs", "Weekday differs")
STATUSES = (*FLAGGED, "Matches", "No record tied", "Not compared")


def moved(import_: dict) -> bool:
    """Whether the import found that the phone changed zone."""
    return ((import_.get("leapp") or {}).get("device") or {}).get("zone_spans") is not None


def _unplaced(facts: Facts, words: CaseWords) -> list[str]:
    """The notes that name the phones with no zone, and those that changed zone (#336)."""
    none, more = [], []
    for sid in sorted(k for k, s in facts.sources.items() if s.kind != "govdoc"):
        if facts.zone_names.get(sid) is None:
            phone = facts.phone_of.get(sid)
            name = (phone and phone.label) or facts.sources[sid].file
            (more if moved(words.coverage.get(sid, {})) else none).append(name)
    out = []
    if none:
        does, its = ("does", "its") if len(none) == 1 else ("do", "their")
        out.append(
            f"{', '.join(none)} {does} not state {its} time zone, so {its} records are not"
            " compared here."
        )
    if more:
        its = "its" if len(more) == 1 else "their"
        out.append(
            f"{', '.join(more)} recorded more than one time zone or a change of zone, so {its}"
            f" times are not placed in one zone and {its} records are not compared here."
        )
    return out


class CaseTimeline:
    def __init__(self, facts: Facts, words: CaseWords, counts: Counts, tolerance: int) -> None:
        self.facts, self.counts, self.minutes = facts, counts, tolerance
        self.pad = timedelta(minutes=tolerance)
        self.said = read_times(words)
        self.text = {p.id: p.whole for p in words.paragraphs.values()}
        zones = {facts.zone_names.get(s.id) for s in facts.sources.values() if s.kind != "govdoc"}
        self.shared = next(iter(zones)) if len(zones) == 1 else None
        self.names = {
            _name(v)
            for sql in (
                "SELECT name FROM contacts",
                "SELECT display_name FROM accounts",
                "SELECT identifier FROM accounts",
                "SELECT title FROM threads",
                "SELECT name FROM persons",
                "SELECT alias FROM person_aliases",
            )
            for (v,) in facts.db.execute(sql)
            if v
        }
        self.unplaced = _unplaced(facts, words)
        tied = self._tie()
        self.rows = [self._row(s, tied.get(s.id, [])) for s in self.said]
        end = datetime.max.replace(tzinfo=UTC)
        place = {s.id: k for k, s in enumerate(self.said)}
        self.rows.sort(key=lambda r: (r.at is None, r.at or end, place[r.said.id]))

    # ---- one record beside one time

    def zone_of(self, f: Fact) -> str | None:
        return self.facts.zone_names.get(f.source)

    def beside(self, s: Said, f: Fact, order: str = "at") -> Beside:
        zone = s.zone or self.zone_of(f)
        if f.utc is None or zone is None:
            return Beside(f, None)
        a, b = s.utc(zone)
        off = _off(f.utc, a, b)
        near = abs(off) <= self.pad.total_seconds()
        out = Beside(f, off, near, printed=self._printed(s, f, near))
        if order == "after":
            out.clash = a is not None and f.utc < a - self.pad
        elif order == "before":
            out.clash = b is not None and f.utc >= b + self.pad
        return out

    def _printed(self, s: Said, f: Fact, near: bool) -> tuple[str, ...]:
        """The note on a record whose source printed another clock than the phone's own."""
        z, minutes = self.facts.zone(f), self.facts.offsets.get(f.id)
        if s.zone or z is None or minutes is None or f.utc is None:
            return ()
        shift = timedelta(minutes=minutes)
        if f.utc.astimezone(z).utcoffset() == shift:
            return ()
        wall = (f.utc + shift).replace(tzinfo=None)
        close = abs(_off(wall, s.start, s.end)) <= self.pad.total_seconds()
        sign = "-" if minutes < 0 else "+"
        h, m = divmod(abs(minutes), 60)
        raw = f"{f.raw}{f.seconds_note}" if f.raw else f"{wall:%Y-%m-%d %H:%M:%S}"
        if not near and close:
            return (
                f"The stated time agrees with the clock the report printed ({raw}, UTC{sign}"
                f"{h:02d}:{m:02d}), not with the phone's own zone ({self.zone_of(f)}).",
            )
        if near and not close:
            return (
                f"The report printed {raw} (UTC{sign}{h:02d}:{m:02d}); in the phone's own zone"
                f" ({self.zone_of(f)}) it is {_at(f)}.",
            )
        return ()

    # ---- the records a sentence names

    def _tie(self) -> dict[str, list[Tied]]:
        out: dict[str, list[Tied]] = defaultdict(list)
        by: dict[tuple[str, int], list[Said]] = defaultdict(list)
        for s in self.said:
            if s.compared:
                by[s.paragraph, s.sentence[0]].append(s)
        for (pid, a), group in by.items():
            text = self.text[pid]
            b = group[0].sentence[1]
            quoted = [(m.start(1 if m[1] is not None else 2), m) for m in _QUOTES.finditer(text)]
            for i, m in quoted:
                words = " ".join((m[1] if m[1] is not None else m[2]).split())
                if a <= i < b and len(words.split()) > 1 and _name(words) not in self.names:
                    rx = re.compile(rf"(?<!\w){re.escape(words)}(?!\w)")
                    found = [
                        r.id for r in self.counts.messages if words in r.text and rx.search(r.text)
                    ]
                    self._add(out, group, i, text, words, True, found)
            if not _CALLED.search(text[a:b]):
                continue
            for m in _NUMBER.finditer(text, a, b):
                digits = re.sub(r"\D", "", m[0])
                if len(digits) < 10 or any(i <= m.start() < q.end() - 1 for i, q in quoted):
                    continue
                found = [
                    r.id
                    for r in self.counts.recs.values()
                    if any(p.endswith(digits[-10:]) for p in r.parties)
                ]
                self._add(out, group, m.start(), text, " ".join(m[0].split()), False, found)
        return out

    def _add(self, out: dict[str, list[Tied]], group: list[Said], i: int, text: str,
             words: str, quote: bool, found: list[str]) -> None:  # fmt: skip
        s = min(group, key=lambda s: min(abs(i - s.a), abs(i - s.b)))
        between = text[min(s.b, i) : max(s.b, i)]
        later, earlier = bool(_LATER.search(between)), bool(_EARLIER.search(between))
        order = "sequence" if later else "at"
        if later != earlier:
            order = "after" if later == (i > s.a) else "before"
        near = [self.beside(s, self.facts.recs[x], order) for x in found]
        near.sort(key=lambda x: (x.off is None, abs(x.off or 0), x.fact.source, x.fact.id))
        out[s.id].append(Tied(words, quote, order, near[:NEAREST], len(found)))

    # ---- one row

    def _row(self, s: Said, tied: list[Tied]) -> Row:
        row = Row(s, tied=tied)
        if s.weekday:
            day, d = s.weekday
            right = DAYS[d.weekday()]
            row.notes.append(
                f"The document calls {d:%B} {d.day}, {d.year} a {day}; "
                + ("the calendar agrees." if right == day else f"it was a {right}.")
            )
        if s.on_or_about:
            row.notes.append('The document says "on or about"; it is compared as that day.')
        if s.about:
            row.notes.append(
                "The document gives an approximate time; it is read as 8 minutes either side."
            )
        if not s.compared:
            row.status, row.summary = "Not compared", f"Not compared: {s.why}."
            return row
        if s.kind == "open":
            row.notes.append("One end of this range is open; only the stated end is compared.")
        a, b = s.utc(self.shared or "UTC")
        row.at = a or b
        self._judge(row)
        if row.status == "No record tied":
            self._loose(row)
        for x in (x for t in tied for x in t.shown if x.printed):
            row.printed.add(x.fact.id)
            row.notes += [n for n in x.printed if n not in row.notes]
        if s.zone is None:  # else the phones' own zones do not matter
            row.notes += self.unplaced
        return row

    def _judge(self, row: Row) -> None:
        tol = f"{self.minutes} min"
        at = [t for t in row.tied if t.order == "at"]
        wrong = [t for t in at if t.total and not t.ok and any(x.off is not None for x in t.shown)]
        clash = [(t, x) for t in row.tied for x in t.shown if x.clash]
        if wrong:
            t = wrong[0]
            x = next(x for x in t.shown if x.off is not None)
            row.status = "Differs"
            row.summary = (
                f"No record the sentence names is within {tol} of the stated time. The nearest,"
                f" {_named(t)}, is {_side(x)} it ({_at(x.fact)})."
            )
        elif clash:
            t, x = clash[0]
            row.status = "Order differs"
            row.summary = (
                f"The document places {_named(t)} {'after' if t.order == 'after' else 'before'}"
                f" the stated time; the record is {_side(x)} it ({_at(x.fact)})."
            )
        elif row.said.weekday_wrong:
            row.status, row.summary = "Weekday differs", row.notes[0]
        elif any(t.ok for t in at) or (row.tied and not at and any(t.total for t in row.tied)):
            row.status = "Matches"
            row.summary = f"Records the sentence names are at the stated time (within {tol})."
            if all(t.order != "at" for t in row.tied if t.total):
                row.summary = "The records the sentence names are in the order it states."
        else:
            row.status = "No record tied"
            kinds = {t.quote for t in row.tied}
            if not row.tied:
                row.summary = (
                    "The sentence names no quoted words or call number to tie a record to it."
                )
            elif any(t.total for t in row.tied):
                row.summary = "The records the sentence names have no usable time or phone zone."
            else:
                row.summary = {
                    (True,): "No message holds the quoted words verbatim.",
                    (False,): "No call in the case has this number.",
                }.get(
                    tuple(kinds),
                    "No message holds the quoted words verbatim, and no call has the number.",
                )

    def _loose(self, row: Row) -> None:
        """With nothing tied: the records around a moment, or how many a day or a range holds."""
        s = row.said
        zones = {s.zone} if s.zone else set(self.facts.zone_names.values())
        if s.kind == "moment":
            near = {}
            for z in zones:
                a, b = s.utc(z or "UTC")
                for r in self.counts.between(a and a - self.pad, b and b + self.pad):
                    x = self.beside(s, self.facts.recs[r.id])
                    if x.near:
                        near[r.id] = x
            row.around = sorted(
                near.values(), key=lambda x: (abs(x.off or 0), x.fact.source, x.fact.id)
            )
            k = row.around_total = len(row.around)
            row.around = row.around[:AROUND]
            row.summary += (
                f" The phones hold {k} record{'' if k == 1 else 's'} within {self.minutes} min of"
                " it."
            )
            return
        held: Counter[tuple[str, str]] = Counter()
        for z in zones:
            a, b = s.utc(z or "UTC")
            for r in self.counts.between(a, b):
                if (s.zone or self.facts.zone_names.get(r.source)) == z and r.at != b:
                    held[self.phone(r.source), CALLS if r.call else r.app] += 1
        row.held = dict(sorted(held.items()))

    def phone(self, source: str) -> str:
        """A phone as these pages name it: its file, then what the report called it."""
        file, p = self.facts.file(source), self.facts.phone_of.get(source)
        return file if p is None or p.label in ("", file) else f"{file}, {p.label}"

    def read_as(self, s: Said) -> str:
        zone = s.zone or self.shared
        if zone is None or not s.compared:
            return ""

        def span(*ts: datetime | None) -> str:
            return " to ".join(f"{t:%Y-%m-%d %H:%M}" if t else "open" for t in ts)

        return (
            f"Read as {span(s.start, s.end)} {zone} ({span(*s.utc(zone))} UTC); the end is"
            " exclusive."
        )

    def in_stretch(self, a: datetime, b: datetime, source: str) -> list[Said]:
        """The stated times that overlap a stretch of one phone's clock."""
        out = []
        for s in self.said:
            zone = s.zone or self.facts.zone_names.get(source)
            if not s.compared or zone is None:
                continue
            t0, t1 = s.utc(zone)
            if (t0 is None or t0 < b) and (t1 is None or t1 > a):
                out.append(s)
        return out


def _off(t: datetime, a: datetime | None, b: datetime | None) -> float:
    if a is not None and t < a:
        return (t - a).total_seconds()
    if b is not None and t >= b:
        return (t - b).total_seconds()
    return 0.0


def _side(x: Beside) -> str:
    return f"{far(x.off or 0)} {'before' if (x.off or 0) < 0 else 'after'}"


def _named(t: Tied) -> str:
    return f'the message "{t.words}"' if t.quote else f"the call with {t.words}"


def _name(text: str) -> str:
    return " ".join(text.split()).casefold()
