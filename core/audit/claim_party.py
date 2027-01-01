"""Who a claim says a party to a message or a call is, where it gives no name and no number.

A record stores accounts. That whoever wrote or called is the defendant, a man, a neighbor or the
person who did it stands in none, and one Accept on such a part would carry it into a verdict. So
the party of a message or a call is a name, a number, an account, one of the case's own words for
somebody, or a word that says nothing of them ("the user", "the caller", "a person"). It is closed
from that side: whatever else a claim calls a party is open, in words nobody has to have listed
here. It settles when an expert records "the defendant" as another name of a person whom they tie
to the account on that side.
"""

from __future__ import annotations

import re
from collections.abc import Iterator, Sequence
from functools import cached_property
from typing import TYPE_CHECKING

from core.audit import claim_roles
from core.audit.claim_who import (
    _DATED,
    _ITEM,
    _MONTHS,
    _ROLE,
    _SOURCES,
    _THINGS,
    _TITLE,
    Piece,
    Reading,
    Sides,
    words_of,
)

if TYPE_CHECKING:
    from core.audit.claim_answer import AnswerCheck, Part

_NAMED, _WHEN = "\x01", "\x03"  # what stands for a name or a number, and for a date or a time

_A_DET = (
    r"(?:the|an?|his|her|their|its|this|that|these|those|another|some|any|each|every|one|two|three"
    r"|four|five|six|several|both|many|no|other|certain|multiple|all|whose|which|my|our|your)"
)
# Words for a party that say nothing of who it is.
_ANYBODY = frozenset(
    "user users caller callers callee sender senders recipient recipients receiver receivers"
    " person persons people individual individuals someone somebody anyone anybody nobody everyone"
    " everybody else party parties side sides contact contacts participant participants member"
    " members correspondent addressee subscriber writer author texter who whom whoever he she they"
    " him her them it himself herself themselves hers theirs themself you".split()
)
# What a message or a call comes from, goes to or stands in, and what may say or show something.
_PLAIN_THINGS = frozenset(
    "number numbers account accounts phone phones iphone iphones cellphone telephone cell"
    " mobile device devices handset tablet ipad computer line lines handle handles username"
    " usernames profile profiles id ids app apps application service program platform group"
    " groups channel inbox log logs list record records report reports extraction history entry"
    " entries data file table exhibit page column row search result results system network"
    " carrier end ends folder archive backup total count rest pair burst minutes hours days"
    " weeks months kind type address email wi-fi wifi cellular way part bit lot code codes short"
    " digits word words name names title titles display samsung galaxy pixel android ios apple"
    " google".split()
)
# What may stand beside such a word and says as little.
_BESIDE = frozenset(
    "same other others unknown unidentified unnamed unsaved unlisted unrecognized saved stored"
    " listed named labeled first second third fourth fifth sixth next last previous prior"
    " earlier later final single only very own new old different separate particular specific"
    " certain various remaining short long brief quick missed incoming outgoing inbound outbound"
    " received sent unanswered answered deleted unread encrypted direct private public anonymous"
    " blocked toll-free foreign international local u.s automated recorded far near calling"
    " receiving texting sending writing using used ending ends end beginning starting identified"
    " associated known shown displayed holder owner behind phone's user's caller's person's"
    " sender's recipient's contact's number's account's someone's somebody's else's whole entire"
    " full lone more less few longest shortest earliest latest largest biggest smallest most"
    " handsets seized extracted ok okay yes connected well forward login verification cards such"
    " half little further identical ordinary thereafter hereinafter mins hrs secs afterward"
    " afterwards past extra dated upon thumbs-up"
    " place begins starts identifier inside apart s zero means turns card mistake"
    " default applications services platforms messaging messenger".split()
)
_JOINS = frozenset(
    "of in on at from to with by for via over through under as into within during since until"
    " around about approximately roughly nearly between and or not just only also then there again"
    " once twice back never now still both either neither when while after before than up out is"
    " was were are be been being had has have did does do would could can will may might must"
    " according same day week month year date time morning afternoon evening night noon midnight"
    " today yesterday tomorrow tonight hour minute seconds second minutes early late mid shortly"
    " a.m p.m am pm".split()
)
_DETS = frozenset(_A_DET[3:-1].replace("an?", "a|an").split("|"))
_PLAIN = _ANYBODY | _PLAIN_THINGS | _BESIDE | _JOINS | _DETS | _THINGS
# What was sent or said, or when: never a party, whatever it is called ("a Cash App text").
_AN_ITEM = (
    _THINGS
    | frozenset(
        "log logs list record records report reports extraction history entry entries data file"
        " table page group groups channel chats app program service platform length duration body"
        " content text texts sms code codes price news meeting plan offer warning"
        " figure coordinates caption advice".split()
    )
) - frozenset(
    "one ones it this that these those which there first second third fourth fifth sixth last"
    " latter former next none nothing all each two three four five six seven eight nine ten others"
    " both contacts".split()
)
_SPLITS = frozenset(
    "of in on at from to with by for via over through under as into within during since until"
    " around about between and or not when while after before than up out is was were are be been"
    " being had has have did does do would can will may might must according where"
    " shows show lists contains contain reflects reflect holds hold records includes appears"
    " came went ran began lasted left sent got told wrote rang read said put gave took made but"
    " if that who whom which what how why so then because near inside outside behind nor seen fell"
    " included supplied".split()
)
_MANY = re.compile(  # "five placed by him", "the first having been"
    r"one|two|three|four|five|six|seven|eight|nine|ten|first|second|third|last|all|each|both|others?"
)
_TITLED = re.compile(  # "Captain Fairlie", "a Deputy Loomis"
    rf"(?:{_TITLE}|captain|chief|sheriff|deputy|doctor|professor|judge|reverend|father|sister|mother"
    r"|coach|nurse|attorney|counselor|president|mayor)"
)
_A_VERB = r"(?:\w{2,}ed|\w{2,}ing)"
_A_CLOCK = re.compile(
    rf"(?<![\w-])\d{{1,2}}(?::\d\d)*(?: ?[ap]\.?m\b\.?)(?: [ecmp][sd]?t\b)?|\b{_MONTHS}\b(?! \d)"
    r"|\b(?:mon|tues|wednes|thurs|fri|satur|sun)days?\b|\b(?:christmas|thanksgiving|easter"
    r"|halloween|new year's)(?: (?:eve|day))?\b|\b(?:spring|summer|fall|autumn|winter|weekend|hours"
    r"|noon|midnight|eastern|central|pacific|mountain|utc|est|edt)\b",
    re.I,
)
_A_FILE = re.compile(  # "orlov.detailing", "image-2022.jpeg": an account or a file by its letters
    r"(?<![\w.@-])(?:live:[\w.:]+|(?![ap]\.m\b|u\.s\b)[a-z][\w-]*(?:\.\w[\w-]*)+)"
)
_GOES_BY = re.compile(
    r"(\b(?:go(?:es|ing)|went) by |\b(?:named|nicknamed|username|handle|screen name) )"
    r"(?!(?:the|an?|of|is|was|in|on|by|text|phone)\b)([a-z][\w.]*)"
)
_THE_PHONE = re.compile(  # "the TARGET PHONE"
    r"\b(?:target|subject)(?= (?:tele|cell)?(?:phone|number|account|device|line)s?\b)"
)
_GROUP = frozenset("group groups channel community".split())
_COUNTED = re.compile(r"\d.*|(?:\w+teen|\w+ty|ten|eleven|twelve|dozen|hundred)(?:-\w+)?")
_ORDINAL = re.compile(r"\w+(?:teenth|tieth|fifth|sixth|seventh|eighth|ninth|tenth)")

# Verbs of a message or a call, whose subject is a party to it.
_DID = (
    r"(?:text(?:ed|ing)|messag(?:ed|ing)|e-?mail(?:ed|ing)|call(?:ed|ing)|(?:tele)?phon(?:ed|ing)"
    r"|dial(?:l?ed|l?ing)|rang|ringing|facetim(?:ed|ing)|contact(?:ed|ing)|reach(?:ed|ing) out"
    r"|wrote|writing|written|repl(?:ied|ying)|respond(?:ed|ing)|answer(?:ed|ing)|told|telling"
    r"|asked|asking|said|saying|sent|sending|gave|giving|receiv(?:ed|ing)|got"
    r"|heard|hearing|forward(?:ed|ing)|exchang(?:ed|ing)|spoke|spoken|speaking|talk(?:ed|ing)"
    r"|asks|tells|writes|says|sends|replies|receives"
    r"|(?:texts|calls|messages|phones|contacts)(?= (?:\x01|him\b|her\b|them\b))"
    r"|(?<=\bdid )(?:text|call|message|phone|contact|write|send|ask|tell|reach|reply|answer)"
    r"|chatt(?:ed|ing)|convers(?:ed|ing)|correspond(?:ed|ing)|communicat(?:ed|ing)"
    rf"|(?:had|has|made|making|plac(?:ed|ing)|miss(?:ed|ing)|return(?:ed|ing)|took|ignored"
    rf"|declined|rejected|initiated|began|started|joined|left|ended)"
    rf"(?= (?:{_A_DET} |\d+ )?(?:\S+ ){{0,3}}?{_ITEM}\b))"
)
_COUNT = {"one", "ones", "two", "three", "four", "both", "all", "another"}
_OF_THEM = re.compile(
    r" (?:at|in|with|from|near|inside|outside|of|behind|who|that(?= (?:had|has|was|is|\w+ed)\b)"
    r"|wearing|living|working|named)"
    rf"(?! (?:{_DID}|asked|said|then|later)\b)"
    rf"(?: (?!(?:{_DID}|about|asking|saying|for|on|at|that|to|from|and|but|if|whether|placed)\b)"
    rf"[\w\x01'-]+){{1,6}}"
)
_ACT = re.compile(rf"\b{_DID}\b(?!-)")
_SAYS = re.compile(r"(?:said|says|wrote|writes|told|tells|reported|written)")
_GIVEN = re.compile(r"(?:sent|written|said|gave|given|forwarded|made|placed|shared)")
_HELPS = re.compile(
    r"(?:\b(?:then|also|later|again|next|first|once|twice|only|just|both|each|soon|even|still"
    r"|together|already|afterwards?|himself|herself|themselves|back|now|had|has|have|did|does|do"
    r"|would|could|will|can|may|might|must|never|not|didn't|was|were|is|are|been|being|be|got"
    r"|to|[a-z]+ly)[\s,]*)+$"
)
_BOUND = re.compile(
    r"[.;:,()\0?!/|]|\b(?:and|but|or|nor|when|while|after|before|that|if|whether|because|as|then"
    r"|where|since|until|whereas|so|than|who|whom|which|how|what|why|about|regarding"
    r"|concerning|to)\b"
)
_CONTENT = re.compile(r"(?:whether|if|what|how|why|where|when)")
_ASKED = re.compile(r"\b(?:asked|asking|told|wondered|know|wrote|texted)\b[^.;]{0,60}$")
_PASSED_ON = re.compile(r"\b(?:pass(?:ed|ing) (?:on|along)|relayed|let)\b[^.;]{0,80}$")
_RELATIVE = re.compile(r"(?:who|that|which|whom)")
_NOUN_PHRASE = re.compile(rf"(?:(?:{_A_DET}|\x01+(?:'s?)?)(?= |$) ?)?(?:[^\W\d_][\w'.-]* ?){{0,5}}")
_ENDS = re.compile(  # where the words for somebody end
    r"[^\w' \x01\x03-]|\b(?:at|on|in|for|from|to|with|by|via|over|off|of|about|he|she|they"
    r"|that|if|whether|how|what"
    r"|when|where|why|who|whom|which|while|after|before|and|or|but|as|during|using|asking|saying|telling"
    r"|regarding|concerning|because|since|until|was|were|is|are|had|has|again|twice|once|back"
    r"|later|then|not|so|his|her|their|\w+ly)\b"
    rf"|\b{_DID}\b|\x03"
)
_TO_SOMEBODY = re.compile(
    r"\b(?:text(?:ed|ing)|messag(?:ed|ing)|e-?mail(?:ed|ing)|call(?:ed|ing)|(?:tele)?phon(?:ed|ing)"
    r"|dial(?:l?ed|l?ing)|rang|facetim(?:ed|ing)|contact(?:ed|ing)|told|telling|asked|asking"
    r"|answered|inform(?:ed|ing)|notif(?:ied|ying)|warn(?:ed|ing)|remind(?:ed|ing)|urg(?:ed|ing)"
    r"|instruct(?:ed|ing)|direct(?:ed|ing)|order(?:ed|ing)|advis(?:ed|ing)|invit(?:ed|ing)"
    r"|thank(?:ed|ing)|missed|ignored)(?: back| again| then| also| out to)? "
    r"(?!(?:app|service|platform)\w*\b)"
)
_GAVE_SOMEBODY = re.compile(
    r"\b(?:sent|sending|gave|giving|wrote|writing|forwarded|shared|left|made|placed|dropped|shot"
    r"|paid|offered|returned) "
    rf"(?P<who>(?:(?:{_A_DET}|\x01+'s?) )?"
    r"(?!(?:and|but|or|that|to|about|of|in|on|at|for|from|by|with)\b)(?:[\w'.-]+ ){1,4}?)"
    rf"(?={_A_DET} (?:\S+ ){{0,3}}?(?:{_ITEM}|emojis?|codes?|address|number)\b)"
)
_BY_WAY_OF = re.compile(r"\b(?:from|to|with|by|between|towards?|among) ")
_OF_ACT = re.compile(
    rf"\b(?:{_DID}|{_ITEM}|chats?|threads?|conversations?|exchanges?|contact|touch|communications?"
    r"|words?"
    r"|correspondence)\b"
)
_TO_ONE = re.compile(  # "to ask" is no party, "to police" is
    rf"{_A_DET} |\x01|(?:some|any)(?:one|body)\b|(?:\w+[^s\W]s|\w*police\w*"
    rf"|(?:co-?)?defendant|counsel|management|staff|family)\b"
)
_TO_DO = re.compile(r"\bto (?!the\b|an?\b|his\b|her\b|their\b|one\b|\x01)[a-z]+\b")
_HIS = re.compile(
    rf"(?P<who>(?:\b{_A_DET} )?(?:[^\W\d_][\w.-]* ){{0,3}}?[^\W\d_][\w-]*)(?:'s|(?<=s)')"
    rf" (?:\S+ ){{0,3}}?(?:{_ITEM}|phones?|numbers?|accounts?|devices?|lines?|handles?|cell)\b"
)
_A_REVIEW = re.compile(  # "your affiant's review of the call log"
    r"\b(?:reviews?|analys[ei]s|examination|search|reports?|extraction|reading|summary|cop(?:y|ies)"
    r"|list|notes?|inspection|comparison|interview) (?:of|on|about|with)\b"
)
_WAS = re.compile(
    r"\b(?:callers?|senders?|recipients?|receivers?|users?|writers?|authors?|texters?|persons?"
    r"|part(?:y|ies)|contacts?|individuals?|someone|somebody|side|participants?"
    r"|subscribers?|people|correspondents?|the one|whoever)\b[^.;\0]{0,80}?"
    r" (?:was|were|is|are)(?: [a-z]+ly| also| not)? "
    rf"(?=(?:{_A_DET}) )"
    rf"|(?:^|[.;] )(?:it|he|she|they) (?:was|were|is|are)(?: [a-z]+ly| also| not)? (?={_A_DET} )"
    rf"|\b(?:number|account)\b[^.;,\0]{{0,20}}? (?:was|is)(?: [a-z]+ly| also| not)? (?={_A_DET} )"
    r"|\b(?:callers?|senders?|recipients?|receivers?|writers?|authors?|texters?)\b[^.;\0]{0,80}?"
    r" (?:was|were|is|are) (?!\w+(?:ed|ing)\b)(?=[a-z])"
)


_OPENING = re.compile(  # "The defendant hit up QUILL": any act, by whoever opens the clause
    rf"(?:^|(?<=[.;!?] )|(?<=, )|(?<=\0 )|(?<=: ))"
    rf"(?P<who>(?!(?:we|i|he|she|they|it|you|who|there) )"
    rf"(?:{_A_DET} )?(?:[\w'-]+ ){{0,3}}?"
    rf"(?:(?P<role>(?:{_ROLE}|accused)(?! of\b))|(?P<noun>[a-z][\w-]*)))"
    rf"(?=[,:]|,? (?:[a-z]+ly |also |then |had )?"
    r"(?:(?P<act>wants|needs|hit|begs|sought|seeks|bought|sold|met|knew|paid|owes|owed|took|made"
    r"|began|\w+ed)\b)?)"
)
_OF_THINGS = re.compile(  # what a call, a review or a paragraph does
    r"(?:last|dat|nam|plac|promot|stat|associat|aim|logg?|tim|record|warn|review|learn|end"
    r"|show|list|connect|miss|appear|follow|includ|contain|start|receiv|arriv|occurr|report)ed"
)
_NOTED = re.compile(  # "Text, defendant to QUILL", "QUILL > defendant"
    r"(?:(?:^|[|,;:.] ?)(?=(?:[a-z][\w'-]* ){1,4}(?:to|>|->|→) \x01)|(?:^|[|,;:.] ?)\x01+"
    r" (?:to|>|->|→) )(?P<who>)(?=[a-z])"
)
_INVERTED = re.compile(  # ""need 300," wrote the defendant"
    r"\0,? (?:said|says|wrote|writes|asked|asks|replied|answered|texted|messaged|added"
    r"|responded) (?P<who>)(?=[a-z])"
)
_WHO_DID = re.compile(r"\b(?P<who>(?:\w+ )?\w+ (?:who|that) (?:did|done|does) (?:it|this|that))\b")
_ITS_SOURCE = re.compile(  # "The text asking for 300 came from"
    rf"(?:^|[.;] )(?:(?:{_A_DET}|\x01+'s?) (?:\S+ )??)?{_ITEM}\b[^.;]{{0,90}}?"
    r" (?:came|went|was|were|is|arrived|originated)(?: in| back| out)?(?: sent| received)?"
    r" (?:from|to|by|with) "
)
_BESIDE_A_NAME = re.compile(  # "NOOR texted QUILL, the burglar.", "QUILL (a dealer) called"
    rf"(?:\x01+|\b(?:he|she|him|her|they|them))(?:,| ?\(|,? [-–—]+) ?(?:(?:then|also|now|i\.e\.|aka"
    rf"|namely|allegedly|reportedly|apparently|presumably|likely|possibly|probably),? )?"
    rf"(?P<who>(?:{_A_DET} (?:[\w'-]+ ){{0,4}}?[a-z][\w'-]*"
    rf"|(?:[a-z][\w'-]* ){{0,2}}?(?:{_ROLE}|accused)))(?=[,.;:!?)\0]|$| [-–—]| who\b)"
)
_WAS_THEIRS = re.compile(  # "The text was the burglar's", "DEFENDANT: need 300"
    rf"\b(?:{_ITEM}|words?)\b[^.;\0]{{0,60}}? (?:was|were|is|are) "
    rf"(?P<who>{_A_DET} (?:[\w'-]+ ){{0,3}}?[a-z][\w-]*)"
    r"(?:'s|(?<=s)')(?= (?:own|work|doing)\b|[.,;]|$)"
    r"|(?:^|[.;] )(?P<label>(?:[a-z][\w'-]* ){0,2}[a-z][\w'-]*)(?=(?: (?:to|>|->) \x01+)?: )"
)
_THEN_DID = re.compile(  # "The burglar, using a phone, texted QUILL"
    rf"(?:^|(?<=[.;:!?\0,] ))(?P<who>(?:{_A_DET} )?(?:[\w'-]+ ){{0,4}}?[a-z][\w'-]*)"
    rf"(?:,| ?\()[^.;\0]*?[,)] (?:[a-z]+ly |also |then |had |has |did |was |were )*(?={_DID}\b)"
)
_A_SIDE = (
    r"(?:callers?|callees?|senders?|recipients?|receivers?|users?|writers?|authors?|texters?"
    r"|initiators?|originators?|sources?|part(?:y|ies)|participants?|persons?|people|individuals?"
    r"|correspondents?|addressees?|contacts?|someone|somebody|ones?(?= (?:who|texting|calling"
    r"|sending|writing|asking|behind|on|to)\b))"
)
_WAS_A_SIDE = re.compile(  # "The burglar was the sender of a text to QUILL"
    r" (?:(?:was|were|is|are|became|remained)(?: [a-z]+ly| also| indeed| in fact| not)?"
    r"|(?:served|acted|appear(?:s|ed)?|shows? up|showed up|listed|identified|named|known) as|as"
    rf"|took part as) (?:(?:one of )?(?:{_A_DET}) )?(?:[a-z]+ )?{_A_SIDE}\b"
    r"|,? (?:was|were|is|are)(?: [a-z]+ly| also)? (?:on|at) (?:the|one|either) "
    r"(?:other |same |far )?(?:end|side|line)\b"
    r"|,? (?:was|were|is|are)(?: [a-z]+ly| also)? (?:behind|in (?:contact|touch)|part of|party to"
    r"|involved in)\b"
    r"|,? (?:took part|participated|joined in|engaged) in\b"
)


class Parties:
    """One claim, read for everybody it makes a party to a message or a call."""

    def __init__(self, read: Reading) -> None:
        self.read, self.claim = read, read.claim
        t = list(_A_FILE.sub(lambda m: _NAMED * len(m[0]), read.text))
        for a, b in self._days():
            t[a:b] = _WHEN * (b - a)
        for a, b in (*read.titled, *(m.span() for m in _THE_PHONE.finditer(read.text))):
            t[a:b] = _NAMED * (b - a)
        for x in read.people:
            for p in x.pieces:
                if self._names(p):
                    t[p.start : p.end] = _NAMED * (p.end - p.start)
        self.text = _GOES_BY.sub(lambda m: m[1] + _NAMED * len(m[2]), "".join(t))
        self.found = sorted({x for x in self._all() if x})

    def _days(self) -> Iterator[tuple[int, int]]:
        for rx in (_DATED, _A_CLOCK):
            for m in rx.finditer(self.read.text):
                yield m.span()

    def _names(self, p: Piece) -> bool:
        """Whether a piece is a name, a number or an account, not a word in a capital letter."""
        if p.kind in ("name", "number"):
            return True
        if p.kind != "words":
            return False
        said = self.claim[p.start : p.end].strip('"“”\x02')
        if self.read._an_account(p) or not said[1:].islower() or not said[:1].isupper():
            return True
        before = self.read.text[: p.start]
        return not (
            re.search(r"(?:^|[.;:!?] )$|\b(?:the|an?|this|that|his|her|their) $", before)
            or re.fullmatch(_ROLE, said.casefold())
        )

    def _all(self) -> Iterator[tuple[int, int] | None]:
        yield from self._doers()
        yield from self._reached()
        yield from self._by_way()
        for m in _HIS.finditer(self.text):
            if words_of(m["who"])[-1] not in _SOURCES or not _A_REVIEW.search(m[0]):
                yield self._said(*m.span("who"))
        for m in _WAS.finditer(self.text):
            yield self._next(m.end(), m.start())

        for m in _WAS_A_SIDE.finditer(self.text):
            yield self._before(m.start(), False)
        for rx in (_BESIDE_A_NAME, _THEN_DID):
            for m in rx.finditer(self.text):
                yield self._said(*m.span("who"))
        for m in _WAS_THEIRS.finditer(self.text):
            if m["who"] or re.fullmatch(rf"(?:{_A_DET} )?(?:{_ROLE}|accused)", m["label"]):
                yield self._said(*m.span("who" if m["who"] else "label"))
        yield from self._opens()

    def _opens(self) -> Iterator[tuple[int, int] | None]:
        """Whom a clause opens with, whatever it says they did, and who a note or a quote is by."""
        t = self.text
        for m in _OPENING.finditer(t):
            thing = _OF_THINGS.fullmatch(m["act"] or "") or (m["noun"] or "") in _SOURCES
            if m["role"] or m["act"] and not thing:
                yield self._said(*m.span("who"))
        for rx in (_NOTED, _INVERTED, _WHO_DID):
            for m in rx.finditer(t):
                yield m.span("who") if rx is _WHO_DID else self._next(m.start("who"), m.start())
        for m in _ITS_SOURCE.finditer(t):
            a = re.compile(r"\S+").search(t, m.end())
            if a and not _TO_DO.match(t, m.end() - 3):
                yield self._next(m.end(), m.start())

    def _said(self, a: int, b: int, of: int | None = None) -> tuple[int, int] | None:
        """The words for a party that say who it is and stand for no name, or None."""
        if self._told(a if of is None else of):
            return None
        for x, y in self._nouns(a, b):
            said = [m for m in re.finditer(r"[^\W_][\w.'-]*", self.text[x:y])]
            words = [
                m[0].rstrip("'.").removesuffix("'s")
                for m in said
                if not self._a_name(x, x + m.start())
            ]
            while len(words) > 1 and words[-1].isdigit():
                words.pop()  # "the code 553988"
            if words and words[0] not in _DETS and re.fullmatch(_A_VERB, words[0]):
                words = words[1:]  # "promised one"
            if _GROUP & set(words):
                continue  # what a group is called is nobody
            if not words or words[-1] in _AN_ITEM or self.text[:x].endswith(_NAMED + " "):
                continue  # what was sent or said, or what follows a name
            if all(self._plain(w) for w in words):
                last = words[-1] if words else ""
                if (last in _ANYBODY or last in _COUNT and self.text.startswith(" of ", y)) and (
                    z := self._more(y)
                ) > y:
                    return x, z
                continue
            if self.text.startswith(" " + _WHEN, y):
                continue  # "a happy Thanksgiving"
            return x, y
        return None

    def in_the_files(self, a: int, b: int, on: Sequence[Sides]) -> bool:
        """Whether the files call the account so themselves ("Boss"), or a message that somebody
        named wrote speaks of them ("According to LIND's text, the driver called")."""
        said = [w.removesuffix("'s") for w in re.findall(r"[^\W_][\w'-]*", self.text[a:b])]
        who = [w for w in said if not self._plain(w)]
        return bool(who) and (
            all(claim_roles.known(w, on) for w in who)
            or all(claim_roles.told_of(self.read, w, a, on) for w in who)
        )

    def _a_name(self, a: int, at: int) -> bool:
        """Whether a word is a name by its capital letter, which other checks lay beside the
        records, or a title before one."""
        word = re.compile(r"[\w'-]+").match(self.text, at)
        if (
            not word
            or not self.claim[at].isupper()
            or word[0] in _PLAIN_THINGS | _DETS | {"i", "we"}
        ):
            return False
        said = word[0].removesuffix("'s")
        if _TITLED.fullmatch(said) and re.match(r"\.? (?:\x01|[A-Z])", self._cased(word.end())):
            return True
        opens = re.search(r"(?:^|[.;:!?\0]) ?$", self.text[:at])
        led = re.search(rf"\b{_A_DET} $", self.text[:at]) and not _TITLED.fullmatch(
            self.text[a:at].split()[-1] if self.text[a:at].split() else ""
        )
        after_title = re.search(rf"\b{_TITLED.pattern} $", self.text[:at])
        return bool(
            after_title
            or not led
            and not re.fullmatch(f"{_ROLE}|accused", said)
            and not (opens and re.fullmatch(r"\w*police|\w+s", said))
        )

    def _cased(self, at: int) -> str:
        """What follows a place, in the claim's own letters, with the names masked."""
        return "".join(
            m if m == _NAMED else c
            for m, c in zip(self.text[at : at + 4], self.claim[at : at + 4], strict=True)
        )

    def _more(self, at: int) -> int:
        """Where the words end that say of anybody who it is: "someone at the garage"."""
        m = _OF_THEM.match(self.text, at)
        words = re.findall(r"[^\W_][\w'-]*", m[0]) if m else []
        return m.end() if m and not all(self._plain(w.removesuffix("'s")) for w in words) else at

    def _plain(self, w: str) -> bool:
        if re.fullmatch(r"\d+-(?:year|yr).*", w):
            return False
        return (
            w in _PLAIN
            or w in self._apps | self._names_told
            or w.endswith("ly")
            or bool(_COUNTED.fullmatch(w) or _ORDINAL.fullmatch(w))
        )

    def _nouns(self, a: int, b: int) -> Iterator[tuple[int, int]]:
        """Each stretch between two small words that may name somebody: "the man", "the red car"."""
        t, start, last = self.text, a, None
        for m in re.finditer(r"[^\W_][\w.'-]*|[^\w\s'.-]+", t[a:b]):
            w, x, y = m[0], a + m.start(), a + m.end()
            has_noun = last is not None and (last not in _DETS | _BESIDE or _MANY.fullmatch(last))
            if w in _SPLITS or not w[0].isalnum() or has_noun and re.fullmatch(_A_VERB, w):
                if t[start:x].strip():
                    yield self._trimmed(start, x)
                start, last = y, None
            else:
                last = w
        if t[start:b].strip():
            yield self._trimmed(start, b)

    def _trimmed(self, a: int, b: int) -> tuple[int, int]:
        said = self.text[a:b]
        return a + len(said) - len(said.lstrip()), b - len(said) + len(said.rstrip())

    @cached_property
    def _names_told(self) -> set[str]:
        """The words of the names the claim itself gives: "ROSS CLINIC", and then "the clinic"."""
        return {
            w
            for m in re.finditer(r"\x01+", self.text)
            for w in words_of(self.claim[slice(*m.span())])
        }

    @cached_property
    def _apps(self) -> set[str]:
        return {w for a in self.read.search.apps for w in words_of(a)}

    def _told(self, at: int) -> bool:
        return any(a <= at < b for a, b in self.read.told_at)

    def _doers(self) -> Iterator[tuple[int, int] | None]:
        """Who wrote, called, sent or got something."""
        t = self.text
        for m in _ACT.finditer(t):
            if m[0] == "missed" and re.match(rf" (?:[\w-]+ )?{_ITEM}\b", t[m.end() :]):
                continue
            if re.search(rf"\b(?:{_A_DET}|\d+|'s|[a-z]+ing) $", t[: m.start()]) and re.match(
                rf" (?:[\w-]+ )?{_ITEM}\b", t[m.end() :]
            ):
                continue  # "a missed call"
            helps = _HELPS.search(t, 0, m.start())
            end = helps.start() if helps else m.start()
            was = bool(helps and re.search(r"\b(?:was|were|been|being|be|is|are)\b", helps[0]))
            if _GIVEN.fullmatch(m[0]) and (
                was or re.match(r" (?:to|by|from|at|on)\b", t[m.end() :])
            ):
                continue  # "the address sent to QUILL"
            found = self._before(end, m[0].endswith("ing"))
            if found and _SAYS.fullmatch(m[0]) and not re.match(r" (?:to )?\x01", t[m.end() :]):
                if all(w in _SOURCES or w in _PLAIN for w in words_of(t[slice(*found)])):
                    continue  # "as agents said": who the claim rests on, not who wrote
            yield found

    def _before(self, end: int, doing: bool) -> tuple[int, int] | None:
        """Whoever stands before a verb, or, where it has nobody of its own, before the last."""
        t, elided = self.text, False
        end = len(t[:end].rstrip(" ,"))
        bounds = list(_BOUND.finditer(t, 0, end))
        if doing and t[end : end + 1] == ",":
            return None  # ", telling her": whoever the clause before it is about
        while bounds and not t[bounds[-1].end() : end].strip():  # "the man who texted"
            last = bounds.pop()
            elided |= not _RELATIVE.fullmatch(last[0])
            end = len(t[: last.start()].rstrip(" ,"))
        start = bounds[-1].end() if bounds else 0
        if elided and (m := _ACT.search(t, start, end)):
            end = m.start()  # "QUILL texted her and called"
        if bounds and (
            _CONTENT.fullmatch(bounds[-1][0])
            and _ASKED.search(t, 0, bounds[-1].start())
            or bounds[-1][0] == "that"
            and _PASSED_ON.search(t, 0, bounds[-1].start())
        ):
            return None  # "asked what the man had said"
        aside = re.search(r", ?which [^,]*$", t[:end]) if t[end : end + 1] == "," else None
        if aside:
            return None  # "the text, which came weeks before the arrest, gave"
        said = t[start:end].rstrip()
        if said.endswith(_NAMED):
            label = re.search(rf"\b(?:{_A_DET} )?(?:[a-z][\w'-]* ){{1,3}}\x01+$", said)
            if not label or re.search(r"\b(?:co-?)?defendant \x01+$", said):
                return None
            led = start + label.start()
            for m in re.finditer(r"[a-z]+", t[led:end]):
                if m[0] in _SPLITS:
                    led = start + label.start() + m.end()  # "later kept by QUILL"
            return self._said(led, end)
        return self._said(start, end)

    def _next(self, at: int, of: int | None = None) -> tuple[int, int] | None:
        """Whoever the words from a place on are for."""
        if re.compile(
            r"(?:which|whom|whose|what|it|him|them|itself|himself|herself|themselves)\b"
            r"|her(?! [a-z])|her (?:an?|the|that)\b"
        ).match(self.text, at):
            return None
        m = _ENDS.search(self.text, at)
        first = re.compile(rf"{_A_DET} ").match(self.text, at)
        if m and first and m.start() < first.end():
            m = _ENDS.search(self.text, first.end())
        return self._said(at, m.start() if m else len(self.text), of)

    def _reached(self) -> Iterator[tuple[int, int] | None]:
        """Whom somebody wrote to or called."""
        for m in _TO_SOMEBODY.finditer(self.text):
            if m[0] == "calling " and self.text[: m.start()].endswith(", "):
                continue  # ", calling the driver Marco": what a message calls somebody
            yield self._next(m.end())
        for m in _GAVE_SOMEBODY.finditer(self.text):
            yield self._said(*m.span("who"))

    def _by_way(self) -> Iterator[tuple[int, int] | None]:
        """Whom a message or a call came from, went to or was with."""
        t = self.text
        for m in _BY_WAY_OF.finditer(t):
            first = max((x.end() for x in re.finditer(r"[.;!?\0] ", t[: m.start()])), default=0)
            act = [x for x in _OF_ACT.finditer(t, first, m.start())]
            if not act or _TO_DO.search(t, act[-1].end(), m.start()):
                continue
            at = m.end()
            next_to = not t[act[-1].end() : m.start()].strip()  # "replied to police"
            of = act[-1].start() if next_to else m.start()
            if t[: m.start()].endswith(("came back ", "came back")):
                continue
            if m[0] in ("to ", "with ") and not _TO_ONE.match(t, at):
                continue  # "to ask where", "with parts extra"
            yield self._next(at, of)
            while more := re.compile(r"(?:[\w'.\x01-]+ ?){1,5}?(?:,|,? and|,? or) (?=\S)").match(
                t, at
            ):
                if not _TO_ONE.match(t, more.end()):
                    break
                at = more.end()
                yield self._next(at, of)


def problem(check: AnswerCheck, claim: str, p: Part, at: int, end: int) -> str:
    """Why a part that is not open must be, or "". The part stands in the claim from `at` to
    `end`."""
    read = check.parties(claim)
    for a, b in read.found:
        if a < end and at < b:
            if read.in_the_files(a, b, check.who.on(check._rows(p))):
                continue
            said = " ".join(claim[a:b].split())
            settles = (
                f". An expert settles it by recording {said!r} as another name of a person they"
                " tie to that account"
                if re.match(rf"the |(?!{_A_DET} )", said, re.I)
                else ""
            )
            return (
                f"no record says that anybody is {said!r}: make those words a part of their own,"
                f" open; the words, the time and the app can stay shown without them{settles}"
            )
    return ""


__all__ = ["Parties", "problem"]
