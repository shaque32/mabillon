"""Claims written as notes: a table row, a bulletin, a footnote or an exhibit list. A right one
passes, and the same note with one detail wrong is still refused. Every name, number and text is
made up."""

from __future__ import annotations

import pytest

from tests.test_claim_search_checks import NOOR, OTTO, Phone, part, used
from tests.test_claim_search_counts import _phone, _says

LAST = NOOR[-4:]


def _missed() -> tuple[Phone, list[str], list[dict]]:
    """Three missed calls from one number over two days, and one from another number."""
    p = _phone()
    p.call("03-04 12:00", 0, way="missed", far=OTTO)
    ids = [p.call(f"03-{t}", 0, way="missed") for t in ("04 09:00", "04 15:00", "05 10:00")]
    days = {"after": "2026-03-04", "before": "2026-03-05"}
    return p, ids, [used(p, "calls", **{"with": NOOR}, **days)]


@pytest.mark.parametrize(
    ("said", "right"),
    [
        (f"{LAST}: three missed calls, two days;", True),
        (f"{LAST}: four missed calls, two days;", False),
        (f"{LAST}: two missed calls, two days;", False),
    ],
)
def test_a_label_and_the_days_after_it_say_what_a_note_counts(said: str, right: bool):
    p, ids, searches = _missed()
    rest = "4 March 2026, two, 9:00 a.m. and 3:00 p.m.; 5 March, one, 10:00 a.m."
    got = p.refused(
        f"{said} {rest}",
        part(said, "shown", *ids, searches=searches),
        part("4 March 2026, two, 9:00 a.m. and 3:00 p.m.;", "shown", *ids[:2], searches=searches),
        part("5 March, one, 10:00 a.m.", "shown", ids[2], searches=searches),
    )
    assert (got == "") is right, got


@pytest.mark.parametrize(
    ("claim", "right"),
    [
        ("Three missed calls from ADEYEMI, 4 to 5 March 2026.", True),
        ("Two missed calls from ADEYEMI, 4 to 5 March 2026.", False),
        ("Three missed calls from ADEYEMI, 6 to 7 March 2026.", False),
    ],
)
def test_the_first_day_of_a_range_may_stand_before_its_month(claim: str, right: bool):
    p, ids, searches = _missed()
    got = _says(p, claim, *ids, searches=searches)
    assert (got == "") is right, got


@pytest.mark.parametrize(
    ("gap", "right"), [("00:36 later", True), ("01:36 later", False), ("02:36 apart", False)]
)
def test_minutes_and_seconds_before_later_are_a_gap_and_no_time_of_day(gap: str, right: bool):
    p = _phone()
    a = p.message("03-04 15:39:44", "no typing dots here", out=True)
    b = p.message("03-04 15:40:20", "just noticed that too")
    first = "QUILL to ADEYEMI, 4 March 2026, 15:39: no typing dots here;"
    then = f'"just noticed that too" was received {gap}.'
    got = p.refused(
        f"{first} {then}",
        part(first, "shown", (a, "no typing dots here")),
        part(then, "shown", (a, "no typing dots here"), (b, "just noticed that too")),
    )
    assert (got == "") is right, got


@pytest.mark.parametrize("arrow", ["to", ">", "->"])
def test_two_known_names_in_a_row_say_who_called_whom(arrow: str):
    p = _phone()
    c = p.call("03-04 14:40", 612)
    right, wrong = f"QUILL {arrow} ADEYEMI", f"ADEYEMI {arrow} QUILL"
    assert _says(p, f"2026-03-04 14:40 | {right} | 10:12", c) == ""
    assert "went the other way" in _says(p, f"2026-03-04 14:40 | {wrong} | 10:12", c)
    # and a part that says it the wrong way round may differ
    claim = f"2026-03-04 14:40 | {wrong}"
    assert _says(p, claim, c, finding="differs") == ""
    assert "does not differ" in _says(p, f"2026-03-04 14:40 | {right}", c, finding="differs")


@pytest.mark.parametrize(
    ("claim", "right"),
    [
        ("ADEYEMI to QUILL: no plans Sunday, mother's birthday; 6 March 2026, 9:15 a.m.", False),
        (
            "ADEYEMI to QUILL: no plans Sunday, mother's birthday; 7 March 2026, 9:15 a.m.",
            False,
        ),
        ("ADEYEMI told the group on 6 March of Sunday, 8 March, her mother's birthday.", False),
        ("ADEYEMI told the group on 6 March of Monday, 9 March, her mother's birthday.", False),
    ],
)
def test_a_day_that_a_message_tells_of_is_not_the_day_it_was_sent(claim: str, right: bool):
    """The first and third are right, and held back: "mother" may stand for somebody."""
    p = _phone()
    m = p.message("03-06 09:15", "no plans sunday march 8 pls, its my mothers birthday")
    got = _says(p, claim, m)
    assert (got == "") is right, got


def test_an_attached_link_is_a_link_and_no_file():
    p = _phone()
    m = p.message("03-04 14:37", "480 Elm Court https://maps.example.com/x")
    assert _says(p, "2026-03-04 14:37 | incoming | ADEYEMI | map link attached", m) == ""
    assert _says(p, "2026-03-04 14:37 | incoming | ADEYEMI | photograph attached", m)


def test_both_after_two_listed_calls_speaks_of_those_two():
    p, ids, searches = _missed()
    head = "ADEYEMI, two calls: 4 March 2026, 3:00 p.m.; 5 March, 10:00 a.m.;"
    searches = [used(p, "calls", **{"with": NOOR}, after="2026-03-04 14:00", before="2026-03-05")]
    last = part("both missed.", "shown", *ids[1:])
    got = p.refused(f"{head} both missed.", part(head, "shown", *ids[1:], searches=searches), last)
    assert "both missed" not in got, got
    taken = p.call("03-05 11:00", 30, way="incoming")
    last = part("both missed.", "shown", ids[1], taken)
    assert p.refused(f"{head} both missed.", part(head, "shown", ids[1], taken), last)


@pytest.mark.parametrize(
    ("claim", "right"),
    [
        # a number that is the claim's own count of what it lists next
        ("ADEYEMI, 4 March 2026, three sack weights: 41; 38; 44.", True),
        ("ADEYEMI, 4 March 2026, three sack weights: 41; 38; 45.", False),
        ("Footnote 7. ADEYEMI, 4 March 2026, 9:00 a.m., weights 41; 38; 44.", True),
        ("Footnote 7. ADEYEMI, 4 March 2026, 9:00 a.m., weights 41; 38; 47.", False),
        ("ADEYEMI, 4 March 2026, four sack weights: 41; 38; 44.", False),
        ("ADEYEMI, 4 March 2026, 9:00 a.m., sack weights 41, 38, 44 (sent once).", True),
        ("ADEYEMI, 4 March 2026, 9:00 a.m., sack weights 41, 38, 46 (sent once).", False),
    ],
)
def test_a_count_of_what_a_note_lists_is_no_figure_of_the_message(claim: str, right: bool):
    p = _phone()
    m = p.message("03-04 09:00", "weights 41, 38 and 44")
    got = _says(p, claim, m)
    assert (got == "") is right, got


@pytest.mark.parametrize(("days", "right"), [("4 and 9 March", True), ("4 and 8 March", False)])
def test_each_day_of_two_named_ones_is_not_every_day_between_them(days: str, right: bool):
    p = _phone()
    ids = [p.call(f"03-{d} {t}") for d in ("04", "09") for t in ("09:00", "15:00")]
    searches = [used(p, "calls", after="2026-03-04", before="2026-03-09", **{"with": NOOR})]
    first, last = days.split(" and ")
    claim = f"QUILL called ADEYEMI, {first} March and {last} 2026, two calls each day."
    got = _says(p, claim, *ids, searches=searches)
    assert (got == "") is right, got
