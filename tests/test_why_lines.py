"""The claim page's plain "Why" lines (core/report/why.py) read every reason the verdict rules
write. Each case below makes core/audit/rules.py write one kind of reason, so a change to the
signed rules' wording fails here instead of reaching the screen as raw rule text.

SYNTHETIC. Display only: nothing here decides a verdict.
"""

from __future__ import annotations

import html
import itertools
import re
from datetime import UTC, datetime

import pytest

from core import contracts as c
from core import db
from core.audit import rules
from core.contracts import AssumptionKind as K
from core.contracts import CheckOutcome as O
from core.contracts import EvidenceStatus as S
from core.contracts import ProvenanceTier as T
from core.contracts import Stance, Verdict
from core.report import html as report
from core.report import why
from core.review.status import ClaimState
from ui import pages

RUN = "run:test"
T0 = datetime(2026, 10, 7, tzinfo=UTC)
CLAIM = c.Claim(
    id="C1",
    paragraph_id="p",
    text="On March 12, PETROV wrote 'need 2 more by friday'.",
    claim_type=c.ClaimType.EVENT,
    status=c.ClaimStatus.ACCEPTED,
)


def asm(n: int, kind: K = K.EVENT, *, core: bool = True, people=()) -> c.Assumption:
    return c.Assumption(
        id=f"asm:C1:t{n}",
        claim_id="C1",
        kind=kind,
        template_id=f"t{n}",
        template_version="1",
        params=c.AssumptionParams(person_ids=tuple(people)),
        text=f"assumption {n} about person:petrov's (phone)",
        is_core=core,
        tier=T.INFERRED,
    )


def ev(n: int, a: c.Assumption, stance=Stance.SUPPORTS, status=S.ACCEPTED) -> c.EvidenceItem:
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
        tier=T.OBSERVED,
        status=status,
        model_run_id="m",
    )


def chk(a: c.Assumption, outcome=O.PASS, name="time") -> c.CheckResult:
    return c.CheckResult(
        id=c.check_id(a.id, name, "1"),
        assumption_id=a.id,
        check_name=name,
        check_version="1",
        outcome=outcome,
        searched="s",
        detail=f"detail of {name}",
    )


def stip(status=c.StipulationStatus.CONFIRMED) -> c.Stipulation:
    decided = status is not c.StipulationStatus.PROPOSED
    return c.Stipulation(
        id=c.stipulation_id(c.StipulationKind.DEVICE_OWNER, "dev:item1"),
        kind=c.StipulationKind.DEVICE_OWNER,
        subject_id="dev:item1",
        person_id="person:petrov",
        statement="dev:item1 is person:petrov's phone",
        status=status,
        decided_by="expert:pat" if decided else None,
        decided_at_utc=T0 if decided else None,
    )


@pytest.fixture
def conn():
    out = db.connect(":memory:")
    db.apply_schema(out)
    return out


def plain(conn, d: c.VerdictDecision, assumptions, evidence=(), checks=()) -> list[str]:
    got = why.lines(conn, d.reasons, list(assumptions), list(checks), list(evidence))
    assert [r for ln in got for r in ln.reasons] == list(d.reasons)  # nothing lost or reordered
    return [html.unescape(re.sub(r"<[^>]+>", "", ln.html)) for ln in got]


def decide(assumptions, evidence=(), checks=(), stipulations=(), claim=CLAIM, **kw):
    return rules.decide_verdict(
        claim, list(assumptions), list(evidence), list(checks), list(stipulations), RUN, **kw
    )


def no_rule_text(lines: list[str]) -> None:
    for line in lines:
        assert not line.startswith("Rule ") and "covered at tier" not in line, line


def test_supported_by_an_expert_reads_as_backed_and_shown(conn):
    a = asm(1)
    d = decide([a], [ev(1, a)])
    assert d.verdict is Verdict.SUPPORTED
    got = plain(conn, d, [a], [ev(1, a)])
    no_rule_text(got)
    assert got[0].startswith("Every part of the claim that has to be true is backed")
    assert got[1].startswith("Shown by evidence an expert accepted: assumption 1")


def test_a_failed_check_names_the_check_and_the_assumption(conn):
    a, b = asm(1), asm(2, K.TIME)
    fail = chk(b, O.FAIL, name="weekday")
    d = decide([a, b], [ev(1, a)], [fail])
    assert d.verdict is Verdict.CONTRADICTED
    got = plain(conn, d, [a, b], [ev(1, a)], [fail])
    no_rule_text(got)
    assert got == [
        "The weekday check on the phone records does not match: assumption 2 about "
        "person:petrov's (phone)."
    ]


def test_an_agents_failed_check_waits_for_you(conn):
    a = asm(1)
    fail = chk(a, O.FAIL, name="count")
    d = decide([a], [], [fail], agent_proposed=frozenset({a.id}))
    got = plain(conn, d, [a], [], [fail])
    no_rule_text(got)
    assert any(line.endswith("It counts once you confirm it.") for line in got)


def test_contradicting_records_share_one_line(conn):
    a = asm(1)
    items = [ev(n, a, Stance.CONTRADICTS) for n in (1, 2, 3)]
    d = decide([a], items)
    assert d.verdict is Verdict.CONTRADICTED and len(d.reasons) == 3
    got = plain(conn, d, [a], items)
    assert len(got) == 1
    assert got[0].startswith("3 records contradict this: assumption 1")
    assert "An expert accepted each." in got[0] and "Records: " in got[0]


@pytest.mark.parametrize("stance", [Stance.CONTRADICTS, Stance.COMPLICATES])
def test_a_record_whose_id_holds_a_space_reads_in_plain_words(conn, stance):
    """A row of the "Call Log" sheet: call:item2:Call Log!19."""
    core, side = asm(1), asm(2, core=False)
    item = ev(19, side, stance, S.OPEN).model_copy(update={"record_id": "call:item2:Call Log!19"})
    d = decide([core, side], evidence=[ev(1, core), item])
    assert any("call:item2:Call Log!19" in r for r in d.reasons)
    lines = plain(conn, d, [core, side], evidence=[ev(1, core), item])
    no_rule_text(lines)
    assert not any("Call Log!19 " in ln or "non-core" in ln for ln in lines)


HUBBS = ("contact:item1:contacts/rowid=1", "contact:item1:contacts/rowid=2")


@pytest.fixture
def hubbs(conn):
    """Two saved contacts of one name on one phone: nothing in their names tells them apart."""
    with conn:
        conn.execute("PRAGMA foreign_keys = OFF")
        conn.executemany(
            "INSERT INTO contacts (id, source_id, locator, name, identifier)"
            " VALUES (?, 'item1', ?, 'Hubbs', ?)",
            [(HUBBS[0], "1", "555-0101"), (HUBBS[1], "2", "555-0102")],
        )
    return conn


def _hubbs(a: c.Assumption, n: int, status=S.OPEN) -> c.EvidenceItem:
    x = ev(n, a, Stance.COMPLICATES, status)
    return x.model_copy(update={"id": f"ev:{a.id}|{n}", "record_id": HUBBS[n]})


def _named(text: str) -> set[tuple[str, str]]:
    """(record id, how the page names it) for each link."""
    text = html.unescape(re.sub(r'<span class="q">([^<]*)</span>', r"\1", text))
    return set(re.findall(r"title='([^']+)'>([^<]+)</", text))


def test_records_that_read_alike_keep_one_number_through_the_claim(hubbs):
    a, b = asm(1), asm(2)
    # the examiner dismissed the first one for the second part only
    items = [_hubbs(a, 0), _hubbs(a, 1), _hubbs(b, 0, S.DISMISSED), _hubbs(b, 1)]
    d = decide([a, b], items)
    got = why.lines(hubbs, d.reasons, [a, b], [], items)
    named = _named(" ".join(ln.html for ln in got))
    assert {(rid, label[-3:]) for rid, label in named} == {(HUBBS[0], "(1)"), (HUBBS[1], "(2)")}
    alone = next(ln.html for ln in got if "assumption 2" in ln.html and "complicates" in ln.html)
    assert _named(alone) == {(HUBBS[1], next(x for r, x in named if r == HUBBS[1]))}
    assert why.numbered(hubbs, d.reasons, [a, b], [], items).keys() == set(HUBBS)


def test_the_page_the_report_and_its_appendix_give_a_record_the_same_number(hubbs):
    a, b = asm(1), asm(2)
    # dismissed for the first part only, so the second record is the first one the lines name
    items = [_hubbs(a, 0, S.DISMISSED), _hubbs(a, 1), _hubbs(b, 0), _hubbs(b, 1)]
    d = decide([a, b], items)
    st = ClaimState(CLAIM, "page 1", "C1", None, RUN, d, [a, b], [], items)
    page = _named(pages._why(hubbs, st, d))
    assert {(rid, label[-3:]) for rid, label in page} == {(HUBBS[0], "(2)"), (HUBBS[1], "(1)")}
    block = report._claim_block(hubbs, st, None)
    assert _named(block[: block.index("Appendix, ")]) == page
    appendix = html.unescape(re.sub(r"<[^>]+>", "", report.claim_appendix(hubbs, st)))
    rows = re.findall(r"record (contact:\S+), (contact entry .*? \(\d+\))", appendix)
    assert set(rows) == page


def test_a_record_no_other_reads_like_has_no_number(hubbs):
    a = asm(1)
    d = decide([a], [_hubbs(a, 1)])
    ((_rid, label),) = _named(
        " ".join(x.html for x in why.lines(hubbs, d.reasons, [a], [], [_hubbs(a, 1)]))
    )
    assert "(" not in label
    assert why.numbered(hubbs, d.reasons, [a], [], [_hubbs(a, 1)]) == {}


def test_a_claims_own_word_contradicts_is_not_read_as_a_record(conn):
    a = asm(1).model_copy(update={"text": 'The message "that contradicts him" was sent'})
    failed = chk(a, O.FAIL)
    lines = plain(conn, decide([a], checks=[failed]), [a], checks=[failed])
    no_rule_text(lines)
    assert lines[0].startswith("The time check on the phone records does not match: The message")


def test_unproven_reasons_say_what_is_missing(conn):
    meaning, event = asm(1, K.MEANING), asm(2)
    side = asm(3, core=False)
    items = [ev(1, event, Stance.SUPPORTS, S.AI_ACCEPTED), ev(2, side, Stance.COMPLICATES)]
    checks = [chk(side, O.FAIL, name="sender")]
    d = decide([meaning, event, side], items, checks)
    assert d.verdict is Verdict.UNPROVEN
    got = plain(conn, d, [meaning, event, side], items, checks)
    no_rule_text(got)
    assert "Only an expert can accept what the words mean." in got[0]
    assert any("1 record the AI reviewer accepted waits for you" in g for g in got)
    assert any(g.startswith("A sender check failed on a side point") for g in got)
    assert any(g.startswith("A record complicates this") for g in got)


def test_an_unconfirmed_owner_says_who_uses_the_phone_is_not_confirmed(conn):
    a = asm(1, K.IDENTITY, people=("person:petrov",))
    d = decide([a], [], [chk(a)], [stip(c.StipulationStatus.PROPOSED)])
    got = plain(conn, d, [a], [], [chk(a)])
    no_rule_text(got)
    assert any("Who uses the phone is proposed but not confirmed" in g for g in got)


def test_nothing_tested_and_a_missing_central_point(conn):
    d = decide([])
    assert plain(conn, d, []) == ["No check settles any part of this claim."]
    a = asm(1)
    timing = CLAIM.model_copy(update={"claim_type": c.ClaimType.TIMING})
    d = decide([a], [ev(1, a)], claim=timing)
    got = plain(conn, d, [a], [ev(1, a)])
    no_rule_text(got)
    assert any(g.startswith("The claim's central point was never tested") for g in got)


def test_a_reason_it_cannot_place_prints_as_the_rules_wrote_it(conn):
    d = decide([asm(1)]).model_copy(update={"reasons": ("A reason from a later rule set.",)})
    assert plain(conn, d, [asm(1)]) == ["A reason from a later rule set."]


def test_rule_3c_keeps_the_observed_record_requirement(conn):
    a = asm(1)
    d = decide([a], [ev(1, a, Stance.SUPPORTS, S.AI_ACCEPTED)])
    got = plain(conn, d, [a], [ev(1, a, Stance.SUPPORTS, S.AI_ACCEPTED)])
    assert any("supporting evidence on an observed phone record" in g for g in got)
    # one may have been accepted that the count check does not name (rule 2d), so not "none has"
    assert any("an observed phone record that counts for this claim yet" in g for g in got)


def test_links_name_the_assumption_and_stance_the_line_reads(conn):
    """One record can back two assumptions of a claim; the link asks for the item on the line's
    own assumption, read with the line's stance."""
    a, b = asm(1), asm(2)
    items = [ev(1, a, Stance.CONTRADICTS), ev(1, b, Stance.SUPPORTS)]
    d = decide([a, b], items)
    asked: list[tuple] = []

    def href(rid, assumption, stance):
        asked.append((rid, assumption, stance))
        return "/x"

    why.lines(conn, d.reasons, [a, b], [], items, href=href)
    assert asked == [("msg:item1:Chats!1", a.id, Stance.CONTRADICTS)]


def test_rule_3d_prime_reads_as_a_listed_label_that_does_not_block(conn):
    """Rules 0.6.0: an open "complicates" on a time the check computed is listed, in plain words."""
    sender, time = asm(1, K.IDENTITY), asm(2, K.TIME)
    comm = CLAIM.model_copy(update={"claim_type": c.ClaimType.COMMUNICATION})
    checks = [
        chk(sender, name="sender").model_copy(update={"record_ids": ("msg:item1:Chats!1",)}),
        chk(time).model_copy(update={"record_ids": ("msg:item1:Chats!1",)}),
    ]
    flag = ev(2, time, Stance.COMPLICATES, S.OPEN)
    d = decide([sender, time], [flag], checks, claim=comm)
    assert d.verdict is Verdict.SUPPORTED
    assert any(r.startswith("Rule 3d':") for r in d.reasons)
    got = plain(conn, d, [sender, time], [flag], checks)
    no_rule_text(got)
    line = next(g for g in got if g.startswith("A model labelled 1 record as leaving this open"))
    assert "does not block support by code checks" in line and "Record: " in line


# ---------------------------------------------------------------- a check still open


BACKED = "is backed"


def _mix(who: str, n: int) -> list[S]:
    """Whose acceptance each of n parts rests on."""
    both = [S.ACCEPTED, S.COUNSEL_ACCEPTED]
    return {
        "expert": both[:1] * n,
        "counsel": both[1:] * n,
        "both": (both * n)[:n],
        "nobody": [],
    }[who]


def test_every_part_is_never_called_backed_beside_an_open_core_check(conn):
    """Each kind of claim, basis and outcome of two core checks and a side one, through the
    signed rules: the sentence about every part is printed only when no core check is open."""
    seen = set()
    outcomes = (None, O.PASS, O.INCONCLUSIVE)
    for kind, who, first, second, near, side in itertools.product(
        c.ClaimType,
        ("expert", "counsel", "both", "nobody"),
        outcomes,
        outcomes,
        (False, True),
        outcomes,
    ):
        claim = CLAIM.model_copy(update={"claim_type": kind})
        central = rules._REQUIRED_KIND.get(kind) or K.TIME
        parts = [asm(1, central), asm(2, K.TIME)]
        aside = asm(3, K.TIME, core=False)
        accepted = zip(parts, _mix(who, 2), strict=False)  # nobody: the checks alone
        evidence = [ev(n, a, status=s) for n, (a, s) in enumerate(accepted)]
        checks = [
            chk(a, o, name).model_copy(update={"record_ids": ("msg:item1:Chats!1",)})
            for a, o, name in ((parts[0], first, "count"), (parts[1], second, "time"))
            if o is not None
        ]
        if near and first is O.INCONCLUSIVE:  # a named near miss, beside the check it goes with
            checks.append(chk(parts[0], O.INCONCLUSIVE, "nearest_record"))
        if side is not None:
            checks.append(chk(aside, side, "time"))
        d = decide([*parts, aside], evidence, checks, claim=claim)
        if d.verdict is not Verdict.SUPPORTED:
            continue
        got = plain(conn, d, [*parts, aside], evidence, checks)
        no_rule_text(got)
        text = " ".join(got)
        still = [first, second].count(O.INCONCLUSIVE)
        seen.add((d.supported_basis, still))
        if not still:
            assert "still open" not in text
            continue
        assert BACKED not in text and "Every part" not in text
        said = "One check on it is" if still == 1 else "2 checks on it are"
        assert f"{said} still open, see below." in got[0]
        for a, o, name in ((parts[0], first, "count"), (parts[1], second, "time")):
            line = next(x for x in got[1:] if a.text.split(" about")[0] in x)
            assert (f"its {name} check is still open: " in line) is (o is O.INCONCLUSIVE)
            assert line.startswith("Shown by ") is (o is not O.INCONCLUSIVE)
        if d.supported_basis is c.SupportedBasis.COUNSEL_REVIEWED:
            assert got[0].startswith("Counsel, not an expert, accepted ")
            assert "This is work product" in got[0]
        else:
            assert got[0].startswith("An expert accepted evidence for this claim. ")
    basis = c.SupportedBasis
    assert {(b, n) for b in (basis.CONFIRMED, basis.COUNSEL_REVIEWED) for n in (0, 1, 2)} <= seen
    assert (basis.CHECKED, 0) in seen
