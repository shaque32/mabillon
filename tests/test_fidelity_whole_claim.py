"""What a check or a reason says of a claim's rough words, as the citation tracer reads it
(eval/fidelity/room_left.py, not_tested.py): each result is the real check's, then one thing about
it is made untrue. Invented records only."""

from __future__ import annotations

import json
import sqlite3
from collections import Counter

import pytest

from core import pipeline
from core.audit import assumption_filler
from core.audit.assumption_filler import MANY_RANGES, NOT_READ, ON_THE_EDGE
from core.audit.checks import CHECKS
from core.pipeline import not_tested_reason
from eval.fidelity.check_statements import Statements
from eval.fidelity.not_tested import ERRORED, NOT_SET_UP, UNSETTLED, untrue
from tests.test_told_or_typed import DAY, LATER, QUOTE, case
from tests.test_whole_claim import _row, _window, duration_range

NOT_ANSWERED = assumption_filler.NOT_ANSWERED.format("")  # on no app the claim names
M, C = "msg:s:1", "call:s:1"


def _bad(conn, row, got, change: str = "", detail: str = "", outcome: str = "") -> list[str]:  # noqa: ANN001
    s = Statements.__new__(Statements)
    s.c, s.zones, s.read, s.bad = sqlite3.connect(":memory:"), None, Counter(), []
    conn.commit()
    conn.backup(s.c)
    if change:
        s.c.execute(change)
    params = json.loads(row.params.model_dump_json())
    for read in (s.loose, s.rounded):
        read(f"C1 {got.check_name}", params, detail or got.detail, outcome or got.outcome.value)
    s.c.close()
    assert s.read.total() == 1, got.detail
    return [what for _, what in s.bad]


def _sent() -> sqlite3.Connection:
    conn = case(DAY, None)  # at 16:00
    conn.commit()  # the switch is read between transactions only
    conn.execute("PRAGMA foreign_keys = OFF")
    conn.execute("UPDATE messages SET id = ?", (M,))
    conn.execute("UPDATE message_recipients SET message_id = ?", (M,))
    return conn


@pytest.mark.parametrize(
    ("raw", "start", "end", "near", "far"),
    [
        ("at about 4:20 p.m.", "16:12", "16:28", "15:50", "15:48"),
        ("at approximately 3:30 p.m.", "15:22", "15:38", "15:00", "14:58"),
        ("between approximately 2:00 and 3:45 p.m.", "13:52", "15:53", "16:15", "16:17"),
        ("between 2:00 p.m. and about 3:45 p.m.", "14:00", "15:53", "16:15", "16:17"),
        ("after about 4:15 p.m.", "16:15", "23:59", "15:45", "15:43"),
    ],
)
def test_a_time_that_is_about_leaves_half_an_hour(raw, start, end, near, far):
    conn = _sent()
    row = _row(quoted_text=QUOTE, window=_window(raw, start, end))
    got = CHECKS["time"].run(row, conn)
    assert "leave room for the time of" in got.detail
    assert not _bad(conn, row, got)
    to = "UPDATE messages SET ts_utc = '{}T{}:00Z'"
    assert not _bad(conn, row, got, to.format(DAY, near))
    (found,) = _bad(conn, row, got, to.format(DAY, far))
    assert "too far" in found
    assert "stored as pass" in _bad(conn, row, got, outcome="pass")[0]
    other = got.detail.replace('words "', 'words "not ')
    assert "the claim's time is" in _bad(conn, row, got, detail=other)[0]


def test_a_count_from_a_time_that_is_about():
    conn = _sent()
    w = _window("from about 3:50 p.m. to 6:00 p.m.", "15:42", "18:00")
    row = _row("message_count", window=w, expected_count=0, count_op="eq", device_ids=("d",))
    got = CHECKS["count"].run(row, conn)
    assert "can mean another time" in got.detail
    assert not _bad(conn, row, got)
    exact = _row("message_count", window=_window("from 3:50 p.m.", "15:42", "18:00"),
                 expected_count=0, count_op="eq", device_ids=("d",))  # fmt: skip
    assert "the claim's time is" in _bad(conn, exact, got)[0]


@pytest.mark.parametrize(
    ("words", "seconds"), [("two minutes", 119), ("two minutes", 114), ("half an hour", 1790)]
)
def test_a_round_length_is_held_to_the_call(words, seconds):
    conn = case(LATER, DAY)
    conn.execute("UPDATE calls SET id = ?, duration_s = ?", (C, seconds))
    w = _window("June 2, 2026", "00:00", "23:59")
    row = _row(channels=("call",), duration_s=duration_range(words), window=w)
    got = CHECKS["time"].run(row, conn)
    assert "gives a round length" in got.detail
    assert not _bad(conn, row, got)
    low = duration_range(words)[0]
    for old, new, what in (
        (f"({seconds} s)", f"({seconds - 1} s)", "is stored as"),
        (f"{low} s or more", f"{low + 60} s or more", "the claim's length"),
        ("is no more than", "are no more than", "says are of 1"),
        ("s short of it", "s off it", "in a form"),
    ):
        assert old in got.detail
        assert any(what in x for x in _bad(conn, row, got, detail=got.detail.replace(old, new)))
    assert any("s short" in x for x in _bad(
        conn, row, got, "UPDATE calls SET duration_s = 60",
        got.detail.replace(f"({seconds} s)", "(60 s)")))  # fmt: skip


TEXT = 'On June 2, 2026, before 10 p.m., Marcus Reyes never spoke to DIAZ’s "that app" there.'


@pytest.mark.parametrize(
    ("why", "wrong"),
    [
        (f'{NOT_READ}"never", "there"', ""),
        (f'{NOT_READ}"never", "that app"', "no word of the claim"),  # only in the quoted words
        (f'{NOT_READ}"ever"', "no word of the claim"),
        (f"{NOT_READ}never", "in a form"),
        (f'{ON_THE_EDGE.format("minute")}"before 10 p.m."', ""),
        (f'{ON_THE_EDGE.format("day")}"June 2"', ""),
        (f'{ON_THE_EDGE.format("hour")}"June 2"', "in a form"),
        (f'{MANY_RANGES}"before 10 p.m."', ""),
        (f'{MANY_RANGES}"to 10 p.m."', "no word of the claim"),
        (NOT_ANSWERED, ""),
        ("no person named X", ""),
    ],
)
def test_the_words_a_reason_names_are_the_claims(why, wrong):
    conn = sqlite3.connect(":memory:")
    bad = untrue(conn, TEXT, not_tested_reason([why]))
    assert (wrong in " ".join(bad)) if wrong else bad == [], bad
    if why == NOT_ANSWERED:
        assert untrue(conn, TEXT.replace("spoke", "wrote"), not_tested_reason([why]))


def test_a_claim_whose_records_were_searched_says_so():
    assert UNSETTLED == pipeline.UNSETTLED
    read, other = f'{NOT_READ}"never"', "no person named X"
    said = not_tested_reason([other, read])
    conn = sqlite3.connect(":memory:")
    assert said.startswith(UNSETTLED) and untrue(conn, TEXT, said) == []
    for bad in (
        said.replace(UNSETTLED, NOT_SET_UP),
        not_tested_reason([other]).replace(NOT_SET_UP, UNSETTLED),
    ):
        assert "whether the records were searched" in " ".join(untrue(conn, TEXT, bad))
    late = f"{UNSETTLED} Refused: {other}; {read}."
    assert "is not first" in " ".join(untrue(conn, TEXT, late))


def test_a_claim_the_code_failed_on_names_only_the_kind_of_error():
    assert ERRORED == pipeline.ERRORED
    said = f"{ERRORED} Refused: the code stopped with KeyError."
    conn = sqlite3.connect(":memory:")
    assert untrue(conn, TEXT, said) == []
    assert untrue(conn, TEXT, said.replace("KeyError", "KeyError: 'October'"))
