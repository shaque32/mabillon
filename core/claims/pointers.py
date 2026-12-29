"""Where the document gives what a claim leaves open: a date, a table row, a cited paragraph.

Claim proposal reads one paragraph at a time, so a claim can say "at 8:15 p.m." or "row 2 of
Table 1" while the day or the row stands in another paragraph. The claim keeps the document's own
words, and this module says where to look; the examiner reads that place and rewords the claim.

A wrong date can become a wrong "Contradicted", so code never says which date is meant:
- Every date its own paragraph writes is listed, and with several the examiner picks.
- With none there, the last dated sentence before it is shown, as the document wrote it.
- When the claim or its paragraph names the day only by an event ("on the day of the flood"), no
  date is shown: the nearest one can be any other day (it was in the re-test of 2026-12-24).
- An event the document defines (the "SEARCH") points to its definition, unless the expert has
  entered it, since the audit then reads its day (core/audit/case_events.py).

What it does not catch: an event with neither a date nor a defined name ("the second purchase"),
"as noted above", and a person or number named elsewhere.

This module only reads text. It never changes a claim, its type or a verdict.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Literal

from core.audit import case_events
from core.contracts import GovDocParagraph
from core.timeline import stated

Kind = Literal[
    "date_here",  # no date in the claim; its own paragraph writes these
    "date_before",  # none in the paragraph either; the last dated sentence before it
    "may_before",  # the same, and a nearer number that may be a date: "7/11", "Unit 5/12"
    "event",  # the day is named only by an event with no definition: no date is shown
    "no_date",  # no date anywhere before it
    "defined",  # dated by an event the document defines
    "paragraph",
    "table",
    "before",  # "the same records" at the start of a paragraph
]


Spans = list[tuple[int, int]]
# by paragraph id: where it writes a date, and with the numbers that may be one
Dates = dict[str, tuple[Spans, Spans]]


@dataclass(frozen=True)
class Pointer:
    kind: Kind
    said: str  # the claim's words that need the pointer (for "event", maybe its paragraph's)
    paragraph_id: str | None  # where to look
    words: tuple[str, ...] = ()  # the document's own words there, line breaks folded


MAX_WORDS = 400  # a longer "sentence" is a table or a list: only its date is shown
MAX_NUMBERS = 20  # "rows 3 through 7", "paragraphs 2, 3 and 4"

_DAY = r"(?:day|night|morning|evening|afternoon|weekend|week|month)"
_BACK = re.compile(
    rf"\b(?:(?:earlier|later)\s+)?(?:that|the\s+same|this)\s+(?:same\s+)?{_DAY}\b"
    rf"|\bthe\s+(?:next|following|previous|prior)\s+{_DAY}\b"
    r"|\b(?:during|in|over|within)\s+(?:that|this|the\s+same)\s+(?:period|window|time)\b",
    re.IGNORECASE,
)
# a day said with no month: "on Monday", "the 7th", "two hours later", "over the weekend"
_SOME_DAY = re.compile(
    r"\b(?:on|by|that|last|next|following|previous)\s+(?:mon|tues|wednes|thurs|fri|satur|sun)day\b"
    r"|\b(?:on|by|of)\s+the\s+\d{1,2}(?:st|nd|rd|th)\b(?!\s+(?:st|street|ave|avenue|floor)\b)"
    r"|\b(?:minutes?|hours?|days?|nights?|weeks?|months?|years?)\s+(?:later|earlier)\b"
    rf"|\b(?:the\s+{_DAY}\s+(?:after|before)(?=\s*(?:[,.;]|$))|next\s+{_DAY})\b"
    r"|\b(?:in|by|during|over)\s+(?:the\s+)?(?:morning|afternoon|evening|night|weekend)\b",
    re.IGNORECASE,
)
_EVENT_DAY = re.compile(
    rf"\b(?:(?:on|in|by)\s+)?the\s+{_DAY}\s+(?:of|before|after|following)\s+"
    r"(?:the|his|her|their|that)\s+[^\W\d_]+(?:\s+(?-i:[A-Z]{2,})\b)*",
    re.IGNORECASE,
)
_CLOCK = re.compile(
    r"\b\d{1,2}:\d{2}(?::\d{2})?(?!\d)(?:\s*[ap]\.?\s?m\b\.?)?"  # 9:05, 9:05 p.m., 21:05:10
    r"|\b\d{1,2}\s*[ap]\.?\s?m\b\.?"  # 9 p.m.
    r"|\b\d{4}\s+(?:hours|hrs)\b|\b(?:noon|midnight)\b",
    re.IGNORECASE,
)
# "UTC-05:00" is a zone and "a duration of 0:52" a length, not a time of day
_NOT_A_CLOCK = re.compile(
    r"\bUTC\s*[-+\u2212\u2013]\s*\d{1,2}(?::\d{2})?"
    r"|\b(?:duration|lasted|lasting|length)\s+(?:of\s+|was\s+)?\d{1,3}:\d{2}(?::\d{2})?",
    re.IGNORECASE,
)
_MONTH_YEAR = re.compile(rf"\b(?:{stated._MON})\.?,?\s+(?:19|20)\d\d\b", re.IGNORECASE)
_LABEL = re.compile(
    r"(?:\((?:[^()\"“”]*\s)?|\breferred\s+to\s+(?:below\s+|here\s+)?as\s+(?:the\s+)?)"
    r"[\"“]([^\"“”]+?)[.,]?[\"”]"
)
_COUNTS_FROM = rf"\b(?:before|after|during|since|until|{_DAY}\s+of)\s+the\s+"
_NUMBERS = r"\d{1,3}(?:(?:\s*(?:,\s*and|,|and|through|to|-|–)\s*)\d{1,3})*"
_CITED = re.compile(
    rf"\b(?P<what>paragraph|finding)(?P<many>s?)\s+(?P<n>{_NUMBERS})(?![\w(])", re.IGNORECASE
)
_TABLE = re.compile(r"\bTable\s+(\d{1,3}|[A-Z])\b")
_ROWS = re.compile(
    rf"(?:\bTable\s+(?:\d{{1,3}}|[A-Z]),?\s+)?\brow(?P<many>s?)\s+(?P<n>{_NUMBERS})(?!\w)"
    r"(?:\s+(?:of|in)\s+Table\s+(?:\d{1,3}|[A-Z])\b)?",
    re.IGNORECASE,
)
_SAME = re.compile(
    r"\bthe\s+same\s+(?:\w+\s+)?(?:records?|reports?|extractions?|logs?|data|conversation|chat|"
    r"thread)\b",
    re.IGNORECASE,
)


def _fold(s: str) -> str:
    return " ".join(s.split())


def _unquoted(text: str) -> str:
    """The text with quoted words blanked, same length."""
    out = list(text)
    for q in stated.quotes(text):
        out[q.start : q.end] = " " * (q.end - q.start)
    return "".join(out)


# "5/7/2026", "2026/05/07", "5-7-2026", "on 5/7", "7MAY2026": days that core/timeline/stated.py does
# not read. One with dots or dashes can be a version or a case number, so there the words before it
# count
_D, _M = r"(?:0?[1-9]|[12]\d|3[01])", r"(?:0?[1-9]|1[0-2])"
_IN_DIGITS = re.compile(
    rf"(?<![\w./])(?:(?P<sure>{_D}/{_D}/(?:\d{{4}}|\d{{2}}))(?![\w/]|\.\d)"
    rf"|(?P<iso>(?:19|20)\d\d([/.-]){_M}\3{_D})(?![\w/-]|\.\d)"
    rf"|(?P<full>{_D}([.-]){_D}\5(?:19|20)\d\d)(?![\w/-]|\.\d)"
    rf"|(?P<short>{_D}([.-]){_D}\7\d\d|{_D}/{_D})(?![\w/-]|\.\d)"
    rf"|(?P<name>\d{{1,2}}[ /-]?(?:{stated._MON})[ /-]?(?:19|20)\d\d"
    rf"|\d{{1,2}}[/-]?(?:{stated._MON})[/-]?\d\d)\b)",
    re.IGNORECASE,
)
_SAYS_A_DATE = re.compile(
    r"(?:\b(?:on|dated|(?:or\s+)?about|around|between|since|until|from|to|by|before|after|through|and"
    r"|(?:day|night|morning|evening|afternoon|date)\s+of"
    r"|(?:mon|tues|wednes|thurs|fri|satur|sun)day,?|date:?)|[\u2013-])\s*$",
    re.IGNORECASE,
)
# "1/2 ounce", "between 1/4 and 1/2 ounce", "about 1/2 of it"
_A_PART = re.compile(
    r"(?:\s*(?:and|or|to|through|[\u2013-])\s*\d{1,2}/\d{1,2})*[\s-]*(?:an?\s+)?"
    r"(?:of\b|full\b|(?:oz|ounce|gram|kilo|kilogram|pound|lb|kg|g|gallon|liter|inch|foot|ft|mile|ton|cup"
    r"|pill|tablet|share|part|price|size|time)s?\b)",
    re.IGNORECASE,
)
# the numbers people also write for a part: "1/2", "3/4"
_PARTS = {(1, 2), (1, 3), (2, 3), (1, 4), (3, 4), (1, 8), (3, 8), (5, 8), (7, 8), (1, 10), (1, 16)}
_SOFTWARE = r"i?os|android|version|v|ver|build|release|firmware"
_SAYS_A_NUMBER = re.compile(
    rf"\b(?:{_SOFTWARE}|number|num|no|nos|case|file|exhibit|item|serial|id|docket|incident|report"
    r"|warrant|complaint)\b[.:#]?\s*#?\s*$",
    re.IGNORECASE,
)
_SAYS_A_VERSION = re.compile(rf"\b(?:{_SOFTWARE})\s*$", re.IGNORECASE)
_OF_THAT_DATE = re.compile(r"\b(?:dated|date\s+of(?:\s+(?:the\s+)?\w+)?):?\s*$", re.IGNORECASE)


def _days_in_digits(plain: str) -> tuple[Spans, Spans]:
    """The dates in digits, and the numbers that may be dates: "5/7", "Complaint 12-05-2026"."""
    sure, unsure = [], []
    for m in _IN_DIGITS.finditer(plain):
        before = plain[max(0, m.start() - 40) : m.start()]
        named = _SAYS_A_NUMBER.search(before) is not None
        if m["short"]:
            a, b = (int(n) for n in re.findall(r"\d+", m["short"])[:2])
            part = "/" in m["short"] and (a, b) in _PARTS
            if (part and _A_PART.match(plain, m.end())) or m["short"] == "24/7":
                continue
            # "about 1/2 block", "by 1/2": a part after such a word may be a date or none
            good = _SAYS_A_DATE.search(before) and not part
        else:
            good = not (m["full"] and named) or _OF_THAT_DATE.search(before)
        if good:
            sure.append(m.span())
        elif not _SAYS_A_VERSION.search(before):
            unsure.append(m.span())
    return sure, unsure


def _both(text: str) -> tuple[Spans, Spans]:
    """Where the text writes a day outside quoted words, in any of these forms; and the same with
    the numbers that may be one, so that no page says it writes none."""
    spans = stated.date_spans(text)
    sure, unsure = _days_in_digits(_unquoted(text))
    a, b = (
        sorted([*spans, *(x for x in more if not any(x[0] < e and s < x[1] for s, e in spans))])
        for more in (sure, [*sure, *unsure])
    )
    return a, b


def _written(text: str, or_may: bool = False) -> Spans:
    return _both(text)[or_may]


def _dated(text: str) -> bool:
    return bool(_written(text)) or _MONTH_YEAR.search(_unquoted(text)) is not None


def _time_said(plain: str) -> str | None:
    """The first time of day, or words that point back to a day, that the claim writes; with
    neither, a day said without its month."""
    clock = _NOT_A_CLOCK.sub(lambda m: " " * len(m.group(0)), plain)
    found = [m for m in (_CLOCK.search(clock), _BACK.search(plain)) if m]
    first = min(found, key=lambda m: m.start(), default=None) or _SOME_DAY.search(plain)
    return _fold(first.group(0)) if first else None


def _expand(cited: re.Match[str]) -> list[int]:
    """ "2, 3 and 4" and "3 through 7" as numbers, in order, at most MAX_NUMBERS. "rows 5 to 3" are
    three rows; "row 5 - 3 minutes later" is one."""
    out: list[int] = []
    for part in re.split(r"\s*(?:,\s*and|,|and)\s*", cited.group("n")):
        ends = [int(n) for n in re.findall(r"\d+", part)]
        if not cited.group("many"):
            ends = ends[:1]
        out += range(min(ends), max(ends) + 1) if len(ends) > 1 else ends
    return list(dict.fromkeys(out))[:MAX_NUMBERS]


_ROW_NUMBER = re.compile(r"[ \t]*(\d{1,3})(?:[.)]?[ \t]).*")
_ROW_HEAD = re.compile(r"\s*Row\b", re.IGNORECASE)


def table_rows(
    doc: Sequence[GovDocParagraph], at: int
) -> list[tuple[GovDocParagraph, dict[int, tuple[int, int]]]]:
    """The table whose name opens paragraph `at`, with the unnumbered paragraphs right after it:
    of each, the span of every row by its printed number. In a table without row numbers a line
    can still open with one: "2 May 2026  7:15 p.m." may be the fourth row, "2  VOSS" a count. So
    the numbers count only when every line under the column names has one and they run 1, 2, 3 and
    on, or when the first column is headed "Row" and they go up."""
    out: list[tuple[GovDocParagraph, dict[int, tuple[int, int]]]] = []
    last, headed = 0, False
    for i, p in enumerate(doc[at:]):
        if i and (p.label is not None or re.match(r"\s*Table\s", p.text)):
            break
        lines = [m for m in re.finditer(r"[^\n]+", p.text) if m.group(0).strip()]
        opens = [(m, h) for m in lines if (h := _ROW_NUMBER.fullmatch(m.group(0)))]
        if not opens and (last or (i and len(lines) > 1)):
            break  # the table has ended, or its lines have no numbers
        top = lines.index(opens[0][0]) if opens else len(lines)
        headed = headed or any(_ROW_HEAD.match(m.group(0)) for m in lines[:top])
        numbers = [int(h.group(1)) for _, h in opens]
        if headed:
            runs = all(a < b for a, b in zip([last, *numbers], numbers, strict=False))
        else:
            runs = numbers == list(range(last + 1, last + 1 + len(lines) - top))
            runs = runs and top <= (1 if i else 2)  # the column names, after the table's own name
        dates = {s for s, _ in stated.date_spans(p.text)}
        if not runs or any(m.start() + h.start(1) in dates for m, h in opens):
            break
        out.append((p, {n: m.span() for n, (m, _) in zip(numbers, opens, strict=True)}))
        last = max([last, *numbers])
    return out


def table_head(
    p: GovDocParagraph, rows: dict[int, tuple[int, int]], first: GovDocParagraph
) -> list[tuple[int, int]]:
    """The lines above the rows in this part of the table: its name and its column names. On a
    later page the row before can go on there, so only from the column names on: "Row", or a line
    that stands above the first page's rows too."""
    top = min(s for s, _ in rows.values())
    lines = [m for m in re.finditer(r"[^\n]+", p.text[:top]) if m.group(0).strip()]
    if p.id == first.id:
        return [m.span() for m in lines]
    known = {_fold(ln) for ln in first.text.splitlines() if not _ROW_NUMBER.fullmatch(ln)}
    at = next(
        (i for i, m in enumerate(lines) if _ROW_HEAD.match(m[0]) or _fold(m[0]) in known), None
    )
    return [] if at is None else [m.span() for m in lines[at:]]


def _spans(p: GovDocParagraph, dates: Dates, or_may: bool = False) -> Spans:
    if p.id not in dates:
        dates[p.id] = _both(p.text)
    return dates[p.id][or_may]


def _defined(plain: str, doc: Sequence[GovDocParagraph], dates: Dates) -> Pointer | None:
    """The event the claim counts its day from, when the document defines it in a paragraph that
    writes a date: (the "SEARCH"), or "referred to below as the "SEARCH""."""
    plain = _fold(plain)
    if not re.search(_COUNTS_FROM, plain):
        return None
    for p in doc:
        for m in _LABEL.finditer(p.text):
            label = _fold(m.group(1))
            # "after the PHONE's text" counts from a text, not from an event
            if not label.isupper() or not re.search(
                rf"{_COUNTS_FROM}{re.escape(label)}(?![\w'’])", plain
            ):
                continue
            dated = [_sentence(p.text, s) for s, _ in _spans(p, dates)]
            if dated:
                said = _sentence(p.text, m.start())
                return Pointer("defined", label, p.id, (said if said in dated else dated[0],))
    return None


def _sentence(text: str, at: int) -> str:
    return next(_fold(text[s:e]) for s, e in stated.sentences(text) if s <= at < e)


def _date(
    plain: str, doc: Sequence[GovDocParagraph], own: GovDocParagraph, dates: Dates
) -> Pointer | None:
    event = _EVENT_DAY.search(plain)
    said = _time_said(plain)
    if said is None and event is None:
        return None
    said = said or _fold(event.group(0))  # type: ignore[union-attr]
    here = [_fold(own.text[s:e]) for s, e in _spans(own, dates, or_may=True)]
    if here:
        return Pointer("date_here", said, own.id, tuple(dict.fromkeys(here)))
    event = event or _EVENT_DAY.search(_unquoted(own.text))
    if event:
        named = _fold(event.group(0))
        return _defined(named, doc, dates) or Pointer("event", named, None)
    maybe: Pointer | None = None  # the nearest number that may be a date
    for p in reversed(doc[: doc.index(own)]):
        spans = _spans(p, dates)
        if not spans and (maybe or not _spans(p, dates, or_may=True)):
            continue
        s, e = (spans or _spans(p, dates, or_may=True))[-1]
        words = _sentence(p.text, s)
        if len(words) > MAX_WORDS:
            words = _fold(p.text[s:e])
        if not spans:
            maybe = Pointer("may_before", said, p.id, (words,))
        elif maybe:
            return Pointer("may_before", said, maybe.paragraph_id, (words, *maybe.words))
        else:
            return Pointer("date_before", said, p.id, (words,))
    if maybe:
        return maybe
    return Pointer("no_date", said, None)


def _cited(plain: str, doc: Sequence[GovDocParagraph], own: GovDocParagraph) -> list[Pointer]:
    """Each paragraph the claim cites by its printed number, when just one paragraph has it."""
    out = []
    for m in _CITED.finditer(plain):
        for n in _expand(m):
            hits = [p for p in doc if p.label == str(n)]
            if len(hits) == 1 and hits[0].id != own.id:
                out.append(Pointer("paragraph", f"{m.group('what').lower()} {n}", hits[0].id))
    return list(dict.fromkeys(out))


def _rows(plain: str, doc: Sequence[GovDocParagraph], own: GovDocParagraph) -> list[Pointer]:
    """Each table row the claim cites, copied from the table: the paragraph that opens with the
    table's name and the unnumbered ones right after it."""
    out = []
    for m in _ROWS.finditer(plain):
        named = _TABLE.findall(m.group(0)) or _TABLE.findall(plain) or _TABLE.findall(own.text)
        if len(set(named)) != 1:
            continue
        opens = re.compile(rf"\s*Table\s+{named[0]}\b", re.IGNORECASE)
        at = next((i for i, p in enumerate(doc) if opens.match(p.text)), None)
        if at is None:
            continue
        found = Pointer("table", _fold(m.group(0)), doc[at].id)
        for p, by_number in table_rows(doc, at):
            rows = [by_number[n] for n in _expand(m) if n in by_number]
            if rows:
                head = table_head(p, by_number, doc[at])
                words = tuple(_fold(p.text[s:e]) for s, e in (*head, *rows))
                found = Pointer("table", _fold(m.group(0)), p.id, words)
                break
        out.append(found)
    return out


def _before(plain: str, before: Sequence[GovDocParagraph], own: GovDocParagraph) -> list[Pointer]:
    """ "The same records" when the claim's paragraph opens with it."""
    m = _SAME.search(plain)
    opens = _SAME.match(re.sub(r"^\s*\d{1,3}[.)]\s*", "", own.text))
    if not (m and opens) or _fold(m.group(0)).casefold() != _fold(opens.group(0)).casefold():
        return []
    last = next((p for p in reversed(before) if p.label is not None), None)
    return [Pointer("before", _fold(m.group(0)), last.id)] if last else []


def pointers(
    text: str,
    paragraph_id: str,
    doc: Sequence[GovDocParagraph],
    entered: Iterable[str] = (),
    dates: Dates | None = None,
) -> tuple[Pointer, ...]:
    """Where the document gives what the claim leaves open; empty when it leaves nothing open.
    `doc` is every whole paragraph in document order (core/claims/propose.load_paragraphs),
    `entered` the names of the events the expert has entered. A page that asks for every claim of
    one document passes the same `dates` each time, so each paragraph's dates are read once: on
    3,000 paragraphs, 500 claims took 44 seconds otherwise."""
    dates = {} if dates is None else dates
    own = next((p for p in doc if p.id == paragraph_id), None)
    if own is None:
        return ()
    doc = [p for p in doc if p.govdoc_id == own.govdoc_id]
    at = doc.index(own)
    entered = tuple(entered)
    plain = _unquoted(text)
    rows = _rows(plain, doc, own)
    out = [*_cited(plain, doc, own), *rows, *_before(plain, doc[:at], own)]
    if not (_dated(text) or _written(text, or_may=True)) and not any(r.words for r in rows):
        if any(case_events.spans(name, plain) for name in entered):
            return tuple(out)  # the audit reads the event's day
        when = _defined(plain, doc, dates) or _date(plain, doc, own, dates)
        out += [when] if when else []
    return tuple(out)
