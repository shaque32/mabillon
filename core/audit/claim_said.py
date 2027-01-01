"""What a claim reports somebody as having written, in its own words, against the message itself.

"QUILL told ADEYEMI that the lamp was fixed" has no quotation marks, so no quote is looked for.
What can still be compared is compared here: a room or a number, a name, a day of the week, before
or after, whether it was denied or only asked, and who owes whom. Each check speaks only when the
message says something else in the same place; what it words another way is left to the reader.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Sequence
from dataclasses import replace
from datetime import date, datetime
from itertools import pairwise
from typing import TYPE_CHECKING, Any, NamedTuple

from core.audit import claim_against, claim_days, claim_figures, claim_names, claim_undone
from core.audit import claim_answer as ca
from core.audit.claim_content import amounts_in, figures_in, number_changed, numbers_of
from core.audit.claim_counts import NUMBER, number
from core.audit.claim_who import (
    _CALENDAR,
    _DATED,
    _PLAIN_CAPITALS,
    _THINGS,
    _TITLE,
    GOT,
    SENT,
    fits,
)
from core.identity import aliases

if TYPE_CHECKING:
    from core.audit.claim_answer import AnswerCheck, Part

# ---------------------------------------------------------------- words

_EMPTY = frozenset(
    "a an the this that these those it its he she they him her them his their hers theirs i me my"
    " we us our you your u ur im ill ive id youre is are was were be been being am s re ll ve d"
    " do does did done doing have has had having will would shall should can could may might must"
    " to of in on at by for from with as and or but so if then than there here too also just only"
    " again still already now yet very really about around up out off over back not no yes ok okay"
    " some any all one ones both each who whom which what when where how why because while until"
    " till before after".split()
)
_HOLLOW = {"think", "know", "gonna", "got", "get", "want", "even", "belie", "go", "reall"}
_NO = re.compile(
    r"\b(?:not|never|no|nobody|noone|none|nothing|neither|nor|without|hardly|cannot|nope|nah|nowhere"
    r"|(?:ai|are|ca|could|did|do|does|had|has|have|is|might|must|need|should|was|were|wo|would)"
    r"n'?t|unable|den(?:y|ied|ies)|refus\w*|declin\w*)\b",
    re.I,
)
# a "not" that denies nothing: "why dont you", "dont forget to", "no problem"
_NO_DENIAL = re.compile(
    r"\b(?:no (?:problem|prob|worries|doubt|later than|(?:more|less|fewer) than|matter|rush"
    r"|biggie)|not (?:a problem|only"
    r"|later than|bad|just)|why (?:not|don'?t)|(?:don'?t|do not|never|didn'?t) (?:worry|forget"
    r"|mind|think twice)|can'?t (?:wait|you|u|we)|can'?t (?:help|go wrong)"
    r"|(?:would|do|did|could|is|are|was|have|wo|should)n'?t (?:you|u|we|it|he|she|they|that|mind))"
    r"\b",
    re.I,
)
_LESS = re.compile(  # other ways to deny
    r"\b(?:stop\w*|quit|fail\w*|forgot\w*|miss(?:ed|ing)?|without|instead|un\w{3,}|less|lost|out of"
    r"|too|only|away|gone|cancel\w*|skip\w*|sold|empty|broke\w*|dead|off|nvm|x|neg\w*|ain|late"
    r"|leave|hold off|pass on|wait|if|unless|until|till|rather|doubt\w*|dunno|idk|closed|w/?o)\b",
    re.I,
)
_YES = re.compile(
    r"\b(?:y(?:es|eah|ea|ep|up|a|as)?|ok(?:ay)?|k+|sure|deal|fine|cool|bet|agreed?|good|great|done"
    r"|works?|perfect|alright|aight|right|correct|exactly|true|of course|course|will do|sounds"
    r"|np|no problem|confirm\w*|copy|got it|gotcha|10-?4|i did|i am|it is|thanks?|thx|ty|si|da)\b",
    re.I,
)
# "out of paint" is told of "dont have any paint", "met him on friday" of "never met til friday"
_LACKS = re.compile(
    r"\b(?:out of|without|short of|lack\w*|missing|no longer|lost|sold|off|out|down|dead|gone"
    r"|await\w*|wait\w*|need\w*)\b",
    re.I,
)
_UNTIL = re.compile(rf"{_NO.pattern}[^.!?\n]*\b(?:until|till|til|unless|except|more than)\b", re.I)
# "against sharing it", "from telling anyone": what follows is what was not to be done
_NOT_DOING = re.compile(
    r"\b(?:against|from|instead of|rather than|avoid\w*|stop\w*|quit)"
    r" (?:[\w']+ )??[a-z]+ing\b",
    re.I,
)
_CLAUSE = re.compile(
    # and before a new subject: "i dont know i lost count"
    r"[.!;,\n:()]+|(?<=\?)|\s{2,}|(?<=\w) (?=(?:i|i'?m|i'?ve|i'?ll|u|we) )"
    r"|\b(?:but|and|so|cuz|cause|bc|because|if|when|unless|until|till|while|before|after|than|or|then)\b",
    re.I,
)
_TAG = re.compile(r"\b(?:right|ok(?:ay)?|k|yeah|yes|huh|no|correct|true|aint it|lol|deal)\W*\?$",
                  re.I)  # fmt: skip


def _plain(text: str) -> str:
    return unicodedata.normalize("NFKC", text).replace("’", "'").replace("‘", "'")


_PAST = {  # past forms that do not start like their verb
    past: verb
    for verb, pasts in {
        "bring": "brought", "buy": "bought", "break": "broke broken", "catch": "caught",
        "come": "came", "drive": "drove driven", "fall": "fell fallen", "find": "found",
        "forget": "forgot forgotten", "give": "gave given", "go": "went gone", "keep": "kept",
        "know": "knew known", "leave": "left", "lose": "lost", "make": "made", "meet": "met",
        "pay": "paid", "run": "ran", "say": "said says", "see": "saw seen", "sell": "sold",
        "send": "sent", "speak": "spoke spoken", "spend": "spent", "steal": "stole stolen",
        "take": "took taken", "tell": "told", "think": "thought", "throw": "threw thrown",
        "write": "wrote written", "hold": "held", "feel": "felt", "hear": "heard",
    }.items()
    for past in pasts.split()
}  # fmt: skip


_SHORT = {
    "tmrw": "tomorrow", "tmr": "tomorrow", "tmw": "tomorrow", "tues": "tuesday", "tue": "tuesday",
    "wed": "wednesday", "weds": "wednesday", "thur": "thursday", "thurs": "thursday",
    "thu": "thursday", "fri": "friday", "mon": "monday", "sat": "saturday", "sun": "sunday",
}  # fmt: skip


def _stem(w: str) -> str:
    w = w.casefold().replace("'", "")
    w = _SHORT.get(w, w)
    w = _PAST.get(w, w)
    return re.sub(r"(?<=\w\w)(?:ing|(?<!\b[nfsw]e)ed|es|s|e)$", "", w)[:5]  # but "need"


def _content(text: str) -> set[str]:
    return {
        _stem(w)
        for w in re.findall(r"[^\W_]+(?:'[a-z]+)?", _NO.sub(" ", text))
        if w.casefold().replace("'", "") not in _EMPTY and not re.fullmatch(r"\d+", w)
    }


class _Said(NamedTuple):
    """One clause of a message or of what a claim reports."""

    text: str
    stems: set[str]
    denied: bool
    asked: bool


def _clauses(text: str) -> list[_Said]:
    out = []
    for whole in re.split(r"(?<=[.!?\n])", _NO_DENIAL.sub(" ", _plain(text))):
        asks = whole.rstrip().endswith("?") and not _TAG.search(whole)
        for x in _CLAUSE.split(whole):
            if re.search(r"\w", x or ""):
                out.append(_Said(x.strip(), _content(x), bool(_NO.search(x)), asks))
    return out


def _denies(h: _Said, stems: set[str]) -> bool:
    """Whether the first word of weight after a "not" is one of these: "teresa owes me 80 still
    hasnt paid" does not deny that she owes it."""
    for m in _NO.finditer(h.text):
        if m[0].casefold() in ("nah", "nope"):
            continue  # it answers, and what follows is said: "nah telegram now"
        after = [_content(x) for x in re.findall(r"[^\W\d_]+", h.text[m.end() :])]
        if next((x for x in after if x), {""}) <= stems:
            return True
        if next((x for x in after if x - _HOLLOW), {""}) <= stems:
            return True
    return False


# "i didnt pay for lunch, u did": somebody else did it
SOMEBODY_DID = re.compile(r"\b(?!i\b|we\b)[a-z]+ (?:did|does|do|has|have|will|can)\b(?! \w)", re.I)


def may_agree(told: str, h: _Said, held: Sequence[_Said]) -> bool:
    """Whether what a report says may stand beside a clause that denies the same words: it tells
    the lack itself, the denial has an end, or another clause of the message says the rest."""
    whole = " ".join(x.text for x in held)
    if (m := _LACKS.search(told)) and not {_stem(w) for w in _words(m[0])} & {
        _stem(w) for w in _words(whole)
    }:
        return True
    # the clauses are cut at "until": it stands right after the one that denies
    if _UNTIL.search(whole) or SOMEBODY_DID.search(whole):
        return True
    rest = _content(told) - h.stems
    return bool(h.stems - _content(told)) and any(
        rest & x.stems for x in held if not x.denied and not x.asked
    )


def _denied_words(text: str) -> set[str]:
    """What stands after each "not", up to the end of its clause."""
    return {w for c in _clauses(text) for m in _NO.finditer(c.text)
            for w in _content(c.text[m.end() :])}  # fmt: skip


_HALF_DAY = re.compile(r"(?<=\d) ?([ap])\.? ?m\b\.?", re.I)
_BARE = frozenset("a an the me us please pls plz just".split())
_WHEN_ELSE = re.compile(r"(?:today|tomorrow|tmrw|tonight|sharp|then|\w+day|pm|am)$", re.I)
_OPEN_ASK = re.compile(r"\?|\b(?:or|if|maybe|unless|let|not|instead)\b", re.I)


def _asks_the_same(said: str, texts: Sequence[str]) -> bool:
    """Whether "to meet at 5" is what one message asks, "meet me at 5 pm": the same words in the
    same order up to the one number it gives, opening a clause, and no other number beside it."""

    def words(text: str) -> list[str]:
        out = re.findall(r"[^\W_]+(?:'[a-z]+)?|\0", text.casefold())
        return [w for w in out if w not in _BARE]

    def read(text: str) -> tuple[str, list[tuple[float, str]]]:
        """The text with each number as one mark, and the numbers."""
        text = _HALF_DAY.sub(lambda m: f" {m[1].lower()}m", _plain(text))
        found = amounts_in(re.sub(r"(?<=\d):00\b(?!:)", "", text))
        return found[0], found[1]

    own, figures = read(re.sub(r"^\W*to ", "", said))
    wanted = words(own)
    if len(texts) != 1 or len(figures) != 1 or len(wanted) < 2 or _WEIGHS.search(own):
        return False
    text, held = read(texts[0])
    if held != figures or any(x.search(text) for x in (_NO, _OPEN_ASK, _WEIGHS)):
        return False
    for clause in re.split(r"[.!,;\n]+|\b(?:and|then|ok|okay|so)\b", text):
        got = words(clause)
        after = got[len(wanted) :]
        if got[: len(wanted)] == wanted and all(map(_WHEN_ELSE.match, after)):
            return True
    return False


class _Report(NamedTuple):
    """What a part reports of what was written."""

    text: str  # its own words, quotes blanked
    start: int  # where it stands in the claim
    verb: str
    asked: bool  # "to bring it": asked for, not stated
    quotes: bool  # whether some of it stands in quotation marks
    mine: list[Any]  # the cited messages of whoever is said to have written it
    lead: str = ""  # the words of the same report that stand in the parts before


# ---------------------------------------------------------------- numbers and names

_CODE = re.compile(r"(?<![\w$€£#.:/-])(?:\d+[A-Za-z]{1,2}|[A-Za-z]{1,2}-?\d+[A-Za-z]?)(?![\w-])")
_NO_CODE = re.compile(
    r"\d+(?:st|nd|rd|th|am|pm|k|x|g|gs|kg|lb|oz|mg|mm|cm|km|ft|in|hr|h|m|s|mi|gb|tb|yo)", re.I
)
_PLACE = re.compile(
    r"\b(?:room|unit|apt|apartment|suite|gate|door|lane|bay|locker|building|bldg|floor|table|row"
    rf"|seat|exit|slot|spot|space|aisle|pier|dock|slip|lot)\.? #?(?P<n>\d+|{NUMBER})\b(?! ?[:/]\d)",
    re.I,
)
_NUMBER = re.compile(rf"(?<![\w$€£.,:/-])(?P<n>\d+|{NUMBER})(?![\w:/-]|[.,]\d)", re.I)
_LOOSE_LENGTH = re.compile(r"\b(?:hours?|minutes?|feet|foot|pounds?)(?:,? and)? $", re.I)
_HEDGED = re.compile(r"\b(?:about|around|approximately|roughly|nearly|almost|some) $", re.I)
_GAP_AFTER = re.compile(r"[ -][a-z]+ (?:later|after|before|earlier|of|apart)\b", re.I)
_NAME = re.compile(r"(?<![\w@.'’-])[A-Z][\w'’&-]*(?: (?:[A-Z][\w'’&-]*|\d+\b))*")
_ACRONYMS = frozenset(
    "FBI DEA ATF DHS HSI ICE CBP USPIS USPS UPS IRS SMS MMS RCS GPS PDF UTC GMT EST EDT CST CDT MST"
    " MDT PST PDT AKST HST IMEI IMSI SIM UFED CEL VIN PIN ATM LLC INC USA USD EUR TX CDR CCTV DVD"
    " JPEG JPG PNG HEIC GIF URL ZIP NOT AND THE PHONE DEVICE".split()
)
_OPENS = re.compile(r"(?:^|[.;:!?]\W+|\n\W*)[A-Z]")
_NOBODY = re.compile(
    r"\b(?:[A-Z]\w+ ){0,2}(?:Standard |Daylight )?Time\b|\b[A-Z][a-z]+[- ]language\b"
    r"|\b(?:New Year|(?:St\.? |Saint )?(?:Patrick|Valentine))['’]s\b|\bSt\.? (?=[A-Z])"
    r"|\b[A-Z][a-z]+(?= time\b)"
    r"|\b(?:Motorola|Samsung|Apple|Google|Huawei|Xiaomi|Nokia|Sony|OnePlus|Galaxy|Pixel)\b"
    r"|\b(?:i?Cloud |Google )?(?:Drive|Maps|Photos|Docs)\b|\b\w*_\w+(?:\.\w+)?|\w+\.\w{3,4}\b"
)
_FEASTS = frozenset("halloween christmas easter thanksgiving god lord internet tv wifi ok".split())


_ENGLISH = frozenset(
    "the you u im my your ur it its is are was were what that this these for with without of not"
    " dont cant didnt got get have has had will can could would should at and be been if so ok hey"
    " just when where who how why here there we they he him his her she them our do does did up out"
    " off till until still from about back then than now all some any more too went took take came"
    " come call text need want know think see say said tell told good need today tonight tomorrow"
    " tmrw yes yeah please thanks one two monday tuesday wednesday thursday friday saturday"
    " sunday".split()
)


def _foreign(text: str) -> bool:
    """Whether a message is in another tongue than the claim, which then puts it in its own words:
    in other letters, or several words and none of the small ones that English cannot do without."""
    if any(c.isalpha() and c > "\u024f" for c in text):
        return True
    words = _words(text)
    return len(words) > 4 and not _ENGLISH & set(words)


def _words(text: str) -> list[str]:
    return re.findall(r"[^\W_]+", _plain(text).replace("'", "").casefold())


_STREETS = {
    "st": "street", "ave": "avenue", "av": "avenue", "rd": "road", "dr": "drive", "ct": "court",
    "blvd": "boulevard", "ln": "lane", "pl": "place", "hwy": "highway", "pkwy": "parkway",
    "sq": "square", "ter": "terrace", "cir": "circle", "apt": "apartment", "bldg": "building",
}  # fmt: skip


def _like(name: str, texts: Sequence[str]) -> bool:
    """Whether some texts hold a name, each of its words in full, or its initials. Another spelling
    or a short form may be somebody else: "Marco" is no "Mario" and no "Marcos"."""
    said = [w.casefold() for w in re.findall(r"[^\W_]+", re.sub(r"['’]s?\b", "", name))]
    held = [w for t in texts for w in _words(t)]
    held += [w for t in texts for w in _words(re.sub(r"['’]s\b", "", t))]  # "marco's truck"
    if len(said) > 1:  # "Maple View" as "mapleview", "Harbor Diner" as "HD"
        if "".join(said) in "".join(held) or "".join(w[0] for w in said) in held:
            return True
    held += [a + b for a, b in pairwise(held) if len(a + b) > 4]  # "Cash App" is "CashApp"
    held += [w for h in held for w in re.findall(r"[^\W\d]+", h)]  # "0109TracFone:10"
    held += [_STREETS[w] for w in held if w in _STREETS]  # "alder ct" is "Alder Court"
    said = [_STREETS.get(w, w) for w in said if w not in _PLAIN_CAPITALS] or said  # "June"
    return bool(said) and all(w in held for w in said)


def _beside(text: str, a: int, b: int) -> tuple[str, str]:
    """The words of weight right before and right after a number: "hold two", "three days"."""
    left = [w for w in re.findall(r"[^\W\d_]+", text[:a])[-3:] if w.casefold() not in _EMPTY]
    right = re.match(r"\W{0,2}(?:of (?:the|them|those) )?([^\W\d_]+)", text[b:])
    next_ = right[1].casefold() if right else ""
    if unit := claim_against.UNIT.get(next_):  # "30 mins" and "20 minutes" are of one unit
        return _stem(left[-1]) if left else "", unit
    next_ = next_ if len(next_) > 2 and next_ not in _EMPTY else ""
    return _stem(left[-1]) if left else "", _stem(next_) if next_ else ""


# ---------------------------------------------------------------- days, halves, sides

_WEEKDAYS = "monday tuesday wednesday thursday friday saturday sunday".split()
_DAY_NAME = re.compile(rf"\b({'|'.join(_WEEKDAYS)})s?\b", re.I)
_A_WEEKDAY = re.compile(
    r"\b(?:mon|tues?|wed(?:nes)?|thu(?:rs?)?|fri|satur|sun)day\b|\b(?:tues|thurs?)\b", re.I
)
_MONTH_NAME = re.compile(
    r"\b(January|February|March|April|May|June|July|August|September|October|November|December)\b"
    r"(?! \d)"
)
_NTH = re.compile(  # and no "the 3rd payment"
    r"\bthe (\d{1,2})(?:st|nd|rd|th)\b"
    r"(?= ?(?:$|[^\w ]|(?:at|by|in|for|from|and|or|to|instead|but|before|after|around)\b))",
    re.I,
)
MONTHS = frozenset(
    "january february march april may june july august september october november december".split()
)
_BEFORE_A_NAME = (
    _PLAIN_CAPITALS - MONTHS
) | frozenset(  # what opens a sentence right before a name
    "both all only either neither nor again finally instead also likewise similarly meanwhile later"
    " eventually still not once whenever wherever whether regarding concerning besides despite"
    " except unlike like including did does was were is had has have can could would will may"
    " neither defendant suspect witness victim mister contact user account calls texts"
    " captain coach chief professor prof reverend rev pastor father nurse councilman senator judge"
    " special agent agents detective officer sergeant sgt det lieutenant lt inspector deputy"
    " trooper investigator examiner analyst major colonel corporal private general mayor sheriff"
    " uncle aunt auntie cousin grandpa grandma sir madam miss mister missus doc dr brother sister"
    " attorney supplier buyer seller dealer courier driver landlord tenant manager owner".split()
)
_SIDE_OF = re.compile(
    r"\b(?P<w>before|b4|by|until|till|til|after|past)\b,? "
    r"(?P<x>(?:the |my |his |her |their |your |ur )?(?:\d{1,2}(?::\d\d)?|[^\W\d_]{3,}))",
    re.I,
)
_LATE = ("after", "past")
_OF_CLOCK = re.compile(r"(?<![\d:.$])(\d{1,2})(?::(\d\d))? ?([ap])\.?m\b", re.I)
_PARTS = {"morning": "morning|am", "afternoon": "afternoon|noon|lunch|pm", "evening": "evening|eve"
          "|tonight|night|tonite|pm|dinner", "night": "night|tonight|tonite|evening|late|pm"
          "|midnight"}  # fmt: skip
_WHOLE = re.compile(r"\b(?:full|whole|entire|all of)\b", re.I)
_HALF = re.compile(r"\bhalf\b", re.I)

# ---------------------------------------------------------------- short answers

_ONLY_THAT = re.compile(  # "that it was", "that she already had", "that he would not"
    r"(?:that )?\W*(?P<who>[\w' .-]{1,30}?) (?:already |also |indeed )?(?:was|were|is|did|had|would"
    r"|could|will|can|has|does|do|should|might)(?P<no>(?: not|n't)?)(?: already| so| indeed)?\W*",
    re.I,
)
_STARTS_NO = re.compile(r"^\W*(?:no|nope|nah|naw|never|not|nothing|negative)\b(?! (?:problem|prob"
                        r"|worries|doubt)\b)", re.I)  # fmt: skip
_STARTS_YES = re.compile(r"^\W*(?:yes|yeah|yea|yep|yup|ya|sure|of course|it is|i did|i am)\b", re.I)
_AGREES = re.compile(  # and of a sum: "confirmed that number", "that she could do it"
    r"\b(?:confirm|accept|agree|approv|match)\w* (?:to |with |on )?(?:that|this|the|his|her|their)"
    r" (?:same )?(?:number|amount|figure|price|total|count|sum|offer|quantity)\b"
    r"|\bthat (?:it|this|that|he|she|they)(?: \w+)? (?:was|were|would be|could do (?:it|that|so)"
    r"|can do (?:it|that)|would do (?:it|that)|would take (?:it|that)|worked)"
    r"(?: (?:fine|ok|okay|good|acceptable|a deal|enough|right|correct))?\W*$",
    re.I,
)
_ME = r"(?:me|us)"
_YOU = r"(?:you|u|ya|yall)"
_I = r"(?:i|im|ill|ive|id|i'm|i'll|i've|i'd|we)"
_U = r"(?:you|u|ya|ur|youre|you're|you'll|youll|you've|youve)"
_GIVEN_TO = re.compile(rf"{_I} (?:\w+ )?(?:get|have)\b[^.!?\n]*? (?:to|for) {_YOU}\b")
_ASKS = re.compile(r"ask|request|wonder|propos|suggest|offer|invit|urg|react|begg|direct|instruct")


_EACH_ABOUT = re.compile(
    r"\b(?:each|all|both)(?: of (?:them|which))? (?:about|concerning|regarding|mentioning"
    r"|(?:asking|saying|telling)(?: \w+)? (?:for|about|that)) (?P<what>[^,.;]*)"
    r"|\b(?:asked|wrote|told|texted)(?: \w+)? (?:twice|(?:two|three|four) times)"
    r" (?:for|about|that|if|whether|to) (?P<of>[^,.;]*)", re.I)  # fmt: skip
_TIMES = re.compile(r"\b(?:each|twice|both times|(?:two|three|four|five) times)\b", re.I)
_POINTS = re.compile(r"\b(?:it|its|that|this|them|those|these|one|ones|please|pls)\b", re.I)
# a small word that turns what is said: with one of these a reader must judge
_WEIGHS = re.compile(
    r"\b(?:before|after|until|by|all|only|both|still|again|never|every|had|if|unless|more|less|most"
    r"|least|about|almost|than|he|they|him|them|his|their)\b",
    re.I,
)
_OF_A_FIGURE = frozenset(
    _stem(w) for w in "price cost costs amount number room total sum lot".split()
)


_NAMED_MONTH = f"(?:{'|'.join(m.capitalize() for m in sorted(MONTHS))})"
_A_MONTH = re.compile(  # where "June" or "May" is no person
    rf"\b(?:until|till|last|next|this|through|throughout|between) {_NAMED_MONTH}\b"
    rf"|\b{_NAMED_MONTH}(?= (?:and|or|to|through|until) (?:\d|{_NAMED_MONTH}\b))"
)


class Said:
    """The checks on reported words, over one answer."""

    def __init__(self, check: AnswerCheck) -> None:
        self.check, self.search = check, check.search

    def reports(self, claim: str, p: Part, rows: Sequence[Any]) -> list[_Report]:
        """What a part reports a side of the messages it cites as having written."""
        at, end = self.check._span(claim, p)
        read = self.check.who.reading(claim)
        on = self.check.who.on(rows)
        texts = [(r, o) for r, o in zip(rows, on, strict=True) if r.group and r.text.strip()]
        out = []
        # "offered 50, and HALE wrote that it was fine": the nearer verb tells it
        for t in {t.start: t for t in read.told}.values():
            a, b = max(at, t.start), min(end, t.end)
            if a >= b or not texts:
                continue
            mine = [r for r, _ in texts]
            if hasattr(t.teller, "pieces"):
                mine = [r for r, o in texts if fits(replace(t.teller, side=SENT, verb=""), o)]  # type: ignore[arg-type, type-var]
            elif hasattr(t.hearer, "pieces"):
                # "asked by QUILL about the lamp": the one named beside it told it
                side = SENT if t.hearer.side == SENT else GOT  # type: ignore[union-attr]
                mine = [r for r, o in texts if fits(replace(t.hearer, side=side, verb=""), o)]  # type: ignore[arg-type, type-var]
            if not mine:
                continue
            v = next((v.word for v in reversed(read.verbs) if v.end <= t.start), "")
            named = hasattr(t.teller, "pieces") and t.teller.named  # type: ignore[union-attr]
            if not named and re.match(r"repl|answer|respond", v) and all(r.ts for r in mine):
                last = max(mine, key=lambda r: r.ts)  # "he replied": the later side of the two
                mine = [r for r in mine if r.direction == last.direction]
            quotes = bool(re.search(r"[\"“”]", claim[a:b]))
            blank = ca._blank(claim)
            out.append(_Report(blank[a:b], a, v, t.asked, quotes, mine, blank[t.start : a]))
        return out

    def unlike(self, claim: str, p: Part, rows: Sequence[Any], near: Sequence[Any]) -> str:
        """Why what a part reports is not what its messages say, or "". `near` are all the
        messages the answer cites."""
        texts = [r for r in rows if r.group]
        reports = self.reports(claim, p, rows)
        if why := (
            self._agreed(claim, p, texts)
            or self._each(p, texts, reports)
            or claim_against.beside_report(claim, p.words, rows, near)
        ):
            return why
        for t in reports:
            said = [r.text for r in t.mine]
            named = [r.text for r in near if r.group] + said
            foreign = any(map(_foreign, said))
            why = (
                # the lists are of English words: a short message may only look foreign
                self._numbers(claim, t, said)
                or self._names(t.text, texts, named)
                or self._days(t, named)
                or ("" if t.quotes else claim_undone.problem(t, [_plain(x) for x in said]))
                if foreign  # a name or a day in other letters is its own only by an alias
                else (
                    self._numbers(claim, t, said)
                    or self._names(t.text, texts, named)
                    or self._days(t, named)
                    or self._turned(t, said)
                    or self._roles(claim, t)
                    or claim_against.other_app(t, near)
                    or claim_against.of_another(self.search, claim, t, self._sides(texts))
                    or self._denied(t, said, near)
                    or self._others_words(t, texts)
                    or claim_against.problem(t, [r for r in near if r.group and r not in t.mine])
                )
            )
            if why:
                return why
        if texts and len(texts) == len(rows) and (why := self._others_named(claim, p, texts, near)):
            return why
        before = claim[: self.check._span(claim, p)[0]]
        return "" if reports else claim_against.problem_of_part(p.words, texts, before)

    def rest_of(self, claim: str, p: Part, rows: Sequence[Any]) -> str | None:
        """What a part says beside the words it reports, when the message holds those just as they
        are: its figures, its days and every word of weight, said by whoever is said to say it."""
        reports = self.reports(claim, p, rows)
        if not reports or self.unlike(claim, p, rows, rows):
            return None
        rest = ca._flat(claim)
        for t in reports:
            texts = [_plain(r.text) for r in t.mine]
            whole = " ".join(texts)
            clauses = [c for x in texts for c in _clauses(x)]
            asked = re.match(r"\W*whether ", t.text)  # "asked whether it was fixed": "is it fixed?"
            stems, held = _content(t.text[asked.end() :] if asked else t.text), _content(whole)
            figures = {
                float(number(m["n"])) for m in _NUMBER.finditer(ca._flat(t.text)) if m[0] != "one"
            }
            alike = _asks_the_same if t.asked else claim_undone.says_the_same_number
            if (t.quotes or not alike(t.text, texts)) and (
                t.quotes
                or _WEIGHS.search(t.text)
                or _denied_words(t.text) != _denied_words(whole)
                or stems - held - _OF_A_FIGURE
                or not (stems & held or figures)
                or figures - set().union(*map(figures_in, texts))
                or bool(_NO.search(t.text)) != bool(_NO.search(whole))
                or not t.asked
                and any(c.asked for c in clauses) != bool(asked)
                or re.search(rf"\b(?:{_YOU}|{_ME}|ur|your|will|ill|gonna|going|if|maybe)\b", whole)
                and not re.search(r"\bwould\b", t.text)
                or re.search(rf"\b{_YOU}\b", whole)
            ):
                return None
            rest = rest[: t.start] + " " * len(t.text) + rest[t.start + len(t.text) :]
            rest = (
                re.sub(  # and the "told" that brings them
                    rf"\b{re.escape(t.verb)}\b(?=[^;]*$)",
                    lambda m: " " * len(m[0]),
                    rest[: t.start],
                )
                + rest[t.start :]
            )
        at, end = self.check._span(claim, p)
        return rest[at:end]

    def _each(self, p: Part, texts: Sequence[Any], reports: Sequence[_Report]) -> str:
        """What is said of each of several messages, "each about the lamp", "asked twice for it":
        one that shares no word with it, while another does, is not one of them."""
        flat = ca._flat(p.words)
        told = [m["what"] or m["of"] for m in _EACH_ABOUT.finditer(flat)]
        of_each = not told and len(reports) == 1 and not reports[0].quotes and _TIMES.search(flat)
        if of_each:
            told = [reports[0].text]
        for what in told if not ca._QUOTED.search(p.words) else ():
            words = _content(what)
            held = [(r, _clauses(r.text)) for r in texts]
            stems = {r.id: _content(r.text) for r in texts}
            first = next((r for r in texts if words & stems[r.id]), None)
            for r, said in held:
                if first and r.direction != first.direction:
                    continue  # what it answers, cited beside it
                if first and stems[r.id] and not words & stems[r.id] and not _POINTS.search(r.text):
                    return f"{r.id} says nothing of {what.strip()!r}, and the part says so of each"
                denied = [bool(x) and all(c.denied for c in x) for _, x in held]
                if of_each and not _NO.search(what) and said and all(c.denied for c in said):
                    if not all(denied) and len({o.direction for o, _ in held}) == 1:
                        return f"{r.id} denies {what.strip()!r}, and the part says so of each"
        return ""

    # ------------------------------------------------------------------ numbers

    def _numbers(self, claim: str, t: _Report, said: list[str]) -> str:
        for m in ca._CLOCK.finditer(t.text):  # "at 5 p.m." for "after 5"
            for hour in numbers_of(t.text):
                if m.start() == len(hour[2]) and (other := number_changed(hour, said)):
                    return f"{m[0]!r}: the message it cites says {other!r} there"
        run = " ".join(re.sub(r"[\W_]+", "", x.casefold()) for x in said)
        held = set().union(*map(figures_in, said))
        text = claim_figures.whole(self.search.without_names(t.text))
        said = [claim_figures.whole(x) for x in said]
        for m in _CODE.finditer(text):
            code = re.sub(r"\W", "", m[0].casefold())
            if not _NO_CODE.fullmatch(m[0]) and code not in run:
                return (
                    f"{m[0]!r} stands in no message it cites of whoever is said to have written it"
                )
        for m in _PLACE.finditer(text):
            if float(number(m["n"])) not in held:
                return (
                    f"{m[0]!r} stands in no message it cites of whoever is said to have written it"
                )
        for m in _NUMBER.finditer(ca._flat(text)):
            n = float(number(m["n"]))
            if n in held:
                continue
            before, after = _beside(text, m.start(), m.end())
            if _LOOSE_LENGTH.search(text[: m.start()]) or _GAP_AFTER.match(text, m.end()):
                continue  # "an hour and 30 minutes", "20 minutes after the call"
            for x in said:
                plain = _plain(x)
                for h in _NUMBER.finditer(plain):
                    far = abs(n - number(h["n"]))
                    if _HEDGED.search(text[: m.start()]) and far <= max(1, n / 4):
                        continue  # "about 20 minutes", of "18 min"
                    b, a = _beside(plain, h.start(), h.end())
                    if a and a == after or b and b == before and not (a and after):
                        return f"{m[0]!r}: the message it cites says {h[0]!r} there"
        return ""

    # ------------------------------------------------------------------ names

    def _sides(self, rows: Sequence[Any]) -> set[str]:
        """The words of every name of whoever some messages went between, and of their chats."""
        sides = set()
        for r in rows:
            for x in (r.sides[0], *r.sides[1], self.search.chat_account(r)):
                if x:
                    sides |= {w for n in (*self.search.printed(x, r.device_id),
                                          *self.search.called(x)) for w in _words(n)}  # fmt: skip
            sides |= {w for n in self.search.held_by(r.id) for w in _words(n)}
            sides |= set(_words(self.search.title(r)))
        return sides

    def _others_named(self, claim: str, p: Part, texts: Sequence[Any], near: Sequence[Any]) -> str:
        """The same for a name beside the words a part reports, "naming Mario as the buyer": it is
        a side of the messages, or it stands in one."""
        at, end = self.check._span(claim, p)
        rest = ca._blank(claim)
        for t in self.check.who.reading(claim).told:
            rest = rest[: t.start] + " " * (t.end - t.start) + rest[t.end :]
        sides = [x for x in self.check.who.reading(claim).people if x.side in (SENT, GOT)]
        pieces = [q for y in sides for q in y.pieces]
        for x in pieces:
            rest = rest[: x.start] + " " * (x.end - x.start) + rest[x.end :]

        # a sentence opens with a capital, "Late on March 4", and a zone or a tongue has one
        def small(m: re.Match[str]) -> str:
            word = re.match(r"[^\W\d_]+", claim[m.end() - 1 :])
            after = m.end() + len(word[0]) if word else -1
            named = any(x.start == after and x.kind == "name" for x in pieces)
            # "Mario Diaz texted", where the side is a Marco Diaz
            first = named and word and word[0].casefold() not in _BEFORE_A_NAME
            return m[0] if first else m[0].lower()

        text = _OPENS.sub(small, claim[:at] + rest[at:end])[at:]
        text = _NOBODY.sub(lambda m: m[0].lower(), text)
        return self._names(text, texts, [r.text for r in near if r.group], False)

    def _names(
        self, text: str, rows: Sequence[Any], named: list[str], reported: bool = True
    ) -> str:
        apps = {w for a in self.search.apps for w in _words(a)}
        sides = self._sides(rows)
        dated = [x.span() for rx in (_DATED, _A_MONTH) for x in rx.finditer(text)]
        # "June", "Will" and "Mark" may be people
        plain = (_PLAIN_CAPITALS - MONTHS - _CALENDAR) | _FEASTS | _THINGS | {"pacific"}
        if reported:  # "saying that Easter was fine"
            plain -= {"halloween", "christmas", "easter", "thanksgiving"}
            named = [*named, *("christmas" for t in named if re.search(r"\bx-?mas\b", t, re.I))]
        if other := claim_names.other_title(text, named):
            return f"no message it cites names {other!r}: it gives that name another title"
        for m in _NAME.finditer(text):
            words = [w.casefold() for w in re.findall(r"[^\W\d_]+", re.sub(r"['’]s\b", "", m[0]))]
            another = (  # "Mario Diaz", where the side is a Marco Diaz
                not reported
                and len(words) > 1
                and any(w in sides for w in words)
                and any(len(w) > 1 and w not in apps | sides | _BEFORE_A_NAME for w in words)
            )
            if (
                not words
                or re.match(r"(?:US|CA?|AU?)(?:\$|$)", m[0])
                and "$" in text[m.start() : m.end() + 1]
                or m[0].isupper()
                and len(m[0]) > 1
                and not self._somebody_else(m[0])
                and not another
                or any(w in apps | sides for w in words)
                and not another
                or all(
                    w in plain or w in MONTHS and any(a <= m.start() < b for a, b in dated)
                    for w in words
                )
                or re.search(rf"\b{_TITLE} $", text[: m.start()], re.I)
                or self._defined(m[0])
                or re.match(rf"{_TITLE} ", m[0], re.I)
                or re.search(r"(?:Special|Task Force) $|/$", text[: m.start()])
                or re.match(r"/[A-Z]\b", text[m.end() :])  # "R/O"
                or re.match(r"\. [A-Z ]", text[m.end() :])  # "M. Diaz", of a side
                and len(m[0]) == 1
                and any(w[0] == words[0] for w in sides if w)
                or re.fullmatch(r"[A-Z]{3}", m[0])  # "300 CAD"
                and re.search(r"\d $", text[: m.start()])
            ):
                continue
            # "she has it": whom it means is for a reader to say
            if not (
                _like(m[0], named)
                and not claim_names.only_a_word(m[0], text[: m.start()], named)
                or any(  # a name that an expert entered for them, in full
                    aliases.written(a, x)
                    for a in self.search.aliases_of(re.sub(r"['’]s\b", "", m[0]))
                    for x in named
                )
            ):
                return f"no message it cites names {m[0]!r}"
        return ""

    def _somebody_else(self, name: str) -> bool:
        """Whether a name in capitals, which is as a rule the document's own for a side or a phone,
        is a person of the case, or one that neither the document nor the case knows."""
        if re.search(r"\d|-", name) or len(name) < 3 or name in _ACRONYMS:
            return False
        folded = {w.casefold() for w in re.findall(r"[^\W\d_]+", name)}
        persons = aliases.person_names(self.search.conn).values()
        if folded <= {w for full, _ in persons for w in _words(full)}:
            return True
        known = {w for n in (*self.search.known, *self.search.phones) for w in _words(n)}
        return not (folded & known) and name not in (self.check.who.document or "")

    def _defined(self, name: str) -> bool:
        """Whether the document gives a name of its own: ("Alder Court"), "the Premises"."""
        rx = rf"[\"“](?:the )?{re.escape(name)}[\"”]"
        return bool(re.search(rx, self.check.who.document or "", re.I))

    # ------------------------------------------------------------------ days

    def sent(self, r: Any) -> list[datetime]:
        """The local time a message was sent, in every US zone when its own is not known."""
        zone = self.search.zone(r.device_id)
        return [r.ts.astimezone(z) for z in ([zone] if zone else claim_days.US_ZONES)]

    def _days(self, t: _Report, named: list[str]) -> str:
        low = " ".join(named).casefold()
        sent = [(r, x) for r in t.mine if r.ts for x in self.sent(r)]
        own = [x.date() for _, x in sent]
        told = {date(*d) for r, x in sent for d in claim_days.told([(r.text, x)]).near(True)}
        if any(_A_WEEKDAY.search(r.text) for r in t.mine):
            own = []  # it names a day, so its own is not meant
        for m in _DAY_NAME.finditer(t.text):
            n = _WEEKDAYS.index(m[1].casefold())
            if re.search(rf"\b{m[1][:3]}(?:s|r|rs|nes|ur)?(?:days?)?\b", low, re.I):
                continue
            if not any(d.weekday() == n for d in (*own, *told)) and re.search(r"[^\W\d_]{3}", low):
                return f"the message it cites names no {m[1]}, and none follows from its day"
        for m in _NTH.finditer(t.text) if _NTH.search(low) else ():
            if not any(d.day == int(m[1]) for d in (*own, *told)) and own:
                return f"the message it cites names another day than {m[0]!r}"
        for m in _MONTH_NAME.finditer(t.text):
            n = claim_days.month(m[1])
            if re.search(rf"\b{m[1][:3]}[a-z]*\b|\b0?{n}[/-]\d|\bmonths?\b", low, re.I):
                continue
            if not any(d.month == n for d in (*own, *told)):
                return f"the message it cites names no {m[1]}, and none follows from its day"
        return ""

    # ------------------------------------------------------------------ before, after, half

    def _turned(self, t: _Report, said: list[str]) -> str:
        """A word of the claim whose very opposite the message has in its place."""
        text, mine = _plain(t.text), [_plain(x) for x in said]

        def sides(x: str) -> set[tuple[str, bool]]:
            return {
                (re.sub(r"^(?:the|my|his|her|their|your|ur) ", "", m["x"].casefold())[:5],
                 m["w"].casefold() in _LATE) for m in _SIDE_OF.finditer(x)
            }  # fmt: skip

        held = set().union(*map(sides, mine))
        for what, late in sides(text):
            if (what, not late) in held and (what, late) not in held:
                return f"the message it cites says {'before' if late else 'after'} {what!r}"
        hours = {(int(m[1]), m[3].casefold()) for x in mine for m in _OF_CLOCK.finditer(x)}
        for m in _OF_CLOCK.finditer(text):
            h, half = int(m[1]), m[3].casefold()
            if (h, half) not in hours and (h, "a" if half == "p" else "p") in hours:
                return f"the message it cites gives the other half of the day than {m[0]!r}"
        low = " ".join(mine)
        for part, like in _PARTS.items():
            if re.search(
                rf"\b(?:in the|the next|this|that) {part}\b", text, re.I
            ) and not re.search(rf"\b(?:{like})\b|\d ?(?:{like})\b", low, re.I):
                other = re.search(r"\b(morning|afternoon|evening|night|tonight)\b", low, re.I)
                if other:
                    return f"the message it cites speaks of the {other[0]}, not the {part}"
        if _WHOLE.search(text) and _HALF.search(low) and not _WHOLE.search(low):
            return f"the message it cites speaks of half, not {_WHOLE.search(text)[0]!r}"  # type: ignore[index]
        if _HALF.search(text) and _WHOLE.search(low) and not re.search(r"\bhalf\b|50|1/2", low):
            return "the message it cites speaks of the whole, not half"
        return ""

    # ------------------------------------------------------------------ who to whom

    def _roles(self, claim: str, t: _Report) -> str:
        """ "that he owed QUILL 40", when the message to QUILL says "owes me"."""
        on = self.check.who.on(t.mine)
        low = " ".join(_plain(r.text).casefold() for r in t.mine)
        end = t.start + len(t.text)
        for x in self.check.who.reading(claim).people:
            if not (x.named and t.start <= x.start < end) or any(o.group for o in on):
                continue
            sent = all(fits(replace(x, side=SENT, verb=""), o) for o in on)
            got = all(fits(replace(x, side=GOT, verb=""), o) for o in on)
            if sent == got:
                continue
            left = re.search(r"([a-z]{3,}) $", claim[t.start : x.start])
            right = re.match(
                r" (?:(?:had|has|would|will|could|still|also) )*([a-z]{3,})", claim[x.end : end]
            )
            for m in (left, right):
                if not m or m[1] in _EMPTY:
                    continue
                stem = r"\b" + re.escape(re.sub(r"(?:ing|ed|es|s|e)$", "", m[1]))
                own, other = (
                    re.search(rf"{stem}\w{{0,4}} {who}\b" if m is left
                              else rf"\b{who} (?:\w+ )?{stem}", low)
                    for who in ((_ME, _YOU) if m is left else (_I, _U))
                )  # fmt: skip
                turned = own if got else other
                if turned and _GIVEN_TO.match(low, turned.start()) and got:
                    continue  # "ill get it to u": whom it went to gets it
                if turned and not (other if got else own):
                    whose = "its sender" if got else "whoever it went to"
                    return f"the message it cites says {turned[0]!r}, of {whose}"
        return ""

    # ------------------------------------------------------------------ denied, asked

    def _denied(self, t: _Report, said: list[str], near: Sequence[Any]) -> str:
        if re.match(
            r"\W*(?:whether|if|about|regarding|concerning|of|for|how|why|what|where|when"
            r"|who)\b|.*\b(?:asked|asking|wondered|whether)\b",
            t.lead + t.text,
            re.S,
        ):
            return ""
        held = [c for x in said for c in _clauses(x)]
        whole = " ".join(said)
        for c in _clauses(t.text):
            if not c.stems:
                continue
            here = [h for h in held if c.stems <= h.stems]
            if not here:
                continue
            if _NOT_DOING.search(c.text):
                continue
            if c.denied:
                pass
            elif _UNTIL.search(_plain(whole)) or any(may_agree(t.text, h, held) for h in here):
                continue
            elif all(_denies(h, c.stems) for h in here):
                return f"the message it cites denies it: {here[0].text!r}"
            if c.denied and not (_NO.search(_plain(whole)) or _LESS.search(whole)):
                return f"the message it cites denies nothing: {here[0].text!r}"
            if not t.asked and not _ASKS.match(t.verb) and all(h.asked for h in here):
                return f"the message it cites only asks it: {here[0].text!r}"
        m = None if t.quotes else _ONLY_THAT.fullmatch(t.text.strip())
        if m and len(m["who"].split()) < 4 and not _NO.search(m["who"]):
            denied = bool(held) and all(h.denied for h in held)
            bare = not any(  # "isn't it?" "no"
                _NO.search(_plain(r.text)) for r in near if r.group and r not in t.mine
            )
            if m["no"]:
                if bare and all(_STARTS_YES.search(x) for x in said) and not denied:
                    return f"the message it cites says {whole[:20]!r}, which denies nothing"
            elif (
                denied
                and (bare or not _STARTS_NO.search(whole))
                or (bare and _STARTS_NO.search(whole) and len(whole.split()) < 5)
            ):
                return f"the message it cites denies it: {whole[:40]!r}"
        return ""

    def _agreed(self, claim: str, p: Part, texts: Sequence[Any]) -> str:
        """ "confirmed that number", of a message that names another number and no assent."""
        at, end = self.check._span(claim, p)
        flat = ca._flat(claim)
        m = _AGREES.search(flat[at:end])
        if not (m and texts):
            return ""
        at += m.start()
        before = figures_in(re.sub(r"\b(?:one|a|an)\b", " ", flat[:at])) | set().union(
            *(figures_in(q) for q in ca._QUOTED.findall(claim[:at])), set())  # fmt: skip
        mine = [r for t in self.reports(claim, p, texts) for r in t.mine] or list(texts)
        held = set().union(*(figures_in(ca._CLOCK.sub(" ", r.text)) for r in mine))
        if before and held and not held & before:
            whole = " ".join(_plain(r.text) for r in mine)
            if not _YES.search(whole):
                return (
                    f"the message it cites names another number and agrees to none: {whole[:40]!r}"
                )
        return ""

    def _others_words(self, t: _Report, texts: Sequence[Any]) -> str:
        """A word of the report that only a later message of the other side holds."""
        others = [r for r in texts if r not in t.mine]
        if not others or not all(
            r.ts and all(m.ts and m.ts < r.ts for m in t.mine) for r in others
        ):
            return ""
        mine = set().union(*(_content(r.text) for r in t.mine))
        for w in _content(t.text) - mine:
            if len(w) > 3 and (r := next((r for r in others if w in _content(r.text)), None)):
                return f"{w!r} stands only in {r.id}, which the other side sent later"
        return ""
