"""A phone that recorded several zone names that are one clock over its records gets one zone.

Overseer's ask under the signed v6 plan, section 6, from the error text of a held-out build
only. None of these tests use that phone's zone names: they use other pairs.
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest

from core import zones
from core.ingest import coverage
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
