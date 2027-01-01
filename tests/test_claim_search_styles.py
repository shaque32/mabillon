"""How affidavits, indictments, briefs and findings of fact say a plain thing: "said telephone",
"thereafter", "in excess of", "on or about", lengths in words. Each wording has a look-alike with
one detail wrong, which stays refused. Made-up names."""

import pytest

from tests.test_claim_search_checks import Phone, part, used


def _call(claim: str, seconds: int, way: str = "outgoing") -> str:
    p = Phone()
    return p.refused(claim, part(claim, "shown", p.call("03-04 10:00", seconds, way=way)))


@pytest.mark.parametrize(
    ("said", "right", "wrong"),
    [
        ("in excess of six minutes", 380, 340),
        ("upwards of six minutes", 380, 340),
        ("a minute forty-seven", 107, 147),
        ("a hundred and two seconds", 102, 120),
        ("two minutes and ten seconds", 130, 120),
        ("no fewer than six minutes", 361, 300),
    ],
)
def test_a_length_in_words(said: str, right: int, wrong: int) -> None:
    claim = f"On March 4, 2026, at 10:00 a.m., QUILL placed a call to NOOR which lasted {said}."
    assert _call(claim, right) == ""
    assert _call(claim, wrong) != ""


def test_each_of_several_calls_in_excess_of() -> None:
    claim = "On March 4, 2026, QUILL placed two calls to NOOR, each of which lasted in excess of six minutes."  # noqa: E501
    for last, fine in ((372, True), (352, False)):
        p = Phone()
        ids = p.call("03-04 10:00", 400), p.call("03-04 12:00", last)
        asked = used(p, "calls", after="2026-03-04", before="2026-03-04")
        assert (p.refused(claim, part(claim, "shown", *ids, searches=[asked])) == "") is fine


def test_said_telephone_is_the_one_just_named() -> None:
    claim = "On or about March 4, 2026, at 10:00 a.m., said telephone placed a call to NOOR."
    assert _call(claim, 60) == ""
    assert _call(claim, 60, way="incoming") != ""


@pytest.mark.parametrize(
    "opens", ["On or about March 4, 2026,", "The court finds that on March 4,"]
)
def test_a_count_after_on_or_about_or_a_finding_is_the_claims_own(opens: str) -> None:
    # neither "about" nor "the court finds that" makes it what somebody was told
    p = Phone()
    ids = p.call("03-04 10:00"), p.call("03-04 12:00")
    asked = used(p, "calls", after="2026-03-04", before="2026-03-04")
    for n, fine in (("two", True), ("three", False)):
        claim = f"{opens} QUILL placed {n} calls to NOOR."
        assert (p.refused(claim, part(claim, "shown", *ids, searches=[asked])) == "") is fine


@pytest.mark.parametrize(
    ("gap", "fine"),
    [
        ("Approximately ten minutes thereafter", True),
        ("Not twelve minutes had passed when", True),
        ("Not five minutes had passed when", False),
        ("Approximately two hours thereafter", False),
    ],
)
def test_a_gap_to_the_message_before(gap: str, fine: bool) -> None:
    p = Phone()
    a = p.message("03-04 10:00", "is the lamp ready"), "is the lamp ready"
    b = p.message("03-04 10:10", "come by at noon", out=True), "come by at noon"
    one = 'On March 4, 2026, at 10:00 a.m., NOOR texted QUILL, "is the lamp ready."'
    two = f'{gap} QUILL replied, "come by at noon."'
    why = p.refused(f"{one} {two}", part(one, "shown", a), part(two, "shown", a, b))
    assert (why == "") is fine


def test_an_hour_that_the_message_names_and_the_day_it_names() -> None:
    p = Phone()  # sent on Wednesday, March 4
    m = p.message("03-04 14:00", "meet me friday at 7 by the pier", out=True)
    quote = (m, "meet me friday at 7 by the pier")
    for day, fine in (("Friday", True), ("Thursday", False)):
        claim = f"On March 4, 2026, at 2:00 p.m., QUILL texted NOOR to meet on {day} at 7 p.m."
        assert (p.refused(claim, part(claim, "shown", quote)) == "") is fine


def test_a_service_named_only_by_its_own_message_is_held_back() -> None:
    p = Phone()
    m = p.message("03-04 10:00", "Lumidrop: 552913 is your code", far="44398")
    for name in ("Lumidrop", "Quarzo"):
        claim = f"On March 4, 2026, {name} sent QUILL a text message with the code 552913."
        got = p.refused(claim, part(claim, "shown", (m, "552913")))
        assert name in got, got


def test_a_notice_does_not_say_that_its_reader_did_not_act() -> None:
    p = Phone()
    m = p.message("03-04 10:00", "Your plan ends today", far="44398"), "Your plan ends today"
    a, b = (
        "On March 4, 2026, short code 44398 texted QUILL that the plan ended,",
        "and she bought a new one.",
    )
    assert p.refused(f"{a} {b}", part(a, "shown", m), part(b, "differs", m)) != ""
    assert p.refused(f"{a} {b}", part(a, "shown", m), part(b, "open", m)) == ""


def test_the_regular_phone_is_no_habit() -> None:
    claim = "On March 4, 2026, at 10:00 a.m., QUILL called NOOR over the regular phone."
    assert _call(claim, 60) == ""
    assert _call("QUILL regularly called NOOR.", 60) != ""


def test_a_count_of_calls_beside_another_call() -> None:
    p = Phone()
    a, b = p.call("03-04 09:00", 0, way="missed"), p.call("03-04 09:30", 0, way="missed")
    c = p.call("03-04 10:00", 212)
    one = "On March 4, 2026, at 10:00 a.m., QUILL placed a call to NOOR,"
    for n, fine in (("two", True), ("four", False)):
        two = f"following {n} missed calls from said number."
        asked = used(p, "calls", after="2026-03-04", before="2026-03-04")
        why = p.refused(
            f"{one} {two}", part(one, "shown", c), part(two, "shown", a, b, searches=[asked])
        )
        assert (why == "") is fine
