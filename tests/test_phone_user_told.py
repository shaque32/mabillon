"""What the pages, the report and the command line say of a phone's user once that has changed, or
one person used two phones: who is meant, whom it was before, and what stands confirmed for whom
(core/identity/phone_users.py). Synthetic case01."""

from __future__ import annotations

import re
import sqlite3
from datetime import UTC, datetime

from cli.main import main
from core.contracts import StipulationKind
from core.report import html as report
from core.review import actions, audit_log
from tests.test_phone_user_forms import (  # noqa: F401 - app, conn, made and inputs are fixtures
    EXPERT,
    GALAXY,
    IPHONE,
    ONE,
    TELEGRAM,
    TWO,
    _Fields,
    _petrov,
    _send,
    _twice,
    _users,
    app,
    conn,
    inputs,
    made,
)
from tests.test_setup_page import step, words
from tests.test_start_case import get
from ui.app import App
from ui.identity_facts import Facts

LABEL = {ONE: "Apple iPhone 13 (A2482)", TWO: "Samsung Galaxy S22 (SM-S901U)"}


def _page(app: App, path: str) -> str:  # noqa: F811
    r = get(app, path)
    assert r.status == 200, r.body[:300]
    return words(r.body.decode())


def _one_person(app: App) -> None:  # noqa: F811
    page = _twice(app)
    _send(app, page, **{f"who.{TWO}": _Fields(page).choices[f"who.{TWO}"][0][0]})


# ---------------------------------------------------------------- the audit log


def test_the_log_says_that_one_person_used_both_phones(app, conn):  # noqa: F811
    _one_person(app)
    log = _page(app, "/log")
    assert f"Marcus Reyes used {LABEL[TWO]}. The same person used {LABEL[ONE]}." in log
    assert f"Marcus Reyes used {LABEL[ONE]}. The same person" not in log  # not said yet by then


def test_the_log_says_that_two_people_have_one_name(app, conn):  # noqa: F811
    _send(app, _twice(app), **{f"who.{TWO}": "new"})
    assert (
        f"Marcus Reyes used {LABEL[TWO]}. Another person than Marcus Reyes, who used {LABEL[ONE]}."
    ) in _page(app, "/log")


def test_the_log_tells_a_name_put_right_from_somebody_else(app, conn):  # noqa: F811
    person = _petrov(app, conn)
    _send(app, step(app, "owners"), 0, person="Daniel J. Petrov", who=person)
    _send(app, step(app, "owners"), 0, person="Marcus Reyes", who="new")
    log = _page(app, "/log")
    used = f"used {LABEL[ONE]}."
    assert f"Daniel J. Petrov {used} Until then their name was Daniel Petrov." in log
    assert f"Marcus Reyes {used} Another person than Daniel J. Petrov." in log


def test_a_link_is_logged_with_the_name_the_person_had_then(app, conn):  # noqa: F811
    person = _petrov(app, conn)
    _send(app, step(app, "owners"), 0, person="Dan Petrov", who=person)
    actions.link_account(conn, "acct:item1:Telegram:7001002", person, EXPERT, "He says so.")
    log = _page(app, "/log")
    assert "Linked Telegram 5551234 to Daniel Petrov." in log
    assert "Linked Telegram 7001002 to Dan Petrov." in log


def test_a_link_of_an_older_case_is_logged_with_the_person_it_was_made_for(app, conn):  # noqa: F811
    """Until bundle 1.7.0 a phone's next user took the id of the one before."""
    person = _petrov(app, conn)
    with conn:
        conn.execute("UPDATE persons SET name = 'Marcus Reyes' WHERE id = ?", (person,))
        audit_log.append(
            conn,
            datetime.now(UTC),
            EXPERT,
            "stipulation.confirm",
            {
                "stipulation_id": actions.stipulation_id(StipulationKind.DEVICE_OWNER, ONE),
                "person": "Marcus Reyes",
                "statement": f"Marcus Reyes used {LABEL[ONE]} ({ONE}).",
            },
        )
    log = _page(app, "/log")
    assert "Linked Telegram 5551234 to Daniel Petrov." in log
    assert "to Marcus Reyes" not in log


def test_the_log_says_why_a_former_user_left_the_case(app, conn):  # noqa: F811
    _send(app, step(app, "owners"), **{f"person.{ONE}": "Dnaiel Petrof"})
    _send(app, step(app, "owners"), 0, person="Marcus Reyes", who="new")
    assert (
        f"Removed the person Dnaiel Petrof, whom the case had only as the user of {LABEL[ONE]}."
        in _page(app, "/log")
    )


# ---------------------------------------------------------------- People and accounts


def test_a_former_user_is_not_said_to_be_named_in_the_document(app, conn):  # noqa: F811
    person = _petrov(app, conn)
    _send(app, step(app, "owners"), 0, person="Marcus Reyes", who="new")
    page = _page(app, "/identities")
    assert (
        f"Daniel Petrov Was stipulated as the user of the {LABEL[ONE]}, until another person was "
        "named on Set up and run."
    ) in page
    assert f"Marcus Reyes Used the {LABEL[ONE]}, stipulated on Set up and run." in page
    assert "Named in the document. Added by" not in page
    assert Facts(conn).earlier == {person: [ONE]}


def test_somebody_added_by_name_stays_named_in_the_document(app, conn):  # noqa: F811
    actions.add_person(conn, "ELENA REYES", EXPERT)
    page = _send(app, step(app, "owners"), **{f"person.{ONE}": "Elena Reyes"})
    _send(app, page, **{f"who.{ONE}": "person:elena-reyes"})
    _send(app, step(app, "owners"), 0, person="Marcus Webb", who="new")
    page = _page(app, "/identities")
    assert "ELENA REYES Named in the document. Added by Test Expert." in page


def test_people_of_one_name_are_told_apart_by_what_they_were(app, conn):  # noqa: F811
    """An earlier user, a withdrawn one and today's, all of one name."""
    person = _petrov(app, conn)
    _send(app, step(app, "owners"), 0, person="Daniel Petrov", who="new")
    other = _users(conn)[ONE][0]
    page = _page(app, "/identities")
    assert f"Daniel Petrov (the {IPHONE}'s user) Used the" in page
    assert f"Daniel Petrov (the {IPHONE}'s earlier user) Was stipulated as" in page
    _send(app, step(app, "owners"), 0, "/stipulation/withdraw")
    page = _page(app, "/identities")
    assert f"Daniel Petrov (withdrawn as the {IPHONE}'s user) Was stipulated as" in page
    assert person != other and "(named in the document)" not in page


def test_the_users_stand_in_the_order_of_the_phones(app, conn):  # noqa: F811
    _petrov(app, conn)
    _send(app, step(app, "owners"), **{f"person.{TWO}": "Marcus Reyes"})
    _send(app, step(app, "owners"), 0, person="Zoe Webb", who="new")  # her id comes last
    used = [p.name for p in Facts(conn).people if p.devices]
    assert used == ["Zoe Webb", "Marcus Reyes"]
    assert GALAXY in _page(app, "/identities")


# ---------------------------------------------------------------- the command line


def _stipulate(app: App, person: str, device: str, *how: str) -> int:  # noqa: F811
    assert app.case is not None
    of = ["--db", str(app.case.db), "--device", device, "--person", person, "--by", EXPERT]
    return main(["stipulate", *of, *how])


def test_the_command_line_asks_who_a_name_is_and_records_nothing(app, conn, capsys):  # noqa: F811
    assert _stipulate(app, "Marcus Reyes", ONE) == 0
    assert _stipulate(app, "Marcus Reyes", TWO) == 2
    first = _users(conn)[ONE][0]
    assert capsys.readouterr().err == (
        "error: this name could mean somebody already named in this case, so nothing was recorded. "
        "Run it again with one of these:\n"
        f"  --same-as {first}  Marcus Reyes, who used {LABEL[ONE]} ({ONE})\n"
        "  --another-person  somebody this case does not have yet\n"
    )
    assert set(_users(conn)) == {ONE}
    assert _stipulate(app, "Marcus Reyes", TWO, "--same-as", first) == 0
    assert _users(conn)[TWO] == _users(conn)[ONE]
    assert _stipulate(app, "Marcus Reyes", TWO, "--another-person") == 0
    users = _users(conn)
    assert users[ONE][0] != users[TWO][0] and users[ONE][1] == users[TWO][1]


def test_the_command_line_tells_a_name_put_right_from_somebody_else(app, conn, capsys):  # noqa: F811
    person = _petrov(app, conn)
    capsys.readouterr()
    assert _stipulate(app, "Dan Petrov", ONE) == 2
    assert capsys.readouterr().err == (
        f"error: {LABEL[ONE]} ({ONE}) already has a user, Daniel Petrov, so nothing was recorded. "
        "Run it again with one of these:\n"
        f"  --same-as {person}  only the name changes: the same person used this phone\n"
        "  --another-person  somebody else used it, and what you confirmed for Daniel Petrov stays"
        " with them\n"
    )
    assert _stipulate(app, "Dan Petrov", ONE, "--same-as", person) == 0
    assert _users(conn) == {ONE: (person, "Dan Petrov")}
    assert _stipulate(app, "Dan Petrov", ONE) == 0  # nothing new: no question
    assert _stipulate(app, "Marcus Reyes", ONE, "--another-person") == 0
    assert [name for _id, name in _users(conn).values()] == ["Marcus Reyes"]


def test_the_command_line_takes_an_answer_it_did_not_ask_for(app, conn, capsys):  # noqa: F811
    """A withdrawn user's name is theirs, so nothing is asked. Who says all the same who it is, or
    that it is another person of that name, is taken at their word."""
    person = _petrov(app, conn)
    _send(app, step(app, "owners"), 0, "/stipulation/withdraw")
    capsys.readouterr()
    assert _stipulate(app, "Daniel Petrov", ONE, "--same-as", person) == 0
    assert _users(conn) == {ONE: (person, "Daniel Petrov")}
    _send(app, step(app, "owners"), 0, "/stipulation/withdraw")
    assert _stipulate(app, "Daniel Petrov", ONE, "--another-person") == 0
    assert capsys.readouterr().err == ""
    second, name = _users(conn)[ONE]
    assert second != person and name == "Daniel Petrov"
    whose = "SELECT person_id FROM identity_links WHERE status = 'confirmed'"
    assert conn.execute(whose).fetchall() == [(person,)]
    log = _page(app, "/log")
    assert f"Daniel Petrov used {LABEL[ONE]}. Another person than Daniel Petrov." in log


def test_the_command_line_names_an_earlier_user_by_their_phone(app, conn, capsys):  # noqa: F811
    person = _petrov(app, conn)
    assert _stipulate(app, "Marcus Reyes", ONE, "--another-person") == 0
    capsys.readouterr()
    assert _stipulate(app, "Daniel Petrov", TWO) == 2
    said_so = f"Daniel Petrov, named before as the user of {LABEL[ONE]} ({ONE})\n"
    assert f"  --same-as {person}  {said_so}" in capsys.readouterr().err
    actions.add_person(conn, "ANN LEE", EXPERT)
    assert _stipulate(app, "Ann Lee", TWO) == 2
    assert "  ANN LEE, already in this case\n" in capsys.readouterr().err


def test_the_command_line_lists_an_earlier_user_who_left_the_case(app, conn, capsys):  # noqa: F811
    """Two Petrovs in turn, with nothing confirmed, and then Reyes: only the log has them."""
    assert _stipulate(app, "Daniel Petrov", ONE) == 0
    first = _users(conn)[ONE][0]
    assert _stipulate(app, "Daniel Petrov", ONE, "--another-person") == 0
    second = _users(conn)[ONE][0]
    assert _stipulate(app, "Marcus Reyes", ONE, "--another-person") == 0
    reyes = _users(conn)[ONE][0]
    capsys.readouterr()
    assert _stipulate(app, "Daniel Petrov", ONE) == 2
    before = f"Daniel Petrov, named before as the user of {LABEL[ONE]} ({ONE})"
    asks = (
        "error: this name could mean somebody already named in this case, so nothing was recorded. "
        "Run it again with one of these:\n"
        f"  --same-as {reyes}  still Marcus Reyes: only the name changes: the same person used this"
        " phone\n"
        f"  --same-as {second}  {before}, the second of 2 of that name\n"
        f"  --same-as {first}  {before}, the first of 2 of that name\n"
        "  --another-person  somebody this case does not have yet\n"
    )
    assert capsys.readouterr().err == asks
    assert _stipulate(app, "Daniel Petrov", ONE, "--same-as", first) == 0
    assert _users(conn) == {ONE: (first, "Daniel Petrov")}
    assert _stipulate(app, "Daniel Petrov", ONE, "--another-person") == 0
    assert _users(conn)[ONE][0] not in {first, second, reyes}
    said_once = f"Daniel Petrov used {LABEL[ONE]}. Another person than Daniel Petrov."
    log = _page(app, "/log")
    assert said_once in log and f"{said_once} Another person" not in log


def test_the_command_line_joins_nobody_the_name_does_not_fit(app, conn, capsys):  # noqa: F811
    person = _petrov(app, conn)
    capsys.readouterr()
    assert _stipulate(app, "Marcus Reyes", TWO, "--same-as", person) == 2
    assert capsys.readouterr().err == (
        f"error: Marcus Reyes is not a name of {person}, so nothing was recorded\n"
    )
    for name, device, why in (
        ("Marcus Reyes", "dev:none", "no device dev:none"),
        ("Daniel Petrov", "dev:none", "no device dev:none"),  # a name the case has
        (" ", ONE, "person name is empty"),
    ):
        assert _stipulate(app, name, device) == 2
        assert capsys.readouterr().err == f"error: {why}\n"
    assert set(_users(conn)) == {ONE}


# ---------------------------------------------------------------- the report


def _limits(conn: sqlite3.Connection) -> list[str]:  # noqa: F811
    """The report's lines about who used each phone."""
    items = report._limitations(conn, report.sources(conn)).split("<li>")
    return [t for x in items if "stipulation, not a finding" in (t := " ".join(words(x).split()))]


def test_the_report_says_that_one_person_used_both_phones(app, conn):  # noqa: F811
    _one_person(app)
    one, two = _limits(conn)
    used = {d: f"{LABEL[d]} ({d})" for d in LABEL}
    assert (
        f"Marcus Reyes used {used[ONE]}. The expert said the same person used {used[TWO]}. "
        "Mabillon did not verify who used the phone."
    ) in one
    assert f"used {used[TWO]}. The expert said the same person used {used[ONE]}. " in two


def test_the_report_says_that_two_people_have_one_name(app, conn):  # noqa: F811
    _send(app, _twice(app), **{f"who.{TWO}": "new"})
    one, two = _limits(conn)
    used = {d: f"{LABEL[d]} ({d})" for d in LABEL}
    assert f"used {used[ONE]}. Another person of this name used {used[TWO]}. Mabillon did" in one
    assert f"used {used[TWO]}. Another person of this name used {used[ONE]}. Mabillon did" in two


def test_the_report_tells_a_user_from_an_earlier_one_of_the_same_name(app, conn):  # noqa: F811
    _petrov(app, conn)
    _send(app, step(app, "owners"), 0, person="Daniel Petrov", who="new")
    (one,) = _limits(conn)
    assert f"used {LABEL[ONE]} ({ONE}). The case has another person of this name. Mabillon" in one


def test_the_report_adds_nothing_where_the_names_differ(app, conn):  # noqa: F811
    _petrov(app, conn)
    _send(app, step(app, "owners"), **{f"person.{TWO}": "Marcus Reyes"})
    for line in _limits(conn):
        assert "same person" not in line and "of this name" not in line
        assert re.search(r"used [^.]+\(dev:item\d\)\. Mabillon did not verify", line)
