"""Where a case stands (ui/standing.py): the one next step, from an empty case to a report that can
be saved, and the next claim, which is always the first one Claims lists under "Needs you".

The first case is walked through the screen's own forms with the scripted stand-ins of
eval/first_case_standin.py; synthetic case01, no model."""

from __future__ import annotations

import html
import json
import re
import sqlite3
from pathlib import Path

import pytest

from core.audit import testability
from core.casework import cases
from core.contracts import (
    ClaimStatus,
    ClaimType,
    EvidenceItem,
    EvidenceStatus,
    ExcerptSplit,
    Stance,
)
from core.db import connect
from core.restore import store
from core.review import actions
from core.review.redecide import redecide
from core.timeline.check import FLAGGED
from eval import demo
from eval import first_case_standin as standin
from tests.test_claim_type_back import _retype
from tests.test_start_case import answer_zones, get, post, send_file, wait
from ui import exhibits_page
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
        actions.set_claim_status(conn, cid, ClaimStatus.REMOVED, EXPERT)
    # the document was split into claims: what is said is that none is left
    assert (_standing(app).next_step, _solid(app)) == (S.CLAIMS, ["Go to Claims"])
    for path in ("/", "/help"):
        said = _words(app, path)
        assert "This case has no claims left" in said and "not split into claims" not in said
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
    # the question about each phone's time zone was never answered, and results wait for it: the
    # answers come first, then one more audit, which alone takes them in
    st = _standing(app)
    assert (st.next_step, _solid(app)) == (S.AUDIT, ["Go to the questions"])
    assert st.zones and st.again and not st.changed_since
    answer_zones(app)
    st = _standing(app)
    assert (st.next_step, _solid(app)) == (S.AUDIT, ["Go to Run the audit"])
    assert not st.zones and st.again and st.changed_since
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


def _screen(conn: sqlite3.Connection) -> App:
    """The screen on the test's own copy of the case."""
    path = next(row[2] for row in conn.execute("PRAGMA database_list") if row[1] == "main")
    return App(Path(path), "Test Examiner", port=8765, model_check=None)


def _words(app: App, path: str, **query: str) -> str:
    main = get(app, path, **query).text.split("<main", 1)[1]
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", main)).split())


def test_a_type_set_back_needs_a_new_audit_and_every_page_says_which_claim(conn):
    """The words are the same: what the verdict no longer fits is the type (#396)."""
    cid = _retype(conn, "communication", "content_meaning", audited=True)
    app = _screen(conn)
    post(app, "/claim/type", claim=cid)
    st = S.standing(conn)
    mine = next(x for x in st.states if x.claim.id == cid)
    assert st.again and st.next_step == S.AUDIT
    assert S.ask(mine) == "Its type changed: run the audit again"
    assert "1 with its type set back since the audit" in _words(app, "/setup")
    said = f"{mine.name} is not current: its type changed after the last audit."
    assert said in _words(app, "/report")
    record = _words(app, "/evidence", id=mine.evidence[0].id)
    assert "The claim's type was set back after this audit, so it needs the full" in record
    assert "reworded" not in record


def test_a_claim_reworded_and_set_back_is_said_to_be_both(conn):
    """What an examiner does who follows the note under such a claim. The parts on screen come
    from words and a type it no longer has."""
    cid = _retype(conn, "communication", "content_meaning", audited=True)
    app = _screen(conn)
    text = next(x.claim.text for x in S.standing(conn).states if x.claim.id == cid)
    post(app, "/claim/edit", claim=cid, status="edited", text=text.rstrip(".") + ", as printed.")
    post(app, "/claim/type", claim=cid)
    mine = next(x for x in S.standing(conn).states if x.claim.id == cid)
    assert S.ask(mine) == "Its words and type changed: run the audit again"
    said = "1 reworded since the audit, 1 with its type set back since the audit"
    assert said in _words(app, "/setup")
    said = f"{mine.name} is not current: its words and type changed after the last audit."
    assert said in _words(app, "/report")
    said = (
        "The claim was reworded and its type set back after this audit, so it needs the full audit "
        "again. The parts below come from its earlier words and type."
    )
    assert said in _words(app, "/evidence", id=mine.evidence[0].id)


def test_a_phone_report_added_after_the_audit_needs_a_new_one(conn):
    """No verdict rests on it, and running the rules again would not change that: only an audit
    looks up the records. Every page that says what is next says so."""
    assert not S.standing(conn).again
    conn.execute("UPDATE sources SET imported_at_utc = '2099-01-01T00:00:00Z' WHERE id = 'item2'")
    conn.commit()
    st = S.standing(conn)
    assert st.late == {"item2"} and st.again and st.next_step == S.AUDIT
    assert st.why_again == "A phone report was added after the last audit."
    app = _screen(conn)
    home = _words(app, "/")
    assert "The verdicts need a new audit" in home and st.why_again in home
    assert "The verdicts are up to date" not in home
    # the steps of the audit and of the rules say the same, and none says it is up to date
    assert "Something was added or changed after it" in home and "After the new audit" in home
    assert "Up to date" not in home
    assert st.why_again in _words(app, "/report")
    assert "This case is audited. A phone report was added since" in _words(app, "/setup")
    assert f"The audit is finished. {st.why_again} Run it again." in _words(app, "/run")


def test_a_claim_and_a_report_added_after_the_audit_are_both_named(conn):
    para = conn.execute("SELECT id FROM govdoc_paragraphs ORDER BY id LIMIT 1").fetchone()[0]
    actions.add_claim(conn, "X1", para, "Reyes had a phone.", ClaimType.EVENT, EXPERT)
    assert S.standing(conn).why_again == "1 claim was added or changed after the last audit."
    left_out = "Not audited Not in the last audit: no verdict yet. 1"
    assert left_out in _words(_screen(conn), "/")
    conn.execute("UPDATE sources SET imported_at_utc = '2099-01-01T00:00:00Z' WHERE id = 'item2'")
    said = "1 claim and a phone report were added or changed after the last audit."
    assert S.standing(conn).why_again == said


def _propose(conn: sqlite3.Connection, *ids: str) -> None:
    """Claims the AI proposed from a document added after the audit, which nobody has decided."""
    para = conn.execute("SELECT id FROM govdoc_paragraphs ORDER BY id LIMIT 1").fetchone()[0]
    conn.executemany(
        "INSERT INTO claims (id, paragraph_id, text, claim_type, status)"
        " VALUES (?, ?, 'Reyes had a phone.', 'event', 'proposed')",
        [(i, para) for i in ids],
    )
    conn.commit()


def _leads(app: App, path: str) -> list[tuple[str, str]]:
    """The page's solid buttons: where each goes, and its words."""
    main = html.unescape(get(app, path).text.split("<main", 1)[1])
    return re.findall(r"<a class='button primary' href='([^']+)'>([^<]+)</a>", main)


CHECK = [(S.HREF[S.CLAIMS], "Check the claims")]


def test_claims_proposed_after_an_audit_are_decided_before_the_next_one(conn):
    """No audit can start while one waits, so every page that says what is next leads to the
    claims, as Set up does, and none to an audit that could not start."""
    _propose(conn, "X1")
    st = S.standing(conn)
    assert st.again and st.undecided == 1 and st.next_step == S.CLAIMS
    app = _screen(conn)
    said = "1 proposed claim waits for you to check"
    home = _words(app, "/")
    assert f"{said} Audited " in home and "Next: step 3 of 9 Check the claims" in home
    assert "After this: run the audit again." in home
    assert said in _words(app, "/help")
    assert f"The audit is finished. {said}." in _words(app, "/run")
    report = _words(app, "/report")
    assert f"Not finished: {said}" in report and "Steps 3 and 5 to 8 of 9." in report
    assert f"3 Claims {said}. No audit can start before it is decided." in report
    assert "Check the claims and run the audit again first." in report
    assert "A copy saved now prints 1 claim with no verdict, and says so." in report
    for path in ("/", "/help", "/report", "/run"):
        assert _leads(app, path) == CHECK, path
    assert "This case is audited. 1 proposed claim needs your decision" in _words(app, "/setup")
    assert _leads(app, "/setup") == [("/setup?open=claims", "Go to the claims")]
    actions.set_claim_status(conn, "X1", ClaimStatus.ACCEPTED, EXPERT)
    assert S.standing(conn).next_step == S.AUDIT
    assert _leads(app, "/") == [(S.HREF[S.AUDIT], "Go to Run the audit")]


def test_a_case_whose_claims_were_all_removed_goes_back_to_the_claims(conn):
    for x in S.standing(conn).states:
        actions.set_claim_status(conn, x.claim.id, ClaimStatus.REMOVED, EXPERT)
    st = S.standing(conn)
    assert st.run is not None and not st.states and st.next_step == S.CLAIMS
    home = _words(_screen(conn), "/")
    assert "This case has no claims left Every one was removed." in home
    assert "Every claim was removed, so there is nothing to audit. Go to Claims" in home
    assert "After this: run the audit again." in home
    assert "This case has no claims left Go to Claims" in _words(_screen(conn), "/help")
    assert "0 of 0" not in home and "All 0" not in home and "Every record is decided" not in home
    assert not any(st.done(n) for n in (S.AUDIT, S.REVIEW, S.RERUN, S.CONFIRM))
    # Audit progress says the same, leads to the same step, and keeps what the audit read
    run = get(_screen(conn), "/run")
    assert run.status == 200
    assert "This case has no claims left" in run.text
    assert f"href='{S.HREF[S.CLAIMS]}'>Go to Claims in Set up</a>" in run.text
    assert "Every claim with its counts" in run.text and "Where the 0 claims" not in run.text


def test_one_record_behind_two_parts_of_a_claim_is_one_record_to_decide(conn):
    st = next(x for x in S.standing(conn).states if x.claim.id == "C05")
    items = S.open_items(st)
    assert len(items) == 2 and len({i.record_id for i in items}) == 1
    assert S.ask(st) == "1 message to decide, for 2 parts of the claim"
    st.evidence, st.open_contradicts = [_against(x) for x in items], 2
    assert st.contradiction_found and S.ask(st) == "1 record to confirm or dismiss"


def _against(x: EvidenceItem) -> EvidenceItem:
    return x.model_copy(update={"stance": Stance.CONTRADICTS})


def test_a_found_contradiction_counts_only_the_records_against_the_claim(conn):
    """The claim's other open records are read for something else: confirming or dismissing is
    about the ones that contradict it, as the claim's own page says."""
    st = next(x for x in S.standing(conn).states if x.claim.id == "C05")
    one, other = S.open_items(st)
    elsewhere = other.model_copy(update={"record_id": "msg:item1:Chats!99"})
    st.evidence, st.open_contradicts = [_against(one), elsewhere], 1
    assert st.contradiction_found and len({x.record_id for x in S.open_items(st)}) == 2
    assert S.ask(st) == "1 record to confirm or dismiss"


def test_the_case_page_counts_an_exhibit_as_exhibits_does(conn):
    """A line whose words stand in many messages is not found: code cannot tell which one is
    meant."""
    text = "bring the spare key\nok"
    ex = store.add_exhibit(conn, "Government Exhibit 9", text, ExcerptSplit.LINE, EXPERT)
    shown = exhibits_page.counts(conn, [ex.id])[ex.id]
    assert shown.many and shown.lines == 2
    app = _screen(conn)
    assert f"{shown.found} of 2 messages found in the phones." in _words(app, "/")
    assert f"{shown.found} of 2 messages found." in _words(app, "/exhibits")


def test_a_file_that_states_no_tool_or_version_says_so(conn):
    """A UFDR package gives no version of its tool: the file list printed "None" after it."""
    conn.execute("UPDATE sources SET tool_version = NULL WHERE id = 'item1'")
    conn.execute("UPDATE sources SET tool_name = NULL, tool_version = NULL WHERE id = 'item2'")
    conn.commit()
    tool = conn.execute("SELECT tool_name FROM sources WHERE id = 'item1'").fetchone()[0]
    app = _screen(conn)
    files = _words(app, "/").split("Files and their SHA-256 hashes", 1)[1]
    assert re.findall(r"Made by (.*?) Imported ", files)[:2] == [tool, "Not stated"]
    setup = _words(app, "/setup", open="files")
    assert f"Made by {tool} Format" in setup and "Made by Not stated Format" in setup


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
    "statuses, said",
    [
        ([], []),
        (["matches", "times", "not_tied", "absent"], []),  # none of them is flagged
        (["differs"], ["1 has its record at another time"]),
        (
            ["order", "differs", "matches", "differs"],
            ["2 have their record at another time", "1 gives another order than the records"],
        ),
        (["weekday"], ["1 names a weekday that is not its date's"]),
        (["order", "order"], ["2 give another order than the records"]),
    ],
)
def test_flagged_dates_are_said_by_what_each_is_flagged_for(statuses, said):
    assert S.flagged_dates(statuses) == said


def test_every_kind_of_date_the_timeline_flags_has_its_words():
    assert {of for of, _, _ in S._DATES} == set(FLAGGED)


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
