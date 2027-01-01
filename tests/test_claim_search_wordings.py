"""Right answers the claim search's checks once refused (core/audit/claim_answer.py): each test
takes an answer that is right in a usual wording of affidavits and warrants, and the nearest one
that is wrong, which stays refused. On the made-up phone of tests/test_claim_search_checks.py.
"""

from __future__ import annotations

import pytest

from core.audit import claim_search as cs
from core.audit.claim_answer import AnswerCheck, ClaimAnswer
from tests.test_claim_search_checks import CHOSEN, NOOR, OTTO, VERA, Phone, part, used


def _shown(p: Phone, claim: str, *records: object, **kw: object) -> str:
    return p.refused(claim, part(claim, "shown", *records, **kw))


def _case() -> tuple[Phone, tuple[str, str], str]:
    """A message to Noor on March 4 at 10:04 p.m. and a call of 2:03 to her at 10:10 p.m."""
    p = Phone()
    p.person("noor", "Noor Hale")
    p.account(NOOR, tie="noor")
    p.account(NOOR, "Phone", tie="noor")
    text = "bring the green lamps\nbefore friday, ok"
    return (
        p,
        (p.message("03-04 22:04", text, out=True), "bring the green lamps"),
        p.call("03-04 22:10", 123),
    )


@pytest.mark.parametrize(
    ("right", "wrong"),
    [
        ("on 4 March 2026", "on 5 March 2026"),
        ("on the 4th of March, 2026", "on the 5th of March, 2026"),
        ("on 3-4-26", "on 3-5-26"),
        ("at 2204 hours on March 4, 2026", "at 2304 hours on March 4, 2026"),
        ("at 22:04:00 on March 4, 2026", "at 21:04:00 on March 4, 2026"),
        ("at 10:04 p.m. (UTC-05:00) on March 4", "at 10:04 p.m. (UTC-08:00) on March 4"),
        ("at 9:04 p.m. Central on March 4", "at 10:04 p.m. Central on March 4"),
        ("between 2200 and 2330 hours on March 4", "between 2230 and 2330 hours on March 4"),
        (
            "between 2200 hours on March 4, 2026 and 2230 hours on March 4, 2026",
            "between 2230 hours on March 4, 2026 and 2330 hours on March 4, 2026",
        ),
        (
            "between 9 p.m. on March 4 and 2 a.m. on March 5",
            "between 11 p.m. on March 4 and 2 a.m. on March 5",
        ),
        (
            "from 8:50 p.m. CST (9:50 p.m. EST) to 9:30 p.m. CST (10:30 p.m. EST)",
            "from 9:50 p.m. CST (10:50 p.m. EST) to 10:30 p.m. CST (11:30 p.m. EST)",
        ),
        (
            "between on or about March 2, 2026 and on or about March 6, 2026",
            "between on or about March 5, 2026 and on or about March 6, 2026",
        ),
        ("on March 3-5, 2026", "on March 5-8, 2026"),
    ],
)
def test_days_times_and_periods_in_their_usual_forms(right, wrong):
    p, m, _ = _case()
    for when, refused in ((right, False), (wrong, True)):
        claim = f"QUILL texted NOOR {when}."
        assert ("no record it rests on is" in _shown(p, claim, m)) is refused, when


def test_a_name_with_a_month_in_it_names_no_day():
    p, m, _ = _case()
    p.person("marcus", "Marcus Vane")
    ids = [p.message(f"03-06 10:0{n}", "ok", far=OTTO, out=True) for n in range(3)]
    p.account(OTTO, tie="marcus")
    s = used(p, "messages", **{"with": OTTO})
    for n, refused in ((3, False), (4, True)):
        claim = f"QUILL texted Marcus {n} times."
        assert bool(_shown(p, claim, *((i, "ok") for i in ids), searches=[s])) is refused, n


def test_the_night_of_a_day_runs_into_the_next_morning():
    p = Phone()
    m = p.message("03-05 01:20", "on my way", out=True), "on my way"
    assert _shown(p, "QUILL wrote on the night of March 4, 2026.", m) == ""
    assert _shown(p, "QUILL wrote on the night of March 5, 2026.", m) == ""
    assert "is dated" in _shown(p, "QUILL wrote on the night of March 3, 2026.", m)
    assert "is dated" in _shown(p, "QUILL wrote on the afternoon of March 4, 2026.", m)


@pytest.mark.parametrize(
    ("right", "wrong"),
    [
        ("lasting 2:03", "lasting 3:20"),
        ("lasting 00:02:03", "lasting 00:03:20"),
        ("lasting 2.1 minutes", "lasting 3.4 minutes"),
        ("a 2-minute-3-second call", "a 2-minute-43-second call"),
        ("lasting less than three minutes", "lasting less than two minutes"),
        ("lasting over a minute", "lasting over four minutes"),
    ],
)
def test_a_calls_length_in_its_usual_forms(right, wrong):
    p, _, c = _case()
    for said, refused in ((right, False), (wrong, True)):
        claim = f"QUILL's phone logged a call to NOOR on March 4, 2026, {said}."
        assert ("lasted" in _shown(p, claim, c)) is refused, said


@pytest.mark.parametrize(
    ("right", "wrong"),
    [
        ("[B]ring the green lamps", "[B]ring the blue lamps"),
        ("bring the green lamps [sic]", "bring the green lamp [sic]"),
        ("bring ... before friday", "before friday ... bring"),
        ("bring the . . . lamps [. . .] friday", "bring the . . . lamps [. . .] monday"),
        ("bring the green lamps before fri[day]", "bring the green lamps before mon[day]"),
        ("bring [Hale] the green lamps", "bring [Hale] the blue lamps"),
        ("BRING THE GREEN LAMPS BEFORE FRIDAY", "BRING THE GREEN LAMPS AFTER FRIDAY"),
    ],
)
def test_a_quote_with_an_editors_marks(right, wrong):
    p, m, _ = _case()
    p.message("03-04 22:05", "monday is fine")
    for q, refused in ((right, False), (wrong, True)):
        claim = f'QUILL wrote, in sum and substance and in part, "{q}".'
        assert ("the quoted words" in _shown(p, claim, m)) is refused, q


def test_a_marked_quote_is_not_put_together_from_two_messages():
    p, m, _ = _case()
    n = p.message("03-04 22:05", "the red van is here"), "the red van"
    claim = 'The messages read, "bring the green lamps ... red van".'
    assert "the quoted words" in _shown(p, claim, m, n)


def test_a_name_in_quotation_marks_is_no_quote():
    p, m, _ = _case()
    claim = 'QUILL (hereinafter "VQ") wrote to NOOR.'
    assert "no expert tied it" in _shown(p, claim, m)  # a name, and nobody's that is tied
    assert "the quoted words" in _shown(p, 'QUILL wrote "VQ" to NOOR.', m)


def test_a_number_before_a_time_or_a_count_is_read_whole():
    p, _, c = _case()
    s = used(p, "calls")
    for number, refused in ((NOOR[2:], False), ("6465550199", True)):
        claim = f"On March 4, 2026, QUILL called {number} 1 time."
        assert ("the number" in _shown(p, claim, c, searches=[s])) is refused, number


def test_the_phones_own_number_when_the_record_leaves_it_out():
    p = Phone()
    c = p.call("03-04 22:10")
    p.conn.execute("UPDATE calls SET from_account_id = NULL")
    for number, refused in ((VERA, False), ("+16465550199", True)):
        claim = f"The phone assigned {number} placed a call on March 4, 2026."
        assert ("the number" in _shown(p, claim, c)) is refused, number


def test_a_number_used_by_the_person_an_expert_tied_it_to():
    p, m, _ = _case()
    p.person("otto", "Otto Lind")
    claim = "QUILL texted 646-555-0122, a number used by {}, on March 4, 2026."
    assert _shown(p, claim.format("HALE"), m) == ""
    assert "says whose" in _shown(p, claim.format("LIND"), m)
    is_ = "The number 646-555-0122 is used by HALE."  # what the claim itself sets out to prove
    assert "says whose" in _shown(p, is_, m)


def test_a_controlled_purchase_says_nothing_of_whose_an_account_is():
    p, m, _ = _case()
    assert _shown(p, "Before the controlled purchase, QUILL texted NOOR.", m) == ""
    assert "says whose" in _shown(p, "QUILL controlled the account that texted NOOR.", m)


def test_a_count_beside_other_numbers():
    p = Phone()
    calls = [p.call(f"03-04 10:{n}0", 125) for n in range(3)]
    s = used(p, "calls", after="2026-03-04", before="2026-03-04")
    for said, refused in (
        ("three (3) calls", False),
        ("four (4) calls", True),
        ("in excess of 2 calls", False),
    ):
        claim = f"On March 4, 2026, target telephone 1 placed {said}."
        assert ("the claim counts" in _shown(p, claim, *calls, searches=[s])) is refused, said
    one = "On March 4, 2026, QUILL placed a two minute call."
    assert _shown(p, one, calls[0], searches=[s]) == ""


def test_a_count_over_a_day_and_the_following_day():
    p = Phone()
    ids = [p.message(f"03-0{d} 10:00", "ok", out=True) for d in (4, 5)]
    s = used(p, "messages", after="2026-03-04", before="2026-03-05")
    cited = [(i, "ok") for i in ids]
    both = "QUILL sent two messages on March 4, 2026 and the following day."
    assert _shown(p, both, *cited, searches=[s]) == ""
    one = "QUILL sent two messages on March 4, 2026."
    assert "the claim counts 'two messages', and 1 of" in _shown(p, one, *cited, searches=[s])


@pytest.mark.parametrize(
    ("period", "after", "before"),
    [
        ("between 4 March 2026 and 9 March 2026", "2026-03-04", "2026-03-09"),
        ("between March 4 and March 9", "2026-03-04", "2026-03-09"),
        ("in the five days after March 4, 2026", "2026-03-04", "2026-03-09"),
    ],
)
def test_a_none_over_a_period_in_its_usual_forms(period, after, before):
    p = Phone()
    p.message("02-01 10:00", "ok")
    p.message("04-20 10:00", "ok")
    p.account(OTTO)
    claim = f"QUILL sent no messages to {OTTO} {period}."
    short = {"after": after, "before": "2026-03-06"}
    for days, refused in (({"after": after, "before": before}, False), (short, True)):
        got = _shown(p, claim, searches=[used(p, "messages", **{"with": OTTO}, **days)])
        assert ("names no period" in got) is refused, days


def test_the_account_to_confirm_with_its_app():
    p = Phone(CHOSEN)
    m = p.message("03-04 10:00", "the lamps are in", app="Signal", far="noor.lamps"), "the lamps"
    claim = "NOOR wrote about lamps."
    for account, refused in (("Signal noor.lamps", False), ("Signal otto.lamps", True)):
        confirm = {"account": account, "person": "NOOR", "because": "The handle has the name."}
        got = p.refused(claim, part(claim, "confirm", m, confirm=confirm))
        assert ("the account to confirm" in got) is refused, account


def test_a_shortened_quote_in_the_reason():
    p, m, _ = _case()
    claim = "QUILL texted NOOR."
    for said, refused in (("bring ... lamps", False), ("bring ... chairs", True)):
        answer = {"parts": [part(claim, "shown", m, why=f'The message says "{said}".')]}
        got = cs.problems(AnswerCheck(p.conn), claim, ClaimAnswer.model_validate(answer), [])
        assert bool(got) is refused, said


def test_a_refusal_says_what_to_do_next():
    p, m, c = _case()
    claim = "On March 4, 2026, QUILL “texted” NOOR for 9 minutes."
    straight = part('On March 4, 2026, QUILL "texted" NOOR for 9 minutes.', "shown", m)
    assert "copy it as 'On March 4, 2026, QUILL “texted” NOOR" in p.refused(claim, straight)
    assert "add them to the part" in p.refused(claim, part("On March 4, 2026,", "shown", m))
    assert "make that detail a part of its own" in _shown(p, "QUILL called for 9 minutes.", c)
    count = "QUILL placed 4 calls on March 4, 2026."
    assert "if more are there it differs" in _shown(p, count, c, searches=[used(p, "calls")])


def test_a_span_that_several_calls_fall_in_is_no_calls_length():
    p = Phone()
    ids = [p.call(f"03-04 10:0{n}", 60) for n in (1, 4, 8)]
    claim = "Three calls with that number were made within a span of ten minutes on March 4, 2026."
    s = used(p, "calls", **{"with": NOOR, "after": "2026-03-04", "before": "2026-03-04"})
    assert p.refused(claim, part(claim, "shown", *((i, "") for i in ids), searches=[s])) == ""
    one = "That call on March 4, 2026 lasted ten minutes."
    assert "no call it rests on lasted" in p.refused(one, part(one, "shown", (ids[0], "")))


def test_a_day_written_before_its_month_needs_no_year():
    p = Phone()
    ids = [p.message(when, "hi") for when in ("03-18 23:32", "03-19 00:05")]
    days = {"after": "2026-03-18 23:30", "before": "2026-03-19 00:40"}
    claim = (
        "Between 2330 hours on {} March and 0040 hours on 19 March 2026, NOOR sent QUILL two texts."
    )
    for first, said in (("18", ""), ("19", "the claim counts 'two texts'")):
        c = claim.format(first)
        s = used(p, "messages", **{"from": NOOR, **days})
        got = p.refused(c, part(c, "shown", *((i, "hi") for i in ids), searches=[s]))
        assert said in got if said else got == ""
    wrong = "NOOR wrote to the phone on 17 March."
    assert "is dated 17 March" in p.refused(wrong, part(wrong, "shown", (ids[0], "hi")))


@pytest.mark.parametrize("words", ["by any means", "by means of a chat app"])
def test_means_of_doing_a_thing_is_not_a_meaning(words):
    p = Phone()
    m = p.message("03-04 10:00", "hi")
    claim = f"NOOR and the phone were not in contact on March 4, 2026 {words}."
    assert p.refused(claim, part(claim, "differs", (m, "hi"))) == ""
    meant = 'By "hi" NOOR meant the lamps.'
    assert "what a person meant" in p.refused(meant, part(meant, "shown", (m, "hi")))
