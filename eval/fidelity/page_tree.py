"""A rendered page as a small tree, and its visible text as runs a reader can be asked about.

Part of the citation tracer (trace_citations.py); imports nothing from core/ or ui/ on purpose.
A run is one stretch of text a person sees as a piece: a paragraph, a cell, a heading, a label.
Text a person sees only on hover or through a screen reader (a title, an aria-label, a
placeholder, a button's value) is in the run too, so nothing written on a page is left out.

In a run's text, « » stand around cited text (`<span class="q">`) and ⟦ ⟧ around a hover title or
label. They are written there as four code points no text may hold (Unicode noncharacters), so a
message that uses those signs itself cannot be mistaken for markup. `pattern` compiles a reading
pattern written with the printable signs.
"""

from __future__ import annotations

import re
from bisect import bisect_right
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from functools import cached_property
from html.parser import HTMLParser

Q0, Q1, T0, T1 = "\ufdd0", "\ufdd1", "\ufdd2", "\ufdd3"
GAP = "\ufdd8"  # where one block ends and the next begins
_SIGNS = str.maketrans({"«": Q0, "»": Q1, "⟦": T0, "⟧": T1})
_SHOW = str.maketrans({Q0: "«", Q1: "»", T0: "⟦", T1: "⟧"})

VOID = frozenset(
    "area base br col embed hr img input link meta source track wbr".split()
)  # fmt: skip
INLINE = frozenset(
    "a abbr b bdi br cite code em i label mark q s small span strong sub sup svg time u wbr".split()
)
# attributes a person reads: on hover, in an empty box, or through a screen reader
SAID = ("title", "aria-label", "alt", "placeholder", "value")
_NOT_TEXT = frozenset(("script", "style"))


@dataclass(eq=False)
class Node:
    tag: str
    attrs: dict[str, str]
    parent: Node | None = None
    kids: list[Node | str] = field(default_factory=list)
    _block: bool | None = None
    # its place in the page and its last descendant's, and the page's elements by tag
    at: int = -1
    last: int = -1
    tags: dict[str, tuple[list[int], list[Node]]] = field(default_factory=dict)

    @cached_property
    def classes(self) -> frozenset[str]:
        return frozenset(self.attrs.get("class", "").split())

    def all(self) -> Iterator[Node]:
        for k in self.kids:
            if isinstance(k, Node):
                yield k
                yield from k.all()

    def find(self, tag: str = "", cls: str = "") -> list[Node]:
        if tag and self.at >= 0:
            places, nodes = self.tags.get(tag, ([], []))
            mine = nodes[bisect_right(places, self.at) : bisect_right(places, self.last)]
            return [n for n in mine if n.is_a(tag, cls)]
        return [n for n in self.all() if n.is_a(tag, cls)]

    def one(self, tag: str = "", cls: str = "") -> Node | None:
        return next((n for n in self.all() if n.is_a(tag, cls)), None)

    def is_a(self, tag: str = "", cls: str = "") -> bool:
        return (not tag or self.tag == tag) and (not cls or set(cls.split()) <= self.classes)

    def up(self, tag: str = "", cls: str = "") -> Node | None:
        n = self.parent
        while n is not None and not n.is_a(tag, cls):
            n = n.parent
        return n

    @property
    def holds_block(self) -> bool:
        """Whether a block element stands anywhere inside it: such an element is walked into,
        whatever its own tag (a card that is one link)."""
        if self._block is None:
            self._block = any(
                (k.tag not in INLINE and k.tag not in VOID) or k.holds_block
                for k in self.kids
                if isinstance(k, Node)
                and k.tag != "svg"  # a drawing: its words, if any, are in line
            )
        return self._block

    def path(self) -> str:
        out: list[str] = []
        n: Node | None = self
        while n is not None and n.tag not in ("html", "body", "#page"):
            out.append(".".join([n.tag, *sorted(n.classes)]))
            n = n.parent
        return ">".join(reversed(out))


class _Parser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.root = Node("#page", {})
        self.at = self.root

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        n = Node(tag, {k: v or "" for k, v in attrs}, self.at)
        self.at.kids.append(n)
        if tag not in VOID:
            self.at = n

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.at.kids.append(Node(tag, {k: v or "" for k, v in attrs}, self.at))

    def handle_endtag(self, tag: str) -> None:
        n: Node | None = self.at
        while n is not None and n.tag != tag:
            n = n.parent
        if n is not None and n.parent is not None:
            self.at = n.parent

    def handle_data(self, data: str) -> None:
        self.at.kids.append(data)


def parse(page: str) -> Node:
    p = _Parser()
    p.feed(page)
    p.close()
    tags: dict[str, tuple[list[int], list[Node]]] = {}
    count = 0

    def number(n: Node) -> None:
        nonlocal count
        n.at, n.tags = count, tags
        places, nodes = tags.setdefault(n.tag, ([], []))
        places.append(count)
        nodes.append(n)
        count += 1
        for k in n.kids:
            if isinstance(k, Node):
                number(k)
        n.last = count - 1

    number(p.root)
    return p.root


def said_by(n: Node, but: str = "") -> str:
    """The words an element's own attributes say, marked as a title. but: a title's words, when
    something else stands for them."""
    if n.tag == "input" and n.attrs.get("type") == "hidden":
        return ""
    # a title beside an identical label is one text, said to two readers
    words = dict.fromkeys(n.attrs[a] for a in SAID if n.attrs.get(a) and n.attrs[a] != but)
    return "".join(f"{T0}{w}{T1}" for w in words)


Named = Callable[[str, str], str | None]


def inline_text(n: Node, named: Named | None = None, gap: str = "") -> str:
    """An inline element's text, its cited spans and titles marked. named: given an element's
    title and its text, what stands for the two together (a case id shown by name), or None.
    gap: a sign put around each piece but cited words, which a page may draw apart."""
    if n.tag in _NOT_TEXT:
        return ""
    if n.tag == "br":
        return f" {said_by(n)}"
    inner = "".join(k if isinstance(k, str) else inline_text(k, named, gap) for k in n.kids)
    if n.tag == "span" and "q" in n.classes:
        inner = f"{Q0}{inner}{Q1}"
    if named is not None and n.attrs.get("title"):
        stands = named(n.attrs["title"], inner)
        if stands is not None:
            return stands + said_by(n, n.attrs["title"])
    apart = "" if n.tag == "span" and "q" in n.classes else gap
    return apart + said_by(n) + inner + apart


def fold(s: str) -> str:
    """Runs of spaces and line breaks as one space, as a browser shows them. The exact spacing
    of cited text is another check's (Tracer.spans)."""
    return " ".join(s.split())


def text_of(n: Node, named: Named | None = None, gap: str = " ") -> str:
    """Everything an element says, its blocks parted by spaces (or by another sign)."""
    if n.tag in _NOT_TEXT:
        return ""
    if n.tag in INLINE and not n.holds_block:
        return fold(inline_text(n, named, gap.strip()))
    parts = [said_by(n)]
    for k in n.kids:
        if isinstance(k, str):
            parts.append(k)
        elif k.tag in INLINE and not k.holds_block:
            parts.append(inline_text(k, named, gap.strip()))
        else:
            parts += [gap, text_of(k, named, gap), gap]
    out = fold("".join(parts))
    return f"{Q0}{out}{Q1}" if n.tag == "span" and "q" in n.classes else out


def plain(s: str) -> str:
    """A run's text with the marks as printable signs, for a finding."""
    return s.translate(_SHOW)


def marked(s: str) -> str:
    """Text written with the printable signs, with the real marks."""
    return s.translate(_SIGNS)


def words_only(s: str) -> str:
    """A run's visible words: titles dropped, marks taken off."""
    return fold(re.sub(f"{T0}[^{T1}]*{T1}", "", s).replace(Q0, "").replace(Q1, ""))


_SLOT = re.compile(r"\{(\w+)([#*]?)\}")
_MARKS = f"{Q0}{Q1}{T0}{T1}"


def pattern(written: str) -> re.Pattern[str]:
    """A reading pattern: Mabillon's sentence as written, « » around cited text, ⟦ ⟧ around a
    title, and slots: {name} any words without marks, {name#} a whole number, {name*} anything.
    ( | ) ? stand for themselves only after a backslash; without one they group, as in a regular
    expression: "message(s|)", "(; the rest)?"."""
    out, at = [], 0

    def lit(s: str) -> str:
        s = marked(s)
        parts = re.split(r"(\\.|[()|?])", s)
        return "".join(
            p if p in ("(", ")", "|", "?") else re.escape(p[1:] if p[:1] == "\\" else p)
            for p in parts
            if p
        )

    for m in _SLOT.finditer(written):
        out.append(lit(written[at : m.start()]))
        body = {"": f"[^{_MARKS}]*?", "#": r"\d+(?:,\d{3})*", "*": ".*?"}[m[2]]
        out.append(f"(?P<{m[1]}>{body})")
        at = m.end()
    out.append(lit(written[at:]))
    return re.compile("".join(out), re.DOTALL)
