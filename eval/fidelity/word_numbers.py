"""Where the numbers a text writes in words are, each whole as a reader takes it: "two hundred and
fifty", "half a dozen", "five thirty", "two and a half". And where a word goes on past its
apostrophe: "can't". Words quoted from a text that begin or end inside one of them say something
else than the text does.

Part of the citation tracer (numbers.py and other_numbers.py use it); imports nothing from core/ or
ui/ on purpose. What is one number is a rule of the product's (matcher 1.3.0), in English only, read
here a word at a time. "a hundred" is not one with its "a".
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from functools import lru_cache
from typing import NamedTuple

_ONES = frozenset("one two three four five six seven eight nine".split())
_NTHS = frozenset("first third fourth fifth sixth seventh eighth ninth".split())
_TEENS = frozenset(
    "ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split()
)
_TENS = frozenset("twenty thirty forty fifty sixty seventy eighty ninety".split())
_SCALES = frozenset("hundred thousand million billion dozen grand".split())
_PARTS = frozenset("half halves third thirds quarter quarters".split())
_DIGIT = frozenset("123456789")
_HOURS = _ONES | _DIGIT | {"ten", "eleven", "twelve", "10", "11", "12"}
# "five thirty" is a time or a price, unless what follows says thirty of what
_ENDS_IT = frozenset(
    "am pm sharp ish tomorrow tonight today bucks dollars and or on in at for to ok okay then but"
    " so if when because cause with is was near outside my your the here there please pls".split()
)
_ENDINGS = frozenset("t s d m ll re ve all em".split())
_APOSTROPHES = "'‘’‚‛′`´ʼ"
_WORD = re.compile(r"\d{1,3}(?:,\d{3})+(?:\.\d+)?(?!\w)|\d+\.\d+(?!\w)|\w+")


class _Token(NamedTuple):
    said: str
    a: int
    b: int
    joined: str  # what stands before it, "" where that is more than one space or hyphen


def _tokens(text: str) -> list[_Token]:
    out, end = [], 0
    for m in _WORD.finditer(text):
        gap = text[end : m.start()]
        one = re.fullmatch(r"[^\S\r\n]+|[-‐‑]", gap) is not None
        out.append(_Token(m[0].lower(), m.start(), m.end(), gap if one else ""))
        end = m.end()
    return out


class _Reader:
    """Reads one number from a token on. Each method gives where it can end, best first."""

    def __init__(self, tokens: list[_Token]) -> None:
        self.tokens = tokens

    def at(self, k: int, first: bool = False) -> str:
        """The word at a place, where it goes on from the one before it."""
        if k >= len(self.tokens) or not (first or self.tokens[k].joined):
            return ""
        return self.tokens[k].said

    def tens(self, k: int, first: bool = False) -> Iterator[int]:
        """twenty, twenty two, twenty-second, fifteen"""
        said = self.at(k, first)
        if said in _TENS:
            then = self.at(k + 1)
            if then in _ONES | _NTHS or then == "second" and self.tokens[k + 1].joined == "-":
                yield k + 2
            yield k + 1
        elif said in _TEENS:
            yield k + 1

    def small(self, k: int, first: bool = False) -> Iterator[int]:
        said = self.at(k, first)
        if said in _HOURS:
            yield from (end for end in self.tens(k + 1) if self.closed(end))
        if said in _ONES | _DIGIT and self.at(k + 1) in ("oh", "o") and self.at(k + 2) in _ONES:
            yield k + 3
        yield from self.tens(k, first)
        if said in _ONES:
            yield k + 1

    def closed(self, k: int) -> bool:
        then = self.at(k)
        return not then[:1].isalpha() or then in _ENDS_IT

    def digits(self, k: int, first: bool = False) -> Iterator[int]:
        if re.fullmatch(r"\d[\d,.]*", self.at(k, first)):
            yield k + 1

    def lead(self, k: int) -> Iterator[int]:
        """How many hundreds, dozens: where the word for them would stand."""
        said = self.at(k, True)
        if said == "half" and self.at(k + 1) in ("a", "an"):
            yield k + 2
        if said == "couple":
            yield from ([k + 2] if self.at(k + 1) == "of" else []) + [k + 1]
        if said in ("few", "several"):
            yield k + 1
        yield from self.small(k, True)
        yield from self.digits(k, True)

    def scaled(self, k: int) -> int:
        """two hundred, half a dozen, two thousand and fifty; 0 for none"""
        start = next((i for i in self.lead(k) if self.at(i) in _SCALES), None)
        if start is None:
            if self.at(k, True) not in _SCALES:
                return 0
            start = k
        end = start + 1
        while True:
            then = end + (self.at(end) == "and")
            more = next(self.small(then), None) or next(self.digits(then), None)
            if more is None and self.at(end) in _SCALES:
                more = end + 1
            if more is None:
                return end
            end = more

    def number(self, k: int) -> int:
        """Where the number that starts here ends, or 0."""
        end = self.scaled(k) or next(self.small(k, True), 0) or next(self.digits(k, True), 0)
        if not end:
            return 0
        if self.at(end) == "and" and self.at(end + 1) in _ONES | {"a", "an"}:
            if self.at(end + 2) in _PARTS:
                return end + 3
        return end + (self.at(end) in _PARTS)


@lru_cache(maxsize=4096)
def spelled(text: str) -> tuple[tuple[int, int], ...]:
    """The first and last place of each number of a text that has a word in it."""
    tokens = _tokens(text)
    reader, out, k = _Reader(tokens), [], 0
    while k < len(tokens):
        a = tokens[k].a
        # in "2.five" or "5:thirty" the mark belongs to the digits, in "me,sixty" to nobody
        end = 0 if re.search(r"\d[.,:]$", text[max(0, a - 2) : a]) else reader.number(k)
        if end and any(re.search(r"[^\W\d_]", x.said) for x in tokens[k:end]):
            out.append((a, tokens[end - 1].b))
        k = max(end, k + 1)
    return tuple(out)


def apostrophe(text: str, i: int) -> bool:
    """Whether an apostrophe inside a word stands here: "can't", "l'argent"."""
    return (
        0 < i < len(text) - 1
        and text[i] in _APOSTROPHES
        and text[i - 1].isalpha()
        and text[i + 1].isalpha()
    )


def ending(text: str, i: int) -> int:
    """Where the letters end that a word goes on with after an apostrophe just before i ("can't",
    "car's"), or 0. In "l'argent" a word of its own follows."""
    if not apostrophe(text, i - 1):
        return 0
    m = re.match(r"\w+", text[i:])
    return i + m.end() if m and m[0].lower() in _ENDINGS else 0


def cuts_word(text: str, a: int, b: int) -> bool:
    """Whether a run of a text starts or ends inside a word with an apostrophe, or inside a number
    in words."""
    if any(x < a < y or x < b < y for x, y in spelled(text)):
        return True
    return (
        apostrophe(text, b) or apostrophe(text, b - 1) or apostrophe(text, a) or ending(text, a) > 0
    )
