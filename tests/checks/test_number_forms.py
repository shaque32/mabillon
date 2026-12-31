"""A party's number in another spelling or form holds a check open (`other_form_rows`,
`form_accounts`); no two spellings are ever read as one party's (#323 dropped the fold for v6).

A person tied to "+19195550102" by a confirmed link must not be found absent over the rows a
LEAPP or UFDR import wrote under "9195550102" (v5 a14: 9 rows bare beside 173 with "+1" on one
number), and those rows never decide anything as the person's either. Every value is invented.
"""

import sqlite3
from datetime import datetime as D

import pytest

from core.audit.checks._common import Account, number_of
from core.contracts import CheckOutcome
from core.db import apply_schema, connect
from tests.checks.helpers import check, someone_elses, stipulate, window

OWNER, Y = "person:owner", "person:y"
APRIL = window(D(2026, 4, 1), D(2026, 4, 10), "April 1 to 9")
OWN, LINKED, FORM = "a:own", "a:y", "a:form"


def build(form_app: str, form_ident: str, *, sender_is_form: bool = True) -> sqlite3.Connection:
    """One phone set to New York time, its owner stipulated. Y is tied by a confirmed link to
    "+19195550102" on Native Messages. On April 5 the phone holds one message between the
    owner and another account, `form_ident` on `form_app`, and nothing with Y's linked
    account."""
    conn = connect(":memory:")
    apply_schema(conn)
    conn.execute(
        "INSERT INTO sources VALUES ('p1', 'synthetic', 'full_extraction', 'file_system', 'f',"
        " '0', NULL, NULL, NULL, '2026-05-01T00:00:00Z')"
    )
    # a phone set to a North American zone: only there is a number written without "+1" read
    # as a +1 number (Claude duet on d7e8fbc)
    conn.execute(
        "INSERT INTO devices VALUES ('dev:p1', 'p1', 'x', 'phone', NULL, NULL, 'America/New_York')"
    )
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
def test_one_number_in_another_spelling_holds_open(app: str, ident: str) -> None:
    # held, not read as Y's: neither a FAIL on it nor a PASS over it, and the line says why
    conn = build(app, ident)
    r = absence(conn)
    assert r.outcome is CheckOutcome.INCONCLUSIVE, r.detail
    assert "m:apr5" in r.record_ids
    assert "writes the same phone number" not in r.detail
    assert "may write a party's phone number" in r.detail
    c = at_most_zero(conn)
    assert c.outcome is CheckOutcome.INCONCLUSIVE, c.detail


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
def test_a_form_that_is_no_north_american_number_never_fails(app: str, ident: str) -> None:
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
    r = absence(someone_elses(build("Native Messages", "55501"), FORM))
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
    # across two accounts): holding that spelling must not stop the sender check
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
    # Overseer probe 2026-12-16: these passed over the April 5 row. The
    # hold reads any identifier whose digits hold the number.
    conn = build("Native Messages", ident)
    assert absence(conn).outcome is not CheckOutcome.PASS
    assert at_most_zero(conn).outcome is not CheckOutcome.PASS


def test_direction_marks_read_as_the_number() -> None:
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
    conn = someone_elses(build(app, ident), FORM)
    assert absence(conn).outcome is CheckOutcome.PASS
    assert at_most_zero(conn).outcome is CheckOutcome.PASS


# ---------------------------------------------------------------- Claude review on #323


def test_a_counted_row_that_also_names_an_unfolded_form_is_counted_once() -> None:
    # A message from Y to the owner that also lists a seven-digit account: counted, never also
    # held, so "at most 0" still fails on it.
    conn = build("Native Messages", "5550102")
    conn.execute("UPDATE messages SET sender_account_id = ? WHERE id = 'm:apr5'", (LINKED,))
    conn.execute(
        "INSERT INTO message_recipients (message_id, account_id) VALUES ('m:apr5', ?)", (FORM,)
    )
    r = at_most_zero(conn)
    assert r.outcome is CheckOutcome.FAIL, r.detail


@pytest.mark.parametrize("direction", ["incoming", "outgoing"])
def test_a_message_from_the_owners_number_spelled_another_way_is_open(direction: str) -> None:
    # v5 a14: the phone's own number is a device account on the call log and a plain account
    # on its messages app. A message from that spelling is not shown to be the owner's, either
    # way it was logged (Claude duet review on e4cd532: a phone's own line is never folded).
    outcome = "inconclusive"
    conn = build("Native Messages", "9195550101")
    conn.execute(
        "UPDATE messages SET direction = ? WHERE id = 'm:apr5'",
        (direction,),
    )
    r = check(conn, "sender", quoted_text="meet at the dock", person_ids=[OWNER])
    assert r.outcome.value == outcome, r.detail


def _add(conn: sqlite3.Connection, mid: str, sender: str, ts: str, body: str) -> None:
    conn.execute(
        "INSERT INTO messages (id, source_id, locator, thread_id, sender_account_id, direction,"
        " ts_utc, body) VALUES (?, 'p1', 'x', 't1', ?, 'unknown', ?, ?)",
        (mid, sender, ts, body),
    )
    conn.execute(
        "INSERT INTO message_recipients (message_id, account_id) VALUES (?, ?)", (mid, OWN)
    )


def test_time_does_not_fail_when_the_copy_in_the_window_is_on_another_spelling() -> None:
    # The copy inside the window is on a seven-digit account; a copy on Y's own account is
    # outside it. Without the hold the outside copy alone made the time check FAIL.
    conn = build("Native Messages", "5550102")
    _add(conn, "m:outside", LINKED, "2026-04-20T15:00:00Z", "meet at the dock")
    r = check(
        conn,
        "record_time",
        quoted_text="meet at the dock",
        person_ids=[OWNER, Y],
        window=window(D(2026, 4, 5), D(2026, 4, 6), "on April 5"),
    )
    assert r.outcome is CheckOutcome.INCONCLUSIVE, r.detail
    assert "m:apr5" in r.record_ids


def test_weekday_does_not_pass_beside_a_copy_on_another_spelling() -> None:
    conn = build("Native Messages", "5550102")
    # Wednesday April 1: "friday" is April 3; the seven-digit copy, a week later, reads April 10
    _add(conn, "m:wed", LINKED, "2026-04-01T15:00:00Z", "see you on friday")
    _add(conn, "m:wed2", FORM, "2026-04-08T15:00:00Z", "see you on friday")
    friday = window(D(2026, 4, 3), D(2026, 4, 4), "Friday, April 3")
    r = check(conn, "weekday_date", quoted_text="see you on friday", person_ids=[Y], window=friday)
    assert r.outcome is CheckOutcome.INCONCLUSIVE, r.detail
    conn.execute("DELETE FROM message_recipients WHERE message_id = 'm:wed2'")
    conn.execute("DELETE FROM messages WHERE id = 'm:wed2'")
    r = check(conn, "weekday_date", quoted_text="see you on friday", person_ids=[Y], window=friday)
    assert r.outcome is CheckOutcome.PASS, r.detail


def test_a_spelling_confirmed_as_another_persons_is_held() -> None:
    # Z is confirmed on "9195550102"; Y on "+19195550102". An absence between Y and the owner
    # neither fails on Z's message nor passes over it.
    conn = build("Native Messages", "9195550102")
    conn.execute("INSERT INTO persons VALUES ('person:z', 'Zed', 'expert:test')")
    conn.execute(
        "INSERT INTO identity_links VALUES ('link:z', ?, 'person:z', 'confirmed', 'confirmed',"
        " 'test', 'expert:test', '2026-10-07T00:00:00Z')",
        (FORM,),
    )
    r = absence(conn)
    assert r.outcome is CheckOutcome.INCONCLUSIVE, r.detail
    s = check(conn, "sender", quoted_text="meet at the dock", person_ids=[Y])
    assert s.outcome is not CheckOutcome.PASS, s.detail


# ---------------------------------------------------------------- overseer re-probe on 4edaf24

FULL_WIDTH = "＋１９１９５５５０１０２"  # +19195550102


def test_a_full_width_number_reads_as_the_same_number() -> None:
    # Overseer re-probe 2026-12-16: the number in full-width digits passed over the row.
    acc = Account("x", "p1", None, "Native Messages", FULL_WIDTH, None)
    assert number_of(acc) == "9195550102"
    conn = build("Native Messages", FULL_WIDTH)
    assert absence(conn).outcome is not CheckOutcome.PASS
    assert at_most_zero(conn).outcome is not CheckOutcome.PASS


def test_a_full_width_different_number_holds_nothing_open() -> None:
    other = FULL_WIDTH[:-2] + "９９"  # +19195550199: NFKC-equal form, another number
    conn = someone_elses(build("Native Messages", other), FORM)
    assert absence(conn).outcome is CheckOutcome.PASS
    assert at_most_zero(conn).outcome is CheckOutcome.PASS


def test_digits_in_another_script_hold_open() -> None:
    arabic_indic = "+" + "".join(chr(0x0660 + int(c)) for c in "19195550102")
    acc = Account("x", "p1", None, "Native Messages", arabic_indic, None)
    assert number_of(acc) is None
    conn = build("Native Messages", arabic_indic)
    assert absence(conn).outcome is not CheckOutcome.PASS
    assert at_most_zero(conn).outcome is not CheckOutcome.PASS


# ------------------------------- a number written without "+1", on any phone
# (Claude duet on d7e8fbc): on a phone in Mexico City "5512345678" is a local line, and in
# Shanghai "13125551234" a mobile. With the fold dropped no spelling is read as Y's on any
# phone, and with "+1" or without, in any zone, `other_forms` holds its rows.
def _abroad(zone: str | None, own_line: str, linked: str, bare: str) -> sqlite3.Connection:
    conn = build("Native Messages", bare)
    conn.execute("UPDATE devices SET timezone = ?", (zone,))
    conn.execute("UPDATE accounts SET identifier = ? WHERE id = ?", (own_line, OWN))
    conn.execute("UPDATE accounts SET identifier = ? WHERE id = ?", (linked, LINKED))
    return conn


def _at_least_one(conn: sqlite3.Connection):
    return check(conn, "message_count", person_ids=[OWNER, Y], device_ids=["dev:p1"],
                 expected_count=1, count_op="ge", window=APRIL)  # fmt: skip


def _time(conn: sqlite3.Connection):
    return check(conn, "record_time", quoted_text="meet at the dock", person_ids=[OWNER, Y],
                 window=window(D(2026, 4, 5), D(2026, 4, 6), "on April 5"))  # fmt: skip


@pytest.mark.parametrize(
    ("zone", "own_line", "linked", "bare"),
    [
        ("America/Mexico_City", "+523312340000", "+15512345678", "5512345678"),
        ("Asia/Shanghai", "+8613912340000", "+13125551234", "13125551234"),
        ("Europe/London", "+447700900000", "+19195550102", "9195550102"),
        (None, "+19195550101", "+19195550102", "9195550102"),
        ("America/Chicago", "+13125550000", "+15512345678", "5512345678"),
        ("America/Toronto", "+13125550000", "+15512345678", "5512345678"),
        ("America/Puerto_Rico", "+13125550000", "+15512345678", "5512345678"),
        ("America/Mexico_City", "+523312340000", "+15512345678", "+1 551 234 5678"),
        ("Asia/Shanghai", "+8613912340000", "+15512345678", "+1 551 234 5678"),
        (None, "+523312340000", "+15512345678", "+1 551 234 5678"),
    ],
)
def test_another_spelling_holds_on_any_phone(
    zone: str | None, own_line: str, linked: str, bare: str
) -> None:
    conn = _abroad(zone, own_line, linked, bare)
    for got in (_at_least_one(conn), _time(conn), absence(conn), at_most_zero(conn)):
        assert got.outcome is CheckOutcome.INCONCLUSIVE, got.detail


def test_no_check_compares_numbers() -> None:
    # Validation overseer on 96c4722, then on 8262f6d (fold dropped for v6): no check reads two
    # spellings as one number. Only `may_be_same_line` compares the numbers `number_of` reads,
    # and only to hold a row open; any other comparison of `number_of` values (==, !=, in, not in)
    # anywhere in core/ fails here.
    import ast
    from pathlib import Path

    def calls_number_of(node: ast.AST) -> bool:
        return any(
            isinstance(n, ast.Call) and getattr(n.func, "id", None) == "number_of"
            for n in ast.walk(node)
        )

    found = []
    for path in sorted(Path("core").rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for fn in ast.walk(tree):
            if not isinstance(fn, ast.FunctionDef | ast.AsyncFunctionDef):
                continue
            if fn.name == "may_be_same_line":
                continue
            for node in ast.walk(fn):
                if isinstance(node, ast.Compare) and any(
                    calls_number_of(x) for x in (node.left, *node.comparators)
                ):
                    found.append(f"{path}:{node.lineno} in {fn.name}")
    assert not found, found


# Claude duet review on e4cd532: a phone's own line, or another spelling of one, never joins a
# party by the fold. Each round before patched one more check that read such a spelling as the
# owner's (a received copy counted by direction, then a missed call, then absence by caller and
# an owner tied by a link alone), so the rule moved to its source: such a spelling is held,
# and every check leaves a record from it open. Grid: check x stored direction x how the owner
# is tied x which spelling the phone's own line stores. The schema stores no NULL direction.
DEV, OTHER = "a:line:dev", "a:line:other"  # the phone's own line, and the same number elsewhere
SENT = "2026-04-05T16:00:00Z"


def _own_line(tie: str, dev_plus: bool, sender: str, kind: str, direction: str):
    """A New York phone whose own line DEV and an account OTHER write one number, one with
    "+1" and one bare. The owner is tied to DEV by stipulation, or (no stipulation) by a
    confirmed link to OTHER only. One message or call between `sender` and Y on April 5."""
    conn = connect(":memory:")
    apply_schema(conn)
    conn.execute(
        "INSERT INTO sources VALUES ('p1', 'synthetic', 'full_extraction', 'file_system', 'f',"
        " '0', NULL, NULL, NULL, '2026-05-01T00:00:00Z')"
    )
    conn.execute(
        "INSERT INTO devices VALUES ('dev:p1', 'p1', 'x', 'phone', NULL, NULL, 'America/New_York')"
    )
    plus, bare = "+19195550101", "9195550101"
    app = "Native Messages" if kind == "message" else "Phone"
    conn.executemany(
        "INSERT INTO accounts VALUES (?, 'p1', 'x', ?, ?, ?, NULL)",
        [
            (DEV, "dev:p1", app, plus if dev_plus else bare),
            (OTHER, None, app, bare if dev_plus else plus),
            (LINKED, None, app, "+19195550102"),
        ],
    )
    conn.execute("INSERT INTO threads VALUES ('t1', 'p1', 'x', NULL, ?, NULL)", (app,))
    if kind == "message":
        rows = [("m:start", "2026-03-01T12:00:00Z"), ("m:end", "2026-04-30T12:00:00Z")]
        for mid, ts in rows:  # the span of the data, between the owner's tied account and Y
            conn.execute(
                "INSERT INTO messages (id, source_id, locator, thread_id, sender_account_id,"
                " direction, ts_utc, body) VALUES (?, 'p1', 'x', 't1', ?, 'outgoing', ?, 'x')",
                (mid, DEV if tie == "stipulation" else OTHER, ts),
            )
            conn.execute(
                "INSERT INTO message_recipients (message_id, account_id) VALUES (?, ?)",
                (mid, LINKED),
            )
        conn.execute(
            "INSERT INTO messages (id, source_id, locator, thread_id, sender_account_id,"
            " direction, ts_utc, body) VALUES ('m1', 'p1', 'x', 't1', ?, ?, ?, 'on my way')",
            (sender, direction, SENT),
        )
        conn.execute(
            "INSERT INTO message_recipients (message_id, account_id) VALUES ('m1', ?)", (LINKED,)
        )
    else:
        conn.execute(
            "INSERT INTO calls (id, source_id, locator, device_id, app, from_account_id,"
            " to_account_id, direction, ts_utc, duration_s) VALUES ('c1', 'p1', 'x', 'dev:p1',"
            " 'Phone', ?, ?, ?, ?, 60)",
            (sender, LINKED, direction, SENT),
        )
    conn.execute("INSERT INTO persons VALUES (?, 'Wye', 'expert:test')", (Y,))
    conn.execute(
        "INSERT INTO identity_links VALUES ('link:y', ?, ?, 'confirmed', 'confirmed', 'test',"
        " 'expert:test', '2026-10-07T00:00:00Z')",
        (LINKED, Y),
    )
    if tie == "stipulation":
        stipulate(conn, OWNER, "Owner", "dev:p1")
    else:
        conn.execute("INSERT INTO persons VALUES (?, 'Owner', 'expert:test')", (OWNER,))
        conn.execute(
            "INSERT INTO identity_links VALUES ('link:o', ?, ?, 'confirmed', 'confirmed', 'test',"
            " 'expert:test', '2026-10-07T00:00:00Z')",
            (OTHER, OWNER),
        )
    return conn


def _grid_checks(conn: sqlite3.Connection, kind: str) -> dict[str, CheckOutcome]:
    both = {"person_ids": [OWNER, Y], "device_ids": ["dev:p1"], "window": APRIL}
    out: dict[str, CheckOutcome] = {}
    if kind == "message":
        out["sender"] = check(conn, "sender", quoted_text="on my way", person_ids=[OWNER]).outcome
        day = window(D(2026, 4, 5), D(2026, 4, 6), "on April 5")
        out["time"] = check(
            conn, "record_time", quoted_text="on my way", person_ids=[OWNER, Y], window=day
        ).outcome
        by = {"sent_by": [OWNER]}
        channels: list[str] = []
    else:
        out["caller"] = check(conn, "caller", channels=["call"], sent_by=[OWNER], **both).outcome
        out["absence called_by"] = check(
            conn, "no_contact", channels=["call"], called_by=[OWNER], **both
        ).outcome
        by = {"called_by": [OWNER]}
        channels = ["call"]
    for op, want in (("ge", 1), ("eq", 1), ("le", 0)):
        out[f"count {op} {want}"] = check(conn, "message_count", expected_count=want, count_op=op,
                                          channels=channels, **by, **both).outcome  # fmt: skip
    return out


GRID = [
    (kind, direction, tie, dev_plus)
    for kind, directions in (
        ("message", ("outgoing", "incoming", "unknown")),
        ("call", ("outgoing", "incoming", "missed", "unknown")),
    )
    for direction in directions
    for tie in ("stipulation", "link")
    for dev_plus in (True, False)
]


@pytest.mark.parametrize(("kind", "direction", "tie", "dev_plus"), GRID)
def test_a_record_from_another_spelling_of_a_phones_own_line_decides_nothing(
    kind: str, direction: str, tie: str, dev_plus: bool
) -> None:
    # the spelling the owner is not tied to exactly: OTHER under a stipulation, the phone's
    # own line DEV when the owner is linked to OTHER alone
    spelling = OTHER if tie == "stipulation" else DEV
    got = _grid_checks(_own_line(tie, dev_plus, spelling, kind, direction), kind)
    decided = {k: v for k, v in got.items() if v is not CheckOutcome.INCONCLUSIVE}
    assert not decided, decided


@pytest.mark.parametrize("kind", ["message", "call"])
@pytest.mark.parametrize("tie", ["stipulation", "link"])
def test_a_record_from_the_owners_exact_account_still_decides(kind: str, tie: str) -> None:
    exact = DEV if tie == "stipulation" else OTHER
    got = _grid_checks(_own_line(tie, True, exact, kind, "outgoing"), kind)
    assert got["count ge 1"] is CheckOutcome.PASS, got
    if kind == "message":
        assert got["count le 0"] is CheckOutcome.FAIL, got
        assert got["sender"] is CheckOutcome.PASS, got
    else:
        assert got["absence called_by"] is CheckOutcome.FAIL, got


# Claude duet review on 43b2388: a plain account on phone A that shares its key with phone B's
# own line folded into X (linked to the bare spelling on A), and `account_ids` then brought
# phone B's own line into X's party. Any account that shares a key or a number with any
# phone's own line is held, so a copy from phone B's line decides nothing about X.
A_OWN, B_OWN, B_OWNER, X_BARE, PLAIN = "a:A:own", "a:B:own", "a:B:owner", "a:A:x", "a:A:plain"
X = "person:x"


def _two_phones(
    kind: str,
    direction: str,
    x_exact: bool = False,
    x_key: str = "9195550102",
    plain_key: str | None = "+19195550102",
) -> sqlite3.Connection:
    conn = connect(":memory:")
    apply_schema(conn)
    for sid, dev in (("pA", "dev:A"), ("pB", "dev:B")):
        conn.execute(
            "INSERT INTO sources VALUES (?, 'synthetic', 'full_extraction', 'file_system', 'f',"
            " '0', NULL, NULL, NULL, '2026-05-01T00:00:00Z')",
            (sid,),
        )
        conn.execute(
            "INSERT INTO devices VALUES (?, ?, 'x', 'phone', NULL, NULL, 'America/New_York')",
            (dev, sid),
        )
    conn.executemany(
        "INSERT INTO accounts VALUES (?, ?, 'x', ?, 'SMS', ?, NULL)",
        [
            (A_OWN, "pA", "dev:A", "+19195550101"),
            (X_BARE, "pA", None, x_key),
            *([(PLAIN, "pA", None, plain_key)] if plain_key else []),
            (B_OWN, "pB", "dev:B", "+19195550102"),
            (B_OWNER, "pB", None, "+19195550101"),  # phone A's owner, as phone B holds them
        ],
    )
    conn.execute("INSERT INTO threads VALUES ('tB', 'pB', 'x', NULL, 'SMS', NULL)")
    if kind == "message":
        for mid, ts, frm, to, d, body in (
            ("mb:start", "2026-03-01T12:00:00Z", B_OWNER, B_OWN, "incoming", "start"),
            ("mb1", "2026-04-05T15:00:00Z", B_OWN, B_OWNER, direction, "meet at the dock"),
            ("mb:end", "2026-04-30T12:00:00Z", B_OWNER, B_OWN, "incoming", "end"),
        ):
            conn.execute(
                "INSERT INTO messages (id, source_id, locator, thread_id, sender_account_id,"
                " direction, ts_utc, body) VALUES (?, 'pB', 'x', 'tB', ?, ?, ?, ?)",
                (mid, frm, d, ts, body),
            )
            conn.execute(
                "INSERT INTO message_recipients (message_id, account_id) VALUES (?, ?)", (mid, to)
            )
    else:
        conn.execute(
            "INSERT INTO calls (id, source_id, locator, device_id, app, from_account_id,"
            " to_account_id, direction, ts_utc, duration_s) VALUES ('cb1', 'pB', 'x', 'dev:B',"
            " 'SMS', ?, ?, ?, '2026-04-05T15:00:00Z', 240)",
            (B_OWN, B_OWNER, direction),
        )
    stipulate(conn, OWNER, "Owner", "dev:A")
    conn.execute("INSERT INTO persons VALUES (?, 'Ex', 'expert:test')", (X,))
    conn.execute(
        "INSERT INTO identity_links VALUES ('link:x', ?, ?, 'confirmed', 'confirmed', 'test',"
        " 'expert:test', '2026-10-07T00:00:00Z')",
        (PLAIN if x_exact else X_BARE, X),
    )
    return conn


def _two_phone_checks(conn: sqlite3.Connection, kind: str) -> dict[str, CheckOutcome]:
    both = {"person_ids": [OWNER, X], "device_ids": ["dev:B"], "window": APRIL}
    day = window(D(2026, 4, 5), D(2026, 4, 6), "on April 5")
    out: dict[str, CheckOutcome] = {"absence": check(conn, "no_contact", **both).outcome}
    if kind == "message":
        out["sender"] = check(
            conn, "sender", quoted_text="meet at the dock", person_ids=[X]
        ).outcome
        out["time"] = check(
            conn, "record_time", quoted_text="meet at the dock", person_ids=[OWNER, X], window=day
        ).outcome
        by, channels = {"sent_by": [X]}, []
    else:
        out["caller"] = check(conn, "caller", channels=["call"], sent_by=[X], **both).outcome
        out["absence called_by"] = check(
            conn, "no_contact", channels=["call"], called_by=[X], **both
        ).outcome
        length = {"duration_s": (200, 300), "channels": ["call"]}
        out["time length"] = check(conn, "record_time", **length, **both).outcome
        by, channels = {"called_by": [X]}, ["call"]
    for op, want in (("ge", 1), ("eq", 1), ("le", 0), ("eq", 0)):
        out[f"count {op} {want}"] = check(conn, "message_count", expected_count=want, count_op=op,
                                          channels=channels, **by, **both).outcome  # fmt: skip
    return out


TWO_PHONES = [("message", d) for d in ("outgoing", "incoming", "unknown")] + [
    ("call", d) for d in ("outgoing", "incoming", "missed", "unknown")
]


@pytest.mark.parametrize(("kind", "direction"), TWO_PHONES)
def test_another_phones_own_line_never_joins_a_party_through_a_shared_key(
    kind: str, direction: str
) -> None:
    got = _two_phone_checks(_two_phones(kind, direction), kind)
    decided = {k: v for k, v in got.items() if v is not CheckOutcome.INCONCLUSIVE}
    assert not decided, decided


def test_no_spelling_joins_a_party() -> None:
    from core.audit.checks._common import CaseData, parties
    from core.contracts import AssumptionParams

    for kind, direction in TWO_PHONES:
        data = CaseData(_two_phones(kind, direction))
        owner, x = parties(data, AssumptionParams(person_ids=[OWNER, X]))
        # exact keys only, as on main (phone B holds the owner's exact key too)
        assert owner.keys == {data.accounts[A_OWN].key}, (kind, direction)
        assert x.keys == {data.accounts[X_BARE].key}, (kind, direction)


def test_a_link_to_the_exact_spelling_still_decides() -> None:
    # X linked to the "+1" account itself: phone B's line shares that key, as on main
    got = _two_phone_checks(_two_phones("message", "outgoing", x_exact=True), "message")
    assert got["sender"] is CheckOutcome.PASS, got
    assert got["count ge 1"] is CheckOutcome.PASS, got


# Overseer ruling on 43b2388: an account that holds no record never changes any outcome. X is
# linked to one spelling on phone A; phone B (no owner stipulated) has that number as its own
# line and one row from it; adding a recordless plain account on phone A in any other spelling
# changes nothing.
SPELLINGS = ["9195550102", "+19195550102", "19195550102", "(919) 555-0102", "919-555-0102"]


@pytest.mark.parametrize("x_key", SPELLINGS)
@pytest.mark.parametrize(("kind", "direction"), TWO_PHONES)
def test_a_recordless_account_changes_no_outcome(kind: str, direction: str, x_key: str) -> None:
    alone = _two_phone_checks(_two_phones(kind, direction, x_key=x_key, plain_key=None), kind)
    for plain in SPELLINGS:
        if plain == x_key:
            continue
        conn = _two_phones(kind, direction, x_key=x_key, plain_key=plain)
        assert _two_phone_checks(conn, kind) == alone, (x_key, plain)


# Claude duet review on 8262f6d: a CALL between the phone's own line and another spelling of
# that line named one line only, yet read as a complete call with no party on it, so the
# caller, count and absence checks decided over it (the same row as a message was held). The
# callee of such a call is no second line (`_sides` on calls), and the caller check reads
# the spelling as the phone's side (`_own_side_only`).
O1, OB, YP = "a:c:o1", "a:c:ob", "a:c:y"


def _spelled_call(
    tie: str,
    own_plus: bool,
    direction: str,
    spelled_first: bool,
    with_c0: bool = False,
) -> sqlite3.Connection:
    conn = connect(":memory:")
    apply_schema(conn)
    conn.execute(
        "INSERT INTO sources VALUES ('p1', 'synthetic', 'full_extraction', 'file_system', 'f',"
        " '0', NULL, NULL, NULL, '2026-05-01T00:00:00Z')"
    )
    conn.execute(
        "INSERT INTO devices VALUES ('d1', 'p1', 'x', 'phone', NULL, NULL, 'America/New_York')"
    )
    own, spelled = ("+19195550101", "9195550101") if own_plus else ("9195550101", "+19195550101")
    conn.executemany(
        "INSERT INTO accounts VALUES (?, 'p1', 'x', ?, 'Phone', ?, NULL)",
        [(O1, "d1", own), (OB, None, spelled), (YP, None, "+13125552222")],
    )
    calls = [("c1", OB, O1) if spelled_first else ("c1", O1, OB)]
    if with_c0:
        calls.append(("c0", O1, YP))
    for cid, frm, to in calls:
        ts = "2026-04-05T15:00:00Z" if cid == "c1" else "2026-04-05T14:00:00Z"
        conn.execute(
            "INSERT INTO calls (id, source_id, locator, device_id, app, from_account_id,"
            " to_account_id, direction, ts_utc, duration_s) VALUES (?, 'p1', 'x', 'd1', 'Phone',"
            " ?, ?, ?, ?, ?)",
            (cid, frm, to, "outgoing" if cid == "c0" else direction, ts,
             30 if cid == "c0" else 250),
        )  # fmt: skip
    conn.execute("INSERT INTO persons VALUES (?, 'Ex', 'expert:test')", (Y,))
    conn.execute(
        "INSERT INTO identity_links VALUES ('link:y', ?, ?, 'confirmed', 'confirmed', 'test',"
        " 'expert:test', '2026-10-07T00:00:00Z')",
        (YP, Y),
    )
    if tie == "stipulation":
        stipulate(conn, OWNER, "Owner", "d1")
    else:
        conn.execute("INSERT INTO persons VALUES (?, 'Owner', 'expert:test')", (OWNER,))
        conn.execute(
            "INSERT INTO identity_links VALUES ('link:o', ?, ?, 'confirmed', 'confirmed', 'test',"
            " 'expert:test', '2026-10-07T00:00:00Z')",
            (O1, OWNER),
        )
    return conn


def _spelled_call_checks(conn: sqlite3.Connection) -> dict[str, CheckOutcome]:
    both = {"person_ids": [OWNER, Y], "device_ids": ["d1"], "window": APRIL}
    calls = {"channels": ["call"], **both}
    out = {
        f"caller sent_by {who}": check(conn, "caller", sent_by=[pid], **calls).outcome
        for who, pid in (("owner", OWNER), ("y", Y))
    }
    out["absence"] = check(conn, "no_contact", **calls).outcome
    for who, pid in (("owner", OWNER), ("y", Y)):
        out[f"absence called_by {who}"] = check(
            conn, "no_contact", called_by=[pid], **calls
        ).outcome
    for by in ({}, {"called_by": [OWNER]}, {"called_by": [Y]}):
        for op, want in (("ge", 1), ("eq", 1), ("le", 0)):
            out[f"count {op} {want} {by}"] = check(conn, "message_count", expected_count=want,
                                                   count_op=op, **by, **calls).outcome  # fmt: skip
    day = window(D(2026, 4, 5), D(2026, 4, 6), "on April 5")
    length = {"duration_s": (200, 300), "channels": ["call"], "device_ids": ["d1"]}
    out["time length"] = check(
        conn, "record_time", person_ids=[OWNER, Y], window=day, **length
    ).outcome
    return out


SPELLED_CALLS = [
    (tie, own_plus, direction, first)
    for tie in ("stipulation", "link")
    for own_plus in (True, False)
    for direction in ("outgoing", "incoming", "missed", "unknown")
    for first in (False, True)
]


@pytest.mark.parametrize(("tie", "own_plus", "direction", "spelled_first"), SPELLED_CALLS)
def test_a_call_between_the_phones_line_and_its_spelling_decides_nothing(
    tie: str, own_plus: bool, direction: str, spelled_first: bool
) -> None:
    got = _spelled_call_checks(_spelled_call(tie, own_plus, direction, spelled_first))
    decided = {k: v for k, v in got.items() if v is not CheckOutcome.INCONCLUSIVE}
    assert not decided, decided


@pytest.mark.parametrize("spelled_first", [False, True])
def test_the_spelled_call_holds_beside_a_real_call(spelled_first: bool) -> None:
    # the duet's repro: c0 owner -> Y, 30 s, and c1 on the spelling; caller and exactly 1 held
    conn = _spelled_call("stipulation", True, "outgoing", spelled_first, with_c0=True)
    calls = {"person_ids": [OWNER, Y], "device_ids": ["d1"], "window": APRIL, "channels": ["call"]}
    assert check(conn, "caller", sent_by=[OWNER], **calls).outcome is CheckOutcome.INCONCLUSIVE
    eq1 = check(conn, "message_count", expected_count=1, count_op="eq", **calls)
    assert eq1.outcome is CheckOutcome.INCONCLUSIVE, eq1.detail


def test_a_call_to_y_alone_keeps_mains_result() -> None:
    conn = _spelled_call("stipulation", True, "outgoing", False, with_c0=True)
    conn.execute("DELETE FROM calls WHERE id = 'c1'")
    calls = {"person_ids": [OWNER, Y], "device_ids": ["d1"], "window": APRIL, "channels": ["call"]}
    assert check(conn, "caller", sent_by=[OWNER], **calls).outcome is CheckOutcome.PASS
    assert check(conn, "message_count", expected_count=1, count_op="eq",
                 **calls).outcome is CheckOutcome.PASS  # fmt: skip
    assert check(conn, "no_contact", **calls).outcome is CheckOutcome.FAIL


# Validation overseer on 60b09be (replacing the blank-side rule of a24ab57, under which a call
# on the owner's phone from Y to a spelling of Y's own number was claimed for the owner): a row
# that names one line twice never decides. (1) No check gives a PASS or FAIL that the case
# without the row does not give. (2) Where the same row between the two parties would change a
# check, the row leaves it open. For the owner's line and Y's, messages and calls, both orders,
# every stored direction, eight ten-digit spellings, alone or beside a record with Y.
def _ten_digit_spellings(n: str) -> list[tuple[str, str]]:
    spaced = f"({n[:3]}) {n[3:6]}-{n[6:]}"
    return [
        ("Native Messages", n),
        ("Native Messages", spaced),
        ("Native Messages", f"1 {n[:3]} {n[3:6]} {n[6:]}"),
        ("Native Messages", f"tel:+1{n}"),
        ("Native Messages", f"+1{n};ext=4"),
        ("WhatsApp", f"1{n}@s.whatsapp.net"),
        ("Native Messages", f"+44{n}"),
        ("Native Messages", f"{n}p4"),
    ]


LINES = {"owner": (O1, "9195550101"), "y": (YP, "3125552222")}
SP = "a:s:sp"
NO_ROW, PARTY_ROW = "none", "party"


def _self_row(
    kind: str,
    direction: str,
    line: str,
    other: object,
    exact_first: bool,
    beside: bool,
    linked: object = None,
    own_line: str = "+19195550101",
    y_line: str = "+13125552222",
) -> sqlite3.Connection:
    """`other`: NO_ROW (no row), PARTY_ROW (the row between the owner's and Y's exact
    accounts), or an (app, identifier) spelling of `line`'s own number. `linked`: an (app,
    identifier) spelling of Y's number that carries Y's link instead of "+13125552222", which
    then has none (Claude duet on 60b09be, shape A with the link on the other spelling)."""
    conn = connect(":memory:")
    apply_schema(conn)
    conn.execute(
        "INSERT INTO sources VALUES ('p1', 'synthetic', 'full_extraction', 'file_system', 'f',"
        " '0', NULL, NULL, NULL, '2026-05-01T00:00:00Z')"
    )
    conn.execute(
        "INSERT INTO devices VALUES ('d1', 'p1', 'x', 'phone', NULL, NULL, 'America/New_York')"
    )
    accounts = [(O1, "d1", "Native Messages", own_line),
                (YP, None, "Native Messages", y_line)]  # fmt: skip
    exact = LINES[line][0]
    y_at = YP
    if linked is not None:
        accounts.append((SP, None, *linked))  # type: ignore[misc]
        y_at = SP
    rows = []
    if other == PARTY_ROW:
        pair = (O1, y_at) if line == "owner" else (y_at, O1)
        rows.append(("e", *(pair if exact_first else pair[::-1])))
    elif other != NO_ROW:
        if linked is None:
            accounts.append((SP, None, *other))  # type: ignore[misc]
        rows.append(("e", *((exact, SP) if exact_first else (SP, exact))))
    conn.executemany("INSERT INTO accounts VALUES (?, 'p1', 'x', ?, ?, ?, NULL)", accounts)
    conn.execute("INSERT INTO threads VALUES ('t1', 'p1', 'x', NULL, 'Native Messages', NULL)")
    rows = [(rid, f, t, direction, "2026-04-05T15:00:00Z", 250) for rid, f, t in rows]
    if beside:
        rows.append(("b", O1, y_at, "outgoing", "2026-04-05T14:00:00Z", 30))
    for rid, f, t, d, ts, dur in rows:
        if kind == "message":
            conn.execute(
                "INSERT INTO messages (id, source_id, locator, thread_id, sender_account_id,"
                " direction, ts_utc, body) VALUES (?, 'p1', 'x', 't1', ?, ?, ?, ?)",
                (f"m:{rid}", f, d, ts, "meet at the dock" if rid == "e" else "hi"),
            )
            conn.execute(
                "INSERT INTO message_recipients (message_id, account_id) VALUES (?, ?)",
                (f"m:{rid}", t),
            )
        else:
            conn.execute(
                "INSERT INTO calls (id, source_id, locator, device_id, app, from_account_id,"
                " to_account_id, direction, ts_utc, duration_s) VALUES (?, 'p1', 'x', 'd1',"
                " 'Phone', ?, ?, ?, ?, ?)",
                (f"c:{rid}", f, t, d, ts, dur),
            )
    stipulate(conn, OWNER, "Owner", "d1")
    conn.execute("INSERT INTO persons VALUES (?, 'Ex', 'expert:test')", (Y,))
    conn.execute(
        "INSERT INTO identity_links VALUES ('link:y', ?, ?, 'confirmed', 'confirmed', 'test',"
        " 'expert:test', '2026-10-07T00:00:00Z')",
        (y_at, Y),
    )
    return conn


def _self_checks(conn: sqlite3.Connection, kind: str) -> dict[str, str]:
    both = {"person_ids": [OWNER, Y], "device_ids": ["d1"], "window": APRIL}
    day = window(D(2026, 4, 5), D(2026, 4, 6), "on April 5")
    out: dict[str, str] = {"absence": check(conn, "no_contact", **both).outcome.value}
    by_key = "sent_by" if kind == "message" else "called_by"
    channels = [] if kind == "message" else ["call"]
    for who in ([], [OWNER], [Y]):
        by = {by_key: who} if who else {}
        for op, want in (("ge", 1), ("eq", 1), ("eq", 2), ("le", 0)):
            out[f"count {op} {want} {who}"] = check(
                conn, "message_count", expected_count=want, count_op=op, channels=channels,
                **by, **both,
            ).outcome.value  # fmt: skip
    if kind == "message":
        for who in (OWNER, Y):
            out[f"sender {who}"] = check(
                conn, "sender", quoted_text="meet at the dock", person_ids=[who]
            ).outcome.value
        out["time"] = check(conn, "record_time", quoted_text="meet at the dock",
                            person_ids=[OWNER, Y], window=day).outcome.value  # fmt: skip
    else:
        out["absence calls"] = check(conn, "no_contact", channels=["call"], **both).outcome.value
        for who in (OWNER, Y):
            out[f"caller {who}"] = check(
                conn, "caller", channels=["call"], sent_by=[who], **both
            ).outcome.value
        length = {"duration_s": (200, 300), "channels": ["call"], "device_ids": ["d1"]}
        out["time length"] = check(
            conn, "record_time", person_ids=[OWNER, Y], window=day, **length
        ).outcome.value
    return out


SELF_ROWS = [
    (kind, direction, line, exact_first, beside)
    for kind, directions in (
        ("message", ("outgoing", "incoming", "unknown")),
        ("call", ("outgoing", "incoming", "missed", "unknown")),
    )
    for direction in directions
    for line in ("owner", "y")
    for exact_first in (True, False)
    for beside in (False, True)
]


@pytest.mark.parametrize(("kind", "direction", "line", "exact_first", "beside"), SELF_ROWS)
def test_a_row_that_names_one_line_twice_never_decides(
    kind: str, direction: str, line: str, exact_first: bool, beside: bool
) -> None:
    def run(other: object) -> dict[str, str]:
        return _self_checks(_self_row(kind, direction, line, other, exact_first, beside), kind)

    without, party = run(NO_ROW), run(PARTY_ROW)
    for spelling in _ten_digit_spellings(LINES[line][1]):
        got = run(spelling)
        for k, v in got.items():
            # (1) no PASS or FAIL the case without the row does not give
            assert v in (without[k], "inconclusive"), (spelling, k, without[k], v)
            # (2) where the same row between the two parties would change it, held open
            if party[k] != without[k]:
                assert v == "inconclusive", (spelling, k, without[k], party[k], v)


# A line written with its extension or more digits in a group of their own: the number before
# them is read by where the digit groups start and end (Claude duet on 8810dd9a; the first
# twelve are the validation overseer's).
WRITTEN_WITH_MORE = [
    ("+19195550102", f"011 1 {body}{sep}7")
    for body in ("9195550102", "919-555-0102", "(919) 555 0102", "919.555.0102", "919 5550102",
                 "\uff19\uff11\uff19-\uff15\uff15\uff15-\uff10\uff11\uff10\uff12")
    for sep in ("-", " ")
] + [
    ("+19195550102", "00 1 919 555 0102 7"),
    ("+19195550102", "001 919 555 0102 7"),
    ("+19195550102", "011 1 (919) 555-0102 23"),
    ("+447700900300", "+44 7700 900300 2"),
    ("+447700900300", "0044 7700 900300 2"),
    ("+447700900300", "011 44 7700 900300 2"),
    ("+493012345678", "0049 30 12345678 5"),
    ("+390612345678", "06 1234 5678"),
    ("+390612345678", "06 1234 5678 2"),
]  # fmt: skip


@pytest.mark.parametrize(("plain", "written"), WRITTEN_WITH_MORE)
@pytest.mark.parametrize("line", ["owner", "y"])
def test_a_line_beside_itself_written_with_more_digits_never_decides(
    line: str, plain: str, written: str
) -> None:
    at = {"own_line" if line == "owner" else "y_line": plain}
    rows = [(k, d, e) for k, d, ln, e, b in SELF_ROWS if ln == line and not b]
    for kind, direction, exact_first in rows:

        def run(other: object, row: tuple = (kind, direction, exact_first)) -> dict[str, str]:
            conn = _self_row(row[0], row[1], line, other, row[2], False, None, **at)
            return _self_checks(conn, row[0])

        without, party, got = run(NO_ROW), run(PARTY_ROW), run(("Native Messages", written))
        for k, v in got.items():
            where = (kind, direction, exact_first, k, without[k], party[k], v)
            assert v in (without[k], "inconclusive"), where
            if party[k] != without[k]:
                assert v == "inconclusive", where


CALL_DIRECTIONS = ("outgoing", "incoming", "missed", "unknown")


@pytest.mark.parametrize("direction", CALL_DIRECTIONS)
@pytest.mark.parametrize("exact_first", [True, False])
@pytest.mark.parametrize("beside", [False, True])
def test_a_call_between_ys_line_and_its_spelling_decides_nothing_whichever_carries_the_link(
    direction: str, exact_first: bool, beside: bool
) -> None:
    # Claude duet on 60b09be, shape A: the same two rules with Y's link on the other
    # spelling, so "+13125552222" is the unlinked side; `from` either way, every direction.
    for linked in _ten_digit_spellings("3125552222"):

        def run(other: object, linked: object = linked) -> dict[str, str]:
            conn = _self_row("call", direction, "y", other, exact_first, beside, linked)
            return _self_checks(conn, "call")

        without, party = run(NO_ROW), run(PARTY_ROW)
        for k, v in run("spelling").items():
            assert v in (without[k], "inconclusive"), (linked, k, without[k], v)
            if party[k] != without[k]:
                assert v == "inconclusive", (linked, k, without[k], party[k], v)


def _two_phone_row(direction: str, other: str, device_first: bool) -> sqlite3.Connection:
    """Claude duet on 60b09be, shape B: one source holds two phones; Y is stipulated on d2,
    whose line is "+13125552222". `other`: NO_ROW, PARTY_ROW (a call on d1 between the
    owner's line and d2's), or "spelling" (a call on d1 between "3125552222", on no device,
    and d2's line)."""
    conn = connect(":memory:")
    apply_schema(conn)
    conn.execute(
        "INSERT INTO sources VALUES ('p1', 'synthetic', 'full_extraction', 'file_system', 'f',"
        " '0', NULL, NULL, NULL, '2026-05-01T00:00:00Z')"
    )
    for dev in ("d1", "d2"):
        conn.execute(
            "INSERT INTO devices VALUES (?, 'p1', 'x', 'phone', NULL, NULL, 'America/New_York')",
            (dev,),
        )
    conn.executemany(
        "INSERT INTO accounts VALUES (?, 'p1', 'x', ?, 'Native Messages', ?, NULL)",
        [(O1, "d1", "+19195550101"), (YP, "d2", "+13125552222"), (SP, None, "3125552222")],
    )
    if other != NO_ROW:
        pair = (SP if other == "spelling" else O1, YP)
        f, t = pair if device_first else pair[::-1]
        conn.execute(
            "INSERT INTO calls (id, source_id, locator, device_id, app, from_account_id,"
            " to_account_id, direction, ts_utc, duration_s) VALUES ('c:e', 'p1', 'x', 'd1',"
            " 'Phone', ?, ?, ?, '2026-04-05T15:00:00Z', 250)",
            (f, t, direction),
        )
    stipulate(conn, OWNER, "Owner", "d1")
    stipulate(conn, Y, "Ex", "d2")
    return conn


@pytest.mark.parametrize("direction", CALL_DIRECTIONS)
@pytest.mark.parametrize("device_first", [True, False])
def test_a_call_between_another_phones_line_and_its_spelling_decides_nothing(
    direction: str, device_first: bool
) -> None:
    def run(other: str) -> dict[str, str]:
        return _self_checks(_two_phone_row(direction, other, device_first), "call")

    without, party, got = run(NO_ROW), run(PARTY_ROW), run("spelling")
    for k, v in got.items():
        assert v in (without[k], "inconclusive"), (k, without[k], v)
        if party[k] != without[k]:
            assert v == "inconclusive", (k, without[k], party[k], v)


# Claude duet on 43fa6ee: the call-length time check with one party and the phone, and its
# untied-number guard, read a call that names one line twice as a call that lost a side.
LEN_O, LEN_OB, LEN_Y, LEN_YB = "a:len:o", "a:len:ob", "a:len:y", "a:len:yb"
LEN_U, LEN_UB = "a:len:u", "a:len:ub"


def _length_case(
    doubled: tuple[str, str] | None,
    direction: str,
    dur: int,
    linked: tuple[str, ...],
    *,
    real_dur: int = 30,
) -> sqlite3.Connection:
    """One phone d1, the owner's line "+19195550101" (and "9195550101" on the device too).
    A real call from the owner to Y's "+13125552222" at 14:00 lasting `real_dur` s, and, when
    `doubled`, a call at 15:00 between its two accounts, in that order, lasting `dur` s."""
    conn = connect(":memory:")
    apply_schema(conn)
    conn.execute(
        "INSERT INTO sources VALUES ('p1', 'synthetic', 'full_extraction', 'file_system', 'f',"
        " '0', NULL, NULL, NULL, '2026-05-01T00:00:00Z')"
    )
    conn.execute(
        "INSERT INTO devices VALUES ('d1', 'p1', 'x', 'phone', NULL, NULL, 'America/New_York')"
    )
    conn.executemany(
        "INSERT INTO accounts VALUES (?, 'p1', 'x', ?, 'Native Messages', ?, NULL)",
        [
            (LEN_O, "d1", "+19195550101"),
            (LEN_OB, "d1", "9195550101"),
            (LEN_Y, None, "+13125552222"),
            (LEN_YB, None, "3125552222"),
            (LEN_U, None, "+16175550123"),
            (LEN_UB, None, "6175550123"),
        ],
    )
    calls = [("c:b", LEN_O, LEN_Y, "outgoing", "2026-04-05T14:00:00Z", real_dur)]
    if doubled:
        calls.append(("c:e", *doubled, direction, "2026-04-05T15:00:00Z", dur))
    conn.executemany(
        "INSERT INTO calls (id, source_id, locator, device_id, app, from_account_id,"
        " to_account_id, direction, ts_utc, duration_s) VALUES (?, 'p1', 'x', 'd1', 'Phone',"
        " ?, ?, ?, ?, ?)",
        calls,
    )
    stipulate(conn, OWNER, "Owner", "d1")
    conn.execute("INSERT INTO persons VALUES (?, 'Ex', 'expert:test')", (Y,))
    for acc in linked:
        conn.execute(
            "INSERT INTO identity_links VALUES (?, ?, ?, 'confirmed', 'confirmed', 'test',"
            " 'expert:test', '2026-10-07T00:00:00Z')",
            (f"link:{acc}", acc, Y),
        )
    return conn


def _length(conn: sqlite3.Connection, **party: object) -> CheckOutcome:
    day = window(D(2026, 4, 5), D(2026, 4, 6), "on April 5")
    got = check(
        conn, "record_time", window=day, duration_s=(200, 300), channels=["call"],
        device_ids=["d1"], **party,
    )  # fmt: skip
    return got.outcome


ONE_PARTY_DOUBLED = [
    # Y linked to both spellings, the party a person
    ((LEN_Y, LEN_YB), (LEN_Y, LEN_YB), {"person_ids": [Y]}),
    # the party given as both spellings
    ((LEN_Y, LEN_YB), (), {"account_ids": [LEN_Y, LEN_YB]}),
    # the phone's own line twice, both spellings on the device
    ((LEN_O, LEN_OB), (LEN_Y,), {"person_ids": [Y]}),
]


@pytest.mark.parametrize("direction", CALL_DIRECTIONS)
@pytest.mark.parametrize("first", [True, False])
@pytest.mark.parametrize(("pair", "linked", "party"), ONE_PARTY_DOUBLED)
def test_a_doubled_call_holds_a_length_with_one_party_and_the_phone(
    direction: str, first: bool, pair: tuple[str, str], linked: tuple[str, ...], party: dict
) -> None:
    conn = _length_case(pair if first else pair[::-1], direction, 250, linked)
    assert _length(conn, **party) is CheckOutcome.INCONCLUSIVE


@pytest.mark.parametrize(("pair", "linked", "party"), ONE_PARTY_DOUBLED)
def test_controls_for_the_doubled_call_and_a_length(
    pair: tuple[str, str], linked: tuple[str, ...], party: dict
) -> None:
    # a doubled row of a wrong length logged connected does not hold
    conn = _length_case(pair, "outgoing", 400, linked)
    assert _length(conn, **party) is CheckOutcome.FAIL
    # a real call of the length still passes beside a doubled one
    conn = _length_case(pair, "outgoing", 250, linked, real_dur=250)
    assert _length(conn, **party) is CheckOutcome.PASS


@pytest.mark.parametrize("direction", CALL_DIRECTIONS)
@pytest.mark.parametrize("first", [True, False])
def test_a_doubled_untied_number_holds_a_length_as_on_main(direction: str, first: bool) -> None:
    # #304's guard: a number tied to no one may be a party's, also when the row names it twice
    pair = (LEN_U, LEN_UB) if first else (LEN_UB, LEN_U)
    conn = _length_case(pair, direction, 250, (LEN_Y,))
    assert _length(conn, person_ids=[OWNER, Y]) is CheckOutcome.INCONCLUSIVE
    # control: the same row logged connected at 30 s is dismissed by its length
    conn = _length_case(pair, "outgoing", 30, (LEN_Y,))
    assert _length(conn, person_ids=[OWNER, Y]) is CheckOutcome.FAIL


def test_a_seven_digit_spelling_of_the_line_is_the_named_limit() -> None:
    # Ten-digit runs only: a seven-digit run also sits inside other numbers, so holding on it
    # makes wrong FAILs (overseer ruling on a24ab57). A call between the phone's line and
    # "5550101" therefore reads as a call with another account, and beside a call to Y the
    # caller check passes. Post-v6 list, baker/plans/v5-accuracy.md.
    from core.audit.checks._common import CaseData, may_be_same_line

    conn = _self_row("call", "outgoing", "owner", ("Native Messages", "5550101"), True, True)
    data = CaseData(conn)
    assert not may_be_same_line(data, data.accounts[O1], data.accounts[SP])
    both = {"person_ids": [OWNER, Y], "device_ids": ["d1"], "window": APRIL}
    got = check(conn, "caller", channels=["call"], sent_by=[OWNER], **both)
    assert got.outcome is CheckOutcome.PASS, got.detail
