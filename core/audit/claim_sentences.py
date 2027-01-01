"""Sentences inside one part: "The records are damning. On May 2, at 9:16 p.m.,".

A part that crosses the end of a sentence is only shown when each of its sentences states something
that a record can hold: a day, a time or a number, a quote, an act of contact, or words of the
messages it cites, said of somebody who stands on a side of them. A sentence that states none of
that may be the writer's own remark, so it needs a part of its own, where the date and the quote
beside it cannot carry it.

Nothing here lists what a remark sounds like. A part that is one sentence, or a piece of one, is not
read here.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence
from itertools import pairwise
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from core.audit.claim_answer import AnswerCheck, Part

_QUOTE = re.compile(r"[\"“][^\"“”]*[\"”]")
_ZONE = (
    r"(?:Eastern|Central|Mountain|Pacific|Alaska|Hawaii|Coordinated|Greenwich|[A-Z]{1,3}T\b|UTC)"
)
_END = re.compile(
    r"(?<!\bMr)(?<!\bMs)(?<!\bMrs)(?<!\bDr)(?<!\bNo)(?<!\bSt)(?<!\bJr)(?<!\bSr)"
    r"(?<!\b[A-Z])"
    r"(?<!\bJan)(?<!\bFeb)(?<!\bMar)(?<!\bApr)(?<!\bJun)(?<!\bJul)(?<!\bAug)(?<!\bSep)(?<!\bSept)"
    r"(?<!\bOct)(?<!\bNov)(?<!\bDec)"
    rf"[.!?][\"”')]*\s+(?!(?<=[ap]\.m\. ){_ZONE})(?=[\"“'(]?[A-Z\d])|\n\s*"
)
_LISTED = re.compile(r"^\s*(?:\d{1,3}|[a-z])[.)]\s+")  # "68. On October 29", a paragraph's number
# What a record says was done, as it is done: not "the call log", "speaks for itself"
_ACT = re.compile(
    r"\b(?:called|phoned|telephoned|dial(?:l)?ed|rang|texted|messaged|wrote|sent|received|replied"
    r"|responded|answered|missed|incoming|outgoing|forwarded|asked|told|said|thanked)\b",
    re.I,
)
# "Neither was picked up", "the call was incoming", "ended without a connection"
_HOW = re.compile(
    r"\b(?:is|was|were|are|went) (?:an? |not |never )?"
    r"(?:incoming|outgoing|missed|answered|unanswered|picked up|connected)\b"
    r"|\bwithout (?:a connection|connecting|an answer|being answered)\b",
    re.I,
)
# "The exchange totaled four messages", but not "these two messages", which counts nothing
_NUMBER = re.compile(
    r"(?<!\bthe )(?<!\bthese )(?<!\bthose )\b(?:two|three|four|five|six|seven|eight|nine|ten|eleven"
    r"|twelve|twice)\b",
    re.I,
)
_MEASURED = re.compile(r"\b(?:noon|midnight)\b|\b(?:long|short|earli|lat)e(?:r|st) of\b", re.I)
# A digit that only names a thing: "SUBJECT-3", "TARGET TELEPHONE 1", "Exhibit 4"
_LABEL = re.compile(
    r"\b[A-Z]{3,}[- ]?\d+\b|\b(?i:exhibit|ex\.|item|attachment|appendix|tab|page|figure|count"
    r"|paragraph|phone|telephone|device)\s+(?:no\. ?)?\d+\b"
)
_HE = re.compile(r"\b(?:he|she|they)\b", re.I)
_WORD = re.compile(r"[^\W\d_]{4,}")


def _bounds(claim: str) -> list[int]:
    """Where each sentence of a claim after the first begins; none inside a quote."""
    plain = _QUOTE.sub(lambda m: m[0][0] + "x" * (len(m[0]) - 2) + m[0][-1], claim)
    return [m.end() for m in _END.finditer(plain)]


def remark(check: AnswerCheck, claim: str, p: Part, rows: Sequence[Any]) -> str:
    """Why a part called shown holds a sentence that no record can show, or ""."""
    at = claim.find(p.words)
    if at < 0:
        return ""
    end = at + len(p.words)
    cuts = [0, *_bounds(claim), len(claim)]
    # a sentence that the part holds only a piece of is read whole
    said = [
        claim[a:b].strip(" ,;:\n")
        for a, b in pairwise(cuts)
        if claim[max(a, at) : min(b, end)].strip()
    ]
    if len(said) < 2:
        return ""
    for s in said:
        if not _LISTED.fullmatch(s + " ") and not _states(check, _LISTED.sub("", s), rows):
            return (
                f"it holds the sentence {s!r}, which states no day, time, number or quote and"
                " nothing done by anybody on a side of the records it cites: give that sentence a"
                " part of its own, shown only when a record shows what it says, else open"
            )
    return ""


def _states(check: AnswerCheck, said: str, rows: Iterable[Any]) -> bool:
    """Whether a sentence states something of the kind that these records hold."""
    if re.search(r"\d", _LABEL.sub("", said)) or _QUOTE.search(said):
        return True
    if any(x.search(said) for x in (_MEASURED, _HOW, _NUMBER)):
        return True
    rows = list(rows)
    if len(said.split()) <= 5 and any(_heads(said, r.app or "") for r in rows):
        return True  # "WhatsApp.", "Telegram group chat."
    counter = check.counter
    sides = [counter.sides(r) for r in rows]
    on = {n for a, b, c, _ in sides for n in (*a, *b, *c)}
    named = {x[2] for x in counter._named(said, on)}  # noqa: SLF001
    if named - on:
        return False
    if _ACT.search(said) and (named or _HE.search(said)):
        return True
    if len(named) > 1:
        return True  # "Magsino to Dacanay, on Messenger"
    held = {w[:5] for r in rows for w in _WORD.findall((getattr(r, "text", "") or "").casefold())}
    mine = {w[:5] for w in _WORD.findall(said.casefold())} - {
        w[:5] for n in on for w in _WORD.findall(n.casefold())
    }
    return bool(named or _HE.search(said)) and bool(mine & held)


def _heads(said: str, app: str) -> bool:
    return bool(app) and app.casefold().split()[0] in said.casefold()
