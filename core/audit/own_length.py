"""Whether a length a claim writes is the length of the call its checks test.

"Item 1 called X, which rang for two minutes", "and nobody spoke for two minutes", "a typical call
lasted two minutes": each writes two minutes, and none says that the call lasted two minutes. Read
as the call's length, they contradict a call that rang and was never answered. So, as for a date
(`own_date.py`), a length is read from the allowed side: only in a few whole shapes, and only when
the sentence ends there or goes on with the parties, the time or the app.

- "called Y for", "called Y and spoke for", "called Y, and they spoke for"
- "spoke with Y for", "stayed on the line for"
- "the call lasted", "it lasted", "placed a call to Y that lasted", "a call to Y lasting"
- "a call of"
- "had a two minute call with Y"
- "its duration was"

Any other shape leaves the length unread: no check tests it and the claim stays Unproven.
"""

from __future__ import annotations

import re

# the plain words that may stand among the parties, their numbers, the app, the date and the time
_SMALL = frozenset(
    """
    the his her their its a an to from by with between and on at of via over using in as
    number numbers account accounts party displayed saved user contact phone telephone cell
    cellphone mobile workplace line id him them back directly about approximately around morning
    afternoon evening night day same noon midnight local time app application incoming outgoing
    video voice audio call am pm a.m p.m two both
    """.split()
)
_WORD_RE = re.compile(r"[^\s,;()\"\u201c\u201d]+")
_FOR_RE = re.compile(r"\bfor\s*$", re.IGNORECASE)
_CALLED_RE = re.compile(r"\b(?:called|phoned|telephoned|dialed|answered)$", re.IGNORECASE)
_SPOKE_RE = re.compile(
    r"\b(?:spoke|talked|conversed|(?:stayed|remained|was|were)\s+(?:connected|on\s+the\s+(?:line|"
    r"phone|call)))$",
    re.IGNORECASE,
)
_WHO_SPOKE_RE = re.compile(
    r"\b(?:he|she|they|both|the\s+(?:two|parties))(?:\s+(?:both|then))?\s*$|\band\s*$",
    re.IGNORECASE,
)
_LASTED_RE = re.compile(
    r"\b(?:(?:(?:was\s+)?(?:connected|answered)\s+and\s+)?(?:lasted|lasting|ran|running|went\s+on|"
    r"continued)(?:\s+for)?|of)\s*$",
    re.IGNORECASE,
)
_WHICH_RE = re.compile(r"\b(?:and|that|which|it)\s*$", re.IGNORECASE)
_CALL_RE = re.compile(r"\b(?:call|conversation)$", re.IGNORECASE)
# what kind of call, and whose: never "earlier", "typical", "last" or "next"
_KIND_RE = re.compile(
    r"(?:\b(?:incoming|outgoing|inbound|outbound|phone|telephone|cell|cellular|video|voice|audio|"
    r"connected|answered|recorded|single|one|app|the|an?|that|this|their|his|her|back)|"
    r"(?<![\w'\u2019])(?-i:[A-Z])[\w-]*)\s*$",
    re.IGNORECASE,
)
# the act that has the call, a date ("the March 12, 2026 call"), or nothing before it
_HAS_THE_CALL_RE = re.compile(
    r"(?:^|\b(?:placed|made|received|answered|had|took|initiated|shared|held|records?|shows?|showed|"
    r"recorded|logged|was|were|and)|,|:|['\u2019]s?|\d)\s*$",
    re.IGNORECASE,
)
_HAD_A_RE = re.compile(
    r"(?:^|\b(?:placed|made|received|answered|had|took|initiated|shared|held|(?:were|was)\s+on)\s+)\s*"
    r"(?:the|an?|that|this|their|one)\s*$",
    re.IGNORECASE,
)
_CALL_NEXT_RE = re.compile(
    r"\s*(?:long\s+)?(?:(?:incoming|outgoing|phone|telephone|cell|video|voice|audio|connected|"
    r"answered|(?-i:[A-Z])[\w-]*)\s+){0,4}(?:call|conversation)\b",
    re.IGNORECASE,
)
_EACH_RE = re.compile(r",\s*each\s*$", re.IGNORECASE)
_LONG_RE = re.compile(r"\s*long\b", re.IGNORECASE)
# a stop that ends the sentence, and a semicolon; never the one of "p.m." or "No. 5"
_STOP_RE = re.compile(
    r"(?<!\b[a-z])(?<!\b[ap]\.m)(?<!\b(?:no|mr|ms|dr|st|jr|sr))(?<!\bmrs)[.!?](?=\s)|;",
    re.IGNORECASE,
)
_WITH_RE = re.compile(r"\s*(?:with|to|from|on|at|via|over|using|between)\b", re.IGNORECASE)
_ENDS_RE = re.compile(
    r"\s*(?:$|\.\s*$|,\s*(?!(?:and\s+)?(?:then|later|after|before|not|less|plus|counting|including|of|"
    r"in|over|until)\b))",
    re.IGNORECASE,
)
# "spoke for two minutes and hung up", "lasted two minutes and ended at 9 p.m.", "the two minute
# call to Y was answered": the end of the same call, and nothing after it
_THE_SAME_CALL_RE = re.compile(
    r"\s+(?:and\s+(?:then\s+)?(?:hung\s+up|ended(?:\s+at\s+(?:about\s+)?\d{1,2}(?::\d{2})?\s*"
    r"[ap]\.?m)?)|was\s+(?:answered|connected|completed))\s*\.?\s*$",
    re.IGNORECASE,
)
# "lasted two minutes in the evening of March 18"
_IN_THE_EVENING_RE = re.compile(
    r"\s+in\s+the\s+(?:(?:early|late)\s+)?(?:morning|afternoon|evening)(?P<of>\s+of\b)?",
    re.IGNORECASE,
)
# "lasted two minutes on March 18 and 10 on March 19": another call's
_AND_ANOTHER_RE = re.compile(r"\band\s+\d+\s+(?:on|in|to|with|for)\b", re.IGNORECASE)
_ITS_LENGTH_RE = re.compile(r"\bits\s+(?:duration|length)\s+was\s*$", re.IGNORECASE)
# after the length's comma: more time, or time that was no talking
_MORE_TIME_RE = re.compile(
    r"\b(?:seconds?|minutes?|hours?|hold|ringing|rang|unanswered|no\s+answer|without|waiting|"
    r"voicemail|voice\s+mail|again|each)\b",
    re.IGNORECASE,
)


def _of_the_parties(word: str) -> bool:
    w = word.strip(".:!?'\u2019-\u2013\u2014&*").replace("\u2019", "'")
    low = w.casefold().removesuffix("'s")
    return not w or low in _SMALL or w[0].isupper() or bool(re.search(r"[\d@_+]", w))


def _back(text: str) -> str:
    """The text without the words about the parties, the app and the time at its end."""
    end = 0
    for m in reversed(list(_WORD_RE.finditer(text))):
        near = text[max(0, m.end() - 40) : m.end()]
        if (
            not _of_the_parties(m.group(0))
            or _CALL_RE.search(near)
            or _CALLED_RE.search(near)
            or _SPOKE_RE.search(near)
        ):
            end = m.end()
            break
    return text[:end]


def _cut(text: str, end: re.Pattern[str]) -> str:
    """The text without every such word at its end."""
    while (m := end.search(text)) is not None and m.group(0):
        text = text[: m.start()].rstrip(" ,")
    return text


def _is_the_calls(clause: str) -> bool:
    """Whether the clause, up to the length, is one of the shapes at the top of this file."""
    if (m := _FOR_RE.search(clause)) is not None:
        said = _back(clause[: m.start()])
        if _CALLED_RE.search(said):
            return True
        if (spoke := _SPOKE_RE.search(said)) is None:
            return False
        before = _back(_cut(said[: spoke.start()].rstrip(" ,"), _WHO_SPOKE_RE))
        return not before or _CALLED_RE.search(before) is not None or _the_call(before)
    if (m := _LASTED_RE.search(clause) or _ITS_LENGTH_RE.search(clause)) is None:
        return False
    before = _cut(clause[: m.start()].rstrip(" ,"), _WHICH_RE)
    if not before:
        return True  # "It lasted two minutes."
    said = _back(before)
    return _the_call(said) or _CALLED_RE.search(said) is not None


def _the_call(said: str) -> bool:
    """Whether the words end with the claim's call: "placed a FaceTime call"."""
    if (m := _CALL_RE.search(said)) is None:
        return False
    before = said[: m.start()].rstrip(" ")
    while (kind := _KIND_RE.search(before)) is not None:
        before = before[: kind.start()].rstrip(" ")
    return _HAS_THE_CALL_RE.search(before) is not None


# whom a call or a talk was with, by name: "called DIAZ", "spoke to ORLOV", "the call with ORLOV"
_NAME = (
    r"(?-i:(?!(?:WhatsApp|Signal|Telegram|Viber|Skype|FaceTime|Instagram|Snapchat|Messenger|Facebook|"
    r"Wickr|Discord|Threema)\b)[A-Z][\w-]*(?:\s+[A-Z][\w-]*)*)"
)
_WITH_WHOM_RE = re.compile(
    rf"\b(?:called|phoned|telephoned|dialed)\s+(?:back\s+)?(?P<called>{_NAME}|[(+@\d])|"
    rf"\b(?:spoke|talked|conversed|calls?|conversation)\s+(?:(?:briefly|then)\s+)?(?:to|with|from)\s+"
    rf"(?P<spoke>{_NAME}|[(+@\d])|"
    # "called DIAZ and ORLOV spoke for"
    rf"(?:,|\b(?:and|then|while|but))\s+(?P<who>{_NAME}(?:\s+and\s+{_NAME})*)\s+(?:(?:then|briefly|both)\s+)?(?:spoke|talked|"
    r"conversed)\b",
    re.IGNORECASE,
)


def _with_another(head: str) -> str | None:
    """The one a later call or talk was with, when the claim's first was with somebody else:
    "called DIAZ and spoke to ORLOV for", "called DIAZ, and the call with ORLOV lasted"."""
    for m in list(_WITH_WHOM_RE.finditer(head))[1:]:
        name = m["called"] or m["spoke"] or m["who"]
        words = {w.casefold() for w in name.split() if w[0].isalpha()} - {"and"}
        known = words & set(re.findall(r"[\w-]+", head[: m.start()].casefold()))
        if words and (known != words if m["who"] else not known):
            return name
    return None


def another_length(head: str, rest: str) -> str | None:
    """The words that make the length after `head` and before `rest` one that code does not read
    as the call's, or None. `head` ends where the length and its own bound ("about", "more
    than") start."""
    begin = max((m.end() for m in _STOP_RE.finditer(head)), default=0)
    clause = head[begin:].strip()
    rest = _STOP_RE.split(rest, maxsplit=1)[0]
    if _HAD_A_RE.search(clause) and (call := _CALL_NEXT_RE.match(rest)):
        rest = rest[call.end() :]
    elif _EACH_RE.search(clause) and (long := _LONG_RE.match(rest)):
        rest = rest[long.end() :]
    elif not _is_the_calls(clause):
        return " ".join(clause.split()[-4:]) or "the length"
    if (another := _with_another(head)) is not None:
        return another
    if (more := _AND_ANOTHER_RE.search(rest)) is not None:
        return more.group(0)
    if (evening := _IN_THE_EVENING_RE.match(rest)) is not None:
        rest = (" on" if evening["of"] else "") + rest[evening.end() :]
    if _WITH_RE.match(rest):
        at = 0
        for m in _WORD_RE.finditer(rest):
            if "," in rest[at : m.start()] or not _of_the_parties(m.group(0)):
                break
            at = m.end()
        else:
            at = len(rest)
        rest = rest[at:]
    if _THE_SAME_CALL_RE.match(rest):
        return None
    if _ENDS_RE.match(rest) is None or _MORE_TIME_RE.search(rest):
        return " ".join(rest.split()[:3])
    return None


__all__ = ("another_length",)
