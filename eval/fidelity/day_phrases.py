"""The days a government document writes in one phrase: "March 17 and 18, 2026", "March 20-23",
"the 17th of March", "March 30, 31 and April 1, 2026".

Part of the citation tracer (doc_times.py uses it); imports nothing from core/ or ui/ on purpose.
A date in digits is not read here, so a page that shows one fails the run.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import date

from eval.fidelity.case_facts import LONG_MONTHS

DAYS = "Monday Tuesday Wednesday Thursday Friday Saturday Sunday".split()
_SHORT = {"sept": 9, "sep": 9} | {m[:3].lower(): k for k, m in enumerate(LONG_MONTHS, 1)}
MONTHS = _SHORT | {m.lower(): k for k, m in enumerate(LONG_MONTHS, 1)}
MONTH = rf"(?:{'|'.join(sorted(MONTHS, key=len, reverse=True))})"
NOON = r"[ap]\.?\s?m\.?(?![a-z])"
_WD = rf"(?:\b(?P<wd>{'|'.join(DAYS)}|mon|tues?|wed|thu(?:rs?)?|fri|sat|sun)\.?,?\s+)?"
_YEAR = r"(?:,?\s+(?P<y>\d{4})(?!\d))?"
# a day of a month, and no hour, count or amount
_NO = rf"\d{{1,2}}(?:st|nd|rd|th)?(?![\d:])(?!\s*{NOON})(?!\s+(?:hours|hrs)\b)"
_TO = r"(?:\bto\b|\bthrough\b|\bthru\b|\buntil\b|\btill\b|[-–—])"
_AND = r"(?:\band/or\b|\band\b|\bor\b|[&/])"
_BETWEEN = re.compile(rf"\s*(?P<comma>,)?\s*(?:(?P<to>{_TO})|(?P<and>{_AND}))?\s*(?:the\s+)?", re.I)
_OPENS = re.compile(rf"{_WD}\b(?P<mon>{MONTH})\b\.?\s+(?={_NO})", re.I)
_MORE = re.compile(rf"(?P<d>{_NO})(?!\s+(?:of\s+)?{MONTH}\b)", re.I)
_DAY = re.compile(rf"(?P<d>{_NO})", re.I)
_YEAR_NEXT = re.compile(_YEAR, re.I)
_MONTH_NEXT = re.compile(
    rf"[\s-]+(?P<of>of\s+)?(?!(?-i:may|march)\b)(?P<mon>{MONTH})\b\.?(?:(?:,?\s+|-)(?P<y>\d{{4}})(?!\d))?",
    re.I,
)
_DAY_OPENS = re.compile(rf"{_WD}(?:\bthe\s+)?(?<![\w:/.,-])(?={_NO})", re.I)
_ORDINAL = re.compile(r"\d(?:st|nd|rd|th)", re.I)
# "March 17 and 12 more texts": what a small word counts is no day
_COUNTS = re.compile(
    r"\s+(?!(?:at|to|from|between|by|in|on|with|for|when|while|he|she|they|and|or|via|using|the|a"
    r"|an|of|both|respectively|during|before|after|until|through|as|that|which|where)\b)[a-z]"
)
# "March 17 and 18 WhatsApp calls", "March 17 and 12 Signal voice messages", but not "March 17 and
# 18 SMITH called": names of a kind, then what there are several of
_COUNTS_NAMED = re.compile(
    r"(?:\s+[A-Z][\w-]*){1,3}(?:\s+(?:voice|video|audio|text|chat|group|direct|phone|missed|sent"
    r"|incoming|outgoing|received))*\s+(?!(?:was|is|has|does|his|this)\b)[a-z]+s\b"
)
# "Exhibit 2 February 2026", "iPhone 12 March 2026", "unit 4 March 2026": the number is the thing's
_LEADS = frozenset(
    "on by since from to until till through thru and or between before after about around of dated"
    " date in is was for as at circa during late early mid sent beginning starting ending when"
    " the".split()
)
_THINGS = re.compile(
    r"(?:exhibit|ex|exh|item|no|count|phone|page|p|pp|para|paragraph|device|fig|figure|table|sec"
    r"|section|attachment|appendix|part|vol|volume|subject|victim|target|number|line|call|message"
    r"|unit|tab|version|model|case|group|room|apartment|floor|day|week|step|level|zone|serie|batch"
    r"|batche)s?"
)


@dataclass(frozen=True)
class Dated:
    """The days of one month in one place of a text: one, a range or a list of them, or both."""

    a: int
    b: int
    month: int
    days: tuple[int, ...]
    how: str = "one"  # one, range, list, mixed
    year: int | None = None
    weekday: str = ""  # as written, of the first day


def is_day(name: str, d: date) -> bool:
    """Whether a day is the weekday a document calls it: "Tuesday", "Tue"."""
    return DAYS[d.weekday()].lower().startswith(name.lower()[:3])


def _run(text: str, i: int, rx: re.Pattern[str]) -> tuple[list[int], list[str], list[int]]:
    """The days one after the other from i on, what joins each to the one before it (to, and, a
    comma alone), and where each ends."""
    m = rx.match(text, i)
    if m is None:
        return [], [], []
    days, joins, ends = [_int(m["d"])], [""], [m.end()]
    while (gap := _BETWEEN.match(text, ends[-1])) and (gap["comma"] or gap["to"] or gap["and"]):
        nxt = rx.match(text, gap.end())
        if nxt is None:
            break
        days.append(_int(nxt["d"]))
        joins.append("to" if gap["to"] else "and" if gap["and"] else ",")
        ends.append(nxt.end())
    return days, joins, ends


def _int(day: str) -> int:
    return int(re.match(r"\d+", day)[0])  # type: ignore[index]


def _how(joins: Sequence[str]) -> str:
    if len(joins) < 2:
        return "one"
    return "list" if "to" not in joins else "range" if len(joins) == 2 else "mixed"


def dated(text: str, quoted: Sequence[tuple[int, int]]) -> list[Dated]:
    """Every date with its month in words, outside quoted words, in reading order."""
    out: list[Dated] = []
    for m in _OPENS.finditer(text):
        if _in(m.start("mon"), quoted):
            continue
        days, joins, ends = _run(text, m.end(), _MORE)
        if not days:  # its only number stands before another month: "March 5 May"
            one = _DAY.match(text, m.end())
            days, joins, ends = [_int(one["d"])], [""], [one.end()]  # type: ignore[index]
        year = _YEAR_NEXT.match(text, ends[-1])
        if not (year and year["y"]):
            # with no year, a comma alone lists nothing, and neither does a number that counts; the
            # 31 of "March 7-31 texts" is a day all the same
            dash = len(days) == 2 and re.search(r"[-–—]", text[m.end() : ends[-1]])
            counts = _COUNTS.match(text, ends[-1]) or _COUNTS_NAMED.match(text, ends[-1])
            if len(days) > 1 and counts and not dash:
                del days[-1], joins[-1], ends[-1]
            while joins[-1] == ",":
                del days[-1], joins[-1], ends[-1]
            year = _YEAR_NEXT.match(text, ends[-1])
        y = int(year["y"]) if year and year["y"] else None
        end = year.end() if year and y else ends[-1]
        wd = m["wd"] or ""
        out.append(Dated(m.start(), end, MONTHS[m["mon"].lower()], (*days,), _how(joins), y, wd))
    # in "Item 5 May 6, 2026" the month goes with the 6
    rest = list(text)
    for d in out:
        rest[d.a : d.b] = "." * (d.b - d.a)
    return sorted([*out, *_day_first("".join(rest), quoted)], key=lambda d: d.a)


def _day_first(text: str, quoted: Sequence[tuple[int, int]]) -> list[Dated]:
    """ "17 March 2026", "the 17th and 18th of March": a year or "17th" says it is a date, and so
    does the same form after it ("17 March and 20 March 2026"). "12 of April's messages" is none."""
    out, at = [], 0
    while m := _DAY_OPENS.search(text, at):
        at = m.end() + 1
        days, joins, ends = _run(text, m.end(), _DAY)
        k = next((k for k in range(len(ends), 0, -1) if _MONTH_NEXT.match(text, ends[k - 1])), 0)
        if not k:
            continue
        month: re.Match[str] = _MONTH_NEXT.match(text, ends[k - 1])  # type: ignore[assignment]
        words = text[m.start() : month.end()]
        nxt = _BETWEEN.match(text, month.end())
        same = nxt and (nxt["to"] or nxt["and"]) and _DAY.match(text, nxt.end())
        sure = month["y"] or _ORDINAL.search(words)
        if not sure and not (same and _MONTH_NEXT.match(text, same.end())):
            continue
        if (
            re.match(r"['\u2019]s\b", text[month.end() :])
            or _of_a_thing(text[: m.start()])
            or _in(month.start("mon"), quoted)
        ):
            continue
        y = int(month["y"]) if month["y"] else None
        out.append(
            Dated(m.start(), month.end(), MONTHS[month["mon"].lower()], (*days[:k],),
                  _how(joins[:k]), y, m["wd"] or "")
        )  # fmt: skip
        at = month.end()
    return out


def _of_a_thing(before: str) -> bool:
    m = re.search(r"([^\W\d_]+)\.?\s*$|[#§¶]\s*$", before)
    if m is None or not m[1]:
        return m is not None
    word = m[1]
    return word.lower() not in _LEADS and (
        any(c.isupper() for c in word) or _THINGS.fullmatch(word) is not None
    )


def _in(i: int, spans: Sequence[tuple[int, int]]) -> bool:
    return any(a <= i < b for a, b in spans)


def one_phrase(text: str, dates: Sequence[Dated]) -> list[Dated]:
    """The dates, from the first on, that one phrase lists: "March 17, March 18 and March 19",
    "March 30, 31 and April 1". "and on March 20" opens a clause of its own, and a comma alone lists
    nothing."""
    run, last = [dates[0]], 1
    for d in dates[1:]:
        gap = text[run[-1].b : d.a]
        more = re.fullmatch(
            r"((?:\s*,\s*\d{1,2}(?:st|nd|rd|th)?)+)\s*,?\s*(?:and|or|&)\s*", gap, re.I
        )
        join = re.fullmatch(r"\s*,\s*(?P<and>(?:and/or|and|or)\s+)?|\s+(?P<or>and/or|and|or)\s+"
                            r"|\s*(?P<mark>[&/])\s*", gap, re.I)  # fmt: skip
        if more:
            extra = tuple(int(n) for n in re.findall(r"\d+", more[1]))
            how = "list" if run[-1].how in ("one", "list") else "mixed"
            run[-1] = replace(run[-1], days=(*run[-1].days, *extra), how=how)
        elif join is None:
            break
        run.append(d)
        if more or join and (join["and"] or join["or"] or join["mark"]):
            last = len(run)
    return run[:last]
