"""Where a case stands (ui/standing.py): the one next step, from an empty case to a report that can
be saved, and the next claim, which is always the first one Claims lists under "Needs you".

The first case is walked through the screen's own forms with the scripted stand-ins of
eval/first_case_standin.py; synthetic case01, no model."""

from __future__ import annotations

import json
import re
import sqlite3
from pathlib import Path

import pytest

from core.audit import testability
from core.casework import cases
from core.contracts import ClaimStatus, EvidenceStatus
from core.db import connect
from core.review import actions
from core.review.redecide import redecide
from eval import demo
from eval import first_case_standin as standin
from tests.test_start_case import get, post, send_file, wait
from ui import standing as S
from ui.app import App

EXPERT = "expert:Test Examiner"


def _app(tmp_path: Path) -> App:
    return App(
        home=tmp_path / "cases",
        port=8765,
        expert="Test Examiner",
        components_for=standin.components_for,
        extractor_for=standin.extractor_for,
        model_check=None,
        cloud_config=tmp_path / "cloud.json",
    )


def _standing(app: App) -> S.Standing:
    conn = connect(app.case.db)
    try:
        ready = cases.readiness(app.case, conn, app._cloud_choice(conn))
        return S.standing(conn, ready)
    finally:
        conn.close()


def _solid(app: App) -> list[str]:
    main = get(app, "/").text.split("<main", 1)[1]
    return re.findall(r"class='(?:button )?primary'[^>]*>([^<]+)<", main)


def test_a_first_case_walks_the_nine_steps_in_order(tmp_path, monkeypatch):
    """Each step is the next one until it is done, and the case page has one solid button for it."""
    for name in ("ANTHROPIC_API_KEY", "MABILLON_ANTHROPIC_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    app = _app(tmp_path)
    files = standin.write_inputs(tmp_path / "inputs")
    post(app, "/case/new", name="First case")
    st = _standing(app)
    assert (st.next_step, _solid(app)) == (S.FILES, ["Add the files"])
    send_file(app, files["affidavit"], "govdoc")
    assert _standing(app).next_step == S.FILES
    assert "This case needs one more file" in get(app, "/").text
    for key, path in files.items():
        if key != "affidavit":
            send_file(app, path, "report")
    assert (_standing(app).next_step, _solid(app)) == (S.AI, ["Choose where the AI runs"])
    post(app, "/cloud/case", mode="fast", allowed="1")
    assert _standing(app).next_step == S.AI  # chosen, but no key is saved yet
    post(app, "/cloud/key", api_key="sk-ant-api03-a-dummy-that-is-not-a-real-key")
    assert (_standing(app).next_step, _solid(app)) == (S.CLAIMS, ["Go to Claims"])
    post(app, "/claims/propose")
    wait(app.jobs.current)
    assert (_standing(app).next_step, _solid(app)) == (S.CLAIMS, ["Check the claims"])
    conn = connect(app.case.db)
    claims = [r[0] for r in conn.execute("SELECT id FROM claims")]
    for cid in claims:
        actions.set_claim_status(conn, cid, ClaimStatus.ACCEPTED, EXPERT)
    assert (_standing(app).next_step, _solid(app)) == (S.PHONES, ["Say who used each phone"])
    owners = json.loads((tmp_path / "inputs" / "owners.json").read_text(encoding="utf-8"))
    for dev, src in conn.execute("SELECT id, source_id FROM devices").fetchall():
        post(app, "/stipulate", device=dev, person=owners[src])
    conn.close()
    st = _standing(app)
    assert (st.next_step, _solid(app)) == (S.AUDIT, ["Go to Run the audit"])
    assert [n for n in S.STEPS if st.done(n)] == [S.FILES, S.AI, S.CLAIMS, S.PHONES]
    post(app, "/audit/start")
    wait(app.jobs.current)
    st = _standing(app)
    assert (st.next_step, _solid(app)) == (S.REVIEW, ["Review the next claim"])
    assert st.audited and not st.again and not st.stale and len(st.judged) == len(claims)


@pytest.fixture(scope="module")
def reviewed(tmp_path_factory) -> Path:
    """The demo case after its audit: 3 claims wait on the examiner."""
    root = tmp_path_factory.mktemp("demo")
    demo.reset(root)
    (case,) = cases.list_cases(demo.cases_dir(root))
    return case.db


@pytest.fixture
def conn(reviewed: Path, tmp_path: Path):
    """A copy of it, which a test may decide in."""
    copy = tmp_path / "case.db"
    source = connect(reviewed)
    with sqlite3.connect(copy) as target:
        source.backup(target)
    source.close()
    db = connect(copy)
    yield db
    db.close()


def test_the_next_claim_is_the_first_one_claims_lists(reviewed, conn):
    app = App(reviewed, "Test Examiner", port=8765, model_check=None)
    page = get(app, "/claims").text
    cards = re.findall(r"<li class='ncard[^']*' id='need-([^']+)'>", page)
    st = S.standing(conn)
    assert [x.claim.id for x in st.waiting] == cards and st.next_claim.claim.id == cards[0]
    assert S.ask(st.next_claim) and all(S.ask(x) for x in st.waiting)


def test_a_decision_makes_re_run_the_next_step_and_a_new_name_an_audit(conn):
    st = S.standing(conn)
    assert (st.next_step, st.decided) == (S.REVIEW, ())
    item = next(i for x in st.to_review for i in S.open_items(x))
    actions.decide_evidence(conn, item.id, EvidenceStatus.ACCEPTED, EXPERT, "Read it.")
    st = S.standing(conn)
    assert (st.next_step, st.decided) == (S.RERUN, ("1 evidence decision",))
    assert not st.done(S.RERUN) and st.done(S.AUDIT)
    # a person added after the audit: only a new audit reads the records with them
    actions.add_person(conn, "Someone New", EXPERT)
    st = S.standing(conn)
    assert st.again and st.next_step == S.AUDIT and not st.done(S.AUDIT)


def test_a_reworded_claim_needs_a_new_audit(conn):
    st = S.standing(conn)
    claim = st.states[-1].claim
    actions.set_claim_status(
        conn, claim.id, ClaimStatus.EDITED, EXPERT, claim.text.rstrip(".") + ", as printed."
    )
    st = S.standing(conn)
    assert st.again and st.next_step == S.AUDIT
    assert S.ask(next(x for x in st.states if x.claim.id == claim.id)).startswith("Its words")


def test_while_an_audit_runs_it_is_the_step(conn):
    st = S.standing(conn, busy=True)
    assert st.next_step == S.AUDIT and not st.done(S.AUDIT) and not st.done(S.REVIEW)


def test_every_verdict_confirmed_leaves_the_report(conn):
    """A claim nothing could test is done once its verdict is confirmed, and the verdicts to
    confirm come in the order Claims lists them."""
    st = S.standing(conn)
    order = [S._verdict_group(x) for x in st.to_confirm]
    assert order == sorted(order, key=[g for g, _ in S.VERDICT_GROUPS].index)
    for x in st.to_review:
        for item in S.open_items(x):
            actions.decide_evidence(conn, item.id, EvidenceStatus.ACCEPTED, EXPERT, "Read it.")
        if x.agent_waiting:
            p = testability.proposals(conn, st.run)[x.claim.id]
            actions.decide_repair(conn, x.claim.id, p.run_id, p.attempt, False, EXPERT, "No.")
    redecide(conn, EXPERT)
    st = S.standing(conn)
    assert st.next_step == S.REVIEW and [x.untested for x in st.to_review] == [True]
    actions.confirm_verdict(conn, st.to_review[0].claim.id, EXPERT, "Checked by hand.")
    st = S.standing(conn)
    assert st.next_step == S.CONFIRM and st.next_claim is st.to_confirm[0]
    for x in st.to_confirm:
        actions.confirm_verdict(conn, x.claim.id, EXPERT, "Read it.")
    st = S.standing(conn)
    assert st.next_step == S.SAVE and st.done(S.CONFIRM) and st.next_claim is None


def test_what_a_case_holds(conn):
    h = S.held(conn)
    assert (h.reports, h.messages, h.calls, h.curated, h.untested) == (2, 1954, 42, 2, 2)
    assert h.documents == (("AFFIDAVIT (SYNTHETIC CASE01)", 3),)
    assert S.coverage_limit(h).startswith("Both phone reports are curated: ")


@pytest.mark.parametrize(
    "reports, curated, unknown, said",
    [
        (1, 1, 0, "The phone report is curated: whoever made it chose"),
        (3, 3, 0, "All 3 phone reports are curated: whoever made them chose"),
        (3, 1, 2, "1 of 3 phone reports is curated: whoever made it chose"),
        (3, 2, 0, "2 of 3 phone reports are curated: whoever made them chose"),
        (1, 0, 1, "Mabillon cannot tell whether the phone report holds every record, so it"),
        (4, 0, 2, "Mabillon cannot tell whether 2 of 4 phone reports hold every record, so they"),
        (2, 0, 0, ""),
        (0, 0, 0, ""),
    ],
)
def test_the_limit_says_which_reports_cannot_show_absence(reports, curated, unknown, said):
    out = S.coverage_limit(S.Held((), reports, 0, 0, curated, unknown, 0))
    assert out.startswith(said) and bool(out) == bool(said)
    assert not out or out.endswith("cannot show that something is absent.")
