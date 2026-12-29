"""Why a claim was not tested: the sentence the audit logged, held to the case's own rows.

The page and the report print it as logged (read_claim.py, read_report.py). It opens in one of two
ways. "Could not set up what to check" is untrue of a claim whose typed words were searched and do
not fit, since a call may hold them: that claim must say so, with the calls and the messages, and
each call must be a call of the case and each message one that holds words the claim quotes.

Part of the citation tracer; imports nothing from core/ or ui/ on purpose.
"""

from __future__ import annotations

import re
import sqlite3
import unicodedata

NOT_SET_UP = (
    "Not tested: Mabillon could not set up what to check for this claim, so no record was searched"
    " and the claim stays unproven."
)
MAYBE_SPOKEN = (
    "Not tested: the typed words Mabillon found do not fit this claim, but the words may have been"
    " said on a call, and a call log does not show what was said on it. So the claim stays"
    " unproven."
)
WHY = "Refused: "
_CALLED = "the words may have been said on a call"
# ids, which may hold spaces ("call:item2:Call Log!3")
_SOME = r"(?P<{0}>.+?)(?: and (?P<{0}_more>\d+) more)?"
_REASON = re.compile(
    rf"{_CALLED} the log holds that was, or may have been, in that time"
    rf" \({_SOME.format('calls')}\), and the typed words found \({_SOME.format('typed')}\) do not"
    r" fit the claim; the claim stays unproven(?=; |\.$| \(and \d+ more\)\.$)"
)
_NAMED = 3  # records the reason names before it counts the rest
# in double marks, or in single ones, where an apostrophe inside a word closes nothing
_QUOTED = re.compile(
    "[\"“”«»„]([^\"“”«»„]+)[\"“”«»„]|(?<!\\w)['‘‚‹]((?:[^'’›]|['’](?=\\w))+)['’›](?!\\w)"
)


def lead(logged: str) -> str:
    """The sentence a logged reason opens with, as the claim's page shows it."""
    return logged.partition(f" {WHY}")[0]


def _letters(text: str) -> str:
    """The letters and digits alone: how close a quote must be is the quote check's to say."""
    return "".join(x for x in unicodedata.normalize("NFKC", text).casefold() if x.isalnum())


def untrue(c: sqlite3.Connection, claim: str, logged: str) -> list[str]:
    """What is wrong with the sentence logged for this claim."""
    head, _, why = logged.partition(f" {WHY}")
    if head not in (NOT_SET_UP, MAYBE_SPOKEN):
        return [f"opens in words the tracer does not know: {head[:80]}"]
    if (head == MAYBE_SPOKEN) != why.startswith(_CALLED):
        return ["its first sentence and its reason do not say the same"]
    if head == NOT_SET_UP:
        return ["the reason that a call may hold the words is not first"] if _CALLED in why else []
    m = _REASON.match(why)
    if m is None:
        return ["gives the calls and the words found in a form the tracer does not know"]
    bad: list[str] = []
    for part in ("calls", "typed"):
        ids = m[part].split(", ")
        if len(set(ids)) != len(ids) or (len(ids) != _NAMED if m[f"{part}_more"] else len(ids) > 3):
            bad.append(f"names {len(ids)} records before it counts the rest")
    calls = "SELECT 1 FROM calls WHERE id = ?"
    bad += [
        f"{x} is no call of this case"
        for x in m["calls"].split(", ")
        if c.execute(calls, (x,)).fetchone() is None
    ]
    quotes = [q for a, b in _QUOTED.findall(claim) if (q := _letters(a or b))]
    for x in m["typed"].split(", "):
        row = c.execute("SELECT body FROM messages WHERE id = ?", (x,)).fetchone()
        if row is None:
            bad.append(f"{x} is no message of this case")
        elif not any(q in _letters(row[0] or "") for q in quotes):
            bad.append(f"{x} holds none of the words the claim quotes")
    return bad
