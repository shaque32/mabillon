"""Who sent, received, called, used, owns or is behind something: the last check of a part.

A part that cites a message or a call may put into the place of a doer, a receiver, a user or an
owner only
- a name an expert tied to the account on a side of that record, or what the case calls the
  examined phone and the person stipulated to have had it, where the phone is that side;
- a whole number, handle or address, as the record stores it for a side;
- a word of a short closed list that names nobody: "the sender", "somebody", "the text".
Any other word there leaves the part open, as shown and as differs. So nobody has to decide whether
a word is a name. What the record's text, an address, a handle, a chat's title or a saved contact
spells is no link between a person and an account. What a message says of a third person is no such
place.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from copy import copy
from typing import NamedTuple

from core.audit.claim_party import _ANYBODY, _BESIDE, _DETS, _JOINS, _PLAIN_THINGS, _SPLITS
from core.audit.claim_who import _SOURCES, _THINGS, EITHER, Piece, _is, words_of
from core.audit.claim_words import (
    _AM_PM,
    _COUNTED,
    _CUT_DATES,
    _DAYS,
    _DET,
    _GETS,
    _GIVES,
    _KIND,
    _MORE,
    _OFFICIALS,
    _SHORT,
    _TELLS,
    _THEIR_PHONE,
    _THEIRS,
    _UNITS,
    Words,
    _forms,
    _list,
)


class Hit(NamedTuple):
    rule: str
    start: int
    end: int


_MONTHS = frozenset(
    "january february march april may june july august september october november december".split()
)
_TITLES = frozenset("mr mrs ms miss mx dr sr jr ii iii prof rev sir madam".split())
_STOPS = frozenset(
    "without whether if yet less more how what when where why about afterwards re across"
    " found went thereafter thrice respectively elsewhere together meant soon here there forth"
    " back".split()
)
_PRONOUNS = frozenset("it him her them me us you".split())
_EVERYDAY_NAMES = frozenset("will may april june august art mark".split())
# What only describes a word after it: "the prior text", and never "the prior" alone.
_ONLY_BESIDE = (
    _BESIDE
    - _ANYBODY
    - _THINGS
    - _PLAIN_THINGS
    - frozenset(
        "longer shorter other others same"
        " owner holder behind only very own little few later earlier"
        " longest"
        " messenger shortest latest earliest most fewest half quarter hrs".split()
    )
)
_COLOURS = frozenset("red blue green black white brown gray grey gold silver pink".split())
_STREET = re.compile(  # "213 Bellamy Mill Dr, Holly Springs"
    r"\b\d{1,5} (?:[\w.'’-]+ ){1,4}?(?:st|ave|rd|dr|ct|ln|blvd|hwy|pl|street|avenue|road|drive"
    r"|court"
    r"|lane|boulevard|highway|place|way|trace|circle|trail)\b\.?,?(?: in)? (?:[\w.'’-]+,? ){0,2}$"
)
_A_STREET = re.compile(
    r"\b\d{1,5} (?:[\w.'’-]+ ){1,4}(?:st|ave|rd|dr|ct|ln|blvd|hwy|pl|street|avenue|road|drive|court"
    r"|lane|boulevard|highway|place|way|trace|circle|trail)\.?$"
)
_REPORTS_IT = re.compile(
    r"(?:noted|notes|found|finds|advised|stated|states|reported|testified|determined|learned"
    r"|observed|reviewed|examined|extracted|recovered|identified)\b(?: that\b| the\b| a\b)?"
)
_A_LENGTH = re.compile(  # "the one-minute call", "a six-digit code"
    r"(?:\d+|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|fifteen|twenty|thirty"
    r"|forty|fifty|sixty|ninety)-(?:second|minute|hour|day|week|month|year|digit|page|word|way)"
)
_MODAL = re.compile(  # "the sender must be Dana", "Behind the text was Dana"
    r"\b(?:must|may|could|might|can|should|would)(?: [a-z]+)? (?:be|have been) (?=\S)"
    r"|(?:^|[.;,] )(?:behind|at|on|asking|needing|texting|calling|sending|writing)\b[^.;,]{0,60}?"
    r" (?:was|is|were|stood|sat) (?=\S)"
)
_TELLS_AGAIN = re.compile(
    r" (?:was sent|was|were|is|came|went|from|by|to [A-Z+]|texted|sent|asked|called)\b"
)
_CONTENT = re.compile(  # what follows is the message's own, until the clause ends
    r"\b(?:saying|stating|giving(?! (?:the|his|her|a) name)|naming|identifying|blaming"
    r"|vouching for|in reference to|calling(?! (?:him|her|them|it))|and named|offering|mentioning"
    r"|listing|quoting|regarding|about"
    r"|referred to)\b [^.;]*"
    r"|\b(?:let|letting)\b[^.;]{1,60}? know\b[^.;]*"
    r"|\bpassed (?:on|along|it on)\b[^.;]{0,60}? that [^.;]*"
)
_A_PLACE = frozenset("footnote row entry page bullet paragraph table figure section line".split())
_BEGINS = re.compile(
    r"(?:^|(?<=[;:!?\0] )|(?<=(?<!\.m)\. )|(?<=\band )|(?<=\bbut )|(?<=\bwhile ))(?=\S)"
)
_BETWEEN = re.compile(
    r"\b(?:between|among|according to|(?:touch|contact|chats?|texts|calls?|messages|(?:text"
    r"|message)(?= with (?!an? |no |the ))|spoke|talked|traffic|conversations?|exchanges?"
    r"|exchanged|originated|is|was|were) with|signed|sender:|caller:|from:|to:) (?=\S)"
)
_PREDICATE = re.compile(
    r"\b(?:texts?|messages?|calls?|requests?|pleas?|words?) (?:was|were|is|are) (?=(?:the|an?|his"
    r"|her|their) |[a-z]+['’]s\b|[\"“'‘]?[a-z]+[\"”'’]?[.,;]?$)"
)
_BLANK = frozenset(
    "blank empty short brief long outgoing incoming unread read sent sms mms emoji similar new"
    " first"
    " last later earlier late early silent same different next prior".split()
)
# Of what is sent or said, and no word that may stand for one who sent it.
_AN_ITEM = (
    _THINGS
    - _ANYBODY
    - frozenset(
        "one ones it this that these those which there first second third fourth fifth sixth last"
        " latter former next none nothing all each two three four five six seven eight nine ten"
        " both"
        " others other mr mrs ms dr part contacts line".split()
    )
)
_TO_WHOM = re.compile(  # "asked the connect for 300"
    r"(?<!\bthe )(?<!\ban )\b(?:texted|texting|called|calling|phoned|phoning|telephoned|rang"
    r"|dialed|dialled|dialing"
    r"|messaged|messaging|asked|asking|told|telling|e-?mailed|e-?mailing|facetimed|contacted"
    r"|contacting|informed|notified|reached|hit up) (?=\S)"
)
_GIVEN = re.compile(  # "sent the connect a text"
    r"\b(?:sent|sending|gave|giving|showed|forwarded|shot|wrote|offered) (?=(?:[\w'’-]+ ){1,4}?"
    r"(?:an?|the|this|that|his|her|another|two|three|\d+) )"
)
_A_NOUN_TOO = re.compile(r" (?:[A-Z+\d(]|the |an? |him\b|her\b|them\b|about |that |for |asking )")
_SOMEBODY = re.compile(r" (?:[A-Z+(]|the |an? |him\b|her\b|them\b)")
# Words that say who somebody is, and that the wider lists hold as plain.
_SAYS_WHO = frozenset(
    "subscriber carrier program service target source holder member members participant"
    " participants correspondent date mr mrs".split()
)
_NOBODY = (
    (_ANYBODY | _PLAIN_THINGS | _BESIDE | _DETS | _THINGS | _JOINS | _DAYS | _MONTHS | _UNITS)
    | _CUT_DATES
    | frozenset(
        "holder owner whose one's incoming outgoing standard little few app apps back forth length"
        " duration content contents body connection database data coordinates traffic access"
        " actual interval thanks dollars dollar pounds pound percent items item"
        " xmas et ct mt pt utc gmt"
        " half quarter gap start beginning finding hrs picture code"
        " whatsapp telegram signal instagram skype viber line kik threema groupme discord snapchat"
        " facetime wickr twitter tiktok messenger facebook microsoft teams imessage imo"
        " zoom".split()
    )
) - _SAYS_WHO
_W = re.compile(  # a handle or an address whole
    r"[ap]\.m\b|@?\w[\w'’-]*(?:[.@]+\w[\w'’-]*)+|[+(]?\d[\w().:,-]*\w|\d|@?\w[\w'’-]*"
)
_OWNS = re.compile(
    r"used|uses|using|needing|wanting|needs|wants|owned|owns|owning|possessed|possesses|operated"
    r"|operates|operating|controlled"
    r"|controls|controlling|answered"
)
_HAS_IT = re.compile(  # "had the number ending in 0133", "took the call"
    r"(?:held|holds|carried|carries|ran|runs|had|has|took|picked|kept) (?:up )?(?:(?:the|that|this"
    r"|an?|his|her|their) )?(?:[\w'’-]+ )?(?:numbers?|phones?|accounts?|lines?|calls?|texts?"
    r"|messages?|handles?|devices?|\+?\(?\d{3}|[\w.]+@)"
)
_LINK = re.compile(r"(?:[a-z]+ly|then|also|later|again|who|that|which|had|has|have|did|does|do|was"
                   r"|were|is|are|been|being|will|would|could|can|just|only|once|twice|both|each"
                   r"|not|never|first|next|still|back|having|thereafter|afterwards?|soon|he|she"
                   r"|they)")  # fmt: skip
_OPENS = re.compile(
    r"\w(?:en|ed|ing|ly)$|^(?:reads?|states|precedes|follows)$"
)  # "Taken together, ..."
_IS_NUMBER = re.compile(r"\b(?:was|is|by|from|as|to|with|and|asked|told|texted|called) number $")
_DOES = re.compile(
    r" (?:texted|called|asked|sent|wrote|told|said|messaged|phoned|rang|needed|wanted|was|is|had"
    r"|and|got)\b"
)
_DONE = re.compile(r"(?:given|taken|shown|written|spoken|seen|known|found|sent|meant|made|held)$")
_AFTER = re.compile(
    r"\b(?:from|by|as|to|(?:was|is|were|are|sent|speaks?|spoke|meant|intended|needed|wanted"
    r"|numbers?|phones?|lines?|accounts?) for"
    r"|(?:believed|said|thought|known|alleged|understood|suspected|presumed|shown) to be) (?=\S)"
    r"|(?:^|[.;,] )per (?=\S)"
)
_OF = re.compile(
    r"\b(?:numbers?|phones?|accounts?|handles?|lines?|devices?|cell(?:phone)?|texts?|messages?"
    r"|calls?|users?|owners?|holders?|address|e-?mails?|requests?|words?|hands?|possession|part"
    r"|behalf|courtesy|name|work|doing|needs?|asking|demands?|pleas?) of (?=\S)"
)
_SAME_AS = re.compile(
    r"(?:\b(?:i\.?e\.?,?|a\.?k\.?a\.?|alias|namely|identifies|known as|being|none other than"
    r"|goes by|went by|going by"
    r"|named"
    r"(?! (?:an?|the|his|her|their) (?:\w+ )?(?:price|figure|amount|place|time|date)\b)"
    r"|called"
    r"|identified as|(?:which|who|that) (?:is|was|are|were))|=|\() ?(?=\S)"
)
_COPULA = re.compile(
    r"\b(?:senders?|callers?|users?|writers?|authors?|texters?|owners?|recipients?|receivers?"
    r"|name|person|one|party|side|end|number|account|phone|line|handle|somebody|someone|who|it"
    r"|this|that|he|she"
    r"|they|(?:sent|texted|called|asked|wrote|used) (?:it|this|that|quill))"
    r" (?:was|is|were|are|be|been) (?=\S)"
    r"|(?:(?:(?<=[\d)-])|(?<=ending in ))\d{4}|@\w[\w.]*|\w\.[a-z]{2,4}"
    r"|\b\w*[a-z_]\d\w*) (?:(?:was|is|means|meant|equals|shows?) |: )(?=\S)"
    r"|\bcaller id (?:shows?|showed|says|said|reads?|was|is) (?=\S)"
    r"|\b(?:one|person|party|sender|caller|user|whoever|someone|somebody)(?: [\w’'+().@-]+){1,6}?"
    r" (?:was|is) (?=\S)"
)
_BESIDE_IT = re.compile(r", (?=(?:the|an?|his|her|their|this|that) )")
_ROW_END = re.compile(r", (?=[\"“'‘]?[a-z][\w'’-]*(?: [\w'’-]+)?[\"”'’]?\.?$)")
_A_ONE = re.compile(r"\b(?:the|this|that) ([a-z][\w'’-]*) one\b", re.I)  # "the quiet one"
_STARTS = re.compile(  # nothing but the words of somebody since the clause began
    rf"(?:^|[.;:,(\0]) ?(?:(?!(?:{'|'.join(sorted(_SPLITS))}|it|[a-z]+ing)\b)[\w'’-]+ ){{0,4}}$"
)
_NEEDS = re.compile(r"['’]s? (?:\w+ ){0,2}?(?:needs?|wish|asking|demands?|doing|plea)\b")
_NOTHING_AFTER = re.compile(r"['’]s?(?=[.,;)]|$)")  # "the text was QUILL's"
_SEES = re.compile(
    r"\b(?:saw|sees?|seen|shows?|showed|had|has|have|let|made|heard|hears?|watched|got|gets?"
    r"|records?|recorded|captures?|captured|finds?|found|has) (?=\S)"
)


def hits(w: Words) -> Iterator[Hit]:
    """The first thing in a part that puts somebody on a record whom no expert tied to it."""
    if w.on and w.p.finding != "confirm":
        yield from _Doer(w).hits()


_ACTS_NEXT = re.compile(
    r"['’]s\b|,? (?:[a-z]+ed|(?:ask|text|call|need|want|say|send|tell|write|message|request|use)s"
    r"|sent|wrote|told|is|was|had|has|did|got)\b| and (?!at\b|on\b|then\b)\b"
)
_NAMED_NEXT = re.compile(
    r"\b(?:from|by|as|signed|named|called|is|was|are|were|with|shows?|has|had|saw|(?:sender|caller"
    r"|from|to):|(?:text|message|call),|[\d@][\w.-]*:|\bof) $"
)
_SAID_NEXT = re.compile(  # 'wrote "here"', 'texted Owen Halloran "here"', 'the message "yes"'
    r"(?:[,:;]|\b(?:saying|said|says|wrote|writing|writes|reads?|reading|texted|texting|texts"
    r"|replied|replying|asked|asking|answered|messages?|text|words?|stat(?:ing|ed|es)|sent|sending"
    r"|responded|told|telling|posted|body|content|caption|messaged|phrase|term|query|for|about)"
    r"(?: (?:back|to|[\w.@+-]+)){0,4}) ?$"
)


_SAYS_IT = re.compile(  # and nothing between: 'wrote "toby"', 'the message "toby"'
    r"(?:\b(?:saying|said|says|wrote|writing|writes|reads?|reading|replied|replying|stating|stated"
    r"|responded|answered|posted|word|name|message),?|:) ?$"
)


def _short_quotes(text: str, claim: str, held: set[str]) -> str:
    """The claim as it is read, with each short quote back in it: '"Toby" texted QUILL'. What a
    message is quoted to say stands in no place for somebody, and stays out."""
    out = text
    names = _list("first_names") | _list("people") | _MORE
    for m in re.finditer(r"[\0\x02]+", text):
        said = claim[m.start() : m.end()].casefold()
        ws = set(words_of(said))
        if len(ws) > 3 or re.search(r"[?!\d]", said):
            continue
        before, after = text[: m.start()], text[m.end() :]
        acts = None if said.endswith((',"', ",”")) else _ACTS_NEXT.match(after)
        if re.search(r"\b(?:stating|saying|reading|replied)[,:]? ?$", before) or (
            after.startswith(",") and re.search(r"\bmessage $", before)
        ):
            acts = None  # 'the message "True story.", dated 25 November'
        quoted = _SAID_NEXT.search(before) and not acts
        by = _NAMED_NEXT.search(before)
        if by and by[0] in ("text, ", "message, ", "call, ") and not (acts or ws & names):
            by = None  # 'sent him a message, "call me later"'
        ends = after.startswith(",") or said.endswith((',"', ",”"))  # as a quoted message does
        asks_him = ws & names and not ends and not _SAYS_IT.search(before)
        if not by and not acts and not asks_him and (quoted or ws <= held and not ws & names):
            continue
        word = re.sub(r"^\W+|\W+$", "", said)
        out = out[: m.start()] + word + "'" * (len(said) - len(word)) + out[m.end() :]
    return out


class _Doer:
    def __init__(self, w: Words) -> None:
        self.w, self.t = w, _short_quotes(w.read.text, w.claim, w.held)
        on = w.on
        self.content = [*w.read.told_at]
        for m in _CONTENT.finditer(self.t):
            end = next(
                (x.start() for x in _TELLS_AGAIN.finditer(self.t, m.start(), m.end())), m.end()
            )
            self.content.append((m.start() + 1, end))
        tied = [a for o in on for a in o.of(EITHER) if a.tied]
        self.names = {n for a in tied for n in a.called} | {n for o in on for n in o.held}
        for names in w.persons.values():  # other names an expert gave the same person
            if names & self.names or {n.casefold() for n in names} & self.names:
                self.names |= {n.casefold() for n in names}
        if w.p.finding == "differs" and all(a.tied for o in on for a in o.of(EITHER)):
            self.names |= self.elsewhere()  # a side is known to be somebody else's
        self.words = {x for n in self.names for x in words_of(n)}
        # an account's own id or username; what a phone saved it as, or it calls itself, is neither
        self.stored = {
            "".join(words_of(x)) for o in on for a in o.of(EITHER) for n, x in enumerate(a.printed)
            if not n or re.search(r"[\d_@.]", x) and " " not in x
        }  # fmt: skip
        self.apps = {x for a in w.check.search.apps for x in words_of(a)}
        self.people = {
            x for names in w.persons.values() for n in names for x in words_of(n)
        } | _list("first_names")
        # what a message says, but for anything that may be a name in it
        self.text = {
            f for r in w.rows[:200] for x in words_of(r.text or "") for f in _forms(x)
        }  # fmt: skip
        self.text |= {whole for x in self.text if (whole := _SHORT.get(x))}
        self.text -= self.people
        self.loose = self.text - _list("people") - _MORE
        strict = copy(w)
        strict.held = self.words | self.text
        strict.run, strict.searched, strict.sides = "", set(), set(self.words)
        strict.case = {x for x in w.case if x not in self.people or x in self.words}
        strict.digits = []
        strict.on_record = self.on_record  # type: ignore[method-assign]
        self.strict = strict

    def elsewhere(self) -> set[str]:
        """Whoever an expert tied to some account of the case, and its phones."""
        search, out = self.w.check.search, set(self.w.phones)
        for (aid,) in self.w.check.conn.execute("SELECT id FROM accounts"):
            if search.is_own(aid, None) or search.tied(aid)[0]:
                out |= search.called(aid)
        return out

    def on_record(self, x: Piece) -> bool:
        """A tied name, or the whole of what a record stores for a side."""
        on = self.w.on
        if x.kind == "number":
            return any(_is(x, a) for o in on for a in o.of(EITHER))
        said = words_of(x.text)
        street = _STREET.search(self.t[max(0, x.start - 80) : x.start])
        if (street or _A_STREET.search(self.t[max(0, x.start - 9) : x.end])) and self.w.held >= set(
            said
        ):
            return True
        if re.search(r"\bend\w* (?:in |with )?$", self.t[: x.start]):
            return any(i.endswith("".join(said)) for i in self.stored)
        return (
            x.text in self.names
            or bool(said)
            and set(said) <= self.words
            or bool(said)
            and not self.stored_part(said)
            and set(said) <= self.words | self.text
            or "".join(said) in self.stored
        )

    def stored_part(self, said: list[str]) -> bool:
        """Whether words stand in what a record stores for a side, without being the whole of it."""
        whole = "".join(said)
        return any(whole in x for x in self.stored)

    def told(self, a: int) -> bool:
        return any(x <= a < y for x, y in self.content)

    def hits(self) -> Iterator[Hit]:
        for h in (*self.strict.people(), *self.strict.names()):
            w = self.t[h.start : h.end].casefold()
            ws = set(words_of(w))
            common = ws <= self.w.held and (
                not self.claimed(h.start) and w in _list("english") or self.a_group(h.start, h.end)
            )
            if (
                w in _ANYBODY
                or common
                or self.w.together(w)
                and not ws & self.people
                and not (self.stored_part(words_of(w)))
            ):  # the places below ask more of it
                continue
            if not self.told(h.start) and not self.inside(h.start):
                yield Hit("doer:" + h.rule, h.start, h.end)
        yield from self.titles()
        yield from self.slots()

    def verb(self, v: str) -> bool:
        """A form of a verb of telling, and no other word that has the letters of one."""
        whole = v in _list("telling") | _TELLS | _GETS | _GIVES
        return whole or bool(re.search(r"(?:ed|ing|s)$", v) and self.w.verb(v))

    def inside(self, at: int) -> bool:
        """A part of a whole handle, or of a file's name, that the records hold."""
        m = next((m for m in _W.finditer(self.t) if m.start() <= at < m.end()), None)
        if not m or not re.search(r"[\d_.@]", m[0]):
            return False
        return "".join(words_of(m[0])) in self.stored or bool(
            re.search(r"\.\w{3,4}$", m[0]) and set(words_of(m[0])) <= self.w.held
        )

    def a_group(self, a: int, b: int) -> bool:
        """ "the Saturday Crew group": what a chat is called, and nobody."""
        group = r"(?:group|chat|channel|thread|server|conversation)s?"
        return bool(
            re.match(rf"['’\"”]*(?: \w+){{0,4}} {group}\b", self.t[b:])
            or re.search(rf"\b{group} (?:called |named |titled )?[\"“'‘]?$", self.t[:a])
        )

    def titles(self) -> Iterator[Hit]:
        """ "Ms. Marsh", of a Toby Marsh: somebody else may be meant, unless the case says it."""
        for m in _W.finditer(self.w.claim, self.w.at, self.w.end):
            v = m[0].casefold()
            if v not in _TITLES or v in self.words:
                continue
            after = re.match(r"\.? ([\w'’-]+)", self.w.claim[m.end() :])
            before = re.search(r"([\w'’-]+),? $", self.w.claim[: m.start()])
            for x in (after, before):
                if x and set(words_of(re.sub(r"['’]+s?$", "", x[1]))) & self.words:
                    yield Hit("doer:title", m.start(), m.end())
                    break

    # ---------------------------------------------------------------- the places

    def slots(self) -> Iterator[Hit]:
        t, w = self.t, self.w
        for rx in (
            _AFTER,
            _OF,
            _SAME_AS,
            _COPULA,
            _BESIDE_IT,
            _TO_WHOM,
            _GIVEN,
            _BEGINS,
            _BETWEEN,
            _PREDICATE,
            _ROW_END,
            _MODAL,
        ):
            for m in rx.finditer(t, w.at, w.end):
                word = m[0].strip()
                if self.told(m.start()) and word not in ("from", "by", "as"):
                    of_one = rx is _SAME_AS and re.search(
                        r"\b(?:from|by|as|was|is|were|be) [^.;,]*$", t[: m.end()]
                    )
                    if not of_one:  # "asking for 300 from somebody named Toby"
                        continue
                quote = re.compile("[\"“'‘]?").match(t, m.end())
                first = _W.match(t, quote.end() if quote else m.end())
                if not first:
                    continue
                if word in ("to", "by", "from", "as") and self.acts(
                    word, first[0], first.start(), first.end()
                ):
                    continue  # "to meet", "by asking"
                if word == "according to":
                    yield from self.right(m.end(), False, "", False)
                    continue
                one = first[0].casefold()
                its_own = one in self.loose | _BLANK or re.search(r"\w\w(?:ed|ing|en)$", one)
                if rx is _PREDICATE and its_own and one not in self.people:
                    continue  # "The message was blank."
                if rx in (_BEGINS, _BETWEEN, _ROW_END) and self.told(m.end()):
                    continue
                said = word if self.told(m.start()) else ""
                if re.search(r"\bhereinafter ?$", t[: m.end()]) or t.startswith(
                    "hereinafter", m.end()
                ):
                    continue
                if said == "by" and self.done_by(m.start(), first[0]):
                    continue
                yield from self.right(
                    m.end(), rx is _COPULA, said, rx in (_BEGINS, _BETWEEN, _ROW_END)
                )
        for m in _W.finditer(t, w.at, w.end):
            v = m[0].casefold()
            told = self.told(m.start())
            if self.numbered(m, re.sub(r"['’]s?$", "", v)) and (
                not told or _IS_NUMBER.search(t[: m.start()])
                or re.match(r" (?:asks|asked|texts|says|needs|sent)\b", t[m.end() :])
            ):  # fmt: skip
                yield Hit("doer:slot", m.start(), m.end())
            if told:
                continue
            if at := re.search(r"['’]s?$", v):
                own = t[m.start() + at.start() :]
                if (
                    _NEEDS.match(own)
                    or _THEIRS.match(own)
                    or _THEIR_PHONE.match(own)
                    or _NOTHING_AFTER.match(own)
                ):
                    yield from self.left(m.end())
            elif (
                (_OWNS.fullmatch(v) or _HAS_IT.match(t, m.start()) or self.verb(v))
                and re.search(r"(?:ed|ing|s)$|^(?:sent|wrote|told|said|got|took|gave|made|rang|put"
                              r"|read|heard|saw|ran|had|held|kept)$", v)
            ):  # fmt: skip
                if (
                    v.endswith("s")
                    and (v in _THINGS | _NOBODY or v not in _TELLS | _list("telling"))
                    and v != "answers"
                    and not _OWNS.fullmatch(v)
                    and not (
                        _A_NOUN_TOO if {v, v[:-1]} & (_TELLS | _list("telling")) else _SOMEBODY
                    ).match(w.claim[m.end() :])
                ):
                    continue  # "the forthcoming calls"
                yield from self.left(m.start())
        for m in _A_ONE.finditer(t, w.at, w.end):
            v = m[1].casefold()
            its_own = v in self.loose and re.search(r"\bmeans?t? $", t[: m.start()])
            if not its_own and not self.told(m.start()) and not self.fine(m.start(1), v):
                yield Hit("doer:slot", m.start(1), m.end(1))
        for m in _SEES.finditer(t, w.at, w.end):  # "QUILL saw the help ask for 300"
            n = re.compile(r"((?:[\w'’-]+ ){1,4}?)(ask|text|call|want|need|tell|write|say|send"
                           r"|message|phone|request|demand|contact"
                           r"|reach)\b(?= )").match(t, m.end())  # fmt: skip
            noun = n and n[2] in _THINGS and not _A_NOUN_TOO.match(w.claim[n.end() :])
            if n and not noun and not self.told(m.start()):
                yield from self.left(n.end(1))

    def done_by(self, a: int, v: str) -> bool:
        """ "that Dana had been hit by Otto": an act the message tells of, and no message sent."""
        m = re.search(r"([a-z]+) $", self.t[:a])
        known = words_of(re.sub(r"['’]+s?$", "", v))
        return bool(
            m
            and not self.verb(m[1])
            and not re.fullmatch(r"\d.*|need|needs|request|for|texts?|calls?|messages?|one", m[1])
        ) and bool(
            known and set(known) <= {x for r in self.w.rows[:200] for x in words_of(r.text or "")}
        )

    def acts(self, word: str, v: str, at: int, end: int) -> bool:
        """A verb after "to", or a word in -ing after "by": nobody."""
        if v.endswith("ing"):
            return True
        if (
            word != "to"
            or self.claimed(at)
            or v in self.people | _DETS | _ANYBODY | _list("people")
        ):
            return False
        ings = {v + "ing", v[:-1] + "ing", v + v[-1] + "ing", v + "ed", v + "d"}
        return self.t[end : end + 1] == " " and bool(
            self.w.verb(v) or v in ("be", "see") or ings & _list("english")
        )

    def right(self, at: int, is_: bool, told: str, begins: bool) -> Iterator[Hit]:
        """The words of whoever stands right of a place."""
        head, last = None, at
        if begins and re.match(
            rf"(?:(?:an?|the) )?(?:[\w'’-]+ ){{0,2}}?(?:{'|'.join(_OFFICIALS)}|sa|tfo) "
            r"(?:[\w'’-]+ )?"
            rf"{_REPORTS_IT.pattern}",
            self.t[at:],
        ):
            return  # "A forensic examiner found that"
        for n, m in enumerate(_W.finditer(self.t, at, self.w.end)):
            gap = self.t[last : m.start()]
            if n and re.search(r"[^ \"”'’]", gap) or not n and gap.strip(" \"“'‘(\x02"):
                break
            last = m.end()
            v = re.sub(r"['’]+s?$", "", m[0]).casefold()
            owns = head and re.search(r"['’]s?$", head[0][0])
            if head and head[2] in self.words and not owns and not self.claimed(m.start()):
                break  # "texted QUILL merry xmas"
            if begins and not n and self.opens(m, v):
                yield Hit("doer:slot", m.start(), m.end())
                return
            if (
                re.search(r"ly$", v)
                and n
                or begins
                and head
                and not owns
                and self.ended(head[2], v)
            ):
                break
            if begins and not n and self.t[:at].endswith("\0 ") and v.endswith("s"):
                return  # 'the text "bring rope" stands at 8:00 a.m.'
            if (
                begins
                and not n
                and _OPENS.search(v)
                and not (self.fine(m.start(), v) or self.may_be_one(m, v))
            ):
                return  # "Taken together"
            if v in _EVERYDAY_NAMES - _MONTHS - self.words and self.claimed(m.start()):
                yield Hit("doer:slot", m.start(), m.end())
                return
            if is_ and not n and v in ("then", "now", "still", "also", "once", "again"):
                at = m.end()
                continue
            if v in _SPLITS - {"and"} or v in _STOPS or n > 6 or n and v in _DETS:
                break
            it_was = re.search(
                r"\b(?:it|this|that|day|date|who) (?:was|is|were|are) $", self.t[:at]
            )
            if (
                is_
                and not n
                and not it_was
                and v in (_DAYS | _CUT_DATES) - self.words
                and self.claimed(m.start())
            ):
                yield Hit("doer:slot", m.start(), m.end())  # "The sender was Sunday"
                return
            if is_ and not n and _DONE.match(v):
                return  # "the number is given for a review"
            if (is_ or n or begins) and (
                re.search(r"\w\w(?:ing|ed)$", v) and v not in self.people or self.verb(v) and n
            ):
                if begins and not n and not self.may_be_one(m, v):
                    return
                if n and v not in _THINGS | _PLAIN_THINGS:
                    break
                if not n and (begins or re.search(r"(?:ed|ing)$", v)):
                    return
            if not (self.fine(m.start(), v) or self.said(told, v, begins)):
                yield Hit("doer:slot", m.start(), m.end())
                return
            joined = begins and not n and re.match(r" (?:and|or|&) ", self.t[m.end() :])
            if joined and not self.a_side(m, v):  # "Red and QUILL were in touch"
                yield Hit("doer:slot", m.start(), m.end())
                return
            head = (m, n, v)
            if not n and v in _PRONOUNS:
                break  # "calling it nice"
        if (
            head
            and head[1]
            and head[2] in _ONLY_BESIDE | {"date"}
            and not (self.said(told, head[2], begins))
        ):
            m, _, v = head
            if v != "date" or not re.search(r"\b(?:that|this|same) $", self.t[: m.start()]):
                yield Hit("doer:slot", m.start(), m.end())

    def a_side(self, m: re.Match[str], v: str) -> bool:
        """What may open "... and QUILL were in touch": a side of the record, or what was sent."""
        whole = self.words | _ANYBODY | _THINGS | _PLAIN_THINGS | _DAYS | _MONTHS | _UNITS
        known = v in whole or re.search(r"\d", v) or _forms(v) & _THINGS
        return v not in _COLOURS and bool(known)

    def ended(self, head: str, v: str) -> bool:
        """Whether what opens a sentence is named whole and a verb comes: "the court finds"."""
        whole = head in self.words | _ANYBODY | _THINGS | _PLAIN_THINGS | _OFFICIALS
        return whole and v not in self.people | _list("people") | _MORE | _NOBODY

    def may_be_one(self, m: re.Match[str], v: str) -> bool:
        """Whether a word that opens a sentence may stand for somebody: "Taken together" not."""
        known = v in self.people | _list("people") | _MORE
        joined = re.match(r",? (?:and|or|&) ", self.t[m.end() :])  # "moose and QUILL were in touch"
        return known or bool(joined) or len(v) == 1 or v not in _list("english")

    def said(self, prep: str, v: str, begins: bool) -> bool:
        """A word of the message's own: "to be taken from the garage", "The bell was his"."""
        if v not in self.loose:
            return False
        near = rf"\b{prep} (?:[a-z]+ ){{0,2}}?{re.escape(v)}"
        return begins or bool(
            prep and any(re.search(near, (r.text or "").casefold()) for r in self.w.rows[:200])
        )

    def left(self, at: int) -> Iterator[Hit]:
        """The words of whoever stands left of a place."""
        ms = [m for m in _W.finditer(self.t, max(self.w.at, at - 120), at)]
        end, seen, last, passive = at, 0, "", False
        does = re.match(r"\w+ing\b", self.t[at:]) or _TO_WHOM.match(self.t, at)
        for m in reversed(ms):
            v = re.sub(r"['’]+s?$", "", m[0]).casefold()
            gap = self.t[m.end() : end].strip(" ")
            if gap and (seen or gap not in (",", ")", '"', "”", "'s", "’s")):
                return
            end = m.start()
            if not seen and _LINK.fullmatch(v) and not self.claimed(m.start()):
                passive |= not does and v in ("was", "were", "is", "are", "been", "being")
                continue
            if (
                _REPORTS_IT.match(self.t, at)
                and re.search(
                    rf"\b(?:{'|'.join(_OFFICIALS)}|sa|tfo|det|sgt)\.? (?:[\w'’-]+ )?$",
                    self.t[: m.start()],
                )
                and self.w.at <= at
            ):
                return  # "Special Agent Rowe noted that"
            if not seen and self.named(m, v):
                yield Hit("doer:slot", m.start(), m.end())
                return
            if v in _SPLITS or seen and (v in _DETS or re.search(r"(?:ed|ing)$", v)):
                return
            if seen and self.verb(v) and v not in _NOBODY:
                return
            if seen and last in self.words and not self.claimed(m.start()):
                return  # "the figure Marsh asked for"
            seen, last = seen + 1, v
            before = self.t[: m.start()]
            if seen == 1 and v in _AN_ITEM and not re.match(r"['’]", self.t[m.start() + len(v) :]):
                whose = re.search(r"([\w'’-]+) $", before)  # "a Dana text asked"
                x = whose[1].casefold() if whose else ""
                if x and not x.endswith(("ed", "ing")) and not self.fine(m.start() - len(x) - 1, x):
                    yield Hit("doer:slot", m.start() - len(x) - 1, m.start() - 1)
                return  # "a similar message came"
            if seen == 1 and re.search(r"\bof (?:the )?$", before):
                return  # "a list of the losses added up to": what "of" follows has its own place
            if (
                seen == 1
                and re.search(r"\w\wed$", v)
                and v not in self.people
                and not re.search(rf"{_DET}$", before)
            ):
                return  # "the two exchanged texts"
            if gap == "," and not _STARTS.search(before):
                return
            if passive and v in self.loose:
                return  # "The text about the lamp was sent", "The picnic was announced"
            if not self.fine(m.start(), v) or (
                seen == 1 and v in _ONLY_BESIDE and re.search(rf"{_DET}$", before)
            ):
                yield Hit("doer:slot", m.start(), m.end())
                return
            if seen > 4:
                return

    def numbered(self, m: re.Match[str], v: str) -> bool:
        """ "Number two texted": a word that counts, as what somebody is called."""
        if re.match(r" (?:sent|wrote|needs|needed|wants|wanted)\b", self.t[m.end() :]):
            return v.isalpha() and bool(
                _COUNTED.fullmatch(v) and self.t[: m.start()].endswith("number ")
            )
        return v.isalpha() and bool(
            _COUNTED.fullmatch(v)
            and not re.match(r" (?:times|calls|texts|messages)\b", self.t[m.end() :])
            and re.search(r"(?<!phone )(?<!call )(?<!text )(?<!item )(?<!message )\bnumber $"
                          r"|\b(?:this|that) (?:text|message|call) number $", self.t[: m.start()])
        )  # fmt: skip

    def opens(self, m: re.Match[str], v: str) -> bool:
        """ "Will is the sender": a name that is an everyday word, where a sentence opens."""
        if v in (_DAYS | _MONTHS | _CUT_DATES) - self.words and _DOES.match(self.t, m.end()):
            return True  # "Sunday texted QUILL"
        return (
            v in _EVERYDAY_NAMES
            and v not in self.words
            and bool(
                re.match(r",? (?!\(?\d\d?(?!\d)|\(?\d{4}\b|of\b)|['’]s |\.?$", self.t[m.end() :])
            )
        )

    def named(self, m: re.Match[str], v: str) -> bool:
        """ "Will texted", "on March 4 May asked": a name that is an everyday word too."""
        return (
            v in _list("first_names")
            and v not in self.words
            and self.claimed(m.start())
            and self.t[m.end() : m.end() + 1] == " "
            and (v not in _MONTHS or not re.search(r"\b(?:in|of|since|by) $", self.t[: m.start()]))
        )

    def claimed(self, a: int) -> bool:
        return self.w.claim[a].isupper()

    def fine(self, a: int, v: str) -> bool:
        """Whether a word may stand for a side: nobody's name, or one that is tied."""
        w = self.w
        if (
            len(v) == 1
            and v.isalpha()
            and v not in "ai"
            and self.claimed(a)
            and v not in self.words
        ):
            return False  # "D texted QUILL"
        unmonth = v in _EVERYDAY_NAMES and v not in _MONTHS and self.claimed(a)
        if (v in _COLOURS or unmonth) and v not in self.words:
            return False
        if (
            v in _NOBODY or v in self.words
            or self.a_group(a, a + len(v)) and set(words_of(v)) <= w.held
            or _A_LENGTH.fullmatch(v)
            or v in _A_PLACE and self.t[a + len(v) + 1 :][:1].isdigit() or v == "group-chat"
            or v == "cash" and self.t.startswith(" app", a + len(v))
            or v == "target" and re.match(rf" {_KIND}\b", self.t[a + len(v) :])
            or v in self.apps or v in self.strict.case
            or _forms(v) & (_NOBODY | self.words)
            or v[:1].isdigit() or v[:1] in "+($" or re.match(r"(?:utc|gmt)\W", v)
            or _COUNTED.fullmatch(v) or _AM_PM.fullmatch(v)
            or any(x <= a < y for x, y in w.dated) or self.inside(a)
        ):  # fmt: skip
            return True
        for _, q in w.pieces():
            if q.start <= a < q.end and (self.on_record(q) or w.is_device(q)):
                return True
        if "".join(words_of(v)) in self.stored or w.writer(a, a + len(v)):
            return True
        return bool(_forms(v) & (_OFFICIALS | _SOURCES) and w.speaks(a, a + len(v)))
