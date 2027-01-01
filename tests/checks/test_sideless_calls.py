"""A call that names neither side (an Android voicemail row, a withheld number with no line of
the phone's own) may be a call between any two parties, so it holds an absence of contact and an
"exactly" or "at most" count of calls open, never "at least" (overseer, 2026-12-15). Every value
is invented."""

from __future__ import annotations

import sqlite3
from datetime import datetime as D
from pathlib import Path

import pytest

from core.audit.assumptions import instantiate
from core.audit.checks import run_checks
from core.audit.rules import decide_verdict
from core.contracts import CheckOutcome, Claim, ClaimStatus, ClaimType, Verdict
from core.db import apply_schema
from core.ingest.leapp import LeappImporter
from core.ingest.ufdr import UfdrImporter
from core.pipeline import load_stipulations
from eval.synthetic.ufdr import field, many, model, party, report_xml, ts_field, write_package
from tests.checks.helpers import check, stipulate, window
from tests.checks.test_unit import MARCH, A, B, _with_calls, build, without_undated_row

LATE_MARCH = window(D(2026, 3, 20), D(2026, 4, 1), "from March 20 through March 31")
_SIDELESS = (
    "INSERT INTO calls (id, source_id, locator, device_id, app, from_account_id, to_account_id,"
    " direction, ts_utc, duration_s) VALUES (?, 'p1', 'x', 'dev:p1', 'SMS', NULL, NULL, 'unknown',"
    " ?, 21)"
)


def _sideless(conn: sqlite3.Connection, ts: str | None, cid: str = "call:p1:vm") -> None:
    conn.execute(_SIDELESS, (cid, ts))


# ---------------------------------------------------------------- the checks, by hand


def test_an_absence_with_a_call_naming_neither_side_in_the_window_stays_open() -> None:
    # A and B logged no contact in late March on p1; a voicemail row on p1 names no number.
    conn = without_undated_row(build())
    common = dict(person_ids=[A, B], device_ids=["dev:p1"], window=LATE_MARCH, channels=["call"])
    conn.execute("UPDATE sources SET fidelity = 'full_extraction'")
    _with_calls(conn, ["2026-02-02T15:00:00Z", "2026-04-20T15:00:00Z"])  # the log spans March
    conn.execute("UPDATE calls SET to_account_id = 'a:p1:c'")  # with someone else
    r = check(conn, "no_contact", **common)
    assert r.outcome is CheckOutcome.PASS, r.detail  # the control: nothing holds it open
    r = check(conn, "no_contact", **{**common, "channels": []})
    assert r.outcome is CheckOutcome.PASS, r.detail
    _sideless(conn, "2026-03-25T15:00:00Z")
    r = check(conn, "no_contact", **common)
    assert r.outcome is CheckOutcome.INCONCLUSIVE, r.detail
    assert "call:p1:vm" in r.record_ids
    assert "Found none" not in r.detail
    assert "1 calls in the searched sources" in r.detail and "name neither side" in r.detail
    assert "no account is stored on either side of the row" in r.detail
    # Of every kind too, and one with no usable time as well.
    r = check(conn, "no_contact", **{**common, "channels": []})
    assert r.outcome is CheckOutcome.INCONCLUSIVE, r.detail
    conn.execute("UPDATE calls SET ts_utc = NULL WHERE id = 'call:p1:vm'")
    r = check(conn, "no_contact", **common)
    assert r.outcome is CheckOutcome.INCONCLUSIVE, r.detail


def test_a_call_naming_neither_side_outside_the_window_or_on_another_app_changes_nothing() -> None:
    conn = build()
    conn.execute("UPDATE sources SET fidelity = 'full_extraction'")
    _with_calls(conn, ["2026-02-02T15:00:00Z", "2026-04-20T15:00:00Z"])
    conn.execute("UPDATE calls SET to_account_id = 'a:p1:c'")
    _sideless(conn, "2026-04-05T15:00:00Z")  # in April
    r = check(conn, "no_contact", person_ids=[A, B], device_ids=["dev:p1"], window=MARCH,
              channels=["call"])  # fmt: skip
    assert r.outcome is CheckOutcome.PASS, r.detail
    conn.execute("UPDATE calls SET ts_utc = '2026-03-10T15:00:00Z', app = 'Signal' WHERE id = ?",
                 ("call:p1:vm",))  # fmt: skip
    r = check(conn, "no_contact", person_ids=[A, B], device_ids=["dev:p1"], window=MARCH,
              channels=["SMS"])  # fmt: skip
    assert "call:p1:vm" not in r.record_ids, r.detail


@pytest.mark.parametrize(("op", "want"), [("eq", 1), ("le", 1)])
def test_an_exact_or_at_most_call_count_with_a_call_naming_neither_side_stays_open(
    op: str, want: int
) -> None:
    conn = _with_calls(build(), ["2026-03-10T15:00:00Z"])
    common = dict(person_ids=[A, B], device_ids=["dev:p1"], window=MARCH, channels=["call"])
    conn.execute("UPDATE sources SET fidelity = 'full_extraction'")
    r = check(conn, "message_count", expected_count=want, count_op=op, **common)
    assert r.outcome is CheckOutcome.PASS, r.detail  # the control
    _sideless(conn, "2026-03-12T15:00:00Z")
    r = check(conn, "message_count", expected_count=want, count_op=op, **common)
    assert r.outcome is CheckOutcome.INCONCLUSIVE, r.detail
    assert "call:p1:vm" in r.record_ids
    assert "1 calls in the window or with no usable time name neither side" in r.detail


def test_an_at_least_call_count_is_unchanged_by_a_call_naming_neither_side() -> None:
    conn = _with_calls(build(), ["2026-03-10T15:00:00Z"])
    _sideless(conn, "2026-03-12T15:00:00Z")
    r = check(conn, "message_count", expected_count=1, count_op="ge", person_ids=[A, B],
              device_ids=["dev:p1"], window=MARCH, channels=["call"])  # fmt: skip
    assert r.outcome is CheckOutcome.PASS, r.detail
    # a floor that passes does not say the rows may be among the calls (Claude review on #308)
    assert "name neither side" not in r.detail and "call:p1:vm" not in r.record_ids


def _absence_setup() -> sqlite3.Connection:
    conn = without_undated_row(build())
    conn.execute("UPDATE sources SET fidelity = 'full_extraction'")
    _with_calls(conn, ["2026-02-02T15:00:00Z", "2026-04-20T15:00:00Z"])  # the log spans March
    conn.execute("UPDATE calls SET to_account_id = 'a:p1:c'")  # with someone else
    return conn


def test_a_call_naming_neither_side_on_a_third_persons_phone_changes_nothing() -> None:
    """A phone whose one confirmed owner is neither party holds no call between them
    (Claude review on #308); a phone with no confirmed owner still may."""
    conn = _absence_setup()
    common = dict(person_ids=[A, B], window=LATE_MARCH, channels=["call"])
    _sideless(conn, "2026-03-25T15:00:00Z")
    conn.execute("INSERT INTO devices VALUES ('dev:p9', 'p1', 'y', 'phone', NULL, NULL, NULL)")
    conn.execute("UPDATE calls SET device_id = 'dev:p9' WHERE id = 'call:p1:vm'")
    r = check(conn, "no_contact", **common)
    assert r.outcome is CheckOutcome.INCONCLUSIVE, r.detail  # no owner yet: it may be theirs
    assert "call:p1:vm" in r.record_ids
    stipulate(conn, "person:c", "Cee", "dev:p9")
    r = check(conn, "no_contact", **common)
    assert "call:p1:vm" not in r.record_ids, r.detail
    assert "name neither side" not in r.detail


def test_many_calls_naming_neither_side_are_counted_but_only_ten_are_cited() -> None:
    conn = _absence_setup()
    for i in range(12):
        _sideless(conn, f"2026-03-25T15:{i:02d}:00Z", f"call:p1:vm{i:02d}")
    r = check(conn, "no_contact", person_ids=[A, B], device_ids=["dev:p1"], window=LATE_MARCH,
              channels=["call"])  # fmt: skip
    assert r.outcome is CheckOutcome.INCONCLUSIVE, r.detail
    assert "12 calls in the searched sources" in r.detail and "and 2 more" in r.detail
    assert sorted(x for x in r.record_ids if x.startswith("call:p1:vm")) == [
        f"call:p1:vm{i:02d}" for i in range(10)
    ]


def test_a_call_count_on_some_apps_reads_only_their_calls_naming_neither_side() -> None:
    conn = _with_calls(build(), ["2026-03-10T15:00:00Z"])
    conn.execute("UPDATE sources SET fidelity = 'full_extraction'")
    _sideless(conn, "2026-03-12T15:00:00Z")
    conn.execute("UPDATE calls SET app = 'Signal' WHERE id = 'call:p1:vm'")
    r = check(conn, "message_count", expected_count=1, count_op="eq", person_ids=[A, B],
              device_ids=["dev:p1"], window=MARCH, channels=["call", "SMS"])  # fmt: skip
    assert "call:p1:vm" not in r.record_ids, r.detail


# ---------------------------------------------------------------- through each importer

OWNER = ("+15550100001", None, True)
SAM = ("+15550100003", "Sam", False)
JO = ("+15550100002", "Jo", False)
DAY = window(D(2026, 3, 5), D(2026, 3, 6), "on March 5, 2026")


def _db() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    apply_schema(conn)
    return conn


def _ufdr(tmp_path: Path, sideless: bool) -> sqlite3.Connection:
    def call(type_: str, ts: str, *parties: str) -> str:
        return model(
            "Call",
            field("Type", type_),
            ts_field("TimeStamp", ts),
            field("Duration", "00:01:00", "TimeSpan"),
            *([many("Parties", list(parties))] if parties else []),
        )

    def sms(folder: str, ts: str, who: tuple, role: str) -> str:
        return model("SMS", field("Folder", folder), field("Body", "hi"), ts_field("TimeStamp", ts),
                     many("Parties", [party(*who, role=role)]))  # fmt: skip

    calls = [
        call("Outgoing", "2026-03-05T12:00:00.000-05:00", party(*OWNER, role="From"),
             party(*SAM, role="To"))
    ]  # fmt: skip
    if sideless:
        calls.append(call("Incoming", "2026-03-05T13:00:00.000-05:00"))
    xml = report_xml(
        {
            "Call": calls,
            # Jo texts before and after the day, so the records span it
            "SMS": [
                sms("Inbox", "2026-03-01T12:00:00.000-05:00", JO, "From"),
                sms("Inbox", "2026-03-10T12:00:00.000-05:00", JO, "From"),
            ],
            "UserAccount": [
                model("UserAccount", field("Source", "Phone"), field("Username", OWNER[0]))
            ],  # fmt: skip
        },
        [("DeviceInfoSelectedDeviceName", "SyntheticPhone X1")],
        [{"type": "File System", "deviceName": "SyntheticPhone X1"}],
    )
    conn = _db()
    path = write_package(tmp_path / f"p{int(sideless)}.ufdr", xml, {})
    UfdrImporter(source_id="u1").import_source(path, conn)
    return conn


def _accounts(conn: sqlite3.Connection, number: str) -> list[str]:
    digits = number.lstrip("+")
    return [
        i
        for (i,) in conn.execute("SELECT id FROM accounts WHERE identifier LIKE ?", (f"%{digits}",))
    ]


def test_a_ufdr_call_naming_neither_side_holds_an_exact_count_open_and_is_named(
    tmp_path: Path,
) -> None:
    # A UFDR imports with fidelity unknown, so an absence and an "at most" count were already
    # open on it; an "exactly" count passed beside a call naming neither side. Now that call
    # holds it open, and every finding names it.
    for sideless in (False, True):
        conn = _ufdr(tmp_path, sideless)
        assert conn.execute("SELECT fidelity FROM sources WHERE id = 'u1'").fetchone() == (
            "unknown",
        )
        (dev,) = [d for (d,) in conn.execute("SELECT id FROM devices")]
        assert conn.execute(
            "SELECT count(*) FROM calls WHERE from_account_id IS NULL AND to_account_id IS NULL"
        ).fetchone() == (int(sideless),)
        stipulate(conn, "person:own", "Owner", dev)
        own = dict(person_ids=["person:own"], device_ids=[dev], window=DAY)
        named = "call:u1:Call[2]" if sideless else None
        for channels in (["call"], []):
            r = check(conn, "no_contact", account_ids=_accounts(conn, JO[0]), channels=channels,
                      **own)  # fmt: skip
            assert r.outcome is CheckOutcome.INCONCLUSIVE, r.detail
            assert (named in r.record_ids) if named else "name neither side" not in r.detail
        sam = dict(account_ids=_accounts(conn, SAM[0]), channels=["call"], expected_count=1, **own)
        r = check(conn, "message_count", count_op="eq", **sam)
        assert r.outcome is (CheckOutcome.INCONCLUSIVE if sideless else CheckOutcome.PASS), r.detail
        r = check(conn, "message_count", count_op="le", **sam)
        assert r.outcome is CheckOutcome.INCONCLUSIVE, r.detail
        assert (named in r.record_ids) if named else "name neither side" not in r.detail
        r = check(conn, "message_count", count_op="ge", **sam)
        assert r.outcome is CheckOutcome.PASS, r.detail


def test_an_exact_count_that_passes_never_makes_a_count_claim_supported_by_code(
    tmp_path: Path,
) -> None:
    # Rule 3c' keeps a claim with an "exactly" core count off the code-checked path, so the
    # pass above never reached a verdict; pinned here beside the check change.
    conn = _ufdr(tmp_path, sideless=False)
    (dev,) = [d for (d,) in conn.execute("SELECT id FROM devices")]
    stipulate(conn, "person:own", "Owner", dev)
    a = instantiate("X", "message_count", dict(person_ids=["person:own"],
                    account_ids=_accounts(conn, SAM[0]), device_ids=[dev], window=DAY,
                    channels=["call"], expected_count=1, count_op="eq"))  # fmt: skip
    checks = run_checks(a, conn)
    assert [c.outcome for c in checks] == [CheckOutcome.PASS]
    claim = Claim(id="X", paragraph_id="p", text="The phone logged exactly one call with Sam.",
                  claim_type=ClaimType.COUNT, status=ClaimStatus.ACCEPTED)  # fmt: skip
    v = decide_verdict(claim, [a], [], checks, load_stipulations(conn), "run")
    assert v.verdict is Verdict.UNPROVEN, v.reasons
    assert any("or an exact count, or an exchange of messages" in x for x in v.reasons), v.reasons


def test_a_leapp_voicemail_row_is_named_where_it_holds_an_absence_open(tmp_path: Path) -> None:
    # LEAPP already marks the phone's call app as not read in full when it holds a call naming
    # neither side, which keeps an absence open; the rows themselves are now named and cited.
    from tests.test_leapp import _android

    lv = _android()
    conn = _db()
    LeappImporter(source_id="and").import_source(lv.write_zip(tmp_path / "a.zip"), conn)
    (vm, ts) = conn.execute(
        "SELECT id, ts_utc FROM calls WHERE from_account_id IS NULL AND to_account_id IS NULL"
        " AND ts_utc IS NOT NULL ORDER BY id LIMIT 1"
    ).fetchone()
    day = D.fromisoformat(ts.replace("Z", "+00:00")).replace(tzinfo=None)
    w = window(D(day.year, day.month, day.day), D(day.year, day.month, day.day, 23, 59), "that day",
               tz="UTC")  # fmt: skip
    (dev,) = [d for (d,) in conn.execute("SELECT id FROM devices")]
    other = conn.execute(
        "SELECT id FROM accounts WHERE device_id IS NULL ORDER BY id LIMIT 1"
    ).fetchone()[0]
    stipulate(conn, "person:own", "Owner", dev)
    r = check(conn, "no_contact", person_ids=["person:own"], account_ids=[other], device_ids=[dev],
              window=w,
              channels=["call"])  # fmt: skip
    assert r.outcome is CheckOutcome.INCONCLUSIVE, r.detail
    assert vm in r.record_ids and "name neither side" in r.detail
    # the row states the partner's number: the finding never says it records none (Claude
    # duet on acf65b2)
    assert "record no number" not in r.detail


def test_a_call_naming_neither_side_holds_the_caller_open() -> None:
    # A's phone logged an outgoing call to B: A placed it. A voicemail row beside it in the
    # window may be the claimed call, or one B placed.
    conn = _with_calls(build(), ["2026-03-10T15:00:00Z"])
    w = window(D(2026, 3, 10, 10, 45), D(2026, 3, 10, 11, 15), "about 11 a.m. on March 10")
    common = dict(person_ids=[A, B], device_ids=["dev:p1"], window=w, channels=["call"],
                  sent_by=[A])  # fmt: skip
    r = check(conn, "caller", **common)
    assert r.outcome is CheckOutcome.PASS, r.detail
    _sideless(conn, "2026-03-10T15:05:00Z")
    r = check(conn, "caller", **common)
    assert r.outcome is CheckOutcome.INCONCLUSIVE, r.detail
    assert "call:p1:vm" in r.record_ids and "name neither side" in r.detail
    # only the voicemail row in the window: no call between them was found
    conn.execute("UPDATE calls SET ts_utc = '2026-02-01T15:00:00Z' WHERE id != 'call:p1:vm'")
    r = check(conn, "caller", **common)
    assert r.outcome is CheckOutcome.INCONCLUSIVE, r.detail
    assert "No call between them in the window names both sides" in r.detail
    assert "Not found does not mean it did not happen" in r.detail
    assert "do not all say the same caller" not in r.detail
    conn.execute("UPDATE calls SET ts_utc = '2026-03-10T15:00:00Z' WHERE id != 'call:p1:vm'")
    # and a fail: B placed every visible call, yet the voicemail row may be A's
    r = check(conn, "caller", **{**common, "sent_by": [B]})
    assert r.outcome is CheckOutcome.INCONCLUSIVE, r.detail


# ------------------------------------------- a call naming only the phone's own side (G1)


_OWN_ONLY = (
    "INSERT INTO calls (id, source_id, locator, device_id, app, from_account_id, to_account_id,"
    " direction, ts_utc, duration_s) VALUES ('call:p1:own', 'p1', 'x', 'dev:p1', 'SMS', NULL,"
    " 'a:p1:own', 'outgoing', ?, 60)"
)
NOON = window(D(2026, 3, 10, 10, 45), D(2026, 3, 10, 11, 15), "about 11 a.m. on March 10")


def _b_called_a(conn: sqlite3.Connection) -> sqlite3.Connection:
    """B's plain incoming call to A's phone at 11 a.m. on March 10."""
    conn.execute(
        "INSERT INTO calls (id, source_id, locator, device_id, app, from_account_id,"
        " to_account_id, direction, ts_utc, duration_s) VALUES ('call:p1:in', 'p1', 'x',"
        " 'dev:p1', 'SMS', 'a:p1:b', 'a:p1:own', 'incoming', '2026-03-10T15:00:00Z', 60)"
    )
    return conn


def _a_called_b(conn: sqlite3.Connection):
    a = instantiate("X", "caller", dict(person_ids=[A, B], device_ids=["dev:p1"], window=NOON,
                    channels=["call"], sent_by=[A]))  # fmt: skip
    checks = run_checks(a, conn)
    claim = Claim(id="X", paragraph_id="p", text="A called B at about 11 a.m. on March 10.",
                  claim_type=ClaimType.COMMUNICATION, status=ClaimStatus.ACCEPTED)  # fmt: skip
    return checks, decide_verdict(claim, [a], [], checks, load_stipulations(conn), "run")


def test_a_call_naming_only_the_phones_own_side_keeps_a_caller_fail_open() -> None:
    # Import check run 2 (G1): a UFDR stored an outgoing call with no caller and the owner as
    # callee; the other side is not on the row. Beside B's incoming call, "A called B" read
    # Contradicted while the row the check skipped may be A's call to B.
    conn = _b_called_a(build())
    checks, v = _a_called_b(conn)
    assert [c.outcome for c in checks] == [CheckOutcome.FAIL], [c.detail for c in checks]
    assert v.verdict is Verdict.CONTRADICTED, v.reasons  # the control: the fail stands
    conn.execute(_OWN_ONLY, ("2026-03-10T15:05:00Z",))
    checks, v = _a_called_b(conn)
    assert [c.outcome for c in checks] == [CheckOutcome.INCONCLUSIVE], [c.detail for c in checks]
    assert "call:p1:own" in checks[0].record_ids
    assert "name only the phone's own side" in checks[0].detail
    assert v.verdict is Verdict.UNPROVEN, v.reasons


def test_a_call_naming_only_the_phones_own_side_outside_the_window_changes_nothing() -> None:
    conn = _b_called_a(build())
    conn.execute(_OWN_ONLY, ("2026-03-12T15:00:00Z",))
    checks, v = _a_called_b(conn)
    assert [c.outcome for c in checks] == [CheckOutcome.FAIL], [c.detail for c in checks]
    assert "call:p1:own" not in checks[0].record_ids


def test_a_call_naming_both_sides_is_read_as_before_and_the_hold_covers_a_pass() -> None:
    # A's outgoing call to B beside the own-side-only row still passes "A called B" only
    # without that row; with it the pass is held, and B's incoming call alone still fails.
    conn = _with_calls(build(), ["2026-03-10T15:00:00Z"])
    checks, _ = _a_called_b(conn)
    assert [c.outcome for c in checks] == [CheckOutcome.PASS], [c.detail for c in checks]
    conn.execute(_OWN_ONLY, ("2026-03-10T15:05:00Z",))
    checks, _ = _a_called_b(conn)
    assert [c.outcome for c in checks] == [CheckOutcome.INCONCLUSIVE], [c.detail for c in checks]


def test_only_a_call_naming_the_phones_own_side_is_no_call_between_them() -> None:
    conn = build()
    conn.execute(_OWN_ONLY, ("2026-03-10T15:05:00Z",))
    checks, _ = _a_called_b(conn)
    assert [c.outcome for c in checks] == [CheckOutcome.INCONCLUSIVE]
    assert "No call between them in the window names both sides" in checks[0].detail


# ---------------------------------------------------------------- Claude review on 560740a


def _link(conn: sqlite3.Connection, link_id: str, account_id: str, person_id: str) -> None:
    conn.execute(
        "INSERT INTO identity_links VALUES (?, ?, ?, 'confirmed', 'confirmed', 'expert said so',"
        " 'expert:test', '2026-10-07T00:00:00Z')",
        (link_id, account_id, person_id),
    )


def test_a_call_naming_only_a_number_linked_to_the_phones_owner_keeps_a_caller_fail_open() -> None:
    # A owns dev:p1 and a confirmed link ties A to a second number that no phone holds. A row
    # on dev:p1 with no caller and that number as callee may be A's call to B.
    conn = _b_called_a(build())
    conn.execute(
        "INSERT INTO accounts VALUES ('a:p1:a2', 'p1', 'x', NULL, 'SMS', '+15550000011', 'Ay two')"
    )
    _link(conn, "link:a2", "a:p1:a2", A)
    checks, v = _a_called_b(conn)
    assert [c.outcome for c in checks] == [CheckOutcome.FAIL], [c.detail for c in checks]
    conn.execute(_OWN_ONLY.replace("'a:p1:own'", "'a:p1:a2'"), ("2026-03-10T15:05:00Z",))
    checks, v = _a_called_b(conn)
    assert [c.outcome for c in checks] == [CheckOutcome.INCONCLUSIVE], [c.detail for c in checks]
    assert "call:p1:own" in checks[0].record_ids
    assert v.verdict is Verdict.UNPROVEN, v.reasons


def test_a_call_naming_neither_side_on_a_phone_a_party_is_linked_to_holds_open() -> None:
    # C owns dev:p9, but a confirmed link ties B to one of dev:p9's own numbers (a shared or
    # borrowed phone): its voicemail row may be a call between A and B.
    conn = _absence_setup()
    common = dict(person_ids=[A, B], window=LATE_MARCH, channels=["call"])
    _sideless(conn, "2026-03-25T15:00:00Z")
    conn.execute("INSERT INTO devices VALUES ('dev:p9', 'p1', 'y', 'phone', NULL, NULL, NULL)")
    conn.execute("UPDATE calls SET device_id = 'dev:p9' WHERE id = 'call:p1:vm'")
    conn.execute(
        "INSERT INTO accounts VALUES ('a:p9:own', 'p1', 'x', 'dev:p9', 'SMS', '+15550000009', NULL)"
    )
    stipulate(conn, "person:c", "Cee", "dev:p9")
    r = check(conn, "no_contact", **common)
    assert "call:p1:vm" not in r.record_ids, r.detail  # the control: C's phone alone
    _link(conn, "link:b9", "a:p9:own", B)
    r = check(conn, "no_contact", **common)
    assert r.outcome is CheckOutcome.INCONCLUSIVE, r.detail
    assert "call:p1:vm" in r.record_ids


def test_a_call_log_row_naming_neither_side_holds_a_named_app_caller_open() -> None:
    # Claude duet on 9d1718d: LEAPP stores another app's call placed through telecom in the
    # phone's call log, app "unknown", with no sides. It may be the claimed WhatsApp call.
    conn = _with_calls(build(), ["2026-03-10T15:00:00Z"])
    conn.execute("UPDATE calls SET app = 'WhatsApp'")
    w = window(D(2026, 3, 10, 10, 45), D(2026, 3, 10, 11, 15), "about 11 a.m. on March 10")
    common = dict(person_ids=[A, B], device_ids=["dev:p1"], window=w,
                  channels=["call", "WhatsApp"], sent_by=[A])  # fmt: skip
    r = check(conn, "caller", **common)
    assert r.outcome is CheckOutcome.PASS, r.detail  # the control
    _sideless(conn, "2026-03-10T15:05:00Z", "call:p1:sig")
    conn.execute("UPDATE calls SET app = 'Signal' WHERE id = 'call:p1:sig'")
    r = check(conn, "caller", **common)
    assert r.outcome is CheckOutcome.PASS, r.detail  # another named app changes nothing
    _sideless(conn, "2026-03-10T15:06:00Z", "call:p1:log")
    conn.execute(
        "UPDATE calls SET app = 'unknown', direction = 'incoming' WHERE id = 'call:p1:log'"
    )
    r = check(conn, "caller", **common)
    assert r.outcome is CheckOutcome.INCONCLUSIVE, r.detail
    assert "call:p1:log" in r.record_ids and "call:p1:sig" not in r.record_ids


# ---------------------------------------------------------------- Claude duet on 6fe478e

_ONE_SIDE = (
    "INSERT INTO calls (id, source_id, locator, device_id, app, from_account_id, to_account_id,"
    " direction, ts_utc, duration_s) VALUES ('call:p1:one', 'p1', 'x', 'dev:p1', 'SMS',"
    " 'a:p1:own', ?, 'outgoing', ?, 60)"
)


def _no_owner_on_p1(third_owner: bool = False) -> sqlite3.Connection:
    """dev:p1 has no confirmed owner among the parties (none, or a third person), A is linked
    to dev:p1's own number and to B's entry for A, and B's phone logs B's call to A at 11:00."""
    conn = build()
    conn.execute("DELETE FROM stipulations WHERE id = 'stip:device_owner:dev:p1'")
    if third_owner:
        stipulate(conn, "person:c", "Cee", "dev:p1")
    _link(conn, "link:a1", "a:p1:own", A)
    _link(conn, "link:a2", "a:p2:a", A)
    conn.execute(
        "INSERT INTO calls (id, source_id, locator, device_id, app, from_account_id,"
        " to_account_id, direction, ts_utc, duration_s) VALUES ('call:p2:out', 'p2', 'x',"
        " 'dev:p2', 'SMS', 'a:p2:own', 'a:p2:a', 'outgoing', '2026-03-10T15:00:00Z', 60)"
    )
    return conn


def _a_called_b_anywhere(conn: sqlite3.Connection):
    a = instantiate("X", "caller", dict(person_ids=[A, B], window=NOON, channels=["call"],
                    sent_by=[A]))  # fmt: skip
    checks = run_checks(a, conn)
    claim = Claim(id="X", paragraph_id="p", text="A called B at about 11 a.m. on March 10.",
                  claim_type=ClaimType.COMMUNICATION, status=ClaimStatus.ACCEPTED)  # fmt: skip
    return checks, decide_verdict(claim, [a], [], checks, load_stipulations(conn), "run")


@pytest.mark.parametrize("third_owner", [False, True])
def test_a_one_sided_row_on_a_phone_no_party_owns_keeps_a_caller_fail_open(third_owner) -> None:
    # A row on dev:p1 with A's number as caller and no callee may be A's call to B: beside
    # B's call to A on B's phone, "A called B" must not read Contradicted.
    conn = _no_owner_on_p1(third_owner)
    checks, v = _a_called_b_anywhere(conn)
    if third_owner:
        # A and the phone's confirmed user share the number B called, so the call does not show
        # which of them it was (caller 1.2.8)
        assert [c.outcome for c in checks] == [CheckOutcome.INCONCLUSIVE], checks[0].detail
        assert "has 2 confirmed users, person:a and person:c" in checks[0].detail
    else:
        assert [c.outcome for c in checks] == [CheckOutcome.FAIL], [c.detail for c in checks]
        assert v.verdict is Verdict.CONTRADICTED, v.reasons  # the control: the fail stands
    conn.execute(_ONE_SIDE, (None, "2026-03-10T15:05:00Z"))
    checks, v = _a_called_b_anywhere(conn)
    assert [c.outcome for c in checks] == [CheckOutcome.INCONCLUSIVE], [c.detail for c in checks]
    assert "call:p1:one" in checks[0].record_ids
    assert "name only one party's accounts" in checks[0].detail
    assert v.verdict is Verdict.UNPROVEN, v.reasons


@pytest.mark.parametrize(
    ("to", "ts"),
    [
        (None, "2026-03-12T15:00:00Z"),  # outside the window
        ("a:p1:c", "2026-03-10T15:05:00Z"),  # a third party on the row
    ],
)
def test_a_one_sided_row_outside_the_window_or_with_a_third_party_changes_nothing(to, ts) -> None:
    conn = _no_owner_on_p1()
    conn.execute(_ONE_SIDE, (to, ts))
    conn.execute("INSERT INTO persons VALUES ('person:c', 'C', 'expert:test')")
    _link(conn, "l:c", "a:p1:c", "person:c")
    checks, v = _a_called_b_anywhere(conn)
    assert [c.outcome for c in checks] == [CheckOutcome.FAIL], [c.detail for c in checks]
    assert "call:p1:one" not in checks[0].record_ids
    assert v.verdict is Verdict.CONTRADICTED, v.reasons
    if to is not None:  # with no link, the third party may be the one the claim means
        conn.execute("DELETE FROM identity_links WHERE id = 'l:c'")
        checks, v = _a_called_b_anywhere(conn)
        assert [c.outcome for c in checks] == [CheckOutcome.INCONCLUSIVE], checks[0].detail
        assert "No confirmed link ties the other side of call:p1:one" in checks[0].detail
        assert v.verdict is Verdict.UNPROVEN
