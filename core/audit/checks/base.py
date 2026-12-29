"""Base class for checks that read an assumption's template parameters."""

from __future__ import annotations

import re
import sqlite3
from collections.abc import Iterable
from typing import ClassVar
from zoneinfo import ZoneInfo

from core.audit import about_a_day
from core.audit.assumptions import template_of
from core.audit.checks._common import CaseData, _ts, in_window, result, sentences
from core.contracts import Assumption, AssumptionParams, CheckOutcome, CheckResult, TimeWindow
from core.ingest import forwarded

# the checks that compare a record's time with the claim's range
_DATED = frozenset({"time", "caller", "count", "absence"})


def _nearest(
    data: CaseData, ids: Iterable[str], claimed: TimeWindow, near: TimeWindow
) -> tuple[str, str, str] | None:
    """The first of these records that is in the range moved to a day near the claimed one: its
    id, its day where the range is read, and how far that is from the day the claim writes."""
    zone = ZoneInfo(claimed.tz)
    timed = []
    for rid in ids:
        for table in ("messages", "calls"):
            row = data.conn.execute(
                f"SELECT ts_utc FROM {table} WHERE id = ?",  # noqa: S608
                (rid,),
            ).fetchone()
            if row is not None and (at := _ts(row[0])) is not None and in_window(at, near):
                timed.append((at, rid))
    if not timed:
        return None
    at, rid = min(timed)
    day, off = at.astimezone(zone), about_a_day.days_off(claimed, at) or "the day the claim writes"
    return rid, f"{day:%B} {day.day}, {day.year}", off


_SHOWN = 5  # calls listed by id in one line
# an id on its own in a line, not the start of a longer one ("Call Log!7" in "Call Log!71")
_WHOLE_ID = r"(?:^|(?<=[\s(])){}(?=[\s,;:)]|\.(?:\s|$)|$)"


def _several_said(data: CaseData, r: CheckResult) -> str:
    """Of the calls a result names, those whose record names several callers or callees: the
    check reads them as naming no one on that side, and the record does not."""
    ids = [
        i
        for i in sorted(data.several_on_a_side)
        if i in r.record_ids or re.search(_WHOLE_ID.format(re.escape(i)), r.detail)
    ]
    if not ids:
        return ""
    more = f" and {len(ids) - _SHOWN} more" if len(ids) > _SHOWN else ""
    one = len(ids) == 1
    return sentences(
        f"More than one caller or callee is, or may be, named, so no one is stored on that side: "
        f"{', '.join(ids[:_SHOWN])}{more}. The party the claim names may be one of them: open "
        f"{'its record' if one else 'each record'} to see who they are"
    )


class TemplateCheck:
    """DeterministicCheck over the parameters of the templates that name it.

    An assumption whose template does not name this check, or whose parameters no longer fit
    its template, gets an inconclusive result that says so: a check never guesses from text.
    Checks only read the database.
    """

    name: ClassVar[str]
    version: ClassVar[str]

    def applies_to(self, assumption: Assumption) -> bool:
        """True if the assumption's template names this check and its parameters still fit.
        The pipeline runs a check only where this holds."""
        template = template_of(assumption)
        return template is not None and self.name in template.checks

    def run(self, assumption: Assumption, conn: sqlite3.Connection) -> CheckResult:
        if not self.applies_to(assumption):
            return self.done(
                assumption.id,
                CheckOutcome.INCONCLUSIVE,
                "Nothing: the check does not apply to this assumption's template.",
                f"Not checked: template {assumption.template_id!r} with these parameters is not "
                f"one the {self.name} check tests.",
            )
        data = CaseData(conn)
        r = self._near_a_day(
            self.evaluate(assumption.id, assumption.params, data), assumption.params, data
        )
        # Fail closed: an outcome resting on a forwarded message (or one carrying a forwarded
        # or quoted message) is inconclusive, since who first wrote the words is not recorded.
        note = forwarded.check_note(data.forwarded, r.record_ids)
        if note and r.outcome is not CheckOutcome.INCONCLUSIVE:
            r = r.model_copy(
                update={"outcome": CheckOutcome.INCONCLUSIVE, "detail": f"{r.detail} {note}"}
            )
        # the checks that read who is on each side of a call
        if self.name in _DATED and (said := _several_said(data, r)):
            r = r.model_copy(update={"detail": f"{r.detail} {said}"})
        return r

    def _near_a_day(self, r: CheckResult, p: AssumptionParams, data: CaseData) -> CheckResult:
        """The result for a claim that dates its act near a day ("on or about March 13",
        `about_a_day`): a pass on that day stands, and anything else stays open, since a record a
        day away is no contradiction. The line then names the nearest record that would pass."""
        w = p.window
        said = about_a_day.words(w.raw) if w is not None else None
        if w is None or said is None or self.name not in _DATED:
            return r
        wide = self.name in ("count", "absence")
        if r.outcome is CheckOutcome.PASS and not (self.name == "absence" or p.count_op == "le"):
            return r
        lines = [f"The claim's date is approximate ({said}), so this day alone does not settle it"]
        ids = list(r.record_ids)
        if not wide:
            found = None
            for day in about_a_day.days_near(w):
                near = self.evaluate(r.assumption_id, p.model_copy(update={"window": day}), data)
                if near.outcome is CheckOutcome.PASS:
                    found = _nearest(data, near.record_ids, w, day)
                    break
            if found is None:
                lines.append(f"No day within {about_a_day.REACH.days} days of it settles it either")
            else:
                rid, day, off = found
                lines.append(f"The nearest record that passes this check is {rid}, on {day}, {off}")
                ids.append(rid)
        return r.model_copy(
            update={
                "outcome": CheckOutcome.INCONCLUSIVE,
                "detail": f"{r.detail} {sentences(lines)}".strip(),
                "record_ids": tuple(dict.fromkeys(ids)),
            }
        )

    def evaluate(self, assumption_id: str, p: AssumptionParams, data: CaseData) -> CheckResult:
        raise NotImplementedError

    def done(
        self,
        assumption_id: str,
        outcome: CheckOutcome,
        searched: str,
        detail: str,
        record_ids: Iterable[str] = (),
        source_ids: Iterable[str] = (),
    ) -> CheckResult:
        return result(
            assumption_id,
            self.name,
            self.version,
            outcome,
            searched,
            detail,
            record_ids,
            source_ids,
        )
