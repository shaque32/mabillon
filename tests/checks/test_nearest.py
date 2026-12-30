"""nearest_record (rule 1c, rules 0.9.0): the closed list of near misses, on small logs. A shape
that is not on the list, a second record that fits as well, or a passed or failed check beside it
shows nothing. Every value is invented."""

from __future__ import annotations

import json
import time
from datetime import datetime as D
from itertools import permutations
from typing import Any

import pytest

from core.audit.assumptions import instantiate
from core.audit.checks import run_checks
from core.audit.checks.nearest import NearestRecordCheck, _closest_words, _words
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
    r = found([{**msg(1, near, frm=None, to=None), "way": "unknown"}], quoted_text=QUOTE)
    assert r is not None and "Who sent it is not recorded" in r.detail
    r = found([msg(1, near, frm=None, to=None)], quoted_text=QUOTE)
    assert r is not None and "p1 recorded it as received, and names no sender" in r.detail
    # the phone logged it as sent, so its owner sent it and Y did not
    sent = {**msg(1, near, frm=None, to=LINKED), "way": "outgoing"}
    assert found([sent], quoted_text=QUOTE) is None
    assert found([msg(1, near, to=PLAIN)], quoted_text=QUOTE) is None  # may name one line twice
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


def beside(row: Any, *days: int, body: str = QUOTE, **more: Any):  # noqa: ANN201
    """The nearest record of a claim whose quote is given no time, beside a call on each day."""
    conn = case(row if isinstance(row, list) else [row])
    conn.execute("UPDATE devices SET timezone = 'America/New_York'")
    said = instantiate("C1", "sender", {"person_ids": [Y], "quoted_text": body, **more})
    calls = [
        instantiate("C1", "record_time", {
            "person_ids": [Y, OWNER], "channels": ["call"],
            "window": window(D(2026, 6, d), D(2026, 6, d + 1), f"June {d}, 2026")})
        for d in days
    ]  # fmt: skip
    got = NearestRecordCheck().after([said, *calls], run_checks(said, conn), conn)
    return got[0] if got else None


def test_a_time_the_claim_gives_to_something_else_is_not_the_messages():
    # no service is stored, so the sender check stays open on a claim that says iMessage
    native = msg(1, QUOTE)
    for days in ((9,), (2, 9), (2,)):
        assert beside(native, *days, channels=["imessage"]) is None, days
    # on another app it is named for the app alone, with no word about its time
    r = beside(msg(1, QUOTE), 2, channels=["Signal"])
    assert r is not None and f"It is on {APP}, and the claim says Signal" in r.detail
    assert "time range" not in r.detail and "window" not in r.searched
    # outside the claim's other times it is not named, as for near words: nothing would say so
    for days in ((9,), (2, 9)):
        assert beside(msg(1, QUOTE), *days, channels=["Signal"]) is None, days
    assert beside(msg(1, QUOTE, None), 2, channels=["Signal"]) is None
    # near words: a second one the claim's other times leave out is still a second one
    near = msg(1, "bring the small van tonight")
    assert beside(near, 2) is not None and beside(near, 9) is None


def test_near_words_count_every_message_when_the_claim_gives_theirs_no_time():
    conn = case([msg(1, "bring the small van tonight"), msg(2, "bring the old van tonight", LATER)])
    said = instantiate("C1", "sender", {"person_ids": [Y], "quoted_text": QUOTE})
    called_ = instantiate("C1", "record_time", {
        "person_ids": [Y, OWNER], "channels": ["call"], "window": JUNE_2})  # fmt: skip
    assert not NearestRecordCheck().after([said, called_], run_checks(said, conn), conn)


def test_words_the_claim_gives_two_times_are_at_another_time_only_outside_both():
    june_9 = window(D(2026, 6, 9), D(2026, 6, 10), "June 9, 2026")
    for ts, named in ((LATER, False), ("2026-06-05T15:00:00Z", True)):
        conn = case([msg(1, QUOTE, ts, to=None)])
        conn.execute("UPDATE devices SET timezone = 'America/New_York'")
        said = {"person_ids": [Y], "quoted_text": QUOTE}
        rows = [instantiate("C1", "sender", said)] + [
            instantiate("C1", "record_time", {**said, "window": w}) for w in (JUNE_2, june_9)
        ]
        checks = [c for a in rows for c in run_checks(a, conn)]
        assert bool(NearestRecordCheck().after(rows, checks, conn)) is named


def test_near_words_that_may_be_on_the_service_claimed_are_not_called_on_another():
    near = msg(1, "bring the small van tonight")
    for service in ("imessage", "sms"):
        r = found([near], quoted_text=QUOTE, channels=[service])
        assert r is not None and "and the claim says" not in r.detail
        assert f"does not settle whether it was sent as the claim says ({service})" in r.detail
    r = found([{**near, "service": "imessage"}], quoted_text=QUOTE, channels=["imessage"])
    assert r is not None and "It is on" not in r.detail


def test_the_same_words_from_two_senders_are_two_messages():
    a, b = msg(1, QUOTE, frm=OTHER), msg(2, QUOTE, "2026-06-02T15:00:20Z")
    assert found([b, a], quoted_text=QUOTE, channels=["Signal"]) is None
    twice = msg(2, QUOTE, "2026-06-02T15:00:20Z")
    assert found([msg(1, QUOTE), twice], quoted_text=QUOTE, channels=["Signal"]) is not None


def test_the_exact_words_on_another_app_say_who_is_not_settled():
    def on_signal(row):  # noqa: ANN001, ANN202
        return found([row], quoted_text=QUOTE, channels=["Signal"])

    # the phone's owner sent it, so Y did not
    assert on_signal(msg(1, QUOTE, frm=OWN, to=OTHER)) is None
    assert on_signal(msg(1, QUOTE, frm=OWN, to=LINKED)) is None
    r = on_signal(msg(1, QUOTE, frm=OTHER))
    assert r is not None and f"No confirmed link ties its sender to {Y}" in r.detail
    r = on_signal(msg(1, QUOTE, frm=None, to=None))
    assert r is not None and "p1 recorded it as received, and names no sender" in r.detail
    r = on_signal(msg(1, QUOTE))
    assert r is not None and "link" not in r.detail
    r = quoted([msg(1, QUOTE, frm=OTHER)], channels=["Signal"])  # a time row names Y too
    assert r is not None and f"No confirmed link ties anyone on it to {Y}" in r.detail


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


def test_a_call_of_another_length_is_not_the_claims():
    def lasting(*rows):  # noqa: ANN002, ANN202
        return found(list(rows), person_ids=[Y, OWNER], channels=["call"], window=NOON,
                     duration_s=(270, 330))  # fmt: skip

    hour = "2026-06-02T15:00:30Z"
    assert lasting({**call(1, hour), "s": 3}) is None
    unknown = {"s": None}
    assert lasting({**call(1, hour), **unknown}) is None  # its length is not recorded
    r = lasting({**call(1, hour), "s": 300})
    assert r is not None and "lasting 270 to 330 s" in r.searched
    # one of another length is not a second call that fits; one of no recorded length may be
    two = {**call(2, "2026-06-02T17:00:30Z"), "s": 3}
    assert lasting({**call(1, hour), "s": 300}, two) is not None
    assert lasting({**call(1, hour), "s": 300}, {**two, **unknown}) is None


def test_a_near_call_says_which_way_it_was_logged_and_an_app_the_log_leaves_out():
    hour = "2026-06-02T15:00:30Z"
    for way in ("incoming", "outgoing", "missed"):
        r = called([{**call(1, hour), "way": way}])
        assert r is not None and f"p1 logged it as {way}" in r.detail
    r = called([{**call(1, hour), "way": "unknown"}])
    assert r is not None and "The log does not say who placed it" in r.detail
    assert "does not name its app" not in r.detail
    conn = case([call(1, hour)])
    conn.execute("UPDATE devices SET timezone = 'America/New_York'")
    conn.execute("UPDATE calls SET app = 'unknown'")
    a = instantiate("C1", "record_time", {
        "person_ids": [Y, OWNER], "channels": ["call", "WhatsApp"], "window": NOON})  # fmt: skip
    (r,) = NearestRecordCheck().after([a], run_checks(a, conn), conn)
    assert "The record does not name its app, and the claim says whatsapp" in r.detail


def test_two_messages_that_may_differ_are_not_one_stored_twice():
    near, later = "bring the small van tonight", "2026-06-02T15:00:20Z"
    alone = msg(1, near)
    assert found([alone, msg(2, near, later)], quoted_text=QUOTE) is not None
    for other in (
        msg(2, near, later, frm=None, to=None),  # whose it is, the record leaves open
        msg(2, near, later, frm=OTHER),
        msg(2, near, later, frm=THIRD),
        msg(2, near, later, frm=OWN, to=LINKED),
    ):
        assert found([alone, other], quoted_text=QUOTE) is None
        assert (
            found([{**other, "id": "msg:1"}, {**alone, "id": "msg:2"}], quoted_text=QUOTE) is None
        )
    # three in a row 50 seconds apart: the first and the last may be two messages, whichever is
    # stored first (review of #391)
    times = [f"2026-06-02T15:{t}Z" for t in ("00:00", "00:50", "01:40")]
    for order in permutations((1, 2, 3)):
        for body, more in ((near, {}), (QUOTE, {"channels": ["Signal"]})):
            chain = [msg(k, body, t) for k, t in zip(order, times, strict=True)]
            assert found(chain, quoted_text=QUOTE, **more) is None
            assert found(chain[:2], quoted_text=QUOTE, **more) is not None  # one message, twice
    # one message stored on both sides of midnight may be outside the day the claim names
    for a, b in ((1, 2), (2, 1)):
        for body, more in ((near, {}), (QUOTE, {"channels": ["Signal"]})):
            pair = [
                msg(a, body, "2026-06-03T03:59:40Z"),
                msg(b, body, "2026-06-03T04:00:20Z"),
            ]
            assert beside(pair[0], 2, body=QUOTE, **more) is not None
            assert beside(pair, 2, body=QUOTE, **more) is None
    # and of two copies on another app, the one inside the claim's day is named, in either order
    for a, b in ((1, 2), (2, 1)):
        pair = [msg(a, QUOTE, "2026-06-02T03:59:40Z"), msg(b, QUOTE, "2026-06-02T04:00:20Z")]
        got = quoted(pair, channels=["Signal"])
        assert got is not None and got.record_ids == (f"msg:{b}",)
    # the owner sends one text to two people: two messages
    rows = [msg(1, near, frm=OWN, to=OTHER), msg(2, near, later, frm=OWN, to=LINKED)]
    assert found(rows, quoted_text=QUOTE, person_ids=[OWNER]) is None


def test_a_message_to_one_more_person_is_another_message():
    # CodeRabbit on #391: the same words to the owner, then to the owner and one more
    near, later = "bring the small van tonight", "2026-06-02T15:00:20Z"
    for order in ((1, 2), (2, 1)):
        conn = case([msg(order[0], near), msg(order[1], near, later)])
        conn.execute("UPDATE devices SET timezone = 'America/New_York'")
        a = instantiate(
            "C1", "record_time", {"person_ids": [Y], "quoted_text": QUOTE, "window": JUNE_2}
        )
        assert NearestRecordCheck().after([a], run_checks(a, conn), conn)
        conn.execute(
            "INSERT INTO message_recipients (message_id, account_id) VALUES (?, ?)",
            (f"msg:{order[1]}", THIRD),
        )
        assert not NearestRecordCheck().after([a], run_checks(a, conn), conn)


def test_a_long_message_of_many_sentences_is_read_in_time():
    began = time.monotonic()
    assert _closest_words(_words(QUOTE), "Hello there. " * 20_000) is None
    assert time.monotonic() - began < 5


def test_the_claims_own_words_in_other_capitals_inside_a_longer_message_are_no_near_miss():
    own = "Hey. Bring the big van tonight."
    assert found([msg(1, own)], quoted_text=QUOTE) is None
    longer = "Bring the big van tonight and then call me back please"
    rows = [msg(1, longer), msg(2, "bring the small van tonight", "2026-06-02T18:00:00Z")]
    assert found(rows, quoted_text=QUOTE) is None


@pytest.mark.parametrize("app", ["unknown", ""])
def test_a_message_whose_app_is_not_named_is_not_on_another_app(app):
    for body in (QUOTE, "bring the small van tonight"):
        conn = case([msg(1, body)])
        conn.execute("UPDATE threads SET app = ?", (app,))
        a = instantiate("C1", "sender", {
            "person_ids": [Y], "quoted_text": QUOTE, "channels": ["Signal"]})  # fmt: skip
        got = NearestRecordCheck().after([a], run_checks(a, conn), conn)
        if body == QUOTE:
            assert not got  # it may be the claim's own message
        else:
            assert "The record does not name its app, and the claim says Signal" in got[0].detail


def test_a_near_call_is_between_the_two_sides_and_one_call():
    hour, later = "2026-06-02T15:00:05Z", "2026-06-02T15:00:40Z"
    assert called([{**call(1, hour), "to": OTHER}]) is None  # Y and somebody else
    assert called([call(1, hour), call(2, later)]) is not None  # one call stored twice
    for two in (
        [{**call(1, hour), "s": 1}, {**call(2, later), "s": 300}],
        [call(1, hour), {**call(2, later), "way": "unknown"}],
        [call(1, hour), {**call(2, later), "way": "outgoing"}],
    ):
        assert called(two) is None


def test_a_near_record_on_another_persons_phone_is_not_between_the_two():
    near = "bring the small van tonight"
    conn = case([])
    conn.execute(
        "INSERT INTO sources VALUES ('p2','synthetic','full_extraction','file_system','g','1',"
        "NULL,NULL,NULL,'2026-05-01T00:00:00Z')"
    )
    conn.execute(
        "INSERT INTO devices VALUES ('dev:p2','p2','x','phone',NULL,NULL,'America/New_York')"
    )
    conn.execute("UPDATE devices SET timezone = 'America/New_York'")
    conn.executemany(
        "INSERT INTO accounts VALUES (?,'p2','x',?,'Native Messages',?,NULL)",
        [("b:own", "dev:p2", "+12125550102"), ("b:y", None, "+19195550102")],
    )
    conn.execute("INSERT INTO threads VALUES ('t2','p2','x',NULL,'Native Messages',NULL)")
    ts = "2026-06-02T15:00:05Z"
    conn.execute(
        "INSERT INTO messages (id,source_id,locator,thread_id,sender_account_id,direction,ts_utc,"
        "body) VALUES ('m:p2','p2','x','t2','b:y','incoming',?,?)",
        (ts, near),
    )
    conn.execute(
        "INSERT INTO calls (id,source_id,locator,device_id,app,from_account_id,to_account_id,"
        "direction,ts_utc,duration_s) VALUES ('c:p2','p2','x','dev:p2','Native Messages','b:y',"
        "'b:own','incoming',?,60)",
        (ts,),
    )
    both = {"person_ids": [Y, OWNER]}
    for a in (
        instantiate("C1", "record_time", {**both, "quoted_text": QUOTE, "window": JUNE_2}),
        instantiate("C1", "record_time", {**both, "channels": ["call"], "window": NOON}),
    ):
        assert not NearestRecordCheck().after([a], run_checks(a, conn), conn)


def test_the_check_has_its_own_number_since_what_it_names_changed():
    assert NearestRecordCheck.version == "1.1.10"


def test_a_record_of_two_texts_is_no_near_miss_and_leaves_none_to_name():
    """Which text it holds is open, so it is not offered to confirm, nor is a message beside it
    that would be the only one close."""
    close, far = "bring the small van tonight", "see you at the store"
    assert quoted([msg(1, close)]) is not None
    for body in (f"{close}\n‖\n{far}", f"{far}\n‖\n{close}"):
        assert quoted([msg(1, body)]) is None
        assert quoted([msg(1, body), msg(2, close)]) is None
    # nor do words that run from one text into the next make one
    assert quoted([msg(1, "bring the big\n‖\nvan tonight")]) is None
    # one whose texts are both unlike the claim's changes nothing
    r = quoted([msg(1, close), msg(2, f"{far}\n‖\nwho is this")])
    assert r is not None and r.record_ids == ("msg:1",)
    # the claim's exact words in one of two texts, at another time
    lone, both = msg(1, QUOTE, LATER, to=None), f"{QUOTE}\n‖\n{far}"
    assert quoted([lone]) is not None
    assert quoted([msg(1, both, LATER, to=None)]) is None
    assert quoted([lone, msg(2, both, LATER, to=None)]) is None


@pytest.mark.parametrize(("kind", "named"), [("answered", True), ("open", False)])
def test_a_near_call_of_two_lengths_above_0_fits_a_claim_that_it_was_answered(kind, named):
    """Two lengths above 0 agree that the call was answered; a claim of its length stays open."""
    rows = [{**call(1, "2026-06-02T15:00:30Z"), "s": None}]

    def near(length: tuple[int, int]):  # noqa: ANN202
        conn = case(rows)
        conn.execute("UPDATE devices SET timezone = 'America/New_York'")
        lengths = {"answered": [], "open": [], kind: ["call:1"]}
        payload = json.dumps({"calls_with_two_lengths": lengths})
        conn.execute("DELETE FROM source_coverage")
        conn.execute(
            "INSERT INTO source_coverage (source_id, importer, importer_version, payload_json)"
            " SELECT id, 'ufdr', '1', ? FROM sources LIMIT 1",
            (payload,),
        )
        a = instantiate("C1", "record_time", {
            "person_ids": [Y, OWNER], "channels": ["call"], "window": NOON, "duration_s": length,
        })  # fmt: skip
        return NearestRecordCheck().after([a], run_checks(a, conn), conn)

    got = near((1, 86_400))
    assert bool(got) is named
    assert not named or "One call is close: call:1" in got[0].detail
    assert near((60, 90)) == []
