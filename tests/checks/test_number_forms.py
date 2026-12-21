"""One phone number written two ways is one party's (`number_of`, `_fold_numbers`), and a form
the checks do not fold holds an absence or an "at most" count open (`other_form_rows`).

A person tied to "+19195550102" by a confirmed link must not miss the rows a LEAPP or UFDR
import wrote under "9195550102" (v5 a14: 9 rows bare beside 173 with "+1" on one number).
Only the same North American number beyond doubt folds. Every value is invented.
"""

import sqlite3
from dataclasses import replace
from datetime import datetime as D

import pytest

from core.audit.checks._common import Account, messages_for_accounts, number_of
from core.contracts import CheckOutcome
from core.db import apply_schema, connect
from tests.checks.helpers import check, stipulate, window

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


@pytest.mark.parametrize(
    ("direction", "outcome"), [("incoming", "inconclusive"), ("outgoing", "pass")]
)
def test_a_received_message_from_the_owners_number_spelled_another_way_is_open(
    direction: str, outcome: str
) -> None:
    # v5 a14: the phone's own number is a device account on the call log and a plain account
    # on its messages app. A message the phone recorded as received from that spelling is not
    # shown to be the owner's.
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


def test_time_does_not_fail_when_the_copy_in_the_window_is_on_an_unfolded_form() -> None:
    # The copy inside the window is on a seven-digit account; a folded copy (Y's bare number)
    # is outside it. Without the hold the folded copy alone made the time check FAIL.
    conn = build("Native Messages", "5550102")
    conn.execute("INSERT INTO accounts VALUES ('a:bare', 'p1', 'x', NULL, 'Native Messages',"
                 " '9195550102', NULL)")  # fmt: skip
    _add(conn, "m:folded", "a:bare", "2026-04-20T15:00:00Z", "meet at the dock")
    r = check(
        conn,
        "record_time",
        quoted_text="meet at the dock",
        person_ids=[OWNER, Y],
        window=window(D(2026, 4, 5), D(2026, 4, 6), "on April 5"),
    )
    assert r.outcome is CheckOutcome.INCONCLUSIVE, r.detail
    assert "m:apr5" in r.record_ids


def test_weekday_does_not_pass_beside_a_copy_on_an_unfolded_form() -> None:
    conn = build("Native Messages", "5550102")
    conn.execute("INSERT INTO accounts VALUES ('a:bare', 'p1', 'x', NULL, 'Native Messages',"
                 " '9195550102', NULL)")  # fmt: skip
    conn.execute("UPDATE devices SET timezone = 'America/New_York'")
    # Wednesday April 1: "friday" is April 3; the seven-digit copy, a week later, reads April 10
    _add(conn, "m:wed", "a:bare", "2026-04-01T15:00:00Z", "see you on friday")
    _add(conn, "m:wed2", FORM, "2026-04-08T15:00:00Z", "see you on friday")
    friday = window(D(2026, 4, 3), D(2026, 4, 4), "Friday, April 3")
    r = check(conn, "weekday_date", quoted_text="see you on friday", person_ids=[Y], window=friday)
    assert r.outcome is CheckOutcome.INCONCLUSIVE, r.detail
    conn.execute("DELETE FROM message_recipients WHERE message_id = 'm:wed2'")
    conn.execute("DELETE FROM messages WHERE id = 'm:wed2'")
    r = check(conn, "weekday_date", quoted_text="see you on friday", person_ids=[Y], window=friday)
    assert r.outcome is CheckOutcome.PASS, r.detail


def test_a_spelling_confirmed_as_another_persons_never_folds() -> None:
    # Z is confirmed on "9195550102"; Y on "+19195550102". The bare spelling stays Z's: an
    # absence between Y and the owner neither fails on Z's message nor passes over it.
    conn = build("Native Messages", "9195550102")
    conn.execute("INSERT INTO persons VALUES ('person:z', 'Zed', 'expert:test')")
    conn.execute(
        "INSERT INTO identity_links VALUES ('link:z', ?, 'person:z', 'confirmed', 'confirmed',"
        " 'test', 'expert:test', '2026-10-07T00:00:00Z')",
        (FORM,),
    )
    r = absence(conn)
    assert r.outcome is CheckOutcome.INCONCLUSIVE, r.detail
    assert "a confirmed fact ties it to person:z" in r.detail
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
    conn = build("Native Messages", other)
    assert absence(conn).outcome is CheckOutcome.PASS
    assert at_most_zero(conn).outcome is CheckOutcome.PASS


def test_digits_in_another_script_hold_open_but_never_fold() -> None:
    arabic_indic = "+" + "".join(chr(0x0660 + int(c)) for c in "19195550102")
    acc = Account("x", "p1", None, "Native Messages", arabic_indic, None)
    assert number_of(acc) is None
    conn = build("Native Messages", arabic_indic)
    assert absence(conn).outcome is not CheckOutcome.PASS
    assert at_most_zero(conn).outcome is not CheckOutcome.PASS


# ------------------------------- a number written without "+1" folds only on a +1 phone
# (Claude duet on d7e8fbc): on a phone in Mexico City "5512345678" is a local line, and in
# Shanghai "13125551234" a mobile, not Y's "+1" number. Elsewhere, and on a phone with no zone,
# the bare spelling never folds; `other_forms` holds its rows instead.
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
        (None, "+19195550101", "+19195550102", "9195550102"),  # no zone: never folds
    ],
)
def test_a_bare_spelling_off_a_north_american_phone_never_folds(
    zone: str | None, own_line: str, linked: str, bare: str
) -> None:
    conn = _abroad(zone, own_line, linked, bare)
    assert _at_least_one(conn).outcome is not CheckOutcome.PASS
    assert _time(conn).outcome is not CheckOutcome.PASS
    # and the absence and "at most 0" still hold on it
    assert absence(conn).outcome is not CheckOutcome.PASS
    assert at_most_zero(conn).outcome is not CheckOutcome.PASS


@pytest.mark.parametrize("zone", ["America/Chicago", "America/Toronto", "America/Puerto_Rico"])
def test_a_bare_spelling_on_a_north_american_phone_still_folds(zone: str) -> None:
    conn = _abroad(zone, "+13125550000", "+15512345678", "5512345678")
    assert _at_least_one(conn).outcome is CheckOutcome.PASS
    assert _time(conn).outcome is CheckOutcome.PASS


@pytest.mark.parametrize("zone", ["America/Mexico_City", "Asia/Shanghai", None])
def test_both_written_with_plus_one_fold_on_any_phone(zone: str | None) -> None:
    conn = _abroad(zone, "+523312340000", "+15512345678", "+1 551 234 5678")
    assert _at_least_one(conn).outcome is CheckOutcome.PASS


def test_a_bare_key_also_on_a_source_abroad_never_folds() -> None:
    # account keys span sources: the same bare key on a second phone in Mexico City
    conn = _abroad("America/Chicago", "+13125550000", "+15512345678", "5512345678")
    conn.execute(
        "INSERT INTO sources VALUES ('p2', 'synthetic', 'full_extraction', 'file_system', 'g',"
        " '0', NULL, NULL, NULL, '2026-05-01T00:00:00Z')"
    )
    conn.execute(
        "INSERT INTO devices VALUES ('dev:p2', 'p2', 'x', 'phone', NULL, NULL,"
        " 'America/Mexico_City')"
    )
    conn.execute(
        "INSERT INTO accounts VALUES ('a:form2', 'p2', 'x', NULL, 'Native Messages',"
        " '5512345678', NULL)"
    )
    assert _at_least_one(conn).outcome is not CheckOutcome.PASS


def test_only_line_match_compares_numbers() -> None:
    # Validation overseer on 96c4722: the fold and the receiver guard each decided "the same
    # line" their own way. `line_match` is the one place; any other comparison of `number_of`
    # values (==, !=, in, not in) anywhere in core/ fails here.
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
            if fn.name == "line_match":
                continue
            for node in ast.walk(fn):
                if isinstance(node, ast.Compare) and any(
                    calls_number_of(x) for x in (node.left, *node.comparators)
                ):
                    found.append(f"{path}:{node.lineno} in {fn.name}")
    assert not found, found


# Claude duet review on 26a95cb: a count by direction read a received copy whose sender only
# spells the phone's own number another way as the owner's message (or call), though the
# sender and caller checks hold that row open.
BARE_OWN = "a:own:bare"


def _own_spelling_copy(direction: str, kind: str, length: int | None = 60) -> sqlite3.Connection:
    conn = build("Native Messages", "+19195550177")
    app = "SMS" if kind == "message" else "Phone"
    conn.execute(
        "INSERT INTO accounts VALUES (?, 'p1', 'x', NULL, ?, '9195550101', NULL)", (BARE_OWN, app)
    )
    if kind == "message":
        conn.execute(
            "INSERT INTO messages (id, source_id, locator, thread_id, sender_account_id,"
            " direction, ts_utc, body) VALUES ('m:own', 'p1', 'x', 't1', ?, ?,"
            " '2026-04-05T16:00:00Z', 'on my way')",
            (BARE_OWN, direction),
        )
        conn.execute(
            "INSERT INTO message_recipients (message_id, account_id) VALUES ('m:own', ?)",
            (LINKED,),
        )
    else:
        conn.execute(
            "INSERT INTO calls (id, source_id, locator, device_id, app, from_account_id,"
            " to_account_id, direction, ts_utc, duration_s) VALUES ('c:own', 'p1', 'x',"
            " 'dev:p1', 'Phone', ?, ?, ?, '2026-04-05T16:00:00Z', ?)",
            (BARE_OWN, LINKED, direction, length),
        )
    return conn


def _by_owner(conn: sqlite3.Connection, op: str, kind: str):
    by = {"sent_by": [OWNER]} if kind == "message" else {"called_by": [OWNER]}
    channels = ["call"] if kind == "call" else []
    return check(conn, "message_count", person_ids=[OWNER, Y], device_ids=["dev:p1"],
                 expected_count=1, count_op=op, window=APRIL, channels=channels,
                 **by)  # fmt: skip


# Anything but "outgoing" holds (Claude duet review on e8dfa66: "missed" passed after
# "incoming" was fixed, so the rule is an allow-list). The schema stores incoming, outgoing,
# missed (calls) and unknown; a row with no direction or a value added later is read the
# same way (test_a_direction_never_seen_still_holds).
# Calls are read over direction x stored length (0 s, a real length, none), so no row shape
# can hide behind another hold (validation overseer on e8dfa66).
NOT_OUTGOING = [("message", "incoming", None), ("message", "unknown", None)] + [
    ("call", direction, length)
    for direction in ("incoming", "missed", "unknown")
    for length in (0, 60, None)
]


@pytest.mark.parametrize(("kind", "direction", "length"), NOT_OUTGOING)
@pytest.mark.parametrize("op", ["ge", "eq"])
def test_a_received_copy_from_the_phones_own_number_counts_for_no_side(
    kind: str, direction: str, length: int | None, op: str
) -> None:
    r = _by_owner(_own_spelling_copy(direction, kind, length), op, kind)
    assert r.outcome is CheckOutcome.INCONCLUSIVE, r.detail
    if kind == "message":
        assert "did not log them as outgoing" in r.detail and "m:own" in r.detail


@pytest.mark.parametrize("direction", [None, "rejected", "blocked"])
def test_a_direction_never_seen_still_holds(direction: str | None) -> None:
    from core.audit.checks._common import CaseData, parties, received_by_own
    from core.contracts import AssumptionParams

    conn = _own_spelling_copy("incoming", "message")
    data = CaseData(conn)
    (owner,) = parties(data, AssumptionParams(person_ids=[OWNER]))
    (row,) = [r for r in messages_for_accounts(data, {BARE_OWN})]
    assert received_by_own(data, replace(row, direction=direction), owner)
    assert received_by_own(data, replace(row, direction="outgoing"), owner) is None


def test_the_sender_and_caller_checks_agree_on_such_a_copy() -> None:
    conn = _own_spelling_copy("unknown", "message")
    r = check(conn, "sender", quoted_text="on my way", person_ids=[OWNER])
    assert r.outcome is CheckOutcome.INCONCLUSIVE, r.detail
    conn = _own_spelling_copy("missed", "call")
    r = check(conn, "caller", person_ids=[OWNER, Y], device_ids=["dev:p1"], window=APRIL,
              channels=["call"], sent_by=[OWNER])  # fmt: skip
    assert r.outcome is CheckOutcome.INCONCLUSIVE, r.detail


@pytest.mark.parametrize(
    ("kind", "length"), [("message", None), ("call", 0), ("call", 60), ("call", None)]
)
def test_a_sent_copy_from_the_phones_own_number_counts_as_the_own_account_would(
    kind: str, length: int | None
) -> None:
    # the same row on the phone's own "+1" account gives the answer to match (a 0 s or
    # unknown-length call may be held on its own account too)
    copy = _own_spelling_copy("outgoing", kind, length)
    own = _own_spelling_copy("outgoing", kind, length)
    table, col = (
        ("messages", "sender_account_id") if kind == "message" else ("calls", "from_account_id")
    )
    own.execute(f"UPDATE {table} SET {col} = ? WHERE {col} = ?", (OWN, BARE_OWN))
    for op in ("ge", "eq"):
        r, ref = _by_owner(copy, op, kind), _by_owner(own, op, kind)
        assert r.outcome is ref.outcome, (op, r.detail, ref.detail)
    if kind == "message" or length == 60:
        assert _by_owner(copy, "ge", kind).outcome is CheckOutcome.PASS
