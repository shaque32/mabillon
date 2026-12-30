"""The Gaps page, read whole: every quiet stretch the stored times give, longest first, what stands
at each end of it, what the phone and the others hold meanwhile, the claims and dates it touches,
and the chart of all records, bar by bar.

Part of the citation tracer (trace_citations.py); imports nothing from core/ or ui/ on purpose.
"""

from __future__ import annotations

import re
from collections import Counter
from datetime import UTC, date, datetime, timedelta
from functools import cached_property
from urllib.parse import quote as as_link
from zoneinfo import ZoneInfo

from eval.fidelity.case_facts import CALLS, LONG_MONTHS, Fact
from eval.fidelity.case_people import counted, listed
from eval.fidelity.case_timeline import far, moved, unread
from eval.fidelity.check_counts import AT_LEAST, Stretch
from eval.fidelity.doc_times import Said, document_zones, in_zone, times_in, years_of
from eval.fidelity.page_tree import Node
from eval.fidelity.read_words import PageReader, rule

WEEK = timedelta(days=7)  # a date is about a stretch when it says when to within a week
SHOWN, TALKS_SHOWN = 20, 6  # rows in view before the rest of their group folds
UNITS = 120  # the days a chart shows one by one; a longer one is by week
WIDE, BAR, TALL = 12, 8, 34  # the chart: one day's width, its bar's, and the highest bar
OWN_UNIT = ("SMS", "MMS", "RCS", "SMS/MMS")  # apps whose name is what one message is called
NO_DATE = "a time of day with no date beside it"
TITLE = "Gaps in the records"
COUNSEL = (
    "For the defense lawyer to review before any of it is sent: the words show which days the"
    " defense is looking at. Click them to select them all, then copy. Mabillon sends nothing."
)


def day_said(d: date, year: bool = False) -> str:
    return f"{LONG_MONTHS[d.month - 1]} {d.day}" + (f", {d.year}" if year else "")


def clock(t: datetime, seconds: bool = False) -> str:
    half = "AM" if t.hour < 12 else "PM"
    return f"{t.hour % 12 or 12}:{t:%M}{f':{t:%S}' if seconds else ''} {half}"


def long(hours: int) -> str:
    return counted(hours // 24, "day") if hours % 24 == 0 else counted(hours, "hour")


def holds(app: str, n: int, other: str = "") -> str:
    """ "33 SMS", "1 Telegram message", "4 calls", "3 from Native Messages"."""
    if app == CALLS:
        return counted(n, "call")
    if app.upper() in OWN_UNIT:
        return f"{n:,}{other} {app}"
    if app.lower().endswith(("message", "messages")):
        return f"{n:,}{other} from {app}"
    return f"{n:,}{other} {app} message{'' if n == 1 else 's'}"


class Gaps:
    """What the page is drawn from, worked out from the stored records."""

    def __init__(self, r: PageReader) -> None:
        self.r, self.f = r, r.facts
        self.phones = sorted(s.id for s in r.facts.sources.values() if s.kind != "govdoc")
        self.series = r.quotes.counts.series()
        dated = r.quotes.counts.usable
        self.timed = [
            f
            for f in self.f.recs.values()
            if f.kind in ("message", "call") and dated(f.source, f.utc)
        ]
        days = [self.local(f).year for f in self.timed]
        self.years = bool(days) and self._year(min) != self._year(max)
        self.docs = len(r.words.docs)
        self.doc = "the documents name" if self.docs > 1 else "the document names"
        self.names = self._names()
        place = {s: k for k, s in enumerate(self.phones)}
        self.all = sorted(
            r.quotes.counts.stretches(r.hours),
            key=lambda g: (-(g.end - g.start).total_seconds(), place[g.source], g.start),
        )
        self.listed = [g for g in self.all if g.scope != "thread"]
        self.talks = [g for g in self.all if g.scope == "thread"]
        self.apps = {
            s: {
                app or "": [x.at for x in rs if x.at]
                for (of, scope, app, _), rs in self.series.items()
                if of == s and scope == "app" and any(x.at for x in rs)
            }
            for s in self.phones
        }

    def _year(self, which: object) -> int:
        return self.local(which(self.timed, key=lambda f: (f.utc, f.id))).year  # type: ignore[operator]

    def zone(self, source: str) -> ZoneInfo | None:
        return self.f.zones.get(source)

    def local(self, f: Fact) -> datetime:
        assert f.utc is not None  # noqa: S101 - a stretch lies between two records with a time
        return f.utc.astimezone(self.zone(f.source) or UTC)

    def _names(self) -> dict[str, str]:
        """Each phone by its label, without a model number; two alike with their files."""
        out = {}
        for s in self.phones:
            label = self.label(s)
            m = re.fullmatch(r"(.*) \([^()]*\d[^()]*\)", label)
            out[s] = m[1] if m else label
        seen = Counter(out.values())
        return {
            s: n if seen[n] == 1 or n == self.f.file(s) else f"{n}, {self.f.file(s)}"
            for s, n in out.items()
        }

    def label(self, source: str) -> str:
        p = self.f.phone_of.get(source)
        return (p.label if p else "") or self.f.file(source)

    def named_file(self, source: str) -> str:
        file, label = self.f.file(source), self.label(source)
        return file if file == label else f"{file} from {label}"

    # ---- the dates it touches

    @cached_property
    def dated(self) -> dict[str, list[Said]]:
        """The claims whose own words give a time to within a week, and those times."""
        w = self.r.words
        by_doc: dict[str, set[int]] = {}
        for p in w.paragraphs.values():
            by_doc.setdefault(p.doc, set()).update(years_of(p.whole))
        zones = document_zones(w)
        out = {}
        for i in w.order:
            c = w.claims[i]
            p = w.paragraphs[c.paragraph]
            found = times_in(i, c.text, years_of(p.whole) or by_doc[p.doc])
            found = in_zone(found, zones[p.doc])
            if near := [s for s in found if to_a_week(s)]:
                out[i] = near
        return out

    def claims(self, g: Stretch) -> list[str]:
        t = self.r.timeline
        return [i for i, said in self.dated.items() if t.within(said, g.start, g.end, g.source)]

    def stated(self, g: Stretch) -> list[Said]:
        return self.r.timeline.in_stretch(g.start, g.end, g.source)

    def kind(self, g: Stretch) -> str:
        if self.claims(g) or any(to_a_week(s) for s in self.stated(g)):
            return "named"
        return "other" if self.r.timeline.placed.get(g.source) else "unmatched"

    # ---- what else there is

    def held(self, g: Stretch) -> dict[str, int]:
        """What the phone holds in a stretch, app by app, the call log last."""
        n: Counter[str] = Counter()
        for x in self.r.quotes.counts.between(g.start, g.end, closed=False):
            if x.source == g.source:
                n[CALLS if x.call else x.app] += 1
        return dict(sorted(n.items(), key=lambda x: (x[0] == CALLS, -x[1], x[0])))

    def elsewhere(self, g: Stretch) -> str:
        n = Counter(
            x.source
            for x in self.r.quotes.counts.between(g.start, g.end, closed=False)
            if x.source != g.source
        )
        each = [
            f"{self.names[s]} holds {counted(n[s], 'message or call', 'messages and calls')}"
            for s in self.phones
            if n[s]
        ]
        return f"In the same time {listed(each)}." if each else ""

    def untimed(self, g: Stretch) -> int:
        return sum(x.at is None for x in self.series[g.source, g.scope, g.app, g.thread])


def to_a_week(s: Said) -> bool:
    return bool(s.compared and s.start and s.end and s.end - s.start <= WEEK)


def days(a: datetime, b: datetime, years: bool) -> str:
    """ "March 19 to 24", "February 26 to March 2, 2026"."""
    if a.date() == b.date():
        return day_said(a, years)
    if a.year != b.year:
        return f"{day_said(a, True)} to {day_said(b, True)}"
    end = str(b.day) if a.month == b.month else day_said(b)
    return f"{day_said(a)} to {end}" + (f", {b.year}" if years else "")


# ---------------------------------------------------------------- the page


@rule("gaps", "title")
def _title(r: PageReader, n: Node) -> object:
    return r.same(n, f"{TITLE} · Mabillon")


@rule("gaps", "div.pg-gaps")
def _gaps(r: PageReader, n: Node) -> object:
    """The finding, the rows, the limits and the folds, in this order and no others."""
    v = Gaps(r)
    want: list[tuple[str, str | None]] = [
        ("h1", TITLE),
        ("p", _finding(v)),
        (
            "p",
            "Not found does not mean it did not happen. Mabillon does not say why a stretch is"
            " quiet.",
        ),
    ]
    want += [("section", None)] if v.listed else []
    want += [("p", x) for x in _limits(v)]
    want.append(("div", None))
    kids = [k for k in n.kids if isinstance(k, Node)]
    for k, (tag, text) in zip(kids, want, strict=False):
        if k.tag != tag:
            r.fault("wrong text", k, r.said(k), text or tag)
            r.whole(k)
        elif text is not None:
            r.same(k, text)
        elif tag == "section":
            _lists(r, k, v)
        else:
            _ends(r, k, v)
    for k in kids[len(want) :]:
        r.same(k, "")
    for tag, text in want[len(kids) :]:
        r.fault("missing text", n, "", text or tag)
    return None


def _finding(v: Gaps) -> str:
    if not v.timed:
        some = any(f.kind in ("message", "call") for f in v.f.recs.values())
        why = "in the phone files has a usable time" if some else "is in the phone files"
        return f"No gap can be worked out: no message or call {why}."
    n = len(v.listed)
    if not n:
        return f"No gap of {long(v.r.hours)} or more is listed."
    calls = sum(g.app == CALLS for g in v.listed)
    phones = sum(g.scope == "phone" for g in v.listed)
    apps = n - calls - phones
    said = f"{counted(n, 'stretch', 'stretches')} of {long(v.r.hours)} or more"
    said += " has" if n == 1 else " have"
    if n in (apps, calls, phones):
        said += {
            apps: " no messages in one app.",
            calls: " no calls.",
            phones: " no messages or calls at all.",
        }[n]
    else:
        kinds = ((apps, "in one app"), (calls, "in a call log"), (phones, "on a whole phone"))
        said += f" no records: {listed(f'{m:,} {where}' for m, where in kinds if m)}."
    return f"{said} {_on_dates(v)}" if v.docs else said


def _on_dates(v: Gaps) -> str:
    kinds = [v.kind(g) for g in v.listed]
    n, on, lost = len(kinds), kinds.count("named"), kinds.count("unmatched")
    if lost == n:
        return f"{'It' if n == 1 else 'They'} could not be matched to dates {v.doc}."
    if lost and not on:
        rest = "the other is on none" if n - lost == 1 else "the others are on none"
        return f"{lost:,} could not be matched to dates {v.doc}, and {rest} of them."
    if n == 1:
        return f"It is {'' if on else 'not '}on a date {v.doc}."
    if on in (0, n):
        return f"{'All are on dates' if on else 'None is on a date'} {v.doc}."
    said = f"{on:,} {'is on a date' if on == 1 else 'are on dates'} {v.doc}."
    return f"{said} {lost:,} could not be matched." if lost else said


def _lists(r: PageReader, n: Node, v: Gaps) -> None:
    """The rows by group: on dates the document names, on others, and those not matched."""
    groups: dict[str, list[Stretch]] = {"named": [], "other": [], "unmatched": []}
    for g in v.listed:
        groups[v.kind(g)].append(g)
    titles = {
        "named": f"On dates {v.doc}",
        "other": "On other dates",
        "unmatched": f"Not matched to dates {v.doc}",
    }
    several = bool(v.docs) and sum(bool(x) for x in groups.values()) > 1
    want: list[str | Stretch | tuple[int, list[Stretch]]] = []
    for kind, gaps in groups.items():
        if gaps:
            want += [titles[kind]] if several else []
            want += _folded(gaps, SHOWN)
    _rows(r, n, v, want)


Rows = list[str | Stretch | tuple[int, list[Stretch]]]


def _folded(gaps: list[Stretch], shown: int) -> Rows:
    """The rows in view, then those in a fold; a single one more is in view too."""
    if len(gaps) <= shown + 1:
        return [*gaps]
    return [*gaps[:shown], (len(gaps) - shown, gaps[shown:])]


def _rows(r: PageReader, box: Node, v: Gaps, want: Rows) -> None:
    kids = [k for k in box.kids if isinstance(k, Node)]
    for k, w in zip(kids, want, strict=False):
        if isinstance(w, str):
            r.same(k, w)
        elif isinstance(w, Stretch):
            _row(r, k, v, w)
        else:
            some, gaps = w
            r.hold(k, [("details.gap-more>summary", f"Show the other {some:,} gaps")])
            for inner in k.find("div", "in")[:1]:
                _rows(r, inner, v, [*gaps])
    for k in kids[len(want) :]:
        r.same(k, "")
    for w in want[len(kids) :]:
        said = f"{w.ends[0]} to {w.ends[1]}" if isinstance(w, Stretch) else str(w)
        r.fault("missing text", box, "", f"the gap {said}")


# ---------------------------------------------------------------- one gap


def _row(r: PageReader, n: Node, v: Gaps, g: Stretch) -> None:
    a, b = (r.facts.recs[i] for i in g.ends)
    ta, tb = v.local(a), v.local(b)
    when = days(ta, tb, v.years)
    name = _name(v, g)
    lasts = far((g.end - g.start).total_seconds())
    parts = [
        f"{' '.join(name)} {when} {lasts}",
        f"Record Time From Message {_end(v, 'Last before', a)} {_end(v, 'First after', b)}",
        _same_days(v, g),
        _untimed(v, g),
        _dates(v, g),
        _opens(a, b),
        _ask(v, g, ", ".join([*name, when])),
        _values(v, g, a, b),
    ]
    r.same(n, " ".join(parts))
    talks = [f"/selection/context?id={as_link(f.id, safe='')}" for f in (a, b)
             if f.kind == "message"]  # fmt: skip
    want = [f"/claim?id={i}" for i in v.claims(g)]
    dates = _places(v, g)
    stated = {(s.where, s.words): s for s in reversed(v.stated(g))}
    want += [] if want else [f"/timeline#{s.id}" for s in dates]
    want += talks[:1] if len({a.thread, b.thread}) == 1 else talks
    want += talks + [f"/timeline#{s.id}" for s in reversed(stated.values())]
    have = [x.attrs.get("href", "") for x in n.find("a")]
    if have != want:
        r.fault("wrong text", n, " ".join(have), " ".join(want))


def _name(v: Gaps, g: Stretch) -> list[str]:
    phone = v.names[g.source]
    if g.scope == "thread":
        return [v.f.threads[g.thread or ""][1] or "(untitled)", f"{g.app}, {phone}"]
    return [f"{'All messages and calls' if g.scope == 'phone' else g.app}, {phone}"]


def _none(v: Gaps, g: Stretch) -> str:
    if g.scope == "phone":
        return "messages or calls of any kind"
    if g.app == CALLS:
        return "calls"
    if g.scope == "app":
        return f"{g.app} messages"
    return f"messages in the {g.app} conversation “{_name(v, g)[0]}”"


def _end(v: Gaps, which: str, f: Fact) -> str:
    t = v.local(f)
    when = f"{day_said(t, v.years)}, {clock(t)}" + ("" if v.zone(f.source) else " UTC")
    if f.kind == "call":
        return f"{which} {when} {v.f.said(f)}"
    who = _sender(v, f)[0]
    return f"{which} {when} {who} {f.words.strip() or '(no text)'}"


def _sender(v: Gaps, f: Fact) -> tuple[str, str]:
    """Who sent a message: in the row, and in full among the values."""
    title = v.f.db.execute("SELECT title FROM threads WHERE id = ?", (f.thread,)).fetchone()[0]
    mine = f.own or (not f.ident and f.direction == "outgoing")
    known = f.shown_as or (f.name if f.name and f.name == title else "") or f.ident
    more = [f"shown as {f.shown_as}"] if f.shown_as else []
    more += [f"account name {f.name}"] if f.name else []
    if mine:
        more.append("this phone")
    elif f.direction != "incoming":
        way = f.direction
        more.append(way if way == "outgoing" else f"direction {way}")
    return (
        "This phone" if mine else known or "Sender not known",
        (f.ident or "account not known") + (f" ({', '.join(more)})" if more else ""),
    )


def _same_days(v: Gaps, g: Stretch) -> str:
    day = (g.end - g.start).total_seconds() >= 24 * 3600
    when = f"In the same {'days' if day else 'hours'} this phone's file holds"
    if g.scope == "phone":
        return f"{when} no message or call. {v.elsewhere(g)}"
    found = v.held(g)
    if not found:
        return f"{when} no other message or call."
    inside = g.app if g.scope == "thread" else None
    each = [holds(app, n, " other" if app == inside else "") for app, n in found.items()]
    if inside is not None and inside not in found:
        each.append(f"no other {inside}{'' if inside.upper() in OWN_UNIT else ' message'}")
    return f"{when} {listed(each)}."


def _untimed(v: Gaps, g: Stretch) -> str:
    n = v.untimed(g)
    if not n:
        return ""
    where = {"phone": "on this phone", "app": "in this app", "thread": "in this conversation"}
    what = "in the call log" if g.app == CALLS else where[g.scope]
    have = "has" if n == 1 else "have"
    return f"{counted(n, 'record')} {what} {have} no usable time and could fall in this gap."


def _places(v: Gaps, g: Stretch) -> list[Said]:
    """The first time each paragraph gives, when no claim is about the days."""
    out: dict[str, Said] = {}
    for s in v.stated(g):
        if to_a_week(s):
            out.setdefault(s.where, s)
    return list(out.values())


def _dates(v: Gaps, g: Stretch) -> str:
    claims = v.claims(g)
    if claims:
        return f"Claim{'' if len(claims) == 1 else 's'} about these dates: {', '.join(claims)}"
    places = "; ".join(s.where for s in _places(v, g))
    return f"The document names these dates: {places}" if places else ""


def _opens(a: Fact, b: Fact) -> str:
    ends = [f for f in (a, b) if f.kind == "message"]
    if not ends:
        return ""
    if len({f.thread for f in ends}) == 1:
        return "Read the conversation"
    return "Read the conversation before and the one after"


def _ask(v: Gaps, g: Stretch, which: str) -> str:
    """The draft words that ask about the gap."""
    a, b = (v.local(v.f.recs[i]) for i in g.ends)
    none, held = _none(v, g), v.f.sources[g.source].fidelity
    what, asks = {
        "curated_report": (
            "report",
            f"whether the extraction it was made from holds {none} for that time, and which"
            " filters, date ranges, tags or categories were used to choose the report's records",
        ),
        "full_extraction": (
            "extraction",
            "whether the tool found data for that time that it could not read, and whether any"
            " record was left out of this file",
        ),
    }.get(
        held,
        (
            "file",
            "whether this file holds everything in the extraction, and whether the extraction"
            f" holds {none} for that time",
        ),
    )
    timed = " with a usable time" if v.untimed(g) else ""
    zone = v.f.zone_names.get(g.source) or "UTC"
    return (
        f"Words that ask about this gap: {which} The {what} {v.named_file(g.source)} holds no"
        f" {none}{timed} between {day_said(a, True)}, {clock(a, True)} and {day_said(b, True)},"
        f" {clock(b, True)} ({zone}). The defense asks {asks}. {COUNSEL}"
    )


def _values(v: Gaps, g: Stretch, a: Fact, b: Fact) -> str:
    """Each end as stored and as printed, then the pace and what was searched."""
    ta, tb = v.local(a), v.local(b)
    za, zb = (t.tzname() if v.zone(g.source) else "UTC" for t in (ta, tb))
    start = clock(ta, True) + ("" if za == zb else f" {za}")
    out = [f"{_in_file(v, a, b)}: {start} to {clock(tb, True)} {zb} Last before First after"]
    for name, cell in (
        ("Place in the file", lambda f: _place(v, f)),
        ("Phone's time", lambda f: _when(v, f)),
        ("UTC", lambda f: f"{f.utc:%Y-%m-%d %H:%M:%S}"),
        ("As printed", lambda f: f"{f.raw or ''}{f.seconds_note}"),
        ("From", lambda f: _sender(v, f)[1] if f.kind == "message" else ""),
        ("Record id", lambda f: f.id),
    ):
        one, two = cell(a), cell(b)
        if one or two:
            out.append(f"{name} {one} {two}")
    none = _none(v, g)
    if g.scope == "phone" or g.scope == "thread" or g.app == CALLS:
        none = none[:1].upper() + none[1:]
    out.append(
        f"Usual pace {g.per_day:.1f} a day between the first and the last record, so about"
        f" {g.expected:.0f} would fall in a stretch this long. That is a rate, not a count of"
        f" missing records. Searched {none} in {v.f.file(g.source)},"
        f" {covers(v.f.sources[g.source].fidelity)}."
    )
    if len(v.phones) > 1:
        out.append(
            f"Other phones {v.elsewhere(g) or 'No other phone holds a record in the same time.'}"
        )
        out += [
            f"{v.names[x.source]} has the same gap, between the same two messages."
            for x in v.listed
            if _alike(v, g, x)
        ]
    said = Counter((s.where, s.words) for s in v.stated(g))
    if said:
        out.append("The document Its dates and times that touch this gap:")
    for (where, words), n in said.items():
        again = "" if n == 1 else " (given twice)" if n == 2 else f" (given {n:,} times)"
        out.append(f"{where}: {words}{again}")
    out.append(
        "How it is known The two records are read straight from the file (observed). The gap"
        " between them is worked out by code from their stored times (derived):"
        f" {far((g.end - g.start).total_seconds())}."
    )
    return " ".join(out)


def _sheet(v: Gaps, f: Fact) -> tuple[str, str] | None:
    m = re.fullmatch(r"(.+)!(\d+)", f.locator)
    return (m[1], m[2]) if m and v.f.sources[f.source].kind == "cellebrite_excel" else None


def _in_file(v: Gaps, a: Fact, b: Fact) -> str:
    file, x, y = v.f.file(a.source), _sheet(v, a), _sheet(v, b)
    if x is None or y is None:
        return file
    if x[0] == y[0]:
        return f"{file}, rows {x[1]} and {y[1]}"
    return f"{file}, {x[0]} row {x[1]} and {y[0]} row {y[1]}"


def _place(v: Gaps, f: Fact) -> str:
    s = _sheet(v, f)
    return f"{s[0]} sheet, Excel row {s[1]}" if s else f.locator


def _when(v: Gaps, f: Fact) -> str:
    return v.f.clock(f) + ("" if v.zone(f.source) else " (phone zone unknown)")


def _alike(v: Gaps, g: Stretch, x: Stretch) -> bool:
    """Another phone's file has the same app quiet between copies of the same two messages."""
    return (
        g.scope == x.scope == "app"
        and g.app == x.app
        and all(
            v.r.quotes.copies(v.f.recs[i], v.f.recs[k]) for i, k in zip(g.ends, x.ends, strict=True)
        )
    )


def covers(fidelity: str, n: int = 1, untested: bool = False) -> str:
    """What a file covers, or what n files of one kind do."""
    form = " in an untested export format" if n == 1 else " in untested export formats"
    form, all_ = form if untested else "", "both" if n == 2 else "all"
    one, many = {
        "curated_report": (
            f"a curated report{form}, which holds only the records its maker chose",
            f"{all_} curated reports{form}, which hold only the records their makers chose",
        ),
        "full_extraction": (
            f"a full extraction{form}, which holds what the tool could read from the phone",
            f"{all_} full extractions{form}, which hold what the tool could read from the phones",
        ),
    }.get(
        fidelity,
        (
            f"a file{form} that does not say whether it holds the full extraction",
            f"{all_} files{form} that do not say whether they hold the full extraction",
        ),
    )
    return one if n == 1 else many


# ---------------------------------------------------------------- the limits under the rows


def _limits(v: Gaps) -> list[str]:
    out = []
    if v.timed and not v.listed:
        out.append(f"That does not mean the files are complete.{_longest(v)}")
    out.append(_coverage(v))
    if not v.docs:
        out.append(
            "Once the government's document is added on Set up and run, the gaps on dates it names"
            " come first."
        )
    out += _no_time(v)
    out += _no_zone(v)
    unread = [s for s in v.r.timeline.said if not s.compared and s.why != NO_DATE]
    if unread:
        one = len(unread) == 1
        out.append(
            f"{counted(len(unread), 'date')} in the document could not be read to one day, so"
            f" {'it is' if one else 'they are'} matched to no gap: see {'it' if one else 'them'} on"
            " the Timeline."
        )
    return out


def _longest(v: Gaps) -> str:
    """The longest stretch a shorter setting would list in one app."""
    best: tuple[timedelta, str, str, datetime, datetime] | None = None
    for s in v.phones:
        for app, at in v.apps[s].items():
            pace = _pace(at) or 0
            for a, b in zip(at, at[1:], strict=False):
                if (best is None or b - a > best[0]) and pace * (
                    (b - a) / timedelta(1)
                ) >= AT_LEAST:
                    best = (b - a, s, app, a, b)
    if best is None:
        return ""
    lasts, s, app, a, b = best
    z = v.zone(s) or UTC
    return (
        f" The longest is {far(lasts.total_seconds())}: {'calls' if app == CALLS else app} on"
        f" {v.names[s]}, {days(a.astimezone(z), b.astimezone(z), v.years)}."
    )


def _pace(at: list[datetime]) -> float | None:
    span = (at[-1] - at[0]).total_seconds()
    return (len(at) - 1) / span * 86400 if span > 0 else None


def _coverage(v: Gaps) -> str:
    kinds: dict[str, list[str]] = {"curated_report": [], "unknown": [], "full_extraction": []}
    for s in v.phones:
        kinds.get(v.f.sources[s].fidelity, kinds["unknown"]).append(s)
    mixed = sum(bool(x) for x in kinds.values()) > 1
    said = [_covered(v, kind, files, mixed) for kind, files in kinds.items() if files]
    asked = len(v.phones) - len(kinds["full_extraction"])
    if asked:
        said.append(
            f"The full extraction{'' if asked == 1 else 's'} would show it: open the request"
            " letter."
        )
    return " ".join(said)


def _covered(v: Gaps, kind: str, files: list[str], named: bool) -> str:
    n, here = len(files), ""
    if named:
        who = listed(v.f.file(s) for s in files)
        here = " in it" if n == 1 else " in them"
    elif kind == "unknown" and n > 1:
        who = "Neither phone file" if n == 2 else f"None of the {n:,} phone files"
        return (
            f"{who} says whether it holds the full extraction, so a gap may only be what a file"
            " leaves out."
        )
    else:
        who = {1: "The phone file", 2: "Both phone files"}.get(n, f"All {n:,} phone files")
    one, many = {
        "curated_report": (
            f"is a curated report, so a gap{here} may only be what its maker left out",
            f"are curated reports, so a gap{here} may only be what their makers left out",
        ),
        "unknown": (
            f"does not say whether it holds the full extraction, so a gap{here} may only be what"
            " it leaves out",
            f"do not say whether they hold the full extraction, so a gap{here} may only be what"
            " they leave out",
        ),
        "full_extraction": (
            "is a full extraction: it holds what the tool could read from the phone, which may not"
            " be all the phone ever held",
            "are full extractions: they hold what the tool could read from the phones, which may"
            " not be all the phones ever held",
        ),
    }[kind]
    return f"{who} {one if n == 1 else many}."


def _no_time(v: Gaps) -> list[str]:
    out = []
    for s in v.phones:
        quiet = {g.app for g in v.listed if g.source == s}
        n = {
            app or "": sum(x.at is None for x in rs)
            for (of, scope, app, _), rs in v.series.items()
            if of == s and scope == "app" and (app in quiet or None in quiet)
        }
        lost = sorted(((app, k) for app, k in n.items() if k), key=lambda x: (-x[1], x[0]))
        if lost:
            have = "has" if sum(k for _, k in lost) == 1 else "have"
            each = listed(holds(app, k) for app, k in lost)
            out.append(f"{each} in {v.f.file(s)} {have} no usable time and could fall in a gap.")
    return out


def _no_zone(v: Gaps) -> list[str]:
    """The phones whose times are in UTC, and those not matched to the document's dates, and
    why."""
    lost: dict[tuple[str, str], list[str]] = {}
    for s in v.phones:
        if v.r.zones.denied(s):
            lost.setdefault(("denied", ""), []).append(s)
        elif v.zone(s) is None:
            said = unread(v.f, s)
            why = ("unread", said) if said else ("none", "")
            lost.setdefault(
                ("moved", "") if moved(v.r.words.coverage.get(s, {})) else why, []
            ).append(s)
    out = []
    for (why, words), files in lost.items():
        one = len(files) == 1
        its = "its" if one else "their"
        said = {
            "moved": "recorded more than one time zone or a change of zone",
            "none": f"{'does' if one else 'do'} not state the phone's time zone",
            "unread": f"{'gives' if one else 'give'} a time zone Mabillon cannot read ({words})",
            "denied": f"{'was' if one else 'were'} in another time zone than stated, by your"
            " answer",
        }[why]
        unmatched = f"{its} gaps are not matched to dates in the document"
        if why == "denied":
            if not v.docs:
                continue
            said += f", so {unmatched}"
        else:
            said += f", so {its} times are in UTC" + (f" and {unmatched}" if v.docs else "")
        line = f"{listed(v.f.file(s) for s in files)} {said}."
        if why in ("none", "unread"):
            line += f" You can give the time zone{'' if one else 's'} on Set up and run."
        out.append(line)
    return out


# ---------------------------------------------------------------- the folds at the end


def _ends(r: PageReader, n: Node, v: Gaps) -> None:
    folds = [k for k in n.kids if isinstance(k, Node)]
    want = [*([_chart] if v.timed else []), *([_talks] if v.talks else []), _setting, _record]
    for k, read in zip(folds, want, strict=False):
        read(r, k, v)
    for k in folds[len(want) :]:
        r.same(k, "")
    for read in want[len(folds) :]:
        r.fault("missing text", n, "", (read.__doc__ or "").split(".")[0])


def _talks(r: PageReader, n: Node, v: Gaps) -> None:
    """The gaps inside single conversations."""
    k = len(v.talks)
    say = "The app has other messages in these days, but this conversation has none."
    if alone := sum(g.app not in v.held(g) for g in v.talks):
        rest = f"the app has others, except in {alone:,} of these gaps"
        rest = "nor has the rest of its app" if alone == k else rest
        say = f"This conversation has no messages in these days; {rest}."
    if k > TALKS_SHOWN + 1:
        say += " The six longest:"
    inside = "a single conversation" if k == 1 else "single conversations"
    for s, text in (
        (n.find("summary")[:1], f"{counted(k, 'gap')} inside {inside}"),
        ([x for x in n.find("p") if x.parent and x.parent.parent is n][:1], say),
    ):
        r.each(n, s, [text])
    for box in n.find("div", "gap-talks"):
        _rows(r, box, v, _folded(v.talks, TALKS_SHOWN))
    if not n.find("div", "gap-talks"):
        r.fault("missing text", n, "", "the gaps inside conversations")
    r.rest(n)


def _setting(r: PageReader, n: Node, v: Gaps) -> None:
    """The shortest gap to list."""
    r.same(
        n,
        f"Shortest gap to list: {long(r.hours)} List gaps of at least ⟦{r.hours}⟧ hours Save The"
        " report uses the same number. Saving is written to the audit log with your name. It"
        " changes no verdict.",
    )


def _app_order(v: Gaps) -> list[str]:
    """The apps in the order their records begin in the case, the call log last."""
    first: dict[str, datetime] = {}
    for by in v.apps.values():
        for app, at in by.items():
            first[app] = min(at[0], first.get(app, at[0]))
    return sorted(first, key=lambda app: (app == CALLS, first[app], app))


def _record(r: PageReader, n: Node, v: Gaps) -> None:
    """How the gaps are found and what was searched."""
    zones = {s: r.facts.zone_names.get(s) if v.zone(s) else None for s in v.phones}
    if len(set(zones.values())) > 1:
        each = listed(f"{z or 'UTC'} for {v.names[s]}" for s, z in zones.items())
        clocks = f"Times are each phone's local time: {each}."
    else:
        only = next(iter(zones.values()))
        whose = "phone's" if len(zones) == 1 else "phones'"
        clocks = f"Times are the {whose} local time, {only}." if only else "Times are in UTC."
    known = "Each gap is worked out by code from the stored times of the records (derived). "
    known += clocks
    if v.timed and not v.years:
        known += f" Every date is in {v._year(min)}."
    if any(r.facts.sources[s].kind == "cellebrite_excel" for s in v.phones):
        known += " A row number is the spreadsheet's own, not the report's # column."
    lost = sum(f.utc is None for f in r.facts.recs.values() if f.kind in ("message", "call"))
    if lost:
        have = "has no usable time and is" if lost == 1 else "have no usable time and are"
        known += f" {counted(lost, 'record')} {have} in no gap, pace or chart."
    found = (
        f"A gap is listed when it is at least {counted(r.hours, 'hour')} long and at least"
        f" {AT_LEAST} records would fall in it at the usual pace of that app, conversation or"
        " phone. The pace is an average between the first and the last record, not a count of"
        " missing ones."
    )
    for s in v.phones:
        each = [
            f"{'calls' if a == CALLS else a} {_pace(v.apps[s][a]):.1f}"
            for a in _app_order(v)
            if a in v.apps[s] and _pace(v.apps[s][a]) is not None
        ]
        if each:
            found += f" {v.names[s]}, a day: {', '.join(each)}."
    out = [known, found]
    if v.docs:
        out.append(
            f"A gap is on a date {v.doc} when a document or a claim gives a date, a time or a"
            f" period of up to {WEEK.days} days that touches it. A longer period is only given in"
            " the gap's values."
        )
    alike: dict[tuple[str, bool], list[str]] = {}
    for s in v.phones:
        alike.setdefault((r.facts.sources[s].fidelity, _new(r, s)), []).append(s)
    each = "; ".join(
        f"{listed(v.named_file(s) for s in some)}, {covers(fid, len(some), new)}"
        for (fid, new), some in alike.items()
    )
    check = " Check results against the source tool." if any(new for _, new in alike) else ""
    out.append(f"Searched: {each}.{check}")
    out.append(
        "Time before an app's first record or after its last is not counted as a gap. A gap that a"
        " whole app or a whole phone shares is listed once, for the app or the phone. The report"
        " prints the gaps above as quiet stretches, and gives only the number of those inside"
        " single conversations. No gap changes a verdict."
    )
    r.same(n, " ".join(["For the record", *out]))


def _new(r: PageReader, source: str) -> bool:
    """Whether the import said that the file's export format is untested."""
    got = r.words.coverage.get(source, {}).get("format_check") or {}
    return str(got.get("notice", "")).startswith("Untested")


# ---- the chart


def _chart(r: PageReader, n: Node, v: Gaps) -> None:
    """The chart of every day or week, bar by bar."""
    strips = {s: _strip(v, s) for s in v.phones if v.apps[s]}
    units = sorted({unit for unit, _, _ in strips.values()})
    top = {
        u: max(k for x, _, rows in strips.values() if x == u for row in rows.values() for k in row)
        for u in units
    }
    r.each(n, n.find("summary")[:1], [f"Every {' or '.join(units)} on a chart"])
    r.each(
        n,
        [x for x in n.find("p") if not x.is_a("p", "gap-ph")][:1],
        [f"Messages and calls a {' or a '.join(units)}. A shaded stretch is a gap from the list."],
    )
    heads = n.find("p", "gap-ph")
    said = [
        f"{v.names[s]}{' by week' if len(units) > 1 and unit == 'week' else ''}"
        for s, (unit, _, _) in strips.items()
    ]
    r.each(n, heads, said)
    boxes = [b for b in n.find("div", "gap-r")]
    want: list[tuple[str, str | None]] = []
    order, sources = _app_order(v), list(strips)
    for i, s in enumerate(sources):
        want += [(s, app) for app in order if app in strips[s][2]]
        nxt = sources[i + 1] if i + 1 < len(sources) else None
        if nxt is None or strips[nxt][1] != strips[s][1]:
            want.append((s, None))
    for box, (s, app) in zip(boxes, want, strict=False):
        unit, labels, rows = strips[s]
        if app is None:
            _axis(r, box, labels, unit)
        else:
            _bars(r, box, v, s, app, unit, labels, rows[app], top[unit])
    for box in boxes[len(want) :]:
        r.same(box, "")
    for s, app in want[len(boxes) :]:
        r.fault("missing text", n, "", f"the bars of {app} on {v.names[s]}")
    r.rest(n)


def _strip(v: Gaps, source: str) -> tuple[str, list[date], dict[str, list[int]]]:
    """A phone's records a day in each app, or a week when they run long."""
    z = v.zone(source) or UTC
    at = {app: [t.astimezone(z).date() for t in ts] for app, ts in v.apps[source].items()}
    lo, hi = min(d[0] for d in at.values()), max(d[-1] for d in at.values())
    days_ = (hi - lo).days + 1
    unit, step = ("day", 1) if days_ <= UNITS else ("week", 7)
    labels = [lo + timedelta(days=k) for k in range(0, days_, step)]
    rows = {}
    for app, ds in at.items():
        n = Counter((d - lo).days // step for d in ds)
        rows[app] = [n[k] for k in range(len(labels))]
    return unit, labels, rows


def _bars(r: PageReader, box: Node, v: Gaps, source: str, app: str, unit: str,
          labels: list[date], held: list[int], top: int) -> None:  # fmt: skip
    """One app's row: its gaps shaded where they lie, a bar as high as its count, and the count
    under the pointer."""
    years = labels[0].year != labels[-1].year
    step = 1 if unit == "day" else 7
    titles, at = [app], []

    def spot(f: Fact) -> float:
        t = v.local(f)
        return WIDE * ((t.date() - labels[0]).days + (t.hour * 60 + t.minute) / 1440) / step

    for g in v.listed:
        if g.source == source and (g.scope == "phone" or g.app == app):
            a, b = (r.facts.recs[i] for i in g.ends)
            when = days(v.local(a), v.local(b), v.years)
            titles.append(f"{when}, {far((g.end - g.start).total_seconds())}")
            at.append((spot(a), spot(b) - spot(a)))
    for k, n in enumerate(held):
        if n:
            of = day_said(labels[k], years)
            titles.append(f"{of if unit == 'day' else f'Week of {of}'}: {n:,}")
            at.append((WIDE * k, WIDE))
    r.same(box, " ".join(titles))
    drawn = [(float(x.attrs.get("x", -1)), float(x.attrs.get("width", -1)))
             for x in box.find("rect")]  # fmt: skip
    if len(drawn) != len(at) or any(
        abs(x - y) > 0.06 for d, w in zip(drawn, at, strict=True) for x, y in zip(d, w, strict=True)
    ):
        r.fault("wrong text", box, f"drawn at {drawn}"[:300], f"{at}"[:300])
    wide = max(BAR, WIDE * len(held) / 400)
    path = "".join(x.attrs.get("d", "") for x in box.find("path"))
    bars = re.findall(r"M([\d.\-e]+) \d+v-(\d+)h[\d.]+v\d+z", path)
    due = [
        (k * WIDE + (WIDE - wide) / 2, max(2, round(n * TALL / top)))
        for k, n in enumerate(held)
        if n
    ]
    if len(bars) != len(due) or any(
        abs(float(x) - w) > 0.01 * max(1, abs(w)) or int(h) != high
        for (x, h), (w, high) in zip(bars, due, strict=True)
    ):
        r.fault("wrong text", box, f"bars {bars}"[:300], f"{due}"[:300])


def _axis(r: PageReader, box: Node, labels: list[date], unit: str) -> None:
    """Each date under the bars stands at its day; the first one is the first day."""
    r.shell(box)
    step = 1 if unit == "day" else 7
    first, last = labels[0], labels[-1] + timedelta(days=step - 1)
    whole = (last - first).days + 1
    marks = box.find("text")
    starts = []
    for k, x in enumerate(marks):
        r.whole(x)
        said = r.said(x)
        d = _axis_day(said, first, last, k == 0)
        at = float(x.attrs.get("x", "-1").rstrip("%"))
        starts.append(at)
        if d is None:
            r.fault("wrong text", x, said, f"a day from {first} to {last}")
            continue
        due = 100 * (d - first).days / whole
        end = x.attrs.get("text-anchor")
        ok = {"start": due, "middle": due + 50 * step / whole, "end": 100.0}.get(end or "", -1)
        if abs(at - ok) > 0.06:
            r.fault("wrong text", x, f"{said} at {at}%", f"{ok:.1f}%")
    texts = {"".join(k for k in x.kids if isinstance(k, str)) for x in marks}
    if not marks or starts != sorted(starts) or len(texts) != len(marks):
        r.fault("wrong text", box, r.said(box), "the days in order, each once")


def _axis_day(said: str, first: date, last: date, opens: bool) -> date | None:
    """The day an axis names: "March 15", "March 1, 2026", "March 2026", "March" or "2026"."""
    m = re.fullmatch(rf"(?:({'|'.join(LONG_MONTHS)}))?(?: ?(\d\d?))?(?:,? ?(\d{{4}}))?", said)
    if m is None or not said:
        return None
    years = [int(m[3])] if m[3] else range(first.year, last.year + 1)
    if m[3] is None and first.year != last.year:
        return None
    for y in years:
        d = date(y, LONG_MONTHS.index(m[1]) + 1 if m[1] else 1, int(m[2]) if m[2] else 1)
        if opens and not m[2]:  # a month at the start of the chart is the month it starts in
            d = first if (d.year, d.month) == (first.year, first.month) else d
        if first <= d <= last and (not opens or d == first):
            return d
    return None
