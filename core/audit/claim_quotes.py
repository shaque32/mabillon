"""A quote cut so that its sense turns: "got the van" from "who got the van?".

The words of such a quote stand in the message, and still the claim says what the message does not.
So where a quote begins or ends inside a sentence, the words next to it that were left out are
read: a negation, a question or a doubt among them must show in the claim's own words.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from typing import Any

from core.audit import claim_answer as ca

_NO = (
    r"(?:not|never|no|nobody|none|nothing|neither|nor|without|hardly|cannot"
    r"|(?:ai|are|ca|could|did|do|does|had|has|have|is|might|must|need|should|was|were|wo|would)"
    r"n'?t)"
)
_WH = r"(?:who|what|when|where|why|how|which|whose|whether|if)"
_STARTS = r"(?:did|does|do|is|are|was|were|has|have|had|can|could|will|would|should)"
_DOUBT = (
    r"(?:doubt\w*|unless|suppose\w*|pretend\w*|wish|unlikely|wonder\w*|lie|lies|lying|joking"
    r"|kidding|jk|imagine)"
)
_DENIES = re.compile(rf"\b(?:{_NO}(?: \S+){{0,2}}|{_DOUBT}(?: \S+){{0,3}}) ?$", re.I)
_DENIES_AFTER = re.compile(rf"^ (?:{_NO}|{_DOUBT}|if)\b", re.I)
_ASKS = re.compile(rf"\b{_WH}(?: \S+)? ?$|^\W*{_STARTS} (?:\S+ ){{0,3}}$", re.I)
_ASKS_AFTER = re.compile(r"^[^,.!?]*\w[^,.!?]*\?")
# what a claim says when it shows as much itself
_SHOWN_NO = re.compile(
    rf"\b(?:den(?:y|ied|ies)|refus\w*|declin\w*|whether|if|{_DOUBT}|{_NO})\b", re.I
)
_SHOWN_ASKED = re.compile(
    rf"\?|\b(?:ask\w*|question\w*|inquir\w*|enquir\w*|requests?|requested|{_WH}|{_DOUBT})\b", re.I
)
_A_TERM = re.compile(r"\b(?:words?|phrases?|terms?|expressions?) $", re.I)  # of what it means


def _turns(left: str, right: str) -> re.Pattern[str] | None:
    """How a claim must show what the words left out on either side of a quote do to it."""
    left = re.split(r"[,;:]", left)[-1]
    if _DENIES.search(left) or _DENIES_AFTER.search(right):
        return _SHOWN_NO
    whole = right[:1] == "?" and re.search(r"\w", left)  # "u got ...?"
    return _SHOWN_ASKED if whole or _ASKS.search(left) or _ASKS_AFTER.search(right) else None


def cut_short(claim: str, words_of_part: str, rows: Iterable[Any]) -> str:
    """Why a quote is not what its message says, or ""."""
    rows = [r for r in rows if r.group]
    for quote in ca._QUOTED.finditer(words_of_part):
        q, words = quote[1], ca._words(quote[1]).split()
        if len(words) < 2 or _A_TERM.search(words_of_part[: quote.start()]):
            continue
        rx = re.compile(r"(?<!\w)" + r"[^\w.!?\n]+".join(map(re.escape, words)) + r"(?!\w)", re.I)
        said = f"{ca._blank(claim)} {q}"
        turned = []
        for r in rows:
            text = r.text.replace("’", "'")
            for m in rx.finditer(text):
                left = re.split(r"[.!?\n]", text[: m.start()])[-1]
                right = re.split(r"(?<=[.!?\n])", text[m.end() :])[0]
                shows = _turns(left, right)
                turned.append("" if shows is None or shows.search(said) else r.id)
        if turned and all(turned):
            return (
                f"the claim's {q[:40]!r} is cut from a sentence of {turned[0]} that denies it, asks"
                " it or doubts it, and the claim does not show that: that the message said so is"
                " open"
            )
    return ""
