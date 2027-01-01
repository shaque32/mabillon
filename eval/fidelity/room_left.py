"""Whether a check that is held open by the claim's own rough words says so rightly: a record at
most half an hour from a time the claim calls "about", or a call a few seconds short of a round
length.

Part of the citation tracer (check_statements.py uses it); imports nothing from core/ or ui/ on
purpose. How near each may be is a rule of the product's, stated here on the tracer's own terms.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

ABOUT = timedelta(minutes=30)
ROUND = (30, 60, 1800, 3600)  # half a minute, a minute, half an hour, an hour
_CLOCK = r"\d{1,2}(?::\d\d)?(?:\s*[ap]\.?\s?m\b)?|noon|midnight"
_HEDGE = r"\b(?:about|approximately|approx\.?|around|roughly|circa)\s+(?:at\s+)?"
_ROUGH = re.compile(rf"{_HEDGE}(?:{_CLOCK})(?:\s*and\s*(?:{_CLOCK}))?", re.I)
SHORT = re.compile(
    r"The claim gives a round length, (?P<low>\d+) s or more, and (?P<calls>call:.+?|\S+ \(\d+ s\)"
    r"(?:, \S+ \(\d+ s\))*) (?P<be>is|are) no more than (?P<slack>\d+) s short of it, so it does"
    r" not contradict the claim"
)


def rough(words: str) -> bool:
    """Whether words of a claim call a time of day approximate."""
    return _ROUGH.search(words) is not None


def about(words: str, at: datetime, tz: str) -> bool:
    """Whether a record's time is at most half an hour from a time these words call approximate,
    on the clock of the claim's zone; an hour with no a.m. or p.m. is either."""
    local = at.astimezone(ZoneInfo(tz))
    minute = local.hour * 60 + local.minute + local.second / 60
    for m in _ROUGH.finditer(words):
        for x in re.finditer(_CLOCK, m[0], re.I):
            said = x[0].lower()
            if said in ("noon", "midnight"):
                then, turn = 720 * (said == "noon"), 1440
            else:
                h, mm = (int(k or 0) for k in re.match(r"(\d+)(?::(\d\d))?", said).groups())  # type: ignore[union-attr]
                half = re.search(r"[ap]", said)
                then, turn = h * 60 + mm, 720 if h <= 12 else 1440
                if half:
                    then, turn = h % 12 * 60 + mm + 720 * (half[0] == "p"), 1440
            off = (minute - then) % turn
            # a time to the minute holds that whole minute
            if min(off, turn - off) < ABOUT / timedelta(minutes=1) + 1:
                return True
    return False


def short(m: re.Match[str], params: dict, length: Callable[[str], object]) -> list[str]:
    """What is wrong with the calls said to fall just short of a round length."""
    low, high = params.get("duration_s") or (0, 0)
    bad = [] if int(m["low"]) == low else [f"the claim's length is from {low} s"]
    if high - low + 1 not in ROUND or low % (high - low + 1):
        bad.append(f"{low} to {high} s is no round length")
    if int(m["slack"]) != max(5, round(low * 0.05)):
        bad.append(f"a twentieth of {low} s, at least 5 s, is not {m['slack']} s")
    calls = re.findall(r"(\S.*?) \((\d+) s\)(?:, |$)", m["calls"])
    if (len(calls) > 1) != (m["be"] == "are"):
        bad.append(f"says {m['be']} of {len(calls)}")
    for i, s in calls:
        if length(i) != int(s):
            bad.append(f"{i} is stored as {length(i)} s")
        elif not 0 < low - int(s) <= int(m["slack"]):
            bad.append(f"{i} is {low - int(s)} s short")
    return bad
