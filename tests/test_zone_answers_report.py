"""The report's lines for the phone-zone hold (core/audit/zone_hold.py, signed 2026-12-25).

Each answer about a phone's time zone is listed in Limitations like a given zone, with the signed
question and answer and who gave it and when. A phone answered "I don't know", or one with a
result that waits and no answer yet, is listed there too. A claim with a result that waits prints
the signed line beside its window, and its held check's detail shows as stored. All data is
synthetic case01; the held result is written into the stored audit, as the hold stores one.
"""

from __future__ import annotations

import html
import json
import sqlite3
from datetime import UTC, datetime

import pytest

from core import pipeline
from core.audit import zone_hold
from core.audit.invariants import check_report_text
from core.contracts import TimeWindow
from core.db import connect
from core.report.html import _limitations, render_report, sources
from core.review import actions
from core.review.status import claim_states
from eval import run_pipeline
from eval.pipeline_fakes import fake_components

EXPERT = "expert:Test Expert"
OTHER_EXPERT = "expert:Second Expert"
T1 = datetime(2026, 12, 25, 8, 0, tzinfo=UTC)
T2 = datetime(2026, 12, 25, 9, 30, tzinfo=UTC)
ZONE = "America/New_York"
HELD_CLAIM = "C02"
WINDOW = TimeWindow(
    start_utc=datetime(2026, 3, 13, 1, 0, tzinfo=UTC),
    end_utc=datetime(2026, 3, 13, 1, 59, 59, 999999, tzinfo=UTC),
    tz=ZONE,
    raw="March 12 at 9 p.m.",
)


def _hold(conn: sqlite3.Connection, claim_id: str) -> str:
    """Store the claim's one check as the hold stores a result that waits: its window read in the
    zone dev:item1's file states, inconclusive, its detail carrying HELD_MARK. Returns the
    detail."""
    (st,) = [s for s in claim_states(conn) if s.claim.id == claim_id]
    a = st.assumptions[0]
    params = a.params.model_copy(update={"window": WINDOW, "device_ids": ("dev:item1",)})
    conn.execute(
        "UPDATE assumptions SET params_json = ? WHERE id = ?", (params.model_dump_json(), a.id)
    )
    c = next(r for r in st.checks if r.assumption_id == a.id)
    detail = (
        f"{c.detail} {zone_hold.HELD_MARK} read in {ZONE} it is pass; "
        "read in America/Chicago it would be fail."
    )
    conn.execute(
        "UPDATE check_results SET outcome = 'inconclusive', detail = ? WHERE id = ?",
        (detail, c.id),
    )
    conn.commit()
    return detail


@pytest.fixture
def audited(tmp_path):
    path = tmp_path / "case.db"
    run_pipeline.build_case("case01", path).close()  # type: ignore[attr-defined]
    conn = connect(path)
    pipeline.run_audit(conn, fake_components(accept=True))
    conn.commit()
    yield conn
    conn.close()


@pytest.fixture
def held(audited):
    return audited, _hold(audited, HELD_CLAIM)


def _block(report: str, claim_id: str) -> str:
    return report.split(f'<div class="claim" id="{claim_id}">', 1)[1].split('<div class="claim"')[0]


def _limits(report: str) -> str:
    return report.split("<h2>Limitations</h2>", 1)[1].split("<h2>", 1)[0]


def _item(limits: str, did: str) -> str:
    (li,) = [x for x in limits.split("<li>") if f"({did})" in x and "time zone" in x]
    return li


def test_both_phones_of_case01_are_asked_the_signed_question(audited):
    assert [(d, z) for d, _label, z in zone_hold.asked(audited)] == [
        ("dev:item1", ZONE),
        ("dev:item2", ZONE),
    ]


@pytest.mark.parametrize("answer", [k for k, _ in zone_hold.CHOICES])
def test_each_answer_is_listed_with_who_gave_it_when_and_the_signed_words(audited, answer):
    actions.answer_zone_question(audited, "dev:item2", answer, EXPERT, lambda: T1)
    text = _limitations(audited, sources(audited))
    li = _item(text, "dev:item2")
    words = dict(zone_hold.CHOICES)[answer]
    assert html.escape(f"\u201c{zone_hold.QUESTION.format(zone=ZONE)}\u201d") in li
    assert html.escape(f"\u201c{words}\u201d") in li
    assert html.escape(EXPERT) in li and "2026-12-25T08:00:00Z" in li
    assert "is an expert statement, not a finding" in li and "did not verify it" in li
    # no other answer's words are listed for it
    assert all(html.escape(w) not in li for k, w in zone_hold.CHOICES if k != answer)
    check_report_text(text)


def test_the_newest_answer_is_the_one_listed(audited):
    actions.answer_zone_question(audited, "dev:item1", zone_hold.KEPT, EXPERT, lambda: T1)
    actions.answer_zone_question(audited, "dev:item1", zone_hold.OTHER, OTHER_EXPERT, lambda: T2)
    li = _item(_limitations(audited, sources(audited)), "dev:item1")
    assert html.escape("\u201cNo, it was in another zone\u201d") in li
    assert html.escape(OTHER_EXPERT) in li and "2026-12-25T09:30:00Z" in li
    assert html.escape(EXPERT) not in li and "Yes, it kept this zone" not in li


def test_i_dont_know_is_listed_in_limitations_and_its_results_are_not_used(held):
    conn, _ = held
    actions.answer_zone_question(conn, "dev:item1", zone_hold.UNKNOWN, EXPERT, lambda: T1)
    report = render_report(conn)
    check_report_text(report)
    li = _item(_limits(report), "dev:item1")
    assert html.escape("\u201cI don't know\u201d") in li
    assert li.endswith("Results that another zone would change are not used.</li>")
    assert "is not answered" not in _limits(report)


def test_a_phone_with_a_result_that_waits_and_no_answer_is_listed_as_not_answered(held):
    conn, _ = held
    report = render_report(conn)
    check_report_text(report)
    limits = _limits(report)
    li = _item(limits, "dev:item1")
    assert "A question about a phone's time zone is not answered." in html.unescape(li)
    assert html.escape(f"\u201c{zone_hold.QUESTION.format(zone=ZONE)}\u201d is not answered") in li
    assert "Results that another zone would change are not used until it is." in li
    # the other phone has no result that waits, so nothing is listed for it
    assert not [x for x in limits.split("<li>") if "(dev:item2)" in x and "time zone" in x]
    # once the expert says it kept its zone, nothing waits for it
    actions.answer_zone_question(conn, "dev:item1", zone_hold.KEPT, EXPERT, lambda: T2)
    limits = _limits(render_report(conn))
    assert "is not answered" not in limits
    assert "Results that another zone would change stand as read in that zone." in limits


def test_no_phone_is_listed_when_nothing_waits_and_nobody_answered(audited):
    report = render_report(audited)
    check_report_text(report)
    assert "time zone is not answered" not in report
    assert "answer about a phone&#x27;s time zone" not in report


def test_the_waits_line_stands_only_on_a_claim_with_a_result_that_waits(held):
    conn, detail = held
    report = render_report(conn)
    check_report_text(report)
    line = zone_hold.WAITS_LINE.format(zone=ZONE, date="March 12, 2026")
    states = claim_states(conn)
    (st,) = [s for s in states if s.claim.id == HELD_CLAIM]
    assert zone_hold.waits_lines(conn, st.assumptions, st.checks) == [line]
    block = _block(report, HELD_CLAIM)
    assert block.count(html.escape(line)) == 1
    # beside the window: before the assumptions that state it
    assert block.index(html.escape(line)) < block.index("<th>Assumption</th>")
    # the held check's own detail shows as stored
    assert html.escape(detail) in block
    assert report.count(html.escape(zone_hold.WAITS_LINE.split("{zone}")[0])) == 1
    for other in states:
        if other.claim.id != HELD_CLAIM:
            assert "zone-wait" not in _block(report, other.claim.id)


def test_a_stored_window_reads_back_as_written(held):
    conn, _ = held
    (st,) = [s for s in claim_states(conn) if s.claim.id == HELD_CLAIM]
    assert st.assumptions[0].params.window == WINDOW
    assert zone_hold.held_results(st.checks)
    assert json.loads(st.assumptions[0].params.model_dump_json())["device_ids"] == ["dev:item1"]
