"""One event, one record: the parts of a sentence called shown have to hold together.

"TikTok texted the phone the code 585961 on January 10" can be cut in two, and each piece rested on
a real record: the code on a text of another day, the rest on that day's text. Both are borne out,
and the claim is false. Three rules, for an answer that calls every part shown; none knows what a
detail is about:

- A number that is a part by itself is judged with the words before it.
- A person a part names beside a call is one of the call's two sides.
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
from core.audit import claim_said, claim_sentences, claim_times
from core.audit.claim_one import _SET
from core.audit.claim_who import _ACTS, EITHER, fits

_MONTH_NAMES = (
    "january february march april may june july august september october november december".split()
)

if TYPE_CHECKING:
    from core.audit.claim_answer import AnswerCheck, CitedRecord, Part

# "This Is DFIR was the one who wrote it" counts nothing
_THE_ONE = re.compile(r"\bthe one(?= (?:who|that|to)\b)|\b(?:no|any|every|some)[ -]?one\b", re.I)
_THE_ONE_TOLD = re.compile(  # "The earlier text from 0188 gave the code": one text
    r"^\W*the (?:earlier|later|latter|former) (?:text|sms|message|call)\b",
    re.I,
)
_SAYING = re.compile(  # what one text is said to say, twice over
    r"\b(?:asking|saying|telling|writing|stating|offering|giving|requesting|informing|warning"
    r"|instructing|agreeing|promising)\b",
    re.I,
)
_IN_ONE = re.compile(
    r"\bin (?:one|a single|the same|that same|a|the) (?:single )?(?:message|text|sms)\b"
    r"(?! message| conv| thread| chat)",
    re.I,
)
_SECOND = re.compile(  # a second message or call beside the one told of
    r"\b(?:respon[ds]\w*|react\w*|reaction|return\w*|exchang\w*|again|another|conversations?"
    r"|correspond\w*|back|in turn|whereas|both|saved|stored|contacts?|meant|later|earlier"
    r"|follow\w*|preced\w*|previous\w*|next|apart|first|last|then)\b",
    re.I,
)
_BESIDE = re.compile(  # and one that a time or a length is told by: "a minute before the call"
    r"\b(?:seconds?|minutes?|hours?|days?|weeks?) (?:before|after\w*|prior)\b"
    r"|\bthan\b[^.;]*\b(?:calls?|texts?|messages?)\b|\bthe repl(?:y|ies)\b",
    re.I,
)
_FROM_A_DAY = re.compile(  # a day that the claim counts from another it names, which
    # claim_days.py counts; "three days before the search" moves nothing
    r"\b(?:(?:next|following|previous|preceding|prior) (?:\w+ )?(?:day|morning|afternoon|evening"
    r"|night|(?:mon|tues|wednes|thurs|fri|satur|sun)day)"
    r"|(?:minutes?|hours?|days?|nights?|weeks?) (?:later|earlier|thereafter|(?:after|before) that)"
    r"|the day (?:before|after)(?=,)|yesterday|tomorrow|overnight|(?:past|after) midnight)\b",
    re.I,
)
_THE_SAME = re.compile(  # a sentence that goes on about the message or call before it
    r"\s*(?:(?:the|that|this|the same|said) (?:text|sms|message|call|voicemail|email|e-mail|one"
    r"|recording|conversation|exchange)|it|which|this|that)\b(?! (?:day|same day|evening|night"
    r"|morning|afternoon|week|month|was the)\b)",
    re.I,
)
# one thing said in two messages: "sent the same code", "gave the code again", "resent the code"
_THING = r"(?:code|pin|password|passcode)"
_ONCE_MORE = re.compile(
    rf"\b(?:the|that|this|an?) (?:very )?(?:same|identical) (?:\w+ ){{0,2}}{_THING}\b"
    r"|\ban identical (?:text |chat )?(?:message|text)\b"
    rf"|\b(?:repeat|re-?sen[dt]|re-?sent)\w* (?:\w+ ){{0,3}}{_THING}\b"
    rf"|\b{_THING} (?:was|is|were) (?:repeated|re-?sent|the same|identical)\b"
    r"|\bagain (?:gave|sent|texted|provided) (?:the|that|its|her|his) (?:\w+ ){0,2}(?:code|pin)\b"
    r"|\b(?:the|that) (?:\w+ )?(?:code|pin)\b[^.;,]{0,30}\b"
    r"(?:again(?! later)|twice|thrice|(?:two|three|four"
    r"|\d) times)\b",
    re.I,
)
_A_MONTH = re.compile(  # "a January 2026 text", with no day
    rf"\b(?:{'|'.join(_MONTH_NAMES)})(?:,? (\d{{4}}))?\b", re.I
)
_WRITING_OF = re.compile(r" (?:text|sms|message|call|voicemail|chat|exchange)", re.I)
_AS_ANOTHER = re.compile(  # "gave the code 204417, as the March 2 text also did"
    r"(?<=,) (?:just )?as (?:did\b|had\b|[^,.;]{1,60}? (?:did|had|was|were)\b)", re.I
)
_TURNS = re.compile(
    r",|\(|;| [–—-] |(?<= )(?:like|just like|as|matching|than|unlike|the same|again|and|but)\b",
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
        _cut_loose(check, claim, parts)
        or _of_nobody_there(check, claim, parts)
        or _of_two_records(check, claim, parts)
        or _of_another_day(check, claim, parts)
        or _not_the_same(check, claim, parts)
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
    if not days:
        return _of_another_month(check, plain, parts)
    if any(
        ca._EXAMINED.search(plain[max(0, d.start() - 60) : d.start()])
        or ca._EXAMINED.match(plain[d.end() :])
        for d in days
    ):
        return ""  # "the extraction of March 7 shows"
    named = [ca._date(d, ca._year_near(days, d)) for d in days]
    for p in parts:
        if p.finding != "shown":
            continue
        if p.searches and _SET.search(p.words):  # "holds four messages", of any day
            continue
        a, b = check._span(claim, p)
        # "the next day", said in its sentence so far or, when that names no day, before it
        starts = [m.end() for m in claim_sentences._END.finditer(plain) if m.end() <= a]
        since = max(starts, default=0)
        if _FROM_A_DAY.search(plain[since if any(since <= d.start() < b for d in days) else 0 : b]):
            continue
        far = [c for c in p.records if _elsewhen(check, claim, c.id, (a, b), named)]
        near = [c for c in p.records if c not in far]
        if far and (not near or not _bears(check, claim, [p], near)):
            return (
                f"part {p.words[:60]!r}: {far[0].id} is of another day than any the claim names, so"
                " it shows no part of it: cite the record of that day, or the part is open"
            )
    return ""


def _of_another_month(check: AnswerCheck, plain: str, parts: Sequence[Part]) -> str:
    """The same for a claim that names one month and no day, "a January 2026 text"."""
    named = {
        (_MONTH_NAMES.index(m[0].split()[0].strip(",").casefold()) + 1, int(m[1] or 0))
        for m in _A_MONTH.finditer(plain)
        if m[0][0].isupper() and (m[1] or _WRITING_OF.match(plain, m.end()))
    }
    others = [m[0] for m in _A_MONTH.finditer(plain) if m[0][0].isupper()]
    others = {w.split()[0].strip(",").casefold() for w in others}
    if len(others) != 1 or not named or ca._EXAMINED.search(plain) or _FROM_A_DAY.search(plain):
        return ""
    month, year = max(named, key=lambda x: x[1])
    for p in parts:
        if p.finding != "shown" or p.searches and _SET.search(p.words):
            continue
        for c in p.records:
            at = [t for t, _ in check._moments([c.id], None, plain)]
            at += [t - timedelta(hours=6) for t in at]
            if at and not any(t.month == month and year in (0, t.year) for t in at):
                return (
                    f"part {p.words[:60]!r}: {c.id} is of another month than the claim names, so it"
                    " shows no part of it: cite the record of that month, or the part is open"
                )
    return ""


def _not_the_same(check: AnswerCheck, claim: str, parts: Sequence[Part]) -> str:
    """Two messages that a claim calls the same, "sent the same code", hold a code or their words
    in common."""
    m = _ONCE_MORE.search(ca._blank(claim))
    if not m:
        return ""
    rows = {c.id: check.search.row(c.id) for p in parts for c in p.records}
    texts = [r.text for r in rows.values() if r is not None and r.text]
    if not texts:
        return ""
    long = [
        set(re.findall(r"(?<!\d)\d{4,}(?!\d)", re.sub(r"(?<=\d)[ -](?=\d)", "", t))) for t in texts
    ]
    alike = len({" ".join(re.findall(r"\w+", t.casefold())) for t in texts}) == 1
    if len(texts) > 1 and (alike or set.intersection(*long)):
        return ""
    return (
        f"{m[0]!r}: the messages it cites do not hold one and the same, so that is open: cite each"
        " message that holds it, or it differs if the record it means holds another"
    )


def _elsewhen(
    check: AnswerCheck,
    claim: str,
    record: str,
    span: tuple[int, int],
    named: Sequence[tuple[int, int, int] | None],
) -> bool:
    """Whether a record is plainly of a day that the claim does not name."""
    r = check.search.row(record)
    if r is None:
        return False
    when = check._period(claim, *span)
    if when.holds(r) is not False and (when.bounded or when.silent):
        return False
    told = check._days_told([r]) if r.group else set()  # "a pickup on March 14"
    if any(n is None or n[1:] in told for n in named):
        return False
    moments = [t - timedelta(hours=h) for t, _ in check._moments([r.id], None, claim)
               for h in (0, 6)]  # fmt: skip
    return not any(
        [t.month, t.day] == [*n[1:]] and n[0] in (0, None, t.year)
        for t in moments for n in named if n
    )  # fmt: skip


def _of_two_records(check: AnswerCheck, claim: str, parts: Sequence[Part]) -> str:
    plain = ca._flat(ca._blank(claim))
    ends = [m.end() for m in claim_sentences._END.finditer(ca._blank(claim))
            if not re.search(r"\b[ap]\.m\.\W*$", claim[: m.end()], re.I)]  # fmt: skip
    ends = [e for e in ends if not _THE_SAME.match(claim, e)]
    ends = sorted([*ends, *(m.start() for m in _AS_ANOTHER.finditer(plain)),
                   *_beside_days(claim)])  # fmt: skip
    for a, b in zip([0, *ends], [*ends, len(claim)], strict=True):
        here = [q for p in parts if (q := _within(check, claim, p, a, b))]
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
                    and (check.search.same_event(rows[i], rows[o])
                         or _answers(check, rows[i], rows[o]))]  # fmt: skip

        if not bare and any(len(copies(i)) == len(cited) for i in cited):
            continue
        # "asking where QUILL was and asking for $300", each half on a text of its own
        halves = len(_SAYING.findall(plain[a:b])) > 1 and not any(
            all({c.id for c in p.records} & set(copies(i)) for p in here if p.records)
            and len(here) > 1
            for i in cited
        )
        if halves or _THE_ONE_TOLD.search(plain[a:b]) or not any(
                _bears(check, claim, here, [cited[o] for o in copies(i)])
                   for i in cited if rows[i]):  # fmt: skip
            return (
                f"part {here[-1].words[:60]!r}: the sentence tells of one message or call, and no"
                " one record it cites holds all that is called shown of it: judge every part by the"
                " record the claim means; what that one does not hold is open"
            )
    return ""


def _beside_days(claim: str) -> list[int]:
    """Where a claim turns to another day than the one it has told of: "gave the code 204417, the
    same code as on March 2". What stands before is of the first day alone."""
    plain = ca._blank(claim)
    ranges, days = ca._day_ranges(plain), list(ca._DAY.finditer(plain))
    out = []
    for d, e in itertools.pairwise(days):
        between = plain[d.end() : e.start()]
        if any(r[0] <= e.start() < r[1] for r in ranges) or re.search(
            r"[.!?][\"”]? [A-Z\"“]", claim[d.end() : e.start()]
        ):  # an end of a period, or a sentence of its own
            continue
        year = re.match(r",? \d{4},?", between)  # "January 10, 2026,"
        lo = year.end() if year else 0
        marks = [m.start() for m in _TURNS.finditer(between, lo)]
        hard = [x for x in marks if between[x] in ",(;" or between[x] == " "]
        if marks and re.search(r"\w{3}", between[lo : (hard or marks)[-1]]):
            out.append(d.end() + (hard or marks)[-1])
    return out


def _answers(check: AnswerCheck, r: Any, asked: Any) -> bool:
    """Whether a message is a yes or no to the question right before it in its chat: "yes ill pay"
    says a sum only with "70 for the lamp?"."""
    if not r.group or r.group != asked.group or r.sides[0] == asked.sides[0]:
        return False
    if not (r.ts and asked.ts and asked.ts <= r.ts and "?" in asked.text):
        return False
    if not (claim_said._STARTS_YES.search(r.text) or claim_said._STARTS_NO.search(r.text)):
        return False
    between = check.search.over(asked.ts, r.ts)
    return {x.id for x in between if x.group == r.group} <= {r.id, asked.id}


def _within(check: AnswerCheck, claim: str, p: Part, a: int, b: int) -> Part | None:
    """What a part says of one sentence: a part may run over two of them."""
    c, d = check._span(claim, p)
    lo, hi = max(a, c), min(b, d)
    if lo >= hi or not (words := claim[lo:hi]).strip():
        return None
    if words == p.words:
        return p
    check._places[words] = lo
    return p.model_copy(update={"words": words})


def _more_than_one(check: AnswerCheck, claim: str, plain: str, a: int, b: int) -> bool:
    """Whether a sentence tells of more than one message or call, or may."""
    said = _THE_ONE.sub(lambda m: " " * len(m[0]), plain[a:b])
    acts = [v for v in check.who.reading(claim).verbs if v.kind in _ACTS and a <= v.start < b]
    if _IN_ONE.search(said) and not re.search(r"\b(?:an)?other\b", said, re.I):
        return False
    # "texted X, asking for $300": what a text is said to say is no act beside its sending
    sent = [v.start for v in acts if v.kind in ("send", "write") and not v.word.endswith("ing")]
    said_so = [v for v in acts if v.kind in ("tell", "write") and v.word.endswith("ing")]
    if sent:
        acts = [v for v in acts if v not in said_so or v.start < sent[0]]
    quotes = [q for q in ca._QUOTED.finditer(claim, a, b) if not check._a_name(claim, q)]
    written = ca._blank(claim)[a:b]  # hours and days are read in the claim's own capitals
    clocks = list(ca._CLOCK.finditer(ca._undated(written)))
    long = [x for x in claim_times.amounts(said) if x.use == "length"]
    days = ca._DAY.findall(written)
    several = max(map(len, (acts, quotes, clocks, long, days))) > 1
    said = _THE_ONE_TOLD.sub(lambda m: " " * len(m[0]), said)
    return several or any(rx.search(said) for rx in (_SET, _SECOND, _BESIDE))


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
