"""Claims that place their act after another one and still state its own clock time ("about six
minutes later, at about 9:00 p.m."): the closed list of wordings code reads, and the ones that
keep the refusal. Every number and call is invented; the model is scripted."""

from __future__ import annotations

import pytest

from core.audit.checks import run_checks
from core.contracts import CheckOutcome
from tests.test_fill_calls import NUM, W, conn, fill  # noqa: F401  (conn is a fixture)

DAY = "On June 1, 2026"
CALLED = "Item 1 called (212) 555-0199"


def _later(words: str) -> str:
    return f"{DAY}, {words}, at about 9:00 p.m. EDT, {CALLED}."


@pytest.mark.parametrize(
    "words",
    [
        "about six minutes later",
        "approximately 20 minutes later",
        "less than a minute later",
        "a few minutes later",
        "just two hours later",
        "moments later",
        "shortly thereafter",
        "later that evening",
        "later the same day",
    ],
)
@pytest.mark.usefixtures("any_date_or_length")
def test_an_act_placed_after_another_keeps_its_own_clock_time(conn, words):  # noqa: F811
    made, _ = fill(conn, _later(words))
    assert set(made["record_time"].params.account_ids) == set(NUM)
    assert [r.outcome for r in run_checks(made["record_time"], conn)] == [CheckOutcome.PASS]


@pytest.mark.parametrize(
    "text",
    [
        f"About six minutes later, at about 9:00 p.m. EDT on June 1, 2026, {CALLED}.",
        f"{CALLED} about six minutes later, at about 9:00 p.m. EDT on June 1, 2026.",
    ],
)
def test_the_words_may_open_the_claim_or_follow_its_one_act(conn, text):  # noqa: F811
    made, _ = fill(conn, text)
    assert "record_time" in made


@pytest.mark.usefixtures("any_date_or_length")
def test_how_long_after_what_is_a_part_no_check_reads(conn):  # noqa: F811
    # No check knows the act before, so the claim waits for an examiner whatever the calls show.
    made, _ = fill(conn, _later("about six minutes later"))
    plain, _ = fill(conn, f"{DAY}, at about 9:00 p.m. EDT, {CALLED}.")
    assert "event" in made and "event" not in plain
    assert made["event"].is_core


@pytest.mark.parametrize(
    "text",
    [
        # the stated time may be the first act's
        f"{DAY}, at about 9:00 p.m. EDT, six minutes later, {CALLED}.",
        f"{CALLED} and six minutes later, at about 9:00 p.m. EDT on June 1, 2026, texted it.",
        f"{DAY}, at 8:54 p.m., Item 1 texted it; six minutes later, at 9:00 p.m., {CALLED}.",
        # a second act no "and" starts
        f"{CALLED} for a minute, calling again about six minutes later, at about 9:00 p.m. EDT on"
        " June 1, 2026.",
        f"{CALLED}, with another call about six minutes later, at about 9:00 p.m. EDT on June 1,"
        " 2026.",
        f"{CALLED} calling again about six minutes later, at about 9:00 p.m. EDT on June 1, 2026.",
        # "earlier", and a second placing of one act by another
        f"{DAY}, six minutes earlier, at about 9:00 p.m. EDT, {CALLED}.",
        f"{DAY}, six minutes later, at about 9:00 p.m. EDT, {CALLED}, which later called back.",
        # a place, not a time, after "at"
        f"{DAY}, six minutes later, at the house, {CALLED} at about 9:00 p.m. EDT.",
        # no date of the claim's own: the paragraph's may be the earlier act's
        f"About six minutes later, at about 9:00 p.m. EDT, {CALLED}.",
    ],
)
def test_other_wordings_of_one_act_after_another_stay_refused(conn, text):  # noqa: F811
    made, _ = fill(conn, text)
    assert "record_time" not in made


@pytest.mark.parametrize(
    ("words", "clock", "read"),
    [
        ("20 minutes later", "12:05 a.m.", False),
        ("20 minutes later", "12:50 a.m.", True),
        ("two hours later", "1:05 a.m.", False),
        ("several hours later", "11:05 a.m.", False),
        ("a few minutes later", "1:30 a.m.", False),
        ("later that night", "12:14 a.m.", False),
        ("later that morning", "10:14 a.m.", True),
        ("later that evening", "10:14 a.m.", False),
    ],
)
@pytest.mark.usefixtures("any_date_or_length")
def test_a_time_the_day_before_could_reach_is_refused(conn, words, clock, read):  # noqa: F811
    # "On June 1, 2026, 20 minutes later, at 12:05 a.m.": the date may be the earlier act's.
    h, m = clock.split()[0].split(":")
    start = f"2026-06-01T{int(h) % 12:02}:{m}"
    text = f"{DAY}, {words}, at {clock} EDT, {CALLED}."
    end = f"2026-06-01T{int(h) % 12:02}:{int(m) + 1:02}"
    made, f = fill(conn, text, window=W(f"{DAY}, {words}, at {clock} EDT", start, end))
    assert ("record_time" in made) is read
    assert any("times one act from another" in d.reason for d in f.drops) is not read
