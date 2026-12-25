"""nearest_record (rule 1c, rules 0.9.0): the closed list of near misses, on small logs. A shape
that is not on the list, a second record that fits as well, or a passed or failed check beside it
shows nothing. Every value is invented."""

from __future__ import annotations

from datetime import datetime as D
from typing import Any

import pytest

from core.audit.assumptions import instantiate
from core.audit.checks import run_checks
from core.audit.checks.nearest import NearestRecordCheck
from core.contracts import CheckOutcome as O
from tests.checks.helpers import window
from tests.checks.test_reason_lines import APP, LINKED, OTHER, OWN, OWNER, PLAIN, THIRD, Y, case

QUOTE = "bring the big van tonight"
JUNE_2 = window(D(2026, 6, 2), D(2026, 6, 3), "June 2, 2026")
NOON = window(D(2026, 6, 2, 11, 52), D(2026, 6, 2, 12, 8), "On June 2, 2026, at about 12:00 p.m.")
IN, LATER = "2026-06-02T15:00:00Z", "2026-06-09T15:00:00Z"


def msg(k: int, body: str, ts: str | None = IN, frm: str = LINKED, to: str | None = OWN) -> dict:
    return {
        "id": f"msg:{k}", "kind": "m", "from": frm, "to": to, "ts": ts, "way": "incoming",
        "body": body,
    }  # fmt: skip


def call(k: int, ts: str | None, frm: str | None = LINKED, to: str | None = OWN) -> dict:
    return {"id": f"call:{k}", "kind": "c", "from": frm, "to": to, "ts": ts, "way": "incoming"}


def found(rows: list[dict[str, Any]], zone: str | None = "America/New_York", **p: Any):  # noqa: ANN201
    """The nearest record of a claim that quotes QUOTE (or says two people called)."""
    conn = case(rows)
    conn.execute("UPDATE devices SET timezone = ?", (zone,))
    template = "record_time" if "window" in p else "sender"
    a = instantiate("C1", template, {"person_ids": [Y], **p})
    checks = run_checks(a, conn)
    got = NearestRecordCheck().after([a], checks, conn)
    assert all(r.outcome is O.INCONCLUSIVE and r.assumption_id == a.id for r in got)
    return got[0] if got else None


def quoted(rows: list[dict[str, Any]], **p: Any):  # noqa: ANN201
    return found(rows, quoted_text=QUOTE, **{"window": JUNE_2, **p})


def called(rows: list[dict[str, Any]], zone: str | None = "America/New_York"):  # noqa: ANN201
    return found(rows, zone, person_ids=[Y, OWNER], channels=["call"], window=NOON)


def test_one_message_with_a_word_or_two_changed_is_named_with_the_words():
    r = quoted([msg(1, "Bring the small van tonight"), msg(2, "see you at the store")])
    assert r is not None and r.record_ids == ("msg:1",)
    assert 'It says "small" where the claim says "big"' in r.detail
    assert "Time zone used" not in r.detail  # the time is not what differs
    r = quoted([msg(1, "bring the van tonight please")])
    assert r is not None and 'It does not say "big", which the claim does' in r.detail
    assert 'It also says "please", which the claim does not' in r.detail


@pytest.mark.parametrize(
    "rows",
    [
        [msg(1, "bring the small red van tomorrow")],  # three words
        [msg(1, "bring the small van tonight", LATER)],  # outside the claim's range
        [msg(1, "bring the small van tonight", None)],  # its time is not known
        [msg(1, "bring the small van tonight"), msg(2, "bring the old van tonight")],  # two fit
        [msg(1, "BRING THE BIG VAN TONIGHT"), msg(2, "bring the old van tonight")],  # the words
        [msg(1, "nothing alike at all")],
    ],
)
def test_nothing_is_named_when_no_record_or_more_than_one_fits(rows):
    assert quoted(rows) is None


def test_near_words_from_someone_else_are_not_this_message():
    near = "bring the small van tonight"
    assert quoted([msg(1, near, frm=THIRD)]) is None  # a confirmed link gives it to another person
    assert found([msg(1, near, frm=THIRD)], quoted_text=QUOTE) is None  # the sender check alone
    # the phone's owner wrote it, so the person the claim names did not
    assert found([msg(1, near, frm=OWN, to=LINKED)], quoted_text=QUOTE) is None


def test_near_words_say_what_is_not_known_about_who_and_where():
    near = "bring the small van tonight"
    r = found([msg(1, near, frm=None, to=None)], quoted_text=QUOTE)
    assert r is not None and "Who sent it is not recorded" in r.detail
    r = found([msg(1, near, frm=OTHER)], quoted_text=QUOTE)
    assert r is not None and f"No confirmed link ties its sender to {Y}" in r.detail
    r = quoted([msg(1, near, frm=OTHER)])
    assert r is not None and f"No confirmed link ties anyone on it to {Y}" in r.detail
    r = quoted([msg(1, near)], channels=["Signal"])
    assert r is not None and f"It is on {APP}, and the claim says Signal" in r.detail
    r = quoted([msg(1, near)])
    assert r is not None and "link" not in r.detail and "claim says Signal" not in r.detail


@pytest.mark.parametrize(
    ("body", "claim", "said"),
    [
        ("i deleted, all that chat from here", "i cleared some that chat from here",
         'It says "deleted, all" where the claim says "cleared some"'),
        ("ok. i deleted -- all that chat from here", "i cleared, some that chat from here",
         'It says "deleted -- all" where the claim says "cleared, some"'),
        ('i "deleted" all that chat from here', "i cleared some that chat from here",
         'It says "deleted" then "all" where the claim says "cleared some"'),
    ],
)  # fmt: skip
def test_the_words_that_differ_are_quoted_exactly_as_written(body, claim, said):
    r = found([msg(1, body)], quoted_text=claim, window=JUNE_2)
    assert r is not None and said in r.detail


def test_the_exact_words_at_another_time_need_the_phones_own_recorded_zone():
    # a row that names both sides fails the time check itself; one with no receiver leaves it open
    assert quoted([msg(1, QUOTE, LATER)]) is None
    lone = msg(1, QUOTE, LATER, to=None)
    r = quoted([lone])
    assert r is not None and "One message has these exact words" in r.detail
    assert "Its time is outside the claim's time range" in r.detail
    assert "Time zone used: America/New_York, recorded in the extraction" in r.detail
    assert "(2026-06-09 15:00:00 UTC)" in r.detail
    for zone in (None, "Europe/Rome"):
        got = found([lone], zone, quoted_text=QUOTE, window=JUNE_2)
        assert got is None


def test_the_exact_words_on_another_app_or_from_another_person():
    r = found([msg(1, QUOTE)], quoted_text=QUOTE, channels=["Signal"])
    assert r is not None and f"It is on {APP}, and the claim says Signal" in r.detail
    # another party's account: whose it is may only not be known yet, so nothing is named
    assert found([msg(1, QUOTE, frm=OTHER)], quoted_text=QUOTE) is None
    assert found([msg(1, QUOTE, frm=THIRD)], quoted_text=QUOTE, channels=["Signal"]) is None


def test_a_check_that_passed_leaves_no_near_miss():
    rows = [msg(1, QUOTE), msg(2, "bring the small van tonight")]
    assert quoted(rows) is None


@pytest.mark.parametrize(
    ("ts", "said"),
    [
        ("2026-06-02T15:00:30Z", "one hour earlier"),
        ("2026-06-02T17:00:30Z", "one hour later"),
        ("2026-06-03T04:00:30Z", "12 hours later"),
        ("2026-06-01T16:00:30Z", "one day earlier"),
        ("2026-06-02T12:00:30Z", "4 hours, the zone's offset from UTC earlier"),
    ],
)
def test_a_call_off_by_a_listed_step_is_named_with_the_zone(ts, said):
    r = called([call(1, ts)])
    assert r is not None and r.record_ids == ("call:1",) and said in r.detail
    assert "Time zone used: America/New_York, recorded in the extraction" in r.detail


def test_a_call_is_not_named_when_another_may_be_the_claims_own():
    near = call(1, "2026-06-02T15:00:30Z")
    assert called([near]) is not None
    assert called([near], None) is None  # no zone in the extraction
    assert called([near, call(2, "2026-06-02T16:03:00Z", OTHER)]) is None  # at the claim's time
    assert called([near, call(2, "2026-06-02T17:00:30Z")]) is None  # two are close
    assert called([near, call(2, None)]) is None  # between them, at no known time
    assert called([near, call(2, None, None, None)]) is None  # says nothing of itself
    # undated, on Y's number in another spelling, alone or beside Y's own: maybe the claim's call
    assert called([near, call(2, None, PLAIN)]) is None
    assert called([near, call(2, None, LINKED, PLAIN)]) is None
    assert called([near, call(2, None, OTHER)]) is not None  # undated, with someone else
    assert called([call(1, "2026-06-02T14:00:30Z")]) is None  # two hours is not on the list
    assert called([call(1, "2026-06-02T15:00:30Z", OTHER)]) is None  # with someone else


def test_calls_both_ways_in_the_close_minute_are_two_calls():
    first, second = "2026-06-02T17:00:05Z", "2026-06-02T17:00:50Z"  # an hour after the claim's
    assert called([call(1, first), call(2, second, frm=OWN, to=LINKED)]) is None
    r = called([call(1, first), call(2, second)])  # placed the same way: maybe one, stored twice
    assert r is not None and "msg" not in r.detail
    assert "call:2 at" in r.detail and "may be this call stored twice" in r.detail
