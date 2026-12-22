"""One Skype id, written "live:.cid.1a2b" in one store of a phone and "8:live:.cid.1a2b" in another:
the checks read both as the one account it is. Nothing else is read as one. Invented data."""

from __future__ import annotations

import sqlite3
from datetime import datetime as D

import pytest

from core.audit.checks._common import CaseData, key, resolve_handle
from core.contracts import CheckOutcome
from tests.checks.helpers import check, window
from tests.checks.test_unit import build

PASS, FAIL, OPEN = CheckOutcome.PASS, CheckOutcome.FAIL, CheckOutcome.INCONCLUSIVE
OWNER = "person:a"
ID = "live:.cid.1a2b"
NOON = window(D(2026, 3, 10, 11, 45), D(2026, 3, 10, 12, 16), "at about noon")


def skype(calls, app: str = "Skype", names=("Kay R", "Kay R")) -> sqlite3.Connection:
    """The phone p1 with calls (id, spelling "" or "8:", outgoing?, UTC time)."""
    conn = build()
    conn.executemany(
        "INSERT INTO accounts VALUES (?, 'p1', 'x', ?, ?, ?, ?)",
        [
            ("sk:own", "dev:p1", app, "live:.cid.9f9f", None),
            ("sk:", None, app, ID, names[0]),
            ("sk:8:", None, app, f"8:{ID}", names[1]),
        ],
    )
    for cid, spelling, out, ts in calls:
        a, b = "sk:own", f"sk:{spelling}"
        conn.execute(
            "INSERT INTO calls (id, source_id, locator, device_id, app, from_account_id,"
            " to_account_id, direction, ts_utc, duration_s) VALUES (?, 'p1', 'x', 'dev:p1', ?, ?,"
            " ?, ?, ?, 60)",
            (cid, app, *((a, b) if out else (b, a)), "outgoing" if out else "incoming", ts),
        )
    return conn


def call_check(conn, template, name="Kay R", app="Skype", win=NOON, **params):
    return check(conn, template, person_ids=[OWNER], handles=[name], window=win,
                 device_ids=["dev:p1"], channels=["call", app], **params)  # fmt: skip


def test_only_the_mark_before_a_live_id_on_skype_is_read_off():
    assert key("Skype", f"8:{ID}") == key("skype", ID)
    assert key("Skype", "8:alice") != key("Skype", "alice")  # not a "live:" id: left alone
    assert key("Skype", "28:live:x") != key("Skype", "live:x")
    assert key("Skype", "19:live:x") != key("Skype", "live:x")
    assert key("Skype", "8:8:live:x") != key("Skype", "live:x")
    assert key("Microsoft Teams", f"8:{ID}") != key("Microsoft Teams", ID)
    assert key("Skype", ID) != key("Microsoft Teams", ID)


def test_a_name_on_both_spellings_is_one_account():
    conn = skype([])
    party = resolve_handle(CaseData(conn), "Kay R", "Skype")
    assert party.keys == {("skype", ID)}
    # both spellings stay in what the check tells the reader
    assert [n.split(" (")[0] for n in party.notes] == [
        f'"Kay R" -> skype {ID}',
        f'"Kay R" -> skype 8:{ID}',
    ]


def test_two_names_on_the_two_spellings_are_one_account_not_two():
    conn = skype([], names=("Kay R", "Kay Reed"))
    r = check(conn, "same_account", channels=["Skype"], handles=["Kay R", "Kay Reed"])
    assert r.outcome is PASS


@pytest.mark.parametrize("spelling", ["", "8:"])
def test_a_call_under_either_spelling_is_found(spelling):
    conn = skype([("call:1", spelling, True, "2026-03-10T16:00:00Z")])
    r = call_check(conn, "record_time")
    assert r.outcome is PASS and r.record_ids == ("call:1",), r.detail


def test_two_people_of_one_name_stay_two():
    conn = skype([("call:1", "", True, "2026-03-10T16:00:00Z")])
    conn.execute("UPDATE accounts SET identifier = '8:live:.cid.7777' WHERE id = 'sk:8:'")
    assert call_check(conn, "record_time").outcome is OPEN


def test_one_call_kept_under_both_spellings_is_not_counted_as_two():
    # the phone's own call list and Skype each keep the call, seconds apart
    conn = skype(
        [
            ("call:1", "", True, "2026-03-10T16:00:00Z"),
            ("call:2", "8:", True, "2026-03-10T16:00:07Z"),
        ]
    )
    for n in (1, 2):
        r = call_check(conn, "message_count", expected_count=n, count_op="eq")
        assert r.outcome is OPEN, r.detail


def test_an_absence_named_by_one_spelling_sees_a_call_under_the_other():
    conn = skype([("call:1", "8:", False, "2026-03-10T16:00:00Z")])
    r = check(conn, "no_contact", person_ids=[OWNER], account_ids=["sk:"], window=NOON,
              channels=["Skype"], device_ids=["dev:p1"])  # fmt: skip
    assert r.outcome is FAIL
