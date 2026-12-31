"""Which time zone a phone's times are read in: the finds of the 2026-12-30 bug hunt (I6, I18, I32,
I40, P6, W28) and the overseer's rulings on them. Synthetic case01 and made-up phones; no model."""

from __future__ import annotations

import html
import json
import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from core import zones
from core.audit import zone_hold
from core.contracts import CheckOutcome, TimeWindow
from core.db import apply_schema
from core.ingest import coverage
from core.ingest.axiom import AxiomImporter
from core.ingest.leapp import LeappImporter
from core.ingest.ufdr import UfdrImporter
from core.report.fmt import q
from core.report.html import render_report
from core.review import actions, audit_log
from core.timeline.check import TimelineRow, timeline, zone_note
from core.timeline.gaps import find_gaps
from core.timeline.records import CaseRecords
from core.timeline.settings import Settings
from core.timeline.stated import read_document
from eval.synthetic import axiom, ufdr
from eval.synthetic.leapp import Lava
from tests.test_zone_hold import (  # noqa: F401 - case01 is a fixture
    EXAMINER,
    MINUTE,
    NY,
    PHONES,
    Fake,
    _asm,
    _day,
    _flips,
    _held,
    case01,
)

DAY, MIN = timedelta(days=1), timedelta(minutes=1)
AT = datetime(2024, 3, 5, 17, tzinfo=UTC)
UNREAD = "(UTC-05:00) Indiana (East)"  # names no zone of the list, and "East" is no place


def _new() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    conn.execute("PRAGMA foreign_keys = ON")
    apply_schema(conn)
    return conn


def _leapp(tmp_path: Path, times: list[datetime]) -> tuple[sqlite3.Connection, str]:
    """An Android phone that recorded New York at these times."""
    lv = Lava(leapp="ALEAPP")
    for t in times:
        lv.add("get_battery_usage_v4", **{"Timestamp": f"{t:%Y-%m-%dT%H:%M:%SZ}", "Timezone": NY})
    conn = _new()
    LeappImporter(source_id="p").import_source(lv.write_zip(tmp_path / "p.zip"), conn)
    ((did, tz),) = conn.execute("SELECT id, timezone FROM devices").fetchall()
    assert tz == NY  # one zone, no change of zone
    return conn, did


def _window(start: datetime, end: datetime) -> TimeWindow:
    return TimeWindow(start_utc=start, end_utc=end, tz=NY, raw="then")


# ---------------------------------------------------------------- I6: covered


def _waits(conn: sqlite3.Connection, w: TimeWindow) -> bool:
    return _held(zone_hold.ZoneHold.build(conn).check(Fake(_flips), _asm(w), conn))


def test_a_date_between_two_zone_records_months_apart_waits(tmp_path):
    """The find: a record in February and one in August stood for every day between them."""
    conn, _ = _leapp(
        tmp_path, [datetime(2024, 2, 1, 12, tzinfo=UTC), datetime(2024, 8, 1, 12, tzinfo=UTC)]
    )
    assert _waits(conn, _day(2024, 5, 10))


@pytest.mark.parametrize(
    ("before", "after", "waits"),
    [(DAY, DAY, False), (DAY + MIN, MIN, True), (MIN, DAY + MIN, True)],
)
def test_a_zone_record_reaches_exactly_one_day(tmp_path, before, after, waits):
    end = AT + MIN
    conn, _ = _leapp(tmp_path, [AT - before, end + after])
    assert _waits(conn, _window(AT, end)) is waits


@pytest.mark.parametrize(
    ("gap", "waits"),
    [(DAY, False), (timedelta(hours=25), False), (timedelta(hours=25, minutes=1), True)],
)
def test_a_long_window_waits_when_more_than_a_day_inside_it_has_no_record(tmp_path, gap, waits):
    """25 hours: the longest a calendar day is, the night the clocks go back."""
    conn, _ = _leapp(tmp_path, [AT, AT + gap, AT + gap + DAY])
    assert _waits(conn, _window(AT, AT + gap + DAY)) is waits


def test_a_record_dated_before_2000_stands_for_no_day(tmp_path):
    """A clock not set yet: 1970 to 2024 is not the time the phone was in New York."""
    conn, _ = _leapp(tmp_path, [datetime(1970, 1, 1, 0, 5, tzinfo=UTC), AT + 3 * DAY])
    assert _waits(conn, _day(2024, 3, 5))
    device = coverage.load(conn, "p").payload["leapp"]["device"]
    assert all(a >= "2000" for a, _ in device["zone_stretches"])


def test_a_stray_zone_date_covers_no_year_beside_the_real_ones(tmp_path):
    """The duet on #407: one row dated 1970 let June 2020 pass unheld, one dated 2099 April 2024."""
    days = [datetime(2024, 3, n, 12, tzinfo=UTC) for n in range(1, 11)]
    strays = [datetime(1970, 1, 1, tzinfo=UTC), datetime(2099, 1, 1, tzinfo=UTC)]
    for n, odd in enumerate((strays[:1], strays[1:], strays)):
        (tmp_path / str(n)).mkdir()
        conn, _ = _leapp(tmp_path / str(n), [*days, *odd])
        assert _waits(conn, _day(2020, 6, 5)) and _waits(conn, _day(2024, 4, 5))
        assert not _waits(conn, _day(2024, 3, 5))


def test_a_phone_answered_no_or_unknown_is_never_covered(tmp_path):
    conn, did = _leapp(tmp_path, [AT + n * DAY / 4 for n in range(-40, 40)])
    assert not _waits(conn, _day(2024, 3, 5))
    for answer in (zone_hold.OTHER, zone_hold.UNKNOWN):
        actions.answer_zone_question(conn, did, answer, EXAMINER)
        hold = zone_hold.ZoneHold.build(conn)
        r = hold.check(Fake(_flips), _asm(_day(2024, 3, 5)), conn)
        assert r.outcome is CheckOutcome.INCONCLUSIVE and zone_hold.NOT_USED_MARK in r.detail


def test_an_older_import_waits_rather_than_decides(tmp_path):
    """Before leapp 0.4.7 an import kept each zone's first and last record only: a day between
    them waits, one at a record it kept does not."""
    conn, _ = _leapp(tmp_path, [AT + n * DAY / 4 for n in range(-40, 40)])
    assert not _waits(conn, _day(2024, 3, 5))
    p = coverage.load(conn, "p").payload
    del p["leapp"]["device"]["zone_stretches"]
    conn.execute("UPDATE source_coverage SET payload_json = ?", (json.dumps(p),))
    assert _waits(conn, _day(2024, 3, 5))
    first = AT - 10 * DAY
    assert _waits(conn, _window(first + MIN, first + 2 * MIN))  # nothing known a day after it
    assert not _waits(conn, _window(first, first))


def test_the_coverage_line_says_what_the_phone_s_zone_records_do_not_reach(tmp_path):
    conn, _ = _leapp(tmp_path, [AT, AT + DAY])
    (line,) = [i.plain for i in coverage.summary(conn, "p").items if i.code == "leapp_timezone"]
    assert "Where it has no zone record within a day of a claim's dates" in line


# ---------------------------------------------------------------- W28: the claim writes its zone


@pytest.mark.parametrize(
    ("claim", "waits"),
    [
        ("At 2:31 a.m. on March 5, 2026 EST, PETROV sent the message.", False),
        ("At 2:31 a.m. on March 5, 2026 (EST), PETROV sent the message.", False),
        ("At 2:31 a.m. on March 5, 2026, PETROV sent the message.", True),
        ("At 2:31 a.m. on March 5, 2026, PETROV wrote. REYES answered at 9:05 a.m. EST.", True),
    ],
)
def test_a_claim_that_writes_its_zone_never_waits_where_the_copied_words_leave_it_out(
    case01,  # noqa: F811
    claim,
    waits,  # noqa: F811
):
    case01.execute("UPDATE claims SET text = ? WHERE id = 'C10'", (claim,))
    hold = zone_hold.ZoneHold.build(case01)
    assert _held(hold.check(Fake(_flips), _asm(MINUTE), case01)) is waits


@pytest.mark.parametrize(
    ("claim", "waits"),
    [
        ("On March 5, 2026, at 2:31 a.m., PETROV wrote. REYES wrote at 2:31 a.m. EDT.", True),
        ("At 2:31 a.m. EST PETROV wrote. On March 5, 2026, at 2:31 a.m., REYES wrote.", True),
        ("On March 5, 2026, at 2:31 a.m. EST, PETROV wrote. REYES wrote at 2:31 a.m. EST.", False),
    ],
)
def test_a_zone_beside_the_same_words_elsewhere_is_not_this_time_s_zone(
    case01,  # noqa: F811
    claim,
    waits,
):
    """The model copied "2:31 a.m.", and the claim writes that twice."""
    case01.execute("UPDATE claims SET text = ? WHERE id = 'C10'", (claim,))
    hold = zone_hold.ZoneHold.build(case01)
    short = MINUTE.model_copy(update={"raw": "2:31 a.m."})
    assert _held(hold.check(Fake(_flips), _asm(short), case01)) is waits


# ---------------------------------------------------------------- I18: a file that states two zones


def _ufdr(tmp_path: Path, *stated: str) -> sqlite3.Connection:
    meta = [("DeviceInfoSelectedDeviceName", "Phone"), *(("DeviceInfoTimeZone", z) for z in stated)]
    account = ufdr.model("UserAccount", ufdr.field("Source", "Signal"), ufdr.field("Name", "Me"))
    xml = ufdr.report_xml({"UserAccount": [account]}, meta)
    conn = _new()
    UfdrImporter(source_id="p").import_source(ufdr.write_package(tmp_path / "p.ufdr", xml), conn)
    return conn


def _axiom(tmp_path: Path, *stated: str) -> sqlite3.Connection:
    info = [[("Time Zone", z)] for z in stated]
    sms = [[("Message", "hi"), ("Partner", "+12025550122")]]
    f = tmp_path / "p.xml"
    f.write_text(
        axiom.report_xml([("Android Device Information", info), ("Android SMS", sms)]),
        encoding="utf-8",
    )
    conn = _new()
    AxiomImporter(source_id="p").import_source(f, conn)
    return conn


@pytest.mark.parametrize("made", [_ufdr, _axiom])
def test_a_file_that_states_two_zones_sets_neither_and_shows_both(tmp_path, made):
    for n, two in enumerate((("America/Los_Angeles", NY), (NY, "America/Los_Angeles"))):
        (tmp_path / str(n)).mkdir()
        conn = made(tmp_path / str(n), *two)
        assert conn.execute("SELECT timezone FROM devices").fetchone() == (None,)
        s = coverage.summary(conn, "p")
        (line,) = [i.plain for i in s.attention if i.code == "zones_stated_differ"]
        assert f"more than one time zone for the phone: {', '.join(two)}. No one zone" in line
        assert zone_hold.asked(conn) == []  # "the file states one time zone" would be untrue
        ((did, spans),) = zones.recorded_spans(conn).items()
        assert spans == []
        with pytest.raises(actions.ReviewError, match="no zone can be given"):
            actions.set_device_zone(conn, did, NY, EXAMINER)


@pytest.mark.parametrize("made", [_ufdr, _axiom])
def test_one_zone_stated_twice_or_in_two_ways_is_one(tmp_path, made):
    conn = made(tmp_path, NY, NY, "(UTC-05:00)  New_York  (America)")
    assert conn.execute("SELECT timezone FROM devices").fetchone() == (NY,)
    assert zones.recorded_spans(conn) == {}
    assert not [i for i in coverage.summary(conn, "p").items if i.code == "zones_stated_differ"]


@pytest.mark.parametrize("made", [_ufdr, _axiom])
@pytest.mark.parametrize(
    ("two", "one"),
    [
        (("UTC", "Etc/UTC"), True),
        (("Asia/Calcutta", "Asia/Kolkata"), True),
        (("US/Eastern", NY), True),
        ((NY, "America/Detroit"), True),  # one clock at every date a record can have
        ((NY, "America/Indiana/Indianapolis"), False),  # one clock now, two before 2006
        (("America/Denver", "America/Phoenix"), False),
    ],
)
def test_two_names_of_one_clock_are_one_zone(tmp_path, made, two, one):
    conn = made(tmp_path, *two)
    assert conn.execute("SELECT timezone FROM devices").fetchone() == (two[0] if one else None,)
    assert (zones.recorded_spans(conn) == {}) is one


# ---------------------------------------------------------------- I32: zone words nobody reads


@pytest.fixture
def unread(case01):  # noqa: ANN001, ANN201, F811
    with case01:
        case01.execute("UPDATE devices SET timezone = ? WHERE id = 'dev:item1'", (UNREAD,))
    return case01


def test_zone_words_nobody_reads_are_an_item_to_review_and_counted(unread):
    s = coverage.summary(unread, "item1")
    (line,) = [i.plain for i in s.attention if i.code == "zone_not_read"]
    assert f'"{UNREAD}", which Mabillon does not read' in line
    assert f". {len(s.attention)} item" in s.headline and "Nothing needs review" not in s.headline
    assert not [i for i in coverage.summary(unread, "item2").items if i.code == "zone_not_read"]


def test_the_examiner_gives_the_zone_and_the_report_keeps_the_file_s_words(unread):
    assert zones.device_zones(unread)["dev:item1"] == UNREAD  # quoted in a refusal, never read
    actions.set_device_zone(unread, "dev:item1", "America/Indiana/Indianapolis", EXAMINER)
    assert zones.device_zones(unread)["dev:item1"] == "America/Indiana/Indianapolis"
    assert zones.zone_reader(unread)("dev:item1", AT) == "America/Indiana/Indianapolis"
    ((entry,),) = unread.execute(
        "SELECT payload_json FROM audit_log WHERE action = 'device.timezone'"
    ).fetchall()
    assert json.loads(entry)["file_says"] == UNREAD
    with pytest.raises(actions.ReviewError, match="it is kept"):
        actions.set_device_zone(unread, "dev:item2", "America/Chicago", EXAMINER)


def test_once_the_zone_is_given_nothing_says_it_is_still_to_be_set(unread):
    """The report said "not tested until the phone's zone is set" beside the zone given."""
    from tests.test_zone_hold import _audit

    before = len(coverage.summary(unread, "item1").attention)
    actions.set_device_zone(unread, "dev:item1", "America/Indiana/Indianapolis", EXAMINER)
    assert len(coverage.summary(unread, "item1").attention) == before - 1
    _audit(unread)
    page = render_report(unread)
    assert "until the phone's zone is set" not in html.unescape(page)
    actions.set_device_zone(unread, "dev:item1", "", EXAMINER)  # taken back: it is to be set again
    assert len(coverage.summary(unread, "item1").attention) == before


@pytest.mark.parametrize("text", ["America", "US/", "../zone", "Etc"])
def test_a_text_that_names_a_folder_of_the_zone_list_names_no_zone(case01, text):  # noqa: F811
    """ZoneInfo("America") raises IsADirectoryError, which stopped the audit."""
    assert zones.zone_info(text) is None and zones.stated_zone(text) is None
    with case01:
        case01.execute("UPDATE devices SET timezone = ?", (text,))
    assert zone_hold.asked(case01) == []
    data = CaseRecords(case01)
    assert {p.zone_state for p in data.phones.values()} == {"unread"}
    _rows(case01, data)
    coverage.summaries(case01)


# ---------------------------------------------------------------- P6: a zone given for another file


def _given(conn: sqlite3.Connection, at: datetime, **more: str) -> None:
    payload = {"device_id": "dev:item1", "label": "x", "zone": "America/Denver", **more}
    with conn:
        audit_log.append(conn, at, EXAMINER, zones.GIVEN_ACTION, payload)


def test_a_zone_given_for_a_file_that_was_removed_is_not_read_for_the_next(case01):  # noqa: F811
    with case01:
        case01.execute("UPDATE devices SET timezone = NULL WHERE id = 'dev:item1'")
    (sha,) = case01.execute("SELECT sha256 FROM sources WHERE id = 'item1'").fetchone()
    now = datetime.now(UTC)
    for at, more, read in (
        (now - 900 * DAY, {}, False),  # an entry from before entries named a file
        (now + MIN, {}, True),
        (now + 2 * MIN, {zones.FILE_KEY: "2" * 64}, False),
        (now + 3 * MIN, {zones.FILE_KEY: sha}, True),
    ):
        with case01:
            case01.execute("DROP TRIGGER IF EXISTS audit_log_no_delete")
            case01.execute("DELETE FROM audit_log WHERE action = ?", (zones.GIVEN_ACTION,))
        _given(case01, at, **more)
        assert ("dev:item1" in zones.given_zones(case01)) is read, more
        assert (zones.device_zones(case01)["dev:item1"] == "America/Denver") is read


def test_a_zone_the_examiner_gives_names_its_file(case01):  # noqa: F811
    with case01:
        case01.execute("UPDATE devices SET timezone = NULL WHERE id = 'dev:item1'")
    actions.set_device_zone(case01, "dev:item1", NY, EXAMINER)
    (sha,) = case01.execute("SELECT sha256 FROM sources WHERE id = 'item1'").fetchone()
    ((entry,),) = case01.execute(
        "SELECT payload_json FROM audit_log WHERE action = 'device.timezone'"
    ).fetchall()
    assert json.loads(entry)[zones.FILE_KEY] == sha


# ---------------------------------------------------------------- I40: the Timeline


def _rows(conn: sqlite3.Connection, data: CaseRecords | None = None) -> list[TimelineRow]:
    return timeline(data or CaseRecords(conn), read_document(conn), Settings())


def _notes(conn: sqlite3.Connection) -> dict[str, int]:
    """How many of the Timeline's rows have each note about a phone's zone."""
    out: dict[str, int] = {}
    for row in _rows(conn):
        for state, _labels in row.zone_states:
            out[state] = out.get(state, 0) + 1
    return out


def test_a_phone_answered_no_is_not_compared_and_keeps_its_times(case01):  # noqa: F811
    before = {r.stated.id: r for r in _rows(case01)}
    first = CaseRecords(case01)
    assert any(c.record.source_id == "item1" for r in before.values() for c in r.nearby)
    actions.answer_zone_question(case01, PHONES[0], zone_hold.OTHER, EXAMINER)
    actions.answer_zone_question(case01, PHONES[1], zone_hold.KEPT, EXAMINER)
    data = CaseRecords(case01)
    rows = _rows(case01, data)
    seen = [c for r in rows for c in (*r.nearby, *(x for lk in r.links for x in lk.shown))]
    mine = [c for c in seen if c.record.source_id == "item1" and c.record.ts_utc]
    assert mine and all(c.status == "no_zone" and c.delta_s is None for c in mine)
    assert _notes(case01) == {"denied": len(rows)}
    # its records are still shown on the clock every other page shows them on
    assert data.by_id[mine[0].record.id].when() == first.by_id[mine[0].record.id].when()
    stated = [r.stated for r in rows]
    gaps = find_gaps(data, stated, Settings())
    assert not [g for g in gaps if g.series.source_id == "item1" and g.stated]


@pytest.mark.parametrize("other", [0, 1, 2])
def test_a_count_of_records_never_speaks_for_a_phone_not_compared(case01, other):  # noqa: F811
    """ "The phones hold 0 records within 5 min of it" was printed of phones nobody searched."""
    for n, phone in enumerate(PHONES):
        answer = zone_hold.OTHER if n < other else zone_hold.KEPT
        actions.answer_zone_question(case01, phone, answer, EXAMINER)
    moments = [r for r in _rows(case01) if r.status == "not_tied" and r.stated.kind == "moment"]
    said = [r.summary for r in moments if r.stated.zone is None]
    want = {0: "The phones hold ", 1: "The phones compared hold ", 2: None}[other]
    assert said and all((want or " hold ") in x for x in said) is bool(want)


def test_the_report_says_whose_quiet_stretches_are_not_matched_to_the_document(case01):  # noqa: F811
    line = "so its quiet stretches are not matched to dates in the document."
    assert line not in render_report(case01)
    actions.answer_zone_question(case01, PHONES[0], zone_hold.OTHER, EXAMINER)
    actions.answer_zone_question(case01, PHONES[1], zone_hold.KEPT, EXAMINER)
    page = render_report(case01)
    assert page.count(line) == 1 and "by the examiner's answer, " + line in html.unescape(page)


def test_a_zone_only_the_file_states_is_said_beside_each_comparison(case01):  # noqa: F811
    assert _notes(case01).get("open")
    for phone in PHONES:
        actions.answer_zone_question(case01, phone, zone_hold.KEPT, EXAMINER)
    assert _notes(case01) == {}


def test_the_note_on_a_phone_s_zone_agrees_with_how_many_phones_it_names():
    one, two = ("A",), ("A", "B")
    assert zone_note("open", one, q).startswith('Only the file of <span class="q">A</span> states')
    assert (
        "files of A, B state their time zones, and nobody has confirmed the phones kept them"
        in (zone_note("open", two, str))
    )
    assert zone_note("denied", one, str) == (
        "The answer about A was that the phone was in another time zone than its file states, so"
        " its records are not compared here."
    )
    assert "A, B state their time zone in words Mabillon does not read" in zone_note(
        "unread", two, str
    )


def test_the_report_says_the_file_s_words_beside_the_zone_given(unread, tmp_path):
    from tests.test_zone_hold import _audit

    actions.set_device_zone(unread, "dev:item1", "America/Indiana/Indianapolis", EXAMINER)
    _audit(unread)
    page = render_report(unread)
    want = f'states its time zone as <span class="q">{UNREAD}</span>, which Mabillon does not read;'
    assert want in page and "records no time zone;" not in page
