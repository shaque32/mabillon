"""Whether every word of a claim was used by the rows its checks test (filler 45).

A claim's checks read its parts: who wrote, when, on which app, how many. A part no kept row holds
was dropped without a word, and the checks then decided the claim as if it did not stand there:
"REYES sent (quote) from (646) 555-0177" was supported by a message from another number, "(quote)
was not sent on March 10" contradicted because it was not. So every word outside quotes must be
one of three things:

- a word that changes nothing (`PLAIN`, one closed list);
- a word a kept row used, which the filler gives here as spans (`LocalAssumptionFiller._used`) or
  as what the rows test (`GATED`);
- left over.

A left-over word that turns the claim's truth (a number, a name, a date or time, an app, a denial,
a limit) leaves the claim not tested. Any other keeps the claim for the expert, never for the
checks alone, and if a check then fails the claim is not tested either. No list of forbidden words
decides what is left over: a word nobody thought of is left over too.
"""

from __future__ import annotations

import re
from collections.abc import Collection, Iterable
from dataclasses import dataclass, field

Span = tuple[int, int]

# How the filler opens each reason why a claim whose records it searched is not decided.
NOT_SETTLED = "not tested, because "

# Words that change nothing, whatever rows are kept: what is left of the claim says the same.
PLAIN = frozenset(
    "a an the of on at in by and with for via over through into onto to from as is was were are "
    "be been being has had have having did do does that which who whom whose this these those it "
    "its it's their his her hers them they he she him also then there s "
    # what a record is, and that it is one
    "user users account accounts id identifier handle username name named names party number "
    "numbers phone phones telephone cellular cell mobile device handset line app application "
    "platform service thread chat chats record records recorded log logs logged hold "
    "holds held contain contains contained containing included includes including entry "
    "entries show shows showed shown extraction "
    "displayed using used use uses said stating states stated communication communications "
    "message messages text texts sms mms imessage imessages dm dms contacted".split()
)

# Words a kind of kept row reads, by what the rows test.
GATED = {
    "message": frozenset(
        "wrote write writes writing written sent send sends sending texted texting messaged "
        "messaging told tell tells telling asked ask asks asking say says saying read reads "
        "reading replied responded answered posted typed".split()
    ),
    "call": frozenset(
        "call calls called calling phoned phoning dialed dialled rang placed place places placing "
        "made make".split()
    ),
    "length": frozenset(
        "lasted lasting lasts length duration long answered connected minute minutes second "
        "seconds hour hours spoke spoken speak talked talk".split()
    ),
    "answered": frozenset("answered spoke spoken talked".split()),
    "spoke": frozenset("spoke spoken talked conversed conversation".split()),
    "count": frozenset(
        "exchanged exchange exchanges exchanging exactly least most more fewer less than total "
        "only just conversation times number each other both between".split()
    ),
    "direction": frozenset("received receive receives receiving incoming outgoing".split()),
    "absence": frozenset(
        "no not never any contact communicate communicated kind neither nor each other between "
        "exchanged exchange further history".split()
    ),
    "two": frozenset("between".split()),
    "contact": frozenset(
        "contact contacts list lists listed address book saved save saves saving stored store "
        "stores under e mail email phonebook".split()
    ),
}

_DENIES = frozenset(
    "no not never neither nor none nobody nothing without cannot except unless instead rather "
    "deny denied denies failed refused".split()
)
# A word that turns the claim's truth, read by no list above: left over, it leaves the claim not
# tested. A name, a number and a handle do the same, whatever they are (`left_over`).
_TURNS = frozenset(
    # dates and times
    "january february march april may june july august september october november december jan "
    "feb mar apr jun jul aug sep sept oct nov dec monday tuesday wednesday thursday friday "
    "saturday sunday morning mornings afternoon afternoons evening evenings night nights tonight "
    "overnight noon midnight dawn dusk today yesterday tomorrow day days date dates week weeks "
    "weekend weekends month months year years hour hours minute minutes second seconds early late "
    "mid earlier later same time times am pm a.m p.m before after since until till prior following "
    "during while between approximately about around roughly nearly almost over under past "
    "spring summer fall autumn winter "
    # time zones
    "eastern central mountain pacific standard daylight utc gmt est edt cst cdt mst mdt pst pdt "
    "et ct mt pt zone local "
    # limits and counts
    "only just exactly least most more fewer less than total all every each both next previous "
    "again twice once another other others different several many few couple some any one two "
    "three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen "
    "seventeen eighteen nineteen twenty thirty forty fifty sixty seventy eighty ninety hundred "
    "dozen dozens or either whether messenger".split()
)
# A word that only narrows the claim: "a video call from REYES" is a call from REYES. A check of
# the wider claim that fails is right for this one too, and one that passes leaves this word to
# the expert. Beside a count or an absence it turns the truth instead: "no video calls".
_NARROWS = frozenset(
    "received receive receives receiving incoming outgoing inbound outbound recipient sender "
    "missed answered unanswered declined rejected voicemail voicemails video audio voice spoke "
    "spoken speak talked talk conversation connected first last when".split()
)

_TOKEN_RE = re.compile(
    r"@[\w.-]*\w|\+?\(?\d[\d\s().:,/+-]*\d|\d+"
    r"|[^\W\d_][\w-]*(?:[._]\w+)+"  # "jr.parts.nyc", "a.m"
    r"|[^\W\d_]+(?:['’][^\W\d_]+)*"
)


@dataclass
class Read:
    """What a claim's kept rows read of it."""

    used: list[Span] = field(default_factory=list)  # where the text writes what they hold
    tests: set[str] = field(default_factory=set)  # the kinds of thing they test (`GATED`)
    parties: list[Span] = field(default_factory=list)  # where it writes their parties
    turned: list[str] = field(default_factory=list)  # words the filler found no row reads
    unheld: list[str] = field(default_factory=list)  # quoted names of parties no row holds
    unread: list[str] = field(default_factory=list)  # and quoted words an expert may still carry
    guessed: list[str] = field(default_factory=list)  # "before", where nobody stated the start
    asides: list[str] = field(default_factory=list)  # what the claim adds beside what is tested
    names: list[Span] = field(default_factory=list)  # where it writes a party's name in quotes
    people: list[tuple[str, Span]] = field(default_factory=list)  # and each person it names
    on_fail: list[str] = field(default_factory=list)  # words a check that fails may have misread


@dataclass(frozen=True)
class Left:
    """The words of a claim no kept row used, as written, each once."""

    turns: tuple[str, ...] = ()
    narrows: tuple[str, ...] = ()
    others: tuple[str, ...] = ()
    guessed: tuple[str, ...] = ()
    asides: tuple[str, ...] = ()

    @property
    def denies(self) -> bool:
        """Whether a denial is among them: the rows then test what the claim denies."""
        words = re.findall(r"[\w'’]+", " ".join(self.turns).casefold())
        return any(w in _DENIES or w.endswith(("n't", "n’t")) for w in words)

    def __bool__(self) -> bool:
        return bool(self.turns or self.narrows or self.others or self.asides)


# Nouns that name a party's kind beside it and are part of what is counted elsewhere: "messages with
# a phone number", "no contact on the phone".
NOUNS = frozenset(
    "phone phones telephone cellular cell mobile device handset line number numbers name named "
    "names id identifier username entry entries".split()
)
_NOUN = rf"(?:{'|'.join(sorted(NOUNS | {'user', 'account', 'handle', 'app'}))})"
_NOUN_BEFORE_RE = re.compile(
    rf"\b(?:{_NOUN}\s+)+(?:(?:of|for|displayed|shown|saved|as|ending|in)\s+)*\W*$", re.IGNORECASE
)
_NOUN_AFTER_RE = re.compile(rf"(?:['’]s)?\W{{0,3}}(?:{_NOUN}\b\s*)+", re.IGNORECASE)
_CALL_NOUN_RE = re.compile(
    r"\b(?:tele|cell(?:ular)?\s+|mobile\s+)?phone(?=\s+(?:calls?|conversations?)\b)"
    r"|\b(?:telephone|cellular)(?=\s+calls?\b)",
    re.IGNORECASE,
)
# Plain words that are also an app's name: "a LINE call", "on Messages", "the Phone app". Written as
# one, they turn the claim unless a row is on that app.
_NAMED_APP_RE = re.compile(
    r"\b(?:L(?:INE|ine)|Threads|THREADS|Messages(?=\s+app)|Talk)\b|(?<=[\w,;]\s)(?:Messages|MESSAGES)\b"
    r"|\bthe\s+(?i:phone|messages?|text)\s+app\b|(?i:\bline)(?=\s+(?i:calls?|messages?|chats?|texts?|"
    r"video|voice)\b)|(?i:\b(?:by|via|on|over|through|using|in)\s+)line\b"
)
# "On Chat" (Google Chat calls itself so), "a Chat message"; not "a WhatsApp Chat" (`_on_chat`).
_CHAT_RE = re.compile(
    r"\bC(?:hat|HAT)\b|(?i:\b(?:by|via|on|over|through|using|in)\s+)chat\b(?!\s+\d)"
)
# "sent an SMS": a kind of message, read only by a row on an app that keeps such messages.
_KINDS = frozenset("sms mms imessage imessages dm dms".split())
# Words for the one who got a message, which a sender row never reads.
_GETS = frozenset("received receive receives receiving incoming inbound recipient".split())
# "REYES's messages show (quote)", "in REYES's text records was (quote)": the messages may hold the
# other side's words too.
_LOG = r"(?:logs?|threads?|chats?|history|histories|conversations?|records?)"
_HOLDS_RE = re.compile(
    r"['’]s\s+(?:[\w-]+\s+){0,2}?(?:"
    rf"(?:messages|texts|{_LOG})\s+(?:(?:with|and)\s+[\w-]+\s+)?"
    r"(?:contain\w*|shows?|showed|includes?|included|holds?|held)\b"
    rf"|(?:{_LOG}\s+(?:(?:with|and)\s+[\w-]+\s+)?|(?:messages|texts)\s+(?:with|and)\s+[\w-]+\s+)"
    r"(?:says?|said|reads?|has|had|have|records|recorded|logs|logged|states?|stated)\b)"
    rf"|\bin\s+[\w.-]+['’]s\s+(?:[\w-]+\s+){{0,2}}?(?:messages|texts|{_LOG})\b",
    re.IGNORECASE,
)
# "said (quote) over the phone": spoken, where a row reads typed words. "REYES wrote (quote) on his
# phone" is typed.
_LINE = (
    r"(?:(?:cell|cellular|mobile|land)\s*)*(?:tele)?(?:phone|line)\b"
    r"(?!\s+(?:number|ending|app|text|chat|call|conversation))"
)
_BY_PHONE_RE = re.compile(rf"\b(?:over|on|by|through|via)\s+(?:the\s+)?{_LINE}", re.IGNORECASE)
_ON_A_PHONE_RE = re.compile(
    rf"\b(?:over|on|by|through|via|using)\s+(?:an?|his|her|their)\s+{_LINE}", re.IGNORECASE
)
_TYPED_RE = re.compile(
    r"\b(?:sent|sends?|sending|wrote|writes?|written|texted|messaged|typed|posted|messages?|texts?"
    r"|sms|imessages?|dms?)\b",
    re.IGNORECASE,
)
# A kind of message a row reads only on the apps that keep such: "by text", "a cellular text", "a
# DM", "an app message"
_KIND_RE = re.compile(
    r"\b(?:(?:by|via)\s+(?:an?\s+)?(?:texts?|dms?|app)|(?:cell|cellular|mobile)\s+(?:texts?|"
    r"messages?|line)|(?:app|application)\s+(?:messages?|chats?|texts?))\b(?!\s+messages?\b)",
    re.IGNORECASE,
)
# "and the user said (quote)", "the thread shows (quote)": words that may be the other side's, so a
# sender check that fails may be right about the claim
_OTHER_SPEAKS_RE = re.compile(
    r"\b(?:(?:the|that|this|an?|other)\s+(?:other\s+)?(?:user|contact|person|individual|man|woman|"
    r"side|party|recipient)\s+(?:then\s+|also\s+)?(?:said|says|wrote|told|replied|responded|answered|"
    r"sent|texted|stated)"
    r"|(?:threads?|chats?|logs?|history|conversation|records?)\s+(?:shows?|showed|reads?|says?|said|"
    r"contains?|contained|states?|stated|includes?|included)(?=\W{0,2}\s{2,})"
    r"|['’]s\s+(?:[\w-]+\s+){0,2}?(?:messages|texts)\s+(?:say|said|read|states?|stated))\b",
    re.IGNORECASE,
)
# "REYES answered (quote)": his answer, or what he answered.
_ANSWERED_QUOTE_RE = re.compile(
    r"\b(?:answered|(?:replied|responded|reacted)\s+to)(?=\s{2,})", re.IGNORECASE
)
# What the claim adds beside a day or a person it has already named, which no check reads. A check
# that passes leaves it to the expert; one that fails is right whatever it says.
# "on March 12, 2026, two days after the seizure"
_DAY_ASIDE_RE = re.compile(
    r",\s*(?:the|an?|one|two|three|four|five|six|seven|\d+|(?:a\s+)?few|several)\s+"
    r"(?:days?|weeks?|months?)\s+(?:after|before|following|prior\s+to)\s+"
    r"(?:the|his|her|their|its|an?)\s+[^,.;:\d]{2,60}?(?=\s*(?:[,.;:]|$))",
    re.IGNORECASE,
)
# 'DIAZ, a/k/a "Tito,"': the name by which this person is known
ALIAS_RE = re.compile(
    r"\b(?:a/?k/?a/?|also\s+known\s+as|known\s+as|nicknamed)\s*(?:the\s+)?$", re.IGNORECASE
)
_ALIAS_ASIDE_RE = re.compile(
    r"\b(?:a/?k/?a/?|also\s+known\s+as|known\s+as|nicknamed)(?=\W)"
    r"(?:\s+[A-Z][\w'’-]*){0,3}"
)
# "Target Subject DIAZ", "the defendant, DIAZ,": what the document calls this person
_TITLE_RE = re.compile(
    r"\b(?:(?:target|subject|defendant|co-?defendant|co-?conspirator|suspect|witness|mr|ms|mrs)"
    r"\.?,?\s+)+$",
    re.IGNORECASE,
)
_NAMED_SO_RE = re.compile(
    r"\b(?:to|from|with|sent|told|texted|messaged|called|asked)\s+$", re.IGNORECASE
)
_ABOUT_RE = re.compile(
    r"\babout(?=\s+(?:the|his|her|their|its|an?)\s+(?!(?:minute|hour|second|dozen|day|week|month|"
    r"few|couple|half)))",
    re.IGNORECASE,
)
FIRST_CONTACT_RE = re.compile(
    r"\bfirst\s+(?:(?:made|had|came\s+into|were\s+in|was\s+in)\s+contact|communicated"
    r"|(?:known\s+|recorded\s+)?(?:contact|communication)(?=\s+(?:between|with)\b))\b",
    re.IGNORECASE,
)
# "PETROV sent him (quote)", "he called DIAZ": somebody the claim does not name there
_PRONOUN_RE = re.compile(
    r"\b(?:(?P<v>sent|told|texted|messaged|asked|called|phoned|contacted|wrote|to|from|with|by|and"
    r"|for)\s+"
    r"(?P<o>him|them|her(?=\s+(?:on|at|the|via|an?|from|to|that|in|using|and|about)\b"
    r"|\s*[^\w\s]|\s{2,}|\s*$))"
    r"|(?P<s>he|she|they))\b",
    re.IGNORECASE,
)
# "from that account", "on the app", "his user": something named elsewhere, or not at all
_POINTER_RE = re.compile(
    r"\b(?:on|from|to|with|using|via|through|by|between|and|in|used|for)\s+(?P<w>"
    r"(?P<d>(?=app\b|application\b)|that|this|those|these|the\s+same|the|an?|any|another|some|other)"
    r"\s*(?:other\s+)?(?:[a-z]+\s+)?(?P<n>accounts?|handles?|app|apps|application|platform|service|"
    r"numbers?|usernames?|users?|contacts?|person|individual|man|woman)"
    r"|(?P<p>that|this|those|these|the\s+same)\s+(?:[a-z]+\s+)?(?:(?:tele)?phones?|devices?|lines?|"
    r"chats?|threads?|conversations?)"
    r"|(?P<o>his|her|their)\s+(?:[a-z]+\s+)?(?:users?|apps?|applications?|platform|contacts?))\b"
    r"(?!\s*(?:of|for|ending|named|saved|displayed|with|used|associated|belonging|known)\b)",
    re.IGNORECASE,
)
# "the user REYES", "the account (@north)", "the number, (212) 555-0199": named right after it
_BESIDE_RE = re.compile(r"(?:[\s(]*|\s*,\s*(?=[@+(\d]))\S\Z")
# What an absence says of itself and every row searches: "no contact whatsoever"
_AT_ALL_RE = re.compile(
    r"\b(?:one\s+another|at\s+all|whatsoever|throughout|by\s+any\s+means"
    r"|(?:of|in)\s+any\s+(?:kind|sort|type|nature|form))\b",
    re.IGNORECASE,
)
_SPOKE_RE = re.compile(r"\b(?:spoke|spoken|talked|conversed)\b", re.IGNORECASE)
_THROUGH_RE = re.compile(r"\b(?:via|through)\s+(?:the\s+)?$", re.IGNORECASE)
_ONE_WAY_RE = re.compile(
    r"\b(?:sent|sends?|sending|wrote|writes?|texted|messaged|called|phoned|dialed|dialled|rang|"
    r"received|receives?|placed|made|asked|told)\b",
    re.IGNORECASE,
)
_BOTH_WAYS_RE = re.compile(
    r"\b(?:between|exchang\w+|(?:each|one an)other|to\s+(?:and|or)\s+from"
    r"|from\s+(?:and|or)\s+to)\b",
    re.IGNORECASE,
)
_BEFORE_PARTY_RE = re.compile(r"\b(?:from|to|by)\s+(?:the\s+)?$", re.IGNORECASE)
# "replied to a WhatsApp message reading (quote)": the quoted words are the other side's.
_ANSWERS_RE = re.compile(
    r"\b(?:repl(?:y|ied|ies|ying)|respond(?:ed|s|ing)?|answer(?:ed|s|ing)?|react(?:ed|s|ing)?)"
    r"(?:\s+to)?\s+(?:an?|the|that|this|one|(?:his|her|their|\w+['’]s))\s+"
    # not "replied to the phone by text message"
    r"(?:(?!(?:by|via|in|on|over|through|using|with)\b)[\w-]+\s+){0,3}?"
    r"(?:messages?|texts?|sms|imessages?|dms?|notes?|posts?)\b",
    re.IGNORECASE,
)
# "had a phone call", "had a phone conversation": they spoke; a missed call was not one they had.
_HAD_A_CALL_RE = re.compile(
    r"\b(?:had|have|having)\s+(?:an?|one|the)\s+(?:[\w-]+\s+){0,3}?(?:calls?|conversation)\b",
    re.IGNORECASE,
)


# "replied", "wrote back", "answered him": something was written to the writer first.
_REPLIES_RE = re.compile(
    r"\b(?:repl(?:y|ied|ies|ying)|respond(?:ed|s|ing)?|responses?|"
    r"(?:wrote|writes?|writing|written|text(?:ed|s|ing)?|messag(?:ed|es|ing)|sent|sends?|shot|fired)\s+"
    r"(?:(?:[\w.'’-]+\s+){0,3}?)back|got\s+back\s+to|answer(?:ed|s|ing)?)\b",
    re.IGNORECASE,
)


def replies(text: str) -> tuple[str, ...]:
    """The words by which a claim about a message calls it a reply."""
    return tuple(m.group(0) for m in _REPLIES_RE.finditer(text))


def says_they_spoke(text: str) -> bool:
    """Whether a claim about a call says the parties spoke on it: "spoke by phone", "had a call"."""
    return bool(_SPOKE_RE.search(text) or _HAD_A_CALL_RE.search(text))


def one_way(text: str, parties: Iterable[Span]) -> list[str]:
    """The words that say which way messages or calls went, for a claim whose rows count or
    search both ways alike: "five messages from REYES to DIAZ" on a count of all between them."""
    found = []
    both = _BOTH_WAYS_RE.search(text) is not None
    if not both:
        found += [m.group(0) for m in _ONE_WAY_RE.finditer(text)]
    for a, _ in sorted(set(parties)):
        if m := _BEFORE_PARTY_RE.search(text[:a]):
            pair = text[max(0, m.start() - 9) : m.end()]
            if not re.search(r"(?i)\b(?:to|from)\s+(?:and|or)\s+(?:to|from)\s", pair):
                found.append(m.group(0).split()[0])
    return list(dict.fromkeys(found))


def _on_chat(text: str, rest: str, app_words: Collection[str]) -> list[str]:
    """Where "chat" may be the app of that name: not at the start of a sentence, nor after another
    app's name ("a WhatsApp Chat") or "Group"."""
    found = []
    for m in _CHAT_RE.finditer(rest):
        before = text[: m.start()].rstrip()
        last = re.search(r"[\w'’-]*$", before).group(0).casefold()
        if before and before[-1] not in ".:" and last not in {"group", *app_words}:
            found.append(m.group(0))
    return found


def left_over(text: str, read: Read, apps: Collection[str] = ()) -> Left:
    """The words of `text` (quotes blanked) that no kept row used. `apps` are the case's."""
    out = list(text)
    for a, b in read.used:
        out[a:b] = " " * (b - a)
    asides, tests = dict.fromkeys(read.asides), read.tests
    beside = [m.span() for m in _ALIAS_ASIDE_RE.finditer(text)]
    beside += [
        m.span()
        for m in _DAY_ASIDE_RE.finditer(text)
        if any(b in range(m.start() - 1, m.start() + 1) for _, b in read.used)
    ]
    for a, b in beside:
        if "".join(out[a:b]).strip():
            asides[text[a:b].strip(" ,")] = None
        out[a:b] = " " * (b - a)
    for a, _ in read.parties:
        if m := _TITLE_RE.search(text[:a]):
            out[m.start() : m.end()] = " " * (m.end() - m.start())
    rest = "".join(out)
    counting = bool({"count", "absence"} & tests)
    turns, narrows = dict.fromkeys(read.turned), {}
    others = dict.fromkeys(read.unread)
    plain = PLAIN.union(*(GATED[t] for t in tests if t in GATED))
    if counting:
        if "direction" not in tests:
            said = FIRST_CONTACT_RE.sub(lambda m: " " * len(m.group(0)), text)
            turns |= dict.fromkeys(one_way(said, read.parties))
        plain -= NOUNS  # "with a phone number", "on the phone": part of what is counted
        for a, b in _beside_parties(text, read.parties, tests):
            out[a:b] = " " * (b - a)
        rest = re.sub(
            r"(?i)\b(?:one\s+another|at\s+all)\b", lambda m: " " * len(m.group(0)), "".join(out)
        )
        if "count" not in tests:
            rest = _AT_ALL_RE.sub(lambda m: " " * len(m.group(0)), rest)
    if "message" in tests:
        for rx in (_ANSWERS_RE, _HOLDS_RE, _BY_PHONE_RE):
            turns |= {m.group(0).strip(): None for m in rx.finditer(text)}
        if not _TYPED_RE.search(text):
            turns |= {m.group(0).strip(): None for m in _ON_A_PHONE_RE.finditer(text)}
        if "app" not in tests:
            turns |= {m.group(0).strip(): None for m in _KIND_RE.finditer(text)}
        read.on_fail += [m.group(0).strip(" '’") for m in _OTHER_SPEAKS_RE.finditer(text)]
        others |= {m.group(0): None for m in _ANSWERED_QUOTE_RE.finditer(text)}
        rest = re.sub(  # "wrote back to": as "replied"
            r"(?i)(?<=\bwrote)\s+back\b|\bin\s+(?:relevant\s+)?part\b|\bthe\s+words\b",
            lambda m: " " * len(m.group(0)),
            rest,
        )
    app_words = {w for a in apps for w in a.casefold().split()}
    turns |= {m.group(0).strip(): None for m in _NAMED_APP_RE.finditer(rest)}
    turns |= dict.fromkeys(_on_chat(text, rest, app_words))
    turns |= {
        m.group(0).strip(): None
        for a, _ in read.parties
        if (m := _THROUGH_RE.search(text[:a])) is not None
    }
    if "call" in tests and not counting and not {"length", "answered", "spoke"} & tests:
        narrows |= {m.group(0): None for m in _HAD_A_CALL_RE.finditer(text)}
    for words in _points(text, read, apps, counting=counting):
        turns[words] = None
    for m in _TOKEN_RE.finditer(rest):
        raw = m.group(0)
        word = re.sub(r"['’]s$", "", raw).casefold().rstrip(".")
        if word == "about" and _ABOUT_RE.match(text, m.start()):
            others[raw] = None  # what the words were about
            continue
        if word in plain and raw.istitle() and _NAMED_SO_RE.search(text[: m.start()]):
            turns[raw] = None  # "wrote (quote) to User": somebody saved under that word
            continue
        kind = word in _KINDS or word == "texts" and counting  # "five texts": SMS, or any message
        if word in plain and not (kind and "app" not in tests):
            continue
        opens = not re.search(r"[^\W_]", re.split(r"[.!?]\s", text[: m.start()])[-1])
        if word in _NARROWS and not counting and not (word in _GETS and "sender" in tests):
            narrows[raw] = None
        elif (
            word in _TURNS
            or word in _DENIES
            or word in _NARROWS
            or word in app_words
            or re.search(r"[\d@]|\w[._]\w|n['’]t$", word)
            or (raw[0].isupper() and not opens)
        ):
            turns[raw] = None
        else:
            others[raw] = None
    return Left(
        tuple(turns),
        tuple(narrows),
        tuple(others),
        tuple(dict.fromkeys(read.guessed)),
        tuple(asides),
    )


def _points(text: str, read: Read, apps: Collection[str], *, counting: bool) -> list[str]:
    """The words that point at somebody or something the claim does not name beside them. A
    count or an absence is of those very ones, so there they turn the truth whatever the outcome;
    otherwise they are added to `read.unheld`, as a name no row holds is."""
    found: list[str] = []
    known = {a.casefold() for a in apps}
    for m in _PRONOUN_RE.finditer(text):
        g = "o" if m["o"] else "s"
        # "PETROV and them", "for him": somebody beside those the claim names
        beside = (m["v"] or "").casefold() in ("and", "for")
        before = {who for who, (a, _) in read.people if a < m.start(g)}
        if beside or len(before) < (2 if g == "o" else 1):
            found.append(m[g])
    for m in _POINTER_RE.finditer(text):
        a, b = m.span("w")
        beside = any(
            a <= s < b or s < b < e or _BESIDE_RE.match(text, b, s + 1) for s, e in read.used
        )
        if beside or any(0 <= s - b and not re.search(r"\w", text[b:s]) for s, _ in read.names):
            continue  # "the user @north", "the user (quoted name)"
        noun = (m["n"] or m["w"].split()[-1]).casefold()
        an_app = noun.startswith(("app", "platform", "service"))
        if not an_app and not counting and (m["d"] or "").casefold() in (
            "a", "an", "any", "some",
        ):  # fmt: skip
            continue  # "to a contact": whoever it was
        # "in the Telegram chat ... on that app": what it points at was named before it
        before = [text[s:e] for s, e in read.used if e <= a]
        if not counting and any(
            w.casefold() in known if an_app else re.search(r"@\w|\d{3}\W{0,2}\d{4}\W*$", w)
            for w in before
        ):
            continue
        found.append(m["w"])
    if not counting:
        read.unheld += found
        return []
    return found


def _beside_parties(text: str, parties: Iterable[Span], tests: Collection[str]) -> list[Span]:
    """Where a noun only names the kind of party beside it: "the user of", "REYES's phone"."""
    out = [m.span() for m in _CALL_NOUN_RE.finditer(text)] if "call" in tests else []
    for a, b in parties:
        if m := _NOUN_BEFORE_RE.search(text[:a]):
            out.append(m.span())
        if m := _NOUN_AFTER_RE.match(text, b):
            out.append(m.span())
    return out
