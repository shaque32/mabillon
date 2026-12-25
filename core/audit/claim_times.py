"""How a claim's words use a day, an hour or a number of minutes.

The same "9 p.m." may be when a message was sent or what it says of a meeting; "after 3 p.m." is a
bound and no time of a record; and "four minutes" may be a call's length or the time between two
calls. Each is told here from the words around it, and what cannot be told stays the record's own.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence

_SENTENCE = re.compile(
    r"(?<!\bM[rs])(?<!\bDr)(?<!\bMrs)(?<! [ap])(?<!\.[mM])[.!?;]\s+(?=[\"“'(]?[A-Z\d])|\n"
)

# ---------------------------------------------------------------- what a message told

_TELLING = re.compile(
    r"\b(?:told|tell\w*|ask\w*|wr[io]t\w*|text\w*|messag\w*|said|say\w*|sen[dt]\w*|propos\w*|suggest\w*"
    r"|inform\w*|arrang\w*|indicat\w*|repl\w*|respon\w*|answer\w*|stat(?:ed|es|ing)|offer\w*"
    r"|agree\w*|confirm\w*|promis\w*|plan\w*|mention\w*|not(?:ed|ing)|warn\w*|announc\w*"
    r"|invit\w*|explain\w*|remind\w*|claim\w*|request\w*|want\w*|let|set|schedul\w*)\b",
    re.I,
)
# what opens the words that were told: "that", "to meet", "the van would"
_OPENS = re.compile(
    r"(?<!\bmessage )(?<!\btext )(?<!\bcall )(?<!\bafter )(?<!\breply )(?<!\bphoto )\bthat\b"
    r"|\b(?:whether|if|would|will|could|might|should|was going to|were going to)\b"
    r"|\bto (?!(?:the|a|an|him|her|his|them|their|it|its|one|both|each|another|someone|somebody"
    r"|messages?|texts?|calls?|which|that|this|and|or)\b)(?-i:[a-z]+)\b",
    re.I,
)
_ABOUT = re.compile(r"\b(?:about|concerning|regarding|on the subject of|for)\b", re.I)
# "for Sunday", "a shipment expected on March 12"
_FOR = re.compile(r"\b(?:for|to|until) (?:the |this |next )?$", re.I)
_DUE = re.compile(
    r"\b(?:\w+ing|\w+ed|due|set)(?: (?:on|at|by|for|in|around|about))?(?: the)? $", re.I
)
_A_SUCH = re.compile(r"\b(?:a|an|the|his|her|their|that|this|next) $", re.I)
_A_THING = re.compile(r"(?:'s)? (?!(?:and|or|to|at|in|on|by)\b)[a-z]+")  # "a Sunday meeting"
_GOES_ON = re.compile(r",? ?(?:at|on|around|about|by)?(?: about| around)? ?", re.I)
_BACK = re.compile(  # what goes back from the words told to an event: ", and LIND called"
    r"[,;] (?:and|but|then|while|after which|before|in a|by|on)\b", re.I
)


Span = tuple[int, int]


def is_told(claim: str, a: int, b: int, others: Sequence[int], times: Sequence[Span] = ()) -> bool:
    """Whether a day or an hour at a place in a claim is one of the words a message is said to
    hold, and not when it was sent. `claim` has its quotes blanked; `others` are the places of the
    claim's days or hours of the same kind, `times` those of all its days and hours: one that goes
    on from another, "Sunday, March 8, at 9 p.m.", is told where that one is."""
    for x, y in times:
        if y <= a and _GOES_ON.fullmatch(claim[y:a]):
            return is_told(claim, x, y, others, times)
    start = max((m.end() for m in _SENTENCE.finditer(claim, 0, a)), default=0)
    head = claim[start:a]
    if not (telling := _TELLING.search(head)):
        return False
    since = head[telling.end() :]
    opened = list(_OPENS.finditer(since))
    if opened and not _BACK.search(since, opened[-1].end()):
        return True
    if not (about := list(_ABOUT.finditer(since))) or _BACK.search(since, about[-1].end()):
        return False
    if _FOR.search(head) or _DUE.search(since[about[-1].end() :]):
        return True
    if _A_SUCH.search(head) and _A_THING.match(claim[b:]):
        return True
    return any(not start + telling.start() < x < a for x in others)


# ---------------------------------------------------------------- a bound

_BOUND = re.compile(
    r"\b(?P<w>before|after|until|till|since|by|prior to|following|through|no later than"
    r"|no earlier than|not before|earlier than|later than)(?: the)? $",
    re.I,
)
_NOT_UNTIL = re.compile(r"\b(?:not|never|n['’]t|no|waited)\b[^.;]*$", re.I)
_CLOSE = re.compile(r"\b(?:shortly|just|soon|moments|immediately|right|a little)(?: \w+)? $", re.I)


def bound(before: str) -> tuple[str, bool, bool] | None:
    """What the words before a day or a time bound: "to" for an end and "from" for a start, whether
    the end or the start itself is left out, and whether the record is said to stand close to it.
    None when they bound nothing."""
    m = _BOUND.search(before)
    if not m:
        return None
    w = m["w"].casefold()
    close = bool(_CLOSE.search(before[: m.start()]))
    if w in ("until", "till") and _NOT_UNTIL.search(before[: m.start()]):
        return "from", False, close
    if w in ("after", "since", "following", "no earlier than", "not before", "later than"):
        return "from", w in ("after", "following", "later than"), close
    return "to", w in ("before", "prior to", "earlier than"), close


def within(bounds: tuple[str, bool, bool], minute: float, wanted: Iterable[int]) -> bool:
    """Whether a minute of the day keeps to a bound; the hours after midnight belong to the evening
    before them."""
    side, _, close = bounds
    for w in wanted:
        past = (minute - w) if side == "from" else (w - minute)
        if past < -720 and w * (1 if side == "from" else -1) >= (1080 if side == "from" else -360):
            past += 1440
        if -2 <= past <= (60 if close else 1440):
            return True
    return False


# ---------------------------------------------------------------- a length or a gap

_IS_LENGTH = re.compile(
    r"^[ -](?:\w+ ){0,3}?(?:calls?|long|in length|in duration|voicemails?)\b", re.I
)
_LENGTH_OF = re.compile(
    r"\b(?:last\w*|for|duration|length|ran|runs|running|calls? of|connected|on the (?:line|phone)"
    r"|voicemail of|totall?\w*)(?:\W+(?!(?:later|after|within|in|followed)\b)\w+){0,3}\W*$",
    re.I,
)
_GAP_BEFORE = re.compile(
    r"\b(?:within|in|inside|under|after|took|over|followed|follow|some|span of|less than|only|by)"
    r"(?:\W+\w+){0,2}\W*$",
    re.I,
)
_GAP_AFTER = re.compile(
    r"^[ -](?:gap|interval|pause|span|period|window|pass\w*|elapsed|went by|apart|between|to \w+"
    r"|separat\w+)\b",
    re.I,
)
_NONE_LASTED = re.compile(
    r"\b(?:no|none|neither|not one|never)\b[^.;]*\b(?:last\w*|ran|run|longer|shorter|exceed\w*"
    r"|more than|less than|over|under)\b",
    re.I,
)


def length_or_gap(words: str, a: int, b: int) -> str:
    """Whether a number of minutes is a call's "length", the "gap" between two records, or either
    ("")."""
    before, after = words[:a], words[b:]
    if _IS_LENGTH.search(after):
        return "length"
    if _GAP_AFTER.search(after):
        return "gap"
    if _LENGTH_OF.search(before):
        return "length"
    return "gap" if _GAP_BEFORE.search(before) else ""


def none_lasted(words: str) -> bool:
    """Whether the words say that no call was longer or shorter than something."""
    return bool(_NONE_LASTED.search(words))


# ---------------------------------------------------------------- a call or a message

_CALL_WORD = re.compile(
    r"\b(?:call(?!ed (?:himself|herself))\w*|phoned|telephoned|dial\w*|rang|voicemails?)\b", re.I
)
_TEXT_WORD = re.compile(
    r"\b(?:text\w*|messag\w*|wrote|writing|sent|sends|repl\w+|respond\w*|post\w*|photo\w*|picture\w*"
    r"|image\w*|told|asked|said)\b",
    re.I,
)
_CLAUSE = re.compile(r"[,;:]\s|\b(?:and|but|then|while|when|after|before|followed)\b", re.I)


def of_calls(words: str, a: int, b: int) -> bool | None:
    """Whether a time at a place in the words is that of a call (True) or of a message (False):
    the event word nearest to it in its clause. None when no one of them is."""

    def far(m: re.Match[str]) -> tuple[int, int]:
        x, y = (m.end(), a) if m.end() <= a else (b, m.start())
        return len(_CLAUSE.findall(words, x, y)), max(0, y - x)

    calls, texts = (
        min((far(m) for m in rx.finditer(words)), default=(99, 0))
        for rx in (_CALL_WORD, _TEXT_WORD)
    )
    if calls[0] == texts[0] and calls[0]:  # "following the call, at 9:12 a.m., she wrote"
        return None
    return calls < texts
