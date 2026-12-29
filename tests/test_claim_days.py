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
CALL = "At 3:40 p.m., right before the deposit, ROSS called VANN."
TIE = "right before the deposit"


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
            "not one calendar day",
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


MET = ", VANN met ROSS at the marina."
AT_915 = "At 9:15 p.m., VANN called ROSS."


def _kept(source: str, own: str, date: str, *between: str) -> str | None:
    """The day kept for `own` when the model names `source` and that date."""
    rows = [source, *between, own]
    got, _ = _found(rows, _answer(len(rows), 1, date, own[:12]))
    return got.day if got else None


@pytest.mark.parametrize(
    ("said", "date"),
    [
        # a list, a range or another choice, however it is joined
        ("On May 4 and 6, 2026", "May 4"),
        ("During May 4 through 6, 2026", "May 4 through 6, 2026"),
        ("On May 4/5, 2026", "May 4/5, 2026"),
        ("On 4 or 6 May 2026", "6 May 2026"),
        ("On May 4, 2026 or May 5, 2026", "May 4, 2026"),
        ("On either May 4 or May 5, 2026", "May 5, 2026"),
        ("On May 4, 2026, May 6, 2026, and May 8, 2026", "May 4, 2026"),
        ("On May 4, 2026 or 5", "May 4, 2026"),
        ("On May 4, 2026 and again on the sixth", "May 4, 2026"),
        ("On May 4, 2026 and the following Monday", "May 4, 2026"),
        ("On May 4, 2026 (5/5/2026 in UTC)", "May 4, 2026"),
        # not that day, or not only that day
        ("On May 4, 2026 or thereabouts", "May 4, 2026"),
        ("On May 4, 2026 (est.)", "May 4, 2026"),
        ("Starting on May 4, 2026", "May 4, 2026"),
        ("From May 4, 2026 onward", "May 4, 2026"),
        ("As of May 4, 2026", "May 4, 2026"),
        ("Not on May 4, 2026, but another time", "May 4, 2026"),
        ("Before 9 p.m. on May 4, 2026", "May 4, 2026"),
        ("Two days after May 4, 2026", "May 4, 2026"),
        # no full date, or no such day
        ("On May 4", "May 4"),
        ("On Friday, May 4, 2026", "May 4, 2026"),  # a Monday
        ("On February 30, 2026", "February 30, 2026"),
    ],
)
def test_a_dated_paragraph_that_does_not_write_one_day_gives_none(said, date):
    assert _kept(said + MET, AT_915, date) is None


@pytest.mark.parametrize(
    "own",
    [
        "The following Monday at 9:15 p.m., VANN called ROSS.",
        "On the 7th at 9:15 p.m., VANN called ROSS.",
        "On the seventh, at 9:15 p.m., VANN called ROSS.",
        "At 9:15 p.m. (Friday) VANN called ROSS.",
        "On 5/7 at 9:15 p.m., VANN called ROSS.",
        "In late May VANN called ROSS at 9:15 p.m.",
        "In 2025, at 9:15 p.m., VANN called ROSS.",
        "Another night, at 9:15 p.m., VANN called ROSS.",
        "At 9:15 p.m. on his next visit VANN called ROSS.",
        "The evening after, at 9:15 p.m., VANN called ROSS.",
        "The evening of Friday, at 9:15 p.m., VANN called ROSS.",
        "A month passed. At 9:15 p.m. VANN called ROSS.",
        "That night, a week later, at 9:15 p.m., VANN called ROSS.",
        "At 9:15 p.m., 24 hours on, VANN called ROSS.",
        "The next time VANN called ROSS was at 9:15 p.m.",
        "Later, at 9:15 p.m., VANN called ROSS.",
        "On Christmas Eve at 9:15 p.m., VANN called ROSS.",
    ],
)
def test_a_paragraph_that_may_tell_of_another_day_gets_none(own):
    assert _kept("On May 4, 2026" + MET, own, "May 4, 2026") is None


LATE = "On May 4, 2026, at 11:50 p.m." + MET


@pytest.mark.parametrize(
    ("source", "own"),
    [
        (LATE, "At 12:40 a.m., VANN called ROSS."),
        (LATE, "At 12:40 a.m. (05:40 UTC), VANN called ROSS."),
        (LATE.replace("p.m.", "p.m. (04:50 UTC)"), "At 12:40 a.m., VANN called ROSS."),
        (LATE, "At 1:15 VANN called ROSS."),
        (LATE, "At 7:15 a.m., VANN called ROSS."),
        (LATE, "At dawn, VANN called ROSS."),
        (LATE, "Twenty minutes later, VANN called ROSS."),
        ("On May 4, 2026, at 2 p.m." + MET, "At 9:15 a.m., VANN called ROSS."),
        ("On May 4, 2026, at 12:10 a.m." + MET, "Twenty minutes earlier, at 11:50 p.m., he left."),
        ("On May 4, 2026" + MET, "Later that night, at 1:20 a.m., VANN called ROSS."),
        ("On May 4, 2026" + MET, "At 11:50 p.m. VANN called. At 12:20 a.m. ROSS called."),
    ],
)
def test_no_day_when_a_midnight_may_lie_between(source, own):
    assert _kept(source, own, "May 4, 2026") is None


def test_a_midnight_may_pass_in_a_paragraph_between():
    own = "At 12:40 p.m., VANN called ROSS."
    assert _kept("On May 4, 2026" + MET, own, "May 4, 2026") == "May 4, 2026"
    assert _kept("On May 4, 2026" + MET, own, "May 4, 2026", "At 11:50 p.m. VANN left.") is None


@pytest.mark.parametrize(
    ("source", "own"),
    [
        ("On May 4, 2026, at 7:50 p.m.", "Later that night, at 9:15 p.m., VANN called ROSS."),
        ("On May 4, 2026, at 7:50 p.m.", "The night of the robbery, at 9:15 p.m., VANN called."),
        ("On May 4, 2026, at 2:50 p.m.", "After that, VANN called ROSS from 7th Street."),
        ("On May 4, 2026, at 7:50 p.m.", "On the second phone, a call was made at 9:15 p.m."),
        ("On May 4, 2026, at 7:50 p.m.", 'At 9:15 p.m. VANN wrote "tomorrow, on the 7th".'),
        ("On Monday evening, May 4, 2026", AT_915),
        ("At about 7:50 p.m. on May 4, 2026", AT_915),
        ("Between 7 p.m. and 8 p.m. on May 4, 2026", AT_915),
        ("On the night of May 4, 2026", AT_915),
        ("On May 4, 2026, a man later identified as KERR came. On May 4, 2026", AT_915),
    ],
)
def test_words_that_keep_to_the_day_cost_no_day(source, own):
    got = _kept(source + MET, own, "May 4, 2026")
    assert got is not None and got.endswith("May 4, 2026")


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
    monkeypatch.setattr(days, "ON", True)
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
    assert places._days("Phone 3 may be his.") == []


@pytest.mark.parametrize(
    ("text", "want"),
    [
        ("March 5 and 7, 2026", [(3, 5, 2026), (3, 7, 2026)]),
        ("March 5 through 7, 2026", [(3, 5, 2026), (3, 7, 2026)]),
        ("March 5, 7 and 9, 2026", [(3, 5, 2026), (3, 7, 2026), (3, 9, 2026)]),
        ("Mar. 5th or the 6th", [(3, 5, None), (3, 6, None)]),
        ("March 5/6, 2026", [(3, 5, 2026), (3, 6, 2026)]),
        ("from March 5 to 9 p.m.", [(3, 5, None)]),
        ("On March 5, 14 calls and 3 texts", [(3, 5, None)]),
        ("March 5 to 7 April 2026", [(3, 5, None), (4, 7, 2026)]),
        ("Item 5 May 6, 2026", [(5, 6, 2026)]),
    ],
)
def test_every_day_of_a_list_or_range_is_read(text, want):
    assert [d.key for d in places._days(text)] == want


def test_a_claim_may_give_the_second_day_its_paragraph_writes():
    cited = Place("paragraph", _at(1), "paragraph 1", ((0, len(SENT)),), SENT)
    para = "On March 5 and 7, 2026, VANN called ROSS."
    assert places.stray_days("On March 7, 2026, VANN called ROSS.", para, [cited]) == []
    assert places.stray_days("On March 6, 2026, VANN called.", para, [cited]) == ["March 6, 2026"]


def test_a_claim_may_turn_a_day_first_date_around_but_not_change_it():
    para = "A call was made on 11 November 2025."
    assert list(written._dates("A call was made on November 11, 2025.", para)) == []
    assert list(written._dates("A call was made on 12 November 2025.", para)) == ["November 12"]
