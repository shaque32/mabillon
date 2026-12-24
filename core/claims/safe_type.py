"""A proposed claim that rests on something outside the phone's records never keeps a type that
code checks alone may settle.

Communication, timing and count claims are the ones deterministic checks can mark SUPPORTED with
no reviewer (core/audit/rules.py, rule 3c'). The model types its own proposals, and the re-test of
2026-12-24 found 5-6% of them typed so although they also said something no phone record holds:
"sent half an hour before the assault", a cell tower or a place, who saved a contact as whom, what
a message agreed to. Here code reads the claim's words against closed lists and moves such a claim
to a type only a person can settle: event, content meaning, identity or role.

It moves claims one way only. A claim of any other type is returned as it is, and nothing here can
give a claim one of the three types. The claim's words are never changed, the model's raw answer
stays in model_calls, and core/claims/propose.py writes every move in its audit-log entry with the
words that caused it.

The cost is real: a claim moved here can no longer be SUPPORTED by checks alone, and an event
claim cannot carry a message count check. When in doubt it moves the claim. Only words outside
quote marks are read: what a message says is the message's, not the claim's.
"""

from __future__ import annotations

import re

from core.audit.invariants import CODE_SUPPORT_TYPES
from core.claims import guard
from core.contracts import ClaimType

TYPE_RULES_VERSION = "1.0.0"


def _w(words: str) -> frozenset[str]:
    return frozenset(words.split())


_RECORDS = guard.RECORD_WORDS
_SPOKEN = re.compile(
    r"\b(?:spoke|spoken|talked|speaking|talking)\s+(?:by|on|over)\s+(?:the\s+)?(?:tele)?phone\b",
    re.I,
)
# The same words can name something off the phone ("before the search", "after the exchange"), so
# beside "before", "after" and the like they do not count.
_NOT_BESIDE_A_TIME = _w(
    "search searches event events response responses exchange exchanges contact contacts times "
    "history note notes"
)
# Words that date a thing by the calendar or the clock alone.
_CALENDAR = _w(
    "january february march april may june july august september october november december jan feb "
    "mar apr jun jul aug sep sept oct nov dec monday tuesday wednesday thursday friday saturday "
    "sunday noon midnight today clocks utc a.m p.m am pm "
    "second seconds minute minutes hour hours day days night nights morning mornings evening "
    "evenings afternoon afternoons week weeks weekend weekends month months year years "
    "period window interval range time date then it now"
)
# Words that may stand before the thing named: they never name it.
_BEFORE_NOUN = _w(
    "a an the this that these those its his her their each every all any some no such same other "
    "another last first second third fourth fifth next previous prior earlier later final initial "
    "early late whole entire full about approximately around roughly nearly almost exactly only at "
    "least more less fewer than one two three four five six seven eight nine ten eleven twelve "
    "dozen several few unanswered missed outgoing incoming quoted work own"
)
_DETERMINERS = _w("a an the this that these those his her their its")
# Where the thing named after "before", "after" or "the night of" ends.
_ENDS = _w(
    "at on in to from of by with for and or but that which who was were is are be been had has "
    "have did does when while where"
)
_WHEN = re.compile(
    r"\b(?:before|after|during|since|until|till|while|when|once|upon|prior\s+to|leading\s+up\s+to"
    r"|as(?=\s+(?:the|he|she|they)\b)|(?<!\bthe\s)following(?=\s+(?:the|his|her|their|an?|[A-Z]))"
    r"|(?:seconds?|minutes?|hours?|days?|nights?|mornings?|evenings?|afternoons?|weeks?|weekends?"
    r"|months?|eve|time|date)\s+(?:of|as|into)"
    r"|(?<=\bthe\s)(?:day|night|morning|afternoon|evening|week|moment|minute|hour)(?=\s+(?-i:[A-Z])))\b",
    re.I,
)
_TOKEN = re.compile(r"[,;:()\u2013\u2014]|[^\s,;:()\u2013\u2014]+")

_PLACE = re.compile(
    r"\b(?:cell(?:ular)?[- ]?(?:site|tower)s?|towers?|csli|gps|geolocation|coverage\s+area"
    r"|sectors?(?=\s+(?:\w+\s+)?(?:of|serv\w+)\b)"
    r"|location\s+(?:data|records?|history|information|services)"
    r"|(?:meters?|metres?|feet|foot|yards?|miles?|kilomet(?:er|re)s?|km|blocks?)\s+(?:of|from|away))\b",
    re.I,
)
# What a message agreed to, asked for or was about is a reading of its words.
_READING = re.compile(
    r"\b(?:agree[ds]?|agreement|arrang(?:e|ed|es|ing|ement)|refus(?:ed|al)|meeting|meant|means"
    r"|meaning|refer(?:s|red|ring)\s+to|coded|discuss(?:ed|ing)?(?!\s+(?:in|above|below)\b)"
    r"|(?:messages?|texts?|calls?|conversations?|spoke|communicated)\s+(?:about|regarding|concerning))\b",
    re.I,
)
# Told in the document's words, not the message's. Beside a quote these only introduce it
# ('warned the DRIVER to "stay off the phone"').
_RETOLD = re.compile(
    r"\b(?:offer(?:s|ed)?|promis(?:e|ed)|threat(?:s|en|ened)?|warnings?|requests?|instructions?)\b"
    r"|\b(?:asked|asks|told|tells|warned|warns|reported|said|says|let|instructed|informed|confirmed"
    r"|claimed|admitted|urged|reminded|invited|texted|wrote|messaged|replied|answered)\b"
    r"(?:\W+[\w'\u2019.@+-]+){0,8}?\W+that\b"
    r"(?!\s+(?:same|night|evening|morning|afternoon|day|week|month|year|period|time|window|date)\b)"
    r"|\b(?:asked|asks|told|tells|warned|warns|instructed|urged|reminded|invited)\b"
    r"(?:\W+[\w'\u2019.@+-]+){0,8}?\W+to\s+(?-i:[a-z]+)\b",
    re.I,
)
# ... unless the retelling runs on before the quoted words ('asked DIAZ to hold "the 6 pieces"')
_RETOLD_THEN_QUOTE = re.compile(
    r"\b(?:asked|asks|told|tells|warned|warns|instructed|urged|reminded|invited)\b"
    r"[^\"\u201c\u201d]*?\bto\s+(?!the\b|an?\b|his\b|her\b)[a-z]+\b[^\"\u201c\u201d]*[\"\u201c]"
)
_WHO = re.compile(
    r"\b(?:(?:is|was|are|were)\s+(?:also\s+)?saved|(?:is|was|are|were)\s+(?:the\s+)?(?:\w+\s+)?users?\s+of|used\s+by|belong(?:s|ed)?\s+to"
    r"|owned\s+by|registered\s+to|subscribed|subscriber|same\s+person|known\s+as"
    r"|the\s+(?:two\s+)?(?:man|men|woman|women)"
    r"|brothers?|sisters?|mother|father|sons?|daughters?|wife|husband|girlfriend|boyfriend|fianc[eé]e?"
    r"|cousins?|uncle|aunt|nephew|niece|roommate)\b"
    r"|['’]s?\s+(?:[A-Za-z]+\s+){0,2}accounts?\b",
    re.I,
)
_SENT_SOMEONE = re.compile(r"\bsent\s+(?:the\s+)?[A-Z][\w-]+\s+to\b")
_ROLE = re.compile(
    r"\b(?:direct(?:s|ed)|suppl(?:y|ies|ied)|supplier|order(?:s|ed)|recruited|worked\s+for"
    r"|on\s+behalf\s+of|in\s+charge)\b",
    re.I,
)
# Acts off the phone, what someone knew or saw, and what an officer did.
_ACT = re.compile(
    r"\b(?:knew|knows|believe[sd]?|aware|intend(?:s|ed)|wanted|read\s+(?:the|his|her|their|it)|saw"
    r"|heard)\b|"
    r"\b(?:paid|payments?|purchas(?:e|es|ed)|bought|sale|sold|deliver(?:y|ed)|stolen|stole|seized"
    r"|seizure|arrest(?:ed)?|met|deleted\s+(?:the|his|her|their|all|any|every)\b)\b"
    r"|\b(?:officers?|affiant|agents?|detectives?|deput(?:y|ies)|examiners?|investigators?|police)"
    r"\s+(?:(?!that\b)\w+\s+)?(?:reviewed|viewed|watched|examined|opened|stopped|searched|extracted"
    r"|interviewed|observed|compared|verified)\b",
    re.I,
)
# What a person said, unless it is a record or a part of the document that says it.
_SAYS = re.compile(r"\baccording\s+to\b", re.I)
_PAPERS = _w("report reports footnote table data extraction database list bill bills exhibit")
_NUMBER_WORD = (
    r"(?:\d[\d,]*|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen"
    r"|fourteen|fifteen|sixteen|seventeen|eighteen|nineteen|twenty|dozen)"
)
_COUNTED = re.compile(
    rf"(?<![\w.:/+()-]){_NUMBER_WORD}(?![\w:/-]|\.\d)((?:\s+[\w'’-]+){{1,5}})", re.I
)


def _bare(text: str) -> str:
    """The claim with its quoted words taken out; a label in quote marks ("TARGET PHONE") stays."""
    return guard._QUOTE.sub(lambda m: m.group(1) if guard._labels_only(m.group(1)) else " , ", text)


def _words(s: str) -> list[str]:
    return [t.strip(".'’\"“”") for t in _TOKEN.findall(s)]


def _names_a_record(words: list[str], among: frozenset[str] = _RECORDS) -> bool:
    return any(w.casefold() in among for w in words)


def _outside_event(bare: str) -> str | None:
    """The words that date the claim by something other than a date, a time or a record ("before
    the assault", "the night of the LOCKER BURGLARY"); None when every such phrase names one."""
    for m in _WHEN.finditer(bare):
        named: list[str] = []
        for t in _words(bare[m.end() :]):
            low = t.casefold()
            if not t or t in ",;:()\u2013\u2014" or low in _ENDS and named:
                break
            if low in _DETERMINERS and any(n.casefold() not in _BEFORE_NOUN for n in named):
                break  # the claim's next part ("After the SEARCH the phone ...")
            named.append(t)
            if len(named) == 7:
                break
        content = [n for n in named if n.casefold() not in _BEFORE_NOUN]
        if not content or content[0].casefold() in _CALENDAR or re.search(r"\d", content[0]):
            continue
        if _names_a_record(content, _RECORDS - _NOT_BESIDE_A_TIME) or content[0].startswith("@"):
            continue
        return " ".join([*m.group(0).split(), *named])
    return None


def is_paper(source: str) -> bool:
    """The source named is a record or a part of the document, not a person."""
    return _names_a_record(_words(source), _RECORDS | _PAPERS)


def _person_says(bare: str) -> str | None:
    for m in _SAYS.finditer(bare):
        source = re.split(r"[,;:(]", bare[m.end() :], maxsplit=1)[0].split()[:8]
        if not is_paper(" ".join(source)):
            return " ".join([*m.group(0).split(), *source[:4]])
    return None


def _counts_something_else(bare: str) -> str | None:
    """What a count claim counts when none of its numbers counts records ("nine wristwatches")."""
    plain = guard._CLOCK.sub(" , ", guard._DATE.sub(" , ", bare))
    plain = re.sub(
        r"\b(?:jan|feb|mar|apr|may|june?|july?|aug|sept?|oct|nov|dec)[a-z]*\.?\s+\d{1,2}(?:,?\s+\d{4})?",
        " , ",
        plain,
        flags=re.I,
    )
    seen = None
    for m in _COUNTED.finditer(plain):
        if _names_a_record(m.group(1).split()):
            return None
        seen = seen or " ".join(m.group(0).split()[:3])
    return seen


def rests_outside(text: str, claim_type: ClaimType | str) -> tuple[ClaimType, str] | None:
    """The type a proposed claim gets instead of the model's, and the claim's own words that say
    something the phone's records do not hold; None when the model's type stays. Only ever for a
    communication, timing or count claim, and only ever to another type."""
    kind = ClaimType(claim_type)
    if kind not in CODE_SUPPORT_TYPES:
        return None
    bare = _bare(text)
    quoted = guard._quote(text)

    def said(m: re.Match[str]) -> str:
        return " ".join(re.sub(r"^['\u2019]s?\s", "", m.group(0)).split())

    if m := _ROLE.search(bare):
        return ClaimType.ROLE, said(m)
    if (m := _SENT_SOMEONE.search(text)) and not _names_a_record(m.group(0).split()[1:]):
        return ClaimType.ROLE, said(m)
    if m := _READING.search(bare) or (None if quoted else _RETOLD.search(bare)):
        return ClaimType.CONTENT_MEANING, said(m)
    if m := _RETOLD_THEN_QUOTE.search(text):
        return ClaimType.CONTENT_MEANING, " ".join(m.group(0)[:-1].split())
    if m := _WHO.search(bare):
        return ClaimType.IDENTITY, said(m)
    if m := _PLACE.search(bare) or _ACT.search(bare):
        return ClaimType.EVENT, said(m)
    if words := _outside_event(bare) or _person_says(bare):
        return ClaimType.EVENT, words
    if kind is ClaimType.COUNT and (words := _counts_something_else(bare)):
        return ClaimType.EVENT, words
    if not (quoted or _names_a_record(_words(bare)) or _SPOKEN.search(bare)):
        return ClaimType.EVENT, " ".join(bare.split()[:6])
    return None
