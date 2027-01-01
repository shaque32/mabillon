"""The days and the records that a count or a total is taken over: those the claim's own words
give, whatever days a search was kept to. Every name, number and text is made up."""

from __future__ import annotations

from datetime import date

import pytest

from core.audit import claim_periods, claim_times
from tests.test_claim_search_checks import CHOSEN, NOOR, OTTO, Phone, part, used


def _phone(**kw: str | None) -> Phone:
    p = Phone(**kw)  # type: ignore[arg-type]
    p.person("noor", "Noor Adeyemi")
    p.person("otto", "Otto Lind")
    for app in ("SMS", "Phone", "WhatsApp"):
        p.account(NOOR, app, tie="noor")
        p.account(OTTO, app, tie="otto")
    return p


def _over(p: Phone, kind: str, first: str, last: str, **filters: str) -> dict:
    return used(p, kind, after=f"2026-{first}", before=f"2026-{last}", **filters)


def _refused(p: Phone, claim: str, *cited: object, finding: str = "shown", **kw: object) -> str:
    return p.refused(claim, part(claim, finding, *cited, **kw))


def _march(**kw: str | None) -> tuple[Phone, list[str]]:
    """Calls to ADEYEMI on March 2, 3, 4, 5, 9 and 25."""
    p = _phone(**kw)
    return p, [p.call(f"03-{d} 14:00") for d in ("02", "03", "04", "05", "09", "25")]


# ---------------------------------------------------------------- the period


@pytest.mark.parametrize(
    ("when", "right"),
    [
        ("in March 2026", "six"),
        ("in March", "six"),
        ("in the week beginning March 2, 2026", "four"),
        ("in the week of March 2, 2026", "four"),
        ("over the four days beginning March 2, 2026", "four"),
        ("in the three days after March 2, 2026", "three"),
        ("on March 2, 2026 and over the following two days", "three"),
        ("in the first week of March 2026", "four"),
        ("in the last ten days of March 2026", "one"),
        ("between March 2 and March 9, 2026", "five"),
        ("on March 2 and 3, 2026", "two"),
    ],
)
def test_a_count_is_over_the_days_the_claim_names(when: str, right: str):
    p, ids = _march()
    every = _over(p, "calls", "03-01", "03-31")
    times = "once" if right == "one" else f"{right} times"
    claim = f"QUILL called ADEYEMI {times} {when}."
    at = ids[-1:] if right == "one" else ids[:2]
    assert _refused(p, claim, *at, searches=[every]) == ""
    # a search of fewer days hides none, nor makes a right number differ
    short = _over(p, "calls", "03-03", "03-03")
    if right not in ("one", "two"):
        assert "of the records it rests on fit that" in _refused(
            p, f"QUILL called ADEYEMI once {when}.", ids[1], searches=[short]
        )
        assert _refused(p, claim, *ids[:2], finding="differs", searches=[short]) != ""


def test_a_number_over_early_march_is_shown_only_when_it_is_one_whenever_that_ends():
    p, ids = _march()
    every = _over(p, "calls", "03-01", "03-31")
    for n in ("four", "five"):  # by the 7th, and by the 10th or the 15th
        claim = f"QUILL called ADEYEMI {n} times in early March 2026."
        assert "fit that" in _refused(p, claim, *ids[:2], searches=[every])
    three = "QUILL called ADEYEMI at least three times in early March 2026."
    assert _refused(p, three, *ids[:3], searches=[every]) == ""


def test_a_claim_with_no_time_is_counted_over_all_the_files_hold():
    p, ids = _march()
    short = _over(p, "calls", "03-02", "03-04")
    assert "6 of the records" in _refused(
        p, "QUILL called ADEYEMI three times.", *ids[:3], searches=[short]
    )
    # words for a time that code does not read bound nothing, and the search's own days do not
    spring = "QUILL called ADEYEMI three times that spring."
    assert "6 of the records" in _refused(p, spring, *ids[:3], searches=[short])


def test_what_a_log_holds_is_not_limited_to_the_day_of_another_sentence():
    p, ids = _march()
    p.account(OTTO, "Phone")
    claim = (
        "On March 2, 2026, QUILL called ADEYEMI at 2:00 p.m. The call log lists six calls between"
        " the two."
    )
    first, rest = claim.split(" The call")
    got = p.refused(
        claim,
        part(first, "shown", ids[0]),
        part("The call" + rest, "shown", *ids[:3], searches=[used(p, "calls", **{"with": NOOR})]),
    )
    assert got == ""


def test_a_search_for_words_still_covers_the_days_of_the_claim():
    p = _phone()
    m = [(p.message(f"03-0{d} 10:00", "call me"), "call me") for d in (2, 4, 6)]
    claim = "ADEYEMI sent QUILL {} messages about calling between March 2 and March 8, 2026."
    short = _over(p, "messages", "03-02", "03-04", text="call")
    whole = _over(p, "messages", "03-02", "03-08", text="call")
    assert "3 of the records" in _refused(p, claim.format("two"), *m[:2], searches=[short])
    assert _refused(p, claim.format("three"), *m, searches=[whole]) == ""


@pytest.mark.parametrize(
    ("text", "spans"),
    [
        ("in March 2026", [("03-01", "03-31")]),
        ("from February to April 2026", [("02-01", "04-30")]),
        ("the last ten days of March 2026", [("03-22", "03-31")]),
        ("on March 7, 2026", []),
        ("met March 2026", []),
        ("a call from April", []),
    ],
)
def test_a_month_is_read_only_as_a_period(text: str, spans: list[tuple[str, str]]):
    assert [(f"{a:%m-%d}", f"{b:%m-%d}") for a, b in claim_periods.months(text)] == spans


def test_days_after_a_day_are_one_day_or_a_period():
    d = date(2026, 3, 2)

    def spans(text: str) -> list[tuple[int, int]]:
        at = text.index("March 2")
        return [(a.day, b.day) for a, b in claim_periods.around(text, at, at + 7, d, d)]

    assert spans("two days after March 2") == [(4, 4)]
    assert spans("the day after March 2") == [(3, 3)]
    assert (3, 4) in spans("in the two days after March 2")
    assert spans("the days after March 2") == []
    assert spans("ninety billion days after March 2") == []


# ---------------------------------------------------------------- a phone of unknown zone


def test_on_a_phone_of_unknown_zone_only_a_day_that_every_zone_has_is_counted():
    p = _phone(zone=None)  # its times are UTC: 2 a.m. is the evening before in every state
    day = [p.call("03-04 18:00"), p.call("03-04 20:00")]
    late = p.call("03-06 02:00")  # March 5 everywhere
    claim = "QUILL called ADEYEMI {} on March 4, 2026."
    every = [_over(p, "calls", "03-03", "03-07")]
    assert _refused(p, claim.format("twice"), *day, searches=every) == ""
    assert "2 of the records" in _refused(p, claim.format("three times"), *day, searches=every)
    p.call("03-05 06:30")  # March 5 in the east, March 4 in the west
    every = [_over(p, "calls", "03-03", "03-07")]
    for finding in ("shown", "differs"):
        for n in ("twice", "three times"):
            got = _refused(p, claim.format(n), *day, finding=finding, searches=every)
            assert "whose zone is not known" in got
    assert _refused(p, claim.format("once"), *day, finding="differs", searches=every) == ""
    assert late


def test_a_call_on_every_zones_day_breaks_a_denial():
    p = _phone(zone=None)
    c = p.call("03-12 18:00")
    claim = "There were no calls between QUILL and ADEYEMI from March 11 through March 13, 2026."
    kw = {"finding": "differs", "searches": [_over(p, "calls", "03-11", "03-13")]}
    why = "A call stands on March 12."
    assert _refused(p, claim, c, why=why, **kw) == ""


# ---------------------------------------------------------------- lengths and sums


def test_a_total_is_of_every_call_in_the_days_of_the_claim():
    p = _phone()
    ids = [p.call("03-02 10:00", 300), p.call("03-03 10:00", 120), p.call("03-06 10:00", 1200)]
    every = _over(p, "calls", "03-02", "03-08")
    claim = (
        "The calls between QUILL and ADEYEMI from March 2 through March 8, 2026 totaled about {}."
    )
    assert "do not add up" in _refused(p, claim.format("seven minutes"), *ids[:2], searches=[every])
    assert _refused(p, claim.format("27 minutes"), *ids[:2], searches=[every]) == ""
    two = "On March 2 and March 3, 2026, QUILL and ADEYEMI had two calls, together seven minutes."
    assert _refused(p, two, *ids[:2]) == ""


@pytest.mark.parametrize(
    ("said", "held", "so"),
    [
        ("for just under seven minutes", 357, False),
        ("for just under seven minutes", 400, True),
        ("for just over two minutes", 312, False),
        ("for just over two minutes", 128, True),
        ("for just under a minute", 22, False),
        ("for just under an hour", 1510, False),
        ("for nearly seven minutes", 421, True),
        ("for 42 seconds", 33, False),
        ("for 42 seconds", 43, True),
        ("for about 40 seconds", 33, True),
    ],
)
def test_a_length_is_as_close_as_its_words_say(said: str, held: int, so: bool):
    (x,) = claim_times.amounts(said)
    assert claim_times.fits_length(x, [held]) is so


def test_two_calls_run_as_long_as_said_the_one_and_then_the_other():
    p = _phone()
    ids = [p.call("03-02 10:00", 305), p.call("03-04 10:00", 62)]
    claim = "QUILL called ADEYEMI on March 2 and March 4, 2026, for {} minutes respectively."
    assert _refused(p, claim.format("five and one"), *ids) == ""
    assert "respectively" in _refused(p, claim.format("one and five"), *ids)
    same = "QUILL's calls to ADEYEMI of March 2 and March 4, 2026 were of the same length."
    assert "ran 62 to 305 seconds" in _refused(p, same, *ids)


def test_followed_by_minutes_is_the_time_between_two_calls():
    (x,) = claim_times.amounts("it followed by about three minutes a call that he had placed")
    assert x.use == "gap" and x.apart


# ---------------------------------------------------------------- what is counted


def test_people_and_numbers_are_counted_not_their_calls():
    p = _phone()
    ids = [p.call("03-04 10:00", way="incoming"), p.call("03-04 11:00", way="incoming")]
    ids += [p.call("03-04 12:00", way="incoming", far=OTTO)]
    day = [_over(p, "calls", "03-04", "03-04")]
    for claim in (
        "{} different people called QUILL on March 4, 2026.",
        "QUILL received calls from {} different numbers on March 4, 2026.",
    ):
        assert _refused(p, claim.format("Two"), *ids, searches=day) == ""
        assert "of the records" in _refused(p, claim.format("Three"), *ids, searches=day)


def test_weekdays_and_days_are_counted():
    p = _phone()
    ids = [p.call(f"03-{d} 10:00") for d in ("03", "10", "11")]  # two Tuesdays, a Wednesday
    every = [_over(p, "calls", "03-01", "03-31")]
    claim = "QUILL called ADEYEMI on {} in March 2026."
    assert _refused(p, claim.format("two Tuesdays"), *ids[:2], searches=every) == ""
    assert "2 of the" in _refused(p, claim.format("three Tuesdays"), *ids, searches=every)
    spread = "QUILL and ADEYEMI had three calls in March 2026, spread over {} days."
    assert _refused(p, spread.format("three"), *ids, searches=every) == ""
    assert "spread over" in _refused(p, spread.format("four"), *ids, searches=every)


def test_a_count_of_files_rests_on_messages_with_files():
    p = _phone()
    m = p.message("03-04 10:00", "the invoice"), "the invoice"
    day = [_over(p, "messages", "03-04", "03-04")]
    claim = "ADEYEMI sent QUILL three files on March 4, 2026."
    assert "'three files'" in _refused(p, claim, m, searches=day)


def test_what_is_said_of_one_of_the_counted_does_not_narrow_the_count():
    p = _phone()
    ids = [p.call("03-02 10:00", 122), p.call("03-03 10:00", 60), p.call("03-04 10:00", 33)]
    every = [_over(p, "calls", "03-02", "03-04")]
    claim = "QUILL called ADEYEMI {} between March 2 and March 4, 2026, "
    longest = claim + "the longest of the three calls lasting 122 seconds."
    assert _refused(p, longest.format("three times"), *ids, searches=every) == ""
    assert "'twice'" in _refused(p, longest.format("twice"), *ids, searches=every)


def test_what_another_person_did_then_is_no_part_of_the_count():
    p = _phone()
    ids = [p.call("03-04 10:00", way="incoming"), p.call("03-04 11:00", way="incoming")]
    back = p.call("03-04 12:00")
    day = [_over(p, "calls", "03-04", "03-04", **{"from": NOOR})]
    claim = "On March 4, 2026, ADEYEMI called QUILL twice, and QUILL called back at noon."
    first, then = claim.split(" and ")
    got = p.refused(
        claim, part(first, "shown", *ids, searches=day), part("and " + then, "shown", *ids, back)
    )
    assert got == ""


def test_a_voicemail_may_or_may_not_be_counted_as_a_call():
    p = _phone()
    ids = [p.call(f"03-04 1{h}:00", way="incoming") for h in range(3)]
    p.conn.execute("INSERT INTO call_kinds (call_id, kind) VALUES (?, 'voicemail')", (ids[2],))
    day = [_over(p, "calls", "03-04", "03-04")]
    for n in ("twice", "three times"):
        assert _refused(p, f"ADEYEMI called QUILL {n} on March 4, 2026.", *ids, searches=day) == ""


# ---------------------------------------------------------------- whose file it is


def test_fewer_in_a_report_whose_maker_chose_what_it_holds_is_open():
    claim = "The log lists four calls between QUILL and ADEYEMI on March 4, 2026."
    for fidelity, passes in (("full_extraction", True), (CHOSEN, False)):
        p = _phone(fidelity=fidelity)
        ids = [p.call("03-04 10:00"), p.call("03-04 11:00")]
        day = [_over(p, "calls", "03-04", "03-04")]
        assert (_refused(p, claim, *ids, finding="differs", searches=day) == "") is passes


def test_the_other_entry_of_a_call_is_of_the_app_the_claim_names():
    p = _phone()
    p.call("03-04 10:00", 95, app="WhatsApp")
    log = p.call("03-04 10:00:03", 95)
    claim = "On March 4, 2026, at 10:00 a.m., QUILL called ADEYEMI over WhatsApp."
    assert "is of WhatsApp" in _refused(p, claim, log, finding="differs")
    alone = _phone()
    log = alone.call("03-04 10:00:03", 95)
    alone.call("03-09 10:00", 95, app="WhatsApp")
    assert _refused(alone, claim, log, finding="differs") == ""


def test_those_two_messages_are_the_ones_just_told_of():
    p = _phone()
    m = [(p.message(f"03-04 1{h}:00", t), t) for h, t in enumerate(("one box", "ok", "two boxes"))]
    claim = (
        "ADEYEMI wrote at 10:00 a.m. and at 12:00 p.m. on March 4, 2026. Between those two"
        " messages, she wrote again."
    )
    first, rest = claim.split(" Between")
    got = p.refused(
        claim,
        part(first, "shown", m[0], m[2]),
        part("Between" + rest, "shown", *m, searches=[_over(p, "messages", "03-04", "03-04")]),
    )
    assert "'two messages'" not in got
