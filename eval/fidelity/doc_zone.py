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
# a zone named anywhere in a sentence
_SURE = re.compile(
    r"\b(?:UTC|GMT)(?:\s*[-+\u2212]\s*\d{1,2}(?::?\d\d)?)?|\b(?:AK[SD]T|HST|[ECMP][SD]T)\b"
    rf"|\b{_R}(?:\s+(?:Standard|Daylight))?\s+[Tt]ime\b"
    r"|\b(?:Coordinated Universal|Greenwich Mean) Time\b"
    r"|\b(?:America|Asia|Australia|Europe|Pacific|US)/[A-Z]\w+"
    r"|\b(?:Zulu|BST|IST|CET|CEST|EET|EEST|MSK|JST|KST|AEST|AEDT|NZST|NZDT|AST|ADT)\b"
)
_PAIR = re.compile(r"\b[ECMP]T\b")
_LONE = re.compile(rf"\b{_R}\b(?!\s+(?:Standard|Daylight|[Tt]ime))")
_PLACE = re.compile(r"\b(?:[A-Z][a-z]+\s+)?[A-Z][a-z]+\s+[Tt]ime\b")
# capitals before "time" that are no place: a sentence's first word, a column's name, an app
_NO_PLACE = set(
    """my our your his her its their from at in on for to by with of if as since until during while
    after before some one another much many long such clock local phone device the this that real
    first last same each every any all no what when start end sent received created modified read
    delivered call message event date meeting entry record total elapsed talk response arrival
    departure travel network connect server face screen prime show spare full part run air
    game""".split()
)
_SMALL = set(
    """zone unless except and or but so if than then not rather instead as because since which
    that when where while throughout herein here only always also too for in on at by to from with
    before after is was are were applies applied the a an this each every any all no i we it
    they""".split()
)
_LEADS = set(
    """in to into from as are is was were on using use used uses mean means follow follows
    assume always only all time times
    stamp stamps the zone""".split()
)
_TIME = re.compile(r"(?:times?|timestamps?|stamps?|timezones?|zones?|dates|hours?|clocks?)$")
_OFTEN = set(
    """many several multiple numerous few two three four five six seven eight nine ten some long
    short little much more enough spare spent real full part per an from in on of""".split()
)
_ONCE = set("first second third last next same one that half past".split())
_AT = set(
    "all the this which what any no a an certain different various other present relevant".split()
)
_GIVEN = set(
    """stated listed given referenced described shown reported used mentioned noted cited contained
    provided included expressed appearing presented herein""".split()
)
_WHOLE = re.compile(
    r"\b(?:throughout|herein|(?:in|of|for) this (?:affidavit|report|document|complaint|statement)"
    r"|this (?:affidavit|report|document|complaint|statement) uses?|I use"
    r"|unless (?:otherwise )?(?:noted|stated|indicated|specified|marked))\b",
    re.I,
)
_IN = set("in to into as on from use used uses using is are was were".split())
_PHONE = re.compile(
    r"\b(?:phone|device|handset|tablet|computer|laptop)"
    r" (?:is|was|were|are|used|uses|kept|keeps|stayed|remained|had)\b",
    re.I,
)
_RECORD = set(
    """event events call calls message messages text texts communication communications record
    records entry entries log logs acts conduct chat chats timeline chart table
    list""".split()
)
_PHONE_SET = re.compile(
    r"\s*(?:\w+ ){0,3}(?:phone|device|handset|tablet|computer|laptop)(?:'s|\u2019s)?"
    r"(?: clock| time(?: zone)?)? (?:is|was|were) (?:set to |in )?(?:the )?"
    r"@(?: time)?(?: zone)?[\s.]*",
    re.I,
)
_DAY = r"(?:\s*,?\s*(?:on )?[A-Z][a-z]+ \d{1,2}(?:, \d{4})?\s*,?)?"
_CLOCK = re.compile(rf"(?:[ap]\.?\s?m\.?|noon|midnight|\d:\d\d){_DAY}\s*,?\s*[(\[]?\s*$", re.I)


def _words(text: str) -> list[str]:
    return re.findall(r"[a-z]+|\d+|@|[^\w\s]", text.lower())


def _zones_away(s: str, lead: str = "") -> list[tuple[int, int, bool]]:
    """Where the sentence names a zone away from a clock time, and whether the words can be
    nothing else ("UTC", never "PT", "Eastern" alone or "Dallas time"). `lead` is the sentence
    before."""
    out = [(m.start(), m.end(), True) for m in _SURE.finditer(s)]

    def add(m: re.Match[str], at: int, ok: bool) -> None:
        if ok and not any(a < m.end() and at < b for a, b, _ in out):
            out.append((at, m.end(), False))

    for m in _PLACE.finditer(s):
        names = m[0].split()[:-1]
        at = m.start()
        if names[0].lower() in _NO_PLACE:  # "At Dubai time"
            at += len(m[0]) - len(m[0][len(names[0]) :].lstrip())
            names = names[1:]
        after = _words(s[m.end() :])[:1]
        ends = not after or not after[0].isalnum() or after[0] in _SMALL
        add(m, at, bool(names) and names[-1].lower() not in _NO_PLACE and ends)
    for m in [*_PAIR.finditer(s), *_LONE.finditer(s)]:
        before = [w for w in _words(s[: m.start()]) if w not in "([:,"]
        used = r" (?:is|was) (?:used|applied|meant)\b"
        opens = re.match(used, s[m.end() :]) or (
            not before and re.match(r" (?:is|was) (?:the|given)\b", s[m.end() :])
        )
        named = re.match(r"\s+(?:[A-Z][a-z]|district|part|side|region|coast)", s[m.end() :])
        led = bool(before) and before[-1] in _LEADS or bool(re.search(r"[(\[]\s*$", s[: m.start()]))
        add(m, m.start(), (led or bool(opens)) and not named)
    return sorted(z for z in out if not _CLOCK.search(lead + s[: z[0]]))


def _of_times(words: list[str]) -> bool:
    """Whether the sentence speaks of times: not of how often, how long or when."""
    for i, w in enumerate(words):
        if not _TIME.match(w):
            continue
        if (
            words[i + 1 : i + 2]
            and words[i + 1] in _GIVEN
            or words[i + 1 : i + 3] == ["in", "this"]
        ):
            return True
        before = words[:i]
        if w.startswith("zone") and before and before[-1] in {"@", "time"}:
            if before[-1] == "@" or before[-2:-1] == ["@"]:
                continue  # the zone's own word
        if before and (before[-1] in _OFTEN or before[-1].isdigit()):
            continue
        if (
            before
            and before[-1] in _ONCE
            and w in {"time", "hour"}
            and "zone" not in words[i + 1 : i + 2]
        ):
            continue
        if before[-2:-1] and before[-2] in {"by", "during", "until", "since", "around"}:
            if before[-1] in {"the", "this"}:
                continue
        while before and before[-1] in _AT:
            before = before[:-1]
        if not (before and before[-1] == "at"):
            return True
    return False


def gives_a_zone(s: str, lead: str = "") -> bool:
    """Whether a sentence that is not one of the plain ones gives the document's times a zone."""
    zones = _zones_away(s, lead)
    if not zones:
        return False
    rest, last = "", 0
    for a, b, _ in zones:
        rest, last = f"{rest}{s[last:a]}@", max(b, last)
    rest += s[last:]
    if _PHONE_SET.fullmatch(" ".join(rest.split())):
        return False
    if _of_times(_words(rest)) or _WHOLE.search(rest):
        return True
    plain = {w for w in _words(rest) if w.isalpha()}
    if plain and not plain - set("all shown listed given in as the".split()):
        return True  # "All UTC."
    records = bool(_RECORD & set(_words(rest)))
    for a, b, sure in zones:  # "They are in UTC."
        before = [w for w in _words(s[:a]) if w not in "(["]
        the = before[-1:] == ["the"]
        before = before[:-1] if the else before
        moved = before[-2:-1] and before[-2] in {"set", "moved", "switched", "changed"}
        if moved or _PHONE.search(s[:a]):
            continue
        if sure and records:
            return True
        if not before or before[-1] not in _IN:
            continue
        person = b - a == 2 and before[-1] in {"to", "from"}  # "messages to PT"
        person = person and not re.search(r"\b(?:convert|adjust)", s, re.I)
        if not sure and (person or not records):
            continue
        if records or not (the and re.match(r"\s+(?:time\s+)?zone\b", s[b:])):
            return True
    return False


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
    lead = ""
    for s in sentences:
        # "9:07 p.m. EDT." can be broken into two sentences after "p.m."
        lead, before = s if s.endswith(" ") else f"{s} ", lead
        if m := _ALL.fullmatch(s):
            found |= {zone_called(x) for x in (m["a"], m["b"]) if x}
        elif gives_a_zone(s, before):
            return None, True
    return (next(iter(found)), False) if len(found) == 1 else (None, bool(found))
