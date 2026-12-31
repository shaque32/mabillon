"""The number-forms hold reads both ways, and the caller check has it too (Grok review on
#323 ff75ce0). A party whose own linked account writes its number in a form `number_of` does
not read ("tel:+1...", ";ext=", a pause, slashes, seven digits, another script's digits) still
gives `other_forms` its number, so an absence or an "at most 0" count never passes over a row
on the plain spelling. A call on a form of a party's number holds the caller check's pass and
fail open, and the finding names it. Every value is invented."""

from datetime import datetime as D

import pytest

from core.audit.checks._common import Account, _party_numbers
from core.contracts import CheckOutcome
from tests.checks.helpers import check, someone_elses, window
from tests.checks.test_number_forms import (
    APRIL,
    FORM,
    LINKED,
    OWN,
    OWNER,
    Y,
    _add,
    at_most_zero,
    build,
)

UNFOLDED_OWN = [
    "tel:+19195550102",
    "+19195550102;ext=4",
    "sip:+19195550102@carrier.example",
    "9195550102,,1",
    "919/555/0102",
    "5550102",
    "555-0102",
    "tel:919-555-0102",
    "001 919 555 0102",
    "+1 919 555 0102 x4",
    "\u0669\u0661\u0669\u0665\u0665\u0665\u0660\u0661\u0660\u0662",  # Arabic-Indic digits
]


@pytest.mark.parametrize("own", UNFOLDED_OWN)
@pytest.mark.parametrize("row", ["+19195550102", "9195550102"])
def test_a_party_linked_only_to_an_unfolded_form_still_holds_the_plain_spelling(
    own: str, row: str
) -> None:
    conn = build("Native Messages", row)  # the April 5 message is on the plain spelling
    conn.execute("UPDATE accounts SET identifier = ? WHERE id = ?", (own, LINKED))
    r = check(conn, "no_contact", person_ids=[OWNER, Y], window=APRIL)
    assert r.outcome is not CheckOutcome.PASS, (own, row, r.detail)
    c = at_most_zero(conn)
    assert c.outcome is not CheckOutcome.PASS, (own, row, c.detail)


@pytest.mark.parametrize("own", UNFOLDED_OWN)
def test_another_number_beside_an_unfolded_own_form_still_passes(own: str) -> None:
    conn = someone_elses(build("Native Messages", "+19195550177"), FORM)
    conn.execute("UPDATE accounts SET identifier = ? WHERE id = ?", (own, LINKED))
    r = check(conn, "no_contact", person_ids=[OWNER, Y], window=APRIL)
    assert r.outcome is CheckOutcome.PASS, (own, r.detail)


@pytest.mark.parametrize(
    ("ident", "ten"),
    [
        ("tel:+1-919-555-0102 x12", "9195550102"),
        ("919-555-0102 ext. 7", "9195550102"),
        ("+19195550102:5060", "9195550102"),
        ("1-919-555-0102/2", "9195550102"),
        ("001 919 555 0102", "9195550102"),
        ("+449195550102", "9195550102"),  # the run is there, so it holds (loose on purpose)
    ],
)
def test_a_partys_own_account_gives_every_ten_digit_run(ident: str, ten: str) -> None:
    _, tens, locals_ = _party_numbers(Account("a", "p1", None, "Native Messages", ident, None))
    assert ten in tens and ten[-7:] in locals_


@pytest.mark.parametrize("ident", ["user123", "123", "SMITH", "4567"])
def test_a_short_code_or_a_name_gives_no_number(ident: str) -> None:
    digits, tens, locals_ = _party_numbers(Account("a", "p1", None, "Native Messages", ident, None))
    assert len(digits) < 7 and not tens


def test_seven_digits_with_no_area_code_give_local_numbers_only() -> None:
    _, tens, locals_ = _party_numbers(
        Account("a", "p1", None, "Native Messages", "5550102p4", None)
    )
    assert not tens and "5550102" in locals_


# ------------------------------------------------------------------- the caller check
NOON = window(D(2026, 4, 5, 10, 45), D(2026, 4, 5, 11, 15), "about 11 a.m. on April 5")
CALL_FORMS = [
    ("unknown", "5550102"),
    ("unknown", "tel:+19195550102"),
    ("WhatsApp", "19195550102@s.whatsapp.net"),
    ("unknown", "+449195550102"),
]


def _call(conn, cid: str, frm: str, to: str, direction: str, ts: str) -> None:
    conn.execute(
        "INSERT INTO calls (id, source_id, locator, device_id, app, from_account_id,"
        " to_account_id, direction, ts_utc, duration_s) VALUES (?, 'p1', 'x', 'dev:p1',"
        " 'unknown', ?, ?, ?, ?, 40)",
        (cid, frm, to, direction, ts),
    )


def _caller(conn, by: str):
    return check(conn, "caller", person_ids=[OWNER, Y], device_ids=["dev:p1"], window=NOON,
                 channels=["call"], sent_by=[by])  # fmt: skip


@pytest.mark.parametrize(("app", "ident"), CALL_FORMS)
def test_a_call_on_a_form_of_a_partys_number_holds_the_caller_both_ways(
    app: str, ident: str
) -> None:
    conn = build("Native Messages", "+19195550177")
    _call(conn, "c:out", OWN, LINKED, "outgoing", "2026-04-05T15:00:00Z")
    # the owner placed the one call between them: a pass, and the other way a fail
    assert _caller(conn, OWNER).outcome is CheckOutcome.PASS
    assert _caller(conn, Y).outcome is CheckOutcome.FAIL
    conn.execute("INSERT INTO accounts VALUES ('a:cf', 'p1', 'x', NULL, ?, ?, NULL)", (app, ident))
    # an incoming call from a form of Y's number five minutes later may be the claimed one
    _call(conn, "c:form", "a:cf", OWN, "incoming", "2026-04-05T15:05:00Z")
    for by in (OWNER, Y):
        r = _caller(conn, by)
        assert r.outcome is CheckOutcome.INCONCLUSIVE, (ident, by, r.detail)
        assert "c:form" in r.record_ids and ident.split("@")[0] in r.detail, r.detail
        assert "placed the other way" in r.detail


def test_a_call_on_another_number_does_not_hold_the_caller() -> None:
    conn = build("Native Messages", "+19195550177")
    _call(conn, "c:out", OWN, LINKED, "outgoing", "2026-04-05T15:00:00Z")
    conn.execute(
        "INSERT INTO accounts VALUES ('a:cf', 'p1', 'x', NULL, 'unknown', '5550177', NULL)"
    )
    _call(conn, "c:form", "a:cf", OWN, "incoming", "2026-04-05T15:05:00Z")
    assert _caller(conn, OWNER).outcome is CheckOutcome.PASS


def test_only_a_call_on_a_form_says_no_call_names_both_sides() -> None:
    conn = build("Native Messages", "+19195550177")
    conn.execute(
        "INSERT INTO accounts VALUES ('a:cf', 'p1', 'x', NULL, 'unknown', '5550102', NULL)"
    )
    _call(conn, "c:form", "a:cf", OWN, "incoming", "2026-04-05T15:05:00Z")
    r = _caller(conn, OWNER)
    assert r.outcome is CheckOutcome.INCONCLUSIVE, r.detail
    assert "No call between them in the window names both sides" in r.detail


# ------------------------------------------- the time check reads the hold both ways too
@pytest.mark.parametrize("own", ["tel:+19195550102", "5550102", "001 919 555 0102"])
def test_time_does_not_fail_beside_a_copy_on_the_plain_spelling_of_an_unfolded_own_form(
    own: str,
) -> None:
    # Y's linked account is written "tel:+1..."; the copy inside the window is on the plain
    # "+1..." spelling, and Y's own copy is outside it. Without the hold both ways the copy
    # outside alone made the time check FAIL.
    conn = build("Native Messages", "+19195550102")
    conn.execute("UPDATE accounts SET identifier = ? WHERE id = ?", (own, LINKED))
    _add(conn, "m:own", LINKED, "2026-04-20T15:00:00Z", "meet at the dock")
    r = check(
        conn,
        "record_time",
        quoted_text="meet at the dock",
        person_ids=[OWNER, Y],
        window=window(D(2026, 4, 5), D(2026, 4, 6), "on April 5"),
    )
    assert r.outcome is CheckOutcome.INCONCLUSIVE, r.detail
    assert "m:apr5" in r.record_ids


# ------------------------------- a linked spelling built from parts, not from a list
# (validation overseer on f26c12b: every list of separators missed one; the hold reads digit
# runs). Each linked spelling is prefix + number + suffix, the number split by a separator.
PREFIXES = ["", "+1", "1-", "tel:", "tel:+1", "001 ", "sip:+1"]
SEPARATORS = ["", " ", "-", ".", "/", "\u00a0"]
SUFFIXES = ["", ";ext=4", "x4", "p4", "w4", ",,1", "*4", ":5060", " (2)", " line 2", " opt 3",
            "/2", " then 4", " / +1 919 555 0199", "@carrier.example"]  # fmt: skip


def _spelled(prefix: str, sep: str, suffix: str) -> str:
    return f"{prefix}{sep.join(['919', '555', '0102'])}{suffix}"


@pytest.mark.parametrize("suffix", SUFFIXES)
@pytest.mark.parametrize("prefix", PREFIXES)
def test_a_linked_spelling_built_from_parts_never_lets_the_plain_row_pass(
    prefix: str, suffix: str
) -> None:
    for sep in SEPARATORS:
        own = _spelled(prefix, sep, suffix)
        for row in ("+19195550102", "9195550102", "5550102"):
            conn = build("Native Messages", row)
            conn.execute("UPDATE accounts SET identifier = ? WHERE id = ?", (own, LINKED))
            r = check(conn, "no_contact", person_ids=[OWNER, Y], window=APRIL)
            assert r.outcome is not CheckOutcome.PASS, (own, row, r.detail)
            assert at_most_zero(conn).outcome is not CheckOutcome.PASS, (own, row)


@pytest.mark.parametrize("prefix", PREFIXES)
def test_a_linked_spelling_built_from_parts_holds_nothing_for_another_number(
    prefix: str,
) -> None:
    for sep in SEPARATORS:
        for suffix in ("", ";ext=4", "p4", ":5060"):
            own = _spelled(prefix, sep, suffix)
            conn = someone_elses(build("Native Messages", "+12125550177"), FORM)
            conn.execute("UPDATE accounts SET identifier = ? WHERE id = ?", (own, LINKED))
            r = check(conn, "no_contact", person_ids=[OWNER, Y], window=APRIL)
            assert r.outcome is CheckOutcome.PASS, (own, r.detail)


def test_the_runtime_guard_holds_where_a_partys_digits_give_no_number(monkeypatch) -> None:
    # by the run rule a party account of seven digits or more always gives a number; if it
    # ever gives none, every account of seven digits or more holds instead of "no number"
    import core.audit.checks._common as common

    # another number, a third person's: passes on its own
    conn = someone_elses(build("Native Messages", "+12125550177"), FORM)
    assert check(conn, "no_contact", person_ids=[OWNER, Y], window=APRIL).outcome is (
        CheckOutcome.PASS
    )
    monkeypatch.setattr(common, "_party_numbers", lambda acc: ("9195550102", set(), set()))
    r = check(conn, "no_contact", person_ids=[OWNER, Y], window=APRIL)
    assert r.outcome is not CheckOutcome.PASS, r.detail


@pytest.mark.parametrize("prefix", ["", "tel:", "p:", "Home "])
@pytest.mark.parametrize("joiner", [" or ", " / ", " and ", "; alt "])
def test_a_local_number_beside_a_second_full_number_still_holds(prefix: str, joiner: str) -> None:
    # "555-0102 or 2125550188": the field holds a ten, and the local seven beside it is read
    # on its own too (validation overseer run 3 on 625ce28)
    for local in ("555-0102", "5550102", "555 0102"):
        own = f"{prefix}{local}{joiner}2125550188"
        conn = build("Native Messages", "+19195550102")
        conn.execute("UPDATE accounts SET identifier = ? WHERE id = ?", (own, LINKED))
        r = check(conn, "no_contact", person_ids=[OWNER, Y], window=APRIL)
        assert r.outcome is not CheckOutcome.PASS, (own, r.detail)
        assert at_most_zero(conn).outcome is not CheckOutcome.PASS, own


# ------------------------------------------------- a call's length (time check, policy P1)
# Claude duet review on 26a95cb: the length fail read only the calls between the two sides,
# so a call of the right length on another spelling of the party's number was never seen
# and the time check FAILED, while the caller and count checks hold that row open.
PARTY = "a:x"
LENGTH_FORMS = [
    ("tel:+19195550102", "America/New_York"),
    ("+1 919 555 0102;ext=4", "America/New_York"),
    ("9195550102", None),  # bare on a phone with no zone: held
]


def _timed_call(conn, cid: str, frm: str, dur: int) -> None:
    conn.execute(
        "INSERT INTO calls (id, source_id, locator, device_id, app, from_account_id,"
        " to_account_id, direction, ts_utc, duration_s) VALUES (?, 'p1', 'x', 'dev:p1',"
        " 'Phone', ?, ?, 'incoming', '2026-04-05T15:00:00Z', ?)",
        (cid, frm, OWN, dur),
    )


def _length_case(form: str, zone: str | None):
    conn = build("Native Messages", "+19195550177")
    conn.execute("UPDATE devices SET timezone = ?", (zone,))
    conn.executemany(
        "INSERT INTO accounts VALUES (?, 'p1', 'x', NULL, 'Phone', ?, NULL)",
        [(PARTY, "+19195550102"), ("a:xform", form)],
    )
    _timed_call(conn, "c1", PARTY, 30)  # between the sides, the wrong length
    _timed_call(conn, "c2", "a:xform", 240)  # on another spelling, the length claimed
    return conn


def _length(conn, two: bool):
    sides = {"person_ids": [OWNER], "account_ids": [PARTY]} if two else {"account_ids": [PARTY]}
    return check(conn, "record_time", duration_s=(200, 300), device_ids=["dev:p1"],
                 window=NOON, channels=["call"], **sides)  # fmt: skip


@pytest.mark.parametrize("two", [True, False], ids=["owner and number", "number and phone"])
@pytest.mark.parametrize(("form", "zone"), LENGTH_FORMS)
def test_a_call_of_the_claimed_length_on_another_spelling_keeps_the_length_open(
    form: str, zone: str | None, two: bool
) -> None:
    r = _length(_length_case(form, zone), two)
    assert r.outcome is CheckOutcome.INCONCLUSIVE, (form, r.detail)
    assert r.record_ids == ("c2",) and "do not read as the same number" in r.detail


@pytest.mark.parametrize("two", [True, False], ids=["owner and number", "number and phone"])
def test_a_call_on_another_number_does_not_keep_the_length_open(two: bool) -> None:
    r = _length(_length_case("tel:+19195550177", "America/New_York"), two)
    assert r.outcome is CheckOutcome.FAIL, r.detail
    assert r.record_ids == ("c1",)
