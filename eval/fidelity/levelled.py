"""A text levelled, as words are compared (letter case, spacing and the shape of its marks aside),
with the place each character came from; and whether a text holds words in order.

Part of the citation tracer (signs.py and case_exhibits.py use it); imports nothing from core/ or
ui/.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Sequence

from eval.fidelity.numbers import count_digits, cuts, in_threes, numbers
from eval.fidelity.printed_beside import only_label, times, words

_SAME = {
    **dict.fromkeys("‘’‚‛′`´ʼ", "'"),
    **dict.fromkeys("“”„‟«»″", '"'),
    **dict.fromkeys("‐‑‒–—―−", "-"),
}
_UNSEEN = frozenset([0x200B, 0x200C, 0x200D, 0x2060, 0xFEFF, 0xAD, *range(0xFE00, 0xFE10)])
_BESIDE_A_SIGN = re.compile(r"(?<![^\W_]) | (?![^\W_])")
_APART = re.compile(r"[^\W_]|[\n\r\v\f\x85\u2028\u2029]")  # a word, or the end of a line
_OFFSET = re.compile(
    r"(?<![\w:])\d{1,2}(?::\d{2}){1,2}\s?\(?([+−-]\d{2}:?\d{2})\b"
)  # "20:14 +0000"
_LETTER = re.compile(r".[\u0300-\u036f]*", re.DOTALL)  # with the accents that follow it


def plain_marks(text: str) -> str:
    return "".join(_SAME.get(c, c) for c in text if ord(c) not in _UNSEEN)


def level(text: str) -> str:
    """A text as it is compared: spacing, letter case and the shape of its marks aside."""
    text = unicodedata.normalize("NFKC", plain_marks(text)).casefold().replace("ё", "е")
    return " ".join(plain_marks(text).split())


def as_compared(number: str) -> str:
    """A number as it is compared: a space stays only between two digits or letters."""
    return _BESIDE_A_SIGN.sub("", level(number).replace("\u2044", "/"))


def _in_front(text: str, at: int) -> tuple[int, int] | None:
    """Where the number right in front of a place stands: on its line, with no word between. In
    front of a long number it may be that one's own first digits ("+34 612 345 678"), so none."""
    if count_digits(text[at : at + 60]) >= 7:
        return None
    both = (*numbers(text), *in_threes(text))
    before = (n for n in both if n[1] <= at)
    return min((n for n in before if not _APART.search(text, n[1], at)), default=None)


def _from_utc(shown: str) -> bool:
    """Whether some clock is this far from UTC: whole quarters of an hour, -12:00 to +14:00."""
    digits = re.sub(r"\D", "", shown)
    minutes = int(digits[:2]) * 60 + int(digits[2:])
    return int(digits[2:]) in (0, 15, 30, 45) and minutes <= (840 if "+" in shown else 720)


def number_in_front(quote: str, at: int) -> str:
    """The number a quote has right in front of its words from this place on, as compared; none
    for the time and date of a printed label and for a sender's phone number."""
    spot = _in_front(quote, at)
    if spot is None or count_digits(quote[: spot[1]], True) >= 7:
        return ""
    label = quote[:at].rstrip(": \t\r\n")
    stamps = (m.span() for m in _OFFSET.finditer(label) if _from_utc(m[1]))
    printed = [*times(label), *stamps]
    if only_label(label) and any(a <= spot[0] < b for a, b in printed):
        return ""
    return as_compared(quote[slice(*spot)])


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
    text: str,
    pieces: list[str],
    exact: bool = False,
    last: bool = False,
    any_number: bool = False,
    front: str = "",
) -> bool:
    """Whether a text holds these pieces in order, each from one word's edge to another's and,
    unless any_number, cutting no number short nor right behind another number than front, the one
    the quote has there; last: with no word after them."""
    held, first, end = (text, range(len(text)), range(1, len(text) + 1)) if exact else placed(text)
    at = 0
    for k, piece in enumerate(pieces, 1):
        rx = re.compile(_edges(piece if exact else level(piece)))
        while m := rx.search(held, at):
            a, b = m.span()
            stands = _stands(text, first, end, a, b, any_number)
            if stands and k == 1 and front and not any_number:
                spot = _in_front(text, first[a])
                stands = spot is None or as_compared(text[slice(*spot)]) == front
            if stands and not (last and k == len(pieces) and words(held[b:])):
                break
            at = a + 1
        if not m:
            return False
        at = m.end()
    return True
