"""Whether a message that holds the letters of a name holds the name. "he will pay" names no Will,
"the bill is due" no Bill, and "mrs green was there" no Mr. Green."""

from __future__ import annotations

import re
from collections.abc import Sequence

# names that are also plain words of a text message
_WORDS = frozenset(
    "will bill may mark frank rich grant rose ace april june august march hope art jack dawn gem"
    " chase pat rob sue drew nick ray peg gene jay chip miles hunter cash king baker young green"
    " brown white black long price park west mason sunny summer autumn faith joy grace angel"
    " christian dean duke earl prince major judge bishop pope sandy misty crystal ruby amber jade"
    " pearl lily daisy iris ivy holly ginger olive basil reed cliff forest dale glen lane rusty red"
    " blue buddy junior tiny slim shorty smoke ghost star sky river stone rock wolf fox bear bird"
    " fish lamb knight case law sharp smart wise good best love money doc coach pops mama uncle"
    " papa bud guy man boss chief captain stroke carter ford day trip chance skip buck bud colt"
    " drake dash rocky ransom storm trace penny patience victor wade ward page gay dick randy tad"
    " tuck bob don win lance pierce tanner porter cook butler parker hall wood woods bush banks"
    " max rivers waters fields hill hills church swift strong short small little rush speed".split()
)
_NEXT = frozenset(  # what follows a person who is spoken of
    "was is has had said says will would can could got gets wants wanted came comes went left"
    " called texted told did does knows knew owes paid pays took gave needs just n and or jr sr too"
    " also already aint isnt wasnt didnt doesnt should might must never still always there here"
    " tonight tomorrow today now coming going".split()
)
_BEFORE = frozenset(  # and what stands right before one
    "call called calling ask asked tell told text texted with w for from to and n or see saw meet"
    " met about bout hey hi yo yeah ok pay paid give gave by at tht that said say says is its"
    " it's named name know believe get if cuz bc like between either both off of than owe owes"
    " bring take pick thats told where wheres hows whos when lol".split()
)
_NO_NAME = frozenset(  # right before a plain word: "the bill", "i will", "she rose"
    "the a an my your ur yo'ur his her their our this these those some any no not i he she we u you"
    " they it who what dont don't do does did be been im i'm hes shes were we're your're youre so"
    " very too more most all every each one two".split()
)
_OBJECT = frozenset(  # right after a verb: "mark my words", "sue him", "jack it up"
    "me him her them it that this these those my the a an ur your his their our us u you i we they"
    " he she up down off out in on".split()
)
_TITLES = {
    **dict.fromkeys(("mr", "mister"), "mr"),
    **dict.fromkeys(("mrs", "ms", "miss", "missus"), "ms"),
    **dict.fromkeys(("dr", "doc", "doctor"), "dr"),
    **dict.fromkeys(("det", "detective"), "det"),
    **dict.fromkeys(("sgt", "sergeant", "sarge"), "sgt"),
    **dict.fromkeys(("lt", "lieutenant"), "lt"),
    **{w: w for w in "officer deputy agent judge coach pastor uncle aunt auntie cousin"
                     " captain".split()},
}  # fmt: skip
_TITLE = rf"(?:{'|'.join(_TITLES)})"
_WITH_TITLE = re.compile(rf"\b({_TITLE})\.? ((?-i:[A-Z])[\w'’-]+)", re.I)


def _tokens(text: str) -> list[str]:
    return re.findall(r"[^\W_]+(?:['’][^\W\d_]+)?|[^\w\s]", text)


def only_a_word(name: str, before: str, texts: Sequence[str]) -> bool:
    """Whether a name of one word, such as "Will", stands in some messages only as the plain word.
    `before` is what the claim writes before it: "the Ford" is nobody's name."""
    word = re.sub(r"['’]s?$", "", name).casefold()
    if word not in _WORDS or re.search(r"\b(?:the|an?|in|on|his|her|their|my)\s+$", before, re.I):
        return False
    found = False
    for text in texts:
        said = _tokens(text)
        low = [re.sub(r"['’]s$", "", w.casefold()) for w in said]
        shouted = text.upper() == text
        for i, w in enumerate(low):
            if w != word:
                continue
            found = True
            prev, next_ = low[i - 1] if i else "", low[i + 1] if i + 1 < len(low) else ""
            if said[i].casefold() != w:  # "rob's truck"
                return False
            if prev in _NO_NAME:
                continue
            capital = said[i][0].isupper() and i and said[i - 1] not in ".!?" and not shouted
            if capital or prev == "@" or not next_ and not prev:
                return False
            if next_ in _NEXT:
                return False
            if prev in _BEFORE and next_ not in _OBJECT:
                return False
            if i == 0 and next_ and not next_[0].isalnum():  # "will, come over"
                return False
    return found


def other_title(text: str, texts: Sequence[str]) -> str:
    """A name that a claim gives with one title, "Mr. Green", and every message it cites with
    another, "mrs green", or ""."""
    for m in _WITH_TITLE.finditer(text):
        mine, name = _TITLES[m[1].casefold()], re.escape(re.sub(r"['’]s?$", "", m[2]))
        rx = re.compile(rf"(?:\b({_TITLE})\.? )?\b{name}\b", re.I)
        held = [_TITLES[x[1].casefold()] if x[1] else "" for t in texts for x in rx.finditer(t)]
        if held and all(held) and mine not in held:
            return m[0]
    return ""
