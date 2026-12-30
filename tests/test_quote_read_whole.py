"""Every quoted span of a claim is read whole (filler 22). Claude duet on #312 (2026-12-20),
on main: 'DIAZ texted ORLOV "same. bring them thurs with the cash" at about 3:50 p.m. on
March 11, 2026.' was code-SUPPORTED on a sender row and a message time row that read only
"same. bring them thurs": a check finds a row's words inside a longer message, so the words
the claim quoted beyond them were never read. Synthetic data only (case03 generator)."""

import json
from pathlib import Path

import pytest

from core.audit._llm_json import prompt_body
from core.audit.assumption_filler import LocalAssumptionFiller, _quote_left_unread
from core.audit.assumptions import TemplateAssumptionBuilder
from core.audit.checks import run_checks
from core.audit.rules import decide_verdict
from core.contracts import Claim, ClaimStatus, ClaimType, Verdict
from eval import run_pipeline as rp
from tests.fake_model import FakeModel

ROOT = Path(__file__).resolve().parents[1]
DRAFT = prompt_body((ROOT / "docs/prompts/assumptions.md").read_text("utf-8"))
DIAZ_SMS = "same. bring them thurs"
_AT = "at about 3:50 p.m. on March 11, 2026"
WINDOW = {
    "as_written": _AT,
    "start": "2026-03-11T15:42",
    "end": "2026-03-11T15:58",
    "zone": "phone",
}


def _row(template_id: str, **kw) -> dict:
    base = dict(people=[], accounts=[], handles=[], phones=[], channels=[], quoted_text="",
                count=None, duration=None, window=None)  # fmt: skip
    return {"template_id": template_id, **base, **kw}


# DIAZ's SMS of March 11 (Item 1 Chats!185): a sender row and a message time row, both
# reading only the message's own words.
SENDER_AND_TIME = [
    _row("sender", people=["DIAZ"], phones=["Item 1"], quoted_text=DIAZ_SMS),
    _row("record_time", people=["DIAZ"], phones=["Item 1"], quoted_text=DIAZ_SMS,
         window=WINDOW),
]  # fmt: skip
LONGER = {
    "TAIL": f'DIAZ texted ORLOV "{DIAZ_SMS} with the cash" {_AT}.',
    "HEAD": f'DIAZ texted ORLOV "I have the guns. {DIAZ_SMS}" {_AT}.',
    "EMOJI": f'DIAZ texted ORLOV "{DIAZ_SMS} \U0001f52b" {_AT}.',
    "DOLLARS": f'DIAZ texted ORLOV "{DIAZ_SMS} $$$" {_AT}.',
    "ARROW": f'DIAZ texted ORLOV "{DIAZ_SMS} \u2192" {_AT}.',
    "LONGER_WORD": f'DIAZ texted ORLOV "same. bring them thursday" {_AT}.',
    "QUESTION": f'DIAZ texted ORLOV "{DIAZ_SMS}?" {_AT}.',
    # overseer probe on #354: a message holds the row's words once
    "TWICE_SEMI": f'DIAZ texted ORLOV "{DIAZ_SMS}; {DIAZ_SMS}" {_AT}.',
    "TWICE_SPACE": f'DIAZ texted ORLOV "{DIAZ_SMS} {DIAZ_SMS}" {_AT}.',
    "THRICE": f'DIAZ texted ORLOV "{DIAZ_SMS}, {DIAZ_SMS}, {DIAZ_SMS}" {_AT}.',
}
# A claim with no quote row: a call's time row alone (DIAZ's incoming Item 1 Call Log!10)
CALL_AT = "at about 11:40 p.m. on March 9, 2026"
CALL_ROW = [_row("record_time", people=["ORLOV", "DIAZ"], phones=["Item 1"], channels=["call"],
                 window={"as_written": CALL_AT, "start": "2026-03-09T23:32",
                         "end": "2026-03-09T23:47", "zone": "phone"})]  # fmt: skip
NO_QUOTE_ROW = {
    "CALL_WORDS": f'ORLOV and DIAZ spoke by phone {CALL_AT}, "his call".',
    "CALL_ARROW": f'ORLOV and DIAZ spoke by phone {CALL_AT}, "\u2192".',
}
# A second quote after a lead the filler blanks (overseer ruling on #312's third return):
# glued, spaced or after a colon, its words are read like any other quote's.
BLANKED_LEADS = ["reading", "that read", "which read", "the two", "displayed as",
                 "display name", "the records show", "the log showed"]  # fmt: skip
LEAD_QUOTES = {
    f"LEAD_{i}_{join}": f"DIAZ texted ORLOV \"{DIAZ_SMS}\" {_AT}, {lead}{sep}'with the cash'."
    for i, lead in enumerate(BLANKED_LEADS)
    for join, sep in {"GLUED": "", "SPACED": " ", "COLON": ":"}.items()
}
EXACT = {
    "EXACT": f'DIAZ texted ORLOV "{DIAZ_SMS}" {_AT}.',
    "EXACT_COMMA": f'DIAZ texted ORLOV "{DIAZ_SMS}," {_AT}.',
    "EXACT_CURLY": f"DIAZ texted ORLOV \u201c{DIAZ_SMS}.\u201d {_AT}.",
}


@pytest.fixture(scope="module")
def case03(tmp_path_factory):
    """case03 built as the eval builds it, with these claims in the paragraph of signed gold
    C04."""
    out = tmp_path_factory.mktemp("case03q")
    c04 = next(
        json.loads(line)
        for line in (ROOT / "eval/gold/case03/gold.jsonl").read_text("utf-8").splitlines()
        if '"C04"' in line
    )
    claims = {
        **LONGER,
        **EXACT,
        **NO_QUOTE_ROW,
        **LEAD_QUOTES,
        "CALL_PLAIN": f"ORLOV and DIAZ spoke by phone {CALL_AT}.",
    }
    gold = out / "gold.jsonl"
    gold.write_text(
        "".join(json.dumps({**c04, "claim_id": k, "text": v}) + "\n" for k, v in claims.items()),
        "utf-8",
    )
    saved = rp.gold_path
    rp.gold_path = lambda case: gold
    try:
        conn = rp.build_case("case03", out / "case03.db")
    finally:
        rp.gold_path = saved
    yield conn
    conn.close()


def _audit(conn, claim_id: str, answer: list[dict]):
    pid, text, kind = conn.execute(
        "SELECT paragraph_id, text, claim_type FROM claims WHERE id = ?", (claim_id,)
    ).fetchone()
    filler = LocalAssumptionFiller(FakeModel(json.dumps({"assumptions": answer})), conn,
                                   template=DRAFT)  # fmt: skip
    claim = Claim(id=claim_id, paragraph_id=pid, text=text, claim_type=ClaimType(kind),
                  status=ClaimStatus.ACCEPTED)  # fmt: skip
    made = TemplateAssumptionBuilder(filler).build(claim)
    checks = [r for a in made for r in run_checks(a, conn)]
    return made, checks, decide_verdict(claim, made, [], checks, [], "run:test")


@pytest.mark.parametrize("claim_id", sorted(LONGER))
def test_a_quote_longer_than_the_rows_read_holds_the_claim(case03, claim_id):
    made, _, decision = _audit(case03, claim_id, SENDER_AND_TIME)
    events = [a for a in made if a.template_id == "event" and a.is_core]
    # filler 41: a sender row with part of a quote is refused, and the claim is not tested
    assert events or not made, [a.template_id for a in made]
    assert decision.verdict is Verdict.UNPROVEN


@pytest.mark.usefixtures("any_date_or_length")
@pytest.mark.parametrize("claim_id", sorted(LEAD_QUOTES))
def test_a_second_quote_after_a_blanked_lead_holds_the_claim(case03, claim_id):
    # the glued form was SUPPORTED on main 30970e5 ("..., reading'with the cash'")
    made, _, decision = _audit(case03, claim_id, SENDER_AND_TIME)
    assert decision.verdict is Verdict.UNPROVEN, [a.template_id for a in made]


@pytest.mark.parametrize("claim_id", sorted(EXACT))
def test_the_rows_exact_words_still_stand(case03, claim_id):
    # the control: the claim quotes only what the rows read, its own comma or full stop aside
    made, _, decision = _audit(case03, claim_id, SENDER_AND_TIME)
    assert not [a for a in made if a.template_id == "event"], [a.text for a in made]
    assert decision.verdict is Verdict.SUPPORTED


@pytest.mark.usefixtures("any_date_or_length")
@pytest.mark.parametrize("claim_id", sorted(NO_QUOTE_ROW))
def test_a_quote_no_row_reads_holds_a_claim_with_no_quote_row(case03, claim_id):
    # claim-wide (overseer, 2026-12-20): SUPPORTED on main on the call's time row alone
    made, _, decision = _audit(case03, claim_id, CALL_ROW)
    assert [a for a in made if a.template_id == "event" and a.is_core], [a.text for a in made]
    assert decision.verdict is Verdict.UNPROVEN


def test_the_same_call_claim_with_no_quote_still_stands(case03):
    made, _, decision = _audit(case03, "CALL_PLAIN", CALL_ROW)
    assert not [a for a in made if a.template_id == "event"], [a.text for a in made]
    assert decision.verdict is Verdict.SUPPORTED


@pytest.mark.parametrize(
    ("inner", "unread"),
    [
        (DIAZ_SMS, False),
        (f"{DIAZ_SMS},", False),
        # "?" and "!" change what a message says: held (overseer ruling on #312)
        (f"{DIAZ_SMS}!?", True),
        (f"{DIAZ_SMS}?", True),
        (f"{DIAZ_SMS} - ", False),
        (f"{DIAZ_SMS} \u2019", False),
        ("SAME. Bring them THURS", False),
        (f"{DIAZ_SMS} ok", True),
        (f"{DIAZ_SMS} 2", True),
        (f"{DIAZ_SMS} --", True),
        (f"{DIAZ_SMS} \u00bb", True),
        (f"{DIAZ_SMS} <", True),
        (f"{DIAZ_SMS}\u2026", True),
        ("\u2192", True),
        ("\U0001f52b", True),
        ("   ", False),
    ],
)
def test_what_a_span_may_hold_beside_the_words_read(inner, unread):
    assert _quote_left_unread(inner, [DIAZ_SMS]) is unread


def test_one_occurrence_of_one_rows_words_is_read_per_span():
    # twice the same words, or two rows' words joined in one span, which one record may pass
    assert _quote_left_unread(f"{DIAZ_SMS}; {DIAZ_SMS}", [DIAZ_SMS, DIAZ_SMS]) is True
    assert _quote_left_unread("same. bring them thurs bring them thurs",
                              [DIAZ_SMS, "bring them thurs"]) is True  # fmt: skip
    assert _quote_left_unread("ok thanks", ["ok", "thanks"]) is True
    # the longest that fits is the one read
    assert _quote_left_unread(f"{DIAZ_SMS}.", ["bring them", DIAZ_SMS]) is False


def test_a_span_no_row_reads_holds_whenever_it_holds_anything():
    assert _quote_left_unread("ok", [DIAZ_SMS]) is True
    assert _quote_left_unread("$", []) is True
    assert _quote_left_unread("", []) is False


def test_the_runtime_guard_holds_a_blanked_character_no_read_span_covers(case03, monkeypatch):
    # a tripwire: today every character `_unquoted` blanks lies in a read span, so the guard
    # is reached only when the blanking and the read part, as forced here
    from core.audit import assumption_filler as af

    filler = LocalAssumptionFiller(FakeModel("{}"), case03, template=DRAFT)
    text = f"DIAZ texted ORLOV {_AT}."
    assert filler.unread_words(text, read_quotes=[]) == []
    real = af._unquoted
    monkeypatch.setattr(af, "_unquoted", lambda t: real(t).replace("texted", "      "))
    assert filler.unread_words(text, read_quotes=[]) == ["a quoted phrase no row reads"]
