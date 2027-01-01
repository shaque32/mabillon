from __future__ import annotations

import math
import re
from collections import defaultdict

from core.audit._llm_json import PROMPTS_DIR, load_prompt
from core.claims.whole.claim import Cite
from core.claims.whole.dates import Day, days_in
from core.claims.whole.document import Doc, shown
from core.claims.whole.marks import _SURELY_PHONE, loose
from core.claims.whole.names import _BELIEF, _BELIEF_KEPT, held_by, taken, veiled
from core.claims.whole.sources import _has, confirmed, otherwise
from core.claims.whole.state import _HEADING, _NOT_PHONE, Mask, State

# signed files; until they are there the reader cannot be switched on
PROMPTS = PROMPTS_DIR / "whole"


FILES = (
    "write",
    "facts",
    "gaps",
    "check",
    "alone",
    "rules",
    "list",
    "faults",
)  # .md; the first five are asked


FILLED = ("document", "part", "claims")  # what a request puts in its prompt


# A document is shown whole up to this length (about 20 pages); of a longer one, the entries that
# count.
CONTEXT_CHARS = 40_000


def parts_of(doc: Doc, holds: tuple[int, int]) -> list[list[int]]:
    """The document in as few runs of entries as calls that each hold so much text and so many
    claims need."""
    size = {
        i: max(len(e.text) / holds[0], (len(e.pieces) if e.rows else len(e.text) / 115) / holds[1])
        for i, e in doc.entries.items()
    }
    k = max(1, math.ceil(sum(size.values()) - 0.05))
    share, out, now = sum(size.values()) / k, [[]], 0.0
    for i in doc.order:
        if out[-1] and len(out) < k and now + size[i] / 2 > share * len(out):
            out.append([])
        out[-1].append(i)
        now += size[i]
    return out


_NAMES_IT = re.compile(
    r"\(\s*(?:the\s+)?[\"“][^\"”]{2,60}[\"”]|hereinafter|hereafter|referred\s+to\s+(?:as|below)|a\.?k\.?a\b"
    r"|\ball\s+(?:times|dates)\b|\btimes\s+(?:are|below)|^\s*(?:Table|Exhibit|Figure|Appendix|Key|Legend)\b",
    re.I | re.M,
)


_TOKEN = re.compile(
    r"(?<!\w)(?:[A-Z][\w’'-]+(?:\s+(?:[A-Z][\w’'-]*|\d{1,3}\b))*|[\w.+-]*\d[\w-]*\d[\w-]*|@[\w.]+)"
)


def context(doc: Doc, part: list[int], body: dict[int, str], cited: set[int]) -> list[int]:
    """The entries shown for a part: all of them, or in a long document its own; those its claims
    cite; those that first name what it speaks of (a person, a label, a number), or that it names
    by their printed number; those that say what a label stands for; and its neighbours, as many as
    fit."""
    long = {i: len(body.get(i) or doc.show(i)) + 1 for i in doc.order}
    if sum(len(doc.show(i)) + 1 for i in doc.order) <= CONTEXT_CHARS:
        return doc.order
    mine, first = set(part), {}
    for i in doc.order:
        for t in _TOKEN.findall(doc.entries[i].text):
            first.setdefault(t.lower(), i)
    named = {
        m for i in part for m in re.findall(r"\bparagraphs?\s+(\d+)", doc.entries[i].text, re.I)
    }
    weight = defaultdict(int)
    for t in {t.lower() for i in part for t in _TOKEN.findall(doc.entries[i].text)}:
        weight[first[t]] += 1
    a, z = doc.order.index(part[0]), doc.order.index(part[-1])
    far = {i: (a - k if k < a else 3 * (k - z)) for k, i in enumerate(doc.order)}

    def rank(i: int) -> tuple:
        e = doc.entries[i]
        if i in cited or (e.label or "").strip("().¶ ") in named:
            return 0, far[i]
        if _NAMES_IT.search(e.text) and len(e.text) < 1500:
            return 1, far[i]
        return (2, -weight[i], far[i]) if weight[i] > 1 and len(e.text) < 3000 else (3, far[i])

    room = CONTEXT_CHARS - sum(len(doc.show(i)) for i in part)
    for i in sorted((i for i in doc.order if i not in mine), key=rank):
        if long[i] <= room:
            room -= long[i]
            mine.add(i)
    return [i for i in doc.order if i in mine]


def laid_out(st: State, part: list[int], body: dict[int, str]) -> str:
    doc, out, last = st.doc, [], None
    for i in context(
        doc, part, body, {x.paragraph for j in part for c in st.live(j) for x in c.cites}
    ):
        if last is not None and doc.order.index(i) != doc.order.index(last) + 1:
            out.append("[... entries left out here ...]")
        out.append(body.get(i) or doc.show(i))
        last = i
    return "\n".join(out)


def template(name: str) -> str:
    """A prompt file with the texts it shares with the others put in. {{document}}, {{part}} and
    {{claims}} stay."""

    def read(n: str) -> str:
        return load_prompt(f"{n}.md", PROMPTS).strip()

    return (
        re.sub(r"\{\{(\w+)\}\}", lambda m: m[0] if m[1] in FILLED else read(m[1]), read(name))
        + "\n"
    )


def prompt(name: str, **values: str) -> str:
    """The request: in one pass, so that no words of the document are taken for a place to fill."""
    return re.sub(r"\{\{(\w+)\}\}", lambda m: values[m[1]], template(name))


def whose_part(doc: Doc, part: list[int]) -> str:
    if part == doc.order:
        return "Your part is the whole document."
    runs: list[list[int]] = []
    for i in part:
        if runs and doc.order.index(i) == doc.order.index(runs[-1][-1]) + 1:
            runs[-1].append(i)
        else:
            runs.append([i])
    named = ", ".join(f"P{r[0]}" if len(r) == 1 else f"P{r[0]} to P{r[-1]}" for r in runs)
    return (
        f"Your part is {'the entry' if len(part) == 1 else 'the entries'} {named}. The rest of "
        f"the document is there for you "
        "to read; other readers answer for it."
    )


def write_request(st: State, part: list[int]) -> str:
    return prompt("write", document=laid_out(st, part, {}), part=whose_part(st.doc, part))


def _glimpse(x: Cite, wanted: tuple[Day, ...] = ()) -> str:
    """A place in short: its first words, or those around the day it gives."""
    words, most = shown(x.words), 140 if x.by == "reader" else 90
    found = days_in(words) if x.gives == "date" else ()
    day = next(
        (d for d in found if any(d.days & w.days for w in wanted)), found[0] if found else None
    )
    at = max(0, day.e - most) if day and day.e > most else 0
    return ("…" if at else "") + words[at : at + most]


def sheet(st: State, part: list[int], judge: bool = True) -> tuple[dict[int, str], dict[str, Mask]]:
    """Each entry of the part with its claims beneath it, and what is hidden in them. To a reader
    who is to `judge` the claims it says which want a verdict and what is odd about them, and hides
    every day, person, phone, number and account from another place that no two readers have read
    yet, so that he reads it for himself."""
    doc, body = st.doc, {}
    masks: dict[str, Mask] = {}
    for i in part:
        lines, claims = [doc.show(i)], sorted(st.live(i), key=lambda c: (c.pieces, c.n))
        hide = {
            c.n: [f for f in taken(doc, c) if not confirmed(c, f) and not otherwise(c, f)]
            if judge
            else []
            for c in claims
        }
        mine: dict[str, Mask] = {}
        marks: dict[int, str] = {}
        for c in claims:
            for f in hide[c.n]:
                key = next((k for k, m in mine.items() if m.hides(f)), None)
                if key is None:
                    n = sum(m.of.kind == f.kind for m in mine.values())
                    key = (
                        f"{i}{chr(97 + n) if n < 26 else 'z' * (n - 24)}"
                        if isinstance(f, Day)
                        else f"{i}-{f.kind}" + (f"-{n + 1}" if n else "")
                    )
                    mine[key] = Mask([], f, c.text[f.s : f.e])
                marks[id(f)] = key
                if c.n not in mine[key].claims:
                    mine[key].claims.append(c.n)
        masks |= mine
        secret = [m.of for m in mine.values()]
        for c in claims:
            why, hidden, text = st.needs(c) if judge else [], hide[c.n], c.text
            for f in sorted(hidden, key=lambda f: -f.s):
                text = text[: f.s] + f"⟦{marks[id(f)]}⟧" + text[f.e :]
            took = [x for x in c.cites if not any(held_by(h, x.words) for h in hidden)]
            at = ",".join(map(str, c.pieces))
            line = f"  #{c.n}{'?' if why else ''} ({c.type}; {i}.{at}) {text}"
            if took:
                line += " ⟵ " + "; ".join(
                    f"P{x.paragraph}.{x.piece} “{_glimpse(x, days_in(c.text))}”" for x in took
                )
            lines.append(line)
            if why:

                def veil(t: str, quoted: bool = True, hidden: list = hidden) -> str:
                    return veiled(doc, t, hidden, quoted)

                if c.before:
                    lines.append(
                        f"      changed by a reader for “{veil(c.before[1])}”; it read: "
                        f"{veil(c.before[0], False)}"
                    )
                lines += [
                    f"      another reader, for “{veil(w)}”, would have it read: {veil(t, False)}"
                    for w, t in c.others
                ]
                lines += [
                    f"      a reader who held only this claim could not tell: {veil(x)}"
                    for x in c.unclear
                ]
                lost = [
                    w
                    for w in c.lost
                    if not any(
                        _has(w, x.text) or _BELIEF.fullmatch(w) and _BELIEF_KEPT.search(x.text)
                        for x in st.live(i)
                        if x is not c and set(x.pieces) & set(c.pieces)
                    )
                ]
                lines += [
                    f"      must change: {veil(f)}"
                    for f in [*c.fails, *(w for w in why if "cannot stay" in w)]
                ]
                lines += [
                    f"      must change: it rests on “{g}” and does not say which: say between "
                    f"whom, in what app and of which days, as far as the document "
                    "tells. If the document leaves it open, name those it tells of before, say "
                    "that it does not say which, and put it under open"
                    for g in loose(c.text)[:1]
                ]
                lines += [
                    f"      note: {veil(f)}"
                    for f in [
                        *c.notes,
                        *(f"its sentence says “{w}”, the claim does not" for w in lost[:3]),
                    ]
                ]
        for x in st.claims.values():
            if x.gone and x.p == i and not _NOT_PHONE.search(x.gone):
                lines.append(
                    f"  taken out by a reader ({veiled(doc, x.gone, secret, True)}): "
                    f"{veiled(doc, x.text, secret)}"
                )
        aside = defaultdict(list)
        for k in range(1, len(doc.entries[i].pieces) + 1):
            if (i, k) in st.apart and not st.told(i, k):
                aside[st.apart[(i, k)]].append(k)
        if aside:
            lines.append(
                "  apart: "
                + "; ".join(f"{i}.{','.join(map(str, v))} ({k})" for k, v in aside.items())
            )
        for j, _, what in st.open:
            if j == i:
                lines.append(f"  left open: {veiled(doc, what, secret, True)}")
        for k in range(1, len(doc.entries[i].pieces) + 1):
            if (i, k) in st.missed:
                lines.append(
                    f"  a reader found facts of {i}.{k} in no claim: "
                    f"{veiled(doc, st.missed[(i, k)], secret, True)}"
                )
        if quiet := st.silent(i):
            lines.append(
                "  note: in no claim and not apart: " + ", ".join(f"P{i}.{k}" for k in quiet)
            )
        if gone := st.unsaid(i):
            lines.append(
                "  note: no claim here has " + ", ".join(f"“{w}” ({i}.{k})" for k, w in gone[:12])
            )
        odd = [
            k
            for v in aside.values()
            for k in v
            if _SURELY_PHONE.search(shown(doc.entries[i].piece(k)))
            and not _HEADING.search(st.apart[(i, k)])
        ]
        if odd:
            lines.append(
                "  note: put apart though it may speak of phone evidence: "
                + ", ".join(f"P{i}.{k}" for k in odd)
            )
        body[i] = "\n".join(lines)
    return body, masks
