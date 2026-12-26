"""Whether a cited record is the one the claim means: a quote that somebody else wrote, and a record
of another day that nothing marks as the claimed one.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import replace
from typing import TYPE_CHECKING, Any

from core.audit import claim_against, claim_other, claim_said, claim_times
from core.audit import claim_answer as ca
from core.audit.claim_reach import _COUNTS, _SENTENCE_END, _level
from core.audit.claim_who import _ACTS, _JOINT, GOT, SENT, Someone, fits

if TYPE_CHECKING:
    from core.audit.claim_answer import AnswerCheck, Part

# a set of records or none: which of them a record breaks is no matter of one day
_OF_MANY = re.compile(
    r"\b(?:no|not|never|none|nobody|nothing|neither|without|only|first|last|latest|earliest|next"
    r"|every|each|all|any|until|since|stopped|ceased|began|again|other)\b|n't\b",
    re.I,
)

# between the verb and the quote: another sentence, or words that make the quote somebody else's
# ("answered QUILL's 'a'", "reacted to 'a'")
_NOT_THEIR_OWN = re.compile(r"[.;]\s|[.?!][\"”]\s|['’]s?\s|\b(?:react|lik|lov)\w*"
    r"|(?:answer|repl|respon)\w*\b(?!\W*(?:(?:with|that)\W*)?$)", re.I)  # fmt: skip
_A_CALL = re.compile(r"\b(?:calls?|voicemails?)\b", re.I)
_A_TEXT = re.compile(r"\b(?:text messages?|messages?|imessages?|texts?|sms)\b", re.I)
_REPLY = re.compile(r"(?:answer|repl|respon)\w*", re.I)


def swapped(check: AnswerCheck, claim: str, parts: Sequence[Part]) -> str:
    """Why a quote, or the call of a stated minute or length, is not of whoever the claim puts it
    down to, or "": "QUILL wrote 'a' and LIND wrote 'b'" with the two changed about. Read only where
    the name, its verb and that detail stand in one run, and refused only when every cited record
    with the detail went to that very person, or a reply came before the quote it follows."""
    read, blank = check.who.reading(claim), ca._blank(claim)
    spans = [(p, check._span(claim, p)) for p in parts if p.finding == "shown"]
    last: list[Any] = []  # the messages of the quote before this one
    for n, v in enumerate(read.verbs):
        who = v.subject
        end = read.verbs[n + 1].start if n + 1 < len(read.verbs) else len(claim)
        if stop := _SENTENCE_END.search(blank, v.end, end):
            end = stop.end()
        if v.kind == "call" and (semi := blank.find(";", v.end, end)) > 0:
            end = semi  # another call may be told of there
        if v.kind == "call":  # "rang twice; at 3:36 p.m. a call was made to them"
            end = min(end, next((b for a, b in read.events if a <= v.start < b), end))
        if (
            v.passive
            or not isinstance(who, Someone)
            or not who.named
            or re.search(
                r'["“”]', claim[who.end : v.start]
            )  # or the part says itself that it was not them:
            or not any(a <= who.start < b for _, (a, b) in spans)
        ):
            continue
        cited = [
            r for p, (a, b) in spans if a < end and v.start < b for r in check._rows(p) if r.ts
        ]  # fmt: skip
        of: list[tuple[str, list[Any]]] = []  # each detail, and the cited records that hold it
        if v.kind == "call":
            of = _of_detail(check, claim, blank[v.end : end], [r for r in cited if not r.group])
        elif v.kind in ("tell", "write", "send"):
            for q in ca._QUOTED.finditer(claim, v.end, end):
                joined = any(re.search(r"\w", m[0])
                             for m in _JOINT.finditer(read.text, v.end, q.start()))  # fmt: skip
                if joined or _NOT_THEIR_OWN.search(claim[v.start : q.start()]):
                    break
                words = f" {ca._words(q[1])} "
                of.append(
                    (q[0], [r for r in cited if r.group and words in f" {ca._words(r.text)} "])
                )
        for said, rows in of:
            sent, got = (replace(who, side=x, verb="") for x in (SENT, GOT))
            if rows and all(fits(got, o) and not fits(sent, o) for o in check.who.on(rows)):
                name = claim[who.start : who.end].strip(' ,"“”')
                return f"{rows[0].id}, the record of {said[:40]}, went to {name!r}, not from them"
            if v.kind == "call" or not rows:
                continue
            at = claim.index(said, v.end) + len(said)
            tail = blank[at:end]
            m = ca._CLOCK.search(tail)
            if (
                m
                and any(a <= at + m.start() < b for _, (a, b) in spans)
                and re.fullmatch(r"\W*at ", tail[: m.start()])
                and _of_detail(check, claim, m[0], rows) == [(m[0], [])]
            ):
                return f"{rows[0].id}, the message with {said[:40]}, is not of {m[0]}"
            if (
                _REPLY.match(v.word)
                and last
                and max(r.ts for r in rows) < min(r.ts for r in last)
            ):  # fmt: skip
                return f"{said[:40]} was written before what the claim says it answers"
            last = rows
    return ""


def _of_detail(check: AnswerCheck, claim: str, run: str, rows: list[Any]) -> list[tuple[str, Any]]:
    """The records of the one minute, or else of the one length, that a run of words names."""
    clocks = list(ca._CLOCK.finditer(run))
    long = [x for x in claim_times.amounts(ca._flat(run)) if x.use == "length"]
    if len(clocks) == 1 and not claim_times.bound(run[: clocks[0].start()]):
        at = ca._minutes(clocks[0])
        near = [
            r
            for r in rows
            if any(
                not known or any(abs(ca._minute_of(t) - w) <= 2 for w in at)
                for t, known in check._moments([r.id], None, claim)
                if t == r.ts  # when it began, in each zone the claim names
            )
        ]
        return [(clocks[0][0], near)]
    if len(long) == 1 and not clocks:
        near = [
            r for r in rows if r.duration_s and claim_times.fits_length(long[0], [r.duration_s])
        ]
        return [(long[0].said, near)]
    return []


_CODE = re.compile(r"(?<![\w$€£])#?\d[\d-]{2,}\d(?!\w)|(?<!\w)\d{3}(?!\w)")


def _marks(check: AnswerCheck, said: str, r: Any) -> bool:
    """Whether a message holds what a claim tells of it so plainly that it is the one meant: a
    code or a number of three figures or more, or three of its words of weight."""
    bare = check.search.without_names(ca._CLOCK.sub(" ", ca._undated(said)))
    held = re.sub(r"(?<=\d)-(?=\d)", "", r.text)
    if any(re.search(rf"(?<!\d){re.sub(r'\D', '', m[0])}(?!\d)", held)
           for m in _CODE.finditer(bare)):  # fmt: skip
        return True
    free = claim_against._FREE_STEMS | {claim_said._stem(a) for a in check.search.apps}
    return len((claim_said._content(bare) & claim_said._content(r.text)) - free) > 2


def _says_more(words: str) -> bool:
    """Whether a part says more than when something was."""
    return bool(set(re.findall(r"[^\W\d_]+", ca._timeless(words))) - ca._FILLERS - ca._OF_TIME)


def not_there(check: AnswerCheck, claim: str, p: Part, rows: Sequence[Any]) -> str:
    """Why a message or call that is told of beside another does not differ, or "": what it cites
    is that other one, or a call where a message is told of. Its own record is missing, and that
    contradicts nothing."""
    read, (a, b) = check.who.reading(claim), check._span(claim, p)
    said = read.text[a:b]
    acts = [v for v in read.verbs if v.kind in _ACTS and not v.word.endswith("ing")]
    here = [v for v in acts if a <= v.start < b]
    if not rows or not here or _OF_MANY.search(said) or _COUNTS.search(ca._countable(said)):
        return ""
    if ca._CLOCK.search(said) or ca._QUOTED.search(p.words):
        return ""
    told = {
        c.id
        for q in check.parts
        if q.finding == "shown"
        for x, y in [check._span(claim, q)]
        if y <= a and _says_more(q.words)
        for c in q.records
    }
    after = said if any(r.group for r in rows) else re.sub(r"\banswer\w*", " ", said)
    # "answered a call" is said of the very call
    if claim_other._GOES_ON.search(after) and all(r.id in told for r in rows):
        return (
            f"{rows[0].id} is the message or call that the claim tells of before this one, and no"
            " record of this one is cited: what is missing from the files contradicts nothing, so"
            " this part is open"
        )
    minutes = {w for m in ca._CLOCK.finditer(ca._blank(claim)) for w in ca._minutes(m)}
    at = [ca._minute_of(t) for t, _ in check._moments([r.id for r in rows], None, claim)]
    if (
        _A_TEXT.search(said)
        and not _A_CALL.search(said)
        and not any(r.group for r in rows)
        and not any(abs(t - w) <= 2 for t in at for w in minutes)
    ):
        return (
            f"{rows[0].id} is a call at another time than the claim gives, and this part tells of a"
            " message: that one may not be in these files, so it is open"
        )
    return ""


def another_day(check: AnswerCheck, claim: str, p: Part) -> str:
    """Why a record of another day does not differ from a claimed one: nothing marks it as the very
    message or call that the claim means, so that one may be missing from the files."""
    rows = [r for c in p.records if (r := check.search.row(c.id)) and r.ts]
    if not rows:
        return ""
    read, blank = check.who.reading(claim), ca._blank(claim)
    text = _level(blank)
    a, b = check._span(claim, p)
    ends = [0, *(m.end() for m in _SENTENCE_END.finditer(text)), len(text)]
    low = max(e for e in ends[:-1] if e <= a)
    high = min(e for e in ends[1:] if e >= b)
    if not re.search(r"\w", text[low:a] + text[b:high]):  # "Code 553988, by text. Thurs 9/17/20."
        low = max((e for e in ends if e < low), default=low)
    said = text[low:high]
    if _OF_MANY.search(said) or _COUNTS.search(ca._countable(said)) or ca._day_ranges(said):
        return ""  # what is said of a whole period is weighed by claim_reach.py
    days = [m for m in ca._DAY.finditer(blank, a, b)] or [*ca._DAY.finditer(blank)]
    dated = [d for m in days if not claim_times.bound(blank[: m.start()])
             and (d := ca._date(m, None))]  # fmt: skip
    if len(dated) != 1:
        return ""
    if told := [(x, y) for x, y, *_ in read.told if low <= x < high]:
        # what it is said to say marks it, unless the answer finds none of that in it either
        spans = [(q.finding, check._span(claim, q)) for q in check.parts]
        of = {f for f, (i, j) in spans if any(i < y and x < j for x, y in told)}
        if of != {"differs"} or any(x <= days[0].start() < y for x, y in told):
            return ""
    if any(x in read.text[low:high] for x in "\0") or claim_times.bound(blank[: days[0].start()]):
        return ""
    clocks = [ca._minutes(m) for m in ca._CLOCK.finditer(text, low, high)]
    lengths = [x for x in claim_times.amounts(ca._flat(said)) if x.use == "length"]
    for r in rows:
        moments = [t for t, _ in check._moments([r.id], None, claim)]
        if any((t.month, t.day) == dated[0][1:] for t in moments):
            return ""
        at = [ca._minute_of(t) for t in moments]
        held = check._line_forms(r.id)[1]
        if any(f" {ca._words(q)} " in held for q in ca._QUOTED.findall(claim)):
            return ""
        if any(abs(t - w) <= 2 for ws in clocks for w in ws for t in at):
            return ""
        if r.duration_s and any(claim_times.fits_length(x, [r.duration_s]) for x in lengths):
            return ""
        if r.group and _marks(check, said, r):
            return ""
    what = "message" if rows[0].group else "call"
    return (
        f"{rows[0].id} stands on another day than {days[0][0]!r}, and neither its words, its time"
        f" of day nor its length marks it as the very {what} the claim means: that one may not be"
        " in these files, so the day is open"
    )
