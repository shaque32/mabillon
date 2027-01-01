"""Rules 2d and 3g (0.11.0): a claim's number and what an expert says about its records."""

from __future__ import annotations

import itertools
import sqlite3

import pytest

import eval.run_pipeline as rp
from core import pipeline
from core.audit import zone_hold
from core.audit.rules import Counted, decide_verdict
from core.bundle import export
from core.bundle.verify import FAIL, verify_bundle
from core.contracts import (
    Assumption,
    AssumptionKind,
    AssumptionParams,
    CheckOutcome,
    CheckResult,
    Claim,
    ClaimStatus,
    ClaimType,
    EvidenceItem,
    EvidenceStatus,
    ProvenanceTier,
    SourceRef,
    Stance,
    SupportedBasis,
    Verdict,
)
from core.report.html import write_report
from core.review import actions
from core.review.redecide import redecide
from core.review.status import claim_state
from eval.pipeline_fakes import FAKE_STANCE_RUN, PhraseLabeler
from eval.simulated_expert import GoldKey

OPEN, ACC, DIS, COU = "open", "accepted", "dismissed", "counsel_accepted"
AI = "ai_dismissed"  # dismissed by the AI reviewer: its status is dismissed, but no expert's
WHO = "expert:Dana Reyes"
_FIVE = ["407", "408", "409", "410", "411"]  # case04 C27: the signed key's records


def _claim() -> Claim:
    return Claim(
        id="C1",
        paragraph_id="p1",
        claim_type=ClaimType.COUNT,
        text="Item 1 holds messages.",
        status=ClaimStatus.ACCEPTED,
    )


def _decide(op, want, reviews, outcome="pass", extra=(), each_way=False, sent=None, same=None):  # noqa: ANN001, ANN202
    """`reviews` by counted record, `extra` by record the check does not name. `sent` says who
    sent each counted record ("o" the phone's owner, "t" the other side, "?" not known), `same`
    which records repeat one another ("aab": the first two)."""
    a = Assumption(
        id="a1",
        claim_id="C1",
        kind=AssumptionKind.COMPLETENESS,
        template_id="message_count",
        template_version="1",
        params=AssumptionParams(count_op=op, expected_count=want, each_way=each_way),
        text="Item 1 holds messages",
        is_core=True,
        tier=ProvenanceTier.INFERRED,
    )
    check = CheckResult(
        id="k1",
        assumption_id="a1",
        check_name="count",
        check_version="1",
        outcome=CheckOutcome(outcome),
        searched="s",
        record_ids=tuple(f"msg:{i}" for i in range(len(reviews))),
        detail="d",
    )
    items = [
        EvidenceItem(
            id=f"ev:{rid}",
            assumption_id="a1",
            record_id=rid,
            ref=SourceRef(source_id="s1", locator=rid),
            stance=Stance.SUPPORTS,
            quote="q",
            quote_verified=True,
            rationale="r",
            tier=ProvenanceTier.OBSERVED,
            status=EvidenceStatus.DISMISSED if st == AI else EvidenceStatus(st),
            model_run_id=None,
        )
        for rid, st in [
            *((f"msg:{i}", s) for i, s in enumerate(reviews)),
            *((f"near:{i}", s) for i, s in enumerate(extra)),
        ]
    ]
    mine = frozenset(
        f"ev:{r}"
        for r, s in [
            *((f"msg:{i}", s) for i, s in enumerate(reviews)),
            *((f"near:{i}", s) for i, s in enumerate(extra)),
        ]
        if s == DIS
    )
    sent, same = sent or "?" * len(reviews), same or ""
    counted = {
        f"msg:{i}": Counted(
            {"o": True, "t": False}.get(sent[i]), f"msg:{same.index(same[i]) if same else i}"
        )
        for i in range(len(reviews))
    }
    return decide_verdict(
        _claim(),
        [a],
        items,
        [check],
        [],
        "run:1",
        expert_dismissed=mine,
        counted={"k1": counted},
    )


@pytest.mark.parametrize(
    ("op", "want", "reviews", "verdict"),
    [
        ("eq", 3, [ACC, OPEN, OPEN], "supported"),
        ("eq", 3, [ACC, ACC, DIS], "unproven"),
        ("eq", 3, [ACC, DIS, DIS], "unproven"),  # "1 is left"
        ("eq", 3, [ACC, AI, OPEN], "supported"),  # the AI reviewer's dismissal is not an expert's
        ("ge", 2, [ACC, OPEN, DIS], "supported"),  # two are left
        ("ge", 2, [ACC, DIS, DIS], "unproven"),
        ("le", 3, [ACC, DIS, DIS], "supported"),  # one fewer is still at most three
    ],
)
def test_a_dismissed_counted_record_disputes_a_passing_count(op, want, reviews, verdict):
    d = _decide(op, want, reviews)
    assert d.verdict == verdict
    disputed = [r for r in d.reasons if r.startswith("Rule 3g")]
    assert bool(disputed) == (verdict == "unproven")
    for i, s in enumerate(reviews):  # the reason names every record dismissed, and no other
        assert all((f"msg:{i}" in r) == (s == DIS) for r in disputed)


@pytest.mark.parametrize(
    ("op", "want", "sent", "same", "reviews", "verdict"),
    [
        ("ge", 2, "oott", "", [ACC, OPEN, OPEN, DIS], "supported"),  # one from each side is left
        ("ge", 2, "ooot", "", [ACC, OPEN, OPEN, DIS], "unproven"),  # no message of theirs is
        ("ge", 2, "oo?t", "", [ACC, OPEN, OPEN, DIS], "unproven"),  # nobody knows who sent it
        ("ge", 4, "oott", "", [ACC, OPEN, OPEN, DIS], "unproven"),  # the claim's own number
        ("ge", 3, "oott", "", [ACC, OPEN, OPEN, DIS], "supported"),
        ("le", 4, "ooot", "", [ACC, OPEN, OPEN, DIS], "unproven"),
        ("eq", 4, "oott", "", [ACC, OPEN, OPEN, DIS], "unproven"),
        # "ok" from each side a second apart may be one message, so it shows neither side
        ("ge", 2, "oott", "abbc", [ACC, OPEN, OPEN, DIS], "unproven"),
    ],
)
def test_a_two_way_count_stands_while_a_message_from_each_side_is_left(
    op, want, sent, same, reviews, verdict
):
    d = _decide(op, want, reviews, each_way=True, sent=sent, same=same)
    assert d.verdict == verdict
    assert any(r.startswith("Rule 3g") for r in d.reasons) == (verdict == "unproven")


def test_exchanged_messages_with_no_number_decides_as_rule_3e_prime_was_signed():
    """Rule 2d leaves it alone: one accepted message covers the count, on a counted record or
    not, and with one side's messages only."""
    for reviews, extra in (([ACC, OPEN], []), ([OPEN, OPEN], [ACC])):
        d = _decide("ge", 2, reviews, "inconclusive", extra=extra, each_way=True, sent="oo")
        assert d.verdict == Verdict.SUPPORTED


def test_a_two_way_number_needs_accepted_records_from_each_side():
    for sent, verdict in (("ooo", "unproven"), ("oot", "supported"), ("oo?", "unproven")):
        d = _decide("ge", 3, [ACC] * 3, "inconclusive", each_way=True, sent=sent)
        assert d.verdict == verdict


@pytest.mark.parametrize("op", ["eq", "le"])
@pytest.mark.parametrize(
    ("reviews", "same", "verdict", "left"),
    [
        ([ACC, ACC, OPEN, OPEN], "", "contradicted", 0),
        ([ACC, ACC, OPEN, DIS], "", "contradicted", 0),  # three are left, one too many
        ([ACC, ACC, DIS, DIS], "", "unproven", 2),  # the number exactly, still not Supported
        ([OPEN, DIS, DIS, DIS], "", "unproven", 1),  # fewer than claimed contradicts nothing
        ([DIS, DIS, DIS, DIS], "", "contradicted", 0),  # "none supports a wrong number"
        ([ACC, ACC, AI, AI], "", "contradicted", 0),
        ([ACC, ACC, ACC, DIS], "aabc", "unproven", 2),  # three rows, two of them one message
    ],
)
def test_too_many_records_stop_contradicting_once_the_extra_ones_are_dismissed(
    op, reviews, same, verdict, left
):
    d = _decide(op, 2, reviews, "fail", same=same)
    assert d.verdict == verdict
    if verdict == "unproven":
        (why,) = [r for r in d.reasons if r.startswith("Rule 3g")]
        assert f"{left} {'is' if left == 1 else 'are'} left, so the count no longer" in why
        assert all((f"msg:{i}" in why) == (s == DIS) for i, s in enumerate(reviews))


def test_a_nearby_record_never_counted_changes_nothing_when_dismissed():
    assert _decide("eq", 2, [ACC, OPEN], extra=[DIS, DIS]).verdict == Verdict.SUPPORTED


def test_accepting_only_a_nearby_record_supports_no_number():
    assert _decide("eq", 2, [OPEN, OPEN], extra=[ACC]).verdict == Verdict.UNPROVEN
    assert _decide("eq", 2, [OPEN], "inconclusive", extra=[ACC, ACC]).verdict == Verdict.UNPROVEN


@pytest.mark.parametrize(
    ("op", "want", "reviews", "verdict", "says"),
    [
        ("eq", 3, [ACC], "unproven", "1 accepted, and the claim says exactly 3"),
        ("eq", 2, [ACC, ACC, OPEN], "unproven", "whether these belong to it: msg:2"),
        ("eq", 2, [ACC, ACC, AI], "unproven", "whether these belong to it: msg:2"),
        ("eq", 2, [ACC, ACC, DIS], "supported", ""),
        ("eq", 2, [ACC, ACC, ACC], "unproven", "3 accepted, and the claim says exactly 2"),
        ("ge", 2, [ACC, OPEN, OPEN], "unproven", "1 accepted, and the claim says at least 2"),
        ("ge", 2, [ACC, ACC, OPEN], "supported", ""),
        ("le", 2, [ACC, ACC], "unproven", "do not show that there were no more"),
    ],
)
def test_accepted_records_cover_an_open_number_only_when_they_make_it(
    op, want, reviews, verdict, says
):
    d = _decide(op, want, reviews, "inconclusive")
    assert d.verdict == verdict
    assert says in " ".join(d.reasons)


def test_counsel_and_an_expert_make_the_number_together_as_work_product():
    d = _decide("ge", 2, [ACC, COU, OPEN], "inconclusive")
    assert (d.verdict, d.supported_basis) == (Verdict.SUPPORTED, SupportedBasis.COUNSEL_REVIEWED)
    assert d.cited_evidence_ids == ("ev:msg:0", "ev:msg:1")


def test_accepted_repeats_of_one_message_count_once():
    d = _decide("ge", 3, [ACC] * 3, "inconclusive", same="aab")
    assert d.verdict == Verdict.UNPROVEN
    assert "3 accepted, which may be 2 because some repeat others" in " ".join(d.reasons)


def test_every_review_of_a_small_count_leaves_a_number_the_reviews_allow():
    """Every review of up to four records: Supported never says a number the expert's own
    decisions rule out, and on an open count never one they do not make."""
    seen = 0
    for n in range(1, 5):
        for reviews in itertools.product((OPEN, ACC, DIS, AI, COU), repeat=n):
            gone = reviews.count(DIS)
            took = reviews.count(ACC) + reviews.count(COU)
            for op, want in itertools.product(("eq", "ge", "le"), range(6)):
                can = {"eq": n == want, "ge": n >= want, "le": n <= want}[op]
                if can and _decide(op, want, reviews).verdict == Verdict.SUPPORTED:
                    left = n - gone
                    assert {"eq": left == want, "ge": left >= want, "le": left <= want}[op]
                if op != "ge" and n > want:
                    d = _decide(op, want, reviews, "fail")
                    lifted = gone and 0 < n - gone <= want
                    assert d.verdict == (Verdict.UNPROVEN if lifted else Verdict.CONTRADICTED)
                if _decide(op, want, reviews, "inconclusive").verdict == Verdict.SUPPORTED:
                    assert took == want and took + gone == n if op == "eq" else took >= want
                    assert op != "le"
                seen += 1
    assert seen > 10_000


def test_the_examiner_disputes_a_count_from_the_page_to_the_bundle(tmp_path):
    conn = rp.build_case("case01", tmp_path / "case01.db")
    gold = GoldKey(rp.load_jsonl(rp.gold_path("case01"), rp.GoldClaim))
    pipeline.run_audit(conn, rp.model_free_components(conn, rp.assumption_sheet("case01"), gold))
    conn.commit()
    counted = conn.execute(
        "SELECT record_ids_json FROM check_results k JOIN assumptions a ON a.id = k.assumption_id"
        " WHERE a.claim_id = 'C03' AND check_name = 'count'"
    ).fetchone()[0]
    items = conn.execute(
        "SELECT e.id, e.record_id FROM evidence_items e JOIN assumptions a ON"
        " a.id = e.assumption_id WHERE a.claim_id = 'C03' ORDER BY e.id"
    ).fetchall()
    inside = [i for i, r in items if f'"{r}"' in counted]
    outside = [i for i, r in items if f'"{r}"' not in counted]
    assert len(inside) == 12 and len(outside) == 7

    def verdict() -> tuple[str, str]:
        redecide(conn, WHO)
        conn.commit()
        return conn.execute(
            "SELECT verdict, reasons_json FROM verdicts WHERE claim_id = 'C03'"
            " ORDER BY rowid DESC LIMIT 1"
        ).fetchone()

    actions.decide_evidence(conn, inside[0], EvidenceStatus.ACCEPTED, WHO, "his")
    for i in outside:
        actions.decide_evidence(conn, i, EvidenceStatus.DISMISSED, WHO, "another chat")
    assert verdict()[0] == "supported"
    for i in inside[1:3]:
        actions.decide_evidence(conn, i, EvidenceStatus.DISMISSED, WHO, "not this chat")
    got, why = verdict()
    assert got == "unproven" and "an expert dismissed 2 of the 13 counted records" in why
    write_report(conn, tmp_path / "report.html")
    page = (tmp_path / "report.html").read_text("utf-8")
    assert "An expert dismissed 2 records that the count includes" in page
    assert "11 are left, and the claim says exactly 13." in page
    for include in ("all", None):
        out = tmp_path / f"{include}.zip"
        export.export_bundle(conn, out, WHO, counsel_confirmed=True, include=include)
        assert not [f for f in verify_bundle(out) if f.level == FAIL]


def _kept(conn: sqlite3.Connection) -> None:
    """The examiner says that each phone kept its zone, or a count on a day waits."""
    for did, *_ in zone_hold.asked(conn):
        actions.answer_zone_question(conn, did, zone_hold.KEPT, WHO)


class _Supports(PhraseLabeler):
    """Reads every record it is shown as support, as an eager model may."""

    def label(self, assumption, candidate):  # noqa: ANN001, ANN201
        return super().label(assumption, candidate).model_copy(update={"stance": Stance.SUPPORTS})


def test_the_extra_records_dismissed_reach_the_report_and_the_bundle(tmp_path):
    """case04 C27, signed Contradicted: "3 SMS messages", and the phone holds five that day."""
    # the examiner says each phone kept the zone its file states (phone-zone hold), as the eval does
    conn = rp.build_case("case04", tmp_path / "case04.db", zone_answer=zone_hold.KEPT)
    gold = GoldKey(rp.load_jsonl(rp.gold_path("case04"), rp.GoldClaim))
    comps = rp.model_free_components(conn, rp.assumption_sheet("case04"), gold)
    comps.labeler = _Supports()
    comps.model_runs = (*comps.model_runs, FAKE_STANCE_RUN)
    _kept(conn)
    pipeline.run_audit(conn, comps, claim_ids=["C27"])
    conn.commit()
    assert claim_state(conn, "C27").decision.verdict == Verdict.CONTRADICTED
    day = [e for e in claim_state(conn, "C27").evidence if e.record_id[-3:] in _FIVE]
    assert sorted(e.record_id[-3:] for e in day) == _FIVE

    def dismiss(*items: EvidenceItem) -> Verdict:
        for e in items:
            actions.decide_evidence(conn, e.id, EvidenceStatus.DISMISSED, WHO, "a group chat")
        redecide(conn, WHO)
        conn.commit()
        return claim_state(conn, "C27").decision.verdict

    assert dismiss(day[0]) == Verdict.CONTRADICTED  # four are left, one too many
    assert dismiss(day[1]) == Verdict.UNPROVEN
    write_report(conn, tmp_path / "report.html")
    page = (tmp_path / "report.html").read_text("utf-8")
    assert "3 are left, so the count no longer contradicts exactly 3." in page
    # counsel confirms the export from this list, so it names what stays in all the same
    said = "2 dismissed evidence items stay in all the same, with the expert's reasons"
    kept = export.preview(conn, ("history",))
    assert "it belongs to an earlier audit, or an override cites the item." in kept
    assert "earlier audit," not in export.preview(conn, ())
    assert said in export.preview(conn, ()) and said not in export.preview(conn, export.PARTS)
    for include in ("all", None):
        out = tmp_path / f"{include}.zip"
        export.export_bundle(conn, out, WHO, counsel_confirmed=True, include=include)
        assert not [f for f in verify_bundle(out) if f.level == FAIL]
    # one dismissed since the verdict was decided ships too, with its reason
    actions.decide_evidence(conn, day[2].id, EvidenceStatus.DISMISSED, WHO, "a group chat")
    conn.commit()
    assert said.replace("2 ", "3 ", 1) in export.preview(conn, ())
    assert dismiss(*day[3:]) == Verdict.CONTRADICTED  # "no record supports a wrong number"


def test_the_page_lists_the_counted_records_no_item_shows(tmp_path):
    """A failed count is labeled now, so a labeler can find none of its records relevant: the page
    then lists them, and does not say there is no evidence."""
    from ui.pages import Page, _basis, claim_page

    # the examiner says each phone kept the zone its file states (phone-zone hold), as the eval does
    conn = rp.build_case("case04", tmp_path / "case04.db", zone_answer=zone_hold.KEPT)
    gold = GoldKey(rp.load_jsonl(rp.gold_path("case04"), rp.GoldClaim))
    comps = rp.model_free_components(conn, rp.assumption_sheet("case04"), gold)
    comps.labeler = PhraseLabeler()
    comps.model_runs = (*comps.model_runs, FAKE_STANCE_RUN)
    _kept(conn)
    pipeline.run_audit(conn, comps, claim_ids=["C27"])
    page = claim_page(conn, Page("t", "expert:Dana Reyes"), "C27")
    basis = _basis(claim_state(conn, "C27"))
    # contradicted by something else, the failed count set aside (rule 3g), or by the expert's
    # own verdict: the page does not give the count as the reason
    conn.execute("SAVEPOINT cited")
    conn.execute("UPDATE verdicts SET cited_json = json_set(cited_json, '$.checks',"
                 " json_array('chk:x')) WHERE claim_id = 'C27'")  # fmt: skip
    aside, aside_basis = claim_page(conn, Page("t", "x"), "C27"), _basis(claim_state(conn, "C27"))
    conn.execute("ROLLBACK TO cited")
    actions.override_verdict(
        conn, "C27", Verdict.CONTRADICTED, "expert:Dana Reyes", "My own reading."
    )
    own = claim_page(conn, Page("t", "x"), "C27")
    conn.close()
    assert "records check failed" in basis and "records check failed" not in aside_basis
    for other in (aside, own):
        assert "does not match the number the claim" not in other
    assert "The count of the phone's records does not match the number the claim" in page
    assert "Records the failed check cites (5)" in page and "No relevant evidence items" not in page
