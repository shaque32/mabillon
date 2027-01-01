"""What an exhibit or a document prints beside the words it quotes: a name or a time in front of
them or above them, a time after them, and the quotation marks around them.

Part of the citation tracer (check_counts.py and case_exhibits.py use it); imports nothing from
core/ or ui/.
"""

from __future__ import annotations

import re
import unicodedata

LABEL = 120  # a name or time printed in front ends within this many characters
FEW = 4  # words of a name printed on a line of its own

_MONTH = (
    "(?:january|february|march|april|may|june|july|august|september|october|november|december"
    r"|jan|feb|mar|apr|jun|jul|aug|sept?|oct|nov|dec)\.?"
)
_ZONE = r"(?:(?:utc|gmt)(?: ?[+−-]\d{1,2}(?::?\d{2})?)?|[ecmp][sd]t)"
_CLOCK = re.compile(
    rf"(?<![\w:])\d{{1,2}}(?::\d{{2}}){{1,2}}(?![\d:])(?:\s?[ap]\.?m\b\.?)?(?:\s?\(?{_ZONE}\b\)?)?",
    re.IGNORECASE,
)
_DATE = re.compile(
    rf"(?<!\w)(?:\d{{1,4}}([/.-])\d{{1,2}}\1\d{{2,4}}|{_MONTH}\s+\d{{1,2}}(?:st|nd|rd|th)?(?:,?\s+"
    rf"\d{{4}})?|\d{{1,2}}\s+{_MONTH}(?:,?\s+\d{{4}})?)(?!\w)",
    re.IGNORECASE,
)
_DAY = (
    r"\b(?:mon(?:day)?|tues?(?:day)?|wed(?:nesday|nes)?|thu(?:rsday|rs)?|fri(?:day)?"
    r"|sat(?:urday|ur)?|sun(?:day)?|today|yesterday)\b"
)
_SPACE = r"[\s,.()\[\]|·•–—-]*"
_AT = "\x00"  # where a time stood
LABEL_END = re.compile(r"[:\])>|]\s+|\s[-–—]\s+")
CUT = re.compile(r"\[\s*(?:…|\.\s?\.\s?\.)\s*\]|…|\.(?:\.|\s\.(?!\d)){2,}")
_PAIRS = frozenset(('""', "“”", "„“", "«»", "''", "‘’"))
_WORD = re.compile(r"[^\W_]+")


def words(text: str) -> list[str]:
    """A text's words, letter case, the shape of a letter and every mark aside, and any character
    nobody sees, which can stand inside a word."""
    if not text.isascii():
        text = "".join(ch for ch in text if unicodedata.category(ch) != "Cf")
    return _WORD.findall(unicodedata.normalize("NFKC", text).casefold().replace("’", "'"))


def several(text: str) -> bool:
    """Whether a text is of more than one word, "½" being one."""
    return len(_WORD.findall(text)) > 1


def without_times(text: str, days: bool = False) -> str:
    """The text without its times and dates. A day goes when it stands beside one at the start or
    the end of the text, where it is printed with it; days: every day goes."""
    text = _DATE.sub(_AT, _CLOCK.sub(_AT, text))
    if days:
        text = re.sub(_DAY, " ", text, flags=re.IGNORECASE)
    else:
        edge = _SPACE.replace(r"\s", r"\s\x00")
        text = re.sub(rf"^({edge}){_DAY}(?={_SPACE}{_AT})", r"\1", text, flags=re.IGNORECASE)
        text = re.sub(rf"({_AT}{_SPACE}){_DAY}(?={_SPACE}$)", r"\1", text, flags=re.IGNORECASE)
    return text.replace(_AT, " ")


def unwrapped(text: str) -> str:
    text = text.strip()
    while len(text) > 1 and text[0] + text[-1] in _PAIRS:
        text = text[1:-1].strip()
    return text


def shapes(text: str) -> list[str]:
    """A part's words as a message may hold them: without the quotation marks around them, then
    without each mark that closes them, up to a space."""
    text = unwrapped(text)
    out = [text]
    while text and text[-1] in ".,;:!?":
        text = text[:-1]
        out.append(unwrapped(text))
    return out


def opening(text: str, a: int, said: str) -> int:
    """Where in a part the words of a piece of it start, past a quotation mark that opens them."""
    return text.index(unwrapped(said), a)


def only_label(above: str) -> bool:
    """Whether a text is no more than what is printed above a message: a time or a date, with a
    name of a few words at most. A word in small letters is a sentence's."""
    named = [w for w in without_times(above, days=True).split() if words(w)]
    small = any(w.lstrip("([{<\"'“‘«*•·-–—")[:1].islower() for w in named)
    timed = _CLOCK.search(above) or _DATE.search(above)
    return timed is not None and len(named) <= FEW and not small


def times(text: str) -> list[tuple[int, int]]:
    """Where a text's times and dates stand."""
    return [m.span() for rx in (_CLOCK, _DATE) for m in rx.finditer(text)]


def cores(text: str) -> list[str]:
    """The words a part may quote: all of it, what follows each label it starts with, and
    each of those without the times after it."""
    starts = [0, *(m.end() for m in LABEL_END.finditer(text[:LABEL]))]
    for m in re.finditer("\n", text[:LABEL]):
        if only_label(text[: m.start()]):
            starts.append(m.end())
    return [text[a:] for a in sorted(set(starts))]


def ends(text: str) -> list[str]:
    """A text without the time or times printed at its end, one less each."""
    out: list[str] = []
    shut = _CLOCK.sub(lambda m: "\x01" * len(m[0]), text)
    timed, end = False, len(text)
    spots = [(*m.span(), True) for m in _CLOCK.finditer(text)]
    spots += [(*m.span(), False) for m in _DATE.finditer(shut)]
    for a, b, clock in sorted(spots, reverse=True):
        if words(text[b:end]):
            break
        timed, end = timed or clock, a
        if timed:
            out.append(text[:a].rstrip(" \t\r\n\f\v([|·•-–—"))
    return out
