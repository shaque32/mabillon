from __future__ import annotations

import re
from dataclasses import dataclass, field
from functools import lru_cache

from core.claims import safe_type
from core.claims.whole.dates import days_in
from core.claims.whole.words import _ZERO, _quoted_spans


@dataclass
class Entry:
    i: int
    label: str | None
    page: int | None
    text: str
    pieces: list[tuple[int, int]] = field(default_factory=list)
    rows: bool = False

    def piece(self, n: int) -> str:
        s, e = self.pieces[n - 1]
        return self.text[s:e]


_CLOCK_AT_START = re.compile(
    r"\s*(?:(?:on|at)\s+)?(?:\d{1,2}[:.]\d{2}(?::\d{2})?(?!\d)|\d{3,4}\s*(?:hrs?|hours|h)\b|\d{1,2}\s*[ap]\.?m\b"
    r"|\d{1,2}[/-]\d{1,2}(?:[/-]\d{2,4})?(?!\d))",
    re.I,
)


_SPEAKER = re.compile(
    r"\s*[\"“]?[A-Z@(+\d][^:\n]{0,40}(?:[(\[]\s*\d{1,2}:\d\d[^)\]\n]{0,14}[)\]])?:(?:\s|$)"
)


_BULLET = re.compile(r"\s*(?:[•●▪◦‣⁃*]\s+\S|[-–—]\s+[\"“(\[]?[A-Z0-9$#@])")


_ITEM = re.compile(r"\s*(?:\(?[a-zA-Z0-9]{1,3}[.)]|[•●▪*–—-])\s+\S")


_GAP = re.compile(r"(?<=\S)(?:[ \t]{2,}|\t)(?=\S)")


_OWN_NUMBER = re.compile(
    r"\s*(?:\(\d{1,3}[a-z]?\)|\d{1,3}[a-z]?[.)]|¶\s*\d{1,3}\.?"
    r"|\d{1,3}(?:\.\d{1,3}){1,3}\.?(?=\s{2,}|\t|\s+(?:[A-Z][a-z]|[\"“(\[]|[AI]\s)))\s+"
)


_NOTE_NUMBER = re.compile(r"\s*(?:\d{1,2}|[*†‡§]|[¹²³⁴⁵⁶⁷⁸⁹⁰]+)[ \t]+(?=[A-Z“\"])")


def _columns(line: str) -> bool:
    """The line holds columns: a wide gap that is not the one after a number or a full stop."""
    for rx in (_OWN_NUMBER, _NOTE_NUMBER):
        line = rx.sub("", line, count=1) if rx.match(line) else line
    line = re.sub(r"^\s*(?:\(?[a-zA-Z]{1,3}[.)]|[•●▪*–—-])\s+", "", line)
    return any(
        not re.search(r"[.!?:][\"”’)]?$", line[: m.start()])
        or re.search(r"\b[ap]\.m\.$", line[: m.start()])
        for m in _GAP.finditer(line)
    ) or bool(re.match(r"\s*[A-Z][^:\n]{0,40}:[ \t]{2,}\S", line))


_ENDS_SENTENCE = re.compile(r"[.!?][\"”’)\]]*\s+(?=[\"“‘(\[]?[A-Z0-9])")


_SHORTENED = re.compile(
    r"(?:^|[\s(\"“])(?:Mr|Mrs|Ms|Dr|Hon|Rev|Det|Dets|Sgt|Lt|Capt|Cpl|Cmdr|Dep|Ofc|Off|Ofcr|Insp|Inv|Agt|Prof|Jr|Sr|St|Ave|Blvd"
    r"|Rd|Hwy|Apt|Ste|Inc|Co|Corp|Ltd|Bros|No|Nos|Ex|Exh|Exs|Att|App|Fig|Tab|para|paras|par|pp?|ch|sec|art|vol|approx|ca|cf"
    r"|(?-i:vs?)|etc|al|e\.g|i\.e|ext|tel|Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sept?|Oct|Nov|Dec|Mon|Tues?|Wed|Thurs?|Fri|Sat|Sun)\.[\"”)]*$",
    re.I,
)


_MAY_END = re.compile(
    r"\b(?:Jr|Sr|St|Ave|Blvd|Rd|Dr|Ct|Ln|Hwy|Inc|Co|Corp|Ltd|Bros|LLC|etc|al|hrs?|mins?|secs?|approx|supp)\.[)\]]*$",
    re.I,
)


_INITIAL = re.compile(r"(?:^|[\s(.])[A-Z]\.$")


_OPENS_SENTENCE = re.compile(
    r"(?:On|At|In|The|He|She|It|They|This|That|These|There|When|After|Before|No|Nobody|Both|I)\s"
)


_HALF_DAY = re.compile(r"\b[ap]\.\s?m\.[\"”)]*$", re.I)


_RUNS_ON = re.compile(  # a line that ends so goes on in the next
    r"[,;]\s*$|\b(?:and|or|but|of|the|an?|to|in|for|on|at|by|from|with|between|until|through|than|as|that|which|who|his|her|their|its|my|is|are|was|were|had|has"
    r"|Jan(?:uary)?|Feb(?:ruary)?|March|Mar|April|Apr|May|June?|July?|Aug(?:ust)?|Sept?(?:ember)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)\.?\s*$"
)


_VERB = re.compile(
    r"\b(?:is|are|was|were|been|has|have|had|did|does|do|can|cannot|could|will|would|may|might|sent|said|says|told|took|wrote"
    r"|reads?|made|began|begins|ran|came|went|got|gave|left|put|saw|met|kept|held|found|shows?|lists?|adv|states?|[a-z]{2,}ed)\b"
)


def sentences(text: str) -> list[tuple[int, int]]:
    """Sentence spans of running text. A stop inside a quotation, after a short form or an initial,
    or after "p.m." with no verb before it ("At 4:05 p.m. DOE called") ends no sentence."""
    held = [(a, b - 1) for a, b in _quoted_spans(text) if b - a < 1200]
    out, start = [], 0
    for m in _ENDS_SENTENCE.finditer(text):
        stop = m.start() + len(m.group(0).rstrip())
        said = text[start:stop]
        if any(a < m.start() and stop <= b for a, b in held):
            continue
        plain = said.rstrip('"”’)]')
        opens = _OPENS_SENTENCE.match(text, m.end()) is not None
        if (
            len(said.split()) < 3
            or _SHORTENED.search(plain)
            and not said.endswith(("”", '"'))
            and not (opens and _MAY_END.search(plain))
        ):
            continue
        in_quote = said[-1:] in '"”' and _VERB.search(said) is not None
        if _INITIAL.search(plain) and not in_quote and not opens:
            continue
        if _HALF_DAY.search(plain) and (not _VERB.search(said) or text[m.end()] in "(["):
            continue
        out.append((start, stop))
        start = m.end()
    return [*out, (start, len(text))]


def cut(text: str, width: int) -> tuple[list[tuple[int, int]], bool]:
    """The pieces a reader can point at: a table row or a line of a transcript, else a sentence.
    Every piece is a slice of the text; a wrong cut only makes a piece longer or shorter."""
    begin = m.end() if (m := _OWN_NUMBER.match(text)) and m.end() < len(text) else 0
    lines, at = [], begin
    for ln in text[begin:].split("\n"):
        lines.append((at, at + len(ln), ln))
        at += len(ln) + 1
    lines = [x for x in lines if x[2].strip()]
    groups: list[list[tuple[int, int, str]]] = []
    talk = (
        sum(_SPEAKER.match(ln) is not None for *_, ln in lines) > 1
    )  # a talk or a list of fields, a line for each
    for k, (s, e, ln) in enumerate(lines):
        first = ln.split()[0]
        prev = lines[k - 1][2] if k else ""
        room = (
            len(prev) + 1 + len(first) < 0.82 * width
        )  # the page had room for the word: a line of its own
        goes_on = first[0].islower() or first[0] in ")]" or _RUNS_ON.search(prev)
        own = (
            k == 0
            or _columns(ln)
            or _BULLET.match(ln) is not None
            or talk
            and _SPEAKER.match(ln) is not None
            or room
            and (
                _ITEM.match(ln) is not None
                or _CLOCK_AT_START.match(ln) is not None
                or _SPEAKER.match(ln) is not None
                or not goes_on
                and not (_columns(prev) and len(ln) < 30)
            )
        )
        if own or not groups:
            groups.append([(s, e, ln)])
        else:
            groups[-1].append((s, e, ln))
    pieces, rows = [], False
    for g in groups:
        s, e, first = g[0][0], g[-1][1], g[0][2]
        row = (
            _columns(first)
            or len(groups) > 1
            and e - s < 400
            and (_CLOCK_AT_START.match(first) is not None or _SPEAKER.match(first) is not None)
        )
        rows = rows or row
        pieces += [(s, e)] if row else [(s + a, s + b) for a, b in sentences(text[s:e])]
    out = []
    for s, e in pieces:
        while s < e and text[s].isspace():
            s += 1
        while e > s and text[e - 1].isspace():
            e -= 1
        if s < e:
            out.append((s, e))
    return out or [(0, len(text))], rows


@lru_cache(maxsize=50_000)
def shown(text: str, rows: bool = False) -> str:
    """A slice as a reader sees it: line ends folded, a word parted at a line's end in one piece,
    columns marked."""
    text = "".join(c for c in text if c not in _ZERO).replace("\x02", "-")
    text = re.sub(r"(?<=[^\W\d_]-)[ \t]*\n\s*(?=[a-z])", "", text)
    if rows:
        text = _GAP.sub(" | ", text)
    return " ".join(text.split())


class Doc:
    def __init__(self, d: dict):
        got = [
            p
            for p in d.get("paragraphs") or []
            if isinstance(p.get("text"), str) and p["text"].strip() and p.get("i") is not None
        ]
        widths = sorted(len(ln) for p in got for ln in p["text"].split("\n")[:-1])
        width = widths[int(len(widths) * 0.8)] if widths else 90
        self.entries: dict[int, Entry] = {}
        for p in got:
            own = _OWN_NUMBER.match(p["text"])
            e = Entry(
                p["i"],
                str(p.get("label") or (own[0].strip() if own else "")) or None,
                p.get("page"),
                p["text"],
            )
            e.pieces, e.rows = cut(e.text, max(40, width))
            self.entries[e.i] = e
        self.order = list(self.entries)
        self.texts = {i: e.text for i, e in self.entries.items()}
        self.defs: list | None = None
        self.called: tuple[str, ...] = ()  # the places the first reader gave for a person
        self.whos: dict[tuple, list] = {}
        self.kinds: dict[str, str] | None = None
        self.somebody: dict[str, bool] = {}
        self.writers: dict[str, bool] = {}
        self.things: int | None = None
        self.joined: dict[bool, tuple[str, list[tuple[int, int, int]]]] = {}
        self.quotes: list[tuple[str, int, int, int]] | None = None
        self.labels = safe_type.defined_labels(e.text for e in self.entries.values())
        # full dates of the document's own account: the years its events lie in
        self.years = {y for e in self.entries.values() for m in days_in(e.text) if (y := m.year)}

    def name(self, i: int, n: int) -> str:
        return f"P{i}.{n}"

    def show(self, i: int) -> str:
        e = self.entries[i]
        head = ", ".join(
            x
            for x in (f"printed {e.label}" if e.label else "", f"page {e.page}" if e.page else "")
            if x
        )
        body = "\n".join(
            f"P{i}.{n} {shown(e.text[s:t], e.rows)}" for n, (s, t) in enumerate(e.pieces, 1)
        )
        return f"[P{i}]{' ' + head if head else ''}\n{body}"
