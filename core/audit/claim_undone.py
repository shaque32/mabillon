"""Words that turn what a message says round, which a claim that reports it leaves out.

Closed lists, for reported words without quote marks, written after one fresh reader's pass on
2026-12-30. Each reads only what stands beside the words the claim and the message share:

- a word that leaves the act undone, wished for or only supposed: "I almost lost it";
- another half of the day, another "a month" or "each": "6 in the morning" for "6 p.m.";
- two names or two amounts that changed places: "Dana hit Otto" for "Otto hit Dana";
- somebody asked to do what the writer says they will do: "I'll pay you back" for "to pay him back".

What these lists do not hold is left to whoever reads the message beside the claim.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from typing import TYPE_CHECKING

from core.audit import claim_said as cs
from core.audit.claim_content import amounts_in, number_changed, numbers_of

if TYPE_CHECKING:
    from core.audit.claim_said import _Report

_UNDONE = re.compile(
    r"\b(?:almost|nearly|wish(?:ed)?|forgot to|failed to|no longer|can'?t promise|doubt\w*"
    r"|(?:was|were) (?:gonna|going to|about to|supposed to|meant to)"
    r"|(?:could|might|may|should|would)(?: have|'?ve|a)|rather \w+ than|avoid"
    r"|(?:they|people|everyone|everybody|he|she|cops|police) thinks?"
    r"|not like|never said)\b",
    re.I,
)
_IF = re.compile(r"\b(?:if|unless|in case)\b", re.I)
# the claim says so itself, one way or another
_SAID_SO = re.compile(
    r"\b(?:almost|nearly|wish\w*|forg[eo]t\w*|fail\w*|no longer|not|n't|never|doubt\w*|avoid\w*"
    r"|(?:could|might|may|should|would)(?: \w+)? have|supposed|meant|intend\w*|plan\w*|if|unless"
    r"|in case|rather|think\w*|thought|believ\w*|suspect\w*|unable|no|had been going|was going to"
    r"|anymore|any more|provided|whether|condition\w*|stopp?\w*|instead)\b|n't\b",
    re.I,
)


def _stems(text: str) -> list[tuple[str, int]]:
    """The words of weight in order, each with its place."""
    return [
        (cs._stem(m[0]), m.start())
        for m in re.finditer(r"[^\W\d_]+(?:'[a-z]+)?", text)
        if m[0].casefold().replace("'", "") not in cs._EMPTY
    ]


def _undone(told: str, asked: bool, own: Sequence[str]) -> str:
    """The message that has the report's words behind a word that leaves them undone."""
    wanted = {s for s, _ in _stems(told)}
    if not wanted or _SAID_SO.search(told):
        return ""
    found = ""
    for text in own:
        for whole in re.split(r"(?<=[.!?\n])", text):
            stems = _stems(whole)
            shared = [at for s, at in stems if s in wanted]
            if not shared or len({s for s, _ in stems} & wanted) * 2 < len(wanted):
                continue
            near = [*_UNDONE.finditer(whole), *(() if asked else _IF.finditer(whole))]
            gaps = [whole[m.end() : at] for m in near for at in shared if m.end() <= at]
            if not any(len(g.split()) <= 3 and "," not in g for g in gaps):
                return ""  # said once without such a word
            found = found or " ".join(whole.split())
    return found


_HALF = re.compile(
    r" ?(?:(?P<am>a\.?m\b|in the morning)|(?P<pm>p\.?m\b|in the (?:afternoon|evening)|at night))",
    re.I,
)
_RATE = re.compile(
    r"(?: [a-z]+)?? ?(?:an?|per|each|every|/) ?(?P<u>hour|hr|day|night|week|wk|month|mo|year|yr)"
    r"(?![a-z])| (?P<l>hourly|daily|weekly|monthly|yearly)\b",
    re.I,
)
_RATE_OF = {
    "hr": "hour", "hourly": "hour", "daily": "day", "wk": "week", "weekly": "week",
    "mo": "month", "monthly": "month", "yr": "year", "yearly": "year",
}  # fmt: skip
_EACH = re.compile(r"(?: [a-z]+)? (?:each|apiece|a piece|a pop)\b", re.I)
_IN_ALL = re.compile(r"(?: [a-z]+)? (?:total|in total|altogether|in all|all in|together)\b", re.I)


_LONG = re.compile(r" (?:seconds?|secs?|minutes?|mins?|hours?|hrs?|days?|weeks?|months?|years?)\b")


def _terms(before: str, after: str) -> dict[str, str]:
    """What stands beside a number and says what it is of: a half of the day, a rate, "each", or
    for a length whether it lies ahead, "in 2 days", behind, or is how long it lasts."""
    out = {}
    if m := _LONG.match(after):
        if after[m.end() :].startswith(" ago"):
            out["length"] = "ago"
        elif lead := re.search(r"\b(in|for) $", before, re.I):
            out["length"] = lead[1].lower()
    if m := _HALF.match(after):
        out["half"] = "am" if m["am"] else "pm"
    if m := _RATE.match(after):
        unit = (m["u"] or m["l"]).casefold()
        out["rate"] = _RATE_OF.get(unit, unit)
    if _EACH.match(after):
        out["each"] = "each"
    elif _IN_ALL.match(after):
        out["each"] = "in all"
    return out


def _other_terms(told: str, own: Sequence[str]) -> str:
    """A number of the message with another half of the day, rate or "each" than the report's."""
    held = [x for text in own for x in numbers_of(text)]
    for n, _, before, after in numbers_of(told):
        mine, why = _terms(before, after), ""
        if not mine:
            continue
        for m, sign, left, right in held:
            if m == n:
                its = _terms(left, right)
                if not any(k in its and its[k] != v for k, v in mine.items()):
                    break
                why = why or f"{left[-8:]}{sign}{m}{right[:20]}".strip()
        else:
            if why:
                return why
    return ""


_EITHER_WAY = re.compile(  # as true of the one as of the other
    r"^(?:m[ae]t|meet|marr|fight|fought|argu|talk|spok|speak|split|shar|toget|frien|partn|broth"
    r"|siste|cous|date|dating|hug|kiss|versu|same|like|relat|neigh|join|play|work wit)"
)


def _crossed(told: str, own: Sequence[str]) -> str:
    """The message that has the report's words in the same order with two names or two amounts
    in each other's place."""
    marked, amounts = amounts_in(told)
    names = {m[0].casefold() for m in re.finditer(r"\b[A-Z][a-z]+\b|\b[A-Z]{3,}\b", told)}
    if re.search(r"\bby\b", told) or _SAID_SO.search(told):
        return ""

    def row(text: str, values: Sequence[tuple[float, str]]) -> list[tuple[str, str]]:
        """The names, amounts and words of weight, in order."""
        out, it = [], iter(values)
        for m in re.finditer(r"\0|[^\W\d_]+(?:'[a-z]+)?", text):
            w = m[0].casefold()
            if w == "\0":
                out.append(("n", str(next(it)[0])))
            elif w in names:
                out.append(("name", w))
            elif w.replace("'", "") not in cs._EMPTY:
                out.append(("w", cs._stem(m[0])))
        return out

    mine = row(marked, amounts)
    for text in own:
        for whole in re.split(r"[.!?\n]+", text) if len(own) == 1 else ():
            theirs = row(*amounts_in(whole))
            if re.search(r"\bby\b", whole) or cs._NO.search(whole):
                continue
            for kind in ("name", "n"):
                a, b = [[x for k, x in r if k == kind] for r in (mine, theirs)]
                if len(a) != 2 or a[0] == a[1] or a != b[::-1]:
                    continue
                if [x if k != kind else "" for k, x in mine] != [
                    x if k != kind else "" for k, x in theirs
                ]:
                    continue
                at = [i for i, (k, _) in enumerate(mine) if k == kind]
                between = [x for k, x in mine[at[0] + 1 : at[1]] if k != kind]
                if between and not any(map(_EITHER_WAY.match, between)):
                    return " ".join(whole.split())
    return ""


_TELLS_TO = re.compile(r"t(?:old|ell)|ask|instruct|direct|order|urg|remind|begg|request", re.I)


def _writer_does_it(told: str, own: Sequence[str]) -> str:
    """The message whose writer says they will do what the claim says they asked for."""
    m = re.match(r"\W*to (?P<v>[a-z]{3,})\b", told)
    if not m:
        return ""
    verb, found = cs._stem(m["v"]), ""
    for text in own:
        for w in re.finditer(r"[^\W\d_]+", text):
            if cs._stem(w[0]) != verb:
                continue
            if not re.search(r"(?:^|[^\w'])(?:i'?ll|i will|i'?m gonna|i'?m going to|i can) $",
                             text[: w.start()], re.I):  # fmt: skip
                return ""
            found = found or text
    return " ".join(found.split())


_WHO = re.compile(r"\b(?:you|u|ur|your|yours|he|she|they|him|her|them|his|their)\b", re.I)
_TURNS = re.compile(r"\?|\b(?:or|if|unless|maybe|instead|but|less|more|short|than|of)\b", re.I)


def says_the_same_number(told: str, texts: Sequence[str]) -> bool:
    """Whether one message states what a report states, "I have 24 boxes" for "that he had two
    dozen boxes": the same single number, nothing said of it, the same words of weight in the same
    order, and nobody named beside the writer that the report could have turned round."""
    if len(texts) != 1:
        return False
    own, theirs = (numbers_of(cs._plain(x)) for x in (told, texts[0]))
    if len(own) != 1 or len(theirs) != 1 or own[0][0] != theirs[0][0]:
        return False
    if own[0][1] and theirs[0][1] and own[0][1] != theirs[0][1]:
        return False
    if number_changed(own[0], texts) or _other_terms(told, texts) or _terms(
        *own[0][2:]
    ) != _terms(*theirs[0][2:]):  # fmt: skip
        return False
    if any(x.search(texts[0]) for x in (cs._NO, _TURNS, _UNDONE, _WHO)) or cs._NO.search(told):
        return False
    a, b = ([s for s, _ in _stems(amounts_in(x)[0])] for x in (told, texts[0]))
    return bool(a) and a == b


def problem(t: _Report, own: Sequence[str]) -> str:
    """Why a report is not what its writer's messages say, or ""."""
    if found := _undone(t.text, t.asked, own):
        return f"the message it cites leaves that undone or only supposes it: {found[:60]!r}"
    if found := _other_terms(t.text, own):
        return f"the message it cites says {found!r} there"
    if found := _crossed(t.text, own):
        return f"the message it cites has the two the other way round: {found[:60]!r}"
    if t.asked and _TELLS_TO.match(t.verb) and (found := _writer_does_it(t.text, own)):
        return f"in the message it cites the writer says they will do it: {found[:60]!r}"
    return ""
