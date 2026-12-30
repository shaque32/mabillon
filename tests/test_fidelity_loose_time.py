"""The two sentences a check writes when the claim's words for its time leave room ("shortly
after 9 p.m."), as the citation tracer reads them (eval/fidelity/check_statements.py): each result
is the real check's, then one thing about it is made untrue. Invented records only."""

from __future__ import annotations

import json
import sqlite3
from collections import Counter
from datetime import UTC, datetime
from zoneinfo import ZoneInfo

import pytest

from core.audit.checks import run_checks
from eval.fidelity.check_statements import Statements
from tests.test_about_a_day import MESSAGE, QUOTE, _message, build
from tests.test_loose_time import D2, D3, NINE, NY, OPEN, SMALL, M, _count, _filled


def _bad(conn, made, got, change: str = "", outcome: str = "") -> list[str]:  # noqa: ANN001
    s = Statements.__new__(Statements)
    s.c, s.zones, s.read, s.bad = sqlite3.connect(":memory:"), None, Counter(), []
    conn.commit()
    conn.backup(s.c)
    if change:
        s.c.execute(change)
    (row,) = [a for a in made if a.id == got.assumption_id]
    params = json.loads(row.params.model_dump_json())
    s.loose(f"C1 {got.check_name}", params, got.detail, outcome or got.outcome.value)
    s.c.close()
    assert s.read.total() == 1, got.detail
    return [what for _, what in s.bad]


@pytest.mark.parametrize(
    ("lead", "at", "guess", "too_far"),
    [
        ("At midnight on June 2, 2026", "2026-06-03T00:00:20", M, "2026-06-04T04:00:20Z"),
        ("On June 2, 2026, shortly after 9 p.m.", "2026-06-02T21:40:00", NINE, "2026-06-03T02:30:00Z"),  # noqa: E501
        ("On the night of June 2, 2026, at 1:30 a.m.", "2026-06-03T01:30:20", SMALL, "2026-06-04T05:30:20Z"),  # noqa: E501
        ("After 9 p.m. on June 2, 2026", "2026-06-05T15:00", ("2026-06-02T21:00", "2026-06-03T00:00"), "2026-06-02T14:00:00Z"),  # noqa: E501
        ("Before 9 a.m. on June 2, 2026", "2026-06-01T22:00", ("2026-06-02T08:00", "2026-06-02T09:00"), "2026-06-02T14:00:00Z"),  # noqa: E501
    ],
)  # fmt: skip
def test_the_sentence_that_names_a_record_is_held_to_its_time(lead, at, guess, too_far):
    conn = build([])
    sent = datetime.fromisoformat(at).replace(tzinfo=ZoneInfo(NY)).astimezone(UTC)
    _message(conn, "msg:p:1", f"{sent:%Y-%m-%dT%H:%M:%SZ}")
    made, why = _filled(
        conn, f'{lead}, Marcus Reyes wrote to Owner on Viber: "{QUOTE}".', lead, guess, MESSAGE
    )
    (row,) = [a for a in made if a.template_id == "record_time"]
    (got,) = [r for r in run_checks(row, conn) if r.check_name == "time"]
    assert got.outcome is OPEN
    assert not _bad(conn, made, got), why
    a = row.params.window.start_utc
    for ts, what in ((too_far, "too far"), (f"{a:%Y-%m-%dT%H:%M:%SZ}", "inside the window")):
        (found,) = _bad(conn, made, got, f"UPDATE messages SET ts_utc = '{ts}'")
        assert what in found
    assert "stored as fail" in _bad(conn, made, got, outcome="fail")[0]
    other = got.model_copy(update={"detail": got.detail.replace('words "', 'words "not ')})
    assert "the claim's time is" in _bad(conn, made, other)[0]


def test_the_sentence_of_a_count_is_held_to_the_claims_words():
    got, made, conn = _count(1, D2, D3, D3)
    assert not _bad(conn, made, got)
    assert "stored as pass" in _bad(conn, made, got, outcome="pass")[0]
    exact = made[0].params.window.model_copy(update={"raw": "From 12 to 12:01 a.m. on June 2"})
    row = made[0].model_copy(update={"params": made[0].params.model_copy(update={"window": exact})})
    assert "the claim's time is" in _bad(conn, [row], got)[0]
