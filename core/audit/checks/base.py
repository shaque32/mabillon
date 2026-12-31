"""Base class for checks that read an assumption's template parameters."""

from __future__ import annotations

import sqlite3
from collections.abc import Collection, Iterable
from typing import ClassVar
from zoneinfo import ZoneInfo

from core.audit import about_a_day, loose_time
from core.audit.assumptions import template_of
from core.audit.checks._common import (
    CaseData,
    Key,
    _ts,
    also_apart,
    also_lines,
    apart_from_shared,
    case_data,
    doubtful_name,
    doubtful_names,
    first_few,
    fmt_key,
    in_window,
    on_shared_accounts,
    parties,
    result,
    sentences,
    several_users,
)
from core.contracts import Assumption, AssumptionParams, CheckOutcome, CheckResult, TimeWindow
from core.ingest import forwarded

# the checks that compare a record's time with the claim's range
_DATED = frozenset({"time", "caller", "count", "absence"})
# the checks that compare a call's length with the claim's
_TIMED = frozenset({"time", "caller"})
# what a length said in minutes or hours is precise to: a minute, or half of one
_STEPS = (30, 60)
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
        r = self._held_open(
            self.evaluate(assumption.id, assumption.params, data), assumption.params, data
        )
        r = self._shared_accounts(r, assumption.params, data)
        r = self._other_accounts(r, assumption.params, data)
        # Fail closed: an outcome resting on a forwarded message (or one carrying a forwarded
        # or quoted message) is inconclusive, since who first wrote the words is not recorded.
        note = forwarded.check_note(data.forwarded, r.record_ids)
        if note and r.outcome is not CheckOutcome.INCONCLUSIVE:
            r = r.model_copy(
                update={"outcome": CheckOutcome.INCONCLUSIVE, "detail": f"{r.detail} {note}"}
            )
        return r

    def _held_open(self, r: CheckResult, p: AssumptionParams, data: CaseData) -> CheckResult:
        """The result once every time and length the claim's own words leave room for is read."""
        r = self._near_a_day(r, p, data)
        r = self._loose_time(r, p, data)
        r = self._about_a_time(r, p, data)
        return self._rounded_length(r, p, data)

    def _shared_accounts(self, r: CheckResult, p: AssumptionParams, data: CaseData) -> CheckResult:
        """The result left open where it decides on a record that names a person only through an
        account several people are confirmed to use: the record shows the account, not which of
        them it was. It stands where the records on the person's other accounts give the same
        answer alone. A finding of no contact, or of no more than so many, cites none that count
        against it, so it stands."""
        if r.outcome is CheckOutcome.INCONCLUSIVE:
            return r
        few = r.outcome is CheckOutcome.PASS and (self.name == "absence" or p.count_op == "le")
        # a confirmed link on a name two people may share settles nothing, whoever's it is
        doubtful = doubtful_names(data)
        shared = (
            on_shared_accounts(
                data, p.person_ids, r.record_ids, p.person_ids if p.each_way else p.sent_by
            )
            if self.name in _DATED and not few
            else {}
        )
        if not shared and not doubtful:
            return r
        # the records on the person's own accounts may settle it alone, whoever used the others
        rest, left = apart_from_shared(data, set(p.person_ids) if shared else set(), doubtful)
        # at every time and length the claim's words can mean
        alone = self._held_open(self.evaluate(r.assumption_id, p, rest), p, rest)
        if alone.outcome is r.outcome:
            if not shared:
                return r if set(alone.record_ids) == set(r.record_ids) else alone
            names = ", ".join(fmt_key(k) for k in sorted(left))
            note = (
                f"The records on {names} are left out, as more than one person is confirmed to use "
                f"{'each' if len(left) > 1 else 'it'}. Read as the named person's, they give the "
                "same answer."
            )
            return alone.model_copy(update={"detail": f"{alone.detail} {note}".strip()})
        lines = [
            *(
                ["That reads each record on a shared account as the named person's"]
                if shared
                else []
            ),
            *(several_users(k, who) for k, who in sorted(shared.items())),
            *(doubtful_name(k, others) for k, others in sorted(doubtful.items())),
        ]
        return r.model_copy(
            update={
                "outcome": CheckOutcome.INCONCLUSIVE,
                "detail": f"{r.detail} {sentences(lines)}".strip(),
            }
        )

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
            return self._shared_accounts(
                self._held_open(self.evaluate(r.assumption_id, q, data), q, data), q, data
            )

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

    def _loose_time(self, r: CheckResult, p: AssumptionParams, data: CaseData) -> CheckResult:
        """The result for a claim whose words for its time leave room ("shortly after 9 p.m.",
        "at midnight on March 12", `loose_time`): a pass stands, and a fail stays open where
        another reading of the words passes. A count or an absence, which a wider range can turn
        either way, stays open where another reading of a time of day does not fail too, or for a
        pass where it fails or may: an absence or an "at most" left open there, or an "exactly"
        that names more records there than the claim says."""
        w = p.window
        said = loose_time.read(w.raw) if w is not None else None
        if w is None or said is None or self.name not in _DATED:
            return r
        wide = self.name in ("count", "absence")
        if wide and said.is_open:
            return r  # the filler gives these their open end: a record's, or the day's edge
        if r.outcome is CheckOutcome.INCONCLUSIVE or (r.outcome is CheckOutcome.PASS and not wide):
            return r

        def turns(got: CheckResult) -> bool:
            if r.outcome is CheckOutcome.FAIL:
                return got.outcome is CheckOutcome.PASS or (wide and got.outcome is not r.outcome)
            if got.outcome is not CheckOutcome.INCONCLUSIVE:
                return got.outcome is CheckOutcome.FAIL
            few = self.name == "absence" or p.count_op == "le"
            most = p.expected_count if p.count_op == "eq" else None
            return few or (most is not None and len(got.record_ids) > most)

        for other in loose_time.others(w):
            got = self.evaluate(r.assumption_id, p.model_copy(update={"window": other}), data)
            if not turns(got):
                continue
            if wide:
                ids: tuple[str, ...] = ()
                line = (
                    f'The claim\'s words "{said.words}" can mean another time, and read so this '
                    "check gives another result, so it does not settle the claim"
                )
            else:
                ids = tuple(got.record_ids)
                line = (
                    f'The claim\'s words "{said.words}" leave room for the time of '
                    f"{', '.join(ids)}, so it does not contradict the claim"
                )
            return r.model_copy(
                update={
                    "outcome": CheckOutcome.INCONCLUSIVE,
                    "detail": f"{r.detail} {sentences(line)}",
                    "record_ids": tuple(dict.fromkeys([*r.record_ids, *ids])),
                }
            )
        return r

    def _about_a_time(self, r: CheckResult, p: AssumptionParams, data: CaseData) -> CheckResult:
        """A fail left open where the claim calls its time approximate and the check does not fail
        with that time moved by up to half an hour (`loose_time.about`). A pass stands: it is on
        the range itself."""
        w = p.window
        if w is None or r.outcome is not CheckOutcome.FAIL or self.name not in _DATED:
            return r
        said = loose_time.about(w)
        if said is None:
            return r
        words, wide, narrow = said
        counts = self.name in ("count", "absence")  # one fails on the records it holds too many of
        window = narrow if counts else wide
        if window.start_utc > window.end_utc:
            return r  # one time alone: no narrower range is left
        got = self.evaluate(r.assumption_id, p.model_copy(update={"window": window}), data)
        if got.outcome is CheckOutcome.FAIL:
            return r
        if got.outcome is CheckOutcome.PASS and not counts:
            return self._left_open(
                r,
                f'The claim\'s words "{words}" leave room for the time of '
                f"{', '.join(got.record_ids)}, so it does not contradict the claim",
                list(got.record_ids),
            )
        return self._left_open(
            r,
            f'The claim\'s words "{words}" can mean another time, and read so this '
            "check gives another result, so it does not settle the claim",
            [],
        )

    def _rounded_length(self, r: CheckResult, p: AssumptionParams, data: CaseData) -> CheckResult:
        """A fail left open where the claim says a call's length in whole minutes or hours ("two
        minutes", "half an hour") and a call falls just short of it: 5% of it, at least 5 seconds,
        as filler 28 allows "just over two minutes". Whoever wrote it may have rounded up."""
        if r.outcome is not CheckOutcome.FAIL or p.duration_s is None or self.name not in _TIMED:
            return r
        low, high = p.duration_s
        if high - low + 1 not in _STEPS or low % (high - low + 1):
            return r  # to the second, or already a range: "about", "just over", "at least"
        slack = max(5, round(low * 0.05))
        near = p.model_copy(update={"duration_s": (max(1, low - slack), high)})
        windows = [p.window]
        if p.window is not None:
            windows += loose_time.others(p.window)
            if said := loose_time.about(p.window):
                windows.append(said[1])
        for window in windows:
            q = near.model_copy(update={"window": window})
            got = self.evaluate(r.assumption_id, q, data)
            if got.outcome is CheckOutcome.FAIL:
                continue
            short = [
                (rid, row[0])
                for rid in got.record_ids
                if (
                    row := data.conn.execute(
                        "SELECT duration_s FROM calls WHERE id = ?", (rid,)
                    ).fetchone()
                )
                and row[0] is not None
                and low - slack <= row[0] < low
            ]
            if not short:
                continue
            listed = ", ".join(f"{rid} ({s} s)" for rid, s in short)
            line = (
                f"The claim gives a round length, {low} s or more, and {listed} "
                f"{'is' if len(short) == 1 else 'are'} no more than {slack} s short of it, so it "
                "does not contradict the claim"
            )
            return self._left_open(r, line, [rid for rid, _ in short])
        return r

    def _left_open(self, r: CheckResult, line: str, ids: list[str]) -> CheckResult:
        return r.model_copy(
            update={
                "outcome": CheckOutcome.INCONCLUSIVE,
                "detail": f"{r.detail} {sentences(line)}",
                "record_ids": tuple(dict.fromkeys([*r.record_ids, *ids])),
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
