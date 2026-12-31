"""The time zones a government document writes, read again from its words: beside a clock time, or
once for all its times ("All times in this affidavit are in Eastern Time (ET)").

Part of the citation tracer (doc_times.py uses it); imports nothing from core/ or ui/. Only a few
plain sentences are read. Another sentence that names a zone for "times" is not read, and a form
the page reads and this does not comes out as a difference, which fails the run.
"""

from __future__ import annotations

import re
from collections.abc import Iterable

_FIXED = {
    "UTC": "UTC", "GMT": "UTC", "EST": "Etc/GMT+5", "EDT": "Etc/GMT+4", "CST": "Etc/GMT+6",
    "CDT": "Etc/GMT+5", "MST": "Etc/GMT+7", "MDT": "Etc/GMT+6", "PST": "Etc/GMT+8",
    "PDT": "Etc/GMT+7", "AKST": "Etc/GMT+9", "AKDT": "Etc/GMT+8", "HST": "Pacific/Honolulu",
    "COORDINATED UNIVERSAL": "UTC", "GREENWICH MEAN": "UTC",
}  # fmt: skip
_REGIONS = {
    "EASTERN": "America/New_York", "CENTRAL": "America/Chicago", "MOUNTAIN": "America/Denver",
    "PACIFIC": "America/Los_Angeles",
}  # fmt: skip
_CITIES = {
    "NEW YORK": "America/New_York", "CHICAGO": "America/Chicago", "DENVER": "America/Denver",
    "LOS ANGELES": "America/Los_Angeles", "PHOENIX": "America/Phoenix",
    "DETROIT": "America/Detroit", "ANCHORAGE": "America/Anchorage", "HONOLULU": "Pacific/Honolulu",
}  # fmt: skip
_ZONES = {
    **_FIXED,
    **_REGIONS,
    **{f"{x[0]}T": z for x, z in _REGIONS.items()},
    # the clock these words name, in summer and winter alike
    **{f"{x} STANDARD": _FIXED[f"{x[0]}ST"] for x in _REGIONS},
    **{f"{x} DAYLIGHT": _FIXED[f"{x[0]}DT"] for x in _REGIONS},
    **_CITIES,
}
_R = "(?:Eastern|Central|Mountain|Pacific)"
_CITY = "|".join(c.title().replace(" ", r"\s+") for c in _CITIES)
# a zone beside a clock time; a city's only with "time" after it ("9:07 p.m. Chicago time")
ZONE = (
    r"(?:UTC|GMT|AK[SD]T|HST|[ECMP][SD]T|[ECMP]T|(?:Eastern|Central|Mountain|Pacific)"
    rf"(?:\s+(?:Standard|Daylight))?|(?-i:{_CITY})(?=\s+time\b))"
)
# after a clock time and the zone read there, if any: a zone in a form that is not read
ODD = re.compile(
    r"\s*[(\[]?\s*(?:[-+\u2212]\s*\d|(?:UTC|GMT)\s*[-+\u2212]\s*\d|Zulu\b"
    rf"|U\.?S\.?\s+{_R}\b|(?!(?:Local|Phone|Device|The|This|That)\b)[A-Z][a-z]+"
    r"(?:\s+[A-Z][a-z]+)?\s+time\b)"
)
_NAME = rf"(?:(?:Coordinated\s+Universal|Greenwich\s+Mean)(?=\s+time\b)|{ZONE})\b(?:\s+time\b)?"
_TIMES = r"(?:dates?\s+and\s+times|times|time\s?stamps)"
_ALL = re.compile(
    r"[\s(]*(?:unless\s+[^,]+,\s+)?(?:(?:I|your\s+affiant)\s+(?:have\s+)?converted\s+)?"
    rf"(?:all|the)\s+{_TIMES}(?:\s+(?:stated|listed|given|referenced|set\s+forth))?"
    r"(?:\s+(?:in|throughout)\s+this\s+\w+|\s+herein)?(?:\s+(?:are|were))?"
    r"(?:\s+(?:given|stated|listed|shown|expressed|converted))?(?:\s+(?:in|to))?"
    rf"\s+(?P<a>{_NAME})(?:\s*\(\s*(?P<b>{_NAME})\s*\))?(?:,?\s+unless\s+[^,.]+)?[\s.)]*",
    re.I,
)
_SPEAKS = re.compile(
    rf"(?<!\bat all )(?<!\bseveral )(?<!\bmany )(?<!\bother )\b{_TIMES}\b"
    rf"|(?<!\bat )\ball other {_TIMES}\b|\btime (?:references|entries)\b"
    r"|\btime (?:listed|stated|given|shown) for (?:each|every)\b"
    r"|\b(?:calls|messages|texts|records)\b(?: \w+){0,4}? (?:listed|shown|given|recorded) in\b",
    re.I,
)
_NAMED = re.compile(
    r"\b(?:UTC|GMT|AK[SD]T|HST|[ECMP][SD]T)\b|\b(?:in|to|are)\s+[ECMP]T\b"
    rf"|\b{_R}(?:\s+(?:Standard|Daylight))?\s+[Tt]ime\b"
    # "Springfield time." or "Springfield time unless", never "the Face Time calls"
    r"|\b[A-Z][a-z]+(?:\s+[A-Z][a-z]+)?\s+[Tt]ime\b(?=\s*(?:$|[.,;)]|zone|unless|except|and|or))"
    r"|\b(?:America|Asia|Australia|Europe|Pacific|US)/[A-Z]\w+"
)
_CLOCK = re.compile(r"(?:[ap]\.?\s?m\.?|noon|midnight|\d:\d\d)\s*[(\[]?\s*$", re.I)


def odd_beside(text: str, zone_at: int, end: int) -> bool:
    """Whether the words after a clock time give it a zone in a form that is not read. The zone
    read there, if any, ends at `end`, where the clock time does without one."""
    if ODD.match(text, end):
        return True
    # "9:07 p.m. Central Park"
    lone = re.search(rf"{_R}$", text[zone_at:end])
    return lone is not None and re.match(r"\s+[A-Z][a-z]", text[end:]) is not None


def zone_called(words: str) -> str:
    """The zone these words name."""
    return _ZONES[re.sub(r"\s+TIME$", "", " ".join(words.upper().split()))]


def of_sentences(sentences: Iterable[str]) -> tuple[str | None, bool]:
    """The one zone these sentences give every time, and whether they give one that is not read:
    in other words, or two that differ. Quoted words are blank."""
    found: set[str] = set()
    for s in sentences:
        if m := _ALL.fullmatch(s):
            found |= {zone_called(x) for x in (m["a"], m["b"]) if x}
        elif _SPEAKS.search(s) and any(
            not _CLOCK.search(s[: z.start()]) for z in _NAMED.finditer(s)
        ):
            return None, True
    return (next(iter(found)), False) if len(found) == 1 else (None, bool(found))
