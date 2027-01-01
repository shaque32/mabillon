"""Every word of a part that stands for somebody, judged by the word and not by the grammar."""

from __future__ import annotations

import json
import re
from collections.abc import Iterator, Sequence
from dataclasses import replace
from functools import cache
from pathlib import Path
from typing import TYPE_CHECKING, NamedTuple

from core.audit import claim_roles
from core.audit.claim_counts import NUMBER
from core.audit.claim_party import _ANYBODY, _PLAIN, _SPLITS
from core.audit.claim_who import (
    _DATED,
    _PLAIN_CAPITALS,
    _SOURCES,
    _THINGS,
    EITHER,
    GOT,
    HOLDS,
    SENT,
    Piece,
    Sides,
    Someone,
    _is,
    _other_way,
    words_of,
)
from core.audit.claim_whose import _NOBODY

if TYPE_CHECKING:
    from core.audit.claim_answer import AnswerCheck, Part

_NUMBER = re.compile(r"\+?\d[\d ().-]{2,}\d")
_AM_PM = re.compile(r"[ap]\.? ?m\b\.?", re.I)
_ITS = re.compile(r"(?:\b(?:the|an?|his|her|their|this|that|some)|['’]s) $")
_NOTHING_MORE = re.compile(
    r"['’]s?\b|[.,;:!?)]|$| (?:was|were|is|are|had|has|who|that|to|from|by|and|or|on|in|at|for"
    r"|with|over)\b"
)
_SHORT_ROLE = re.compile(
    r"(?:co-?)?(?:deft|defs|dft|def|dfdt|vic|vict|susp|perp|plf|pltf|pltff|resp|respt|wit|compl"
    r"|accd|decd|juv|inf|ofc|ofcr|unsub|um|uf)s?"
)
_CUT_DATES = frozenset(  # "on Wed., asking for 300"
    "mon tue tues wed weds thu thur thurs fri sat sun jan feb mar apr jun jul aug sep sept oct nov"
    " dec".split()
)
_A_MIN = re.compile(r"\d ?$")
_SEASONS = frozenset("april august easter eve jan june mar may tuesday".split())
_DONE_BY = re.compile(
    r"\b(?:sent|made|placed|written|typed|authored|asked|texted|called|phoned|messaged|attributed"
    r"|fell|came|text|call|message|plea|request) (?:by|from|to) $"
)
_WAS_IT = re.compile(r"\b(?:is|are|was|were) $")
_IN_TIME = re.compile(
    r"\b(?:in|since|of|by|during|until|till|late|early|mid|and|through|from|to|last|this|that) $"
)
_WAS_THEIRS = re.compile(r"\b(?:is|are|was|were) \w+ $")
_DID = re.compile(  # in the past or of one person, and so no noun: not "the same request"
    r" (?:[a-z]+ly )?(?:[a-z]+ed|sent|wrote|told|said|got|took|gave|made|let|rang|put|wants|needs"
    r"|asks|says)\b"
)
_DET = r"(?:the|an?|his|her|their|this|that) "
_HAS = r"(?:calls?|texts?|messages?|pleas?|requests?|words?|needs?|doing|work|question|wish)"
_PARTY_BEFORE = re.compile(
    r"\b(?:(?:sent|made|placed|written|typed|authored|came|went|texts?|calls?|messages?|pleas?"
    r"|requests?|asked|texted|called|phoned|wanted|needed|\d+) (?:by|from|to|with|of)"
    rf"|(?:with|between|by|from|to) [^;.]{{1,40}} and) {_DET}$"
    r"|\b(?:caller|sender|user|person|recipient|writer|author|one|he|she|who) (?:[a-z]+ ){0,3}?"
    rf"(?:was|is|be|were) {_DET}$"
)
_PARTY_AFTER = re.compile(rf"['’]s? (?:[a-z]+ ){{0,2}}?{_HAS}\b")
_NOUNS_TOO = frozenset(
    "call dial email message number phone ring text".split()
)  # "the target phone"
_REGISTERED = re.compile(  # whose name a number is under, which no message or call shows
    r"(?:subscribers?\b|subscribed (?:user|owner|holder)|registered (?:user|owner|holder|subscriber"
    r"|party|customer)|registrants?\b|account[- ]?holders?\b|customers?\b|lessees?\b"
    r"|(?:person|party|one|name) (?:registered|on|under|billed) (?:to|for|with|on|as|number|the"
    r"|\(?\+?\d))"
)
_DEEDS = frozenset(
    "agree accuse arrange bargain beg betray blackmail bribe bully burgle cheat coerce collude con"
    " confess conspire coordinate deceive defraud demand dupe employ entice extort finance"
    " fund groom haggle harass hire insist intimidate kidnap launder lie lure menace negotiate"
    " order organize orchestrate owe partner pester plan plead plot pressure purchase recruit"
    " scam scheme smuggle solicit stalk swindle tempt threaten traffic trick"
    " vow distribute rob assault attack abuse exploit enlist pimp loan repay refund".split()
)
_DEED_FORMS = {"paid": "pay", "sold": "sell", "bought": "buy", "dealt": "deal", "stole": "steal",
               "lent": "lend", "swore": "swear", "lying": "lie", "met": "meet", "pled": "plead",
               "paying": "pay", "selling": "sell", "buying": "buy", "dealing": "deal",
               "stealing": "steal", "lending": "lend", "hid": "hide", "shot": "shoot",
               "pay": "pay", "sell": "sell", "buy": "buy", "deal": "deal", "steal": "steal",
               "lend": "lend"}  # fmt: skip
_DEED_NOUNS = frozenset("threat threats bribe bribes blackmail extortion conspiracy".split())
_GETTERS = frozenset("recipient recipients receiver receivers addressee callee".split())
_OFFICIALS = frozenset(  # who speaks of the records, and may not be made a party of them
    "police agent agents investigator investigators detective detectives officer officers examiner"
    " examiners analyst analysts affiant affiants government prosecutor prosecutors trooper"
    " troopers deputy deputies sergeant judge magistrate jury court courts lab laboratory team"
    " authorities fbi dea atf hsi dhs nypd member members".split()
)
_SAYS_SO_BEFORE = re.compile(
    r"\b(?:according to|(?:reviewed|extracted|examined|obtained|seized|analy[sz]ed|recovered"
    r"|searched|found|seen|identified|located|prepared|conducted|read|noted|observed|served|run"
    r"|produced|described|logged|documented|stated) by|(?:group|chat)['’]?s?) "
    r"(?:(?:the|an?|this|your) )?(?:[a-z.-]+ ){0,3}?$"
)
_SAYS_SO_AFTER = re.compile(
    r"(?:['’]s?)? (?:(?!(?:and|or|by|from|to|with|that)\b)[a-z'’.-]+ ){0,3}?(?:reviewed|found"
    r"|finds|stat(?:es?|ed) that|advise[sd]? that|report(?:s|ed) that|testifie[sd]|notes?|noted"
    r"|determined|learned|observed|believes?|believed|identified|located|recovered|extracted"
    r"|examined|seized|obtained|analy[sz]ed|knows|review|extraction|reports?|records?|analysis"
    r"|examination|affidavit|findings|allege[sd]?|contends?|claims?|sa(?:ys?|id|w)"
    r"|of (?:the |an? )?[^.;,]{0,60}\b(?:group|chat|thread"
    r"|channel))\b"
)
_A_THING = frozenset(  # what these are beside a phone, unless they do something
    "alternate back butter calculator carrier cat chinese classic computer cookie date dog draw dry"
    " english extra forward french have help honey japanese longer modern natural ordinary"
    " portuguese possible processor recorder same satellite scanner server spanish target timer"
    " type unknown".split()
)
_CALLED_BY_NUMBER = re.compile(r"(?:^|\b(?:by|to|from|with|and) )number (\d{1,5})\b")
_NO_NAME = re.compile(r"\$?\d[\d,.]*[½¼¾]?(?: ?[a-z]{1,3})?")
_SHORT = {"st": "street", "ct": "court", "ave": "avenue", "rd": "road", "dr": "drive",
          "ln": "lane", "blvd": "boulevard", "hwy": "highway", "pl": "place"}  # fmt: skip
_UNITS = frozenset(
    "oz lb lbs kg kgs gram grams mg ml mph btc eth usd eur gbp jpy cad aud mxn utc gmt"
    " рублей".split()
)
_DAYS = frozenset("monday tuesday wednesday thursday friday saturday sunday".split())
_THE_WRITER = re.compile(
    r"(?:(?:s/?a|t\.?f\.?o\.?|(?:special )?agent|det(?:ective|\.)?|officer|investigator|sgt\.?"
    r"|sergeant|deputy|examiner|analyst) )[a-z'’-]+ (?:has )?(?:advise[sd]|report(?:s|ed)|state[sd]"
    r"|testifie[sd]|note[sd]|found|determined|learned|reviewed|observed) "
)
_OPENS = re.compile(r"(?:^|[.;:!?\0])[\"”’' ]*$")
_WORD = re.compile(r"(?<!\w)[^\W\d_][\w'’-]*")


def _values(x: object) -> Iterator[str]:
    """Every text in the filters of a search."""
    if isinstance(x, str):
        yield x
    elif isinstance(x, dict | list | tuple):
        for y in x.values() if isinstance(x, dict) else x:
            yield from _values(y)


def _bare(x: str) -> str:
    return re.sub(r"\D", "", x)


def _persons(check: AnswerCheck) -> dict[str, set[str]]:
    out: dict[str, set[str]] = {}
    for sql in ("SELECT id, name FROM persons", "SELECT person_id, alias FROM person_aliases"):
        for pid, name in check.conn.execute(sql):
            out.setdefault(pid, set()).add(name)
    return out


@cache
def _deed(w: str) -> str:
    """The plain form of a word for a deal or a crime, as it is told of somebody, or ""."""
    if w in _DEED_FORMS:
        return _DEED_FORMS[w]
    if not w.endswith(("ed", "ing")):
        return w if w in _DEED_NOUNS else ""
    stem = re.sub(r"(?:ed|ing)$", "", w)
    for x in (stem, stem + "e", stem[:-1] + "y" if stem.endswith("i") else stem, stem[:-1]):
        if x in _DEEDS:
            return x
    return ""


@cache
def _list(name: str) -> frozenset[str]:
    path = Path(__file__).parent / "words" / f"{name}.txt"
    return frozenset(path.read_text("utf-8").split())


def _forms(w: str) -> set[str]:
    """A word and what it is the plural of."""
    out = {w}
    if w.endswith("ies"):
        out.add(w[:-3] + "y")
    if w.endswith("es"):
        out.add(w[:-2])
    if w.endswith("s") and not w.endswith("ss"):
        out.add(w[:-1])
    if w.endswith("men"):
        out.add(w[:-3] + "man")
    return out | {
        {"people": "person", "children": "child", "wives": "wife", "thieves": "thief"}.get(w, w)
    }


_MORE = frozenset(  # words for people whose first sense in the list is another, or that it lacks
    "subject head lead leader family relation acquaintance accessory gal cheat muscle"
    " mouthpiece mark plant mule gunman crew gang police couple staff squad mob cartel clan"
    " household folks cops posse plug kin guilty innocent convicted jail prison custody".split()
)
_COUNTED = re.compile(rf"(?:{NUMBER}|dozens?)(?:-(?:{NUMBER}))?", re.I)
_MORE_PLAIN = frozenset("a.m p.m passcode o'clock halloween christmas thanksgiving easter".split())
_NO_TIME = frozenset("go run even second close full end finish number".split())
_NOT_HERE = frozenset(  # a sense of a word that no claim means: "longer", "possible", "a date"
    "longer have ordinary possible equal date type help forward second back native general"
    " regular private local standard individual alternate classic modern major minor-league"
    " past prior national natural neutral human mill master stiff straight super steady sweet"
    " tough talent tender early standing target dry free begin ate born bore better best"
    " beloved fed do add run draw drew carrier calculator computer processor recorder scanner"
    " host server timer satellite type cat dog messenger image name end connection voice figure"
    " quarter dish power pickup shot charge source heavy specific certain particular public"
    " extra more less grass butter cookie honey boot lock unknown spanish french english"
    " chinese japanese portuguese stock don gates fields banks bridges parks marks burns buck"
    " bill same connect tell sunday monday tuesday wednesday thursday friday saturday".split()
)


class Hit(NamedTuple):
    rule: str
    start: int
    end: int
    why: str = ""


class Words:
    def __init__(self, check: AnswerCheck, claim: str, p: Part, at: int, end: int) -> None:
        self.check, self.claim, self.p, self.at, self.end = check, claim, p, at, end
        self.read = check.who.reading(claim)
        self.rows = check._rows(p)
        self.on: Sequence[Sides] = check.who.on(self.rows)
        s = check.search
        said = [r.text or "" for r in self.rows[:200]]
        ids = [c.id for c in p.records]
        for i in ids:
            for name, ident in check.conn.execute(
                "SELECT name, identifier FROM contacts WHERE id = ?", (i,)
            ):
                said.append(f"{name} {ident}")
            for (name,) in check.conn.execute(
                "SELECT file_name FROM attachments WHERE message_id = ?", (i,)
            ):
                said.append(name or "")
            if i.startswith("contact:"):
                said += [n for n in s.held_by(i) if n]
        said += [s.title(r) or "" for r in self.rows[:200]]
        said += [json.dumps(x.filters, default=str) for x in p.searches]
        if p.confirm:
            said.append(f"{p.confirm.person} {p.confirm.account}")
        self.digits = [_bare(n) for x in said for n in _NUMBER.findall(x)]
        asked = {d for x in p.searches for v in _values(x.filters) if len(d := _bare(v)) > 3}
        self.searched = (
            {
                n
                for aid, ident in check.conn.execute("SELECT id, identifier FROM accounts")
                if any(_bare(ident or "").endswith(d) for d in asked)
                for n in s.called(aid)
            }
            if asked
            else set()
        )
        self.phones = {n for x in s._phone_called.values() for n in x}
        self.held = {f for x in said for w in words_of(x) for f in _forms(w)}
        text = " ".join(said).casefold()
        self.held |= {w for w in re.findall(r"[^\W\d_]+", text)}  # "300cad"
        self.held |= {whole for w in self.held if (whole := _SHORT.get(w))}
        self.run = "".join(words_of(text))
        self.persons = _persons(check)
        for names in self.persons.values():  # other names an expert gave one person
            if any(self.held.issuperset(words_of(n)) for n in names):
                self.held |= {w for n in names for w in words_of(n)}
        self.sides = {w for o in self.on for a in o.of(EITHER) for w in a.words}
        self.sides |= {w for o in self.on for h in o.held for w in words_of(h)}
        self.case = {w for a in s.apps for w in words_of(a)} | {
            w for n in self.phones for w in words_of(n)
        }
        for row in check.conn.execute("SELECT label, model FROM devices"):
            self.case |= {w for x in row for w in words_of(x or "")}
        dated = [m.span() for m in _DATED.finditer(self.read.text)]
        self.dated = dated

    def on_record(self, x: Piece) -> bool:
        if any(_is(x, a) for o in self.on for a in o.of(EITHER)) or any(
            x.text in o.held for o in self.on
        ):
            return True
        if x.kind == "number":
            return any(d.endswith(x.text) or len(d) > 9 and x.text.endswith(d) for d in self.digits)
        if not self.p.records and x.text in self.phones:
            return True  # a search of its own phone
        return (
            x.text in self.searched
            or set(words_of(x.text)) <= self.held
            or self.together(self.read.text[x.start : x.end])
        )

    def together(self, w: str) -> bool:
        """ "Maple View" of "mapleview", "B-12" of "b12"."""
        said = "".join(words_of(w))
        return said in self.run if len(said) > 5 or re.search(r"\d", said) else False

    def is_device(self, x: Piece) -> bool:
        """A phone by a name no person has: "the TARGET PHONE", "Item 2", "the KYOCERA"."""
        if x.text not in self.phones:
            return False
        before, said = self.read.text[: x.start], self.read.text[x.start : x.end]
        return before.endswith("the ") or bool(
            re.search(r"\d|\b(?:phone|item|device)\b|^the ", said)
        )

    def another(self, x: Someone, q: Piece) -> bool:
        """Whether a part that differs names one where its records have somebody else for certain:
        another number, or a person where the account is known to be another's."""
        s = self.side(x, q)
        if self.p.finding != "differs" or s not in (SENT, GOT) or q.kind not in ("name", "number"):
            return False
        return any(
            o.of(s) and (q.kind == "number" or all(a.tied for a in o.of(s))) for o in self.on
        )

    def hits(self) -> Iterator[Hit]:
        yield from self.people()
        yield from self.names()
        yield from self.who()
        yield from self.pairs()
        yield from self.times()
        yield from self.deeds()

    def deeds(self) -> Iterator[Hit]:
        """ "The sender threatened QUILL": what somebody did by a message, in a word for a deal or a
        crime that no cited text has."""
        for a, b, w in self.tokens():
            if (
                not (lemma := _deed(w))
                or (lemma == "shoot" and self.read.text.startswith(" back", b))
                or (lemma != "agree" and any(_deed(x) == lemma or x == lemma for x in self.held))
                or any(x <= a < y for x, y in self.read.told_at)
                or (w == "arranged" and self.both_wrote())
            ):
                continue
            yield Hit("deed", a, b)

    def both_wrote(self) -> bool:
        """ "ADEYEMI and QUILL arranged a time": cited texts of each of them to the other."""
        rows = [o.row for o in self.on]  # a call is in no chat
        return any(_other_way(x, y) for x in rows for y in rows)

    def times(self) -> Iterator[Hit]:
        """Beside a record with no usable time: a word for a time, or a figure nobody reads."""
        for a, b, w in self.tokens():
            if w == "arvo" and w not in self.held:  # slang for an afternoon, which nobody compares
                yield Hit("time", a, b)
        rows = [r for c in self.p.records if (r := self.check.search.row(c.id))] or self.rows
        if not any(r.ts is None for r in rows) or not self.p.records:
            return
        for a, b, w in self.tokens():
            if _LASTS.search(self.read.text[max(0, a - 40) : a]):
                continue
            if _forms(w) & _list("times") - _NO_TIME and w not in self.held:
                yield Hit("time", a, b)
        numbers = [(q.start, q.end) for _, q in self.pieces() if q.kind == "number"]
        for m in re.finditer(r"(?<![\w@.])\$?\d[\w:.,/-]*", self.read.text[: self.end]):
            if m.start() < self.at or any(a <= m.start() < b for a, b in numbers):
                continue
            bare = re.sub(r"\D", "", m[0])
            if m[0].strip("$.,") in self.held or bare in self.held or re.match(
                r" ?(?:second|minute|call|text|message|time)s?\b", self.read.text[m.end() :]
            ):  # fmt: skip
                continue
            yield Hit("time", m.start(), m.end())

    def tokens(self) -> Iterator[tuple[int, int, str]]:
        for m in _WORD.finditer(self.read.text, self.at, self.end):
            if any(a <= m.start() < b for a, b in self.dated):
                continue
            said = re.sub(r"['’]s?$", "", m[0])
            yield m.start(), m.start() + len(said), said

    def pieces(self) -> Iterator[tuple[object, Piece]]:
        for x in self.read.people:
            for q in x.pieces:
                if self.at <= q.start < self.end and q.kind in ("name", "number", "words"):
                    yield x, q

    def people(self) -> Iterator[Hit]:
        named = [(q.start, q.end) for _, q in self.pieces() if self.on_record(q)]
        for a, b, w in self.tokens():
            f = _forms(w)
            after = self.read.text[b : b + 4]
            before = self.read.text[max(0, a - 12) : a]
            if f & _NOT_HERE and self.somebody(a, b, f):
                yield Hit("person", a, b)
                continue
            if f & _GETTERS and after[:1] == " " and self.does(b) and self.p.finding == "shown":
                yield Hit("person", a, b)  # "the recipient asked for 300"
                continue
            if _REGISTERED.match(self.read.text, a) and not f & self.held:
                if not self.called(a, b):
                    yield Hit("person", a, b)
                continue
            if (
                f & _OFFICIALS
                and not f & self.held
                and w not in self.case
                and not self.speaks(a, b)
            ):
                yield Hit("person", a, b)
                continue
            if w in self.case or f & _NOT_HERE or w == "couple" and after == " of ":
                continue
            if w == "subject" and re.match(rf" (?:{_KIND})\b", self.read.text[b:]):
                continue  # "the subject phone"
            if (
                after == " to "
                and w == "subject"
                and re.search(r"\b(?:made|is|are|was|were) $", before)
            ):
                continue
            if f & (_list("people") | _MORE) and not f & (_ANYBODY | _SOURCES | self.held):
                if w == "departed" and not re.search(r"\b(?:the|an?|his|her|their) $", before):
                    continue
                if w == "cad" and (re.search(r"\d ?$", before) or re.match(r" ?\d", after)):
                    continue  # "300 CAD"
                if not any(x <= a < y for x, y in named) and not self.called(a, b):
                    yield Hit("person", a, b)

    def somebody(self, a: int, b: int, f: set[str] | frozenset[str]) -> bool:
        """ "the prior asked", "his date": a word with an everyday sense, where it is a person."""
        left, right = self.read.text[:a], self.read.text[b:]
        if f & self.held or not _ITS.search(left) or not f & (_list("people") | _MORE):
            return False
        if _WAS_THEIRS.search(left) and re.match(r"['’]s?(?:[.,;]|$)", right):
            return True  # "The words are his carrier's."
        if right.startswith(" of "):
            return False
        ends = bool(_NOTHING_MORE.match(right))
        return bool(
            _PARTY_AFTER.match(right)
            or (self.does(b) and _DID.match(right))
            or (ends and _PARTY_BEFORE.search(left))
            or (ends and not f & _A_THING)
            or (ends and "date" in f and re.search(r"\b(?:his|her|their) $", left))
        )

    def speaks(self, a: int, b: int) -> bool:
        """ "According to the examiner", "SA Rowe advised that", "the detective's report": one who
        says what the records hold, and is no party of them."""
        left, right = self.read.text[:a], self.read.text[b:]
        return bool(
            self.writer(a, b) or _SAYS_SO_BEFORE.search(left) or _SAYS_SO_AFTER.match(right)
        )

    def called(self, a: int, b: int) -> bool:
        """Whether the case or its files call somebody on the records by this word, or a document's
        own word for them has been read as a number on them."""
        if self.writer(a, b) or claim_roles.known(self.read.text[a:b], self.on):
            return True
        for x in self.read.people:
            if x.start <= a < x.end:
                if any(claim_roles.known(y.text, self.on) for y in x.pieces if y.kind == "role"):
                    return True
                y = self.check.who._named_by(
                    replace(x, side=EITHER), self.claim, self.p.why, self.on, True
                )
                if y.pieces != x.pieces and any(self.on_record(z) for z in y.named):
                    return True
        return False

    def names(self) -> Iterator[Hit]:
        in_piece = []
        for x, q in self.pieces():
            in_piece.append((q.start, q.end))
            if (
                q.kind == "words"
                and words_of(q.text)
                and all(self.plain(w) for w in words_of(q.text))
                and not self.given(q.start, q.text)
            ):
                continue
            said = set(words_of(q.text))
            if said and all(_forms(w) & (_DAYS | _UNITS) or w.isdigit() for w in said):
                continue
            if len(q.text) == 1 and self.read.text[q.end : q.end + 1] == "$":
                continue
            if self.defined(q.start, q.end) or self.writer(q.start, q.end):
                continue
            if _NO_NAME.fullmatch(self.read.text[q.start : q.end]):
                continue
            if _AM_PM.fullmatch(self.read.text[q.start : q.end]):
                continue
            if self.on_record(q) or self.is_device(q) or self.another(x, q):
                continue
            if q.kind == "words" and self.opens(q.start, q.end) and not self.given(q.start, q.text):
                continue
            y = self.check.who._named_by(
                replace(x, side=EITHER, pieces=(q,)), self.claim, self.p.why, self.on, True
            )
            if any(self.on_record(z) for z in y.pieces):
                continue
            yield Hit("name:" + q.kind, q.start, q.end)
        for m in _CALLED_BY_NUMBER.finditer(self.read.text):  # "Number 12 texted QUILL."
            if m[1] not in self.held:
                yield Hit("name:number", m.start(1), m.end(1))
        for a, b, w in self.tokens():
            if self.short_for(a, b, w):
                yield Hit("person", a, b)
                continue
            if any(x <= a < y for x, y in in_piece):
                continue
            f = _forms(w)
            if self.also_a_name(a, b, w):
                yield Hit("name:plain word", a, b)
                continue
            if (
                f & (_DAYS | _UNITS)
                or w.endswith(("n't", "n’t"))
                or self.together(w)
                or all(x in _UNITS or x.isdigit() for x in words_of(w))
            ):
                continue
            if len(w) == 1 and self.read.text[b : b + 1] == "$":
                continue
            if self.writer(a, b) or self.defined(a, b):
                continue
            if len(w) == 1 and self.initial(a):
                continue
            if len(w) == 1 and self.given(a, w) and not _AM_PM.match(self.read.text, a):
                yield Hit("name:capital", a, b)
                continue
            if f & (self.held | self.sides) or self.plain(w) or set(words_of(w)) <= self.held:
                continue
            if _AM_PM.match(self.read.text, a) or re.search(
                r"\b[ap]\.? ?m$", self.read.text[:b]
            ):  # fmt: skip
                continue
            if w[0].islower() and re.search(r"\w[.@]$", self.read.text[:a]):
                continue  # the rest of a handle or of a file's name, which is read whole
            cap = self.claim[a].isupper()
            opens = _OPENS.search(self.read.text[:a])
            known = f & _list("english") or w.replace("-", " ").split()[0] in _list("english")
            first = f & _list("first_names")
            if cap and opens:
                if (not known or first) and not self.opens(a, b) or self.does(b):
                    yield Hit("name:opens", a, b)
            elif cap:
                yield Hit("name:capital", a, b)
            elif not known:
                yield Hit("name:small", a, b)

    def short_for(self, a: int, b: int, w: str) -> bool:
        """ "Deft. asked", "a text from Def.": a word cut short, as one of the two sides."""
        if set(words_of(w)) <= self.held | self.sides | self.case or len(w) < 2:
            return False
        t = self.read.text
        if _SHORT_ROLE.fullmatch(w):
            return not _A_MIN.search(t[:a])
        if (
            t[b : b + 1] != "."
            or w in _CUT_DATES
            or not re.match(r"\.,? [a-z]", self.claim[b:])
            or w in _SHORT
            or len(w) > 6
        ):
            return False
        return self.does(b + 1) or bool(_DONE_BY.search(t[:a]))

    def also_a_name(self, a: int, b: int, w: str) -> bool:
        """ "April's text", "texted by Jan", "attributed to My": a plain word, as a name."""
        if (
            w in self.held | self.sides | self.case
            or not self.claim[a].isupper()
            or w not in _list("first_names")
            or not self.plain(w)
        ):
            return False
        left, right = self.read.text[:a], self.read.text[b:]
        if w not in _SEASONS:
            near = self.claim[:a].split()[-1:] + self.claim[b:].split()[:1]
            return not _OPENS.search(left) and not any(x[:1].isupper() for x in near)
        last = re.match(r" ([^\W\d_]+)", right)
        if last and last[1] in self.sides and not _IN_TIME.search(left):
            return True  # "May Diaz", of a Marco Diaz
        return bool(
            _PARTY_AFTER.match(right)
            or _DONE_BY.search(left)
            or (_WAS_IT.search(left) and re.match(r"['’]s?(?:[.,;]|$)", right))
            or (self.does(b) and _DID.match(right) and not _IN_TIME.search(left))
        )

    def initial(self, a: int) -> bool:
        """ "M. Diaz", "Marco D.", of a Marco Diaz on a side."""
        t = self.read.text
        if t[a + 1 : a + 2] != "." or not any(x.startswith(t[a].casefold()) for x in self.sides):
            return False
        near = re.match(r"\. ?([^\W\d_]+)", t[a + 1 :]), re.search(r"([^\W\d_]+) $", t[:a])
        return any(m and m[1].casefold() in self.sides for m in near)

    def given(self, a: int, w: str) -> bool:
        """ "It was Will.", "T. texted": a plain word, or a letter, that is written as a name."""
        if w in self.held | self.sides | self.case or not self.claim[a : a + 1].isupper():
            return False
        if len(w) == 1:
            return w not in "ai" and self.claim[a + 1 : a + 2] == "."
        return bool(w in _list("first_names") and not _OPENS.search(self.read.text[:a]))

    def writer(self, a: int, b: int) -> bool:
        """ "SA Rowe advised that", whoever wrote the claim: no party of a record."""
        m = _THE_WRITER.match(self.read.text)
        return bool(m and a < m.end() and b <= m.end())

    def defined(self, a: int, b: int) -> bool:
        """ "the THEFT", an event that a document writes in capitals, and nobody."""
        w = self.claim[a:b]
        return (
            w.isupper()
            and len(w) > 3
            and self.read.text[:a].endswith("the ")
            and w.casefold() in _list("english")
            and not self.does(b)
        )

    def does(self, b: int) -> bool:
        """ "Stone texted", a word that opens a sentence and does something."""
        m = _VERB.match(self.read.text[b:])
        return bool(m and not m["be"] and m["verb"] not in _NOUNS_TOO and self.verb(m["verb"]))

    def opens(self, a: int, b: int) -> bool:
        """An English word that only opens a sentence, "Following", "Twenty-nine minutes", with
        nothing after it that somebody would do."""
        t = self.read.text
        w = re.sub(r" \d+$", "", t[a:b].strip().casefold())  # "Footnote 7."
        if not _OPENS.search(t[:a]) or " " in w or _forms(w) & (_list("first_names") | _MORE):
            return False
        if not (w in _list("english") or w.split("-")[0] in _list("english")):
            return False
        m = _VERB.match(t[b:])
        return not (m and (m["be"] or self.verb(m["verb"]) or m["verb"].endswith("ed")))

    def plain(self, w: str) -> bool:
        return (
            w in _PLAIN | _SPLITS | _PLAIN_CAPITALS | self.case | _THINGS | _SOURCES | _MORE_PLAIN
            or bool(
                _COUNTED.fullmatch(w)
                or _NOBODY.fullmatch(w.capitalize())
                or _NOBODY.fullmatch(w.upper())
            )
        )

    # ------------------------------------------------------------------ who did it

    def who(self) -> Iterator[Hit]:
        """Somebody on a cited record whom the claim is not read as putting on that side."""
        on = self.on
        if not on or self.p.finding == "confirm":
            return
        for x, q in self.devices():  # "the phone's user asked" on a text that the phone received
            s = self.side(x, q)
            if s not in (SENT, GOT) or any(a.own or _is(q, a) for o in on for a in o.of(s)):
                continue
            if (
                self.p.finding == "differs"
                and self.itself(x, q)
                and any(o.sent and o.got for o in on)
            ):
                continue  # the record itself says which side the phone was on
            yield Hit("who:other side", x.start, x.end)
        for x, q in self.unread():  # "a list by QUILL", where the reader sees nobody
            s = self.side(x, q)
            if not s or s != EITHER and self.p.finding == "shown" and not any(
                _is(q, a) for o in on for a in o.of(s)
            ):  # fmt: skip
                yield Hit("who:open" if not s else "who:other side", x.start, x.end)
        for _, q in self.pieces():
            if not any(_is(q, a) for o in on for a in o.of(EITHER)):
                continue
            same = [
                (z, y) for z in self.read.people for y in z.pieces
                if y.kind == q.kind and y.text == q.text
            ]  # fmt: skip
            sides = [(z, self.side(z, y)) for z, y in same]
            # what a message is said to tell of them puts them on no side of it
            sides = [(z, s) for z, s in sides if s and not self.told(z)] or sides
            own = {s for z, s in sides if s and self.at <= z.start < self.end}
            out = own or {s for _, s in sides if s}  # what other words of the claim say of them
            if not out:
                if not self.is_device(q):
                    yield Hit("who:open", q.start, q.end)
            elif not (out := {s for s in out if not any(_is(q, a) for o in on for a in o.of(s))}):
                continue
            elif (
                self.p.finding == "differs"
                and (self.is_device(q) or q.kind == "number")
                and any(o.sent and o.got for o in on)
            ):
                continue  # the record itself says which phone, and which number, is on which side
            elif self.p.finding == "shown" or not any(
                all(a.tied for a in o.of(s)) and o.of(s) for o in on for s in out
            ):  # it differs only from a side somebody is known to be on
                yield Hit("who:other side", q.start, q.end)

    def devices(self) -> Iterator[tuple[Someone, Piece]]:
        """ "The phone", "Item 1", "the user of this device": what an examined phone, and whoever
        had it, is called, whether or not a reader took it up."""
        t = self.read.text
        for m in _DEVICE.finditer(t):
            a, b = m.span()
            if not self.at <= a < self.end or _A_NUMBER_NEXT.match(t[b:]):
                continue
            if re.search(r" [a-z]$", m[0]) and self.claim[b - 1].islower():
                continue  # "sent the device a text"
            one = _ONE_DEVICE.search(m[0])
            name = re.sub(r"^(?:the|this|that) ", "", one[0]) if one else m[0]
            q = Piece(a, b, "name", name) if name in self.phones else Piece(a, b, "anyone", m[0])
            yield Someone(a, b, (q,)), q

    def itself(self, x: Someone, q: Piece) -> bool:
        """A phone of the case and not who had it: "the TARGET PHONE", "the phone"; not "Exhibit 4",
        which the case does not know and which may be another phone."""
        said = self.read.text[x.start : x.end]
        whole = bool(_ONE_DEVICE.fullmatch(said))
        return whole and (q.kind == "name" or bool(_THE_PHONE.fullmatch(said)))

    def unread(self) -> Iterator[tuple[Someone, Piece]]:
        """Names on a side of its records that stand in the part and that no reader took up."""
        t, seen = self.read.text, [(x.start, x.end) for x in self.read.people]
        for n in {n for o in self.on for a in o.of(EITHER) for n in (*a.called, *o.held)}:
            if (
                not re.search(r"[a-z]{3}", n)
                or _COUNTED.fullmatch(n)
                or re.search(r"\d|\b(?:phone|item|device)\b", n)
            ):
                continue
            for m in re.finditer(rf"(?<![\w.@-]){re.escape(n)}(?![\w@-]|\.\w)", t[: self.end]):
                a, b = m.span()
                if (
                    a < self.at
                    or any(x < b and a < y for x, y in seen)
                    or not self.claim[a].isupper()
                ):
                    continue
                if re.search(r"[A-Z][\w'’-]* $", self.claim[:a]) or re.match(
                    r" [A-Z]", self.claim[b:]
                ):  # fmt: skip
                    continue  # a word of a longer name, or of what a chat is called
                q = Piece(a, b, "name", n)
                if not self.is_device(q):
                    yield Someone(a, b, (q,)), q

    def told(self, x: Someone) -> bool:
        return any(a <= x.start < b for a, b in self.read.told_at)

    def side(self, x: Someone, q: Piece) -> str:
        """The side a claim gives somebody, by the words beside the name, or ""."""
        t = self.read.text
        left, right = t[: x.start], t[x.end :]
        if re.match(r", whose\b", t[q.end : x.end]):
            right = t[q.end :]
        right = re.sub(r"^ (?:numbers?|phone|accounts?|line|user)\b", "", right)
        if m := _THEIR_PHONE.match(right):
            return EITHER
        if _BY_THEIR_WORD.search(left):
            return SENT
        said = t[x.start : x.end]
        phone = self.is_device(q) or _A_PHONE.search(said) or _ONE_DEVICE.fullmatch(said)
        if phone and (_ON_IT.search(left) or re.match(r" (?:contact|traffic) with\b", right)):
            return EITHER
        if (m := _TO_DO.match(right)) and _USED_IT.search(left) and self.verb(m[1]):
            return SENT  # "used the number 646-555-0133 to text QUILL"
        if _INCLUDED.match(right):
            return EITHER
        if _HAD_ONE.match(right):
            return GOT
        if _USED_BY.search(left) or _HAD_WITH.match(right):
            return EITHER
        if m := _ROW.search(left):  # "incoming | QUILL"
            return SENT if m[1] == "incoming" else GOT
        if re.search(r"(?:^|[|;:.,\0]) ?$", left) and (
            _ROW_FROM.match(right) or _ROW_HEAD.match(right)
        ):
            return SENT
        if re.search(r" (?:-?>|→) $", left) or _TO_IN_ROW.search(left):
            return GOT
        if _TOOK.search(left) and (m := _TO_DO.search(right)):
            return self.verb(m[1]) and (GOT if self.verb(m[1]) == GOT else SENT)
        if _ON_DEVICE.search(left) or phone and (_RECORDS.match(right) or _LOGGED_BY.search(left)):
            return EITHER
        if _RECEIVED_BY.search(left):
            return GOT
        if m := _THEIRS.match(right):
            return SENT
        if _IS_GETTER.search(left):
            return GOT
        if _FROM.search(left) or _IS_SENDER.search(left):
            return SENT
        if _WAS.search(left) and re.match(r"['’]s?(?=[.,;]|$)", right):  # "the text was QUILL's"
            return SENT
        if _BETWEEN.search(left) or _JOINS.search(left) or _ON_WITH.match(right):
            return EITHER
        if _TO.search(left) or _IS_GETTER.search(left):
            return GOT
        if (
            (m := _BEFORE.search(left))
            and (self.verb(m[1]) in (SENT, "gives") or m[1] == "answered")
            and not _A_NOUN.search(left[: m.end(1)])
        ):
            return GOT
        if m := _AND.match(right) or (
            re.search(r"\band (?:the )?$", left) and _THEY.match(right)
        ):  # "QUILL and NOOR had five calls"
            return EITHER
        if m := _WAS_ONE.match(right):
            return GOT if m["got"] else SENT
        m = _ASIDE.match(right)
        if q.kind == "number" and (n := self.beside(x)):
            return n
        rest = right[m.end() :] if m else right
        for c in re.finditer(r"[,)](?= )", right[:160]) if re.match(r",| \(", right) else ():
            n = _VERB.match(right[c.end() :])  # "QUILL, by text on March 4, 2026, told"
            if n and self.verb(n["verb"]):
                rest = right[c.end() :]
                break
        for z in self.read.people:  # "ADEYEMI and LIND each wrote"
            if not phone and x.end < z.start and _AND_NEXT.fullmatch(t[x.end : z.start]):
                m = _VERB.match(t[z.end :])
                if m and not m["be"] and (did := self.verb(m["verb"])):
                    return GOT if did == GOT else SENT
        for z in self.read.people:  # "QUILL called ADEYEMI at 2:02 p.m. and LIND at 2:40 p.m."
            if not (z.end < x.start and z.named and _NO_MORE.match(right)):
                continue
            if _AND_ALSO.fullmatch(t[z.end : x.start]):
                return self.side(z, z.named[0])
        if _LEFT_IT.match(rest) or (m := _NO_ANSWER.match(rest)):
            return GOT
        if _IT_WAS.search(left) and not re.match(r",? (?:who|that)\b", right):
            return SENT
        if m := _VERB.match(rest):
            did = self.verb(m["verb"])
            if m["verb"] == "used" and not m["be"] and (n := _USED_TO.match(rest, m.end())):
                did = self.verb(n[1])  # "QUILL used WhatsApp to text NOOR"
            if m["verb"] in ("answered", "took", "picked") and not m["be"]:
                return GOT if _A_CALL.match(rest, m.end()) else SENT
            if m["be"] and m["verb"].endswith("ing"):
                return did and (GOT if did == GOT else SENT)
            if m["be"] and (n := _SEEN_DOING.match(rest, m.end("be"))):  # "is shown asking"
                return self.verb(n[1]) and (GOT if self.verb(n[1]) == GOT else SENT)
            if m["be"] and did:
                return GOT
            return did and (GOT if did == GOT else SENT)
        if not self.told(x) and x.verb and x.side in (SENT, GOT, EITHER):
            return x.side
        return EITHER if x.side == HOLDS else ""

    def beside(self, x: Someone) -> str:
        """The side of the name a number is set right after: "QUILL, at the number ending in 0133".
        Whether the two are the same account is for pairs()."""
        for z in self.read.people:
            if z.end <= x.start and z is not x and _SET_BESIDE.fullmatch(
                self.read.text[z.end : x.start]
            ):  # fmt: skip
                for y in z.pieces:
                    if y.kind in ("name", "words"):
                        return self.side(z, y)
        return ""

    def verb(self, w: str) -> str:
        if w in _GETS:
            return GOT
        if w in _GIVES:
            return "gives"
        base = {w, w[:-1], w[:-2], w[:-2] + "e", w[:-3], w[:-3] + "e", w[:-3] + "y"}
        if w.endswith(("ed", "ing")):
            base |= {re.sub(r"(.)\1(?:ed|ing)$", r"\1", w)}
        return SENT if base & _list("telling") or w in _TELLS else ""

    def entry(self, n: Piece, d: Piece) -> bool:
        """A contact entry it cites holds both, and it says that they are saved."""
        if not _SAVED.search(self.read.text[self.at : self.end]):
            return False
        for c in self.p.records:
            for name, ident in self.check.conn.execute(
                "SELECT name, identifier FROM contacts WHERE id = ?", (c.id,)
            ):
                if (
                    n.text in self.phones or set(words_of(n.text)) == set(words_of(name or ""))
                ) and re.sub(r"\D", "", ident or "").endswith(d.text):
                    return True
        return False

    def pairs(self) -> Iterator[Hit]:
        """A person and a number in one part: whose it is, unless they are its two sides."""
        qs = list(self.pieces())
        on = self.on
        for x, n in qs:
            for y, d in qs:
                if (
                    n.kind == "number"
                    or d.kind != "number"
                    or self.p.finding == "confirm"
                    or self.is_device(n)
                ):
                    continue
                if n.kind == "words" and (
                    not self.on_record(n) or set(words_of(n.text)) <= self.case
                ):
                    continue
                own = any(d.text in _bare(r.text or "") for r in self.rows)
                if self.is_device(n) or self.entry(n, d) or own:
                    continue
                if any(_is(n, a) and _is(d, a) for o in on for a in o.of(EITHER)):
                    continue
                across = any(
                    any(_is(n, a) for a in o.of(s)) and any(_is(d, a) for a in o.of(r))
                    for o in on for s, r in ((SENT, GOT), (GOT, SENT))
                )  # fmt: skip
                a, b = self.side(x, n), self.side(y, d)
                if across and a and b and (a != b or EITHER in (a, b)):
                    continue
                yield Hit("pair", min(n.start, d.start), max(n.end, d.end))


_SAYS = {
    "person": "{0!r} is a word for a person, and no record it cites says that of anybody",
    "name": "{0!r} is on no side of the records it cites and stands in none of them",
    "who:open": "what the claim has {0!r} do is not read here with certainty, and the records it"
    " cites have that one on a side",
    "who:other side": "the records it cites have {0!r} on the other side, or the claim is not read",
    "doer": "{0!r} stands where the claim says who sent, received, used or owned something, and no"
    " expert tied it to the account on the records it cites",
    "pair": "{0!r} names a person and a number together, and no expert tied the two",
    "deed": "{0!r} says what somebody did, and no message it cites has a word of it",
    "time": "a record it cites holds no usable time, and {0!r} may say when",
}


def problems(check: AnswerCheck, claim: str, parts: Sequence[Part]) -> list[str]:
    """Why an answer is refused for such a word, at most once for each part that is not open."""
    found = [(p, problem(check, claim, p, *check._span(claim, p))) for p in parts
             if p.finding != "open"]  # fmt: skip
    return [f"part {p.words[:60]!r}: {why}" for p, why in found if why]


def problem(check: AnswerCheck, claim: str, p: Part, at: int, end: int) -> str:
    """Why a part that is not open must be, or ""."""
    from core.audit import claim_doer

    w = Words(check, claim, p, at, end)
    for h in (*w.hits(), *claim_doer.hits(w)):
        said = " ".join(claim[h.start : h.end].split())
        why = _SAYS.get(h.rule) or _SAYS[h.rule.split(":")[0]]
        return why.format(said[:80]) + ": make those words a part of their own, open"
    return ""


_LASTS = re.compile(  # "lasting 1 minute 43 seconds"
    r"\b(?:last(?:s|ed|ing)|ran|for|duration(?: of)?|connected)(?: for)?(?: (?:about|roughly"
    r"|only))?(?: (?:\d+|[a-z]+)[ -](?:hours?|minutes?),?(?: and)?)? (?:\d+|[a-z]+) $"
)
_MID = (
    r"(?:the |an? |his |her |their |its |same |phone |number "
    r"|account |contact |user |ending |in |with |of |at |on )*"
)
_THEIR_PHONE = re.compile(
    r"['’]s? (?:\w+ ){0,2}?(?:phones?|numbers?|accounts?|devices?|cell|lines?|handsets?|ipad|tablet"
    r"|contacts?|call log|log|records?|side|end|history|extraction|inbox"
    r"|correspondence|contact)\b"
)
_WRITING = (
    r"(?:texts?|i?messages?|calls?|e-?mails?|repl(?:y|ies)|notes?|words|requests?|voicemails?"
    r"|answers?|responses?|posts?|photos?|pictures?|images?|videos?|files?|links?|lists?|offers?|questions?"
    r"|comments?|attachments?|warnings?|invitations?|traffic|conversations?|chats?|exchanges?"
    r"|threads?|contact|notices?|codes?|news|address)"
)
_THEIRS = re.compile(rf"['’]s? (?:[\w.:-]+ ){{0,4}}?{_WRITING}\b")
_FROM = re.compile(rf"\b(?:from|by) {_MID}$")
_TO = re.compile(rf"\b(?:to|for) {_MID}$")
_BETWEEN = re.compile(r"\b(?:between|among|with)\b[^.;]*?$")
_IS_SENDER = re.compile(
    r"\b(?:senders?|callers?|writers?|authors?|texters?|(?:user|person|one|party|number|account"
    r"|phone|someone|somebody|who(?:ever)?) (?:(?:who|that|which) )?(?:sent|wrote|writing|sending"
    r"|calling|called|told|texted|texting|asked|asking|placed))\b"
    rf"[^.;]*? (?:was|were|is|are),? {_MID}$|\b(?:sender|caller|author|writer),? $"
)
_IS_GETTER = re.compile(
    rf"\b(?:recipients?|receivers?|addressees?|callees?)\b[^.;]*? (?:was|were|is|are),? {_MID}$"
    r"|\b(?:recipient|receiver|addressee),? $"
    r"|\b(?:user|person|one|party|number|account|phone) (?:who|that|which) "
    r"(?:(?:got|received|answered|took|heard)|(?:was|got) (?:asked|told|called|texted|contacted"
    r"|sent))\b[^.;]*? (?:was|is),? $"
)
_WAS_ONE = re.compile(  # "QUILL was the one who texted"
    r",? (?:was|is|were|are)(?: also| [a-z]+ly)? (?:the|an?) (?:(?P<got>recipient|receiver"
    r"|addressee"
    r"|one (?:asked|called|texted|contacted|told)"
    r"|callee)|sender|caller|writer|author|(?:one|person|user|party|individual|number)"
    r" (?:who|that|[a-z]+ing))\b"
)
_IT_WAS = re.compile(rf"\bit (?:was|is) {_MID}$", re.I)
_HAD_ONE = re.compile(
    r",? (?:had|has) (?:an?|the|one) (?:\w+ ){0,2}?(?:text|call|message|e-?mail) from\b"
)
_USED_BY = re.compile(r"\b(?:used by|kept by|belong(?:s|ing) to) (?:the )?$")
_HAD_WITH = re.compile(
    rf" (?:had|has) (?:(?:\d+|{NUMBER}|an?|several|some|many|no|more|fewer|at least|at most"
    r"|only|than) )+"
    r"(?:\w+ ){0,2}?(?:calls?|texts?|messages?|conversations?|exchanges?|contacts?)\b"
)
_ROW = re.compile(r"\b(incoming|outgoing)(?: \w+)? \| $")
_ROW_FROM = re.compile(
    r" (?:-?>|→|to) [^|;.,:]{1,40}?(?: ?[|;:,]| by (?:text|phone|call)\b| re\b|$)"
)
_ROW_HEAD = re.compile(  # "QUILL, 4 March 2026, three weights: 41"
    r", (?:\d{1,2} [a-z]+\.? \d{4}|[a-z]+\.? \d{1,2}, \d{4}|\d{1,2}/\d{1,2}(?:/\d{2,4})?)\b"
)
_ON_IT = re.compile(r"\b(?:on|in|of) $")
_INCLUDED = re.compile(r"['’]s? included\b")
_NOT_TAKEN = r"(?:answer|pick up|decline|ignore|miss|reject|refuse)(?:s|d|ed)?\b"
_NO_ANSWER = re.compile(
    rf" (?:(?:did|does|do) not |(?:didn|doesn|don)['’]t |never ){_NOT_TAKEN}"
    r"(?= [^;]*\bcalls?\b|[.,]|$)"
    rf"| (?:then |also )?{_NOT_TAKEN}"
    r"(?= (?:(?:an?|the|his|her|their|no|one|two|any|that) )?(?:[\w'’+-]+ ){0,2}?calls?\b)"
)
_LEFT_IT = re.compile(r" left [^.;]*?\bcalls?\b[^;]*? unanswered\b")
_USED_IT = re.compile(r"\bused (?:the |an? )?(?:number |account |line |phone )?$")
_NO_MORE = re.compile(r"[.,;]|$| (?:at|on|in|for|from|once|twice|\w+ times)\b")
_A_NOUN = re.compile(  # "the only calls QUILL made"
    rf"\b(?:the|his|her|their|an?|one|that|this|only|any|all|no|these|those|longest|first|last|\d+|{NUMBER})"
    r" (?:(?!to )[a-z]+ ){0,2}?(?:calls?|texts?|messages?)$"
)
_AND_NEXT = re.compile(r",? (?:and|or) (?:the )?")
_TO_IN_ROW = re.compile(r"(?:^|[|;,]) ?[^|;:.,]{1,40} to $")
_TOOK = re.compile(r"\bit took (?:the )?$")
_TO_DO = re.compile(r" to ([a-z]+)\b")
_AND_ALSO = re.compile(
    r"(?: (?:(?:at|around|about|on|in) [^;|]{1,30}?|once|twice|\w+ times))?"
    r"(?:,|,? and|,? or|,? then)(?: then| also)? (?:the )?"
)
_THE_PHONE = re.compile(r"(?:the|this|that) (?:seized |same )?(?:phone|device|handset|cell)")
_KIND = r"(?:phones?|devices?|handset|cell(?:phone)?|smartphone|iphone|ipad|tablet|android|mobile)"
_A_DEVICE = (
    r"(?:(?:the|this|that) "
    r"(?:(?!(?:other|another|second|sending|caller|calling|unknown|user|same|the|an?|his|her|their"
    r"|its|one|each|both|no|any|was|were|is|are|be|been|had|has|have|did|that|which|who|when|where"
    r"|as|and|or|but|of|to|from|by|on|in|at|with|for|into|onto|via|sender|recipient|receiver|texter"
    r"|messages?|texts?|calls?)\b)[a-z]+ ){0,2}?"
    rf"{_KIND}(?: \d{{1,2}}\b)?"
    r"|(?:item|exhibit|device) (?:no\.? ?|number |#)?(?:\d{1,3}[a-z]?|[a-z])\b"
    rf"|(?:(?:target|subject) )?{_KIND} (?:no\.? ?|number |#)?\d{{1,2}}\b)"
)
_ONE_DEVICE = re.compile(_A_DEVICE)
_HAD_IT = r"(?:users?|owners?|holders?|possessors?|operators?|carriers?|bearers?)"
_DEVICE = re.compile(
    rf"(?<![\w'’-])(?:(?:the )?{_HAD_IT} of {_A_DEVICE}"
    rf"|(?:the (?:person|one|party|individual) |whoever |who(?:ever)? )(?:using|with|holding|behind"
    rf"|had|used|held|carried|on) {_A_DEVICE}"
    rf"|{_A_DEVICE}(?:['’]s? (?:\w+ )?(?:{_HAD_IT}|accounts?|lines?|numbers?)| users?| owners?)?)"
    r"(?![\w’'-])"
)
_A_NUMBER_NEXT = re.compile(
    r",? ?(?:numbers? |ending |at |with |using |account |line )?(?:in |the number )?\(?\+?\d{2}"
    r"| (?:numbers?|calls?|records?|logs?|conversations?|bills?)\b"
    r"|(?: \([^)]*\))?(?:,? (?:call |message |text )?(?:log|records?|extraction)\b|:)"
)
_JOINS = re.compile(rf"\b(?:connect|link|join)(?:s|ed|ing)? {_MID}$")
_ON_WITH = re.compile(  # "QUILL stayed on the line with NOOR"
    r" (?:was|were|is|are|stayed|got|had been|remained) (?:on|in) (?:the|an?) (?:\w+ ){0,2}?"
    r"(?:line|phone|call|contact|touch)\b[^.;]{0,30}? with\b"
)
_SEEN_DOING = re.compile(r"(?:seen|shown|heard|recorded|found|caught|noted) ([a-z]+ing)\b")
_BY_THEIR_WORD = re.compile(  # "according to QUILL," and "…," wrote QUILL
    r"\baccording to (?:the )?$|[\0\"”][,.!?\"” ]* (?:wrote|said|says|asked|replied|answered"
    r"|texted) $",
    re.I,
)
_USED_TO = re.compile(r" [^.;]{1,40}? to ([a-z]+)\b")
_SAVED = re.compile(
    r"\b(?:labell?ed|holds?|held|named|saves?|saved|stores?|stored|lists?|listed|entry|contacts?)\b"
)
_SET_BESIDE = re.compile(
    r"[\"”’,( ]*(?:(?:at|using|on|from|with|by|the|an?|user|account|phone|telephone|contact|number"
    r"|id|username|ending|in|whose|is|ends)[ :]+)*"
)
_ON_DEVICE = re.compile(  # "the call log of QUILL", and not "the log shows a text from QUILL"
    r"\b(?:(?:logs?|records?|data|contacts?|book|list|extraction|review|history)"
    r"(?: (?:on|of|from|for|in)|(?: (?:extracted|taken|recovered|kept|stored|found))"
    r" (?:on|from|in))|(?:stored|found|kept|saved|recorded|logged|present)(?: [a-z]+){0,2}?"
    r" (?:on|in)) (?:the |an? )?$"
)
_A_PHONE = re.compile(r"['’]s? (?:\w+ )?(?:phone|device|handset|iphone|cell)$")
_LOGGED_BY = re.compile(r"\b(?:logged|recorded|registered|stored|saved) by (?:the )?$")
_RECORDS = re.compile(
    r"(?: (?:also|then|again|later))? (?:logged|logs|shows?|showed|register(?:s|ed)|record(?:s|ed)"
    r"|lists?|contains?|holds?|held|reflects?|stores?|stored|saves?|was used)\b"
)
_RECEIVED_BY = re.compile(r"\b(?:received|missed|answered|picked up|seen|read) by (?:the )?$")
_WAS = re.compile(r"\b(?:was|were|is|are) $")
_A_CALL = re.compile(
    rf" (?:up\b|it\b|(?:(?:an?|the|his|her|their|no|\d+|{NUMBER}|[\w+-]+['’]s) )?"
    r"(?:[a-z-]+ ){0,2}?calls?\b)"
)
_BEFORE = re.compile(rf"\b([a-z]+)(?: back| again| also| then)? {_MID}$")
_TOGETHER = (
    r"(?:had|exchanged|shared|spoke|talked|chatted|texted|messaged|called|wrote|wished|were|made"
    r"|traded|swapped|sent|discussed|communicated|corresponded|stayed|was)\b(?=[^.;]*\b"
    r"(?:each other|one another|calls?|contact|touch|conversations?|messages|texts|together|with"
    r"|on)\b)"
)
_SETTLED = r"(?:settled|arranged)\b"
_THEY = re.compile(rf",? (?:{_SETTLED}|{_TOGETHER})")
_AND = re.compile(rf",? and [^.;]{{1,60}}? (?:{_SETTLED}|{_TOGETHER})")
_ASIDE = re.compile(r",? ?(?:[,(][^.;]{1,80}?[,)])(?= )")
_VERB = re.compile(
    r",? (?:(?:had|has|have|then|also|later|again|first|next|once|twice|did|does|do|not|never|only"
    r"|just|would|will|could|can|who|and|each|both|[a-z]+ly) )*"
    r"(?P<be>(?:was|were|is|are|got(?! (?:an?|the"
    r"|his|her|their|\d|[a-z]+ (?:texts?|calls?|messages?)))|been|being) "
    r"(?:(?:then|also|later|again|first|next|not|never|only|just|[a-z]+ly) )*)?(?P<verb>[a-z]+)\b"
)
_GETS = frozenset(
    "got received receives gets heard hears learned learnt read saw receiving getting hearing"
    " missed answered".split()
)
_GIVES = frozenset(
    "sent sends sending gave gives giving forwarded passed shared showed offered sold lent"
    " brought owed paid texted".split()
)
_TELLS = frozenset(
    "reach text call message phone email dial ring send write returned returns"
    " sent sends sending texted texts texting messaged messages messaging emailed emails"
    " emailing called calls calling phoned phones phoning dialed dialled dialing rang told said"
    " wrote written placed made makes tried reached shared shares passed forwarded turned asked"
    " gave gives put set raised wished spoke began started initiated attached posted reacted"
    " wanted needed facetimed went got".split()
) - {"got"}
