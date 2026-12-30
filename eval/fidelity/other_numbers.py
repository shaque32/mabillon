"""Whether a message holds a whole line but for a number in it: "owe him 500: call now" beside
"owe him 500.50: call now", or "$500 for the car: call me" beside "€500 for the car: call me". What
stands in front of the colon is then the message's own words and no printed label, so the words
after it are not found alone.

Part of the citation tracer (check_counts.py and case_exhibits.py use it); imports nothing from
core/ or ui/ on purpose.
"""

from __future__ import annotations

import re
import unicodedata
from collections import Counter
from dataclasses import dataclass
from functools import lru_cache

from eval.fidelity.levelled import level
from eval.fidelity.near_misses import texts_in
from eval.fidelity.numbers import money, numbers
from eval.fidelity.printed_beside import CUT, without_times

_WORD = re.compile(r"[^\W_]+")


@dataclass(frozen=True)
class _Said:
    """One word of a text, or one number with all that belongs to it."""

    text: str
    at: int  # where it starts
    number: bool

    def digits(self) -> tuple[str, Counter[str]]:
        """What makes it another number than one set differently ("1,500" and "1500", "€5" and
        "5€"): its digits, and its letters and currency signs."""
        return "".join(c for c in self.text if c.isdigit()), Counter(
            c for c in self.text if c.isalpha() or money(c)
        )


@lru_cache(maxsize=4096)
def _said(text: str) -> tuple[_Said, ...]:
    spots = [m.span() for m in _WORD.finditer(text)]
    # "½" is no word to a pattern of letters and digits in every form a text may write it in
    spots += [(i, i + 1) for i, c in enumerate(text) if unicodedata.category(c) == "No"]
    counted = numbers(text)
    joined: list[list[int]] = []
    for a, b in sorted({*spots, *counted}):
        if joined and a < joined[-1][1]:
            joined[-1][1] = max(b, joined[-1][1])
        else:
            joined.append([a, b])
    out = []
    for a, b in joined:
        said = "".join(level(text[a:b]).replace("\u2044", "/").split())
        if any(c.isalnum() for c in said):
            out.append(_Said(said, a, any(c.isdigit() for c in said)))
    return tuple(out)


def _run(pieces: list[list[_Said]], held: tuple[_Said, ...], front: int, exact: bool) -> bool:
    """Whether the held words have each piece in one run, in order. Two numbers may differ, unless
    exact: ours may stand inside theirs, and one that starts before front may be any other."""

    def same(x: _Said, y: _Said) -> bool:
        if x.text == y.text or exact or not (x.number and y.number):
            return x.text == y.text
        return x.text in y.text or x.at < front and x.digits() != y.digits()

    at = 0
    for piece in pieces:
        n = len(piece)
        for k in range(at, len(held) - n + 1):
            if all(same(x, y) for x, y in zip(piece, held[k : k + n], strict=True)):
                at = k + n
                break
        else:
            return False
    return True


def with_another(body: str, said: str, front: int) -> bool:
    """Whether a message, in one of the texts its record writes, holds these words but for a
    number: one it writes longer, or, before `front`, where a printed label would end, another
    one, unless only times and marks stand there beside it, as in a numbered line."""
    pieces, at = [], 0
    for cut in [*CUT.finditer(said), None]:
        end = cut.start() if cut else len(said)
        piece = [_Said(x.text, x.at + at, x.number) for x in _said(said[at:end])]
        pieces += [piece] if piece else []
        at = cut.end() if cut else end
    if not any(x.number for piece in pieces for x in piece):
        return False
    if not any(c.isalpha() for c in without_times(said[:front])):
        front = 0
    plain = {x.text for piece in pieces for x in piece if not x.number}
    for text in texts_in(body):
        held = _said(text)
        if not plain <= {x.text for x in held}:
            continue
        if _run(pieces, held, front, False) and not _run(pieces, held, front, True):
            return True
    return False
