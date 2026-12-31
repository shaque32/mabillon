"""What an expert signs on a verdict stays what they signed (bug hunt of 2026-12-30):

- "Confirm this verdict", pressed on an override, took the override's note and the name of the
  expert who set it, and the claim then read as if the rules had given that verdict;
- a page left open signed a verdict it had never shown, after a re-run in another tab; and an
  Accept on such a page counted for the words the claim was given since;
- a sign-off kept by a re-run was printed with the day of the re-run.

Synthetic case01 with the demo's scripted answers; no model."""

from __future__ import annotations

import html
import json
import re
import shutil
import sqlite3
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from core.bundle import export
from core.bundle.verify import FAIL, PASS, verify_bundle
from core.casework import cases
from core.contracts import (
    ClaimStatus,
    EvidenceStatus,
    Stance,
    StipulationKind,
    Verdict,
    stipulation_id,
)
from core.db import connect
from core.report.html import render_report
from core.review import actions, as_shown, audit_log
from core.review.redecide import redecide
from core.review.status import claim_state, claim_states
from eval import demo
from tests.test_record_page import _Reader
from ui.app import App, Request

PORT = 8765
HOST = {"host": f"127.0.0.1:{PORT}"}
DANA, PAT = "expert:Dana Reyes", "expert:Pat Examiner"
NOTE = "My own reading of the chat"
CONTRADICTED = "C10"  # by the rules
WAITING = "C05"  # Unproven: two supporting records wait for a first decision
READ = "It is the message."


@pytest.fixture(scope="module")
def built(tmp_path_factory) -> Path:
    root = tmp_path_factory.mktemp("demo-signoff")
    demo.reset(root)
    return demo.cases_dir(root)


@pytest.fixture
def app(built, tmp_path) -> App:
    shutil.copytree(built, tmp_path / "cases")
    (case,) = cases.list_cases(tmp_path / "cases")
    app = App(home=tmp_path / "cases", port=PORT, expert="Pat Examiner", model_check=None)
    app.open_case(case)
    return app


@pytest.fixture
def conn(app) -> Iterator[sqlite3.Connection]:
    c = connect(app.case.db)
    yield c
    c.close()


def _get(app: App, path: str, **query: str) -> str:
    r = app.handle(Request("GET", path, query, dict(HOST)))
    assert r.status == 200, (path, r.status)
    return r.body.decode()


def _words(page: str) -> str:
    main = page.split("<main", 1)[-1].split("<body>", 1)[-1]
    said = " ".join(html.unescape(re.sub(r"<[^>]*>", " ", main)).split())
    return re.sub(r"(?<=“) | (?=[”.,:;])", "", said)  # the tags around a quotation


def _forms(page: str, action: str) -> list[dict[str, str]]:
    """What each form that goes there would send, untouched, as a browser would."""
    return [f["sends"] for f in _Reader(page).forms if f["action"] == action]


def _signing(page: str, how: str) -> dict[str, str]:
    (form,) = [f for f in _forms(page, "/verdict") if f["action"] == how]
    return form | ({"verdict": "contradicted", "note": NOTE} if how == "override" else {})


def _press(app: App, path: str, form: dict[str, str], **typed: str) -> tuple[str, bool]:
    """Send it. The answer, and whether it is a refusal."""
    assert app.handle(Request("POST", path, {}, dict(HOST), form | typed)).status == 303
    assert app.flash is not None
    return app.flash


def _log(conn: sqlite3.Connection, action: str) -> list[dict]:
    rows = conn.execute(
        "SELECT payload_json FROM audit_log WHERE action = ? ORDER BY seq", (action,)
    )
    return [json.loads(p) for (p,) in rows]


def _entries(conn: sqlite3.Connection) -> int:
    return conn.execute("SELECT COUNT(*) FROM audit_log WHERE action != 'view'").fetchone()[0]


def _verified(conn: sqlite3.Connection, to: Path) -> str:
    """What the check of the exported case says of its verdicts. No check of it fails."""
    out = to / f"after-{_entries(conn)}.zip"
    found = verify_bundle(export.export_bundle(conn, out, DANA, counsel_confirmed=True).path)
    assert [f"{f.check}: {f.detail}" for f in found if f.level == FAIL] == []
    return " ".join(f.detail for f in found if f.level == PASS and f.check == "verdicts")


_START = datetime.now(UTC)  # read once, or a test over the turn of a minute expects two times


def _on(day: int) -> Callable[[], datetime]:
    """A clock that stands on a day after the demo was made."""
    when = _START + timedelta(days=day)
    return lambda: when


def _printed(clock: Callable[[], datetime]) -> str:
    return clock().strftime("%Y-%m-%d %H:%M UTC")


# ---------------------------------------------------------------- an override stays one


@pytest.fixture
def overridden(conn) -> sqlite3.Connection:
    """Dana set C10's verdict against the rules, and Pat confirmed it."""
    actions.override_verdict(conn, CONTRADICTED, Verdict.UNPROVEN, DANA, NOTE, _on(1))
    actions.confirm_verdict(conn, CONTRADICTED, PAT, "I agree.", _on(2))
    return conn


def _is_danas(conn: sqlite3.Connection) -> None:
    st = claim_state(conn, CONTRADICTED)
    assert st.label == "Unproven (expert override)"
    assert (st.decision.override_note, st.decision.confirmed_by) == (NOTE, DANA)


def test_confirming_an_override_keeps_it_with_its_note_and_name(overridden):
    _is_danas(overridden)
    (entry,) = _log(overridden, "verdict.confirm")
    assert entry["verdict"] == "unproven" and entry["note"] == "I agree."
    assert entry["override_by"] == DANA


def test_it_stays_one_after_a_rerun_and_the_exported_case_verifies(overridden, tmp_path):
    said = "then set by the expert, as logged"
    before = _verified(overridden, tmp_path)
    assert re.search(rf"\b1 {said}", before)
    assert CONTRADICTED in redecide(overridden, DANA, _on(3)).carried
    _is_danas(overridden)
    assert _verified(overridden, tmp_path) == before
    assert (
        "Verdict overridden (kept from the earlier run: nothing it rests on changed) by Dana Reyes,"
        f" {_printed(_on(1))}. Note: {NOTE} Verdict confirmed by Pat Examiner, {_printed(_on(2))}."
    ) in _words(render_report(overridden))


def test_the_claim_page_and_the_report_name_both(app, overridden):
    said = (
        f"Verdict overridden by Dana Reyes, {_printed(_on(1))}. Note: {NOTE} "
        f"Verdict confirmed by Pat Examiner, {_printed(_on(2))}."
    )
    claim = _words(_get(app, "/claim", id=CONTRADICTED))
    assert said in claim
    assert "Confirming an override keeps it one, with its note." in claim
    assert said in _words(render_report(overridden))
    log = _words(_get(app, "/log"))
    assert (
        f"Confirmed the verdict on {CONTRADICTED}. The verdict was unproven, set by Dana Reyes, "
        "and stays an expert override."
    ) in log


@pytest.mark.parametrize("path", ["/", "/claims", "/report"])
def test_every_list_still_calls_it_an_override(app, conn, path):
    """Each reads the same before and after the confirm, but for the length of the log."""

    def said() -> str:
        return re.sub(r"\d+(?= entries)", "", _words(_get(app, path)))

    actions.override_verdict(conn, CONTRADICTED, Verdict.UNPROVEN, DANA, NOTE)
    before = said()
    assert "verride" in before
    actions.confirm_verdict(conn, CONTRADICTED, PAT)
    assert said() == before


def test_the_button_says_that_the_override_stays(app, conn):
    page = _get(app, "/claim", id=CONTRADICTED)
    assert "Confirming an override" not in page
    actions.override_verdict(conn, CONTRADICTED, Verdict.UNPROVEN, DANA, NOTE)
    said = _press(app, "/verdict", _signing(_get(app, "/claim", id=CONTRADICTED), "confirm"))
    assert said == (
        f"Verdict on {CONTRADICTED} confirmed. It stays an expert override, with its note.",
        False,
    )
    _is_danas(conn)


def test_a_new_override_after_it_is_the_new_experts(overridden):
    actions.override_verdict(overridden, CONTRADICTED, Verdict.CONTRADICTED, PAT, "Read it.")
    st = claim_state(overridden, CONTRADICTED)
    assert (st.decision.override_note, st.decision.confirmed_by) == ("Read it.", PAT)


def test_a_confirmation_of_the_rules_own_verdict_is_as_before(conn):
    actions.confirm_verdict(conn, CONTRADICTED, PAT, "Read.")
    st = claim_state(conn, CONTRADICTED)
    assert st.label == "Contradicted" and st.decision.confirmed_by == PAT
    assert "override_by" not in _log(conn, "verdict.confirm")[0]


def test_a_case_an_older_version_confirmed_still_verifies(conn, tmp_path):
    """Before this, a confirm wiped the override's note and name, and logged no override_by. Such
    a case holds what it held, and its bundle says what the log says."""
    actions.override_verdict(conn, CONTRADICTED, Verdict.UNPROVEN, DANA, NOTE)
    vid = claim_state(conn, CONTRADICTED).decision.id
    with conn:
        conn.execute(
            "UPDATE verdicts SET confirmed_by = ?, override_note = NULL WHERE id = ?", (PAT, vid)
        )
        p = {"verdict_id": vid, "verdict": "unproven", "note": ""}
        audit_log.append(conn, datetime.now(UTC), PAT, "verdict.confirm", p)
    _verified(conn, tmp_path)


@pytest.mark.parametrize("whose", [PAT, None])
def test_a_confirmation_that_names_another_override_fails_the_check(conn, tmp_path, whose):
    """override_by is read against the log: the override has to be there, and that expert's."""
    if whose:
        actions.override_verdict(conn, CONTRADICTED, Verdict.UNPROVEN, DANA, NOTE)
    d = claim_state(conn, CONTRADICTED).decision
    p = {"verdict_id": d.id, "verdict": d.verdict.value, "note": "", "override_by": whose or DANA}
    with conn:
        audit_log.append(conn, datetime.now(UTC), PAT, "verdict.confirm", p)
    # an export runs verify-bundle on what it is about to write
    with pytest.raises(actions.ReviewError, match="an override that the log does not hold"):
        export.export_bundle(conn, tmp_path / "b.zip", DANA, counsel_confirmed=True)


# ---------------------------------------------------------------- the day it was signed


@pytest.mark.parametrize("reruns", [1, 3])
def test_a_kept_sign_off_prints_the_day_it_was_made(conn, reruns):
    actions.confirm_verdict(conn, "C04", DANA, "Read.", _on(1))
    actions.override_verdict(conn, "C06", Verdict.CONTRADICTED, DANA, "Wrong.", _on(1))
    for n in range(reruns):
        assert {"C04", "C06"} <= set(redecide(conn, PAT, _on(5 + n)).carried)
    report = _words(render_report(conn))
    for how in ("confirmed", "overridden"):
        assert (
            f"Verdict {how} (kept from the earlier run: nothing it rests on changed) by Dana Reyes,"
            f" {_printed(_on(1))}."
        ) in report


def test_a_sign_off_made_after_a_rerun_prints_its_own_day(conn):
    actions.confirm_verdict(conn, "C04", DANA, "Read.", _on(1))
    redecide(conn, PAT, _on(5))
    actions.confirm_verdict(conn, "C04", PAT, "Read it again.", _on(6))
    assert f"Verdict confirmed by Pat Examiner, {_printed(_on(6))}." in _words(render_report(conn))


# ---------------------------------------------------------------- a page left open


def _supports(conn: sqlite3.Connection, claim: str) -> list[str]:
    return [x.id for x in claim_state(conn, claim).evidence if x.stance is Stance.SUPPORTS]


def _accept_and_rerun(conn: sqlite3.Connection) -> None:
    for i in _supports(conn, WAITING):
        actions.decide_evidence(conn, i, EvidenceStatus.ACCEPTED, DANA, READ)
    redecide(conn, DANA)


def _reword(conn: sqlite3.Connection, text: str = "PETROV asked for two concert tickets.") -> None:
    actions.set_claim_status(conn, WAITING, ClaimStatus.EDITED, DANA, text=text)


CHANGES: dict[str, Callable[[sqlite3.Connection], object]] = {
    "a re-run gave it another verdict": _accept_and_rerun,
    "a record was decided since": lambda c: actions.decide_evidence(
        c, _supports(c, WAITING)[0], EvidenceStatus.ACCEPTED, DANA, READ
    ),
    "the claim was reworded": _reword,
    "somebody overrode it": lambda c: actions.override_verdict(
        c, WAITING, Verdict.CONTRADICTED, DANA, NOTE
    ),
    "somebody confirmed it": lambda c: actions.confirm_verdict(c, WAITING, DANA),
    "a phone's user changed": lambda c: actions.withdraw_stipulation(
        c, stipulation_id(StipulationKind.DEVICE_OWNER, "dev:item1"), DANA
    ),
}


def _verdict(conn: sqlite3.Connection) -> tuple:
    d = claim_state(conn, WAITING).decision
    return d.verdict, d.confirmed_by, d.override_note


@pytest.mark.parametrize("how", ["confirm", "override"])
@pytest.mark.parametrize("change", CHANGES)
def test_an_old_page_signs_no_verdict_it_did_not_show(app, conn, change, how):
    old = _signing(_get(app, "/claim", id=WAITING), how)
    CHANGES[change](conn)
    was, n = _verdict(conn), _entries(conn)
    msg, refused = _press(app, "/verdict", old)
    assert refused and msg == (
        "Not recorded: the claim, its verdict or its sign-off changed after the page opened. Read"
        " it as it stands now, then decide"
    )
    assert _verdict(conn) == was and _entries(conn) == n
    # the page as it stands now signs
    msg, refused = _press(app, "/verdict", _signing(_get(app, "/claim", id=WAITING), how))
    assert not refused, msg
    assert _verdict(conn)[1] == PAT or change == "somebody overrode it" and how == "confirm"


@pytest.mark.parametrize("how", ["confirm", "override"])
def test_a_rerun_that_leaves_the_verdict_as_it_was_refuses_nothing(app, conn, how):
    old = _signing(_get(app, "/claim", id=WAITING), how)
    redecide(conn, DANA)
    msg, refused = _press(app, "/verdict", old)
    assert not refused, msg


def _item_forms(app: App, conn: sqlite3.Connection) -> dict[str, tuple[str, dict[str, str]]]:
    """The two forms that decide a record of WAITING: the claim page's, and One record's."""
    item = _supports(conn, WAITING)[0]
    (mine,) = [
        f for f in _forms(_get(app, "/claim", id=WAITING), "/evidence/decide") if f["id"] == item
    ]
    (record,) = [
        f for f in _forms(_get(app, "/evidence", id=item), "/evidence/decide") if "asks" in f
    ]
    answers = {k.replace("item", "answer"): "accepted" for k in record if k.startswith("item")}
    return {
        "the claim page": ("/evidence/decide", mine | {"status": "accepted", "reason": READ}),
        "One record": ("/evidence/decide", record | answers | {"reason": READ}),
    }


@pytest.mark.parametrize("where", ["the claim page", "One record"])
@pytest.mark.parametrize("change", ["the claim was reworded", "somebody overrode it"])
def test_an_old_pages_accept_never_counts_for_another_claim_or_verdict(app, conn, where, change):
    path, old = _item_forms(app, conn)[where]
    CHANGES[change](conn)
    n = _entries(conn)
    msg, refused = _press(app, path, old)
    assert refused and "Read it as it stands now, then decide" in msg, msg
    assert _entries(conn) == n
    msg, refused = _press(app, path, _item_forms(app, conn)[where][1])
    assert not refused, msg


@pytest.mark.parametrize("where", ["the claim page", "One record"])
def test_an_old_page_never_undoes_a_decision_it_did_not_show(app, conn, where):
    path, old = _item_forms(app, conn)[where]
    actions.decide_evidence(conn, old.get("id", ""), EvidenceStatus.DISMISSED, DANA, "Not it.")
    msg, refused = _press(app, path, old)
    assert refused and "Read it as it stands now, then decide" in msg, msg
    (item,) = [x for x in claim_state(conn, WAITING).evidence if x.id == old["id"]]
    assert item.status is EvidenceStatus.DISMISSED


def test_a_contradiction_is_confirmed_only_for_the_words_shown(app, conn):
    """The claim page's one-click step (rule 1b) records an acceptance and re-runs the verdicts."""
    page = {}
    for st in claim_states(conn):
        for f in _forms(_get(app, "/claim", id=st.claim.id), "/evidence/confirm"):
            page.setdefault(st.claim.id, f)
    if not page:  # the demo leaves none open: reopen one
        st = next(
            s
            for s in claim_states(conn)
            for x in s.evidence
            if x.stance is Stance.CONTRADICTS and x.status is EvidenceStatus.ACCEPTED
        )
        for x in st.evidence:
            if x.stance is Stance.CONTRADICTS:
                actions.decide_evidence(conn, x.id, EvidenceStatus.OPEN, DANA, "Look again.")
        redecide(conn, DANA)
        for f in _forms(_get(app, "/claim", id=st.claim.id), "/evidence/confirm"):
            page.setdefault(st.claim.id, f)
    ((claim, old),) = list(page.items())[:1]
    actions.set_claim_status(conn, claim, ClaimStatus.EDITED, DANA, text="Something else.")
    n = _entries(conn)
    msg, refused = _press(app, "/evidence/confirm", old, status="accepted", reason=READ)
    assert refused and _entries(conn) == n, msg


DECIDES = ("/verdict", "/evidence/decide", "/evidence/confirm")


def test_every_form_that_decides_says_what_its_page_showed(app, conn):
    found = dict.fromkeys(DECIDES, 0)
    for st in claim_states(conn):
        pages = [_get(app, "/claim", id=st.claim.id)]
        pages += [_get(app, "/evidence", id=x.id) for x in st.evidence[:2]]
        for form in (f for page in pages for f in _Reader(page).forms):
            if form["action"] in found and form["sends"].get("asks") != "flag":
                found[form["action"]] += 1
                assert form["sends"].get("seen"), (st.claim.id, form)
            if form["action"] == "/verdict":  # and what a press is compared with is the same
                assert form["sends"]["seen"] == as_shown.of_verdict(claim_state(conn, st.claim.id))
    assert found["/verdict"] == 2 * len(claim_states(conn)) and found["/evidence/decide"] > 20


def test_a_form_that_does_not_say_it_records_nothing(app, conn):
    for path, form in (
        ("/verdict", _signing(_get(app, "/claim", id=WAITING), "confirm")),
        *_item_forms(app, conn).values(),
    ):
        form.pop("seen")
        n = _entries(conn)
        msg, refused = _press(app, path, form)
        assert refused and _entries(conn) == n, msg
