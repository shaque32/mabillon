"""The hedges and limits a proposed claim lost on the way from its paragraph.

The re-test of 2026-12-24 found claims that dropped a limit ("no outgoing calls, SMS messages or
other user-generated messages" became "no SMS messages") and one that said the opposite of its
sentence. The model only proposes; here code compares each claim with the sentence it came from
and names the words the claim left out: a "not" or "none of", an "about" or "at least" before the
same number, "only", whose belief or statement it is, and, for a count or an absence, the period,
the app, the phone and what the data covers. It also names a message the claim quotes only part of
when the rest says "not", "only" or "if".

Nothing is dropped and no text is changed. The Set up page marks the claim with the words, and
Accept all leaves it to the expert (core/claims/left_out.py). It reads closed lists of words, so
it can mark a claim that is right as written, and a limit put in other words can be missed.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Set
from dataclasses import dataclass
from typing import Literal

from core.claims import extract, guard, safe_type
from core.contracts import ClaimType
from core.timeline.stated import sentences


@dataclass(frozen=True)
class Limit:
    kind: Literal["lost", "added", "cut", "quote"]
    # lost: the paragraph's words; added: the claim's; cut: how the sentence starts; quote: the
    # whole message the claim quotes a part of
    words: str


_NUM = (
    r"(?:\d[\d,.:/]*\d|\d|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen"
    r"|fourteen|fifteen|sixteen|seventeen|eighteen|nineteen|twenty|thirty|forty|fifty|sixty|half"
    r"|quarter|dozen|hour|minute|(?:jan|feb|mar|apr|may|june?|july?|aug|sept?|oct|nov|dec)[a-z]*\.?"
    r"\s+\d{1,2})"
)
_BOUNDS = {
    "least": r"at\s+least|no\s+(?:fewer|less)\s+than|more\s+than|over|upwards\s+of"
    r"|a\s+minimum\s+of",
    "most": r"at\s+most|no\s+(?:more|longer)\s+than|(?:less|fewer)\s+than|under|up\s+to"
    r"|as\s+many\s+as|a\s+maximum\s+of",
    "about": r"on\s+or\s+about|about|approximately|approx\.?|around|roughly|nearly|almost"
    r"|(?:a\s+little|just|slightly|shortly)\s+(?:under|over|before|after)|close\s+to",
}
_BOUND = re.compile(
    r"(?<![\w-])(?:"
    + "|".join(f"(?P<{k}>{v})" for k, v in _BOUNDS.items())
    + rf")\s+(?:(?:an?|the|another)\s+)?(?P<n>{_NUM})(?![\w])",
    re.I,
)
# what a claim can add to a number: the bounds above, and "exactly"
_SET_NUMBER = re.compile(
    r"(?<![\w-])(?:(?P<exactly>exactly|precisely)|"
    + "|".join(f"(?P<{k}>{v})" for k, v in _BOUNDS.items())
    + rf")\s+(?:(?:an?|the|another)\s+)?(?P<n>{_NUM})(?![\w])",
    re.I,
)
_DIGITS_OF = {
    w: str(i)
    for i, w in enumerate(
        "zero one two three four five six seven eight nine ten eleven twelve".split()
    )
}
_ONLY = re.compile(r"\b(?:only|solely|exclusively)\b", re.I)
_ONLY_KEPT = re.compile(
    r"\b(?:only|solely|exclusively|sole|single|just|one|alone|no\s+other|none|nothing)\b", re.I
)
_ONLY_SAID = re.compile(
    r"\b(?:only|solely|exclusively|sole|single|just|alone|no\s+other|nothing\s+(?:but|else))\b",
    re.I,
)
# "no" is not "No. 5"; a contraction counts ("didn't", "didnt" is left to the reader)
_NOT = re.compile(
    r"\b(?:no(?!\.\s*\d|\s+(?:more|longer|fewer|less)\s+than)|not|never|none|neither|nor|nothing|nobody|without|cannot|unable|fail(?:s|ed)?"
    r"\s+to)\b|\w+n['\u2019]t\b",
    re.I,
)
# other ways to say that something is not there: a claim or a paragraph with one denies too
_ABSENT = re.compile(
    r"\b(?:un(?!related\b|ited\b)\w+ed|missed|absen(?:t|ce)|lack(?:s|ed|ing)?|stopp(?:ed|ing)\s+\w+ing|ceased|cut\s+off|missing|only|last"
    r"|instead|rather|den(?:y|ies|ied)|refus\w+|exclud\w+|no\s*-\s*\w+|zero|0\s+seconds?)\b",
    re.I,
)
# of those, the ones that deny only beside other words: they never explain a "not" of the claim's
_WEAK = frozenset({"only", "last", "instead", "rather"})
_LATER = re.compile(r"\b(?:after|later|since|subsequent\w*|further)\b", re.I)
# where one statement of a sentence ends and the next begins, so that a "not" is read with the
# words it denies ("47 calls, none of which lasted longer than two minutes, and 63 messages")
# words that deny as "not" does; read in the paragraph only
_DENIES = re.compile(
    _NOT.pattern
    + r"|\b(?:stopp(?:ed|ing)\s+\w+ing|ceased|cut\s+off|refused|denied|lacked|absent)\b",
    re.I,
)
_CLAUSE = re.compile(
    r";|\s\u2014\s|,\s+(?=(?:and|but|although|though|while|whereas|however|so|because|when|with"
    r"|which|who|that|used|all|not|no|none|never|nor)\b)"
    r"|\s(?=(?:but|although|though|whereas|beyond|except|besides|without|with\s+no)\b)"
    r"|\sand\s+(?=(?:that|may|might|did|does|do|was|is|were|are|had|has|have|no|not|never|none)\b)",
    re.I,
)
_BELIEF = re.compile(
    r"\bI\s+(?:\w+\s+)?(?:believe|understand|suspect|conclude|infer|think)\b"
    r"|\b(?i:based\s+(?:up)?on\s+my(?:\s+training(?:\s+and\s+experience)?)?|(?:in|on|from)\s+my\s+(?:\w+\s+){0,2}(?:experience|opinion"
    r"|training))\b|\b[Aa]ffiant\s+(?:\w+\s+)?believes\b"
)
_BELIEF_KEPT = re.compile(
    r"\b(?:believ\w+|belief|understand\w*|understood|suspect\w*|conclud\w+|infer\w*|opinion|training"
    r"|experience|thinks?|views?|interpret\w*|according|states?\s+that)\b",
    re.I,
)
_HEDGE = re.compile(
    r"\b(?:appear(?:s|ed)?\s+to|it\s+appears|apparently|likely|probably|possibly|may|might|could"
    r"|consistent\s+with|purportedly|reportedly|seem(?:s|ed)?\s+to|suggest(?:s|ed)?)\b"
)  # lower case only: "May" is a month
_HEDGE_KEPT = re.compile(
    r"\b(?:appear\w*|apparent\w*|likely|probabl\w+|possibl\w+|may|might|could|consistent|purported\w*"
    r"|reported\w*|seem\w*|suggest\w*|believ\w+)\b"
)
_ATTRIBUTED = re.compile(
    r"\baccording\s+to\s+(?:[\w'\u2019-]+\s*){1,4}"
    r"|\b[\w'\u2019-]+\s+(?:said|stated|claimed|advised|told\s+(?:me|us|agents?|officers?|detectives?"
    r"|investigators?|police|deputies))\b(?!\s*[,:]?\s*[\"\u201c])",
    re.I,
)
_ATTRIBUTED_KEPT = re.compile(
    r"\b(?:according|per|said|says?|stat(?:es?|ed)|claim(?:s|ed)|advis\w+|told|report\w*|records?"
    r"|shows?|account)\b",
    re.I,
)
_RANGE = re.compile(
    rf"\b(?:between|from)\b[^;,()\d]{{0,25}}?{_NUM}[^;]{{0,40}}?\b(?:and|through|to|until)\b[^;.]{{0,40}}?"
    rf"{_NUM}(?:\s*[ap]\.?m\b\.?)?"
    rf"|\b(?:after|before|since|until|through)\s+(?:about\s+|approximately\s+)?"
    rf"(?:\w+\.?\s+)?\d[\d:]*(?:\s*[ap]\.?m\b\.?)?",
    re.I,
)
_TIMED = re.compile(
    r"\d{1,2}:\d{2}|\b\d{4}\s+hours\b|\b(?:january|february|march|april|may|june|july|august"
    r"|september|october|november|december|(?:jan|feb|mar|apr|jun|jul|aug|sept?|oct|nov|dec)\.?)\s+\d"
    r"|\b(?:mon|tues|wednes|thurs|fri|satur|sun)day|\d{1,4}[/-]\d{1,2}[/-]\d{1,4}"
    r"|\b(?:during|before|after|since|until|night|morning|evening|afternoon|day|week"
    r"|month|period|window|hours?|time|then|[ap]\.m)\b",
    re.I,
)
_APP = re.compile(
    r"\b(?:whatsapp|signal|telegram|imessages?|sms|instagram|snapchat|facebook|messenger|wickr"
    r"|wechat|viber|threema|kik|discord|facetime|skype|tiktok)\b",
    re.I,
)
_HELD_ON = re.compile(
    r"\b(?:recorded|stored|found|located|contained|recovered)\s+(?:on|in|from)\s+"
    r"(?:the\s+)?((?:[A-Z0-9#][\w'\u2019-]*|i[A-Z]\w+)(?:\s+[A-Z0-9][\w'\u2019-]*)*)"
)
_WHICH_KIND = re.compile(
    r"\b(?:outgoing|incoming|missed|user-generated|completed|deleted|unread|unanswered)\b", re.I
)
# what the data covers, said beside an absence ("the location history begins on Feb. 9, 2026")
_COVERS = re.compile(
    r"\b(?:data|histor(?:y|ies)|records?|logs?|backup|database|extraction|export|entries|messages)\b"
    r"[^.;]{0,60}?\b(?:covers?|begins?|starts?|ends?|goes?\s+back|go\s+back|reach(?:es)?\s+back"
    r"|extends?|spans?|(?:is|are)\s+(?:limited|available)|retain(?:s|ed)?|(?:contain|include)s?\s+no"
    r"|do(?:es)?\s+not\s+(?:cover|include|go|contain|reach))\b"
    r"(?:[^.;]|\.(?=\s*\d)|(?<=[a-z])\.(?=\s+\d)){0,60}?\d(?:[^.;]|\.(?=\s*\d)){0,45}",
    re.I,
)
_MOMENT = re.compile(
    r"\b(?:jan|feb|mar|apr|may|june?|july?|aug|sept?|oct|nov|dec)[a-z]*\.?\s+\d{1,2}\b(?!:)"
    r"|\b\d{1,2}:\d{2}(?::\d{2})?|\b\d{1,4}[/-]\d{1,2}[/-]\d{1,4}\b|\b\d{4}(?=\s+hours\b)"
    r"|\b\d{1,2}(?=\s*[ap]\.?m\b)",
    re.I,
)
_CALLS = re.compile(r"\bcalls?\b", re.I)
# "all seven texts", "the messages between X and Y": said of every record, so its limits matter
_EVERY = re.compile(
    r"^\W*(?:all|every|each)\b|^The\s+(?:[\w-]+\s+){0,3}(?:messages|texts|calls|iMessages)\s+"
    r"(?:between|from|exchanged)\b",
    re.I,
)
_NEAR = re.compile(r"\b(?:near|nearby|vicinity|close\s+to)\b", re.I)
_WITHIN = re.compile(
    r"\bwithin\s+(?:\w+\.?\s+)?(\d+)\s+(?:meters?|metres?|feet|yards?|miles?|kilomet(?:er|re)s?|km)\b",
    re.I,
)
_AFTER_TIME = re.compile(
    r"(?<=[ap]\.m\.)\s+(?=(?:The|I|On|At|A|An|In|It|He|She|They|This|That|These|Those|There|No|None)\s)"
)
_LABEL = re.compile(r"\s*\(?(?:\d+|[a-z])[.)]\s+")
_WORD = re.compile(r"[^\W_][\w'\u2019@.-]*")
_SMALL = frozenset(
    "a an the of to on at in by and or with from for as is was were are be been had has have did "
    "do does that which who this these those it its his her their he she they i my me no not never "
    "none neither nor any other also there between after before during affiant your states shows "
    "show records record paragraph believe believes number numbers period same date two".split()
)
# a word in the rest of a message that can turn the part quoted ("i did [not] take it"), as people
# type it
_TURNS = re.compile(
    _NOT.pattern
    + r"|\b(?:(?:did|do|does|ca|wo|is|are|was|were|ai|have|has|had|would|could|should)nt|nah|nope"
    r"|only|just|if|unless|until|till?|except|but|maybe|might|jk|kidding)\b",
    re.I,
)
_SCOPED = frozenset({ClaimType.ABSENCE, ClaimType.COUNT})


def _bare(text: str) -> str:
    """Quoted words out, spacing folded: a "not" inside a message is the message's."""
    return " ".join(guard._QUOTE.sub(
        lambda m: m.group(1) if guard._labels_only(m.group(1)) else ' "" ', text
    ).split())  # fmt: skip


def _statements(paragraph: str) -> list[tuple[int, int]]:
    """The paragraph's sentences (core/timeline/stated.py), joined again where one was cut after
    an abbreviation ("dated before Feb." / "25, 2026") and split where one runs on after a time
    ("at 9:18 p.m. The phone ..."), so a "not" is never read into the next sentence."""
    parts: list[tuple[int, int]] = []
    for s, e in sentences(paragraph):
        opens = paragraph[s:e].lstrip()[:1]
        if parts and (opens.isdigit() or opens.islower()) and not _LABEL.match(paragraph[s:e]):
            parts[-1] = (parts[-1][0], e)
        else:
            parts.append((s, e))
    out = []
    for s, e in parts:
        at = s
        for m in _AFTER_TIME.finditer(paragraph, s, e):
            out.append((at, m.start()))
            at = m.end()
        out.append((at, e))
    return out


def _content(text: str) -> set[str]:
    words = (re.sub(r"['\u2019]s$", "", w.strip(".'\u2019-")) for w in _WORD.findall(text))
    return {w.casefold() for w in words} - _SMALL - {""}


def _said(m: re.Match[str]) -> str:
    return " ".join(m.group(0).split()).strip(" ,:")


def source_sentences(text: str, paragraph: str, span: str = "") -> list[str]:
    """The paragraph's sentences the claim came from: those its span touches (where the span
    stands in several places, the one sharing most of the claim's words), or, with no span to go
    by, the one sentence sharing most of its words."""
    parts = _statements(paragraph)
    if not parts:
        return []
    said = _content(text)
    share = [len(said & _content(paragraph[s:e])) for s, e in parts]
    places = [
        [i for i, (s, e) in enumerate(parts) if s < m.end() and m.start() < e]
        for m in re.finditer(r"\s+".join(map(re.escape, span.split())) or r"(?!)", paragraph)
    ]
    places = [p for p in places if p] or [[max(range(len(parts)), key=share.__getitem__)]]
    best = max(places, key=lambda p: sum(share[i] for i in p))
    return [paragraph[parts[i][0] : parts[i][1]] for i in best]


def _cut(claim: str, paragraph: str, source: str) -> list[Limit]:
    """The paragraph opens in the middle of a sentence, and the claim was read from it: what
    stands before, a "none of" included, is not there to be seen."""
    body = paragraph[m.end() :] if (m := _LABEL.match(paragraph)) else paragraph.lstrip()
    if not body.split() or not body.split()[0].islower():
        return []
    s, e = _statements(body)[0]
    first = _content(body[s:e])
    if body[s:e].strip() in source or 2 * len(first & _content(claim)) >= len(first) > 0:
        return [Limit("cut", " ".join(body.split()[:6]))]
    return []


def _quotes(text: str) -> list[str]:
    """What stands between quotation marks, double or single (a run of three or more words), in
    one spelling of marks and spaces; a document's own label ("TARGET PHONE") is not a quote."""
    text = " ".join(extract._quote_marks(text).split())
    found = [m.group(1) for m in extract._CLAIM_QUOTE.finditer(text)]
    found += [
        m.group(1) for m in extract._SINGLE_QUOTE.finditer(extract._CLAIM_QUOTE.sub(" ", text))
    ]
    return [q for q in found if not guard._labels_only(q) or not re.search(r"[^\W\d_]", q)]


def _quote_cut(text: str, paragraph: str) -> list[Limit]:
    """The claim quotes part of a message, and a part it leaves out says "not", "only" or "if":
    the paragraph quotes "i did not take it", the claim "take it". Words the claim quotes in a
    second quote are not left out, nor is anything where the claim's quote is a whole message, but
    that message may go on after a comma ("I will," he wrote, "never pay you"), and the same words
    may be another person's whole message: both are named."""

    def words(q: str) -> str:
        bare = (w.strip(".,;:!?()'\"“”«»") for w in extract._plain(q).casefold().split())
        return f" {' '.join(bare)} "

    mine = {words(q) for q in _quotes(text)} - {"  "}
    if not mine:
        return []
    found = _quotes(paragraph)
    messages = [(q, words(q)) for q in found]
    plain = " ".join(extract._quote_marks(paragraph).split())
    for first, then in zip(found, found[1:], strict=False):
        end = plain.find(first) + len(first)
        between = plain[end : max(end, plain.find(then, end))]
        if first.endswith(",") and not re.search(r"[.!?] +[^\W\d_a-z]", between):
            messages.append((f"{first} ... {then}", words(first) + words(then)))
    out = []
    for q, whole in messages:
        rest = whole
        for part in mine:
            rest = rest.replace(part, "  ")
        if rest != whole and _TURNS.search(rest):
            out.append(Limit("quote", q))
    return out


def _bounds(claim: str, source: str) -> list[Limit]:
    """ "about", "at least" and "up to" before a number the claim gives without them."""

    def key(n: str) -> str:
        return " ".join(n.casefold().split())

    kept = {(m.lastgroup and _kind(m), key(m.group("n"))) for m in _BOUND.finditer(claim)}
    out = []
    for m in _BOUND.finditer(source):
        n = re.compile(rf"(?<![\w:./]){re.escape(m.group('n'))}(?![\w]|[:/]\d)", re.I)
        plain = _BOUND.sub(" ", source)
        if n.search(claim) and (_kind(m), key(m.group("n"))) not in kept and not n.search(plain):
            out.append(Limit("lost", _said(m)))
    return out


def _kind(m: re.Match[str]) -> str:
    return next(k for k in _BOUNDS if m.group(k))


def _set_numbers(text: str) -> dict[tuple[str, str], str]:
    """Every bound and "exactly" before a number: (its kind, the number) -> the words."""
    out = {}
    for m in _SET_NUMBER.finditer(text):
        n = " ".join(m.group("n").casefold().split())
        kind = next(k for k in ("exactly", *_BOUNDS) if m.group(k))
        out.setdefault((kind, _DIGITS_OF.get(n, n)), _said(m))
    return out


def _added(claim: str, source: str, paragraph: str) -> list[Limit]:
    """An "only" its sentence does not say, and a bound or an "exactly" before a number that the
    paragraph gives without it: "recorded at least 9 calls" where it says nine."""
    out = []
    if (m := _ONLY.search(claim)) and not _ONLY_SAID.search(source):
        out.append(Limit("added", _said(m)))
    given = _set_numbers(paragraph)
    out += [Limit("added", said) for k, said in _set_numbers(claim).items() if k not in given]
    return out


def _negation(
    claim: str, source: str, paragraph: str, others: Iterable[str], cited: bool
) -> list[Limit]:
    """A "not" the claim's own part of the sentence has and the claim does not, or the reverse.
    With `cited` (the model named the claim's sentence) a "not" of the claim must stand there, or
    in another sentence that shares at least as many of the claim's words."""
    if m := _NOT.search(claim):
        # "the last text messages" also says that none came after them
        weak = _WEAK - {"last"} if _LATER.search(claim) else _WEAK
        here = [
            *_NOT.finditer(source),
            *(x for x in _ABSENT.finditer(source) if x.group(0).casefold() not in weak),
        ]
        if here:
            more = len(_NOT.findall(claim)) > len({x.start() for x in here})
            return [Limit("added", _said(m))] if more else []
        if _NOT.search(paragraph) or _ABSENT.search(paragraph):
            said = _content(claim)
            own = len(said & _content(source))
            if not cited or any(
                _DENIES.search(o) and len(said & _content(o)) >= own for o in others
            ):
                return []
        return [Limit("added", _said(m))]
    # the claim denies in other words ("unanswered"), and not in ones the sentence has besides
    has = source.casefold()
    if any(m.group(0).casefold() not in has for m in _ABSENT.finditer(claim)):
        return []
    found = _denied(claim, source, 0.6)
    if found is None:  # a claim can be drawn from more sentences than its span touches
        own = _content(source)
        found = next((w for o in others if (w := _denied(claim, o, 0.6, own))), None)
    return [Limit("lost", found)] if found else []


def _denied(claim: str, source: str, share: float, own: Set[str] = frozenset()) -> str | None:
    """The words that deny what the claim says, in the statement of `source` the claim repeats.
    `own` holds the words of the sentence the claim came from, when `source` is another one: the
    claim must then share two more words with it."""
    said = _content(claim)
    at = 0
    parts = []
    for c in _CLAUSE.finditer(source):
        parts.append(source[at : c.start()])
        at = c.end()
    parts.append(source[at:])
    for i, part in enumerate(parts):
        elsewhere = said & set().union(*(_content(p) for n, p in enumerate(parts) if n != i), set())
        # "has advised that a firearm has not been recovered": also read from the last "that"
        for piece in {part, re.split(r"\sthat\s", part)[-1]}:
            m = _DENIES.search(piece)
            if m is None or (" " in m.group(0) and m.group(0).casefold() in claim.casefold()):
                continue
            words = _content(piece)
            both = said & words
            only = both - elsewhere - own
            if own:  # names of records and dates recur from sentence to sentence
                only = {w for w in only if w.isalpha()} - safe_type._RECORDS - safe_type._CALENDAR
            if len(only) < (2 if own else 1) or len(both) < min(2, len(words)):
                continue
            if len(both) >= share * (len(words) if own else min(len(words), len(said))):
                after = piece[m.start() :].split()
                return " ".join(after[: 2 if after[1:2] == ["of"] else len(m.group(0).split())])
    return None


def _framed(claim: str, source: str) -> list[Limit]:
    """Whose belief or statement it is, when the claim's words come after "I believe",
    "appeared to" or "according to"."""
    said = _content(claim)
    out = []
    for lead, kept in (
        (_BELIEF, _BELIEF_KEPT),
        (_HEDGE, _HEDGE_KEPT),
        (_ATTRIBUTED, _ATTRIBUTED_KEPT),
    ):
        m = lead.search(source)
        if m is None or kept.search(claim):
            continue
        if lead is _ATTRIBUTED and safe_type.is_paper(m.group(0)):
            continue  # "according to the extraction report" is where, not whose word
        rest, before = _content(source[m.end() :]), _content(source[: m.start()])
        after = len(said & rest)
        if lead is _HEDGE:  # it hedges the few words right after it ("appears to be the caller")
            near = _content(" ".join(source[m.end() :].split()[:6]))
            lost = bool(near) and 2 * len(said & near) >= len(near)
        else:
            lost = False
        if (
            lost
            or (not before and after)
            or (after > len((said & before) - rest) and 2 * after >= len(said))
        ):
            out.append(Limit("lost", _said(m)))
    return out


def _only(claim: str, source: str) -> list[Limit]:
    if _ONLY_KEPT.search(claim):
        return []
    said = _content(claim)
    for m in _ONLY.finditer(source):
        rest = source[m.end() :]
        near = [w for w in _WORD.findall(rest) if _content(w)][:4]
        if near and 2 * len(_content(" ".join(near)) & said) > len(near):
            return [Limit("lost", " ".join([_said(m), *rest.split()[:3]]).strip(" ,.;"))]
    return []


def _digits(s: str) -> set[str]:
    return set(re.findall(r"\d+", s))


def _moments(s: str) -> set[str]:
    """Every date and time in the text, folded: "march 3", "9:14", "3/19/26"."""
    return {" ".join(m.group(0).casefold().replace(".", "").split()) for m in _MOMENT.finditer(s)}


def _scope(claim: str, source: str) -> list[Limit]:
    """The period, app and phone a count, an absence or an "all of them" is limited to."""
    out = []
    ranges = [m for m in _RANGE.finditer(source) if _moments(m.group(0))]
    if ranges and not _moments(source) & _moments(claim):
        out.append(Limit("lost", _said(ranges[0])))
    elif (
        not _TIMED.search(claim)
        and safe_type._names_a_record(safe_type._words(claim))
        and (when := safe_type._outside_event(source))
    ):
        out.append(Limit("lost", when))
    if (app := _APP.search(source)) and not _APP.search(claim) and not _CALLS.search(claim):
        out.append(Limit("lost", _said(app)))
    held = _HELD_ON.search(source)
    if held and not _content(held.group(1)) & _content(claim):
        out.append(Limit("lost", _said(held)))
    return out


def _absence(claim: str, source: str, paragraph: str) -> list[Limit]:
    """For an absence: which kind of record was missing ("no outgoing calls, SMS messages ..."),
    and what the data covers, said in the same sentence or beside it."""
    out = []
    for part in _CLAUSE.split(source):
        deny = _NOT.search(part)
        if deny is None or _WHICH_KIND.search(claim):
            continue
        for m in _WHICH_KIND.finditer(part, deny.start()):
            missing = {w.casefold() for w in safe_type._words(part[m.end() :])} & safe_type._RECORDS
            if missing & _content(claim):
                out.append(Limit("lost", _said(m)))
                break
    for m in _COVERS.finditer(paragraph):
        said = _said(m)
        if _moments(said) - _moments(claim):
            last = [d.end() for d in _MOMENT.finditer(said)][-1]
            out.append(Limit("lost", said[:last]))
            break
    return out


def lost_limits(
    text: str, paragraph: str, claim_type: ClaimType | str, span: str = ""
) -> list[Limit]:
    """What the paragraph's own sentence says to limit or hedge the claim, and the claim does
    not (or the reverse, for a "not"). `span` is the paragraph's words the model said the claim
    came from; without it the sentence sharing most of the claim's words is read."""
    from_ = source_sentences(text, paragraph, span)
    if not from_:
        return []
    claim, source, para = _bare(text), _bare(" ".join(from_)), _bare(paragraph)
    out: list[Limit] = []
    out += _cut(claim, paragraph, from_[0])
    out += _quote_cut(text, paragraph)
    others = [paragraph[s:e] for s, e in _statements(paragraph) if paragraph[s:e] not in from_]
    out += _negation(claim, source, para, [_bare(o) for o in others], bool(span.split()))
    out += _added(claim, source, para)
    out += _bounds(claim, source)
    out += _only(claim, source)
    out += _framed(claim, source)
    kind = ClaimType(claim_type)
    if kind in _SCOPED or _EVERY.search(claim) or _DENIES.search(claim):
        out += _scope(claim, source)
    if kind is ClaimType.ABSENCE:
        out += _absence(claim, source, para)
    within = _WITHIN.search(source)
    if within and _NEAR.search(claim) and not _NEAR.search(source):
        if within.group(1) not in _digits(claim):
            out.append(Limit("lost", _said(within)))
    if safe_type._PLACE.search(claim) and not _TIMED.search(claim):
        if when := next((m for m in _RANGE.finditer(source) if _moments(m.group(0))), None):
            out.append(Limit("lost", _said(when)))
    return list(dict.fromkeys(out))
