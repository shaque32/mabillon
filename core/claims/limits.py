"""The hedges and limits a proposed claim lost on the way from its paragraph.

The re-test of 2026-12-24 found claims that dropped a limit ("no outgoing calls, SMS messages or
other user-generated messages" became "no SMS messages") and one that said the opposite of its
sentence. The model only proposes; here code compares each claim with the sentence it came from
and names the words the claim left out: a "not" or "none of", an "about" or "at least" at the same
number (however either writes it), "only", whose belief or statement it is, and, for a count or an
absence, the period, the app, the phone and what the data covers. It names a "not" of the claim's
own unless the paragraph denies the same act of the same people. It also names a message the claim
quotes only part of when the rest says "not", "only" or "if", a message it tells in its own words,
and a date, time, length, count or
telephone number that the paragraph seems to give of another record (`_elsewhere`).

Nothing is dropped and no text is changed. The Set up page marks the claim with the words, and
Accept all leaves it to the expert (core/claims/left_out.py). It reads closed lists of words, so
it can mark a claim that is right as written, and a limit put in other words can be missed.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Iterable, Sequence, Set
from dataclasses import dataclass
from functools import lru_cache
from typing import Literal

from core import encryption
from core.claims import extract, guard, safe_type, written
from core.contracts import ClaimType
from core.timeline.stated import sentences


@dataclass(frozen=True)
class Limit:
    kind: Literal["lost", "added", "cut", "quote", "elsewhere", "quoted", "reworded"]
    # lost: the paragraph's words; added: the claim's; cut: how the sentence starts; quote: the
    # whole message the claim quotes a part of; elsewhere: the claim's date, time, length, count
    # or number that the paragraph gives, but not where the claim came from; quoted: one that the
    # paragraph gives only inside quoted words, and the claim gives outside them; reworded: a
    # message the claim tells in its own words
    words: str


_NUM = (
    r"(?:\d[\d,.:/]*\d|\d|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen"
    r"|fourteen|fifteen|sixteen|seventeen|eighteen|nineteen|twenty|thirty|forty|fifty|sixty|half"
    r"|quarter|dozen|hour|minute|(?:jan|feb|mar|apr|may|june?|july?|aug|sept?|oct|nov|dec)[a-z]*\.?"
    r"\s+\d{1,2})"
)
# What may be said of a number. The words of one row mean the same; two rows never do, even when
# only the number itself tells them apart ("at least 5" holds for five, "more than 5" does not).
_SOME = r"(?:a\s+little|a\s+bit|just|slightly|shortly|right)\s+"
_THE = r"at\s+(?:the\s+(?:very\s+)?|a\s+)?"
_BOUNDS = {
    "exactly": r"exactly|precisely",
    "least": rf"{_THE}(?:least|minimum)|(?:no|not)\s+(?:fewer|less)\s+than|(?:a\s+)?minimum\s+of"
    r"|>=|\u2265",
    "more": r"(?:more|greater|longer|higher)\s+than|over|above|upwards?\s+of|in\s+excess\s+of"
    r"|exceed(?:s|ed|ing)?|>",
    "most": rf"{_THE}(?:most|maximum)|up\s+to|as\s+(?:many|much|long)\s+as"
    r"|(?:no|not)\s+(?:more|longer|greater|higher)\s+than|not\s+(?:to\s+)?exceed(?:ing)?"
    r"|(?:a\s+)?maximum\s+of|<=|\u2264",
    "less": r"(?:less|fewer|shorter|lower)\s+than|under|below|<",
    "within": r"within",
    "about": r"(?:on|in|at)\s+or\s+(?:about|around)|about|approximately|approx\.?|around|roughly"
    r"|circa|close\s+to|(?:an\s+)?estimated|some|~|\u2248"
    r"|in\s+the\s+(?:area|neighborhood|region|range)\s+of",
    "nearly": rf"nearly|almost|{_SOME}(?:under|below|before|short\s+of|shy\s+of)",
    "past": rf"{_SOME}(?:over|above|after|past)",
    "not before": r"(?:on|at)\s+or\s+after|(?:no|not)\s+earlier\s+than",
    "not after": r"(?:on|at)\s+or\s+before|(?:no|not)\s+later\s+than",
    # of a time or a day only (_numbers)
    "before": r"before|prior\s+to|earlier\s+than|by",
    "after": r"after|later\s+than",
}
_ROW = tuple(_BOUNDS)
_BOUND = re.compile(
    "(?:"
    + "|".join(f"(?P<b{i}>{v})" for i, v in enumerate(_BOUNDS.values()))
    + r")\s*(?:(?:another|a\s+total\s+of|an\s+additional"
    r"|(?:mon|tues|wednes|thurs|fri|satur|sun)day,?)\s+)?$",
    re.I,
)
# the same, said after the number: "5 or more messages", "5 messages at most", "5 or so"
_ENDS_HERE = r"(?=\s*(?:[.,;:)]|$|(?:and|in|on|to|from|between|with)\b))"
_BOUND_AFTER = re.compile(
    r"(?P<plus>\+)|(?:\s+[a-z][a-z-]*){0,3}?\s+(?:or\s+(?:"
    r"(?P<least>more|longer|greater|over|above)|(?P<most>less|fewer|under|shorter)"
    r"|(?P<about>so|thereabouts)|(?P<after>later|after)|(?P<before>earlier|before))\b(?!\s+than)"
    rf"|(?:(?P<least2>{_THE}(?:least|minimum))|(?P<most2>{_THE}(?:most|maximum)|max|tops)"
    rf"|(?P<about2>give\s+or\s+take|approximately|roughly)){_ENDS_HERE})",
    re.I,
)
_THEN_UNIT = re.compile(r"\s+(seconds?|secs?|minutes?|mins?|hours?|hrs?|days?|weeks?)\b", re.I)
_SMALL_NUMBERS = {
    w: i
    for i, w in enumerate(
        "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen"
        " fifteen sixteen seventeen eighteen nineteen".split()
    )
} | {
    w: 10 * i
    for i, w in enumerate("twenty thirty forty fifty sixty seventy eighty ninety".split(), 2)
}  # fmt: skip
_TIMES = {"dozen": 12, "hundred": 100, "thousand": 1000, "k": 1000, "million": 10**6}
_SECONDS = {"second": 1, "sec": 1, "minute": 60, "min": 60, "hour": 3600, "hr": 3600,
            "day": 86400, "week": 604800}  # fmt: skip
_MONTHS = "jan feb mar apr may jun jul aug sep oct nov dec".split()
_MONTH = (
    r"(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|June?|July?|Aug(?:ust)?"
    r"|Sept?(?:ember)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)(?![a-z])\.?"
)
_ONE_WORD = "|".join(_SMALL_NUMBERS)
_WORDS = (
    rf"(?:{_ONE_WORD})(?:[\s-]+(?:and\s+)?(?:{_ONE_WORD}|dozen|hundred|thousand|million)\b)*"
    r"|(?:an?\s+)?(?:dozen|hundred|thousand|million)(?:\s+(?:and\s+)?(?:" + _ONE_WORD + r")\b)*"
)
_YEAR = r"(?:,?\s+\d{4}\b(?!\s*(?:hours|hrs)\b))?"
_HALF = r"[ap](?:\.\s?m\.|m\b)"
_UNIT = r"(?:seconds?|secs?|minutes?|mins?|hours?|hrs?|days?|weeks?)"
_AMOUNT = (
    r"(?:[$\u20ac\u00a3]\s?)?\d+(?:,\d{3})*(?:\.\d+)?"
    r"(?:\s?k\b|\s+(?:dozen|hundred|thousand|million)\b)?"
    rf"|(?:{_WORDS})(?!\w)"
)
_TOKEN = re.compile(
    # set aside: a telephone number, an exhibit's or a paragraph's own number
    r"(?P<skip>(?:\+?\d{1,3}[\s.-]?)?(?:\(\d{3}\)|\b\d{3})[\s.-]?\d{3}[.-]\d{4}\b|\b\d{3}-\d{4}\b"
    r"|\b(?:paragraphs?|rows?|pages?|tables?|exhibits?|no\.|number|route)\s*#?\s*\d+\b|#\s?\d+)"
    rf"|(?<![\w:.])(?P<h>\d{{1,2}}):(?P<m>\d{{2}})(?::\d{{2}})?(?![\d:])(?:\s*{_HALF})?"
    rf"|(?<![\w:.,])(?P<h12>\d{{1,2}})\s*{_HALF}"
    r"|(?<![\w:.,])(?P<h24>\d{2})(?P<m24>\d{2})\s*(?:hours|hrs)\b"
    r"|\b(?P<noon>noon|midnight)\b"
    rf"|\b(?P<mon>{_MONTH})\s+(?P<d>\d{{1,2}})(?:st|nd|rd|th)?(?![\w:]){_YEAR}"
    rf"|(?<![\w:.,/-])(?P<d2>\d{{1,2}})(?:st|nd|rd|th)?\s+(?:of\s+)?(?P<mon2>{_MONTH})(?!\w){_YEAR}"
    r"|(?<![\w/-])(?:(?:\d{4})-(?P<m3>\d{1,2})-(?P<d3>\d{1,2})"
    r"|(?P<m4>\d{1,2})/(?P<d4>\d{1,2})(?:/\d{2,4})?)(?![\w/-])"
    rf"|\b(?P<mon3>{_MONTH})(?:,?\s+(?:of\s+)?\d{{4}}\b)"
    r"|\b(?P<half>half\s+(?:an?\s+|of\s+an?\s+)?|an?\s+half[\s-]+)(?P<hu>hour|minute|day|dozen)\b"
    r"|\b(?P<time>once|twice)\b"
    rf"|(?<![\w:.,/#@-])(?P<n>{_AMOUNT})(?:(?:\s+|-)(?P<u>{_UNIT})\b)?(?![\w]|[:/]\d)"
    rf"|\b(?P<a>an?)\s+(?P<au>{_UNIT})\b",
    re.I,
)


def number_value(words: str) -> float | None:
    """What a number is worth, however it is written: "1,200", "$1200", "twelve hundred",
    "one thousand two hundred", "a dozen"; None for other words."""
    w = re.sub(r"[$\u20ac\u00a3,]", "", words.casefold().replace("-", " "))
    w = re.sub(r"(?<=\d)\s?k$", " k", w)
    total = part = 0.0
    seen = False
    for t in w.split():
        if t in ("a", "an", "and"):
            continue
        if re.fullmatch(r"\d+(?:\.\d+)?", t):
            part += float(t)
        elif t in _SMALL_NUMBERS:
            part += _SMALL_NUMBERS[t]
        elif t in _TIMES:
            part = (part if seen else 1) * _TIMES[t]
            if _TIMES[t] >= 1000:
                total, part = total + part, 0.0
        else:
            return None
        seen = True
    return total + part if seen else None


@dataclass(frozen=True)
class _Number:
    """A number, a clock time or a day in a text, by its value."""

    key: tuple[object, ...]
    kinds: frozenset[str]  # the rows of _BOUNDS that stand at it
    words: str  # the bound and the number, as written
    before: frozenset[str]  # the words around it, up to the next number
    after: frozenset[str]
    at: int = 0  # where the number itself starts and ends in the text, its unit included
    end: int = 0
    half: str = ""  # of a clock time: "a", "p", or "" when it does not say
    year: str = ""  # of a day, where it is written


def _key(m: re.Match[str]) -> tuple[object, ...] | None:
    g = m.groupdict()
    if h := g["h"] or g["h12"] or g["h24"]:
        return ("clock", int(h) % 12, int(g["m"] or g["m24"] or 0))
    if g["noon"]:
        return ("clock", 0, 0)
    if mon := g["mon"] or g["mon2"] or g["mon3"]:
        if (at := mon[:3].casefold()) not in _MONTHS:
            return None
        day = g["d"] or g["d2"]
        return ("day", _MONTHS.index(at) + 1, int(day) if day else 0)
    if g["m3"] or g["m4"]:
        return ("day", int(g["m3"] or g["m4"]), int(g["d3"] or g["d4"]))
    if g["half"]:
        return ("n", 6.0) if g["hu"].casefold() == "dozen" else ("s", _in_seconds(0.5, g["hu"]))
    if g["time"]:
        return ("n", 1.0 if g["time"].casefold() == "once" else 2.0)
    if g["a"]:
        return ("s", _in_seconds(1, g["au"]))
    if g["n"] and (n := number_value(g["n"])) is not None:
        return ("s", _in_seconds(n, g["u"])) if g["u"] else ("n", n)
    return None


def _half(m: re.Match[str]) -> str:
    if ap := re.search(r"([ap])\.?\s?m\b", m.group(0), re.I):
        return ap.group(1).casefold()
    if (noon := m.group("noon")) or m.group("h24"):
        early = noon.casefold() == "midnight" if noon else int(m.group("h24")) < 12
        return "a" if early else "p"
    hour = int(m.group("h") or 1)
    return "p" if hour > 12 else "" if hour else "a"


def _in_seconds(n: float, unit: str) -> float:
    return n * _SECONDS[unit.casefold().removesuffix("s")]


# read again for each claim of its paragraph
@lru_cache(maxsize=512)
def _numbers(text: str) -> tuple[_Number, ...]:
    text = written.LABEL.sub(lambda m: re.sub(r"\d", "x", m.group(0)), text)
    found = [(m, k) for m in _TOKEN.finditer(text) if (k := _key(m)) is not None]
    out = []
    end = 0  # where the number before ends: a bound never reaches past it
    for i, (m, key) in enumerate(found):
        # "five (5) messages" is one number, and "two minutes and 5 seconds" is one length
        if i and key == found[i - 1][1] and re.fullmatch(r"\s*\(\s*", text[end : m.start()]):
            end = m.end()
            continue
        if m.start() < end:
            continue
        stop = m.start("u") if m.group("u") else m.end("d") if m.group("d") else m.end()
        last, j = m.end(), i + 1
        while key[0] == "s" and j < len(found) and found[j][1][0] == "s":
            if not re.fullmatch(r"(?:,\s*|,?\s+(?:and\s+)?)", text[last : found[j][0].start()]):
                break
            key = ("s", float(key[1]) + float(found[j][1][1]))  # type: ignore[arg-type]
            last = found[j][0].end()
            j += 1
        kinds, start = set(), m.start()
        while (b := _BOUND.search(text, end, start)) and b.end() == start:
            if b.start() and re.match(r"[\w-]", text[b.start() - 1]) and text[b.start()].isalnum():
                break
            kind = next(k for n, k in enumerate(_ROW) if b.group(f"b{n}"))
            kinds.add(kind)
            start = b.start()
        said_to = len(text[:stop].rstrip(" -"))
        if (a := _BOUND_AFTER.match(text, last)) and (
            j >= len(found) or a.end() <= found[j][0].start()
        ):
            kind = str(a.lastgroup).rstrip("2")
            kinds.add(
                {"plus": "least", "after": "not before", "before": "not after"}.get(kind, kind)
            )
            said_to = a.end()
            # "16 or more minutes" is a length, as "at least 16 minutes" is
            if m.group("n") and not m.group("u") and (u := _THEN_UNIT.match(text, a.end())):
                key = ("s", _in_seconds(float(key[1]), u.group(1)))  # type: ignore[arg-type]
                last = u.end()
        if key[0] not in ("clock", "day"):
            kinds -= {"before", "after"}  # "after two calls", "by five men"
        until = found[j][0].start() if j < len(found) else len(text)
        around = (
            frozenset(_stem(w) for w in _content(" ".join(words)))
            for words in (
                _WORD.findall(text[end:start])[-4:],
                _WORD.findall(text[last:until])[:3],
            )
        )
        words = " ".join(text[start:said_to].split())
        half = _half(m) if key[0] == "clock" else ""
        year = re.search(r"\d{4}$", m.group(0)) if key[0] == "day" else None
        out.append(
            _Number(
                key,
                frozenset(kinds),
                words,
                *around,
                m.start(),
                last,
                half,
                year[0] if year else "",
            )
        )
        end = last
    return tuple(out)


_IRREGULAR = {
    "sent": "send", "wrote": "write", "written": "write", "made": "make", "got": "get",
    "took": "take", "taken": "take", "left": "leave", "spoke": "speak", "spoken": "speak",
    "met": "meet", "gave": "give", "given": "give", "said": "say", "told": "tell", "held": "hold",
    "kept": "keep", "paid": "pay", "bought": "buy", "sold": "sell", "saw": "see", "seen": "see",
    "went": "go", "gone": "go", "came": "come", "rang": "ring", "knew": "know", "known": "know",
    "found": "find", "shown": "show", "replies": "reply", "replied": "reply",
}  # fmt: skip
# "just" limits a number ("just six calls"), but not a time ("just after 9:05")
_ONLY = re.compile(
    rf"\b(?:only|solely|exclusively|just(?=\s+{_NUM}\b(?![:.]\d|\s*[ap]\.?m)))\b", re.I
)
_ONLY_KEPT = re.compile(
    r"\b(?:only|solely|exclusively|sole|single|just|one|alone|no\s+other|none|nothing)\b", re.I
)
_ONLY_SAID = re.compile(
    r"\b(?:only|solely|exclusively|sole|single|just|alone|no\s+other|nothing\s+(?:but|else))\b",
    re.I,
)
_THAN = r"(?:more|longer|fewer|less|later|earlier|greater|higher)\s+than"
# "no" is not "No. 5", nor "not only" a denial; a contraction counts ("didn't", "didnt" is left to
# the reader)
_NOT = re.compile(
    rf"\b(?:no(?!\.\s*\d|\s+{_THAN})|not"
    rf"(?!\s+(?:only|just|merely|simply|(?:to\s+)?exceed\w*|{_THAN})\b)"
    r"|never|none|neither|nor|nothing|nobody|without|cannot|unable|fail(?:s|ed)?"
    r"\s+to)\b|(?<!\w)\w{1,20}n['\u2019]t\b",
    re.I,
)
# other ways to say that something is not there: a claim or a paragraph with one denies too
_ABSENT = re.compile(
    r"\b(?:un(?!related\b|ited\b)\w+ed|un(?:read|sent|seen|heard)|missed|absen(?:t|ce)|lack(?:s|ed|ing)?|stopp(?:ed|ing)\s+\w+ing|ceased|cut\s+off|missing|only|last"
    r"|instead|rather|den(?:y|ies|ied)|refus\w+|exclud\w+|no\s*-\s*\w+|zero|0\s+seconds?)\b",
    re.I,
)
_DENIAL = re.compile(f"{_NOT.pattern}|{_ABSENT.pattern}", re.I)
# of those, the ones that deny only beside other words: they never explain a "not" of the claim's
_WEAK = frozenset({"only", "last", "instead", "rather"})
_MISSED_CALL = re.compile(r"\bmissed(?=\s+calls?\b)", re.I)  # a kind of record, no act
_LATER = re.compile(r"\b(?:after|later|since|subsequent\w*|further)\b", re.I)
# words that deny as "not" does; read in the paragraph only
_DENIES = re.compile(
    _NOT.pattern
    + r"|\b(?:stopp(?:ed|ing)\s+\w+ing|ceased|cut\s+off|refused|denied|lacked|absent)\b",
    re.I,
)
# where one statement of a sentence ends and the next begins, so that a "not" is read with the
# words it denies ("47 calls, none of which lasted longer than two minutes, and 63 messages")
_CLAUSE = re.compile(
    r";|\s\u2014\s|,\s+(?=(?:and|but|although|though|while|whereas|however|so|because|when|with"
    r"|which|who|that|used|all|not|no|none|never|nor)\b)"
    r"|\s(?=(?:but|although|though|whereas|beyond|except|besides|without|with\s+no)\b)"
    r"|\sand\s+(?=(?:that|may(?!\s+\d)|might|did|does|do|was|is|were|are|had|has|have|no|not|never|none)\b)",
    re.I,
)
# a verb of what someone did, in the past: after "and" or a comma it opens a new statement, and
# after "did not" it stands in words told or added ("did not say that he texted")
_DID = (
    r"(?:(?!\w*(?:hundred|need|speed)\b)\w{2,}ed|sent|wrote|made"
    r"|got|took|left|spoke|met|gave|said|told|held|kept|paid"
    r"|bought|sold|saw|went|came|rang|knew|found|drove|ran|began|did|had|has|have|was|were|is|are)"
)
_PAST = re.compile(rf"\b{_DID}\b", re.I)
_SUBJECT = r"(?:he|she|they|it|we|I|(?:the\s+)?[A-Z][\w'\u2019-]*(?:\s+(?:[A-Z]\w*|\d+))?)"
_NEXT_ACT = re.compile(
    rf"(?:,\s*(?:and\s+)?|\s+and\s+)(?=(?:{_SUBJECT}\s+|(?<!\d{{4}},\s))"
    rf"(?:(?:then|later|also|again|instead)\s+)?{_DID}\b)"
)
# a new sentence, or another thing beside the one denied: "a missed call and a call at 9:10 p.m."
_NEXT_THING = re.compile(
    r"(?<=[.?!])\s+(?=(?-i:[A-Z]))"
    rf"|(?<!\d)\s+and\s+(?=(?:an?|some|several|many|\d+|{_ONE_WORD})\s+[a-z]{{4,}})",
    re.I,
)
# words told or added after a denial, which it does not reach: "not aware that he texted"
_TOLD = re.compile(
    r"\b(?:that|why|how|whether|because|since|until|till|unless|before|after|when|while|who|which"
    r"|if|as)\b",
    re.I,
)
# where the words that say what did not happen end ("did not text | DIAZ at 9:05")
_WITH_WHOM = re.compile(
    r"\b(?:to|from|with|at|on|in|into|between|by|for|during|about|of|among|through|within)\b"
    r"|[;:()]|,(?!\s*\w+ed\b)",  # "never called, texted or met"
    re.I,
)
_BE = re.compile(r"\b(?:is|are|was|were|be|been|being)\s*$", re.I)
_DOES = re.compile(
    r"\b(?:did|does|do|could|would|will|can)\s*$|^(?:did|does|do|could|would|wo|ca)n", re.I
)
_OF_THINGS = frozenset("no none neither nor nothing nobody zero".split())
_EXCEPT = re.compile(
    r"\b(?:until|till|unless|except(?:ing)?|besides|apart\s+from|aside\s+from|other\s+than)\b"
    r"(?:\s+[\w:.'\u2019-]+){0,3}",
    re.I,
)
# words that name how a record came about or was read. "No texts were recorded" and "did not
# locate any texts" say the same, so one missing changes nothing
_LIGHT = frozenset(
    "find locate identify record contain show reflect appear exist see recover have includ hold"
    " list log observ be com occur take exchang send make plac receiv get kind ever even single"
    " respect separat still yet again actual thi item phone themselv itself himself herself".split()
)
_OUT = frozenset("send make plac writ initiat".split())
_IN = frozenset("receiv get".split())
# a narrower word a denial of the wider one covers: "no contact" also says no calls
_ANSWERS = {"answer", "repl", "respond", "respons"}
_ASKED = frozenset("call messag text imessag voicemail email".split())
_GETS = frozenset("get gett got receiv draw drew drawn bring brought".split())
_WIDER = {
    "text": {"messag", "contact", "communicat"},
    "imessag": {"messag", "contact", "communicat"},
    "messag": {"contact", "communicat"},
    "call": {"contact", "communicat"},
    **dict.fromkeys(_ANSWERS, _ANSWERS),
}
_NAME = re.compile(r"(?<![\w@])@?[A-Z][\w'\u2019-]*\w")
# who sent or placed what an answer is given to: "ZELMAN sent SABRINK a message and got no reply"
_CAPITALS = r"(?:@?[A-Z][\w.-]*\w\s+){0,2}@?[A-Z][\w-]*\w"
_SENDER = re.compile(
    rf"(?P<a>{_CAPITALS})\s+(?:(?:had|then|also|later|again|first)\s+)*"
    r"(?:sent|wrote|texted|messaged|emailed|called|phoned|telephoned|dialed|placed|made|left)\b"
    rf"|(?P<b>{_CAPITALS})['\u2019]s?\s+(?:[\w:.-]+\s+){{0,4}}?(?:messages?|texts?|calls?|e?mails?)\b"
    rf"|\b(?:messages?|texts?|calls?|e?mails?)\s+(?:to\s+{_CAPITALS}\s+)?from\s+(?P<c>{_CAPITALS})"
    rf"|(?:^\s*|[,;]\s+|\band\s+)(?P<d>{_CAPITALS})\s+(?:got|received|had|drew)\s*$"
)
_TELEPHONE = re.compile(r"(?:\(?\d{3}\)?[\s.-]?)?\d{3}[.-]\d{4}\b")
_BELIEF = re.compile(
    r"\bI\s+(?:\w+\s+)?(?:believe|understand|suspect|conclude|infer|think)\b"
    r"|\b(?i:based\s+(?:up)?on\s+my(?:\s+training(?:\s+and\s+experience)?)?|(?:in|on|from)\s+my\s+(?:\w+\s+){0,2}(?:experience|opinion"
    r"|training))\b|\b[Aa]ffiant\s+(?:\w+\s+)?believes\b"
)
_BELIEF_KEPT = re.compile(
    r"\b(?:believ\w+|belief|understand\w*|understood|suspect\w*|conclud\w+|infer\w*|opinion|training"
    r"|experience|thinks?|views?|interpret\w*|according|states?\s+that)\b",
    re.I,
)
_HEDGE = re.compile(
    r"\b(?:appear(?:s|ed)?\s+to|it\s+appears|[Aa]pparently|likely|[Pp]robably|[Pp]ossibly|may|might|could"
    r"|(?:unclear|unknown|uncertain|undetermined|known|clear|certain|sure|into|determin\w+|verif\w+"
    r"|confirm\w*|establish\w*|learn\w*|investigat\w+|question)\s+(?:\w+\s+)?whether|[Pp]resumably|(?:believed|thought|said|reported|alleged)\s+to\s+(?:be|have)"
    r"|consistent\s+with|purportedly|reportedly|allegedly|supposedly|seem(?:s|ed)?\s+to"
    r"|suggest(?:s|ed)?|would|going\s+to|(?:plan(?:s|ned)|tri(?:es|ed)|attempt(?:s|ed)|inten(?:ds|ded)"
    r"|want(?:s|ed)|hope(?:s|d)|agree(?:s|d)|offer(?:s|ed)|promise(?:s|d)|threaten(?:s|ed)"
    r"|arrange(?:s|d)|prepare(?:s|d)|asked)\s+to)\b"
)  # lower case only: "May" is a month
_HEDGE_KEPT = re.compile(
    r"\b(?:whether|unclear|unknown|presum\w+|thought|said|appear\w*|apparent\w*|likely|probabl\w+|possibl\w+|may|might|could|consistent|purported\w*"
    r"|reported\w*|alleged\w*|supposed\w*|seem\w*|suggest\w*|believ\w+|would|will|going\s+to"
    r"|plan\w*|tr(?:y|ied|ies|ying)|attempt\w*|inten\w+|want\w*|hop(?:e|es|ed|ing)|agree\w*|offer\w*"
    r"|promis\w+|threat\w*|arrang\w+|prepar\w+|ask\w*|unable|fail\w*|not|never|\w+n['\u2019]t)\b"
)
# "if" and "unless", but not "asked if he was home"
_CONDITION = re.compile(
    r"(?<!\bas )\b(?:[Uu]nless|UNLESS|[Pp]rovided\s+that|[Oo]n\s+condition\s+that|IF"
    r"|[Ii]n\s+case(?!\s+(?:(?i:no|numbers?|files?|reports?|dockets?|records?|law)\b|\d))"
    r"|[Aa]ssuming\s+(?:that\b|(?=(?:the|this|his|her|their)\s|[A-Z]))|(?:(?<=^)|(?<=[.;]\s))Had\s+(?=(?:he|she|they|the|[A-Z]))"
    r"|(?<!ask )(?<!asked )(?<!asking )(?<!asks )(?<!know )(?<!see )(?<!determine )(?<!him )"
    r"(?<!her )(?<!them )(?<!me )(?<!even )[Ii]f)\b"
)
_CONDITION_KEPT = re.compile(
    r"\b(?:if|unless|provided\s+that|in\s+case|assuming|condition\w*|would)\b", re.I
)
_ATTRIBUTED = re.compile(
    r"\baccording\s+to\s+(?:[\w'\u2019-]+\s*){1,4}"
    r"|(?<![\w'\u2019-])[\w'\u2019-]{1,60}\s+(?:said|stated|claimed|advised|told\s+(?:me|us|agents?|officers?|detectives?"
    r"|investigators?|police|deputies))\b(?!\s*[,:]?\s*[\"\u201c])",
    re.I,
)
_ATTRIBUTED_KEPT = re.compile(
    r"\b(?:according|per|said|says?|stat(?:es?|ed)|claim(?:s|ed)|advis\w+|told|report\w*|records?"
    r"|shows?|account)\b",
    re.I,
)
_RANGE = re.compile(
    rf"\b(?:between|from)\b[^;,()\d]{{0,25}}?{_NUM}[^;]{{0,40}}?\b(?:and|through|to|until)\b[^;.]{{0,40}}?"
    rf"{_NUM}(?:\s*[ap]\.?m\b\.?)?"
    rf"|\b(?:after|before|since|until|through)\s+(?:about\s+|approximately\s+)?"
    rf"(?:\w+\.?\s+)?\d[\d:]*(?:\s*[ap]\.?m\b\.?)?",
    re.I,
)
_TIMED = re.compile(
    r"\d{1,2}:\d{2}|\b\d{4}\s+hours\b|\b(?:january|february|march|april|may|june|july|august"
    r"|september|october|november|december|(?:jan|feb|mar|apr|jun|jul|aug|sept?|oct|nov|dec)\.?)\s+\d"
    r"|\b(?:mon|tues|wednes|thurs|fri|satur|sun)day|\d{1,4}[/-]\d{1,2}[/-]\d{1,4}"
    r"|\b(?:during|before|after|since|until|night|morning|evening|afternoon|day|week"
    r"|month|period|window|hours?|time|then|[ap]\.m)\b",
    re.I,
)
_APP = re.compile(
    r"\b(?:whatsapp|signal|telegram|imessages?|sms|instagram|snapchat|facebook|messenger|wickr"
    r"|wechat|viber|threema|kik|discord|facetime|skype|tiktok)\b",
    re.I,
)
_APP_CALLS = re.compile(  # an app that the calls themselves went over
    rf"(?:{_APP.pattern})\s+(?:(?:voice|video|audio)\s+)?calls?\b"
    rf"|\bcalls?\b(?:(?!(?-i:\band\s+[a-z]))[^.;,]){{0,60}}?\b(?:on|via|over|through|using|in)\s+(?:the\s+)?(?:{_APP.pattern})",
    re.I,
)
_HELD_ON = re.compile(
    r"\b(?:recorded|stored|found|located|contained|recovered)\s+(?:on|in|from)\s+"
    r"(?:the\s+)?((?:[A-Z0-9#][\w'\u2019-]*|i[A-Z]\w+)(?:\s+[A-Z0-9][\w'\u2019-]*)*)"
)
_WHICH_KIND = re.compile(
    r"\b(?:outgoing|incoming|missed|user-generated|completed|deleted|unread|unanswered)\b", re.I
)
# what the data covers, said beside an absence ("the location history begins on Feb. 9, 2026")
_COVERS = re.compile(
    r"\b(?:data|histor(?:y|ies)|records?|logs?|backup|database|extraction|export|entries|messages)\b"
    r"[^.;]{0,60}?\b(?:covers?|begins?|starts?|ends?|goes?\s+back|go\s+back|reach(?:es)?\s+back"
    r"|extends?|spans?|(?:is|are)\s+(?:limited|available)|retain(?:s|ed)?|(?:contain|include)s?\s+no"
    r"|do(?:es)?\s+not\s+(?:cover|include|go|contain|reach))\b"
    r"(?:[^.;]|\.(?=\s*\d)|(?<=[a-z])\.(?=\s+\d)){0,60}?\d(?:[^.;]|\.(?=\s*\d)){0,45}",
    re.I,
)
_MOMENT = re.compile(
    r"\b(?:jan|feb|mar|apr|may|june?|july?|aug|sept?|oct|nov|dec)[a-z]*\.?\s+\d{1,2}\b(?!:)"
    r"|\b\d{1,2}:\d{2}(?::\d{2})?|\b\d{1,4}[/-]\d{1,2}[/-]\d{1,4}\b|\b\d{4}(?=\s+hours\b)"
    r"|\b\d{1,2}(?=\s*[ap]\.?m\b)",
    re.I,
)
# a day, a month or "that night": the time a count or an absence speaks of
_A_TIME = re.compile(
    r"\b(?:january|february|march|april|may|june|july|august|september|october|november|december"
    r"|(?:jan|feb|mar|apr|jun|jul|aug|sept?|oct|nov|dec)\.?)(?:\s+\d{1,2}(?:st|nd|rd|th)?\b(?!:))?"
    r"(?:,?\s+(?:of\s+)?\d{4}\b(?!\s+h))?"
    r"|\b\d{1,4}[/-]\d{1,2}[/-]\d{1,4}\b|\b(?:mon|tues|wednes|thurs|fri|satur|sun)day\b"
    r"|\bon\s+\d{1,2}/\d{1,2}\b"
    r"|\b(?:that(?:\s+same)?|the\s+(?:same|next|following|previous|prior))"
    r"\s+(?:day|date|night|morning|evening|afternoon|week|weekend|month|year)\b"
    r"|\b(?:the|a|one|two|three|four|several|\d+)\s+(?:days?|nights?|weeks?|months?)"
    r"\s+(?:before|after|later|earlier|prior)\b"
    r"|\bthe\s+(?:\w+\s+)?weekend\b|\b(?:in|during|throughout)\s+\d{4}\b(?!\s+h)",
    re.I,
)
# a month with no day or year is one only in such places: "in March", never "April JONES"
_BARE_MONTH = re.compile(r"(?!\w+day$)[a-z]+\.?", re.I)
_BEFORE_A_MONTH = re.compile(
    r"\b(?:in|of|during|for|from|since|until|through|throughout|between|and|or|to|by|early|late"
    r"|mid|all|last|next|this|that)[\s-]+$",
    re.I,
)
# a name can follow these too ("calls to April JONES"), but not between months ("March to May")
_BEFORE_A_NAME = re.compile(r"(?<!\w)(?:from|to|by|and|or|for|between)\s+$", re.I)
_BETWEEN_MONTHS = re.compile(rf"\b{guard._MONTH}(?:,?\s+\d{{4}})?\s+(?:to|and|or)\s+$", re.I)
_TO_A_MONTH = re.compile(rf"\s+(?:to|and|or|through|until)\s+{guard._MONTH}\b", re.I)
# a claim that says which day it speaks of, with or without a date ("on that day", "the period")
_SAYS_WHICH_DAY = re.compile(
    r"\b(?:that|this|the)\s+(?:\w+\s+)?(?:day|date|week|month|year|period|window)\b", re.I
)
_A_DATE = (
    rf"(?:\d{{1,2}}(?:st|nd|rd|th)?\s+(?:of\s+)?{guard._MONTH}(?![a-z])(?:,?\s+\d{{4}}\b)?"
    rf"|{guard._MONTH}(?![a-z])(?:\s+\d{{1,2}}(?:st|nd|rd|th)?\b(?!:))?(?:,?\s+\d{{4}}\b)?"
    r"|\d{1,2}/\d{1,2}(?:/\d{2,4})?\b|(?:mon|tues|wednes|thurs|fri|satur|sun)day\b)"
)
_DAYS_APART = re.compile(  # "on March 5 and March 7, 2026", "March 5th, 6th and 7th", "3/5 and 3/7"
    rf"(?<![\w/]){_A_DATE}(?:(?:\s*,)?\s*"
    r"(?:\b(?:and|or|through|to|as\s+well\s+as)\s+|[&\u2013\u2014-]\s*|(?<=,)\s*)(?:on\s+|in\s+)?"
    rf"(?:{_A_DATE}|\d{{1,2}}(?:st|nd|rd|th)?\b(?!:|/|\s+(?!and\b|or\b|through\b|to\b)[a-z])"
    r"(?:,?\s+\d{4}\b)?))+",
    re.I,
)
_DATES = re.compile(rf"{_DAYS_APART.pattern}|(?<![\w/]){_A_DATE}", re.I)
_ONE_DAY = re.compile(  # each of them: "March 5", "7" after it, "5 March", "3/7", "Friday"
    r"(?P<m>\d{1,2})/(?P<d>\d{1,2})(?:/(?P<y>\d{2,4}))?"
    rf"|(?:(?P<first>\d{{1,2}})(?:st|nd|rd|th)?\s+(?:of\s+)?(?P<later>{guard._MONTH})(?![a-z])"
    rf"|(?P<month>{guard._MONTH})(?![a-z])(?:\s+(?P<day>\d{{1,2}})(?:st|nd|rd|th)?\b(?!:))?"
    r"|(?P<week>(?:mon|tues|wednes|thurs|fri|satur|sun)day)"
    r"|(?<![\d/])(?P<bare>\d{1,2})(?:st|nd|rd|th)?\b(?![:/]))(?:,?\s+(?P<year>\d{4})\b)?",
    re.I,
)
# the day the phone was seized, or its export read, right beside what was done
_TAKEN = r"(?:seized|recovered|extracted|imaged|obtained|searched|examined|reviewed|analyzed)"
_TAKEN_BEFORE = re.compile(
    rf"\b{_TAKEN}\s+((?:(?!and\b|for\b)[\w'\u2019]+\s+){{0,7}}?)on\s+$", re.I
)
_TAKEN_AFTER = re.compile(
    r"^,?\s+(?:pursuant\s+to\s+[^,.;]{1,60},\s*)?(?:I|we|(?:(?:a|an|the|your|law|forensic|special)\s+)*"
    r"(?:agents?|affiant|investigators?|officers?|detectives?|enforcement|examiners?|lab|police|fbi"
    r"|dea|atf)(?:\s+[A-Z][\w'\u2019-]*){0,2})"
    rf"\s+(?:\w+ly\s+)?{_TAKEN}\b",
    re.I,
)
_CALLS = re.compile(r"\bcalls?\b", re.I)
# "all seven texts", "the messages between X and Y": said of every record, so its limits matter
_EVERY = re.compile(
    r"^\W*(?:all|every|each)\b|^The\s+(?:[\w-]+\s+){0,3}(?:messages|texts|calls|iMessages)\s+"
    r"(?:between|from|exchanged)\b",
    re.I,
)
_NEAR = re.compile(r"\b(?:near|nearby|vicinity|close\s+to)\b", re.I)
_WITHIN = re.compile(
    rf"\bwithin\s+(?:\w+\.?\s+)?({_AMOUNT})[\s-]+(?:meters?|metres?|feet|yards?|miles?"
    r"|kilomet(?:er|re)s?|km)\b",
    re.I,
)
_AFTER_TIME = re.compile(
    r"(?<=[ap]\.m\.)\s+(?=(?:The|I|On|At|A|An|In|It|He|She|They|This|That|These|Those|There|No|None)\s)"
    # and before a message in lower case: 'not at home. "only 2 left", MARBIN wrote'
    r"|(?:(?<=[A-Za-z]{3}\.)|(?<=\d\.)(?<!^\d\.)(?<!^\d\d\.)(?<!^\d\d\d\.))\s+"
    r"(?=[\"\u201c][^\"\u201c\u201d]+[\"\u201d],?\s+(?:the\s+)?[A-Z])"
)
# "at 8:03 a.m. TREVANT did not call": a new sentence, where the one before already says what was
# done ("At 8:03 a.m. TREVANT called" is one)
_AFTER_TIME_SOMEONE = re.compile(
    rf"(?<=[ap]\.m\.)\s+(?=[A-Z][\w'\u2019-]+\s+(?:[A-Z][\w'\u2019-]*\s+)?{_DID}\b)"
)
_LABEL = re.compile(r"\s*\(?(?:\d+|[a-z])[.)]\s+")
# a paragraph may open on a message in lower case, with its writer right after it
_OPENS_ON_A_QUOTE = re.compile(
    r"\s*(?:\"[^\"]+\"|\u201c[^\u201c\u201d]+\u201d),?\s+(?:the\s+)?[A-Z@+(\d]"
)
_WORD = re.compile(r"[^\W_][\w'\u2019@.-]*")
_SMALL = frozenset(
    "a an the of to on at in by and or with from for as is was were are be been had has have did "
    "do does that which who this these those it its his her their he she they i my me no not never "
    "none neither nor any other also there between after before during affiant your states shows "
    "show records record paragraph believe believes number numbers period same date two".split()
)
# a word in the rest of a message that can turn the part quoted ("i did [not] take it"), as people
# type it
_TURNS = re.compile(
    _NOT.pattern
    + r"|\b(?:(?:did|do|does|ca|wo|is|are|was|were|ai|have|has|had|would|could|should)nt|nah|nope"
    r"|only|just|if|unless|until|till?|except|but|maybe|might|jk|kidding)\b",
    re.I,
)
# ... and one that turns the whole message
_TURNS_WHOLE = re.compile(
    _NOT.pattern
    + r"|\b(?:(?:did|do|does|ca|wo|is|are|was|were|ai|have|has|had|would|could|should)nt|nah|nope"
    r"|if|unless|until|maybe|might|jk|kidding)\b",
    re.I,
)
_SCOPED = frozenset({ClaimType.ABSENCE, ClaimType.COUNT})


def _bare(text: str) -> str:
    """Quoted words out, spacing folded: a "not" inside a message is the message's."""
    return " ".join(guard._QUOTE.sub(
        lambda m: m.group(1) if guard._labels_only(m.group(1)) else ' "" ', text
    ).split())  # fmt: skip


@lru_cache(maxsize=512)
def _statements(paragraph: str) -> list[tuple[int, int]]:
    """The paragraph's sentences (core/timeline/stated.py), joined again where one was cut after
    an abbreviation ("dated before Feb." / "25, 2026") and split where one runs on after a time
    ("at 9:18 p.m. The phone ..."), so a "not" is never read into the next sentence."""
    parts: list[tuple[int, int]] = []
    for s, e in sentences(paragraph, cut_in_doubt=True):
        opens = paragraph[s:e].lstrip()[:1]
        if parts and (opens.isdigit() or opens.islower()) and not _LABEL.match(paragraph[s:e]):
            parts[-1] = (parts[-1][0], e)
        else:
            parts.append((s, e))
    out = []
    for s, e in parts:
        at = s
        for m in sorted(
            (
                *_AFTER_TIME.finditer(paragraph, s, e),
                *_AFTER_TIME_SOMEONE.finditer(paragraph, s, e),
            ),
            key=lambda m: m.start(),
        ):
            if m.re is _AFTER_TIME_SOMEONE and not _PAST.search(paragraph, at, m.start()):
                continue
            out.append((at, m.start()))
            at = m.end()
        out.append((at, e))
    return out


@lru_cache(maxsize=512)
def _content(text: str) -> set[str]:
    words = (re.sub(r"['\u2019]s$", "", w.strip(".'\u2019-")) for w in _WORD.findall(text))
    return {w.casefold() for w in words} - _SMALL - {""}


def _stem(word: str) -> str:
    """The word without its ending: "texted", "texting" and "texts" are one."""
    w = _IRREGULAR.get(word, word)
    for end in ("ing", "ied", "ies", "ed", "es", "s", "e", "y"):
        if w.endswith(end) and len(w) - len(end) >= 3:
            w = w[: -len(end)]
            break
    return w[:-1] if len(w) > 4 and w[-1] == w[-2] and w[-1] not in "ls" else w


def _said(m: re.Match[str]) -> str:
    return " ".join(m.group(0).split()).strip(" ,:")


def source_sentences(text: str, paragraph: str, span: str = "") -> list[str]:
    """The paragraph's sentences the claim came from: those its span touches (where the span
    stands in several places, the one sharing most of the claim's words), or, with no span to go
    by, the one sentence sharing most of its words."""
    parts = _statements(paragraph)
    if not parts:
        return []
    said = _content(text)
    share = [len(said & _content(paragraph[s:e])) for s, e in parts]
    places = [
        [i for i, (s, e) in enumerate(parts) if s < m.end() and m.start() < e]
        for m in re.finditer(extract.span_pattern(span, paragraph), paragraph)
    ]
    places = [p for p in places if p] or [[max(range(len(parts)), key=share.__getitem__)]]
    best = max(places, key=lambda p: sum(share[i] for i in p))
    return [paragraph[parts[i][0] : parts[i][1]] for i in best]


def _cut(claim: str, paragraph: str, source: str) -> list[Limit]:
    """The paragraph opens in the middle of a sentence, and the claim was read from it: what
    stands before, a "none of" included, is not there to be seen."""
    body = paragraph[m.end() :] if (m := _LABEL.match(paragraph)) else paragraph.lstrip()
    if not body.split() or not body.split()[0].islower() or _OPENS_ON_A_QUOTE.match(body):
        return []
    s, e = _statements(body)[0]
    first = _content(body[s:e])
    if body[s:e].strip() in source or 2 * len(first & _content(claim)) >= len(first) > 0:
        return [Limit("cut", " ".join(body.split()[:6]))]
    return []


def _quotes(text: str) -> list[str]:
    """What stands between quotation marks, double or single (a run of three or more words), in
    one spelling of marks and spaces; a document's own label ("TARGET PHONE") is not a quote."""
    text = " ".join(extract._quote_marks(text).split())
    found = [m.group(1) for m in extract._CLAIM_QUOTE.finditer(text)]
    found += [
        m.group(1) for m in extract._SINGLE_QUOTE.finditer(extract._CLAIM_QUOTE.sub(" ", text))
    ]
    return [q for q in found if not guard._labels_only(q) or not re.search(r"[^\W\d_]", q)]


def _quote_cut(text: str, paragraph: str) -> list[Limit]:
    """The claim quotes part of a message, and a part it leaves out says "not", "only" or "if":
    the paragraph quotes "i did not take it", the claim "take it". Words the claim quotes in a
    second quote are not left out, nor is anything where the claim's quote is a whole message, but
    that message may go on after a comma ("I will," he wrote, "never pay you"), and the same words
    may be another person's whole message: both are named."""

    def words(q: str) -> str:
        bare = (w.strip(".,;:!?()'\"“”«»") for w in extract._plain(q).casefold().split())
        return f" {' '.join(bare)} "

    mine = {words(q) for q in _quotes(text)} - {"  "}
    if not mine:
        return []
    found = _quotes(paragraph)
    messages = [(q, words(q)) for q in found]
    plain = " ".join(extract._quote_marks(paragraph).split())
    for first, then in zip(found, found[1:], strict=False):
        end = plain.find(first) + len(first)
        between = plain[end : max(end, plain.find(then, end))]
        if first.endswith(",") and not re.search(r"[.!?] +[^\W\d_a-z]", between):
            messages.append((f"{first} ... {then}", words(first) + words(then)))
    out = []
    for q, whole in messages:
        # every quote of the claim is looked for in the message as it stands: taken out one by one,
        # a short one ("the kiddo") could break the whole message that the claim quotes as well
        left = list(whole)
        for part in mine:
            at = whole.find(part)
            while at >= 0:
                left[at + 1 : at + len(part) - 1] = " " * (len(part) - 2)
                at = whole.find(part, at + 1)
        rest = "".join(left)
        if rest != whole and _TURNS.search(rest):
            out.append(Limit("quote", q))
    return out


_TELLS = re.compile(
    r"\bthat\s+(?!(?:day|night|evening|morning|afternoon|date|time|number|phone)\b)"
    r"|\b(?:admit|agree|den(?:y|ie)|confirm|tell|told|say|said|ask|offer|promis|refus|threaten"
    r"|instruct|warn|claim|explain|arrang|confess)\w*\b",
    re.I,
)


_SENT_ONE = re.compile(  # says that there was a message, not what it says
    r"\bsent\s+(?:[\w'\u2019@.-]+\s+){0,5}?(?=(?:messages?|texts?|i?messages?|e-?mails?|replies|reply)\b)",
    re.I,
)
_OF_A_RECORD = {  # words that say only that there was a message or another record
    _stem(w)
    for w in "sent wrote texted messaged emailed called phoned telephoned dialed placed made left"
    " received got exchanged replied responded answered contacted communicated posted shared"
    " forwarded missed connected lasted contained included showed quoted used said told stated had"
    " has have was were is are did dated timed addressed recorded stored attached asked"
    " occurred happened referred communication conversation contact message text call recipient"
    " sender statement reply user heard authored first last next earlier later".split()
}


def _reworded(text: str, claim: str, paragraph: str, from_: Sequence[str]) -> list[Limit]:
    """Each message the claim tells in its own words, where the paragraph quotes it. Whether "he
    sent the money" is what "I did not send the money" says is for the examiner to read, so the
    claim is marked however close it is; a "not" or an "if" of the message that the claim has
    nothing like is named too. A message it quotes from is left to `_quote_cut`."""

    def stems(s: str) -> set[str]:
        return {_stem(w) for w in _content(s) if not re.fullmatch(_NUM, w)}  # `_facts` has them

    mine = [" ".join(q.casefold().split()).strip(" .,!?") for q in _quotes(text)]
    said = stems(_SENT_ONE.sub(" ", claim))
    # what no word outside the quotes says ("ROSS pays VANN") can only be read into a message
    acts = _stems(_SENT_ONE.sub(" ", claim)) - _OF_A_RECORD
    acts -= _stems(_bare(paragraph)) | stems(_bare(paragraph))
    out: list[Limit] = []
    for part in dict.fromkeys([*from_, *(paragraph[s:e] for s, e in _statements(paragraph))]):
        outside = stems(_bare(part))
        for q in _quotes(part):
            turn = _TURNS_WHOLE.search(q)
            if len(q.split()) < 2 and not turn:
                continue  # a name or an account
            if any(m and (m in q.casefold() or q.casefold() in m) for m in mine):
                continue
            shared = (said & stems(q)) - outside
            told = shared or acts or (not mine and _TELLS.search(claim))
            # "ROSS was there" for "I was not there"
            told = told or (
                turn and not _stems(claim) & _OF_A_RECORD - _stems("had was were is did")
            )
            if part in from_ and told or len(shared) > 1:
                out.append(Limit("reworded", q))
                if turn and not (_TURNS.search(claim) or _DENIAL.search(claim)):
                    out.append(Limit("lost", _said(turn)))
    return out


def _bounds(claim: str, source: str, others: Iterable[str]) -> list[Limit]:
    """An "about", "at least" or "more than" that stands at a number in the paragraph and not at
    the same number in the claim, or the reverse, or a different one. Numbers are compared by
    value ("5" and "five"). Where the claim's sentence gives a number twice, the one with the
    claim's words around it is read; where it does not give it, the rest of the paragraph is."""
    own = _numbers(source)
    rest = [x for o in others for x in _numbers(o)]

    def alike(n: _Number, x: _Number) -> int:
        kept = x.kinds - {"exactly"} == n.kinds - {"exactly"}
        return 4 * len(n.after & x.after) + 2 * len(n.before & x.before) + 3 * kept

    out = []
    mine = _numbers(claim)
    for n in mine:
        same = [x for x in own if x.key == n.key] or [x for x in rest if x.key == n.key]
        most = max((alike(n, x) for x in same), default=0)
        best = [x for x in same if alike(n, x) == most]
        if not best and n.kinds - {"before", "after"}:
            out.append(Limit("added", n.words))
        for x in best:
            if any(alike(o, x) > most for o in mine if o.key == n.key):
                continue  # the claim gives the number twice, and this is the other one
            if x.kinds - n.kinds - {"exactly"}:
                out.append(Limit("lost", x.words))
            # "two days after March 9" can be how it tells "On March 9 ... Two days later"
            if n.kinds - x.kinds - {"before", "after"}:
                out.append(Limit("added", n.words))
    return out


def _added(claim: str, source: str) -> list[Limit]:
    """An "only" its sentence does not say."""
    if (m := _ONLY.search(claim)) and not _ONLY_SAID.search(source):
        return [Limit("added", _said(m))]
    return []


def _negation(claim: str, source: str, others: list[str], cited: bool) -> list[Limit]:
    """A "not" the claim has and its own part of the sentence does not, or the reverse. Each
    denial of the claim must be one the paragraph makes of the same act and the same people:
    "missed a call and texted DIAZ" does not say that he did not text. With `cited` (the model
    named the claim's sentence) it must stand there, or in another sentence that shares at least
    as many of the claim's words."""
    has = source.casefold()
    mine = [
        d
        for d in _denials(claim)
        if d.plain or d.said.casefold() not in {*_WEAK} and d.said.casefold() not in has
    ]
    if mine:
        said = _content(claim)
        own = len(said & _content(source)) if cited else 0
        later = _LATER.search(claim)  # "the last call" says only that none came after it
        given: list[_Denial] = []
        anywhere: list[_Denial] = []
        for x in (source, *others):
            found_in = [d for d in _denials(x) if later or d.said.casefold() != "last"]
            anywhere += found_in
            if x is source or len(said & _content(x)) >= own:
                given += found_in
        but = []
        for d in mine:
            same = [g for g in (given if d.plain else anywhere) if _same(d, g)]
            if not same:
                return [Limit("added", d.said)]
            if all(g.but for g in same) and not _EXCEPT.search(claim):
                but.append(Limit("lost", same[0].but))
        if len(mine) > len(anywhere):
            return [Limit("added", mine[0].said)]
        # its other parts can still have lost one ("did not call DIAZ and texted PETROV")
        for p in _parts(claim):
            if _DENIAL.search(p):
                continue
            for g in given:
                if g.verb in _stems(p) - _LIGHT and not any(_same(d, g) for d in mine):
                    return [Limit("lost", g.said)]
        return but[:1]
    found = _denied(claim, source, 0.6)
    if found is None:  # a claim can be drawn from more sentences than its span touches
        own_words = _content(source)
        found = next((w for o in others if (w := _denied(claim, o, 0.6, own_words))), None)
    found = found or _turned(claim, source, others)
    return [Limit("lost", found)] if found else []


def _turned(claim: str, source: str, others: list[str]) -> str | None:
    """The words that deny an act the claim says was done, when the paragraph writes the act only
    to deny it: "DIAZ did not answer" beside "called DIAZ, who answered". The claim's sentence
    is read, and, when it does not write the act, the others that name one of its people. The
    claim here denies nothing."""

    def acts(text: str) -> list[str]:
        words = [min(w) for x in _WORD.findall(text) if (w := _stems(x))]
        return ["answer" if w in _ANSWERS else w for w in words]

    said = set(acts(claim)) - _LIGHT
    people = {n for _, n in _names(claim)}
    own = acts(source)
    for text in (source, *others):
        words = Counter(own if text is source else acts(text))
        for d in _denials(text):
            verb = "answer" if d.verb in _ANSWERS else d.verb
            if verb not in said or d.but:
                continue
            if text is not source and (verb in own or not (d.who | d.whom) & people):
                continue
            # "unanswered" and "missed" do not write the act's own word
            if words[verb] <= (0 if verb not in acts(d.said) and not d.plain else 1):
                return d.said
    return None


@dataclass(frozen=True)
class _Denial:
    """One "not", "none of", "missed" or "unanswered", with what its part of the sentence says."""

    said: str
    plain: bool  # "not" or "none of", not another way to say so
    act: frozenset[str]  # the words right after it: what did not happen
    verb: str  # the first of them, for a "did not text", or "answer" for "unanswered"
    done: frozenset[str]  # the act before a "no": "deleted no messages"
    reach: frozenset[str]  # every word it can deny
    things: frozenset[str]  # what it is said of: "the calls were not answered"
    got: bool | None  # True for "received no", False for "sent no" and "did not text"
    who: frozenset[str]  # the names before it
    whom: frozenset[str]  # and after it
    when: frozenset[tuple[object, ...]]  # the clock times and days beside it
    but: str  # what is excepted: "until 9:05 p.m."


_REACH = 400  # characters


def _parts(text: str) -> list[str]:
    """The parts of a sentence that each say one thing: _CLAUSE, and cut before the next act ("and
    texted", ", DIAZ called"), but never in a list that ends in "or"."""
    cuts = [m.span() for rx in (_CLAUSE, _NEXT_THING) for m in rx.finditer(text)]
    for m in _NEXT_ACT.finditer(text):
        listed = m.group(0).startswith(",") and re.match(
            r"(?:(?!\sand\s)[^;])*?\s(?:or|nor)\s", text[m.end() : m.end() + _REACH]
        )
        if not listed and not re.search(
            r"\bbetween\s+[^,;]*$", text[max(0, m.start() - _REACH) : m.start()]
        ):
            cuts.append(m.span())
    out, at = [], 0
    for a, b in sorted(cuts):
        if a >= at:
            out.append(text[at:a])
            at = b
    return [*out, text[at:]]


@lru_cache(maxsize=512)
def _stems(text: str) -> frozenset[str]:
    """The words that say what happened: no names, numbers or small words."""
    names = {n for _, n in _names(text)} | {m.group(0).casefold() for m in _APP.finditer(text)}
    return frozenset(
        _stem(w)
        for w in _content(text) - names
        if not re.search(r"\d", w) and w not in _SMALL_NUMBERS
    )


@lru_cache(maxsize=512)
def _names(text: str) -> list[tuple[int, str]]:
    """The people, phones and accounts the text names, with their places: a word with a capital
    that is no plain word, "Item 2", and the last digits of a telephone number."""
    labels = list(written.LABEL.finditer(text))
    out = [(m.start(), " ".join(m.group(0).casefold().split())) for m in labels]
    out += [(m.start(), m.group(0)[-4:]) for m in _TELEPHONE.finditer(text)]
    for m in _NAME.finditer(text):
        w = re.sub(r"['\u2019]s$", "", m.group(0)).casefold()
        if not (
            any(x.start() <= m.start() < x.end() for x in labels)
            or _APP.fullmatch(w)
            or safe_type._is_plain(w)
            or w in _SMALL | safe_type._CALENDAR
        ):
            out.append((m.start(), w))
    return sorted(out)


@lru_cache(maxsize=512)
def _denials(text: str) -> list[_Denial]:
    """Every denial of the text. "only" and "instead" are none, nor is what someone denied, but
    "the last messages" says that no later ones were sent."""
    out = []
    before = ""  # the parts already read
    parts = _parts(text)
    for i, whole in enumerate(parts):
        for at in _DENIAL.finditer(whole):
            # a few lines around it are enough, and a page without a stop is read as fast
            left = max(0, at.start() - _REACH)
            part = whole[left : at.end() + _REACH]
            m = _DENIAL.match(part, at.start() - left)
            if m is None:
                continue
            word = " ".join(m.group(0).casefold().split())
            if word in _WEAK - {"last"} or word.startswith("den"):
                continue
            plain = _NOT.fullmatch(m.group(0)) is not None
            behind, ahead = part[: m.start()], _MISSED_CALL.sub("miss", part[m.end() :])
            ahead = re.sub(r"^\s+of(?:\s+(?:which|whom|them|these|those))?\b", "", ahead)
            if not re.match(r"\s*(?:until|before|unless)\b", ahead):  # "not until 9:05 did he"
                ahead = _TOLD.split(ahead, maxsplit=1)[0]
            does = bool(_DOES.search(behind) or _DOES.search(word))
            told = does or not plain or word.startswith(("fail", "unable"))
            act = _stems(_WITH_WHOM.split(ahead, maxsplit=1)[0])
            reach = _stems(_PAST.sub(" ", ahead) if told else ahead)
            things = done = frozenset[str]()
            first = [w for w in map(_stems, _WORD.findall(ahead)) if w]
            chunk = _TOLD.split(behind)[-1]
            verb = min(first[0]) if first and plain and word not in _OF_THINGS else ""
            if word == "missed" or word.startswith("un") and word != "unable":
                verb = "answer" if word == "missed" else _stem(word[2:])
                act = reach = frozenset({verb})
                things = _stems(_PAST.sub(" ", f"{behind} {ahead}"))
            elif not plain:  # "messages were absent", "the last message"
                act = _stems(word) if word.startswith("stop") else act
                reach = _stems(word) | _stems(_PAST.sub(" ", part))
                if re.match(r"0|zero", word):
                    reach |= {"answer", "connect"}
            elif word in _OF_THINGS:  # "recorded no calls", "47 calls, none of which lasted"
                beside = _WITH_WHOM.split(behind)[-1]
                reach |= _stems(beside)
                done = _stems(" ".join(_PAST.findall(beside)))  # "called no one"
                act |= done
                if (
                    i
                    and word in ("none", "neither")
                    and not re.match(r"\s+of\s+the\b", part[m.end() :])
                ):
                    reach |= _stems(parts[i - 1][-_REACH:])
                    done |= first[0] if first else frozenset()
            elif _BE.search(behind):  # "the call was not answered"
                things = _stems(_PAST.sub(" ", behind)) or _stems(_PAST.sub(" ", before))
            got = None
            if bool(reach & _IN) != bool(reach & _OUT):
                got = bool(reach & _IN)
            elif verb and does and not reach & _IN:
                got = False
            who = _names(chunk) or _names(behind) or _names(before)
            whom = _names(ahead)
            # "ZELMAN sent SABRINK a message and got no reply": SABRINK did not reply to ZELMAN
            if (
                done | {verb} <= _GETS | _ANSWERS | {""}
                and (kind := act & _ANSWERS)
                and act <= _GETS | _ANSWERS
                and act & _GETS
            ):
                sent = list(_SENDER.finditer(f"{before} {behind}"))
                sender = (
                    {n for _, n in _names(" ".join(filter(None, sent[-1].groups())))}
                    if sent
                    else set()
                )
                if sender:
                    verb, act, done, got = min(kind), kind, frozenset(), None
                    reach = _stems(f"{before} {behind}") - _GETS | kind
                    said_of = _names(f"{before} {behind} {ahead}")
                    who = [x for x in said_of if x[1] not in sender]
                    whom = [x for x in said_of if x[1] in sender]
            elif word in ("not", "neither", "nor") and (
                named := re.match(rf"\s+(?:the\s+)?({_NAME.pattern})", ahead)
            ):
                who = _names(named.group(1)) or who  # "REYES and not PETROV texted DIAZ"
            if verb in _ANSWERS:  # "called DIAZ, but he did not answer": the call
                reach |= _stems(f"{before} {behind}") & _ASKED
            but = _EXCEPT.search(part[m.end() :]) or (
                _EXCEPT.match(parts[i + 1]) if i + 1 < len(parts) else None
            )
            out.append(
                _Denial(
                    _said(m),
                    plain,
                    act,
                    verb,
                    done,
                    reach,
                    things,
                    got,
                    frozenset(n for _, n in who),
                    frozenset(n for _, n in whom),
                    frozenset(n.key for n in _numbers(part) if n.key[0] in ("clock", "day")),
                    _said(but) if but else "",
                )
            )
        before = f"{before} {whole}"[-_REACH:]
    return out


def _same(mine: _Denial, given: _Denial) -> bool:
    """The paragraph's denial says what the claim's does: every word of the act, and no other
    people or time."""
    if mine.got is not None and given.got is not None and mine.got != given.got:
        return False  # "received no texts" is not "sent no texts"
    wide = given.reach | (given.act if mine.verb == given.verb else frozenset())
    if mine.verb in given.things - wide:
        return False  # "his text was not read" is not "did not text"
    says = mine.act | mine.reach | mine.things
    if not mine.act - _LIGHT and (
        given.act - _LIGHT
        and not mine.act & given.act
        or mine.verb not in given.reach | {given.verb}
    ):
        return False  # "does not show that": what it does not show is not read
    acts = given.done or (set() if mine.act & given.act - _LIGHT else {given.verb})
    if any(not {w, *_WIDER.get(w, ())} & says for w in acts - _LIGHT - {""}):
        return False  # nor is "deleted no messages" "no messages"
    for w in mine.act - wide - given.things:
        if _WIDER.get(w, set()) & wide:
            continue
        if w not in _LIGHT:
            return False
    for a, b in ((mine.who, given.who), (mine.whom, given.whom)):
        if a and b and not a & b:
            return False
    for kind in ("clock", "day"):
        a, b = ({k for k in x.when if k[0] == kind} for x in (mine, given))
        if a and b and not a & b:
            return False
    return True


def _denied(claim: str, source: str, share: float, own: Set[str] = frozenset()) -> str | None:
    """The words that deny what the claim says, in the statement of `source` the claim repeats.
    `own` holds the words of the sentence the claim came from, when `source` is another one: the
    claim must then share two more words with it."""
    said = _content(claim)
    at = 0
    parts = []
    for c in _CLAUSE.finditer(source):
        parts.append(source[at : c.start()])
        at = c.end()
    parts.append(source[at:])
    held = Counter(w for p in parts for w in _content(p))
    for part in parts:
        mine = _content(part)
        elsewhere = {w for w in said if held[w] > (w in mine)}
        # "has advised that a firearm has not been recovered": also read from the last "that"
        for piece in {part, re.split(r"\sthat\s", part)[-1]}:
            m = _DENIES.search(piece)
            if m is None or (" " in m.group(0) and m.group(0).casefold() in claim.casefold()):
                continue
            words = _content(piece)
            both = said & words
            only = both - elsewhere - own
            if own:  # names of records and dates recur from sentence to sentence
                only = {w for w in only if w.isalpha()} - safe_type._RECORDS - safe_type._CALENDAR
            if len(only) < (2 if own else 1) or len(both) < min(2, len(words)):
                continue
            if len(both) >= share * (len(words) if own else min(len(words), len(said))):
                after = piece[m.start() :].split()
                return " ".join(after[: 2 if after[1:2] == ["of"] else len(m.group(0).split())])
    return None


def _framed(claim: str, source: str) -> list[Limit]:
    """Whose belief or statement it is, when the claim's words come after "I believe",
    "appeared to" or "according to"."""
    said = _content(claim)
    out = []
    for lead, kept in (
        (_BELIEF, _BELIEF_KEPT),
        (_HEDGE, _HEDGE_KEPT),
        (_ATTRIBUTED, _ATTRIBUTED_KEPT),
    ):
        m = lead.search(source)
        if m is None or kept.search(claim):
            continue
        if lead is _ATTRIBUTED and safe_type.is_paper(m.group(0)):
            continue  # "according to the extraction report" is where, not whose word
        rest, before = _content(source[m.end() :]), _content(source[: m.start()])
        after = len(said & rest)
        if lead is _HEDGE:  # it hedges the few words right after it ("appears to be the caller")
            near = _content(" ".join(source[m.end() :].split()[:6]))
            lost = bool(near) and 2 * len(said & near) >= len(near)
        else:
            lost = False
        if (
            lost
            or (not before and after)
            or (after > len((said & before) - rest) and 2 * after >= len(said))
        ):
            out.append(Limit("lost", _said(m)))
    return out


_RATE_AFTER = re.compile(
    r"(?<!\bin)(?<!\bwithin)(?<!\bover)(?<!\bduring)\s+(?:a|an|per|each|every)\s+"
    r"(?:day|night|week|month|hour|minute|morning|evening|afternoon|year)\b"
    r"(?!\s+(?:later|earlier|before|after|prior|or\s+so))"
    r"|\s(?:daily|nightly|weekly|monthly|hourly|each|apiece|on\s+average)\b",
    re.I,
)
_RATE_BEFORE = re.compile(r"\b(?:average[ds]?|averaging|typically|usually)\b[^,;.\d]{0,25}$", re.I)
_ON_AVERAGE = re.compile(r"\bon\s+average\b(?=(?:(?!(?-i:\band\s+[a-z]))[^;.])*$)", re.I)
_RATE_KEPT = re.compile(
    r"\b(?:averag\w+|typically|usually|per|each|every|daily|nightly|weekly|monthly|hourly|apiece"
    r"|an?\s+(?:day|night|week|month|hour|minute|morning|evening|afternoon|year))\b",
    re.I,
)
_LEFT_OUT = re.compile(
    r"\b(?:exclud(?:ing|es|ed)|not\s+(?:including|counting)|exclusive\s+of|leaving\s+out|omitting"
    r"|other\s+than|except(?:ing)?|apart\s+from|aside\s+from|besides)\b(?:\s+[\w'\u2019-]+){0,3}",
    re.I,
)
_LEFT_OUT_KEPT = re.compile(
    r"\b(?:exclu\w+|includ\w+|count(?:ing|ed)|without|leaving|omit\w+|other\s+than|except\w*|apart"
    r"|aside|besides)\b",
    re.I,
)


_LEFT_OUT_FIRST = re.compile(rf"\W*{_LEFT_OUT.pattern}(?=[^.;]{{0,60}},)", re.I)
_RATED = re.compile(r"\b(?:messages?|texts?|calls?|times|e-?mails?|photos?|contacts?)\s+$", re.I)
_A_UNIT = re.compile(r"an?\s+(?:day|night|week|month|hour|minute)\b", re.I)


def _rates(claim: str, source: str) -> list[Limit]:
    """What stands at a count and changes what it counts: "45 messages a day", "an average of 45",
    "14 each", "14 calls, excluding missed calls"."""
    mine = {n.key for n in _numbers(claim) if n.key[0] == "n"}
    theirs = _numbers(source)
    for i, x in enumerate(theirs):
        if x.key not in mine:
            continue
        rest = [n for n in theirs[i + 1 :] if not _A_UNIT.match(source, n.at)]  # "45 a day"
        until = rest[0].at if rest else len(source)
        after = re.split(r"[;:]|\.\s", source[x.end : until])[0]
        if not _RATE_KEPT.search(claim):
            rate = (
                _RATE_BEFORE.search(source[max(0, x.at - 60) : x.at])
                or _RATE_AFTER.search(after.split(",")[0])
                or _ON_AVERAGE.search(source[max(0, x.at - 300) : x.at])
            )
            if rate:
                return [Limit("lost", _said(rate))]
        m = _LEFT_OUT.search(after) or _LEFT_OUT_FIRST.match(source)
        if m and not _LEFT_OUT_KEPT.search(claim):
            return [Limit("lost", _said(m))]
    return []


_A_NAME = r"(?:Item\s+\d+|[A-Z][\w'\u2019-]*[A-Za-z\d](?:\s+[A-Z][\w'\u2019-]*[A-Za-z\d])?)"
_ONE_OR_OTHER = re.compile(rf"\b(?P<a>{_A_NAME}),?\s+or\s+(?P<b>{_A_NAME})\b")


def _one_of_two(claim: str, source: str) -> list[Limit]:
    """ "REYES or LUNA called DIAZ" told as "REYES called DIAZ". "Did not call REYES or LUNA"
    says it of both, and days have their own check."""
    for m in _ONE_OR_OTHER.finditer(source):
        a, b = re.sub(r"^(?:Either|Whether|If|That|When|On|In|At|And|But)\s+", "", m["a"]), m["b"]
        before = source[: m.start()].rstrip(' "\u201c')
        if before.endswith("(") or _DATES.search(m.group(0)) or _NOT.search(before):
            continue  # ("ORLOV" or "SUBJECT-1") gives one person two names
        if (a in claim) != (b in claim) and not re.search(r"\bor\b", claim):
            return [Limit("lost", _said(m))]
    return []


_JOINS_A_RANGE = re.compile(r"\s*(?:or|to|through|until|-|\u2013|\u2014)\s*", re.I)
_BETWEEN = re.compile(r"\bbetween\s+(?:about\s+|approximately\s+)?$", re.I)


def _one_end(claim: str, source: str, paragraph: str) -> list[Limit]:
    """A range of which the claim gives one end alone: "two or three times" told as "3 times",
    "between 9:05 and 9:20 p.m." told as "at 9:05 p.m.". Not when the paragraph gives that end
    once more by itself."""
    all_told = Counter(n.key for n in _numbers(paragraph))
    theirs, mine = _numbers(source), {n.key for n in _numbers(claim)}
    for x, y in zip(theirs, theirs[1:], strict=False):
        gap = source[x.end : y.at]
        if not _JOINS_A_RANGE.fullmatch(gap) and not (
            re.fullmatch(r"\s*and\s*", gap, re.I)
            and _BETWEEN.search(source[max(0, x.at - 60) : x.at])
        ):
            continue
        low = x.key
        if x.key[0] == "n" and y.key[0] == "s":  # "10 to 15 minutes"
            unit = _THEN_UNIT.search(source[y.at : y.end])
            low = ("s", _in_seconds(float(x.key[1]), unit.group(1))) if unit else x.key  # type: ignore[arg-type]
        elif x.key[0] != y.key[0]:
            continue
        told = {low, x.key, y.key} & mine
        if ({low, x.key} & mine != set()) != (y.key in mine) and all(all_told[k] < 2 for k in told):
            return [Limit("lost", " ".join(source[x.at : y.end].split()))]
    return []


_NEXT_CLAUSE = re.compile(r";|,\s+(?:and|but|while|whereas)\s", re.I)


def _hours_of_a_set(claim: str, source: str) -> list[Limit]:
    """The clock times that a count or an absence is limited to: "no messages after 9:05 p.m."
    told as no messages that day."""
    mine = {n.key for n in _numbers(claim) if n.key[0] == "clock"}
    said = _content(claim)
    parts = _NEXT_CLAUSE.split(source)
    source = max(parts, key=lambda part: len(_content(part) & said))  # the count's own clause
    for m in _RANGE.finditer(source):
        clocks = {n.key for n in _numbers(source[m.start() : m.end()]) if n.key[0] == "clock"}
        if clocks and not clocks <= mine:
            return [Limit("lost", _said(m))]
    return []


_ONE_WAY = re.compile(r"\b(?:from|to|by|made|placed|sent|received|called)\b", re.I)


_KIND = rf"(?:{_WHICH_KIND.pattern}|\banswered\b)"
_NOT_AND = r"(?!(?:and|or|but|plus|while)\b)"
_OF_THIS_KIND = re.compile(
    rf"\s+(?:{_NOT_AND}[a-z-]+\s+){{0,2}}?({_KIND})"
    rf"|\s+(?:{_NOT_AND}[a-z-]+\s+){{1,3}}?(?:that\s+)?(?:were|went|was)\s+({_KIND})",
    re.I,
)


def _kind_of_a_count(claim: str, source: str) -> list[Limit]:
    """ "45 unanswered calls" told as "45 calls". Who called whom says "outgoing" too."""
    if _WHICH_KIND.search(claim):
        return []
    mine = {n.key for n in _numbers(claim) if n.key[0] == "n"}
    for n in _numbers(source):
        if n.key not in mine:
            continue
        m = _OF_THIS_KIND.match(source, n.end)
        kind = m and (m.group(1) or m.group(2)).casefold()
        if kind and not (kind in ("outgoing", "incoming") and _ONE_WAY.search(claim)):
            return [Limit("lost", kind)]
    return []


def _only(claim: str, source: str) -> list[Limit]:
    if _ONLY_KEPT.search(claim):
        return []
    said = _content(claim)
    for m in _ONLY.finditer(source):
        rest = source[m.end() :]
        near = [w for w in _WORD.findall(rest) if _content(w)][:4]
        if near and 2 * len(_content(" ".join(near)) & said) > len(near):
            return [Limit("lost", " ".join([_said(m), *rest.split()[:3]]).strip(" ,.;"))]
    return []


def _moments(s: str) -> set[str]:
    """Every date and time in the text, folded: "mar 3", "9:14", "3/19/26"."""
    said = (" ".join(m.group(0).casefold().replace(".", "").split()) for m in _MOMENT.finditer(s))
    return {re.sub(r"^([a-z]{3})[a-z]*", r"\1", x) for x in said}


def _times(s: str) -> list[re.Match[str]]:
    """The days, months and the like that the records of a sentence are limited to; not a month
    that is a name or a verb, nor the day the phone was seized or read."""
    out = []
    for m in _A_TIME.finditer(s):
        # near words only: the whole text before each date takes too long in a long one
        before, after = s[max(0, m.start() - 200) : m.start()], s[m.end() : m.end() + 200]
        if _BARE_MONTH.fullmatch(m.group(0)):
            if not m.group(0)[0].isupper() or not _BEFORE_A_MONTH.search(before):
                continue
            if (
                _BEFORE_A_NAME.search(before)
                and re.match(r"\s+[A-Z]", after)
                and not _BETWEEN_MONTHS.search(before)
                and not _TO_A_MONTH.match(after)
            ):
                continue
        taken = _TAKEN_BEFORE.search(before)
        if taken and not safe_type._names_a_record(safe_type._words(taken.group(1))):
            continue
        if not _TAKEN_AFTER.search(after):
            out.append(m)
    return out


_ADay = tuple[str, str, str]  # month or weekday, day, year; "" where the text gives none


def _each_day(run: str) -> list[_ADay]:
    """The days in "March 5, 6 and 7", or the months or weekdays where it gives no day."""
    out: list[_ADay] = []
    month = ""
    for m in _ONE_DAY.finditer(run):
        g = {k: (v or "").casefold() for k, v in m.groupdict().items()}
        if g["m"]:
            month = _MONTHS[int(g["m"]) - 1] if 0 < int(g["m"]) < 13 else g["m"]
            out.append((month, g["d"].lstrip("0"), g["y"][-2:]))
            continue
        month = (g["month"] or g["later"])[:3] or month
        day = (g["day"] or g["first"] or g["bare"]).lstrip("0")
        out.append((g["week"][:3] or month, day, g["year"][-2:]))
    dated = [x for x in out if x[1]]
    return dated or out


def _is_day(a: _ADay, b: _ADay) -> bool:
    return a[:2] == b[:2] and (a[2] == b[2] or not a[2] or not b[2])


def _scope(claim: str, source: str, of_a_set: bool) -> list[Limit]:
    """The period, app and phone a count, an absence or an "all of them" is limited to; a single
    day or month only for a count or an absence (`of_a_set`)."""
    out = []
    ranges = [m for m in _RANGE.finditer(source) if _moments(m.group(0))]
    if ranges and not _moments(source) & _moments(claim):
        out.append(Limit("lost", _said(ranges[0])))
    elif (
        not _TIMED.search(claim)
        and safe_type._names_a_record(safe_type._words(claim))
        and (when := safe_type._outside_event(source))
    ):
        out.append(Limit("lost", when))
    elif (
        of_a_set
        and not _times(claim)
        and not (_SAYS_WHICH_DAY.search(claim) and _SAYS_WHICH_DAY.search(source))
    ):
        out += [Limit("lost", _said(m)) for m in _times(source)[:1]]
    if of_a_set and not out:
        mine = [d for m in _DATES.finditer(claim) for d in _each_day(m.group(0))]
        for m in _DAYS_APART.finditer(source):
            days = _each_day(m.group(0))
            kept = [any(_is_day(d, x) for x in mine) for d in days]
            if any(kept) and not all(kept):
                out.append(Limit("lost", _said(m)))
                break
    if (app := _APP.search(source)) and not _APP.search(claim):
        if not _CALLS.search(claim) or (app := _APP_CALLS.search(source)):
            out.append(Limit("lost", _said(app)))
    held = _HELD_ON.search(source)
    if held and not _content(held.group(1)) & _content(claim):
        out.append(Limit("lost", _said(held)))
    return out


def _absence(claim: str, source: str, paragraph: str) -> list[Limit]:
    """For an absence: which kind of record was missing ("no outgoing calls, SMS messages ..."),
    and what the data covers, said in the same sentence or beside it."""
    out = []
    for part in _CLAUSE.split(source):
        deny = _NOT.search(part)
        if deny is None or _WHICH_KIND.search(claim):
            continue
        for m in _WHICH_KIND.finditer(part, deny.start()):
            missing = {w.casefold() for w in safe_type._words(part[m.end() :])} & safe_type._RECORDS
            if missing & _content(claim):
                out.append(Limit("lost", _said(m)))
                break
    for m in _COVERS.finditer(paragraph):
        said = _said(m)
        if _moments(said) - _moments(claim):
            last = [d.end() for d in _MOMENT.finditer(said)][-1]
            out.append(Limit("lost", said[:last]))
            break
    return out


@dataclass(frozen=True)
class _Fact:
    """A day, a clock time, a length, a count or a telephone number that a text gives."""

    # "day", "weekday", "clock", "s" (a length), "gap" ("two hours later"), "n" (a count), "tel"
    kind: str
    value: tuple[object, ...]
    # a day's year, a time's half of the day, _HARDLY for a "one" that may be no count, or ""
    more: str
    words: str
    at: int


_ONE_RECORD = (
    r"(?:calls?|messages?|texts?|imessages?|voicemails?|e-?mails?|photos?|photographs?|pictures?"
    r"|images?|videos?|replies|reply|times?|occasions?|contacts?|attempts?|files?|entry|record)"
)
# "one" and "once" as a count: "one text", "called DIAZ once at 9:05", never "one of the texts",
# "one another" or "once he left"
_ONE = re.compile(
    rf"\b(?:one|1|(?:a|the|one)\s+single)\s+(?:(?!of\b|or\b|and\b)[\w-]+\s+){{0,2}}?{_ONE_RECORD}\b"
    r"|\bonce\b(?=\s*(?:$|[.,;)]|(?:on|at|by|in|during|from|with|between|and|before|after|to|via"
    r"|over|that)\b))",
    re.I,
)
_HARDLY = "?"
# a record told of with no count: "a text", "the last call"
_A_RECORD = re.compile(
    rf"\b(?:an?|another|the\s+(?:only|sole|first|last))\s+(?:[\w-]+\s+){{0,3}}?{_ONE_RECORD}\b",
    re.I,
)
# "lasted 0:45", "for 62:10": a length, not a time of day
_BARE_CLOCK = re.compile(r"\d{1,2}:\d{2}(?::\d{2})?")
_FOR = re.compile(
    r"\b(?:for|last(?:ed|s|ing)|ran|duration(?:\s+of)?|length(?:\s+of)?|total(?:ed|ing)?)\s+"
    r"(?:(?:only|about|just|approximately|exactly|a\s+total\s+of)\s+)?$",
    re.I,
)
_GAP = re.compile(r"\s+(?:before|after|later|earlier|prior|apart|following)\b", re.I)
_WEEKDAY = re.compile(r"\b(?:Mon|Tues|Wednes|Thurs|Fri|Satur|Sun)day\b")


def _length(clock: str) -> float:
    """The seconds of "0:45" or "1:02:10"."""
    total = 0
    for part in clock.split(":"):
        total = total * 60 + int(part)
    return float(total)


@lru_cache(maxsize=512)
def _facts(text: str) -> tuple[_Fact, ...]:
    """Every fact the text gives, in its order. A year on its own is left out, and a "one" that
    counts no record, or "a text", is told apart (_HARDLY): it only shows that one was written."""
    halves = {
        (int(at.split(":")[0]) % 12, int((at.split(":") + ["0"])[1])): half
        for at, half, _ in written._halves(text)
        if half in ("a", "p")
    }
    ones = {m.start() for m in _ONE.finditer(text)}
    out = [
        _Fact("n", (1.0,), "", m.group(0), m.start())
        for m in _ONE.finditer(text)
        if "single" in m.group(0).casefold().split()[:2]
    ]
    out += [_Fact("n", (1.0,), _HARDLY, m.group(0), m.start()) for m in _A_RECORD.finditer(text)]
    for x in _numbers(text):
        kind, *value = x.key
        if kind == "n" and re.fullmatch(r"(?:19|20)\d\d", x.words):
            continue
        said = text[x.at : x.end].strip()
        if kind == "clock" and _BARE_CLOCK.fullmatch(said) and tuple(value) not in halves:
            if halves or int(said.split(":")[0]) > 24 or _FOR.search(text[: x.at][-40:]):
                kind, value = "s", [_length(said)]
        if kind == "s" and _GAP.match(text, x.end):
            kind = "gap"
        elif _A_UNIT.match(text, x.at) and _RATED.search(text[max(0, x.at - 60) : x.at]):
            continue  # "45 messages a day" (_rates)
        more = x.year or x.half or (halves.get(tuple(value), "") if kind == "clock" else "")  # type: ignore[call-overload]
        if kind == "n" and value[0] == 1 and x.at not in ones:
            more = _HARDLY
        out.append(_Fact(str(kind), tuple(value), more, " ".join(text[x.at : x.end].split()), x.at))
    for m in written._TEL.finditer(text):
        digits = re.sub(r"\D", "", m.group(0))
        out.append(_Fact("tel", (digits,), "", " ".join(m.group(0).split()), m.start()))
    for m in _WEEKDAY.finditer(text):
        out.append(_Fact("weekday", (m.group(0),), "", m.group(0), m.start()))
    for mon, _, d, y in written._days(text):  # the 7 of "May 5 and 7"
        day = _Fact("day", (_MONTHS.index(mon[:3].casefold()) + 1, d), y or "", f"{mon} {d}", 0)
        if not _gives(out, day):
            out.append(day)
    return tuple(sorted(out, key=lambda f: f.at))


def _is_same(a: _Fact, b: _Fact) -> bool:
    if {a.kind, b.kind} == {"n", "tel"}:  # "the number ending in 4471"
        n, tel = (a, b) if a.kind == "n" else (b, a)
        return n.value[0] == int(str(tel.value[0])[-4:])
    if a.kind != b.kind or a.more and b.more and a.more != b.more:
        return False
    if a.kind == "tel":
        x, y = str(a.value[0]), str(b.value[0])
        return x.endswith(y) or y.endswith(x)
    if a.kind == "day" and a.value[0] == b.value[0] and 0 in (a.value[1], b.value[1]):
        return True  # "in May 2026"
    return a.value == b.value


def _gives(facts: Iterable[_Fact], fact: _Fact) -> bool:
    return any(_is_same(f, fact) for f in facts)


def _in_its_place(fact: _Fact, mine: Sequence[_Fact], there: Sequence[_Fact]) -> bool:
    """The words give another fact of the kind where the claim has this one."""
    return not _gives(there, fact) and any(
        f.kind == fact.kind and f.more != _HARDLY and not _gives(mine, f) for f in there
    )


def _of_another(fact: _Fact, mine: Sequence[_Fact], there: Sequence[_Fact]) -> bool:
    """In a list of records ("at 9:05 for 45 seconds and at 9:10 for 62 seconds"), the fact stands
    with another day, time or number than the one the claim gives."""
    for kind in {"day", "weekday", "clock", "tel"} - {fact.kind}:
        named = [f for f in mine if f.kind == kind]
        row = [f for f in there if f.kind in (kind, fact.kind)]
        turns = all(a.kind != b.kind for a, b in zip(row, row[1:], strict=False))
        if len(named) != 1 or len(row) < 4 or len(row) % 2 or not turns:
            continue
        if sum(f.kind == fact.kind for f in mine) != 1:
            continue
        mates = [row[i ^ 1] for i, f in enumerate(row) if _is_same(f, fact)]
        if mates and _gives(there, named[0]) and not _gives(mates, named[0]):
            return True
    return False


_CELLS = re.compile(r"[ \t]{2,}|\t|\s*\|\s*")
_DATE_AND_TIME = re.compile(
    rf"(?:\d{{1,4}}[/-]\d{{1,2}}[/-]\d{{1,4}}|{_MONTH}\s+\d{{1,2}}(?:,\s+\d{{4}})?)\s+\d{{1,2}}:\d{{2}}(?!\d)",
    re.I,
)
_LENGTHS_BELOW = re.compile(r"\b(?:dur(?:ation)?|length|secs?|seconds|mins?|minutes)\b", re.I)


def _row_shape(line: str) -> tuple[object, ...] | None:
    """What a line of a table is known by: the place and the kind of its first two cells that
    are a date, a time or a length whole, or a date with its time right after it. Words of a
    justified page stand as wide apart, but no two of its lines have one shape."""
    found = []
    for i, cell in enumerate(_CELLS.split(line.strip())):
        whole = [x for x in _numbers(cell) if x.key[0] in ("day", "clock", "s")]
        if len(whole) == 1 and cell[: whole[0].at].strip() + cell[whole[0].end :].strip() == "":
            found.append((i, whole[0].key[0]))
    if len(found) >= 2:
        return tuple(found[:2])
    return ("date and time",) if _DATE_AND_TIME.search(line) else None


@lru_cache(maxsize=64)
def _rows(paragraph: str) -> tuple[list[Sequence[_Fact]], list[str], list[int]]:
    """The facts of each row of the paragraph's table, the row's own words, and the lines that are
    rows. A line between two rows goes on with the one above it. "0:45" with no a.m. or p.m. can
    be a time or a length, so it is read as both, and so is "45" under "Duration"."""
    lines = paragraph.splitlines()
    shapes = [_row_shape(x) if re.search(r"\d", x) else None for x in lines]
    known = {s for s in shapes if s is not None and shapes.count(s) >= 2}
    its = [i for i, s in enumerate(shapes) if s in known]
    if not its:
        return [], [], []
    lengths = _LENGTHS_BELOW.search(" ".join(lines[max(0, its[0] - 2) : its[0]])) is not None
    facts: list[Sequence[_Fact]] = []
    words = []
    for i, following in zip(its, [*its[1:], min(its[-1] + 2, len(lines))], strict=True):
        row = " ".join(_CELLS.sub("  ", x) for x in lines[i:following])
        held = [*_facts(row)]
        for m in re.finditer(
            rf"(?<![\w:.]){_BARE_CLOCK.pattern}(?![\d:]|\s*[ap]\.?\s?m\b)", row, re.I
        ):
            whole = _length(m.group(0))
            held += [_Fact("s", (x,), "", m.group(0), m.start()) for x in (whole, whole * 60)]
            hour, minute = (int(x) for x in m.group(0).split(":")[:2])
            held.append(_Fact("clock", (hour % 12, minute), "", m.group(0), m.start()))
        for m in re.finditer(r"(?<=\s)\d{1,5}(?!\S)", row) if lengths else ():
            n = float(m.group(0))
            held += [_Fact("s", (x,), "", m.group(0), m.start()) for x in (n, n * 60)]
        facts.append(held)
        words.append(row)
    return facts, words, its


def _across_rows(claim: str, mine: list[_Fact], paragraph: str) -> tuple[list[_Fact], list[str]]:
    """The claim's facts that a table writes, and the words of those (and of the names) that stand
    in no row with the claim's others: a row is one record. A sentence beside the table that gives
    them together is read as one more row."""
    rows, words, its = _rows(paragraph)
    if len(rows) < 2:
        return [], []
    rows, words = [*rows], [*words]
    held = [
        f
        for f in mine
        if f.kind in ("day", "clock", "s", "tel") and any(_gives(r, f) for r in rows)
    ]
    if not held:
        return [], []
    named = [{n for _, n in _names(w)} for w in words]
    listed = set().union(*named)
    beside = "\n".join(x for i, x in enumerate(paragraph.splitlines()) if i not in its)
    for s, e in _statements(beside):
        rows.append(_facts(_bare(beside[s:e])))
        named.append({n for _, n in _names(beside[s:e])})
    kinds = {f.kind for f in held}
    fits = [
        i
        for i, r in enumerate(rows)
        if all(any(_gives(r, f) for f in held if f.kind == k) for k in kinds)
    ]
    out = [f.words for f in held if not any(_gives(rows[i], f) for i in fits)]
    if len(fits) == 0:
        return held, out
    for n in dict.fromkeys(n for _, n in _names(claim) if not n.isdigit()):
        if n in listed and not any(n in named[i] for i in fits):
            at = re.search(rf"(?i)(?<!\w){re.escape(n)}(?!\w)", claim)
            out.append(at[0] if at else n)
    return held, out


def _marked(text: str) -> list[tuple[int, int]]:
    """Where double quotation marks open and close, both marks in. One that follows a letter or a
    digit opens nothing: it is inches, or its other mark is missing."""
    out, start = [], None
    for m in re.finditer(r"[\"“”]", text):
        i, mark = m.start(), m.group(0)
        if start is not None:
            if mark == ("”" if text[start] == "“" else '"'):
                out.append((start, i + 1))
                start = None
        elif mark != "”" and not text[max(0, i - 1) : i].isalnum():
            start = i
    return out


@lru_cache(maxsize=64)
def _spoken(text: str) -> tuple[str, str]:
    """The words the text quotes, and the text without them, same marks for both. A label in
    capitals ("TARGET PHONE") is no message; "5:30" is."""
    text = extract._quote_marks(text)
    spans = _marked(text)
    blank = _blanked(text, spans)
    spans += [m.span() for m in extract._SINGLE_QUOTE.finditer(blank)]
    inside = []
    out = text
    for s, e in spans:
        said = text[s + 1 : e - 1]
        if guard._labels_only(said) and re.search(r"[A-Z]{2}", said):
            continue
        inside.append(said)
        out = _blanked(out, [(s, e)])
    return " . ".join(inside), out


def _blanked(text: str, spans: list[tuple[int, int]]) -> str:
    for s, e in spans:
        text = text[:s] + " " * (e - s) + text[e:]
    return text


def _only_quoted(text: str, paragraph: str) -> list[Limit]:
    """Each fact the claim gives as its own and the paragraph only in quoted words: "On May 9,
    2026, ROSS wrote VANN" of a message that says "I will be there May 9, 2026"."""
    inside, outside = _spoken(paragraph)
    if not inside:
        return []
    said, own = _facts(inside), _facts(outside)
    return [
        Limit("quoted", f.words)
        for f in _facts(" ".join(_spoken(text)[1].split()))
        if f.value != (1.0,) and _gives(said, f) and not _gives(own, f)
    ]


def _elsewhere(text: str, paragraph: str, from_: list[str], span: str) -> list[Limit]:
    """Each fact of the claim that the paragraph seems to give of another record: a call of 62
    minutes claimed as 45, because a later call lasted 45. A fact that the claim's own sentence
    does not give is marked when

    - the words the claim came from give another of its kind, which the claim leaves out (also
      when the paragraph has only the bare number: "31 photographs" claimed as "31 seconds");
    - it is a length, a time written only after that sentence, or a day that is not the last one
      written before it ("On May 5 REYES called DIAZ. At 9:10 p.m. he texted." dates both);
    - every sentence that gives it names someone the claim does not, or another day or time.

    In a table the row is the record (`_across_rows`).

    A time, a count or a number the claim took from another sentence with none of these signs is
    not marked: careful claims often do that ("the 9:05 p.m. call lasted two minutes")."""
    claim = _bare(text)
    mine = [f for f in _facts(claim) if f.more != _HARDLY]
    parts = [paragraph[s:e] for s, e in _statements(paragraph)]
    given = [_facts(_bare(p)) for p in parts]
    its = [i for i, p in enumerate(parts) if p in from_]
    if not mine or not its:
        return []
    in_rows, apart = _across_rows(claim, mine, paragraph)
    out = [Limit("elsewhere", w) for w in apart]
    mine_left = [f for f in mine if f not in in_rows]
    own = _facts(_bare(" ".join(from_)))
    said = _content(claim)
    nearest = given[max(its, key=lambda i: len(said & _content(parts[i])))]
    people = {n for _, n in _names(claim) if not n.isdigit()}
    for fact in mine_left:
        holds = [i for i, g in enumerate(given) if _gives(g, fact)]
        if not holds and fact.kind not in ("s", "n"):
            continue  # names_not_in marks it
        there = (_facts(_bare(span)), nearest, own)
        if any(_in_its_place(fact, mine, t) for t in there) or _of_another(fact, mine, own):
            out.append(Limit("elsewhere", fact.words))
        elif not _gives(own, fact):
            if fact.kind in ("day", "weekday"):
                before = [i for i in range(its[0]) if any(f.kind == fact.kind for f in given[i])]
                strange = not before or before[-1] not in holds
            else:
                strange = (
                    fact.kind == "s"
                    or fact.kind == "clock"
                    and min(holds) > max(its)
                    or bool(holds)
                    and all(_other_record(fact, mine, given[i], people, parts[i]) for i in holds)
                )
            if strange:
                out.append(Limit("elsewhere", fact.words))
    return out


def _other_record(
    fact: _Fact, mine: Sequence[_Fact], there: Sequence[_Fact], people: set[str], sentence: str
) -> bool:
    """The sentence names someone the claim does not, or only other days or times."""
    named = {n for _, n in _names(_bare(sentence)) if not n.isdigit()}
    if people and named - people:
        return True
    for kind in ("day",) if fact.kind == "clock" else ("day", "clock"):
        a, b = ([f for f in fs if f.kind == kind] for fs in (mine, there))
        if a and b and not any(_gives(a, f) for f in b):
            return True
    return False


def lost_limits(
    text: str, paragraph: str, claim_type: ClaimType | str, span: str = ""
) -> list[Limit]:
    """What the paragraph's own sentence says to limit or hedge the claim, and the claim does
    not (or the reverse, for a "not"). `span` is the paragraph's words the model said the claim
    came from; without it the sentence sharing most of the claim's words is read."""
    from_ = source_sentences(text, paragraph, span)
    if not from_:
        return []
    claim, source, para = _bare(text), _bare(" ".join(from_)), _bare(paragraph)
    out: list[Limit] = []
    out += _cut(claim, paragraph, from_[0])
    out += _quote_cut(text, paragraph)
    parts = [paragraph[s:e] for s, e in _statements(paragraph)]
    others = [_bare(p) for p in parts if p not in from_]
    told = _reworded(text, claim, paragraph, from_)
    denied = _negation(claim, source, others, bool(span.split()))
    theirs = [max(1, len(_denials(x.words))) for x in told if _DENIAL.search(x.words)]
    if 0 < len(_denials(claim)) <= sum(theirs):
        denied = [x for x in denied if x.kind != "added"]  # the "not" may be the message's own
    out += [*told, *denied]
    out += _added(claim, source)
    out += _bounds(claim, source, others)
    out += _only_quoted(text, paragraph)
    out += _elsewhere(text, paragraph, from_, span)
    out += _only(claim, source)
    out += _framed(claim, source)
    out += _rates(claim, source)
    out += _one_of_two(claim, source)
    out += _one_end(claim, source, para)
    if (m := _CONDITION.search(source)) and not _CONDITION_KEPT.search(claim):
        out.append(Limit("lost", _said(m)))
    kind = ClaimType(claim_type)
    if kind in _SCOPED or _EVERY.search(claim) or _DENIES.search(claim):
        out += _scope(claim, source, kind in _SCOPED)
    if kind in _SCOPED:
        out += _hours_of_a_set(claim, source)
    if kind is ClaimType.COUNT:
        out += _kind_of_a_count(claim, source)
    if kind is ClaimType.ABSENCE or _DENIES.search(claim):
        out += _absence(claim, source, para)
    within = _WITHIN.search(source)
    if within and _NEAR.search(claim) and not _NEAR.search(source):
        if number_value(within.group(1)) not in {x.key[-1] for x in _numbers(claim)}:
            out.append(Limit("lost", _said(within)))
    if safe_type._PLACE.search(claim) and not _TIMED.search(claim):
        if when := next((m for m in _RANGE.finditer(source) if _moments(m.group(0))), None):
            out.append(Limit("lost", _said(when)))
    return list(dict.fromkeys(out))


# no paragraph or claim text stays in memory once a case is locked
for _kept in (_numbers, _statements, _content, _stems, _names, _denials, _facts, _rows, _spoken):
    encryption.on_lock(_kept.cache_clear)
