"""The words that touch a date or a call length in a claim, and which of them code reads.

A date or a length read without the words around it can be another one: "every day but March
21" is not March 21, "the week of March 21" is seven days, "a maximum of two minutes" is not
two minutes. A list of such words always misses some, so this module turns it round: a date or
a length is read only when the words touching it are on a short list of words that leave it as
it is. Anything else is refused: no check tests that part, and the claim stays Unproven.

The functions return the words that stop the reading, or None. They read the claim with quoted
words blanked, so a message's own words never count.
"""

from __future__ import annotations

import re
from collections.abc import Collection, Sequence
from dataclasses import dataclass

from core.audit.document_zone import CITY_TIME

WEEKDAY = r"(?:mon|tues|wednes|thurs|fri|satur|sun)day"
_ZONE = (
    r"(?:UTC|GMT|AK[SD]T|[ECMP][SD]?T|HST|"
    r"(?:eastern|central|mountain|pacific)(?:\s+(?:standard|daylight))?\s+time|"
    rf"{CITY_TIME}|(?:local|phone(?:'s)?|device(?:'s)?)\s+time)"
)
# The parts of a stated time that may stand between its date and the words that lead it: "at
# about 9 p.m. on Friday, March 6". None of them joins two times or two days.
WHEN = (
    rf"(?:\b(?:at|on|of|the|about|approximately|around|between|from|noon|midnight|hours|hrs|"
    rf"o'clock|early|late|{WEEKDAY}|{_ZONE})\b|\b[ap]\.?m\b\.?|\b\d{{1,2}}(?::\d\d){{0,2}}(?!\d)|[,()])"
)
WHEN_TAIL_RE = re.compile(rf"(?:(?:{WHEN}|\band\b|\bto\b|[-\u2013\u2014])\s*)+$", re.IGNORECASE)


@dataclass(frozen=True)
class Day:
    """One day a text writes with its month: where, and which."""

    start: int
    end: int
    month: int
    day: int
    year: int | None


_RANGE_WORD = (
    r"(?:to|through|thru|until|till|up\s+to|[-\u2013\u2014]|"
    r"(?:and\s+)?(?:ending|concluding|continuing)(?:\s+(?:to|through|until))?)"
)
_RANGE_GAP_RE = re.compile(
    rf"\s*(?:{WHEN}\s*)*(?:and\s+)?{_RANGE_WORD}\s*(?:{WHEN}\s*)*", re.IGNORECASE
)
_AND_GAP_RE = re.compile(rf"\s*(?:{WHEN}\s*)*and\s*(?:{WHEN}\s*)*", re.IGNORECASE)
_BETWEEN_LEAD_RE = re.compile(rf"\b(?:between|from)\s+(?:{WHEN}\s*)*$", re.IGNORECASE)
# "March 18, 19 and 20", "March 18 and on March 19"
_LIST_GAP_RE = re.compile(
    rf"\s*(?:,|&|,?\s*and)\s*(?:on\s+)?(?:the\s+)?(?:{WEEKDAY},?\s*)?", re.IGNORECASE
)
# A day joined to the one before it, so that a range on one of them leaves the other out.
_JOINED_GAP_RE = re.compile(
    r"\s*,?\s*(?P<join>and|or|nor|&|/|,|plus|then|as\s+well\s+as|along\s+with|together\s+with)"
    rf"\s*(?:(?:and|then|again|also|later|once|twice|more|either|maybe|possibly)\s*,?\s*)*"
    rf"(?:{WHEN}\s*)*",
    re.IGNORECASE,
)


def one_range(text: str, first: Day, last: Day) -> bool:
    """Whether the text writes the two days as the ends of one range: "from March 17 to March
    24", "between 9 p.m. on March 3 and 2 a.m. on March 4", "March 10-14". Never "on March 17
    and March 24", which is two days."""
    gap = text[first.end : last.start]
    if _RANGE_GAP_RE.fullmatch(gap):
        return True
    return bool(_AND_GAP_RE.fullmatch(gap) and _BETWEEN_LEAD_RE.search(text[: first.start]))


def day_list(text: str, days: Sequence[Day]) -> bool:
    """Whether the text writes the days as one plain list: "March 18, 19 and 20"."""
    return all(
        _LIST_GAP_RE.fullmatch(text[a.end : b.start]) for a, b in zip(days, days[1:], strict=False)
    )


def joined_day(text: str, day: Day, other: Day) -> str | None:
    """The word that joins `other` to `day` as another day of the same act ("March 18 or
    March 22", "on March 18 and again on March 22"), or None."""
    a, b = (day, other) if day.start < other.start else (other, day)
    m = _JOINED_GAP_RE.fullmatch(text[a.end : b.start])
    return " ".join(m.group("join").lower().split()) if m else None


# The words that may touch a date from the left and leave it the day it is.
_BEFORE_A_DATE_RE = re.compile(
    rf"(?:^|(?<!\bc)(?<!\bca)(?<!approx)[.]|[;:,(\n]|\b(?:on|between|from|dated|during|throughout|and|"
    rf"the|a|that|this|his|her|their|its|noon|midnight|"
    rf"(?:records?|logs?|phones?|reports?|data)\s+show(?:s|ed)?|{_ZONE})|'s|\b[ap]\.?m\.?|[-\u2013\u2014&])\s*$",
    re.IGNORECASE,
)
# "the evening of March 6", "the call of March 6": the noun an "of" ties to a date. Never "the
# week of", "the wake of", "the vicinity of".
_OF_A_DATE_RE = re.compile(
    r"(?:\b(?:the|that|same|on)\s+(?:day|date)|\b(?:night|evening|morning|afternoon|hours?|mornings?|start|end|beginning|close|"
    r"middle|calls?|i?messages?|sms|mms|texts?|e-?mails?|chats?|conversations?|contacts?|events?|"
    r"exchanges?|notes?|posts?|photos?|images?|videos?|interviews?|reports?))"
    r"\s+of\s+(?:the\s+)?$",
    re.IGNORECASE,
)
_OPEN_BEFORE_RE = re.compile(
    r"\b(?:before|prior\s+to|up\s+to|until|till|to|through|thru|after|since|by|starting|beginning|"
    r"commencing|as\s+of)\s*$",
    re.IGNORECASE,
)
# Words that turn the date round or make it one of several, before the words that lead it:
# "except on", "any day other than", "every Friday between", "the weekend of".
_TURNED_RE = re.compile(
    r"(?:\b(?:except(?:ing|ed)?(?:\s+for)?|exclu(?:ding|sive)|save(?:\s+for)?|saving|besides|"
    r"barring|bar|than|apart|aside|not|n't|never|only|outside(?:\s+of)?|unlike|without|minus|"
    r"neither|nor|both|either|every|each|any|(?<!\bat\s)all|most|some|as|within|or|circa|near|nearly|almost|"
    r"roughly|(?<!,\s)but(?:\s+for)?)"
    r"|\b(?:every|each|any|all|most|some|other|certain|several|alternate|\d+|two|three|four|five|"
    r"six|seven)\s+(?:\w+\s+)?(?:days?|dates?|nights?|evenings?|mornings?|afternoons?|weeks?|"
    rf"weekends?|weekdays?|hours?|{WEEKDAY}s?|times?)"
    rf"|\b(?:days|dates|nights|evenings|mornings|afternoons|weeks?|weekends?|weekdays?|months?|"
    rf"years?|{WEEKDAY}s|anniversary|wake|run-?up|aftermath|vicinity|neighbou?rhood|eve))\s*,?\s*$",
    re.IGNORECASE,
)


# "within a day of March 21", "within an hour of 9 p.m. on March 21"
_WITHIN_RE = re.compile(rf"\bwithin\s+(?:[\w-]+\s+){{0,3}}of\s+(?:{WHEN}\s*)*$", re.IGNORECASE)


def before_a_date(
    text: str, at: int, *, open_end: bool = False, spoken_of: bool = False
) -> str | None:
    """The words before the date at `at` that stop code from reading it, or None. `at` is where
    the date starts, a weekday before it left out. `spoken_of` is for the date a message speaks
    of ('"sunday 9pm", for Sunday, March 22'), which an act's own date never is."""
    head = re.sub(rf"\b{WEEKDAY},?\s*(?:the\s+)?$", "", text[:at], flags=re.IGNORECASE)
    if re.search(r"\bof\s+(?:the\s+)?$", head, re.IGNORECASE):
        reads = _OF_A_DATE_RE.search(head)
    else:
        reads = (
            _BEFORE_A_DATE_RE.search(head)
            or (open_end and _OPEN_BEFORE_RE.search(head))
            or (spoken_of and re.search(r"\bfor\s*$", head, re.IGNORECASE))
        )
    if not reads:
        return _last_words(head)
    if turned_round(text, at):
        return _last_words(head)
    return None


_BEFORE_A_MONTH_RE = re.compile(
    r"(?:^|[.;:,(]|\b(?:in|during|throughout|between|from|for|over|and|the|"
    r"(?:in|during|throughout|for)\s+(?:all\s+of|the\s+months?\s+of))|'s)\s*$",
    re.IGNORECASE,
)


def before_a_month(text: str, at: int) -> str | None:
    """The words before the whole month (or run of months) at `at` that stop code from reading
    it, or None: "every month but April 2026", "around April 2026", "the start of April 2026"."""
    head = text[:at]
    lead = _BEFORE_A_MONTH_RE.search(head)
    if lead and not _TURNED_RE.search(head[: lead.start()]) and not _TURNED_RE.search(head):
        return None
    return _last_words(head)


def turned_round(text: str, at: int) -> bool:
    """Whether the words before the date at `at`, past the words of its own time, take the date
    out ("every day but March 21") or make it one of several."""
    tail = WHEN_TAIL_RE.search(text[:at])
    head = text[: tail.start()] if tail else text[:at]
    return bool(
        _TURNED_RE.search(head) or _TURNED_RE.search(text[:at]) or _WITHIN_RE.search(text[:at])
    )


# The words that may follow a date: the claim going on. Never "or so", "onward", "week", "give or
# take", nor any word not listed.
_AFTER_A_DATE_RE = re.compile(
    rf"\s*(?:$|[.;:!?)\]\"\u201d'\u2019]|\({_ZONE}\)|,?\s*{_ZONE}\b|"
    # how long after another act this one came: "On June 1, 2026, moments later, at 9 p.m."
    r",\s*(?:(?:just|less\s+than|only)\s+)?(?:(?:[\w-]+\s+){1,3}(?:seconds?|minutes?|hours?)\s+"
    r"later|moments\s+later|shortly\s+(?:after|thereafter|afterwards?)|later\s+(?:the\s+same|that)\s+"
    r"(?:day|night|evening|morning|afternoon))\b|"
    # what a quote is called, and a party by its id
    r",\s*(?:reading|display(?:ed\s+as|\s+name)|(?:dev|acct|person):\w)|"
    # a quote, read as blanks: 'on May 9, 2023, "Yay!", shows that'
    r",?\s{3,}|"
    # a new clause or a party: a capital, a quote, a number, an opening bracket
    r",?\s*(?-i:[A-Z@#+\"\u201c\u2018(]|\d)|"
    r",?\s*(?:(?:the|a|an|this|that|these|those|his|her|their|its|both|neither|no|one|two|three|"
    r"four|five|six|seven|eight|nine|ten|several|there|he|she|they|it|who|which|when|while|where|"
    r"after|before|on|in|with|via|by|using|from|between|for|as|according|inclusive|did|does|was|"
    r"were|is|are|had|has|have|began|begins|gave|left|sent|wrote|told|said|made|took|met|went|"
    r"came|got|held|read|reads|spoke|rang|saw|shows?|says|states|stating|saying|asking|asked|"
    r"approximately|about|around|calls?|messages?|i?messages?|texts?|chats?|phone|voicemails?|"
    r"video|voice|audio|incoming|outgoing|missed|e-?mails?|photos?|posts?|conversations?|meetings?|"
    r"exchanges?|contacts?|(?:[a-z]+ly\s+)?[a-z]+ed)\b)|"
    r",?\s*(?:at|to|and)\b)",
    re.IGNORECASE,
)
_DAYISH = (
    r"(?:days?|dates?|nights?|evenings?|mornings?|afternoons?|weeks?|weekends?|weekdays?|months?|"
    rf"years?|hours?|later|since|onwards?|beyond|after(?:wards?)?|then\s+on|surrounding|{WEEKDAY}s?|present|"
    r"earliest|latest|sooner|others?|more|again|some)"
)
# "On March 14, 2026, two days after the raid": the date, and where it falls
_AFTER_ANOTHER_RE = re.compile(
    r"\s*,\s*(?:(?:just|only)\s+)?(?:the|an?|one|two|three|four|five|six|seven|eight|nine|ten|\d+)\s+"
    r"(?:days?|night|morning|evening|weeks?|months?)\s+(?:after|before)\s+(?:the|his|her|their|an?)\b",
    re.IGNORECASE,
)
_WIDENED_AFTER_RE = re.compile(
    # "and the next two days", "and every day since", "to the present", "at the latest"
    rf"\s*[,(]?\s*(?:and|to|at)\s+(?:(?!(?-i:[A-Z@+\"\u201c]))[\w'-]+\s+){{0,4}}?{_DAYISH}\b|"
    r"\s*[,(]?\s*(?:to|and)\s+(?:date|counting|so)\b|"
    # a second period or an open end: "and until his arrest", "and in the summer", "as well as
    # June 5"
    r"\s*[,(]?\s*and\s+(?:(?:again|also|then|even)\s+)?(?:until|till|through(?:out)?|into|up\s+to|in|"
    r"during|subsequently|continu\w+|thereafter|for|over|beyond|after|before|since|beginning|starting)\b|"
    r"\s*[,(]?\s*(?:as\s+well\s+as|along\s+with|together\s+with|in\s+addition\s+to)\s+(?:(?:on|in|the)\s+)*"
    r"(?:\d|(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)\w*\b|\w+\s+(?:days?|weeks?|months?))|"
    # "to" goes on to a party or a clock time, never to another end of the time
    r"\s*[,(]?\s*to\s+(?!(?-i:[A-Z@+\"\u201c(])|\d|(?:the|a|an|his|her|their|its|both|one|another|phone|telephone|cell|"
    r"noon|midnight)\b)|"
    r"\s*[,(]?\s*(?:(?:the|a|an|this|that|these|those|his|her|their|its|both|one|two|three|four|"
    r"five|six|seven|eight|nine|ten|several|there|after|before|as|for|\d+)\s+){1,3}"
    rf"(?:\w+\s+)?(?:(?:days?|weeks?|months?|weekends?|nights?)\b)|"
    r"\s*[,(]?\s*(?:except|exclu|give\s+or|or\b|nor\b|plus\b|minus\b|more\s+or|roughly|approx\b|circa|for\s+(?:example|instance))|"
    r"\s*[,(]?\s*(?:approximately|about|around)\b(?!\s*(?:(?:between|from|at)\s+)?(?:\d|noon|midnight|one|two|three|four|five|"
    r"six|seven|eight|nine|ten|eleven|twelve))",
    re.IGNORECASE,
)


def after_a_date(text: str, at: int) -> str | None:
    """The words after the date that ends at `at` that stop code from reading it, or None."""
    rest = text[at:]
    if _AFTER_A_DATE_RE.match(rest) and (
        _AFTER_ANOTHER_RE.match(rest) or not _WIDENED_AFTER_RE.match(rest)
    ):
        return None
    return " ".join(rest.split()[:4])


def _last_words(head: str, n: int = 3) -> str:
    return " ".join(head.split()[-n:])


# The words that may touch a call length from the left (after its own "about", "more than"):
# "lasted two minutes", "a call of two minutes", "with a duration of", "a two minute call".
_LENGTH_NOUN = r"(?:call|conversation|duration|length|talk|chat|voicemail|recording|session)"
_BEFORE_A_LENGTH_RE = re.compile(
    r"(?:^|[;:(]|"
    r"\b(?:last(?:ed|ing|s)|(?:to|did|does|would|may|might|could|must)\s+last|ran|runs|running|was|is|being|had\s+lasted|for|a|an|the|this|that|"
    r"his|her|their|one|another|and|each)"
    rf"|\b(?:{_LENGTH_NOUN}|time)(?:\s+(?:of|was|is|,|:))?\s*,?"
    r"|\b(?:ended|hung\s+up|disconnected|dropped|cut\s+off)\s+after)\s*$",
    re.IGNORECASE,
)
# "together lasting", "the calls lasted", "each lasting", "three calls of"
_SHARED_LENGTH_RE = re.compile(
    r"\b(?:together|combined|collectively|jointly|altogether|total(?:ing|ling|ed)?|average[ds]?|"
    r"averaging|cumulatively|each\s+of|both|all|only|calls|conversations|talks|chats|sessions|"
    r"voicemails|recordings)\s*,?\s*(?:(?:that|which|had|have|having)\s+)*"
    r"(?:last(?:ed|ing|s)?|ran|running|were|was|for|of|a|an|the)?\s*$"
    r"|\b(?:total|combined|average|maximum|minimum|max|min|mean|median|typical|estimated|"
    rf"cumulative|aggregate|overall|longest|shortest)\s+(?:\w+\s+){{0,2}}?(?:{_LENGTH_NOUN}|time)"
    r"\s+(?:of|was|is)\s*$",
    re.IGNORECASE,
)
_ARTICLE_RE = re.compile(r"\b(?:a|an|the|this|that|his|her|their|one|another)\s*$", re.IGNORECASE)
# What may stand before the article of "a two minute call": a verb or a preposition that says
# nothing of the length. Never "under a", "half a", "as long as a".
_BEFORE_AN_ARTICLE_RE = re.compile(
    r"(?:^|[.;:,(]|\b(?:made|make|placed|place|had|has|have|held|received|receive|took|take|"
    r"answered|joined|shared|started|began|ended|got|was|is|were|in|on|during|after|before|with|"
    r"by|and|to|then|of|completed|initiated|logged|shows?|showed|recorded|via|through))\s*$",
    re.IGNORECASE,
)


def before_a_length(head: str) -> str | None:
    """The words before a call length (`head` ends where the length and its own bound start)
    that stop code from reading it, or None."""
    head = re.sub(r"\b(?:exactly|a\s+full)\s*$", "", head, flags=re.IGNORECASE)
    if not _BEFORE_A_LENGTH_RE.search(head) or _SHARED_LENGTH_RE.search(head):
        return _last_words(head)
    article = _ARTICLE_RE.search(head)
    if article and not _BEFORE_AN_ARTICLE_RE.search(head[: article.start()]):
        return _last_words(head)
    return None


_CLOCK = r"(?:\d|noon\b|midnight\b)"
# The words that may follow a call length: the call it belongs to, its place in the sentence,
# or a new clause. Never "at most", "or three", "in total", "give or take", "each".
_AFTER_A_LENGTH_RE = re.compile(
    r"\s*(?:$|[.;:)]\s*(?:$|(?=(?-i:[A-Z])|[\"\u201c'(]))|[\"\u201d]|"
    r"(?:long|in\s+(?:length|duration))\b\s*(?:$|[.;:,)]|(?=\w))|"
    r"(?:(?:(?-i:[A-Z][\w-]+)|phone|telephone|video|voice|audio|cellular|incoming|outgoing|"
    r"inbound|outbound|answered|long)\s+){0,3}(?:call|conversation|voicemail|talk|chat|session|"
    r"recording)\b|"
    r",?\s*(?:on|between|from|with|when|while|which|that|who|as|according|beginning|starting|"
    r"via|over\s+(?:whatsapp|signal|telegram|facetime|skype|viber|wickr|snapchat|instagram)|"
    r"during|because|until|through)\b|"
    rf",?\s*at\s+(?:(?:about|approximately|around|roughly)\s+)?{_CLOCK}|"
    rf",?\s*to\s+(?!{_CLOCK}|an?\b|(?:one|two|three|four|five|six|seven|eight|nine|ten)\b)|"
    r",?\s*(?:and|but|then)\s+(?:then\s+)?(?!some\b)(?:(?:one|the|another)\b|a\s+(?:\w+\s+)?(?:call|text|message)|"
    r"was|were|is|did|ended|began|occurred|took|came|went|connected|hung|that|which|"
    r"(?-i:[A-Z])|[\"\u201c(]|(?:he|she|they|his|her|their|on)\b|at\s+\d)|"
    # a second call by ellipsis, and the sentence going on: the length itself ends here
    r",?\s*and\s+a\s+second\b(?!\s+(?:or|and|at|more|longer)\b)|\s*[;\u2014\u2013]\s*(?:on|from|to|between)\b|"
    r"in\s+the\s+(?:morning|afternoon|evening|night)\b|"
    r",\s*(?:(?-i:[A-Z])|(?:the|a|an|he|she|they|his|her|their|one|another)\b|"
    r"(?:incoming|outgoing|made|placed|received)\b)"
    r")",
    re.IGNORECASE,
)
_NOT_AFTER_A_LENGTH_RE = re.compile(
    r"\s*[,(]?\s*(?:from\s+(?:the\s+)?(?:start|beginning|end)|"
    r"(?:before|after|when|on\s+average|with\s+(?:a\s+)?(?:margin|error)|"
    r"(?:over|on|at|in)\s+(?:the\s+)?(?:most|least|total|all|average|aggregate|outside))\b"
    r"|(?:[\w'-]+\s+){0,2}(?:maximum|minimum|max|min|total|tops|combined|average|apiece|each)\b)",
    re.IGNORECASE,
)


def after_a_length(rest: str) -> str | None:
    """The words after a call length (`rest` starts where it ends) that stop code from reading
    it, or None."""
    rest = re.sub(r"^\s*\)", "", rest)  # "a call (two minutes) to REYES"
    if _AFTER_A_LENGTH_RE.match(rest) and not _NOT_AFTER_A_LENGTH_RE.match(rest):
        return None
    return " ".join(rest.split()[:3])


__all__: Collection[str] = (
    "Day",
    "after_a_date",
    "after_a_length",
    "before_a_date",
    "before_a_length",
    "before_a_month",
    "day_list",
    "joined_day",
    "one_range",
    "turned_round",
)
