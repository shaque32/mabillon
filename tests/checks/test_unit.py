"""Deterministic checks on a tiny hand-built case. Every value is invented."""

import json
import sqlite3
from datetime import datetime as D

import pytest

from core.audit.assumptions import instantiate
from core.audit.checks import CHECKS, run_checks
from core.audit.invariants import FORBIDDEN_WORDS, check_report_text
from core.contracts import CheckOutcome, Claim, ClaimStatus, ClaimType
from core.db import apply_schema, connect
from tests.checks.helpers import check, someone_elses, stipulate, window

A, B = "person:a", "person:b"
MARCH = window(D(2026, 3, 1), D(2026, 4, 1), "in March")
APRIL = window(D(2026, 4, 1), D(2026, 4, 10), "April 1 to 9")


def build(
    fidelity: str = "full_extraction", tz2: str | None = "America/Chicago"
) -> sqlite3.Connection:
    conn = connect(":memory:")
    apply_schema(conn)
    for sid in ("p1", "p2"):
        conn.execute(
            "INSERT INTO sources VALUES (?, 'synthetic', ?, 'file_system', 'f', '0', NULL, NULL,"
            " NULL, '2026-07-01T00:00:00Z')",
            (sid, fidelity),
        )
    conn.executemany(
        "INSERT INTO devices VALUES (?, ?, 'x', 'phone', NULL, NULL, ?)",
        [("dev:p1", "p1", "America/New_York"), ("dev:p2", "p2", tz2)],
    )
    conn.executemany(
        "INSERT INTO accounts VALUES (?, ?, 'x', ?, ?, ?, ?)",
        [
            ("a:p1:own", "p1", "dev:p1", "SMS", "+15550000001", None),
            ("a:p1:b", "p1", None, "SMS", "+1 555 000 0002", "Bee"),
            ("a:p1:c", "p1", None, "SMS", "+15550000003", "Cee"),
            ("a:p2:own", "p2", "dev:p2", "SMS", "+15550000002", None),
            ("a:p2:a", "p2", None, "SMS", "+15550000001", "Ay"),
        ],
    )
    conn.executemany(
        "INSERT INTO threads VALUES (?, ?, 'x', NULL, 'SMS', NULL)", [("t1", "p1"), ("t2", "p2")]
    )
    msgs = [
        # id, source, thread, sender, ts_utc, body, recipient
        ("msg:p1:1", "p1", "t1", "a:p1:own", "2026-02-01T12:00:00Z", "start of data", "a:p1:c"),
        ("msg:p1:2", "p1", "t1", "a:p1:b", "2026-03-10T15:00:00Z", "see you at noon", "a:p1:own"),
        ("msg:p1:3", "p1", "t1", "a:p1:own", "2026-03-10T15:00:30Z", "ok", "a:p1:b"),
        ("msg:p1:4", "p1", "t1", "a:p1:c", "2026-03-11T15:00:00Z", "ok", "a:p1:own"),
        ("msg:p1:5", "p1", "t1", None, None, "no time here", "a:p1:own"),
        ("msg:p1:6", "p1", "t1", "a:p1:own", "2026-04-30T12:00:00Z", "end of data", "a:p1:c"),
        ("msg:p2:1", "p2", "t2", "a:p2:own", "2026-02-01T12:00:00Z", "start of data", "a:p2:a"),
        ("msg:p2:2", "p2", "t2", "a:p2:own", "2026-03-10T15:00:00Z", "see you at noon", "a:p2:a"),
        ("msg:p2:3", "p2", "t2", "a:p2:own", "2026-04-30T12:00:00Z", "end of data", "a:p2:a"),
    ]
    for mid, sid, tid, sender, ts, body, to in msgs:
        conn.execute(
            "INSERT INTO messages (id, source_id, locator, thread_id, sender_account_id, direction,"
            " ts_utc, body) VALUES (?, ?, 'x', ?, ?, 'unknown', ?, ?)",
            (mid, sid, tid, sender, ts, body),
        )
        conn.execute(
            "INSERT INTO message_recipients (message_id, account_id) VALUES (?, ?)", (mid, to)
        )
    stipulate(conn, A, "Ay", "dev:p1")
    stipulate(conn, B, "Bee", "dev:p2")
    return conn


CEE = "a:p1:c"  # an account build() ties to nobody


def without_undated_row(conn: sqlite3.Connection) -> sqlite3.Connection:
    conn.execute("DELETE FROM message_recipients WHERE message_id = 'msg:p1:5'")
    conn.execute("DELETE FROM messages WHERE id = 'msg:p1:5'")
    return conn


def test_absence_passes_only_on_full_extractions_that_cover_the_window() -> None:
    r = check(without_undated_row(build()), "no_contact", person_ids=[A, B], window=APRIL)
    assert r.outcome is CheckOutcome.PASS
    assert "full extraction" in r.detail
    assert r.source_ids == ("p1", "p2")


def test_absence_on_a_curated_report_is_inconclusive() -> None:
    conn = without_undated_row(build("curated_report"))
    r = check(conn, "no_contact", person_ids=[A, B], window=APRIL)
    assert r.outcome is CheckOutcome.INCONCLUSIVE
    assert "curated report" in r.detail


def test_absence_outside_the_data_span_is_inconclusive() -> None:
    june = window(D(2026, 6, 1), D(2026, 6, 10), "June 1 to 9")
    r = check(without_undated_row(build()), "no_contact", person_ids=[A, B], window=june)
    assert r.outcome is CheckOutcome.INCONCLUSIVE
    assert "do not span the window" in r.detail


def test_absence_on_an_app_with_no_records_is_inconclusive() -> None:
    conn = without_undated_row(build())
    r = check(conn, "no_contact", person_ids=[A, B], channels=["WhatsApp"], window=APRIL)
    assert r.outcome is CheckOutcome.INCONCLUSIVE
    assert "no WhatsApp records" in r.detail


def test_absence_with_an_unplaceable_row_is_inconclusive() -> None:
    # An undated message between the two, and one to A with no sender: either may be contact.
    conn = build()
    conn.execute(
        "INSERT INTO messages (id, source_id, locator, thread_id, sender_account_id, direction,"
        " ts_utc, body) VALUES ('msg:p1:7', 'p1', 'x', 't1', 'a:p1:b', 'unknown', NULL, 'hm')"
    )
    conn.execute(
        "INSERT INTO message_recipients (message_id, account_id) VALUES ('msg:p1:7', 'a:p1:own')"
    )
    r = check(conn, "no_contact", person_ids=[A, B], window=APRIL)
    assert r.outcome is CheckOutcome.INCONCLUSIVE
    assert r.record_ids == ("msg:p1:5", "msg:p1:7")


def test_absence_with_a_row_naming_no_receiver_is_inconclusive() -> None:
    # A message from B that records no receiver (an import that names the other side of a
    # phone's own message but not the phone's line): it may be contact with A, so no PASS.
    conn = without_undated_row(build())
    conn.execute(
        "INSERT INTO messages (id, source_id, locator, thread_id, sender_account_id, direction,"
        " ts_utc, body) VALUES ('msg:p1:8', 'p1', 'x', 't1', 'a:p1:b', 'incoming',"
        " '2026-04-05T12:00:00Z', 'hi')"
    )
    r = check(conn, "no_contact", person_ids=[A, B], window=APRIL)
    assert r.outcome is CheckOutcome.INCONCLUSIVE
    assert r.record_ids == ("msg:p1:8",)


def test_absence_on_a_source_that_read_only_some_apps_is_inconclusive() -> None:
    # A LEAPP import lists the apps it read in full; any other app, and every channel at once,
    # is not covered by that source, so absence cannot pass there.
    conn = without_undated_row(build())
    for sid in ("p1", "p2"):
        conn.execute(
            "INSERT INTO source_coverage (source_id, importer, importer_version, payload_json)"
            " VALUES (?, 'leapp', '0.1.0', '{\"apps_read_in_full\": [\"SMS\"]}')",
            (sid,),
        )
    assert check(conn, "no_contact", person_ids=[A, B], window=APRIL, channels=["SMS"]).outcome is (
        CheckOutcome.PASS
    )
    r = check(conn, "no_contact", person_ids=[A, B], window=APRIL)
    assert r.outcome is CheckOutcome.INCONCLUSIVE
    assert "only some apps" in r.detail
    r = check(conn, "no_contact", person_ids=[A, B], window=APRIL, channels=["call"])
    assert r.outcome is CheckOutcome.INCONCLUSIVE


def test_absence_fails_on_contact_matching_numbers_across_formats() -> None:
    r = check(build(), "no_contact", person_ids=[A, B], window=MARCH)
    assert r.outcome is CheckOutcome.FAIL
    # "+1 555 000 0002" on p1 is the same number as p2's own +15550000002.
    assert {"msg:p1:2", "msg:p1:3", "msg:p2:2"} <= set(r.record_ids)
    assert "msg:p1:4" not in r.record_ids  # from a third party


def test_unknown_person_cannot_be_searched() -> None:
    r = check(build(), "no_contact", person_ids=[A, "person:nobody"], window=APRIL)
    assert r.outcome is CheckOutcome.INCONCLUSIVE
    assert "no confirmed stipulation or confirmed link" in r.detail


def test_rejected_stipulation_is_not_used() -> None:
    conn = build()
    conn.execute("UPDATE stipulations SET status = 'rejected' WHERE person_id = ?", (B,))
    r = check(conn, "no_contact", person_ids=[A, B], window=MARCH)
    assert r.outcome is CheckOutcome.INCONCLUSIVE


def test_proposed_stipulation_is_not_ownership() -> None:
    conn = build()
    conn.execute(
        "UPDATE stipulations SET status = 'proposed', decided_by = NULL, decided_at_utc = NULL"
        " WHERE person_id = ?",
        (B,),
    )
    r = check(conn, "no_contact", person_ids=[A, B], window=MARCH)
    assert r.outcome is CheckOutcome.INCONCLUSIVE  # would be a fail if B's phone counted
    assert "is proposed, not confirmed" in r.detail
    s = check(conn, "sender", quoted_text="see you at noon", person_ids=[B], device_ids=["dev:p2"])
    assert s.outcome is CheckOutcome.INCONCLUSIVE


def test_confirmed_identity_link_adds_an_account() -> None:
    conn = build()
    conn.execute("INSERT INTO persons VALUES ('person:c', 'Cee', 'expert:test')")
    conn.execute(
        "INSERT INTO identity_links VALUES ('link:1', 'a:p1:c', 'person:c', 'confirmed',"
        " 'confirmed', 'expert said so', 'expert:test', '2026-10-07T00:00:00Z')"
    )
    r = check(conn, "no_contact", person_ids=[A, "person:c"], window=MARCH)
    assert r.outcome is CheckOutcome.FAIL
    assert r.record_ids == ("msg:p1:4",)


def test_count_and_its_limits() -> None:
    common = dict(person_ids=[A, B], device_ids=["dev:p1"], window=MARCH)
    # msg:p1:5 went to A with no sender and no time: it may be a third message from B in
    # March, so "exactly 2" and "at most 2" cannot pass while it is there (count 1.2.1), as
    # "no contact" cannot (absence). "At least 2" still passes, and too many still fails.
    with_row = build()
    for op in ("eq", "le"):
        r = check(with_row, "message_count", expected_count=2, count_op=op, **common)
        assert r.outcome is CheckOutcome.INCONCLUSIVE, op
        assert "name no sender or no receiver" in r.detail and "msg:p1:5" in r.detail
    r = check(with_row, "message_count", expected_count=2, count_op="ge", **common)
    assert r.outcome is CheckOutcome.PASS
    r = check(with_row, "message_count", expected_count=1, count_op="eq", **common)
    assert r.outcome is CheckOutcome.FAIL
    # A message to A from an account nobody is tied to may be B's too, so the number waits
    # (count 1.6.14). Once an expert says whose the account is, it is settled.
    conn = without_undated_row(build())
    r = check(conn, "message_count", expected_count=2, count_op="eq", **common)
    assert r.outcome is CheckOutcome.INCONCLUSIVE and "People and accounts" in r.detail
    someone_elses(conn, CEE)
    assert check(conn, "message_count", expected_count=2, count_op="eq", **common).outcome is (
        CheckOutcome.PASS
    )
    assert check(conn, "message_count", expected_count=1, count_op="eq", **common).outcome is (
        CheckOutcome.FAIL
    )
    # A full extraction can pass "at most".
    assert check(conn, "message_count", expected_count=5, count_op="le", **common).outcome is (
        CheckOutcome.PASS
    )


def test_count_over_rows_the_tool_numbered_as_copies_neither_passes_nor_fails() -> None:
    import json

    conn = build()
    conn.execute(
        "INSERT INTO source_coverage VALUES ('p1', 'cellebrite_excel', '0.3.0', ?)",
        (json.dumps({"numbered_copy_records": ["msg:p1:3"]}),),
    )
    common = dict(person_ids=[A, B], device_ids=["dev:p1"], window=MARCH)
    for want in (1, 2):
        r = check(conn, "message_count", expected_count=want, count_op="eq", **common)
        assert r.outcome is CheckOutcome.INCONCLUSIVE
        assert "1 of the matching messages is listed by the import as a possible copy" in r.detail
        assert not FORBIDDEN_WORDS.search(r.detail), r.detail


def test_count_detail_never_uses_forbidden_words() -> None:
    # Baker reports the source's deletion flag; it never says a record was deleted.
    conn = build()
    conn.execute("UPDATE messages SET deleted_flag = 1 WHERE id = 'msg:p1:2'")
    r = check(conn, "message_count", person_ids=[A, B], device_ids=["dev:p1"], window=MARCH,
              expected_count=2, count_op="eq")  # fmt: skip
    assert "1 of them carry the source's deletion flag" in r.detail
    assert not FORBIDDEN_WORDS.search(r.detail), r.detail
    assert not FORBIDDEN_WORDS.search(r.searched), r.searched
    check_report_text(f"<td>{r.detail}</td>")  # the report renders the detail as Baker's text


def test_count_on_a_phone_in_no_source_is_inconclusive() -> None:
    r = check(build(), "message_count", person_ids=[A, B], device_ids=["dev:zz"], window=MARCH,
              expected_count=1, count_op="eq")  # fmt: skip
    assert r.outcome is CheckOutcome.INCONCLUSIVE


def test_time_with_no_usable_timestamp_is_inconclusive() -> None:
    r = check(build(), "record_time", quoted_text="no time here", window=MARCH)
    assert r.outcome is CheckOutcome.INCONCLUSIVE
    assert "No usable time" in r.detail


def test_time_reports_each_record_in_its_own_phones_zone() -> None:
    # 15:00Z is 11:00 in New York (p1) and 10:00 in Chicago (p2).
    w = window(D(2026, 3, 10, 11), D(2026, 3, 10, 12), "11 a.m. New York time")
    r = check(build(), "record_time", quoted_text="see you at noon", person_ids=[A, B], window=w)
    assert r.outcome is CheckOutcome.PASS
    assert "2026-03-10 11:00:00 EDT" in r.detail and "2026-03-10 10:00:00 CDT" in r.detail
    assert "p2's phone is set to America/Chicago" in r.detail


def test_the_time_checks_searched_line_holds_the_claims_quote_exactly() -> None:
    # str.capitalize() lowercased the rest of the line, so a quote and the parties were shown
    # beside "(verbatim ...)" in words the claim never wrote (fidelity validation on #287).
    conn = build()
    conn.execute("UPDATE messages SET body = 'See You At NOON' WHERE id = 'msg:p1:2'")
    w = window(D(2026, 3, 10, 11), D(2026, 3, 10, 12), "11 a.m. New York time")
    r = check(conn, "record_time", quoted_text="See You At NOON", person_ids=[A, B], window=w)
    assert r.outcome is CheckOutcome.PASS, r.detail
    assert r.searched.startswith("Messages containing 'See You At NOON'"), r.searched


def test_time_with_unknown_phone_zone_is_said() -> None:
    w = window(D(2026, 3, 10, 11), D(2026, 3, 10, 12), "11 a.m.")
    r = check(build(tz2=None), "record_time", quoted_text="see you at noon", device_ids=["dev:p2"],
              window=w)  # fmt: skip
    assert r.outcome is CheckOutcome.PASS  # the UTC comparison does not need the phone's zone
    assert "does not say its phone's time zone" in r.detail


def test_sender_with_mixed_senders_is_inconclusive() -> None:
    r = check(build(), "sender", quoted_text="ok", person_ids=[A])
    assert r.outcome is CheckOutcome.INCONCLUSIVE
    assert "different or unknown senders" in r.detail


def test_sender_never_matches_part_of_a_word() -> None:
    r = check(build(), "sender", quoted_text="see you at no", person_ids=[A])
    assert r.outcome is CheckOutcome.INCONCLUSIVE
    assert "Not found does not mean" in r.detail


def test_check_refuses_an_assumption_from_another_template() -> None:
    a = instantiate("C1", "no_contact", {"person_ids": [A, B], "window": MARCH})
    r = CHECKS["count"].run(a, build())
    assert r.outcome is CheckOutcome.INCONCLUSIVE
    assert "does not apply" in r.searched


def test_checks_never_write_to_the_database() -> None:
    conn = build()
    before = conn.total_changes
    check(conn, "no_contact", person_ids=[A, B], window=MARCH)
    check(conn, "message_count", person_ids=[A, B], device_ids=["dev:p1"], window=MARCH,
          expected_count=2, count_op="eq")  # fmt: skip
    check(conn, "same_account", channels=["SMS"], handles=["Bee", "Ay"])
    assert conn.total_changes == before


@pytest.mark.parametrize(
    ("other", "handles", "outcome"),
    [
        # one name stands whole inside the other: a group's title that lists its members
        ("Bee Two\n15550000004 Ay", ["Bee Two", "Bee Two\n15550000004 Ay"], "inconclusive"),
        ("The Bee Two", ["bee two", "The Bee Two"], "inconclusive"),
        ("Ay, Bee Two, Cee", ["Bee Two", "Ay, Bee Two, Cee"], "inconclusive"),
        ("Ay;Bee Two", ["Bee Two", "Ay;Bee Two"], "inconclusive"),
        ("Ay/Bee Two (work)", ["Bee Two", "Ay/Bee Two (work)"], "inconclusive"),
        # apart from it: a dot or a digit makes another username, never the same words
        ("bee.two", ["Bee", "bee.two"], "fail"),
        ("Bees", ["Bee", "Bees"], "fail"),
        ("Dee", ["Bee", "Dee"], "fail"),
    ],
)
def test_a_name_that_holds_the_other_name_whole_never_tells_two_accounts_apart(
    other: str, handles: list[str], outcome: str
) -> None:
    """Each name found one account, and the two accounts differ. When one name is part of the
    other, the records use the same words for both, and one account stored under two ids, with
    the name lost on one row, reads just so."""
    conn = build()
    first = handles[0]
    conn.execute("UPDATE accounts SET display_name = ? WHERE id = 'a:p1:b'", (first,))
    conn.execute("UPDATE accounts SET display_name = ? WHERE id = 'a:p1:c'", (other,))
    r = check(conn, "same_account", channels=["SMS"], handles=handles)
    assert r.outcome.value == outcome, r.detail
    if outcome == "inconclusive":
        assert "is part of" in r.detail and "missing" in r.detail


def test_run_checks_ids_follow_the_contract() -> None:
    a = instantiate("C1", "no_contact", {"person_ids": [A, B], "window": MARCH})
    (r,) = run_checks(a, build())
    assert r.id == f"chk:{a.id}|absence@1.4.13"
    assert r.assumption_id == a.id and r.searched


@pytest.mark.parametrize("name", sorted(CHECKS))
def test_every_check_has_a_name_and_version(name: str) -> None:
    assert CHECKS[name].name == name and CHECKS[name].version


def test_pipeline_hooks() -> None:
    from core.audit import assumptions, checks, quotes

    conn = build()
    assert quotes.create(conn) is quotes.verify_quote
    all_checks = checks.create(conn)
    a = instantiate("C1", "no_contact", {"person_ids": [A, B], "window": MARCH})
    assert [c.name for c in all_checks if c.applies_to(a)] == ["absence"]
    claim = Claim(id="C1", paragraph_id="p", text="t", claim_type=ClaimType.ABSENCE,
                  status=ClaimStatus.ACCEPTED)  # fmt: skip
    assert assumptions.create(conn).build(claim) == []  # no filler: nothing proposed


@pytest.mark.parametrize(
    ("body", "why"),
    [
        ("see you next monday", "qualified"),
        ("monday or tuesday works", "exactly one weekday"),
        ("no day here", "exactly one weekday"),
    ],
)
def test_weekday_ambiguity_is_inconclusive(body: str, why: str) -> None:
    conn = build()
    conn.execute(
        "INSERT INTO messages (id, source_id, locator, thread_id, sender_account_id, direction,"
        " ts_utc, body) VALUES ('msg:p1:9', 'p1', 'x', 't1', 'a:p1:own', 'unknown',"
        " '2026-03-06T23:00:00Z', ?)",
        (body,),
    )
    day = window(D(2026, 3, 9), D(2026, 3, 10), "Monday")
    r = check(conn, "weekday_date", quoted_text=body, window=day)
    assert r.outcome is CheckOutcome.INCONCLUSIVE
    assert why in r.detail


def test_weekday_named_on_that_same_weekday_is_open() -> None:
    conn = build()
    conn.execute(
        "INSERT INTO messages (id, source_id, locator, thread_id, sender_account_id, direction,"
        " ts_utc, body) VALUES ('msg:p1:9', 'p1', 'x', 't1', 'a:p1:own', 'unknown',"
        " '2026-03-09T15:00:00Z', 'monday it is')"
    )  # a Monday in New York
    day = window(D(2026, 3, 9), D(2026, 3, 10), "Monday")
    r = check(conn, "weekday_date", quoted_text="monday it is", window=day)
    assert r.outcome is CheckOutcome.INCONCLUSIVE


def test_weekday_uses_the_phones_date_not_utc() -> None:
    # 02:00Z on Saturday Mar 7 is Friday Mar 6, 9 p.m. in New York, so "saturday" is Mar 7.
    # Read in UTC it would be sent on a Saturday, and the day would be open.
    conn = build()
    conn.execute(
        "INSERT INTO messages (id, source_id, locator, thread_id, sender_account_id, direction,"
        " ts_utc, body) VALUES ('msg:p1:9', 'p1', 'x', 't1', 'a:p1:own', 'unknown',"
        " '2026-03-07T02:00:00Z', 'brunch saturday')"
    )
    day = window(D(2026, 3, 7), D(2026, 3, 8), "Saturday, March 7")
    assert check(conn, "weekday_date", quoted_text="brunch saturday", window=day).outcome is (
        CheckOutcome.PASS
    )


def _forwarded(conn: sqlite3.Connection, source_id: str, *ids: str, reason: str = "forwarded"):
    """What an importer writes for messages the extraction marks as forwarded."""
    import json

    conn.execute(
        "INSERT INTO source_coverage VALUES (?, 'synthetic', '0', ?)",
        (source_id, json.dumps({"forwarded_records": {reason: list(ids)}})),
    )
    return conn


@pytest.mark.parametrize("reason", ["forwarded", "embedded"])
def test_sender_never_credits_forwarded_words_to_the_forwarder(reason: str) -> None:
    args = {"quoted_text": "see you at noon", "person_ids": [B], "device_ids": ["dev:p2"]}
    assert check(build(), "sender", **args).outcome is CheckOutcome.PASS
    r = check(_forwarded(build(), "p2", "msg:p2:2", reason=reason), "sender", **args)
    assert r.outcome is CheckOutcome.INCONCLUSIVE
    assert "msg:p2:2 on SMS is marked as forwarded" in r.detail
    assert "was sent by" not in r.detail


def test_any_check_resting_on_a_forwarded_message_is_inconclusive() -> None:
    w = window(D(2026, 3, 10, 11), D(2026, 3, 10, 12), "11 a.m. New York time")
    args = {"quoted_text": "see you at noon", "person_ids": [A, B], "window": w}
    assert check(build(), "record_time", **args).outcome is CheckOutcome.PASS
    r = check(_forwarded(build(), "p1", "msg:p1:2"), "record_time", **args)
    assert r.outcome is CheckOutcome.INCONCLUSIVE
    assert "Inconclusive (forwarded rule 2)" in r.detail and "msg:p1:2" in r.detail
    # a forwarded message the outcome does not rest on changes nothing
    other = check(_forwarded(build(), "p1", "msg:p1:6"), "record_time", **args)
    assert other.outcome is CheckOutcome.PASS


def _with_embedded_copies(conn: sqlite3.Connection) -> sqlite3.Connection:
    """Copies the UFDR importer imports from inside other messages (locator .../Embedded[n]),
    marked forwarded and listed as embedded_copy. Dated here on purpose, to show the checks
    leave them out even when they carry a time."""
    import json

    copies = [
        # a copy of "see you at noon" between A and B in March: would inflate the count
        ("msg:p1:e1", "x/Embedded[1]", "a:p1:b", "2026-03-10T15:00:00Z", "see you at noon"),
        # a copy dated in April between A and B: would break the absence
        ("msg:p1:e2", "x/Embedded[2]", "a:p1:b", "2026-04-05T15:00:00Z", "ok"),
    ]
    for mid, loc, sender, ts, body in copies:
        conn.execute(
            "INSERT INTO messages (id, source_id, locator, thread_id, sender_account_id, direction,"
            " ts_utc, body, forwarded) VALUES (?, 'p1', ?, 't1', ?, 'unknown', ?, ?, 1)",
            (mid, loc, sender, ts, body),
        )
        conn.execute(
            "INSERT INTO message_recipients (message_id, account_id) VALUES (?, 'a:p1:own')",
            (mid,),
        )
    conn.execute(
        "INSERT INTO source_coverage VALUES ('p1', 'synthetic', '0', ?)",
        (json.dumps({"forwarded_records": {"embedded_copy": ["msg:p1:e1", "msg:p1:e2"]}}),),
    )
    return conn


@pytest.mark.parametrize(
    ("template", "params"),
    [
        ("message_count", dict(person_ids=[A, B], device_ids=["dev:p1"], window=MARCH,
                               expected_count=2, count_op="eq")),
        ("no_contact", dict(person_ids=[A, B], window=APRIL)),
    ],
)  # fmt: skip
def test_embedded_copies_are_not_counted(template, params) -> None:
    """A copy carried inside another message is never counted beside the message it copies:
    count and absence outcomes and wording are the same as for the case without the copies."""
    plain = check(someone_elses(without_undated_row(build()), CEE), template, **params)
    with_copies = check(
        _with_embedded_copies(someone_elses(without_undated_row(build()), CEE)), template, **params
    )
    assert plain.outcome is CheckOutcome.PASS
    assert with_copies.outcome is CheckOutcome.PASS
    assert with_copies.detail == plain.detail
    assert set(with_copies.record_ids) == set(plain.record_ids)
    assert not {"msg:p1:e1", "msg:p1:e2"} & set(with_copies.record_ids)


@pytest.mark.parametrize(
    ("template", "params"),
    [
        ("record_time", dict(quoted_text="see you at noon", person_ids=[A, B],
                             window=window(D(2026, 3, 10, 11), D(2026, 3, 10, 12),
                                           "11 a.m. New York time"))),
        # both phones: the copy sits on p1, and a sender check reads only the phones it names
        ("sender", dict(quoted_text="see you at noon", person_ids=[B],
                        device_ids=["dev:p1", "dev:p2"])),
    ],
)  # fmt: skip
def test_a_copy_carrying_the_quoted_words_makes_the_check_inconclusive(template, params) -> None:
    """A quote-picked check keeps a copy that carries the same words: the copy's sender and
    time are not verified, so the outcome is inconclusive and names the copy."""
    plain = check(without_undated_row(build()), template, **params)
    with_copies = check(_with_embedded_copies(without_undated_row(build())), template, **params)
    assert plain.outcome is CheckOutcome.PASS
    assert with_copies.outcome is CheckOutcome.INCONCLUSIVE
    assert "msg:p1:e1" in with_copies.record_ids


def test_a_copy_recipient_is_not_a_participant_of_the_thread_that_carried_it() -> None:
    """A thread titled with the handle names its real participants only: the recipient of an
    embedded copy inside it is the copy's addressee, not someone in that conversation."""
    from core.audit.checks._common import CaseData, resolve_handle

    conn = build()
    conn.execute("INSERT INTO threads VALUES ('t3', 'p1', 'x', NULL, 'SMS', 'Zed')")
    for mid, loc, sender, to in (
        ("msg:p1:z1", "x", "a:p1:c", "a:p1:own"),
        ("msg:p1:z2", "x/Embedded[1]", "a:p1:own", "a:p1:b"),
    ):
        conn.execute(
            "INSERT INTO messages (id, source_id, locator, thread_id, sender_account_id,"
            " direction, body) VALUES (?, 'p1', ?, 't3', ?, 'unknown', 'hi')",
            (mid, loc, sender),
        )
        conn.execute(
            "INSERT INTO message_recipients (message_id, account_id) VALUES (?, ?)", (mid, to)
        )
    data = CaseData(conn)
    assert resolve_handle(data, "Zed", None).keys == {data.accounts["a:p1:c"].key}


def test_handle_resolving_checks_record_the_version_that_skips_copy_recipients() -> None:
    """Handle resolution changed (embedded copies' recipients are no longer thread
    participants), so every check resolving handles records a bumped version."""
    r = check(build(), "sender", quoted_text="see you at noon", person_ids=[B],
              device_ids=["dev:p2"])  # fmt: skip
    assert r.id.endswith("|sender@1.4.11")
    # The last bump of each: a name the case gives another account too holds the check open where
    # that account's records would change its answer (`Party.also`, 2026-12-30)
    # same_account 1.0.2: a service channel finds its accounts on "Native Messages" too (#289)
    # 1.0.4: a name that is part of the other never tells two accounts apart
    # 1.0.8: a handle that is an account's own identifier names it, and two ids one account can
    # have are never told apart
    # 1.0.10: a name the case gives another account too holds the check open (`Party.also`)
    assert CHECKS["same_account"].version == "1.0.10"
    # absence 1.0.2: a row with no recorded receiver is unplaced, never "none found" (#264);
    # 1.1.0: a call naming only the other side is read through the phone's owner; 1.2.0: a
    # phone message service, and a call's side and kind (contracts 0.10.0); 1.2.1: a call that
    # names neither side holds it open; 1.3.0 (and caller 1.1.0, count 1.6.0, sender 1.4.0,
    # time 1.6.0, weekday 1.2.0): a party's number in another spelling holds them open (no two
    # spellings are read as one), and a recipient writing the sender's number in another
    # spelling leaves a row with no receiver (import check F1)
    assert CHECKS["absence"].version == "1.4.13"
    assert CHECKS["caller"].version == "1.2.10"
    # The checks that match a quote's text record the fold (curly quotes, runs of spaces).
    # weekday 1.0.3, time 1.1.1 and count 1.2.1: a row that names no sender or no receiver
    # keeps them from passing or failing as if it were not there (#264).
    # weekday 1.1.0: a message that may be on the service named holds it open; 1.1.1: never
    # passes on such messages alone (#289).
    assert CHECKS["weekday"].version == "1.2.12"
    # The sender check fails only on a record or a confirmed fact (1.1.0), and neither it nor
    # the time check rests on words found only inside a longer sentence (1.2.0, 1.1.0).
    # Both hold a copy that may be on a service the channels name open (1.3.0, 0.10.0).
    assert CHECKS["sender"].version == "1.4.11"
    # and a call is on the app named beside "call"; 1.2.1: the searched line keeps the claim's
    # case; 1.4.0: a received message is to the phone's owner (#307); 1.5.0: a stated call
    # length no call in the window has fails (policy P1); 1.6.0: a copy or call on another
    # spelling of a party's number keeps it from failing (#323).
    assert CHECKS["time"].version == "1.6.14"
    # and counts calls (validation fill f), holds "at most" and "exactly" open on rows that
    # name no side (1.2.1), never passes or fails on look-alike rows (1.3.0, 1.3.1), and counts
    # a call naming only the other side through the phone's owner (1.4.0), holds rows with no
    # words as look-alikes too (1.4.1), and reads a service, a call's side and kind (1.5.0);
    # 1.5.1: a call that names neither side holds "exactly" and "at most" open
    assert CHECKS["count"].version == "1.6.16"


def _typed(conn: sqlite3.Connection, body: str) -> sqlite3.Connection:
    conn.execute("UPDATE messages SET body = ? WHERE id = 'msg:p2:2'", (body,))
    return conn


@pytest.mark.parametrize(
    ("body", "quoted"),
    [
        ("I\u2019m at the dock", "I'm at the dock"),  # the phone kept a curly apostrophe
        ("I'm at the dock", "I\u2019m at the dock"),  # the claim has one
        ("He said \u201cgo\u201d now", 'He said "go" now'),
        ("Yay!  Do we go?", "Yay! Do we go?"),  # two spaces in the export, one in the claim
        ("Yay!\nDo we go?", "Yay! Do we go?"),
        ("Yay! Do we go?", "Yay!  Do we go?"),  # the fold applies to both sides
    ],
)
def test_the_text_match_reads_curly_quotes_as_straight_and_space_runs_as_one(
    body: str, quoted: str
) -> None:
    conn = _typed(build(), body)
    r = check(conn, "sender", quoted_text=quoted, person_ids=[B], device_ids=["dev:p2"])
    assert r.outcome is CheckOutcome.PASS and r.record_ids == ("msg:p2:2",)
    assert "curly quotes read as straight and runs of spaces as one" in r.searched
    t = check(conn, "record_time", quoted_text=quoted, person_ids=[B], window=MARCH)
    assert t.outcome is CheckOutcome.PASS and t.record_ids == ("msg:p2:2",)


@pytest.mark.parametrize(
    "quoted",
    [
        "Im at the dock",  # a missing apostrophe is not folded in
        "I`m at the dock",  # nor is a backtick
        "I'm at the do",  # still word-aligned
        "i'm at the dock",  # and case still counts
    ],
)
def test_the_fold_changes_nothing_else(quoted: str) -> None:
    conn = _typed(build(), "I\u2019m at the dock")
    r = check(conn, "sender", quoted_text=quoted, person_ids=[B], device_ids=["dev:p2"])
    assert r.outcome is CheckOutcome.INCONCLUSIVE and "Not found does not mean" in r.detail


def test_quote_verification_stays_exact() -> None:
    from core.audit.quotes import verify_quote

    assert not verify_quote("I'm at the dock", "I\u2019m at the dock")
    assert not verify_quote("Yay! Do", "Yay!  Do")


def _with_calls(
    conn: sqlite3.Connection, times: list[str], durations: list[int | None] | None = None
) -> sqlite3.Connection:
    for i, ts in enumerate(times):
        conn.execute(
            "INSERT INTO calls (id, source_id, locator, device_id, app, from_account_id,"
            " to_account_id, direction, ts_utc, duration_s) VALUES (?, 'p1', 'x', 'dev:p1',"
            " 'SMS', 'a:p1:own', 'a:p1:b', 'outgoing', ?, ?)",
            (f"call:p1:{i}", ts, 60 if durations is None else durations[i]),
        )
    return conn


def test_a_count_of_calls_counts_calls_and_never_fails() -> None:
    # Fill f: with 'call' among the channels the count check counts calls, not messages.
    conn = _with_calls(build(), ["2026-03-10T15:00:00Z", "2026-03-12T15:00:00Z"])
    common = dict(person_ids=[A, B], device_ids=["dev:p1"], window=MARCH, channels=["call"])
    r = check(conn, "message_count", expected_count=2, count_op="eq", **common)
    assert r.outcome is CheckOutcome.PASS, r.detail
    assert r.record_ids == ("call:p1:0", "call:p1:1") and "Counted 2 calls" in r.detail
    # More rows than the claim says is no fail: calls that did not connect stay in the log.
    r = check(conn, "message_count", expected_count=1, count_op="eq", **common)
    assert r.outcome is CheckOutcome.INCONCLUSIVE and "never fails" in r.detail
    # Another app's calls are not counted when an app is named.
    r = check(conn, "message_count", expected_count=2, count_op="eq",
              **{**common, "channels": ["call", "Signal"]})  # fmt: skip
    assert r.outcome is CheckOutcome.INCONCLUSIVE and "Counted 0 calls" in r.detail


def test_an_exact_call_count_on_one_app_is_held_open_by_another_apps_call_with_the_number():
    # Two calls with Bee on the phone's SMS app, and one WhatsApp call with an account of
    # Bee's number: "exactly" or "at most" two on SMS may miss it; "at least" two still holds
    # (Claude review on #287).
    conn = _with_calls(build(), ["2026-03-10T15:00:00Z", "2026-03-12T15:00:00Z"])
    conn.execute(
        "INSERT INTO accounts VALUES ('a:p1:wb', 'p1', 'x', NULL, 'WhatsApp',"
        " '15550000002@s.whatsapp.net', NULL)"
    )
    common = dict(person_ids=[A, B], device_ids=["dev:p1"], window=MARCH, channels=["call", "SMS"])
    for op in ("eq", "le"):
        r = check(conn, "message_count", expected_count=2, count_op=op, **common)
        assert r.outcome is CheckOutcome.PASS, (op, r.detail)
    conn.execute(
        "INSERT INTO calls (id, source_id, locator, device_id, app, from_account_id,"
        " to_account_id, direction, ts_utc, duration_s) VALUES ('call:p1:w', 'p1', 'x', 'dev:p1',"
        " 'WhatsApp', NULL, 'a:p1:wb', 'outgoing', '2026-03-14T15:00:00Z', 60)"
    )
    for op in ("eq", "le"):
        r = check(conn, "message_count", expected_count=2, count_op=op, **common)
        assert r.outcome is CheckOutcome.INCONCLUSIVE, (op, r.detail)
        assert "1 calls on other apps are with an account of the same number" in r.detail
        assert "call:p1:w" in r.detail and "call:p1:w" in r.record_ids
    r = check(conn, "message_count", expected_count=2, count_op="ge", **common)
    assert r.outcome is CheckOutcome.PASS, r.detail
    assert "call:p1:w" not in r.record_ids
    # With no app named the count reads every app, so nothing is elsewhere.
    r = check(conn, "message_count", expected_count=3, count_op="ge",
              **{**common, "channels": ["call"]})  # fmt: skip
    assert "other apps" not in r.detail


def test_the_phones_own_number_on_another_app_is_not_another_persons_call():
    # Ay's number as the other phone records it (a:p2:a, no device_id) is this phone's own
    # (a:p1:own): a WhatsApp account of that number on this phone is the owner, so its calls
    # do not hold an SMS call count open (Claude review on #287).
    conn = _with_calls(build(), ["2026-03-10T15:00:00Z", "2026-03-12T15:00:00Z"])
    conn.execute(
        "INSERT INTO accounts VALUES ('a:p1:wa', 'p1', 'x', NULL, 'WhatsApp',"
        " '15550000001@s.whatsapp.net', NULL)"
    )
    conn.execute(
        "INSERT INTO calls (id, source_id, locator, device_id, app, from_account_id,"
        " to_account_id, direction, ts_utc, duration_s) VALUES ('call:p1:w', 'p1', 'x', 'dev:p1',"
        " 'WhatsApp', 'a:p1:wa', 'a:p1:c', 'outgoing', '2026-03-14T15:00:00Z', 60)"
    )
    common = dict(person_ids=[A, B], device_ids=["dev:p1"], window=MARCH, channels=["call", "SMS"])
    for op in ("eq", "le"):
        r = check(conn, "message_count", expected_count=2, count_op=op, **common)
        assert r.outcome is CheckOutcome.PASS, (op, r.detail)
        assert "other apps" not in r.detail


def test_another_countrys_number_sharing_the_owners_last_ten_digits_still_holds_a_count_open():
    # Bee's +44 555 000 0001 ends in the owner's ten digits (+1 555 000 0001) but is another
    # number: Bee's WhatsApp call still holds an "exactly"/"at most" SMS count open
    # (CodeRabbit on #287)
    conn = _with_calls(build(), ["2026-03-10T15:00:00Z", "2026-03-12T15:00:00Z"])
    conn.execute("UPDATE accounts SET identifier = '+44 555 000 0001' WHERE id = 'a:p1:b'")
    conn.execute("UPDATE accounts SET identifier = '+445550000001' WHERE id = 'a:p2:own'")
    conn.execute(
        "INSERT INTO accounts VALUES ('a:p1:wa', 'p1', 'x', NULL, 'WhatsApp',"
        " '445550000001@s.whatsapp.net', NULL)"
    )
    conn.execute(
        "INSERT INTO calls (id, source_id, locator, device_id, app, from_account_id,"
        " to_account_id, direction, ts_utc, duration_s) VALUES ('call:p1:w', 'p1', 'x', 'dev:p1',"
        " 'WhatsApp', NULL, 'a:p1:wa', 'outgoing', '2026-03-14T15:00:00Z', 60)"
    )
    common = dict(person_ids=[A, B], device_ids=["dev:p1"], window=MARCH, channels=["call", "SMS"])
    for op in ("eq", "le"):
        r = check(conn, "message_count", expected_count=2, count_op=op, **common)
        assert r.outcome is CheckOutcome.INCONCLUSIVE, (op, r.detail)
        assert "call:p1:w" in r.record_ids


def test_a_short_international_number_still_holds_a_count_open():
    # Bee's 9-digit number (+376 123456) and its WhatsApp twin are matched whole, not dropped
    # for having fewer than ten digits (CodeRabbit on #287)
    conn = _with_calls(build(), ["2026-03-10T15:00:00Z", "2026-03-12T15:00:00Z"])
    conn.execute("UPDATE accounts SET identifier = '+376 123456' WHERE id = 'a:p1:b'")
    conn.execute("UPDATE accounts SET identifier = '+376123456' WHERE id = 'a:p2:own'")
    conn.execute(
        "INSERT INTO accounts VALUES ('a:p1:wb', 'p1', 'x', NULL, 'WhatsApp',"
        " '376123456@s.whatsapp.net', NULL)"
    )
    conn.execute(
        "INSERT INTO calls (id, source_id, locator, device_id, app, from_account_id,"
        " to_account_id, direction, ts_utc, duration_s) VALUES ('call:p1:w', 'p1', 'x', 'dev:p1',"
        " 'WhatsApp', NULL, 'a:p1:wb', 'outgoing', '2026-03-14T15:00:00Z', 60)"
    )
    common = dict(person_ids=[A, B], device_ids=["dev:p1"], window=MARCH, channels=["call", "SMS"])
    for op in ("eq", "le"):
        r = check(conn, "message_count", expected_count=2, count_op=op, **common)
        assert r.outcome is CheckOutcome.INCONCLUSIVE, (op, r.detail)
        assert "call:p1:w" in r.record_ids
    r = check(conn, "message_count", expected_count=2, count_op="ge", **common)
    assert r.outcome is CheckOutcome.PASS, r.detail


def test_a_copy_of_the_owners_number_is_no_twin_of_a_number_sharing_its_last_ten_digits():
    # Bee (+44 555 000 0001) shares the owner's last ten digits (+1 555 000 0001). The owner's
    # own WhatsApp account (15550000001@...) is the owner, so its call with Cee holds nothing
    # open (CodeRabbit on #287)
    conn = _with_calls(build(), ["2026-03-10T15:00:00Z", "2026-03-12T15:00:00Z"])
    conn.execute("UPDATE accounts SET identifier = '+44 555 000 0001' WHERE id = 'a:p1:b'")
    conn.execute("UPDATE accounts SET identifier = '+445550000001' WHERE id = 'a:p2:own'")
    conn.execute(
        "INSERT INTO accounts VALUES ('a:p1:wa', 'p1', 'x', NULL, 'WhatsApp',"
        " '15550000001@s.whatsapp.net', NULL)"
    )
    conn.execute(
        "INSERT INTO calls (id, source_id, locator, device_id, app, from_account_id,"
        " to_account_id, direction, ts_utc, duration_s) VALUES ('call:p1:w', 'p1', 'x', 'dev:p1',"
        " 'WhatsApp', 'a:p1:wa', 'a:p1:c', 'outgoing', '2026-03-14T15:00:00Z', 60)"
    )
    common = dict(person_ids=[A, B], device_ids=["dev:p1"], window=MARCH, channels=["call", "SMS"])
    for op in ("eq", "le"):
        r = check(conn, "message_count", expected_count=2, count_op=op, **common)
        assert r.outcome is CheckOutcome.PASS, (op, r.detail)


def test_a_call_with_no_length_may_not_have_connected() -> None:
    # A zero or missing length leaves the count open: "spoke twice" needs two connected calls.
    common = dict(person_ids=[A, B], device_ids=["dev:p1"], window=MARCH, channels=["call"])
    for durations in ([60, 0], [60, None]):
        conn = _with_calls(build(), ["2026-03-10T15:00:00Z", "2026-03-12T15:00:00Z"], durations)
        for op in ("eq", "ge"):
            r = check(conn, "message_count", expected_count=2, count_op=op, **common)
            assert r.outcome is CheckOutcome.INCONCLUSIVE, (durations, op, r.detail)
            assert "may not have connected" in r.detail
            assert not FORBIDDEN_WORDS.search(r.detail), r.detail
    # The source's deletion flag is named, as for messages, and does not change the outcome.
    conn = _with_calls(build(), ["2026-03-10T15:00:00Z", "2026-03-12T15:00:00Z"])
    conn.execute("UPDATE calls SET deleted_flag = 1 WHERE id = 'call:p1:0'")
    r = check(conn, "message_count", expected_count=2, count_op="eq", **common)
    assert r.outcome is CheckOutcome.PASS and "1 of them carry the source's deletion" in r.detail


def test_two_calls_seconds_apart_may_be_one_call_stored_twice() -> None:
    conn = _with_calls(build(), ["2026-03-10T15:00:00Z", "2026-03-10T15:00:12Z"])
    r = check(conn, "message_count", person_ids=[A, B], device_ids=["dev:p1"], window=MARCH,
              channels=["call"], expected_count=2, count_op="eq")  # fmt: skip
    assert r.outcome is CheckOutcome.INCONCLUSIVE
    assert "may hold one call twice" in r.detail
    assert not FORBIDDEN_WORDS.search(r.detail), r.detail


def _march_message(conn: sqlite3.Connection, mid: str, sender: str | None, *to: str) -> None:
    conn.execute(
        "INSERT INTO messages (id, source_id, locator, thread_id, sender_account_id, direction,"
        " ts_utc, body) VALUES (?, 'p1', 'x', 't1', ?, 'unknown', '2026-03-12T15:00:00Z', 'hi')",
        (mid, sender),
    )
    for account in to:
        conn.execute(
            "INSERT INTO message_recipients (message_id, account_id) VALUES (?, ?)", (mid, account)
        )


def test_a_count_of_one_sides_messages_counts_only_what_that_side_sent() -> None:
    # Ruling R2. In March Bee sent Ay one message and Ay sent Bee one (two either way).
    conn = someone_elses(without_undated_row(build()), CEE)
    common = dict(person_ids=[A, B], device_ids=["dev:p1"], window=MARCH, count_op="eq")
    for sender, record in ((A, "msg:p1:3"), (B, "msg:p1:2")):
        r = check(conn, "message_count", expected_count=1, sent_by=[sender], **common)
        assert r.outcome is CheckOutcome.PASS, r.detail
        assert r.record_ids == (record,) and "Only messages" in r.searched
    # Fewer than claimed is never a fail; more is.
    r = check(conn, "message_count", expected_count=2, sent_by=[A], **common)
    assert r.outcome is CheckOutcome.INCONCLUSIVE
    _march_message(conn, "msg:p1:7", "a:p1:own", "a:p1:b")
    r = check(conn, "message_count", expected_count=1, sent_by=[A], **common)
    assert r.outcome is CheckOutcome.FAIL, r.detail


def test_a_message_to_the_other_side_with_no_sender_may_be_one_of_them() -> None:
    # The undated message to Ay has no recorded sender: it may be Bee's (Baker Eval on #172).
    conn = build()
    common = dict(person_ids=[A, B], device_ids=["dev:p1"], window=MARCH, sent_by=[B])
    for op in ("eq", "le"):
        r = check(conn, "message_count", expected_count=1, count_op=op, **common)
        assert r.outcome is CheckOutcome.INCONCLUSIVE, (op, r.detail)
        assert "1 messages to person:a" in r.detail and "no recorded sender" in r.detail
        assert not FORBIDDEN_WORDS.search(r.detail), r.detail
    # "At least" still passes on the known ones, and more known than claimed still fails.
    r = check(conn, "message_count", expected_count=1, count_op="ge", **common)
    assert r.outcome is CheckOutcome.PASS, r.detail
    _march_message(conn, "msg:p1:7", "a:p1:b", "a:p1:own")
    r = check(conn, "message_count", expected_count=1, count_op="eq", **common)
    assert r.outcome is CheckOutcome.FAIL, r.detail
    # A message to Bee with no sender is not one Bee sent: Ay's count is not held open by it.
    r = check(conn, "message_count", expected_count=1, count_op="eq", **{**common, "sent_by": [A]})
    assert r.outcome is CheckOutcome.PASS, r.detail


def test_exchanged_messages_pass_only_with_one_each_way_and_never_fail_on_silence() -> None:
    # Ruling R3: each side sent at least one counted message.
    conn = build()
    common = dict(person_ids=[A, B], device_ids=["dev:p1"], window=MARCH, each_way=True)
    r = check(conn, "message_count", expected_count=2, count_op="ge", **common)
    assert r.outcome is CheckOutcome.PASS, r.detail
    assert "sent 1 of them" in r.detail
    conn.execute("DELETE FROM message_recipients WHERE message_id = 'msg:p1:2'")
    conn.execute("DELETE FROM messages WHERE id = 'msg:p1:2'")
    _march_message(conn, "msg:p1:7", "a:p1:own", "a:p1:b")
    r = check(conn, "message_count", expected_count=2, count_op="ge", **common)
    assert r.outcome is CheckOutcome.INCONCLUSIVE, r.detail
    assert "does not mean one was never sent" in r.detail
    assert not FORBIDDEN_WORDS.search(r.detail), r.detail


def test_a_message_each_way_resting_on_look_alike_rows_is_held_open() -> None:
    # Bee's only message repeats Ay's "ok" a second earlier: the two rows may be one message
    # from Ay with Bee's label, so "exchanged at least 2" waits for an expert even though 2 or
    # 3 messages give the same count (CodeRabbit on #265).
    conn = build()
    conn.execute(
        "UPDATE messages SET body = 'ok', ts_utc = '2026-03-10T15:00:29Z' WHERE id = 'msg:p1:2'"
    )
    _march_message(conn, "msg:p1:7", "a:p1:own", "a:p1:b")
    common = dict(person_ids=[A, B], device_ids=["dev:p1"], window=MARCH, each_way=True)
    r = check(conn, "message_count", expected_count=2, count_op="ge", **common)
    assert r.outcome is CheckOutcome.INCONCLUSIVE, r.detail
    assert "an expert must decide" in r.detail
    # Bee's message in its own words: a message each way stands
    conn.execute("UPDATE messages SET body = 'see you' WHERE id = 'msg:p1:2'")
    r = check(conn, "message_count", expected_count=2, count_op="ge", **common)
    assert r.outcome is CheckOutcome.PASS, r.detail


def test_a_count_of_one_sides_messages_reads_look_alikes_on_the_other_side() -> None:
    # Ay's "ok" and Bee's "ok" a second apart may be Bee's one message with Ay's label, so
    # "Ay sent at least 1" waits for an expert; it held when the rows were filtered to Ay's
    # before look-alikes were read (CodeRabbit on #265).
    conn = without_undated_row(build())
    conn.execute(
        "UPDATE messages SET body = 'ok', ts_utc = '2026-03-10T15:00:28Z' WHERE id = 'msg:p1:3'"
    )
    conn.execute(
        "UPDATE messages SET body = 'ok', ts_utc = '2026-03-10T15:00:29Z' WHERE id = 'msg:p1:2'"
    )
    common = dict(person_ids=[A, B], device_ids=["dev:p1"], window=MARCH, sent_by=[A])
    r = check(conn, "message_count", expected_count=1, count_op="ge", **common)
    assert r.outcome is CheckOutcome.INCONCLUSIVE, r.detail
    assert "or the other side's message" in r.detail
    assert {"msg:p1:2", "msg:p1:3"} <= set(r.record_ids)  # both "ok" rows are cited
    conn.execute("UPDATE messages SET body = 'see you' WHERE id = 'msg:p1:2'")
    r = check(conn, "message_count", expected_count=1, count_op="ge", **common)
    assert r.outcome is CheckOutcome.PASS, r.detail


def test_one_wordless_message_stored_twice_never_passes_a_count_of_two() -> None:
    # import check 2026-12-19: Bee's picture-only message held twice, same time and sender, no
    # words in either row. "Bee sent at least 2" passed on n = 2, twins = 0 (count 1.4.1).
    conn = without_undated_row(build())
    _march_message(conn, "msg:p1:7", "a:p1:b", "a:p1:own")
    conn.execute(
        "UPDATE messages SET body = '', ts_utc = '2026-03-10T15:00:00Z'"
        " WHERE id IN ('msg:p1:2', 'msg:p1:7')"
    )
    common = dict(person_ids=[A, B], device_ids=["dev:p1"], window=MARCH, sent_by=[B])
    # with no attachment either, neither row is a message to count (bug hunt I3, 2026-12-30)
    r = check(conn, "message_count", expected_count=1, count_op="ge", **common)
    assert r.outcome is not CheckOutcome.PASS and "no attachment stored" in r.detail
    for n in (2, 7):
        conn.execute(
            "INSERT INTO attachments (id, source_id, locator, message_id, file_name)"
            " VALUES (?, 'p1', 'x', ?, 'a.jpg')",
            (f"att:{n}", f"msg:p1:{n}"),
        )
    r = check(conn, "message_count", expected_count=2, count_op="ge", **common)
    assert r.outcome is CheckOutcome.INCONCLUSIVE, r.detail
    assert "have no words beside another row with none" in r.detail
    assert {"msg:p1:2", "msg:p1:7"} <= set(r.record_ids)
    # a second message with words of its own is a second message
    conn.execute("UPDATE messages SET body = 'see you' WHERE id = 'msg:p1:7'")
    r = check(conn, "message_count", expected_count=2, count_op="ge", **common)
    assert r.outcome is CheckOutcome.PASS, r.detail
    assert "no words" not in r.detail


def test_a_count_of_one_sides_messages_reads_look_alikes_on_rows_with_no_receiver() -> None:
    # Ay sent "ok" and "hi"; Bee's "ok" a second after Ay's names no receiver. "Ay sent exactly
    # 1" failed on Ay's two rows, though Ay's "ok" may be a copy of Bee's message (CodeRabbit on
    # #265). With other words in Bee's row, the two rows of Ay's still fail it.
    conn = without_undated_row(build())
    conn.execute(
        "UPDATE messages SET body = 'ok', ts_utc = '2026-03-10T15:00:28Z' WHERE id = 'msg:p1:3'"
    )
    conn.execute(
        "UPDATE messages SET body = 'ok', ts_utc = '2026-03-10T15:00:29Z' WHERE id = 'msg:p1:2'"
    )
    conn.execute("DELETE FROM message_recipients WHERE message_id = 'msg:p1:2'")
    _march_message(conn, "msg:p1:7", "a:p1:own", "a:p1:b")
    common = dict(person_ids=[A, B], device_ids=["dev:p1"], window=MARCH, sent_by=[A])
    r = check(conn, "message_count", expected_count=1, count_op="eq", **common)
    assert r.outcome is CheckOutcome.INCONCLUSIVE, r.detail
    conn.execute("UPDATE messages SET body = 'fine' WHERE id = 'msg:p1:2'")
    r = check(conn, "message_count", expected_count=1, count_op="eq", **common)
    assert r.outcome is CheckOutcome.FAIL, r.detail


def test_a_message_each_way_reads_look_alikes_on_rows_with_no_receiver() -> None:
    # Ay's "ok" to Bee, Bee's "ok" a second later to no one named, and Bee's "sure": "they
    # exchanged at least 2" passed, though both "ok" rows may be Bee's message and Ay sent
    # none (CodeRabbit on #265). Bee's row is never counted; it is read for look-alikes and
    # cited. With other words in it, a message each way stands.
    conn = without_undated_row(build())
    conn.execute(
        "UPDATE messages SET body = 'ok', ts_utc = '2026-03-10T15:00:28Z' WHERE id = 'msg:p1:3'"
    )
    conn.execute("UPDATE messages SET body = 'sure' WHERE id = 'msg:p1:2'")
    _march_message(conn, "msg:p1:8", "a:p1:b")
    conn.execute(
        "UPDATE messages SET body = 'ok', ts_utc = '2026-03-10T15:00:29Z' WHERE id = 'msg:p1:8'"
    )
    common = dict(person_ids=[A, B], device_ids=["dev:p1"], window=MARCH, each_way=True)
    r = check(conn, "message_count", expected_count=2, count_op="ge", **common)
    assert r.outcome is CheckOutcome.INCONCLUSIVE, r.detail
    assert "an expert must decide" in r.detail
    assert "msg:p1:8" in r.record_ids
    conn.execute("UPDATE messages SET body = 'fine' WHERE id = 'msg:p1:8'")
    r = check(conn, "message_count", expected_count=2, count_op="ge", **common)
    assert r.outcome is CheckOutcome.PASS, r.detail
    # a fail on the counted rows cites them alone (CodeRabbit on #265)
    conn.execute("UPDATE messages SET body = 'ok' WHERE id = 'msg:p1:8'")
    r = check(conn, "message_count", expected_count=1, count_op="eq", **common)
    assert r.outcome is CheckOutcome.FAIL, r.detail
    assert "msg:p1:8" not in r.record_ids
    assert "each way rests" not in r.detail  # no expert needed for that fail
    # Bee's "sure" with its own copy to no one named still holds Bee's message, so only the
    # "ok" copy is cited (CodeRabbit on #265)
    (sure_at,) = conn.execute("SELECT ts_utc FROM messages WHERE id = 'msg:p1:2'").fetchone()
    _march_message(conn, "msg:p1:9", "a:p1:b")
    # one second after the original, in the same look-alike group
    assert sure_at[17:19] == "00", sure_at
    later = f"{sure_at[:17]}01{sure_at[19:]}"
    conn.execute("UPDATE messages SET body = 'sure', ts_utc = ? WHERE id = 'msg:p1:9'", (later,))
    r = check(conn, "message_count", expected_count=2, count_op="ge", **common)
    assert r.outcome is CheckOutcome.INCONCLUSIVE, r.detail
    assert "msg:p1:8" in r.record_ids
    assert "msg:p1:9" not in r.record_ids
    conn.execute("DELETE FROM messages WHERE id = 'msg:p1:9'")
    # Ay's own copy with no receiver keeps Ay's message Ay's (CodeRabbit on #265)
    conn.execute("UPDATE messages SET sender_account_id = 'a:p1:own' WHERE id = 'msg:p1:8'")
    r = check(conn, "message_count", expected_count=2, count_op="ge", **common)
    assert r.outcome is CheckOutcome.PASS, r.detail


def test_a_row_with_no_receiver_can_join_two_counted_rows_into_one_message() -> None:
    # Ay's "ok" at 28 and 32 seconds are two messages, but Ay's "ok" at 30 seconds to no one
    # named may join them into one, so "at least 3" over them and Bee's "sure" is held open,
    # with the joining row cited (CodeRabbit on #265). Without that row it passes.
    conn = without_undated_row(build())
    conn.execute(
        "UPDATE messages SET body = 'ok', ts_utc = '2026-03-10T15:00:28Z' WHERE id = 'msg:p1:3'"
    )
    conn.execute("UPDATE messages SET body = 'sure' WHERE id = 'msg:p1:2'")
    _march_message(conn, "msg:p1:10", "a:p1:own", "a:p1:b")
    conn.execute(
        "UPDATE messages SET body = 'ok', ts_utc = '2026-03-10T15:00:32Z' WHERE id = 'msg:p1:10'"
    )
    common = dict(person_ids=[A, B], device_ids=["dev:p1"], window=MARCH)
    r = check(conn, "message_count", expected_count=3, count_op="ge", **common)
    assert r.outcome is CheckOutcome.PASS, r.detail
    _march_message(conn, "msg:p1:11", "a:p1:own")
    conn.execute(
        "UPDATE messages SET body = 'ok', ts_utc = '2026-03-10T15:00:30Z' WHERE id = 'msg:p1:11'"
    )
    r = check(conn, "message_count", expected_count=3, count_op="ge", **common)
    assert r.outcome is CheckOutcome.INCONCLUSIVE, r.detail
    assert "msg:p1:11" in r.record_ids
    # a copy beside one counted row alone takes no message away
    conn.execute("DELETE FROM message_recipients WHERE message_id = 'msg:p1:10'")
    conn.execute("DELETE FROM messages WHERE id = 'msg:p1:10'")
    r = check(conn, "message_count", expected_count=2, count_op="ge", **common)
    assert r.outcome is CheckOutcome.PASS, r.detail


@pytest.mark.parametrize(
    "extra",
    [
        dict(sent_by=[A, B]),  # both sides
        dict(sent_by=[A], channels=["call"]),  # a call log reads no direction here
        dict(each_way=True, channels=["call"]),
    ],
)
def test_a_count_direction_names_one_side_of_messages(extra) -> None:
    params = dict(person_ids=[A, B], device_ids=["dev:p1"], window=MARCH, expected_count=1,
                  count_op="eq", **extra)  # fmt: skip
    with pytest.raises(ValueError, match="sent_by|direction"):
        instantiate("CT", "message_count", params)


def test_a_count_direction_must_name_a_party_and_not_both_ways() -> None:
    from pydantic import ValidationError

    from core.contracts import AssumptionParams

    with pytest.raises(ValidationError, match="does not name"):
        AssumptionParams(person_ids=(A, B), sent_by=("person:c",))
    with pytest.raises(ValidationError, match="do not go together"):
        AssumptionParams(person_ids=(A, B), sent_by=(A,), each_way=True)


@pytest.mark.parametrize("direction", [dict(sent_by=[A]), dict(each_way=True)])
def test_sides_that_share_an_account_give_no_direction(direction) -> None:
    # Ay's own account is also the accounts side: who sent is no side's alone (Codex on #172).
    r = check(build(), "message_count", person_ids=[A], account_ids=["a:p1:own", "a:p1:b"],
              device_ids=["dev:p1"], window=MARCH, expected_count=1, count_op="ge",
              **direction)  # fmt: skip
    assert r.outcome is CheckOutcome.INCONCLUSIVE, r.detail
    assert "share an account" in r.detail


def _chat_row(conn: sqlite3.Connection, mid: str, sender: str | None, ts: str, body: str) -> None:
    # A LEAPP chat row: a sender (or none, for the phone's own message) and no receiver.
    conn.execute(
        "INSERT INTO messages (id, source_id, locator, thread_id, sender_account_id, direction,"
        " ts_utc, body) VALUES (?, 'p1', 'x', 't1', ?, 'unknown', ?, ?)",
        (mid, sender, ts, body),
    )


def test_a_count_over_chat_rows_that_name_no_receiver_never_passes() -> None:
    # Greptile on #264: five LEAPP chat messages from Bee, none naming a receiver, counted
    # zero, and "at most one" passed. Now they hold "at most" and "exactly" open (count 1.2.1).
    conn = without_undated_row(build())
    for i in range(5):
        _chat_row(conn, f"msg:p1:c{i}", "a:p1:b", f"2026-03-20T15:0{i}:00Z", "hey")
    common = dict(person_ids=[A, B], device_ids=["dev:p1"], window=MARCH)
    for op, want in (("le", 2), ("eq", 2)):
        r = check(conn, "message_count", expected_count=want, count_op=op, **common)
        assert r.outcome is CheckOutcome.INCONCLUSIVE, (op, r.detail)
        assert "5 messages name no sender or no receiver" in r.detail
    # The phone's own message in that chat names neither side, and holds the count open too.
    conn = without_undated_row(build())
    _chat_row(conn, "msg:p1:c9", None, "2026-03-20T15:00:00Z", "on my way")
    r = check(conn, "message_count", expected_count=2, count_op="le", **common)
    assert r.outcome is CheckOutcome.INCONCLUSIVE and "msg:p1:c9" in r.detail
    # A row from someone else entirely, as the expert confirmed, is no message between them.
    conn = someone_elses(without_undated_row(build()), CEE)
    _chat_row(conn, "msg:p1:c8", "a:p1:c", "2026-03-20T15:00:00Z", "unrelated")
    r = check(conn, "message_count", expected_count=2, count_op="le", **common)
    assert r.outcome is CheckOutcome.PASS, r.detail


def test_a_chat_where_no_message_names_a_side_holds_counts_and_absence_open() -> None:
    # CodeRabbit on #264: an iOS chat whose rows do not say who sent them stores no sender and
    # no receiver on any row, so no party's chat led to it and "at most" and "no contact"
    # passed. Nothing places such a message, so it may be between the parties.
    conn = without_undated_row(build())
    conn.execute(
        "INSERT INTO threads (id, source_id, locator, device_id, app) VALUES"
        " ('t9', 'p1', 'x', 'dev:p1', 'SMS')"
    )
    conn.execute(
        "INSERT INTO messages (id, source_id, locator, thread_id, sender_account_id, direction,"
        " ts_utc, body) VALUES ('msg:p1:o1', 'p1', 'x', 't9', NULL, 'unknown',"
        " '2026-03-20T15:00:00Z', 'see you'), ('msg:p1:o2', 'p1', 'x', 't9', NULL, 'unknown',"
        " '2026-04-05T12:00:00Z', 'see you')"
    )
    r = check(conn, "message_count", person_ids=[A, B], device_ids=["dev:p1"], window=MARCH,
              expected_count=2, count_op="le")  # fmt: skip
    assert r.outcome is CheckOutcome.INCONCLUSIVE and "msg:p1:o1" in r.detail, r.detail
    r = check(conn, "no_contact", person_ids=[A, B], window=APRIL)
    assert r.outcome is CheckOutcome.INCONCLUSIVE and r.record_ids == ("msg:p1:o2",), r.detail


def test_a_call_count_over_calls_that_name_no_other_side_never_passes() -> None:
    conn = _with_calls(without_undated_row(build()), ["2026-03-10T15:00:00Z"])
    conn.execute(
        "INSERT INTO calls (id, source_id, locator, device_id, app, from_account_id,"
        " to_account_id, direction, ts_utc, duration_s) VALUES ('call:p1:x', 'p1', 'x', 'dev:p1',"
        " 'SMS', 'a:p1:b', NULL, 'incoming', '2026-03-12T15:00:00Z', 60)"
    )
    common = dict(person_ids=[A, B], device_ids=["dev:p1"], window=MARCH, channels=["call"])
    # The row is on Ay's phone (dev:p1) and names only Bee: by the phone's one confirmed
    # device_owner stipulation it is a call between them, so it is counted (count 1.4.0), and a
    # call count still never fails.
    r = check(conn, "message_count", expected_count=1, count_op="le", **common)
    assert r.outcome is CheckOutcome.INCONCLUSIVE and "call:p1:x" in r.record_ids, r.detail
    assert "Counted 2 calls" in r.detail
    r = check(conn, "message_count", expected_count=1, count_op="ge", **common)
    assert r.outcome is CheckOutcome.PASS, r.detail


def test_absence_reads_a_call_naming_only_the_other_side_through_the_phones_owner() -> None:
    # absence 1.1.0: a call on Ay's phone (dev:p1) that names only Bee is a call between them
    # by the phone's one confirmed device_owner stipulation, as the time check reads it: found.
    conn = _with_calls(without_undated_row(build()), ["2026-03-10T15:00:00Z"])
    conn.execute(
        "INSERT INTO calls (id, source_id, locator, device_id, app, from_account_id,"
        " to_account_id, direction, ts_utc, duration_s) VALUES ('call:p1:x', 'p1', 'x', 'dev:p1',"
        " 'SMS', 'a:p1:b', NULL, 'incoming', '2026-03-12T15:00:00Z', 60)"
    )
    common = dict(person_ids=[A, B], device_ids=["dev:p1"], window=MARCH, channels=["call"])
    r = check(conn, "no_contact", **common)
    assert r.outcome is CheckOutcome.FAIL and "call:p1:x" in r.record_ids, r.detail
    # Without the owner stipulation nothing makes Ay the phone's side: the row is unplaced.
    conn.execute("DELETE FROM stipulations WHERE subject_id = 'dev:p1'")
    r = check(conn, "no_contact", **common)
    assert r.outcome is not CheckOutcome.FAIL or "call:p1:x" not in r.record_ids, r.detail


def test_absence_reads_the_phones_own_message_in_a_chat_with_a_party() -> None:
    # A LEAPP chat with Bee holds the phone's own message with no sender and no receiver: it
    # may be contact with Bee, so "no contact" cannot pass.
    conn = without_undated_row(build())
    _chat_row(conn, "msg:p1:c9", None, "2026-04-05T12:00:00Z", "on my way")
    r = check(conn, "no_contact", person_ids=[A, B], window=APRIL)
    assert r.outcome is CheckOutcome.INCONCLUSIVE
    assert r.record_ids == ("msg:p1:c9",)


def test_a_message_with_the_words_that_names_no_receiver_keeps_time_from_failing() -> None:
    # The quoted words are on a message Bee sent at 15:00Z on March 10 (outside this window),
    # and on a chat row from Bee that names no receiver: that row may be the one described.
    w = window(D(2026, 3, 20, 11), D(2026, 3, 20, 12), "11 a.m. on March 20")
    conn = without_undated_row(build())
    common = dict(quoted_text="see you at noon", person_ids=[B, A], device_ids=["dev:p1"])
    assert check(conn, "record_time", window=w, **common).outcome is CheckOutcome.FAIL
    _chat_row(conn, "msg:p1:c7", "a:p1:b", "2026-03-20T15:30:00Z", "see you at noon")
    r = check(conn, "record_time", window=w, **common)
    assert r.outcome is CheckOutcome.INCONCLUSIVE, r.detail
    assert "name no sender or no receiver" in r.detail


def test_time_reads_a_received_message_with_no_receiver_as_to_the_phones_owner() -> None:
    # time 1.3.0: Bee's message on Ay's phone (dev:p1) was received there, and LEAPP stores no
    # receiver; by the phone's one confirmed device_owner stipulation it is to Ay, so the words
    # at another time fail the claim instead of holding it open.
    w = window(D(2026, 3, 20, 11), D(2026, 3, 20, 12), "11 a.m. on March 20")
    conn = without_undated_row(build())
    conn.execute(
        "INSERT INTO messages (id, source_id, locator, thread_id, sender_account_id, direction,"
        " ts_utc, body) VALUES ('msg:p1:r1', 'p1', 'x', 't1', 'a:p1:b', 'incoming',"
        " '2026-03-20T17:30:00Z', 'pick me up at the dock')"
    )
    common = dict(quoted_text="pick me up at the dock", person_ids=[B, A], device_ids=["dev:p1"])
    # Another importer's blank receiver is left as it is (Claude review on #307), even in a
    # Native Messages thread, as a UFDR stores a phone's messages (Claude duet on fb295bf).
    conn.execute("UPDATE threads SET app = 'Native Messages' WHERE id = 't1'")
    r = check(conn, "record_time", window=w, **common)
    assert r.outcome is CheckOutcome.INCONCLUSIVE, r.detail
    assert "stores no receiver" not in r.detail
    # LEAPP's phone messages (Native Messages on a LEAPP source) store no receiver when received.
    conn.execute("UPDATE sources SET kind = 'leapp' WHERE id = 'p1'")
    r = check(conn, "record_time", window=w, **common)
    assert r.outcome is CheckOutcome.FAIL and r.record_ids == ("msg:p1:r1",), r.detail
    assert "stores no receiver" in r.detail and "device_owner" in r.detail
    # Cee's received message names neither party as its sender: never read as between them.
    conn.execute("UPDATE messages SET sender_account_id = 'a:p1:c' WHERE id = 'msg:p1:r1'")
    r = check(conn, "record_time", window=w, **common)
    assert r.outcome is CheckOutcome.INCONCLUSIVE and "msg:p1:r1" not in r.record_ids, r.detail


def test_time_passes_on_a_received_message_read_as_to_the_phones_owner() -> None:
    # Claude duet on 855aeb7 (#307): the pass side. Bee's LEAPP message received on Ay's phone
    # inside the window passes; on a source that holds two phones it is not read as to Ay.
    w = window(D(2026, 3, 20, 11), D(2026, 3, 20, 12), "11 a.m. on March 20")
    conn = without_undated_row(build())
    conn.execute(
        "INSERT INTO messages (id, source_id, locator, thread_id, sender_account_id, direction,"
        " ts_utc, body) VALUES ('msg:p1:r2', 'p1', 'x', 't1', 'a:p1:b', 'incoming',"
        " '2026-03-20T15:30:00Z', 'pick me up at the dock')"
    )
    conn.execute("UPDATE sources SET kind = 'leapp' WHERE id = 'p1'")
    conn.execute("UPDATE threads SET app = 'Native Messages' WHERE id = 't1'")
    common = dict(quoted_text="pick me up at the dock", person_ids=[B, A], device_ids=["dev:p1"])
    r = check(conn, "record_time", window=w, **common)
    assert r.outcome is CheckOutcome.PASS and r.record_ids == ("msg:p1:r2",), r.detail
    conn.execute("INSERT INTO devices VALUES ('dev:p1b', 'p1', 'y', 'phone', NULL, NULL, NULL)")
    r = check(conn, "record_time", window=w, **common)
    assert r.outcome is not CheckOutcome.PASS, r.detail


def test_time_never_reads_a_message_of_unknown_direction_as_to_the_phones_owner() -> None:
    # A row whose direction the source did not give may be the phone's own: no receiver is read.
    w = window(D(2026, 3, 20, 11), D(2026, 3, 20, 12), "11 a.m. on March 20")
    conn = without_undated_row(build())
    _chat_row(conn, "msg:p1:c7", "a:p1:b", "2026-03-20T17:30:00Z", "pick me up at the dock")
    # on a LEAPP source's Native Messages, so only the direction guard keeps the row from
    # being read as to the owner (Claude duet on bd3f631)
    conn.execute("UPDATE sources SET kind = 'leapp' WHERE id = 'p1'")
    conn.execute("UPDATE threads SET app = 'Native Messages' WHERE id = 't1'")
    r = check(conn, "record_time", window=w, quoted_text="pick me up at the dock",
              person_ids=[B, A], device_ids=["dev:p1"])  # fmt: skip
    assert r.outcome is CheckOutcome.INCONCLUSIVE, r.detail
    assert "stores no receiver" not in r.detail


def test_time_never_reads_an_incoming_chat_app_row_as_to_the_phones_owner() -> None:
    # Claude duet on bd3f631: a LEAPP chat-app row is stored incoming with a sender and no
    # receivers; only Native Messages rows are read as to the phone's owner.
    w = window(D(2026, 3, 20, 11), D(2026, 3, 20, 12), "11 a.m. on March 20")
    conn = without_undated_row(build())
    _chat_row(conn, "msg:p1:c7", "a:p1:b", "2026-03-20T17:30:00Z", "pick me up at the dock")
    conn.execute("UPDATE messages SET direction = 'incoming' WHERE id = 'msg:p1:c7'")
    conn.execute("UPDATE sources SET kind = 'leapp' WHERE id = 'p1'")
    conn.execute("UPDATE threads SET app = 'WhatsApp' WHERE id = 't1'")
    r = check(conn, "record_time", window=w, quoted_text="pick me up at the dock",
              person_ids=[B, A], device_ids=["dev:p1"])  # fmt: skip
    assert r.outcome is CheckOutcome.INCONCLUSIVE, r.detail
    assert "stores no receiver" not in r.detail


def _owner_read_case() -> sqlite3.Connection:
    # Bee's received LEAPP phone message on Ay's phone, with the words outside the window: the
    # row `owners_messages` reads as to the phone's owner, so the time check fails on it.
    conn = without_undated_row(build())
    conn.execute(
        "INSERT INTO messages (id, source_id, locator, thread_id, sender_account_id, direction,"
        " ts_utc, body) VALUES ('msg:p1:r3', 'p1', 'x', 't1', 'a:p1:b', 'incoming',"
        " '2026-03-20T17:30:00Z', 'pick me up at the dock')"
    )
    conn.execute("UPDATE sources SET kind = 'leapp' WHERE id = 'p1'")
    conn.execute("UPDATE threads SET app = 'Native Messages' WHERE id = 't1'")
    return conn


def test_time_reads_a_message_as_to_the_phones_owner_only_inside_every_guard() -> None:
    # Claude duet on fb295bf (#307): each guard of `owners_messages` that changes what is read
    # has a case that fails without it. The base case is read as to Ay and fails.
    w = window(D(2026, 3, 20, 11), D(2026, 3, 20, 12), "11 a.m. on March 20")
    common = dict(quoted_text="pick me up at the dock", person_ids=[B, A], device_ids=["dev:p1"])
    r = check(_owner_read_case(), "record_time", window=w, **common)
    assert r.outcome is CheckOutcome.FAIL and "stores no receiver" in r.detail, r.detail
    # A row that names its receiver is read by that receiver, never as to the phone's owner.
    conn = _owner_read_case()
    conn.execute(
        "INSERT INTO message_recipients (message_id, account_id) VALUES ('msg:p1:r3', 'a:p1:c')"
    )
    r = check(conn, "record_time", window=w, **common)
    assert r.outcome is CheckOutcome.INCONCLUSIVE and "stores no receiver" not in r.detail, r.detail
    # The owner's side with no account: both sides must resolve before a row is read as between
    # them.
    conn = _owner_read_case()
    conn.execute("UPDATE accounts SET device_id = NULL WHERE id = 'a:p1:own'")
    r = check(conn, "record_time", window=w, **common)
    assert r.outcome is CheckOutcome.INCONCLUSIVE and "stores no receiver" not in r.detail, r.detail
    # A sender an expert also tied to the owner may be the owner's own message: never read so.
    conn = _owner_read_case()
    conn.execute(
        "INSERT INTO identity_links VALUES ('link:1', 'a:p1:b', ?, 'confirmed', 'confirmed',"
        " 'expert said so', 'expert:test', '2026-10-07T00:00:00Z')",
        (A,),
    )
    r = check(conn, "record_time", window=w, **common)
    assert r.outcome is not CheckOutcome.FAIL and "stores no receiver" not in r.detail, r.detail


def test_with_one_party_a_row_with_no_receiver_still_holds_time_open() -> None:
    # Claude review on #307: with only Bee named, Bee's row with the words and no receiver may
    # not be the act the claim times (Bee sending it says nothing of Bee receiving it), so it
    # keeps the check from failing, as since 1.1.1.
    w = window(D(2026, 3, 20, 11), D(2026, 3, 20, 12), "11 a.m. on March 20")
    conn = without_undated_row(build())
    _chat_row(conn, "msg:p1:c7", "a:p1:b", "2026-03-20T17:30:00Z", "pick me up at the dock")
    r = check(conn, "record_time", window=w, quoted_text="pick me up at the dock",
              person_ids=[B], device_ids=["dev:p1"])  # fmt: skip
    assert r.outcome is CheckOutcome.INCONCLUSIVE, r.detail
    assert "name no sender or no receiver" in r.detail


def test_absence_is_not_held_open_by_a_third_partys_message_in_the_chat() -> None:
    # CodeRabbit on #264: Cee's message naming no receiver, in a chat that also holds Bee's,
    # cannot be contact between Ay and Bee.
    conn = someone_elses(without_undated_row(build()), CEE)
    assert check(conn, "no_contact", person_ids=[A, B], window=APRIL).outcome is CheckOutcome.PASS
    _chat_row(conn, "msg:p1:c8", "a:p1:c", "2026-04-05T12:00:00Z", "hi all")
    r = check(conn, "no_contact", person_ids=[A, B], window=APRIL)
    assert r.outcome is CheckOutcome.PASS, r.detail


def test_with_one_party_a_message_from_anyone_naming_no_receiver_holds_the_check_open() -> None:
    # CodeRabbit on #264: with only Bee named, Cee's message with no receiver may be to Bee.
    conn = build()
    _chat_row(conn, "msg:p1:c6", "a:p1:c", "2026-03-07T02:00:00Z", "brunch saturday")
    day = window(D(2026, 3, 7), D(2026, 3, 8), "Saturday, March 7")
    r = check(conn, "weekday_date", quoted_text="brunch saturday", person_ids=[B], window=day)
    assert r.outcome is CheckOutcome.INCONCLUSIVE and r.record_ids == ("msg:p1:c6",)
    w = window(D(2026, 3, 20, 11), D(2026, 3, 20, 12), "11 a.m. on March 20")
    conn = without_undated_row(build())
    common = dict(quoted_text="see you at noon", person_ids=[B], device_ids=["dev:p1"])
    assert check(conn, "record_time", window=w, **common).outcome is CheckOutcome.FAIL
    _chat_row(conn, "msg:p1:c7", "a:p1:c", "2026-03-20T15:30:00Z", "see you at noon")
    r = check(conn, "record_time", window=w, **common)
    assert r.outcome is CheckOutcome.INCONCLUSIVE, r.detail
    assert "msg:p1:c7" in r.record_ids  # the outcome rests on it


def test_a_count_held_open_cites_the_rows_that_hold_it_open() -> None:
    # CodeRabbit on #264: record_ids name every record the outcome rests on.
    conn = without_undated_row(build())
    _chat_row(conn, "msg:p1:c9", None, "2026-03-20T15:00:00Z", "on my way")
    common = dict(person_ids=[A, B], device_ids=["dev:p1"], window=MARCH)
    r = check(conn, "message_count", expected_count=2, count_op="le", **common)
    assert r.outcome is CheckOutcome.INCONCLUSIVE and "msg:p1:c9" in r.record_ids
    assert len(r.record_ids) == len(set(r.record_ids))
    r = check(conn, "message_count", expected_count=1, count_op="ge", **common)
    assert r.outcome is CheckOutcome.PASS and "msg:p1:c9" not in r.record_ids


def test_at_most_and_exactly_need_every_app_counted_to_be_read_in_full() -> None:
    # CodeRabbit on #264: a source that read only some apps in full may hold more messages.
    import json

    conn = someone_elses(without_undated_row(build()), CEE)
    common = dict(person_ids=[A, B], device_ids=["dev:p1"], window=MARCH)
    assert check(conn, "message_count", expected_count=2, count_op="le", **common).outcome is (
        CheckOutcome.PASS
    )
    conn.execute(
        "INSERT INTO source_coverage VALUES ('p1', 'leapp', '0', ?)",
        (json.dumps({"apps_read_in_full": ["Native Messages"]}),),
    )
    for op, channels in (("le", []), ("eq", []), ("le", ["SMS"])):
        r = check(conn, "message_count", expected_count=2, count_op=op, channels=channels,
                  **common)  # fmt: skip
        assert r.outcome is CheckOutcome.INCONCLUSIVE, (op, channels, r.detail)
        assert "only some apps" in r.detail
    r = check(conn, "message_count", expected_count=1, count_op="ge", **common)
    assert r.outcome is CheckOutcome.PASS


def test_a_count_that_fails_cites_only_the_rows_it_counted() -> None:
    # CodeRabbit on #264: too many counted is a FAIL that rests on the counted rows alone, so a
    # row that names no receiver is not cited.
    conn = without_undated_row(build())
    _chat_row(conn, "msg:p1:c9", None, "2026-03-20T15:00:00Z", "on my way")
    common = dict(person_ids=[A, B], device_ids=["dev:p1"], window=MARCH)
    r = check(conn, "message_count", expected_count=1, count_op="le", **common)
    assert r.outcome is CheckOutcome.FAIL and "msg:p1:c9" not in r.record_ids


def test_a_count_reads_look_alikes_just_outside_the_window() -> None:
    # Ay's "ok" as March opens and Bee's "ok" a second before it may be Bee's one message with
    # Ay's label, so "Ay sent at least 1" waits for an expert; it passed while rows outside the
    # window were left out of the look-alike groups (CodeRabbit on #265). Bee's row is never
    # counted.
    conn = without_undated_row(build())
    conn.execute(
        "UPDATE messages SET body = 'ok', ts_utc = '2026-03-01T05:00:00Z' WHERE id = 'msg:p1:3'"
    )
    conn.execute(
        "UPDATE messages SET body = 'ok', ts_utc = '2026-03-01T04:59:59Z' WHERE id = 'msg:p1:2'"
    )
    common = dict(person_ids=[A, B], device_ids=["dev:p1"], window=MARCH)
    r = check(conn, "message_count", expected_count=1, count_op="ge", sent_by=[A], **common)
    assert r.outcome is CheckOutcome.INCONCLUSIVE, r.detail
    assert "msg:p1:2" in r.record_ids
    r = check(conn, "message_count", expected_count=1, count_op="eq", **common)
    assert r.outcome is CheckOutcome.INCONCLUSIVE, r.detail
    assert r.detail.startswith("Counted 1")  # the row outside the window is not counted
    conn.execute("UPDATE messages SET body = 'see you' WHERE id = 'msg:p1:2'")
    r = check(conn, "message_count", expected_count=1, count_op="ge", sent_by=[A], **common)
    assert r.outcome is CheckOutcome.PASS, r.detail


# time 1.4.0 (policy P1, Arsh, 2026-12-09): a stated call length, or "answered" (at least one
# second), fails when every call between the two sides in the window has a length outside it.
_P1_WINDOW = window(D(2026, 3, 10, 10, 45), D(2026, 3, 10, 11, 15), "about 11 a.m. on March 10")


def _side_call(conn: sqlite3.Connection, cid: str, frm: str | None, to: str | None,
               ts: str | None, dur: int | None) -> None:  # fmt: skip
    conn.execute(
        "INSERT INTO calls (id, source_id, locator, device_id, app, from_account_id,"
        " to_account_id, direction, ts_utc, duration_s) VALUES (?, 'p1', 'x', 'dev:p1',"
        " 'SMS', ?, ?, 'unknown', ?, ?)",
        (cid, frm, to, ts, dur),
    )


def test_a_call_length_no_call_in_the_window_has_fails_the_time_check() -> None:
    conn = _with_calls(build(), ["2026-03-10T15:00:00Z"], [0])
    common = dict(person_ids=[A, B], device_ids=["dev:p1"], window=_P1_WINDOW, channels=["call"])
    r = check(conn, "record_time", duration_s=(1, 86400), **common)  # "answered"
    assert r.outcome is CheckOutcome.FAIL, r.detail
    assert r.record_ids == ("call:p1:0",)
    assert "0 s" in r.detail and "A call the log does not hold is not seen" in r.detail
    # "Called for less than a minute", "for no more than two minutes": it may be that call.
    for most in (59, 120):
        r = check(conn, "record_time", duration_s=(1, most), **common)
        assert r.outcome is CheckOutcome.INCONCLUSIVE, r.detail
    r = check(conn, "record_time", duration_s=(60, 120), **common)
    assert r.outcome is CheckOutcome.FAIL, r.detail
    # A length the call has passes as before.
    r = check(conn, "record_time", duration_s=(0, 30), **common)
    assert r.outcome is CheckOutcome.PASS, r.detail
    # One party and the one phone searched are the two sides too.
    r = check(conn, "record_time", duration_s=(1, 86400), person_ids=[B], device_ids=["dev:p1"],
              window=_P1_WINDOW, channels=["call"])  # fmt: skip
    assert r.outcome is CheckOutcome.FAIL, r.detail
    # With no phone named, one party has no second side: never a fail.
    r = check(conn, "record_time", duration_s=(1, 86400), person_ids=[B], window=_P1_WINDOW,
              channels=["call"])  # fmt: skip
    assert r.outcome is CheckOutcome.INCONCLUSIVE, r.detail


def test_no_call_in_the_window_is_never_a_length_fail() -> None:
    conn = _with_calls(build(), ["2026-03-12T15:00:00Z"], [0])
    r = check(conn, "record_time", duration_s=(1, 86400), person_ids=[A, B],
              device_ids=["dev:p1"], window=_P1_WINDOW, channels=["call"])  # fmt: skip
    assert r.outcome is CheckOutcome.INCONCLUSIVE, r.detail


@pytest.mark.parametrize(
    ("frm", "to", "ts", "dur"),
    [
        ("a:p1:own", "a:p1:b", "2026-03-10T15:01:00Z", None),  # between them, no length
        ("a:p1:own", "a:p1:b", None, 40),  # between them, no usable time, length fits
        ("a:p1:own", None, "2026-03-10T15:02:00Z", 40),  # Ay's line, no other side named
        (None, None, "2026-03-10T15:02:00Z", 66),  # no side at all (a LEAPP voicemail row)
        (None, None, None, None),  # no side, no time, no length
    ],
)
def test_a_call_that_may_be_the_claims_and_may_fit_keeps_a_length_open(frm, to, ts, dur) -> None:
    conn = _with_calls(build(), ["2026-03-10T15:00:00Z"], [0])
    _side_call(conn, "call:p1:m", frm, to, ts, dur)
    r = check(conn, "record_time", duration_s=(1, 86400), person_ids=[A, B],
              device_ids=["dev:p1"], window=_P1_WINDOW, channels=["call"])  # fmt: skip
    assert r.outcome is CheckOutcome.INCONCLUSIVE, r.detail


@pytest.mark.parametrize(
    ("frm", "to", "ts", "dur"),
    [
        ("a:p1:own", "a:p1:b", None, 0),  # between them, no usable time, length known outside
        (None, None, "2026-03-10T15:02:00Z", 0),  # no side at all, length known outside
        (None, None, "2026-03-11T15:02:00Z", 66),  # no side at all, outside the window
    ],
)
def test_a_call_whose_length_is_known_not_to_fit_never_keeps_it_open(frm, to, ts, dur) -> None:
    conn = _with_calls(build(), ["2026-03-10T15:00:00Z"], [0])
    _side_call(conn, "call:p1:m", frm, to, ts, dur)
    # logged as connected, so its length is the call's (a row logged as neither way holds it
    # open whatever its length; Grok round 1 on #304)
    conn.execute("UPDATE calls SET direction = 'incoming' WHERE id = 'call:p1:m'")
    r = check(conn, "record_time", duration_s=(1, 86400), person_ids=[A, B],
              device_ids=["dev:p1"], window=_P1_WINDOW, channels=["call"])  # fmt: skip
    assert r.outcome is CheckOutcome.FAIL, r.detail


@pytest.mark.parametrize("direction", ["unknown", "missed"])
def test_a_call_logged_as_neither_incoming_nor_outgoing_never_passes_a_length(direction) -> None:
    # An Android voicemail row imports with direction unknown and a length that may be the
    # recording's (2 to 76 s on the public phones): it never makes "answered" or a stated
    # length pass, and it holds the check open (overseer, 2026-12-15).
    conn = _with_calls(build(), ["2026-03-10T15:00:00Z"], [30])
    conn.execute("UPDATE calls SET direction = ? WHERE id = 'call:p1:0'", (direction,))
    common = dict(person_ids=[A, B], device_ids=["dev:p1"], window=_P1_WINDOW, channels=["call"])
    for length in [(1, 86400), (20, 40)]:  # "answered", "lasted about half a minute"
        r = check(conn, "record_time", duration_s=length, **common)
        assert r.outcome is CheckOutcome.INCONCLUSIVE, r.detail
        assert r.record_ids == ("call:p1:0",) and "voicemail" in r.detail
    # A connected call beside it still passes on its own row.
    _side_call(conn, "call:p1:m", "a:p1:own", "a:p1:b", "2026-03-10T15:05:00Z", 30)
    conn.execute("UPDATE calls SET direction = 'incoming' WHERE id = 'call:p1:m'")
    r = check(conn, "record_time", duration_s=(1, 86400), **common)
    assert r.outcome is CheckOutcome.PASS, r.detail
    assert "call:p1:0" not in r.record_ids


# Claude review on #304: a length fail rests only on calls that show the call had another length.
_P1 = dict(duration_s=(1, 86400), window=_P1_WINDOW)


def test_one_party_a_withheld_call_on_the_phone_keeps_a_length_open() -> None:
    conn = _with_calls(build(), ["2026-03-10T15:00:00Z"], [0])
    one = dict(person_ids=[B], device_ids=["dev:p1"], channels=["call"], **_P1)
    r = check(conn, "record_time", **one)
    assert r.outcome is CheckOutcome.FAIL, r.detail  # the control
    # a call to Ay's own line from a withheld number may be Bee's
    _side_call(conn, "call:p1:w", None, "a:p1:own", "2026-03-10T15:03:00Z", 240)
    r = check(conn, "record_time", **one)
    assert r.outcome is CheckOutcome.INCONCLUSIVE, r.detail
    # one naming only someone else's number is a call with them, not a withheld one: with Cee's
    # number tied to no one it may still be Bee's (Claude duet on #304), so it holds
    conn.execute("UPDATE calls SET to_account_id = 'a:p1:c' WHERE id = 'call:p1:w'")
    r = check(conn, "record_time", **one)
    assert r.outcome is CheckOutcome.INCONCLUSIVE, r.detail
    # tied to a third person, it is that person's call
    conn.execute("INSERT INTO persons VALUES ('person:c', 'Cee', 'expert:test')")
    conn.execute(
        "INSERT INTO identity_links VALUES ('link:1', 'a:p1:c', 'person:c', 'confirmed',"
        " 'confirmed', 'expert said so', 'expert:test', '2026-10-07T00:00:00Z')"
    )
    r = check(conn, "record_time", **one)
    assert r.outcome is CheckOutcome.FAIL, r.detail


def test_a_source_that_read_the_app_only_in_part_never_fails_a_length() -> None:
    conn = _with_calls(build(), ["2026-03-10T15:00:00Z"], [0])
    conn.execute("UPDATE calls SET app = 'Signal'")
    both = dict(person_ids=[A, B], device_ids=["dev:p1"], channels=["call", "Signal"], **_P1)
    r = check(conn, "record_time", **both)
    assert r.outcome is CheckOutcome.FAIL, r.detail  # the control
    conn.execute(
        "INSERT INTO source_coverage (source_id, importer, importer_version, payload_json)"
        " VALUES ('p1', 'leapp', '0', ?)",
        ('{"apps_read_in_full": ["sms", "phone"]}',),
    )
    r = check(conn, "record_time", **both)
    assert r.outcome is CheckOutcome.INCONCLUSIVE, r.detail


def test_a_call_logged_as_neither_way_never_grounds_a_length_fail() -> None:
    conn = _with_calls(build(), ["2026-03-10T15:00:00Z"], [0])
    conn.execute("UPDATE calls SET direction = 'unknown'")
    r = check(conn, "record_time", person_ids=[A, B], device_ids=["dev:p1"], channels=["call"],
              **_P1)  # fmt: skip
    assert r.outcome is CheckOutcome.INCONCLUSIVE, r.detail


def test_a_call_with_no_side_on_app_unknown_keeps_a_named_apps_length_open() -> None:
    conn = _with_calls(build(), ["2026-03-10T15:00:00Z"], [0])
    conn.execute("UPDATE calls SET app = 'WhatsApp'")
    both = dict(person_ids=[A, B], device_ids=["dev:p1"], channels=["call", "WhatsApp"], **_P1)
    _side_call(conn, "call:p1:v", None, None, "2026-03-10T15:04:00Z", 600)
    conn.execute("UPDATE calls SET app = 'Telegram' WHERE id = 'call:p1:v'")
    r = check(conn, "record_time", **both)
    assert r.outcome is CheckOutcome.FAIL, r.detail  # another named app's row: the control
    conn.execute("UPDATE calls SET app = 'unknown' WHERE id = 'call:p1:v'")
    r = check(conn, "record_time", **both)
    assert r.outcome is CheckOutcome.INCONCLUSIVE, r.detail


def test_a_missed_row_outside_the_window_holds_nothing_open() -> None:
    conn = _with_calls(build(), ["2026-03-10T15:00:00Z"], [0])
    _side_call(conn, "call:p1:x", "a:p1:b", "a:p1:own", "2026-03-03T15:00:00Z", 600)
    conn.execute("UPDATE calls SET direction = 'missed' WHERE id = 'call:p1:x'")
    r = check(conn, "record_time", person_ids=[A, B], device_ids=["dev:p1"], channels=["call"],
              duration_s=(500, 700), window=_P1_WINDOW)  # fmt: skip
    assert r.outcome is CheckOutcome.FAIL, r.detail
    assert "call:p1:x" not in r.record_ids


# Claude review 2 on #304: more calls that may be the claim's keep a length open.


def test_with_no_app_named_a_call_log_read_only_in_part_never_fails_a_length() -> None:
    conn = _with_calls(build(), ["2026-03-10T15:00:00Z"], [0])
    both = dict(person_ids=[A, B], device_ids=["dev:p1"], channels=["call"], **_P1)
    payload = {"apps_read_in_full": ["sms", "unknown"]}
    conn.execute(
        "INSERT INTO source_coverage (source_id, importer, importer_version, payload_json)"
        " VALUES ('p1', 'leapp', '0', ?)",
        (json.dumps(payload),),
    )
    assert check(conn, "record_time", **both).outcome is CheckOutcome.FAIL  # call log read
    payload["apps_read_in_full"] = ["sms"]
    conn.execute("UPDATE source_coverage SET payload_json = ?", (json.dumps(payload),))
    r = check(conn, "record_time", **both)
    assert r.outcome is CheckOutcome.INCONCLUSIVE, r.detail


def test_the_phone_s_own_owner_with_that_phone_is_one_side_not_two() -> None:
    # "Ay answered a call on Item 1": Ay owns Item 1, so the call's other side is not named,
    # and a row naming only the other number is never seen as Ay's
    conn = _with_calls(build(), ["2026-03-10T15:00:00Z"], [0])
    r = check(conn, "record_time", person_ids=[A], device_ids=["dev:p1"], channels=["call"],
              **_P1)  # fmt: skip
    assert r.outcome is CheckOutcome.INCONCLUSIVE, r.detail
    # Bee with Ay's phone are two sides, as before
    r = check(conn, "record_time", person_ids=[B], device_ids=["dev:p1"], channels=["call"],
              **_P1)  # fmt: skip
    assert r.outcome is CheckOutcome.FAIL, r.detail


# Grok round 1 on #304: a missed or direction-unknown row that may be the claim's call holds
# a length open whatever its length (it may be a voicemail's); a connected one of another
# length does not.
_P1_20_40 = dict(duration_s=(20, 40), window=_P1_WINDOW, channels=["call"])


@pytest.mark.parametrize(
    ("people", "frm", "to", "odd"),
    [
        ([A, B], None, None, "unknown"),  # no side at all
        ([B], None, "a:p1:own", "unknown"),  # one party; the phone's line, other side withheld
        ([A, B], "a:p1:b", None, "missed"),  # Bee's call that names no receiver
    ],
)
def test_a_row_logged_as_neither_way_holds_a_length_open_whatever_its_length(
    people, frm, to, odd
) -> None:
    conn = _with_calls(build(), ["2026-03-10T15:00:00Z"], [0])
    common = dict(person_ids=people, device_ids=["dev:p1"], **_P1_20_40)
    assert check(conn, "record_time", **common).outcome is CheckOutcome.FAIL  # the control
    _side_call(conn, "call:p1:v", frm, to, "2026-03-10T15:04:00Z", 66)
    conn.execute("UPDATE calls SET direction = ? WHERE id = 'call:p1:v'", (odd,))
    r = check(conn, "record_time", **common)
    assert r.outcome is CheckOutcome.INCONCLUSIVE, r.detail
    # the same row logged as connected has a length that is the call's: 66 s is not 20-40 s
    conn.execute("UPDATE calls SET direction = 'incoming' WHERE id = 'call:p1:v'")
    r = check(conn, "record_time", **common)
    assert r.outcome is CheckOutcome.FAIL, r.detail


def test_a_sideless_unknown_row_of_0_s_holds_answered_open() -> None:
    # decided: a voicemail-style row's 0 s may be the recording's, not the call's, so it may
    # still be the answered call (changelog, Grok round 1 on #304)
    conn = _with_calls(build(), ["2026-03-10T15:00:00Z"], [0])
    common = dict(person_ids=[A, B], device_ids=["dev:p1"], channels=["call"], **_P1)
    assert check(conn, "record_time", **common).outcome is CheckOutcome.FAIL  # the control
    _side_call(conn, "call:p1:v", None, None, "2026-03-10T15:04:00Z", 0)
    r = check(conn, "record_time", **common)
    assert r.outcome is CheckOutcome.INCONCLUSIVE, r.detail


# time 1.5.0 (Arsh, 2026-12-21, "Keep it open (Unproven)"; Claude duet on #304): a call that
# may fit, between one party and a number no confirmed link or stipulation ties to anyone
# ("a side that cannot be placed" under signed P1), keeps a length open when the other party is
# a person. Cee's number (a:p1:c) is tied to no one in `build`.
_UNTIED_20_40 = dict(person_ids=[A, B], device_ids=["dev:p1"], **_P1_20_40)


def _untied_call(conn: sqlite3.Connection, frm: str, to: str, ts: str | None, dur: int | None,
                 direction: str = "outgoing") -> None:  # fmt: skip
    _side_call(conn, "call:p1:u", frm, to, ts, dur)
    conn.execute("UPDATE calls SET direction = ? WHERE id = 'call:p1:u'", (direction,))


@pytest.mark.parametrize(
    ("frm", "to", "ts", "dur", "direction"),
    [
        ("a:p1:own", "a:p1:c", "2026-03-10T15:02:00Z", 30, "outgoing"),  # Ay to it, fits
        ("a:p1:c", "a:p1:own", "2026-03-10T15:02:00Z", 30, "incoming"),  # it to Ay, fits
        ("a:p1:own", "a:p1:c", "2026-03-10T15:02:00Z", None, "outgoing"),  # no stored length
        ("a:p1:c", "a:p1:own", None, 30, "incoming"),  # no usable time, fits
        ("a:p1:own", "a:p1:c", "2026-03-10T15:02:00Z", 66, "unknown"),  # neither way: unchanged
        ("a:p1:c", "a:p1:own", "2026-03-10T15:02:00Z", 66, "missed"),  # missed: unchanged
    ],
)
def test_a_call_with_a_number_tied_to_no_one_that_may_fit_keeps_a_length_open(
    frm, to, ts, dur, direction
) -> None:
    conn = _with_calls(build(), ["2026-03-10T15:00:00Z"], [0])
    assert check(conn, "record_time", **_UNTIED_20_40).outcome is CheckOutcome.FAIL  # control
    _untied_call(conn, frm, to, ts, dur, direction)
    r = check(conn, "record_time", **_UNTIED_20_40)
    assert r.outcome is CheckOutcome.INCONCLUSIVE, r.detail


@pytest.mark.parametrize(
    ("frm", "to", "ts", "dur"),
    [
        ("a:p1:own", "a:p1:c", "2026-03-10T15:02:00Z", 66),  # connected, length known outside
        ("a:p1:c", "a:p1:own", "2026-03-11T15:02:00Z", 30),  # fits, but outside the window
    ],
)
def test_a_call_with_an_untied_number_that_cannot_be_the_claims_never_keeps_it_open(
    frm, to, ts, dur
) -> None:
    conn = _with_calls(build(), ["2026-03-10T15:00:00Z"], [0])
    _untied_call(conn, frm, to, ts, dur)
    r = check(conn, "record_time", **_UNTIED_20_40)
    assert r.outcome is CheckOutcome.FAIL, r.detail


def test_a_number_tied_to_a_third_person_is_placed_and_never_keeps_it_open() -> None:
    conn = _with_calls(build(), ["2026-03-10T15:00:00Z"], [0])
    _untied_call(conn, "a:p1:own", "a:p1:c", "2026-03-10T15:02:00Z", 30)
    conn.execute("INSERT INTO persons VALUES ('person:c', 'Cee', 'expert:test')")
    conn.execute(
        "INSERT INTO identity_links VALUES ('link:1', 'a:p1:c', 'person:c', 'confirmed',"
        " 'confirmed', 'expert said so', 'expert:test', '2026-10-07T00:00:00Z')"
    )
    r = check(conn, "record_time", **_UNTIED_20_40)
    assert r.outcome is CheckOutcome.FAIL, r.detail
    # A proposed link places nothing: the number is still tied to no one.
    conn.execute("UPDATE identity_links SET status = 'proposed' WHERE id = 'link:1'")
    r = check(conn, "record_time", **_UNTIED_20_40)
    assert r.outcome is CheckOutcome.INCONCLUSIVE, r.detail


def test_another_number_is_not_a_party_the_claim_gives_as_a_number() -> None:
    # "Ay spoke with +1 555 000 0002 for about half a minute": Bee's number is the other side,
    # so a call with Cee's untied number is not it.
    conn = _with_calls(build(), ["2026-03-10T15:00:00Z"], [0])
    _untied_call(conn, "a:p1:own", "a:p1:c", "2026-03-10T15:02:00Z", 30)
    r = check(conn, "record_time", person_ids=[A], account_ids=["a:p1:b"], device_ids=["dev:p1"],
              **_P1_20_40)  # fmt: skip
    assert r.outcome is CheckOutcome.FAIL, r.detail


# One person and the one phone searched ("the FIRST PHONE called Bee for about half a minute"):
# a call between the phone's own line and a number tied to no one may be Bee's too (overseer
# probe on #304).
_ONE_UNTIED = dict(device_ids=["dev:p1"], **_P1_20_40)


@pytest.mark.parametrize(
    ("frm", "to", "dur", "direction"),
    [
        ("a:p1:own", "a:p1:c", 30, "outgoing"),
        ("a:p1:c", "a:p1:own", 30, "incoming"),
        # logged as neither way: held whatever its length, as in the two-person form
        ("a:p1:c", "a:p1:own", 66, "missed"),
        ("a:p1:own", "a:p1:c", 66, "missed"),
        ("a:p1:c", "a:p1:own", 66, "unknown"),
        ("a:p1:own", "a:p1:c", 66, "unknown"),
    ],
)
def test_one_party_and_the_phone_a_call_with_an_untied_number_keeps_a_length_open(
    frm, to, dur, direction
):
    conn = _with_calls(build(), ["2026-03-10T15:00:00Z"], [300])
    assert check(conn, "record_time", person_ids=[B], **_ONE_UNTIED).outcome is CheckOutcome.FAIL
    _untied_call(conn, frm, to, "2026-03-10T15:02:00Z", dur, direction)
    r = check(conn, "record_time", person_ids=[B], **_ONE_UNTIED)
    assert r.outcome is CheckOutcome.INCONCLUSIVE, r.detail
    # Bee given as her number is that account only: another number is not it.
    r = check(conn, "record_time", account_ids=["a:p1:b"], **_ONE_UNTIED)
    assert r.outcome is CheckOutcome.FAIL, r.detail


@pytest.mark.parametrize(
    ("ts", "dur", "linked"),
    [
        ("2026-03-10T15:02:00Z", 66, False),  # connected, another known length
        ("2026-03-11T15:02:00Z", 30, False),  # outside the window
        ("2026-03-10T15:02:00Z", 30, True),  # a confirmed link ties the number to a third person
    ],
)
def test_one_party_and_the_phone_an_untied_call_that_cannot_be_the_claims_never_holds(
    ts, dur, linked
) -> None:
    conn = _with_calls(build(), ["2026-03-10T15:00:00Z"], [300])
    _untied_call(conn, "a:p1:own", "a:p1:c", ts, dur)
    if linked:
        conn.execute("INSERT INTO persons VALUES ('person:c', 'Cee', 'expert:test')")
        conn.execute(
            "INSERT INTO identity_links VALUES ('link:1', 'a:p1:c', 'person:c', 'confirmed',"
            " 'confirmed', 'expert said so', 'expert:test', '2026-10-07T00:00:00Z')"
        )
    r = check(conn, "record_time", person_ids=[B], **_ONE_UNTIED)
    assert r.outcome is CheckOutcome.FAIL, r.detail


# A call row that names only the untied number and leaves the phone's own side blank (iOS, UFDR
# and some LEAPP rows store calls so) is a call with that phone's line too: on a phone whose one
# confirmed device_owner is a person party, or on the one phone searched, it keeps a length open
# the same way (Claude duet on #304).
def _blank_side_base() -> sqlite3.Connection:
    conn = build()
    _side_call(conn, "call:p1:b", "a:p1:b", None, "2026-03-10T15:00:00Z", 0)
    conn.execute("UPDATE calls SET direction = 'incoming' WHERE id = 'call:p1:b'")
    return conn


_BLANK_SIDE = [
    ("a:p1:c", None, 30, "incoming"),
    (None, "a:p1:c", 30, "outgoing"),
    ("a:p1:c", None, 66, "missed"),  # logged as neither way: held whatever its length
]


@pytest.mark.parametrize(("frm", "to", "dur", "direction"), _BLANK_SIDE)
@pytest.mark.parametrize("people", [[A, B], [B]])
def test_a_call_naming_only_an_untied_number_with_the_phones_side_blank_keeps_a_length_open(
    people, frm, to, dur, direction
) -> None:
    conn = _blank_side_base()
    common = dict(person_ids=people, device_ids=["dev:p1"], **_P1_20_40)
    assert check(conn, "record_time", **common).outcome is CheckOutcome.FAIL  # the control
    _untied_call(conn, frm, to, "2026-03-10T15:02:00Z", dur, direction)
    r = check(conn, "record_time", **common)
    assert r.outcome is CheckOutcome.INCONCLUSIVE, r.detail


@pytest.mark.parametrize("people", [[A, B], [B]])
@pytest.mark.parametrize(
    ("ts", "dur", "linked"),
    [
        ("2026-03-10T15:02:00Z", 30, True),  # a confirmed link ties the number to a third person
        ("2026-03-10T15:02:00Z", 66, False),  # connected, another known length
        ("2026-03-11T15:02:00Z", 30, False),  # outside the window
    ],
)
def test_a_blank_side_call_with_a_number_that_cannot_be_the_claims_never_holds(
    people, ts, dur, linked
) -> None:
    conn = _blank_side_base()
    _untied_call(conn, "a:p1:c", None, ts, dur, "incoming")
    if linked:
        conn.execute("INSERT INTO persons VALUES ('person:c', 'Cee', 'expert:test')")
        conn.execute(
            "INSERT INTO identity_links VALUES ('link:1', 'a:p1:c', 'person:c', 'confirmed',"
            " 'confirmed', 'expert said so', 'expert:test', '2026-10-07T00:00:00Z')"
        )
    r = check(conn, "record_time", person_ids=people, device_ids=["dev:p1"], **_P1_20_40)
    assert r.outcome is CheckOutcome.FAIL, r.detail


def test_a_blank_side_untied_call_is_not_a_party_the_claim_gives_as_a_number() -> None:
    conn = _blank_side_base()
    _untied_call(conn, "a:p1:c", None, "2026-03-10T15:02:00Z", 30, "incoming")
    r = check(conn, "record_time", person_ids=[A], account_ids=["a:p1:b"], device_ids=["dev:p1"],
              **_P1_20_40)  # fmt: skip
    assert r.outcome is CheckOutcome.FAIL, r.detail


# A blank-side row gives what the same call with the phone's own line named gives, however the
# parties are given (overseer probe M on #304): two persons, one person and the phone, and a
# person beside the phone's own number given as an account, in either order.
@pytest.mark.parametrize(
    "parties",
    [
        dict(person_ids=[A, B]),
        dict(person_ids=[B, A]),
        dict(person_ids=[B]),
        dict(person_ids=[B], account_ids=["a:p1:own"]),
        dict(person_ids=[A], account_ids=["a:p1:b"]),  # Bee as her number only: never holds
    ],
)
@pytest.mark.parametrize("incoming", [True, False])
def test_a_blank_side_untied_row_gives_what_its_named_twin_gives(parties, incoming) -> None:
    outcomes = []
    for named in (False, True):
        # the Ay-Bee call names both lines, so every form of the parties places it
        conn = _with_calls(build(), ["2026-03-10T15:00:00Z"], [0])
        common = dict(device_ids=["dev:p1"], **parties, **_P1_20_40)
        assert check(conn, "record_time", **common).outcome is CheckOutcome.FAIL  # the control
        line = "a:p1:own" if named else None
        frm, to = ("a:p1:c", line) if incoming else (line, "a:p1:c")
        _untied_call(conn, frm, to, "2026-03-10T15:02:00Z", 30,
                     "incoming" if incoming else "outgoing")  # fmt: skip
        outcomes.append(check(conn, "record_time", **common).outcome)
    assert outcomes[0] is outcomes[1], outcomes
    held = parties.get("account_ids") != ["a:p1:b"]
    assert outcomes[1] is (CheckOutcome.INCONCLUSIVE if held else CheckOutcome.FAIL)


# The untied-number class as one grid (overseer ruling on #304, 2026-12-21): how the row is
# stored x how the parties are given x the phone x the row. Every judged cell holds and gives
# what its named twin gives; the same cell with the number tied to a third person, connected at
# another length, or a day later fails. A cell whose baseline does not fail is not judged.
def _grid_link(conn: sqlite3.Connection, account: str, person: str) -> None:
    conn.execute("INSERT OR IGNORE INTO persons VALUES (?, 'x', 'expert:test')", (person,))
    conn.execute(
        "INSERT INTO identity_links VALUES (?, ?, ?, 'confirmed', 'confirmed', 'x',"
        " 'expert:test', '2026-10-07T00:00:00Z')",
        (f"link:{account}:{person}", account, person),
    )


def _grid_phone(kind: str) -> tuple[sqlite3.Connection, str]:
    """A phone variant and the own line its named rows use."""
    conn = _with_calls(build(), ["2026-03-10T15:00:00Z"], [0])
    line = "a:p1:own"
    if kind in ("shared", "no_stip_shared"):  # the phone also holds a line of Bee's
        conn.execute("INSERT INTO accounts VALUES ('a:p1:wa', 'p1', 'x', 'dev:p1', 'WhatsApp',"
                     " '+15550000009', NULL)")  # fmt: skip
        _grid_link(conn, "a:p1:wa", B)
    if kind in ("no_stip", "no_stip_shared"):  # no owner stipulation; Ay's line is linked
        conn.execute("DELETE FROM stipulations WHERE subject_id = 'dev:p1'")
        _grid_link(conn, "a:p1:own", A)
    if kind == "own2":  # a second own line on the phone
        conn.execute("INSERT INTO accounts VALUES ('a:p1:own2', 'p1', 'x', 'dev:p1', 'SMS',"
                     " '+15550000008', NULL)")  # fmt: skip
        line = "a:p1:own2"
    return conn, line


_GRID_PARTIES = {
    "[A,B]": dict(person_ids=[A, B]),
    "[B,A]": dict(person_ids=[B, A]),
    "[B]": dict(person_ids=[B]),
    "[B]+own": dict(person_ids=[B], account_ids=["a:p1:own"]),
    "[A]": dict(person_ids=[A]),
}
_GRID_ROWS = {  # (direction, duration, time)
    "fits": ("connected", 30, "2026-03-10T15:02:00Z"),
    "missed": ("missed", 66, "2026-03-10T15:02:00Z"),
    "unknown": ("unknown", 66, "2026-03-10T15:02:00Z"),
    "no length": ("connected", None, "2026-03-10T15:02:00Z"),
    "no time": ("connected", 30, None),
}
_GRID_CONTROLS = {
    "third person": ("connected", 30, "2026-03-10T15:02:00Z"),
    "66 s": ("connected", 66, "2026-03-10T15:02:00Z"),
    "next day": ("connected", 30, "2026-03-11T15:02:00Z"),
}


def _grid_cell(phone: str, parties: str, storage: str, row: tuple, third: bool = False,
               line: str | None = None):  # fmt: skip
    conn, own_line = _grid_phone(phone)
    line = line or own_line
    common = dict(device_ids=["dev:p1"], **_GRID_PARTIES[parties], **_P1_20_40)
    if check(conn, "record_time", **common).outcome is not CheckOutcome.FAIL:
        return None  # not judged
    direction, dur, ts = row
    incoming = storage != "blank to"
    own = line if storage == "named" else None
    frm, to = ("a:p1:c", own) if incoming else (own, "a:p1:c")
    if direction == "connected":
        direction = "incoming" if incoming else "outgoing"
    _untied_call(conn, frm, to, ts, dur, direction)
    if third:
        _grid_link(conn, "a:p1:c", "person:c")
    return check(conn, "record_time", **common).outcome


def test_the_untied_number_grid_holds_every_cell_and_its_controls_fail() -> None:
    phones = ("plain", "shared", "no_stip", "no_stip_shared", "own2")
    bad, judged = [], 0
    for phone in phones:
        for parties in _GRID_PARTIES:
            for name, row in _GRID_ROWS.items():
                got = {s: _grid_cell(phone, parties, s, row) for s in ("blank from", "blank to")}
                # a blank side may be any line on the phone, so it gives what one of its named
                # twins gives (the second own line, or the first)
                twins = [_grid_cell(phone, parties, "named", row, line=x)
                         for x in ("a:p1:own2", "a:p1:own")[phone != "own2" :]]  # fmt: skip
                got["named"] = (
                    CheckOutcome.INCONCLUSIVE if CheckOutcome.INCONCLUSIVE in twins else twins[0]
                )
                if None in got.values():
                    continue
                judged += 1
                if set(got.values()) != {CheckOutcome.INCONCLUSIVE}:
                    bad.append((phone, parties, name, got))
            for name, row in _GRID_CONTROLS.items():
                for storage in ("named", "blank from", "blank to"):
                    got = _grid_cell(phone, parties, storage, row, third=name == "third person")
                    if got is not None and got is not CheckOutcome.FAIL:
                        bad.append((phone, parties, name, storage, got))
    assert not bad, bad
    assert judged == 90, judged  # the grid did run
