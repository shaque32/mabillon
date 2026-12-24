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
"as noted above", a day given only as a weekday, and a person or number named elsewhere.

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
    "event",  # the day is named only by an event with no definition: no date is shown
    "no_date",  # no date anywhere before it
    "defined",  # dated by an event the document defines
    "paragraph",
    "table",
    "before",  # "the same records" at the start of a paragraph
]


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
_NUMBERS = r"\d{1,3}(?:(?:\s*(?:,\s*and|,|and|through|to|-|–)\s*)\d{1,3})*"
_CITED = re.compile(rf"\b(?P<what>paragraph|finding)s?\s+(?P<n>{_NUMBERS})(?![\w(])", re.IGNORECASE)
_TABLE = re.compile(r"\bTable\s+(\d{1,3}|[A-Z])\b")
_ROWS = re.compile(
    rf"(?:\bTable\s+(?:\d{{1,3}}|[A-Z]),?\s+)?\brows?\s+(?P<n>{_NUMBERS})(?!\w)"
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


def _dated(text: str) -> bool:
    return bool(stated.date_spans(text)) or _MONTH_YEAR.search(_unquoted(text)) is not None


def _time_said(plain: str) -> str | None:
    """The first time of day, or words that point back to a day, that the claim writes."""
    clock = _NOT_A_CLOCK.sub(lambda m: " " * len(m.group(0)), plain)
    found = [m for m in (_CLOCK.search(clock), _BACK.search(plain)) if m]
    return _fold(min(found, key=lambda m: m.start()).group(0)) if found else None


def _expand(numbers: str) -> list[int]:
    """ "2, 3 and 4" and "3 through 7" as numbers, in order, at most MAX_NUMBERS."""
    out: list[int] = []
    for part in re.split(r"\s*(?:,\s*and|,|and)\s*", numbers):
        ends = [int(n) for n in re.findall(r"\d+", part)]
        out += range(ends[0], ends[-1] + 1) if len(ends) > 1 else ends
    return list(dict.fromkeys(out))[:MAX_NUMBERS]


def _defined(plain: str, doc: Sequence[GovDocParagraph]) -> Pointer | None:
    """The event the claim counts its day from, when the document defines it in a paragraph that
    writes a date: (the "SEARCH"), or "referred to below as the "SEARCH""."""
    for p in doc:
        dated = [_sentence(p.text, s) for s, _ in stated.date_spans(p.text)]
        for m in _LABEL.finditer(p.text) if dated else ():
            label = _fold(m.group(1))
            used = rf"\b(?:before|after|during|since|until|{_DAY}\s+of)\s+the\s+{re.escape(label)}"
            # "after the PHONE's text" counts from a text, not from an event
            if label.isupper() and re.search(rf"{used}(?![\w'’])", _fold(plain)):
                said = _sentence(p.text, m.start())
                return Pointer("defined", label, p.id, (said if said in dated else dated[0],))
    return None


def _sentence(text: str, at: int) -> str:
    return next(_fold(text[s:e]) for s, e in stated.sentences(text) if s <= at < e)


def _date(plain: str, doc: Sequence[GovDocParagraph], own: GovDocParagraph) -> Pointer | None:
    event = _EVENT_DAY.search(plain)
    said = _time_said(plain)
    if said is None and event is None:
        return None
    said = said or _fold(event.group(0))  # type: ignore[union-attr]
    here = [_fold(own.text[s:e]) for s, e in stated.date_spans(own.text)]
    if here:
        return Pointer("date_here", said, own.id, tuple(dict.fromkeys(here)))
    event = event or _EVENT_DAY.search(_unquoted(own.text))
    if event:
        named = _fold(event.group(0))
        return _defined(named, doc) or Pointer("event", named, None)
    for p in reversed(doc[: doc.index(own)]):
        spans = stated.date_spans(p.text)
        if spans:
            s, e = spans[-1]
            words = _sentence(p.text, s)
            if len(words) > MAX_WORDS:
                words = _fold(p.text[s:e])
            return Pointer("date_before", said, p.id, (words,))
    return Pointer("no_date", said, None)


def _cited(plain: str, doc: Sequence[GovDocParagraph], own: GovDocParagraph) -> list[Pointer]:
    """Each paragraph the claim cites by its printed number, when just one paragraph has it."""
    out = []
    for m in _CITED.finditer(plain):
        for n in _expand(m.group("n")):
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
        table = [doc[at]]
        for p in doc[at + 1 :]:
            if p.label is not None or re.match(r"\s*Table\s", p.text):
                break
            table.append(p)
        found = Pointer("table", _fold(m.group(0)), doc[at].id)
        for p in table:
            lines = p.text.splitlines()
            rows = [
                _fold(line)
                for n in _expand(m.group("n"))
                for line in lines
                if re.match(rf"\s*{n}(?:[.)]?\s)", line)
            ]
            if rows:
                head = [] if re.match(r"\s*\d", lines[0]) else [_fold(lines[0])]
                found = Pointer("table", _fold(m.group(0)), p.id, tuple(head + rows))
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
) -> tuple[Pointer, ...]:
    """Where the document gives what the claim leaves open; empty when it leaves nothing open.
    `doc` is every whole paragraph in document order (core/claims/propose.load_paragraphs),
    `entered` the names of the events the expert has entered."""
    own = next((p for p in doc if p.id == paragraph_id), None)
    if own is None:
        return ()
    doc = [p for p in doc if p.govdoc_id == own.govdoc_id]
    at = doc.index(own)
    entered = tuple(entered)
    plain = _unquoted(text)
    rows = _rows(plain, doc, own)
    out = [*_cited(plain, doc, own), *rows, *_before(plain, doc[:at], own)]
    if not _dated(text) and not any(r.words for r in rows):
        if any(case_events.spans(name, plain) for name in entered):
            return tuple(out)  # the audit reads the event's day
        when = _defined(plain, doc) or _date(plain, doc, own)
        out += [when] if when else []
    return tuple(out)
