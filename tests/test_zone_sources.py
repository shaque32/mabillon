"""Every LEAPP artifact that records the phone's own time zone (core/ingest/leapp.ZONE_SOURCES),
read on synthetic LAVA output only."""

from __future__ import annotations

import sqlite3
import zipfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from core.db import apply_schema
from core.ingest import coverage
from core.ingest.leapp import LeappImporter
from eval.synthetic.leapp import Lava

NY, CHI = "America/New_York", "America/Chicago"


def _db() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    conn.execute("PRAGMA foreign_keys = ON")
    apply_schema(conn)
    return conn


def _import(tmp_path: Path, lv: Lava) -> tuple[sqlite3.Connection, dict[str, Any]]:
    tmp_path.mkdir(parents=True, exist_ok=True)
    conn = _db()
    LeappImporter(source_id="p").import_source(lv.write_zip(tmp_path / "p.zip"), conn)
    return conn, coverage.load(conn, "p").payload["leapp"]["device"]


def _zone(conn: sqlite3.Connection) -> str | None:
    return conn.execute("SELECT timezone FROM devices").fetchone()[0]


def _codes(conn: sqlite3.Connection) -> set[str]:
    s = coverage.summary(conn, "p")
    assert s is not None
    return {i.code for i in s.items}


def test_biome_device_time_zone_sets_an_iphones_zone(tmp_path: Path) -> None:
    lv = Lava(leapp="iLEAPP")
    for day in ("01", "05"):
        lv.add("get_biomeDevTimeZone", **{"SEGB Timestamp": f"2024-03-{day}T00:00:00Z",
                                          "Timezone": NY, "Filename": "1"})  # fmt: skip
    conn, device = _import(tmp_path, lv)
    assert _zone(conn) == NY
    assert device["zones_seen"][0]["tables"] == ["get_biomedevtimezone"]
    assert device["zone_runs"] == [
        {"table": "get_biomedevtimezone", "zone": NY, "first": "2024-03-01T00:00:00Z",
         "last": "2024-03-05T00:00:00Z", "rows": 2},
    ]  # fmt: skip


@pytest.mark.parametrize("key", ["Turbo_Battery", "Turbo_Bluetooth"])
def test_device_health_battery_rows_set_an_android_zone(tmp_path: Path, key: str) -> None:
    lv = Lava(leapp="ALEAPP")
    lv.add(key, **{"Timestamp": "2024-03-01T00:00:00Z", "Timezone": NY})
    conn, _device = _import(tmp_path, lv)
    assert _zone(conn) == NY


def test_device_health_disagreeing_with_battery_usage_sets_no_zone(tmp_path: Path) -> None:
    lv = Lava(leapp="ALEAPP")
    lv.add("get_battery_usage_v4", **{"Timestamp": "2024-03-01T00:00:00Z", "Timezone": NY})
    lv.add("Turbo_Battery", **{"Timestamp": "2024-03-02T00:00:00Z", "Timezone": CHI})
    conn, device = _import(tmp_path, lv)
    assert _zone(conn) is None
    assert [z["zone"] for z in device["zones_seen"]] == [CHI, NY]
    assert "leapp_timezones_differ" in _codes(conn)


def _bugreport(lv: Lava, report: str, zone: str, at: str) -> None:
    lv.add("bugreport_device_facts", **{"Fact": "Build", "Value": "x", "Source File": report})
    lv.add(
        "bugreport_device_facts",
        **{"Fact": "Report time (UTC)", "Value": at, "Origin": "derived", "Source File": report},
    )
    lv.add("bugreport_device_facts", **{"Fact": "Time zone used for UTC values", "Value": zone,
                                        "Origin": "derived", "Source File": report})  # fmt: skip


def test_a_bug_reports_zone_is_read_at_the_reports_time(tmp_path: Path) -> None:
    lv = Lava(leapp="ALEAPP")
    _bugreport(lv, "bugreport-a.zip", NY, "2024-03-01 15:00:00")
    _bugreport(lv, "bugreport-b.zip", NY, "2024-03-09 15:00:00")
    conn, device = _import(tmp_path / "a", lv)
    assert device["zones_seen"][0]["first"] == "2024-03-01T15:00:00Z"
    assert device["zones_seen"][0]["last"] == "2024-03-09T15:00:00Z"
    # a zone found only in bug reports never sets the phone's zone alone: a report is often
    # taken at extraction, after the phone may have moved to the lab's zone (Claude review)
    assert _zone(conn) is None
    assert device["zone_only_from_report"] is True
    assert "leapp_zone_only_from_report" in _codes(conn)
    assert "leapp_no_timezone" not in _codes(conn)
    # beside another table naming the same zone, it does
    lv.add("get_battery_usage_v4", **{"Timestamp": "2024-03-02T00:00:00Z", "Timezone": NY})
    conn, device = _import(tmp_path / "b", lv)
    assert _zone(conn) == NY
    assert device["zone_only_from_report"] is False


def test_a_bug_reports_none_sentence_alone_is_a_value_not_read(tmp_path: Path) -> None:
    # The parser prints the sentence both when persist.sys.timezone is missing and when it names
    # a zone the parser does not know; with no getprop row to settle which, it fails closed
    # (Claude review on #336).
    lv = Lava(leapp="ALEAPP")
    none = "none: the report records no usable time zone"
    _bugreport(lv, "r.zip", none, "2024-03-01 15:00:00")
    lv.add("get_battery_usage_v4", **{"Timestamp": "2024-03-01T00:00:00Z", "Timezone": NY})
    conn, device = _import(tmp_path, lv)
    assert _zone(conn) is None
    assert device["zones_not_read"] == {none: 1}


def test_a_bug_reports_other_facts_are_not_zones(tmp_path: Path) -> None:
    lv = Lava(leapp="ALEAPP")
    lv.add("bugreport_device_facts", **{"Fact": "Build", "Value": "Europe/Paris"})
    conn, device = _import(tmp_path, lv)
    assert _zone(conn) is None
    assert device["zones_seen"] == []


def _powerlog(lv: Lava, at: str, name: str, seconds: str) -> None:
    lv.add("powerlogTimeZone", **{"Timestamp": at, "Time Zone Name": name,
                                  "Seconds From GMT (as stored)": seconds,
                                  "Time Offset (seconds)": "0"})  # fmt: skip


def test_powerlog_rows_whose_offset_fits_the_zone_set_it(tmp_path: Path) -> None:
    lv = Lava(leapp="iLEAPP")
    _powerlog(lv, "2024-01-10T12:00:00Z", NY, "-18000")  # winter
    _powerlog(lv, "2024-07-10T12:00:00Z", NY, "-14400")  # summer
    conn, device = _import(tmp_path, lv)
    assert _zone(conn) == NY
    assert device["zone_offset_clashes"] == {}


def test_a_powerlog_name_beside_an_offset_it_lacks_sets_no_zone(tmp_path: Path) -> None:
    # The name says New York but the phone states Chicago's offset: either may be wrong, so the
    # phone gets no zone and the clash is listed.
    lv = Lava(leapp="iLEAPP")
    _powerlog(lv, "2024-01-10T12:00:00Z", NY, "-18000")
    _powerlog(lv, "2024-01-11T12:00:00Z", NY, "-21600")
    conn, device = _import(tmp_path, lv)
    assert _zone(conn) is None
    assert device["zone_offset_clashes"] == {
        f"{NY} at 2024-01-11T12:00:00Z, stated -21600 s from UTC": 1
    }
    assert "leapp_timezone_offset_clash" in _codes(conn)


def test_an_offset_that_is_not_a_number_is_not_checked(tmp_path: Path) -> None:
    lv = Lava(leapp="iLEAPP")
    _powerlog(lv, "2024-01-10T12:00:00Z", NY, "")
    _powerlog(lv, "2024-01-11T12:00:00Z", NY, "minus five")
    conn, _device = _import(tmp_path, lv)
    assert _zone(conn) == NY


def test_zone_runs_keep_each_tables_zones_in_time_order(tmp_path: Path) -> None:
    # New York, then Chicago, then New York again, on one table; an undated name on another.
    lv = Lava(leapp="iLEAPP")
    for day, z in (("01", NY), ("02", NY), ("03", CHI), ("04", CHI), ("05", NY)):
        lv.add("get_biomeDevTimeZone", **{"SEGB Timestamp": f"2024-03-{day}T00:00:00Z",
                                          "Timezone": z})  # fmt: skip
    lv.add("timezone_info", **{"Property": "Last Bootstrap Timezone", "Property Value": NY})
    _conn, device = _import(tmp_path, lv)
    t = "get_biomedevtimezone"
    assert device["zone_runs"] == [
        {"table": "timezone_info", "zone": NY, "first": None, "last": None, "rows": 1},
        {"table": t, "zone": NY, "first": "2024-03-01T00:00:00Z",
         "last": "2024-03-02T00:00:00Z", "rows": 2},
        {"table": t, "zone": CHI, "first": "2024-03-03T00:00:00Z",
         "last": "2024-03-04T00:00:00Z", "rows": 2},
        {"table": t, "zone": NY, "first": "2024-03-05T00:00:00Z",
         "last": "2024-03-05T00:00:00Z", "rows": 1},
    ]  # fmt: skip


# ---------------------------------------------------------------- Claude review on #336


def test_a_row_at_the_calendars_edge_is_not_checked_and_never_stops_the_import() -> None:
    from datetime import UTC, datetime

    from core.ingest.leapp import _offset_clashes

    assert _offset_clashes(NY, datetime(1, 1, 1, tzinfo=UTC), "-18000") is False
    assert _offset_clashes(NY, datetime(9999, 12, 31, 23, 59, tzinfo=UTC), "-18000") is False


def test_an_offset_written_as_a_whole_real_is_checked(tmp_path: Path) -> None:
    lv = Lava(leapp="iLEAPP")
    _powerlog(lv, "2024-01-10T12:00:00Z", NY, "-18000.0")
    _powerlog(lv, "2024-01-11T12:00:00Z", NY, "-21600.0")
    conn, device = _import(tmp_path, lv)
    assert _zone(conn) is None
    assert len(device["zone_offset_clashes"]) == 1


def test_clashes_and_unread_values_are_both_listed(tmp_path: Path) -> None:
    lv = Lava(leapp="iLEAPP")
    _powerlog(lv, "2024-01-10T12:00:00Z", NY, "-21600")
    _powerlog(lv, "2024-01-11T12:00:00Z", "Not/AZone", "-18000")
    conn, _device = _import(tmp_path, lv)
    assert {"leapp_timezone_offset_clash", "leapp_timezone_not_read"} <= _codes(conn)
    assert "leapp_no_timezone" not in _codes(conn)


def test_a_two_zone_phone_also_lists_its_clashes(tmp_path: Path) -> None:
    lv = Lava(leapp="iLEAPP")
    _powerlog(lv, "2024-01-10T12:00:00Z", NY, "-21600")
    lv.add("timezone_info", **{"Property": "Last Bootstrap Timezone", "Property Value": CHI})
    conn, device = _import(tmp_path, lv)
    # the clashing name is still a zone the phone recorded
    assert [z["zone"] for z in device["zones_seen"]] == [CHI, NY]
    assert {"leapp_timezones_differ", "leapp_timezone_offset_clash"} <= _codes(conn)


def test_bug_reports_with_no_report_name_leave_their_zones_undated(tmp_path: Path) -> None:
    lv = Lava(leapp="ALEAPP")
    for at, z in (("2024-03-01 15:00:00", NY), ("2024-03-09 15:00:00", CHI)):
        for fact, v in (("Report time (UTC)", at), ("Time zone used for UTC values", z)):
            lv.add("bugreport_device_facts", **{"Fact": fact, "Value": v, "Origin": "derived"})
    _conn, device = _import(tmp_path, lv)
    assert [z["zone"] for z in device["zones_seen"]] == [CHI, NY]
    assert all(z["first"] is None for z in device["zones_seen"])


def test_unusable_rows_in_a_row_are_one_run(tmp_path: Path) -> None:
    lv = Lava(leapp="ALEAPP")
    for day in ("01", "02", "03"):
        lv.add("Turbo_Battery", **{"Timestamp": f"2024-03-{day}T00:00:00Z", "Timezone": "-05:00"})
    _conn, device = _import(tmp_path, lv)
    assert device["zone_runs"] == [
        {"table": "turbo_battery", "zone": None, "first": "2024-03-01T00:00:00Z",
         "last": "2024-03-03T00:00:00Z", "rows": 3},
    ]  # fmt: skip


def test_a_powerlog_row_at_a_daylight_time_change_may_state_either_sides_offset(
    tmp_path: Path,
) -> None:
    # New York moved from -18000 to -14400 at 2024-03-10T07:00:00Z (Claude review on #336)
    lv = Lava(leapp="iLEAPP")
    _powerlog(lv, "2024-03-10T07:00:05Z", NY, "-18000")
    _powerlog(lv, "2024-03-10T06:59:55Z", NY, "-14400")
    _powerlog(lv, "2024-03-20T12:00:00Z", NY, "-14400")
    conn, device = _import(tmp_path, lv)
    assert _zone(conn) == NY
    assert device["zone_offset_clashes"] == {}


def test_a_zone_table_that_cannot_be_read_is_listed_and_the_records_still_import(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import sqlite3 as sq

    from core.ingest import leapp

    lv = Lava(leapp="ALEAPP")
    lv.add("get_battery_usage_v4", **{"Timestamp": "2024-03-01T00:00:00Z", "Timezone": NY})
    lv.add("Turbo_Bluetooth", **{"Timestamp": "2024-03-01T00:00:00Z", "Timezone": NY})
    lv.add("get_sms_mms", **{"Date": "2024-03-01T12:00:00Z", "Type": "Received",
                             "Address": "+19195550100", "Body": "hi", "MSG ID": "1",
                             "Thread ID": "1"})  # fmt: skip
    real = leapp.Lava.rows

    def rows(self, art):  # noqa: ANN001, ANN202
        if art.key == "Turbo_Bluetooth":
            raise sq.DatabaseError("database disk image is malformed")
        return real(self, art)

    monkeypatch.setattr(leapp.Lava, "rows", rows)
    conn, device = _import(tmp_path, lv)
    assert conn.execute("SELECT COUNT(*) FROM messages").fetchone() == (1,)
    assert _zone(conn) is None
    assert device["zone_tables_not_read"] == {"turbo_bluetooth": "database disk image is malformed"}
    assert "leapp_zone_table_not_read" in _codes(conn)
    assert "leapp_no_timezone" not in _codes(conn)


def test_a_huge_stated_offset_is_not_checked_and_never_stops_the_import(tmp_path: Path) -> None:
    lv = Lava(leapp="iLEAPP")
    _powerlog(lv, "2024-01-10T12:00:00Z", NY, "99999999999999")
    _powerlog(lv, "2024-01-11T12:00:00Z", NY, "1e20")
    conn, device = _import(tmp_path, lv)
    assert _zone(conn) == NY
    assert device["zone_offset_clashes"] == {}


def test_a_zone_table_missing_a_column_it_names_is_listed_not_read_in_part(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from eval.synthetic import leapp as synth

    # a LEAPP build that writes Turbo_Battery's zone under another header
    monkeypatch.setitem(
        synth.HEADERS, "Turbo_Battery", (("Timestamp", "datetime"), "Battery Level", "Time Zone")
    )
    lv = Lava(leapp="ALEAPP")
    lv.add("get_battery_usage_v4", **{"Timestamp": "2024-03-01T00:00:00Z", "Timezone": NY})
    lv.add("Turbo_Battery", **{"Timestamp": "2024-03-01T00:00:00Z", "Time Zone": CHI})
    conn, device = _import(tmp_path, lv)
    assert _zone(conn) is None
    assert "Timezone" in device["zone_tables_not_read"]["turbo_battery"]
    assert "leapp_zone_table_not_read" in _codes(conn)


def test_an_empty_zone_table_of_another_shape_is_no_problem(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from eval.synthetic import leapp as synth

    monkeypatch.setitem(synth.HEADERS, "Turbo_Battery", (("Timestamp", "datetime"), "Other"))
    lv = Lava(leapp="ALEAPP")
    lv.add("get_battery_usage_v4", **{"Timestamp": "2024-03-01T00:00:00Z", "Timezone": NY})
    lv.tables["Turbo_Battery"] = []
    conn, device = _import(tmp_path, lv)
    assert _zone(conn) == NY
    assert device["zone_tables_not_read"] == {}


def test_a_bug_report_zone_of_another_origin_is_not_read(tmp_path: Path) -> None:
    # bugreportDevice.py at ed1b63d writes this fact only as 'derived' (persist.sys.timezone)
    lv = Lava(leapp="ALEAPP")
    lv.add("bugreport_device_facts", **{"Fact": "Time zone used for UTC values", "Value": "UTC",
                                        "Origin": "assumed", "Source File": "r.zip"})  # fmt: skip
    conn, device = _import(tmp_path, lv)
    assert _zone(conn) is None
    assert device["zones_seen"] == []


def test_a_zone_table_the_manifest_lists_with_rows_but_the_database_lacks_is_listed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from core.ingest import leapp

    lv = Lava(leapp="ALEAPP")
    lv.add("get_battery_usage_v4", **{"Timestamp": "2024-03-01T00:00:00Z", "Timezone": NY})
    lv.add("Turbo_Battery", **{"Timestamp": "2024-03-01T00:00:00Z", "Timezone": CHI})
    real = leapp.Lava.has_table
    monkeypatch.setattr(
        leapp.Lava, "has_table", lambda self, art: art.key != "Turbo_Battery" and real(self, art)
    )
    conn, device = _import(tmp_path, lv)
    assert _zone(conn) is None
    assert device["zone_tables_not_read"] == {"turbo_battery": "its table is not in the database"}
    assert "leapp_zone_table_not_read" in _codes(conn)


def test_a_powerlog_row_on_the_uncorrected_clock_is_undated(tmp_path: Path) -> None:
    # powerlog.py _corrected_utc at fb05694: with no time-offset entries the Time Offset column
    # is empty and the time is the log's own clock (Claude review on #336)
    lv = Lava(leapp="iLEAPP")
    lv.add("powerlogTimeZone", **{"Timestamp": "2024-01-10T12:00:00Z", "Time Zone Name": NY,
                                  "Seconds From GMT (as stored)": "-21600"})  # fmt: skip
    conn, device = _import(tmp_path, lv)
    assert device["zones_seen"][0]["first"] is None
    assert device["zone_offset_clashes"] == {}  # not checked: no time to check it at
    assert _zone(conn) == NY


@pytest.mark.parametrize("key", ["turbo_battery", "TURBO_BATTERY"])
def test_a_zone_table_keyed_in_another_case_is_read(tmp_path: Path, key: str) -> None:
    import json
    import zipfile

    lv = Lava(leapp="ALEAPP")
    lv.add("get_battery_usage_v4", **{"Timestamp": "2024-03-01T00:00:00Z", "Timezone": NY})
    lv.add("Turbo_Battery", **{"Timestamp": "2024-03-05T00:00:00Z", "Timezone": CHI})
    src = lv.write_zip(tmp_path / "a.zip")
    out = tmp_path / "p.zip"
    renamed = False
    with zipfile.ZipFile(src) as zin, zipfile.ZipFile(out, "w") as zout:
        for item in zin.infolist():
            data = zin.read(item)
            # the manifest is _lava_data.lava (CodeRabbit on #388: a .json name matched nothing)
            if item.filename.endswith("_lava_data.lava"):
                text = json.dumps(json.loads(data))
                assert '"Turbo_Battery"' in text
                data = text.replace('"Turbo_Battery"', f'"{key}"').encode()
                renamed = True
            zout.writestr(item, data)
    assert renamed
    conn = _db()
    LeappImporter(source_id="p").import_source(out, conn)
    assert _zone(conn) is None
    device = coverage.load(conn, "p").payload["leapp"]["device"]
    assert [z["zone"] for z in device["zones_seen"]] == [CHI, NY]


@pytest.mark.parametrize("value", ["America", "US", "x" * 300])
def test_a_zone_value_naming_a_folder_or_too_long_is_not_read_and_never_stops_the_import(
    tmp_path: Path, value: str
) -> None:
    lv = Lava(leapp="ALEAPP")
    lv.add("Turbo_Battery", **{"Timestamp": "2024-03-01T00:00:00Z", "Timezone": value})
    lv.add("get_sms_mms", **{"Date": "2024-03-01T12:00:00Z", "Type": "Received",
                             "Address": "+19195550100", "Body": "hi", "MSG ID": "1",
                             "Thread ID": "1"})  # fmt: skip
    conn, device = _import(tmp_path, lv)
    assert conn.execute("SELECT COUNT(*) FROM messages").fetchone() == (1,)
    assert device["zones_not_read"] == {value: 1}


def test_a_ufed_device_values_zone_is_not_read(tmp_path: Path) -> None:
    # its parser reads any file named device_values.plist, so nothing ties it to the phone
    lv = Lava(leapp="iLEAPP")
    lv.add("Ph087UFEDdevcievaluesplist", **{"Property": "TimeZone", "Property Value": NY})
    conn, device = _import(tmp_path, lv)
    assert _zone(conn) is None
    assert device["zones_seen"] == []


def test_a_logd_zone_change_line_cuts_spans_and_is_no_zone(tmp_path: Path) -> None:
    lv = Lava(leapp="iLEAPP")
    for day, z in (("01", NY), ("03", NY), ("05", CHI)):
        lv.add("get_biomeDevTimeZone", **{"SEGB Timestamp": f"2024-03-{day}T00:00:00Z",
                                          "Timezone": z})  # fmt: skip
    lv.add("diagnosticLogdEvents", **{"Timestamp (UTC)": "2024-03-02T00:00:00Z",
                                      "Event": "Time zone changed"})  # fmt: skip
    lv.add("diagnosticLogdEvents", **{"Timestamp (UTC)": "2024-03-02T06:00:00Z",
                                      "Event": "Shutdown-related log entry"})  # fmt: skip
    _conn, device = _import(tmp_path, lv)
    assert device["zones_not_read"] == {}
    assert [(s["zone"], s["from"][:10], s["to"][:10]) for s in device["zone_spans"]] == [
        (NY, "2024-03-01", "2024-03-01"), (NY, "2024-03-03", "2024-03-03"),
        (CHI, "2024-03-05", "2024-03-05"),
    ]  # fmt: skip


def test_a_logd_zone_change_beside_one_zone_name_sets_no_one_zone(tmp_path: Path) -> None:
    # Claude review on #336: after a logged change the phone may be in a zone no table names
    lv = Lava(leapp="iLEAPP")
    lv.add("get_biomeDevTimeZone", **{"SEGB Timestamp": "2024-03-01T00:00:00Z", "Timezone": NY})
    lv.add("diagnosticLogdEvents", **{"Timestamp (UTC)": "2024-03-03T00:00:00Z",
                                      "Event": "Time zone changed"})  # fmt: skip
    conn, device = _import(tmp_path, lv)
    assert _zone(conn) is None
    assert device["zone_changes_logged"] == {
        "tables": ["diagnosticlogdevents"],
        "count": 1,
        "undated": 0,
        "first": "2024-03-03T00:00:00Z",
        "last": "2024-03-03T00:00:00Z",
    }
    assert device["zone_spans"] == [
        {"zone": NY, "from": "2024-03-01T00:00:00Z", "to": "2024-03-01T00:00:00Z"}
    ]
    assert "leapp_zone_changes_logged" in _codes(conn)
    assert "leapp_no_timezone" not in _codes(conn)


def test_an_older_powerlog_shape_without_offset_columns_still_gives_its_zone(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from eval.synthetic import leapp as synth

    monkeypatch.setitem(
        synth.HEADERS, "powerlogTimeZone", (("Timestamp", "datetime"), "Time Zone Name")
    )
    lv = Lava(leapp="iLEAPP")
    lv.add("powerlogTimeZone", **{"Timestamp": "2024-01-10T12:00:00Z", "Time Zone Name": NY})
    conn, device = _import(tmp_path, lv)
    assert _zone(conn) == NY
    assert device["zones_seen"][0]["first"] is None  # undated: no time-offset column


def test_an_undated_logd_zone_change_sets_no_zone_and_no_spans(tmp_path: Path) -> None:
    lv = Lava(leapp="iLEAPP")
    for day in ("01", "02"):
        lv.add("get_biomeDevTimeZone", **{"SEGB Timestamp": f"2024-03-{day}T00:00:00Z",
                                          "Timezone": NY})  # fmt: skip
    lv.add("diagnosticLogdEvents", **{"Event": "Time zone changed"})
    conn, device = _import(tmp_path, lv)
    assert _zone(conn) is None
    assert device["zone_changes_logged"]["undated"] == 1
    assert device["zone_spans"] == []
    assert device["zone_spans_none_because"] == {"why": "unusable_undated"}
    assert "leapp_zone_changes_logged" in _codes(conn)


def test_a_logd_zone_change_with_no_zone_name_still_gets_empty_spans(tmp_path: Path) -> None:
    # Grok review on #336: a phone that logged a change but names no zone is known not to have
    # kept one zone, so an expert's one zone must never fill it (the key's presence says so)
    lv = Lava(leapp="iLEAPP")
    lv.add("diagnosticLogdEvents", **{"Timestamp (UTC)": "2024-03-03T00:00:00Z",
                                      "Event": "Time zone changed"})  # fmt: skip
    lv.add("diagnosticLogdEvents", **{"Event": "Time zone changed"})
    conn, device = _import(tmp_path, lv)
    assert _zone(conn) is None
    assert device["zone_changes_logged"]["count"] == 2
    assert device["zone_spans"] == []
    assert device["zone_spans_none_because"] == {"why": "no_names"}
    assert "leapp_zone_spans" in _codes(conn)


def test_a_samsung_zone_change_log_cuts_a_travelling_phones_spans(tmp_path: Path) -> None:
    # Claude review on #336: battery Chicago on 03-01 and 03-10, the wellbeing log Chicago to
    # Tokyo on 03-03 and back on 03-06: 03-04 is in no span, never read as Chicago.
    from core.zones import span_zone

    lv = Lava(leapp="ALEAPP")
    for day, z in (("01", CHI), ("10", CHI), ("20", NY)):
        lv.add("get_battery_usage_v4", **{"Timestamp": f"2024-03-{day}T00:00:00Z", "Timezone": z})
    for day, a, b in (("03", CHI, "Asia/Tokyo"), ("06", "Asia/Tokyo", CHI)):
        row = {"Timestamp": f"2024-03-{day}T00:00:00Z", "Previous Timezone": a, "New Timezone": b}
        lv.add("samsung_wellbeing_timezone", **row)
    conn, device = _import(tmp_path, lv)
    assert _zone(conn) is None
    assert device["zone_changes_logged"]["tables"] == ["samsung_wellbeing_timezone"]
    t = datetime(2024, 3, 4, tzinfo=UTC)
    assert span_zone(device["zone_spans"], t) is None
    assert [z["zone"] for z in device["zones_seen"]] == [CHI, NY]


def test_a_one_zone_change_log_set_aside_is_kept_with_why(tmp_path: Path) -> None:
    # Claude review on #336: a log naming one zone, unused because a zone table could not be
    # read (here Turbo_Battery without its Timezone column), stays in the payload and on the
    # coverage page with the reason.
    lv = Lava(leapp="ALEAPP")
    row = {"Timestamp": "2024-03-02T00:00:00Z", "Previous Timezone": CHI, "New Timezone": CHI}
    lv.add("samsung_wellbeing_timezone", **row)
    lv.add("Turbo_Battery", **{"Timestamp": "2024-03-01T00:00:00Z", "Timezone": "America/Chicago",
                               "Battery Level": "50"})  # fmt: skip
    zip_path = lv.write_zip(tmp_path / "p.zip")
    work = tmp_path / "w"
    with zipfile.ZipFile(zip_path) as z:
        z.extractall(work)
    db = next(work.rglob("*.db"))
    with sqlite3.connect(db) as c:
        (table,) = next(
            r for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")
            if r[0].lower() == "turbo_battery"
        )  # fmt: skip
        c.execute(f'ALTER TABLE "{table}" DROP COLUMN "Timezone"')
    with zipfile.ZipFile(tmp_path / "q.zip", "w") as z:
        for f in work.rglob("*"):
            if f.is_file():
                z.write(f, f.relative_to(work))
    conn = _db()
    LeappImporter(source_id="p").import_source(tmp_path / "q.zip", conn)
    device = coverage.load(conn, "p").payload["leapp"]["device"]
    assert _zone(conn) is None
    assert device["zone_change_log"]["zones"] == [CHI]
    assert device["zone_change_log"]["not_used_because"] == "a zone table could not be read"
    s = coverage.summary(conn, "p")
    assert s is not None
    text = " ".join(i.plain for i in s.items if i.code == "leapp_zone_change_log_not_used")
    assert "It was not used because a zone table could not be read." in text


def _travel_log(lv: Lava) -> None:
    row = {"Timestamp": "2024-03-03T00:00:00Z", "Previous Timezone": CHI,
           "New Timezone": "Asia/Tokyo"}  # fmt: skip
    lv.add("samsung_wellbeing_timezone", **row)


def test_a_change_log_that_cannot_be_read_is_listed_and_the_import_goes_on(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Claude review on #336: the log is read once, inside the guard
    from core.ingest import leapp

    lv = Lava(leapp="ALEAPP")
    _travel_log(lv)
    real = leapp.Lava.rows

    def rows(self, art):  # noqa: ANN001, ANN202
        if art.key == "samsung_wellbeing_timezone":
            raise ValueError("has columns that hide its row ids")
        return real(self, art)

    monkeypatch.setattr(leapp.Lava, "rows", rows)
    conn, device = _import(tmp_path, lv)
    assert _zone(conn) is None
    assert "samsung_wellbeing_timezone" in device["zone_tables_not_read"]


def test_a_change_log_the_manifest_lists_but_the_database_lacks_is_listed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from core.ingest import leapp

    lv = Lava(leapp="ALEAPP")
    lv.add("Turbo_Battery", **{"Timestamp": "2024-03-01T00:00:00Z", "Timezone": CHI})
    _travel_log(lv)
    real = leapp.Lava.has_table
    monkeypatch.setattr(
        leapp.Lava,
        "has_table",
        lambda self, art: art.key != "samsung_wellbeing_timezone" and real(self, art),
    )
    conn, device = _import(tmp_path, lv)
    assert _zone(conn) is None
    assert device["zone_tables_not_read"] == {
        "samsung_wellbeing_timezone": "its table is not in the database"
    }


def test_a_change_log_keyed_in_another_case_is_read(tmp_path: Path) -> None:
    import json

    lv = Lava(leapp="ALEAPP")
    lv.add("Turbo_Battery", **{"Timestamp": "2024-03-01T00:00:00Z", "Timezone": CHI})
    _travel_log(lv)
    src = lv.write_zip(tmp_path / "a.zip")
    out = tmp_path / "p.zip"
    renamed = False
    with zipfile.ZipFile(src) as zin, zipfile.ZipFile(out, "w") as zout:
        for item in zin.infolist():
            data = zin.read(item)
            if item.filename.endswith("_lava_data.lava"):  # the manifest (CodeRabbit on #388)
                text = json.dumps(json.loads(data))
                assert '"samsung_wellbeing_timezone"' in text
                data = text.replace(
                    '"samsung_wellbeing_timezone"', '"Samsung_Wellbeing_Timezone"'
                ).encode()
                renamed = True
            zout.writestr(item, data)
    assert renamed
    conn = _db()
    LeappImporter(source_id="p").import_source(out, conn)
    assert _zone(conn) is None
    device = coverage.load(conn, "p").payload["leapp"]["device"]
    assert device["zone_changes_logged"]["count"] == 1


def test_a_change_log_beside_an_unreadable_zone_value_is_kept_and_cut(tmp_path: Path) -> None:
    # Claude review on #336: a Turbo value this reader cannot read and a log naming two zones:
    # the log is listed and its row is a change, so no expert zone fills the phone
    lv = Lava(leapp="ALEAPP")
    lv.add("Turbo_Battery", **{"Timestamp": "2024-03-01T00:00:00Z", "Timezone": "-0500"})
    _travel_log(lv)
    conn, device = _import(tmp_path, lv)
    assert _zone(conn) is None
    assert device["zone_change_log"]["zones"] == [CHI, "Asia/Tokyo"]
    assert device["zone_changes_logged"]["count"] == 1
    assert device["zone_spans"] == []
    assert {"leapp_zone_change_log_not_used", "leapp_zone_changes_logged"} <= _codes(conn)


@pytest.mark.parametrize(
    ("recorded", "zone", "not_read"),
    [
        ("America/Denver", None, {}),  # a zone the parser could not name but this reader knows
        ("Mars/Olympus", None, {"Mars/Olympus": 1}),  # a value no reader knows
    ],
)
def test_a_bug_reports_none_sentence_reads_the_recorded_property(
    tmp_path: Path, recorded: str, zone: str | None, not_read: dict[str, int]
) -> None:
    # Claude review on #336: the "none" sentence is also printed for a zone the parser does not
    # know; the report's getprop persist.sys.timezone row then holds what the phone recorded
    lv = Lava(leapp="ALEAPP")
    _bugreport(lv, "r.zip", "none: the report records no usable time zone", "2024-03-05 15:00:00")
    lv.add("bugreport_device_facts", **{"Fact": "persist.sys.timezone", "Value": recorded,
                                        "Origin": "getprop", "Source File": "r.zip"})  # fmt: skip
    lv.add("get_battery_usage_v4", **{"Timestamp": "2024-03-01T00:00:00Z", "Timezone": NY})
    conn, device = _import(tmp_path, lv)
    assert _zone(conn) == zone
    assert device["zones_not_read"] == not_read
    if not not_read:
        assert [z["zone"] for z in device["zones_seen"]] == [recorded, NY]


def test_another_reports_zone_property_is_not_this_reports(tmp_path: Path) -> None:
    lv = Lava(leapp="ALEAPP")
    _bugreport(lv, "r.zip", "none: the report records no usable time zone", "2024-03-05 15:00:00")
    prop = {"Fact": "persist.sys.timezone", "Value": "Europe/Paris", "Origin": "getprop",
            "Source File": "other.zip"}  # fmt: skip
    lv.add("bugreport_device_facts", **prop)
    lv.add("get_battery_usage_v4", **{"Timestamp": "2024-03-01T00:00:00Z", "Timezone": NY})
    conn, device = _import(tmp_path, lv)
    # another report's property is not this report's zone: this one stays a value not read
    assert _zone(conn) is None
    assert "Europe/Paris" not in [z["zone"] for z in device["zones_seen"]]


def test_a_phone_that_changed_zone_is_not_told_one_zone_fixes_it(tmp_path: Path) -> None:
    # Claude review on #336: the coverage page never invites one zone for a travelling phone
    lv = Lava(leapp="iLEAPP")
    lv.add("get_biomeDevTimeZone", **{"SEGB Timestamp": "2024-03-01T00:00:00Z", "Timezone": NY})
    lv.add("diagnosticLogdEvents", **{"Timestamp (UTC)": "2024-03-03T00:00:00Z",
                                      "Event": "Time zone changed"})  # fmt: skip
    conn, _device = _import(tmp_path, lv)
    s = coverage.summary(conn, "p")
    assert s is not None
    text = " ".join(i.plain for i in s.items)
    assert "until the phone's zone is set" not in text
    assert "no zone can be given for this phone" in text


def test_a_powerlog_zone_change_trigger_cuts_and_sets_no_one_zone(tmp_path: Path) -> None:
    # Claude review on #336: a row PowerLog wrote on the system's zone-change notification is a
    # change, like a logd line: the phone that moved gets no one zone
    lv = Lava(leapp="iLEAPP")
    for day, trigger in (("01", "kCFTimeZoneSystemTimeZoneDidChangeNotification"),
                         ("02", "powerlog"), ("03", "powerlog")):  # fmt: skip
        lv.add("powerlogTimeZone", **{"Timestamp": f"2024-03-{day}T00:00:00Z",
                                      "Time Zone Name": NY, "Trigger": trigger,
                                      "Time Offset (seconds)": "0"})  # fmt: skip
    conn, device = _import(tmp_path, lv)
    assert _zone(conn) is None
    assert device["zone_changes_logged"]["count"] == 1
    assert device["zone_changes_logged"]["tables"] == ["powerlogtimezone"]
    # the cut falls just before the row, which stays a point of its zone
    spans = device["zone_spans"]
    assert spans == [{"zone": NY, "from": "2024-03-01T00:00:00Z", "to": "2024-03-03T00:00:00Z"}]


def test_powerlog_rows_all_on_the_change_trigger_keep_their_zone_points(tmp_path: Path) -> None:
    from core.zones import span_zone

    lv = Lava(leapp="iLEAPP")
    for day, z in (("01", NY), ("05", NY), ("09", CHI), ("12", CHI)):
        lv.add("powerlogTimeZone", **{"Timestamp": f"2024-01-{day}T00:00:00Z", "Time Zone Name": z,
                                      "Trigger": "kCFTimeZoneSystemTimeZoneDidChangeNotification",
                                      "Time Offset (seconds)": "0"})  # fmt: skip
    conn, device = _import(tmp_path, lv)
    assert _zone(conn) is None
    spans = device["zone_spans"]
    assert span_zone(spans, datetime(2024, 1, 5, tzinfo=UTC)) == NY
    assert span_zone(spans, datetime(2024, 1, 12, tzinfo=UTC)) == CHI
    assert span_zone(spans, datetime(2024, 1, 7, tzinfo=UTC)) is None


def test_a_powerlog_change_row_with_no_zone_name_still_cuts(tmp_path: Path) -> None:
    lv = Lava(leapp="iLEAPP")
    for day, name, trigger in (("01", NY, "powerlog"),
                               ("03", "", "kCFTimeZoneSystemTimeZoneDidChangeNotification"),
                               ("05", NY, "powerlog")):  # fmt: skip
        lv.add("powerlogTimeZone", **{"Timestamp": f"2024-03-{day}T00:00:00Z",
                                      "Time Zone Name": name, "Trigger": trigger,
                                      "Time Offset (seconds)": "0"})  # fmt: skip
    conn, device = _import(tmp_path, lv)
    assert _zone(conn) is None
    assert device["zone_changes_logged"]["count"] == 1


def test_a_change_log_renaming_the_tables_zone_is_no_change(tmp_path: Path) -> None:
    # Claude review on #336: a tzdata rename in the log (Asia/Calcutta -> Asia/Kolkata) beside
    # tables naming Asia/Kolkata is one clock, not a change: the phone keeps its zone
    lv = Lava(leapp="ALEAPP")
    lv.add(
        "get_battery_usage_v9", **{"Timestamp": "2024-03-01T00:00:00Z", "Timezone": "Asia/Kolkata"}
    )
    row = {"Timestamp": "2024-03-02T00:00:00Z", "Previous Timezone": "Asia/Calcutta",
           "New Timezone": "Asia/Kolkata"}  # fmt: skip
    lv.add("samsung_wellbeing_timezone", **row)
    conn, device = _import(tmp_path, lv)
    assert _zone(conn) == "Asia/Kolkata"
    assert device["zone_changes_logged"] is None


def test_a_log_move_between_zones_of_one_winter_offset_is_a_change(tmp_path: Path) -> None:
    # Claude review on #336: Denver -> Phoenix in January share an offset that day but not in
    # summer: a change, not a rename
    lv = Lava(leapp="ALEAPP")
    lv.add(
        "get_battery_usage_v9",
        **{"Timestamp": "2024-01-05T00:00:00Z", "Timezone": "America/Denver"},
    )
    row = {"Timestamp": "2024-01-10T00:00:00Z", "Previous Timezone": "America/Denver",
           "New Timezone": "America/Phoenix"}  # fmt: skip
    lv.add("samsung_wellbeing_timezone", **row)
    conn, device = _import(tmp_path, lv)
    assert _zone(conn) is None
    assert device["zone_changes_logged"]["count"] == 1


def test_a_log_agreeing_with_a_bug_report_zone_sets_it(tmp_path: Path) -> None:
    # Claude review on #336: the log is then a second source of that zone
    lv = Lava(leapp="ALEAPP")
    _bugreport(lv, "r.zip", CHI, "2024-03-09 15:00:00")
    row = {"Timestamp": "2024-03-02T00:00:00Z", "Previous Timezone": CHI, "New Timezone": CHI}
    lv.add("samsung_wellbeing_timezone", **row)
    conn, device = _import(tmp_path, lv)
    assert _zone(conn) == CHI
    assert device["zone_only_from_report"] is False


def test_a_renaming_log_with_no_zone_table_is_one_clock(tmp_path: Path) -> None:
    lv = Lava(leapp="ALEAPP")
    row = {"Timestamp": "2024-03-02T00:00:00Z", "Previous Timezone": "Asia/Calcutta",
           "New Timezone": "Asia/Kolkata"}  # fmt: skip
    lv.add("samsung_wellbeing_timezone", **row)
    conn, device = _import(tmp_path, lv)
    assert _zone(conn) is None  # one name only sets a zone (#337)
    assert device["zone_change_log"]["one_clock"] is True
    assert "zone_spans" not in device


def test_a_log_row_near_the_calendars_end_never_stops_the_import(tmp_path: Path) -> None:
    lv = Lava(leapp="ALEAPP")
    row = {"Timestamp": "9998-11-26T00:00:00Z", "Previous Timezone": "Asia/Calcutta",
           "New Timezone": "Asia/Kolkata"}  # fmt: skip
    lv.add("samsung_wellbeing_timezone", **row)
    conn, device = _import(tmp_path, lv)
    assert _zone(conn) is None
    assert isinstance(device["zone_change_log"]["one_clock"], bool)  # read, never a crash


def test_the_log_clock_test_reads_an_overflow_as_not_one_clock(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from core.ingest import leapp

    def boom(*_a: object) -> bool:
        raise OverflowError("date value out of range")

    monkeypatch.setattr(leapp, "same_clock", boom)
    rows = [("t", datetime(2024, 3, 2, tzinfo=UTC), "Asia/Calcutta", "Asia/Kolkata")]
    assert leapp._log_one_clock(rows)({"Asia/Calcutta", "Asia/Kolkata"}) is False


@pytest.mark.parametrize(
    ("at", "prev", "new"),
    [("0002-02-05T00:30:00Z", NY, "America/Los_Angeles"),
     ("9998-11-26T20:00:00Z", "Asia/Tokyo", "Asia/Seoul")],
)  # fmt: skip
@pytest.mark.parametrize("with_table", [False, True])
def test_a_change_log_row_at_the_calendars_edge_is_a_change(
    tmp_path: Path, at: str, prev: str, new: str, with_table: bool
) -> None:
    # Claude duet on c169129: same_clock overflowed on these windows and stopped the import.
    lv = Lava(leapp="ALEAPP")
    if with_table:
        lv.add("get_battery_usage_v4", **{"Timestamp": "2024-03-01T00:00:00Z", "Timezone": NY})
    lv.add("samsung_wellbeing_timezone",
           **{"Timestamp": at, "Previous Timezone": prev, "New Timezone": new})  # fmt: skip
    conn, device = _import(tmp_path, lv)
    assert _zone(conn) is None
    if with_table:
        assert device["zone_changes_logged"]["count"] == 1
    else:
        assert device["zone_change_log"]["one_clock"] is False


def _zip_with_tableless(tmp_path: Path, lv: Lava, entry: dict[str, Any]) -> Path:
    import io
    import json
    import zipfile

    manifest, data = lv.build()
    next(v for v in manifest["artifacts"].values() if v).append(entry)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("LEAPP_Reports_x/_lava_data.lava", json.dumps(manifest))
        z.writestr("LEAPP_Reports_x/_lava_artifacts.db", data)
    tmp_path.mkdir(parents=True, exist_ok=True)
    path = tmp_path / "t.zip"
    path.write_bytes(buf.getvalue())
    return path


@pytest.mark.parametrize("key", ["Turbo_Battery", "samsung_wellbeing_timezone"])
@pytest.mark.parametrize("count", [3, None, 0])
def test_a_zone_source_the_manifest_names_no_table_for_blocks_the_zone(
    tmp_path: Path, key: str, count: int | None
) -> None:
    # Claude duet on 5fbc0d3, ba27e67, c169129: a zone source listed with records but no table
    # may hold another zone, so the phone gets none; one counted empty holds nothing.
    lv = Lava(leapp="ALEAPP")
    lv.add("get_battery_usage_v4", **{"Timestamp": "2024-03-01T00:00:00Z", "Timezone": NY})
    entry = {"name": "X", "artifact_key": key, "record_count": count}
    conn = _db()
    LeappImporter(source_id="p").import_source(_zip_with_tableless(tmp_path, lv, entry), conn)
    device = coverage.load(conn, "p").payload["leapp"]["device"]
    if count == 0:
        assert _zone(conn) == NY
        assert device.get("zone_tables_not_read", {}) == {}
    else:
        assert _zone(conn) is None
        assert device["zone_tables_not_read"] == {"X": "the manifest names no table for it"}
        assert "leapp_zone_table_not_read" in _codes(conn)


def _given(conn: sqlite3.Connection, zone: str) -> str | None:
    from core.review import actions

    (did,) = conn.execute("SELECT id FROM devices").fetchone()
    return actions.set_device_zone(conn, did, zone, "expert:Test")


def _sms(lv: Lava, at: str) -> None:
    lv.add("get_sms_mms", **{"Date": at, "Type": "Received", "Address": "+19195550100",
                             "Body": "hi", "MSG ID": at})  # fmt: skip


def test_one_clock_names_beside_an_unreadable_value_are_no_change_of_zone(
    tmp_path: Path,
) -> None:
    # #364 review on #336: Asia/Calcutta and Asia/Kolkata are one clock at every record, so the
    # phone did not change zone because a third value could not be read; the value stays set
    # aside and listed, no one zone is set, and an expert may give one, as on main
    lv = Lava(leapp="ALEAPP")
    lv.add("Turbo_Battery", **{"Timestamp": "2024-03-01T00:00:00Z", "Timezone": "Asia/Calcutta"})
    lv.add("get_battery_usage_v4", **{"Timestamp": "2024-03-05T00:00:00Z",
                                      "Timezone": "Asia/Kolkata"})  # fmt: skip
    lv.add("Turbo_Battery", **{"Timestamp": "2024-03-07T00:00:00Z", "Timezone": "America"})
    _sms(lv, "2024-03-03T12:00:00Z")
    conn, device = _import(tmp_path, lv)
    assert _zone(conn) is None
    assert "zone_spans" not in device
    assert device["zones_not_read"] == {"America": 1}
    s = coverage.summary(conn, "p")
    assert s is not None
    assert "America" in " ".join(i.plain for i in s.items)  # shown, never dropped
    assert _given(conn, "Asia/Kolkata") == "Asia/Kolkata"


def test_two_names_that_differ_beside_an_unreadable_value_still_changed_zone(
    tmp_path: Path,
) -> None:
    lv = Lava(leapp="ALEAPP")
    lv.add("Turbo_Battery", **{"Timestamp": "2024-03-01T00:00:00Z", "Timezone": NY})
    lv.add("get_battery_usage_v4", **{"Timestamp": "2024-03-05T00:00:00Z", "Timezone": CHI})
    lv.add("Turbo_Battery", **{"Timestamp": "2024-03-07T00:00:00Z", "Timezone": "America"})
    conn, device = _import(tmp_path, lv)
    assert _zone(conn) is None
    assert "zone_spans" in device
    assert device["zones_not_read"] == {"America": 1}
    from core.review.actions import ReviewError

    with pytest.raises(ReviewError):
        _given(conn, NY)


@pytest.mark.parametrize(("sms_at", "changed"), [("2024-01-20T12:00:00Z", False),
                                                  ("2024-07-20T12:00:00Z", True)])  # fmt: skip
def test_names_are_one_clock_only_at_every_record_of_the_phone(
    tmp_path: Path, sms_at: str, changed: bool
) -> None:
    # overseer on the #336 fix: America/Phoenix and America/Denver keep one offset in winter
    # only, so a phone with a summer record recorded two clocks
    lv = Lava(leapp="ALEAPP")
    lv.add("Turbo_Battery", **{"Timestamp": "2024-01-10T00:00:00Z", "Timezone": "America/Phoenix"})
    lv.add("get_battery_usage_v4", **{"Timestamp": "2024-01-15T00:00:00Z",
                                      "Timezone": "America/Denver"})  # fmt: skip
    lv.add("Turbo_Battery", **{"Timestamp": "2024-01-17T00:00:00Z", "Timezone": "America"})
    _sms(lv, sms_at)
    _conn, device = _import(tmp_path, lv)
    assert ("zone_spans" in device) is changed


def test_bug_reports_with_no_report_name_never_share_a_value(tmp_path: Path) -> None:
    # CodeRabbit on #388: a report with an empty Source File may not take another unnamed
    # report's recorded zone property
    lv = Lava(leapp="ALEAPP")
    _bugreport(lv, "", "none: the report records no usable time zone", "2024-03-05 15:00:00")
    lv.add("bugreport_device_facts", **{"Fact": "persist.sys.timezone", "Value": "Europe/Paris",
                                        "Origin": "getprop", "Source File": ""})  # fmt: skip
    lv.add("get_battery_usage_v4", **{"Timestamp": "2024-03-01T00:00:00Z", "Timezone": NY})
    conn, device = _import(tmp_path, lv)
    assert "Europe/Paris" not in [z["zone"] for z in device["zones_seen"]]
    assert _zone(conn) is None


def test_an_agreeing_log_counts_its_rows_and_dates_in_the_zone(tmp_path: Path) -> None:
    # CodeRabbit on #388: the coverage line states what the zone rests on
    lv = Lava(leapp="ALEAPP")
    _bugreport(lv, "r.zip", CHI, "2024-03-09 15:00:00")
    row = {"Timestamp": "2024-03-02T00:00:00Z", "Previous Timezone": CHI, "New Timezone": CHI}
    lv.add("samsung_wellbeing_timezone", **row)
    _conn, device = _import(tmp_path, lv)
    (z,) = device["zones_seen"]
    assert z["rows"] == 2
    assert z["first"] == "2024-03-02T00:00:00Z"
    assert "samsung_wellbeing_timezone" in z["tables"]


def test_a_blank_cell_in_the_samsung_log_beside_a_zone_table_is_no_change(tmp_path: Path) -> None:
    # v6 amendment 8: a blank cell is not another zone, so the row cuts no span
    lv = Lava(leapp="ALEAPP")
    lv.add("Turbo_Battery", **{"Timestamp": "2024-03-01T00:00:00Z", "Timezone": NY})
    row = {"Timestamp": "2024-03-02T00:00:00Z", "Previous Timezone": "", "New Timezone": NY}
    lv.add("samsung_wellbeing_timezone", **row)
    conn, device = _import(tmp_path, lv)
    assert _zone(conn) == NY
    assert device["zone_changes_logged"] is None
    assert "zone_spans" not in device


def test_a_blank_cell_beside_another_zone_in_the_samsung_log_still_cuts(tmp_path: Path) -> None:
    lv = Lava(leapp="ALEAPP")
    lv.add("Turbo_Battery", **{"Timestamp": "2024-03-01T00:00:00Z", "Timezone": NY})
    row = {"Timestamp": "2024-03-02T00:00:00Z", "Previous Timezone": "", "New Timezone": CHI}
    lv.add("samsung_wellbeing_timezone", **row)
    conn, device = _import(tmp_path, lv)
    assert _zone(conn) is None
    assert device["zone_changes_logged"]["count"] == 1


@pytest.mark.parametrize(
    "headers",
    [
        (("Timestamp", "datetime"), "New Timezone"),  # a column missing
        (("Timestamp", "datetime"), "Old Timezone", "New Timezone"),  # renamed
        (("Timestamp", "datetime"), "previous timezone", "New Timezone"),  # in lower case
    ],
)
def test_a_samsung_log_missing_a_column_is_not_read_not_blank(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, headers: tuple
) -> None:
    # review of #394: a missing column is not a blank cell; the table is listed as not read and
    # the phone gets no zone from it
    from eval.synthetic import leapp as synth

    monkeypatch.setitem(synth.HEADERS, "samsung_wellbeing_timezone", headers)
    lv = Lava(leapp="ALEAPP")
    lv.add("samsung_wellbeing_timezone", **{"Timestamp": "2024-03-02T00:00:00Z",
           "Old Timezone": CHI, "previous timezone": CHI, "New Timezone": NY})  # fmt: skip
    conn, device = _import(tmp_path, lv)
    assert _zone(conn) is None
    why = device["zone_tables_not_read"]["samsung_wellbeing_timezone"]
    assert "has no column Previous Timezone" in why


def test_a_samsung_log_with_a_renamed_column_beside_a_zone_table_is_not_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # review of #394: beside Turbo_Battery, a log whose "changed to" column is renamed is no
    # log of blank cells: it is listed as not read, and the phone gets no one zone from a
    # table it could not read
    from eval.synthetic import leapp as synth

    headers = (("Timestamp", "datetime"), "Previous Timezone", "Changed To")
    monkeypatch.setitem(synth.HEADERS, "samsung_wellbeing_timezone", headers)
    lv = Lava(leapp="ALEAPP")
    lv.add("Turbo_Battery", **{"Timestamp": "2024-03-01T00:00:00Z", "Timezone": NY})
    lv.add("samsung_wellbeing_timezone", **{"Timestamp": "2024-03-02T00:00:00Z",
           "Previous Timezone": NY, "Changed To": CHI})  # fmt: skip
    conn, device = _import(tmp_path, lv)
    assert _zone(conn) is None
    assert (
        "has no column New Timezone" in device["zone_tables_not_read"]["samsung_wellbeing_timezone"]
    )
