"""What a count in a claim may rest on: the number of different records that fit what is counted.

A count is read where it stands in the claim, with the words around it that say what is counted: the
person, the way, the app, the kind and the period. The records are the union of what the part's
searches find. Every one that does not itself fit is dropped, and copies of one event count once.
What is left is the number, whatever a search printed and however many records were cited. A search
narrower than the claim's own words hides none: code itself looks for the others that fit them, as
far as it can read those words and the period they give. A record that names nobody on the side the
claim names is never counted for that person, and leaves the count open when it could make up the
number.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Iterator, Sequence
from dataclasses import dataclass, field, replace
from datetime import date, timedelta
from typing import Any

from core.audit import claim_terms
from core.audit.claim_who import WhoCheck
from core.audit.record_search import RecordSearch

_ONES = (
    "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen"
    " sixteen seventeen eighteen nineteen"
).split()
_TENS = {
    t: 10 * n
    for n, t in enumerate("twenty thirty forty fifty sixty seventy eighty ninety".split(), 2)
}
_UNDER_100 = (
    "(?:(?:"
    + "|".join(_TENS)
    + r")(?:[- ](?:"
    + "|".join(_ONES[1:10])
    + "))?|"  # "two five-minute calls" are two
    + "|".join(sorted(_ONES[1:], key=len, reverse=True))
    + ")"
)
NUMBER = (
    r"(?:(?:\d{1,3}(?:,\d{3})+|\d+)(?!\d|,\d{3}\b)"
    # "a hundred and two"; "a hundred" alone is a round one
    rf"|(?:an?|{'|'.join(_ONES[1:10])}) hundred (?:and )?{_UNDER_100}\b|{_UNDER_100})"
)


def number(word: str) -> int:
    """A number written in figures or in words; "a" is one."""
    # "\u017f" matches as an s, and a capital i with a dot or a small one without it as an i
    w = word.casefold().replace("i\u0307", "i").replace("\u0131", "i")
    if w in ("a", "an"):
        return 1
    if w[0].isdigit():
        return int(w.replace(",", "")[:4000])  # int() reads no more digits than 4,300
    many, _, rest = w.rpartition("hundred")
    n = 100 * number(many.strip()) if many else 0
    return n + sum(
        _TENS.get(x) or _ONES.index(x) for x in re.split(r"[- ]", rest) if x and x != "and"
    )


# ---------------------------------------------------------------- what is only reported

_RECORDS_SHOW = re.compile(  # "records show that", "the case agent found that": the claim itself
    r"^(?:[^.;,]*, )?[^.;,]*?\b(?:records?|logs?|data|report|extraction|review|analysis|exam\w*"
    r"|file"
    r"|history|court|jury|judge|evidence|testimony|exhibits?"
    r"|investigators?|agents?|detectives?|officers?|analysts?|I|we|affiant"
    r"|(?-i:FBI|DEA|ATF|HSI)|it (?:should|must|is|was)(?: also)?(?: be)? noted)\b[^.;,]{0,60}?"
    r" (?:that|how|whether)\b",
    re.I,
)
_TOLD_OF = re.compile(
    r"\b(?:said|says?|saying|told|tell(?:s|ing)?|ask(?:s|ed|ing)?|stat(?:es|ed|ing)|mention\w*"
    r"|announc\w+|explain\w*|warn\w*|advis\w+|inform\w*|not(?:es|ed|ing)|read(?:s|ing)?|report(?:s"
    r"|ed|ing)"
    r"|claim(?:s|ed|ing)|complain\w*|remark\w*|add(?:s|ed|ing)|hop(?:es|ed|ing)|promis\w+"
    r"|confirm\w*"
    r"|if|whether|why|because"
    r"|(?<!\bon or )about(?! (?:\d|noon|midnight|half|an? (?:hour|minute|week|month)))"
    r"|regarding|concerning|to the effect|with word)\b"
    # "that he was in", but not "the calls that he made"
    r"|(?<!\bcalls )(?<!\bcall )(?<!\bmessages )(?<!\bmessage )(?<!\btexts )(?<!\btext )(?<!\bone )"
    r"(?<!\bones )(?<!\bnumber )(?<!\bcontact )(?<!\bphone )\bthat (?!(?:same|day|night|morning"
    r"|afternoon|evening|week|month|year|date|time|period|number|call|message|text|phone|was|is)\b)"
    # "a text offering", "replied asking", "wrote back to say"
    r"|\b(?:message|text|post|reply|note|notice|email|caption|one|another|wrote|texted|replied"
    r"|messaged"
    r"|answered|responded|posted)\b[^.;,]{0,40}?,? (?:to (?!the\b|his\b|her\b|him\b|them\b|an?\b)"
    r"(?-i:[a-z])\w+|(?!(?:dur|follow|includ|involv|beginn|start"
    r"|end|last|contain|send|receiv|com|incom|go|outgo|be|call|text|messag|total|number|morn|even|noth"
    r"|bear)ing)"
    r"\w{3,}ing)\b",
    re.I,
)
_TOLD_ENDS = re.compile(  # and what the claim says after it
    r"[;\x00]\W*(?=\w)|, (?:and|but|while|though|although|which|who|whom|to which|after which"
    r"|yet)\b"
    r"|\b(?:and|but) (?=(?:the )?(?-i:[A-Z]{2}|[A-Z][\w-]+ (?:[A-Z]|never|did|then|made|placed|sent"
    r"|called|texted|replied)))"
    r"|, (?=(?:the|his|her|their) (?:first|last|only)\b)",
    re.I,
)


def reported(before: str) -> bool:
    """Whether what follows these words of a sentence is what somebody is said to have said, and
    nothing the claim says itself. Quotes are \\x00 or blanked."""
    if m := _RECORDS_SHOW.match(before):
        before = before[m.end() :]
    told = [m.end() for m in _TOLD_OF.finditer(before)]
    return bool(told) and not any(m.start() >= told[-1] - 1 for m in _TOLD_ENDS.finditer(before))


# ---------------------------------------------------------------- where a claim counts

_CALL, _TEXT = "calls", "messages"
_NOUNS = {
    _CALL: r"calls?|voicemails?|vms?",
    _TEXT: r"messages?|texts?|imessages?|notices?|codes?|replies|reply|posts?|pictures?|images?"
    r"|photos?|photographs?|links?|msgs?|dms?|whatsapps|SMS|MMS|files?|attachments?|videos?|screenshots?|documents?",
    "": r"communications?|entries|entry|attempts?|times?|occasions?|records?",
}
_NOUN = "|".join(_NOUNS.values())
# a number that is no figure: how few records it needs, and whether more than that fit it too
_VAGUE = {
    "a couple": (2, False), "a couple of": (2, False), "a few": (2, True), "multiple": (2, True),
    "several": (3, True), "numerous": (3, True), "dozens of": (24, True), "scores of": (40, True),
    "hundreds of": (100, True),
}  # fmt: skip
_LOOSELY = "|".join(sorted(_VAGUE, key=len, reverse=True))
_NOT_A_COUNT = (  # "Item 3", "phone 2", a second number, "ten minute calls"
    r"(?<!\bitem )(?<!\bexhibit )(?<!\bphone )(?<!\bdevice )(?<!\breport )(?<!\bline )(?<!\bcase )"
    r"(?<!\btelephone )(?<!\bsubject )(?<!\btarget )(?<!\baccount )(?<!\bother )(?<!\bitems )"
    r"(?<![\w,.@#$/-])"
)
# After such a word too, a number that something is counted by at once: "called NOOR's phone
# nineteen times", "placed to her phone nine calls". "Phone 2 calls" and "item 3" stay a name.
_EACH_ONE = r"(?:(?:separate|different|distinct|more|phone|telephone|text) )*"
_NAME_OF_ONE = "".join(
    rf"(?<!\b(?-i:{w}) )"
    for w in "Phone PHONE Telephone TELEPHONE Device DEVICE Account ACCOUNT Line LINE Report REPORT"
    " Number NUMBER".split()
)
_A_COUNT = (
    rf"(?:{_NOT_A_COUNT}|(?<![\w,.@#$/-])(?<!\bitem )(?<!\bexhibit )(?<!\bcase )(?:"
    rf"(?=(?:{NUMBER}|(?:half )?a dozen|{_LOOSELY}) {_EACH_ONE}(?:times|occasions)\b)"
    rf"|(?=(?-i:[a-z]+(?:[- ][a-z]+)?) {_EACH_ONE}(?:calls|messages|texts)\b)"
    rf"|{_NAME_OF_ONE}(?=\d+ {_EACH_ONE}(?:calls|messages|texts)\b)))"
)
_UNITS = r"(?:sec(?:ond)?s?|min(?:ute)?s?|h(?:ou)?rs?|days?|w(?:ee)?ks?|months?|years?)"
_DID = r"(?:exchang|trad|shar|receiv|plac|post)ed|sent|had|made|got|were|was|are|of"
_COUNT = re.compile(
    rf"{_A_COUNT}(?P<n>{NUMBER}|(?:half )?a dozen|a pair of|both|{_LOOSELY}"
    r"|(?-i:the)(?= pair of))\s+"
    rf"(?!{_UNITS}\b|and\b|or\b|to\b)(?:(?!\d|and\b|no\b|(?:{_DID})\b|{_UNITS}\b"
    rf"|(?:{_NOUN})s\b)[\w'-]+\s+){{0,4}}?"
    rf"(?P<noun>{_NOUN})\b(?!-)(?!\s+(?:{_NOUN})\b)",  # "ten text messages" are messages
    re.I,
)
_PLURAL = re.compile(r"s$", re.I)
# before a number of four figures or more that stands for how many: "there were 1500 messages"
_MANY = re.compile(
    r"(?:^|[.;:] |\b(?:were|was|are|is|had|has|have|total of|sum of|some|about|around|over|nearly"
    r"|almost|roughly|approximately|exactly|only|than|least|most|all|the|these|those|and"
    r"|(?:hold|contain|show|list|log|record|store|include|make|place|send|receive|exchange|trade"
    r"|extract|recover|find|count)(?:s|e?d)?|held|shown|made|sent|found|got|logged|logging"
    r"|containing|holding|including|totall?ing|numbered) )$",
    re.I,
)
# a number that something is counted by, in a form that `counts` may not read: "one hundred times"
_SEEN = re.compile(
    rf"(?<![\w,.@#$/-])(?:{NUMBER}(?: or so|[- ]odd|[- ]plus)"
    rf"|(?:an?|{NUMBER}) (?:dozen|hundred|thousand|score)(?: or so|[- ]odd|[- ]plus)?)"
    rf"(?: of)? {_EACH_ONE}"
    r"(?:times|occasions|calls|messages|texts|voicemails)\b(?! (?:as|the|more|that)\b)",
    re.I,
)
# "numbered nine", "came to three", "the number of calls ... was seven"
_NUMBERED = re.compile(
    rf"\b(?P<noun>{_NOUN})\b(?:(?!\b(?:that|which|said|for)\b)[^.;:])*?\b(?:number(?:ed|ing)"
    rf"|total(?:l?ed|l?ing)|c[ao]me to"
    rf"|amounted to|add(?:ed|ing) up to) (?:(?!{NUMBER}\b)[a-z]+ ){{0,3}}?(?P<n>{NUMBER})"
    rf"(?=\s*(?:$|[,.;:)]|(?:and|in all|in total|calls|messages|texts|times)\b))"
    rf"|\bnumber of (?:[\w'-]+ )?(?P<noun2>{_NOUN})\b[^.;:]*?\b(?:was|were|is|came to|reached"
    rf"|totall?ed|stood at) (?:(?!{NUMBER}\b)[a-z]+ ){{0,3}}?(?P<n2>{NUMBER})"
    r"(?=\s*(?:$|[,.;:)]|and\b))"
    rf"|\b(?P<noun3>{_NOUN})\b[^.;:]*?,? (?P<n3>{NUMBER}) (?:in (?:number|all|total)|altogether)\b",
    re.I,
)
_WEEKDAYS = "monday tuesday wednesday thursday friday saturday sunday".split()
# "each day", "every morning", "twice a day": every such day of the period must have as many
_DAILY = re.compile(
    rf"\b(?P<on>(?:each|every)(?: of the (?:(?:{NUMBER}) )?| single | )|(?:a|an|per) )"
    rf"(?P<u>days?|mornings?|afternoons?|evenings?|nights?|weekday|weekend|{'|'.join(_WEEKDAYS)}"
    r"|hour|week|month)\b(?! (?:later|before|after|earlier|ago|prior|or|apart)\b)",
    re.I,
)
_DAY_AFTER_DAY = re.compile(r"\bday (?:after|by|in,?(?: and)?) day\b", re.I)
_OFTEN = re.compile(  # what stands before "a day": how many times
    rf"\b(?:(?P<w>once|twice|thrice)|(?P<n>{NUMBER}|{_LOOSELY}) (?:(?:\w+ )?"
    r"(?P<noun>times|calls?|messages?|texts?)))(?P<gap> (?:to (?:the )?\S+ |on )?|\s+)$",
    re.I,
)
# "QUILL's third call to NOOR": there are three at least
_NTH = "third fourth fifth sixth seventh eighth ninth tenth eleventh twelfth".split()
_AN_NTH = re.compile(
    rf"\b(?P<n>{'|'.join(_NTH)}) (?:\w+ )?(?P<noun>calls?|messages?|texts?)\b", re.I
)
# "on four separate days": the days on which the records stand
_DAYS = re.compile(
    r"\b(?:on|spread (?:over|across|out over)) (?:at least |more than |about |some )?"
    rf"(?P<n>{NUMBER}|{_LOOSELY})"
    r" (?:(?:separate|different|distinct|consecutive|successive|straight) )*"
    rf"(?:days|mornings|afternoons|evenings|(?P<weekday>{'|'.join(_WEEKDAYS)})s)\b",
    re.I,
)
# "calls with six different people", "twelve people called": the other sides of what is counted
_PARTIES = re.compile(
    rf"{_NOT_A_COUNT}(?<!\bthe )(?<!\bthese )(?<!\bthose )(?P<n>{NUMBER}|{_LOOSELY})\s+"
    r"(?:(?:different|separate|distinct|unique|other|individual|telephone|phone|cell) )*"
    r"(?P<noun>people|persons|individuals|numbers|callers|senders|contacts|correspondents)\b",
    re.I,
)
_PARTIES_AFTER = re.compile(
    r"\b(?:(?P<by>from|by)|with|to|called|phoned|telephoned|dialed|texted|messaged|contacted|rang)"
    r"(?: (?:at least|more than|about|some|around|a total of|up to|over|fewer than|less than))? $",
    re.I,
)
_PARTIES_DID = re.compile(
    r"^ (?:(?:had|then|each|also) )?(?:called|phoned|telephoned|texted|messaged|wrote|sent|posted"
    r"|left|rang|contacted|tried)\b",
    re.I,
)
_NOT_THEIRS = re.compile(  # "a group chat with five people", "used by two people"
    r"\b(?:groups?|chat|thread|conversation|channel|used|shared|held|saved|stored|members?)\b"
    r"[^.;,]{0,20}$",
    re.I,
)
# what the files of a message are called, counted only where somebody sent them
_ATTACHED = re.compile(r"^(?:files?|attachments?|videos?|screenshots?|documents?)$", re.I)
_SENDING = re.compile(r"\b(?:sen[dt]\w*|receiv\w+|shar\w+|exchang\w+|forward\w+|attach\w*"
                      r"|post(?:ed|ing)|got)\b", re.I)  # fmt: skip
_TIMES = re.compile(
    r"\b(?P<n>twice|thrice)\b"
    r"|(?<!\bat )(?<!\bthan )\b(?P<m>once)\b(?=\s*(?:$|[,.;:]|(?:on|at|by|from|and|that|during|in"
    r"|with|over|between|before|after|until|till|up|since|as of|around|about|within|throughout"
    r"|for|beginning|starting|ending|prior|following|circa|no|just|shortly"
    r"|well|as|through|past|leading|ahead|each|late|early|overnight|not|some\w+"
    r"|(?:an?|the|this|that|last) \w+)\b))",
    re.I,
)
# "two incoming and one outgoing", "three of them from ORLOV", "six were sent by DIAZ"
_SHORT = re.compile(
    rf"{_NOT_A_COUNT}(?P<n>{NUMBER}|both|all|each|every one|none)\s+"
    r"(?P<of>of\s+(?:them|these|those|which|(?:the|those|these)\s+(?:\w+\s+)?(?:calls|messages"
    r"|texts"
    r"|entries|voicemails|\w+))\s+)?"
    r"(?:(?:that\s+)?(?:were|was|are|is|being|came|went|had been|having been)\s+)?(?:an?\s+)?"
    r"(?P<how>incoming|outgoing|missed|answered|unanswered|voicemails?\b|video|voice|audio"
    r"|in\s+each\s+direction|(?:placed|sent|made)\s+by\s+each"
    r"|each\s+way|from|to|by|with|via|over|sent|placed|made|received|dialed|back|in\s+return)\b",
    re.I,
)
# "placed two of them and received two"
_BARE = re.compile(
    rf"{_NOT_A_COUNT}(?P<n>{NUMBER}|both)\s+of\s+(?:them|these|those|which)\b"
    rf"|\b(?:received|placed|sent|got|made|missed|answered)\s+(?P<m>{NUMBER})(?=\s*(?:$|[,.;:]"
    rf"|(?:and|back)\b))",
    re.I,
)
# "NOOR placed the other four", "the remaining three came from NOOR"
_OTHERS = re.compile(
    rf"\bthe (?:other|remaining) (?P<n>{NUMBER})(?=\s*(?:$|[,.;:]|(?:and|were|was|came|went|from|to"
    r"|by|being|had|have|are)\b))",
    re.I,
)
_BOTH_EACH = re.compile(r"^\s+each\b(?! (?:day|week|time|of)\b)", re.I)  # "twice each"
_LIST = re.compile(r":(?!\d)")  # "holds three messages: one at noon, two at night"
# "a message with three photos": the files of one record
_IN_ONE = re.compile(
    r"\b(?:message|text|imessage|post|reply|email)\b[^.,;:]{0,30}?"
    r"\b(?:contain\w*|with|holding|holds|held|carrying|carried|of|attaching|attached|had)\s+$",
    re.I,
)
_EACH_WAY = re.compile(r"\b(?:each (?:direction|way)|by each)$", re.I)
_MORE = re.compile(  # "two more", "three further calls", and no "two more boxes"
    rf"\b({NUMBER}) (?:(?:more|further|additional) (?:(?:[\w-]+ ){{0,2}}?(?:{_NOUN})\b|times\b)"
    r"|(?:more|others|further)\b(?=\s*(?:$|[,.;:]|(?:came|were|was|went|followed|from|to|by|on|at"
    r"|and|that|the|over|between|within|in)\b)))",
    re.I,
)
_A_ONE = re.compile(r"\b(?:an?|one) (?:[\w-]+ ){0,3}?(call|voicemail|message|text)\b", re.I)
_COMPARES = re.compile(r"^\s*(?:more|fewer|less) than\b", re.I)
_SENTENCE = re.compile(
    r"(?<!\bMr)(?<!\bMs)(?<!\bMrs)(?<!\bDr)(?<!\bNo)(?<!\b[A-Z])[.!?][\"”')]*\s+(?=[\"“'(]?[A-Z\d])"
    r"|[;\n]\s*"
)
# "both texts arrived", "the two calls": the ones just spoken of, not a number that was found
_THOSE = re.compile(r"(?:\b(?:those|these|the|his|her|their)\s+$)|^both\b", re.I)
_ONE_WORD = re.compile(rf"\b(?:{'|'.join(_ONES[2:])})\b")
_OPENS_SENTENCE = re.compile(rf"(?:^|(?<=[.;] ))(?:{'|'.join(_ONES[2:])})(?= [a-z])", re.I)


def unnamed(claim: str, bare: str) -> str:
    """A claim whose names were blanked, with the numbers put back that a name has too: "DFIR Two
    placed two calls", "Two texts came"."""
    for m in (*_ONE_WORD.finditer(claim), *_OPENS_SENTENCE.finditer(claim)):
        bare = bare[: m.start()] + m[0] + bare[m.end() :]
    return bare


_TITLED = re.compile(
    r"\b(?:chat|group|channel|thread|conversation)\b[^.,;]{0,12} (?:titled|entitled|named|called"
    r"|labell?ed) [^,.;:()]+",
    re.I,
)
_JOINT = re.compile(
    r"[,:(]|\s(?:and|but|while|plus|with|as well as|of which|following|followed by|preceded by)\s"
    r"|\s[—–-]\s",
    re.I,
)
# What starts to speak of one of the records just counted, or of another matter
_ONE_OF = re.compile(
    r"[,:(]?\s*(?:and |with |but )?(?:only |just )?(?:the |his |her |its )?(?:first|second"
    r"|third|fourth|fifth|last|earlier|later|initial|final|latter|former|longest|shortest|longer"
    r"|shorter|earliest|latest|other|others|another|remaining)\b"
    r"(?! (?:\w+ )?(?:seconds?|minutes?|hours?|days?|nights?|weeks?|months?|half|part)\b)"
    rf"|[,:(]?\s*(?:and |with |but )?\b(?:one|{NUMBER}|some|most|none|neither) of (?:which|them"
    r"|these|those|whom|the)\b"
    # another event beside them: "both photos came before the call"
    rf"|\s(?:\w+\s+)?(?:the|a|an|his|her|their)\s+(?!same\b)(?:[\w'-]+\s+){{0,3}}?"
    r"(?:call|message|text|voicemail|photo|picture)\b"
    # "called twice, and LIND called back": what another person did then (a name may be blanked)
    r"|,? (?:and|but|then|before|after|while)\s+(?:(?-i:[A-Z])[\w'’-]*\s+|\s{3,}+)+"
    r"(?:(?:then|also|later|had) )?(?:called|phoned|rang|texted|wrote|sent|replied|answered"
    r"|responded|returned|left|received|missed)\b"
    # "that is, two more than the other report lists"
    rf"|[,(]?\s*(?:that is\b|(?:{NUMBER} )?(?:more|fewer|less) than\b)"
    r"|\bincluding\b|\bamong (?:them|which)\b|\bafter which\b|\bbefore (?:which|that)\b",
    re.I,
)
# "the longest of the five calls in May was that of ...": from there on it is said of that one
_ONE_OF_THEM = re.compile(
    r"\b(?:longest|shortest|longer|shorter|first|second|third|fourth|last|earliest|latest|final"
    r"|only one|one|other) of (?:the|his|her|their|these|those|its) $",
    re.I,
)
_SAID_OF_IT = re.compile(
    r"[,:(]|\s(?:lasting|lasted|was|were|is|which|that|ran|running|took|taking|came|coming|began"
    r"|had|has|went|occurred|stood)\b",
    re.I,
)
_OF_THEM_ALL = re.compile(
    r"(?:both|all) (?:were |was )?(?:sent |placed |made )?(?:from|to|by|with)$", re.I
)
_OPENS_WITH = re.compile(r"\b(?:beginning|starting|opening|ending|closing) with $", re.I)

LOOSE = re.compile(
    r"\b(?:(?P<min>more than|at least|over|no (?:fewer|less) than|not (?:fewer|less) than"
    r"|(?:excess|upwards|minimum) of|exceed(?:s|ed|ing)?)"
    r"|(?P<max>fewer than|less than|under|up to|as many as|(?:no|not) more than|at most"
    r"|(?:a )?maximum of)"
    r"|(?P<about>about|around|approximately|roughly|nearly|almost|some))(?: \w+)?\s*$",
    re.I,
)
_STRICT = re.compile(r"^(?:more than|over|exceed\w*|fewer than|less than|under|excess of)", re.I)
_CALLED = re.compile(
    r"\b(?:call(?:ed|s|ing)?|phoned?|telephoned?|dial(?:l?ed)?|rang|ring"
    r"|connected)\b",
    re.I,
)
_WROTE = re.compile(r"\b(?:text(?:ed|s|ing)?|messag(?:ed?|es|ing)|wrote|writes|writing)\b", re.I)


def of_a_call(said: str) -> bool:
    """Whether some words speak of a call."""
    return bool(_CALLED.search(said))


@dataclass(frozen=True)
class Count:
    """One count of a claim: its number, where it stands, and the words that say what it counts."""

    n: int
    at: int  # where the number stands in the claim
    said: str  # as the claim writes it
    noun: str = ""  # calls, messages, or "" for either
    bound: str = ""  # min, max or about; "" for exactly
    strict: bool = False
    scope: tuple[int, int] = (0, 0)  # the words about this count alone
    above: Count | None = None  # the count this one is a share of, or whose subject it keeps
    short: bool = False  # it names no noun of its own
    each_way: bool = False
    every: bool = False  # "all of them": what is said of each record counted before
    member: bool = False  # "one of them": at least one, not one in all
    head: tuple[int, int] = (0, 0)  # the words before the first count of the sentence
    days: bool = False  # it counts the days its records stand on
    weekday: int = -1  # and only those that are such a one, "on five Tuesdays"
    parties: str = ""  # it counts the other sides, "sent" where it counts those who sent
    whole: bool = False  # what it counts stands before it: "the calls to NOOR numbered nine"
    files: bool = False  # it counts files, of which a message may hold more than one
    more: int = 0  # "two more": so many beside those counted before, which `n` takes in


def counts(claim: str, flat: str) -> list[Count]:
    """The counts of a claim. `flat` is the claim with its quotes, days, times, numbers of a
    telephone and bracketed figures blanked, every other character in its place."""
    found: dict[int, Count] = {}
    for m in _COUNT.finditer(flat):
        if _COMPARES.match(flat[m.end("n") :]):
            continue
        if re.fullmatch(r"\d{4,}", m["n"]) and not _MANY.search(flat[: m.start("n")]):
            continue  # "from 22000 came two codes": a short code or a year
        if re.search(r"\b(?:contact|saved|stored|phone ?book|address)\b", m[0], re.I):
            continue  # core/audit/claim_content.py counts what a phone saves
        if (_value(m["n"]) == 1) == bool(_PLURAL.search(m["noun"])):
            continue  # "both phones logged a call"
        noun = next(k for k, rx in _NOUNS.items() if re.fullmatch(rx, m["noun"], re.I))
        said = " ".join(m[0].split())
        if _ATTACHED.match(m["noun"]) and not _SENDING.search(_clause_at(flat, m.start())):
            continue
        if noun == _TEXT and _VOICEMAIL.search(said):
            noun = _CALL
        files = bool(_FILES.fullmatch(m["noun"]))
        found[m.start("n")] = replace(_count(m, said, noun or _verb(said)), files=files)
    for m in _DAYS.finditer(flat):
        of = _WEEKDAYS.index(m["weekday"].casefold()) if m["weekday"] else -1
        said = flat[m.start("n") : m.end()]
        found[m.start("n")] = replace(_count(m, said, ""), days=True, weekday=of)
    for m in _PARTIES.finditer(flat):
        before, near = flat[: m.start()], _clause_at(flat, m.start())
        after, did = _PARTIES_AFTER.search(before), _PARTIES_DID.match(flat[m.end() :])
        if _value(m["n"]) < 2 or not (after or did) or not did and _NOT_THEIRS.search(before):
            continue
        by_phone = re.search(r"\bby (?:tele)?phone\b", near, re.I)
        if noun := _CALL if by_phone else _verb(near):
            sent = did or after and after["by"] or m["noun"].casefold() in ("callers", "senders")
            found.setdefault(
                m.start("n"),
                replace(_count(m, " ".join(m[0].split()), noun), parties="sent" if sent else "far"),
            )
    for m in _TIMES.finditer(flat):
        aside = re.search(r"\(([^()]*)$", flat[: m.start()])
        if aside and not (_verb(aside[1]) or re.search(rf"\b(?:{_NOUN})\b", aside[1], re.I)):
            continue  # "a code (given twice)": of what one message says
        n = {"twice": 2, "thrice": 3}.get((m["n"] or "").casefold(), 1)
        found[m.start()] = Count(n, m.start(), m[0])
    for m in _NUMBERED.finditer(flat):
        k = next(k for k in ("n", "n2", "n3") if m[k])
        noun = next(x for x, rx in _NOUNS.items() if re.fullmatch(rx, m["noun" + k[1:]], re.I))
        noun = _CALL if noun == _TEXT and _VOICEMAIL.search(m[0]) else noun
        found.setdefault(m.start(k), Count(_value(m[k]), m.start(k), m[k], noun, whole=True))
    taken = [(c.at, c.at + len(c.said)) for c in found.values()]
    for m in _SHORT.finditer(flat):
        at = m.start("n")
        if any(a <= at < b for a, b in taken) or re.match(r"\w+ to \d", claim[at:]):  # days
            continue
        if re.fullmatch(r"\d{4,}", m["n"]):
            continue  # "525288 from 729725": a code
        if _OPENS_WITH.search(flat[:at]):  # "beginning with one that was received"
            continue
        n = -1 if m["n"].casefold() in ("all", "each", "every one", "none") else _value(m["n"])
        if m["n"].casefold() == "none" or (n < 0 and not m["of"] and m["n"].casefold() != "all"):
            continue
        said = " ".join(m[0].split())
        found[at] = Count(
            n,
            at,
            said,
            short=True,
            member=n == 1 and bool(m["of"]),
            each_way=bool(_EACH_WAY.search(said)),
        )
    for m in _BARE.finditer(flat):
        k = "n" if m["n"] else "m"
        if _value(m[k]) > 1 and not any(a <= m.start(k) < b for a, b in taken):
            found.setdefault(m.start(k), Count(_value(m[k]), m.start(k), m[k], short=True))
    for m in _AN_NTH.finditer(flat):
        noun = _CALL if m["noun"].casefold().startswith("call") else _TEXT
        n = 3 + _NTH.index(m["n"].casefold())
        found.setdefault(m.start(), Count(n, m.start(), m[0], noun, "min"))
    for m in _OTHERS.finditer(flat):
        found[m.start()] = Count(_value(m["n"]), m.start(), m[0], short=True)
        found.pop(m.start("n"), None)
    for m in _MORE.finditer(flat):
        n = _value(m[1])
        found[m.start()] = Count(-2 - n, m.start(), m[0], short=True, more=n)
    return _placed(claim, flat, [found[k] for k in sorted(found)])


_SHARE = re.compile(
    r"\b(?:half|an? (?:third|quarter|fifth)|(?:two|three|four)[- ](?:thirds|quarters|fifths)"
    r"|[\w.]+(?: percent|%)) of (?:the|his|her|their|all|those|these|\S+'s?) (?:[\w'-]+ ){0,3}?"
    rf"(?:{_NOUN})\b",
    re.I,
)


def without_counts(claim: str, flat: str) -> str:
    """The claim with the numbers of its counts blanked, every other character in its place."""
    for c in counts(claim, flat):
        flat = flat[: c.at] + " " * len(c.said) + flat[c.at + len(c.said) :]
    return flat


def _clause_at(flat: str, at: int) -> str:
    """The sentence that a place stands in."""
    a = max((m.end() for m in _SENTENCE.finditer(flat) if m.end() <= at), default=0)
    return flat[a : next((m.start() for m in _SENTENCE.finditer(flat, at)), len(flat))]


def _count(m: re.Match[str], said: str, noun: str) -> Count:
    vague = _VAGUE.get(" ".join(m["n"].casefold().split()))
    return Count(_value(m["n"]), m.start("n"), said, noun, "min" if vague and vague[1] else "")


def _value(word: str) -> int:
    w = " ".join(word.casefold().split())
    if w in _VAGUE:
        return _VAGUE[w][0]
    fixed = {"a dozen": 12, "half a dozen": 6, "a pair of": 2, "the": 2, "both": 2}
    return fixed[w] if w in fixed else number(w)


_AFTER_THOSE = re.compile(r"\b(?:following|followed by|preceded by|after|before) $", re.I)


def _placed(claim: str, flat: str, found: list[Count]) -> list[Count]:
    """Each count with the words that are its own and the count it is a share of."""
    ends = [0, *(m.end() for m in _SENTENCE.finditer(claim)), len(flat)]
    out: list[Count] = []
    for k, c in enumerate(found):
        lo = max(e for e in ends if e <= c.at)
        hi = min(e for e in ends if e > c.at)
        before = [x for x in found[:k] if x.at >= lo]
        after = [x for x in found[k + 1 :] if x.at < hi]
        while after and c.n > 1 and not c.short and _OF_THEM_ALL.match(after[0].said):
            if after[0].said[:4].casefold() == "both" and c.n != 2:
                break
            after = after[1:]  # "two texts, both from LIND": his are the two
        a = _cut(flat, before[-1].at + len(before[-1].said), c.at) if before else lo
        led = _AFTER_THOSE.search(flat, lo, c.at)
        if not before and led and (_CALLED.search(flat, lo, led.start())
                                   or _WROTE.search(flat, lo, led.start())):  # fmt: skip
            a = c.at  # "placed a call to 0171, following two missed calls"
        b = _cut(flat, c.at + len(c.said), after[0].at) if after else hi
        b = max(b, c.at + len(c.said)) if after else b
        if m := _ONE_OF.search(flat, c.at + len(c.said), b):
            b = m.start() + len(m[0]) - len(m[0].lstrip())  # a day before it is this count's own
        if m := _LIST.search(flat, c.at + len(c.said), b):
            b = m.start()
        if _ONE_OF_THEM.search(flat[lo : c.at]):
            if m := _SAID_OF_IT.search(flat, c.at + len(c.said), b):
                b = m.start()
        if re.match(r"both\b", c.said, re.I) and (
            m := _TOLD_OF.search(flat, c.at + len(c.said) + 1, b)
        ):
            b = m.start()  # "both times saying that ...": what the two said is counted nowhere
        above = next((x for x in reversed(out) if not x.short), None)
        n, noun = c.n, c.noun
        if above is None and n < -1 and (m := _A_ONE.search(flat, lo, c.at)):
            # "a call from ORLOV, followed by two more"
            noun = _CALL if m[1].casefold().startswith(("call", "voice")) else _TEXT
            above = Count(1, m.start(), m[0], noun, scope=(lo, _cut(flat, m.end(), c.at)))
        if c.short:
            if above is None and c.more:  # "two more calls", beside those told of one by one
                n, noun = (
                    c.more,
                    next(
                        (k for k, x in _NOUNS.items() if re.search(rf"\b(?:{x})$", c.said, re.I)),
                        "",
                    ),
                )
                c = replace(c, n=n, noun=noun, bound="min", short=False, more=0)
            elif above is None:
                continue  # nothing says what is counted
        if c.short and above:
            c = replace(c, every=n == -1)
            a = c.at if c.every else a
            n = above.n if n == -1 else above.n + (-2 - n) if n < -1 else n
            noun = above.noun
        elif not noun:
            near = flat[lo:hi]
            noun = _verb(flat[a:b]) or _verb(near) or _last_verb(flat[lo : c.at])
        ahead = re.sub(r"\badd\w* up to $", "", flat[lo : c.at], flags=re.I)  # no bound
        loose = not c.days and LOOSE.search(ahead)
        loose = (
            loose or c.days and LOOSE.search(re.sub(r"\b(?:over|across) $", "", flat[lo : c.at]))
        )
        bound = next((x for x in ("min", "max", "about") if loose and loose[x]), c.bound)
        if re.search(r"\b(?:first|last|next|final|other|initial) $", flat[lo : c.at], re.I):
            bound = "min"  # "the first two messages": some of however many there are
        whole = bool(re.search(r"\bof (?:the|these|those) $", flat[lo : c.at], re.I))
        if whole and any(x.n == n and x.noun in (noun, "") and x.at >= lo for x in out):
            continue  # "called three times, the longest of the three calls": counted before
        if whole:  # "two of the four messages": the four are all there are, whoever sent them
            a, before = c.at, []
        out.append(
            replace(
                c,
                n=n,
                noun=noun,
                scope=(a, b),
                head=(a if whole else lo, before[0].at if before else a),
                above=above if c.short or before else None,
                bound="min" if c.member else bound,
                strict=bool(loose and _STRICT.match(loose[0])),
            )
        )
    return out


def _cut(flat: str, a: int, b: int) -> int:
    """Where the words of one count end and those of the next begin."""
    joints = list(_JOINT.finditer(flat, a, b))
    return joints[-1].start() if joints else b


def _verb(said: str) -> str:
    call, text = _CALLED.search(said), _WROTE.search(said)
    return _CALL if call and not text else _TEXT if text and not call else ""


_CALLED_AND_WROTE = re.compile(
    rf"(?:{_CALLED.pattern}) (?:and|or|and/or) (?:{_WROTE.pattern})"
    rf"|(?:{_WROTE.pattern}) (?:and|or|and/or) (?:{_CALLED.pattern})",
    re.I,
)


def _last_verb(said: str) -> str:
    """Calls or messages, by the last verb before a count: "texted him ... and called him twice"
    counts calls, and "texted and called him twice" either."""
    if _CALLED_AND_WROTE.search(said):
        return ""
    call, text = (max((m.start() for m in x.finditer(said)), default=-1) for x in (_CALLED, _WROTE))
    return "" if call == text else _CALL if call > text else _TEXT


# ---------------------------------------------------------------- what is counted

_SENT = (
    r"called|phoned|telephoned|dialed|dialled|rang|texted|messaged|told|asked|sent|wrote(?: to)?"
    r"|placed|made|left|tried(?: to (?:call|reach|contact))?|attempted|contacted|reached|posted"
    r"|forwarded|(?:video[- ])?called|FaceTimed|initiated|transmitted"
    r"|(?:(?:was|is|be|been|seen|then) )*(?:calling|phoning|dialing|texting|messaging|writing)"
)
_GOT = (
    r"received|got|missed|took|answered|ignored|declined|rejected|accepted|picked up|did not"
    r"|had missed|was (?:called|sent|texted)|were (?:called|sent|texted)"
)
_ADVERB = r"(?:(?:then|also|later|again|next|first|only|had|has|have|just|and) )*"
_ITS = r"(?:'s? (?:[\w-]+ ){0,2}?(?:accounts?|number|phone|side|user|iphone|device|line))?"
_FILED = r"(?:logg|record|show|list|h[eo]ld|contain|regist|reflect|stor|captur|indicat)"
_NOW = r"(?:calls|phones|dials|rings|texts|messages) (?:the )?"  # "QUILL calls LIND twice"
_FROM = (
    rf"@ {_NOW}(?=\x02)",
    rf"@{_ITS}(?: \([^)]*\))? {_ADVERB}(?:{_SENT})\b",
    r"\b(?:sent|placed|made|written|left|dialed|initiated|posted) by (?:the )?@",
    r"\b(?:\d+|" + "|".join(_ONES[1:]) + r") by (?:the )?@",  # "12 sent by ORLOV and 11 by DIAZ"
    r"@ left (?:an? )?(?:\w+ )?(?:voice ?mails?|messages?)\b",
    r"\bfrom (?:the (?:user of |number |account |contact )?)?@",
    rf"@'s? (?:(?!phone|line|number|log|report|{_FILED})[\w-]+ ){{0,3}}?"
    r"(?:calls?|messages?|texts?|voicemails?)\b"
    r"(?! (?:log|history|records?|with|between))",
)
_TO = (
    rf"(?:\x03|\bphone) {_NOW}@",
    rf"@{_ITS}(?: \([^)]*\))? {_ADVERB}(?:{_GOT})\b",
    r"\b(?:to|(?:received|missed) by) (?:the (?:user of |number |account |contact )?)?@"
    r"(?! (?:sent|placed|wrote))",
    r"\bleft (?:an? )?(?:\w+ )?(?:voice ?mails?|messages?) for (?:the )?@",
    rf"\b(?:{_SENT}) (?:the (?:user of |number |account |contact )?)?@",
)
_SHORT_WAY = re.compile(
    rf"^\W*(?:and |but )?{NUMBER} (?:was |were |of (?:them|which) )?"
    r"(placed|made|dialed|sent|received)\b(?! by)",
    re.I,
)
_LEADS = re.compile(r"^[\s,:(]*(?:and|but|then)\s+", re.I)
# "between March 2 and March 10" is a period, and no two people; "the exchange ran" is no verb
_TWO = (
    r"between(?! (?:(?:on|about|around|approximately|the|early|late|\w+day),? )*(?:\d|noon\b"
    r"|midnight\b|(?:jan|feb|mar|apr|may|june?|july?|aug|sep|oct|nov|dec)[a-z]*\.? \d))"
    r"|(?<!the )(?<!that )(?<!an )exchang\w+|each other|one another|to (?:or|and) from"
    r"|from (?:or|and) to"
)
_BOTH_WAYS = re.compile(rf"\b(?:{_TWO})\b", re.I)
_MARK = "\x02[^\x03]*\x03"  # a name, as Counter.marked writes it
# "with DIAZ and LIND", "DIAZ and LIND placed": and no pair who "had five calls"
_A_LIST = re.compile(
    rf"\b(?:with|to|from|for|by|{_SENT}) (?:both |the |either )*{_MARK}(?:'s)?,? (?:and|or) \x02"
    rf"|\x03, \x02|{_MARK}(?:'s)?,? (?:and|or) {_MARK} {_ADVERB}(?:{_SENT}|{_GOT})\b",
    re.I,
)
# A record said to stand in the file of a phone: "ORLOV's log shows", "TABLET recorded", "logged on
# ORLOV's phone". A name alone is a phone's only when it is a phone that is called so (`in_file`).
_ITS_FILE = r"'s? (?:[\w-]+ ){0,3}?(?:phone|report|log|logs|history|records|extraction|device)\b"
_IN_FILE = re.compile(
    (
        # what it does itself, and not "a call to TABLET logged at noon"
        r"(?<!\bto )(?<!\bfrom )(?<!\bwith )(?<!\bby )(?<!\bbetween )(?<!\band )(?<!\bthe )"
        rf"(?:\bthe )?@(?P<its>{_ITS_FILE})?"
        r" (?:(?:also|itself|still|only|both|too) )?(?:logs?|logged|record(?:ed|s)?|shows?|showed"
        r"|holds?|lists?|listed|contains?|registered|reflects?)\b"
        rf"|\b(?:(?:recorded|logged|listed|stored|held|shown|appear\w*) (?:on|in|by)"
        r"|(?:report|logs?|extraction|history) (?:of|on|from|for)|records? on|according to)"
        rf" (?:the )?@(?P<its2>{_ITS_FILE})?"
    ).replace("@", _MARK),
    re.I,
)


def in_file(marked: str, phones: set[str]) -> Iterator[tuple[re.Match[str], str]]:
    """Each phone, or person with a phone, whose file the words say that a record stands in; the
    names are written as `Counter.marked` does."""
    for m in _IN_FILE.finditer(marked):
        n = re.findall(r"\x02([^\x03]*)\x03", m[0])[0]
        if m["its"] or m["its2"] or n in phones:
            yield m, n


_ENDING = re.compile(r"\bend(?:ing|s|ed)? (?:in |with )?(\d{3,4})\b", re.I)
_VIDEO = re.compile(r"\bvideo\b", re.I)
_VOICE = re.compile(r"\b(?:voice|audio)\b", re.I)
_OWN_TEXT = re.compile(r"\b(?:text messages?|texts|texted)\b", re.I)
_KINDS = re.compile(r"\b(iMessage|SMS|MMS|RCS)s?\b")
_FILES = re.compile(
    r"\b(?:pictures?|images?|photos?|photographs?|files?|attachments?|videos?|screenshots?"
    r"|documents?)\b",
    re.I,
)
_MISSED = re.compile(
    r"\b(?:missed|unanswered|(?:not|never|nobody|no one) (?:be |was |were )?(?:answered|picked up)"
    r"|did not (?:answer|pick up)|without (?:an )?answer)\b",
    re.I,
)
_TAKEN = re.compile(
    r"(?<!not )(?<!never )(?<!one )(?<!nobody )\b(?:answered|connected|picked up|completed)\b", re.I
)
_VOICEMAIL = re.compile(r"\bvoice ?mails?\b", re.I)
# How a call went, where it is said of the calls counted: "missed three calls", "three calls that
# were missed", and not "three calls, missed ones included" or "three calls after the video".
_HOW = re.compile(
    r"\b(?:missed|unanswered|answered|connected|completed|incoming|outgoing|video|voice|audio"
    r"|voice ?mails?)\b",
    re.I,
)
_HOW_BEFORE = re.compile(r"\s*(?:(?:only|just|at least|about|some|another|all|all of the) )?", re.I)
_HOW_OF_NOUN = re.compile(rf"\s*(?:\w+ )?(?:{_NOUN})\b", re.I)
_SAID_OF = re.compile(
    r"(?:\b(?:was|were|is|are|be|been|being|went|came|all|both|each|none|neither|not|never|nobody"
    r"|no one|that|which|by|via|over|as)|\()(?: (?:also|then))?(?: \w+,? (?:and|or|nor|but))? ?$",
    re.I,
)
_LASTING = re.compile(
    rf"\b(?:(?<=calls )of|(?<=call )of|(?<=voicemail )of|lasting"
    r"|that lasted|(?<!of )which lasted|longer than|each lasted|ran)\s+(?:for )?"
    rf"(?P<b>over|more than|at least|longer than|under|less than|shorter than|up to)?\s*"
    rf"(?P<n>{NUMBER}|an?)[ -](?P<u>second|minute|hour)s?\b",
    re.I,
)
_IN_A_CHAT = re.compile(
    r"\b(?:chat|thread|conversation|channel)\b[^.;]{0,90}?\b(?:includ|contain|h[eo]ld"
    r"|ha[sd]\b|consist|show|carri|comprise)"
    r"|\b(?:in|of|within) (?:the|that|this|his|her|their|an?|one) (?:[\w'’-]+ ){0,3}?"
    r"(?:chat|thread|conversation|channel)\b",
    re.I,
)
_SAME = re.compile(r"\bthe same (?:number|caller|person|account|contact|party)\b", re.I)
_DIFFERENT = re.compile(
    r"\b(?:different|separate|distinct) (?:telephone |phone )?"
    r"(?:numbers?|callers?|people|persons?|accounts?|contacts?|part(?:y|ies))\b",
    re.I,
)
# a term of the document's for a person: "CW-1", "the SOURCE", and no phone or thing it names
_TERM = re.compile(
    r"(?<![\w-])(?:(?!(?:UTC|GMT|ITEM|EXHIBIT|[A-Z]*PHONE|[A-Z]*DEVICE|ACCOUNT|COUNT)-)[A-Z]{2,}-\d+"
    r"|(?<=[Tt]he )[A-Z]{3,}(?! (?:[A-Z]+ )*(?:[A-Z]*PHONE|DEVICE|ACCOUNT|NUMBER|LINE)))(?![\w-])"
)
_CAPITALISED = re.compile(r"[A-Z\d@+]")
_NAMELESS = re.compile(
    r"\b(?:(?:no|none|not|neither)\b[^.;]{0,30}\b(?:named?s?|numbers?|callers?|identif\w+)"
    r"|no (?:\w+ )?(?:caller|number|name|sender|one is named)|(?:unknown|unidentified|withheld"
    r"|blocked|private|unnamed) (?:\w+ )?(?:callers?|numbers?|senders?|part(?:y|ies)|lines?))\b",
    re.I,
)
_LIMITS = re.compile(  # what a message says, which no search but one for its words can keep to
    r"\b(?:about|regarding|concerning|mention\w*|read(?:s|ing)?|stat\w+|asking|said|saying|says"
    r"|contain\w*|with the words?|that (?:open|begin|start)\w*|(?:for|in|with|of) which|whose"
    r"|without|with no|no text|blank|empty|in a row|consecutive|back[- ]to[- ]back|succession)\b",
    re.I,
)


_NEUTRAL = re.compile(  # "answered or not", "in either direction": of all there are
    r"\b(?:whether|regardless|included|including|counting|combined|either|directions?|ways?)\b",
    re.I,
)


@dataclass(frozen=True)
class Period:
    """The days and hours that some words of a claim count over."""

    holds: Callable[[Any], bool | None]  # None where no day is named, so that nothing tells
    bounded: bool = False  # it says for every record with a time whether it is in or out
    first: date | None = None  # its first and last day, where the claim gives them a year
    last: date | None = None
    loose: bool = False  # the words may speak of hours that `holds` does not read
    silent: bool = False  # no day that code can derive: every record there is counts
    unread: bool = False  # the words count days from a day, and how many is not read
    hinted: bool = False  # some word of the claim may yet say when, as "that night" does
    also: tuple[Period, ...] = ()  # the days of each other fair reading of the same words
    vague: int = 0  # how many of them, from the first, are of words such as "early March"
    listed: tuple[date, ...] = ()  # each day the words name, when they name more than one alone


Periods = Callable[[int, int], Period]
Asked = Sequence[tuple[bool, dict[str, str]]]  # searches: whether over messages, their filters


@dataclass
class Counted:
    """The records that fit a count: how few and how many they may be, and those that name nobody
    where the count names somebody."""

    low: int = 0
    high: int = 0
    twins: int = 0
    blank: list[str] = field(default_factory=list)
    groups: list[list[Any]] = field(default_factory=list)
    unsure: int = 0  # how many of them may stand on another day, in a phone's unknown zone


class Counter:
    """Counts the records of one case for the words of a claim."""

    def __init__(self, search: RecordSearch) -> None:
        self.search = search
        self.who = WhoCheck(search)
        self._names: dict[tuple[Any, ...], tuple[set[str], set[str], set[str], bool]] = {}

        # the document the claim is from, and what the names that only it explains stand for
        self.document: str | None = None
        self.terms: frozenset[str] = frozenset()  # those of the claim that it gives a number
        self._labels: dict[tuple[str | None, str], frozenset[str]] = {}
        self.each_day: set[tuple[str, str]] = set()  # the "every day" that the records do hold

    # ------------------------------------------------------------ names of the document's own

    def labels(self, said: str) -> list[tuple[int, int, str]]:
        """Where the words name somebody by a term that only the document explains: "CW-1", "the
        SOURCE", each as the term in small letters."""
        taken = self.search.named_in(said)
        return [
            (*m.span(), m[0].casefold()) for m in _TERM.finditer(said)
            if not any(a < m.end() and m.start() < b for a, b, _ in taken)
            and (m[0][-1].isdigit() or self.given(m[0].casefold()))
        ]  # fmt: skip

    def given(self, term: str) -> frozenset[str]:
        """The numbers and names that the document gives a term."""
        if (self.document, term) not in self._labels:
            got = claim_terms.given(self.document or "", term, self.search.known)
            self._labels[self.document, term] = frozenset(got)
        return self._labels[self.document, term]

    def _termed(self, term: str, side: set[str]) -> bool:
        return any(claim_terms.same(v, n) for v in self.given(term) for n in side if len(n) > 3)

    def unknown(self, said: str, rows: Sequence[Any]) -> str:
        """A term that the words name somebody by, when no record at hand is known to be that one's
        and the records are with more than one: who is counted is then not known. "" if none."""
        far = {frozenset(self.sides(r)[r.direction == "outgoing"] - self.sides(r)[2]) for r in rows}
        if self.document is None or len(far) < 2:
            return ""
        on = self.names_on(rows)
        for a, b, term in self.labels(said):
            if term not in on:
                return said[a:b]
        return ""

    def held_daily(self, words: str) -> list[str]:
        """The "every day" and "each evening" of a part that its records do hold."""
        return [said for part, said in self.each_day if part == words]

    def on_day(self, r: Any, unit: str = "day") -> date | None:
        """The day a record stands on, when it stands in that part of it."""
        zone = self.search.zone(r.device_id)
        if not r.ts or not zone:
            return None
        at = r.ts.astimezone(zone)
        a, b = {"morning": (4, 12), "afternoon": (12, 18), "evening": (17, 24)}.get(unit, (0, 24))
        if unit == "night":
            return (
                at.date()
                if at.hour >= 18
                else (at - timedelta(days=1)).date()
                if at.hour < 5
                else None
            )
        return at.date() if a <= at.hour < b else None

    # ------------------------------------------------------------ one record's sides

    def sides(self, r: Any) -> tuple[set[str], set[str], set[str], bool]:
        """What the sender and the receiver of a record are called, what its phone is called, and
        whether the record leaves the other side blank."""
        k = r.sides, r.group, r.direction, r.device_id, self.document, self.terms
        if k not in self._names:
            sent, got = self.search.who(r)
            first, others = r.sides
            sent = sent | (self.search.shown_as(first) if first else set())
            got = got.union(*(self.search.shown_as(x) for x in others))
            blank = not others if r.direction == "outgoing" else first is None
            if peer := self.search.chat_account(r):
                got, blank = got | self.search.called(peer) | self.search.shown_as(peer), False
            own, out = self.search.held_by(r.id), r.direction == "outgoing"
            mine = {t for t in self.terms if self._termed(t, own | self.search.own_numbers([k[3]]))}
            sent = (
                sent | {t for t in self.terms if self._termed(t, sent)} | (mine if out else set())
            )
            got = got | {t for t in self.terms if self._termed(t, got)} | (set() if out else mine)
            self._names[k] = sent, got, own | mine, blank
        return self._names[k]

    def _named(self, said: str, sides: set[str]) -> list[tuple[int, int, str]]:
        """Where the words name a person, a number or an account: one the case knows, or a saved
        or displayed name that is on a side of the records at hand."""
        said = _TITLED.sub(lambda m: " " * len(m[0]), said)  # a chat's title is in the record
        here = [x for x in self.search.named_in(said) if self._is_name(said, x)]
        known = self.search.known
        here = [x for x in here if x[2] in known or x[2] in sides or x[2].isdigit()]
        return sorted((*here, *(x for x in self.labels(said) if self.given(x[2]))))

    @staticmethod
    def _is_name(said: str, x: tuple[int, int, str]) -> bool:
        first = said[x[0]]
        if _ONE_WORD.fullmatch(said[x[0] : x[1]].casefold()):
            return False  # "Two texts came", where somebody is "DFIR Two"
        return bool(_CAPITALISED.match(first) or re.search(r"[\d_@]", x[2]) or first in "\"'")

    def lumped(self, claim: str, c: Count, got: Counted) -> bool:
        """Whether a count of declined calls rests on a mark that stands for missed ones too."""
        said = c.said + " " + claim[c.scope[0] : c.scope[1]]
        said += claim[c.above.scope[0] : c.above.scope[1]] if c.above and c.every else ""
        return bool(re.search(r"\b(?:declined|rejected)\b", _bare(said), re.I)) and any(
            self.search.lumps_missed(g[0].id) for g in got.groups
        )

    def went_so(self, claim: str, span: tuple[int, int], rows: Sequence[Any]) -> bool:
        """Whether some words of a claim name nobody but a sender and a receiver, read from the
        sentence they stand in, and each record went from that one to that one."""
        on = self.names_on(rows)
        a = max(claim.rfind(". ", 0, span[0]) + 1, 0)
        b = claim.find(". ", span[1])
        own = {n for _, _, n in self._named(claim[slice(*span)], on)}
        ways = _named_ways(self.marked(claim[a : b if b >= 0 else None], on))
        if not own or not ways or not all(ways) or not own <= {*ways[0], *ways[1]}:
            return False
        return all(
            set(ways[0]) <= sent and set(ways[1]) <= got
            for sent, got, _, _ in map(self.sides, rows)
        )

    def names_on(self, rows: Iterable[Any]) -> set[str]:
        """What the sides and the phones of some records are called."""
        return set().union(*(s | g | h for s, g, h, _ in (self.sides(r) for r in rows)), set())

    # ------------------------------------------------------------ the count

    def fitting(
        self, claim: str, c: Count, rows: Iterable[Any], period: Period, on: set[str] | None = None
    ) -> Counted:
        """The records that fit what a count says it counts, in the period of its words. `on` is
        what the sides of the records at hand are called, when these are looked for beside them."""
        rows = [r for r in rows if not c.noun or bool(r.group) == (c.noun == _TEXT)]
        a, b = c.scope
        said = claim[a:b]
        on = self.names_on(rows) if on is None else on
        names = self._named(said, on)
        ending = _ENDING.findall(said)
        far = [n for n in names if not all(n[2] in self.sides(r)[2] for r in rows)]
        up, whole = c.above, said
        while up and not far and not ending:  # "two calls with ORLOV, one of them missed"
            more = claim[up.scope[0] : up.scope[1]]
            whole = more + "\n" + whole
            here = self._named(more, on)
            far = [n for n in here if not all(n[2] in self.sides(r)[2] for r in rows)]
            ending = _ENDING.findall(more)
            up = up.above
        keep, blank, unsure, out_of = [], [], set(), []
        # '"Hello," once, and "Test," twice': of the words right before it
        quoted = _QUOTE_ONCE.search(claim[: c.at]) if c.said.casefold() in _HOW_OFTEN else None
        only = quoted[1].strip(" .,") if quoted else ""
        for r in rows:
            in_ = period.holds(r)
            if in_ is False and self.search.zone(r.device_id):
                out_of.append(r)
            if only and _plain(only) not in _plain(getattr(r, "text", "") or ""):
                continue
            if in_ is False or not self._is_so(r, claim, c, whole, on):
                continue
            if in_ is None and period.bounded and r.ts is not None:
                unsure.add(r.id)
            if _NAMELESS.search(_bare(said)):  # "two calls that name no caller"
                fits: bool | None = self.sides(r)[3]
            else:
                fits = self._is_theirs(r, claim, c, said, whole, ending, on)
            if fits is None:
                blank.append(r.id)
            elif fits:
                keep.append(r)
        if blank and _IN_A_CHAT.search(claim[max(c.head[0], 0) : b] + "\n" + whole):
            # what one chat holds is counted whoever each message of it names
            left = [r for r in rows if r.id in blank]
            if len({r.group for r in (*keep, *left)}) == 1:
                keep, blank = [*keep, *left], []
        if keep and all(self.sides(r)[3] for r in keep) and not _NAMELESS.search(whole):
            # nobody the case knows is named, but somebody may be: "her supplier called twice"
            if self.who.unstored(_bare(whole), (0, len(_bare(whole))), keep):
                keep, blank = [], [r.id for r in keep]
        if unsure:  # the copy on a phone whose zone is known tells the day
            keep = [
                r
                for r in keep
                if r.id not in unsure or not any(self._one_event([r], [o]) for o in out_of)
            ]
        out = self._different(keep)
        out.blank = blank
        out.unsure = sum(all(r.id in unsure for r in g) for g in out.groups)
        said = _bare(whole)
        if re.search(r"\bincoming\b", said, re.I) and re.search(r"\bmissed\b", claim, re.I):
            # a missed call came in too: "one missed and one incoming" may leave it out
            if not c.above or not _MISSED.search(claim[a:b]):
                out.low -= sum(1 for g in out.groups if g[0].direction == "missed")
        far_sides = [frozenset((s if g[0].direction != "outgoing" else t) or {g[0].id})
                     for g in out.groups for s, t, *_ in (self.sides(g[0]),)]  # fmt: skip
        if _SAME.search(said) and len(set(far_sides)) > 1:
            out.low = out.high = 0
        if _DIFFERENT.search(said) and len(set(far_sides)) < len(far_sides):
            out.low = out.high = len(set(far_sides))
        if c.files and c.n == sum(len(self.search.files_of(g[0])) for g in out.groups):
            out.low = out.high = c.n
        if c.parties:
            self._parties(c, out)
        if c.days:
            out.low = out.high = len({self._day(g[0]) for g in out.groups})
        return out

    def undated(
        self, claim: str, c: Count, beside: Sequence[Any], when: Period, on: set[str] | None = None
    ) -> list[str]:
        """The records with no usable time that may be among those counted over a period: of a phone
        and a kind that stand beside them, and not of another app, way or person than the claim
        says. Nobody can tell whether they fall in it."""
        if not when.bounded or not self.search.undated:
            return []
        phones = {(r.device_id, bool(r.group)) for r in beside}
        rows = [r for r in self.search.undated if (r.device_id, bool(r.group)) in phones]
        apps = apps_named(self.search.apps, claim)
        rows = [r for r in rows if not apps or any(_says_app(r.app, x) or r.app == x for x in apps)]
        if not rows:
            return []
        got = self.fitting(claim, c, rows, when, self.names_on(beside) if on is None else on)
        return list(dict.fromkeys([*(r.id for g in got.groups for r in g), *got.blank]))

    def _parties(self, c: Count, out: Counted) -> None:
        """Counts who stands on the other side, or who sent, in place of the records: a person
        with two numbers is one of "six people" and may be two of "six numbers"."""
        people, lines, own = set(), set(), set()
        for r in (g[0] for g in out.groups):
            first, others = r.sides
            ours = r.direction == "outgoing"
            if ours and c.parties == "sent":
                own.add(first or r.device_id)
                continue
            for x in others if ours else (first,):
                if x is None:
                    out.blank.append(r.id)
                    continue
                name = self.search.names.account_names[x].identifier
                line = re.sub(r"\D", "", name.partition("@")[0])[-10:]
                line = line if len(line) >= 7 else name
                lines.add(line)
                people.add(frozenset(self.search.tied(x)[0]) or line)
        out.low, out.high, out.twins = len(people), len(lines) + len(own), 0

    def _day(self, r: Any) -> date | None:
        return r.ts.astimezone(self.search.zone(r.device_id)).date() if r.ts else None

    @staticmethod
    def _how(claim: str, c: Count) -> str:
        """The words of a count without those on how a call went that are not said of the calls it
        counts."""
        end = c.at + len(c.said)
        before, after = claim[c.scope[0] : c.at], claim[end : c.scope[1]]

        def ahead(m: re.Match[str]) -> str:
            rest = before[m.end() :]
            of = _HOW_BEFORE.fullmatch(rest) or c.whole and _HOW_OF_NOUN.match(rest)
            return m[0] if of else " "

        def behind(m: re.Match[str]) -> str:
            return m[0] if _SAID_OF.search(after[: m.start()]) else " "

        return f"{_HOW.sub(ahead, before)}{c.said}{_HOW.sub(behind, after)}"

    def _is_so(self, r: Any, claim: str, c: Count, whole: str, on: set[str]) -> bool:
        """Whether a record is of the way, the kind, the app, the length and the phone counted."""
        s, said = self.search, claim[slice(*c.scope)]
        if c.weekday >= 0 and ((d := self._day(r)) is None or d.weekday() != c.weekday):
            return False
        went = self._how(claim, c)
        ways = {w.casefold() for w in re.findall(r"\b(?:incoming|outgoing)\b", went, re.I)}
        if len(ways) == 1 and r.direction.replace("missed", "incoming") not in (*ways, "unknown"):
            return False
        if m := _SHORT_WAY.match(said):  # "one placed and one received", from the phone's own log
            out = m[1].casefold() in ("placed", "made", "dialed", "sent")
            if (
                r.direction == ("incoming" if out else "outgoing")
                or out
                and r.direction == "missed"
            ):
                return False
        kind = s.kind_of(r)
        if r.group:
            if (
                (m := _KINDS.search(said))
                and kind != m[1].casefold()
                and (kind or not s.by_text(r))
            ):
                if m[1].casefold() not in r.app.casefold():
                    return False
            if (c.files or _FILES.search(c.said)) and not s.files_of(r):
                return False
        else:
            missed, taken = _MISSED.search(went), _TAKEN.search(went)
            if re.search(r"\b(?:neither|none)\b", went, re.I):
                taken = None  # "neither of his two calls was picked up"
            if missed and not taken and r.direction != "missed":
                return False
            if taken and not missed and not (r.direction != "missed" and r.duration_s
                                             and kind != "voicemail"):  # fmt: skip
                return False
            if _VOICEMAIL.search(went) and kind != "voicemail":
                return False
            for rx, k in ((_VIDEO, "video"), (_VOICE, "voice")):
                if rx.search(went) and kind and kind != k:
                    return False
            if (m := _LASTING.search(said)) and not _of_length(r.duration_s, m):
                return False
        apps = apps_named(s.apps, whole)
        if apps and re.search(r"\bcodes?\b", c.said, re.I):  # "two codes, one for Signal"
            apps = {a for a in apps if apps_named([a], _FOR_AN_APP.sub(" for ", whole))}
        if apps and not any(_says_app(r.app, x) or r.app == x for x in apps):
            return False
        if r.group and not apps and _OWN_TEXT.search(said) and not s.by_text(r):
            return False
        for _, n in in_file(self.marked(whole, on), s.phones):
            if n in s.phones and n not in self.sides(r)[2]:
                return False
        return True

    def marked(self, said: str, on: set[str]) -> str:
        """The words with every name written as a mark, so that a form can stand around it."""
        out, at = [], 0
        for a, b, n in self._named(said, on):
            out += [said[at:a], f"\x02{n}\x03"]
            at = b
            if out[-2][-1:] in ('"', "“") and (m := re.match(r"[.,]?[\"”]", said[b:])):
                out[-2], at = out[-2][:-1], b + m.end()  # by "DIAZ Two."
        return _plain("".join((*out, said[at:])))

    def _is_theirs(self, r: Any, claim: str, c: Count, said: str, whole: str,
                   ending: list[str], on: set[str]) -> bool | None:  # fmt: skip
        """Whether a record is between the people counted, the way the words say; None when it
        leaves blank who that was."""
        sent, got, own, blank = self.sides(r)
        head = claim[c.head[0] : c.head[1]] if c.above or c.short else ""
        texts = [said]
        if not c.every:  # "ORLOV placed two and received one", "ORLOV sent two texts and a photo"
            who = [head[a:b] for a, b, _ in self._named(head, on)][:1]
            texts += [f"{x} {re.sub(_LEADS, '', said)}" for x in who] + [head + " " + said]
        marked = self.marked(whole, on)
        names = [n for n in re.findall(r"\x02([^\x03]*)\x03", marked)]
        far = [n for n in dict.fromkeys(names) if n not in own]
        numbers = [x for x in (r.sides[0], *r.sides[1]) if x]
        for d in ending:
            if not any(self.search.holds_number(x, d) for x in numbers):
                if not any(o.endswith(d) for o in self.search.own_numbers({r.device_id})):
                    return None if blank else False
        if far and blank:  # whoever else its chat has, the record leaves that side blank
            return None
        sides = sent | got
        there = [n in sides for n in far]
        if far and not any(there):
            return False
        if len(far) > 1 and not all(there) and not any(n in own for n in names):
            # "ADEYEMI called LIND" on a third phone: both must be there, unless they are a list
            if _BOTH_WAYS.search(marked) or not _A_LIST.search(marked):
                return False
        if far and r.direction == "unknown" and not (r.sides[0] and r.sides[1]):
            return None
        for text in texts:
            ways = _named_ways(self.marked(text, on))
            for side, who in ((sent, ways[0]), (got, ways[1])) if ways else ():
                if who and side and not any(n in side for n in who):
                    return False
            if ways:
                break
        return True

    def _different(self, rows: Sequence[Any]) -> Counted:
        """How many different events the records are: a copy on another phone or in another app
        counts once, and an app's own note of a call may count or not."""
        groups, twins, notes = self.search.different(rows)
        joined: list[list[Any]] = []
        for g in groups:  # two phones' clocks may be further apart than two copies of one file
            near = (h for h in reversed(joined[-40:]) if self._one_event(h, g))
            if h := next(near, None):
                h += g
            else:
                joined.append(list(g))
        n = len(joined)
        merged = sum(len({r.device_id for r in g}) < len(g) for g in joined)
        twins = max(0, twins - merged)
        return Counted(low=max(0, n - twins - notes), high=n - twins, twins=twins, groups=joined)

    def _one_event(self, h: list[Any], g: list[Any]) -> bool:
        x, r = h[0], g[0]
        if not x.group and not r.group and x.device_id == r.device_id and x.app == r.app:
            # no phone starts two calls of one app the same way within five seconds
            near = bool(x.ts and r.ts and abs(x.ts - r.ts) <= timedelta(seconds=5))
            return near and x.direction == r.direction and self.sides(x) != self.sides(r)
        if {y.device_id for y in h} & {y.device_id for y in g} or bool(x.group) != bool(r.group):
            return False
        if not x.ts or not r.ts or abs(x.ts - r.ts) > timedelta(seconds=60) or x.app != r.app:
            return False
        if x.group and x.text != r.text:
            return False
        a, b = self.sides(x), self.sides(r)
        return bool(a[0] & b[0]) and bool(a[1] & b[1])


def _named_ways(marked: str) -> tuple[list[str], list[str]] | None:
    """Who the words say sent the records and who got them; None when they do not say."""
    text = marked.replace("the \x02", "\x02")
    out = []
    for forms in (_FROM, _TO):
        hits: list[str] = []
        for f in forms:
            for m in re.finditer(f.replace("@", _MARK), text, re.I):
                hits += re.findall(r"\x02([^\x03]*)\x03", m[0])[-1:]
                # "from ORLOV and DIAZ": a list goes with its first name
                rest = text[m.end() :]
                while m[0].endswith("\x03") and (
                    x := re.match(r",? (?:and |or )?\x02([^\x03]*)\x03(?! \w+ed\b)", rest)
                ):
                    hits.append(x[1])
                    rest = rest[x.end() :]
        out.append(list(dict.fromkeys(hits)))
    if _BOTH_WAYS.search(text):
        return None
    return (out[0], out[1]) if any(out) else None


def _of_length(held: int | None, m: re.Match[str]) -> bool:
    if held is None:
        return False
    want = number(m["n"]) * {"s": 1, "m": 60, "h": 3600}[m["u"][0].casefold()]
    b = (m["b"] or "").casefold()
    if b in ("over", "more than", "at least", "longer than"):
        return held >= want
    if b:
        return held <= want
    return abs(held - want) <= max(10, want // 2)


_PLAIN_APP_WORDS = frozenset(
    "android app business call calls chat chats direct for google instant line lite live mail me"
    " message messages messenger microsoft mobile my native phone pro secret session signal text"
    " the video voice web".split()
)


def _says_app(app: str, said: str, short: bool = False) -> bool:
    """Whether the words name an app: by its name, or, when `short`, by a word of a longer one
    that is no plain word ("Kik" for Kik Messenger)."""
    words = re.findall(r"[^\W_]+", app)
    if not words or app.casefold() in ("phone", "tel", "unknown", "messages", "sms", "line app"):
        return False
    full = r"[\W_]*".join(map(re.escape, words))
    case = 0 if app.casefold() in ("line", "signal", "session", "teams", "discord") else re.I
    form = rf"(?:{full}|{full.upper()}|{full.title()})" if not case else full
    if re.search(rf"(?<![\w.@]){form}(?!\w|\.\w)(?!'s (?:phone|account))", said, case):
        return True
    own = [w for w in words if len(words) > 1 and w.casefold() not in _PLAIN_APP_WORDS]
    return short and any(
        re.search(rf"(?<![\w.@])(?:{re.escape(w)}|{w.upper()})(?!\w|\.\w)", said) for w in own
    )


def apps_named(apps: Iterable[str], said: str) -> set[str]:
    """The apps that some words name, by their whole name before a word of it."""
    apps = list(apps)
    return {a for a in apps if _says_app(a, said)} or {a for a in apps if _says_app(a, said, True)}


def _plain(s: str) -> str:
    return " ".join(s.casefold().replace("’", "'").replace("‘", "'").split())


def _bare(s: str) -> str:
    return re.sub(r"[\"“][^\"“”]*[\"”]", " ", s)


# ---------------------------------------------------------------- the check


def miscounted(
    counter: Counter, claim: str, flat: str, span: tuple[int, int], finding: str,
    cited: Sequence[Any], found: Sequence[Any] | None, period: Periods, logged: bool,
    asked: Asked = (), plain: Callable[[str], bool] = lambda said: False,
    beside: Sequence[Any] = (),
) -> str:  # fmt: skip
    """Why a part's counts are not as it says, or "". `span` is the part's place in the claim,
    `found` the records its searches find (None: it gives no search over messages or calls),
    `beside` what every part of the answer cites, `logged` whether the claim counts what the files
    hold, not what happened, `asked` those searches, and `plain` whether a log is told in no other
    words than these."""
    claim, flat = of_them_all(claim), of_them_all(flat)
    every = counts(claim, flat)
    mine = [c for c in every if span[0] <= c.at < span[1]]
    here = [c for c in mine if not _in_report(claim, c)]
    if finding == "shown":
        for c in mine:
            if c not in here and not _written(c, cited):
                return f"{c.said!r}: who counts them is not read, and no message it cites gives it"
    said: list[str] = []
    differ = False
    if finding != "differs" and (m := _not_read(claim, flat, span, every)):
        return f"{m!r} counts something in a form that code does not read, so it is open"
    counter.terms = frozenset(t for _, _, t in counter.labels(claim) if counter.given(t))
    wide = _Wide(counter, claim, flat, asked, plain, period, min((c.at for c in every), default=0))
    by_words = any(f.get("text") for _, f in asked)
    counter.each_day.clear()
    for rate in _rates(claim, flat, span):
        here = [c for c in here if not rate.a <= c.at < rate.b]
        why, fits = _daily(rate, wide, claim, cited, found, finding, logged)
        if why:
            return why
        differ |= not fits
        counter.each_day.add((claim[slice(*span)], rate.said.casefold()))
    here = [
        x for c in here for x in (
            (replace(c, noun=_CALL), replace(c, noun=_TEXT))
            if not c.noun and _BOTH_EACH.match(flat[c.at + len(c.said) :]) else (c,)
        )
    ]  # fmt: skip
    if (m := _SHARE.search(flat, *span)) and not reported(_told_before(claim, m.start())):
        return f"{m[0]!r} is a share of records that nobody has counted here: open"
    for c in here:
        if c.more and c.above and _months_of(claim, c) - _months_of(claim, c.above):
            c = replace(c, n=c.more, more=0, above=None, short=False)  # "and two more in March"
        if c.member and finding == "differs":
            continue
        if re.search(r"\b(?:those|these) $", claim[: c.at], re.I):
            continue  # "between those two messages": no count, but the ones just told of
        if BETWEEN_THOSE.search(claim[: c.at]):
            continue  # "between those two messages": they are told of before, not counted here
        if _FILES.search(c.said) and _IN_ONE.search(claim[: c.at]):
            held = {len(counter.search.files_of(r)) for r in cited}
            if finding == "shown" and c.n not in held:
                said.append(f"no record it cites lists {c.n} files: how many it held is open")
            differ |= c.n not in held
            continue
        base = list({r.id: r for r in (*(found or ()), *cited)}.values())
        if c.noun:
            base = [r for r in base if bool(r.group) == (c.noun == _TEXT)]
        if found is not None and c.n == 1 and not c.short and _just_one(claim, c):
            continue
        when = period(*c.scope)
        whens = (when, *when.also)
        vague = whens[: when.vague + 1] if when.vague else ()
        if c.above and re.match(r"both|all", c.said, re.I):  # "two calls: ...; both missed"
            whens += (period(*c.above.scope),)
        readings = [(rows, when) for when in whens for rows in wide.readings(c, base, when, cited)]
        if lost := counter.unknown(claim[slice(*c.head)] + claim[slice(*c.scope)], base):
            return (
                f"{c.said!r}: whom the document means by {lost!r} is not read, and the records are"
                " with more than one: search the number it gives them, else the count is open"
            )
        if found is None:
            n = c.more or c.n
            if n > len({r.id for r in cited}) and finding == "shown":
                # "in the first of two calls ...; the second": the other stands in another part
                rows = list({r.id: r for r in beside}.values())
                if len(counter.fitting(claim, c, rows, readings[0][1]).groups) == n:
                    continue
            if n == 1 or not base or c.bound == "max" and len(readings[0][0]) == len(base):
                if c.n > 5 and finding == "shown" and not c.bound:
                    return f"the claim counts {c.said!r}: give the search that finds them"
                continue
            those = _THOSE.search(claim[max(0, c.at - 8) : c.at]) or _THOSE.search(c.said)
            if not c.bound and (n > 5 or n > len({r.id for r in cited})):
                if not those:
                    said.append(f"the claim counts {c.said!r}: give the search that finds them")
                continue
            if those:
                readings = [(base, w) for w in whens]  # the ones just spoken of, which it cites
        times = any(f.get("after") or f.get("before") for _, f in asked)
        loose = [
            i
            for when in whens[:1]
            for i in counter.undated(claim, c, base, replace(when, bounded=when.bounded or times))
        ]
        if loose and finding == "shown" and c.bound != "min":
            return _no_time(c.said, loose)
        own = c.n > 1 and not (c.bound or c.above or c.more)
        if finding == "shown" and found is not None and own:
            many = [wide.with_alike(c, base, cited, when) for when in whens]
            if all(x > c.n for x, _ in many):
                return (
                    f"the claim counts {c.said!r}, and the files hold {many[0][0]} in the days it"
                    f" names: {many[0][1]} reads as those it cites do. Search all of those days"
                    " with no narrower filter: more than the claim counts differs"
                )
        whys, of = [], []  # why each reading does not fit, and the days it was read over
        limited = not by_words and wide.limited(c)
        for rows, when in readings:
            got = counter.fitting(claim, c, rows, when, wide.on(base))
            if finding == "shown" and c.n > 1 and counter.lumped(claim, c, got):
                return (
                    f"{c.said!r}: this report has more than one word for a call nobody took, and"
                    " the import reads them all as missed, so how many were missed or declined is"
                    " open"
                )
            # of calls all counted, a share that is smaller than claimed misses no record
            whole = c.above if c.short and found is not None else None
            settled = whole and whole.n == wide.all_of(whole, rows, base)
            whys.append(_verdict(c, got, finding, logged or bool(settled)))
            of += [when] * (len(whys) - len(of))
            if loose and got.high < c.n <= got.high + len(loose) and c.bound != "max":
                whys[-1] = whys[-1] or _no_time(c.said, loose)
            if finding != "shown":
                continue
            if c.more:  # "two more", and it cites those two
                whys.append(_verdict(replace(c, n=c.more), got, finding, logged))
                of.append(when)
            # "five texts mentioning the van": which others do is not read; a call has no words
            if limited and c.noun != _CALL and c.bound != "max":
                mine = counter.fitting(claim, c, cited, when, wide.on(base))
                whys.append(_verdict(c, mine, finding, logged))
                of.append(when)
        # what one fair reading of the words fits, another does not take away; but "early March" may
        # end on the 7th or on the 15th, and a number is shown only when it is that of each
        why = "" if finding == "shown" and "" in whys else next(filter(None, whys), "")
        if not why and finding == "shown":
            per = [[y for x, y in zip(of, whys, strict=True) if x is when] for when in vague]
            why = next((ys[0] for ys in per if ys and "" not in ys), "")
        if not why and finding == "shown" and found is not None:
            why = wide.kept(c, whens[0])
        differ |= not why
        if why:
            said.append(why)
    if finding == "differs":
        return "" if differ or not said else said[0]
    return said[0] if said else ""


def _no_time(said: str, loose: Sequence[str]) -> str:
    """Why a count, or an end, of the records of a period is open when some have no time."""
    return (
        f"{said!r} is of the records of a period, and {len(loose)} of that kind (such as"
        f" {loose[0]}) with no usable time may belong to it, so it is open"
    )


def end_undated(
    counter: Counter, claim: str, at: int, said: str, rows: Sequence[Any], period: Periods
) -> str:
    """The same for "the longest", "the first" and the like at a place in the claim, which speak of
    every record of the period, or ""."""
    lo = max((m.end() for m in _SENTENCE.finditer(claim) if m.end() <= at), default=0)
    hi = next((m.start() for m in _SENTENCE.finditer(claim) if m.start() > at), len(claim))
    # the way and the length are those of the one record, not of what it is compared with
    c = Count(1, at, "", bound="min", scope=(at, at), head=(lo, lo))
    loose = counter.undated(claim, c, rows, period(lo, hi))
    return _no_time(said, loose) if loose else ""


def _months_of(claim: str, c: Count) -> set[str]:
    """The months, or else the days of the week, that a count's own words name."""
    return {m[0].casefold() for m in _A_MONTH.finditer(claim[slice(*c.scope)])}


def _told_before(claim: str, at: int) -> str:
    """The sentence of a claim up to a place in it, its quotes as \\x00."""
    said = re.sub(r"[\"“][^\"“”]*[\"”]", lambda m: "\0" * len(m[0]), claim[:at])
    return said[max((m.end() for m in _SENTENCE.finditer(said)), default=0) :]


def _in_report(claim: str, c: Count) -> bool:
    """Whether a count of calls or messages is one that somebody is said to have written of."""
    return (
        bool(c.noun)
        and bool(re.search(rf"\b(?:{_NOUNS[c.noun]})$", c.said, re.I))
        and (reported(_told_before(claim, c.at)))
    )


def _written(c: Count, cited: Sequence[Any]) -> bool:
    """Whether a message it cites writes the number itself."""
    texts = [r.text or "" for r in cited if r.group]
    if re.match(r"both\b", c.said, re.I) and any(re.search(r"\bboth\b", t, re.I) for t in texts):
        return True
    return any(number(m[0]) == c.n for t in texts for m in _A_NUMBER.finditer(t))


_A_NUMBER = re.compile(rf"(?<![\w.,]){NUMBER}(?![\w]|[.,]\d)", re.I)


def _not_read(claim: str, flat: str, span: tuple[int, int], every: Sequence[Count]) -> str:
    """A number of times, calls or messages that no count of the claim reads, or ""."""
    for m in _SEEN.finditer(flat, *span):
        if reported(_told_before(claim, m.start())):
            continue
        if any(c.at < m.end() and m.start() < c.at + len(c.said) for c in every):
            continue
        if re.fullmatch(rf"one {_EACH_ONE}\w+", m[0], re.I):
            continue
        if not re.search(r"\b(?:of|between|both|item|exhibit) (?:the |those |these )?$",
                         flat[: m.start()], re.I):  # fmt: skip
            return m[0]
    if m := _IS_THE_NUMBER.search(flat, *span):
        return m[0]
    return ""


_IS_THE_NUMBER = re.compile(  # "14 was the number of calls on ITEM 1"
    rf"(?<![\w,.@#$/-]){NUMBER} (?:was|is|were|are) (?:the|its|his|her|their) (?:\w+ )?"
    r"(?:number|total|count|sum|tally)\b",
    re.I,
)


@dataclass(frozen=True)
class _Rate:
    """So many on every such day of the claim's period: "twice a day", "each evening"."""

    n: int
    bound: str  # min, max or "" for exactly
    unit: str
    said: str
    a: int  # where the words for it stand
    b: int
    noun: str
    scope: tuple[int, int]


_TOLD = re.compile(  # "wrote that he worked every day"
    r"\b(?:wr[io]te?|told|said|says|ask\w*|repl\w+|comment\w*|stat(?:ed|ing)|message)\b[^.;]*"
    r"\b(?:that|whether|if|to (?!the\b)[a-z]+|would|could)\b",
    re.I,
)


def _rates(claim: str, flat: str, span: tuple[int, int]) -> list[_Rate]:
    out = []
    for m in (*_DAILY.finditer(flat, *span), *_DAY_AFTER_DAY.finditer(flat, *span)):
        lo = max((x.end() for x in _SENTENCE.finditer(claim) if x.end() <= m.start()), default=0)
        hi = next((x.start() for x in _SENTENCE.finditer(claim, m.end())), len(claim))
        near, often = flat[lo:hi], _OFTEN.search(flat[lo : m.start()])
        first = (m.groupdict().get("on") or "day").split()[0].casefold()
        if first in ("a", "an", "per") and not often:
            continue  # "a day later", "a morning call"
        if not often and m.groupdict().get("u", "").casefold() in ("hour", "week", "month"):
            continue  # what "every" and "each" may rest on is claim_reach.py's to say
        if _TOLD.search(flat[lo : m.start()]):
            continue
        noun = _verb(near) or (_CALL if re.search(r"\b(?:tele)?phone\b", near, re.I) else "")
        if not often and not (noun or re.search(rf"\b(?:{_NOUN}|contact)\b", near, re.I)):
            continue
        n, bound = 1, "min"
        if often:
            word = (often["w"] or "").casefold()
            n = {"once": 1, "twice": 2, "thrice": 3}.get(word) or _value(often["n"])
            loose = LOOSE.search(flat[lo : lo + often.start()])
            bound = next((x for x in ("min", "max", "about") if loose and loose[x]), "")
            if loose and _STRICT.match(loose[0]):
                n += {"min": 1, "max": -1}.get(bound, 0)
        unit = (m.groupdict().get("u") or "day").casefold()
        a = lo + often.start() if often else m.start()
        out.append(_Rate(n, bound, unit, m[0], a, m.end(), noun, (lo, hi)))
    return out


def _daily(
    x: _Rate, wide: _Wide, claim: str, cited: Sequence[Any], found: Sequence[Any] | None,
    finding: str, logged: bool,
) -> tuple[str, bool]:  # fmt: skip
    """Why the records do not hold as many on every such day of the claim's period, or "", and
    whether they do."""
    unit = x.unit if x.unit in _WEEKDAYS else x.unit.rstrip("s")
    when = wide.period(*x.scope)
    if finding != "differs" and (
        unit in ("hour", "week", "month", "weekend") or not (when.first and when.last)
    ):
        return f"{x.said!r}: code cannot tell which days are meant, so it is open", False
    if not (when.first and when.last) or (when.last - when.first).days > 400:
        return "", False
    base = list({r.id: r for r in (*(found or ()), *cited)}.values())
    kinds = {bool(r.group) for r in base}
    noun = x.noun or (_CALL if kinds == {False} else _TEXT if kinds == {True} else "")
    base = [r for r in base if not noun or bool(r.group) == (noun == _TEXT)]
    c = Count(x.n, x.a, "", noun, bound=x.bound or "min", scope=x.scope, head=(x.scope[0],) * 2)
    days = [when.first + timedelta(days=k) for k in range((when.last - when.first).days + 1)]
    if when.listed and x.said.casefold().startswith("each"):  # "23 Apr and 27 Apr ... each day"
        days = [*when.listed]
    if unit in _WEEKDAYS or unit == "weekday":
        days = [d for d in days if (d.weekday() < 5 if unit == "weekday"
                                    else _WEEKDAYS[d.weekday()] == unit)]  # fmt: skip
    short = ""
    for rows in wide.readings(c, base, when, cited):
        got = wide.counter.fitting(claim, c, rows, when, wide.on(base))
        held = [wide.counter.on_day(g[0], unit) for g in got.groups]
        many = [held.count(d) for d in days]
        if (
            all(k >= x.n for k in many) if x.bound == "min"
            else all(k <= x.n for k in many) and x.n in many if x.bound == "max"
            else all(abs(k - x.n) <= (x.bound == "about") for k in many)
        ) and not (x.bound != "min" and got.twins):  # fmt: skip
            if finding == "differs":
                return f"the records hold as many on every one of its days as {x.said!r} says", True
            return "", True
        short = short or next((str(d) for d, k in zip(days, many, strict=True) if k < x.n), "")
    if finding == "differs":
        if short and x.n > 1 and not logged:
            return f"on {short} these files hold fewer, and one may be missing: open", False
        return "", False
    return (
        f"{x.said!r}: the records it rests on do not hold as many on every one of those days"
        + (f", such as {short}" if short else "") + ": open"
    ), False  # fmt: skip


_HOW_OFTEN = ("once", "twice", "thrice")
_QUOTE_ONCE = re.compile(r"[\"“]([^\"“”]+)[\"”],? $")
_FOR_AN_APP = re.compile(r"\bfor (?:an? |the )?(?-i:[A-Z])\w*(?: [A-Z]\w*)?")
BETWEEN_THOSE = re.compile(r"\bbetween (?:those|these|the) $", re.I)
# somebody or something the words leave to be known from elsewhere
_WHO_ELSE = re.compile(
    r"\b(?:he|she|they|him|her|his|hers|them|their|theirs|users?|callers?|senders?|recipients?|men"
    r"|man|wom[ae]n|(?:the|these|those|between) two (?!of\b|(?:[\w-]+ ){0,3}?(?:calls|messages"
    r"|texts)\b)|pair|part(?:y|ies)|persons?|people|individuals?|contacts?"
    r"|accounts?|numbers?|each other|one another|that|same|defendant|subject|target"
    r"|the latter|the former)\b",
    re.I,
)
_A_PHONE = re.compile(r"\b[Tt]he (?:[A-Z][A-Z0-9'-]* )*(?:PHONE|DEVICE|HANDSET|CELLPHONE)\b")
_SHORT_CODE = re.compile(  # "six texts from 32665", "from the short code 22000"
    r"\b(?:from|to|by|with|and|code|number|sender) (\d{4,6})\b(?![-:/.,]\d)", re.I
)
_PASSED = re.compile(r"\b(?:was|were) (received|sent)\b(?! (?:by|from|to)\b)")
_LABEL = re.compile(  # the last digits of a number, or a handle
    r"(?<![\w.,:/$-])\d{4}(?![\w/$-]|[.,:]\d)|(?<![\w.@])[a-z][\w-]*[._][\w.-]*\w(?![\w@])"
)
_WAY_SAID = re.compile(
    r"\b(?:incoming|outgoing|inbound|outbound|received|sent|placed|made|dial+ed|missed|unanswered"
    r"|declined|rejected|called|texted|wrote|messaged|got|from|to|by)\b",
    re.I,
)
_A_SIDE = re.compile(r"\b(?:from|to|with|by|between) (?!(?:both|all|the two|either|each)\b)", re.I)
_EITHER_WAY = re.compile(
    r"\b(?:made|placed|sent|dial+ed|outgoing|to|received|incoming|from) (?:and|or) (?:made|placed"
    r"|sent|outgoing|received|incoming|from|to|got)\b",
    re.I,
)
_NOBODY = re.compile(  # words that `_WHO_ELSE` has, where they speak of no person
    rf"\bthe (?:sole |only |primary )?user of\b|\bnumber of\b"
    rf"|\btarget (?=(?:tele|cell)?phone|device)|\b(?:{_NOUN}) that\b"
    r"|\bthat (?=period|span|stretch|time|month|week|day|year|date)",
    re.I,
)
_THE_PHONE = re.compile(
    r"\bthe (?:(?:seized|target|subject) )?(?:tele|cell)?(?:phone|device|handset)\b"
    r"(?! (?:numbers?|calls?)\b)",
    re.I,
)
_PHONE_SAID = re.compile(
    r"\b(?:phone|device|handset|cellphone|telephone|extraction|report)\b", re.I
)
_BOTH_PHONES = re.compile(
    r"\b(?:both|all|either|each|two|three) (?:of the )?(?:tele|cell)?(?:phones?|devices?|handsets?"
    r"|extractions?|reports?)\b",
    re.I,
)
_MOST = 5000  # so many records at most are read again for one count
_BY_PHONE = re.compile(
    r"\b(?:phone|telephone|cell(?:ular|phone)?|regular|toll)(?:'s)? (?:\w+ )?"
    r"(?:calls?|logs?|records?|history)\b|\bcall (?:logs?|history|records?|detail)\b"
    r"|\b(?:by|over the) (?:tele|cell)?phone\b",
    re.I,
)
_SAYS_LONG = re.compile(r"\b(?:minutes?|seconds?|hours?|last(?:ed|ing|s))\b", re.I)
_A_LENGTH = re.compile(r"\b(?:short|brief|long|quick|lengthy|last\w*|minutes?|seconds?)\b", re.I)


# what follows the thing counted and its own limits: ", some of them incoming", " (most from ORLOV)"
_ASIDE = re.compile(
    r"(?:,(?! \d{4}\b)|;|\((?!\w+\))|(?<!\w)[-–—](?!\w))"
    r"(?! ?(?:\d+ \w+ each|each|all|both|every one)\b)"  # "two calls, 92 seconds each"
)
# a few words on one thing, and never the count itself
_FEW = rf"(?:(?!\b(?:{_NOUN})\b)[^,.;()]){{1,40}}"
# words that take in all there are, of whatever way, length, person or app, and limit nothing
_TAKES_IN = re.compile(
    r",? \(?(?:(?:whether |both |either )?(?:short|long|brief|answered|incoming|outgoing|inbound"
    r"|outbound|missed|sent|received) (?:and|or|as well as) (?:short|long|brief|not|unanswered"
    r"|missed|incoming|outgoing|inbound|outbound|sent|received|answered)\b"
    r"|(?:(?:lasting|in|of|on|about|across|over|by|via|through|with|from|to|at) )?(?:both|either"
    r"|any|every|all)(?: (?:the|of the|possible|sorts? of|kinds? of))?"
    r" (?:directions?|ways?|lengths?|durations?|apps?|applications?|platforms?|services?|kinds?"
    r"|sorts?|types?|topics?|subjects?|matters?|contacts?|parties|persons?|people|hours?|times)\b"
    r"(?: of time)?"
    r"|(?:whatever|whoever|whichever|however|regardless of) [^,.;]*"
    r"|(?:including|not (?:only|just)|among (?:them|which)|(?:some|a few|few|many|most|several"
    r"|mostly|mainly|chiefly|largely|(?:part|half)(?= (?:of|from|were|with)\b))"
    r" (?!calls?\b|messages?\b|texts?\b)) ?[^,.;]*"
    rf"|{_FEW} (?:included|among them|alike)\b"
    rf"|(?:in|on|by|over|via|from|to|with) {_FEW} (?:and|or) (?:elsewhere|beyond|more"
    r"|others?(?: \w+)?|any\w*|every\w*)\b)(?: alike\b)?\)?",
    re.I,
)
_DOES_BOTH = re.compile(
    r"\b(?:made|placed|sent|dial+ed|received|got|took|answered) (?:and|or) (?:made|placed|sent"
    r"|dial+ed|received|got|took|answered)\b(?= )",
    re.I,
)


def of_them_all(text: str) -> str:
    """A text with the words blanked that take in every record there is, each other character in
    its place: "ORLOV made or received 6 calls, short or long"."""
    text = re.sub(r"\bas many as (?=\w)", "up to      ", text, flags=re.I)
    text = _DOES_BOTH.sub(lambda m: "had".ljust(len(m[0])), text)
    return _TAKES_IN.sub(lambda m: " " * len(m[0]), text)


@dataclass
class _Wide:
    """The records of the whole case that fit a count's own words, whatever its search asked."""

    counter: Counter
    claim: str
    flat: str
    asked: Asked
    plain: Callable[[str], bool]
    period: Periods
    first: int = 0  # where the claim's first count stands: before it, "the four calls" are new

    def on(self, base: Sequence[Any]) -> set[str]:
        return self.counter.names_on(base)

    def all_of(self, c: Count, rows: Sequence[Any], base: Sequence[Any]) -> int:
        return self.counter.fitting(self.claim, c, rows, self.period(*c.scope), self.on(base)).high

    def readings(
        self, c: Count, base: Sequence[Any], when: Period, cited: Sequence[Any]
    ) -> list[list[Any]]:
        """The records to count, once for each fair reading of the words: all that fit, those of
        the phone's own log when the claim speaks of it, those of no group chat, those that are no
        voicemail."""
        search = self.counter.search
        more = self.rows(c, base, when)
        rows = list({r.id: r for r in (*base, *(more or ()))}.values())
        out = [rows]
        if _BY_PHONE.search(self.flat) and len({search.by_text(r) for r in rows}) > 1:
            out.append([r for r in rows if search.by_text(r)])
        if more and not re.search(r"\b(?:group|chat|thread|everyone|members)\b", self.flat, re.I):
            alone = [r for r in rows if not r.group or not search.is_group(r)]
            if len(alone) < len(rows):
                out.append(alone)
        went = _PASSED.findall(self.claim[slice(*c.scope)])
        if len(went) == 1:  # "one file was received", on the phone that holds it
            same = [r for r in rows if (r.direction == "outgoing") == (went[0] == "sent")]
            if {r.id for r in cited} <= {r.id for r in same}:
                out.append(same)
        if not when.bounded and re.search(r"\bincoming\b", self._told(c), re.I):
            # a log may mark those that nobody took "missed", and beside them the others "incoming"
            taken = [r for r in rows if r.group or r.direction != "missed"]
            if len(taken) < len(rows):
                out.append(taken)
        if not _VOICEMAIL.search(self.claim[slice(*c.scope)] + c.said):
            # "called twice and left a voicemail": it is an entry of its own, and may be no call
            spoken = [r for r in rows if r.group or search.kind_of(r) != "voicemail"]
            if len(spoken) < len(rows) and any(not r.group for r in rows):
                out.append(spoken)
        return out

    def limited(self, c: Count) -> bool:
        """Whether the words keep a count to some of the records by more than a log's words."""
        said = c.said + _NEUTRAL.sub(" ", self.flat[c.at + len(c.said) : c.scope[1]])
        return bool(_LIMITS.search(said) or not self.plain(said))

    def rows(self, c: Count, base: Sequence[Any], when: Period) -> list[Any] | None:
        """Every record of the case that may be one of those counted, or None when the words that
        say which are meant, or when, are more than code reads: then only what was found counts."""
        if c.above and not (c.more and when.bounded):
            # "seven were sent by ORLOV" is of the fourteen just counted
            when = self.period(*c.above.scope)
            top = self.rows(c.above, base, when)
            if top is None:
                return None
            on = self.on(base)
            got = self.counter.fitting(self.claim, c.above, top, when, on)
            return [r for g in got.groups for r in g] or None
        words = [self.flat[x[0] : x[1]] for x in (c.scope, c.head)]
        said = " ".join(words)
        # "two of the four messages": told of elsewhere
        those = c.at > self.first and bool(_THOSE.search(self.claim[max(0, c.at - 8) : c.at]))
        filters = [f for _, f in self.asked]
        of_all = when.silent and not when.hinted and not those
        if not (when.bounded and not when.loose or filters or of_all):
            return None  # records with no search, of a day that code does not read
        times = [{k: f[k] for k in ("after", "before") if f.get(k)} for f in filters]
        if when.silent and not those:
            times = [{}]  # days that only a search names, and not the claim, bound nothing
        elif not all(times):  # one search of any day is no reason to count over every day
            times = [t for t in times if t] or [{}]
        lengths = any(f.get("min_seconds") or f.get("max_seconds") for f in filters)
        if (
            _LIMITS.search(said)
            or not self.plain(said)
            or any(f.get("text") or f.get("files") or f.get("chat") for f in filters)
            or lengths
            and _A_LENGTH.search(said)
        ):
            return self._again(c, when, those)
        if when.bounded and not when.loose:
            times = [{}]  # the claim's own days are what is counted over
        out: dict[str, Any] = {}
        search = self.counter.search
        for messages in (True, False):
            if c.noun and messages != (c.noun == _TEXT):
                continue
            for w in times or [{}]:
                found = search.during(messages, when.first, when.last, w)
                out |= {r.id: r for r in self._named(found, said) if when.holds(r) is not False}
                if len(out) > _MOST:
                    return None
        for d in _LABEL.findall(said):  # "8922: five missed calls", all of those cited with it
            if base and all(self._with(r, d) for r in base):
                out = {i: r for i, r in out.items() if self._with(r, d)}
        told = self._told(c)
        one = self._one_phone(told) or not _BOTH_PHONES.search(told) and self._one_phone(self.claim)
        if on := {r.device_id for r in base if one}:
            out = {i: r for i, r in out.items() if r.device_id in on}
        if _WHO_ELSE.search(_NOBODY.sub(" ", said)):
            # those the answer took them for, and "between" is of both ways
            both = _EITHER_WAY.search(said) or not _WAY_SAID.search(said)
            way = int(bool(both or re.search(r"\bbetween\b", said, re.I)))
            sides = {self._pair(r)[way:] for r in base}
            return [r for r in out.values() if self._pair(r)[way:] in sides]
        return list(out.values())

    def _with(self, r: Any, label: str) -> bool:
        """Whether a number on a side of a record ends in these digits, or it has this handle."""
        on, (sent, got, _, _) = (r.sides[0], *r.sides[1]), self.counter.sides(r)
        if not label.isdigit():
            return label in sent | got
        return any(self.counter.search.holds_number(x, label) for x in on if x)

    def _one_phone(self, said: str) -> bool:
        """Whether the words name one phone, by its own name or by a label of the document's, "the
        TARGET PHONE", and every search kept to one phone: what another phone holds is then not
        counted."""
        kept = {f.get("phone") for _, f in self.asked}
        if len(kept) != 1 or None in kept:
            return False
        search = self.counter.search
        named = {n for _, _, n in search.named_in(said)} & search.phones
        one = _A_PHONE.search(said) or _THE_PHONE.search(said) and not _BOTH_PHONES.search(said)
        return bool(one or named and len(search.phones_of(said)) == 1)

    def with_alike(
        self, c: Count, base: Sequence[Any], cited: Sequence[Any], when: Period
    ) -> tuple[int, str]:
        """How many messages the claim's own days hold of the kind it counts, by the words of those
        the answer took for them, and one that it left out: (0, "") when nothing is sure. One is
        of that kind when it stands between the same two, the same way, and reads as a cited one
        does but for its figures, or holds each word that the count itself names them by."""
        if c.noun != _TEXT or not when.bounded or when.loose or not (when.first and when.last):
            return 0, ""
        mine: Sequence[Any] = [r for r in cited if r.group]
        fits = self.counter.fitting
        if len(mine) < c.n:
            mine = base
        if not mine or fits(self.claim, c, mine, when, self.on(base)).high != c.n:
            return 0, ""
        ids, sides = {r.id for r in mine}, {self._pair(r) for r in mine}
        forms = {f for r in mine if len((f := _form(r.text)).split()) > 4}
        # "two texts gave the codes 443322 and 310404": those two, however many others there are
        told = {
            x.casefold() for x in _A_DETAIL.findall(self.claim)
            if any(x.casefold() in r.text.casefold() for r in mine)
        }  # fmt: skip
        words = self._named_by(c)
        if not all(_holds(r, words) for r in mine):
            words = []
        more = [
            r for r in self.counter.search.during(True, when.first, when.last, {})
            if r.id not in ids and when.holds(r) and self._pair(r) in sides
            and (_form(r.text) in forms or words and _holds(r, words))
            and (not told or any(x in r.text.casefold() for x in told))
        ]  # fmt: skip
        if not more:
            return 0, ""
        got = fits(self.claim, c, [*mine, *more], when, self.on(base))
        return got.low, more[0].id

    def _named_by(self, c: Count) -> list[str]:
        """The words that say what each of the counted messages holds, "verification codes", "texts
        mentioning the van"; none when some word of the count says more than that."""
        after = self.flat[c.at + len(c.said) : c.scope[1]]
        before = self.flat[c.scope[0] : c.at]
        if (m := _LIMITS.search(after)) and not _HOLDS.fullmatch(m[0]):
            return []
        said = c.said.split(maxsplit=1)[-1] + " " + _HOLDS.sub(" ", after)
        words = [
            w for w in re.findall(r"[^\W\d_]{3,}", said)
            if not self.plain(w.casefold()) and w.casefold() not in _SMALL
        ]  # fmt: skip
        for noun in ("code", "link") if words else ():
            if re.search(rf"\b{noun}s?\b", said, re.I):
                words = [w for w in words if not w.casefold().startswith(noun)] + [noun]
        return [] if _LIMITS.search(before) or not self.plain(before) else words

    def _bare(self, c: Count) -> str:
        """The words that a count stands in, with no name, day or quote."""
        return " ".join(self.flat[slice(*x)] for x in (c.scope, c.head))

    def _told(self, c: Count) -> str:
        """The words that a count stands in, with their names."""
        return " ".join(self.claim[slice(*x)] for x in (c.scope, c.head))

    def _unsaid(self, c: Count) -> set[str]:
        """The filters that keep a search to a phone, a way, a person, an app or a length when no
        words of a count speak of any: what such a search finds is not all that the count is of."""
        search, said = self.counter.search, self._told(c)
        people = {n for _, _, n in search.named_in(said)} - search.phones
        named = bool(_A_SIDE.search(said) or people or self.counter.labels(said))
        out = set() if named or _WAY_SAID.search(said) else {"direction"}
        whom = named or _WHO_ELSE.search(_NOBODY.sub(" ", said))
        out |= set() if whom else {"with", "from", "to"}
        phone = len(search.phones_of(said)) == 1 or _PHONE_SAID.search(said)
        if not (named or phone) or _BOTH_PHONES.search(said):
            out.add("phone")
        kind = _OWN_TEXT.search(said) or _KINDS.search(said) or _BY_PHONE.search(said)
        if not (apps_named(search.apps, said) or kind):
            out.add("app")
        if not (_SAYS_LONG.search(said) or _TAKEN.search(said) or _MISSED.search(said)):
            out |= {"min_seconds", "max_seconds"}
        # "Item 1 contains 13 messages" is of the phone, "13 messages containing" is of their words
        holds = re.sub(r"\bcontain\w*(?= [^.;]*$)", " ", self.claim[c.scope[0] : c.at])
        words = holds + self.claim[c.at : c.scope[1]] + " " + self.claim[slice(*c.head)]
        if not (_LIMITS.search(words) or re.search(r"[\"“\0]", said)) and self.plain(self._bare(c)):
            out |= {"text"} | (set() if c.files or _FILES.search(said) else {"files"})
            one_chat = re.search(r"\b(?:chats?|groups?|thread|conversation)\b", said, re.I)
            out |= set() if one_chat else {"chat"}
            out |= set() if _KINDS.search(said) else {"kind"}
        return out

    def kept(self, c: Count, when: Period) -> str:
        """Why a count is open that rests on a search kept to what the claim does not plainly keep
        it to. A limit is one that stands with the number and what it counts, "10 incoming calls
        from ORLOV", and not one in a clause after them, "10 calls, some of them incoming"."""
        asked = [{k for k, v in f.items() if v} for _, f in self.asked]
        if when.unread or when.silent and when.hinted:
            return f"{c.said!r}: which days it is over is more than code reads, so it is open"
        days = (when.last - when.first).days if when.first and when.last else 9
        if when.loose and not when.silent and days > 1:  # hours of one day narrow, "later" widens
            return f"{c.said!r}: which hours or days it is over is not read whole, so it is open"
        if any(self._its_own(p) for p in self.counter.search.phones) and all(
            k & {"direction", "from", "to"} for k in asked
        ):  # of a phone's calls some came in, and one that rang may have been called
            return f"{c.said!r}: which way they went is not said, and its search is kept to one"
        open_ = self._unsaid(c)
        after = self.claim[c.at + len(c.said) : c.scope[1]]
        # "on three mornings, March 4 to March 6, ORLOV called DIAZ" counts by what follows
        told = re.search(rf"\b(?:{_NOUNS[_CALL]}|{_NOUNS[_TEXT]})$", c.said, re.I)
        if not told or not (m := _ASIDE.search(after)):
            return ""
        near = replace(c, scope=(c.scope[0], c.at + len(c.said) + m.start()), head=(c.at, c.at))
        if all(k & (self._unsaid(near) - open_) for k in asked):
            aside = after[m.start() :].strip(" ,;.")
            return f"{c.said!r}: {aside!r} does not say that it counts no others"
        return ""

    def _its_own(self, phone: str) -> bool:
        """Whether the claim speaks of a phone's calls, or of its ringing, with no way."""
        of_it = rf"(?<!\w){re.escape(phone)}(?:['’]s? (?:\w+ )?(?:{_NOUN})| r[au]ng)\b"
        return bool(re.search(of_it, self.claim, re.I)) and not _WAY_SAID.search(self.claim)

    def _again(self, c: Count, when: Period, those: bool) -> list[Any] | None:
        """What the searches find with no filter that the words of the count do not say, and over
        the claim's own days, when those words, such as what a message says, are more than code
        reads: a search kept to fewer days, or to one phone, hides none."""
        less = self._unsaid(c)
        if when.bounded and not when.loose or when.silent and not those:
            less |= {"after", "before"}
        search, out = self.counter.search, {}
        for messages, f in self.asked:
            if not any(f.get(k) for k in less):
                continue
            wide = {k: v for k, v in f.items() if k not in less and k not in ("newest", "page")}
            for i in search.run("messages" if messages else "calls", wide).ids:
                if (r := search.row(i)) and when.holds(r) is not False:
                    out[i] = r
        return list(out.values()) or None

    def _pair(self, r: Any) -> tuple[str, frozenset[str]]:
        """The way a record went and whom it was with."""
        sent, got, own, _ = self.counter.sides(r)
        far = got if r.direction == "outgoing" else sent
        return r.direction.replace("missed", "incoming"), frozenset(far - own)

    def _named(self, rows: Iterable[Any], said: str) -> Iterable[Any]:
        """The records with somebody the words name on a side, or with a side left blank."""
        search = self.counter.search
        names = {
            n for a, b, n in (*search.named_in(said), *self.counter.labels(said))
            if not _ONE_WORD.fullmatch(said[a:b].casefold())  # "two calls", of "DFIR Two"
        }  # fmt: skip
        names -= {n for n in names if _TERM.fullmatch(n.upper()) and n not in self.counter.terms}
        codes = _SHORT_CODE.findall(said)
        for r in rows:
            sent, got, own, blank = self.counter.sides(r)
            on = [x for x in (r.sides[0], *r.sides[1]) if x]
            if codes and not any(search.holds_number(x, d) for x in on for d in codes):
                continue
            if blank or not names or names & (sent | got | own):
                yield r


_HOLDS = re.compile(
    r"\b(?:mention\w*|contain\w*|carry\w*|bearing|giving|announc\w*|with the words?)\b", re.I
)
_SMALL = frozenset("the and his her their its from that which arrived arriving reached".split())
_A_MONTH = re.compile(
    r"\b(?:January|February|March|April|May|June|July|August|September|October|November|December)\b"
)


# a quote, a code or a figure
_A_DETAIL = re.compile(r"(?<=[\"“])[^\"“”]+(?<![.,])(?=[.,]?[\"”])|(?<![\w-])[\w-]*\d[\w-]{2,}")


def _form(text: str) -> str:
    """The words of a message with each code, number and link in it made one mark."""
    return " ".join("#" if re.search(r"\d|://", w) else w for w in text.casefold().split())


def _holds(r: Any, words: Sequence[str]) -> bool:
    """Whether a message holds each of some words, or its app is called so."""
    held = f"{r.app} {r.text}".casefold().replace("://", "://link ")
    return all(re.search(rf"\b{re.escape(w.casefold().rstrip('s'))}", held) for w in words)


def all_calls(
    counter: Counter, claim: str, flat: str, at: int, base: Sequence[Any], period: Periods,
    asked: Asked, plain: Callable[[str], bool],
) -> list[list[Any]] | None:  # fmt: skip
    """The calls that a total at a place in the claim speaks of, once for each fair reading of its
    sentence, or None when the sentence does not say which they are."""
    lo = max((m.end() for m in _SENTENCE.finditer(claim) if m.end() <= at), default=0)
    hi = next((m.start() for m in _SENTENCE.finditer(claim) if m.start() > at), len(claim))
    c = Count(1, at, "", _CALL, bound="min", scope=(lo, hi), head=(lo, lo))
    whens = (period(lo, hi), *period(lo, hi).also)
    if not any(w.bounded and not w.loose for w in whens):
        return None
    base = [r for r in base if not r.group]
    wide, out = _Wide(counter, claim, flat, asked, plain, period), []
    for when in whens:
        more = wide.rows(c, base, when)
        if more is None:
            return None
        rows = list({r.id: r for r in (*base, *more)}.values())
        got = counter.fitting(claim, c, rows, when, wide.on(base))
        calls = [r for g in got.groups for r in g]
        twins = counter.search.second_entries(calls)
        for held in (calls, [r for r in calls if r.id not in twins]) if twins else (calls,):
            out += [held, [r for r in held if counter.search.kind_of(r) != "voicemail"]]
    return out


def _just_one(claim: str, c: Count) -> bool:
    """Whether "one" picks a record out and counts nothing: "in one message", "each sent one"."""
    before = claim[max(0, c.at - 40) : c.at]
    return bool(re.search(r"\b(?:in|each|that|this|every|the|of)\b[^.,;]*$", before, re.I))


def _verdict(c: Count, got: Counted, finding: str, logged: bool) -> str:
    n, low, high = c.n, got.low, got.high
    if c.each_way:
        ways = [g[0].direction.replace("missed", "incoming") for g in got.groups]
        low = min(ways.count("incoming"), ways.count("outgoing"))
        high = max(ways.count("incoming"), ways.count("outgoing"))
        low, high = (high, high) if low != high and n not in (low, high) else (low, high)
        if low != high:
            low = high = -1
    n_over = n + (c.strict and c.bound == "min") - (c.strict and c.bound == "max")

    def fit(low: int, high: int) -> bool:
        return {
            "min": high >= n_over,
            "max": low <= n_over,
            "about": low - max(1, n // 7) <= n <= high + max(1, n // 7),
        }.get(c.bound, low <= n <= high)

    fits = fit(low, high)
    if c.short and not c.each_way and not fits and finding == "shown" and high == len(got.groups):
        # "placed five and received four": of those counted, by a way that no name says
        out = sum(g[0].direction == "outgoing" for g in got.groups)
        fits = fit(out, out) or fit(high - out, high - out)
    if got.unsure and high > 0:
        sure = fit(low - got.unsure, high - got.unsure)
        if not (fits and sure) and fit(low - got.unsure, high):
            return (
                f"{got.unsure} of the records counted for {c.said!r} stand on a phone whose zone"
                " is not known, and in one zone of the United States they fall in the days the"
                " claim counts over and in another they do not: open"
            )
    held = f"{high}" if low == high or high < 0 else f"{low} to {high}"
    if finding == "differs":
        if fits:
            return (
                f"what it rests on holds {c.said!r} as the claim counts it: if another detail"
                " differs, give that detail its own part"
            )
        if high < n <= high + max(len(got.blank), got.twins) and c.bound != "max":
            return (
                f"{high} records fit {c.said!r}, and others that may be second entries or name"
                " nobody on the other side could make up the number: open"
            )
        if high < n and c.bound != "max" and not logged:
            return (
                f"the files hold {high}, fewer than the {c.said!r} claimed; a missing one may not"
                " be in these files, so it is open"
            )
        return ""
    if fits:
        return ""
    if high < n <= high + len(got.blank):
        return (
            f"{len(got.blank)} of the records it counts (such as {min(got.blank)}) name nobody on"
            " the other side, so how many were with one person is open"
        )
    if high < n <= high + got.twins:
        return (
            f"{c.said!r} is reached only by counting what may be second entries of one event, so"
            " it is open"
        )
    return (
        f"the claim counts {c.said!r}, and {held} of the records it rests on fit that: the person,"
        " way, app, kind and period the claim names, each event once. Search those very days, app,"
        " people and direction; if more are there it differs, if fewer it is open unless the claim"
        " counts what the files hold"
    )
