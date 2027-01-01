"""Whether a message holds quoted words as they are written: curly quotes read as straight, runs of
spaces as one, and no number or word cut short.

Part of the citation tracer (case_timeline.py uses it); imports nothing from core/ or ui/ on
purpose.
"""

from __future__ import annotations

import re

from eval.fidelity.levelled import in_order
from eval.fidelity.near_misses import texts_in
from eval.fidelity.numbers import cuts

_STRAIGHT = str.maketrans("‘’“”", "''\"\"")
_BREAK = "\n"
_STOP = ".!?…;,:"
_AROUND = "\"'()[]*_ "


def straight(text: str) -> str:
    return " ".join(text.translate(_STRAIGHT).split())


def holds(message: str, quote: str) -> bool:
    return any(in_order(straight(t), [straight(quote)], exact=True) for t in texts_in(message))


def holds_whole(message: str, quote: str) -> bool:
    """Whether the words also start and end where a sentence or a clause of the message does."""
    want = straight(quote)
    for text in texts_in(message):
        lines = _BREAK.join(straight(x) for x in text.splitlines())
        # the quote's spaces may be the message's line breaks
        rx = re.compile(r"\s".join(re.escape(w) for w in want.split(" ")))
        at = 0
        while m := rx.search(lines, at):
            a, b = m.span()
            at = a + 1
            word = re.match(r"\w", lines[b:]) or re.search(r"\w$", lines[:a])
            if not word and not cuts(lines, a, b) and _opens(lines[:a]) and _ends(lines[b:]):
                return True
    return False


def _pictured(ch: str) -> bool:
    return ord(ch) > 0x2190 and not ch.isalnum()


def _opens(before: str) -> bool:
    if before.rstrip(" ").endswith(_BREAK):
        return True
    left = before.rstrip(_AROUND)
    return not left or left[-1] in _STOP or _pictured(left[-1]) or left.endswith((" -", "–", "—"))


def _ends(after: str) -> bool:
    if after.lstrip(" ").startswith(_BREAK):
        return True
    left = after.lstrip(_AROUND)
    return not left or left[0] in _STOP or _pictured(left[0]) or left.startswith(("- ", "–", "—"))
