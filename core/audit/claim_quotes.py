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
_ASKS = re.compile(rf"\b{_WH}(?: \S+)? ?$|^\W*{_STARTS} (?:(?!to\b)\S+ ){{0,3}}$", re.I)
# "u still need it?", "you were on wifi, right?": a statement but for its mark
_ASKED_ALL = re.compile(r"^(?:, ?(?:right|correct|yes|no|huh))?\?", re.I)
_TO = re.compile(r"\W*to\b", re.I)  # "have" / "to get the ladder": no question
_STATES = re.compile(r"\W*(?:i|you|u|he|she|it|we|they)\b", re.I)
_ASKS_AFTER = re.compile(r"^[^,.!?]*\w[^,.!?]*\?")
# what a claim says when it shows as much itself
_SHOWN_NO = re.compile(
    rf"\b(?:den(?:y|ied|ies)|refus\w*|declin\w*|whether|if|{_DOUBT}|{_NO})\b", re.I
)
_SHOWN_ASKED = re.compile(
    rf"\?|\b(?:ask\w*|question\w*|inquir\w*|enquir\w*|requests?|requested"
    rf"|wants?|wanted|seeks?|sought|looking for|{_WH}|{_DOUBT})\b",
    re.I,
)
_A_TERM = re.compile(r"\b(?:words?|phrases?|terms?|expressions?) $", re.I)  # of what it means


_REMINDS = re.compile(r"\b(?:don'?t|do not|never|can'?t) forget(?: that)?\b", re.I)


# a quote that says something, and is not a bare "that drop"
_SAYS = re.compile(
    r"\b(?:i|you|u|he|she|it|we|they|(?:i|you|he|she|it|we|they|that)'?(?:m|s|re|ll|d|ve)|im|is|are"
    r"|was|were|be|has|have|had|do|does|did|will|would|can|could|should|must|may|might|gonna)\b",
    re.I,
)


def _turns(left: str, q: str, right: str, said: str) -> re.Pattern[str] | None:
    """How a claim must show what the words left out on either side of a quote do to it."""
    left = _REMINDS.sub("", left)
    # "i got the van, can haul tables": the subject stands before the comma
    goes_on = re.search(
        r"\b(?:i|im|i'm|ive|i've|we)\b.*[,;]\s*(?:can|could|will|would) $", left, re.I
    )
    if goes_on and "?" not in right:
        return None
    left = re.split(r"[,;:]", left)[-1]
    after = _DENIES_AFTER.search(right)
    # "that drop" of "that drop didn't help" says nothing itself, unless the claim goes on "helped"
    if after and not _SAYS.search(q) and after[0].strip().casefold() != "if":
        goes = [w for w in re.findall(r"[a-z]{3,}", right[after.end() :].casefold())[:2]]
        after = after if any(re.search(rf"\b{w[:5]}", said, re.I) for w in goes) else None
    if _DENIES.search(left) or after:
        return _SHOWN_NO
    whole = right[:1] == "?" and re.search(r"\w", left)  # "u got ...?"
    if _ASKED_ALL.search(right) and not re.search(r"\w", left):
        whole = _STATES.match(q) and _SAYS.search(q)
    return (
        _SHOWN_ASKED
        if whole or _ASKS.search(left) and not _TO.match(q) or _ASKS_AFTER.search(right)
        else None
    )


_GAP = re.compile(r"(?P<gap>\[?(?:\. ?){3,}\]?|…)|(?<!\w)\[(?!sic\b)(?P<put>[^\]]*)\](?![\w'])")
_A_NAME = re.compile(r"(?:the )?[A-Z][\w'.-]*(?: [A-Z][\w'.-]*)*")


def marked(claim: str, words_of_part: str, rows: Iterable[Any]) -> str:
    """Why an editor's mark in a quote changes what the message says, or "": "the lamp is ... fixed"
    and "is [now] fixed" of "is not fixed", and "[LIND] owes me" of a message that names nobody."""
    rows = [r for r in rows if r.group]
    for quote in ca._QUOTED.finditer(words_of_part):
        q = quote[1]
        marks = [*_GAP.finditer(q)]
        if not marks or not rows:
            continue
        rx, at = r"(?<!\S)", 0
        for m in marks:
            before = (
                re.findall(r"\S+", ca._words(q[at : m.start()]))
                if q[at : m.start()].strip()
                else []
            )
            rx += "".join(rf"{re.escape(w)} " for w in before)
            rx += rf"((?:\S+ ){{0,{40 if m['gap'] else 3}}}?)" if rx != r"(?<!\S)" else ""
            at = m.end()
        rest = q[at:].strip()
        if not re.search(r"\w", rest):
            rest = ""
        rx += "".join(rf"{re.escape(w)} " for w in ca._words(rest).split()) if rest else ""
        said = f"{ca._blank(claim)} {q}"
        held = [m for r in rows if (m := re.search(rx, ca._words(r.text) + " "))]
        hides = [
            re.search(rf"\b(?:{_NO}|{_DOUBT})\b", " ".join(filter(None, m.groups()))) for m in held
        ]
        if rest and held and all(hides) and not _SHOWN_NO.search(said):
            return (
                f"the mark in {q[:40]!r} stands for {hides[0][0]!r}, which denies or doubts"  # type: ignore[index]
                " what the quote then says: that the message said so is open"
            )
        for m in marks:
            name = (m["put"] or "").strip()
            if not _A_NAME.fullmatch(name) or name.casefold() in _NO_PERSON:
                continue
            if not any(re.search(re.escape(ca._words(name)), ca._words(r.text)) for r in rows):
                return (
                    f"the claim puts {name!r} into the quote, and no message it cites names them:"
                    " who was meant is open"
                )
    return ""


_NO_PERSON = frozenset(
    "monday tuesday wednesday thursday friday saturday sunday january february march april may june"
    " july august september october november december i the redacted unintelligible illegible"
    " emoji image inaudible laughs".split()
)


def _unmarked(quote: str) -> str:
    """A quote without the writer's own brackets: "want[ed]" is "want", "[W]ant" is "Want", and a
    word in brackets or three dots leave a gap."""
    quote = re.sub(r"(?<=\w)\[[^\]]*\]", "", quote)
    quote = re.sub(r"\[(\w)\](?=\w)", r"\1", quote)
    quote = re.sub(r"\s*\[sic\.?\]", "", quote, flags=re.I)
    return re.sub(r"\[[^\]]*\]|\.\.\.+|…", "\0", quote)


def cut_short(claim: str, words_of_part: str, rows: Iterable[Any]) -> str:
    """Why a quote is not what its message says, or ""."""
    rows = [r for r in rows if r.group]
    for quote in ca._QUOTED.finditer(words_of_part):
        q, plain = quote[1], _unmarked(quote[1])
        words = ca._words(plain).split()
        if len(words) < 2 or _A_TERM.search(words_of_part[: quote.start()]):
            continue
        runs = [ca._words(x).split() for x in plain.split("\0")]
        rx = re.compile(  # over a gap other words of the same sentence may stand
            r"(?<!\w)"
            + r"\b[^.!?\n]*?\b".join(
                r"[^\w.!?\n]+".join(map(re.escape, run)) for run in runs if run
            )
            + r"(?!\w)",
            re.I,
        )
        said = f"{ca._blank(claim)} {q}"
        turned = []
        for r in rows:
            text = r.text.replace("’", "'")
            for m in rx.finditer(text):
                left = re.split(r"[.!?\n]", text[: m.start()])[-1]
                right = re.split(r"(?<=[.!?\n])", text[m.end() :])[0]
                if (q.endswith(":") or right[:1] == ":") and not _SAYS.search(m[0]):
                    right = ""  # "Lamp House: got old lamps?": the heading asks nothing
                shows = _turns(left, m[0], right, ca._blank(claim))
                turned.append("" if shows is None or shows.search(said) else r.id)
        if turned and all(turned):
            return (
                f"the claim's {q[:40]!r} is cut from a sentence of {turned[0]} that denies it, asks"
                " it or doubts it, and the claim does not show that: that the message said so is"
                " open"
            )
    return ""
