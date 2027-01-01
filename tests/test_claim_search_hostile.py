"""What a model writes in a claim search never raises, hangs or prints two ways: each fault found by
feeding the step broken replies, beside the nearest input that goes through. Made-up phone only.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from datetime import datetime
from pathlib import Path

import pytest

from core.audit import claim_search as cs
from core.audit._llm_json import MAX_OUTPUT_CHARS, load_prompt
from core.audit.claim_answer import AnswerCheck, ClaimAnswer
from core.audit.record_search import MAX_EITHER, RecordSearch, SearchError
from core.contracts import Claim, ClaimStatus, ClaimType
from tests.fake_model import FakeModel
from tests.test_claim_search_checks import NOOR, OTTO, VERA, Phone, part, used

WHEN = "At 10:00 a.m. on March 4, 2026, QUILL called NOOR."


# ---------------------------------------------------------------- the reply


def _run(p: Phone, claim: str, *replies: str) -> tuple[cs.Outcome, cs.Outcome]:
    """One claim's search, stored and logged, and the same again from its stored replies."""
    p.conn.commit()
    p.conn.execute("PRAGMA foreign_keys = OFF")  # the claim's paragraph is not in the case
    c = Claim(id="C1", paragraph_id="p1", text=claim, claim_type=ClaimType.EVENT,
              status=ClaimStatus.ACCEPTED)  # fmt: skip
    p.conn.execute(
        "INSERT INTO claims (id, paragraph_id, text, claim_type, status) VALUES (?, ?, ?, ?, ?)",
        (c.id, c.paragraph_id, c.text, c.claim_type.value, c.status.value),
    )
    step = cs.ClaimSearch(FakeModel(*replies), p.conn, template=load_prompt(cs.PROMPT_FILE))
    out = step.run(p.conn, "run:1", [c])["C1"]
    calls = [r.call for r in out.rounds if r.call]
    stored = [(x.raw_output, x.outcome.value, x.error) for x in calls]
    return out, cs.replay(p.conn, c, out.marker, stored)[0]


def _same(p: Phone, a: cs.Outcome, b: cs.Outcome) -> bool:
    return [cs.round_entry(a, r) for r in a.rounds] == [
        cs.round_entry(b, r) for r in b.rounds
    ] and cs.answer_entry(p.conn, a) == cs.answer_entry(p.conn, b)


@pytest.mark.parametrize(
    "bad",
    [
        r'{"searches": [{"search": "messages", "filters": {"text": "\ud83d"}}]}',
        r'{"searches": [{"search": "\ud83d"}]}',
        r'{"searches": [{"search": "messages", "\ud83d": 1}]}',
        r'{"answer": {"parts": [{"words": "\ud83d", "finding": "open", "why": "x"}]}}',
        '{"searches": [{"search": "messages", "filters": {"text": "\ud83d"}}]}',
        "x" * (MAX_OUTPUT_CHARS + 1),  # stored cut: the same reply again must give the same reason
        '{"searches": ' + "[" * 9000 + "]" * 9000 + "}",
    ],
)
def test_a_broken_reply_is_refused_logged_and_replayed(bad):
    p = Phone()
    c = p.call("03-04 10:00")
    good = json.dumps({"answer": {"parts": [part(WHEN, "shown", c)]}})
    out, again = _run(p, WHEN, bad, good)
    assert out.outcome == "answered" and len(out.rounds) == 2
    assert out.rounds[0].kind in ("unusable", "searches")
    assert _same(p, out, again)


def test_a_whole_character_pair_goes_through():
    p = Phone()
    p.message("03-04 10:00", "done \U0001f600")
    ask = r'{"searches": [{"search": "messages", "filters": {"text": "\ud83d\ude00"}}]}'
    claim = "QUILL received a message."
    out, again = _run(p, claim, ask, json.dumps({"answer": {"parts": [part(claim, "open")]}}))
    assert out.rounds[0].kind == "searches" and out.asked[0].total == 1
    assert _same(p, out, again)


def test_no_words_of_the_claim_stand_in_two_parts():
    p = Phone()
    c = p.call("03-04 10:00")
    twice = part(WHEN, "shown", c), part("NOOR", "open")
    assert "stand in two parts: 'NOOR'" in p.refused(WHEN, *twice)
    when = part("At 10:00 a.m. on March 4, 2026, QUILL called", "shown", c)
    assert p.refused(WHEN, when, part("NOOR.", "open")) == ""
    # words the claim itself holds twice have two places
    claim = "NOOR called NOOR"
    assert p.refused(claim, *[part(w, "open") for w in ("NOOR", "called", "NOOR")]) == ""


# ---------------------------------------------------------------- odd words, dates and numbers


@pytest.mark.parametrize("zone", ["unknown", "America", "../x", "\x00", "UTC"])
def test_a_confirm_names_one_thing_and_no_stray_zone(zone):
    p = Phone()
    c = p.call("03-04 10:00")
    who = {"account": f"Phone {NOOR}", "person": "NOOR", "because": "See the call."}
    assert p.refused(WHEN, part(WHEN, "confirm", c, confirm=who)) == ""
    got = p.refused(WHEN, part(WHEN, "confirm", c, confirm={**who, "zone": zone}))
    assert "names either an account and a person or a phone and a zone" in got


def test_letters_a_pattern_takes_for_plain_ones_do_not_raise():
    p = Phone()
    m = p.message("03-04 10:00", "\u017fat 9pm, or \u017funday")
    for day, ok in (("March 4, 2026", True), ("\u017feptember 4, 2026", False)):
        claim = f"QUILL received a message on {day}."
        got = p.refused(claim, part(claim, "shown", (m, "9pm")))
        assert (got == "") is ok and (ok or "no record it rests on is dated" in got)
    s = used(p, "messages", **{"from": NOOR})
    for n, ok in (("one", True), ("f\u0131ve", False), ("s\u0130x", False)):
        claim = f"NOOR sent QUILL {n} messages."
        got = p.refused(claim, part(claim, "shown", (m, "9pm"), searches=[s]))
        assert (got == "") is ok and (ok or "the claim counts" in got)


@pytest.mark.parametrize(
    ("month", "refused"), [("March 0000", True), ("December 9999", True), ("March 2026", False)]
)
def test_a_month_no_date_can_hold_is_no_period(month, refused):
    p = Phone()
    p.message("02-01 12:00", "hi")
    p.message("04-20 12:00", "hi")
    days = {"app": "SMS", "after": "2026-03-01", "before": "2026-03-31"}
    claim = f"There were no messages in {month}."
    got = p.refused(claim, part(claim, "shown", searches=[used(p, "messages", **days)]))
    assert ("the claim names no period" in got) is refused and bool(got) is refused


def test_a_count_of_more_digits_than_python_reads_raises_nothing():
    p = Phone()
    m = p.message("03-04 10:00", "hi")
    p.message("03-04 10:05", "hi again")
    s = used(p, "messages", **{"from": NOOR})
    for n, ok in (("1", True), ("9" * 4500, False)):  # more than claimed differs, fewer is open
        claim = f"NOOR sent {n} messages."
        got = p.refused(claim, part(claim, "differs", (m, "hi"), searches=[s]))
        assert not ok or got == ""  # a number this long reads as a phone number, not a count


def test_records_with_impossible_times_and_lengths_do_not_raise():
    p = Phone()
    good, early, late = (p.call(f"03-04 1{h}:00") for h in range(3))
    p.conn.execute(
        "UPDATE calls SET ts_utc = '0001-01-01T00:00:00Z', ts_raw = '1/1/0001' WHERE id = ?",
        (early,),
    )
    p.conn.execute("UPDATE calls SET ts_utc = '9999-12-31T23:59:59Z' WHERE id = ?", (late,))
    for seconds in (2**63 - 1, -5, 60):
        p.conn.execute("UPDATE calls SET duration_s = ? WHERE id = ?", (seconds, good))
        assert p.refused(WHEN, part(WHEN, "shown", good)) == ""
    s = RecordSearch(p.conn)
    s.overview()
    assert "time unknown (source shows '1/1/0001')" in s.run("calls", {}).text
    assert s.run("calls", {"after": "2026-03-01", "before": "2026-03-31"}).total == 1


# ---------------------------------------------------------------- slowness


def test_a_search_for_too_many_choices_is_refused():
    p = Phone()
    p.message("03-04 10:00", "van and (glass")
    s = RecordSearch(p.conn)
    many = [f"w{n}" for n in range(MAX_EITHER)]
    assert s.run("messages", {"text": "|".join((*many[1:], "van"))}).total == 1
    assert s.run("messages", {"text": "van|" * 5000}).total == 1  # one choice, written often
    for search in ("messages", "contacts"):
        with pytest.raises(SearchError, match="at most 100"):
            s.run(search, {"text": "|".join((*many, "van"))})
    # each still at the start of a word, and marks anywhere
    found = {"lass": 0, "x|lass": 0, "x|va": 1, "(gl": 1, "x|(": 1, "a.d": 0}
    assert {t: s.run("messages", {"text": t}).total for t in found} == found


def test_a_record_is_read_once_for_all_the_parts_that_rest_on_it(monkeypatch):
    p = Phone()
    for n in range(30):
        p.message(f"03-04 10:{n:02}", f"note {n}")
    check, lines = AnswerCheck(p.conn), []
    line = check.search.line
    monkeypatch.setattr(check.search, "line", lambda i: lines.append(i) or line(i))
    claim = ", ".join(f'"note {n}"' for n in range(10))
    s = [used(p, "messages")]
    parts = [part(f'"note {n}"', "shown", searches=s) for n in range(10)]
    assert check.problems(claim, ClaimAnswer.model_validate({"parts": parts})) == []
    assert len(lines) == 30


# ---------------------------------------------------------------- the same text every time


def test_a_quote_does_not_run_from_one_record_into_the_next():
    """The records of a search are a set: which one stood next changed from run to run."""
    p = Phone()
    p.message("03-04 10:00", "the brass")
    p.message("03-04 10:01", "lamp is here")
    s = [used(p, "messages")]
    for quote, ok in (("the brass", True), ("lamp is here", True), ("the brass msg p1 2", False),
                      ("lamp is here msg p1 1", False)):  # fmt: skip
        claim = f'NOOR sent "{quote}".'
        assert (p.refused(claim, part(claim, "shown", searches=s)) == "") is ok, quote


def _two_far_sides(both: bool) -> str:
    """A chat of two people, neither the phone's own, and one message that names no side."""
    p = Phone()
    for n, far in enumerate((NOOR, OTTO) if both else (NOOR, NOOR)):
        m = p.message(f"03-04 10:0{n}", "hi", far=far)
        p.conn.execute("DELETE FROM message_recipients WHERE message_id = ?", (m,))
        p.conn.execute("UPDATE messages SET thread_id = ? WHERE id = ?", (f"th:SMS:{NOOR}", m))
    p.conn.execute("UPDATE messages SET sender_account_id = NULL WHERE id = ?", (m,))
    if both:  # OTTO is named by the first message's recipient alone
        p.conn.execute(
            "INSERT INTO message_recipients VALUES ('msg:p1:1', ?, NULL)", (f"acc:SMS:{OTTO}",)
        )
    return RecordSearch(p.conn).run("people", {}).text


def test_people_never_picks_one_of_two_sides_a_record_does_not_name():
    text = _two_far_sides(both=True)
    assert "1 SMS messages with (other side not in the record)" in text
    assert f"2 SMS messages with SMS {NOOR}" in _two_far_sides(both=False)
    assert VERA not in text


def test_a_refusal_reads_the_same_in_every_process():
    code = (
        "from core.audit import claim_search as cs\n"
        "p = {'finding': 'open', 'why': 'a'}\n"
        "a = cs.ClaimAnswer.model_validate({'parts': [{**p, 'words': w} for w in"
        " ('aab', 'aba', 'baa', 'abb')]})\n"
        "print(cs.loggable([\"'aab'aba'baa'abb'aab'\"], 'x', a))\n"
    )
    root = Path(__file__).parents[1]
    said = {
        subprocess.run(  # noqa: S603
            [sys.executable, "-c", code],
            env={**os.environ, "PYTHONHASHSEED": str(seed), "PYTHONPATH": str(root)},
            cwd=root, capture_output=True, text=True, check=True,
        ).stdout
        for seed in range(6)
    }  # fmt: skip
    assert len(said) == 1


def test_the_same_day_filter_works_at_both_ends_of_the_calendar():
    p = Phone()
    p.message("03-04 10:00", "hi")
    s = RecordSearch(p.conn)
    whole = {"after": "0001-01-01", "before": f"{datetime.max:%Y}-12-30"}
    assert s.run("messages", whole).total == 1
    with pytest.raises(SearchError):
        s.run("messages", {"after": "0000-01-01"})
