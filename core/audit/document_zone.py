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
- not read: any other sentence that names a zone away from a clock time and speaks of time in any
  number, of the whole document, or of what is in that zone ("Every time in this affidavit is in
  UTC", "The report lists its timestamps in UTC", "They are in UTC"), a zone not on the list, or
  an exception code does not read. What a phone was set to is no such sentence.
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

# A sentence that names a zone away from a clock time gives the times a zone, in words that are not
# read, when it speaks of time in any number ("every time", "the time of each event", "time zone",
# "timestamp", "dates"), of the whole document ("UTC throughout", "this report uses UTC"), or says
# that something is in that zone ("they are in UTC", "Apple keeps its records in UTC"). The rule is
# the class, never a list of sentences: one passed over is read in the phone's zone (PR #419).
_TIME_WORD = re.compile(
    r"\b(?:(?P<one>time|hour)|times|time[\s-]?stamps?|time[\s-]?zones?"
    r"|(?<!@ )(?<!@ time )zones?|dates|hours|clocks?)\b(?!\s?-?\s?(?:zone|stamp))",
    re.IGNORECASE,
)
# "at that time", "the first time", "many times", "for some time": how often, how long or when
_NUMBER = (
    r"many|several|multiple|numerous|dozens\s+of|few|two|three|four|five|six|seven|eight|nine|ten"
    r"|\d+"
)
_IDLE_BEFORE = re.compile(
    rf"\b(?:{_NUMBER}|some|long|short|little|much|more|enough|spare|spent|real|full|part|from|in|on|of"
    r"|per|an)\s+$"
    r"|\bat\s+(?:(?:all|the|this|which|what|any|no|an?|certain|different|various|other|present"
    r"|relevant)\s+)*$"
    r"|\b(?:by|during|until|since|around)\s+(?:the|this)\s+$",
    re.IGNORECASE,
)
_ONE_BEFORE = re.compile(
    r"\b(?:first|second|third|last|next|same|one|that|half|past)\s+$", re.IGNORECASE
)
_OF_TIMES = re.compile(rf"\s+(?:{_SAID}|in\s+this\s+{_DOC}|herein)\b", re.IGNORECASE)
_WHOLE = re.compile(
    rf"\b(?:throughout|herein|(?:in|of|for)\s+this\s+{_DOC}|this\s+{_DOC}\s+uses?|I\s+use"
    rf"|{_UNLESS})\b"
    # "All UTC.": never a zone alone, which the line before may end in ("9:07 p.m." / "EDT.")
    r"|^\W*(?:(?:all|shown|listed|given|in|as|the)\s+)+@\W*$",
    re.IGNORECASE,
)
# the words right before a zone that say something is in it
_IS_IN = re.compile(
    r"\b(?:in|(?P<to>to|from)|into|as|on|use|used|uses|using|is|are|was|were)\s+(?P<the>the\s+)?"
    r"[(\[]?\s*$",
    re.IGNORECASE,
)
_CONVERTS = re.compile(r"\b(?:convert|adjust)", re.IGNORECASE)
_SET = re.compile(
    r"\b(?:set|moved|switched|changed)\s+(?:to|in|on|from)\s+(?:the\s+)?$", re.IGNORECASE
)
# "Raleigh is in the Eastern time zone.": where a place is, unless the sentence is about records
_ITS_ZONE = re.compile(r"\s+(?:time\s+)?zone\b", re.IGNORECASE)
_RECORDS = re.compile(
    r"\b(?:events?|calls?|messages?|texts?|communications?|records?|entry|entries|logs?|acts"
    r"|conduct|chats?|timeline|chart|table|list)\b",
    re.IGNORECASE,
)
_A_PHONE = r"(?:(?:cell(?:ular)?|mobile|smart|tele)?\s?phone|device|handset|tablet|computer|laptop)"
_PHONE_IS = re.compile(
    rf"\b{_A_PHONE}\s+(?:is|was|were|are|used|uses|kept|keeps|stayed|remained|had)\b", re.IGNORECASE
)
# "The phone's time zone was Eastern Time.": what one phone was set to, not the document's times
_PHONE_SET = re.compile(
    rf"[\s(\[]*(?:\w+\s+){{0,3}}?{_A_PHONE}(?:'s|\u2019s)?(?:\s+(?:internal\s+)?(?:clock|time(?:\s+zone)?))?"
    r"\s+(?:is|was|were|had\s+been)\s+(?:set\s+(?:to|in|on)\s+|kept\s+(?:in|on)\s+|in\s+)?(?:the\s+)?"
    r"@(?:\s+time)?(?:\s+zone)?[\s.;)\]]*",
    re.IGNORECASE,
)
# "Start Time", "Local time", "Face Time": a column, the phone's own time or an app, never a place
_NO_PLACE = (
    r"(?!(?:My|Our|Your|His|Her|Its|Their|From|At|In|On|For|To|By|With|Of|If|As|Since|Until|During"
    r"|While|After|Before|Some|One|Another|Much|Many|Long|Such|Clock|Local|Phone|Device|The|This"
    r"|That|Real|First|Last|Same|Each|Every|Any|All|No|What|When"
    r"|Start|End|Sent|Received|Created|Modified|Read|Delivered|Call|Message|Event|Date|Meeting|Entry"
    r"|Record|Total|Elapsed|Talk|Response|Arrival|Departure|Travel|Network|Connect|Server|Face|Screen"
    r"|Prime|Show|Spare|Full|Part|Run|Air|Game)\b)"
)
_CLOCK = r"(?:[ap]\.?\s?m\.?|noon|midnight|\d{1,2}:\d{2}(?::\d{2})?|\d\s*(?:hours|hrs\.?))"
_OTHER = (
    r"(?-i:BST|IST|CET|CEST|EET|EEST|MSK|GST|PKT|SGT|HKT|PHT|JST|KST|AEST|AEDT|NZST|NZDT|AST|ADT"
    r"|NST|NDT|BRT)|zulu|universal\s+time"
    r"|(?:european|british|india|indian|china|japan|korea|atlantic|newfoundland|alaska|alaskan"
    r"|hawaii|hawaiian|arabian|gulf|moscow|israel|mexico|philippine|australian)"
    r"(?:\s+(?:standard|daylight|summer))?\s+time"
    rf"|(?P<named>(?-i:{_NO_PLACE}[A-Z][a-z]+(?:\s+{_NO_PLACE}[A-Z][a-z]+)?)\s+time(?!\w))"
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
# beside a clock time: "9:07 p.m. EST", "9:07 p.m. on June 2, 2026 (EST)"
_AFTER_CLOCK = re.compile(
    rf"\b{_CLOCK}\s*,?\s*(?:(?:on\s+)?(?:[a-z]+day,?\s+)?[a-z]{{3,9}}\.?\s+\d{{1,2}}(?:,?\s+\d{{4}})?"
    r"\s*,?\s*)?(?:in\s+)?[(\[]?\s*$",
    re.IGNORECASE,
)
_TO_A_ZONE = re.compile(
    r"(?:\b(?:in|to|into|from|as|are|is|was|were|on|using|used?|uses|means?|follows?"
    r"|assume|always|only|all|times?|stamps?|the"
    r"|zone)\s*[:,]?|[(\[])\s*[(\[]?\s*$",
    re.IGNORECASE,
)
# Where "X Time" is a zone and not a name ("the Relay Time calls"): the words end there or go on
# with a small word, never with a noun
_ZONE_ENDS = re.compile(
    r"\s*(?:$|[.,;:)\]\-\u2013\u2014]|(?-i:zone|unless|except|and|or|but|so|if|than|then|not|rather"
    r"|instead|as|because|since|which|that|when|where|while|throughout|herein|here|only|always|also|too"
    r"|for|in|on|at|by|to|from|with|before|after|is|was|are|were|applies|applied|the|a|an|this|each"
    r"|every|any|all|no|I|we|it|they)\b)",
    re.IGNORECASE,
)
# "Eastern is the zone for each time": a region's word that opens the sentence
_ZONE_OPENS = re.compile(r"\s+(?:is|was)\s+(?:the|used|applied|given|meant)\b", re.IGNORECASE)
_IS_USED = re.compile(r"\s+(?:is|was)\s+(?:used|applied|meant)\b", re.IGNORECASE)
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


def _strays(sentence: str, lead: str = "") -> list[re.Match[str]]:
    """Every zone the sentence names away from a clock time. `lead` is the text right before it: a
    sentence can break after "9:07 p.m." and leave "EDT." to the next."""
    out = []
    for m in _NAMES_ZONE.finditer(sentence):
        before = sentence[: m.start()]
        opens = _IS_USED.match(sentence, m.end()) or (
            not before.strip(" ([") and _ZONE_OPENS.match(sentence, m.end())
        )
        if _AFTER_CLOCK.search(lead + before):
            continue
        # a region's word alone is a zone only where a zone would stand ("in Eastern"), never the
        # start of a name ("the Eastern District", "in Mountain View")
        if _LONE_REGION.fullmatch(m.group("z")) and (
            not (opens or _TO_A_ZONE.search(before)) or _NAME_GOES_ON.match(sentence, m.end())
        ):
            continue
        if m.group("named") and not _ZONE_ENDS.match(sentence, m.end()):
            continue
        # "MT" may be initials
        if len(m.group("z")) == 2 and not (opens or _TO_A_ZONE.search(before)):
            continue
        out.append(m)
    return out


def _gives_a_zone(sentence: str, lead: str = "") -> str | None:
    """The zone a sentence that is none of the plain forms gives the document's times, or None when
    it names none, or names one and says nothing of times."""
    zones = _strays(sentence, lead)
    if not zones:
        return None
    first = zones[0].group("z")
    # the zones' own "Time" is no word for the document's times
    away = {z.start() for z in zones}
    rest = _NAMES_ZONE.sub(lambda m: "@" if m.start() in away else m.group(0), sentence)
    rest = " ".join(rest.split())
    if _PHONE_SET.fullmatch(rest):
        return None
    for w in _TIME_WORD.finditer(rest):
        before = rest[: w.start()]
        idle = _IDLE_BEFORE.search(before) or (w["one"] and _ONE_BEFORE.search(before))
        if not idle or _OF_TIMES.match(rest, w.end()):
            return first
    if _WHOLE.search(rest):
        return first
    for m in zones:
        before = sentence[: m.start()]
        # "They are in UTC."; never "the phone was in ...", initials or a name
        if _SET.search(before) or _PHONE_IS.search(before):
            continue
        records = _RECORDS.search(rest) is not None
        sure = not (m["named"] or len(m["z"]) == 2 or _LONE_REGION.fullmatch(m["z"]))
        if sure and records:  # "The chats were exported with UTC offsets."
            return first
        said = _IS_IN.search(before)
        if said is None or (said["the"] and _ITS_ZONE.match(sentence, m.end()) and not records):
            continue
        # "The entries were made in ET."; "DIAZ sent messages to PT" may name a person
        person = len(m["z"]) == 2 and said["to"] and not _CONVERTS.search(rest)
        if sure or (records and not person):
            return first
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
            if (z := _gives_a_zone(said, plain[max(0, a - 60) : a])) is not None:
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
