"""The one earlier place claim proposal sends the model beside a paragraph.

Claim proposal reads one paragraph at a time, so a claim could not give the day of "at 4:04 p.m.",
nor a row of a table, when it stands in an earlier paragraph. Before the call at most one place
there is chosen: the cited rows of a table or the sentences of a cited paragraph that the citing
words name, both picked here by code, or the dated sentence that gives the paragraph's day
(core/claims/days.py: a model names it and code checks it). The claim model may copy from the
place and nothing else (core/claims/extract.py checks each claim). A day written without its year
gets none: the same day elsewhere can be a birth date or a lease of another year, and 16 of 27 such
passages fooled the code that tried (unseen test of 2026-12-24).

A wrong place can become a wrong "Contradicted", so none is better than a doubtful one. With two
that could be meant, none is picked, and core/claims/pointers.py still shows the examiner where to
look.

This module only reads text. It never changes a claim, its type or a verdict.
"""

from __future__ import annotations

import re
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from itertools import pairwise
from typing import Literal

from core.claims import guard, pointers, written
from core.contracts import GovDocParagraph
from core.timeline import stated

PLACE_RULES_VERSION = "2.2.0"

Span = tuple[int, int]
DayKey = tuple[object, ...]


@dataclass(frozen=True)
class Place:
    kind: Literal["date", "row", "paragraph", "name", "record"]
    paragraph_id: str  # where it stands
    name: str  # "paragraph 5", "Table 1"
    spans: tuple[Span, ...]  # in that paragraph's whole text
    words: str  # the document's own, a line for each span: exactly what is sent
    day: str = ""  # the one date a claim may take from it, for a day (of a record: with `said`)
    said: str = ""  # for a name or a record: the paragraph's words that mean it (links.py)

    @property
    def parts(self) -> list[str]:
        """The words of each span, line breaks folded."""
        out, at = [], 0
        for s, e in self.spans:
            out.append(" ".join(self.words[at : at + e - s].split()))
            at += e - s + 1
        return out


# ---------------------------------------------------------------- days and times

_JOIN = r"(?:and|to|until|through|-|–)"
_CLOCK = re.compile(
    r"(?<![\d:./-])(?:"
    r"(?P<h>\d{1,2}):(?P<m>[0-5]\d)(?::[0-5]\d)?(?![\d:])(?:\s*(?P<ap>[ap])\.?\s?m\b\.?)?"
    r"|(?P<h2>\d{1,2})\s*(?P<ap2>[ap])\.?\s?m\b\.?"
    rf"|(?P<mil>[0-2]\d[0-5]\d)(?=\s+(?:hours|hrs)\b|\s+{_JOIN}\s+\d{{4}}\s+(?:hours|hrs)\b)"
    r"|\b(?P<word>noon|midnight)\b)",
    re.IGNORECASE,
)
_BARE_FIRST = re.compile(rf"(?<![\d:./-])\d{{1,2}}\s+{_JOIN}\s+(?=\d{{1,2}}(?::\d{{2}})?\s*[ap]\.?\s?m\b)", re.I)  # fmt: skip  # noqa: E501

_HOURS_SAID = re.compile(r"\s*(?:hours|hrs)\b", re.IGNORECASE)
_HALF_SAID = re.compile(  # "1:30 in the afternoon"
    r"\s+(?:in\s+the|that|the\s+same)\s+(?:(?P<a>morning)|afternoon|evening)\b", re.IGNORECASE
)


@dataclass(frozen=True)
class _Clock:
    at: int  # minutes of the day
    s: int
    e: int
    bare: bool = False  # "12:15", read as on a 24-hour clock


def _clocks(text: str) -> list[_Clock] | None:
    """Every time of day in the text, quoted words aside; None when one of them can be read two
    ways ("3:40" with no a.m. or p.m.)."""
    plain = pointers._NOT_A_CLOCK.sub(lambda m: " " * len(m.group(0)), _undated(text))
    found = list(_CLOCK.finditer(plain))
    halves = any(m.group("ap") or m.group("ap2") for m in found)
    out: list[_Clock] = []
    if _BARE_FIRST.search(plain):
        return None
    for i, m in enumerate(found):
        bare = False
        if m.group("word"):
            at = 12 * 60 if m.group("word").lower() == "noon" else 0
        elif m.group("mil"):
            if int(m.group("mil")) >= 2400:  # which day's midnight, or no hour at all
                return None
            at = int(m.group("mil")[:2]) * 60 + int(m.group("mil")[2:])
        else:
            h, half = int(m.group("h") or m.group("h2")), m.group("ap") or m.group("ap2")
            after = found[i + 1] if i + 1 < len(found) else None
            if half is None and after and after.group("ap"):  # "between 9:36 and 9:52 p.m."
                if re.fullmatch(rf"\s+{_JOIN}\s+", plain[m.end() : after.start()]):
                    half = after.group("ap")
            if half is None and m.group("h") and int(m.group("h")) <= 12:
                said = _HALF_SAID.match(plain, m.end())
                half = said and ("a" if said.group("a") else "p")
            if half is not None:
                if not 1 <= h <= 12:
                    return None
                h = h % 12 + (12 if half.lower() == "p" else 0)
            elif halves or len(m.group("h")) == 1 or h > 23:
                return None
            else:
                bare = h <= 12 and not _HOURS_SAID.match(plain, m.end())
            at = h * 60 + int(m.group("m") or 0)
        out.append(_Clock(at, m.start(), m.end(), bare))
    return out


@dataclass(frozen=True)
class _Day:
    key: DayKey
    s: int
    e: int


def _days(text: str) -> list[_Day]:
    """Every date the text writes outside quoted words; "March 20-23" and "March 5 and 7" are
    two."""
    return [
        _Day((d.month, d.day, d.year) if d.month else (text[d.s : d.e],), d.s, d.e)
        for d in stated.written_days(text)
    ]


def _same(a: DayKey, b: DayKey) -> bool:
    return a[:2] == b[:2] and (len(a) == 1 or None in (a[2], b[2]) or a[2] == b[2])


def _one(days: Sequence[_Day]) -> _Day | None:
    """The one day they all are, where it is written most fully; None for none or several."""
    best = max(days, key=lambda d: (d.key[-1] is not None, -d.s), default=None)
    return best if best and all(_same(best.key, d.key) for d in days) else None


def _undated(text: str) -> str:
    """The text with its quotes and dates blanked, same length."""
    out = list(pointers._unquoted(text))
    for d in _days(text):
        out[d.s : d.e] = " " * (d.e - d.s)
    return "".join(out)


# 'saved under the name "D." On Mar. 5, 2026': the quote's full stop ends the sentence too
_AFTER_QUOTE = re.compile(
    r"(?<=[.?!][\"”])\s+(?=(?:The|I|On|At|A|An|In|It|He|She|They|This|That|These|Those|There|No)\s)"
)


def _parts(text: str) -> list[Span]:
    from core.claims.limits import (
        _statements,  # noqa: PLC0415 - limits reads extract, which reads this
    )

    out = []
    for s, e in _statements(text):
        for m in _AFTER_QUOTE.finditer(text, s, e):
            out.append((s, m.start()))
            s = m.end()
        out.append((s, e))
    return out


def _statement(text: str, at: int) -> Span:
    return next((s, e) for s, e in _parts(text) if s <= at < e)


def _place(
    kind: Literal["date", "row", "paragraph", "name", "record"],
    p: GovDocParagraph,
    spans: Sequence[Span],
    name: str = "",
    day: str = "",
    said: str = "",
) -> Place:
    trimmed = []
    for s, e in sorted(set(spans)):
        part = p.text[s:e]
        s += len(part) - len(part.lstrip())
        trimmed.append((s, s + len(part.strip())))
    name = name or (f"paragraph {p.label}" if p.label else f"page {p.page}")
    words = "\n".join(p.text[s:e] for s, e in trimmed)
    return Place(kind, p.id, name, tuple(trimmed), words, " ".join(day.split()), said)


def _date_place(p: GovDocParagraph, span: Span, day: _Day) -> Place:
    return _place("date", p, [span], day=p.text[day.s : day.e])


# ---------------------------------------------------------------- records named by their words

_RECORD_AT = (
    r"\s+(?:hours\s+|hrs\s+)?(?:[\w-]+\s+){0,2}?"
    r"(?:messages?|texts?|imessages?|calls?|repl(?:y|ies)|e-?mails?|photographs?|photos?)\b"
)


def names_a_record_of(own: str, sentence: str) -> bool:
    """True when the paragraph names a record by the only time the sentence gives: "the 9:15 p.m.
    message"."""
    named = {c.at for c in _named_clocks(pointers._unquoted(own), _clocks(own) or [])}
    theirs = _clocks(sentence) or []
    return len(theirs) == 1 and theirs[0].at in named


def _named_clocks(plain: str, clocks: Sequence[_Clock]) -> list[_Clock]:
    """The times that name a record: "the 10:31 a.m. message"."""
    return [
        c
        for c in clocks
        if re.search(r"\bthe\s+$", plain[: c.s], re.IGNORECASE)
        and re.match(_RECORD_AT, plain[c.e :], re.IGNORECASE)
    ]


def _words_of(quote: str) -> str:
    return " ".join(quote.split()).strip(" .,;:!?\u2026").casefold()


def _has(words: str, text: str) -> bool:
    return bool(words) and bool(re.search(rf"(?<!\w){re.escape(words)}(?!\w)", text))


# ---------------------------------------------------------------- table rows


def _rows(own: GovDocParagraph, before: Sequence[GovDocParagraph]) -> Place | None:
    """The rows this paragraph cites, with the line of column names: every one of them, from the
    one earlier table of that name."""
    plain = pointers._unquoted(own.text)
    cited = list(pointers._ROWS.finditer(plain))
    names = {n for m in cited for n in pointers._TABLE.findall(m.group(0))}
    names = names or set(pointers._TABLE.findall(plain))
    if not cited or len(names) != 1:
        return None
    name = names.pop()
    opens = [
        i
        for i, p in enumerate(before)
        if p.label is None and re.match(rf"\s*Table\s+{name}\b", p.text, re.IGNORECASE)
    ]
    if len(opens) != 1:
        return None
    if any(not m.group("many") and re.search(r"\d\D+\d", m.group("n")) for m in cited):
        return None  # "row 5 - 7 minutes later": one row or three
    numbers = {n for m in cited for n in pointers._expand(m)}
    hits = [(p, rows) for p, rows in pointers.table_rows(before, opens[0]) if numbers & rows.keys()]
    if len(hits) != 1 or numbers - hits[0][1].keys():
        return None
    p, rows = hits[0]
    spans = [rows[n] for n in sorted(numbers)]
    spans[:0] = pointers.table_head(p, rows, before[opens[0]])
    return _place("row", p, spans, f"Table {name}")


# ---------------------------------------------------------------- a cited paragraph

_CUE = re.compile(
    r"(?:(?P<thing>(?<!\w)(?:the|an?|this|that)\s+(?:(?!the\s|an?\s)[^\s,;()]+\s+){1,6}?)"
    r"(?:(?:that\s+(?:is|was)\s+)?(?:described|quoted|mentioned|referenced|discussed|noted|listed"
    r"|reported|shown|identified|set\s+out)\s+)?(?:above\s+)?in|\bsee)\s+"
    r"(?P<what>paragraph|finding)\s+(?P<n>\d{1,3})(?!\w)"
    r"(?!\s*(?:,|and|through|to|-|–)\s*\d|\s+(?:of|in)\s)",
    re.IGNORECASE,
)
_PLAIN = frozenset("the a an this that same".split())


def _cited(own: GovDocParagraph, before: Sequence[GovDocParagraph]) -> Iterator[Place]:
    plain = pointers._unquoted(own.text)
    for m in _CUE.finditer(plain):
        hits = [p for p in before if p.label == m.group("n")]
        if len(hits) != 1:
            continue
        thing = m.group("thing")
        if thing is not None and not {w.casefold() for w in thing.split()} & guard.RECORD_WORDS:
            continue  # "the court order", "the stop": no record of the phone
        spans = _named_in(own, hits[0], m)
        if spans and not _joins_two_days(own, hits[0], spans):
            name = f"{m.group('what').lower()} {m.group('n')}"
            yield _place("paragraph", hits[0], spans, name)


def _joins_two_days(own: GovDocParagraph, cited: GovDocParagraph, spans: Sequence[Span]) -> bool:
    """True when the sentences give a time and no date, and the citing paragraph's own dates do
    not hold the cited paragraph's one day: the model could join that time to the wrong date."""
    sent = "\n".join(cited.text[s:e] for s, e in spans)
    mine, theirs = _days(own.text), _one(_days(cited.text))
    if not mine or _days(sent) or _clocks(sent) == []:
        return False
    return theirs is None or not any(_same(theirs.key, d.key) for d in mine)


def _named_in(own: GovDocParagraph, cited: GovDocParagraph, cue: re.Match[str]) -> list[Span]:
    """The cited paragraph's sentences that the citing sentence names: by quoted words of a
    message or by "the 10:31 a.m. message", each found in one sentence alone. With neither, the
    one sentence with the same quoted name, the same count, or the cited thing's own name."""
    s, e = _statement(own.text, cue.start("n"))
    plain = pointers._unquoted(own.text)
    parts = _parts(cited.text)
    theirs = _clocks(cited.text) or []
    said = [_words_of(q.text) for q in stated.quotes(own.text) if s <= q.start < e]
    held = [
        [_words_of(q.text) for q in stated.quotes(cited.text) if a <= q.start < b] for a, b in parts
    ]

    def only(hit: list[bool]) -> set[int]:
        return {hit.index(True)} if sum(hit) == 1 else set()

    found: set[int] = set()
    mine = [c for c in _clocks(own.text) or [] if s <= c.s < e]
    named = _named_clocks(plain, mine)
    for c in named:
        found |= only([any(a <= t.s < b and t.at == c.at for t in theirs) for a, b in parts])
    for q in said:
        found |= only([any(_has(q, h) and q != h for h in hs) for hs in held])
    thing = cue.group("thing")
    if found or named:
        return [parts[i] for i in found]
    found = set().union(*(only([q in hs for hs in held]) for q in said), set())
    if not found and thing is not None:
        counts = set(re.findall(r"(?<![\w.,-])\d{2,}(?![\w,-]|\.\d)", _no_values(own.text)[s:e]))
        rest = _no_values(cited.text)
        for n in counts:
            found |= only([_has(n, rest[a:b]) for a, b in parts])
        name = [w.strip("'’").casefold() for w in thing.split() if w.casefold() not in _PLAIN]
        if not found and len(name) >= 2 and not name[-1].endswith("s"):  # one record, by its name
            low = pointers._unquoted(cited.text).casefold()
            found = only([all(_has(w, low[a:b]) for w in name) for a, b in parts])
    return [parts[i] for i in found] if len(found) == 1 else []


def _no_values(text: str) -> str:
    """The text with quotes, dates, times and telephone numbers blanked: its counts are left."""
    out = _undated(text)
    blank = [(c.s, c.e) for c in _clocks(out) or []]
    blank += [m.span() for rx in (written._TEL, written._DATE) for m in rx.finditer(out)]
    for s, e in blank:
        out = out[:s] + " " * (e - s) + out[e:]
    return out


# ---------------------------------------------------------------- the one place


def pick(
    own: GovDocParagraph, doc: Sequence[GovDocParagraph], day: Place | None = None
) -> Place | None:
    """The one earlier place that gives what the paragraph leaves out, or None. `doc` is every
    whole paragraph in document order (core/claims/propose.load_paragraphs), `day` the dated
    sentence found for this paragraph (core/claims/days.py)."""
    doc = [p for p in doc if p.govdoc_id == own.govdoc_id and p.text.strip()]
    at = next((i for i, p in enumerate(doc) if p.id == own.id), 0)
    before = doc[:at]
    if not before:
        return None
    cited = list(dict.fromkeys(_cited(own, before)))
    rows = _rows(own, before)
    found = cited + ([rows] if rows else [])
    if not found:  # the words that cite a place come first
        found = [day] if day else []
    return found[0] if len(found) == 1 else None


def shown(found: Sequence[Place]) -> str:
    """What stands in the prompt's slot: each sentence once, after what it is there for."""
    heads: dict[tuple[str, str], list[str]] = {}
    for p in found:
        said = '"' + " ".join(p.said.split()).strip('"“”') + '"'
        if p.kind == "date":
            head = "the day"
        elif not p.said:
            head = p.name
        else:
            head = f"the day of {said}" if p.day else said
        heads.setdefault((p.paragraph_id, p.words), []).append(head)
    lines = (f"{', '.join(dict.fromkeys(h))}: {words}" for (_, words), h in heads.items())
    return "\n".join(line[:1].upper() + line[1:] for line in lines)


_CITED = re.compile(r"\b(?:\w+\s+in\s+)?(?:paragraphs?|findings?)\s+\d[\d,\sand-]*", re.IGNORECASE)
_PLAIN_WORDS = _PLAIN | frozenset(
    "those these my our his her their its i we he she they it on in at of to from by and or for "
    "with had have has was were is are been first second third last next later same".split()
)


def _names_it(said: str, text: str) -> bool:
    """True when the text holds every telling word of `said`, words around them aside: "the
    morning after I watched the net" in "the morning after the affiant watched the eel net"."""
    words = {w.casefold() for w in re.findall(r"[^\W\d_]+", _CITED.sub(" ", said))} - _PLAIN_WORDS
    theirs = {w.casefold() for w in re.findall(r"[^\W\d_]+", text)}
    return bool(words - guard.RECORD_WORDS) and words <= theirs


def _same_record(text: str, places: Sequence[Place]) -> bool:
    """True when the claim is about the record these sentences tell of: it writes the words
    that point to it, quotes the message, or gives its time."""
    words = "\n".join(p.words for p in places)
    said = {" ".join(p.said.split()).casefold() for p in places}
    folded = " ".join(text.split()).casefold()
    if any(s in folded or _names_it(s, folded) for s in said):
        return True
    held = [_words_of(q.text) for q in stated.quotes(words)]
    if any(_has(_words_of(q.text), h) for q in stated.quotes(text) for h in held):
        return True
    theirs = {c.at for c in _clocks(words) or []}
    return bool(theirs & {c.at for c in _clocks(text) or []})


_CHAIN = re.compile(r"(?<![\w.])\d{1,4}(?:(?:\s?[/\u2013-]\s?|\.)\d{1,4})+(?!\d)")
_CLOSED_UP = re.compile(r"(?<!\d)((?:19|20)\d\d)([01]\d)([0-3]\d)(?!\d)")  # "20261012"
_BY_NAME = re.compile(
    rf"(?<![\w.])(?:(\d{{1,2}})\s?[\u2013-]\s?)?(\d{{1,2}})[/ -]?({stated._MON})"
    r"(?:[/ -]?(\d{4}|\d{2}))?(?![^\W\d_]|\d)",
    re.IGNORECASE,
)


def _in_digits(text: str) -> set[DayKey]:
    """Every day that dates in digits may give, in any form: "5/7/2026", "10/12-14/2026", "5/7",
    "12OCT2026-14OCT2026", each with its year and without one. The month stands first unless there
    is no such month, or dots stand between them (then either may). Read wide: it only says what
    a claim did not make up."""
    out: set[DayKey] = set()

    def add(month: int, day: int, year: int | None) -> None:
        if 1 <= month <= 12 and 1 <= day <= 31:
            out.update({(month, day, year), (month, day, None)})

    for m in _CHAIN.finditer(text):
        ns = [int(n) for n in re.findall(r"\d+", m.group(0))][:40]  # no list of days is longer
        long = {n for n in ns if 1900 <= n < 2100}
        # "10.07.2026" is a day first in most places that write it so
        day_first = "." in m.group(0) or any(12 < a <= 31 and b <= 12 for a, b in pairwise(ns))
        for i, a in enumerate(ns):
            for j, b in enumerate(ns[i + 1 :], i + 1):
                for year in long | {2000 + n for n in ns[j + 1 : j + 2] if n < 100} or {None}:
                    add(a, b, year)
                    if day_first:
                        add(b, a, year)
    for m in _CLOSED_UP.finditer(text):
        add(int(m[2]), int(m[3]), int(m[1]))
    for m in _BY_NAME.finditer(text):
        year = int(m[4]) + (2000 if len(m[4]) == 2 else 0) if m[4] else None
        for day in filter(None, m.group(1, 2)):
            add(stated.MONTHS[m[3].lower()], int(day), year)
    return out


def stray_days(text: str, paragraph: str, found: Sequence[Place]) -> list[str]:
    """Each date the claim writes that it may not: not its paragraph's, not the one day a place was
    picked for, and not of a cited or linked record the claim is about."""
    given = [d.key for p in found if p.kind == "date" for d in _days(p.day)]
    for p in found:
        if p.kind in ("row", "paragraph"):
            given += [d.key for d in _days(p.words)]
            if p.kind == "row":
                return []  # its columns hold dates in any form
        elif p.kind == "record":
            if _same_record(text, [q for q in found if q.kind == "record" and q.said == p.said]):
                given += [d.key for d in _days(p.words)]
    # a date inside quoted words too: "told VANN that he would be there May 9, 2026". Given as the
    # record's own day it is marked (limits.lost_limits)
    words = re.sub(r"[\"“”]", " ", paragraph)
    digits = _in_digits(words)
    have = [d.key for d in _days(words)] + [k for k in digits if k[2] is not None]
    have = [
        k for k in have if len(k) == 1 or k[2] is not None or not any(_same(k, g) for g in given)
    ]
    # "5/7" gives a day and no year: a claim's year must stand in the paragraph or be given
    years = {int(y) for y in re.findall(r"(?<!\d)(?:19|20)\d\d(?!\d)", words)}
    years |= {k[2] for k in (*have, *given) if len(k) > 2 and isinstance(k[2], int)}
    short = [k for k in digits if k[2] is None]

    def written(k: DayKey) -> bool:
        if any(_same(k, h) for h in (*have, *given)):
            return True
        return any(_same(k, h) for h in short) and (k[-1] is None or k[-1] in years)

    return [text[d.s : d.e] for d in _days(text) if not written(d.key)]
