"""A phone that recorded several zone names that are one clock over its records gets one zone.

Overseer's ask under the signed v6 plan, section 6, from the error text of a held-out build
only. None of these tests use that phone's zone names: they use other pairs.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from core import zones
from core.ingest import coverage, leapp
from core.ingest.leapp import LeappImporter
from core.zones import same_clock
from tests.test_leapp import _android, _db


def _at(*a: int) -> datetime:
    return datetime(*a, tzinfo=UTC)


@pytest.mark.parametrize(
    ("names", "first", "last", "same"),
    [
        # one zone under its old and its new name: the same offset at every instant
        (["Asia/Calcutta", "Asia/Kolkata"], _at(2015, 1, 1), _at(2024, 1, 1), True),
        # two places, one clock since 1976: same offsets at every instant in 2020-2024 ...
        (["America/New_York", "America/Toronto"], _at(2020, 1, 1), _at(2024, 12, 31), True),
        # ... but not in 1974, when the US kept daylight time in winter and Ontario did not
        (["America/New_York", "America/Toronto"], _at(1973, 6, 1), _at(1975, 6, 1), False),
        # two clocks
        (["America/New_York", "America/Chicago"], _at(2020, 1, 1), _at(2020, 1, 2), False),
        # the same clock today but not in the span: Indiana kept no daylight time until 2006
        (["America/Indiana/Indianapolis", "America/New_York"], _at(2005, 1, 1), _at(2024, 1, 1),
         False),
        (["America/Indiana/Indianapolis", "America/New_York"], _at(2007, 1, 1), _at(2024, 1, 1),
         True),
        # a name this tzdata build does not know, and a span that runs backwards
        (["America/New_York", "Not/AZone"], _at(2020, 1, 1), _at(2020, 1, 2), False),
        (["Asia/Calcutta", "Asia/Kolkata"], _at(2024, 1, 1), _at(2015, 1, 1), False),
    ],
)  # fmt: skip
def test_same_clock_compares_offsets_over_the_span(names, first, last, same) -> None:
    assert same_clock(names, first, last) is same


def test_same_clock_finds_a_change_between_two_samples(monkeypatch) -> None:
    # With one sample for the whole span, New York and Toronto agree at both ends (standard
    # time in December 1973, daylight time in June 1974), yet differ from January 6, 1974, when
    # the US began daylight time, to April 28, when Ontario did. Each zone's change found
    # between the samples is checked at its exact second, so the span is refused.
    monkeypatch.setattr(zones, "_STEP", _at(1975, 1, 1) - _at(1973, 1, 1))
    names = ["America/New_York", "America/Toronto"]
    assert same_clock(names, _at(1973, 12, 1), _at(1974, 6, 1)) is False
    # Changes a zone makes and undoes between two samples are what the hourly step is for.
    assert same_clock(names, _at(1975, 12, 1), _at(1976, 6, 1)) is True


def _phone(rows: list[tuple[str, str]]):  # noqa: ANN202
    lv = _android()  # its records are dated March 2024
    for t, z in rows:
        lv.add("get_battery_usage_v4", **{"Timestamp": t, "Timezone": z})
    return lv


def test_two_names_of_one_clock_set_the_zone_and_name_both(tmp_path: Path) -> None:
    lv = _phone([("2024-03-01T00:00:00Z", "Asia/Kolkata"),
                 ("2024-03-05T00:00:00Z", "Asia/Calcutta"),
                 ("2024-03-02T00:00:00Z", "Asia/Kolkata")])  # fmt: skip
    conn = _db()
    LeappImporter(source_id="and").import_source(lv.write_zip(tmp_path / "a.zip"), conn)
    # the name the phone recorded last, never a name it did not record
    assert conn.execute("SELECT timezone FROM devices").fetchall() == [("Asia/Calcutta",)]
    device = coverage.load(conn, "and").payload["leapp"]["device"]
    assert [z["zone"] for z in device["zones_seen"]] == ["Asia/Calcutta", "Asia/Kolkata"]
    same = device["same_clock"]
    assert same["names"] == ["Asia/Calcutta", "Asia/Kolkata"]
    assert same["chosen_by"] == "recorded_last"
    # the span is the phone's records and zone rows, a day wider at each end
    assert same["first"] <= "2024-02-29T00:00:00Z" and same["last"] >= "2024-03-06T00:00:00Z"
    s = coverage.summary(conn, "and")
    item = next(i for i in s.items if i.code == "leapp_timezone_same_clock")
    text = "".join(t for t, _q in item.parts)
    assert item.level == "info"
    assert "Asia/Calcutta and Asia/Kolkata, the same clock over this phone's records" in text
    assert "the name it recorded last" in text
    assert "leapp_timezones_differ" not in {i.code for i in s.items}


def test_a_tie_goes_to_the_first_name_and_says_so(tmp_path: Path) -> None:
    lv = _phone(
        [("2024-03-01T00:00:00Z", "Asia/Kolkata"), ("2024-03-01T00:00:00Z", "Asia/Calcutta")]
    )
    conn = _db()
    LeappImporter(source_id="and").import_source(lv.write_zip(tmp_path / "a.zip"), conn)
    assert conn.execute("SELECT timezone FROM devices").fetchall() == [("Asia/Calcutta",)]
    device = coverage.load(conn, "and").payload["leapp"]["device"]
    assert device["same_clock"]["chosen_by"] == "first_by_name"
    s = coverage.summary(conn, "and")
    item = next(i for i in s.items if i.code == "leapp_timezone_same_clock")
    assert "first name in alphabetical order" in "".join(t for t, _q in item.parts)


@pytest.mark.parametrize(
    "rows",
    [
        # two clocks
        [("2024-03-01T00:00:00Z", "America/New_York"), ("2024-03-05T00:00:00Z", "America/Chicago")],
        # one clock in 2024, but a zone row from 2005, when Indiana kept no daylight time,
        # stretches the span
        [("2005-07-01T00:00:00Z", "America/New_York"),
         ("2024-03-05T00:00:00Z", "America/Indiana/Indianapolis")],
        # one clock, beside a zone value this reader cannot read
        [("2024-03-01T00:00:00Z", "Asia/Kolkata"), ("2024-03-02T00:00:00Z", "Asia/Calcutta"),
         ("2024-03-03T00:00:00Z", "+0530")],
    ],
)  # fmt: skip
def test_names_that_are_not_one_clock_over_the_records_set_no_zone(tmp_path: Path, rows) -> None:
    conn = _db()
    LeappImporter(source_id="and").import_source(_phone(rows).write_zip(tmp_path / "a.zip"), conn)
    assert conn.execute("SELECT timezone FROM devices").fetchall() == [(None,)]
    device = coverage.load(conn, "and").payload["leapp"]["device"]
    assert "same_clock" not in device


def test_a_record_outside_the_zone_rows_stretches_the_span(tmp_path: Path) -> None:
    # The zone rows are from 2024, when Indianapolis and New York are one clock, but a message
    # from summer 2005 must be placed too, and there they differ.
    lv = _phone([("2024-03-01T00:00:00Z", "America/New_York"),
                 ("2024-03-05T00:00:00Z", "America/Indiana/Indianapolis")])  # fmt: skip
    lv.add(
        "get_sms_mms",
        **{"Date": "2005-07-01T12:00:00Z", "Type": "Received", "Address": "+19195550111",
           "Body": "old", "MSG ID": "99", "Thread ID": "9"},
    )  # fmt: skip
    conn = _db()
    LeappImporter(source_id="and").import_source(lv.write_zip(tmp_path / "a.zip"), conn)
    assert conn.execute("SELECT timezone FROM devices").fetchall() == [(None,)]


def test_same_clock_ends_when_a_change_falls_in_a_spans_last_fraction_of_a_second() -> None:
    # Claude review on #297: the last step ran under a second past a daylight-time change, the
    # search for the change rounded down to the step's start, and the loop never ended.
    change = _at(2024, 3, 10, 7)  # US daylight time begins (07:00 UTC)
    first = change - timedelta(hours=1, microseconds=500_000)
    last = change + timedelta(microseconds=200_000)
    assert same_clock(["America/New_York", "America/Toronto"], first, last) is True
    assert same_clock(["America/New_York", "America/Chicago"], first, last) is False


@pytest.mark.parametrize("bad", ["9999-12-31T12:00:00Z", "2400-01-01T00:00:00Z"])
def test_a_record_with_a_bad_far_date_sets_no_zone_and_never_fails_the_import(
    tmp_path: Path, bad: str
) -> None:
    # Claude review on #297: a 9999 date overflowed the span and failed the import; a date
    # centuries away made the check walk centuries.
    lv = _phone(
        [("2024-03-01T00:00:00Z", "Asia/Kolkata"), ("2024-03-02T00:00:00Z", "Asia/Calcutta")]
    )
    lv.add(
        "get_sms_mms",
        **{"Date": bad, "Type": "Received", "Address": "+19195550111", "Body": "far",
           "MSG ID": "98", "Thread ID": "9"},
    )  # fmt: skip
    conn = _db()
    LeappImporter(source_id="and").import_source(lv.write_zip(tmp_path / "a.zip"), conn)
    # every system stores the far record's time (the import never calls fromtimestamp, which
    # Windows refuses past year 3000), so the span reaches it and no zone is set
    (far,) = conn.execute("SELECT ts_utc FROM messages WHERE body = 'far'").fetchone()
    assert far is not None and far[:4] == bad[:4]
    assert conn.execute("SELECT timezone FROM devices").fetchall() == [(None,)]


@pytest.mark.parametrize(
    ("epoch", "utc"),
    [
        ("253402257600", datetime(9999, 12, 31, 12, tzinfo=UTC)),
        ("32503680000", datetime(3000, 1, 1, tzinfo=UTC)),
        ("-86400.5", datetime(1969, 12, 30, 23, 59, 59, 500000, tzinfo=UTC)),
        # rounded as fromtimestamp rounds the float (1.5e-06 is held just under)
        ("1700000000.0000015", datetime(2023, 11, 14, 22, 13, 20, 1, tzinfo=UTC)),
        ("253402300800", None),  # past 9999-12-31
        ("nan", None),
        ("inf", None),
    ],
)
def test_a_leapp_epoch_is_read_the_same_on_every_system(epoch: str, utc: datetime | None) -> None:
    # Windows' fromtimestamp refuses times before 1970 or past year 3000 that Linux and macOS
    # read, so one file stored different rows on different systems; this runs in CI on both.
    t = leapp._time(epoch)
    assert t.utc == utc
    assert t.raw == (f"{epoch} (LEAPP UTC epoch)" if utc else epoch)


def test_a_name_seen_only_undated_is_never_passed_over_as_not_the_last() -> None:
    # Claude review on #297: iOS's Last Bootstrap Timezone has no time, so the name on the latest
    # dated row is not known to be the name recorded last.
    from core.ingest.leapp import _one_clock

    conn = _db()
    device = {
        "timezone": None,
        "zones_not_read": {},
        "zones_seen": [
            {"zone": "Asia/Kolkata", "rows": 1, "first": None, "last": None, "tables": ["t"]},
            {"zone": "Asia/Calcutta", "rows": 1, "first": "2024-03-01T00:00:00Z",
             "last": "2024-03-01T00:00:00Z", "tables": ["p"]},
        ],
    }  # fmt: skip
    assert _one_clock(conn, "none", device) is True
    assert device["timezone"] == "Asia/Calcutta"  # first by name, not "recorded last"
    assert device["same_clock"]["chosen_by"] == "first_by_name"


def test_the_span_reads_every_table_with_a_record_time() -> None:
    # A check can cite only stored records; the span must hold all of their times.
    import re

    schema = (Path(__file__).resolve().parents[1] / "core" / "schema.sql").read_text()
    dated = {
        m.group(1)
        for m in re.finditer(r"CREATE TABLE (?:IF NOT EXISTS )?(\w+)\s*\((.*?)\n\);", schema, re.S)
        if re.search(r"^\s*ts_utc\b", m.group(2), re.M)
    }
    assert dated == set(leapp._DATED_TABLES)
