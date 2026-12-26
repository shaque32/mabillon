"""Which phone and which number a claim names, against the records a part cites.

A person may have several numbers and a call may stand on one phone or on two. "From the number
ending in 0144" is shown only by a record with that number on that side, and "both phones logged
it" only by one on each.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence
from typing import Any

from core.audit.claim_counts import IN_FILE, Counter

_ENDING = re.compile(
    r"\b(?:end(?:ing|s|ed)?|last four digits(?: (?:of|were|are))?)(?: (?:in|with|on))?"
    r" (?P<d>\d{3,4})(?![\d:/-])"
    r"|(?<![\d:/$.-])(?P<e>\d{4}) (?:phone|number|line|cell|account)\b",
    re.I,
)
_LOGGED = (
    r"(?:logged|log|records?|recorded|shows?|showed|lists?|listed|holds?|held|registered|contain\w*"
    r"|reflect\w*|store[sd]?)"
)
_BOTH_FILES = re.compile(
    r"\b(?:both|the two|each of the(?: two)?|each)(?: of the)? (?:\w+ )?"
    r"(?:(?:tele|cell)?phones?|devices?|handsets?|(?:call )?logs?|extractions?|reports?)'?"
    rf" (?:\w+ )?{_LOGGED}\b"
    r"|\b(?:on|in) both (?:\w+ )?(?:(?:tele|cell)?phones|devices|handsets|logs)\b"
    r"|\b(?:logs|records|extractions|reports|histories) (?:of|from|on|for) both\b",
    re.I,
)
# "found on the TARGET PHONE and on QUILL's phone"
_A_PHONE = r"(?:(?:tele|cell)?phone|device|handset|item \d+)\b"
_AND_ON = re.compile(
    r"\b(?:found|present|appears?|appeared|located|stands?|stored|held) (?:both )?(?:on|in)"
    rf" [^.,;]{{0,40}}?{_A_PHONE},? and (?:also )?(?:on|in) [^.,;]{{0,40}}?{_A_PHONE}",
    re.I,
)
# "from his second number", "from two different phones"
_MORE_NUMBERS = re.compile(
    r"\b(?:from|using|with|on|by|via|through|over)"
    r" (?:both(?: of)?(?: (?:his|her|their|the))?|two(?: of (?:his|her|their))?|(?:a|his|her|their)"
    r" (?:second|other)|another)(?: (?:different|separate|distinct))?"
    r" (?:telephone |phone |cell )?(?:numbers?|phones?|lines?|accounts?|handsets?)\b",
    re.I,
)
_FROM = re.compile(r"\b(?:from|using|by|through) (?:[\w'’()-]+ ){0,6}$", re.I)
_TO = re.compile(r"\bto (?:[\w'’()-]+ ){0,6}$", re.I)
_FILE_OF = re.compile(
    r"\b(?:log|logs|records?|report|history|extraction|download|data)\b[^.,;]*$", re.I
)

_CHAT_WITH = re.compile(  # with names as Counter.marked writes them
    r"(?:\x02(?P<whose>[^\x03]*)\x03(?:'s?)? (?:[\w-]+ ){0,3}?)?"
    r"\b(?:chats?|threads?|conversations?|correspondence|messages|texts|calls) with (?:the )?$",
    re.I,
)


def other_phone(counter: Counter, said: str, rows: Sequence[Any]) -> str:
    """Why the records a part cites are not of the phone or the number it names, or "". `said` is
    the part without its quotes, days and times."""
    search = counter.search
    named, said = said, search.without_names(said)
    for m in _ENDING.finditer(said):
        d = m["d"] or m["e"]
        before = said[max(0, m.start() - 60) : m.start()]
        before = re.sub(r"[^\w'’() -]", "|", before)
        came, went = _FROM.search(before), _TO.search(before)
        if _FILE_OF.search(before[: came.start()] if came else before):
            came = went = None
        if came and went:
            came, went = (came, None) if came.start() > went.start() else (None, went)
        if not any(_ends_in(counter, r, d, 0 if came else 1 if went else 2) for r in rows):
            side = " on that side" if came or went else ""
            return f"no record it cites has a number ending in {d}{side}"
    m = _BOTH_FILES.search(said) or _AND_ON.search(named)
    if m and len({r.device_id for r in rows}) < 2:
        return f"{m[0]!r}: every record it cites stands in the file of one phone"
    if m := _MORE_NUMBERS.search(said):
        far = {
            x for r in rows for x in (r.sides[1] if r.direction == "outgoing" else r.sides[:1]) if x
        }
        if not _BOTH_FILES.search(said) and len(far) < 2:
            return f"{m[0]!r}: the records it cites are with one number"
    on = _names_on(counter, rows)
    marked = counter.marked(named, on)
    for m in IN_FILE.finditer(marked):
        n = next(iter(re.findall(r"\x02([^\x03]*)\x03", m[0])), "")
        if re.match(r"\x02[^\x03]*\x03 ", m[0]) and (w := _CHAT_WITH.search(marked[: m.start()])):
            n = w["whose"] or ""  # "the TABLET's chat with QUILL shows": the file is the TABLET's
        if n in {a.casefold() for a in search.apps}:  # "Telegram recorded that ..."
            continue
        if n and not any(n in counter.sides(r)[2] | _users(counter, r) for r in rows):
            return f"no record it cites stands in the file of {n!r}"
    return ""


def _ends_in(counter: Counter, r: Any, digits: str, side: int) -> bool:
    """Whether a number with these last digits sent the record (0), got it (1) or is on it (2)."""
    search = counter.search
    first, others = r.sides
    if side < 2 and r.direction == "unknown":
        side = 2
    if first and search.a_notice(first) and re.search(rf"\d{digits}(?!\d)", r.text):
        return True  # the app's own notice says who did it
    others = (*others, search.chat_account(r))  # whom a sent message's chat is kept under
    accounts = [first] if side == 0 else [*others] if side == 1 else [first, *others]
    if any(a and search.holds_number(a, digits) for a in accounts):
        return True
    own = side == 2 or (side == 0) == (r.direction == "outgoing")
    return own and any(n.endswith(digits) for n in search.own_numbers({r.device_id}))


def _users(counter: Counter, r: Any) -> set[str]:
    return {n.casefold() for n in counter.search.users_of(r.device_id)}


def _names_on(counter: Counter, rows: Iterable[Any]) -> set[str]:
    return set().union(*(s | g | h for s, g, h, _ in (counter.sides(r) for r in rows)), set())
