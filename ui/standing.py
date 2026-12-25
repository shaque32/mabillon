"""Where the open case stands, read once for a page: the claims that wait on the examiner in the
Claims page's own order, whether the verdicts are up to date, and which of the nine steps is next.

Case overview, Set up and run, Audit progress, Report and Help all say what to do next. They read
it here, so they never name two different next steps, and the next claim is always the first one
under "Needs you" on Claims. Nothing here changes a case or decides anything.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterable
from dataclasses import dataclass
from functools import cached_property

from core import pipeline
from core.casework.cases import Ready
from core.review.status import STALE, ClaimState, claim_sort_key, claim_states
from ui.pages import decided_since, link, needs_you

# the nine steps of a case, named the same wherever they are listed
FILES, AI, CLAIMS, PHONES, AUDIT, REVIEW, RERUN, CONFIRM, SAVE = range(1, 10)
STEPS = {
    FILES: "Files",
    AI: "Where the AI runs",
    CLAIMS: "Claims",
    PHONES: "Who used each phone",
    AUDIT: "Run the audit",
    REVIEW: "Review the records",
    RERUN: "Re-run verdicts",
    CONFIRM: "Confirm each verdict",
    SAVE: "Save the report",
}
# the setup step each readiness line belongs to (core/casework/cases.py Ready.step)
_READY = {"files": FILES, "model": AI, "claims": CLAIMS, "owners": PHONES}


@dataclass(frozen=True)
class Standing:
    """What a page needs to say where the case stands. ready: the set-up lines of
    core/casework/cases.py readiness, () when the caller has none."""

    run: dict | None  # the run on screen (core/pipeline.py view_run)
    states: tuple[ClaimState, ...]  # every claim, in the Claims page's order
    decided: tuple[str, ...]  # what was decided after the run, in words (pages.decided_since)
    ready: tuple[Ready, ...] = ()
    busy: bool = False  # an audit is running now

    @cached_property
    def waiting(self) -> tuple[ClaimState, ...]:
        """The claims that need the examiner, the next one first, as Claims lists them."""
        return tuple(st for st in self.states if needs_you(st))

    @cached_property
    def to_review(self) -> tuple[ClaimState, ...]:
        """The waiting claims with something to look at or decide, beyond a re-run."""
        return tuple(st for st in self.waiting if st.explain_lines() != [STALE])

    @cached_property
    def judged(self) -> tuple[ClaimState, ...]:
        """The claims the run on screen gave a verdict, in the Claims page's order."""
        return tuple(st for st in self.states if st.decision is not None and not st.incomplete)

    @cached_property
    def to_confirm(self) -> tuple[ClaimState, ...]:
        """The claims whose verdict the examiner has neither confirmed nor set, in the order of
        the document."""
        left = [st for st in self.judged if not st.verdict_reviewed]
        return tuple(sorted(left, key=lambda st: claim_sort_key(st.claim.id)))

    @property
    def partial(self) -> bool:
        """The audit on screen has not finished every claim."""
        return self.run is not None and bool(self.run.get("partial"))

    @property
    def audited(self) -> bool:
        """An audit has finished, and every claim has its verdict from it."""
        return self.run is not None and not self.partial and len(self.judged) == len(self.states)

    @cached_property
    def stale(self) -> bool:
        """The verdicts on screen do not hold something the examiner changed since."""
        if self.run is None or self.partial:
            return False
        return bool(self.decided) or any(st.stale for st in self.judged)

    def is_ready(self, step: int) -> bool:
        """A set-up step is done: every one of its lines is met."""
        lines = [r for r in self.ready if _READY.get(r.step) == step]
        return bool(lines) and all(r.ok for r in lines)

    def done(self, step: int) -> bool:
        if step in (FILES, AI, CLAIMS, PHONES):
            return self.is_ready(step)
        if step == AUDIT:
            return self.audited
        reviewed = self.audited and not self.to_review
        if step == REVIEW:
            return reviewed
        if step == RERUN:
            return reviewed and not self.stale
        if step == CONFIRM:
            return reviewed and not self.stale and bool(self.judged) and not self.to_confirm
        return False  # a report can always be saved again

    @cached_property
    def next_step(self) -> int:
        """The one step to do now. Before an audit, the first set-up step that is not done; an
        audit that ran without a step (the demo never chose where the AI runs) does not go back
        to it. After it, a re-run comes before more records, as today's screens put it."""
        if self.run is None and not self.busy:
            return next((s for s in (FILES, AI, CLAIMS, PHONES) if not self.done(s)), AUDIT)
        if self.busy or not self.audited:
            return AUDIT
        if self.stale:
            return RERUN
        return next((s for s in (REVIEW, CONFIRM) if not self.done(s)), SAVE)

    @property
    def next_claim(self) -> ClaimState | None:
        """The claim the next step is about: the first to review, or the first to confirm."""
        if self.to_review:
            return self.to_review[0]
        return self.to_confirm[0] if self.to_confirm else None


def standing(
    conn: sqlite3.Connection, ready: Iterable[Ready] = (), *, busy: bool = False
) -> Standing:
    """Read it once for a page: it goes through every claim of the case."""
    run = pipeline.view_run(conn)
    states = [] if run is None else claim_states(conn, run=run)
    order = sorted(states, key=lambda st: (st.priority, claim_sort_key(st.claim.id)))
    return Standing(
        run=run,
        states=tuple(order),
        decided=tuple(decided_since(conn, run)) if run is not None else (),
        ready=tuple(ready),
        busy=busy,
    )


def claim_href(st: ClaimState) -> str:
    return link("/claim", id=st.claim.id)
