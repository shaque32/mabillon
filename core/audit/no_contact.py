"""The plain sentences that say two sides had no contact of any kind in a stated time ("the
TARGET PHONE had no communication of any kind with (919) 555-0142 in October 2022").

A closed list: a sentence is read only when the whole of it is one of these forms, so a word no
form holds ("other", "about the car", "only", "direct", a second clause) leaves it unread and the
claim untested. This module reads words alone. Who the sides are, which app and which dates are
the filler's to settle (`LocalAssumptionFiller._no_contact_of_any_kind`), which also keeps the
claim from ever being supported by code: a record between the two sides contradicts it, and
finding none waits for an examiner."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime

from core.audit.call_tally import TOKEN, Span

_KIND = (
    r"(?:\s+(?:of\s+any\s+(?:kind|sort|type)|whatsoever|at\s+all|in\s+any\s+form"
    r"|by\s+any\s+means))?"
)
_APP = r"(?!(?:other|further|direct|known|such|more|additional)\b)[A-Za-z][\w.]*"
_NOUN = rf"(?:(?P<app>{_APP})\s+)?(?:contacts?|communications?)"
_A = rf"(?:the\s+)?(?P<a>{TOKEN})"
_B = rf"(?:the\s+)?(?P<b>{TOKEN})"
_LEAD = r"^(?P<lead>[^\x01]*?)"
_TAIL = r"(?P<tail>[^\x01]*?)\s*\.?\s*$"
_BETWEEN = rf"{_NOUN}{_KIND}\s+between\s+{_A}\s+and\s+{_B}"
_HOLD = (
    r"(?:shows?|holds?|contains?|reflects?|records?|recorded)\s+no\s+"
    r"(?:records?\s+of\s+(?:any\s+)?)?"
)
_FORMS = tuple(
    re.compile(p, re.IGNORECASE)
    for p in (
        rf"{_LEAD}{_A}\s+had\s+no\s+{_NOUN}{_KIND}\s+with\s+{_B}{_TAIL}",
        rf"{_LEAD}{_A}\s+and\s+{_B}\s+had\s+no\s+{_NOUN}{_KIND}{_TAIL}",
        rf"{_LEAD}there\s+(?:was|were)\s+no\s+{_BETWEEN}{_TAIL}",
        rf"{_LEAD}{_A}\s+did\s+not\s+communicate{_KIND}\s+with\s+{_B}{_TAIL}",
        rf"{_LEAD}{_A}\s+and\s+{_B}\s+did\s+not\s+communicate{_KIND}{_TAIL}",
        rf"{_LEAD}{_A}(?:'s\s+(?:records|data|extraction|contents))?\s+{_HOLD}{_NOUN}{_KIND}"
        rf"\s+with\s+{_B}{_TAIL}",
        rf"{_LEAD}the\s+(?:extraction|records|data)\s+{_HOLD}{_BETWEEN}{_TAIL}",
    )
)
_MONTHS = (
    "january february march april may june july august september october november december"
).split()
# "in October 2022", "during the month of October 2022", "throughout 2022"
_PERIOD_RE = re.compile(
    r"^\s*,?\s*(?P<raw>(?:in|during|throughout)\s+(?:the\s+(?:month|year|calendar\s+year)\s+of\s+)?"
    rf"(?:(?P<month>{'|'.join(_MONTHS)}),?\s+)?(?P<year>(?:19|20)\d\d))\s*,?\s*$",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class NoContact:
    """A sentence read whole: the starts of its two party tokens, the app it names, and the
    spans that must hold its time and nothing else."""

    a: int
    b: int
    app: str | None
    plain: tuple[Span, Span]


def read(skeleton: str) -> NoContact | None:
    """The sentence as no contact between two sides, or None when it is not wholly a form."""
    for rx in _FORMS:
        m = rx.match(skeleton)
        if m is not None:
            app = m.groupdict().get("app")
            return NoContact(m.start("a"), m.start("b"), app, (m.span("lead"), m.span("tail")))
    return None


def whole_period(words: str) -> tuple[datetime, datetime, str] | None:
    """(start, end, the words) of one whole month or year the words are ("in October 2022",
    "in 2022"), wall clock with the end exclusive; None when they are anything else."""
    m = _PERIOD_RE.match(words)
    if m is None:
        return None
    year = int(m.group("year"))
    if m.group("month") is None:
        return datetime(year, 1, 1), datetime(year + 1, 1, 1), m.group("raw")
    month = _MONTHS.index(m.group("month").lower()) + 1
    end = datetime(year + 1, 1, 1) if month == 12 else datetime(year, month + 1, 1)
    return datetime(year, month, 1), end, m.group("raw")
