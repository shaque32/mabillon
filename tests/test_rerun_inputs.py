"""Re-running the verdicts reuses the last full audit's assumptions, searches and checks. Those
read more than the records: who used each phone, whose account is whose, the names of people, phones
and accounts, each phone's time zone, the document's own events, and which phone reports the case
holds. Once one of these has changed, only a full audit may give a verdict, and every page and the
report say so (bug hunt of 2026-12-30: C05 became Supported, because the re-run forgot the owner its
stored check had used).

Synthetic case01 with the demo's scripted answers; no model."""

from __future__ import annotations

import html
import re
import shutil
import sqlite3
import tempfile
import zipfile
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.parse import parse_qsl, quote

import pytest

from cli.main import main
from core import pipeline
from core.audit import case_events, zone_hold
from core.bundle import export
from core.bundle.verify import FAIL, NOTE, verify_bundle
from core.casework import cases, cloud
from core.contracts import ClaimStatus, EvidenceStatus, IdentityLinkStatus, Stance, Verdict
from core.db import connect
from core.hypotheses import explain
from core.report import html as report_html
from core.review import account_names, actions, audit_log, status
from core.review.actions import ReviewError
from core.review.redecide import redecide
from core.review.status import case_changed_after, claim_state, claim_states
from eval import demo
from eval.synthetic import paired as planted
from ui.app import App, Request

EXPERT = "expert:Test Expert"
PHONES = ("dev:item1", "dev:item2")
# the seven claims of the demo that rest on whose phone is whose: without an owner stated, the
# audit reads none of them as decided
ON_THE_USERS = ("C03", "C04", "C05", "C08", "C10", "C11", "C14")


@pytest.fixture(scope="module")
def built(tmp_path_factory) -> Path:
    root = tmp_path_factory.mktemp("demo-inputs")
    demo.reset(root)
    return root


@pytest.fixture
def root(built, tmp_path) -> Path:
    out = tmp_path / "demo"
    shutil.copytree(built, out)
    return out


@pytest.fixture
def conn(root) -> Iterator[sqlite3.Connection]:
    (case,) = cases.list_cases(demo.cases_dir(root))
    c = connect(case.db)
    yield c
    c.close()


def _audit(conn: sqlite3.Connection) -> None:
    pipeline.run_audit(conn, demo._components(conn, demo.load_gold()))


def _verdicts(conn: sqlite3.Connection) -> dict[str, str]:
    return {st.claim.id: st.decision.verdict.value for st in claim_states(conn) if st.decision}


# ---------------------------------------------------------------- what an audit reads


def _user_changed(conn: sqlite3.Connection) -> None:
    actions.stipulate_device_owner(conn, PHONES[0], "Marcus Webb", EXPERT)


def _user_withdrawn(conn: sqlite3.Connection) -> None:
    (sid,) = conn.execute(
        "SELECT id FROM stipulations WHERE subject_id = ?", (PHONES[0],)
    ).fetchone()
    actions.withdraw_stipulation(conn, sid, EXPERT)


def _account_answered(conn: sqlite3.Connection) -> None:
    (person,) = conn.execute(
        "SELECT person_id FROM stipulations WHERE subject_id = ?", (PHONES[1],)
    ).fetchone()
    account = "acct:item1:Instagram:m.reyes.auto"
    actions.link_account(conn, account, person, EXPERT, "His own page names it.")


def _account_answer_taken_back(conn: sqlite3.Connection) -> None:
    _account_answered(conn)
    _audit(conn)
    (link,) = conn.execute("SELECT id FROM identity_links WHERE status = 'confirmed'").fetchone()
    actions.decide_identity_link(conn, link, IdentityLinkStatus.REJECTED, EXPERT, "Not his.")


def _person_added(conn: sqlite3.Connection) -> None:
    actions.add_person(conn, "ALEXANDER SOKOLOV", EXPERT)


def _other_name(conn: sqlite3.Connection) -> None:
    (person,) = conn.execute(
        "SELECT person_id FROM stipulations WHERE subject_id = ?", (PHONES[0],)
    ).fetchone()
    actions.set_aliases(conn, person, ["SUBJECT-1"], EXPERT)


def _phone_named(conn: sqlite3.Connection) -> None:
    actions.name_device(conn, PHONES[0], ["TARGET PHONE"], EXPERT)


def _account_named(conn: sqlite3.Connection) -> None:
    actions.name_account(conn, "m.reyes.auto", ["the SHOP PAGE"], EXPERT)


def _zone_given(conn: sqlite3.Connection) -> None:
    with conn:  # a phone whose file states no zone, so that one can be given
        conn.execute("UPDATE devices SET timezone = NULL WHERE id = ?", (PHONES[0],))
    actions.set_device_zone(conn, PHONES[0], "America/New_York", EXPERT)


def _zone_answered(conn: sqlite3.Connection) -> None:
    actions.answer_zone_question(conn, PHONES[0], zone_hold.OTHER, EXPERT)


def _event_defined(conn: sqlite3.Connection) -> None:
    para, text = conn.execute(
        "SELECT id, text FROM govdoc_paragraphs ORDER BY page, para_no LIMIT 1"
    ).fetchone()
    words = case_events.plain(text)[:12]
    actions.add_event(conn, "THE RAID", "2026-03-20", "2026-03-20", para, words, EXPERT)


def _report_added(conn: sqlite3.Connection) -> None:
    case = cases.Case(Path(conn.execute("PRAGMA database_list").fetchone()[2]))
    with tempfile.TemporaryDirectory() as folder:
        full = planted.write(Path(folder))["item1-full.ufdr"]
        demo._import(case, conn, full, "report")


CHANGES: dict[str, tuple[Callable[[sqlite3.Connection], None], str]] = {
    "a phone's user was changed": (_user_changed, "who used a phone"),
    "a phone's user was withdrawn": (_user_withdrawn, "who used a phone"),
    "an account was answered": (_account_answered, "an account's link to a person"),
    "an answer was taken back": (_account_answer_taken_back, "an account's link to a person"),
    "a person was added": (_person_added, "a person or their other names"),
    "another name was given": (_other_name, "a person or their other names"),
    "a phone was named": (_phone_named, "a phone's names"),
    "an account was named": (_account_named, "an account's names"),
    "a time zone was given": (_zone_given, "a phone's time zone"),
    "the zone question was answered": (_zone_answered, "a phone's time zone"),
    "an event was defined": (_event_defined, "an event the document defines"),
    "a phone report was added": (_report_added, "a phone report was added"),
}


@pytest.mark.parametrize("what", CHANGES)
def test_after_a_change_the_audit_reads_only_an_audit_gives_a_verdict(conn, what):
    change, words = CHANGES[what]
    assert not any(st.stale for st in claim_states(conn))
    change(conn)
    run, before = pipeline.view_run(conn), _verdicts(conn)
    runs = conn.execute("SELECT COUNT(*) FROM pipeline_runs").fetchone()
    assert case_changed_after(conn, run)
    with pytest.raises(ReviewError) as err:
        redecide(conn, EXPERT)
    assert words in str(err.value) and "run the full audit" in str(err.value)
    # nothing was stored: the verdicts of the audit stand, each marked, with the one step named
    assert conn.execute("SELECT COUNT(*) FROM pipeline_runs").fetchone() == runs
    assert pipeline.view_run(conn) == run and _verdicts(conn) == before
    states = claim_states(conn)
    assert all(st.stale for st in states if st.decision is not None)
    assert all(
        st.explain_lines() == [status.STALE_AUDIT]
        for st in states
        if st.decision is not None and st.decision.override_note is None and not st.untested
    )
    assert audit_log.verify_chain(conn)


# ---------------------------------------------------------------- whose phone it was


def test_c05_is_never_supported_by_a_check_that_used_a_withdrawn_user(conn):
    """The fault itself. C05's checks pass because an owner was stated; with the statement
    withdrawn, the rules alone would have read it Supported on those same checks."""
    before = _verdicts(conn)
    for sid in [r[0] for r in conn.execute("SELECT id FROM stipulations").fetchall()]:
        actions.withdraw_stipulation(conn, sid, EXPERT)
    with pytest.raises(ReviewError, match="who used a phone changed after the audit"):
        redecide(conn, EXPERT)
    assert _verdicts(conn) == before and before["C05"] == "unproven"
    _audit(conn)
    after = _verdicts(conn)
    assert {c: after[c] for c in ON_THE_USERS} == dict.fromkeys(ON_THE_USERS, "unproven")
    assert {c for c in after if after[c] != before[c]} < set(ON_THE_USERS)
    # the audit took it in: nothing is out of date, and a re-run is enough again
    assert not any(st.stale for st in claim_states(conn))
    redecide(conn, EXPERT)
    assert _verdicts(conn) == after


def test_a_user_stated_only_after_the_audit_counts_from_the_next_one(conn):
    """The other way round: the re-run used to leave every one of these claims Unproven."""
    named = conn.execute(
        "SELECT subject_id, p.name FROM stipulations s JOIN persons p ON p.id = s.person_id"
    ).fetchall()
    right = _verdicts(conn)
    for sid in [r[0] for r in conn.execute("SELECT id FROM stipulations").fetchall()]:
        actions.withdraw_stipulation(conn, sid, EXPERT)
    _audit(conn)
    for device, name in named:
        actions.stipulate_device_owner(conn, device, name, EXPERT)
    with pytest.raises(ReviewError, match="who used a phone changed after the audit"):
        redecide(conn, EXPERT)
    _audit(conn)
    assert _verdicts(conn) == right


def test_a_decision_on_a_record_needs_only_the_rules_again(conn):
    st = claim_state(conn, "C05")
    item = next(x for x in st.evidence if x.stance is Stance.SUPPORTS)
    actions.decide_evidence(conn, item.id, EvidenceStatus.ACCEPTED, EXPERT, "Read it.")
    st = claim_state(conn, "C05")
    assert st.stale and not st.needs_audit and st.explain_lines() == [status.STALE]
    assert (4, "Something was decided after the last verdict run. Re-run verdicts.") in st.needs()
    assert not claim_state(conn, "C06").stale
    redecide(conn, EXPERT)
    st = claim_state(conn, "C05")
    assert st.decision.verdict is Verdict.SUPPORTED and not st.stale
    # with a phone's user changed as well, the decision waits for the audit like the rest
    actions.decide_evidence(conn, item.id, EvidenceStatus.DISMISSED, EXPERT, "Not that.")
    _user_changed(conn)
    st = claim_state(conn, "C05")
    assert st.explain_lines() == [status.STALE_AUDIT]
    said = "Something was decided after the last verdict run. Run the full audit again."
    assert (4, said) in st.needs()


def test_a_re_run_made_before_this_rule_still_reads_not_current(conn):
    """A case where an older Mabillon re-ran the rules after a phone's user had changed."""
    now = datetime.now(UTC)
    redecide(conn, EXPERT, clock=lambda: now + timedelta(hours=2))
    assert not case_changed_after(conn, pipeline.view_run(conn))
    with conn:
        audit_log.append(
            conn, now + timedelta(hours=1), EXPERT, "stipulation.withdraw", {"stipulation_id": "x"}
        )
    run = pipeline.view_run(conn)
    assert run["evidence_from_run"] != run["run_id"] and case_changed_after(conn, run)
    assert claim_state(conn, "C05").explain_lines() == [status.STALE_AUDIT]


def test_a_stored_verdict_no_page_can_show_is_taken_out_and_the_audit_asked_for(conn):
    """The one repair for it is a re-run (ui/error_pages.py stored_verdict_page), so it is made
    after such a change too, but then it decides nothing."""
    _user_changed(conn)
    run_id = pipeline.view_run(conn)["run_id"]
    with conn:
        conn.execute(
            "UPDATE verdicts SET verdict = 'supported', supported_basis = 'confirmed'"
            " WHERE claim_id = 'C06' AND pipeline_run_id = ?",
            (run_id,),
        )
    with pytest.raises(pipeline.StoredVerdictInvalid):
        claim_states(conn)
    result = redecide(conn, EXPERT)
    assert result.decisions == [] and set(result.skipped) == {
        c.id for c in pipeline.load_claims(conn)
    }
    assert set(result.skipped.values()) == {
        "who used a phone changed after the audit; run the full audit"
    }
    assert [st.decision for st in claim_states(conn)] == [None] * len(result.skipped)
    _audit(conn)
    assert all(st.decision is not None and not st.stale for st in claim_states(conn))


# ---------------------------------------------------------------- the report


def _report(conn: sqlite3.Connection) -> str:
    page = report_html.render_report(conn)
    return " ".join(html.unescape(re.sub(r"<[^>]*>", " ", page.split("<body>", 1)[1])).split())


@pytest.mark.parametrize("what", CHANGES)
def test_the_report_says_what_changed_after_the_audit_and_names_the_audit(conn, what):
    """A copy saved then prints verdicts that no longer hold, and said nothing when a phone report
    had been added (find I34 of the same hunt)."""
    assert "out of date" not in _report(conn)
    CHANGES[what][0](conn)
    said = _report(conn)
    changed = status.changed_since_audit(conn, pipeline.view_run(conn))
    lead = " and ".join(changed)
    assert f"The verdicts are out of date. {lead[:1].upper()}{lead[1:]} after the audit" in said
    assert "Re-run the verdicts" not in said
    shown = [st for st in claim_states(conn) if st.not_current]
    assert shown and said.count(f"{status.STALE_AUDIT[0]}: {status.STALE_AUDIT[1]}") == len(shown)


def test_the_report_names_the_step_that_takes_a_decision_in(conn):
    item = next(x for x in claim_state(conn, "C05").evidence if x.stance is Stance.SUPPORTS)
    actions.decide_evidence(conn, item.id, EvidenceStatus.ACCEPTED, EXPERT, "Read it.")
    said = _report(conn)
    assert "the verdicts do not reflect them yet. Re-run the verdicts." in said
    assert "The verdicts are out of date" not in said
    _phone_named(conn)
    said = _report(conn)
    assert "the verdicts do not reflect them yet. Run the full audit again." in said
    assert "Re-run the verdicts" not in said


def test_the_report_asks_for_the_audit_after_a_reworded_claim(conn):
    actions.set_claim_status(conn, "C01", ClaimStatus.EDITED, EXPERT, "Webb sold two pounds.")
    said = _report(conn)
    assert "The claim text changed after this audit. Run the full audit again." in said
    assert "Re-run it" not in said


@pytest.mark.parametrize(
    ("then", "changed", "step"),
    [
        ("0.10.0", False, "re-run the verdicts"),
        ("0.10.0", True, "run the full audit again"),
        ("0.2.1", False, "run the full audit again"),  # its assumptions were built another way
    ],
)
def test_the_report_sends_an_audit_of_older_rules_to_a_step_that_is_not_refused(
    conn, then, changed, step
):
    with conn:
        conn.execute("UPDATE pipeline_runs SET rule_version = ?", (then,))
    if changed:
        _user_changed(conn)
    said = f"This audit was decided under rules {then}; {step} to apply the current rules"
    assert said in _report(conn)
    if step == "re-run the verdicts":
        assert redecide(conn, EXPERT).decisions
    else:
        with pytest.raises(ReviewError, match="run the full audit"):
            redecide(conn, EXPERT)


# "a time zone was given" takes the phone's own zone out of its row by hand, which a bundle refuses
@pytest.mark.parametrize("what", [x for x in CHANGES if x != "a time zone was given"])
def test_a_bundle_made_then_verifies_and_says_the_same(conn, tmp_path, what):
    """It holds the case as it stands: verdicts that are out of date, and a report that says so."""
    CHANGES[what][0](conn)
    out = tmp_path / "bundle.zip"
    export.export_bundle(conn, out, EXPERT, counsel_confirmed=True)
    assert [f for f in verify_bundle(out) if f.level == FAIL] == []
    with zipfile.ZipFile(out) as z:
        (name,) = [n for n in z.namelist() if n.endswith("report.html")]
        said = z.read(name).decode()
    assert "The verdicts are out of date." in said and "Run the full audit again." in said


def test_an_audit_from_before_a_saved_number_named_its_whatsapp_account_exports_whole(
    conn, tmp_path, monkeypatch
):
    """The challenge step finds a person's accounts by the names on them, and a whole export runs
    its searches again. They find more accounts than then, so they have another version."""
    actions.stipulate_device_owner(conn, PHONES[0], "D. Petrov", EXPERT)
    with monkeypatch.context() as older:
        older.setattr(explain, "VERSION", "1.2.4")
        older.setattr(account_names, "_JID", re.compile(r"(?!)"))
        _audit(conn)

    def whole() -> list[str]:
        out = tmp_path / "whole.zip"
        export.export_bundle(conn, out, EXPERT, counsel_confirmed=True, include="all")
        return [f.detail for f in verify_bundle(out) if f.level == NOTE and f.check == "challenge"]

    with monkeypatch.context() as same:
        same.setattr(explain, "VERSION", "1.2.4")
        with pytest.raises(ReviewError, match="do not give the records its log entries recorded"):
            whole()
    (said,) = whole()
    assert "were not re-run: they were made by other versions of its searches" in said


def test_the_command_line_names_the_step_too(root, conn, tmp_path, capsys):
    db = next(iter(cases.list_cases(demo.cases_dir(root)))).db
    ask = ["export-bundle", "--db", str(db), "--out", str(tmp_path / "x.zip"), "--by", EXPERT]
    item = next(x for x in claim_state(conn, "C05").evidence if x.stance is Stance.SUPPORTS)
    actions.decide_evidence(conn, item.id, EvidenceStatus.ACCEPTED, EXPERT, "Read it.")
    main(ask)
    assert "Re-run the verdicts first" in capsys.readouterr().err
    _user_withdrawn(conn)
    main(ask)
    said = capsys.readouterr().err
    assert "who used a phone changed after the audit" in said
    assert "Run the full audit again first" in said and "Re-run the verdicts" not in said
    assert main(["redecide", "--db", str(db), "--by", EXPERT]) == 2
    assert "run the full audit to bring the verdicts up to date" in capsys.readouterr().err


# ---------------------------------------------------------------- the pages


HOST = {"host": "127.0.0.1:8765"}


def _app(root: Path) -> App:
    app = App(home=demo.cases_dir(root), port=8765, expert="Test Expert", model_check=None)
    (case,) = cases.list_cases(demo.cases_dir(root))
    app.open_case(case)
    return app


def _page(app: App, path: str) -> str:
    at, _, query = path.partition("?")
    r = app.handle(Request("GET", at, dict(parse_qsl(query)), dict(HOST)))
    assert r.status == 200, (path, r.status)
    return r.body.decode()


def _words(page: str) -> str:
    main = page.split("<main", 1)[1]
    return " ".join(html.unescape(re.sub(r"<[^>]*>", " ", main)).split())


def _a_record(conn: sqlite3.Connection) -> str:
    x = next(x for x in claim_state(conn, "C05").evidence if x.stance is Stance.SUPPORTS)
    return f"/evidence?id={quote(x.id)}"


CASE_PAGES = (
    "/", "/claims", "/claim?id=C05", "/setup", "/setup?open=run", "/run", "/report", "/cases",
)  # fmt: skip
# what a page may not say then: "Re-run verdicts" alone is also the name of one of the nine steps
OFFERS = (
    'action="/redecide"',
    "Waits on a re-run",
    "Re-run the verdicts",
    "re-run the verdicts",
    "This re-runs",
    "this re-runs",
    "Next: re-run",
    "use Re-run verdicts",
)


@pytest.mark.parametrize("decided_too", [False, True], ids=["alone", "beside a decision"])
@pytest.mark.parametrize("what", CHANGES)
def test_every_page_offers_the_audit_after_such_a_change_never_the_re_run(
    root, conn, what, decided_too
):
    if decided_too:
        item = next(x for x in claim_state(conn, "C05").evidence if x.stance is Stance.SUPPORTS)
        actions.decide_evidence(conn, item.id, EvidenceStatus.ACCEPTED, EXPERT, "Read it.")
    CHANGES[what][0](conn)
    cloud.set_cloud(conn, EXPERT, allowed=False, csam=False)  # Set up draws its last step then
    app = _app(root)
    offers = []
    for path in (*CASE_PAGES, _a_record(conn)):
        page = _page(app, path)
        said = page if "<main" not in page else f"{page} {_words(page)}"
        offers += [(path, x) for x in OFFERS if x in said]
    assert offers == []
    for path in ("/claims", "/claim?id=C05"):
        said = _words(_page(app, path))
        assert "Verdicts are out of date." in said and "Go to Run the audit" in said, path


def test_three_changes_are_listed_the_same_way_wherever_they_are_said(root, conn, tmp_path, capsys):
    """The report, the command line and the refusal said "... changed and ... changed and ..."."""
    _user_changed(conn)
    _phone_named(conn)
    _report_added(conn)
    said = "who used a phone changed, a phone's names changed and a phone report was added"
    assert f"Verdicts are out of date. W{said[1:]} after" in _words(_page(_app(root), "/claims"))
    assert f"The verdicts are out of date. W{said[1:]} after the audit" in _report(conn)
    db = next(iter(cases.list_cases(demo.cases_dir(root)))).db
    main(["redecide", "--db", str(db), "--by", EXPERT])
    assert f"{said} after the audit, and its checks read that" in capsys.readouterr().err
    main(["export-bundle", "--db", str(db), "--out", str(tmp_path / "x.zip"), "--by", EXPERT])
    assert f"out of date, because {said} after the audit" in capsys.readouterr().err
