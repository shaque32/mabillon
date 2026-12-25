"""A claim that dates its act near a day ("on or about June 2, 2026"): it passes on that day, stays
open on every other, and the expert is shown the days near it (core/audit/about_a_day.py). Every
call, message and name is invented; the model is scripted."""

from __future__ import annotations

import json
from datetime import UTC, datetime

import pytest

from core.audit import about_a_day
from core.audit.assumption_filler import LocalAssumptionFiller
from core.audit.assumptions import TemplateAssumptionBuilder
from core.audit.checks import run_checks
from core.audit.checks.nearest import NearestRecordCheck
from core.audit.retrieval import SqlRetriever
from core.audit.rules import decide_verdict
from core.contracts import (
    CheckOutcome,
    ClaimType,
    EvidenceItem,
    EvidenceStatus,
    ProvenanceTier,
    Stance,
    TimeWindow,
    Verdict,
)
from core.pipeline import load_stipulations
from core.report.html import near_day_note
from tests.fake_model import FakeModel
from tests.test_affidavit_wording import claim, proposal
from tests.test_call_tally import NUM, build

PASS, FAIL, OPEN = CheckOutcome.PASS, CheckOutcome.FAIL, CheckOutcome.INCONCLUSIVE
WORDS = ["on or about", "on or around", "about", "around", "approximately"]
QUOTE = "need 2 more by friday"
JUNE_2 = {"start": "2026-06-02T00:00", "end": "2026-06-03T00:00", "zone": "phone"}


def _call(conn, rid: str, ts: str, out: bool = False) -> None:
    frm, to = ("a:own", "a:them") if out else ("a:them", "a:own")
    conn.execute(
        "INSERT INTO calls (id, source_id, locator, device_id, app, from_account_id,"
        " to_account_id, direction, ts_utc, duration_s)"
        " VALUES (?, 'p1', 'x', 'dev:p1', 'unknown', ?, ?, ?, ?, 60)",
        (rid, frm, to, "outgoing" if out else "incoming", ts),
    )


def _message(conn, rid: str, ts: str, body: str = QUOTE) -> None:
    conn.execute("INSERT OR IGNORE INTO threads VALUES ('t1','p1','x','dev:p1','Viber',NULL)")
    conn.execute(
        "INSERT INTO messages (id, source_id, locator, thread_id, sender_account_id, direction,"
        " ts_utc, body) VALUES (?, 'p1', 'x', 't1', 'a:them:viber', 'incoming', ?, ?)",
        (rid, ts, body),
    )
    conn.execute("INSERT INTO message_recipients VALUES (?, 'a:own:viber', NULL)", (rid,))


CALL = dict(people=[], quoted_text="", channels=["call"], phones=["Item 1"],
            accounts=[{"as_written": NUM, "app": "unknown"}])  # fmt: skip
MESSAGE = dict(people=["Marcus Reyes", "Owner"], channels=["Viber"], quoted_text=QUOTE)


def _made(conn, text: str, kind=ClaimType.COMMUNICATION, words: str = "June 2, 2026", **change):
    item = proposal(window={"as_written": words, **JUNE_2}, **change).model_dump()
    f = LocalAssumptionFiller(FakeModel(json.dumps({"assumptions": [item]})), conn,
                              template="{claim} {paragraph} {templates} {channels}")  # fmt: skip
    return TemplateAssumptionBuilder(f).build(claim(text, kind))


def _checks(conn, made):
    return [r for a in made for r in run_checks(a, conn)]


def _verdict(conn, text, made, checks, items=(), near=frozenset(), kind=ClaimType.COMMUNICATION):
    stips = load_stipulations(conn)
    c = claim(text, kind)
    return decide_verdict(c, made, list(items), checks, stips, "run:t", confirmed_near=near).verdict


def _accepted(conn, made, rid: str) -> list[EvidenceItem]:
    """The record accepted by an expert wherever the retriever shows it."""
    return [
        EvidenceItem(
            id=f"ev:{a.id}",
            assumption_id=a.id,
            record_id=rid,
            ref=x.ref,
            stance=Stance.SUPPORTS,
            quote=x.text,
            quote_verified=True,
            rationale="r",
            tier=ProvenanceTier.OBSERVED,
            status=EvidenceStatus.ACCEPTED,
            model_run_id=None,
        )
        for a in made
        for x in SqlRetriever().retrieve(a, conn, 8)
        if x.record_id == rid
    ]


@pytest.mark.parametrize("near", WORDS)
def test_a_call_on_the_day_itself_passes(near):
    conn = build([])
    _call(conn, "call:1", "2026-06-02T16:00:00Z")
    text = f"{near[0].upper()}{near[1:]} June 2, 2026, Item 1 received a call from {NUM}."
    made = _made(conn, text, **CALL)
    assert [a.template_id for a in made] == ["record_time", "caller"]
    assert [r.outcome for r in _checks(conn, made)] == [PASS, PASS]
    # the model copied the date alone: the words are read from the claim, and shown
    assert about_a_day.words(made[0].params.window.raw) == near


@pytest.mark.parametrize("near", WORDS)
@pytest.mark.parametrize(
    ("day", "said"),
    [
        (1, "on June 1, 2026, 1 day before the day the claim writes"),
        (3, "on June 3, 2026, 1 day after the day the claim writes"),
        (5, "on June 5, 2026, 3 days after the day the claim writes"),
    ],
)
def test_a_message_a_day_or_more_off_is_named_and_an_expert_can_accept_it(near, day, said):
    conn = build([])
    _message(conn, "msg:1", f"2026-06-0{day}T16:00:00Z")
    text = f'{near[0].upper()}{near[1:]} June 2, 2026, Marcus Reyes wrote to Owner: "{QUOTE}".'
    made = _made(conn, text, **MESSAGE)
    checks = _checks(conn, made)
    (time,) = [r for r in checks if r.check_name == "time"]
    assert time.outcome is OPEN and said in time.detail and "msg:1" in time.record_ids
    assert f"The claim's date is approximate ({near})" in time.detail
    assert _verdict(conn, text, made, checks) is Verdict.UNPROVEN
    # no near miss is offered whose confirmation would say the claim is wrong about its day
    assert NearestRecordCheck().after(made, checks, conn) == []
    items = _accepted(conn, made, "msg:1")
    assert {i.assumption_id for i in items} >= {a.id for a in made if a.params.window}
    assert _verdict(conn, text, made, checks, items) is not Verdict.CONTRADICTED


def test_the_same_claim_with_a_plain_date_still_fails():
    conn = build([])
    _message(conn, "msg:1", "2026-06-03T16:00:00Z")
    text = f'On June 2, 2026, Marcus Reyes wrote to Owner: "{QUOTE}".'
    (time,) = [r for r in _checks(conn, _made(conn, text, **MESSAGE)) if r.check_name == "time"]
    assert time.outcome is FAIL and "approximate" not in time.detail


def test_a_call_two_days_off_is_accepted_into_supported():
    conn = build([])
    _call(conn, "call:1", "2026-06-04T16:00:00Z")
    text = f"On or about June 2, 2026, Item 1 received a call from {NUM}."
    made = _made(conn, text, **CALL)
    checks = _checks(conn, made)
    assert {r.outcome for r in checks} == {OPEN}
    items = _accepted(conn, made, "call:1")
    assert _verdict(conn, text, made, checks, items) is Verdict.SUPPORTED


def test_no_record_within_three_days_says_so():
    conn = build([])
    _call(conn, "call:1", "2026-06-07T16:00:00Z")
    made = _made(conn, f"On or about June 2, 2026, Item 1 received a call from {NUM}.", **CALL)
    for r in _checks(conn, made):
        assert r.outcome is OPEN and "No day within 3 days of it settles it either" in r.detail


@pytest.mark.parametrize(
    ("days", "count", "outcome"),
    [((2, 2), "two", PASS), ((2, 2), "at least two", PASS), ((2, 3), "two", OPEN),
     ((3, 3), "two", OPEN), ((2, 2, 2), "two", OPEN), ((2, 2), "at most two", OPEN)],
)  # fmt: skip
def test_a_count_passes_on_the_day_and_never_fails(days, count, outcome):
    conn = build([])
    for i, d in enumerate(days):
        _call(conn, f"call:{i}", f"2026-06-0{d}T1{i}:00:00Z", out=i % 2 == 0)
    text = f"On or about June 2, 2026, Item 1 and {NUM} exchanged {count} calls."
    made = _made(conn, text, ClaimType.COUNT, template_id="message_count", count={"value": 2},
                 **CALL)  # fmt: skip
    (got,) = [r for r in _checks(conn, made) if r.check_name == "count"]
    assert got.outcome is outcome


def test_an_absence_on_or_about_a_day_is_not_read():
    conn = build([])
    text = f"On or about June 2, 2026, there were no calls between Item 1 and {NUM}."
    made = _made(conn, text, ClaimType.ABSENCE, template_id="no_contact", **CALL)
    assert not [a for a in made if a.template_id == "no_contact"]


@pytest.mark.usefixtures("any_date_or_length")
@pytest.mark.parametrize(
    "text",
    [
        "Item 1 received a call from {num} about June 2, 2026.",
        "In the days around June 2, 2026, Item 1 received a call from {num}.",
        "Every day around June 2, 2026, Item 1 received a call from {num}.",
        "On every day but on or about June 2, 2026, Item 1 received a call from {num}.",
        "Item 1 received a call from {num}, but not on or about June 2, 2026.",
        "On or about June 2, 2026 or June 9, 2026, Item 1 received a call from {num}.",
        "On or about June 2, 2026 and June 9, 2026, Item 1 received a call from {num}.",
        "On or about June 2, 2026 or so, Item 1 received a call from {num}.",
        "On or about the evening of June 2, 2026, Item 1 received a call from {num}.",
        "Two days after on or about June 2, 2026, Item 1 received a call from {num}.",
    ],
)
def test_other_uses_of_the_words_are_still_refused(text):
    conn = build([])
    _call(conn, "call:1", "2026-06-02T16:00:00Z")
    assert _made(conn, text.format(num=NUM), **CALL) == []


def test_two_dates_in_one_claim_each_keep_their_own_words():
    text = "On or about June 2, 2026 and on June 9, 2026. Around Tuesday, June 16, 2026."
    plain, near = about_a_day.plain(text, text)
    assert plain == "On June 2, 2026 and on June 9, 2026. On Tuesday, June 16, 2026."
    assert [(n.words, n.date) for n in near] == [("On or about", "June 2"), ("Around", "June 16")]
    back = [n.put_back("June 9, 2026") for n in near]
    assert back == ["June 9, 2026"] * 2
    assert near[0].put_back("On June 2, 2026, at 9:14 p.m.") == (
        "On or about June 2, 2026, at 9:14 p.m."
    )
    # once put back, it is not put back twice, and "June 2" is not "June 21"
    assert near[0].put_back("On or about June 2, 2026") == "On or about June 2, 2026"
    assert near[0].put_back("June 21, 2026") == "June 21, 2026"


def test_words_in_a_quoted_message_stay_as_they_are():
    text = 'REYES wrote, "come on or about June 2", on June 5, 2026.'
    blanked = "REYES wrote, " + " " * 24 + ", on June 5, 2026."
    assert about_a_day.plain(text, blanked) == (text, ())


def test_a_range_whose_words_leave_the_date_out_is_marked_all_the_same():
    (near,) = about_a_day.plain("On or about June 2, 2026, x", "On or about June 2, 2026, x")[1]
    w = TimeWindow(
        start_utc=datetime(2026, 6, 2, 13, tzinfo=UTC),
        end_utc=datetime(2026, 6, 2, 14, tzinfo=UTC),
        tz="America/New_York",
        raw="at about 9:30 a.m.",
    )
    assert about_a_day.words(about_a_day.marked(w, [near]).raw) == "on or about"
    other = w.model_copy(
        update={
            "start_utc": datetime(2026, 6, 5, 13, tzinfo=UTC),
            "end_utc": datetime(2026, 6, 5, 14, tzinfo=UTC),
        }
    )
    assert about_a_day.marked(other, [near]) == other


RANGE = {"start": "2026-06-02T00:00", "end": "2026-06-10T00:00", "zone": "phone"}


@pytest.mark.parametrize(
    "words",
    [
        "From on or about June 2, 2026 to on or about June 9, 2026",
        "From on or about June 2, 2026 through June 9, 2026",
        "Between June 2, 2026 and on or about June 9, 2026",
        "Between on or about June 2 and on or about June 9, 2026",
        "Between approximately June 2, 2026 and approximately June 9, 2026",
        "From about June 2, 2026 to about June 9, 2026",
    ],
)
@pytest.mark.parametrize(
    ("day", "outcome", "said"),
    [
        ("2026-06-05", PASS, ""),
        ("2026-06-01", OPEN, "1 day before the first day the claim writes"),
        ("2026-06-11", OPEN, "2 days after the last day the claim writes"),
        ("2026-06-20", OPEN, "No day within 3 days"),
    ],
)
def test_a_range_with_an_approximate_end(words, day, outcome, said):
    conn = build([])
    _call(conn, "call:1", f"{day}T16:00:00Z")
    text = f"{words}, Item 1 received a call from {NUM}."
    item = proposal(**{**CALL, "window": {"as_written": words, **RANGE}}).model_dump()
    model = FakeModel(json.dumps({"assumptions": [item]}))
    template = "{claim} {paragraph} {templates} {channels}"
    f = LocalAssumptionFiller(model, conn, template=template)
    made = TemplateAssumptionBuilder(f).build(claim(text, ClaimType.COMMUNICATION))
    assert {a.template_id for a in made} == {"record_time", "caller"}
    assert made[0].params.window.raw == words
    checks = _checks(conn, made)
    assert {r.outcome for r in checks} == {outcome} and all(said in r.detail for r in checks)


def test_exchanged_messages_on_or_about_a_day():
    # "limits the messages before the count" is read on the claim without the "or"
    conn = build([])
    conn.execute("INSERT INTO threads VALUES ('t1','p1','x','dev:p1','Viber',NULL)")
    for rid, frm, to, way in (("msg:1", "a:own:viber", "a:them:viber", "outgoing"),
                              ("msg:2", "a:them:viber", "a:own:viber", "incoming")):  # fmt: skip
        conn.execute(
            "INSERT INTO messages (id, source_id, locator, thread_id, sender_account_id,"
            " direction, ts_utc, body) VALUES (?, 'p1', 'x', 't1', ?, ?, ?, ?)",
            (rid, frm, way, "2026-06-02T16:00:00Z", f"text of {rid}"),
        )
        conn.execute("INSERT INTO message_recipients VALUES (?, ?, NULL)", (rid, to))
    for lead, day in (("On", 2), ("On or about", 2), ("On or about", 3)):
        text = f"{lead} June {day}, 2026, dev:p1 exchanged Viber messages with Marcus Reyes."
        item = proposal(
            template_id="message_count",
            people=["Marcus Reyes"],
            phones=["dev:p1"],
            channels=["Viber"],
            quoted_text="",
            window={
                "as_written": f"June {day}, 2026",
                "start": f"2026-06-0{day}T00:00",
                "end": f"2026-06-0{day + 1}T00:00",
                "zone": "phone",
            },
        ).model_dump()
        model = FakeModel(json.dumps({"assumptions": [item]}))
        template = "{claim} {paragraph} {templates} {channels}"
        f = LocalAssumptionFiller(model, conn, template=template)
        made = TemplateAssumptionBuilder(f).build(claim(text, ClaimType.COMMUNICATION))
        assert [a.template_id for a in made] == ["message_count"], [d.reason for d in f.drops]
        assert [r.outcome for r in _checks(conn, made)] == [PASS if day == 2 else OPEN]


def test_a_closed_sentence_of_calls_by_side_is_read_too():
    conn = build([])
    for i, out in enumerate((True, True, False)):
        _call(conn, f"call:{i}", f"2026-06-02T1{i}:00:00Z", out=out)
    for day, outcome in ((2, PASS), (3, OPEN)):
        text = (
            f"On or about June {day}, 2026, Item 1 logged three calls with {NUM}: two outgoing and"
            " one incoming."
        )
        model, template = FakeModel('{"assumptions": []}'), "{claim} {paragraph} {templates}"
        f = LocalAssumptionFiller(model, conn, template=template + " {channels}")
        made = TemplateAssumptionBuilder(f).build(claim(text, ClaimType.COUNT))
        assert len(made) == 3 and {r.outcome for r in _checks(conn, made)} == {outcome}


@pytest.mark.parametrize(
    "text",
    [
        "On or about June 2, 2026, Item 1 logged no calls from {num}.",
        "There was no contact of any kind between Item 1 and {num} on or about June 2, 2026.",
        "There was no contact of any kind between Item 1 and {num} from on or about June 2, 2026 to"
        " June 9, 2026.",
    ],
)
def test_no_closed_sentence_of_absence_is_read(text):
    conn = build([])
    _call(conn, "call:1", "2026-06-02T16:00:00Z")
    f = LocalAssumptionFiller(FakeModel(json.dumps({"assumptions": []})), conn,
                              template="{claim} {paragraph} {templates} {channels}")  # fmt: skip
    assert TemplateAssumptionBuilder(f).build(claim(text.format(num=NUM), ClaimType.ABSENCE)) == []


def test_a_call_the_other_side_placed_in_the_stated_minute_is_no_near_miss():
    # "at 12:00 p.m. on or about June 2": the claim's own call may be the next day's
    conn = build([])
    _call(conn, "call:1", "2026-06-02T16:00:20Z", out=True)
    _call(conn, "call:2", "2026-06-03T16:00:20Z")
    at = {"start": "2026-06-02T12:00", "end": "2026-06-02T12:01", "zone": "phone"}
    found = {}
    for near in ("On", "On or about"):
        words = f"{near} June 2, 2026, at 12:00 p.m."
        item = proposal(**{**CALL, "window": {"as_written": words, **at}}).model_dump()
        model = FakeModel(json.dumps({"assumptions": [item]}))
        template = "{claim} {paragraph} {templates} {channels}"
        f = LocalAssumptionFiller(model, conn, template=template)
        c = claim(f"{words}, Item 1 received a call from {NUM}.", ClaimType.COMMUNICATION)
        made = TemplateAssumptionBuilder(f).build(c)
        checks = _checks(conn, made)
        found[near] = {r.outcome for r in checks if r.check_name == "caller"}
        if near != "On":
            assert NearestRecordCheck().after(made, checks, conn) == []
    assert found == {"On": {FAIL}, "On or about": {OPEN}}


def test_a_message_close_to_the_words_a_day_off_leaves_no_near_miss():
    conn = build([])
    _message(conn, "msg:1", "2026-06-02T16:00:00Z", "need 3 more by friday")
    text = f'On or about June 2, 2026, Marcus Reyes wrote to Owner: "{QUOTE}".'

    def near():
        made = _made(conn, text, **MESSAGE)
        return NearestRecordCheck().after(made, _checks(conn, made), conn)

    assert {r.record_ids for r in near()} == {("msg:1",)}
    _message(conn, "msg:2", "2026-06-03T16:00:00Z", "need 4 more by friday")
    assert near() == []


def test_the_claimed_day_comes_first_among_the_records_shown():
    conn = build([])
    for i in range(20):
        _call(conn, f"call:a{i:02}", f"2026-05-31T{i:02}:30:00Z")
    _call(conn, "call:true", "2026-06-02T16:00:00Z")
    _call(conn, "call:next", "2026-06-03T16:00:00Z")
    made = _made(conn, f"On or about June 2, 2026, Item 1 received a call from {NUM}.", **CALL)
    shown = [x.record_id for x in SqlRetriever().retrieve(made[0], conn, 8)]
    assert shown[:2] == ["call:true", "call:next"]


def test_the_page_says_how_far_off_a_record_is():
    w = TimeWindow(
        start_utc=datetime(2026, 6, 2, 4, tzinfo=UTC),
        end_utc=datetime(2026, 6, 3, 4, tzinfo=UTC),
        tz="America/New_York",
        raw="On or about June 2, 2026",
    )
    note = about_a_day.record_note
    assert note(w, datetime(2026, 6, 4, 3, 59, tzinfo=UTC)) == (
        "This record is from June 3, 2026, 1 day after the day the claim writes. "
        "The claim's date is approximate (on or about)."
    )
    assert "May 31, 2026, 2 days before" in note(w, datetime(2026, 5, 31, 16, tzinfo=UTC))
    assert note(w, datetime(2026, 6, 3, 3, 59, tzinfo=UTC)) is None
    plain = w.model_copy(update={"raw": "On June 2, 2026"})
    assert note(plain, datetime(2026, 6, 4, tzinfo=UTC)) is None


def test_the_note_is_read_from_the_stored_assumption():
    conn = build([])
    _call(conn, "call:1", "2026-06-03T16:00:00Z")
    c = f"On or about June 2, 2026, Item 1 received a call from {NUM}."
    made = _made(conn, c, **CALL)
    (item, *_) = _accepted(conn, made, "call:1")
    conn.commit()
    conn.execute("PRAGMA foreign_keys = OFF")
    a = made[0]
    conn.execute(
        "INSERT INTO assumptions VALUES (?, ?, ?, ?, ?, ?, ?, 1, 'inferred')",
        (a.id, a.claim_id, a.kind.value, a.template_id, a.template_version,
         a.params.model_dump_json(), a.text),
    )  # fmt: skip
    assert "June 3, 2026, 1 day after the day the claim writes" in near_day_note(conn, item)
