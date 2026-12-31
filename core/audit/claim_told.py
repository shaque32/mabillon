"""Numbers that a claim says a message holds, in the wordings that claim_figures.py and
claim_content.py pass over because a claim also uses them of itself: a year, an hour in words, how
often, a share, which of several, a decade, a limit, an address.

Inside what somebody is said to have written such a word is the message's own. So it has to stand
there, in figures or in words, or the part is open. Outside those words nothing is read here.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Collection, Sequence
from datetime import datetime
from itertools import pairwise

from core.audit import claim_figures
from core.audit.claim_counts import _TOLD_ENDS, _TOLD_OF, NUMBER, number

_WRITING = re.compile(  # "texted QUILL on March 4, 2026, giving": what follows is of the message
    r"\b(?:text(?:s|ed)?|wrote|writes|message[ds]?|messages|sent|sends|repl(?:y|ied|ies)|answered"
    r"|responded|post(?:s|ed)?)\b[^.;]*?(?:, | )"
    r"(?!(?:dur|follow|includ|involv|beginn|start|end|last|contain|send|receiv|com|incom|go|outgo"
    r"|be|call|text|messag|total|number|morn|even|noth|bear|us|accord|spann|cover)ing\b)"
    r"[a-z]{3,}ing\b(?! (?:the |a |an |his |her |their )?(?:call|phone|device|period)\b)",
)
_SENTENCE = re.compile(r"[.!?][\"”)]* +(?=[A-Z\"“(])")

_ORDINALS = (
    "first second third fourth fifth sixth seventh eighth ninth tenth eleventh twelfth".split()
)
_NTH = re.compile(rf"\b(?:(\d{{1,3}})(?:st|nd|rd|th)|({'|'.join(_ORDINALS)}))\b", re.I)
_YEAR = re.compile(
    r"(?<![\w$€£.,:/#-])(?P<y>(?:19|20)\d\d)(?![\w%:/-]|[.,]\d| ?(?:h(?:ou)?rs?|UTC|GMT)\b)"
)
_NO_YEAR = re.compile(  # "2000 dollars", "room 2014", "ending in 2019"
    r"(?:\b(?:room|unit|apt|suite|number|code|pin|extension|ext|no|in total|ending in|ends in|route"
    r"|item|case|ticket|order|flight|badge|for|to|pay|paid|owed?|costs?)\.? |[$€£#] ?)$",
    re.I,
)
_HOUR = rf"(?P<h>\d{{1,2}}|{NUMBER})"
_OCLOCK = re.compile(
    rf"\b(?:(?P<part>half|quarter|a quarter|\d{{1,2}}|{NUMBER}) (?:minutes? )?"
    rf"(?P<side>past|after|to|till|before|of) )?{_HOUR}(?P<o> o['’]?clock)?\b(?!:\d|[.,]\d)",
    re.I,
)
_AT = re.compile(r"\b(?:at|by|around|about|until|till|for|before|after|from) $", re.I)
_CLOCK = re.compile(r"(?<![\d.$])(\d{1,2})(?::?(\d\d))? ?(?:([ap])\.?m?\b)?", re.I)
_EVENING = re.compile(
    r" (?:(?:that|in the|the next|tomorrow|this) (?P<w>morning|afternoon|evening"
    r"|night)|at (?P<n>night))\b",
    re.I,
)
_PER = r"(?:second|minute|hour|day|night|week|weekend|month|year)"
_RATE = re.compile(
    rf"\b(?:every|each) (?P<other>other |second )?(?:(?P<n>\d+|{NUMBER}) )?(?P<u>{_PER})s?\b"
    r"|\b(?P<bi>bi-?|semi-?)?(?P<ly>dai|night|week|month|year)ly\b"
    rf"|\b(?:an?|per) (?P<per>{_PER})\b|/ ?(?P<slash>day|wk|week|mo|month|yr|year|hr|hour)\b",
    re.I,
)
_LY = {"dai": "day"}
_SHORT = {"wk": "week", "mo": "month", "yr": "year", "hr": "hour"}
_TIMES = re.compile(
    rf"\b(?:(?P<w>once|twice|thrice)|(?P<n>\d+|{NUMBER})(?: times\b|x\b))"
    r"(?! (?:he|she|it|they|the|QUILL|[A-Z]\w+)\b)", re.I
)  # fmt: skip
_TIMES_IS = {"once": 1, "twice": 2, "thrice": 3}
_BEFORE = re.compile(r"\b(?:before|by|until|till) (?P<n>\d{1,2})\b")
_NOT_END = re.compile(r"\b(?:not|no|never)(?: \w+){0,2} $", re.I)
_MODEL = re.compile(r"\b(?P<w>[A-Z][a-z]{2,}) (?P<n>\d{2,4})\b(?![-:/.,]\d)")
_UNDER_AGE = re.compile(r"\b(?:under|younger than|not yet) (?P<n>\d\d)\b", re.I)
_SHARE = re.compile(r"(?<![\w$€£.,/-])(\d{1,3}) ?[/-] ?(\d{1,3})(?![\w/-]|[.,]\d)")
_RANGE = re.compile(  # "ten to twenty", "between 10 and 20"
    rf"(?<![\w$€£.,:/-])(?P<a>{NUMBER}) (?:to|(?<=\bbetween \d )and|(?<=\bbetween \d\d )and)"
    rf" (?P<b>{NUMBER})\b(?![:.,/]\d| ?[ap]\.?m)",
    re.I,
)
_ROW = re.compile(r"(?<![\w$.,-])\d{1,3}(?:(?:-|, | and | ){1,2}\d{1,3}){2,}(?![\w-])")
_DECADES = dict(
    zip("teens twenties thirties forties fifties sixties seventies eighties nineties".split(),
        range(10, 100, 10), strict=True)
)  # fmt: skip
_TENTH = re.compile(rf"\b(?:{'|'.join(_DECADES)})\b", re.I)
_MANY = re.compile(r"(?<![\w$.,:/-])['’]?(\d{1,4})['’]?s\b", re.I)  # "the 30s", "the 1980s"
_CALIBRE = re.compile(r"(?<![\d\w])\.(\d{2,3})\b")
_LETTERED = re.compile(  # "Terminal A", "the A train"
    r"\b(?P<w>[Tt]erminal|[Bb]uilding|[Bb]ldg|[Gg]ate|[Ll]ot|[Bb]lock|[Uu]nit|[Ss]ection|[Dd]oor"
    r"|[Ww]ing|[Pp]lan|[Tt]ype|[Gg]rade|[Pp]ier|[Dd]ock|[Zz]one|[Tt]ower|[Ll]evel|[Rr]ow|[Bb]ay"
    r"|[Vv]itamin|[Ss]tairwell|[Ee]ntrance|[Ee]xit) (?P<x>[A-Z])\b(?!['’&-])"
    r"|\b[Tt]he (?P<y>[A-Z]|\d) (?P<z>train|bus|line)\b"
)
_CORNER = re.compile(rf"\b(?:\d{{1,3}}(?:st|nd|rd|th)|{'|'.join(_ORDINALS)})(?= and [A-Z])", re.I)
_FLOOR = re.compile(r"\b(top|ground|bottom|main|lower|upper) (?:floor|level|shelf|bunk)\b", re.I)
_ROUGH = re.compile(
    r"\b(?:(?P<few>an? (?:couple|few)(?: of)?|several|tens of|many|some|dozens of) )?"
    r"(?P<s>hundred|thousand|million)(?P<p>s)?\b", re.I
)  # fmt: skip
_SCALE = {"hundred": 100, "thousand": 1000, "million": 10**6}
_SLANG = {
    "hundred": r"hundred|hunned|hunnid|hundo|bills?\b", "thousand": r"thousand|grand|racks?|bands?"
    r"|stacks?|\d ?k\b|\bk\b", "million": r"million|mil\b|\d ?m\b",
}  # fmt: skip
_SOME = re.compile(
    r"\b(several|a few|many|plenty|numerous|dozens|lots)\b"
    r"(?! (?:seconds|minutes|hours|days|weeks|months|times|messages|texts|calls)\b)",
    re.I,
)
_LIMIT = re.compile(
    r"\b(?:(?P<up>over|above|more than|greater than|older than|at least|no less than)"
    r"|(?P<down>under|below|less than|fewer than|younger than|at most|no more than|up to|not yet))"
    rf" (?:the age of )?[$€£]? ?(?P<n>\d[\d,]*(?:\.\d+)?|{NUMBER})(?P<k>k| thousand| grand"
    r"| hundred)?\b"
    r"(?!(?: and a half)?[ -](?:\w+ )?(?:seconds?|minutes?|hours?|days?|weeks?|months?|calls?"
    r"|messages?|texts?)\b| (?:later|after|before|earlier)\b)",
    re.I,
)
_LENGTH = re.compile(
    r"\b(?P<n>an?|half an?|a few|several|a couple(?: of)?) (?P<u>minute|hour|day|week|month"
    rf"|year)s?\b(?! and (?:an? )?(?:half|quarter|\d|{NUMBER}))"
    r"(?!(?: and a half| or \w+| or| so| \w+ing| )*(?:$|\b(?:later|after\w*|before"
    r"|earlier|apart|prior|ago|from then|thereafter)\b))",
    re.I,
)
_IN_UNITS = re.compile(rf"\bin (?P<n>{NUMBER}) (?P<u>hour|day|week|month|year)s?\b", re.I)
_UNIT = {
    "minute": r"\d ?m(?:in(?:ute)?s?)?\b|\bmin", "hour": r"\d ?hr?s?\b|\bhour|\bhr",
    "day": r"\d ?d\b|day|tomorrow|tmr|tmw|2mor", "week": r"week|\bwk", "month": r"month|\bmos?\b",
    "year": r"year|\byr",
}  # fmt: skip
_EACH = re.compile(r"\b(?:each|apiece|a ?piece|per (?!cent)\w+|ea)\b|/ ?[a-z]", re.I)
_IN_ALL = re.compile(r"\b(?:in total|altogether|in all|total|for (?:all|both|the lot))\b", re.I)
_PAIR = re.compile(  # "4 for 50"
    rf"(?<![\w.,$])(?P<a>\d+|{NUMBER}) (?:[a-z]+ )?(?:for|at) [$€£]?(?P<b>\d+|{NUMBER})\b", re.I
)
_ADDRESS = re.compile(
    r"(?<![\w@.])(?:[\w.+-]+@[\w-]+(?:\.[\w-]+)+|@[A-Za-z][\w.-]*\w|\$[A-Za-z][\w-]*\w"
    r"|(?:https?://)?[\w-]+(?:\.[\w-]+)*\.(?:com|net|org|io|co|gov|edu|info|biz|me|app|test"
    r"|example|onion|ru|uk|ca|de|xyz)(?:/[\w./-]*\w)?)(?![\w@])",
    re.I,
)
_FULL_DATE = re.compile(r"(?<![\d/-])(\d{1,2})[/-](\d{1,2})[/-]((?:19|20)?\d\d)(?![\d/-])")
_MONTH_YEAR = re.compile(r"(?<![\d/-])(0?[1-9]|1[0-2])/(\d\d|(?:19|20)\d\d)(?![\d/-])")
_MONTHS = "jan feb mar apr may jun jul aug sep oct nov dec".split()
_DATE_IN_WORDS = re.compile(
    rf"\b(?P<m>{'|'.join(_MONTHS)})[a-z]*\.? (?:(?P<d>\d{{1,2}})(?:st|nd|rd|th)?,? )?"
    r"(?P<y>(?:19|20)\d\d)\b",
    re.I,
)
_PLAIN = frozenset(
    "the and was were had has have for with that this they them their his her him she you your are"
    " would will could can its it's from about said says asked told one two".split()
)


def regions(claim: str) -> list[tuple[int, int]]:
    """Where a claim, its quotes blanked, gives what somebody is said to have written."""
    out: list[tuple[int, int]] = []
    ends = [0, *(m.end() for m in _SENTENCE.finditer(claim)), len(claim)]
    for a, b in pairwise(ends):
        starts = [m.end() for rx in (_TOLD_OF, _WRITING) for m in rx.finditer(claim, a, b)]
        if starts:
            stop = next((m.start() for m in _TOLD_ENDS.finditer(claim, min(starts), b)), b)
            out.append((min(starts), stop))
    return out


def unsaid(
    claim: str,
    span: tuple[int, int],
    raw: str,
    texts: Sequence[str],
    sent: Sequence[datetime],
    many: Collection[int],
    lines: Sequence[str],
) -> str:
    """The first such number of a part that no message it cites holds, or "". `claim` has its
    quotes and names blanked and `raw` only its quotes, `sent` are the local times the messages
    were sent, `many` how many messages and days are cited, `lines` the records as the page writes
    them."""
    mine = [unicodedata.normalize("NFKC", t).replace("’", "'") for t in texts]
    whole = " ".join(mine)
    low = whole.casefold()
    for m in _ADDRESS.finditer(raw, *span):
        known = low + " " + " ".join(lines).casefold()
        if not re.search(rf"(?<![\w.@$-]){re.escape(m[0].casefold())}(?!\w|[.-]\w)", known):
            return m[0]
    for a, b in regions(claim):
        a, b = max(a, span[0]), min(b, span[1])
        if a < b and (why := _region(claim, a, b, whole, sent, many)):
            return why
    return ""


def _values(text: str) -> set[float]:
    """Every number of a text, in figures or in words."""
    text = claim_figures.whole(text)
    out = {f.value for f in claim_figures.read(text)}
    out |= {float(x.replace(",", "")) for x in re.findall(r"\d[\d,]*(?:\.\d+)?", text)}
    out |= {float(_nth(m)) for m in _NTH.finditer(text)}
    out |= {float(_TIMES_IS[m["w"].casefold()]) for m in _TIMES.finditer(text) if m["w"]}
    if re.search(r"\b(?:couple|pair|both|double)\b", text, re.I):
        out.add(2.0)
    return out


def _nth(m: re.Match[str]) -> int:
    return int(m[1]) if m[1] else _ORDINALS.index(m[2].casefold()) + 1


def _hours(text: str) -> set[tuple[int, int]]:
    """The times a message may give, on a clock of twelve hours: "830", "8pm", "half past 6"."""
    out = set()
    for m in _CLOCK.finditer(text):
        h, mi = int(m[1]), int(m[2] or 0)
        if h <= 24 and mi < 60:
            out.add((h % 12, mi))
    for m in _OCLOCK.finditer(text):
        if (t := _oclock(m)) is not None:
            out.add(t)
    if re.search(r"\b(?:noon|midnight)\b", text, re.I):
        out.add((0, 0))
    return out


_AN_HOUR = re.compile(r"\d:\d\d|\d ?[ap]\.?m?\b|o'?clock|\bat \d{1,2}\b", re.I)


def _oclock(m: re.Match[str]) -> tuple[int, int] | None:
    h = number(m["h"])
    if not 1 <= h <= 24:
        return None
    if not m["part"]:
        return h % 12, 0
    p = m["part"].casefold()
    mi = 30 if p == "half" else 15 if "quarter" in p else number(p)
    if mi > 59:
        return None
    if m["side"].casefold() in ("past", "after"):
        return h % 12, mi
    return (h - 1) % 12, 60 - mi if mi else 0


def _rates(text: str) -> set[tuple[int, str]]:
    out = set()
    for m in _RATE.finditer(text):
        u = m["u"] or m["per"] or m["slash"] or _LY.get((m["ly"] or "").casefold(), m["ly"]) or ""
        u = _SHORT.get(u.casefold(), u.casefold()).replace("night", "day")
        n = 2 if m["other"] or m["bi"] else number(m["n"]) if m["n"] else 1
        out.add((n, u))
    if re.search(r"\b(?:every|each|on) (?:mon|tue|wed|thu|fri|sat|sun)", text, re.I):
        out.add((1, "week"))
    return out


def _region(
    claim: str, a: int, b: int, whole: str, sent: Sequence[datetime], many: Collection[int]
) -> str:
    said, low = claim[a:b], whole.casefold()
    values = _values(whole)
    strings = set(re.findall(r"\d+", whole))

    def before(m: re.Match[str]) -> str:
        return claim[max(0, a + m.start() - 60) : a + m.start()]

    # ------------------------------------------------------------ dates and years
    dates = {(int(x), int(y), int(z) % 100) for x, y, z in _FULL_DATE.findall(whole)}
    words = [
        (_MONTHS.index(m["m"][:3].casefold()) + 1, int(m["d"] or 0), int(m["y"]) % 100, m[0])
        for m in _DATE_IN_WORDS.finditer(said)
    ]
    words += [(int(m[1]), int(m[2]), int(m[3]) % 100, m[0]) for m in _FULL_DATE.finditer(said)]
    dates |= {
        (_MONTHS.index(m["m"][:3].casefold()) + 1, int(m["d"] or 0), int(m["y"]) % 100)
        for m in _DATE_IN_WORDS.finditer(whole)
    }
    expires = {(int(x), int(y) % 100) for x, y in _MONTH_YEAR.findall(whole)}
    for mo, d, y, text in words:
        own = any((t.month, t.year % 100) == (mo, y) and d in (0, t.day) for t in sent)
        if own:
            continue
        if d and any(x[1] for x in dates) and (mo, d, y) not in dates and (d, mo, y) not in dates:
            return text
        if not d and (dates or expires) and (mo, y) not in expires | {(x, z) for x, _, z in dates}:
            return text
    dated = [m.span() for rx in (_DATE_IN_WORDS, _FULL_DATE) for m in rx.finditer(said)]
    for m in _YEAR.finditer(said):
        y = int(m["y"])
        if any(p <= m.start() < q for p, q in dated) or _NO_YEAR.search(before(m)):
            continue
        told = m["y"] in strings or any(x[2] == y % 100 for x in dates) or any(
            z % 100 == y % 100 for _, z in expires) or re.search(
            rf"(?:'|\bin |\bsince |\bfrom |\bof ){y % 100:02d}\b(?!:)", low)  # fmt: skip
        if not told and not (
            any(abs(t.year - y) < 2 for t in sent) and re.search(r"\byears?\b|\byr\b", low)
        ) and not any(t.year == y for t in sent):  # fmt: skip
            return m[0]
    # ------------------------------------------------------------ hours in words
    hours = _hours(whole)
    for m in _OCLOCK.finditer(said):
        if m["h"].casefold() == "one" and not (m["o"] or m["part"]):
            continue
        half = m["part"] and re.fullmatch(r"half|(?:a )?quarter", m["part"], re.I)
        after = _EVENING.match(said, m.end("o") if m["o"] else m.end("h"))
        bare = _AT.search(before(m)) and re.match(r"(?: o'?clock)?(?:[.,;]|$)", said[m.end("h") :])
        if m["part"] and m["side"].casefold() == "of" or not (m["o"] or half or after or bare):
            continue
        t = _oclock(m)
        if t is None or bare and not (m["o"] or half or after) and number(m["h"]) > 12:
            continue
        near = not _AN_HOUR.search(whole) and any(
            abs((x.hour % 12 * 60 + x.minute) - (t[0] * 60 + t[1])) <= 15 for x in sent
        )
        if bare and not (m["o"] or half or after) and float(number(m["h"])) in values:
            continue
        about = 30 if re.search(r"\b(?:about|around) $", before(m), re.I) else 0
        if not near and not any(
            abs((h * 60 + mi) - (t[0] * 60 + t[1])) <= about for h, mi in hours
        ):  # fmt: skip
            return m[0]
        if after and not near:
            pm = (after["w"] or after["n"]).casefold() != "morning"
            halves = {x[3].casefold() for x in _CLOCK.finditer(whole)
                      if x[3] and int(x[1]) % 12 == t[0]}  # fmt: skip
            if (
                halves
                and ("p" if pm else "a") not in halves
                and not (pm and "night" in after[0].casefold() and t[0] < 5)
            ):
                return m[0] + after[0]
    # ------------------------------------------------------------ how often
    rates = _rates(whole)
    for m in _RATE.finditer(said):
        r = next(iter(_rates(m[0])), None)
        if r and r not in rates and (m["ly"] or m["u"] or _TIMES.search(before(m)[-20:])):
            return m[0]
    for m in _TIMES.finditer(said):
        n = _TIMES_IS[m["w"].casefold()] if m["w"] else number(m["n"])
        if n not in values and n not in many | {0}:
            return m[0]
        if n == 1 and re.search(r"\b(?:twice|thrice|times)\b", low) and not re.search(
            r"\bonce\b|\b(?:1|one) time\b", low
        ):  # fmt: skip
            return m[0]
    for m in _BEFORE.finditer(said):
        if re.search(rf"\bnot before {m['n']}\b", low) and not _NOT_END.search(before(m)):
            return m[0]
    for m in _MODEL.finditer(said):  # "a Glock 43", of "glock 43x"
        rx = rf"\b{re.escape(m['w'].casefold())}s? {m['n']}"
        if re.search(rf"{rx}[a-z]\b", low) and not re.search(rf"{rx}\b", low):
            return m[0]
    if (m := _UNDER_AGE.search(said)) and re.search(rf"\b(?:turned|is|im|i'm) {m['n']}\b", low):
        return m[0]
    # ------------------------------------------------------------ shares and rows of numbers
    for m in _SHARE.finditer(said):
        x, y = m[1], m[2]
        if any(p <= m.start() < q for p, q in dated) or _ROW.match(said, m.start()):
            continue
        if "/" in m[0] and claim_figures.A_DATE.match(m[0]):
            continue
        if x == y == "50" and re.search(r"\b(?:half|even|evenly|50|fifty)\b", low):
            continue
        if not re.search(rf"(?<!\d)0*{int(x)} ?(?:[/-]|to|and|or|:|\s) ?0*{int(y)}(?!\d)", low):
            return m[0]
    for m in _RANGE.finditer(said):
        a_, b_ = number(m["a"]), number(m["b"])
        if not {float(a_), float(b_)} <= values | {t.hour % 12 for t in sent}:
            return m[0]
    run = re.sub(r"\D", "", whole)
    ends = [
        (int(x), int(y))
        for x, y in re.findall(r"(?<![\d:/-])(\d+) ?(?:to|-) ?(\d+)(?![\d:/-])", low)
    ]
    for m in _RANGE.finditer(said):
        x, y = number(m["a"]), number(m["b"])
        if (y, x) in ends and (x, y) not in ends:
            return m[0]
    for m in _ROW.finditer(said):
        if re.sub(r"\D", "", m[0]) not in run:
            return m[0]
    # ------------------------------------------------------------ which of several
    there = {_nth(m) for m in _NTH.finditer(whole)}
    for m in _NTH.finditer(said):
        noun = re.match(r" (?:\w+ )?([a-z]{4,})", said[m.end() :])
        known = there or noun and noun[1][:5] in low
        if known and _nth(m) not in there and float(_nth(m)) not in values:
            if m[2] and _nth(m) == 1 and re.search(r"\b(?:1|one|new|start\w*|begin\w*)\b", low):
                continue
            if noun or not any(t.day == _nth(m) for t in sent):
                return m[0]
    if m := _OF_THEM.search(said):
        n = 2 if m["both"] else number(m["n"])
        if n == 1 and not re.search(r"\b(?:both|all|none)\b", low):
            pass  # "one of them at 9 p.m." is of the messages
        elif n not in values | ({1.0} if re.search(r"\bsingle\b", low) else set()):
            return m[0]
    if (m := _LAST.search(said)) and there and not re.search(r"\b(?:last|final)\b", low):
        return m[0]
    for m in _CORNER.finditer(said):
        if there and _nth(_NTH.match(m[0])) not in there:  # type: ignore[arg-type]
            return m[0]
    if (m := _FLOOR.search(said)) and not re.search(rf"\b{m[1].casefold()}\b", low):
        return m[0]
    for m in _LETTERED.finditer(said):
        word, x = (m["w"] or m["z"]).casefold(), (m["x"] or m["y"]).casefold()
        if m["x"] and re.search(rf"\b{x}(?= ?{word}|\W*$)", low):
            continue
        rx = rf"\b{word[:4]}\w*\.? #?{x}\b" if m["x"] else rf"\b(?:the )?{x} {word}"
        if not re.search(rx, low) and (word[:4] in low or x not in re.findall(r"\w+", low)):
            return m[0]
    # ------------------------------------------------------------ round numbers and limits
    for m in _ROUGH.finditer(said):
        few = (m["few"] or "").casefold()
        if not few and not m["p"]:
            continue
        s = m["s"].casefold()
        tens = 10 if few.startswith("ten") else 1
        if tens == 1 and re.search(rf"(?:{_SLANG[s]})", low) or re.search(rf"\btens of {s}", low):
            continue
        if not any(_SCALE[s] * tens <= v < _SCALE[s] * tens * 10 for v in values):
            return m[0]
    if (m := _SOME.search(said)) and not re.search(
        r"\b(?:several|few|many|plenty|numerous|dozens?|lots?|bunch|some|tons?|loads?)\b", low
    ):  # fmt: skip
        if values and max(values) < 3:
            return m[0]
    for m in _LIMIT.finditer(said):
        n = float(m["n"].replace(",", "")) if m["n"][0].isdigit() else float(number(m["n"]))
        n *= {"k": 1000, "thousand": 1000, "grand": 1000, "hundred": 100}.get(
            (m["k"] or "").strip().casefold(), 1)  # fmt: skip
        up = bool(m["up"])
        if n not in values and not any(n < v <= 1.25 * n if up else 0.75 * n <= v < n
                                       for v in values):  # fmt: skip
            return m[0]
    for m in _TENTH.finditer(said):
        n = _DECADES[m[0].casefold()]
        if m[0].casefold() not in low and not any(
            n <= v < n + 10 or n <= v % 100 < n + 10 and v > 1900 for v in values
        ):  # fmt: skip
            return m[0]
    # ------------------------------------------------------------ "the 30s", ".380"
    for m in _MANY.finditer(said):
        if m[1] not in strings and m[1][-2:] not in strings:
            return m[0]
    for m in _CALIBRE.finditer(said):
        if m[1] not in strings:
            return m[0]
    # ------------------------------------------------------------ a length with no figure
    for m in _IN_UNITS.finditer(said):  # "in 10" may be minutes, and nothing longer
        n = float(number(m["n"]))
        bare = re.search(rf"\bin {n:g}\b(?! ?(?:h|d|w|mo|y))", low)
        if bare and not re.search(_UNIT[m["u"].casefold()], low):
            return m[0]
    for m in _LENGTH.finditer(said):
        if not re.search(_UNIT[m["u"].casefold()], low) and not _own_length(before(m)):
            if values or m["n"].casefold() not in ("a", "an"):
                return m[0]
        elif m["n"].casefold() in ("a few", "several") and not re.search(
            r"\b(?:few|several|some|couple|bunch)\b", low
        ) and values and max(values) < 3 or (
            m["n"].casefold() in ("a few", "several") and re.search(rf"\ban? {m['u']}\b", low)
            and not re.search(r"\b(?:few|several)\b", low)
        ):  # fmt: skip
            return m[0]
    # ------------------------------------------------------------ which number is of what
    each, in_all = _EACH.search(low), _IN_ALL.search(low)
    if (m := _IN_ALL.search(said)) and each and not in_all and values:
        return m[0]
    m = re.search(r"\b(?:each|apiece)\b", said, re.I)
    if m and in_all and not each:
        return m[0]
    pairs = {(number(m["a"]), number(m["b"])) for m in _PAIR.finditer(low.replace("$", ""))}
    for m in _PAIR.finditer(said):
        if len(pairs) > 1 and (number(m["a"]), number(m["b"])) not in pairs:
            return m[0]
    return _joined_to(said, values) or _of_another(said, whole) or _taken_out(said, whole)


_JOINED = re.compile(  # "four or five"
    rf"(?<![\w.,:/$-])(?P<a>\d{{1,9}}|{NUMBER}),? (?:or|and|nor)"
    rf" (?P<b>\d{{1,9}}|{NUMBER})\b(?![:.,/]\d|%)",
    re.I,
)
_VERBS = {
    w: stem
    for stem, forms in {
        "have": "have has had having got get gets getting holding holds held", "need": "need needs"
        " needed needing nd", "want": "want wants wanted wanting wnt", "owe": "owe owes owed owing",
        "pay": "pay pays paid paying", "send": "send sends sent sending", "give": "give gives gave"
        " giving given", "bring": "bring brings brought bringing", "take": "take takes took taking",
        "sell": "sell sells sold selling", "buy": "buy buys bought buying", "cost": "cost costs"
        " costing", "lose": "lose loses lost losing", "keep": "keep keeps kept keeping",
        "spend": "spend spends spent spending", "lend": "lend lends lent lending",
        "make": "make makes made making", "charge": "charge charges charged charging",
    }.items()
    for w in forms.split()
}  # fmt: skip
_SO_MANY = re.compile(  # "have 7", "owes him $200", "had all ten"
    rf"\b(?P<v>{'|'.join(_VERBS)}) (?:(?:u|you|me|him|her|them|us|like|only|about|just|the|all"
    rf"|another|exactly|over|at least|(?-i:[A-Z]{{2,}})) )*[$€£]?"
    rf"(?P<n>\d[\d,]*(?:\.\d+)?k?|{NUMBER})\b(?!:\d|%)", re.I
)  # fmt: skip
_OUT_OF = re.compile(
    r"(?<![\w.,:/$-])(?P<n>\d+) (?:out )?of (?:(?:the|my|those|these|ur|your|his|her|them) )?"
    r"(?P<all>\d+)\b(?![:/]\d)",
    re.I,
)
_FROM_TO = re.compile(
    r"(?<![\w.,:/-])[$€£]?(?P<a>\d{1,5}) ?(?:-|–|to) ?[$€£]?(?P<b>\d{1,5})\b(?![:/-]\d)", re.I
)
_NOT_THIS = re.compile(
    r"\b(?:not|isnt|isn't|aint|wasnt|instead of|rather than) (?:a |the )?[$€£]?(?P<n>\d[\d,]*)\b"
    r"(?![:/]\d)",
    re.I,
)
_DENIED = re.compile(r"\b(?:not|no|never|instead|rather|\w+n't|than|against|refus\w+)\b", re.I)


def _joined_to(said: str, values: Collection[float]) -> str:
    for m in _JOINED.finditer(said):
        if re.search(rf"\b(?:{'|'.join(_MONTHS)})[a-z]*\.? $", said[: m.start()], re.I):
            continue
        if {float(number(m["a"])), float(number(m["b"]))} - set(values) - {1.0}:
            return m[0]
    return ""


def _amount(word: str) -> float:
    return next((n for n, _ in _tokens(word) if n is not None), 0.0)


def _taken_out(said: str, whole: str) -> str:
    """A number the message gives, taken out of the words that say what it is: "needed 7" of "need
    10 have 7", "had 10" of "got 7 of the 10", "5 grams" of "5-10 grams", "$300" of "not 300"."""
    said, whole = (claim_figures.whole(t) for t in (said, whole))
    mine = [(n, i) for i, (n, _) in enumerate(_tokens(said)) if n is not None]
    values = [n for n, _ in _tokens(whole) if n is not None]
    told: dict[str, set[float]] = {}
    for m in _SO_MANY.finditer(whole):
        told.setdefault(_VERBS[m["v"].casefold()], set()).add(_amount(m["n"]))
    for m in _SO_MANY.finditer(said):
        n = _amount(m["n"])
        there = told.get(_VERBS[m["v"].casefold()])
        if there and n not in there and n in values:
            return m[0]
    here = {n for n, _ in mine}
    for m in _OUT_OF.finditer(whole):
        n, total = float(m["n"]), float(m["all"])
        if total in here and n not in here and values.count(total) == 1 and n < total:
            if not re.search(rf"\b(?:of|out of|total|in all)\b[^.;]*\b{m['all']}\b", said, re.I):
                return m["all"]
    for m in _FROM_TO.finditer(whole):
        a, b = float(m["a"]), float(m["b"])
        if not a < b or len({a, b} & here) != 1 or values.count(a) + values.count(b) > 2:
            continue
        if a in here and re.search(r"\b(?:at least|or more|minimum|starting|from)\b", said, re.I):
            continue
        if b in here and re.search(
            r"\b(?:at most|up to|no more than|maximum|as (?:much|many) as)\b", said, re.I
        ):
            continue
        return m["a"] if a in here else m["b"]
    for m in _NOT_THIS.finditer(whole):
        n = _amount(m["n"])
        if n in here and values.count(n) == 1 and not _DENIED.search(said):
            return m["n"]
    return ""


_OF_THEM = re.compile(rf"\b(?:(?P<both>both)|(?P<n>{NUMBER})) of (?:them|us|the (?:men|women))\b",
                      re.I)  # fmt: skip
_LAST = re.compile(r"\bthe (?:last|final) [a-z]{4,}\b", re.I)


def _own_length(before: str) -> bool:
    return bool(
        re.search(
            r"\b(?:within|lasting|lasted|over|under|than|for just|after|period of|roughly) $",
            before,
            re.I,
        )
    )


_TOKEN = re.compile(
    rf"(?P<n>(?<![\w.,:/])[$€£]?(?:\d[\d,]*(?:\.\d+)?k?|{NUMBER})(?![\w:/%]))"
    r"|(?P<w>[^\W\d][\w'’]*|\d[\w:/%.]*)|(?P<s>[.,;!?\n](?!\d))",
    re.I,
)


def _tokens(text: str) -> list[tuple[float | None, str]]:
    """The numbers and words of a text in their order, a mark between two clauses as ","."""
    out: list[tuple[float | None, str]] = []
    for m in _TOKEN.finditer(re.sub(r"(?<=\w)'(?=\w)", "", text)):
        if not m["n"]:
            word = "," if m["s"] else m["w"].casefold()
            out.append((None, "," if word in ("and", "but", "while") else word[:5]))
            continue
        n = m["n"].lstrip("$€£").replace(",", "")
        k = 1000 if n[-1:] in "kK" and n[0].isdigit() else 1
        n = n.rstrip("kK") if n[0].isdigit() else n
        out.append((k * float(n) if n[0].isdigit() else float(number(n)), ""))
    return out


_LINKS = frozenset("and or to nor".split())  # "door 6 or 9"


def between(a: int, b: int) -> range:
    return range(min(a, b) + 1, max(a, b))


def _of_another(said: str, whole: str) -> str:
    """A number that the message gives, but to another word than the claim does: "the rent was
    $400" of "rent is 900 and the car is 400". Only of a word that stands by the one number, in a
    clause apart from the other."""
    held = _tokens(claim_figures.whole(whole))
    at = [i for i, (n, _) in enumerate(held) if n is not None]
    if len({held[i][0] for i in at}) < 2:
        return ""
    words = [x for _, x in held]
    mine = _tokens(claim_figures.whole(said))
    for i, (n, _) in enumerate(mine):
        if n is None or not any(held[j][0] == n for j in at):
            continue
        if i and mine[i - 1][1][:3] in _MONTHS:
            continue
        beside = []
        for step in (range(i - 1, max(-1, i - 3), -1), range(i + 1, min(len(mine), i + 2))):
            for j in step:
                if mine[j][0] is not None or mine[j][1] == ",":
                    break
                if j == i - 2 and j and mine[j - 1][0] is not None:
                    break  # "five bags for $60": the bags are the five
                beside.append(mine[j][1])
        for w in beside:
            if len(w) < 3 or w in _PLAIN or words.count(w) != 1:
                continue
            k = words.index(w)
            near = [j for j in at if abs(j - k) <= 2 and "," not in words[min(j, k) : max(j, k)]]
            near = [j for j in near if abs(j - k) == min(abs(x - k) for x in near)]
            if near and all(
                held[j][0] != n
                and (
                    "," in words[min(j, k, x) : max(j, k, x)]
                    or abs(j - k) == 1 < abs(x - k) - 1
                    and any(held[y][0] is None and words[y] not in _LINKS for y in between(j, x))
                )
                for j in near
                for x in at
                if held[x][0] == n
            ):
                return f"{n:g} {w}"
            if w in ("each", "apiec") and near and all(held[j][0] != n for j in near):
                return f"{n:g} {w}"
    return ""
