"""Paragraphs that the page cuts in two, read as one.

The app keeps one row for each piece of a page. A sentence that goes on over the page can so stand
in two rows, and a claim about it would be filed under half of it. The reader is shown the two as
one entry (`joined`), and a claim is filed under the row that holds most of its words
(`places`)."""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from core.contracts import GovDocParagraph
from core.ingest.govdoc import CutEnds

_ENDS = re.compile(r"[.!?:;][\"'”’)\]]*\s*$")
_NOTE = re.compile(r"\s*(?:\d{1,2}|[*†‡])\s*(?:\n|\s[A-Z])")  # a footnote at the foot of the page
_ITEM = re.compile(r"\s*(?:\d+(?:\.\d+)+|\d+\.|\(\w{1,3}\))\s")  # "1.1  On ...", "(b) On ..."
_ROW = re.compile(r"\S+(?: \S+)*(?:(?: {2,}|\t)\S+(?: \S+)*){2,}\s*$")  # three cells or more
_HEADING_WORDS = 8  # a row this short is a heading or a table's cell, not a sentence cut in two


@dataclass(frozen=True)
class Whole:
    """One entry: the rows it is made of, and their text, one after the other."""

    rows: tuple[GovDocParagraph, ...]

    @property
    def text(self) -> str:
        return "\n".join(r.text for r in self.rows)

    def places(self, words: str) -> list[tuple[GovDocParagraph, int, int]]:
        """Where these words stand, line breaks aside: in one row, or over the cut in two. Empty
        when they do not stand in it."""
        found = re.search(r"\s*".join(map(re.escape, "".join(words.split()))), self.text)
        if not words.strip() or found is None:
            return []
        out, at = [], 0
        for r in self.rows:
            s, e = max(found.start() - at, 0), min(found.end() - at, len(r.text))
            if s < e and r.text[s:e].strip():
                out.append((r, s, e))
            at += len(r.text) + 1
        return out


def _capitals(p: GovDocParagraph) -> bool:
    """Prose of a form that prints everything in capitals, where no small letter tells a sentence
    that goes on from a heading."""
    return p.text.isupper() and len(p.text.split()) > 10


def _new_after_a_row(a: GovDocParagraph, b: GovDocParagraph) -> bool:
    """A table's row has no full stop, so one that ends "tarp is on" looks cut. Only words that open
    in lower case go on with it."""
    return (
        bool(_ROW.match(a.text.rstrip().rsplit("\n", 1)[-1])) and not b.text.lstrip()[:1].islower()
    )


def _goes_on(a: GovDocParagraph, b: GovDocParagraph, cuts: Mapping[str, CutEnds]) -> bool:
    if b.govdoc_id != a.govdoc_id or len(a.text.split()) <= _HEADING_WORDS:
        return False
    if b.para_no == a.para_no:
        return True
    if _new_after_a_row(a, b):
        return False
    if b.label is not None or _ITEM.match(b.text) or _NOTE.match(b.text):
        return False
    cut_a, cut_b = cuts.get(a.id, CutEnds()), cuts.get(b.id, CutEnds())
    if cut_a.ends and cut_b.opens:
        return True
    return b.page != a.page and _capitals(a) and _capitals(b) and not _ENDS.search(a.text)


def joined(rows: Sequence[GovDocParagraph], cuts: Mapping[str, CutEnds]) -> list[Whole]:
    """The rows in order, those that hold one paragraph between them as one entry. Notes at the
    foot of the page may stand between its halves; they stay entries of their own."""
    out: list[list[GovDocParagraph]] = []
    open_at: int | None = None  # the entry whose sentence may still go on
    for r in rows:
        if open_at is not None and _goes_on(out[open_at][-1], r, cuts):
            out[open_at].append(r)
            continue
        out.append([r])
        if open_at is None or not (r.label is None and _NOTE.match(r.text)):
            open_at = len(out) - 1
    return [Whole(tuple(rs)) for rs in out]
