from __future__ import annotations

import re
from dataclasses import dataclass, field
from functools import lru_cache
from typing import NamedTuple

from core.claims import extract as ex
from core.claims import written
from core.claims.places import Place
from core.claims.whole.dates import Day
from core.claims.whole.document import Doc
from core.claims.whole.who import Who
from core.claims.whole.words import _quoted_spans, fold
from core.contracts import ClaimType

TYPES = [t.value for t in ClaimType]


@dataclass
class Cite:
    paragraph: int
    piece: int
    words: str  # a slice of the paragraph
    gives: str = "other"
    by: str = "reader"  # or "code"

    def out(self) -> dict:
        return {"paragraph": self.paragraph, "words": self.words, "gives": self.gives}


class Read(NamedTuple):
    """What one reader took a day, a person, a phone, a number or an account of the claim to be."""

    call: str
    of: Day | Who  # as the claim had it when he read
    got: Day | Who | None  # what he read; None: the document leaves it open
    alone: bool = True  # he read it himself, without being shown what the claim has


@dataclass
class Claim:
    n: int
    p: int
    pieces: tuple[int, ...]
    text: str
    type: str
    cites: list[Cite]
    author: str  # the call that wrote this wording
    ok_by: set = field(default_factory=set)
    reads: list[Read] = field(default_factory=list)
    before: tuple[str, str] | None = None  # the wording it replaced, and why
    gone: str | None = None  # why it was taken out
    fails: list = field(default_factory=list)  # why code would throw it out
    notes: list = field(default_factory=list)  # what code finds odd
    lost: list = field(default_factory=list)  # words of its sentence that it leaves out
    turn: int = 1  # the round this wording is from
    others: list = field(
        default_factory=list
    )  # (why, text): what another reader of the same round would have it read
    marks: list = field(
        default_factory=list
    )  # what the examiner should look at, if it is kept as it is
    unclear: list = field(
        default_factory=list
    )  # what a reader who held only this claim could not tell
    told: list = field(
        default_factory=list
    )  # the same, also when the next reader has passed the claim as it was
    read_alone: bool = False


def span_of(doc: Doc, c: Claim) -> str:
    """The paragraph's exact words the claim comes from: its pieces, and what stands between them
    if little does."""
    e = doc.entries[c.p]
    ps = sorted(c.pieces)
    s, t = e.pieces[ps[0] - 1][0], e.pieces[ps[-1] - 1][1]
    if t - s <= 900:
        return e.text[s:t]
    best = max(ps, key=lambda n: overlap(c.text, e.piece(n)))
    return e.piece(best)


_WORD = re.compile(r"[^\W_]+(?:['’.@-][^\W_]+)*")


_COMMON = frozenset(
    "the a an and or of to in on at by for from with as is are was were be been that this it its "
    "his her their he she "
    "they i my me we our you your not no said also had has have did does do which who whom whose "
    "but if then than so "
    "there about into after before between during over under up down out affiant officer "
    "detective believes states".split()
)


@lru_cache(maxsize=50_000)
def content(text: str) -> frozenset[str]:
    return frozenset(
        w
        for w in (x.lower().rstrip("'s") for x in _WORD.findall(fold(text)))
        if w not in _COMMON and len(w) > 1
    )


def overlap(claim: str, piece: str) -> float:
    a, b = content(claim), content(piece)
    return len(a & b) / max(1, min(len(a), len(b)))


def unquoted(text: str) -> str:
    """The text without its quoted words; a label in quote marks stays."""
    out, at = [], 0
    for a, b in _quoted_spans(text):
        inner = text[a + 1 : b - 1]
        out += [text[at:a], inner if len(inner) > 2 and not re.search(r"[a-z]", inner) else '""']
        at = b
    return "".join(out) + text[at:]


def as_dict(c: Claim, doc: Doc) -> dict:
    return {
        "paragraph": c.p,
        "text": c.text,
        "type": c.type,
        "span": span_of(doc, c),
        "from": [x.out() for x in c.cites],
    }


def _places(c: Claim) -> list:
    return [
        Place("name", str(x.paragraph), f"paragraph {x.paragraph}", (), x.words) for x in c.cites
    ]


_CLAIM_QUOTE = re.compile(r"[\"“”]([^\"“”]+)[\"“”]")


def lacking(text: str, own: str, cites: list) -> tuple[list[str], list[str]]:
    """What the product's check would throw the claim out for: quotes, and names or numbers, that
    its paragraph and its places do not write."""
    src = ex.source(own, cites)
    text, _ = ex.settle_quote_ends(text, src)
    quotes = (
        []
        if ex.quotes_in(text, src)
        else [
            q
            for q in (m.group(1) for m in _CLAIM_QUOTE.finditer(text))
            if not ex.quotes_in(f'"{q}"', src)
        ]
        or ["?"]
    )
    names = ex.anchors_not_in(text, src) + written.apps_not_in(
        ex._unquoted(text), ex._with_whole_words(src)
    )
    plain = written.without_row_numbers(written.without_worded_numbers(text, src), own)
    names += sorted(ex.digit_runs(plain) - ex.digit_runs(src))
    return quotes, list(dict.fromkeys(names))
