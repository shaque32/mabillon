"""What a claim calls somebody, and a second call it tells of, laid beside the records.

A record stores accounts. That the account that wrote or called is a supplier, a victim or
somebody's brother stands in none, so such a word for the sender, the caller or the receiver of a
claim's own message or call is a part of its own, and open. It is read only where the word is one
of a closed list, is itself the party, and is said by the claim and not by a message; every other
word for a party is for claim_party.py. A word that the files or the case use for that very account
is no role.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from typing import TYPE_CHECKING, Any

from core.audit import claim_answer as ca
from core.audit import claim_one
from core.audit.claim_who import (
    _ADVERB,
    _ITEM,
    _LINKS,
    _STRAIGHT,
    _THE_ONE,
    _VERBS,
    EITHER,
    GOT,
    SENT,
    Reading,
    Sides,
    Someone,
    fits,
    words_of,
)

if TYPE_CHECKING:
    from core.audit.claim_answer import AnswerCheck, Part

_KIN = (
    "brother|sister|mother|father|son|daughter|wife|husband|girlfriend|boyfriend|fianc[eé]e?|cousin"
    "|uncle|aunt|nephew|niece|grandmother|grandfather|spouse|ex-wife|ex-husband|roommate|neighbor"
)
_OFFICER = r"(?:detective|(?:special )?agent|officer|trooper|investigator|deputy)"
_A_ROLE = re.compile(
    r"(?P<lead>(?:one of )?(?:the|an?|his|her|their|its|one|another|two|three|that|this)"
    r"(?: same| other)? )?(?P<more>(?:[\w-]+ ){0,3}?)"
    r"(?P<head>co-?conspirator|conspirator|accomplice|associate|supplier|buyer|seller|dealer"
    r"|distributor|trafficker|middleman|broker|customer|client|courier|runner|driver|victim"
    r"|witness|informant|co-?defendant|boss|partner|friend|employee|colleague|co-?worker|lawyer"
    rf"|{_KIN}|undercover(?: {_OFFICER})?)(?P<many>e?s)?"
)
# What may follow such a word when it is itself the party: "the courier company" is another.
_ENDS = re.compile(
    rf"\W*$|[^\w' ]| (?:{_LINKS}|the|an?|his|her|their|again|twice|once|one|two|three|four"
    rf"|five|six|several|{_ADVERB.pattern})\b| \W"
    rf"| \d|'s? (?:[\w-]+ ){{0,2}}?(?:{_ITEM}|phone|cell|cellphone|number|account|line)\b"
)
# Verbs that tell of a message or a call by themselves; any other needs one named beside it.
_SPEAKS = re.compile(
    r"told|asked|instructed|directed|warned|advised|informed|notified|ordered|reminded|urged"
    r"|wrote|written|writing|replied|responded|answered|text(?:ed|ing)|messag(?:ed|ing)"
    r"|e-?mailed|call(?:ed|ing)|(?:tele)?phoned|dial(?:l)?ed|rang|facetimed|contacted|contact"
    rf"|heard|{_THE_ONE}"
)
_TELLS = re.compile(f"{_VERBS['tell']}|{_VERBS['write']}")
_ITEM_OR_WORDS = re.compile(rf"\b{_ITEM}\b|\0")
_DOES = re.compile(  # "A supplier in Newark had called"
    rf"(?: (?:in|for|near) (?:the )?\w+)?{_STRAIGHT.pattern}"
    r"(?:(?:was|were|is|are|been|being) (?:[a-z]+ ){0,2}?)?"
)
_AFTER_TOLD = re.compile(r"[\s,]*(?:(?:and|but|while|then|when|as|because|so|which)\b\s*)*")
_PASSES_ON = re.compile(r"(?:forward|shar|relay)")
_BY_OFFICER = re.compile(
    rf"(?:^|[^\w\s] ?|\b(?:and|when|then) )(?P<a>(?:an?|the) {_OFFICER})(?: then| also| later)?"
    r" (?:called|texted|messaged|phoned|telephoned) (?P<who>)"
    rf"|\b(?:calls?|texts?|messages?|voicemails?) (?:from|to) (?P<b>(?:an?|the) {_OFFICER})"
    r"(?=\W*$|[,;.]| (?:at|on|in|about|that)\b)"
)
_SAME = re.compile(  # it names whom an earlier record names
    r"the same (?:number|caller|person|sender|account|contact|user|man|woman|writer|party|phone)"
)
_CUSTOMER = ("customer", "client")


def problem(check: AnswerCheck, claim: str, p: Part, rows: Sequence[Any]) -> str:
    """Why a part that calls a party by a role no record holds is not shown, or ""."""
    read, (start, end) = check.who.reading(claim), check._span(claim, p)
    on = check.who.on(rows)
    for x in read.sided:
        if not start <= x.start < end or x.named or x.side not in (SENT, GOT, EITHER):
            continue
        if _SAME.fullmatch(x.pieces[-1].text) and on and not any(o.of(x.side) for o in on):
            return (
                f"{on[0].row.id} names nobody on that side, so that it was"
                f" {claim[x.start : x.end]!r} as before is open, a part of its own"
            )
        if (m := _role(read, x)) and not _known_by_it(m, x, on) and not _spoken_of(read, m, x, on):
            return _say(claim[x.start : x.end])
    for m in _BY_OFFICER.finditer(read.text):
        at = m.start("a") if m["a"] else m.start("b")
        party = m["b"] or (who := read._at(m.end())) and who.named
        said = (m["a"] or m["b"]).split()[-1]
        if party and start <= at < end and not _in_told(read, at) and not _called(said, on):
            return _say(claim[at : at + len(m["a"] or m["b"])])
    return ""


def alike(check: AnswerCheck, claim: str, p: Part, rows: Sequence[Any]) -> str:
    """Why records do not differ from a part for want of a role: they store everybody else that
    the part names, and which role an account's user has stands in none."""
    on = check.who.on(rows)
    people = check.who.placed(claim, check._span(claim, p), rows, check._left_open, p)
    if not on or any(o.row.direction == "unknown" for o in on) or not all(
        any(fits(x, o) for o in on) for x in people
    ):  # fmt: skip
        return ""
    return problem(check, claim, p, rows)


def _say(said: str) -> str:
    return (
        f"no record says that anybody is {said!r}: make those words a part of their own, open; the"
        " words, the time and the app can stay shown without them"
    )


def _role(read: Reading, x: Someone) -> re.Match[str] | None:
    """The role by which alone the claim calls a party of its own message or call."""
    p, text = x.pieces[-1], read.text
    m = _A_ROLE.fullmatch(p.text)
    if p.kind != "role" or m is None or not _ENDS.match(text, x.end) or _in_told(read, x.start):
        return None
    if not (m["lead"] or m["many"] and not m["more"] or re.search(r"\w'?s?'s? $", text[: p.start])):
        return None
    if x.at > x.end and x.verb != "contact" and not _DOES.fullmatch(text, x.end, x.at):
        return None  # "answering a customer from the account X told"
    if _PASSES_ON.match(x.verb):
        return None  # "forwarded a text from his supplier": whose text it was, not who sent it
    if _SPEAKS.fullmatch(x.verb):
        return m
    if _TELLS.fullmatch(x.verb):
        return None  # "answering a customer": told by the way
    a, b = next((e for e in read.events if e[0] <= x.start < e[1]), (0, len(text)))
    plain = text[a:b]
    for c, d in read.told_at:
        c, d = max(c, a) - a, min(d, b) - a
        plain = plain[:c] + " " * (d - c) + plain[d:] if c < d else plain
    return m if _ITEM_OR_WORDS.search(plain) else None


def _in_told(read: Reading, at: int) -> bool:
    """Whether a place stands in what the claim says somebody said, or goes right on after it."""
    return any(
        a <= at and (at < b or bool(_AFTER_TOLD.fullmatch(read.text, b, at)))
        for a, b in read.told_at
    )


def _called(word: str, on: Sequence[Sides]) -> bool:
    """Whether a record's side is called by a word: by the case, by a phone, or by itself."""
    me = re.compile(rf"\b(?:this is|i'?m|i am|it'?s)(?: \w+){{0,3}} {word}\b", re.I)
    return any(
        word in a.words for o in on for a in o.of(EITHER)
    ) or any(me.search(o.row.text or "") for o in on)  # fmt: skip


def _known_by_it(m: re.Match[str], x: Someone, on: Sequence[Sides]) -> bool:
    return known(m["head"], on)


def known(head: str, on: Sequence[Sides]) -> bool:
    """Whether the files or the case call an account on a record by a word, or its user does."""
    short = {"mother": "mom", "father": "dad"}.get(head, head)
    if _called(head, on) or _called(short, on) or _called(words_of(head)[-1], on):
        return True
    # "88911 told its customer": whoever a company's own short code writes to
    return head in _CUSTOMER and any(
        3 <= len(d) <= 6 for o in on for a in o.of(EITHER) for d in a.digits
    )


def _spoken_of(read: Reading, m: re.Match[str], x: Someone, on: Sequence[Sides]) -> bool:
    """Whether a role may be what a message says, though the claim does not say so: a message has
    the word, and somebody named wrote it. "According to LIND's text, the driver called"."""
    return told_of(read, m["head"], x.start, on)


def told_of(read: Reading, head: str, at: int, on: Sequence[Sides]) -> bool:
    wrote = any(y.named and y.side == SENT and y.start < at for y in read.people)
    return wrote and any(head in (o.row.text or "").casefold() for o in on)


# ---------------------------------------------------------------- the same two, a second time

# Between two clock times: the same call or message made again, by the same to the same.
_AND_AT = re.compile(
    r"(?: ?[ap]\.?m\.?)?(?: (?:e[sd]?t|c[sd]?t|m[sd]?t|p[sd]?t|utc))?,?(?: and| then| again| later"
    r"| once more| a second time| also)+(?: at| around| about| approximately)* ",
    re.I,
)
_AGAIN = re.compile(
    r"\b(?:(?:called|phoned|telephoned|rang|dialed|texted|messaged|wrote|tried)(?: \S+){0,2}?"
    r" (?:again|back|once more|a second time)|returned (?:the|his|her|their|that|\S+'s) (?:\w+ )?"
    r"(?:call|message|text)|(?:from )?the same (?:number|caller|person|sender|account))\b"
)


def second_time(check: AnswerCheck, claim: str, parts: Sequence[Part]) -> str:
    """Why a claim that has the same two in touch again at a second time of day is not shown so:
    the cited record of the first time holds everybody the claim names, and what is cited at the
    second is of somebody else, or names nobody."""
    read = check.who.reading(claim)
    names = []
    for x in read.people:
        if not x.named or _in_told(read, x.start):
            continue
        if all(p.kind in ("name", "number") for p in x.named):
            names.append(x)
        elif x.side:
            return ""  # somebody whom the case does not know
    text = ca._undated(ca._blank(read.text))
    clocks = [m for m in ca._CLOCK.finditer(text) if ":" in m[0] and not _in_told(read, m.start())]
    if len(clocks) < 2 or not names:
        return ""
    whom = [Someone(x.start, x.end, x.pieces) for x in names]  # on whichever side
    first, last = clocks[0], None
    for m in clocks:
        before, last = last, m
        again = before and (
            _AND_AT.fullmatch(text, before.end(), m.start())
            or _AGAIN.search(text, *_clause(text, before.end(), m))
        )
        if not again:
            continue
        spans = [(p, *check._span(claim, p)) for p in parts]
        told = [p for p, a, b in spans for at in (m.start(), again.end() - 1) if a <= at < b]
        if len(told) < 2 or any(p.finding != "shown" for p in told):
            continue
        p = told[0]
        cited = [r for q in parts for c in q.records if (r := check.search.row(c.id))]
        one, two = (_at(check, claim, x, cited) for x in (first, m))
        if not one or not two or {r.id for r in one} & {r.id for r in two}:
            continue
        if any(_holds(whom, o) for o in check.who.on(one)) and not any(
            _holds(whom, o) for o in check.who.on(two)
        ):
            return (
                f"part {p.words[:60]!r}: {two[0].id}, at {m[0]}, is not between the same two as"
                f" {one[0].id}, whom the claim says it was: it is open or differs, a part of its"
                " own"
            )
    return ""


def _clause(text: str, start: int, m: re.Match[str]) -> tuple[int, int]:
    """The words about one clock time: from the one before it to the end of its own sentence."""
    stop = re.compile(r"[;,]|(?<!\.m)\.(?=\s|$)|\b(?:and|but|while|when|before|after)\b").search(
        text, m.end()
    )
    return start, stop.start() if stop else len(text)


def _at(check: AnswerCheck, claim: str, m: re.Match[str], rows: Sequence[Any]) -> list[Any]:
    """The cited records of a time of day."""
    d = claim_one._clock(check, claim, m)
    return [r for r in rows if d and r.ts and not d.against(r)]


def _holds(whom: Sequence[Someone], o: Sides) -> bool:
    return all(fits(x, o) for x in whom)


__all__ = ["known", "problem", "second_time", "told_of"]
