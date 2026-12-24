"""The day of a paragraph that writes none (core/claims/days.py): what code keeps of the model's
answer, what is sent, and what the case keeps."""

from __future__ import annotations

import pytest

from core.audit._llm_json import ModelUnavailable
from core.claims import days, places, written
from core.claims.days import DayFinder
from core.claims.places import Place
from core.contracts import GovDocParagraph
from tests.fake_model import FakeModel
from tests.test_claim_pointers import _at, _doc

PROMPT = "Days.\n{document}\nJSON only."
SENT = "On May 4, 2026 at 3:10 p.m., VANN texted ROSS."
CALL = "At 3:40 p.m., ten minutes before the deposit, ROSS called VANN."
TIE = "ten minutes before the deposit"


def _finder(*answers: dict[str, object] | str) -> DayFinder:
    return DayFinder(FakeModel({"days": list(answers)}), PROMPT)


def _answer(paragraph: int, source: int, date: str, tie: str = TIE) -> dict[str, object]:
    return {"paragraph": paragraph, "from": source, "date": date, "tie": tie}


def _found(rows: list[str], *answers: dict[str, object]) -> tuple[Place | None, list[str]]:
    """The place kept for the last paragraph, and why answers were not kept."""
    doc = _doc([(str(i), r) for i, r in enumerate(rows, 1)])
    finder = _finder(*answers)
    return finder.day(doc[-1], doc), [d.reason for d in finder.drops]


def test_the_dated_sentence_the_model_names_is_the_place():
    got, dropped = _found([SENT + " ROSS did not answer.", CALL], _answer(2, 1, "May 4, 2026"))
    assert got == Place("date", _at(1), "paragraph 1", ((0, len(SENT)),), SENT, "May 4, 2026")
    assert dropped == []


def test_a_date_named_without_its_weekday_is_the_date_as_written():
    rows = ["On Monday, May 4, 2026, VANN texted ROSS.", CALL]
    got, _ = _found(rows, _answer(2, 1, "May 4, 2026"))
    assert got is not None and got.day == "Monday, May 4, 2026"


def test_a_date_across_a_line_break_is_the_documents_own():
    broken = "1. On May 4,\n2026 at 3:10 p.m., VANN\ntexted ROSS."
    doc: list[GovDocParagraph] = _doc([("1", broken), ("2", CALL)])
    got = _finder(_answer(2, 1, "May 4, 2026")).day(doc[1], doc)
    assert got is not None and got.day == "May 4, 2026"
    assert "\n".join(broken[s:e] for s, e in got.spans) == got.words


@pytest.mark.parametrize(
    ("rows", "answer", "why"),
    [
        ([SENT, CALL], _answer(2, 1, "May 5, 2026"), "date not written in the earlier paragraph"),
        ([SENT, CALL], _answer(2, 1, "the day before"), "date not written"),
        ([SENT, CALL], _answer(2, 2, "May 4, 2026"), "not an earlier paragraph"),
        ([SENT, CALL], _answer(2, 0, "May 4, 2026"), "not an earlier paragraph"),
        ([SENT, CALL], _answer(2, 1, "May 4, 2026", "on that day"), "tie not verbatim"),
        (
            [SENT, "He left.", "On May 6, 2026, " + CALL],
            _answer(3, 1, "May 4, 2026"),
            "the paragraph writes a date itself",
        ),
        (
            [SENT, "The next day, " + CALL],
            _answer(2, 1, "May 4, 2026"),
            "the paragraph tells of another day",
        ),
        (
            [SENT, "Two days later, " + CALL],
            _answer(2, 1, "May 4, 2026"),
            "the paragraph tells of another day",
        ),
        (
            ["VANN left the night of May 4, 2026.", "At 1:20 a.m., before the deposit, he left"],
            _answer(2, 1, "May 4, 2026", "before the deposit"),
            "a time may be past midnight",
        ),
        (
            ["Between May 4 and May 9, 2026, VANN texted ROSS.", CALL],
            _answer(2, 1, "May 9, 2026"),
            "the date is an end of a period or an estimate",
        ),
        (
            ["On or about May 4, 2026, VANN texted ROSS.", CALL],
            _answer(2, 1, "May 4, 2026"),
            "the date is an end of a period or an estimate",
        ),
        (
            ['VANN texted ROSS "see u May 4, 2026".', SENT, CALL],
            _answer(3, 1, "May 4, 2026"),
            "not one calendar day",
        ),
        (["On 5/4/26 VANN texted ROSS.", CALL], _answer(2, 1, "5/4/26"), "not one calendar day"),
        (["In May 2026 VANN texted ROSS.", SENT, CALL], _answer(3, 1, "May 2026"), "not one"),
    ],
)  # fmt: skip
def test_an_answer_code_cannot_confirm_gives_no_day(rows, answer, why):
    got, dropped = _found(rows, answer)
    assert got is None
    assert len(dropped) == 1 and why in dropped[0]


def test_a_paragraph_named_twice_gets_no_day():
    both = [_answer(3, 1, "May 4, 2026"), _answer(3, 2, "May 6, 2026")]
    got, dropped = _found([SENT, "On May 6, 2026, VANN left.", CALL], *both)
    assert got is None and dropped == ["named more than once"]


def test_no_day_from_another_document():
    doc = [*_doc([("1", SENT)], "gd1"), *_doc([("2", "He left."), ("3", CALL)], "gd2")]
    finder = _finder(_answer(2, 1, "May 4, 2026"))
    assert finder.day(doc[2], doc) is None
    assert finder.model.prompts == []  # its own document writes no date: nothing to ask


def test_the_document_is_read_once_with_codes_own_numbers():
    doc = _doc([("7", SENT), (None, "THE CALLS"), ("7", CALL), ("8", "At 4 p.m. VANN left.")])
    finder = _finder(_answer(3, 1, "May 4, 2026"))
    assert finder.day(doc[2], doc) is not None and finder.day(doc[3], doc) is None
    numbered = f"[1] {SENT}\n[2] THE CALLS\n[3] {CALL}\n[4] At 4 p.m. VANN left."
    assert finder.model.prompts == [PROMPT.replace("{document}", numbered)]


def test_a_failed_call_leaves_the_document_without_days_and_says_so():
    doc = _doc([("1", SENT), ("2", CALL)])
    for model in (FakeModel("not json"), FakeModel({"days": [{"paragraph": 2}]})):
        finder = DayFinder(model, PROMPT)
        assert finder.day(doc[1], doc) is None and finder.day(doc[0], doc) is None
        assert finder.failed == {"gd1"} and len(model.prompts) == 1
        assert finder.drops[0].paragraph_id is None


def test_a_cloud_model_that_is_down_stops_the_proposal():
    def down(_prompt: str) -> str:
        raise ModelUnavailable("down")

    doc = _doc([("1", SENT), ("2", CALL)])
    with pytest.raises(ModelUnavailable):
        DayFinder(FakeModel(down), PROMPT).day(doc[1], doc)


def test_the_job_runs_only_on_the_cloud_model_and_only_once_signed(monkeypatch, tmp_path):
    (tmp_path / days.PROMPT_FILE).write_text(PROMPT, encoding="utf-8")
    monkeypatch.setattr(days, "PROMPTS_DIR", tmp_path)
    assert days.create(None) is None  # type: ignore[arg-type] - a local case: never opened
    monkeypatch.setattr(days, "PROMPTS_DIR", tmp_path / "none")
    assert days.create(None, cloud_model=FakeModel({})) is None  # type: ignore[arg-type]


def test_a_cited_place_goes_before_the_day():
    cited = 'On May 1, 2026, VANN texted ROSS "my guy is late".'
    own = 'I believe "my guy" in the message described in paragraph 1 is KERR.'
    doc = _doc([("1", cited), ("2", SENT), ("3", own)])
    day = Place("date", _at(2), "paragraph 2", ((0, len(SENT)),), SENT, "May 4, 2026")
    got = places.pick(doc[2], doc, day)
    assert got is not None and got.kind == "paragraph"
    rows = [(None, "Table 2. Calls"), (None, "Row  Date  Time\n2  05/01/2026  9:30 a.m.")]
    doc = _doc([*rows, ("1", SENT), ("2", "At 9:30 a.m. he called: row 2 of Table 2.")])
    got = places.pick(doc[3], doc, day)
    assert got is not None and got.kind == "row"


def test_dates_written_day_first_are_read():
    keys = [d.key for d in places._days("From 3 and 4 May 2026 to 11 Nov. 2025, not May 9, 2026.")]
    assert keys == [(5, 3, 2026), (5, 4, 2026), (11, 11, 2025), (5, 9, 2026)]
    assert places._days('He wrote "see u 4 May 2026".') == []


def test_a_claim_may_turn_a_day_first_date_around_but_not_change_it():
    para = "A call was made on 11 November 2025."
    assert list(written._dates("A call was made on November 11, 2025.", para)) == []
    assert list(written._dates("A call was made on 12 November 2025.", para)) == ["November 12"]
