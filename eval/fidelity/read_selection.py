"""The Selection audit, on its page and in the report, read whole: every quote of the document
and of each exhibit, every exchange it stands in, each message drawn there with its marks, and the
lines about it.

Part of the citation tracer (trace_citations.py); imports nothing from core/ or ui/ on purpose.
"""

from __future__ import annotations

import re

from eval.fidelity.case_exhibits import Pasted
from eval.fidelity.case_facts import Fact
from eval.fidelity.case_quotes import Exchange, Quote, pause
from eval.fidelity.case_words import Paragraph
from eval.fidelity.check_counts import words
from eval.fidelity.page_tree import Node
from eval.fidelity.read_words import GO, PageReader, bare, rule

BOTH = "selection report"
HEADS = (
    "UTC (observed)|Phone's local time (derived)|As printed|Sender|Direction|Message|Tier|Source"
).split("|")
COVERAGE = {
    "full_extraction": "full extraction",
    "curated_report": "examiner-curated report",
    "unknown": "coverage unknown",
}


def screen(r: PageReader) -> bool:
    return r.kind != "report"


def _unit(r: PageReader, n: Node) -> Paragraph | None:
    box = n if n.is_a("section", "sel-unit") else n.up("section", "sel-unit")
    return r.words.paragraphs.get(box.attrs.get("id", "").removeprefix("sel-")) if box else None


def printed(p: Paragraph) -> str:
    a, b = p.pages[0], p.pages[-1]
    return f"page {a}" if a == b else f"pages {a}–{b}"


def claims_of(r: PageReader, p: Paragraph) -> list[str]:
    parts = {x.id for x in r.words.paragraphs.values() if (x.doc, x.number) == (p.doc, p.number)}
    return [i for i in r.words.order if r.words.claims[i].paragraph in parts]


# ---------------------------------------------------------------- the page's opening


@rule(BOTH, "nav.sel-jump")
def _jump(r: PageReader, n: Node) -> object:
    """The list of what follows: each paragraph, its placed quotes and its claims."""
    q = r.quotes
    want, opens = [], []
    for p in q.paragraphs:
        if not q.exchanges[p.id]:
            continue
        said = ", ".join(f'"{x.words}"' for x in q.quotes[p.id] if x.sure)
        ids = ", ".join(claims_of(r, p))
        want.append(f"{q.label(p)} {said}{ids + ' · ' if ids else ''}{{}} not quoted")
        opens.append(f"#sel-{p.id}")
    rows = n.find("li")
    if any(not q.exchanges[p.id] for p in q.paragraphs):
        want.append("Paragraphs with no quote placed")
        opens.append("#sel-unplaced")
    for i, ex in q.exhibits.items():
        t = q.left(i)
        want.append(f"{ex.label} {f'{t["left"]:,} not in the exhibit' if t['runs'] else ''}")
        opens.append(f"#sel-{i}")
    found = [r.said(x) for x in rows]
    if found and found[-1] == "Curated report against a larger source":
        if not any(x.attrs.get("id") == "paired-audit" for x in r.root.all()):
            r.fault("wrong text", rows[-1], found[-1], "a check that is not on this page")
        r.whole(rows[-1])
        rows.pop()
    for li, text in zip(rows, want, strict=False):
        k = re.search(r"([\d,]+) not quoted$", r.said(li))  # check_counts.py counts it again
        r.same(li, text.replace("{}", k[1] if k else "?"))
    r.each(n, rows[len(want) :], [])
    for text in want[len(rows) :]:
        r.fault("missing text", n, "", bare(text))
    for li, to in zip(rows, opens, strict=False):
        for a in li.find("a"):
            if a.attrs.get("href") != to:
                r.fault("wrong text", a, a.attrs.get("href", ""), to)
    return r.hold(n, [("h3", "On this page")])


@rule(BOTH, "section.sel-unit")
def _section(r: PageReader, n: Node) -> object:
    if ex := r.quotes.exhibits.get(n.attrs.get("id", "").removeprefix("sel-")):
        return _exhibit(r, n, ex)
    p = _unit(r, n)
    if p is None or not r.quotes.exchanges.get(p.id):
        r.fault("wrong text", n, n.attrs.get("id", ""), "a paragraph with a quote placed")
        return GO
    q = r.quotes
    head = next(iter(n.find("h3")), None)
    k = re.match(r"([\d,]+) ", r.said(b)) if head and (b := head.one("span", "sel-n")) else None
    parts = [
        ("h3", f"{q.label(p)} {printed(p)} {k[1] if k else '?'} not quoted"),
        ("blockquote", p.whole),
    ]
    ids = claims_of(r, p)
    if ids:
        pills = "".join(f"{i}: {r.states.label(r.words.claims[i])}" for i in ids)
        parts.append(("div.sel-claims", f"Claims from this paragraph:{pills}"))
    r.hold(n, parts)
    for box in n.find("div", "sel-claims"):
        for a, i in zip(box.find("a"), ids, strict=False):
            to = a.attrs.get("href", "")
            if to != f"#{i}" and r.opens(a) != [i]:
                r.fault("wrong text", a, to, f"claim {i}")
    lines = [x for u in n.find("ul", "sel-quotes") for x in u.find("li")]
    _notes(r, n, lines, [(x, "") for x in q.quotes[p.id]])
    _exchanges(r, n, p.id)
    return GO


def _exhibit(r: PageReader, n: Node, ex: Pasted) -> object:
    """An exhibit: each part of it with where it was found, and the exchanges they stand in."""
    q = r.quotes
    t = q.left(ex.id)
    badge = f" {t['left']:,} not in the exhibit" if t["runs"] else ""
    r.hold(n, [("h3", f"{q.called(ex, True)}{badge}")])
    want = []
    for x in q.lines[ex.id]:
        want.append(
            f"Part {x.number}, not counted:" if x.skipped else f"Quoted message {x.number}:"
        )
        want.append(f"{x.words} {q.note(x)}")
    r.each(n, [x for u in n.find("ul", "sel-quotes") for x in u.find("li")], want)
    _exchanges(r, n, ex.id)
    return GO


def _exchanges(r: PageReader, n: Node, unit: str) -> None:
    q = r.quotes
    top = [x for x in n.find("article", "sel-passage") if x.up("article", "sel-passage") is None]
    want = q.exchanges[unit]
    for a, x in zip(top, want, strict=False):
        _passage(r, a, x)
    r.each(n, top[len(want) :], [])
    for x in want[len(top) :]:
        r.fault("missing text", n, "", f"the exchange of {q.span(x)}")


def _notes(r: PageReader, box: Node, found: list[Node], want: list[tuple[Quote, str]]) -> None:
    """Each quote as printed, with where it was found: the note's counts are counted again by
    check_counts.py, its words must fit what was found here."""
    for n, (q, lead) in zip(found, want, strict=False):
        text = r.said(n)
        head = bare(f"{lead} {q.words}") + " "
        if not text.startswith(head):
            r.same(n, head)
            continue
        r.whole(n)
        note = text[len(head) :]
        placed = note.startswith("Found in 1 message.") or "copies of one message" in note
        none = note.startswith("Not found in the messages searched.")
        skipped = f"Not looked up: {q.skipped}." if q.skipped else ""
        if (
            placed != bool(q.sure)
            or note.startswith("Not looked up") != bool(q.skipped)
            or not note.startswith(skipped)
            or none != (not q.sure and not q.maybe and not q.skipped)
        ):
            r.fault("wrong text", n, note, skipped or f"{len(q.sure | q.maybe)} messages hold it")
        r.account(n, f"\u27e8note\u27e9 {note}")
        if "Exact match" in note:
            for i in q.sure:
                text = " ".join(r.facts.recs[i].words.split())
                if any(x.strip().rstrip(".,") not in text for x in re.split(r"\.{3,}|…", q.words)):
                    r.fault("wrong text", n, note, f"held as {r.facts.recs[i].words}")
    r.each(box, found[len(want) :], [])
    for q, _ in want[len(found) :]:
        r.fault("missing text", box, "", f"the quote {q.words}")


@rule("selection", "table")
def unplaced(r: PageReader, n: Node) -> object:
    """The paragraphs with no quote placed: every quote of each."""
    r.each(n, n.find("th"), ["Paragraph", "Quoted words", "Why"])
    q = r.quotes
    want = [(x, q.label(p)) for p in q.paragraphs if not q.exchanges[p.id] for x in q.quotes[p.id]]
    _notes(r, n, [x for x in n.find("tr") if x.one("td")], want)
    return None


# ---------------------------------------------------------------- one exchange


def _passage(r: PageReader, n: Node, x: Exchange) -> None:
    q, f = r.quotes, x.row[0]
    inner = {id(y) for c in n.find("article", "sel-passage") for y in [c, *c.all()]}

    def mine(tag: str, cls: str = "") -> list[Node]:
        return [y for y in n.find(tag, *([cls] if cls else [])) if id(y) not in inner]

    phone = r.facts.phones.get(f.phone or "")
    source = r.facts.sources[f.source]
    tier = "Tier: derived; each message observed" if screen(r) else "tier derived"
    r.each(
        n,
        mine("div", "where"),
        [
            f"{f.app} conversation {f.title} · {phone.label if phone else '?'} · {source.file}"
            f" ({COVERAGE.get(source.fidelity, source.fidelity)}) · {tier}"
        ],
    )
    lines = q.sentences(x)
    if screen(r) and (k := q.quiet(x)):
        lines.append(f"See {'it' if k == 1 else 'them'} on the Gaps tab")
    r.each(n, [li for u in mine("ul", "sum") for li in u.find("li")], lines)
    convos = mine("div", "sel-convo")
    for box in convos:
        _conversation(r, box, x)
    if len(convos) != 1:
        r.fault("missing text", n, f"{len(convos)} conversations", "the one of this exchange")
    if screen(r) and not mine("p", "sel-go"):
        r.fault("missing text", n, "", "the link to the exchange in its conversation")
    near, total = q.nearby(x)
    folds = mine("details")
    if total:
        few = f"{len(near)} of {total:,}" if total > len(near) else f"{total:,}"
        for d in folds[:1]:
            r.hold(
                d,
                [
                    (
                        "details>summary",
                        "Other conversations in this source within an hour of this exchange:"
                        f" {few} message{'' if total == 1 else 's'}",
                    )
                ],
            )
            context_table(r, d, near)
    r.each(n, folds[1 if total else 0 :], ["the messages around it"] if total and not folds else [])
    same = [c for c in x.copies if c.lacking == (0, 0)]
    other = [c for c in x.copies if c.lacking != (0, 0)]
    r.each(
        n,
        [p for d in mine("div", "foot") for p in d.kids if _is_p(p, "muted")],  # type: ignore[misc]
        [
            f"The same exchange is also on {r.file_of(c.row[0].source)} ({c.row[0].app}"
            f" conversation {c.row[0].title}): the same {len(c.run):,}"
            f" message{'' if len(c.run) == 1 else 's'}, so it is not shown again."
            for c in same
        ],
    )
    shown = [a for a in n.find("article", "sel-passage") if a.up("article", "sel-passage") is n]
    for a, c in zip(shown, other, strict=False):
        lead = next((p for d in a.kids if _is(d, "div", "in") for p in d.kids if _is_p(p)), None)  # type: ignore[union-attr]
        here, there = c.lacking
        text = (
            f"The quoted messages are also on {r.file_of(f.source)}, but this exchange is"
            f" not the same there: it holds {here:,} message{'' if here == 1 else 's'} that the"
            f" exchange there does not, and lacks {there:,} that it holds."
        )
        if lead is None:
            r.fault("missing text", a, "", text)
        else:
            r.same(lead, text)
        _passage(r, a, c)
    r.each(n, shown[len(other) :], [])
    for c in other[len(shown) :]:
        r.fault("missing text", n, "", f"the exchange on {r.file_of(c.row[0].source)}")
    for a in (a for p in mine("p", "sel-go") for a in p.find("a")):
        if (ids := r.opens(a)) and ids != [x.row[x.picks[0]].id]:
            r.fault("wrong text", a, " ".join(ids), f"opens {x.row[x.picks[0]].id}")


def _is(n: object, tag: str, cls: str) -> bool:
    return isinstance(n, Node) and n.is_a(tag, cls)


def _is_p(n: object, cls: str | None = None) -> bool:
    return isinstance(n, Node) and n.tag == "p" and n.classes == ({cls} if cls else set())


def context_row(r: PageReader, f: Fact) -> list[str]:
    """One message of such a table, cell by cell."""
    return [
        f"{f.utc:%Y-%m-%d %H:%M:%S} UTC" if f.utc else "time unknown",
        r.facts.local(f),
        (f.raw or "not given") + f.seconds_note,
        sender(f) + (f" shown as {f.shown}" if f.shown else ""),
        f.direction,
        f.words,
        "observed",
        f"{f.source} {f.locator}",
    ]


def context_table(r: PageReader, box: Node, rows: list[Fact], target: Fact | None = None) -> None:
    """Messages as the source gives them, eight cells each."""
    r.each(box, box.find("th"), HEADS)
    want = [context_row(r, f) for f in rows]
    lines = [x for x in box.find("tr") if x.one("td")]
    r.cells(box, lines, want)
    for t in box.find("table", "ctx"):
        r.rest(t)
    for line, f in zip(lines, rows, strict=False):
        if ("target" in line.classes) != (f is target):
            r.fault("wrong text", line, "marked as the record", f.id)


def sender(f: Fact) -> str:
    return f"{f.sender_app} {f.ident}{' (this phone)' if f.own else ''}" if f.ident else "unknown"


def _conversation(r: PageReader, box: Node, x: Exchange) -> None:
    """The messages drawn, in the conversation's order with nothing left out unsaid: each one's
    side, sender, direction, words, files, marks, time and place."""
    q, plan = r.quotes, r.quotes.layout(x)
    want: list[tuple[str, int | str]] = []
    inside: bool | None = None
    prev: int | None = None
    for step in plan:
        i = step if isinstance(step, int) else None
        within = i is None or x.a <= i <= x.b
        notes = []
        if i is not None and prev is not None:
            t0, t1 = x.row[prev].utc, x.row[i].utc
            if t0 and t1 and (s := (t1 - t0).total_seconds()) > 3600:
                notes.append(f"{pause(s)} later")
        if inside is None and not within:
            notes.append("before this exchange")
        elif inside is not None and within != inside:
            notes.append("this exchange starts" if within else "after this exchange")
        if notes:
            want.append(("divider", " · ".join(notes)))
        inside, prev = within, i
        if not isinstance(step, int):
            k, side = step
            where = {
                -1: "more of this exchange before",
                0: "more in between",
                1: "more of this exchange after",
            }[side]
            want.append(("divider", f"{k:,} message{'' if k == 1 else 's'} {where}, not shown"))
        else:
            want.append(("bub", step))
    kids = [k for k in box.kids if isinstance(k, Node)]
    last: dict[bool, tuple[object, ...]] = {}
    for n, (kind, what) in zip(kids, want, strict=False):
        if kind not in n.classes:
            r.fault("wrong text", n, r.said(n), "a message" if kind == "bub" else str(what))
            r.whole(n)
        elif isinstance(what, str):
            r.same(n, what)
            if "not shown" in what:
                last.clear()
        else:
            f = x.row[what]
            out = f.direction == "outgoing"
            who = (f.sender, f.direction)
            told = screen(r) and f.direction in ("incoming", "outgoing") and last.get(out) == who
            last[out] = who
            r.same(n, _bubble(r, x, what, told))
            state = q.status(x, what)
            marks = {
                "out": out,
                "pick": state == "picked",
                "left": state == "left" and x.a <= what <= x.b,
                "dim": not x.a <= what <= x.b,
            }
            for cls, on in marks.items():
                if (cls in n.classes) != on:
                    r.fault("wrong text", n, f"drawn {'' if not on else 'not '}{cls}", f.id)
            _marked(r, n, x, f)
    r.each(box, kids[len(want) :], [])
    for _, what in want[len(kids) :]:
        r.fault("missing text", box, "", what if isinstance(what, str) else x.row[what].words)


def _bubble(r: PageReader, x: Exchange, i: int, told: bool) -> str:
    f = x.row[i]
    files = "".join(f"Attachment: {a}" for a in r.facts.files_on(f))
    at = f"{f.source} {f.locator}"
    if screen(r):
        who, own = r.facts.sender_words(f, f.app)
        way = "" if f.direction in ("incoming", "outgoing") else f" · direction {f.direction}"
        head = f"⟦{f.direction} · observed⟧{who}{' (this phone)' if own else ''}{way}"
        sheet = re.fullmatch(r"([^!]+)!(\d+)", f.locator)
        said = f"{sheet[1]}, row {sheet[2]}" if sheet else f.locator
        at = f"⟦{at}⟧{f.source} · {said}"
    else:
        printed = f" (shown as {f.shown})" if f.shown else ""
        head = f"{sender(f)}{printed} · {f.direction} · observed"
    marks = "".join(r.quotes.tags(x, i))
    text = f.words if f.words.strip() else "(no text)"
    return f"{'' if told else head} {text} {files} {marks} {r.facts.local(f)} {at}"


def _marked(r: PageReader, n: Node, x: Exchange, f: Fact) -> None:
    """The words marked in a quoted message are the paragraph's."""
    quoted = " ".join(w for q in r.quotes.of(x.paragraph) if f.id in q.sure for w in words(q.words))
    said = [" ".join(words(r.said(m))) for m in n.find("mark")]
    if any(s and s not in quoted for s in said) or (bool(quoted) != bool(said)):
        r.fault("wrong text", n, "marked: " + " / ".join(said), quoted or "nothing quoted")
