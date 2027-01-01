"""Words that turn a message round and that a report of it leaves out (core/audit/claim_undone.py),
after a fresh reader's pass of 2026-12-30. Everything here is made up."""

from __future__ import annotations

import pytest

from tests.test_claim_marks import _answer

TOLD = "On March 4, 2026, QUILL told NOOR "


@pytest.mark.parametrize(
    ("said", "body", "why"),
    [
        ("that he sold the lamp", "i almost sold the lamp", "undone"),
        ("that he sold the lamp", "was gonna sell the lamp but nobody came", "undone"),
        ("that he locked the shed", "i forgot to lock the shed", "undone"),
        ("that he had the ladder", "i no longer have the ladder, sorry", "undone"),
        ("that he would drive to Akron", "if i drive to Akron we lose a day", "undone"),
        ("that the lamp was broken", "the lamp could have been broken", "undone"),
        ("to come at 6 p.m.", "come at 6 in the morning", "in the morning"),
        ("that the shed cost $200 a month", "the shed is $200 a week", "a month"),
        ("that he sold four lamps for $30 each", "sold four lamps for $30 total", "'each'"),
        ("that he would be back in 3 days", "i was back 3 days ago", "there"),
        ("that Otto owed Dana", "Dana owes Otto", "other way round"),
        ("that he gave Otto $40 and Dana $70", "gave Otto $70 and Dana $40", "'40 otto'"),
        ("to drive him home", "ill drive you home", "will do it"),
        ("that the shop opened at 9", "the shop on 9th opened", "9th"),
    ],
)
def test_a_word_that_turns_the_message_round_is_not_left_out(said, body, why):
    assert why in _answer(f"{TOLD}{said}.", body, "shown")
    assert _answer(f"{TOLD}{said}.", body, "differs") == ""


@pytest.mark.parametrize(
    ("said", "body"),
    [
        ("that he almost sold the lamp", "i almost sold the lamp"),
        ("that he sold the lamp", "i almost gave up but i sold the lamp"),
        ("to call Otto", "if you are up, call Otto"),
        ("to come at 6 p.m.", "come at 6 tonight"),
        ("that the shed cost $200 a month", "the shed is $200 monthly"),
        ("that he would be back in 3 days", "back in 3 days"),
        ("that Otto met Dana", "Dana met Otto"),
        ("to drive him home", "drive me home"),
    ],
)
def test_and_a_fair_report_beside_it_stands(said, body):
    assert _answer(f"{TOLD}{said}.", body, "shown") == ""


def test_who_did_it_after_by_is_held_back_though_the_message_says_so():
    got = _answer(f"{TOLD}that Dana had been hit by Otto.", "Otto hit Dana", "shown")
    assert "no expert tied it" in got


@pytest.mark.parametrize(
    ("said", "body", "refused"),
    [
        ("that he had 24 lamps", "i have two dozen lamps", True),
        ("that he owed Otto $3,000", "i owe Otto 3 grand", True),
        ("that he had 24 lamps", "i have 24 coats", False),
        ("that he had 24 lamps", "i have at most 24 lamps", False),
        ("that he had 24 lamps", "you have 24 lamps", False),
        ("that he had 24 lamps", "i dont have 24 lamps", False),
    ],
)
def test_the_same_number_in_the_same_words_is_no_difference(said, body, refused):
    assert ("it does not differ" in _answer(f"{TOLD}{said}.", body, "differs")) is refused
