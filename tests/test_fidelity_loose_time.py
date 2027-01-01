"""The two sentences a check writes when the claim's words for its time leave room ("shortly
after 9 p.m."), as the citation tracer reads them (eval/fidelity/check_statements.py): each result
is the real check's, then one thing about it is made untrue. Invented records only."""

from __future__ import annotations

import json
import re
import sqlite3
from collections import Counter
from datetime import UTC, datetime
from zoneinfo import ZoneInfo

import pytest

from core.audit import zone_hold
from core.audit.checks import run_checks
from eval.fidelity.check_statements import Statements
from tests.test_about_a_day import MESSAGE, QUOTE, _message, build
from tests.test_loose_time import D2, D3, NINE, NY, OPEN, SMALL, M, _count, _filled, _window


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


LEADS = (
    "shortly after 9 p.m.", "soon after 9 p.m.", "just after 9 p.m.", "right after 9 p.m.",
    "immediately after 9 p.m.", "seconds after 9 p.m.", "a few minutes after 9 p.m.",
    "a moment after 9 p.m.", "a little after 9 p.m.", "not long after 9 p.m.",
    "a little before 9 p.m.", "right before 9 p.m.", "not long before about 9 p.m.",
    "about 9 p.m.", "at approximately 9 p.m.", "around 9:00 p.m.", "roughly 21:00",
)  # fmt: skip


@pytest.mark.parametrize("words", LEADS)
def test_each_way_to_say_near_a_time_is_read(words):
    """What the check leaves open, for a message or for a count, the tracer reads as it stands:
    six of these it called another check's sentence or too far (CodeRabbit on #413)."""
    lead, held = f"On June 2, 2026, {words}", 0
    text = f'On June 2, 2026, about 9 p.m., Marcus Reyes wrote to Owner on Viber: "{QUOTE}".'
    ends = ("2026-06-02T20:59", "2026-06-02T21:01")
    for at in ("20:15", "20:35", "20:50", "21:20", "21:29", "21:55"):
        conn = build([])
        sent = datetime.fromisoformat(f"2026-06-02T{at}").replace(tzinfo=ZoneInfo(NY))
        _message(conn, "msg:p:1", f"{sent.astimezone(UTC):%Y-%m-%dT%H:%M:%SZ}")
        made, _ = _filled(conn, text, "On June 2, 2026, about 9 p.m.", NINE, MESSAGE)
        (row,) = [a for a in made if a.template_id == "record_time"]
        row = zone_hold.with_window(row, _window(lead, *ends))
        (got,) = [r for r in run_checks(row, conn) if r.check_name == "time"]
        if got.outcome is OPEN and "The claim's words" in got.detail:
            held += 1
            assert _bad(conn, [row], got) == [], at
    assert held, "no time of these is left open"
    near = 0
    for other in ("2026-06-03T01:20:00Z", "2026-06-03T00:45:00Z"):
        got, made, conn = _count(1, "2026-06-03T01:00:10Z", other, raw=lead)
        row = zone_hold.with_window(made[0], _window(lead, *ends))
        (got,) = [r for r in run_checks(row, conn) if r.check_name == got.check_name]
        if "The claim's words" in got.detail:
            near += 1
            assert _bad(conn, [row], got) == [], other
    assert near or not re.search("after|before", words)
