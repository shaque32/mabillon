"""An audited case whose phone gets another user (core/identity/phone_users.py): the decisions on
records stay with the person they were made about, and every page, the report and the exported case
still print and check, also in a case an older version made. Synthetic case01 with the demo's
scripted answers; no model."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from core.bundle import export
from core.bundle.verify import FAIL, verify_bundle
from core.db import connect
from core.identity import phone_users
from core.report.html import render_report
from core.review import actions, audit_log
from core.review.redecide import redecide
from core.review.status import claim_states
from eval import demo
from tests.test_rerun_inputs import (  # noqa: F401 - built, root and conn are fixtures
    EXPERT,
    PHONES,
    _app,
    _audit,
    _page,
    built,
    conn,
    root,
)

DANIEL = f"person:{PHONES[0]}:owner"
ON_DANIEL = ("C03", "C07", "C12")  # the claims that rest on records accepted about him
ACCOUNT = "acct:item1:Instagram:m.reyes.auto"


def _decided(conn: sqlite3.Connection) -> dict[str, tuple[str, dict[str, str]]]:  # noqa: F811
    """Each claim's verdict and the records decided for it."""
    return {
        st.claim.id: (
            st.decision.verdict.value,
            {e.id: e.status.value for e in st.evidence if e.status.value != "open"},
        )
        for st in claim_states(conn)
    }


def _failures(conn: sqlite3.Connection, tmp_path: Path) -> list[str]:  # noqa: F811
    """What verify-bundle finds wrong with the case, exported as it is by default and whole."""
    out: list[str] = []
    for include in (None, "all"):
        path = tmp_path / f"{len(list(tmp_path.glob('*.zip')))}.zip"
        export.export_bundle(conn, path, EXPERT, counsel_confirmed=True, include=include)
        out += [f"{f.check}: {f.detail}" for f in verify_bundle(path) if f.level == FAIL]
    return out


def test_what_was_accepted_about_one_person_supports_nothing_about_the_next(conn):  # noqa: F811
    """Two Petrovs: Daniel's phone turns out to be Ivan's. PETROV in a claim now means Ivan, and
    every claim that rested on records accepted about Daniel asks again."""
    before = _decided(conn)
    actions.stipulate_device_owner(conn, PHONES[0], "Ivan Petrov", EXPERT)
    _audit(conn)
    after = _decided(conn)
    lost = {c for c, (verdict, _) in before.items() if verdict != after[c][0]}
    assert lost == set(ON_DANIEL)
    assert all((before[c][0], after[c][0]) == ("supported", "unproven") for c in lost)
    # not one decision was made up for him, and what was decided about others still stands
    for claim, (_verdict, decided) in after.items():
        assert decided.items() <= before[claim][1].items(), claim
    assert after["C05"][1] == before["C05"][1] and after["C10"] == before["C10"]


def _left(conn: sqlite3.Connection) -> None:  # noqa: F811
    """Nothing was confirmed for Daniel, so he left when Webb was named. His name was then added by
    hand, and Webb withdrawn."""
    actions.stipulate_device_owner(conn, PHONES[0], "Marcus Webb", EXPERT)
    assert actions.add_person(conn, "Daniel Petrov", EXPERT) != DANIEL
    actions.withdraw_stipulation(conn, f"stip:device_owner:{PHONES[0]}", EXPERT)


def _stayed(conn: sqlite3.Connection) -> None:  # noqa: F811
    """An account was confirmed for Daniel, so he is in the case, and the phone is Webb's."""
    actions.link_account(conn, ACCOUNT, DANIEL, EXPERT, "His own page names it.")
    actions.stipulate_device_owner(conn, PHONES[0], "Marcus Webb", EXPERT)


@pytest.mark.parametrize("chosen", ["another person", "Daniel himself"])
@pytest.mark.parametrize("earlier", [_left, _stayed])
def test_only_daniel_himself_brings_back_what_was_accepted_about_him(
    conn,  # noqa: F811
    tmp_path,
    earlier,
    chosen,
):
    """His name is stated for the phone again. For another person of that name, nothing accepted
    about him counts, and the three claims are open (Claude duet on #416: they read Supported).
    Chosen from the list, he is back with every decision."""
    before = _decided(conn)
    earlier(conn)
    q = phone_users.question(conn, PHONES[0], "Daniel Petrov")
    shown = [k.person_id for k in q.people]
    assert q.open and DANIEL in shown
    again = chosen == "Daniel himself"
    said = q.answer(DANIEL if again else phone_users.ANOTHER, shown)
    actions.stipulate_device_owner(
        conn, PHONES[0], said.name, EXPERT, person_id=said.person_id, apart_from=said.apart_from
    )
    (user,) = conn.execute(
        "SELECT person_id FROM stipulations WHERE subject_id = ?", (PHONES[0],)
    ).fetchone()
    assert (user == DANIEL) is again and (again or user not in shown)
    _audit(conn)
    after = _decided(conn)
    for claim in ON_DANIEL:
        assert before[claim][0] == "supported"
        assert after[claim][0] == ("supported" if again else "unproven"), claim
        if again:
            assert after[claim] == before[claim]
    assert _failures(conn, tmp_path) == []


def test_a_name_put_right_keeps_every_decision(conn):  # noqa: F811
    before = _decided(conn)
    actions.stipulate_device_owner(conn, PHONES[0], "Daniel J. Petrov", EXPERT, person_id=DANIEL)
    _audit(conn)
    assert _decided(conn) == before


@pytest.mark.parametrize("audited", [False, True])
def test_a_former_users_name_never_stops_a_page_the_report_or_the_export(
    root,  # noqa: F811
    conn,  # noqa: F811
    tmp_path,
    audited,
):
    """The tool never says "leader" itself; somebody can be called so. Once they have left the case
    only the log names them, and what an older run found about them."""
    actions.stipulate_device_owner(conn, PHONES[0], "Sam Leader", EXPERT)
    _audit(conn)
    actions.stipulate_device_owner(conn, PHONES[0], "Daniel Petrov", EXPERT)
    if audited:
        _audit(conn)
    assert "Sam Leader" in render_report(conn)
    app = _app(root)
    for path in ("/", "/setup", "/identities", "/claims", "/log", "/activity", "/report/read"):
        _page(app, path)
    for st in claim_states(conn):
        _page(app, f"/claim?id={st.claim.id}")
    assert _failures(conn, tmp_path) == []


@pytest.mark.parametrize("audited", [False, True])
def test_the_exported_case_checks_after_every_kind_of_change(conn, tmp_path, audited):  # noqa: F811
    """One person with both phones, a name put right, somebody else on one of them, and a phone
    with nobody."""
    actions.stipulate_device_owner(conn, PHONES[1], "Daniel Petrov", EXPERT, person_id=DANIEL)
    _audit(conn)
    actions.stipulate_device_owner(conn, PHONES[1], "Dan Petrov", EXPERT, person_id=DANIEL)
    actions.stipulate_device_owner(conn, PHONES[1], "Marcus Reyes", EXPERT, apart_from=(DANIEL,))
    actions.withdraw_stipulation(conn, f"stip:device_owner:{PHONES[0]}", EXPERT)
    if audited:
        _audit(conn)
        redecide(conn, EXPERT)
    assert audit_log.verify_chain(conn)
    assert _failures(conn, tmp_path) == []


def _as_older(monkeypatch) -> None:
    """The log entry an older version wrote for a phone's user: no word on who that is."""
    append = audit_log.append

    def older(c, at, actor, action, payload, **more):  # noqa: ANN001, ANN003, ANN202
        if action == "stipulation.confirm":
            payload = {k: payload[k] for k in ("stipulation_id", "person", "statement")}
        return append(c, at, actor, action, payload, **more)

    monkeypatch.setattr(audit_log, "append", older)


def test_a_case_of_an_older_version_checks_and_goes_on(tmp_path, monkeypatch):
    with monkeypatch.context() as m:
        _as_older(m)
        case, _ = demo.reset(tmp_path / "older")
    c = connect(case.db)
    try:
        said = c.execute(
            "SELECT payload_json FROM audit_log WHERE action = 'stipulation.confirm'"
        ).fetchall()
        assert len(said) == 2 and not any("person_id" in p for (p,) in said)
        assert _failures(c, tmp_path) == []
        before = _decided(c)
        actions.stipulate_device_owner(c, PHONES[0], "Ivan Petrov", EXPERT)
        assert c.execute("SELECT name FROM persons ORDER BY name").fetchall() == [
            ("Ivan Petrov",),
            ("Marcus Reyes",),
        ]
        assert _failures(c, tmp_path) == []
        _audit(c)
        assert _decided(c)["C03"] == ("unproven", {}) != before["C03"]
        assert _failures(c, tmp_path) == []
    finally:
        c.close()
