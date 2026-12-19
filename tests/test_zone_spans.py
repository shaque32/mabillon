"""A phone that changed zone: core.zones.zone_spans, span_zone and zone_reader, and the LEAPP
import that records the spans (synthetic LAVA only)."""

from __future__ import annotations

import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from core.db import apply_schema
from core.ingest import coverage
from core.ingest.leapp import LeappImporter
from core.zones import span_zone, zone_reader, zone_spans
from eval.synthetic.leapp import Lava

NY, CHI, LA = "America/New_York", "America/Chicago", "America/Los_Angeles"


def _run(zone: str | None, first: str | None, last: str | None = None, table: str = "t") -> dict:
    return {"table": table, "zone": zone, "first": first, "last": last or first, "rows": 1}


def _t(s: str) -> datetime:
    return datetime.fromisoformat(s.replace("Z", "+00:00")).astimezone(UTC)


def test_two_zones_give_two_spans_and_the_change_stays_unknown() -> None:
    spans = zone_spans(
        [_run(NY, "2024-03-01T00:00:00Z", "2024-03-02T00:00:00Z"),
         _run(CHI, "2024-03-03T00:00:00Z", "2024-03-04T00:00:00Z")]
    )  # fmt: skip
    assert spans == [
        {"zone": NY, "from": "2024-03-01T00:00:00Z", "to": "2024-03-02T00:00:00Z"},
        {"zone": CHI, "from": "2024-03-03T00:00:00Z", "to": "2024-03-04T00:00:00Z"},
    ]
    assert span_zone(spans, _t("2024-03-01T12:00:00Z")) == NY
    assert span_zone(spans, _t("2024-03-02T12:00:00Z")) is None  # changed somewhere in here
    assert span_zone(spans, _t("2024-02-28T00:00:00Z")) is None  # before the first record
    assert span_zone(spans, _t("2024-03-05T00:00:00Z")) is None  # after the last
    assert span_zone(spans, _t("2024-03-04T00:00:00Z")) == CHI  # ends included


def test_records_of_two_tables_join_into_one_timeline() -> None:
    spans = zone_spans(
        [_run(NY, "2024-03-01T00:00:00Z", table="a"), _run(NY, "2024-03-02T00:00:00Z", table="b"),
         _run(LA, "2024-03-05T00:00:00Z", table="a"), _run(LA, "2024-03-06T00:00:00Z", table="b")]
    )  # fmt: skip
    assert [(s["zone"], s["from"][:10], s["to"][:10]) for s in spans] == [
        (NY, "2024-03-01", "2024-03-02"),
        (LA, "2024-03-05", "2024-03-06"),
    ]


def test_a_daylight_saving_change_is_no_zone_change() -> None:
    spans = zone_spans([_run(NY, "2024-03-09T12:00:00Z", "2024-03-11T12:00:00Z")])
    assert spans == [{"zone": NY, "from": "2024-03-09T12:00:00Z", "to": "2024-03-11T12:00:00Z"}]


def test_tables_that_disagree_at_one_instant_cut_the_timeline_there() -> None:
    spans = zone_spans(
        [_run(NY, "2024-03-01T00:00:00Z", "2024-03-03T00:00:00Z", table="a"),
         _run(CHI, "2024-03-02T00:00:00Z", table="b"), _run(NY, "2024-03-02T00:00:00Z", table="c")]
    )  # fmt: skip
    # 03-01 and 03-03 are New York, 03-02 is both: nothing between them is known
    assert spans == [
        {"zone": NY, "from": "2024-03-01T00:00:00Z", "to": "2024-03-01T00:00:00Z"},
        {"zone": NY, "from": "2024-03-03T00:00:00Z", "to": "2024-03-03T00:00:00Z"},
    ]


def test_another_tables_zone_inside_a_run_cuts_it() -> None:
    # Table a says New York on 03-01 and 03-05 (one run); table b says Chicago on 03-03.
    spans = zone_spans(
        [_run(NY, "2024-03-01T00:00:00Z", "2024-03-05T00:00:00Z", table="a"),
         _run(CHI, "2024-03-03T00:00:00Z", table="b")]
    )  # fmt: skip
    assert span_zone(spans, _t("2024-03-02T00:00:00Z")) is None
    assert span_zone(spans, _t("2024-03-03T00:00:00Z")) == CHI
    assert span_zone(spans, _t("2024-03-04T00:00:00Z")) is None


def test_a_dated_value_that_could_not_be_used_cuts_the_spans_beside_it() -> None:
    spans = zone_spans(
        [_run(NY, "2024-03-01T00:00:00Z"), _run(None, "2024-03-02T00:00:00Z"),
         _run(NY, "2024-03-03T00:00:00Z")]
    )  # fmt: skip
    assert span_zone(spans, _t("2024-03-01T00:00:00Z")) == NY
    assert span_zone(spans, _t("2024-03-01T12:00:00Z")) is None
    assert span_zone(spans, _t("2024-03-02T12:00:00Z")) is None
    assert span_zone(spans, _t("2024-03-03T00:00:00Z")) == NY


def test_an_undated_value_that_could_not_be_used_gives_no_timeline() -> None:
    # It may be a zone at any moment, so no span can be trusted.
    assert zone_spans([_run(NY, "2024-03-01T00:00:00Z"), _run(None, None)]) is None


def test_undated_names_are_never_placed_in_time() -> None:
    spans = zone_spans([_run(NY, "2024-03-01T00:00:00Z", "2024-03-02T00:00:00Z"), _run(CHI, None)])
    assert spans == [{"zone": NY, "from": "2024-03-01T00:00:00Z", "to": "2024-03-02T00:00:00Z"}]
    assert zone_spans([_run(CHI, None)]) is None


def test_two_names_of_one_clock_keep_the_span_whole() -> None:
    kol, cal = "Asia/Kolkata", "Asia/Calcutta"
    spans = zone_spans(
        [_run(kol, "2024-03-01T00:00:00Z"), _run(cal, "2024-03-02T00:00:00Z"),
         _run(kol, "2024-03-03T00:00:00Z")]
    )  # fmt: skip
    for t in ("01T00", "01T12", "02T00", "02T12", "03T00"):
        assert span_zone(spans, _t(f"2024-03-{t}:00:00Z")) in {kol, cal}


def test_fractional_seconds_order_by_time_not_by_text() -> None:
    spans = zone_spans([_run(NY, "2024-03-01T00:00:00Z", "2024-03-01T00:00:00.500000Z")])
    assert span_zone(spans, _t("2024-03-01T00:00:00.250000Z")) == NY


# ---------------------------------------------------------------- the import and the reader


def _db() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    conn.execute("PRAGMA foreign_keys = ON")
    apply_schema(conn)
    return conn


def _travelling_android() -> Lava:
    """New York 03-01 to 03-03, Chicago 03-05 to 03-08, by two tables."""
    lv = Lava(leapp="ALEAPP")
    for day, z, key in (
        ("01", NY, "get_battery_usage_v4"),
        ("02", NY, "Turbo_Battery"),
        ("03", NY, "get_battery_usage_v4"),
        ("05", CHI, "Turbo_Battery"),
        ("06", CHI, "get_battery_usage_v4"),
        ("08", CHI, "get_battery_usage_v4"),
    ):
        lv.add(key, **{"Timestamp": f"2024-03-{day}T12:00:00Z", "Timezone": z})  # fmt: skip
    return lv


def _import(tmp_path: Path, lv: Lava) -> tuple[sqlite3.Connection, dict[str, Any]]:
    conn = _db()
    LeappImporter(source_id="p").import_source(lv.write_zip(tmp_path / "p.zip"), conn)
    return conn, coverage.load(conn, "p").payload["leapp"]["device"]


def test_a_travelling_phone_gets_spans_and_no_one_zone(tmp_path: Path) -> None:
    conn, device = _import(tmp_path, _travelling_android())
    assert conn.execute("SELECT timezone FROM devices").fetchall() == [(None,)]
    assert device["zone_spans"] == [
        {"zone": NY, "from": "2024-03-01T12:00:00Z", "to": "2024-03-03T12:00:00Z"},
        {"zone": CHI, "from": "2024-03-05T12:00:00Z", "to": "2024-03-08T12:00:00Z"},
    ]
    s = coverage.summary(conn, "p")
    assert s is not None
    codes = {i.code for i in s.items}
    assert {"leapp_timezones_differ", "leapp_zone_spans"} <= codes
    text = "".join(t for i in s.items if i.code == "leapp_zone_spans" for t, _q in i.parts)
    assert f"{NY} from 2024-03-01T12:00:00Z to 2024-03-03T12:00:00Z" in text


def test_the_reader_gives_the_zone_of_the_span_and_none_between(tmp_path: Path) -> None:
    conn, _device = _import(tmp_path, _travelling_android())
    (dev,) = conn.execute("SELECT id FROM devices").fetchone()
    at = zone_reader(conn)
    assert at(dev, _t("2024-03-02T00:00:00Z")) == NY
    assert at(dev, _t("2024-03-04T00:00:00Z")) is None
    assert at(dev, _t("2024-03-07T00:00:00Z")) == CHI
    assert at(dev, _t("2024-03-09T00:00:00Z")) is None


def test_an_experts_one_zone_never_fills_a_travelling_phones_gaps(tmp_path: Path) -> None:
    from core.review import actions

    conn, _device = _import(tmp_path, _travelling_android())
    (dev,) = conn.execute("SELECT id FROM devices").fetchone()
    actions.set_device_zone(conn, dev, LA, "expert:test")
    at = zone_reader(conn)
    assert at(dev, _t("2024-03-04T00:00:00Z")) is None
    assert at(dev, _t("2024-03-02T00:00:00Z")) == NY


def test_a_one_zone_phone_reads_its_zone_at_every_instant(tmp_path: Path) -> None:
    lv = Lava(leapp="ALEAPP")
    lv.add("get_battery_usage_v4", **{"Timestamp": "2024-03-01T12:00:00Z", "Timezone": NY})
    conn, device = _import(tmp_path, lv)
    assert "zone_spans" not in device
    (dev,) = conn.execute("SELECT id FROM devices").fetchone()
    assert zone_reader(conn)(dev, _t("1999-01-01T00:00:00Z")) == NY


def test_a_phone_with_no_zone_reads_the_experts(tmp_path: Path) -> None:
    from core.review import actions

    conn, _device = _import(tmp_path, Lava(leapp="ALEAPP"))
    (dev,) = conn.execute("SELECT id FROM devices").fetchone()
    assert zone_reader(conn)(dev, _t("2024-03-01T00:00:00Z")) is None
    actions.set_device_zone(conn, dev, LA, "expert:test")
    assert zone_reader(conn)(dev, _t("2024-03-01T00:00:00Z")) == LA
