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
def test_a_group_row_keeps_the_recipients_that_are_not_the_senders_line(direction: str) -> None:
    # Only the recipient that may be the sender's line is set aside; the sender and the other
    # recipients read as on main (validation overseer on 43fa6ee; Claude duet on 60b09be,
    # finding 2). So the row decides what the row without that recipient decides.
    plain = _group_checks(_group(direction, with_own_bare=False), direction)
    assert plain == {
        "absence": CheckOutcome.FAIL,
        "at least 1": CheckOutcome.PASS,
        "exactly 1": CheckOutcome.PASS,
        "time": CheckOutcome.PASS,
    }, plain
    assert _group_checks(_group(direction, with_own_bare=True), direction) == plain


# Claude duet on eddd24f: two neighbouring numbers with another country's code than 1 share a
# ten-digit run across the code ("+447700900100" and "+447700900101" both hold "4477009001").
# They are two lines: a row between them reads as on main.
INTL_OWN, INTL_THEM = "a:intl:own", "a:intl:them"
NEIGHBOURS = [
    ("+447700900100", "+447700900101", "Europe/London"),
    ("+447700900100", "+447700900101", None),
    ("+4915123456700", "+4915123456789", "Europe/Berlin"),
    ("+4915123456700", "+4915123456789", None),
    # written with spaces or dashes, and short numbers (Claude duet on a56885a)
    ("+43 1 234567", "+43 1 234568", "Europe/Vienna"),
    ("+431234567", "+431234568", "Europe/Vienna"),
    ("8345 4182", "8345 4181", "Asia/Singapore"),
    ("8345-4182", "8345-4181", None),
    ("030 1234567", "030 1234568", "Europe/Berlin"),
    ("06 1234 5678", "06 1234 5679", "Europe/Rome"),
    ("0412 345 678", "0412 345 679", "Australia/Sydney"),
    ("44 7700 900100", "44 7700 900101", "Europe/London"),
    ("69 516 81 536", "69 516 81 531", "Europe/Berlin"),
    ("(030) 1234567", "(030) 1234568", "Europe/Berlin"),
    ("+43 (1) 234567", "+43 (1) 234568", None),
    ("(02) 9374 4000", "(02) 9374 4001", "Australia/Sydney"),
    # more digits in a group of their own, and every other way to write one (duet on 8810dd9a)
    ("+44 7700 900300 2", "+44 7700 900301 2", "Europe/London"),
    ("+447700900300", "0044 7700 900301 2", None),
    ("+493012345678", "0049 30 12345679 5", "Europe/Berlin"),
    ("0151 23 45 67 89", "0151 23 45 67 80", "Europe/Berlin"),
    ("+49 151 23 45 67 89", "+49 151 23 45 67 80", None),
    ("+52 55 1234 5678", "+52 55 1234 5679", "America/Mexico_City"),
    ("+91 98765-43210", "+91 98765-43211", "Asia/Kolkata"),
    ("010 1234 5678", "010 1234 5679", "Asia/Shanghai"),
    ("+86.10.1234.5678", "+86.10.1234.5679", None),
    ("+86 138 1234 5678", "+86 138 1234 5679", "Asia/Shanghai"),
    ("06 12 34 56 78", "06 12 34 56 79", "Europe/Paris"),
    ("tel:+33612345678", "tel:+33612345679", "Europe/Paris"),
    ("+33612345678;ext=4", "+33612345679;ext=4", None),
    ("+447700900100p4", "+447700900101p4", "Europe/London"),
    ("447700900100@s.whatsapp.net", "447700900101@s.whatsapp.net", None),
    ("+19195550102", "011 1 919-555-0103 7", "America/New_York"),
    ("555-0102", "555-0103", "America/New_York"),
    # an extension after a longer national number (Claude duet on de4dc111)
    ("07700 900300 2", "07700 900301 2", "Europe/London"),
    ("+49 151 23456700 2", "+49 151 23456701 2", "Europe/Berlin"),
    ("+447700900300 2", "+447700 900301 2", "Europe/London"),
    ("+39 06 1234 5678 2", "+39 06 1234 5679 2", "Europe/Rome"),
    # four digits after eleven may be the number's own (neighbour numbers probe)
    ("+20513493-044-9538", "+20513493-044-9838", None),
    ("24751247.315.6433", "24751247.315.6423", None),
    # the country code in one group with what follows it (neighbour numbers probe)
    ("+9979226 688 1016", "+9979226 688 1216", None),
]


# Lines abroad and spellings of them with an extension in a group of its own, whose national
# number is not ten digits, starts with a trunk "0" or shares a group with the country code
# (Claude duet on de4dc111: thirteen of these; the rest are the same rule's other shapes)
EXTENDED = [
    ("+447700900300", "07700 900300 2", "Europe/London"),
    ("+447700900300", "07700900300 23", "Europe/London"),
    ("+447700900300", "+447700900300 2", "Europe/London"),
    ("+447700900300", "+447700 900300 2", "Europe/London"),
    ("+447700900300", "+44 (0)7700 900300 2", "Europe/London"),
    ("+442079460018", "020 7946 0018 2", "Europe/London"),
    ("+442079460018", "+4420 7946 0018 2", "Europe/London"),
    ("+493012345678", "030 12345678 5", "Europe/Berlin"),
    ("+4915123456700", "+49 151 23456700 2", "Europe/Berlin"),
    ("+4915123456700", "0049 151 2345 6700 2", "Europe/Berlin"),
    ("+4915123456700", "0151 23456700 2", "Europe/Berlin"),
    ("+919876543210", "098765 43210 2", "Asia/Kolkata"),
    ("+861012345678", "010 1234 5678 2", "Asia/Shanghai"),
    ("+8613800138000", "+86 138 0013 8000 2", "Asia/Shanghai"),
    ("+390612345678", "+39 06 1234 5678 2", "Europe/Rome"),
    ("+390612345678", "0039 06 1234 5678 2", "Europe/Rome"),
    ("+390612345678", "+3906 1234 5678 2", "Europe/Rome"),
]


def _neighbours(kind: str, direction: str, own: str, them: str, zone: str | None):
    conn = connect(":memory:")
    apply_schema(conn)
    conn.execute(
        "INSERT INTO sources VALUES ('p1', 'synthetic', 'full_extraction', 'file_system', 'f',"
        " '0', NULL, NULL, NULL, '2026-05-01T00:00:00Z')"
    )
    conn.execute("INSERT INTO devices VALUES ('d1', 'p1', 'x', 'phone', NULL, NULL, ?)", (zone,))
    conn.executemany(
        "INSERT INTO accounts VALUES (?, 'p1', 'x', ?, 'Native Messages', ?, NULL)",
        [(INTL_OWN, "d1", own), (INTL_THEM, None, them)],
    )
    f, t = (INTL_OWN, INTL_THEM) if direction == "outgoing" else (INTL_THEM, INTL_OWN)
    if kind == "message":
        conn.execute("INSERT INTO threads VALUES ('t1', 'p1', 'x', NULL, 'Native Messages', NULL)")
        conn.execute(
            "INSERT INTO messages (id, source_id, locator, thread_id, sender_account_id,"
            " direction, ts_utc, body) VALUES ('m:n', 'p1', 'x', 't1', ?, ?,"
            " '2026-04-05T12:00:00Z', 'meet at the dock')",
            (f, direction),
        )
        conn.execute(
            "INSERT INTO message_recipients (message_id, account_id) VALUES ('m:n', ?)", (t,)
        )
    else:
        conn.execute(
            "INSERT INTO calls (id, source_id, locator, device_id, app, from_account_id,"
            " to_account_id, direction, ts_utc, duration_s) VALUES ('c:n', 'p1', 'x', 'd1',"
            " 'Phone', ?, ?, ?, '2026-04-05T12:00:00Z', 250)",
            (f, t, direction),
        )
    stipulate(conn, OWNER, "Owner", "d1")
    return conn


def _neighbour_checks(conn: sqlite3.Connection, kind: str, zone: str | None, shape: str):  # noqa: ANN202
    april = window(D(2026, 4, 1), D(2026, 4, 10), "April 1 to 9", tz=zone or "UTC")
    day = window(D(2026, 4, 5), D(2026, 4, 6), "on April 5", tz=zone or "UTC")
    channels = ["call"] if kind == "call" else []
    got = {}
    if shape == "two parties":
        sides = {"person_ids": [OWNER], "account_ids": [INTL_THEM]}
        got["absence"] = check(conn, "no_contact", channels=channels, window=april, **sides)
        for name, op in (("at least 1", "ge"), ("exactly 1", "eq")):
            got[name] = check(
                conn, "message_count", expected_count=1, count_op=op, channels=channels,
                device_ids=["d1"], window=april, **sides,
            )  # fmt: skip
        if kind == "call":
            got["caller"] = check(
                conn, "caller", channels=["call"], sent_by=[OWNER], device_ids=["d1"],
                window=april, **sides,
            )  # fmt: skip
    else:
        sides = {"account_ids": [INTL_THEM]}
    if kind == "message":
        got["time"] = check(
            conn, "record_time", quoted_text="meet at the dock", window=day, device_ids=["d1"],
            **sides,
        )  # fmt: skip
    else:
        got["time"] = check(
            conn, "record_time", duration_s=(200, 300), channels=["call"], window=day,
            device_ids=["d1"], **sides,
        )  # fmt: skip
    return got


@pytest.mark.parametrize(("own", "them", "zone"), NEIGHBOURS)
@pytest.mark.parametrize("direction", ["outgoing", "incoming"])
@pytest.mark.parametrize("kind", ["message", "call"])
@pytest.mark.parametrize("shape", ["two parties", "number and phone"])
def test_neighbouring_numbers_abroad_are_two_lines(
    kind: str, direction: str, own: str, them: str, zone: str | None, shape: str
) -> None:
    got = _neighbour_checks(_neighbours(kind, direction, own, them, zone), kind, zone, shape)
    want = {
        "absence": "fail",
        "at least 1": "pass",
        "exactly 1": "pass",
        "caller": "pass" if direction == "outgoing" else "fail",
        "time": "pass",
    }
    want = {k: v for k, v in want.items() if k in got}
    assert {k: r.outcome.value for k, r in got.items()} == want, {
        k: r.detail for k, r in got.items()
    }


@pytest.mark.parametrize(("line", "spelling", "zone"), EXTENDED)
@pytest.mark.parametrize("direction", ["outgoing", "incoming"])
@pytest.mark.parametrize("kind", ["message", "call"])
@pytest.mark.parametrize("shape", ["two parties", "number and phone"])
@pytest.mark.parametrize("line_is_own", [True, False])
def test_a_line_abroad_and_its_spelling_with_an_extension_decide_nothing(
    kind: str, direction: str, line: str, spelling: str, zone: str, shape: str, line_is_own: bool
) -> None:
    own, them = (line, spelling) if line_is_own else (spelling, line)
    got = _neighbour_checks(_neighbours(kind, direction, own, them, zone), kind, zone, shape)
    assert {r.outcome for r in got.values()} == {CheckOutcome.INCONCLUSIVE}, {
        k: (r.outcome, r.detail) for k, r in got.items()
    }


@pytest.mark.parametrize(("line", "spelling", "zone"), EXTENDED)
@pytest.mark.parametrize("sender_first", [True, False])
def test_the_other_sides_line_abroad_and_its_spelling_decide_no_call(
    line: str, spelling: str, zone: str, sender_first: bool
) -> None:
    # Claude duet on de4dc111: a call from P's account to P's number with an extension passed
    # "no contact with P" and "at most 0 calls"
    conn = _neighbours("call", "incoming", "+12125550101", line, zone)
    conn.execute(
        "INSERT INTO accounts VALUES ('a:intl:twice', 'p1', 'x', NULL, 'Native Messages', ?, NULL)",
        (spelling,),
    )
    pair = (INTL_THEM, "a:intl:twice") if sender_first else ("a:intl:twice", INTL_THEM)
    conn.execute("UPDATE calls SET from_account_id = ?, to_account_id = ?", pair)
    april = window(D(2026, 4, 1), D(2026, 4, 10), "April 1 to 9", tz=zone)
    sides = {"person_ids": [OWNER], "account_ids": [INTL_THEM], "window": april}
    got = [
        check(conn, "no_contact", **sides),
        check(conn, "no_contact", channels=["call"], **sides),
    ]
    got += [
        check(conn, "message_count", expected_count=0, count_op=op, channels=["call"],
              device_ids=["d1"], **sides)
        for op in ("le", "eq")
    ]  # fmt: skip
    assert {r.outcome for r in got} == {CheckOutcome.INCONCLUSIVE}, [r.detail for r in got]


def test_a_line_abroad_is_read_by_its_national_number() -> None:
    from core.audit.checks._common import Account, CaseData, may_be_same_line

    def acc(i: str, ident: str) -> Account:
        return Account(i, "p1", None, "Native Messages", ident, None)

    data = CaseData(_neighbours("message", "outgoing", "+447700900100", "+447700900101", None))
    same = [
        ("+447700900100", "07700900100"),
        ("+447700900100", "0044 7700 900100"),
        ("+447700900100", "447700900100@s.whatsapp.net"),
        ("+447700900100", "447700900100"),
        ("+449195550101", "+19195550101"),
        ("+19195550101", "tel:+19195550101"),
        ("+19195550101", "+19195550101;ext=4"),
        ("+19195550101", "9195550101p4"),
        ("+19195550101", "19195550101@s.whatsapp.net"),
        ("+861012345678", "010 1234 5678"),
        ("+861012345678", "01012345678"),
        ("+6591234567", "+6591234567;ext=4"),
        ("+19195550101", "919 555 0101 4"),
        ("+19195550101", "1-919-555-0101-4"),
        # more in a group of its own, abroad too (Claude duet on 8810dd9a)
        ("+447700900100", "+44 7700 900100 2"),
        ("+447700900100", "+44 7700 900100 (2)"),
        ("+493012345678", "0049 30 12345678 5"),
        ("+390612345678", "06 1234 5678"),
        ("+390612345678", "06 1234 5678 2"),
        ("+6591234567", "+6591234567 (2)"),
        *((line, spelling) for line, spelling, _ in EXTENDED),
    ]
    apart = [
        ("+447700900100", "+447700900101"),
        ("+447700900100", "447700900101@s.whatsapp.net"),
        ("447700900100", "447700900101"),
        ("+4915123456700", "+4915123456789"),
        ("+447700900100", "+19195550101"),
        ("+43 1 234567", "+43 1 234568"),
        ("0151 23 45 67 89", "0151 23 45 67 80"),
        ("+44 7700 900300 2", "+44 7700 900301 2"),
        ("07700 900300 2", "07700 900301 2"),
        ("+49 151 23456700 2", "+49 151 23456701 2"),
        ("+447700900300 2", "+447700 900301 2"),
        # named limit (changelog Open): a national spelling that shares fewer than ten digits
        ("+61412345678", "0412 345 678"),
        ("+6591234567", "9123 4567"),
    ]
    for want, pairs in ((True, same), (False, apart)):
        for a, b in pairs:
            data.__dict__.pop("_line_numbers", None)
            got = may_be_same_line(data, acc("a:1", a), acc("a:2", b))
            assert got is want, (a, b)


@pytest.mark.parametrize(
    ("party", "held", "apart"),
    [
        ("+447700900101", ["07700900101", "447700900101", "00447700900101"], ["+447700900100"]),
        ("+4915112345679", ["015112345679", "004915112345679"], ["+4915112345678"]),
        ("83454181", ["+83454181"], ["83454182"]),
        ("+997362208", ["997362208"], ["+997362204"]),
        ("+43 1 234567", ["01 234567", "+431234567"], ["+43 1 234568"]),
        ("8345 4182", ["+65 8345 4182", "83454182"], ["8345 4181"]),
        ("(030) 1234567", ["+49 30 1234567", "0301234567"], ["(030) 1234568"]),
        # a North American number with more after it, in groups, keeps every reading
        ("919 555 0102 4", ["+19195550102", "555-0102"], ["+19195550103"]),
        ("+19195550102", ["919 555 0102 4", "(919) 555-0102 4", "1-919-555-0102-4"], []),
        ("555-0102 4", ["+19195550102", "5550102"], ["+19195550103"]),
        # and so does one behind an international prefix (validation overseer on 8810dd9a)
        ("011 1 919-555-0102 7", ["+19195550102", "9195550102", "5550102"], ["+19195550103"]),
        ("011 1 (919) 555 0102 7", ["+19195550102", "5550102"], ["+19195550103"]),
        ("011 1 91955501027", ["+19195550102", "5550102"], ["+19195550103"]),
        ("1 91955501027", ["+19195550102", "5550102"], ["+19195550103"]),
        ("+191955501021", ["191955501021"], ["+191955501022"]),
        ("0011 44 7700 900101", ["+447700900101", "07700900101"], ["+447700900100"]),
        ("555-0102 2125550188", ["+19195550102", "+12125550188"], ["+19195550103"]),
    ],
)
def test_the_hold_reads_a_neighbour_as_another_number(
    party: str, held: list[str], apart: list[str]
) -> None:
    # The loose hold (`other_forms`) still holds another spelling of a party's number, and no
    # longer a neighbour that shares a run across the country code or a seven-digit run
    # (validation overseer, neighbour numbers probe on eddd24f).
    from core.audit.checks._common import CaseData, key, other_forms

    conn = connect(":memory:")
    apply_schema(conn)
    conn.execute(
        "INSERT INTO sources VALUES ('p1', 'synthetic', 'full_extraction', 'file_system', 'f',"
        " '0', NULL, NULL, NULL, '2026-05-01T00:00:00Z')"
    )
    ids = [party, *held, *apart]
    conn.executemany(
        "INSERT INTO accounts VALUES (?, 'p1', 'x', NULL, 'Native Messages', ?, NULL)",
        [(f"a:{i}", ident) for i, ident in enumerate(ids)],
    )
    forms = other_forms(CaseData(conn), {key("Native Messages", party)})
    got = {ident for i, ident in enumerate(ids) if f"a:{i}" in forms}
    assert got == set(held), got


@pytest.mark.parametrize("direction", ["outgoing", "incoming", "missed"])
def test_a_call_between_a_line_abroad_and_its_spaced_spelling_holds(direction: str) -> None:
    # Claude duet on a56885a: "010 1234 5678" is the phone's own line "+861012345678" written
    # nationally with spaces, so the row names one line twice and decides nothing (on main the
    # caller and absence FAIL and "exactly 1" PASSES over it)
    conn = _neighbours("call", direction, "+861012345678", "010 1234 5678", "Asia/Shanghai")
    april = window(D(2026, 4, 1), D(2026, 4, 10), "April 1 to 9", tz="Asia/Shanghai")
    sides = {"person_ids": [OWNER], "account_ids": [INTL_THEM], "window": april}
    got = {
        "absence": check(conn, "no_contact", channels=["call"], **sides),
        "exactly 1": check(
            conn,
            "message_count",
            expected_count=1,
            count_op="eq",
            channels=["call"],
            device_ids=["d1"],
            **sides,
        ),  # fmt: skip
        "caller": check(
            conn, "caller", channels=["call"], sent_by=[OWNER], device_ids=["d1"], **sides
        ),
    }
    assert {k: r.outcome for k, r in got.items()} == dict.fromkeys(
        got, CheckOutcome.INCONCLUSIVE
    ), {k: r.detail for k, r in got.items()}
