"""What a claim says a message, a file or a contact holds, against what the record holds.

A figure that the claim gives in its own words, a price, a weight or a house number, must stand in
the messages a part cites. A file is of the kind its stored type or its name says, and what a photo
shows no record says. A name that a number is "saved as" is the one that phone saves for it.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Collection, Sequence
from typing import Any

from core.audit import claim_figures
from core.audit.claim_counts import LOOSE, NUMBER, number
from core.audit.record_search import RecordSearch
from core.restore import match

# ---------------------------------------------------------------- figures

_SCALE = claim_figures.SCALE
_FIGURE = re.compile(
    rf"(?:(?P<cur>[$€£]) ?)?(?:(?P<d>\d+(?:,\d{{3}})+(?:\.\d+)?|\d+(?:\.\d+)?|\.\d+)"
    rf"|(?<![\w-])(?P<w>{NUMBER})(?![a-z]))"
    rf"(?:(?:[ -]?(?P<k>k)|[ -](?P<s>{'|'.join(x for x in _SCALE if x != 'k')}))\b)?"
    r"(?P<half> and a half\b)?",
    re.I,
)
# "a hundred", "a grand", "half a dozen": a round number with no figure before it
_ROUND = re.compile(
    rf"(?<![\w-])(?P<half>half )?an? (?P<s>{'|'.join(_SCALE)})\b(?! (?:and )?{NUMBER}\b)", re.I
)
_AS_SAID = re.compile(r"^ (?:per ?cent|times?)\b", re.I)  # "a hundred percent sure"
_NAMES_IT = re.compile(  # "Item 3", "ending in 0177", "page 4": a number that names something
    r"(?:\b(?:item|exhibit|phone|device|line|report|case|pages?|paragraphs?|para|counts?|section"
    r"|(?:overt )?acts?|findings?(?: of fact)?|volume|tab|slide|day|step|entry"
    r"|nos?|numbers?|ext(?:ension)?|unit|subject|target|account|agent|officer|room|route"
    r"|end(?:ing|s|ed)?(?: (?:in"
    r"|with|on))?|digits|version|id|utc|gmt)\.? ?|#|\w[-_.@]|\w)$",
    re.I,
)
_ENDS_IN = re.compile(
    r"\b(?:end(?:ing|s|ed)?|last \w+ digits)(?: (?:in|with|on|were|are|of))? $", re.I
)
_DIGITS = re.compile(r"\d+")
_IN_A_CODE = re.compile(r"\w[-_.@]?$")  # "S23", "SUBJECT-2": claim_figures.py reads it whole
_AT_AN_HOUR = re.compile(  # "at 8", "a little after eleven": an hour, which the times check
    r"\b(?:at|by|around|about|until|till?|before|after|past|from|to|between|and|through|near)"
    r"(?: (?:about|around|exactly|roughly))? $",
    re.I,
)
# "around nine thirty in the morning", "eight oh four": the minutes after an hour in words
_SPOKEN_HOUR = re.compile(rf"\b(?P<h>{NUMBER})(?: oh)? $", re.I)
_OF_DAY = re.compile(r"^ ?(?:(?P<am>in the morning|a\.?m\b)"
                     r"|(?P<pm>in the (?:afternoon|evening)|at night|p\.?m\b))", re.I)  # fmt: skip
_STAMP = re.compile(r" \| \w{3} \d{4}-\d\d-\d\d (\d\d):(\d\d)")
_OF_TIME = re.compile(  # and a number of days or of the people and records that others check
    rf"^ (?:past|after|to|till|before) (?:{NUMBER}|noon|midnight)\b"  # "twelve after six"
    r"|^ quarters of\b|^(?:st|nd|rd|th)?[ -](?:\w+ )?(?:seconds?|minutes?|hours?|days?|nights?"
    r"|weeks?|months?|years?"
    r"|o'clock|hrs?|mins?|secs?|a\.?m|p\.?m|half of|men|women|people|persons?|individuals?|parties"
    r"|sides|(?:tele)?phones?|devices?|handsets?|numbers?|accounts?|users?|subjects?|defendants?"
    r"|contacts?|participants?|members?|apps?|platforms?|chats?|groups?|occasions?|parts|records?"
    r"|others?|messages?|msgs?|dms?|texts?|calls?|photos?|pictures?|pics?|images?|videos?|files?"
    r"|attachments?|words?|\w*(?-i:[A-Z])\w*s"  # "six WhatsApps"
    r"|more|separate|different|distinct|further|additional)\b|^ of (?:them|these|those|which)\b"
    r"|^ of the (?:\w+ )?(?:men|women|people|messages?|texts?|calls?|entries|records?)\b"
    rf"|^ of the {NUMBER}\b",
    re.I,
)
_OF_WORDS = re.compile(  # "gave two prices", "a six-digit code": counted by whoever reads the text
    r"^[ -](?:[a-z]+ )?(?P<n>prices|figures|amounts|sums|options|choices|alternatives|questions"
    r"|requests|reasons|conditions|things|items|names|addresses|links|codes|dates|times|points"
    r"|topics|matters|instructions|details|lines|sentences|digits?|letters?|characters?)\b",
    re.I,
)
_HEDGE = re.compile(
    r"\b(?:about|around|approximately|roughly|nearly|almost|some|over|under|more than|less than"
    r"|at least|up to|as much as|close to|just)(?: \w+)? $",
    re.I,
)
_THE_NUMBER = re.compile(
    r"\b(?:the|these|those|his|her|their|both|all|first|last|next|other|another|or|on) $", re.I
)
# "seven codes, two for Wire", "Three from him": so many of what the claim itself has counted
_OPENS = re.compile(r"(?:^|[,;:.(] ?)(?:and |with )?$")
_A_SHARE = re.compile(
    r" (?:for|from|to|by|with|in|out|each|incoming|outgoing|came|went|were|was)(?!\w)", re.I
)
_YEAR = re.compile(r"(?:19|20)\d\d")


def _value(m: re.Match[str]) -> float:
    n = float(m["d"].replace(",", "")) if m["d"] else float(number(m["w"]))
    n *= _SCALE[(m["k"] or m["s"] or "").casefold()] if m["k"] or m["s"] else 1
    return n + (0.5 if m["half"] else 0)


def _round(m: re.Match[str]) -> float:
    return _SCALE[m["s"].casefold()] / (2 if m["half"] else 1)


def figures_in(text: str) -> set[float]:
    """Every number a text holds, in figures or in words, "1.2k" and "12 hundred" read as such."""
    out: set[float] = set()
    for m in _FIGURE.finditer(text := claim_figures.whole(text)):
        n = _value(m)
        out |= {n, float(int(n))}
        if m["d"]:
            out.add(float(m["d"].replace(",", "")))
        elif m["s"]:
            out.add(float(number(m["w"])))
    if re.search(r"\bcouple\b|\bpair\b", text, re.I):
        out.add(2.0)
    return out | {_round(m) for m in _ROUND.finditer(text)}


# "553-988", "41-90-81": the groups of a code, which a claim may give in one. "40-50" is a range.
_GROUPS = re.compile(r"(?<![\w$€£.,-])(?:\d{3,}(?:-\d{3,})+|\d{2,}(?:-\d{2,}){2,})(?![\w-]|[.,]\d)")


def amounts_in(text: str) -> tuple[str, list[tuple[float, str]]]:
    """A text with each number as one "\0", and those numbers, each with its currency sign."""
    found: list[tuple[float, str]] = []

    def take(m: re.Match[str]) -> str:
        found.append((_value(m), (m["cur"] or "").strip()))
        return " \0 "

    return _FIGURE.sub(take, claim_figures.whole(text)), found


# a mark that joins a figure to the rest of its number: the "5" of "5:30", the "2" of "2.5"
_JOINED = re.compile(r"[.,:/\u2044'’](?=\d)|\s\d+[/\u2044]\d")
_UNIT = re.compile(r"[ -]?(?P<u>hour|hr|minute|min|day|week|month|year|second|sec)", re.I)


def _in_a_message(texts: Sequence[str]) -> tuple[set[float], list[tuple[float, str, str]]]:
    """The numbers that stand in messages as themselves, and those that are only a piece of a
    number, a time or an amount there ("5" and "30" of "5:30", "2" of "2.5 hours"), each with what
    follows it in its number and the unit behind that. What one number is, core/restore/match.py
    says; a range keeps both its ends ("5-6")."""
    whole: set[float] = set()
    pieces: list[tuple[float, str, str]] = []
    for raw in texts:
        text = claim_figures.whole(raw)
        spans = match.whole_numbers(text)
        whole |= {_round(m) for m in _ROUND.finditer(text)}
        for m in _FIGURE.finditer(text):
            n = _value(m)
            unit = _UNIT.match(text, m.end())
            u = unit["u"].casefold()[:1] if unit else ""
            if n != int(n) or m["k"] or m["s"]:
                pieces.append((float(int(n)), ".", u))
                if m["d"]:
                    d = float(m["d"].replace(",", ""))
                    pieces += [(float(int(d)), "k", u), (d, "k", u)]
                elif m["s"]:
                    pieces.append((float(number(m["w"])), "k", u))
            a, b = m.span("d") if m["d"] else m.span()
            x, y = next(((x, y) for x, y in spans if x <= a < y), (a, b))
            left = text[x:a][-1:] in tuple(".,:/\u2044'’") and re.search(r"\d", text[x:a])
            right = _JOINED.match(text, b, y)
            if m["d"] and (left or right):
                rest = "" if left else text[b:y]
                pieces.append((n, rest or "-", _unit_behind(text, y)))
            else:
                whole.add(n)
    return whole, pieces


def _unit_behind(text: str, at: int) -> str:
    unit = _UNIT.match(text, at)
    return unit["u"].casefold()[:1] if unit else ""


_AT_THAT_HOUR = re.compile(  # "after 5" is so of "5:30", "at 5" is not
    r"\b(?P<w>at|by|around|about|until|till?|from)(?: (?P<x>about|around|exactly|roughly))? $", re.I
)


def _nearly(rest: str, about: bool) -> bool:
    """Whether what follows an hour leaves it that hour: "5:00", and for "about 5" "5:03"."""
    if t := re.match(r":(\d\d)", rest):
        return int(t[1]) <= (10 if about else 0)
    return about and rest == "."


def _only_a_piece(
    n: float, before: str, after: str, whole: set[float], pieces: list[tuple[float, str, str]]
) -> bool:
    """Whether an hour or a length that somebody is said to have written stands in no cited message
    as itself, and in one of them as a piece of a longer one: "at 5" of "at 5:30", "2 hours" of
    "2.5 hours". "About 5" is so of "5:03"."""
    mine = [(rest, u) for v, rest, u in pieces if v == n]
    if n in whole or not mine:
        return False
    if at := _AT_THAT_HOUR.search(before):
        about = at["x"] or at["w"].casefold() in ("around", "about")
        return not any(_nearly(rest, about) for rest, _ in mine)
    unit = _UNIT.match(after)
    near = _HEDGE.search(before)
    return bool(unit and not near and any(u == unit["u"].casefold()[:1] for _, u in mine))


# a word that a text puts on a number, and that makes it say something else than the number alone
_A_FIGURE = rf"(?<!\w)(?:[$€£] ?)?(?:\d[\d,.:]*k?|{NUMBER})"
_SENSES_BEFORE = {
    "before": r"before|prior to|(?<!no )(?<!not )earlier than",
    "by": r"by|(?:no|not) later than",
    "until": r"until|till?|'til",
    "after": r"after|past|(?<!no )(?<!not )later than",
    "from": r"from|since|starting(?: at)?|as of",
    "about": r"about|around|approx(?:imately|\.)?|roughly|circa|~|some|like",
    "almost": r"almost|nearly|just under|close to",
    "least": r"at least|(?:no|not) (?:less|fewer) than|(?:a )?min(?:imum)?(?: of)?",
    "most": r"at most|up to|(?:no|not) more than|(?:a )?max(?:imum)?(?: of)?",
    "over": r"over|(?<!no )(?<!not )more than|above",
    "under": r"(?<!just )under|(?<!no )(?<!not )(?:less|fewer) than|below",
    "not": r"not|never",
}
_SENSES_AFTER = {
    "about": r" ?ish\b| or so\b| give or take\b",
    "least": r" ?\+(?!\w)| or (?:more|later|above|over)\b| (?:at (?:the )?least|minimum)\b",
    "most": r" or (?:less|fewer|under|below)\b| (?:at (?:the )?most|max(?:imum)?|tops)\b",
    "before": r" or (?:earlier|before)\b",
}
_BEFORE_IT = {
    k: re.compile(rf"(?:^|(?<=[^\w'])) ?(?:{v})(?: (?:at|the|like))? ?$", re.I)
    for k, v in _SENSES_BEFORE.items()
}
_AFTER_IT = {k: re.compile(v, re.I) for k, v in _SENSES_AFTER.items()}
_NOON = r"(?: ?(?:a|p)\.?m\.?)?"
_SPAN_BEFORE = re.compile(  # "5 or 6", "door 5 or door 6", "5-6", "from 5 to 6", "between 5 and 6"
    rf"{_A_FIGURE}{_NOON}(?:(?: [a-z]+)? or (?:[a-z]+ )?| (?:to|til|till|until|through|thru) "
    r"| ?[-–—/] ?)(?:[$€£] ?)?$"
    rf"|\bbetween (?:{_A_FIGURE}{_NOON} and )?$",
    re.I,
)
_SPAN_AFTER = re.compile(
    rf"{_NOON}(?:(?: [a-z]+)? or (?:[a-z]+ )?| (?:to|til|till|until|through|thru) (?:at )?"
    rf"| ?[-–—/] ?){_A_FIGURE}(?!\w)",
    re.I,
)
# "5 lamps", "5 brass lamps": no price; "180 for the lamp" and "5 bucks" may be one
_COUNTS_THINGS = re.compile(
    r" (?:(?!(?:for|in|on|and|or|per|each|at|to|by|of|with|if|cash|firm|all|the|an?|but|from|till"
    r"|until|then|now|ok|dollars|bucks|euros|pounds|quid)\b)[a-z]+ )??(?:people|men|women|guys"
    r"|(?!(?:works|is|was|has|does|this|its|yes|plus|less|unless|as|us|thanks|always|says|gets"
    r"|goes|covers|sounds|looks|seems|bucks|dollars|euros|pounds|obvs|vs|perhaps)\b)[a-z]{2,}s)\b",
    re.I,
)
_MEASURED = re.compile(
    r" ?-?(?P<u>hours?|hrs?|minutes?|mins?|days?|weeks?|months?|years?|seconds?|secs?|lbs?|pounds?"
    r"|kgs?|kilos?|kilograms?|grams?|g|oz|ounces?|miles?|mi|km|feet|foot|ft|inch(?:es)?|yards?"
    r"|gallons?|liters?|litres?|percent|%)(?!\w)",
    re.I,
)
_ONE_UNIT = {
    "hr": "hour", "min": "minute", "sec": "second", "lb": "pound", "kilo": "kg",
    "kilogram": "kg", "gram": "g", "ounce": "oz", "mile": "mi", "foot": "ft", "feet": "ft",
    "inche": "inch", "litre": "liter", "percent": "%",
}  # fmt: skip


# "wait 2 hours", and not the claim's own "2 hours later"
_LENGTH_OF = re.compile(
    r" (?:hours?|hrs?|minutes?|mins?|days?|weeks?|months?)\b"
    r"(?! (?:later|after|before|earlier|apart|ago|prior|since|between|of)\b)",
    re.I,
)


class Changed(str):
    """A figure that a message holds with a word on it that makes it say something else."""

    there: str

    def __new__(cls, figure: str, there: str) -> Changed:
        out = super().__new__(cls, figure)
        out.there = there
        return out


def _unit_of(after: str) -> str:
    m = _MEASURED.match(after)
    u = m["u"].casefold().rstrip("s") if m else ""
    return _ONE_UNIT.get(u, u)


def _senses(before: str, after: str) -> set[str]:
    """What a text says of the number between these words, beside the number itself."""
    before, after = before[-60:], after[:60]
    if _SPAN_BEFORE.search(before) or _SPAN_AFTER.match(after):
        return {"span"}
    out = {k for k, rx in _BEFORE_IT.items() if rx.search(before)}
    out |= {k for k, rx in _AFTER_IT.items() if rx.match(after)}
    return out


_ENDS_THERE = re.compile(rf"(?!\w)|(?:[ap]m|ish)\b|{_MEASURED.pattern}", re.I)


def _plainly(n: float) -> str:
    return str(int(n)) if n == int(n) else str(n)


def numbers_of(text: str) -> list[tuple[str, str, str, str]]:
    """Each number of a text, "5", "1500" or "5:30", with its currency sign and the words on both
    sides of it."""
    text = re.sub(r"\b(?:https?://|www\.)\S+", " ", text)  # no word in a link is said of a number
    text = re.sub(r"[^\S\n]+", " ", claim_figures.whole(text).replace("’", "'"))
    out: list[tuple[str, str, str, str]] = []
    past = 0
    for m in _FIGURE.finditer(text):
        if m.start() < past or not _ENDS_THERE.match(text, m.end()):
            continue
        if re.search(r"[^\W_]$", text[: m.start()]):
            continue  # inside a word or a link
        end, n = m.end(), _plainly(_value(m))
        if t := re.match(r":(\d\d)(?!\d)", text[end:]):
            end, n = end + t.end(), n if t[1] == "00" else f"{n}:{t[1]}"
        past = end
        out.append((n, (m["cur"] or "").strip(), text[: m.start()], text[end:]))
    return out


def number_changed(own: tuple[str, str, str, str], texts: Sequence[str]) -> str:
    """How the messages change a number that the claim gives in its own words, or "": each time
    they have it, a word on it says something else, "after 5", "5 or 6", which the claim leaves
    out, or it counts something else, "5 lamps" for "$5"."""
    n, cur, before, after = own
    said, unit = _senses(before, after), _unit_of(after)
    if "about" in said:
        said.add("almost")
    if "almost" in said:
        said.add("about")
    why, there = "", False
    for text in texts:
        for m, sign, left, right in numbers_of(text):
            if m != n:
                continue
            there = True
            other = _unit_of(right)
            if re.match(r" quid\b", right):
                sign = "£"
            if "£" in (cur, sign) and "pound" in (unit, other):  # "40 pounds" is "£40"
                sign, other = cur, unit
            if _LENGTH_OF.match(after) and not other:
                continue  # "within three minutes" is the claim's own, "come by after 3" no length
            if _senses(left, right) - said:
                tail = re.search(r"(?:\S+ ){0,2}\S*$", left)
                head = re.match(r"\S*(?: \S+){0,2}", right)
                near = (tail[0] if tail else "", sign, m, head[0] if head else "")
                why = why or "".join(near)
            elif cur and sign != cur and (sign or _COUNTS_THINGS.match(right) or other):
                why = why or f"{sign}{m}{right[:20]}"
            elif unit and other != unit:
                why = why or f"{sign}{m}{right[:20]}"
            else:
                return ""
    if not there and not re.match(r"st|nd|rd|th", after):  # "at 8" for "on 8th"
        nth = re.compile(rf"(?<![\w.,]){re.escape(n)}(?:st|nd|rd|th)\b", re.I)
        why = next((m[0] for x in texts if (m := nth.search(x))), "")
    return why.strip()


_CODE = re.compile(
    r"(?<!short )(?<!area )(?<!country )\b(?:code|pin|passcode|password)\b"
    r"(?: (?:of|is|was|number|no\.?|reading))*[:,]? (?P<n>\d+(?:-\d+)+|\d{3} \d{3}|\d{4} \d{4})"
    r"(?![\d-])",
    re.I,
)


def code_not_held(said: str, texts: Sequence[str]) -> str:
    """The first code of several groups, "419-081", whose digits run through no message cited."""
    held = [re.sub(r"(?<=\d)[ -](?=\d)", "", unicodedata.normalize("NFKC", t)) for t in texts]
    if not any(re.search(r"\d", t) for t in held):
        return ""
    codes = (m["n"] for m in _CODE.finditer(said))
    return next((c for c in codes if not any(re.sub(r"\D", "", c) in t for t in held)), "")


def code_held(before: str, words: str, texts: Sequence[str]) -> bool:
    """Whether a part says no more than a code, "419018", that every message cited gives, with or
    without its hyphen: `before` is the claim up to it."""
    m = re.fullmatch(r"\W*(?P<w>[^\d]*?)(?P<n>\d[\d -]{2,8}\d)\W*", words)
    if not m or not _A_CODE.search(before[-40:] + m["w"]):
        return False
    told = {w.casefold() for w in re.findall(r"[^\W\d_]+", m["w"])}
    return bool(texts) and all(
        told <= {w.casefold() for w in re.findall(r"[^\W\d_]+", t)} | {"a", "the", "of", "was"}
        and any(_bare(x["n"]) == _bare(m["n"]) for x in _GIVES_CODE.finditer(t))
        for t in texts
    )


def _bare(code: str) -> str:
    return re.sub(r"\D", "", code)


_A_CODE = re.compile(r"\b(?:code|pin|passcode|password)\b[^.;\d]*$", re.I)
_GIVES_CODE = re.compile(
    r"\b(?:code|pin|passcode|password)\b[^\d.!?;\n]{0,20}(?P<n>\d(?:[ -]?\d)*)", re.I
)


def _lists(after: str, n: float) -> bool:
    """Whether what a number counts follows it one by one: "three places: a, b and c", "two
    payments, one of ... and the other of ..."."""
    m = re.match(r" [^:,.;]{1,40}(?P<by>:|,(?= one\b)|,) (?P<x>(?:[^.;]|\.(?=\d))*)", after)
    if not m:
        return False
    if m["by"] == "," and m["x"].startswith("one "):
        return (
            len(re.findall(r"\b(?:one|(?:the|an)?other|(?:the )?(?:second|third|last))\b", m["x"]))
            == n
        )
    return len([x for x in re.split(r",(?: and)? | and ", m["x"]) if x.strip()]) == n


def _at_the_hour(minute: float, before: str, after: str, lines: Sequence[str]) -> bool:
    """Whether a number is the minutes of an hour in words that a cited record bears, "nine thirty
    in the morning", to five minutes."""
    h, day = _SPOKEN_HOUR.search(before), _OF_DAY.match(after)
    if not h or not day or not 1 <= (hour := number(h["h"]) or 0) <= 12 or minute > 59:
        return False
    said = (hour % 12 + (12 if day["pm"] else 0)) * 60 + minute
    at = [int(m[1]) * 60 + int(m[2]) for x in lines if (m := _STAMP.search(x))]
    return any(abs(said - t) <= 5 for t in at)


# "4. On or about", "(b) 12. The Court finds": the number of a paragraph
_HEADS = re.compile(r"(?:^|[.;:]\s)\W*$")


# "Footnote 4:", "Ex. 12(b).", "(3)", "7.": the number of a heading or of an entry in a list
_HEADING = re.compile(
    r"(?:^|(?<=[.;|] ))(?:(?:[A-Z][A-Za-z]*\.? ){1,3}\d{1,3}(?:[a-z]|-\d+)?(?:\([a-z\d]+\))?[:|)]"
    r"|[\[(]\d{1,3}[a-z]?[\])])(?= |$)"
    r"|^(?:[A-Z][A-Za-z]*\.? ){0,3}\d{1,3}(?:[a-z]|-\d+)?(?:\([a-z\d]+\))?[.)](?= \S)"
)


def _counts_them(n: float, after: str, many: Collection[int], texts: Sequence[str]) -> bool:
    """Whether a small number is the claim's own count of what it tells, and none that a message
    should hold: of things that no message names, "three pickup spots:", or of as many as the
    messages cited or their days, "three ticket weights", where none gives another number."""
    if not 1 < n <= 12:
        return False
    if re.match(r" ?(?:$|[:;,.)])", after):  # "account codes, two:", then the one and the other
        told = re.match(r" ?: ?([^.]*)", after)
        return n in many or bool(told and len(re.findall(r";(?= )", told[1])) + 1 == n)
    if not (m := re.match(r"(?: [A-Za-z][a-z-]*){0,4}? ([a-z]{3,})s\b(?! of\b)", after)):
        return False
    held = " ".join(texts).casefold()
    listed = re.match(r"[^.:;]*:(?!\d) ?([^.]*)", after)  # "three weights: 41; 38; 44"
    if n in many or listed and len(re.findall(r";(?= )", listed[1].rstrip("; "))) + 1 == n:
        return not re.search(rf"(?<![\d.,$])\d+ (?:\w+ )?{re.escape(m[1])}", held)
    return not re.search(rf"\b{re.escape(m[1][:5])}", held)


# "about 15 rounds" is no hour; "about 9 that evening" and "about 9 Eastern" are
_OF_THINGS = re.compile(
    r" (?!(?:hours?|hrs|local|that|this|the|and|or|but|in|on|at|to|when|while|with|for|by|from"
    r"|until|before|after|as|if|each|every|tonight|tomorrow|today|yesterday|sharp|am|pm|utc|gmt"
    r"|saying|asking|telling|because|so|instead|rather|his|her|their|where|who|which)\b"
    r"|(?:eastern|central|mountain|pacific|mon|tue|wed|thu|fri|sat|sun|jan|feb|mar|apr|may|jun|jul"
    r"|aug|sep|oct|nov|dec))[a-z]{3,}",
    re.I,
)


def figure_not_held(
    said: str,
    texts: Sequence[str],
    lines: Sequence[str],
    calls: bool,
    many: Collection[int] = (),
    rest: str = "",
    bodies: Sequence[str] = (),
) -> str:
    """The first figure of a part that no message it cites holds, or "". `said` is the part with
    its quotes, days, times, names, telephone numbers and counts blanked, `many` how many messages
    it cites and on how many days they stand, `rest` what the claim says after it,
    `bodies` the messages' own words."""
    said = _HEADING.sub(" ", claim_figures.whole(" ".join(said.split())))
    whole = [_GROUPS.sub(lambda m: m[0].replace("-", ""), t) for t in texts]
    held = set().union(*map(figures_in, (*texts, *whole)), set())
    alone, pieces = _in_a_message([*texts, *whole])
    held -= {n for n, _, _ in pieces} - alone  # "2 lamps" is not what "2.5 lamps" says
    ends = {n[a:b] for x in lines for n in re.findall(r"\d{10,}", x)
            for a, b in ((-10, -7), (-4, None), (-3, None))}  # fmt: skip
    sides = [x.split(" | text: ")[0].rsplit(" | ", 1)[-1] for x in lines]
    codes = {n for x in sides for n in re.findall(r"(?<!\S)\d{3,6}(?!\S)", x)}
    # what has a unit is held by its like in another, "half a pound" by "8 oz"
    measured = {f.start: f for f in claim_figures.read(said) if f.units}
    like = [f for t in texts for f in claim_figures.read(claim_figures.whole(t)) if f.units]
    for m in _FIGURE.finditer(said):
        n, before, after = _value(m), said[: m.start()], said[m.end() :]
        own = (_plainly(n), (m["cur"] or "").strip(), before, after)
        if m["d"] in codes and (
            re.search(r"\b(?:from|to|by|short code) $", before, re.I)
            or re.match(r" (?:sent|texted|wrote|transmitted|messaged)\b", after)
        ):
            continue  # the short code that sent it
        if re.match(r"\w", after) and not re.match(
            r"(?:st|nd|rd|th|x|lbs?|g|oz|kg|mm|mg)\b", after
        ):
            continue  # a name with a number in it
        if (
            not (calls or m["cur"] or _at_the_hour(n, before, after, lines))
            and _only_a_piece(n, before, after, alone, pieces)
        ):  # fmt: skip
            return " ".join(m[0].split())
        if _LENGTH_OF.match(after) and not calls and (other := number_changed(own, bodies)):
            return Changed(" ".join(m[0].split()), other)
        if not m["cur"]:
            if m["d"] and _ENDS_IN.search(before):
                if any(x.endswith(m["d"]) for t in (*texts, *lines) for x in _DIGITS.findall(t)):
                    continue
                return m[0]
            if (
                calls
                or n == 1
                or _IN_A_CODE.search(before)
                or (_OF_TIME.match(after) and not (m["d"] and re.match(r" to \d", after)))
            ):  # "ten to six" is an hour, "9 to 5" are two
                continue
            if claim_figures.own_label(before, texts):
                continue
            if m["d"] and _HEADS.search(before) and re.match(r"[.)] [A-Z]", after):
                continue
            if m["w"] and (_lists(after, n) or _OPENS.search(before) and _A_SHARE.match(after)):
                continue
            if not (m["k"] or m["s"]) and _counts_them(
                n, f"{after} {' '.join(rest.split())}".rstrip(), many, texts
            ):
                continue
            of = _OF_WORDS.match(after)
            if of and n <= 12 and not any(of["n"][:4].casefold() in t.casefold() for t in texts):
                continue
            if (m["w"] or re.search(r"\bof the $", before)) and _THE_NUMBER.search(before):
                continue
            if m["w"] and _at_the_hour(n, before, after, lines):
                continue
            hour = n <= 24 and _AT_AN_HOUR.search(before) and not _OF_THINGS.match(after)
            if hour and (other := number_changed(own, bodies)):
                return Changed(" ".join(m[0].split()), other)
            if (
                hour
                and claim_figures.hedged(before, _AT_AN_HOUR)
                or m["d"]
                and _YEAR.fullmatch(m["d"])
            ):
                continue
            if re.match(r"(?:st|nd|rd|th)\b(?! (?:st(?:reet)?|ave(?:nue)?)\b)", after, re.I):
                continue
            if m["d"] and (m["d"] in ends or re.match(r"[:/]\d", after) or before[-1:] in ":/"):
                continue
        near = max(1.0, n / 10) if claim_figures.hedged(before, _HEDGE) else 0
        if near and _NAMES_IT.search(before):  # "about extension 4421" is of that very one
            near = 0
        here = measured.get(m.start())
        alike = bool(here) and any(here.is_that(f) for f in like)
        if not alike and not any(abs(n - h) <= near for h in held):
            return " ".join(m[0].split())
        if not (n == 1 and m["w"]) and (other := number_changed(own, bodies)):
            return Changed(" ".join(m[0].split()), other)
    for m in _ROUND.finditer(said):
        n, before, after = _round(m), said[: m.start()], said[m.end() :]
        if calls or _OF_TIME.match(after) or _AS_SAID.match(after):
            continue
        if _counts_them(n, f"{after} {' '.join(rest.split())}".rstrip(), many, texts):
            continue
        near = n / 10 if claim_figures.hedged(before, _HEDGE) or re.match(r" or so\b", after) else 0
        if not any(abs(n - h) <= near for h in held):
            return " ".join(m[0].split())
    return ""


# ---------------------------------------------------------------- files

_KIND_OF = {
    "photo": r"image/|\.(?:jpe?g|png|heic|heif|gif|webp|bmp|tiff?)\b",
    "video": r"video/|\.(?:mp4|mov|3gpp?|avi|m4v|mkv|webm)\b",
    "voice note": r"audio/|\.(?:amr|opus|ogg|m4a|mp3|caf|wav|aac)\b",
    "PDF": r"/pdf|\.pdf\b",
    "document": r"/pdf|/msword|officedocument|text/plain|/rtf|opendocument"
    r"|\.(?:pdf|docx?|xlsx?|txt|rtf|odt|pptx?|pages|csv)\b",
    "contact card": r"vcard|\.vcf\b",
}
_A_FILE = {
    "photo": r"photo(?:graph)?s?(?! app)|pictures?(?: messages?)?|images?|screenshots?|selfies?",
    "video": r"videos?(?! ?(?:calls?|chat|conference))|video (?:clips?|files?|messages?"
    r"|recordings?)",
    "voice note": r"(?:voice|audio) (?:notes?|memos?|messages?|recordings?|clips?|files?)"
    r"|audio(?= (?:note|file|clip))",
    "PDF": r"PDFs?(?: files?| documents?)?",
    "document": r"documents?(?= (?:file|attached|named|titled|to|with)|\W|$)",
    "contact card": r"(?:contact|business) cards?|vcards?",
}
_FILES = {k: re.compile(rf"\b(?:{v})\b", re.I) for k, v in _A_FILE.items()}
_GIVEN = re.compile(  # it is sent or held, and not only spoken of
    r"\b(?:sent|sends|received|got|shared|forwarded|attach\w*|held|holds?|contain\w*|included"
    r"|transmitted|posted|with|exchanged)\b",
    re.I,
)
_SHOWS = re.compile(
    r"^(?: (?:file|message|attachment)s?)?(?: that| which)?,? (?:of|show(?:s|ed|ing)?"
    r"|depict(?:s|ed|ing)?|portray\w*|captur\w+)\b(?! (?:his|her|their|its|the) own\b)"
    r"(?P<what>[^,.;]*?)(?=$|[,.;]| (?:at|on|in|to|from|with|by|over|via|and|which|that)\b)",
    re.I,
)
_PLAIN = frozenset(
    "a an the his her their its some several two three four this that these those of to from in on"
    " at by with and or same it him them himself herself what appears appeared be as following"
    " which was were is are attached one more than".split()
)


def _stems(text: str) -> set[str]:
    return {w.casefold()[:4] for w in re.findall(r"[^\W\d_]+", text)}


class Content:
    """What the cited messages, files and contacts hold, for the words of a part."""

    def __init__(self, search: RecordSearch) -> None:
        self.search = search

    def file_unlike(self, said: str, texts: Sequence[Any]) -> str:
        """Why the files a part speaks of are not those its messages hold, or "". `said` is the
        part without its quotes and without what somebody is said to have written."""
        if not texts or not _GIVEN.search(said):
            return ""
        files = [f for r in texts for f in self.search.files_of(r)]
        words = " ".join(r.text for r in texts)
        for kind, rx in _FILES.items():
            m = rx.search(said)
            if not m or kind == "document" and _FILES["PDF"].search(said):
                continue
            if not files:
                if not _stems(m[0]) & _stems(words):
                    return f"no message it cites holds a file, so {m[0]!r} is open"
                continue
            if not any(re.search(_KIND_OF[kind], f, re.I) for f in files):
                return (
                    f"no file it cites is said to be a {kind}: they are {', '.join(files[:2])};"
                    f" {m[0]!r} differs when the type or the name says another kind, else it is"
                    " open"
                )
            if shown := _SHOWS.match(said[m.end() :]):
                told = _stems(" ".join(w for w in re.findall(r"[^\W\d_]+", shown["what"])
                                       if w.casefold() not in _PLAIN))  # fmt: skip
                if told - _stems(words + " " + " ".join(files)):
                    return (
                        f"what {m[0]!r} shows stands in no record: {shown[0].strip()!r} is open, a"
                        " part of its own"
                    )
        return ""

    # ---------------------------------------------------------------- the names a phone saves

    def names_said(self, words: str) -> list[str]:
        """The names that some words say a phone saves for a number."""
        return [next(filter(None, m.group("q", "n"))).strip(" .,") for m in _SAVED.finditer(words)]

    def saved_unlike(self, words: str, contacts: Sequence[str], rows: Sequence[Any]) -> str:
        """Why a name is not the one that phone saves, or "": it is compared with the cited
        contacts, else with what the phone calls the sides of the cited records."""
        held: list[str] = []
        for i in contacts:
            row = self.search.conn.execute("SELECT name FROM contacts WHERE id = ?", (i,))
            held += [n for (n,) in row if n]
        if not held:
            for r in rows:
                sides = {x for x in (r.sides[0], *r.sides[1], self.search.chat_account(r)) if x}
                held += [n for x in sides for n in self.search.printed(x, r.device_id)]
        if not held:
            return ""
        have = {_letters(n) for n in held}
        for n in self.names_said(words):
            if _letters(n) and _letters(n) not in have:
                return (
                    f"{n!r} is not the name the records it cites give"
                    f" ({', '.join(dict.fromkeys(held[:3]))})"
                )
        return ""

    # ---------------------------------------------------------------- how many in a list

    def number_unlike(self, said: str, texts: Sequence[Any], shown: bool) -> str:
        """Why the members of a group or the saved contacts are not as many as a part says."""
        if texts and (m := _MEMBERS.search(said)):
            sizes = {len(self.search.members_of(r)) for r in texts}
            loose = LOOSE.search(said[: m.start()])
            n = number(m["n"]) + bool(loose and re.match(r"more than|over", loose[0], re.I))
            if shown and not (n <= max(sizes) if loose and loose["min"] else n in sizes):
                return f"{m[0]!r}: its chat shows {max(sizes)} accounts, and others may be in it"
            if not shown and n >= max(sizes):
                return f"{m[0]!r}: its chat shows {max(sizes)}, and others may be in it: open"
        if m := _CONTACTS.search(said):
            on = [self.search.contacts_on(d) for d in self.search.phones_of(said)]
            sizes = {x for c in on for x in (len(c), len({i.partition("#")[0] for i in c}))}
            if shown == (number(m["n"] or m["n2"]) not in sizes):
                return f"{m[0]!r}: that phone's file holds {' or '.join(map(str, sorted(sizes)))}"
        return ""


def _letters(name: str) -> str:
    return "".join(re.findall(r"[^\W_]+", unicodedata.normalize("NFKC", name).casefold()))


_MEMBERS = re.compile(
    rf"(?<![\w,-])(?P<n>{NUMBER}) (?:[a-z-]+ ){{0,2}}?(?:participants|members)\b", re.I
)
_CONTACTS = re.compile(
    rf"(?<![\w,-])(?P<n>{NUMBER}) (?:saved |stored )(?:contacts|names|numbers|entries)\b"
    rf"|(?<![\w,-])(?P<n2>{NUMBER}) (?:\w+ )?(?:contact|phone ?book|address book) entries\b",
    re.I,
)
_A_NAME = r"[A-Z][\w'&-]*(?: (?:[A-Z\d][\w'&-]*|[A-Z]\.|\d+))*"
_SAVED = re.compile(
    r"\b(?:saved|stored|listed|labell?ed|entered|registered)\b"
    r"(?:(?!\b(?:as|under)\b)[^.;,\"“]){0,60}?"
    r" (?:as|under(?: the)?(?: contact| saved)?(?: name)?(?: of)?|by the name(?: of)?)"
    rf" (?:[\"“](?P<q>[^\"”]+)[\"”]|(?P<n>(?-i:{_A_NAME})))",
    re.I,
)
