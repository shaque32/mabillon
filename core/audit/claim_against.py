"""What a claim reports, held word for word against what its teller wrote.

`claim_said` asks whether the message says something else of one thing: a room, a name, a day.
Here a report is laid beside the cited messages of whoever is said to have written it, and beside
what they answer. It is refused only where they contradict it: the one denies and the other does
not, a figure stands only in the other side's message, the very opposite of a word stands in its
place, or a number has another unit, bound or time. Words that no message holds are let through.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from typing import TYPE_CHECKING, Any

from core.audit import claim_answer as ca
from core.audit import claim_said as cs
from core.audit import claim_undone
from core.audit.claim_content import figures_in
from core.audit.claim_counts import NUMBER, number

if TYPE_CHECKING:
    from core.audit.claim_said import _Report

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
_OPPOSITES = (
    ("buy", "bought", "sell", "sold"), ("open", "opened", "close", "closed"),
    ("full", "full", "empty", "empty"), ("win", "won", "lose", "lost"),
    ("start", "started", "stop", "stopped"), ("early", "early", "late", "late"),
    ("come", "came", "leave", "left"), ("arrive", "arrived", "leave", "left"),
    ("accept", "accepted", "reject", "rejected"), ("cheap", "cheap", "expensive", "expensive"),
    ("inside", "inside", "outside", "outside"), ("hire", "hired", "fire", "fired"),
    ("lock", "locked", "unlock", "unlocked"), ("north", "north", "south", "south"),
)  # fmt: skip
UNIT = {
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


def _runs(text: str) -> list[list[str]]:
    """The words of weight of each clause."""
    split = (_WORD.findall(cs._NO.sub(" ", x or "")) for x in _ENDS.split(cs._plain(text)))
    return [[w for w in x if w.casefold().replace("'", "") not in cs._EMPTY] for x in split]


def _opposite(s: str) -> set[str]:
    """The stems of what stands for the very opposite of a word, given its stem."""
    out = set()
    for a, a2, b, b2 in _OPPOSITES:
        one, other = {stem(a), stem(a2)}, {stem(b), stem(b2)}
        out |= other if s in one else one if s in other else set()
    return out


def problem(t: _Report, others: Sequence[Any]) -> str:
    """Why a report is not what its messages say, or "". `others` are the other cited messages."""
    own = [cs._plain(r.text) for r in t.mine]
    if t.quotes or any(map(cs._foreign, own)):
        return ""
    return (
        _other_figure(t, others)
        or _denied(t, own, others)
        or _turned_verb(t.text, own, [cs._plain(r.text) for r in others])
        or _opposed(t, own, others)
        or _measured(t.text, own)
        or _timed(t.text, own)
        or _whose(t, own)
        or claim_undone.problem(t, own)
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
_FINAL = re.compile(
    r"\b(?:settled|landed|compromised|closed|shook hands) (?:up)?(?:on|at)\b[^.;,\d]{0,20}?\$?"
    r"(?P<n>\d+)",
    re.I,
)
_A_NUMBER = re.compile(r'["“]\W*\$?\d+\W*["”] (?P<w>[a-z]{4,})')


def beside_report(claim: str, words: str, rows: Sequence[Any], near: Sequence[Any]) -> str:
    """What a part says beside the reported words and no message holds: how it was said, what a
    quoted number was of, and on which figure two people settled."""
    texts = [cs._plain(r.text) for r in near if r.group]
    if not texts or not any(r.group for r in rows):
        return ""
    whole = " ".join(texts)
    held = {stem(w) for w in _WORD.findall(whole)}
    for m in _A_NUMBER.finditer(words):
        w = m["w"]
        if (
            w not in cs._EMPTY | _FREE
            and w not in UNIT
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


def problem_of_part(words: str, rows: Sequence[Any], before: str = "") -> str:
    """The same of a part whose telling is not read ("According to QUILL's message, the lamp was
    fixed"): only what is safe when its other words are not told from the reported ones. `before`:
    the claim up to it."""
    own = [cs._plain(r.text) for r in rows if r.group and r.text.strip()]
    words = cs._plain(words)
    if not own or re.search(r'["“”]', words) or _ASKED.search(words) or cs._LESS.search(words):
        return ""
    why = "" if cs._NO.search(words) else _denies_it(words, own, False)
    lead = before[-25:] + words
    if not why and (m := _OWNS_UP.search(lead)):  # "acknowledged using the truck"
        why = _turned_verb(lead[m.end() :], own, [], bare=True)
    return (
        why
        or _measured(words, own)
        or _timed(words, own)
        or _lasts(words, own)
        or _another_month(words, own)
    )


def _denies_it(text: str, own: list[str], told: bool = True) -> str:
    """The clauses that come nearest to a report all deny it: "he never called"."""
    held = [c for x in own for c in cs._clauses(x)]
    for c in cs._clauses(text):
        # "the van was gone" may well be "van isnt there"
        if cs._LESS.search(c.text) or cs._NOT_DOING.search(c.text):
            continue
        stems = c.stems - _FREE_STEMS or (c.stems if told else set())
        most = max((len(stems & h.stems) for h in held), default=0)
        here = [h for h in held if len(stems & h.stems) == most]
        # "i dont want the red bike, the blue one is good", "never met otto until friday"
        if cs._UNTIL.search(" ".join(own)) or any(cs.may_agree(text, h, held) for h in here):
            continue
        # "havent seen otto" denies nothing of a notice that somebody saw, nor "dont want to give
        # the dog away" that he wants to keep the dog
        if most and all(h.stems - c.stems and c.stems - h.stems for h in here):
            continue
        if most and all(h.denied and cs._denies(h, stems) for h in here):
            return f"the message it cites denies it: {here[0].text[:60]!r}"
    return ""


def _denied(t: _Report, own: list[str], others: Sequence[Any]) -> str:
    """The message denies what comes nearest to the report, and the report does not, or its
    answer is a no to the question that holds the reported words."""
    text = cs._plain(t.text)
    # with words of the same report in the part before, what is denied is not all read here
    asks = re.match(r"\W*(?:whether|if|about|of|for|how|why|what|when|who)\b", text)
    if t.asked or t.lead or asks:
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
    if why := _denies_it(text, own):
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
    stems = set().union(*(c.stems for c in cs._clauses(text)))
    points = re.search(r"\b(?:him|her|it|them|there)\b", text)
    asks = set()
    for r in others:
        said = cs._plain(r.text)
        if not (cs._NO.search(said) or _NO_IS_YES.search(said)):
            asked = [c.stems for c in cs._clauses(said) if c.asked or "?" not in said]
            # "are you away sunday?", "no": it says nothing against her being home
            for x in asked:
                left = x - stems - cs._HOLLOW - _TELLS
                # "did u talk to the guy": of the report "that he had talked to him"
                if not left or points and len(left) == 1 and stems <= x:
                    asks |= x
    if starts and stems & asks and not any(stems & h.stems for h in held):
        return f"the message it cites says no to it: {whole[:40]!r}"
    return ""


# a "no" to one of these grants it, or picks one of two: "do you mind if i come?", "now or friday?"
_NO_IS_YES = re.compile(r"\b(?:mind|problems?|issues?|objections?|matters?|bother\w*|or)\b", re.I)
_TELLS = {"say", "tell", "claim", "hear", "think"}  # "gus says he gave you the key", "he did not"
_WISH = {"want", "need", "have", "had", "lik", "try", "plan", "hop"}  # to do something
_OWNS_UP = re.compile(
    r"\b(?:acknowledg|admit|conced|own(?:ed|ing) up)\w*(?: to)? (?:having )?", re.I
)
_SAME_VERB = (  # stems of verbs that say one thing of a message, a thing or a person
    {"get", "got", "gott", "recei"}, {"call", "phone", "phon", "rang", "ring", "dial"},
    {"buy", "purch"}, {"find", "locat"}, {"speak", "talk"}, {"see", "spot"},
)  # fmt: skip
_I_DID_NOT = re.compile(  # and with "i" left out; "dont call me" asks, so it needs its "i"
    r"(?:^|[.,;!?\n] *|\b(?:no|nah|nope),? )(?:(?P<i>i|we) )?(?:(?:still|really|just|also) )?"
    r"(?:(?P<past>did(?:n'?t| not)|never|ha(?:ve|d)(?:n'?t| not))"
    r"|(?P<next>wo(?:n'?t)|will (?:not|never)|ca(?:n'?t)|cannot)"
    r"|(?P<now>do(?:n'?t| not)))"
    r" (?:(?:even|ever|actually|really|been|yet) )*(?P<v>[a-z]{3,})\b"
    r"(?P<rest>[^.,;!?\n]*)(?P<q>\??)",
    re.I,
)
_I_DID = re.compile(  # "got them, thanks", "yes i called him"
    r"(?:^|[.,;!?\n] *)(?:(?:yes|yeah|yep|yup|ya)[, ]+)?(?:(?:i|we)(?:'ve| have)? )?"
    r"(?:just |already )?"
    r"(?P<v>got|received|called|phoned|bought|found|saw|spoke|talked|took|paid|met|sold)\b"
    r"(?P<rest>[^.,;!?\n]*)(?P<q>\??)",
    re.I,
)
_HE_DID = re.compile(
    r"\W*(?:that )?(?:he|she|they) "
    r"(?:(?P<aux>had|has|have|would|will|did|could|can)(?P<no>n't| not| never)? )?"
    r"(?:(?:in fact|been|already|also|just|since|now|indeed|yet) )*(?P<v>[a-z]{3,})\b"
    r"(?P<rest>[^.,;]*)"
)
_REACHED = re.compile(  # "the letter had reached him": he had received the letter
    r"\W*(?:that )?(?P<x>(?:the|a|an|his|her|this|that|it)\b[^.,;]*?) (?P<a>(?:had|has|have|did) )?"
    r"(?P<no>not |never )?reach(?:ed)? (?:him|her|them)\b",
    re.I,
)
_VAGUE = re.compile(r"(?: (?:it|that|this|them|those|these|any|one|ones|yet|anything|either))*\W*")
_TURNS_ON = re.compile(r"\b(?:other|another|second|next|instead|rest|only|once|too)\b", re.I)


def _one_verb(a: str, b: str) -> bool:
    a, b = stem(a), stem(b)
    return a == b or any(a in x and b in x for x in _SAME_VERB)


def _turned_verb(text: str, own: list[str], others: list[str], bare: bool = False) -> str:
    """ "that he had received the box" of "no, i didnt get that one", and the other way round: the
    writer's own act, told with the same verb or one that means the same, of the same thing."""
    text = cs._plain(text)
    if x := _REACHED.match(text):
        text = f"he {x['a'] or ''}{x['no'] or ''}received {x['x']}{text[x.end() :]}"
    m = re.match(r"(?P<v>[a-z]{3,})\b(?P<rest>[^.,;]*)", text) if bare else _HE_DID.match(text)
    if not m or _TURNS_ON.search(text) or cs._NO.search(m["rest"]) or cs._LESS.search(m["rest"]):
        return ""
    whole = "\n".join(own)
    aux, no = ("", None) if bare else ((m["aux"] or "").casefold(), m["no"])
    if cs._UNTIL.search(whole) or stem(m["v"]) in cs._HOLLOW - {"want", "got", "get"}:
        return ""
    if no:
        said = [] if cs._NO.search(whole) or cs._LESS.search(whole) else [*_I_DID.finditer(whole)]
        said = said if aux in ("had", "has", "have", "did") else []
    else:
        said = [
            x
            for x in _I_DID_NOT.finditer(whole)
            if (x["past"] and aux in ("", "had", "has", "have", "did"))
            or (x["next"] and aux in ("would", "will", "could", "can"))
            or (x["now"] and x["i"] and not aux)
        ]
    same = [x for x in said if not x["q"] and _one_verb(x["v"], m["v"])]
    if len(same) != 1 or bool(no) != (same[0].re is _I_DID):
        return ""
    # the same act told twice, "didnt get the first, got the second", is for a reader
    if sum(_one_verb(w, m["v"]) for w in _WORD.findall(whole)) != 1:
        return ""
    it = same[0][0].strip()
    of, his = cs._content(m["rest"]), cs._content(same[0]["rest"])
    asked = set().union(*map(cs._content, (*others, *(x for x in own if it not in x))), set())
    vague = _VAGUE.fullmatch(same[0]["rest"])
    left = next((x.replace(it, " ") for x in own if it in x), "")
    if not vague and (of - his) & cs._content(left) or cs.SOMEBODY_DID.search(left):
        return ""  # "i dont want the red bike, the blue one is good", "i didnt pay, otto did"
    to, not_to = (re.match(r" to ([a-z]+)", x["rest"], re.I) for x in (m, same[0]))
    if (
        stem(m["v"]) in _WISH
        and (to or not_to)
        and not (to and not_to and _one_verb(to[1], not_to[1]))
    ):
        return ""  # "that he wanted to keep the dog", of "i dont want to give the dog away"
    alone = len(own) == 1 and not others
    if of & his or vague and (not of or of & asked or alone):
        return f"the message it cites says {same[0][0].strip(' .,;!')!r}"
    return ""


_LASTS = re.compile(
    rf"(?:\b(?:valid|good|active|expir\w+)(?: only)? (?:for|in|within|after)"
    rf"|\b(?:in|within|for|over) the next) (?P<n>\d+|{NUMBER}) (?P<u>[a-z]+)",
    re.I,
)


def _lasts(text: str, own: list[str]) -> str:
    """ "a code that expired in 15 minutes", of a message that gives another number of them."""
    held = [(number(m["n"]), u) for x in own for m in _FIGURE.finditer(x)
            if (u := UNIT.get((m["u"] or "").casefold())) in _TIMES]  # fmt: skip
    for m in _LASTS.finditer(text):
        unit = UNIT.get(m["u"].casefold())
        if unit in _TIMES and held and all(u == unit and n != number(m["n"]) for n, u in held):
            return f"the message it cites gives {held[0][0]} {unit}s, not {m['n']}"
    return ""


_DUE_IN = re.compile(
    r"\b(?:set|due|scheduled|planned|slated|expected|taking place) (?:for|in) (?P<m>[A-Z][a-z]+)\b"
    r"(?! \d)"
)
_IN_MONTH = re.compile(
    r"\b(?:(?P<a>jan(?:uary)?|feb(?:ruary)?|apr(?:il)?|june?|july?|aug(?:ust)?|sept?(?:ember)?"
    r"|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)|in (?P<b>mar(?:ch)?|may))\b",
    re.I,
)


def _another_month(text: str, own: list[str]) -> str:
    """ "a sale set for April", of a message that names another month and no other time."""
    whole = " ".join(own)
    held = {(m["a"] or m["b"])[:3].casefold() for m in _IN_MONTH.finditer(whole)}
    for m in _DUE_IN.finditer(text):
        told = m["m"].casefold()
        if told in cs.MONTHS and held and told[:3] not in held and len(held) == 1:
            if not re.search(rf"\b{told[:3]}|\d/\d|\bmonths?\b", whole, re.I):
                return f"the message it cites names another month than {m['m']}"
    return ""


_TIMES = ("second", "minute", "hour", "day", "week", "month", "year")

# ---------------------------------------------------------------- another app, somebody else

_APPS = {
    "WhatsApp": "wa|whats app|wapp|whats", "Telegram": "tg|tele", "Signal": "sig", "Instagram":
    "insta|ig|gram", "Skype": "", "Viber": "", "Threema": "", "GroupMe": "group me", "Discord":
    "disc", "Snapchat": "snap|sc", "FaceTime": "ft|face time", "Wickr": "", "Twitter": "x",
    "TikTok": "tik tok|tt", "Facebook": "fb|face book|messenger", "Kik": "",
}  # fmt: skip
_ON = r"(?:on|via|over|using|use|used|to|through|from|download\w*|install\w*|delet\w*)"


def _apps_in(text: str) -> dict[str, int]:
    """The apps a text names beyond doubt, each with its place: "signal" is a word too."""
    out = {}
    for app in _APPS:
        plain = rf"(?<=\b){app}\b" if app in ("Signal", "Discord") else rf"(?i:\b{app}\b)"
        if m := re.search(rf"{plain}|\b(?i:{_ON}) (?i:{app})\b", text):
            out[app] = m.end() - len(app)
    return out


def other_app(t: _Report, near: Sequence[Any]) -> str:
    """An app that a report names where its message names another one instead."""
    text, own = cs._plain(t.text), [cs._plain(r.text) for r in t.mine]
    everywhere = " ".join([*own, *(cs._plain(r.text) for r in near if r.group)])
    for app, at in _apps_in(text).items():
        if text[at : at + len(app)] != app or any(
            app.casefold() in r.app.casefold() for r in t.mine
        ):
            continue
        names = "|".join(filter(None, (app, _APPS[app])))
        if re.search(rf"\b(?:{names})\b", everywhere, re.I):
            continue
        for x in (c for whole in own for c in cs._clauses(whole) if not c.denied):
            for other, there in _apps_in(x.text).items():
                beside = [
                    re.findall(r"[a-z]+", y.casefold())[-1:] for y in (text[:at], x.text[:there])
                ]
                shared = cs._content(text) & x.stems - {stem(other)}
                if (shared or beside[0] and beside[0] == beside[1]) and other not in text:
                    return f"the message it cites names {other}, not {app}"
    return ""


_CODE_OF = re.compile(  # "a BeReal verification code", "Your Clubhouse code is"
    r"(?P<s>[A-Z][\w&'-]*(?: [A-Z][\w&'-]*)*)(?: [a-z-]+){0,2} (?:code|passcode|PIN)\b"
)
_NO_SERVICE = frozenset(
    "your the a an my this use enter new here verification security login access account sms text"
    " one time short zip area code pin passcode confirmation activation authentication".split()
)


def _services(text: str) -> list[str]:
    """Whose codes a text speaks of, as it writes the names."""
    said = (m["s"].split() for m in _CODE_OF.finditer(cs._plain(text)))
    names = (" ".join(w for w in x if w.casefold() not in _NO_SERVICE) for x in said)
    return [n for n in names if n]


def other_code(words: str, rows: Sequence[Any], names: Sequence[str]) -> str:
    """ "a BeReal code", of messages that each give the code of another service and do not name
    that one. `words` are a part's without the names of the case, `names` what their senders are
    called."""
    texts = [cs._plain(r.text) for r in rows]
    held = [_services(x) for x in texts]
    for said in _services(words) if held and all(held) else ():
        words_ = set(said.casefold().split())
        if not cs._like(said, [*texts, *names]) and not any(
            words_ & set(x.casefold().split()) for each in held for x in each
        ):
            return f"the message it cites gives a code of {held[0][0]}, not of {said}"
    return ""


_KIN = (
    r"(?:my |the )?(?:mom|mother|ma|dad|father|pops|brother|bro|sister|sis|wife|husband|boss|cousin"
    r"|uncle|aunt|son|daughter|nephew|girlfriend|boyfriend|landlord|neighbou?r)"
)
_SOMEBODY_ELSE = re.compile(
    rf"\b(?:some(?:one|body)|another|third|others?|associate|friend|partner|man|woman|person"
    rf"|unnamed|unknown|{_KIN[len('(?:my |the )?') :]})\b",
    re.I,
)
_NO_SUBJECT = frozenset(  # a word that may stand before a verb whose subject is left out
    "still also really prob probably maybe def definitely def yeah nah yup who someone somebody"
    " everyone everybody nobody noone what that this there he she it one ur hes shes".split()
)
_FIRST = re.compile(r"\b(?:i|im|i'?m|i'?ve|i'?ll|i'?d|id|me|my|mine|we|us|our)\b", re.I)
_BE = {"is": "be", "was": "be", "were": "be", "are": "be", "has": "have", "had": "have"}


_SMALL = frozenset("the a an his her him you u me it them himself herself".split())


def _act(verb: str, rest: str) -> tuple[str, str]:
    """A verb and the first word after it that is no article: ("have", "keys")."""
    after = [w for w in _WORD.findall(rest) if w.casefold() not in _SMALL]
    v = verb.casefold()
    return _BE.get(v) or stem(v), stem(after[0]) if after else ""


def of_another(search: Any, claim: str, t: _Report, sides: set[str]) -> str:
    """ "that she wanted out", of "otto wants out": the message says it of a person it names, and
    the claim, which names no such person, of one of the two who wrote. `sides`: the words of the
    names of whoever sent and got it."""
    m = re.match(r"\W*(?:that )?(?P<who>he|she|[A-Z][\w.-]*) (?:had (?=[a-z]+ed\b))?"
                 r"(?P<v>[a-z]+)(?P<rest>[^.,;]*)", cs._plain(t.text))  # fmt: skip
    if not m or t.asked or _SOMEBODY_ELSE.search(claim):
        return ""
    if m["who"] not in ("he", "she") and m["who"].casefold() not in sides:
        return ""
    named = {w for _, _, n in search.named_in(ca._flat(claim)) for w in cs._words(n)}
    if any(not w.isdigit() for w in named - sides):
        return ""  # it names somebody else, and may mean them
    for x in cs._NAME.finditer(ca._flat(claim)):
        words = set(cs._words(re.sub(r"['’]s\b", "", x[0])))
        if not x[0].isupper() and not words & (sides | cs._PLAIN_CAPITALS | cs._CALENDAR | _FREE):
            if not _apps_in(x[0]):
                return ""
    text = "\n".join(cs._plain(r.text) for r in t.mine)
    who = [(a, b, n) for a, b, n in search.named_in(text) if not set(cs._words(n)) & sides]
    who += [(x.start(), x.end(), x[0]) for x in re.finditer(rf"\b{_KIN}\b", text, re.I)]
    # "otto wants out": whatever stands there, it is not its writer who "wants"
    if not who and (x := re.match(r"\W*([a-z]{3,}) (?:has|is|[a-z]{2,}(?<!s)s)\b", text, re.I)):
        if x[1].casefold() not in _NO_SUBJECT | cs._EMPTY | sides:
            who = [(x.start(1), x.end(1), x[1])]
    if _FIRST.search(re.sub(_KIN, "", text, flags=re.I)) or len({n for *_, n in who}) != 1:
        return ""
    a, b, name = who[0]
    does = re.match(r" (?:(?:still|really|also|just) )?(?P<v>is|was|has|[a-z]{2,}s)\b"
                    r"(?P<rest>[^.,;!?]*)", text[b:])  # fmt: skip
    if not does or re.search(r"\w[^.!?;\n]*$", text[:a]) or cs._NO.search(does["rest"]):
        return ""
    act = _act(m["v"], m["rest"])
    if act != _act(does["v"], does["rest"]) or act == ("be", ""):
        return ""
    return f"the message it cites says it of {name!r}: {text[:40]!r}"


def _opposed(t: _Report, own: list[str], others: Sequence[Any]) -> str:
    """The very opposite of a word stands beside another word of the report."""
    if _ASKED.search(t.text) or cs._ASKS.match(t.verb) or cs._NO.search(t.text):
        return ""
    mine = [_runs(x) for x in own]
    known = {stem(w) for r in (*t.mine, *others) for w in _WORD.findall(cs._plain(r.text))}
    for told in _runs(t.text):
        for w in told:
            if stem(w) in known:
                continue
            for held in (h for x in mine for h in x):
                there = {stem(u) for u in held}
                if (turned := _opposite(stem(w)) & there) and {stem(u) for u in told} & there:
                    return f"the message it cites says {turned.pop()!r}, and the claim {w!r}"
    return ""


def _measured(text: str, own: list[str]) -> str:
    """The same number with another unit, or more than it for less than it."""
    for m in _FIGURE.finditer(cs._plain(text)):
        n = number(m["n"])
        unit = "dollar" if m["c"] else UNIT.get((m["u"] or "").casefold())
        bound = f"{m['b'] or ''} {m['o'] or ''}"
        same = [x for y in own for x in _FIGURE.finditer(y) if number(x["n"]) == n]
        units = {"dollar" if x["c"] else UNIT.get((x["u"] or "").casefold()) for x in same}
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
