"""A call claim's words that say which way the call went are read only by a row that reads the
call's direction (filler 23). Claim extraction X6, case03 R009 (2026-12-15): "The call from
Item 1 to DIAZ was placed at about 11:40 p.m. on March 9, 2026." was code-SUPPORTED on a time
row alone, which passed on DIAZ's incoming call; the outgoing call was at 7:40 p.m. local.
Synthetic data only (case03 and case01 generators)."""

import json
import re
from pathlib import Path

import pytest

from core.audit._llm_json import prompt_body
from core.audit.assumption_filler import LocalAssumptionFiller
from core.audit.assumptions import TemplateAssumptionBuilder
from core.audit.checks import run_checks
from core.audit.rules import decide_verdict
from core.contracts import CheckOutcome, Claim, ClaimStatus, ClaimType, Verdict
from eval import run_pipeline as rp
from tests.fake_model import FakeModel

ROOT = Path(__file__).resolve().parents[1]
DRAFT = prompt_body((ROOT / "docs/prompts/assumptions.md").read_text("utf-8"))
R009 = "The call from Item 1 to DIAZ was placed at about 11:40 p.m. on March 9, 2026."
WINDOW = {
    "as_written": "at about 11:40 p.m. on March 9, 2026",
    "start": "2026-03-09T23:32",
    "end": "2026-03-09T23:47",
    "zone": "phone",
}


def _row(template_id: str, **kw) -> dict:
    base = dict(people=[], accounts=[], handles=[], phones=[], channels=[], quoted_text="",
                count=None, duration=None, window=None)  # fmt: skip
    return {"template_id": template_id, **base, **kw}


# The X6 model's whole answer for R009: one time row for a call with DIAZ on Item 1.
R009_ANSWER = [_row("record_time", people=["DIAZ"], phones=["Item 1"], channels=["call"],
                    window=WINDOW)]  # fmt: skip
# The same row with both sides named, as a claim that names both gets it.
BOTH = [_row("record_time", people=["ORLOV", "DIAZ"], phones=["Item 1"], channels=["call"],
             window=WINDOW)]  # fmt: skip


# Grok review on 3f4f197 (#312, round 1): wordings that name who placed the call far from
# "call", as "call(s) of" a side, or with an arrow between the sides.
_AT = "at about 11:40 p.m. on March 9, 2026"
_BY = f"The call between ORLOV and DIAZ {_AT} had been by"
GROK_1 = {
    "BY_FAR": f"The call between ORLOV and DIAZ {_AT} had been by ORLOV.",
    "ONE_BY": f"The call between ORLOV and DIAZ {_AT} was one by ORLOV.",
    "ONE_BY_PHONE": f"The call between ORLOV and DIAZ {_AT} was one by Item 1.",
    "CALL_OF": f"The call of ORLOV with DIAZ was {_AT}.",
    "ARROW": f"The ORLOV\u2192DIAZ call was {_AT}.",
    "ASCII_ARROW": f"The ORLOV -> DIAZ call was {_AT}.",
    "FAT_ARROW": f"The ORLOV => DIAZ call was {_AT}.",
    "GT": f"The ORLOV > DIAZ call was {_AT}.",
    "LT": f"The DIAZ < ORLOV call was {_AT}.",
    # Grok review on 3c3794a: a side written as a number, or as a side's line
    "BY_PAREN_NUMBER": f"The call between ORLOV and DIAZ {_AT} had been by (718) 555-0111.",
    "BY_DASH_NUMBER": f"The call between ORLOV and DIAZ {_AT} had been by 718-555-0111.",
    "BY_DOT_NUMBER": f"The call between ORLOV and DIAZ {_AT} had been by 718.555.0111.",
    "CALL_OF_PAREN_NUMBER": f"The call of (718) 555-0111 with DIAZ was {_AT}.",
    "CALL_OF_DASH_NUMBER": f"The call of 718-555-0111 with DIAZ was {_AT}.",
    "BY_PHONE_NUMBER_OF": f"{_BY} the phone number of ORLOV.",
    "BY_NUMBER_OF": f"{_BY} the number of ORLOV.",
    "BY_CELL_PHONE_OF": f"{_BY} the cell phone of ORLOV.",
    "BY_LINE_OF": f"{_BY} the line of ORLOV.",
    "BY_MOBILE_OF": f"{_BY} the mobile of ORLOV.",
    "BY_TELEPHONE_OF": f"{_BY} the telephone of ORLOV.",
    "CALL_OF_PHONE_OF": f"The call of the phone of ORLOV with DIAZ was {_AT}.",
    "ARROW_TO_NUMBER": f"The ORLOV -> (718) 555-0111 call was {_AT}.",
    # Grok review on 0c6cfa4 (round 3): two-word line nouns, a pronoun after "of", a side in
    # brackets or quotes
    "BY_MOBILE_NUMBER_OF": f"{_BY} the mobile number of ORLOV.",
    "BY_CELL_NUMBER_OF": f"{_BY} the cell number of ORLOV.",
    "BY_TELEPHONE_NUMBER_OF": f"{_BY} the telephone number of ORLOV.",
    "BY_PHONE_LINE_OF": f"{_BY} the phone line of ORLOV.",
    "BY_CONTACT_NUMBER_OF": f"{_BY} the contact number of ORLOV.",
    "BY_CELL_OF": f"{_BY} the cell of ORLOV.",
    "BY_LINE_OF_HIS": f"{_BY} the line of his.",
    "BY_PHONE_OF_HERS": f"{_BY} the phone of hers.",
    "BY_NUMBER_OF_HIM": f"{_BY} the number of him.",
    "BY_BRACKETS": f"{_BY} [ORLOV].",
    "BY_CURLY_QUOTES": f"{_BY} \u201cORLOV\u201d.",
    "CALL_OF_BRACKETS": f"The call of [ORLOV] with DIAZ was {_AT}.",
    "ARROW_TO_BRACKETS": f"The ORLOV -> [DIAZ] call was {_AT}.",
    # the closed list (overseer, after Grok's third round): wordings no list above names
    "CALLER_NOUN": f"The call between ORLOV (the caller) and DIAZ was {_AT}.",
    "INITIATED": f"The call ORLOV initiated with DIAZ was {_AT}.",
    "GUILLEMET": f"The ORLOV \u00bb DIAZ call was {_AT}.",
    "ON_BEHALF": f"The call between ORLOV and DIAZ {_AT} was on behalf of ORLOV.",
}
# Overseer probe on 5eb8860 (2026-12-16): a side's own call with a clock time, date or number
# between the possessive and "call", and message verbs beside a call row with no message row
PROBE = {
    # Claude review on #312 (round 1 of the possessive class): a bare apostrophe, and a
    # possessive that ends the clause, on case03's own sides
    "OWN_BARE_APOSTROPHE": f"ORLOV' call with DIAZ was {_AT}.",
    "OWN_CLAUSE_END": f"The call with DIAZ {_AT} was ORLOV's.",
    # Claude duet on 7a6b5f6: a misspelled "whose" with a determiner before "call"
    "WHOS_ONE_CALL": f"ORLOV, who's one call with DIAZ was {_AT}.",
    "WHOS_ONE_CALL_B": f"ORLOV is the one who's one call with DIAZ was {_AT}.",
    "WHOS_THAT_CALL": f"ORLOV, who's that call with DIAZ was {_AT}.",
    "ITS_ONE_CALL": f"Item 1 and it's one call with DIAZ were {_AT}.",
    "OWN_CLOCK": f"ORLOV's 11:40 p.m. phone call with DIAZ was {_AT}.",
    "OWN_DATE": f"ORLOV's March 9 call with DIAZ was {_AT}.",
    "OWN_DATE_YEAR": f"ORLOV's March 9, 2026 call with DIAZ was {_AT}.",
    "OWN_ORDINAL": f"ORLOV's second call with DIAZ was {_AT}.",
    "HIS_CLOCK": f"The call between ORLOV and DIAZ {_AT} was his 11:40 p.m. call.",
    "SENT": f"ORLOV sent DIAZ a call {_AT}.",
    "TEXTED": f"ORLOV texted DIAZ a call {_AT}.",
    "WROTE": f"ORLOV wrote DIAZ a call {_AT}.",
    "MESSAGED": f"ORLOV messaged DIAZ a call {_AT}.",
    "SENDS": f"ORLOV sends DIAZ a call {_AT}.",
    # re-probe on 8ba3c38: a side's possessive standing alone, closed by punctuation
    "OWN_ALONE": f"A call {_AT}, ORLOV's, was with DIAZ.",
    "OWN_BRACKETED": f"A call with DIAZ (ORLOV's) {_AT}.",
    "OWN_AT_END": f"A call with DIAZ {_AT}, ORLOV's.",
    # Claude duet on be8aeb3: a preposition that names who received the call
    "INTO": f"A call into DIAZ was {_AT}.",
    "INTO_THE": f"The call into DIAZ was {_AT}.",
    "ONTO": f"A call onto DIAZ's line was {_AT}.",
    "FOR": f"A call for DIAZ was {_AT}.",
    "IN_TO": f"A call in to DIAZ was {_AT}.",
    "THROUGH_TO": f"A call through to DIAZ was {_AT}.",
    "OVER_TO": f"A call over to DIAZ was {_AT}.",
    "UNTO": f"A call unto DIAZ was {_AT}.",
    "TOWARD": f"A call toward DIAZ was {_AT}.",
    # Claude duet on 628ede1: "whose call" is a side's own call
    "WHOSE_ONE": f"ORLOV is the one whose call with DIAZ was {_AT}.",
    "WHOSE_COMMA": f"ORLOV, whose phone call with DIAZ was {_AT}.",
    # Claude duet on 162406d: a call verb with a word between it and a device side, and
    # overseer run 11: a call verb after a subject that is no side
    "ALSO_PHONES_WHOM": f"The call {_AT} was with DIAZ, whom Item 1 also phones.",
    "ALSO_PHONES_WHO": f"The call {_AT} was with DIAZ, who Item 1 also phones.",
    "WHOM_THE_USER_PHONES": f"A call {_AT} was with DIAZ, whom the user phones.",
    "WHOM_THE_OWNER_CALLS": f"The call {_AT} was with DIAZ, whom the owner also calls.",
    "WHOM_THEY_DM": f"The call {_AT} was with DIAZ, whom they dm.",
    # Claude duet on d5c08af: other apostrophe marks, and a possessive far from its "call"
    "OWN_LEFT_QUOTE": f"ORLOV\u2018s call with DIAZ was {_AT}.",
    "OWN_ACUTE": f"ORLOV\u00b4s call with DIAZ was {_AT}.",
    "OWN_BACKTICK": f"ORLOV\u0060s call with DIAZ was {_AT}.",
    "OWN_PRIME": f"DIAZ\u2032s call with ORLOV was {_AT}.",
    "OWN_FULLWIDTH": f"ORLOV\uff07s call with DIAZ was {_AT}.",
    "OWN_LEFT_QUOTE_PLURAL": f"REYES\u2018 call with DIAZ was {_AT}.",
    "OWN_SIX_WORDS": (
        "At about 11:40 p.m. on March 9, 2026, ORLOV's late night eastern time cell phone call "
        "with DIAZ was logged."
    ),
    "OWN_SIX_WORDS_B": f"ORLOV's one late night Monday evening phone call with DIAZ was {_AT}.",
    # Claude duet on 76f98b2: "who's"/"it's" right before a call are misspelt possessives
    "WHOS_COMMA": f"ORLOV, who's call with DIAZ was {_AT}.",
    "WHOS_ONE": f"ORLOV is the one who's call with DIAZ was {_AT}.",
    "WHOS_CURLY": f"ORLOV, who\u2019s call with DIAZ was {_AT}.",
    "ITS_MISSPELT": f"Item 1 and it's call with DIAZ were {_AT}.",
}
# overseer probe run 4 on 0fa1047: a word beside a side that is not a neutral link; some are
# refused outright (no assumption made), the rest keep an event
PROBE_4 = {
    "DID_TELEPHONE": f"ORLOV did telephone DIAZ {_AT}.",
    "DOES_TELEPHONE": f"ORLOV does telephone DIAZ {_AT}.",
    "WHO_DID": f"It was ORLOV who did telephone DIAZ {_AT}.",
    "DID_ALSO_PHONE": f"ORLOV did also phone DIAZ {_AT}.",
    "DID_THEN_CALL": f"ORLOV did then call DIAZ {_AT}.",
    "DID_CONTACT": f"ORLOV did also contact DIAZ by telephone {_AT}.",
    "DID_SPLIT": f"ORLOV did, {_AT}, phone DIAZ.",
    "THEN_PHONES": f"ORLOV then phones DIAZ {_AT}.",
    "HAD_DIAZ": f"ORLOV had DIAZ telephone {_AT}.",
    "DID_THE_CALL": f"ORLOV did the phone call with DIAZ {_AT}.",
    "AT_SIDE": f"A call at DIAZ was {_AT}.",
    "ON_SIDE": f"A call on DIAZ was {_AT}.",
    "THROUGH_SIDE": f"A call through DIAZ was {_AT}.",
    "THEN_SIDE": f"A phone call, ORLOV then DIAZ, was {_AT}.",
    # overseer real-path probe on 47377c6: a unit with no number (a length no row tests; the
    # call lasted 112 seconds) and a bare ordinal "second"
    "FOR_HOURS": f"ORLOV and DIAZ spoke on the phone for hours {_AT}.",
    "HOURS_AND_HOURS": f"ORLOV and DIAZ spoke on the phone for hours and hours {_AT}.",
    "FOR_MINUTES": f"ORLOV and DIAZ spoke on the phone for minutes {_AT}.",
    "HOURS_LONG": f"ORLOV and DIAZ had an hours-long call {_AT}.",
    "HAD_IT_SECOND": f"ORLOV was the one who had the call with DIAZ {_AT}; DIAZ had it second.",
    # overseer real-path probe on 4ca3555: a span word outside the kept window
    "UNTIL_MORNING": f"ORLOV and DIAZ spoke on the phone {_AT} until morning.",
    "THROUGH_THE_NIGHT": f"ORLOV and DIAZ spoke on the phone {_AT} through the night.",
    "TILL_DAWN": f"ORLOV and DIAZ spoke on the phone {_AT} till dawn.",
}
# direction-free forms that still stand beside the time row
FREE = {
    "ON_THE_PHONE": f"ORLOV and DIAZ spoke on the phone {_AT}.",
    "THEY_SPOKE": f"ORLOV and DIAZ had a call {_AT} (EDT); they spoke by telephone.",
    "HAD_A_CALL_WITH": f"ORLOV had a call with DIAZ {_AT}.",
    # a device side's own neutral words: where its records are, and that it keeps them
    "DEVICE_LOGGED": f"Item 1 logged a call with DIAZ {_AT}.",
    "ON_DEVICE": f"On Item 1, a call with DIAZ was logged {_AT}.",
}

# validation overseer probe, 2026-12-17 to 19: words each on the closed list, in a sentence of
# no listed shape ("an app call" is no named app's call; "a Friday" is a weekday no row reads
# beside the call row). Held by the sentence shape alone (`_DIRECTION_FREE_SHAPES_RE`).
SHAPE = {
    "APP_CALL": f"ORLOV and DIAZ had an app call {_AT}.",
    "ON_THE_APP": f"ORLOV and DIAZ had a call on the app {_AT}.",
    "MESSENGER_SERVICE": f"ORLOV and DIAZ had a messenger service call {_AT}.",
    "A_FRIDAY": f"ORLOV and DIAZ spoke by phone {_AT}, a Friday.",
    "IN_THE_ZONE": f"ORLOV and DIAZ spoke by phone {_AT} in the Pacific zone.",
}

# Claude duet on dc4c5a6: quoted words are blanked before either list reads the claim, so
# beside call rows with no row that reads a quote, a quote is a part no check reads.
QUOTED = {
    "QUOTED_POSSESSIVE": f'ORLOV had a "ORLOV\'s" call with DIAZ {_AT}.',
    "QUOTED_TAIL": f'The call between ORLOV and DIAZ was {_AT}, "ORLOV\'s call".',
    "CURLY_HIS_CALL": f"ORLOV had a call with DIAZ {_AT}, \u201chis call\u201d.",
    "SINGLE_HIS_CALL": f"ORLOV had a call with DIAZ {_AT}, 'his call'.",
    "QUOTED_FROM": f'ORLOV and DIAZ spoke by phone {_AT}, "from ORLOV".',
}

# Claude duet on 3ef246f: a quote row that reads only part of a quote leaves the rest unread
DIAZ_SMS = "same. bring them thurs"
BOTH_AND_SENDER = [*BOTH, _row("sender", people=["DIAZ"], phones=["Item 1"],
                               quoted_text=DIAZ_SMS)]  # fmt: skip
PART_QUOTED = {
    "PART_CALLED": f'ORLOV and DIAZ spoke by phone {_AT}, "ORLOV called DIAZ. {DIAZ_SMS}".',
    "PART_HIS_CALL": f'ORLOV and DIAZ spoke by phone {_AT}, "his call, {DIAZ_SMS}".',
    "PART_FROM": f'ORLOV and DIAZ spoke by phone {_AT}, "from ORLOV: {DIAZ_SMS}".',
    "PART_POSSESSIVE": f'ORLOV and DIAZ spoke by phone {_AT}, "ORLOV\'s call; {DIAZ_SMS}".',
}
WHOLE_QUOTED = f'ORLOV and DIAZ spoke by phone {_AT}, "{DIAZ_SMS}".'
# Claude duet on 1d93e2b: the read fails closed, so a symbol no row reads holds the claim
SYMBOL_ALONE = {
    "ARROW_ALONE": f'ORLOV and DIAZ spoke by phone {_AT}, "\u2192".',
    "GUN_ALONE": f'ORLOV and DIAZ spoke by phone {_AT}, "\U0001f52b".',
}
SYMBOL_AFTER = {
    "GUN_AFTER": f'ORLOV and DIAZ spoke by phone {_AT}, "{DIAZ_SMS} \U0001f52b".',
    "DOLLARS_AFTER": f'ORLOV and DIAZ spoke by phone {_AT}, "{DIAZ_SMS} $$$".',
    "ARROW_AFTER": f'ORLOV and DIAZ spoke by phone {_AT}, "{DIAZ_SMS} \u2192".',
    # a message holds the row's words once (overseer probe on #354)
    "TWICE_AFTER": f'ORLOV and DIAZ spoke by phone {_AT}, "{DIAZ_SMS}; {DIAZ_SMS}".',
}
WHOLE_COMMA = f'ORLOV and DIAZ spoke by phone {_AT}, "{DIAZ_SMS},".'
# Claude duet on 5db49b6 (third return; overseer ruling: tests built from parts): every lead
# the filler blanks before it pairs quotes, with the quote glued to it, after a space or after
# a colon. A glued straight quote is paired only once its lead is blanked.
BLANKED_LEADS = ["reading", "that read", "which read", "the two", "displayed as",
                 "display name", "the records show", "the log showed"]  # fmt: skip
QUOTE_JOINS = {"GLUED": "", "SPACED": " ", "COLON": ":"}
LEAD_QUOTES = {
    f"LEAD_{i}_{join}": f"ORLOV and DIAZ spoke by phone {_AT}, {lead}{sep}'from ORLOV'."
    for i, lead in enumerate(BLANKED_LEADS)
    for join, sep in QUOTE_JOINS.items()
}


@pytest.fixture(scope="module")
def case03(tmp_path_factory):
    """case03 built as the eval builds it, with R009 (and a direction-free control) as the
    case's claims, in the paragraph of signed gold C04."""
    out = tmp_path_factory.mktemp("case03")
    c04 = next(
        json.loads(line)
        for line in (ROOT / "eval/gold/case03/gold.jsonl").read_text("utf-8").splitlines()
        if '"C04"' in line
    )
    claims = {
        "R009": R009,
        "SPOKE": "ORLOV and DIAZ spoke by phone at about 11:40 p.m. on March 9, 2026.",
        "HIS": "DIAZ's call with ORLOV was at about 11:40 p.m. on March 9, 2026.",
        "BETWEEN": "The call between ORLOV and DIAZ was at about 11:40 p.m. on March 9, 2026.",
        **GROK_1,
        **PROBE,
        **PROBE_4,
        **FREE,
        **SHAPE,
        **QUOTED,
        **PART_QUOTED,
        "WHOLE_QUOTED": WHOLE_QUOTED,
        **SYMBOL_ALONE,
        **SYMBOL_AFTER,
        "WHOLE_COMMA": WHOLE_COMMA,
        **LEAD_QUOTES,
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


def test_r009_a_call_placed_the_other_way_never_makes_the_claim_supported(case03):
    made, checks, decision = _audit(case03, "R009", R009_ANSWER)
    (time,) = [r for r in checks if r.check_name == "time"]
    # the time check still passes, on DIAZ's incoming call at 23:39 EDT ...
    assert time.outcome is CheckOutcome.PASS
    assert time.record_ids == ("call:item1:Call Log!10",)
    direction = case03.execute(
        "SELECT direction FROM calls WHERE id = 'call:item1:Call Log!10'"
    ).fetchone()[0]
    assert direction == "incoming"
    # ... but "from Item 1 to DIAZ was placed" says which way, and no row reads that
    events = [a for a in made if a.template_id == "event" and a.is_core]
    assert events, [a.template_id for a in made]
    assert decision.verdict is Verdict.UNPROVEN


def test_a_direction_free_call_claim_still_passes_on_its_time_row(case03):
    # the control: "spoke by phone" says nothing of who called, so the time row reads it all
    made, _, decision = _audit(case03, "SPOKE", BOTH)
    assert not [a for a in made if a.template_id == "event"], [a.text for a in made]
    assert decision.verdict is Verdict.SUPPORTED


def test_a_side_s_own_call_says_who_placed_it(case03):
    # "DIAZ's call": DIAZ placed it, which a time row does not read
    made, _, decision = _audit(case03, "HIS", BOTH)
    assert [a for a in made if a.template_id == "event" and a.is_core]
    assert decision.verdict is Verdict.UNPROVEN


@pytest.mark.parametrize("claim_id", sorted(GROK_1) + sorted(PROBE))
@pytest.mark.usefixtures("any_date_or_length")
def test_who_placed_the_call_said_anywhere_in_the_claim_holds_it(case03, claim_id):
    # Grok review on 3f4f197: each of these names who placed the call; the time row passes on
    # DIAZ's incoming call, so the claim must keep its event and stay unproven
    made, _, decision = _audit(case03, claim_id, BOTH)
    assert [a for a in made if a.template_id == "event" and a.is_core], [a.text for a in made]
    assert decision.verdict is Verdict.UNPROVEN


@pytest.mark.usefixtures("any_date_or_length")
@pytest.mark.parametrize("claim_id", sorted(PROBE_4))
def test_a_word_beside_a_side_that_is_no_neutral_link_holds_the_claim(case03, claim_id):
    made, _, decision = _audit(case03, claim_id, BOTH)
    assert not made or [a for a in made if a.template_id == "event" and a.is_core], [
        a.text for a in made
    ]
    assert decision.verdict is Verdict.UNPROVEN


def test_a_call_between_both_sides_still_passes_on_its_time_row(case03):
    made, _, decision = _audit(case03, "BETWEEN", BOTH)
    assert not [a for a in made if a.template_id == "event"], [a.text for a in made]
    assert decision.verdict is Verdict.SUPPORTED


@pytest.mark.parametrize("claim_id", sorted(FREE))
@pytest.mark.usefixtures("any_date_or_length")
def test_a_direction_free_form_stands_beside_its_time_row(case03, claim_id):
    made, _, decision = _audit(case03, claim_id, BOTH)
    assert not [a for a in made if a.template_id == "event"], [a.text for a in made]
    assert decision.verdict is Verdict.SUPPORTED


@pytest.mark.usefixtures("any_date_or_length")
@pytest.mark.parametrize("claim_id", sorted(SHAPE))
def test_a_call_sentence_of_no_listed_shape_holds_the_claim(case03, claim_id):
    made, _, decision = _audit(case03, claim_id, BOTH)
    assert [a for a in made if a.template_id == "event" and a.is_core], [a.text for a in made]
    assert decision.verdict is Verdict.UNPROVEN


@pytest.mark.usefixtures("any_date_or_length")
@pytest.mark.parametrize("claim_id", sorted(QUOTED))
def test_quoted_words_beside_a_call_row_alone_hold_the_claim(case03, claim_id):
    made, _, decision = _audit(case03, claim_id, BOTH)
    assert [a for a in made if a.template_id == "event" and a.is_core], [a.text for a in made]
    assert decision.verdict is Verdict.UNPROVEN


@pytest.mark.usefixtures("any_date_or_length")
@pytest.mark.parametrize("claim_id", sorted(PART_QUOTED))
def test_a_quote_a_row_reads_only_in_part_holds_the_claim(case03, claim_id):
    made, _, decision = _audit(case03, claim_id, BOTH_AND_SENDER)
    assert [a for a in made if a.template_id == "event" and a.is_core], [a.text for a in made]
    assert decision.verdict is Verdict.UNPROVEN


@pytest.mark.usefixtures("any_date_or_length")
@pytest.mark.parametrize("claim_id", ["WHOLE_QUOTED", "WHOLE_COMMA"])
def test_a_quote_whose_writer_the_claim_does_not_name_holds_the_claim(case03, claim_id):
    # "ORLOV and DIAZ spoke by phone ..., (quote)" says nobody wrote the words, so the model's
    # sender row, which reads the quote whole, is refused (filler 41). Up to filler 40 it was kept,
    # and a text message of DIAZ's supported what two people are said to have spoken.
    made, _, decision = _audit(case03, claim_id, BOTH_AND_SENDER)
    assert not [a for a in made if a.template_id == "sender"], [a.text for a in made]
    assert [a for a in made if a.template_id == "event" and a.is_core], [a.text for a in made]
    assert decision.verdict is Verdict.UNPROVEN


@pytest.mark.usefixtures("any_date_or_length")
@pytest.mark.parametrize("claim_id", sorted(SYMBOL_ALONE))
def test_a_quoted_symbol_no_row_reads_holds_the_claim(case03, claim_id):
    # held at 3ef246f, SUPPORTED at 1d93e2b on the time row alone (Claude duet on 1d93e2b)
    made, _, decision = _audit(case03, claim_id, BOTH)
    assert [a for a in made if a.template_id == "event" and a.is_core], [a.text for a in made]
    assert decision.verdict is Verdict.UNPROVEN


@pytest.mark.usefixtures("any_date_or_length")
@pytest.mark.parametrize("claim_id", sorted(SYMBOL_AFTER))
def test_a_symbol_beside_the_words_a_row_reads_holds_the_claim(case03, claim_id):
    made, _, decision = _audit(case03, claim_id, BOTH_AND_SENDER)
    assert [a for a in made if a.template_id == "event" and a.is_core], [a.text for a in made]
    assert decision.verdict is Verdict.UNPROVEN


def test_the_direction_free_shapes_are_a_closed_list():
    from core.audit import assumption_filler as f

    def shape(text: str, typed: list[tuple[str, str]]) -> str:
        spans = []
        for words, kind in typed:
            start = text.index(words)
            spans.append((start, start + len(words), kind))
        dates = [(*m.span(), "T") for rx in (f._DATE_RE, f._TIME_RE, f._YEAR_RE)
                 for m in rx.finditer(text)]  # fmt: skip
        return f._call_shape(text, dates + spans)

    free = {
        # the six replayed claims that reach this gate (ios15, v5, X6 case04), as shapes
        "On April 30, 2023, the TARGET PHONE had eight Telegram calls with SUBJECT-2.": [
            ("TARGET PHONE", "S"), ("Telegram", "A"), ("SUBJECT-2", "S")],
        "The TARGET PHONE logged four calls with (919) 321-9828 on July 7, 2024.": [
            ("TARGET PHONE", "S"), ("(919) 321-9828", "S")],
        "On March 12, 2026, FERRO and OKAFOR spoke by phone.": [("FERRO", "S"), ("OKAFOR", "S")],
        "The March 12, 2026 phone call between FERRO and OKAFOR lasted about ten minutes.": [
            ("FERRO", "S"), ("OKAFOR", "S"), ("ten minutes", "L")],
        **{text: [("ORLOV", "S"), ("DIAZ", "S")] for text in (
            f"ORLOV and DIAZ spoke on the phone {_AT}.", f"ORLOV had a call with DIAZ {_AT}.",
            f"The call between ORLOV and DIAZ was {_AT}.",
        )},
        f"On Item 1, a call with DIAZ {_AT}.": [("Item 1", "S"), ("DIAZ", "S")],
    }  # fmt: skip
    for text, typed in free.items():
        assert f._DIRECTION_FREE_SHAPES_RE.fullmatch(shape(text, typed)), (text, shape(text, typed))
    sides = [("ORLOV", "S"), ("DIAZ", "S")]
    held = [
        f"The call between ORLOV and DIAZ {_AT} had been by ORLOV.",
        f"ORLOV's call with DIAZ was {_AT}.",
        f"ORLOV and DIAZ had an app call {_AT}.",
        f"ORLOV and DIAZ had several calls {_AT}.",
        f"ORLOV and DIAZ spoke on the phone {_AT} until morning.",
        f"ORLOV and DIAZ spoke by phone {_AT}. ORLOV dialed.",
    ]
    for text in held:
        assert not f._DIRECTION_FREE_SHAPES_RE.fullmatch(shape(text, sides)), text


def test_the_direction_free_list_is_closed():
    from core.audit import assumption_filler as f

    assert not f._CALL_FREE_WORDS & f._CALL_DIRECTION_WORDS
    assert not f._CALL_FREE_WORDS & {"by", "of", "his", "her", "him", "he", "she", "own", "caller"}
    # words that can name who received the call (Claude duet on be8aeb3)
    assert not f._CALL_FREE_WORDS & {"into", "onto", "for", "unto", "toward", "towards"}
    # a relative pronoun that owns the call (Claude duet on 628ede1)
    assert "whose" not in f._CALL_FREE_WORDS
    # list pass after the Claude duet on 162406d: a word that is mostly a call verb is off
    # the list; the nouns kept ("contact", "text", "message", "line") are read as verbs
    # after a subject (`_CALL_DIRECTION_PHRASE_RE`)
    assert not f._CALL_FREE_WORDS & {"phones", "dm", "dms", "calls", "rings", "dials"}
    # a detached possessive "s" is never plain (Claude duet on d5c08af); no other contraction
    # leftover is on the list
    assert not f._CALL_FREE_WORDS & {"s", "t", "d", "ll", "re", "ve", "m"}
    for mark in "\u2018\u00b4\u0060\u2032\uff07\u02bc":
        assert f._apostrophes(f"ORLOV{mark}s call") == "ORLOV's call", mark
    assert f._apostrophes("\u2018ok\u2019 O\u2018Brien") == "\u2018ok' O\u2018Brien"
    # a possessive reads its call anywhere in the clause, never past its end
    assert f._CALL_DIRECTION_PHRASE_RE.search("ORLOV's one late night Monday evening phone call")
    assert f._CALL_DIRECTION_PHRASE_RE.search("ORLOV's 11:40 p.m. late call")
    assert not f._CALL_DIRECTION_PHRASE_RE.search("ORLOV's phone. A call with DIAZ")
    # a contraction before an article stays a contraction (Claude duet on 76f98b2)
    assert "it's" not in f._CALL_FREE_WORDS
    for text in ("it's a short call", "who's the caller", "there's a call log", "it's call log"):
        assert not f._CALL_DIRECTION_PHRASE_RE.search(text), text
    for word in ("who's", "it's", "there's", "that's", "here's", "what's", "where's", "he's"):
        assert f._CALL_DIRECTION_PHRASE_RE.search(f"ORLOV, {word} call with DIAZ"), word
    for verb in ("contact", "text", "message", "call", "phone"):
        assert f._CALL_DIRECTION_PHRASE_RE.search(f"DIAZ, whom they {verb}."), verb
    for noun in ("that call", "which call", "their contact", "the user's text", "user call logs"):
        assert not f._CALL_DIRECTION_PHRASE_RE.search(noun), noun
    # "for" stays plain only before a length
    assert f._DIRECTION_FREE_CALL_RE.search("they spoke for about two minutes")
    assert not f._DIRECTION_FREE_CALL_RE.search("a call for DIAZ at 9 p.m.")


# Overseer probe on 5eb8860: a kept range is blanked when it holds nothing past what code
# reads, so a range a model keeps long ("11:40 p.m. phone call with DIAZ was on March 9, 2026")
# took the "call" away from "ORLOV's" before it, and the claim passed on DIAZ's incoming call.
RANGE_SWALLOW = {
    "R_CALL_IN_RANGE": (
        "ORLOV's 11:40 p.m. phone call with DIAZ was on March 9, 2026.",
        "11:40 p.m. phone call with DIAZ was on March 9, 2026",
    ),
    "R_SIDE_IN_RANGE": (
        "On March 9, 2026, ORLOV's 11:40 p.m. phone call with DIAZ was logged.",
        "On March 9, 2026, ORLOV's 11:40 p.m.",
    ),
}


@pytest.fixture(scope="module")
def case03_ranges(tmp_path_factory):
    out = tmp_path_factory.mktemp("case03r")
    c04 = next(
        json.loads(line)
        for line in (ROOT / "eval/gold/case03/gold.jsonl").read_text("utf-8").splitlines()
        if '"C04"' in line
    )
    gold = out / "gold.jsonl"
    gold.write_text(
        "".join(
            json.dumps({**c04, "claim_id": k, "text": v[0]}) + "\n"
            for k, v in RANGE_SWALLOW.items()
        ),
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


@pytest.mark.parametrize("claim_id", sorted(RANGE_SWALLOW))
def test_a_kept_range_never_hides_a_sides_own_call(case03_ranges, claim_id):
    answer = [_row("record_time", people=["ORLOV", "DIAZ"], phones=["Item 1"], channels=["call"],
                   window={**WINDOW, "as_written": RANGE_SWALLOW[claim_id][1]})]  # fmt: skip
    made, checks, decision = _audit(case03_ranges, claim_id, answer)
    assert [r.outcome for r in checks if r.check_name == "time"] == [CheckOutcome.PASS]
    assert [a for a in made if a.template_id == "event" and a.is_core], [a.text for a in made]
    assert decision.verdict is Verdict.UNPROVEN


def test_only_a_neutral_link_stands_beside_a_side():
    # overseer probe run 4 on 0fa1047: a structure, not a list of call verbs
    from core.audit.assumption_filler import _unlinked_side_words

    def words(text: str) -> list[str]:
        sides = [(m.start(), m.end()) for m in re.finditer(r"ORLOV|DIAZ|REYES", text)]
        return _unlinked_side_words(text, sides)

    assert words("ORLOV did the phone call with DIAZ.") == ["did"]
    assert words("A call at DIAZ was made.") == ["at"]
    assert words("A call, ORLOV then DIAZ.") == ["then", "then"]
    assert words("A call, ORLOV for DIAZ.") == ["for"]
    assert words("ORLOV ran into DIAZ.") == ["ran", "into"]
    for text in (
        "ORLOV and DIAZ spoke by phone.",
        "The call between ORLOV and DIAZ was short.",
        "ORLOV had a call with DIAZ.",
        "The call between ORLOV and DIAZ lasted about ten minutes.",
        "The call between ORLOV and DIAZ for about ten minutes.",
        "ORLOV's call log and his WhatsApp contact DIAZ.",
        "A call (ORLOV, DIAZ).",
        "The number DIAZ, with ORLOV.",
    ):
        assert words(text) == [], text


def test_a_device_side_is_a_side_with_its_own_neutral_words():
    # Claude duet on 162406d: "whom Item 1 also phones" passed, as device sides were not read
    from core.audit.assumption_filler import _unlinked_side_words

    def words(text: str) -> list[str]:
        sides = [(m.start(), m.end()) for m in re.finditer(r"DIAZ", text)]
        devices = [(m.start(), m.end()) for m in re.finditer(r"Item 1|TARGET PHONE", text)]
        return _unlinked_side_words(text, sides, devices)

    assert words("A call with DIAZ, whom Item 1 also phones.") == ["whom", "also"]
    assert words("Item 1 then called DIAZ.") == ["called", "then"]
    for text in (
        "The TARGET PHONE logged four calls with DIAZ.",
        "On Item 1, a call with DIAZ.",
        "The TARGET PHONE had five calls with DIAZ.",
        "Item 1's call log shows a call with DIAZ.",
    ):
        assert words(text) == [], text


def test_a_call_verb_after_a_word_beside_a_count_row_is_unread():
    # Claude duet on 162406d: "calls" stays plain beside a count row ("three calls"), but not
    # as a verb after a side and "also"
    from core.audit.assumption_filler import plain_tokens

    count = {"call", "count"}
    assert plain_tokens("was with      , whom        also calls.", None, count)
    assert plain_tokens("had three calls with       .", None, count) == []
    assert plain_tokens("the calls between them", None, count) == []


def test_a_unit_with_no_number_is_no_length_a_row_tests():
    from core.audit.assumption_filler import _BARE_UNIT_RE

    def bare(text: str) -> list[str]:
        return [m.group(0) for m in _BARE_UNIT_RE.finditer(text)]

    assert bare("spoke for hours and hours") == ["hours", "hours"]
    assert bare("an hours-long call") == ["hours"]
    assert bare("DIAZ had it second") == ["second"]
    assert bare("they spoke for days") == ["for days"]
    assert bare("a call on Sunday, March 9") == []


def test_a_span_word_is_read_only_inside_the_kept_window(case03):
    f = LocalAssumptionFiller(FakeModel(json.dumps({"assumptions": []})), case03, template=DRAFT)
    # "through" inside the kept window is the window's end, blanked with it
    ranged = "From March 9 through March 12, 2026, ORLOV and DIAZ spoke by phone."
    assert "through" not in f.unread_words(ranged, ["March 9 through March 12, 2026"], {"call"})
    # outside it, how long the call went on, which no row reads
    for text, word in (
        (f"ORLOV and DIAZ spoke on the phone {_AT} until morning.", "until"),
        (f"ORLOV and DIAZ spoke on the phone {_AT} through the night.", "through"),
        (f"ORLOV and DIAZ spoke on the phone {_AT}, since then nightly.", "since"),
    ):
        assert word in f.unread_words(text, [_AT.removeprefix("at ")], {"call"}), text


def test_message_verbs_are_plain_only_beside_a_row_that_reads_messages(case03):
    # Claude duet on 628ede1: a quote or message-count row reads a message's verbs; beside
    # call rows alone they are words no check reads
    f = LocalAssumptionFiller(FakeModel(json.dumps({"assumptions": []})), case03, template=DRAFT)
    text = f'"On my way" was texted between ORLOV and DIAZ, who spoke by phone {_AT}.'
    raws = [_AT.removeprefix("at ")]
    assert "texted" in f.unread_words(text, raws, {"call"})
    assert "texted" not in f.unread_words(text, raws, {"call", "message"})
    # a message verb right beside a side is still held by the side-link rule
    beside = f'ORLOV texted DIAZ "on my way" and they spoke by phone {_AT}.'
    assert "texted" in f.unread_words(beside, raws, {"call", "message"})


def test_a_zone_or_weekday_no_row_reads_fits_no_sentence_shape(case03, monkeypatch):
    # validation overseer, 2026-12-20: a must-hold wording never fits a listed shape. A zone
    # or weekday word that no row reads stays a word in the shape; one a row reads ("2026,
    # Eastern." when the window is in Eastern time) is part of the time frame.
    from core.audit import assumption_filler as f

    seen: dict[str, str] = {}
    shape = f._call_shape

    def record(bare, typed):
        seen[" ".join(bare.split())] = out = shape(bare, typed)
        return out

    monkeypatch.setattr(f, "_call_shape", record)
    filler = LocalAssumptionFiller(FakeModel("{}"), case03, template=DRAFT)
    tests = {"call", "tz:America/New_York"}
    for text, fits in (
        (f"ORLOV and DIAZ spoke by phone {_AT}, Eastern.", True),
        (f"ORLOV and DIAZ spoke by phone {_AT}, Pacific.", False),
        (f"ORLOV and DIAZ spoke by phone {_AT} Pacific time.", False),
        (f"ORLOV and DIAZ spoke by phone {_AT}, local time.", False),
        (f"ORLOV and DIAZ spoke by phone {_AT}, a Friday.", False),
    ):
        filler.unread_words(text, (), tests)
        assert bool(f._DIRECTION_FREE_SHAPES_RE.fullmatch(seen[text])) is fits, (text, seen[text])


# The possessive class built from its parts (Shayan's decision on #312, 2026-12-20: "Send the
# rewrite"): every apostrophe mark, every possessive or misspelt-possessive word, 0 to 6 words
# between it and "call", with and without the closing full stop. The sentence-shape list
# (`_DIRECTION_FREE_SHAPES_RE`) is what holds each one: the test also runs with
# `_CALL_DIRECTION_PHRASE_RE` matching nothing, so a new possessive form is held by default,
# not by a pattern that names it.
_MARKS = ("'", "\u2019", "\u2018", "\u0060", "\u00b4", "\u2032", "\uff07", "\u02bc")
_BETWEEN = ("", "late ", "late night ", "one late night ", "one late night Monday ",
            "one late night Monday evening ", "one late night Monday evening phone ")  # fmt: skip
_OWNERS = (
    *(f"ORLOV{m}s" for m in _MARKS),
    *(f"ORLOV{m}" for m in _MARKS),
    *(f"ORLOV, {w}" for w in ("his", "her", "its", "whose", "who's", "who\u2019s", "it's")),
    "Item 1 and its",
    "Item 1 and it's",
)
POSSESSIVE_PARTS = {
    f"POSS_{i:03d}": f"{owner} {between}call with DIAZ was {_AT}{end}"
    for i, (owner, between, end) in enumerate(
        (o, b, e) for o in _OWNERS for b in _BETWEEN for e in (".", "")
    )
}


@pytest.fixture(scope="module")
def case03_parts(tmp_path_factory):
    out = tmp_path_factory.mktemp("case03p")
    c04 = next(
        json.loads(line)
        for line in (ROOT / "eval/gold/case03/gold.jsonl").read_text("utf-8").splitlines()
        if '"C04"' in line
    )
    gold = out / "gold.jsonl"
    gold.write_text(
        "".join(
            json.dumps({**c04, "claim_id": k, "text": v}) + "\n"
            for k, v in POSSESSIVE_PARTS.items()
        ),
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


@pytest.mark.usefixtures("any_date_or_length")
@pytest.mark.parametrize("phrase_rule", ["on", "off"])
@pytest.mark.parametrize("claim_id", sorted(POSSESSIVE_PARTS))
def test_a_sides_own_call_built_from_parts_is_held(
    case03_parts, claim_id, phrase_rule, monkeypatch
):
    import core.audit.assumption_filler as f

    if phrase_rule == "off":
        monkeypatch.setattr(f, "_CALL_DIRECTION_PHRASE_RE", re.compile(r"(?!x)x"))
    made, _, decision = _audit(case03_parts, claim_id, BOTH)
    assert [a for a in made if a.template_id == "event" and a.is_core], POSSESSIVE_PARTS[claim_id]
    assert decision.verdict is Verdict.UNPROVEN


@pytest.mark.parametrize("claim_id", sorted(LEAD_QUOTES))
@pytest.mark.parametrize("answer", [BOTH, BOTH_AND_SENDER], ids=["time", "time_and_sender"])
@pytest.mark.usefixtures("any_date_or_length")
def test_a_quote_after_a_blanked_lead_holds_the_claim(case03, claim_id, answer):
    # SUPPORTED on 5db49b6 and on main 30970e5 for the glued form: `_unquoted` paired the
    # quote once its lead was blanked, and the per-span read looked only at the claim's text
    made, _, decision = _audit(case03, claim_id, answer)
    assert [a for a in made if a.template_id == "event" and a.is_core], [a.text for a in made]
    assert decision.verdict is Verdict.UNPROVEN
