"""A curated report and a larger file of one phone, written by two tools that name apps their own
way.

AXIOM calls a phone's text messages "SMS" and its call log "Phone"; a UFDR of the same phone calls
them "Native Messages" and gives its calls no app. A text that is in the report was listed as "not
in the report", and the report's own copy as "not found in the larger source" (bug hunt find I38).
The same with any app two tools name differently ("Kik", "Kik Messenger").

A phone's own messages, and its own calls, are now one app here, whatever a tool calls them. A
message or a call that only the app's name keeps from being a report's record is "may be in the
report", never left out of it. Every name, number and message is invented."""

import random
import re
import sqlite3
from collections import Counter
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from html import unescape

import pytest

from core.audit.invariants import check_report_text
from core.report.html import render_report
from core.report.paired import not_found
from core.selection.paired import Pair, Rec, match, near_claim, pairs
from tests.test_paired_selection import (  # noqa: F401 - fixtures
    _screen,
    _the_pair,
    built,
    conn,
    db,
    files,
    small,
)

T = datetime(2026, 3, 13, 15, 45, tzinfo=UTC)


def _rename(case: sqlite3.Connection, **apps: str) -> None:
    """The small pair's larger file as another tool writes it: its apps by other names."""
    with case:
        for old, new in apps.items():
            for table in ("threads", "accounts", "calls"):
                case.execute(
                    f"UPDATE {table} SET app = ? WHERE source_id = 'pair02full' AND app = ?",  # noqa: S608
                    (new, old),
                )


def _states(p: Pair) -> tuple[object, ...]:
    return (
        [(m.record.id, m.state, m.candidates) for m in p.matches],
        p.full_state,
        p.may_be_why,
        p.listed,
    )


# ---------------------------------------------------------------- a phone's own messages and calls


@pytest.mark.parametrize(
    ("texts", "calls"),
    [("Native Messages", "unknown"), ("Messages", ""), ("iMessage", "Phone"), ("unknown", "Calls")],
)
def test_a_phones_own_messages_and_calls_are_found_under_any_name(
    small,  # noqa: F811
    texts: str,
    calls: str,
) -> None:
    was = _the_pair(small)
    assert was.count("message", "matched") == 3 and was.count("call", "matched") == 1
    _rename(small, SMS=texts, Phone=calls)
    p = _the_pair(small)
    assert _states(p) == _states(was)
    # what the report left out is listed as before: a reply, a WhatsApp message and a call
    left = {r.text for k in ("message", "call") for r in p.left_out(k)}
    assert left == {"which one", "the red one", "done", "running late", ""}


@pytest.mark.parametrize("written", ["+12125550122", "+1 (212) 555-0122", "2125550122"])
def test_the_phones_own_number_pairs_the_files_under_any_name(small, written: str) -> None:  # noqa: F811
    """The phone's number is the only account both files list: the page said that no larger file
    lists an account of the phone."""
    _rename(small, SMS="Native Messages", Phone="unknown")
    with small:
        small.execute("UPDATE accounts SET device_id = NULL WHERE app NOT IN"
                      " ('SMS', 'Phone', 'Native Messages', 'unknown')")  # fmt: skip
        small.execute("UPDATE accounts SET device_id = NULL WHERE app = 'unknown'")
        small.execute("UPDATE accounts SET identifier = ? WHERE source_id = 'pair02full'"
                      " AND device_id IS NOT NULL", (written,))  # fmt: skip
    assert set(_the_pair(small).basis) == {"SMS +12125550122", "Phone +12125550122"}
    with small:
        small.execute("UPDATE accounts SET identifier = '+12125550199' WHERE device_id IS NOT NULL"
                      " AND source_id = 'pair02full'")  # fmt: skip
    ps, unpaired, _ = pairs(small)
    assert ps == [] and [s.id for s in unpaired] == ["pair02"]


# ---------------------------------------------------------------- any other app


def _rec(rid: str, app: str, text: str = "see you at nine", *, kind: str = "message",
         at: datetime | None = T, way: str = "incoming", **kw) -> Rec:  # fmt: skip
    return Rec(rid, kind, "s", rid, app, way, at, None, text, None, **kw)


def _one(report: Rec, full: Rec) -> tuple[str, tuple[str, ...], str, str | None]:
    (m,), state, why = match([report], [full])
    return m.state, m.candidates, state[full.id], why.get(full.id)


@pytest.mark.parametrize(
    ("report", "full"),
    [
        (_rec("r", "Kik"), _rec("f", "Kik Messenger")),
        (_rec("r", "Kik"), _rec("f", "Kik Messenger", at=T + timedelta(seconds=59))),
        (_rec("r", "Facebook Messenger", way="unknown"), _rec("f", "Messenger")),
        (_rec("r", "Kik", at=None), _rec("f", "Kik Messenger")),
        (_rec("r", "Kik", ""), _rec("f", "Kik Messenger", "")),  # a picture with no words
        (_rec("r", "SMS"), _rec("f", "WhatsApp Messages")),  # never the phone's own
        (_rec("r", "WhatsApp", "", kind="call", duration_s=60),
         _rec("f", "Unspecified App Call", "", kind="call", duration_s=60)),
        (_rec("r", "WhatsApp", "", kind="call", two_lengths=True),
         _rec("f", "Unspecified App Call", "", kind="call", duration_s=60)),
    ],
)  # fmt: skip
def test_a_record_only_the_apps_name_tells_apart_is_never_left_out(report: Rec, full: Rec) -> None:
    assert _one(report, full) == ("unmatched", ("f",), "may_be", "other_app")


@pytest.mark.parametrize(
    ("report", "full"),
    [
        (_rec("r", "Kik"), _rec("f", "Kik Messenger", "see you at ten")),
        (_rec("r", "Kik"), _rec("f", "Kik Messenger", at=T + timedelta(seconds=61))),
        (_rec("r", "Kik"), _rec("f", "Kik Messenger", way="outgoing")),
        (_rec("r", "WhatsApp", "", kind="call", duration_s=60),
         _rec("f", "Unspecified App Call", "", kind="call", duration_s=61)),
    ],
)  # fmt: skip
def test_other_words_another_time_way_or_length_are_another_record(report: Rec, full: Rec) -> None:
    assert _one(report, full) == ("unmatched", (), "not_in_report", None)


def test_the_same_words_sent_on_two_apps_stay_two_messages() -> None:
    """The report holds the WhatsApp message and leaves out the one on Signal: that is a finding,
    and the app's name does not take it away."""
    ms, state, _ = match([_rec("r", "WhatsApp")], [_rec("f1", "WhatsApp"), _rec("f2", "Signal")])
    assert [m.state for m in ms] == ["matched"]
    assert state == {"f1": "in_report", "f2": "not_in_report"}
    # nor is a message found already taken for another record of the report
    ms, state, _ = match([_rec("r1", "WhatsApp"), _rec("r2", "Kik")], [_rec("f", "WhatsApp")])
    assert [(m.state, m.candidates) for m in ms] == [("matched", ("f",)), ("unmatched", ())]
    assert state == {"f": "in_report"}


def test_a_message_of_no_named_app_may_be_one_already_found() -> None:
    """An iPhone's file holds some Telegram messages twice, once with no app named (the iOS 15
    practice phone). The second copy was said to be left out of a report that holds the first."""
    report, full = [_rec("r", "Telegram")], [_rec("f1", "Telegram"), _rec("f2", "unknown")]
    ms, state, why = match(report, full)
    assert [(m.state, m.candidates) for m in ms] == [("matched", ("f1",))]
    assert state == {"f1": "in_report", "f2": "may_be"} and why == {"f2": "other_app"}
    # and where it is the report that does not name the app
    report, full = [_rec("r", "unknown")], [_rec("f1", "unknown"), _rec("f2", "Telegram")]
    assert match(report, full)[1] == {"f1": "in_report", "f2": "may_be"}
    # other words, another minute, or a call: a phone's own call log is what "unknown" names
    for f in (
        _rec("f2", "unknown", "ok"),
        _rec("f2", "unknown", at=T + timedelta(seconds=61)),
        _rec("f2", "unknown", way="outgoing"),
    ):
        assert match([_rec("r", "Telegram")], [_rec("f1", "Telegram"), f])[1]["f2"] == (
            "not_in_report"
        )
    calls = [_rec(i, a, "", kind="call", duration_s=60) for i, a in (("f1", "Line"), ("f2", ""))]
    assert match([replace(calls[0], id="r")], calls)[1] == {
        "f1": "in_report",
        "f2": "not_in_report",
    }


def test_what_is_near_a_record_not_found_may_be_in_the_report_on_the_other_name_too() -> None:
    """A tool prints "[photo]" where the other prints nothing, and the two name the app
    differently: the photo's record was said to be left out. The words both hold show that the
    names may be one app's."""
    report = [_rec("r1", "Kik"), _rec("r2", "Kik", "[photo]", at=T + timedelta(minutes=5))]
    full = [
        _rec("f1", "Kik Messenger"),
        _rec("f2", "Kik Messenger", "", at=T + timedelta(minutes=5)),
        _rec("back", "Kik Messenger", "ok", at=T + timedelta(minutes=6), way="outgoing"),
        _rec("later", "Kik Messenger", "at the door", at=T + timedelta(hours=3)),
        _rec("else", "Signal", "at the door", at=T + timedelta(minutes=5)),
    ]
    ms, state, why = match(report, full)
    assert [(m.state, m.candidates) for m in ms] == [("unmatched", ("f1",)), ("unmatched", ())]
    assert {i for i, s in state.items() if s == "may_be"} == {"f1", "f2"}
    assert why == {"f1": "other_app", "f2": "other_app"}
    # the larger source has an app of the report's own name: the other name is another app's
    _, state, _ = match(report, [*full, _rec("f3", "Kik", "ok", at=T + timedelta(hours=9))])
    assert {i for i, s in state.items() if s == "may_be"} == {"f1"}


def _like(r: Rec, f: Rec) -> bool:
    """The same message or call but for its app: words or length, direction, and a minute."""
    ways = {r.direction, f.direction}
    return (
        r.kind == f.kind
        and (r.text, r.duration_s) == (f.text, f.duration_s)
        and (len(ways) == 1 or "unknown" in ways)
        and (r.ts is None or f.ts is None or abs(r.ts - f.ts) <= timedelta(seconds=60))
    )


def test_on_random_files_nothing_only_the_apps_name_tells_apart_is_said_to_be_left_out() -> None:
    """Every pair of records is tried here. Two names of the phone's own app read as one, and a
    record on an app of another name is "not in the report" only when every record of the report
    like it was found on its own app."""
    rng = random.Random(20261230)  # noqa: S311 - a seeded sample, not a secret
    own, others = ("SMS", "Native Messages", "Messages", "unknown", ""), ("Kik", "Kik Messenger")
    nameless = {"unknown", ""}
    seen: Counter[str] = Counter()
    for _ in range(600):

        def some(source: str, n: int) -> list[Rec]:
            return [
                _rec(f"{source}{i}", rng.choice((*own, *others)), rng.choice(("ok", "see you", "")),
                     at=None if rng.random() < 0.05 else T + timedelta(
                         seconds=rng.choice((0, 30, 61, 5000, 9000, 20000))),
                     way=rng.choice(("incoming", "outgoing", "unknown")))
                for i in range(n)
            ]  # fmt: skip

        report, full = some("r", rng.randint(0, 5)), some("f", rng.randint(1, 8))
        ms, state, why = match(report, full)
        for f in full:
            like = [m for m in ms if _like(m.record, f)]
            seen[why.get(f.id) or state[f.id]] += 1
            if state[f.id] == "not_in_report":
                assert not any(m.state == "unmatched" for m in like)
                assert not any({m.record.app, f.app} & nameless for m in like)
                assert not any(m.record.app == f.app or {m.record.app, f.app} <= {*own}
                               for m in like)  # fmt: skip
            if why.get(f.id) == "other_app":
                assert any(m.state == "unmatched" for m in ms) or any(
                    {m.record.app, f.app} & nameless for m in like
                )
        one = [replace(r, app="SMS") if r.app in {*own} - nameless else r for r in (*report, *full)]
        assert match(one[: len(report)], one[len(report) :])[1:] == (state, why)
    assert min(seen[k] for k in ("in_report", "ambiguous", "near_unmatched", "other_app",
                                 "not_in_report")) > 100, seen  # fmt: skip


def test_an_app_of_another_name_is_not_called_the_claims_own_conversation(small) -> None:  # noqa: F811
    p = _the_pair(small)
    m = next(m for m in p.matches if m.record.app == "WhatsApp" and m.state == "matched")
    here = {x.record.id: x for x in p.matches}
    near = near_claim(p, "c", "C01", [m.record.id], here)
    own = p.full_records[m.candidates[0]].thread_id
    assert [g.has_anchor for g in near.groups if g.thread_id == own] == [True]
    here[m.record.id] = replace(m, state="unmatched")
    near = near_claim(p, "c", "C01", [m.record.id], here)
    assert near.groups and not any(g.has_anchor for g in near.groups)


# ---------------------------------------------------------------- what the report and the page say


def _plain(html: str) -> str:
    return " ".join(unescape(re.sub(r"<[^>]+>", "", html)).split())


def test_the_report_and_the_page_say_the_app_has_another_name(db, conn) -> None:  # noqa: F811
    was = _the_pair(conn)
    tid, n = conn.execute(
        "SELECT thread_id, COUNT(*) FROM messages m JOIN threads t ON t.id = m.thread_id"
        " WHERE m.source_id = 'item1full' AND t.app = 'WhatsApp' GROUP BY 1 ORDER BY 2, 1 LIMIT 1"
    ).fetchone()
    with conn:
        conn.execute("UPDATE threads SET app = 'WhatsApp Messenger' WHERE id = ?", (tid,))
    p = _the_pair(conn)
    there = {r.id for r in p.full_records.values() if r.thread_id == tid}
    assert len(there) == n and p.listed and not there & {r.id for r in p.left_out("message")}
    assert {p.may_be_why[i] for i in there} == {"other_app"}
    assert {r.id for r in p.left_out("message")} == {r.id for r in was.left_out("message")}
    report, page = render_report(conn), _screen(db)
    check_report_text(report)
    check_report_text(page)
    why = "under another app name, since two tools can name one app differently or not name it."
    assert f"Also not counted: {n} records that may be in the report {why}" in _plain(report)
    assert f"{n} records may be in the report {why}" in _plain(page)
    words = next(m for m in p.matches if m.candidates and set(m.candidates) & there)
    it = "but a message with the same words on WhatsApp Messenger may be it."
    assert (f"{words.record.text}: not found on WhatsApp in the larger source, {it}") in _plain(
        report
    )
    assert f"“{words.record.text}”: not found on WhatsApp, {it}" in _plain(page)


def test_each_kind_of_record_not_found_is_named_for_what_it_is(small) -> None:  # noqa: F811
    with small:
        small.execute("UPDATE messages SET body = '' WHERE body = 'ok'")
        small.execute("UPDATE calls SET app = 'WhatsApp' WHERE source_id = 'pair02'")
    _rename(small, WhatsApp="WhatsApp Messenger", Phone="Unspecified App Call")
    p = _the_pair(small)
    lost = [m for m in p.matches if m.state == "unmatched"]
    said = [_plain(not_found(m, p)) for m in lost]
    assert (
        "not found on WhatsApp, but a message with no text on WhatsApp Messenger may be it" in said
    )
    assert "not found on WhatsApp, but a call on Unspecified App Call may be it" in said
    # two that may be it, and apps no tool named
    m = lost[0]
    two = {i: replace(p.full_records[c], id=i, app=a) for i, a, c in
           (("x", "unknown", m.candidates[0]), ("y", "Signal", m.candidates[0]))}  # fmt: skip
    p = replace(p, full_records=two)
    m = replace(m, candidates=("x", "y"), record=replace(m.record, app="", text="ok"))
    assert _plain(not_found(m, p)) == (
        "not found on its app, but 2 messages with the same words on Signal or an app without a "
        "name may be it"
    )
