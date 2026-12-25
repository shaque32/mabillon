"""What a part called "shown" may rest on when it says more than its records hold (who is on a
side of them is core/audit/claim_who.py).

Reach. A part may say more than its records hold: that a call was the first, the only one, that
somebody never wrote or always did. No record shows that. Only a search can, and only one that
would have found the others: over a period the claim itself names from end to end, in a file that
is a full extraction, with the app named. A part that rests on a search and says anything but what
was found, how many and when needs the same, whatever word it uses.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from typing import Any

from core.audit.record_search import RecordSearch

_ONE = (
    r"two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|fourteen|fifteen|sixteen"
    r"|seventeen|eighteen|nineteen|twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety"
)
_LONG = r"(?:seconds?|minutes?|hours?|days?|weeks?|months?|moments?)"

# ---------------------------------------------------------------- who

_PLAIN_CAPITALS = frozenset(
    "january february march april may june july august september october november december monday"
    " tuesday wednesday thursday friday saturday sunday mon tue tues wed thu thur thurs fri sat"
    " sun am pm est edt cst cdt mst mdt pst pdt et ct mt pt utc gmt eastern central mountain"
    " pacific time sms mms rcs imessage imessages i the a an on at in it its this that these those"
    " there then after before between from by to of and or as when while about around"
    " approximately less more just within during later earlier one two three four five six seven"
    " eight nine ten another item exhibit jpeg jpg png pdf gif url gps id no new year eve day"
    " christmas thanksgiving messages message text texts call calls records record".split()
)


def _words_of(s: str) -> list[str]:
    return re.findall(r"[^\W_]+", s.casefold())


def uncounted(search: RecordSearch, claim: str, rows: Iterable[Any]) -> list[str]:
    """The records of a count that leave a side blank, where the claim speaks of a person: whose
    they are is not in them. `claim` is without its quotes, in comparable letters."""
    blank = []
    for r in rows:
        first, others = r.sides
        if (not others if r.direction == "outgoing" else first is None) and (
            r.direction == "unknown" or not search.chat_account(r)
        ):
            blank.append(r)
    if not blank:
        return []
    own = set().union(*(search.held_by(r.id) for r in blank))
    others_named = any(
        re.search(rf"(?<![\w.@-]){re.escape(n)}(?![\w-]|\.\w)", claim)
        for n in search.known - own
        if len(n) > 1 and not set(_words_of(n)) <= _PLAIN_CAPITALS
    )
    return [r.id for r in blank] if others_named else []


# ---------------------------------------------------------------- reach

# Always more than any file can hold: a habit, or all of time.
_HABIT = re.compile(
    r"\b(?:ever|always|usual(?:ly)?|typical(?:ly)?|regular(?:ly)?|routine(?:ly)?|habitual(?:ly)?"
    r"|normal(?:ly)?|frequent(?:ly)?|often|rarely|seldom|constant(?:ly)?|continuous(?:ly)?"
    r"|continual(?:ly)?|consistent(?:ly)?|no longer|any ?more|for the first time|for the last time"
    r"|daily|nightly|weekly|monthly|every (?:day|night|week|morning|evening|month|time))\b",
    re.I,
)
_REACH = re.compile(
    r"\b(?:first|last|latest|earliest|newest|oldest|most recent(?:ly)?|final(?:ly)?|initial(?:ly)?"
    r"|original(?:ly)?|inaugural|maiden|debut|only|sole(?:ly)?|lone|exclusive(?:ly)?|unique(?:ly)?"
    r"|since|until|till|began|begun|begins?|beginning|start(?:ed|s|ing)?|commenced|commencing"
    r"|stopped|ceased|ended|resumed|continued|kept|new|newly|every|everyone|everything|all|most"
    r"|mostly|majority|entire(?:ly)?|whole|wholly|throughout|previously|hitherto"
    r"|no other|nobody|no one|nothing else|no further|no more|no earlier|no later|yet)\b",
    re.I,
)
_HEAD = r"(?:calls?|messages?|texts?|entry|entries|ones?|notices?|codes?|pictures?|images?|photos?)"
_HARMLESS = re.compile(
    # "only 17 seconds", "only the last of the three": how long, not how many
    rf"\bonly (?:\w+ ){{0,3}}?(?:(?:\d+|{_ONE}|an?|half|a few)[ -]?)(?:\w+ ){{0,2}}?{_LONG}\b"
    rf"|\bonly {_LONG}\b|\bat (?:first|last|most)\b|\bin all\b|\bafter all\b"
    # a call or a chat that somebody began, or that began at a time
    r"|\b(?:start|begin)(?:ed|s|ning|ing)? (?:an?|another|by)\b|\bbegan (?:an?|another) "
    # (never "her calls began", "a string of calls that began", "contact began")
    r"|\b(?:call|text|message|entry|one|code|second|third|fourth)\b(?:(?!\b(?:calls|texts|messages"
    r"|entries|contacts?|chats?|exchanges?)\b)[^.,;]){0,25} (?:began|started|ended)\b"
    r"|\ban? (?:\w+ ){0,2}?(?:chat|call) (?:that|which) (?:\w+ )?(?:began|started|ended)\b"
    # the words of a message: 'a text that began "Your code"'
    r"|\b(?:began|beginning|begins|starting|started|starts|ended|ending)\b(?= ?(?:\x00|with\b))"
    # one end of a period: "from 8 p.m. until midnight"
    r"|\b(?:from|between|beginning|starting|commencing)\b[^.;]{0,60}?\b(?:until|till)\b"
    r"|\b(?:beginning|starting|commencing) (?:on|at|in)\b"
    # an event the document names: "two days before the SURVEILLANCE began"
    r"|\b(?:before|after|when|once) the (?-i:[A-Z][A-Z ]{3,}) (?:began|started|ended|stopped)\b"
    r"|\bnew year(?:'s)?(?: eve| day)?\b|\bnew york\b|\b(?:not|as) yet\b",
    re.I,
)
# "the first came in at 9:20", "the last of them": of the records the claim has just counted, not of
# all there are. "The first call she made to him" is of all there are.
_OF_THESE = re.compile(
    r"\b(?:the |and )?(?:first|last|latest|earliest|final)"
    rf"(?: (?:of (?:the )?(?:{_ONE}|\d+|them|these|those|which)|(?:{_ONE})|{_HEAD}))*"
    r"(?=\W*$|\W*[.,;:]| (?:came|was|were|being|having|at|is|lasted|lasting|ran|running|arrived"
    r"|began|started|ended|and|or|for|with (?:a|an)|went|showed|read|reading|reads|promoted|sent at"
    r"|placed at|received at|logged at|recorded at|stood|stands|shows|then|that (?:day|morning"
    r"|afternoon|evening|night)|on (?:the )?\w+)\b)",
    re.I,
)
_ALL_OF_THESE = re.compile(
    r"\ball (?:of (?:them|these|those|which|whom)|(?:the )?(?:\d+|" + _ONE + r")\b)"
    r"|(?:^|, ?)\s*all\b(?! (?:the|calls?|messages?|texts?|contact|communications?|of the))"
    r"|\b(?:every|each) one of (?:them|these|those)\b",
    re.I,
)
_SEVERAL = re.compile(
    rf"\b(?:{_ONE}|[2-9]|\d\d+|both|pair|twice|several|couple|dozen)\b", re.I
)  # fmt: skip
# one call that began at a time, where every record cited is a call
_CALL_BEGAN = re.compile(
    r"\b(?:began|started|ended|beginning|starting) (?=(?:at|about|around|approximately|roughly"
    r"|shortly|just|nearly|almost|some)\b)",
    re.I,
)
_PATTERN = re.compile(
    r"\b(?:contacts?|communicat\w+|conversations?|chats?|relationship|dealings|activity|pattern"
    r"|exchanges?|correspondence|calling|texting|messaging|traffic|string|series|run)\b",
    re.I,
)
_SAYS_NEW = re.compile(r"\bnew(?:ly)?\b", re.I)


# What a reason says when the part rests on what a search did not find.
_NOT_FOUND = re.compile(
    r"\b(?:no|nothing|none) (?:earlier|later|other|prior|previous|further)"
    r"(?: \w+){0,2}? (?:calls?|messages?|texts?|entry|entries|ones?|contacts?)\b"
    r"(?![^.;]*calls it off)"
    r"|\bso (?:no|nothing|none)\b(?![^.;]*calls it off)",
    re.I,
)


def not_found(why: str) -> str:
    """The words by which a reason rests on what was not found, or ""."""
    m = _NOT_FOUND.search(why)
    return m[0] if m else ""


def reaches(claim: str, said: str, rows: Iterable[Any]) -> tuple[str, bool]:
    """The word by which a part speaks for more than the records it cites, and whether no file
    can show it at all; ("", False) when it does not. `said` has a NUL where a quote stood."""
    if m := _HABIT.search(said):
        return m[0], True
    rows = list(rows)
    left = _HARMLESS.sub(" , ", said)
    one = re.search(r"\bcall(?:ed|er)?\b", claim, re.I) and not _PATTERN.search(claim)
    if one and rows and not any(r.group for r in rows):
        left = _CALL_BEGAN.sub(" , ", left)
    if _SEVERAL.search(claim):
        left = _ALL_OF_THESE.sub(" , ", _OF_THESE.sub(" , ", left))
    for m in _REACH.finditer(left):
        if _SAYS_NEW.fullmatch(m[0]) and any(_SAYS_NEW.search(r.text) for r in rows):
            continue  # the message itself says "new"
        return m[0], False
    return "", False
