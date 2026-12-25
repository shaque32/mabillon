"""Whether a length a claim writes is the length of the call its checks test.

"Item 1 called X, which rang for two minutes", "was on hold for two minutes", "and a two minute
voicemail was left": each writes two minutes, and none says that the call lasted two minutes. Read
as the call's length, they contradict a call that rang and was never answered. So, as for a date
(`own_date.py`), a length is read from the allowed side:

- it stands before the word for the call ("a two minute call"), or
- it follows a word for the call or for talking on it ("lasted", "spoke for", "a call of"), with
  nothing between them but the parties, their numbers, the date and a few plain words.

Any other word leaves the length unread: no check tests it and the claim stays Unproven.
"""

from __future__ import annotations

import re

# the call, or the talking on it
_CALL_RE = re.compile(
    r"\b(?:calls?|conversations?|talks?|chats?|duration|length|spoke|spoken|speaking|talked|"
    r"talking|conversed|chatted|called|calling|phoned|telephoned|telephoning|connected|"
    r"(?:stayed|remained|were|was|been)\s+(?:connected|on\s+the\s+(?:line|phone|call)))\b",
    re.IGNORECASE,
)
# What may stand between the call and its length, besides names, numbers and dates.
_BETWEEN = frozenset(
    """
    a an the this that these those his her their its him them it which he she they who whom
    to from with by on in at of for as via over using through between and both each other another
    was were is are being had has have did
    last lasted lasting lasts ran running runs continued continuing went time total
    connected answered completed ended ending disconnected dropped cut off after
    number numbers phone telephone cell cellphone mobile line landline user account accounts id
    handle name contact party displayed identified known saved person someone
    incoming outgoing inbound outbound video voice audio direct brief short long single one two
    three four five six seven eight nine ten
    first second third last next only again back directly briefly together personally
    app application platform
    about approximately around roughly noon midnight morning evening afternoon night same day time
    am pm a.m p.m eastern central mountain pacific standard daylight local
    placed made received took taken place occurred
    """.split()
)
_WORD_RE = re.compile(r"[^\s,()\[\]\"\u201c\u201d]+")
_BEFORE_THE_CALL_RE = re.compile(
    r"\s*(?:long\s+)?(?:(?:(?-i:[A-Z][\w-]+)|phone|telephone|video|voice|audio|cellular|incoming|"
    r"outgoing|inbound|outbound|answered)\s+){0,3}(?:call|conversation|talk|chat)\b",
    re.IGNORECASE,
)
_ARTICLE_RE = re.compile(r"(?:^|\b(?:an?|the|this|that|his|her|their|its|one|another))\s*$", re.I)
# a stop that ends the sentence, and a semicolon; never the one of "p.m." or "No. 5"
_STOP_RE = re.compile(
    r"(?<!\b[a-z])(?<!\b[ap]\.m)(?<!\b(?:no|mr|ms|dr|st|jr|sr))(?<!\bmrs)[.!?](?=\s)|;",
    re.IGNORECASE,
)
# another stretch of the same call, or what the time was spent on
_AFTER_RE = re.compile(
    r"\s*,?\s*(?:and\s+(?:then\s+)?(?:for\s+)?(?:another|a\s+further|an?\s+additional|"
    r"\d+\s+more|\w+\s+more)\b|"
    r"(?:with|without)\s+(?:no|any|an|nobody|only|anyone)\b|until\b(?!\s*(?:about\s+)?\d)|"
    r"(?:(?:which|that|when|while|as|because)\s+)?(?:[\w'\u2019-]+\s+){0,3}(?:rang|ringing|"
    r"unanswered|waiting|waited|hold|voicemail|voice\s+mail)\b)",
    re.IGNORECASE,
)


def another_length(head: str, rest: str) -> str | None:
    """The words that make the length after `head` and before `rest` another length than the
    call's, or that code does not read, or None. `head` ends where the length and its own bound
    ("about", "more than") start."""
    if _AFTER_RE.match(rest):
        return " ".join(rest.split()[:3])
    if _ARTICLE_RE.search(head) and _BEFORE_THE_CALL_RE.match(rest):
        return None
    begin = max((m.end() for m in _STOP_RE.finditer(head)), default=0)
    clause = head[begin:]
    said = list(_CALL_RE.finditer(clause))
    between = clause[said[-1].end() :] if said else clause
    if not said and re.match(r"\s*[A-Z][a-z]+(?:ed|ing)\b", clause):
        return clause.split()[0]
    for m in _WORD_RE.finditer(between):
        w = m.group(0).strip(".;:!?'\u2019-\u2013\u2014/&*")
        low = w.casefold().replace("\u2019", "'").removesuffix("'s")
        if not w or low in _BETWEEN or any(c.isupper() for c in w) or re.search(r"[\d@_+./]", w):
            continue
        if not any(c.isalpha() for c in w):
            continue
        return w
    return None


__all__ = ("another_length",)
