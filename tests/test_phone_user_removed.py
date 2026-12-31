"""A file taken back out of the case (core/casework/remove.py), and the people its phone had: who
leaves the case with it, who stays, and what the next file of that name may not inherit
(core/identity/phone_users.py). Synthetic case01."""

from __future__ import annotations

import sqlite3

import pytest

from core.contracts import IdentityLinkStatus
from core.identity import aliases
from core.review import actions
from tests.test_import_dead_ends import _verify_dependents, send
from tests.test_phone_user_forms import (  # noqa: F401 - app, conn, made and inputs are fixtures
    EXPERT,
    ONE,
    TWO,
    _Fields,
    _people,
    _send,
    _users,
    _whose,
    app,
    conn,
    inputs,
    made,
)
from tests.test_phone_user_told import LABEL, _page
from tests.test_setup_page import logged, post, said, step
from ui.app import App


def _named(conn: sqlite3.Connection, device: str, name: str, **who) -> str:  # noqa: F811
    actions.stipulate_device_owner(conn, device, name, EXPERT, **who)
    return conn.execute(
        "SELECT person_id FROM stipulations WHERE subject_id = ?", (device,)
    ).fetchone()[0]


def _withdrawn(conn: sqlite3.Connection, device: str) -> None:  # noqa: F811
    actions.withdraw_stipulation(conn, f"stip:device_owner:{device}", EXPERT)


def _remove(app: App) -> str:  # noqa: F811
    post(app, "/case/remove_file", source="item1", reason="Wrong phone.")
    return app.flash[0]


def _account(conn: sqlite3.Connection, source: str) -> str:  # noqa: F811
    return conn.execute(
        "SELECT id FROM accounts WHERE source_id = ? AND device_id IS NULL ORDER BY id LIMIT 1",
        (source,),
    ).fetchone()[0]


def test_a_phones_second_user_leaves_with_its_file_like_the_first(app, conn):  # noqa: F811
    _named(conn, ONE, "Daniel Petrov")
    marcus = _named(conn, ONE, "Marcus Reyes")
    assert marcus != f"person:{ONE}:owner"
    _withdrawn(conn, ONE)
    assert _remove(app).startswith("Removed item1.xlsx")
    assert _people(conn) == {}
    assert logged(conn, "case.remove_file")[-1][1]["persons_removed"] == [marcus]
    assert not _verify_dependents(conn)


@pytest.mark.parametrize("holds", ["an account", "a name"])
def test_what_a_phones_second_user_holds_keeps_its_file(app, conn, holds):  # noqa: F811
    """As for the first: nothing the examiner confirmed goes with a file."""
    _named(conn, ONE, "Daniel Petrov")
    marcus = _named(conn, ONE, "Marcus Reyes")
    if holds == "an account":
        link = actions.link_account(conn, _account(conn, "item2"), marcus, EXPERT, "He says so.")
    else:
        actions.set_aliases(conn, marcus, ["SUBJECT-1"], EXPERT)
    _withdrawn(conn, ONE)
    why = {"an account": "a confirmed link from an account", "a name": "other names"}[holds]
    assert why in _remove(app)
    if holds == "an account":
        actions.decide_identity_link(conn, link, IdentityLinkStatus.REJECTED, EXPERT, "No.")
    else:
        actions.set_aliases(conn, marcus, [], EXPERT)
    assert _remove(app).startswith("Removed item1.xlsx")
    assert _people(conn) == {} and not _verify_dependents(conn)


def test_who_has_another_phone_stays_with_all_that_is_theirs(app, conn):  # noqa: F811
    """One person with two phones: one phone's file goes, and they lose nothing."""
    daniel = _named(conn, ONE, "Daniel Petrov")
    _named(conn, TWO, "Daniel Petrov", person_id=daniel)
    actions.set_aliases(conn, daniel, ["SUBJECT-1"], EXPERT)
    yes, maybe = [
        r[0]
        for r in conn.execute(
            "SELECT id FROM accounts WHERE source_id = 'item2' AND device_id IS NULL"
            " ORDER BY id LIMIT 2"
        )
    ]
    actions.link_account(conn, yes, daniel, EXPERT, "He says so.")
    no = actions.link_account(conn, maybe, daniel, EXPERT, "He says so.")
    actions.decide_identity_link(conn, no, IdentityLinkStatus.REJECTED, EXPERT, "Not his.")
    _withdrawn(conn, ONE)
    assert _remove(app).startswith("Removed item1.xlsx")
    assert _people(conn) == {daniel: "Daniel Petrov"}
    assert _users(conn) == {TWO: (daniel, "Daniel Petrov")}
    assert _whose(conn) == ["Daniel Petrov"]
    assert conn.execute("SELECT status FROM identity_links WHERE id = ?", (no,)).fetchone() == (
        "rejected",
    )
    assert [a.alias for a in aliases.stored(conn)] == ["SUBJECT-1"]
    assert not _verify_dependents(conn)


def test_who_the_document_names_stays(app, conn):  # noqa: F811
    person = actions.add_person(conn, "Daniel Petrov", EXPERT)
    _named(conn, ONE, "Daniel Petrov", person_id=person)
    actions.link_account(conn, _account(conn, "item2"), person, EXPERT, "He says so.")
    _withdrawn(conn, ONE)
    assert _remove(app).startswith("Removed item1.xlsx")
    assert _people(conn) == {person: "Daniel Petrov"} and _whose(conn) == ["Daniel Petrov"]
    assert not _verify_dependents(conn)


# ---------------------------------------------------------------- another file of the same name


def _another_file(app: App, inputs) -> None:  # noqa: F811
    """A phone's id comes from its file's name, so the next file has the removed one's."""
    assert _remove(app).startswith("Removed item1.xlsx")
    assert "Imported item1.xlsx" in send(app, inputs["item1"], "report")


def test_the_next_file_of_that_name_asks_whose_phone_it_is(app, conn, inputs):  # noqa: F811
    """Somebody who stays in the case is not taken for its user on a name alone."""
    daniel = _named(conn, ONE, "Daniel Petrov")
    _named(conn, TWO, "Daniel Petrov", person_id=daniel)
    _withdrawn(conn, ONE)
    _another_file(app, inputs)
    page = _send(app, step(app, "owners"), **{f"person.{ONE}": "Daniel Petrov"})
    assert "Say who it is" in said(page)
    assert [text for _v, text, _on in _Fields(page).choices[f"who.{ONE}"]] == [
        "Daniel Petrov Who used the Samsung Galaxy S22.",
        "Another person Whom this case does not have yet.",
    ]
    assert list(_users(conn)) == [TWO]


def test_the_next_file_of_that_name_gets_nobodys_account(app, conn, inputs):  # noqa: F811
    """Said without the page, as the command line's older calls and the evals do: a new person."""
    daniel = _named(conn, ONE, "Daniel Petrov")
    actions.link_account(conn, _account(conn, "item2"), daniel, EXPERT, "He says so.")
    marcus = _named(conn, ONE, "Marcus Reyes")
    _withdrawn(conn, ONE)
    _another_file(app, inputs)
    again = _named(conn, ONE, "Daniel Petrov")
    assert again not in (daniel, marcus) and _whose(conn) == ["Daniel Petrov"]
    assert conn.execute("SELECT person_id FROM identity_links").fetchall() == [(daniel,)]


def test_the_people_page_does_not_tie_a_former_user_to_the_next_file(app, conn, inputs):  # noqa: F811
    daniel = _named(conn, ONE, "Daniel Petrov")
    actions.link_account(conn, _account(conn, "item2"), daniel, EXPERT, "He says so.")
    _named(conn, ONE, "Marcus Reyes")
    assert f"Was stipulated as the user of the {LABEL[ONE]}, until" in _page(app, "/identities")
    _withdrawn(conn, ONE)
    _another_file(app, inputs)
    assert "Was stipulated as the user of a phone no longer in this case, until" in _page(
        app, "/identities"
    )
