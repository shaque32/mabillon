"""Find a quoted exhibit message in the extraction, and verify every match by code.

No model takes part. For one excerpt (one quoted message from the exhibit):

1. Cores. The excerpt as pasted, then, if that finds nothing, the text after a label the
   exhibit printed in front of the message ("3/12/2026 4:15 PM PETROV: ..."), then each of those
   without a closing period, comma or other sentence mark. A label may also be the line or lines
   above the message, when they hold only a time or date and a name ("Petrov 8:03 PM"). Last, the
   same without a time printed after the message ("... by friday 8:03 PM"), which counts only
   where the phone's message ends too. Wrapping quotation marks and leading or
   trailing ellipses are set aside. A core found after a label must still be at least two words.
2. Methods, in order: exact (character for character), tolerant, then transliteration
   (core/restore/fold.py). The first core and method that finds anything decides the excerpt.
3. An ellipsis inside a core means the exhibit left words out. Each piece must be found, in order,
   in the same message; the words between the pieces are what the exhibit omitted.
4. Every match is re-verified from the stored message body before it is returned: the paired
   spans are compared again under the method's own rule, they must start and end on word
   boundaries, and a transliteration match needs one side written in Cyrillic. A match that fails
   is dropped and counted, never shown.

Message bodies are the only text searched. Translations, attachments, call logs, contacts and
images are not.
"""

from __future__ import annotations

import re
import sqlite3
import unicodedata
from bisect import bisect_left
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from functools import lru_cache, partial
from itertools import islice, pairwise
from typing import NamedTuple

from core import encryption
from core.contracts import MatchMethod, SourceRef
from core.enrich.records import TEXTS_APART
from core.restore.fold import (
    QUOTE_MARKS,
    Level,
    even_variants,
    fold,
    folded_text,
    has_cyrillic,
    plain_form,
)

# 1.1.0: a name and time printed on the lines above a message, and a time printed after it, are
# set aside like a label in front of it.
# 1.1.1: a record that writes two texts is stored with both (TEXTS_APART), and each is searched on
# its own.
# 1.2.0: words that cut a number of the message short are not found: "need 2" in "need 2.5",
# "6 kilos" in "5-6 kilos". Nor are the words after a colon or dash alone, where a message holds the
# whole line but for a number.
# 1.3.0: nor are words that cut a word short at its apostrophe ("I can" in "I can't") or a number
# written as words ("two" in "two hundred").
MATCHER_VERSION = "1.3.0"
MAX_MATCHES = 25  # per excerpt; more than this and the text is too common to place
LABEL_SCAN = 120  # a printed label (time, sender) is looked for in this many leading characters

METHODS = (MatchMethod.EXACT, MatchMethod.TOLERANT, MatchMethod.TRANSLITERATION)
_LEVELS: tuple[Level, ...] = ("tolerant", "transliteration")
_LEVEL = {MatchMethod.TOLERANT: "tolerant", MatchMethod.TRANSLITERATION: "transliteration"}

# the point of ".5" is the number's: "got it... .5 grams"
ELLIPSIS_RE = re.compile(r"\[\s*(?:…|\.\s?\.\s?\.)\s*\]|…|\.(?:\.|\s\.(?!\d)){2,}")
LABEL_END_RE = re.compile(r"[:\]\)>|]\s+|\s[-–—]\s+")
# behind a list's number, also "1. ", but not "1... "
_LIST_MARK_RE = re.compile(rf"{LABEL_END_RE.pattern}|(?<!\.)\.\s+")
WORD_RE = re.compile(r"[^\W_]+", re.UNICODE)
# A number, read whole: its sign, its currency or percent sign and the marks inside it ("-$2.50",
# "1,500", "8:03", "1/2", "50 %"). A dash after a word or a digit is no sign ("5-6", "555-1234").
_CUR = "[" + "".join(c for c in map(chr, range(0x3000)) if unicodedata.category(c) == "Sc") + "]"
_DASH = "[+\u2010-\u2015\u2212-]"
# What is one number to a reader though a space, a dash or an apostrophe is inside it: "2 1/2",
# "5-6", "555-1234", "5'000", "$ 500", and "20 000" where the space is one that holds a number
# together (an ordinary space may stand between two numbers). "12-B" is not: no digit follows the
# dash. A sign between two numbers ("500 $ 20") may be of either, so it is of neither. Read in a
# text as _plain_marks leaves it.
_GAP = r"[^\S\r\n]"
# what may stand in front of a number and behind it, on the same line
# a dash before a clock's time is no minus sign, nor is one that opens a list's line (_unlist)
_LEAD = (
    rf"(?:(?<![\w-])(?!-\d{{1,2}}(?::\d{{2}}|{_GAP}?(?i:[ap]\.?m)\b))[+-])?"
    rf"(?:{_CUR}[+-]?|(?<!\d)(?<!\d{_GAP}){_CUR}{_GAP})?"
)
_TRAIL = rf"(?:{_CUR}(?!\d)|{_GAP}{_CUR}(?!{_GAP}?\d)|{_GAP}?[%\u2030])?"
# as NUMBER, but only marks that make one number of the digits: "8:30:05.5", "12/25/2026",
# "1,500.50", "1.500,50", "12.25.2026", "2,5". Two numbers with no space between them stay two:
# "5pm.2 of us", "12/25,2 of us", "2,3,4 or 5", "4821,3390", and a phone number or a dashed date
# before the next number: "555-1234,2 of us". Where two decimals follow it is a range of amounts
# ("900-1200.50").
_WRITTEN = (
    rf"(?:(?<![\w.])\.)?(?:(?<!{_CUR})(?:\d+(?:-\d+){{2,}}|\d{{3}}-\d{{4}})"
    r"(?!\d|[.,]\d\d(?!\d))"
    r"|\d+(?::\d+){2,}(?:\.\d+)?|\d+:\d+|\d+(?:[/\u2044]\d+)+"
    r"|\d{1,3}(?:,\d{3})+(?!\d|,\d{3})(?:\.\d+)?|\d{1,2}(?:,\d{2})+,\d{3}(?!\d)"
    r"|\d{1,3}(?:\.\d{3})+,\d+|\d+(?:\.\d+)+|(?<!\d,)\d{1,3},\d{1,6}(?!\d|,\d|:\d\d)"
    r"|(?<!\d,)\d{4,},\d{1,3}(?![\d/:]|,\d)|\d+)[^\W_]*"
)
NUMBER = (
    rf"(?:(?<![\w\u2010-\u2015\u2212-]){_DASH})?(?:{_CUR}{_DASH}?)?(?:(?<![\w.])[.,])?"
    rf"(?:{_WRITTEN})(?:\s?(?:{_CUR}|[%\u2030\u066a])(?!\d))?"
)
_INT = r"\d+(?:,\d{3})*"
# A fraction after a whole number, "2 1/2". Behind a word of time it may be a date ("at 8 1/4"), so
# there it is one number only when a measure follows ("about 2 1/2 kilos").
_FRACTION = r"(?:1/[2348]|2/3|3/[48]|[57]/8)(?![\d/])"
_FRACTION_CHAR = "[\u00bc-\u00be\u2150-\u215e]"
_NO_TIME_WORD = "(?<!@)" + "".join(
    rf"(?<!{w}{_GAP})"
    for w in (
        "@",
        *(
            rf"\b(?i:{x})"
            for x in (
                "at by on till til until before after from since around about abt today tonight"
                " tomorrow tmrw monday tuesday wednesday thursday friday saturday sunday"
                " mon tue tues wed thu thurs fri sat sun в во к до после около с на"
            ).split()
        ),
    )
)
_MEASURE = (
    rf"(?={_GAP}?(?:[%\u2030]|{_CUR}(?!{_GAP}?\d)|(?i:"
    + "|".join(
        """k kgs? kilos? kilograms? g gs grams? mgs? milligrams? oz ounces? lbs? pounds? tons?
        tonnes? bricks? bags? blocks? units? pieces? pcs packs? packets? boxes box cases?
        bottles? pills? tabs? tablets? caps? capsules? zips? stacks? racks? bands? quarts? qts?
        pints? gallons? cups? liters? litres? hours? hrs? minutes? mins? seconds? secs? days?
        weeks? months? years? yrs? miles? kms? kilometers? kilometres? meters? metres? cms?
        centimeters? mms? feet foot ft inch inches yards? acres? dozen hundred thousand million
        mil billion bil grand percent pct dollars? bucks? euros? pesos?
        кг кило килограмм\\w* г гр грамм\\w* л литр\\w* шт штук\\w* пакет\\w* час\\w* ч минут\\w*
        мин день дня дней недел\\w* месяц\\w* год\\w* лет км метр\\w* тысяч\\w* тыс миллион\\w* млн
        руб\\w* доллар\\w* баксов процент\\w*""".split()
    )
    + r")\b))"
)
_MIXED = (
    rf"(?<!\w)(?<!\d[.,:/])(?:{_INT}{_GAP}?{_FRACTION_CHAR}|{_NO_TIME_WORD}{_INT}{_GAP}{_FRACTION}"
    rf"|{_INT}{_GAP}\d{{1,2}}/\d{{1,3}}(?![\d/]){_MEASURE}|{_FRACTION_CHAR})"
)
_ONE = f"(?:{_LEAD}(?:{_MIXED}|{_WRITTEN}){_TRAIL})"
_JOIN = r"(?:-|(?<=\d)'(?=\d)|(?<=\d)\u00a0(?=\d{3}(?!\d)))"
_WHOLE_RE = re.compile(f"{_ONE}(?:{_JOIN}{_ONE})*")
_APOSTROPHE_RE = re.compile(
    "['" + "".join(re.escape(c) for c, plain in QUOTE_MARKS.items() if plain == "'") + "]"
)
# what a word's apostrophe is followed by where the word goes on: "can't", "it's", "y'all"
_ENDING_RE = re.compile(r"(?:t|s|d|m|ll|re|ve|all|em)(?!\w)", re.IGNORECASE)
# one to three digits, then groups of exactly three; but not a phone number's ("555 010 2233",
# "1 555-010-2233")
_SPACED_RE = re.compile(
    r"(?<!\d)(?<!\d[.,:/'-])\d{1,3}(?:[ \u00a0]\d{3})+"
    r"(?!\d|[-/]\d|[.,]\d{3}|[ \u00a0]\d{3,4}(?!\d))"
)
_MAY_BE_SPACED_RE = re.compile(r"\d\W+\d{3}")
# What stands between the groups of a long number; a dot between two, not before decimals; its
# digits, from either end; and where a quote may begin in it, also behind its "+", ")-" or ").".
_DASHES = "[-/\u2010-\u2013\u2212]"
_BETWEEN = rf"(?:\)?(?:{_GAP}+|{_DASHES})\(?|[()])"
_POINT = r"\.(?!\d{1,2}(?!\d|\.\d))"
_LEADS_RE = re.compile(rf"\d+(?:(?:\.\d+){{2,}}(?!\.?\d)|(?:(?:{_BETWEEN}|{_POINT})\d+)*)")
_TRAILS_RE = re.compile(rf"(?:\d+(?:{_BETWEEN}|\.))*\d+$")
_BEGINS_RE = re.compile(rf"(?:\d{_BETWEEN}|\){_DASHES}|\+|[\d)]\.)$")
_ENDS_RE = re.compile(rf"(?:{_BETWEEN}|(\.))\d")
_POINT_RE = re.compile(_POINT)
_ROUND_RE = re.compile(rf"(?:^|\D)\d{{1,3}}(?:{_BETWEEN}\d{{3}})*(?:{_BETWEEN}000){{2}}$")
LONG_NUMBER = 7
_HOLDING_SPACES = "\u00a0\u2007\u2009\u202f"
# an em dash and a horizontal bar, then the Arabic percent, decimal and thousands marks
_PLAIN = {"\u2014": "\u2014", "\u2015": "\u2014", "\u066a": "%", "\u066b": ".", "\u066c": ","}
_OPENS_RE = re.compile(r"(?:\A|\n)[ \u00a0]?-")
_BREAKS = "\n\r\v\f\x85\u2028\u2029"
_RUN_RE = re.compile(r"[^\S\r\n]{2}|[^\S\r\n ]|`")
WRAPPERS = (('"', '"'), ("“", "”"), ("„", "“"), ("«", "»"), ("'", "'"), ("‘", "’"))
_QUOTES = "".join({m for pair in WRAPPERS for m in pair}) + " \t\r\n"
CLOSING_MARKS = ".,;:!?"

# A time or date as an exhibit prints it beside a message.
_MONTH = (
    r"(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?"
    r"|sept?(?:ember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)"
)
CLOCK_RE = re.compile(
    r"(?<![\w:])\d{1,2}:\d{2}(?::\d{2})?(?![\d:])(?:\s?[ap]\.?m\b\.?)?"
    r"(?:\s?\(?(?:(?:utc|gmt)(?:\s?[+−-]\d{1,2}(?::?\d{2})?)?|[ecmp][sd]t)\b\)?)?",
    re.IGNORECASE,
)
_STAMP_RE = re.compile(  # "20:14 +0000"; no clock is further from UTC than -12:00 or +14:00
    r"(?<![\w:])\d{1,2}:\d{2}(?::\d{2})?\s?\(?"
    r"(?:(?:\+(?:0\d|1[0-3])|[−-](?:0\d|1[01])):?(?:00|15|30|45)|(?:\+14|[−-]12):?00)\b"
)
DATE_RE = re.compile(
    r"(?<!\w)(?:\d{1,4}([/.-])\d{1,2}\1\d{2,4}"
    rf"|{_MONTH}\.?\s+\d{{1,2}}(?:st|nd|rd|th)?(?:,?\s+\d{{4}})?"
    rf"|\d{{1,2}}\s+{_MONTH}\.?(?:,?\s+\d{{4}})?)(?!\w)",
    re.IGNORECASE,
)
DAY_RE = re.compile(
    r"\b(?:(?:mon|tues?|wed(?:nes)?|thu(?:rs)?|fri|sat(?:ur)?|sun)(?:day)?|today|yesterday)\b",
    re.IGNORECASE,
)
# Beside a time or date (each written as NUL): a day at the start of the text, or at its end.
_BESIDE = r"[\s,.()\[\]|·•–—-]*"
_DAY_BEFORE_RE = re.compile(
    rf"^[\0\s,.()\[\]|·•–—-]*{DAY_RE.pattern}(?={_BESIDE}\0)", re.IGNORECASE
)
_DAY_AFTER_RE = re.compile(rf"(?<=\0){_BESIDE}{DAY_RE.pattern}(?={_BESIDE}$)", re.IGNORECASE)
LABEL_WORDS = 4  # a name printed with the time is at most this many words


class Body(NamedTuple):
    """One message's text and where it comes from. A large phone has hundreds of thousands, so
    the ref is made only for the ones that are found. A record that writes two texts has a Body
    for each, `at` where it starts in the stored one."""

    record_id: str
    source_id: str
    locator: str
    text: str
    at: int = 0

    @property
    def ref(self) -> SourceRef:
        return SourceRef(source_id=self.source_id, locator=self.locator)


@dataclass(frozen=True)
class Found:
    """One verified place where an excerpt appears. Spans are (start, end) character offsets:
    `spans` in the message body, `excerpt_spans` in the excerpt text, paired one to one."""

    record_id: str
    ref: SourceRef
    method: MatchMethod
    spans: tuple[tuple[int, int], ...]
    excerpt_spans: tuple[tuple[int, int], ...]


@dataclass
class Outcome:
    found: list[Found] = field(default_factory=list)
    total: int = 0  # verified matches before the MAX_MATCHES cap
    dropped: int = 0  # candidate matches that failed verification
    core: tuple[int, int] | None = None  # the part of the excerpt that was searched for, if found
    # messages that hold the words but only by cutting a number or a word short, so they are not
    # found, and where in the excerpt those words start (find_every)
    cut: dict[str, int] = field(default_factory=dict)
    # those of them that hold the words whole, but only behind another number than the excerpt has
    # right in front of them: "call me" of "2) call me" in "at 7, call me"
    behind: dict[str, int] = field(default_factory=dict)


def texts_of(body: str) -> list[tuple[int, int]]:
    """Where each text of a stored body stands: all of it, or each of the two a record wrote."""
    starts, out = 0, []
    for text in body.split(TEXTS_APART):
        out.append((starts, starts + len(text)))
        starts += len(text) + len(TEXTS_APART)
    return out


def around(body: str, spans: Sequence[tuple[int, int]]) -> tuple[str, str]:
    """What stands before and after a match in the text that holds it."""
    held = ((a, b) for a, b in texts_of(body) if a <= spans[0][0] and spans[-1][1] <= b)
    a, b = next(held, (0, len(body)))
    return body[a : spans[0][0]], body[spans[-1][1] : b]


# ---------------------------------------------------------------- the excerpt side


def _word_char(ch: str) -> bool:
    return ch.isalnum() or ch == "_"


def _trim(text: str, a: int, b: int) -> tuple[int, int]:
    while a < b and text[a].isspace():
        a += 1
    while b > a and text[b - 1].isspace():
        b -= 1
    return a, b


def _unwrap(text: str, a: int, b: int) -> tuple[int, int]:
    a, b = _trim(text, a, b)
    changed = True
    while changed and b - a >= 2:
        changed = False
        for left, right in WRAPPERS:
            if text[a] == left and text[b - 1] == right:
                a, b = _trim(text, a + 1, b - 1)
                changed = True
                break
    return a, b


def segments(text: str, a: int, b: int) -> list[tuple[int, int]]:
    """The pieces of text[a:b] between ellipses, trimmed; pieces with no letter or digit go."""
    out: list[tuple[int, int]] = []
    pos = a
    for m in ELLIPSIS_RE.finditer(text, a, b):
        out.append(_trim(text, pos, m.start()))
        pos = m.end()
    out.append(_trim(text, pos, b))
    return [(x, y) for x, y in out if any(ch.isalnum() for ch in text[x:y])]


def without_times(text: str, days: bool = False) -> str:
    """The text without the times and dates in it. A day goes with a time or date it is printed
    beside, at the start or the end of the text: anywhere else it may be a word of the message
    ("Friday confirmed", "paid today 8:03 PM"). With days, every day goes."""
    text = DATE_RE.sub("\0", CLOCK_RE.sub("\0", text))
    text = DAY_RE.sub(" ", text) if days else _DAY_AFTER_RE.sub("", _DAY_BEFORE_RE.sub("", text))
    return text.replace("\0", " ")


def _time_only(text: str) -> bool:
    return not WORD_RE.search(DATE_RE.sub(" ", CLOCK_RE.sub(" ", text)))


def _printed_above(text: str) -> bool:
    """The text above a message is only what a phone's screen prints there: a time or date and,
    at most, a name. A word in lower case is a sentence's, not a name's (a handle has its @).
    A short sentence in capitals still passes, so a match says when what was set aside is no name
    the case holds (core/restore/store.py, Tally.unsure)."""
    if not (CLOCK_RE.search(text) or DATE_RE.search(text)):
        return False
    rest = [w for w in without_times(text, days=True).split() if WORD_RE.search(w)]
    first = (w.lstrip("([{<\"'“‘«*•·-–—") for w in rest)
    return len(rest) <= LABEL_WORDS and not any(w[:1].islower() for w in first)


def _label_ends(excerpt: str) -> list[int]:
    """Where the words may start after what the exhibit printed in front of or above them."""
    stop = min(len(excerpt), LABEL_SCAN)
    ends = {m.end() for m in LABEL_END_RE.finditer(excerpt, 0, stop)}
    for m in re.finditer(r"\n", excerpt[:stop]):
        if _printed_above(excerpt[: m.start()]):
            ends.add(m.end())
    return sorted(ends)


def _time_starts(excerpt: str) -> list[int]:
    """Where the times and dates printed after the message may start, the last first. A date with
    no time is not one: it is more often the message's own word."""
    clocks = [m.span() for m in CLOCK_RE.finditer(excerpt)]
    blanked = CLOCK_RE.sub(lambda m: "\0" * len(m.group()), excerpt)
    dates = [m.span() for m in DATE_RE.finditer(blanked)]
    starts: list[int] = []
    end, timed = len(excerpt), False
    for a, b in sorted((*clocks, *dates), reverse=True):
        if WORD_RE.search(excerpt, b, end):
            break
        timed = timed or (a, b) in clocks
        if timed:
            starts.append(a)
        end = a
    return starts


def core_groups(excerpt: str, times: bool = False) -> list[list[tuple[int, int]]]:
    """Candidate parts of the excerpt to search for, the fullest first, grouped by where they
    start (the excerpt as pasted, then after each printed label): each group holds the part with
    and without its closing marks. With times, the same groups without a time printed after the
    message come last."""
    starts = [0, *_label_ends(excerpt)]
    stops = [len(excerpt), *(_time_starts(excerpt) if times else ())]
    seen: list[tuple[int, int]] = []
    groups: list[list[tuple[int, int]]] = []
    for s, stop in ((s, stop) for stop in stops for s in starts if s < stop):
        cut = s > 0 or stop < len(excerpt)
        if stop < len(excerpt):  # and the mark that set the time apart: "(8:03 PM)", "- 8:03 PM"
            stop = s + len(excerpt[s:stop].rstrip(" \t\r\n\f\v([|·•-–—"))
        a, b = _unwrap(excerpt, s, stop)
        if cut and len(WORD_RE.findall(excerpt[a:b])) < 2:
            continue
        variants = [(a, b)]
        while b > a and excerpt[b - 1] in CLOSING_MARKS:
            b -= 1
            a2, b2 = _unwrap(excerpt, a, b)
            variants.append((a2, b2))
        group = []
        for v in variants:
            if v not in seen and segments(excerpt, *v):
                seen.append(v)
                group.append(v)
        if group:
            groups.append(group)
    return groups


def cores(excerpt: str) -> list[tuple[int, int]]:
    """Candidate parts of the excerpt to search for, the fullest first."""
    return [c for group in core_groups(excerpt, times=True) for c in group]


# ---------------------------------------------------------------- the search


def _plain_marks(text: str) -> tuple[str, Sequence[int]]:
    """The text with every mark in its plain form and runs of spaces closed up, as in the tolerant
    fold (an en dash is "-"), but with line breaks, an em dash (it parts two clauses), a space
    that holds a number together and "½" kept; and where each character came from."""
    if text.isascii() and not _RUN_RE.search(text):
        return text, range(len(text))
    out: list[str] = []
    at: list[int] = []
    for i, ch in enumerate(text):
        if ch in _BREAKS:
            plain = "\n"
        elif unicodedata.category(ch) == "Cf":  # a mark for text direction, or one not seen
            plain = ""
        elif ch.isspace():
            if out and out[-1] in (" ", "\u00a0"):
                out[-1] = " "
                continue
            plain = "\u00a0" if ch in _HOLDING_SPACES else " "
        elif ch in _PLAIN:
            plain = _PLAIN[ch]
        else:
            plain = plain_form(ch)
            if "\u2044" in plain:  # "½", which would read as "21/2" after a 2, or the slash itself
                plain = "/" if ch == "\u2044" else ch
        if plain:
            out.append(plain)
            at.extend([i] * len(plain))
    return "".join(out), at


def _unlist(plain: str) -> str:
    """The text with each dash that opens a line of a list as an em dash. One dash that opens the
    whole text may be a minus sign."""
    opens = [m.end() - 1 for m in _OPENS_RE.finditer(plain)]
    if not opens or (len(opens) == 1 and "\n" not in plain[: opens[0]]):
        return plain
    chars = list(plain)
    for i in opens:
        chars[i] = "\u2014"
    return "".join(chars)


@lru_cache(maxsize=50_000)
def whole_numbers(text: str) -> tuple[tuple[int, int], ...]:
    """Where the numbers of a message are, each as a reader takes it. For the text as stored: the
    fold makes every space an ordinary one."""
    plain, at = _plain_marks(text)
    plain = _unlist(plain)
    return tuple((at[a], at[b - 1] + 1) for a, b in (m.span() for m in _WHOLE_RE.finditer(plain)))


encryption.on_lock(whole_numbers.cache_clear)  # no message text stays once a case is locked


@lru_cache(maxsize=50_000)
def spaced_thousands(text: str) -> tuple[tuple[int, int], ...]:
    """Where a text may write one number with ordinary spaces ("1 500", "20 000 000"). It may also
    be two ("table 5 200 people"), so this only says where a quote may not begin or end."""
    if not _MAY_BE_SPACED_RE.search(text):
        return ()
    plain, at = _plain_marks(text)
    return tuple((at[a], at[b - 1] + 1) for a, b in (m.span() for m in _SPACED_RE.finditer(plain)))


encryption.on_lock(spaced_thousands.cache_clear)


@lru_cache(maxsize=4096)  # asked for each group of a long number
def _round(number: str) -> bool:
    return _ROUND_RE.search(number) is not None


encryption.on_lock(_round.cache_clear)


def between_groups(text: str, at: int, number: tuple[int, int]) -> bool:
    """Whether a quote that begins or ends here, inside a number of the text, stands between two
    groups of its digits. Of a long number that is how it is quoted without its first or last
    ones: "612 345 678" of "+34 612 345 678". Not of a round amount ("1 500 000 000")."""
    a, b = number
    if text[b - 3 : b] == "000" and _round(text[a:b]):
        return False
    if text[at].isdigit() and _BEGINS_RE.search(text[max(0, a - 1, at - 60) : at]):
        return True
    m = _ENDS_RE.match(text, at, b)
    if m is None or not m[1]:
        return m is not None
    return text.count(".", a, b) > 1 or _POINT_RE.match(text, at, b) is not None


def digits_at(text: str, last: bool = False) -> int:
    """How many digits, in groups, a quote begins with, or with last ends with."""
    m = _TRAILS_RE.search(text[-60:]) if last else _LEADS_RE.match(text)
    return sum(c.isdigit() for c in m[0]) if m else 0


# Numbers written as words, each phrase as one number: "twenty two", "two hundred and fifty", "two
# dozen", "five thirty", "two and a half". A closed list, in English. "a" before "hundred" is left
# out, so the words from "hundred" on are whole.
_GAP = r"(?:[^\S\r\n]+|[-\u2010\u2011])"
_UNITS = "one|two|three|four|five|six|seven|eight|nine"
_TEENS = "ten|eleven|twelve|thirteen|fourteen|fifteen|sixteen|seventeen|eighteen|nineteen"
_TENS = "twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety"
_NTHS = "first|third|fourth|fifth|sixth|seventh|eighth|ninth"
_SCALES = "hundred|thousand|million|billion|dozen|grand"
_TWO_DIGITS = (
    rf"(?:(?:{_TENS})(?:{_GAP}(?:{_UNITS}|{_NTHS})|-second)?|{_TEENS})"  # not "twenty second wait"
)
# "five thirty" and "one twenty" are one number unless they go on to say what there are twenty of:
# "the last one ten minutes ago"
_ALONE = (
    rf"(?!{_GAP}(?!(?:[ap]m|sharp|ish|tomorrow|tonight|today|bucks|dollars|and|or|on|in|at|for|to"
    r"|ok|okay|then|but|so|if|when|because|cause|with|is|was|near|outside|my|your|the|here|there"
    r"|please|pls)\b)[^\W\d_])"
)
_UNDER_100 = (
    rf"(?:(?:{_UNITS}|ten|eleven|twelve|1[0-2]|[1-9]){_GAP}{_TWO_DIGITS}(?!\w){_ALONE}"
    rf"|(?:{_UNITS}|[1-9]){_GAP}(?:oh|o){_GAP}(?:{_UNITS})|{_TWO_DIGITS}|{_UNITS})"
)
_DIGITS = r"\d{1,3}(?:,\d{3})*(?:\.\d+)?|\d+"
_PARTS = r"half|halves|thirds?|quarters?"
_SPELLED_RE = re.compile(
    rf"(?<!\w)(?<!\d[.,:])(?:(?:(?:half{_GAP}an?|couple(?:{_GAP}of)?|few|several|{_UNDER_100}"
    rf"|{_DIGITS}){_GAP})?(?:{_SCALES})(?:(?:{_GAP}and)?{_GAP}(?:{_UNDER_100}|\d+)\b"
    rf"|{_GAP}(?:{_SCALES})\b)*|{_UNDER_100}|{_DIGITS})"
    rf"(?:{_GAP}and{_GAP}(?:an?|{_UNITS}){_GAP}(?:{_PARTS})|{_GAP}(?:{_PARTS}))?(?!\w)",
    re.IGNORECASE,
)


@lru_cache(maxsize=50_000)
def _spelled_numbers(text: str) -> tuple[tuple[int, int], ...]:
    """Where the numbers of a message written as words are, for the text as stored. Digits alone
    are whole_numbers' to read."""
    return tuple(m.span() for m in _SPELLED_RE.finditer(text) if re.search(r"[^\W\d_]", m[0]))


def numbers_in(text: str) -> tuple[tuple[int, int], ...]:
    """Where every number of a message is, in digits or in words. Two may share a part."""
    return (*whole_numbers(text), *_spelled_numbers(text))


def word_endings(text: str) -> list[tuple[int, int]]:
    """Where the last letters of a word stand after its apostrophe ("can't", "car's")."""
    return [
        m.span()
        for i in (x.start() for x in _APOSTROPHE_RE.finditer(text))
        if _in_a_word(text, i) and (m := _ENDING_RE.match(text, i + 1))
    ]


encryption.on_lock(_spelled_numbers.cache_clear)


def _in_a_word(text: str, at: int) -> bool:
    """Whether the character at `at` is an apostrophe inside a word: "can't", "car's"."""
    return (
        0 < at < len(text) - 1
        and QUOTE_MARKS.get(text[at], text[at]) == "'"
        and text[at - 1].isalpha()
        and text[at + 1].isalpha()
    )


def cuts_short(text: str, start: int, end: int) -> bool:
    """Whether words quoted from start to end of a text cut something of it short, so that they are
    not what it says: a number or an amount ("5" in "5:30", "1" in "1,500", "$1" in "$1.5k", "two"
    in "two hundred"), or a word at its apostrophe ("I can" in "I can't"). The words after an
    elision are whole ("argent" in "l'argent"). Seven digits or more of a number, up to a break
    between its groups, say which number it is and do not cut it. The one rule for the audit
    (core/audit/quotes.py), the exhibits and the claim search. start and end are places in the text
    as stored, not in a folded copy, and lie at word edges as every caller checks."""
    for numbers in (whole_numbers(text), spaced_thousands(text)):
        for at in (start, end):
            k = bisect_left(numbers, (at,))  # the numbers from k on start at or after it
            if k and numbers[k - 1][1] > at:
                enough = digits_at(text[start:end], at == end) >= LONG_NUMBER
                if not (enough and between_groups(text, at, numbers[k - 1])):
                    return True
    return (
        any(a < at < b for a, b in _spelled_numbers(text) for at in (start, end))
        or _in_a_word(text, end)
        or _in_a_word(text, end - 1)
        or _in_a_word(text, start)
        or (_in_a_word(text, start - 1) and _ENDING_RE.match(text, start) is not None)
    )


# one long message is looked in for each part of a line, one after the other
_folded_once = lru_cache(maxsize=16)(fold)
encryption.on_lock(_folded_once.cache_clear)


# the spaces of a number, but for those between two digits or letters
_BESIDE_A_MARK_RE = re.compile(r"(?<!\w)\s+|\s+(?!\w)")


def _number_before(text: str, at: int) -> tuple[int, int] | None:
    """The number right in front of a place on its line, with marks or spaces between but no word.
    Not the first groups of a long number that goes on there ("+34 612 345 678")."""
    held = []
    for numbers in (whole_numbers(text), spaced_thousands(text)):
        k = bisect_left(numbers, (at,))
        if k and numbers[k - 1][1] <= at:
            between = text[numbers[k - 1][1] : at]
            if not WORD_RE.search(between) and not any(ch in _BREAKS for ch in between):
                held.append(numbers[k - 1])
    return min(held) if held and digits_at(text[at : at + 60]) < LONG_NUMBER else None


def _front_number(excerpt: str, at: int, level: Level) -> str:
    """The number of an excerpt right in front of its words from a place on, as compared, or "".
    A printed label's time and date and a sender's phone number are not the message's."""
    number = _number_before(excerpt, at)
    if number is None or digits_at(excerpt[: number[1]], last=True) >= LONG_NUMBER:
        return ""
    label = excerpt[:at].rstrip(": \t\r\n")  # "8:14: " starts with a time
    times = [m.span() for x in (CLOCK_RE, DATE_RE) for m in x.finditer(label)]
    times += [m.span() for m in _STAMP_RE.finditer(label)]
    if _printed_above(label) and any(a <= number[0] < b for a, b in times):
        return ""
    return _written(excerpt, level, *number)


class _Word(NamedTuple):
    text: str  # folded; of a number or of "can't", all that belongs to it
    at: int  # where it starts in the text as stored
    end: int
    number: bool


class _Numbers(NamedTuple):
    """The numbers that stand side by side in a line, as one ("20 000")."""

    text: str  # as written, with the marks between them
    least: int  # how many a message must have there to hold the same line but for them
    mark: str = ""  # what stands behind them, if a label may end with it: the ")" of "2) call me"


_SENDER = "sender"  # in place of the mark, behind a number as long as the phone number of a sender


def _words(text: str, level: Level) -> list[_Word]:
    """The words of a text in order, each number whole ("500.50", "$500", "2 1/2" and "two
    hundred" are one) and each word with its ending ("can't")."""
    f = _folded_once(text, level)
    numbers = sorted(numbers_in(text))
    endings = dict(word_endings(text))
    out: list[_Word] = []
    end = first = 0  # where the last word ends in the text as stored, and the first number after it
    for m in WORD_RE.finditer(f.text):
        a, b = f.span(m.start(), m.end())
        if a < end:
            continue  # a part of the number before it
        if a in endings and out and not out[-1].number and end == a - 1:
            out[-1] = out[-1]._replace(text=f"{out[-1].text}'{m.group()}", end=b)
            end = b
            continue
        while first < len(numbers) and numbers[first][1] <= a:
            first += 1
        held = False
        for x, y in islice(numbers, first, None):
            if x >= b:
                break
            if y > a:
                a, b, held = min(a, x), max(b, y), True
        whole = _written(text, level, a, b) if held else m.group()
        out.append(_Word(whole, a, b, held or any(ch.isdigit() for ch in whole)))
        end = b
    return out


def _written(text: str, level: Level, start: int, end: int) -> str:
    """The numbers of text[start:end] as compared: "€ 5" and "€5" are one, "1,500" and "1500", or
    "20 000" and "20000", are not."""
    return " ".join(_BESIDE_A_MARK_RE.sub("", fold(text[start:end], level).text).split())


_Piece = list[_Word | _Numbers]


def _shape(words: Iterable[_Word | _Numbers]) -> str:
    """The words with one mark for the numbers side by side: " owe him # call "; of "can't" the
    "can". A piece whose shape is not in a message's is not in it with any number."""
    marks: list[str] = []
    for w in words:
        mark = "#" if isinstance(w, _Numbers) or w.number else w.text.partition("'")[0]
        if mark != "#" or marks[-1:] != ["#"]:  # a word said twice stays twice ("no, no")
            marks.append(mark)
    return " " + " ".join(marks) + " "


def _in_shape(pieces: list[str], shape: str) -> bool:
    pos = 0
    for piece in pieces:
        pos = shape.find(piece, pos)
        if pos < 0:
            return False
        # numbers side by side in the message may be the end of one piece and the start of the next
        pos += len(piece) - (3 if piece.endswith(" # ") else 1)
    return True


def _runs(
    pieces: list[_Piece],
    held: list[_Word],
    same: Callable[[_Numbers, list[_Word]], bool],
    cut: bool = False,
) -> bool:
    """Each piece is a run of the held words, in order and not overlapping. same tells whether the
    numbers held side by side in one place will do for the line's; cut: "can" will for "can't"."""

    def end_of(piece: _Piece, k: int) -> int:
        """Where the piece that starts at held[k] ends, or -1."""
        for w in piece:
            first = k
            if isinstance(w, _Numbers):
                while k < len(held) and held[k].number:
                    k += 1
                inside = w is piece[0] and first > 0 and held[first - 1].number
                if k == first or inside or not same(w, held[first:k]):
                    return -1
            elif k < len(held) and (
                w.text == held[k].text or (cut and held[k].text.startswith(f"{w.text}'"))
            ):
                k += 1
            else:
                return -1
        return k

    pos = 0
    for piece in pieces:
        pos = next((e for k in range(pos, len(held)) if (e := end_of(piece, k)) >= 0), -1)
        if pos < 0:
            return False
    return True


def _never(_i: int, _j: int) -> bool:
    return False


def _aligned(hay: str, i: int, j: int) -> bool:
    left_ok = i == 0 or not (_word_char(hay[i - 1]) and _word_char(hay[i]))
    right_ok = j == len(hay) or not (_word_char(hay[j]) and _word_char(hay[j - 1]))
    return left_ok and right_ok


def _find_aligned(needle: str, hay: str, start: int, cuts: Callable[[int, int], bool]) -> int:
    i = hay.find(needle, start)
    while i != -1:
        if _aligned(hay, i, i + len(needle)) and not cuts(i, i + len(needle)):
            return i
        i = hay.find(needle, i + 1)
    return -1


def _find_in_order(
    needles: Sequence[str],
    hay: str,
    last: bool,
    cuts: Callable[[int, int], bool],
    behind: Callable[[int], bool] | None = None,
) -> list[tuple[int, int]] | None:
    """Leftmost word-aligned placement of each needle, in order, not overlapping, that cuts no
    number or word of the message short, the first one not behind another number, if behind tells
    so. With last, the final needle is placed where it occurs last."""

    def refused(i: int, j: int) -> bool:
        return cuts(i, j) or (behind is not None and behind(i))

    spans: list[tuple[int, int]] = []
    pos = 0
    for n in needles:
        i = _find_aligned(n, hay, pos, cuts if spans else refused)
        if i == -1:
            return None
        spans.append((i, i + len(n)))
        pos = i + len(n)
    if last:
        n, (at, _) = needles[-1], spans[-1]
        no = cuts if len(needles) > 1 else refused
        i = hay.rfind(n)
        while i > at and (not _aligned(hay, i, i + len(n)) or no(i, i + len(n))):
            i = hay.rfind(n, 0, i + len(n) - 1)
        if i > at:
            spans[-1] = (i, i + len(n))
    return spans


class Index:
    """Every message body in the case, with folded texts made once and reused per excerpt. Only
    the text is kept: the map back to the original characters is made for a message that holds
    the excerpt, when it is found."""

    def __init__(self, bodies: Iterable[Body]) -> None:
        whole = list(bodies)
        self.bodies = [
            b if len(places) == 1 else b._replace(text=b.text[x:y], at=x)
            for b in whole
            for places in (texts_of(b.text),)
            for x, y in places
        ]
        self._folded: dict[str, list[str]] = {}
        self._said: dict[tuple[int, Level], tuple[list[_Word], str]] = {}
        self._runs_as_one: dict[tuple[int, Level, int, int], str] = {}
        self._marks: dict[tuple[int, int, int], tuple[bool, str]] = {}
        self._cyrillic: bool | None = None
        self._whole = whole
        self._texts: dict[str, str] | None = None

    @property
    def texts(self) -> dict[str, str]:
        """Record id -> stored body, for re-verifying matches; made once per index."""
        if self._texts is None:
            self._texts = {b.record_id: b.text for b in self._whole}
        return self._texts

    @property
    def any_cyrillic(self) -> bool:
        """Some message is written (partly) in Cyrillic."""
        if self._cyrillic is None:
            self._cyrillic = any(has_cyrillic(b.text) for b in self.bodies)
        return self._cyrillic

    @classmethod
    def from_db(cls, conn: sqlite3.Connection) -> Index:
        rows = conn.execute(
            "SELECT id, source_id, locator, body FROM messages ORDER BY source_id, ts_utc, id"
        )
        return cls(Body(*r) for r in rows)

    def folded(self, level: str) -> list[str]:
        """Every body's folded text, in the order of `bodies`. In memory only, never stored."""
        if level not in self._folded:
            if level == "transliteration":
                self._folded[level] = [
                    even_variants(t) if b.text.isascii() else folded_text(b.text, level)
                    for b, t in zip(self.bodies, self.folded("tolerant"), strict=True)
                ]
            else:
                self._folded[level] = [folded_text(b.text) for b in self.bodies]
        return self._folded[level]

    def search(
        self,
        excerpt: str,
        method: MatchMethod,
        segs: list[tuple[int, int]],
        cut: dict[str, bool] | None = None,
    ) -> list[Found]:
        """The messages that hold the pieces. With cut, it gets the ids of those that hold them
        only by cutting a number or a word of the message short, or, and then True, behind another
        number than the excerpt has right in front of them. These are never returned."""
        out: list[Found] = []
        # a time was set aside after these words, so they count only at a message's end (verify)
        last = WORD_RE.search(excerpt, segs[-1][1]) is not None
        level: Level = "tolerant" if method is MatchMethod.EXACT else _LEVEL[method]  # type: ignore[assignment]
        front = _front_number(excerpt, segs[0][0], level)

        def behind(text: str, at: int) -> bool:
            theirs = _number_before(text, at) if front else None
            return theirs is not None and _written(text, level, *theirs) != front

        if method is MatchMethod.EXACT:
            needles = [excerpt[a:b] for a, b in segs]
            for body in self.bodies:
                if needles[0] not in body.text:
                    continue
                cuts = partial(cuts_short, body.text)
                spans = _find_in_order(needles, body.text, last, cuts, partial(behind, body.text))
                if spans:
                    out.append(
                        Found(body.record_id, body.ref, method, _in(body, spans), tuple(segs))
                    )
                elif cut is not None and _find_in_order(needles, body.text, last, _never):
                    cut[body.record_id] = (
                        cut.get(body.record_id, False)
                        or _find_in_order(needles, body.text, last, cuts) is not None
                    )
            return out
        cyrillic_excerpt = any(has_cyrillic(excerpt[a:b]) for a, b in segs)
        if method is MatchMethod.TRANSLITERATION and not (cyrillic_excerpt or self.any_cyrillic):
            return out  # no Cyrillic on either side: nothing can count as a transliteration
        needles = [_folded_once(excerpt[a:b], level).text for a, b in segs]  # type: ignore[arg-type]
        if not all(needles):
            return out
        for body, text in zip(self.bodies, self.folded(level), strict=True):
            if needles[0] not in text:
                continue
            if method is MatchMethod.TRANSLITERATION and not (
                cyrillic_excerpt or has_cyrillic(body.text)
            ):
                continue  # same script on both sides: not a transliteration
            f = _folded_once(body.text, level)  # type: ignore[arg-type]

            cuts = partial(lambda f, b, i, j: cuts_short(b.text, *f.span(i, j)), f, body)
            spans = _find_in_order(
                needles,
                f.text,
                last,
                cuts,
                lambda i, f=f, b=body: behind(b.text, f.span(i, i + 1)[0]),
            )
            if spans:
                mapped = _in(body, [f.span(i, j) for i, j in spans])
                out.append(Found(body.record_id, body.ref, method, mapped, tuple(segs)))
            elif cut is not None and _find_in_order(needles, f.text, last, _never):
                cut[body.record_id] = (
                    cut.get(body.record_id, False)
                    or _find_in_order(needles, f.text, last, cuts) is not None
                )
        return out

    def other_number(
        self, excerpt: str, parts: Iterable[tuple[int, int]], refuses: int | None = None
    ) -> dict[str, int]:
        """The messages that hold a part of the excerpt word for word but for its numbers or
        a word it cuts short ("can" of "can't"), and where the fullest such part starts: "owe him
        500: call now" and "owe him 900: call now".
        Numbers are compared as written, so "1,500" is not "1500". The time and date of a printed
        label are not the message's, so a message with others there does not count. With refuses,
        the first message that refuses the words from there on is enough."""
        out: dict[str, int] = {}
        ends = _label_ends(excerpt)
        above = max((e for e in ends if _printed_above(excerpt[:e])), default=0)
        label = excerpt[:above].rstrip(": \t\r\n")  # "8:14: " starts with a time
        printed = [m.span() for x in (CLOCK_RE, DATE_RE) for m in x.finditer(label)]
        parts = sorted(parts, key=lambda p: (-p[0], p[1]))
        for level in _LEVELS[: 2 if has_cyrillic(excerpt) or self.any_cyrillic else 1]:
            texts = self.folded(level)
            held_in: Sequence[int] = range(len(texts))  # the messages that hold every word so far
            sought: set[str] = set()
            asked: list[tuple[int, list[_Piece], Sequence[int], bool]] = []
            for a, b in parts:  # from the shortest: a message with a part has every later one
                pieces = [
                    _piece(excerpt, x, y, level, printed, ends) for x, y in segments(excerpt, a, b)
                ]
                words = [w for p in pieces for w in p if isinstance(w, _Word) and not w.number]
                plain = {w.text for w in words if w.text.isalnum()}
                if not sought <= plain:
                    held_in, sought = range(len(texts)), set()
                new = sorted(plain - sought, key=len, reverse=True)
                for word in new:
                    held_in = [i for i in held_in if word in texts[i]]
                sought = plain
                if not words:
                    continue  # no word that would make it the same line
                cyrillic = has_cyrillic(excerpt[a:b])
                asked.append((a, pieces, held_in, cyrillic))
            for a, pieces, held_in, cyrillic in reversed(asked):  # the fullest decides
                shapes = [_shape(p) for p in pieces]
                for i in held_in:
                    body = self.bodies[i]
                    if out.get(body.record_id, len(excerpt)) <= a:
                        continue
                    if level == "transliteration" and not (cyrillic or has_cyrillic(body.text)):
                        continue
                    held, shape = self._split(i, level)
                    if not _in_shape(shapes, shape):
                        continue
                    front = pieces[0][0]

                    def another(
                        n: _Numbers, run: list[_Word], i: int = i, front: _Word | _Numbers = front
                    ) -> bool:
                        if len(run) < n.least:
                            return False
                        return n is not front or not n.mark or self._opens(i, run, n)

                    if _runs(pieces, held, another, cut=True) and not _runs(
                        pieces,
                        held,
                        lambda n, run, i=i, level=level: self._as_one(i, level, run) == n.text,
                    ):
                        out[body.record_id] = a
                        if refuses is not None and _words_before(excerpt, a, refuses):
                            return out
        return out

    def _opens(self, i: int, run: list[_Word], line: _Numbers) -> bool:
        """Whether the numbers have the line's mark behind them, or open a line of the message with
        any such mark, as those of a line that opens with "2) ". Others are no such line's: "after
        5 call me", "5 call me"."""
        key = (i, run[0].at, line.least)
        if key not in self._marks:
            text, at = self.bodies[i].text, run[0].at
            while at and text[at - 1] not in _BREAKS and not text[at - 1].isalnum():
                at -= 1
            opens = not at or text[at - 1] in _BREAKS
            self._marks[key] = opens, _mark_behind(text, run[-line.least].end)[0]
        opens, behind = self._marks[key]
        return line.mark != _SENDER and behind != "" and (opens or behind == line.mark != ".")

    def _as_one(self, i: int, level: Level, run: list[_Word]) -> str:
        """The numbers side by side in one place of a message, as compared; made once."""
        key = (i, level, run[0].at, run[-1].end)
        if key not in self._runs_as_one:
            self._runs_as_one[key] = _written(self.bodies[i].text, level, *key[2:])
        return self._runs_as_one[key]

    def _split(self, i: int, level: Level) -> tuple[list[_Word], str]:
        """The words of one message and their shape, made once. In memory only, as the folded
        texts are."""
        if (i, level) not in self._said:
            words = _words(self.bodies[i].text, level)
            self._said[i, level] = words, _shape(words)
        return self._said[i, level]

    def body_text(self, record_id: str) -> str | None:
        return self.texts.get(record_id)


def _piece(
    text: str, start: int, end: int, level: Level, printed: list[tuple[int, int]], ends: list[int]
) -> _Piece:
    """The words of text[start:end], with the numbers side by side as one, but for the times and
    dates of a printed label. After a mark that a label may end with, the numbers may be the
    message's own: with no more of them there, it only lacks what is in front ("86% of it" and
    "3) 86% of it")."""
    out: _Piece = []
    run: list[_Word] = []

    def close() -> None:
        if run:
            stops = ends
            if not out and _mark_behind(text, run[0].end)[0] == ".":
                stops = [*ends, _mark_behind(text, run[0].end)[1] + 1]
            after = [
                len(run) - k
                for k, (x, y) in enumerate(pairwise(run), start=1)
                if any(x.end < e <= y.at for e in stops)
            ]
            least = max(after, default=0) + 1
            mark, at = _mark_behind(text, run[-least].end)
            if mark and digits_at(text[run[0].at : at].rstrip(), last=True) >= LONG_NUMBER:
                mark = _SENDER
            out.append(_Numbers(_written(text, level, run[0].at, run[-1].end), least, mark))
            run.clear()

    for w in _words(text[start:end], level):
        w = w._replace(at=w.at + start, end=w.end + start)
        if w.number and not any(a <= w.at < b for a, b in printed):
            run.append(w)
        else:
            close()
            out.append(w)
    close()
    return out


def _mark_behind(text: str, end: int) -> tuple[str, int]:
    """The mark between a number that ends here and the next word, if a printed label or a list's
    number may end with it, and where it stands; or ""."""
    word = WORD_RE.search(text, end)
    m = _LIST_MARK_RE.search(text, end, word.start() if word else len(text))
    return (re.sub("[–—]", "-", m[0].strip()), m.start()) if m else ("", end)


def _in(body: Body, spans: Sequence[tuple[int, int]]) -> tuple[tuple[int, int], ...]:
    """The spans of a text as they stand in the stored body."""
    return tuple((a + body.at, b + body.at) for a, b in spans)


def _rather(new: Found, held: Found, body: str) -> bool:
    """Whether to keep `new` over the match already held in the same record: only of a record of
    two texts, where the words are the whole of one and only a part of the other."""

    def whole(m: Found) -> bool:
        return not any(ch.isalnum() for t in around(body, m.spans) for ch in t)

    return len(texts_of(body)) > 1 and whole(new) and not whole(held)


def _before(excerpt: str, at: int, start: int) -> bool:
    """The first place comes before the second, by more than a quotation mark."""
    return bool(excerpt[at:start].strip(_QUOTES))


def _words_before(excerpt: str, at: int, start: int) -> bool:
    """Words stand between the two places, not marks alone."""
    return any(ch.isalnum() for ch in excerpt[at:start])


def _refused_before(excerpt: str, cut: dict[str, int], start: int) -> bool:
    """Some message holds a part of the excerpt that starts earlier, but for a number. What stands
    in front of the words from start on is then no printed label, so the excerpt is not found by
    those words alone, in any message."""
    return any(_words_before(excerpt, at, start) for at in cut.values())


def _add_other_numbers(
    excerpt: str,
    index: Index,
    parts: list[tuple[int, int]],
    cut: dict[str, int],
    refuses: int | None = None,
) -> None:
    for rid, at in index.other_number(excerpt, parts, refuses).items() if parts else ():
        cut[rid] = min(at, cut.get(rid, at))


def _looked_in_full(
    excerpt: str,
    index: Index,
    looked: dict[tuple[int, int], bool],
    start: int,
    cut: dict[str, int],
    one: bool = False,
) -> bool:
    """Before the words from `start` on count alone: adds to `cut` the messages that hold one of
    the fuller parts looked for so far but for its numbers. looked says of each part whether that
    was done already. With one, it stops at the first message that refuses the words. Whether they
    may count."""
    fuller = [c for c, done in looked.items() if not done and _before(excerpt, c[0], start)]
    looked.update(dict.fromkeys(fuller, True))
    _add_other_numbers(excerpt, index, fuller, cut, start if one else None)
    return not _refused_before(excerpt, cut, start)


def find(excerpt: str, index: Index) -> Outcome:
    """Search for one excerpt. Only verified matches are returned."""
    texts = index.texts
    cut: dict[str, int] = {}
    looked: dict[tuple[int, int], bool] = {}
    for core in cores(excerpt):
        if _refused_before(excerpt, cut, core[0]):
            continue
        looked[core] = False
        segs = segments(excerpt, *core)
        for method in METHODS:
            short: dict[str, bool] = {}
            candidates = index.search(excerpt, method, segs, short)
            for rid in short:
                cut.setdefault(rid, core[0])
            if not candidates:
                continue
            good = [c for c in candidates if verify(excerpt, texts[c.record_id], c)]
            if not good:
                continue
            if not _looked_in_full(excerpt, index, looked, core[0], cut, one=True):
                break
            dropped = len(candidates) - len(good)
            # one place in a record, whichever of its texts holds the words
            one: dict[str, Found] = {}
            for c in good:
                held = one.setdefault(c.record_id, c)
                if _rather(c, held, texts[c.record_id]):
                    one[c.record_id] = c
            good = list(one.values())
            return Outcome(
                found=good[:MAX_MATCHES],
                total=len(good),
                dropped=dropped,
                core=core,
            )
    return Outcome()


def find_every(excerpt: str, index: Index, times: bool = False) -> Outcome:
    """Every message the excerpt is verified in, for a caller that must not guess which one is
    meant (core/selection/picks.py). As in find, the first starting point that finds anything
    decides (the excerpt as pasted, then after a printed label), but there every part, with and
    without its closing marks, is searched with every method. Each message is returned once,
    with its first match: the fullest part, the strictest method. times: as in core_groups, for
    an exhibit's message, never for words a document quotes."""
    texts = index.texts
    cut: dict[str, int] = {}
    behind: dict[str, int] = {}
    looked: dict[tuple[int, int], bool] = {}
    groups = core_groups(excerpt, times)
    for group in groups:
        if _refused_before(excerpt, cut, group[0][0]):
            continue
        looked |= dict.fromkeys(group, False)
        best: dict[str, Found] = {}
        dropped = 0
        decided: tuple[int, int] | None = None
        for core in group:
            segs = segments(excerpt, *core)
            for method in METHODS:
                short: dict[str, bool] = {}
                candidates = index.search(excerpt, method, segs, short)
                for rid, only_in_front in short.items():
                    cut.setdefault(rid, core[0])
                    if only_in_front:
                        behind.setdefault(rid, core[0])
                good = [c for c in candidates if verify(excerpt, texts[c.record_id], c)]
                dropped += len(candidates) - len(good)
                if good and decided is None:
                    decided = core
                for c in good:
                    held = best.setdefault(c.record_id, c)
                    if _rather(c, held, texts[c.record_id]):
                        best[c.record_id] = c
        if best and _looked_in_full(excerpt, index, looked, group[0][0], cut):
            found = list(best.values())
            return Outcome(
                found=found, total=len(found), dropped=dropped, core=decided, cut=cut, behind=behind
            )
    if looked:  # found nowhere: the messages that hold it with another number
        latest, fuller = 0, []
        for group in reversed(groups):
            not_yet = [c for c in group if looked.get(c) is False]
            fuller += [c for c in not_yet if _before(excerpt, c[0], latest)]
            latest = max(latest, group[0][0])
        _add_other_numbers(excerpt, index, fuller, cut)
        # one that holds the fuller part leaves out those that hold only the words after it
        fullest = min(cut.values(), default=0)
        cut = {rid: at for rid, at in cut.items() if at == fullest}
    return Outcome(cut=cut, behind=behind)


# ---------------------------------------------------------------- verification


def _valid_spans(spans: Sequence[tuple[int, int]], length: int) -> bool:
    prev = 0
    for a, b in spans:
        if a < prev or b <= a or b > length:
            return False
        prev = b
    return True


def verify(excerpt: str, body: str, m: Found) -> bool:
    """Re-check a match against the stored text, independently of how it was found."""
    if not m.spans or len(m.spans) != len(m.excerpt_spans):
        return False
    if not _valid_spans(m.spans, len(body)) or not _valid_spans(m.excerpt_spans, len(excerpt)):
        return False
    held = ((a, b) for a, b in texts_of(body) if a <= m.spans[0][0] and m.spans[-1][1] <= b)
    start, end = next(held, (0, 0))
    if not end:
        return False  # words of two texts are no quotation of either
    after = excerpt[m.excerpt_spans[-1][1] :]
    if WORD_RE.search(after) and not (
        _time_only(after) and not WORD_RE.search(around(body, m.spans)[1])
    ):
        return False  # only a printed time may be set aside there, and only at the message's end
    for (a, b), (c, d) in zip(m.excerpt_spans, m.spans, strict=True):
        x, y = excerpt[a:b], body[c:d]
        if not any(ch.isalnum() for ch in x) or not _aligned(body, c, d):
            return False
        if cuts_short(body[start:end], c - start, d - start):
            return False
        if m.method is MatchMethod.EXACT:
            ok = x == y
        elif m.method is MatchMethod.TOLERANT:
            ok = fold(x).text == fold(y).text
        elif m.method is MatchMethod.TRANSLITERATION:
            ok = (has_cyrillic(x) or has_cyrillic(y)) and (
                fold(x, "transliteration").text == fold(y, "transliteration").text
            )
        else:
            ok = False
        if not ok:
            return False
    return True


def omitted(body: str, spans: Sequence[tuple[int, int]]) -> list[str]:
    """The message text between consecutive matched pieces: what the exhibit left out."""
    return [body[spans[i][1] : spans[i + 1][0]] for i in range(len(spans) - 1)]
