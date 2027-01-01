from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache

from core.claims.whole.words import _quoted_spans

_MONTHS = (
    "January February March April May June July August September October November December"
).split()


_MON = ("jan feb mar apr may jun jul aug sep oct nov dec").split()


_MONTH = (
    r"(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|June?|July?|Aug(?:ust)?|Sept?(?:ember)?"
    r"|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)"
)


_NO_COUNT = (
    r"(?!\s*(?::\d|\.\d|[ap]\.?\s?m\b|o'clock|hours?\b|hrs?\b|%)"
    r"|\d)(?!\s+[a-z]+s\b(?<!\bwas)(?<!\bhas))"
)


_DAY_NAMED = re.compile(
    rf"\b(?P<mon>{_MONTH})\.?\s+(?P<d1>\d{{1,2}})(?:st|nd|rd|th)?(?!\d|:\d)(?!\s*[ap]\.?\s?m\b)"
    rf"(?:\s*(?:and|or|to|through|until|&|/|-|–|—)\s*(?:the\s+)?(?P<d2>\d{{1,2}})(?:st|nd|rd|th)?{_NO_COUNT})?"
    r"(?:(?:\s*,\s*|\s+)(?P<year>(?:19|20)\d\d)(?!\d|\s*(?:hours|hrs)\b))?",
    re.I,
)


_DAY_FIRST = re.compile(
    rf"(?<![\w:/.,-])(?P<d1>\d{{1,2}})(?:st|nd|rd|th)?(?:\s*(?:and|or|to|through|until|&|/|-|–|—)\s*(?:the\s+)?(?P<d2>\d{{1,2}})(?:st|nd|rd|th)?)?"
    rf"\s+(?:day\s+)?(?:of\s+)?(?P<mon>{_MONTH})\b\.?"
    r"(?:,?\s+(?P<year>(?:19|20)\d\d)(?!\d))?",
    re.I,
)


_DAY_DIGITS = re.compile(
    r"(?<![\d/.-])(?:(?P<y1>(?:19|20)\d\d)[-/.](?P<m1>\d{1,2})[-/.](?P<d1>\d{1,2})"
    r"|(?P<m2>\d{1,2})(?P<sep>[-/.])(?P<d2>\d{1,2})(?P=sep)(?P<y2>\d{4}|\d{2}))(?![\d/]|[-.]\d)"
    r"|(?<![\d/.])(?P<m3>\d{1,2})/(?P<d3>\d{1,2})/(?P<y3>\d{4}|\d{2})(?![\d/]|\.\d)"
)  # 11/02/2023-11/16/2023


_DAY_SHORT = re.compile(
    r"(?:(?<![\d/.$-])|(?<=/\d-)|(?<=/\d\d-))(?P<m>\d{1,2})/(?P<d>\d{1,2})(?![\d/]|\s+of\s+an?\b|[\s-]*(?:miles?|inch|hours?|in|tons?|lbs?|pounds?|oz|full|empty)\b)",
    re.I,
)


_DAY_JOINED = re.compile(  # 09MAR26, 9-Mar-2026, Mar-09-26
    rf"(?<![\w/.-])(?:(?P<d1>\d{{1,2}})(?P<sep>-?)(?P<m1>{_MONTH})(?P=sep)|(?P<m2>{_MONTH})-(?P<d2>\d{{1,2}})-)(?P<year>(?:19|20)?\d\d)(?![\w/]|-\d)",
    re.I,
)


@dataclass(frozen=True)
class Day:
    s: int
    e: int
    days: frozenset
    year: int | None
    kind = "day"


@lru_cache(maxsize=50_000)
def days_in(text: str, quoted: bool = False) -> tuple[Day, ...]:
    """Every day the text writes, outside quoted words unless asked."""
    held = [] if quoted else _quoted_spans(text)
    out: list[Day] = []

    def add(s, e, days, year):
        e -= text[e - 1] == "."
        if any(a <= s < b for a, b in held) or any(s < o.e and o.s < e for o in out):
            return
        if all(1 <= m <= 12 and 1 <= d <= 31 for m, d in days):
            out.append(Day(s, e, frozenset(days), year))

    for m in _DAY_NAMED.finditer(text):
        mon = _MON.index(m["mon"][:3].lower()) + 1
        if m["mon"].lower() == "may" and m["mon"][0] == "m":
            continue
        add(
            m.start(),
            m.end(),
            {(mon, int(d)) for d in (m["d1"], m["d2"]) if d},
            int(m["year"]) if m["year"] else None,
        )
    for m in _DAY_FIRST.finditer(text):
        if m["mon"][0].islower():
            continue
        add(
            m.start(),
            m.end(),
            {(_MON.index(m["mon"][:3].lower()) + 1, int(d)) for d in (m["d1"], m["d2"]) if d},
            int(m["year"]) if m["year"] else None,
        )
    for m in _DAY_JOINED.finditer(text):
        add(
            m.start(),
            m.end(),
            {(_MON.index((m["m1"] or m["m2"])[:3].lower()) + 1, int(m["d1"] or m["d2"]))},
            int(m["year"]) + (2000 if len(m["year"]) == 2 else 0),
        )
    for m in _DAY_DIGITS.finditer(text):
        y, mo, d = next((m[f"y{k}"], m[f"m{k}"], m[f"d{k}"]) for k in "123" if m[f"y{k}"])
        mo, d, y = int(mo), int(d), int(y) + (2000 if len(y) == 2 else 0)
        add(m.start(), m.end(), {(mo, d) if mo <= 12 else (d, mo)}, y)
    for m in _DAY_SHORT.finditer(text):
        add(m.start(), m.end(), {(int(m["m"]), int(m["d"]))}, None)
    return tuple(sorted(out, key=lambda x: x.s))


def same_day(a: Day, b: Day) -> bool:
    return a.days == b.days and (a.year == b.year or None in (a.year, b.year))
