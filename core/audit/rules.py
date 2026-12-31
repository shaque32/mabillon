"""Verdict rules. HUMAN-OWNED (Arsh). Agents: do not modify.

decide_verdict() is the only place a claim gets a verdict. It reads its arguments and writes
nothing: coverage is worked out here on every call and returned on the decision, never stored
back on an assumption. Every number of a rule below is cited by the reasons it produces.

Inputs are filtered first: assumptions, evidence and checks that belong to another claim are
ignored (and the reasons say how many). An evidence item's status is its latest review
(open, ai_accepted, counsel_accepted, accepted, dismissed); its tier is the tier of the
record and never says whether it was reviewed.

Rule 1. Contradiction. The claim is CONTRADICTED if any core assumption has
    (a) a deterministic check that failed, except a count that failed on too many records once
        an expert has dismissed the extra ones (rule 3g, rules 0.11.0), or
    (b) a contradicting evidence item that an expert or counsel accepted, or
    (c) a named near miss that an expert confirmed (rules 0.9.0, Arsh, 2026-12-24).
    A named near miss is an inconclusive result of a check in _NEAR_MISS:
        - nearest_record: no other check on the core assumption passed or failed, and one record
          says nearly what the claim says. The result names it and how the two differ. When they
          differ in time, it is given only if the extraction itself records the phone's time zone,
          and it states the zone used, where the zone came from and the time as stored.
        - claim_weekday: the claim writes a weekday and a full date, and that date was another
          day of the week. This is calendar arithmetic and names no record.
    It counts only once an expert confirms that exact result: the claim is about this record, or
    this date, and is wrong about it (confirmed_near). Counsel's or the AI reviewer's word is
    not enough. Until then it contradicts nothing. An unconfirmed nearest_record blocks nothing;
    an unconfirmed claim_weekday blocks SUPPORTED (rule 3d), because the claim as written is
    wrong about its own date. The caller passes the ids an expert confirmed exactly as shown.
    A failed check on an assumption an agent proposed (agent_proposed: the testability step's,
    core/audit/testability.py, in the claim only because an examiner accepted the proposal)
    counts under (a) only once an expert confirms that failure (confirmed_fails) (rules 0.4.0,
    Arsh, 2026-10-28: an accepted wrong phone or time window must not turn a true claim
    CONTRADICTED by itself). Until then the claim stays UNPROVEN, the failure blocks SUPPORTED
    (rule 3d), and the screen and the report say "Contradiction found, confirm to finalize".
    The caller passes both sets: ids of this claim's assumptions an agent proposed, and ids of
    failed checks an expert confirmed exactly as they failed. Left empty, every failed check
    counts, as in 0.3.0.
    A model's or the AI reviewer's "contradicts" that no expert accepted does not count (rules
    0.3.0, Arsh, 2026-10-19, PR #90 URGENT FIX: on the signed probe set the local 14B scored 58%
    contradicts precision against a bar of 90%). The claim stays UNPROVEN, the item blocks
    SUPPORTED until the expert dismisses it (rule 3d), and the screen and the report say
    "Contradiction found, confirm to finalize". It counts once the expert (or counsel) accepts it.
    The one way back for an unaccepted label is _AUTO_CONTRADICT, a versioned set of claim
    types, EMPTY in 0.3.0. For a claim type in it, an item not dismissed whose record is
    observed or derived, or that the AI reviewer accepted, counts again (the 0.2.2 rule), except
        - on a meaning assumption (Arsh, 2026-10-07, decision 2: only a failed check or an
          accepted item can contradict a meaning), and
        - on an assumption whose deterministic checks all passed (at least one ran): a model
          label cannot overrule a passed check (Arsh, 2026-10-14, rules 0.2.1; case01 Mac run,
          where the 14B read the receiving phone's copy of a message the sender check had
          passed as contradicting it).
    A claim type enters _AUTO_CONTRADICT only after a recorded probe run of the local labeler
    meets the signed bars for that type (contradicts precision >= 0.90, supports recall >= 0.90,
    0 moved traps shown as supports, with Wilson intervals), and with Arsh's sign-off on the
    entry. The entry names that probe run, and every report prints it.

Rule 2. Coverage of one core assumption. It is covered when, and only when, one of these holds:
    (a) every deterministic check on it passed (at least one ran) -> tier derived;
    (b) an expert accepted a supporting item on it whose record is observed or derived
        -> tier confirmed;
    (b') counsel (a named defense lawyer, reviewer 'counsel:<name>') accepted a supporting item
        on it whose record is observed or derived -> tier counsel_reviewed (rules 0.5.0,
        Arsh, 2026-11-06, option B: work product, never shown as expert-confirmed);
    (c) the AI reviewer accepted a supporting item on it whose record is observed or derived,
        and its kind is in _AI_MAY_COVER -> tier ai_reviewed. For the alpha that set is EMPTY,
        so AI review alone covers nothing (Arsh, 2026-10-07, decision 6: on his signed probe
        set the best local model, Qwen3-14B, still accepted 3 overreach traps, and the bar is
        0). The AI reviewer still sorts evidence for the expert. Event assumptions (a message or
        call happened, with these words) may return to the set only once a local model accepts
        0 overreach traps on the signed probe set, and that change bumps RULE_VERSION.
        Even then, AI review never covers an identity, time, completeness or meaning
        assumption: the AI reviewer never confirms identity, timing is computed by a check,
        silence has no quote to verify, and what words mean is interpretation for an expert
        (Arsh, 2026-10-07, decision 5; red-team R09, R18, R19; C06 and C20).
    (d) An assumption that states a number (count_op) is different (rules 0.11.0, Arsh, 2026-12-25):
        one accepted record does not show how many there are. An item on it counts as support,
        under (b), (b'), (c) and rule 3c, only when the count check names its record. When the
        count check did not pass, accepted items cover the number only when their records make
        it: N or more for "at least N"; for "exactly N", N of them, with every other record the
        check names dismissed by an expert. Where a message from each side is needed too
        (each_way), the accepted records must hold one from each side. They never cover "at
        most N". An expert can still override the verdict.
        This does not touch a claim that messages were exchanged and that states no number of
        its own (each_way, "at least" 2 or fewer): there one accepted message still covers the
        count, as for rule 3e', and the screen and the report say what is still open.
    Never covered by: a model label nobody accepted, an item the reviewer or expert dismissed,
    an inferred record (a machine translation, even when accepted; C17 is a known miss,
    Arsh, 2026-10-07, decision 4), an inconclusive check, or an assumption's stored tier.
    An assumption that names a person is not covered while that person's only device_owner
    stipulation is unconfirmed: ownership counts once an expert confirms it (decision 3).

Rule 3. SUPPORTED needs all of:
    (a) the claim has at least one core assumption;
    (b) every core assumption is covered (rule 2);
    (c) at least one supporting item on a core assumption, whose record is observed and whose
        label an expert or counsel accepted (CLAUDE.md: never SUPPORTED on a model label
        alone). An AI acceptance does not satisfy this while _AI_MAY_COVER is empty
        (decision 6). Or, for a claim type in _CODE_MAY_SUPPORT only (rule 3c', 0.5.0, Arsh,
        2026-11-06, option C): every core assumption is covered by passing checks (tier
        derived, rule 2a), at least one passing check on a core assumption names the records
        it rests on, and no core assumption is an "exactly N" count (the count check passes
        one on a curated report, which may leave records out; Greptile review, #228). No model
        label and no reviewer is used, and the basis is checked. Rule 3c'' (0.8.0, Arsh,
        2026-12-15): rule 3c' does not carry a claim with a core assumption (who sent it,
        when, how many) naming a person whom a confirmed device_owner stipulation covers:
        the stipulation says whose phone it is, not who used it when the message was sent or
        the call placed. Such a claim needs an expert's (or counsel's) acceptance of its
        support. A claim whose core assumptions name only phones, accounts or numbers, or
        people no device_owner stipulation covers, is not affected;
    (d) no complicating item that is not dismissed, no counting contradiction and no failed
        check on any assumption of the claim, core or not. Rule 3d' (0.6.0, Arsh, 2026-11-21):
        when rule 3c' carries the claim, no expert or counsel accepted a supporting item on it,
        and it has a core identity assumption, a complicating item that no reviewer accepted, on
        a core time assumption whose checks all passed and named their records, does not block;
        the time check computed that time from the records, and who the claim is about passed
        its own checks. Rule 3d'' (0.7.0, Arsh): the same holds for a claim with no core
        identity assumption when no core assumption names a person (it names only accounts,
        numbers or the phone), so no shared-account doubt is left for an identity check to
        settle. The reasons list the item for the expert. A complicating item that the
        AI reviewer, counsel or an expert accepted, or one on any other assumption, identity
        included, still blocks;
    (e) the core assumptions include the kind the claim type turns on: identity for a
        communication claim (who sent it: C16's shared account) or an identity claim, a
        meaning assumption for a content-meaning claim, completeness for an absence or count
        claim, time for a timing claim. A claim whose hard part was never made an assumption
        is not tested, whatever else is covered. Rule 3e' (0.10.0, Arsh, 2026-12-24): a
        communication claim that two sides "exchanged messages" singles out no sender, so a core
        completeness assumption that needs at least one message each way (each_way) is its central
        point in place of an identity one: its check passes only on a message from each side. When
        a core assumption of such a claim names a person, rule 3c' does not carry it: who used an
        account is for an expert (or counsel), who must accept its support;
    (f) for identity, role and content-meaning claims, no core assumption is covered by AI
        review alone (a role template may be an event assumption, but who directed whom is
        interpretation). Rules 2c, 3e and 3f: Arsh, 2026-10-07, decision 5;
    (g) no core count is disputed (rules 0.11.0, Arsh, 2026-12-25). When an expert dismissed a
        supporting item on a record the count check counted, and accepted no other supporting
        item on that record, the expert has said that the record does not belong. The count is
        then read again on the records that are left:
        - a count that passed: "exactly N" no longer stands; "at least N" stands while N or more
          are left; "at most N" stands. Where a message from each side is needed (each_way), one
          from each side must be left too;
        - a count that failed, because the records are more than "exactly N" or "at most N"
          allows: it still contradicts the claim while more than N are left. With N or fewer
          left it no longer does (rule 1a), because finding fewer records than a claim states
          contradicts nothing. The claim is then UNPROVEN, never SUPPORTED: an expert who finds
          that the rest prove it can override the verdict. When every counted record was
          dismissed the count still contradicts: that is what an expert does who means that no
          record supports a wrong number, not that the phone holds no such record.
        Dismissing a record that was not counted changes nothing, and neither does the AI
        reviewer's dismissal.
    How rules 2d and 3g read the records: records that repeat one another's words and time, and
    so may be one message stored twice, count as one; a record shows a side only when the source
    says whether the phone's owner sent it, and no copy of it says otherwise. The caller passes
    the ids of the items an expert dismissed (expert_dismissed) and, for each count check, what
    the source says of each counted record (counted). A record the caller leaves out counts for
    nothing in rule 3g.
    supported_basis, in this order (0.5.0):
        confirmed         an expert accepted the cited support, and no core assumption is
                          covered by counsel or the AI reviewer alone;
        checked           rule 3c' holds: the claim rests on code checks, and no item
                          accepted by counsel or the AI reviewer is cited;
        counsel_reviewed  some cited support or coverage rests on counsel, none on the AI
                          reviewer alone;
        ai_reviewed       otherwise. Under decision 6 nothing reaches it; the path stays for
                          when AI coverage returns.
    Reports show each basis differently, and counsel_reviewed never shows or exports as
    confirmed. A human decision always overrides the AI reviewer, and an expert's decision
    overrides counsel's (core/review/actions.py refuses a counsel review over an expert one),
    through the item's latest review.

Rule 4. Otherwise UNPROVEN, with a reason naming each core assumption left uncovered.

Rule 5. The parts of the claim (rules 0.12.0, Arsh, 2026-12-29). The claim search copies the claim
    into parts and proposes, for each, what the records show: shown, differs, confirm (shown once
    one thing outside the records is confirmed in the case) or open. That is a model's proposal and
    decides nothing. The caller passes the parts of the claim's latest answer with the decisions
    on them (claim_parts). Passed empty, every claim decides as without this rule.
    An answer shows and contradicts nothing unless it still stands: its parts together hold every
    word of the claim as it is now, each once, and code's checks still pass on every part
    (core/audit/claim_answer.py: quotes, searches run again, times, numbers).
    Who decides. A decision belongs to one part exactly as the reviewer saw it: its id is the hash
    of the claim's text, its words, finding, records and their content, searches and what they
    returned. A part that changes is a new part, and nobody has decided it.
        accept    an expert or counsel: the finding is right, on the records shown. Counsel's
                  stands only where no expert decided.
        reject    an expert: it is wrong. The part then has no finding.
        overrule  an expert, who says what it really is (shown, differs or open) and writes why in
                  their own words. No button does it: nobody can settle an open part by "yes".
    One question, for an expert only: "Are these records about the same event?", once, of all the
    parts as they stand. The reasons give the answer, and every overruling, as the expert's own.
    The latest decision stands. The conditions marked * are not asked of a part an expert overruled:
    it rests on the expert's word. The AI reviewer decides nothing here.
    No decision here confirms whose an account is or a phone's time zone; those are separate steps.
    So these are never shown: a part that says who somebody is, who an account belongs to, or who
    used or controlled it; and, until an expert confirms it in the case, a part that waits: a
    "confirm" part (held_by), a part that names a person or a role ("CW-1", "the BUYER") that nobody
    has tied to a record it rests on (untied_people), and a part that rests on a time of day or a
    day on a phone whose time zone is not settled (zones_unknown): nobody states it, or only the
    phone's file does and no examiner has answered "Yes, it kept this zone" (the phone-zone rule,
    signed 2026-12-25). "No, it was in another zone" and "I don't know" keep the part waiting.
    Rules 5a and 5b are read only when rules 1 to 4 leave the claim UNPROVEN.
    (a) CONTRADICTED when a part differs, accepted or overruled to that, and cites an observed
        record, unless:
        - the record may not be the claim's: an expert dismissed it from the claim's count, or
          dismissed what said that it contradicts, or accepted it as support where only counsel
          accepted the difference; or an expert rejected or found open another part that rests on
          it; or, *, records show the other parts and none of them is this one, and no expert has
          said that they are about the same event;
        - any part of the claim waits: the record may be another person's, or of another hour;
        - the claim's "not", "never" or "no" stands in another part: only the record of what the
          claim denies contradicts it, not a detail that differs;
        - * the part states a number, and no search found more than that. Fewer contradict nothing;
        - the claim has a count check, and what it counted, less what an expert dismissed, is not
          more than the claim says (rules 2d and 3g decide a number).
    (b) SUPPORTED when every part is shown, and accepted by an expert or counsel, and:
        - * each part rests on an observed record, or on a search whose answer the files can carry;
          and on none that an expert dismissed as support, or that code says differs (rule 1c);
        - * a part that says how many, none or first rests on such a search, and the search found
          so: that number (repeats counted or not; at least that many for "at least"), or nothing
          for a "no", having looked for no word the claim does not say. "Earliest" and "final"
          count as a first. No search shows an "only", "alone", "every" or "always", a word that
          denies in another way ("refused", "denied", "unpaid"), or a number code cannot read
          ("dozens", "almost 20"): they rest on an expert's own word. At least one part of every
          count or absence claim rests on such a search;
        - * one record stands under every part, or an expert says that they are about the same
          event. "On March 3" shown by one message and "he wrote 'bring two'" by another are each
          shown, and the claim is not. No answer links a search that found nothing;
        - some part rests on an observed record or such a search, and not on an expert's word alone;
        - rules 2d and 3g do not hold the number the claim states against it;
        - nothing stands against the claim on any assumption: no failed check, no contradicting or
          complicating item that is not dismissed (all that blocks under rule 3d, and a label that
          rule 3d' sets aside: that holds for code checks, not for parts), and no person whose
          ownership of a phone is unconfirmed.
        The basis is confirmed when an expert decided every part, else counsel_reviewed, which
        never shows as confirmed. The decision cites the parts (cited_part_ids).
    (c) Otherwise UNPROVEN, and the reasons name each part and each condition that holds it back.
    (d) What code settles stays: SUPPORTED by checks alone (rule 3c'), and CONTRADICTED by rules
        1a to 1c, which an expert overrides, not a part. The reasons name a part a person decided
        the other way. Support that rests on people's acceptances of the evidence (rule 3, confirmed
        or counsel_reviewed) also needs an answer that stands with every part shown and accepted;
        the other conditions of 5b are not asked of it. It is confirmed only when experts decided
        every part and the evidence.

Rules are versioned. Bump RULE_VERSION on every change; every VerdictDecision records it.
0.2.2 (Arsh, 2026-10-15, PR #66) changes no rule above. It marks that time ranges are read
differently (core/audit/assumption_filler.py): "after March 3" starts on March 4, and offsets
("two days after") and weekdays that are not the date's are refused. Verdicts decided under
0.2.1 can differ.
0.3.0 (Arsh, 2026-10-19) changes rule 1b as above: only an expert-accepted contradiction counts
unless the claim type is in _AUTO_CONTRADICT. A claim decided CONTRADICTED under 0.2.x on an
unaccepted label is UNPROVEN under 0.3.0 until the expert confirms the contradiction.
0.4.0 (Arsh, 2026-10-28) changes rule 1a as above: a failed check on an assumption an agent
proposed counts only once an expert confirms the failure. A call that passes no agent_proposed
decides exactly as 0.3.0 did. A claim decided CONTRADICTED under 0.3.0 on such a failed check
alone is UNPROVEN under 0.4.0 until the expert confirms it.
0.5.0 (Arsh, 2026-11-06, options B and C of the checker plan) adds rule 2b' and counsel
acceptance under rules 1b and 3c (option B), and rule 3c' with the checked basis (option C).
A case with no counsel review decides as 0.4.0 did, except that a COMMUNICATION, TIMING or
COUNT claim whose core assumptions all passed their checks, with nothing blocking, is
SUPPORTED (checked) under 0.5.0 where 0.4.0 left it UNPROVEN awaiting an expert.
0.6.0 (Arsh, 2026-11-21) adds rule 3d'. A claim decides as under 0.5.0, except that a
COMMUNICATION, TIMING or COUNT claim with a core identity assumption and no accepted support,
whose only blocker was an open (unreviewed) "complicates" label on a core time assumption that
passed its checks, is SUPPORTED (checked) under 0.6.0, where 0.5.0 left it UNPROVEN until an
expert dismissed the label.
0.7.0 (Arsh) adds rule 3d''. A claim decides as under 0.6.0, except that rule 3d' also
applies to a COMMUNICATION, TIMING or COUNT claim with no core identity assumption when no
core assumption names a person, so such a claim whose only blocker was an open "complicates"
label on a passing core time assumption is SUPPORTED (checked) where 0.6.0 left it UNPROVEN.
0.8.0 (Arsh, 2026-12-15) adds rule 3c''. A claim decides as under 0.7.0, except that a
COMMUNICATION, TIMING or COUNT claim with a core assumption naming a person whom a confirmed
device_owner stipulation covers is UNPROVEN until an expert or counsel accepts its support,
where 0.7.0 made it SUPPORTED (checked).
0.8.1 (Arsh, 2026-12-19) changes no verdict. When rule 3c'' is what keeps the checks from
supporting a claim, its reasons no longer add the rule 3c' sentence "code checks alone do not
cover every core assumption, or an exact count needs an expert", which was untrue there.
0.9.0 (Arsh, 2026-12-24) adds rule 1c. A call that passes no confirmed_near decides exactly as 0.8.1
did. With one, a claim that 0.8.1 left UNPROVEN, or SUPPORTED on an accepted item, is
CONTRADICTED once an expert confirms the named near miss on one of its core assumptions. A
claim whose date is not the weekday it writes is never SUPPORTED while that is unconfirmed.
0.10.0 (Arsh, 2026-12-24) adds rule 3e'. A claim decides as under 0.9.0, except that a COMMUNICATION
claim with no core identity assumption, and a core completeness assumption that needs a message
each way, is no longer UNPROVEN under rule 3e alone.
0.11.0 (Arsh, 2026-12-25) adds rules 2d and 3g. A claim with no core assumption that states a number
decides exactly as under 0.10.0. Any other decides as under 0.10.0, except that
    - a SUPPORTED becomes UNPROVEN when its number rested on accepted records that do not make it,
      on an accepted record the count check does not name, or on records an expert dismissed;
    - a CONTRADICTED becomes UNPROVEN when it rested only on a count of too many records, and an
      expert dismissed the extra ones.
0.12.0 (Arsh, 2026-12-29) adds rule 5. A call that passes no claim_parts decides exactly as under
0.11.0, but for the one correction at the end of this entry. With parts, a claim that rules 1 to 4
leave UNPROVEN is SUPPORTED or CONTRADICTED once an expert or counsel decides the parts as rule 5
asks, and a claim that people's acceptances of evidence make SUPPORTED is UNPROVEN until every part
of it is shown and accepted. No claim becomes SUPPORTED or CONTRADICTED on a part nobody decided. It
also changes one sentence and no verdict: the rule 3c' line under rule 3c gave two reasons, and
neither was true of a claim that rule 3e' holds back.
A claim whose open 'complicates' label rule 3d' set aside, although an expert or counsel had
accepted a record its count does not name, is UNPROVEN again, as under 0.10.0.
"""

from __future__ import annotations

import re
import unicodedata
from collections import defaultdict
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from types import MappingProxyType
from typing import NamedTuple

from core.contracts import (
    Assumption,
    AssumptionCoverage,
    AssumptionKind,
    CheckOutcome,
    CheckResult,
    Claim,
    ClaimPart,
    ClaimType,
    EvidenceItem,
    EvidenceStatus,
    PartAction,
    PartDecision,
    PartFinding,
    PartSearch,
    ProvenanceTier,
    ReviewerKind,
    SameEvent,
    Stance,
    Stipulation,
    StipulationKind,
    StipulationStatus,
    SupportedBasis,
    Verdict,
    VerdictDecision,
    text_sha256,
    verdict_id,
)

RULE_VERSION = "0.12.0"

_CITABLE_RECORD = frozenset({ProvenanceTier.OBSERVED, ProvenanceTier.DERIVED})
_REVIEWED = frozenset({EvidenceStatus.AI_ACCEPTED, EvidenceStatus.ACCEPTED})
# rules 1b, 2b, 2b', 3c: human acceptances (an expert's or counsel's)
_HUMAN_ACCEPTED = frozenset({EvidenceStatus.ACCEPTED, EvidenceStatus.COUNSEL_ACCEPTED})
# rule 2(c): assumption kinds AI review alone may cover. Empty for the alpha (decision 6);
# 0.1.0 had {EVENT}. Refill only after a local model accepts 0 traps on the signed probe set.
_AI_MAY_COVER: frozenset[AssumptionKind] = frozenset()
# rule 3(c): review statuses whose supporting label can carry a SUPPORTED. AI_ACCEPTED counts
# only while AI review may cover something.
_SUPPORT_ACCEPTED = _HUMAN_ACCEPTED | _REVIEWED if _AI_MAY_COVER else _HUMAN_ACCEPTED
# rule 3c' (0.5.0, option C): claim types code checks alone may make SUPPORTED. Each turns on an
# identity, time or completeness assumption that a deterministic check tests against records.
# Never CONTENT_MEANING, IDENTITY, ROLE or ABSENCE: meaning and roles are interpretation, an
# identity claim rests on links only an expert confirms, and an absence needs an expert to
# judge coverage. A change to this set bumps RULE_VERSION and needs Arsh's sign-off.
_CODE_MAY_SUPPORT = frozenset({ClaimType.COMMUNICATION, ClaimType.TIMING, ClaimType.COUNT})
# rule 1(b): claim types whose unaccepted model "contradicts" may count, each mapped to the
# recorded probe run that qualified it (its results file). EMPTY in 0.3.0: every model
# contradiction waits for an expert. An entry needs Arsh's sign-off and a RULE_VERSION bump.
_AUTO_CONTRADICT: MappingProxyType[ClaimType, str] = MappingProxyType({})
# rule 1(c), 0.9.0: the checks whose inconclusive result an expert may confirm as a contradiction.
# Each names what it found and how that differs from the claim. A change to this set bumps
# RULE_VERSION and needs Arsh's sign-off.
_NEAR_MISS = frozenset({"nearest_record", "claim_weekday"})
# rules 2(d) and 3(g), 0.11.0: how a reason says the number a claim states
_COUNT_SAYS = {"eq": "exactly", "ge": "at least", "le": "at most"}
# rule 3(e): the assumption kind each claim type turns on
_REQUIRED_KIND = {
    ClaimType.COMMUNICATION: AssumptionKind.IDENTITY,
    ClaimType.CONTENT_MEANING: AssumptionKind.MEANING,
    ClaimType.IDENTITY: AssumptionKind.IDENTITY,
    ClaimType.ABSENCE: AssumptionKind.COMPLETENESS,
    ClaimType.COUNT: AssumptionKind.COMPLETENESS,
    ClaimType.TIMING: AssumptionKind.TIME,
}
# rule 3(f): claim types an AI review may not carry on its own
_NO_AI_COVERAGE = frozenset({ClaimType.IDENTITY, ClaimType.ROLE, ClaimType.CONTENT_MEANING})

# rule 5 (0.12.0): word lists, read outside double quotes. Each can only hold a verdict back. A
# change to one bumps RULE_VERSION and needs Arsh's sign-off.
# From here to _WHOSE they are the checker's own (core/audit/claim_answer.py), written out because
# this file is signed and that one is not: a test fails when the two differ.
_QUOTED = re.compile(r"[\"“]([^\"“”]+)[\"”]")
_ONES = (
    "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen"
    " sixteen seventeen eighteen nineteen"
).split()
_TENS = {
    t: 10 * n
    for n, t in enumerate("twenty thirty forty fifty sixty seventy eighty ninety".split(), 2)
}
_NUMBER = (
    r"(?:\d{1,3}(?:,\d{3})+|\d+|(?:"
    + "|".join((*_TENS, *_ONES[1:]))
    + r")(?:[- ](?:"
    + "|".join(_ONES[1:10])
    + "))?)"
)
_COUNTED = re.compile(  # "three", "1,200", "twenty-one" of messages, calls, times
    # not the number in "Item 3", and no second number between a count and what it counts
    r"(?<!\bitem )(?<!\bexhibit )(?<!\bphone )(?<!\bdevice )(?<!\breport )(?<!\bline )(?<!\bcase )"
    rf"(?<![\w,-])({_NUMBER})\s+(?:(?!\d)[\w-]+\s+){{0,3}}?"
    r"(?:messages?|texts?|calls?|entries|voicemails?|pictures?"
    r"|images?|links?|attempts?|times)\b",
    re.I,
)
_WHOSE = (
    r"belong(?:s|ed|ing)? to(?! (?:one|the same|a single) (?:account|number|contact|user id)\b)"
    r"|operate[sd]?|control(?:s|led)?|used by|on behalf of|at the direction of"
)
# A word in capitals, in any alphabet ("GARCÍA", "ПЕТРОВ"), a script that has none included, and as
# names write them ("McDONALD", "WEIß"); and initials ("A.B."). Read in the text after NFC.
_SMALL = "".join(c for c in map(chr, range(0x10000)) if c.islower() and c != "ß")
_CAP = rf"(?:(?![{_SMALL}])[^\W\d_])"
CAPITALS = rf"{_CAP}(?:[{_SMALL}]{{1,2}}{_CAP}(?={_CAP}))?(?:{_CAP}|\d)*"
INITIALS = rf"{_CAP}\.(?:{_CAP}\.)+"
# These stand nowhere else: the checker does not ask these questions.
_WHO_IS = re.compile(  # "is SUBJECT-1", "was the HAULER", "the same person", "goes by"
    r"\b(?i:is|was|are|were)(?i: also| actually| really| in fact| both| known as)*"
    r" (?:(?i:the) )?(?!(?:SMS|MMS|RCS|UTC)\b|U\.S\.)"
    rf"(?:{CAPITALS}(?<=\w\w)\b(?!['’]s|[ -][{_SMALL}])|{INITIALS})"
    r"|\b(?i:the same (?:person|man|woman|individual|user)|(?:goes|went|known) (?:by|as))\b"
)
_NEGATIVE = re.compile(
    r"\b(?:no|not|never|none|nothing|nobody|neither|nor|without|cannot|failed to|stopped"
    r"|ceased|ignored|unanswered)\b|n['’]t\b",
    re.I,
)
# with a stated number: what a record alone cannot show, only a search
_HOW_MANY = re.compile(
    _NEGATIVE.pattern
    + r"|\b(?:only|always|first|last|all|every|any|exactly|once|twice|several|dozens?)\b",
    re.I,
)
# Other words that deny, or that say there is no other: no search finds them so. They only hold
# support back (rule 5b).
_DENIES = re.compile(
    r"\b(?:(?:refus|declin|den[yi]|reject|avoid|fail|lack|neglect|omit)\w*|unable|silent|silence"
    r"|yet to|in the negative|turn(?:s|ed|ing)? (?:\w+ ){0,3}?down"
    r"|un(?!lock|load|pack|plug|wrap|fold|til|der|ite|less|it|cle|iv|ion)[a-z]{2,}(?:ed|en|id|nt))\b",
    re.I,
)
_ALONE = re.compile(
    r"\b(?:alone|sole(?:ly)?|exclusively|merely|single (?:\w+ )?(?:calls?|messages?|texts?)"
    r"|(?:by|on) (?:him|her|them|it|his|their)(?:self|selves| own))\b",
    re.I,
)
_AT_AN_END = re.compile(r"\b(?:earliest|latest|final)\b", re.I)
# what stands before a number that more records than it do not break
_OR_MORE = re.compile(
    r"(?<!\bno )(?<!\bnot )\b(?:(at least)|more than|over) $"
    r"|\b(no fewer than|not less than) $",
    re.I,
)
# what makes a number another one: "almost 20", "fewer than 5", "3.5"
_NOT_THAT_MANY = re.compile(
    r"(?:(?<!\bno )(?<!\bnot )\b(?:(?:fewer|less) than|under|below|almost|nearly|close to) "
    r"|\d[.,])$",
    re.I,
)
_EXACTLY = {"once": 1, "twice": 2, "couple": 2, "pair": 2, "dozen": 12}
_AT_LEAST = {"multiple": 2, "several": 3}
_IN_WORDS = re.compile(  # with one in words code does not read, or of things no search counts
    r"\b(?:once|twice|repeatedly)\b"
    r"|\b(?:couple|pair|few|several|multiple|many|numerous|dozens?|hundreds?|thousands?)"
    r"\b(?=(?:[- ][\w-]+){0,3}?[- ](?:messages|texts|calls|entries|voicemails|pictures|images|links"
    r"|attempts|times|photos|photographs|videos|e-?mails)\b)"
    rf"|(?<![\w-]){_NUMBER} (?:[\w-]+ ){{0,2}}?(?:photos|photographs|videos|e-?mails|occasions)\b",
    re.I,
)
# what no search shows: that there is no other. Only an expert's own word does.
_NO_OTHER = re.compile(r"\b(?:only|every|always)\b", re.I)


class Counted(NamedTuple):
    """Rules 2d and 3g (0.11.0): what the source says of a record a count check counted."""

    by_owner: bool | None  # the phone's owner sent it, or the other side did; None: not known
    same_as: str  # the first record it repeats in words and time, or its own id


def _time_settled_by_check(f: _Finding, checks: list[CheckResult]) -> bool:
    """Rule 3d' (0.6.0): a core time assumption whose checks all passed and named records."""
    return (
        f.assumption.is_core
        and f.assumption.kind is AssumptionKind.TIME
        and bool(checks)
        and all(c.outcome is CheckOutcome.PASS and c.record_ids for c in checks)
    )


@dataclass
class _Finding:
    """What the rules found for one assumption of this claim."""

    assumption: Assumption
    failed_checks: list[CheckResult] = field(default_factory=list)
    # rule 1a, 0.4.0: failed checks on an agent's assumption that no expert confirmed yet
    awaiting_checks: list[CheckResult] = field(default_factory=list)
    # rule 1c, 0.9.0: named near misses, and those of them an expert confirmed
    near_checks: list[CheckResult] = field(default_factory=list)
    confirmed_near: list[CheckResult] = field(default_factory=list)
    contradicting: list[EvidenceItem] = field(default_factory=list)  # counts under rule 1
    unconfirmed: list[EvidenceItem] = field(default_factory=list)  # rule 1b: awaits an expert
    complicating: list[EvidenceItem] = field(default_factory=list)  # blocks rule 3(d)
    supports: list[EvidenceItem] = field(default_factory=list)  # accepted, observed (rule 3c)
    # rule 2, for core assumptions only
    covered_tier: ProvenanceTier | None = None
    covering_checks: list[str] = field(default_factory=list)
    covering_evidence: list[str] = field(default_factory=list)
    covering_stipulations: list[str] = field(default_factory=list)
    unconfirmed_people: list[str] = field(default_factory=list)
    short: str | None = None  # rule 2d: why accepted records do not make the number stated
    disputed: str | None = None  # rule 3g: why the count no longer stands, or contradicts

    def coverage(self) -> AssumptionCoverage:
        return AssumptionCoverage(
            assumption_id=self.assumption.id,
            covered=self.covered_tier is not None,
            tier=self.covered_tier,
            cited_ids=(
                *self.covering_checks,
                *self.covering_evidence,
                *self.covering_stipulations,
            ),
        )


def auto_contradict() -> dict[ClaimType, str]:
    """Rule 1b: claim types whose unaccepted model contradiction counts, each with the probe
    run that qualified it. Empty in 0.3.0. The report prints it."""
    return dict(_AUTO_CONTRADICT)


def _counts_as_contradiction(
    claim_type: ClaimType, a: Assumption, e: EvidenceItem, checks_passed: bool
) -> bool:
    """Rule 1b, for an item whose stance is contradicts and which is not dismissed."""
    if e.status in _HUMAN_ACCEPTED:
        return True
    if claim_type not in _AUTO_CONTRADICT or a.kind is AssumptionKind.MEANING or checks_passed:
        return False
    return e.status is EvidenceStatus.AI_ACCEPTED or e.tier in _CITABLE_RECORD


def _unconfirmed_people(a: Assumption, stipulations: list[Stipulation]) -> list[str]:
    """People this assumption names whose device_owner stipulations are all unconfirmed."""
    out = []
    for pid in a.params.person_ids:
        owned = [
            s
            for s in stipulations
            if s.kind is StipulationKind.DEVICE_OWNER
            and s.person_id == pid
            and s.status is not StipulationStatus.REJECTED
        ]
        if owned and not any(s.status is StipulationStatus.CONFIRMED for s in owned):
            out.append(pid)
    return sorted(out)


# rules 2d and 3g: for each count check's id, what the source says of each record it counted
_CountedBy = Mapping[str, Mapping[str, Counted]]


def _cover(
    f: _Finding,
    checks: list[CheckResult],
    evidence: list[EvidenceItem],
    stipulations: list[Stipulation],
    dismissed: frozenset[str],
    counted: _CountedBy,
) -> None:
    """Rule 2. Sets the covered tier and what it rests on; leaves them empty if uncovered."""
    a = f.assumption
    f.unconfirmed_people = _unconfirmed_people(a, stipulations)
    if f.unconfirmed_people:
        return
    people = sorted(
        s.id
        for s in stipulations
        if s.kind is StipulationKind.DEVICE_OWNER
        and s.status is StipulationStatus.CONFIRMED
        and s.person_id in a.params.person_ids
    )
    support = [
        e
        for e in evidence
        if e.stance is Stance.SUPPORTS
        and e.tier in _CITABLE_RECORD
        and not _off_count(a, checks, e)
    ]
    expert = sorted(e.id for e in support if e.status is EvidenceStatus.ACCEPTED)
    counsel = sorted(e.id for e in support if e.status is EvidenceStatus.COUNSEL_ACCEPTED)
    ai = sorted(e.id for e in support if e.status is EvidenceStatus.AI_ACCEPTED)

    if checks and all(c.outcome is CheckOutcome.PASS for c in checks):
        f.covered_tier = ProvenanceTier.DERIVED
        f.covering_checks = sorted(c.id for c in checks)
    elif expert and not _number_short(a, checks, support, expert, dismissed, counted):
        f.covered_tier = ProvenanceTier.CONFIRMED
        f.covering_evidence = expert
    # rule 2b', 0.5.0; an expert's items make up the number beside counsel's (rule 2d)
    elif counsel and not _number_short(a, checks, support, expert + counsel, dismissed, counted):
        f.covered_tier = ProvenanceTier.COUNSEL_REVIEWED
        f.covering_evidence = sorted(expert + counsel)
    elif (
        ai
        and a.kind in _AI_MAY_COVER
        and not _number_short(a, checks, support, expert + counsel + ai, dismissed, counted)
    ):
        f.covered_tier = ProvenanceTier.AI_REVIEWED
        f.covering_evidence = ai
    else:
        if expert or counsel:
            f.short = _number_short(a, checks, support, expert + counsel, dismissed, counted)
        return
    f.covering_stipulations = people


def _a(word: str) -> str:
    return ("an " if word[:1] in "aeiou" else "a ") + word


def _uncovered_reason(f: _Finding) -> str:
    text = f.assumption.text
    if f.unconfirmed_people:
        return (
            f"Rule 2: '{text}' is not covered: ownership of the phone of "
            f"{', '.join(f.unconfirmed_people)} is proposed, but no expert has confirmed it."
        )
    if f.short:
        return f"Rule 2d: '{text}' is not covered: its count check did not pass, and {f.short}."
    if f.assumption.kind not in _AI_MAY_COVER:
        return (
            f"Rule 2: '{text}' is not covered: {_a(f.assumption.kind.value)} assumption needs a "
            "passing check or an expert's or counsel's acceptance; AI review alone does not "
            "cover it."
        )
    return f"Rule 2: '{text}' is not covered by a passing check or an accepted supporting item."


def _count_checks(a: Assumption, checks: list[CheckResult]) -> list[CheckResult]:
    """The count check of an assumption that states a number."""
    if a.params.count_op is None or a.params.expected_count is None:
        return []
    return [c for c in checks if c.check_name == "count"]


def _just_exchanged(a: Assumption) -> bool:
    """Rule 2d (0.11.0): messages were exchanged, and the claim states no number of its own."""
    p = a.params
    return p.each_way and p.count_op == "ge" and (p.expected_count or 0) <= 2


def _off_count(a: Assumption, checks: list[CheckResult], e: EvidenceItem) -> bool:
    """Rule 2d (0.11.0): an item on a count whose record the count check does not name."""
    counts = _count_checks(a, checks)
    return (
        bool(counts)
        and not _just_exchanged(a)
        and not any(e.record_id in c.record_ids for c in counts)
    )


def _messages(records: Collection[str], known: Mapping[str, Counted]) -> int:
    """How many messages the records hold at least: repeats of one another count as one."""
    return len({known[i].same_as if i in known else i for i in records})


def _each_side(records: Collection[str], known: Mapping[str, Counted]) -> bool:
    """True when the records hold a message from each side. One whose copies do not all name
    the same side shows none."""
    said: dict[str, set[bool | None]] = defaultdict(set)
    for r in known.values():
        said[r.same_as].add(r.by_owner)
    sides = [said[known[i].same_as] for i in records if i in known]
    return {True} in sides and {False} in sides


def _number_short(
    a: Assumption,
    checks: list[CheckResult],
    support: list[EvidenceItem],
    accepted: list[str],
    dismissed: frozenset[str],
    counted: _CountedBy,
) -> str | None:
    """Rule 2d (0.11.0): why accepted items do not cover this count, whose check did not pass,
    or None when they do or the claim states no number of its own."""
    counts, p = _count_checks(a, checks), a.params
    if not counts or p.expected_count is None or _just_exchanged(a):
        return None
    if p.count_op == "le":
        return "accepted records do not show that there were no more"
    known = {i: r for c in counts for i, r in counted.get(c.id, {}).items()}
    have = {e.record_id for e in support if e.id in accepted}
    few, want = _messages(have, known), p.expected_count
    if few < want or (p.count_op == "eq" and len(have) > want):
        some = f"{len(have)} accepted" + (
            f", which may be {few} because some repeat others" if few < len(have) else ""
        )
        return f"{some}, and the claim says {_COUNT_SAYS[p.count_op or 'eq']} {want}"
    if p.each_way and not _each_side(have, known):
        return "accepted records do not show a message from each side"
    if p.count_op == "ge":
        return None
    out = {e.record_id for e in support if e.id in dismissed}
    undecided = sorted({i for c in counts for i in c.record_ids} - have - out)
    if not undecided:
        return None
    return f"no expert has decided whether these belong to it: {', '.join(undecided)}"


def _disputed_count(
    a: Assumption,
    check: CheckResult,
    evidence: list[EvidenceItem],
    dismissed: frozenset[str],
    known: Mapping[str, Counted],
) -> str | None:
    """Rule 3g (0.11.0): why this count no longer stands, or no longer contradicts the claim,
    after the expert's dismissals; None when they change nothing."""
    p = a.params
    failed = check.outcome is CheckOutcome.FAIL
    if p.expected_count is None or not (failed or check.outcome is CheckOutcome.PASS):
        return None
    support = [
        e for e in evidence if e.stance is Stance.SUPPORTS and e.record_id in check.record_ids
    ]
    kept = {e.record_id for e in support if e.status is EvidenceStatus.ACCEPTED}
    out = sorted({e.record_id for e in support if e.id in dismissed} - kept)
    if not out:
        return None
    rest = known.keys() & (set(check.record_ids) - set(out))
    left, want, says = _messages(rest, known), p.expected_count, _COUNT_SAYS[p.count_op or "eq"]
    remain = f"{left} {'is' if left == 1 else 'are'} left"
    if failed:
        if left > want or set(out) >= set(check.record_ids):
            return None
        why = f"{remain}, so the count no longer contradicts {says} {want}"
    elif p.count_op == "eq" or (p.count_op == "ge" and left < want):
        why = f"{remain}, and the claim says {says} {want}"
    elif p.each_way and not _each_side(rest, known):
        why = f"{remain}, and they do not show a message from each side"
    else:
        return None
    return (
        f"Rule 3g: '{a.text}' is disputed: an expert dismissed {len(out)} of the "
        f"{len(check.record_ids)} counted records; {why}. Dismissed: {', '.join(out)}."
    )


# ---------------------------------------------------------------- rule 5: the parts of the claim


@dataclass
class _Part:
    """One part of the claim as rule 5 reads it, with the decision that stands on it."""

    part: ClaimPart
    own: str  # its words, with what stands in double quotes blanked by quote marks
    finding: PartFinding  # the claim search's, or the one an expert overruled it to
    ruled: PartDecision | None  # the decision that stands on it
    stale: int  # decisions made on another version of it

    @property
    def accepted(self) -> bool:
        return self.ruled is not None and self.ruled.action is not PartAction.REJECT

    @property
    def rejected(self) -> bool:
        return self.ruled is not None and self.ruled.action is PartAction.REJECT

    @property
    def by_expert(self) -> bool:
        return self.ruled is not None and self.ruled.reviewer_kind is ReviewerKind.EXPERT

    @property
    def overruled(self) -> bool:
        return self.ruled is not None and self.ruled.action is PartAction.OVERRULE

    @property
    def waits(self) -> list[str]:
        """What an expert still has to confirm elsewhere in the case before it can be shown."""
        p, out = self.part, []
        if p.confirm and p.confirm.held_by is None:
            out.append(
                f"the case does not hold {p.confirm.value} for {p.confirm.subject} as an expert's "
                "confirmed fact, and no decision on the part confirms it"
            )
        if p.zones_unknown:
            out.append(
                f"it names a time or a day, and the time zone of {', '.join(p.zones_unknown)} is "
                "not settled: nobody states it, or only the phone's file does and no examiner has "
                "said that the phone kept it"
            )
        if p.untied_people:
            out.append(
                f"it names {', '.join(p.untied_people)}, whom no expert has tied to a record it "
                "rests on"
            )
        return out

    @property
    def cites(self) -> set[str]:
        return {r.record_id for r in self.part.records}

    @property
    def observed(self) -> set[str]:
        return {r.record_id for r in self.part.records if r.tier is ProvenanceTier.OBSERVED}

    @property
    def returned(self) -> set[str]:
        return {i for s in self.part.searches for i in s.record_ids}

    @property
    def carried(self) -> bool:
        """It rests on a search whose answer the files can carry."""
        return any(s.can_carry for s in self.part.searches)

    @property
    def numbers(self) -> list[tuple[int | None, bool]]:
        """The numbers of messages, calls or times it states, each with whether it is exact: "at
        least 3" is (3, False), "more than 3" (4, False). "Item 1 recorded 13 messages" states 13,
        and "Item 1 placed a call" states none. None: one that code cannot compare with a search
        ("dozens of calls", "fewer than 5", "3 photos")."""
        out: list[tuple[int | None, bool]] = []

        def add(n: int | None, before: str) -> None:
            more = _OR_MORE.search(before)
            if n is None or _NOT_THAT_MANY.search(before):
                out.append((None, True))
            else:
                out.append((n + bool(more and not (more[1] or more[2])), not more))

        for m in _IN_WORDS.finditer(self.own):
            word, before = m[0].casefold(), re.sub(r"\ba $", "", self.own[: m.start()], flags=re.I)
            if word in _AT_LEAST:
                out.append((_AT_LEAST[word], False))
            else:
                add(None if before.casefold().endswith("half ") else _EXACTLY.get(word), before)
        for m in _COUNTED.finditer(self.own):
            n = [x for x in re.finditer(rf"(?<![\w-]){_NUMBER}(?!\w)", m[0], re.I)][-1]
            before, after = self.own[: m.start() + n.start()], m[0][n.end() :]
            if re.search(r" (?:an?|the) ", after):
                continue
            add(_number(n[0]), before)
        return out

    @property
    def how_many(self) -> bool:
        return bool(self.numbers) or bool(_HOW_MANY.search(self.own))

    @property
    def needs_search(self) -> bool:
        """Whether no record shows the part by itself, only a search or an expert's own word."""
        return self.how_many or any(x.search(self.own) for x in (_DENIES, _ALONE, _AT_AN_END))

    def says(self) -> str:
        return repr(self.part.words)

    def how(self) -> str:
        if self.ruled is None:
            return "a model's reading, not reviewed"
        if self.overruled:
            return "an expert's own finding"
        return "accepted by an expert" if self.by_expert else "accepted by counsel, not an expert"


@dataclass
class _PartsRead:
    """What rule 5 found in the parts of one claim's answer."""

    parts: list[_Part] = field(default_factory=list)  # as they stand in the claim; empty: no answer
    against: list[_Part] = field(default_factory=list)  # rule 5a: these contradict
    # rule 5d: why a part is not both shown and accepted, and whether a person decided that
    missing: list[tuple[str, bool]] = field(default_factory=list)
    gaps: list[str] = field(default_factory=list)  # rule 5c: why 5b does not hold
    notes: list[str] = field(default_factory=list)  # what an expert overruled or linked, and why


def _number(word: str) -> int:
    w = word.casefold()
    if w[0].isdigit():
        return int(w.replace(",", ""))
    return sum(_TENS.get(x) or _ONES.index(x) for x in re.split(r"[- ]", w))


def _ruling(p: ClaimPart) -> tuple[PartDecision | None, int]:
    """Rule 5: the decision that stands on a part, and how many were made on another version."""
    stands: PartDecision | None = None
    stale = 0
    for d in p.decisions:
        if d.part_id != p.id:
            stale += 1
        elif d.reviewer_kind is ReviewerKind.EXPERT or (
            d.reviewer_kind is ReviewerKind.COUNSEL
            and d.action in (PartAction.ACCEPT, PartAction.REOPEN)
            and not (stands and stands.reviewer_kind is ReviewerKind.EXPERT)
        ):
            stands = None if d.action is PartAction.REOPEN else d
    return stands, stale


def _places(text: str, parts: Sequence[ClaimPart]) -> list[tuple[int, str]] | None:
    """Rule 5: for each part, where it stands in the claim and its words with what stands in
    double quotes blanked; None unless the parts hold every word of the claim once."""
    masked = _QUOTED.sub(lambda m: '"' * len(m[0]), text)
    left, out = text, {}
    for i in sorted(range(len(parts)), key=lambda i: (-len(parts[i].words), i)):
        w = parts[i].words
        if not re.search(r"\w", w):  # a mark alone says nothing
            return None
        for m in re.finditer(f"(?={re.escape(w)})", left):
            s, e = m.start(), m.start() + len(w)
            if not (
                (s and text[s - 1].isalnum() and text[s].isalnum())
                or (e < len(text) and text[e - 1].isalnum() and text[e].isalnum())
            ):  # never inside a longer word
                break
        else:
            return None
        left = left[:s] + "\n" * len(w) + left[e:]
        out[i] = (s, masked[s:e])
    # an emoji or a sign left out is a word left out; the marks between words are not
    if re.search(r"[^\s.,;:!?'\"“”‘’()\[\]–—/…-]", left):
        return None
    return [out[i] for i in range(len(parts))]


def _linked(parts: Sequence[_Part]) -> bool:
    """Rule 5b: whether one record stands under every part, or they rest on searches alone, and the
    same one. A part that counts, or that cites no record, rests on what its searches returned."""
    if not any(x.cites for x in parts):
        return len({(s.search, s.filters) for x in parts for s in x.part.searches}) <= 1
    under = [x.cites | (x.returned if x.numbers or not x.cites else set()) for x in parts]
    return bool(set.intersection(*under))


def _found_so(x: _Part, claim: str) -> bool:
    """Rule 5b: whether a search the part rests on, whose answer the files can carry, gives what it
    says of how many: its number, or nothing for a "no", when the search looked for no word that the
    claim does not say."""

    def nothing(s: PartSearch) -> bool:
        sought = " ".join(v for k, v in s.filters if k == "text")
        return s.found == 0 and all(
            w in claim.casefold() for w in re.findall(r"\w+", sought.casefold())
        )

    if any(w.search(x.own) for w in (_NO_OTHER, _ALONE, _DENIES)):
        return False
    return any(
        s.can_carry
        and all(
            n is not None and (s.least <= n <= s.found if exact else n <= s.least)
            for n, exact in x.numbers
        )
        and (nothing(s) or not _NEGATIVE.search(x.own))
        for s in x.part.searches
    )


def _dismissed_as(
    evidence: list[EvidenceItem], stance: Stance, dismissed: frozenset[str]
) -> set[str]:
    """The records on which an expert dismissed an item of this stance on one assumption, and
    accepted no other of it."""
    mine = [e for e in evidence if e.stance is stance]
    return {e.record_id for e in mine if e.id in dismissed} - {
        e.record_id for e in mine if e.status is EvidenceStatus.ACCEPTED
    }


def _read_parts(
    claim: Claim,
    parts: Sequence[ClaimPart],
    findings: list[_Finding],
    checks: Mapping[str, list[CheckResult]],
    evidence: Mapping[str, list[EvidenceItem]],
    dismissed: frozenset[str],
    counted: _CountedBy,
    same_event: Sequence[SameEvent],
) -> _PartsRead:
    """Rule 5, apart from what rules 1 to 4 hold against the claim."""
    out = _PartsRead()
    void: list[str] = []
    if any(p.claim_sha256 != text_sha256(claim.text) for p in parts):
        void.append("the claim's text changed after it was read")
    for p in parts:
        void += [f"{p.words!r}: {x}" for x in p.problems]
    places = _places(claim.text, parts)
    if places is None:
        void.append("its parts do not hold every word of the claim once, as written")
    if void:
        out.gaps = [f"Rule 5: the claim search's answer does not count: {x}." for x in void]
        out.missing = [(g, False) for g in out.gaps]
        return out

    for (_, own), p in sorted(zip(places or (), parts, strict=True), key=lambda x: x[0][0]):
        ruled, stale = _ruling(p)
        finding = (ruled.finding if ruled else None) or p.finding
        out.parts.append(_Part(p, own, finding, ruled, stale))
    for x in out.parts:
        if x.stale and x.ruled is None:
            out.gaps.append(
                f"Rule 5c: {x.says()}: a decision was made on an earlier version of this part. The "
                "claim, the finding or a record changed since, so it does not count."
            )
        if x.ruled and x.ruled.action is PartAction.OVERRULE:
            was, now = x.part.finding.value, x.finding.value
            if was == now:
                did = f"says on their own word that {x.says()} is {now}."
            else:
                did = (
                    f"overruled the claim search on {x.says()}: it said {was}, the expert says "
                    f"{now}."
                )
            who = _name(x.ruled.reviewer)
            out.notes.append(f"Rule 5: an expert ({who}) {did}" + _reason(x.ruled.reason))

    these = sorted(x.part.id for x in out.parts)
    link = next(  # the expert's last answer about exactly these parts
        (d for d in reversed(same_event) if d.claim_id == claim.id and sorted(d.part_ids) == these),
        None,
    )

    # what an expert's dismissals say about the records (rules 3g and 5)
    counts = [
        (f, c)
        for f in findings
        if f.assumption.is_core
        for c in _count_checks(f.assumption, checks.get(f.assumption.id, []))
    ]
    apart: set[str] = set()  # not of the claim's count
    for f, _ in counts:
        apart |= _dismissed_as(evidence[f.assumption.id], Stance.SUPPORTS, dismissed)
    unlike: set[str] = set()  # does not contradict it
    not_for: set[str] = set()  # does not show something the claim says
    backed: set[str] = set()  # an expert accepted it as support
    near: set[str] = set()  # rule 1c: code named how it differs from the claim
    for f in findings:
        ev = evidence[f.assumption.id]
        unlike |= _dismissed_as(ev, Stance.CONTRADICTS, dismissed)
        not_for |= _dismissed_as(ev, Stance.SUPPORTS, dismissed)
        backed |= {
            e.record_id
            for e in ev
            if e.stance is Stance.SUPPORTS and e.status is EvidenceStatus.ACCEPTED
        }
        near |= {i for c in f.near_checks for i in c.record_ids}

    stated = {f.assumption.params.expected_count for f, _ in counts}

    def of_count(x: _Part) -> bool:
        """The part states how many. When no part can be told to, any may."""
        return x.how_many or any(
            _number(m[0]) in stated
            for m in re.finditer(rf"(?<![\w:/-]){_NUMBER}(?![\w:/-])", x.own, re.I)
        )

    telling = [x for x in out.parts if of_count(x)] or out.parts

    def more_than_stated(x: _Part) -> bool:
        """Rule 5a: more records than the claim allows are left among those the count check
        counted and the part rests on."""
        for f, c in counts:
            a = f.assumption.params
            if c.outcome is not CheckOutcome.INCONCLUSIVE or a.count_op not in ("eq", "le"):
                continue
            known = counted.get(c.id, {})
            left = (known.keys() & (x.cites | x.returned)) - apart
            if _messages(left, known) > (a.expected_count or 0):
                return True
        return False

    def why_not_against(x: _Part) -> str | None:
        """Rule 5a: why a part that differs, and was accepted, does not contradict the claim."""
        if not x.observed:
            return "it cites no observed record"
        ids = x.observed - apart - unlike - (set() if x.by_expert else backed)
        if not ids:
            return (
                "an expert said otherwise of the record: dismissed it from the claim's count, "
                "dismissed what said that it contradicts, or, against counsel, accepted it as "
                "support"
            )
        if waits := [f"{y.says()} is still to confirm: {w}" for y in out.parts for w in y.waits]:
            return f"{waits[0]}. The record may be another person's, or of another hour"
        if any(
            y.rejected or (y.overruled and y.finding is PartFinding.OPEN)
            for y in out.parts
            if (y.cites | y.returned) & ids
        ):
            return (
                "an expert rejected a part that rests on the same record, or found it open, so the "
                "claim may be about another record"
            )
        if not _NEGATIVE.search(x.own) and any(_NEGATIVE.search(y.own) for y in out.parts):
            return (
                "the claim's 'not' or 'no' stands in another part, so a detail that differs does "
                "not contradict it"
            )
        if not x.overruled:
            on = x.part.searches
            rest = [
                y.cites | y.returned
                for y in out.parts
                if y.finding in (PartFinding.SHOWN, PartFinding.CONFIRM) and y.cites | y.returned
            ]
            if (
                rest
                and not any(r & (x.cites | x.returned) for r in rest)
                and not (link and link.same)
                and not _HOW_MANY.search(x.own)  # any one record breaks a "no" or an "only"
            ):
                return (
                    "the other parts are shown by other records, so the claim may be about one of "
                    "those. It counts once an expert says that they are about the same event"
                )
            alike = [n for n, exact in x.numbers if exact and n != len(x.cites)]
            if x.numbers and (
                (None, True) in x.numbers
                or not any(s.can_carry and s.least > (n or 0) for s in on for n in alike)
            ):
                return (
                    "no search whose answer these files can carry found more than the number it "
                    "states, and fewer contradict nothing: others may be missing"
                )
        if counts and x in telling and not more_than_stated(x):
            return (
                "how many there are is for the count check and what an expert said about the "
                "records it counted (rules 2d and 3g), and they do not show more than the claim "
                "says"
            )
        return None

    for x in out.parts:
        said, p = x.says(), x.part
        gap = out.gaps.append
        before = len(out.gaps)
        if x.rejected:
            gap(f"Rule 5c: {said}: an expert rejected the finding '{p.finding.value}'.")
        elif x.finding is PartFinding.OPEN:
            gap(f"Rule 5c: {said} is open: the records found do not settle it ({x.how()}).")
        elif x.finding is PartFinding.DIFFERS:
            if not x.accepted:
                gap(
                    f"Rule 5c: {said}: {', '.join(sorted(x.cites)) or 'nothing it cites'} differs "
                    "from it. Contradiction found, confirm to finalize: it counts once an expert "
                    "or counsel accepts it."
                )
            elif why := why_not_against(x):
                gap(f"Rule 5c: {said} differs from the records it cites ({x.how()}), but {why}.")
            else:
                out.against.append(x)
                gap(f"Rule 5c: {said} differs from the records it cites ({x.how()}).")
        elif not x.accepted:  # shown, or confirm
            gap(f"Rule 5c: {said}: no expert or counsel has decided it.")
        if x.rejected or x.finding not in (PartFinding.SHOWN, PartFinding.CONFIRM):
            # to reject "differs" or "open" is not to say that the part is not shown
            no = x.accepted or p.finding in (PartFinding.SHOWN, PartFinding.CONFIRM)
            out.missing += [(g, no) for g in out.gaps[before:]]
            continue
        for w in x.waits:
            gap(f"Rule 5c: {said} is still to confirm: {w}.")
        out.missing += [(g, False) for g in out.gaps[before:]]
        if m := re.search(rf"\b(?:{_WHOSE})\b", x.own, re.I) or _WHO_IS.search(
            unicodedata.normalize("NFC", x.own)
        ):
            gap(
                f"Rule 5c: {said} says who somebody is, whose an account is or who controlled it "
                f"({m[0]!r}). No decision on a part confirms that."
            )
        if x.overruled:
            continue  # it rests on the expert's word
        if not x.observed and not x.carried:
            gap(
                f"Rule 5c: {said} rests on no observed record and no search whose answer these "
                "files can carry."
            )
        if gone := sorted((x.cites | (x.returned if x.needs_search else set())) & not_for):
            gap(
                f"Rule 5c: {said} rests on {', '.join(gone)}, which an expert dismissed as support "
                "for the claim."
            )
        if x.needs_search and not _found_so(x, claim.text):
            gap(
                f"Rule 5c: {said} says how many, none, only or first, or denies something, and "
                "rests on no search that gives that and whose answer these files can carry."
            )
        if x.cites & near:
            gap(
                f"Rule 5c: {said} rests on {', '.join(sorted(x.cites & near))}, and code's own "
                "check names how that record differs from the claim (rule 1c)."
            )
    if not any(x.observed or x.carried for x in out.parts):
        out.gaps.append(
            "Rule 5c: no part of the claim rests on an observed record or on a search whose answer "
            "these files can carry. An expert's word alone supports nothing."
        )
    proposed = [x for x in out.parts if not x.overruled]
    if (
        claim.claim_type in (ClaimType.COUNT, ClaimType.ABSENCE)
        and proposed
        and not any(x.carried or x.how_many for x in out.parts)
    ):
        out.gaps.append(
            f"Rule 5c: {_a(claim.claim_type.value)} claim needs a search whose answer these files "
            "can carry, and no part rests on one."
        )
    for f in findings:
        a = f.assumption
        if (
            a.is_core
            and f.covered_tier is None
            and _count_checks(a, checks.get(a.id, []))
            # "exchanged messages" with no number: one message is enough, unless dismissed (rule 2d)
            and not (_just_exchanged(a) and any(x.cites - apart for x in out.parts))
        ):
            out.gaps.append(
                f"Rule 5c: the number in '{a.text}' is for the count check and what an expert said "
                "about the records it counted (rules 2d and 3g), and they do not carry it yet."
            )
    if not _linked(proposed):
        on = ", ".join(sorted(set().union(*(x.cites for x in proposed)))) or "searches alone"
        empty = any(not x.cites | x.returned for x in proposed)
        if link and link.same and not empty:
            out.notes.append(
                f"Rule 5: the parts rest on separate records ({on}). That they are about the same "
                f"event is the decision of an expert ({_name(link.reviewer)}), who was asked; no "
                "record says it." + _reason(link.reason)
            )
        elif not out.gaps:
            out.gaps.append(
                f"Rule 5c: the parts rest on separate records ({on}) that nothing links, so each "
                "may be shown and the claim still not be. "
                + (
                    "One of them is a search that found nothing. An expert can link records, not "
                    "that: a 'did not' cut off from what it denies would read as shown."
                    if empty
                    else f"An expert ({_name(link.reviewer)}) was asked, and said that they are "
                    "not about the same event." + _reason(link.reason)
                    if link
                    else "They are linked when a part cites both, or when an expert says that "
                    "they are about the same event."
                )
            )
    return out


def _name(reviewer: str) -> str:
    return reviewer.removeprefix("expert:")


def _reason(words: str) -> str:
    said = " ".join(words.split())
    return f' The expert\'s reason: "{said}"' if said else ""


def _part_basis(x: _Part) -> str:
    """What a part rests on, for the reasons."""
    on = [r.record_id for r in x.part.records]
    on += [
        f"{s.found} found by the search {s.search} "
        f"({', '.join(f'{k} {v}' for k, v in s.filters) or 'no filter'})"
        for s in x.part.searches
    ]
    held = f"; confirmed in the case by {x.part.confirm.held_by}" if x.part.confirm else ""
    return f"{'; '.join(on) or 'no record'}{held}"


def _how(e: EvidenceItem) -> str:
    if e.status is EvidenceStatus.ACCEPTED:
        return "accepted by an expert"
    if e.status is EvidenceStatus.COUNSEL_ACCEPTED:
        return "accepted by counsel, not an expert"
    if e.status is EvidenceStatus.AI_ACCEPTED:
        return "accepted by the AI reviewer"
    return f"model label on an {e.tier.value} record, not reviewed"


def decide_verdict(
    claim: Claim,
    assumptions: list[Assumption],
    evidence: list[EvidenceItem],
    checks: list[CheckResult],
    stipulations: list[Stipulation],
    pipeline_run_id: str,
    *,
    agent_proposed: frozenset[str] = frozenset(),
    confirmed_fails: frozenset[str] = frozenset(),
    confirmed_near: frozenset[str] = frozenset(),
    expert_dismissed: frozenset[str] = frozenset(),
    counted: _CountedBy = MappingProxyType({}),
    claim_parts: Sequence[ClaimPart] = (),
    same_event: Sequence[SameEvent] = (),
) -> VerdictDecision:
    mine = {a.id: a for a in assumptions if a.claim_id == claim.id}
    ev_by: dict[str, list[EvidenceItem]] = defaultdict(list)
    ck_by: dict[str, list[CheckResult]] = defaultdict(list)
    foreign = 0
    for e in evidence:
        if e.assumption_id in mine:
            ev_by[e.assumption_id].append(e)
        else:
            foreign += 1
    for c in checks:
        if c.assumption_id in mine:
            ck_by[c.assumption_id].append(c)
        else:
            foreign += 1

    findings: list[_Finding] = []
    for aid in sorted(mine):
        a = mine[aid]
        f = _Finding(a)
        f.failed_checks = sorted(
            (c for c in ck_by[aid] if c.outcome is CheckOutcome.FAIL), key=lambda c: c.id
        )
        for c in _count_checks(a, ck_by[aid]) if a.is_core else ():  # rule 3g, 0.11.0
            if d := _disputed_count(a, c, ev_by[aid], expert_dismissed, counted.get(c.id, {})):
                f.disputed = d
                f.failed_checks = [x for x in f.failed_checks if x.id != c.id]
        if aid in agent_proposed:  # rule 1a, 0.4.0
            f.awaiting_checks = [c for c in f.failed_checks if c.id not in confirmed_fails]
        f.near_checks = sorted(  # rule 1c, 0.9.0
            (
                c
                for c in ck_by[aid]
                if c.check_name in _NEAR_MISS and c.outcome is CheckOutcome.INCONCLUSIVE
            ),
            key=lambda c: c.id,
        )
        f.confirmed_near = [c for c in f.near_checks if c.id in confirmed_near]
        checks_passed = bool(ck_by[aid]) and all(c.outcome is CheckOutcome.PASS for c in ck_by[aid])
        for e in sorted(ev_by[aid], key=lambda e: e.id):
            if e.status is EvidenceStatus.DISMISSED:
                continue
            if e.stance is Stance.CONTRADICTS:
                if _counts_as_contradiction(claim.claim_type, a, e, checks_passed):
                    f.contradicting.append(e)
                else:
                    f.unconfirmed.append(e)
            elif e.stance is Stance.COMPLICATES:
                f.complicating.append(e)
            elif (
                e.stance is Stance.SUPPORTS
                and e.status in _SUPPORT_ACCEPTED
                and e.tier is ProvenanceTier.OBSERVED
                and not _off_count(a, ck_by[aid], e)  # rule 2d, 0.11.0
            ):
                f.supports.append(e)
        if a.is_core:
            _cover(f, ck_by[aid], ev_by[aid], stipulations, expert_dismissed, counted)
        findings.append(f)

    core = [f for f in findings if f.assumption.is_core]
    reasons: list[str] = []
    if foreign:
        reasons.append(f"Ignored {foreign} evidence items or checks that belong to other claims.")
    parts = [p for p in claim_parts if p.claim_id == claim.id]  # rule 5, 0.12.0
    if len(parts) != len(claim_parts):
        reasons.append(
            f"Rule 5: ignored {len(claim_parts) - len(parts)} parts that belong to other claims."
        )
    read = (
        _read_parts(claim, parts, findings, ck_by, ev_by, expert_dismissed, counted, same_event)
        if parts
        else _PartsRead()
    )
    all_shown = bool(read.parts) and not read.gaps

    def decide(verdict: Verdict, **kw: object) -> VerdictDecision:
        return VerdictDecision(
            id=verdict_id(claim.id, pipeline_run_id),
            claim_id=claim.id,
            pipeline_run_id=pipeline_run_id,
            verdict=verdict,
            rule_version=RULE_VERSION,
            reasons=tuple(reasons),
            coverage=tuple(f.coverage() for f in core),
            decided_at_utc=datetime.now(UTC),
            **kw,  # type: ignore[arg-type]
        )

    # Rule 1: a contradiction on a core assumption.
    failed = [(f, c) for f in core for c in f.failed_checks if c not in f.awaiting_checks]
    near = [(f, c) for f in core for c in f.confirmed_near]
    against = [(f, e) for f in core for e in f.contradicting]
    if failed or near or against:
        for f, c in failed:
            reasons.append(
                f"Rule 1a: check {c.check_name} failed on '{f.assumption.text}': {c.detail}"
                + (
                    " An agent proposed this assumption, and an expert confirmed the failure."
                    if f.assumption.id in agent_proposed
                    else ""
                )
            )
        for f, c in near:
            reasons.append(
                f"Rule 1c: contradicted on its date. {c.detail} An expert confirmed that the "
                "date is wrong as written. This does not say that the event did not happen."
                if c.check_name == "claim_weekday"
                else f"Rule 1c: an expert confirmed that '{f.assumption.text}' is about what the "
                f"{c.check_name} check names, and differs from it: {c.detail}"
            )
        for f, e in against:
            reasons.append(f"Rule 1b: {e.record_id} contradicts '{f.assumption.text}' ({_how(e)}).")
        if all_shown:  # rule 5d
            reasons += [
                "Rule 5d: every part of the claim was accepted as shown by the records, which "
                "disagrees with the contradiction above. The contradiction stands; an expert can "
                "override it.",
            ]
        reasons += read.notes
        return decide(
            Verdict.CONTRADICTED,
            cited_evidence_ids=tuple(sorted(e.id for _, e in against)),
            cited_check_ids=tuple(sorted(c.id for _, c in [*failed, *near])),
        )

    # Rule 3: SUPPORTED, condition by condition. Any miss falls through to rule 4.
    blockers: list[str] = []
    if not core:
        blockers.append("Rule 3a: the claim has no core assumption, so nothing was tested.")
    blockers += [_uncovered_reason(f) for f in core if f.covered_tier is None]
    need = _REQUIRED_KIND.get(claim.claim_type)
    # rule 3e' (0.10.0): "exchanged messages" singles out no sender; a message each way is its point
    exchange = (
        claim.claim_type is ClaimType.COMMUNICATION
        and not any(f.assumption.kind is AssumptionKind.IDENTITY for f in core)
        and any(
            f.assumption.kind is AssumptionKind.COMPLETENESS and f.assumption.params.each_way
            for f in core
        )
    )
    if (
        core
        and need is not None
        and not exchange
        and not any(f.assumption.kind is need for f in core)
    ):
        blockers.append(
            f"Rule 3e: a {claim.claim_type.value} claim needs a core {need.value} assumption, "
            "and this claim has none, so its central point was never tested."
        )
    if claim.claim_type in _NO_AI_COVERAGE:
        blockers += [
            f"Rule 3f: '{f.assumption.text}' rests on AI review alone, which cannot carry a "
            f"{claim.claim_type.value} claim; it needs a check or an expert."
            for f in core
            if f.covered_tier is ProvenanceTier.AI_REVIEWED
        ]
    blockers += [f.disputed for f in core if f.disputed]  # rule 3g, 0.11.0
    supports = sorted((e for f in core for e in f.supports), key=lambda e: e.id)
    # rule 3c' (0.5.0): code checks alone, for the claim types in _CODE_MAY_SUPPORT
    code_checks = sorted(
        (c for f in core for c in ck_by[f.assumption.id] if c.outcome is CheckOutcome.PASS),
        key=lambda c: c.id,
    )
    by_code = (
        claim.claim_type in _CODE_MAY_SUPPORT
        and bool(core)
        and all(f.covered_tier is ProvenanceTier.DERIVED for f in core)
        and any(c.record_ids for c in code_checks)
        # an "exactly N" count can pass on a curated report that leaves records out
        and not any(f.assumption.params.count_op == "eq" for f in core)
        # rule 3e': an exchange that names a person needs an expert or counsel
        and not (exchange and any(f.assumption.params.person_ids for f in core))
    )
    # rule 3c'' (0.8.0): a phone-owner stipulation says whose phone it is, not who used it
    owner_only = [f for f in core if f.covering_stipulations]
    owner_cleared = by_code and bool(owner_only)
    if owner_cleared:
        by_code = False
        if not supports:
            blockers += [
                f"Rule 3c'': '{f.assumption.text}' names a person whom the phone-owner "
                f"stipulation {', '.join(f.covering_stipulations)} covers. That says whose "
                "phone it is, not who used it, so code checks alone do not carry this claim; "
                "it is supported once an expert accepts its supporting record."
                for f in owner_only
            ]
    if core and not supports and not by_code:
        waiting = sum(
            1
            for f in core
            for e in ev_by[f.assumption.id]
            if e.stance is Stance.SUPPORTS and e.status is EvidenceStatus.AI_ACCEPTED
        )
        if _AI_MAY_COVER:
            blockers.append(
                "Rule 3c: no supporting item on an observed record has been accepted by the AI "
                "reviewer, counsel or an expert."
            )
        else:
            blockers.append(
                "Rule 3c: no supporting item on an observed record has been accepted by an "
                "expert or counsel. AI review sorts evidence but cannot make a claim supported "
                "(decision 6)"
                + (f"; {waiting} AI-accepted item(s) await review." if waiting else ".")
                + (
                    ""
                    if claim.claim_type not in _CODE_MAY_SUPPORT or owner_cleared
                    else " Rule 3c': code checks alone do not carry this claim: they did not pass "
                    "on every core assumption, or an exact count, or an exchange of messages that "
                    "names a person, needs an expert or counsel."
                )
            )
    tested = len(blockers)  # rule 5b: the blockers after these stand against the claim
    notes: list[str] = []
    aside: list[str] = []  # rule 5b: so do the labels that rule 3d' sets aside for code checks
    # rule 1c: an unconfirmed near miss is listed for the expert; a wrong weekday blocks
    for f in core:
        for c in f.near_checks:
            line = (
                f"Rule 1c: '{f.assumption.text}': {c.detail} It contradicts the claim only once an "
                "expert confirms that the claim is about it."
            )
            (blockers if c.check_name == "claim_weekday" else notes).append(line)
    for f in findings:
        if not f.assumption.is_core:
            blockers += [
                f"Rule 3d: check {c.check_name} failed on non-core '{f.assumption.text}'."
                for c in f.failed_checks
            ]
            blockers += [
                f"Rule 3d: {e.record_id} contradicts non-core '{f.assumption.text}' ({_how(e)})."
                for e in f.contradicting
            ]
        if f.assumption.is_core:
            blockers += [
                f"Rule 1a: check {c.check_name} failed on '{f.assumption.text}', an assumption "
                f"an agent proposed: {c.detail} Contradiction found, confirm to finalize: it "
                "counts once an expert confirms the failed check."
                for c in f.awaiting_checks
            ]
            blockers += [
                f"Rule 1b: {e.record_id} contradicts '{f.assumption.text}' ({_how(e)}). "
                "Contradiction found, confirm to finalize: it counts once an expert or counsel "
                "accepts it."
                for e in f.unconfirmed
            ]
        else:
            blockers += [
                f"Rule 3d: {e.record_id} contradicts non-core '{f.assumption.text}' "
                f"({_how(e)}) and is not dismissed."
                for e in f.unconfirmed
            ]
        if (
            by_code
            # an expert's or counsel's accepted support takes another basis: 3d' never applies,
            # nor beside an accepted record that rule 2d took off the count (0.11.0)
            and not supports
            and not any(
                e.stance is Stance.SUPPORTS
                and e.status in _SUPPORT_ACCEPTED
                and e.tier is ProvenanceTier.OBSERVED
                for g in core
                for e in ev_by[g.assumption.id]
            )
            # who the claim is about passed its own checks, so identity doubts block there;
            # rule 3d'' (0.7.0): or the claim names no person, so there is no who to doubt
            and (
                any(g.assumption.kind is AssumptionKind.IDENTITY for g in core)
                or not any(g.assumption.params.person_ids for g in core)
            )
            and _time_settled_by_check(f, ck_by[f.assumption.id])
            # only open model labels: one that any reviewer accepted keeps blocking
            and all(e.status is EvidenceStatus.OPEN for e in f.complicating)
        ):
            # rules 3d' (0.6.0) and 3d'' (0.7.0): a time the check computed is not left open
            # by a model's "complicates"; the label stays on the claim for the expert
            notes += [
                f"Rule 3d': {e.record_id} complicates '{f.assumption.text}' and is not "
                "dismissed. The time check computed this time from the records, so the label "
                "does not block support by code checks; an expert can review it."
                for e in f.complicating
            ]
            aside += [
                f"Rule 3d: {e.record_id} complicates '{f.assumption.text}' and is not dismissed. "
                "The time check answers that label only for support by code checks. The claim "
                "waits while the label stands; an expert who finds it wrong dismisses it."
                for e in f.complicating
            ]
            continue
        blockers += [
            f"Rule 3d: {e.record_id} complicates '{f.assumption.text}' and is not dismissed."
            for e in f.complicating
        ]
    if blockers and read.against:  # rule 5a, 0.12.0
        reasons += [
            f"Rule 5a: {x.says()} differs from {', '.join(sorted(x.cites))} ({x.how()})."
            for x in read.against
        ]
        reasons += read.notes
        return decide(
            Verdict.CONTRADICTED,
            cited_part_ids=tuple(sorted(x.part.id for x in read.against)),
        )
    if blockers and all_shown:
        standing = [f.disputed for f in core if f.disputed]
        standing += [_uncovered_reason(f) for f in core if f.unconfirmed_people]
        standing += blockers[tested:] + aside
        if not standing:  # rule 5b
            by_expert = all(x.by_expert for x in read.parts)
            reasons.append(
                "Rule 5b: every part of the claim is shown by what it rests on, and was "
                + (
                    "accepted by an expert (expert-confirmed)."
                    if by_expert
                    else "accepted, some of them by counsel, not an expert (reviewed by counsel, "
                    "work product). An expert can confirm or override it."
                )
            )
            reasons += [
                f"Rule 5b: {x.says()}: rests on {_part_basis(x)} ({x.how()})." for x in read.parts
            ]
            reasons += read.notes
            return decide(
                Verdict.SUPPORTED,
                supported_basis=(
                    SupportedBasis.CONFIRMED if by_expert else SupportedBasis.COUNSEL_REVIEWED
                ),
                cited_part_ids=tuple(sorted(x.part.id for x in read.parts)),
            )
        read.gaps.append(
            "Rule 5b: every part of the claim was accepted as shown, but this stands against "
            f"it: {standing[0]}"
        )
    if blockers:
        # rule 3d': listed beside any blocker left; rule 5c: what the parts still lack
        reasons += blockers + notes + read.gaps + read.notes
        return decide(Verdict.UNPROVEN)

    expert_supports = [e for e in supports if e.status is EvidenceStatus.ACCEPTED]
    counsel_supports = [e for e in supports if e.status is EvidenceStatus.COUNSEL_ACCEPTED]
    ai_covered = any(f.covered_tier is ProvenanceTier.AI_REVIEWED for f in core)
    counsel_covered = any(f.covered_tier is ProvenanceTier.COUNSEL_REVIEWED for f in core)
    if read.missing and not by_code:  # rule 5d, 0.12.0
        reasons += [g for g, _ in read.missing] + read.notes
        reasons.append(
            "Rule 5d: people accepted the evidence for this claim, but not every part of it is "
            "shown and accepted, so it is unproven until each is, or an expert overrides the "
            "verdict."
        )
        return decide(Verdict.UNPROVEN)
    if said_no := [g for g, by_person in read.missing if by_person]:
        reasons += [
            *said_no,
            "Rule 5d: the code checks carry the claim all the same. The verdict stands; an expert "
            "can override it.",
        ]
    reasons += read.notes if read.parts else read.gaps  # gaps: why the answer does not count
    parts_by_counsel = not by_code and any(not x.by_expert for x in read.parts)
    part_ids = () if by_code else tuple(sorted(x.part.id for x in read.parts))
    if not parts_by_counsel and expert_supports and not ai_covered and not counsel_covered:
        basis = SupportedBasis.CONFIRMED
        cited_support = expert_supports
        reasons.append(
            "Rule 3: every core assumption is covered and the supporting evidence was accepted "
            "by an expert (expert-confirmed)."
        )
    elif by_code:
        # rule 3c': the checks carry the claim; no reviewed label is cited
        reasons.append(
            "Rule 3c': every core assumption passed its code checks against the records "
            "(supported by the records, code checks). No model label and no reviewer was used; "
            "an expert can confirm or override it."
        )
        reasons += notes  # rule 3d': the labels it did not let block
        for f in core:
            reasons.append(
                f"Rule 2: '{f.assumption.text}' covered at tier derived by "
                f"{', '.join(f.coverage().cited_ids)}."
            )
        return decide(
            Verdict.SUPPORTED,
            supported_basis=SupportedBasis.CHECKED,
            cited_check_ids=tuple(sorted({i for f in core for i in f.covering_checks})),
            cited_stipulation_ids=tuple(sorted({i for f in core for i in f.covering_stipulations})),
        )
    elif (expert_supports or counsel_supports) and not ai_covered:
        basis = SupportedBasis.COUNSEL_REVIEWED
        cited_support = expert_supports + counsel_supports
        reasons.append(
            "Rule 3: every core assumption is covered, and some of the support was accepted by "
            "counsel, not an expert (reviewed by counsel, work product). An expert can confirm "
            "or override it."
        )
    else:
        basis = SupportedBasis.AI_REVIEWED
        cited_support = supports
        reasons.append(
            "Rule 3: every core assumption is covered, but the support rests on the AI "
            "reviewer, not an expert (AI-reviewed). An expert can confirm or override it."
        )
    for f in core:
        tier = f.covered_tier.value if f.covered_tier else "none"
        reasons.append(
            f"Rule 2: '{f.assumption.text}' covered at tier {tier} by "
            f"{', '.join(f.coverage().cited_ids)}."
        )
    return decide(
        Verdict.SUPPORTED,
        supported_basis=basis,
        cited_evidence_ids=tuple(
            sorted({e.id for e in cited_support} | {i for f in core for i in f.covering_evidence})
        ),
        cited_check_ids=tuple(sorted({i for f in core for i in f.covering_checks})),
        cited_stipulation_ids=tuple(sorted({i for f in core for i in f.covering_stipulations})),
        cited_part_ids=part_ids,
    )
