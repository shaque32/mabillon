"""Who a claim says sent, got or made a record, and whether the records it cites say so.

That a person, an account or a number was on a side of a message or a call is shown only by a
record that stores that account on that side. A record that leaves a side blank, or does not say
which way it went, shows its words, its time and its app, never who is on the blank side: not even
in a chat of two, whose other side is easy to guess.

A claim is read for everybody it puts on a side: a name the case knows, a number, a handle, a name
nobody knows, a role ("the supplier"), a pronoun. A name whose side the wording leaves unsettled
must still be stored on one, so a wording that nobody listed fails closed. What the claim says
somebody said is the message's own, and a name in it is no side, but only where the teller is a
stored side of a cited message: never an agent, a report or "I".
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, replace
from functools import cached_property
from itertools import pairwise
from typing import Any, NamedTuple

from core.audit import claim_terms
from core.audit.record_search import RecordSearch

SENT, GOT, EITHER, BOTH, HOLDS, NO_SIDE = "sent", "got", "either", "both", "holds", ""

# ---------------------------------------------------------------- words

# What a claim says somebody did, by what it makes of whoever did it. Any other verb beside a name
# leaves its side open to either.
_VERBS = {
    "tell": r"told|address(?:ed|ing)(?= [^,;]{1,40} as\b)|tells?|telling|asked|asks?|asking"
    r"|instruct\w*(?<!ions)(?<!ion)|direct(?:ed|s|ing)"
    r"|advis(?:ed|es|ing)|warn(?:ed|s|ing)?|inform(?:ed|s|ing)?|notif(?:ied|ies|ying)|ordered"
    r"|ordering|invit(?:ed|es|ing)|urg(?:ed|es|ing)|remind(?:ed|s|ing)?|requested|requesting"
    r"|command(?:ed|ing)|begg(?:ed|ing)|assur(?:ed|ing)|promis(?:ed|ing)|thank(?:ed|ing)"
    r"|answer(?:ed|ing)|let(?= [^.,;]{1,30} know\b)",
    "write": r"wrote|writes?|writing|written|typed|typing|said|says?|saying|stat(?:ed|es|ing)"
    r"|authored|repl(?:ied|ies|ying)|respond(?:ed|s|ing)?|add(?:ed|ing)(?= that\b|:|,? ?\0)"
    r"|comment(?:ed|ing)"
    r"|remark(?:ed|ing)|post(?:ed|ing)|react(?:ed|ing)|shot(?= back)|apologi[sz](?:ed|ing)"
    r"|complain(?:ed|ing)|jok(?:ed|ing)"
    r"|explain(?:ed|ing)|offer(?:ed|ing)|mention(?:ed|ing)|announc(?:ed|ing)|suggest(?:ed|ing)"
    r"|propos(?:ed|ing)|admitt(?:ed|ing)|confirm(?:ed|ing)|insist(?:ed|ing)"
    r"|acknowledg(?:ed|ing)|quipped|wondered|agreed|demand(?:ed|ing)|threaten(?:ed|ing)"
    r"|quot(?:ed|ing)|named(?= an? (?:\w+ )?price\b)"
    r"|not(?:ed|ing)|reported|reporting|observ(?:ed|ing)|claimed|claiming|sp(?:oke"
    r"|eaks?)(?= of)",
    "send": r"sent|sends?|sending|forward(?:ed|ing)|shar(?:ed|es|ing)|text(?:ed|ing)"
    r"|messag(?:ed|ing)(?! (?:app|service|platform|program))|e-?mail(?:ed|ing)|relay(?:ed|ing)"
    r"|gave|giving(?! \w+ name\b)|transmitt(?:ed|ing)"
    r"|left(?=(?: \S+){0,3} an? (?:\S+ )?(?:message|voicemail)\b)",
    "call": r"called|calling|(?:tele)?phoned|(?:tele)?phoning|dial(?:l?ed|l?ing)|rang(?: up)?"
    r"|ringing|facetim(?:ed|ing)|contact(?:ed|ing)|reach(?:ed|ing)(?: out to)?|tried|trying"
    r"|plac(?:ed|ing)|made|making|initiat(?:ed|ing)|return(?:ed|ing)",
    "take": r"receiv(?:ed|es|ing)|got|getting|t(?:ook|aking)(?=(?: [\w-]+){1,4}? (?:calls?"
    r"|messages?)\b)|accept(?:ed|ing)|pick(?:ed|ing) up"
    r"|miss(?:ed|ing)|declin(?:ed|ing)(?= (?:[\w'.-]+ ){0,4}?(?:calls?|messages?|voicemails?|texts?"
    r"|invitations?|requests?)\b)|reject(?:ed|ing)|ignor(?:ed|ing)|heard|hearing",
    "keep": r"logs?|logged|holds?|held|contain(?:s|ed)|show(?:s|ed|n)?|lists?|listed"
    r"|stor(?:es|ed)|sav(?:es|ed)|record(?:s|ed)|display(?:s|ed)|reflects?|captur(?:es|ed)",
    "read": r"review(?:ed|s|ing)|examin(?:ed|ing)|analy[sz](?:ed|ing)|extracted|recovered|found"
    r"|located|identif(?:ied|ies)|saw|determined|obtained|seized|searched|downloaded|imaged"
    r"|believes?|testified|learned|concluded",
    "both": r"exchang(?:ed|es|ing)|discuss(?:ed|es|ing)|communicat(?:ed|es|ing)|talk(?:ed|s|ing)"
    r"|spoke|spoken|chatt(?:ed|ing)|convers(?:ed|ing)|correspond(?:ed|ing)|arranged",
    "use": r"used|uses|using",
}
_VERB = re.compile(
    r"\b(?:" + "|".join(f"(?P<{k}>{v})" for k, v in _VERBS.items()) + r")\b(?!-)", re.I
)
_ACTS = ("tell", "write", "send", "call", "take")
_COUNT = re.compile(r".*[\d.'].*|(?:\w+teen|\w+ty|eleven|twelve|several|many|few|dozen)(?:-\w+)?")
_ADVERB = re.compile(
    r"(?:then|also|later|again|next|first|once|twice|only|just|both|each|soon|even|still|together"
    r"|already|afterwards?|himself|herself|themselves|back|even|now|there|had|has|have|did|does"
    r"|do|would|could|will"
    r"|can|may|might|must|never|not|didn't|to|[a-z]+ly)"
)
_NO_NOUN = re.compile(
    r"\w+(?:ed|ing)|came|went|ran|began|kept|through|per|upon|than|like|out|up|ever|always|often|yet|instead|rather|almost|anymore"
)
_WHO = re.compile(r"[\s,;]*(?:and )?who (?:[a-z]+ ){0,2}")
_BE = re.compile(r"(?:was|were|is|are|been|being|be)")

_THINGS = frozenset(  # what may say, reach or show something and is nobody
    "message messages imessage text texts call calls chat chats note notes notice notices word"
    " words reply replies answer answers response responses post posts picture pictures image"
    " images photo photos link links conversation conversations exchange communication"
    " communications thread threads caption comment comments voicemail voicemails email emails"
    " invitation code codes one ones it this that these those which there first second third"
    " fourth fifth sixth last latter former next none nothing contacts sms mms attempt attempts"
    " all each two three four five six seven eight nine ten string series set time times day"
    " hour minute minutes seconds morning afternoon evening night moment remark question request"
    " statement greeting screenshot recording emoji update alert reminder correspondence voice"
    " p.m a.m pm am hours utc est edt cst cdt mst mdt pst pdt eastern central mountain pacific"
    " document documents photograph photographs selfie selfies map maps pdf video"
    " videos file files attachment attachments audio clip sticker gif"
    " sentence line offer order instructions instruction information part others both".split()
)
_SOURCES = frozenset(  # what speaks of the records: what it says is the claim's own
    "log logs record records report reports extraction entry entries search review file files data"
    " system app application warrant affidavit exhibit item history list table output analysis"
    " cellebrite axiom magnet graykey ufed leapp aleapp ileapp fbi dea atf hsi dhs nypd police"
    " agent agents investigator investigators detective detectives officer officers examiner"
    " examiners analyst analysts affiant affiants government prosecutor prosecutors trooper"
    " troopers deputy deputies sergeant lab laboratory team i we authorities examination".split()
)
_TITLE = (
    r"(?:(?:(?:special|supervisory|forensic|digital|task force|lead) )*(?:agent|detective|officer"
    r"|examiner|analyst|investigator|trooper|deputy|sergeant|inspector|lieutenant)|(?:sgt|det|lt)"
    r"\.?|sa|tfo)"
)
# Heads that stand for whoever a side is, right of any side a record stores.
_ACCOUNT = (
    r"(?:users?|accounts?|contacts?|callers?|callees?|senders?|recipients?|receivers?|part(?:y|ies)"
    r"|persons?|people|participants?|numbers?|handles?|usernames?|sides?|phones?|iphones?"
    r"|cellphones?|telephones?|devices?|handsets?|tablets?|ipads?|(?:short )?codes?(?= \d)"
    r"|subscribers?|individuals?|profiles?|correspondents?|addressee|reader|samsung|galaxy|pixel)"
)
_PHONE_WORD = r"(?:i?phone|cellphone|telephone|device|handset|tablet|ipad|samsung|galaxy|pixel)"
# People by what they are to somebody, which no record holds.
_ROLES = """
man men woman women boy girl guy supplier buyer seller dealer courier runner customer client friend
brother sister mother father son daughter wife husband girlfriend boyfriend cousin uncle aunt
partner boss employee associate accomplice informant co-?conspirator conspirator defendant victim
witness suspect crew gang member driver lookout leader manager mechanic lawyer doctor neighbor
roommate landlord tenant recruiter owner operator family parent colleague co-?worker contractor
foreman teacher student kid child minor adult stranger writer author trafficker smuggler distributor
middleman broker handler teen teenager juvenile office
""".split()
_ROLE = (
    rf"(?:{'|'.join(_ROLES)}|undercover(?: \w+)?|(?:subject|target|source)"
    r"(?! (?:i?phone|telephone|device|number|account|line)))(?:e?s)?"
)
_NOBODY = re.compile(r"nobody|no[ -]one|none", re.I)
_UNNAMED = (
    r"(?:un(?:known|identified|named|listed|specified|determined)|anonymous|blocked|private"
    r"|restricted|withheld|hidden)"
)
_NOT_GIVEN = re.compile(  # "the caller's number is not listed", "does not identify the sender"
    r"[^.;,]{0,25}(?:\bnot|n't)(?: \w+)? (?:list|identif|nam|show|giv|stat|record|known|say|appear"
    r"|provid|disclos|print|includ|specif)\w*",
    re.I,
)
_GIVES_NONE = re.compile(
    r"(?:\b(?:does|do|did|is|are)(?: not|n't) (?:list|identify|name|show|give|state|record|say"
    r"|provide|disclose|print|include|specify|known)(?: (?:the|a|any|who|its))*"
    r"|\b(?:no|without a|without any|without the|whose|which)) $",
    re.I,
)

_PLAIN_CAPITALS = frozenset(
    "january february march april may june july august september october november december monday"
    " tuesday wednesday thursday friday saturday sunday mon tue tues wed thu thur thurs fri sat"
    " sun jan feb mar apr jun jul aug sep sept oct nov dec am pm est edt cst cdt mst mdt pst pdt"
    " et ct mt pt utc gmt eastern central mountain pacific standard daylight time sms mms rcs"
    " imessage imessages i the a an on at in it its this that these those there then after before"
    " between from by to of and or as when while about around approximately less more just within"
    " during later earlier one two three four five six seven eight nine ten another exhibit jpeg"
    " jpg png pdf gif url gps id no roughly approximately exactly nearly shortly new year eve day"
    " christmas thanksgiving message messages text"
    " texts call calls record records english spanish russian android ios whatsapp telegram"
    " signal instagram skype viber line kik threema groupme discord snapchat facetime wickr pro"
    " twitter tiktok messenger facebook microsoft teams clubhouse session native item phone"
    " target dm dms their his her our my its your they he she we you him them who what where how"
    " why".split()
)
_CALENDAR = frozenset("april may june august summer christmas pacific mark will".split())
_MONTHS = (
    r"(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?"
    r"|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)"
)
_DATED = re.compile(
    rf"\b{_MONTHS}\.? \d{{1,4}}(?:st|nd|rd|th)?(?:,? \d{{4}})?\b|\b\d{{1,2}}(?:st|nd|rd|th)?"
    rf"(?: day)?(?: of)? {_MONTHS}\b(?:,? \d{{4}})?|\b(?:in|of|during|since|late|early|mid)[ -]"
    rf"{_MONTHS}\b|\b{_MONTHS},? \d{{4}}\b|\b\d{{1,4}}[/-]\d\d?[/-]\d{{1,4}}\b"
    r"|\b\d{1,2}:\d\d(?::\d\d)?\b",
    re.I,
)
_NUMBERED = re.compile(
    r"(?<![\d:.\w-])(?:(?:\+?1[ .-]?)?\(?\d{3}\)?[ .-]{0,2}\d{3}[ .-]?\d{4}|[+-]?\d{7,30})(?![\d:])"
)
_ENDING = re.compile(
    r"\b(?:ending|ends?|end)(?: in| with)? (?:the )?(?:digits )?((?=[\w-]*\d)\w[\w-]{1,11})\b"
)
_SHORT = re.compile(r"\b(?:number|code|user|account|id|contact|from|to) (\d{3,6})\b(?![:/,]\d| h)")
_HANDLE = re.compile(
    r"(?<![\w@.-])(?:@[\w.-]*\w|[\w.+-]+@[\w.-]*\w|(?=[\w.-]*[^\W\d_])(?=[\w.-]*[\d_])[\w.-]*\w)"
)
_ORDINARY = re.compile(  # "10-minute", "4B", "3rd", "S23", "2nite"
    r"\d+(?:st|nd|rd|th|s|x)|\d+[-.](?:[a-z]+|\d+)(?:-[a-z]+)*|\d*[a-z]{1,2}\d*[a-z]?|\d+[a-z]+"
    r"|[a-z]+-\d+(?:-\w+)*|(?:p|a)\.m",
    re.I,
)
_NAME = re.compile(r"(?<![\w@.'’-])[A-Z][\w'’-]*(?:(?: |(?<=\b[A-Z])\. ?|(?<=\b[DMS][rst])\. )"
                   r"(?:[A-Z][\w'’-]*|\d{1,2}\b(?![:/]| (?:times|calls|messages"
                   r"|texts)\b)))*")  # fmt: skip
_SAVED_AS = re.compile(  # what stands next is what a phone or an app shows for somebody
    r"\b(?:(?:sav|stor|list|display|label|enter|know|sign|identif)\w*"
    r"|shown)(?: [^,.;:\0\x02]{0,50}?)?"
    r" (?:as|under)(?: the (?:name|contact|label))?(?: just| only| simply)? $"
    r"|\b(?:party|user|contact|account|number|person|one|sender|caller) (?:named|displayed) $"
    r"|\b(?:contact|user|account|username|handle|nickname|under the name|party)(?: is| was| of)? $"
)
_SAYS_AS = re.compile(
    r"\b(?:ending|ends?|sav\w+|stor\w+|list\w+|display\w+|shown|label\w+|known|enter\w+|named)\b"
)
_ITEM = (
    r"(?:messages?|imessages?|texts?|sms|dms?|repl(?:y|ies)|answers?|responses?|questions?"
    r"|instructions?|words|e-?mails?|requests?|posts?|voicemails?|calls?|offers?|statements?"
    r"|comments?|remarks?|warnings?|links?|pictures?|photos?|images?|files?|invitations?)"
)
_LOG = (
    r"(?:logs?|call (?:logs?|history)|history|records?|report|extraction|contacts|contact list"
    r"|address book|chats?|threads?|conversations?|data)"
)
_ACTED = "|".join(_VERBS.values())
_SAVES_IT = re.compile(  # whose phone keeps a name for somebody: "saved in the TABLET as"
    r"\b(?:(?:sav|stor|list|display|label|enter|shown|known)\w*(?: \w+)??|number|contact)"
    r" (?:in|on|by) (?:the )?$"
)
_A_FILE = re.compile(
    r"\b(?:files?|images?|pictures?|photos?|photographs?|documents?|videos?|attachments?)"
    r"(?: (?:is|was))?(?: (?:named|called|titled|entitled))? $"
)
_LINKS = (
    r"was|were|is|are|been|being|be|had|has|have|did|does|would|will|and|or|but|nor|to|of|by|in|on"
    r"|at|from|with|for|via|over|into|under|as|that|which|who|whom|whose|when|while|then|after"
    r"|before|between|about|if|so|not|no|later|earlier|ago|he|she|they|it|him|her(?= to)|them"
    r"|p\.m|a\.m"
    rf"|{_ACTED}"
)
# Who is spoken of without a name, and what kind of somebody that is; the first that fits counts.
_LEAD = r"(?:(?:the|an?|his|her|their|that|this|its|one|same|two|three|any|each|some) )"
_MORE = rf"(?:(?!(?:{_LINKS})\b)[\w-]+ )"
_NO_START = (  # "to call a lawyer", "that the man"
    r"(?!(?<=\bto )[a-z]+ (?:the|an?|his|her|their)\b)"
    rf"(?!(?:that|whether|if|as|because|so) (?!man\b|woman\b|\w+ \d|{_ACCOUNT}\b))"
)
_SPOKEN_OF = tuple(
    (re.compile(rf"(?<![\w'-]){_NO_START}(?:{words})(?![\w-])"), kind)
    for words, kind in (
        (
            rf"some(?:one|body)(?: else)?|{_LEAD}{{0,2}}{_MORE}{{0,2}}?{_UNNAMED} "
            rf"{_MORE}{{0,2}}?{_ACCOUNT}"
            # "a caller the report does not identify"
            r"|(?:an?|one) (?:caller|sender|number|person|party) (?:that |whom |which )?"
            r"the [^.;,]{1,30}? (?:does|did|do) not (?:identify|name|list|show|give|record)"
            r"|(?:the|its) (?:recipient|sender|receiver|reader|caller|addressee)"
            r"(?! (?:was|is|at|of|on)\b)",
            "nobody",
        ),
        (
            r"(?:an?other|an?|one) member of the (?:chat|group)(?: chat)?"
            r"|(?:an?|another|(?:two|three|some|several) other) "
            rf"{_MORE}{{0,2}}?(?:person|users?|individual|accounts?)(?![\w' -]*? \(?[@+\d])"
            r"(?!,? (?:ending|whose|named|called|saved|known|listed|under|number|of|belonging))",
            "somebody",
        ),
        (
            r"(?:the )?(?:whole |entire )?(?:group|everyone|everybody)"
            r"(?: (?:in|of) the (?:group|chat))?(?! (?:chat|call|text|message)s?\b)",
            "crowd",
        ),
        (
            r"(?:an?|the|his|her|their) "
            r"(?:second|third|separate|burner|prepaid|(?<!each from a )different)"
            r" (?:phone|number|account|line|handset)(?!,? (?:ending|saved|listed|\(?[+\d]))"
            # "a second LINE notice" is the app's
            r"(?! (?:notices?|messages?|calls?|texts?|codes?|chats?|entry|entries)\b)",
            "role",
        ),
        (rf"{_LEAD}?{_LEAD}?{_MORE}{{0,3}}?{_ROLE}(?:[ -]\d{{1,2}})?", "role"),
        (
            rf"{_LEAD}?{_LEAD}?{_MORE}{{0,3}}?{_ACCOUNT}"
            r"(?! (?:calls?|messages?|logs?|records?|screens?|names?|company|store)\b)",
            "anyone",
        ),
        (
            r"he|she|they|him|them|whom|(?<=(?:told|sent) )her"
            r"|(?<=(?:sked|lled|xted|aged) )her|her(?= to\b)",
            "anyone",
        ),
        (
            r"(?:the )?(?:two|pair)(?= (?:[a-z]+ly |also |then |had |men |women )?"
            rf"(?:men|women|{_ACTED})\b)|(?<!of )(?:each other|one another)"
            r"|the two(?: men| women| phones)?",
            "both",
        ),
    )
)
_TITLED = re.compile(  # what stands next is what a chat or a group is called, and is nobody
    r"\b(?:group|chat|community|channel|server|thread|conversation)(?: \w+)?"
    r" (?:titled|called|named|entitled|known as|with the title)(?: the)? $"
    r"|\b(?:group|community|channel|server) $"
)
_NAMES_A_THING = re.compile(
    r"\b(?:group|community|chat|channel|server|files?|images?|app|application|service|program"
    r"|thing|something|store|shop) $"
)
_TIED_TO = re.compile(
    r"\b(?:belong\w*|tied|register\w*|according|linked|attribut\w+|assign\w+|known|prior|due"
    r"|attached|led|leads) $"
    r"|\b(?:tied|linked|attributed) by (?:an?|the) expert $"
)
_TO_ACT = re.compile(
    rf"[^.;]{{0,60}}? to (?:{_ACTED}|send|call|place|make|write|message|text|tell|direct|ask"
    r"|contact|reach)\b"
)
_SAME_ONE = re.compile(  # a sentence that goes on about the message or call of the one before
    r"\s*(?:it|(?:the|this|that) (?:message|text|imessage|call|post|e-?mail|voicemail))"
    r"(?! (?:came|followed|also|then|later|logs?|records?|history|detail)\b)\b"
)
_IN_TOUCH = re.compile(
    r"(?:,? and [^,.;]{1,40}?)?(?: (?:was|were|is|are|had|stayed|kept|remained|been))+"
    r" (?:\w+ ){0,3}(?:contact|touch|communication)\b"
)
_AFTER_TOPIC = re.compile(  # "about the shed every day": how often and by what, not of what
    r" (?:(?:every|each) \w+|only|once|twice|again|daily|over|via|by (?:text|phone|message"
    r"|e-?mail)|on (?:the )?[a-z]+day"
    r"|(?:several|many|\w+) times|in (?:an?|the|one) (?:[\w-]+ ){0,2}(?:chat|message|call|text"
    r"|group"
    r"|thread))\b"
)
_UNDER = re.compile(
    r"\b(?:in|on|at|of|for|from|to|by|with|about|and|or|as|than|like|via|over|the|a|an) (?:the )?$"
)
_BESIDE = re.compile(r"\b(?:after|before|than|following|since|preceding) $")
_ADDED = re.compile(  # "ADEYEMI, using Line, told"
    r" (?:using|the|an?|his|her|their|who|whose|at|on|in|from|over|via|by|through|with|then|also"
    r"|for|during|after|before)\b"
)
# Where, between two verbs, the second begins to tell of another message or call.
_JOIN = r"(?:and|but|while|when|after|before|whereas|which|who)"
_JOINT = re.compile(rf"(?:[,;]|:(?!\d)|\b{_JOIN}\b)(?:\s*(?:{_JOIN}|then|that)\b)*")
_TO_KEEP = re.compile(  # "asked him to hold two": what somebody is to do, not what a phone holds
    r"(?<!appear )(?<!appears )(?<!appeared )(?<!seem )(?<!seems )(?<!seemed )(?<!found )\bto $"
)
_WAS_ASKED = re.compile(  # ", asked how much it was, wrote": it was asked of whoever wrote
    r"asked(?: again)?(?: by (?P<by>[^,;.\0]{1,40}?))? (?:how|what|when|where|which|who|why"
    rf"|whether|if|for|about)\b[^.;,\0]{{0,70}}, (?:[\w'.-]+ ){{0,3}}?"
    rf"(?:{_VERBS['write']}|answered|told)\b"
)
_SINCE_ASKED = re.compile(r"(?:^|[,;.] ?|\b(?:and|but|when|once|being|after being),? )$")
_AND_THEN = re.compile(  # "to bring it and answered": what follows a "to" is no past tense
    r" and (?:then |later |also )?(?:answered|replied|responded|wrote|said|told|sent|texted)\b"
)
_STOP = re.compile(r";|:(?!\d)|(?<!\.m)(?<!\bno)\.(?=\W|$)")  # not the end of "10:00 p.m."


def _even(s: str) -> str:
    """The text in small letters and plain quote marks, every character in its place."""
    s = s.replace("’", "'").replace("‘", "'").replace("“", '"').replace("”", '"')
    return "".join(x if len(x := c.casefold()) == 1 else c for c in s)


def words_of(s: str) -> list[str]:
    return re.findall(r"[^\W_]+", s.casefold())


# ---------------------------------------------------------------- what a record stores


@dataclass(frozen=True)
class Account:
    """One account on a side: what the case calls it, and what the files print for it."""

    called: frozenset[str]
    printed: tuple[str, ...]
    own: bool = False
    tied: bool = False

    @cached_property
    def words(self) -> frozenset[str]:
        return frozenset(w for p in (*self.printed, *self.called) for w in words_of(p))

    @cached_property
    def digits(self) -> tuple[str, ...]:
        written = (*self.printed, *self.called)
        ids = (re.sub(r"@.*", "", p) for p in written if not p.endswith("@lid"))  # no number
        return tuple(re.sub(r"\D", "", p) for p in ids if not re.search(r"[^\W\d_]", p))


# What a source writes where the other side's number would be.
_NO_ACCOUNT = frozenset(
    ("unknown", "private", "restricted", "blocked", "anonymous", "unavailable", "withheld", "-1")
) | {"private number", "no caller id", "unknown caller", "unknown number", ""}


@dataclass(frozen=True)
class Sides:
    """Who a record itself stores as its sender and its receivers; None where it does not say."""

    row: Any
    sent: tuple[Account, ...] | None
    got: tuple[Account, ...] | None
    group: bool
    held: frozenset[str] = frozenset()  # what the case calls the phone whose file holds it
    alone: bool = False  # a chat the phone's user has with nobody else
    service: bool = False  # a notice the app itself wrote into the chat

    def of(self, side: str) -> tuple[Account, ...]:
        if side in (SENT, GOT):
            return (self.sent if side == SENT else self.got) or ()
        return (*(self.sent or ()), *(self.got or ()))


def sides_of(search: RecordSearch, r: Any) -> Sides:
    """The phone's own user stands on the side the direction gives. With no direction nobody does,
    unless the source itself names a sender: then its sides are those the source names."""
    first, others = r.sides
    held = frozenset(search.held_by(r.id))
    own_numbers = tuple(search.own_numbers([r.device_id]))

    def account(aid: str) -> Account | None:
        printed = search.printed(aid, r.device_id)
        if printed[0].strip().casefold() in _NO_ACCOUNT:
            return None
        own = search.is_own(aid, r.device_id)
        called = search.called(aid) | (held if own else set())
        return Account(frozenset(called), printed, own, own or bool(search.tied(aid)[0]))

    def mine(also: Account | None) -> Account:
        more = also or Account(frozenset(), ())
        return Account(more.called | held, (*more.printed, *own_numbers), True, True)

    a = account(first) if first else None
    if a and search.a_notice(first):
        members = tuple(x for o in others if (x := account(o)))
        return Sides(r, None, (*members, mine(None)), search.is_group(r), held, service=True)
    to = [x for o in others if (x := account(o))]
    group = search.is_group(r)
    if r.direction == "unknown":
        sent, got = ((a,), tuple(to) or None) if a else (None, None)
        return Sides(r, sent, got, group, held)
    far = account(peer) if (peer := search.chat_account(r)) else None  # a sent message's, blank
    if not group and (title := search.title(r)):  # what the phone calls the other of two
        far = far and replace(far, printed=(*far.printed, title))
        a = a and (a if a.own else replace(a, printed=(*a.printed, title)))
        to = [x if x.own else replace(x, printed=(*x.printed, title)) for x in to]
    if r.direction == "outgoing":
        alone = search.title(r).strip().casefold() == "saved messages"
        return Sides(r, (mine(a),), tuple(to) or ((far,) if far else None), group, held, alone)
    me = mine(next((x for x in to if x.own), None))
    # with no sender, an importer files everybody else in the chat among the receivers
    rest = [x for x in to if not x.own] if a else []
    return Sides(r, (a,) if a else None, (me, *rest), group, held)


# ---------------------------------------------------------------- whom a claim puts on a side


class Piece(NamedTuple):
    """One name, number or word that says who somebody is."""

    start: int
    end: int
    kind: str  # name, number, words, anyone, both, nobody, somebody, role, crowd, reader
    text: str


@dataclass(frozen=True)
class Someone:
    """Somebody a claim speaks of: the pieces that say who, and the side it puts them on."""

    start: int
    end: int
    pieces: tuple[Piece, ...]
    side: str = EITHER
    verb: str = ""  # the word that puts them there, and where it stands
    at: int = 0

    @cached_property
    def named(self) -> tuple[Piece, ...]:
        return tuple(p for p in self.pieces if p.kind in ("name", "number", "words"))

    def has(self, kind: str) -> bool:
        return any(p.kind == kind for p in self.pieces)


class Meant(NamedTuple):
    """An account on a record's side that a document's own name stands for."""

    value: str  # as the case holds it
    said: str  # as the document writes it
    account: Account

    @property
    def forms(self) -> list[str]:
        """Every way a reason may name it: its names, its number and the end of that."""
        ends = [d[-n:] for d in self.account.digits for n in (10, 4) if len(d) > 6]
        return [*(x for x in self.account.called if len(x) > 2 and not x.isdigit()), *ends]


class Verb(NamedTuple):
    start: int
    end: int
    kind: str  # a key of _VERBS, or "deny" for what somebody is said not to have done
    word: str
    passive: bool
    subject: Someone | str | None  # somebody, "source", "message", or None when it is left out
    elided: bool  # its subject is that of the verb before it


class Told(NamedTuple):
    """What the claim says somebody said, and who it says told whom."""

    start: int
    end: int
    teller: Someone | str | None
    hearer: Someone | str | None
    asked: bool  # "to bring it": what somebody offered or asked for, not what they stated


def _is(p: Piece, a: Account) -> bool:
    if p.kind == "name":
        return p.text in a.called
    if p.kind == "number":
        return any(
            d.endswith(p.text) or len(d) > 9 and p.text.endswith(d) for d in a.digits
        ) or any(x.endswith(p.text) and " " not in x for x in a.printed)
    said = "".join(words_of(p.text))
    whole = ("".join(words_of(x)) for x in a.printed)
    return set(words_of(p.text)) <= a.words or len(said) > 3 and any(said in x for x in whole)


_SAID_IT = re.compile(
    rf"(?!answer|request|return)(?:{_VERBS['tell']}|{_VERBS['write']}|hear(?:d|ing))"
)


def fits(who: Someone, on: Sides) -> bool:
    """Whether a record stores this one on the side the claim gives."""
    if who.has("somebody") and not who.named:  # "a Line user": the other of two, or one stored
        other = on.row.direction != "unknown" and not on.group and not on.alone
        return who.side == NO_SIDE or other or bool(on.of(who.side))
    if who.side == NO_SIDE or who.has("nobody") and not who.named:
        return not (on.alone and who.side == GOT)
    side = who.side
    if not on.row.group and _SAID_IT.fullmatch(who.verb):
        return False  # what was said in a call is in no log
    if who.verb == "answered" and side == SENT and not on.row.group:
        side = GOT  # a call is answered by the one it went to
    if side == HOLDS:
        side = EITHER
        if any(p.kind == "name" and p.text in on.held for p in who.pieces) or not who.named:
            return True
    if who.has("crowd"):
        return on.group and on.row.direction != "unknown"
    if who.has("both"):
        return bool(on.sent and on.got) and not on.group
    if who.has("reader"):  # who read the phone is on no side of what it holds
        return False
    if who.has("role"):  # nor is "the supplier" shown by a name beside it
        return False
    if on.service and who.verb == "with":  # "a notice in the chat with the number 646-555-0122"
        return any(all(_is(p, a) for p in who.named) for a in on.of(side))
    if on.service:  # the app's own notice: who acted is what it says, not who sent it
        said = " ".join(words_of(on.row.text))
        near = [a for a in on.of(EITHER) if all(_is(p, a) for p in who.named)]
        return any(
            a.own
            and re.search(r"\byou\b", said)
            or any(
                re.search(rf"\b{re.escape(' '.join(words_of(n)))}\b", said) for n in a.printed if n
            )
            for a in near
        )
    return any(all(_is(p, a) for p in who.named) for a in on.of(side))


class Reading:
    """One claim, read for everybody it puts on a side and for what it says they said."""

    def __init__(self, search: RecordSearch, claim: str, titles: Iterable[str] = ()) -> None:
        self.search, self.claim, self.even = search, claim, _even(claim)
        self._asking: set[int] = set()
        self.was_asked = False  # it says that whoever wrote was asked before
        self.text = re.sub(r'"([^"]*)"', self._quote, self.even)
        self.titled = [  # what a cited group chat is called is nobody: "the Saturday Crew group"
            m.span() for x in titles
            for m in re.finditer(rf"(?<!\w){re.escape(_even(x))}(?= (?:group|chat)\b)", self.text)
        ]  # fmt: skip
        for a, b in self.titled:
            self.text = self.text[:a] + re.sub(r"\W", "_", self.text[a:b]) + self.text[b:]
        self.people = self._merged(sorted(self._pieces()))
        self.verbs: list[Verb] = []
        for m in _VERB.finditer(self.text):
            if not self._at(m.start()):
                self._verb(m)
        self.people = [self._sided(x) for x in self.people]
        self.people = self._in_order(self.people)
        by_start = {x.start: x for x in self.people}
        self.verbs = [
            v._replace(subject=by_start.get(v.subject.start, v.subject))
            if isinstance(v.subject, Someone)
            else v
            for v in self.verbs
        ]
        self.told = [t for v in self.verbs if (t := self._told(v))]
        for x in self.people:  # "QUILL's comment that ..."
            if m := re.compile(rf"'s? (?:[\w-]+ )?{_ITEM} (?=that\b)").match(self.text, x.end):
                v = Verb(x.end, m.end() - 1, "write", "wrote", False, x, False)
                self.told.append(Told(m.end(), self._end(m.end(), v), x, None, False))

    def _at(self, i: int) -> Someone | None:
        return next((x for x in self.people if x.start <= i < x.end), None)

    # ------------------------------------------------------------------ who is spoken of

    def _quote(self, m: re.Match[str]) -> str:
        """Quotation marks hold a message's words, blanked here, unless they hold a name."""
        before, after = self.even[: m.start()], self.even[m.end() : m.end() + 40]
        words = "".join(words_of(m[1]))
        if words and len(words_of(m[1])) < 7 and not re.search(r"[?!]|\w\w[.;:] ", m[1]):
            said = self.claim[m.start(1) : m.end(1)]
            acts = re.match(rf",? (?:(?:had|then|also|later) )?(?:{_ACTED})\b", after)
            beside = re.search(r"\b(?:to|from|with|by) $", before) or (
                acts and re.search(r"^\W*$|[.;,] $", before)
            )
            # 'sent QUILL's account "on my way"': what was sent, not what the account is called
            sent = re.search(rf"\b(?:{_VERBS['send']}|wrote)\b[^.;]{{0,40}}'s? account $", before)
            short = (
                not sent
                and len(said.split()) < 4
                and not re.search(r"[,;:]\s", said)
                or said.istitle()
            )
            if (
                words in self.search.printed_names
                or short and _SAVED_AS.search(before[-90:])
                or beside and said.istitle() and len(said.split()) < 4 and said[-1:].isalnum()
            ):  # fmt: skip
                return "\x02" + m[1] + "\x02"
        # the claim's own sentence ends inside these quotation marks: '"on my way." She then'
        rest = self.claim[m.end() :]
        if re.search(r"[.?!]$", m[1]) and (not rest.strip() or re.match(r"\s+[A-Z\d]", rest)):
            return "\0" * (len(m[0]) - 1) + "."
        if m[1].endswith(",") and rest[:1] == " ":
            return "\0" * (len(m[0]) - 1) + ","
        return "\0" * len(m[0])

    def _pieces(self) -> list[Piece]:
        t, claim, out = self.text, self.claim, []
        dated = [m.span() for m in _DATED.finditer(t)]
        gone = [*self.titled]  # names of chats and of phones that keep somebody's name
        for a, b in self.titled:
            member = re.search(
                r"\b(?:an?other|an?|one) (?:member|participant) (?:of|in) the $", t[:a]
            )
            crowd = re.search(rf"\b(?:to|with|by|{_VERBS['tell']}) (the )$", t[:a])
            end = b + re.match(r" (?:group|chat)(?: chat)?", t[b:]).end()  # type: ignore[union-attr]
            if member or crowd:
                at = member.start() if member else crowd.start(1)  # type: ignore[union-attr]
                out.append(Piece(at, end, "somebody" if member else "crowd", t[at:end]))

        def add(start: int, end: int, kind: str, text: str) -> None:
            taken = any(a < end and start < b for a, b in (*(p[:2] for p in out), *gone))
            if not taken and not (
                kind != "nobody" and any(a <= start and end <= b for a, b in dated)
            ):
                out.append(Piece(start, end, kind, text))

        for m in re.finditer(r"\x02([^\x02]*)\x02", t):
            name = " ".join(words_of(m[1]))
            known = [n for n in sorted(self.search.known) if " ".join(words_of(n)) == name]
            before = t[max(0, m.start() - 90) : m.start()]
            if _TITLED.search(before) or re.search(
                r"\b(?:group|chat|community|channel|server|thread)\b[^.,;]{0,20} $", before
            ):
                continue
            shown = name.replace(" ", "") in self.search.printed_names
            if known and not shown and not _SAVED_AS.search(before):
                add(m.start(), m.end(), "name", known[0])
            else:
                add(m.start(), m.end(), "words", claim[m.start(1) : m.end(1)])
        for m in _NUMBERED.finditer(t):
            add(m.start(), m.end(), "number", re.sub(r"\D", "", m[0])[-10:])
        for rx in (_ENDING, _SHORT):
            for m in rx.finditer(t):
                letters = re.search(r"[^\W\d_]", m[1])
                add(m.start(1), m.end(1), "words" if letters else "number",
                    m[1] if letters else re.sub(r"\D", "", m[1]))  # fmt: skip
        names = [
            m
            for m in _NAME.finditer(claim)
            if "\0" not in t[m.start() : m.end()]
            and not _VERB.fullmatch(t[m.start() : m.end()])
            and not _A_FILE.search(t[: m.start()])
            and not _SAVES_IT.search(t[: m.start()])
            and not _TITLED.search(t[: m.start()])
            and not re.match(r"[-.][^\W\d]", t[m.end() : m.end() + 2])
        ]
        for m in names:  # what a phone saves or shows for an account, whoever has that name
            before = t[max(0, m.start() - 90) : m.start()]
            if _SAVED_AS.search(before) and not set(words_of(m[0])) <= _PLAIN_CAPITALS:
                if not self._known_at(m.start()) or before.endswith((" as ", " name ")):
                    add(m.start(), m.end(), "words", m[0])
        own_word = {" ".join(words_of(p.text)) for p in out if p.kind == "words"}
        for n in sorted(self.search.known, key=lambda n: (-len(n), n)):
            if len(n) < 2 and not n.isalpha() or not re.search(r"\w", n):
                continue
            rx = r"\s+".join(re.escape(w) for w in n.split())
            for m in re.finditer(rf"(?<![\w.@-])(?:the )?({rx})(?![\w-]|\.\w)", t):
                plain = len(n) < 2 or n in _PLAIN_CAPITALS | _CALENDAR
                left = t[: m.start()]
                if _SAVES_IT.search(left) or _TITLED.search(left):
                    gone.append(m.span())
                    continue
                starts = not left.strip() or left.rstrip()[-1:] in ".\0"
                if " ".join(words_of(n)) in own_word:  # the name the claim itself says is saved
                    add(m.start(), m.end(), "words", n)
                elif not plain or claim[m.start(1)].isupper() and (n in _CALENDAR or not starts):
                    add(m.start(), m.end(), "name", n)
        for m in _HANDLE.finditer(t):
            if (
                _A_FILE.search(t[: m.start()])
                or re.search(r"\.[a-z]\w{2,3}$", m[0])
                and "@" not in m[0]
            ):
                continue
            if not _ORDINARY.fullmatch(m[0]) or re.search(r"\b(?:user|handle) $", t[: m.start()]):
                add(m.start(), m.end(), "words", m[0])
        for words, kind in _SPOKEN_OF:
            for m in words.finditer(t):
                if kind != "crowd" or re.search(
                    rf"\b(?:to|with|by|{_VERBS['tell']}|{_VERBS['send']}) $", t[: m.start()]
                ):
                    add(m.start(), m.end(), kind, m[0])
        apps = {w for a in self.search.apps for w in words_of(a)} | _PLAIN_CAPITALS
        called = {w for n in self.search.known for w in words_of(n)} & _CALENDAR
        for m in names:
            whole = m[0].removesuffix("'s").removesuffix("’s")
            last = m.start() + len(whole)
            first = m.start()
            while (w := re.match(r"(\w+) +(?=[A-Z])", claim[first:last])) and (
                w[1].casefold() in _PLAIN_CAPITALS - _CALENDAR
            ):
                first += w.end()  # "As Detective Rowe noted"
            left, right = t[:first], t[last:]
            words = [w for w in words_of(claim[first:last]) if w not in apps or w in called]
            if re.search(r"\b(?:an?|the|one|another|this|that) $", left) and re.match(
                rf" (?:{_ITEM}|\w+ {_ITEM}|account|app|user)\b", right
            ):
                continue  # "a Cash App text", "a MEGA chat link"
            if re.match(r" (?:records?|logs?|data|extraction|reports?)\b", right):
                continue  # "Toll records show"
            if words and not all(
                w in _THINGS | _SOURCES or w.isdigit() or re.fullmatch(_ACCOUNT, w) for w in words
            ):
                title = re.match(rf"{_TITLE} ", t[first:last]) or re.search(rf"\b{_TITLE} $", left)
                add(first, last, "reader" if title else "words", " ".join(words))
        return out

    def _known_at(self, i: int) -> bool:
        return any(self.even.startswith(n, i) for n in self.search.known if len(n) > 1)

    def _merged(self, pieces: Sequence[Piece]) -> list[Someone]:
        """The pieces that speak of one side: "the number 646-555-0122, used by ADEYEMI",
        "the user of the TARGET PHONE", "QUILL's account", "the contact saved as Mom"."""
        out: list[Someone] = []
        for p in pieces:
            if p.text.endswith("contacts") and re.match(
                rf" (?:{_VERBS['keep']}|list|have|has)\b", self.text[p.end :]
            ):
                continue  # the list a phone keeps, not somebody in it
            last = out[-1] if out else None
            gap = self.text[last.end : p.start] if last else ""
            if last is None or not _joins(gap, last, p, self.text[p.end : p.end + 12]):
                out.append(Someone(p.start, p.end, (p,)))
                continue
            kept = last.pieces
            if re.fullmatch(r"(?:the )?(?:co-?)?defendant", last.pieces[-1].text):
                kept = kept[:-1]  # how a filing calls a person it names
            other = p.kind == "role" or re.search(r"contacts?$", p.text)
            if other and gap.startswith("'s"):  # "QUILL's brother" is not QUILL
                kept = ()
            out[-1] = Someone(last.start, p.end, (*kept, p))
        return out

    # ------------------------------------------------------------------ who did what

    def _verb(self, m: re.Match[str]) -> None:
        """Finds whose act a verb is, walking back over what stands between them."""
        t, kind = self.text, m.lastgroup or ""
        first = max((x.end() for x in _STOP.finditer(t, 0, m.start())), default=0)
        if m[0] == "called" and _NAMES_A_THING.search(t[: m.start()]):
            return
        if kind == "keep" and _TO_KEEP.search(t[: m.start()]):
            return
        prior = next((v for v in reversed(self.verbs) if v.start >= first), None)
        if (
            m[0].endswith("ing")
            and kind in ("tell", "write")
            and prior
            and (prior.kind in ("send", "take", "keep"))
        ):  # fmt: skip  "received a message from QUILL asking": what the message itself says
            subject = prior.subject if prior.kind == "send" and not prior.passive else "message"
            self.verbs.append(Verb(m.start(), m.end(), kind, m[0], False, subject, True))
            return
        back, passive, elided, joined = t[first : m.start()], False, False, False
        if _WAS_ASKED.match(t, m.start()) and _SINCE_ASKED.search(t[: m.start()]):
            self.was_asked, passive = True, True
        subject: Someone | str | None = None
        who_did = False  # "one that asked": the word before "that" is whose act it is
        for _ in range(40):
            back = back.rstrip()
            if not back:
                break
            if re.search(r"\b(?:never|not|nor)$|n't$", back):
                kind = "deny"  # who did not do it is on no side by that
            who = self._at(first + len(back) - 1)
            if who:
                before = t[first : who.start]
                under = re.search(
                    r"\b(?:from|to|with|between|by|of|in|on|at|about|for|and) $", before
                )
                both = under and under[0] == "and " and "between" not in before[-60:]
                # ", with QUILL sending one at 8:31": the act is QUILL's
                led = m[0].endswith("ing") and re.search(r"(?:^|, )with $", before)
                if not under or both or who_did or led and who.end == first + len(back):
                    subject = who
                    break
                back = before[: under.start()]
                continue
            if back.endswith(")") and "(" in back:
                back = back[: back.rindex("(")]
                continue
            if kind in _ACTS and re.search(rf"\b{_ITEM},$", back):  # "holds a message, sent at 10"
                subject = "message"
                break
            if back.endswith(",") and who_did:  # "to the SHOP ACCOUNT on Telegram, which"
                back = re.sub(r"(?: (?:on|over|via|by|through|in) (?:\w+ )?\w+)?,$", "", back)
                continue
            if back.endswith(","):
                inner = back[:-1]
                at = inner.rfind(",")
                aside = _ADDED.match(inner, at + 1)
                if at > 0 and aside and (x := self._at(first + at - 1)) and x.end == first + at:
                    back = inner[:at]  # "ADEYEMI, using Line, told"
                    continue
                if (x := self._at(first + len(inner) - 1)) and "," in t[x.start : x.end]:
                    back = inner  # "the number 646-555-0122, used by ADEYEMI, sent"
                    continue
                elided = True
                break
            if back.endswith("\0"):
                subject = "message"
                break
            word = re.search(r"[\w'.-]+$|\W$", back)
            assert word is not None  # noqa: S101  back is not empty and ends in no space
            w, pos = word[0].strip(".'"), first + word.start()
            if _BE.fullmatch(w):
                passive = passive or not m[0].endswith("ing")
            elif w in ("and", "or", "but", "to", "&"):
                elided, joined = True, w == "and"
                break
            elif done := next((v for v in self.verbs if v.start <= pos < v.end), None):
                subject = done.subject  # "a message received on the phone read"
                break
            elif not who_did and w not in ("that", "which", "who") and (under := re.search(
                r"\b(?:over|on|by|via|in|at|through|about|for|during|of|after|before|from|with"
                r"|until|within|around|using)(?: [\w'.:-]+){1,4}$", back
            )):  # fmt: skip
                if under[0].startswith("of ") and re.search(rf"\b{_ITEM}$", under[0]):
                    subject = "message"  # "any of the messages sent by QUILL"
                    break
                if not any(first + under.start() < x.end <= first + len(back) for x in self.people):
                    back = back[: under.start()]
                    continue
            elif w in ("by", "for", "of", "with", "without", "from"):  # "reacted by writing"
                elided = True
                break
            elif not _ADVERB.fullmatch(w) and w not in ("that", "which", "who", "i"):
                if w in _SOURCES:
                    subject = "source"
                elif w in _THINGS or w in _PLAIN_CAPITALS or _COUNT.fullmatch(w):
                    subject = "message"
                elif re.search(rf"\b{_ITEM} $", back[: word.start()]):  # "a text bound for QUILL"
                    back = back[: word.start()]
                    continue
                elif _NO_NOUN.fullmatch(w) and not re.search(
                    r"\b(?:the|an?|this|that|his|her|their) $", back[: word.start()]
                ):
                    back = back[: word.start()]
                    continue
                elif passive and kind in ("send", "write", "call"):
                    subject = "message"
                elif kind in _ACTS and not re.search(r"\W$", word[0]):
                    called = re.search(
                        r"\b(?:account|user|username|handle)$", back[: word.start()].rstrip()
                    )
                    p = Piece(pos, pos + len(w), "words" if called else "role", w)
                    subject = Someone(pos, pos + len(w), (p,))
                    self.people = sorted([*self.people, subject], key=lambda x: x.start)
                break
            elif w == "i":
                subject = "source"
                break
            elif w in ("that", "which", "who"):
                who_did = True
            back = back[: word.start()]
        if elided:
            told = prior and prior.kind == "tell"  # "was asked by QUILL to come and answered"
            subject = prior.subject if prior and (told or not prior.passive) else None
            if prior is None and (
                joined or m[0].endswith("ing")
            ):  # "QUILL deferred to him, addressing him as sir"
                before = (x for x in self.people if first <= x.start < m.start())
                led = re.compile(r"\b[a-z]{2,6} $")
                subject = next((x for x in before if not led.search(t[first : x.start])), None)
        self.verbs.append(Verb(m.start(), m.end(), kind, m[0], passive, subject, elided))

    def _object(self, v: Verb) -> Someone | None:
        m = re.match(rf"(?: (?:{_ADVERB.pattern}|up|out to))*? (?=\S)", self.text[v.end :])
        return self._at(v.end + m.end()) if m else None

    def _sided(self, x: Someone) -> Someone:
        """The side the words around somebody put them on."""
        t = self.text
        left, right = t[: x.start], t[x.end :]
        bare = not x.named
        if bare and (_NOT_GIVEN.match(right) or _GIVES_NONE.search(left)):
            return replace(x, side=NO_SIDE)
        side, verb, at = self._side(x, left, right)
        if side == "" and verb != "given" and any(map(x.has, ("name", "number", "both", "role"))):
            side = EITHER  # a name the case knows counts wherever it stands
        if side == "" and bare and re.match(rf" [a-z]+ed (?:[\w-]+ ){{0,4}}?{_ITEM}\b", right):
            side = EITHER  # "the user composed the message": a verb nobody listed
        return replace(x, side=side, verb=verb, at=at)

    def _in_order(self, people: Sequence[Someone]) -> list[Someone]:
        """Two whose sides no known word gives, with only a verb between them ("QUILL dropped
        ADEYEMI a line"): the first did it to the other, so a record of the other way is no fit."""
        out = list(people)
        for i, (x, y) in enumerate(pairwise(out)):
            if not (x.named and y.named) or (x.side, x.verb, y.side, y.verb) != (EITHER, "") * 2:
                continue
            gap = self.text[x.end : y.start]
            if re.fullmatch(rf" (?!(?:{_LINKS})\b)(?:[a-z]+ )+", gap) and not _UNDER.search(gap):
                out[i] = replace(x, side=SENT, at=x.start)
                out[i + 1] = replace(y, side=GOT, at=x.start)
        return out

    def _side(self, x: Someone, left: str, right: str) -> tuple[str, str, int]:
        """The side that the words around somebody put them on, by which word and where. In "A and
        B and C" each may ask for the next one's; asked for again meanwhile, it gives none."""
        if x.start in self._asking:
            return "", "", x.start
        self._asking.add(x.start)
        try:
            return self._side_by(x, left, right)
        finally:
            self._asking.discard(x.start)

    def _side_by(self, x: Someone, left: str, right: str) -> tuple[str, str, int]:
        prior = next((v for v in reversed(self.verbs) if v.end <= x.start), None)
        if _BESIDE.search(left) and not any(
            isinstance(v.subject, Someone) and v.subject.start == x.start for v in self.verbs
        ):
            return EITHER, "than", x.start
        if re.search(
            r"\b(?:gave|giving|gives|signed)\b[^.,;]{0,40} (?:as|name)(?: \w+ (?:from|of|with))? $",
            left,
        ):
            return NO_SIDE, "given", x.start  # the name somebody gave for themselves
        mine = [v for v in self.verbs if isinstance(v.subject, Someone)
                and v.subject.start == x.start]  # fmt: skip
        if re.match(
            rf"'s? (?:[\w-]+ ){{0,2}}?{_LOG}\b| {_LOG}\b| (?:was|were) on (?:an?|the) ", right
        ):
            return HOLDS, "", x.start
        if x.has("role") and re.search(r"\w(?:'s?)?[\")]?, $", left) and re.match(r",|\W*$", right):
            return EITHER, "", x.start  # "ADEYEMI, QUILL's landlord, sent"
        if x.has("role") and re.match(r"'s? (?:own )?name\b", right):
            return NO_SIDE, "given", x.start
        mail = re.match(rf"'s? (?!(?:the|these|this|that|those|an?|your)\b)(?:(?!(?:{_ACCOUNT}|"
                        rf"{_ACTED})\b)[\w,.:-]+ ){{0,6}}?({_ITEM})\b", right)  # fmt: skip
        if m := mail:
            if re.match(rf"[^.;,]{{0,20}} (?:{_VERBS['keep']})\b", right[m.end() :]):
                return HOLDS, "", x.start
            if _BESIDE.search(left):
                return EITHER, "than", x.start
            if re.match(r" (?:from|with)\b", right[m.end() :]):
                return EITHER, "", x.start  # "QUILL's first message from ADEYEMI"
            answers = re.search(
                r"\b(acknowledg|repl|respon|answer|return|react|comment)\w*(?: [^.;,]{0,30})?"
                r"(?: to| on)? $",
                left,
            )
            if answers and not (answers[1] == "answer" and m[1].startswith("call")):
                return EITHER, "than", x.start  # it stands in another record than the answer
            return SENT, m[1], x.start
        if m := re.search(r"\b(from|by|to|with|between|among|on|in|of|at|for|near|into) $", left):
            prep, did = m[1], prior.kind if prior else ""
            tail = left[prior.end : m.start()] if prior else left
            word = prior.word if prior and not re.search(r"\bcalls?\b", tail) else ""
            if prep in ("from", "by"):
                if did in ("read", "keep") and not re.search(rf"\b{_ITEM}\b", tail):
                    return HOLDS if x.has("name") else NO_SIDE, "", m.start()
                if prep == "by" and did in ("take", "use"):
                    return GOT if did == "take" else EITHER, "", m.start()
                return SENT, word, m.start()
            if prep == "to":
                side = "" if _TIED_TO.search(left[: m.start()]) else GOT
                return side, word, m.start()
            if prep in ("with", "between", "among"):
                return EITHER, prep, m.start()
            if (
                prep == "for"
                and re.search(rf"\b{_ITEM}\b", tail)
                and not re.search(r"\b(?:ask|look|search|call|wait)\w*$", left[: m.start()])
            ):
                return GOT, "", m.start()  # "a text bound for ADEYEMI"
            phone = re.search(rf"\b{_PHONE_WORD}s?\b", self.text[x.start : x.end + 12])
            return HOLDS if phone else "", "", x.start
        if prior and not prior.passive and self._object(prior) == x and not mine:
            if prior.kind in ("tell", "send", "call") or prior.word == "wrote":
                return GOT, prior.word, prior.start
        if m := re.match(r" and (?:the )?", right):  # "the TABLET and the HANDSET both show"
            y = self._at(x.end + m.end()) or self._at(x.end + 5)
            if y and re.match(rf"(?: both| each)? (?:{_VERBS['keep']})\b", self.text[y.end :]):
                return HOLDS, "", x.start
        if (
            prior
            and not prior.passive
            and not mine
            and re.search(r",? and (?:then |later |also )?$", left)
        ):
            y = self._object(prior)  # "called ADEYEMI twice and LIND once"
            if y and re.fullmatch(
                r"(?: [^;]{1,70}?)?,? and (?:then |later |also )?", left[y.end :]
            ):
                return (*self._side(y, self.text[: y.start], self.text[y.end :])[:2], x.start)
        for v in mine:
            if v.kind in _ACTS and not (v.elided and v.start > x.end + 80):
                far = self._object(v)
                aside = v.kind == "tell" and not (
                    far and far.named
                )  # "advised that", "told the court"
                if x.has("reader") and (aside or v.kind not in ("tell", "send", "call")):
                    return NO_SIDE, "", v.start
                rings = v.word in ("rang", "ringing") and re.search(
                    rf"{_PHONE_WORD}$", self.text[: x.end]
                )
                if rings and not self._object(v):
                    return GOT, "", v.start
                if v.passive:
                    side = GOT if v.kind in ("tell", "send", "call") else ""
                    return side, v.word, v.start
                return GOT if v.kind == "take" else SENT, v.word, v.start
            if v.kind in ("keep", "read") and not v.passive:
                return HOLDS if x.has("name") or not x.named else "", "", v.start
            if v.kind == "both":
                return EITHER, v.word, v.start
        for v in mine:
            if v.kind == "use" and _TO_ACT.match(self.text, v.end):
                return SENT, "used", v.start
        if m := _IN_TOUCH.match(right):  # two of whom it is said were in contact with each other
            return EITHER, "contact", x.end + m.end() - 1
        if m := re.match(r"(?:,| and| or| &)+ ", right):
            if (y := self._at(x.end + m.end())) and y.start > x.start and " and" in m[0]:
                there = self._side(y, self.text[: x.start], self.text[y.end :])
                if there[0] in (SENT, GOT):
                    return there
        if (m := re.search(r"(?:,| and| or| &) $", left)) and (y := self._at(m.start() - 1)):
            return self._side(y, self.text[: y.start], "")
        who = r"(?:caller|sender|author|writer|one (?:who|that))"
        if re.search(rf"\b{who}\b[^;\0]{{0,60}} (?:was|is) $", left) or re.match(
            rf" (?:was|is) (?:the |its )?{who}\b", right
        ):
            return SENT, "called" if "call" in left[-60:] + right[:30] else "wrote", x.start
        if re.search(r"\b(?:recipient|receiver)\b[^;\0]{0,60} (?:was|is) $", left):
            return GOT, "", x.start
        return EITHER if re.match(r" (?:was|were|is) [a-z]+ing\b", right) else "", "", x.start

    # ------------------------------------------------------------------ what they said

    def _told(self, v: Verb) -> Told | None:
        """The object of a verb of saying: "that ...", "to bring it", "about a lamp"."""
        if v.kind not in ("tell", "write", "send"):
            return None
        t = self.text
        hearer: Someone | str | None = self._object(v)
        at = hearer.end if isinstance(hearer, Someone) else v.end
        by_text = v.kind != "send" or re.match(r"text|messag|e-?mail|relay", v.word)
        near = v.kind != "send" and re.compile(
            r"(?: back)? (?P<near>of|for|how|why|what|where|when|who)\b"
        ).match(t, at)
        far = None
        for m in re.compile(
            r"\b(?:(?P<says>(?<!after )(?<!before )(?<!so )that|whether|if|regarding|concerning"
            r"|about(?! (?:\d|(?:an?|half an?|one|two|three|four|five|six|seven|eight|nine|ten"
            r"|\w+teen|\w+ty) (?:seconds?|minutes?|hours?|days?|weeks?|times?)\b)))\b"
            r"|(?P<asks>(?:not )?to (?=[a-z]+\b)(?!(?:the|an?|his|her|him|them|their"
            r"|me|us|it|its|this|that|another|some\w*|any\w*|each|both|two|which|whom)\b)))"
        ).finditer(t, at, at + 90):  # fmt: skip
            if re.search(r"[;\0]|(?<!\.m)[.:](?!\w)", t[at : m.start()]):
                break
            if m["asks"] and (v.kind == "send" or self._at(m.end())):
                continue
            if by_text or re.search(rf"\b{_ITEM} $", t[at : m.start()]):
                far = m
                break
        if v.kind == "tell" and isinstance(hearer, Someone) and not v.passive:
            bare = at  # "told QUILL LIND got the lamp"
        elif v.kind == "write" and v.word != "wrote" and self._at(v.end + 1):
            bare = v.end  # "saying she hoped for more"
        else:
            bare = -1
        if bare >= 0 and re.match(rf" (?!(?:{_LINKS}|on|during|through|again|twice|how|this)\b)\w"
                                  rf"| (?:he|she|they|it|him) \w", t[bare:]):  # fmt: skip
            return Told(bare + 1, self._end(bare + 1, v), v.subject, hearer, False)
        m = near or far
        if m is None or m.lastgroup is None:
            return None
        start = m.start(m.lastgroup)
        if not isinstance(hearer, Someone):
            said = t[v.end : start]
            hearer = next((x for x in self.people if v.end <= x.start < start), None)
            if re.search(rf"\b(?:{'|'.join(_SOURCES)})\b", said) and hearer is None:
                hearer = "source"
        teller = v.subject
        if v.passive:
            teller, hearer = None, v.subject
        return Told(start, self._end(start, v), teller, hearer, m.lastgroup in ("near", "asks"))

    def _end(self, start: int, v: Verb) -> int:
        """Where what was said ends: at the clause's own end, or where somebody acts again."""
        t = self.text
        end = self._end_of_clause(start, v)
        if re.match(r"about|regarding|concerning|of\b|for\b", t[start:]):
            hearers = (
                m.start() for m in re.compile(" to ").finditer(t, start) if self._at(m.end())
            )
            topic = _AFTER_TOPIC.search(t, start)
            return min(end, topic.start() if topic else end, next(hearers, end))
        return end

    def _end_of_clause(self, start: int, v: Verb) -> int:
        t = self.text
        for m in re.compile(
            r";|:(?!\d)|(?<!\.m)\.(?=\W|$)|,(?! (?:and |or |but |nor )?"
            rf"(?:that|to|whether|if|not|only|just|because|since|(?!(?:using"
            rf"|{_ACTED})\b)[a-z]+ing)\b)"
            r"| (?:and|but|while|then|when|as) (?=\S)" + (r"| by " if v.passive else "")
        ).finditer(t, start):  # fmt: skip
            if not re.match(r" (?:and|but|while|then|when|as) ", m[0]):
                return m.start()
            if t.startswith(("to ", "not to "), start) and _AND_THEN.match(t, m.start()):
                return m.start()
            who = self._at(m.end())
            if who and any(
                x.start < w.start < x.start + 200 and w.kind in _ACTS
                for x in (who,) for w in self.verbs
                if isinstance(w.subject, Someone) and w.subject.start == who.start
            ):  # fmt: skip
                return m.start()
        return len(t)

    # ------------------------------------------------------------------ one message or call each

    @cached_property
    def events(self) -> list[tuple[int, int]]:
        """The stretches of the claim that tell of one act of sending or calling each."""
        cuts, last = [0], None
        for v in self.verbs:
            if v.kind not in _ACTS or v.word.endswith("ing") or self._inside(v.start):
                continue
            if last is not None and (cut := self._between(last, v)):
                cuts.append(cut)
            last = v
        for m in _STOP.finditer(self.text):
            if (
                m[0] != ":"
                and re.search(r"\w", self.text[m.end() :])
                and not self._inside(m.start())
            ):
                cuts = [c for c in cuts if not m.end() <= c < self._acts_after(m.end())]
                if not _SAME_ONE.match(self.text, m.end()):
                    cuts.append(m.end())
        cuts += [
            x.start for x in self.people if x.verb == "than" and self.text[x.end :][:2] == "'s"
        ]
        cuts = sorted(set(cuts))
        return [*zip(cuts, [*cuts[1:], len(self.text)], strict=True)]

    def _between(self, last: Verb, v: Verb) -> int:
        """Where, between two acts, the second begins: at an "and" with nobody between it and
        whose act it is, or else at the last comma or joining word."""
        who = v.subject if isinstance(v.subject, Someone) and not v.elided else None
        end = who.start if who and last.end <= who.start < v.start else v.start
        joints = [*_JOINT.finditer(self.text, last.end, end)]
        if not joints:
            joints = [*_JOINT.finditer(self.text, last.end, v.start)]
        for m in reversed(joints):
            joined = re.search(r"\b(?:and|but|while|when|whereas|which|who)\b", m[0])
            if joined and not any(m.end() <= x.start < end for x in self.people if x.named):
                return m.start()
        return joints[-1].start() if joints else 0

    def _acts_after(self, at: int) -> int:
        """Where the first act told of after a place stands."""
        return next(
            (v.start for v in self.verbs if v.start >= at and v.kind in _ACTS
             and not v.word.endswith("ing") and not self._inside(v.start)), len(self.text)
        )  # fmt: skip

    @property
    def told_at(self) -> list[tuple[int, int]]:
        return [(x.start, x.end) for x in self.told]

    def _inside(self, at: int) -> bool:
        return any(x.start <= at < x.end for x in self.told)

    def said_by_a_side(
        self, on: Sequence[Sides], opened: Sequence[tuple[int, int]], asked: bool = True
    ) -> list[tuple[int, int]]:
        """What the cited messages' own sides say, by the claim. A teller whose part is open is as
        good as left out."""
        texts = [x for x in on if x.row.group]

        def holds(who: Someone | str | None, side: str) -> bool:
            if isinstance(who, str):
                return who == "message"
            if who is None or any(a <= who.start < b for a, b in opened):
                return True
            return any(fits(replace(who, side=side), x) for x in texts)

        return [
            (x.start, x.end)
            for x in self.told
            if texts and holds(x.teller, SENT) and holds(x.hearer, GOT) and (asked or not x.asked)
        ]


def _joins(gap: str, last: Someone, p: Piece, after: str) -> bool:
    """Whether a piece only says more of the one before it."""
    q = last.pieces[-1]
    if q.kind == "role" and gap == " " and q.text.endswith("defendant"):
        return p.kind in ("name", "words")
    if "role" in (p.kind, q.kind):
        if p.kind == "role":  # "ADEYEMI, the supplier, told", "QUILL's brother"
            return gap.startswith("'s ") or bool(re.fullmatch(r",? ", gap)) and "," in after[:1]
        return bool(re.fullmatch(r",? (?:named )?", gap)) and p.kind in ("name", "words")
    if {"both", "crowd", "reader"} & {p.kind, q.kind} or p.kind in ("nobody", "somebody"):
        return False
    if p.kind == "anyone" and gap == ", " and re.match(r"(?:user|handle|number)", p.text):
        return q.kind in ("anyone", "words", "name")  # "the account X, username Y"
    if p.kind == "anyone" and q.kind == "anyone" and gap == " of ":
        return True  # "the user of the phone"
    if p.kind == "anyone":
        theirs = re.fullmatch(r"'s? (?:[\w-]+ ){0,2}|,? whose (?:\w+ )?", gap)
        return bool(theirs) and not re.search(_ACTED, gap)
    if q.kind in ("anyone", "nobody", "somebody") and re.fullmatch(r" (?:of |for )?(?:the )?", gap):
        return True
    if gap == " " and (q.kind, p.kind) == ("number", "name"):
        return False  # "the number ending in 0122 QUILL had saved"
    if re.fullmatch(r",? \(?(?:at |with |using |used by |operated by )?(?:the )?", gap):
        said = "number" in (p.kind, q.kind) and p.kind != q.kind
        return said or gap == " " and p.kind == "words" and q.kind == "name"
    if q.kind == "name" and gap[:1] == " " and gap[1:2] != "(":
        return False  # "QUILL saved as": QUILL's phone says so of somebody else
    return (
        q.kind in ("anyone", "nobody", "somebody", "name", "words", "number")
        and p.kind in ("number", "words", "name")
        and len(gap) < 90
        and bool(_SAYS_AS.search(gap))
        and (
            p.kind == "number"
            or bool(re.search(r"(?:as|under|named|displayed|name|by|end\w* in)\W*$", gap))
        )
        and not re.search(rf"\b(?:{_VERBS['tell']}|{_VERBS['send']}|{_VERBS['call']})\b", gap)
    )


# ---------------------------------------------------------------- the checks

_KIND = re.compile(r"\b(?:imessage|sms|mms|rcs|forwarded)\b")
_ANY_WAY = re.compile(r"\b(?:incoming|outgoing|receiv(?:ed|es|ing)|got)\b(?<!sent or received)")
_ALONE = re.compile(
    r"\b(?:private(?:ly)?|direct messages?|dms?|one[- ]to[- ]one|one[- ]on[- ]one|two-person"
    r"|alone|solely|only to|only (?=\S+ (?:about|that|to)\b))\b"
)
# Words that set a message or a call beside another one, which is then cited too.
_RELATES = re.compile(
    r"\b(?:later|earlier|after|afterwards?|before|following|followed|previous|prior|preced\w+"
    r"|within"
    r"|since|meanwhile|until|again|then|(?:long|short|brief|lengthi)est"
    r"|between (?:those|these|the)(?= (?:two|messages|calls|texts)\b))\b"
)
_SHARE = re.compile(r"\bof (?:the|those|these|all) (?:\w+ )?")  # "of the four calls, two were"
_EACH = re.compile(r"(?: and [\w -]{1,30}?)? each\b")
_BETWEEN = re.compile(r"\b(?:between|exchanged|each other|one another)\b")
_BETWEEN_TIMES = re.compile(
    r"\bbetween (?:the |about |approximately |noon |midnight )*(?=\W*[,\d])"
)
_ARRIVED = re.compile(r"(?:receiv|got|get|read|saw|see|view|open)", re.I)  # what "sent" never says
_IN_PERSON = re.compile(
    r"\b(?:(?<!introduced )(?<!introducing )himself|(?<!introduced )(?<!introducing )herself"
    r"|themselves|personally|in person)\b"
)
_SEVERAL = re.compile(
    r"\b(?:calls|messages|texts|imessages|replies|images|pictures|photos|links|files|posts|codes"
    r"|voicemails|again|twice|times|several|many|both|each|every|all|another|repeatedly|(?:two"
    r"|three"
    r"|four|five|six|seven|eight|nine|ten)(?![- ](?:minute|second|hour|day))|series|string"
    r"|communicat\w+|exchang\w+|contacts"
    r"|between .{1,80} and .{1,60} (?:a|p)\.?m|throughout|attempts|followed|following|prior"
    r"|previous|conversation|first|last|latest|earliest|only)\b"
)
# Other people's words inside a message: a line forwarded, liked, answered or pasted.
_PASSED_ON = re.compile(
    r"^\s*(?:(?:begin )?forwarded(?: message)?(?: from\b[^\n:]*)?|fwd?)(?::|\n|$)"
    r"|^\s*(?:liked|loved|disliked|laughed at|emphasi[sz]ed|questioned|reacted \S+ to)\s+[\"“]",
    re.I,
)
_QUOTED_IN = re.compile(
    r"\"[^\"\s]+(?:\s+[^\"\s]+){3,}\"|“[^”\s]+(?:\s+[^”\s]+){3,}”|\[(?:reply|replying|re|in reply"
    r"|quote)[^\]]*\]|^\s*>.*$",
    re.I | re.M,
)
_PASTED = re.compile(r"^\s*([^\W\d_][\w .'-]{0,24}): .*$", re.M)
_ASIDE = re.compile(r"\b(?:no|not|never|nor|neither|cannot|without|whether|if|nobody|may|might"
                    r"|claims?|claimed|who|open)\b|n't\b")  # fmt: skip
AN_ID = re.compile(r"\b(?:msg|call|contact):[^\s,;)]+(?: ?Log![^\s,;)]+)?")


def passed_on(text: str, quote: str) -> bool:
    """Whether the quoted words stand only in a part of the message that repeats another's."""
    said = " ".join(words_of(quote))
    if not said:
        return False
    if m := _PASSED_ON.search(text):
        return said in " ".join(words_of(text[m.start() :]))
    left = _QUOTED_IN.sub(" \n ", text)
    if len({m[1].casefold() for m in _PASTED.finditer(left)}) > 1:
        left = _PASTED.sub(" \n ", left)
    whole = " ".join(words_of(text))
    return said != whole and said in whole and said not in " ".join(words_of(left))


_ANSWERS = re.compile(
    r"\b(?:repl[iy]\w*|respon\w+|answer\w*|acknowledg\w*|return\w*|react\w+|back|comment\w*)\b"
)


def _turned(x: Someone) -> Someone:
    return replace(x, side={SENT: GOT, GOT: SENT}.get(x.side, x.side))


_BY_DOCUMENT = re.compile(
    r"\b(?:document|affidavit|warrant|complaint|report) (?:also )?(?:says?|states?|gives?|ties"
    r"|defines"
    r"|identifies|puts|names)\b"
)


_NOWHERE = 10**9


def _stands(text: str, said: str) -> list[int]:
    """Where a name or a number stands in a text, a number however it is written."""
    if said.isdigit() and len(said) > 6:
        rx = r"\D{0,3}".join(said[-10:])
    else:
        rx = rf"(?<!\w){re.escape(said)}(?!\w)"
    return [m.start() for m in re.finditer(rx, text, re.I)]


def _apart(text: str, label: str, said: str) -> int:
    """How far a name or a number stands from a label in a text."""
    at = [(m.start(), m.end()) for m in re.finditer(re.escape(label), text, re.I)]
    return min(
        (min(abs(i - a), abs(i - b)) for i in _stands(text, said) for a, b in at), default=_NOWHERE
    )


def _held(x: Someone, o: Sides) -> bool:
    """Whether somebody is the phone whose file holds a record, or its user."""
    return all(p.kind == "name" and p.text in o.held for p in x.named)


Spans = Sequence[tuple[int, int]]


_A_TIME = re.compile(r"(?<![\d:])(\d{1,2}):(\d\d)(?::\d\d)?(?: ?([ap])\.? ?m\b)?", re.I)


def clocks_of(words: str) -> set[int]:
    """The minutes of the day that some words give as hours and minutes; "7:05" with no half of
    the day named may be either."""
    out = set()
    for m in _A_TIME.finditer(words):
        hour, minute, half = int(m[1]), int(m[2]), (m[3] or "").casefold()
        if hour > 23 or minute > 59:
            continue
        if half:
            out.add((hour % 12 + (12 if half == "p" else 0)) * 60 + minute)
        else:
            out |= {hour * 60 + minute} | ({(hour + 12) * 60 + minute} if hour < 12 else set())
    return out


class WhoCheck:
    """The checks on who, over one open case. `span` is where a part stands in its claim, and
    `opened` where the parts stand that are not called shown."""

    def __init__(self, search: RecordSearch) -> None:
        self.search = search
        self._read: tuple[str, frozenset[str], Reading] | None = None
        self.titles: frozenset[str] = frozenset()  # of the group chats that the answer cites
        self._sides: dict[str, Sides] = {}
        self.document: str | None = None  # what the claim was taken from

    def reading(self, claim: str) -> Reading:
        if self._read is None or self._read[:2] != (claim, self.titles):
            self._read = claim, self.titles, Reading(self.search, claim, self.titles)
        return self._read[2]

    def on(self, rows: Iterable[Any]) -> list[Sides]:
        out = []
        for r in rows:
            if r.id not in self._sides:
                self._sides[r.id] = sides_of(self.search, r)
            out.append(self._sides[r.id])
        return out

    def content(self, claim: str, rows: Iterable[Any], opened: Spans, asked: bool) -> Spans:
        return self.reading(claim).said_by_a_side(self.on(rows), opened, asked)

    def _people(
        self, claim: str, span: tuple[int, int], on: Sequence[Sides], opened: Spans
    ) -> list[Someone]:
        """Everybody a part itself puts on a side: by a name in it, or by a verb in it whose
        subject another part gives as shown."""
        read = self.reading(claim)
        cut = read.said_by_a_side(on, opened)
        out = []
        for x in read.people:
            if any(a <= x.start < b for a, b in cut):
                continue
            here = tuple(p for p in x.pieces if span[0] <= p.start < span[1])
            whole = len(here) == len(x.pieces)
            if here and (whole or any(p.kind in ("name", "number", "words") for p in here)):
                x = replace(x, pieces=here)
                # the word that gives the side, or the act itself, stands in a part not shown
                event = next(e for e in read.events if x.start < e[1])
                acts = [
                    v.start
                    for v in read.verbs
                    if v.kind in _ACTS and event[0] <= v.start < event[1]
                ]
                if any(
                    a <= at < b and (a, b) != span
                    for at in (x.at, *acts)
                    for a, b in opened
                ):  # fmt: skip
                    x = replace(x, side=EITHER if x.side else NO_SIDE)
                elif x.side and x.at >= span[1] and _WHO.fullmatch(read.text, x.end, x.at):
                    # "X texted Y, | who answered": the side Y answers from is the next part's
                    x = replace(x, side=EITHER)
                out.append(x)
        for v in read.verbs:
            who = v.subject
            if (
                isinstance(who, Someone)
                and (v.elided or who.end <= span[0] and _WHO.fullmatch(read.text, who.end, v.start))
                and v.kind in _ACTS
                and not v.passive
                and span[0] <= v.start < span[1]
                and not any(a <= v.start < b for a, b in (*cut, *read.told_at))
                and not any(a <= who.start < b for a, b in opened if (a, b) != span)
            ):
                side = GOT if v.kind == "take" else SENT
                out.append(replace(who, side=side, verb=v.word, at=v.start))
        return out

    def _misfit(
        self, claim: str, people: Sequence[Someone], on: Sequence[Sides], text: str
    ) -> tuple[Someone, Sides] | None:
        """Somebody a part puts on a side who is not there: on any record when it tells of one
        message or call, and with several each record must have its own."""
        if not on:
            return None
        for x in people:
            if not any(fits(x, o) for o in on) and not self._topic(claim, x, on):
                return x, on[0]
        if len(on) == 1:
            return None
        read = self.reading(claim)
        told: dict[int, dict[str, dict[int, list[Someone]]]] = {}
        for x in people:
            if x.verb == "than":
                continue
            at = x.at or x.start
            event = next(i for i, e in enumerate(read.events) if at < e[1])
            sides = told.setdefault(event, {}).setdefault(x.side, {})
            apart = x.start if _EACH.match(read.text, x.end) else x.at
            sides.setdefault(apart, []).append(x)
        named = [x for x in people if x.named and x.side in (SENT, GOT, EITHER)]
        if any(x.verb == "than" for x in named) and all(
            any(_held(x, o) for o in on) or all(fits(x, o) for o in on) for x in named
        ):
            return None  # each is the user of a phone that holds one of the records

        beside = _RELATES.search(text) or _SHARE.search(text)

        def own_event(o: Sides) -> bool:
            # two that one clause gives the same side, each by words of its own, wrote apart
            return any(
                all(any(all(fits(x, o) for x in xs) for xs in ways.values()) for ways in e.values())
                for e in told.values()
            )

        if beside and (not told or any(map(own_event, on))):
            return None
        for o in on:
            if _ANSWERS.search(text) and any(self._answered_by(o, p) and own_event(p) for p in on):
                continue  # "the account ending in 7c1e answered", beside what it answered
            others = [x for x in named if not _held(x, o)]
            if others and not any(fits(replace(x, side=EITHER), o) for x in others):
                return others[0], o
            if not told or own_event(o):
                continue
            if any(self.search.same_event(o.row, p.row) and own_event(p) for p in on):
                continue
            # the message or call that was answered, cited beside the answer
            answers = read.was_asked or _ANSWERS.search(read.text)
            if answers and all(fits(replace(x, side=EITHER), o) for x in named):
                continue
            return next(x for x in people if not fits(x, o)), o
        return None

    def _topic(self, claim: str, x: Someone, on: Sequence[Sides]) -> bool:
        """Whether some people are only what a message is about, in its own word: "a promotion
        aimed at adults" whose text reads "for adults over 40"."""
        said = claim[x.start : x.end].casefold()
        return (
            x.side == EITHER
            and not x.verb
            and all(p.kind == "role" for p in x.pieces)
            and bool(re.fullmatch(r"[a-z]+(?:s|men|people)", said))
            and bool(re.search(r"\b(?:aimed at|meant for|intended for|directed at) $",
                               claim[: x.start]))
            and any(re.search(rf"\b{said}\b", o.row.text, re.I) for o in on)
        )  # fmt: skip

    def _answered_by(self, a: Sides, b: Sides) -> bool:
        """Whether one message stands in the chat of another, before it and the other way."""
        x, y = a.row, b.row
        return bool(
            x.group
            and x.group == y.group
            and {x.direction, y.direction} == {"incoming", "outgoing"}
            and x.ts
            and y.ts
            and x.ts <= y.ts
        )

    def _known_as(
        self,
        claim: str,
        span: tuple[int, int],
        on: Sequence[Sides],
        opened: Spans,
        why: str,
        confirm: tuple[str, str] | None,
        labels: bool = False,
    ) -> list[Someone]:
        """Everybody a part puts on a side, a name of the document's as the number it stands for,
        without the one an examiner is asked about."""
        read, known = self.reading(claim), self.search.known
        people = [
            self._named_by(x, claim, why, on, True) if labels and x.has("name")
            else x if any(p.kind == "name" or p.text.casefold() in known for p in x.pieces)
            else self._named_by(x, claim, why, on, shown=not labels)
            for x in self._people(claim, span, on, opened)
        ]  # fmt: skip
        if any(o.row.direction == "missed" for o in on):  # "nobody answered" is the mark it has
            people = [x for x in people if not _NOBODY.fullmatch(read.text[x.start : x.end])]
        if confirm:
            people = [x for x in people if not self._asked_about(x, on, *confirm)]
        return people

    def placed(
        self, claim: str, span: tuple[int, int], rows: Sequence[Any], opened: Spans, p: Any
    ) -> list[Someone]:
        """Everybody a part of an answer puts on a side of the records it rests on."""
        c = p.confirm
        asked = (c.account, c.person) if c and c.account and c.person else None
        return self._known_as(claim, span, self.on(rows), opened, p.why, asked)

    def unstored(
        self,
        claim: str,
        span: tuple[int, int],
        rows: Sequence[Any],
        opened: Spans = (),
        confirm: tuple[str, str] | None = None,
        why: str = "",
        ids: Sequence[str] = (),
        labels: bool = False,
    ) -> str:
        """Why a part does not show who, or "". `confirm` is the account and the person an
        examiner is asked about, `ids` what the part cites, contacts too. With `labels`, a person
        the case knows may also stand for the number that the document gives them."""
        read, on = self.reading(claim), self.on(rows)
        for x in self._people(claim, span, on, opened) if ids and not on else ():
            mine = x.side == HOLDS and [p.text for p in x.named if p.kind == "name"]
            if mine and not any(set(mine) <= self.search.held_by(i) for i in ids):
                return f"{ids[0]} stands in another phone's file than {mine[0].upper()}'s"
        people = self._known_as(claim, span, on, opened, why, confirm, labels)
        text = read.text[slice(*span)]
        if confirm:  # it may cite, beside the record it is about, those that point to the person
            lost = [x for x in people if on and not any(fits(x, o) for o in on)]
            return self._why(claim, lost[0], on[0]) if lost else ""
        if bad := self._misfit(claim, people, on, text):
            return self._why(claim, *bad)
        for x in read.people if on else ():  # "giving the name Sam": the message's own words
            if x.verb == "given" and _GAVE_A_NAME.search(read.text[: x.start]):
                name, held = claim[x.start : x.end], [words_of(o.row.text) for o in on]
                if x.start < span[1] and span[0] < x.end and not any(
                    set(words_of(name)) <= set(h) for h in held
                ):  # fmt: skip
                    return f"no message it cites gives the name {name!r}: open, a part of its own"
        if on and (m := _IN_PERSON.search(text)):
            return f"no record shows who held a phone, so {m[0]!r} is open, a part of its own"
        for o in on:
            if self.search.chat_account(o.row) and (
                x := next((x for x in people if x.side == GOT and _ARRIVED.match(x.verb)), None)
            ):
                return (
                    f"{o.row.id} names no recipient: its chat is stored under the account it was"
                    f" sent to, which shows 'sent to' and never {x.verb!r}: open, a part of its own"
                )
            if o.row.direction == "unknown" and not o.sent and (m := _ANY_WAY.search(text)):
                return f"{o.row.id} does not say which way it went, so {m[0]!r} is not shown by it"
            undated = _BETWEEN_TIMES.sub(
                " ", _DATED.sub(" , ", text)
            )  # "between March 1 and March 5" is no pair of people
            two = _BETWEEN.search(undated) if len(o.of(EITHER)) > 2 else None
            if o.group and (m := _ALONE.search(text) or two):
                return f"{o.row.id} stands in a group chat, so {m[0]!r} is not shown by it"
        return self._not_the_author(read, people, on)

    def _asked_about(self, x: Someone, on: Sequence[Sides], account: str, person: str) -> bool:
        """Whether somebody is the very person to confirm, on an account nobody is tied to."""
        said = set(words_of(claim_person := person))
        if not claim_person or not x.named or not set(words_of(x.named[0].text)) & said:
            return x.has("role") or x.has("words")
        app = next((x for x in self.search.apps if account.startswith(x + " ")), "")
        ident = account[len(app) + 1 :] if app else account.split(" ", 1)[-1]
        asked = Piece(0, 0, "words", ident)
        digits = re.sub(r"\D", "", account)[-10:]
        number = Piece(0, 0, "number", digits) if len(digits) > 2 else asked
        return any(
            not a.tied and (_is(asked, a) or _is(number, a)) for o in on for a in o.of(EITHER)
        )

    def _why(self, claim: str, who: Someone, o: Sides) -> str:
        said = " ".join(claim[p.start : p.end] for p in who.pieces).strip('"“” ')
        r = o.row
        if told := self._in_document(claim, who, o):
            return told
        keep = (
            f"make {said!r} a part of its own, open; the words, the time and the app can stay"
            " shown without it"
        )
        if who.has("role"):
            return f"no record says that a side of {r.id} was {said!r}: {keep}"
        if all(p.kind == "number" for p in who.pieces):
            said = "the number " + said.removeprefix("the number ")
        side = {SENT: "the sender", GOT: "the receiver"}.get(who.side, "either side")
        if not o.of(who.side):
            what = "does not say which way it went" if r.direction == "unknown" else (
                f"names nobody as {side}" if o.group else "names nobody on the other side"
            )  # fmt: skip
            return (
                f"{r.id} {what}, so {said!r} is not shown by it, whoever else is in the chat:"
                f" {keep}"
            )
        turned = who.side in (SENT, GOT) and fits(_turned(who), o)
        there = "went the other way" if turned else {
            SENT: "is from somebody else", GOT: "went to somebody else"
        }.get(who.side, "is with somebody else")  # fmt: skip
        return (
            f"{r.id} {there} and does not name {said!r} as {side}: if it is the record the claim"
            " means and an expert tied that side to somebody else, this differs; otherwise it is"
            " open, a part of its own"
        )

    def _not_the_author(self, read: Reading, people: Sequence[Someone], on: Sequence[Sides]) -> str:
        """Who wrote words that a message only passes on is not the one who sent it."""
        wrote = re.compile(rf"(?:{_VERBS['tell']}|{_VERBS['write']}|words)")
        for x in people:
            if x.side != SENT or not wrote.fullmatch(x.verb or "") or "react" in x.verb:
                continue
            event = next(e for e in read.events if x.start < e[1])
            quotes = [
                m[1]
                for m in re.finditer(r"[\"“]([^\"“”]+)[\"”]", read.claim)
                if event[0] <= m.start() < event[1]
            ]
            for o in [o for o in on if fits(x, o)] or on:  # not what it answers, cited beside it
                text = o.row.text
                if (
                    self.search.forwarded(o.row.id)
                    or any(passed_on(text, q) for q in quotes)
                    or (not quotes and _PASSED_ON.search(text))
                ):
                    return (
                        f"{o.row.id} passes on somebody's words, so who wrote them is open; that"
                        " this side sent the message can stay shown, in a part of its own"
                    )
        return ""

    def silent(
        self,
        claim: str,
        span: tuple[int, int],
        rows: Sequence[Any],
        opened: Spans,
        else_differs: Callable[[], bool],
        why: str = "",
    ) -> str:
        """Why records do not differ from who a part says it was: they differ only where they
        store somebody else on that side, whom an expert tied or whose number the claim gives."""
        on = self.on(rows)
        lacking = None
        for x in self._people(claim, span, on, opened):
            x = self._named_by(x, claim, why, on, x.has("name"))
            apart = () if any(fits(x, o) for o in on) else on
            if any(not o.of(x.side) for o in apart):
                lacking = lacking or (x, next(o for o in apart if not o.of(x.side)))
                continue
            for o in apart:
                if fits(_turned(x), o) and o.sent and o.got and x.side in (SENT, GOT):
                    return ""  # it went the other way
                there = o.of(x.side)
                partly = o.group and not o.row.sides[1] and x.side != SENT
                if (
                    there
                    and o.row.direction != "unknown"
                    and not partly
                    and not (x.has("role") and not x.named)
                    and (all(a.tied for a in there) or x.has("number"))
                ):
                    return ""
                lacking = lacking or (x, o)
        text = self.reading(claim).text[slice(*span)]
        way = next((o for o in on if o.row.direction == "unknown" and _ANY_WAY.search(text)), None)
        unsaid = _KIND.search(text) if on and lacking is None and way is None else None
        if unsaid and all(self._unsaid(unsaid[0], o) for o in on):
            return (
                f"{on[0].row.id} does not say whether it was {unsaid[0]!r}, so it cannot differ"
                " from that: open"
            )
        if (lacking is None and way is None) or else_differs():
            return ""
        o = lacking[1] if lacking else way
        assert o is not None  # noqa: S101
        return (
            f"{o.row.id} does not say who that side was, or nobody is tied to it, so it cannot"
            " differ from who the claim says it was: open, and what does differ is a part of its"
            " own"
        )

    @cached_property
    def _devices(self) -> set[str]:
        rows = self.search.conn.execute("SELECT id FROM devices")
        return {re.sub(r"^.*:|[ _]", "", str(x).casefold()) for (x,) in rows}

    def _label(self, x: Someone, claim: str) -> str:
        """The word of its document by which a claim names somebody, or ""."""
        if not x.pieces:
            return ""
        p = x.pieces[-1]
        label = re.sub(r"^(?:the|an?) ", "", claim[p.start : p.end], flags=re.I)
        return label if label[:1].isupper() or label.upper() in (self.document or "") else ""

    def _by_name(self, label: str, text: str | None, o: Sides, known: bool = False) -> list[Meant]:
        """The numbers and names of a record's sides that a text gives a label, every one of them
        with no text. With `known`, only numbers."""
        held = [
            (n, a) for a in o.of(EITHER) for n in sorted({*a.digits, *a.called})
            if len(n) > 3 and n.casefold() != label.casefold() and (n.isdigit() or not known)
        ]  # fmt: skip
        if text is None:
            return [Meant(n, n, a) for n, a in held]
        said = claim_terms.given(text, label, self.search.known | {n for n, _ in held})
        return [Meant(n, v, a) for v in said for n, a in held if claim_terms.same(n, v)]

    def _named_by(
        self, x: Someone, claim: str, why: str, on: Sequence[Sides], known: bool = False,
        shown: bool = False,
    ) -> Someone:  # fmt: skip
        """Somebody the case does not know by the claim's name for them ("CS-1"), as the account
        the claim's own document gives that name to: the reason names the two together, and the
        document, when it is at hand, sets the one to the other. A number it gives to somebody it
        names is what the government says of them, and does not show that it was they."""
        label = self._label(x, claim)
        if not label or label.casefold() not in why.casefold() or any(fits(x, o) for o in on):
            return x
        told = [
            s for s in re.split(r"[.;](?=\s|$)", why)
            if label.casefold() in s.casefold() and (not known or _BY_DOCUMENT.search(s.casefold()))
        ]  # fmt: skip
        near: list[tuple[int, str]] = []
        for o in on if told else ():
            for m in self._by_name(label, self.document, o, known):
                if self.document is None:  # only the reason is at hand: what stands nearest in it
                    near += [(_apart(s, label, m.value), m.value) for s in told]
                elif not (shown and self._only_said(label, m.value)) and any(
                    _stands(s, n) for s in told for n in m.forms
                ):
                    near.append((0, m.value))
        for far, n in sorted(near)[:1]:
            if far < _NOWHERE:
                p = x.pieces[-1]
                kind = "number" if n.isdigit() else "name"
                return replace(x, pieces=(Piece(p.start, p.end, kind, n),))
        return x

    def _only_said(self, label: str, value: str) -> bool:
        """Whether a number is one that the document says a person it names has used."""
        return value.isdigit() and claim_terms.names_a_person(self.document or "", label)

    def _in_document(self, claim: str, who: Someone, o: Sides) -> str:
        """What a reason or a part must say of the names that only the document explains."""
        label = self._label(who, claim)
        if not self.document or not label or label.casefold() in self.search.known:
            return ""  # what the case itself calls somebody needs no word of the document's
        given = claim_terms.given(self.document, label, self.search.known)
        if given and not self._by_name(label, self.document, o):
            does = "used" if re.search(r"\d{4}", given[0]) else "is"
            return (
                f"the document says {label} {does} {given[0]}, and no side of {o.row.id} is"
                " that: if it is the record the claim means, this differs; else it is open, a part"
                " of its own"
            )
        say = []
        for x in self.reading(claim).people:
            name = self._label(x, claim)
            if name.casefold() in self.search.known:
                continue
            found = self._by_name(name, self.document, o) if name else []
            if not found or fits(x, o):
                continue
            value, said, _ = found[0]
            if self._only_said(name, value):
                if name == label:
                    return (
                        f"that {label} used {said} is only what the document says, and no"
                        " expert tied it to them: the words that name them are 'confirm', a part"
                        " of their own, with what the document says as 'because'"
                    )
                continue
            say.append(f"{name} {'used' if value.isdigit() else 'is'} {said}")
        say = list(dict.fromkeys(say))
        return f"say in the reason that the document says {' and '.join(say)}" if say else ""

    def _unsaid(self, word: str, o: Sides) -> bool:
        if word == "forwarded":
            return not self.search.forwarded(o.row.id)
        return "MMS not said" in self.search.line(o.row.id)

    def reason(self, why: str, rows: Sequence[Any], claim: str = "") -> str:
        """Why the reason given for a part puts somebody on a side that its records do not."""
        on = self.on(rows)
        own = [p for x in self.reading(claim).people for p in x.pieces if p.kind == "words"]
        if not on:
            return ""
        cited = {o.row.id for o in on}
        read = self.reading(why)
        cuts = [
            0,
            *(m.end() for m in re.finditer(r"(?<!\b[ap]\.m)[.;](?=\s|$)", read.text)),
            len(why),
        ]
        for a, b in zip(cuts, cuts[1:], strict=False):
            said = why[a:b]
            if _ASIDE.search(_even(said)) or any(i not in cited for i in AN_ID.findall(said)):
                continue
            if self._of_another(said, on):
                continue
            for x in self._people(why, (a, b), on, ()):
                plain = x.has("name") and x.side in (SENT, GOT) and x.verb
                if any(p.text.replace(" ", "") in self._devices for p in x.named) or any(
                    set(words_of(q.text)) & set(words_of(p.text)) for p in x.named for q in own
                ):
                    continue
                if plain and not any(fits(x, o) for o in on):
                    name = " ".join(why[p.start : p.end] for p in x.pieces).strip('"“” ')
                    side = "sender" if x.side == SENT else "receiver"
                    return (
                        f"the reason says who, and makes {name!r} the {side}, which"
                        f" {on[0].row.id} does not show. Correct or leave out that sentence of the"
                        " reason; the part itself is not what is refused"
                    )
        return ""

    def _of_another(self, said: str, on: Sequence[Sides]) -> bool:
        """Whether a sentence of a reason tells of a message or a call that is not cited: every
        time of day in it is another's, or it quotes words that no cited record holds."""
        quotes = [q for q in re.findall(r"[\"“]([^\"“”]+)[\"”]", said) if words_of(q)]
        lines = [f" {' '.join(words_of(self.search.line(o.row.id)))} " for o in on]
        if quotes and not any(f" {' '.join(words_of(q))} " in x for q in quotes for x in lines):
            return True
        clocks = clocks_of(said)
        if not clocks:
            return False
        held = [
            t.hour * 60 + t.minute
            for o in on
            if o.row.ts
            for z in (self.search.zone(o.row.device_id),)
            for t in (o.row.ts.astimezone(z) if z else o.row.ts,)
        ]
        return not any(min(abs(h - c), 1440 - abs(h - c)) <= 2 for h in held for c in clocks)

    def _one(self, a: Any, b: Any, said: str = "") -> bool:
        """Whether two rows tell of one event: also a call in two phones' logs, whose clocks may
        differ."""
        if self.search.same_event(a, b):
            return True
        call, note = (a, b) if b.group else (b, a)
        if (  # the app's own note of a call, in the chat, at the very second the call began
            note.group
            and not call.group
            and (kind := _CALL_NOTE.fullmatch(note.text.strip()))
            and (kind[1].casefold() == "video") == (not re.search(r"\b(?:voice|audio)\b", said))
            and (note.device_id, note.app, note.sides) == (call.device_id, call.app, call.sides)
            and note.ts
            and call.ts
            and abs((note.ts - call.ts).total_seconds()) < 1
        ):
            return True
        if a.group or b.group or a.device_id == b.device_id or not (a.ts and b.ts):
            return False
        near = abs((a.ts - b.ts).total_seconds()) < 180
        return near and abs((a.duration_s or 0) - (b.duration_s or 0)) < 4

    def mixed(
        self, claim: str, parts: Sequence[tuple[tuple[int, int], Sequence[Any]]]
    ) -> tuple[str, str] | None:
        """Two records by which the parts of one clause show one message or call, or None. What a
        clause says of one event rests on one record: who, the words, the time and the length."""
        read = self.reading(claim)
        for a, b in read.events:
            b = a + len(_REMARK.split(read.text[a:b], maxsplit=1)[0])
            if not any(v.kind in (*_ACTS, "both") and a <= v.start < b for v in read.verbs):
                if not re.search(r"\b(?:an?|the) (?:\w+ )?(?:call|message|text)\b", read.text[a:b]):
                    continue
            if _SEVERAL.search(read.text[a:b]) or len(_CLOCKS.findall(read.text[a:b])) > 1:
                continue
            shared: list[Any] | None = None
            first = ""
            for span, rows in parts:
                if not rows or span[1] <= a or b <= span[0]:
                    continue
                here = _JOINT.sub(" ", read.text[max(a, span[0]) : min(b, span[1])])
                if not re.search(
                    r"\0|\b(?!(?:to|by|in|of|on|at|as|only|just|back|again|then|later)\b)\w", here
                ):
                    continue
                if shared is None:
                    shared, first = list(rows), rows[0].id
                    continue
                both = [r for r in shared if any(self._one(r, o, read.text[a:b]) for o in rows)]
                if not both:
                    return first, rows[0].id
                shared = both
        return None


_GAVE_A_NAME = re.compile(  # the name somebody gave for themselves, "Sam from the bank"
    r"\b(?:gave|giving|gives|signed)\b[^.,;]{0,40} (?:as|name)(?: \w+ (?:from|of|with))? $"
)
_CALL_NOTE = re.compile(
    r"(?:\S+ )?(?:started an? )?(video|audio|voice) (?:chat|call)(?: started)?", re.I
)
# "she asked for a picture, and in under three minutes an image went back": two events
CAME_BACK = re.compile(
    r", and (?:(?:with)?in|after|about|some|only|just)? ?(?:[\w-]+ ){1,4}"
    r"(?:seconds?|minutes?|hours?) (?:later )?(?:an?|his|her|their) (?:\w+ )?(?:went|came)"
    r" (?:back|out|in)\b"
)
# What the claim adds about an event, which other records may show.
_REMARK = re.compile(
    CAME_BACK.pattern + r"|"
    r",? (?:[\w-]+ ){0,4}(?:seconds?|minutes?|hours?|days?) (?:after|before)\b"
    r"|,? (?:by |in |of |to )?which\b|\bmean(?:t|ing)\b|\breferr"
)
_CLOCKS = re.compile(r"\b\d{1,2}(?::\d\d)? ?[ap]\.?m\b|\b\d{1,2}:\d\d\b")
