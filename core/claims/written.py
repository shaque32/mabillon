"""Numbers, dates, times, telephone numbers and labels a claim writes and its paragraph does not.

`digit_runs` (core/audit/_llm_json.py) asks only whether each run of digits stands somewhere in the
paragraph. So "9:11" passed where the paragraph has 9:05 and 11 calls, "9:05 a.m." for 9:05 p.m.,
"March 9" for March 5, "2 calls" because of "2:11 p.m.", and a number written as a word ("four
missed calls") was never read (planting test, 2026-12-24). These rules read each of them whole.
They only mark: extract.names_not_in adds what they find to the words the Set up page shows and
Accept all leaves to the expert, so a rule that is too strict costs a look, never a claim.

They compare what is written, never what it means: "9 p.m." is not matched to "2100 hours", and a
number the paragraph writes about something else is not caught ("12 calls, 9 of them missed" read
as "9 calls").
"""

from __future__ import annotations

import re
from collections.abc import Iterator

# ---------------------------------------------------------------- phone and item labels

LABEL_NOUNS = (
    "phone|item|device|exhibit|handset|tablet|laptop|computer|sim|line|target|subject|cell|"
    "mobile|telephone"
)
_MARK = r"\d{1,3}[A-Za-z]?|[A-Z]|[IVX]{2,4}|[b-hj-z]"
_JOIN = r"\s*(?:,\s*(?:and|or)\b|,|&|/|\band\b|\bor\b|\bthrough\b|\bto\b|-|–)\s*"
# "Item 2", "phone-C", "Item #2", "Exhibit No. 12", "Phones A, B and C", "Items 1 through 4"
LABEL = re.compile(
    rf"(?<![\w-])(?P<noun>(?i:{LABEL_NOUNS}))(?P<many>s)?(?:[\s-]+|(?=\d))"
    rf"(?:(?:#|(?i:nos?\.|number))\s*)?"
    rf"(?P<marks>(?:{_MARK})(?(many)(?:{_JOIN}(?:{_MARK}))*))(?![\w]|[-.:/,]\d)"
)
_ONE_MARK = re.compile(rf"(?<!\w)(?:{_MARK})(?!\w)")


def labels(text: str) -> Iterator[tuple[str, str, str]]:
    """Each phone or item label with its letter or number, one by one: (noun as written, mark,
    noun and mark folded for comparing). A list or a range counts only after a plural ("Items 1
    and 3"): in "Item 1 and 3 messages" the 3 is a count."""
    for m in LABEL.finditer(text):
        noun = m.group("noun")
        marks = _ONE_MARK.findall(m.group("marks"))
        if not m.group("many"):
            marks = marks[:1]
        elif re.search(r"\bthrough\b|\bto\b|-|–", m.group("marks")) and len(marks) == 2:
            if all(k.isdigit() for k in marks) and int(marks[0]) < int(marks[1]):
                # the ends as written, and those between padded as the first is ("01 through 12")
                wide = len(marks[0]) if marks[0].startswith("0") else 0
                between = range(int(marks[0]) + 1, int(marks[1]))
                marks = [marks[0], *(str(n).zfill(wide) for n in between), marks[1]]
            elif all(len(k) == 1 and k.isupper() for k in marks):
                marks = [chr(n) for n in range(ord(marks[0]), ord(marks[1]) + 1)]
        for k in marks:
            yield noun, k, f"{noun.casefold()} {k.casefold()}"


_NAMES_THEM = re.compile(
    rf"\b(?P<noun>(?i:{LABEL_NOUNS}))s\b[^.;]{{0,300}}?\b(?:call|name|label|mark|refer\s+to)(?:ed|led|s)?\s+"
    rf"(?:them|these|those)\s+(?:as\s+)?(?P<marks>(?:{_MARK})(?:{_JOIN}(?:{_MARK}))+)(?!\w)"
)
_COLUMNS = re.compile(rf"[ \t]*(?P<noun>(?i:{LABEL_NOUNS}))[ \t]{{2,}}\S.*[ \t]{{2,}}\S")


def defined_labels(paragraph: str) -> set[str]:
    """Labels the paragraph defines without writing the noun beside each mark: "three phones ...
    I will call them A, B and C", and the first column of a table under its heading ("Exhibit",
    then "3A"). Written as a claim writes them ("Phone A", "Exhibit 3A")."""
    out = {
        f"{m.group('noun').capitalize()} {k}"
        for m in _NAMES_THEM.finditer(paragraph)
        for k in _ONE_MARK.findall(m.group("marks"))
    }
    lines = paragraph.splitlines()
    for i, line in enumerate(lines):
        if head := _COLUMNS.match(line):
            for row in lines[i + 1 :]:
                if cell := re.match(rf"[ \t]*({_MARK})[ \t]{{2,}}\S", row):
                    out.add(f"{head.group('noun').capitalize()} {cell.group(1)}")
    return out


_ROW = re.compile(r"\brow\s+(\d{1,3})(?!\w)", re.IGNORECASE)
_ROW_TIME = re.compile(r"(?<![\d:])\d{1,2}:\d{2}(?!\d)")


def without_row_numbers(text: str, paragraph: str) -> str:
    """The claim without each "row 3" that is right: counted from under the line of column names,
    that line of the table holds every time the claim gives. A table seldom numbers its rows."""
    rows = [line for line in paragraph.splitlines() if line.strip()]
    if (
        rows
        and re.match(r"\s*(?:Table|TABLE)\s+[\dA-Z]", rows[0])
        and not _ROW_TIME.search(rows[0])
    ):
        rows = rows[1:]  # its title
    if rows and not re.search(r"\d", rows[0]):
        rows = rows[1:]
    times = _ROW_TIME.findall(text)

    def right(m: re.Match[str]) -> str:
        n = int(m.group(1))
        fits = times and 1 <= n <= len(rows) and set(times) <= set(_ROW_TIME.findall(rows[n - 1]))
        return "row" if fits else m.group(0)

    return _ROW.sub(right, text)


# ---------------------------------------------------------------- apps

APP_NAMES = (
    r"(?:WhatsApp|Signal|Telegram|iMessage|Instagram|Snapchat|Facebook|Messenger|Wickr|WeChat"
    r"|Viber|Threema|Kik|Discord|FaceTime|Skype|TikTok)"
)
_APP = re.compile(rf"\b{APP_NAMES}(?=s?\b)")


# short names of an app; "WA" and "TG" only in capitals, since they are other things too
_SHORT = {
    "facebook": "fb",
    "instagram": "ig|insta",
    "snapchat": "snap",
    "imessage": "imsg",
}


_CAPITALS = {"whatsapp": re.compile(r"(?<!\w)WA(?!\w)"), "telegram": re.compile(r"(?<!\w)TG(?!\w)")}


def apps_not_in(text: str, paragraph: str) -> list[str]:
    """Each app the claim names and the document's words it was given do not have in any form. One
    they write another way ("Face Time", "What's App", "i-Message", "FB") is not here:
    extract.names_not_in marks it for the examiner."""
    have = paragraph.casefold()

    def written(app: str) -> bool:
        low = app.casefold()
        if low in _CAPITALS and _CAPITALS[low].search(paragraph):
            return True
        loose = r"[\s'’\x02\u00ad\u2010-]{0,3}".join(low)
        short = f"|{_SHORT[low]}" if low in _SHORT else ""
        return re.search(rf"\b{low}|(?<!\w)(?:{loose}{short})s?(?!\w)", have) is not None

    return [a for a in dict.fromkeys(_APP.findall(text)) if not written(a)]


# ---------------------------------------------------------------- numbers

_OWN_NUMBER = re.compile(r"\s*(\d{1,3})[.)]\s")  # the paragraph's own number is not a count
# a number, whole; the digits of a name ("CS-1", "SHA-256", "antduq.5") are part of the name
_NUMBER = re.compile(r"(?<!\w)(?<!\w[.-])[$€£]?(?<!\w)\d+(?:[.,:/⁄-]\d+)*")
_YEAR = re.compile(r"(?:19|20)\d\d")
_ONES = "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen " \
        "fifteen sixteen seventeen eighteen nineteen".split()  # fmt: skip
_TENS = "twenty thirty forty fifty sixty seventy eighty ninety".split()
_VALUE = {
    **{w: i for i, w in enumerate(_ONES)},
    **{w: (i + 2) * 10 for i, w in enumerate(_TENS)},
    **{"hundred": 100, "thousand": 1000, "million": 10**6, "dozen": 12, "twice": 2, "once": 1},
}
_ORDINAL = {
    **{"second": 2, "third": 3, "fifth": 5, "eighth": 8, "ninth": 9, "twelfth": 12},
    **{f"{w}th": i for i, w in enumerate(_ONES) if i in (4, 6, 7, 10, 11) or i > 12},
}
_NTH = re.compile(r"(?<![\w.,:/-])(\d{1,9})(?:st|nd|rd|th)(?!\w)")
_NUMBER_WORD = re.compile(r"(?<![\w])[a-z]+(?:-[a-z]+)*(?![\w])", re.IGNORECASE)
_UNSAID = frozenset({"one", "once"})  # "one of the messages": a word before it is a count


def _word_values(text: str) -> Iterator[tuple[str, int, bool]]:
    """Each number written as a word, its value, and whether it is an ordinal: "four",
    "twenty-three", "second"."""
    for m in _NUMBER_WORD.finditer(text):
        parts = m.group(0).casefold().split("-")
        ones = _VALUE.get(parts[-1])
        if len(parts) == 2 and parts[0] in _TENS and ones is not None and 0 < ones < 10:
            yield m.group(0), _VALUE[parts[0]] + ones, False
            continue
        for p in parts:
            w = p.removesuffix("s")
            if w in _VALUE or w in _ORDINAL:
                yield p, _VALUE.get(w, _ORDINAL.get(w, 0)), w in _ORDINAL


def _tokens(text: str) -> set[str]:
    """Every number of the paragraph whole ("9:05", "1,000", "$200"), and what may be read out of
    one: each end of a range or last part of a telephone number, the amount without its sign, a
    date's year."""
    out: set[str] = set()
    for t in _NUMBER.findall(text):
        ends = t.split("-")  # "10-31", "555-0142"; not a date or a law's number
        two = re.fullmatch(r"\d{1,3}-\d{1,4}", t)
        for part in (t, *(ends if two else ())):
            out |= {part, part.lstrip("$€£"), part.replace(",", "").lstrip("$€£")}
        if "/" in t or "-" in t or "." in t:
            out.update(p for p in re.split(r"[/.-]", t) if _YEAR.fullmatch(p))
    return out


def _numbers(text: str, para: str) -> Iterator[str]:
    """`para` with its own number, and both with their dates, times, telephone numbers and labels
    set aside, so "5 calls" is not written by "March 5", "9:05" or "Item 5"."""
    have = _tokens(_apart(para)) | set(_YEAR.findall(para))
    have |= {re.sub(r"\D", "", t)[-4:] for t in _TEL.findall(para)}
    values = {(v, nth) for _, v, nth in _word_values(para)}
    values |= {(int(t), False) for t in have if t.isdigit() and len(t) < 20}  # int() has a limit
    values |= {(int(t), True) for t in _NTH.findall(para)}
    text = _apart(text)
    for t in _NUMBER.findall(text):
        if t in have or t.replace(",", "") in have or all(p in have for p in t.split("-")):
            continue
        yield t
    for w, v, nth in _word_values(text):
        if (v, nth) not in values and w.casefold() not in _UNSAID:
            yield w


# ---------------------------------------------------------------- times of day

_TIME = re.compile(
    r"(?<![\d:.,/-])(?P<at>\d{1,2}(?::\d{2}){0,2})\s?(?P<ap>[ap])\.?\s?m\b", re.IGNORECASE
)


# two times that share the one a.m. or p.m. written after the second
_SHARED = re.compile(
    r"(?<![\d:.,/-])(?P<first>\d{1,2}(?::\d{2}){0,2})\s*"
    r"(?P<join>and|or|to|until|till|through|-|–|—)\s*"
    r"(?P<at>\d{1,2}(?::\d{2}){0,2})\s?(?P<ap>[ap])\.?\s?m\b",
    re.IGNORECASE,
)
_BETWEEN = re.compile(r"\bbetween\s*$", re.IGNORECASE)


def _on_the_clock(at: str) -> tuple[int, ...]:
    """A time's place in its half of the day, where twelve comes first."""
    hour, *rest = (int(n) for n in at.split(":"))
    return (hour % 12, *rest, *(0 for _ in range(2 - len(rest))))


def _halves(text: str) -> Iterator[tuple[str, str, str]]:
    """Each time the text gives a half of the day: the time, "a", "p" or "?", and the words that
    give it. In "between 9:05 and 10:15 p.m." the first is p.m. too, and in "from 9 to 5 p.m." it
    is a.m., since a range runs forward. A list need not ("11:58 and 12:03 a.m."): where the first
    is the later one on the clock, its half is not known."""
    for m in _TIME.finditer(text):
        yield m.group("at"), m.group("ap").casefold(), m.group(0)
    for m in _SHARED.finditer(text):
        first, half = m.group("first"), m.group("ap").casefold()
        yield m.group("at"), half, m.group(0)
        if _on_the_clock(first) > _on_the_clock(m.group("at")):
            runs = m.group("join").casefold() not in ("and", "or")
            runs = runs or _BETWEEN.search(text[: m.start()]) is not None
            half = {"a": "p", "p": "a"}[half] if runs else "?"
        yield first, half, m.group(0)


def _times(text: str, para: str) -> Iterator[str]:
    """A time whose a.m. or p.m. the paragraph does not give it."""
    have = {(at, half) for at, half, _ in _halves(para)}
    for at, half, words in _halves(text):
        if (at, half) not in have:
            yield " ".join(words.split()) + ("." if "." in words else "")


# ---------------------------------------------------------------- dates

_MONTHS = "january february march april may june july august september october november " \
          "december".split()  # fmt: skip
_MONTH = (
    r"Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|June?|July?|Aug(?:ust)?|"
    r"Sept?(?:ember)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?"
)
_MONTHS_AT = {m[:3]: n for n, m in enumerate(_MONTHS, 1)}
_D = r"\d{1,2}(?:st|nd|rd|th)?(?![\w:/])"
# "March 5, 2130 hours" and "March 5, 2015-2030 hours" give no year
_YEAR_4 = r"(?P<year>\d{4})(?!\d|(?:\s*(?:-|–|to|and)\s*\d{4})?\s*(?:hours|hrs?)\b)"
_DATE = re.compile(
    rf"(?<!\w)(?P<mon>{_MONTH})\.?\s+(?P<days>{_D}"
    rf"(?:\s*(?:,\s*and|,|and|or|to|through|until|-|–|&)\s*{_D})*)(?:(?:\s*,\s*|\s+){_YEAR_4})?",
    re.IGNORECASE,
)
# "11 November 2025", "3 and 4 May"
_DAY_FIRST = re.compile(
    rf"(?<![\w:/.,-])(?P<days>{_D}(?:\s*(?:,\s*and|,|and|or|to|through|until|-|–|&)\s*{_D}){{0,30}})"
    rf"\s+(?:of\s+)?(?P<mon>{_MONTH})(?!\w)\.?(?:,?\s+{_YEAR_4})?",
    re.IGNORECASE,
)
# words that name a day, an hour or a part, whatever their case; "may" and "march" are also plain
# words
_DAY_WORDS = re.compile(
    r"(?<!\w)(?:noon|midnight|half|(?:mon|tues|wednes|thurs|fri|satur|sun)day|"
    + "|".join(m for m in _MONTHS if m not in ("may", "march"))
    + r")(?!\w)"
)


def _days(text: str) -> Iterator[tuple[str, str, int, str | None]]:
    for _, mon, d, year in _days_at(text):
        yield mon, mon[:3].casefold(), d, year


def _days_at(text: str) -> Iterator[tuple[re.Match[str], str, int, str | None]]:
    for m in (*_DATE.finditer(text), *_DAY_FIRST.finditer(text)):
        if m.re is _DAY_FIRST and m.group("mon") in ("may", "march") and not m.group("year"):
            continue  # "Item 2 may have called ROSS"
        for d in re.findall(r"\d+", m.group("days")):
            yield m, m.group("mon"), int(d), m.group("year")


_TO_THE_NEXT = re.compile(
    r"(?:[\s,&/–—-]|\b(?:and|or|to|through|until|as|well|up|including|ending|continuing|then|again"
    r"|on|about|from|around|approximately|(?:mon|tues|wednes|thurs|fri|satur|sun)day)\b)+",
    re.IGNORECASE,
)


def _years(para: str) -> dict[tuple[str, int], set[str | None]]:
    """The years the paragraph gives each of its days. In "March 5 through April 9, 2026" the year
    is both days', and in "March 5, 2026, through April 9"; not in "December 30 through January
    2, 2026", where a new year lies between. Any other day without one gets none."""
    dates = [[m, _MONTHS_AT[mon[:3].casefold()], year] for m, mon, _, year in _days_at(para)]
    dates.sort(key=lambda x: x[0].start())
    pairs = list(zip(dates, dates[1:], strict=False))
    for (a, b), of, to in (*((p, 1, 0) for p in reversed(pairs)), *((p, 0, 1) for p in pairs)):
        same = a[0] is b[0] or (
            a[1] <= b[1] and _TO_THE_NEXT.fullmatch(para[a[0].end() : b[0].start()])
        )
        if (a, b)[to][2] is None and same:
            (a, b)[to][2] = (a, b)[of][2]
    given = {m.span(): year for m, _, year in dates}
    out: dict[tuple[str, int], set[str | None]] = {}
    for m, mon, d, _ in _days_at(para):
        out.setdefault((mon[:3].casefold(), d), set()).add(given[m.span()])
    return out


def month_written(word: str, para: str) -> bool:
    """True for a month the paragraph writes in a date the long or the short way: "March" for
    "Mar. 11". Whether the day is right is `_dates`'s to say."""
    if not re.fullmatch(rf"(?:{_MONTH})\.?", word):
        return False
    return word[:3].casefold() in {mon for _, mon, _, _ in _days(para)}


def _dates(text: str, para: str) -> Iterator[str]:
    years = _years(para)
    for written, mon, d, y in _days(text):
        have = years.get((mon, d))
        if have is None:
            yield f"{written} {d}"
        elif y is not None and y not in have:
            yield f"{written} {d}, {y}"
    low = para.casefold()
    for m in _DAY_WORDS.finditer(text):
        if not re.search(rf"(?<!\w){m.group(0)}", low):
            yield m.group(0)


# ---------------------------------------------------------------- telephone numbers

_TEL = re.compile(
    r"(?<![\d.,:/-])(?:(?:\+?\d{1,3}[\s.-]?)?(?:\(\d{3}\)|\d{3})[\s.-]?)?\d{3}[.-]\d{4}(?![\d-])"
)


def _telephones(text: str, para: str) -> Iterator[str]:
    have = [re.sub(r"\D", "", t) for t in _TEL.findall(para)]
    runs = set(re.findall(r"\d+", para))
    for t in _TEL.findall(text):
        digits = re.sub(r"\D", "", t)
        if digits not in runs and not any(h.endswith(digits) or digits.endswith(h) for h in have):
            yield t


# "between 8 and 9 p.m.": the first hour goes with the second
_FIRST_HOUR = r"(?:(?<![\d:.,/-])\d{1,2}(?::\d{2})?\s*(?:and|or|to|until|through|-|–)\s*)?"
_APART = tuple(
    re.compile(p, re.IGNORECASE) for p in (_TEL.pattern, _DATE.pattern, _FIRST_HOUR + _TIME.pattern)
)


def _apart(text: str) -> str:
    for rx in _APART:
        text = rx.sub(" . ", text)
    return LABEL.sub(" . ", text)


_NO_THINGS = frozenset("the and were was had with from more fewer less than that which".split())
_NEXT_WORDS = re.compile(r"(?:[\s-]+[A-Za-z][\w'’-]*){1,3}")


def without_worded_numbers(text: str, para: str) -> str:
    """The claim without each number in digits that the paragraph writes as a word, of the same
    thing: "6 minutes" for "six minutes", but not for "six photographs". One is left out: "one"
    is seldom a count."""

    def counted(words: str, at: int) -> set[str]:
        m = _NEXT_WORDS.match(words, at)
        nouns = re.findall(r"[a-z]{3,}", m[0].casefold()) if m else []
        return {w.removesuffix("s") for w in nouns} - _NO_THINGS

    said: dict[int, set[str]] = {}
    for m in _NUMBER_WORD.finditer(para):
        for _, v, nth in _word_values(m.group(0)):
            if v > 1 and not nth:
                said.setdefault(v, set()).update(counted(para, m.end()))
    apart = [m.span() for rx in (*_APART, LABEL) for m in rx.finditer(text)]

    def drop(m: re.Match[str]) -> str:
        t = m.group(0)
        own = t.isdigit() and len(t) < 20  # int() has a limit
        own = own and not any(a < m.end() and m.start() < b for a, b in apart)
        return "_" if own and said.get(int(t), set()) & counted(text, m.end()) else t

    return _NUMBER.sub(drop, text)


def unwritten_values(text: str, para: str) -> list[str]:
    """Every number, date, time, telephone number and label the claim writes (its quotes set
    aside) and the paragraph does not write whole. Both already have their spacing folded, and
    the phone and item labels are checked by the caller (`labels`)."""
    if own := _OWN_NUMBER.match(para):
        para = para[own.end() :]
        text = re.sub(rf"\b(paragraph )0*{own.group(1)}(?!\d)", r"\1_", text)
    text = without_worded_numbers(text, para)
    out = [*_telephones(text, para), *_dates(text, para), *_times(text, para)]
    out += _numbers(text, para)
    return list(dict.fromkeys(out))
