from __future__ import annotations

import re
from functools import lru_cache

_ZERO = set("\u200b\u200c\u200d\u200e\u200f\u2060\ufeff\u00ad")


_DOUBLE, _SINGLE, _DASH = set('"“”„‟«»＂″'), set("'’‘ʼ′`´"), set("-‐‑‒–—−\x02")


@lru_cache(maxsize=50_000)
def folded(text: str) -> tuple[str, list[int]]:
    """The text with one form for each kind of quote mark, apostrophe, dash and white space, and
    where each character of it stands in the text."""
    out: list[str] = []
    at: list[int] = []
    for i, c in enumerate(text):
        if c in _ZERO:
            continue
        if c in _DOUBLE:
            c = '"'
        elif c in _SINGLE:
            c = "'"
        elif c in _DASH:
            c = "-"
        elif c.isspace() or c == "|":
            if out and out[-1] == " ":
                continue
            c = " "
        out.append(c)
        at.append(i)
    return "".join(out), at


@lru_cache(maxsize=50_000)
def fold(text: str) -> str:
    return folded(text)[0].strip()


def _whole(text: str, s: int, e: int) -> tuple[int, int]:
    """The slice widened to whole words."""
    while 0 < s < len(text) and text[s - 1].isalnum() and text[s].isalnum():
        s -= 1
    while 0 < e < len(text) and text[e - 1].isalnum() and text[e].isalnum():
        e += 1
    return s, e


def locate(words: str, text: str) -> tuple[int, int] | None:
    """Where the words stand in the text, quote marks, dashes, white space and case aside."""
    w = fold(words)
    f, at = folded(text)
    if not w or not f:
        return None
    if re.search(r"\.\.\.|…", w):
        ends = [x.strip() for x in re.split(r"\.\.\.|…", w) if x.strip()]
        if len(ends) > 1:
            a, b = locate(ends[0], text), locate(ends[-1], text)
            return (a[0], b[1]) if a and b and a[0] < b[1] <= a[0] + 700 else None
    for cand in dict.fromkeys((w, w.strip(" \"'.,;:"), w.strip(" \"'.,;:()[]"))):
        if len(cand) < 1:
            continue
        pat = r"\s+".join(re.escape(t).replace(r"\-", r"-?\s?") for t in cand.split())
        for flags in (0, re.IGNORECASE):
            m = re.search(rf"(?<!\w){pat}(?!\w)", f, flags) or re.search(pat, f, flags)
            if m and m.end() > m.start():
                return _whole(text, at[m.start()], at[m.end() - 1] + 1)
    return None


_HEIGHT = re.compile(
    r"(?<!\d)[4-7]'\s?(?:1[01]|\d)(?!\d)(?:\"|'')?"
)  # 5'6": its inch mark opens no quote


def _pairs(f: str) -> list[tuple[int, int]]:
    """Where a folded text quotes. The end of an entry can cut a quotation in two: then a first
    mark that closes ends one that began before the text, and a last mark that opens begins one
    that goes on after it."""
    f = _HEIGHT.sub(lambda m: "_" * len(m[0]), f)
    at = [m.start() for m in re.finditer('"', f)]
    if not at:
        return []
    closes = (
        at[0] > 0
        and not f[at[0] - 1].isspace()
        and f[at[0] - 1] not in "(["
        and re.match(r'"(?:[\s.,;:!?)\]]|$)', f[at[0] :]) is not None
    )
    opens = f[at[-1] + 1 : at[-1] + 2].strip() != "" and (
        at[-1] == 0 or f[at[-1] - 1].isspace() or f[at[-1] - 1] in "([-"
    )
    if (len(at) - closes - opens) % 2 or len(at) < closes + opens:
        closes = opens = False
    inner = at[1 if closes else 0 : len(at) - 1 if opens else len(at)]
    return [
        *([(0, at[0] + 1)] if closes else []),
        *((a, b + 1) for a, b in zip(inner[::2], inner[1::2], strict=False)),
        *([(at[-1], len(f))] if opens else []),
    ]


@lru_cache(maxsize=50_000)
def _quoted_spans(text: str) -> list[tuple[int, int]]:
    f, at = folded(text)
    return [(at[a], at[b - 1] + 1) for a, b in _pairs(f)]
