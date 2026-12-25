"""What a claim's checks almost matched (eval/fidelity/near_misses.py, check_near.py).

A near miss asks an expert to contradict a claim, so the tracer works each of its sentences out
again from the stored rows. The block is written here as the app draws it (ui/pages.py
`_near_miss_card`, #391); that the app's own read clean is held on the pages of three public
phones (docs/changelog/)."""

from __future__ import annotations

import json
import re
import shutil
import sqlite3
from datetime import UTC, datetime

import pytest

from eval.fidelity import trace_citations as tc
from eval.fidelity.case_words import Assumption, Check, Verdict
from eval.fidelity.check_near import NearMiss, weekday
from eval.fidelity.claim_state import OTHER_RULE, UNTESTED
from eval.fidelity.near_misses import CLAIM_DATE, day_note, weekday_said
from eval.fidelity.read_words import PageReader
from tests.test_fidelity_reader import ZONES, _faults, case  # noqa: F401 - the audited case

QUOTE = "bring the red bag tonight"
WINDOW = {
    "raw": "On March 9, 2026, at approximately 7:58 p.m.",
    "start_utc": "2026-03-09T23:50:00Z",
    "end_utc": "2026-03-10T00:05:59.999999Z",
    "tz": "America/New_York",
}
CALLED = {
    "window": WINDOW,
    "channels": ["call", "Signal"],
    "sent_by": ["acct:p:2"],
    "device_ids": ["dev:p"],
}


@pytest.fixture
def rows(tmp_path):
    c = sqlite3.connect(tmp_path / "rows.db")
    c.executescript(
        """
        CREATE TABLE devices (id, timezone);
        CREATE TABLE accounts (id, app, identifier, device_id);
        CREATE TABLE threads (id, app);
        CREATE TABLE messages (id, source_id, thread_id, sender_account_id, direction, ts_utc,
                               ts_raw, body);
        CREATE TABLE calls (id, source_id, app, from_account_id, to_account_id, direction, ts_utc,
                            ts_raw, duration_s);
        CREATE TABLE message_services (message_id, service);
        CREATE TABLE call_kinds (call_id, kind);
        INSERT INTO devices VALUES ('dev:p', '(UTC-05:00)  New_York  (America)');
        INSERT INTO accounts VALUES ('acct:p:1', 'Signal', '+15550001', 'dev:p'),
                                    ('acct:p:2', 'Signal', '+15550002', NULL);
        INSERT INTO threads VALUES ('t', 'Signal'), ('n', 'Native Messages');
        INSERT INTO messages VALUES
            ('msg:p:1', 'p', 't', 'acct:p:2', 'incoming', '2026-03-10T00:00:00Z', 'r1',
             'Hi. Bring the blue bag tonight'),
            ('msg:p:2', 'p', 'n', NULL, 'incoming', '2026-03-10T00:00:00Z', 'r2',
             'Meet me at the shop'),
            ('msg:p:3', 'p', 't', 'acct:p:1', 'outgoing', '2026-03-12T00:00:00Z', 'r3', 'ok then'),
            ('msg:p:4', 'p', 't', 'acct:p:1', 'outgoing', '2026-03-13T00:00:00Z', 'r4', 'ok then');
        INSERT INTO message_services VALUES ('msg:p:2', 'sms');
        INSERT INTO calls VALUES
            ('call:p:1', 'p', 'Signal', 'acct:p:1', 'acct:p:2', 'outgoing',
             '2026-03-09T23:58:10Z', 'c1', 60),
            ('call:p:2', 'p', 'Signal', 'acct:p:2', 'acct:p:1', 'incoming',
             '2026-03-10T00:03:00Z', 'c2', 61),
            ('call:p:3', 'p', 'unknown', 'acct:p:1', 'acct:p:2', 'outgoing',
             '2026-03-08T23:58:20Z', 'c3', NULL),
            ('call:p:4', 'p', 'Signal', 'acct:p:1', 'acct:p:2', 'outgoing',
             '2026-03-09T23:58:40Z', 'c4', 60),
            ('call:p:5', 'p', 'Signal', NULL, 'acct:p:2', 'unknown',
             '2026-03-10T10:58:40Z', 'c5', 5);
        INSERT INTO call_kinds VALUES ('call:p:1', 'video');
        """
    )
    yield c
    c.close()


M1 = "msg:p:1 at 2026-03-09 20:00:00 EDT (printed r1)"
M2 = "msg:p:2 at 2026-03-09 20:00:00 EDT (printed r2)"
C1 = "call:p:1 at 2026-03-09 19:58:10 EDT (printed c1 (UTC epoch seconds))"
C2 = "call:p:2 at 2026-03-09 20:03:00 EDT (printed c2)"
C3 = "call:p:3 at 2026-03-08 19:58:20 EDT (printed c3)"
C4 = "call:p:4 at 2026-03-09 19:58:40 EDT (printed c4)"
C5 = "call:p:5 at 2026-03-10 06:58:40 EDT (printed c5)"


def _bad(c, params: dict, detail: str) -> list[str]:
    first = re.search(r"(?:msg|call):p:\d", detail)
    ids = [first[0]] if first else []
    return NearMiss(c, params, "Messages in p for ", detail, ids).run()


def _quoted(quote: str, *channels: str, window: dict | None = None) -> dict:
    return {"quoted_text": quote, "channels": list(channels), "window": window}


SHOP = _quoted("Meet me at the shop", "imessage")
MESSAGES = [
    (
        _quoted(QUOTE, "Signal"),
        f'None has these words. One message is close: {M1}. It says "blue" where the claim says'
        ' "red".',
        [('"blue"', '"green"'), ('"red"', '"bag"'), ("msg:p:1", "msg:p:2")],
    ),
    (
        _quoted("bring the red bag"),
        f'None has these words. One message is close: {M1}. It says "blue" where the claim says'
        ' "red". It also says "tonight", which the claim does not.',
        [
            (
                ' It also says "tonight", which the claim does not.',
                " It was sent by Signal +15550001.",
            )
        ],
    ),
    (
        _quoted("bring the blue leather bag tonight"),
        f'None has these words. One message is close: {M1}. It does not say "leather", which the'
        " claim does. It was sent by signal +15550002.",
        [('"leather"', '"bag"'), ("+15550002", "+15550001")],
    ),
    (
        SHOP,
        f"One message has these exact words: {M2}. It is on Native Messages, stored as SMS, and the"
        " claim says imessage. p recorded it as received, and names no sender.",
        [
            ("SMS", "MMS"),
            (", stored as SMS", ""),
            ("Native Messages", "Signal"),
            ("says imessage", "says sms"),
            ("received", "sent"),
            ("p recorded it as received, and names no sender", "Who sent it is not recorded"),
        ],
    ),
]
CALLS = [
    (
        f"None is in the window. One call is close: {C3}, one day earlier. p logged it as outgoing."
        " The record does not name its app, and the claim says signal. Time zone used:"
        " America/New_York, recorded in the extraction. Time as stored: c3 (2026-03-08 23:58:20"
        " UTC).",
        [
            ("one day earlier", "one hour earlier"),
            ("earlier", "later"),
            ("outgoing", "incoming"),
            ("p logged it as outgoing", "p logged it as outgoing (video)"),
            ("p logged it as outgoing", "The log does not say who placed it"),
            ("New_York", "Chicago"),
            ("c3 (2026", "c2 (2026"),
            ("23:58:20 UTC", "23:58:21 UTC"),
            ("says signal", "says whatsapp"),
            ("call:p:3", "call:p:1"),
        ],
    ),
    (
        f"One call on Signal began in the minute the claim states: {C1}. It was placed by the other"
        f" side. {C4} began in the same minute and was placed the same way, so it may be this call"
        " stored twice. 1 other such call in the claim's time range was placed as the claim says,"
        f" so the claim may mean that one: {C2}. The caller check says why it does not rule out 1"
        f" other call in the claim's time range: {C4}.",
        [
            ("on Signal", "on Kik"),
            ("1 other such", "2 other such"),
            ("rule out 1", "rule out 3"),
            (f"that one: {C2}", f"that one: {C4}"),
            (f"range: {C4}", f"range: {C5}"),
            (f"{C4} began", f"{C2} began"),
            (f"states: {C1}", f"states: {C2}"),
        ],
    ),
]


@pytest.mark.parametrize(("params", "true", "changes"), MESSAGES)
def test_what_a_message_is_said_to_differ_in_is_worked_out_again(rows, params, true, changes):
    assert _bad(rows, params, true) == []
    for a, b in changes:
        assert a in true and _bad(rows, params, true.replace(a, b, 1)), (a, b)


@pytest.mark.parametrize(("true", "changes"), CALLS)
def test_how_far_a_call_is_and_who_placed_it_are_worked_out_again(rows, true, changes):
    assert _bad(rows, CALLED, true) == []
    for a, b in changes:
        assert a in true and _bad(rows, CALLED, true.replace(a, b, 1)), (a, b)


def test_a_call_of_the_length_the_claim_gives(rows):
    said = f"One call lasting 50 to 70 s on Signal began in the minute the claim states: {C1}."
    long = {**CALLED, "duration_s": [50, 70]}
    assert _bad(rows, long, said) == []
    assert _bad(rows, CALLED, said) and _bad(rows, {**CALLED, "duration_s": [70, 90]}, said)
    assert _bad(rows, long, said.replace("c1 (UTC epoch seconds))", "c1) (no recorded length)"))


def test_words_another_message_has_too_are_not_one_messages_alone(rows):
    said = "One message has these exact words: msg:p:3 at 2026-03-11 20:00:00 EDT (printed r3)."
    assert _bad(rows, _quoted("ok then"), said) == ["msg:p:4 has them too"]
    assert _bad(rows, SHOP, "None has these words.")


def test_a_sentence_nobody_has_read_is_a_finding(rows):
    assert _bad(rows, SHOP, f"One message is close: {M2}. It was sent in a hurry.")


@pytest.mark.parametrize(
    ("raw", "said"),
    [
        ("Tuesday, April 24, 2023", "April 24, 2023 was a Monday"),
        ("Monday, April 24, 2023", None),
        ("Monday, Feb. 30, 2023", None),
        ("April 24, 2023", None),
    ],
)
def test_the_calendar_is_read_again(raw, said):
    assert weekday_said(raw) == said
    line = f"The claim says {raw}. April 24, 2023 was a Monday."
    assert (weekday({"window": {"raw": raw}}, line) == []) == (said is not None)


@pytest.mark.parametrize(
    ("raw", "at", "said"),
    [
        ("on or about March 9, 2026", "2026-03-11T03:00:00", "March 10, 2026, 1 day after the day"),
        ("On or around March 9, 2026", "2026-03-07T12:00:00", "March 7, 2026, 2 days before the"),
        ("on or about March 9, 2026", "2026-03-10T03:00:00", None),
        ("On March 9, 2026", "2026-03-12T12:00:00", None),
    ],
)
def test_a_record_from_a_day_beside_an_approximate_date(raw, at, said):
    window = {**WINDOW, "raw": raw, "start_utc": "2026-03-09T04:00:00Z"}
    window["end_utc"] = "2026-03-10T03:59:59.999999Z"
    note = day_note(window, datetime.fromisoformat(at).replace(tzinfo=UTC))
    assert (note is None) if said is None else (said in (note or ""))


# ---------------------------------------------------------------- on the claim's page

SEARCHED = f'Messages in item1 for "{QUOTE}" (verbatim).'
DETAIL = 'None has these words. It says "blue" where the claim says "red".'
DAY = "The claim says Tuesday, March 9, 2026. March 9, 2026 was a Monday."


@pytest.fixture(scope="module")
def reader(case, tmp_path_factory) -> PageReader:  # noqa: F811
    """The case with C09's checks open: one record is close on two of its parts, and the date it
    writes is no Tuesday."""
    db = tmp_path_factory.mktemp("near") / "case01.db"
    shutil.copy(case[0], db)
    r = tc.page_reader(db, ZONES)
    assert r is not None
    c = r.words.claims["C09"]
    rec = next(i for i, f in r.facts.recs.items() if f.kind == "message" and f.source == "item1")
    raw = {"raw": "Tuesday, March 9, 2026"}
    c.items.clear()
    c.assumptions[:] = [
        Assumption("a1", "identity", "Somebody sent it", True, "derived", {}, "sender"),
        Assumption("a2", "time", "It was sent then", True, "derived", {}, "record_time"),
        Assumption("a3", "time", "The date is right", True, "derived", {"window": raw}, CLAIM_DATE),
    ]
    near = ("nearest_record", "1", "inconclusive", SEARCHED, [rec], ["item1"], DETAIL)
    c.checks[:] = [
        Check("k1", "a1", *near),
        Check("k2", "a2", *near),
        Check("k3", "a3", "claim_weekday", "1", "inconclusive", "No record.", [], [], DAY),
    ]
    tail = "It contradicts the claim only once an expert confirms that the claim is about it."
    reasons = [f"Rule 1c: '{a.text}': {DETAIL} {tail}" for a in c.assumptions[:2]]
    reasons += [f"Rule 1c: 'The date is right': {DAY} {tail}"]
    c.verdict = Verdict("unproven", None, "0.11.0", reasons, {}, {}, None, None)
    return r


def test_a_near_miss_waits_for_the_expert_once(reader):
    c, s = reader.words.claims["C09"], reader.states
    assert [len(g) for g in s.near_waiting(c)] == [2, 1]
    steps = [t for p, t in s.needs(c) if p == 1]
    assert len(steps) == 2 and "found 1 record close to" in steps[0]
    lines = s.why(c)
    assert len(lines) == 2 and lines[0].startswith("Nearest record, which decides nothing until")
    assert lines[1].startswith(f"{DAY} It contradicts the claim only once")
    assert OTHER_RULE not in s.gap_lines(c)
    c.assumptions, parts = c.assumptions[2:], c.assumptions
    try:
        assert s.label(c) == UNTESTED  # the calendar searches no record
    finally:
        c.assumptions = parts


def _form(yes: str, no: str) -> str:
    return (
        "<form><input type='text' name='reason' placeholder='Reason' aria-label='Reason'><br>"
        f"<button type='submit' name='answer' value='yes'>{yes}</button> "
        f"<button type='submit' name='answer' value='no'>{no}</button></form>"
    )


def _block(rec: str) -> str:
    link = f"/selection/context?id={rec.replace(':', '%3A').replace('!', '%21')}"
    return (
        "<section class='agent' id='near-miss'><h2>Close, but not the same</h2>"
        "<ul class='proposed'><li><div><strong>Nearest record</strong></div>"
        f"<div class='muted'>Searched: {SEARCHED}</div><div>{DETAIL} <a href='{link}'>Open it</a>"
        "</div><p>Is the claim about this message?</p>"
        f"{_form('Yes, and the claim is wrong about it', 'No')}</li>"
        f"<li><div><strong>The claim's date</strong></div><div>{DAY}</div>"
        "<p>Is the claim's date wrong as written?</p>"
        f"{_form('Yes, the claim&#x27;s date is wrong as written', 'Leave open')}</li></ul>"
        "</section>"
    )


def test_the_block_of_near_misses_is_read_whole(reader):
    rec = reader.words.claims["C09"].checks[0].records[0]
    block = _block(rec)

    def said(html: str):
        page = f"<html><body><div class='v-blocks'>{html}</div></body></html>"
        return _faults(reader, "claim_C09.html", page)

    clean = said(block)
    # a page that is only the block lacks the rest of the page, and nothing in the block is unread
    assert not any(w in x[1] for x in clean for w in ("Close, but", "Nearest", "claim's date"))
    for a, b in (
        ("Close, but not the same", "The same"),
        ("about this message", "about this call"),
        ("Leave open", "No"),
        ("Yes, and the claim is wrong", "Yes, and the claim is right"),
        ("a Monday", "a Sunday"),
        ("Open it</a>", "Open it</a> It matches."),
        ("context?id=", "context?id=x"),
        ("<li><div><strong>The claim's date", "<li>Nearest record</li><li><div><strong>The date"),
    ):
        assert a in block and said(block.replace(a, b, 1)) != clean, a
    assert json.dumps(sorted(map(str, said("")))) != json.dumps(sorted(map(str, clean)))
