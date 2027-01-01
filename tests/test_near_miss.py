"""Rules 0.9.0, rule 1c: a named near miss contradicts a claim only once an expert confirms it.

`nearest_record` names the one record that says nearly what the claim says; `claim_weekday` names
a date the claim writes with the wrong day of the week. Neither decides anything. The audit, a
verdict re-run and verify-bundle read the same answers (core/audit/near_miss.confirmed), and an
answer counts only for exactly what the page showed.

Synthetic case01 only, its claims edited here to be nearly right; no model.
"""

from __future__ import annotations

import dataclasses
import html
import json
from datetime import date, datetime

import pytest

import eval.run_pipeline as rp
from core import pipeline
from core.audit import near_miss, zone_hold
from core.audit.assumption_filler import wrong_dates
from core.audit.assumptions import Proposal, local_window
from core.audit.checks.claim_date import wrong_weekday
from core.audit.invariants import check_report_text
from core.bundle import verify as verify_mod
from core.bundle.verify import FAIL, PASS
from core.contracts import CheckOutcome, ClaimStatus, ProvenanceTier, Verdict
from core.report.html import render_report, verdict_trace
from core.review.actions import (
    ReviewError,
    answer_near_miss,
    answer_zone_question,
    override_verdict,
    set_claim_status,
)
from core.review.redecide import redecide
from core.review.status import NEAR_DATE_STEP, NEAR_RECORD_STEP, NOT_TESTED, claim_state
from eval.pipeline_fakes import FAKE_REVIEW_RUN, FAKE_STANCE_RUN, FakeReviewer, PhraseLabeler
from tests.test_testability import _copy
from ui import pages

EXAMINER = "expert:Dana Reyes"
PETROV, REYES = "person:dev:item1:owner", "person:dev:item2:owner"
DAY = local_window(
    datetime(2026, 3, 19), datetime(2026, 3, 20), "America/New_York", "On March 19, 2026"
)
QUOTE = "dont call me about it, use telegram"  # the record says "text"
NEAR = f'On March 19, 2026, PETROV texted REYES: "{QUOTE}".'
DATED = "On Tuesday, March 12, 2026, PETROV texted REYES."  # a Thursday
DATE_LINE = "The claim says Tuesday, March 12, 2026. March 12, 2026 was a Thursday."


def _rows(claim, quote: str) -> list[Proposal]:  # noqa: ANN001
    """What a filler keeps of the edited claims: the quoted message's sender and time, and the
    date rows code adds."""
    from core.audit.assumption_filler import _date_row

    dates = [_date_row(raw, day) for raw, day in wrong_dates(claim.text)]
    if quote not in claim.text:
        return dates
    return [
        Proposal("sender", {"quoted_text": quote, "person_ids": [PETROV]}),
        Proposal(
            "record_time",
            {"quoted_text": quote, "person_ids": [PETROV, REYES], "window": DAY},
        ),
        *dates,
    ]


def _components(conn, quote: str = QUOTE, rows=None, filler=None):  # noqa: ANN001, ANN202
    comps = pipeline.real_components(
        conn,
        replace={"labeler": PhraseLabeler(), "reviewer": FakeReviewer(False)},
        filler=filler or (lambda claim, _allowed: rows or _rows(claim, quote)),
    )
    comps.reviewable = lambda item: False
    comps.model_runs = (*comps.model_runs, FAKE_STANCE_RUN, FAKE_REVIEW_RUN)
    return comps


def _case(folder, text: str = NEAR, quote: str = QUOTE, body: str | None = None):  # noqa: ANN001, ANN202
    conn = rp.build_case("case01", folder / "case01.db")
    if body is not None:
        with conn:
            n = conn.execute(
                "UPDATE messages SET body = ? WHERE body = 'dont text me about it, use telegram'",
                (body,),
            ).rowcount
        assert n
    set_claim_status(conn, "C12", ClaimStatus.EDITED, EXAMINER, text=text)
    # The examiner says both phones kept the zone their files state: read in a zone far from
    # New York, March 19 does not hold the 2:22 p.m. record, so the phone-zone hold would drop
    # the near miss (tests/test_zone_hold.py).
    for did in ("dev:item1", "dev:item2"):
        answer_zone_question(conn, did, zone_hold.KEPT, EXAMINER)
    pipeline.run_audit(conn, _components(conn, quote), claim_ids=["C12"])
    return conn


@pytest.fixture
def near(tmp_path):  # noqa: ANN001, ANN201
    conn = _case(tmp_path)
    yield conn
    conn.close()


@pytest.fixture
def dated(tmp_path):  # noqa: ANN001, ANN201
    conn = _case(tmp_path, DATED)
    yield conn
    conn.close()


def _state(conn):  # noqa: ANN001, ANN202
    st = claim_state(conn, "C12")
    assert st is not None
    return st


def _verdict(conn) -> Verdict:  # noqa: ANN001
    return _state(conn).decision.verdict


def _answer(conn, yes: bool = True, actor: str = EXAMINER, **over) -> None:  # noqa: ANN001, ANN003
    for g in near_miss.groups(_state(conn).near):
        kw = {"seen": near_miss.group_seen(g), **over}
        answer_near_miss(conn, "C12", g[0].check.id, yes, actor, "I read it.", **kw)


def _verified(conn) -> list[str]:  # noqa: ANN001
    out = verify_mod._Out()
    verify_mod._verdicts(conn, pipeline.view_run(conn), {}, out)
    return [f.level for f in out.items]


# ---------------------------------------------------------------- one record is close


def test_a_near_record_is_named_and_decides_nothing(near):
    st = _state(near)
    assert {n.check.check_name for n in st.near} == {"nearest_record"}
    for n in st.near:
        assert n.check.outcome is CheckOutcome.INCONCLUSIVE and len(n.check.record_ids) == 1
        assert 'It says "text" where the claim says "call"' in n.check.detail
        assert "None has these words" in n.check.detail
    assert _verdict(near) is Verdict.UNPROVEN and st.label == "Unproven"
    assert len(st.near) == 2 and len(near_miss.groups(st.near)) == 1  # sender and time rows
    step = NEAR_RECORD_STEP.format(n="1 record", it="it")
    assert any(step == text for _p, text in st.needs())
    assert html.escape(step) in render_report(near)
    assert _verified(near) == [PASS]


@pytest.mark.parametrize(
    ("app", "service", "claimed", "offered"),
    [
        # the phone's own messages, no service stored: it may be the iMessage the claim names
        ("Native Messages", None, "iMessage", False),
        # a service stored, or another company's app: it is not the one the claim names
        ("Native Messages", "sms", "iMessage", True),
        ("Signal", None, "iMessage", True),
        ("Native Messages", None, "WhatsApp", True),
    ],
)
def test_a_message_that_may_be_on_the_app_claimed_is_not_called_on_another_app(
    tmp_path, app, service, claimed, offered
):
    words = "dont text me about it, use telegram"
    conn = rp.build_case("case01", tmp_path / "case01.db")
    ids = [r[0] for r in conn.execute("SELECT id FROM messages WHERE body = ?", (words,))]
    with conn:
        for mid in ids:
            thread = "SELECT thread_id FROM messages WHERE id = ?"
            conn.execute(f"UPDATE threads SET app = ? WHERE id = ({thread})", (app, mid))
            conn.execute("DELETE FROM message_services WHERE message_id = ?", (mid,))
            if service:
                row = (mid, service, service)
                conn.execute("INSERT INTO message_services VALUES (?, ?, ?)", row)
    both = {"person_ids": [PETROV, REYES], "window": DAY}
    row = Proposal("record_time", {"quoted_text": words, "channels": [claimed], **both})
    text = f'On March 19, 2026, PETROV wrote to REYES on {claimed}: "{words}".'
    set_claim_status(conn, "C12", ClaimStatus.EDITED, EXAMINER, text=text)
    pipeline.run_audit(conn, _components(conn, rows=[row]), claim_ids=["C12"])
    said = [n.check.detail for n in _state(conn).near]
    assert bool(said) is offered, said
    on = f"{app}, stored as SMS" if service else app
    assert all(f"It is on {on}, and the claim says {claimed}" in d for d in said)


def test_a_yes_contradicts_from_the_next_verdict_run_and_a_no_takes_it_back(near):
    _answer(near)
    assert _verdict(near) is Verdict.UNPROVEN and _state(near).stale  # until they re-run
    redecide(near, EXAMINER)
    st = _state(near)
    assert st.decision.verdict is Verdict.CONTRADICTED and not st.stale and not st.near_waiting
    assert set(st.decision.cited_check_ids) == {n.check.id for n in st.near}
    assert _verified(near) == [PASS]
    page = render_report(near)
    assert page.count("An expert confirmed that the claim is about this record and is wrong") == 1
    _answer(near, yes=False)
    assert _state(near).stale
    redecide(near, EXAMINER)
    assert _verdict(near) is Verdict.UNPROVEN and not _state(near).near_waiting
    assert _verified(near) == [PASS]


def test_an_answer_needs_an_expert_a_reason_and_what_the_page_shows(near):
    n, seen_ = _state(near).near[0], near_miss.group_seen(_state(near).near)
    for actor, cid, reason, seen, why in (
        ("counsel:Lee", n.check.id, "Read.", seen_, "expert"),
        ("ai:reviewer", n.check.id, "Read.", seen_, "expert"),
        (EXAMINER, n.check.id, " ", seen_, "say why"),
        (EXAMINER, "check:nothing", "Read.", seen_, "no such near miss"),
        (EXAMINER, n.check.id, "Read.", "0" * 64, "changed after the page"),
    ):
        with pytest.raises(ReviewError, match=why):
            answer_near_miss(near, "C12", cid, True, actor, reason, seen=seen)
    assert not near.execute(
        "SELECT 1 FROM audit_log WHERE action LIKE 'near_miss.%'"
    ).fetchone()  # fmt: skip


def test_an_answer_lapses_when_the_claim_or_the_finding_changes(near):
    old = {n.check.id: n.seen for n in _state(near).near}
    _answer(near)
    pipeline.run_audit(near, _components(near), claim_ids=["C12"])
    assert _verdict(near) is Verdict.CONTRADICTED  # the same finding on the same claim
    assert _verified(near) == [PASS]
    set_claim_status(near, "C12", ClaimStatus.EDITED, EXAMINER, text=NEAR + " He meant it.")
    assert _verified(near) == [PASS]  # the run it was decided in still follows from the log
    pipeline.run_audit(near, _components(near), claim_ids=["C12"])
    st = _state(near)
    assert st.decision.verdict is Verdict.UNPROVEN and len(st.near_waiting) == len(st.near)
    assert not set(old.values()) & {n.seen for n in st.near}
    assert _verified(near) == [PASS]


def test_taking_the_claim_out_and_putting_it_back_keeps_the_answer(near):
    _answer(near)
    redecide(near, EXAMINER)
    set_claim_status(near, "C12", ClaimStatus.REMOVED, EXAMINER)
    set_claim_status(near, "C12", ClaimStatus.ACCEPTED, EXAMINER)
    assert all(n.answer is not None and n.answer.confirmed for n in _state(near).near)
    redecide(near, EXAMINER)
    assert _verdict(near) is Verdict.CONTRADICTED and FAIL not in _verified(near)


def test_words_with_a_comma_between_them_keep_the_claim_in_the_report(tmp_path):
    quote = "i cleared some that chat from here"
    text = f'On March 19, 2026, PETROV texted REYES: "{quote}".'
    conn = _case(tmp_path, text, quote, body="i deleted, all that chat from here")
    left_out: dict[str, str] = {}
    page = html.unescape(render_report(conn, left_out=left_out))
    assert not left_out and "deleted, all" in page
    conn.close()


def test_verify_bundle_refuses_an_answer_no_expert_gave(near, tmp_path):
    _answer(near)
    redecide(near, EXAMINER)
    copy = _copy(near, tmp_path)
    copy.execute(
        "UPDATE audit_log SET actor = 'counsel:Lee' WHERE action = ?",
        (near_miss.CONFIRM_ACTION,),
    )
    assert _verified(copy).count(FAIL) >= 2  # the answers, and the verdict that rests on them
    copy.close()


def test_a_message_that_uses_a_word_mabillon_never_says_is_cited(tmp_path):
    """The near miss prints the record's words: they are cited, on the page and in the report."""
    from ui.pages import Page, claim_page

    quote = "i cleared that chat, all of it"
    text = f'On March 19, 2026, PETROV texted REYES: "{quote}".'
    conn = _case(tmp_path, text, quote, body="i deleted that chat, all of it")
    try:
        assert 'It says "deleted"' in _state(conn).near[0].check.detail
        for yes in (None, True):
            if yes:
                _answer(conn)
                redecide(conn, EXAMINER)
            check_report_text(render_report(conn))
            check_report_text(claim_page(conn, Page("t", EXAMINER), "C12"))
    finally:
        conn.close()


# ---------------------------------------------------------------- the claim's own date


def test_a_wrong_weekday_waits_and_the_claim_stays_not_tested(dated):
    st = _state(dated)
    (n,) = st.near
    assert n.is_date and n.check.detail == DATE_LINE and n.check.record_ids == ()
    assert st.label == NOT_TESTED and st.untested
    assert any(text == NEAR_DATE_STEP for _p, text in st.needs())
    assert st.evidence == []  # no record is retrieved for it, and no model is asked
    assert _verified(dated) == [PASS]
    page = html.unescape(render_report(dated))
    assert "No record can settle it, because it is about the claim's own words" in page
    assert "It needs a passing check" not in page[page.index('id="C12"') : page.index('id="C13"')]


def test_a_confirmed_date_says_what_it_does_not_mean_under_the_verdict(dated):
    _answer(dated)
    redecide(dated, EXAMINER)
    st = _state(dated)
    assert st.decision.verdict is Verdict.CONTRADICTED and st.label == "Contradicted"
    said = (
        f"Contradicted on its date. {DATE_LINE} An expert confirmed that the date is wrong as "
        "written. This does not say that the event did not happen."
    )
    page = render_report(dated)
    body = page.split('id="C12"', 1)[1]
    after = body.split('<span class="verdict', 1)[1].split("</span></p>", 1)[1]
    assert after.startswith(f"<p><strong>{said}</strong></p>")
    assert _verified(dated) == [PASS]
    # the expert's own verdict over it is the last word: the bold line would deny it
    override_verdict(dated, "C12", Verdict.UNPROVEN, EXAMINER, "I read the page again.")
    body = render_report(dated).split('id="C12"', 1)[1].split('id="C13"', 1)[0]
    assert "<p><strong>Contradicted on its date" not in body
    assert said in body  # the rules' own reason stays in the list of reasons
    # nor does the claim's own checklist say the expert found it wrong
    assert "Wrong, as an expert confirmed" not in pages._must_be_true(dated, _state(dated))


def test_the_verdict_trace_names_the_expert_a_near_miss_rests_on(dated):
    _answer(dated)
    redecide(dated, EXAMINER)
    trace = verdict_trace(dated, _state(dated))
    (line,) = [r for r in trace.split("<tr>") if "claim_weekday" in r]
    assert "<td>Relied on</td>" in line and f"Expert confirmed: {EXAMINER}" in line
    assert "None needed" not in line
    _answer(dated, yes=False)  # taken back: the verdict shown is no longer current
    assert "that answer no longer stands" in verdict_trace(dated, _state(dated))


def test_a_confirmed_near_miss_is_never_shown_as_records_found(dated):
    # rule 2 keeps the coverage an accepted record gave, and the verdict rests on the near miss
    _answer(dated)
    redecide(dated, EXAMINER)
    st = _state(dated)
    (row,) = {n.assumption.id for n in st.near}
    held = tuple(
        c.model_copy(update={"covered": True, "tier": ProvenanceTier.CONFIRMED})
        if c.assumption_id == row
        else c
        for c in st.decision.coverage
    )
    st = dataclasses.replace(st, decision=st.decision.model_copy(update={"coverage": held}))
    page = pages._must_be_true(dated, st)
    assert "Wrong, as an expert confirmed" in page
    assert "Records found (confirmed)" not in page


@pytest.mark.parametrize(
    ("text", "found"),
    [
        (DATED, ["Tuesday, March 12, 2026"]),
        ("At 9:10 p.m. Tuesday March 12, 2026, X called.", ["Tuesday March 12, 2026"]),
        ("On the night of Tuesday,\nMarch 12, 2026, X called.", ["Tuesday, March 12, 2026"]),
        ("On Thursday, March 12, 2026, X called.", []),  # right
        ("Between Monday and Tuesday, March 12, 2026, X called.", []),  # two days
        ("On Tuesday, March 12, 2026, in fact a Thursday, X called.", []),  # corrects itself
        ("On Tuesday, March 12, X called in 2026.", []),  # its year is not beside it
        ("On Tuesday, March 12 to March 14, 2026, X called.", []),  # a range
        ('X wrote "see you on Tuesday, March 12, 2026".', []),  # the message's date
        ("On Tuesday, February 30, 2026, X called.", []),  # no such day
        # the last day there is: no day after it to end its range on, and it stopped the audit
        ("On Monday, December 31, 9999, X called.", []),
        ("On Monday, December 30, 9999, X called.", ["Monday, December 30, 9999"]),
    ],
)
def test_only_a_plain_date_with_its_own_year_is_read(text, found):
    assert [raw for raw, _day in wrong_dates(text)] == found


def test_every_weekday_of_four_centuries_is_the_calendars():
    names = "Monday Tuesday Wednesday Thursday Friday Saturday Sunday".split()
    for y in range(1900, 2101, 7):
        for m in range(1, 13):
            day = date(y, m, 1 + (y + m) % 28)
            for i, name in enumerate(names):
                raw = f"{name}, {day:%B} {day.day}, {day.year}"
                assert wrong_weekday(raw) == (day.isoweekday() - 1 != i), raw


# ---------------------------------------------------------------- the page


def test_the_claim_page_shows_what_was_searched_and_takes_the_answer(tmp_path):
    from ui.app import App, Request

    _case(tmp_path).close()
    app = App(tmp_path / "case01.db", "Dana Reyes", 8765, model_check=None)
    host = {"host": "127.0.0.1:8765"}
    page = app.handle(Request("GET", "/claim", {"id": "C12"}, dict(host))).body.decode()
    card = page.split("<section class='agent' id='near-miss'>", 1)[1].split("</section>", 1)[0]
    for words in ("Nearest record", "Searched:", "Yes, and the claim is wrong about it",
                  "Is the claim about this message?"):  # fmt: skip
        assert words in card
    form = {k: card.split(f"name='{k}' value='", 1)[1].split("'", 1)[0] for k in
            ("claim", "check", "seen")}  # fmt: skip
    form = {k: html.unescape(v) for k, v in form.items()} | {"token": app.token, "next": "/"}
    form |= {"reason": "It is this one.", "answer": "yes"}
    app.handle(Request("POST", "/near-miss/answer", {}, dict(host), form))
    conn = pipeline.db.connect(tmp_path / "case01.db")
    try:
        assert _verdict(conn) is Verdict.CONTRADICTED
        actor, payload = conn.execute(
            "SELECT actor, payload_json FROM audit_log WHERE action = ?",
            (near_miss.CONFIRM_ACTION,),
        ).fetchone()
        assert actor == EXAMINER and json.loads(payload)["reason"] == "It is this one."
    finally:
        conn.close()
