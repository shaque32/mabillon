"""The one earlier place claim proposal sends the model beside a paragraph, when code is certain.

Claim proposal reads one paragraph at a time, so a claim could not give the day of "at 4:04 p.m.",
nor a row of a table, when it stands in an earlier paragraph. Before the call, code picks at most
one place there, from the paragraph's own words: a dated sentence, the cited rows of a table, or
the sentences of a cited paragraph that the citing words name. The model may copy from it and
nothing else (core/claims/extract.py checks each claim).

A wrong date can become a wrong "Contradicted", so no place is better than a doubtful one. With
two that could be meant, none is picked, and core/claims/pointers.py still shows the examiner
where to look. A day is picked only when
- the paragraph just before is about one day, and this one's times go on from it within an hour,
  or it opens with "later that evening" and later times;
- it names a record of one earlier paragraph by its quoted words or exact times; or
- it is "on the day of the SEARCH", and one sentence defines the SEARCH and opens with its date.
Never when the paragraph has its own date, or any other word for a day ("the next morning", "two
days later", "that Friday", "on the 5th", "the day of the robbery"); never for the night of an
event, which has two dates.

This module only reads text. It never changes a claim, its type or a verdict.
"""

from __future__ import annotations

import re
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from typing import Literal

from core.claims import guard, pointers, written
from core.claims.limits import _statements
from core.contracts import GovDocParagraph
from core.timeline import stated

PLACE_RULES_VERSION = "1.0.0"

Span = tuple[int, int]
DayKey = tuple[object, ...]


@dataclass(frozen=True)
class Place:
    kind: Literal["date", "row", "paragraph"]
    paragraph_id: str  # where it stands
    name: str  # "paragraph 5", "Table 1"
    spans: tuple[Span, ...]  # in that paragraph's whole text
    words: str  # the document's own, a line for each span: exactly what is sent
    day: str = ""  # for a date: the one date a claim may take from it

    @property
    def parts(self) -> list[str]:
        """The words of each span, line breaks folded."""
        out, at = [], 0
        for s, e in self.spans:
            out.append(" ".join(self.words[at : at + e - s].split()))
            at += e - s + 1
        return out


# ---------------------------------------------------------------- days and times

_HEDGED = re.compile(
    r"\b(?:before|after|since|until|through|from|by|prior\s+to|about|around|approximately|than)\s+"
    r"(?:the\s+(?:day|night|evening|morning)\s+of\s+)?$",
    re.IGNORECASE,
)
# "that evening" is the day the account is on; any other word for a day, a week or a month, and any
# word for a habit, may name another one, so with it no day is picked
_THAT_DAY = re.compile(
    r"\b(?:(?:that|this|the)\s+same|that)\s+(?:day|night|morning|evening|afternoon)\b",
    re.IGNORECASE,
)
_DAY_WORD = re.compile(
    r"\b(?:days?|dates?|dated|nights?|mornings?|evenings?|afternoons?|weekends?|weeks?|months?|years?"
    r"|(?:mon|tues|wednes|thurs|fri|satur|sun)days?|tomorrow|yesterday|today|tonight|overnight"
    r"|(?:past|after)\s+midnight|eve|christmas|thanksgiving|easter|halloween|holidays?|juneteenth"
    r"|ramadan|passover|hanukkah|usually|typically|generally|regularly|routinely|often|always"
    r"|daily|nightly|weekly|\d{1,2}(?:st|nd|rd|th))\b"
    r"|(?<![\w/])\d{1,2}/\d{1,2}(?![\w/])",  # "on 3/9"
    re.IGNORECASE,
)
_MONTH = re.compile(
    r"\b(?:January|February|March|April|May|June|July|August|September|October|November|December)\b"
)
_HAPPENING = (
    r"(?:purchase|buy|sale|meeting|robbery|burglary|theft|shooting|incident|occasion|delivery"
    r"|transaction|search|stop|visit|assault|attack|trip|interview)s?\b"
)
# "during the second purchase, at 4:04 p.m.": what happened then may have been on another day
_ANOTHER = re.compile(
    rf"\b(?:(?:first|second|third|fourth|fifth|another|earlier|prior|previous|later|separate|other"
    rf"|next|final|last)\s+(?:\w+\s+){{0,2}}|(?:during|at\s+the\s+time\s+of)\s+"
    rf"(?:the|an?|his|her|their|this|that)\s+(?:\w+\s+){{0,3}}){_HAPPENING}",
    re.IGNORECASE,
)
# a day the case was worked on, not a day the records are about
_CASEWORK = re.compile(
    r"\b(?:extracted|examined|downloaded|imaged|reviewed|issued|signed|obtained|produced|applied"
    r"|interviewed|seized|backup|backed\s+up)\b",
    re.IGNORECASE,
)
_ZONE = re.compile(r"\b(?:UTC|GMT|Zulu)\b", re.IGNORECASE)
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
RUNS_ON_MINUTES = 60


@dataclass(frozen=True)
class _Clock:
    at: int  # minutes of the day
    s: int
    e: int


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
        if m.group("word"):
            at = 12 * 60 if m.group("word").lower() == "noon" else 0
        elif m.group("mil"):
            at = int(m.group("mil")[:2]) * 60 + int(m.group("mil")[2:])
        else:
            h, half = int(m.group("h") or m.group("h2")), m.group("ap") or m.group("ap2")
            after = found[i + 1] if i + 1 < len(found) else None
            if half is None and after and after.group("ap"):  # "between 9:36 and 9:52 p.m."
                if re.fullmatch(rf"\s+{_JOIN}\s+", plain[m.end() : after.start()]):
                    half = after.group("ap")
            if half is not None:
                if not 1 <= h <= 12:
                    return None
                h = h % 12 + (12 if half.lower() == "p" else 0)
            elif halves or len(m.group("h")) == 1 or h > 23:
                return None
            at = h * 60 + int(m.group("m") or 0)
        out.append(_Clock(at, m.start(), m.end()))
    return out


@dataclass(frozen=True)
class _Day:
    key: DayKey
    s: int
    e: int


def _days(text: str) -> list[_Day]:
    """Every date the text writes outside quoted words; "March 20-23" is two."""
    quoted = [(q.start, q.end) for q in stated.quotes(text)]
    found = stated._named_dates(text, quoted) + stated._numeric_dates(text, quoted)
    out = []
    for d in stated._drop_overlaps(sorted(found, key=lambda d: d.s)):
        for n in (d.day, d.day2) if d.day2 else (d.day,):
            key = (text[d.s : d.e],) if d.problem else (d.month, n, d.year)
            out.append(_Day(key, d.s, d.e))
    return out


def _same(a: DayKey, b: DayKey) -> bool:
    return a[:2] == b[:2] and (len(a) == 1 or None in (a[2], b[2]) or a[2] == b[2])


def _one(days: Sequence[_Day]) -> _Day | None:
    """The one day they all are, where it is written most fully; None for none or several."""
    best = max(days, key=lambda d: (d.key[-1] is not None, -d.s), default=None)
    return best if best and all(_same(best.key, d.key) for d in days) else None


def _hedged(text: str, day: _Day) -> bool:
    return _HEDGED.search(text[max(0, day.s - 40) : day.s]) is not None


def _undated(text: str) -> str:
    """The text with its quotes and dates blanked, same length."""
    out = list(pointers._unquoted(text))
    for d in _days(text):
        out[d.s : d.e] = " " * (d.e - d.s)
    return "".join(out)


def _moves(text: str) -> bool:
    """True when some words may name another day than the dates the text writes."""
    plain = _THAT_DAY.sub(" ", _undated(text))
    return any(rx.search(plain) for rx in (_DAY_WORD, _MONTH, _ANOTHER))


# 'saved under the name "D." On Mar. 5, 2026': the quote's full stop ends the sentence too
_AFTER_QUOTE = re.compile(
    r"(?<=[.?!][\"”])\s+(?=(?:The|I|On|At|A|An|In|It|He|She|They|This|That|These|Those|There|No)\s)"
)


def _parts(text: str) -> list[Span]:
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
    kind: Literal["date", "row", "paragraph"],
    p: GovDocParagraph,
    spans: Sequence[Span],
    name: str = "",
    day: str = "",
) -> Place:
    trimmed = []
    for s, e in sorted(set(spans)):
        part = p.text[s:e]
        s += len(part) - len(part.lstrip())
        trimmed.append((s, s + len(part.strip())))
    name = name or (f"paragraph {p.label}" if p.label else f"page {p.page}")
    words = "\n".join(p.text[s:e] for s, e in trimmed)
    return Place(kind, p.id, name, tuple(trimmed), words, " ".join(day.split()))


@dataclass(frozen=True)
class _DayOf:
    """A paragraph about one day: the sentence that says so with a time, and its times."""

    span: Span
    day: _Day
    first: int  # that sentence's first time
    low: int  # the paragraph's earliest and latest
    high: int


def _day_of(p: GovDocParagraph) -> _DayOf | None:
    plain = pointers._unquoted(p.text)
    days = _days(p.text)
    day = _one(days)
    clocks = _clocks(p.text)
    if day is None or not clocks or _ZONE.search(plain) or _moves(p.text):
        return None
    if any(_hedged(p.text, d) for d in days):
        return None
    s, e = _statement(p.text, day.s)
    in_it = [c.at for c in clocks if s <= c.s < e]
    if not in_it or e - s > pointers.MAX_WORDS or _CASEWORK.search(plain[s:e]):
        return None
    return _DayOf((s, e), day, in_it[0], min(c.at for c in clocks), max(c.at for c in clocks))


def _date_place(p: GovDocParagraph, span: Span, day: _Day) -> Place:
    return _place("date", p, [span], day=p.text[day.s : day.e])


# ---------------------------------------------------------------- the four ways to a day

_OPENS_BACK = re.compile(
    r"^\W*(?:\d{1,3}[.)]\s+)?later\s+(?:on\s+)?(?:that|the\s+same)\s+(?:same\s+)?"
    r"(?:day|night|morning|evening|afternoon)\b",
    re.IGNORECASE,
)


def _runs_on(own: GovDocParagraph, last: GovDocParagraph) -> Place | None:
    """The day of the paragraph just before, when this one goes on from it."""
    clocks = _clocks(own.text)
    of = _day_of(last)
    if of is None or not clocks:
        return None
    mine = _days(own.text)
    if _OPENS_BACK.match(own.text):
        opens = [c.at for c in clocks if c.s < _opening_end(own.text)]
        on = bool(opens) and min(opens) >= of.high and min(c.at for c in clocks) >= of.low
        on &= all(_same(of.day.key, d.key) for d in mine)
    else:
        on = not mine and 0 <= min(c.at for c in clocks) - of.high <= RUNS_ON_MINUTES
    return _date_place(last, of.span, of.day) if on else None


def _opening_end(text: str) -> int:
    """Where the paragraph's first sentence ends, its printed number aside."""
    return next((e for s, e in _parts(text) if re.search(r"[^\W\d]", text[s:e])), len(text))


_RECORD_AT = (
    r"\s+(?:hours\s+|hrs\s+)?(?:[\w-]+\s+){0,2}?"
    r"(?:messages?|texts?|imessages?|calls?|repl(?:y|ies)|e-?mails?|photographs?|photos?)\b"
)


def _named_clocks(plain: str, clocks: Sequence[_Clock]) -> list[_Clock]:
    """The times that name a record: "the 10:31 a.m. message"."""
    return [
        c
        for c in clocks
        if re.search(r"\bthe\s+$", plain[: c.s], re.IGNORECASE)
        and re.match(_RECORD_AT, plain[c.e :], re.IGNORECASE)
    ]


def _pairs(plain: str, clocks: Sequence[_Clock]) -> dict[tuple[int, int], int]:
    """Each "from 20:31 to 20:44" and where it ends. Round hours come back on other days, so one
    of the two must be an odd minute."""
    return {
        (a.at, b.at): b.e
        for a, b in zip(clocks, clocks[1:], strict=False)
        if re.fullmatch(rf"\s*(?:hours\s+)?{_JOIN}\s*", plain[a.e : b.s], re.IGNORECASE)
        and (a.at % 5 or b.at % 5)
    }


def _words_of(quote: str) -> str:
    return " ".join(quote.split()).strip(" .,;:!?\u2026").casefold()


def _has(words: str, text: str) -> bool:
    return bool(words) and bool(re.search(rf"(?<!\w){re.escape(words)}(?!\w)", text))


def _by_record(own: GovDocParagraph, before: Sequence[GovDocParagraph]) -> Place | None:
    """The day of a record this paragraph names by its words or its exact times, when one earlier
    paragraph alone holds it."""
    plain = pointers._unquoted(own.text)
    clocks = _clocks(own.text)
    if not clocks:  # the same words can be sent again on another day
        return None
    quotes = [w for q in stated.quotes(own.text) if len((w := _words_of(q.text)).split()) >= 3]
    named = {c.at for c in _named_clocks(plain, clocks)}
    pairs = _pairs(plain, clocks)
    keys: dict[object, list[Place | None]] = {k: [] for k in (*quotes, *named, *pairs)}
    for p in before:
        theirs = pointers._unquoted(p.text)
        have = _clocks(_UTC_ASIDE.sub(lambda m: " " * len(m.group(0)), p.text)) or []
        known = {c.at for c in have} >= {c.at for c in clocks}  # no time of another day besides
        held = [(q.start, _words_of(q.text)) for q in stated.quotes(p.text)]
        for q in quotes:
            at = next((s for s, t in held if _has(q, t)), None)
            if at is not None:
                keys[q].append(_dated_at(p, at, have) if known else None)
        for c in named:
            at = next((h.s for h in have if h.at == c), None)
            if at is not None:
                keys[c].append(_dated_at(p, at, have) if known else None)
        for pair, end in _pairs(theirs, have).items():
            if pair in pairs:
                keys[pair].append(_dated_at(p, end - 1, have, end) if known else None)
    if any(len(hits) > 1 for hits in keys.values()):
        return None
    found = {hits[0] for hits in keys.values() if hits and hits[0]}
    return found.pop() if len(found) == 1 else None


_UTC_ASIDE = re.compile(r"\([^()]*\b(?:UTC|GMT)\b[^()]*\)")


def _dated_at(
    p: GovDocParagraph, at: int, clocks: Sequence[_Clock], pair_end: int | None = None
) -> Place | None:
    """The day of the record that stands at `at` in the paragraph: its sentence's one date, or,
    with none there, the day the whole paragraph is about."""
    s, e = _statement(p.text, at)
    here = [d for d in _days(p.text) if s <= d.s < e]
    if pair_end is not None:  # "from 20:31 to 20:44 on May 4, 2026 (01:31 UTC on May 5, 2026)"
        joined = r"\s*(?:hours\s*)?,?\s*on\s+"
        tied = [d for d in here if re.fullmatch(joined, p.text[pair_end : d.s], re.IGNORECASE)]
        here = tied or here
    if here:
        day = _one(here)
        ok = day and not _hedged(p.text, day) and not _moves(p.text[s:e])
        return _date_place(p, (s, e), day) if day and ok else None
    of = _day_of(p)
    mine = [c.at for c in clocks if s <= c.s < e]
    if of is None or not mine or of.span[0] > s or min(mine) < of.first:
        return None
    return _date_place(p, of.span, of.day)


_DAY_OF = re.compile(
    r"\b[Oo]n\s+the\s+(?:day|date|morning|afternoon)\s+of\s+the\s+"
    r"(?P<label>[A-Z][A-Z0-9'’&-]*(?:\s+[A-Z][A-Z0-9'’&-]*)*)(?=\s*[,.;]|\s*$)"
)  # fmt: skip
_OPENS_DATED = re.compile(
    r"^\W*(?:\d{1,3}[.)]\s+)?(?:On|At\s+[^,;]{1,40}?\s+on)\s+(?:the\s+(?:morning|afternoon)\s+of\s+)?$"
)


def _by_event(own: GovDocParagraph, before: Sequence[GovDocParagraph]) -> Place | None:
    """The date of the defined event whose day this paragraph gives as its own."""
    plain = pointers._unquoted(own.text)
    named = list(_DAY_OF.finditer(plain))
    labels = {" ".join(m.group("label").split()) for m in named}
    if len(labels) != 1 or _moves(_DAY_OF.sub(" ", plain)):
        return None
    label = labels.pop()
    defined = [
        (p, m.start())
        for p in before
        for m in pointers._LABEL.finditer(p.text)
        if " ".join(m.group(1).split()) == label
    ]
    if len(defined) != 1:
        return None
    p, at = defined[0]
    s, e = _statement(p.text, at)
    days = [d for d in _days(p.text) if s <= d.s < e]
    day = _one(days)
    if day is None or not _OPENS_DATED.match(p.text[s : days[0].s]) or _moves(p.text[s:e]):
        return None
    return _date_place(p, (s, e), day)


def _date(own: GovDocParagraph, before: Sequence[GovDocParagraph]) -> Place | None:
    """The day of a paragraph that gives none itself."""
    own_day = pointers._dated(own.text)
    if not before or (own_day and not _OPENS_BACK.match(own.text)):
        return None
    if not own_day and (got := _by_event(own, before)):
        return got
    if _moves(own.text) or _ZONE.search(pointers._unquoted(own.text)):
        return None
    last = before[-1]
    # a heading, a footnote or a table breaks the account off
    follows = (last.label and own.label) or not any(p.label for p in (*before, own))
    found = {
        _runs_on(own, last) if follows else None,
        None if own_day else _by_record(own, before),
    } - {None}
    return found.pop() if len(found) == 1 else None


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
    table = [before[opens[0]]]
    for p in before[opens[0] + 1 :]:
        if p.label is not None or re.match(r"\s*Table\s", p.text):
            break
        table.append(p)
    found: list[tuple[GovDocParagraph, Span]] = []
    for n in sorted({n for m in cited for n in pointers._expand(m.group("n"))}):
        hits = [
            (p, m.span())
            for p in table
            for m in re.finditer(rf"^[ \t]*{n}(?:[.)]?[ \t]).*$", p.text, re.MULTILINE)
        ]
        if len(hits) != 1:
            return None
        found += hits
    p = found[0][0]
    if any(q is not p for q, _ in found):
        return None
    head = re.match(r"[^\n]*", p.text)
    spans = [span for _, span in found]
    if head and not re.match(r"\s*\d", head.group(0)):
        spans.insert(0, head.span())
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


def pick(own: GovDocParagraph, doc: Sequence[GovDocParagraph]) -> Place | None:
    """The one earlier place that gives what the paragraph leaves out, or None. `doc` is every
    whole paragraph in document order (core/claims/propose.load_paragraphs)."""
    doc = [p for p in doc if p.govdoc_id == own.govdoc_id and p.text.strip()]
    at = next((i for i, p in enumerate(doc) if p.id == own.id), 0)
    before = doc[:at]
    if not before:
        return None
    cited = list(dict.fromkeys(_cited(own, before)))
    rows = _rows(own, before)
    found = cited + ([rows] if rows else [])
    if not cited and (when := _date(own, before)):
        found.append(when)
    return found[0] if len(found) == 1 else None


def stray_days(text: str, paragraph: str, place: Place) -> list[str]:
    """Each date the claim writes that is neither its paragraph's nor the one day the place was
    picked for."""
    if place.kind != "date":
        return []
    have = [d.key for d in (*_days(paragraph), *_days(place.day))]
    return [text[d.s : d.e] for d in _days(text) if not any(_same(d.key, k) for k in have)]
