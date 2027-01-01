"""The builder of ClaimPart.zones_unknown: the phones whose time zone nobody has settled.

SYNTHETIC. Four phones made here: dev:file (its file states Los Angeles), dev:none (no zone),
dev:given (no zone, the expert gave one) and dev:utc (its file states "UTC", so the phone-zone
question is never asked about it)."""

from __future__ import annotations

import json
import sqlite3
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from core.audit import zone_hold
from core.audit.part_zones import names_a_time, zones_unknown
from core.audit.zone_hold import KEPT, OTHER, UNKNOWN, ZoneHold
from core.db import apply_schema
from core.review import actions

LA = "America/Los_Angeles"
AT = datetime(2026, 3, 13, 4, 4, tzinfo=UTC)  # 9:04 p.m. on March 12 in Los Angeles
EXAMINER = "expert:Dana Reyes"
CLAIM = "On March 12, 2026, at 9:04 p.m., LANG wrote to VOSS."
PHONES = (("dev:file", LA), ("dev:none", None), ("dev:given", None), ("dev:utc", "UTC"))


@pytest.fixture
def conn():
    db = sqlite3.connect(":memory:")
    apply_schema(db)
    db.execute("PRAGMA foreign_keys = OFF")
    for did, tz in PHONES:
        src = f"src:{did[4:]}"
        source = {"id": src, "sha256": f"sha of {did}", "imported_at_utc": AT.isoformat()}
        source |= {"kind": "synthetic", "fidelity": "unknown", "extraction_type": "unknown"}
        for table, row in (
            ("sources", source),
            ("devices", {"id": did, "source_id": src, "label": did, "timezone": tz}),
        ):
            cols = [r[1] for r in db.execute(f"PRAGMA table_info({table})")]
            row |= {k: "x" for k in cols if k not in ("model", "os_version") and k not in row}
            db.execute(
                f"INSERT INTO {table} ({', '.join(row)}) VALUES ({', '.join('?' * len(row))})",  # noqa: S608
                tuple(row.values()),
            )
    actions.set_device_zone(db, "dev:given", LA, EXAMINER)
    return db


def waits(conn, words, on=("dev:file",), claim=CLAIM, at=AT, searched=()):
    return zones_unknown(ZoneHold.build(conn), claim, words, [(d, at) for d in on], searched)


@pytest.mark.parametrize(
    "words",
    [
        "at 9:04 p.m.",
        "at 21:04",
        "at noon",
        "On March 12, 2026,",
        "on 3/12/2026",
        "on 3/12/26",
        "on 2026-03-12",
        "On Thursday",
        "that night",
        "the next day",
        "two days later",
        "in March 2026",
        "in 2026",
        "in March",
        "at 2100 hours",
        "at 9 o'clock",
        "13 messages that day",
        "every day",
        "between March 10 and March 14, 2026",
        "after the BURGLARY",
    ],
)
def test_a_part_that_names_a_time_or_a_day_waits_for_a_zone_only_the_file_states(conn, words):
    conn.execute(
        "INSERT INTO case_events VALUES ('the BURGLARY', '2026-03-10', '2026-03-10', 'para:1',"
        " 'the BURGLARY', ?, '2026-03-20T00:00:00Z')",
        (EXAMINER,),
    )
    assert waits(conn, words) == ("dev:file",)
    actions.answer_zone_question(conn, "dev:file", KEPT, EXAMINER)
    assert waits(conn, words) == ()


@pytest.mark.parametrize(
    "words",
    [
        "LANG wrote to VOSS.",
        '"see you on March 12 at 9:04 p.m."',  # the message's words, not the claim's
        "a call lasting 90 seconds",
        "ten minutes later",
        "Item 1 holds 13 messages",
        "the blue van may march on",
    ],
)
def test_a_part_with_no_time_and_no_day_waits_for_no_zone(conn, words):
    assert waits(conn, words, on=("dev:file", "dev:none", "dev:utc")) == ()


@pytest.mark.parametrize("answer", [OTHER, UNKNOWN])
def test_no_and_i_dont_know_keep_a_part_waiting_and_so_does_a_yes_taken_back(conn, answer):
    actions.answer_zone_question(conn, "dev:file", answer, EXAMINER)
    assert waits(conn, "at 9:04 p.m.") == ("dev:file",)
    actions.answer_zone_question(conn, "dev:file", KEPT, EXAMINER)
    assert waits(conn, "at 9:04 p.m.") == ()
    actions.answer_zone_question(conn, "dev:file", answer, EXAMINER)
    assert waits(conn, "at 9:04 p.m.") == ("dev:file",)


def test_whose_zone_counts(conn):
    every = [d for d, _ in PHONES]
    assert waits(conn, "on March 12, 2026", on=every) == ("dev:file", "dev:none", "dev:utc")
    actions.answer_zone_question(conn, "dev:file", KEPT, EXAMINER)
    assert waits(conn, "on March 12, 2026", on=every) == ("dev:none", "dev:utc")


@pytest.mark.parametrize("raw", ["(UTC-05:00) Indiana (East)", "America"])
def test_a_zone_in_words_nobody_can_read_is_none_until_the_expert_gives_one(conn, raw):
    conn.execute("UPDATE devices SET timezone = ? WHERE id = 'dev:none'", (raw,))
    assert waits(conn, "at 9:04 p.m.", on=("dev:none",)) == ("dev:none",)
    actions.set_device_zone(conn, "dev:none", LA, EXAMINER)
    assert waits(conn, "at 9:04 p.m.", on=("dev:none",)) == ()
    # once the file states one, what the expert gave settles nothing
    conn.execute("UPDATE devices SET timezone = 'America/Chicago' WHERE id = 'dev:none'")
    assert waits(conn, "at 9:04 p.m.", on=("dev:none",)) == ("dev:none",)


def test_a_kept_answer_for_a_zone_the_file_no_longer_states_settles_nothing(conn):
    actions.answer_zone_question(conn, "dev:file", KEPT, EXAMINER)
    conn.execute("UPDATE devices SET timezone = 'America/Chicago' WHERE id = 'dev:file'")
    assert waits(conn, "at 9:04 p.m.") == ("dev:file",)


def test_a_kept_answer_for_another_file_under_the_same_name_settles_nothing(conn):
    actions.answer_zone_question(conn, "dev:file", KEPT, EXAMINER)
    assert waits(conn, "at 9:04 p.m.") == ()
    conn.execute("UPDATE sources SET sha256 = 'another file' WHERE id = 'src:file'")
    assert waits(conn, "at 9:04 p.m.") == ("dev:file",)


@pytest.mark.parametrize(
    ("claim", "on", "want"),
    [
        # read on the clock the claim writes: no phone's zone is needed
        ("On March 12, 2026, at 9:04 p.m. PDT, LANG wrote.", "dev:file", ()),
        ("On March 12, 2026, at 9:04 p.m. EDT, LANG wrote.", "dev:none", ()),
        ("On March 12, 2026, at 9:04 p.m. UTC, LANG wrote.", "dev:utc", ()),
        # the claim writes Eastern time, and the record was read on a Los Angeles clock
        ("On March 12, 2026, at 9:04 p.m. EDT, LANG wrote.", "dev:file", ("dev:file",)),
        # two zones, or one code cannot read, settle nothing
        ("At 9:04 p.m. PDT (4:04 a.m. UTC) LANG wrote.", "dev:file", ("dev:file",)),
        ("On March 12, 2026, at 9:04 p.m. BST, LANG wrote.", "dev:file", ("dev:file",)),
        ('LANG wrote "9:04 p.m. PDT" at 9:04 p.m.', "dev:file", ("dev:file",)),
    ],
)
def test_a_claim_that_writes_its_own_zone(conn, claim, on, want):
    assert waits(conn, "at 9:04 p.m.", on=(on,), claim=claim) == want


def test_a_search_from_one_day_to_another_waits_also_when_it_found_nothing(conn):
    day = (AT.replace(hour=7), AT.replace(hour=7) + timedelta(days=1))
    # the part's own words name no day; the search it rests on does
    for words in ("did not call ORLOV", "13 messages", "on March 12"):
        assert waits(conn, words, on=(), searched=[("dev:file", *day)]) == ("dev:file",)
    for ends in ((day[0], None), (None, day[1])):  # open at one end
        assert waits(conn, "13 messages", on=(), searched=[("dev:file", *ends)]) == ("dev:file",)
    assert waits(conn, "13 messages", on=(), searched=[("dev:given", *day)]) == ()
    # with no first and no last day, no zone changes what it finds
    assert waits(conn, "on March 12 did not call", on=()) == ()


def test_a_leapp_phones_own_zone_records_settle_the_times_they_cover(conn):
    dev = {
        "timezone": LA,
        "zones_seen": [{"first": "2026-03-10T00:00:00Z", "last": "2026-03-20T00:00:00Z"}],
        "zone_stretches": [["2026-03-10T00:00:00Z", "2026-03-20T00:00:00Z"]],
    }
    cols = [r[1] for r in conn.execute("PRAGMA table_info(source_coverage)")]
    row = {"source_id": "src:file", "importer": "leapp"}
    row["payload_json"] = json.dumps({"leapp": {"device": dev}})
    row |= {k: "x" for k in cols if k not in row}
    conn.execute(
        f"INSERT INTO source_coverage ({', '.join(row)}) VALUES ({', '.join('?' * len(row))})",  # noqa: S608
        tuple(row.values()),
    )
    assert waits(conn, "at 9:04 p.m.") == ()
    assert waits(conn, "at 9:04 p.m.", at=AT + timedelta(days=30)) == ("dev:file",)
    inside, outside = (AT, AT + timedelta(days=1)), (AT, AT + timedelta(days=30))
    assert waits(conn, "13 messages", on=(), searched=[("dev:file", *inside)]) == ()
    for ends in (outside, (AT, None)):
        assert waits(conn, "13 messages", on=(), searched=[("dev:file", *ends)]) == ("dev:file",)


@pytest.mark.parametrize("day", ["2026-01-15", "2026-03-12", "2026-07-01", "2026-11-01"])
def test_every_moment_falls_on_two_days_somewhere(day):
    """Why a day waits like a clock time: some zone in use (the hold's own list) always moves a
    record to another day, so no record's day is safe without the phone's zone."""
    start = datetime.fromisoformat(day).replace(tzinfo=UTC)
    zones = [ZoneInfo(z) for z in zone_hold.reps(day)]
    for minute in range(0, 24 * 60, 15):
        at = start + timedelta(minutes=minute)
        assert len({at.astimezone(z).date() for z in zones}) > 1


def test_an_event_or_a_plain_word_is_read_as_the_case_has_it(conn):
    assert not names_a_time(conn, "after the BURGLARY")  # the case dates no such event
    assert names_a_time(conn, "early that morning")
