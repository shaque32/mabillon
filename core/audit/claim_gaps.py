"""Time without contact: "were next in contact on March 19", "ten days passed before he heard from
her", "a gap of ten days".

Two cited records show each of its ends and nothing of what lies between. That is for code to look
at: every message and call between the same two, in every app the files hold, from the one record to
the other. The claim's words stand only when nothing is there, the files are full extractions over
those days, and the two records are as far apart as it says.
"""

from __future__ import annotations

import re
from collections.abc import Collection, Iterable, Sequence
from datetime import date
from typing import TYPE_CHECKING, Any

from core.audit import claim_answer as ca

if TYPE_CHECKING:
    from core.audit.claim_answer import AnswerCheck

_N = (
    r"(?:(?:about|around|approximately|roughly|nearly|almost|some|over|more than|at least|just|the"
    r"|a full) )*(?P<n{0}>\d+|an?|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve"
    r"|thirteen|fourteen|fifteen|sixteen|seventeen|eighteen|nineteen|twenty|thirty|several|a few"
    r"|many)(?: (?:full|whole|more|long|entire))? (?P<unit{0}>hour|day|week|month)s?"
)
GAP = re.compile(
    r"\b(?:not )?next in (?:contact|touch)\b(?:(?: again)? (?:until|till)\b)?"
    r"|\bnext (?:(?:contact|communicat|call|text|messag|exchang|reach|phon)\w*"
    r"|heard|spoke|wrote|conversation|exchange)\b"
    r"|\b(?:gap|silence|break|lull|pause|hiatus|interval|stretch) (?:of|lasting) "
    + _N.format(0)
    + r"|\b"
    + _N.format(1)
    + r" (?:passed|went by|elapsed|(?:of|in) silence|without (?:any )?(?:contact|word"
    r"|communicat\w+|a (?:call|text|message|word)|call\w*|text\w*|messag\w*|hearing|speaking"
    r"|writing))\b|\b(?:went|waited) " + _N.format(2) + r"(?: (?:without|between|before))?\b"
    r"|\btook (?:[\w.'’-]+ ){1,3}?" + _N.format(3) + r" (?:to|before)\b",
    re.I,
)
_NO_WORD = re.compile(r"\b(?:contact|communicat\w+|silence|silent|without|no|nothing)\b", re.I)
_HOURS = {"hour": 1, "day": 24, "week": 168, "month": 730}


class Gaps:
    """The records on both sides of a time without contact, and what the files hold between."""

    def __init__(self, check: AnswerCheck) -> None:
        self.check, self.search = check, check.search

    def problem(
        self,
        m: re.Match[str],
        kinds: Collection[str],
        days: Sequence[date],
        told: Iterable[Any],
        rows: Iterable[Any],
    ) -> str:
        """Why the records a part cites, and those `told` of before it, do not carry its words, or
        "". `days` are the days its words name, `kinds` what they speak of when that is calls
        alone or messages alone ("the next call")."""

        def meant(r: Any) -> bool:
            return len(kinds) != 1 or bool(r.group) == ("messages" in kinds)

        mine = {r.id for r in rows}
        every = sorted(
            {r.id: r for r in (*told, *rows) if r and r.ts and meant(r)}.values(),
            key=lambda r: (r.ts, r.id),
        )
        far = 0.0
        ends: tuple[Any, Any] | None = None
        for x, y in zip(every, every[1:], strict=False):
            apart = (y.ts - x.ts).total_seconds() / 3600
            if y.id not in mine or not self._between(y, x) or days and self._day(y) not in days:
                continue
            if m["n3"] and self.search.who(x)[0] & self.search.who(y)[0]:
                continue  # "it took her ten days to write back": the first was not her own
            if apart > far and self._as_long(m, apart, x, y):
                far, ends = apart, (x, y)
        if ends is None:
            return (
                "no two records it cites stand on both sides of that time, as far apart as it"
                " says: cite the last one before it and the first one after it"
            )
        x, y = ends
        # "his next call to her": told of the two it cites; "next in contact" of all there was
        # and "a gap of four hours" of two that it tells of one by one, unless nothing came between
        near = re.match(r"next (?!in\b)", m[0], re.I) or (
            re.match(r"(?:gap|interval) ", m[0], re.I) and {x.id, y.id} <= {r.id for r in told if r}
            and not _NO_WORD.search(m.string)
        )  # fmt: skip
        for r in self.search.over(x.ts, y.ts):
            if meant(r) and x.ts < r.ts < y.ts and self._between(y, r):
                return f"these files hold one between {x.id} and {y.id}: {r.id}"
        for did in () if near else {x.device_id, y.device_id}:
            span = {
                "after": str(x.ts.date()), "before": str(y.ts.date()), "phone": did or ""
            }  # fmt: skip
            for kind in sorted(kinds) or ("calls", "messages"):
                lost = [g for g in self.search.gaps(kind, span) if not g.startswith("no app was")]
                if lost:
                    return f"these files may not hold all that lies between: {lost[0]}"
        return ""

    def _between(self, one: Any, other: Any) -> bool:
        """Whether a record is between the same two as another; one that does not say who both are
        may be."""
        a, b = self.search.who(one)
        s, g = self.search.who(other)
        if not s or not g:
            return bool((s | g) & (a | b)) or not (s | g)
        return bool(s & a and g & b or s & b and g & a)

    def _day(self, r: Any) -> date | None:
        zone = self.search.zone(r.device_id)
        return r.ts.astimezone(zone).date() if zone else None

    def _as_long(self, m: re.Match[str], hours: float, x: Any, y: Any) -> bool:
        """Whether two records are as far apart as the words say."""
        said = m.groupdict()
        k = next((k for k in "0123" if said.get(f"n{k}")), None)
        if k is None:
            return True
        n, unit = said[f"n{k}"].casefold(), said[f"unit{k}"].casefold()
        if n in ("several", "a few", "many"):
            return hours >= 2 * _HOURS[unit]
        want = 1 if n in ("a", "an", "one") else ca._number(n)
        a, b = self._day(x), self._day(y)
        if unit == "day" and a and b and (b - a).days in (want, want + 1):
            return True  # ten days between the 6th and the 16th, or the 17th
        return abs(hours - want * _HOURS[unit]) <= _HOURS[unit] / 2
