"""The Timeline and the Gaps page, and both as the report prints them, read whole: each stated
time with its records, each quiet stretch with its two ends, and the bars of records.

Part of the citation tracer (trace_citations.py); imports nothing from core/ or ui/ on purpose.
"""

from __future__ import annotations

import re
from collections import Counter
from datetime import UTC

from eval.fidelity.case_facts import CALLS, Fact
from eval.fidelity.case_timeline import (
    ABSENT,
    APART,
    AT,
    FLAGGED,
    NEGATION,
    NOT_READ,
    OFF,
    STATUSES,
    TIMES,
    UNREAD,
    Beside,
    Row,
    Tied,
    far,
)
from eval.fidelity.check_counts import Stretch
from eval.fidelity.page_tree import Node
from eval.fidelity.read_words import GO, PageReader, bare, rule

FIDELITY = {
    "curated_report": "an examiner-curated report: it holds only what the examiner chose to"
    " include, so a quiet stretch may only reflect that choice",
    "full_extraction": "a full extraction",
    "unknown": "a source whose coverage is not known",
}
NOT_FOUND = (
    "Not found does not mean it did not happen. Mabillon does not say why a stretch is quiet."
)
TIERS = (
    "Tier: what the document states and each phone record are observed; each comparison is"
    " derived, computed by code."
)


def screen(r: PageReader) -> bool:
    return r.kind != "report"


# ---------------------------------------------------------------- the Timeline


@rule("timeline", "p.tl-summary")
def _counts(r: PageReader, n: Node) -> object:
    of = Counter(x.status for x in r.timeline.rows)
    k = len(r.timeline.rows)
    each = ", ".join(f"{s} {of[s]}" for s in STATUSES if of[s])
    return r.same(n, f"{k} {'date or time' if k == 1 else 'dates or times'}: {each}.")


@rule("timeline", "p.cited-note")
def _reading(r: PageReader, n: Node) -> object:
    seen = [x.fact for row in r.timeline.rows for x in _shown(row)]
    return r.same(n, f"{TIERS} {r.phones_note(seen)}")


@rule("timeline", "div.pg-timeline>p.muted")
def _no_rows(r: PageReader, n: Node) -> object:
    if r.timeline.rows:
        return GO
    if not r.words.docs:
        return r.same(
            n, "No date or time to show. Import the government document on Set up and run."
        )
    who = "The document states" if len(r.words.docs) == 1 else "The documents state"
    return r.same(n, f"{who} no date or time Mabillon can read.")


# under the summary, on the screen and in the report: the label says where the record is, no more
AS_WRITTEN = (
    "Mabillon compares the date as written with the record. If the date belongs to another event"
    " in the sentence, read the row yourself."
)


def summary(r: PageReader) -> str:
    """The sentence that counts the stated times by how each compares."""
    rows = r.timeline.rows
    of = Counter(x.status for x in rows)
    k = len(rows)
    s = "" if k == 1 else "s"
    compared = sum(x.said.compared and x.status not in NOT_READ for x in rows)
    out = [f"The document states {k} date{s} or time{s}; {compared} could be compared."]

    def verb(status: str, one: str, many: str) -> str:
        return f"{of[status]} {one if of[status] == 1 else many}"

    if of[OFF]:
        out.append(
            f"{verb(OFF, 'is', 'are')} not at the stated time: the record the sentence names is"
            f" more than {r.timeline.minutes} min from it."
        )
    if of["Order differs"]:
        out.append(
            f"{verb('Order differs', 'puts', 'put')} a record on the other side of the stated time."
        )
    if of[APART]:
        out.append(
            f"{verb(APART, 'names', 'name')} a record that is not at the stated time, in an order"
            " the sentence gives or with a distance it gives."
        )
    if of[UNREAD]:
        out.append(
            f"{verb(UNREAD, 'names', 'name')} a record within the stated time, in a sentence that"
            " gives a distance or an order Mabillon does not read."
        )
    if of[ABSENT]:
        out.append(
            f"{verb(ABSENT, 'speaks', 'speak')} of records that are absent; Mabillon lists the"
            " records named and does not check an absence."
        )
    if of[NEGATION]:
        out.append(
            f"{verb(NEGATION, 'names', 'name')} a record beside a negation Mabillon does not read;"
            " it says how far the record is from the stated time, and no more."
        )
    if of[TIMES]:
        out.append(
            f"{verb(TIMES, 'names', 'name')} a record beside other words about time Mabillon does"
            " not read; it says how far the record is from the stated time, and no more."
        )
    if of["Weekday differs"]:
        out.append(
            f"{verb('Weekday differs', 'names', 'name')} a weekday the calendar does not agree"
            f" with."
        )
    out.append(
        f"{verb(AT, 'is', 'are')} at the stated time, and"
        f" {verb('No record tied', 'names', 'name')} no record Mabillon can tie to it."
    )
    return " ".join(out)


@rule("timeline", "div.pg-timeline>h2")
def _section(r: PageReader, n: Node) -> object:
    want = {name: len(rows) for name, rows in _sections(r)}
    name = next((k for k in want if r.said(n).startswith(k)), "")
    return r.same(n, f"{name} {want.get(name, 0)}")


def _sections(r: PageReader) -> list[tuple[str, list[Row]]]:
    rows = r.timeline.rows
    out = [
        ("Differences", [x for x in rows if x.status in FLAGGED]),
        ("In time order", [x for x in rows if x.status not in (*FLAGGED, "Not compared")]),
        ("Not compared", [x for x in rows if x.status == "Not compared"]),
    ]
    return [(k, v) for k, v in out if v]


@rule("timeline report", "ol.tl")
def _rows(r: PageReader, n: Node) -> object:
    """Every stated time in its order, each row whole."""
    want = r.timeline.rows
    if screen(r):
        lists = r.root.find("ol", "tl")
        i = next(k for k, x in enumerate(lists) if x is n)
        sections = _sections(r)
        if n is lists[0] and len(lists) != len(sections):
            r.fault("missing text", n, f"{len(lists)} lists", f"{len(sections)} lists")
        want = sections[i][1] if i < len(sections) else []
    found = [x for x in n.kids if isinstance(x, Node)]
    for li, row in zip(found, want, strict=False):
        if li.attrs.get("id") != row.said.id:
            r.fault("wrong text", li, li.attrs.get("id", ""), row.said.id)
        if ("flag" in li.classes) != (row.status in FLAGGED):
            r.fault("wrong text", li, "marked as differing", row.status)
        kids = [x for x in li.kids if isinstance(x, Node)]
        parts = [_stated(r, row), None, _result(r, row)]
        if row.notes:
            parts.append("".join(_worded(r, x) for x in row.notes))
        for x, text in zip(kids, parts, strict=False):
            if text is not None:
                r.same(x, text)
            else:
                _records(r, x, row)
        r.each(li, kids[len(parts) :], [])
        for text in parts[len(kids) :]:
            r.fault("missing text", li, "", bare(text or "its records"))
    r.each(n, found[len(want) :], [])
    for row in want[len(found) :]:
        r.fault("missing text", n, "", f"{row.said.where}: {row.said.words}")
    return None


def _stated(r: PageReader, row: Row) -> str:
    """The document's words: where, the time, its sentence, and how the time was read."""
    t, s = r.timeline, row.said
    sentence = " ".join(t.text[s.paragraph][slice(*s.sentence)].split())
    read = t.read_as(s)
    if not read and s.compared:
        read = "each phone's own zone (the document names none)"
    if not screen(r):
        return f"{s.where} · document {s.words} The sentence {sentence} {read}"
    open_ = row.status in FLAGGED or (s.zone and s.zone != t.shared) or not t.read_as(s)
    if open_:
        return f"{s.where} {s.words} {read} The sentence {sentence}"
    return f"{s.where} {s.words} The sentence and how its date was read {sentence} {read}"


def _worded(r: PageReader, text: str) -> str:
    """A sentence with each record's time put in: in reading words on a screen, as stored else."""

    def at(m: re.Match[str]) -> str:
        f = r.facts.recs[m[1]]
        return r.said_plain(clock(r, f)) if screen(r) else when(r, f)

    return re.sub("\ufdd6([^\ufdd7]+)\ufdd7", at, text)


def _result(r: PageReader, row: Row) -> str:
    return row.status if screen(r) else f"{row.status} derived"


def _shown(row: Row) -> list[Beside]:
    return [x for t in row.tied for x in t.shown] + row.around


def _records(r: PageReader, n: Node, row: Row) -> None:
    kids = [x for x in n.kids if isinstance(x, Node)]
    want: list[tuple[str, list[Fact]]] = []
    if not screen(r):
        want.append(("Phone records", []))
    want.append((_worded(r, row.summary), []))
    want += [_tied(r, row, t) for t in row.tied]
    if row.around:
        more = row.around_total - len(row.around)
        said = "".join(_line(r, row, x) for x in row.around)
        want.append(
            (
                f"Records around it (not tied by the document) {said}"
                + (f"{more} more" if more > 0 else ""),
                [x.fact for x in row.around],
            )
        )
    if row.held:
        said = "".join(
            f"{p}: {k} {a} record{'' if k == 1 else 's'}" for (p, a), k in row.held.items()
        )
        want.append((f"Records the phones hold in this time {said}", []))
    seen = list({x.fact.id: x.fact for x in _shown(row)}.values())
    if screen(r) and seen:
        want.append((exported(r, seen), []))
    for x, (text, facts) in zip(kids, want, strict=False):
        r.same(x, text)
        links(r, x, facts)
    r.each(n, kids[len(want) :], [])
    for text, _ in want[len(kids) :]:
        r.fault("missing text", n, "", bare(text))


def links(r: PageReader, n: Node, facts: list[Fact]) -> None:
    """The lines that open a message open the one they show, in order."""
    opened = [i for a in n.find("a") for i in r.opens(a)]
    want = [f.id for f in facts if f.kind == "message"] if screen(r) else []
    if opened != want:
        r.fault("wrong text", n, "opens " + " ".join(opened), " ".join(want))


def _tied(r: PageReader, row: Row, t: Tied) -> tuple[str, list[Fact]]:
    order = {
        "at": "",
        "after": " (the document says this came after the stated time)",
        "before": " (the document says this came before the stated time)",
        "sequence": " (the sentence orders events; not compared for closeness)",
        "unclear": " (the sentence uses an order word with the stated time; not compared for"
        " order)",
    }[t.order]
    head = (f"Quoted words “{t.words}”" if t.quote else f"Calls with {t.words}") + order
    if not t.total:
        none = "no message holds these words verbatim" if t.quote else (
            "no call in the case has this number"
        )  # fmt: skip
        return f"{head}: {none}.", []
    head += f": {t.total} found"
    away, folded = t.total - len(t.shown), []
    if screen(r) and row.status == AT and t.order == "at" and t.ok:
        folded = [
            x
            for x in t.shown
            if x.off is not None and not x.near and not x.clash and not _noted(r, row, x)
        ]
    view = [x for x in t.shown if x not in folded]
    text = f"{head} {''.join(_line(r, row, x) for x in view)}"
    if folded:
        text += (
            f"{len(folded) + away} more, further from the stated time"
            f" {''.join(_line(r, row, x) for x in folded)}"
        )
        if away:
            who = "1 other is" if away == 1 else f"The other {away} are"
            text += f"{who} not listed, here or in the report."
    elif away > 0:
        text += f"{away} more, further from the stated time"
    return text, [x.fact for x in [*view, *folded]]


def _noted(r: PageReader, row: Row, x: Beside) -> bool:
    """Whether a note of the row speaks of the clock this record's source printed."""
    notes = {_worded(r, n) for n in row.notes}
    return bool(x.printed) and all(_worded(r, n) in notes for n in x.printed)


def _line(r: PageReader, row: Row, x: Beside) -> str:
    """One record beside a stated time: when, how far off, what it says, and its place."""
    f = x.fact
    if f.utc is None:
        how = "no usable time"
    elif x.off is None:
        how = "not compared: the phone's time zone is not known"
    elif x.off == 0:
        how = "inside the stated time"
    else:
        how = f"{far(x.off)} {'before' if x.off < 0 else 'after'} the stated time"
    if x.clash:
        how += " (the document puts it on the other side)"
    raw = f"printed {f.raw}{f.seconds_note}" if f.raw else ""
    if not screen(r):
        kind = "Message" if f.kind == "message" else "Call"
        return (
            f"{when(r, f)}{f', {raw}' if raw else ''}: {how} {kind} {r.facts.said(f, False)}"
            f" {r.facts.file(f.source)} {f.locator} · {f.id}"
        )
    if f.utc is None:
        lead = f"P{raw[1:]}: " if raw else ""
    elif raw and _noted(r, row, x):
        lead = f"{clock(r, f)}, {raw}: "
    else:
        lead = f"{clock(r, f)}: "
    return f"{lead}{how} {r.facts.said(f)} {place(r, f)}"


def place(r: PageReader, f: Fact) -> str:
    opens = "⟦Open this message in its conversation⟧" if f.kind == "message" else ""
    return f"{opens}{r.facts.place(f)}"


def when(r: PageReader, f: Fact) -> str:
    if f.utc is None:
        return "no usable time"
    return r.facts.when(f).replace("device zone unknown", "phone zone unknown")


def clock(r: PageReader, f: Fact) -> str:
    said = r.facts.clock(f) or "no usable time"
    return said.replace("device zone unknown", "phone zone unknown")


def exported(r: PageReader, facts: list[Fact], lead: str = "") -> str:
    """The fold of exact values: the local time, the stored one, the printed one, the place."""
    out = []
    for f in facts:
        stored = ""
        if f.utc is not None and r.facts.zone(f) is not None:
            stored = f" (stored as {f.utc.astimezone(UTC):%Y-%m-%d %H:%M:%S} UTC)"
        raw = f", printed {f.raw}{f.seconds_note}" if f.raw else ""
        out.append(f"{when(r, f)}{stored}{raw} {r.facts.file(f.source)} {f.locator} · {f.id}")
    of = "this record" if len(facts) == 1 else f"these {len(facts)} records"
    return f"Exported values for {of} {lead} {''.join(out)}"


# ---------------------------------------------------------------- quiet stretches


def _ordered(r: PageReader, gaps: list[Stretch]) -> list[Stretch]:
    """The most records expected first; the page breaks a tie by phone, app, then thread."""
    rank = {"phone": 0, "app": 1, "thread": 2}

    def key(g: Stretch) -> tuple[object, ...]:
        title = r.facts.threads[g.thread][1] if g.thread else ""
        return (-g.expected, g.source, rank[g.scope], g.app or "", title, g.start)

    return sorted(gaps, key=key)


def what(r: PageReader, g: Stretch) -> str:
    if g.scope == "phone":
        return "messages or calls"
    if g.scope == "app":
        return "calls" if g.app == CALLS else f"{g.app} messages"
    return f"messages in the {g.app} thread {r.facts.threads[g.thread or ''][1] or '(untitled)'}"


def _cards(r: PageReader, box: Node, found: list[Node], due: list[Stretch]) -> None:
    for n, g in zip(found, due, strict=False):
        r.same(n, _report_card(r, g))
        _points(r, n, g)
    r.each(box, found[len(due) :], [])
    for g in due[len(found) :]:
        r.fault("missing text", box, "", f"no {what(r, g)} from {g.ends[0]} to {g.ends[1]}")


def _points(r: PageReader, n: Node, g: Stretch) -> None:
    """A stated time in a card points at its row on the Timeline."""
    to = [a.attrs.get("href", "") for a in n.find("a") if "#st:" in a.attrs.get("href", "")]
    want = [f"#{s.id}" for s in r.timeline.in_stretch(g.start, g.end, g.source)]
    if to != want:
        r.fault("wrong text", n, " ".join(to), " ".join(want))


def _untimed(r: PageReader, g: Stretch) -> str:
    key = (g.source, g.scope, g.app, g.thread)
    k = sum(x.at is None for x in r.quotes.counts.series()[key])
    if not k:
        return ""
    return (
        f"No usable time {k} record{'' if k == 1 else 's'} in this series have no usable time and"
        " could fall in this stretch."
    )


def _facts(r: PageReader, g: Stretch) -> str:
    """What was searched, what the other phones hold, and the times the document states."""
    cover = r.facts.sources[g.source].fidelity
    held = Counter(
        r.timeline.phone(x.source)
        for x in r.quotes.counts.between(g.start, g.end, closed=False)
        if x.source != g.source
    )
    others = "; ".join(
        f"{p} holds {k} record{'' if k == 1 else 's'} of any app or call in this stretch"
        for p, k in sorted(held.items())
    )
    said = "".join(f"{s.where}: {s.words}" for s in r.timeline.in_stretch(g.start, g.end, g.source))
    return (
        f"Searched {what(r, g)} imported from {r.facts.file(g.source)},"
        f" {FIDELITY.get(cover, cover)}. Other phones"
        f" {others or 'No other phone in the case holds a record in this stretch.'}"
        f" {_untimed(r, g)}"
        + (f" The document States a time in this stretch: {said}" if said else "")
    )


def _report_card(r: PageReader, g: Stretch) -> str:
    a, b = (r.facts.recs[i] for i in g.ends)
    return (
        f"{g.scope} · derived No {what(r, g)} on {r.timeline.phone(g.source)} between"
        f" {when(r, a)} and {when(r, b)}: {far((g.end - g.start).total_seconds())}."
        f" Pace {g.per_day:.1f} a day between this series' first and last record; about"
        f" {g.expected:.0f} would fall in this stretch at that pace. That is a rate, not a count of"
        f" missing records. Either side Last before: {when(r, a)} {a.id}; first after:"
        f" {when(r, b)} {b.id}. {_facts(r, g)} {NOT_FOUND}"
    )


@rule("report", "div.gap")
def _report_gap(r: PageReader, n: Node) -> object:
    """The report lists the stretches of a phone or an app, on every phone together."""
    found = r.root.find("div", "gap")
    if n is not found[0]:
        return None  # read with the first
    due = [g for g in _ordered(r, r.quotes.counts.stretches(r.hours)) if g.scope != "thread"]
    _cards(r, n, found, due)
    return None
