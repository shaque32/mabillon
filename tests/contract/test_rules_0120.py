"""Rules 0.12.0: rule 5, what decisions on the parts of a claim may do to its verdict.

SYNTHETIC. The claims echo the trap each test is about; no case is read here."""

from __future__ import annotations

import hashlib
import itertools
from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from core import contracts as c
from core.audit import claim_answer, rules
from core.audit.invariants import FORBIDDEN_WORDS
from core.contracts import AssumptionKind as K
from core.contracts import CheckOutcome as O
from core.contracts import ClaimType, Stance, SupportedBasis, Verdict
from core.contracts import EvidenceStatus as S
from core.contracts import PartAction as A
from core.contracts import PartFinding as F
from core.contracts import ProvenanceTier as T
from tests.contract.test_rules import asm, chk, ev, stip
from tests.test_claim_search_checks import Phone
from tests.test_claim_search_checks import part as answered

RUN, AT = "run:test", datetime(2026, 12, 25, tzinfo=UTC)
TEXT = "On March 12, PETROV wrote to ORLOV on Signal."
WHOLE = ("On March 12,", "PETROV wrote to ORLOV", "on Signal.")
MSG, OTHER = "msg:item1:Chats!7", "msg:item1:Chats!90"
YES = ("expert", "counsel")
UNPROVEN, SUPPORTED, CONTRADICTED = Verdict.UNPROVEN, Verdict.SUPPORTED, Verdict.CONTRADICTED


def claim(text: str = TEXT, kind: ClaimType = ClaimType.COMMUNICATION) -> c.Claim:
    return c.Claim(
        id="C1", paragraph_id="p", text=text, claim_type=kind, status=c.ClaimStatus.ACCEPTED
    )


def rec(rid: str = MSG, tier: T = T.OBSERVED, content: str = "as stored") -> c.PartRecord:
    return c.PartRecord(record_id=rid, quote="q", tier=tier, sha256=c.text_sha256(rid + content))


def found(*ids: str, n: int | None = None, least=None, carry=True, **filters) -> c.PartSearch:
    n = len(ids) if n is None else n
    return c.PartSearch(
        search="messages",
        filters=tuple(sorted(filters.items())),
        found=n,
        least=n if least is None else least,
        record_ids=ids,
        can_carry=carry,
    )


def says(p, action=A.ACCEPT, who="expert", finding=None, reason="", name="Dana Reyes", part_id=""):
    return c.PartDecision(
        part_id=part_id or p.id,
        reviewer_kind=who,
        reviewer=f"{who}:{name}",
        action=action,
        finding=finding,
        reason=reason or ("I read the whole chat" if finding else ""),
        decided_at_utc=AT,
    )


def part(words, finding=F.SHOWN, by="expert", *, records=None, searches=(), held=None,
         text=TEXT, claim_id="C1", to=None, **kw) -> c.ClaimPart:  # fmt: skip
    """by: who accepted it, "rejected" by an expert, or None; to: what an expert overruled it to."""
    records = (rec(),) if records is None else tuple(records)
    confirm = (
        c.PartConfirm(subject="acct:signal:1", value="person:orlov", held_by=held)
        if finding is F.CONFIRM
        else None
    )
    seen = (claim_id, c.text_sha256(text), words, finding, records, tuple(searches), confirm)
    p = c.ClaimPart(
        id=c.claim_part_id(*seen),
        claim_id=claim_id,
        claim_sha256=seen[1],
        words=words,
        finding=finding,
        records=records,
        searches=tuple(searches),
        confirm=confirm,
        **kw,
    )
    if to is not None:
        d = (says(p, A.OVERRULE, finding=to),)
    elif by == "rejected":
        d = (says(p, A.REJECT),)
    else:
        d = (says(p, who=by),) if by else ()
    return with_(p, *d)


def with_(p, *decisions):
    return c.ClaimPart.model_validate({**p.model_dump(), "decisions": decisions})


def shown(words=WHOLE, text=TEXT, **kw) -> list[c.ClaimPart]:
    return [part(w, text=text, **kw) for w in words]


def linked(parts, same=True, name="Dana Reyes", reason="", ids=None) -> c.SameEvent:
    """An expert's answer to "Are these records about the same event?" """
    return c.SameEvent(
        claim_id="C1",
        part_ids=ids or tuple(p.id for p in parts),
        same=same,
        reviewer=f"expert:{name}",
        reason=reason,
        decided_at_utc=AT,
    )


def decide(parts, assumptions=(), evidence=(), checks=(), stipulations=(), cl=None, **kw):
    return rules.decide_verdict(
        cl or claim(),
        list(assumptions),
        list(evidence),
        list(checks),
        list(stipulations),
        RUN,
        claim_parts=parts,
        **kw,
    )


def alone(text, kind=ClaimType.COMMUNICATION, **kw):
    """The verdict on a claim that is one part."""
    return decide([part(text, text=text, **kw)], cl=claim(text, kind))


def why(d) -> str:
    return "\n".join(d.reasons)


# ------------------------------------------------------------ no parts: as under 0.11.0

NEW = (
    " Rule 3c': code checks alone do not carry this claim: they did not pass on every core "
    "assumption, or an exact count, or an exchange of messages that names a person, needs an "
    "expert or counsel."
)
SIGNED = (
    " Rule 3c': code checks alone do not cover every core assumption, or an exact count needs an "
    "expert."
)


def _count(op="eq", n=2, each_way=False, people=()):
    p = c.AssumptionParams(count_op=op, expected_count=n, each_way=each_way, person_ids=people)
    return asm(3, K.COMPLETENESS).model_copy(update={"params": p})


def _today():
    """A table over rules 1 to 4: every stance, status, tier and check on two assumptions, then
    every review of three counted records."""
    for kind, ctype, core, note in itertools.product(
        (K.EVENT, K.IDENTITY),
        (ClaimType.EVENT, ClaimType.COMMUNICATION, ClaimType.CONTENT_MEANING),
        (True, False),
        (True, False),
    ):
        a, b = asm(1, kind, people=("person:petrov",)), asm(2, K.TIME, core=core)
        for stance, status, tier, one, two, own in itertools.product(
            Stance,
            S,
            (T.OBSERVED, T.INFERRED),
            (None, *O),
            (O.PASS, O.FAIL),
            (None, *c.StipulationStatus),
        ):
            checks = [chk(b, two)] + ([chk(a, one, "sender")] if one else [])
            yield (
                (
                    claim(kind=ctype),
                    [a, b],
                    [ev(1, a, stance, status, tier)]
                    + ([ev(2, b, Stance.COMPLICATES, S.OPEN)] if note else []),
                    [k.model_copy(update={"record_ids": (MSG,)}) for k in checks],
                    [stip(status=own)] if own else [],
                ),
                {},
            )
    for (op, n), each, out, reviews, near in itertools.product(
        (("eq", 2), ("ge", 2), ("ge", 3), ("le", 2)),
        (True, False),
        O,
        itertools.product((S.OPEN, S.ACCEPTED, S.DISMISSED, S.COUNSEL_ACCEPTED), repeat=3),
        (None, "open", "confirmed"),
    ):
        a, b = _count(op, n, each, ("person:petrov",)), asm(2, K.TIME)
        items = [ev(i, a, status=s) for i, s in enumerate(reviews)]
        k = chk(a, out, "count").model_copy(
            update={"record_ids": tuple(e.record_id for e in items)}
        )
        m = chk(b, O.INCONCLUSIVE, "nearest_record")
        yield (
            (
                claim(kind=ClaimType.COMMUNICATION),
                [a, b] if near else [a],
                items,
                [k, m] if near else [k],
                [],
            ),
            {
                "expert_dismissed": frozenset(e.id for e in items if e.status is S.DISMISSED),
                "confirmed_near": frozenset({m.id} if near == "confirmed" else ()),
                "counted": {
                    k.id: {
                        e.record_id: rules.Counted(i % 2 == 0, items[min(i, 1)].record_id)
                        for i, e in enumerate(items)
                    }
                },
            },
        )


def _bytes(d: c.VerdictDecision) -> str:
    seen = d.model_dump(mode="json", exclude={"decided_at_utc", "rule_version", "cited_part_ids"})
    seen["reasons"] = [r.replace(NEW, SIGNED) for r in seen["reasons"]]
    return c.canonical_json(seen)


# Written by the signed rules 0.11.0, before rule 5, over _today(). A signed change to rules 1 to 4
# moves it: take it again from the rules without rule 5. The correction 0.12.0 makes to rule 3d'
# needs a record off the count beside a label on the time, which this table does not hold.
TODAY = "feb4a36c1df24ce98c3cc46c5019a1565f9bbf4c32924cb373ec3bcd8236b744"


def test_with_no_parts_every_decision_is_byte_for_byte_that_of_0_11_0():
    """But for the one sentence under rule 3c that 0.12.0 corrects."""
    h, n, seen, corrected = hashlib.sha256(), 0, set(), 0
    for args, kw in _today():
        d = rules.decide_verdict(*args, RUN, **kw)
        assert _bytes(d) == _bytes(rules.decide_verdict(*args, RUN, **kw, claim_parts=()))
        assert d.cited_part_ids == () and "Rule 5" not in why(d)
        h.update(_bytes(d).encode())
        n += 1
        corrected += NEW in why(d)
        seen.add((d.verdict, d.supported_basis))
    assert n == 30720 + 4608 and corrected
    assert seen == {
        (UNPROVEN, None),
        (CONTRADICTED, None),
        (SUPPORTED, SupportedBasis.CONFIRMED),
        (SUPPORTED, SupportedBasis.COUNSEL_REVIEWED),
        (SUPPORTED, SupportedBasis.CHECKED),
    }
    assert h.hexdigest() == TODAY


def test_an_exchange_that_names_a_person_gives_a_true_reason():
    """Rules 0.10.0 keep it open though its count passed; the signed sentence said it had not."""
    a = _count("ge", 2, True, ("person:petrov",))
    k = chk(a, name="count").model_copy(update={"record_ids": (MSG,)})
    d = decide((), [a], checks=[k])
    assert d.verdict is UNPROVEN and NEW in why(d) and SIGNED not in why(d)


# ------------------------------------------------------------ 3d' beside a record off the count


def _corner(stray, label, op="ge"):
    """A count whose checks pass, a "complicates" label on its time, and a supporting item on a
    record the count check does not name."""
    count, when = _count(op, 1), asm(2, K.TIME)
    named = {"record_ids": (MSG,)}
    items = [ev(90, count, status=stray), ev(7, when, Stance.COMPLICATES, label)]
    assert items[0].record_id == OTHER and items[1].record_id == MSG
    return {
        "assumptions": [count, when],
        "evidence": items,
        "checks": [
            chk(count, name="count").model_copy(update=named),
            chk(when, name="record_time").model_copy(update=named),
        ],
        "cl": claim("PETROV sent a message on March 12.", ClaimType.COUNT),
        "expert_dismissed": frozenset(e.id for e in items if e.status is S.DISMISSED),
    }


@pytest.mark.parametrize("op", ["ge", "le"])
@pytest.mark.parametrize(
    ("stray", "label", "want"),
    [
        (S.OPEN, S.OPEN, SUPPORTED),  # rule 3d', as signed in 0.6.0 and 0.7.0
        (S.DISMISSED, S.OPEN, SUPPORTED),
        (S.AI_ACCEPTED, S.OPEN, SUPPORTED),
        (S.ACCEPTED, S.OPEN, UNPROVEN),  # 0.11.0 said supported
        (S.COUNSEL_ACCEPTED, S.OPEN, UNPROVEN),
        (S.ACCEPTED, S.DISMISSED, SUPPORTED),  # nothing is left to set aside
    ],
)
def test_an_open_label_blocks_beside_an_accepted_record_off_the_count(op, stray, label, want):
    d = decide((), **_corner(stray, label, op))
    assert d.verdict is want
    if want is SUPPORTED:
        assert d.supported_basis is SupportedBasis.CHECKED
    else:
        assert f"Rule 3d: {MSG} complicates" in why(d)


@pytest.mark.parametrize("by", YES)
@pytest.mark.parametrize(
    ("label", "want"), [(S.OPEN, UNPROVEN), (S.AI_ACCEPTED, UNPROVEN), (S.DISMISSED, SUPPORTED)]
)
def test_a_label_set_aside_for_code_checks_still_stands_against_accepted_parts(by, label, want):
    """No core identity row, so code checks cannot carry the claim and its parts have to. Rule 3d'
    answers the label for code checks alone."""
    text = "A call was made at 9:04 p.m."
    when = asm(1, K.TIME)
    item = ev(7, when, Stance.COMPLICATES, label)
    on = chk(when, name="record_time").model_copy(update={"record_ids": (MSG,)})
    parts = [part(text, by=by, text=text)]
    d = decide(parts, [when], [item], [on], cl=claim(text))
    assert d.verdict is want
    if want is UNPROVEN:
        assert f"this stands against it: Rule 3d: {item.record_id} complicates" in why(d)
    else:
        assert d.cited_part_ids == (parts[0].id,)
    # without the parts nothing changes: the claim lacks its sender
    assert decide((), [when], [item], [on], cl=claim(text)).verdict is UNPROVEN


@pytest.mark.parametrize(
    "who",
    ["GARCÍA", "MUN\u0303OZ", "ПЕТРОВ", "McDONALD", "WEIß", "张伟", "A.B.", "the SUBJECT-1"],
)
def test_who_somebody_is_stays_open_in_any_alphabet(who):
    text = f"The user of the account is {who}."
    d = decide([part(text, text=text)], cl=claim(text))
    assert d.verdict is UNPROVEN and "says who somebody is" in why(d)


@pytest.mark.parametrize("what", ["SMS", "U.S. mail", "PETROV's", "a phone", "in Ávila"])
def test_what_says_who_nobody_is(what):
    text = f"It was {what}."
    assert "says who somebody is" not in why(decide([part(text, text=text)], cl=claim(text)))


@pytest.mark.parametrize("stray", [S.ACCEPTED, S.COUNSEL_ACCEPTED])
def test_no_accepted_part_sets_that_label_aside(stray):
    text = "PETROV sent a message on March 12."
    for who, to, on in itertools.product(YES, (None, F.SHOWN), ((MSG,), (OTHER,), (MSG, OTHER))):
        kw = {"text": text, "to": to, "records": [rec(i) for i in on]}
        if to is None:
            kw["by"] = who
        search = [found(MSG, app="signal")]
        for parts in (
            [part(text, searches=search, **kw)],
            [part("PETROV sent a message", searches=search, **kw), part("on March 12.", **kw)],
        ):
            same = [linked(parts)] if len(parts) > 1 else []
            got = decide(parts, **_corner(stray, S.OPEN), same_event=same)
            # the parts are all shown and accepted, and the label alone holds the claim
            assert got.verdict is UNPROVEN and "this stands against it: Rule 3d: " in why(got)


# ------------------------------------------------------------ the table: finding by decision


@pytest.mark.parametrize("held", [None, "link:1"])
@pytest.mark.parametrize("by", [None, "rejected", *YES])
@pytest.mark.parametrize("finding", list(F))
def test_one_part_by_finding_and_decision(finding, by, held):
    """The other two parts are shown and an expert accepted them."""
    a, b, d = WHOLE
    parts = [part(a), part(b, finding, by, held=held), part(d)]
    got = decide(parts)
    if finding is F.DIFFERS and by in YES:
        want = CONTRADICTED
    elif by in YES and (finding is F.SHOWN or (finding is F.CONFIRM and held)):
        want = SUPPORTED
    else:
        want = UNPROVEN
    assert got.verdict is want, why(got)
    if want is UNPROVEN:
        assert got.cited_part_ids == () and f"Rule 5c: {b!r}" in why(got)
    if want is CONTRADICTED:
        assert got.cited_part_ids == (parts[1].id,)
        assert f"Rule 5a: {b!r} differs from {MSG}" in why(got)
    if want is SUPPORTED:
        assert set(got.cited_part_ids) == {p.id for p in parts}
        assert got.supported_basis is (
            SupportedBasis.CONFIRMED if by == "expert" else SupportedBasis.COUNSEL_REVIEWED
        )


def test_every_mix_of_three_parts():
    """Supported only when each part is accepted and shown (or confirmed in the case), contradicted
    only on an accepted "differs"."""
    states = [
        (s, part(w, *s[:2], held=s[2]))
        for w in WHOLE
        for s in itertools.product(F, (None, "rejected", *YES), (None, "link:1"))
    ]
    n = len(states) // 3
    for mix in itertools.product(states[:n], states[n : 2 * n], states[2 * n :]):
        d = decide([p for _, p in mix])
        ok = all(by in YES and (f is F.SHOWN or (f is F.CONFIRM and h)) for (f, by, h), _ in mix)
        assert (d.verdict is SUPPORTED) == ok, ([s for s, _ in mix], d.reasons)
        hit = any(f is F.DIFFERS and by in YES for (f, by, _), _ in mix)
        # the same record under every part: a rejected or an unconfirmed one takes it away
        doubt = any(by == "rejected" or (f is F.CONFIRM and not h) for (f, by, h), _ in mix)
        assert (d.verdict is CONTRADICTED) == (hit and not doubt), ([s for s, _ in mix], d.reasons)
        if d.verdict is SUPPORTED:
            by_counsel = any(by == "counsel" for (_, by, _), _ in mix)
            assert (d.supported_basis is SupportedBasis.COUNSEL_REVIEWED) == by_counsel


def test_open_undecided_and_unconfirmed_parts_are_named():
    a, b, d = WHOLE
    got = decide([part(a, F.OPEN), part(b, F.CONFIRM), part(d, by=None)])
    assert got.verdict is UNPROVEN
    assert f"{a!r} is open" in why(got)
    assert f"{b!r} is still to confirm" in why(got) and "no decision on the part" in why(got)
    assert f"{d!r}: no expert or counsel has decided it" in why(got)
    got = decide([part(a), part(b, F.DIFFERS, None), part(d)])
    assert got.verdict is UNPROVEN and "Contradiction found, confirm to finalize" in why(got)
    assert f"{b!r}: {MSG} differs from it" in why(got)
    got = decide([part(a), part(b, F.DIFFERS, None, records=()), part(d)])
    assert "nothing it cites differs from it" in why(got)
    got = decide([part(a, F.OPEN, None), part(b, by="rejected"), part(d, F.OPEN, "counsel")])
    assert "(a model's reading, not reviewed)" in why(got)
    assert "(accepted by counsel, not an expert)" in why(got)
    assert f"{b!r}: an expert rejected the finding 'shown'" in why(got)
    assert "earlier version" not in why(got) and "Rule 5: an expert" not in why(got)


# ------------------------------------------------------------ who decides


def test_an_expert_overrules_a_part_and_the_reasons_say_so_and_why():
    a, b, d = WHOLE
    p = part(b, F.OPEN)
    p = with_(p, says(p, A.OVERRULE, finding=F.SHOWN, reason="The thread's title\nis his name."))
    got = decide([part(a), p, part(d)])
    assert got.verdict is SUPPORTED and got.supported_basis is SupportedBasis.CONFIRMED
    assert (
        f"Rule 5: an expert (Dana Reyes) overruled the claim search on {b!r}: it said open, the "
        "expert says shown. The expert's reason: \"The thread's title is his name.\""
    ) in got.reasons
    for finding, verdict in ((F.DIFFERS, CONTRADICTED), (F.OPEN, UNPROVEN)):
        got = decide([part(a), part(b, to=finding), part(d)])
        assert got.verdict is verdict and f"the expert says {finding.value}" in why(got)
    # one part overruled carries no other part
    got = decide([part(a), part(b, F.OPEN, to=F.SHOWN), part(d, F.OPEN)])
    assert got.verdict is UNPROVEN and "the expert says shown" in why(got)


def test_what_a_word_meant_is_refused_by_code_before_anyone_decides_it():
    """What a quoted word meant is a reading: one record alone does not hold it. The checker refuses
    it as "shown" (AnswerCheck._read_into), so the rule keeps no list of such words. An expert may
    overrule."""
    p = Phone()
    m = p.message("03-04 10:00", "is the lamp ready?")
    text = 'In that chat "the lamp" referred to a boat.'
    refused = p.refused(text, answered(text, "shown", (m, "is the lamp ready?")))
    assert "says what a person meant" in refused
    assert alone(text, problems=(refused,)).verdict is UNPROVEN
    assert alone(text, finding=F.OPEN, to=F.SHOWN).verdict is SUPPORTED


def test_counsel_never_overrules_or_rejects():
    p = part(WHOLE[1], F.OPEN, None)
    for action, finding in ((A.OVERRULE, F.SHOWN), (A.OVERRULE, F.DIFFERS), (A.REJECT, None)):
        with pytest.raises(ValidationError, match="counsel only accepts"):
            says(p, action, "counsel", finding)
        # and the rule does not take one that got past the contract
        forged = says(p, who="counsel").model_copy(update={"action": action, "finding": finding})
        q = p.model_copy(update={"decisions": (forged,)})
        got = decide([part(WHOLE[0]), q, part(WHOLE[2])])
        assert got.verdict is UNPROVEN and "Rule 5a" not in why(got)


def test_an_expert_who_overrules_says_what_it_is_and_why():
    p = part(WHOLE[1], F.OPEN, None)
    ok = says(p, A.OVERRULE, finding=F.SHOWN).model_dump()
    for change, match in (
        ({"reason": "  "}, "writes why"),
        ({"finding": None}, "a finding is named"),
        ({"action": A.ACCEPT}, "a finding is named"),
        ({"finding": F.CONFIRM}, "confirmed in its own step"),
        ({"reviewer_kind": "ai", "reviewer": "ai:m"}, "no AI reviewer"),
        ({"reviewer": "Dana Reyes"}, "is named"),
        ({"reviewer": "counsel:Dana Reyes"}, "is named"),
        ({"decided_at_utc": datetime(2026, 1, 1)}, "timezone|UTC|utc"),
    ):
        with pytest.raises(ValidationError, match=match):
            c.PartDecision.model_validate({**ok, **change})


def test_an_experts_decision_stands_over_counsels_in_either_order():
    a, b, d = WHOLE
    p = part(b, by=None)
    counsel, yes, no = says(p, who="counsel"), says(p), says(p, A.REJECT)
    back, lawyers_back = says(p, A.REOPEN), says(p, A.REOPEN, "counsel")
    for decisions, verdict, basis in (
        ((counsel, no), UNPROVEN, None),
        ((no, counsel), UNPROVEN, None),
        ((counsel, yes), SUPPORTED, "confirmed"),
        ((yes, counsel), SUPPORTED, "confirmed"),
        ((yes, lawyers_back), SUPPORTED, "confirmed"),
        ((yes, no), UNPROVEN, None),
        ((no, yes), SUPPORTED, "confirmed"),
        ((yes, back), UNPROVEN, None),
        ((counsel, lawyers_back), UNPROVEN, None),
        ((counsel, yes, back), UNPROVEN, None),  # counsel says it again, if it still holds
        ((no, back, counsel), SUPPORTED, "counsel_reviewed"),
    ):
        got = decide([part(a), with_(p, *decisions), part(d)])
        assert (got.verdict, got.supported_basis) == (verdict, basis), decisions


def test_no_ai_reviewer_decides_a_part():
    p = part(WHOLE[1], by=None)
    forged = says(p).model_copy(update={"reviewer_kind": c.ReviewerKind.AI})
    got = decide([part(WHOLE[0]), p.model_copy(update={"decisions": (forged,)}), part(WHOLE[2])])
    assert got.verdict is UNPROVEN


# ------------------------------------------------------------ whose account, which zone


@pytest.mark.parametrize("to", [None, F.SHOWN, F.DIFFERS])
def test_no_decision_on_a_part_confirms_whose_an_account_is(to):
    a, b, d = WHOLE
    first, last = part(a), part(d)
    got = decide([first, part(b, F.CONFIRM, to=to), last])
    assert got.verdict is UNPROVEN and "still to confirm" in why(got)
    if to is not F.DIFFERS:
        assert decide([first, part(b, F.CONFIRM, to=to, held="link:1"), last]).verdict is SUPPORTED
        got = decide([first, part(b, to=to, untied_people=("PETROV",)), last])
        assert got.verdict is UNPROVEN and "names PETROV, whom no expert has tied" in why(got)


@pytest.mark.parametrize(
    "text",
    [
        "The number belongs to PETROV.",
        "PETROV controlled the page.",
        "The account used by PETROV sent it.",
    ],
)
@pytest.mark.parametrize("to", [None, F.SHOWN])
def test_a_part_that_says_whose_an_account_is_is_never_shown(text, to):
    got = alone(text, to=to)
    assert got.verdict is UNPROVEN and "No decision on a part confirms that" in why(got)


@pytest.mark.parametrize("finding", [F.SHOWN, F.DIFFERS])
@pytest.mark.parametrize("to", [None, "same"])
@pytest.mark.parametrize("when", ["At 9:04 p.m.", "On March 12, 2026,"])
def test_a_time_or_a_day_waits_for_the_phones_zone(when, finding, to):
    """zones_unknown (core/audit/part_zones.py): nobody states the zone, or only the file does and
    no examiner has said that the phone kept it."""
    text = f"{when} PETROV wrote to ORLOV."
    words = (when, "PETROV wrote to ORLOV.")
    for zones, want in ((("dev:item1",), UNPROVEN), ((), None)):
        first = part(words[0], finding, text=text, to=finding if to else None, zones_unknown=zones)
        got = decide([first, part(words[1], text=text)], cl=claim(text))
        if want is UNPROVEN:
            assert got.verdict is UNPROVEN and "the time zone of dev:item1 is not settled" in why(
                got
            )
        else:
            assert got.verdict is (SUPPORTED if finding is F.SHOWN else CONTRADICTED)


@pytest.mark.parametrize("name", ["PETROV", "CW-1"])
@pytest.mark.parametrize("n", range(3))
def test_a_name_nobody_tied_to_the_record_holds_a_difference_in_any_part(name, n):
    """ "CW-1 called PETROV on March 12", and the call is of March 13: is it CW-1's call at all?"""
    waits = [{}, {}, {}]
    waits[n] = {"untied_people": (name,)}
    for finding in (F.SHOWN, F.OPEN, F.DIFFERS):
        parts = [part(WHOLE[0], finding, **waits[0]), part(WHOLE[1], F.DIFFERS, **waits[1]),
                 part(WHOLE[2], **waits[2])]  # fmt: skip
        got = decide(parts)
        assert got.verdict is UNPROVEN and f"names {name}, whom no expert" in why(got)


# ------------------------------------------------------------ the answer as a whole


def test_the_parts_hold_every_word_once():
    a, b, d = WHOLE
    assert decide(shown()).verdict is SUPPORTED
    assert decide(shown((d, a, b))).verdict is SUPPORTED  # in any order
    for words in (
        (a, b),
        (a, b, d, d),
        (a, b, "Signal."),
        (a, "PETROV", b, d),
        (a, b, "n Signal."),
        (a, b, "on Telegram."),
    ):
        got = decide(shown(words))
        assert got.verdict is UNPROVEN, words
        assert "every word of the claim once" in why(got)
    # nor can an expert overrule words that no part holds
    assert decide([part(w, to=F.SHOWN) for w in (a, b)]).verdict is UNPROVEN


@pytest.mark.parametrize(
    ("text", "words"),
    [
        ("PETROV sent many a day", ("PETROV sent", "man", "y a day")),  # inside a longer word
        ("PETROV wrote 👍 to ORLOV", ("PETROV wrote", "to ORLOV")),  # an emoji is a word
        ("PETROV paid $5 to ORLOV", ("PETROV paid", "5 to ORLOV")),
        ("PETROV called & texted", ("PETROV called", "texted")),
    ],
)
def test_a_word_left_out_in_disguise(text, words):
    assert decide(shown(words, text), cl=claim(text)).verdict is UNPROVEN


@pytest.mark.parametrize("n", range(3))
@pytest.mark.parametrize("finding", [F.SHOWN, F.DIFFERS])
def test_an_answer_that_fails_one_check_is_no_answer(n, finding):
    parts = [part(WHOLE[0], finding), part(WHOLE[1]), part(WHOLE[2])]
    parts[n] = parts[n].model_copy(update={"problems": ("a search now finds 4, not 3",)})
    d = decide(parts)
    assert d.verdict is UNPROVEN and "does not count" in why(d)
    assert "a search now finds 4, not 3" in why(d)


def test_parts_of_another_claim_are_left_out():
    d = decide([part(w, claim_id="C2") for w in WHOLE])
    assert d.verdict is UNPROVEN and "ignored 3 parts" in why(d)
    assert decide([*shown(), part("x", claim_id="C2")]).verdict is SUPPORTED


@pytest.mark.parametrize("finding", [F.SHOWN, F.DIFFERS])
@pytest.mark.parametrize("asked", [False, True])
def test_a_not_cut_off_from_what_it_denies_shows_nothing(finding, asked):
    """Each part looks true: a call log shows the call, and a search for something else found
    nothing. An expert's yes to the question about the records does not join the two."""
    text = "PETROV did not call ORLOV."
    parts = [
        part("PETROV", text=text),
        part("did not", text=text, records=(), searches=(found(),)),
        part("call ORLOV.", finding, text=text),
    ]
    got = decide(parts, cl=claim(text), same_event=[linked(parts)] if asked else [])
    assert got.verdict is UNPROVEN
    said = "a search that found nothing" if finding is F.SHOWN else "stands in another part"
    assert said in why(got)


# ------------------------------------------------------------ a stale accept


def test_a_changed_part_cannot_keep_its_id():
    """Whatever the reviewer saw that changes gives another id."""
    s = found(MSG, OTHER, text="two")
    old = part("On March 12,", searches=(s,))
    changed = [
        part("On March 12", searches=(s,)),
        part("On March 12,", F.DIFFERS, searches=(s,)),
        part("On March 12,", searches=(s,), text=TEXT + "!"),
        part("On March 12,", searches=(s,), claim_id="C2"),
        part("On March 12,", searches=(s,), records=(rec(OTHER),)),
        part("On March 12,", searches=(s,), records=(rec(content="imported again"),)),
        part("On March 12,", searches=(s,), records=(rec(), rec(OTHER))),
        part("On March 12,"),
        # the same number, other records; and the same records, one now a possible repeat
        part("On March 12,", searches=(found(MSG, "msg:item1:Chats!8", text="two"),)),
        part("On March 12,", searches=(found(MSG, OTHER, text="three"),)),
        part("On March 12,", searches=(found(MSG, OTHER, least=1, text="two"),)),
    ]
    assert len({old.id, *(p.id for p in changed)}) == len(changed) + 1
    for p in changed:
        with pytest.raises(ValidationError, match="hash of what the reviewer decided on"):
            c.ClaimPart.model_validate({**p.model_dump(), "id": old.id})


@pytest.mark.parametrize("finding", [F.SHOWN, F.DIFFERS])
@pytest.mark.parametrize("overruled", [False, True])
def test_a_decision_on_an_earlier_version_of_a_part_counts_for_nothing(finding, overruled):
    a, b, d = WHOLE
    old = part(b, finding, records=(rec(content="before the file was imported again"),))
    now = part(b, finding, None)
    did = says(old, A.OVERRULE, finding=finding, part_id=old.id) if overruled else says(old)
    got = decide([part(a), with_(now, did), part(d)])
    assert got.verdict is UNPROVEN and "an earlier version of this part" in why(got)
    # decided again, it counts, and the old decision is not held against it
    got = decide([part(a), with_(now, did, says(now)), part(d)])
    assert got.verdict is (SUPPORTED if finding is F.SHOWN else CONTRADICTED)


def test_an_edited_claim_voids_the_answer():
    for finding, to in itertools.product((F.SHOWN, F.DIFFERS), (None, F.SHOWN, F.DIFFERS)):
        d = decide([part(WHOLE[0], finding, to=to), *shown(WHOLE[1:])], cl=claim(TEXT + " "))
        assert d.verdict is UNPROVEN and "text changed" in why(d)


def test_what_code_works_out_again_is_not_in_the_id():
    """A link confirmed after the accept keeps the decision."""
    a, b = part("x", F.CONFIRM, None), part("x", F.CONFIRM, held="link:1", problems=("p",))
    assert a.id == b.id
    with pytest.raises(ValidationError, match="confirm is set"):
        c.ClaimPart.model_validate({**a.model_dump(), "confirm": None})


# ------------------------------------------------------------ 5a: is it the claim's own record?


def test_a_difference_waits_when_the_record_may_not_be_the_claims():
    a, b, d = WHOLE
    differs = part(d, F.DIFFERS)
    for doubt, said in (
        (part(b, by="rejected"), "an expert rejected a part"),
        (part(b, to=F.OPEN), "or found it open"),
        (part(b, F.CONFIRM), "still to confirm"),
        (part(b, F.CONFIRM, None), "still to confirm"),
        (part(b, by="rejected", records=(), searches=(found(MSG),)), "an expert rejected a part"),
    ):
        got = decide([part(a), doubt, differs])
        assert got.verdict is UNPROVEN and said in why(got)
    assert decide([part(a), part(b, F.CONFIRM, held="link:1"), differs]).verdict is CONTRADICTED
    # a doubt about another record takes nothing away
    for other in (part(b, by="rejected", records=(rec(OTHER),)), part(b, F.OPEN, None)):
        assert decide([part(a), other, differs]).verdict is CONTRADICTED


def test_a_difference_needs_an_observed_record():
    a, b, d = WHOLE
    for kw in ({"records": ()}, {"records": (rec(tier=T.INFERRED),)}):
        for searches, to in itertools.product(((), (found(MSG),)), (None, F.DIFFERS)):
            got = decide([part(a), part(b), part(d, F.DIFFERS, searches=searches, to=to, **kw)])
            assert got.verdict is UNPROVEN and "no observed record" in why(got)


def test_a_difference_on_a_record_no_other_part_rests_on():
    """The Signal message of March 12 is there; a WhatsApp message of March 9 says nothing of it."""
    a, b, d = WHOLE
    got = decide([part(a), part(b), part(d, F.DIFFERS, records=(rec(OTHER),))])
    assert got.verdict is UNPROVEN and "shown by other records" in why(got)
    both = part(d, F.DIFFERS, records=(rec(OTHER), rec()))
    assert decide([part(a), part(b), both]).verdict is CONTRADICTED
    told = part(d, F.DIFFERS, records=(rec(OTHER),), to=F.DIFFERS)
    assert decide([part(a), part(b), told]).verdict is CONTRADICTED
    # one record breaks an "only", wherever it stands
    text = "On March 12, PETROV wrote only on Signal."
    got = decide(
        [part("On March 12, PETROV", text=text),
         part("wrote only on Signal.", F.DIFFERS, text=text, records=(rec(OTHER),))],
        cl=claim(text),
    )  # fmt: skip
    assert got.verdict is CONTRADICTED


def test_a_detail_that_differs_does_not_contradict_a_claim_of_nothing():
    """The call of March 9 does not contradict "PETROV did not call ORLOV on March 12"."""
    text = "PETROV did not call ORLOV on March 12."
    words = ("PETROV did not call ORLOV", "on March 12.")
    empty = found(before="2026-03-12", after="2026-03-12")
    first = part(words[0], text=text, records=(), searches=(empty,))
    for to in (None, F.DIFFERS):
        got = decide([first, part(words[1], F.DIFFERS, text=text, to=to)], cl=claim(text))
        assert got.verdict is UNPROVEN and "'not' or 'no'" in why(got)
    # the record of the call itself does
    got = decide([part(words[0], F.DIFFERS, text=text), part(words[1], text=text)], cl=claim(text))
    assert got.verdict is CONTRADICTED
    # a "not" the claim quotes is the message's word, not the claim's
    text = 'PETROV wrote "not today" on March 12.'
    words = ('PETROV wrote "not today"', "on March 12.")
    got = decide([part(words[0], text=text), part(words[1], F.DIFFERS, text=text)], cl=claim(text))
    assert got.verdict is CONTRADICTED


# ------------------------------------------------------------ 5b: shown part by part is not shown


def test_parts_that_rest_on_unlinked_records_do_not_add_up():
    a, b, d = WHOLE
    far = part(d, records=(rec(OTHER),))
    got = decide([part(a), part(b), far])
    assert got.verdict is UNPROVEN and "that nothing links" in why(got)
    # a part that cites both links nothing: no one record stands under the date and the app
    both = part(b, records=(rec(), rec(OTHER)))
    assert decide([part(a), both, far]).verdict is UNPROVEN
    assert decide([part(a, records=both.records), both, far]).verdict is SUPPORTED
    # the same record twice in a part links nothing
    assert decide([part(a), part(b, records=(rec(), rec())), far]).verdict is UNPROVEN
    # a wide search that returned both links nothing
    wide = part(b, records=(), searches=(found(MSG, OTHER, "msg:item1:Chats!91"),))
    assert decide([part(a), wide, far]).verdict is UNPROVEN
    assert decide([part(a), wide, part(d)]).verdict is SUPPORTED
    # nor does one beside the record that a part cites, unless the part counts what it returned
    cites = part(b, records=(rec(),), searches=(found(MSG, OTHER),))
    assert decide([part(a, records=(rec(OTHER),)), cites, far]).verdict is UNPROVEN
    missed = part(b, records=(), searches=(found(OTHER),))
    assert decide([part(a), missed, part(d)]).verdict is UNPROVEN
    # an expert who says so
    assert decide([part(a), part(b), part(d, records=(rec(OTHER),), to=F.SHOWN)]).verdict is (
        SUPPORTED
    )


def test_a_count_rests_on_every_record_its_search_returned():
    text = "PETROV and ORLOV sent two messages, one of them on Signal."
    words = ("PETROV and ORLOV sent two messages,", "one of them on Signal.")
    for ids, want in (((MSG, OTHER), SUPPORTED), ((MSG, "msg:item1:Chats!8"), UNPROVEN)):
        parts = [
            part(words[0], text=text, searches=(found(*ids),)),
            part(words[1], text=text, records=(rec(OTHER),)),
        ]
        assert decide(parts, cl=claim(text)).verdict is want


def test_parts_on_searches_alone_rest_on_the_same_one():
    text, kind = "The phone holds no call to ORLOV on March 12.", ClaimType.ABSENCE
    words = ("The phone holds no call to ORLOV", "on March 12.")
    day, other = found(on="2026-03-12"), found(on="2026-03-13")
    cl = claim(text, kind)
    assert decide(shown(words, text, records=(), searches=(day,)), cl=cl).verdict is SUPPORTED
    parts = [
        part(words[0], text=text, records=(), searches=(other,)),
        part(words[1], text=text, records=(), searches=(day,)),
    ]
    assert decide(parts, cl=cl).verdict is UNPROVEN


def test_words_before_the_claim_itself_may_be_a_part():
    """ "Investigators noted that" shows nothing by itself; every other part must be shown too."""
    text = "Investigators noted that PETROV wrote to ORLOV."
    words = ("Investigators noted that", "PETROV wrote to ORLOV.")
    assert decide(shown(words, text), cl=claim(text)).verdict is SUPPORTED
    parts = [part(words[0], text=text), part(words[1], F.OPEN, text=text)]
    assert decide(parts, cl=claim(text)).verdict is UNPROVEN


@pytest.mark.parametrize(
    ("text", "good"),
    [
        ("PETROV never wrote to ORLOV.", found()),
        ("PETROV didn’t write to ORLOV.", found()),
        ("The phone holds no message from ORLOV.", found()),
        ("PETROV wrote to ORLOV first.", found(MSG)),
        ("PETROV sent ORLOV three messages.", found(MSG, n=3)),
        ("PETROV sent ORLOV 12 short text messages.", found(MSG, n=12)),
        ("PETROV sent ORLOV at least 3 messages.", found(MSG, n=9)),
        ("Item 1 recorded 13 Signal messages.", found(MSG, n=13)),
        ("PETROV sent ORLOV four messages.", found(MSG, n=8, least=4)),  # repeats counted once
    ],
)
def test_how_many_none_or_only_rests_on_a_search_that_gives_it(text, good):
    assert alone(text, searches=(good,)).verdict is SUPPORTED
    assert alone(text).verdict is UNPROVEN
    bad = good.model_copy(update={"can_carry": False})
    assert alone(text, searches=(bad,)).verdict is UNPROVEN
    if good.found != 1:  # a number, or a "none", that the search does not give
        for wrong in (found(MSG, n=2), found(MSG)):
            assert alone(text, searches=(wrong,)).verdict is UNPROVEN, wrong


@pytest.mark.parametrize(
    "text",
    [
        "PETROV refused to write to ORLOV.",
        "PETROV denied that he wrote to ORLOV.",
        "PETROV failed to write to ORLOV.",
        "PETROV avoided ORLOV.",
        "PETROV told ORLOV that the bill was unpaid.",
        "PETROV turned the offer down.",
        "PETROV wrote ORLOV that he had yet to come.",
    ],
)
def test_other_words_that_deny_rest_on_an_experts_own_word(text):
    assert alone(text).verdict is UNPROVEN
    assert "denies something" in why(alone(text))
    for search in (found(MSG), found()):
        assert alone(text, searches=(search,)).verdict is UNPROVEN


@pytest.mark.parametrize(
    "text",
    [
        "PETROV alone wrote to ORLOV.",
        "The phone holds a single message to ORLOV.",
        "ORLOV was the sole person PETROV wrote to.",
        "PETROV wrote ORLOV that he was by himself.",
    ],
)
def test_other_words_for_only_rest_on_an_experts_own_word(text):
    assert alone(text).verdict is UNPROVEN
    assert alone(text, searches=(found(MSG),)).verdict is UNPROVEN


def test_the_final_message_is_a_last_one():
    text = "PETROV's final message to ORLOV was sent."
    assert alone(text).verdict is UNPROVEN
    assert alone(text, searches=(found(MSG),)).verdict is SUPPORTED


def test_an_unlocked_door_denies_nothing():
    assert alone("PETROV wrote ORLOV about the unlocked van.").verdict is SUPPORTED


def test_a_number_that_is_part_of_a_name_is_no_count():
    assert alone("Item 1 placed a call to ORLOV.").verdict is SUPPORTED


@pytest.mark.parametrize("kind", [ClaimType.COUNT, ClaimType.ABSENCE])
def test_a_count_or_absence_claim_needs_a_search(kind):
    got = decide(shown(), cl=claim(kind=kind))
    assert got.verdict is UNPROVEN and "needs a search" in why(got)
    assert decide(shown(searches=(found(MSG),)), cl=claim(kind=kind)).verdict is SUPPORTED
    # an expert's word on another part of it is not that search
    parts = [part(WHOLE[0], to=F.SHOWN), *shown(WHOLE[1:])]
    assert decide(parts, cl=claim(kind=kind)).verdict is UNPROVEN


def test_a_quoted_word_is_the_records_not_the_claims():
    text = 'PETROV wrote "it never belongs to you, only three calls".'
    assert alone(text).verdict is SUPPORTED


@pytest.mark.parametrize(
    "kw",
    [
        {"records": ()},
        {"records": (rec(tier=T.INFERRED),)},
        {"records": (), "searches": (found(carry=False),)},
    ],
)
def test_each_part_rests_on_something_the_files_can_carry(kw):
    a, b, d = WHOLE
    got = decide([part(a), part(b, **kw), part(d)])
    assert got.verdict is UNPROVEN and "rests on no observed record" in why(got)


def test_the_checker_reads_quotes_as_the_rule_does():
    """The checker's own lists of numbers and counted things may be longer than the rule's: it only
    refuses. What both read as a quote is one pattern."""
    assert rules._QUOTED == claim_answer._QUOTED


@pytest.mark.parametrize(
    ("words", "finding", "on", "refused"),
    [
        ("QUILL spoke to NOOR.", "shown", "call", True),
        ("They talked for a minute.", "shown", "call", True),
        ("They talked about a car.", "shown", "message", False),
        ("QUILL called NOOR.", "shown", "call", False),
        ("QUILL agreed.", "shown", "message", True),
        ("QUILL agreed.", "open", "message", False),
        ("The account used by ADEYEMI", "shown", "message", True),
        ("The account used by ADEYEMI", "open", "message", False),
    ],
)
def test_what_the_checker_leaves_to_an_expert(words, finding, on, refused):
    p = Phone()
    call = p.call("03-04 10:00", 60)
    message = p.message("03-04 11:00", "the car is here", out=True)
    cited = call if on == "call" else (message, "the car is here")
    assert bool(p.refused(words, answered(words, finding, cited))) == refused


# ------------------------------------------------------------ rules 2d and 3g decide a number


THREE = "Item 1 holds exactly 2 messages."


def counted(reviews, outcome=O.INCONCLUSIVE, op="eq", n=2, agent=False, each_way=False):
    """What decide() needs for a claim of n messages whose check counted one record per review."""
    a = _count(op, n, each_way)
    items = [ev(i, a, status=s) for i, s in enumerate(reviews)]
    ids = tuple(e.record_id for e in items)
    k = chk(a, outcome, "count").model_copy(update={"record_ids": ids})
    return ids, {
        "assumptions": [a],
        "evidence": items,
        "checks": [k],
        "expert_dismissed": frozenset(e.id for e in items if e.status is S.DISMISSED),
        "counted": {k.id: {i: rules.Counted(None, i) for i in ids}},
        "agent_proposed": frozenset({a.id} if agent else ()),
    }


def number(reviews, finding, by="expert", to=None, text=THREE, more=(), **kw):
    ids, given = counted(reviews, **kw)
    p = part(
        text, finding, by, to=to, text=text,
        records=[rec(i) for i in ids[:5]], searches=(found(*ids, *more),),
    )  # fmt: skip
    return decide([p], cl=claim(text, ClaimType.COUNT), **given)


@pytest.mark.parametrize("to", [None, F.SHOWN])
def test_an_accept_does_not_make_a_number_the_accepted_records_do_not(to):
    """The whole space is in combos_parts.py; these are its landmarks."""
    yes, no, still = S.ACCEPTED, S.DISMISSED, S.OPEN
    assert number([yes, yes], F.SHOWN, to=to).verdict is SUPPORTED
    for reviews in ([yes, still], [still, still], [yes, no], [no, no]):
        got = number(reviews, F.SHOWN, to=to)
        assert got.verdict is UNPROVEN and "rules 2d and 3g" in why(got), reviews
    # a count that passed, and an expert dismissed one of its records (rule 3g)
    got = number([yes, no], F.SHOWN, to=to, outcome=O.PASS)
    assert got.verdict is UNPROVEN and "Rule 3g" in why(got)


@pytest.mark.parametrize("to", [None, F.DIFFERS])
def test_an_accept_does_not_contradict_a_number_the_records_left_do_not(to):
    yes, no, still = S.ACCEPTED, S.DISMISSED, S.OPEN
    assert number([still] * 3, F.DIFFERS, to=to).verdict is CONTRADICTED
    for reviews, kw in (
        ([yes, yes, no], {}),  # two are left
        ([yes, yes, no], {"outcome": O.FAIL}),  # so the failed count no longer contradicts
        ([yes, yes], {"outcome": O.PASS}),
        ([still], {}),  # fewer than the claim says
        ([still] * 3, {"op": "ge"}),
        ([still] * 3, {"outcome": O.FAIL, "agent": True}),  # an expert confirms that in its place
    ):
        got = number(reviews, F.DIFFERS, to=to, **kw)
        assert got.verdict is UNPROVEN, (reviews, kw, got.reasons)
    # records the check did not count make no number
    assert number([yes, yes], F.DIFFERS, to=to, more=("m:8", "m:9")).verdict is UNPROVEN
    # nor does a claim that never says its number in words code can read
    text = "Item 1 holds as many of those."
    assert number([yes, still, no], F.DIFFERS, to=to, text=text).verdict is UNPROVEN


def test_a_wrong_app_contradicts_a_count_claim_but_not_on_records_dismissed_from_it():
    text = "Item 1 holds exactly 2 messages on Signal."
    words = ("Item 1 holds exactly 2 messages", "on Signal.")
    for reviews, want in (([S.OPEN] * 2, CONTRADICTED), ([S.DISMISSED] * 2, UNPROVEN)):
        ids, given = counted(reviews)
        on = {"records": [rec(i) for i in ids], "searches": (found(*ids),), "text": text}
        parts = [part(words[0], **on), part(words[1], F.DIFFERS, **on)]
        assert decide(parts, cl=claim(text, ClaimType.COUNT), **given).verdict is want


def test_fewer_records_than_a_claim_states_contradict_nothing():
    text = "The log shows 25 calls."
    got = alone(text, finding=F.DIFFERS, searches=(found(MSG, n=10),))
    assert got.verdict is UNPROVEN and "fewer contradict nothing" in why(got)
    assert alone(text, finding=F.DIFFERS, searches=(found(MSG, n=30),)).verdict is CONTRADICTED
    assert alone(text, finding=F.DIFFERS, searches=(found(MSG, n=25),)).verdict is UNPROVEN
    assert alone(text, finding=F.DIFFERS).verdict is UNPROVEN  # no search
    # an expert who knows that the log is whole says so, and why
    assert alone(text, finding=F.DIFFERS, searches=(found(MSG, n=10),), to=F.DIFFERS).verdict is (
        CONTRADICTED
    )


def test_messages_were_exchanged_rests_on_one_message_no_expert_dismissed():
    text = "PETROV and ORLOV exchanged messages."
    for reviews, want in (([S.OPEN], SUPPORTED), ([S.DISMISSED], UNPROVEN)):
        for to in (None, F.SHOWN):
            ids, given = counted(reviews, op="ge", each_way=True)
            p = part(text, text=text, records=[rec(i) for i in ids], to=to)
            assert decide([p], cl=claim(text), **given).verdict is want


# ------------------------------------------------------------ dismissed and disagreeing items


TIME, WHO = asm(2, K.TIME), asm(3, K.IDENTITY, people=("person:petrov",))


def test_a_record_an_expert_dismissed_as_support_does_not_carry_a_part():
    a = asm(1)
    for status, want in ((S.DISMISSED, UNPROVEN), (S.OPEN, SUPPORTED)):
        item = ev(1, a, status=status)
        gone = frozenset({item.id} if status is S.DISMISSED else ())
        parts = shown(records=(rec(item.record_id),))
        got = decide(parts, [a], [item], expert_dismissed=gone)
        assert got.verdict is want, why(got)
    # an expert who then says of each part that it is shown has decided again
    parts = shown(records=(rec(item.record_id),), to=F.SHOWN)
    item = ev(1, a, status=S.DISMISSED)
    assert decide(parts, [a], [item], expert_dismissed=frozenset({item.id})).verdict is SUPPORTED


def test_a_record_an_expert_said_does_not_contradict_the_claim():
    a = asm(1)
    item = ev(1, a, Stance.CONTRADICTS, S.DISMISSED)
    parts = [*shown(WHOLE[:2], records=(rec(item.record_id),)),
             part(WHOLE[2], F.DIFFERS, records=(rec(item.record_id),))]  # fmt: skip
    got = decide(parts, [a], [item], expert_dismissed=frozenset({item.id}))
    assert got.verdict is UNPROVEN and "dismissed what said" in why(got)
    assert decide(parts, [a]).verdict is CONTRADICTED


def test_counsels_difference_does_not_beat_an_experts_support():
    a = asm(1, K.IDENTITY)
    item = ev(1, a, status=S.ACCEPTED)
    for by, want in (("counsel", UNPROVEN), ("expert", CONTRADICTED)):
        parts = [part(w, by=None, records=(rec(item.record_id),)) for w in WHOLE[:2]]
        parts.append(part(WHOLE[2], F.DIFFERS, by, records=(rec(item.record_id),)))
        got = decide(parts, [a, TIME], [item], [chk(TIME, O.INCONCLUSIVE)])
        assert got.verdict is want, why(got)


def test_a_difference_code_named_stands_against_a_shown_part():
    row = chk(TIME, O.INCONCLUSIVE, "nearest_record").model_copy(update={"record_ids": (MSG,)})
    got = decide(shown(), [TIME], checks=[row])
    assert got.verdict is UNPROVEN and "code's own check names how" in why(got)
    assert decide([part(w, to=F.SHOWN) for w in WHOLE], [TIME], checks=[row]).verdict is SUPPORTED


@pytest.mark.parametrize("core", [True, False])
@pytest.mark.parametrize("stance", [Stance.CONTRADICTS, Stance.COMPLICATES])
@pytest.mark.parametrize("status", [S.OPEN, S.AI_ACCEPTED, S.DISMISSED])
def test_an_item_that_is_not_dismissed_stands_against_the_parts(status, stance, core):
    a = asm(1, core=core)
    for to in (None, F.SHOWN):
        got = decide(shown(to=to), [a], [ev(1, a, stance, status)])
        assert got.verdict is (SUPPORTED if status is S.DISMISSED else UNPROVEN)
        if status is not S.DISMISSED:
            assert "stands against it" in why(got)


def test_a_failed_check_stands_against_the_parts():
    side = asm(1, core=False)
    assert decide(shown(), [side], checks=[chk(side, O.FAIL)]).verdict is UNPROVEN
    got = decide(shown(), [TIME], checks=[chk(TIME, O.FAIL)], agent_proposed=frozenset({TIME.id}))
    assert got.verdict is UNPROVEN and "stands against it" in why(got)


def test_an_unconfirmed_owner_stands_against_the_parts():
    for status in c.StipulationStatus:
        got = decide(shown(), [WHO], stipulations=[stip(status=status)])
        owned = status is not c.StipulationStatus.PROPOSED
        assert got.verdict is (SUPPORTED if owned else UNPROVEN), status


def test_an_assumption_nothing_tested_does_not_stand_against_the_parts():
    got = decide(shown(), [TIME, WHO], checks=[chk(TIME, O.INCONCLUSIVE)])
    assert got.verdict is SUPPORTED
    assert [cov.covered for cov in got.coverage] == [False, False]
    assert got.cited_evidence_ids == () and got.cited_check_ids == ()


def test_a_dismissed_contradiction_leaves_its_record_as_support():
    a = asm(1)
    item = ev(1, a, Stance.CONTRADICTS, S.DISMISSED)
    parts = shown(records=(rec(item.record_id),))
    assert decide(parts, [a], [item], expert_dismissed=frozenset({item.id})).verdict is SUPPORTED


# ------------------------------------------------------------ found by breaking the rule's lines


def test_a_part_cut_out_of_a_longer_word_is_not_the_claims_words():
    for words in (("PETROV call", "ed ORLOV."), ("PETRO", "V called ORLOV.")):
        text = "PETROV called ORLOV."
        got = decide(shown(words, text), cl=claim(text))
        assert got.verdict is UNPROVEN and "every word of the claim" in why(got), words
    # "or" stands inside "ORLOV" and "for" too: only the word itself is that part
    text = "PETROV waited for ORLOV or left."
    words = ("PETROV waited for ORLOV", "or left.")
    assert decide(shown(words, text), cl=claim(text)).verdict is SUPPORTED


def test_a_quoted_no_denies_nothing_and_a_contraction_does():
    text = 'PETROV wrote "no" to ORLOV.'
    words = ("PETROV wrote", '"no"', "to ORLOV.")
    assert decide(shown(words, text), cl=claim(text)).verdict is SUPPORTED
    text = "They weren't sent by PETROV."
    words = ("They weren't", "sent by PETROV.")
    got = decide(shown(words, text), cl=claim(text))
    assert got.verdict is UNPROVEN and "says how many, none" in why(got)


def test_a_number_before_the_thing_it_does_not_count():
    # "1" is the phone's name, "2 the" counts nothing: neither asks for a search
    for text in ("Item 1 recorded messages to ORLOV.", "On March 2 the messages went to ORLOV."):
        assert alone(text).verdict is SUPPORTED, text
    # and 13 is the number here, not 1
    text = "Item 1 recorded 13 messages."
    assert alone(text, searches=(found(MSG, n=13),)).verdict is SUPPORTED
    assert alone(text, searches=(found(MSG, n=1),)).verdict is UNPROVEN


def test_a_number_is_what_a_search_gives_never_how_many_records_a_part_cites():
    text = "PETROV sent ORLOV two messages."
    both = (rec(), rec(OTHER))
    more = found(MSG, OTHER, "m:3", n=3)
    assert alone(text, records=both, searches=(more,)).verdict is UNPROVEN
    assert alone(text, records=both, searches=(found(MSG, OTHER),)).verdict is SUPPORTED
    assert alone(text, finding=F.DIFFERS, records=both, searches=(more,)).verdict is UNPROVEN


def test_a_number_differs_only_by_a_search_the_files_can_carry():
    text = "PETROV sent ORLOV two messages."
    for carry, want in ((True, CONTRADICTED), (False, UNPROVEN)):
        search = found(MSG, OTHER, "m:3", carry=carry)
        assert alone(text, finding=F.DIFFERS, searches=(search,)).verdict is want


@pytest.mark.parametrize(
    ("words", "shown_by", "broken_by"),
    [
        ("three", {3}, {4, 9}),
        ("exactly three", {3}, {4, 9}),
        ("at least 3", {3, 4, 9}, set()),
        ("no fewer than 3", set(), set()),  # "no" waits for an empty search
        ("more than 3", {4, 9}, set()),
        ("over 3", {4, 9}, set()),
        ("no more than 3", set(), {4, 9}),  # more than 3 break it
        ("not over 3", set(), {4, 9}),
        ("over WhatsApp 3", {3}, {4, 9}),  # "over" stands before no number here
    ],
)
def test_what_a_number_says(words, shown_by, broken_by):
    text = f"PETROV sent {words} messages."
    for n in (1, 2, 3, 4, 9):
        on = {"searches": (found(MSG, n=n),)}
        assert (alone(text, **on).verdict is SUPPORTED) == (n in shown_by), n
        got = alone(text, finding=F.DIFFERS, **on).verdict
        assert (got is CONTRADICTED) == (n in broken_by), n


def test_an_empty_search_on_files_that_would_not_hold_it_shows_nothing_is_there():
    text = "PETROV sent ORLOV no picture."
    hit, empty = found(MSG), found(chat="c")
    gone = found(carry=False, chat="c")
    assert alone(text, records=(), searches=(empty,)).verdict is SUPPORTED
    assert alone(text, records=(), searches=(gone,)).verdict is UNPROVEN
    assert alone(text, searches=(hit, gone)).verdict is UNPROVEN


def test_a_model_that_cannot_tell_of_one_part_does_not_undo_a_difference_in_another():
    """Undecided or accepted "open" is no expert's word that the record is another one."""
    for by in (None, *YES):
        parts = [part(WHOLE[0], F.OPEN, by), part(WHOLE[1], F.DIFFERS), part(WHOLE[2])]
        assert decide(parts).verdict is CONTRADICTED


def test_an_open_part_on_other_records_does_not_undo_a_difference():
    parts = [part(WHOLE[0], F.OPEN, records=(rec(OTHER),)), part(WHOLE[1], F.DIFFERS),
             part(WHOLE[2])]  # fmt: skip
    assert decide(parts).verdict is CONTRADICTED
    parts = [part(WHOLE[0], records=(), searches=()), part(WHOLE[1], F.DIFFERS),
             part(WHOLE[2], F.DIFFERS)]  # fmt: skip
    assert decide(parts).verdict is CONTRADICTED


def test_what_does_not_undo_an_accepted_difference():
    text = "PETROV wrote to ORLOV on Signal."
    words = ("PETROV wrote to ORLOV", "on Signal.")
    differs = {"text": text, "finding": F.DIFFERS}
    # an open part on another record; a part an expert says is shown, on the same record
    for other in ({"finding": F.OPEN, "records": (rec(OTHER),)}, {"to": F.SHOWN}):
        parts = [part(words[0], text=text, **other), part(words[1], **differs)]
        assert decide(parts, cl=claim(text)).verdict is CONTRADICTED
    # counsel's yes to it, beside a model's label of support that nobody accepted
    a = asm(1)
    item = ev(1, a, status=S.OPEN)
    parts = [part(w, F.DIFFERS, "counsel", records=(rec(item.record_id),)) for w in WHOLE]
    assert decide(parts, [a], [item]).verdict is CONTRADICTED


def test_a_denial_that_differs_contradicts_a_claim_with_another_denial():
    text = "PETROV sent ORLOV no picture and no video."
    words = ("PETROV sent ORLOV no picture", "and no video.")
    parts = [part(words[0], F.DIFFERS, text=text), part(words[1], text=text)]
    assert decide(parts, cl=claim(text)).verdict is CONTRADICTED


def test_a_dismissed_record_among_those_a_count_part_searched():
    a = asm(1)
    text = "PETROV sent ORLOV two messages."
    item = ev(1, a, status=S.DISMISSED)
    search = found(MSG, item.record_id)
    given = {"expert_dismissed": frozenset({item.id})}
    p = part(text, text=text, searches=(search,))
    got = decide([p], [a], [item], cl=claim(text), **given)
    assert got.verdict is UNPROVEN and "dismissed as support" in why(got)
    # a part that states no number rests on what it cites, not on all its search returned
    parts = shown(searches=(search,))
    assert decide(parts, [a], [item], **given).verdict is SUPPORTED


def test_a_count_with_no_search_whose_number_is_the_experts_own():
    """An expert's word on the number answers for the search; on another part it does not."""
    text = "PETROV sent ORLOV two messages on Signal."
    words = ("PETROV sent ORLOV two messages", "on Signal.")
    for n, want in ((0, SUPPORTED), (1, UNPROVEN)):
        parts = [part(w, F.OPEN if i == n else F.SHOWN, text=text,
                      to=F.SHOWN if i == n else None) for i, w in enumerate(words)]  # fmt: skip
        assert decide(parts, cl=claim(text, ClaimType.COUNT)).verdict is want
    parts = shown(words, text, to=F.SHOWN)
    assert decide(parts, cl=claim(text, ClaimType.COUNT)).verdict is SUPPORTED


def test_parts_that_only_search_are_linked_to_every_other():
    text = "PETROV sent ORLOV two messages on Signal."
    words = ("PETROV sent ORLOV two messages", "on Signal.")
    count = {"text": text, "records": (), "searches": (found(MSG, OTHER),)}
    for rid, want in ((MSG, SUPPORTED), ("m:else", UNPROVEN)):
        parts = [part(words[0], **count), part(words[1], text=text, records=(rec(rid),))]
        assert decide(parts, cl=claim(text)).verdict is want


def test_the_reasons_say_who_and_what_each_part_rests_on():
    parts = [part(WHOLE[0], by="counsel"), part(WHOLE[1], F.CONFIRM, held="expert:X"),
             part(WHOLE[2], F.OPEN, to=F.SHOWN)]  # fmt: skip
    got = why(decide(parts))
    assert f"{WHOLE[0]!r}: rests on {MSG} (accepted by counsel, not an expert)" in got
    assert f"{WHOLE[1]!r}: rests on {MSG}; confirmed in the case by expert:X (accepted by" in got
    assert f"{WHOLE[2]!r}: rests on {MSG} (an expert's own finding)" in got
    assert "(reviewed by counsel" in got and "(expert-confirmed)" not in got
    got = why(decide(shown(searches=(found(MSG, app="signal"),))))
    assert "1 found by the search messages (app signal) (accepted by an expert)" in got
    assert "(expert-confirmed)" in got and "by counsel" not in got


def test_an_expert_on_a_claim_code_supports_keeps_the_basis_it_has_today():
    who = asm(1, K.IDENTITY)
    given = {
        "evidence": [ev(1, who, status=S.ACCEPTED)],
        "checks": [chk(who).model_copy(update={"record_ids": (MSG,)})],
    }
    today = decide((), [who], **given)
    for by in (None, *YES):
        got = decide(shown(by=by), [who], **given)
        same = {"verdict", "supported_basis", "cited_evidence_ids", "cited_check_ids"}
        assert got.model_dump(include=same) == today.model_dump(include=same)
        assert got.cited_part_ids == ()


# ------------------------------------------------------------ 5d: what is settled stays


def test_what_code_contradicts_stays_and_the_disagreement_is_named():
    for to in (None, F.SHOWN):
        got = decide(shown(to=to), [TIME], checks=[chk(TIME, O.FAIL)])
        assert got.verdict is CONTRADICTED and got.cited_part_ids == ()
        assert "Rule 5d" in why(got)
    got = decide(shown(by=None), [TIME], checks=[chk(TIME, O.FAIL)])
    assert "Rule 5" not in why(got)


@pytest.mark.parametrize("by", [None, "rejected", *YES])
def test_what_code_supports_stays_and_the_disagreement_is_named(by):
    who = asm(1, K.IDENTITY)
    given = {"checks": [chk(who).model_copy(update={"record_ids": (MSG,)})]}
    before = decide((), [who], **given)
    parts = [part(WHOLE[0]), part(WHOLE[1], F.DIFFERS, by), part(WHOLE[2])]
    got = decide(parts, [who], **given)
    assert got.verdict is before.verdict is SUPPORTED
    assert got.supported_basis is SupportedBasis.CHECKED and got.cited_part_ids == ()
    assert ("Rule 5d" in why(got)) == (by in YES)


def test_a_part_an_expert_found_not_shown_is_named_where_code_supports_the_claim():
    who = asm(1, K.IDENTITY)
    given = {"checks": [chk(who).model_copy(update={"record_ids": (MSG,)})]}
    for kw in ({"by": "rejected"}, {"to": F.OPEN}, {"to": F.DIFFERS}):
        got = decide([part(WHOLE[0]), part(WHOLE[1], **kw), part(WHOLE[2])], [who], **given)
        assert got.supported_basis is SupportedBasis.CHECKED
        assert "Rule 5d: the code checks carry the claim all the same" in why(got)
        assert ("The expert's reason" in why(got)) == ("to" in kw)


@pytest.mark.parametrize("item", [S.ACCEPTED, S.COUNSEL_ACCEPTED])
def test_support_people_accepted_also_needs_every_part_shown_and_accepted(item):
    who = asm(1, K.IDENTITY)
    given = {"evidence": [ev(1, who, status=item)]}
    today = decide((), [who], **given)
    assert today.verdict is SUPPORTED
    a, b, d = WHOLE
    for kw in (
        *({"finding": f, "by": by} for f in (F.OPEN, F.DIFFERS) for by in (None, "rejected", *YES)),
        *({"finding": F.CONFIRM, "by": by} for by in (None, *YES)),
        {"by": None},
        {"by": "rejected"},
        {"to": F.OPEN},
        {"to": F.DIFFERS},
        {"untied_people": ("PETROV",)},
        {"zones_unknown": ("dev:item1",)},
    ):
        got = decide([part(a), part(b, **kw), part(d)], [who], **given)
        assert got.verdict is UNPROVEN and got.supported_basis is None, kw
        assert any(r.startswith("Rule 5c") and repr(b) in r for r in got.reasons), kw
        assert "Rule 5d: people accepted the evidence" in why(got)
    for by in YES:
        got = decide(shown(by=by), [who], **given)
        assert got.verdict is SUPPORTED and len(got.cited_part_ids) == 3
        # one yes by counsel, on the evidence or on a part, and it is not expert-confirmed
        expert = by == "expert" and item is S.ACCEPTED
        assert (got.supported_basis is SupportedBasis.CONFIRMED) == expert
        assert ("(expert-confirmed)" in why(got)) == expert
    got = decide([part(a), part(b, F.OPEN, to=F.SHOWN), part(d)], [who], **given)
    assert got.verdict is SUPPORTED and "The expert's reason" in why(got)
    # what the evidence settles, the parts need not settle again: separate records, a reading
    apart = [part(a, records=(rec("m:1"),)), part(b, records=(rec("m:2"),)), part(d)]
    assert decide(apart).verdict is UNPROVEN
    assert decide(apart, [who], **given).verdict is SUPPORTED
    # an answer that no longer stands shows no part: the claim waits for a new one
    parts = shown(by=None)
    parts[0] = parts[0].model_copy(update={"problems": ("x",)})
    got = decide(parts, [who], **given)
    assert got.verdict is UNPROVEN and got.cited_part_ids == () and "does not count" in why(got)


# ------------------------------------------------------------ an expert's own word


def test_an_expert_settles_an_open_part_only_in_their_own_words():
    """There is no "yes" to click: the reason is what the report prints, and code asks for one."""
    a, b, d = WHOLE
    p = part(b, F.OPEN, None)
    got = decide([part(a), part(b, F.OPEN, to=F.SHOWN), part(d)])
    assert got.verdict is SUPPORTED and got.supported_basis is SupportedBasis.CONFIRMED
    assert 'reason: "I read the whole chat"' in why(got) and "Dana Reyes" in why(got)
    assert decide([part(a), part(b, F.OPEN), part(d)]).verdict is UNPROVEN  # accepted as open
    for reason in ("yes", "Yes.", "ok", "it does", "- - -"):
        with pytest.raises(ValidationError, match="writes why"):
            says(p, A.OVERRULE, finding=F.SHOWN, reason=reason)


def test_an_experts_own_word_confirms_no_owner_and_no_zone():
    a, b, d = WHOLE
    for kw in ({"untied_people": ("PETROV",)}, {"zones_unknown": ("dev:item1",)}):
        got = decide([part(a), part(b, F.OPEN, to=F.SHOWN, **kw), part(d)])
        assert got.verdict is UNPROVEN and "still to confirm" in why(got)


APART = ((MSG, WHOLE[0]), (MSG, WHOLE[1]), (OTHER, WHOLE[2]))


def test_an_expert_says_once_that_the_records_are_about_the_same_event():
    parts = [part(w, records=(rec(i),)) for i, w in APART]
    got = decide(parts, same_event=[linked(parts, reason="One chat, one day")])
    assert got.verdict is SUPPORTED and got.supported_basis is SupportedBasis.CONFIRMED
    assert MSG in why(got) and OTHER in why(got) and "no record says it" in why(got)
    assert "decision of an expert (Dana Reyes), who was asked" in why(got)
    assert 'reason: "One chat, one day"' in why(got)
    assert "the expert says" not in why(got) and "it said shown" not in why(got)
    # the order the parts are listed in is nothing; a yes that nothing needed is not mentioned
    back = linked(parts, ids=tuple(sorted((p.id for p in parts), reverse=True)))
    assert decide(parts, same_event=[back]).verdict is SUPPORTED
    assert "same event" not in why(decide(shown(), same_event=[linked(shown())]))


def test_the_last_answer_on_exactly_these_parts_stands():
    parts = [part(w, records=(rec(i),)) for i, w in APART]
    aye, no = linked(parts), linked(parts, same=False, name="Lee Ortiz", reason="Two days")
    got = decide(parts, same_event=[aye, no])
    assert got.verdict is UNPROVEN
    assert "(Lee Ortiz) was asked, and said that they are not" in why(got) and "Two days" in why(
        got
    )
    assert decide(parts, same_event=[no, aye]).verdict is SUPPORTED
    # other parts, some of the parts, another claim, a record that changed since
    changed = [*parts[:2], part(WHOLE[2], records=(rec(OTHER, content="edited"),))]
    for d in (
        linked(changed),
        linked(parts, ids=tuple(p.id for p in parts[1:])),
        linked(parts, ids=(*(p.id for p in parts), "part:C1|0")),
        aye.model_copy(update={"claim_id": "C2"}),
    ):
        assert decide(parts, same_event=[d]).verdict is UNPROVEN
        assert decide(parts, same_event=[aye, d]).verdict is SUPPORTED


def test_the_link_answers_nothing_else():
    a, b, d = WHOLE
    for kw in ({"by": None}, {"by": "rejected"}, {"finding": F.OPEN}, {"finding": F.CONFIRM}):
        parts = [part(a), part(b, records=(rec(OTHER),), **kw), part(d)]
        got = decide(parts, same_event=[linked(parts)])
        assert got.verdict is UNPROVEN, kw


def test_the_link_joins_a_difference_to_the_records_of_the_other_parts():
    a, b, d = WHOLE
    parts = [part(a), part(b), part(d, F.DIFFERS, records=(rec(OTHER),))]
    got = decide(parts)
    assert got.verdict is UNPROVEN and "counts once an expert says" in why(got)
    got = decide(parts, same_event=[linked(parts)])
    assert got.verdict is CONTRADICTED and "no record says it" in why(got)
    assert decide(parts, same_event=[linked(parts, same=False)]).verdict is UNPROVEN


@pytest.mark.parametrize("who", ["counsel:Ann Park", "ai:reviewer", "Dana Reyes", "expert:", ""])
def test_only_a_named_expert_links_the_records(who):
    d = linked(shown()).model_dump()
    with pytest.raises(ValidationError, match="only an expert"):
        c.SameEvent.model_validate({**d, "reviewer": who})
    with pytest.raises(ValidationError):
        c.SameEvent.model_validate({**d, "part_ids": d["part_ids"][:1]})


# ------------------------------------------------------------ what each condition reads


def test_the_reasons_say_an_experts_own_word_as_that():
    a, b, d = WHOLE
    got = decide([part(a), part(b, to=F.SHOWN), part(d)])
    assert f"says on their own word that {b!r} is shown" in why(got)
    assert "it said shown" not in why(got)
    assert "Rule 5: an expert" not in why(decide(shown()))  # an accept is not an overruling


def test_the_basis_names_what_each_part_rests_on():
    a, b, d = WHOLE
    got = decide([part(a), part(b, F.OPEN, records=(), to=F.SHOWN), part(d)])
    assert f"{b!r}: rests on no record (an expert's own finding)" in why(got)
    text = "PETROV never wrote to ORLOV."
    assert "messages (no filter)" in why(alone(text, records=(), searches=(found(),)))


@pytest.mark.parametrize(
    ("text", "words"),
    [
        ("PETROV wrote to ORLOV", ("PETROV wrote to ORLOV",)),  # no mark at the end
        ("PETROV wrote to ORLOV", ("PETROV", "wrote to ORLOV")),
        ("PETROV wrote to ORLOV, on Signal.", ("PETROV wrote to ORLOV", ", on Signal.")),
        ("PETROV (the owner) wrote.", ("PETROV (", "the owner) wrote.")),
        # a part whose words also stand inside longer ones: "for him now", "him fort"
        ("Look for him now or him now", ("Look", "for", "him", "now", "or him now")),
        ("Give him fort or him for now", ("Give", "him", "fort", "or", "him for", "now")),
    ],
)
def test_where_a_part_stands_in_the_claim(text, words):
    assert decide(shown(words, text), cl=claim(text)).verdict is SUPPORTED


def test_records_linked_two_by_two_are_not_one_record():
    a, b, d = WHOLE
    on = [("m:1", "m:2"), ("m:2", "m:3"), ("m:1", "m:3")]
    parts = [part(w, records=[rec(i) for i in ids]) for w, ids in zip(WHOLE, on, strict=True)]
    got = decide(parts)
    assert got.verdict is UNPROVEN and "separate records (m:1, m:2, m:3)" in why(got)
    parts[1] = part(b, records=[rec(i) for i in ("m:1", "m:2", "m:3")])
    assert decide(parts).verdict is SUPPORTED


def test_the_linking_is_named_only_when_it_alone_holds_the_claim():
    parts = [part(w, records=(rec(i),)) for i, w in APART]
    assert "that nothing links" in why(decide(parts))
    parts[0] = part(WHOLE[0], F.OPEN)
    assert "that nothing links" not in why(decide(parts))
    # what an expert said about the records is printed all the same, with no reason if none
    got = decide(parts, same_event=[linked(parts)])
    assert "no record says it" in why(got) and "The expert's reason" not in why(got)
    # parts that cite no record
    parts = [part(w, records=(), searches=(found(MSG, day=w),)) for w in WHOLE]
    assert "separate records (searches alone)" in why(decide(parts))


def test_a_count_that_is_not_core_decides_nothing_about_the_parts():
    text = "Item 1 sent three messages."
    _, given = counted([S.OPEN] * 2)
    given["assumptions"] = [given["assumptions"][0].model_copy(update={"is_core": False})]
    on = {"searches": (found(MSG, n=9),)}
    core = asm(1)
    given["assumptions"].append(core)
    got = decide([part(text, F.DIFFERS, text=text, **on)], cl=claim(text), **given)
    assert got.verdict is CONTRADICTED
    given = {**given, "evidence": []}
    on = {"searches": (found(MSG, n=3),)}
    assert decide([part(text, text=text, **on)], cl=claim(text), **given).verdict is SUPPORTED


@pytest.mark.parametrize("words", ["Item 1 called ORLOV twice", "Of these, 2 went to ORLOV"])
def test_a_part_that_states_the_number_leaves_the_others_free_to_differ(words):
    text = f"{words} on Signal."
    ids, given = counted([S.OPEN] * 2)
    on = {"records": [rec(i) for i in ids], "searches": (found(*ids),), "text": text}
    parts = [part(words, **on), part("on Signal.", F.DIFFERS, **on)]
    assert decide(parts, cl=claim(text), **given).verdict is CONTRADICTED
    parts = [part(words, F.DIFFERS, **on), part("on Signal.", **on)]
    assert decide(parts, cl=claim(text), **given).verdict is UNPROVEN


def test_a_count_the_reviews_settled_does_not_hold_the_parts_back():
    text = "Item 1 holds exactly 2 messages."
    ids, given = counted([S.ACCEPTED] * 2)
    given["assumptions"].append(asm(1))  # nothing tested it, so the parts decide
    on = {"records": [rec(i) for i in ids], "searches": (found(*ids),), "text": text}
    assert decide([part(text, **on)], cl=claim(text), **given).verdict is SUPPORTED
    given = {**given, "evidence": []}
    got = decide([part(text, **on)], cl=claim(text), **given)
    assert got.verdict is UNPROVEN and "for the count check" in why(got)


@pytest.mark.parametrize("kind", [ClaimType.COUNT, ClaimType.ABSENCE])
def test_an_expert_who_overrules_every_part_needs_no_search(kind):
    text = "PETROV went quiet on ORLOV."
    assert alone(text, kind).verdict is UNPROVEN
    assert alone(text, kind, to=F.SHOWN).verdict is SUPPORTED


def test_an_accepted_complication_is_not_support():
    a, b, d = WHOLE
    who = asm(1)
    for stance, want in ((Stance.SUPPORTS, UNPROVEN), (Stance.COMPLICATES, CONTRADICTED)):
        item = ev(7, who, stance, S.ACCEPTED)
        parts = [part(a), part(b), part(d, F.DIFFERS, "counsel")]
        got = decide(parts, [who, asm(2)], [item])
        assert item.record_id == MSG and got.verdict is want


def test_the_numbers_a_part_states():
    for words, want in (
        ("no fewer than 3 calls", [(3, False)]),
        ("not less than 3 calls", [(3, False)]),
        ("at least three calls", [(3, False)]),
        ("more than 3 calls", [(4, False)]),
        ("forty-two calls and 3 texts", [(42, True), (3, True)]),
        ("fewer than 5 calls", [(None, True)]),
        ("almost twenty calls", [(None, True)]),
        ("1,200 messages", [(1200, True)]),
        ("a dozen calls", [(12, True)]),
        ("at least a dozen Signal messages", [(12, False)]),
        ("more than a dozen calls", [(13, False)]),
        ("nearly a dozen calls", [(None, True)]),
        ("half a dozen calls", [(None, True)]),
        ("dozens of calls", [(None, True)]),
        ("one hundred text messages", [(None, True), (1, True)]),
        ("ninety calls", [(90, True)]),
        ("a couple of calls", [(2, True)]),
        ("several missed calls", [(3, False)]),
        ("called twice", [(2, True)]),
        ("called repeatedly", [(None, True)]),
        ("three photos", [(None, True)]),
        ("a pair of sneakers, a few minutes later", []),
    ):
        p = part(words, text=words)
        assert rules._Part(p, words, p.finding, None, 0).numbers == want


def test_where_code_supports_the_claim_a_void_answer_is_named():
    who = asm(1, K.IDENTITY)
    given = {"assumptions": [who], "checks": [chk(who).model_copy(update={"record_ids": (MSG,)})]}
    today = decide((), **given)
    assert today.supported_basis is SupportedBasis.CHECKED
    got = decide(shown(problems=("x",)), **given)
    assert got.supported_basis is SupportedBasis.CHECKED and "does not count" in why(got)


# ------------------------------------------------------------ the decision


def test_a_decision_on_parts_cites_them():
    d = decide(shown())
    assert d.rule_version == rules.RULE_VERSION and d.supported_basis is SupportedBasis.CONFIRMED
    with pytest.raises(ValidationError, match="cited evidence"):
        c.VerdictDecision.model_validate({**d.model_dump(), "cited_part_ids": ()})
    with pytest.raises(ValidationError, match="checked SUPPORTED"):
        c.VerdictDecision.model_validate(
            {**d.model_dump(), "supported_basis": "checked", "cited_check_ids": ("chk:1",)}
        )


def test_the_reasons_never_say_a_barred_word_of_their_own():
    for f, by, to in itertools.product(F, (None, "rejected", *YES), (None, F.SHOWN, F.DIFFERS)):
        given = {"zones_unknown": ("dev:item1",), "untied_people": ("PETROV",)}
        d = decide([part(w, f, by, to=to, **given) for w in WHOLE])
        assert not FORBIDDEN_WORDS.search(why(d))
        assert "did not happen" not in why(d)
