"""Words about time that stand beside a record in a sentence of the document ("the next day",
"17 nights later", "on Wednesday"). They may place the record away from the stated time, so the
Timeline says it does not read them.

Part of the citation tracer (case_timeline.py uses it); imports nothing from core/ or ui/.
"""

from __future__ import annotations

import re

_PART = r"(?:day|morning|afternoon|evening|night)"
_DAYS = r"(?:Mon|Tues|Wednes|Thurs|Fri|Satur|Sun)days?"
_MONTHS = (
    r"(?:January|February|March|April|May|June|July|August|September|October|November|December)"
)
# a length, with the word before it, a day beside another, a loose word on time, a day or a month
_LENGTH = (
    r"(?:[\w-]+\s+)?(?:seconds|(?:minute|min|hour|hr|week|wk|weekend|fortnight|month|year|yr)s?"
    r"|days|mornings|afternoons|evenings|nights)"
)
_BESIDE = (
    rf"(?:an?|one|each|every|last|later|next|following|previous|prior|preceding|other|another)\s+"
    rf"{_PART}|{_PART}\s+(?:after|before|later|earlier|prior|following)"
)
_LOOSE = (
    r"tomorrow|yesterday|ago|since|eventually|ultimately|finally|soon|sometime|recently|meanwhile"
    r"|in\s+due\s+course|in\s+the\s+end"
    r"|(?:later|earlier),?\s+(?:in|during|on|at)\s+\w+(?:\s+\w+)?"
)
_WORDS = re.compile(rf"\b(?:(?i:{_LENGTH})|(?i:{_BESIDE})|(?i:{_LOOSE})|{_DAYS}|{_MONTHS})\b")
# words that leave a record at the stated time: that day, a part of it, how long a call was
_NUMBER = r"[\w.]+\s+"
_KEPT = re.compile(
    rf"\b(?:that|this|the\s+same)\s+(?:same\s+)?(?:{_PART}|date|hour|minute|time)\b"
    r"(?!\s+(?:after|before))"
    r"|\b(?:in|during)\s+the\s+(?:[\w-]+\s+)?(?:morning|afternoon|evening|night(?:time)?)"
    r"(?:\s+hours)?\s+o[fn]\b"
    r"|\b(?:early|late|small)(?:\s+(?:morning|evening|night))?\s+hours\b"
    r"|\b(?:last(?:ing|ed)|of|for)\s+(?:(?:about|approximately|over|under|nearly)\s+)?"
    rf"{_NUMBER}(?:second|minute|hour)s?(?:(?:\s+and|,)?\s+{_NUMBER}(?:second|minute)s?)?\b"
    r"|\b[\w.]+-(?:second|minute|hour)\b(?:-long)?",
    re.I,
)
_TRANSLATED = re.compile(r"\(in English\b[^)]*\)", re.I)  # a quote's words again
_PART_END = re.compile(r";|\.(?=\s|$)|\band\b", re.I)


def after_it(text: str) -> str:
    """What a sentence goes on to say of a record: up to an "and" or a semicolon."""
    return _PART_END.split(_TRANSLATED.sub(" ", text), maxsplit=1)[0]


def time_said(before: str, after: str) -> str:
    """The first words about time beside a record that are not read, as the sentence has them.
    The words of quotes are blank in both, and the stated times are bars: the words shown stand
    side by side in the document, never across a time or the record."""
    both = _KEPT.sub(lambda m: "," * len(m[0]), f"{before}|{after_it(after)}")
    m = _WORDS.search(both)
    return " ".join(m[0].split()) if m else ""
