"""One event, one record: the parts of a sentence called shown have to hold together.

"TikTok texted the phone the code 585961 on January 10" can be cut in two, and each piece rested on
a real record: the code on a text of another day, the rest on that day's text. Both are borne out,
and the claim is false. Two rules, for an answer that calls
every part shown; neither knows what a detail is about:

- A claim that names its days rests on records of those days. A record of a day that stands nowhere
  in the claim shows no part of it, unless the claim counts days from another ("the next evening").
- A sentence that tells of one event rests on one record: some record that is cited bears every one
  of its shown parts by itself. A sentence that names two times, two quotes, two acts, a reply or a
  number of things tells of more than one, and is not read here.

What cannot be read so is open; nothing here ever calls a part shown.
"""

from __future__ import annotations

import itertools
import re
from collections.abc import Sequence
from dataclasses import replace
from datetime import timedelta
from typing import TYPE_CHECKING, Any

from core.audit import claim_answer as ca
from core.audit import claim_sentences, claim_times
from core.audit.claim_one import _SET
from core.audit.claim_who import _ACTS, EITHER, fits

if TYPE_CHECKING:
    from core.audit.claim_answer import AnswerCheck, CitedRecord, Part

# "This Is DFIR was the one who wrote it" counts nothing
_THE_ONE = re.compile(r"\bthe one(?= (?:who|that|to)\b)|\b(?:no|any|every|some)[ -]?one\b", re.I)
_SECOND = re.compile(  # a second message or call beside the one told of
    r"\b(?:respon[ds]\w*|react\w*|reaction|return\w*|exchang\w*|again|another|conversations?"
    r"|correspond\w*|back|in turn|whereas|both|saved|stored|contacts?|meant|later|earlier"
    r"|follow\w*|preced\w*|previous\w*|next|apart|first|last|then)\b",
    re.I,
)
_FROM_A_DAY = re.compile(  # a day that the claim counts from another it names
    r"\b(?:next|following|later|earlier|previous|preceding|prior|yesterday|tomorrow|midnight|ago"
    r"|overnight|since|until|till|(?:before|after\w*)(?! (?:\d|noon)))\b",
    re.I,
)
_OF_A_FILE = re.compile(  # what no one record can bear
    r"\b(?:no|not|none|never|nothing|nobody|only|any|every|holds|contains?|shows? no)\b", re.I
)


def problems(check: AnswerCheck, claim: str, parts: Sequence[Part]) -> list[str]:
    """Why an answer that calls every part shown does not hold together, or nothing. One that has a
    part differ or open does not call the claim borne out."""
    if any(p.finding != "shown" for p in parts):
        return []
    why = (
        _of_another_day(check, claim, parts)
        or _cut_loose(check, claim, parts)
        or _of_nobody_there(check, claim, parts)
        or _of_two_records(check, claim, parts)
    )
    return [why] if why else []


def _cut_loose(check: AnswerCheck, claim: str, parts: Sequence[Part]) -> str:
    """A number that is a part by itself, "37567." or "5th", says nothing alone: it is judged with
    the words before it."""
    spans = sorted((*check._span(claim, p), n) for n, p in enumerate(parts))
    for (a, _, m), (c, d, n) in itertools.pairwise(spans):
        first, p = parts[m], parts[n]
        if not re.search(r"\d", p.words) or re.search(r"[^\W\d_]{3}", p.words):
            continue
        if not first.records or not p.records:
            continue
        cited = {x.id: x for x in (*p.records, *first.records)}
        whole = first.model_copy(update={"words": claim[a:d], "records": [*cited.values()]})
        check._places[whole.words] = a
        if why := check._part(claim, whole, list(cited)):
            return f"part {claim[c:d][:60]!r}: a number stands with the words it is of: {why[0]}"
    return ""


def _of_nobody_there(check: AnswerCheck, claim: str, parts: Sequence[Part]) -> str:
    """A call holds no words, so whoever a part names beside it is one of its two sides."""
    read = check.who.reading(claim)
    for p in parts:
        rows = [check.search.row(c.id) for c in p.records]
        if not rows or any(r is None or r.group for r in rows):
            continue
        a, b = check._span(claim, p)
        for x in read.people:
            if not a <= x.start < b or x.side or [q.kind for q in x.named] != ["name"]:
                continue
            on = check.who.on(rows)
            if not any(fits(replace(x, side=EITHER, verb=""), o) for o in on):
                return (
                    f"part {p.words[:60]!r}: {rows[0].id} does not name"
                    f" {claim[x.start : x.end].strip()!r} on either side, so that is open, or it"
                    " differs if this is the very call the claim means"
                )
    return ""


def _of_another_day(check: AnswerCheck, claim: str, parts: Sequence[Part]) -> str:
    plain = ca._blank(claim)
    days = list(ca._DAY.finditer(plain))
    if not days or _FROM_A_DAY.search(plain):
        return ""
    named = [ca._date(d, ca._year_near(days, d)) for d in days]
    for p in parts:
        if p.finding != "shown":
            continue
        a, b = check._span(claim, p)
        for r in (check.search.row(c.id) for c in p.records):
            if r is None or check._in_period(claim, r, a, b) is not False:
                continue
            moments = [t - timedelta(hours=h) for t, _ in check._moments([r.id], None, claim)
                       for h in (0, 6)]  # fmt: skip
            if any(n is None or [t.month, t.day] == [*n[1:]] and n[0] in (0, None, t.year)
                   for t in moments for n in named):  # fmt: skip
                continue
            return (
                f"part {p.words[:60]!r}: {r.id} is of another day than any the claim names, so it"
                " shows no part of it: cite the record of that day, or the part is open"
            )
    return ""


def _of_two_records(check: AnswerCheck, claim: str, parts: Sequence[Part]) -> str:
    plain = ca._flat(ca._blank(claim))
    ends = [m.end() for m in claim_sentences._END.finditer(ca._blank(claim))
            if not re.search(r"\b[ap]\.m\.\W*$", claim[: m.end()], re.I)]  # fmt: skip
    for a, b in zip([0, *ends], [*ends, len(claim)], strict=True):
        here = [p for p in parts if (s := check._span(claim, p))[0] < b and a < s[1]]
        cited: dict[str, CitedRecord] = {}
        for c in (c for p in here for c in p.records):
            if c.id not in cited or len(c.quote) > len(cited[c.id].quote):
                cited[c.id] = c
        rows = {i: check.search.row(i) for i in cited}
        bare = any(not p.records for p in here) and not _OF_A_FILE.search(plain[a:b])
        if len(cited) < 2 and not bare or not any(rows.values()):
            continue
        if _more_than_one(check, claim, plain, a, b):
            continue

        def copies(i: str, rows: dict[str, Any] = rows) -> list[str]:
            return [o for o in rows if o == i or rows[i] and rows[o]
                    and check.search.same_event(rows[i], rows[o])]  # fmt: skip

        if not bare and any(len(copies(i)) == len(cited) for i in cited):
            continue
        if not any(_bears(check, claim, here, [cited[o] for o in copies(i)])
                   for i in cited if rows[i]):  # fmt: skip
            return (
                f"part {here[-1].words[:60]!r}: the sentence tells of one message or call, and no"
                " one record it cites holds all that is called shown of it: judge every part by the"
                " record the claim means; what that one does not hold is open"
            )
    return ""


def _more_than_one(check: AnswerCheck, claim: str, plain: str, a: int, b: int) -> bool:
    """Whether a sentence tells of more than one message or call, or may."""
    said = _THE_ONE.sub(lambda m: " " * len(m[0]), plain[a:b])
    acts = [v for v in check.who.reading(claim).verbs if v.kind in _ACTS and a <= v.start < b]
    quotes = [q for q in ca._QUOTED.finditer(claim, a, b) if not check._a_name(claim, q)]
    clocks = list(ca._CLOCK.finditer(ca._undated(said)))
    long = [x for x in claim_times.amounts(said) if x.use == "length"]
    several = max(len(acts), len(quotes), len(clocks), len(long), len(ca._DAY.findall(said))) > 1
    return several or bool(_SET.search(said) or _SECOND.search(said))


def _bears(
    check: AnswerCheck, claim: str, here: Sequence[Part], records: list[CitedRecord]
) -> bool:
    """Whether one record, with its copies on other phones, bears each of some parts by itself. A
    part that rests on a search alone, "for 14 days", says nothing the record need not hold."""
    alone = [
        p.model_copy(update={"records": records, "searches": p.searches if p.records else []})
        for p in here
    ]
    return not any(check._part(claim, p, [c.id for c in records]) for p in alone)
