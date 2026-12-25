"""Claim weekday check: is the date the claim writes the weekday it writes?

"Tuesday, April 24, 2023" is wrong as written: April 24, 2023 was a Monday. This is calendar
arithmetic on the claim's own words (`window.raw`). It reads no record, so it never passes and
never fails: a wrong weekday is a named near miss an expert may confirm (rule 1c, rules 0.9.0,
Arsh, 2026-12-24), and a right one says nothing about the phones.
"""

from __future__ import annotations

import re
from datetime import date

from core.audit.checks._common import CaseData
from core.audit.checks.base import TemplateCheck
from core.audit.checks.weekday import WEEKDAYS
from core.contracts import AssumptionParams, CheckOutcome, CheckResult

_MONTHS = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")
_WRITTEN = re.compile(
    rf"({'|'.join(WEEKDAYS)}),?\s+(({'|'.join(_MONTHS)})[a-z]*\.?\s+(\d{{1,2}})(?:st|nd|rd|th)?"
    r",?\s+(\d{4}))",
    re.IGNORECASE,
)


def written_date(raw: str) -> tuple[str, date] | None:
    """The weekday and the date of words that are exactly a weekday and a full date
    ("Tuesday, April 24, 2023"); None for any other words or a date no calendar has."""
    m = _WRITTEN.fullmatch(raw)
    if m is None:
        return None
    try:
        day = date(int(m[5]), _MONTHS.index(m[3].lower()) + 1, int(m[4]))
    except ValueError:
        return None
    return m[1], day


def wrong_weekday(raw: str) -> bool:
    """True when the words are a weekday and a full date that was another day of the week."""
    got = written_date(raw)
    return got is not None and WEEKDAYS.index(got[0].lower()) != got[1].weekday()


class ClaimWeekdayCheck(TemplateCheck):
    name = "claim_weekday"
    version = "1.0.0"

    def evaluate(self, assumption_id: str, p: AssumptionParams, data: CaseData) -> CheckResult:
        if p.window is None:
            raise ValueError("the claim weekday check needs a window")
        raw = p.window.raw
        got = written_date(raw)
        if got is None:
            detail = "These words are not a weekday and a full date, so nothing was worked out."
        elif not wrong_weekday(raw):
            detail = "The weekday fits the date. This says nothing about the records."
        else:
            day = got[1]
            detail = f"The claim says {raw}. {day:%B} {day.day}, {day.year} was a {day:%A}."
        return self.done(
            assumption_id,
            CheckOutcome.INCONCLUSIVE,
            f'No record: the calendar, for the date the claim writes, "{raw}".',
            detail,
        )
