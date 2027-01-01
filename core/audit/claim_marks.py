"""Where a claim's quotes begin and end, and whether a record holds the words of one.

Two readings the checks on an answer share:

- `even`: a quote in single marks, angle marks or low marks is written with double ones, so that
  every check reads 'bring the lamp' as it reads "bring the lamp". No character moves.
- `holds`: a record has the words of a quote, whatever the marks between them, and the quote does
  not cut a number of the record short: "meet me at 5" is not in "meet me at 5:30", "bring 1" not
  in "bring 1,500", "$1" not in "$1.5k". What one number is, core/restore/match.py says, for the
  exhibits and for the claim search alike.
"""

from __future__ import annotations

import re
import unicodedata

from core.audit import claim_answer as ca
from core.restore import match

_PAIRS = {"«": "»", "‹": "›", "„": "“”", "‚": "‘’", "「": "」", "『": "』"}
_SINGLE = {"'": "'’", "‘": "’'", "`": "'`´’", "´": "´'’"}
# an apostrophe for letters or figures left out opens no quote of its own: "'em", "the '98 Civic"
_LEFT_OUT = re.compile(
    r"['‘’](?:\d\ds?|em|er|im|til|till|cause|cuz|coz|bout|round|tis|twas|cept|nuff|sup|n)\b", re.I
)
# behind a word, an apostrophe before the next word may be that word's own: "the drivers' lot",
# "we goin' there"; not when what follows starts a new phrase
_ITS_OWN = re.compile(r"(?:[sxz]|\w\win|\bo|\bol|\ban)$", re.I)
_GOES_ON = re.compile(
    r" (?!(?:to|from|on|at|in|and|or|but|by|via|over|about|with|when|while|after|before|as|is|was"
    r"|then|that|which|for|the|an?|he|she|his|her|they|who|where|meaning|because|so|if|not)\b)"
    r"[^\W\d_]",
    re.I,
)


def _opens(s: str, i: int) -> bool:
    """Whether a single mark stands where a quote may open: before a word and behind none."""
    behind = i > 0 and (s[i - 1].isalnum() or s[i - 1] == "_")
    return s[i] in _SINGLE and not behind and i + 1 < len(s) and not s[i + 1].isspace()


def _closes(s: str, i: int) -> int:
    """Where the quote that opens at a single mark closes, or -1. The last mark that can only be
    its end is, before another quote opens; one that may be a word's own apostrophe is only when
    there is no other."""
    sure = maybe = -1
    for k in range(i + 2, len(s)):
        if _opens(s, k) and (s[k + 1].isalnum() or s[k - 1].isspace()):
            if max(sure, maybe) > 0 or not _LEFT_OUT.match(s, k):
                break
            continue
        if s[k] not in _SINGLE[s[i]] or s[k - 1].isspace() or s[k + 1 : k + 2].isalnum():
            continue
        if _ITS_OWN.search(s, i + 1, k) and _GOES_ON.match(s, k + 1):
            maybe = k
        else:
            sure = k
    return sure if sure > 0 or _LEFT_OUT.match(s, i) else maybe


def even(s: str) -> str:
    """The text with each quote in double marks, every character in its place. A quote inside
    another stays a part of it, in single marks."""
    out, i = list(s), 0
    while i < len(s):
        end = -1
        if s[i] in '"“':  # as every check reads such a quote
            if m := ca._QUOTED.match(s, i):  # its two marks told apart, for a check that starts
                out[i], out[m.end() - 1] = "“", "”"  # its reading between two quotes
            i = m.end() if m else i + 1
            continue
        if s[i] in _PAIRS:
            end = next((k for k in range(i + 1, len(s)) if s[k] in _PAIRS[s[i]]), -1)
        elif _opens(s, i) and not re.match(r"['‘’]n['’]", s[i : i + 3], re.I):  # "rock 'n' roll"
            end = _closes(s, i)
        if end > 0:
            out[i], out[end] = "“", "”"
            out[i + 1 : end] = ["'" if c in '"“”' else c for c in s[i + 1 : end]]
            i = end
        i += 1
    return "".join(out)


def _placed(text: str) -> tuple[str, list[int]]:
    """The words of a text with one space around each, as claim_answer._words has them, and where
    each character of that came from."""
    out, at = [" "], [0]
    for i, ch in enumerate(re.sub(r"\\[nrt]", "  ", text)):
        for c in unicodedata.normalize("NFKC", ch).casefold():
            if c in "'’‘":
                continue
            if c.isalnum():
                out.append(c)
                at.append(i)
            elif out[-1] != " ":
                out.append(" ")
                at.append(i)
    if out[-1] != " ":
        out.append(" ")
        at.append(len(text))
    return "".join(out), at


def _symbols(s: str) -> set[str]:
    return {c for c in s if unicodedata.category(c) == "Sc"}


_BETWEEN = re.compile(r"(?<=\d)\s?([.,:/\u2010-\u2015\u2212-])\s?(?=\d)")


def _marks(s: str) -> list[bool]:
    """For each mark between two figures, whether it parts them: "5-6" and "1/2", not "5.6"."""
    return [m[1] not in ".,:" for m in _BETWEEN.finditer(s)]


def _whole(text: str, quote: str, a: int, b: int) -> bool:
    """Whether the words of a quote at a place in a text are what the quote says: they cut no
    number there, and no amount has another symbol or another mark inside it."""
    first, last = (
        m.start() if m else 0 for m in (re.search(r"\w", quote), re.search(r"\w\W*$", quote))
    )
    front, back = quote[:first], quote[last + 1 :]
    while a > 0 and text[a - 1] in front and not text[a - 1].isspace():
        a -= 1
    while b < len(text) and text[b] in back and not text[b].isspace():
        b += 1
    x, y = next(((x, y) for x, y in match.texts_of(text) if x <= a < y), (0, len(text)))
    if match.cuts_short(text[x:y], a - x, min(b, y) - x):
        return False
    here = text[a:b]
    mine, its = _symbols(quote), _symbols(here)
    if mine - its and its - mine:
        return False
    said, held = _marks(quote), _marks(here)
    return len(said) != len(held) or said == held


def holds(text: str, quote: str) -> bool:
    """Whether a text has the words of a quote in a row and cuts no number of its own for it."""
    words = f" {ca._words(quote)} "
    if words not in f" {ca._words(text)} ":
        return False
    if not any(c.isnumeric() for c in quote):
        return True
    flat, at = _placed(text)
    i, seen = flat.find(words), False
    while i >= 0:
        seen = True
        a, b = i + 1, i + len(words) - 1
        split = at[b - 1] == at[b] or a > 1 and at[a - 1] == at[a]  # half of one sign, "½"
        if not split and _whole(text, quote, at[a], at[b - 1] + 1):
            return True
        i = flat.find(words, i + 1)
    return not seen  # its words stand there in a form this reading does not follow


def whole_at(text: str, quote: str, a: int, b: int) -> bool:
    """`holds` for one place in the words of a text, as claim_answer._words has them."""
    if not re.search(r"\d", quote):
        return True
    flat, at = _placed(text)
    if flat[1:] != ca._words(text) + " ":
        return True  # words this reading does not follow
    return _whole(text, quote, at[a + 1], at[b - 1] + 1)


def only_cut(text: str, quote: str) -> bool:
    """Whether a text has the words of a quote, and only by cutting a number of its own short."""
    return f" {ca._words(quote)} " in f" {ca._words(text)} " and not holds(text, quote)
