"""Who placed a call the claim puts on no app, when its other side is a person the expert named or
a display name, not a phone number ("Item 1 received a call from Marcus Reyes"). Every call is
invented; the model is scripted."""

from __future__ import annotations

import pytest

from core.audit.checks import run_checks
from core.contracts import CheckOutcome
from tests.test_fill_calls import PETROV, REYES, W, conn, fill  # noqa: F401  (conn is a fixture)

PASS, FAIL, OPEN = CheckOutcome.PASS, CheckOutcome.FAIL, CheckOutcome.INCONCLUSIVE
ON = "On June 8, 2026, at about 9:00 p.m. EDT,"
AT_8 = W("June 8", "2026-06-08T20:52", "2026-06-08T21:09")


def _fill(conn, words, **change):  # noqa: F811
    return fill(conn, f"{ON} {words}", window=AT_8, **{"people": ["Marcus Reyes"], **change})


@pytest.mark.parametrize(
    ("words", "by", "outcome"),
    [
        ("Item 1 received a call from Marcus Reyes.", REYES, PASS),
        ("Item 1 received an incoming call from Marcus Reyes.", REYES, PASS),
        ("Marcus Reyes called Item 1.", REYES, PASS),
        ("Marcus Reyes placed a call to PETROV.", REYES, PASS),
        ("Item 1 called Marcus Reyes.", PETROV, FAIL),
        ("PETROV made a call to Marcus Reyes.", PETROV, FAIL),
    ],
)
def test_a_person_on_no_named_app_gets_a_caller(conn, words, by, outcome):  # noqa: F811
    # The one call that evening is Marcus Reyes's WhatsApp call to PETROV's phone. A call on no
    # named app may be on any app, so every app's calls are read.
    people = ["Marcus Reyes", *(["PETROV"] if "PETROV" in words else [])]
    made, _ = _fill(conn, words, people=people)
    a = made["caller"]
    assert list(a.params.sent_by) == [by] and set(a.params.person_ids) == {PETROV, REYES}
    assert list(a.params.channels) == ["call"] and "event" not in made
    assert [r.outcome for r in run_checks(a, conn)] == [outcome]
    phone = ["dev:item1"] if "Item 1" in words else []
    assert list(made["record_time"].params.device_ids) == phone


@pytest.fixture
def garage(conn):  # noqa: F811
    """An incoming call at 9:01 p.m. from the one account shown as "Lena Garage"."""
    conn.execute(
        "INSERT INTO accounts VALUES ('a:lena', 'item1', 'x', NULL, 'Unspecified', 'q7',"
        " 'Lena Garage')"
    )
    conn.execute(
        "INSERT INTO calls VALUES ('c:lena', 'item1', 'x', 'dev:item1', 'Unspecified', 'a:lena',"
        " NULL, 'incoming', '2026-06-09T01:01:00Z', 0, NULL, 60, 0)"
    )
    yield conn
    conn.execute("DELETE FROM calls WHERE id = 'c:lena'")
    conn.execute("DELETE FROM accounts WHERE id LIKE 'a:lena%'")


@pytest.mark.parametrize(
    ("words", "outcome"),
    [
        ('Item 1 received a call from the party displayed as "Lena Garage".', PASS),
        ('Item 1 received an incoming call from "Lena Garage".', PASS),
        ('Item 1 placed a call to "Lena Garage".', FAIL),
    ],
)
def test_a_display_name_that_is_one_account_gets_a_caller(garage, words, outcome):
    made, _ = _fill(garage, words, people=[], handles=["Lena Garage"])
    a = made["caller"]
    assert list(a.params.account_ids) == ["a:lena"] and not a.params.handles
    assert "event" not in made
    assert [r.outcome for r in run_checks(a, garage)] == [outcome]


def test_a_display_name_on_two_accounts_gets_no_caller(garage):
    words = 'Item 1 received a call from "Lena Garage".'
    garage.execute(
        "INSERT INTO accounts VALUES ('a:lena2', 'item1', 'x', NULL, 'Viber', 'q8', 'Lena Garage')"
    )
    made, _ = _fill(garage, words, people=[], handles=["Lena Garage"])
    assert "caller" not in made


@pytest.mark.parametrize("saved", ["(646) 555-0131", "+16465550131"])
def test_a_display_name_saved_with_another_number_gets_no_caller(garage, saved):
    # The contact list saves the name with a number too: a call with that number may be the claim's.
    words = 'Item 1 placed a call to "Lena Garage".'

    def made():
        return _fill(garage, words, people=[], handles=["Lena Garage"])[0]

    garage.execute(
        "INSERT INTO contacts (id, source_id, locator, name, identifier) VALUES"
        " ('contact:lena', 'item1', 'x', 'Lena Garage', ?)",
        (saved,),
    )
    garage.execute(
        "INSERT INTO accounts VALUES ('a:lena2', 'item1', 'x', NULL, 'Phone', '+16465550131', NULL)"
    )
    try:
        if saved[0] != "+":  # the checks read that spelling as the name's second account
            assert "caller" in made()  # the number is on no call
        garage.execute(
            "INSERT INTO calls VALUES ('c:lena2', 'item1', 'x', 'dev:item1', 'Phone', NULL,"
            " 'a:lena2', 'outgoing', '2026-06-09T01:03:00Z', 0, NULL, 60, 0)"
        )
        assert "caller" not in made()
    finally:
        garage.execute("DELETE FROM calls WHERE id = 'c:lena2'")
        garage.execute("DELETE FROM contacts WHERE id = 'contact:lena'")


@pytest.mark.parametrize(
    "words",
    [
        "Item 1 received a video call from Marcus Reyes.",
        "Item 1 received a Signal call from Marcus Reyes.",
        "Item 1 received a call back from Marcus Reyes.",
        "Item 1 received a call from Marcus Reyes and called back.",
        "Item 1 did not receive a call from Marcus Reyes.",
        "Item 2 received a call from Marcus Reyes.",
        "Marcus Reyes received a call from Marcus Reyes.",
        "Marcus Reyes's phone called Item 1.",
    ],
)
def test_other_calls_on_no_named_app_get_no_caller(conn, words):  # noqa: F811
    made, _ = _fill(conn, words)
    assert "caller" not in made


def test_a_name_an_unlinked_account_also_shows_gets_no_caller(conn):  # noqa: F811
    # A call on no named app may be that account's, and no expert has said whose it is.
    words = "Item 1 called Marcus Reyes."
    assert "caller" in _fill(conn, words)[0]
    conn.execute(
        "INSERT INTO accounts VALUES ('a:other', 'item1', 'x', NULL, 'Viber', '777',"
        " 'Marcus Reyes')"
    )
    try:
        assert "caller" not in _fill(conn, words)[0]
    finally:
        conn.execute("DELETE FROM accounts WHERE id = 'a:other'")


def test_a_number_the_person_holds_on_an_unlinked_account_gets_no_caller(conn):  # noqa: F811
    # Marcus Reyes's number is on FaceTime too and no link ties that account to them: a call
    # there may be the claim's call, so the linked accounts alone cannot say who placed it.
    words = "Item 1 called Marcus Reyes."
    conn.execute(
        "INSERT INTO accounts VALUES ('a:ft', 'item1', 'x', NULL, 'FaceTime', '+1 (212) 555-0122',"
        " NULL)"
    )
    try:
        assert "caller" not in _fill(conn, words)[0]
    finally:
        conn.execute("DELETE FROM accounts WHERE id = 'a:ft'")


@pytest.mark.parametrize(
    ("frm", "to", "way", "outcome"),
    [
        ("a:777", None, "incoming", FAIL),  # the phone did not place it, so PETROV did not
        (None, "a:777", "outgoing", OPEN),  # it may be the call to Marcus Reyes the claim means
        (None, "a:777", "unknown", OPEN),
    ],
)
def test_a_call_with_a_number_nobody_is_linked_to_may_hold_a_fail_open(
    conn,  # noqa: F811
    frm,
    to,
    way,
    outcome,
):
    """The claim says Item 1 called Marcus Reyes, and the one call between them that evening is
    his. A call the phone made in the same minutes to a number no link ties to anyone may be the
    one the claim means, as the time check already reads it."""
    made, _ = _fill(conn, "Item 1 called Marcus Reyes.")
    assert [r.outcome for r in run_checks(made["caller"], conn)] == [FAIL]
    conn.execute(
        "INSERT INTO accounts VALUES ('a:777', 'item1', 'x', NULL, 'unknown', '+12125550777', NULL)"
    )
    conn.execute(
        "INSERT INTO calls VALUES ('c:777', 'item1', 'x', 'dev:item1', 'unknown', ?, ?, ?,"
        " '2026-06-09T01:02:00Z', 0, NULL, 60, 0)",
        (frm, to, way),
    )
    try:
        (r,) = run_checks(made["caller"], conn)
    finally:
        conn.execute("DELETE FROM calls WHERE id = 'c:777'")
        conn.execute("DELETE FROM accounts WHERE id = 'a:777'")
    assert r.outcome is outcome, r.detail
    assert ("c:777" in r.record_ids) is (outcome is OPEN)
