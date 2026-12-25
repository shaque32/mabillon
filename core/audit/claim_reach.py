"""What a part may say beyond the records it cites.

That a call was the first or the only one, that somebody never wrote, that all of them went one way:
no record shows that. It rests on every record that was not found. So code, not the model, decides
what a search can carry:

- The claim itself names the period, in the words the part belongs to. A record's own day is no
  period, and neither is a date in another sentence.
- Code runs the search again over that period, on every phone and in every app the words cover, and
  keeps to a person, a way or a kind only where the words themselves do. The files must be full
  extractions there.
- The word is judged by what that finds: nothing for a "no", every record cited for an "only", the
  cited one at that end for a "first".

An order among records the claim has just counted, and that are cited, needs no search: "called
twice; the first came at 9:20". It passes only while what follows is on the record's own face.

A record that "differs" from a "never" or an "only" must itself be one of the things denied.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Iterator, Sequence
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import TYPE_CHECKING, Any, NamedTuple

from core.audit import claim_answer as ca
from core.audit import claim_gaps, claim_named, claim_other
from core.audit.claim_calls import without_untaken

if TYPE_CHECKING:
    from core.audit.claim_answer import AnswerCheck, Part

_LOOSE = re.compile(
    r"\b(?:more than|at least|over|fewer than|less than|under|up to|about|around|approximately"
    r"|roughly|nearly|almost|some|no (?:more|fewer|less) than|exceed(?:s|ed|ing)?"
    r"|(?:excess|upwards|minimum) of)(?: \w+)? $",
    re.I,
)
_ONE = (
    r"two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|fourteen|fifteen|sixteen"
    r"|seventeen|eighteen|nineteen|twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety"
)
_CALLS = r"calls?|voicemails?"
_WRITTEN = (
    r"messages?|imessages?|texts?|replies|reply|pictures?|images?|photos?|links?|posts?|emails?"
)
_CONTACTS = r"contacts?|communications?|conversations?|dealings|traffic|correspondence|exchanges"
_ITEM = rf"(?:{_CALLS}|{_WRITTEN}|entry|entries|notices?|codes?|ones?)"
_MANY = (
    r"(?:calls|voicemails|messages|imessages|texts|replies|pictures|images|photos|links|files"
    r"|entries"
    rf"|{_CONTACTS})"
)
_BE = r"(?:was|were|is|are|had been|has been|have been|would be)"

# ---------------------------------------------------------------- the words

# A denial. These are the language's own few negatives, not a list of phrases.
_NEGATIVE = re.compile(
    r"\b(?:no|not|never|none|nobody|nothing|nowhere|neither|nor|without|cannot"
    r"|unanswered|unreturned|unacknowledged|ignor(?:ed|es|ing)|silent|silence|absent|absence"
    r"|lack(?:s|ed|ing)?|fail(?:s|ed|ing)? to|yet to|hardly|scarcely|quiet|out of (?:touch|contact)"
    r"|discontinued|disappear(?:s|ed)?|broke off)\b|n't\b",
    re.I,
)
_NO_DENIAL = re.compile(
    r"\bno (?:more|fewer|less|later|earlier) than\b|\bnot (?:more|fewer|less|later|earlier) than\b"
    r"|\bno\. ?\d|\bwhether or not\b|\bnot only\b|\bno doubt\b|\bhardly (?:an?|\w+) (?:minute"
    r"|second)",
    re.I,
)
# Always more than any file can hold: a habit, or all of time.
_HABIT = re.compile(
    r"\b(?:ever|always|usual(?:ly)?|typical(?:ly)?|regular(?:ly)?|routine(?:ly)?|habitual(?:ly)?"
    r"|normal(?:ly)?|frequent(?:ly)?|often|rarely|seldom|constant(?:ly)?|continuous(?:ly)?"
    r"|continual(?:ly)?|consistent(?:ly)?|repeated(?:ly)?|occasional(?:ly)?|sporadic(?:ally)?"
    r"|periodic(?:ally)?|intermittent(?:ly)?|no longer|any ?more|for the first time"
    r"|for the last time|habits?|custom|tend(?:s|ed)? to|mornings|afternoons|evenings|nights"
    r"|daily|nightly|hourly|weekly|monthly|whenever|each time|time and again"
    r"|(?:near-|almost |nearly )?every (?:other )?(?:hour|day|night|week|morning|afternoon|evening"
    r"|month|year|time))\b",
    re.I,
)
_FIRST = re.compile(
    r"\b(?:first|earliest|oldest|initial(?:ly)?|original(?:ly)?|inaugural|maiden|debut|began|begun"
    r"|begins?|beginning|start(?:ed|s|ing)?|commenc(?:ed|es|ing)|since|outset"
    r"|onset)\b",
    re.I,
)
_LAST = re.compile(
    r"\b(?:last|latest|newest|most recent(?:ly)?|final(?:ly)?|until|till|stopped|stops|ceased|ended"
    r"|ends|ending|(?:the|an) end(?= (?:of|to)\b)|no further|no more|no later)\b",
    re.I,
)
_ALL = re.compile(
    r"\b(?:only|sole(?:ly)?|lone|solitary|exclusive(?:ly)?|unique(?:ly)?|every|everyone|everything"
    r"|(?<!\bat )all|entire(?:ly)?|whole|wholly|throughout|resumed|continued|kept|previously"
    r"|hitherto|(?<!\bnot )(?<!n't )(?<!\bnever )yet"
    r"|each of (?=(?:his|her|their|[\w'-]+'s?) )|the one (?:person|man|woman|number|party|account)"
    r"|no other|nobody|no one|nothing else|no earlier|other than|aside from"
    # "two calls one minute apart from 212-555-0195" is no exception
    r"|(?<!second )(?<!seconds )(?<!minute )(?<!minutes )(?<!hour )(?<!hours )(?<!day )(?<!days )"
    r"apart from"
    r"|except(?:ing|ion)?|save for|in total|a total of|to date|purely|alone"
    r"|(?:limited|confined|restricted) to|(?:a|the) (?:second|third|fourth|fifth) time"
    rf"|(?:just|but|a|the|one) (?:one|single)(?= (?:\w+ )?(?:{_ITEM}|time|occasion)\b)"
    r"|(?:just|but) once)\b",
    re.I,
)
_SHARE = re.compile(
    r"\b(?:most|mostly|mainly|chiefly|primarily|largely|predominantly|majority|bulk"
    r"|the greater part)\b",
    re.I,
)
_NEW = re.compile(r"\bnew(?:ly)?\b|\bonly (?:then|now|just|recently)\b", re.I)
# A share, a rank or a comparison by the form of the word: "-est", "most ...", "than any other".
_RANK = re.compile(
    r"\b(?:the|his|her|their|its|'s|whose|a|by far) (?:\w+ )?(\w{2,}est|least \w+)\b"
    r"|\bthan (?:\w+ ){0,3}?(?:any\w*|every\w*|else|usual|ever|normal|the (?:rest|others?))\b"
    # "wrote more often than LIND did": a comparison with others, not with a number or a record
    r"|\b(?:more|less|fewer|(?!later|earlier|other|rather)\w{2,}er) (?:\w+ ){0,3}?than"
    rf" (?!(?:about|around|roughly|approximately|just|some|several|the|one|an?|half|are|is|was"
    rf"|were|that|this"
    rf"|[\w'-]+'s (?:\w+ ){{0,2}}?(?:call|text|message)|{_ONE}|\d[\d,.]*)\b)",
    re.I,
)
# What somebody did to the whole course of a contact, whatever the verb: "opened the exchange",
# "broke off their relationship". The records hold its messages, not what became of all of it.
_COURSE = re.compile(
    r"\b(?!(?:in|of|on|to|from|by|with|at|as|for|during|throughout|within|before|after|about"
    r"|between|and|that|which|or|is|was|were|join\w*|left|show\w*|contain\w*|read\w*|quot\w+"
    r"|forward\w*|mention\w*|describ\w+|than|when|while|over|through|under|same)\b)\w+"
    r"(?: off| out| up| down)? (?:the|their|his|her|its) (?:\w+ )?(?:exchange|discussion"
    r"|conversation|relationship|dealings|acquaintance|correspondence|communications?|friendship"
    r"|association)\b"
    r"|\b(?!(?:in|of|on|by|for|made|make|had|has|have|having|and|or|no|any|some|other|further"
    r"|telephone|phone|direct|electronic|with|was|were|is|are)\b)\w+"
    r"(?: off| up)? (?:(?:the|their|his|her|all) (?:\w+ of )?)?contact(?= (?:with|between)\b)",
    re.I,
)
_NO_RANK = frozenset(
    "arrest request interest west northwest southwest midwest rest test contest protest guest chest"
    " quest forest harvest invest nest crest vest pest manifest digest conquest inquest bequest"
    " honest modest latest earliest newest oldest".split()
)
_LONGEST, _SHORTEST = ("longest", "lengthiest"), ("shortest", "briefest")

# ---------------------------------------------------------------- what is no reach

_LENGTH_OF = r"(?:seconds?|minutes?|hours?)"
_FEW = (
    rf"(?:(?:about|around|approximately|roughly|just|some) )?(?:\d+|one|(?:{_ONE})(?:-\w+)?"
    r"|an?|half an?|a few|moments?)"
)
_TIME = (
    r"(?:noon|midnight|\d{1,2}(?::\d\d)?|\d{4}|shortly|just|about|around|approximately|roughly"
    r"|nearly|almost|some)"
)
_PLAIN_USE = re.compile(
    # "lasted only one minute", "only 17 seconds", "only two minutes later"
    rf"(?<!\bthe )(?<!\bhis )(?<!\bher )(?<!\btheir )(?<!'s )\bonly {_FEW}"
    rf"[ -](?:and a half )?{_LENGTH_OF}\b(?! (?:a|per|each|every)\b)"
    rf"|\bonly {_FEW} (?:days?|weeks?) (?:later|after|before|earlier|apart)\b"
    rf"|\bonly (?:moments|minutes|seconds|hours) (?:later|after|before|earlier|apart)\b"
    rf"|\bat most {_FEW}[ -]{_LENGTH_OF}\b"
    # "a total of nine minutes": a sum of lengths
    rf"|\b(?:a|the) (?:combined )?total of {_FEW}[ -]{_LENGTH_OF}\b"
    rf"|\b{_FEW}[ -]{_LENGTH_OF} in (?:total|all)\b"
    r"|\b(?:first|last) (?:names?|initials?|(?:\w+ )?digits|night|week|month|year)\b"
    # "the first two weeks of March": a period
    rf"|\b(?:first|last) (?:\d+|{_ONE}) (?:days|weeks) of (?-i:[A-Z])\w+"
    r"|\bnew year(?:'s)?(?: eve| day)?\b|\bnew (?-i:[A-Z])\w+"
    # a call that somebody began: one record, like "placed"
    r"|\b(?:start|begin)(?:ed|s|ning|ing)? (?:an?|another|the (?:second|third|fourth))"
    r"(?: \w+)?(?: call| chat|(?= \w+ \w+ later))\b|\bbegan (?:an?|another) (?:\w+ )?(?:call"
    r"|chat)\b"
    # an event the document names: "two days before the SURVEILLANCE began"
    r"|\b(?:before|after|when|once) the (?-i:[A-Z][A-Z ]{3,}) (?:began|started|ended|stopped)\b"
    r"|\b(?:starting|beginning) the day after\b"
    # one call's own end: "five minutes after that call ended"
    r"|\b(?:before|after|when|once) (?:that|this|the|his|her|their) call (?:began|started|ended)\b"
    # "the number ending in 0143", "an account whose name begins 'dez'"
    r"|\b(?:name|number|address|handle|title) (?:that |which )?(?:begin|start|end)(?:s|ning|ing)\b"
    r"|\b(?:ending|ends|ended) (?:in|with) (?=(?:the digits )?\w*\d)",
    re.I,
)
_TELLS = re.compile(
    r"\b(?:wrote|writes|writing|said|says|saying|told|telling|asked|asking|answered|answering"
    r"|replied|replying|responded|responding|texted|messaged|stated|stating|posted)\b",
    re.I,
)
# What stands between "said" and a "not" that is part of what was said.
_WHAT_WAS_SAID = re.compile(
    r"\b(?:he|she|it|they|i|we|there|that|how|why|what|could|would|should|might|was|were|is|are|had"
    r"|has|did|if|whether)\b|\b(?:of|about) $",
    re.I,
)
_SILENT_WORDS = re.compile(  # "the message made no mention of a price", "gave no date"
    r"(?:\b(?:made|gave|contain(?:s|ed)|includ(?:es|ed)|named|specified|stated) $"
    r"|^(?:no|not|n't) (?:mention|say|state|name|give|specify|identify|include|explain)\b)",
    re.I,
)
_NOT_TAKEN = re.compile(
    r"\bunanswered\b|\bno (?:answer|avail|success)\b"
    r"|\b(?:no one|nobody) (?:answered|picked up|took it)\b"
    r"|\bwithout (?:(?:an )?answer|being answered|connecting|success)\b"
    r"|(?:\bnot|n't|\bnever) (?:\w+ )?(?:answer(?:ed)?|pick(?:ed)? (?:it )?up|taken?|connect(?:ed)?"
    r"|go through|put through)\b",
    re.I,
)
_BLANK_TEXT = re.compile(
    r"\b(?:no|without(?: any)?) (?:text|words|body|caption|message text)\b", re.I
)
_BLANK_SIDE = re.compile(
    r"\b(?:no|without an?y?|not|none|neither) (?:\w+ ){0,2}?"
    r"(?:number|name|caller id|caller|sender)\b"
    r"|\bnot (?:listed|identified|identify|recorded|shown)\b",
    re.I,
)

# What may stand beside a "first" or an "all" of counted records: what a record prints of itself.
_ON_ITS_FACE = frozenset(
    """
a an the and or but of to from by with at on in for as into over about approximately around
roughly nearly almost just shortly some between during within through after before later earlier
again then he she they him her them his their it its who whom which whose this that these those
there both each first second third fourth fifth last latest earliest other one two three four
five six seven eight nine ten eleven twelve fifteen twenty thirty forty fifty sixty half quarter
past little was were is are be been being had has have having did even though while so also only
call calls called caller phone telephone dialed dial rang missed incoming outgoing answered
connected message messages texted text texts imessage iMessage sms mms video audio voice
voicemail picture image photo link entry entries item sent send sending received receiving
receive got placed placing made making came coming arrived arriving went going followed wrote
writing written read reading reads said saying says asked asking stated stating promoted quoted
posted shared forwarded recorded logged listed stamped dated shown showing shows show displayed
appears stands stood stored began beginning started starting ended ending ran running lasted
lasting long longer short shorter exactly less more than number numbered account user username
contact saved name named display app words word side sides direction second seconds minute
minutes hour hours day days date time local clock morning noon midday afternoon evening night
midnight am pm m p est edt cst cdt mst mdt pst pdt utc gmt et ct mt pt eastern central mountain
pacific new york january february march april may june july august september october november
december monday tuesday wednesday thursday friday saturday sunday year same very length duration
period total totaling combined any longest shortest
    """.split()
)
_ALL_THEY_MADE = re.compile(  # "the first call she made", "all calls to QUILL": of all there are
    r"[^.;]*?\b(?:(?:that|which) )?(?:(?:he|she|they|it|(?-i:[A-Z][\w'-]*)) )(?:ever "
    r"|had )*(?:made|sent|placed|received|got"
    r"|wrote|had|exchanged)\b(?! (?:at|on|about|around)\b)",
    re.I,
)
# "after he got the number": what happened around it, which no record prints
_WHEN_ELSE = re.compile(
    r"\b(?:after|before|when|while|as) (?:he|she|they|his|her|their|the two|(?-i:[A-Z]))", re.I
)
_OF_ALL = re.compile(  # "all calls to QUILL", "the first call from him"
    r"\s*(?:to|from|between|with|in the|on (?:his|her|the|\w+'s) (?:phone|log)|in \w+'s"
    r"|of (?:his|her|their|the|all|\S+'s))\b(?! (?:a|an|one)\b)",
    re.I,
)

# ---------------------------------------------------------------- whole sets

_VERB = (
    rf"(?:{_BE}|came|come|went|go|ran|run|lasted|last|had|have|took|take|began|begin|started|start"
    r"|ended|end|stopped|stop|continued|consist(?:s|ed)?|amount(?:s|ed)? to|fell|occurred|happened"
    r"|totall?ed|averaged|tapered|dropped|spoke|concerned|dates? (?:from|back|to)|span(?:s|ned)?)"
)
_NOT_A_VERB = rf"(?:(?!\b(?:{_VERB[3:-1]})\b)[^.;,\x00])"
_SET = (
    r"(?:calls|voicemails|messages|imessages|texts|replies|pictures|images|photos|links|files"
    r"|entries"
    r"|communications|conversations|dealings|traffic|correspondence|contacts?(?= (?:between"
    r"|with)\b))"
)
_WHOLE = re.compile(
    # "the calls between X and Y were incoming", "X's calls were", "both of the calls were"
    rf"\b(?:the|his|her|their|its|any|each(?: of)?|both(?: of)?|all(?: of)?|\S+'s?)"
    rf" (?:[\w'-]+ ){{0,4}}?{_SET}\b{_NOT_A_VERB}{{0,80}}?(?P<verb>\b{_VERB})\b"
    rf"|\b(?:each|any|the one) (?:\w+ )?{_ITEM}\b{_NOT_A_VERB}{{0,80}}?(?P<verb1>\b{_VERB})\b"
    # "Calls to QUILL came from"
    rf"|(?:^|[.;,:]\s+)(?P<bare>{_SET})\b{_NOT_A_VERB}{{0,80}}?(?P<verb2>\b{_VERB})\b"
    # "It was X who placed the calls between the two"
    rf"|\b(?P<verb3>placed|made|sent|initiated) the (?:\w+ )?{_SET}\b"
    # "X's calls to Y dried up", whatever the verb; "the pictures received from X" has none yet
    rf"|\b(?:the|his|her|their|its|both(?: of)?|\S+'s?) (?:(?!\w+ed\b)[\w'-]+ ){{0,4}}?{_SET}"
    r"(?: (?:to|from|with|between|and|of|on) \S+| (?-i:[A-Z])\S*)*"
    r" (?:\w+ly |then |soon )?(?P<verb4>[a-z]{2,}ed)\b"
    r"(?! (?:by|from|to|between|on|in|at|with|above|below|via|over|through|during)\b)",
    re.I,
)

# ---------------------------------------------------------------- reasons

_REASON = re.compile(
    # "no earlier call", "nothing before it turned up", "holds nothing from her before this"
    r"\b(?:no|nothing|none|not|never|without)\b[^.;,]{0,60}?\b(?:earlier|prior|previous(?:ly)?"
    r"|before|preced\w+|above|further|turned up|appears? (?:above|before|after|again))\b"
    rf"(?: {_ITEM}\b)?"
    r"|\b(?:no|nothing|none) (?:\w+ ){0,3}?(?:later|other|after|follow\w*|more)\b"
    r"|\bso (?:no|nothing|none)\b"
    r"|\b(?:no|nothing|not hold (?:a|any)) (?:\w+ )?(?:reply|answer|response)\b"
    r"|\b(?:came|comes|is) back empty\b|\b(?:finds?|found|returned) (?:nothing|no\b)"
    r"|\b(?:is|as|was) (?:the|its|their) (?:very )?(?:earliest|first|opening|oldest|last|latest"
    r"|final)"
    r" (?:\w+ ){0,6}?(?:log|files?|search|returned|list|records?|number|one)\b"
    r"|\b(?:log|list|file)(?:'s)? opening\b|\bheads the\b|\b(?:returned|found|finds) (?:only "
    r"|just )?this one\b",
    re.I,
)
# A plan that nobody called off, and what stands between two records: no first and no only.
_REASON_OF_ELSE = re.compile(
    r"\bno (?:later|other|further)\b[^.;]*\bcall(?:s|ed|ing)? it off|\bnot marked\b|\bno length\b"
    r"|\bnot in the record\b"
    r"|\bno other side\b|\bno side\b",
    re.I,
)

# ---------------------------------------------------------------- the period

_POINTS_BACK = re.compile(
    r"\b(?:that|this|the same|those|these|such) (?:same )?(?:period|time|days|weeks|span|window"
    r"|interval|stretch|range|dates)\b",
    re.I,
)
_THAT_DAY = re.compile(
    r"\b(?:that|the same) (?:day|night|morning|afternoon|evening|week|month|year)\b", re.I
)
_WEEKDAY = re.compile(r"\b(?:mon|tues|wednes|thurs|fri|satur|sun)day\b,?", re.I)
_LEADS = re.compile(
    r"^\W*(?:(?:and|but|that|also|in|during|between|from|over|for|within|on|throughout|the|period"
    r"|whole|entire|month|days?|weeks?|starting|beginning|time|dates?|of|at|approximately|about"
    r"|around|both|full|records?|show|shows|log|indicates?|noted?|investigators|agents)\b\W*)*$",
    re.I,
)
_CLAUSE = re.compile(
    r";|, (?:who|whom|whose|which|when|where|while|although|though)\b|\b(?:who|whom) (?=\w+ed\b)"
    r"|, (?:and|but) (?=(?:he|she|they|it|[A-Z])\w* )",
    re.I,
)
_COPULA = re.compile(
    rf"(?<!there )(?<!that )(?<!which )(?<!who )\b(?:{_BE[3:-1]}|came|fell|occurred|took place"
    r"|consisted|amounts? to|dates?)\b",
    re.I,
)
_POINTS_TO = re.compile(  # a word for a person or a number named elsewhere in the claim
    r"\b(?:that|the same|this|said) (?:\w+ )?(?:number|account|contact|person|user|man|woman|phone"
    r"|handle|caller|sender)\b|\b(?:he|she|him|her|his|hers|they|them|their|each other|one another"
    r"|the two|the pair|both|it)\b",
    re.I,
)
_ALL_BUT = re.compile(
    r"\b(?:only|but|except(?: for)?|solely|exclusively|other than|apart from|just|alone|save for)"
    r"(?: (?:with|to|from|by|for))?(?: the)? $",
    re.I,
)
_ONLY_WITH = re.compile(
    r"\b(?:only|but|except(?: for)?|solely|exclusively|other than|apart from|mostly|mainly)"
    r"(?: (?:with|to|from|by|for))?(?: the)? (?-i:[A-Z])",
    re.I,
)
_BY_TEXT = re.compile(r"\b(?:text messages?|texts|sms|mms|imessages?)\b", re.I)
_ISO = re.compile(r"(\d{4}-\d\d-\d\d)(?:[T ](\d\d):(\d\d))?")


class _Span(NamedTuple):
    """A period the claim names: where it stands, its two ends, and whether code may search those
    very days (a week "of" a day may be meant in more than one way, so the model's days stand)."""

    start: int
    end: int
    first: date
    last: date
    low: int | None = None  # a minute of the first day, of the last
    high: int | None = None
    exact: bool = True


@dataclass
class _Text:
    """A claim as its own words alone (no quotes, nothing somebody is reported to have said), and
    where one part stands in it."""

    all: str
    start: int
    end: int
    # the years a search asked for: a day of a claim that names no year is of one of them
    searched: set[int] = field(default_factory=set)

    @property
    def years(self) -> set[int]:
        return {int(y) for y in re.findall(r"\b(20\d\d)\b", self.all)} or self.searched

    def sentence(self, at: int) -> tuple[int, int]:
        ends = [0, *(m.end() for m in _SENTENCE_END.finditer(self.all)), len(self.all)]
        n = max(k for k, e in enumerate(ends[:-1]) if e <= at) if at else 0
        return ends[n], ends[n + 1]

    def clause(self, at: int, whole: bool = False) -> tuple[int, int]:
        """The stretch of a sentence a word belongs to: up to a relative clause or a semicolon,
        and, unless `whole`, on its own side of "was"."""
        a, b = self.sentence(at)
        cuts = [m.start() for m in _CLAUSE.finditer(self.all, a, b)]
        if not whole:
            cuts += [m.start() for m in _COPULA.finditer(self.all, a, b)]
        return max([a, *(c for c in cuts if c <= at)]), min([b, *(c for c in cuts if c > at)])


_SENTENCE_END = re.compile(
    r"(?<!\bMr)(?<!\bMs)(?<!\bMrs)(?<!\bDr)(?<!\bNo)(?<!\bSt)(?<!\bvs)(?<!\bapprox)(?<!\b[A-Z])"
    r"[.!?]+[\"')\x00]*(?=\s|$)|\x00(?= [A-Z])(?<=[.!?]\x00)"
)
_HALF_DAY = re.compile(r"(?<=[\d ])([ap])\. ?m\.", re.I)
_GOES_ON = re.compile(
    r"\s*(?:$|[^\sA-Z\x00]|(?:E|C|M|P)[SD]?T\b|UTC|GMT|Eastern|Central|Mountain|Pacific"
    r"|(?:Mon|Tues|Wednes|Thurs|Fri|Satur|Sun)day|January|February|March|April|May|June|July"
    r"|August|September|October|November|December)"
)


def _level(s: str) -> str:
    """The text with "p.m." as "pm", every other character in its place, so that a clock time ends
    no sentence but one that does end there."""

    def plain(m: re.Match[str]) -> str:
        end = " " if _GOES_ON.match(s, m.end()) else "."
        return f"{m[1]}m".ljust(len(m[0]) - 1) + end

    return _HALF_DAY.sub(plain, s)


class Reach:
    """The checks on one answer. `check` lends its readers of days, times and sides."""

    def __init__(self, check: AnswerCheck, claim: str, parts: Sequence[Part]) -> None:
        self.check, self.claim, self.parts = check, claim, parts
        self.search = check.search
        # the reasons, one of which may say which number a label of the claim stands for
        self._reason = " ".join(f"{p.why.rstrip('.')}." for p in parts)

    # ------------------------------------------------------------------ a part called shown

    def problems(self, p: Part) -> list[str]:
        """Why a part says more than what it rests on can show."""
        rows = [r for c in p.records if (r := self.search.row(c.id))]
        for t in self._places(p):
            why = self._differs(p, t, rows) if p.finding == "differs" else self._shown(p, t, rows)
            if why:
                return [why]
        return []

    def _places(self, p: Part) -> Iterator[_Text]:
        """The part's own words in the claim; the same words twice are read at both places."""
        at, claim = self.claim.find(p.words), _level(claim_other.stop_outside(self.claim))
        while at >= 0:
            texts = [
                self.check._own_words(  # noqa: SLF001
                    claim, p.model_copy(update={"words": claim[:n]}), "\0", True
                )
                for n in (at, at + len(p.words), len(claim))
            ]
            a, b = len(texts[0]), max(len(texts[0]), len(texts[1]))
            yield _Text(texts[2], a, b)
            at = self.claim.find(p.words, at + 1)

    def _shown(self, p: Part, t: _Text, rows: list[Any]) -> str:
        for m, kind in self._words(p, t, rows):
            if kind == "habit":
                return (
                    f"no file can show {m[0].strip()!r}: it speaks of more than any records hold;"
                    " open"
                )
            if why := (
                self._apart(p, t, m, rows) if kind == "gap" else self._carried(p, t, m, kind, rows)
            ):
                return self._refusal(m[0].strip(), why)

        why_ = _REASON_OF_ELSE.sub(" , ", ca._blank(p.why))
        if (m_ := _REASON.search(why_)) and not self._reason_carried(p, t, rows):
            return self._refusal(m_[0].strip(), "it rests on no search that would have found them")
        return ""

    def _apart(self, p: Part, t: _Text, m: re.Match[str], rows: list[Any]) -> str:
        """Why the records do not carry a time without contact."""
        at = self.claim.find(p.words)
        told = [
            r for q in self.parts if self.claim.find(q.words) < at
            for r in self._rows(c.id for c in q.records)
        ]  # fmt: skip
        a, b = t.sentence(m.start())
        days = [s.first for s in self._single_days(t, a, b, {})]
        for d in ca._DAY.finditer(" " * a + t.all[a:b]):  # "not next in contact until March 20"
            if re.search(r"\b(?:until|till) $", t.all[: d.start()], re.I):
                days = [x] if (x := self._day(d, t.all, t.years)) else days
        kinds = _kinds(t.all[m.start() : m.end()] + re.split(r"[.;,]", t.all[m.end() :][:16])[0])
        return claim_gaps.Gaps(self.check).problem(m, kinds, days, told, rows)

    @staticmethod
    def _refusal(word: str, why: str) -> str:
        return (
            f"{word!r} speaks for more than the records it cites, and {why}; so it is open, a part"
            " of its own"
        )

    def _words(self, p: Part, t: _Text, rows: list[Any]) -> Iterator[tuple[re.Match[str], str]]:
        """Each word of a part that speaks of more than its records, and what it says of them."""
        text = _NO_DENIAL.sub(_spaces, _PLAIN_USE.sub(_spaces, t.all))
        for daily in self.check.counter.held_daily(p.words):  # "every day", and each has one
            text = re.sub(rf"(?i)\b{re.escape(daily)}\b", _spaces, text)
        # the end of a quote's own frame: "read only ~", "the entire message read ~"
        text = self._quotes_whole(p, text, rows)
        if any(r.direction == "missed" for r in rows):  # the mark itself says that nobody took it
            text = without_untaken(text)

        for m in claim_gaps.GAP.finditer(text):
            if t.start <= m.start() < t.end:
                yield m, "gap"
        text = claim_gaps.GAP.sub(_spaces, text)  # what is let through is read

        def here(rx: re.Pattern[str]) -> Iterator[re.Match[str]]:
            return (m for m in rx.finditer(text) if t.start <= m.start() < t.end)

        for m in here(_HABIT):
            if m[0].casefold() != "each time" or not (
                self._all_cited(p, t, m, rows) or self._all_mentioned(p, rows)
            ):
                yield m, "habit"
        for m in here(_NEGATIVE):
            if re.match(r"\s+(?:\w+ )?(?:but|except|besides|other than)\b", text[m.end() :], re.I):
                yield m, "all"  # "nobody but QUILL": only him
            elif not self._harmless_no(t, m, rows):
                yield m, "none"
        for m in here(_NEW):
            if not self._says_new(text, m, rows):
                yield m, "new"
        for m in here(_RANK):
            word = (m[1] or "").casefold()
            if word not in _NO_RANK:
                kind = "long" if word in _LONGEST else "short" if word in _SHORTEST else "rank"
                if not (kind != "rank" and self._of_counted(p, t, m, kind, rows)):
                    yield m, kind
        for m in here(_COURSE):
            yield m, "rank"
        for rx, kind in ((_FIRST, "first"), (_LAST, "last"), (_ALL, "all"), (_SHARE, "share")):
            for m in here(rx):
                if kind in ("first", "last") and self._in_order(t, m, rows):
                    continue
                if kind != "share" and self._of_counted(p, t, m, kind, rows):
                    continue
                if self._ends_of_period(t, m) or self._own_ends(p, t, m, rows):
                    continue
                if m[0].endswith("time") and self._told_before(p, t, m, rows):
                    continue
                if claim_other.until_told(self, t.all[slice(*t.sentence(m.start()))], m[0], rows,
                    t.all[m.end() : t.sentence(m.start())[1]]):  # fmt: skip
                    continue
                if claim_other.ends_of_counted(self, p, t, m, rows):
                    continue
                yield m, kind
        for m in _WHOLE.finditer(text):
            if re.match(rf"\W*(?:the )?(?:one|first|last|second|third|fourth|{_ONE}|\d+) of\b",
                        m[0], re.I):  # fmt: skip
                continue  # "the second of those calls"
            verb = next(g for g in ("verb", "verb1", "verb2", "verb3", "verb4") if m[g])
            if t.start <= m.start(verb) < t.end and not self._counted_before(p, t, m, rows):
                yield m, "whole"

    # ------------------------------------------------------------------ words that are no reach

    def _quotes_whole(self, p: Part, text: str, rows: list[Any]) -> str:
        """ "The entire message read ..." and "wrote only ..." where the quote is all it holds."""

        held = {ca._words(r.text) for r in rows if r.group}
        if not any(ca._words(q) in held for q in ca._QUOTED.findall(p.words)):
            return text
        return re.sub(
            r"\b(?:entire|whole|full)\b(?= (?:message|text|reply|post|note"
            r"|body)\b[^.;,\x00]{0,20}\x00)"
            r"|\bonly\b(?= (?:the (?:single )?words? )?\W*\x00)",
            _spaces,
            text,
            flags=re.I,
        )

    def _harmless_no(self, t: _Text, m: re.Match[str], rows: list[Any]) -> bool:
        """A "not" that a cited record itself holds: a missed call, a blank text or side, or part of
        what somebody said."""
        a, b = t.clause(m.start(), whole=True)
        before, after = t.all[a : m.start()], t.all[m.start() : b]
        if _NOT_TAKEN.match(after) and any(
            r.direction == "missed" and not self._outside(r, t.all[a:b]) for r in rows
        ):
            return True
        if rows and _BLANK_TEXT.match(after):
            return all(r.group and not r.text.strip() for r in rows)
        if rows and _BLANK_SIDE.match(after):
            return all(r.sides[0] is None or not r.sides[1] for r in rows)
        if not any(r.group for r in rows):
            return False
        if _SILENT_WORDS.search(before) and not _TELLS.search(after) or _SILENT_WORDS.match(after):
            return bool(re.search(r"\b(?:message|text|reply|he|she|note|wrote|it)\b", before, re.I))
        told = list(_TELLS.finditer(before))
        between = before[told[-1].end() :] if told else ""
        return bool(
            told
            and _WHAT_WAS_SAID.search(between)
            and not re.search(r"[,;\x00]|\b(?:and|but|when|while|after|before)\b", between)
        )

    @staticmethod
    def _says_new(text: str, m: re.Match[str], rows: list[Any]) -> bool:
        """The message's own words call the same thing new."""
        thing = re.match(r"\W+(?:\w+\W+)?", text[m.end() :])
        said = [w for w in re.findall(r"[^\W_]{3,}", text[m.end() : m.end() + 40].casefold())[:2]]
        return bool(thing) and any(
            re.search(rf"\bnew\W+(?:\w+\W+)?{re.escape(w.rstrip('s'))}", r.text, re.I)
            for r in rows
            for w in said
        )

    def _in_order(self, t: _Text, m: re.Match[str], rows: list[Any]) -> bool:
        """ "First called and then texted", "first at 9:12 and again at 9:56", with both cited in
        that order."""
        if m[0].casefold() != "first" or re.search(
            r"\b(?:the|his|her|their|'s) $", t.all[: m.start()]
        ):
            return False
        timed = sorted((r for r in rows if r.ts), key=lambda r: r.ts)
        _, b = t.sentence(m.start())
        then = re.search(r"\b(?:then|again|before|later|afterwards?)\b", t.all[m.end() : b], re.I)
        if len({r.ts for r in timed}) < 2 or not then:
            return False
        kinds = [
            _kinds(t.all[a:z])
            for a, z in ((m.end(), m.end() + then.start()), (m.end() + then.end(), b))
        ]
        return all(
            len(k) != 1 or bool(r.group) == (k == {"messages"})
            for k, r in zip(kinds, (timed[0], timed[-1]), strict=True)
        )

    def _ends_of_period(self, t: _Text, m: re.Match[str]) -> bool:
        """ "From March 1 until March 5": the joint or the opening of a period the claim names."""
        a, b = t.sentence(m.start())
        return any(
            s.start <= m.start() < s.end or 0 <= s.start - m.end() <= 1
            for s in self._spans(t, a, b)
        ) and bool(re.match(r"(?:until|till|beginning|starting|commencing|the end)$", m[0], re.I))

    def _own_ends(self, p: Part, t: _Text, m: re.Match[str], rows: list[Any]) -> bool:
        """The start and the end of one cited call, and the first or last words of one message."""
        if not re.match(r"(?:began|begins|beginning|start|end|commenc|until|till)", m[0], re.I):
            return False
        if not rows or len(self._events(rows)) != 1 and not self._one_of(t, m):
            return False
        a, b = t.clause(m.start(), whole=True)
        before, after = t.all[a : m.start()], t.all[m.end() : b]
        if all(r.group for r in rows):
            return self._own_words_begin(p, before, after, rows, m[0])
        if any(r.group for r in rows) and not any(not r.group for r in rows):
            return False
        if _CONTACT.search(before) or re.search(rf"\b{_MANY}\b", before, re.I):
            return False
        if re.match(r"(?:until|till)$", m[0], re.I):
            return bool(re.match(rf"\s+{_TIME}\b", after)) and bool(
                re.search(r"\b(?:call|chat|line)\b", before, re.I)
            )
        subject = re.sub(r"\([^)]*\)", " ", before)
        about = re.search(
            r"\b(?:call|chat|one|which|that|first|second|third|fourth"
            r"|fifth)\b([^;]*)$",
            subject,
            re.I,
        )
        if not about or not self._faced(about[1], rows):
            return False
        if not re.match(
            rf"\s+(?:(?:at|only|exactly|less than|with|after) )*(?:{_TIME}|{_ONE}|an?|half|on|the"
            r" same|that)\b",
            after,
            re.I,
        ):
            return False
        # "the call that began at 8:43": which call it was, and the rest is about something else
        named = re.search(r"\b(?:call|chat) (?:that|which) $", before, re.I)
        return bool(named and re.match(rf"\s+at {_TIME}\b", after, re.I)) or self._faced(
            after, rows
        )

    @staticmethod
    def _own_words_begin(p: Part, before: str, after: str, rows: list[Any], word: str) -> bool:
        """'A text that began "Your code"': the quote is that message's own first words."""

        if not re.match(
            r"[^\w\x00]*(?:with (?:the words? )?)?[^\w\x00]*\x00\W*(?:$|and\b|[.,;)])", after
        ) or not re.search(
            r"\b(?:message|text|post|reply|note|caption|email|which|that|one|it|first|last"
            r"|second)\b"
            r"[^;]*$",
            before,
            re.I,
        ):
            return False
        said = [ca._words(q) for q in ca._QUOTED.findall(p.words)]
        held = [ca._words(r.text) for r in rows]
        fits = str.endswith if word.casefold().startswith("end") else str.startswith
        return any(fits(h, q) for h in held for q in said if q)

    @staticmethod
    def _one_of(t: _Text, m: re.Match[str]) -> bool:
        """ "The third, which began at 3:36": one of several, whichever records stand beside it."""
        a, _ = t.clause(m.start(), whole=True)
        return bool(
            re.search(
                r"\b(?:second|third|fourth|fifth|a (?:\w+ ){0,2}(?:call|chat)|that call"
                r"|the call|the \w+ call (?=(?:that|which) $))\b",
                t.all[max(0, a - 40) : m.start()],
                re.I,
            )
        )

    def _faced(self, words: str, rows: Iterable[Any]) -> bool:
        """Whether every word is one a record prints of itself, a name, a number or a time, or a
        word of the cited messages. What it cannot read, it does not let through."""

        fine = set(_ON_ITS_FACE)
        for r in rows:
            fine |= set(ca._words(self.search.line(r.id)).split())
        fine |= {w for n in (*self.search.known, *self.search.apps) for w in ca._words(n).split()}
        return all(
            w.casefold() in fine or w.isdigit() or any(ch.isdigit() for ch in w)
            for w in re.findall(r"[^\W_]+", words.replace("'s", " ").replace("n't", " "))
        )

    # ------------------------------------------------------------------ records just counted

    def _sets(self, p: Part, t: _Text, before: int) -> list[tuple[int, list[list[Any]]]]:
        """The records a claim counts before (or at) a place, each set as what the answer cites or
        finds for that very number."""

        out: list[tuple[int, list[list[Any]]]] = []
        text = ca._countable(t.all[:before])
        counts = [(ca._number(m[1]), m[2]) for m in _COUNTS.finditer(text)
                  if not _LOOSE.search(text[: m.start()])]  # fmt: skip
        counts += [({"twice": 2, "thrice": 3}[m[0].casefold()], "times")
                   for m in re.finditer(r"\b(?:twice|thrice)\b", text, re.I)]  # fmt: skip
        if not counts:
            return []
        cited = {q.words: self._rows(c.id for c in q.records) for q in self.parts}
        found = [
            (f, self._rows(f.ids), q)
            for q in self.parts
            for s in q.searches
            if s.search in ("messages", "calls")
            for f in [self.search.run(s.search, s.filters)]
            if f.total <= 500
        ]
        for n, what in dict.fromkeys(counts):
            kinds = _kinds(what)
            fits = [
                [r for r in rows if len(kinds) != 1 or bool(r.group) == (kinds == {"messages"})]
                for rows in (*cited.values(), sum(cited.values(), []))
            ]
            sets = [rows for rows in fits if len(self._events(rows)) == n]
            sets += [rows for f, rows, _ in found if f.least <= n <= f.total]
            # a count the records contradict still says which records it counts
            sets += [rows for _, rows, q in found if q.finding == "differs"
                     and _COUNTS.search(ca._countable(q.words))]  # fmt: skip
            if sets:
                out.append((n, sets))
        return out

    def _rows(self, ids: Iterable[str]) -> list[Any]:
        return [r for i in dict.fromkeys(ids) if (r := self.search.row(i))]

    def _events(self, rows: Iterable[Any]) -> list[list[Any]]:
        """The rows with the copies another phone holds of one counted once."""
        return self.search.joined(sorted(rows, key=lambda r: (r.ts is None, r.ts, r.id)))

    def _of_counted(self, p: Part, t: _Text, m: re.Match[str], kind: str, rows: list[Any]) -> bool:
        """An order among records the claim has counted, with that many cited or found, the cited
        one at that end, and nothing said of it but what a record prints."""
        a, b = t.clause(m.start(), whole=True)
        said = t.all[m.end() : b]
        named = re.match(
            rf"(?: (?:of (?:the )?(?:{_ONE}|\d+|them|these|those|which|whom)|(?:{_ONE}|\d+)"
            rf"|{_ITEM})\b)*",
            said,
            re.I,
        )
        rest = said[named.end() :] if named else said
        if kind == "all":
            if not re.match(r"(?:all|every|each|only)$", m[0].strip(), re.I) or not re.search(
                r"\w", rest
            ):
                return False
        # "two calls, the first from X and the second from Y", with those two cited and no others
        if kind in ("first", "last") and re.match(r"(?:,? (?:was|came))? (?:from|to|by)\b", said):
            mine = len(self._events(rows))
            if any(n == mine > 1 for n, _ in self._sets(p, t, m.start())):
                return True
        if _ALL_THEY_MADE.match(rest) or (
            _OF_ALL.match(rest)
            and (kind != "all" or named and named[0])
            and not (named and self._counts_them(named[0], self.claim[m.end() : b], rows, kind))
        ):
            return False
        if _WHEN_ELSE.search(rest):
            return False
        if kind == "first" and re.search(r"\bthe second\b", rest) and self._all_mentioned(p, rows):
            return len(self._events(rows)) == 2
        # "exactly as long as the first": the other of two cited records
        if kind == "first" and len(self._events(rows)) > 1 and not re.search(r"\w", rest):
            if re.search(r"\b(?:than|as|after|before) the $", t.all[a : m.start()], re.I):
                return True
        if not self._faced(rest, rows) or not self._faced(
            re.sub(r"^.*[,;]", "", t.all[a : m.start()]), rows
        ):
            return False
        within = m.end() + (named.end() if named else 0)
        for _, sets in self._sets(p, t, within):
            for held in sets:
                if self._at_end(held, rows, kind):
                    return True
        return False

    def _counts_them(self, named: str, rest: str, rows: list[Any], kind: str) -> bool:
        """Whether "the longest of the five calls with X" has those five cited, and the one at
        that end stands on every day the words give it."""
        m = re.match(rf" of the ({_ONE}|\d+) {_ITEM}$", named, re.I)
        if not m or kind == "all" or len(self._events(rows)) != ca._number(m[1]):
            return False
        ends = [r for r in rows if self._at_end(rows, [r], kind)]
        days = [d for x in ca._DAY.finditer(rest) if (d := ca._date(x, None))]
        return bool(ends) and all(
            any((t.month, t.day) == d[1:] for t, _ in self.check._moments([r.id], None, self.claim))
            for r in ends[:1]
            for d in days
        )

    @staticmethod
    def _at_end(held: list[Any], rows: list[Any], kind: str) -> bool:
        """Whether a cited row stands at that end of a set."""
        if kind == "all":
            return bool(held)
        if kind in ("long", "short"):
            lengths = [r.duration_s for r in held if r.duration_s is not None]
            ends = max(lengths, default=None) if kind == "long" else min(lengths, default=None)
            return ends is not None and any(r.duration_s == ends for r in rows)
        times = [r.ts for r in held if r.ts]
        if not times:
            return False
        ends = [f(times) for f, k in ((min, "last"), (max, "first")) if kind != k]
        return any(r.ts and abs(r.ts - end) <= timedelta(seconds=60) for r in rows for end in ends)

    def _counted_before(self, p: Part, t: _Text, m: re.Match[str], rows: list[Any]) -> bool:
        """Whether "the calls" are those the claim has counted earlier, all of them cited or
        found, and not a wider set that the words themselves describe."""
        described = re.search(
            rf"\b{_SET}\b\s+(?:that|which|made|sent|placed|between|to|from|with|in|on)\b"
            r"|\bof\b|'s?\b",
            m[0],
            re.I,
        )
        if described:
            return False
        if re.match(r"both\b", m[0], re.I):  # it counts them itself: "both texts arrived"
            kinds = _kinds(m[0])
            return (
                len(
                    self._events(
                        r
                        for r in rows
                        if not kinds or ("messages" if r.group else "calls") in kinds
                    )
                )
                == 2
            )
        return bool(self._sets(p, t, m.start())) or self._all_mentioned(p, rows)

    def _told_before(self, p: Part, t: _Text, m: re.Match[str], rows: list[Any]) -> bool:
        """ "A second time" beside the first one: both have their time in the sentence, or an
        earlier part cites the first."""

        nth = ["second", "third", "fourth", "fifth"].index(m[0].split()[1].casefold()) + 2
        a, b = t.sentence(m.start())
        at = self.claim.find(p.words)
        told = {r.id: r for r in rows}
        for q in self.parts:
            if self.claim.find(q.words) < at:
                told |= {r.id: r for r in self._rows(c.id for c in q.records)}
        apart = len(ca._CLOCK.findall(t.all[a:b])) >= nth or len(told) > len(rows)
        return apart and len(self._events(told.values())) >= nth

    def _all_cited(self, p: Part, t: _Text, m: re.Match[str], rows: list[Any]) -> bool:
        """Whether "each time" speaks of the calls the claim has just counted, all of them cited:
        "called four times, each time for less than a minute"."""
        mine = self._events(rows)
        return any(
            n == len(mine) and any(self._events(held) == mine for held in sets)
            for n, sets in self._sets(p, t, m.start())
        )

    def _all_mentioned(self, p: Part, rows: list[Any]) -> bool:
        """Whether a part cites two or more records, and every one of their kind that the parts
        before it cite: "she called X and then Y; each call ran three minutes"."""
        at = self.claim.find(p.words)
        told = [
            r
            for q in self.parts
            if self.claim.find(q.words) < at
            for r in self._rows(c.id for c in q.records)
        ]
        kinds = {bool(r.group) for r in rows}
        told = [r for r in {r.id: r for r in told}.values() if bool(r.group) in kinds]
        mine = self._events(rows)
        return (
            len(mine) > 1
            and len(self._events(told)) == len(mine)
            and {r.id for r in rows} <= {r.id for r in told}
        )

    # ------------------------------------------------------------------ what a search carries

    def _carried(self, p: Part, t: _Text, m: re.Match[str], kind: str, rows: list[Any]) -> str:
        """Why no search of the part carries the word, or ""."""
        if kind in ("new", "rank"):
            return "no search shows that of the others"
        searches = [s for s in p.searches if s.search in ("messages", "calls")]
        if (
            not searches
            or kind == "none"
            and all(self.search.run(s.search, s.filters).total for s in searches)
        ):
            return (
                "it rests on no search that finds nothing"
                if kind == "none"
                else "it rests on no search that would have found the others"
            )
        a, b = t.clause(m.start(), whole=kind in ("none", "end"))
        said = t.all[a:b]
        needs = _kinds(said) or _kinds(t.all[slice(*t.sentence(m.start()))])
        if kind == "none" and rows and not needs:
            needs = {"messages"} if all(r.group for r in rows) else {"calls"}
        needs = needs or {"messages", "calls"}
        if lost := needs - {s.search for s in searches}:
            return (
                f"it needs a search of the {' and the '.join(sorted(lost))} too: 'contact' is by"
                " message and by call"
            )
        why = ""
        for what in sorted(needs):
            for s in (s for s in searches if s.search == what):
                if not (why := self._carries(t, m, kind, s, rows, (a, b))):
                    break
            if why:
                return why
        return ""

    def _carries(
        self, t: _Text, m: re.Match[str], kind: str, s: Any, rows: list[Any], at: tuple[int, int]
    ) -> str:

        span = self._period(t, m, kind, s.filters, rows)
        if span is None:
            return (
                "its search would not have found every other one: the claim names no period with"
                " both a start and an end that the search covers, and these files cannot show what"
                " lies outside them; if the claim does name one, search with 'after' and 'before'"
                " on those very days"
            )
        said = t.all[slice(*at)]
        if kind == "all" and _REPLIED_TO.search(t.all[: m.start()]):
            return "no search shows that each of them got an answer"
        found, gaps = self._everything(t, m, kind, s, said, span)
        if gaps:
            return "its search would not have found every other one: " + "; ".join(gaps[:3])
        if kind == "none":
            said = _affirmed(said)
        elif only := _ONLY_WITH.search(said):  # "texted only QUILL": the others are not with him
            said = said[: only.start()]
        there = [r for r in found if not (len(found) <= 200 and self._outside(r, said))]
        if kind == "none" or (kind == "last" and not rows):
            return f"these files hold one: {there[0].id}" if there else ""
        cited = {r.id for r in rows}
        if (
            n := _COUNTS.search(ca._countable(t.all[slice(*at)]))
            if "total" in m[0].casefold()
            else None
        ):
            return (
                "" if len(self._events(there)) == ca._number(n[1]) else "a search finds another sum"
            )
        if kind in ("first", "last", "long", "short", "end"):
            if self._at_end(there, rows, kind):
                return ""
            side = {"first": "earlier", "last": "later", "long": "longer", "short": "shorter"}
            return f"a search of the period also holds {side.get(kind, 'other')} ones"
        verb = t.all[at[1] : t.sentence(m.start())[1]] if _COPULA.match(t.all, at[1]) else ""
        fits = [r for r in there if self._fits(r, verb, r.id in cited)]
        if kind == "share":
            return "" if len(fits) * 2 > len(there) else "a search of the period finds more others"
        if not there or len(fits) == len(there):
            return "" if there else "a search of the period finds none of them"
        other = next(r.id for r in there if r not in fits)
        return f"a search of the period also finds {other}, which it does not cite"

    def _fits(self, r: Any, said: str, cited: bool) -> bool:
        """Whether what is said of all holds for one of them: for one that is cited unless its
        sides or its way say otherwise, for another only when its side or its way is all that is
        said ("were with QUILL", "was incoming")."""

        said = re.sub(rf"^\W*(?:{_COPULA.pattern})", " ", said, flags=re.I)
        said = f"{'message' if r.group else 'call'} {_ALL.sub(' ', _SHARE.sub(' ', said))}"
        if self._outside(r, " ".join(said.split())):
            return False
        names = {w for n in self.search.known for w in ca._words(n).split()}
        told = set(ca._words(said).split()) - set("with from to by between the and of in".split())
        told -= {"call", "calls", "message", "messages"}
        return cited or bool(told) and told <= names | {"incoming", "outgoing"}

    def _outside(self, r: Any, said: str) -> bool:
        """Whether a record is plainly none of those the words speak of: another kind, another
        way, or between others."""
        said = re.sub(r"\bthe two\b", "them", said, flags=re.I)  # no "DFIR TWO"
        kinds = _kinds(said)
        if len(kinds) == 1 and bool(r.group) != (kinds == {"messages"}):
            return True
        if r.group and _BY_TEXT.search(said) and not self.search.by_text(r):
            return True
        ways = {w for w in ("incoming", "outgoing", "missed") if re.search(rf"\b{w}\b", said, re.I)}
        if len(ways) == 1 and r.direction not in (*ways, "unknown"):
            if not (ways == {"incoming"} and r.direction == "missed"):
                return True

        if self.check.counter.sides(r)[3]:  # it may be the one meant: nobody can tell
            return False
        return bool(
            self.check.who.unstored(said, (0, len(said)), [r], why=self._reason, labels=True)
        )

    def _everything(
        self, t: _Text, m: re.Match[str], kind: str, s: Any, said: str, span: _Span
    ) -> tuple[list[Any], list[str]]:
        """What the files hold over the period of the kind the words speak of, and why they might
        not hold it all. Only a phone, an app, a person or a kind that the words name narrows it."""
        a, b = t.sentence(m.start())
        sentence = t.all[a:b]
        f = s.filters
        base = self._days_of(span, f)
        app = f.get("app", "")
        named = bool(app) and (
            self._app_named(app, sentence)
            or bool(_POINTS_TO.search(sentence) and self._app_named(app, t.all))
        )
        if app and named:
            base["app"] = app
        if f.get("kind") and _kind_named(f["kind"], sentence):
            base["kind"] = f["kind"]
        for k in ("with", "from", "to"):
            if f.get(k) and "with" not in base and self._person_named(f[k], t, m, said, kind):
                base["with"] = f[k]
        rows: list[Any] = []
        gaps: list[str] = []
        if not app:
            gaps.append("no app was named, and an app these files do not hold could hold others")
        # "the TARGET PHONE holds no calls": of its own file, by the document's word for it
        filed = {
            d for n in claim_named.phones(self.check, self.claim[a:b]) if n.filed for d in n.phones
        }
        for did in (
            sorted(filed) or self.search.phones_of(sentence) or self.search.phones_of(t.all)
        ):  # fmt: skip
            here = {**base, "phone": did}
            rows += self._rows(self.search.run(s.search, here).ids)
            gaps += [g for g in self.search.gaps(s.search, here) if not g.startswith("no app was")]
        return rows, list(dict.fromkeys(gaps))

    @staticmethod
    def _days_of(span: _Span, f: dict[str, str]) -> dict[str, str]:
        if not span.exact:
            return {k: f[k] for k in ("after", "before")}
        low = f" {span.low // 60:02}:{span.low % 60:02}" if span.low is not None else ""
        high = f" {span.high // 60:02}:{span.high % 60:02}" if span.high is not None else ""
        return {"after": f"{span.first}{low}", "before": f"{span.last}{high}"}

    @staticmethod
    def _app_named(app: str, sentence: str) -> bool:

        plain = ca._plain(app)
        if plain in ca._plain(sentence):
            return True
        if "call log" in plain:
            return bool(re.search(r"\b(?:call )?logs?\b", sentence, re.I))
        return plain in ("sms", "native messages", "imessage", "messages") and bool(
            _BY_TEXT.search(sentence)
        )

    def _person_named(self, who: str, t: _Text, m: re.Match[str], said: str, kind: str) -> bool:
        """Whether the words keep to that person themselves: "her only call to QUILL" does,
        "the only caller was QUILL" and "called nobody but QUILL" do not."""

        names = {ca._plain(who)} | {ca._plain(n) for n in self.search.names_for(who)}
        digits = re.sub(r"\D", "", who)

        def said_in(text: str) -> bool:
            plain = ca._plain(text)
            for n in names:
                for x in re.finditer(rf"(?<![\w.@-]){re.escape(n)}(?![\w-]|\.\w)", plain):
                    if not _ALL_BUT.search(plain[: x.start()]):
                        return True
            for x in re.finditer(r"\+?\d[\d() .-]{2,}\d", text):
                d = re.sub(r"\D", "", x[0])[-10:]
                if len(d) >= 4 and (digits.endswith(d) or any(n.endswith(d) for n in names)
                                    or len(digits) >= 4 and d.endswith(digits[-10:])):  # fmt: skip
                    return True
            return False

        if said_in(said):
            return True
        return bool(_POINTS_TO.search(said)) and said_in(t.all)

    # ------------------------------------------------------------------ the period

    def _period(
        self, t: _Text, m: re.Match[str], kind: str, f: dict[str, str], rows: list[Any]
    ) -> _Span | None:
        """The period the claim names for this very word, when the search covers it."""
        a, b = t.sentence(m.start())
        years = {int(x[1][:4]) for v in f.values() if (x := _ISO.match(v.strip()))}
        t = _Text(t.all, t.start, t.end, years)
        lo, hi = t.clause(m.start(), whole=kind in ("none", "end"))
        spans = [
            s
            for s in self._spans(t, a, b)
            if lo <= s.start < hi or _LEADS.match(t.all[a : s.start]) and s.end <= m.end() + (b - a)
        ]
        if not spans and a and _POINTS_BACK.search(t.all[a:b]):
            spans = self._spans(t, *t.sentence(a - 1))
        if _THAT_DAY.search(t.all[lo:hi]):
            return None
        if kind == "first" and re.match(rf"(?:begin|start|commenc)\w* (?:at|around|about) {_TIME}",
                                        t.all[m.start() :], re.I):  # fmt: skip
            days = self._single_days(t, a, m.start(), f)
            spans += [s for s in days if _LEADS.match(_WEEKDAY.sub("", t.all[a : s.start]))]
        if kind in ("first", "last"):  # "his last text to her on May 4 left at 9:10"
            days = self._single_days(t, m.end(), b, f)
            spans += [s for s in days if claim_other.of_that_day(t.all, m.end(), s.start, s.end)]
        if kind == "whole" or kind == "none" and not rows:  # one day, of the calls themselves
            spans += self._single_days(t, lo, min(hi, m.end()) if kind == "whole" else hi, f)
            if kind == "none":
                spans += [
                    s
                    for s in self._single_days(t, a, b, f)
                    if _LEADS.match(_WEEKDAY.sub("", t.all[a : s.start]))
                ]
        return next((s for s in spans if self._covers(s, f)), None)

    @staticmethod
    def _covers(s: _Span, f: dict[str, str]) -> bool:
        """Whether a search asks for the period: each end within a day of it, or, where the claim
        gives times, from no later than its start to no earlier than its end."""
        ends = [_ISO.fullmatch(f.get(k, "").strip()[:16]) for k in ("after", "before")]
        if not all(ends):
            return False
        for x, day, minute, way in zip(
            ends, (s.first, s.last), (s.low, s.high), (1, -1), strict=True
        ):
            assert x is not None  # noqa: S101
            try:
                asked = date.fromisoformat(x[1])
            except ValueError:
                return False
            at = int(x[2]) * 60 + int(x[3]) if x[2] else None
            if minute is None:
                if at not in (None, 0, 1439) or abs((asked - day).days) > 1:
                    return False
            elif at is None:
                if (day - asked).days * way < 0:
                    return False
            elif abs((asked - day).days) > 1 or (
                ((day - asked).days * 1440 + minute - at) * way < 0
            ):
                return False
        return True

    def _spans(self, t: _Text, a: int, b: int) -> list[_Span]:
        """The periods with a start and an end that a sentence names."""

        text = " " * a + t.all[a:b]
        years = t.years
        days = [(d, x) for d in ca._DAY.finditer(text) if (x := self._day(d, t.all, years))]
        out = [
            _Span(s, e, lo, hi)
            for s, e, x, y in ca._day_ranges(text)
            if (lo := _real(x, years)) and (hi := _real(y, years))
        ]
        for m in ca._MONTH_ONLY.finditer(ca._undated(text)):
            if 0 < int(m[2]) < 9999:
                first = date(int(m[2]), ca._MONTH[ca._lower(m[1])[:3]], 1)
                last = (first + timedelta(days=31)).replace(day=1) - timedelta(days=1)
                out.append(_Span(m.start(), m.end(), first, last))
        for m in re.finditer(r"\b(?:in|during|throughout|of) (20\d\d)\b(?![-/])", text, re.I):
            out.append(_Span(m.start(1), m.end(), date(int(m[1]), 1, 1), date(int(m[1]), 12, 31)))
        for d, x in days:  # "in the ten days after March 4", "the week of March 4"
            if n := _STRETCH.search(text[: d.start()]):
                size = (ca._number(n[1]) if n[1] else 1) * (7 if n[2][0] in "wW" else 1)
                if not size < x.toordinal() < date.max.toordinal() - size:
                    continue
                way = n[3].casefold()
                ends = (x - timedelta(days=size), x) if way in ("before", "preceding") else (
                    x, x + timedelta(days=size))  # fmt: skip
                out.append(_Span(n.start(), d.end(), *ends, exact=False))
        for (d, x), (e, y) in zip(days, days[1:], strict=False):  # "after ... and before ..."
            if (
                re.search(r"\b(?:after|since|following) $", text[: d.start()], re.I)
                and re.fullmatch(
                    r"\W*(?:(?:and|but) )?(?:before|until|till|through) ",
                    text[d.end() : e.start()],
                    re.I,
                )  # fmt: skip
                and x <= y
            ):
                out.append(_Span(d.start(), e.end(), x, y, exact=False))
        out += [_Span(s, e, x, y) for s, e, x, y in claim_other.to_months_end(text, days)]
        clocks = ca._clock_ranges(text)
        for (s, _, lo, hi), (_, e, *_rest) in zip(clocks[::2], clocks[1::2], strict=False):
            for _, x in days:
                last = x + timedelta(days=1) if hi < lo else x
                out.append(_Span(s, e, x, last, lo, hi))
        return out

    def _single_days(self, t: _Text, a: int, b: int, f: dict[str, str]) -> list[_Span]:

        years = t.years
        return [
            _Span(d.start(), d.end(), x, x)
            for d in ca._DAY.finditer(" " * a + t.all[a:b])
            if (x := self._day(d, t.all, years)) and not ca._BOUND.search(t.all[: d.start()])
        ]

    @staticmethod
    def _day(d: re.Match[str], text: str, years: set[int]) -> date | None:

        x = ca._date(d, ca._year_near(list(ca._DAY.finditer(text)), d))
        return _real(x, years) if x else None

    # ------------------------------------------------------------------ a reason

    def _reason_carried(self, p: Part, t: _Text, rows: list[Any]) -> bool:
        """Whether a reason of what was not found has a search that would have found it."""
        whole = re.compile(r"(?s).+").match(t.all, t.start, t.end)
        if whole is None or not p.searches:
            return False
        return not self._carried(p, t, whole, "end" if rows else "none", rows)

    # ------------------------------------------------------------------ a part that differs

    def _differs(self, p: Part, t: _Text, rows: list[Any]) -> str:
        """A record breaks a "never", an "only", a "first" or an "all" only if it is itself one of
        the things the words deny."""
        text = _NO_DENIAL.sub(_spaces, _PLAIN_USE.sub(_spaces, t.all))
        for rx, kind in (
            (_NEGATIVE, "none"),
            (re.compile(r"\b(?:stopped|ceased|cut off|broke off)\b", re.I), "none"),
            (_RANK, "long"),
            (_FIRST, "first"),
            (_LAST, "last"),
            (_ALL, "all"),
        ):
            m = next((x for x in rx.finditer(text) if t.start <= x.start() < t.end), None)
            if m is None or not rows or self._own_ends(p, t, m, rows):
                continue
            if kind == "long":
                return self._not_longer(m, t, rows)
            a, b = t.clause(m.start(), whole=kind == "none")
            said = _affirmed(t.all[a:b]) if kind == "none" else t.all[a:b]
            if kind == "none" and all(self._outside(r, said) for r in rows):
                return (
                    f"{rows[0].id} is none of those that {m[0]!r} speaks of (it went the other way,"
                    " or is with somebody else, or of another kind), so it does not break it: open"
                )
            # "every call QUILL received": a call he made is none of them
            of = t.all[m.start() : t.sentence(m.start())[1]]
            cut = _COPULA.search(of)
            if kind == "all" and cut and all(self._outside(r, of[: cut.start()]) for r in rows):
                return (
                    f"{rows[0].id} is none of those that {m[0]!r} speaks of, so it breaks"
                    " nothing: open"
                )
            if why := self._elsewhere(t, m, kind, rows, (a, b)):
                return why
            return ""
        return ""

    def _elsewhere(
        self, t: _Text, m: re.Match[str], kind: str, rows: list[Any], at: tuple[int, int]
    ) -> str:
        """Why every cited record lies outside the days the words speak of, or on the side of a
        day where it breaks nothing."""

        a, b = t.sentence(m.start())
        years = t.years
        days = [
            (d, x)
            for d in ca._DAY.finditer(" " * a + t.all[a:b])
            if (x := self._day(d, t.all, years))
        ]
        local = [d for r in rows if (d := self._local_day(r))]
        if not days or len(local) < len(rows):
            return ""
        spans = self._spans(t, a, b)
        inside: Callable[[date], bool]
        if spans:
            local = [d for d in local if any(s.first <= d <= s.last or not s.exact for s in spans)]
            # "the first call of that week was on March 4": only an earlier one breaks it
            own = [x for x in days if not any(s.start <= x[0].start() < s.end for s in spans)]
            if local and kind in ("first", "last") and len(own) == 1:
                x = own[0][1]
                local = [y for y in local if (y <= x if kind == "first" else y >= x)]
                if not local:
                    side = "before" if kind == "first" else "after"
                    return (
                        f"{rows[0].id} does not stand {side} {own[0][0][0]}, so it breaks no"
                        f" {m[0]!r}: open"
                    )
            if local:
                return ""
            what = "lies outside the period the claim names"
        elif len(days) == 1:
            d, x = days[0]
            bound = re.search(r"\b(before|prior to|until|till|after|since|following)(?: the)? $",
                              t.all[: d.start()], re.I)  # fmt: skip
            early = bool(bound) and bound[1].casefold() in ("before", "prior to", "until", "till")
            later = re.search(
                r"\b(?:again|another|further|more|after|since|once|then)\b", t.all[a:b], re.I
            )
            limits = at[0] <= d.start() < at[1] or _LEADS.match(t.all[a : d.start()])
            if bound:
                inside = (lambda y: y <= x) if early else (lambda y: y >= x)
            elif later and kind == "none":
                inside = lambda y: y >= x  # noqa: E731
            elif kind == "none" or limits and kind == "all":
                inside = lambda y: y == x  # noqa: E731
            elif kind in ("first", "last") and not limits:
                inside = (lambda y: y <= x) if kind == "first" else (lambda y: y >= x)
            else:
                return ""
            if any(inside(y) for y in local):
                return ""
            what = f"does not stand on the side of {d[0]} that would break it"
        else:
            return ""
        return f"{rows[0].id} {what}, so it breaks no {m[0]!r}: open"

    def _not_longer(self, m: re.Match[str], t: _Text, rows: list[Any]) -> str:
        """ "The longest call was one minute" differs only from a longer one."""

        word = (m[1] or "").casefold()
        length = ca._LENGTH.search(t.all[slice(*t.sentence(m.start()))])
        if word not in _LONGEST + _SHORTEST or not length:
            return ""
        want = (
            ca._number(length[4])
            if length[4]
            else float(ca._number(length[2]) if "." not in length[2] else length[2]) * 60
            + (ca._number(length[3]) if length[3] else 0)
        )
        held = [r.duration_s for r in rows if r.duration_s is not None]
        if any(h > want if word in _LONGEST else h < want for h in held):
            return ""
        return f"no call it cites is {'longer' if word in _LONGEST else 'shorter'}: open"

    def _local_day(self, r: Any) -> date | None:
        zone = self.search.zone(r.device_id)
        return r.ts.astimezone(zone).date() if r.ts and zone else None


_CONTACT = re.compile(
    rf"\b(?:{_CONTACTS}|chats?(?= between)|relationship|activity|pattern|calling|texting|messaging"
    r"|string|series|run|caller|thread|exchange|friendship|acquaintance)\b",
    re.I,
)
_NUMBER_WORD = rf"\d{{1,4}}|(?:{_ONE})(?:-\w+)?"
_COUNTS = re.compile(
    rf"(?<![\w,-])({_NUMBER_WORD})\s+(?:(?!\d)[\w-]+\s+){{0,3}}?"
    rf"({_MANY}|calls?|times|occasions|of (?:them|these|those|which))\b",
    re.I,
)
_STRETCH = re.compile(
    rf"\b(?:({_NUMBER_WORD}) |the |a )(days?|weeks?) (after|following|before|preceding|of|from"
    r"|starting|beginning)(?: on)? $",
    re.I,
)
_CALL_WORDS = re.compile(
    r"\b(?:calls?|called|calling|caller|phoned|phoning|dialed|dialled|rang|telephon\w+|voicemails?"
    r"|pick(?:ed)? up)\b(?! log)",
    re.I,
)
_MESSAGE_WORDS = re.compile(
    rf"\b(?:{_WRITTEN}|texted|texting|messaged|messaging|wrote|write|writing|written|sms|mms"
    r"|replied|replying)\b",
    re.I,
)
_REPLIED_TO = re.compile(
    r"\b(?:answer|repl|respond|return|acknowledg|react)\w* (?:to )?(?:\w+ly )?$", re.I
)
_BOTH_WORDS = re.compile(
    rf"\b(?:{_CONTACTS}|contacted|communicat\w+|in touch|heard|hear|reach(?:ed)?|silent|silence"
    r"|quiet|ignored?|respond\w*|response|answer(?:ed)?)\b",
    re.I,
)


def _kinds(said: str) -> set[str]:
    """The kinds of record a stretch of words speaks of; empty when it does not say."""
    said = re.sub(  # "no text from her reached him": a text is what did not
        rf"\b(?:{_WRITTEN}|{_CALLS})\b[^.;,]*?\breach(?:ed)?\b",
        lambda m: m[0][:-7],
        said,
        flags=re.I,
    )
    if _BOTH_WORDS.search(re.sub(r"\bcontact (?=\x00|saved|named|listed|(?-i:[A-Z]))", "", said)):
        if not re.search(r"\banswer(?:ed)?\b", said, re.I) or not _CALL_WORDS.search(said):
            return {"messages", "calls"}
    out = {"calls"} if _CALL_WORDS.search(said) else set()
    return out | ({"messages"} if _MESSAGE_WORDS.search(said) else set())


def _kind_named(kind: str, sentence: str) -> bool:
    words = [w.strip().casefold() for w in kind.split("|")]
    if all(w in ("sms", "mms", "rcs", "imessage") for w in words) and len(words) > 1:
        return bool(_BY_TEXT.search(sentence))
    return all(re.search(rf"\b{re.escape(w)}s?\b", sentence, re.I) for w in words)


def _affirmed(said: str) -> str:
    """The same words without the denial, so that a record can be held against them: "did not call"
    is "called"."""
    past = {"send": "sent", "write": "wrote", "make": "placed", "receive": "received", "get": "got",
            "reply": "replied"}  # fmt: skip
    s = re.sub(
        r"\b(?:did not|didn't|never|had not|hadn't|has not|not) (?:once |yet |ever )?"
        r"(call|text|send|write|message|contact|make|place|receive|get|reply|phone|answer|respond)"
        r"(?:ed)?\b",
        lambda m: past.get(m[1].casefold(), m[1] + ("d" if m[1][-1] == "e" else "ed")),
        said,
        flags=re.I,
    )
    s = re.sub(r"\bmade (?=no\b|none\b)", "placed ", s, flags=re.I)
    s = re.sub(r"\bstopped (call|text|messag|phon|writ)ing\b",
               lambda m: {"messag": "messaged", "phon": "phoned", "writ": "wrote"}.get(
                   m[1].casefold(), m[1] + "ed"), s, flags=re.I)  # fmt: skip
    s = re.sub(
        r"\b(?:no|not|never|none|nobody|nothing|neither|nor|without|any(?:one|body)?|had not)\b"
        r"|n't\b",
        " ",
        s,
        flags=re.I,
    )
    return " ".join(s.split())


def _real(x: tuple[int, int, int], years: set[int]) -> date | None:
    """A day as a date; one with no year is of the only year the claim names."""
    y = x[0] or (min(years) if len(years) == 1 else 0)
    try:
        return date(y, x[1], x[2])
    except ValueError:
        return None


def _spaces(m: re.Match[str]) -> str:
    return " " * len(m[0])
