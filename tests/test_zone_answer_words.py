"""What the phone-zone hold's words say once the examiner answers (fidelity's reading of the new
sentences and the overseer's ruling, 2026-12-29): the signed waits line, its link and the
stored "Waits for the examiner's answer" detail show only while the question is unanswered;
after "No" or "I don't know" a line says the result is not used, with the answer given; after
"Yes" neither. Every line says what is not used, never what a claim's verdict will be. An answer
newer than the audit is said to be one the audit did not use; a zone answer is named among the
changes that need the full audit; a near miss the hold dropped lists its phone in Limitations.

Synthetic case01 (model-free, C10: "At 2:31 a.m. on March 5, 2026", which another zone reads
otherwise) and the scripted demo; no model.
"""

from __future__ import annotations

import html
import re
import sqlite3
from pathlib import Path

import pytest

import eval.run_pipeline as rp
from core import pipeline
from core.audit import zone_hold
from core.audit.invariants import check_report_text
from core.report.html import render_report
from core.review import actions
from core.review.status import STALE_AUDIT, changed_since_audit, claim_state
from tests.test_zone_hold import EXAMINER, NY, PHONES, _components, _near_case
from tests.test_zone_question_ui import _get, _post, app, built  # noqa: F401 (fixtures)

WORDS = dict(zone_hold.CHOICES)
SIGNED = zone_hold.WAITS_LINE.format(zone=NY, date="March 5, 2026")


def _not_used(answer: str) -> str:
    return zone_hold.NOT_USED_LINE.format(zone=NY, date="March 5, 2026", answer=WORDS[answer])


def _answer(conn: sqlite3.Connection, answer: str) -> None:
    for did in PHONES:
        actions.answer_zone_question(conn, did, answer, EXAMINER)
    conn.commit()


def _audit(conn: sqlite3.Connection) -> None:
    pipeline.run_audit(conn, _components(conn), claim_ids=["C10"])
    conn.commit()


def _block(report: str, claim_id: str) -> str:
    return report.split(f'<div class="claim" id="{claim_id}">', 1)[1].split('<div class="claim"')[0]


def _limits(report: str) -> list[str]:
    part = report.split("<h2>Limitations</h2>", 1)[1].split("<h2>", 1)[0]
    items = [html.unescape(re.sub(r"<[^>]+>", "", x)) for x in part.split("<li>")]
    return [x for x in items if "a phone's time zone" in x]


def _c10(conn: sqlite3.Connection):  # noqa: ANN202
    st = claim_state(conn, "C10")
    assert st is not None
    return st


@pytest.fixture
def case01(tmp_path: Path):  # noqa: ANN201
    conn = rp.build_case("case01", tmp_path / "case01.db")
    yield conn
    conn.close()


# ---------------------------------------------------------------- answered before the audit


def test_unanswered_the_signed_line_and_detail_show_and_the_phone_is_listed(case01):
    _audit(case01)
    st = _c10(case01)
    (held,) = zone_hold.held_results(st.checks)
    assert zone_hold.HELD_MARK in held.detail and zone_hold.NOT_USED_MARK not in held.detail
    assert zone_hold.zone_lines(case01, st.assumptions, st.checks) == [(SIGNED, True)]
    report = render_report(case01)
    check_report_text(report)
    assert html.unescape(_block(report, "C10")).count(SIGNED) == 1
    items = _limits(report)
    assert len(items) == 2 and all("is not answered" in x for x in items)
    assert all(
        x.endswith("Results that another zone would change are not used until it is.")
        for x in items
    )
    assert not any("stay unproven" in x for x in items)


@pytest.mark.parametrize("answer", [zone_hold.OTHER, zone_hold.UNKNOWN])
def test_after_no_or_i_dont_know_the_result_is_said_not_used_with_the_answer(case01, answer):
    _answer(case01, answer)
    _audit(case01)
    st = _c10(case01)
    (held,) = zone_hold.held_results(st.checks)
    # the stored detail says why it is not used, never that it waits for an answer
    assert zone_hold.HELD_MARK not in held.detail
    assert f"{zone_hold.NOT_USED_MARK} \u201c{WORDS[answer]}\u201d:" in held.detail
    assert zone_hold.waits_lines(case01, st.assumptions, st.checks) == []
    assert zone_hold.zone_lines(case01, st.assumptions, st.checks) == [(_not_used(answer), False)]
    report = render_report(case01)
    check_report_text(report)
    block = html.unescape(_block(report, "C10"))
    assert _not_used(answer) in block and SIGNED not in block
    assert "waits for your answer" not in block and "Waits for the examiner" not in block
    items = _limits(report)
    assert len(items) == 2
    tail = {
        zone_hold.OTHER: "Results that another zone would change are not used: Mabillon does not "
        "read another zone for the phone.",
        zone_hold.UNKNOWN: "Results that another zone would change are not used.",
    }[answer]
    assert all(x.endswith(tail) and f"\u201c{WORDS[answer]}\u201d" in x for x in items)
    assert not any("stay unproven" in x or "before this answer" in x for x in items)


def test_after_yes_no_line_shows_and_the_results_stand(case01):
    _answer(case01, zone_hold.KEPT)
    _audit(case01)
    st = _c10(case01)
    assert zone_hold.held_results(st.checks) == []
    assert zone_hold.zone_lines(case01, st.assumptions, st.checks) == []
    report = render_report(case01)
    block = html.unescape(_block(report, "C10"))
    assert SIGNED not in block and "this result is not used" not in block
    items = _limits(report)
    assert len(items) == 2
    assert all(
        x.endswith("Results that another zone would change stand as read in that zone.")
        for x in items
    )


def test_two_phones_answered_differently_name_both_answers(case01):
    actions.answer_zone_question(case01, PHONES[0], zone_hold.OTHER, EXAMINER)
    actions.answer_zone_question(case01, PHONES[1], zone_hold.UNKNOWN, EXAMINER)
    _audit(case01)
    st = _c10(case01)
    (held,) = zone_hold.held_results(st.checks)
    both = f"\u201c{WORDS[zone_hold.OTHER]}\u201d and \u201c{WORDS[zone_hold.UNKNOWN]}\u201d"
    assert f"{zone_hold.NOT_USED_MARK} {both}:" in held.detail
    ((line, waits),) = zone_hold.zone_lines(case01, st.assumptions, st.checks)
    assert not waits and f"was {both}, so this result is not used." in line


def test_one_phone_unanswered_keeps_the_signed_line(case01):
    actions.answer_zone_question(case01, PHONES[0], zone_hold.OTHER, EXAMINER)
    _audit(case01)
    st = _c10(case01)
    (held,) = zone_hold.held_results(st.checks)
    assert zone_hold.HELD_MARK in held.detail
    assert zone_hold.zone_lines(case01, st.assumptions, st.checks) == [(SIGNED, True)]


# ---------------------------------------------------------------- answered after the audit


@pytest.mark.parametrize("answer", [k for k, _ in zone_hold.CHOICES])
def test_an_answer_newer_than_the_audit_is_said_to_be_unused_by_it(case01, answer):
    _audit(case01)
    _answer(case01, answer)
    st = _c10(case01)
    assert st.explain_lines() == [STALE_AUDIT]  # Not current until the full audit
    report = render_report(case01)
    check_report_text(report)
    items = _limits(report)
    assert len(items) == 2
    assert all(
        x.endswith("The audit in this report ran before this answer and did not use it.")
        for x in items
    )
    assert not any("stand as read" in x or "are not used" in x for x in items)
    # beside the window: the answer given now decides which line, never the signed one
    block = html.unescape(_block(report, "C10"))
    assert SIGNED not in block
    want = [] if answer == zone_hold.KEPT else [(_not_used(answer), False)]
    assert zone_hold.zone_lines(case01, st.assumptions, st.checks) == want


def test_not_current_asks_for_the_full_audit_after_a_zone_answer(case01):
    _audit(case01)
    run = pipeline.view_run(case01)
    assert run is not None and changed_since_audit(case01, run) == []
    _answer(case01, zone_hold.KEPT)
    assert changed_since_audit(case01, run) == ["a phone's time zone changed"]
    assert "Run the full audit again" in STALE_AUDIT[1]


# ---------------------------------------------------------------- a near miss the hold dropped


def test_a_near_miss_the_hold_dropped_lists_its_phones_in_limitations(tmp_path):
    conn = _near_case(tmp_path, "near")
    try:
        st = claim_state(conn, "C12")
        assert st is not None
        assert [r for r in st.checks if r.check_name == "nearest_record"] == []
        assert zone_hold.held_results(st.checks) == []  # nothing else of C12 is held
        (entry,) = [
            p
            for p in pipeline.finished_claims(conn, pipeline.last_run(conn)["run_id"])
            if p["claim_id"] == "C12"
        ]
        assert entry[zone_hold.NEAR_HELD] == list(PHONES)
        items = _limits(render_report(conn))
        assert len(items) == 2 and all("is not answered" in x for x in items)
    finally:
        conn.close()


def test_a_near_miss_kept_leaves_no_entry_and_no_item(tmp_path):
    conn = _near_case(tmp_path, "three-days", days=3)
    try:
        (entry,) = [
            p
            for p in pipeline.finished_claims(conn, pipeline.last_run(conn)["run_id"])
            if p["claim_id"] == "C12"
        ]
        assert zone_hold.NEAR_HELD not in entry
        assert _limits(render_report(conn)) == []
    finally:
        conn.close()


# ---------------------------------------------------------------- the claim page


def _held_claim(app) -> str:  # noqa: ANN001, F811
    from core.db import connect
    from core.review.status import claim_states

    conn = connect(app.case.db)
    try:
        states = claim_states(conn, run=pipeline.view_run(conn))
        return next(st.claim.id for st in states if zone_hold.held_results(st.checks))
    finally:
        conn.close()


def _lines(page: str) -> list[str]:
    return re.findall(r"<p class='zone-waits'>.*?</p>", page)


def test_the_claim_page_shows_the_signed_line_and_link_only_while_unanswered(app):  # noqa: F811
    cid = _held_claim(app)
    lines = _lines(_get(app, "/claim", id=cid))
    assert lines and all("href='/#zone-question'" in x for x in lines)
    assert all("so it waits for your answer" in html.unescape(x) for x in lines)


@pytest.mark.parametrize("answer", [k for k, _ in zone_hold.CHOICES])
def test_the_claim_page_after_each_answer(app, answer):  # noqa: F811
    from core.db import connect

    cid = _held_claim(app)
    conn = connect(app.case.db)
    dids = [d for d, _label, _zone in zone_hold.asked(conn)]
    conn.close()
    for did in dids:
        _post(app, "/device/zone-answer", device=did, answer=answer)
    page = _get(app, "/claim", id=cid)
    text = html.unescape(page)
    assert "so it waits for your answer" not in text
    lines = _lines(page)
    if answer == zone_hold.KEPT:
        assert lines == []
    else:
        assert lines and all("href=" not in x for x in lines)
        said = (
            f"The answer about the phone's zone was \u201c{WORDS[answer]}\u201d, so this "
            "result is not used."
        )
        assert all(said in html.unescape(x) for x in lines)
    assert STALE_AUDIT[1] in text  # Not current says what to run
    assert "A phone's time zone changed after the last audit." in text


def test_an_answer_changed_after_the_audit_lists_the_one_the_audit_used_too(case01):
    _answer(case01, zone_hold.KEPT)
    _audit(case01)
    _answer(case01, zone_hold.OTHER)
    items = _limits(render_report(case01))
    assert len(items) == 4  # per phone: the answer the audit read, then the newer one
    for did in PHONES:
        mine = [x for x in items if f"({did})" in x]
        assert f"\u201c{WORDS[zone_hold.KEPT]}\u201d" in mine[0]
        assert mine[0].endswith(
            "Results that another zone would change stand as read in that zone."
        )
        assert f"\u201c{WORDS[zone_hold.OTHER]}\u201d" in mine[1]
        assert mine[1].endswith(
            "The audit in this report ran before this answer and did not use it."
        )


def test_limitations_read_the_answers_of_the_audit_the_report_shows(case01):
    """A newer audit that stopped after finishing a claim is the one the report shows: an answer
    given before it began is the one it used, never one it "ran before" (Claude review of
    e0e6013f)."""
    _answer(case01, zone_hold.KEPT)
    _audit(case01)
    _answer(case01, zone_hold.OTHER)
    _audit(case01)
    (newest,) = case01.execute(
        "SELECT id FROM pipeline_runs ORDER BY started_at_utc DESC, id DESC LIMIT 1"
    ).fetchone()
    with case01:
        case01.execute("UPDATE pipeline_runs SET status = 'stopped' WHERE id = ?", (newest,))
    assert pipeline.view_run(case01)["run_id"] == newest != pipeline.last_run(case01)["run_id"]
    items = _limits(render_report(case01))
    assert len(items) == 2  # one per phone: the answer the shown audit read
    assert all(f"\u201c{WORDS[zone_hold.OTHER]}\u201d" in x for x in items)
    assert not any("ran before this answer" in x for x in items)
