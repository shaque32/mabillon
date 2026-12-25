"""A check that meets an odd claim refuses or passes it; it never stops the step, and says the same
in every process. Every name is made up."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from core.audit import claim_days
from core.audit import claim_search as cs
from core.audit.claim_answer import AnswerCheck, ClaimAnswer
from tests.test_claim_search_grounds import HI, _phone, _shown


@pytest.mark.parametrize(
    "claim",
    [
        "Investigators identified QUILL and ADEYEMI and LIND.",
        "ADEYEMI and QUILL were in contact",
        "QUILL called ADEYEMI in the ten weeks before January 1, 0001.",
        "QUILL called ADEYEMI in the ten weeks before December 31, 9999.",
    ],
)
def test_no_claim_breaks_the_checks(claim: str):
    p = _phone()
    a, b = p.call("03-04 10:00", way="incoming"), p.call("03-04 11:00", way="incoming")
    assert isinstance(_shown(p, claim, a, b), str)


def test_nobody_answered_is_what_a_missed_mark_says():
    p = _phone()
    c = p.call("03-04 10:00", None, way="missed")
    for end in ("but nobody answered", "but no one picked up", "but QUILL did not answer"):
        assert _shown(p, f"ADEYEMI called QUILL, {end}.", c) == ""


def test_between_two_days_is_not_between_two_people():
    p = _phone()
    p.account("+16465550144")
    m = p.message("03-04 10:00", HI, out=True)
    p.conn.execute(
        "INSERT INTO message_recipients VALUES (?, ?, NULL)", (m, "acc:SMS:+16465550144")
    )
    assert "stands in a group chat" not in _shown(
        p, "Between March 1 and March 5, 2026, QUILL sent a message.", m
    )


def test_a_check_that_breaks_refuses_the_answer(monkeypatch: pytest.MonkeyPatch):
    p = _phone()
    m = p.message("03-04 10:00", HI)
    words = "ADEYEMI texted QUILL."
    answer = ClaimAnswer.model_validate(
        {"parts": [{"words": words, "finding": "shown", "why": "It is there.",
                    "records": [{"id": m, "quote": HI}]}]}
    )  # fmt: skip
    check = AnswerCheck(p.conn)
    assert cs._refusals(check, words, answer, ()) == []

    def broken(*_: object) -> list[str]:
        raise RecursionError

    monkeypatch.setattr(check, "problems", broken)
    assert "could not check" in cs._refusals(check, words, answer, ())[0]
    long = answer.model_copy(deep=True)
    long.parts[0].why = "x" * (cs.MAX_CHECKED + 1)
    assert "characters" in cs._refusals(check, words, long, ())[0]


def test_figures_that_are_no_day_name_no_day() -> None:
    sent = datetime(2026, 3, 4, 12, tzinfo=UTC)
    for text in ("the shop is open 24/7", "code 0/0/00", "since february 30"):
        assert claim_days.told([(text, sent)]).days == set()
    assert claim_days.told([("it lands march 12", sent)]).days == {(2026, 3, 12)}
