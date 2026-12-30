"""What a claim's checks almost matched: the one record a check names as close to the claim, or
the claim's own date written with the wrong day of the week (rule 1c, since #391), worked out
from the stored checks and a calendar.

Part of the citation tracer (trace_citations.py); imports nothing from core/ or ui/ on purpose.
What an expert answered is given by the caller, from the case's log.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from datetime import datetime, timedelta
from typing import Protocol
from zoneinfo import ZoneInfo

RECORD, DATE = "nearest_record", "claim_weekday"
CLAIM_DATE = "claim_date"  # the part about the claim's own words, which no record can bear on
RECORD_STEP = (
    "Mabillon found {n} close to what the claim says, but not the same. This decides nothing by"
    " itself. Say on the claim page whether the claim is about {it} and wrong about it."
)
DATE_STEP = (
    "The claim writes a date with the wrong day of the week. This decides nothing by itself, but"
    " the claim cannot be supported while it stands. Say on the claim page whether the claim's"
    " date is wrong as written."
)
TITLE = "Close, but not the same"


class NearCheck(Protocol):
    id: str
    assumption: str
    name: str
    outcome: str
    records: list[str]
    searched: str
    detail: str


def weekday_said(raw: str) -> str | None:
    """The day of the week a date really was, when the words write another one: "Tuesday, April
    24, 2023" -> "April 24, 2023 was a Monday". None for a right one and for other words."""
    m = re.fullmatch(r"([a-z]+day),? ([a-z]{3})[a-z]*\.? (\d{1,2})(?:st|nd|rd|th)?,? (\d{4})",
                     " ".join(raw.split()), re.I)  # fmt: skip
    if m is None:
        return None
    try:
        day = datetime.strptime(f"{m[2]} {m[3]} {m[4]}", "%b %d %Y")
    except ValueError:
        return None
    if f"{day:%A}".casefold() == m[1].casefold():
        return None
    return f"{day:%B} {day.day}, {day.year} was a {day:%A}"


def near(
    checks: Iterable[NearCheck], core: dict[str, tuple[str, dict | None]]
) -> list[list[NearCheck]]:
    """The near misses of one claim, those that name one thing the same way together, in the
    order the page asks about them. core: each part that has to be true, its template and its
    time range."""
    out: dict[tuple[str, ...], list[NearCheck]] = {}
    for k in sorted(checks, key=lambda k: k.id):
        if k.name not in (RECORD, DATE) or k.outcome != "inconclusive" or k.assumption not in core:
            continue
        template, window = core[k.assumption]
        if k.records or (template == CLAIM_DATE and weekday_said((window or {}).get("raw", ""))):
            out.setdefault((*k.records, "\0", k.detail), []).append(k)
    return list(out.values())


def is_date(group: list[NearCheck]) -> bool:
    return not group[0].records


def steps(groups: list[list[NearCheck]]) -> list[str]:
    """What the expert is asked to do about them."""
    n = len({tuple(g[0].records) for g in groups if not is_date(g)})
    out = []
    if n:
        many = f"{n} record{'' if n == 1 else 's'}"
        out.append(RECORD_STEP.format(n=many, it="it" if n == 1 else "one of them"))
    return out + ([DATE_STEP] if any(is_date(g) for g in groups) else [])


def asked(
    group: list[NearCheck], detail: str, answer: tuple[bool, str, str] | None = None
) -> str:
    """One near miss as the claim page puts it, with its question and its form. answer: whether
    an expert said the claim is wrong about it, their name and their reason."""
    if is_date(group):
        yes, no = "Yes, the claim's date is wrong as written", "Leave open"
        head, ask = f"The claim's date{detail}", "Is the claim's date wrong as written?"
    else:
        kind = "message" if group[0].records[-1].startswith("msg:") else "call"
        yes, no = "Yes, and the claim is wrong about it", "No"
        sought = "".join(f"Searched: {s}" for s in dict.fromkeys(k.searched for k in group))
        opens = "Open it" if kind == "message" else ""
        head = f"Nearest record{sought}{detail}{opens}"
        ask = f"Is the claim about this {kind}?"
    told = ""
    if answer is not None:
        said, by, why = answer
        told = f"{by} answered: {yes if said else no}. {why} Change the answer"
    return f"{head}{ask}{told}⟦Reason⟧⟦yes⟧{yes}⟦no⟧{no}"


# ---------------------------------------------------------------- a date said to be near

_WEEKDAY = r"(?:mon|tues|wednes|thurs|fri|satur|sun)day,?\s+"
_MONTH = r"(?:jan|feb|mar|apr|may|june?|july?|aug|sept?|oct|nov|dec)[a-z]*\.?"
_ABOUT = re.compile(
    r"\b(on\s+or\s+(?:about|around)|(?:on\s+)?(?:about|around|approximately))\s+"
    rf"(?:{_WEEKDAY})?(?:{_MONTH}\s+\d{{1,2}}(?:st|nd|rd|th)?\b|\d{{1,2}}/\d{{1,2}}/\d{{4}}\b)",
    re.I,
)


def about(window: dict | None) -> str | None:
    """The words that make a time range's date approximate: "on or about"."""
    m = _ABOUT.search((window or {}).get("raw", ""))
    return " ".join(m[1].lower().split()) if m else None


BAR = "‖"  # alone on a line between the two texts of a message its record writes twice


def texts_in(body: str) -> list[str]:
    """The texts a message holds: one, or each of those its record writes."""
    return re.split(rf"\n{BAR}\n", body)


def day_note(window: dict | None, at: datetime | None) -> str | None:
    """What stands beside a record from another day than such a date writes: which day it is, and
    how far off."""
    words = about(window)
    if window is None or words is None or at is None:
        return None
    zone = ZoneInfo(window["tz"])
    first, end = (datetime.fromisoformat(window[k]) for k in ("start_utc", "end_utc"))
    a, b = first.astimezone(zone).date(), (end - timedelta(seconds=1)).astimezone(zone).date()
    day = at.astimezone(zone).date()
    if a <= day <= b:
        return None
    early = day < a
    n = (a - day if early else day - b).days
    which = "day" if a == b else "first day" if early else "last day"
    return (
        f"This record is from {day:%B} {day.day}, {day.year}, {n} day{'' if n == 1 else 's'}"
        f" {'before' if early else 'after'} the {which} the claim writes. The claim's date is"
        f" approximate ({words})."
    )
