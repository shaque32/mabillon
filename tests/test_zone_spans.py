"""A phone that changed zone: core.zones.zone_spans, span_zone and zone_reader, and the LEAPP
import that records the spans (synthetic LAVA only)."""

from __future__ import annotations

import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from core.db import apply_schema
from core.ingest import coverage
from core.ingest.leapp import LeappImporter
from core.zones import no_spans_reason, span_zone, zone_reader, zone_spans
from eval.synthetic.leapp import Lava

NY, CHI, LA = "America/New_York", "America/Chicago", "America/Los_Angeles"


def _run(
    zone: str | None, first: str | None, last: str | None = None, table: str = "t"
) -> list[tuple[datetime | None, str | None]]:
    """Records of one table: one at first and one at last (the table name is not read)."""
    if first is None:
        return [(None, zone)]
    return [(_t(first), zone), (_t(last or first), zone)]


def _spans(*runs: list[tuple[datetime | None, str | None]]) -> list[dict[str, str]] | None:
    return zone_spans([p for r in runs for p in r])


def _t(s: str) -> datetime:
    return datetime.fromisoformat(s.replace("Z", "+00:00")).astimezone(UTC)


def test_two_zones_give_two_spans_and_the_change_stays_unknown() -> None:
    spans = _spans(
        _run(NY, "2024-03-01T00:00:00Z", "2024-03-02T00:00:00Z"),
        _run(CHI, "2024-03-03T00:00:00Z", "2024-03-04T00:00:00Z"),
    )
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
    spans = _spans(
        _run(NY, "2024-03-01T00:00:00Z", table="a"),
        _run(NY, "2024-03-02T00:00:00Z", table="b"),
        _run(LA, "2024-03-05T00:00:00Z", table="a"),
        _run(LA, "2024-03-06T00:00:00Z", table="b"),
    )
    assert [(s["zone"], s["from"][:10], s["to"][:10]) for s in spans] == [
        (NY, "2024-03-01", "2024-03-02"),
        (LA, "2024-03-05", "2024-03-06"),
    ]


def test_a_daylight_saving_change_is_no_zone_change() -> None:
    spans = _spans(_run(NY, "2024-03-09T12:00:00Z", "2024-03-11T12:00:00Z"))
    assert spans == [{"zone": NY, "from": "2024-03-09T12:00:00Z", "to": "2024-03-11T12:00:00Z"}]


def test_tables_that_disagree_at_one_instant_cut_the_timeline_there() -> None:
    spans = _spans(
        _run(NY, "2024-03-01T00:00:00Z", "2024-03-03T00:00:00Z", table="a"),
        _run(CHI, "2024-03-02T00:00:00Z", table="b"),
        _run(NY, "2024-03-02T00:00:00Z", table="c"),
    )
    # 03-01 and 03-03 are New York, 03-02 is both: nothing between them is known
    assert spans == [
        {"zone": NY, "from": "2024-03-01T00:00:00Z", "to": "2024-03-01T00:00:00Z"},
        {"zone": NY, "from": "2024-03-03T00:00:00Z", "to": "2024-03-03T00:00:00Z"},
    ]


def test_another_tables_zone_inside_a_run_cuts_it() -> None:
    # Table a says New York on 03-01 and 03-05 (one run); table b says Chicago on 03-03.
    spans = _spans(
        _run(NY, "2024-03-01T00:00:00Z", "2024-03-05T00:00:00Z", table="a"),
        _run(CHI, "2024-03-03T00:00:00Z", table="b"),
    )
    assert span_zone(spans, _t("2024-03-02T00:00:00Z")) is None
    assert span_zone(spans, _t("2024-03-03T00:00:00Z")) == CHI
    assert span_zone(spans, _t("2024-03-04T00:00:00Z")) is None


def test_a_dated_value_that_could_not_be_used_cuts_the_spans_beside_it() -> None:
    spans = _spans(
        _run(NY, "2024-03-01T00:00:00Z"),
        _run(None, "2024-03-02T00:00:00Z"),
        _run(NY, "2024-03-03T00:00:00Z"),
    )
    assert span_zone(spans, _t("2024-03-01T00:00:00Z")) == NY
    assert span_zone(spans, _t("2024-03-01T12:00:00Z")) is None
    assert span_zone(spans, _t("2024-03-02T12:00:00Z")) is None
    assert span_zone(spans, _t("2024-03-03T00:00:00Z")) == NY


def test_an_undated_value_that_could_not_be_used_gives_no_timeline() -> None:
    # It may be a zone at any moment, so no span can be trusted.
    assert _spans(_run(NY, "2024-03-01T00:00:00Z"), _run(None, None)) is None


def test_an_undated_name_also_dated_is_never_placed_in_time() -> None:
    spans = _spans(_run(NY, "2024-03-01T00:00:00Z", "2024-03-02T00:00:00Z"), _run(NY, None))
    assert spans == [{"zone": NY, "from": "2024-03-01T00:00:00Z", "to": "2024-03-02T00:00:00Z"}]
    assert _spans(_run(CHI, None)) is None


def test_an_undated_name_no_dated_record_names_gives_no_timeline() -> None:
    # Claude review on #336: an undated Chicago (iOS Last Bootstrap Timezone) may have been the
    # zone inside New York's span, so no span is trusted.
    assert _spans(_run(NY, "2024-03-01T00:00:00Z", "2024-03-10T00:00:00Z"), _run(CHI, None)) is None


def test_an_undated_name_of_one_of_several_dated_zones_gives_no_timeline() -> None:
    # Claude review on #336: an undated New York may come from inside Chicago's span
    runs = (
        _run(NY, "2024-03-01T00:00:00Z", "2024-03-03T00:00:00Z"),
        _run(CHI, "2024-03-05T00:00:00Z", "2024-03-08T00:00:00Z"),
        _run(NY, None),
    )
    assert _spans(*runs) is None
    pts = [p for r in runs for p in r]
    assert no_spans_reason(pts) == {"why": "undated_name", "names": [NY]}


def test_one_name_far_apart_is_not_joined() -> None:
    # a battery row at epoch 0 beside real 2024 rows (Claude review on #336), and two records
    # more than 31 days apart
    spans = _spans(_run(NY, "1970-01-01T00:00:00Z"), _run(NY, "2024-03-01T00:00:00Z"))
    assert span_zone(spans, _t("1999-01-01T00:00:00Z")) is None
    spans = _spans(_run(NY, "2024-01-01T00:00:00Z"), _run(NY, "2024-02-02T00:00:00Z"))
    assert span_zone(spans, _t("2024-01-15T00:00:00Z")) is None
    spans = _spans(_run(NY, "2024-01-01T00:00:00Z"), _run(NY, "2024-01-31T00:00:00Z"))
    assert span_zone(spans, _t("2024-01-15T00:00:00Z")) == NY


def test_a_stray_date_stretches_no_span_of_a_phone_that_changed_zone() -> None:
    """The duet on #407: rows dated 1970 and 2099 stand for their own instants only."""
    real = (
        _run(NY, "2024-03-01T00:00:00Z", "2024-03-05T00:00:00Z"),
        _run(CHI, "2024-03-06T00:00:00Z", "2024-03-10T00:00:00Z"),
    )
    strays = (_run(NY, "1970-01-01T00:00:00Z"), _run(CHI, "2099-01-01T00:00:00Z"))
    known, spans = _spans(*real), _spans(*real, *strays)
    assert [s for s in spans if s["from"] != s["to"]] == known
    assert [s["from"][:4] for s in spans if s["from"] == s["to"]] == ["1970", "2099"]
    for t in ("2020-06-05", "2024-02-29", "2024-03-11", "2024-04-05"):
        assert span_zone(spans, _t(f"{t}T12:00:00Z")) is None


def test_two_names_of_one_clock_keep_the_span_whole() -> None:
    kol, cal = "Asia/Kolkata", "Asia/Calcutta"
    spans = _spans(
        _run(kol, "2024-03-01T00:00:00Z"),
        _run(cal, "2024-03-02T00:00:00Z"),
        _run(kol, "2024-03-03T00:00:00Z"),
    )
    for t in ("01T00", "01T12", "02T00", "02T12", "03T00"):
        assert span_zone(spans, _t(f"2024-03-{t}:00:00Z")) in {kol, cal}


def test_every_record_is_a_point_not_only_a_runs_ends() -> None:
    # Claude review on #336: table a recorded New York on 03-01, 03-05 and 03-10; table b
    # Chicago on 03-03 and 03-07. New York on 03-05 must cut Chicago's records apart.
    pts = [(_t(f"2024-03-{d}T00:00:00Z"), NY) for d in ("01", "05", "10")]
    pts += [(_t(f"2024-03-{d}T00:00:00Z"), CHI) for d in ("03", "07")]
    spans = zone_spans(pts)
    assert span_zone(spans, _t("2024-03-05T00:00:00Z")) == NY
    for d in ("04", "06"):
        assert span_zone(spans, _t(f"2024-03-{d}T00:00:00Z")) is None


def test_names_of_one_clock_far_apart_are_not_joined() -> None:
    # a bad time next to a good one: no hour-by-hour walk over centuries (Claude review on #336)
    spans = _spans(
        _run("Asia/Kolkata", "1900-01-01T00:00:00Z"), _run("Asia/Calcutta", "2024-03-01T00:00:00Z")
    )
    assert span_zone(spans, _t("1990-01-01T00:00:00Z")) is None


def test_records_that_disagree_at_their_only_instant_give_no_span() -> None:
    assert _spans(_run(NY, "2024-03-01T00:00:00Z"), _run(CHI, "2024-03-01T00:00:00Z")) == []


def test_fractional_seconds_order_by_time_not_by_text() -> None:
    spans = _spans(_run(NY, "2024-03-01T00:00:00Z", "2024-03-01T00:00:00.500000Z"))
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
    tmp_path.mkdir(parents=True, exist_ok=True)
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


def _given_before(conn: sqlite3.Connection, dev: str, zone: str) -> None:
    """An expert's zone for the phone in the audit log, as a case made before set_device_zone
    refused a phone that changed zone holds it."""
    from core.review import audit_log
    from core.zones import GIVEN_ACTION

    payload = {"device_id": dev, "label": dev, "zone": zone}
    with conn:
        audit_log.append(conn, datetime.now(UTC), "expert:test", GIVEN_ACTION, payload)


def test_an_experts_one_zone_never_fills_a_travelling_phones_gaps(tmp_path: Path) -> None:
    from core.review import actions

    conn, _device = _import(tmp_path, _travelling_android())
    (dev,) = conn.execute("SELECT id FROM devices").fetchone()
    with pytest.raises(actions.ReviewError, match="more than one time zone"):
        actions.set_device_zone(conn, dev, LA, "expert:test")
    _given_before(conn, dev, LA)  # a zone a case made before this change holds
    at = zone_reader(conn)
    assert at(dev, _t("2024-03-04T00:00:00Z")) is None
    assert at(dev, _t("2024-03-02T00:00:00Z")) == NY


def test_a_phone_with_two_zones_and_no_span_is_read_in_none(tmp_path: Path) -> None:
    # Claude review on #336: [] spans must not let an expert's one zone fill every instant.
    from core.review import actions

    lv = Lava(leapp="ALEAPP")
    lv.add("get_battery_usage_v4", **{"Timestamp": "2024-03-01T12:00:00Z", "Timezone": NY})
    lv.add("Turbo_Battery", **{"Timestamp": "2024-03-01T12:00:00Z", "Timezone": CHI})
    conn, device = _import(tmp_path, lv)
    assert device["zone_spans"] == []
    (dev,) = conn.execute("SELECT id FROM devices").fetchone()
    with pytest.raises(actions.ReviewError, match="more than one time zone"):
        actions.set_device_zone(conn, dev, LA, "expert:test")
    _given_before(conn, dev, LA)
    assert zone_reader(conn)(dev, _t("2024-03-01T12:00:00Z")) is None
    s = coverage.summary(conn, "p")
    assert s is not None and "leapp_zone_spans" in {i.code for i in s.items}


def test_a_one_name_phone_with_a_clash_gets_no_spans(tmp_path: Path) -> None:
    lv = Lava(leapp="iLEAPP")
    for at, sec in (("2024-01-10T12:00:00Z", "-18000"), ("2024-01-11T12:00:00Z", "-21600")):
        lv.add("powerlogTimeZone", **{"Timestamp": at, "Time Zone Name": NY,
                                      "Seconds From GMT (as stored)": sec,
                                      "Time Offset (seconds)": "0"})  # fmt: skip
    _conn, device = _import(tmp_path, lv)
    assert "zone_spans" not in device


def test_an_experts_zone_is_read_for_a_one_name_phone_with_a_clash(tmp_path: Path) -> None:
    # Deliberate (Claude review on #336): a phone that recorded one zone name, beside a clash or
    # a value that could not be read, is not known to have changed zone. It gets no spans, its
    # problems are listed for the expert, and the zone the expert gives is read, as theirs.
    from core.review import actions

    lv = Lava(leapp="iLEAPP")
    for at, sec in (("2024-01-10T12:00:00Z", "-18000"), ("2024-01-11T12:00:00Z", "-21600")):
        lv.add("powerlogTimeZone", **{"Timestamp": at, "Time Zone Name": NY,
                                      "Seconds From GMT (as stored)": sec,
                                      "Time Offset (seconds)": "0"})  # fmt: skip
    conn, device = _import(tmp_path, lv)
    assert "zone_spans" not in device
    (dev,) = conn.execute("SELECT id FROM devices").fetchone()
    actions.set_device_zone(conn, dev, NY, "expert:test")
    assert zone_reader(conn)(dev, _t("2024-01-11T12:00:00Z")) == NY


def test_why_a_two_zone_phone_has_no_spans_is_kept(tmp_path: Path) -> None:
    lv = Lava(leapp="iLEAPP")
    for day, z in (("01", NY), ("02", NY), ("05", CHI), ("06", CHI)):
        row = {"Timestamp": f"2024-03-{day}T00:00:00Z", "Time Zone Name": z}
        lv.add("powerlogTimeZone", **row, **{"Time Offset (seconds)": "0"})
    lv.add("timezone_info", **{"Property": "Last Bootstrap Timezone",
                               "Property Value": "Europe/London"})  # fmt: skip
    conn, device = _import(tmp_path, lv)
    assert device["zone_spans"] == []
    assert device["zone_spans_none_because"] == {
        "why": "undated_name",
        "names": ["Europe/London"],
    }
    s = coverage.summary(conn, "p")
    assert s is not None
    text = "".join(t for i in s.items if i.code == "leapp_zone_spans" for t, _q in i.parts)
    assert "Europe/London" in text and "with no time" in text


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


def _crossing_phone(zones: tuple[str, ...]) -> Lava:
    """A phone with two calls on the evening of 2024-03-02: 02:15Z on 03-03 (9:15 p.m. in New
    York, 6:15 p.m. in Los Angeles) and 05:15Z (9:15 p.m. in Los Angeles). With two zones it
    is in New York until 14:00Z on 03-02 and in Los Angeles from 22:00Z, the claim's day."""
    lv = Lava(leapp="ALEAPP")
    for at in ("2024-03-03T02:15:00Z", "2024-03-03T05:15:00Z"):
        row = {"Call Date": at, "Partner": "+19195550111", "Duration in Secs": "60",
               "Phone Account Address": "+19195550100",
               "Raw Call Type (as stored)": "2"}  # fmt: skip
        lv.add("get_calllog", **row)
    times = ("2024-03-01T12:00:00Z", "2024-03-02T14:00:00Z", "2024-03-02T22:00:00Z",
             "2024-03-03T12:00:00Z")  # fmt: skip
    for at, z in zip(times, (zones[0], zones[0], zones[-1], zones[-1]), strict=True):
        lv.add("get_battery_usage_v4", **{"Timestamp": at, "Timezone": z})
    return lv


def test_a_claim_on_a_phone_that_crossed_zones_on_its_day_stays_untested(tmp_path: Path) -> None:
    # Overseer, 2026-12-24: until the readers take each record's own zone, one zone given for a
    # phone that moved would read the claim's "9:15 p.m." an hour or more off. Here New York
    # would take the 6:15 p.m. Los Angeles call and leave out the 9:15 p.m. one, so a time or
    # count check could pass or fail on the wrong record. The claim stays open and says why.
    from core.audit.assumption_filler import LocalAssumptionFiller, Reject
    from core.contracts import Claim, ClaimStatus, ClaimType
    from core.review import actions
    from core.zones import ZONE_CHANGED
    from tests.fake_model import FakeModel

    text = "On March 2, 2024, at about 9:15 p.m., the phone called +1 919-555-0111."
    claim = Claim(id="X", paragraph_id="para:none", text=text,
                  claim_type=ClaimType.COMMUNICATION, status=ClaimStatus.ACCEPTED)  # fmt: skip

    def window(conn: sqlite3.Connection, dev: str):  # noqa: ANN202
        f = LocalAssumptionFiller(
            FakeModel("{}"), conn, template="{claim} {paragraph} {templates} {channels}"
        )
        return f._stated(claim, "", [dev], "record_time", None)

    # one zone recorded: the window is that zone's 9:15 p.m. and holds the 02:15Z call
    conn, _ = _import(tmp_path / "kept", _crossing_phone((NY,)))
    (dev,) = conn.execute("SELECT id FROM devices").fetchone()
    w = window(conn, dev)
    assert w.start_utc <= _t("2024-03-03T02:15:00Z") <= w.end_utc
    assert not w.start_utc <= _t("2024-03-03T05:15:00Z") <= w.end_utc

    # the phone moved that day: no zone, none can be given, and one given before is not read
    conn, device = _import(tmp_path / "moved", _crossing_phone((NY, LA)))
    (dev,) = conn.execute("SELECT id FROM devices").fetchone()
    assert device["zone_spans"] and conn.execute("SELECT timezone FROM devices").fetchone() == (
        None,
    )
    with pytest.raises(actions.ReviewError, match="more than one time zone"):
        actions.set_device_zone(conn, dev, NY, "expert:test")
    _given_before(conn, dev, NY)
    from core.zones import device_zones, given_zones

    assert device_zones(conn)[dev] is None and dev not in given_zones(conn)
    with pytest.raises(Reject) as refused:
        window(conn, dev)
    assert str(refused.value) == ZONE_CHANGED


def _step_4(conn: sqlite3.Connection) -> str:
    """Who used each phone, on Set up and run: where a phone's time zone is said or given."""
    from core.casework.cloud import CloudChoice
    from ui.pages import Page
    from ui.setup_case import Setup
    from ui.setup_phones import step

    case = Setup((), (), {}, "", CloudChoice(False, ""), {})
    return step(Page("t", "test"), conn, case).body


def test_the_case_screen_offers_no_zone_for_a_phone_that_changed_zone(tmp_path: Path) -> None:
    conn, _ = _import(tmp_path / "moved", _crossing_phone((NY, LA)))
    html = _step_4(conn)
    assert "No time zone can be given. The phone recorded more than one time zone" in html
    assert "Its times: more than one time zone" in html
    assert "/device/zone" not in html and "name='zone" not in html
    conn, _ = _import(tmp_path / "none", Lava(leapp="ALEAPP"))
    html = _step_4(conn)
    assert "name='zone.dev:p'" in html and "Its times: no time zone recorded" in html


def test_a_zone_given_before_the_phone_showed_a_change_is_named_as_set_aside(
    tmp_path: Path,
) -> None:
    # Claude duet on #336 (ff8dc84): an examiner gives a zone to a phone that recorded none, then
    # removes the file and adds the same phone's output again, which now shows a change of zone.
    # The zone is not read, and the case screen and the report say whose zone was set aside.
    from core.casework.remove import delete_rows
    from core.report.html import _limitations, sources
    from core.review import actions
    from core.zones import device_zones, given_zones, set_aside_zones
    from ui.parts import day

    (tmp_path / "first").mkdir()
    (tmp_path / "again").mkdir()
    conn = _db()
    first = Lava(leapp="ALEAPP").write_zip(tmp_path / "first" / "p.zip")
    LeappImporter(source_id="p").import_source(first, conn)
    (dev,) = conn.execute("SELECT id FROM devices").fetchone()
    actions.set_device_zone(conn, dev, NY, "expert:jane")
    with conn:
        delete_rows(conn, "p")
    again = _crossing_phone((NY, LA)).write_zip(tmp_path / "again" / "p.zip")
    LeappImporter(source_id="p").import_source(again, conn)
    assert conn.execute("SELECT id FROM devices").fetchall() == [(dev,)]

    assert given_zones(conn) == {}
    assert device_zones(conn) == {dev: None}
    ((zone, by, at),) = set_aside_zones(conn).values()
    assert (zone, by) == (NY, "expert:jane")
    html = _step_4(conn)
    # who gave it reads as a name on the screen, and when on this computer's calendar; the report
    # below keeps both as they are stored
    assert f"The zone {NY} that jane gave on {day(at)} is set aside and not read." in html
    assert "/device/zone" not in html
    text = _limitations(conn, sources(conn))
    assert "A time zone the expert gave a phone was set aside." in text
    assert f"expert:jane said on {at} that" in text
    assert f"kept time in {NY}; Mabillon did not" in text
    assert "the phone recorded more than one time zone or a change of zone" in text
    assert "time zone is an expert statement" not in text


def test_a_claim_that_names_no_phone_is_asked_to_name_one(tmp_path: Path) -> None:
    # Claude duet note on #336: with several phones and one that changed zone, a claim that
    # names no phone is told to name it, since another phone may keep one zone.
    from core.audit.assumption_filler import LocalAssumptionFiller, Reject
    from core.zones import ZONE_CHANGED

    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    conn = _db()
    LeappImporter(source_id="a").import_source(
        _crossing_phone((NY, LA)).write_zip(tmp_path / "a" / "a.zip"), conn
    )
    LeappImporter(source_id="b").import_source(
        _crossing_phone((NY,)).write_zip(tmp_path / "b" / "b.zip"), conn
    )
    moved, kept = (d for (d,) in conn.execute("SELECT id FROM devices ORDER BY id"))
    filler = LocalAssumptionFiller(None, conn)
    with pytest.raises(Reject, match="name the phone"):
        filler._phone_zone([])
    with pytest.raises(Reject) as named:
        filler._phone_zone([moved])
    assert str(named.value) == ZONE_CHANGED
    assert filler._phone_zone([kept]) == NY


def test_the_timeline_knows_a_phone_that_changed_zone(tmp_path: Path) -> None:
    # Fidelity thread on #336: such a phone states zones, so the timeline must not say it
    # states none (core.timeline.check.changed_zone_note).
    from core.timeline.records import CaseRecords

    conn, _ = _import(tmp_path / "moved", _crossing_phone((NY, LA)))
    (phone,) = CaseRecords(conn).phones.values()
    assert (phone.tz, phone.changed_zone) == (None, True)
    conn, _ = _import(tmp_path / "none", Lava(leapp="ALEAPP"))
    (phone,) = CaseRecords(conn).phones.values()
    assert (phone.tz, phone.changed_zone) == (None, False)


@pytest.mark.parametrize("names", [(NY,), ()])
def test_a_phone_that_only_logged_a_change_is_said_to_have_changed_zone(
    tmp_path: Path, names: tuple[str, ...]
) -> None:
    # Fidelity thread on #336: a logged change with one zone name, or none, also gives spans,
    # so the timeline note must not say the phone recorded more than one zone alone.
    from core.report.fmt import q
    from core.timeline.check import changed_zone_note
    from core.timeline.records import CaseRecords

    lv = Lava(leapp="iLEAPP")
    for z in names:
        lv.add("get_biomeDevTimeZone", **{"SEGB Timestamp": "2024-03-01T00:00:00Z", "Timezone": z})
    lv.add("diagnosticLogdEvents", **{"Timestamp (UTC)": "2024-03-03T00:00:00Z",
                                      "Event": "Time zone changed"})  # fmt: skip
    conn, device = _import(tmp_path, lv)
    assert "zone_spans" in device and len(device["zones_seen"]) == len(names)
    (phone,) = CaseRecords(conn).phones.values()
    assert (phone.tz, phone.changed_zone) == (None, True)
    note = changed_zone_note((phone.label,), q)
    assert "recorded more than one time zone or a change of zone, so its times" in note
    assert "their" in changed_zone_note(("a", "b"), q)
