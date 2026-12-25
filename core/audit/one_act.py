"""Whether a claim tells one act, so that the date it writes can only be that act's.

"On June 2, 2026, DIAZ admitted that REYES wrote ...", "REYES wrote ... and DIAZ called on June 2",
"DIAZ forwarded the message REYES wrote": each tells two acts, and its one date belongs to one of
them. Read as the day of the message, it contradicts a true claim about a message of another day.

So a date is read only in a claim with one act. Sending a message and receiving it are one act. So
are placing a call and what happened on it (answered, spoke, lasted). Every word between the act
and the date must be a plain one too (`own_date.py`), on both sides of the date. In any other claim
no check tests the date and the claim stays Unproven.

All of it reads words the caller has blanked the quotes of.
"""

from __future__ import annotations

import re

from core.audit.touching_words import WHEN

_THE = r"(?:the|an?|his|her|their|its|this|that|these|those|my|our|it)"
_MESSAGE = (
    r"(?:messages?|texts?|i?messages?|sms|mms|e-?mails?|notes?|posts?|photos?|pictures?|chats?)"
)
_ACT_RE = re.compile(
    r"\b(?:"
    # what somebody did to a message that was there: "answered the message", "forwarded the
    # message (quote) from REYES"
    rf"(?P<foreign2>(?:answered|answering|ignored|declined|rejected)\s+{_THE}\s+(?:[\w-]+\s+){{0,3}}?{_MESSAGE}|"
    rf"(?:forwarded|forwarding|shared|sharing|posted|posting)\s+{_THE}\s+(?:[\w-]+\s+){{0,3}}?"
    rf"{_MESSAGE}\b(?=\s+(?:from|by|of|that|which)\b))|"
    r"(?P<send>sent|sends|sending|wrote|written|writes?|writing|texted|texting|messaged|messaging|"
    r"e-?mailed|e-?mailing|posted|posting|replied|replies(?=\s+to\b)|replying|responded|responding|"
    r"shared|sharing|forwarded|forwarding|reacted|reacting|told|tells|telling|asked|asks|asking|said|says|saying|"
    r"stated|states|stating)|"
    r"(?P<call>called|calling|phoned|phoning|telephoned|telephoning|dialed|dialing|rang|placed|"
    r"placing|made|makes|making|initiated|initiating)|"
    r"(?P<on3>(?:began|started|ended)(?=\s+at\b))|"
    r"(?P<on>answered|answering|spoke|spoken|speaking|talked|talking|lasted|connected|ended|"
    r"hung|left|leaving|completed|picked|declined|rejected|ignored|"
    r"missed(?=\s+(?:[\w-]+\s+){1,3}?calls?\b))|"
    r"(?P<receive>received|receives?|receiving|got)|"
    r"(?P<other>exchanged|exchanging|contacted|contacting|communicated|communicating|corresponded|"
    r"chatted|chatting|took\s+place|occurred|arrived|came|recorded|logged|passed(?=\s+between\b))|"
    # never the sending of a message or the placing of a call
    r"(?P<foreign>read|reads|reading|showed|shown(?!\s+as\b)|shows|deleted|met|holds?|held|contains?|contained|"
    r"lists|listed|reflects?|reported|admitted|reviewed|saw|seen|heard|knew|began|started|stopped|"
    r"happened)|"
    # any other past act on something: "saved the message", never "used the phone to send"
    rf"(?P<foreign3>(?!used\b)[a-z]{{3,}}ed(?=\s+{_THE}\b))|"
    # "to call DIAZ on June 2", "would call DIAZ": an act not yet done
    r"(?:to|will|would|shall|should|must|can|could|may|might|did|didn't|do|does|not|never)\s+"
    r"(?:not\s+|never\s+)?(?:"
    r"(?P<send2>send|write|text|message|e-?mail|post|reply|respond|share|forward|tell|ask|say)|"
    r"(?P<call2>call|phone|telephone|dial|ring|place|make)|"
    r"(?P<on2>answer|speak|talk|connect|pick\s+up|leave)|(?P<receive2>receive|get)|"
    r"(?P<other2>meet|exchange|contact|communicate|see|visit|deliver|pay))"
    r")\b(?!['\u2019]s\b)",
    re.IGNORECASE,
)
# "the deleted messages", "a recorded call": what a record is, no act
_OF_A_RECORD_RE = re.compile(r"recorded|logged|deleted", re.IGNORECASE)
# "to message DIAZ" is an act, and "to phone number 212" and "to call sign" are not
_NOT_AN_ACT_RE = re.compile(
    r"\s+(?:numbers?|records?|logs?|user|account|sign|history|(?:ending|ended)\b)", re.IGNORECASE
)
# "the records show", "Item 2 recorded": what a log holds is no act of its own
_FRAME_RE = re.compile(
    r"(?:show(?:s|ed|n)?|recorded|logged|holds?|held|contains?|contained|lists|listed|reflects?)$",
    re.IGNORECASE,
)
_LOG_BEFORE_RE = re.compile(
    r"\b(?:records?|logs?|data|extraction|report|history|phones?|iphone|handset|devices?|tablet|"
    r"entries|entry|database|item\s+\d+|exhibit\s+\w+)\s+(?:also\s+|each\s+)?"
    r"(?:(?:has|have|had|does|do|did)\s+)?(?:not\s+)?$|\b(?:is|are|was|were)\s+(?:not\s+)?$",
    re.IGNORECASE,
)
# "the first recorded message", "marked as deleted": no act, a word for the record
_ADJECTIVE_RE = re.compile(
    r"\b(?:the|an?|any|no|first|last|next|only|as|every|each)\s+$", re.IGNORECASE
)
# "In a message sent on June 2, REYES wrote (quote)": the message is the one he wrote
_IN_A_MESSAGE_RE = re.compile(
    r"\bin\s+(?:an?|the|one)\s+(?:[\w-]+\s+){0,3}?(?:messages?|texts?|i?message|sms|mms|e-?mail|note|"
    r"post|reply)\s+$",
    re.IGNORECASE,
)
# "wrote on June 2, saying (quote)", "a message that read (quote)": the words of the same message
_ITS_WORDS_RE = re.compile(
    r"(?:said|says|saying|stated|states|stating|read|reads|reading|writing|asking|telling)$",
    re.IGNORECASE,
)
_A_QUOTE_NEXT_RE = re.compile(r"\s*,?\s*(?:in\s+(?:part|full)|that)?\s*[,:]?\s{3}", re.IGNORECASE)
_OF_THE_MESSAGE_RE = re.compile(
    r"(?:\b(?:that|which|it|and|messages?|texts?|i?message|sms|mms|e-?mail|note|post|reply)|"
    r"[,\d]|\b(?-i:[A-Z])[\w.'\u2019-]*|\))\s*(?:which\s+|that\s+)?$",
    re.IGNORECASE,
)
# between two words of one act: "called and they spoke" is one, "called and, later, spoke" is not
_ANOTHER_TIME_RE = re.compile(
    r"\b(?:again|later|next|then|days?|weeks?|months?|years?|before|after|subsequently|eventually|"
    r"following|since|until|earlier|previously|because|but|while)\b|;",
    re.IGNORECASE,
)
_AGAIN_RE = re.compile(
    r"\s+(?:\w+\s+)?(?:again|later|once\s+more|the\s+(?:next|following))\b", re.IGNORECASE
)
_JOINED_RE = re.compile(
    r"\band\b(?!\s+(?:was\s+|were\s+)?received\s+(?:by|at|on)\b)", re.IGNORECASE
)

# "DIAZ was in Miami", "his phone had no charge", "went silent": a state is an act of its own,
# unless the word belongs to an act ("was sent"), names a record ("was saved as"), or the state
# is the contact itself ("had a call with", "there were four messages")
_STATE_RE = re.compile(
    r"\b(?:was|wasn['\u2019]t|were|weren['\u2019]t|is|isn['\u2019]t|are|had|hadn['\u2019]t|has|have|went|"
    r"goes|became|remained|stayed|kept)\b",
    re.IGNORECASE,
)
_LIGHT = r"(?:not|never|also|then|both|each|all|only|been|being|just|first|last|once|twice|\w+ly)"
_OF_AN_ACT_RE = re.compile(
    rf"\s+(?:{_LIGHT}\s+)*(?:sent|written|received|placed|made|called|phoned|dialed|answered|missed|"
    r"unanswered|declined|rejected|connected|completed|initiated|texted|messaged|e-?mailed|posted|"
    r"shared|forwarded|exchanged|contacted|recorded|logged|left|told|asked|spoken|talked|replied|"
    r"responded|communicated|corresponded|in\s+(?:contact|touch|communication)|"
    r"(?:incoming|outgoing|inbound|outbound)|"
    r"(?:saved|stored|listed|labell?ed|displayed|shown|known|identified|registered)\s+(?:as|under|in|"
    r"by|to)|(?:to|straight\s+to)\s+voice\s*mail)\b",
    re.IGNORECASE,
)
_THE_CONTACT_RE = re.compile(
    rf"\s+(?:{_LIGHT}\s+)*(?:on\s+)?(?:(?:the|an?|no|any|this|that|one|two|three|four|five|six|seven|"
    r"eight|nine|ten|eleven|twelve|several|multiple|many|some|few|more|further|other|another|\d+)\s+)+"
    r"(?:[\w-]+\s+){0,4}?(?:(?P<call>calls?|conversations?|voicemails?|line|phone)|"
    rf"(?P<send>{_MESSAGE})|(?P<other>contacts?|communications?|exchanges?))\b",
    re.IGNORECASE,
)
_ON_THE_LINE_RE = re.compile(r"\s+(?:connected|on\s+the\s+(?:line|phone|call))\b", re.IGNORECASE)
# "The call on June 2 was with DIAZ"
_ITS_PARTIES_RE = re.compile(
    r"\s+(?:not\s+)?(?:with|between|from|to|by|for|on|at|about|less|more|under|over|\d)\b",
    re.IGNORECASE,
)
_THE_CALL_WAS_RE = re.compile(
    rf"(?:^|[.;]\s+)\s*(?:(?:the|an?|this|that|his|her|their|one)|[A-Z][\w-]*['\u2019]s?)\s+"
    rf"(?:[\w-]+\s+){{0,3}}?(?:calls?|conversation|{_MESSAGE})\b[^.;]*$",
    re.IGNORECASE,
)
# "ORLOV, her call with DIAZ was at about 11:40 p.m. on March 9": when the call was
_THE_CALL_THEN_RE = re.compile(
    rf"\b(?:calls?|conversation|{_MESSAGE})(?:\s+(?:with|to|from|by|between|and|the|(?-i:[A-Z@(\d])\S*))*\s*$",
    re.IGNORECASE,
)
_THEN_RE = re.compile(
    rf"\s+(?>{WHEN}\s*)+(?:jan|feb|mar|apr|may|june?|july?|aug|sep|oct|nov|dec)[a-z]*\.?\s+\d",
    re.IGNORECASE,
)


def _states(text: str) -> list[tuple[str, re.Match[str]]]:
    """Each state the text tells, as an act: the contact itself, or something else ("foreign")."""
    out: list[tuple[str, re.Match[str]]] = []
    for m in _STATE_RE.finditer(text):
        if _OF_AN_ACT_RE.match(text, m.end()):
            continue
        if _ON_THE_LINE_RE.match(text, m.end()):
            out.append(("on", m))
        elif (what := _THE_CONTACT_RE.match(text, m.end())) is not None:
            out.append((what.lastgroup or "other", m))
        elif (
            _THEN_RE.match(text, m.end())
            and _THE_CALL_THEN_RE.search(text[: m.start()])
            and not _acts_only(text[: m.start()])
        ):
            continue
        elif not (
            _ITS_PARTIES_RE.match(text, m.end()) and _THE_CALL_WAS_RE.search(text[: m.start()])
        ):
            out.append(("foreign", m))
    return out


def _acts(text: str) -> list[tuple[str, re.Match[str]]]:
    """The acts and the states the text tells, in order, each with what it is one of."""
    return sorted([*_acts_only(text), *_states(text)], key=lambda x: x[1].start())


def _acts_only(text: str) -> list[tuple[str, re.Match[str]]]:
    out: list[tuple[str, re.Match[str]]] = []
    for m in _ACT_RE.finditer(text):
        kind = (m.lastgroup or "").rstrip("23")
        word = m.group(0)
        if m.group("send2", "call2", "on2", "receive2", "other2") != (None,) * 5 and (
            _NOT_AN_ACT_RE.match(text, m.end())
        ):
            continue
        if _FRAME_RE.fullmatch(word) and _LOG_BEFORE_RE.search(text, 0, m.start()):
            continue
        if (
            _ITS_WORDS_RE.fullmatch(word)
            and (out or word.casefold().startswith(("read", "stat")))
            and _A_QUOTE_NEXT_RE.match(text, m.end())
            and _OF_THE_MESSAGE_RE.search(text, 0, m.start())
        ):
            continue
        if _OF_A_RECORD_RE.fullmatch(word) and _ADJECTIVE_RE.search(text, 0, m.start()):
            continue
        if re.fullmatch("sent|received|written|posted", word, re.I) and _IN_A_MESSAGE_RE.search(
            text, 0, m.start()
        ):
            continue
        out.append((kind, m))
    return out


def second_act(text: str, start: int, end: int) -> str | None:
    """The word for a second act in the claim, or for one that sends no message and places no
    call, or None when it tells one act at most. [start, end) is the date's own sentence: when it
    tells an act, what another sentence says somebody was or had is none ("He was home. On June 2,
    REYES wrote ...")."""
    acts = _acts(text)
    if any(start <= m.start() < end for _, m in _acts_only(text)):
        acts = [
            (kind, m)
            for kind, m in acts
            if start <= m.start() < end or not _STATE_RE.fullmatch(m.group(0))
        ]
    for kind, m in acts:
        if kind == "foreign":
            return m.group(0)
    for (one, a), (two, b) in zip(acts, acts[1:], strict=False):
        between = text[a.end() : b.start()]
        same = ({one, two} == {"send", "receive"} and not _JOINED_RE.search(between)) or (
            one in ("call", "receive", "on") and two == "on" and a.group(0) != b.group(0)
        )
        # "had four calls on June 2, three of them placed by REYES"
        same = same or (
            _STATE_RE.fullmatch(a.group(0)) is not None
            and (one == two or (one, two) in (("call", "receive"), ("send", "receive")))
            and not _JOINED_RE.search(between)
        )
        # "a call REYES placed was received by DIAZ", "received a call placed by"
        same = same or ({one, two} == {"call", "receive"} and not _JOINED_RE.search(between))
        if not same or _ANOTHER_TIME_RE.search(between) or _AGAIN_RE.match(text, b.end()):
            return b.group(0)
    kinds = [k for i, (k, m) in enumerate(acts) if i or not _STATE_RE.fullmatch(m.group(0))]
    if any(kinds.count(k) > 1 for k in ("send", "call", "receive", "other")):
        return acts[-1][1].group(0)
    if "send" in kinds and ("call" in kinds or "on" in kinds):
        return acts[-1][1].group(0)
    return None


def first_act_after(text: str, at: int) -> tuple[int, bool]:
    """Where the first act after `at` starts, and whether one stands before `at`."""
    acts = _acts(text)
    after = next((m.start() for _, m in acts if m.start() >= at), len(text))
    return after, any(m.end() <= at for _, m in acts)


def last_act_before(text: str, at: int) -> int:
    """Where the last act before `at` ends."""
    return max((m.end() for _, m in _acts(text) if m.end() <= at), default=0)


__all__ = ("first_act_after", "last_act_before", "second_act")
