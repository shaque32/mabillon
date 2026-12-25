"""The plain sentences that say a phone's contact list saves a number or an e-mail address under a
name ('the TARGET PHONE's contacts list saves (919) 555-0142 under the name "Kay R"').

A closed list: a sentence is read only when the whole of it is one of these forms, so a word no
form holds ("deleted", "still", "Telegram contacts", "SUBJECT-3's number", a date, a second
clause) leaves it unread and the claim untested. This module reads words alone. Which phone is
meant is the filler's to settle (`LocalAssumptionFiller._saved_contact`)."""

from __future__ import annotations

import re
from dataclasses import dataclass

# what the filler puts in place of the phone, the quoted name and each number or address
PHONE, NAME, IDENT = "\x01", "\x02", "\x03"

_NOUN = (
    r"(?:(?:phone|mobile|cell|cellular|telephone|mobile\s+phone|cell\s+phone)\s+)?numbers?"
    r"|e-?mail(?:\s+address(?:es)?)?"
)
_ONE = rf"(?:(?:the|a|an)\s+)?(?:(?:{_NOUN})\s+)?{IDENT}"
_IDS = (
    rf"(?P<ids>(?:(?:the|(?P<n>two|three)|both)\s+)*(?:(?:{_NOUN})\s*,?\s+)?"
    rf"{_ONE}(?:\s*,\s*(?:and\s+)?{_ONE}|\s+and\s+{_ONE}){{0,2}})"
)
_LIST = (
    r"(?:contacts?(?:\s+list)?|address\s+book|phone\s*book|list\s+of\s+contacts|saved\s+contacts)"
)
_OF_PHONE = rf"(?:the\s+)?{PHONE}(?:'s\s+{_LIST})?"
_IN = rf"(?:in|on)\s+(?:(?:the\s+)?{_LIST}\s+(?:of|on|in)\s+)?{_OF_PHONE}"
_HOLDS = (
    r"(?:saves|saved|stores|stored|lists|listed|has|had|holds|held|contains|contained|shows|showed)"
)
_KEPT = r"(?:is|are|was|were)\s+(?:saved|stored|listed)"
_AS = r"(?:under\s+the\s+(?:contact\s+)?name|under|as|for\s+the\s+contact|for)"
_ENTRY = r"(?:contact(?:\s+entry)?|entry)"
_CALLED = r"(?:saved\s+(?:as|under\s+the\s+name|under)|named|called|for|under\s+the\s+name|under)"
_WITH = r"(?:with|that\s+(?:lists|has|holds|contains)|listing|containing)"

# (pattern, whether the sentence speaks of one entry)
_FORMS: tuple[tuple[re.Pattern[str], bool], ...] = tuple(
    (re.compile(rf"^\s*{p}\s*\.?\s*$", re.IGNORECASE), entry)
    for p, entry in (
        (rf"{_OF_PHONE}\s+{_HOLDS}\s+{_IDS}\s*,?\s+{_AS}\s+{NAME}", False),
        (rf"{_IDS}\s*,?\s+{_KEPT}\s+{_IN}\s+{_AS}\s+{NAME}", False),
        (rf"{_IDS}\s*,?\s+{_KEPT}\s+{_AS}\s+{NAME}\s+{_IN}", False),
        (
            rf"{_OF_PHONE}\s+{_HOLDS}\s+(?:a|an|one|the)\s+(?:saved\s+)?{_ENTRY}\s+{_CALLED}"
            rf"\s+{NAME}\s*,?\s+{_WITH}\s+{_IDS}",
            True,
        ),
        (
            rf"(?:the\s+)?{PHONE}'s\s+{_ENTRY}\s+{_CALLED}\s+{NAME}\s+{_HOLDS}\s+{_IDS}",
            True,
        ),
        (rf"{NAME}\s+{_KEPT}\s+{_IN}\s+(?:with|under)\s+{_IDS}", False),
    )
)
_COUNTS = {"two": 2, "three": 3}


@dataclass(frozen=True)
class SavedContact:
    """A sentence read whole. `one_entry`: it says one contact entry holds several numbers or
    addresses, which no check reads (the case keeps one row for each)."""

    one_entry: bool


def read(skeleton: str) -> SavedContact | None:
    """The sentence as a saved contact, or None when it is not wholly a form."""
    for rx, entry in _FORMS:
        m = rx.match(skeleton)
        if m is None:
            continue
        ids = m.group("ids").count(IDENT)
        if (n := m.group("n")) is not None and _COUNTS[n.lower()] != ids:
            return None
        return SavedContact(one_entry=entry and ids > 1)
    return None
