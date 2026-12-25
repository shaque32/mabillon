"""What a part called "shown" may rest on: two rules, for what the cited records do not hold.

Who. That a person, an account or a number sent, got or made a record is shown only where the
record itself stores that side. A record that leaves a side blank, or does not say which way it
went, shows its words, its time and its app, and never who is on the blank side: not even in a chat
of two, whose other side is easy to guess.

Reach. A part may say more than its records hold: that a call was the first, the only one, that
somebody never wrote or always did. No record shows that. Only a search can, and only one that
would have found the others: over a period the claim itself names from end to end, in a file that
is a full extraction, with the app named. A part that rests on a search and says anything but what
was found, how many and when needs the same, whatever word it uses.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable
from typing import Any

from core.audit.record_search import RecordSearch

_ONE = (
    r"two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|fourteen|fifteen|sixteen"
    r"|seventeen|eighteen|nineteen|twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety"
)
_LONG = r"(?:seconds?|minutes?|hours?|days?|weeks?|months?|moments?)"

# ---------------------------------------------------------------- who

_ROLE = (
    r"user|account|contact|caller|callee|sender|recipient|receiver|party|person|man|woman|subscriber"
    r"|participant|member|friend|buyer|seller|customer|number|handle|username|someone|somebody"
    r"|individual|side"
)
_SUBJECT = r"he|she|they|who"
_OBJECT = r"him|her|them|whom|each other|one another"
_POSSESSIVE = r"his|hers?|their|theirs|whose"
# "the chat titled Liz Dehner": the chat's title is in the record, whoever is on the other side
_TITLED = re.compile(r"\b(?:titled|entitled|named|called|labell?ed) [^,.;:()]+", re.I)
_CAPITAL = re.compile(r"(?<![\w@.'-])[A-Z][\w'-]*")
_HANDLE = re.compile(r"(?<![\w@.-])@?(?=[\w.-]*[a-z])(?=[\w.-]*[\d_])[\w.-]*\w")
_WAY = re.compile(
    r"\b(?:sent|sends|received|receives|receiving|sending|incoming|outgoing|got|placed)\b", re.I
)
_TOWARD = re.compile(r"\b(?:from|to|by|with|between|and|told|asked|called|texted) (?:the )?$", re.I)
_ACTS = re.compile(
    r"(?:'s)?,? (?:\w+ )?(?:sent|wrote|said|told|asked|called|texted|messaged|repl\w+|answer\w+"
    r"|respond\w+|posted|shared|placed|and)\b",
    re.I,
)
_SENT_TO = re.compile(r"\b(?:from|by|told|asked|called|texted|messaged) (?:the )?$", re.I)
_ACTED = re.compile(
    r"(?: [A-Z][\w'-]*){0,2} (?:then |also |later |again )?(?:sent|wrote|said|told|asked|called"
    r"|texted|messaged|replied|answered|responded|posted|shared|placed|missed|received)\b"
)
# "a man giving his name as Sean", "saved as Shep": what a record says, not who it was
_NAMED_AS = re.compile(
    r"\b(?:nam(?:e|ing)|displayed|shown|saved|signed|listed|identif\w+|introduc\w+)\b"
    r"(?: \w+){0,2}? (?:as |of |under )?(?:the name )?(?-i:[A-Z][\w'-]*)"
    r"(?: (?:from |of |at )?(?-i:[A-Z][\w'-]*)){0,4}",
    re.I,
)
_PRONOUNS = frozenset("he she they him her them his hers their who whom i we you it".split())
# A part cut off beside the person it speaks of: "wrote to the phone", "The user told".
_CUT_OFF = re.compile(
    r"^\W*(?:(?:then|also|later|again|had|and|who|was|were) )*(?:sent|wrote|said|told|asked|called"
    r"|texted|messaged|replied|answered|responded|posted|shared|placed)\b"
    r"|\b(?:by|from)\W*$",
    re.I,
)
_CUT_SHORT = re.compile(
    r"\b(?:to|with|told|asked|called|texted|messaged|answered|advised)\W*$", re.I
)
_TELLS = re.compile(
    r"\b(?:wrote|writes|told|tells|asked|asks|said|says|answered|replied|responded|texted|messaged"
    r"|called|posted|shared)\b",
    re.I,
)
_BY_ITSELF = re.compile(  # "a message that read", "the words were posted"
    r"\b(?:messages?|entry|entries|notices?|texts?|posts?|reply|answers?|comments?|captions?|words"
    r"|note|one|it|which|that|another|chat|group)\b[^,.;]{0,60}?\b(?:wrote|told|asked|asks|said|says"
    r"|answered|replied|responded|posted|shared)\b",
    re.I,
)
_PLAIN_CAPITALS = frozenset(
    "january february march april may june july august september october november december monday"
    " tuesday wednesday thursday friday saturday sunday mon tue tues wed thu thur thurs fri sat"
    " sun am pm est edt cst cdt mst mdt pst pdt et ct mt pt utc gmt eastern central mountain"
    " pacific time sms mms rcs imessage imessages i the a an on at in it its this that these those"
    " there then after before between from by to of and or as when while about around"
    " approximately less more just within during later earlier one two three four five six seven"
    " eight nine ten another item exhibit jpeg jpg png pdf gif url gps id no new year eve day"
    " christmas thanksgiving messages message text texts call calls records record".split()
)


def _words_of(s: str) -> list[str]:
    return re.findall(r"[^\W_]+", s.casefold())


def unnamed_side(
    search: RecordSearch, said: str, rows: Iterable[Any], names: Callable[[str], str]
) -> str:
    """Why a part does not show who is on a side that a cited record leaves blank, or "".
    `said` is the part without its quotes and without what it reports somebody as saying; `names`
    makes a name comparable (plain letters, one kind of quote mark)."""
    plain = names(said)
    for r in rows:
        first, others = r.sides
        sent, unknown = r.direction == "outgoing", r.direction == "unknown"
        peer = None if unknown else search.chat_account(r)
        blank = not others if sent else first is None or (unknown and not others)
        if not blank:
            continue
        held = set().union(*(search.called(x) for x in (first, *others, peer) if x), set())
        own = search.held_by(r.id)
        what = (
            f"{r.id} does not say which way it went" if unknown and first is None and not others
            else f"{r.id} names nobody as {'the receiver' if sent else 'the sender'}"
            if r.group
            else f"{r.id} names nobody on the other side"
        )  # fmt: skip
        why = (
            f"{what}, so {{}} is not shown by it, whoever else is in the chat: give the words that"
            " say who a part of their own, open; its words, time and app can stay shown"
        )
        bare = _TITLED.sub(" ", said)
        for n in sorted(search.known | set(re.findall(r"\b\d{10}\b", plain)), key=len):
            if len(n) < 2 or n in held or n in own or set(_words_of(n)) <= _PLAIN_CAPITALS:
                continue
            if re.search(rf"(?<![\w.@-]){re.escape(names(n))}(?![\w-]|\.\w)", names(bare)):
                # a longer name of the phone or of a stored side holds this one
                if not any(
                    n in o and re.search(rf"(?<!\w){re.escape(names(o))}(?!\w)", names(bare))
                    for o in held | own
                    if o != n
                ):
                    return why.format(repr(n))
        fine = {w for n in held | own for w in _words_of(n)} | _PLAIN_CAPITALS
        fine |= {w for w in _words_of(r.app)} | {w for a in search.apps for w in _words_of(a)}
        for m in _CAPITAL.finditer(bare):
            w = re.sub(r"'s?$", "", m[0])
            starts = not bare[: m.start()].strip() or bare[: m.start()].rstrip()[-1:] in ".!?"
            if starts and not w.isupper():
                continue
            near = bare[max(0, m.start() - 12) : m.start()], bare[m.end() : m.end() + 24]
            if set(_words_of(w)) <= fine:
                continue
            # a word of the message itself, such as a product, which no word near it makes a side
            if set(_words_of(w)) <= set(_words_of(r.text)) and not (
                _TOWARD.search(near[0]) or _ACTS.match(near[1])
            ):
                continue
            return why.format(repr(m[0]))
        if peer:  # the record keeps its chat under that account, so the side is not blank
            continue
        for m in _HANDLE.finditer(bare):
            if not set(_words_of(m[0])) <= fine and not re.match(r"\d+(?:st|nd|rd|th|s)$", m[0]):
                return why.format(repr(m[0]))
        roles = (
            rf"\b(?:{_OBJECT}|(?:to|with|from|other|another) (?:\w+ ){{0,3}}?(?:{_ROLE}))\b"
            if sent
            else rf"\b(?:{_SUBJECT}|{_OBJECT}|{_POSSESSIVE}|{_ROLE})\b"
        )
        # "the user of the TARGET PHONE", "the TARGET PHONE's account" is the phone's own side
        mine = "|".join(re.escape(names(n)) for n in sorted(own, key=len, reverse=True)) or r"(?!)"
        less = re.sub(
            rf"\b(?:the )?(?:{_ROLE}) of (?:the )?(?:{mine})(?!\w)"
            rf"|(?<!\w)(?:the )?(?:{mine})'s (?:\w+ )?(?:{_ROLE})\b",
            " ",
            names(bare),
        )
        if m := re.search(roles, less, re.I):
            return why.format(repr(m[0]))
        cut = (_CUT_SHORT if sent else _CUT_OFF).search(bare)
        way = unknown and (_WAY.search(bare) or _TELLS.search(_BY_ITSELF.sub(" ", bare)))
        if m := cut or way:
            return why.format(repr(m[0].strip()))
    return ""


def only_who(search: RecordSearch, said: str, rows: Iterable[Any]) -> bool:
    """Whether a part speaks of nothing but who sent or got a record, and every record cited
    leaves that side blank: such a record cannot differ from it."""
    rows = list(rows)
    if "\0" in said or re.search(r"\d", said) or not _words_of(said):
        return False  # it also gives words or a time, which the record does hold
    blank = [
        r
        for r in rows
        if (not r.sides[1] if r.direction == "outgoing" else r.sides[0] is None)
        and (r.direction == "unknown" or not search.chat_account(r))
    ]
    if not rows or len(blank) < len(rows):
        return False
    left = {w for w in _words_of(said) if not w.isdigit()}
    left -= {w for n in search.known for w in _words_of(n)}
    left -= {w for m in _CAPITAL.finditer(said) for w in _words_of(m[0])}
    left -= {w for rx in (_TELLS, _WAY) for m in rx.finditer(said) for w in _words_of(m[0])}
    return left <= _PRONOUNS | set(_ROLE.split("|")) | set(
        "the a an of and to from by with was were had also then on in s".split()
    )


def stranger(search: RecordSearch, said: str, rows: Iterable[Any]) -> str:
    """A name beside a word for sending or calling that the case has for nobody, and that no
    record cited prints for a side, or ""."""
    rows = list(rows)
    if not rows:
        return ""
    known = {w for n in search.known for w in _words_of(n)} | _PLAIN_CAPITALS
    known |= {w for a in search.apps for w in _words_of(a)}
    known |= {w for r in rows for w in _words_of(search.line(r.id).split(" | text: ")[0])}
    bare = _NAMED_AS.sub(" ", _TITLED.sub(" ", said))
    for m in _CAPITAL.finditer(bare):
        w = re.sub(r"'s?$", "", m[0])
        # "CS-1" and "THE BUYER" are the document's own names, which it explains itself
        if w.isupper() or w.casefold() in _PRONOUNS or set(_words_of(w)) <= known:
            continue
        if _SENT_TO.search(bare[: m.start()]) or _ACTED.match(bare[m.end() :]):
            return m[0]
    return ""


def uncounted(search: RecordSearch, claim: str, rows: Iterable[Any]) -> list[str]:
    """The records of a count that leave a side blank, where the claim speaks of a person: whose
    they are is not in them. `claim` is without its quotes, in comparable letters."""
    blank = []
    for r in rows:
        first, others = r.sides
        if (not others if r.direction == "outgoing" else first is None) and (
            r.direction == "unknown" or not search.chat_account(r)
        ):
            blank.append(r)
    if not blank:
        return []
    own = set().union(*(search.held_by(r.id) for r in blank))
    others_named = any(
        re.search(rf"(?<![\w.@-]){re.escape(n)}(?![\w-]|\.\w)", claim)
        for n in search.known - own
        if len(n) > 1 and not set(_words_of(n)) <= _PLAIN_CAPITALS
    )
    return [r.id for r in blank] if others_named else []


# ---------------------------------------------------------------- reach

# Always more than any file can hold: a habit, or all of time.
_HABIT = re.compile(
    r"\b(?:ever|always|usual(?:ly)?|typical(?:ly)?|regular(?:ly)?|routine(?:ly)?|habitual(?:ly)?"
    r"|normal(?:ly)?|frequent(?:ly)?|often|rarely|seldom|constant(?:ly)?|continuous(?:ly)?"
    r"|continual(?:ly)?|consistent(?:ly)?|no longer|any ?more|for the first time|for the last time"
    r"|daily|nightly|weekly|monthly|every (?:day|night|week|morning|evening|month|time))\b",
    re.I,
)
_REACH = re.compile(
    r"\b(?:first|last|latest|earliest|newest|oldest|most recent(?:ly)?|final(?:ly)?|initial(?:ly)?"
    r"|original(?:ly)?|inaugural|maiden|debut|only|sole(?:ly)?|lone|exclusive(?:ly)?|unique(?:ly)?"
    r"|since|until|till|began|begun|begins?|beginning|start(?:ed|s|ing)?|commenced|commencing"
    r"|stopped|ceased|ended|resumed|continued|kept|new|newly|every|everyone|everything|all|most"
    r"|mostly|majority|entire(?:ly)?|whole|wholly|throughout|previously|hitherto"
    r"|no other|nobody|no one|nothing else|no further|no more|no earlier|no later|yet)\b",
    re.I,
)
_HEAD = r"(?:calls?|messages?|texts?|entry|entries|ones?|notices?|codes?|pictures?|images?|photos?)"
_HARMLESS = re.compile(
    # "only 17 seconds", "only the last of the three": how long, not how many
    rf"\bonly (?:\w+ ){{0,3}}?(?:(?:\d+|{_ONE}|an?|half|a few)[ -]?)(?:\w+ ){{0,2}}?{_LONG}\b"
    rf"|\bonly {_LONG}\b|\bat (?:first|last|most)\b|\bin all\b|\bafter all\b"
    # a call or a chat that somebody began, or that began at a time
    r"|\b(?:start|begin)(?:ed|s|ning|ing)? (?:an?|another|by)\b|\bbegan (?:an?|another) "
    # (never "her calls began", "a string of calls that began", "contact began")
    r"|\b(?:call|text|message|entry|one|code|second|third|fourth)\b(?:(?!\b(?:calls|texts|messages"
    r"|entries|contacts?|chats?|exchanges?)\b)[^.,;]){0,25} (?:began|started|ended)\b"
    r"|\ban? (?:\w+ ){0,2}?(?:chat|call) (?:that|which) (?:\w+ )?(?:began|started|ended)\b"
    # the words of a message: 'a text that began "Your code"'
    r"|\b(?:began|beginning|begins|starting|started|starts|ended|ending)\b(?= ?(?:\x00|with\b))"
    # one end of a period: "from 8 p.m. until midnight"
    r"|\b(?:from|between|beginning|starting|commencing)\b[^.;]{0,60}?\b(?:until|till)\b"
    r"|\b(?:beginning|starting|commencing) (?:on|at|in)\b"
    # an event the document names: "two days before the SURVEILLANCE began"
    r"|\b(?:before|after|when|once) the (?-i:[A-Z][A-Z ]{3,}) (?:began|started|ended|stopped)\b"
    r"|\bnew year(?:'s)?(?: eve| day)?\b|\bnew york\b|\b(?:not|as) yet\b",
    re.I,
)
# "the first came in at 9:20", "the last of them": of the records the claim has just counted, not of
# all there are. "The first call she made to him" is of all there are.
_OF_THESE = re.compile(
    r"\b(?:the |and )?(?:first|last|latest|earliest|final)"
    rf"(?: (?:of (?:the )?(?:{_ONE}|\d+|them|these|those|which)|(?:{_ONE})|{_HEAD}))*"
    r"(?=\W*$|\W*[.,;:]| (?:came|was|were|being|having|at|is|lasted|lasting|ran|running|arrived"
    r"|began|started|ended|and|or|for|with (?:a|an)|went|showed|read|reading|reads|promoted|sent at"
    r"|placed at|received at|logged at|recorded at|stood|stands|shows|then|that (?:day|morning"
    r"|afternoon|evening|night)|on (?:the )?\w+)\b)",
    re.I,
)
_ALL_OF_THESE = re.compile(
    r"\ball (?:of (?:them|these|those|which|whom)|(?:the )?(?:\d+|" + _ONE + r")\b)"
    r"|(?:^|, ?)\s*all\b(?! (?:the|calls?|messages?|texts?|contact|communications?|of the))"
    r"|\b(?:every|each) one of (?:them|these|those)\b",
    re.I,
)
_SEVERAL = re.compile(
    rf"\b(?:{_ONE}|[2-9]|\d\d+|both|pair|twice|several|couple|dozen)\b", re.I
)  # fmt: skip
# one call that began at a time, where every record cited is a call
_CALL_BEGAN = re.compile(
    r"\b(?:began|started|ended|beginning|starting) (?=(?:at|about|around|approximately|roughly"
    r"|shortly|just|nearly|almost|some)\b)",
    re.I,
)
_PATTERN = re.compile(
    r"\b(?:contacts?|communicat\w+|conversations?|chats?|relationship|dealings|activity|pattern"
    r"|exchanges?|correspondence|calling|texting|messaging|traffic|string|series|run)\b",
    re.I,
)
_SAYS_NEW = re.compile(r"\bnew(?:ly)?\b", re.I)


# What a reason says when the part rests on what a search did not find.
_NOT_FOUND = re.compile(
    r"\b(?:no|nothing|none) (?:earlier|later|other|prior|previous|further)"
    r"(?: \w+){0,2}? (?:calls?|messages?|texts?|entry|entries|ones?|contacts?)\b"
    r"(?![^.;]*calls it off)"
    r"|\bso (?:no|nothing|none)\b(?![^.;]*calls it off)",
    re.I,
)


def not_found(why: str) -> str:
    """The words by which a reason rests on what was not found, or ""."""
    m = _NOT_FOUND.search(why)
    return m[0] if m else ""


def reaches(claim: str, said: str, rows: Iterable[Any]) -> tuple[str, bool]:
    """The word by which a part speaks for more than the records it cites, and whether no file
    can show it at all; ("", False) when it does not. `said` has a NUL where a quote stood."""
    if m := _HABIT.search(said):
        return m[0], True
    rows = list(rows)
    left = _HARMLESS.sub(" , ", said)
    one = re.search(r"\bcall(?:ed|er)?\b", claim, re.I) and not _PATTERN.search(claim)
    if one and rows and not any(r.group for r in rows):
        left = _CALL_BEGAN.sub(" , ", left)
    if _SEVERAL.search(claim):
        left = _ALL_OF_THESE.sub(" , ", _OF_THESE.sub(" , ", left))
    for m in _REACH.finditer(left):
        if _SAYS_NEW.fullmatch(m[0]) and any(_SAYS_NEW.search(r.text) for r in rows):
            continue  # the message itself says "new"
        return m[0], False
    return "", False
