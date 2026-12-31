"""How a claim writes its time: open and vague words ("before March 12", "at midnight", "shortly
after 9 p.m."), ranges written plainly, and "never" (finds W17, W18, W27, W29 and W30 of the
2026-12-30 bug hunt; core/audit/loose_time.py). Every record and name is invented; the model is
scripted."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from core.audit import loose_time, zone_hold
from core.audit.assumption_filler import (
    LocalAssumptionFiller,
    date_mentions,
    months_stated,
    stated_windows,
)
from core.audit.assumptions import TemplateAssumptionBuilder
from core.audit.checks import nearest, run_checks
from core.audit.checks._common import CaseData
from core.contracts import CheckOutcome, ClaimType, TimeWindow
from tests.fake_model import FakeModel
from tests.test_about_a_day import CALL, MESSAGE, QUOTE, _call, _message, build
from tests.test_affidavit_wording import claim, proposal
from tests.test_call_tally import NUM, REYES, THEM_V

PASS, FAIL, OPEN = CheckOutcome.PASS, CheckOutcome.FAIL, CheckOutcome.INCONCLUSIVE
NY = "America/New_York"


def _filled(conn, text, lead, window, change, kind=ClaimType.COMMUNICATION):
    item = proposal(
        window={"as_written": lead, "start": window[0], "end": window[1], "zone": "phone"},
        **change,
    ).model_dump()
    f = LocalAssumptionFiller(FakeModel(json.dumps({"assumptions": [item]})), conn,
                              template="{claim} {paragraph} {templates} {channels}")  # fmt: skip
    return TemplateAssumptionBuilder(f).build(claim(text, kind)), [d.reason for d in f.drops]


def _time(lead: str, at: str, window: tuple[str, str], copied: str = ""):
    """The time check on the one message, sent at this New York time, for a claim that opens with
    `lead`; the model copied `copied` of it (all of it when empty)."""
    conn = build([])
    sent = datetime.fromisoformat(at).replace(tzinfo=ZoneInfo(NY)).astimezone(UTC)
    _message(conn, "msg:1", f"{sent:%Y-%m-%dT%H:%M:%SZ}")
    text = f'{lead}, Marcus Reyes wrote to Owner on Viber: "{QUOTE}".'
    made, why = _filled(conn, text, copied or lead, window, MESSAGE)
    (row,) = [a for a in made if a.template_id == "record_time"] or [None]
    assert row is not None, why
    (got,) = [r for r in run_checks(row, conn) if r.check_name == "time"]
    return got, made


def _window(raw: str, start: str, end: str) -> TimeWindow:
    z = ZoneInfo(NY)
    a, b = (datetime.fromisoformat(x).replace(tzinfo=z).astimezone(UTC) for x in (start, end))
    return TimeWindow(start_utc=a, end_utc=b - timedelta(microseconds=1), tz=NY, raw=raw)


# ---------------------------------------------------------------- W17: "before", "after"


@pytest.mark.parametrize(
    ("lead", "at", "guess", "outcome"),
    [
        # the model's guess of the end the words do not give never decides
        ("Before June 2, 2026", "2025-12-20T10:00", ("2026-01-01T00:00", "2026-06-02T00:00"), PASS),
        ("Prior to June 2, 2026", "2026-05-30T10:00", ("2026-06-01T00:00", "2026-06-02T00:00"), PASS),  # noqa: E501
        ("After June 2, 2026", "2026-06-25T10:00", ("2026-06-03T00:00", "2026-06-10T00:00"), PASS),
        ("On or after June 2, 2026", "2026-06-25T10:00", ("2026-06-02T00:00", "2026-06-10T00:00"), PASS),  # noqa: E501
        # the end the words do give still decides
        ("Before June 2, 2026", "2026-06-02T10:00", ("2026-01-01T00:00", "2026-06-02T00:00"), FAIL),
        ("After June 2, 2026", "2026-06-02T10:00", ("2026-06-03T00:00", "2026-07-03T00:00"), FAIL),
        ("On or after June 2, 2026", "2026-06-02T10:00", ("2026-06-02T00:00", "2026-07-02T00:00"), PASS),  # noqa: E501
        ("On or after June 2, 2026", "2026-06-01T10:00", ("2026-06-02T00:00", "2026-07-02T00:00"), FAIL),  # noqa: E501
    ],
)  # fmt: skip
def test_an_open_date_has_no_other_end(lead, at, guess, outcome):
    got, _ = _time(lead, at, guess)
    assert got.outcome is outcome, got.detail


@pytest.mark.parametrize(
    ("lead", "at", "guess", "outcome"),
    [
        ("On June 2, 2026, after 9 p.m.", "2026-06-02T23:40", ("2026-06-02T21:00", "2026-06-02T22:00"), PASS),  # noqa: E501
        ("On June 2, 2026, after 9 p.m.", "2026-06-03T00:30", ("2026-06-02T21:00", "2026-06-03T00:00"), OPEN),  # noqa: E501
        ("On June 2, 2026, after 9 p.m.", "2026-06-03T15:00", ("2026-06-02T21:00", "2026-06-03T00:00"), FAIL),  # noqa: E501
        ("On June 2, 2026, after 9 p.m.", "2026-06-02T20:30", ("2026-06-02T21:00", "2026-06-03T00:00"), FAIL),  # noqa: E501
        ("After 9 p.m. on June 2, 2026", "2026-06-05T15:00", ("2026-06-02T21:00", "2026-06-03T00:00"), OPEN),  # noqa: E501
        ("On June 2, 2026, before 9 a.m.", "2026-06-02T00:10", ("2026-06-02T08:00", "2026-06-02T09:00"), PASS),  # noqa: E501
        ("On June 2, 2026, before 9 a.m.", "2026-06-01T22:00", ("2026-06-02T08:00", "2026-06-02T09:00"), FAIL),  # noqa: E501
        ("Before 9 a.m. on June 2, 2026", "2026-06-01T22:00", ("2026-06-02T08:00", "2026-06-02T09:00"), OPEN),  # noqa: E501
        ("Before 9 a.m. on June 2, 2026", "2026-06-02T11:00", ("2026-06-02T08:00", "2026-06-02T09:00"), FAIL),  # noqa: E501
    ],
)  # fmt: skip
def test_an_open_time_runs_to_its_days_edge_and_never_contradicts_past_it(lead, at, guess, outcome):
    got, _ = _time(lead, at, guess)
    assert got.outcome is outcome, got.detail


def test_neither_check_of_a_call_fails_where_the_words_leave_room():
    conn = build([])
    _call(conn, "call:1", "2026-06-03T01:16:00Z")
    text = f"On June 2, 2026, Item 1 received a call from {NUM}."
    made, why = _filled(
        conn, text, "On June 2, 2026", ("2026-06-02T00:00", "2026-06-03T00:00"), CALL
    )
    assert [a.template_id for a in made] == ["record_time", "caller"], why
    vague = _window("On June 2, 2026, shortly after 9 p.m.", "2026-06-02T21:00", "2026-06-02T21:15")
    exact = vague.model_copy(update={"raw": "Between 9 and 9:15 p.m. on June 2, 2026"})
    for w, want in ((vague, {OPEN}), (exact, {OPEN, FAIL})):
        rows = [zone_hold.with_window(a, w) for a in made]
        assert {r.outcome for a in rows for r in run_checks(a, conn)} <= want


# ---------------------------------------------------------------- W18: vague times


M = ("2026-06-02T00:00", "2026-06-02T00:01")
NINE = ("2026-06-02T21:00", "2026-06-02T21:15")
SMALL = ("2026-06-02T01:30", "2026-06-02T01:31")


@pytest.mark.parametrize(
    ("lead", "at", "guess", "outcome"),
    [
        ("At midnight on June 2, 2026", "2026-06-02T00:00:20", M, PASS),
        ("At midnight on June 2, 2026", "2026-06-03T00:00:20", M, OPEN),
        ("On June 2, 2026, at midnight", "2026-06-02T23:59:50", M, OPEN),
        ("On June 2, 2026, at midnight", "2026-06-01T23:59:50", M, OPEN),
        ("On June 2, 2026, at around midnight", "2026-06-02T23:52:00", M, OPEN),
        ("At midnight on June 2, 2026", "2026-06-02T15:00:00", M, FAIL),
        ("At midnight on June 2, 2026", "2026-06-04T00:00:20", M, FAIL),
        ("At midnight on June 2, 2026", "2026-06-01T00:00:20", M, FAIL),
        ("On June 2, 2026, shortly after 9 p.m.", "2026-06-02T21:10:00", NINE, PASS),
        ("On June 2, 2026, shortly after 9 p.m.", "2026-06-02T21:16:00", NINE, OPEN),
        ("Just after 9 p.m. on June 2, 2026", "2026-06-02T21:40:00", NINE, OPEN),
        ("On June 2, 2026, shortly after 9 p.m.", "2026-06-02T23:30:00", NINE, FAIL),
        ("On June 2, 2026, shortly after 9 p.m.", "2026-06-02T19:30:00", NINE, FAIL),
        ("On the night of June 2, 2026, at 1:30 a.m.", "2026-06-02T01:30:20", SMALL, PASS),
        ("On the night of June 2, 2026, at 1:30 a.m.", "2026-06-03T01:30:20", SMALL, OPEN),
        ("On the night of June 2, 2026, at 1:30 a.m.", "2026-06-04T01:30:20", SMALL, FAIL),
        ("On June 2, 2026, at 1:30 a.m.", "2026-06-03T01:30:20", SMALL, FAIL),
    ],
)  # fmt: skip
def test_a_vague_time_never_contradicts_a_record_near_it(lead, at, guess, outcome):
    got, _ = _time(lead, at, guess)
    assert got.outcome is outcome, got.detail
    if outcome is OPEN:
        assert "leave room for the time of msg:1, so it does not contradict the claim" in got.detail
        assert got.record_ids == ("msg:1",)


D2, D3 = "2026-06-02T04:00:10Z", "2026-06-03T04:00:10Z"  # the midnights June 2 starts and ends at


def _count(value: int, *at: str, raw: str = "At midnight on June 2, 2026"):
    """The count check on messages at these UTC times, for a claim of this many."""
    conn = build([])
    for i, ts in enumerate(at, 1):
        _message(conn, f"msg:p:{i}", ts, f"message {i}")
    text = f"On June 2, 2026, Item 1 holds {value} Viber messages between Marcus Reyes and Owner."
    made, why = _filled(
        conn, text, "On June 2, 2026", ("2026-06-02T00:00", "2026-06-03T00:00"),
        MESSAGE | {"quoted_text": "", "phones": ["Item 1"], "template_id": "message_count",
                   "count": {"value": value}},
        ClaimType.COUNT,
    )  # fmt: skip
    (row,) = [a for a in made if a.template_id == "message_count"] or [None]
    assert row is not None, why
    row = zone_hold.with_window(row, _window(raw, *M))
    (got,) = [r for r in run_checks(row, conn) if r.check_name == "count"]
    return got, [row], conn


@pytest.mark.parametrize(
    ("value", "at", "raw", "outcome"),
    [
        # both midnights of June 2 are the claim's, so neither count alone settles it
        (1, (D2, D2, D3), "At midnight on June 2, 2026", OPEN),
        (1, (D2, D3, D3), "At midnight on June 2, 2026", OPEN),
        (1, (D2, D3, D3), "From 12 to 12:01 a.m. on June 2, 2026", PASS),
        (1, (D2, D2, D3), "From 12 to 12:01 a.m. on June 2, 2026", FAIL),
        (1, (D2, D2, D3, D3), "At midnight on June 2, 2026", FAIL),
        (1, (D2, D3), "At midnight on June 2, 2026", PASS),
    ],
)  # fmt: skip
def test_a_count_at_a_vague_time_is_open_where_another_reading_gives_another(
    value, at, raw, outcome
):  # noqa: E501
    got, _, _ = _count(value, *at, raw=raw)
    assert got.outcome is outcome, got.detail
    said = "can mean another time, and read so this check gives another result, so it does not"
    assert (said in got.detail) == (outcome is OPEN)


def test_the_claims_own_words_count_where_the_model_copied_less():
    got, made = _time(
        "On the night of June 2, 2026, at 1:30 a.m.", "2026-06-03T01:30:20", SMALL,
        copied="June 2, 2026, at 1:30 a.m.",
    )  # fmt: skip
    assert got.outcome is OPEN
    row = next(a for a in made if a.template_id == "record_time")
    assert row.params.window.raw.endswith("(On the night of June 2, 2026)")


@pytest.mark.parametrize(
    "words",
    [
        "On June 2, 2026",
        "At 9:07 p.m. on June 2, 2026",
        "Between 9 and 11 p.m. on June 2, 2026",
        "After 9 p.m. and before 11 p.m. on June 2, 2026",
        "From June 2, 2026 through June 5, 2026",
        "Ten minutes after 9 p.m. on June 2, 2026",
        "Two days after June 2, 2026",
        "On the night of June 2, 2026, at 9:30 p.m.",
        "before June 2, 2026: from the extraction's first dated record (May 1, 2026)",
        # one day in two years is two dates
        "From June 2, 2025 until June 2, 2026",
        "Since June 2, 2025, until June 2, 2026",
        # the second day has no month of its own
        "Beginning on June 2 through 5, 2026",
        "Starting on June 2-5, 2026",
        "Since June 2 to 5, 2026",
        "Commencing on June 2nd and 3rd, 2026",
        "Beginning June 2, 2026 through the 5th",
    ],
)
def test_words_that_leave_no_room(words):
    assert loose_time.read(words) is None


@pytest.mark.parametrize(
    ("words", "kind"),
    [
        ("After Monday, June 2, 2026 (June 2)", "after"),  # one date written twice
        ("After June 2, 2026, 5 messages", "after"),
        ("Since June 2 and 5 calls later", "after"),
        ("Before June 2, 2026 and at 5 Main Street", "before"),
    ],
)
def test_a_number_after_a_date_is_not_always_a_second_day(words, kind):
    got = loose_time.read(words)
    assert got is not None and got.kind == kind


@pytest.mark.parametrize(
    ("lead", "at", "guess"),
    [
        ("From June 2, 2025 until June 2, 2026", "2025-01-10T10:00", ("2025-06-02T00:00", "2026-06-03T00:00")),  # noqa: E501
        ("From June 2, 2025 until June 2, 2026", "2026-06-20T10:00", ("2025-06-02T00:00", "2026-06-03T00:00")),  # noqa: E501
        ("From June 2 through 5, 2026", "2026-06-20T10:00", ("2026-06-02T00:00", "2026-06-06T00:00")),  # noqa: E501
    ],
)  # fmt: skip
def test_a_record_outside_a_range_with_both_ends_still_contradicts(lead, at, guess):
    got, _ = _time(lead, at, guess)
    assert got.outcome is FAIL, got.detail


@pytest.mark.parametrize(
    ("lead", "guess", "unread"),
    [
        # "until June 2" for a message may hold that day, and this range leaves it out
        ("From June 2, 2025 until June 2, 2026", ("2025-06-02T00:00", "2026-06-02T00:00"), "until"),
        ("Since June 2, 2025 until June 2, 2026", ("2025-06-02T00:00", "2026-06-03T00:00"), "Since"),  # noqa: E501
        ("Beginning on June 2 through 5, 2026", ("2026-06-02T00:00", "2026-06-06T00:00"), "Beginning"),  # noqa: E501
    ],
)  # fmt: skip
def test_a_range_with_both_ends_in_words_no_check_reads_decides_nothing(lead, guess, unread):
    """Every word of a claim is read by a check, or code does not decide it (`whole_claim.py`)."""
    text = f'{lead}, Marcus Reyes wrote to Owner on Viber: "{QUOTE}".'
    conn = build([])
    _message(conn, "msg:1", "2026-06-20T14:00:00Z")
    made, why = _filled(conn, text, lead, guess, MESSAGE)
    assert not [a for a in made if a.template_id == "record_time"]
    assert any("no check read these words" in x and f'"{unread}"' in x for x in why), why


def test_words_added_to_the_range_hide_no_zone_the_claim_writes():
    """The model copied less than the claim says, so the filler adds "(On the night of ...)"; the
    claim's own EDT still stands right after the words the model copied."""
    lead = "On the night of June 2, 2026, at 1:30 a.m."
    raw = "June 2, 2026, at 1:30 a.m. (On the night of June 2, 2026)"
    text = f'{lead} EDT, Marcus Reyes wrote to Owner on Viber: "{QUOTE}".'
    assert zone_hold._written_zone(raw, text)
    assert zone_hold._written_zone(f"{raw} (on or about June 2, 2026)", text)
    assert not zone_hold._written_zone(raw, text.replace(" EDT", ""))
    # words of the claim that stand in brackets there are still looked for as they are
    assert not zone_hold._written_zone("June 2, 2026, at 1:30 a.m. (about)", "at 1:30 a.m. EDT")


# ---------------------------------------------------------------- W27: "never", and time zones


def test_never_is_run_to_the_phones_own_records_so_no_zone_moves_it():
    first, last = datetime(2026, 1, 2, 12, tzinfo=UTC), datetime(2026, 6, 20, 22, 5, tzinfo=UTC)
    raw = f"never: from {loose_time.FIRST_RECORD} (x) to {loose_time.LAST_RECORD} (y)"
    w = TimeWindow(start_utc=first, end_utc=last, tz=NY, raw=raw)
    got = zone_hold.reread(w, "Asia/Tokyo")
    assert (got.start_utc, got.end_utc, got.tz) == (first, last, "Asia/Tokyo")


def test_only_the_end_the_words_give_moves_with_the_zone():
    first = datetime(2026, 1, 2, 12, tzinfo=UTC)
    june_2 = _window("", "2026-05-01T00:00", "2026-06-02T00:00").end_utc
    for raw in (f"before June 2, 2026: from {loose_time.FIRST_RECORD} (x)", "Before June 2, 2026"):
        w = TimeWindow(start_utc=first, end_utc=june_2, tz=NY, raw=raw)
        got = zone_hold.reread(w, "UTC")
        assert got.start_utc == first and got.end_utc == june_2 - timedelta(hours=4)
    # a range with both ends in its words moves whole, as before
    w = _window("Between June 1 and June 2, 2026", "2026-06-01T00:00", "2026-06-03T00:00")
    got = zone_hold.reread(w, "UTC")
    assert w.start_utc - got.start_utc == w.end_utc - got.end_utc == timedelta(hours=4)


# ---------------------------------------------------------------- W29 and W30: plain ranges


@pytest.mark.parametrize(
    ("text", "days"),
    [
        ("Between 11 p.m. on March 12, 2026 and 1 a.m. on March 13, 2026", [(3, 12), (3, 13)]),
        ("From 11 p.m. on March 12, 2026 to 1 a.m. on March 13, 2026", [(3, 12), (3, 13)]),
        ("Between March 12, 2026 and 11 A.M. on March 13, 2026", [(3, 12), (3, 13)]),
        ("From March 12 to 14, 2026", [(3, 12), (3, 14)]),
        ("On March 12 and 13, 2026", [(3, 12), (3, 13)]),
    ],
)
def test_an_hour_after_a_date_is_never_a_day(text, days):
    assert [(d.month, d.day) for d in date_mentions(text)] == days


TEN_TO_14 = (datetime(2026, 3, 10), datetime(2026, 3, 15))


@pytest.mark.parametrize(
    "words",
    [
        "From March 10, 2026 through March 14, 2026",
        "From March 10, 2026, through March 14, 2026",
        "From March 10, 2026, to March 14, 2026",
        "From Tuesday, March 10, 2026 through Saturday, March 14, 2026",
        "From Tuesday, March 10, 2026, through Saturday, March 14, 2026",
        "Between Tuesday, March 10, 2026 and Saturday, March 14, 2026",
        "From Tuesday, March 10 through Saturday, March 14, 2026",
    ],
)
def test_one_range_of_days_however_it_is_written(words):
    got = stated_windows(f"{words}, DIAZ called REYES.")
    assert got is not None and [(w.start, w.end) for w in got] == [TEN_TO_14]


@pytest.mark.parametrize(
    "words",
    [
        "From Tuesday, March 10, 2026 through Friday, March 14, 2026",  # a Saturday
        "After March 10, 2026, through March 14, 2026",
        "From March 14, 2026, through March 10, 2026",
        "On March 10, 2026, and on March 14, 2026",
    ],
)
def test_what_is_no_such_range_is_not_read_as_one(words):
    got = stated_windows(f"{words}, DIAZ called REYES.")
    assert got is None or TEN_TO_14 not in [(w.start, w.end) for w in got]


@pytest.mark.parametrize(
    ("lead", "at", "window", "outcome"),
    [
        ("Between 11 p.m. on June 2, 2026 and 1 a.m. on June 3, 2026", "2026-06-02T23:30",
         ("2026-06-02T23:00", "2026-06-03T01:00"), PASS),
        ("Between 11 p.m. on June 2, 2026 and 1 a.m. on June 3, 2026", "2026-06-02T22:00",
         ("2026-06-02T23:00", "2026-06-03T01:00"), FAIL),
        ("From June 1, 2026, through June 5, 2026", "2026-06-03T10:00",
         ("2026-06-01T00:00", "2026-06-06T00:00"), PASS),
        ("From Monday, June 1, 2026 through Friday, June 5, 2026", "2026-06-03T10:00",
         ("2026-06-01T00:00", "2026-06-06T00:00"), PASS),
        ("From June 1, 2026, through June 5, 2026", "2026-06-08T10:00",
         ("2026-06-01T00:00", "2026-06-06T00:00"), FAIL),
        ("In March and April 2026", "2026-04-12T10:00",
         ("2026-03-01T00:00", "2026-05-01T00:00"), PASS),
        ("In May and June 2026", "2026-04-12T10:00",
         ("2026-05-01T00:00", "2026-07-01T00:00"), FAIL),
    ],
)  # fmt: skip
def test_a_claim_with_a_plain_range_is_tested_whole(lead, at, window, outcome):
    got, made = _time(lead, at, window)
    assert got.outcome is outcome, got.detail
    # no part of the claim is left for an expert because of how its range is written
    assert not [a for a in made if a.template_id == "event"]


def test_march_is_a_person_where_no_run_of_months_names_it():
    from core.audit import plain_sentence

    text = "On June 2, 2026, March called REYES."
    assert "March" in [text[a:b] for a, b in plain_sentence.names(text)]
    text = "In March and April 2026, REYES called DIAZ."
    assert "March" not in [text[a:b] for a, b in plain_sentence.names(text)]
    assert months_stated(text) == (datetime(2026, 3, 1), datetime(2026, 5, 1))


# ---------------------------------------------------------------- the near miss


@pytest.mark.parametrize(
    ("lead", "at", "guess", "named"),
    [
        # confirmed, a near miss contradicts the claim, so a time the words mean is never one
        ("At midnight on June 2, 2026", "2026-06-03T00:00:20", M, False),
        ("On June 2, 2026, shortly after 9 p.m.", "2026-06-02T21:40:00", NINE, False),
        ("On the night of June 2, 2026, at 1:30 a.m.", "2026-06-03T01:30:20", SMALL, False),
        ("On June 2, 2026, at 1:30 a.m.", "2026-06-03T01:30:20", SMALL, True),
        ("On June 2, 2026, shortly after 9 p.m.", "2026-06-02T23:40:00", NINE, True),
    ],
)
def test_a_time_the_words_leave_room_for_is_no_near_miss(lead, at, guess, named):
    conn = build([])
    sent = datetime.fromisoformat(at).replace(tzinfo=ZoneInfo(NY)).astimezone(UTC)
    _message(conn, "msg:p:1", f"{sent:%Y-%m-%dT%H:%M:%SZ}")
    text = f'{lead}, Marcus Reyes wrote to Owner on Viber: "{QUOTE}".'
    made, why = _filled(conn, text, lead, guess, MESSAGE)
    row = next(a for a in made if a.template_id == "record_time")
    data = CaseData(conn)
    found = nearest._quoted(data, row, made) is not None
    assert found is named, why


@pytest.mark.parametrize(
    ("raw", "named"),
    [("On the night of June 2, 2026, at 1:30 a.m.", False), ("At 1:30 a.m. on June 2, 2026", True)],
)
def test_a_call_that_night_is_no_near_miss(raw, named):
    conn = build([])
    _call(conn, "call:p:1", "2026-06-03T05:30:20Z")
    text = f"On June 2, 2026, Item 1 received a call from {NUM}."
    made, _ = _filled(conn, text, "On June 2, 2026", ("2026-06-02T00:00", "2026-06-03T00:00"), CALL)
    rows = [zone_hold.with_window(a, _window(raw, *SMALL)) for a in made]
    data = CaseData(conn)
    assert any(nearest._call(data, a) is not None for a in rows) is named


@pytest.mark.parametrize(
    "junk", ["1970-01-01T00:00:00Z", "0001-01-01T00:00:00Z", "9999-12-31T00:00:00Z"]
)  # noqa: E501
@pytest.mark.parametrize("of_a_call", [False, True])
@pytest.mark.parametrize("lead", ["Before June 2, 2026", "After June 2, 2026"])
def test_a_junk_date_is_never_the_phones_first_or_last_record(lead, of_a_call, junk):
    """A date no phone can have (core/usable_time.py) ends no open range, and so is no instant the
    zone hold keeps in place."""

    def window(*extra: str) -> TimeWindow:
        conn = build([])
        _message(conn, "msg:p:1", "2026-05-30T14:00:00Z")
        _message(conn, "msg:p:2", "2026-06-20T14:00:00Z", "see you there")
        for ts in extra:
            _call(conn, "call:p:9", ts) if of_a_call else _message(conn, "msg:p:9", ts, "junk")
        text = f'{lead}, Marcus Reyes wrote to Owner on Viber: "{QUOTE}".'
        guess = ("2026-05-01T00:00", "2026-06-02T00:00")
        if lead.startswith("After"):
            guess = ("2026-06-03T00:00", "2026-07-03T00:00")
        made, why = _filled(conn, text, lead, guess, MESSAGE)
        rows = [a for a in made if a.template_id == "record_time"]
        assert rows, why
        return rows[0].params.window

    assert window(junk) == window()
    ends = window(junk)
    assert 2026 == ends.start_utc.year == ends.end_utc.year


def test_records_a_shared_account_leaves_out_are_read_at_every_time_the_words_mean():
    """With an account two people use left out, the rest must fail at both midnights too: here the
    second one holds just the one message the claim counts."""
    _, (row,), conn = _count(1, D2, D3)  # one at each midnight, on the account both people use
    conn.execute("INSERT INTO persons VALUES ('person:kay', 'Kay Roe', 'expert:test')")
    conn.execute(
        "INSERT INTO accounts VALUES ('a:his', 'p1', 'x', NULL, 'Viber', '+12125550177', NULL)"
    )
    for link, account, person in (("k", THEM_V, "person:kay"), ("m", "a:his", REYES)):
        conn.execute(
            "INSERT INTO identity_links VALUES (?, ?, ?, 'confirmed', 'confirmed', 't',"
            " 'expert:test', '2026-07-01T00:00:00Z')",
            (link, account, person),
        )
    for i, ts in enumerate((D2, D2, D3), 5):  # his own account: two at the first, one at the next
        _message(conn, f"msg:p:{i}", ts, f"message {i}")
        conn.execute(
            "UPDATE messages SET sender_account_id = 'a:his' WHERE id = ?", (f"msg:p:{i}",)
        )
    (got,) = [r for r in run_checks(row, conn) if r.check_name == "count"]
    assert got.outcome is OPEN, got.detail
    exact = zone_hold.with_window(row, _window("From 12 to 12:01 a.m. on June 2, 2026", *M))
    (got,) = [r for r in run_checks(exact, conn) if r.check_name == "count"]
    assert got.outcome is FAIL, got.detail
