"""A recipient that writes the sender's phone number in another spelling leaves the row with no
receiver (`_sides`), on any phone: the checks read no two spellings as one number.

Import check 2026-12-16, finding F1: a UFDR import stored an incoming SMS to the phone with its
sender, written without "+1", as the recipient ("+19195550102" -> "9195550102"), so the
phone's own side was missing from the row. Every value here is invented.
"""

import sqlite3
from datetime import datetime as D

import pytest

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
            (OWN, "dev:p1", "+19195550101", None),
            (PLUS, None, "+19195550102", "Ex"),
            (BARE, None, "9195550102", "Ex"),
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
    # The one false pass the trace found: X, tied by a confirmed link to "+19195550102", is
    # claimed to have texted "9195550102". The F1 row read as exactly that.
    conn = build()
    conn.execute("INSERT INTO persons VALUES (?, 'Ex', 'expert:test')", (X,))
    conn.execute(
        "INSERT INTO identity_links VALUES ('link:x', ?, ?, 'confirmed', 'confirmed', 'test',"
        " 'expert:test', '2026-10-07T00:00:00Z')",
        (PLUS, X),
    )
    text = 'On April 5, 2026, X texted 9195550102: "meet at the dock".'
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


# Claude duet review on 96c4722: two different lines, "5512345678" (C's Mexico City line
# written the national way) and "+15512345678" (U's), share their last ten digits. An SMS from
# C to the owner and U must keep U on it; a WhatsApp copy of the words a week later must not
# then decide the time or weekday check alone.
C, U = "person:c", "person:u"
C_NM, C_WA, U_NM, U_WA, MX_OWN = "a:c:nm", "a:c:wa", "a:u:nm", "a:u:wa", "a:mx:own"
MARCH_24 = window(D(2026, 3, 24), D(2026, 3, 25), "on March 24")
FRIDAY = window(D(2026, 4, 3), D(2026, 4, 4), "Friday, April 3")


def two_lines(zone: str | None, *, linked: bool = True) -> sqlite3.Connection:
    conn = connect(":memory:")
    apply_schema(conn)
    conn.execute(
        "INSERT INTO sources VALUES ('p1', 'synthetic', 'full_extraction', 'file_system', 'f',"
        " '0', NULL, NULL, NULL, '2026-05-01T00:00:00Z')"
    )
    conn.execute(
        "INSERT INTO devices VALUES ('dev:p1', 'p1', 'x', 'phone', NULL, NULL, ?)", (zone,)
    )
    conn.executemany(
        "INSERT INTO accounts VALUES (?, 'p1', 'x', ?, ?, ?, NULL)",
        [
            (MX_OWN, "dev:p1", "Native Messages", "+525500000001"),
            (C_NM, None, "Native Messages", "5512345678"),
            (C_WA, None, "WhatsApp", "c_user"),
            (U_NM, None, "Native Messages", "+15512345678"),
            (U_WA, None, "WhatsApp", "u_user"),
        ],
    )
    conn.execute("INSERT INTO threads VALUES ('t:nm', 'p1', 'x', NULL, 'Native Messages', NULL)")
    conn.execute("INSERT INTO threads VALUES ('t:wa', 'p1', 'x', NULL, 'WhatsApp', NULL)")
    msgs = [
        ("m:start", "t:nm", MX_OWN, "2026-03-01T12:00:00Z", "start of data", [C_NM]),
        ("m2", "t:nm", C_NM, "2026-03-24T18:00:00Z", "see you Friday", [MX_OWN, U_NM]),
        ("m1", "t:wa", C_WA, "2026-04-01T18:00:00Z", "see you Friday", [U_WA]),
        ("m:end", "t:nm", MX_OWN, "2026-04-30T12:00:00Z", "end of data", [C_NM]),
    ]
    for mid, thread, sender, ts, body, to in msgs:
        conn.execute(
            "INSERT INTO messages (id, source_id, locator, thread_id, sender_account_id, direction,"
            " ts_utc, body) VALUES (?, 'p1', 'x', ?, ?, 'unknown', ?, ?)",
            (mid, thread, sender, ts, body),
        )
        conn.executemany(
            "INSERT INTO message_recipients (message_id, account_id) VALUES (?, ?)",
            [(mid, t) for t in to],
        )
    stipulate(conn, OWNER, "Owner", "dev:p1")
    if linked:
        for pid, name, accs in ((C, "Cee", (C_NM, C_WA)), (U, "You", (U_NM, U_WA))):
            conn.execute("INSERT INTO persons VALUES (?, ?, 'expert:test')", (pid, name))
            for acc in accs:
                conn.execute(
                    "INSERT INTO identity_links VALUES (?, ?, ?, 'confirmed', 'confirmed',"
                    " 'test', 'expert:test', '2026-10-07T00:00:00Z')",
                    (f"link:{acc}", acc, pid),
                )
    return conn


def _time_and_weekday(conn: sqlite3.Connection, **sides):  # noqa: ANN003, ANN202
    q = {"quoted_text": "see you Friday", **sides}
    return (
        check(conn, "record_time", window=MARCH_24, **q),
        check(conn, "weekday_date", window=FRIDAY, **q),
    )


@pytest.mark.parametrize("zone", ["America/Mexico_City", "America/New_York"])
def test_a_different_persons_line_with_the_same_digits_stays_a_receiver(zone: str) -> None:
    # On 96c4722 U was dropped from m2: the time check FAILED on m1 alone (a false
    # Contradicted) and the weekday check PASSED on it (a false checked Supported).
    t, w = _time_and_weekday(two_lines(zone), person_ids=[C, U])
    assert t.outcome is CheckOutcome.PASS, t.detail
    assert "m2" in t.record_ids
    assert w.outcome is CheckOutcome.INCONCLUSIVE, w.detail


@pytest.mark.parametrize("zone", ["America/Mexico_City", "America/New_York", None])
def test_the_same_digits_not_sure_to_be_one_number_decide_nothing(zone: str | None) -> None:
    # No confirmed fact tells the two lines apart, so either may have received m2: it keeps
    # no receiver, and neither copy decides the checks.
    conn = two_lines(zone, linked=False)
    t, w = _time_and_weekday(conn, account_ids=[C_NM, C_WA, U_NM, U_WA])
    assert t.outcome is not CheckOutcome.FAIL, t.detail
    assert w.outcome is not CheckOutcome.PASS, w.detail


def test_the_f1_row_on_a_north_american_phone_keeps_no_receiver() -> None:
    conn = build()
    conn.execute("UPDATE devices SET timezone = 'America/New_York'")
    r = check(conn, "no_contact", person_ids=[OWNER], account_ids=[PLUS, BARE], window=APRIL)
    assert r.outcome is CheckOutcome.INCONCLUSIVE, r.detail
    assert "m:f1" in r.record_ids


Y_PERSON = "person:y"
Y_LINE, Z_LINE, OWN_BARE = "a:y:line", "a:z:line", "a:own:bare"


def _group(direction: str, with_own_bare: bool) -> sqlite3.Connection:
    """Claude duet on 60b09be, finding 2. Outgoing: the owner's line "+19195550101" texts Y
    (linked "+13125552222"), Z and, when `with_own_bare`, its own line spelled "9195550101",
    as group MMS lists often hold it. Incoming, the mirror: Y texts the owner's line and Y's
    own line spelled "3125552222"."""
    conn = connect(":memory:")
    apply_schema(conn)
    conn.execute(
        "INSERT INTO sources VALUES ('p1', 'synthetic', 'full_extraction', 'file_system', 'f',"
        " '0', NULL, NULL, NULL, '2026-05-01T00:00:00Z')"
    )
    conn.execute(
        "INSERT INTO devices VALUES ('dev:p1', 'p1', 'x', 'phone', NULL, NULL, 'America/New_York')"
    )
    conn.executemany(
        "INSERT INTO accounts VALUES (?, 'p1', 'x', ?, 'Native Messages', ?, NULL)",
        [
            (OWN, "dev:p1", "+19195550101"),
            (Y_LINE, None, "+13125552222"),
            (Z_LINE, None, "+16175550199"),
            (OWN_BARE, None, "9195550101" if direction == "outgoing" else "3125552222"),
        ],
    )
    conn.execute("INSERT INTO threads VALUES ('t1', 'p1', 'x', NULL, 'Native Messages', NULL)")
    if direction == "outgoing":
        sender, to = OWN, [Y_LINE, Z_LINE]
    else:
        sender, to = Y_LINE, [OWN]
    if with_own_bare:
        to.append(OWN_BARE)
    conn.execute(
        "INSERT INTO messages (id, source_id, locator, thread_id, sender_account_id, direction,"
        " ts_utc, body) VALUES ('m:g', 'p1', 'x', 't1', ?, ?, '2026-04-05T15:00:00Z',"
        " 'meet at the dock')",
        (sender, direction),
    )
    conn.executemany(
        "INSERT INTO message_recipients (message_id, account_id) VALUES ('m:g', ?)",
        [(a,) for a in to],
    )
    stipulate(conn, OWNER, "Owner", "dev:p1")
    conn.execute("INSERT INTO persons VALUES (?, 'Why', 'expert:test')", (Y_PERSON,))
    conn.execute(
        "INSERT INTO identity_links VALUES ('link:y', ?, ?, 'confirmed', 'confirmed', 'test',"
        " 'expert:test', '2026-10-07T00:00:00Z')",
        (Y_LINE, Y_PERSON),
    )
    return conn


def _group_checks(conn: sqlite3.Connection, direction: str) -> dict[str, CheckOutcome]:
    both = {"person_ids": [OWNER, Y_PERSON], "window": APRIL}
    by = OWNER if direction == "outgoing" else Y_PERSON
    count = {"device_ids": ["dev:p1"], "sent_by": [by], **both}
    return {
        "absence": check(conn, "no_contact", **both).outcome,
        "at least 1": check(
            conn, "message_count", expected_count=1, count_op="ge", **count
        ).outcome,
        "exactly 1": check(conn, "message_count", expected_count=1, count_op="eq", **count).outcome,
        "time": check(
            conn,
            "record_time",
            quoted_text="meet at the dock",
            person_ids=[OWNER, Y_PERSON],
            window=APRIL_5,
        ).outcome,
    }


@pytest.mark.parametrize("direction", ["outgoing", "incoming"])
def test_a_group_row_that_names_the_senders_line_twice_decides_nothing(direction: str) -> None:
    # Named limit (changelog Open; overseer ruling 2026-12-21 19:10Z): a row that names one
    # line twice lost a side in the import, so it decides nothing, its exact recipients
    # included. Without the doubled spelling the same row decides, as on main.
    plain = _group_checks(_group(direction, with_own_bare=False), direction)
    assert plain == {
        "absence": CheckOutcome.FAIL,
        "at least 1": CheckOutcome.PASS,
        "exactly 1": CheckOutcome.PASS,
        "time": CheckOutcome.PASS,
    }, plain
    doubled = _group_checks(_group(direction, with_own_bare=True), direction)
    assert set(doubled.values()) == {CheckOutcome.INCONCLUSIVE}, doubled
