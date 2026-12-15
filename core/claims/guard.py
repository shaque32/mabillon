"""Proposed claims that name no record of their own wait for the expert one by one.

Communication and timing claims are among the ones code checks alone may mark SUPPORTED
(core/audit/rules.py, basis "checked"). Claim proposal splits a paragraph into claims, and a split
can leave a claim with no quote, clock time, telephone number, account or file name of its own
("FERRO's text to HALLORAN was sent on March 13, 2026."): read alone it does not say which record
it is about, and it may say less than the paragraph did. The claim extraction check (2026-12-15)
found 24-27% of proposals self-contained in name only.

"Accept all" therefore leaves such a proposal waiting, and the expert accepts, edits or removes it
on its own. Count claims are left alone: a count names a set of records, not one. Claims the expert
writes are not touched. This module only reads text; it never changes a claim, its type or a
verdict.
"""

from __future__ import annotations

import re

from core.contracts import ClaimType

GUARD_VERSION = "1.0.0"

ONE_BY_ONE_TYPES = frozenset({ClaimType.COMMUNICATION, ClaimType.TIMING})

# what a claim can name its record by
_QUOTE = re.compile(r"[\"“”][^\"“”]{2,}[\"“”]")
_CLOCK = re.compile(r"\b\d{1,2}:\d{2}\b|\b\d{1,2}\s*(?:a\.?m\.?|p\.?m\.?)(?![a-z])", re.IGNORECASE)
_PHONE = re.compile(r"(?:\+?\d[\s().-]*){7,}")
_ACCOUNT = re.compile(r"@\w+|\b[\w.+-]+@[\w-]+(?:\.\w+)+|\b\w*_\w+\b")
_FILE = re.compile(r"\b[\w-]+\.(?:jpe?g|png|heic|gif|mp4|mov|webp|pdf|docx?)\b", re.IGNORECASE)
ANCHORS = (_QUOTE, _CLOCK, _PHONE, _ACCOUNT, _FILE)


def names_no_record(text: str, claim_type: ClaimType | str) -> bool:
    """True for a communication or timing claim with no quote, clock time, telephone number,
    account or file name to say which record it is about."""
    if ClaimType(claim_type) not in ONE_BY_ONE_TYPES:
        return False
    return not any(a.search(text) for a in ANCHORS)
