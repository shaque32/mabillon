"""Whether a detail of a call is that of the call the claim gives the time of, and whether one that
an answer says differs is what the cited records hold after all.

"He called at 1:00 p.m., and that call ran 65 seconds" speaks of one call. Two cited ones, of which
the one stands at that minute and the other ran that long, do not show it.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from datetime import date
from typing import TYPE_CHECKING, Any
from zoneinfo import ZoneInfo

from core.audit import claim_answer as ca
from core.audit import claim_times

if TYPE_CHECKING:
    from core.audit.claim_answer import AnswerCheck, Part

_WEEKDAYS = "monday tuesday wednesday thursday friday saturday sunday".split()
_ONLY_A_WEEKDAY = re.compile(
    rf"\W*(?:(?:and|also|that|same|on|a|the) )*(?P<d>{'|'.join(_WEEKDAYS)})\W*", re.I
)
_SAME_NUMBER = re.compile(  # "+1 (646) 555-0104" and "6465550104" are one
    r"\W*(?:(?:and|also|again|from|to|with|by) )*(?:the|that|this) (?:very |exact )?same"
    r" (?:(?:tele)?phone )?number\W*",
    re.I,
)
# all that may stand between a call's time and its length, or the other way, when both are its own
_ITS_OWN = re.compile(
    r"\W*(?:(?:and|that|the|this|which|it|its|he|she|they|him|her|them|call|called|phoned|ran|run"
    r"|lasted|lasting|last|lasts|was|were|is|on|in|of|for|at|a|an|to|from|by|long|length|duration"
    r"|time|day|date|same|connected|with|about|approximately|around|roughly|some|just|over|under"
    r"|more|less|than|nearly|almost|exactly|only|placed|made|received|began|beginning|started"
    r"|starting|edt|est|cdt|cst|mdt|mst|pdt|pst|utc|eastern|central|mountain|pacific"
    r"|(?:mon|tues|wednes|thurs|fri|satur|sun)day)\b\W*)*",
    re.I,
)
_ANOTHER = re.compile(r"\band an?\b|[.;]\s")  # "at 1:00 p.m. and a 65-second call"
_TOLD_NEXT = re.compile(  # the item with this length has a verb of its own
    r"[ -]*(?:[\w-]+ ){0,2}?(?:calls?|voicemails?) (?:was|were|came|went|followed|arrived)\b", re.I
)
_CALL_AT = re.compile(
    r"[ -]*(?:(?:phone|telephone|voice|video|incoming|outgoing) )?call(?: (?:to|from|with))?\s+"
    r"(?:on\s+)?(?:at|about|around|approximately)?(?: (?:about|around|approximately))?\s+",
    re.I,
)


def of_two_calls(check: AnswerCheck, claim: str, p: Part) -> str:
    """Why a call's length is not that of the call that began when the claim says, or "". Its time
    may stand in the part before."""
    lo, hi = check._span(claim, p)  # noqa: SLF001
    if p.finding != "shown" or lo < 0:
        return ""
    long = [
        x for x in claim_times.amounts(ca._flat(claim))  # noqa: SLF001
        if lo <= x.at < hi and x.use == "length" and not x.none and not x.longest
        and not claim_times.in_turn(ca._flat(claim), x)  # noqa: SLF001
    ]  # fmt: skip
    if not long:
        return ""
    blank = ca._undated(ca._blank(claim))  # noqa: SLF001
    bare = check.search.without_names(blank)
    clocks = list(ca._CLOCK.finditer(blank))  # noqa: SLF001
    every = claim_times.amounts(ca._flat(claim))  # noqa: SLF001
    for x in long:
        if any(y.apart and 0 < y.at - x.end < 20 for y in every):
            continue  # "and for 105 seconds some four minutes later": of another call
        m = next((m for m in reversed(clocks) if m.end() <= x.at), None)
        own = bare[m.end() : x.at] if m else ""
        if (
            m
            and re.search(r"\band\b", own)
            and any(
                y.use == "length"
                and y.end <= m.start()
                and not any(y.end <= c.start() < m.start() for c in clocks)
                and not re.search(r"[.;]\s", bare[y.end : m.start()])
                for y in every
            )
        ):
            continue  # "for 100 seconds at 9:25 and for 105": that hour has its length
        if _TOLD_NEXT.match(bare, x.end):
            continue  # "after a call at 9:25, a ten-second voicemail was logged"
        if not _ITS_OWN.fullmatch(own) or _ANOTHER.search(own) or not m:
            m = next((m for m in clocks if m.start() >= x.end), None)
            if not m or not _CALL_AT.fullmatch(bare[x.end : m.start()]):
                continue
        at = [] if claim_times.bound(blank[: m.start()]) else _calls_at(check, claim, m)
        held = [r.duration_s for r in at if r.duration_s is not None]
        if held and not any(claim_times.fits_length(x, [h]) for h in held):
            return (
                f"{at[0].id} is the call at {m[0]!r} and ran {held[0]} seconds, not {x.said}:"
                " the time and the length of one call are those of one record"
            )
    return ""


def _calls_at(check: AnswerCheck, claim: str, m: re.Match[str]) -> list[Any]:
    """The calls that the part with a time of day cites and that began in that very minute."""
    part = next(
        (q for q in check.parts
         if (s := check._span(claim, q))[0] <= m.start() < s[1]), None
    )  # fmt: skip
    if not part or part.finding not in ("shown", "confirm"):
        return []
    zone = part.confirm.zone if part.confirm else None
    rows = [r for c in part.records if (r := check.search.row(c.id)) and not r.group and r.ts]
    return [r for r in rows if _starts(check, r, ca._minutes(m), zone)]  # noqa: SLF001


def _starts(check: AnswerCheck, r: Any, minutes: set[int], asked: str | None) -> bool:
    """Whether a call began in one of these minutes of the day, by its phone's zone or the one that
    an examiner is asked to confirm."""
    zone = check.search.zone(r.device_id) or (ZoneInfo(asked) if asked else None)
    t = r.ts.astimezone(zone) if zone else None
    return bool(t) and t.hour * 60 + t.minute in minutes


def stops(claim: str) -> str:
    """The claim with its quotes blanked, but not the stop of a sentence that ends in one."""
    out = re.sub(r"(?<=\w)([.!?])([\"”])(?=\s+[A-Z])", r"\2\1", claim)
    return ca._blank(out)  # noqa: SLF001


def in_turn(plain: str, clock: re.Match[str], dates: Sequence[tuple[int, int, date]]) -> list[date]:
    """The day that goes with a time of day in "on April 20 and April 21, at 1:45 p.m. and 1:50
    p.m., respectively", or none."""
    ends = [0, *(m.end() for m in claim_times.SENTENCE.finditer(plain)), len(plain)]
    lo = max(e for e in ends if e <= clock.start())
    hi = min(e for e in ends if e > clock.start())
    if not re.search(r"\brespectively\b", plain[clock.end() : hi], re.I):
        return []
    clocks = [m.start() for m in ca._CLOCK.finditer(ca._undated(plain), lo, hi)]  # noqa: SLF001
    days = [d for a, _, d in sorted(dates) if lo <= a < hi]
    if len(clocks) != len(days) or clock.start() not in clocks:
        return []
    return [days[clocks.index(clock.start())]]


_DEED = re.compile(  # "and the user bought more airtime": what no message is
    r"\W*(?:and|then|whereupon) (?:then |later )?(?:the (?:user|owner|recipient|holder)|he|she)"
    r" (?:then |later |promptly )?(?:bought|purchased|paid|went|drove|met|picked|ate|took|sold)\b",
    re.I,
)


def does_not_differ(check: AnswerCheck, claim: str, p: Part, rows: Sequence[Any]) -> str:
    """Why a weekday or a sum does not differ: the cited records stand on such a day, or add up to
    what the claim says."""
    if m := _ONLY_A_WEEKDAY.fullmatch(p.words):
        want = _WEEKDAYS.index(m["d"].casefold())
        days = {t.weekday() for t, _ in check._moments([r.id for r in rows], None, claim)}  # noqa: SLF001
        if days == {want}:
            return f"every record it cites stands on a {m['d']}: that does not differ"
    if _DEED.match(p.words) and rows and all(
        r.group and r.direction == "incoming" and re.search(r"(?:^|:)\d{3,6}$", r.sides[0] or "")
        for r in rows
    ):  # fmt: skip
        return "what a service wrote before does not say that its reader did not do this: open"
    if _SAME_NUMBER.fullmatch(p.words) and len(rows) > 1:
        far = [
            {d[-10:] for a in o.of("either") if not a.own for d in a.digits if len(d) > 6}
            for o in check.who.on(rows)
        ]
        if set.intersection(*far):
            return "the records it cites hold one and the same number: that does not differ"
    flat, at = ca._flat(p.words), max(0, claim.find(p.words))  # noqa: SLF001
    sums = [x for x in claim_times.amounts(flat) if claim_times.is_sum(flat, x)]
    if not sums or any(r.group for r in rows) or check.calls.not_held(flat, rows):
        return ""
    found = [r for s in p.searches if s.search == "calls"
             for i in check.search.run(s.search, s.filters).ids
             if (r := check.search.row(i))]  # fmt: skip
    for x in sums:
        held = check._sums(claim, p, at + x.at, list(rows), found)  # noqa: SLF001
        if not any(claim_times.fits_sum(x, h) for h in held if h):
            return ""
    shown = p.model_copy(update={"finding": "shown"})
    if check._details(claim, shown, {r.id for r in rows}):  # noqa: SLF001
        return ""
    return "the calls it rests on add up to what the claim says: that does not differ"
