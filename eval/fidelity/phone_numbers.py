"""Whether two ids may be one phone number, however each is written.

A number may lack its country's or its area's code, have a trunk 0, an exit code, an extension or
words around it, or be typed with letters for digits. Its last seven digits stay. So two ids may be
one number where the last seven of a number in one stand anywhere in the other, unless both are
whole and differ. Nothing read here says that two ids ARE one.

Read-only, and imports nothing from Mabillon, like the tracer.
"""

from __future__ import annotations

import re
import unicodedata
from functools import lru_cache
from typing import NamedTuple

LOCAL, WHOLE, SHORT = 7, 10, 6  # digits of a local number, of one with its area, of the shortest
_NO_NUMBER = ("@g.us", "@broadcast", "@newsletter", "@lid")
_KEYS = {
    x: str(n) for n, on in enumerate("ABC DEF GHI JKL MNO PQRS TUV WXYZ".split(), 2) for x in on
}


class Written(NamedTuple):
    ends: frozenset[str]  # the last seven digits of each number it may write, or all of six
    cut: frozenset[str]  # and of one written as another's end ("555-0102/03")
    lines: tuple[str, ...]  # its digits in one line, and with letters read as digits
    american: str  # the ten digits, where it is one North American number and nothing else
    abroad: str  # the digits, where it is one number with its country's code


def _digits(text: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKC", text) if c in "0123456789")


@lru_cache(maxsize=65536)
def written(ident: str) -> Written:
    shown = (c for c in ident if unicodedata.category(c) != "Cf")
    x = unicodedata.normalize("NFKC", "".join(shown)).strip()
    if x.casefold().endswith(_NO_NUMBER):
        x = ""
    named = re.sub(r"@[^\d]*$", "", x)
    chat = re.fullmatch(r"(\d+)(?:[.:]\d+)*@(?:s\.whatsapp\.net|c\.us)", x, re.IGNORECASE)
    plus = re.fullmatch(r"(?:(?:tel|sms):)?(\+[\d\s().\-]+)", x, re.IGNORECASE)
    one = chat[1] if chat else plus[1] if plus else named
    all_of = _digits(one)
    american = all_of[1:] if len(all_of) == 11 and all_of[0] == "1" else all_of
    if re.search(r"[^\W_]", re.sub(r"\d", "", one)) or not re.fullmatch(
        r"(?:[2-9]\d\d){2}\d{4}", american
    ):
        american = ""
    if american and not re.fullmatch(r"\D*(?:1\D*)?\d{3}\D*\d{3}\D*\d{4}\D*", one):
        american = ""
    abroad = all_of if (chat or plus) and LOCAL < len(all_of) <= 15 else ""
    if abroad[:1] in ("0", "1") and not american:
        abroad = ""

    numbers, cut, line = {abroad}, set(), ""
    breaks: list[str] = []  # the seven digits in front of each of the last breaks
    for run in re.split(r"[^\W\d_]+", x):
        groups = re.findall(r"\d+", run)
        for k, group in enumerate(groups, 1):
            if len(group) < LOCAL:  # "555-0102/03"
                cut |= {b[: -len(group)] + group for b in breaks[-8:]}
            line += group
            if len(line) >= LOCAL:
                breaks.append(line[-LOCAL:])
            front, rest = "".join(groups[:k]), "".join(groups[k:])
            if not rest or len(front) >= WHOLE and len(rest) >= LOCAL:
                numbers.add(front)
        numbers.add(line)
    ends = {n[-LOCAL:] for n in (x.lstrip("0")[-WHOLE:] for x in numbers) if len(n) >= SHORT}
    lines = [line]
    if len(line) >= 3 and re.search(r"[A-Za-z]", named):
        lines.append(_digits(re.sub("[Il]", "1", re.sub("[Oo]", "0", named))))
        lines.append(_digits("".join(_KEYS.get(c, c) for c in named.upper())))
    return Written(frozenset(ends), frozenset(cut), tuple(lines), american, abroad)


def may_be_one(a: str, b: str) -> bool:
    """Whether two ids may write one phone number."""
    x, y = written(a), written(b)
    if x.american and y.american:
        return x.american == y.american
    if x.abroad and y.abroad and x.abroad[-LOCAL:] == y.abroad[-LOCAL:]:
        short, long = sorted((x.abroad, y.abroad), key=len)
        if short == long or re.fullmatch(r"55\d\d9\d{8}", long) and long[:4] + long[5:] == short:
            return True
        country = short[:2] == long[:2] or short[0] == long[0] == "7"
        return country and len(short) != len(long)
    return _holds(x, y) or _holds(y, x)


def _holds(a: Written, b: Written) -> bool:
    return any(
        any(n in line for line in b.lines)
        if len(n) == LOCAL
        else any(e.endswith(n) for e in b.ends)
        for n in a.ends | a.cut
    )
