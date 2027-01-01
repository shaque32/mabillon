"""How a message holds a quote's words: as written, with other punctuation between them, or with
another symbol or number too ("$500" and "€500", a thumbs up and a thumbs down, "2.5" and "2, 5").

Part of the citation tracer (check_counts.py and case_quotes.py use it); imports nothing from
core/ or ui/.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Sequence
from itertools import pairwise

from eval.fidelity.levelled import in_order, level, placed
from eval.fidelity.near_misses import BAR, texts_in
from eval.fidelity.numbers import enough, in_threes, money, numbers, parts_long, written
from eval.fidelity.printed_beside import CUT, shapes
from eval.fidelity.word_numbers import spelled

_JOINED = re.compile(r"[^\W_]+(?:(?<=\d)[.,:/⁄]\d[^\W_]*)*")  # "word", "b2.5"
_DASH = re.compile(r"(?<=\w)-(?=\d)")  # "555-1234" may be printed "555 1234"
_KINDS = ("So", "Sm", "Sc")  # an emoji, a plus sign, a currency sign


def text_of(body: str, spans: Sequence[tuple[int, int]]) -> tuple[int, int]:
    """Where the text these places of a message stand in starts and ends: the message, or one of
    the two its record writes; (0, 0) for places in both."""
    at = 0
    for text in texts_in(body):
        if at <= spans[0][0] and spans[-1][1] <= at + len(text):
            return at, at + len(text)
        at += len(text) + len(BAR) + 2
    return 0, 0


def holds(body: str, quote: str, front: str = "") -> bool:
    """Whether a message, in one of the texts its record writes, holds a quote as written, and not
    only right behind another number than front, if one is given."""
    return any(_holds(text, x, front=front) for text in texts_in(body) for x in shapes(quote))


def holds_cut(body: str, quote: str, front: str = "") -> bool:
    """Whether a message holds a quote as written only where it cuts a number short, "need 2" in
    "need 2.5", or behind another number than front."""
    return not holds(body, quote, front) and any(
        _holds(text, x, True) for text in texts_in(body) for x in shapes(quote)
    )


def _holds(body: str, quote: str, any_number: bool = False, front: str = "") -> bool:
    """Whether a text holds a quote as written, its parts around an ellipsis in order: letter case,
    spaces and the shape of a mark aside. A part that cuts a number of the text short is not held,
    unless any_number."""
    pieces = [x.strip() for x in CUT.split(quote) if re.search(r"[^\W_]", x)]
    return in_order(body, pieces, any_number=any_number, front=front)


def signs(text: str) -> list[str]:
    """A text's words, numbers and symbols in order, letter case and all other marks aside. A
    number has its sign, its currency or percent sign and the marks inside it."""
    return [sign for sign, _, _ in _signs(level(text))]


def _signs(text: str) -> list[tuple[str, int, int]]:
    """The signs of a levelled text, each with where it starts and ends there."""
    out: list[tuple[str, int, int]] = []
    i = 0
    while i < len(text):
        if (end := _number(text, i)) or (m := _JOINED.match(text, i)) and (end := m.end()):
            for a, b in pairwise([i - 1, *(m.start() for m in _DASH.finditer(text, i, end)), end]):
                out.append(("".join(text[a + 1 : b].split()).replace("⁄", "/"), a + 1, b))
            i = end
            continue
        if re.match(r"[:;=][-']?[()]", text[i:]) and not (i and re.match(r"\w", text[i - 1])):
            end = i + (3 if text[i + 1] in "-'" else 2)
            out.append((text[i:end], i, end))
            i = end
            continue
        if text[i] in "%‰٪&" or unicodedata.category(text[i]) in _KINDS:
            out.append((text[i], i, i + 1))
        i += 1
    return out


def _number(text: str, i: int) -> int:
    """Where a number that starts here ends, or 0: "-5", "$2.50", "$-3", ".5", "50 %", "500 €"."""
    k = i
    before = text[i - 1 : i]
    if text[k] in "-+" and not re.match(r"[\w-]", before):
        k += 1
    if money(text[k : k + 1]):
        k += 1
        k += text[k : k + 1] in ("-", "+")
    if text[k : k + 1] in (".", ",") and not re.match(r"[\w.]", text[k - 1 : k] if k else ""):
        k += 1
    if not (text[k : k + 1].isdecimal() and (end := written(text, k))):
        return 0
    after = end + (text[end : end + 1].isspace())
    if (text[after : after + 1] in ("%", "‰", "٪") or money(text[after : after + 1])) and not (
        text[after + 1 : after + 2].isdecimal()
    ):
        return after + 1
    return end


def same_signs(body: str, quote: str) -> bool:
    """The same of a message, in one of the texts its record writes."""
    return any(_same_signs(text, quote) for text in texts_in(body))


def _same_signs(body: str, quote: str) -> bool:
    """Whether a text that holds a quote's words holds its symbols and numbers with them, its
    parts around an ellipsis in order, and none starting or ending inside a number of it."""
    text, first, last = placed(body)
    every = _signs(text)
    held, at = [sign for sign, _, _ in every], 0
    spots_in = [(first[a], last[b - 1]) for _, a, b in every]
    inside: dict[int, bool] = {}  # the signs in one number with the sign before them, and whether
    whole = (*numbers(body), *in_threes(body), *spelled(body))
    for k in range(1, len(every)):  # a quote with enough of its digits may begin or end there
        a, b = spots_in[k - 1][1], spots_in[k][0]
        if both := [(x, y) for x, y in whole if x < a and b < y]:
            inside[k] = all(parts_long(body, b, x, y) for x, y in both)
    for part in (signs(x) for x in CUT.split(quote) if re.search(r"[^\W_]", x)):
        if not part:
            continue
        n = len(part)
        begins, ends = enough(part), enough(part, behind=True)
        spots = [
            i
            for i in range(at, len(held) - n + 1)
            if (i not in inside or begins and inside[i])
            and (i + n not in inside or ends and inside[i + n])
        ]
        found = next((i for i in spots if held[i : i + n] == part), None)
        if found is None:
            return False
        at = found + len(part)
    return True
