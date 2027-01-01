"""Whose a number, an account or a phone is, and who used it.

No record holds that, and no decision on a part confirms it (rule 5, core/audit/rules.py), so a
part that says it is open: never shown, never "differs", never for the expert to confirm. It is
closed from the other side. A part that speaks of a number, an account or a phone and of a person
passes only where the two meet in something that was sent, received, called or said. Whatever else
joins them ("was Toby's", "had", "comes back to", "can be reached at") is a statement of whose it
is, in words nobody has to have listed here.

Beside such an act the two may stand next to each other ("QUILL, using the number ..., texted"),
when an expert has tied that very account to that very person.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Iterator
from itertools import pairwise
from typing import TYPE_CHECKING, NamedTuple

from core.audit.claim_party import _PLAIN
from core.identity.aliases import person_names

if TYPE_CHECKING:
    from core.audit.claim_answer import AnswerCheck, Part
    from core.audit.record_search import RecordSearch

_NUMBER = (
    r"(?:(?!(?:19|20)\d\d-\d\d-\d\d)(?<![\d/:-])\+?\(?\d[\d ().-]{5,}\d(?![\w:/])"
    r"|(?<![\d-])\d{3}-\d{4}(?![\d-])"
    r"|(?<!\w)@[\w.-]*\w|[\w.+-]+@[\w-]+(?:\.[\w-]+)+)"
)
_ENDING = (
    r"(?:(?:ending|ended|ends|finishing|beginning|starting) (?:(?:in|with) )?\d{2,}"
    r"|\b\d{4}\b(?='s))"
)
_APP = (
    r"(?:Telegram|WhatsApp|Signal|Instagram|Snapchat|Facebook|Messenger|TikTok|Kik|Discord|Viber"
    r"|WeChat|Skype|iMessage|Threema|Twitter|Gmail|iCloud|Google|Apple)"
)
_THING = (
    r"(?:(?:phone |mobile |cell(?:ular)? |contact |telephone )?numbers?|accounts?"
    r"|handles?"
    r"|user ?names?|screen ?names?|user ids?|aliases|alias|nicknames?|monikers?|pseudonyms?"
    r"|profiles?|(?:cell ?|mobile |burner |smart|tele|i)?phones?|cells?|mobiles?|burners?|lines?"
    r"|devices?|handsets?|tablets?|ipads?|sims?|sim cards?|e-?mails?|e-?mail address(?:es)?|imeis?"
    r"|(?:account|phone|line|number) ?(?:holder|owner|user|subscriber)s?"
    r"|users?|owners?|subscribers?|texters?|posters?|typists?|registrants?|holders?|item \d+"
    r"|exhibit \w+)"
)
# "by phone", "the phone's own call log", "a phone call", "on the phone": no thing of anybody's
_NOT_ONE = re.compile(
    r"\b(?:(?:by|via|over the|on the|off the|per|answer\w* the|pick\w* up the) (?:tele|cell)?phone"
    r"(?! (?:that|which|of|used|with|number|\d))(?!['’]s)"
    r"|(?:tele|cell)?phone (?=calls?\b|records?\b|logs?\b|conversations?\b|contacts?\b|bills?\b)"
    r"|(?:the|this|that) (?:phone|device|extraction)['’]s (?=own )"
    r"|(?:lines?|numbers?) of (?=(?:texts?|calls?|messages?|people|times)\b)|(?:a|the"
    r"|any) (?:large |small |great |total )?"
    r"number of(?= \w+s\b)(?! (?:[A-Z]|his\b))"
    r"|(?:verification|order|case|report|tracking|room|flight|badge|unit|item|invoice|loan|serial"
    r"|exhibit|docket|plate) numbers?|(?<!the )numbers? (?=\d{1,4}\b(?!-))|(?:not|to|never|would"
    r"|could) (?:tele)?phone|to handle|(?-i:Line)\b(?! \+?\d)"
    r"|numbers? (?=(?:went|rose|fell)\b)|(?:on|front of) the line"
    r"|bank accounts?|on account of)\b",
    re.I,
)
# what a message or a call is: where two meet in one of these, the sides are for the other checks
_ACT = re.compile(
    r"\b(?:texts?|sms|mms|i?messages?|groups?|posts?|posted|greeted|text(?:ed|ing)|messag\w*"
    r"|calls?|call(?:ed|ing)|sent|sends?|sending|receiv(?:e|es"
    r"|ed|ing)|got|getting|wrote|writes?|writing|written|typed|asked|asks|asking|told|tells?"
    r"|telling|said|says?|saying|replied|replies|reply|replying|respon\w+|answer(?:ed|ing)"
    r"|phon(?:ed|ing)|telephon(?:ed|ing)|dial\w*|rang|ringing|facetim\w*|voicemails?|missed|placed"
    r"|exchang\w*|conversation\w*|chat\w*|threads?|corresponde\w*|corresponding|communicat\w*"
    r"|spoke|spoken|speaking|talk(?:ed|ing|s)?|convers(?:ed|ing)|(?:in|into|made|lost|no|first"
    r"|last)"
    r" contact|contact(?:ed|ing)|in touch|forward(?:ed|ing)|shar(?:ed|ing)|relay(?:ed|ing)|gave"
    r"|giving|given|attachments?|photos?|pictures?|images?|videos?|emojis?|reacted|reactions?"
    r"|tried|trying|quoted|quotes?|inform\w*|notif\w+|warn(?:ed|ing)|remind\w*|recommend\w*"
    r"|suggest\w*|promis\w*|offer(?:ed|s|ing)?|thank\w*|invit\w*|inquir\w*|enquir\w*|advis\w*"
    r"|headed|titled|signed|went out|arrived|urg(?:ed|ing)|instruct\w*"
    r"|direct(?:ed|ing)|order(?:ed|ing)|request\w*|demand\w*|complain\w*|apologi[sz]\w*"
    r"|confirmed|confirming|mention\w*|announc\w*|explain\w*|describ\w*|agreed|refused"
    r"|introduc\w*|address(?:ed|ing)|reach(?:ed|ing) out|communications?)\b",
    re.I,
)
_PRONOUN = r"(?:he|she|him|her|hers|his|who|whom|whose|somebody|someone)"
_WHO_WORD = (
    r"(?:defendants?|suspects?|subjects?(?= )|victims?|witness(?:es)?|brother|sister|mother|father"
    r"|son|daughter|wife|husband|girlfriend|boyfriend|cousin|uncle|aunt|partner|boss|friend"
    r"|associate|co-?conspirators?|accused|co-?defendants?|informant|supplier|buyer|seller"
    r"|dealer|courier|customer|client"
    r"|driver|man|woman|person|people|individual)"
)
# Words in capitals that are nobody: "TARGET PHONE", a day, an app.
_NOBODY = re.compile(
    rf"(?:{_APP}|TARGET|SUBJECT|PHONE|DEVICE|ITEM|Item|EXHIBIT|Exhibit|The|A|An|On|In|At|It|This"
    r"|That|These|Those|There|And|But|Or|From|To|By|For|Of|With|No|None|Not|When|While|After"
    r"|Before|During|Between|Both|All|Each|One|Two|Three|Four|Five|Six|Seven|Eight|Nine|Ten"
    r"|January|February|March|April|May|June|July|August|September|October|November|December"
    r"|(?:Mon|Tues|Wednes|Thurs|Fri|Satur|Sun)day|AM|PM|UTC|GMT|[ECMP][SD]?T|SMS|MMS|ID|SIM|IMEI"
    r"|US|U\.S|Mr|Mrs|Ms|Dr|Jr|Sr|St|Records?|Phone|Number|Account|Investigators?|Agents?"
    r"|Somebody|Someone"
    r"|Time|Standard|Daylight|Microsoft|Samsung|Galaxy|Pixel|Android|iPhone|iOS|Eastern|Central"
    r"|Mountain|Pacific)"
)
_CAPITAL = re.compile(r"(?<![\w.@+-])[^\W\d_a-z][\w'’-]*(?:['’]s)?")
_HANDLE = re.compile(r"(?<![\w.@-])(?=\w*[a-z])(?=[\w.]*[\d_.])\w[\w.]*\w(?![\w-])")  # "ghost88"
_NO_HANDLE = re.compile(
    r"[\d:.,]+(?:[a-z]{1,5})?|[ap]\.m|[a-zA-Z]\.[a-zA-Z]|(?:Mr|Mrs|Ms|Dr|Jr|Sr|St)\..*"
    r"|\w+\.[A-Z]\w*"
)
_DET = (
    r"(?:(?:the|an?|this|that|his|her|their|its|one|another|same|very|own|other|second|new|old"
    r"|personal|work|private|prepaid|main|only|sole|primary|usual|regular|real|actual|current"
    r"|known|listed|particular|unnamed|unknown) )*"
)
_BE = r"(?:is|was|are|were|be|been|being|isn['’]t|wasn['’]t|remained|became|stayed)"
_ADVERBS = (
    r"(?:(?:also|actually|really|in fact|indeed|then|always|once|still|probably|apparently|not"
    r"|never|both|only|simply|just|in reality|at the time|by then|itself|clearly|known to be"
    r"|believed to be|said to be|thought to be|found to be|determined to be|shown to be) )*"
)
_HAS = (
    r"(?:had|has|have|having|call(?:s|ed) (?:him|her|them)sel(?:f|ves)|got|gets|own(?:s|ed|ing)?"
    r"|held|holds?|holding|us(?:e|es|ed|ing)"
    r"|kept|keeps?"
    r"|carr(?:y|ies|ied|ying)|possess(?:es|ed|ing)?|operat(?:e|es|ed|ing)|controll?(?:s|ed|ing)?"
    r"|went by|goes by|going by|go by|answers? to|answered to|known as|aka|a/k/a|a\.k\.a\.?|alias"
    r"|maintain(?:s|ed|ing)?|manag(?:es|ed|ing)|r[au]n|runs|running|behind|bought|purchased"
    r"|opened|created|registered|set up|acquired|obtained|activated|subscribed to|logged into"
    r"|signed up for|signed into|switched to|changed to)"
)
_OF = (
    r"(?:(?:owned|held|used|operated|controlled|kept|carried|possessed|maintained|managed|run"
    r"|bought|purchased|opened|created|registered|activated|subscribed|set up) by"
    r"|(?:registered|assigned|subscribed|linked|tied|attributed|attributable|connected|traced"
    r"|issued"
    r"|belong(?:s|ed|ing)?|allocated|leased|sold|billed|matched|credited|associated|known)"
    r" (?:to|with|as|under)|in the names? of|under the names? (?:of )?|in the possession of"
    r"|listed (?:to|under|for)|for whom|known as|aka|a/k/a|a\.k\.a\.?|alias)"
)


_LINK_TO = re.compile(rf"\b(?:{_OF})\b", re.I)
_IS = re.compile(rf"\b{_BE} {_ADVERBS}{_DET}", re.I)
# a phone's own contact list says what a number is saved as, which claim_saved.py reads
_SAVES = re.compile(
    r"\b(?:saved|saves|stored|stores|labell?ed|nicknamed|address book|contacts?(?! number)"
    r"|under (?:the|two|three) names?|display names?)\b",
    re.I,
)
_KEEPS_IT = re.compile(  # "QUILL's phone", "QUILL saved"
    r"['’]s? (?:\w+ )?(?:phone|device|tablet|contacts|contact list|address book|handset|ipad"
    r"|iphone|list)\b"
    r"|,? (?:had |has |have |having |also |then )*(?:saved|saves|stored|stores|labell?ed|nicknamed"
    r"|kept|keeps)\b",
    re.I,
)
_A_PHONE = re.compile(
    r"(?:cell ?|mobile |smart|i)?phones?|devices?|handsets?|tablets?|ipads?", re.I
)
_ANOTHER = (  # a number of somebody's that is not the one the files hold
    r"(?:second|third|other|another|new|old|newer|older|burner|work|personal|prepaid|private|secret"
    r"|former|previous|spare|backup|alternate|different|extra|additional|real|actual)"
)
_BREAK = re.compile(  # where a clause that says something of its own opens or ends
    r"[.!?;](?=\s|$)|[,(]? ?\b(?=(?:which|who|whose|where)\b)"
    rf"|(?:(?<=number)|(?<=account)|(?<=phone)|(?<=line)|(?<=handle)|(?<=\d)),? "
    r"(?=that (?:is|was|were|had|has|comes|came|goes|went|belong\w*|[A-Z][\w ]* (?:had|has|used"
    r"|own\w*"
    r"|held|kept))\b)|,? \b(?:and|but|while)\b "
    rf"(?={_ADVERBS}(?:{_BE}|{_HAS}|(?:can|could|may|might|must|would|will|comes?|came|goes|went"
    r"|answers?|lists?|\w{3,}ed|ties|tied|links?|leads?|led|traces|stood|stands|shows?)) )"
    r"|[()]|, "
)
_STOP = re.compile(
    r"(?<!\bMr)(?<!\bMs)(?<!\bDr)(?<!\bMrs)(?<!\b[A-Z])(?<!\.[mM])(?<!\.e)[.!?;](?:\s+|$)"
)
_A_NUMBER_OF = re.compile(rf",? ?\(?{_DET}{_THING} (?:(?:of|for|that|which) )?(?:the )?", re.I)
_ENDS_ASIDE = re.compile(  # "+1646..., QUILL's number", "+1646..., QUILL, sent"
    rf"(?:['’]s?|(?<=['’]s))(?: {_DET}{_THING}\b|[,.)]|$)|[,.)]|$", re.I
)
_THAT_IS = re.compile(
    r",? ?\(?(?:(?:that is|i\.e\.|ie|namely|viz\.?|meaning|(?:and )?(?:so|thus|hence"
    r"|therefore)),?|[-–—/=:]+) ?(?:the )?",
    re.I,
)
_OPENS = re.compile(r"(?:which|who|whose|that|where)\b", re.I)
_NEXT_TO = re.compile(  # what may stand between a person and the number a claim gives for them
    rf"(?:['’]s?)?,? ?\(?(?:{_DET}(?:{_THING})(?: of)?,? ?\(?){{0,2}}"
    rf"(?:(?:at|aka|a/k/a|alias|known as) {_DET}(?:(?:{_THING}),? )?)?"
    rf"|(?:,? \(?using|, (?:with|on)) {_DET}(?:(?:{_THING}),? )?",
    re.I,
)
_NO_NAME = re.compile(rf"{_PRONOUN}|{_WHO_WORD}", re.I)
_ROLE = re.compile(rf"(?!defend|suspect|subject|victim|witness|accused|co-?d){_WHO_WORD}", re.I)
_ONLY_HE = re.compile(_PRONOUN, re.I)
_UNDER_A_WORD = (  # "saved to the burglar", "the burglar's number was saved"
    re.compile(
        r"\b(?:to|as|under|for|named|called|labell?ed|nicknamed) (?:(?:the|an?|his|her|their) )?"
        r"(?:\w+ )?(?P<who>[a-z][\w-]*)(?=['’]s? (?:name|number)|[,.;)]|$| (?:in|on|at|by|with)\b)",
        re.I,
    ),
    re.compile(
        rf"\b(?P<who>[a-z][\w-]*)(?:['’]s|(?<=s)['’]) (?:{_DET})(?:number|account|handle|contact"
        r"|line|name|e-?mail)s?\b",
        re.I,
    ),
    re.compile(
        r"\b(?P<who>[a-z][\w-]*) (?:(?:was|is|were|are|had been|has been) )(?:\w+ly )?"
        r"(?:saved|stored|labell?ed|listed|kept|nicknamed|entered)\b",
        re.I,
    ),
    re.compile(
        r"\b(?:contacts?|entry|entries) (?:for|of) (?:\w+ ){0,2}?(?P<who>[a-z][\w-]*)(?= (?:has|had"
        r"|holds?|held|gives?|gave|lists?|shows?|is|was|with|at)\b|[,.;)])",
        re.I,
    ),  # fmt: skip
)
_NOBODY_NAMED = re.compile(r"(?:some(?:one|body)|who|whom|whose|person|people|individual)", re.I)
# "The user writing from an iPad was QUILL" says who wrote
_WHO_WROTE = re.compile(
    rf"\W*(?:the|that) (?:user|person|one|man|woman|individual|side|party) (?:who |that )?"
    rf"(?:{_ACT.pattern})(?!.*\b(?:numbers?|accounts?|handles?|lines?|sims?)\b"
    r"|.*\b(?:from|using|on|with|of) (?:\w+ )*phones?\b)",
    re.I,
)
_SAID_THAT = re.compile(  # "told her that her number was": the words of a message
    r"\b(?:told|said|says?|wrote|writes?|texted|messaged|replied|answered|informed|notified|asked"
    r"|explained|confirmed|mentioned|(?:text|message|reply)s?)\b[^.;!?]*?(?<!\band) (?:that|if"
    r"|whether)"
    r"(?= )(?! (?:is|was|are|were|has|had|have|belong\w*|comes|came|goes|went|can|could|may"
    r"|might|he"
    r" used|she used|ends|ended)\b)[^.;!?]*",
    re.I,
)


class Link(NamedTuple):
    """Words that say whose something is: where they stand, and what an expert's tie can carry."""

    start: int
    end: int
    who: tuple[str, ...] = ()
    what: str = ""  # the number or the account they give, or "" for a phone the claim only names
    tie: bool = False  # said beside an act: an expert's tie of the two carries it
    saved: bool = False  # a number kept under a name, which the phone's own contact entry says


class Whose:
    """One claim's text, its quotes blanked, read for what it says of whose a thing is."""

    def __init__(self, search: RecordSearch, text: str) -> None:
        self.search, self.text = search, text
        self.even = even = _NOT_ONE.sub(lambda m: re.sub(r"\S", "~", m[0]), text)
        accounts = {a.identifier.casefold() for a in search.names.account_names.values()}
        phones = {n.removeprefix("the ") for x in search._phone_called.values() for n in x}
        names = {_fold(w) for full, also in person_names(search.conn).values()
                 for n in (full, *also) for w in n.split()}  # fmt: skip
        whole = {_fold(n) for full, also in person_names(search.conn).values()
                 for n in (full, *also, *full.split())}  # fmt: skip
        nobody = {w for n in phones for w in n.split()} - names  # the "KYOCERA", "PREPAID"
        nobody |= {w for a in search.names.account_names.values() for w in _fold(a.app).split()}
        self.ids = [m.span() for m in re.finditer(rf"{_NUMBER}|{_ENDING}", even)]
        self.people: list[tuple[int, int]] = []
        self.named = [(a, b) for a, b, _ in search.named_in(text)]
        for a, b in self.named:
            word = re.sub(r"['’]s$", "", text[a:b])
            b = a + len(word)
            if _in((a, b), self.ids) or re.search(rf"\b{_THING}\b", word, re.I):
                continue
            called = _fold(word).removeprefix("the ")
            if (
                called in phones
                and called not in whole
                or called in nobody
                or (_NOBODY.fullmatch(word))
            ):
                continue  # what the case calls a phone is no person
            if re.fullmatch(r"[A-Z]+[- ]?\d{1,2}", word):
                self.people.append((a, b))  # "SUBJECT-2"
            elif re.search(r"[\d_@]|\w\.\w", word) or (
                word.casefold() in accounts and re.search(rf"\b{_THING} $", even[:a], re.I)
            ):
                self.ids.append((a, b))
            elif word[0].isupper() or " " in word or re.match(r"['’]s\b", text[b:]):
                self.people.append((a, b))  # a name such as "Two" is no number in small letters
        self.ids += [
            m.span() for m in _HANDLE.finditer(even)
            if not _in(m.span(), self.ids)
            and re.search(r"[\d_.]", m[0])
            and not _NO_HANDLE.fullmatch(m[0])
        ]  # fmt: skip
        self.things = self.ids + [
            m.span()
            for m in re.finditer(rf"\b{_THING}\b|\b{_APP}(?= {_BE}\b)", even, re.I)
            if not _in(m.span(), self.ids)
        ]
        for m in _CAPITAL.finditer(even):
            if _in(m.span(), self.ids) or _in(m.span(), self.people):
                continue
            bare = re.sub(r"['’]s$", "", m[0])
            if bare.casefold() in nobody or re.fullmatch(_THING, bare, re.I):
                continue
            if re.search(r"\b(?:user ?name|handle|screen ?name) $", even[: m.start()], re.I):
                self.ids.append(m.span())
                continue
            first = not even[: m.start()].strip() or re.search(r"[.;:!?]\s*$", even[: m.start()])
            if (
                not _NOBODY.fullmatch(bare)
                and not (first and not re.search(r"['’]s$|^[A-Z]{3,}", m[0]))
                and (m[0] != bare or not re.match(rf" {_THING}\b", even[m.end() :], re.I))
            ):
                self.people.append((m.start(), m.end()))
        self.people = [  # "the QUILL PHONE" is what a report calls a phone
            x
            for x in self.people
            if not re.match(r" (?:PHONE|TABLET|DEVICE|IPHONE)\b", even[x[1] :])
        ]
        for rx in (_PRONOUN, _WHO_WORD):
            self.people += [m.span() for m in re.finditer(rf"\b{rx}\b", even, re.I)]
        self.people = [  # with its title: "Ms. Quill"
            (a - len(m[0]) if (m := re.search(r"\b(?:Mrs?|Ms|Dr)~ $", even[:a])) else a, b)
            for a, b in self.people
        ]
        for spans in (self.ids, self.things, self.people):
            spans.sort()

    def links(self) -> Iterator[Link]:
        yield from self._is()
        yield from self._clauses()
        yield from self._beside()

    def _at(self, spans: list[tuple[int, int]], i: int) -> tuple[int, int] | None:
        return next((x for x in spans if x[0] == i), None)

    def _clause(self, i: int) -> tuple[int, int]:
        ends = [
            m.span()
            for m in _BREAK.finditer(self.even)
            if not re.search(r"[,()]", m[0]) and not _OPENS.match(self.even, m.end())
        ]
        lo = max((b for _, b in ends if b <= i), default=0)
        return lo, min((a for a, _ in ends if a >= i), default=len(self.even))

    def _is(self) -> Iterator[Link]:
        """ "The number was Toby's", "Toby is the user of ghost88", "the person behind it was"."""
        t = self.even
        for m in _IS.finditer(t):
            if _in((m.start(), m.start() + 2), self.named):
                continue  # the "Is" of "This Is DFIR"
            lo, hi = self._clause(m.start())
            whole = self._sentence(m.start())  # "+1646... texted him, and was Toby's"
            before = t[lo : m.start()]
            has_thing = any(whole <= a < m.start() for a, _ in self.things)
            said = m[0].split()
            own = bool(re.match(r"(?:hers|theirs|his|mine|yours)\b", t[m.end() :], re.I)) or (
                said[-1].casefold() == "his" and bool(re.match(r"\W*(?:$|[,.;)])", t[m.end() :]))
            )
            whose = re.search(r"\b(?:his|her|their) (?:\w+ )*$", m[0], re.I)
            who = self._at(self.people, m.end())
            what = self._at(self.things, m.end())
            tie = self._of_an_aside(m.start(), what)
            if own:
                if has_thing or self._it(before, whole):
                    yield Link(m.start(), m.end() + 1)
            elif who:
                after = t[who[1] :]
                of = t[who[1] - 2 : who[1]] in ("'s", "’s") or re.match(r"['’]s?(?!\w)", after)
                after = re.sub(r"^['’]s?", "", after)
                if re.search(r"(?:^|\W)it $", before, re.I) and re.match(
                    rf" (?:who|that) (?:\w+ )?(?:{_ACT.pattern})", after, re.I
                ):
                    continue  # "it was QUILL who placed the call"
                thing = re.match(rf" {_DET}(?:{_ANOTHER} )?{_THING}\b", after, re.I)
                if (
                    of
                    and not thing
                    and re.match(r" (?!(?:on|in|at|from|by|and|as|for|to)\b)\w", after)
                ):
                    continue  # "was QUILL's brother"
                if not of and _WHO_WROTE.match(before) and not self.ids_in(lo, m.start()):
                    continue
                if of and thing or has_thing or of and self._it(before, whole):
                    yield Link(m.start(), who[1] + (thing.end() if of and thing else 0))
            elif what and (whose or self._someone(lo, m.start(), what[1], hi)):
                if whose or tie or not _ACT.search(before):
                    yield tie or Link(m.start(), what[1])
            elif re.match(r"\d{4}\b(?!-)(?=\W*$|[,.;])", t[m.end() :]) and not has_thing:
                if any(a == lo for a, _ in self.people) and len(before.split()) == 1:
                    yield Link(m.start(), m.end() + 4)  # "QUILL was 0133"

    def _it(self, before: str, whole: int) -> bool:
        """Whether "it" or "that" is the number or the account of the sentence before."""
        last = max((m.start() for m in _STOP.finditer(self.even[: max(0, whole - 2)])), default=0)
        return bool(re.fullmatch(r"\W*(?:it|that|this|which) ", before, re.I)) and any(
            last <= a < whole for a, _ in self.things
        )

    def _of_an_aside(self, i: int, what: tuple[int, int] | None) -> Link | None:
        """ "QUILL, whose number is ..., texted": said beside an act, so a tie carries it."""
        if what not in self.ids or not re.search(r"\bwhose [^,;.]*$", self.even[:i]):
            return None
        lo, hi = self._clause(i)
        people = [x for x in self.people if x[1] <= i and not _NO_NAME.fullmatch(self._word(x))]
        if not people or not _ACT.search(self.even[lo:hi]):
            return None
        return Link(i, what[1], (self._word(people[-1]),), self._word(what), tie=True)

    def _word(self, x: tuple[int, int]) -> str:
        return self.text[slice(*x)]

    def _sentence(self, i: int) -> int:
        return max((m.end() for m in _STOP.finditer(self.even[:i])), default=0)

    def ids_in(self, lo: int, hi: int) -> bool:
        return any(lo <= a < hi for a, _ in self.ids)

    def _someone(self, lo: int, at: int, then: int, hi: int) -> bool:
        return any(lo <= a < at or then <= a < hi for a, _ in self.people)

    def _clauses(self) -> Iterator[Link]:
        """A clause in which a person and a thing meet and nothing is sent, received or said."""
        t, cuts = self.even, [0]
        for m in _BREAK.finditer(t):
            cuts.append(m.end())
        cuts.append(len(t))
        for a, b in pairwise(cuts):
            lo, hi = self._clause(a)
            own = bool(_OPENS.match(t, a)) or bool(re.search(r"(?:and|but|while) $", t[:a]))
            if not own:
                # an aside belongs to the clause around it
                a, b = lo, hi
            said = t[a:b]
            if _ACT.search(said):
                continue
            if _SAVES.search(said):
                yield from self._saved(a, b)
                continue
            whole = self._sentence(a)
            people = [x for x in self.people if a <= x[0] < b and not _OPENS.match(t, x[0])]
            things = [x for x in self.things if a <= x[0] < b]
            if re.match(r"whose\b", t[a:]) and re.search(r"\bcontact\b[^.;]{0,60}$", t[whole:a]):
                continue  # "the contact Noor, whose number": what the phone saved
            if own and (not people or not things):
                # "QUILL, whose number is", "the number, which comes back to": who or what it is of
                if re.match(r"wh(?:o|ose)\b", t[a:], re.I) or not _OPENS.match(t, a):
                    people = people or self._last(self.people, whole, a)
                things = things or self._last(self.things, whole, a)
                if people and things and people[0][0] < a and things[0][0] < a:
                    continue
            pair = min(
                (
                    (x, y)
                    for x in people
                    for y in things
                    if not _in(x, [y]) and not re.fullmatch(r"(?:['’]s?)? ", t[x[1] : y[0]] or "-")
                ),
                key=lambda xy: abs(xy[0][0] - xy[1][0]),
                default=None,
            )
            if not pair:
                continue
            (who, what) = pair
            first, second = sorted(pair)
            ids = [x for x in self.ids if a <= x[0] < b]
            tie = own and bool(_OPENS.match(t, a)) and bool(ids or self._tie_can_say(what))
            yield Link(
                max(first[1], min(a, second[0])),
                second[1],
                (self._word(who),),
                self._word(ids[0]) if ids else self._word(what) if what in self.ids else "",
                tie=tie and bool(_ACT.search(t[lo:hi])),
            )

    def _saved(self, a: int, b: int) -> Iterator[Link]:
        """Whose name a number is said to be kept under. Whose phone keeps it is another thing."""
        t = self.even
        who = [
            x
            for x in self.people
            if a <= x[0] < b
            and not _KEEPS_IT.match(t, x[1])
            and not re.search(r"\b(?:phone|device|tablet|contacts|list) of $", t[: x[0]])
            and not (_NOBODY_NAMED.fullmatch(t[slice(*x)]) or _ONLY_HE.fullmatch(t[slice(*x)]))
        ]
        for m in (m for rx in _UNDER_A_WORD for m in rx.finditer(t, a, b)):
            named = _in(m.span("who"), who) or m["who"].casefold() in _PLAIN
            if not named and not _KEEPS_IT.match(t, m.end("who")):
                who.append(m.span("who"))
        who.sort()
        what = [x for x in self.ids if a <= x[0] < b]
        things = what or [
            x for x in self.things if a <= x[0] < b and not _A_PHONE.match(t[slice(*x)])
        ]
        if who and things:
            yield Link(
                min(who[0][0], things[0][0]),
                max(who[-1][1], things[-1][1]),
                tuple(self._word(x) for x in who),
                self._word(what[0]) if what else "",
                saved=True,
            )

    def _last(self, spans: list[tuple[int, int]], lo: int, hi: int) -> list[tuple[int, int]]:
        return [x for x in spans if lo <= x[0] < hi][-1:]

    def _beside(self) -> Iterator[Link]:
        """Beside an act: "QUILL, using the number ..., texted", "from ..., QUILL's number"."""
        for who in self.people:
            name = self._word(who)
            if _NO_NAME.fullmatch(name):
                if _ROLE.fullmatch(name):
                    continue  # "the buyer at the number ...": the other side, whoever that is
                named = [x for x in self.people if x[1] <= who[0]
                         and not _NO_NAME.fullmatch(self._word(x))]  # fmt: skip
                if _NOBODY_NAMED.fullmatch(name) and not (
                    named and re.match(r"wh", name, re.I) and who[0] - named[-1][1] < 3
                ):
                    continue  # "someone using the number" is not said to be anybody
                later = [x for x in self.people if x[0] >= who[1]
                         and not _NO_NAME.fullmatch(self._word(x))]  # fmt: skip
                name = self._word((named[-1:] or later[:1] or [who])[0])
            yield from self._another(who)
            yield from self._next_to(who, name)
            yield from self._has(who, name)
            yield from self._of(who, name)

    def _another(self, who: tuple[int, int]) -> Iterator[Link]:
        """ "QUILL's second number", "her burner", "a number in QUILL's name": of no record."""
        t = self.even
        owns = r"(?:(?:(?<=['’]s)|['’]s?)|(?<=\bhis)|(?<=\bher)|(?<=\btheir)) (?:\w+ )?"
        if m := re.compile(
            rf"{owns}(?:{_ANOTHER} {_THING}|burners?)\b", re.I
        ).match(t, who[1]):  # fmt: skip
            yield Link(who[0], m.end())
        if m := re.search(rf"\b{_ANOTHER} {_THING} (?:of|for) {_DET}$", t[: who[0]], re.I):
            yield Link(m.start(), who[1])
        if (m := re.search(r"\bus(?:ed|es|ing) $", t[: who[0]], re.I)) and (
            of := re.compile(rf"(?:['’]s?|(?<=['’]s)) (?:own )?{_THING}\b", re.I).match(t, who[1])
        ):
            yield Link(m.start(), of.end())  # "was using QUILL's number"
        if re.match(r"(?:['’]s|(?<=['’]s))[,)]", t[who[1] :]) and (
            m := re.search(rf"\b{_THING}, {_DET}$", t[: who[0]], re.I)
        ):
            yield Link(m.start(), who[1])  # "the number, QUILL's, sent a text"
        if (m := re.compile(rf"(?:['’]s?)? (?:{_DET})names?\b", re.I).match(t, who[1])) and (
            re.search(
                rf"\b(?:{_THING}|{_NUMBER}|{_ENDING}),? (?:\w+ )?(?:in|under) $", t[: who[0]], re.I
            )
        ):  # fmt: skip
            yield Link(who[0], m.end())

    def _next_to(self, who: tuple[int, int], name: str) -> Iterator[Link]:
        t = self.even
        for what in self.ids:
            a, b = (who, what) if who < what else (what, who)
            gap = t[a[1] : b[0]]
            if len(gap) > 70 or not gap or gap == " " and who > what:
                continue
            if who < what:
                near = bool(_NEXT_TO.fullmatch(gap) or _THAT_IS.fullmatch(gap))
            else:
                near = bool(
                    _THAT_IS.fullmatch(gap)
                    or _A_NUMBER_OF.fullmatch(gap)
                    or re.fullmatch(rf",? ?\(?{_DET}", gap, re.I)
                    and ("(" in gap or _ENDS_ASIDE.match(t, who[1]))
                )
            if re.fullmatch(rf" {_THING}[ ,(]+", gap, re.I) and not _NO_NAME.fullmatch(
                self._word(who)
            ):
                near = False  # "the PREPAID number +1646..."
            if who < what and re.search(
                r"\bcontact\b[^.;]{0,60}\bin (?:the )?$", t[: who[0]], re.I
            ):
                near = False  # "the contact stored in QUILL's phone, a number ending in 0163"
            in_a_list = gap == ", " and re.match(r",? (?:and|or)\b", t[b[1] :])
            if near and not in_a_list:
                yield Link(a[0], b[1], (name,), self._word(what), tie=True)

    def _has(self, who: tuple[int, int], name: str) -> Iterator[Link]:
        """ "QUILL, who had the number", and "the number that QUILL had"."""
        t = self.even
        m = re.compile(
            rf"(?:[ ,(]|\b(?:who|that|had|was|is)\b|{_ADVERBS})*?\b(?P<has>{_HAS})\b", re.I
        ).match(t, who[1])  # fmt: skip
        if not m:
            return
        d = re.compile(rf" {_DET}(?:{_APP} )?", re.I).match(t, m.end())
        what = next((x for x in self.things if d and x[0] == d.end()), None)
        if what and re.search(r"\b(?:his|her|their) (?:own )?$", d[0] if d else "", re.I):
            return  # whoever it is used "her phone": no number, and nobody else
        if not what:
            b = re.search(rf"(?:^|\W)(?:that |which |,)* ?{_DET}$", t[: who[0]], re.I)
            what = next((x for x in self.things if b and x[1] == b.start() + 0), None)
            what = what or next((x for x in self.things if 0 < who[0] - x[1] < 8 and re.fullmatch(
                r",? (?:that |which )?", t[x[1] : who[0]])), None)  # fmt: skip
        if not what or re.match(r"(?:got|gets?)$", m["has"], re.I) and not self._given(what):
            return
        if re.match(r"us", m["has"], re.I) and re.fullmatch(r" an? ", d[0] if d else ""):
            return  # "using an account on Twitter" says of no account whose it is
        no_tie = re.match(r"(?:operat|control|manag|r[au]n|regist|creat|open)", m["has"], re.I)
        yield Link(min(what[0], m.start("has")), max(m.end(), what[1]), (name,), self._given(what),
                   tie=not no_tie and self._tie_can_say(what))  # fmt: skip

    def _of(self, who: tuple[int, int], name: str) -> Iterator[Link]:
        """ "The number registered to QUILL", "an account owned by QUILL"."""
        t = self.even
        for m in _LINK_TO.finditer(t, max(0, who[0] - 60), who[0]):
            if not re.fullmatch(rf" {_DET}", t[m.end() : who[0]] or "-", re.I):
                continue
            whole = self._sentence(m.start())
            if self._it(t[whole : m.start()], whole):
                whole = 0
            what = next(iter(self._last(self.things, whole, m.start())), None)
            if not what or len(re.findall(r"\w+", t[what[1] : m.start()])) > 4:
                continue
            used = re.match(r"(?:used by|belonging to)", m[0], re.I)  # claim_answer.py reads these
            given = self._given(what) or ("" if what not in self.ids else self._word(what))
            yield Link(m.start(), who[1], (name,), given, tie=bool(used) or self._tie_can_say(what))

    def _tie_can_say(self, what: tuple[int, int]) -> bool:
        """An expert ties an account or a phone. "A number QUILL had" gives neither."""
        return bool(
            self._given(what) or re.search(r"(?:phone|device|item \d+)$", self._word(what), re.I)
        )

    def _given(self, what: tuple[int, int]) -> str:
        """The number or the account that stands at a word for one, right after it, or before it
        ("646-555-0122, a number used by ...")."""
        t = self.even
        for x in self.ids:
            if x == what or re.fullmatch(r",? ?\(?", t[what[1] : x[0]] or "-"):
                return self._word(x)
        before = self._last(self.ids, 0, what[0])
        near = before and re.fullmatch(rf", {_DET}", t[before[0][1] : what[0]], re.I)
        return self._word(before[0]) if near else ""

    # ------------------------------------------------------------------ what an expert tied

    def tied(self, link: Link, devices: Iterable[str | None]) -> tuple[bool, bool]:
        """Whether an expert tied what a link gives to the person it names, and whether to
        somebody else."""
        who = {_plain(x) for x in link.who} - {""}
        search = self.search
        if not link.what:
            users = [search.users_of(d) for d in devices]
            return (
                bool(users) and all(_is_one(who, u) for u in users),
                bool(users) and all(u and not _is_one(who, u) for u in users),
            )
        digits = re.sub(r"\D", "", link.what)[-10:]
        said = link.what.casefold().lstrip("@")
        mine = other = False
        for aid, acc in search.names.account_names.items():
            if not (
                (len(digits) >= 4 and search.holds_number(aid, digits))
                or said == acc.identifier.casefold().lstrip("@")
                or said in {n.casefold() for n in search.shown_as(aid)}
            ):
                continue
            names = search.names_of(aid)
            if acc.own:
                names = [*names, *search.users_of(search._home.get(aid))]
            mine |= _is_one(who, names)
            other |= bool(names) and not _is_one(who, names)
        return mine, other


def _in(span: tuple[int, int], spans: Iterable[tuple[int, int]]) -> bool:
    return any(a < span[1] and span[0] < b for a, b in spans)


def _fold(s: str) -> str:
    return " ".join(s.casefold().split())


def _plain(name: str) -> str:
    return " ".join(re.sub(r"^(?:Mrs?|Ms|Dr)~ |['’]s?$", "", name).casefold().split())


def _is_one(who: set[str], names: Iterable[str]) -> bool:
    return any(_plain(n) in who for n in names)


_A_SOURCE = re.compile(
    r"\b(?:records?|reports?|logs?|extractions?|files?|investigat\w+|agents?|police|officers?"
    r"|detectives?|analy\w+|affiants?|affidavit|carriers?|provider|government|evidence|subpoena\w*"
    r"|returns?|data|review)\b",
    re.I,
)


def _evened(claim: str) -> str:
    """The stops of "10 p.m." and "Ms. Quill" blanked, so that they end no sentence."""
    claim = re.sub(r"\b(Mr|Mrs|Ms|Dr|Jr|Sr|St)\.(?= )", r"\1~", claim)
    return re.sub(
        r"\b([ap])\.( ?m)\b\.?(?=[,;]? )", lambda m: m[0].replace(".", "~"), claim, flags=re.I
    )


def unsaid(claim: str, spoken: Iterable[tuple[int, int]]) -> str:
    """The claim, its quotes blanked, with what a message is said to hold blanked too. What the
    records, a report or an agent is said to say is the claim's own."""
    claim = _evened(claim)
    for a, b in (*spoken, *(m.span() for m in _SAID_THAT.finditer(claim))):
        opens = claim[max((m.end() for m in re.finditer(r"[.;!?] ", claim[:a])), default=0) : a]
        said = re.search(r"\b(?:that|if|whether) ", claim[a:b])
        if said and not _ACT.search(opens):
            opens, a = opens + claim[a : a + said.start()], a + said.end()
        if _ACT.search(opens) and not _A_SOURCE.search(opens):
            claim = claim[:a] + re.sub(r"[^\s.;]", "~", claim[a:b]) + claim[b:]
    return claim


def problem(check: AnswerCheck, claim: str, p: Part, at: int, end: int) -> str:
    """Why a part that is not open must be, or "". The part stands in the claim from
    `at` to `end`."""
    read = check.whose(claim)
    rows = [r for c in p.records if (r := check.search.row(c.id))]
    for link in read.links():
        if not (link.start < end and at < link.end):
            continue
        about = claim[read._sentence(link.start) : link.end]
        if (link.saved or _SAVES.search(about)) and _entry(check, p, link):
            continue  # "the contact Vera Quill has the number": what the entry itself holds
        if link.tie:
            mine, other = read.tied(link, [r.device_id for r in rows])
            if mine or p.finding == "confirm" or other and p.finding == "differs":
                continue
        # where another part has the link and is open, no decision on this one says whose it is
        beside = [x.finding for x in check.parts if x is not p and _meets(check, claim, x, link)]
        if "open" in beside and (link.tie or p.finding == "shown"):
            continue
        if "confirm" in beside and link.tie:
            continue
        said = " ".join(claim[link.start : link.end].split())
        if link.saved:
            return (
                f"{said[:80]!r} says what name a number is saved under, and no contact entry cited"
                " here holds that number under that name: cite the entry that does, or put it alone"
                " in a part of its own, open"
            )
        return (
            f"{said[:80]!r} says whose a number, an account or a phone is, or who used it, and no"
            " record holds that: put it alone in a part of its own, open; what was sent, received"
            " or called can stay as it is"
        )
    return ""


def _entry(check: AnswerCheck, p: Part, link: Link) -> bool:
    """Whether a contact entry that a part cites holds the number a link gives under its name; for
    a part that differs, whether one holds either of them."""
    digits = re.sub(r"\D", "", link.what)[-10:]
    for c in p.records:
        for name, ident in check.conn.execute(
            "SELECT name, identifier FROM contacts WHERE id = ?", (c.id,)
        ):
            held = re.sub(r"\D", "", ident or "")
            number = not link.what or (
                held.endswith(digits)
                if digits
                else _fold(link.what).lstrip("@") in _fold(ident or "")
            )
            under = set(_fold(name or "").split())
            named = all(set(_plain(x).split()) <= under for x in link.who)
            if number and named or p.finding == "differs" and (named or link.what and number):
                return True
    return False


def _meets(check: AnswerCheck, claim: str, p: Part, link: Link) -> bool:
    at, end = check._span(claim, p)
    return at < link.end and link.start < end
