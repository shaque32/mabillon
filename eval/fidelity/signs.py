"""How a message holds a quote's words: as written, with other punctuation between them, or with
another symbol or number too ("$500" and "€500", a thumbs up and a thumbs down, "2.5" and "2, 5").

Part of the citation tracer (check_counts.py and case_quotes.py use it); imports nothing from
core/ or ui/.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Sequence

from eval.fidelity.near_misses import BAR, texts_in

# what a quote leaves out
_CUT = re.compile(r"\[\s*(?:…|\.\s?\.\s?\.)\s*\]|…|\.(?:\s?\.){2,}")
LABEL_END = re.compile(r"[:\])>|]\s+|\s[-–—]\s+")  # after a name or time printed in front
_MARKS = str.maketrans("‘’‚‛“”„‟‐‑‒–—―−", "''''\"\"\"\"-------")
_UNSEEN = dict.fromkeys((0xAD, 0x200B, 0x200C, 0x200D, 0x2060, 0xFE0E, 0xFE0F, 0xFEFF))
_JOINED = re.compile(r"[^\W_]+(?:[.,:/]\d[^\W_]*)*")  # "2.5", "555", "1/2", "8:30pm", "word"
_KINDS = ("So", "Sm", "Sc")  # an emoji, a plus sign, a currency sign


def _level(text: str) -> str:
    text = unicodedata.normalize("NFKC", text.translate(_UNSEEN).translate(_MARKS)).casefold()
    return " ".join(text.replace("ё", "е").translate(_MARKS).split())


def text_of(body: str, spans: Sequence[tuple[int, int]]) -> tuple[int, int]:
    """Where the text these places of a message stand in starts and ends: the message, or one of
    the two its record writes; (0, 0) for places in both."""
    at = 0
    for text in texts_in(body):
        if at <= spans[0][0] and spans[-1][1] <= at + len(text):
            return at, at + len(text)
        at += len(text) + len(BAR) + 2
    return 0, 0


def holds(body: str, quote: str) -> bool:
    """Whether a message, in one of the texts its record writes, holds a quote as written."""
    return any(_holds(text, quote) for text in texts_in(body))


def _holds(body: str, quote: str) -> bool:
    """Whether a text holds a quote as written, its parts around an ellipsis in order: letter case,
    spaces, the shape of a mark and the marks that close the quote aside."""
    held, at = _level(body), 0
    quote = re.sub(r"^[:\])>|]\s+", "", quote)
    pieces = [_level(x) for x in _CUT.split(quote.rstrip(" .,;:!?"))]
    for part in (x for x in pieces if re.search(r"[^\W_]", x)):
        at = held.find(part, at)
        if at < 0:
            return False
        at += len(part)
    return True


def signs(text: str) -> list[str]:
    """A text's words, numbers and symbols in order, letter case and all other marks aside. A
    number has its sign, its currency or percent sign and the marks inside it."""
    text = _level(text).replace("⁄", "/")  # "½" is "1/2"
    out: list[str] = []
    i = 0
    while i < len(text):
        if (end := _number(text, i)) or (m := _JOINED.match(text, i)) and (end := m.end()):
            out.append("".join(text[i:end].split()))
            i = end
            continue
        if re.match(r"[:;=][-']?[()]", text[i:]) and not (i and re.match(r"\w", text[i - 1])):
            end = i + (3 if text[i + 1] in "-'" else 2)
            out.append(text[i:end])
            i = end
            continue
        if text[i] in "%‰&" or unicodedata.category(text[i]) in _KINDS:
            out.append(text[i])
        i += 1
    return out


def _money(ch: str) -> bool:
    return ch != "" and unicodedata.category(ch) == "Sc"


def _number(text: str, i: int) -> int:
    """Where a number that starts here ends, or 0: "-5", "$2.50", "$-3", ".5", "50 %", "500 €"."""
    k = i
    before = text[i - 1 : i]
    if text[k] in "-+" and not re.match(r"[\w-]", before):
        k += 1
    if _money(text[k : k + 1]):
        k += 1
        k += text[k : k + 1] in ("-", "+")
    if text[k : k + 1] in (".", ",") and not re.match(r"[\w.]", text[k - 1 : k] if k else ""):
        k += 1
    if not (text[k : k + 1].isdecimal() and (m := _JOINED.match(text, k))):
        return 0
    end = m.end()
    after = end + (text[end : end + 1].isspace())
    if (text[after : after + 1] in ("%", "‰") or _money(text[after : after + 1])) and not (
        text[after + 1 : after + 2].isdecimal()
    ):
        return after + 1
    return end


def same_signs(body: str, quote: str) -> bool:
    """The same of a message, in one of the texts its record writes."""
    return any(_same_signs(text, quote) for text in texts_in(body))


def _same_signs(body: str, quote: str) -> bool:
    """Whether a text that holds a quote's words holds its symbols and numbers with them, its
    parts around an ellipsis in order."""
    held, at = signs(body), 0
    for part in (signs(x) for x in _CUT.split(quote)):
        if not part:
            continue
        spots = range(at, len(held) - len(part) + 1)
        found = next((i for i in spots if held[i : i + len(part)] == part), None)
        if found is None:
            return False
        at = found + len(part)
    return True
