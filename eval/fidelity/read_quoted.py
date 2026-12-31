"""The Quoted messages page, read whole: how many messages around the document's quotes it leaves
out, each paragraph with the quotes placed on a message, the quotes to look at by hand, those not
looked up, and what is kept for the record.

Part of the citation tracer (trace_citations.py); imports nothing from core/ or ui/ on purpose. The
part on tagged messages and a curated report beside a larger file is not known here: its words stay
unread, and fail.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from urllib.parse import quote as as_link

from eval.fidelity.case_exhibits import Pasted
from eval.fidelity.case_people import counted, listed
from eval.fidelity.case_quotes import NAME, NO_WORDS, ONE_WORD, CaseQuotes, Quote
from eval.fidelity.case_standing import goes, stack
from eval.fidelity.case_words import Paragraph
from eval.fidelity.page_tree import Node
from eval.fidelity.read_words import GO, PageReader, rule

NUMBERS = "zero one two three four five six seven eight nine".split()
EXHIBITS = 3  # exhibits with a line of their own at the end; more of them fold
NAMED = 3  # quotes the line on records of two texts names one by one; more are counted
ROWS = 8  # the quotes that need a look in view, when more than two past these fold
CUT = 90  # the letters of a message a line cites
WHY = {NAME: "A name in the case", ONE_WORD: "A single word", NO_WORDS: "No letters or digits"}
MARKS = {
    ",": "a comma",
    ".": "a period",
    "...": "three dots",
    "?": "a question mark",
    "!": "an exclamation mark",
    ";": "a semicolon",
    ":": "a colon",
    "-": "a dash",
    "/": "a slash",
    "'": "an apostrophe",
}
SHAPES = str.maketrans("‘’‚‛“”„‟‐‑‒–—―−", "''''\"\"\"\"-------")
RULES = (
    "A quote is tied to a message only when code can tell which one it is: one message, or the same"
    " one in two files, sent at most 2 minutes apart. A message counts as not quoted when no quote"
    " of the document is found in it, so check the quotes that need a look before relying on a"
    " count."
)
NONE_CURATED = (
    "No phone file in the case is marked as a curated report, so there is none to compare with a"
    " larger file of the same phone."
)


def number(n: int) -> str:
    return NUMBERS[n] if n < len(NUMBERS) else f"{n:,}"


def short(text: str) -> str:
    """The start of a message, on one line."""
    said = " ".join(text.split())
    if len(said) <= CUT:
        return said
    head = said[:CUT]
    return f"{(head.rsplit(' ', 1)[0] if ' ' in head else head).rstrip()}…"


def quoting(q: CaseQuotes) -> list[tuple[Paragraph, int]]:
    """The paragraphs with a quote placed on a message, those that leave out the most first."""
    rows = [(p, q.around([p])["left"]) for p in q.paragraphs if q.exchanges[p.id]]
    return sorted(rows, key=lambda x: -x[1])


@rule("selection", "title")
def _title(r: PageReader, n: Node) -> object:
    return r.same(n, "Quoted messages · Mabillon")


@rule("selection", "div.pg-selection")
def _quoted(r: PageReader, n: Node) -> object:
    """Every part of the page in its place, and no other."""
    q = r.quotes
    if len(r.words.docs) != 1:
        return GO  # this reader has no words for a case with none or several
    units = quoting(q)
    look = [(p, x) for p in q.paragraphs for x in q.quotes[p.id] if not x.sure and not x.skipped]
    aside = [(p, x) for p in q.paragraphs for x in q.quotes[p.id] if x.skipped]
    want: list[tuple[str, str | None]] = [
        ("h1", "Quoted messages"),
        ("nav.k-tabs", "⟦Related pages⟧Quoted messagesExhibits"),
        ("p.pl-say", _finding(q)),
    ]
    want += [("div.pl-card", None)] if units else []
    want += [("p.pl-note", said)] if (said := _two_texts(r, units)) else []
    first, rest = (look, []) if len(look) <= ROWS + 2 else (look[:ROWS], look[ROWS:])
    if look:
        count = number(len(look))
        needs = "quote needs" if len(look) == 1 else "quotes need"
        want += [("h2", f"{count[:1].upper()}{count[1:]} {needs} a look"), ("table.pl-list", None)]
    want += [("details", None)] if rest else []
    if any(not x.maybe for _, x in look):
        want.append(("p.pl-note", "Not found does not show that a message was never sent."))
    want += [("p.pl-note", _around(r))] if units else []
    want.append(("div.pl-end", None))
    kids = stack(r, n, want)
    if len(kids) != len(want):
        return None
    at = {kind: k for k, (kind, text) in zip(kids, want, strict=True) if text is None}
    if units:
        _paragraphs(r, at["div.pl-card"], units)
    if look:
        _checks(r, at["table.pl-list"], first)
    if rest:
        inner = stack(r, at["details"], [
            ("summary", f"The other {number(len(rest))} quote{'s' * (len(rest) != 1)}"),
            ("table.pl-list", None),
        ])  # fmt: skip
        _checks(r, inner[-1], rest)
    _end(r, at["div.pl-end"], aside)
    to = [("/selection"), ("/exhibits")]
    if [a.attrs.get("href") for a in kids[1].find("a")] != to:
        r.fault("wrong text", kids[1], "the tabs' links", " ".join(to))
    return None


def _finding(q: CaseQuotes) -> str:
    """What the quotes come to, for none, one and many."""
    looked = [x for qs in q.quotes.values() for x in qs if not x.skipped]
    if not looked:
        only = "only names, single words and blacked-out text" if q.quotes else "no words"
        return f"The document puts {only} in quotation marks, so there is no message to find."
    if not any(x.sure for x in looked):
        gone, n = all(not x.maybe for x in looked), len(looked)
        if n == 1:
            what = "was not found in the phone records" if gone else "is not tied to one message"
            return f"The document's one quote {what}."
        what = "was found in the phone records" if gone else "is tied to one message"
        return f"None of the document's {n} quotes {what}."
    alone, after = q.no_time()
    if alone:
        return after
    after = f" {after}" if after else ""
    k = q.around(q.paragraphs)["left"]
    if k:
        return (
            f"{counted(k, 'message')} sent around the government's quotes"
            f" {'is' if k == 1 else 'are'} not quoted in its document.{after}"
        )
    runs = [y for xs in q.exchanges.values() for x in xs for y in (x, *x.copies)]
    if all(len(x.run) == len(x.picks) for x in runs):
        return f"No other message was found within an hour of the government's quotes.{after}"
    also = " or may be" if any(f.id in q.maybe for x in runs for f in x.run) else ""
    said = f"Every message found around the government's quotes is{also} quoted in its document."
    return said + after


def _around(r: PageReader) -> str:
    files = [s for s in r.facts.sources.values() if s.kind != "govdoc"]
    names = "phone file" if len(files) == 1 else f"{number(len(files))} phone files"
    whole = all(s.fidelity == "full_extraction" for s in files)
    limit = "." if whole else f", and the {names} may not hold every message."
    return (
        "Around a quote means in the same conversation, with no pause longer than an hour. The"
        f" document may still describe a message it does not quote{limit}"
    )


# ---------------------------------------------------------------- the quotes, row by row


def _rows(r: PageReader, table: Node, heads: Sequence[str], want: list[list[str]]) -> list[Node]:
    top, *rows = table.find("tr") or [table]
    for x in (table, *table.find("table"), *table.find("thead"), *table.find("tbody"), top):
        r.shell(x)
    r.each(table, top.find("th"), list(heads))
    r.cells(table, rows, want)
    return rows


def _leads(r: PageReader, row: Node, p: Paragraph, each: Sequence[frozenset[str]]) -> None:
    """A row's links open the paragraph's page at a message that holds the quote."""
    links = row.find("a")
    for a, ids in zip(links, each, strict=False):
        to = a.attrs.get("href", "")
        here = {f"/selection/context?id={as_link(i, safe='')}&from=" for i in ids}
        here = {x + as_link(f"sel-{p.id}", safe="") for x in here}
        if to not in here:
            r.fault("wrong text", a, f"a link to {to}", " or ".join(sorted(here)))
    if len(links) != len(each):
        r.fault("wrong text", row, f"{len(links)} links", f"{len(each)} links")


def _paragraphs(r: PageReader, box: Node, units: list[tuple[Paragraph, int]]) -> None:
    q = r.quotes
    held = [[x for x in q.quotes[p.id] if x.sure] for p, _ in units]
    want = [
        [bare_label(q, p), " ".join(f"“{short(x.words)}”" for x in xs), f"{k:,}" if k else "None"]
        for (p, k), xs in zip(units, held, strict=True)
    ]
    rows = _rows(r, box, ("Paragraph", "It quotes", "Not quoted"), want)
    for row, (p, _), xs in zip(rows, units, held, strict=False):
        _leads(r, row, p, [x.sure for x in xs])
        if row.attrs.get("id") != f"sel-{p.id}":
            r.fault("wrong text", row, row.attrs.get("id", ""), f"sel-{p.id}")


def _two_texts(r: PageReader, units: list[tuple[Paragraph, int]]) -> str:
    """Under the table: the quotes placed in a record that holds two texts."""
    each = dict.fromkeys(
        x.words
        for p, _ in units
        for x in r.quotes.quotes[p.id]
        if any(r.two_texts(r.facts.recs[i]) for i in x.sure)
    )
    these = (
        listed([f"“{x}”" for x in each]) if len(each) <= NAMED else f"{len(each)} of these quotes"
    )
    if not each:
        return ""
    return (
        f"{these} {'is' if len(each) == 1 else 'are each'} in a record that holds two different"
        " texts. Which one was sent is not known."
    )


def bare_label(q: CaseQuotes, p: Paragraph) -> str:
    return q.label(p).removeprefix("¶")


def _checks(r: PageReader, table: Node, look: list[tuple[Paragraph, Quote]]) -> None:
    """The quotes that need a look: where the words are, and what differs."""
    q = r.quotes
    want = [[f"Paragraph {bare_label(q, p)}", f"“{short(x.words)}”", _check(q, x)] for p, x in look]
    rows = _rows(r, table, ("Paragraph", "It quotes", "What to check"), want)
    for row, (p, x) in zip(rows, look, strict=False):
        _leads(r, row, p, [x.maybe] if x.maybe else [])


def _check(q: CaseQuotes, x: Quote) -> str:
    held = q.counts.quoted(x.words)
    n = len(held.every)
    if not n:
        return "Not found."
    kinds = [
        (len(ids), what)
        for ids, what in (
            (held.loose, "other punctuation"),
            (held.near, "other symbols or numbers"),
        )
        if ids
    ]
    if n == 1 and not held.part:
        (i,) = held.every
        what = listed([what for _, what in kinds], "or")
        return _apart(x.words, q.facts.recs[i].words, what, bool(held.near))
    if held.part:
        only = held.whole | held.late  # of the words after a colon or dash
        k = "" if len(only) == 1 else "all " if only == held.late else f"{len(held.late):,} "
        cut = f", {k}with other symbols or numbers" if held.late else ""
        if not kinds:
            return (
                f"Only the words after a colon or dash were found, in {counted(n, 'message')}{cut}."
            )
        what = listed([what for _, what in kinds], "or")
        return (
            f"In {counted(n, 'message')}: all its words, with {what}, in {n - len(only):,}, and"
            f" only the words after a colon or dash in {len(only):,}{cut}. Find the right one by"
            " hand."
        )
    how = listed([f"{'all' if k == n else f'{k:,}'} with {what}" for k, what in kinds])
    return f"In {counted(n, 'message')}{f', {how}' if how else ''}. Find the right one by hand."


def _marks(quote: str, body: str) -> list[tuple[str, str]] | None:
    """The marks between two words that differ, in the quote and in the message, where the message
    holds the quote's words in a run."""
    token = re.compile(r"\w+(?:'\w+)*")
    quote, body = (x.translate(SHAPES).casefold() for x in (quote, body))
    mine, there = list(token.finditer(quote)), list(token.finditer(body))
    for i in range(len(there) - len(mine) + 1):
        run = there[i : i + len(mine)]
        if [m[0] for m in run] == [m[0] for m in mine]:
            gaps = [
                (quote[a.end() : b.start()].strip(), body[c.end() : d.start()].strip())
                for a, b, c, d in zip(mine, mine[1:], run, run[1:], strict=False)
            ]
            return [g for g in gaps if g[0] != g[1]]
    return None


def _apart(quote: str, body: str, what: str, other: bool) -> str:
    """How the one message with the same words differs from the quote."""
    pairs = _marks(quote, body)
    if pairs and len(pairs) == 1 and all(m in MARKS or not m for m in pairs[0]) and not other:
        mine, phone = pairs[0]
        if mine and phone:
            return f"The phone has {MARKS[phone]} where the document has {MARKS[mine]}."
        if phone:
            return f"The phone has {MARKS[phone]} where the document has none."
        return f"The document has {MARKS[mine]} where the phone has none."
    if pairs == [] and not other:
        return f"The marks before or after these words differ. The phone has “{short(body)}”."
    return f"The phone has {what or 'other punctuation'}: “{short(body)}”."


# ---------------------------------------------------------------- the end of the page


def _end(r: PageReader, n: Node, aside: list[tuple[Paragraph, Quote]]) -> None:
    q = r.quotes
    shown = [(ex, *_left_out(q, ex)) for ex in q.pasted.all]
    said = [("p", f"{ex.label} {what}") for ex, what, _ in shown]
    folds = len(shown) > EXHIBITS
    want: list[tuple[str, str | None]] = [("details", None)] if folds else [*said]
    before = len(want)
    want += [("details", None)] if aside else []
    kids = stack(r, n, [*want, ("details", _record(r))])
    if len(kids) != len(want) + 1:
        return
    lines = kids[:before]
    if folds:
        k = sum(leaves for *_, leaves in shown)
        title = f"{len(shown)} exhibits, {k or 'none'} of them leaving out messages"
        lines = stack(r, stack(r, kids[0], [("summary", title), ("div.in", None)])[-1], [*said])
    for line, (ex, what, _) in zip(lines, shown, strict=False):
        to = f"/exhibit?id={ex.id}"
        goes(r, line.find("a"), [(f"{ex.label} {what}", to)], line)
    if not aside:
        return
    lead = (
        "Names, single words and blacked-out text in quotation marks. They are not messages, so"
        " there is nothing to find."
    )
    top = stack(
        r,
        kids[before],
        [("summary", f"{counted(len(aside), 'quote')} not looked up"), ("div.in", None)],
    )
    inner = stack(r, top[-1], [("p", lead), ("table.pl-list", None)])
    want_ = [
        [f"Paragraph {bare_label(q, p)}", f"“{short(x.words)}”", f"{_why(x)}."] for p, x in aside
    ]
    rows = _rows(r, inner[-1], ("Paragraph", "It quotes", "Why"), want_)
    for row, (p, x) in zip(rows, aside, strict=False):
        _leads(r, row, p, [x.maybe] if x.maybe else [])


def _left_out(q: CaseQuotes, ex: Pasted) -> tuple[str, bool]:
    """What the page says of an exhibit, and whether it leaves out a message."""
    looked = [x for x in q.lines.get(ex.id, []) if not x.skipped]
    if not any(p.sources for p in ex.parts):
        return "is not searched yet", False
    if any(x.sure for x in looked):
        n = q.left(ex.id)["left"]
        some = counted(n, "message") if n else "no message found around it"
        return f"leaves out {some}", bool(n)
    if not looked:
        return "holds no message to look for", False
    some = any(x.maybe for x in looked)
    return "is not tied to one message" if some else "is not found in the phone records", False


def _why(x: Quote) -> str:
    said, n = WHY.get(x.skipped or "", x.skipped or ""), len(x.maybe)
    if n:
        said += f". {counted(n, 'message')} {'is' if n == 1 else 'are'} just that, and"
        said += f" {'it' if n == 1 else 'one of them'} may be the one quoted"
    return said


def _record(r: PageReader) -> str:
    q, f = r.quotes, r.facts
    every = [x for qs in q.quotes.values() for x in qs]
    if not every:
        out = ["The document puts no words in quotation marks."]
    else:
        out = [
            f"The document puts {counted(len(every), 'set')} of words in quotation marks, in"
            f" {counted(len(q.paragraphs), 'paragraph')}."
        ]
        k = sum(bool(x.sure) for x in every)
        match = "matches one message" if k == 1 else "match one message each"
        out.append(
            f"{k} {match}, found by code, no AI (derived)."
            if k
            else "None is tied to one message; code looked, no AI (derived)."
        )
        if b := q.around(q.paragraphs)["between"]:
            out.append(
                f"{b} of the {counted(q.around(q.paragraphs)['left'], 'message')}"
                f" {'sits' if b == 1 else 'sit'} between two quoted ones."
            )
    files = sorted((s for s in f.sources.values() if s.kind != "govdoc"), key=lambda s: s.id)
    if any(not x.skipped for x in every):
        n = sum(x.kind == "message" for x in f.recs.values())
        out.append(
            f"Searched: the text of {counted(n, 'message')} in {listed(s.file for s in files)}. Not"
            " searched: translations, attachments, call logs, contacts and images."
        )
    out.append("No message in the phone files carries a tag.")
    out += [RULES] if every else []
    out.append(_limits(r))
    if any(s.fidelity == "curated_report" for s in files):
        return "(a curated report: this tracer has no words for it here)"
    out += [NONE_CURATED, "The report prints every exchange. Nothing here changes a verdict."]
    return f"For the record {' '.join(out)}"


def _limits(r: PageReader) -> str:
    """What each phone file can show, and whether its format was tested."""
    files = sorted((s for s in r.facts.sources.values() if s.kind != "govdoc"), key=lambda s: s.id)
    out = [
        f"{s.file} is recorded as a full extraction."
        if s.fidelity == "full_extraction"
        else f"Nothing in {s.file} says whether it is a full extraction, so a message missing here"
        " may have been left out."
        for s in files
    ]
    new = {d["source_id"] for d in r.words.notices if str(d["notice"]).startswith("Untested")}
    warn = "export format is untested: check results against the source tool."
    if len(new) == len(files):
        out.append(f"{'Its' if len(files) == 1 else 'Their'} {warn}")
    elif new:
        out.append(f"For {listed(s.file for s in files if s.id in new)}, the {warn}")
    if ask := sum(s.fidelity != "full_extraction" for s in files):
        out.append(f"Ask for the full {'extraction' if ask == 1 else 'extractions'}")
    return " ".join(out)
