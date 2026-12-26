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

A word is held to this only where it certainly speaks of what the files hold: it governs a call, a
message or a contact ("no calls", "the first text he sent", "all of her messages"), or an act of
calling and writing ("never replied", "called daily"), or of a contact as a whole ("dates from",
"was limited to", "went dark", "her top contact"), and the claim itself tells it. In what a
message is said to say, and wherever else such a word stands ("no charge", "the last line", "only
163 left"), it is left to the checks of a message's words.

An order among records the claim has just counted, and that are cited, needs no search: "called
twice; the first came at 9:20". It is refused only when the one cited stands at no such end.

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
from core.audit.claim_counts import reported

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
    r"|entries|(?:message|call) records"
    rf"|{_CONTACTS})"
)
# The contact of two as a whole; not an entry for one, nor the way to reach one
_CONTACT = (
    r"(?:(?:contact|communications?|dealings|traffic|correspondence|relationship|acquaintance)\b"
    r"(?! (?:entry|card|list|names?|numbers?|info\w*|for|saved|named|listed|details)\b))"
)
_BE = r"(?:was|were|is|are|had been|has been|have been|would be)"

# ---------------------------------------------------------------- the words

# A record, or contact as a whole; not the name, the text or the log of one.
_R = (
    rf"(?:{_CALLS}|messages?|imessages?|texts?|texting|calling|repl(?:y|ies)|responses?|answers?"
    rf"|{_CONTACTS}|(?:records?|trace|entry|entries)(?= (?:of|for|between|with)\b)"
    r"|attempts?(?= (?:to (?:call|contact|reach|text|message|phone)|at contact)\b))"
    r"\b(?! (?:logs?|names?|numbers?|text|body|preview|cards?|info\w*|details|lines?|threads?"
    r"|saved|listed|(?:to|as to|about) (?:the|that|his|her) question)\b)"
)
# "without message content", "no call waiting": the name of a record that only describes a thing
_OF_A_THING = re.compile(
    r"(?<=[a-rt-z]) (?!(?:to|from|by|of|for|with|within|between|at|on|in|into|over|after|before"
    r"|until|till|during|since|that|which|who|whom|when|where|while|as|or|and|nor|but|than|then|via"
    r"|through|about|regarding|concerning|again|back|either|ever|yet|there|here|he|she|they|it|his"
    r"|her|their|the|an|any|this|last|next|each|all|both|was|were|is|are|be|been|has|had|have|did"
    r"|does|could|would|can|will|may|might|came|went|got|made|ran|took|left|stood|exists?|whatsoever"
    r"|further|anywhere|tonight|messages?|texts?|calls?|voicemails?|repl(?:y|ies)|\w+ed|\w+ing"
    r"|\w+ly|\w*day)\b)[a-z]{3,}"
)
# What may stand between a word and the record it governs: "first recorded Telegram", "two"
_ADJ = (
    r"(?:(?!(?:of|in|to|into|from|the|an?|on|at|with|for|and|or|but|by|as|is|was|were|are|that|this"
    r"|which|who|had|has|have|he|she|they|it|if|than|line|word|one(?!-))\b)[\w'’-]+ )"
)
_OF_THE = r"(?:of (?:the|his|her|their|these|those|all|many|several|\S+['’]s?) )"
# Calling, writing, answering: the acts that leave a record, in the forms a denial takes.
_DID = (
    r"(?:(?:call(?:ed)?|phoned?|telephoned?|dial(?:l?ed)?|rang)(?! (?:it|this|that|off|for)\b)"
    r"|text(?:ed)?|messaged?|contact(?:ed)?|communicated?|repl(?:ied|y)|respond(?:ed)?"
    r"|answer(?:ed)?(?! (?:the|that|his|her|when|where|what|if|whether|how) (?!phone|call|message"
    r"|text))|wr(?:ote|ite|itten)(?= (?:back|again|to|him|her|them|(?-i:[A-Z]))|\W*$|[,.;])"
    r"|(?:heard?|gotten|got|get) (?:\w+ )?from|reach(?:ed)? out|(?:spoken?|spoke|speak)"
    r"(?= (?:to|with|again|by|on|over)\b|\W*$|[,.;])"
    r"|(?:sen[dt]|receiv(?:ed?)|got(?:ten)?|get|ma(?:de|ke)|place[d]?|had|have|return(?:ed)?"
    rf"|exchanged?|initiated?)(?= (?:[\w'’-]+ ){{0,4}}?{_R}))\b"
)
_DOING = r"(?:(?:call|phon|dial(?:l)?|text|messag|contact|communicat|writ|exchang|speak|talk)ing)\b"
_STILL = (
    r"(?: (?:ever|before|previously|once|again|since|yet|then|even|also|been|be|in turn|actually"
    r"|thereafter))*"
)
_NOT = r"(?P<k>never|not(?! to\b)|cannot|failed to|n['’]t)"
_NONE = re.compile(
    rf"(?:\b|(?<=[a-z])(?=n['’]t)){_NOT}{_STILL} (?:{_DID}|in (?:direct )?(?:contact|touch)\b)"
    rf"|\b(?P<k2>nobody|no one|neither(?! (?:message|text|call)\b))"
    rf"(?: (?:of (?:them|the two)|side|party|man|woman))?"
    rf"{_STILL} (?:had )?{_DID}"
    rf"|\b(?P<k3>no|without|never(?= an?y?\b)|not (?:an?|one|any)|not a single|nor)(?: (?:any|an?"
    rf"|the))? {_ADJ}{{0,3}}?"
    rf"{_R}"
    rf"|\b(?P<k4>none|not one) of (?:the|his|her|their|\S+['’]s?) {_ADJ}{{0,3}}?{_R}"
    r"|\b(?:heard|sent|received|got) (?:\w+ )?(?P<k5>nothing)\b"
    r"(?= (?:back|from|more|further|else|in (?:reply|return))\b|\W*$|[,.;])"
    r"|\b(?P<k6>nothing) (?:further |more |else )?(?:passed between|from (?-i:[A-Z]))"
    r"|\b(?:went|goes|fell|falls|stayed|remained|was|were|kept|gone|going|left)(?: \w+)?"
    r" (?P<k7>silent|quiet|unanswered|unreturned|unacknowledged)\b"
    rf"|\b(?P<k8>unanswered|unreturned|unacknowledged|ignor(?:ed|ing)) (?:[\w'’-]+ ){{0,3}}?{_R}"
    r"|\b(?P<k9>silence) (?:from|between|followed)\b|\b(?P<k10>out of (?:touch|contact))\b"
    rf"|\b{_DID} (?:to |with |from )?(?P<k11>nobody|no one|none(?= (?:but|except|other)\b))\b"
    rf"|\b(?P<k17>nobody|no one|none) (?=(?:but|except|other than) (?:[\w'’-]+ ){{1,3}}?{_DID})"
    # "left the message unanswered", "was followed by silence", "he went dark after March 7"
    r"|\bleft (?:the|his|her|their|that|this|\S+['’]s) (?:[\w'’,-]+ ){0,5}?(?P<k12>unanswered"
    r"|unreturned|unacknowledged)\b(?! (?:for|until|till)\b)"
    r"|\b(?:followed by|met with) (?:\w+ )?(?P<k13>silence)\b"
    rf"|(?:\b(?:he|she|they|then|number|account|and|calls|messages|texts|{_CONTACT})"
    r"|(?-i:\b[A-Z][\w.'’-]*)) (?:had |has )?(?:went|goes|gone|fell|falls) (?P<k14>dark)\b"
    # "called him; he made none to her", "one call on March 4 and none thereafter"
    r"|\b(?:calls?|called|phoned)\b[^\x00]{0,80}? (?:made|placed|received|returned|sent|got)"
    r" (?P<k15>none)(?= (?:to|from|back|in return|after|before|since)\b|\W*$|[.,;])"
    r"|\b(?:calls?|texts?|messages?)\b[^.\x00]{0,80}? (?P<k16>none) (?:thereafter|afterwards?"
    r"|since|(?:went|came|ran) the other way)\b",
    re.I,
)
_BUT = re.compile(rf"\s+(?:{_ADJ}{{0,2}})?(?:but|except|besides|other than)\b", re.I)
# "carries no text": what one message holds
_BLANK = re.compile(r"(?<= text)(?! (?:messages?|from|to|between|came|passed|reached|was)\b)")
_MORE_THAN = re.compile(r"\b(?:no|not) (?:more|fewer|less|later|earlier) than\b|\bnot only\b", re.I)
_SET = (
    r"(?:calls|voicemails|messages|imessages|texts|replies|pictures|images|photos"
    r"|communications|conversations|dealings|traffic|correspondence|contacts?(?= (?:between"
    r"|with)\b))"
)
_ENDED = r"stopped|stops|ceased|ended|quit|dried up|tapered off|died (?:down|out)|broke off"
# "on several occasions, the last ...": of a number that nobody has counted
_VAGUELY = (
    rf"\b{_DID}[^.;,\x00]{{0,50}}? (?:several|multiple|numerous|many|repeated|various|a number of)"
    r" (?:\w+ )?(?:times|occasions|calls|messages|texts)\b[^.;,\x00]{0,30}, (?:with )?the "
)
_A_DAY = (
    r"(?:(?:January|February|March|April|May|June|July|August|September|October|November|December)"
    r"\b|\d{1,2}/\d)"
)
_NO_ORDER = r"(?!(?:came|comes?|went|goes|we|you|there)\b)"  # "First came his text": told in turn
_FIRST = re.compile(
    r"\b(?P<k>first|earliest|oldest|initial|original|inaugural|maiden)"
    rf" {_NO_ORDER}{_ADJ}{{0,4}}?{_R}"
    rf"|\b(?P<k2>first|earliest) {_OF_THE}{_ADJ}{{0,3}}?{_R}"
    rf"|\b(?P<k3>first|initially|originally) (?:been |c[ao]me )?(?:{_DID}"
    r"|in(?:to)? (?:contact|touch))"
    r"|\b(?P<k4>first) (?:person|number|one|caller)(?: \w+){0,2} (?:to|who|that|he|she|they"
    rf"|(?-i:[A-Z])\S*) {_DID}"
    rf"|\b(?P<k5>began|started|begun|resumed|commenced) (?:to )?(?:{_DOING}|{_R})"
    r"|\b(?P<k8>first) time (?:that |ever |the )?(?:[\w'’-]+ ){1,3}?(?:(?:had|ever) ){0,2}"
    rf"(?:{_DID})"
    rf"|\bin (?:contact|touch|communication) (?P<k6>since)\b|\b{_DOING}[^.;,]{{0,40}}"
    rf" (?P<k7>since)\b"
    # "contact between them dates from March 4", "the outset of their contact"
    rf"|\b{_CONTACT}[^.;\x00]{{0,60}}? (?P<k9>(?:date[ds]?|goe?s?|went)"
    r" (?:from|to|back to|back no further than)|dating back to)\b"
    r"(?= (?:only )?(?:the|\d|(?-i:[A-Z])))"
    rf"|\b(?P<k10>outset|beginning|start|onset|inception) of (?:the|their|his|her|all|\S+['’]s)"
    rf" (?:\w+ )?{_CONTACT}"
    # "opened a line of contact", "struck up contact", "began their acquaintance"
    r"|\b(?P<k11>open(?:ed|ing)|started|establish(?:ed|ing)|initiat(?:ed|ing)) (?:up )?(?:the|an?"
    r"|their) (?:\w+ )?(?:lines?|channels?) of (?:contact|communications?|dialogue)\b"
    r"|\b(?P<k12>struck up|kicked off|beg[au]n|commenced|started|launched) (?:(?:the|their|his"
    rf"|her|all|an?|\S+['’]s) )?(?:\w+ )?{_CONTACT}"
    # "of her calls to him, the first"; "called him on several occasions, the first on March 4"
    rf"|\bof (?:the|his|her|their|\S+['’]s) {_SET}\b[^.;,]{{0,50}}, the (?P<k13>first|earliest)\b"
    rf"|{_VAGUELY}(?P<k14>first|earliest)(?= (?:on|at|being|was|came|in)\b)",
    re.I,
)
_LAST = re.compile(
    rf"\b(?P<k>last|latest|newest|most recent|final) {_NO_ORDER}{_ADJ}{{0,4}}?{_R}"
    rf"|\b(?P<k2>last|latest) {_OF_THE}{_ADJ}{{0,3}}?{_R}"
    rf"|\b(?P<k3>last) (?:been )?(?:{_DID}|in (?:contact|touch))"
    r"|\b(?P<k4>last) (?:person|number|one|caller)(?: \w+){0,2} (?:to|who|that|he|she|they"
    rf"|(?-i:[A-Z])\S*) {_DID}"
    rf"|\b(?P<k5>{_ENDED}|cut off|discontinued) (?:\w+ )?(?:{_DOING}|{_R})"
    rf"|\b(?P<k6>end) of (?:the|their|all|his|her) {_ADJ}{{0,2}}?{_R}"
    rf"|\bof (?:the|his|her|their|\S+['’]s) {_SET}\b[^.;,]{{0,50}}, the (?P<k7>last|latest)\b"
    rf"|{_VAGUELY}(?P<k8>last|latest)(?= (?:on|at|being|was|came|in)\b)"
    # "received calls from her until March 4"
    r"|^(?:(?!\b(?:from|between|since)\b)[^.;\x00])*?\b(?:received|had|got|sent|placed|made|took)"
    r" (?:\w+ )?(?:calls|messages|texts)\b(?:(?! (?:from|between) \d)[^.;,\x00]){0,50}?"
    rf" (?P<k9>until|till) (?={_A_DAY})",
    re.I | re.M,
)
# "Contact between the two began on", "his calls stopped after": the whole course of it. Its subject
# is many records; one that stands nearer ("..., one of which began") takes the verb for itself.
_MANY_BEGAN = re.compile(
    rf"\b(?:{_MANY}|texting|calling|messaging|exchange|relationship|series|string|thread"
    r"|(?:call|phone|telephone|text|message) activity)\b"
    r"(?:(?!\b(?:one|another|which|who|it|he|she|call|chat|message|text|entry|time|(?:un)?like)\b)"
    r"[^.;\x00]){0,80}?(?:\bthat )?"
    rf"\b(?:(?P<first>began|started|commenced|resumed|continued)|(?P<last>{_ENDED}))\b(?!\W*\x00)"
    # "Beginning at 9:20, the two exchanged texts until 9:41"
    r"|\b(?P<first2>beginning|starting|commencing) (?=(?:at|around|on|from)\b[^.;]{0,90}?"
    r"\bexchang\w+ (?:\w+ )?(?:messages|texts|imessages|calls)\b)"
    r"|\b(?:exchang\w+ (?:\w+ )?(?:messages|texts|imessages|calls)|called|phoned|texted|messaged"
    r"|spoke)\b[^.;,]{0,40}? (?P<last2>until|till)(?= )",
    re.I,
)
_ALL = re.compile(
    rf"\b(?P<k>only|sole|lone|solitary|every|all|each)(?: (?:one )?{_OF_THE}| (?:the|his|her"
    rf"|their|\S+['’]s) | ){_ADJ}{{0,4}}?{_R}"
    rf"|\b(?P<k2>every one|all|each|every)(?: (?:one )?of (?:them|the (?:{_ONE}|\d+)))\b(?! {_ADJ})"
    rf"|\b(?:{_MANY}|{_DID}|used)\b[^.;,\x00]{{0,60}}? (?P<k3>only|solely|exclusively|entirely"
    rf"|purely|alone)"
    r"(?= (?:by (?:text|(?:tele)?phone|call|message)|via|over|on|through|with|to|from|between"
    r"|(?-i:[A-Z])[\w'’-]*|one[- ]|once|twice|text|phone"
    r")\b(?! (?:say|ask|tell|find)\b))"
    rf"|\b(?P<k4>only|just|but)(?: ever)? (?:once\b|twice\b|one {_ADJ}{{0,2}}?{_R}|{_DID})"
    rf"|\b{_R}[^.;\x00]{{0,60}}? (?<!\bat )(?P<k5>all|only|exclusively|solely)(?= (?:incoming"
    rf"|outgoing|one[- ]way"
    r"|from|to|placed by|sent by|made by|with|between|(?:were|was|came|went)\b)\b)"
    r"|\b(?:number(?:s|ed)?|total(?:l?ed)?|amount(?:s|ed)? to|came to) (?P<k10>only)\b"
    r"|\b(?P<k6>only)(?: other)? (?:person|number|one|caller|contact|account)(?: \w+){0,2}"
    rf" (?:to|who|that|he|she|they|(?-i:[A-Z])\S*) {_DID}"
    rf"|\b(?P<k7>a total of) (?:{_ONE}|\d+) {_ADJ}{{0,3}}?{_R}"
    rf"|\b(?:{_ONE}|\d+) {_ADJ}{{0,3}}?{_R} (?P<k8>in total)\b"
    rf"|\b(?:{_DID}|{_MANY})\b[^.;,\x00]{{0,60}}? (?P<k9>throughout)\b"
    # "by telephone alone"; "holds two calls from her in total, on March 6"
    rf"|\b(?:{_DID}|{_CONTACT})[^.;,\x00]{{0,60}}? by (?:tele)?(?:phone|text|call|message)"
    r" (?P<k11>alone)\b"
    rf"|\b(?P<k14>only|sole) (?:means|mode|method|form) of {_CONTACT}"
    r"|\bdealt with \S+ (?P<k12>only|solely|exclusively|entirely|purely)(?= (?:by|over|via)\b)"
    rf"|\b(?:hold|show|contain|list|reflect)s? (?:{_ONE}|\d+) {_ADJ}{{0,2}}?{_R}"
    r"(?: (?:from|to|with|between)[^.;,\x00]{1,40}?)? (?P<k13>in (?:total|all))"
    r"(?=, (?:on|both|all)\b)",
    re.I,
)
# "The one call she made to him": of a pair just counted it may be one that the words tell apart
_THE_ONE = re.compile(
    rf"\bthe (?P<k>one(?: and only)?) {_ADJ}{{0,2}}?{_R}(?= (?:(?:that |which )?(?:(?:he|she|they"
    r"|(?-i:[A-Z][\w'’-]*)) (?:ever |had )*(?:made|placed|sent|received|got|had|exchanged))|to"
    r"|from|between)\b)"
    rf"|\bthe (?P<k2>one) time (?:that )?(?:[\w'’-]+ ){{1,3}}?{_DID}"
    rf"|\b(?:to date|so far|ever|up to now)\b[^.;\x00]{{0,40}}? {_DID}[^.;,\x00]{{0,40}}?"
    r" (?P<k3>one time)\b"
    rf"|\b{_DID}[^.;,\x00]{{0,40}}? (?P<k4>one time)(?=, (?:on|at)\b|\.?$)",
    re.I,
)
# The whole of it on the day that the words name, or in the period: "placed a single call to him"
_SINGLE = re.compile(
    r"\b(?:placed|made|received|had|got|exchanged|logged|recorded|there (?:is|was)|(?:log|phone"
    r"|records?|extraction|report|review)(?: \w+)? (?:shows?|showed|holds?|held|contains?"
    r"|contained|reflects?|reflected|lists?|listed|has|had|revealed)) (?:only |just )?(?P<k>an?"
    rf" (?:single|solitary|lone)|one (?:single|lone)) {_ADJ}{{0,3}}?{_R}"
    rf"|\b{_CONTACT}[^.;\x00]{{0,60}}? (?P<k2>{_BE} (?:limited|confined|restricted) to|consist(?:s"
    r"|ed)? (?:only |solely |entirely )?of|amount(?:s|ed)? to)(?= (?:an?|one"
    r"|the|two|three)\b)",
    re.I,
)
# "in every case", "whenever she called": of each there is, unless of those just told of
_EVERY = re.compile(
    r"\b(?P<k>in (?:every|each) (?:case|instance)|without exception)\b"
    rf"|\b(?P<k2>whenever) (?:[\w'’-]+ ){{1,4}}?{_DID}",
    re.I,
)
_ONE_WAY = re.compile(
    rf"\b(?:{_SET}|{_CONTACT})\b[^.;,\x00]{{0,40}}? (?P<k>(?:went|ran|flowed|{_BE[3:-1]})"
    r" (?:only |all )?(?:in )?(?:only )?one (?:way|direction))\b",
    re.I,
)
_SHARE = re.compile(
    rf"\b(?P<k>most|majority|bulk)(?: {_OF_THE}| ){_ADJ}{{0,3}}?{_R}"
    rf"|\b(?:{_R}|{_DID})[^.;,\x00]{{0,60}}? (?P<k2>mostly|mainly|chiefly|primarily|largely"
    r"|predominantly)\b",
    re.I,
)
_LONG = re.compile(
    rf"\b(?P<k>(?:the|his|her|their|\S+['’]s) (?:longest|lengthiest|shortest|briefest))"
    rf"(?: {_OF_THE}| ){_ADJ}{{0,3}}?(?:{_R}|between\b)",
    re.I,
)
# More than any file can hold: a habit, or all of time, of calling and writing.
_HABIT = re.compile(
    r"\b(?:ever|always|usual(?:ly)?|typical(?:ly)?|regular(?:ly)?|routine(?:ly)?|habitual(?:ly)?"
    r"|normal(?:ly)?|frequent(?:ly)?|often|rarely|seldom|constant(?:ly)?|continuous(?:ly)?"
    r"|continual(?:ly)?|consistent(?:ly)?|repeated(?:ly)?|occasional(?:ly)?|sporadic(?:ally)?"
    r"|periodic(?:ally)?|intermittent(?:ly)?|no longer|for the (?:first|last) time|daily|nightly"
    r"|hourly|weekly|monthly|each time|time and again"
    r"|(?:near-|almost |nearly )?every (?:other )?(?:hour|day|night|week|morning|afternoon|evening"
    r"|month|year|time)|(?:had|has|in) (?:a|the) habit of|tended to|steady)\b",
    re.I,
)
# "on the regular phone", "a regular text": what kind it is; "her regular calls": a habit
_OF_A_KIND = re.compile(r"(?:usual|typical|regular|routine|habitual|normal|constant)", re.I)
_OF_MANY = re.compile(
    rf" (?!(?:(?:tele)?phone|cell\w*|voice|text|sms)\b){_ADJ}{{0,2}}?"
    rf"(?:{_MANY}|{_DOING}|{_CONTACT})\b",
    re.I,
)
_CUSTOM = re.compile(  # "as was her custom, she called him"
    rf"\b(?P<k>as (?:was|is) (?:his|her|their) (?:custom|habit|practice|routine)),"
    rf" [^.;,\x00]{{2,40}}? {_DID}"
    rf"|\b{_DID}[^.;\x00]{{0,80}}?, (?P<k2>as (?:was|is) (?:his|her|their) (?:custom|habit|practice"
    r"|routine))\b",
    re.I,
)
_GOVERNS = re.compile(
    rf" (?:{_ADJ}{{0,1}}?(?:{_R}|{_DOING})|{_DID}|(?:got|received|made|placed|sent|had|spoke|in"
    r" (?:contact|touch))\b)",
    re.I,
)
_ACT_ENDS = re.compile(rf"\b(?:{_R}|{_DID}|{_DOING})[^.;,\x00]{{0,70}} $", re.I)
_CLAUSE_GOES_ON = re.compile(
    r"\s*(?:$|[.,;:\x00]|(?:at|on|in|from|between|for|with|to|about|and|but|during|over|by|after"
    r"|before|until|while|when)\b)",
    re.I,
)
# What no search shows: a comparison with all others, or how the contact came to be.
_RANK = re.compile(
    rf"\b(?:{_R}|{_DID}|{_DOING})[^.;\x00]{{0,60}}? (?P<k>(?:more|less|fewer)(?: \w+)?) than"
    r" (?:any\w*|every\w*|else|usual|ever|normal|the (?:rest|others?)|(?-i:[A-Z])[\w'-]* did)\b"
    rf"|\b(?P<k2>most \w+|busiest|heaviest) (?:{_ADJ}{{0,2}}?)(?:{_R}|contact|caller"
    rf"|correspondent)\b"
    r"|\b(?P<k3>(?:open|start|initiat|clos|end|resum|broke|cut)\w*(?: off| up)? (?:the|their|his"
    r"|her|all)"
    r" (?:\w+ )?(?:exchange|conversation|correspondence|communications?|relationship|contact"
    r"|discussion))\b"
    r"|\b(?P<k4>(?:initiated|established|made|broke off) (?:first |initial )?contact) (?=with"
    r"|between)\b"
    # "ADEYEMI, a new contact, called": new, beside all that came before
    r"|(?<=[A-Z\d]), (?P<k5>an? new (?:contact|customer|client|buyer|caller|number)),"
    # "his top contact", "her busiest day for calls", "the largest number of calls"
    r"|\b(?:the|his|her|their|\S+['’]s) (?P<k6>(?:main|top|primary|principal|chief|closest|leading"
    r"|most frequent) (?:phone |telephone |text )?(?:contact|caller|correspondent))\b(?!s? (?:for"
    r"|at|person|number|info\w*|name|card|entry|list)\b)"
    r"|\b(?P<k7>busiest (?:day|night|week|month|hour))\b(?= (?:for|of) (?:\w+ )?(?:calls?|calling"
    rf"|texts?|texting|messages|messaging|{_CONTACT}))"
    rf"|\b(?:the|his|her|their) (?P<k8>(?:largest|greatest|highest) (?:number|share|volume|amount))"
    rf" of {_ADJ}{{0,2}}?{_R}"
    rf"|\b(?P<k9>more) (?:time )?(?:{_ADJ}?{_R}|on (?:calls|the phone))[^.;\x00]{{0,40}}? than"
    r" (?:(?:with|to|from|by) )?(?:any|every)(?:one|body)?(?: else| other)\b"
    rf"|\b{_DID} (?:\S+ )?(?P<k10>more) than (?:(?:he|she|they|(?-i:[A-Z][\w'’-]*))"
    r" (?:\w+ ){1,4})?any(?:one|body)?(?: else| other)\b",
    re.I,
)
_INTRODUCED = re.compile(r"\b(?P<k>introduced (?:him|her|them)self) to (?![^.;]{0,60}? as\b)", re.I)
_AN_ACT = re.compile(rf"\b(?:{_DID}|{_R}|{_DOING})", re.I)
_COUNTED = re.compile(
    rf"\b(?:twice|thrice|both|(?:{_ONE}|\d+) {_ADJ}{{0,3}}?(?:calls|messages|texts|times))\b", re.I
)
_VAGUE_SET = re.compile(_VAGUELY, re.I)
_OF_THESE = re.compile(r" of (?:these|those|them)\b", re.I)
# not "the first" alone, which is most often the first of two just told of
_AN_END = re.compile(
    r"\b(?:the|his|her|its|their|'s) (?:last|final|only|sole|longest|lengthiest|shortest|briefest"
    r"|earliest|latest)\b(?! (?:name|week|month|night|year|half|part|line|word|time)s?\b)",
    re.I,
)
_NOT_ONE = "a search of the period finds none of them"
_LONGEST, _SHORTEST = ("longest", "lengthiest"), ("shortest", "briefest")
_NOT_TAKEN = re.compile(
    r"\bunanswered\b|\bno (?:answer|avail|success)\b"
    r"|\b(?:no one|nobody) (?:answered|picked up|took it)\b"
    r"|\bwithout (?:(?:an )?answer|being answered|connecting|success)\b"
    r"|(?:\bnot|n't|\bnever) (?:\w+ )?(?:answer(?:ed)?|pick(?:ed)? (?:it )?up|taken?|connect(?:ed)?"
    r"|go through|put through)\b",
    re.I,
)
_NTH = re.compile(  # "the first lasting", "and the last at noon": one of those just told
    r"\bthe (?P<k>first|earliest|last|latest)\b(?= (?:(?:was|were|came|went|ran|began|started"
    r"|arrived|left|lasted|lasting|coming|running|at|on|for|from|to|of (?:them|these|those|which"
    rf"|the (?:{_ONE}|\d+)))\b|(?:{_ITEM})\b)|,)",
    re.I,
)

# ---------------------------------------------------------------- whole sets

_SET_VERB = (
    rf"(?:{_BE}|came|went|ran|lasted|had|took|consist(?:s|ed)?|amount(?:s|ed)? to|occurred"
    r"|averaged|dropped|concerned|date(?:s|d)? (?:from|back|to)|span(?:s|ned)?)"
)
_WHOLE = re.compile(
    # "the calls between X and Y were incoming"; "nine calls" and "calls" alone may be some of them
    rf"\b(?:the|his|her|their|any) (?!(?:[a-z]+ )?(?:{_ONE}|\d+|few|several|many)\b)"
    rf"{_ADJ}{{0,3}}?{_SET} (?:between|to|from|with|on)\b"
    rf"(?:(?!\b(?:{_SET_VERB[3:-1]}|that|which|who)\b)[^.;,\x00]){{0,80}}?(?P<verb>\b{_SET_VERB})\b"
    rf"|\bboth(?: of)?(?: the| his| her| their| those| these)? {_ADJ}{{0,2}}?{_SET}\b"
    rf"[^.;,\x00]{{0,60}}?(?P<verb2>\b{_SET_VERB})\b",
    re.I,
)

_OF_MORE = re.compile(  # "the first of many calls", "the end of their contact", "stopped calling"
    rf"\bof (?:his|her|their|all|many|several)\b|^(?:{_ENDED}|cut off|discontinued)\b", re.I
)
_DESCRIBED = re.compile(  # "the first call from him", "all calls she made": of all there are
    r"\s*(?:(?:that|which) )?(?:to|from|between|with|by|in|of|on (?:the|his|her"
    r"|\S+['’]s) (?:\w+ )?(?:phone|log|line)|made|sent|placed|received|exchanged|he|she"
    r"|they|(?-i:[A-Z][\w'’-]*) (?:phone |log |ever |had )*(?:made|sent|placed|received|got|wrote"
    r"|had|logged|recorded|held))\b",
    re.I,
)
_ALL_WORDS = re.compile(
    r"\b(?:only|sole(?:ly)?|exclusively|every(?: one)?|all|each|entire(?:ly)?|purely|most(?:ly)?"
    r"|mainly|chiefly|primarily|largely|predominantly|majority|bulk)\b",
    re.I,
)

# ---------------------------------------------------------------- reasons

_BESIDE = (
    r"(?:earlier|prior|previous(?:ly)?|before|preced\w+|later|other|after|further|more|follow\w*"
    r"|subsequent)"
)
_REASON = re.compile(
    # "no earlier call", "no call before it", "nothing before it turned up"
    rf"\b(?:no|not (?:an?|any)|without(?: an?y?)?|never an?) (?:\w+ ){{0,3}}?{_BESIDE}"
    rf" (?:\w+ ){{0,2}}?"
    rf"{_ITEM}\b"
    rf"|\b(?:no|not (?:an?|any)"
    rf"|without(?: an?y?)?) (?:\w+ ){{0,3}}?{_ITEM}\b[^.;,]{{0,40}}? {_BESIDE}\b"
    rf"|\b(?:nothing|none|never) (?:(?!about\b)\w+ )?(?:{_BESIDE}|turned up)\b"
    r"|\b(?:no|nothing|not hold (?:a|any)) (?:\w+ )?(?:reply|answer|response)\b"
    r"|\b(?:came|comes|is) back empty\b|\b(?:finds?|found|returned) (?:nothing|no\b)"
    r"|\b(?:is|as|was) (?:the|its|their) (?:very )?(?:earliest|first|opening|oldest|last|latest"
    r"|final)"
    r" (?:\w+ ){0,6}?(?:log|files?|search|returned|list|records?)\b"
    r"|\b(?:log|list|file)(?:'s)? opening\b|\b(?:returned|found|finds) (?:only|just) this one\b",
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
            if kind == "undated":
                return self._no_time(p, m, rows)
            if why := (
                self._apart(p, t, m, rows) if kind == "gap" else self._carried(p, t, m, kind, rows)
            ):
                return self._refusal(m[0].strip(), why)
        if why := self._misplaced(p, t, rows):
            return why

        why_ = _REASON_OF_ELSE.sub(" , ", ca._blank(p.why))
        m_ = next((x for x in _REASON.finditer(why_) if not self._in_report(why_, x.start())), None)
        if m_ and not self._reason_carried(p, t, rows):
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
        x, y = t.clause(m.start(), whole=True)
        if x > a or re.search(r"\b(?:later|afterwards?|(?:next|following) (?:day|morning))\b",
                              t.all[m.start() : y], re.I):  # fmt: skip
            days = [s.first for s in self._single_days(t, m.end(), y, {})]
        for d in ca._DAY.finditer(" " * a + t.all[a:b]):  # "not next in contact until March 20"
            if re.search(r"\b(?:until|till) $", t.all[: d.start()], re.I):
                days = [on] if (on := self._day(d, t.all, t.years)) else days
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
        text = t.all
        for daily in self.check.counter.held_daily(p.words):  # "every day", and each has one
            text = re.sub(rf"(?i)\b{re.escape(daily)}\b", _spaces, text)
        if any(r.direction == "missed" for r in rows):  # the mark itself says that nobody took it
            text = without_untaken(text)

        for m in claim_gaps.GAP.finditer(text):
            if t.start <= m.start() < t.end and not self._reported(t, m.start()):
                yield m, "gap"
        text = claim_gaps.GAP.sub(_spaces, text)  # what is let through is read

        for m, kind, whole in self._spoken(t, text, rows):
            if kind == "none" and self._not_taken(t, m, rows):
                continue
            if kind == "habit" and m[0].casefold() == "each time":
                if self._all_cited(p, t, m, rows) or self._all_mentioned(p, rows):
                    continue
            if kind == "whole" and self._counted_before(p, t, whole, rows):
                continue
            if kind == "every":
                kind = "all"
                if _AN_ACT.search(t.all[: m.start()]) and (
                    self._all_cited(p, t, m, rows) or self._all_mentioned(p, rows)
                ):
                    continue
            if kind in ("first", "last") and _VAGUE_SET.match(whole[0]):
                told = self._rows(c.id for q in self.parts for c in q.records)
                if len(self._events(told)) > 1 and self._at_end(told, rows, kind):
                    if self._no_time(p, m, rows):
                        yield m, "undated"
                    continue
            if kind in ("first", "last"):
                if self._in_order(t, m, rows) or claim_other.ends_of_counted(self, p, t, m, rows):
                    continue
                if kind == "first" and self._counts_from(p, t, m, whole):
                    continue
            if kind in ("first", "last", "long", "short", "all") or m[0].casefold() in (
                "none",
                "not one",
            ):
                if self._of_counted(p, t, m, whole, "all" if kind == "none" else kind, rows):
                    if kind in ("first", "last", "long", "short") and self._no_time(p, m, rows):
                        yield m, "undated"
                    continue
            yield m, kind
        if self.search.undated:  # said of the last, "with the longest at 11:00 a.m.", or not
            for m in _AN_END.finditer(text, t.start, t.end):
                if not self._reported(t, m.start()) and self._no_time(p, m, rows):
                    yield m, "undated"

    def _no_time(self, p: Part, m: re.Match[str], rows: list[Any]) -> str:
        """Why the first or the longest of the records of a period is open: some have no time.
        "The first of these" is one of those the claim has told of, and no other."""
        if _OF_THESE.match(m.string, m.end()):
            return ""
        return self.check.end_undated(self.claim, p, m[0].strip(), rows)

    def _spoken(
        self, t: _Text, text: str, rows: list[Any]
    ) -> Iterator[tuple[re.Match[str], str, re.Match[str]]]:
        """The words of a part that certainly speak of what the files hold: the word itself, what
        it says, and the stretch with the record or the act that it governs."""

        def here(rx: re.Pattern[str]) -> Iterator[tuple[re.Match[str], re.Match[str], str]]:
            for whole in rx.finditer(text):
                name = next((k for k, v in whole.groupdict().items() if v), None)
                a = whole.start(name) if name else whole.start()
                word = whole[name] if name else whole[0]
                m = re.compile(re.escape(word)).match(text, a)
                if m and t.start <= a < t.end and not self._reported(t, a):
                    yield m, whole, name or ""

        for m, _, _ in here(_HABIT):
            before = text[t.clause(m.start(), whole=True)[0] : m.start()]
            after = text[m.end() :]
            if _OF_A_KIND.fullmatch(m[0]) and re.match(r" [a-z]", after) and before[-4:] != " as ":
                if not _OF_MANY.match(after) or re.search(rf"\b(?:{_ONE}|\d+) $", before):
                    continue
            if (
                _GOVERNS.match(after)
                or _ACT_ENDS.search(before)
                and (m[0].casefold() == "ever" or _CLAUSE_GOES_ON.match(after))
            ):
                yield m, "habit", m
        for m, whole, _ in here(_NONE):
            if not any(
                x.match(text, at)
                for x, at in ((_MORE_THAN, m.start()), (_BLANK, whole.end()),
                              (_OF_A_THING, whole.end()))
            ):  # fmt: skip
                # "nobody but QUILL": only him
                yield m, "all" if _BUT.match(text, m.end()) else "none", whole
        for m, whole, _ in here(_LONG):
            yield m, "long" if m[0].casefold().endswith(_LONGEST) else "short", whole
        for m, whole, _ in here(_RANK):
            opens = re.match(r"(?:open|start|initiat|made)", m[0], re.I)
            yield m, "first" if opens else "rank", whole
        for rx, kind in ((_FIRST, "first"), (_LAST, "last"), (_ALL, "all"), (_SHARE, "share")):
            for m, whole, _ in here(rx):
                total = m[0].casefold() == "in total"
                if total and any(
                    a <= whole.start() < b for a, b in self.check._opened if not a <= m.start() < b
                ):  # fmt: skip
                    continue  # the number it is said of stands in a part that is not shown
                yield m, "single" if total else kind, whole
        for m, whole, name in here(_MANY_BEGAN):
            yield m, name.rstrip("2"), whole
        opened = self.check._left_open  # noqa: SLF001
        for m, whole, _ in here(_WHOLE):
            if not any(a <= whole.start() < b for a, b in opened):  # what it says that of is open
                yield m, "whole", whole
        for m, whole, _ in here(_INTRODUCED):  # a call's record holds nothing that was said on it
            if rows and not any(r.group for r in rows):
                yield m, "first", whole
        for rx, kind in ((_ONE_WAY, "every"), (_EVERY, "every"), (_CUSTOM, "habit"),
                         (_THE_ONE, "all"), (_SINGLE, "single")):  # fmt: skip
            for m, whole, _ in here(rx):
                before, after = text[t.sentence(m.start())[0] : m.start()], text[m.end() :]
                if rx is _EVERY and not _AN_ACT.search(before + re.split(r"[.;]", after)[0]):
                    continue
                if rx is _THE_ONE and _COUNTED.search(text[: whole.start()]):
                    continue
                yield m, kind, whole

    @staticmethod
    def _reported(t: _Text, at: int) -> bool:
        """Whether a place stands in what somebody is said to have said."""
        return reported(t.all[t.sentence(at)[0] : at])

    @staticmethod
    def _in_report(why: str, at: int) -> bool:
        """The same for a place in a reason."""
        return reported(re.split(r"[.!?;]\s", why[:at])[-1])

    # ------------------------------------------------------------------ words that are no reach

    def _not_taken(self, t: _Text, m: re.Match[str], rows: list[Any]) -> bool:
        """A call that nobody took, which its record itself is marked with."""
        a, b = t.clause(m.start(), whole=True)
        return bool(_NOT_TAKEN.match(t.all, m.start())) and any(
            r.direction == "missed" and not self._outside(r, t.all[a:b]) for r in rows
        )

    def _in_order(self, t: _Text, m: re.Match[str], rows: list[Any]) -> bool:
        """ "First called and then texted", "first at 9:12 and again at 9:56", with both cited in
        that order, or in another part: "first text 10/05, next one 11/07"."""
        if m[0].casefold() != "first" or re.search(
            r"\b(?:the|his|her|their|'s) $", t.all[: m.start()]
        ):
            return False
        timed = sorted((r for r in rows if r.ts), key=lambda r: r.ts)
        then = "then|again|before|later|afterwards?"
        if len(timed) == 1:
            then = "next|second"  # what one part tells after another is no count of all
            told = self._rows(c.id for q in self.parts if q.finding == "shown" for c in q.records)
            timed = sorted((r for r in told if r.ts), key=lambda r: r.ts)
            if not timed or timed[0].ts != next(r.ts for r in rows if r.ts):
                return False
        _, b = t.sentence(m.start())
        then = re.search(rf"\b(?:{then}|next|second)\b", t.all[m.end() : b], re.I)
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

    def _counts_from(self, p: Part, t: _Text, m: re.Match[str], whole: re.Match[str]) -> bool:
        """ "Nine minutes after his first message": the one the claim has told of, from which it
        counts a time, or which it says was answered, and which a part before this one cites."""
        if not _FROM_THAT.search(t.all[: m.start()]) or _OF_THOSE_AFTER.match(t.all, whole.end()):
            return False
        at, kinds = self.claim.find(p.words), _kinds(whole[0])
        return any(
            len(kinds) != 1 or bool(r.group) == (kinds == {"messages"})
            for q in self.parts
            if self.claim.find(q.words) < at
            for r in self._rows(c.id for c in q.records)
        )

    def _misplaced(self, p: Part, t: _Text, rows: list[Any]) -> str:
        """Why the "first" or the "last" of records that the claim counts, and the answer cites, is
        not the one a part cites for it."""
        for m in _NTH.finditer(t.all):
            if not t.start <= m.start() < t.end or not rows or self._reported(t, m.start()):
                continue
            kind = "first" if m["k"].casefold() in ("first", "earliest") else "last"
            sets = [
                held
                for _, some in self._sets(p, t, m.start(), cited=True)
                for held in some
                if {r.id for r in rows} <= {r.id for r in held}
            ]
            if sets and not any(self._at_end(held, rows, kind) for held in sets):
                return f"{rows[0].id} is not the {m['k']} of the records that the claim counts"
        return ""

    # ------------------------------------------------------------------ records just counted

    def _sets(
        self, p: Part, t: _Text, before: int, cited: bool = False
    ) -> list[tuple[int, list[list[Any]]]]:
        """The records a claim counts before (or at) a place, each set as what the answer cites or
        finds for that very number; with `cited`, only as what it cites."""

        out: list[tuple[int, list[list[Any]]]] = []
        text = ca._countable(t.all[:before])
        counts = [(ca._number(m[1]), m[2]) for m in _COUNTS.finditer(text)
                  if not _LOOSE.search(text[: m.start()])]  # fmt: skip
        counts += [({"twice": 2, "thrice": 3}[m[0].casefold()], "times")
                   for m in re.finditer(r"\b(?:twice|thrice)\b", text, re.I)]  # fmt: skip
        if not counts:
            return []
        by_part = {q.words: self._rows(c.id for c in q.records) for q in self.parts}
        found = (
            []
            if cited
            else [
                (f, self._rows(f.ids), q)
                for q in self.parts
                for s in q.searches
                if s.search in ("messages", "calls")
                for f in [self.search.run(s.search, s.filters)]
                if f.total <= 500
            ]
        )
        for n, what in dict.fromkeys(counts):
            kinds = _kinds(what)
            fits = [
                [r for r in rows if len(kinds) != 1 or bool(r.group) == (kinds == {"messages"})]
                for rows in (*by_part.values(), sum(by_part.values(), []))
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

    def _of_counted(
        self, p: Part, t: _Text, m: re.Match[str], whole: re.Match[str], kind: str, rows: list[Any]
    ) -> bool:
        """An order among records the claim has counted or told of one by one, with those cited or
        found, and the cited one at that end: "called twice; the first call came at 9:20"."""
        a, b = t.clause(whole.start(), whole=True)
        said, rest = whole[0], t.all[whole.end() : b]
        counted = re.search(rf"\b(?:{_ONE}|\d+)\b|\bof (?:them|these|those)\b", said, re.I)
        described = _DESCRIBED.match(rest) or re.search(r"\bbetween$", said, re.I)
        theirs = r"(?:['’]s|\b(?:his|her|their)) "
        # the calls, or the messages, that the parts cite: those the claim has told of
        told = self._rows(c.id for q in self.parts for c in q.records)
        told = [r for r in told if bool(r.group) in {bool(r.group) for r in rows}]
        if kind == "all":
            if not re.match(r"(?:all|every|each|none|not one)\b", m[0], re.I) or re.search(
                theirs, said
            ):
                return False
            if m.start() > whole.start() or counted:  # "four calls, all between 8:40 and 9:00"
                return bool(self._sets(p, t, whole.end()))
            return not described and len(self._events(told)) > 1
        if _OF_MORE.search(said):  # "the first of many calls", "stopped calling"
            return False
        if described and not self._counts_them(said, rest, rows, kind):
            return False
        if re.search(theirs + "$", t.all[a : whole.start()], re.I):
            return False
        sets = [held for _, some in self._sets(p, t, whole.end()) for held in some]
        if len(self._events(told)) > 1 and re.search(r"\bthe $", t.all[: whole.start()], re.I):
            sets.append(told)
        return bool(rows) and any(self._at_end(held, rows, kind) for held in sets)

    def _counts_them(self, named: str, rest: str, rows: list[Any], kind: str) -> bool:
        """Whether "the longest of the five calls with X" has those five cited, and the one at
        that end stands on every day the words give it."""
        m = re.search(rf" of the ({_ONE}|\d+) (?:\w+ )?{_ITEM}$", named, re.I)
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
        a, b = t.clause(m.start(), whole=kind in ("none", "end", "single"))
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
                # contact that "consisted of a call": no message is there to be cited
                mine = [r for r in rows if bool(r.group) == (what == "messages")]
                if why == _NOT_ONE and len(needs) == 2 and rows and not mine:
                    why = ""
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
            after = re.match(rf"[\w'’-]*(?: [\w'’-]+)?? (?={_DID})", said[only.end() :], re.I)
            # "nobody but QUILL texted her": the others that did are looked for
            said = said[: only.start()] + (f" {said[only.end() + after.end() :]}" if after else "")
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
            return "" if there else _NOT_ONE
        other = next(r.id for r in there if r not in fits)
        return f"a search of the period also finds {other}, which it does not cite"

    def _fits(self, r: Any, said: str, cited: bool) -> bool:
        """Whether what is said of all holds for one of them: for one that is cited unless its
        sides or its way say otherwise, for another only when its side or its way is all that is
        said ("were with QUILL", "was incoming")."""

        said = re.sub(rf"^\W*(?:{_COPULA.pattern})", " ", said, flags=re.I)
        said = f"{'message' if r.group else 'call'} {_ALL_WORDS.sub(' ', said)}"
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
        if not app and kind != "single":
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
        if kind == "first" and re.match(r"(?:begin|start|commenc)\w* (?:at|around|about) \d",
                                        t.all[m.start() :], re.I):  # fmt: skip
            days = self._single_days(t, a, m.start(), f)
            spans += [s for s in days if _LEADS.match(_WEEKDAY.sub("", t.all[a : s.start]))]
        if kind in ("first", "last"):  # "his last text to her on May 4 left at 9:10"
            days = self._single_days(t, m.end(), b, f)
            spans += [s for s in days if claim_other.of_that_day(t.all, m.end(), s.start, s.end)]
        if kind in ("first", "last"):  # "his texts to her on May 4, 2026 began at 9:10"
            spans += [
                s
                for s in self._single_days(t, a, m.start(), f)
                if not re.search(r"\w", t.all[s.end : m.start()])
            ]
        if kind == "single":  # "on May 4, 2026, he placed a single call to her", or "to her on ..."
            days = self._single_days(t, a, b, f)
            spans += [
                s
                for s in days
                if _LEADS.match(_WEEKDAY.sub("", t.all[a : s.start]))
                or s.end < m.start()
                and not re.search(r"[,;:]", t.all[s.end : m.start()])
                or m[0].casefold().startswith(("a ", "one ", "in total"))
                and not re.search(r"[,;:]| at ", t.all[m.start() : max(s.start, m.start())])
            ]
        spans += [  # "For May 4, 2026, the texts number only two"
            s
            for s in self._single_days(t, a, lo if lo > a else hi, f)
            if re.fullmatch(
                r"\W*(?:for|during|throughout) (?:the )?",
                _WEEKDAY.sub("", t.all[a : s.start]),
                re.I,
            )
        ]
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
        spoken = [(m, kind) for m, kind, _ in self._spoken(t, t.all, rows) if rows]
        for kind in ("none", "long", "short", "first", "last", "all"):
            m = next((x for x, k in spoken if k == kind), None)
            if m is None:
                continue
            if kind in ("long", "short"):
                return self._not_longer(m, t, rows)
            if re.match(r"(?:stopped|ceased|cut off|broke off)", m[0], re.I):
                kind = "none"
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

        word = m[0].split()[-1].casefold()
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


_FROM_THAT = re.compile(
    r"\b(?:(?:seconds?|minutes?|hours?|days?|quarter|half|shortly|soon|moments|just)"
    r" (?:after|of|from)|(?:repl|respon|answer)\w*(?: \w+){0,2}? to|answered)"
    r" (?:that|this|the|his|her|their|\S+['’]s) $",
    re.I,
)
# "his first message of the day", "the first call between them": one of many
_OF_THOSE_AFTER = re.compile(r" (?:of|between|that|which|in|on|since|ever|from|to|with)\b", re.I)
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
_BY_PHONE = re.compile(  # "phone contact", "contact between them by phone"; not "was by phone"
    rf"\b(?:tele)?phone {_CONTACT}|\b{_CONTACT}(?: (?!{_BE})[\w'’.-]+){{0,6}}? by (?:tele)?phone\b"
    r"(?! alone)",
    re.I,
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
    if _BY_PHONE.search(said) and not _ALL_WORDS.search(said) and not _MESSAGE_WORDS.search(said):
        return {"calls"}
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
