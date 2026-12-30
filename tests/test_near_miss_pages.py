"""A near miss (rules 0.9.0, rule 1c; core/audit/near_miss.py) on the pages that say what waits on
the examiner and what was done: Case overview, Audit progress, Report, one record, Activity and
Settings. Each names it as Claims does, and an answer is one decision, whatever the number of the
claim's parts it is about. Synthetic case01 only, with the claims of test_near_miss.py; no model."""

from __future__ import annotations

import html
import re
import sqlite3
from collections.abc import Iterator
from pathlib import Path

import pytest

from core import pipeline
from core.audit import near_miss
from core.contracts import ClaimStatus, Verdict
from core.db import connect
from core.review import activity
from core.review.actions import confirm_verdict, override_verdict, set_claim_status
from core.review.redecide import redecide
from tests.test_near_miss import DATED, EXAMINER, NEAR, _answer, _case, _components, _state
from ui import standing as S
from ui import visits
from ui.app import App, Request

HOST = {"host": "127.0.0.1:8765"}


def _alone(folder: Path, text: str) -> sqlite3.Connection:
    """The case with one claim in it, audited, and only its near miss to answer."""
    conn = _case(folder, text)
    for (cid,) in conn.execute("SELECT id FROM claims WHERE id != 'C12'").fetchall():
        set_claim_status(conn, cid, ClaimStatus.REMOVED, EXAMINER)
    return conn


@pytest.fixture
def near(tmp_path) -> Iterator[sqlite3.Connection]:
    conn = _alone(tmp_path, NEAR)
    yield conn
    conn.close()


@pytest.fixture
def dated(tmp_path) -> Iterator[sqlite3.Connection]:
    conn = _alone(tmp_path, DATED)
    yield conn
    conn.close()


def _app(conn: sqlite3.Connection) -> App:
    path = next(row[2] for row in conn.execute("PRAGMA database_list") if row[1] == "main")
    return App(Path(path), "Dana Reyes", 8765, model_check=None)


def _words(app: App, path: str, **query: str) -> str:
    """The page as read, without the bar and the strips over it."""
    page = app.handle(Request("GET", path, query, dict(HOST)))
    assert page.status == 200, page.text[:300]
    main = re.sub(r"<(svg|style)\b.*?</\1>", "", page.text.split("<main", 1)[1], flags=re.S)
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", main)).split())


def test_every_page_that_says_what_is_next_names_the_near_miss(near):
    st = S.standing(near)
    (claim,) = st.to_review
    assert (st.next_step, S.near_misses(claim), S.ask(claim)) == (
        S.REVIEW,
        "1 near miss to answer",
        "1 near miss to answer",
    )
    app = _app(near)
    home = _words(app, "/")
    assert "1 of 1 claim needs you" in home and "1 near miss to answer. Review the next" in home
    assert "See the claim After this" in home and "all 1 claim" not in home
    run = _words(app, "/run")
    assert "C12 needs you: 1 near miss to answer." in run
    assert "Review the records 1 near miss to answer, with your reason." in run
    assert "1 near miss to answer" in _words(app, "/report")


def test_once_answered_the_verdicts_are_run_again_and_then_confirmed(near):
    _answer(near)
    st = S.standing(near)
    assert (st.next_step, st.to_review, st.decided) == (
        S.RERUN,
        (),
        ("an answer on a near miss on 1 claim",),
    )
    assert S.near_misses(_state(near)) == ""
    redecide(near, EXAMINER)
    st = S.standing(near)
    (claim,) = st.to_confirm
    assert st.next_step == S.CONFIRM and claim.decision.verdict is Verdict.CONTRADICTED
    confirm_verdict(near, "C12", EXAMINER, "Read it.")
    assert S.standing(near).next_step == S.SAVE


@pytest.mark.parametrize("text", [NEAR, DATED])
def test_a_verdict_a_near_miss_decided_is_put_down_to_nothing_else(tmp_path, text):
    """No check of the phone records went against the claim: an expert confirmed a near miss."""
    conn = _alone(tmp_path, text)
    _answer(conn)
    redecide(conn, EXAMINER)
    app = _app(conn)
    said = {path: _words(app, path) for path in ("/", "/run", "/report", "/help")}
    conn.close()
    assert "Contradicted, by a near miss an expert confirmed." in said["/"]
    # a claim whose own date is wrong is not one the phone records contradict
    for path in ("/", "/run"):
        assert "A near miss an expert confirmed goes against a key part of the claim." in said[path]
    assert "phone records contradict" not in said["/"]
    assert "1 Contradicted 1 by a near miss an expert confirmed" in said["/report"]
    assert not any("check of the phone records" in words for words in said.values())
    # Help shows a claim that was Contradicted before anyone decided anything: this one is none
    assert "Why is a claim Contradicted before I decided" in said["/help"]
    assert "An example: C12" not in said["/help"]


def test_a_verdict_an_expert_set_is_put_down_to_that_expert(tmp_path):
    """Case overview counts every Contradicted claim in one row, and its line holds for each of
    them: a verdict an expert set rests on that expert's reason, not on what the rules found."""
    conn = _case(tmp_path, NEAR)
    ids = ["C12", "C05", "C16"]
    pipeline.run_audit(conn, _components(conn), claim_ids=ids)
    for (cid,) in conn.execute("SELECT id FROM claims").fetchall():
        if cid not in ids:
            set_claim_status(conn, cid, ClaimStatus.REMOVED, EXAMINER)
    app = _app(conn)

    def said() -> str:
        return _words(app, "/").split("What the words mean ")[1].split(" Unproven ")[0]

    def set_by_hand(claim: str, verdict: Verdict = Verdict.CONTRADICTED) -> None:
        override_verdict(conn, claim, verdict, EXAMINER, "The paper log shows it.")

    set_by_hand("C05")
    assert "Contradicted An expert set this verdict, with a reason. 1" in said()
    set_by_hand("C16")
    assert "Contradicted An expert set these verdicts, each with a reason. 2" in said()
    _answer(conn)
    redecide(conn, EXAMINER)  # the two are carried, and the near miss now decides C12
    assert {x.decision.verdict for x in S.standing(conn).states} == {Verdict.CONTRADICTED}
    near = "Contradicted A near miss an expert confirmed goes against a key part of the claim."
    assert f"{near} An expert set the other 2 verdicts, each with a reason. 3" in said()
    set_by_hand("C16", Verdict.UNPROVEN)
    assert f"{near} An expert set the other verdict, with a reason. 2" in said()
    conn.close()


def test_near_misses_of_several_claims_are_added_up(near):
    st = _state(near)
    assert S.near_misses() == "" and S.near_misses(st, st) == "2 near misses to answer"


@pytest.mark.parametrize("yes", [True, False])
def test_one_answer_is_one_step_however_many_parts_it_is_about(near, yes):
    """The log holds an entry for each part of the claim (core/review/actions.py)."""
    action = near_miss.CONFIRM_ACTION if yes else near_miss.OPEN_ACTION
    _answer(near, yes=yes)
    logged = [s for s in activity.steps(near) if s.action == action]
    shown = [s for s in visits.steps(near) if s.action == action]
    assert len(logged) == 2 and len(shown) == 1 and visits.is_decision(shown[0])
    # another answer later is another step
    _answer(near, yes=yes)
    assert len([s for s in visits.steps(near) if s.action == action]) == 2


@pytest.mark.parametrize(
    ("text", "yes", "said"),
    [
        (NEAR, True, "Confirmed a near miss"),
        (NEAR, False, "Left a near miss open"),
        (DATED, True, "Confirmed the claim's date is wrong"),
        (DATED, False, "Left the claim's date open"),
    ],
)
def test_activity_and_settings_count_the_answer_as_a_decision(tmp_path, text, yes, said):
    conn = _alone(tmp_path, text)
    app = _app(conn)
    app.handle(Request("GET", "/claim", {"id": "C12"}, dict(HOST)))
    _answer(conn, yes=yes)
    app.handle(Request("GET", "/claims", {}, dict(HOST)))
    page = _words(app, "/activity", claim="C12")
    assert said in page and "1 decision" in page and "2 decisions" not in page
    from ui.account_page import _decided

    assert _decided(conn, "Dana Reyes") is True and _decided(conn, "Someone Else") is False
    conn.close()


def test_a_claim_nothing_could_test_names_its_near_miss_first(dated):
    """A weekday that is not its date's: the answer can settle the claim, so it comes before
    checking the claim by hand, which waits only once the answer is no."""
    st = S.standing(dated)
    assert st.next_claim.untested and S.ask(st.next_claim) == "Not tested: 1 near miss to answer"
    app = _app(dated)
    assert "Not tested: 1 near miss to answer. Review the next claim" in _words(app, "/")
    assert "Review the records 1 near miss to answer, with your reason." in _words(app, "/run")
    _answer(dated, yes=False)
    redecide(dated, EXAMINER)
    st = S.standing(dated)
    assert S.ask(st.next_claim) == "Not tested: check it yourself"
    said = "Review the records 1 claim to check yourself, with your reason."
    assert said in _words(app, "/run")


def test_the_claim_page_still_takes_the_answer_and_the_case_page_moves_on(near):
    app = _app(near)
    page = app.handle(Request("GET", "/claim", {"id": "C12"}, dict(HOST))).text
    card = page.split("<section class='agent' id='near-miss'>", 1)[1].split("</section>", 1)[0]
    form = {
        k: html.unescape(card.split(f"name='{k}' value='", 1)[1].split("'", 1)[0])
        for k in ("claim", "check", "seen")
    }
    form |= {"token": app.token, "next": "/", "reason": "It is this one.", "answer": "yes"}
    sent = app.handle(Request("POST", "/near-miss/answer", {}, dict(HOST), form))
    assert sent.status == 303
    conn = connect(app.case.db)
    try:
        assert S.standing(conn).next_step == S.CONFIRM
    finally:
        conn.close()
    assert "Confirm the next verdict" in _words(app, "/")
