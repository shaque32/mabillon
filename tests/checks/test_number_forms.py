"""One phone number written two ways is one party's (`number_of`, `_fold_numbers`), and a form
the checks do not fold holds an absence or an "at most" count open (`other_form_rows`).

A person tied to "+19195550102" by a confirmed link must not miss the rows a LEAPP or UFDR
import wrote under "9195550102" (v5 a14: 9 rows bare beside 173 with "+1" on one number).
Only the same North American number beyond doubt folds. Every value is invented.
"""

import sqlite3
from datetime import datetime as D

import pytest

from core.audit.checks._common import Account, number_of
from core.contracts import CheckOutcome
from core.db import apply_schema, connect
from tests.checks.helpers import check, stipulate, window

OWNER, Y = "person:owner", "person:y"
APRIL = window(D(2026, 4, 1), D(2026, 4, 10), "April 1 to 9")
OWN, LINKED, FORM = "a:own", "a:y", "a:form"


def build(form_app: str, form_ident: str, *, sender_is_form: bool = True) -> sqlite3.Connection:
    """One phone, its owner stipulated. Y is tied by a confirmed link to "+19195550102" on
    Native Messages. On April 5 the phone holds one message between the owner and another
    account, `form_ident` on `form_app`, and nothing with Y's linked account."""
    conn = connect(":memory:")
    apply_schema(conn)
    conn.execute(
        "INSERT INTO sources VALUES ('p1', 'synthetic', 'full_extraction', 'file_system', 'f',"
        " '0', NULL, NULL, NULL, '2026-05-01T00:00:00Z')"
    )
    conn.execute("INSERT INTO devices VALUES ('dev:p1', 'p1', 'x', 'phone', NULL, NULL, NULL)")
    conn.executemany(
        "INSERT INTO accounts VALUES (?, 'p1', 'x', ?, ?, ?, NULL)",
        [
            (OWN, "dev:p1", "Native Messages", "+19195550101"),
            (LINKED, None, "Native Messages", "+19195550102"),
            (FORM, None, form_app, form_ident),
        ],
    )
    conn.execute("INSERT INTO threads VALUES ('t1', 'p1', 'x', NULL, 'Native Messages', NULL)")
    msgs = [
        ("m:start", OWN, "2026-03-01T12:00:00Z", "start of data", LINKED),
        ("m:end", OWN, "2026-04-30T12:00:00Z", "end of data", LINKED),
        (
            "m:apr5",
            FORM if sender_is_form else OWN,
            "2026-04-05T15:00:00Z",
            "meet at the dock",
            OWN if sender_is_form else FORM,
        ),
    ]
    for mid, sender, ts, body, to in msgs:
        conn.execute(
            "INSERT INTO messages (id, source_id, locator, thread_id, sender_account_id, direction,"
            " ts_utc, body) VALUES (?, 'p1', 'x', 't1', ?, 'unknown', ?, ?)",
            (mid, sender, ts, body),
        )
        conn.execute(
            "INSERT INTO message_recipients (message_id, account_id) VALUES (?, ?)", (mid, to)
        )
    stipulate(conn, OWNER, "Owner", "dev:p1")
    conn.execute("INSERT INTO persons VALUES (?, 'Wye', 'expert:test')", (Y,))
    conn.execute(
        "INSERT INTO identity_links VALUES ('link:y', ?, ?, 'confirmed', 'confirmed', 'test',"
        " 'expert:test', '2026-10-07T00:00:00Z')",
        (LINKED, Y),
    )
    return conn


def absence(conn: sqlite3.Connection):
    return check(conn, "no_contact", person_ids=[OWNER, Y], window=APRIL)


def at_most_zero(conn: sqlite3.Connection):
    return check(
        conn,
        "message_count",
        person_ids=[OWNER, Y],
        device_ids=["dev:p1"],
        expected_count=0,
        count_op="le",
        window=APRIL,
    )


SAME_NUMBER = [
    ("Native Messages", "9195550102"),  # bare, on the phone's messages app
    ("Native Messages", "19195550102"),  # with the 1, no "+"
    ("unknown", "9195550102"),  # the phone's call log
    ("SMS", "+1 (919) 555-0102"),  # spaced and bracketed
]


@pytest.mark.parametrize(("app", "ident"), SAME_NUMBER)
def test_one_number_in_another_spelling_is_the_linked_persons(app: str, ident: str) -> None:
    conn = build(app, ident)
    r = absence(conn)
    assert r.outcome is CheckOutcome.FAIL, r.detail
    assert r.record_ids == ("m:apr5",)
    # shown as such: the line names the spelling read as the same number
    assert "writes the same phone number as an account of person:y" in r.detail
    assert ident.replace(" ", "").replace("(", "").replace(")", "").replace("-", "") in r.detail
    c = at_most_zero(conn)
    assert c.outcome is CheckOutcome.FAIL, c.detail


def test_nothing_in_the_case_changes() -> None:
    conn = build("Native Messages", "9195550102")
    before = conn.execute("SELECT * FROM accounts ORDER BY id").fetchall()
    links = conn.execute("SELECT * FROM identity_links").fetchall()
    absence(conn)
    assert conn.execute("SELECT * FROM accounts ORDER BY id").fetchall() == before
    assert conn.execute("SELECT * FROM identity_links").fetchall() == links


NOT_FOLDED = [
    ("Native Messages", "+449195550102"),  # another country's number, same last ten digits
    ("Native Messages", "5550102"),  # seven digits
    ("Native Messages", "55501"),  # a short code
    ("Native Messages", "29195550102"),  # eleven bare digits not starting with 1
    ("Clubhouse", "9195550102"),  # digits as a chat app's user id
    ("Viber", "+19195550102"),  # the same digits on a chat app, not a phone app
    ("WhatsApp", "19195550102@s.whatsapp.net"),  # a WhatsApp id built on the number
]


@pytest.mark.parametrize(("app", "ident"), NOT_FOLDED)
def test_a_form_that_is_not_the_same_number_beyond_doubt_is_not_folded(
    app: str, ident: str
) -> None:
    acc = Account("x", "p1", None, app, ident, None)
    assert number_of(acc) is None
    r = absence(build(app, ident))
    assert "writes the same phone number" not in r.detail
    assert r.outcome is not CheckOutcome.FAIL


@pytest.mark.parametrize(("app", "ident"), [x for x in NOT_FOLDED if x[1] != "55501"])
def test_absence_and_at_most_hold_open_on_a_form_not_folded(app: str, ident: str) -> None:
    # The row may be contact with Y in a spelling the checks do not read as Y's number: no
    # PASS over it, and the line says why.
    conn = build(app, ident)
    r = absence(conn)
    assert r.outcome is CheckOutcome.INCONCLUSIVE, r.detail
    assert "m:apr5" in r.record_ids
    assert "may write a party's phone number in a form the checks do not read" in r.detail
    c = at_most_zero(conn)
    assert c.outcome is CheckOutcome.INCONCLUSIVE, c.detail


def test_a_short_code_does_not_hold_anything_open() -> None:
    # Five digits are no form of a ten-digit number: the absence passes as before.
    r = absence(build("Native Messages", "55501"))
    assert r.outcome is CheckOutcome.PASS, r.detail


def test_a_one_way_count_keeps_the_hold_whichever_side_sent() -> None:
    conn = build("Native Messages", "5550102")
    r = check(
        conn,
        "message_count",
        person_ids=[OWNER, Y],
        device_ids=["dev:p1"],
        expected_count=0,
        count_op="le",
        sent_by=[Y],
        window=APRIL,
    )
    assert r.outcome is CheckOutcome.INCONCLUSIVE, r.detail


def test_the_owners_number_in_another_spelling_never_turns_a_received_message_into_theirs() -> None:
    # The phone's own number also stored bare as a plain account (v5 a14's own number split
    # across two accounts): folding it into the owner's party must not stop the sender check
    # from failing a message the phone recorded as received from someone else.
    conn = build("Native Messages", "9195550101")
    conn.execute(
        "UPDATE messages SET sender_account_id = ?, direction = 'incoming' WHERE id = 'm:apr5'",
        (LINKED,),
    )
    conn.execute("UPDATE message_recipients SET account_id = ? WHERE message_id = 'm:apr5'", (OWN,))
    conn.execute("DELETE FROM identity_links")  # the sender is tied to no one: the record decides
    r = check(conn, "sender", quoted_text="meet at the dock", person_ids=[OWNER])
    assert r.outcome is CheckOutcome.FAIL, r.detail
    assert "recorded it as received" in r.detail


DECORATED = [
    "tel:+19195550102",
    "‪+1 (919) 555-0102‬",  # direction marks, as phones wrap contact numbers
    "+19195550102;ext=4",
    "9195550102,,1",
    "919/555/0102",
    "sip:+19195550102@carrier.example",
]


@pytest.mark.parametrize("ident", DECORATED)
def test_a_decorated_spelling_never_lets_an_absence_or_at_most_pass(ident: str) -> None:
    # Overseer probe 2026-12-16: these passed over the April 5 row. The fold stays strict; the
    # hold reads any identifier whose digits hold the number.
    conn = build("Native Messages", ident)
    assert absence(conn).outcome is not CheckOutcome.PASS
    assert at_most_zero(conn).outcome is not CheckOutcome.PASS


def test_direction_marks_fold() -> None:
    acc = Account("x", "p1", None, "Native Messages", "‪+1 (919) 555-0102‬", None)
    assert number_of(acc) == "9195550102"


@pytest.mark.parametrize(
    ("app", "ident"),
    [
        ("Email", "kay.2026@example.org"),  # an email with other digits
        ("Clubhouse", "981982138"),  # a user id with other digits
        ("Native Messages", "+19195550199"),  # a different number
    ],
)
def test_other_digits_hold_nothing_open(app: str, ident: str) -> None:
    conn = build(app, ident)
    assert absence(conn).outcome is CheckOutcome.PASS
    assert at_most_zero(conn).outcome is CheckOutcome.PASS
