"""Where the open case stands, read once for a page: the claims that wait on the examiner in the
Claims page's own order, whether the verdicts are up to date, which of the nine steps is next, and
what the case holds.

Case overview, Set up and run, Audit progress, Report and Help all say what to do next. They read
it here, so they never name two different next steps, and the next claim is always the first one
under "Needs you" on Claims. Nothing here changes a case or decides anything.
"""

from __future__ import annotations

import sqlite3
from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from functools import cached_property

from core import pipeline
from core.audit import near_miss
from core.casework.cases import Ready
from core.contracts import ClaimStatus, EvidenceItem, EvidenceStatus, Stance
from core.ingest import tested
from core.review.status import (
    AGAINST,
    ClaimState,
    claim_sort_key,
    claim_states,
    needs_full_audit,
)
from ui import zone_question
from ui.pages import (
    NEEDS_YOU,
    VERDICT_GROUPS,
    ZONE_QUESTION,
    _verdict_group,
    decided_since,
    link,
    needs_you,
)
from ui.parts import count, listed, were_made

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
# where each step is done. Set up opens the step its address names (`open`)
HREF = {
    FILES: "/setup?open=files#files",
    AI: "/setup?open=model#model",
    CLAIMS: "/setup?open=claims#claims",
    PHONES: "/setup?open=owners#owners",
    AUDIT: "/setup?open=run#run",
    REVIEW: "/claims",
    RERUN: "/claims",
    CONFIRM: "/claims",
    SAVE: "/report",
}
# the question about each phone's time zone, on Case overview (ui/zone_question.py)
ZONES = f"/#{ZONE_QUESTION}"
# the setup step each readiness line belongs to (core/casework/cases.py Ready.step)
_READY = {"files": FILES, "model": AI, "claims": CLAIMS, "owners": PHONES}


# ---------------------------------------------------------------- one claim


def open_items(st: ClaimState) -> list[EvidenceItem]:
    """The claim's evidence that no expert has decided, as ClaimState counts it."""
    return [
        x
        for x in st.evidence
        if x.stance != Stance.IRRELEVANT
        and (st.last_reviewer.get(x.id) != "expert" or x.status == EvidenceStatus.OPEN)
        and not (x.stance in AGAINST and x.status == EvidenceStatus.DISMISSED)
    ]


def to_review(st: ClaimState) -> bool:
    """The claim waits on the examiner for more than a new run of the rules or of the audit: a
    record to decide, a near miss to answer, a proposed check, a withheld rationale, or a claim
    nothing could test whose verdict nobody has confirmed or set yet."""
    if not needs_you(st) or st.verdict_reviewed:  # a signed verdict waits at most for a new run
        return False
    asks = any(0 < p < NEEDS_YOU for p, _ in st.needs())
    return asks or st.css == "v-supai" or st.ai_dismissed > 0


_CHANGED = {
    "text": (" was reworded", "words"),
    "type": ("'s type was set back", "type"),
    "text and type": (" was reworded and its type set back", "words and type"),
}


def changed(st: ClaimState) -> tuple[str, str]:
    """What was done to the claim itself after the audit, to follow its name, and what of it that
    changed. Plain text."""
    return _CHANGED[st.changed]


_NOUN = {"msg": "message", "call": "call", "contact": "contact"}


def near_misses(*states: ClaimState) -> str:
    """ "1 near miss to answer", as the Claims page counts them; "" when none waits. Plain text."""
    n = sum(len(near_miss.groups(st.near_waiting)) for st in states)
    return f"{count(n, 'near miss', 'near misses')} to answer" if n else ""


def ask(st: ClaimState) -> str:
    """What waits on the examiner on this claim, in a few words ("2 records to decide"); "" when
    nothing does. Plain text."""
    items = open_items(st)
    records = {x.record_id for x in items}  # one can stand behind several parts of the claim
    if st.contradiction_found and st.open_contradicts:
        against = {x.record_id for x in items if st.to_confirm(x)}
        return f"{count(len(against), 'record')} to confirm or dismiss"
    if st.contradiction_found:
        return f"{count(len(st.agent_fails), 'failed check')} to confirm"
    if st.agent_waiting:
        return "A proposed check waits for your decision"
    near = near_misses(st)
    if st.untested and not st.verdict_reviewed:
        return f"Not tested: {near or 'check it yourself'}"
    if st.withheld_waiting:
        return f"{count(st.withheld_waiting, 'withheld rationale')} to acknowledge"
    if items and needs_you(st):
        kinds = {r.split(":", 1)[0] for r in records}
        noun = _NOUN.get(next(iter(kinds)), "record") if len(kinds) == 1 else "record"
        parts = len({x.assumption_id for x in items})
        said = f"{count(len(records), noun)} to decide"
        if near:
            return f"{near} and {said}"
        return f"{said}, for {parts} parts of the claim" if len(items) > len(records) else said
    if near:
        return near
    if st.edited_after_run:
        return f"Its {changed(st)[1]} changed: run the audit again"
    if st.stale:
        return "Re-run the verdicts"
    return "Check who used the phone" if st.owner_only and needs_you(st) else ""


def claim_href(st: ClaimState) -> str:
    return link("/claim", id=st.claim.id)


# ---------------------------------------------------------------- the case


@dataclass(frozen=True)
class Standing:
    """What a page needs to say where the case stands. ready: the set-up lines of
    core/casework/cases.py readiness, () when the caller has none."""

    run: dict | None  # the run on screen (core/pipeline.py view_run)
    states: tuple[ClaimState, ...]  # every claim, in the Claims page's order
    decided: tuple[str, ...]  # what was decided after the run, in words (pages.decided_since)
    ready: tuple[Ready, ...] = ()
    busy: bool = False  # an audit is running now
    rebuild: bool = False  # a change only a new full audit takes in (status.needs_full_audit)
    late: frozenset[str] = frozenset()  # phone reports that came in after it (came_after)
    # the phones whose time zone a result waits to be told of (ui/zone_question.py waits)
    zones: frozenset[str] = frozenset()
    cleared: bool = False  # the case had claims, and every one was removed

    @cached_property
    def waiting(self) -> tuple[ClaimState, ...]:
        """The claims Claims lists under "Needs you", the next one first."""
        return tuple(st for st in self.states if needs_you(st))

    @cached_property
    def to_review(self) -> tuple[ClaimState, ...]:
        return tuple(st for st in self.waiting if to_review(st))

    @property
    def need(self) -> str:
        """ "3 claims need you", and how many of them wait only because the verdict is out of date.
        The same number on every page, `waiting`; "" when none does. Plain text."""
        n, old = len(self.waiting), len(self.waiting) - len(self.to_review)
        if not n:
            return ""
        said = f"{count(n, 'claim')} {'needs' if n == 1 else 'need'} you"
        if not old:
            return said
        late = f"only because {'its verdict is' if old == 1 else 'their verdicts are'} out of date"
        if not self.to_review:
            return f"{said}, {late}"
        return f"{said}: {len(self.to_review):,} with something to decide, {old:,} {late}"

    @cached_property
    def judged(self) -> tuple[ClaimState, ...]:
        """The claims the run on screen gave a verdict."""
        return tuple(st for st in self.states if st.decision is not None and not st.incomplete)

    @cached_property
    def to_confirm(self) -> tuple[ClaimState, ...]:
        """The claims whose verdict the examiner has neither confirmed nor set, in the order
        Claims lists the verdicts (Contradicted, Unproven, Supported), then the document's."""
        groups = [g for g, _ in VERDICT_GROUPS]
        left = [st for st in self.judged if not st.verdict_reviewed]
        return tuple(
            sorted(
                left,
                key=lambda st: (groups.index(_verdict_group(st)), claim_sort_key(st.claim.id)),
            )
        )

    @property
    def partial(self) -> bool:
        """The audit on screen has not finished every claim."""
        return self.run is not None and bool(self.run.get("partial"))

    @property
    def empty(self) -> bool:
        """No audit has anything to show: none ran, or every claim it read was removed."""
        return self.run is None or not self.states

    @property
    def audited(self) -> bool:
        """An audit has finished, and every claim has its verdict from it."""
        return not self.empty and not self.partial and len(self.judged) == len(self.states)

    @cached_property
    def changed_since(self) -> bool:
        """Something the audit read was changed after it."""
        return self.rebuild or any(st.edited_after_run for st in self.judged)

    @cached_property
    def overtaken(self) -> bool:
        """Only a new full audit brings the verdicts up to date: a phone report or a claim was
        added, a claim was reworded, or a name, an account link, a phone's zone or an event changed
        after the audit."""
        if self.empty or self.partial:
            return False
        return bool(self.late) or self.changed_since or not self.audited

    @cached_property
    def again(self) -> bool:
        """One more audit is due: the verdicts are overtaken, or a result waits for an answer about
        a phone's zone (`zones`). The answer comes first then, and the audit after it. A result
        that waits puts no verdict out of date."""
        return self.overtaken or bool(self.zones and not self.empty and not self.partial)

    @cached_property
    def undecided(self) -> int:
        """The claims the AI proposed that nobody has accepted, reworded or removed yet. No audit
        can start while one waits (core/casework/cases.py readiness)."""
        return sum(1 for st in self.states if st.claim.status == ClaimStatus.PROPOSED)

    @cached_property
    def open_records(self) -> int:
        """The records nobody has decided, on any claim: support for a claim that is settled
        already may stay so. One read for two parts of a claim, or for two claims, once."""
        return len({x.record_id for st in self.states for x in open_items(st)})

    @property
    def settled_open(self) -> str:
        """ "2 records on settled claims are not decided"; "" when every record is. Plain text."""
        n = self.open_records
        are = "is" if n == 1 else "are"
        return f"{count(n, 'record')} on settled claims {are} not decided" if n else ""

    @property
    def made(self) -> str:
        """ "2 evidence decisions were made", by whichever expert; "" when none was. Plain text."""
        return were_made(self.decided)

    @property
    def undecided_wait(self) -> str:
        """ "2 proposed claims wait for you to check". Plain text."""
        n = self.undecided
        return f"{count(n, 'proposed claim')} {'waits' if n == 1 else 'wait'} for you to check"

    @property
    def why_changed(self) -> str:
        """What came in or changed after the last audit, in a sentence; "" when nothing did. A
        claim with no verdict may be new, or reworded, or put back. Plain text."""
        new = len(self.states) - len(self.judged)
        if new or self.late:
            added = [count(new, "claim")] if new else []
            if self.late:
                added.append(late_reports(self.late))
            said = listed(added)
            was = "was" if new + len(self.late) == 1 else "were"
            what = "added or changed" if new else "added"
            return f"{said[:1].upper()}{said[1:]} {was} {what} after the last audit."
        if self.changed_since:
            return (
                "A claim, a name, an account or what you said about a phone changed after the "
                "last audit."
            )
        return ""

    @property
    def why_again(self) -> str:
        """Why only a new audit brings the verdicts up to date, in whole sentences. Plain text."""
        waits = f"{self.zones_wait}." if self.zones else ""
        return " ".join(x for x in (self.why_changed, waits) if x)

    @property
    def zones_wait(self) -> str:
        """What waits for the examiner's answer about a phone's time zone. Plain text."""
        answer = "answer" if len(self.zones) == 1 else "answers"
        return f"Results wait for your {answer} about {zone_question.whose(self.zones)}"

    @cached_property
    def stale(self) -> bool:
        """The verdicts on screen do not hold something the examiner decided since."""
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
        settled = self.audited and not self.again and not self.busy
        if step == AUDIT:
            return settled
        if step == REVIEW:
            return settled and not self.to_review
        if step == RERUN:
            return settled and not self.to_review and not self.stale
        if step == CONFIRM:
            return self.done(RERUN) and bool(self.judged) and not self.to_confirm
        return False  # a report can always be saved again

    @cached_property
    def next_step(self) -> int:
        """The one step to do now. Before an audit, the first set-up step that is not done; a
        finished audit does not go back to one (the demo never chose where the AI runs). After it,
        whatever makes the verdicts current comes first, as the screen's banners put it, then the
        records, then the verdicts. When that is an audit, the claims proposed since come before
        it: it cannot start until they are decided."""
        if self.run is None and not self.busy:
            return next((s for s in (FILES, AI, CLAIMS, PHONES) if not self.done(s)), AUDIT)
        if self.empty and not self.busy:
            return CLAIMS  # every claim was removed, so there is nothing to audit or to confirm
        if self.busy or not self.done(AUDIT):
            asks = self.zones and not self.partial  # the answer about a phone's zone is first
            return CLAIMS if self.undecided and not self.busy and not asks else AUDIT
        if self.stale:
            return RERUN
        return next((s for s in (REVIEW, CONFIRM) if not self.done(s)), SAVE)

    @property
    def next_claim(self) -> ClaimState | None:
        """The claim the next step is about: the first to review, or the first to confirm."""
        if self.to_review:
            return self.to_review[0]
        return self.to_confirm[0] if self.to_confirm else None

    @property
    def decisions(self) -> int:
        """How many decisions on records are left, over the claims that wait."""
        return sum(len(open_items(st)) for st in self.to_review)


def standing(
    conn: sqlite3.Connection, ready: Iterable[Ready] = (), *, busy: bool = False
) -> Standing:
    """Read it once for a page: it goes through every claim of the case."""
    run = pipeline.view_run(conn)
    states = claim_states(conn, run=run)
    order = sorted(states, key=lambda st: (st.priority, claim_sort_key(st.claim.id)))
    return Standing(
        run=run,
        states=tuple(order),
        decided=tuple(decided_since(conn, run)) if run is not None else (),
        ready=tuple(ready),
        busy=busy,
        rebuild=run is not None and needs_full_audit(conn, run),
        late=came_after(conn, run),
        zones=frozenset() if busy else zone_question.waits(conn, run, states),
        cleared=not states and conn.execute("SELECT 1 FROM claims LIMIT 1").fetchone() is not None,
    )


# ---------------------------------------------------------------- the last audit


def audited_at(conn: sqlite3.Connection, run: Mapping[str, object] | None) -> tuple[str, str]:
    """When the audit started that gave the case its evidence, and when the rules last ran on it
    again ("" when they did not). Both as stored, in UTC."""
    if run is None:
        return "", ""
    started = str(run.get("started_at_utc") or "")
    row = conn.execute(
        "SELECT started_at_utc FROM pipeline_runs WHERE id = ?", (run.get("evidence_from_run"),)
    ).fetchone()
    return (str(row[0]), started) if row is not None else (started, "")


def came_after(conn: sqlite3.Connection, run: Mapping[str, object] | None) -> frozenset[str]:
    """The phone reports that came in after that audit started, by id. No verdict rests on them,
    and running the rules again does not change that: only an audit searches the records."""
    if run is None:
        return frozenset()
    return frozenset(
        id
        for (id,) in conn.execute(
            "SELECT id FROM sources WHERE kind != 'govdoc' AND imported_at_utc > ?",
            (audited_at(conn, run)[0],),
        )
    )


def late_reports(late: frozenset[str]) -> str:
    """ "a phone report", "2 phone reports": the ones no verdict rests on."""
    return "a phone report" if len(late) == 1 else f"{len(late):,} phone reports"


# ---------------------------------------------------------------- what the case holds


@dataclass(frozen=True)
class Held:
    """The files a case holds, in numbers."""

    documents: tuple[tuple[str, int], ...]  # each government document's title, pages with text
    reports: int  # phone reports, whatever tool made them
    messages: int
    calls: int
    curated: int  # of the reports: made by someone who chose what went in
    unknown: int  # of the reports: nothing says whether they hold everything
    untested: int  # of the reports: from an export format Mabillon was not tested with


def held(conn: sqlite3.Connection) -> Held:
    def one(sql: str) -> int:
        return int(conn.execute(sql).fetchone()[0])

    kinds = [
        r[0] for r in conn.execute("SELECT fidelity FROM sources WHERE kind != 'govdoc'").fetchall()
    ]
    return Held(
        documents=tuple(
            (str(title), int(pages))
            for title, pages in conn.execute(
                "SELECT d.title, COUNT(DISTINCT p.page) FROM govdocs d LEFT JOIN"
                " govdoc_paragraphs p ON p.govdoc_id = d.id GROUP BY d.id ORDER BY d.id"
            )
        ),
        reports=len(kinds),
        messages=one("SELECT COUNT(*) FROM messages"),
        calls=one("SELECT COUNT(*) FROM calls"),
        curated=kinds.count("curated_report"),
        unknown=kinds.count("unknown"),
        untested=sum(1 for c in tested.all_sources(conn) if not c.tested),
    )


# What the Timeline flags (core/timeline/check.py FLAGGED), said of one date and of several. As on
# the Timeline, it is where the record is, never that the document is wrong: a date can belong to
# another event in its sentence.
_DATES = (
    ("differs", "has its record at another time", "have their record at another time"),
    ("order", "gives another order than the records", "give another order than the records"),
    ("weekday", "names a weekday that is not its date's", "name a weekday that is not the date's"),
)


def flagged_dates(statuses: Iterable[str]) -> list[str]:
    """ "1 has its record at another time", "2 give another order than the records": the document's
    dates that the Timeline flags, by what each one is flagged for. Plain text."""
    n = Counter(statuses)
    return [f"{n[of]} {one if n[of] == 1 else many}" for of, one, many in _DATES if n[of]]


def coverage_limit(h: Held) -> str:
    """Why the phone reports cannot show that something is absent; "" when every one is a full
    extraction. Plain text."""
    if h.curated:
        which = (
            "The phone report is"
            if h.reports == 1
            else "Both phone reports are"
            if h.curated == h.reports == 2
            else f"All {h.reports} phone reports are"
            if h.curated == h.reports
            else f"{h.curated} of {h.reports} phone reports {'is' if h.curated == 1 else 'are'}"
        )
        one = h.curated == 1
        return (
            f"{which} curated: whoever made {'it' if one else 'them'} chose which records went in, "
            f"so {'it' if one else 'they'} cannot show that something is absent."
        )
    if h.unknown:
        which = (
            "the phone report holds"
            if h.reports == 1
            else f"{h.unknown} of {h.reports} phone reports {'holds' if h.unknown == 1 else 'hold'}"
        )
        one = h.unknown == 1
        return (
            f"Mabillon cannot tell whether {which} every record, so {'it' if one else 'they'} "
            "cannot show that something is absent."
        )
    return ""
