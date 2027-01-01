"""The answer the claim search gives for one claim, and the checks code runs on it.

The model copies the claim into parts and says what the records it found show about each part
(core/audit/record_search.py runs its searches). Nothing it says is taken on trust: every word of
the claim must stand in a part, every quote in its record, every search is run again, and every
clock time, day, number, length and quoted word of a part called "shown" is compared with the
records it rests on. A check only refuses. It never repairs an answer, and an answer is never a
verdict: the examiner reads the records and decides.
"""

from __future__ import annotations

import itertools
import re
import sqlite3
import unicodedata
from collections.abc import Callable, Collection, Iterable, Sequence
from contextlib import suppress
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta, timezone, tzinfo
from typing import Any, Literal
from zoneinfo import ZoneInfo, available_timezones

from pydantic import BaseModel, ConfigDict, Field

from core.audit import (
    claim_against,
    claim_agrees,
    claim_confirm,
    claim_counts,
    claim_days,
    claim_denials,
    claim_events,
    claim_figures,
    claim_marks,
    claim_named,
    claim_one,
    claim_ordinary,
    claim_other,
    claim_party,
    claim_periods,
    claim_quotes,
    claim_reach,
    claim_roles,
    claim_said,
    claim_saved,
    claim_sentences,
    claim_terms,
    claim_times,
    claim_together,
    claim_told,
    claim_who,
    claim_whose,
    claim_words,
)
from core.audit.claim_calls import CallWords, of_calls_alone, of_each
from core.audit.claim_content import Changed, Content, code_held, code_not_held, figure_not_held
from core.audit.claim_counts import NUMBER as _NUMBER
from core.audit.claim_counts import number as _number
from core.audit.claim_phones import other_phone
from core.audit.claim_who import CAME_BACK, WhoCheck
from core.audit.invariants import FORBIDDEN_WORDS
from core.audit.record_search import Found, RecordSearch, SearchError
from core.enrich.records import get_record

VERSION = "0.15.0"


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class CitedRecord(_Strict):
    id: str
    quote: str = ""  # copied from a message's text; empty for a call, a contact or a blank message


class SearchUsed(_Strict):
    search: str
    filters: dict[str, str] = Field(default_factory=dict)
    found: int  # how many it said it found


class ToConfirm(_Strict):
    """The one thing outside the records an examiner would have to confirm."""

    account: str | None = None
    person: str | None = None
    phone: str | None = None
    zone: str | None = None
    because: str


class Part(_Strict):
    words: str
    finding: Literal["shown", "differs", "confirm", "open"]
    records: list[CitedRecord] = Field(default_factory=list)
    searches: list[SearchUsed] = Field(default_factory=list)
    confirm: ToConfirm | None = None
    why: str


class ClaimAnswer(_Strict):
    parts: list[Part] = Field(min_length=1)


_MONTHS = "january february march april may june july august september october november december"
_MONTH = {m[:3]: n for n, m in enumerate(_MONTHS.split(), 1)}
# whole names, so that "texted Marcus 3 times" names no day in March
_MON = (
    r"(jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?"
    r"|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)"
)
_DAY = re.compile(
    rf"\b{_MON}\.? (\d{{1,2}})(?:st|nd|rd|th)?\b(?:,? (\d{{4}})\b)?"
    r"|\b(\d{1,2})([/-])(\d{1,2})\5(\d{4}|\d\d)\b(?![/-])|\b(\d{4})-(\d\d)-(\d\d)\b"
    # "4 March 2026", "the 4th of March", "18 March", but not "3 may"
    r"|\b(\d{1,2})(?:st|nd|rd|th)?(?:(?: day)? of|(?= [a-z]+\.?,? \d{4}\b)|(?= (?-i:[A-Z])))"
    rf" {_MON}\b\.?"
    r"(?:,? (\d{4})\b)?"
    # "11/02", as a report that gives the year once goes on; never "1/2" or "24/7"
    r"|(?<![\w/.$#-])(0\d|1[0-2])/([0-2]\d|3[01])\b(?![/-])",
    re.I,
)
_DAY_LIST = re.compile(
    rf"\b{_MON}\.? \d{{1,2}}(?:st|nd|rd|th)?(?:(?:,? (?:and|or|to|through|&)|,|-|–) ?"
    r"\d{1,2}(?:st|nd|rd|th)?(?![\d:/]| ?[ap]\.?m))+"
    # "13 to 19 October"
    rf"|\b\d{{1,2}}(?:st|nd|rd|th)?(?: (?:and|or|to|through|&) |-|–)"
    rf"(?=\d{{1,2}}(?:st|nd|rd|th)? {_MON}\b)",
    re.I,
)
_DAY_AHEAD = re.compile(r"(?<![\w:/.-])(\d{1,2})(?:st|nd|rd|th)?(?: (?:to|through) |-|–)$")
_CLOCK = re.compile(
    r"\b(\d{1,2})(?::(\d\d))?(?::\d\d)? ?([ap])\.? ?m\b\.?"
    r"|(?<!UTC[+-])(?<!GMT[+-])\b(\d{1,2}):(\d\d)(?::\d\d)?\b"
    # "2204 hours", "0258 UTC", and the first of "between 2200 and 2330 hours"
    r"|\b(\d\d)([0-5]\d)(?=(?: ?(?:and|to|or|-|–|/|&|,)(?: (?:again|then))?(?: at)? ?\d{4})*"
    r" ?(?:h(?:ou)?rs?|UTC|GMT|[ECMP][SD]T)\b)",
    re.I,
)
_PHONE = re.compile(
    r"(?<![\d:.])(?:(?:\+?1[ .-]?)?\(?\d{3}\)?[ .-]{0,2}\d{3}[ .-]?\d{4}|\+?\(?\d[\d() .-]{5,}\d)"
    r"(?!\d|:\d)"
)
_QUOTED = re.compile(r"[\"“]([^\"“”]+)[\"”]")
_LENGTH = re.compile(
    # a time that several calls fall in is no call's length
    r"(?<!\bspan of )(?<!\bperiod of )(?<!\bwindow of )(?<!\bspace of )"
    rf"(?<!\bwithin )(?<!\d[.:])\b(?:(?:({_NUMBER}|an?)[ -]hours?,? (?:and )?)?"
    rf"(\d+\.\d+|{_NUMBER}|an?)[ -]minutes?(?:(?:,? (?:and )?|-)({_NUMBER})[ -]seconds?)?"
    rf"|({_NUMBER})[ -]seconds?)\b"
    r"(?! (?:later|after|before|earlier|apart|of|past|to|from|spans?|periods?|windows?))",
    re.I,
)
_HANDLE = re.compile(r"\blive:[\w.]*\w|\b[\w.+-]+@[\w.-]*\w")  # an account as a file writes it
_LONG_FIGURE = re.compile(r"\d{1,3}(?:,\d{3})+")
_LASTED = re.compile(
    r"\b(?:last(?:ed|ing|s)|duration|length)(?: (?:of|for|was|exactly))*\W*$", re.I
)
_CALL_RAN = re.compile(
    r"\bcall (?:\w+ )?(?:lasted|ran)(?: \w+){0,2} $", re.I
)  # no message tells it
_RAN = re.compile(r"(?<![\d:])(\d+):(\d\d)(?::(\d\d))?(?![\d:])")  # "2:03", "00:02:03"
_RAN_APART = re.compile(r"(?<![\d:])(\d+):(\d\d) (?:later|earlier|apart|afterwards?)\b")
_LENGTH_NOTED = re.compile(r"\b(?:(\d+)h )?(\d+)m (\d+)s\b")  # "Call 00h 01m 06s"
_COUNTED = re.compile(
    # not the number in "Item 3", and no second number between a count and what it counts
    # nor a number of minutes or days: "a two minute call"
    r"(?<!\bitem )(?<!\bexhibit )(?<!\bphone )(?<!\bdevice )(?<!\breport )(?<!\bline )(?<!\bcase )"
    r"(?<!\btelephone )(?<!\bsubject )(?<!\btarget )(?<!\baccount )"
    rf"(?<![\w,-])({_NUMBER})\s+(?!(?:sec(?:ond)?|min(?:ute)?|h(?:ou)?r|day|week|month)s?\b)"
    r"(?:(?!\d)[\w-]+\s+){0,3}?"
    r"(?:messages?|communications|texts?|calls?|entries|voicemails?|pictures?"
    r"|images?|links?|attempts?|times)\b",
    re.I,
)
_LOG_SAYS = re.compile(
    r"\b(?:logs?|logged|records? (?:shows?|holds?|contains?|lists?)|recorded|holds?|contains?"
    r"|stores?|lists?|history|extraction|entries)\b",
    re.I,
)
_WHO_IS = re.compile(
    r"^\W*(?:and |who )?(?:is|was|were|are)(?: also| actually| in fact)?(?: used by| operated by"
    r"| run by| held by| the account of)? [A-Z]|^.{0,60}\b(?:operates?|operated(?! by)|controls?"
    r"|controlled(?! by)|belongs? to|belonged to|is the user of|was the user of)\b",
)
_EACH_OTHER = re.compile(r"\b(?:each other|one another|between (?:them|the two))\b", re.I)
# "none of the four longer than a minute": of the ones it cites
_OF_THOSE = re.compile(
    r"\b(?:none|not one) of (?:(?:the|these|those) )?(?:two|three|four|five|them|these|those"
    r"|which)\b|\bneither\b",
    re.I,
)
_HAPPENED = re.compile(r"\b(?:did not|didn't|never) (?:happen|occur|take place)", re.I)
# "before March 7", "after 10:00 a.m.": a bound, not the time of a record.
_BOUND = re.compile(
    r"\b(?:(?:before|after|until|till|since|by|prior to|following|through)(?: the)?"
    r"|(?:beginning|starting|commencing)(?: on)?) $",
    re.I,
)
# What only a reader can say of a message, never one record itself: what a quoted word meant, and
# that a reply agreed (ruled on the signed key of the public phones).
_MEANING = re.compile(
    r"(?<=[\"”])[,.]? (?:(?:which|by which|that|a) )?(?:[\w.'’-]+ ){0,2}?"
    r"(?P<w>mean(?:s|t|ing)|slang for|code(?:word)? for|(?:a )?refer(?:ence|ring|red|s) to"
    r"|imply(?:ing)?|implied|implies)\b"
    r"|\bby (?=[\"“\0])[^.;]*?\b(?P<x>meant|referred to)\b"
    r"|(?:^\W*(?:and |but |, )?|[\"”],? (?:and )?)(?P<y>meaning|meant|agreeing)\b"
    r"|\b(?:[A-Z][\w-]+|he|she|they|and) (?:both |had )?(?P<z>agreed)\b"
)
# whose an account is: "the account ... used by", "a number belonging to"
_OWNS = re.compile(
    r"\b(?:accounts?|numbers?|handles?|profiles?|lines?|(?:tele)?phones?|devices?|usernames?)\b"
    r"[^.;]{0,60}?\b(?P<w>used by|belong(?:s|ed|ing)? to|(?:operated|controlled) by)\b"
    r"|\b(?P<x>(?:operates?|operated|controls?|controlled) the (?:\S+ ){0,3}?"
    r"(?:account|number|phone))\b",
    re.I,
)
_IS = re.compile(r"\b(?:is|was|are|were|be|been|being)(?: \w+)? $", re.I)  # "was used by"
_TALKED = re.compile(r"\b(?:spoke|spoken|speak(?:s|ing)?|talk(?:s|ed|ing))\b", re.I)
_NONE = re.compile(r"\b(?:no|not|never|none|nothing|neither|without)\b|n['’]t\b", re.I)
# "13 texts, the last on March 7": a day that ends the count, not the day it covers.
_SPAN = re.compile(rf"\b(?:({_NUMBER}) |the )(days?|weeks?)\b", re.I)
# "on three days between March 2 and March 8": what is counted, and no other period
_ON_DAYS = re.compile(
    rf"\bon (?:\w+ )?{_NUMBER} (?:\w+ )?days\b"
    r"|\b(?:in|of|during|on) the (?:same )?day\b(?! (?:after|before|of|that)\b)",
    re.I,
)
# "and the following day": the days a claim counts over are more than those it names
_NEXT = re.compile(
    r"\b(?:next|following|previous|preceding) (?:\w+ )?(?:day|night|morning|week|month)s?\b"
    r"|\b(?:day|week|month)s? (?:later|earlier|after|before)\b|\bweek of\b",
    re.I,
)
# "the search of March 7", "an extraction made on March 7": the day of the examination
_EXAMINED = re.compile(
    r"\b(?:extract|examin|download|seiz|search|warrant|arrest|report|imaged)\w*(?: \w+){0,6} $"
    r"|(?:(?<=\d)|^) (?:\w+ )?(?:extraction|examination|download|seizure|search|report)\b",
    re.I,
)
# One event: such a claim speaks of one record, the one with its quoted words or at its time.
_EVENT = re.compile(
    r"\b(?:called|phoned|dialed|rang|texted|texting|messaged|told|telling|asked|sent|sending|wrote"
    r"|writing|placed|received|receiving|exchanged|logged"
    r"|forwarded|shared|returned|followed|before|after|then)\b",
    re.I,
)
# An app or a kind of message, as a claim writes its name, and other things a record says of itself.
_APP_NAMED = re.compile(
    r"\b(WhatsApp|Telegram|Signal|Instagram|Skype|Viber|(?<![A-Z] )LINE|Kik|Threema|GroupMe"
    r"|Discord|Snapchat|FaceTime|Wickr|Twitter|TikTok|Messenger|iMessage|SMS|MMS|RCS)s?\b"
)
_SERVICE = re.compile(r"\b(?:SMS|MMS|RCS|iMessage)(?: (?:text )?messages?| texts?)?\b", re.I)
_ANSWERED = re.compile(r"\b(?:answer|repl[iy]|respon[ds]|exchang)\w*", re.I)
_TEN_DIGITS = re.compile(r"(?:\+?1[ .-]?)?\(?\b(\d{3})\)?[ .-]*(\d{3})[ .-]*(\d{4})\b")
_NOT_SAID = re.compile(r"\((?:iMessage|voice), [^()]* not said\)")
_NO_TEXT = "a text message is the phone's own, and every message it cites is an app's"
_BY_TEXT = re.compile(r"\btext messages?\b", re.I)
_FILE = re.compile(
    r"\b(?:attach\w*|photos?|photographs?|pictures?|pics?|images?|screenshots?)\b", re.I
)
_LINK_ATTACHED = re.compile(r"\blinks?(?: \w+)? attached\b|\battached links?\b", re.I)
_HOLDS = re.compile(
    r"\b(?:sent|received|got|with|attach\w*|held|holds?|contain\w*|shared|went)\b", re.I
)
# between the day of a message and one it tells of: a mark, or "was told on 3 May of Friday, 7 May"
_MESSAGE_SAYS = re.compile(r"[:;|](?= )|^ of (?:the |\w+day, )?$")
_HEDGED = re.compile(r"\b(?:about|approximately|around|roughly|near(?:ly)?|circa|or so)\b", re.I)
_LOOSELY = re.compile(
    r"\b(?:shortly|just|soon|moments?|some ?time|early|late|little"
    r"|(?:few|couple of|several|some) minutes (?:past|after|before|to|of|shy of|short of))\b",
    re.I,
)
# "the longest of them", "the first": what is said of several records, not of one
_ONE_OF = re.compile(
    r"\b(?:first|last|earliest|latest|only|longest|shortest|former|latter)\b", re.I
)
_STOPPED = re.compile(r"\b(?:stopped|ceased|only|of (?:them|these|those))\b", re.I)
_MONTH_ONLY = re.compile(rf"\b{_MON}\.?,? (\d{{4}})\b", re.I)
_TO = r"to|through|thru|until|till|into|–|-"
# What may stand between "between", a day or a time, and the word that joins it to the other end:
# "between on or about 9 p.m. (EST) on Monday, March 2 and ...".
_FILLER = re.compile(
    r"\((?:[A-Z]{2,4}|UTC[^)]*)\)|\bthe \d\d?(?:st|nd|rd|th)\b"
    r"|\b(?:mon|tues|wednes|thurs|fri|satur|sun)day\b"
    r"|\b(?:on|at|or|about|approximately|around|the|continuing|ending|h(?:ou)?rs?|time|UTC|[ECMP][SD]?T"
    r"|eastern|central|mountain|pacific)\b|[,.()]",
    re.I,
)
_OPENS = ("between", "beginning", "starting", "commencing")
_NIGHT = re.compile(r"\b(?:night|overnight)\b[^.;]{0,30}$", re.I)
_STOP = re.compile(
    r"(?<!\bMr)(?<!\bMs)(?<!\bDr)(?<!\bMrs)(?<! [ap])(?<!\bJan)(?<!\bFeb)(?<!\bMar)(?<!\bApr)"
    r"(?<!\bJun)(?<!\bJul)(?<!\bAug)(?<!\bSep)(?<!\bSept)(?<!\bOct)(?<!\bNov)(?<!\bDec)"
    r"[.!?;]\s+(?=[\"“'(]?[A-Z\d])|\n"
)
# an order of events that no check reads: "after those messages", "first"; not "after 12:28 a.m."
_IN_ORDER = re.compile(
    r"\b(?:after|before|following|followed|then|next|first|last|earlier|later|prior|again)\b"
    r"(?!  | ?(?:noon|midnight)\b)",
    re.I,
)
_NEXT_CLAUSE = re.compile(r"[,;:]\s|\b(?:and|but|then|while|when|after|before)\b", re.I)
_ONE_ON = re.compile(r"\b(?:first|second|third|last|latter|former|earliest|latest|final|longest"
                     r"|shortest|other)\b"
                     r"(?:[^,;.]|(?<=\b[ap])\.|(?<=\.m)\.)*$", re.I)  # fmt: skip
_ONE_DATED = re.compile(r"\bone (?:\w+ )?(?:on|of|from|dated|in)(?: \w+day,)? $", re.I)
_OF_ONE = re.compile(r"\bone (?:was|is|came|went|had been|of)\b[^.;]*,? on(?: \w+day,)? $", re.I)
_DAYTIME = re.compile(r"\b(morning|afternoon|evening)\b", re.I)
_HOURS = {"morning": (0, 12.25), "afternoon": (11.75, 18.5), "evening": (16, 24)}
# an hour that the words name and no clock time does: a search may keep to it
_HOUR_WORD = re.compile(
    r"\b(?:night|overnight|midnight|noon|midday|dawn|dusk|early|late|later|earlier|hours?|minutes?"
    r"|seconds?|moments?|shortly|soon|after|before|following|until|till|then|since|within|that"
    r"|same|while|during)\b",
    re.I,
)
_WEEKDAYS = "monday tuesday wednesday thursday friday saturday sunday".split()
_FILLERS = frozenset(
    "a an and approximately about around at by call in it lasted lasting of on or read reading said"
    " saying stating that the which within for was number utc est edt et eastern"
    f" {' '.join(_WEEKDAYS)}".split()
)
# what else may stand in words that say only when, or how long
_OF_TIME = frozenset(
    "after afterwards again ago and before day days during earlier exactly first following for from"
    " hour hours just later less longer minute minutes month more moments next night one over same"
    " second seconds shorter shortly some soon than that then there this through time to under"
    " until was were week weeks with within year a an call message text".split()
)
_WHEN = re.compile(
    r"\b(?:UTC|GMT|zone|midnight|noon|(?:mon|tues|wednes|thurs|fri|satur|sun)day"
    r"|morning|afternoon|evening|night|a\.?m|p\.?m)\b",
    re.I,
)
# a weekday that dates a record, not one end of a period
_WEEKDAY = re.compile(
    rf"\b(?<!before )(?<!after )(?<!until )(?<!through )(?<!to )(?<!and )({'|'.join(_WEEKDAYS)})\b"
    r"(?! (?:to|through|and|until)\b)",
    re.I,
)
# "On Tuesday, ...", "that evening, Tuesday": what stands before a weekday that dates a record
_DATES = re.compile(r"(?:^|[.;(]\s*|\b(?:on|that|same)(?: the| an?)?(?: \w+ of)? )$", re.I)
# A zone the claim itself names for its times.
_NAMED_ZONE = (
    (re.compile(r"\b(?:EST|EDT|ET|Eastern)\b"), "America/New_York"),
    (re.compile(r"\b(?:CST|CDT|CT|Central)\b(?! Park)"), "America/Chicago"),
    (re.compile(r"\b(?:MST|MDT|MT|Mountain)\b"), "America/Denver"),
    (re.compile(r"\b(?:PST|PDT|PT|Pacific)\b"), "America/Los_Angeles"),
)
_OFFSET = re.compile(r"\b(?:UTC|GMT) ?([+-]\d{1,2})(?!\d)(?::?([0-5]\d))?", re.I)
# A zone written right after a time: "10:04 PM EST", "10:04 p.m. (UTC-05:00)".
_AT_THAT_TIME = re.compile(r"\b(?:at|around|about|approximately|by|after|before) $", re.I)
_LABEL = re.compile(
    r",? ?\(?((?:UTC|GMT)(?: ?[+-]\d\d?(?!\d)(?::?[0-5]\d)?)?|[ECMP][SD]?T\b"
    r"|Eastern|Central|Mountain|Pacific)"
)
_HAD = re.compile(r"\b(?:had|has|have|was|were|did|last|since)\b[^.;]*$", re.I)
_TO_DO = re.compile(r"\bto (?!the\b)[a-z]+\b[^.;]*$")  # "to push their meeting to ..."
_TO_DO_ON = re.compile(
    r"\bto (?!the\b)[a-z]+(?: (?:him|her|them|up|it))? (?:on|for|by)(?: \w+day,)? $"
)
# "about a pickup on March 4": the day of the pickup, which the message may name another for
_A_THING_ON = re.compile(
    r"\b(?:about|regarding|concerning|(?:ask|arrang|plann?|offer|propos|discuss)(?:ing|e?d)"
    r"(?: for| about)?) (?:an?|the|his|her|their) "
    r"(?:(?!(?:on|for|by|and|with|from|to|over|via|through|in|at|sent|dated)\b)[\w'-]+ ){1,3}"
    r"(?:on|for|by)"
    r"(?: \w+day,)? $",
    re.I,
)
_HAS_A_DAY = re.compile(  # what takes place on a day, and not "the lamp"
    r"\b(?:\w+(?:ing|ment)|\w*-?(?:up|off|over)|drop|deliver(?:y|ies)|trip|visit|party|meet|game"
    r"|flight|hearing|sale|deal|ride|shift|dinner|lunch|breakfast|swap|trade|exchange|job|move"
    r"|show|concert|wedding|funeral|court|call|run|fight|event|date|return|arrival|departure)s?"
    r" (?:on|for|by)\b",
    re.I,
)
_EASTERN_TO_PACIFIC = ("America/New_York", "America/Los_Angeles")


_NUMBER_OF = r"'s? (?:(?:cell|mobile|telephone|phone) )?(?:number|phone|account|line|handset)\b"


def _plain(s: str) -> str:
    s = unicodedata.normalize("NFKC", s).replace("’", "'").replace("‘", "'")
    s = s.replace("“", '"').replace("”", '"')
    return " ".join(s.casefold().split())


def _words(s: str) -> str:
    """The words alone: marks, spaces and line breaks between them do not count."""
    s = re.sub(r"\\[nrt]", " ", _plain(s)).replace("'", "")
    return " ".join(re.findall(r"[^\W_]+", s)) or _plain(s)


def _stands_in(quote: str, text: str) -> bool:
    """Whether a message holds a quote letter for letter; a line break may be written as \\n, as a
    search prints it."""
    held = " ".join(text.split())
    return any(" ".join(q.split()) in held for q in (quote, re.sub(r"\\+[nrt]", " ", quote)))


def _unescaped(s: str) -> str:
    """The text with a link's %20 and the like read as the characters they stand for."""
    return re.sub(
        r"(?:%[0-9A-Fa-f]{2})+",
        lambda m: bytes.fromhex(m[0].replace("%", "")).decode("utf-8", "replace"),
        s,
    )


def _lower(s: str) -> str:
    """A word that a pattern matched in any case, in plain letters: "\u017f" matches as an s, and
    a capital i with a dot or a small one without it as an i."""
    return s.casefold().replace("i\u0307", "i").replace("\u0131", "i")


def _blank(s: str) -> str:
    """The text with its quotes blanked, every other character in its place."""
    return _QUOTED.sub(lambda m: " " * len(m[0]), s)


def _undated(s: str) -> str:
    """The text with its days blanked: the year in "March 7, 2026 to 1930 hours" is no time."""
    return _DAY.sub(lambda m: " " * len(m[0]), s)


def _timeless(s: str) -> str:
    """The text in small letters without its days, times of day and lengths."""
    for rx in (_DAY, _MONTH_ONLY, _CLOCK, _LENGTH, _WEEKDAY):
        s = rx.sub(" ", s)
    return s.casefold()


# a report's shorthand, read as the words it stands for; a claim that quotes one stays as it is
_SHORT_FORMS = {
    "w/in": "within", "w/out": "without", "w/o": "without", "w/": "with", "fr": "from",
    "abt": "about", "rec'd": "received", "rec’d": "received",
}  # fmt: skip
_SHORT_FORM = re.compile(rf"(?<![\w/.@-])(?i:{'|'.join(_SHORT_FORMS)})(?![\w/.@-])")


def _spelled_out(s: str) -> str:
    def whole(m: re.Match[str]) -> str:
        w = _SHORT_FORMS[m[0].casefold()]
        return w.capitalize() if m[0][0].isupper() else w

    return _SHORT_FORM.sub(whole, s)


def _countable(s: str) -> str:
    """The text without its quotes, days, times and phone numbers, whose numbers count nothing."""
    for rx in (_QUOTED, _DAY, _MONTH_ONLY, _CLOCK, _PHONE):
        s = rx.sub(" , ", s)
    return re.sub(rf"\({_NUMBER}\) ?", "", s, flags=re.I)  # "fourteen (14) calls"


def _flat(claim: str) -> str:
    """The claim with its quotes, days, times and telephone numbers blanked, and the figures that
    only repeat a number word, "fourteen (14)", every other character in its place."""
    s = claim
    for rx in (_QUOTED, _DAY, _MONTH_ONLY, _CLOCK, _PHONE):
        s = rx.sub(lambda m: " " * len(m[0]), s)
    return re.sub(rf"\({_NUMBER}\)", lambda m: " " * len(m[0]), s, flags=re.I)


_GAP = re.compile(r"\[?(?:\. ?){3,}\]?")  # "...", ". . .", "[...]"; NFKC makes … of them
_INSIDE = "\u01c2"  # a letter no message holds: it marks letters the claim put inside a word


def _marked_in(q: str, lines: Iterable[str]) -> bool:
    """Whether one record holds a quote once its editor's marks are read as such: "[sic]", an
    ellipsis for words left out, "[I]ts" and "fri[day]" for changed or added letters, and "[your]"
    for a word or two added or put in place of others."""
    plain = re.sub(r"[\[(]sic[.!]?[\])]", " ", _plain(q))
    if plain == _plain(q) and "[" not in plain and not _GAP.search(plain):
        return False
    runs = []
    for run in _GAP.split(plain):
        run = re.sub(r"\[([^\w\[\]]*)\]", r"\1", run)  # "it[']s", "friday[.]"
        pieces = re.split(r"(?<!\w)\[[^\]]*\](?![\w'])", run)
        said = [
            re.escape(_words(re.sub(r"\[(\w+)\]", rf"{_INSIDE}\1{_INSIDE}", x)) + " ")
            for x in pieces
            if re.search(r"[^\W_]", x)
        ]
        if len(said) > 7:  # that many gaps leave too little of the quote to look for
            return False
        if said:
            rx = r"(?:\S+ ){0,3}?".join(said)
            rx = re.sub(rf"{_INSIDE}\w+?{_INSIDE}(?=\\ )", r"\\w{0,3}", rx)  # "ha[d]" for "have"
            rx = re.sub(rf"{_INSIDE}(\w+?){_INSIDE}", r"(?:\1)?", rx)
            runs.append((re.compile(rf"(?<!\S){rx}"), run))
    for line in lines if runs else ():
        text, at = _words(line) + " ", 0
        for rx_, run in runs:
            m = rx_.search(text, at)
            while m and not claim_marks.whole_at(line, run, *m.span()):
                m = rx_.search(text, m.start() + 1)
            if m is None:
                break
            at = m.end()
        else:
            return True
    return False


_Date = tuple[int, int, int]  # year (0: not said), month, day
_DayRange = tuple[int, int, _Date, _Date]  # where it stands in the claim, its first and last day


def _date(m: re.Match[str], year: int | None) -> _Date | None:
    if month := m[1] or m[12]:
        y, d = (m[3], m[2]) if m[1] else (m[13], m[11])
        return int(y) if y else year or 0, _MONTH[_lower(month)[:3]], int(d)
    if m[14]:
        return year or 0, int(m[14]), int(m[15])
    if m[4]:
        n = int(m[7])
        return n + 2000 if n < 100 else n, int(m[4]), int(m[6])
    return int(m[8]), int(m[9]), int(m[10])


def _year_near(days: list[re.Match[str]], d: re.Match[str]) -> int | None:
    """The year the nearest day that names one gives: "March 1 and March 7, 2026"."""
    said = [x for x in days if x[3] or x[7] or x[8] or x[13]]
    if not said:
        return None
    near = _date(min(said, key=lambda x: abs(x.start() - d.start())), None)
    return near[0] if near else None


_TIME_NOUNS = (
    "second minute hour day date night week weekend month year decade period span stretch window"
    r" time timeframe morning afternoon evening noon midnight weekday season spring summer fall"
    " autumn winter quarter range two three four five six seven eight nine ten interval event"
    r" incident \w+day January February March April May June July August September October"
    r" November December Jan Feb Mar Apr Jun Jul Aug Sept?\.? Oct Nov Dec \d+"
).split()
_SOME_TIME = re.compile(  # "shortly after March 1", "in the days before March 30"
    r"\b(?:(?:second|minute|hour|day|night|week|month|year)s?|shortly|soon|just|right|immediately"
    r"|leading|long|well|time|not long|sometime) $",
    re.I,
)
_DAYS_BY = re.compile(  # "the days around", "a week either side of": what stands before a day
    r"\b(?:days?|nights?|weeks?|weekends?|fortnights?|months?|period|time|stretch|span|window|hours?)"
    r" (?:[\w-]+ ){1,4}$",
    re.I,
)
_ROUGHLY = re.compile(r"\b(?:about|around|approximately|roughly|circa|near) $", re.I)
_BY_DAYS = re.compile(  # "March 10, 2026 and the days around it"
    r"(?:,? \d{4})?,? (?:and|or|plus) (?:the|a|some|several|\w+ )*(?:days?|nights?|weeks?)\b", re.I
)
_NO_TIME = re.compile(  # words of time that say nothing of when: "the last of which came in at"
    r"\b(?i:that|those|these|same) (?!(?:same |very |entire |whole |early |late )?(?:"
    + "|".join(_TIME_NOUNS)
    + r")s?\b)|\b(?:SECOND|FIRST|LAST) (?=[A-Z])"
    r"|\b(?i:the) (?:first|second|last)(?: of (?:which|them))? (?=(?:arrived|came|was|of|on|at)\b)"
)


# What may stand right before the one day that something is counted on, "on", "the evening of", and
# right after it. After other words, "up to March 15", "within three days of March 15", or before
# them, "March 15 onward", it is the end of a span or its middle, and how long that is, is not read.
_ON_THE_DAY = re.compile(
    r"(?:^|[,;:(\x00-]|\b(?:on|on or (?:about|around)|dated|date|of|for|in|at|that|this|same|is"
    rf"|was|were|{_NUMBER}|calls?|texts?|messages?|entries|records?|and|or"
    r"|(?:mon|tues|wednes|thurs|fri|satur|sun)day"
    r"|(?:early|late)|morning|afternoon|evening|night|\w+['’]s|\w+s['’])[,.]?) ?(?:the )?$",
    re.I,
)
_OF_A_SPAN = re.compile(  # "the weekend of", "a week of", "as of", "the 15th and 29th of"
    r"\bas of (?:the )?$|\b\d{1,2}(?:st|nd|rd|th)(?:,? (?:and|or|to|through|&)|,) (?:the )?$"
    r"|\b(?:between|start|beginning|end)\b[^.;]{0,40}\b(?:and|to|through|until|till) (?:the )?$"
    r"|(?<!early )(?<!late )(?<!morning )(?<!evening )(?<!night )(?<!small )\bhours of (?:the )?$"
    r"|\b(?:weekends?|days?|weeks?|fortnight|months?|minutes|nights|run-?up|start|end|side"
    r"|ahead|short|vicinity|time|or|between|to|because|out)(?: either side)? of (?:the )?$"
    r"|\b(?:from|between|through|until|till|to|up to|as of|since|by|after|before)"
    r" (?:the )?\d{1,2}(?:st|nd|rd|th)? (?:and|or|to|through) (?:the )?$",
    re.I,
)
_SOME_OF_IT = re.compile(  # hours that no clock time bounds: "late on March 15"
    r"\b(early|late|overnight|night)(?: hours| evening| morning)?(?: on| of)?,? (?:the )?$",
    re.I,
)
_AND_ON = re.compile(
    r"^,? (?:(?:and |or )?(?:on(?!ly)\b(?! \w)|onwards?|forward"
    r"|(?:to|through|until|till) (?!\w+ (?:to|the phone)\b)"
    r"|(?:and|or) (?:after|before|later|earlier|thereafter|beyond|since|until|onwards?)"
    r"|(?:after|before) (?:noon|midnight|dark|dawn|lunch|work|hours)))\b",
    re.I,
)
# "on March 15, March 22 and March 29"; the days after a colon are those of the records found
_ONE_BY_ONE = re.compile(r"(?:\bon|\bboth|\bdated|\bof|\bfor)(?: the)? $", re.I)
_NEXT_ONE = re.compile(r"(?:,? (?:and|&)(?: on)?|,) (?:on )?", re.I)
_BY_NOON = re.compile(r"\b(?:before|after|until|till|by|since) (?:noon|midnight|midday)\b", re.I)
# days taken out of those that are counted over: "in March 2026, excluding weekends"
_BUT_FOR = re.compile(
    r"\b(?:excluding|except(?:ing)?(?: for| on)?|apart from|aside from|other than|not counting|not"
    r" including|leaving out|but not|save for|minus|barring|outside(?: of)?|besides)\b[^.;]*?"
    r"(?:\b(?:weekends?|weekdays?|days?|nights?|holidays?|week|month|mornings?|evenings?"
    r"|(?:mon|tues|wednes|thurs|fri|satur|sun)days?)\b|\d)"
    r"|\b(?:weekends?|weekdays?) only\b|\bonly (?:on|counting) (?:weekends?|weekdays?)\b",
    re.I,
)


def _some_of_it(word: str, sent: Sequence[datetime]) -> bool:
    """Whether every fair local time of a record is well within "early", "late" or "the night of" a
    day. Elsewhere its words decide nothing: 2 p.m. may be late for somebody."""
    hours = {t.hour for t in sent}
    return hours <= {*(range(9) if word == "early" else [*range(17, 24), *range(7)])}


def _day_ranges(text: str) -> list[_DayRange]:
    """The periods a text names by their first and last day: "between March 1 and March 7, 2026",
    "from March 10 through 14, 2025"."""
    out: list[_DayRange] = []
    days = list(_DAY.finditer(text))
    for n, d in enumerate(days):
        first = _date(d, _year_near(days, d))
        if first is None:
            continue
        opens = _tidy(text[max(0, d.start() - 60) : d.start()]).endswith(_OPENS)
        after = re.compile(
            rf"(?:,? (and|{_TO}) |-|–)(?:the )?(\d{{1,2}})(?:st|nd|rd|th)?(?:,? (\d{{4}}))?\b"
            r"(?![:\d/-]| ?[ap]\.?m)",
            re.I,
        ).match(text, d.end())
        if after and d[1] and (opens or (after[1] or "").lower() != "and"):
            year = int(after[3]) if after[3] else first[0]
            last = (year, first[1], int(after[2]))
            if first[2] <= last[2]:
                out.append((d.start(), after.end(), (year, *first[1:]), last))
                continue
        ahead = None if d[1] else _DAY_AHEAD.search(text[: d.start()])  # "22 to 24 March 2026"
        if ahead and int(ahead[1]) <= first[2]:
            out.append((ahead.start(), d.end(), (*first[:2], int(ahead[1])), first))
            continue
        if n + 1 == len(days):
            continue
        e = days[n + 1]
        last_ = _date(e, _year_near(days, e))
        # the second end is not before the first one; days with no year may pass the new year
        ordered = last_ and (first <= last_ or not first[0] and first[1] != last_[1])
        if last_ and ordered and _joined(text[d.end() : e.start()], opens):
            out.append((d.start(), e.end(), first, last_))
    return out


def _times_in(text: str) -> list[tuple[int, int]]:
    """Where a text names a day, a weekday or a time of day."""
    clocks = _CLOCK.finditer(_undated(text))
    return [m.span() for x in (_DAY.finditer(text), _WEEKDAY.finditer(text), clocks) for m in x]


def _named_zones(text: str) -> list[tzinfo]:
    """The zones a claim names for its times."""
    out: list[tzinfo] = [ZoneInfo(z) for rx, z in _NAMED_ZONE if rx.search(text)]
    if re.search(r"\b(UTC|GMT)\b(?! ?(?:[+-]\d|minus\b|plus\b))", text):
        out.append(UTC)
    for m in _OFFSET.finditer(text):
        if abs(h := int(m[1])) < 24:
            out.append(timezone(timedelta(hours=h, minutes=int(f"{m[1][0]}{m[2] or 0}"))))
    return out


def _tidy(text: str) -> str:
    """The words before or between the two ends of a period, without what only dresses them."""
    s = _FILLER.sub(" ", _CLOCK.sub(" ", _DAY.sub(" ", text)))
    return " ".join(s.split()).casefold()


def _joined(joint: str, opens: bool) -> bool:
    """Whether the words between two days or two times make them the ends of one period."""
    return bool(re.fullmatch(rf"(?:and )?(?:{_TO})" + ("|and" if opens else ""), _tidy(joint)))


_BY_NIGHT = re.compile(r" (?:in the morning|at night|after midnight)\b", re.I)  # "12:55 at night"


def _minutes(m: re.Match[str]) -> set[int]:
    """The minutes of the day a clock time may be; a bare 7:05 may be either half of the day."""
    hour, minute = int(m[1] or m[4] or m[6]), int(m[2] or m[5] or m[7] or 0)
    if m[6]:
        return {hour % 24 * 60 + minute} if hour < 24 or (hour, minute) == (24, 0) else set()
    if m[3]:
        hour = hour % 12 + (12 if m[3].lower() == "p" else 0)
    elif hour == 12 and _BY_NIGHT.match(m.string, m.end()):
        hour = 0
    if (hour, minute) == (24, 0):
        return {0}
    if hour > 23 or minute > 59:
        return set()
    both = not m[3] and hour < 12 and not (m[4] or "").startswith("0")  # "09:49" is a.m.
    return {hour * 60 + minute} | ({(hour + 12) * 60 + minute} if both else set())


def _clock_ranges(text: str) -> list[tuple[int, int, int, int]]:
    """The periods of the day a text names: where each of its two times stands, and its first and
    last minute."""
    out = []
    # each word as long as the time that stands in for it, so every other character keeps its place
    text = re.sub(r"\bnoon\b", "12pm", re.sub(r"\bmidnight\b", "12:00 am", text, flags=re.I),
                  flags=re.I)  # fmt: skip
    times = list(_CLOCK.finditer(_undated(text)))
    pairs = [*zip(times, times[1:], strict=False)]
    # "2:35 p.m. Central (3:35 p.m. Eastern) to 5:20 p.m. Central (6:20 p.m. Eastern)"
    pairs += [
        p for p in zip(times, times[2:], strict=False) if "(" in text[p[0].end() : p[1].start()]
    ]
    for a, b in pairs:
        opens = _tidy(text[max(0, a.start() - 60) : a.start()]).endswith((*_OPENS, "from"))
        if _joined(text[a.end() : b.start()], opens) and _minutes(a) and _minutes(b):
            out += [(x.start(), x.end(), min(_minutes(a)), min(_minutes(b))) for x in (a, b)]
    return out


def _inside(x: Any, lo: Any, hi: Any) -> bool:
    """Whether x lies from lo to hi, on a round that may pass midnight or the new year."""
    return bool(lo <= x <= hi if lo <= hi else x >= lo or x <= hi)


def _minute_of(t: datetime) -> float:
    return t.hour * 60 + t.minute + t.second / 60


def _real_day(y: int, m: int, d: int) -> date | None:
    try:
        return date(y, m, d)
    except ValueError:
        return None


def _placed(claim: str, parts: Iterable[str]) -> tuple[dict[str, int], str, list[str]]:
    """Where each part stands, each taking its own place once, what is left of the claim, and the
    parts that found their place taken."""
    left, taken = claim, []
    places: dict[str, int] = {}
    for words in sorted(parts, key=len, reverse=True):
        at = left.find(words)
        if at >= 0:
            places.setdefault(words, at)
            left = left[:at] + "\n" * len(words) + left[at + len(words) :]
        elif words in claim:
            taken.append(words)
    return places, left, taken


def uncovered(claim: str, parts: Iterable[str]) -> tuple[list[str], list[str]]:
    """The words of the claim that stand in no part, and the parts that found their place taken."""
    _, left, taken = _placed(claim, parts)
    return re.findall(r"[\w$€£%@#+]+(?:[.'’:-]\w+)*", left), taken


def _as_written(claim: str, words: str) -> str:
    """The stretch of the claim that has the same words, whatever its marks and spaces."""
    said = [re.escape(w) for w in re.findall(r"[^\W_]+", words)]
    m = re.search(r"[\W_]*".join(said), claim, re.I) if said else None
    return m[0] if m else ""


def _gaps(rows: Iterable[Any], others: Iterable[Any]) -> list[float]:
    """The seconds between each two records, from the start or, for a call, the end of the first
    to the start of the second."""
    out = []
    for r in rows:
        for o in others:
            a, b = (r, o) if r.ts and o.ts and r.ts <= o.ts else (o, r)
            if a.ts and b.ts and a.id != b.id:
                out += [
                    (b.ts - a.ts).total_seconds() - d for d in {0, a.duration_s or 0} if d < 10**6
                ]
    return out


# "each day: one outgoing call, then one incoming call": the records come two by two
_BY_TURNS = re.compile(r"\b(?:each|every|both)\b[^.;]*\b(?:then|followed|with|and)\b[^.;]*$", re.I)


def _pairs_fit(x: claim_times.Amount, rows: Iterable[Any]) -> bool:
    """Whether each two records that follow one another, the first with the second and the third
    with the fourth, stand as close as a claim says."""
    ts = sorted(r.ts for r in rows if r.ts)
    return len(ts) % 2 == 0 and all(
        claim_times.fits_gap(x, [(b - a).total_seconds()])
        for a, b in zip(ts[::2], ts[1::2], strict=True)
    )


class AnswerCheck:
    """The checks on answers over one open case."""

    def __init__(self, conn: sqlite3.Connection, search: RecordSearch | None = None) -> None:
        self.conn = conn
        self.search = search or RecordSearch(conn)
        self.who = WhoCheck(self.search)
        self._read: dict[str, tuple[str, str, str]] = {}
        self._lines: dict[str, str] = {}
        self._places: dict[str, int] = {}  # where the parts of the claim being checked stand
        self._opened: list[tuple[int, int]] = []  # and those of them that are not called shown
        self._left_open: list[tuple[int, int]] = []  # and that are called open
        self.parts: list[Part] = []  # all of them
        self.counter = claim_counts.Counter(self.search)
        self.calls = CallWords(self.counter)
        self.content = Content(self.search)
        self._periods: dict[tuple[str, int, int], claim_counts.Period] = {}
        self._whose: claim_whose.Whose | None = None  # of the last claim read
        self._parties: dict[str, claim_party.Parties] = {}

    def problems(self, claim: str, answer: ClaimAnswer) -> list[str]:
        """Why an answer is refused; empty when every check passed."""
        if not any(_SHORT_FORM.search(q[0]) for q in _QUOTED.finditer(claim_marks.even(claim))):
            parts = [p.model_copy(update={"words": _spelled_out(p.words)}) for p in answer.parts]
            claim, answer = _spelled_out(claim), answer.model_copy(update={"parts": parts})
        out: list[str] = []
        for p in answer.parts:
            if not p.words.strip() or p.words not in claim:
                near = _as_written(claim, p.words)
                out.append(
                    f"these words are not in the claim as written: {p.words!r}; "
                    + (f"copy it as {near!r}" if near else "copy one unbroken stretch of the claim")
                )
        missing, taken = uncovered(claim, [p.words for p in answer.parts])
        if missing:
            out.append(
                f"claim words in no part: {' '.join(missing)}; add them to the part they belong to"
                " or give them one, and use each word once"
            )
        elif taken:
            out.append(f"these words stand in two parts: {taken[0]!r}; leave them in one")
        self._places, _, _ = _placed(claim, [p.words for p in answer.parts])
        labels, plain = (
            [p.words[:60] for p in answer.parts],
            claim_terms.the_said(claim_marks.even(claim)),
        )
        if plain != claim:  # every character keeps its place
            at = [self._places.get(p.words, claim.find(p.words)) for p in answer.parts]
            words = [
                plain[a : a + len(p.words)] if a >= 0 else p.words
                for a, p in zip(at, answer.parts, strict=True)
            ]
            parts = [
                p.model_copy(update={"words": w}) for w, p in zip(words, answer.parts, strict=True)
            ]
            claim, answer = plain, answer.model_copy(update={"parts": parts})
            self._places = dict(zip(words, at, strict=True))
        self.parts = list(answer.parts)
        self._opened = [self._span(claim, p) for p in answer.parts if p.finding != "shown"]
        self._left_open = [self._span(claim, p) for p in answer.parts if p.finding == "open"]
        out += self._cut_names(claim, answer.parts)
        out += self._two_wrong(claim, answer)
        beside = {r.id for p in answer.parts for r in p.records}
        self._periods.clear()
        self.counter.document = self.who.document
        self.who.reasons = " ; ".join(p.why for p in answer.parts)
        chats = [r for i in beside if (r := self.search.row(i)) and r.group]
        self.who.titles = frozenset(
            t for r in chats if self.search.is_group(r) and len(t := self.search.title(r)) > 3
        )
        self.days = claim_days.Days(self, claim, answer.parts)
        reach = claim_reach.Reach(self, claim, answer.parts)
        for label, p in zip(labels, answer.parts, strict=True):
            why = self._part(claim, p, beside)
            if p.finding != "open":
                with suppress(SearchError, TypeError, ValueError):  # _part names such a search
                    why = [*why, *reach.problems(p)]
                    if not why and p.finding == "differs":
                        why = self._as_claimed(claim, p, beside, reach)
                        why = why or claim_named.copy_fits(self, claim, p, beside, reach)
            if not why and p.finding in ("shown", "confirm"):
                cut = claim_quotes.cut_short(claim, p.words, self._rows(p))
                cut = cut or claim_quotes.marked(claim, p.words, self._rows(p))
                cut = cut or claim_confirm.saved_as(self, p)
                cut = cut or claim_sentences.remark(self, claim, p, self._rows(p))
                cut = cut or claim_denials.problem(reach, p)
                why = [cut] if cut else []
            why = [*why, *claim_saved.problems(self, claim, p)]
            out += [f"part {label!r}: {x}" for x in why]
        if not out and (turned := claim_events.swapped(self, claim, answer.parts)):
            out = [turned]
        if not out and (why := claim_roles.second_time(self, claim, answer.parts)):
            out = [why]
        out = out or claim_one.problems(self, claim, answer.parts)
        out = out or claim_together.problems(self, claim, answer.parts)
        out = out or claim_ordinary.problems(self, claim, answer.parts)
        out = out or claim_words.problems(self, claim, answer.parts)
        for label, p in zip(labels, answer.parts, strict=True):  # named as the answer wrote it
            read = f"part {p.words[:60]!r}:"
            out = [f"part {label!r}:{x[len(read) :]}" if x.startswith(read) else x for x in out]
        return out

    def _span(self, claim: str, p: Part) -> tuple[int, int]:
        """Where a part stands in the claim."""
        at = self._places.get(p.words, claim.find(p.words))
        return at, at + len(p.words)

    def _rows(self, p: Part) -> list[Any]:
        """The messages and calls a part rests on: those it cites, or, when it cites none, those
        its searches found."""
        ids: Iterable[str] = [c.id for c in p.records]
        if not p.records:
            ids = sorted({i for s in p.searches for i in self.search.run(s.search, s.filters).ids})
        return [r for i in ids if (r := self.search.row(i))]

    def _cut_names(self, claim: str, parts: Iterable[Part]) -> list[str]:
        """No part begins or ends inside a name or a number: "Vera" shown, and "Quill texted"."""
        spans = [self._span(claim, p) for p in parts]
        names = [(a, b) for a, b, _ in self.search.named_in(claim)]
        names += [
            (p.start, p.end)
            for x in self.who.reading(claim).people
            for p in x.pieces
            if p.kind in ("name", "number", "words")
        ]
        for a, b in names:
            b = a + len(re.sub(r"['’]s?$", "", claim[a:b]))
            if any(a < i < b for span in spans for i in span):
                return [
                    f"a part begins or ends inside the name {claim[a:b]!r}: keep a name or a number"
                    " whole, in one part"
                ]
        return []

    def _two_wrong(self, claim: str, answer: ClaimAnswer) -> list[str]:
        """A message whose words are not those the claim quotes, and which differs in another
        detail too, is not plainly the one meant when the claim gives no time of day."""
        wrong = [p for p in answer.parts if p.finding == "differs"]
        if len(wrong) < 2 or _CLOCK.search(_blank(claim)):
            return []
        for p in wrong:
            # run together, since an app may glue a quoted line to the name before it
            held = "".join(_words(self.search.line(c.id)).replace(" ", "") for c in p.records)
            rows = [r for c in p.records if (r := self.search.row(c.id)) and r.text.strip()]
            quotes = [
                "\0" if any(claim_marks.only_cut(r.text, q) for r in rows)  # none holds it
                else _words(q).replace(" ", "")
                for q in _QUOTED.findall(claim)
            ]  # fmt: skip
            marked = any(_marked_in(q, [r.text for r in rows]) for q in _QUOTED.findall(claim))
            if quotes and rows and not marked and not any(q in held for q in quotes):
                return [
                    "the message it cites has other words than the claim quotes and differs in"
                    " another detail too, and the claim gives no time of day, so it may not be the"
                    " message the claim means: those parts are open, unless another message has the"
                    " words"
                ]
        return []

    def _part(self, claim: str, p: Part, beside: Iterable[str] = ()) -> list[str]:
        out: list[str] = []
        said = _QUOTED.sub(" ", " ".join((p.why, p.confirm.because if p.confirm else "")))
        if FORBIDDEN_WORDS.search(said) or _HAPPENED.search(said):
            out.append(
                "the reason uses a word Mabillon never uses of its own: say what the record shows,"
                " or that these files do not hold it; a message's own words go in quotation marks"
            )
        if (p.finding == "confirm") != (p.confirm is not None):
            out.append(
                "'confirm' is filled in exactly when the finding is confirm, and is null otherwise"
            )
        for r in p.records:
            rec = get_record(self.conn, r.id)
            if rec is None:
                out.append(f"no record {r.id!r}: copy the whole id as a search printed it")
                continue
            is_message = r.id.startswith("msg:")
            if r.quote and not _stands_in(r.quote, rec.text):
                out.append(
                    f"the quote is not in {r.id}: {r.quote!r}; copy a stretch of that message's"
                    " text letter for letter, a short one if need be"
                )
            if is_message and rec.text.strip() and not r.quote.strip() and p.finding != "open":
                out.append(f"{r.id} is cited with no quote: copy some of its text")
        again: list[Found] = []
        for s in p.searches:
            try:
                f = self.search.run(s.search, s.filters)
            except (SearchError, TypeError, ValueError) as e:
                out.append(f"a search it rests on cannot be run: {e}")
                continue
            again.append(f)
            if f.total != s.found:
                out.append(
                    f"a search it rests on finds {f.total}, not {s.found}: give {f.total}, and see"
                    " that the finding still holds"
                )
        if out or p.finding == "open":
            return out
        if not p.records and not p.searches:
            return ["it rests on no record and no search: cite what shows it, or it is open"]
        if m := claim_whose.problem(self, claim, p, *self._span(claim, p)):
            return [m]
        if m := claim_party.problem(self, claim, p, *self._span(claim, p)):
            return [m]
        if m := self._read_into(claim, p):
            return [m]
        went = self._how_it_went(claim, p, beside)
        if p.finding == "differs":
            why = [went] if went else self._differs(claim, p, again)
            return why
        ids = {r.id for r in p.records} | {i for f in again for i in f.ids}
        if p.finding == "shown":
            for f in again:
                if f.total == 0 and f.absence_gaps:
                    out.append(
                        "an empty search cannot carry it, so it is open: "
                        + "; ".join(f.absence_gaps)
                        + "; leave the search out if the part does not rest on it"
                    )
            out += self._writer(p)
            if out or not ids:
                return out
        out += self._grounds(claim, p) or ([went] if went else [])
        out += self._confirm(claim, p)
        return out or [*self.days.problems(p), *self._details(claim, p, ids, beside)]

    def _read_into(self, claim: str, p: Part) -> str:
        """Why a part that says what a quoted word meant, that somebody agreed, or whose an
        account is, stays open: no record holds that. A meaning the chat itself says is another
        thing: then the part cites at least two messages, from both sides of it."""
        at, end = self._span(claim, p)
        for m in _OWNS.finditer(_blank(claim)[at:end]) if p.finding == "shown" else ():
            word = "w" if m["w"] else "x"
            if not self._used_by_tied(p, m.start(word), m.end(word)):
                return (
                    f"{m[word]!r} says whose an account is, which no record holds: put it alone in"
                    " a part of its own, open; the words, the sides and the time can stay shown"
                )
        told = self.who.reading(claim).told_at
        for m in _MEANING.finditer(claim, at, end):
            kind = next(k for k in "wxyz" if m[k])
            if any(a <= m.start(kind) < b for a, b in told):
                continue
            rows = [r for c in p.records if (r := self.search.row(c.id)) and r.group]
            two = len({r.id for r in rows}) > 1 and len({r.direction for r in rows}) > 1
            if p.finding == "shown" and kind != "z" and two and claim_other.says_meaning(p, rows):
                continue
            return (
                f"{m[kind]!r} says what a person meant. That is shown only when the chat says it"
                " outright, with the message that asks or explains and the other side's message"
                " both cited; otherwise that part is open"
            )
        return ""

    def _how_it_went(self, claim: str, p: Part, beside: Iterable[str]) -> str:
        """What core/audit/claim_calls.py says of a part that rests on call records alone."""
        rows = [self.search.row(c.id) for c in p.records]
        said = _flat(p.words)
        if p.finding == "shown" and not rows and {s.search for s in p.searches} == {"calls"}:
            rows = [self.search.row(i) for s in p.searches
                    for i in self.search.run(s.search, s.filters).ids]  # fmt: skip
        elif p.finding == "shown" and any(r and r.group for r in rows) and all(rows):
            said = of_calls_alone(self._told_blank(claim, p, rows))
            rows = [r for r in rows if not r.group]
        if p.finding == "open" or not rows or any(not r or r.group for r in rows):
            return ""
        near = self._near(claim, p, rows)
        if p.finding == "differs":
            if all(r.direction == "missed" for r in rows):
                said = _TALKED.sub(" ", said)  # on a call that nobody took, nobody spoke
            word = self.calls.no_log_holds(said) or self.calls.open_either_way(said, near)
            return word and (
                f"no call record says whether {word!r} is so, so none differs from it: that part is"
                " open, and what does differ can be a part of its own"
            )
        if m := _TALKED.search(said):
            return (
                f"{m[0]!r} says that people talked. A call log shows a connected call and its"
                " length, not who was on it or whether anyone spoke: that part is open, and the"
                " call, its day and its length can be parts of their own"
            )
        if word := self.calls.no_log_holds(said):
            return (
                f"no call record holds {word!r}: a log has the two sides, the way, the start, the"
                " length, the kind and a missed mark. That part is open, and the call itself can"
                " be a part of its own"
            )
        others = [r for i in {*beside, *(c.id for c in p.records)} if (r := self.search.row(i))]
        why = self.calls.unlike(said, near, others, rows)
        return why and f"{why}; else that part is open"

    def _told_blank(self, claim: str, p: Part, rows: list[Any]) -> str:
        """A part's words with its quotes and what it says somebody said marked as a message's."""
        at, end = self._span(claim, p)
        text = _QUOTED.sub(lambda m: "\0" * len(m[0]), claim)
        told = (*self.who.content(claim, rows, (), False), *self.who.reading(claim).told_at)
        for a, b in told:
            text = text[:a] + "\0" * (b - a) + text[b:]
        return _flat(text)[at:end]

    def _near(self, claim: str, p: Part, rows: list[Any]) -> Callable[[int], list[Any]]:
        """Which of the cited records the words at a place in a part speak of: those at the clock
        time nearest to them, or all of them when it names fewer than two such times."""
        blank = _blank(p.words)
        at = []
        for m in _CLOCK.finditer(_undated(blank)):
            here = [
                r
                for r in rows
                if any(
                    abs(_minute_of(t) - w) <= 5
                    for t, _ in self._moments([r.id], None, claim)
                    for w in _minutes(m)
                )
            ]
            if here:
                at.append((m.start(), m.end(), here))

        def near(i: int) -> list[Any]:
            def far(x: tuple[int, int, list[Any]]) -> int:
                a, b = (x[1], i) if x[1] <= i else (i, x[0])
                return b - a + 40 * len(_NEXT_CLAUSE.findall(blank, a, b))

            return min(at, key=far)[2] if len(at) > 1 else rows

        return near

    def parties(self, claim: str) -> claim_party.Parties:
        if claim not in self._parties:
            self._parties[claim] = claim_party.Parties(self.who.reading(claim))
        return self._parties[claim]

    def whose(self, claim: str) -> claim_whose.Whose:
        plain = _blank(claim)
        text = claim_whose.unsaid(plain, claim_told.regions(plain))
        if self._whose is None or self._whose.text != text:
            self._whose = claim_whose.Whose(self.search, text)
        return self._whose

    def _used_by_tied(self, p: Part, at: int, end: int) -> bool:
        """Whether "a number used by QUILL" only repeats what an expert tied: the number before it
        is the account, or the phone is the one, that every cited record has as that person's."""
        after, before = _plain(p.words[end:]), p.words[:at]
        if p.words[at:end].casefold() not in ("used by", "belonging to") or _IS.search(before):
            return False
        numbers = [re.sub(r"\D", "", n)[-10:] for n in _PHONE.findall(before)]
        numbers += re.findall(r"\bending (?:in |with )?(\d{4})\b", before)

        def named(names: Iterable[str]) -> bool:
            return any(re.match(rf"\W*{re.escape(_plain(n))}(?!\w)", after) for n in names)

        rows = [r for c in p.records if (r := self.search.row(c.id))]
        if not rows:  # a contact entry: its number, or the phone that keeps it
            return self._used_by_contact(p, numbers, before, named)
        sides = [[x for x in (r.sides[0], *r.sides[1]) if x] for r in rows]
        if not numbers and sides:  # "the account noor.lamps, used by QUILL", tied to QUILL
            said = f" {_words(before)} "
            shown = [
                [x for x in some if any(f" {_words(n)} " in said for n in self.search.shown_as(x))]
                for some in sides
            ]
            if all(any(named(self.search.names_of(x)) for x in a or b)
                   for a, b in zip(shown, sides, strict=True)):  # fmt: skip
                return True
        if not numbers:  # "the TARGET PHONE, used by QUILL"
            is_phone = re.search(r"\b(?:phone|device|item \d+)\W*$", before, re.I)
            return bool(rows and is_phone) and all(
                named(self.search.users_of(r.device_id)) for r in rows
            )
        return bool(rows) and all(
            any(
                x and named(self.search.names_of(x)) and self.search.holds_number(x, numbers[-1])
                for x in (r.sides[0], *r.sides[1])
            )
            or (
                named(self.search.users_of(r.device_id))
                and any(n.endswith(numbers[-1]) for n in self._own_numbers([r.id]))
            )
            for r in rows
        )

    def _used_by_contact(
        self, p: Part, numbers: list[str], before: str, named: Callable[[Iterable[str]], bool]
    ) -> bool:
        """The same for a part that rests on contact entries alone."""
        held = [
            x
            for c in p.records
            for x in self.conn.execute(
                "SELECT device_id, identifier FROM contacts WHERE id = ?", (c.id,)
            )
        ]
        if numbers:
            return bool(held) and all(
                re.sub(r"\D", "", n)[-10:].endswith(numbers[-1]) and named(self.search.names_for(n))
                for _, n in held
            )
        return bool(held) and all(
            d in self.search.phones_of(before) and named(self.search.users_of(d)) for d, _ in held
        )

    def _differs(self, claim: str, p: Part, again: list[Found]) -> list[str]:
        if not p.records:
            return [
                "it says the records differ and cites none of them: cite the record that differs,"
                " or it is open"
            ]
        ids = [r.id for r in p.records]
        rows = [r for i in ids if (r := self.search.row(i))]

        def else_differs() -> bool:
            held = [x for x in self._details(claim, p, set(ids)) if not x.startswith("the number ")]
            return bool(held or self._unlike(claim, p) or self._miscounted(claim, p))

        if silent := self.who.silent(
            claim, self._span(claim, p), rows, self._left_open, else_differs, p.why
        ):
            return [silent]
        if (role := claim_roles.alike(self, claim, p, rows)) and not else_differs():
            return [role]
        chosen = all(self.search.curated(i) for i in ids)
        if chosen and all(i.startswith("contact:") for i in ids):
            return [
                "a contact saved another way does not rule out the claimed entry in a report whose"
                " maker chose what it holds, so it is open"
            ]
        timed = _CLOCK.search(_blank(claim)) or claim_times.IN_WORDS.search(_blank(claim))
        timed = timed or not _DAY.search(p.words) and any(  # its length to the second, as good
            "second" in x.said.casefold() and x.use == "length" and x.seconds == r.duration_s
            for x in claim_times.amounts(_flat(claim)) for r in rows if not r.group
        )  # fmt: skip
        if (
            chosen
            and all(i.startswith("call:") or i.startswith("contact:") for i in ids)
            and not timed
            and not _COUNTED.search(_countable(p.words))
            and not _NONE.search(_blank(p.words))
            and not _STOPPED.search(_blank(p.words))
        ):
            return [
                "the claim gives this call no time of day, and in a report whose maker chose what"
                " it holds the claimed call may be another one, so its details are open"
            ]
        if (
            said := self._read_as_utc(claim, p)
            or self._another_length(claim, p, rows)
            or self._second_entry(claim, rows)
            or self._another_fits(claim, p)
            or claim_events.another_day(self, claim, p)
            or claim_events.not_there(self, claim, p, rows)
            or claim_named.file_lacks(self, p)
            or self._service_alone(claim, p, rows)
            or self._same(claim, p)
            or self._in_another_zone(claim, p)
            or claim_agrees.does_not_differ(self, claim, p, rows)
        ):
            return [said]
        quoted = _QUOTED.findall(p.words) or _QUOTED.findall(claim)
        blank = _blank(claim)
        named = {d[1:] for m in _DAY.finditer(blank) if (d := _date(m, None))}
        on_it = any((t.month, t.day) in named for t, _ in self._moments(ids, None, claim))
        if chosen and quoted and not (_CLOCK.search(blank) or on_it):
            texts = [r.text for i in ids if (r := self.search.row(i)) and r.group]
            if not {*map(_words, quoted)} & {*map(_words, texts)} and any(
                claim_marks.holds(t, q) for q in quoted for t in texts
            ):
                return [
                    "the words the claim quotes are only part of the message it cites, the claim"
                    " gives neither its day nor its time, and in a report whose maker chose what it"
                    " holds the quoted message may be another one, so it is open"
                ]
        if _EACH_OTHER.search(_blank(p.words)):
            rows = [r for i in ids if (r := self.search.row(i))]
            if rows and all(self.search.untied(r) for r in rows):
                return [
                    f"no expert tied one side of {rows[0].id} to anyone, so it may be the very"
                    " phone or person the claim means, and it is open"
                ]
        m = _COUNTED.search(_countable(p.words))
        if m and any(f.total < _number(m[1]) and f.unnamed for f in again):
            return [
                f"{max(f.unnamed for f in again)} other records of the same phone, app and days do"
                " not name the other side, so a count below the one claimed is open"
            ]
        if counted := self._miscounted(claim, p):
            return counted
        if (
            m
            and re.search(r"\b(?:declined|rejected)\b", _blank(p.words), re.I)
            and any(self.search.lumps_missed(i) for f in again for i in f.ids)
        ):
            return [
                "this report has more than one word for a call nobody took, and the import reads"
                " them all as missed, so how many were declined is open"
            ]
        return []

    def _second_entry(self, claim: str, rows: list[Any]) -> str:
        """Why an app does not differ: a call may stand twice on one phone, once in its log and
        once from the app, and the other entry of a cited one is of the app the claim names."""
        for r in (r for r in rows if not r.group and r.ts):
            named = claim_counts.apps_named(self.search.apps, _flat(claim)) - {r.app}
            day = r.ts.date()
            for o in self.search.during(False, day, day, {}) if named else ():
                near = o.ts and abs(o.ts - r.ts) <= timedelta(seconds=(r.duration_s or 0) + 60)
                same = o.device_id == r.device_id and o.direction == r.direction
                if near and same and o.app in named and o.duration_s == r.duration_s:
                    return (
                        f"{o.id} is of {o.app}, stands at the time of {r.id} and ran as long, so"
                        " it may be the same call or the one the claim means: judge by it"
                    )
        return ""

    def _another_length(self, claim: str, p: Part, rows: list[Any]) -> str:
        """Why a length does not differ: the claim gives no time of day, and another call between
        the same two sides in its days ran as long as it says, or a call it cites has no length."""
        long = [x for x in claim_times.amounts(_flat(p.words)) if x.use == "length" and not x.none]
        calls = [r for r in rows if not r.group]
        if not long or not calls:
            return ""
        if all(r.duration_s is None and r.direction != "missed" for r in calls):
            return f"{calls[0].id} gives no length, so none differs from it: open"
        if _CLOCK.search(_blank(claim)) or _ONE_OF.search(_blank(p.words)):
            return ""
        at = max(0, claim.find(p.words))
        for o in (o for r in calls for o in self.search.between_same(r)):
            fits = o.duration_s and all(claim_times.fits_length(x, [o.duration_s]) for x in long)
            if fits and self._in_period(claim, o, at, at + len(p.words)) is not False:
                return (
                    f"the claim gives no time of day, and {o.id}, between the same two sides, ran"
                    " as long as it says: the claim may mean that one"
                )
        return ""

    def _told_apart(self, claim: str, p: Part, at: int) -> bool:
        """Whether a part stands in an act of its own, somebody's, after the one that a place in
        the claim belongs to."""
        read, here = self.who.reading(claim), self._span(claim, p)[0]
        its = next(((a, b) for a, b in read.events if a <= here < b), None)
        return bool(its) and at < its[0] and any(
            v.kind in ("tell", "write", "send", "call") and its[0] <= v.start < its[1]
            and isinstance(v.subject, claim_who.Someone) and v.subject.named
            for v in read.verbs
        )  # fmt: skip

    def _another_fits(self, claim: str, p: Part) -> str:
        """Why a part does not differ: a record between the same two sides stands at the very day
        and minute the claim gives, and none of those cited does, so the claim means that one."""
        blank = _blank(claim)
        if _ONE_OF.search(_blank(p.words)):
            return ""
        clocks, days = list(_CLOCK.finditer(blank)), list(_DAY.finditer(blank))
        quotes = [q for q in _QUOTED.findall(claim) if len(q.split()) > 3]
        rows = [r for c in p.records if (r := self.search.row(c.id))]
        if quotes and len(_EVENT.findall(blank)) == 1 and not _ANSWERED.search(blank):
            texts = [self.line(c.id) for c in p.records]
            if any(claim_marks.holds(t, q) for q in quotes for t in texts):
                return ""
            every = [w for q in _QUOTED.findall(claim) if q not in p.words and (w := _words(q))]
            for q in quotes:
                if self._told_apart(claim, p, claim.find(q)):
                    continue  # the words of another message than the one this part tells of
                ids: Collection[str] = self.search.run(
                    "messages", {"text": q.strip(" .,").replace("|", " ")}
                ).ids
                if ids := [i for i in ids if not claim_marks.only_cut(self.search.line(i), q)]:
                    lines = [_words(self.search.line(i)) for i in ids]
                    if not any(all(w in x for w in every) for x in lines):
                        break  # the claim quotes more than one message
                    if claim_other.by_quote(self, claim, p, q, ids) or (
                        claim_counts.of_a_call(blank)  # "wrote this, and the call went out"
                        and any(
                            r.ts and o.ts and abs((r.ts - o.ts).total_seconds()) < 3600
                            for r in rows if not r.group
                            for i in ids if (o := self.search.row(i))
                        )
                    ):  # fmt: skip
                        break
                    return (
                        f"{min(ids)} holds the very words the claim quotes: judge its details by it"
                    )
        if len(clocks) != 1 or len(days) != 1:  # the part's own sentence may name one of each
            clocks, days = claim_other.of_sentence(claim, self._span(claim, p), clocks, days)
        if len(clocks) != 1 or len(days) != 1:
            return ""
        day, minutes = _date(days[0], None), _minutes(clocks[0])

        def there(r: Any) -> bool:
            return any(
                known
                and (t.month, t.day) == day[1:]  # type: ignore[index]
                and day[0] in (0, t.year)  # type: ignore[index]
                and any(-1 <= _minute_of(t) - w < 2 for w in minutes)
                for t, known in self._moments([r.id], None, claim)
            )

        rows = [r for r in rows if not (r.group and _QUOTED.search(claim))]
        if day is None or not rows or any(there(r) for r in rows):
            return ""
        if o := next((o for r in rows for o in self.search.between_same(r) if there(o)), None):
            if claim_other.by_clock(self, claim, p, clocks[0].start(), o):
                return ""
            return (
                f"{o.id} stands between the same two sides at the day and minute the claim gives,"
                " so the claim means that record: judge its details by it"
            )
        return ""

    def _same(self, claim: str, p: Part) -> str:
        """Why a part does not differ: it holds nothing but days, times, lengths, numbers and
        quoted words, and the records it cites hold them as the claim gives them."""
        so, rest = self.days.all_so(p)
        if so is False or claim_other.days_of_denial(self, claim, p):
            return ""
        rows = [r for c in p.records if (r := self.search.row(c.id))]
        near = self._close(claim, p, rows, [c.id for c in p.records])
        timed = near and (so or _LENGTH.search(_blank(p.words)))
        if timed and not set(re.findall(r"[^\W_]+", _timeless(rest))) - _FILLERS - _OF_TIME:
            # a time between records is that of them all; a length is each call's own
            calls = [c for c in p.records if c.id.startswith("call:")]
            sets = [p.records] if so else [[c] for c in calls or p.records]
            shown = {"finding": "shown", "searches": []}
            if not any(
                self._details(
                    claim, p.model_copy(update={**shown, "records": x}), {c.id for c in x}
                )
                for x in sets
            ):
                return (
                    "the records it cites stand in time as this part says, so it does not differ:"
                    " call it shown, and differ only in the words that a record contradicts"
                )
        rest = _QUOTED.sub(" \0 ", p.words)
        rest = _TEN_DIGITS.sub(" \0 ", rest)
        for detail in (_DAY, _CLOCK, _LENGTH):
            rest = detail.sub(" \0 ", rest)
        if (
            "\0" not in rest
            or set(re.findall(r"[^\W_]+", rest.casefold())) - _FILLERS
            or _NONE.search(_blank(p.words))
            or not near
        ):
            return ""
        wanted = [_minutes(m) for m in _CLOCK.finditer(_blank(p.words))]
        named = [d for m in _DAY.finditer(_blank(p.words)) if (d := _date(m, None))]
        for c in p.records:
            moments = self._moments([c.id], None, claim)
            held = [_minute_of(t) for t, known in moments if known]
            # its own day, not one its words speak of
            if any(not any((t.month, t.day) == d[1:] for t, _ in moments) for d in named):
                return ""
            if not self.search.row(c.id) or self._details(
                claim, p.model_copy(update={"records": [c], "searches": []}), {c.id}
            ):
                return ""
            if any(not any(abs(t - w) <= 2 for t in held for w in ws) for ws in wanted):
                return ""
        return "the records it cites hold this part as the claim states it, so it does not differ"

    def _service_alone(self, claim: str, p: Part, rows: list[Any]) -> str:
        """Why a part that would differ by nothing but "SMS" or "iMessage" is open instead."""
        texts = [r for r in rows if r.group and self.search.by_text(r)]
        if not texts or len(texts) != len(rows):
            return ""
        why = claim_other.service_unsaid(self.search, _blank(p.words), texts)
        bare = p.model_copy(update={"words": _SERVICE.sub("message", p.words), "why": ""})
        shown = bare.model_copy(update={"finding": "shown"})
        if not why or self._details(claim, shown, {r.id for r in rows}):
            return ""
        who = [x for x in self._grounds(claim, shown) if not x.startswith("say in the reason")]
        return "" if who else why

    def _in_another_zone(self, claim: str, p: Part) -> str:
        """Why a day or a time does not differ on a phone whose zone nobody knows: in one zone of
        the United States the records stand just when the claim says."""
        rows = [r for c in p.records if (r := self.search.row(c.id))]
        said = _blank(p.words)
        if _NONE.search(said) and any(
            self._in_period(claim, r, *self._span(claim, p)) for r in rows
        ):
            return ""  # it breaks "no calls from ... to ..." in every zone
        if (
            not rows
            or any(self.search.zone(r.device_id) for r in rows)
            or _named_zones(_blank(claim))
            or not (_DAY.search(said) or _CLOCK.search(said) or self.days.all_so(p)[0] is not None)
            or not (_DAY.search(p.why) or _CLOCK.search(p.why) or _WHEN.search(p.why))
        ):
            return ""
        for zone in claim_days.US_ZONES:
            asks = ToConfirm(phone=rows[0].source_id, zone=zone.key, because="")
            there = p.model_copy(update={"finding": "shown", "confirm": asks})
            days = claim_days.Days(self, claim, [there], zone)
            if not days.problems(there) and not self._details(claim, there, {r.id for r in rows}):
                return (
                    f"the zone of {rows[0].source_id} is not known, and in {zone.key} the record"
                    " stands when the claim says: confirm the zone if the records point to it,"
                    " else it is open"
                )
        return ""

    def _as_claimed(
        self, claim: str, p: Part, beside: set[str], reach: claim_reach.Reach
    ) -> list[str]:
        """Why a part does not differ: each of its words is one that a record can answer, it names
        a detail of its own (a time, a length, a gap, how a call went, who called whom), and the
        records it cites pass every check that the same part would have to pass as shown."""
        rows = [self.search.row(c.id) for c in p.records]
        if not rows or not all(rows):
            return []
        texts = any(r.group for r in rows)
        if code_held(claim[: self._span(claim, p)[0]], p.words, [r.text for r in rows if r.group]):
            return ["the records it cites give this code: it does not differ"]
        # reported words that the message holds as they are: what else the part says is read here
        same = claim_said.Said(self).rest_of(claim, p, rows) if texts else None
        said = _flat(p.words) if same is None else same
        text = bool(texts and _BY_TEXT.search(said))
        long = [x for x in claim_times.amounts(said) if x.use]
        apart = any(x.use == "gap" for x in long)
        timed = long or _CLOCK.search(_blank(p.words)) or re.search(r"\b(?:noon|midnight)\b", said)
        if not (
            text
            or timed
            or claim_named.only_an_app(p.words)
            or claim_named.both_named(self, claim, p, rows)
            or same is not None
            or not texts
            and self.calls.tells(said)
            or self.counter.went_so(claim, self._span(claim, p), rows)
        ) or _IN_ORDER.search(said):
            return []
        read = self.calls.unread if texts else self.calls.not_held
        if read(_LENGTH.sub(" ", said), rows):
            return []
        each = (
            [[c] for c in p.records]
            if len(p.records) > 1 and not apart and not _COUNTED.search(p.words)
            else []
        )
        opened, span = self._opened, self._span(claim, p)
        self._opened = [x for x in opened if x != span]
        why = self.days.problems(p) + claim_named.phone_named(self, p, rows)
        for some in (p.records, *each):  # one that is cited to compare with does not fit it
            shown = p.model_copy(update={"finding": "shown", "records": some})
            went = self._how_it_went(claim, shown, beside)
            bare = shown.model_copy(update={"why": ""})  # its reason says why it would differ
            why += [went] if went else self._grounds(claim, shown) + reach.problems(bare)
            why += self._details(claim, shown, {c.id for c in some}, beside)
        self._opened = opened
        own = p if same is None else p.model_copy(update={"words": same})  # no hour it reports
        if not why and self._close(claim, own, rows, beside):
            return ["the records it cites fit this part as the claim states it: it does not differ"]
        if text and all(x.startswith(_NO_TEXT) for x in why):
            return [f"{_NO_TEXT}, so whether it is one is open and never differs"]
        return []

    def _close(self, claim: str, p: Part, rows: list[Any], beside: Iterable[str]) -> bool:
        """Whether every length, gap and time of day of a part is so near that of the records that
        nobody would call it another: closer than what a part called shown may be off."""
        said, blank = _flat(p.words), _blank(p.words)
        others = [r for i in beside if (r := self.search.row(i))]
        held = [float(r.duration_s) for r in rows if r.duration_s is not None]
        held += _gaps(rows, others)
        for x in claim_times.amounts(said):
            near = 60 if _HEDGED.search(said) or _LOOSELY.search(said) else 30
            if x.use == "gap":
                near = max(60, x.seconds / 12)
            if x.side and x.use == "length" and claim_times.fits_length(x, held):
                continue
            if x.use != "difference" and not claim_times.same(x, held, near):
                return False
        times = [_minute_of(t) for t, _ in self._moments([r.id for r in rows], None, claim)]
        if _clock_ranges(blank):
            return True
        near = 10 if _HEDGED.search(said) or _LOOSELY.search(said) else 1
        clocks = [m for m in _CLOCK.finditer(_undated(blank)) if not _RAN.match(blank, m.start())]
        return all(
            claim_times.bound(blank[: m.start()])
            or any(
                abs(t - w) <= (near if w % 30 else max(near, 3)) for t in times for w in _minutes(m)
            )
            for m in clocks
        )

    def _read_as_utc(self, claim: str, p: Part) -> str:
        """Why a detail other than the time stays open: the claimed clock time, read as UTC, is
        that of another record between the same two sides, so the claim may mean that one."""
        plain = _blank(claim)
        here = _blank(p.words)
        if _CLOCK.search(here) or _DAY.search(here) or re.search(r"\b(?:UTC|GMT)\b", plain):
            return ""
        held = [r.duration_s for r in self._rows(p) if r.duration_s]
        wanted = {
            w
            for m in _CLOCK.finditer(plain)
            for w in _minutes(m)
            if m[3] or not any(h and f"{h // 60}:{h % 60:02}" == m[0].lstrip("0") for h in held)
        }  # "| 01:35", which that call lasted, is no time of day
        for c in p.records:
            r = self.search.row(c.id)
            if (
                r is None
                or r.ts is None
                or r.group
                or not wanted
                or not self.search.zone(r.device_id)
            ):
                continue
            for o in self.search.between_same(r):
                if o.ts is None or o.id == r.id or o.direction == r.direction:
                    continue
                if abs(o.ts - r.ts) > timedelta(hours=26):
                    continue
                t = r.ts.astimezone(self.search.zone(r.device_id))
                own = min(abs(_minute_of(t) - w) for w in wanted)
                if min(abs(_minute_of(o.ts) - w) for w in wanted) <= min(3, own):
                    return (
                        f"read as UTC, the claimed time is that of {o.id}, a call between the same"
                        " two sides the other way, so which one the claim means is not settled and"
                        " this part is open"
                    )
        return ""

    def _grounds(self, claim: str, p: Part) -> list[str]:
        """Who is on a side comes from the record itself (core/audit/claim_who.py)."""
        self.who.beside = frozenset(
            r.id for q in self.parts if q.words != p.words and q.finding == "shown"
            for r in q.records
        )  # fmt: skip
        asked = (
            (p.confirm.account, p.confirm.person)
            if p.confirm and p.confirm.account and p.confirm.person
            else None
        )
        if why := self.who.unstored(
            claim,
            self._span(claim, p),
            self._rows(p),
            self._opened,
            asked,
            p.why,
            [c.id for c in p.records],
        ):
            return [why]
        if p.finding == "shown" and (why := claim_roles.problem(self, claim, p, self._rows(p))):
            return [why]
        return []

    def _writer(self, p: Part) -> list[str]:
        """Who wrote or called is not shown by a record sent while somebody else was using the
        phone or the account."""
        said = _plain(_blank(p.words))
        for c in p.records:
            r = self.search.row(c.id)
            w = self.search.another_writer(c.id) if r else ""
            if not w or r is None:
                continue
            for name in self.search.names_of(r.sides[0]):
                # "orlov.detailing" is an account, not Orlov, and "Orlov's number" is a number
                if re.search(
                    rf"(?<![\w.@]){re.escape(_plain(name))}(?!\w|\.\w|{_NUMBER_OF})", said
                ):
                    return [
                        f"{w} says that somebody else was using the phone or the account that sent"
                        f" {c.id}, so that it was {name} is its own part, and open; the rest of the"
                        " message or call can stay shown"
                    ]
        return []

    def _confirm(self, claim: str, p: Part) -> list[str]:
        c = p.confirm
        if c is None:
            return []
        account, zone = (c.account, c.person), (c.phone, c.zone)
        if not (all(account) and not any(zone) or all(zone) and not any(account)):
            return ["'confirm' names either an account and a person or a phone and a zone"]
        if c.account:
            held = " ".join(
                [
                    *(self.search.line(r.id) for r in p.records),
                    *(
                        self.search.run(s.search, s.filters).text
                        for s in p.searches
                        if s.search in ("members", "contacts")
                    ),
                ]
            )
            numbers = {re.sub(r"\D", "", n)[-10:] for n in _PHONE.findall(held)}
            asked = {re.sub(r"\D", "", n)[-10:] for n in _PHONE.findall(c.account)}
            said = f" {_words(c.account)} "  # with or without its app: "Signal noor.lamps"
            apps = {_words(r.app) for x in p.records if (r := self.search.row(x.id)) and r.app}
            names = {said, *(f" {said.strip().removeprefix(a).strip()} " for a in apps)} - {"  "}
            named = any(n in f" {_words(held)} " for n in names)
            if not named and not (asked and asked <= numbers):
                return [
                    f"the account to confirm, {c.account!r}, is not in the records it cites: copy"
                    " it as the record prints it, or cite the contact or the record that has it"
                ]
            if _words(c.person or "") not in _words(claim):
                return [
                    f"the person to confirm, {c.person!r}, is not one the claim names: copy the"
                    " name as the claim writes it"
                ]
            if name := self._tied_to_another(c.account, c.person or "", p):
                return [
                    f"an expert tied {c.account!r} to {name}, so it does not wait to be confirmed"
                    f" as {c.person!r}: the record is of somebody else, and this part differs"
                ]
            if _WHO_IS.search(p.words):
                return ["who the account belongs to is what this part itself claims, so it is open"]
            why = claim_confirm.points_nowhere(self, p)
            return [why] if why else []
        if c.zone not in available_timezones():
            return [f"{c.zone!r} is not a time zone name such as America/New_York"]
        for r in filter(None, (self.search.row(x.id) for x in p.records)):
            if known := self.search.zone(r.device_id):
                return [
                    f"the zone of {r.source_id} is known, {known.key}: compare the time with that,"
                    " and leave 'confirm' out"
                ]
        if not self._points_to_a_zone(c.because, c.zone or ""):
            return [
                "'because' names nothing in the records that points to that zone: give the message"
                " or the contact that does, with its id or its words, or it is open"
            ]
        if c.zone in ("UTC", "GMT", "Etc/UTC", "Etc/GMT") and not re.search(
            r"\b(UTC|GMT)\b", claim
        ):
            return ["the claim does not say its time is in UTC, so fitting only UTC is not a match"]
        return []

    def _points_to_a_zone(self, because: str, zone: str) -> bool:
        """Whether a reason names a message or a contact of the case, by its id or its words, or a
        place that a message names. A call says nothing of where the phone was."""
        ids = [i.rstrip(".") for i in claim_who.AN_ID.findall(because)]
        ids = [i for i in ids if not i.startswith("call:") and get_record(self.conn, i)]
        if ids:
            return claim_named.points_to_zone(self, because, ids, zone)
        places = re.findall(r"(?<![.!?] )(?<!^)\b[A-Z][a-z]{3,}(?: [A-Z][a-z]+)*", _blank(because))
        said = [q.strip(" .,") for q in _QUOTED.findall(because)] + [
            x for x in places if _lower(x[:3]) not in _MONTH and not _WEEKDAY.search(x)
        ]
        return any(
            len(q) > 3 and self.search.run("messages", {"text": q.replace("|", " ")}).total
            for q in said
        )

    def _tied_to_another(self, account: str, person: str, p: Part) -> str:
        """Whose an account already is in this case, when that is not the person to confirm."""
        digits, said = re.sub(r"\D", "", account)[-10:], f" {_words(account)} "
        want = set(_words(person).split())
        for c in p.records:
            r = self.search.row(c.id)
            for a in (r.sides[0], *r.sides[1]) if r else ():
                names = self.search.names_of(a) if a else []
                if not names or any(want & set(_words(n).split()) for n in names):
                    continue
                shown = {_words(n) for n in self.search.called(a) | self.search.shown_as(a)}
                if (
                    len(digits) >= 7
                    and self.search.holds_number(a, digits)
                    or any(f" {n} " in said for n in shown if n)
                ):
                    return names[0]
        return ""

    # ------------------------------------------------------------------ details of a shown part

    def line(self, i: str) -> str:
        """A record's line as a search prints it, read once."""
        if i not in self._lines:
            self._lines[i] = self.search.line(i)
        return self._lines[i]

    def _line_forms(self, i: str) -> tuple[str, str, str]:
        """A record's line as quotes and numbers are looked for in it, read once: plain, its
        words alone, and its digits."""
        if i not in self._read:
            line = self.line(i)
            seen = _plain(line)
            held = f" {_words(line)} "
            if "%" in line:
                held += f"\n {_words(_unescaped(line))} "
            digits = " ".join(re.sub(r"\D", "", x) for x in re.split(r"[|:;,]", seen))
            self._read[i] = seen, held, digits
        return self._read[i]

    def _details(self, claim: str, p: Part, ids: set[str], beside: Iterable[str] = ()) -> list[str]:
        """Clock times, days, numbers, lengths and quoted words of a part, each against the
        records it rests on."""
        out: list[str] = []
        if p.finding in ("shown", "confirm"):
            out += self._miscounted(claim, p)
            out += [x] if (x := claim_other.not_between(self, claim, p)) else []
            out += [x] if (x := claim_other.another_until(p, self._rows(p))) else []
            out += [x] if (x := claim_agrees.of_two_calls(self, claim, p)) else []
            out += self._unlike(claim, p) + self._none_longer(claim, p) + self._content(claim, p)
            out += claim_named.problems(self, claim, p)
            cited = [self.search.row(c.id) for c in p.records]
            if cited and all(cited) and (why := other_phone(self.counter, _flat(p.words), cited)):
                out.append(why)
            if not out and all(cited):
                near = [r for i in beside if (r := self.search.row(i))]
                why = claim_said.Said(self).unlike(claim, p, cited, near)
                out += [why] if why else []
        meant = {r.id for r in self._meant(claim, p)}
        if meant and meant != {c.id for c in p.records if self.search.row(c.id)}:
            ids = meant
        elif meant and not _COUNTED.search(_countable(claim)):
            ids = {c.id for c in p.records}  # what a search also found is not what it cites
        # only quoted words and phone numbers are looked for in the lines themselves
        reads = _QUOTED.search(claim) or _PHONE.search(_QUOTED.sub(" ", p.words))
        lines = [self._line_forms(i) for i in sorted(ids)] if reads else []
        # a line break between records, so no quote runs from one into the next
        seen, held, digits = ("\n".join(x) for x in zip(*lines, strict=True)) if lines else [""] * 3
        at = max(0, claim.find(p.words))
        end = at + len(p.words)
        cut = [  # a quote that goes on in another part: the words of it that stand in this one
            claim[max(at, m.start(1)) : min(end, m.end(1))]
            for m in _QUOTED.finditer(claim)
            if claim.count(p.words) == 1 and m.start(1) < end and at < m.end(1)
            if not self._a_name(claim, m)
        ]
        own = [m[1] for m in _QUOTED.finditer(p.words) if not self._a_name(p.words, m)]
        for q in dict.fromkeys((*own, *cut)):
            word = _words(q)
            if not re.search(r"[^\W_]", word):  # marks alone, such as "?"
                if word not in seen:
                    out.append(f"the quoted words {q!r} are not in the records it cites")
                continue
            word = re.sub(r"^the (?=.)", "", word)  # "the coils": a message says "coils"
            # "like": "Liked", and not "k": "keep"
            label = " " not in word and word.isalpha() and len(word) > 2 and f" {word}" in held
            if (
                (f" {word} " not in held or self._only_cut(q, ids))
                and not label
                and not _marked_in(q, (self.line(i) for i in ids))
                and not claim_other.term_meant(self, p, q, beside)
            ):
                out.append(f"the quoted words {q!r} are not in the records it cites")
        plain = _QUOTED.sub(" ", p.words)
        digits += " " + " ".join(self._own_numbers(ids)) if reads else ""
        for n in _PHONE.findall(_CLOCK.sub(" , ", _DAY.sub(" , ", plain))):
            d = re.sub(r"\D", "", n)
            # a phone number by its last ten digits; a shorter or longer code whole: "439-895"
            code = len(d) > 11 and "+" not in n
            if (6 <= len(d) <= 11 or code) and (d if code else d[-10:]) not in digits:
                out.append(f"the number {n.strip()} is not in the records it cites")
        zone = ZoneInfo(p.confirm.zone) if p.confirm and p.confirm.zone else None
        asked = " ".join(v for s in p.searches for v in s.filters.values())
        cited = [r for c in p.records if (r := self.search.row(c.id))]
        # what is said of a cited record must be so of it: a search's other records do not do
        those = {r.id for r in cited if r.id in ids} if p.finding == "shown" else set()
        moments = self._moments(those or ids, zone, claim)
        if moments:
            blank = _blank(claim)
            for a, b in self.who.reading(claim).titled:  # "the Saturday Crew group" names no day
                blank = blank[:a] + " " * (b - a) + blank[b:]
            days, clocks = _day_ranges(blank), _clock_ranges(blank)
            inside = blank[at : at + len(p.words)] if p.words in claim else _blank(p.words)
            told = self._told(p)
            if cited and p.finding == "shown":  # a search's days are not a cited record's
                asked = ""
            out += self._days(inside, moments, asked, at, days, told, blank,
                              self.who.reading(claim).told_at)  # fmt: skip
            held = [
                r.duration_s for i in ids if (r := self.search.row(i)) and r.duration_s is not None
            ]
            held += [int(m[1] or 0) * 3600 + int(m[2]) * 60 + int(m[3]) for r in cited if r.group
                     for m in _LENGTH_NOTED.finditer(r.text)]  # fmt: skip
            if len({bool(r.group) for r in cited}) > 1:  # a call's hour beside a quoted message
                moments = self._moments([r.id for r in cited], zone, claim)
            out += self._clocks(claim, inside, moments, asked, at, clocks, told.minutes, held)
        if p.finding == "shown" and not cited and (why := self._month_searched(claim, p, ids)):
            out.append(why)
        out += self._spans(claim, p, beside)
        if out and p.finding == "shown":
            out[-1] += (
                "; cite the record that shows it, or make that detail a part of its own: it differs"
                " if the very record the claim means holds another, else it is open"
            )
        return out

    def _month_searched(self, claim: str, p: Part, ids: Collection[str]) -> str:
        """Why a part that says something was in some month, and rests on searches alone, is not
        shown: what they found has to be of that month. A number of things is counted over it
        elsewhere."""
        a, b = self._span(claim, p)
        plain = _blank(claim)
        said = plain[a:b]
        if not ids or _DAY.search(said) or not claim_periods.names_a_month(said):
            return ""
        if _NONE.search(said) or any(
            c.n > 1 and c.scope[0] < b and a < c.scope[1]
            for c in claim_counts.counts(claim, _flat(claim))
        ):
            return ""
        spans = claim_periods.months(said) or claim_periods.months(plain[:b])
        if not spans:
            return "which days of the month it names are meant is more than code reads"
        for i in ids:
            days = [t.date() for t, _ in self._moments([i], None, claim)]
            if spans[0][0].year == claim_periods.NO_YEAR:
                days = [d.replace(year=claim_periods.NO_YEAR) for d in days]
            if not any(x <= d <= y for d in days for x, y in spans):
                return f"its search found {i}, which is of another time than the month it names"
        return ""

    def _only_cut(self, quote: str, ids: Iterable[str]) -> bool:
        """Whether the records that have a quote's words have them only by cutting a number."""
        if not re.search(r"\d", quote):
            return False
        words, quote = f" {_words(quote)} ", re.sub(r"^\W*the (?=.)", "", quote, flags=re.I)
        words = re.sub(r"^ the (?=.)", " ", words)
        for i in ids:
            if words in self._line_forms(i)[1]:
                line = self.line(i)
                if any(claim_marks.holds(x, quote) for x in (line, _unescaped(line))):
                    return False
        return True

    def _own_numbers(self, ids: Iterable[str]) -> set[str]:
        """The phone's own numbers, for a record that does not hold the phone's own side."""
        on = {
            r.device_id
            for i in ids
            if (r := self.search.row(i)) and (r.sides[0] is None or not r.sides[1])
        }
        return self.search.own_numbers(on)

    def _a_name(self, words: str, m: re.Match[str]) -> bool:
        """Whether quotation marks hold no words of a record but a name: one the case has for a
        phone or a person ("HAL", the "TARGET PHONE"), or one the claim gives in brackets:
        (hereinafter "QUILL"), ("the QUILL NUMBER")."""
        name = re.sub(r"^the ", "", _words(m[1]))
        if name in self.search.case_names:
            return True
        before = re.search(r"\((?:the |(hereinafter|hereafter|a/?k/?a|referred to as) )*$",
                           words[: m.start()], re.I)  # fmt: skip
        named = re.sub(r"^the ", "", m[1])
        return bool(before and words[m.end() :].startswith(")") and (before[1] or named.isupper()))

    def _own_words(self, claim: str, p: Part, quote: str, content: bool = False) -> str:
        """A part without what it quotes and what it reports a side of the cited messages as
        saying; with `content`, also without what it says that side offered, noted or asked for."""
        at, end = self._span(claim, p)
        text = _QUOTED.sub(lambda m: "\0" * len(m[0]), claim)
        for a, b in self.who.content(claim, self._rows(p), self._opened, content):
            text = text[:a] + "\1" * (b - a) + text[b:]
        return re.sub("\0+", quote, text[at:end].replace("\1", ""))

    def _meant(self, claim: str, p: Part) -> list[Any]:
        """The records a part cites; of one event, only those with the claim's quoted words, else
        those at its time of day, when any is: the others stand beside it to compare."""
        rows = [r for c in p.records if (r := self.search.row(c.id))]
        blank = _blank(claim)
        if len(_EVENT.findall(blank)) != 1 or _ANSWERED.search(claim):
            return rows
        if len({_date(d, None) for d in _DAY.finditer(blank)}) > 1:
            return rows  # "four calls on 23 Apr and 27 Apr": more than one time of day is meant
        quotes = _QUOTED.findall(claim)
        spoken = _QUOTED.search(p.words) or not claim_times.of_calls(p.words, 0, 0)
        if not spoken and any(not r.group for r in rows):
            quotes = []  # the part speaks of a call, which holds no words
        same = [r for r in rows if any(claim_marks.holds(r.text, q) for q in quotes)]
        if not same and len(times := list(_CLOCK.finditer(_blank(claim)))) == 1:
            for r in rows:
                near = self._moments([r.id], None, claim)
                far = 10 if _HEDGED.search(claim[: times[0].start()][-20:]) else 2
                if any(abs(_minute_of(t) - w) <= far for t, _ in near for w in _minutes(times[0])):
                    same.append(r)
        return claim_other.own_rows(p, same, rows) or same or rows

    def _unlike(self, claim: str, p: Part) -> list[str]:
        """What a record says of itself and the part says otherwise: its app or kind, its way,
        whether a call was taken, a file it holds."""
        rows = [r for c in p.records if (r := self.search.row(c.id))]
        said = claim_other.link_named(self._own_words(claim, p, " "), rows)
        if not rows or any(not self.search.row(c.id) for c in p.records):
            return []
        texts = [r for r in rows if r.group]
        held = _NOT_SAID.sub(
            "", " ".join(self.search.line(r.id).split(" | ", 1)[1] for r in rows)
        ).casefold()
        out = []
        apps = [m[1] for m in _APP_NAMED.finditer(said)]
        every = [held]
        if apps and len(rows) > 1 and of_each(said, said.find(apps[0])):  # "both over WhatsApp"
            every = [self.search.line(r.id).casefold() for r in rows]
        if apps and not all(
            (any if re.search(r" or |\bMMS", said) else all)(x.casefold() in line for x in apps)
            for line in every
        ):
            out.append(f"no record it cites is said to be of {', '.join(dict.fromkeys(apps))}")
        elif texts == rows and (why := claim_other.other_service(self.search, apps, texts)):
            out.append(why)
        if (
            _BY_TEXT.search(said)
            and not apps
            and texts
            and not any(map(self.search.by_text, texts))
        ):
            out.append(f"{_NO_TEXT}, so whether it is a text message is open")
        ways = {r.direction.replace("missed", "incoming") for r in rows}
        for way in ("incoming", "outgoing"):
            # the other phone's "outgoing" call is one its receiver "received an incoming call" by
            if (
                re.search(rf"(?<!received an )\b{way}\b", said, re.I)
                and not ways & {way, "unknown"}
                and " or " not in said
            ):
                out.append(f"no record it cites is {way}")
        if re.search(r"\bforwarded\b", said, re.I) and not re.search(r"\bf(?:or)?w(?:ar)?d", held):
            out.append("no record it cites says that it was forwarded")
        if re.search(r"\bgroup (?:chat|text|message)\b", said, re.I) and texts == rows:
            if not any(self.search.in_group(r) for r in texts):
                out.append("every message it cites stands in a chat of two")
        filed = _LINK_ATTACHED.sub(" ", said) if "://" in held else said
        if texts and _FILE.search(filed) and _HOLDS.search(filed) and not _FILE.search(held):
            if not any(self.search.files_of(r) for r in texts):
                out.append("no message it cites holds a file")
        return out

    def _content(self, claim: str, p: Part) -> list[str]:
        """What core/audit/claim_content.py says of the figures, files, saved names and lists of a
        part."""
        rows = [r for c in p.records if (r := self.search.row(c.id))]
        texts = [r for r in rows if r.group]
        contacts = [c.id for c in p.records if c.id.startswith("contact:")]
        for s in (s for s in p.searches if s.search == "contacts" and not contacts):
            contacts += self.search.run(s.search, s.filters).ids
        at, end = self._span(claim, p)
        flat = self.search.without_names(_flat(claim))
        said = self._own_words(claim, p, " ")
        for title in {t for r in texts if len(t := self.search.title(r)) > 3}:
            said, flat = (re.sub(re.escape(title), lambda m: " " * len(m[0]), x, flags=re.I)
                          for x in (said, flat))  # fmt: skip
        why = (
            self.content.file_unlike(claim_other.link_named(said, texts), texts)
            or self.content.saved_unlike(p.words, contacts, rows)
            or self.content.number_unlike(flat[at:end], texts, True)
        )
        for m in _DAY_LIST.finditer(claim):  # "September 28 and 29"
            flat = flat[: m.start()] + " " * len(m[0]) + flat[m.end() :]
        if not why and rows:
            bare = claim_counts.without_counts(claim, flat)
            for c in claim_days.word_clocks(flat):  # "ten after seven in the evening"
                bare = bare[: c.at] + " " * (c.end - c.at) + bare[c.end :]
            for m in _HANDLE.finditer(claim):  # who has it is read by claim_who.py
                bare = bare[: m.start()] + " " * len(m[0]) + bare[m.end() :]
            for m in _LONG_FIGURE.finditer(flat):  # the "5" of "5,870" counts nothing
                bare = bare[: m.start()] + m[0] + bare[m.end() :]
            figure = figure_not_held(
                bare[at:end],
                [f"{r.text} {' '.join(self.search.files_of(r))} {self.search.title(r)}"
                 for r in texts],
                [self.search.line(r.id) for r in rows],
                not texts,
                {len({r.id for r in texts}), len({self.counter.on_day(r) for r in texts})},
                bare[end:],
                [r.text for r in texts],
            )  # fmt: skip
            if texts and not figure:
                terms = {
                    x for a, _, x in self.counter.labels(claim)
                    if self.counter.given(x) or not claim_counts.reported(flat[:a])
                }  # fmt: skip
                figure = claim_figures.unlike(
                    bare[at:end],
                    [f"{r.text} {self.search.title(r)}" for r in texts],
                    self._days_told(texts),
                    any(c.id.startswith("call:") for c in p.records),
                    [*(self.search.line(r.id) for r in rows), *self.search.phone_models()],
                    terms,
                )
            figure = figure or code_not_held(_blank(claim)[at:end], [r.text for r in texts])
            if texts and not figure:
                blank = _blank(claim)
                figure = claim_told.unsaid(
                    self.search.without_names(blank),
                    (at, end),
                    blank,
                    [f"{r.text} {self.search.title(r)}" for r in texts],
                    [x for r in texts if r.ts for x in claim_said.Said(self).sent(r)],
                    {len({r.id for r in texts}), len({self.counter.on_day(r) for r in texts})},
                    [self.search.line(r.id) for r in rows],
                )
            why = figure and f"the figure {str(figure)!r} stands in no message it cites"
            if isinstance(figure, Changed):
                why = f"{str(figure)!r}: the message it cites says {figure.there!r} there"
        if not why and texts == rows and re.search(r"\bcode|\bPIN\b", said):
            names = [n for r in texts if r.sides[0]
                     for n in self.search.printed(r.sides[0], r.device_id)]  # fmt: skip
            why = claim_against.other_code(self.search.without_names(said), texts, names)
        return [why] if why else []

    def _days_told(self, texts: Sequence[Any]) -> set[tuple[int, int]]:
        """The days, with their months, that messages were sent on or tell of, "tomorrow" read as
        such."""
        sent = [(r.text, x) for r in texts if r.ts for x in claim_said.Said(self).sent(r)]
        told = {(m, d) for s in sent for _, m, d in claim_days.told([s]).near(True)}
        return told | {(x.month, x.day) for _, x in sent}

    def end_undated(self, claim: str, p: Part, said: str, rows: Sequence[Any]) -> str:
        """Why "the longest" or "the first" is open: a record with no time may be it."""
        return claim_counts.end_undated(
            self.counter,
            claim,
            max(0, claim.find(p.words)),
            said,
            rows,
            lambda a, b: self._period(claim, a, b),
        )

    def _none_longer(self, claim: str, p: Part) -> list[str]:
        """ "No call lasted longer than four minutes" rests on a search that would hold one."""
        said = self._own_words(claim, p, " ")
        lasted = next((x for x in claim_times.amounts(said) if x.none), None)
        if lasted and not p.searches and not (_OF_THOSE.search(said) and len(p.records) > 1):
            return [f"that none lasted {lasted.said} rests on no search that would hold another"]
        return []

    def _miscounted(self, claim: str, p: Part) -> list[str]:
        """What core/audit/claim_counts.py says of the counts that stand in a part."""
        at = max(0, claim.find(p.words))
        used = [s for s in p.searches if s.search in ("messages", "calls")]
        ids = {i for s in used for i in self.search.run(s.search, s.filters).ids}
        for q in self.parts:  # a detail that differs is none of those counted by
            if q.finding == "differs" and q.words != p.words and p.finding == "shown":
                claim = claim.replace(q.words, re.sub(r"[^\s.,;]", "~", q.words), 1)
        why = claim_counts.miscounted(
            self.counter,
            claim,
            claim_counts.unnamed(_flat(claim), self.search.without_names(_flat(claim))),
            (at, at + len(p.words)),
            p.finding,
            [r for c in p.records if (r := self.search.row(c.id))],
            [r for i in ids if (r := self.search.row(i))] if used else None,
            lambda a, b: self._period(claim, a, b),
            # fewer in a report whose maker chose what it holds may be one left out
            bool(_LOG_SAYS.search(_QUOTED.sub(" ", claim)))
            and not any(self.search.curated(c.id) for c in p.records),
            [(s.search == "messages", s.filters) for s in used],
            self.calls.plain,
            [r for q in self.parts for c in q.records if (r := self.search.row(c.id))],
        )
        return [why] if why else []

    def _in_period(self, claim: str, r: Any, a: int, b: int) -> bool | None:
        """Whether a record falls in the days and hours that the words from a to b count over,
        or, where they name none, those that the sentence or the claim names; None when no day is
        named."""
        return self._period(claim, a, b).holds(r)

    def _period(self, claim: str, a: int, b: int) -> claim_counts.Period:
        """The days and hours that the words from a to b of a claim count over."""
        if (claim, a, b) not in self._periods:
            if len(self._periods) > 64:
                self._periods.clear()
            self._periods[claim, a, b] = self._read_period(claim, a, b)
        return self._periods[claim, a, b]

    def _read_period(self, claim: str, a: int, b: int) -> claim_counts.Period:
        plain = _blank(claim)
        lo = max((m.end() for m in _STOP.finditer(plain) if m.end() <= a), default=0)
        hi = next((m.start() for m in _STOP.finditer(plain, a + 1)), len(plain))
        if m := re.search(
            r":(?!\d)", plain[b:hi]
        ):  # "two codes: one before noon, one that evening"
            hi = b + m.start()
        said = plain[lo:hi]
        spans = [c for c in _clock_ranges(plain) if lo <= c[0] < hi]
        # "twice before 9 a.m.", next to the count alone: another time is another record's
        clocks = [m for m in _CLOCK.finditer(_undated(plain)) if lo <= m.start() < hi]
        hours = [m for m in clocks if a <= m.start() < b]
        edge = claim_times.bound(plain[: hours[0].start()]) if len(hours) == 1 else None
        part = {x.lower() for x in _DAYTIME.findall(said)}
        read = len(clocks) == (len(spans) or bool(edge)) and len(part) < 2
        unread = bool(_BY_NOON.search(said)) and not self._says_an_hour(_BY_NOON.sub("", said))
        loose = not read or self._says_an_hour(said)
        spans_: list[claim_periods.Span] = []  # the days counted over, in each fair reading
        vague = 0  # how many more of them "early March" has
        for x, y in ((a, b), (lo, hi), (0, len(plain))):
            days = [d for d in _DAY.finditer(plain) if x <= d.start() < y]
            days = [d for d in days if not self._told_day(plain, d)] or days
            # "three messages, the last on March 7"
            own = [d for d in days if not _ONE_ON.search(plain[b : d.start()])
                   and not _OF_ONE.search(plain[b : d.start()])]  # fmt: skip
            if any(_ONE_DATED.search(plain[lo : d.start()]) for d in days):
                # "two texts, one of March 3 and the other of March 5": over both
                own = days if len(days) > 1 else []
            if days := own:
                break
            if spans_ := claim_periods.months(plain[x:y]):
                if _BUT_FOR.search(said):
                    return claim_counts.Period(lambda r: None, loose=loose, unread=True)
                vague = len(spans_) - 1
                break
        else:
            hinted = not claim_periods.timeless(
                _NO_TIME.sub(" ", _LENGTH.sub(" ", _undated(plain)))
            )
            return claim_counts.Period(lambda r: None, loose=loose, silent=True, hinted=hinted)
        anywhen = claim_counts.Period(lambda r: None if r.ts is None else True, loose=loose)
        every = list(_DAY.finditer(plain))
        named = [n for d in days if (n := _date(d, _year_near(every, d)))]
        for d, n in zip(days, tuple(named), strict=False) if len(named) == len(days) else ():
            if d[1] and (m := _DAY_LIST.match(plain, d.start())):  # "March 7 and 8, 2026"
                year = re.match(r",? (\d{4})\b", plain[m.end() :])
                named = [(n[0] or int(year[1]) if year else n[0], *x[1:]) for x in named]
                more = [(*named[0][:2], int(x)) for x in re.findall(r"\b\d{1,2}", m[0])]
                named += more
                if len(days) == 1 and not re.search(r"to|through|or\b|[-–]", m[0][3:]):
                    named = more  # "March 15 and 29": those two
        if len(days) == 1 and (d := _real_day(*named[0]) if named else None):
            spans_ = claim_periods.around(plain, *days[0].span(), d, d)
            if spans_:
                m_, n_ = claim_periods.phrase(plain, *days[0].span())
                loose = not read or self._says_an_hour(plain[lo:m_] + plain[n_:hi])
        some = ""  # "late" on the day, where no clock time bounds it
        inside = [r for r in _day_ranges(plain) if r[0] < days[0].start() < r[1]]
        if days and (unread or _BUT_FOR.search(said)):
            return replace(anywhen, unread=True)
        if len(days) == 1 and not spans_ and not inside:
            left, right = plain[: days[0].start()][-60:], plain[days[0].end() :]
            on_it = _ON_THE_DAY.search(left) and not _AND_ON.match(right)
            if m := None if spans else _SOME_OF_IT.search(left):
                some = m[1].casefold()
            on_it = on_it or _BOUND.search(left) or _EXAMINED.search(left)
            if _OF_A_SPAN.search(left) or not (some or on_it):
                return replace(anywhen, unread=True)
        if len(days) == 1 and inside and not spans_:
            named = [inside[0][2], inside[0][3]]
        one_range = len(days) == 2 and any(
            r[0] <= days[0].start() and days[1].end() <= r[1] for r in _day_ranges(plain)
        )
        if (one_range or inside) and any(_ROUGHLY.search(plain[: d.start()]) for d in days):
            return replace(anywhen, unread=True)  # "between about March 5 and March 15"
        if any(
            _EXAMINED.search(plain[max(0, d.start() - 60) : d.start()])
            or _EXAMINED.match(plain[d.end() :])
            for d in days
        ):
            return anywhen
        if not spans_ and (
            _NEXT.search(plain) or not one_range and any(
                # "five calls, two days; four on 21 June, one on 22 June": the days it names
                not (m[1] and m[2] == "days" and _number(m[1]) == len({*named}))
                for m in _SPAN.finditer(_ON_DAYS.sub(" ", said))
            )
        ):  # fmt: skip
            # "in the days around March 10": how many days, no word says
            unread = any(
                _DAYS_BY.search(plain[: d.start()]) or _BY_DAYS.match(plain[d.end() :])
                for d in days
            )
            return replace(anywhen, unread=unread)
        ends_ = [
            [(d.year if d.year > claim_periods.NO_YEAR else 0, d.month, d.day) for d in x]
            for x in spans_
        ]
        first, last = ends_[0] if ends_ else (min(named), max(named))
        past = False
        if not ends_ and len(named) == 1 and (m := _BOUND.search(plain[: days[0].start()])):
            early = re.match(r"(?:before|until|till|by|prior|through)", m[0], re.I)
            first, last = ((0, 0, 0), last) if early else (first, (9999, 12, 31))
            past = bool(re.match(r"(?:before|after|until|till|prior|following)\b", m[0], re.I))
        if not ends_ and (
            not first[0] and first != (0, 0, 0) or not last[0]
        ):  # a day with no year bounds nothing
            if first[1:] != last[1:] or len(named) > 1:
                return replace(anywhen, unread=one_range)
        night = timedelta(hours=7 if re.search(r"\b(?:over)?night\b", said, re.I) else 0)
        own_zones, no_year = _named_zones(plain), not first[0]

        def there(
            r: Any, zones: Iterable[tzinfo], first: tuple[int, ...], last: tuple[int, ...], off: int
        ) -> bool:
            for z in zones:
                t = r.ts.astimezone(z)
                if not any(
                    first[no_year:] <= (u.year, u.month, u.day)[no_year:] <= last[no_year:]
                    for u in (t, t - night)
                ):
                    continue
                if (
                    edge
                    and not spans
                    and not claim_times.within(edge, _minute_of(t), _minutes(hours[0]))
                ):
                    continue
                if spans and len({c[2:] for c in spans}) == 1:
                    if not _inside(int(_minute_of(t)), spans[0][2] - off, spans[0][3] + off):
                        continue
                elif not spans and len(part) == 1:
                    if not _inside(t.hour + t.minute / 60, *_HOURS[min(part)]):
                        continue
                return True
            return False

        def over(first: Any, last: Any, off: int = 2) -> claim_counts.Period:
            def holds(r: Any) -> bool | None:
                if r.ts is None or some and not _some_of_it(some, claim_said.Said(self).sent(r)):
                    return None
                if zones := [z for z in (self.search.zone(r.device_id), *own_zones) if z]:
                    return there(r, zones, first, last, off)
                # on a phone of unknown zone: in none, in every, or in some of them
                so = {there(r, [z], first, last, off) for z in claim_days.US_ZONES}
                return so.pop() if len(so) == 1 else None

            ends = [_real_day(*d) for d in (first, last)]
            return claim_counts.Period(holds, True, ends[0], ends[1], loose)

        in_one = len(days) == 1 < len(named)  # "March 15 and 29"
        alone = {_real_day(*n) for n in named} if in_one or len(named) == len(days) else set()
        if any(r[0] <= d.start() < r[1] for r in _day_ranges(plain) for d in days):
            alone = set()
        listed = tuple(sorted(d for d in alone if d)) if None not in alone else ()
        listed = listed if len(listed) > 1 else ()
        # "on March 15 and March 29": those days, and none between
        one_by_one = (
            days
            and _ONE_BY_ONE.search(plain[: days[0].start()])
            and all(
                _NEXT_ONE.fullmatch(plain[x.end() : y.start()]) for x, y in itertools.pairwise(days)
            )
        )
        if listed and one_by_one and not ends_:
            each = [over((d.year, d.month, d.day), (d.year, d.month, d.day)) for d in listed]

            def on_one(r: Any) -> bool | None:
                so = [x.holds(r) for x in each]
                return True if True in so else None if None in so else False

            return claim_counts.Period(on_one, True, listed[0], listed[-1], loose, listed=listed)
        also = [over(*x) for x in ends_[1:]]
        day = _real_day(*(first if last[0] == 9999 else last))
        if (
            past and day and (first[0] == 0) != (last[0] == 9999)
        ):  # "after March 1" may or may not be on that day too
            out = day + timedelta(days=1 if last[0] == 9999 else -1)
            out_ = out.year, out.month, out.day
            also.append(over(out_, last) if last[0] == 9999 else over(first, out_))
        if spans:  # what stands a minute beyond the hours it names may be counted or not
            also.append(over(first, last, 0))
        if (
            (x, y) != (a, b) and (x, y) != (lo, hi) and _LOG_SAYS.search(said)
        ):  # "the phone holds four messages", of any day
            also.append(claim_counts.Period(lambda r: None if r.ts is None else True))
        return replace(over(first, last), also=tuple(also), vague=vague, listed=listed)

    @staticmethod
    def _told_day(plain: str, d: re.Match[str]) -> bool:
        """Whether a day is one that a message is said to name, and none that is counted over."""
        if any(r[0] <= d.start() < r[1] for r in _day_ranges(plain)):
            return False
        places = [m.start() for m in _DAY.finditer(plain)]
        return claim_times.is_told(plain, d.start(), d.end(), places)

    @staticmethod
    def _says_an_hour(said: str) -> bool:
        """Whether words for a period may speak of hours that no clock time gives; the length of a
        call is none."""
        for d in reversed(list(_DAY.finditer(said))):  # "since March 1, 2026" names a day
            m = _BOUND.search(said[: d.start()])
            if m and not _SOME_TIME.search(said[: m.start()]):
                said = said[: m.start()].ljust(d.start()) + said[d.start() :]
        text = _LENGTH.sub(" ", claim_periods.unloosed(_undated(said)))
        text = _NO_TIME.sub(" ", re.sub(r"\band a half (?:hour|minute|second)s?\b", " ", text))
        return bool(_HOUR_WORD.search(text))

    def _moments(
        self, ids: Iterable[str], zone: ZoneInfo | None, claim: str
    ) -> list[tuple[datetime, bool]]:
        """The local start (and a call's end) of each record, and whether its zone is known."""
        out = []
        named = _named_zones(_QUOTED.sub(" ", claim))
        for i in ids:
            r = self.search.row(i)
            if r is None or r.ts is None:
                continue
            own = zone or self.search.zone(r.device_id)
            long = r.duration_s or 0
            if not 0 <= long < 10**6:  # no length of a call: a file can hold any number
                long = 0
            for t in {r.ts, r.ts + timedelta(seconds=long)}:
                # the claim's times may be in any zone it names, and one time in two of them:
                # "4:09 p.m. Eastern (1:09 p.m. Pacific)"
                out += [(t.astimezone(z), True) for z in (own, *named) if z]
                if not own and not named:
                    out += [(t.astimezone(ZoneInfo(x)), False) for x in _EASTERN_TO_PACIFIC]
        return out

    def _told(self, p: Part) -> claim_days.Told:
        """The days and the minutes of the day that the words of the messages a part cites name
        themselves: "sunday 9pm" in a message of Friday, March 20 is March 22 and 21:00."""
        said = []
        for c in p.records:
            if (r := self.search.row(c.id)) and r.group:
                zone = self.search.zone(r.device_id)
                said.append((r.text, r.ts.astimezone(zone) if r.ts and zone else None))
        out = claim_days.told(said)
        for c in p.records:  # with no zone known, a day that is one in every US zone still counts
            r = self.search.row(c.id)
            if r and r.group and r.ts and not self.search.zone(r.device_id):
                sent = [r.ts.astimezone(z) for z in claim_days.US_ZONES]
                if len({x.date() for x in sent}) == 1:
                    more = claim_days.told([(r.text, sent[0])])
                    out.days.update(more.days)
                    out.past.update(more.past)
        return out

    @staticmethod
    def _days(  # `said`: where the claim says what somebody told somebody
        words: str,
        moments: list[tuple[datetime, bool]],
        asked: str,
        at: int,
        ranges: list[_DayRange],
        told: claim_days.Told,
        claim: str,
        said: claim_who.Spans,
    ) -> list[str]:
        out = []
        own = [(t.year, t.month, t.day) for t, _ in moments]
        # a day within what somebody told is one the message names, any other is its record's
        places = [m.start() for rx in (_DAY, _WEEKDAY) for m in rx.finditer(claim)]

        own_at = [x for x in places if not claim_times.is_told(claim, x, x, places)]

        def may_be(m: re.Match[str]) -> list[tuple[int, int, int]]:
            a, b = at + m.start(), at + m.end()
            thing = told.days and _A_THING_ON.search(claim[:a])
            # "about the lamp on March 4" says when it was sent, unless it has said so before
            if thing and (any(x < a for x in own_at) or _HAS_A_DAY.search(thing[0])):
                return [*told.near(False)]
            if not claim_times.is_told(claim, a, b, places, _times_in(claim)):
                # "texts QUILL, needs the van Saturday", and not "asking her to call on Saturday"
                tells = any(x <= a < y and not claim.startswith("to ", x) for x, y in said)
                # "16 February, 09:30: to borrow the van Saturday": a note that gives its record's
                # day first, and what the message says after a mark
                sent = told.days and any(
                    (d := _date(x, None)) and d[1:] in {o[1:] for o in own}
                    and _MESSAGE_SAYS.search(claim[x.end() : a])
                    for x in _DAY.finditer(claim[:a])
                )  # fmt: skip
                return [*told.days, *own] if sent else [*told.near(False), *own] if tells else own
            named = told.near(bool(_HAD.search(claim[max(0, a - 80) : a])))
            # "asked to meet on March 7": the day the message names, never that of its sending
            sure = told.days and (
                _TO_DO_ON.search(claim[:a])
                or any(x < a for x in own_at)
                and (_TO_DO.search(claim[:a]) or any(x <= a < y for x, y in said))
            )
            return [*named] if sure else [*named, *own]

        for m in _WEEKDAY.finditer(words):
            # "on Tuesday at 7 p.m.", an hour the message names and it was not sent at: its day
            then = re.match(r" at ", words[m.end() :]) and _CLOCK.match(words, m.end() + 4)
            hours = _minutes(then) & told.minutes if then else set()
            if hours and told.days and not any(
                abs(_minute_of(t) - h) <= 15 for t, _ in moments for h in hours
            ):  # fmt: skip
                if not any(_WEEKDAYS[date(*d).weekday()] == m[1].lower() for d in told.near(False)):
                    out.append(f"the message it cites names another day than {m[1]}")
                continue
            if _DATES.search(claim[: at + m.start()]) or _DAY.match(words, m.end() + 2):
                dated = may_be(m)
            elif told.days:  # "was coming Tuesday": not plainly when it was sent
                dated = [*told.near(False), *own]
            else:
                continue
            beside = (
                _DAY.match(words, m.end() + 2) if words[m.end() : m.end() + 2] == ", " else None
            )
            if beside and (named := _date(beside, None)):  # the calendar settles a date
                years = [named[0]] if named[0] else [d[0] for d in dated]
                real = [x for y in years if (x := _real_day(y, *named[1:]))]
                if real and all(_WEEKDAYS[x.weekday()] != m[1].lower() for x in real):
                    out.append(f"{beside[0]} was not a {m[1]}")
                continue
            if not any(_WEEKDAYS[date(*d).weekday()] == m[1].lower() for d in dated):
                out.append(f"no record it rests on is of a {m[1]}")
        for m in _DAY.finditer(words):
            named = _date(m, None)
            if named is None:
                continue
            year, month, day = named
            if f"{year or ''}-{month:02}-{day:02}" in asked:
                continue
            span = next((r for r in ranges if r[0] <= at + m.start() < r[1]), None)
            if span:  # either end of a period: a record inside it is enough
                lo, hi = span[2][1:], span[3][1:]
                if any(_inside((t.month, t.day), lo, hi) for t, _ in moments):
                    continue
            if (month, day) in {x[1:] for x in told.days} and claim_times.says_so(
                claim, at + m.start()
            ):
                continue  # "both said it lapses 07/02"
            if (dated := may_be(m)) is not own:
                if any((mo, d) == (month, day) and year in (0, y) for y, mo, d in dated):
                    continue
                if not set(dated) & set(own):
                    out.append(f"the message it cites names another day than {m[0]}")
                    continue
            if edge := claim_times.bound(words[: m.start()]):
                side, open_, _ = edge
                gone = [((y or 0) - (year or y or 0), mo - month, d - day) for y, mo, d in own]
                zero = (0, 0, 0)
                if any(
                    x == zero and not open_ or (x < zero if side == "to" else x > zero)
                    for x in gone
                ):
                    continue
                out.append(f"no record it rests on is on that side of {m[0]}")
                continue
            # the night of March 4 runs into the morning of March 5
            late = timedelta(hours=6 if _NIGHT.search(words[: m.start()]) else 0)
            if not any(
                (u.month, u.day) == (month, day) and year in (0, u.year)
                for t, _ in moments
                for u in (t, t - late)
            ):
                out.append(f"no record it rests on is dated {m[0]}")
        return out

    @staticmethod
    def _clocks(
        claim: str,
        words: str,
        moments: list[tuple[datetime, bool]],
        asked: str,
        at: int,
        ranges: list[tuple[int, int, int, int]],
        told: set[int],
        held: list[int],
    ) -> list[str]:
        out = []
        plain = _blank(claim)
        places = [m.start() for m in _CLOCK.finditer(_undated(plain))]
        for m in _CLOCK.finditer(_undated(words)):
            wanted = _minutes(m)
            # "2:03" may be a call's length, and "1:00 p.m." is none
            if not m[3] and _RAN_APART.match(words, m.start()):
                continue  # "00:36 later": see `_spans`
            if held and not m[3] and (ran := _RAN.match(words, m.start())):
                a, b, c = (int(x) if x else None for x in ran.groups())
                length = a * 60 + b if c is None else a * 3600 + b * 60 + c
                if any(abs(h - length) <= 2 for h in held):
                    continue
                if _LASTED.search(words[: m.start()]) or not wanted:
                    out.append(f"no call it rests on lasted {ran[0]}")
                    continue
            if not wanted:
                continue
            if wanted & told and (
                not _AT_THAT_TIME.search(plain[: at + m.start()])
                or claim_times.says_so(plain, at + m.start())
                or claim_times.is_told(
                    plain, at + m.start(), at + m.end(), places, _times_in(plain)
                )
            ):
                continue  # "set for 1pm to 3pm": an hour that the message speaks of
            if wanted & told and len(moments) == 1 and moments[0][1]:  # one message, sent at one
                sent = _minute_of(moments[0][0])
                rest = [w for o in _CLOCK.finditer(_undated(plain)) if o.start() != at + m.start()
                        for w in _minutes(o)]  # fmt: skip
                if any(abs(sent - w) <= 2 for w in rest):
                    continue
            if not any(known for _, known in moments):
                if not re.search(r"\b(UTC|GMT)\b", claim):
                    out.append(
                        f"{m[0]} needs the phone's time zone, which is not known: confirm or open"
                    )
                continue
            hour, minute = divmod(min(wanted), 60)
            if any(f"{w // 60:02}:{w % 60:02}" in asked for w in wanted):
                continue
            label = _LABEL.match(words, m.end())  # a time in another zone than the claim says
            here = _named_zones(label[1])[0] if label else claim_days.zone_of(
                plain, at + m.end(), [c.end() for c in _CLOCK.finditer(_undated(plain))],
            )  # fmt: skip
            times = [
                _minute_of(t.astimezone(here) if here else t)
                for t, known in moments
                if known or here
            ]
            span = next((r for r in ranges if r[0] <= at + m.start() < r[1]), None)
            if span and any(_inside(t, span[2], span[3]) for t in times) or not times:
                continue
            if (edge := claim_times.bound(words[: m.start()])) and any(
                claim_times.within(edge, t, wanted) for t in times
            ):
                continue
            if edge:
                out.append(f"no record it rests on is on that side of {m[0]}")
                continue
            near = claim[max(0, at + m.start() - 30) : at + m.end() + 6]
            hedged, exact = _HEDGED.search(near), ":" in m[0] or bool(m[6])
            slack = 15 if _LOOSELY.search(near) or not exact else 2
            if hedged and slack == 2:
                slack = 10 if minute % 5 == 0 else 5
            if min(abs(t - w) for w in wanted for t in times) > slack:
                out.append(f"no record it rests on is within {slack} minutes of {m[0]}")
        return out

    def _left_out(self, claim: str, p: Part, rows: list[Any]) -> list[Any]:
        """The calls that a part's searches leave out by their length, or by a person the claim
        does not name: "no call on the phone" speaks of those too."""
        named = {n for _, _, n in self.search.named_in(_flat(claim))}
        sides = [set().union(*self.calls.counter.sides(r)[:3]) & named for r in rows]
        with_ = set.intersection(*sides) if sides else set()
        out = []
        for s in (s for s in p.searches if s.search == "calls"):
            hides = ("with", "from", "to", "min_seconds", "max_seconds")
            wide = {k: v for k, v in s.filters.items() if k not in hides}
            for r in filter(None, map(self.search.row, self.search.run("calls", wide).ids)):
                if with_ <= set().union(*self.calls.counter.sides(r)[:3]):
                    out.append(r)
        return out

    def _sum(self, rows: Iterable[Any]) -> int:
        """The seconds that some calls ran together, a copy on another phone counted once."""
        calls = self.search.joined(r for r in rows if not r.group)
        return sum(max(r.duration_s or 0 for r in g) for g in calls)

    def _sums(self, claim: str, p: Part, at: int, cited: list[Any], found: list[Any]) -> list[int]:
        """What the calls a total speaks of add up to: every call of the claim's own days and
        people, or those cited when they are as many as the claim counts."""
        flat = claim_counts.unnamed(_flat(claim), self.search.without_names(_flat(claim)))
        every = claim_counts.all_calls(
            self.counter, claim, flat, at, (*cited, *found), lambda a, b: self._period(claim, a, b),
            [(s.search == "messages", s.filters) for s in p.searches
             if s.search in ("messages", "calls")],
            self.calls.plain,
        )  # fmt: skip
        many = {c.n for c in claim_counts.counts(claim, flat) if not c.bound and not c.days}
        mine = self.search.joined(r for r in cited if not r.group)
        if len(mine) in many or not found and every is None:
            return [self._sum(cited), *map(self._sum, every or ())]
        return [*map(self._sum, every)] if every is not None else [self._sum(found)]

    def _spans(self, claim: str, p: Part, beside: Iterable[str]) -> list[str]:
        """The minutes a part names: a call's length against the lengths of the calls it cites, the
        time between two records against the times between those cited."""
        blank, at = _flat(p.words), max(0, claim.find(p.words))
        cited = [r for c in p.records if (r := self.search.row(c.id))]
        found = [r for s in p.searches if s.search == "calls"
                 for i in self.search.run(s.search, s.filters).ids
                 if (r := self.search.row(i))]  # fmt: skip
        others = [r for i in beside if (r := self.search.row(i))]
        gaps, whole = [g for g in _gaps(cited, cited) if g > 5], len({r.id for r in cited}) > 2
        if whole:  # "three calls within ten minutes" speaks of the first and the last of them
            ts = [r.ts for r in cited if r.ts]
            whole_gap = [(max(ts) - min(ts)).total_seconds()] if ts else []
        gaps += _gaps(cited, others)
        near = self._near(claim, p, cited)
        out = [y for f in (claim_times.unequal, claim_times.out_of_turn) if (y := f(blank, cited))]
        for m in _RAN_APART.finditer(_blank(p.words)):  # minutes and seconds, or hours and minutes
            n = int(m[1]) * 60 + int(m[2])
            if not any(abs(g - n) <= 5 or abs(g - n * 60) <= 90 for g in _gaps(cited, others)):
                out.append(f"no two records it rests on stand {m[0]}")
        # "about an hour ago" in a message's own words
        told = {x.seconds for r in cited if r.group for x in claim_times.amounts(r.text)}
        used = {y.at: y.use for y in claim_times.amounts(_blank(claim))}
        hours = [(c.at, c.end) for c in claim_days.word_clocks(_blank(claim))]
        of_call = ""  # "texted her, and called her for 20 seconds": the length is the call's
        if len({bool(r.group) for r in cited}) > 1:
            of_call = of_calls_alone(self._told_blank(claim, p, cited))
        for x in claim_times.amounts(blank):
            if not x.use or used.get(at + x.at) == "length":
                # "a call | of two minutes", cut in two: the claim says what it is
                x = replace(x, use=used.get(at + x.at, x.use))
            if (
                x.beyond
                or x.seconds in told
                or any(a <= at + x.at < b for a, b in hours)  # "two minutes before eight"
                or not (_CALL_RAN.search(blank[: x.at]) or of_call[x.at : x.end].strip())
                and claim_times.is_told(claim_agrees.stops(claim), at + x.at, at + x.end, ())
            ):
                continue  # "an hour after the theft", "that he would be ten minutes late"
            rows = (found or cited) if x.none or x.longest else near(x.at) or found
            if claim_times.in_turn(blank, x):
                continue
            if x.longest and p.finding == "shown":
                if why := self.end_undated(claim, p, x.longest, rows or cited):
                    out.append(why)
                    continue
            if x.none or (x.longest and not found):  # of all those of its days, not those cited
                more = {o.id: o for o in (*rows, *self.search.between_all(rows))}
                more |= {o.id: o for o in self._left_out(claim, p, rows)} if x.none else {}
                rows = [o for o in more.values() if self._in_period(claim, o, at, at) is not False]
            held = [float(r.duration_s) for r in rows if r.duration_s is not None]
            if claim_times.is_sum(blank, x) and any(not r.group for r in (*cited, *found)):
                sums = self._sums(claim, p, at + x.at, cited, found)
                if not any(claim_times.fits_sum(x, h) for h in sums if h):
                    out.append(
                        f"the calls it rests on do not add up to {x.said}: a sum is of every call"
                        " between the people and in the days the claim names"
                    )
                continue
            if x.use != "gap" and of_each(blank, x.at):
                held = [float(r.duration_s or 0) for r in cited if not r.group]
                if len(held) > 1 and not all(claim_times.fits_length(x, [h]) for h in held):
                    out.append(f"not every call it cites lasted {x.said}")
                    continue
            slow = claim_named.slow_answer(self, blank, x, cited, others)
            if slow is not None:
                out += [slow] if slow else []
                continue
            calls = any(not r.group for r in (*cited, *found))
            if x.use == "difference":
                long = [r.duration_s for r in (*cited, *others) if r.duration_s is not None]
                apart = [abs(a - b) for a in long for b in long]
                if not (
                    claim_times.fits_length(x, apart)
                    or any(abs(d - x.seconds) <= x.slack for d in apart)
                ):
                    out.append(f"no two calls it cites differ by {x.said}")
                continue
            if whole and x.use == "gap" and not x.apart and not x.side:
                x = replace(x, side="most")  # "three calls over a 20-minute period"
            in_pairs = whole and _BY_TURNS.search(_blank(claim)[: at + x.at])
            spans = whole_gap if whole and x.side == "most" and not x.apart else gaps
            if in_pairs and x.side == "most" and _pairs_fit(x, cited):
                continue
            if x.use == "gap" or not calls:
                back = any(
                    m.start() <= at + x.at < m.end() for m in CAME_BACK.finditer(_blank(claim))
                )
                if not (x.apart or x.side == "most" or calls or back):
                    continue  # minutes that a message is about
                if spans and not claim_times.fits_gap(x, spans):
                    out.append(f"no two records it cites stand {x.said!r} apart")
                elif not spans and x.apart:
                    out.append(f"{x.said!r} stands between two records: cite both")
            elif not (held and claim_times.fits_length(x, held)):
                if x.use == "length" or not claim_times.fits_gap(x, spans):
                    if held:
                        out.append(f"no call it rests on lasted {x.said}")
        return out
