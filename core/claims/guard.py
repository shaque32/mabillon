"""Proposed claims that do not say on their own which record they mean wait for the expert.

Claim proposal splits a paragraph into claims, and a split can leave a claim that only its
paragraph explains: "FERRO's text to HALLORAN was sent on March 13, 2026", "the message described
in paragraph 4", "row 5 of Table 1", "later that night". Read alone it does not say which record
it is about, and code or a reader can test it against the wrong one. The claim extraction checks
found 24-34% of proposals like that on 2026-12-15 and 10-11% on 2026-12-24.

"Accept all" leaves such a proposal waiting, and the expert accepts, edits or removes it on its
own. Two rules, both on closed lists of words:

- `points_elsewhere`, for a claim of any type: its words point to something it does not hold.
- `names_no_record`, for a claim about a message, a call or another record: it has no quote, file
  name, or date with a clock time, telephone number or account to pick the record out.

Claims the expert writes are not touched. This module only reads text; it never changes a claim,
its type or a verdict.
"""

from __future__ import annotations

import re
from collections.abc import Callable

from core.contracts import ClaimType

# 1.1.0: dates and labels are not anchors (Claude review on #301). 1.2.0 (re-test of 2026-12-24):
# every claim type; words that point outside the claim; a clock time, telephone number or account
# names a record only with a date beside it, since each stands in many records.
GUARD_VERSION = "1.2.0"

ONE_BY_ONE_TYPES = frozenset({ClaimType.COMMUNICATION, ClaimType.TIMING})
_SETS = frozenset({ClaimType.COUNT, ClaimType.ABSENCE})

# what a claim can name its record by
_QUOTE = re.compile(r"[\"“”]([^\"“”]{2,})[\"“”]")
_CLOCK = re.compile(
    r"\b\d{1,2}:\d{2}\b"  # 9:05, 14:05
    r"|\b\d{1,2}\s*(?:a\.?\s?m\.?|p\.?\s?m\.?)(?![a-z])"  # 9 p.m., 10 a. m.
    r"|\b\d{4}\s*(?:hours|hrs|h)\b|\b\d{1,2}h\d{2}\b",  # 1405 hours, 14h05
    re.IGNORECASE,
)
_PHONE_RUN = re.compile(r"\+?\d[\d\s().-]{5,}\d")
_DATE = re.compile(
    r"\d{4}[-./ ]\d{1,2}[-./ ]\d{1,2}|\d{1,2}[-./ ]\d{1,2}[-./ ]\d{2,4}|\d{4}-?\d{4}"
)
_ACCOUNT = re.compile(r"@\w+|\b[\w.+-]+@[\w-]+(?:\.\w+)+|\b\w*_\w+\b")
_FILE = re.compile(
    r"\b[\w-]+\.(?:jpe?g|png|heic|heif|gif|mp4|mov|webp|pdf|docx?|txt|opus|m4a|mp3|aac|amr|wav|3gp)\b",
    re.IGNORECASE,
)


_MONTH = (
    r"(?:january|february|march|april|may|june|july|august|september|october|november|december"
    r"|(?:jan|feb|mar|apr|jun|jul|aug|sept?|oct|nov|dec)\.?)"
)
# a calendar date of the claim's own, in words or digits ("March 13", "13 March", "3/19/26")
_DAY = re.compile(
    rf"\b{_MONTH}\s+\d{{1,2}}\b|\b\d{{1,2}}(?:st|nd|rd|th)?\s+{_MONTH}(?![\w])"
    r"|\b\d{4}[-./]\d{1,2}[-./]\d{1,2}\b"  # never "2130-2245 hours"
    r"|(?<!\+)\b\d{1,2}[-./ ]\d{1,2}[-./ ]\d{2,4}\b(?![-. ]\d{3})",  # never "+44 20 7946 0958"
    re.IGNORECASE,
)

# What a phone's records hold: the kinds of record, and the acts that make one.
RECORD_WORDS = frozenset(
    "message messages text texts sms mms rcs imessage imessages call calls voicemail voicemails "
    "reply replies response responses conversation conversations chat chats thread threads "
    "exchange exchanges email emails e-mail e-mails post posts story stories video videos photo "
    "photos photograph photographs picture pictures image images screenshot screenshots file files "
    "attachment attachments recording recordings note notes search searches entry entries record "
    "records contact contacts unlock unlocks notification notifications reaction reactions link "
    "links log logs history metadata timestamp timestamps times event events contacted "
    "texted texting messaged messaging called calling phoned dialed dialled wrote written replied "
    "answered sent received posted emailed forwarded uploaded communicated communications logged "
    "recorded whatsapp signal telegram instagram snapchat facebook messenger wickr wechat viber "
    "threema kik discord facetime skype tiktok".split()
)
# One message, call or other record a claim turns on, whatever the claim's type.
_ONE_RECORD = re.compile(
    r"\b(?:messages?|texts?|imessages?|calls?|repl(?:y|ies)|voicemails?|e-?mails?|photographs?"
    r"|photos?|pictures?|conversations?|exchanges?|texted|called|phoned|messaged)\b",
    re.IGNORECASE,
)

_THING = (
    r"(?:messages?|texts?|calls?|repl(?:y|ies)|exchanges?|conversations?|chats?|posts?|e-?mails?"
    r"|voicemails?|photographs?|photos?|pictures?|images?|videos?|records?|entries|entry|numbers?"
    r"|accounts?|phones?|telephones?|devices?|address|locations?|requests?|statements?)"
)
_SPAN_OF_TIME = (
    r"(?:nights?|evenings?|mornings?|afternoons?|days?|weeks?|weekends?|months?|periods?|times?"
    r"|windows?|dates?|hours?|years?)"
)
# words that name a place in the document instead of a record
_IN_DOCUMENT = re.compile(
    r"\b(?:described|quoted|mentioned|listed|discussed|reported|shown|noted|referenced|referred\s+to"
    r"|identified|set\s+out|summarized)\s+(?:in\s+(?:(?:this|the)\s+(?:report|affidavit|document)"
    r"|paragraphs?|table|finding|section|exhibit)|above|below|earlier|previously)\b(?:\s+\d+)?"
    r"|\b(?:in|see|of|from)\s+(?:paragraphs?|findings?|sections?)\s+\d+",
    re.IGNORECASE,
)
_ROW = re.compile(
    r"\b(?:rows?\s+\d+(?:\s+(?:and|through|to)\s+\d+)?(?:\s+of\s+table\s+\d+)?"
    r"|table\s+\d+(?:,?\s+rows?\s+\d+)?|(?:the\s+table|table\s+\w+)(?=\s+(?:lists|sets\s+out)\b))\b",
    re.IGNORECASE,
)
# "in that exchange", "those calls", "the same records", "the two numbers"
_THAT_ONE = re.compile(
    r"\b(?:this|that|these|those|the\s+same)\s+"
    r"(?:(?!(?:the|an?|his|her|its|their|no|all|each|any|every|during|on|in|at|from|by|to)\b|[\w-]+s\s)[\w-]+\s+)"
    rf"{{0,2}}?{_THING}\b",
    re.IGNORECASE,
)
_THE_TWO = re.compile(
    rf"\b(?:the\s+two|both|the\s+other)\s+(?:{_THING}|men|women|parties|people|persons)\b",
    re.IGNORECASE,
)
_THAT_SETTING = re.compile(
    r"\b(?:in|during)\s+(?:this|that|the\s+same)\s+(?:context|exchange|conversation|chat|call"
    r"|message|text)\b",
    re.IGNORECASE,
)
# a time counted from one the claim does not give
_THAT_TIME = re.compile(
    rf"\b(?:later|earlier)\s+(?:that|the\s+same)\s+{_SPAN_OF_TIME}"
    rf"|\b(?:that|this|the\s+same|the\s+next|the\s+following|the\s+previous|the\s+prior)\s+"
    rf"(?:work\s+)?{_SPAN_OF_TIME}\b"
    rf"|\b(?:\w+\s+)?{_SPAN_OF_TIME}\s+(?:later|earlier)\b"
    r"|\bthe\s+period\s+described\b",
    re.IGNORECASE,
)
_OTHER = re.compile(r"\b(?:no|any)\s+other\s+[\w-]+(?:\s+[\w-]+)?", re.IGNORECASE)
_THAN = re.compile(r"\b(?:than|besides|except)\b", re.IGNORECASE)
_ASIDE = re.compile(r"\([^()]*[^()\d\s+.-][^()]*\)")  # an aside, never an area code


def _labels_only(s: str) -> bool:
    """A document's own label, not a record's words: no lower-case letter ("TARGET PHONE",
    TARGET_PHONE, "SUBJECT-1")."""
    return not any(ch.islower() for ch in s)


def _quote(text: str) -> bool:
    return any(not _labels_only(m.group(1)) for m in _QUOTE.finditer(text))


def _phone(text: str) -> bool:
    """A telephone number: 7, 10 or 11 digits, or 8 or more after a plus sign; never a date
    written with digits only (2026-03-13, 13.03.2026, 03 13 2026)."""
    for m in _PHONE_RUN.finditer(text):
        run = m.group(0)
        digits = re.sub(r"\D", "", run)
        if run.startswith("+") and len(digits) >= 8:
            return True
        if _DATE.fullmatch(run.strip()):
            continue
        if len(digits) in (7, 10, 11):
            return True
    return False


def _account(text: str) -> bool:
    return any(not _labels_only(m.group(0)) for m in _ACCOUNT.finditer(text))


def _found(rx: re.Pattern[str]) -> Callable[[str], bool]:
    return lambda text: rx.search(text) is not None


_clock = _found(_CLOCK)
_file = _found(_FILE)


def _dated(text: str) -> bool:
    return _DAY.search(_unquoted(text)) is not None


def _unquoted(text: str) -> str:
    """The claim without its quoted words; a label in quote marks stays."""
    return _QUOTE.sub(lambda m: m.group(1) if _labels_only(m.group(1)) else ' "" ', text)


def points_elsewhere(text: str) -> list[str]:
    """The claim's words that point to something it does not hold: a place in the document ("the
    message described in paragraph 4", "row 5 of Table 1"), a record or number named before it
    ("those calls", "the two numbers"), or a time counted from one it does not give ("later that
    evening", with no date). An aside in brackets is not read: the claim stands without it."""
    bare = _ASIDE.sub(" ", _unquoted(text))
    dated, clock = _dated(text), _clock(text)
    out = [m.group(0) for m in _IN_DOCUMENT.finditer(bare)]
    out += [m.group(0) for m in _THAT_SETTING.finditer(bare)]
    if not (dated and clock):
        out += [m.group(0) for m in _ROW.finditer(bare)]
    if len(_PHONE_RUN.findall(bare)) < 2:  # "the two numbers", with both of them given
        out += [m.group(0) for m in _THE_TWO.finditer(bare)]
    if not (dated and (clock or _quote(text))):
        out += [m.group(0) for m in _THAT_ONE.finditer(bare)]
    if not dated and not _quote(text):
        out += [m.group(0) for m in _THAT_TIME.finditer(bare)]
    if (m := _OTHER.search(bare)) and not _THAN.search(bare):
        out.append(m.group(0))
    return list(dict.fromkeys(" ".join(o.split()) for o in out))


def names_no_record(text: str, claim_type: ClaimType | str) -> bool:
    """True for a claim about one message, call or other record with nothing to say which. A
    communication or timing claim is always about one, and names it with a quote, a file name, or
    a date with a clock time, a telephone number or an account beside it. A claim about what a
    message meant, or another claim that mentions one, needs a date, a clock time, a file name or
    three quoted words. A count or an absence is about a set of records, never one."""
    kind = ClaimType(claim_type)
    if kind in _SETS or _file(text):
        return False
    if kind in ONE_BY_ONE_TYPES:
        return not (
            _quote(text) or _dated(text) and (_clock(text) or _phone(text) or _account(text))
        )
    if kind is not ClaimType.CONTENT_MEANING and not _ONE_RECORD.search(_unquoted(text)):
        return False
    words = any(len(m.group(1).split()) >= 3 for m in _QUOTE.finditer(text))
    return not (words or _dated(text) or _clock(text))


def waits(text: str, claim_type: ClaimType | str) -> bool:
    """True for a proposed claim that does not say on its own which record it means."""
    return names_no_record(text, claim_type) or bool(points_elsewhere(text))
