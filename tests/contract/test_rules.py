"""Verdict rules 0.4.0 (core/audit/rules.py). Every rule in its docstring has a test here.

SYNTHETIC. The claims echo case01 (C06, C16, C17, C18, C20) only to name the trap each tests.
"""

from datetime import UTC, datetime
from types import MappingProxyType

import pytest

from core import contracts as c
from core.audit import rules
from core.contracts import (
    AssumptionKind as K,
)
from core.contracts import (
    CheckOutcome as O,
)
from core.contracts import (
    EvidenceStatus as S,
)
from core.contracts import (
    ProvenanceTier as T,
)
from core.contracts import (
    Stance,
    Verdict,
)

RUN = "run:test"
T0 = datetime(2026, 10, 7, tzinfo=UTC)
CLAIM = c.Claim(
    id="C1",
    paragraph_id="p",
    text="On March 12, PETROV wrote 'need 2 more by friday'.",
    claim_type=c.ClaimType.EVENT,  # the one claim type that needs no particular kind
    status=c.ClaimStatus.ACCEPTED,
)


def asm(n: int, kind: K = K.EVENT, *, core: bool = True, people=(), claim_id="C1", template=None):
    params = c.AssumptionParams(person_ids=tuple(people))
    return c.Assumption(
        id=f"asm:{claim_id}:t{n}",
        claim_id=claim_id,
        kind=kind,
        template_id=template or f"t{n}",
        template_version="1",
        params=params,
        text=f"assumption {n}",
        is_core=core,
        tier=T.INFERRED,
    )


def ev(n, a, stance=Stance.SUPPORTS, status=S.AI_ACCEPTED, tier=T.OBSERVED):
    rid = f"msg:item1:Chats!{n}"
    return c.EvidenceItem(
        id=f"ev:{a.id}|{rid}|x",
        assumption_id=a.id,
        record_id=rid,
        ref=c.SourceRef(source_id="item1", locator=f"Chats!{n}"),
        stance=stance,
        quote="q",
        quote_verified=True,
        rationale="r",
        tier=tier,
        status=status,
        model_run_id="m",
    )


def chk(a, outcome=O.PASS, name="time"):
    return c.CheckResult(
        id=c.check_id(a.id, name, "1"),
        assumption_id=a.id,
        check_name=name,
        check_version="1",
        outcome=outcome,
        searched="s",
        detail="d",
    )


def stip(person="person:petrov", status=c.StipulationStatus.CONFIRMED, device="dev:item1"):
    decided = status is not c.StipulationStatus.PROPOSED
    return c.Stipulation(
        id=c.stipulation_id(c.StipulationKind.DEVICE_OWNER, device),
        kind=c.StipulationKind.DEVICE_OWNER,
        subject_id=device,
        person_id=person,
        statement=f"{device} is {person}'s phone",
        status=status,
        decided_by="expert:pat" if decided else None,
        decided_at_utc=T0 if decided else None,
    )


def claim_of(claim_type: c.ClaimType) -> c.Claim:
    return CLAIM.model_copy(update={"claim_type": claim_type})


def decide(assumptions, evidence=(), checks=(), stipulations=(), claim=CLAIM):
    return rules.decide_verdict(
        claim, list(assumptions), list(evidence), list(checks), list(stipulations), RUN
    )


EVENT = asm(1)
TIME = asm(2, K.TIME)
SENDER = asm(0, K.IDENTITY, template="sender")
OK_SENDER = chk(SENDER, name="sender")


def test_version_is_not_a_stub():
    assert not rules.RULE_VERSION.endswith("-stub")


@pytest.fixture
def ai_events(monkeypatch):
    """The 0.1.0 rule: AI review alone may cover event assumptions. Decision 6 turned it off
    for the alpha; it returns only once a local model accepts 0 overreach traps on the signed
    probe set. These tests keep that path working for when it does."""
    monkeypatch.setattr(rules, "_AI_MAY_COVER", frozenset({K.EVENT}))
    monkeypatch.setattr(rules, "_SUPPORT_ACCEPTED", rules._REVIEWED)


# ------------------------------------------------------------ decision 6


def test_decision_6_ai_review_alone_covers_nothing():
    assert rules._AI_MAY_COVER == frozenset()
    assert rules._SUPPORT_ACCEPTED == frozenset({S.ACCEPTED, S.COUNSEL_ACCEPTED})


def test_decision_6_ai_accepted_event_waits_for_an_expert():
    """P079 on Qwen3-14B: 'don't work there anymore' AI-accepted as 'quit'. In the alpha that
    acceptance only sorts the item for the expert; the claim stays UNPROVEN."""
    d = decide([EVENT, TIME], [ev(1, EVENT)], [chk(TIME)])
    assert d.verdict is Verdict.UNPROVEN
    reasons = " ".join(d.reasons)
    assert "decision 6" in reasons and "1 AI-accepted item(s) await review" in reasons
    d = decide([EVENT, TIME], [ev(1, EVENT, status=S.ACCEPTED)], [chk(TIME)])
    assert d.verdict is Verdict.SUPPORTED
    assert d.supported_basis is c.SupportedBasis.CONFIRMED


def test_decision_6_ai_acceptance_cannot_stand_in_for_rule_3c():
    """A check covers the identity, but the only supporting label is AI-accepted."""
    who = asm(6, K.IDENTITY, template="contact_entry")
    d = decide(
        [who], [ev(1, who)], [chk(who, name="contact")], claim=claim_of(c.ClaimType.IDENTITY)
    )
    assert d.verdict is Verdict.UNPROVEN
    assert "Rule 3c" in " ".join(d.reasons)


# ------------------------------------------------------------ controls


def test_ai_reviewed_support(ai_events):
    d = decide([EVENT, TIME], [ev(1, EVENT)], [chk(TIME)])
    assert d.verdict is Verdict.SUPPORTED
    assert d.supported_basis is c.SupportedBasis.AI_REVIEWED
    assert "AI-reviewed" in " ".join(d.reasons)
    assert d.cited_evidence_ids == (ev(1, EVENT).id,)
    assert d.cited_check_ids == (chk(TIME).id,)
    assert d.id == c.verdict_id("C1", RUN) and d.rule_version == rules.RULE_VERSION
    assert d.confirmed_by is None


def test_expert_confirmed_support():
    d = decide([EVENT, TIME], [ev(1, EVENT, status=S.ACCEPTED)], [chk(TIME)])
    assert d.verdict is Verdict.SUPPORTED
    assert d.supported_basis is c.SupportedBasis.CONFIRMED


def test_expert_support_but_ai_coverage_elsewhere_is_ai_reviewed(ai_events):
    other = asm(3)
    d = decide(
        [EVENT, other],
        [ev(1, EVENT, status=S.ACCEPTED), ev(2, other, status=S.AI_ACCEPTED)],
    )
    assert d.verdict is Verdict.SUPPORTED
    assert d.supported_basis is c.SupportedBasis.AI_REVIEWED


def test_coverage_is_returned_per_core_assumption_and_never_written_back():
    d = decide([EVENT, TIME, asm(9, core=False)], [ev(1, EVENT, status=S.ACCEPTED)], [chk(TIME)])
    tiers = {cov.assumption_id: cov.tier for cov in d.coverage}
    assert tiers == {EVENT.id: T.CONFIRMED, TIME.id: T.DERIVED}
    assert EVENT.tier is T.INFERRED and TIME.tier is T.INFERRED


# ------------------------------------------------------------ rule 1: contradiction


def test_failed_check_contradicts_despite_accepted_support():
    d = decide([EVENT, TIME], [ev(1, EVENT, status=S.ACCEPTED)], [chk(TIME, O.FAIL)])
    assert d.verdict is Verdict.CONTRADICTED
    assert d.cited_check_ids == (chk(TIME, O.FAIL).id,)
    assert d.supported_basis is None


# rule 1a, 0.4.0: a failed check on an assumption an agent proposed waits for the expert


def agent(assumptions, evidence=(), checks=(), proposed=(), confirmed=(), claim=CLAIM):
    return rules.decide_verdict(
        claim,
        list(assumptions),
        list(evidence),
        list(checks),
        [],
        RUN,
        agent_proposed=frozenset(proposed),
        confirmed_fails=frozenset(confirmed),
    )


def test_version():
    assert rules.RULE_VERSION == "0.11.0"


def test_a_failed_check_on_an_agents_assumption_waits_for_the_expert():
    failed = chk(TIME, O.FAIL)
    d = agent([EVENT, TIME], [ev(1, EVENT, status=S.ACCEPTED)], [failed], proposed=[TIME.id])
    assert d.verdict is Verdict.UNPROVEN
    assert d.cited_check_ids == () and d.cited_evidence_ids == ()
    (why,) = [r for r in d.reasons if r.startswith("Rule 1a")]
    assert "an assumption an agent proposed" in why and CONFIRM in why
    assert "counts once an expert confirms the failed check" in why


def test_the_failure_counts_once_an_expert_confirms_it():
    failed = chk(TIME, O.FAIL)
    d = agent([EVENT, TIME], [ev(1, EVENT)], [failed], proposed=[TIME.id], confirmed=[failed.id])
    assert d.verdict is Verdict.CONTRADICTED and d.cited_check_ids == (failed.id,)
    assert "an expert confirmed the failure" in d.reasons[0]


def test_without_agent_inputs_a_failed_check_contradicts_as_in_0_3_0():
    failed = chk(TIME, O.FAIL)
    for d in (decide([EVENT, TIME], [], [failed]), agent([EVENT, TIME], [], [failed])):
        assert d.verdict is Verdict.CONTRADICTED and d.cited_check_ids == (failed.id,)
        assert "agent" not in d.reasons[0]


def test_a_confirm_or_an_agent_id_elsewhere_changes_nothing():
    failed = chk(TIME, O.FAIL)
    other = asm(9, K.TIME, claim_id="C2")
    # a confirm of a check on an assumption no agent proposed: the failure counted anyway
    d = agent([EVENT, TIME], [], [failed], proposed=[other.id], confirmed=[failed.id])
    assert d.verdict is Verdict.CONTRADICTED
    # an agent's assumption with no failed check: nothing waits
    d = agent([EVENT], [ev(1, EVENT, status=S.ACCEPTED)], [chk(EVENT)], proposed=[EVENT.id])
    assert d.verdict is Verdict.SUPPORTED


def test_a_waiting_failure_blocks_support_and_another_failure_still_contradicts():
    failed = chk(TIME, O.FAIL)
    d = agent(
        [EVENT, TIME],
        [ev(1, EVENT, status=S.ACCEPTED), ev(2, TIME, status=S.ACCEPTED)],
        [failed],
        proposed=[TIME.id],
    )
    assert d.verdict is Verdict.UNPROVEN
    plain = chk(EVENT, O.FAIL, name="sender")
    d = agent([EVENT, TIME], [], [failed, plain], proposed=[TIME.id])
    assert d.verdict is Verdict.CONTRADICTED and d.cited_check_ids == (plain.id,)


def test_a_failure_on_an_agents_context_assumption_blocks_support_as_before():
    side = asm(3, core=False)
    failed = chk(side, O.FAIL)
    d = agent([EVENT, side], [ev(1, EVENT, status=S.ACCEPTED)], [failed], proposed=[side.id])
    assert d.verdict is Verdict.UNPROVEN
    assert any(r.startswith("Rule 3d: check time failed on non-core") for r in d.reasons)


CONFIRM = "Contradiction found, confirm to finalize"
PROBE = "cloud-bench/2026-11-01/probe-event (synthetic test entry)"


@pytest.fixture
def auto_event(monkeypatch):
    """An allow-set entry for event claims, as a later signed rules version would add one."""
    monkeypatch.setattr(rules, "_AUTO_CONTRADICT", MappingProxyType({c.ClaimType.EVENT: PROBE}))


def test_0_3_0_allow_set_starts_empty():
    assert rules.auto_contradict() == {}


@pytest.mark.parametrize("status", [S.OPEN, S.AI_ACCEPTED])
@pytest.mark.parametrize("tier", [T.OBSERVED, T.DERIVED])
def test_0_3_0_unaccepted_model_contradiction_never_contradicts(status, tier):
    """PR #90 URGENT FIX: a model's (or the AI reviewer's) 'contradicts' waits for the expert."""
    against = ev(2, EVENT, Stance.CONTRADICTS, status, tier)
    d = decide([EVENT], [ev(1, EVENT, status=S.ACCEPTED), against])
    assert d.verdict is Verdict.UNPROVEN
    assert d.cited_evidence_ids == ()
    why = " ".join(d.reasons)
    assert f"Rule 1b: {against.record_id} contradicts" in why and CONFIRM in why


@pytest.mark.parametrize("before", [S.OPEN, S.AI_ACCEPTED])
def test_0_3_0_expert_accepted_contradiction_contradicts(before):
    against = ev(2, EVENT, Stance.CONTRADICTS, before)
    accepted = against.model_copy(update={"status": S.ACCEPTED})
    d = decide([EVENT], [ev(1, EVENT), accepted])
    assert d.verdict is Verdict.CONTRADICTED
    assert d.cited_evidence_ids == (accepted.id,)
    assert "accepted by an expert" in " ".join(d.reasons)


def test_0_3_0_allow_set_restores_automation_for_its_claim_type_only(auto_event):
    against = ev(2, EVENT, Stance.CONTRADICTS, S.OPEN)
    assert decide([EVENT], [ev(1, EVENT), against]).verdict is Verdict.CONTRADICTED
    who = asm(6, K.IDENTITY, template="person_identity")
    d = decide(
        [who], [ev(2, who, Stance.CONTRADICTS, S.OPEN)], claim=claim_of(c.ClaimType.IDENTITY)
    )
    assert d.verdict is Verdict.UNPROVEN
    assert rules.auto_contradict() == {c.ClaimType.EVENT: PROBE}


def test_unreviewed_contradiction_on_inferred_record_never_counts(auto_event):
    d = decide([EVENT], [ev(1, EVENT), ev(2, EVENT, Stance.CONTRADICTS, S.OPEN, T.INFERRED)])
    assert d.verdict is Verdict.UNPROVEN


def test_dismissed_contradiction_is_ignored():
    d = decide(
        [EVENT],
        [ev(1, EVENT, status=S.ACCEPTED), ev(2, EVENT, Stance.CONTRADICTS, S.DISMISSED)],
    )
    assert d.verdict is Verdict.SUPPORTED


@pytest.mark.parametrize("status", [S.OPEN, S.AI_ACCEPTED])
def test_decision_2_model_contradicts_on_meaning_waits_even_when_allowed(status, auto_event):
    """C06, C13, C20: a model's 'contradicts' on a meaning stays unproven, allow-set or not."""
    meaning = asm(3, K.MEANING)
    d = decide([EVENT, meaning], [ev(1, EVENT), ev(2, meaning, Stance.CONTRADICTS, status)])
    assert d.verdict is Verdict.UNPROVEN
    assert CONFIRM in " ".join(d.reasons)


def test_decision_2_expert_accepted_contradiction_on_meaning_counts():
    meaning = asm(3, K.MEANING)
    d = decide([meaning], [ev(2, meaning, Stance.CONTRADICTS, S.ACCEPTED)])
    assert d.verdict is Verdict.CONTRADICTED


@pytest.mark.parametrize("status", [S.OPEN, S.AI_ACCEPTED])
def test_0_2_1_model_contradicts_cannot_overrule_a_passed_check(status, auto_event):
    """Mac run ¶10.1 (C12): the sender check passed on the receiving phone's copy of the
    message, and the 14B labeled that same copy 'contradicts'. It only complicates."""
    sender = asm(6, K.IDENTITY, people=("person:petrov",))
    passed = chk(sender, name="sender")
    against = ev(2, sender, Stance.CONTRADICTS, status)
    d = decide([sender], [ev(1, sender, status=S.ACCEPTED), against], [passed], [stip()])
    assert d.verdict is Verdict.UNPROVEN
    assert CONFIRM in " ".join(d.reasons)
    # The expert dismisses it, and the claim is supported.
    dismissed = against.model_copy(update={"status": S.DISMISSED})
    d = decide([sender], [ev(1, sender, status=S.ACCEPTED), dismissed], [passed], [stip()])
    assert d.verdict is Verdict.SUPPORTED


def test_0_2_1_expert_accepted_contradiction_still_beats_a_passed_check():
    d = decide([TIME], [ev(2, TIME, Stance.CONTRADICTS, S.ACCEPTED)], [chk(TIME)])
    assert d.verdict is Verdict.CONTRADICTED


def test_0_2_1_model_contradicts_counts_when_a_check_did_not_pass(auto_event):
    """Only for a claim type in the allow-set (rules 0.3.0)."""
    d = decide([TIME], [ev(2, TIME, Stance.CONTRADICTS, S.OPEN)], [chk(TIME, O.INCONCLUSIVE)])
    assert d.verdict is Verdict.CONTRADICTED
    passed, unsure = chk(TIME), chk(TIME, O.INCONCLUSIVE, name="other")
    d = decide([TIME], [ev(2, TIME, Stance.CONTRADICTS, S.OPEN)], [passed, unsure])
    assert d.verdict is Verdict.CONTRADICTED


@pytest.mark.parametrize("status", [S.OPEN, S.ACCEPTED])
def test_contradiction_on_non_core_assumption_blocks_support_only(status):
    side = asm(9, core=False)
    d = decide(
        [EVENT, side], [ev(1, EVENT, status=S.ACCEPTED), ev(2, side, Stance.CONTRADICTS, status)]
    )
    assert d.verdict is Verdict.UNPROVEN
    assert "contradicts non-core 'assumption 9'" in " ".join(d.reasons)
    assert CONFIRM not in " ".join(d.reasons)


# ------------------------------------------------------------ rule 2: coverage


def test_unreviewed_or_dismissed_support_does_not_cover():
    for status in (S.OPEN, S.DISMISSED):
        assert decide([EVENT], [ev(1, EVENT, status=status)]).verdict is Verdict.UNPROVEN


def test_decision_4_inferred_record_never_covers():
    """C17: a machine translation, even accepted by an expert, stays unproven."""
    meaning = asm(3, K.MEANING)
    d = decide(
        [EVENT, meaning],
        [ev(1, EVENT, status=S.ACCEPTED), ev(2, meaning, status=S.ACCEPTED, tier=T.INFERRED)],
        claim=claim_of(c.ClaimType.CONTENT_MEANING),
    )
    assert d.verdict is Verdict.UNPROVEN


def test_inconclusive_check_does_not_cover():
    assert decide([EVENT, TIME], [ev(1, EVENT)], [chk(TIME, O.INCONCLUSIVE)]).verdict is (
        Verdict.UNPROVEN
    )


def test_one_inconclusive_check_spoils_a_pass():
    checks = [chk(TIME), chk(TIME, O.INCONCLUSIVE, "other")]
    assert decide([EVENT, TIME], [ev(1, EVENT)], checks).verdict is Verdict.UNPROVEN


@pytest.mark.parametrize("kind", [K.IDENTITY, K.TIME, K.COMPLETENESS, K.MEANING])
def test_ai_review_alone_covers_only_event_assumptions(kind):
    """C16, C18, absence claims, C06 and C20: identity, timing, silence and meaning need a
    check or an expert, never the AI reviewer alone."""
    a = asm(5, kind)
    d = decide([a], [ev(1, a)])
    assert d.verdict is Verdict.UNPROVEN
    assert "AI review alone does not cover it" in " ".join(d.reasons)
    assert decide([a], [ev(1, a, status=S.ACCEPTED)]).verdict is Verdict.SUPPORTED


@pytest.mark.parametrize("template", ["authorship", "person_identity", "sender"])
def test_ai_review_never_covers_a_real_identity_template(template):
    """Thread 4's identity templates (core/audit/assumptions.py) are identity assumptions."""
    who = asm(6, K.IDENTITY, people=("person:petrov",), template=template)
    d = decide([EVENT, who], [ev(1, EVENT), ev(2, who)], stipulations=[stip()])
    assert d.verdict is Verdict.UNPROVEN
    assert {cov.assumption_id: cov.covered for cov in d.coverage}[who.id] is False


def test_accept_everything_reviewer_cannot_support_a_meaning_claim():
    """Thread 7's stand-in run: C06 and C20 came out SUPPORTED when meaning was AI-coverable."""
    meaning = asm(3, K.MEANING, template="meaning")
    d = decide(
        [EVENT, meaning],
        [ev(1, EVENT), ev(2, meaning)],
        claim=claim_of(c.ClaimType.CONTENT_MEANING),
    )
    assert d.verdict is Verdict.UNPROVEN


@pytest.mark.parametrize("status", [S.OPEN, S.AI_ACCEPTED])
def test_model_contradiction_can_contradict_identity_once_confirmed(status):
    """C19: 'who is alex turner?' contradicts 'one person' through stance, not a check, once
    the expert confirms it (rules 0.3.0)."""
    who = asm(6, K.IDENTITY, template="person_identity")
    against = ev(2, who, Stance.CONTRADICTS, status)
    d = decide([who], [against], claim=claim_of(c.ClaimType.IDENTITY))
    assert d.verdict is Verdict.UNPROVEN
    confirmed = against.model_copy(update={"status": S.ACCEPTED})
    d = decide([who], [confirmed], claim=claim_of(c.ClaimType.IDENTITY))
    assert d.verdict is Verdict.CONTRADICTED


def test_decision_3_unconfirmed_ownership_never_covers():
    sender = asm(6, K.IDENTITY, people=("person:petrov",))
    parts = ([EVENT, sender], [ev(1, EVENT, status=S.ACCEPTED)], [chk(sender, name="sender")])
    proposed = stip(status=c.StipulationStatus.PROPOSED)
    d = decide(*parts, [proposed])
    assert d.verdict is Verdict.UNPROVEN
    assert "no expert has confirmed it" in " ".join(d.reasons)
    d = decide(*parts, [stip()])
    assert d.verdict is Verdict.SUPPORTED
    assert d.cited_stipulation_ids == (stip().id,)


def test_foreign_items_are_ignored():
    other = asm(1, claim_id="C2")
    d = decide([EVENT, TIME], [ev(1, other)], [chk(other), chk(TIME)])
    assert d.verdict is Verdict.UNPROVEN
    assert "other claims" in d.reasons[0]


# ------------------------------------------------------------ rule 3: SUPPORTED conditions


def test_no_core_assumption_is_never_supported():
    assert decide([], []).verdict is Verdict.UNPROVEN
    side = asm(9, core=False)
    assert decide([side], [ev(1, side)]).verdict is Verdict.UNPROVEN


def test_checks_alone_never_support():
    """CLAUDE.md: SUPPORTED needs an accepted label on observed evidence too."""
    d = decide([TIME], [], [chk(TIME)])
    assert d.verdict is Verdict.UNPROVEN
    assert "Rule 3c" in " ".join(d.reasons)


def test_communication_claim_needs_a_sender():
    """C16 with a stand-in that tests only 'the message exists': who wrote it on the shared
    account was never an assumption, so the claim is not supported."""
    comm = claim_of(c.ClaimType.COMMUNICATION)
    d = decide([EVENT], [ev(1, EVENT)], claim=comm)
    assert d.verdict is Verdict.UNPROVEN
    assert "Rule 3e" in " ".join(d.reasons)
    d = decide([EVENT, SENDER], [ev(1, EVENT, status=S.ACCEPTED)], [OK_SENDER], claim=comm)
    assert d.verdict is Verdict.SUPPORTED
    author = asm(9, K.IDENTITY, template="authorship")  # no check can test authorship
    d = decide([EVENT, SENDER, author], [ev(1, EVENT), ev(2, author)], [OK_SENDER], claim=comm)
    assert d.verdict is Verdict.UNPROVEN


@pytest.mark.parametrize(
    ("claim_type", "kind"),
    [
        (c.ClaimType.COMMUNICATION, K.IDENTITY),
        (c.ClaimType.CONTENT_MEANING, K.MEANING),
        (c.ClaimType.IDENTITY, K.IDENTITY),
        (c.ClaimType.ABSENCE, K.COMPLETENESS),
        (c.ClaimType.COUNT, K.COMPLETENESS),
        (c.ClaimType.TIMING, K.TIME),
    ],
)
def test_claim_type_needs_its_assumption_kind(claim_type, kind):
    """Rule 3e: a meaning claim tested only on 'the message exists' is not supported."""
    claim = claim_of(claim_type)
    d = decide([EVENT], [ev(1, EVENT, status=S.ACCEPTED)], claim=claim)
    assert d.verdict is Verdict.UNPROVEN
    assert "Rule 3e" in " ".join(d.reasons)
    a = asm(7, kind)
    d = decide([EVENT, a], [ev(1, EVENT, status=S.ACCEPTED)], [chk(a)], claim=claim)
    assert d.verdict is Verdict.SUPPORTED


@pytest.mark.parametrize(
    "claim_type", [c.ClaimType.ROLE, c.ClaimType.IDENTITY, c.ClaimType.CONTENT_MEANING]
)
def test_interpretive_claims_never_rest_on_ai_coverage(claim_type, ai_events):
    """Rule 3f: a role template is an event assumption, but 'PETROV directed REYES' (C13)
    is interpretation."""
    role = asm(8, K.EVENT, template="role")
    needed = {
        c.ClaimType.IDENTITY: [asm(7, K.IDENTITY)],
        c.ClaimType.CONTENT_MEANING: [asm(7, K.MEANING)],
    }.get(claim_type, [])
    checks = [chk(a) for a in needed]
    d = decide([role, *needed], [ev(1, role)], checks, claim=claim_of(claim_type))
    assert d.verdict is Verdict.UNPROVEN
    assert "Rule 3f" in " ".join(d.reasons)
    d = decide(
        [role, *needed], [ev(1, role, status=S.ACCEPTED)], checks, claim=claim_of(claim_type)
    )
    assert d.verdict is Verdict.SUPPORTED


def test_identity_claim_covered_by_checks_may_cite_ai_support(ai_events):
    """C01, C02: the contact or same-account check covers the identity; the AI-accepted
    record only satisfies rule 3c, so the claim is SUPPORTED (AI-reviewed)."""
    who = asm(6, K.IDENTITY, template="contact_entry")
    d = decide(
        [who], [ev(1, who)], [chk(who, name="contact")], claim=claim_of(c.ClaimType.IDENTITY)
    )
    assert d.verdict is Verdict.SUPPORTED
    assert d.supported_basis is c.SupportedBasis.AI_REVIEWED


def test_derived_record_covers_but_does_not_satisfy_rule_3c():
    d = decide([EVENT], [ev(1, EVENT, tier=T.DERIVED)])
    assert d.verdict is Verdict.UNPROVEN


@pytest.mark.parametrize("status", [S.OPEN, S.AI_ACCEPTED, S.ACCEPTED])
def test_any_live_complication_blocks_support(status):
    d = decide([EVENT], [ev(1, EVENT), ev(2, EVENT, Stance.COMPLICATES, status)])
    assert d.verdict is Verdict.UNPROVEN


def test_irrelevant_items_change_nothing():
    d = decide(
        [EVENT], [ev(1, EVENT, status=S.ACCEPTED), ev(2, EVENT, Stance.IRRELEVANT, S.ACCEPTED)]
    )
    assert d.verdict is Verdict.SUPPORTED


def test_order_of_inputs_does_not_matter():
    items = [ev(1, EVENT), ev(2, EVENT, status=S.ACCEPTED), ev(3, TIME, Stance.IRRELEVANT)]
    a = decide([EVENT, TIME], items, [chk(TIME)])
    b = decide([TIME, EVENT], items[::-1], [chk(TIME)])
    assert a.model_dump(exclude={"decided_at_utc"}) == b.model_dump(exclude={"decided_at_utc"})
