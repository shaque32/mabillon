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
from collections.abc import Callable

from core.contracts import ClaimType

GUARD_VERSION = "1.1.0"  # 1.1.0: dates and labels are not anchors (Claude review on #301)

ONE_BY_ONE_TYPES = frozenset({ClaimType.COMMUNICATION, ClaimType.TIMING})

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


ANCHORS: tuple[Callable[[str], bool], ...] = (
    _quote,
    _found(_CLOCK),
    _phone,
    _account,
    _found(_FILE),
)


def names_no_record(text: str, claim_type: ClaimType | str) -> bool:
    """True for a communication or timing claim with no quote, clock time, telephone number,
    account or file name to say which record it is about."""
    if ClaimType(claim_type) not in ONE_BY_ONE_TYPES:
        return False
    return not any(anchor(text) for anchor in ANCHORS)
