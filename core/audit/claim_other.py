"""Which parts of a claim speak of another record than the one its clock time or its quote marks.

"At 9:14 ADA wrote 'on my way to the shop'; her call to BEN right after ran four minutes; it was
the last message between them." The quote marks one message. The call's length is judged by the
call, and "the last" is broken by a later message, never by the marked one. Only what the claim's
own words and the records' own order say counts here; anything else is judged by the marked record.
"""

from __future__ import annotations

import re
from collections.abc import Collection, Iterable, Sequence
from datetime import date, timedelta
from typing import TYPE_CHECKING, Any

from core.audit import claim_answer as ca
from core.audit import claim_marks, claim_times
from core.audit.claim_who import _SAME_ONE, clocks_of

if TYPE_CHECKING:
    from core.audit.claim_answer import AnswerCheck, Part
    from core.audit.claim_reach import Reach
    from core.audit.record_search import RecordSearch

_ENDS = re.compile(r"[.!?][\"”')]*\s+(?=[\"“'(]?[A-Z\d])(?<!\b[ap]\.m\. )")
_A_NUMBER = re.compile(r"\bending (?:in|with) \d{3,}|\d{3}[ .)-]*\d{3}[ .-]?\d{4}\b", re.I)
_A_CALL = re.compile(r"\b(?:calls?|voicemails?)\b", re.I)
_ITEM = r"(?:\w+ ){0,3}?(?:messages?|imessages?|texts?|calls?|contacts?|communications?)\b"
_LAST = re.compile(rf"\b(?:last|latest|final|most recent) {_ITEM}", re.I)
_FIRST = re.compile(rf"\b(?:first|earliest) {_ITEM}", re.I)
_NONE = re.compile(rf"\b(?:no|only|without an?y?) {_ITEM}", re.I)
_A_CONTACT = re.compile(r"\b(?:contacts?|communications?)\b", re.I)
_THOSE_TWO = re.compile(r"\bbetween (?:those|these|the) two (?:messages|texts)\b", re.I)
_ANOTHER = re.compile(r"^\W*(?:and |but |while )?the (?:second|third|other|next)\b", re.I)
_MOVED = re.compile(r"\b(?:earlier|later|before|after|then|next)\b", re.I)


def _sentence(claim: str, at: int) -> tuple[int, int]:
    ends = [0, *(m.end() for m in _ENDS.finditer(claim)), len(claim)]
    n = max(i for i, e in enumerate(ends[:-1]) if e <= at)
    return ends[n], ends[n + 1]


_Found = Sequence[re.Match[str]]


def of_sentence(
    claim: str, span: tuple[int, int], clocks: _Found, days: _Found
) -> tuple[_Found, _Found]:
    """The clock times and the days of the one sentence that a part stands in. One with no day of
    its own is of the last day named before it, unless its words move it to another."""
    a, b = _sentence(claim, span[0])
    if span[1] > b + 1:
        return [], []
    here = [m for m in days if a <= m.start() < b]
    if not here and not _MOVES_THE_DAY.search(claim[a:b]):
        here = [m for m in days if m.start() < a][-1:]
    return [m for m in clocks if a <= m.start() < b], here


_MOVES_THE_DAY = re.compile(
    r"\b(?:days?|weeks?|months?|nights?|tomorrow|yesterday|next|following|previous|morning|evening"
    r"|(?:mon|tues|wednes|thurs|fri|satur|sun)day)\b",
    re.I,
)


def other_service(search: RecordSearch, named: Collection[str], texts: Sequence[Any]) -> str:
    """Why messages are not by the service a claim names, "by SMS", when their source says which
    one each went by, "SMS (imessage)": the first name is the store's, for all of the phone's own
    messages. Each service named must be one of theirs, and each of theirs one of those named."""
    said = {n.casefold() for n in named} & _SERVICES
    held = {search.kind_of(r) for r in texts} & _SERVICES
    if not said or len(held) == 0 or said & held:
        return ""
    kind, other = ", ".join(sorted(held)), ", ".join(sorted(said))
    return f"the source says {kind} of what it cites, not {other}"


def service_unsaid(search: RecordSearch, words: str, texts: Sequence[Any]) -> str:
    """Why messages do not differ from the service a claim names: their source says none, or says
    SMS, which an iPhone also writes of an MMS."""
    said = {m.casefold() for m in re.findall(r"\b(?:SMS|MMS|RCS|iMessage)\b", words, re.I)}
    if not said or not texts:
        return ""
    held = {search.service_of(r) for r in texts}
    if (
        "" in held
        and said != {"sms"}
        or "mms" in said
        and "sms" in held
        or "sms" in said
        and "mms" in held
    ):
        return (
            f"the source of {texts[0].id} does not say for sure which service it went by, so it"
            f" cannot differ from {' or '.join(sorted(said))!r}: open"
        )
    return ""


_SERVICES = frozenset("sms mms imessage rcs".split())


def stop_outside(claim: str) -> str:
    """The claim with the stop of a sentence that ends in a quote after its closing mark, every
    other character in its place: 'it read "on my way." The first ...' is two sentences."""
    return re.sub(r"(?<=\w)([.!?])([\"”])(?=\s+(?:The|It|He|She|They|That|This)\b)", r"\2\1", claim)


# ---------------------------------------------------------------- ends that need no search

_DAY_NAME = r"(?:mon|tues|wednes|thurs|fri|satur|sun)day"
_THE_ITEM = re.compile(rf" {_ITEM}", re.I)
_ON_DAY = re.compile(rf"\bon (?:{_DAY_NAME},? )?$", re.I)
# "... on May 4 left at 9:10": the day is over and what is said of the item begins
_SAID_OF_IT = re.compile(
    r"\W{0,2} ?(?:was|is|came|left|read|went|ran|said|stood|arrived|lasted|reads|says) ", re.I
)
_AN_ACT = re.compile(
    r"\b(?:that|which|who|whom|when|where|and|was|were|is|came|left|read|went|ran|said|stood|sent"
    r"|made|got|had|wrote|rang|\w+ed)\b|[.;,\x00]",
    re.I,
)


def of_that_day(text: str, end: int, day: int, over: int) -> bool:
    """Whether a day belongs to the "first" or "last" item itself: "his last text to her on May 4
    left at 9:10" speaks of that day's texts; "first wrote on May 4" and "his last text to her was
    on May 4" speak of all there ever were."""
    item, on = _THE_ITEM.match(text, end), _ON_DAY.search(text, end, day)
    if not item or not on or item.end() > on.start():
        return False
    return not _AN_ACT.search(text[item.end() : on.start()]) and bool(_SAID_OF_IT.match(text, over))


def to_months_end(
    text: str, days: Iterable[tuple[re.Match[str], date]]
) -> Iterable[tuple[int, int, date, date]]:
    """ "From March 26 to the end of that month": the days that such words name."""
    for d, x in days:
        m = re.compile(r" (?:to|until|till|through) the end of (?:that|the) month\b", re.I).match(
            text, d.end()
        )
        if m and re.search(r"\bfrom (?:the )?$", text[: d.start()], re.I):
            yield (
                d.start(),
                m.end(),
                x,
                (x.replace(day=1) + timedelta(days=31)).replace(day=1) - timedelta(days=1),
            )


def _minute(reach: Reach, r: Any) -> int | None:
    """The minute of the day a record stands at, on its phone's own clock."""
    zone = reach.search.zone(r.device_id)
    at = r.ts.astimezone(zone) if r.ts and zone else r.ts
    return at.hour * 60 + at.minute if at else None


def another_until(p: Part, rows: Iterable[Any]) -> str:
    """Why a part's "until Monday" is not that of its message, which reads "til sunday", or ""."""
    texts = [r.text for r in rows if r.group]
    for m in re.finditer(rf"\b(?:until|till) ({_DAY_NAME})\b", ca._blank(p.words), re.I):
        days = [
            d[1] for x in texts for d in re.finditer(rf"\b(?:un)?till? ({_DAY_NAME})\b", x, re.I)
        ]
        if days and not re.search(rf"\b{m[1]}\b", " ".join(texts), re.I):
            return f"the message it cites says till {days[0]!r}, not {m[0]!r}"
    return ""


_ASKED_OR_TOLD = re.compile(
    r"\b(?:said|told|wrote|asked|stated|replied|answered|request(?:ed)?|saying|asking)\b", re.I
)
_NEW_ACT = re.compile(
    r"\b(?:and|but|then|after|before|while|when|called|rang|phoned|texted|messaged|exchanged"
    r"|contact|calls?|texts|messages|in touch)\b|;|,(?! (?:who|which|that)\b)",
    re.I,
)


def until_told(reach: Reach, sentence: str, word: str, rows: Sequence[Any], after: str) -> bool:
    """ "He said that he had the phone until Sunday": the day is the message's own, which reads
    "til sunday". Nothing is said of what the records hold up to it."""
    day = re.match(rf"\s+({_DAY_NAME})\b,?\s*(?=(.{{0,20}}))", after, re.I)
    if word.casefold() not in ("until", "till") or not day or not rows:
        return False
    before = sentence[: len(sentence) - len(after) - len(word)]
    told = list(_ASKED_OR_TOLD.finditer(before))
    if not told or _NEW_ACT.search(before[told[-1].end() :]):
        return False
    for r in rows:
        said = re.search(
            rf"(?:^|[.!?\n])([^.!?\n]*?)\b(?:un)?till? {day[1]}\b", r.text.replace("’", "'"), re.I
        )
        if not r.group or not said or re.search(r"\b(?:not|no|never|cant|wont|dont)\b|n't\b",
                                                said[1], re.I):  # fmt: skip
            return False
        named = ca._DAY.match(day[2])
        if named and not _is_next(reach, r, named, day[1]):
            return False
    return True


def _is_next(reach: Reach, r: Any, named: re.Match[str], weekday: str) -> bool:
    """Whether a date is the next such weekday after a message."""
    sent = reach._local_day(r)
    x = sent and reach._day(named, named[0] + f", {sent.year}", {sent.year})
    return (
        bool(x) and 0 < (x - sent).days <= 7 and x.strftime("%A").casefold() == weekday.casefold()
    )


_HOUR = (
    r"\s+(?:at )?(?:about |around |approximately |just after |shortly after )?"
    r"\d{1,2}(?::\d\d| ?[ap]m)"
)


def ends_of_counted(reach: Reach, p: Part, t: Any, m: re.Match[str], rows: Sequence[Any]) -> bool:
    """ "Beginning at 9:20, the two exchanged texts until 9:41. They sent seven messages": the ends
    of the very messages that the claim counts, when no other stands near them."""
    a, b = t.sentence(m.start())
    ends = {"begin": "first", "start": "first", "until": "last", "till": "last"}
    kind = next((k for w, k in ends.items() if m[0].casefold().startswith(w)), "")
    if (
        not kind
        or not re.compile(_HOUR, re.I).match(t.all, m.end())
        or not re.search(r"\bexchang\w+ (?:\w+ )?(?:messages|texts|imessages)\b", t.all[a:b], re.I)
        or not rows
        or not all(r.group for r in rows)
        or b >= len(t.all)
    ):
        return False
    hour = re.compile(_HOUR, re.I).match(t.all, m.end())
    asked = clocks_of(hour[0] + t.all[hour.end() :][:3]) if hour else set()
    local = [x for r in rows if (x := _minute(reach, r)) is not None]
    if not any(min(abs(x - y), 1440 - abs(x - y)) <= 2 for x in local for y in asked):
        return False
    for _, sets in reach._sets(p, t, t.sentence(b)[1]):
        for held in sets:
            timed = [r for r in held if r.ts and r.group]
            if len(timed) < 2 or not {r.id for r in rows} <= {r.id for r in timed}:
                continue
            if not reach._at_end(timed, list(rows), kind) or {r.group for r in timed} != {
                rows[0].group
            }:
                continue
            lo, hi = min(r.ts for r in timed), max(r.ts for r in timed)
            near = reach.search.over(lo - timedelta(hours=1), hi + timedelta(hours=1))
            ids = {r.id for r in timed}
            if not any(r.group == rows[0].group and r.id not in ids for r in near):
                return True
    return False


# ---------------------------------------------------------------- the record that is meant


def by_quote(check: AnswerCheck, claim: str, p: Part, quote: str, marked: Collection[str]) -> bool:
    """Whether a part that differs speaks of another record than the message with a quote."""
    if p.records and all(c.id.startswith("contact:") for c in p.records):
        return bool(_A_NUMBER.search(ca._blank(p.words)))
    rows = [r for c in p.records if (r := check.search.row(c.id))]
    those = [r for i in marked if (r := check.search.row(i))]
    if not rows or not those:
        return False
    if all(not r.group for r in rows):
        # "the last contact" is broken by a later call too, "the last message" is not
        contact = _A_CONTACT.search(ca._blank(p.words))
        return (
            _next_to(check, p, rows, those)
            or bool(contact)
            and any(_breaks_rank(p, rows, m) for m in those)
        )
    if any(_breaks_rank(p, rows, m) for m in those):
        return True
    # "On Line ADA wrote of the boat. Minutes earlier she had said 'the van is gone now'"
    at, mine = claim.find(quote), check._span(claim, p)
    a, b = _sentence(claim, at)
    acts = [v for v in check.who.reading(claim).verbs if v.kind in ("tell", "write", "send")]
    return (
        not a <= mine[0] < b
        and bool(_MOVED.search(claim[a:at]))
        and all(any(x <= v.start < y for v in acts) for x, y in ((a, b), _sentence(claim, mine[0])))
    )


def by_clock(check: AnswerCheck, claim: str, p: Part, clock: int, marked: Any) -> bool:
    """Whether a part that differs speaks of another record than the one at the claim's only
    clock time: that time stands in a later sentence that tells of an act of its own, or the
    records cited break a "last", a "first" or a "no other"."""
    rows = [r for c in p.records if (r := check.search.row(c.id))]
    if _breaks_rank(p, rows, marked) or _told_after(check, claim, p, clock, marked, rows):
        return True
    a, b = _sentence(claim, clock)
    reading = check.who.reading(claim)
    return (
        check._span(claim, p)[1] <= a
        and not _SAME_ONE.match(reading.text, a)
        and any(
            a <= v.start < b and v.kind in ("tell", "write", "send", "call") and not v.passive
            for v in reading.verbs
        )
    )


_GOES_ON = re.compile(
    r"\b(?:repl(?:y|ied|ying)|respon\w+|answer\w*|later|afterwards?|thereafter|then|followed"
    r"|(?:wrote|texted|messaged|called|rang|phoned|got) (?:\w+ )?back|after which)\b",
    re.I,
)


def _told_after(
    check: AnswerCheck, claim: str, p: Part, clock: int, marked: Any, rows: Sequence[Any]
) -> bool:
    """Whether a part comes to a later record that the claim tells of after the one at its clock
    time: "at 11:00 she asked for the truck, to which he replied that he had sold it"."""
    a, b = check._span(claim, p)
    if a < clock or not (moved := _GOES_ON.search(ca._blank(claim), clock, b)):
        return False
    told = {
        c.id for q in check.parts if q.finding == "shown" and q.words != p.words for c in q.records
    }
    return all(
        r.ts and marked.ts and r.ts > marked.ts and (moved.start() >= a or r.id in told)
        for r in rows
    )


def own_rows(p: Part, same: list[Any], rows: list[Any]) -> list[Any]:
    """The records that a part means which names another one itself than the marked ones: the
    calls, when it speaks of a call and the quote marks a message; those that are not the marked
    call, when it speaks of the second. Empty when the marked ones are those meant."""
    said, calls = ca._blank(p.words), [r for r in rows if not r.group]
    quotes = ca._QUOTED.search(p.words)
    if same and calls and not quotes and all(r.group for r in same) and _A_CALL.search(said):
        return calls
    if not ca._CLOCK.search(said) and _ANOTHER.search(said):
        return [r for r in rows if all(r.id != s.id for s in same)] if same else []
    return []


_LINKED = re.compile(r"\b(?:pictures?|photos?|images?)(?= links?\b)", re.I)
_TO_A_PICTURE = re.compile(r"https?://\S+\.(?:jpe?g|png|gif|webp|heic)\b", re.I)
_MEANS = re.compile(r"\W*(?:\w+ )?(?:meant|stood for|referred to|was used for)\b(.*)", re.I | re.S)


def link_named(said: str, rows: Iterable[Any]) -> str:
    """A part without the "picture" of a "picture link", where a cited text holds the address of a
    picture: a link was sent, and no file."""
    if not any(r.group and _TO_A_PICTURE.search(r.text) for r in rows):
        return said
    return _LINKED.sub(lambda m: " " * len(m[0]), said)


def says_meaning(p: Part, rows: Iterable[Any]) -> bool:
    """Whether some word of what a quoted term is said to have meant stands in the messages."""
    means = next(
        (x for q in ca._QUOTED.finditer(p.words) if (x := _MEANS.match(p.words, q.end()))), None
    )
    held = {w[:4] for r in rows for w in ca._words(r.text).split() if len(w) > 2}
    return not means or bool(
        held & {w[:4] for w in ca._words(means[1]).split() if len(w) > 2 and w not in _SMALL}
    )


_SMALL = frozenset("the and for his her its their some any that this from with was were".split())


def term_meant(check: AnswerCheck, p: Part, term: str, beside: Iterable[str]) -> bool:
    """Whether a quoted term stands in the message of the same chat that another part cites, where
    this part says what it meant and its own messages say that: '"the sticks" meant pipe'."""
    at = p.words.find(term)
    means = _MEANS.match(p.words, at + len(term)) if at >= 0 else None
    mine = [r for c in p.records if (r := check.search.row(c.id)) and r.group]
    if not means or not mine or len({r.direction for r in mine}) < 2:
        return False
    if not says_meaning(p, mine):
        return False
    word = re.sub(r"^\W*the (?=.)", "", term, flags=re.I)
    return any(
        r.group == mine[0].group and claim_marks.holds(r.text, word)
        for i in beside
        if (r := check.search.row(i)) and r.group
    )


def days_of_denial(check: AnswerCheck, claim: str, p: Part) -> bool:
    """Whether a part is only the days of a "no contact" that another part of its sentence states
    and that the very records it cites break: with it the days differ, not by themselves."""
    a, b = _sentence(claim, check._span(claim, p)[0])
    mine = {c.id for c in p.records}
    return any(
        q.finding == "differs"
        and q.words != p.words
        and a <= check._span(claim, q)[0] < b
        and re.search(r"\b(?:no|never|none|neither|nobody|not)\b", ca._blank(q.words), re.I)
        and mine
        and mine <= {c.id for c in q.records}
        for q in check.parts
    )


def not_between(check: AnswerCheck, claim: str, p: Part) -> str:
    """Why nothing it cites stands between the two messages that the claim quoted before, or ""."""
    if not (m := _THOSE_TWO.search(ca._blank(p.words))):
        return ""
    quotes = ca._QUOTED.findall(claim[: check._span(claim, p)[0]])
    rows = [r for c in p.records if (r := check.search.row(c.id)) and r.ts]
    two = [r for r in rows if r.group and any(
        ca._words(q) in ca._words(r.text) and not claim_marks.only_cut(r.text, q) for q in quotes
    )]  # fmt: skip
    rest = [r.ts for r in rows if r not in two]
    if len(two) != 2 or not rest or any(two[0].ts <= t <= two[1].ts for t in rest):
        return ""
    return f"no other record it cites stands {m[0]}"


def _next_to(check: AnswerCheck, p: Part, rows: list[Any], those: list[Any]) -> bool:
    """A call's length or its kind is judged by the call that stands next to the quoted message,
    between the same two sides."""
    said = ca._blank(p.words)
    if not _A_CALL.search(said) and not any(
        x.use == "length" for x in claim_times.amounts(ca._flat(p.words))
    ):
        return False
    for m in (m for m in those if m.ts):
        near = [
            (abs((o.ts - m.ts).total_seconds()), o)
            for r in rows
            for o in (r, *check.search.between_same(r))
            if o.ts and not o.group and o.device_id == m.device_id
        ]
        if not near or not _far(check, m) & _far(check, rows[0]):
            continue
        first = min(near, key=lambda x: x[0])
        if first[0] <= 3600 and all(check.search.same_event(first[1], r) or r.id == first[1].id
                                    for r in rows):  # fmt: skip
            return True
    return False


def _far(check: AnswerCheck, r: Any) -> set[str]:
    """Who stands on the other side of a record: the account, and whom an expert tied it to."""
    others = [a for a in (r.sides[0], *r.sides[1]) if a and not check.search.is_own(a, r.device_id)]
    return {x for a in others for x in (a, *check.search.names_of(a))}


def _breaks_rank(p: Part, rows: list[Any], marked: Any) -> bool:
    """Whether the records cited stand after the marked one, for a "last", or before it, for a
    "first", or are others, for a "no other": a part that gives no time, length or quote itself."""
    said = ca._blank(p.words)
    if (
        not rows
        or not marked.ts
        or ca._QUOTED.search(p.words)
        or ca._CLOCK.search(said)
        or ca._LENGTH.search(said)
    ):
        return False
    others = [r for r in rows if r.ts and r.id != marked.id]
    if _LAST.search(said):
        return any(r.ts > marked.ts for r in others)
    if _FIRST.search(said):
        return any(r.ts < marked.ts for r in others)
    return bool(_NONE.search(said)) and bool(others)
