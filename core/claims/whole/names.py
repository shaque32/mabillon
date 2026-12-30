from __future__ import annotations

import re

from core.claims import extract as ex
from core.claims import written
from core.claims.places import Place
from core.claims.whole.claim import Claim, _places, content, lacking, unquoted
from core.claims.whole.dates import Day, days_in
from core.claims.whole.document import Doc, sentences, shown
from core.claims.whole.sources import _definitions, _whole_token, borrowed
from core.claims.whole.who import (
    _ACCOUNT,
    _NOT_A_NAME,
    _TELEPHONE,
    _TITLE_WORD,
    Who,
    _seven,
    same_name,
)
from core.claims.whole.words import _quoted_spans, fold

_CAP = r"(?![a-z\u00df-\u00f6\u00f8-\u00ff])[^\W\d_]"  # a letter that is no small one


_NAME_WORD = rf"{_CAP}[\w-]*(?:[’'](?!s\b)\w+)*"


_NAMES = re.compile(
    rf"(?<![\w@$])(?:{_CAP}\.\s?)*{_NAME_WORD}(?:\s+(?:{_CAP}\.(?=\s)|{_NAME_WORD}|(?:de|la|van|der|von|bin|al|del|dos|di)(?=\s+{_CAP})))*"
)


_MAKES = (
    r"(?:iPhone|iPad|MacBook|Motorola|Samsung|Galaxy|Google\s+Pixel|Pixel|Nokia|OnePlus|Huawei"
    r"|Xiaomi|ZTE|TCL|LG)"
)


_MAKE = re.compile(
    rf"(?<!\w){_MAKES}(?:\s+(?:{_MAKES}|[A-Z]?\d{{1,2}}[A-Z]?|Pro|Max|Plus|Mini|Ultra|X[RS]?|SE|Note|Edge|Moto)\b)*",
    re.I,
)


_KIN = (
    r"(?:wife|husband|spouse|brother|sister|mother|father|mom|dad|son|daughter|girlfriend"
    r"|boyfriend|cousin|uncle|aunt|friend|roommate|neighbou?r|partner|lawyer|ex)"
)


_HIS = (
    rf"(?:(?:own|cell|mobile|cellular|front|back|left|right|personal|billing)\s+)*(?:phones?|iphone|ipad|telephones?|handset|device|numbers?|account|home|house|apartment"
    rf"|residence|car|vehicle|truck|bedroom|backpack|purse|pocket|hand|driver['’]s|license|arrest|statement|interview|voice|face|name|birthday|messages?|texts?|calls?|contacts?|{_KIN})"
)


_DOES = (
    r"(?:told|said|stated|admitted|denied|explained|recalled|replied|answered|texted|called|wrote|asked|handed|drove|walked|lives|lived|works|worked|goes|used|uses|carried|sent|thinks|believes"
    r"|was\s+(?:driving|arrested|interviewed|booked|shot|killed|seen|identified|using|carrying|the\s+(?:driver|passenger))|is\s+(?:the|a|an)\s+(?:user|suspect|brother|sister|wife|husband))"
)


_OF_HIM = (
    r"(?:arrested|interviewed|told|asked|met|identified|recognized|questioned|charg(?:ed|ing)|(?:seized|taken|took)\s+from|spoken?\s+(?:with|to)|belong\w*\s+to|attribut\w+\s+to"
    r"|subscribed\s+to|in\s+the\s+name\s+of|registered\s+to|between|sent)"
)


_NO_PERSON = re.compile(
    r"\b(?:Inc|LLC|Ltd|Co|Corp|Company|Bank|Union|Cellular|Mobile|Wireless|Communications?|Telecom|Records?|Maps|Road|Rd|Streets?|St|Avenue|Ave|Drive|Lane"
    r"|Highway|Hwy|Interstate|Route|Boulevard|Blvd|County|City|States?|District|Court|Office|Department|Police|Sheriff|Unit|Division|Task|Force|Bureau"
    r"|Agency|Administration|Laboratory|Lab|Station|Storage|Supply|Logistics|Brothers|Bros|Farms?|Church|School|Hospital|Hotel|Motel|Inn|Park|Mall"
    r"|Cent(?:er|re)|Bar|Grill|Market|Stores?|Shop|Pharmacy|Towers?|Sectors?|Tables?|Exhibits?|Part|Section|Phones?|Telephones?|Accounts?|Devices?|Items?"
    r"|Numbers?|Target|Apps?|Cash|Pay|Google|Apple|Time|Eastern|Central|Mountain|Pacific|Daylight|Standard|Affidavit|Complaint|Warrant|Report|Case|Service"
    r"|Postal|University|College|Jail|Prison|Apartments?|Building|Plaza|River|Lake|Heights|North|South|East|West|Act|Code|Government|Grand|Jury|ID|SIM|IMEI"
    r"|GPS|IP|SMS|MMS|PIN)\b",
    re.I,
)


_I = re.compile(
    r"\b(?:I|[Mm]e|[Mm]y|[Mm]ine|[Ww]e|[Uu]s|[Oo]ur|(?i:affiant|undersigned|writer|R/O|this\s+(?:officer|detective|agent|deputy|examiner|investigator)))\b"
)


_HE = re.compile(r"\b(?:he|she|him|her|his|hers|they|them|their)\b", re.I)


_THINKS = re.compile(
    r"\s+(?:believes?|thinks?|states?|says?|concludes?|suspects?|reads?|notes?|does\s+not|cannot)\b",
    re.I,
)  # the writer's own view, told of him by name


_HE_THINKS = re.compile(rf"\b(?:he|she|they)\b(?:\s+\w+)?{_THINKS.pattern}", re.I)


_LABELLED = re.compile(
    rf"(?P<phone>\b(?:(?:cell|tele|smart)?phones?|cell|devices?|handsets?|tablets?|laptops?|computers?)\b|{_MAKE.pattern})"
    r"|\b(?:saved|listed|contacts?|named?|names|nicknamed?|known|goes|sources?|informants?|witness|victim|officer|agent|m[ae]n|wom[ae]n|person)\b",
    re.I,
)


def _like(words: str) -> str:
    """A pattern for these words with any kind of apostrophe, dash and white space."""
    return r"\s+".join(
        re.sub(r"\\?-", "[-‐‑‒–—−]", re.escape(w)).replace("'", "['’‘ʼ′`´]")
        for w in fold(words).split()
    )


def _labels(doc: Doc) -> dict[str, str]:
    """The labels and saved names the document gives, and what each stands for: a person, a phone,
    an account, or ""."""
    if doc.kinds is None:
        doc.kinds = {}
        for label, x in _definitions(doc):
            words = fold(x.words)
            ahead = words[: max(0, words.lower().find(label.lower()))][-90:]
            if re.search(r"account|profile|channel|wallet", label, re.I):
                kind = "account"
            elif re.search(
                r"phone|\bcell|device|handset|number|\bsim\b|tablet|laptop|computer|ipad",
                label,
                re.I,
            ) or _MAKE.search(label):
                kind = "phone"
            else:  # the nearest word before it that tells
                sign = [m for m in _LABELLED.finditer(ahead)][-1:]
                near = [m[0] for m in _NAMES.finditer(ahead) if m.end() > len(ahead) - 25]
                follows = (
                    near
                    and not _NO_PERSON.search(near[-1])
                    and re.search(r"[,(]\W*(?:hereinafter|hereafter|the)?\W*$", ahead, re.I)
                )
                kind = (
                    ("phone" if sign[0]["phone"] else "who")
                    if sign
                    else "who"
                    if follows and re.match(_CAP, label)
                    else ""
                )
            doc.kinds.setdefault(label, kind)
    return doc.kinds


def _somebody(doc: Doc, name: str) -> bool:
    """The document speaks of the bearer of this name as of a person."""
    last = _like(name.split()[-1])
    if _NO_PERSON.search(name) or not re.search(
        rf"(?<!\w){last}(?!\w)", " ".join(e.text for e in doc.entries.values()), re.I
    ):
        return False
    if last not in doc.somebody:
        few = rf"(?:[\w.’'-]+\s+){{0,2}}?{last}(?!\w)"
        rx = re.compile(
            rf"(?<!\w)(?:{_TITLE_WORD}s?\.?\s+{few}|{last}['’]s?\s+{_HIS}\b|{last},?\s+(?:(?:had|has|then|later|also|again)\s+)?{_DOES}\b|{_OF_HIM}\s+{few}"
            rf"|{last},\s+(?:(?:his|her|their|a|the)\s+(?:[\w-]+\s+){{0,2}}?{_KIN}\b|(?:age\s+)?\d\d\b(?![/:\d])|hereinafter)|(?:/s/|\bI,|\bmy\s+name\s+is|a/?k/?a)\s*{few}"
            rf"|{last}\s+\([\"“]{last}[\"”])",
            re.I,
        )
        doc.somebody[last] = any(_whole_token(name.split()[-1], w) for w in doc.called) or any(
            rx.search(e.text) for e in doc.entries.values()
        )
    return doc.somebody[last]


def _bearers(doc: Doc, last: str) -> set[str]:
    """The first names the document writes with a surname."""
    out = set()
    for e in doc.entries.values():
        letters = [ch for ch in e.text if ch.isalpha()]
        if len(letters) > 40 and sum(ch.isupper() for ch in letters) > 0.6 * len(letters):
            continue  # all in capitals: no name can be told from the words before it
        for m in re.finditer(
            rf"((?:{_NAME_WORD}\s+(?:{_CAP}\.\s+)?){{1,3}})(?i:{_like(last)})(?!\w)|(?<!\w)(?i:{_like(last)}),\s+({_NAME_WORD})(?=\s+{_CAP}|\s*$)",
            e.text,
        ):
            words = [
                w
                for w in (m[1] or m[2]).split()
                if not _NOT_A_NAME.fullmatch(w)
                and w.lower() not in ex._OPENERS
                and len(w.strip(".")) > 1
            ]
            out |= {words[0].lower()} if words else set()
    return out


def _writes_it(doc: Doc, last: str) -> bool:
    """The document is by the bearer of this surname."""
    if last not in doc.writers:
        n = (
            rf"(?:(?:{_NAME_WORD}|{_CAP}\.|the|same|an?|of|and|with)\.?,?\s+)"
            rf"{{0,6}}?(?i:{_like(last)})(?!\w)"
        )
        rx = re.compile(
            rf"\bI(?:,|\s+am)\s+{n}|\b(?i:my\s+name\s+is|affidavit\s+of|statement\s+of|(?:prepared|submitted|written|reported)\s+by)\s+{n}"
            rf"|\b(?i:affiant|undersigned|writer|author|R/O|reporting\s+(?:officer|detective)|detective|investigator|examiner|officer|by|report\s+[\w-]+)\s*[:,]\s*{n}"
            rf"|/s/\s*{n}(?![^/]{{0,60}}(?i:judge|magistrate|notary|clerk))|(?i:{_like(last)})\W{{1,3}}(?i:affiant)\b"
        )
        doc.writers[last] = any(rx.search(e.text) for e in doc.entries.values())
    return doc.writers[last]


def _things(doc: Doc) -> int:
    """How many phones, numbers and accounts the document names."""
    if doc.things is None:
        whole = "\n".join(e.text for e in doc.entries.values())
        doc.things = len(
            {_seven(m[0]) for m in _TELEPHONE.finditer(whole)}
            | {m[0].lower() for m in _ACCOUNT.finditer(whole) if not days_in(m[0])}
            | {fold(m[0]).lower() for m in _MAKE.finditer(whole)}
            | {x for x, kind in _labels(doc).items() if kind in ("phone", "account")}
        )
    return doc.things


def named(doc: Doc, c: Claim) -> list[Who]:
    """The persons, phones, numbers and accounts that the claim names and its own entry does not
    write: somebody has told from another entry who "he" or "the defendant" is and which phone "the
    phone". Not among them: the writer for an "I", the full name of the only bearer of a surname,
    and a phone or number when the document has no other."""
    key = (c.p, c.pieces, c.text)
    if key not in doc.whos:
        doc.whos[key] = _named(
            doc,
            c.text,
            doc.entries[c.p].text,
            " ".join(doc.entries[c.p].piece(n) for n in c.pieces),
        )
    return doc.whos[key]


def _named(doc: Doc, text: str, own: str, said: str) -> list[Who]:
    labels, found = _labels(doc), []
    known = {x.lower() for x in labels}
    spans = [
        (a, b) for a, b in _quoted_spans(text) if fold(text[a:b]).strip('" .,').lower() not in known
    ]  # what a message says is no name of the claim's

    def see(s: int, e: int, kind: str, here: bool) -> None:
        if s < e and not any(s < b and a < e for a, b in spans):
            spans.append((s, e))
            if kind and not here and (kind == "who" or _things(doc) > 1):
                found.append(Who(s, e, text[s:e], kind))

    for label in sorted(labels, key=len, reverse=True):
        for m in re.finditer(rf"(?<![\w@]){_like(label)}(?!\w)", text, re.I):
            if " " in label or not text[m.start()].islower():
                see(m.start(), m.end(), labels[label], _whole_token(label, own))
    mine = {k for *_, k in written.labels(own)}
    for m in written.LABEL.finditer(text):  # "Device B"
        see(m.start(), m.end(), "phone", {k for *_, k in written.labels(m[0])} <= mine)
    mine = {_seven(m[0]) for m in _TELEPHONE.finditer(own)}
    for m in _TELEPHONE.finditer(text):
        see(m.start(), m.end(), "number", _seven(m[0]) in mine)
    for m in _ACCOUNT.finditer(text):
        see(
            m.start(),
            m.end(),
            "" if days_in(m[0]) else "account",
            fold(m[0]).lower() in fold(own).lower(),
        )
    for m in _MAKE.finditer(text):
        see(
            m.start(),
            m.end(),
            "phone",
            any(
                _whole_token(w, own)
                for w in m[0].split()
                if w.isalpha() and len(w) > 2 and w.lower() != "google"
            ),
        )
    for m in _NAMES.finditer(text):
        run: list[re.Match] = []
        for w in [*re.finditer(r"\S+", m[0]), None]:
            bare = w[0].strip(".,") if w else ""
            if (
                w
                and not _NOT_A_NAME.fullmatch(w[0])
                and not (not run and bare.lower() in ex._OPENERS)
            ):
                run.append(w)
                continue
            while run and run[-1][0].endswith("."):
                run.pop()
            if run:
                a, b = m.start() + run[0].start(), m.start() + run[-1].end()
                name = " ".join(x[0] for x in run)
                last, words = run[-1][0], [x[0].strip(".") for x in run]
                there = [_whole_token(x, own) for x in words if len(x) > 1]
                if _somebody(doc, name):
                    here = (
                        all(there)
                        or there[-1:] == [True]
                        and (len(_bearers(doc, last)) < 2 or any(there[:-1]))
                        or (
                            _writes_it(doc, last)
                            and (
                                _I.search(said) is not None
                                or not _HE.search(said)
                                or not _HE_THINKS.search(said)
                                and (
                                    _THINKS.match(text, b) is not None
                                    or re.search(
                                        r"\b(?:shows?|tells?|indicates?\s+to|suggests?\s+to|according\s+to)\s+(?:[\w.]+\s+){0,2}$",
                                        text[:a],
                                    )
                                    is not None
                                )
                            )
                        )
                    )
                    see(a, b, "who", here)
            run = []
    return sorted(found, key=lambda x: x.s)


_IS = (
    r"(?:is|was|aka|a/k/a|alias|known\s+as|goes\s+by|nicknamed|identified\s+as|hereinafter"
    r"|hereafter|referred\s+to(?:\s+as)?|(?:saved|listed)\s+(?:as|under))"
)


_ONE = re.compile(
    rf"(?=[^)]*$)(?=.*(?:[(\"]|\b{_IS}(?!\w)))(?:[\s\"'(,.:#+\d-]|\b(?:{_IS}|also|the|an?|bearing|assigned|call|cell|cellular|telephone|phone|number|no|imei|serial)(?!\w))*$",
    re.I,
)


_THOUGHT = re.compile(
    r"\b(?:believ\w+|suspect(?:s|ed)?|think|thinks|thought|may|might|could|appears?|seems?|likely|probably|possibly|perhaps|maybe|alleged\w*|if|whether|not)\b",
    re.I,
)


def tied(doc: Doc, mine: str, his: str) -> bool:
    """Two names that the document says are of one person, phone or account: "Oz is Quiroz", a
    Samsung (“TARGET PHONE 2”). Where it only thinks so, the claim that keeps to the name in
    quotation marks is the careful one."""
    out = False
    for e in doc.entries.values():
        f = fold(e.text)
        if not (_whole_token(mine, f) and _whole_token(his, f)):
            continue
        for s, t in sentences(f):
            words = f[s:t]
            for a, b in ((mine, his), (his, mine)):
                for x in re.finditer(rf"(?<!\w)(?<!of )(?<!for ){_like(a)}(?!\w)", words, re.I):
                    y = re.search(
                        rf"(?<!\w){_like(b)}(?!\w)(?!'s)", words[x.end() : x.end() + 120], re.I
                    )
                    if y and _ONE.match(words[x.end() : x.end() + y.start()]):
                        if not _THOUGHT.search(words):
                            return True
                        out = out or any(
                            fold(e.text[i:j]).strip('" .,').lower() == fold(mine).lower()
                            for i, j in _quoted_spans(e.text)
                        )
    return out


_OPEN = re.compile(
    r"\W*(?:open|unclear|unknown|unsettled|undetermined|ambiguous|either|cannot|can['’]t|nobody|none|no\s+one|not\s+(?:\w+\s+)?(?:said|given|stated|clear|settled|named|known)"
    r"|the\s+document\s+(?:does\s+not|doesn['’]t|gives\s+no|leaves))\b",
    re.I,
)


def understood(doc: Doc, words: str, of: Who) -> tuple[bool, Who | None]:
    """What a reader wrote for a hidden name: (True, the name), (True, None) for "open", and
    (False, None) for words that name nothing of that kind."""
    if not words or _OPEN.match(words):
        return bool(words), None
    words = re.split(r"\bnot\b|;", words)[0]
    found = [w for w in _named(doc, words, "", "he") if w.kind == of.kind]
    if not found and of.kind != "number":  # a name that code takes for none, if the document has it
        found = [
            Who(0, 0, w, of.kind)
            for w in (
                [m[0] for m in _NAMES.finditer(words)]
                if of.kind == "who"
                else [words.strip(' .,“”"')]
            )
            if len(w) > 1
            and not _TELEPHONE.fullmatch(w)
            and any(_whole_token(w, e.text) for e in doc.entries.values())
        ]
    if not found:
        return False, None
    if re.search(r"\b(?:or|either)\b", words) and any(
        not same_name(found[0].name, w.name) for w in found[1:]
    ):
        return True, None
    if any(
        same_name(of.name, w.name)
        or tied(doc, of.name, w.name)
        or of.kind == "who"
        and tied(doc, of.name.split()[-1], w.name.split()[-1])
        for w in found
    ):
        return True, Who(0, 0, of.name, of.kind)
    return True, Who(0, 0, found[0].name, of.kind)


def veiled(doc: Doc, text: str, hidden: list[Day | Who], quoted: bool = False) -> str:
    """The text without the days and names that a reader is to find himself."""
    gone = [
        (d.s, d.e, "⟦a day⟧")
        for d in days_in(text, quoted)
        if any(isinstance(h, Day) and d.days & h.days for h in hidden)
    ]
    if any(isinstance(h, Who) for h in hidden):
        kinds = {
            "who": "⟦a person⟧",
            "phone": "⟦a phone⟧",
            "number": "⟦a number⟧",
            "account": "⟦an account⟧",
        }
        gone += [
            (w.s, w.e, kinds[w.kind])
            for w in _named(doc, text, "", "he")
            if any(isinstance(h, Who) and same_name(h.name, w.name) for h in hidden)
        ]
    for s, e, word in sorted(gone, reverse=True):
        text = text[:s] + word + text[e:]
    return text


def taken(doc: Doc, c: Claim) -> list[Day | Who]:
    """What two readers must have read alike, each for himself, before the claim may say it: the
    days its own sentences do not write, and the persons, phones, numbers and accounts its own
    entry does not."""
    return [*borrowed(doc, c), *named(doc, c)]


def held_by(f: Day | Who, words: str) -> bool:
    """The words write this day, or this name."""
    if isinstance(f, Day):
        return any(d.days & f.days for d in days_in(words, quoted=True))
    if f.kind == "number":
        return _seven(f.name) in {_seven(m[0]) for m in _TELEPHONE.finditer(words)}
    if f.kind == "who":
        return _whole_token(re.sub(r"['’]s?$", "", f.name).split()[-1], words)
    return re.search(rf"(?<!\w){_like(f.name)}(?!\w)", words, re.I) is not None


def _prune(doc: Doc, c: Claim) -> None:
    """Take away a place that gives the claim nothing its own paragraph does not."""
    own = doc.entries[c.p].text
    mine, days = content(own), borrowed(doc, c)
    kept = list(c.cites)
    for x in sorted(kept, key=lambda x: x.by == "reader"):
        rest = [y for y in kept if y is not x]
        gives = content(c.text) & content(x.words) - mine
        dated = [d for d in days if any(d.days & m.days for m in days_in(x.words))]
        if x.by == "code":
            gives = gives - {w for y in rest for w in content(y.words)}
            dated = [
                d
                for d in dated
                if not any(
                    d.days <= m.days
                    and None in (d.year, m.year)
                    or d.days <= m.days
                    and d.year == m.year
                    for y in rest
                    for m in days_in(y.words)
                )
            ]
        if not gives and not dated:
            left = [Place("name", "", "", (), y.words) for y in rest]
            if not any(lacking(c.text, own, left)) and len(
                ex.names_not_in(c.text, ex.source(own, left))
            ) <= len(ex.names_not_in(c.text, ex.source(own, _places(c)))):
                kept = rest
    c.cites = kept


_BELIEF = re.compile(
    r"\b(?:I|affiant|we)\s+(?:\w+\s+){0,2}?(?:believes?|suspects?|thinks?|assumes?|infers?|conclude[sd]?|understands?)\b"
    r"|\bin\s+(?:my|affiant's)\s+(?:opinion|view|judgment)\b|\b(?:my|affiant's)\s+(?:belief|opinion|view|reading)\b",
    re.I,
)


_BELIEF_KEPT = re.compile(
    r"\b(?:believ|suspect|think|thought|assum|infer|conclu|understand|opinion|view|judg|belief|reads?\b|reading|takes?\b|took\b|interpret|attribut)",
    re.I,
)


_THING = (
    r"(?:(?:cell|mobile|cellular|text|voice)\s+)?(?:phones?|telephones?|handsets?|devices?|numbers?|accounts?|messages?|texts?|calls?"
    r"|voicemails?|chats?|threads?|conversations?|exchanges?|photos?|photographs?|pictures?|images?|videos?|posts?|records?|contacts?"
    r"|men|women|man|woman|person|parties|suspects?|callers?|users?)"
)


_SAYS_WHICH = (
    r"(?!\s*(?:[\"“(\d+@$#,]|(?-i:[A-Z])|(?:messages?|calls?|numbers?|as|that|which|who|whose|from|to|of|between|behind|with|at|on|in|ending|numbered|named"
    r"|called|saved|sent|taken|found|seized|used|recovered|registered|listed|made|placed|left|records?|logs?|numbers?|greetings?|bills?|data"
    r"|company|companies|extractions?|settings?|application|apps?)\b))"
)


_POINTS = re.compile(
    rf"^(?:he|she|they|it|his|her|their|this|these|those)\b"
    rf"|\b(?:that|the\s+(?:same|following|previous|next|other))\s+(?:day|night|morning|evening|afternoon|date|week|month|{_THING})\b{_SAYS_WHICH}"
    rf"|\b(?:both|either|(?:the|these|those)\s+(?:two|three|four))\s+(?:of\s+(?:the|these|those)\s+)?{_THING}\b{_SAYS_WHICH}"
    r"|\b(?:paragraphs?|rows?|lines?|footnotes?|pages?)\s+\d+\b|\b(?:listed|described|quoted|shown|mentioned)\s+(?:above|below|earlier)\b",
    re.I,
)


_BARE = re.compile(rf"\b(?:the|this|these|those)\s+{_THING}\b{_SAYS_WHICH}", re.I)


_NAMED_BEFORE = re.compile(
    r"[\"“]|\d{4}|\d:\d\d|\b[A-Z]{2,}\b|\b(?:iPhone|iPad|Samsung|Galaxy|Motorola|Pixel|Nokia|OnePlus|Huawei|Android)\b"
)


_DAY_OF = re.compile(
    r"\b(?:day|date|night|morning|afternoon|evening|week|weekend)\s+(?:of|after|before)\s+(?:the|his|her|their|that|this|[A-Z][\w-]+[’']s?)"
    r"\s+(?:[\w-]+\s+){0,2}?[\w-]+\b|\b(?:on|by|since|until|before|after)\s+(?:that|the\s+same)\s+(?:day|night|date|morning|afternoon|evening)\b",
    re.I,
)


_EVENT = re.compile(
    r"\b(?:the|this|that|these|those)\s+(?:fires?|shootings?|robber(?:y|ies)|burglar(?:y|ies)|homicides?|murders?|killings?|crash(?:es)?|collisions?"
    r"|assaults?|attacks?|thefts?|break-ins?|sales?|buys?|purchases?|deals?|meetings?|deliver(?:y|ies)|trips?|arrests?|transfers?|payments?"
    r"|shipments?|incidents?|offen[sc]es?|transactions?)\b(?!\s*(?:[\"“(\d+@$#]|(?-i:[A-Z])|(?:that|which|who|whose|of|between|with|at|on|in|from|to"
    r"|near|outside|behind|inside|by|for)\b))",
    re.I,
)


def vague(text: str) -> list[str]:
    """Words that lean on something the claim itself does not name before them."""
    bare = unquoted(text)
    out = [
        m[0]
        for m in _POINTS.finditer(bare)
        if not (
            m[0].lower().startswith("the same")
            and re.search(r"\b(?:is|are|was|were|be|been)\s+$", bare[: m.start()])
        )
    ]
    out += [
        m[0]
        for m in _DAY_OF.finditer(bare)
        if not days_in(bare[max(0, m.start() - 45) : m.end() + 30])
    ]
    out += [m[0] for m in _BARE.finditer(bare) if not _NAMED_BEFORE.search(bare[: m.start()])]
    out += [m[0] for m in _EVENT.finditer(bare) if not days_in(bare)]
    return list(dict.fromkeys(out))


_RECORDS = (
    r"(?:records?|returns?|reports?|logs?|extractions?|downloads?|bills?|statements?|data"
    r"|printouts?)"
)


_SOURCE = re.compile(
    rf"\b(?:according\s+to|per|as\s+shown\s+(?:in|by)|based\s+on)\s+(?:[\w.&’'-]+\s+){{0,5}}?{_RECORDS}\b(?:\s+(?:produced|provided|received|obtained|kept)\s+(?:by|from)\s+[\w.&’'-]+)?"
    rf"|(?:\b[\w.&’'-]+\s+){{0,4}}\b{_RECORDS}\s+(?:for\s+[^,.;]{{1,40}}?\s+)?(?:(?:also|further|then)\s+)?(?:show|list|reflect|indicate|reveal|state|hold|contain|put|place|give)s?\b",
    re.I,
)


_SOURCE_KEPT = re.compile(
    rf"\b(?:{_RECORDS}|according\s+to|lists?|told|stated|said|says?|believes?|thinks?|suspects?|cannot|affiant|found\s+no|extract\w*)\b",
    re.I,
)


_TITLE = re.compile(
    r"\b(?:tables?|exhibits?|figures?|charts?|logs?|attachments?|appendi(?:x|ces)|records?|summary|extract\w*|messages?|calls?)\b",
    re.I,
)


_TOLD = re.compile(
    r"(?<!affiant )(?<!officer )(?<!writer )\b(?:told|stated|said|explained|admitted|advised"
    r"|claimed|denied|reported|confirmed|recalled)\b",
    re.I,
)


_TALK = re.compile(
    r"\b(?:interview\w*|spoke|told|stated|said|met\s+with|statements?|advised|admitted|questioned|I\s+called|called\s+(?:me|back))\b",
    re.I,
)


def before(doc: Doc, c: Claim, back: int) -> list[tuple[int, int]]:
    """The pieces a reader has just come through when he gets to the claim's: those of its entry,
    nearest first, then those of the entries before it."""
    out = [(c.p, n) for n in range(max(c.pieces), 0, -1)]
    at = doc.order.index(c.p)
    for i in reversed(doc.order[max(0, at - back) : at]):
        out += [(i, n) for n in range(len(doc.entries[i].pieces), 0, -1)]
    return out


def source_of(doc: Doc, c: Claim) -> str | None:
    """The source named in the claim's sentence or before it in its entry, or over its table, when
    the claim gives none."""
    if _SOURCE_KEPT.search(unquoted(c.text)):
        return None
    rows = doc.entries[c.p].rows
    for i, n in before(doc, c, 10 if rows else 0):
        t = shown(doc.entries[i].piece(n))
        if (m := _SOURCE.search(t)) and not re.search(r"\bno\b", m[0], re.I):
            return f"“{m[0].strip()}” ({i}.{n})"
        if i != c.p and not doc.entries[i].rows:  # the title or the sentence over the table
            return (
                f"“{t[:120]}” ({i}.{n})"
                if _TITLE.search(t) and re.search(rf"\b{_RECORDS}\b", t, re.I)
                else None
            )
    return None


def said_when(doc: Doc, c: Claim) -> str | None:
    """A day given for a talk in the claim's entry or the one before, when the claim tells what
    somebody said and no day."""
    text = unquoted(c.text)
    if not _TOLD.search(text) or days_in(text):
        return None
    for i, n in before(doc, c, 1):
        t = doc.entries[i].piece(n)
        if _TALK.search(t) and days_in(t):
            return f"“{shown(t)[:120]}” ({i}.{n})"
    return None
