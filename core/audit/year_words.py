"""The ways a document writes a year beside the plain "2025", and the years that date nothing.

A claim's day with no year ("On June 2") takes the year its paragraph states, and only where the
paragraph states one. So whatever may be another year keeps the day from being read: "FY2025",
"30MAY25", "'25", "25-26", "twenty twenty-five", "last year". A list of such words is never whole,
so each entry is a shape (two digits after an apostrophe, two digits that end a date), not one
spelling.

A closed list is let through (`undated`), since nearly every affidavit holds it and it dates nothing
the claim says: a date of birth, a vehicle's or a weapon's model year, and the number of a badge,
report, exhibit, room or suite.
"""

from __future__ import annotations

import re
import unicodedata

# A year these words name without a number code reads ("last year"): it is no year of a date.
UNNAMED = 0

_MONTH = (
    r"(?:january|february|march|april|may|june|july|august|september|october|november|december"
    r"|jan|feb|mar|apr|jun|jul|aug|sept|sep|oct|nov|dec)"
)
_APOSTROPHE = "'\u2018\u2019"
_DATE = (
    rf"(?:\d{{1,2}}[./-]\d{{1,2}}[./-]\d{{2,4}}|\d{{4}}-\d\d-\d\d"
    rf"|(?:\d{{1,2}}\s+)?{_MONTH}\b\.?(?:\s+\d{{1,2}}(?:st|nd|rd|th)?)?,?\s+(?:of\s+)?\d{{4}}"
    rf"|(?:19|20)\d\d|[{_APOSTROPHE}]\d\d)(?!\d)"
)
_MAKES = (
    "acura|audi|bmw|buick|cadillac|chevrolet|chevy|chrysler|dodge|ducati|fiat|ford|freightliner|gmc"
    "|harley|honda|hyundai|infiniti|jaguar|jeep|kawasaki|kenworth|kia|land rover|lexus|lincoln"
    "|mazda|mercedes|mini|mitsubishi|nissan|peterbilt|pontiac|porsche|ram|range rover|subaru|suzuki"
    "|tesla|toyota|volkswagen|volvo|vw|yamaha|beretta|colt|glock|kimber|mossberg|remington|ruger"
    "|sig sauer|smith & wesson|springfield|taurus|winchester"
)
_COLORS = (
    "black|white|silver|gr[ae]y|red|blue|green|gold|tan|brown|beige|maroon|orange|yellow|purple"
    "|dark|light"
)
_PLACE = "county|park|city|avenue|ave|street|st|road|rd|police|parish|township|high|school"
# A number that is not itself a date ("Report 2025-05-30", "Exhibit 2025/5/3", "Report 30MAY25")
_NUMBER = (
    r"(?!\d{4}(?:[./-]\d{1,2}[./-]\d{1,2}|/\d{1,2})(?!\d)|\d{1,2}[./-]\d{1,2}[./-]\d"
    rf"|(?:\d{{1,2}}|\d{{4}},?)[\s-]*{_MONTH}|(?:19|20)\d\d(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01])(?!\d))"
    r"\d[\w-]*"
)
# In each, the words before the group `b` lead to the year, and `b` (or the whole) is blanked.
_UNDATED = [
    re.compile(x, re.IGNORECASE)
    for x in (
        r"\b(?:d\.?o\.?b\.?|date\s+of\s+birth|birth\s*date|born)(?![a-z])"
        rf"(?:[\s:,()-]|\b(?:is|was|of|on|in|about|approximately)\b)*{_DATE}",
        # a vehicle or a weapon: "a silver 2019 Honda", never "On March 3, 2025 Ford said"
        rf"(?:^|[(;:]\s*|\b(?:an?|the|his|her|their|one|{_COLORS})\s+)(?P<b>(?:19|20)\d\d)"
        rf"(?=\s+(?:(?:{_COLORS})\s+)*(?:{_MAKES})\b(?!\s+(?:{_PLACE})\b))",
        r"\bmodel\s+(?:year\s+)?(?:19|20)\d\d\b",
        r"\b(?:colt|springfield|kimber|m)[\s-]?1911\b|\b1911(?=[\s-]+(?:style|pistol|handgun)\b)",
        r"\b(?:badge|report|exhibit|room|suite)s?(?:\s+(?:numbers?|nos?\.?))?\s*[:#]?\s*" + _NUMBER,
    )
]

_ONES = {
    w: i
    for i, w in enumerate(
        "one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen "
        "sixteen seventeen eighteen nineteen".split(),
        start=1,
    )
}
_TENS = {
    w: 10 * i
    for i, w in enumerate("twenty thirty forty fifty sixty seventy eighty ninety".split(), start=2)
}
_UNIT = "|".join(sorted(_ONES, key=len, reverse=True))
_TEN = "|".join(_TENS)
_ROMAN = {"I": 1, "V": 5, "X": 10, "L": 50, "C": 100, "M": 1000}
_NOT_MORE = r"(?![\d:])"

# Each may be a year of two digits (`y`), a whole one (`n`), one in words (`c`, `t`, `u`), or one
# with no number.
_SHAPES = [
    re.compile(x, re.IGNORECASE)
    for x in (
        # "'25", "FY'25", "Q3'25"; not a height, "5'11"
        rf"(?<!(?<!\w)[4-7])[{_APOSTROPHE}](?P<y>\d\d){_NOT_MORE}",
        rf"(?<![a-z])(?:s?f|c|a|t)y[\s-]?(?P<y>\d\d){_NOT_MORE}",
        rf"\b(?:fiscal|calendar|tax|school)\s+(?:year\s+)?(?P<y>\d\d){_NOT_MORE}",
        rf"(?<![a-z\d])(?:[qh][1-4]|[1-4][qh])[\s/-]?(?P<y>\d\d){_NOT_MORE}",
        rf"(?<![a-z\d])[qh](?P<y>\d\d){_NOT_MORE}(?![a-z])",
        # "30MAY25", "30 May 25", "May-25", "May 30, 25."
        rf"\d{{1,2}}(?:st|nd|rd|th)?[\s./-]*(?:of\s+)?{_MONTH}\b\.?[\s,./-]*(?P<y>\d\d){_NOT_MORE}",
        rf"\d{{1,2}}{_MONTH}(?P<y>\d\d){_NOT_MORE}",
        rf"\b{_MONTH}[-/](?P<y>\d\d){_NOT_MORE}",
        rf"\b{_MONTH}\b\.?\s+\d{{1,2}}(?:st|nd|rd|th)?,\s+(?P<y>\d\d){_NOT_MORE}(?=\s*(?:[.,;)]|$))",
        # "5/30/25", "30.05.25", "25-05-30"
        *(
            rf"(?<![\d{x}])\d{{1,2}}{x}\d{{1,2}}{x}(?P<y>\d\d)(?!\d|{x}\d)"
            for x in ("/", r"\.", "-")
        ),
        r"(?<![\d./-])(?P<y>1[3-9]|[2-9]\d)-(?:0[1-9]|1[0-2])-\d\d(?![\d-])",
        r"(?<!\d)(?P<n>(?:19|20)\d\d)(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01])(?!\d)",
        # a federal case number, "2:25-mj-00042", "25 Cr. 123"
        r"(?<!\d)(?P<y>\d\d)-(?!" + _MONTH + r"-)[a-z]{1,4}-\d+",
        r"(?<![\d:])(?P<y>\d\d)\s+(?:cr|civ|mag|misc)\b\.?\s+\d+",
        rf"\b(?P<c>twenty|nineteen)[\s-]+(?:(?:oh|o)[\s-]+)?(?P<t>{_TEN}|{_UNIT})(?:[\s-](?P<u>{_UNIT}))?\b",
        rf"\btwo\s+thousand(?:\s+and)?[\s-]+(?P<t>{_TEN}|{_UNIT})(?:[\s-](?P<u>{_UNIT}))?\b(?!\s+hundred)",
        r"\b(?:last|previous|prior|preceding|next|following|coming)\s+(?:calendar\s+|fiscal\s+)?years?\b",
        r"\byears?\s+(?:earlier|before|prior|ago|later|after|afterwards?|previous(?:ly)?)\b",
    )
]
_ROMAN_RE = re.compile(r"\b(?:MCM[XLVIC]+|MM[XVI]+)\b")
# "25-26", "25/26" and "23-25": years. "10-11 p.m." is a clock time, "20-25 calls" a number
_SPAN_RE = re.compile(r"(?<![\d./:$-])(\d\d)[/\u2013-](\d\d)(?![\d./:-]*\d)")
_THINGS_RE = re.compile(r"\s*(?:%|(?:[a-z]+\s+)?[a-z]+s\b)")
# an inch mark ("5'11\"") opens no quote
_DOUBLE_QUOTED_RE = re.compile(
    r"(?<![^\s(\[\u2013\u2014-])[\"\u201c\u201f][^\"\u201c\u201d\u201f]*[\"\u201d]"
)


def plain(text: str) -> str:
    """The text in plain digits and letters, with the years that date nothing blanked."""
    out = unicodedata.normalize("NFKC", text)
    for rx in _UNDATED:
        out = rx.sub(_blank, out)
    return out


def _blank(m: re.Match[str]) -> str:
    whole, b = m.group(0), m.groupdict().get("b")
    return whole[: -len(b)] + "_" * len(b) if b else "_" * len(whole)


def others(text: str) -> set[int]:
    """The years the text (`plain`) may write in another way than four plain digits, outside double
    quotes; `UNNAMED` for one it names without its number. The mark before "'25" also opens a quote,
    so words in single marks are read."""
    text = _DOUBLE_QUOTED_RE.sub(lambda m: " " * len(m.group(0)), text)
    out: set[int] = set()
    for rx in _SHAPES:
        for m in rx.finditer(text):
            got = m.groupdict()
            if got.get("y"):
                out.add(_whole(int(got["y"])))
            elif got.get("n"):
                out.add(int(got["n"]))
            elif got.get("t"):
                if (year := _in_words(got)) is not None:
                    out.add(year)
            else:
                out.add(UNNAMED)
    for m in _ROMAN_RE.finditer(text):
        n = [_ROMAN[c] for c in m.group(0)]
        out.add(sum(-a if a < b else a for a, b in zip(n, [*n[1:], 0], strict=True)))
    for m in _SPAN_RE.finditer(text):
        a, b = int(m[1]), int(m[2])
        if a > 12 and (b == a + 1 or (b > a and not _THINGS_RE.match(text, m.end()))):
            out |= {_whole(a), _whole(b)}
    return out


def _whole(two: int) -> int:
    return two + (2000 if two < 70 else 1900)


def _in_words(got: dict[str, str | None]) -> int | None:
    """ "twenty twenty-five" is 2025; "twenty five" is no year."""
    t, u = str(got["t"]).lower(), str(got.get("u") or "").lower()
    century = 1900 if str(got.get("c") or "").lower() == "nineteen" else 2000
    if t in _TENS:
        return century + _TENS[t] + _ONES.get(u, 0)
    if got.get("c") and _ONES[t] < 10:
        return None
    return century + _ONES[t]
