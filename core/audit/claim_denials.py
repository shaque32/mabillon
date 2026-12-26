"""Denials, onlys and firsts: a record beside "did not" proves nothing by itself.

"QUILL did not text NOOR." can never be shown by a text from QUILL to NOOR. claim_reach.py reads the
ways such words speak of calls and messages, and lets one through when a search carries
it. This check asks the question the other way round. Every "not", "no", "never", "refused to",
"only", "first" or "last" that stands outside quotes in a part called shown must be accounted for:

- claim_reach.py read it, or the record's own mark says it ("was not answered", of a missed call);
- a search of the part carries it, by that module's own test;
- it stands inside what a message is said to say, and then a message that the part cites must
  itself say no, only or first, and in the same clause name the first thing that the claim's own
  word speaks of ("had not opened it" beside "i havent opened it");
- or it has one of a few plain shapes that deny nothing, or that code can read off the records:
  "a picture with no text", "lasted only 41 seconds", "no later than", "the first came at 9:20".

Every other one is refused. A wording that nobody thought of is then open, never shown.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Sequence
from typing import TYPE_CHECKING, Any

from core.audit import claim_answer as ca
from core.audit import claim_gaps
from core.audit.claim_calls import without_untaken
from core.audit.claim_counts import NUMBER, number
from core.audit.claim_said import _NO, _clauses, _content, _stem

if TYPE_CHECKING:
    from core.audit.claim_answer import Part
    from core.audit.claim_reach import Reach, _Text

_WORD = re.compile(
    r"\b(?:(?P<no>not|cannot|never|no|nobody|no one|none|nothing|nowhere|neither|nor|without|unable"
    r"|(?:refus|declin|fail|neglect|omit|decid|chose|avoid)\w*(?= (?:to|against)\b)"
    r"|(?:refus|declin|ignor|avoid|withh[eo]ld|lack|reject)\w*|failure|yet to|den(?:y|ied|ies|ying)"
    r"|(?:in the )?negative(?:ly)?|(?:disput|contradict|disagree|object)(?:s|ed|ing)?"
    # "unpaid", "left unopened"; an unlocked door is no such word
    r"|un(?!lock|load|pack|plug|wrap|fold|til|der|ite|less|it|cle|iv|ion)[a-z]{2,}(?:ed|en|id|ld|nt)"
    r"|turn(?:ed|ing) (?:\w+ ){0,3}?down)"
    r"|(?P<only>only|solely|sole|exclusively|alone|merely|always"
    r"|by (?:him|her|them|it)sel(?:f|ves)|on (?:his|her|their) own"
    r"|(?<!\bin )(?<!\bin a )(?:(?:a|one) )?single"
    r"(?= (?:\w+ ){0,3}?(?:calls?|messages?|texts?|sms|contacts?"
    r"|exchange|time)\b)"
    r"|(?:just|but) (?:one|once))"
    r"|(?P<first>first|earliest|(?:open|start|beg[aiu]n)\w* with(?! (?:one|two|an?)\b))"
    r"|(?P<last>last|latest|final|(?:end|clos|conclud)\w* with))\b"
    r"|(?<=[a-z])(?P<nt>n['’]t)\b",
    re.I,
)
_CHOSE = re.compile(r"(?:decid|chose)\w*", re.I)  # "decided to" denies nothing, "against" does

# ---------------------------------------------------------------- what a message is said to say

_SAYS = (
    r"(?:(?:said|says?|saying|ask(?:s|ed|ing)|explain\w*|add(?:s|ed|ing)|remark\w*|warn\w*"
    r"|stat(?:es|ed|ing)|specif(?:y|ied|ies|ying)|describ(?:es|ed|ing)|volunteer(?:s|ed|ing)"
    r"|hop(?:es|ed|ing)|complain\w*|joked|joking|agreed)"
    # "wrote him of not", "told her that": an act of writing alone says nothing yet
    r"|(?:told|tells?|telling|wr(?:ote|ites?|iting)|answer(?:s|ed|ing)|repl(?:ied|ies|ying)"
    r"|respond(?:s|ed|ing)|text(?:s|ed|ing)|messag(?:ed|ing)|inform\w*|(?:message|text|post"
    r"|notice) was)\b[^.;]{0,80}?\b(?:that|whether|if|how|why|about|of))"
)
# From the word of saying to the denial: a "that", a comma, or the words themselves. A clause that
# starts again ("and did not", "but never") is the claim's own.
_TOLD = re.compile(
    rf"\b{_SAYS}\b(?:(?!\b(?:and|but|then|yet|though|although|while|who|which)"
    r" (?:(?:he|she|they|it|(?-i:[A-Z])[\w'’.-]*) ){0,3}?"
    r"(?:did|do|does|was|were|is|are|had|has|have|would|could|can|never|no|not|only|refus\w*"
    r"|declin\w*|fail\w*|ignor\w*)\b)[^.;])*$",
    re.I,
)
# "QUILL to NOOR, March 4, 2026, 15:39: no plans Sunday": a line of a log, and then its words
_LINE = re.compile(r"\b[A-Z][\w'’.-]* (?:to|>|->) [A-Z][^;:]{0,60}(?::\d\d[^;:]{0,20})?: [^;:.]*$")
_NOT_A_PERSON = re.compile(
    r"\b(?:records?|logs?|data|reports?|extraction|review|analysis|exam\w*|files?|history|evidence"
    r"|investigators?|agents?|detectives?|officers?|analysts?|affiant|I|we|clear|plain|true|fact"
    r"|government)\b[^.;]{0,60}$",
    re.I,
)
_THING = re.compile(
    r"[^,;.:]*?(?=[,;.:]|$|\b(?:and|but|because|since|though|so|if|when|while)\b)", re.I
)
_BEFORE = re.compile(r"(?:(?!\b(?:that|whether|if|of|about)\b)[^,;:.])*$", re.I)
_AN_ACT = re.compile(r"(?:den[yi]|refus|declin|reject|disput|contradict|disagree|object)", re.I)
# "denied that", "answered in the negative": these words themselves say what a message says
_ITSELF = re.compile(r"den(?:ied|ies|ying)|(?:in the )?negative(?:ly)?", re.I)
_THAT = re.compile(r"[^,;.:]{0,60}?\b(?:that|having)\b", re.I)  # "denied to NOOR that"
_NOT_ONLY = re.compile(r"(?:\bnot|n['’]?t) (?:only|just)\b", re.I)
_ANSWERS = re.compile(
    r"^\W*(?:no|nah|nope|naw)(?= (?:i|we|u|you|he|she|it|its|they|theyre|the|that|this)\b"
    r"(?!.*\b(?:not|never|\w+n'?t|nothing|nobody|no)\b))",
    re.I,
)
_NOT_A_NUMBER = re.compile(r"\bnot \$?\d\S*", re.I)  # "he paid 40 not 60": he paid
_SIDE = re.compile(r"\b(?:before|after|until|till)\b", re.I)
# A message that itself says no, in the spellings of chats
_SAYS_NO = re.compile(
    r"\b(?:no|not|never|nah|nope|naw|none|nothing|nobody|noone|nowhere|neither|nor|without|w/o"
    r"|cannot|hardly|barely|out of|short of|unable|stop\w*|wrong|miss\w*|nada"
    r"|nunca|sin|ni|nadie|tampoco"
    r"|(?:un|in|dis|im|non)[a-z]{4,}|(?:refus|declin|fail|cancel\w*|los[te]|lack|forg|dead"
    r"|empty|gone|block|den[iy]|reject|ignor|avoid)\w*)\b"
    r"|\b(?:ai|are|ca|could|did|do|does|had|has|have|is|might|must|need|should|was|were|wo"
    r"|would)n['’]?t\b|\bdunno\b|\bidk\b",
    re.I,
)

# "When NOOR asked who had it, nobody ...", "QUILL, who said that it was ready, never ...":
# the words after the comma are the claim's own again
_ASIDE = re.compile(
    r"(?:^(?:up)?on|^in|\b(?:when|after|before|as|once|while|since|because|although|though|if"
    r"|until|who|whom|which|having))\b[^,]*$",
    re.I,
)
# "nobody said", "never told her", "did not say": what is denied is the saying itself
_OF_SAYING = re.compile(
    r"(?:\w+ ){0,2}?(?:said|sa(?:ys?|id|ying)|ask\w*|told|tell\w*|wr[io]t\w*|text\w*|answer\w*"
    r"|repl[iy]\w*|respon\w*|messag\w*|mention\w*|inform\w*|warn\w*|explain\w*|claim\w*)\b",
    re.I,
)
_SAME_WORD = {  # an only or a first that a message is said to say, in the message's own words
    "only": r"only|just|solo",
    "merely": r"only|just|solo",
    "always": r"always|allways|siempre|every ?(?:time|day)",
    "alone": r"alone|by (?:my|your|him|her)self|on (?:my|his|her|your) own",
    "first": r"first|1st|primero?",
    "last": r"last|final|finally|ultimo",
    "final": r"last|final|finally|ultimo",
}

# 'No you didnt,' in single quotation marks: a message's own words, where it has them
_SINGLE = re.compile(r"(?<!\w)'(?=\w)(?P<q>[^\"\n]{2,}?)[.,?!]?'(?!\w)")

# ---------------------------------------------------------------- plain shapes

_NUMBER = (
    r"(?:\d[\d,.:]*|an?|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|fifteen"
    r"|twenty|thirty|forty|fifty|sixty|half|several|a few)"
)
_UNITS = r"(?:second|sec|minute|min|hour|hr|day|week|month)s?"
_LEADS = re.compile(  # words that come right after, by what the word is
    r"(?P<amount>only|merely) (?:(?:about|around|some|roughly|approximately|just|over|under) )?"
    rf"(?:(?:{_NUMBER}[ -]){{0,3}}{_UNITS})\b"
    r"|(?P<bound>no|not) (?:more|fewer|less|later|earlier|longer) than\b|(?P<both>not) only\b"
    r"|(?P<name>first|last) (?:names?|initials?)\b"
    rf"|(?P<span>first|last) (?:(?:{_NUMBER}) )?{_UNITS} (?:of|before|after)\b"
    # an amount that claim_answer.py holds against the records
    rf"|(?P<under>not) (?:even |quite )?{_NUMBER} {_UNITS} (?:had |have |later|after|before|passed)"
    r"|(?P<longest>none|neither)(?: call| of (?:them|these|which))?"
    r" (?:ran|running|lasted|lasting|went|going) (?:past|over|beyond|longer than|more than)\b"
    r"|(?P<some>first|last) (?:two|three|four|\d) (?:digits|letters)\b",
    re.I,
)
_BLANK = re.compile(  # "no text", "without any accompanying words": what one message holds
    r"(?:no|without|nor|not|neither|unaccompanied by)\b(?: (?:any|an?|have|has|had|having|hold"
    r"|carry|contain|include|of (?:which|them|these|the two)|which|has|(?:accompanying|written"
    r"|message|typed|body|stored|separate|further|other)))*"
    r" (?:text|words?|caption|message (?:text|content))\b(?! (?:messages?|from|to|between|came"
    r"|passed|reached|was sent)\b)",
    re.I,
)
_NOT_TAKEN = re.compile(r"without (?:a |any |ever )?(?:connect(?:ion|ing)|an answer)\b", re.I)
_ONLY_HIM = re.compile(
    r"(?i:only|solely|exclusively|merely)(?: (?:by|with|to|from|for))?"
    r" (?P<n>[A-Z][\w'-]*(?: [A-Z][\w'-]*)*)"
)
_HE_ALONE = re.compile(r"(?P<n>[A-Z][\w'-]*(?: [A-Z][\w'-]*)*) (?:alone|(?:by|on) \w+(?: own)?)$")
_BUT = re.compile(r"(?:nobody|no one|no) (?:but|else|other(?! than))\b", re.I)
_EXCHANGE = re.compile(
    r"\b(?:exchange|conversation|chat|thread|contact|correspondence|communications?|calls|messages"
    r"|texts|session|discussion|day|evening|morning|night|afternoon)\b",
    re.I,
)
_NOT_ONE = re.compile(r"\b(?:none|neither|nobody|no one|no)\b", re.I)
_NOT_MISSED = re.compile(r"[^.;,]*\b(?:unanswered|missed|ignored|unreturned|declined)\b", re.I)
_OF_N = re.compile(rf" of (?:the|these|those|her|his|their) (?P<n>{NUMBER})\b", re.I)
_NONE_TAKEN = re.compile(
    r"(?:none|neither)\b[^;.]*?\b(?:was|were|got|being)(?: \w+)? (?:answered|picked up|taken"
    r"|connected)\b",
    re.I,
)
# "The first came at 9:20", "of these the last was", "after the first": one of several just told
# of, whose order claim_reach.py reads off the cited records
_ONE_OF = re.compile(  # but "the first of the two to name a price" says more than an order
    r"\bthe (?:first|earliest|last|latest)(?= (?:of (?:them|these|those"
    r"|which(?= (?:is|was|were|came|ran|began|started|lasted|at|on)\b)"
    r"|the (?:two|three|four|five|six|seven|eight|nine|ten|\d+))\b(?! to\b)"
    r"|(?:is|was|were|came|went|ran|began|started|arrived|left|lasted|lasting|coming|running"
    r"|being|having|one (?:started|came|was|titled|at))\b(?! to\b)|(?:at|on|from) )|,)",
    re.I,
)
_AFTER_IT = re.compile(
    r"\b(?:after|before|than|as|following|from|for) the (?:first|last)"
    r"(?=[.,;:]|$| (?:one|code|and|at|started|came|began|ended)\b)",
    re.I,
)
_IN_TURN = re.compile(
    r"\bfirst(?= (?:at|on|in|to|with|from|by|an?|the)\b[^.;]{0,160}?\b(?:and|then|followed by)\b"
    r"[^.;]{0,60}?(?:again|second|then|next|later|lastly|finally|\d|by|at))",
    re.I,
)
_TOLD_OF_MANY = re.compile(  # how many there were, so that the claim's own count is checked
    r"\b(?:two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|both|twice|second|next"
    r"|other|another|\d+ (?:\w+ )?(?:times|(?:call|message|text|picture|link|code|image|voicemail"
    r"|repl(?:ie)?)s))\b",
    re.I,
)


def problem(reach: Reach, p: Part) -> str:
    """Why a part called shown holds a denial, an only or a first that nothing carries, or ""."""
    rows = reach._rows(c.id for c in p.records)  # noqa: SLF001
    for t in reach._places(p):  # noqa: SLF001
        if why := _of(reach, p, t, rows):
            return why
    return ""


def _of(reach: Reach, p: Part, t: _Text, rows: Sequence[Any]) -> str:
    read = _read(reach, t, rows)
    own = [m for m in _WORD.finditer(t.all, t.start, t.end) if not _chose(t.all, m)]
    told = _reported(reach, p, own)
    for m in own:
        if m.start() in read or _plain(reach, t, m, rows):
            continue
        if _is_told(t, m) or _ITSELF.fullmatch(m[0]):
            told.append(m)
            continue
        kind = _kind(m)
        kinds = {"all" if kind == "only" else kind}
        if _BUT.match(t.all, m.start()):  # "with nobody else": only with him
            kinds.add("all")
        wide = _not_kept_to(reach, p, t, m)
        if all(reach._carried(wide, t, m, k, list(rows)) for k in kinds):  # noqa: SLF001
            return (
                f"{m[0]!r} is the claim's own word, and neither the records it cites nor a search"
                " shows it: the part with that word is open; what the records do hold can stay"
                " shown in a part of its own"
            )
    for m in told:
        lead = _LEADS.match(m.string, m.start())
        if lead and not lead["both"]:
            continue
        if not _says_so(rows, m):
            return (
                f"it says that a message says {m[0]!r}, or something like it, and no message it"
                " cites does: that is open, or it differs"
            )
    return ""


def _not_kept_to(reach: Reach, p: Part, t: _Text, m: re.Match[str]) -> Part:
    """The part without those searches that kept to the very person an only is about: "NOOR alone
    called" is not shown by a search of NOOR's calls."""
    who = _ONLY_HIM.match(t.all, m.start())
    name = who["n"] if who else None
    if not name and (x := _HE_ALONE.search(t.all[: m.end()])):
        name = x["n"]
    if not name:
        return p
    plain = ca._plain(name)  # noqa: SLF001

    def keeps(filters: dict[str, str]) -> bool:
        named = [v for k in ("with", "from", "to") if (v := filters.get(k))]
        full = [ca._plain(n) for v in named for n in (v, *reach.search.names_for(v))]  # noqa: SLF001
        return any(plain in n or n in plain for n in full if n)

    return p.model_copy(update={"searches": [s for s in p.searches if not keeps(s.filters)]})


def _kind(m: re.Match[str]) -> str:
    return "none" if m["no"] or m["nt"] else str(m.lastgroup)


def _reported(reach: Reach, p: Part, own: Sequence[re.Match[str]]) -> list[re.Match[str]]:
    """The words in what the part says that a message says, which its own words leave out."""
    left = Counter(m[0] for m in own)
    out = []
    claim = ca._blank(reach.claim)  # noqa: SLF001  # "had not | called her": cut after its "not"
    at = max(claim.find(ca._blank(p.words)), 0)  # noqa: SLF001
    for m in _WORD.finditer(claim, at, at + len(p.words)):
        if left[m[0]]:
            left[m[0]] -= 1
        elif not _chose(m.string, m):
            out.append(m)
    return out


def _says_so(rows: Sequence[Any], m: re.Match[str]) -> bool:
    """Whether a cited message has such a word itself, and of the same thing: "that he had not
    opened it" beside "i havent opened it", and never beside "not coming, i opened it"."""
    texts = [r.text for r in rows if r.group and (r.text or "").strip()]
    if not texts:
        return _kind(m) == "none"
    said = sorted((r for r in rows if r.group and r.text), key=lambda r: r.ts or "")
    asked = [r.text for r in said if r.direction != said[-1].direction][-1:]
    if asked:  # a question, and what was answered
        texts = [said[-1].text]
    word = m[0].lower()
    if word.startswith(("by ", "on ")):
        word = "alone"
    if _NOT_ONLY.match(m.string, m.start()):
        return any(_NOT_ONLY.search(x) for x in texts)
    if word in ("nobody", "no one"):
        same = re.compile(r"\b(?:nobody|no ?one|none|nadie|not (?:a|one) \w+)\b", re.I)
    elif _kind(m) == "none":
        same = _SAYS_NO
    else:  # the latest of them answers the others: "is that the only one" "no"
        if re.search(r"(?:\bnot|n['’]t) $", m.string[: m.start()]):
            return True  # "not only", which was read at its "not"
        same = re.compile(
            rf"(?<!\bnot )(?<!nt )(?<!n't )\b(?:{_SAME_WORD.get(word, re.escape(word))})\b", re.I
        )
        texts = texts[-1:]
    that = _THAT.match(m.string, m.end()) if _ITSELF.fullmatch(m[0]) else None
    of = _THING.match(m.string, that.end() if that else m.end())
    words = re.findall(r"[^\W\d_]+", of[0] if of else "")
    after = [x for w in words if (x := {_stem(w)} if _NO.fullmatch(w) else _content(w))]
    if after:
        want = after[0]
    elif _kind(m) == "none" and _AN_ACT.match(word) and not (of and re.search("\\0|   ", of[0])):
        return False  # "he denied it": of what, code cannot tell
    elif word in ("nothing", "none") or _kind(m) == "only":  # "been paid nothing", "cash only"
        held = _BEFORE.search(m.string[: m.start()])[0].split()
        if _kind(m) == "only":
            held = held[-1:]
        want = next((x for w in reversed(held) if (x := _content(w))), set())
    else:  # "that he had not", "that it was not his"
        want = set()
    number_too = bool(re.match(r" \d", m.string[m.end() :]))
    side = set(_SIDE.findall((of[0] if of else "").lower()))
    for x in texts:
        for c in _clauses(x):
            if same is _SAYS_NO and c.denied and not c.stems:  # "u coming" "no", "not yet"
                if any(want & _content(q) for q in asked):
                    return True
            # "no they changed it": the "no" answers, and what follows is said
            c = c._replace(text=_ANSWERS.sub(" ", c.text)) if c.stems else c
            held = c.text if number_too else _NOT_A_NUMBER.sub(" ", c.text)
            if _kind(m) != "none" and want:
                near = any(want & _content(_beside(held, y)) for y in same.finditer(held))
            else:
                near = bool(same.search(held)) and (not want or bool(want & _content(c.text)))
            if near:
                if side <= set(_SIDE.findall(x.lower())):
                    return True
    return False


def _beside(text: str, m: re.Match[str]) -> str:
    """The two words before an only and the four after it, up to a "no" on either side."""
    before = re.split(_NO, text[: m.start()])[-1].split()[-2:]
    after = re.split(_NO, text[m.end() :])[0].split()[:4]
    return " ".join([*before, *after])


def _chose(text: str, m: re.Match[str]) -> bool:
    return bool(_CHOSE.fullmatch(m[0])) and not text.startswith(" against", m.end())


def _read(reach: Reach, t: _Text, rows: Sequence[Any]) -> set[int]:
    """Where the words stand that claim_reach.py reads, or that a missed call's mark says."""
    text = without_untaken(t.all) if any(r.direction == "missed" for r in rows) else t.all
    text = claim_gaps.GAP.sub(lambda m: " " * len(m[0]), text)
    out = {n for n, (a, b) in enumerate(zip(text, t.all, strict=True)) if a != b}
    # "none of them was answered"
    out -= {m.start() for m in _NOT_ONE.finditer(t.all) if not _all_missed(reach, t, m, rows)}
    held = [_level(r.text) for r in rows if r.group and r.text]
    for q in _SINGLE.finditer(t.all.replace("’", "'").replace("‘", "'")):
        if any(_level(q["q"]) in x for x in held):
            out |= set(range(q.start(), q.end()))
    out |= {m.start() for m, _, _ in reach._spoken(t, text, list(rows))}  # noqa: SLF001
    if any(r.direction == "missed" for r in rows):  # "none of them went unanswered"
        out -= {m.start() for m in _NOT_ONE.finditer(t.all) if _NOT_MISSED.match(t.all, m.end())}
    return out


def _level(text: str) -> str:
    return " ".join(re.findall(r"\w+", text.casefold()))


def _all_missed(reach: Reach, t: _Text, m: re.Match[str], rows: Sequence[Any]) -> bool:
    """Whether every call that a "none" speaks of is cited and was missed."""
    if _NOT_MISSED.match(t.all, m.end()):  # "none of them went unanswered"
        return False
    if not rows or any(r.direction != "missed" for r in rows):
        return False
    if n := _OF_N.match(t.all, m.end()):
        return len(rows) >= (number(n["n"]) or 0)
    others = (reach.search.row(c.id) for p in reach.parts for c in p.records)
    return all(r.direction == "missed" for r in others if r and not r.group)


def _is_told(t: _Text, word: re.Match[str]) -> bool:
    """Whether a word stands in what somebody is said to have said, and not in what the claim or
    its records are said to show."""
    before = t.all[t.sentence(word.start())[0] : word.start()]
    if _LINE.search(before):
        return True
    m = _TOLD.search(before)
    if not m or _NOT_A_PERSON.search(before[: m.start()]):
        return False
    if "," in m[0] and (word["no"] or word["nt"]):
        if _OF_SAYING.match(t.all[word.end() :].lstrip()):
            return False
    aside = _ASIDE.search(before[: m.start()]) or re.match(r"\w+ing\b", before)
    return not (aside and "," in m[0])


def _plain(reach: Reach, t: _Text, m: re.Match[str], rows: Sequence[Any]) -> bool:
    """Whether the word has a shape that denies nothing, or that the records themselves settle."""
    if _LEADS.match(t.all, m.start()):
        return True
    if m[0].lower().endswith(" with"):  # a message that "opened with" some words
        return not _EXCHANGE.search(t.all[t.sentence(m.start())[0] : m.start()])
    if _BLANK.match(t.all, m.start()):  # some record it cites holds no words
        return any(r.group and not (r.text or "").strip() for r in rows)
    if _NOT_TAKEN.match(t.all, m.start()) or _NONE_TAKEN.match(t.all, m.start()):
        return _all_missed(reach, t, m, rows)
    if not (m["first"] or m["last"]):
        return False
    if not _TOLD_OF_MANY.search(t.all[: m.start()] + t.all[m.end() :]):
        return False
    return any(
        x.start() <= m.start() < x.end()
        for rx in (_ONE_OF, _AFTER_IT, _IN_TURN)
        for x in rx.finditer(t.all)
    )
