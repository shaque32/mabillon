"""A text levelled, as words are compared (letter case, spacing and the shape of its marks aside),
with the place each character came from; and whether a text holds words in order.

Part of the citation tracer (signs.py and case_exhibits.py use it); imports nothing from core/ or
ui/.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Sequence

from eval.fidelity.numbers import cuts
from eval.fidelity.printed_beside import words

_SAME = {
    **dict.fromkeys("‘’‚‛′`´ʼ", "'"),
    **dict.fromkeys("“”„‟«»″", '"'),
    **dict.fromkeys("‐‑‒–—―−", "-"),
}
_UNSEEN = frozenset([0x200B, 0x200C, 0x200D, 0x2060, 0xFEFF, 0xAD, *range(0xFE00, 0xFE10)])
_LETTER = re.compile(r".[\u0300-\u036f]*", re.DOTALL)  # with the accents that follow it


def plain_marks(text: str) -> str:
    return "".join(_SAME.get(c, c) for c in text if ord(c) not in _UNSEEN)


def level(text: str) -> str:
    """A text as it is compared: spacing, letter case and the shape of its marks aside."""
    text = unicodedata.normalize("NFKC", plain_marks(text)).casefold().replace("ё", "е")
    return " ".join(plain_marks(text).split())


def placed(text: str) -> tuple[str, list[int], list[int]]:
    """A text levelled, and where in it each character comes from: its first and last place."""
    out, first, last = "", [], []
    for m in _LETTER.finditer(text):
        said = level(m[0]) or (" " if m[0].isspace() and out[-1:] not in ("", " ") else "")
        out += said
        first += [m.start()] * len(said)
        last += [m.end()] * len(said)
    end = len(out.rstrip())
    return out[:end], first[:end], last[:end]


def _stands(
    text: str, first: Sequence[int], last: Sequence[int], a: int, b: int, any_number: bool
) -> bool:
    """Whether a stretch of a levelled text cuts no number of the text short, unless any_number,
    and is no other stretch cut from a character: the "2 1" of "2 ½"."""
    if cuts(text, first[a], last[b - 1]):
        return any_number
    return not ((a and first[a - 1] == first[a]) or (b < len(first) and first[b - 1] == first[b]))


def _edges(piece: str) -> str:
    """A pattern for a piece that does not start or end inside a word."""
    before = r"(?<!\w)" if re.match(r"\w", piece) else ""
    return before + re.escape(piece) + (r"(?!\w)" if re.search(r"\w$", piece) else "")


def in_order(
    text: str, pieces: list[str], exact: bool = False, last: bool = False, any_number: bool = False
) -> bool:
    """Whether a text holds these pieces in order, each from one word's edge to another's and,
    unless any_number, cutting no number short; last: with no word after them."""
    held, first, end = (text, range(len(text)), range(1, len(text) + 1)) if exact else placed(text)
    at = 0
    for k, piece in enumerate(pieces, 1):
        rx = re.compile(_edges(piece if exact else level(piece)))
        while m := rx.search(held, at):
            a, b = m.span()
            stands = _stands(text, first, end, a, b, any_number)
            if stands and not (last and k == len(pieces) and words(held[b:])):
                break
            at = a + 1
        if not m:
            return False
        at = m.end()
    return True
