"""Faults planted in what the claim search shows and in what an examiner decided on it, one at a
time, each named in plain words: a part marked shown that the answer leaves open, another record,
another count, a changed quote, another decider, a table row missing.

For plant_faults.py, on a case where the claim search ran. To plant one more kind, write a function
that takes a page and gives it back with one fault in it and what was done, or None where the page
has no place for it, and add it to PLANTERS. Imports nothing from core/ or ui/, and nothing of what
reads these pages (read_search.py).
"""

from __future__ import annotations

import random
import re
from collections.abc import Callable

type Planted = tuple[str, str] | None
type Planter = Callable[[str, random.Random], Planted]

# where the claim's page and the report say it
_CARD = re.compile(r"<section class='agent' id='claim-search'>.*?</section>", re.S)
_TABLE = re.compile(
    r"<h4>The parts of the claim this verdict rests on</h4><table>.*?</table>", re.S
)
_PART = re.compile(r"<li id='claim-part-\d+'>.*?(?=<li id='claim-part-|</ol>)", re.S)
_ROW = re.compile(r"<tr>(?:(?!</?tr>).)*<td.*?</tr>", re.S)
FINDINGS = (
    "The AI did not settle this from these files",
    "The AI reads this as shown",
    "The AI reads this as different",
)
SAYS = (
    "The records show this",
    "The records say something else",
    "The records do not settle this",
)

STOPPED = (
    "<p class='warn'><strong>This answer no longer counts.</strong> The claim or a record it cites"
    " changed since, or code's checks now refuse it. The next audit searches again.</p>"
)


def _in(
    box: re.Pattern[str], find: str, put: Callable[[re.Match[str], random.Random], str | None]
) -> Planter:
    """One place `find` matches inside a box of the page, given other words."""

    def plant(text: str, rng: random.Random) -> Planted:
        found = [
            (b.start() + m.start(), b.start() + m.end(), m)
            for b in box.finditer(text)
            for m in re.finditer(find, b[0], re.S)
        ]
        rng.shuffle(found)
        for start, end, m in found:
            new = put(m, rng)
            if new is not None and new != m[0]:
                was, now = (re.sub(r"<[^>]+>|\s+", " ", x)[:70] for x in (m[0], new))
                return text[:start] + new + text[end:], f"{was!r} -> {now!r}"
        return None

    return plant


def _up(number: str) -> str:
    return str(int(number.replace(",", "")) + 1)


def _letter(words: str, rng: random.Random) -> str | None:
    """Some words with one letter changed, outside any mark-up of theirs."""
    at = [
        i
        for m in re.finditer(r"(?<![&\w])[A-Za-z]{4,}(?![\w;])", re.sub(r"<[^>]*>", _blank, words))
        for i in range(m.start(), m.end())
    ]
    if not at:
        return None
    i = rng.choice(at)
    new = chr((ord(words[i].lower()) - 96) % 26 + 97)
    return words[:i] + (new.upper() if words[i].isupper() else new) + words[i + 1 :]


def _blank(m: re.Match[str]) -> str:
    return " " * len(m[0])


def _other_record(text: str, rng: random.Random) -> Planted:
    """A row of a part's records that shows another record of the page's, in its place."""
    rows = [
        (b.start() + m.start(), b.start() + m.end(), m[0])
        for b in _CARD.finditer(text)
        for m in _ROW.finditer(b[0])
    ]
    rng.shuffle(rows)
    for start, end, row in rows:
        what = _cell(row, "what") + _cell(row, "src")
        others = [r for *_, r in rows if _cell(r, "what") + _cell(r, "src") != what]
        if others:
            new = rng.choice(others)
            return text[:start] + new + text[end:], f"{_plain(row)!r} -> {_plain(new)!r}"
    return None


def _cell(row: str, name: str) -> str:
    m = re.search(rf"<td class='{name}'>(.*?)</td>", row, re.S)
    return m[1] if m else ""


def _plain(x: str) -> str:
    return " ".join(re.sub(r"<[^>]+>", " ", x).split())[:70]


def _other(of: tuple[str, ...]) -> Callable[[re.Match[str], random.Random], str]:
    return lambda m, rng: rng.choice([x for x in of if x != m[0]])


def _shown_instead(m: re.Match[str], rng: random.Random) -> str:
    return "The AI reads this as shown"


def _gone(m: re.Match[str], rng: random.Random) -> str:
    return ""


def _twice(m: re.Match[str], rng: random.Random) -> str:
    return m[0] + "<p>The phone was on the network all day.</p>"


def _someone(m: re.Match[str], rng: random.Random) -> str:
    return f"{m[1]}Alex Moran"


def _in_words(k: int) -> Callable[[re.Match[str], random.Random], str | None]:
    """One letter changed in the k-th group."""

    def put(m: re.Match[str], rng: random.Random) -> str | None:
        new = _letter(m[k], rng)
        return None if new is None else m[0].replace(m[k], new, 1)

    return put


def _counted(m: re.Match[str], rng: random.Random) -> str:
    return _up(m[1]) + m[0][len(m[1]) :]


CLAIM: dict[str, Planter] = {
    "claim search: an open part marked shown": _in(_CARD, FINDINGS[0], _shown_instead),
    "claim search: a part's finding changed": _in(_CARD, "|".join(FINDINGS), _other(FINDINGS)),
    "claim search: a part's words changed": _in(_CARD, r"<h3>(.*?)</h3>", _in_words(1)),
    "claim search: the AI's reason changed": _in(
        _PART, r"(?:</strong> |<p>The AI&#x27;s reason: )([^<]{12,})", _in_words(1)
    ),
    "claim search: a quoted word changed": _in(
        _CARD, r"&ldquo;<span class=\"q\">([^<]+)</span>&rdquo;", _in_words(1)
    ),
    "claim search: another record shown": _other_record,
    "claim search: a record's words changed": _in(
        _CARD, r"<td class='what'><span class=\"q\">([^<]+)</span>", _in_words(1)
    ),
    "claim search: a record left out": _in(_CARD, _ROW.pattern, _gone),
    "claim search: a part left out": _in(_CARD, _PART.pattern, _gone),
    "claim search: a count changed": _in(_CARD, r"(\d[\d,]*) (?:found|search(?:es)?)\b", _counted),
    "claim search: a search left out": _in(
        re.compile(r"<summary>What was searched.*?<p>The files", re.S), r"<li>.*?</li>", _gone
    ),
    "claim search: a word looked for changed": _in(
        re.compile(r"<summary>What was searched.*?<p>The files", re.S),
        r"<li>(.*?)</li>",
        _in_words(1),
    ),
    "claim search: what a file holds changed": _in(
        re.compile(r"The files searched\..*?</section>", re.S), r"</span>: ([^<]+)", _in_words(1)
    ),
    "claim search: a line of what a part waits for left out": _in(
        _CARD, r"<p><strong>Waits for (?:(?!</p>).)*</p>", _gone
    ),
    "claim search: a sentence nothing vouches for": _in(_CARD, r"</table>", _twice),
    "claim search: an answer that stands said to count no longer": _in(
        _CARD, r"<ol class='cs-parts'>", lambda m, rng: STOPPED + m[0]
    ),
    "decision: another name": _in(
        _CARD,
        r"((?:Accepted|Rejected|&rdquo;, decided|<strong>(?:Yes|No),) by )[^<.]+",
        _someone,
    ),
    "decision: another finding": _in(
        _CARD, rf"(?<=&ldquo;)(?:{'|'.join(SAYS)})(?=&rdquo;, decided)", _other(SAYS)
    ),
    "decision: rejected shown as accepted": _in(
        _CARD, r"<strong>Rejected(?= by )", lambda m, rng: "<strong>Accepted"
    ),
    "decision: its reason changed": _in(
        _CARD, r"<span class=\"said\">([^<]+)</span>", _in_words(1)
    ),
    "decision: left out": _in(
        _CARD,
        r"<p><strong>(?:Rejected|&ldquo;[^&]+&rdquo;, decided|Yes,|No,) by (?:(?!</p>).)*</p>",
        _gone,
    ),
}
REPORT: dict[str, Planter] = {
    "report: a row of the parts missing": _in(_TABLE, _ROW.pattern, _gone),
    "report: the table of parts missing": _in(_TABLE, r"^.*$", _gone),
    "report: a part's finding changed": _in(
        _TABLE,
        r"<td>(shown|differs)<br>",
        lambda m, rng: f"<td>{'differs' if m[1] == 'shown' else 'shown'}<br>",
    ),
    "report: a part's words changed": _in(
        _TABLE, r"<tr><td><span class=\"q\">([^<]+)</span>", _in_words(1)
    ),
    "report: a quote changed": _in(
        _TABLE, r"<blockquote><span class=\"q\">([^<]+)</span>", _in_words(1)
    ),
    "report: a record left out": _in(_TABLE, r"<div>(?:(?!</div>).)*, observed</div>", _gone),
    "report: another record named": _in(
        _TABLE,
        r"((?:msg|call|contact):[^<]*?)(\d+)(?=\D*</span>, observed)",
        lambda m, rng: m[1] + _up(m[2]),
    ),
    "report: a count changed": _in(_TABLE, r"(\d[\d,]*) found\b", _counted),
    "report: another decider": _in(
        _TABLE, r"(Expert (?:accepted|rejected|&#x27;s own finding, \w+): expert:)[^<:]+", _someone
    ),
    "report: a decision changed": _in(
        _TABLE, r"Expert accepted(?=: )", lambda m, rng: "No expert has decided it"
    ),
}
PLANTERS = CLAIM | REPORT
PAGES = dict.fromkeys(CLAIM, r"claim_.*") | dict.fromkeys(REPORT, r"report\.html")


def searched(page: str) -> bool:
    """Whether a page shows what the claim search found."""
    return _CARD.search(page) is not None
