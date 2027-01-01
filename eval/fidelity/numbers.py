"""Where the numbers of a text are, each whole as a reader takes it: "2.5", "$500", "5-6",
"555-1234", "2 1/2", "50 %". Words quoted from a text that begin or end inside one of them say
another number than the text does.

Part of the citation tracer (signs.py uses it); imports nothing from core/ or ui/ on purpose. What
is one number is a rule of the product's (#401), read here a sign at a time:
- a plus or minus sign in front, not after a word or a dash, nor before a clock's time, nor where
  it opens a line of a list;
- a currency sign on either side, also a space apart; between two numbers, a space from both, it is
  of neither; a percent sign behind;
- digits with the marks of one number between them: a clock, a date, thousands, decimals;
- a fraction after a whole number. After a word of time ("at 8 1/4") it may be a date, so there it
  counts only with a measure behind it;
- two of these joined by a dash, an apostrophe or a space that holds a number together.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Sequence
from functools import lru_cache

from eval.fidelity.word_numbers import cuts_word

_LINE = "\n\r\v\f\x85\u2028\u2029"
_HOLDS = "\u00a0\u2007\u2009\u202f"  # spaces no line is broken at
_HOLD = "\u00a0"
_SHAPES = {
    **dict.fromkeys("‘’‚‛′`´ʼ", "'"),
    **dict.fromkeys("“”„‟«»″", '"'),
    **dict.fromkeys("‐‑‒–−", "-"),
    **dict.fromkeys("—―", "—"),  # it parts two clauses
    **{"٪": "%", "٫": ".", "٬": ",", "\u2044": "/"},
}
_GAP = r"[^\S\n]"

_CLOCK = re.compile(rf"\d{{1,2}}(?::\d{{2}}|{_GAP}?[ap]\.?m\b)", re.IGNORECASE)
_MONEY = f"[{''.join(c for c in map(chr, range(0x3000)) if unicodedata.category(c) == 'Sc')}]"
_NO_CENTS = r"(?!\d|[.,]\d\d(?!\d))"
_DIGITS = [  # the first of these that fits
    re.compile(x)
    for x in (
        rf"(?<!{_MONEY})\d+(?:-\d+){{2,}}{_NO_CENTS}",  # 12-25-2026, 212-555-0199
        rf"(?<!{_MONEY})\d{{3}}-\d{{4}}{_NO_CENTS}",  # 555-1234, not 900-1200.50
        r"\d+(?::\d+){2,}(?:\.\d+)?",  # 8:30:05.5
        r"\d+:\d+",
        r"\d+(?:[/⁄]\d+)+",  # 12/25/2026
        r"\d{1,3}(?:,\d{3})+(?!\d)(?!,\d{3})(?:\.\d+)?",  # 1,500.50
        r"\d{1,2}(?:,\d{2})+,\d{3}(?!\d)",  # 1,50,000
        r"\d{1,3}(?:\.\d{3})+,\d+",  # 1.500,50
        r"\d+(?:\.\d+)+",  # 2.5, 12.25.2026
        r"(?<!\d,)\d{1,3},\d{1,6}(?!\d)(?!,\d|:\d\d)",  # 2,5, not 2,3,4
        r"(?<!\d,)\d{4,},\d{1,3}(?![\d/:])(?!,\d)",  # 1500,50, not 4821,3390
        r"\d+",
    )
]
_LETTERS = re.compile(r"[^\W_]*")  # "8:30pm", "2kg"
_SIGN = "[\u00bc-\u00be\u2150-\u215e]"  # "½" and its like
_WHOLE = r"\d+(?:,\d{3})*"
_WITH_SIGN = re.compile(rf"(?:{_WHOLE}{_GAP}?)?{_SIGN}")
_COMMON = re.compile(rf"{_WHOLE}{_GAP}(?:1/[2348]|2/3|3/[48]|[57]/8)(?![\d/])")
_ANY = re.compile(rf"{_WHOLE}{_GAP}\d{{1,2}}/\d{{1,3}}(?![\d/])")
_TIME_WORDS = frozenset(
    "at by on till til until before after from since around about abt today tonight tomorrow tmrw"
    " monday tuesday wednesday thursday friday saturday sunday mon tue tues wed thu thurs fri sat"
    " sun в во к до после около с на".split()
)
_MEASURES = re.compile(
    r"(?:k|kgs?|kilos?|kilograms?|g|gs|grams?|mgs?|milligrams?|oz|ounces?|lbs?|pounds?|tons?"
    r"|tonnes?|bricks?|bags?|blocks?|units?|pieces?|pcs|packs?|packets?|box|boxes|cases?|bottles?"
    r"|pills?|tabs?|tablets?|caps?|capsules?|zips?|stacks?|racks?|bands?|quarts?|qts?|pints?"
    r"|gallons?|cups?|liters?|litres?|hours?|hrs?|minutes?|mins?|seconds?|secs?|days?|weeks?"
    r"|months?|years?|yrs?|miles?|kms?|kilometers?|kilometres?|meters?|metres?|cms?|centimeters?"
    r"|mms?|feet|foot|ft|inch|inches|yards?|acres?|dozen|hundred|thousand|million|mil|billion|bil"
    r"|grand|percent|pct|dollars?|bucks?|euros?|pesos?"
    r"|кг|кило|килограмм\w*|г|гр|грамм\w*|л|литр\w*|шт|штук\w*|пакет\w*|час\w*|ч|минут\w*|мин|день"
    r"|дня|дней|недел\w*|месяц\w*|год\w*|лет|км|метр\w*|тысяч\w*|тыс|миллион\w*|млн|руб\w*"
    r"|доллар\w*|баксов|процент\w*)\b",
    re.IGNORECASE,
)


def money(ch: str) -> bool:
    return ch != "" and unicodedata.category(ch) == "Sc"


def _space(ch: str) -> bool:
    return ch.isspace() and ch != "\n"


def _word(ch: str) -> bool:
    return re.match(r"\w", ch) is not None


def _digit(ch: str) -> bool:
    return re.match(r"\d", ch) is not None


def plain(text: str) -> tuple[str, list[int]]:
    """The text with each mark in its plain shape and spaces in a row as one, its lines kept, and
    the place each character came from."""
    out: list[str] = []
    at: list[int] = []
    for i, ch in enumerate(text):
        if ch in _LINE:
            said = "\n"
        elif unicodedata.category(ch) == "Cf" or 0xFE00 <= ord(ch) <= 0xFE0F:
            continue
        elif ch.isspace():
            if out and out[-1] in (" ", _HOLD):
                out[-1] = " "
                continue
            said = _HOLD if ch in _HOLDS else " "
        elif ch in _SHAPES:
            said = _SHAPES[ch]
        else:
            said = unicodedata.normalize("NFKC", ch)
            said = ch if "\u2044" in said else "".join(_SHAPES.get(c, c) for c in said)
        out += said
        at += [i] * len(said)
    return "".join(out), at


def _no_list(text: str) -> str:
    """The text with the dashes that open the lines of a list out of the way. A dash that opens
    the text and no other line may be a minus sign."""
    lines = text.split("\n")
    opens = [k for k, x in enumerate(lines) if re.match(r"[ \u00a0]?-", x)]
    if opens in ([], [0]):
        return text
    return "\n".join(x.replace("-", "—", 1) if k in opens else x for k, x in enumerate(lines))


def _starts(t: str, i: int) -> list[int]:
    """Where the digits may start of a number whose signs start here, the most signs first."""
    before = t[i - 1] if i else ""
    out = []
    signed = [i]
    if t[i] in "+-" and not (_word(before) or before == "-"):
        if t[i] == "+" or not _CLOCK.match(t, i + 1):
            signed = [i + 1, i]
    for k in signed:
        if money(t[k : k + 1]):
            out += [k + 2] if t[k + 1 : k + 2] in ("+", "-") else []
            out.append(k + 1)
            ahead = t[k - 1] if k else ""
            further = t[k - 2] if k > 1 else ""
            if _space(t[k + 1 : k + 2]) and not _digit(ahead):
                out += [] if _space(ahead) and _digit(further) else [k + 2]
        out.append(k)
    return out


def _digits(t: str, k: int) -> int:
    """Where the digits that start here end, with their fraction and the letters on them, or 0."""
    before = t[k - 1] if k else ""
    if not _word(before) and not (k > 1 and before in ".,:/" and _digit(t[k - 2])):
        if m := _WITH_SIGN.match(t, k):
            return m.end()
        if (m := _COMMON.match(t, k)) and not _after_time(t, k):
            return m.end()
        if (m := _ANY.match(t, k)) and _measured(t, m.end()):
            return m.end()
    if t[k : k + 1] == "." and not (_word(before) or before == "."):
        k += 1
    return written(t, k)


def written(t: str, k: int) -> int:
    """Where one number with no space in it ends that starts here, with the letters on it, or 0."""
    m = next((m for x in _DIGITS if (m := x.match(t, k))), None)
    return _LETTERS.match(t, m.end()).end() if m else 0  # type: ignore[union-attr]


def _after_time(t: str, k: int) -> bool:
    """Whether a word of time, or "@", stands in front."""
    if k and t[k - 1] == "@":
        return True
    if not (k and _space(t[k - 1])):
        return False
    m = re.search(r"\w+$|@$", t[max(0, k - 40) : k - 1])
    return m is not None and (m[0] == "@" or m[0].casefold() in _TIME_WORDS)


def _measured(t: str, k: int) -> bool:
    k += _space(t[k : k + 1])
    if money(t[k : k + 1]):
        after = k + 1 + _space(t[k + 1 : k + 2])
        return not _digit(t[after : after + 1]) and not _digit(t[k + 1 : k + 2])
    return t[k : k + 1] in ("%", "‰") or _MEASURES.match(t, k) is not None


def _behind(t: str, k: int) -> int:
    """Where the number ends with the currency or percent sign behind it."""
    if money(t[k : k + 1]):
        return k if _digit(t[k + 1 : k + 2]) else k + 1
    gap = _space(t[k : k + 1])
    if t[k + gap : k + gap + 1] in ("%", "‰"):
        return k + gap + 1
    if gap and money(t[k + 1 : k + 2]):
        after = k + 2 + _space(t[k + 2 : k + 3])
        return k if _digit(t[after : after + 1]) or _digit(t[k + 2 : k + 3]) else k + 2
    return k


def _one(t: str, i: int) -> int:
    if i >= len(t):
        return 0
    return next((_behind(t, end) for k in _starts(t, i) if (end := _digits(t, k))), 0)


def _joined(t: str, k: int) -> bool:
    """Whether what stands here joins two numbers into one."""
    if t[k : k + 1] == "-":
        return True
    if not (_digit(t[k - 1]) and _digit(t[k + 1 : k + 2])):
        return False
    return t[k] == "'" or t[k] == _HOLD and re.match(r"\d{3}(?!\d)", t[k + 1 :]) is not None


@lru_cache(maxsize=4096)
def numbers(text: str) -> tuple[tuple[int, int], ...]:
    """The first and last place of each number of a text."""
    t, at = plain(text)
    t = _no_list(t)
    out, i = [], 0
    while i < len(t):
        if not (end := _one(t, i)):
            i += 1
            continue
        while _joined(t, end) and (more := _one(t, end + 1)):
            end = more
        out.append((at[i], at[end - 1] + 1))
        i = end
    return tuple(out)


# "1 500", "20 000 000": one to three digits, then a space and three more, once or several times,
# which may be one number or several. In a phone number ("555 010 2233", "1 555-010-2233") or
# behind a clock or a date they are no such thing.
_IN_THREES = re.compile(
    r"(?<!\d)(?<!\d[.,:/'-])\d{1,3}(?:[ \u00a0]\d{3})+"
    r"(?!\d|[-/]\d|[.,]\d{3}|[ \u00a0]\d{3,4}(?!\d))"
)
# what parts the groups of a long number, and how many digits say which number it is
_DASHED = "[-/‐-–−]"
_PART = rf"(?:\)?(?:[^\S\r\n]+|{_DASHED})\(?|[()])"
_ENOUGH = 7


@lru_cache(maxsize=4096)
def in_threes(text: str) -> tuple[tuple[int, int], ...]:
    """The first and last place of each run of groups of digits that spaces may hold together."""
    t, at = plain(text)
    return tuple((at[m.start()], at[m.end() - 1] + 1) for m in _IN_THREES.finditer(t))


def _decimals(text: str, dot: int) -> bool:
    """Whether the dot at this place opens the last one or two digits of a number."""
    m = re.compile(r"\d+").match(text, dot + 1)
    return bool(m and len(m[0]) < 3 and not re.match(r"\.\d", text[m.end() :]))


def count_digits(quote: str, behind: bool = False) -> int:
    """How many digits a quote opens with, or with behind closes with, in groups parted by a space,
    a dash, a slash, a bracket or a dot. Decimals at the end do not count for an opening one, but
    for a number with two dots or more and nothing else in it."""
    if behind:
        m = re.search(rf"(?:\d+(?:{_PART}|\.))*\d+$", quote[-60:])
        return sum(map(_digit, m[0])) if m else 0
    if m := re.match(r"\d+(?:\.\d+){2,}(?!\.?\d)", quote):
        return sum(map(_digit, m[0]))
    group, end = re.compile(r"\d+"), 0
    count, parted = 0, re.compile(rf"{_PART}(?=\d)|\.(?=\d)")
    while m := group.match(quote, end):
        count += len(m[0])
        gap = parted.match(quote, m.end())
        if not gap or gap[0] == "." and _decimals(quote, gap.start()):
            break
        end = gap.end()
    return count


@lru_cache(maxsize=4096)
def _round(said: str) -> bool:
    return re.search(rf"(?:^|\D)\d{{1,3}}(?:{_PART}\d{{3}})*(?:{_PART}000){{2}}$", said) is not None


def parts_long(text: str, at: int, x: int, y: int) -> bool:
    """Whether a place inside the number text[x:y] is a break between two groups of its digits. A
    phone number is quoted without its first or last ones ("612 345 678" of "+34 612 345 678"), or
    without its "+"; an amount is not: one that ends in two groups of 000 has no such break."""
    said = text[x:y]
    if said[-3:] == "000" and _round(said):
        return False
    front = text[max(0, x - 1, at - 60) : at]
    if _digit(text[at : at + 1]) and re.search(rf"(?:\d{_PART}|\){_DASHED}|\+|[\d)]\.)$", front):
        return True
    if re.match(rf"{_PART}\d", text[at:y]):
        return True
    more = said.count(".") > 1 or not _decimals(text[:y], at)
    return more and re.match(r"\.\d", text[at:y]) is not None


def cuts(text: str, a: int, b: int) -> bool:
    """Whether a run of a text starts or ends inside a number of it, in digits or in words, inside
    a word at its apostrophe, or between two groups of digits that may be one. With seven digits of
    a long number or more, up to a break between two of its groups, it does not cut that number."""
    if cuts_word(text, a, b):
        return True
    for x, y in (*numbers(text), *in_threes(text)):
        for at, behind in ((a, False), (b, True)):
            if x < at < y and not (
                count_digits(text[a:b], behind) >= _ENOUGH and parts_long(text, at, x, y)
            ):
                return True
    return False


def enough(said: Sequence[str], behind: bool = False) -> bool:
    """Whether the words and numbers of a quote open, or close, with so many digits."""
    return count_digits(" ".join(said), behind) >= _ENOUGH
