"""The time zone a government document states for all its times ("All dates and times in this
affidavit are in Coordinated Universal Time (UTC)."), read by code. No model is involved.

A claim that writes no zone beside its time was read in the phone's zone whatever the document
said, so a true claim from a document that keeps UTC came out Contradicted (find I5 of
2026-12-30). Overseer's ruling: read the zone the document writes, by a closed list of names and
forms; anything else that gives the document's times a zone means a dated claim is not tested,
never that it is read in the phone's zone.

`statements` finds every sentence that gives times a zone and says which it reads:
- read: the whole sentence is one of a few plain forms about this document's own times ("all
  times ... are in ZONE", "I converted all times to ZONE") and ZONE is on the closed list;
- not read: any other sentence that speaks of times and names a zone away from a clock time ("The
  report lists its timestamps in UTC", "Times are given in Pacific Time unless marked"), a zone
  not on the list, or an exception code does not read.
A zone right beside a clock time ("at 9:07 p.m. EST") says nothing of other times. Words in
quotation marks are a message's, not the document's.

`document_zone` settles a document: its one zone, None when it states none, or Unread when any
sentence is not read or two disagree. A zone the claim writes beside its own time always comes
first (core/audit/assumption_filler.py `written_zone`)."""

from __future__ import annotations

import re
import sqlite3
from collections.abc import Iterable
from dataclasses import dataclass
from functools import lru_cache

# How a document writes each zone on the closed list -> the name the filler's WRITTEN_ZONES and
# the timeline know it by. An abbreviation counts in capitals only.
_ABBR = r"(?-i:UTC|GMT|AKST|AKDT|HST|[ECMP][SD]T|[ECMP]T)"
_REGION = r"(?:eastern|central|mountain|pacific)"
_NAMED = (
    r"(?:coordinated\s+universal\s+time|universal\s+time,?\s+coordinated|greenwich\s+mean\s+time"
    rf"|{_REGION}(?:\s+(?:standard|daylight))?(?:\s+time)?)"
)
# "UTC+0", "UTC+00:00" are UTC; any other offset is no name on the list
_ZERO = r"(?-i:UTC|GMT)\s*[+\-\u2212\u00b1]\s*0{1,2}(?::?00)?(?!\d)"
_BOTH = r"(?-i:([ECMP])ST)\s*(?:/|or|and)\s*(?-i:([ECMP])DT)"
# a city's clock, as people write it: "Chicago time". The overseer chose these eight from the
# public time zone database (2026-12-30); any other place before "time" is not read. A capital
# "Time" that a name goes on from ("Chicago Time Deli") is no zone.
CITY_TIMES = {
    "new york time": "America/New_York",
    "chicago time": "America/Chicago",
    "denver time": "America/Denver",
    "los angeles time": "America/Los_Angeles",
    "phoenix time": "America/Phoenix",
    "detroit time": "America/Detroit",
    "anchorage time": "America/Anchorage",
    "honolulu time": "Pacific/Honolulu",
}
CITY_TIME = (
    r"(?-i:(?:New\s+York|Chicago|Denver|Los\s+Angeles|Phoenix|Detroit|Anchorage|Honolulu)"
    r"\s+(?:time\b|Time\b(?!\s+[A-Z][a-z])))"
)
_IANA = r"(?-i:America/(?:New_York|Chicago|Denver|Los_Angeles))"
_ONE_ZONE = rf"(?:{_ZERO}|{_BOTH}|{_IANA}|{CITY_TIME}|{_NAMED}|{_ABBR}\b)"
_ALSO = rf"(?:\s*[(\[]\s*(?:{_ZERO}|{_BOTH}|{_IANA}|{CITY_TIME}|{_NAMED}|{_ABBR})\s*[)\]])?"
_ZONE = rf"(?P<zone>{_ONE_ZONE}{_ALSO})(?:\s+(?:time\s+)?zone)?"

_DOC = (
    r"(?:affidavit|document|report|complaint|application|declaration|statement|warrant|"
    r"memorandum|narrative|indictment|filing|motion|summary)"
)
_TIMES = (
    r"(?:(?:dates?\s*(?:and|/|&)\s*)?times(?:\s*(?:and|/|&)\s*dates)?|dates?\s*(?:/|&|and)\s*time"
    r"|time[\s-]?stamps?|clock\s+times|times\s+of\s+day)"
)
_SAID = (
    r"(?:stated|listed|given|referenced|referred\s+to|described|shown|set\s+(?:forth|out)|reported"
    r"|used|mentioned|noted|cited|contained|provided|included|expressed|appearing|presented)"
)
# never "below" or "above": those are one table's or list's times, not the document's
_HERE = rf"(?:(?:in|throughout|within|of)\s+this\s+{_DOC}|herein)"
_UNLESS = r"unless\s+(?:otherwise\s+)?(?:noted|stated|indicated|specified|marked)(?:\s+otherwise)?"
# "Unless a time is marked UTC, ...": a zone the claim writes beside its time comes first anyway
_LEAD = (
    rf"(?:(?:please\s+)?note(?:\s+that)?\s*[:,]?\s+|{_UNLESS}\s*,\s+"
    rf"|unless\s+a\s+time\s+is\s+marked\s+{_ONE_ZONE}\s*,\s+"
    r"|for\s+(?:clarity|consistency|ease\s+of\s+reference|convenience)\s*,\s+)*"
)
# "all times", "the times in this affidavit", "times herein": all of them, or this document's
_SUBJECT = (
    rf"(?:all\s+(?:of\s+the\s+)?(?:{_TIMES}|dates)(?:\s+{_SAID})?(?:\s+{_HERE})?"
    rf"|(?:(?:the|any)\s+)?{_TIMES}(?:\s+{_SAID})?\s+{_HERE})"
)
_FROM = rf"(?:\s+from\s+{_ONE_ZONE}{_ALSO})?"  # "converted from UTC to Eastern Time"
_VERB = (
    r"(?:\s+(?:are|is|were|have\s+been|will\s+be)"
    r"(?:\s+(?:approximate|approximations)\s+and)?(?:\s+(?:all|also))?"
    rf"(?:\s+(?:converted{_FROM}|{_SAID}|recorded|displayed|written))?"
    r"(?:\s+(?:are\s+)?(?:in|to|as|on|using))?(?:\s+the)?)?"
)
# "Pacific time, the time the phones themselves kept": why, not an exception
_WHY = (
    r"(?:\s*,\s*the\s+(?:local\s+)?time\s+(?:zone\s+)?(?:that\s+)?the\s+(?:tele)?phones?"
    r"(?:\s+themselves|\s+itself)?\s+(?:kept|used|recorded|(?:was|were)\s+set\s+to))?"
)
_PLAIN = re.compile(
    rf"[\s(\[]*{_LEAD}{_SUBJECT}{_VERB}\s*:?\s+{_ZONE}{_WHY}(?:\s*,?\s+{_UNLESS})?[\s.;)\]]*",
    re.IGNORECASE,
)
_CONVERTED = re.compile(
    rf"[\s(\[]*{_LEAD}(?:I|your\s+affiant|the\s+affiant|affiant)\s+(?:have\s+|has\s+)?"
    rf"(?:converted|adjusted|changed)\s+{_SUBJECT}{_FROM}\s+(?:in)?to\s+{_ZONE}[\s.;)\]]*",
    re.IGNORECASE,
)
# "The time zone used in this affidavit is Central Time."
_ZONE_IS = re.compile(
    rf"[\s(\[]*{_LEAD}the\s+time\s+zone\s+(?:{_SAID}\s+)?(?:{_HERE}|for\s+this\s+{_DOC})\s+is"
    rf"\s+{_ZONE}{_WHY}[\s.;)\]]*",
    re.IGNORECASE,
)

# A sentence that may give the document's times a zone: it speaks of times in the plural (never
# "several times", "at all times"), or of this document's time zone, and names a zone that stands
# beside no clock time.
_COUNTED = (
    r"(?<!\bat\sall\s)(?<!\bat\s)(?<!\bmany\s)(?<!\bseveral\s)(?<!\bmultiple\s)(?<!\bnumerous\s)"
    r"(?<!\btwo\s)(?<!\bthree\s)(?<!\bfour\s)(?<!\bfive\s)(?<!\bsix\s)(?<!\bother\s)(?<!\d\s)"
    r"(?<!\bfew\s)(?<!\bseven\s)(?<!\beight\s)(?<!\bnine\s)(?<!\bten\s)(?<!\bdozens\sof\s)"
)
# other words for them: "all other times", "time references", "the time listed for each message",
# "calls are listed in UTC"
_OTHER_WORDS = (
    rf"(?<!\bat\s)all\s+other\s+{_TIMES}|time\s+(?:references|entries|values|notations|designations)"
    rf"|(?:each|every)\s+time\s+{_SAID}|time\s+{_SAID}\s+(?:\w+\s+)?(?:each|every|all|any)"
    r"|(?:calls|messages|texts|records|entries|events|communications)\s+(?:\w+\s+){0,4}?"
    rf"(?:(?:{_SAID}|recorded|displayed|logged|written|kept)\s+(?:in|to|as|using)|(?:are|were)\s+in)"
)
_SPEAKS = re.compile(
    rf"\b(?:{_COUNTED}{_TIMES}|{_OTHER_WORDS}|all\s+dates|time\s+zones?\s+(?:{_SAID}\s+)?(?:{_HERE}|for\s+this\s+{_DOC})"
    rf"|{_DOC}(?:'s|\u2019s)?\s+(?:uses|time\s+zone))\b",
    re.IGNORECASE,
)
_CLOCK = r"(?:[ap]\.?\s?m\.?|noon|midnight|\d{1,2}:\d{2}(?::\d{2})?|hours|hrs\.?)"
_OTHER = (
    r"(?-i:BST|IST|CET|CEST|EET|EEST|MSK|GST|PKT|SGT|HKT|PHT|JST|KST|AEST|AEDT|NZST|NZDT|AST|ADT"
    r"|NST|NDT|BRT)|zulu|universal\s+time"
    r"|(?:european|british|india|indian|china|japan|korea|atlantic|newfoundland|alaska|alaskan"
    r"|hawaii|hawaiian|arabian|gulf|moscow|israel|mexico|philippine|australian)"
    r"(?:\s+(?:standard|daylight|summer))?\s+time"
    r"|(?P<named>(?-i:(?!(?:Local|Phone|Device|The|This|That|Real|First|Last|Same)\b)[A-Z][a-z]+"
    r"(?:\s+[A-Z][a-z]+)?)\s+time(?!\w))"
    # an area of the public time zone database, never any two words ("Signal/Telegram")
    r"|(?-i:(?:Africa|America|Antarctica|Arctic|Asia|Atlantic|Australia|Canada|Etc|Europe|Indian"
    r"|Pacific|US)/[A-Z][A-Za-z_/]+)"
)
_NAMES_ZONE = re.compile(
    rf"(?<![\w'\u2019])(?P<z>(?-i:UTC|GMT)\s*[+\-\u2212]\s*\d{{1,2}}(?::?\d\d)?|{_NAMED}|{_ABBR}"
    rf"|{_OTHER})(?!\w)",
    re.IGNORECASE,
)
_LONE_REGION = re.compile(rf"{_REGION}(?:\s+(?:standard|daylight))?", re.IGNORECASE)
_AFTER_CLOCK = re.compile(rf"\b{_CLOCK}\s*,?\s*(?:in\s+)?[(\[]?\s*$", re.IGNORECASE)
_TO_A_ZONE = re.compile(
    r"\b(?:in|to|as|are|is|on|using|times?|stamps?|the)\s*[:,]?\s*[(\[]?\s*$", re.IGNORECASE
)
# Where "X Time" is a zone and not a name ("the Face Time calls", "Prime Time Pizza"): the words end
# there or a clause goes on, or the sentence opens with it ("London time is used for all times")
_ZONE_ENDS = re.compile(
    r"\s*(?:$|[.,;:)\]]|(?:zone|unless|except|and|or|but|as|because|since|which|when|where|while"
    r"|throughout|herein)\b)",
    re.IGNORECASE,
)
_ZONE_OPENS = re.compile(r"\s+(?:is|was)\s+(?:the|used|applied|given)\b", re.IGNORECASE)
_NAME_GOES_ON = re.compile(r"\s+(?:[A-Z][a-z]|district|part|side|region|coast|time\w)")
_QUOTED = re.compile(r"\"[^\"]*\"|\u201c[^\u201d]*\u201d")
# 'Coordinated Universal Time ("UTC")', '(hereinafter "UTC")': a short name, not quoted words
_SHORT_NAME = re.compile(
    rf"(?P<a>[(\[]\s*)(?P<b>(?:hereinafter|hereafter|or)?\s*[\"\u201c])(?P<n>{_ABBR})"
    r"(?P<c>[\"\u201d])(?P<d>\s*[)\]])"
)


@dataclass(frozen=True)
class Statement:
    """One sentence that gives times a zone."""

    sentence: str  # as the document writes it
    start: int  # where it stands in the paragraph's whole text
    end: int
    zone: str | None  # the zone, by its WRITTEN_ZONES name; None when code does not read it
    words: str  # the zone as the document writes it
    paragraph_id: str = ""


class Unread(ValueError):
    """The document gives its times a zone in words code does not read, or two zones."""

    def __init__(self, why: str, statement: Statement) -> None:
        super().__init__(why)
        self.statement = statement


def _name(words: str) -> str | None:
    """The WRITTEN_ZONES name for the zone words of a read form; None when they name two zones
    ("EST/PDT") or a short name in brackets says another ("Eastern Time (CST)", "Eastern Standard
    Time (EDT)")."""
    parts = [p for p in re.split(r"\s*[(\[]\s*|\s*[)\]]\s*", words) if p]
    names = [_one(p) for p in parts]
    first = names[0]
    if "/" in first:
        return None
    for other in names[1:]:
        if other == first or {first, other} == {"utc", "gmt"}:
            continue
        # "Eastern Time (EST)" and "EST (Eastern Time)" may mean the clock of the day or the
        # fixed offset, so neither is picked
        return None
    return first


def _one(words: str) -> str:
    w = " ".join(words.split())
    if re.fullmatch(_ZERO, w):
        return "utc"
    if w in _PLACES:
        return _PLACES[w]
    if (city := w.casefold()) in CITY_TIMES:
        return _PLACES.get(CITY_TIMES[city], city)  # one name for one clock
    both = re.fullmatch(_BOTH, w, re.IGNORECASE)
    if both is not None:
        a, b = both.group(1).upper(), both.group(2).upper()
        return _REGIONS[a] if a == b else f"{a}/{b}"
    low = w.casefold()
    if low.startswith(("coordinated", "universal")):
        return "utc"
    if low.startswith("greenwich"):
        return "gmt"
    if low[:2] in _LETTERS and len(low) == 2:
        return _REGIONS[low[0].upper()]
    if len(low) == 3 and low[1:] in ("st", "dt") and low[0].upper() in _REGIONS:
        return low
    if _LONE_REGION.match(low):
        kind = re.search(r"\b(standard|daylight)\b", low)
        if kind is not None:
            return low[0] + kind.group(1)[0] + "t"
        return f"{low.split()[0]} time"
    return low


_REGIONS = {"E": "eastern time", "C": "central time", "M": "mountain time", "P": "pacific time"}
_PLACES = {
    "America/New_York": "eastern time",
    "America/Chicago": "central time",
    "America/Denver": "mountain time",
    "America/Los_Angeles": "pacific time",
}
_LETTERS = frozenset(f"{x.lower()}t" for x in _REGIONS)


def unquoted(text: str) -> str:
    """The text with quoted words blanked, a quoted short name kept, offsets unchanged."""

    def keep(m: re.Match[str]) -> str:
        return (
            m.group("a") + " " * len(m.group("b")) + m.group("n")
            + " " * len(m.group("c")) + m.group("d")
        )  # fmt: skip

    return _QUOTED.sub(lambda m: " " * len(m.group(0)), _SHORT_NAME.sub(keep, text))


def _stray(sentence: str) -> str | None:
    """The first zone the sentence names away from a clock time, or None."""
    for m in _NAMES_ZONE.finditer(sentence):
        before = sentence[: m.start()]
        if _AFTER_CLOCK.search(before):
            continue
        # a region's word alone is a zone only where a zone would stand ("in Eastern"), never the
        # start of a name ("the Eastern District", "in Mountain View")
        if _LONE_REGION.fullmatch(m.group("z")) and (
            not _TO_A_ZONE.search(before) or _NAME_GOES_ON.match(sentence, m.end())
        ):
            continue
        if m.group("named") and not (
            _ZONE_ENDS.match(sentence, m.end())
            or (not before.strip(" ([") and _ZONE_OPENS.match(sentence, m.end()))
        ):
            continue
        if len(m.group("z")) == 2 and not _TO_A_ZONE.search(before):  # "MT" may be initials
            continue
        return m.group("z")
    return None


def statements(text: str) -> list[Statement]:
    """Every sentence of this text that gives times a zone, in order."""
    from core.timeline.stated import sentences

    out = []
    plain = unquoted(text)
    for a, b in sentences(text):
        said = plain[a:b]
        for form in (_PLAIN, _CONVERTED, _ZONE_IS):
            m = form.fullmatch(said)
            if m is not None:
                words = " ".join(m.group("zone").split())
                out.append(Statement(text[a:b].strip(), a, b, _name(words), words))
                break
        else:
            if _SPEAKS.search(said) and (z := _stray(said)) is not None:
                out.append(Statement(text[a:b].strip(), a, b, None, " ".join(z.split())))
    return out


def settle(found: Iterable[Statement]) -> Statement | None:
    """The one statement that gives the times their zone, None when there is none. Raises Unread
    when one is not read, or two name different zones."""
    first: Statement | None = None
    for s in found:
        if s.zone is None:
            raise Unread(f"it says \u201c{short(s.sentence)}\u201d, which code does not read", s)
        if first is not None and s.zone != first.zone and {s.zone, first.zone} != {"utc", "gmt"}:
            raise Unread(f"it gives them in {first.words} and in {s.words}", s)
        first = first or s
    return first


def short(sentence: str, most: int = 160) -> str:
    said = " ".join(sentence.split())
    return said if len(said) <= most else said[: most - 1].rsplit(" ", 1)[0] + "\u2026"


def by_document(conn: sqlite3.Connection) -> dict[str, list[Statement]]:
    """Government document id -> its statements, each with its paragraph's id."""
    from core.ingest.govdoc import whole_paragraphs

    out: dict[str, list[Statement]] = {}
    for p in whole_paragraphs(conn):
        for s in statements(p.text):
            said = Statement(s.sentence, s.start, s.end, s.zone, s.words, p.first.id)
            out.setdefault(p.first.govdoc_id, []).append(said)
    return out


def of_paragraph(conn: sqlite3.Connection, paragraph_id: str) -> Statement | None:
    """The one statement that gives the times of this paragraph's document their zone, or None.
    Raises Unread (see `settle`)."""
    row = conn.execute(
        "SELECT govdoc_id FROM govdoc_paragraphs WHERE id = ?", (paragraph_id,)
    ).fetchone()
    if row is None:
        return None
    texts = conn.execute(
        "SELECT group_concat(text, char(10)) FROM (SELECT para_no, text FROM govdoc_paragraphs"
        " WHERE govdoc_id = ? ORDER BY para_no, page, char_start, id) GROUP BY para_no",
        (row[0],),
    ).fetchall()
    return _settled(tuple(t for (t,) in texts))


@lru_cache(maxsize=16)
def _found(texts: tuple[str, ...]) -> tuple[Statement, ...]:
    return tuple(s for t in texts for s in statements(t))


def _settled(texts: tuple[str, ...]) -> Statement | None:
    return settle(_found(texts))
