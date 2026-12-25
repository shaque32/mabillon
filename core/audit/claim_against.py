"""What a claim reports, held word for word against what its teller wrote.

`claim_said` asks whether the message says something else of one thing: a room, a name, a day.
Here the whole of a report is laid beside the cited messages of whoever is said to have written
it, and beside what they answer. It is open when the one denies and the other does not, when a
figure or a word stands only in the other side's message, when another word stands in the very
place of a claimed one, when a number has another unit or bound, and when no word of it is held.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from typing import TYPE_CHECKING, Any, NamedTuple

from core.audit import claim_answer as ca
from core.audit import claim_said as cs
from core.audit.claim_content import figures_in
from core.audit.claim_counts import NUMBER, number

if TYPE_CHECKING:
    from core.audit.claim_said import _Report

TELLS = (  # verbs of telling, as a claim writes them
    "told tells asked asks wrote writes said says texted texts messaged replied replies answered"
    " answers responded responds stated informed confirmed admitted demanded requested instructed"
).split()
_FREE = frozenset(  # words a report brings of its own: of telling, of the parties, of the time
    (
        "whether ask asked asking say said saying says tell told telling write wrote reply replied"
        " answer answered respond responded read reads reading add added message messages text"
        " texts know person user account other party sender day days night tonight today tomorrow"
        " tmrw tmr yesterday morning afternoon evening noon midnight moment right time week month"
        " next last following previous same earlier later currently present once twice pm am"
        " monday tuesday wednesday thursday friday saturday sunday mon tue tues wed thu thur thurs"
        " fri sat sun january february march april may june july august september october november"
        " december according accept accepted acceptable own use used using number numbers phone"
        " ending account group chat sent send"
        " sending receive received within about photo"
        " photos picture pictures image images video videos file files link attachment location"
        " sticker voice notice"
    ).split()
)
_FREE_STEMS = {re.sub(r"(?<=\w\w)(?:ing|ed|es|s|e)$", "", w)[:5] for w in _FREE}
_ENDS = re.compile(r"[.!?;,\n:()\"“”]+|\b(?:and|but|because|cuz|cause|so)\b", re.I)
_WORD = re.compile(r"[^\W_]+(?:'[a-z]+)?")
_HANDLE = re.compile(r"\S*[^\W_][.@_][^\W_]\S*")  # "jr.parts.nyc" is somebody
_NAMES_NEXT = re.compile(
    r"a|an|the|this|that|his|her|their|my|your|ur|our|is|are|was|were|be|been"
    r"|from|at|in|on|with|for|of|about|by|into"
)
_OPPOSITES = (
    ("buy", "bought", "sell", "sold"), ("open", "opened", "close", "closed"),
    ("full", "full", "empty", "empty"), ("win", "won", "lose", "lost"),
    ("start", "started", "stop", "stopped"), ("early", "early", "late", "late"),
    ("come", "came", "leave", "left"), ("arrive", "arrived", "leave", "left"),
    ("accept", "accepted", "reject", "rejected"), ("cheap", "cheap", "expensive", "expensive"),
    ("inside", "inside", "outside", "outside"), ("hire", "hired", "fire", "fired"),
    ("lock", "locked", "unlock", "unlocked"), ("north", "north", "south", "south"),
)  # fmt: skip
_UNIT = {
    w: unit
    for unit, words in {
        "foot": "ft foot feet", "inch": "inch inches", "yard": "yard yards yd yds",
        "mile": "mile miles mi", "meter": "meter meters metre metres", "pound": "lb lbs pound"
        " pounds", "ounce": "oz ounce ounces", "gram": "gram grams g", "kilo": "kilo kilos kg"
        " kilogram kilograms", "second": "sec secs second seconds", "minute": "min mins minute"
        " minutes", "hour": "hr hrs hour hours", "day": "day days", "week": "week weeks wk wks",
        "month": "month months mo mos", "year": "year years yr yrs", "percent": "percent %",
        "dollar": "dollar dollars buck bucks",
    }.items()
    for w in words.split()
}  # fmt: skip
_FIGURE = re.compile(
    rf"(?P<b>\b(?:no )?(?:more|less|fewer) than |\b(?:over|under|above|below|at least"
    rf"|at most|up to|max|minimum|maximum) )?(?:about |around |like )?"
    rf"(?P<c>\$)?(?<![\w.,:/-])(?P<n>\d+|{NUMBER})"
    r"(?![\w:/]|[.,]\d)[ -]?(?P<u>%|(?!(?:at|or|and|max\w*|minimum|tops)\b)[^\W\d_]+)?"
    r"(?P<o> ?(?:(?:or|and) (?:more|less|under|over|up)"
    r"|at (?:most|least)|max(?:imum)?|minimum|tops)\b)?",
    re.I,
)
_LEAST = re.compile(
    r"\b(?:no (?:less|fewer)|(?<!no )more|over|above|at least|minimum|up)\b(?! to)", re.I
)
_MOST = re.compile(
    r"\b(?:no more|(?<!no )(?:less|fewer)|under|below|at most|up to|max\w*|tops)\b", re.I
)
_NOON = re.compile(r"\b(?:(?:12 ?(?::00 ?)?)p\.?m|noon|midday)\b", re.I)
_MIDNIGHT = re.compile(r"\b(?:(?:12 ?(?::00 ?)?)a\.?m|midnight)\b", re.I)
_SPAN = r"(?P<{}>week|weekend|month|year)"
_WHICH = re.compile(
    r"\b(?P<w>this|that|the same|next|the next|the following|the coming|last|the last|the previous"
    rf"|the prior) {_SPAN.format('a')}\b"
    rf"|\b(?:an?|the) {_SPAN.format('b')} (?P<x>ago|earlier|before|prior|later|after)\b",
    re.I,
)
_AHEAD = (
    r"(?:will|'ll|ill|i'll|ull|you'll|hell|he'll|shell|she'll|well|we'll|theyll|they'll|gonna"
    r"|going to|gotta|need to|have to|want to|wanna|should|lemme|let me|about to)"
)
_POSS = r"(?P<g>his|her)"
_HE_SHE = {"he": "his", "she": "her"}


def stem(word: str) -> str:
    return cs._stem(word)


class _Word(NamedTuple):
    word: str
    stem: str
    named: bool  # after "the", "his", "was": what somebody or something is, not what is done


_BORDER = _Word("", "", False)


def _runs(text: str) -> list[list[_Word]]:
    """The words of weight of each clause in their order, between two marks of its ends."""
    out = []
    for x in _ENDS.split(cs._plain(text)):
        kept, last = [], ""
        for w in _WORD.findall(cs._NO.sub(" ", x or "")):
            low = w.casefold().replace("'", "")
            if low not in cs._EMPTY:
                kept.append(_Word(w, stem(w), bool(_NAMES_NEXT.fullmatch(last))))
            last = low
        if kept:
            out.append([_BORDER, *kept, _BORDER])
    return out


def _opposite(s: str) -> set[str]:
    """The stems of what stands for the very opposite of a word, given its stem."""
    out = set()
    for a, a2, b, b2 in _OPPOSITES:
        one, other = {stem(a), stem(a2)}, {stem(b), stem(b2)}
        out |= other if s in one else one if s in other else set()
    return out


def _alike(a: _Word, b: _Word) -> bool:
    """Two words that may be forms or shortenings of each other: only a first letter is asked."""
    return a.stem[:1] == b.stem[:1] or bool({a.stem, b.stem} & cs._HOLLOW)


def _own_words(text: str) -> set[str]:
    """The stems of a report that its messages must hold: no names, no words of telling or time."""
    return {
        stem(w)
        for w in _WORD.findall(cs._NO.sub(" ", _HANDLE.sub(" ", cs._plain(text))))
        if w.islower()
        and len(w) > 2
        and w.replace("'", "") not in cs._EMPTY
        and w not in _FREE
        and w not in _UNIT
        and not re.fullmatch(NUMBER, w)
        and not cs._YES.fullmatch(w)
        and stem(w) not in cs._HOLLOW
    }


def problem(t: _Report, others: Sequence[Any]) -> str:
    """Why a report is not what its messages say, or "". `others` are the other cited messages."""
    own = [cs._plain(r.text) for r in t.mine]
    if t.quotes or any(c.isalpha() and c > "\u024f" for x in own for c in x):
        return ""
    return (
        _other_figure(t, others)
        or _denied(t, own, others)
        or _swapped(t, own, others)
        or _measured(t.text, own)
        or _timed(t.text, own)
        or _whose(t, own)
        or _unheld(t, own, others)
    )


# ---------------------------------------------------------------- each check


def _other_figure(t: _Report, others: Sequence[Any]) -> str:
    """A figure that only the other side wrote, unless its teller said yes to it afterwards."""
    own = set().union(*(figures_in(r.text) for r in t.mine))
    told = figures_in(re.sub(r"\b(?:one|an?)\b", " ", t.text))
    for r in others:
        for n in (told - own) & figures_in(r.text):
            agreed = any(
                cs._YES.search(m.text) and (not m.ts or not r.ts or r.ts <= m.ts) for m in t.mine
            )
            if not agreed or own and not told & own:
                return f"the figure {n:g} stands only in {r.id}, which the other side sent"
    return ""


_ASKED = re.compile(
    r"\b(?:whether|if|about|regarding|asks?|asked|asking|wonder\w*|how|why|what|when|who|refus\w*"
    r"|den(?:y|ied|ying|ies)|declin\w*)\b",
    re.I,
)


_DOES = re.compile(r"\b(?:can|could|will|would|did|do|am|is|was|have|had)\b", re.I)
_DOUBT = re.compile(r"\b(?:maybe|might|perhaps|possibly|unless|if (?:you|u|ya))\b", re.I)
_HEDGED = re.compile(  # any word of a claim that may stand for such a doubt
    r"\b(?:maybe|might|perhaps|possib\w+|prob\w*|likely|if|unless|provided|depend\w*|condition\w*"
    r"|hop\w+|think\w*|thought|guess\w*|could|may|unsure|seem\w*|appear\w*|tr(?:y|ied|ying)"
    r"|suppos\w*|consider\w*|whether|once|when|until|tentativ\w*|in (?:return|exchange))\b",
    re.I,
)


def _in_doubt(text: str, own: list[str]) -> str:
    """The message says "maybe" or "if you" of what the claim reports as settled."""
    if _HEDGED.search(text):
        return ""
    held = [
        (cs._content(x), _DOUBT.search(x))
        for y in own
        for x in re.split(r"[.!?\n]+", y)
        if x.strip()
    ]
    stems = cs._content(text)
    most = max((len(stems & x) for x, _ in held), default=0)
    here = [m for x, m in held if len(stems & x) == most]
    if most and all(here):
        return f"the message it cites says it with {here[0][0]!r}"  # type: ignore[index]
    return ""


_FINAL = re.compile(
    r"\b(?:settled|landed|compromised|closed|shook hands) (?:up)?(?:on|at)\b[^.;,\d]{0,20}?\$?"
    r"(?P<n>\d+)",
    re.I,
)
_HOW = re.compile(  # "angrily asked", "told her calmly"
    rf"\b(?P<a>[a-z]+ly) (?:{'|'.join(TELLS)})\b"
    rf"|\b(?:{'|'.join(TELLS)})(?: \w+)? (?P<b>[a-z]+ly)\b",
    re.I,
)
_NOT_HOW = re.compile(  # of time, number, order or way: what records can hold, or judged elsewhere
    r"(?:approximate|rough|ear|near|short|exact|precise|on|direct|subsequent|previous|recent|brief"
    r"|immediate|prompt|quick|dai|week|month|hour|night|year|separate|joint|respective|successive"
    r"|consecutive|final|initial|original|former|most|part|simp|mere|specific|additional|similar"
    r"|present|current|repeated|frequent|regular|occasional|sudden|instant|swift|simultaneous"
    r"|private|public|personal|express|explicit|literal|actual|rep|fami|ju|app|supp)ly",
    re.I,
)
_A_NUMBER = re.compile(r'["“]\W*\$?\d+\W*["”] (?P<w>[a-z]{4,})')


def beside_report(claim: str, words: str, rows: Sequence[Any], near: Sequence[Any]) -> str:
    """What a part says beside the reported words and no message holds: how it was said, what a
    quoted number was of, and on which figure two people settled."""
    texts = [cs._plain(r.text) for r in near if r.group]
    if not texts or not any(r.group for r in rows):
        return ""
    whole = " ".join(texts).casefold()
    for m in _HOW.finditer(ca._blank(words)):
        how = (m["a"] or m["b"]).casefold()
        if not _NOT_HOW.fullmatch(how) and how not in whole:
            return f"no message it cites says {how!r}, and no record holds how a thing was said"
    held = {stem(w) for w in _WORD.findall(whole)}
    for m in _A_NUMBER.finditer(words):
        w = m["w"]
        if (
            w not in cs._EMPTY | _FREE
            and w not in _UNIT
            and not re.search(r"(?:ed|ing|ly)$", w)
            and not cs._PAST.get(w)
            and stem(w) not in held
        ):
            return f"no message it cites says that the number was of {w!r}"
    timed = sorted((r for r in rows if r.group and r.ts), key=lambda r: r.ts)
    for m in _FINAL.finditer(words):
        named = [n for r in timed if (n := figures_in(ca._CLOCK.sub(" ", r.text)))]
        if named and float(m["n"]) not in named[-1]:
            return f"the last message it cites that names a figure does not say {m['n']}"
    return ""


def problem_of_part(words: str, rows: Sequence[Any]) -> str:
    """The same of a part whose telling is not read ("According to QUILL's message, the lamp was
    fixed"): only what is safe when its other words are not told from the reported ones."""
    own = [cs._plain(r.text) for r in rows if r.group and r.text.strip()]
    words = cs._plain(words)
    if not own or re.search(r'["“”]', words) or _ASKED.search(words) or cs._LESS.search(words):
        return ""
    why = "" if cs._NO.search(words) else _denies_it(words, own, False) or _in_doubt(words, own)
    return why or _measured(words, own) or _timed(words, own)


def _denies_it(text: str, own: list[str], told: bool = True) -> str:
    """The clauses that come nearest to a report all deny it: "he never called"."""
    held = [c for x in own for c in cs._clauses(x)]
    for c in cs._clauses(text):
        if cs._LESS.search(c.text):  # "the van was gone" may well be "van isnt there"
            continue
        stems = c.stems - _FREE_STEMS or (c.stems if told else set())
        most = max((len(stems & h.stems) for h in held), default=0)
        here = [h for h in held if len(stems & h.stems) == most]
        if most and all(h.denied and cs._denies(h, stems) for h in here):
            return f"the message it cites denies it: {here[0].text[:60]!r}"
    return ""


def _denied(t: _Report, own: list[str], others: Sequence[Any]) -> str:
    """The message denies what comes nearest to the report, and the report does not, or its
    answer is a no to the question that holds the reported words."""
    text = cs._plain(t.text)
    if t.asked or re.match(r"\W*(?:whether|if|about|of|for|how|why|what|when|who)\b", text):
        return ""
    whole = " ".join(own)
    if cs._NO.search(cs._NO_DENIAL.sub(" ", text)):
        held = cs._content(whole)  # "and gave no date" is no word of the message
        denied = [c for c in cs._clauses(text) if c.denied and c.stems & held]
        if denied and not cs._NO.search(whole) and not cs._LESS.search(whole):
            return f"the message it cites denies nothing: {whole[:40]!r}"
        return ""
    if cs._ASKS.match(t.verb):
        return ""
    if why := _denies_it(text, own) or _in_doubt(text, own):
        return why
    if cs._LESS.search(text):
        return ""
    if cs._ONLY_THAT.fullmatch(text.strip()) and cs._STARTS_NO.search(whole):
        asked = [r for r in others if all(not m.ts or not r.ts or r.ts <= m.ts for m in t.mine)]
        if (
            asked
            and not any(cs._NO.search(cs._plain(r.text)) for r in asked)
            and not any(_DOES.search(c.text) and not c.denied for x in own for c in cs._clauses(x))
        ):
            return f"the message it cites says no to it: {whole[:40]!r}"
    held = [c for x in own for c in cs._clauses(x)]
    starts = cs._STARTS_NO.search(whole) or held and all(h.denied for h in held)
    asks = set().union(*(cs._content(cs._plain(r.text)) for r in others), set())
    stems = set().union(*(c.stems for c in cs._clauses(text)))
    if starts and stems & asks and not any(stems & h.stems for h in held):
        return f"the message it cites says no to it: {whole[:40]!r}"
    return ""


def _swapped(t: _Report, own: list[str], others: Sequence[Any]) -> str:
    """Another word stands between the same two words: "call a lawyer", of "call the union". And
    the very opposite of a word stands beside another word of the report."""
    mine = [c for x in own for c in _runs(x)]
    told = _runs(t.text)
    said = {w.stem for c in told for w in c}
    known = {w.stem for c in (*mine, *(c for r in others for c in _runs(r.text))) for w in c}
    asks = _ASKED.search(t.text) or cs._ASKS.match(t.verb)
    for c in told:
        here = {w.stem for w in c} - {""}
        for x, w, y in zip(c, c[1:], c[2:], strict=False):
            if not w.word.islower() or len(w.word) < 3 or w.stem in _FREE_STEMS | known:
                continue
            opposite = set() if asks or cs._NO.search(t.text) else _opposite(w.stem)
            for o in mine:
                there = {u.stem for u in o} - {""}
                if (turned := opposite & there) and here & there:
                    return f"the message it cites says {turned.pop()!r}, and the claim {w.word!r}"
                for p, u, q in zip(o, o[1:], o[2:], strict=False):
                    if (
                        u.stem not in said | _FREE_STEMS
                        and not _alike(u, w)
                        and not u.word.isdigit()
                        and (p.stem, q.stem) == (x.stem, y.stem)
                        and (x is not _BORDER or y is not _BORDER)
                        and w.named
                        and u.named  # "left" for "departed" is no other thing
                    ):
                        return (
                            f"the message it cites says {u.word!r} where the claim has {w.word!r}"
                        )
    return ""


def _measured(text: str, own: list[str]) -> str:
    """The same number with another unit, or more than it for less than it."""
    for m in _FIGURE.finditer(cs._plain(text)):
        n = number(m["n"])
        unit = "dollar" if m["c"] else _UNIT.get((m["u"] or "").casefold())
        bound = f"{m['b'] or ''} {m['o'] or ''}"
        same = [x for y in own for x in _FIGURE.finditer(y) if number(x["n"]) == n]
        units = {"dollar" if x["c"] else _UNIT.get((x["u"] or "").casefold()) for x in same}
        if unit and units and None not in units and unit not in units:
            return f"the message it cites says {n} of another unit than {m[0].strip()!r}"
        theirs = [f"{x['b'] or ''} {x['o'] or ''}" for x in same]
        for mine, other in ((_LEAST, _MOST), (_MOST, _LEAST)):
            if mine.search(bound) and theirs and all(other.search(x) for x in theirs):
                return f"the message it cites says {theirs[0].strip()!r} of {n}"
    return ""


def _spans(text: str) -> set[tuple[str, int]]:
    out = set()
    for m in _WHICH.finditer(text):
        w = (m["w"] or m["x"]).casefold().removeprefix("the ")
        way = -1 if w in ("last", "previous", "prior", "ago", "earlier", "before") else 1
        out.add(((m["a"] or m["b"]).casefold(), 0 if w in ("this", "that", "same") else way))
    return out


def _timed(text: str, own: list[str]) -> str:
    """Noon for midnight, this week for the next, and done for what is still to come."""
    text, whole = cs._plain(text), "\n".join(own)
    for a, b in ((_NOON, _MIDNIGHT), (_MIDNIGHT, _NOON)):
        if (m := a.search(text)) and (x := b.search(whole)) and not a.search(whole):
            return f"the message it cites says {x[0]!r}, not {m[0]!r}"
    told, held = _spans(text), _spans(whole)
    if told and held and not told & held:
        return "the message it cites names another week, month or year"
    for m in re.finditer(r"\bha(?:d|s|ve) (?:(?:already|also|just|\w+ly) )?([a-z]{3,})\b", text):
        s = stem(m[1])
        if m[1] in cs._EMPTY or s in cs._HOLLOW:
            continue
        uses = [x for x in _WORD.finditer(whole) if stem(x[0]) == s]
        if uses and all(
            re.search(rf"(?<![\w']){_AHEAD} (?:\w+ )?$", whole[: x.start()], re.I)
            and not re.search(r"\bhad to $", whole[: x.start()], re.I)
            for x in uses
        ):
            return f"the message it cites speaks of it as still to come: {whole[:40]!r}"
    return ""


def _whose(t: _Report, own: list[str]) -> str:
    """ "that he did not want her name on it", of "i dont want my name on it"."""
    whole = " ".join(own)
    who = re.match(r"\W*(?:that )?(he|she) ", t.text)
    if not who or not re.search(r"\bi(?:'?m|'?ll|'?ve|'?d)?\b", whole, re.I):
        return ""
    for m in re.finditer(rf"\b{_POSS} ([a-z]{{3,}})\b", t.text):
        if m["g"] == _HE_SHE[who[1]]:
            continue
        of = {x[1].casefold() for x in re.finditer(rf"\b(\w+) {m[2]}\b", whole, re.I)}
        if of == {"my"}:
            return f"the message it cites says 'my {m[2]}', its sender's own"
    return ""


def _unheld(t: _Report, own: list[str], others: Sequence[Any]) -> str:
    """No word of a report stands in its message, nor in what that answers."""
    texts = [*own, *(cs._plain(r.text) for r in others)]
    held = [w.casefold() for x in texts for w in _WORD.findall(x)]
    if not _own_words(t.text) or not any(len(w) > 2 for x in own for w in _WORD.findall(x)):
        return ""
    if figures_in(t.text) & set().union(*map(figures_in, texts)):
        return ""
    told = [w.casefold() for w in _WORD.findall(cs._plain(t.text))]
    told = [w for w in told if w.replace("'", "") not in cs._EMPTY]
    if any(
        min(len(a), len(b)) > 2 and a[:2] == b[:2] or stem(a) == stem(b) for a in told for b in held
    ):
        return ""
    return f"no word of {t.text.strip()[:60]!r} stands in the message it cites"
