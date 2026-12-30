from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache

from core.claims import written
from core.claims.whole.dates import _MONTH, Day, same_day
from core.claims.whole.words import fold


@dataclass(frozen=True)
class Who:
    """A person, a phone, a number or an account that a text names."""

    s: int
    e: int
    name: str
    kind: str  # who, phone, number, account


def same(a: Day | Who, b: Day | Who) -> bool:
    if isinstance(a, Day) or isinstance(b, Day):
        return isinstance(a, Day) and isinstance(b, Day) and same_day(a, b)
    return same_name(a.name, b.name)


_ZONE = re.compile(
    r"(?:[ECMPAH][SD]T|UTC|GMT|BST|CES?T|Zulu|(?:Eastern|Central|Mountain|Pacific)(?:\s+(?:(?:Standard|Daylight)\s+)?Time)?)"
)


_TELEPHONE = re.compile(
    r"(?<![\w.:/@$-])(?:\+\d{1,2}[-.\s]?|\d[-.\s])?(?:\(\d{3}\)\s?|\d{3}[-.\s]?)?\d{3}[-.\s]?\d{4}(?![\w@-]|[.:,/]\d)"
)


_ACCOUNT = re.compile(
    r"(?<![\w@.$/-])(?:[\w.+-]+@[\w-]+(?:\.[\w-]+)+|@[\w.]*\w|\$[A-Za-z][\w-]*\w|[A-Za-z][\w.]*_\w+"
    r"|(?=[\w.]*\d)(?=[\w.]*[A-Za-z])(?!\d+(?:st|nd|rd|th|[ap]m|hrs?|hours|mins?|secs?|[a-z]|[gmk]b|mg|kg|mph)\b|[A-Za-z]+\.\d{1,2}\b)[\w.]{3,}\w)",
    re.I,
)


_TITLE_WORD = (
    r"(?:Mr|Mrs|Ms|Miss|Dr|Det|Detective|Officer|Ofc|Ofcr|Sgt|Sergeant|Lt|Lieutenant|Capt|Captain|Cpl|Corporal|Deputy|Dep|Trooper|Agent|SA|TFO"
    r"|Inspector|Insp|Investigator|Inv|Analyst|Examiner|Technician|Marshal|Judge|Magistrate|Attorney|Defendant|Complainant|Victim|Accused|Suspect|Subject|Witness|Affiant)"
)


_NOT_A_NAME = re.compile(
    rf"(?:{_MONTH}|(?:Mon|Tues|Wednes|Thurs|Fri|Satur|Sun)day|{written.APP_NAMES}|{_ZONE.pattern}|{_TITLE_WORD}s?)\.?",
    re.I,
)


def _seven(number: str) -> str:
    return re.sub(r"\D", "", number)[-7:]


def _name_words(name: str) -> set[str]:
    words = {
        re.sub(r"'s?$", "", w)
        for w in re.findall(r"[^\W_]+(?:[.'-][^\W_]+)*'?", fold(name).lower())
    }
    return {
        w
        for w in words
        if w
        and not _NOT_A_NAME.fullmatch(w)
        and w not in ("the", "a", "an", "of", "his", "her", "s")
    }


@lru_cache(maxsize=50_000)
def same_name(a: str, b: str) -> bool:
    """Two readers mean the same person, phone, number or account."""
    for what in (
        lambda x: {_seven(m[0]) for m in _TELEPHONE.finditer(x)},
        lambda x: {k for *_, k in written.labels(x)},
        lambda x: {m[0].lower().strip("@$") for m in _ACCOUNT.finditer(x)},
    ):
        mine, his = what(a), what(b)
        if mine and his:
            return bool(mine & his)
    mine, his = _name_words(a), _name_words(b)
    return bool(mine) and bool(his) and (mine <= his or his <= mine)
