"""Lines that were true when the audit ended and not after the next thing the examiner did.

Each test changes a finished synthetic case01 (scripted labels, no model) through the actions or
the screen's own forms, then reads the line that was wrong on main 2342b3c6."""

from __future__ import annotations

import html
import re
import shutil
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest

from core import pipeline
from core.casework import cases
from core.contracts import (
    CheckOutcome,
    ClaimStatus,
    ClaimType,
    EvidenceStatus,
    Stance,
    Verdict,
)
from core.db import connect
from core.report.html import _limitations, render_report
from core.review import actions
from core.review.redecide import redecide
from core.review.status import OWNER_ONLY, claim_state, claim_states
from eval import demo
from eval.fidelity import trace_citations as tc
from eval.fidelity.read_report import _check_decided
from eval.run_pipeline import spec_filler
from tests.test_fidelity_reader import ZONES
from tests.test_fidelity_reader import case as traced  # noqa: F401
from tests.test_near_miss import DATED, NEAR, QUOTE
from tests.test_near_miss import _answer as answer_near_miss
from tests.test_near_miss import _case as near_miss_case
from tests.test_near_miss import _components as near_miss_parts
from tests.test_near_miss import _rows as near_miss_rows
from tests.test_standing import _app
from tests.test_start_case import inputs, send_file  # noqa: F401
from ui import cases_page
from ui import parts as k
from ui import standing as S
from ui.app import App, Request
from ui.pages import needs_you

ME, ANN = "expert:Dana Reyes", "expert:Ann Lee"
HOST = {"host": "127.0.0.1:8765"}
NOT_READ = (
    "The audit in this report ran before this was said, so it used only what had been said by then."
)


@pytest.fixture
def screen(tmp_path):
    demo.reset(tmp_path)
    (case,) = cases.list_cases(demo.cases_dir(tmp_path))
    conn = connect(case.db)
    yield conn, App(case.db, "Dana Reyes", 8765, model_check=None)
    conn.close()


def _read(page: str) -> str:
    page = re.sub(r"<(style|svg|script)\b.*?</\1>", "", page, flags=re.S)
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", page)).split())


def _open(app: App, path: str, **query: str) -> str:
    r = app.handle(Request("GET", path, query, dict(HOST)))
    assert r.status == 200, (path, r.status)
    return _read(r.text.split("<main", 1)[1])


def _post(app: App, path: str, **form: str) -> str:
    r = app.handle(Request("POST", path, {}, dict(HOST), {"token": app.token, **form}))
    assert r.status in (302, 303), (path, r.status, _read(r.text)[:300])
    return app.flash[0] if app.flash else ""


def _items(conn) -> list[str]:
    return [_read(x) for x in re.findall(r"<li>(.*?)</li>", _limitations(conn, []), re.S)]


def _item(conn, *words: str) -> str:
    (one,) = [x for x in _items(conn) if all(w in x for w in words)]
    return one


# ---------------------------------------------------------------- the report's Limitations


def test_a_name_given_after_the_audit_is_not_said_to_have_been_audited(screen):
    conn, _app_ = screen
    (number,) = conn.execute("SELECT identifier FROM accounts WHERE app = 'SMS' LIMIT 1").fetchone()
    owner = "person:dev:item1:owner"
    actions.name_device(conn, "dev:item1", ["TARGET PHONE"], ME)
    actions.name_account(conn, number, ["the BURNER"], ME)
    actions.set_aliases(conn, owner, ["HAL"], ME)
    for name, was in (
        ("TARGET PHONE", "was audited on that device"),
        ("BURNER", "was audited on the accounts"),
        ("HAL", "was audited as that person"),
    ):
        line = _item(conn, name, "expert statement")
        assert was not in line and line.endswith(NOT_READ), line


def test_a_zone_given_after_the_audit_is_not_said_to_have_been_used(screen):
    conn, _app_ = screen
    with conn:
        conn.execute("UPDATE devices SET timezone = NULL WHERE id = 'dev:item2'")
    actions.set_device_zone(conn, "dev:item2", "America/Chicago", ME)
    line = _item(conn, "records no time zone")
    assert "was read in that zone" not in line and line.endswith(NOT_READ)


def test_an_account_confirmed_after_the_audit_is_not_said_to_carry_its_checks(screen):
    conn, _app_ = screen
    (account,) = conn.execute("SELECT id FROM accounts WHERE app = 'SMS' LIMIT 1").fetchone()
    actions.link_account(conn, account, "person:dev:item1:owner", ME, "His number.")
    line = _item(conn, "Who uses an account")
    assert "rests on it" not in line and line.endswith(NOT_READ)


def test_what_was_said_before_the_audit_keeps_its_line(screen):
    conn, _app_ = screen
    with conn:  # as if the audit had started after everything
        conn.execute("UPDATE pipeline_runs SET started_at_utc = '2099-01-01T00:00:00Z'")
    actions.name_device(conn, "dev:item1", ["TARGET PHONE"], ME)
    assert _item(conn, "TARGET PHONE").endswith("was audited on that device.")
    assert not any(NOT_READ in x for x in _items(conn))


def test_a_withdrawn_stipulation_is_not_reported_as_never_recorded(screen):
    conn, app = screen
    ids = [x for (x,) in conn.execute("SELECT id FROM stipulations ORDER BY id")]
    assert len(ids) == 2
    _post(app, "/stipulation/withdraw", id=ids[0], back="/setup")
    line = _item(conn, "was withdrawn after the verdicts were set")
    assert "Dana Reyes withdrew on" in line and "until a new full audit has run." in line
    _post(app, "/stipulation/withdraw", id=ids[1], back="/setup")
    items = _items(conn)
    assert not any("stipulation was recorded" in x for x in items)
    assert any(x.startswith("No device-ownership stipulation stands.") for x in items)
    assert sum("was withdrawn after the verdicts were set" in x for x in items) == 2
    with pytest.raises(actions.ReviewError, match="run the full audit"):  # the line says so too
        redecide(conn, ME)
    pipeline.run_audit(conn, demo._components(conn, demo.load_gold()))
    items = _items(conn)  # now no verdict rests on them
    assert any(x.startswith("No device-ownership stipulation stands.") for x in items)
    assert not any("was withdrawn after" in x for x in items)


# ---------------------------------------------------------------- the pages


def test_verdicts_run_again_on_a_later_day_do_not_move_the_audit(screen):
    conn, app = screen
    first = pipeline.view_run(conn)["started_at_utc"]
    later = datetime.now(UTC) + timedelta(days=40)
    redecide(conn, ME, lambda: later)
    said = _open(app, "/")
    assert f"Audited {k.day(first)}." in said
    assert f"Audited {k.day(later.isoformat())}." not in said


def test_records_left_undecided_are_not_called_decided(screen):
    """C05 has two supporting records. One accepted settles it; nobody decided the other."""
    conn, app = screen
    for st in claim_states(conn):  # what waits on the examiner, but for C05's second record
        if st.claim.id not in ("C05",) and S.to_review(st):
            actions.set_claim_status(conn, st.claim.id, ClaimStatus.REMOVED, ME)
    items = [x for x in claim_state(conn, "C05").evidence if x.stance is Stance.SUPPORTS]
    assert len(items) >= 2
    actions.decide_evidence(conn, items[0].id, EvidenceStatus.ACCEPTED, ME, "Read it.")
    redecide(conn, ME)
    st = S.standing(conn)
    left = {x.record_id for s in st.states for x in S.open_items(s)}
    assert st.next_step == S.CONFIRM and left
    n = len(left)
    are = "1 record on settled claims is" if n == 1 else f"{n} records on settled claims are"
    home = _open(app, "/")
    assert "very record is decided" not in home
    assert f"No claim waits for a decision. {are} not decided" in home
    run = _open(app, "/run")
    assert "very record is decided" not in run
    assert "The audit is finished and no claim waits for a decision." in run
    assert f"No claim waits for you. {are} not decided" in _open(app, "/report")


@pytest.mark.parametrize("text", [NEAR, DATED])
def test_an_answer_on_a_near_miss_is_not_called_a_failed_check(tmp_path, text):
    conn = near_miss_case(tmp_path, text)
    app = App(tmp_path / "case01.db", "Dana Reyes", 8765, model_check=None)
    answer_near_miss(conn)
    said = _open(app, "/report")
    assert "a failed check on it after the last update" not in said
    assert "C12 is not current: an expert answered a near miss on it after the last update." in said
    conn.close()


def test_a_decision_is_not_given_to_whoever_is_signed_in(screen):
    conn, app = screen
    item = next(x for x in claim_state(conn, "C05").evidence if x.stance is Stance.SUPPORTS)
    actions.decide_evidence(conn, item.id, EvidenceStatus.ACCEPTED, ANN, "Read it.")
    for path, line in (
        ("/", "1 evidence decision was made after the last update."),
        ("/claims", "1 evidence decision was made after the last verdict run."),
        ("/report", "1 decision was made after the last update"),
        ("/help", "1 evidence decision was made after the last update."),
    ):
        said = _open(app, path)
        assert line in said and "You made" not in said and "You decided" not in said, path
    said = _open(app, "/report")
    assert "your 1 decision" not in said and "A copy saved now shows the 1 decision" in said
    assert "You decided" not in _open(app, "/claim", id="C05")


def test_a_verdict_that_stays_the_same_is_not_said_to_have_changed(screen):
    conn, app = screen
    for st in claim_states(conn):
        against = [x for x in st.evidence if x.stance is Stance.CONTRADICTS]
        core = {a.id for a in st.assumptions if a.is_core}
        mine = [
            x for x in against if x.assumption_id in core and x.status is EvidenceStatus.ACCEPTED
        ]
        if st.decision and st.decision.verdict is Verdict.CONTRADICTED and len(mine) > 1:
            break
    else:
        pytest.fail("the demo case has no Contradicted claim with two accepted records")
    cid = st.claim.id
    actions.confirm_verdict(conn, cid, ME, "Read it.")
    actions.decide_evidence(conn, mine[-1].id, EvidenceStatus.DISMISSED, ME, "Another person.")
    said = _post(app, "/redecide", next="/claims")
    assert claim_state(conn, cid).label == st.label
    assert "verdict changed" not in said
    assert (
        f"The verdict on {st.name} is the same but rests on something else, so your earlier "
        "confirmation or override no longer applies: confirm again." in said
    )


@pytest.mark.parametrize("how", ["reworded", "put back"])
def test_a_claim_changed_since_the_audit_is_not_called_added(screen, how):
    conn, app = screen
    if how == "reworded":
        (old,) = conn.execute("SELECT text FROM claims WHERE id = 'C01'").fetchone()
        _post(app, "/claim/edit", claim="C01", status="edited", text=f"{old} It was sent twice.")
        _post(app, "/redecide")
    else:
        _post(app, "/claim/edit", claim="C04", status="removed")
        _post(app, "/redecide")
        _post(app, "/claim/edit", claim="C04", status="accepted")
    want = "1 claim was added or changed after the last audit."
    assert S.standing(conn).why_again == want
    assert want in _open(app, "/report")


def test_a_quoted_message_with_no_time_is_not_said_to_stand_alone(screen):
    conn, app = screen
    with conn:
        conn.execute("UPDATE messages SET ts_utc = NULL")
    for path in ("/selection", "/"):
        said = _open(app, path)
        assert "No other message was found" not in said, path
        assert "No message found around" not in said, path
        assert "no time, so what was sent around" in said, path


def test_a_claim_no_check_could_test_is_done_once_its_verdict_is_signed(screen):
    conn, _app_ = screen
    (st,) = [s for s in claim_states(conn) if s.untested]
    assert needs_you(st) and S.to_review(st)
    actions.confirm_verdict(conn, st.claim.id, ME, "I checked it.")
    st = claim_state(conn, st.claim.id)
    assert st.untested and not needs_you(st) and not S.to_review(st)
    assert not any(words.startswith("Not tested") for _, words in st.needs())


def _counts(conn, app: App) -> dict[str, int]:
    """How many claims need the examiner, on each page that says it."""
    pages = {path: _open(app, path) for path in ("/", "/claims", "/report", "/run", "/help")}
    pages["All cases"] = _read(cases_page.needs(S.standing(conn)))
    said = {}
    for path, words in pages.items():
        found = re.findall(r"(\d+) (?:of \d+ )?claims? needs? you|Needs you (\d+)", words)
        found += re.findall(r"(\d+) of \d+ claims? left|to make, on (\d+) claims?()", words)
        for n, each in enumerate(found):
            said[f"{path} {n}"] = int("".join(each))
    return said


def test_every_page_counts_the_same_claims_after_every_step_of_a_review(tmp_path):
    """Accept, dismiss, reopen, answer a near miss, re-run, confirm, override: one number."""
    conn = near_miss_case(tmp_path, NEAR)
    rest = spec_filler(demo.SHEET, conn)
    comps = near_miss_parts(
        conn, filler=lambda c, may: near_miss_rows(c, QUOTE) if c.id == "C12" else rest(c, may)
    )
    pipeline.run_audit(conn, comps)  # every claim of the case, one of them nearly right
    app = App(tmp_path / "case01.db", "Dana Reyes", 8765, model_check=None)
    accept = lambda x: actions.decide_evidence(conn, x, EvidenceStatus.ACCEPTED, ME, "Read.")  # noqa: E731
    dismiss = lambda x: actions.decide_evidence(conn, x, EvidenceStatus.DISMISSED, ME, "No.")  # noqa: E731
    seen: list[tuple[str, int]] = []

    def step(name: str) -> None:
        said, waiting = _counts(conn, app), len(S.standing(conn).waiting)
        assert set(said.values()) <= {waiting}, (name, waiting, said)
        assert waiting == 0 or "/claims 0" in said, (name, said)
        seen.append((name, waiting))

    step("audited")
    items = {
        st.claim.id: [x.id for x in S.open_items(st)]
        for st in S.standing(conn).to_review
        if S.open_items(st)
    }
    first, second = sorted(items, key=lambda c: len(items[c]))[:2]
    accept(items[first][0])
    step("accept one")
    for x in items[first][1:]:
        accept(x)
    step("accept the rest")
    for x in items[second]:
        dismiss(x)
    step("dismiss")
    actions.decide_evidence(conn, items[second][0], EvidenceStatus.OPEN, ME, "Again.")
    step("reopen")
    assert claim_state(conn, "C12").near_waiting
    answer_near_miss(conn)
    step("near miss")
    redecide(conn, ME)
    step("re-run")
    judged = [st.claim.id for st in S.standing(conn).judged]
    for cid in judged[:-1]:
        actions.confirm_verdict(conn, cid, ME, "I agree.")
    step("confirm")
    last = claim_state(conn, judged[-1]).decision.verdict
    other = Verdict.UNPROVEN if last is not Verdict.UNPROVEN else Verdict.CONTRADICTED
    actions.override_verdict(conn, judged[-1], other, ME, "I read it another way.")
    step("override")
    assert seen[-1] == ("override", 0), seen
    assert len({n for _, n in seen}) > 2, seen  # the walk moved the number
    conn.close()


def test_a_claim_only_the_phones_owner_ties_to_a_person_is_done_once_signed(screen):
    """Rule 3c'' leaves no record to decide: the examiner checks who used the phone and signs."""
    conn, _app_ = screen
    st = next(
        x
        for x in map(_bare_owner_rule, claim_states(conn))
        if x is not None and x.owner_only and needs_you(x)
    )
    assert S.to_review(st)
    signed = replace(st, decision=st.decision.model_copy(update={"confirmed_by": ME}))
    assert signed.owner_only and not needs_you(signed) and not S.to_review(signed)
    assert OWNER_ONLY[1] not in [words for _, words in signed.needs()]


def _bare_owner_rule(st):
    """A claim that rule 3c'' alone holds, with every record taken off, as tests/test_demo.py."""
    if st.decision is None or not st.owner_only:
        return None
    none = {"open_support": 0, "ai_accepted": 0, "ai_dismissed": 0, "open_against": 0}
    return replace(st, **none, open_contradicts=0, support_records=0, contradict_records=0)


def test_an_override_of_a_claim_a_check_decided_shows_the_check_not_the_runs_note(screen):
    conn, app = screen
    st = next(
        x
        for x in claim_states(conn)
        if x.unlabeled and any(c.outcome is CheckOutcome.FAIL and c.record_ids for c in x.checks)
    )
    before = app.handle(Request("GET", "/claim", {"id": st.claim.id}, dict(HOST))).text
    shown = before.count("class='cited")
    actions.override_verdict(conn, st.claim.id, Verdict.UNPROVEN, ME, "The export may be cut.")
    after = app.handle(Request("GET", "/claim", {"id": st.claim.id}, dict(HOST))).text
    said = _read(after)
    assert "label-all" not in said and "rule 1a decides" not in said
    assert (
        "A check on the phone records failed on a core part of this claim, so the audit "
        "contradicted it. An expert set the verdict instead. The records that check cites" in said
    )
    report = _read(render_report(conn))
    assert "contradicted it. An expert set the verdict instead." in report
    assert "so the verdict rules contradict it" not in said
    assert shown and after.count("class='cited") == shown  # the records it cites stay in view


@pytest.mark.parametrize(
    ("waiting", "to_review", "said"),
    [
        (0, 0, ""),
        (1, 1, "1 claim needs you"),
        (3, 3, "3 claims need you"),
        (1, 0, "1 claim needs you, only because its verdict is out of date"),
        (3, 0, "3 claims need you, only because their verdicts are out of date"),
        (3, 2, "3 claims need you: 2 with something to decide, 1 only because its verdict is out"),
    ],
)
def test_the_count_says_which_claims_wait_for_the_re_run_alone(screen, waiting, to_review, said):
    st = S.standing(screen[0])
    st.__dict__.update(waiting=st.states[:waiting], to_review=st.states[:to_review])
    assert st.need.startswith(said) and bool(st.need) == bool(said)


def test_every_page_counts_the_same_claims_after_a_decision(screen):
    """A decided claim waits for the re-run: Claims lists it, so Report counts it too."""
    conn, app = screen
    for x in claim_state(conn, "C05").evidence:
        if x.stance is Stance.SUPPORTS:
            actions.decide_evidence(conn, x.id, EvidenceStatus.ACCEPTED, ME, "Read it.")
    n = len(S.standing(conn).waiting)
    assert f"Needs you {n}" in _open(app, "/claims")
    assert f"Not finished: {n} claims need you" in _open(app, "/report")


# ---------------------------------------------------------------- files, the key, the log


def test_two_reports_of_one_name_are_told_apart_in_an_encrypted_case(tmp_path, inputs):  # noqa: F811
    app = _app(tmp_path)
    secret = "a long made-up passphrase 41"
    _post(app, "/case/new", name="Two", encrypt="1", passphrase=secret, passphrase2=secret)
    _post(app, "/case/recovery/done")
    for source in ("item1", "item2"):
        assert send_file(app, inputs[source], "report", name="Report.xlsx").status == 303
    conn = connect(app.case.db)
    names = [n for (n,) in conn.execute("SELECT file_name FROM sources ORDER BY file_name")]
    conn.close()
    assert names == ["Report (2).xlsx", "Report.xlsx"]


def test_the_log_shows_a_claim_in_the_words_that_were_accepted(screen):
    conn, app = screen
    (para,) = conn.execute("SELECT id FROM govdoc_paragraphs ORDER BY para_no LIMIT 1").fetchone()
    first, second = "Petrov sent Reyes one message.", "Petrov called Reyes."
    for cid, text in (("X1", first), ("X2", second)):
        actions.add_claim(conn, cid, para, text, ClaimType.COMMUNICATION, ME)
        with conn:
            conn.execute("UPDATE claims SET status = 'proposed' WHERE id = ?", (cid,))
    for cid in ("X1", "X2"):
        actions.set_claim_status(conn, cid, ClaimStatus.ACCEPTED, ME)
    now = "Petrov sent Reyes forty messages."
    actions.set_claim_status(conn, "X1", ClaimStatus.EDITED, ME, text=now)
    said = _open(app, "/log")
    row = said[said.index("Accepted 2 proposed claims") :][:400]
    assert first in row and now not in row


def test_settings_does_not_promise_a_new_key_to_a_case_with_its_own(tmp_path):
    app = _app(tmp_path)
    said = _post(
        app, "/cloud/key", api_key="sk-ant-api03-a-made-up-key-for-a-test", next="/account"
    )
    assert said.endswith("use it from now on, except a case with a key of its own.")


# ---------------------------------------------------------------- a refused form of a claim


def test_a_refused_form_of_a_claim_gives_back_what_was_typed(screen):
    conn, app = screen
    typed = "A long note <b>nobody</b> wants to write twice"
    said = _post(
        app, "/verdict", claim="C18", action="override", verdict="supported", note=typed,
        next="/claim?id=C18",
    )  # fmt: skip
    assert app.flash[1], said
    r = app.handle(Request("GET", "/claim", {"id": "C18"}, dict(HOST)))
    assert "What you typed, to copy" in r.text and typed in html.unescape(r.text)
    assert "<b>nobody</b>" not in r.text
    again = app.handle(Request("GET", "/claim", {"id": "C18"}, dict(HOST)))
    assert "What you typed, to copy" not in again.text


def test_what_was_typed_for_one_claim_is_not_shown_on_another(screen):
    conn, app = screen
    _post(
        app, "/verdict", claim="C18", action="override", verdict="supported", note="Mine",
        next="/claim?id=C18",
    )  # fmt: skip
    r = app.handle(Request("GET", "/claim", {"id": "C05"}, dict(HOST)))
    assert "What you typed, to copy" not in r.text


# ---------------------------------------------------------------- the page tracer knows them


def test_the_tracer_reads_each_new_line_and_fails_the_old_one(traced, tmp_path):  # noqa: F811
    db = tmp_path / "case01.db"
    shutil.copy(traced[0], db)
    conn = connect(db)
    actions.name_device(conn, "dev:item1", ["TARGET PHONE"], ME)
    actions.link_account(
        conn,
        conn.execute("SELECT id FROM accounts WHERE app = 'SMS' LIMIT 1").fetchone()[0],
        "person:dev:item1:owner",
        ME,
        "His number.",
    )
    (stated,) = conn.execute("SELECT id FROM stipulations LIMIT 1").fetchone()
    actions.withdraw_stipulation(conn, stated, ME)
    conn.commit()
    conn.close()
    page = App(db, "Dana Reyes", 8765, model_check=None).handle(
        Request("GET", "/report/read", {}, dict(HOST))
    )
    reader = tc.page_reader(db, ZONES)
    lines = ("TARGET PHONE", "Who uses an account", "ownership stipulation was withdrawn")

    def about(text: str) -> list:
        found = reader.read("report", "report.html", text, None)
        return [f for f in found if any(x in f"{f.shown} {f.should}" for x in lines)]

    assert all(x in _read(page.text) for x in lines)
    assert not about(page.text)
    old = page.text.replace(
        NOT_READ, "Every claim that names the phone this way was audited on that device."
    )
    assert old != page.text and about(old)


def test_the_tracer_reads_the_line_on_a_quoted_message_with_no_time(traced, tmp_path):  # noqa: F811
    db = tmp_path / "case01.db"
    shutil.copy(traced[0], db)
    conn = connect(db)
    with conn:
        conn.execute("UPDATE messages SET ts_utc = NULL, ts_raw = NULL")
    conn.close()
    page = App(db, "Dana Reyes", 8765, model_check=None).handle(
        Request("GET", "/selection", {}, dict(HOST))
    )
    reader = tc.page_reader(db, ZONES)
    line = "no time, so what was sent around"
    assert line in _read(page.text)
    found = reader.read("selection", "selection.html", page.text, None)
    assert not [f for f in found if line in f"{f.shown} {f.should}"]


def test_the_tracer_reads_an_override_of_a_claim_a_check_decided(screen):
    conn, app = screen
    db = app.db_path
    st = next(s for s in claim_states(conn) if s.unlabeled)
    actions.override_verdict(conn, st.claim.id, Verdict.UNPROVEN, ME, "I read it another way.")
    note = html.escape(st.unlabeled)
    conn.commit()
    reader = tc.page_reader(db, ZONES)
    assert st.claim.id not in reader.states.waiting
    page = app.handle(Request("GET", "/claim", {"id": st.claim.id}, dict(HOST))).text

    def about(text: str) -> list:
        found = reader.read("claim", f"claim-{st.claim.id}.html", text, st.claim.id)
        ours = ("A check on the phone records", "stance model")
        return [f for f in found if any(x in f"{f.shown} {f.should}" for x in ours)]

    now = (
        "A check on the phone records failed on a core part of this claim, so the audit "
        "contradicted it. An expert set the verdict instead."
    )
    assert now in page and not about(page)
    assert about(page.replace(now, note))
    # the tracer's list for the report (the sign-off beside it is not read there yet)
    told = _check_decided(reader.words.claims[st.claim.id])
    assert told.startswith(now) and told in _read(
        app.handle(Request("GET", "/report/read", {}, dict(HOST))).text
    )
