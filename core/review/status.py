"""What each claim needs from the expert, read from the case database. Read-only.

The review screen (ui/) and the report (core/report/) both use this module, so they always say
the same thing about a claim.

The display label comes from the stored verdict (rules.py decided it) plus the review state of
the evidence that verdict was decided on. It never upgrades a verdict:
- "Supported (expert-confirmed)" only when rules.py stored supported_basis 'confirmed'.
- "Supported (AI-reviewed)" for supported_basis 'ai_reviewed'. Rules 0.2.0 never produce it,
  but if a later rule version does, it never displays as confirmed.
- "Supported by the records (code checks)" for supported_basis 'checked' (rules 0.5.0, rule
  3c'): every core assumption passed its deterministic checks; no model label, no reviewer.
- "Supported (reviewed by counsel)" for supported_basis 'counsel_reviewed' (rules 0.5.0): some
  support rests on a lawyer's acceptance. Work product; it never displays as confirmed.
- "Support found: do you agree?" when the verdict is unproven and supporting evidence on the
  claim has no expert decision yet (the AI reviewer accepted it, or nobody reviewed it). It reads
  as Mabillon's finding put to the expert, never as a verdict: the verdict stays unproven, and under
  rules 0.2.0 an AI acceptance alone never makes a claim supported; the expert decides.
- "Contradiction found, confirm to finalize" when the verdict is unproven and a contradicting
  item on a core assumption has no expert decision yet. Under rules 0.3.0 a model's
  "contradicts" counts only once an expert accepts it, so this is the step that finalizes the
  verdict: one confirm (with the expert's reason) makes the claim contradicted on the next
  verdict run. It takes precedence over "Support found", since an open contradiction blocks
  supported anyway. Under rules 0.4.0 the same holds for a failed check on a core assumption
  the testability step proposed (`agent_fails`, core/audit/testability.py): it counts once the
  expert confirms that failure, and the expert may reject the agent's proposal instead.
- "Labeling incomplete" when the run shown is an audit that has not finished (still running, or
  stopped) and has not finished this claim. Such a claim has no verdict and no evidence on
  screen or in the report; it appears for review only once all its candidates are labeled.

Withheld rationales (core/review/withheld.py): `withheld` lists the claim's evidence items whose
model rationale uses a forbidden word, with whether the expert has acknowledged each. It never
changes the label or the verdict; it adds a step to needs(), and the verdict cannot be confirmed
or overridden until every one is acknowledged.

Which run: pipeline.view_run(), the same run for the screen and the report.
"""

from __future__ import annotations

import json
import re
import sqlite3
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field

from core import pipeline, zones
from core.audit import near_miss, zone_hold
from core.audit.assumptions import asks_the_records
from core.audit.checks.count import ONE_SIDE_SILENT
from core.claims.safe_type import TYPE_BACK_ACTION
from core.contracts import (
    Assumption,
    AssumptionKind,
    CheckOutcome,
    CheckResult,
    Claim,
    ClaimType,
    EvidenceItem,
    EvidenceStatus,
    Stance,
    SupportedBasis,
    Verdict,
    VerdictDecision,
)
from core.ingest.govdoc import page_break_note, whole_text
from core.review import account_names, device_names
from core.review import withheld as withheld_rationales
from core.review.owner_rule import owner_rule_alone
from core.review.withheld import Withheld


def _count(n: int, noun: str) -> str:
    """'1 record', '2 records': a count with its noun in the right number."""
    return f"{n} {noun}{'' if n == 1 else 's'}"


NO_ANSWER_SHOWN = 10  # the records with no usable answer a claim lists; the audit log has all
NO_ANSWER_MORE = "And {n} more, listed in the audit log's entry for this claim."


def no_answer_line(n: int) -> str:
    """What the claim's page and the report say over the records the AI gave no usable answer
    about. One question asks about one record and one part of the claim, so another part may have
    its answer: the line speaks of a question, never of the whole record."""
    what, one = _count(n, "record"), n == 1
    return (
        f"The AI gave no usable answer to a question about {what} for this claim, so the audit may "
        f"have missed what {'it says' if one else 'they say'}. Read {'it' if one else 'them'} "
        "yourself:"
    )


SUPPORTED_AI = "Supported (AI-reviewed)"
SUPPORTED_CHECKED = "Supported by the records (code checks)"
SUPPORTED_COUNSEL = "Supported (reviewed by counsel)"
SUPPORTED_EXPERT = "Supported (expert-confirmed)"
AWAITING_EXPERT = "Support found: do you agree?"
CONTRADICTION_FOUND = "Contradiction found, confirm to finalize"
# what the expert does about it, worded the same on the screen and in the report
CONFIRM_STEP = (
    "Mabillon found {n} record(s) it reads as contradicting a core assumption. Confirm each one "
    "you agree with, giving your reason, to finalize the verdict as contradicted; dismiss the "
    "rest."
)
# what the expert does about a failed check on an agent's assumption (rules 0.4.0)
AGENT_FAIL_STEP = (
    "{checks} failed on an assumption the testability agent proposed and an examiner "
    "accepted. A failure there counts only once you confirm it, since the agent may have named "
    "the wrong phone or time window. Confirm each failure you agree with, giving your reason, "
    "to finalize the verdict as contradicted, or reject the agent's proposal so the next audit "
    "does not use it."
)


def agent_fail_step(n: int) -> str:
    """AGENT_FAIL_STEP for n waiting failures, the count in the right number."""
    return AGENT_FAIL_STEP.format(checks=_count(n, "check"))


# what the expert does about a named near miss (rules 0.9.0, rule 1c; core/audit/near_miss.py)
NEAR_RECORD_STEP = (
    "Mabillon found {n} close to what the claim says, but not the same. This decides nothing by "
    "itself. Say on the claim page whether the claim is about {it} and wrong about it."
)
NEAR_DATE_STEP = (
    "The claim writes a date with the wrong day of the week. This decides nothing by itself, but "
    "the claim cannot be supported while it stands. Say on the claim page whether the claim's "
    "date is wrong as written."
)
# what a supported "exchanged messages" claim leaves open (rules 0.10.0, rule 3e')
TWO_WAY_OPEN = (
    "Still open: the count of a message from each side. {why} This verdict rests on the evidence "
    "{who} accepted, not on this count."
)
ONE_SIDE_ONLY = (
    "The records searched do not show a message from each side, which does not mean one was never "
    "sent."
)
NOT_SETTLED = "Its check did not settle it from the records."
# what the claim search left for the expert on an unproven claim (rules 0.12.0, rule 5)
PARTS_STEP = (
    "The AI proposed a reading of the records for {n} of this claim. Check each against its "
    "records on the claim page, then accept it, reject it or decide it yourself."
)
AGENT_STEP = (
    "Proposed by agent: the testability agent proposed assumptions that would make this claim "
    "testable. Accept or reject them on the claim page; nothing is used until you accept."
)
# the step a withheld rationale adds, worded the same on the screen and in the report
WITHHELD_STEP = (
    "{n} model rationale(s) withheld: each uses a word Mabillon does not print. Read each "
    "item's record and quote yourself, then acknowledge it; the verdict cannot be confirmed or "
    "overridden until you do."
)
NOT_AUDITED = "Not audited"
LABELING_INCOMPLETE = "Labeling incomplete"
NOT_TESTED = "Unproven, not tested"
RULES_PENDING = "Unproven (rules not written yet)"

AGAINST = (Stance.CONTRADICTS, Stance.COMPLICATES)

# Why an unproven claim is unproven, in plain words: one line per kind of core assumption the
# rules found not covered. Read from the stored verdict's coverage; it decides nothing. The
# overview and the report print the same words. Each line says only that the part is not
# established, never why in detail (the rule reasons do that) and never that something did not
# happen.
GAP_TOPICS: dict[AssumptionKind, str] = {
    AssumptionKind.MEANING: "Meaning of words",
    AssumptionKind.IDENTITY: "Who is behind an account",
    AssumptionKind.EVENT: "Event or role",
    AssumptionKind.TIME: "Time",
    AssumptionKind.COMPLETENESS: "Search coverage",
}
OTHER_RULE = (
    "Other verdict rule",
    "No coverage gap; another verdict rule keeps it unproven. The rule's reasons are listed "
    "with the claim.",
)
# rules 0.8.0, rule 3c'': every core assumption passed its checks, but one names a person only a
# phone-owner stipulation ties to the phone, and no supporting record waits for the expert
OWNER_ONLY = (
    "Phone owner, not user",
    "Its checks pass, but it names a person only through the phone-owner stipulation, and whose "
    "phone it is does not say who used it. No supporting record waits for your review: check "
    "who used the phone yourself. It stays unproven until you accept a supporting record.",
)
# a verdict that a later change made out of date, by the step that puts it right: a decision on its
# records or its checks needs only the rules again, anything an audit reads needs a full audit
# (changed_since_audit)
# rule 5: the page re-runs the verdicts after a decision, and a new audit keeps those that fit
PARTS_UNREAD = "The last verdict run did not read what was decided on its parts. Re-run verdicts."
STALE = (
    "Not current",
    "Something this verdict rests on changed after the run. Re-run the verdicts to see what is "
    "still not established.",
)
STALE_AUDIT = (
    "Not current",
    "Something the audit reads changed after it, so its checks may no longer hold. Run the full "
    "audit again to see what is still not established.",
)
GAP_TEXT: dict[AssumptionKind, str] = {
    AssumptionKind.MEANING: "What the words mean, as the claim reads them, is not established.",
    AssumptionKind.IDENTITY: "The identity link the claim states is not established.",
    AssumptionKind.EVENT: "The event or role the claim states is not established.",
    AssumptionKind.TIME: "The time the claim states is not established.",
    AssumptionKind.COMPLETENESS: (
        "What the claim states about the records is not established by the searches; the "
        "searches and each source's coverage are listed with the claim."
    ),
}


@dataclass
class ClaimState:
    claim: Claim
    where: str  # "page 1, paragraph 4"
    name: str  # what the screen and report call it: "¶4.2" for a proposed claim, else its id
    paragraph_text: str | None
    run_id: str | None
    decision: VerdictDecision | None
    assumptions: list[Assumption] = field(default_factory=list)
    checks: list[CheckResult] = field(default_factory=list)
    evidence: list[EvidenceItem] = field(default_factory=list)
    # evidence id -> 'ai' or 'expert' for the latest review row; absent when never reviewed
    last_reviewer: dict[str, str] = field(default_factory=dict)
    ai_accepted: int = 0  # supporting items the AI reviewer accepted, no expert decision yet
    open_support: int = 0  # supporting items nobody has reviewed
    ai_dismissed: int = 0  # supporting items the AI reviewer dismissed, no expert decision yet
    open_against: int = 0  # other contradicting or complicating items with no expert decision
    # contradicting items on a core assumption with no expert decision (rule 1b, rules 0.3.0)
    open_contradicts: int = 0
    # how many records those of open_support and open_contradicts are: one record can be read
    # against several parts of the claim, an item for each
    support_records: int = 0
    contradict_records: int = 0
    expert_decided: int = 0
    decided_after_run: bool = False  # an expert decided one of its items after the run
    edited_after_run: bool = False  # the expert changed the claim text or type after the run
    type_changed: bool = False  # of the two, the type (core/review/actions.set_type_back)
    text_changed: bool = False  # and the text: one claim can have both changed
    # something else the audit reads changed after it, for every claim (changed_since_audit)
    case_changed_after_run: bool = False
    unlabeled: str | None = None  # why the run did not send this claim's evidence to the model
    # the records the model gave no usable answer about for this claim, on any part of it
    no_answer: Sequence[str] = ()
    not_tested: str | None = None  # why nothing was checked: the claim got no core assumption
    incomplete: bool = False  # the run shown has not finished labeling this claim
    # the testability step proposed assumptions for this untested claim and no expert has
    # accepted or rejected them yet (core/audit/testability.py; the claim page's card)
    agent_waiting: bool = False
    # parts of the claim the audit's claim search answered that no expert has decided yet
    # (core/audit/parts_of_claim.py)
    parts_waiting: int = 0
    # decisions on its parts that may change the verdict and that the shown run did not read
    parts_unread: bool = False
    # failed checks on a core assumption the shown audit took from the testability step that no
    # expert has confirmed (rules 0.4.0, rule 1a): each keeps the claim unproven until confirmed
    agent_fails: list[CheckResult] = field(default_factory=list)
    # check id -> testability.seen_sha256 of each, the token its confirm form carries
    agent_seen: dict[str, str] = field(default_factory=dict)
    # rule 1c (rules 0.9.0): what the checks almost matched, with the expert's answer on each
    near: list[near_miss.NearMiss] = field(default_factory=list)
    # evidence items whose rationale is withheld for a forbidden word (core/review/withheld.py)
    withheld: list[Withheld] = field(default_factory=list)

    @property
    def no_answer_shown(self) -> tuple[Sequence[str], int]:
        """The records with no usable answer that the claim lists, and how many more there are."""
        return self.no_answer[:NO_ANSWER_SHOWN], max(0, len(self.no_answer) - NO_ANSWER_SHOWN)

    @property
    def withheld_waiting(self) -> int:
        """Withheld rationales the expert has not acknowledged yet."""
        return sum(1 for w in self.withheld if not w.acknowledged)

    @property
    def awaiting_expert(self) -> bool:
        return (
            self.decision is not None
            and self.decision.verdict == Verdict.UNPROVEN
            and self.decision.override_note is None
            and (self.ai_accepted + self.open_support) > 0
        )

    def to_confirm(self, item: EvidenceItem) -> bool:
        """A contradicting item on a core assumption with no expert decision: confirming it
        (accepting it) finalizes the verdict as contradicted (rule 1b)."""
        if item.stance != Stance.CONTRADICTS or item.status == EvidenceStatus.DISMISSED:
            return False
        if self.last_reviewer.get(item.id) == "expert" and item.status != EvidenceStatus.OPEN:
            return False
        return any(a.id == item.assumption_id and a.is_core for a in self.assumptions)

    @property
    def contradiction_found(self) -> bool:
        return (
            self.decision is not None
            and self.decision.verdict == Verdict.UNPROVEN
            and self.decision.override_note is None
            and (self.open_contradicts > 0 or bool(self.agent_fails))
        )

    def confirm_steps(self) -> list[str]:
        """What the expert does to finalize a contradiction found, worded the same on the screen
        and in the report: the contradicting items, then the failed checks on agent assumptions."""
        if not self.contradiction_found:
            return []
        out = [CONFIRM_STEP.format(n=self.contradict_records)] if self.open_contradicts else []
        if self.agent_fails:
            out.append(agent_fail_step(len(self.agent_fails)))
        return out

    def open_steps(self) -> list[str]:
        """What a supported verdict leaves open, worded the same on the screen and in the report.
        Rule 3e' (rules 0.10.0) puts a count of a message from each side in place of a sender on
        a claim that two sides exchanged messages. A reviewer's accepted item covers that count
        when its check did not pass (rule 2d leaves this claim out), so it can read Supported while
        the phone shows one side only."""
        d = self.decision
        if (
            d is None
            or d.verdict != Verdict.SUPPORTED
            or d.override_note is not None
            or self.claim.claim_type != ClaimType.COMMUNICATION
            or any(a.is_core and a.kind is AssumptionKind.IDENTITY for a in self.assumptions)
        ):
            return []
        two_way = {a.id for a in self.assumptions if a.is_core and a.params.each_way}
        counts = [c for c in self.checks if c.assumption_id in two_way and c.check_name == "count"]
        settled = {c.assumption_id for c in counts if c.outcome is CheckOutcome.PASS}
        if not two_way - settled:
            return []
        silent = any(ONE_SIDE_SILENT in c.detail for c in counts)
        who = "counsel" if d.supported_basis is SupportedBasis.COUNSEL_REVIEWED else "an expert"
        return [TWO_WAY_OPEN.format(why=ONE_SIDE_ONLY if silent else NOT_SETTLED, who=who)]

    @property
    def near_waiting(self) -> list[near_miss.NearMiss]:
        """The near misses that wait for the expert's answer: on an unproven verdict nobody
        overrode. Beside any other verdict they are still shown, and can still be answered."""
        d = self.decision
        if d is None or d.verdict != Verdict.UNPROVEN or d.override_note is not None:
            return []
        return [n for n in self.near if n.answer is None]

    def near_steps(self) -> list[str]:
        """What the expert does about them, worded the same on the screen and in the report."""
        waiting = self.near_waiting
        n = len({n.check.record_ids for n in waiting if not n.is_date})
        it = "it" if n == 1 else "one of them"
        out = [NEAR_RECORD_STEP.format(n=_count(n, "record"), it=it)] if n else []
        return out + ([NEAR_DATE_STEP] if any(n.is_date for n in waiting) else [])

    @property
    def untested(self) -> bool:
        """No core assumption asked the records anything, so nothing was checked; an expert's
        override, or their word that the claim's own date is wrong (rule 1c), says otherwise."""
        return (
            self.not_tested is not None
            and self.decision is not None
            and self.decision.verdict != Verdict.CONTRADICTED
            and self.decision.override_note is None
            and not self.decision.cited_part_ids  # rule 5b: an expert decided every part of it
        )

    @property
    def stale(self) -> bool:
        """Something the verdict rests on changed after the run: an evidence decision, the claim
        text, or anything else the audit reads (changed_since_audit), which marks every claim."""
        return self.decided_after_run or self.needs_audit

    @property
    def needs_audit(self) -> bool:
        """Only a new full audit brings the verdict up to date: a re-run of the rules reuses the
        audit's checks, and what they read has changed."""
        return self.edited_after_run or self.case_changed_after_run

    @property
    def changed(self) -> str:
        """What the expert changed in the claim itself after the run (edited_after_run): its text,
        its type, or both."""
        if not self.type_changed:
            return "text"
        return "text and type" if self.text_changed else "type"

    def _explainable(self) -> bool:
        """An unproven verdict nobody overrode, whose stored coverage is still current."""
        d = self.decision
        return not (
            d is None
            or d.verdict != Verdict.UNPROVEN
            or d.override_note is not None
            or self.incomplete
            or self.untested
            or self.stale
            or pipeline.RULES_PENDING_REASON in d.reasons
        )

    def gaps(self) -> list[AssumptionKind]:
        """The kinds of core assumption the stored verdict found not covered, in claim order, for
        an unproven verdict nobody overrode. Each is "not established" whatever else waits on the
        expert. Empty for any other claim, and while the verdict is stale."""
        if not self._explainable():
            return []
        d = self.decision
        if d is None:
            return []
        uncovered = {cv.assumption_id for cv in d.coverage if not cv.covered}
        out: list[AssumptionKind] = []
        for a in self.assumptions:
            if a.is_core and a.id in uncovered and a.kind not in out:
                out.append(a.kind)
        return out

    def explain_lines(self) -> list[tuple[str, str]]:
        """(topic, text) lines for the overview and the report: "Not current" for any verdict
        nobody overrode that a later change made stale; else for an unproven claim one line per
        gap, or, when every core assumption is covered and nothing waits on the expert, one line
        pointing to the other rule that holds it."""
        if self.not_current:
            return [STALE_AUDIT if self.needs_audit else STALE]
        kinds = self.gaps()
        if kinds:
            return [(GAP_TOPICS[k], GAP_TEXT[k]) for k in kinds]
        if self._explainable() and not (
            self.awaiting_expert or self.contradiction_found or self.near_waiting
        ):
            return [OWNER_ONLY if self.owner_only else OTHER_RULE]
        return []

    @property
    def not_current(self) -> bool:
        """The claim reads "Not current": a later change made its verdict stale, and nobody
        overrode it."""
        d = self.decision
        return (
            self.stale
            and d is not None
            and d.override_note is None
            and not (self.incomplete or self.untested)
            and pipeline.RULES_PENDING_REASON not in d.reasons  # nothing was decided
        )

    @property
    def owner_only(self) -> bool:
        """Rule 3c'' (rules 0.8.0) alone holds this unproven verdict: its checks pass, but it
        names a person only through a phone-owner stipulation, and no other rule (3e, 3d) holds
        it too, since an accepted record would not lift that one (Claude duet on e764eda)."""
        return self._explainable() and owner_rule_alone(
            self.decision.reasons  # type: ignore[union-attr]
        )

    @property
    def label(self) -> str:
        if self.incomplete:
            return LABELING_INCOMPLETE
        if self.untested:
            return NOT_TESTED
        return verdict_label(self.decision, self.awaiting_expert, self.contradiction_found)[0]

    @property
    def css(self) -> str:
        if self.incomplete:
            return "v-unp"
        return verdict_label(self.decision, self.awaiting_expert, self.contradiction_found)[1]

    @property
    def settled_by_check(self) -> str:
        """For a claim whose evidence the audit sent to no model, since a check had decided it: what
        the check found, and who changed the verdict when it is no longer that contradiction. The
        claim page and the report print this and never the run's own note, which names a rule and a
        command (pipeline.settled_by_check). "" for any other claim. Plain text."""
        d = self.decision
        if not self.unlabeled or d is None:
            return ""
        failed = "A check on the phone records failed on a core part of this claim, so the "
        if d.verdict == Verdict.CONTRADICTED and not self.stale:
            return f"{failed}verdict rules contradict it whatever the evidence says."
        then = " An expert set the verdict instead." if d.override_note is not None else ""
        return f"{failed}audit contradicted it.{then}"

    @property
    def verdict_reviewed(self) -> bool:
        return self.decision is not None and self.decision.confirmed_by is not None

    def needs(self) -> list[tuple[int, str]]:
        """(priority, what the expert should do), most urgent first. Empty when done."""
        out: list[tuple[int, str]] = []
        if self.incomplete:
            return [
                (
                    8,
                    "Labeling incomplete: the audit has not finished this claim. It appears for "
                    "review once all its candidates are labeled.",
                )
            ]
        if self.decision is None:
            return [(8, "Not audited yet. Run the audit to check this claim.")]
        if self.edited_after_run:
            changed = f"Claim {self.changed} changed after the audit."
            out.append((0, f"{changed} Run the full audit again."))
        if self.untested and self.agent_waiting:
            out.append((1, AGENT_STEP))
        if self.parts_waiting and self.decision.verdict == Verdict.UNPROVEN:
            out.append((1, PARTS_STEP.format(n=_count(self.parts_waiting, "part"))))
        elif self.untested and not self.verdict_reviewed:  # confirmed or overridden: it is done
            out.append(
                (
                    1,
                    "Not tested: no check Mabillon could set up settles this claim. Check it "
                    "yourself, then confirm or override the verdict.",
                )
            )
        if self.withheld_waiting:
            out.append((1, WITHHELD_STEP.format(n=self.withheld_waiting)))
        more = self.decision.verdict == Verdict.SUPPORTED  # already carried; review is optional
        if self.contradiction_found:
            out.append((1, f"{CONTRADICTION_FOUND}. {' '.join(self.confirm_steps())}"))
        out += [(1, step) for step in self.near_steps()]
        if self.ai_accepted:
            out.append(
                (
                    5 if more else 1,
                    f"{_count(self.ai_accepted, 'supporting item')} the AI reviewer accepted. "
                    "Accept the ones you agree with and dismiss the rest.",
                )
            )
        if self.open_support:
            out.append(
                (
                    5 if more else 2,
                    f"Mabillon found {_count(self.support_records, 'record')} it reads as support. "
                    "Check each one: accept the ones you agree with and dismiss the rest.",
                )
            )
        # who used the phone is said where people are set up; a signed verdict took it into account
        if (self.owner_only and not self.verdict_reviewed) and not (
            self.gaps() or self.awaiting_expert or self.contradiction_found or self.open_against
        ):
            out.append((2, OWNER_ONLY[1]))
        against = self.open_against + (0 if self.contradiction_found else self.open_contradicts)
        if against:
            out.append((3, f"{_count(against, 'contradicting or complicating item')} to review."))
        if self.parts_unread and not self.needs_audit:
            out.append((4, PARTS_UNREAD))
        elif self.decided_after_run:
            step = "Run the full audit again." if self.needs_audit else "Re-run verdicts."
            out.append((4, f"Something was decided after the last verdict run. {step}"))
        if self.ai_dismissed:
            out.append(
                (
                    5,
                    f"{_count(self.ai_dismissed, 'supporting item')} the AI reviewer dismissed. "
                    "You have not reviewed them.",
                )
            )
        if not self.verdict_reviewed:
            out.append((6, "Verdict not yet confirmed or overridden by you."))
        return sorted(out)

    @property
    def priority(self) -> int:
        n = self.needs()
        return n[0][0] if n else 9


def verdict_label(
    decision: VerdictDecision | None, awaiting: bool = False, contradiction: bool = False
) -> tuple[str, str]:
    """(display text, css class) for a stored verdict. contradiction: an unproven claim has a
    contradicting item on a core assumption that waits for the expert's confirm."""
    if decision is None:
        return NOT_AUDITED, "v-unp"
    if decision.override_note is not None:
        return f"{decision.verdict.value.capitalize()} (expert override)", _css(decision.verdict)
    if decision.verdict == Verdict.SUPPORTED:
        if decision.supported_basis == SupportedBasis.CONFIRMED:
            return SUPPORTED_EXPERT, "v-sup"
        if decision.supported_basis == SupportedBasis.CHECKED:
            return SUPPORTED_CHECKED, "v-supchk"
        if decision.supported_basis == SupportedBasis.COUNSEL_REVIEWED:
            return SUPPORTED_COUNSEL, "v-supcou"
        return SUPPORTED_AI, "v-supai"
    if pipeline.RULES_PENDING_REASON in decision.reasons:
        return RULES_PENDING, "v-unp"
    if decision.verdict == Verdict.UNPROVEN and contradiction:
        return CONTRADICTION_FOUND, "v-confirm"
    if decision.verdict == Verdict.UNPROVEN and awaiting:
        return AWAITING_EXPERT, "v-await"
    return decision.verdict.value.capitalize(), _css(decision.verdict)


def _css(v: Verdict) -> str:
    return {Verdict.SUPPORTED: "v-sup", Verdict.CONTRADICTED: "v-con"}.get(v, "v-unp")


def last_reviewers(conn: sqlite3.Connection, ids: list[str]) -> dict[str, str]:
    """evidence id -> reviewer_kind of its latest review row."""
    out: dict[str, str] = {}
    for eid in ids:
        r = conn.execute(
            "SELECT reviewer_kind FROM evidence_reviews WHERE evidence_id = ?"
            " ORDER BY seq DESC LIMIT 1",
            (eid,),
        ).fetchone()
        if r is not None:
            out[eid] = r[0]
    return out


def _where(conn: sqlite3.Connection, paragraph_id: str) -> tuple[str, str | None]:
    para = conn.execute(
        "SELECT page, para_no, label, text FROM govdoc_paragraphs WHERE id = ?", (paragraph_id,)
    ).fetchone()
    if para is None:
        return "paragraph not found", None
    pages = sorted(
        {r[0] for r in conn.execute(
            "SELECT b.page FROM govdoc_paragraphs a JOIN govdoc_paragraphs b"
            " ON b.govdoc_id = a.govdoc_id AND b.para_no = a.para_no WHERE a.id = ?",
            (paragraph_id,),
        )}
    )  # fmt: skip
    # a paragraph across a page break names every page it is printed on
    on = f"pages {pages[0]} to {pages[-1]}" if len(pages) > 1 else f"page {para[0]}"
    where = f"{on}, paragraph {para[2] if para[2] else '#' + str(para[1])}"
    note = page_break_note(conn, paragraph_id)  # shown on the claim page and in the report
    if note:
        where += f" ({note})"
    return where, whole_text(conn, paragraph_id)  # all of it, across a page break


def claim_name(conn: sqlite3.Connection, claim_id: str, paragraph_id: str) -> str:
    """A short name for the screen and the report. Proposed claims have ids like
    'claim:para:<hash>:1:7:2' (core/claims/extract.py); they are named by the paragraph's printed
    label and their number in it, "¶6.2". Claims the expert numbered keep their own id."""
    prefix = f"claim:{paragraph_id}:"
    if not claim_id.startswith(prefix) or not claim_id[len(prefix) :].isdigit():
        return claim_id
    r = conn.execute(
        "SELECT para_no, label FROM govdoc_paragraphs WHERE id = ?", (paragraph_id,)
    ).fetchone()
    if r is None:
        return claim_id
    return f"\u00b6{r[1] if r[1] else '#' + str(r[0])}.{claim_id[len(prefix) :]}"


def claim_names(conn: sqlite3.Connection, claim_ids: list[str] | set[str]) -> list[str]:
    """claim_name for each id, in document order (page, paragraph, number), for messages."""
    named: list[tuple[tuple, str]] = []
    for cid in claim_ids:
        r = conn.execute("SELECT paragraph_id FROM claims WHERE id = ?", (cid,)).fetchone()
        name = claim_name(conn, cid, r[0]) if r else cid
        named.append((claim_sort_key(cid), name))
    return [n for _k, n in sorted(named)]


def signoff(conn: sqlite3.Connection, decision: VerdictDecision) -> list[str]:
    """Who signed this verdict off, in words, with the time from the audit log: "Verdict confirmed
    by Dana Reyes, 2026-11-04 01:20 UTC." Empty when nobody did. After an override, a line for
    each expert who confirmed it since. A sign-off a re-run kept has the time it was made at, not
    the re-run's. Distinct from "expert-confirmed", which says the expert accepted its supporting
    evidence."""
    if not decision.confirmed_by:
        return []
    entries: dict[object, list[tuple[str, str, str, dict]]] = {}
    for action, at_utc, actor, payload in conn.execute(
        "SELECT action, at_utc, actor, payload_json FROM audit_log WHERE action IN"
        " ('verdict.confirm', 'verdict.override', 'verdict.carry') ORDER BY seq"
    ):
        p = json.loads(payload)
        entries.setdefault(p.get("verdict_id"), []).append((action, str(at_utc), str(actor), p))
    how = "confirmed" if decision.override_note is None else "overridden"
    at, since = "", {}  # since: who confirmed the override, and when, the latest first
    left = entries.pop(decision.id, [])
    while left:
        action, when, actor, p = left.pop()
        if action == "verdict.carry":  # what was signed is on the verdict it was kept from
            if "kept" not in how:
                how += " (kept from the earlier run: nothing it rests on changed)"
            left = entries.pop(p.get("from_verdict_id"), [])
        elif "override_by" in p:
            since.setdefault(actor, when)
        else:
            at = when
            break
    signed = [(how, decision.confirmed_by, at)]
    signed += [("confirmed", who, when) for who, when in reversed(since.items())]
    return [
        f"Verdict {what} by {who.removeprefix('expert:')}"
        + (f", {when[:16].replace('T', ' ')} UTC." if when else ".")
        for what, who, when in signed
    ]


def claim_sort_key(claim_id: str) -> tuple:
    """Document order for claim ids: numbers inside an id compare as numbers, so a claim in
    paragraph 10 comes after one in paragraph 7 ('claim:para:<hash>:1:7:2' and 'C7' alike)."""
    return tuple(
        (0, int(part), "") if part.isdigit() else (1, 0, part)
        for part in re.split(r"(\d+)", claim_id)
        if part
    )


def edited_after(conn: sqlite3.Connection, since: str) -> set[str]:
    out: set[str] = set()
    for (payload,) in conn.execute(
        "SELECT payload_json FROM audit_log WHERE action = 'claim.status' AND at_utc > ?", (since,)
    ):
        p = json.loads(payload)
        if p.get("text") is not None:
            out.add(p["claim_id"])
    return out


def type_changed_after(conn: sqlite3.Connection, since: str) -> set[str]:
    """Claims whose type the expert set back after `since` (core/review/actions.set_type_back)."""
    return {
        json.loads(payload)["claim_id"]
        for (payload,) in conn.execute(
            "SELECT payload_json FROM audit_log WHERE action = ? AND at_utc > ?",
            (TYPE_BACK_ACTION, since),
        )
    }


HOLDINGS = (
    "Mabillon checks claims against records on the phones. When no check settles one, "
    "compare the claim with what this case holds:"
)


def case_holdings(conn: sqlite3.Connection) -> list[str]:
    """One line per imported extraction source, with the devices it holds, exactly as imported.

    Shown next to a claim Mabillon could not test, so the expert can check a claim about the
    case's own material ("based on extraction reports for two phones") against it at a glance.
    """
    devices: dict[str, list[str]] = {}
    for source_id, label, model, os_version in conn.execute(
        "SELECT source_id, label, model, os_version FROM devices ORDER BY id"
    ):
        what = model or label
        devices.setdefault(source_id, []).append(f"{what}, {os_version}" if os_version else what)
    out = []
    for sid, kind, fidelity, extraction, name, sha in conn.execute(
        "SELECT id, kind, fidelity, extraction_type, file_name, sha256 FROM sources"
        " WHERE kind != 'govdoc' ORDER BY id"
    ):
        held = "; ".join(devices.get(sid, [])) or "no device recorded"
        out.append(
            f"{name}: {held} ({kind.replace('_', ' ')}, {fidelity.replace('_', ' ')}, "
            f"{extraction.replace('_', ' ')} extraction, SHA-256 {sha[:12]}…)"
        )
    return out


def claim_states(
    conn: sqlite3.Connection, include_removed: bool = False, run: dict | None = None
) -> list[ClaimState]:
    """One state per claim, in claim id order, against pipeline.view_run() unless run is given."""
    run = pipeline.view_run(conn) if run is None else run
    edited = edited_after(conn, run["started_at_utc"]) if run else set()
    retyped = type_changed_after(conn, run["started_at_utc"]) if run else set()
    changed = case_changed_after(conn, run) if run else False
    waiting = agent_waiting(conn, run)
    agent = _agent(conn, run)
    return [
        _state(conn, c, run, edited, retyped, changed, waiting, agent)
        for c in pipeline.load_claims(conn, include_removed)
    ]


def claim_state(conn: sqlite3.Connection, claim_id: str) -> ClaimState | None:
    run = pipeline.view_run(conn)
    edited = edited_after(conn, run["started_at_utc"]) if run else set()
    retyped = type_changed_after(conn, run["started_at_utc"]) if run else set()
    changed = case_changed_after(conn, run) if run else False
    for c in pipeline.load_claims(conn, include_removed=True):
        if c.id == claim_id:
            return _state(
                conn, c, run, edited, retyped, changed, agent_waiting(conn, run), _agent(conn, run)
            )
    return None


def agent_waiting(conn: sqlite3.Connection, run: dict | None) -> frozenset[str]:
    """Claims with a testability proposal in the run's audit that no expert has decided."""
    from core.audit import testability

    return frozenset(c for c, x in testability.proposals(conn, run).items() if x.decided is None)


@dataclass(frozen=True)
class _Agent:
    """Read once per page: the testability proposals the shown audit used (rules 0.4.0's
    agent_proposed), and the claims whose verdict an agent decision after the run may change:
    a confirmed failed check, or a rejection of the proposal that undoes an earlier confirm
    (testability.confirmed_fails), so a verdict re-run would no longer count that failure."""

    accepted: dict[str, tuple[list[str], str]] = field(default_factory=dict)
    confirmed_after: frozenset[str] = frozenset()
    # the claims an answer on a near miss after the run may change (rules 0.9.0, rule 1c)
    near_after: frozenset[str] = frozenset()
    # the claim search's parts no expert has decided, by claim, and the claims whose verdict the
    # last decision on a part after the run changes (rules 0.12.0, rule 5)
    parts_waiting: dict[str, int] = field(default_factory=dict)
    parts_after: frozenset[str] = frozenset()


def _agent(conn: sqlite3.Connection, run: dict | None) -> _Agent:
    from core.audit import parts_of_claim, testability

    if run is None:
        return _Agent()
    confirmed: set[str] = set()
    later: set[str] = set()
    for action, at, p in conn.execute(
        "SELECT action, at_utc, payload_json FROM audit_log WHERE action IN (?, ?) ORDER BY seq",
        (testability.CONFIRM_ACTION, testability.REJECT_ACTION),
    ):
        cid = str(json.loads(p).get("claim_id"))
        after = at > run["started_at_utc"]
        if action == testability.CONFIRM_ACTION:
            confirmed.add(cid)
            if after:
                later.add(cid)
        elif cid in confirmed:  # a rejection clears the confirms before it
            confirmed.discard(cid)
            if after:
                later.add(cid)
    return _Agent(
        testability.accepted_in(conn, run),
        frozenset(later),
        near_miss.answered_after(conn, run),
        *parts_of_claim.standing(conn, run),
    )


def audit_start(conn: sqlite3.Connection, run: Mapping[str, object]) -> str:
    """When the full audit started that gave the run its assumptions, searches and checks: the
    run itself, or for a re-run of the rules the audit it took them from. As stored, in UTC."""
    started = str(run.get("started_at_utc") or "")
    source = run.get("evidence_from_run")
    if not source or source == run.get("run_id"):
        return started
    row = conn.execute(
        "SELECT started_at_utc FROM pipeline_runs WHERE id = ?", (source,)
    ).fetchone()
    return str(row[0]) if row else started


def came_after(conn: sqlite3.Connection, run: Mapping[str, object] | None) -> frozenset[str]:
    """The phone reports that came in after that audit started, by id. No verdict rests on them,
    and running the rules again does not change that: only an audit searches the records."""
    if run is None:
        return frozenset()
    return frozenset(
        id
        for (id,) in conn.execute(
            "SELECT id FROM sources WHERE kind != 'govdoc' AND imported_at_utc > ?",
            (audit_start(conn, run),),
        )
    )


# What a full audit reads beside the records: the log entries that change it, and what each one
# changed, in words. The filler, the searches and the checks all read these, so a re-run of the
# rules, which reuses what they gave, would decide on what no longer holds. A proposed link counts
# too: it confirms nothing, but it widens what the audit searches.
AUDIT_READS: tuple[tuple[str, str], ...] = (
    ("stipulation.%", "who used a phone changed"),
    ("identity.%", "an account's link to a person changed"),
    ("person.%", "a person or their other names changed"),
    (device_names.ACTION, "a phone's names changed"),
    (account_names.ACTION, "an account's names changed"),
    (zones.GIVEN_ACTION, "a phone's time zone changed"),
    (zone_hold.ANSWER_ACTION, "a phone's time zone changed"),  # the checks hold results by it
    ("case.event.%", "an event the document defines changed"),
)
REPORT_ADDED = "a phone report was added"


def changed_since_audit(conn: sqlite3.Connection, run: Mapping[str, object]) -> list[str]:
    """What changed after the full audit the run's checks come from, of all such an audit reads
    beside the records, in words and each said once: case-wide, so read once for all claims.
    Empty when a re-run of the rules is enough. A change to one claim's own text or type is not
    here (edited_after, type_changed_after): a re-run leaves that claim out."""
    since = audit_start(conn, run)
    said = [
        words
        for action, words in AUDIT_READS
        if conn.execute(
            "SELECT 1 FROM audit_log WHERE action LIKE ? AND at_utc > ?"
            # somebody who left with their phone's statement: that changed, and is said already
            " AND json_extract(payload_json, '$.user_of') IS NULL LIMIT 1",
            (action, since),
        ).fetchone()
    ]
    if came_after(conn, run):
        said.append(REPORT_ADDED)
    return list(dict.fromkeys(said))


def changes_said(conn: sqlite3.Connection, run: Mapping[str, object]) -> str:
    """The same as one list in words, "" for none: "who used a phone changed, a phone's names
    changed and a phone report was added". The pages, the report, the refused re-run and the
    command line all say it this way."""
    *first, last = changed_since_audit(conn, run) or [""]
    return f"{', '.join(first)} and {last}" if first else last


def case_changed_after(conn: sqlite3.Connection, run: Mapping[str, object]) -> bool:
    """Only a new full audit brings the run's verdicts up to date (changed_since_audit)."""
    return bool(changed_since_audit(conn, run))


def _state(
    conn: sqlite3.Connection,
    claim: Claim,
    run: dict | None,
    edited: set[str],
    retyped: set[str],
    changed: bool = False,
    waiting: frozenset[str] = frozenset(),
    agent: _Agent | None = None,
) -> ClaimState:
    where, ptext = _where(conn, claim.paragraph_id)
    items = (run or {}).get("manifest", {}).get(claim.id)
    decision = pipeline.load_verdict(conn, claim.id, run["run_id"]) if run and items else None
    st = ClaimState(
        claim=claim,
        where=where,
        name=claim_name(conn, claim.id, claim.paragraph_id),
        paragraph_text=ptext,
        run_id=run["run_id"] if run else None,
        decision=decision,
    )
    order = (run or {}).get("claim_order") or ()
    if (run or {}).get("partial") and claim.id in order and decision is None:
        st.incomplete = True
    if not items or decision is None:
        return st
    st.case_changed_after_run = changed
    st.unlabeled = (run or {}).get("unlabeled", {}).get(claim.id)
    st.no_answer = (run or {}).get("no_answer", {}).get(claim.id) or ()
    st.assumptions = pipeline.load_assumptions(conn, items["assumptions"])
    if not asks_the_records(st.assumptions):
        # Runs before this was recorded have no reason stored; the claim is untested either way.
        st.not_tested = (run or {}).get("not_tested", {}).get(claim.id) or pipeline.NOT_TESTED
        st.agent_waiting = claim.id in waiting
    st.checks = pipeline.load_checks(conn, items["checks"])
    st.near = near_miss.shown(conn, claim.id, st.assumptions, st.checks)
    agent = agent or _Agent()
    if claim.id in agent.accepted and any(c.outcome is CheckOutcome.FAIL for c in st.checks):
        from core.audit import testability

        st.agent_fails = testability.awaiting(
            conn, agent.accepted, claim.id, st.assumptions, st.checks
        )
        st.agent_seen = {
            c.id: testability.seen_sha256(agent.accepted[claim.id], c) for c in st.agent_fails
        }
    st.evidence = pipeline.load_evidence(conn, items["evidence"])
    st.last_reviewer = last_reviewers(conn, [e.id for e in st.evidence])
    st.withheld = withheld_rationales.for_items(conn, st.evidence)
    read: dict[Stance, set[str]] = {Stance.SUPPORTS: set(), Stance.CONTRADICTS: set()}
    for e in st.evidence:
        if e.stance == Stance.IRRELEVANT:
            continue
        expert = st.last_reviewer.get(e.id) == "expert"
        if expert and e.status != EvidenceStatus.OPEN:
            st.expert_decided += 1
            continue
        if e.stance == Stance.SUPPORTS:
            if e.status == EvidenceStatus.AI_ACCEPTED:
                st.ai_accepted += 1
            elif e.status == EvidenceStatus.DISMISSED:
                st.ai_dismissed += 1
            else:
                st.open_support += 1
                read[Stance.SUPPORTS].add(e.record_id)
        elif e.stance in AGAINST and e.status != EvidenceStatus.DISMISSED:
            if st.to_confirm(e):
                st.open_contradicts += 1
                read[Stance.CONTRADICTS].add(e.record_id)
            else:
                st.open_against += 1
    st.support_records = len(read[Stance.SUPPORTS])
    st.contradict_records = len(read[Stance.CONTRADICTS])
    if st.evidence:
        marks = ",".join("?" * len(st.evidence))
        later = conn.execute(
            "SELECT COUNT(*) FROM evidence_reviews WHERE reviewer_kind = 'expert'"  # noqa: S608
            f" AND decided_at_utc > ? AND evidence_id IN ({marks})",
            (run["started_at_utc"], *[e.id for e in st.evidence]),  # type: ignore[index]
        ).fetchone()[0]
        st.decided_after_run = later > 0
    st.parts_unread = claim.id in agent.parts_after and not (
        st.decision and st.decision.override_note is not None
    )
    st.decided_after_run = (
        st.decided_after_run
        or st.parts_unread
        or claim.id in agent.confirmed_after | agent.near_after
    )
    st.type_changed = claim.id in retyped
    st.text_changed = claim.id in edited
    st.edited_after_run = st.text_changed or st.type_changed
    st.parts_waiting = agent.parts_waiting.get(claim.id, 0)
    return st


def queue(conn: sqlite3.Connection) -> list[ClaimState]:
    """Claims sorted by what needs the expert most, then by claim id."""
    return sorted(claim_states(conn), key=lambda s: (s.priority, claim_sort_key(s.claim.id)))
