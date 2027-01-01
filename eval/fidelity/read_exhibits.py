"""The report's Context Restore section, read whole: every exhibit, each part of it, every match
with what is said of it, and the conversation it stands in.

Part of the citation tracer (trace_citations.py); imports nothing from core/ or ui/ on purpose.
Every line is written here from the case's rows (case_exhibits.py counts and looks up again) and
compared with the page's. The app's own Exhibits screens are not among the pages read.
"""

from __future__ import annotations

from collections.abc import Collection, Iterator
from itertools import pairwise

from eval.fidelity.case_exhibits import (
    AROUND,
    MATCHER,
    RELATED,
    CaseExhibits,
    Match,
    Part,
    Pasted,
    differs,
    party,
    unit_of,
)
from eval.fidelity.case_facts import Fact
from eval.fidelity.near_misses import BAR, texts_in
from eval.fidelity.page_tree import Node
from eval.fidelity.read_selection import COVERAGE, HEADS, context_row
from eval.fidelity.read_words import PageReader
from eval.fidelity.signs import text_of

TOO_MANY = 25  # matches listed of one part
REWORDED = 3  # messages listed that hold a part's words with other marks between them
FULL = 3  # a part with more matches than this has no conversation printed
HOW = {
    "exact": "Exact match: character for character.",
    "tolerant": "Tolerant match.",
    "transliteration": "Transliteration match (Cyrillic and Latin spelling).",
}
RELATED_SAID = (
    "Matched by identifier as the sources show it (phone numbers by their digits), plus identity"
    " links an expert confirmed. Messages from the same period as the conversation above."
)
UNRELATED = (
    "No related thread found. On this phone, that is a thread sharing an identifier other than the"
    " phone's own; anywhere else, one sharing at least two. A thread elsewhere that shares only one"
    " is not listed."
)

Table = tuple[list[str], list[list[str]]]
Said = str | list[str] | Table
Line = tuple[str, Said]  # the element a line is in, and what it says


def read(r: PageReader, box: Node, found: list[Node]) -> None:
    """The exhibits under the section's opening, each in its own box, in the order added."""
    want = r.exhibits.all
    for n, ex in zip(found, want, strict=False):
        if not n.is_a("div", "exhibit") or n.attrs.get("id") != ex.id:
            r.fault("wrong text", n, n.attrs.get("id", n.tag), ex.id)
        _exhibit(r, n, ex)
        r.whole(n)
    r.each(box, found[len(want) :], [])
    for ex in want[len(found) :]:
        r.fault("missing text", box, "", f"the exhibit {ex.label}")


def _exhibit(r: PageReader, box: Node, ex: Pasted) -> None:
    if wrong := r.exhibits.changed(ex):
        r.fault("wrong text", box, ex.label, wrong)
    lines = list(_lines(r, ex))
    kids = [k for k in _flat(box) if isinstance(k, Node)]
    for k, (tag, said) in zip(kids, lines, strict=False):
        if k.tag != tag:
            r.fault("wrong text", k, r.said(k), str(said))
            r.whole(k)
        elif isinstance(said, str):
            r.same(k, said)
        elif isinstance(said, list):
            r.each(k, k.find("li"), said)
            r.rest(k)
        else:
            r.each(k, k.find("th"), said[0])
            r.cells(k, [x for x in k.find("tr") if x.one("td")], said[1])
            r.rest(k)
    r.each(box, kids[len(lines) :], [])
    for _, said in lines[len(kids) :]:
        r.fault("missing text", box, "", str(said)[:300])
    if any(isinstance(k, str) and k.strip() for k in _flat(box)):
        r.fault("unread text", box, "words outside its lines")
    _marks(r, box, ex)


def _flat(box: Node) -> Iterator[Node | str]:
    for k in box.kids:
        if isinstance(k, Node) and k.is_a("div", "item"):
            yield from _flat(k)
        else:
            yield k


def _marks(r: PageReader, box: Node, ex: Pasted) -> None:
    """The words marked in each message are those the match names, and the record marked in each
    conversation is the match's."""
    matches = [(p, m) for p in ex.parts for m in p.matches]
    for item, (p, m) in zip(box.find("div", "item"), matches, strict=False):
        body = r.facts.recs[m.record].words
        said = [" ".join(r.said(x).split()) for x in item.find("mark")]
        want = [" ".join(body[a:b].split()) for a, b in m.spans]
        if said != want:
            r.fault("wrong text", item, f"marked: {' / '.join(said)}", " / ".join(want))
        if wrong := r.exhibits.exact(m, p):
            r.fault("wrong text", item, wrong, p.text)
        rows = [x for x in item.find("tr") if "target" in x.classes]
        places = [r.said(x.find("td")[-1]) for x in rows]
        if len(p.matches) <= FULL and places != [f"{m.source} {m.locator}"]:
            r.fault("wrong text", item, f"marked: {places}", f"{m.source} {m.locator}")


# ---------------------------------------------------------------- the lines of one exhibit


def _lines(r: PageReader, ex: Pasted) -> Iterator[Line]:
    x = r.exhibits
    yield "h3", ex.label
    yield (
        "p",
        f"Pasted by {ex.by} on {_when(ex.at)}; SHA-256 of the pasted text {ex.sha}; one quoted"
        f" message per {unit_of(ex)}.",
    )
    due = x.due(ex)
    if due:
        yield "div", f"Search again. {due}"
    else:
        yield "p", " ".join([x.sentence(ex), *r.quotes.twice(ex.id)])
    searched = any(p.sources for p in ex.parts)
    for p in ex.parts:
        aside = searched and x.aside(p)
        yield "h4", f"Part {p.number}, not counted" if aside else f"Quoted message {p.number}"
        yield "blockquote", p.text
        if not p.matches:
            yield from _missing(r, ex, p, aside, bool(due))
            continue
        found = {m.record for m in p.matches}
        there = x.every(p) if p.matches[0].method in ("exact", "tolerant") else found
        if not due and (found != there if len(found) < TOO_MANY else not found <= there):
            yield "p", f"(the words are in {len(there):,} messages, not only {len(found)})"
        k = len(p.matches)
        if k >= TOO_MANY:
            yield "p", f"{k} messages holding it are shown; check which one the exhibit means."
        elif k > 1:
            yield "p", f"Found in {k} messages. Each is shown; check which one the exhibit means."
        if k >= TOO_MANY:
            yield "p", _covered(r, ex, p, bool(due), there)
        for m in p.matches:
            yield from _match(r, p, m, k <= FULL)
        if k > FULL:
            yield (
                "p",
                "Too many matches to print each conversation here; open them on the review screen.",
            )


def _when(at: str) -> str:
    return f"{at[:10]} {at[11:19]} UTC"


def _missing(r: PageReader, ex: Pasted, p: Part, aside: bool, due: bool) -> Iterator[Line]:
    if aside:
        yield (
            "p",
            "Only a name, a time, or one word printed beside them: too little to say whether a"
            " message is in the records.",
        )
        return
    if not p.sources:
        yield (
            "p",
            "Not searched. No messages are imported in this case, so nothing was searched.",
        )
        return
    if same := r.exhibits.reworded(p):
        yield from _reworded(r, p, same)
        return
    # the same words with another symbol or number are not the part's words
    there = [i for i, how in r.exhibits.held(p.text)[0].items() if how != "near"]
    if there and not due:
        yield "p", f"(found: {', '.join(sorted(there)[:3])})"  # the page says it was not
    part = [
        r.facts.sources[s].file
        for s in p.sources  # a file removed since the search is not named
        if s in r.facts.sources and r.facts.sources[s].fidelity != _FULL_EXTRACTION
    ]
    left = (
        f" {'; '.join(part)} {'is' if len(part) == 1 else 'are'} not a full extraction: messages"
        " left out of a curated report were not available to search. See the draft request for the"
        " full extraction (Selection audit)."
        if part
        else ""
    )
    yield (
        "p",
        "Not found in the messages searched. This does not show that the message was never sent or"
        f" received.{left}",
    )
    yield "p", _covered(r, ex, p, due)
    if near := r.exhibits.other_signs(p):
        n = len(near)
        yield (
            "p",
            f"The same words with other symbols or numbers are in {n:,} message"
            f"{'' if n == 1 else 's'}.{_not_compared(r, p)} Check this line against the exhibit.",
        )
        yield "ul", _listed(r, near)


def _reworded(r: PageReader, p: Part, same: list[str]) -> Iterator[Line]:
    n = len(same)
    yield (
        "p",
        "Not found word for word. The same words with different punctuation are in"
        f" {n:,} message{'' if n == 1 else 's'}, so this line is not counted as found."
        f"{_not_compared(r, p)}",
    )
    yield "ul", _listed(r, same)


def _not_compared(r: PageReader, p: Part) -> str:
    front = r.exhibits.in_front(p)
    return (
        f" In at least one, {front} in front of the words was not compared: Mabillon cannot tell"
        " whether it is part of what the exhibit quotes."
        if front
        else ""
    )


def _listed(r: PageReader, ids: list[str]) -> list[str]:
    """The first messages of a list, each with its words, and how many more there are."""
    said = [r.facts.recs[i] for i in ids[:REWORDED]]
    more = [f"{len(ids) - REWORDED:,} more."] * (len(ids) > REWORDED)
    return [f"{f.source} {f.locator} (observed): {f.words}" for f in said] + more


_FULL_EXTRACTION = "full_extraction"


def _covered(r: PageReader, ex: Pasted, p: Part, due: bool, there: Collection[str] = ()) -> str:
    """What a search covered. The stored words stand for it only where it can't be counted again:
    a file it read has gone or changed since, or an older matcher made it."""
    if due and not (p.matcher == MATCHER and r.exhibits.same_files(ex)):
        return p.searched
    return searched_words(r, p, sum(r.facts.recs[i].source in p.sources for i in there))


def searched_words(r: PageReader, p: Part, many: int = 0) -> str:
    """What a search covered: each source's messages, counted again."""
    parts, total = [], 0
    for sid in sorted(p.sources):
        s = r.facts.sources[sid]
        held = [f for f in r.facts.recs.values() if f.kind == "message" and f.source == sid]
        at = sorted(f.ts_utc for f in held if f.ts_utc)
        total += len(held)
        span = f", {at[0][:10]} to {at[-1][:10]} UTC" if at else ""
        parts.append(
            f"{s.file} ({COVERAGE.get(s.fidelity, s.fidelity)}, {s.extraction.replace('_', ' ')}"
            f" extraction, {len(held):,} messages{span})"
        )
    more = (
        f" Found in {many:,} messages; the first {TOO_MANY} are shown, so this text is too common"
        " to place on its own."
        if many > TOO_MANY
        else ""
    )
    return (
        f"Searched the text of {total:,} messages in {len(parts)} source"
        f"{'' if len(parts) == 1 else 's'}: {'; '.join(parts)}. Matching tried exact, then tolerant"
        " (letter case, spacing and line breaks, quote and dash styles, Unicode form), then"
        " Cyrillic-Latin transliteration. Only message text was searched, not translations,"
        f" attachments, call logs, contacts or images. Matcher {p.matcher}.{more}"
    )


def _match(r: PageReader, p: Part, m: Match, full: bool) -> Iterator[Line]:
    f = r.facts.recs[m.record]
    s = r.facts.sources[m.source]
    yield (
        "p",
        f"{s.file} ({COVERAGE.get(s.fidelity, s.fidelity)}) {f.locator} {f.id} · tier derived"
        f" (found and verified by code, matcher {m.matcher})",
    )
    yield "blockquote", f.words
    yield "ul", _notes(r, p, m, f)
    if full:
        yield from _conversation(r, f)


def _notes(r: PageReader, p: Part, m: Match, f: Fact) -> list[str]:
    out = [HOW[m.method]]
    if m.method != "exact":
        kinds: dict[str, None] = {}
        for (a, b), (c, d) in zip(m.parts, m.spans, strict=True):
            kinds |= dict.fromkeys(differs(p.text[a:b], f.words[c:d]))
        if kinds:
            out.append(f"The exhibit and the message differ in: {', '.join(kinds)}.")
    before, after = p.text[: m.parts[0][0]].strip(), p.text[m.parts[-1][1] :].strip()
    if before or after:
        unsure = r.exhibits.unsure(p)
        out.append(
            "Exhibit text set aside, not compared"
            + (
                ""
                if unsure
                else " (a label, time or punctuation the exhibit prints around the message)"
            )
            + ": "
            + "; ".join(
                [f"before the quoted words {before}"] * bool(before)
                + [f"after them {after}"] * bool(after)
            )
            + "."
        )
        if unsure:
            out.append(
                "The match does not cover that text. Mabillon cannot tell whether it is a name or"
                " time printed beside the message or part of what the exhibit quotes."
            )
    gaps = [f.words[a[1] : b[0]].strip() for a, b in pairwise(m.spans)]
    if any(gaps):
        left = "; ".join(g for g in gaps if g)
        out.append(f"The exhibit leaves out words from this message: {left}.")
    at, end = text_of(f.words, m.spans)
    if f.words[at : m.spans[0][0]].strip() or f.words[m.spans[-1][1] : end].strip():
        out.append("The exhibit quotes only part of this message.")
    if len(texts_in(f.words)) > 1:
        out.append(
            f"This record holds two texts, apart by a line with {BAR}. The exhibit quotes one of"
            " them. Open the record in the tool that made the export to see both."
        )
    return out


# ---------------------------------------------------------------- its conversation


def _thread(r: PageReader, thread: str) -> tuple[str, str, int]:
    """A conversation's app and title, its phone and file, and its length."""
    app, title, phone, source = r.facts.threads[thread]
    held = r.facts.phones.get(phone or "")
    label = held.label if held and held.label else phone or "?"
    return (
        f"{app} thread {title or '(untitled)'}",
        f"{label} in {r.file_of(source)}",
        len(r.facts.in_thread(thread)),
    )


def _table(r: PageReader, rows: list[Fact]) -> Table:
    return HEADS, [context_row(r, f) for f in rows]


def _conversation(r: PageReader, f: Fact) -> Iterator[Line]:
    row = r.facts.in_thread(f.thread or "")
    i = row.index(f)
    a, b = max(0, i - AROUND), min(len(row), i + AROUND + 1)
    said, on, n = _thread(r, f.thread or "")
    at = sorted(x.ts_utc for x in row if x.ts_utc)
    span = f", {at[0]} to {at[-1]} UTC" if at else ""
    rest = f"; {a:,} earlier and {n - b:,} later not shown" if a or n > b else ""
    yield (
        "p",
        f"Conversation: {said} on {on}, {n:,} messages{span}. Showing {b - a}{rest}.",
    )
    yield "table", _table(r, row[a:b])
    times = sorted(x.ts_utc for x in row[a:b] if x.ts_utc)
    related = _related(r, f.thread or "")
    if not related:
        yield "p", UNRELATED
        return
    yield "h4", "Related threads between the same participants"
    yield "p", RELATED_SAID
    for other, shared in related:
        said, on, n = _thread(r, other)
        yield "p", f"{said} on {on} ({n:,} messages). Shares {', '.join(shared)}."
        there = [x for x in r.facts.in_thread(other) if x.utc]
        there.sort(key=lambda x: (x.ts_utc or "", x.id))
        near = [x for x in there if times and times[0] <= (x.ts_utc or "") <= times[-1]]
        if near:
            yield "table", _table(r, near[:RELATED])
            if len(near) > RELATED:
                yield "p", f"{len(near) - RELATED:,} more messages in the period."
            continue
        before = [x for x in there if times and (x.ts_utc or "") < times[0]][-1:]
        after = [x for x in there if times and (x.ts_utc or "") > times[-1]][:1]
        yield (
            "p",
            "No message in this thread falls in the same period."
            + (" The nearest before and after:" if before or after else ""),
        )
        if before or after:
            yield "table", _table(r, [*before, *after])


def _related(r: PageReader, thread: str) -> list[tuple[str, list[str]]]:
    """The other conversations with the same people, and what each shares with this one: on the
    same phone, an identifier that is not the phone's; elsewhere, two or more, one of them not
    this phone's. The person confirmed behind the phone's own account is the phone's too, and an
    account counts once with the person confirmed behind it."""
    x: CaseExhibits = r.exhibits
    mine, phone = x.people.get(thread, set()), r.facts.threads[thread][2]
    known = {i: f"person:{p}" for i, p in x.confirmed.items()}
    of = {i: party(a[1], a[0] or "") for i, a in r.facts.accounts.items()}
    ours = r.facts.db.execute("SELECT id FROM accounts WHERE device_id = ?", (phone,))
    own = {key for (i,) in ours for key in (of[i], known.get(i, ""))}
    behind = {(of[i], person) for i, person in known.items()}
    out = []
    for other, theirs in sorted(x.people.items()):
        both = mine & theirs
        if other == thread or not both - own:
            continue
        apart = both - {person for ident, person in behind if ident in both}
        if (phone is not None and r.facts.threads[other][2] == phone) or len(apart) > 1:
            out.append((other, _shared(r, both)))
    return out


def _shared(r: PageReader, keys: set[str]) -> list[str]:
    """The identifiers two conversations share, and the persons both are with, by name."""
    every = [key.partition(":") for key in keys]
    named = {(k, r.facts.people[said] if k == "person" else said) for k, _, said in every}
    return [said for _, said in sorted(named)]
