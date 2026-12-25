"""Message services and call kinds in the checks (contracts and schema 0.10.0). Every value is
invented. A stated service or kind is read; one the source did not give never counts toward a
stated one, and holds a count or an absence open (fail closed)."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime as D

import pytest

from core.audit.assumptions import instantiate
from core.audit.retrieval import query_for, search
from core.contracts import CheckOutcome
from core.db import apply_schema, connect
from core.hypotheses import explain
from core.ingest.cellebrite_common import APPS_READ_KEY
from tests.checks.helpers import check, stipulate, text, window

A = "person:a"
NM = "Native Messages"
MARCH = window(D(2026, 3, 1), D(2026, 4, 1), "in March")


def day(n: int):
    return window(D(2026, 3, n), D(2026, 3, n + 1), f"on March {n}")


def build() -> sqlite3.Connection:
    conn = connect(":memory:")
    apply_schema(conn)
    conn.execute(
        "INSERT INTO sources VALUES ('p1', 'leapp', 'full_extraction', 'file_system', 'f',"
        " '0', NULL, NULL, NULL, '2026-05-01T00:00:00Z')"
    )
    conn.execute("INSERT INTO devices VALUES ('dev:p1', 'p1', 'x', 'phone', NULL, NULL, ?)",
                 ("America/New_York",))  # fmt: skip
    conn.executemany(
        "INSERT INTO accounts VALUES (?, 'p1', 'x', ?, ?, ?, NULL)",
        [
            ("a:own", "dev:p1", NM, "+15550000001"),
            ("a:x", None, NM, "+15550000009"),
            ("c:own", "dev:p1", "unknown", "+15550000001"),
            ("c:x", None, "unknown", "+15550000009"),
        ],
    )
    conn.execute(f"INSERT INTO threads VALUES ('t1', 'p1', 'x', NULL, '{NM}', NULL)")
    for mid, sender, to, ts, body, service in [
        ("msg:p1:1", "a:own", "a:x", "2026-02-01T12:00:00Z", "start of data", "imessage"),
        ("msg:p1:2", "a:x", "a:own", "2026-03-10T15:00:00Z", "see you at noon", "imessage"),
        ("msg:p1:3", "a:own", "a:x", "2026-03-11T15:00:00Z", "ok then", "sms"),
        ("msg:p1:9", "a:own", "a:x", "2026-04-30T12:00:00Z", "end of data", "imessage"),
    ]:
        conn.execute(
            "INSERT INTO messages (id, source_id, locator, thread_id, sender_account_id,"
            " direction, ts_utc, body) VALUES (?, 'p1', 'x', 't1', ?, 'unknown', ?, ?)",
            (mid, sender, ts, body),
        )
        conn.execute(
            "INSERT INTO message_recipients (message_id, account_id) VALUES (?, ?)", (mid, to)
        )
        conn.execute("INSERT INTO message_services VALUES (?, ?, 'raw')", (mid, service))
    for cid, frm, to, ts, kind in [
        ("call:p1:1", "c:own", "c:x", "2026-03-12T15:00:00Z", "voice"),
        ("call:p1:2", "c:x", "c:own", "2026-03-13T15:00:00Z", "video"),
        ("call:p1:3", "c:own", "c:x", "2026-03-14T15:00:00Z", None),
        # the phone's own side left blank, as an iOS call log writes an outgoing call
        ("call:p1:6", None, "c:x", "2026-03-15T15:00:00Z", "voice"),
    ]:
        conn.execute(
            "INSERT INTO calls (id, source_id, locator, device_id, app, from_account_id,"
            " to_account_id, direction, ts_utc, duration_s) VALUES (?, 'p1', 'x', 'dev:p1',"
            " 'unknown', ?, ?, ?, ?, 60)",
            (cid, frm, to, "outgoing" if frm != "c:x" else "incoming", ts),
        )
        if kind:
            conn.execute("INSERT INTO call_kinds VALUES (?, ?, 'raw')", (cid, kind))
    stipulate(conn, A, "Ay", "dev:p1")
    return conn


def msgs(**extra):
    return {"person_ids": [A], "account_ids": ["a:x"], **extra}


def calls(**extra):
    return {"person_ids": [A], "account_ids": ["c:x"], "channels": ["call"], **extra}


def count(conn, n: int, op: str = "eq", **params):
    return check(conn, "message_count", device_ids=["dev:p1"], expected_count=n, count_op=op,
                 **params)  # fmt: skip


def unset(conn: sqlite3.Connection, table: str, rid: str) -> sqlite3.Connection:
    col = "message_id" if table == "message_services" else "call_id"
    conn.execute(f"DELETE FROM {table} WHERE {col} = ?", (rid,))  # noqa: S608
    return conn


# ---------------------------------------------------------------- services


def test_a_count_on_a_service_counts_only_messages_stored_as_it() -> None:
    assert count(build(), 1, window=MARCH, **msgs(channels=["imessage"])).outcome is (
        CheckOutcome.PASS
    )
    assert count(build(), 1, window=MARCH, **msgs(channels=["sms"])).outcome is CheckOutcome.PASS
    # with no service named, the app reads both
    assert count(build(), 2, window=MARCH, **msgs(channels=[NM])).outcome is CheckOutcome.PASS


def test_a_message_with_no_stored_service_holds_an_exact_count_open_but_not_a_floor() -> None:
    conn = unset(build(), "message_services", "msg:p1:3")
    r = count(conn, 1, window=MARCH, **msgs(channels=["imessage"]))
    assert r.outcome is CheckOutcome.INCONCLUSIVE, text(r)
    assert "msg:p1:3" in r.record_ids and "no message service stored" in text(r)
    conn = unset(build(), "message_services", "msg:p1:3")
    assert count(conn, 1, "ge", window=MARCH, **msgs(channels=["imessage"])).outcome is (
        CheckOutcome.PASS
    )


def test_a_copy_that_may_be_on_the_service_joins_counted_rows_into_one_message() -> None:
    # "ok" stored as iMessage at 0 and 3 seconds, and an "ok" of no stored service at 1
    # second between them: the three may be one message, so "exactly one" is held open, not
    # failed (CodeRabbit on #289)
    conn = build()
    for i, sec in enumerate((0, 1, 3)):
        mid = f"msg:p1:ok{i}"
        conn.execute(
            "INSERT INTO messages (id, source_id, locator, thread_id, sender_account_id,"
            " direction, ts_utc, body) VALUES (?, 'p1', 'x', 't1', 'a:own', 'unknown', ?, 'ok')",
            (mid, f"2026-03-20T15:00:0{sec}Z"),
        )
        conn.execute(
            "INSERT INTO message_recipients (message_id, account_id) VALUES (?, 'a:x')", (mid,)
        )
        if sec != 1:
            conn.execute("INSERT INTO message_services VALUES (?, 'imessage', 'raw')", (mid,))
    r = count(conn, 1, window=day(20), **msgs(channels=["imessage"]))
    assert r.outcome is CheckOutcome.INCONCLUSIVE, text(r)


def test_an_app_named_for_a_service_is_that_service_only_when_named_as_the_app() -> None:
    # an AXIOM "SMS" app holds MMS too: under the service 'sms' its rows with no stored
    # service are only possible, never counted; named as the app "SMS" they are the app's
    conn = build()
    conn.execute("INSERT INTO accounts VALUES ('s:x', 'p1', 'x', NULL, 'SMS', '+15550000009',"
                 " NULL)")  # fmt: skip
    conn.execute("INSERT INTO accounts VALUES ('s:own', 'p1', 'x', 'dev:p1', 'SMS',"
                 " '+15550000001', NULL)")  # fmt: skip
    conn.execute("INSERT INTO threads VALUES ('t2', 'p1', 'x', NULL, 'SMS', NULL)")
    conn.execute(
        "INSERT INTO messages (id, source_id, locator, thread_id, sender_account_id, direction,"
        " ts_utc, body) VALUES ('msg:p1:s1', 'p1', 'x', 't2', 's:own', 'unknown',"
        " '2026-03-21T15:00:00Z', 'picture')"
    )
    conn.execute(
        "INSERT INTO message_recipients (message_id, account_id) VALUES ('msg:p1:s1', 's:x')"
    )
    params = {"person_ids": [A], "account_ids": ["a:x", "s:x"]}
    r = count(conn, 1, window=day(21), **params, channels=["sms"])
    assert r.outcome is CheckOutcome.INCONCLUSIVE, text(r)
    assert "msg:p1:s1" in r.record_ids
    r = count(conn, 1, window=day(21), **params, channels=["SMS"])
    assert r.outcome is CheckOutcome.PASS, text(r)


def _on_app(conn: sqlite3.Connection, app: str, mid: str, ts: str, body: str = "hi") -> None:
    """A message between the phone and a:x on a thread of `app`, of no stored service."""
    tid = f"t:{app}"
    conn.execute("INSERT OR IGNORE INTO threads VALUES (?, 'p1', 'x', NULL, ?, NULL)", (tid, app))
    conn.execute(
        "INSERT INTO messages (id, source_id, locator, thread_id, sender_account_id, direction,"
        " ts_utc, body) VALUES (?, 'p1', 'x', ?, 'a:own', 'unknown', ?, ?)",
        (mid, tid, ts, body),
    )
    conn.execute("INSERT INTO message_recipients (message_id, account_id) VALUES (?, 'a:x')",
                 (mid,))  # fmt: skip


@pytest.mark.parametrize("app", ["Messages", "Text Messages", "unknown", "com.apple.MobileSMS"])
def test_a_message_of_no_stored_service_on_any_phone_like_app_holds_a_service_count_open(
    app: str,
) -> None:
    # Two messages of no stored service on an app not known to be a third-party one may be
    # iMessages: "at most 1" and "exactly 0" iMessages on March 22 never pass (Grok on #289).
    conn = build()
    _on_app(conn, app, "msg:p1:u1", "2026-03-22T15:00:00Z")
    _on_app(conn, app, "msg:p1:u2", "2026-03-22T16:00:00Z")
    for n, op in ((1, "le"), (0, "eq")):
        r = count(conn, n, op, window=day(22), **msgs(channels=["imessage"]))
        assert r.outcome is CheckOutcome.INCONCLUSIVE, text(r)
    r = check(conn, "no_contact", window=day(22), **msgs(channels=["imessage"]))
    assert r.outcome is CheckOutcome.INCONCLUSIVE, text(r)


def test_a_message_on_a_known_third_party_app_is_never_on_a_phone_service() -> None:
    conn = build()
    _on_app(conn, "WhatsApp", "msg:p1:w1", "2026-03-22T15:00:00Z")
    r = count(conn, 0, window=day(22), **msgs(channels=["imessage"]))
    assert r.outcome is CheckOutcome.PASS, text(r)


def _ios_sms(conn: sqlite3.Connection, raw: str | None) -> sqlite3.Connection:
    """msg:p1:3 stored as SMS by the source's own word (iLEAPP's "SMS", which iOS writes for an
    MMS too), or by a table that holds only SMS (raw NULL)."""
    conn.execute("UPDATE message_services SET raw = ? WHERE message_id = 'msg:p1:3'", (raw,))
    return conn


def test_an_ios_sms_row_may_be_an_mms_so_it_never_counts_as_sms_for_certain() -> None:
    # Grok review on #289: iOS writes "SMS" for an MMS too
    for op in ("eq", "le"):
        r = count(_ios_sms(build(), "SMS"), 1, op, window=MARCH, **msgs(channels=["sms"]))
        assert r.outcome is CheckOutcome.INCONCLUSIVE and "msg:p1:3" in r.record_ids, text(r)
    r = count(_ios_sms(build(), "SMS"), 1, "ge", window=MARCH, **msgs(channels=["sms"]))
    assert r.outcome is not CheckOutcome.PASS, text(r)
    r = check(_ios_sms(build(), "SMS"), "no_contact", window=day(11), **msgs(channels=["sms"]))
    assert r.outcome is CheckOutcome.INCONCLUSIVE, text(r)
    q = {"quoted_text": "ok then", "person_ids": [A], "device_ids": ["dev:p1"]}
    r = check(_ios_sms(build(), "SMS"), "sender", channels=["sms"], **q)
    assert r.outcome is CheckOutcome.INCONCLUSIVE, text(r)
    # and an MMS claim holds open on it as before
    r = count(_ios_sms(build(), "SMS"), 0, window=MARCH, **msgs(channels=["mms"]))
    assert r.outcome is CheckOutcome.INCONCLUSIVE, text(r)


def test_an_sms_row_from_a_table_of_sms_only_counts_as_sms() -> None:
    # ALEAPP's SMS table holds only SMS: the service is stored with no source word (raw NULL)
    r = count(_ios_sms(build(), None), 1, window=MARCH, **msgs(channels=["sms"]))
    assert r.outcome is CheckOutcome.PASS, text(r)
    r = check(_ios_sms(build(), None), "no_contact", window=day(11), **msgs(channels=["sms"]))
    assert r.outcome is CheckOutcome.FAIL, text(r)
    # named as the app too, an iOS "SMS" row is that app's message (no service reading needed)
    r = count(_ios_sms(build(), "SMS"), 2, window=MARCH, **msgs(channels=["sms", NM]))
    assert r.outcome is CheckOutcome.PASS, text(r)


def test_the_weekday_check_holds_open_beside_a_message_that_may_be_on_the_service() -> None:
    # "see you tuesday" stored as iMessage on Friday March 6 points to Tuesday March 10; the
    # same words of no stored service on Wednesday March 11 point to March 17 (Grok on #289)
    conn = build()
    conn.execute(
        "INSERT INTO messages (id, source_id, locator, thread_id, sender_account_id, direction,"
        " ts_utc, body) VALUES ('msg:p1:d1', 'p1', 'x', 't1', 'a:own', 'unknown',"
        " '2026-03-06T15:00:00Z', 'see you tuesday')"
    )
    conn.execute("INSERT INTO message_recipients VALUES ('msg:p1:d1', 'a:x', NULL)")
    conn.execute("INSERT INTO message_services VALUES ('msg:p1:d1', 'imessage', 'iMessage')")
    q = msgs(quoted_text="see you tuesday", channels=["imessage"], device_ids=["dev:p1"])
    assert check(conn, "weekday_date", window=day(10), **q).outcome is CheckOutcome.PASS
    _on_app(conn, NM, "msg:p1:d2", "2026-03-11T15:00:00Z", "see you tuesday")
    r = check(conn, "weekday_date", window=day(10), **q)
    assert r.outcome is CheckOutcome.INCONCLUSIVE and "msg:p1:d2" in r.record_ids, text(r)


@pytest.mark.parametrize(
    ("stored", "channel"),
    [(("sms", "SMS"), "sms"), (None, "imessage")],  # an iOS "SMS"; no stored service
)
def test_the_weekday_check_never_passes_on_messages_only_maybe_on_the_channel(
    stored: tuple[str, str] | None, channel: str
) -> None:
    # Grok round 2 on #289: the only copy points to the claimed day, but the source does not
    # say it went by the channel, so the day is right and the channel open
    conn = build()
    _on_app(conn, NM, "msg:p1:d3", "2026-03-06T15:00:00Z", "see you tuesday")
    if stored:
        conn.execute("INSERT INTO message_services VALUES ('msg:p1:d3', ?, ?)", stored)
    q = msgs(quoted_text="see you tuesday", channels=[channel], device_ids=["dev:p1"])
    r = check(conn, "weekday_date", window=day(10), **q)
    assert r.outcome is CheckOutcome.INCONCLUSIVE and "certain" in text(r), text(r)
    # named as the app, the same message passes
    q = msgs(quoted_text="see you tuesday", channels=[NM], device_ids=["dev:p1"])
    assert check(conn, "weekday_date", window=day(10), **q).outcome is CheckOutcome.PASS


def test_same_account_on_a_service_finds_the_account_on_native_messages() -> None:
    # same_account 1.0.2 (Grok on #289): 'imessage' finds a handle's account on "Native
    # Messages", where the phone keeps its iMessages
    conn = build()
    conn.execute("UPDATE accounts SET display_name = 'Nick N' WHERE id = 'a:x'")
    conn.execute("UPDATE threads SET title = 'northstar' WHERE id = 't1'")
    r = check(conn, "same_account", handles=["Nick N", "northstar"], channels=["imessage"])
    assert r.outcome is CheckOutcome.PASS, text(r)
    # the same number saved as a contact is in the phone-number space: one line on two apps
    # is not two accounts, so the check holds open rather than failing
    conn.execute("INSERT INTO contacts (id, source_id, locator, name, identifier) VALUES"
                 " ('contact:p1:1', 'p1', 'x', 'Nick Z', '+15550000009')")  # fmt: skip
    r = check(conn, "same_account", handles=["Nick N", "Nick Z"], channels=["imessage"])
    assert r.outcome is CheckOutcome.INCONCLUSIVE, text(r)
    # on an app of its own a name is looked for there only
    r = check(conn, "same_account", handles=["Nick N", "northstar"], channels=["WhatsApp"])
    assert r.outcome is CheckOutcome.INCONCLUSIVE, text(r)


def test_an_absence_on_a_service_passes_over_another_service_and_fails_on_its_own() -> None:
    r = check(build(), "no_contact", window=day(11), **msgs(channels=["imessage"]))
    assert r.outcome is CheckOutcome.PASS, text(r)
    r = check(build(), "no_contact", window=day(11), **msgs(channels=["sms"]))
    assert r.outcome is CheckOutcome.FAIL and r.record_ids == ("msg:p1:3",), text(r)


@pytest.mark.parametrize(
    ("stored", "channel"),
    [
        (None, "imessage"),  # the source did not say
        ("mms", "sms"),  # an SMS may be an MMS, and the reverse
        ("sms", "mms"),
    ],
)
def test_an_absence_is_held_open_by_a_message_that_may_be_on_the_service(
    stored: str | None, channel: str
) -> None:
    conn = unset(build(), "message_services", "msg:p1:3")
    if stored:
        conn.execute("INSERT INTO message_services VALUES ('msg:p1:3', ?, NULL)", (stored,))
    r = check(conn, "no_contact", window=day(11), **msgs(channels=[channel]))
    assert r.outcome is CheckOutcome.INCONCLUSIVE and "msg:p1:3" in r.record_ids, text(r)


def test_a_case_made_before_the_tables_reads_every_service_as_unknown() -> None:
    conn = build()
    conn.execute("DROP TABLE message_services")
    r = check(conn, "no_contact", window=day(11), **msgs(channels=["imessage"]))
    assert r.outcome is CheckOutcome.INCONCLUSIVE, text(r)
    assert count(conn, 1, window=MARCH, **msgs(channels=["imessage"])).outcome is (
        CheckOutcome.INCONCLUSIVE
    )


def test_a_service_no_stored_message_holds_gives_an_absence_no_pass() -> None:
    r = check(build(), "no_contact", window=day(11), **msgs(channels=["rcs"]))
    assert r.outcome is CheckOutcome.INCONCLUSIVE
    assert "no rcs records at all" in text(r)


def test_a_service_held_only_by_copies_is_a_source_with_none() -> None:
    # an RCS row that is a numbered copy inside another record is no RCS record of the source
    # (counted with copies left out, by source: Claude review on #289)
    conn = build()
    conn.execute(
        "INSERT INTO messages (id, source_id, locator, thread_id, sender_account_id, direction,"
        " ts_utc, body) VALUES ('msg:p1:c1', 'p1', 'x/Embedded[1]', 't1', 'a:own', 'unknown',"
        " '2026-03-05T15:00:00Z', 'fwd')"
    )
    conn.execute("INSERT INTO message_services VALUES ('msg:p1:c1', 'rcs', 'raw')")
    r = check(conn, "no_contact", window=day(11), **msgs(channels=["rcs"]))
    assert r.outcome is CheckOutcome.INCONCLUSIVE
    assert "no rcs records at all" in text(r)


def test_the_sender_check_reads_the_service_and_holds_an_unknown_one_open() -> None:
    q = {"quoted_text": "ok then", "person_ids": [A], "device_ids": ["dev:p1"]}
    assert check(build(), "sender", channels=["sms"], **q).outcome is CheckOutcome.PASS
    assert check(build(), "sender", channels=["imessage"], **q).outcome is (
        CheckOutcome.INCONCLUSIVE
    )
    conn = unset(build(), "message_services", "msg:p1:3")
    r = check(conn, "sender", channels=["sms"], **q)
    assert r.outcome is CheckOutcome.INCONCLUSIVE and "may have" in text(r), text(r)


def test_the_time_check_never_fails_beside_a_copy_that_may_be_on_the_service() -> None:
    q = msgs(quoted_text="ok then", channels=["sms"])
    assert check(build(), "record_time", window=day(11), **q).outcome is CheckOutcome.PASS
    assert check(build(), "record_time", window=day(20), **q).outcome is CheckOutcome.FAIL
    conn = build()
    conn.execute(
        "INSERT INTO messages (id, source_id, locator, thread_id, sender_account_id, direction,"
        " ts_utc, body) VALUES ('msg:p1:4', 'p1', 'x', 't1', 'a:own', 'unknown',"
        " '2026-03-20T15:00:00Z', 'ok then')"
    )
    conn.execute(
        "INSERT INTO message_recipients (message_id, account_id) VALUES ('msg:p1:4', 'a:x')"
    )
    r = check(conn, "record_time", window=day(20), **q)
    assert r.outcome is CheckOutcome.INCONCLUSIVE and "msg:p1:4" in r.record_ids, text(r)


def test_with_one_party_an_incomplete_copy_from_anyone_keeps_a_time_fail_away() -> None:
    # One party named: a message from someone else that names no receiver, of no stated
    # service, may be the one sent to that party (CodeRabbit on #289).
    q = {"person_ids": [A], "quoted_text": "ok then", "channels": ["sms"]}
    assert check(build(), "record_time", window=day(20), **q).outcome is CheckOutcome.FAIL
    conn = build()
    conn.execute("INSERT INTO accounts VALUES ('a:z', 'p1', 'x', NULL, ?, '+15550000007', NULL)",
                 (NM,))  # fmt: skip
    conn.execute(
        "INSERT INTO messages (id, source_id, locator, thread_id, sender_account_id, direction,"
        " ts_utc, body) VALUES ('msg:p1:5', 'p1', 'x', 't1', 'a:z', 'incoming',"
        " '2026-03-20T15:00:00Z', 'ok then')"
    )
    r = check(conn, "record_time", window=day(20), **q)
    assert r.outcome is CheckOutcome.INCONCLUSIVE and "msg:p1:5" in r.record_ids, text(r)


def test_a_handle_on_a_service_resolves_on_the_app_that_holds_it() -> None:
    # "imessage" is in the phone-number space; the handle's account is on "Native Messages"
    # (CodeRabbit on #289).
    conn = build()
    conn.execute("UPDATE accounts SET display_name = 'northstar' WHERE id = 'a:x'")
    q = {"person_ids": [A], "handles": ["northstar"], "quoted_text": "see you at noon"}
    r = check(conn, "record_time", window=day(10), channels=["imessage"], **q)
    assert r.outcome is CheckOutcome.PASS, text(r)
    # stored as iMessage, so an SMS reading does not find it
    r = check(conn, "record_time", window=day(10), channels=["sms"], **q)
    assert r.outcome is not CheckOutcome.PASS, text(r)


# ---------------------------------------------------------------- call kinds and sides


def test_a_count_of_one_kind_of_call_is_held_open_by_a_call_of_no_stated_kind() -> None:
    r = count(build(), 1, window=MARCH, **calls(call_kinds=["video"]))
    assert r.outcome is CheckOutcome.INCONCLUSIVE and "call:p1:3" in r.record_ids, text(r)
    assert count(build(), 1, "ge", window=MARCH, **calls(call_kinds=["video"])).outcome is (
        CheckOutcome.PASS
    )
    conn = unset(build(), "call_kinds", "call:p1:3")
    conn.execute("DELETE FROM calls WHERE id = 'call:p1:3'")
    assert count(conn, 1, window=MARCH, **calls(call_kinds=["video"])).outcome is (
        CheckOutcome.PASS
    )


def test_a_count_of_calls_one_side_placed_reads_the_call_logs_sides() -> None:
    # the phone's owner placed 1, 3 and 6 (6 leaves its own side blank); the other side 2
    r = count(build(), 3, window=MARCH, **calls(called_by=[A]))
    assert r.outcome is CheckOutcome.PASS, text(r)
    assert sorted(r.record_ids) == ["call:p1:1", "call:p1:3", "call:p1:6"]
    r = count(build(), 1, window=MARCH, **calls(called_by=["c:x"]))
    assert r.outcome is CheckOutcome.PASS and r.record_ids == ("call:p1:2",), text(r)


@pytest.mark.parametrize(
    ("n", "params", "outcome"),
    [
        (12, {"call_kinds": ["voice"]}, CheckOutcome.FAIL),  # 1 is a voice call
        (12, {"call_kinds": ["video"]}, CheckOutcome.PASS),
        (13, {"call_kinds": ["voice"]}, CheckOutcome.PASS),  # 2 is video
        (13, {"call_kinds": ["video"]}, CheckOutcome.FAIL),
        (14, {"call_kinds": ["video"]}, CheckOutcome.INCONCLUSIVE),  # 3 has no kind
        (12, {"called_by": ["c:x"]}, CheckOutcome.PASS),  # 1 was the owner's
        (12, {"called_by": [A]}, CheckOutcome.FAIL),
        (15, {"called_by": ["c:x"]}, CheckOutcome.PASS),  # 6: the owner's, own side blank
        (15, {"called_by": [A]}, CheckOutcome.FAIL),
    ],
)
def test_an_absence_of_calls_reads_their_kind_and_side(n, params, outcome) -> None:
    r = check(build(), "no_contact", window=day(n), **calls(**params))
    assert r.outcome is outcome, text(r)


def test_a_side_or_a_kind_of_call_is_never_read_beside_messages() -> None:
    from core.audit.assumptions import TEMPLATES, instantiate

    with pytest.raises(ValueError, match="calls alone"):
        instantiate("CT", "no_contact", {**calls(call_kinds=["video"]), "channels": ["call", NM],
                                         "window": MARCH})  # fmt: skip
    assert TEMPLATES["no_contact"].allowed >= {"called_by", "call_kinds"}


# ---------------------------------------------------------------- around the checks


def read_only(conn: sqlite3.Connection, *apps: str) -> sqlite3.Connection:
    """The source imported only these apps in full, as LEAPP lists them (APPS_READ_KEY)."""
    conn.execute(
        "INSERT INTO source_coverage VALUES ('p1', 'leapp', '0.4.0', ?)",
        (json.dumps({APPS_READ_KEY: list(apps)}),),
    )
    return conn


def test_a_service_is_read_in_full_when_the_app_holding_it_is() -> None:
    # LEAPP lists "native messages", never a service: an absence or an exact count on
    # 'imessage' rests on that app's full read (Claude review on #289).
    conn = read_only(build(), "native messages")
    r = check(conn, "no_contact", window=day(11), **msgs(channels=["imessage"]))
    assert r.outcome is CheckOutcome.PASS, text(r)
    assert count(conn, 1, window=MARCH, **msgs(channels=["imessage"])).outcome is (
        CheckOutcome.PASS
    )
    # the app not read in full: held open, as before
    conn = read_only(build(), "whatsapp")
    r = check(conn, "no_contact", window=day(11), **msgs(channels=["imessage"]))
    assert r.outcome is CheckOutcome.INCONCLUSIVE and "did not read every" in text(r), text(r)
    r = count(conn, 1, window=MARCH, **msgs(channels=["imessage"]))
    assert r.outcome is CheckOutcome.INCONCLUSIVE and "did not read every" in text(r), text(r)


def test_retrieval_on_a_service_searches_the_apps_that_hold_it() -> None:
    # "imessage" is no thread's app: the labeler must still see the Native Messages records
    # the checks read (Claude review on #289).
    conn = build()
    a = instantiate("CT", "no_contact", {"window": MARCH, **msgs(channels=["imessage"])})
    q = query_for(a, conn, claim="no iMessages")
    assert NM in q.apps
    found = {c.record_id for c in search(conn, q, 20)}
    assert {"msg:p1:2", "msg:p1:3"} <= found


def test_the_other_app_reading_never_calls_a_message_of_unknown_service_outside_it() -> None:
    # A Native Messages message whose service the source did not give may be an iMessage: it
    # is not "contact outside iMessage" (Claude review on #289). One stored as SMS is, and says
    # so.
    conn = unset(build(), "message_services", "msg:p1:2")
    a = instantiate("CT", "no_contact", {"window": MARCH, **msgs(channels=["imessage"])})
    alt = explain._other_app(explain.load(conn), [a])
    assert alt is not None
    assert {f.record_id for f in alt.fits} == {"msg:p1:3"}
    assert "other services, apps or calls" in alt.summary
    assert any("stored as sms" in f.note for f in alt.fits)


# ---------------------------------------------------------------- imports that keep app names


def _textra(kind: str) -> sqlite3.Connection:
    """A source that stores services, beside a text on March 20 on an SMS app, with none."""
    conn = build()
    conn.execute("UPDATE sources SET kind = ? WHERE id = 'p1'", (kind,))
    conn.execute("INSERT INTO threads VALUES ('t2', 'p1', 'x', NULL, 'Textra', NULL)")
    conn.executemany(
        "INSERT INTO accounts VALUES (?, 'p1', 'x', ?, 'Textra', ?, NULL)",
        [("t:own", "dev:p1", "+15550000001"), ("t:x", None, "+15550000009")],
    )
    conn.execute(
        "INSERT INTO messages (id, source_id, locator, thread_id, sender_account_id, direction,"
        " ts_utc, body) VALUES ('msg:p1:t', 'p1', 'x', 't2', 't:x', 'incoming',"
        " '2026-03-20T15:00:00Z', 'on my way')"
    )
    conn.execute("INSERT INTO message_recipients (message_id, account_id) VALUES"
                 " ('msg:p1:t', 't:own')")  # fmt: skip
    return conn


@pytest.mark.parametrize("service", ["sms", "imessage", "rcs"])
@pytest.mark.parametrize("kind", ["ufdr", "cellebrite_excel", "cellebrite_pdf", "axiom"])
def test_an_sms_app_holds_a_service_open_where_the_import_keeps_app_names(kind, service) -> None:
    """These imports keep the source app's name, so a text on Textra may be of any service even
    where other messages state theirs (Claude review on #364)."""
    conn = _textra(kind)
    both = {"account_ids": ["a:x", "t:x"], "person_ids": [A], "channels": [service]}
    r = check(conn, "no_contact", window=day(20), device_ids=["dev:p1"], **both)
    assert r.outcome is CheckOutcome.INCONCLUSIVE and "msg:p1:t" in r.record_ids, text(r)
    if service == "imessage":
        r = count(conn, 1, window=MARCH, **both)
        assert r.outcome is CheckOutcome.INCONCLUSIVE and "msg:p1:t" in r.record_ids, text(r)


def test_a_message_stored_as_mms_may_be_rcs_but_not_imessage() -> None:
    """Android keeps some RCS chats in its MMS store, which a UFDR calls 'Mms' (#364)."""
    conn = build()
    conn.execute("UPDATE message_services SET service = 'mms', raw = 'Mms'"
                 " WHERE message_id = 'msg:p1:3'")  # fmt: skip
    conn.execute("UPDATE message_services SET service = 'rcs' WHERE message_id = 'msg:p1:1'")
    r = check(conn, "no_contact", window=day(11), device_ids=["dev:p1"],
              **msgs(channels=["rcs"]))  # fmt: skip
    assert r.outcome is CheckOutcome.INCONCLUSIVE and "msg:p1:3" in r.record_ids, text(r)
    assert count(conn, 1, "ge", window=day(11), **msgs(channels=["mms"])).outcome is (
        CheckOutcome.INCONCLUSIVE
    )
    r = check(conn, "no_contact", window=day(11), device_ids=["dev:p1"],
              **msgs(channels=["imessage"]))  # fmt: skip
    assert r.outcome is CheckOutcome.PASS, text(r)


def test_an_mms_row_from_a_table_of_mms_only_is_mms_for_certain() -> None:
    # ALEAPP's MMS table holds only MMS: the service is stored with no source word (raw NULL),
    # so a count of MMS takes it and an absence of MMS fails on it
    def stored(raw: str | None) -> sqlite3.Connection:
        conn = build()
        conn.execute("UPDATE message_services SET service = 'mms', raw = ?"
                     " WHERE message_id = 'msg:p1:3'", (raw,))  # fmt: skip
        return conn

    for op in ("eq", "ge"):
        r = count(stored(None), 1, op, window=MARCH, **msgs(channels=["mms"]))
        assert r.outcome is CheckOutcome.PASS, text(r)
        assert count(stored("Mms"), 1, op, window=MARCH, **msgs(channels=["mms"])).outcome is (
            CheckOutcome.INCONCLUSIVE
        )
    r = check(stored(None), "no_contact", window=day(11), **msgs(channels=["mms"]))
    assert r.outcome is CheckOutcome.FAIL and r.record_ids == ("msg:p1:3",), text(r)


@pytest.mark.parametrize(
    ("app", "service", "proves"),
    [("SMS", "imessage", False), ("SMS", "rcs", False), ("SMS", "sms", True), ("SMS", "mms", False),
     ("SMS", None, True), ("iMessage", "sms", False), ("iMessage", "imessage", True)],
)  # fmt: skip
def test_a_message_on_an_app_named_for_another_service_never_proves_it(
    app: str, service: str | None, proves: bool
) -> None:
    """An AXIOM export files SMS, MMS and iMessage under one app "SMS": a message stored as an
    iMessage or an MMS there is no proof of an SMS, and none that there was none (Claude reviews
    on #364)."""
    conn = build()
    _on_app(conn, app, "msg:p1:s", "2026-03-22T15:00:00Z", "see you at the pier")
    if service is not None:
        conn.execute("INSERT INTO message_services VALUES ('msg:p1:s', ?, 'x')", (service,))
    q = msgs(channels=[app])
    on_phone = {**q, "device_ids": ["dev:p1"]}
    hit, held = CheckOutcome.PASS, CheckOutcome.INCONCLUSIVE
    r = check(conn, "record_time", window=day(22), quoted_text="see you at the pier", **on_phone)
    assert r.outcome is (hit if proves else held), text(r)
    for n, op in ((1, "ge"), (1, "eq")):
        r = count(conn, n, op, window=day(22), **q)
        assert r.outcome is (hit if proves else held), text(r)
    r = check(conn, "no_contact", window=day(22), **on_phone)
    assert r.outcome is (CheckOutcome.FAIL if proves else held), text(r)
