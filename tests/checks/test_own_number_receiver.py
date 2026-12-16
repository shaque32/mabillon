"""A recipient that writes the sender's own phone number is no receiver (`_receivers`).

Import check 2026-12-16, finding F1: a UFDR import stored an incoming SMS to the phone with its
sender, written without "+1", as the recipient ("+15550000002" -> "5550000002"), so the
phone's own side was missing from the row. Every value here is invented.
"""

import sqlite3
from datetime import datetime as D

from core.audit.assumptions import instantiate
from core.audit.checks import run_checks
from core.audit.rules import decide_verdict
from core.contracts import CheckOutcome, Claim, ClaimStatus, ClaimType, Verdict
from core.db import apply_schema, connect
from core.pipeline import load_stipulations
from tests.checks.helpers import check, stipulate, window

OWNER, X = "person:owner", "person:x"
APRIL = window(D(2026, 4, 1), D(2026, 4, 10), "April 1 to 9")
APRIL_5 = window(D(2026, 4, 5), D(2026, 4, 6), "on April 5")
OWN, PLUS, BARE = "a:own", "a:x:plus", "a:x:bare"


def build(bad_copy_only: bool = True) -> sqlite3.Connection:
    """One phone. X texts the owner on April 5; the import wrote that message's recipient as
    X's own number without "+1" (the F1 row). With `bad_copy_only` False the true copy of the
    same message is there too, as on the a13 phone."""
    conn = connect(":memory:")
    apply_schema(conn)
    conn.execute(
        "INSERT INTO sources VALUES ('p1', 'synthetic', 'full_extraction', 'file_system', 'f',"
        " '0', NULL, NULL, NULL, '2026-05-01T00:00:00Z')"
    )
    conn.execute("INSERT INTO devices VALUES ('dev:p1', 'p1', 'x', 'phone', NULL, NULL, NULL)")
    conn.executemany(
        "INSERT INTO accounts VALUES (?, 'p1', 'x', ?, 'Native Messages', ?, ?)",
        [
            (OWN, "dev:p1", "+15550000001", None),
            (PLUS, None, "+15550000002", "Ex"),
            (BARE, None, "5550000002", "Ex"),
        ],
    )
    conn.execute("INSERT INTO threads VALUES ('t1', 'p1', 'x', NULL, 'Native Messages', NULL)")
    msgs = [
        ("m:start", OWN, "2026-03-01T12:00:00Z", "start of data", PLUS),
        ("m:f1", PLUS, "2026-04-05T15:00:00Z", "meet at the dock", BARE),
        ("m:later", OWN, "2026-04-20T15:00:00Z", "meet at the dock", PLUS),
        ("m:end", OWN, "2026-04-30T12:00:00Z", "end of data", PLUS),
    ]
    if not bad_copy_only:
        msgs.append(("m:true", PLUS, "2026-04-05T15:00:00Z", "meet at the dock", OWN))
    for mid, sender, ts, body, to in msgs:
        conn.execute(
            "INSERT INTO messages (id, source_id, locator, thread_id, sender_account_id, direction,"
            " ts_utc, body) VALUES (?, 'p1', 'x', 't1', ?, 'incoming', ?, ?)",
            (mid, sender, ts, body),
        )
        conn.execute(
            "INSERT INTO message_recipients (message_id, account_id) VALUES (?, ?)", (mid, to)
        )
    stipulate(conn, OWNER, "Owner", "dev:p1")
    return conn


def test_absence_holds_open_on_a_row_whose_receiver_is_the_senders_own_number() -> None:
    # Before: the row read as X to X, not contact with the owner, so absence PASSED although
    # X texted the owner on April 5.
    r = check(build(), "no_contact", person_ids=[OWNER], account_ids=[PLUS, BARE], window=APRIL)
    assert r.outcome is CheckOutcome.INCONCLUSIVE, r.detail
    assert "m:f1" in r.record_ids


def test_absence_still_fails_on_the_true_copy() -> None:
    r = check(
        build(bad_copy_only=False),
        "no_contact",
        person_ids=[OWNER],
        account_ids=[PLUS],
        window=APRIL,
    )
    assert r.outcome is CheckOutcome.FAIL
    assert "m:true" in r.record_ids


def test_time_check_cannot_fail_on_such_a_row() -> None:
    # The only copy inside the window is the F1 row; another copy with the words sits outside
    # it. Before, the F1 row dropped out (no owner on it) and the time check FAILED.
    r = check(
        build(),
        "record_time",
        quoted_text="meet at the dock",
        person_ids=[OWNER],
        account_ids=[PLUS],
        window=APRIL_5,
    )
    assert r.outcome is CheckOutcome.INCONCLUSIVE, r.detail
    assert "m:f1" in r.record_ids


def test_count_holds_exactly_open_on_such_a_row() -> None:
    r = check(
        build(),
        "message_count",
        person_ids=[OWNER],
        account_ids=[PLUS],
        device_ids=["dev:p1"],
        expected_count=0,
        count_op="eq",
        window=APRIL_5,
    )
    assert r.outcome is not CheckOutcome.PASS, r.detail


def test_a_person_tied_to_the_plus_one_form_texting_the_bare_form_stays_unproven() -> None:
    # The one false pass the trace found: X, tied by a confirmed link to "+15550000002", is
    # claimed to have texted "5550000002". The F1 row read as exactly that.
    conn = build()
    conn.execute("INSERT INTO persons VALUES (?, 'Ex', 'expert:test')", (X,))
    conn.execute(
        "INSERT INTO identity_links VALUES ('link:x', ?, ?, 'confirmed', 'confirmed', 'test',"
        " 'expert:test', '2026-10-07T00:00:00Z')",
        (PLUS, X),
    )
    text = 'On April 5, 2026, X texted 5550000002: "meet at the dock".'
    a = instantiate(
        "C1",
        "record_time",
        {
            "quoted_text": "meet at the dock",
            "person_ids": [X],
            "account_ids": [BARE],
            "window": APRIL_5,
        },
    )
    checks = run_checks(a, conn)
    assert [r.outcome for r in checks] == [CheckOutcome.INCONCLUSIVE], checks[0].detail
    claim = Claim(
        id="C1",
        paragraph_id="p",
        text=text,
        claim_type=ClaimType.COMMUNICATION,
        status=ClaimStatus.ACCEPTED,
    )
    v = decide_verdict(claim, [a], [], checks, load_stipulations(conn), "run")
    assert v.verdict is Verdict.UNPROVEN, v.reasons


def test_the_same_account_on_both_sides_is_left_as_written() -> None:
    # A note to self (one account as sender and receiver) is not the F1 shape: it stays a
    # complete row between X and X, and no pair of two sides holds it.
    conn = build()
    conn.execute("UPDATE message_recipients SET account_id = ? WHERE message_id = 'm:f1'", (PLUS,))
    r = check(conn, "no_contact", person_ids=[OWNER], account_ids=[PLUS], window=APRIL)
    assert r.outcome is CheckOutcome.PASS, r.detail
