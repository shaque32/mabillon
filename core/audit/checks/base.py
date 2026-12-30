"""Base class for checks that read an assumption's template parameters."""

from __future__ import annotations

import sqlite3
from collections.abc import Collection, Iterable
from typing import ClassVar
from zoneinfo import ZoneInfo

from core.audit import about_a_day
from core.audit.assumptions import template_of
from core.audit.checks._common import (
    CaseData,
    Key,
    _ts,
    also_apart,
    also_lines,
    case_data,
    first_few,
    in_window,
    parties,
    result,
    sentences,
)
from core.contracts import Assumption, AssumptionParams, CheckOutcome, CheckResult, TimeWindow
from core.ingest import forwarded

# the checks that compare a record's time with the claim's range
_DATED = frozenset({"time", "caller", "count", "absence"})
# the checks that read the claim's sides as `parties` does
_SIDED = _DATED | {"sender", "weekday"}
# those that fail on how many records two sides have, not on what a record says
_HOW_MANY = frozenset({"count", "absence"})
_NAMED = 10  # records a line names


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
        data = case_data(conn)
        r = self._near_a_day(
            self.evaluate(assumption.id, assumption.params, data), assumption.params, data
        )
        r = self._other_accounts(r, assumption.params, data)
        # Fail closed: an outcome resting on a forwarded message (or one carrying a forwarded
        # or quoted message) is inconclusive, since who first wrote the words is not recorded.
        note = forwarded.check_note(data.forwarded, r.record_ids)
        if note and r.outcome is not CheckOutcome.INCONCLUSIVE:
            r = r.model_copy(
                update={"outcome": CheckOutcome.INCONCLUSIVE, "detail": f"{r.detail} {note}"}
            )
        return r

    def _other_accounts(self, r: CheckResult, p: AssumptionParams, data: CaseData) -> CheckResult:
        """The result left open where a name the claim writes may be on an account this check did
        not read (`Party.also`): one app account shows the name, and the contact list saves it
        with another number. Nothing says the two are one person's and nothing tells them apart,
        so the check neither joins them nor passes over the other. It stays open where reading
        both gives another answer. A count or an absence that fails, on nothing but how many
        records the name has, stays open too where the other alone does not fail, since the claim
        may mean that one. Any other result stands as it is."""
        if r.outcome is CheckOutcome.INCONCLUSIVE or not p.handles or self.name not in _SIDED:
            return r
        party = parties(data, p)[-1]
        if not party.also:
            return r

        def read(keys: Collection[Key]) -> CheckResult:
            ids = tuple(sorted(data.account_ids(set(keys))))
            sides = {
                side: ids
                for side in ("sent_by", "called_by")
                if (names := getattr(p, side)) and set(names) == set(p.account_ids)
            }
            q = p.model_copy(update={"handles": (), "account_ids": ids, **sides})
            return self._near_a_day(self.evaluate(r.assumption_id, q, data), q, data)

        one = len(party.also) == 1
        others = [read(party.keys | party.also.keys())]
        why = f"Reading {'that account' if one else 'those accounts'} too would change this answer"
        if others[0].outcome is r.outcome:
            if r.outcome is not CheckOutcome.FAIL or self.name not in _HOW_MANY:
                return r
            others = [x for keys in also_apart(party) if (x := read(keys)).outcome is not r.outcome]
            if not others:
                return r
            why = (
                f"The claim may mean {'that account' if one else 'one of those accounts'} alone, "
                "whose records do not contradict it"
            )
        more = list(dict.fromkeys(x for o in others for x in o.record_ids if x not in r.record_ids))
        lines = [
            *also_lines(party),
            f"{why}, so it stays open" + (f": {first_few(more, _NAMED)}" if more else ""),
        ]
        return r.model_copy(
            update={
                "outcome": CheckOutcome.INCONCLUSIVE,
                "detail": f"{r.detail} {sentences(lines)}".strip(),
                "record_ids": (*r.record_ids, *more),
            }
        )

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
