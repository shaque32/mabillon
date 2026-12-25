"""One examiner's activity added up the way people work (ui/visits.py): visits and not page loads,
the time of each day, decisions, and who worked on the case. Every trail here is written by hand
into the log of an empty case, on a clock that moves only when a test moves it."""

from __future__ import annotations

import csv
import io
import time
from collections.abc import Iterator
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pytest

from core.db import connect
from core.review import activity, audit_log
from ui import log_steps, records, visits
from ui import parts as k

YOU = "expert:Pat Examiner"
DANA = "expert:Dana Reyes"
START = datetime(2026, 12, 28, 15, 0, tzinfo=UTC)
SCHEMA = Path(__file__).resolve().parents[1] / "core/schema.sql"


class Log:
    """The audit log of a case with nothing in it, written a step at a time."""

    def __init__(self, path: Path) -> None:
        self.conn = connect(path)
        self.conn.executescript(SCHEMA.read_text(encoding="utf-8"))
        self.now = START

    def step(self, action: str, wait: float = 0, who: str = YOU, **payload: object) -> None:
        with self.conn:
            audit_log.append(self.conn, self.now, who, action, payload)
        self.now += timedelta(seconds=wait)

    def open(
        self, page: str, wait: float = 0, who: str = YOU, session: str = "s1", **payload: object
    ) -> None:
        """A page opened, and how long until the next step."""
        self.step("view", wait, who, page=page, session=session, **payload)

    def claim(self, cid: str, wait: float = 0, who: str = YOU, **payload: object) -> None:
        self.open("/claim", wait, who, id=cid, **payload)

    def record(self, evidence: str, cid: str, wait: float = 0, **payload: object) -> None:
        self.open("/evidence", wait, id=evidence, claim_id=cid, **payload)

    def decide(self, cid: str, wait: float = 0, who: str = YOU) -> None:
        self.step("evidence.decide", wait, who, claim_id=cid, status="accepted")

    def trail(self) -> list[activity.Step]:
        return activity.steps(self.conn)

    def work(self, who: str = YOU) -> visits.Work:
        return visits.work(self.trail(), who)


@pytest.fixture
def log(tmp_path) -> Iterator[Log]:
    made = Log(tmp_path / "case.db")
    yield made
    made.conn.close()


@pytest.fixture
def new_york(monkeypatch) -> Iterator[None]:
    """This computer's clock set to New York, five hours behind UTC in December."""
    if not hasattr(time, "tzset"):
        pytest.skip("this system's time zone cannot be set for one test")
    with monkeypatch.context() as zone:
        zone.setenv("TZ", "America/New_York")
        time.tzset()
        yield
    time.tzset()


def test_a_claim_a_decision_reloads_is_the_same_visit(log):
    log.claim("C05", 40)
    log.decide("C05")
    log.claim("C05", 30)  # the page the form returns to
    log.decide("C05")
    log.claim("C05", 20)
    log.open("/claims", 5)
    log.open("/activity")
    w = log.work()
    on = w.claims["C05"]
    assert on.visits == [START.astimezone()]
    assert (on.seconds, on.timed, len(on.decisions)) == (90, 3, 2)
    assert activity.by_claim(log.trail())["C05"].opened == 3  # as the report counts it
    assert (w.views, w.decisions, w.opened) == (4, 2, {"C05"})
    assert (w.seconds, w.elsewhere) == (95, 5)


@pytest.mark.parametrize("between", ["/claims", "/timeline", "C06"])
def test_another_page_between_makes_another_visit(log, between):
    log.claim("C05", 10)
    log.claim("C06", 10) if between == "C06" else log.open(between, 10)
    log.claim("C05", 10)
    log.open("/claims")
    assert len(log.work().claims["C05"].visits) == 2


def test_a_records_own_page_is_part_of_the_visit_and_starts_none(log):
    log.record("ev:9", "C09", 5)  # opened by its address, or from another claim
    log.claim("C05", 10)
    log.record("ev:1", "C05", 25)
    log.claim("C05", 10)
    log.open("/claims")
    w = log.work()
    assert len(w.claims["C05"].visits) == 1 and w.claims["C05"].seconds == 45
    assert list(w.claims["C05"].records) == ["ev:1"]
    # the claim whose record was opened alone was never opened, and its time is still its own
    assert w.claims["C09"].visits == [] and w.claims["C09"].seconds == 5
    assert w.opened == {"C05"} and w.days[0].claims == {"C05"}


def test_two_windows_each_keep_their_visit(log):
    log.claim("C05", 10)
    log.claim("C06", 10, session="s2")
    log.claim("C05", 10)  # back in the first window, which never left C05
    log.claim("C06", 10, session="s2")
    w = log.work()
    assert [len(w.claims[c].visits) for c in ("C05", "C06")] == [1, 1]
    # the next page opened is in the other window, so nobody knows when these pages closed
    assert (w.untimed, w.timed, w.seconds, w.sessions) == (4, 0, 0, 2)


def test_another_person_at_the_same_screen_ends_the_visit(log):
    log.claim("C05", 10)
    log.claim("C05", 20, who=DANA)  # she entered her name on the same screen
    log.claim("C05", 40)
    log.open("/claims")
    mine, hers = log.work(), log.work(DANA)
    assert (len(mine.claims["C05"].visits), len(hers.claims["C05"].visits)) == (2, 1)
    assert (mine.seconds, hers.seconds) == (50, 20)


def test_a_long_stretch_and_a_page_with_no_end_are_kept_apart_from_the_time(log):
    log.claim("C05", 40)
    log.claim("C06", 45 * 60)
    log.open("/timeline", 31 * 60)
    log.claim("C05", 30 * 60)  # the longest stretch that counts
    log.claim("C06", 7)  # the last page of its screen
    log.open("/claims", session="s2")
    w = log.work()
    assert w.seconds == 40 + 30 * 60 and w.timed == 2
    assert [(s.seconds, s.page, s.claim_id) for s in w.away] == [
        (45 * 60, "/claim", "C06"),
        (31 * 60, "/timeline", None),
    ]
    assert w.untimed == 2 and w.claims["C06"].untimed == 1
    assert [s.seconds for s in w.claims["C06"].away] == [45 * 60]
    assert w.claims["C06"].timed == 0  # so its row says why, and not "0 s"


def test_the_activity_page_now_on_screen_is_not_work_done(log):
    log.open("/activity")  # logged before it is drawn
    assert log.work().views == 0 and log.work().days == [] and log.work().untimed == 0
    log.claim("C05", 10)
    log.open("/activity", 60)
    log.open("/activity")
    w = log.work()
    # the first two times it was opened are over: they are pages like any other
    assert (w.views, w.untimed, w.elsewhere) == (3, 0, 60)


def test_the_total_is_the_sum_of_the_csvs_times(log):
    log.claim("C05", 12.4)
    log.claim("C06", 2000)  # may include time away
    log.claim("C05", 7, who=DANA)
    log.open("/claims", 33)
    log.claim("C06")
    rows = csv.DictReader(io.StringIO(activity.csv_text(log.trail())))
    counted = [
        int(r["seconds_on_page"])
        for r in rows
        if r["examiner"] == "Pat Examiner" and r["seconds_on_page"] and not r["note"]
    ]
    assert counted == [12, 33] and round(log.work().seconds) == sum(counted)


def test_the_csv_still_lists_page_loads_as_it_always_did(log):
    """Examiners hand this file over: how this page counts never reaches it."""
    log.claim("C05", 40, listed=["ev:1", "ev:2"])
    log.decide("C05")
    log.claim("C05", 45 * 60)
    log.open("/claims", who=activity.UNNAMED)
    head, *lines = activity.csv_text(log.trail()).splitlines()
    assert head == (
        "seq,at_utc,examiner,action,page,id,claim_id,evidence_id,record_id,source_id,locator,"
        "evidence_listed,seconds_on_page,note,session,entry_hash"
    )
    entries = [h for (h,) in log.conn.execute("SELECT hash FROM audit_log ORDER BY seq")]
    assert lines == [
        f"1,2026-12-28T15:00:00Z,Pat Examiner,view,/claim,C05,C05,,,,,2,40,,s1,{entries[0]}",
        f"2,2026-12-28T15:00:40Z,Pat Examiner,evidence.decide,,,C05,,,,,,,,,{entries[1]}",
        "3,2026-12-28T15:00:40Z,Pat Examiner,view,/claim,C05,C05,,,,,0,2700,"
        f"may include time away,s1,{entries[2]}",
        "4,2026-12-28T15:45:40Z,(no name entered),view,/claims,,,,,,,0,,"
        f'"time on page not recorded (last step, or the screen was closed)",s1,{entries[3]}',
    ]


def test_a_step_goes_to_its_day_on_this_computers_clock(log, new_york):
    log.now = datetime(2026, 12, 29, 4, 59, tzinfo=UTC)  # 11:59 PM on December 28
    log.claim("C05", 60)
    log.decide("C05")
    log.claim("C05", 30)  # after midnight
    log.claim("C06", 10)
    log.open("/claims")
    w = log.work()
    assert [(d.date, d.claims, d.seconds, d.decisions) for d in w.days] == [
        (date(2026, 12, 29), {"C05", "C06"}, 40, 1),
        (date(2026, 12, 28), {"C05"}, 60, 0),
    ]
    assert w.first == datetime(2026, 12, 29, 4, 59, tzinfo=UTC) and w.first.hour == 23
    assert w.claims["C05"].days == {date(2026, 12, 28), date(2026, 12, 29)}
    assert visits.local("0001-01-01T00:00:00Z") is None  # no calendar holds the day before it


def test_a_day_with_no_page_opened_and_nothing_decided_is_no_day(log):
    log.step("import.file", file="affidavit.pdf")
    log.step("claim.add", claim_id="C05")
    w = log.work()
    assert w.days == [] and w.decisions == 0
    assert [s.action for s in w.claims["C05"].other] == ["claim.add"]


@pytest.mark.parametrize(
    ("action", "payload", "counts"),
    [
        ("evidence.decide", {}, True),
        ("verdict.confirm", {}, True),
        ("verdict.override", {}, True),
        ("testability.accept", {"via": "screen"}, True),
        # the audit that uses an accepted check logs it again, in the examiner's name
        ("testability.accept", {}, False),
        ("testability.reject", {}, True),
        ("testability.confirm", {}, True),
        ("identity.decide", {}, True),
        ("identity.link", {}, True),
        ("claim.add", {}, False),
        ("claim.status", {}, False),
        ("verdict.carry", {}, False),
        ("flag.add", {}, False),
        ("report.activity", {}, False),
    ],
)
def test_what_counts_as_a_decision(log, action, payload, counts):
    log.step(action, claim_id="C05", **payload)
    w = log.work()
    assert w.decisions == counts and len(w.claims["C05"].decisions) == counts
    assert len(w.claims["C05"].other) == (not counts)


def test_a_decision_about_no_claim_counts_in_the_whole_only(log):
    log.open("/identities", 20)
    log.step("identity.decide", link_id="id:1")
    log.open("/identities")
    w = log.work()
    assert (w.decisions, w.claims, w.days[0].decisions) == (1, {}, 1)


def test_the_records_a_claim_listed_are_counted_once(log):
    log.claim("C05", 5, listed=["ev:1", "ev:2"])
    log.claim("C05", 5, listed=["ev:2", "ev:3"], listed_left_out=4)
    log.open("/claims")
    on = log.work().claims["C05"]
    assert on.listed == {"ev:1", "ev:2", "ev:3"} and on.listed_capped


def test_everyone_who_worked_on_the_case_in_order(log):
    log.step("claim.add", who="expert:Command Line", claim_id="C05")
    log.open("/", 5, who=activity.UNNAMED)
    log.claim("C05", 5, who=DANA)
    log.claim("C06", 5, who=DANA)
    log.open("/activity")  # you, for the first time, reading this
    assert list(visits.people(log.trail()).items()) == [
        ("expert:Command Line", 0),
        (activity.UNNAMED, 1),
        (DANA, 2),
        (YOU, 0),
    ]


def test_a_time_that_cannot_be_read_is_on_no_day(log):
    log.claim("C05", 5)
    log.open("/claims")
    first, last = log.trail()[-2:]
    broken = replace(first, at_utc="not a time")
    w = visits.work([broken, last], YOU)
    assert w.views == 2 and w.claims["C05"].visits == []
    assert visits.local("not a time") is None


@pytest.mark.parametrize(
    ("total", "parts"),
    [
        (0, []),
        (59.8, [29.9, 29.9]),
        (95.4, [31.8, 31.8, 31.8]),
        (3599.4, [1800.1, 1799.3]),
        (3600, [1799, 1801]),
        (8000, [20, 3990, 3990]),  # in minutes from an hour on, and one part is under one
        (7259.9, [7200, 59.9]),
    ],
)
def test_the_parts_of_a_time_add_up_to_what_the_total_says(total, parts):
    split = visits.shares(total, parts)
    unit = 60 if round(total) >= 3600 else 1
    assert all(u == unit for _, u in split)
    assert sum(n for n, _ in split) == (round(total) // unit if parts else 0)
    for (n, u), part in zip(split, parts, strict=True):
        assert abs(n * u - part) < u  # each is its own time, rounded


class _Windows(datetime):
    """A time as Windows treats it: no time before 1970 has a place on the computer's clock."""

    def astimezone(self, tz=None):  # noqa: ANN001, ANN201 - datetime's own signature
        if tz is None and self.year < 1970:
            raise OSError(22, "Invalid argument")
        return super().astimezone(tz)


def test_a_time_this_computer_has_no_place_for_is_printed_as_stored(monkeypatch) -> None:
    raw, old = "0001-01-01T00:00:00Z", _Windows(1, 1, 1, tzinfo=UTC)
    assert records.here(old) is None and records.here(START) == START
    assert k.clock(old) == k.day(old) == "0001-01-01 00:00:00+00:00"
    monkeypatch.setattr(log_steps, "parse_utc", lambda _text: old)
    monkeypatch.setattr(k, "parse_utc", lambda _text: old)
    monkeypatch.setattr(visits, "datetime", _Windows)
    assert log_steps.moment(raw) is None and visits.local(raw) is None
    assert k.clock(raw) == k.day(raw) == raw
