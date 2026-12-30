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
from collections.abc import Sequence
from dataclasses import dataclass
from functools import lru_cache

from eval.fidelity.levelled import level
from eval.fidelity.near_misses import texts_in
from eval.fidelity.numbers import money, numbers
from eval.fidelity.printed_beside import CUT, only_label, times, without_times

_WORD = re.compile(r"[^\W_]+")
_PHONE = 7  # a number of so many digits is a phone's or an account's, however it is set
# the letters one writes for another's in an amount: "500к" and "500k"
_LOOKS = str.maketrans("авекмнорстух", "abekmhopctyx")


@dataclass(frozen=True)
class _Said:
    """One word of a text, or one number with all that belongs to it."""

    text: str
    at: int  # where it starts
    number: bool

    @property
    def digits(self) -> str:
        """Its digits with the marks that make them one number and no other: "5.50" is not 550,
        "-500" and "50%" are not 500 and 50, and "1,500" is 1500. A phone number is its digits."""
        only = "".join(c for c in self.text if c.isdigit())
        phone = len(only) >= _PHONE and not self.amount and not re.search("^-|,", self.text)
        if not only or phone and not re.fullmatch(r"[^.]*\.\d\d?", self.text):
            return only
        marks = "".join(c for c in self.text if c.isdigit() or c in "+-/.,:'%‰")
        marks = re.sub(r"(?<=\d)[,.'](?=\d{3}(?!\d))", "", marks)
        return re.sub("[,:']", ".", marks.replace("/", "-")).strip(".")

    @property
    def signs(self) -> list[str]:
        """Its letters and currency signs, on whichever side of the digits they stand."""
        return sorted(c for c in self.text.translate(_LOOKS) if c.isalpha() or money(c))

    @property
    def amount(self) -> bool:
        """Money or a percentage, so it is no number of a list."""
        return any(c in "%‰" or money(c) for c in self.text)

    def inside(self, other: _Said) -> bool:
        """The other number says this one and more: 5 and "5:30", and not 3 and 13."""
        n = len(self.text)
        for m in re.finditer(f"(?={re.escape(self.text)})", other.text):
            sides = (other.text[max(k - 1, 0) : k + 1] for k in (m.start(), m.start() + n) if k)
            if not any(len(x) == 2 and (x.isdigit() or x.isalpha()) for x in sides):
                return True
        return False

    def another(self, other: _Said) -> bool:
        """Another number, not one set differently."""
        return (self.digits, self.signs) != (other.digits, other.signs)


@lru_cache(maxsize=4096)
def _said(text: str) -> tuple[_Said, ...]:
    spots = [m.span() for m in _WORD.finditer(text)]
    # "½" is no word to a pattern of letters and digits in every form a text may write it in
    spots += [(i, i + 1) for i, c in enumerate(text) if unicodedata.category(c) == "No"]
    joined: list[list[int]] = []
    for a, b in sorted({*spots, *numbers(text)}):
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


def _run(
    pieces: list[list[_Said]],
    held: tuple[_Said, ...],
    front: int | None = None,
    worded: bool = False,
    label: Sequence[tuple[int, int]] = (),
) -> bool:
    """Whether the held words have each piece in one run, in order. With front, ours may stand
    inside theirs, and a number that starts before front may be another one where words stand
    beside it (worded) or it is an amount; but not a time or a date of a printed label, which are
    nobody's words."""

    def same(x: _Said, y: _Said) -> bool:
        if x.text == y.text or front is None:
            return x.text == y.text
        if not (x.number and y.number):
            return False
        if any(a <= x.at < b for a, b in label):
            return False
        return x.inside(y) or x.at < front and (worded or x.amount) and x.another(y)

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
    number: one it writes longer, or, before `front`, where a printed label would end,
    another number, unless only times and marks stand there beside it, as in a numbered line."""
    pieces, at = [], 0
    for cut in [*CUT.finditer(said), None]:
        end = cut.start() if cut else len(said)
        piece = [_Said(x.text, x.at + at, x.number) for x in _said(said[at:end])]
        pieces += [piece] if piece else []
        at = cut.end() if cut else end
    label = times(said[:front]) if only_label(said[:front]) else []
    worded = any(not x.number for x in _said(without_times(said[:front])))
    plain = {x.text for piece in pieces for x in piece if not x.number}
    for text in texts_in(body):
        held = _said(text)
        if not plain <= {x.text for x in held}:
            continue
        if _run(pieces, held, front, worded, label) and not _run(pieces, held):
            return True
    return False
