"""How a claim's words use a day, an hour or a number of minutes.

The same "9 p.m." may be when a message was sent or what it says of a meeting; "after 3 p.m." is a
bound and no time of a record; and "four minutes" may be a call's length or the time between two
calls. Each is told here from the words around it, and what cannot be told stays the record's own.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Any

from core.audit.claim_counts import NUMBER, number

SENTENCE = re.compile(
    r"(?<!\bM[rs])(?<!\bDr)(?<!\bMrs)(?<! [ap])(?<!\.[mM])[.!?;]\s+(?=[\"“'(]?[A-Z\d])|\n"
    # "at 2:26 p.m. The call lasted": a sentence may end in an hour
    r"|(?<= [ap]\.m\.)\s+(?=(?:The|It|Its|He|She|They|That|This|His|Her|Their|Both|Each)\b)"
)

# ---------------------------------------------------------------- what a message told

_TELLING = re.compile(
    r"\b(?:told|tell\w*|ask\w*|wr[io]t\w*|text\w*|messag\w*|said|say\w*|sen[dt]\w*|propos\w*|suggest\w*"
    r"|inform\w*|arrang\w*|indicat\w*|repl\w*|respon\w*|answer\w*|stat(?:ed|es|ing)|offer\w*"
    r"|agree\w*|settled|confirm\w*|promis\w*|plan\w*|mention\w*|not(?:ed|ing)|warn\w*|announc\w*"
    r"|invit\w*|explain\w*|remind\w*|claim\w*|request\w*|want\w*|let|set|schedul\w*)\b",
    re.I,
)
# what opens the words that were told: "that", "to meet", "the van would"
_OPENS = re.compile(
    r"(?<!\bmessage )(?<!\btext )(?<!\bcall )(?<!\bmessages )(?<!\btexts )"
    r"(?<!\bcalls )(?<!\bafter )(?<!\breply )(?<!\bphoto )\bthat\b"
    # "told her by text message that he needed it by Friday"
    r"|(?:(?<=\bby text )|(?<=\bin a text )|(?<=\bby message )|(?<=\bin a message )"
    r"|(?<=\b(?:by|in) text message )|(?<=\bover text message )|(?<=\bvia text message )"
    r"|(?<=\bin a text message ))that (?=he\b|she\b|they\b|it\b|the\b|his\b|her\b|there\b)"
    r"|\b(?:whether|if|would|will|could|might|should|was going to|were going to)\b"
    r"|\bas (?:(?:being|taking place|happening|planned|scheduled|set|due|fixed)\b)"
    r"|\bto (?!(?:the|a|an|him|her|his|them|their|it|its|one|both|each|another|someone|somebody"
    r"|messages?|texts?|calls?|which|that|this|and|or)\b)(?-i:[a-z]+)\b",
    re.I,
)
# "proposed coffee at 9:00": the hour is the coffee's
_PROPOSED = re.compile(
    r"\b(?:propos|suggest|offer|request|arrang|schedul)\w* (?:[a-z]+ ){1,3}(?:at|for|of) $",
    re.I,
)
_SETTLED = re.compile(r"\b(?:agreed|settled) (?:up)?on $", re.I)  # "settled on Monday, June 8"
# "the picnic, scheduled for Saturday, March 14": the day of what is to come, not of its telling
_TAKES_PLACE = re.compile(
    r"\b(?:taking place|to take place|to be held|scheduled|slated|planned|due|set)"
    r" (?:for|on|by)(?: \w+day,)? $",
    re.I,
)
_AN_HOUR = re.compile(r"\d{1,2}(?::\d\d| ?[ap]\.? ?m\b)", re.I)
# "proposed Thursday", "offered to meet Friday": the day is that of what was proposed
_PROPOSED_DAY = re.compile(r"\b(?:propos|suggest|offer)\w* (?:[a-z]+ ){0,2}?(?:on |for )?$", re.I)
_A_DAY = re.compile(r"(?:mon|tues|wednes|thurs|fri|satur|sun)day\b", re.I)
_ABOUT = re.compile(
    r"\b(?:about(?! (?:\d|noon|midnight))|concerning|regarding|on the subject of|for)\b", re.I
)
# "for Sunday", "a shipment expected on March 12"
_FOR = re.compile(r"\b(?:for|to|until) (?:the |this |next )?$", re.I)
_DUE = re.compile(
    r"\b(?:\w+ing|\w+ed|due|set)(?: (?:on|at|by|for|in|around|about))?(?: the)? $", re.I
)
_A_SUCH = re.compile(r"\b(?:a|an|the|his|her|their|that|this|next) $", re.I)
_A_THING = re.compile(r"(?:'s)? (?!(?:and|or|to|at|in|on|by)\b)[a-z]+")  # "a Sunday meeting"
_GOES_ON = re.compile(r",? ?(?:at|on|around|about|by)?(?: about| around)? ?", re.I)
_BACK = re.compile(  # what goes back from the words told to an event: ", and LIND called"
    r"; (?!that\b)|, (?:and|but|then|while|after which|before|in a|by|on)\b", re.I
)


# "and that evening he wrote" says when; "wrote that morning was better" is told
_THAT = re.compile(r"\bthat (?:same |very )?$", re.I)
_PART_OF_DAY = re.compile(
    r"(?:morning|afternoon|evening|night|day)\b(?! (?:was|is|would|will|works?|worked)\b)", re.I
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
    start = max((m.end() for m in SENTENCE.finditer(claim, 0, a)), default=0)
    head = claim[start:a]
    if _TAKES_PLACE.search(head):
        return True
    if not (telling := _TELLING.search(head)):
        return False
    since = head[telling.end() :]
    if _PART_OF_DAY.match(claim, a):
        since = _THAT.sub("", since)
    opened = list(_OPENS.finditer(since))
    if opened and not _BACK.search(since, opened[-1].end()):
        return True
    if _SETTLED.search(head) or _PROPOSED.search(head) and _AN_HOUR.match(claim, a):
        return True
    if _PROPOSED_DAY.search(head) and _A_DAY.match(claim, a):
        return True
    if not (about := list(_ABOUT.finditer(since))) or _BACK.search(since, about[-1].end()):
        return False
    if (
        _PART_OF_DAY.match(claim, a)
        and _THAT.search(head)
        and not re.search(r"[,;]", since[about[-1].end() :])
    ):
        return True  # "about going to the fair that night": of the fair as well as of the asking
    if _FOR.search(head) or _DUE.search(since[about[-1].end() :]):
        return True
    if _A_SUCH.search(head) and _A_THING.match(claim[b:]):
        return True
    return any(x != a and not start + telling.start() < x < a for x in others)


# "both said the policy lapses at noon", "tells her he is home at 9": what is said, with no "that"
_SAYS = re.compile(
    r"\b(?:(?:said|says|saying|stat(?:es|ed|ing))|(?:told|tells|telling|lets?) (?:him|her|them"
    r"|(?-i:[A-Z])[\w.]*(?: (?-i:[A-Z])\w*)?)(?: know)?) (?!(?:at|on|in|to|by|via|over|around|about"
    r"|from|again|back|so|this|the same|later|then|and|but|or)\b)(?=[\w$])"
    # "gives the date, June 15th"
    r"|\b(?:gives|gave|giving) (?:the|its|a) (?:date|day|time|hour),? (?:as |of )?(?=[\w$]|$)",
    re.I,
)


def says_so(claim: str, a: int) -> bool:
    """Whether a day or an hour at a place in a claim goes on from words that somebody is said to
    have said. It tells nothing of one that no message names."""
    start = max((m.end() for m in SENTENCE.finditer(claim, 0, a)), default=0)
    says = [*_SAYS.finditer(claim, start, a)]
    return bool(says) and not _BACK.search(claim[says[-1].end() : a])


# "six minutes past midnight", "at noon", "a quarter to nine": a time of day in words alone
IN_WORDS = re.compile(
    rf"\b(?:{NUMBER}|half|quarter)(?: minutes?)? (?:(?:past|after|before|to|till) (?:noon|midday"
    rf"|midnight)|(?:past|to|till) {NUMBER})\b|\bat (?:exactly )?(?:noon|midday|midnight)\b",
    re.I,
)

# ---------------------------------------------------------------- a bound

_BOUND = re.compile(
    r"\b(?P<w>before|after|until|till|since|by|prior to|following|through|no later than"
    r"|no earlier than|not before|earlier than|later than)(?: the)? $",
    re.I,
)
_NOT_UNTIL = re.compile(r"\b(?:not|never|n['’]t|no|waited)\b[^.;]*$", re.I)
_CLOSE = re.compile(
    r"\b(?:shortly|slightly|just|soon|moments|immediately|right|a little)(?: \w+)? $", re.I
)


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

_TEENS = "ten|fifteen|twenty|thirty|forty|fifty"  # "an hour and twenty"
_ONES = "one|two|three|four|five|six|seven|eight|nine"


def _units(rx: str, flags: re.RegexFlag) -> re.Pattern[str]:
    """A pattern whose units of time may stand in their short form too, "83 secs", "2 hrs"; what
    stands before "hrs" with three figures or more is a time of day."""
    rx = rx.replace("minutes?", "min(?:ute)?s?").replace("seconds?", "sec(?:ond)?s?")
    return re.compile(rx.replace("hours?", r"(?:hours?|(?<!\d{3} )(?<!  )hrs?)"), flags)


_AMOUNT = _units(
    rf"(?<![\d.:$])\b(?:"
    rf"(?P<h>(?:half|(?:a |three[- ])?quarters?) (?:of )?an?|{NUMBER}|an?)(?:\s+|-)hours?"
    r"(?P<hh> and a half)?(?: and (?P<hq>a|three) quarters?)?"
    rf"(?:,? (?:and )?(?P<hm>{NUMBER})(?:\s+|-)minutes?|(?<=hour) and (?P<ht>{_TEENS})\b)?"
    rf"|(?P<m>\d+\.\d+|{NUMBER}|an?|half a)(?P<mh1> and a half)?(?:\s+|-)minutes?"
    r"(?P<mh2> and a half)?(?P<mq> and (?:a|one) quarter)?"
    rf"(?(mh2)|(?:(?:,? (?:and )?|-)(?P<ms>{NUMBER})(?:\s+|-)seconds?"
    # "a minute forty-seven", "two minutes and ten": of nothing else that follows
    rf"|(?<!half a minute) (?:and )?(?P<mt>{NUMBER})(?=\s*(?:$|[.,;:)\]—–]"
    r"|(?:and|at|on|in|from|with|by|to|before|after|later|long|flat|or)\b)))?)"
    rf"|(?P<s>{NUMBER}|(?:an?|{_ONES}) hundred)(?:\s+|-)seconds?)\b",
    re.I,
)
# "it followed by about three minutes a call": the time between the two
_BY_SO_MUCH = re.compile(
    r"\b(?:follow|preced|trail)\w*(?: (?:it|this|that|them|him|her))? by"
    r"(?: (?:about|around|approximately|roughly|just|some|only|over|under|nearly|almost|a|an))* $",
    re.I,
)
# "a total of nine minutes between April 6 and April 9"
_TOTAL_OF = re.compile(
    r"\b(?:total\w*|combined)(?: (?:of|about|around|just|some|over|under))* $", re.I
)
_IS_LENGTH = re.compile(
    r"^[ -](?!(?:an?|the|another|his|her|their) )(?:(?!(?:later|after|before|earlier|to|it|he|she"
    r"|they) )\w+ ){0,3}?(?:calls?|long|in length|in duration"
    r"|voicemails?)\b",
    re.I,
)
_CALLS = re.compile(r"\b(?:calls?|called|phoned|dials|dialed)\b[^.;,]{0,40}, $", re.I)
_ENDS = re.compile(r"\W*(?:$|[.;])")  # "he calls that number back, 110 secs."
_CALL_OF = re.compile(  # "a call of two minutes to QUILL"
    r"\b(?:calls?|voicemails?) (?:of|lasting|that lasted)(?: (?:about|around|just|over|under|nearly"
    r"|almost|exactly|approximately|roughly|some))? $",
    re.I,
)
_LENGTH_OF = re.compile(
    r"\b(?:last\w*|for|duration|length|ran|runs|running|goes"
    r"|calls? of|connected|on the (?:line|phone)"
    r"|(?:over|ended|finished) (?:in|after|within)"
    r"|voicemail of|totall?\w*|each|none|neither|longest|shortest)(?: a (?:little|bit)| well)?"
    r"(?:\W+(?!(?:later|after|within|in(?! excess)|followed|back|by)\b)\w+){0,3}\W*$",
    re.I,
)
# "each ran over six minutes": what a call did stands right before it
_A_RUN = re.compile(r"\b(?:last\w*|ran|runs?|running|durations?|lengths?)\b[^,;.]*$", re.I)
_GAP_BEFORE = re.compile(
    r"\b(?:(?:within|inside|after|followed|follow|by|(?:span|period|window|space|interval|gap) of)"
    r"(?:\W+\w+){0,2}\W*|in(?: (?:about|just|under|only|some|less than|approximately|around|well"
    r"|roughly|a|the|exactly|barely|over|all of|as little as|no more than|not more than))* )$",
    re.I,
)
_GAP_AFTER = re.compile(
    r"^[ -](?:had )?(?:later|after|before|earlier|apart|afterwards?|prior|hence|thereafter"
    r"|on(?=[,.;])|gap|interval|pause|span|period"
    r"|window|pass\w*|elapsed|went by|between|separat\w+|to (?!the\b)[a-z]+)\b",
    re.I,
)
_STANDS_APART = re.compile(
    r"^[ -](?:later|after|before|earlier|apart|afterwards?|prior|hence|thereafter|on(?=[,.;]))\b",
    re.I,
)
_NO_AMOUNT = re.compile(  # "ten past nine", "two minutes before midnight"
    r"^ (?:of|past|to (?:\d|the hour)|late)\b"
    r"|^ (?:before|after|to|till|short of|shy of) (?:noon|midnight|midday)\b"
    # "a minute after eight in the evening"
    r"|^ (?:after|before) (?:one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve)"
    r"(?=\W*$|[,.;]| (?:in the|at night|that|on|o'clock)\b)",
    re.I,
)
_NONE_UNDER = re.compile(
    r"\b(?:none|neither|not one)(?: \w+){0,5}? (?:under|less than|shorter than) $", re.I
)
_WITHIN = re.compile(r"\b(?:within|inside)(?: \w+)? $", re.I)  # "within ten minutes of that call"
_OF_THAT = re.compile(r"^ of (?!\d|(?:noon|midnight|midday)\b)", re.I)
# "ran six seconds longer", "six seconds more than the first", "outlasted it by six seconds"
_MORE_THAN = re.compile(
    r"^ (?:longer|shorter)\b|^ (?:more|less)(?: than\b|(?=\W*(?:$|[,.;])))", re.I
)
_BY_THAT = re.compile(
    r"\b(?:longer|shorter|outlast\w*|exceed\w*)\b[^.;]{0,80}? by"
    r"(?: (?:about|around|approximately|roughly|just|some|only|over|under|nearly|almost|a|an))* $",
    re.I,
)
# "an hour after the theft", and not "after she had called him"
# the hour in "one minute before 1 p.m." is blanked
_FROM_WHAT = re.compile(r"^ (?:after|before) (?=(?:the|a|an|his|her|their) |\s)([^,.;]*)", re.I)
_AN_EVENT = re.compile(
    r"\b(?:call\w*|text\w*|messag\w*|wrote|writ\w+|sent|send\w*|repl\w+|respon\w+|that|this|it"
    r"|which|voicemails?|phon\w+|photo\w*|post\w*|last|first|one)\b",
    re.I,
)
_AT_MOST = re.compile(
    r"\b(?:within|inside(?: of)?"
    r"|(?<!no )(?<!not )less than|under|(?:no|not) (?:more|longer) than|up to"
    r"|(?<!no )shorter than|in|span of"
    r"|not even|(?:^|[.;,] )not)"
    r"(?: (?:about|around|just|some|approximately|roughly|only|the|a|an))*\s+$",
    re.I,
)
_AT_LEAST = re.compile(
    r"\b(?:(?<!no )(?<!not )more than|over|(?<!the )past|beyond|at least|(?:no|not) less than"
    r"|(?<!no )(?<!not )longer than|exceed\w*|in excess of|upwards? of|above|no fewer than"
    r"|a minimum of)"
    r"(?: (?:about|around|just|some|approximately|roughly))*\s+$",
    re.I,
)
_HEDGE = re.compile(
    r"\b(?:about|approximately|around|roughly|near(?:ly)?|almost|some|circa|just|a little"
    r"|or so)(?: (?:over|under|shy of|past|short of|a|an))*\s+$",
    re.I,
)
_EXACTLY = re.compile(r"\b(?:exactly|precisely)(?: (?:a|an))?\s+$", re.I)
_NONE = re.compile(
    r"\b(?:no|none|neither|not one|never)\b(?! (?:more|less|longer|shorter)\b)", re.I
)


_ROUGHLY = re.compile(
    r"\b(?:about|around|approximately|approx\.?|roughly|nearly|almost|some|close to|circa)"
    r"(?: (?:the|a|an|only|just))? $",
    re.I,
)
_OR_SO = re.compile(r" or so\b| or more\b|,? (?:approximately|roughly)\b", re.I)


# "just under seven minutes": below it, and close to it
_CLOSE_TO = re.compile(
    r"\b(?:(?:just|slightly|a little|a bit|barely) "
    r"(?:(?P<under>under|below|less than|shy of|short of)"
    r"|(?P<over>over|above|more than|past))|(?P<near>nearly|almost))(?: (?:a|an))? $",
    re.I,
)


def _slack(seconds: float, before: str, after: str, finest: float) -> float:
    """How far a record may be from an amount that a claim writes out. A plain number of minutes is
    off by rounding alone: a minute up to ten, a tenth above that. Only "about" and its like allow
    a quarter, and "exactly" next to nothing. `finest` is what one more of its unit makes."""
    loose = max(20, seconds // 5) if seconds % 60 else max(45, seconds // 4)
    if _EXACTLY.search(before):
        return min(5, loose)
    if _HEDGE.search(before) or re.match(r" or so\b", after):
        return loose
    return min(loose, max(finest, seconds / 10))


@dataclass(frozen=True)
class Amount:
    """A number of seconds that a claim writes out, and how it uses it."""

    said: str
    at: int
    end: int
    seconds: float
    slack: float  # how far a length may be from it
    use: str  # a call's "length", the "gap" between two records, the "difference" of two lengths,
    # or "" when a length or a gap may be meant
    side: str = ""  # "most", "least", or "" for about that much
    none: bool = False  # "no call lasted longer": what is said is that none did
    apart: bool = False  # "four minutes later": it stands between two records and nothing else
    longest: str = ""  # "longest" or "shortest": what is said is said of that one
    rough: bool = False  # "some ten minutes", "about an hour"
    just: str = ""  # "under" or "over": on that side of it, and close to it
    beyond: bool = False  # "an hour after the theft": it counts from what no record is


def _said(m: re.Match[str]) -> str:
    return " ".join(m[0].split())


def amounts(words: str) -> list[Amount]:
    """The lengths and gaps that some words name."""
    out = []
    for m in _AMOUNT.finditer(words):
        before, after = words[: m.start()], words[m.end() :]
        if _NO_AMOUNT.match(after) and not (_WITHIN.search(before) and _OF_THAT.match(after)):
            continue
        rough = _ROUGHLY.search(before) or _OR_SO.match(after)
        if m["h"]:
            part = m["h"].casefold()
            n = (
                1800.0 if part.startswith("half")
                else 2700.0 if part.startswith("three") and "quarter" in part
                else 900.0 if "quarter" in part
                else number(part) * 3600 + (1800 if m["hh"] else 0)
            )  # fmt: skip
            n += number(m["hm"] or m["ht"]) * 60 if m["hm"] or m["ht"] else 0
            n += {"a": 900, "three": 2700}[m["hq"].casefold()] if m["hq"] else 0
            slack = 60 if m["hm"] else _slack(n, before, after, 900)
        elif m["m"]:
            exact = "." in m["m"]
            whole = m["m"].casefold()
            n = float(whole) if exact else 0.5 if whole == "half a" else number(whole)
            n = n * 60 + (30 if m["mh1"] or m["mh2"] else 15 if m["mq"] else 0)
            over = m["ms"] or m["mt"]
            n += number(over) if over else 0
            slack = 2 if over else 10 if exact or m["mq"] else _slack(n, before, after, 60)
        else:
            few, _, all_ = m["s"].rpartition(" hundred")
            n = (
                number(m["s"]) if all_ or not few else 100 * number(few)
            )  # a figure in seconds is the log's own
            slack = max(10, n / 10) if rough or _HEDGE.search(before) else 2
        if _MORE_THAN.match(after) or _BY_THAT.search(before):
            side = "least" if _AT_LEAST.search(before) else ""
            out.append(Amount(_said(m), m.start(), m.end(), n, 10, "difference", side))
            continue
        apart = bool(_STANDS_APART.match(after) or _BY_SO_MUCH.search(before))
        use = (
            "gap" if apart
            else "length"
            if _IS_LENGTH.match(after) or _TOTAL_OF.search(before) or _CALL_OF.search(before)
            or _CALLS.search(before) and _ENDS.match(after)
            else "gap" if _GAP_AFTER.match(after)
            else "length" if _LENGTH_OF.search(before)
            else "gap" if _GAP_BEFORE.search(before) and not _A_RUN.search(before)
            else ""
        )  # fmt: skip
        least = _AT_LEAST.search(before)  # "no less than" says "no" of no call
        none = bool(
            least and _NONE.search(before[: least.start()])
        )  # "no call lasted longer than four minutes"
        if _NONE_UNDER.search(before):  # "none of them under three minutes"
            side = "least"
        else:
            side = "most" if none or _AT_MOST.search(before) else "least" if least else ""
        ends = re.findall(r"\b(longest|shortest)\b", before, re.I)[-1:]
        longest = ends[0].casefold() if ends and use == "length" else ""
        just = _CLOSE_TO.search(before)
        x = _FROM_WHAT.match(after)
        beyond = bool(x and (x[1][:1] == " " or not _AN_EVENT.search(x[1])))
        out.append(
            Amount(
                _said(m),
                m.start(),
                m.end(),
                n,
                slack,
                use,
                side,
                none,
                apart,
                longest,
                bool(rough),
                next((k for k in ("under", "over", "near") if just and just[k]), ""),
                beyond,
            )
        )
    return out


def _just(x: Amount, held: float) -> bool:
    """Whether a length is just under, or just over, an amount: on that side of it, and no further
    than a plain number of its kind is rounded."""
    n = x.seconds
    near = min(max(20.0, n / 4), max(60.0, n / 10))
    if n % 3600 == 0:
        near = max(near, n / 6)
    gone = held - n if x.just == "over" else n - held
    return (-5 if x.just == "near" else 0) <= gone <= near


def same(x: Amount, held: Sequence[float], near: float) -> bool:
    """Whether one of these is an amount so nearly that it does not differ from it: a claim that
    counts the seconds is off by any other number of them."""
    if "sec" in x.said.casefold() and not x.rough and not x.just:
        near = 0.5
    return any(abs(h - x.seconds) <= near for h in held)


def fits_length(x: Amount, held: Sequence[float]) -> bool:
    """Whether a call of one of these lengths is what a claim says; all of them when it says that
    none was longer."""
    if x.longest and held:
        held = [max(held) if x.longest == "longest" else min(held)]
    if x.none:
        return all(h <= x.seconds for h in held)
    if x.just:
        return any(_just(x, h) for h in held)
    if x.side:
        return any(h <= x.seconds if x.side == "most" else h >= x.seconds for h in held)
    return any(abs(h - x.seconds) <= x.slack for h in held)


_SUM = re.compile(
    r"\b(?:total\w*|combined|altogether|together|cumulative(?:ly)?|aggregate[sd]?|in all"
    r"|(?:sum|add\w*) (?:of|up|to))\b",
    re.I,
)


# "Taken together, the five calls between them, from March 2 on, lasted": of all that follows
_SUM_AHEAD = re.compile(
    r"(?:^|[.;]\s)\s*(?:taken together|together|altogether|in (?:all|total)|combined),?\s[^.;]*$",
    re.I,
)


def is_sum(words: str, x: Amount) -> bool:
    """Whether an amount is what several calls ran together, "a combined nine minutes"."""
    if x.use != "gap" and _SUM_AHEAD.search(words[: x.at]):
        return True
    ends = [m.end() for m in _CLAUSE.finditer(words, 0, x.at)]
    end = next((m.start() for m in _CLAUSE.finditer(words, x.end)), len(words))
    return x.use != "gap" and bool(_SUM.search(words, ends[-1] if ends else 0, end))


def fits_sum(x: Amount, held: float) -> bool:
    """Whether several lengths add up to an amount, which nobody rounds by more than a minute, or
    by a tenth of the whole."""
    if x.just:
        return _just(x, held)
    if x.side:
        return held <= x.seconds if x.side == "most" else held >= x.seconds
    whole = x.seconds % 60 == 0
    return abs(held - x.seconds) <= (max(59, x.seconds / 20) if whole else 5)


_EQUAL = re.compile(
    r"\b(?:the )?(?:(?P<x>exact(?:ly)?|very) )?(?:same|identical|equal) (?:length|duration)\b"
    r"|\bequally long\b|\bjust as long\b",
    re.I,
)


def unequal(words: str, rows: Sequence[Any]) -> str:
    """Why some calls are not of the same length as a part says, or ""."""
    m = _EQUAL.search(words)
    held = [r.duration_s for r in rows if not r.group and r.duration_s is not None]
    if not m or len(held) < 2 or re.search(r"\b(?:not|never)\b[^.;]*$", words[: m.start()], re.I):
        return ""
    rough = _ROUGHLY.search(words[: m.start()])
    if max(held) - min(held) <= (max(held) / 5 if rough else 5):
        return ""
    return f"{m[0]!r}: the calls it cites ran {min(held)} to {max(held)} seconds"


_IN_TURN = re.compile(
    rf"(?P<a>{NUMBER})(?: (?P<v>minute|second|hour)s?)? and (?:about |around )?(?P<b>{NUMBER})"
    r" (?P<u>minute|second|hour)s?,? respectively\b",
    re.I,
)


def out_of_turn(words: str, rows: Sequence[Any]) -> str:
    """Why two calls did not run as long, the one and then the other, as "for fifteen and ten
    minutes respectively" says, or ""."""
    m = _IN_TURN.search(words)
    held = [r for r in rows if not r.group and r.ts and r.duration_s is not None]
    if not m or len(held) != 2:
        return ""
    pair = (m["a"], m["v"] or m["u"]), (m["b"], m["u"])
    for r, (n, of) in zip(sorted(held, key=lambda r: r.ts), pair, strict=True):
        unit = {"s": 1, "m": 60, "h": 3600}[of[0].casefold()]
        want = float(number(n) * unit)
        slack = 2.0 if unit == 1 else _slack(want, words[: m.start()], "", unit)
        if abs(r.duration_s - want) > slack:
            return f"{m[0]!r}: {r.id} ran {r.duration_s} seconds, not {n} {of}s"
    return ""


def in_turn(words: str, x: Amount) -> bool:
    """Whether an amount is one of two that go to two calls in turn."""
    return any(m.start() <= x.at < m.end() for m in _IN_TURN.finditer(words))


def fits_gap(x: Amount, gaps: Sequence[float]) -> bool:
    """Whether one of these times between two records is the one a claim gives."""
    slack = max(x.slack, 10 if x.seconds < 60 else 60)
    edge = min(60, x.seconds / 4)
    if x.just:  # clock times are told by the minute, so either side may be off by one
        near, way = max(edge, slack), {"over": 1, "under": -1}.get(x.just, 0)
        # "a little more than three hours later": three hours and twenty minutes
        far = max(near, x.seconds / 6) if way else near
        return any(-near <= (g - x.seconds) * (way or 1) <= far for g in gaps)
    if x.side == "most":
        return any(0 <= g <= x.seconds + edge for g in gaps)
    if x.side == "least":
        return any(g >= x.seconds - edge for g in gaps)
    if slack == 60 and not x.rough:  # by the clock they are told as so many minutes or not
        return any(abs(g - x.seconds) < slack for g in gaps)
    return any(abs(g - x.seconds) <= slack for g in gaps)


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


_UNDER = re.compile(rf"^[^.;]*?,\W+(?:about |just )?(?:{NUMBER}|an?) (?:minute|hour|second)s?"
                    r" (?:after|before)\b", re.I)  # fmt: skip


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
    if calls[0] and texts == (99, 0) and _UNDER.search(words[b:]):
        return None  # "at 8:55 p.m., eleven minutes after she had called": of what is told next
    if calls[0] == texts[0] and calls[0]:  # "following the call, at 9:12 a.m., she wrote"
        return None
    return calls < texts
