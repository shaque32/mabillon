"""A call nobody is shown to have answered is not plainly contact: beside it, "no communication
with X" is neither contradicted nor shown, and the call is named for the examiner. A claim about
calls alone still fails on it. Invented data."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime as D

import pytest

from core.contracts import CheckOutcome
from core.ingest.account_codes import encoder
from eval.fidelity.check_statements import Statements
from tests.checks.helpers import check, someone_elses, window
from tests.checks.test_unit import A, B, build, without_undated_row

PASS, FAIL, OPEN = CheckOutcome.PASS, CheckOutcome.FAIL, CheckOutcome.INCONCLUSIVE
APRIL = window(D(2026, 4, 1), D(2026, 4, 10), "April 1 to 9")


def phone(*calls):
    """(id, direction, seconds) calls from B to A, or from A when outgoing, on April 5."""
    conn = without_undated_row(build())
    for cid, direction, seconds in calls:
        sides = ("a:p1:own", "a:p1:b") if direction == "outgoing" else ("a:p1:b", "a:p1:own")
        conn.execute(
            "INSERT INTO calls (id, source_id, locator, device_id, app, from_account_id,"
            " to_account_id, direction, ts_utc, duration_s) VALUES (?, 'p1', 'x', 'dev:p1',"
            " 'SMS', ?, ?, ?, '2026-04-05T12:00:00Z', ?)",
            (cid, *sides, direction, seconds),
        )
    return conn


def counted(conn, op, n):
    return check(conn, "message_count", person_ids=[A, B], device_ids=["dev:p1"], window=APRIL,
                 channels=["call"], expected_count=n, count_op=op)  # fmt: skip


def at_least_two(conn):
    return counted(conn, "ge", 2)


def absent(conn, *channels):
    return check(conn, "no_contact", person_ids=[A, B], window=APRIL, channels=list(channels))


UNANSWERED = [
    ("missed", 0),
    ("missed", None),
    ("missed", 31),  # logged missed, whatever its length: a ring, or a voicemail left
    ("incoming", 0),
    ("outgoing", 0),
    ("incoming", None),
    ("outgoing", None),
    ("unknown", None),
]


@pytest.mark.parametrize(("direction", "seconds"), UNANSWERED)
@pytest.mark.parametrize("channels", [(), ("SMS",)])
def test_a_call_not_shown_answered_holds_no_contact_open_and_is_named(direction, seconds, channels):
    r = absent(phone(("call:1", direction, seconds)), *channels)
    assert r.outcome is OPEN, r.detail
    assert r.record_ids == ("call:1",) and "call:1" in r.detail
    assert "answered" in r.detail


@pytest.mark.parametrize(("direction", "seconds"), UNANSWERED)
def test_no_calls_still_fails_on_it(direction, seconds):
    assert absent(phone(("call:1", direction, seconds)), "call").outcome is FAIL


@pytest.mark.parametrize("direction", ["incoming", "outgoing", "unknown"])
def test_a_call_with_a_length_is_contact(direction):
    r = absent(phone(("call:1", direction, 1), ("call:2", "missed", 0)))
    assert r.outcome is FAIL
    assert r.record_ids == ("call:1", "call:2")  # the missed call is shown beside it


def test_a_message_is_contact_beside_an_unanswered_call():
    conn = phone(("call:1", "missed", 0))
    r = check(conn, "no_contact", person_ids=[A, B],
              window=window(D(2026, 3, 1), D(2026, 4, 10), "March 1 to April 9"))  # fmt: skip
    assert r.outcome is FAIL
    assert any(i.startswith("msg:") for i in r.record_ids)


def test_with_no_call_the_absence_passes_as_before():
    assert absent(phone()).outcome is PASS


def on_disk(conn, path):
    disk = sqlite3.connect(path)
    conn.commit()
    conn.backup(disk)
    disk.close()


def listed(conn, **calls: list[str]):
    return listing(conn, calls_with_two_lengths=calls)


def listing(conn, **lists):
    """`lists` as the import writes them: the accounts of a group call as codes."""
    named = lists.get("calls_naming_several_on_a_side") or {}
    codes = encoder(conn, "p1")
    for i, sides in named.items():
        named[i] = {side: codes(ids) for side, ids in sides.items()}
    payload = json.dumps(lists)
    conn.execute("DELETE FROM source_coverage WHERE source_id = 'p1'")
    conn.execute(
        "INSERT INTO source_coverage (source_id, importer, importer_version, payload_json)"
        " VALUES ('p1', 'ufdr', '1', ?)",
        (payload,),
    )
    return conn


def test_a_call_written_with_two_lengths_above_none_was_answered():
    """The record writes 1:00 and 1:15, so no length is stored; either way it was answered."""
    conn = phone(("call:1", "incoming", None))
    assert absent(conn).outcome is OPEN
    r = absent(listed(conn, answered=["call:1"], open=[]))
    assert r.outcome is FAIL and r.record_ids == ("call:1",)
    # logged missed, it is not shown answered whatever it writes
    conn = listed(phone(("call:1", "missed", None)), answered=["call:1"], open=[])
    assert absent(conn).outcome is OPEN


def test_a_call_written_with_two_lengths_above_none_connected():
    """The count check reads it as the absence check does: it was answered, whichever is right."""
    conn = phone(("call:1", "incoming", 60), ("call:2", "incoming", None))
    conn.execute("UPDATE calls SET ts_utc = '2026-04-06T12:00:00Z' WHERE id = 'call:2'")
    assert at_least_two(conn).outcome is OPEN
    r = at_least_two(listed(conn, answered=["call:2"], open=[]))
    assert r.outcome is PASS, r.detail
    conn.execute("UPDATE calls SET direction = 'missed' WHERE id = 'call:2'")
    assert at_least_two(conn).outcome is OPEN
    r = at_least_two(listed(conn, answered=[], open=["call:2"]))
    assert r.outcome is OPEN
    assert "1 counted call writes two different lengths and may not have connected" in r.detail
    assert "no length" not in r.detail


@pytest.mark.parametrize(("op", "n"), [("eq", 1), ("eq", 2), ("le", 1), ("le", 0), ("ge", 1)])
def test_one_call_of_two_lengths_counts_as_one_of_a_plain_length(op, n):
    plain = counted(phone(("call:1", "incoming", 75)), op, n)
    two = counted(listed(phone(("call:1", "incoming", None)), answered=["call:1"], open=[]), op, n)
    assert (two.outcome, two.detail) == (plain.outcome, plain.detail)


def test_a_call_whose_two_lengths_disagree_on_an_answer_says_so():
    r = absent(listed(phone(("call:1", "incoming", None)), answered=[], open=["call:1"]))
    assert r.outcome is OPEN and r.record_ids == ("call:1",)
    assert "call:1 writes two different lengths, so whether it was answered is open" in r.detail


ASKED = dict(person_ids=[A, B], device_ids=["dev:p1"], window=APRIL, channels=["call"])
ANSWERED_CALL = (1, 86400)  # the range the filler gives "answered"


def of_two(direction="incoming", kind="answered"):
    lengths = {"answered": [], "open": [], kind: ["call:1"]}
    return listed(phone(("call:1", direction, None)), **lengths)


def by_b(conn, **length):
    """The caller check: person B placed the call."""
    return check(conn, "caller", sent_by=[B], **{**ASKED, "person_ids": [B, A]}, **length)


@pytest.mark.parametrize("kind", ["answered", "open"])
@pytest.mark.parametrize("span", [(60, 90), (300, 400), (2, 86400), (1, 59)])
def test_a_claim_about_the_length_of_a_call_of_two_lengths_stays_open(kind, span):
    """Answered is all that two lengths above 0 agree on: neither settles how long it was."""
    assert check(phone(("call:1", "incoming", 75)), "record_time", duration_s=(60, 90),
                 **ASKED).outcome is PASS  # fmt: skip
    conn = of_two(kind=kind)
    for r in (check(conn, "record_time", duration_s=span, **ASKED), by_b(conn, duration_s=span)):
        assert r.outcome is OPEN and r.record_ids == ("call:1",)
        assert "two different lengths" in r.detail and "None found" not in r.detail


@pytest.mark.parametrize("direction", ["incoming", "outgoing", "missed", "unknown"])
def test_a_claim_that_a_call_was_answered_reads_two_lengths_as_one(direction):
    """As a call of one length above 0, in the time check and the caller check."""
    plain = phone(("call:1", direction, 75))
    for ask in (
        lambda c: check(c, "record_time", duration_s=ANSWERED_CALL, **ASKED),
        lambda c: by_b(c, duration_s=ANSWERED_CALL),
    ):
        was, now = ask(plain), ask(of_two(direction))
        assert (now.outcome, now.record_ids) == (was.outcome, was.record_ids)
        assert now.detail == was.detail.replace("75 s", "two different lengths")
        assert " None s" not in now.detail
        if direction == "incoming":
            assert now.outcome is PASS


def test_one_length_of_0_leaves_a_claim_that_the_call_was_answered_open():
    conn = of_two(kind="open")
    for r in (check(conn, "record_time", duration_s=ANSWERED_CALL, **ASKED),
              by_b(conn, duration_s=ANSWERED_CALL)):  # fmt: skip
        assert r.outcome is OPEN and "two different lengths" in r.detail


def test_a_call_of_two_lengths_beside_one_that_fits_leaves_the_fitting_one_to_decide():
    plain, two = ("call:2", "incoming", 75), ("call:1", "incoming", None)
    alone = check(phone(plain), "record_time", duration_s=(60, 90), **ASKED)
    for kind in ("answered", "open"):
        conn = listed(phone(two, plain), **{"answered": [], "open": [], kind: ["call:1"]})
        r = check(conn, "record_time", duration_s=(60, 90), **ASKED)
        assert (r.outcome, r.record_ids, r.detail) == (PASS, ("call:2",), alone.detail)


def test_a_call_of_two_lengths_in_the_window_is_named_beside_a_fitting_one_outside_it():
    conn = phone(("call:1", "incoming", None), ("call:2", "incoming", 75))
    conn.execute("UPDATE calls SET ts_utc = '2026-06-05T12:00:00Z' WHERE id = 'call:2'")
    for kind in ("answered", "open"):
        listed(conn, **{"answered": [], "open": [], kind: ["call:1"]})
        r = check(conn, "record_time", duration_s=(60, 90), **ASKED)
        assert r.outcome is OPEN and set(r.record_ids) == {"call:1", "call:2"}
        assert r.detail.count("Writes two different lengths in one record") == 1
        assert "Outside the window: call:2" in r.detail


def stranger(conn, account, number):
    conn.execute(
        "INSERT INTO accounts (id, source_id, locator, app, identifier)"
        " VALUES (?, 'p1', 'x', 'SMS', ?)",
        (account, number),
    )


def group_call(way="outgoing", second="a:p1:b", first="a:p1:x", **lists):
    """A group call between the phone's owner and several people, of whom it stores the first,
    who is no party of the claim, and the import lists everyone."""
    conn = phone(("call:p1:1", way, 200))
    stranger(conn, first, "+15550008888")
    if second == "a:p1:y":
        stranger(conn, second, "+15550007777")
    side = "to" if way == "outgoing" else "from"
    conn.execute(f"UPDATE calls SET {side}_account_id = ?", (first,))  # noqa: S608
    sides = {"callers": ["a:p1:own"], "callees": sorted({first, second})}
    if way == "incoming":
        sides = {"callers": sides["callees"], "callees": sides["callers"]}
    return listing(conn, calls_naming_several_on_a_side={"call:p1:1": sides}, **lists)


SEVERAL = "1 call names, or may name, several people on one side, of whom only the first is stored"


@pytest.mark.parametrize("way", ["outgoing", "incoming"])
def test_no_contact_stays_open_with_anyone_a_group_call_names(tmp_path, way):
    """A call stores one party on each side: the others are on it too."""
    conn = group_call(way)
    asks = {
        "no contact": lambda: absent(conn),
        "no calls": lambda: absent(conn, "call"),
        "exactly none": lambda: counted(conn, "eq", 0),
        "at most none": lambda: counted(conn, "le", 0),
    }
    held = {k: ask() for k, ask in asks.items()}
    for k, r in held.items():
        assert r.outcome is OPEN and r.record_ids == ("call:p1:1",), k
        assert SEVERAL in r.detail and "names both parties" not in r.detail, k
    # the tracer reads the line against the import's list
    on_disk(conn, tmp_path / "case.db")
    s = Statements(tmp_path / "case.db")
    for r in held.values():
        s.check("C1 x", r.detail, r.searched, list(r.record_ids))
    assert s.bad == [] and s.read["calls that name several people on one side"] == len(held)
    more = held["no calls"].detail.replace("1 call names, or", "2 calls name, or")
    s.check("C1 x", more, "", ["call:p1:1"])
    assert s.bad
    s.close()


def test_a_group_call_holds_nothing_open_for_someone_it_does_not_name():
    """The record says who was on it, so a claim about anyone else is decided as before."""
    conn = someone_elses(group_call(second="a:p1:y"), "a:p1:x", "a:p1:y")
    for ask in (lambda: absent(conn, "call"), lambda: counted(conn, "eq", 0)):
        r = ask()
        assert SEVERAL not in r.detail and "call:p1:1" not in r.detail
    plain = phone()
    assert absent(conn).outcome is absent(plain).outcome is PASS


@pytest.mark.parametrize(
    ("kind", "claimed", "held"),
    [
        ("voice", ["video"], False),
        ("voice", ["voice"], True),
        ("voice", [], True),
        (None, ["video"], True),  # the source does not say which it was
    ],
)
@pytest.mark.parametrize("named", [True, False])
def test_a_group_call_of_another_kind_holds_nothing_open(kind, claimed, held, named):
    """`named`: whether the record names its caller, or leaves the phone's owner out."""
    conn = group_call()
    if not named:
        conn.execute("UPDATE calls SET from_account_id = NULL")
        listing(conn, calls_naming_several_on_a_side={
            "call:p1:1": {"callers": [], "callees": ["a:p1:b", "a:p1:x"]}})  # fmt: skip
    if kind:
        conn.execute("INSERT INTO call_kinds VALUES ('call:p1:1', ?, 'x')", (kind,))
    # beside a call of the kind claimed, so that the phone holds some
    conn.execute(
        "INSERT INTO calls (id, source_id, locator, device_id, app, from_account_id, to_account_id,"
        " direction, ts_utc, duration_s) SELECT 'call:p1:2', source_id, 'y', device_id, app,"
        " from_account_id, to_account_id, direction, '2026-06-05T12:00:00Z', 60 FROM calls"
    )
    asks = {"person_ids": [A, B], "window": APRIL, "channels": ["call"], "call_kinds": claimed}
    for r in (check(conn, "no_contact", **asks),
              check(conn, "message_count", device_ids=["dev:p1"], expected_count=0, count_op="eq",
                    **asks)):  # fmt: skip
        assert (SEVERAL in r.detail) is held
        assert not held or r.outcome is OPEN


def test_a_listed_account_the_case_does_not_hold_may_be_anyones():
    """In a damaged case: the code fits no account, so the call may be with the claim's person."""
    conn = group_call()
    stranger(conn, "a:p1:y", "+15550007777")
    listing(conn, calls_naming_several_on_a_side={
        "call:p1:1": {"callers": ["a:p1:own"], "callees": ["a:p1:x", "a:p1:y"]}})  # fmt: skip
    for r in (absent(conn, "call"), counted(conn, "eq", 0)):
        assert SEVERAL not in r.detail
    conn.execute("DELETE FROM accounts WHERE id = 'a:p1:y'")
    for r in (absent(conn, "call"), counted(conn, "eq", 0)):
        assert r.outcome is OPEN and SEVERAL in r.detail


def one_sided(way, side, *who):
    """A call that lists A, the phone's owner, beside `who` on one side and no one on the other,
    and stores the first of `who`."""
    conn = group_call(way)
    conn.execute("UPDATE calls SET from_account_id = NULL, to_account_id = NULL")
    column = {"callers": "from", "callees": "to"}[side]
    conn.execute(f"UPDATE calls SET {column}_account_id = ?", (who[0],))  # noqa: S608
    sides = {"callers": [], "callees": []} | {side: ["a:p1:own", *who]}
    return listing(conn, calls_naming_several_on_a_side={"call:p1:1": sides})


def held_between_a_and_b(conn, **who):
    """Whether a call that names several holds "no calls" and "exactly 0 calls" open."""
    asks = {"person_ids": [A, B], "window": APRIL, "channels": ["call"], **who}
    none = check(conn, "no_contact", **asks)
    zero = check(conn, "message_count", device_ids=["dev:p1"], expected_count=0, count_op="eq",
                 **asks)  # fmt: skip
    held = SEVERAL in none.detail
    assert held is (SEVERAL in zero.detail) is bool(none.record_ids)
    assert zero.outcome is (OPEN if held else PASS)
    # B's own phone holds no calls, so with nothing found "no calls" is not settled here either
    assert held or none.detail.startswith("Found none")
    return held


@pytest.mark.parametrize(
    ("way", "side", "held"),
    [
        # the owner received the one and placed the other: the empty side is theirs
        ("incoming", "callers", False),
        ("missed", "callers", False),
        ("outgoing", "callees", False),
        # somebody the record does not name called both, or was called by both: maybe B
        ("incoming", "callees", True),
        ("missed", "callees", True),
        ("outgoing", "callers", True),
        ("unknown", "callers", True),
        ("unknown", "callees", True),
    ],
)
def test_the_phones_own_number_beside_another_persons_on_one_side(way, side, held):
    """Two parties with no role and no owner's mark are listed on one side. Where the direction
    says that side is the other person's, the phone's owner (by the confirmed stipulation) is the
    side left empty, and the call names no third person."""
    assert held_between_a_and_b(someone_elses(one_sided(way, side, "a:p1:x"), "a:p1:x")) is held


@pytest.mark.parametrize(("way", "side"), [("incoming", "callers"), ("outgoing", "callees")])
def test_the_phones_own_number_beside_two_others_holds_who_may_have_called(way, side):
    """The third person is on the call; the direction says who of them and the owner placed it."""
    conn = one_sided(way, side, "a:p1:x", "a:p1:b")
    assert held_between_a_and_b(conn)
    placed, other = (A, B) if way == "outgoing" else (B, A)
    assert held_between_a_and_b(conn, called_by=[placed])
    assert not held_between_a_and_b(conn, called_by=[other])


@pytest.mark.parametrize("way", ["outgoing", "incoming"])
def test_a_claim_about_who_called_is_held_by_a_group_call_that_person_may_have_placed(way):
    """A group call someone else placed is no call from the person the claim names."""
    conn = group_call(way)  # placed by A's phone, or by a stranger and B
    placed, other = (A, B) if way == "outgoing" else (B, A)

    def asked(kind, caller, **more):  # noqa: ANN001, ANN202
        return check(conn, kind, person_ids=[A, B], window=APRIL, channels=["call"],
                     called_by=[caller], **more)  # fmt: skip

    for n in ({"expected_count": 0, "count_op": "eq"}, {"expected_count": 0, "count_op": "le"}):
        assert SEVERAL in asked("message_count", placed, device_ids=["dev:p1"], **n).detail
        r = asked("message_count", other, device_ids=["dev:p1"], **n)
        assert r.outcome is PASS and SEVERAL not in r.detail
    held, free = asked("no_contact", placed), asked("no_contact", other)
    assert held.record_ids == ("call:p1:1",) and SEVERAL in held.detail
    assert free.record_ids == () and free.detail.startswith("Found none")


def test_a_group_call_a_third_person_placed_leaves_who_called_whom_alone():
    """Zed's call to both is no call from one of them to the other."""
    conn = group_call("incoming")
    stranger(conn, "a:p1:zed", "+15550006666")
    someone_elses(conn, "a:p1:zed")
    conn.execute("UPDATE calls SET from_account_id = 'a:p1:zed'")
    sides = {"callers": ["a:p1:zed"], "callees": ["a:p1:b", "a:p1:own"]}
    listing(conn, calls_naming_several_on_a_side={"call:p1:1": sides})
    asks = {"person_ids": [A, B], "window": APRIL, "channels": ["call"]}
    assert SEVERAL in check(conn, "no_contact", **asks).detail
    r = check(conn, "no_contact", called_by=[B], **asks)
    assert r.record_ids == () and r.detail.startswith("Found none")


def test_a_group_call_of_a_named_party_holds_a_claim_about_a_calls_length_open():
    """A plain call of 30 s contradicts "a call of 3 to 4 minutes", but not beside a group call
    of that length that names the party too."""

    def asked(conn):  # noqa: ANN001, ANN202
        return check(conn, "record_time", duration_s=(180, 240), **ASKED)

    plain = ("call:p1:2", "incoming", 30)
    assert asked(phone(plain)).outcome is FAIL
    conn = group_call()
    conn.execute(
        "INSERT INTO calls SELECT 'call:p1:2', source_id, 'y', device_id, app, 'a:p1:b',"
        " 'a:p1:own', 'incoming', '2026-04-06T12:00:00Z', ts_offset_min, ts_raw, 30, deleted_flag"
        " FROM calls"
    )
    r = asked(conn)
    assert r.outcome is OPEN and r.record_ids == ("call:p1:1",) and SEVERAL in r.detail
    # of another length, or with someone else, it holds nothing
    conn.execute("UPDATE calls SET duration_s = 20 WHERE id = 'call:p1:1'")
    assert asked(conn).outcome is FAIL


def test_an_older_case_without_the_list_reads_as_before():
    conn = group_call()
    listing(conn)
    assert SEVERAL not in absent(conn).detail


def test_the_tracer_reads_the_counts_of_calls_with_no_length_and_of_two(tmp_path):
    """Its own reading of the count check's lines, against the case the check read."""
    conn = phone(*((f"call:p1:{k}", "incoming", None) for k in range(1, 5)))
    for k in range(2, 5):
        conn.execute("UPDATE calls SET ts_utc = ? WHERE id = ?",
                     (f"2026-04-0{k + 4}T12:00:00Z", f"call:p1:{k}"))  # fmt: skip
    listed(conn, answered=["call:p1:1"], open=["call:p1:2"])
    r = counted(conn, "ge", 4)
    said = ("1 counted call writes two different lengths and may not have connected",
            "2 counted calls have no length or a zero length")  # fmt: skip
    assert r.outcome is OPEN and all(x in r.detail for x in said), r.detail
    on_disk(conn, tmp_path / "case.db")
    for detail, wrong in (
        (r.detail, 0),
        (r.detail.replace(said[0], said[0].replace("1", "2", 1)), 1),
        (r.detail.replace(said[1], said[1].replace("2", "4", 1)), 1),
    ):
        s = Statements(tmp_path / "case.db")
        s.check("C1 x", detail, r.searched, list(r.record_ids))
        assert len(s.bad) == wrong, s.bad
        s.close()
