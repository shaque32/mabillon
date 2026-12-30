"""The citation tracer reads what a check says of accounts, their users and the calls and messages
its own search passed over, against the stored rows (eval/fidelity/check_accounts.py). Each case is
made up. Each planted fault changes one fact of a true line."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Callable
from pathlib import Path

import pytest

from core.contracts import CheckResult
from eval.fidelity.check_statements import Statements
from tests.checks.helpers import check
from tests.test_people_accounts_calls import (
    DIAZ,
    HIS,
    MINE,
    NUM,
    ORLOV,
    REYES,
    SPARE,
    WORDS,
    called,
    case,
    one,
    texted,
)  # fmt: skip

NOON, LATER, OTHER_DAY = (f"2026-06-{x}Z" for x in ("02T16:00:00", "02T17:00:00", "09T16:00:00"))
Made = tuple[sqlite3.Connection, CheckResult, dict]
ASKED = f"On June 2, 2026, {NUM} called Item 1."
WINDOW = {"start_utc": "2026-06-02T04:00:00Z", "end_utc": "2026-06-03T03:59:59.999999Z"}


def _sent(name: str, msgs: tuple, said: str = WORDS, no: str | None = None, **more) -> Made:
    conn = case(msgs, **more)
    if no:
        conn.execute(
            "INSERT INTO identity_links VALUES ('l:no', ?, ?, 'rejected', 'inferred', 't',"
            " 'expert:test', '2026-12-01T00:00:00Z')",
            (f"a:p1:Viber:{no}", REYES),
        )
    got = texted(conn, REYES, DIAZ, said)[1]
    return conn, one(got, name), {"quoted_text": said, "window": WINDOW}


def _call(name: str, calls: tuple, text: str = ASKED, claimed: dict | None = None, **more) -> Made:
    conn = case(calls=calls, **more)
    got = called(conn, text, **(claimed or {}))[1]
    return conn, one(got, name), {"device_ids": ["dev:p1"], "window": WINDOW}


def _handles(*idents: str, app: str = "Telegram") -> Made:
    conn = case()
    for k, x in enumerate(idents):
        conn.execute(
            "INSERT INTO accounts VALUES (?, 'p1', ?, NULL, ?, ?, NULL)", (f"a:{k}", str(k), app, x)
        )
    return conn, check(conn, "same_account", handles=[*idents], channels=[app]), {}


FROM_SPARE = (("msg:p1:1", SPARE, MINE, NOON, WORDS), ("msg:p1:2", HIS, MINE, OTHER_DAY, WORDS))
LONGER = (("msg:p1:1", SPARE, MINE, NOON, WORDS + " home now"), FROM_SPARE[1])
TWO = {"accounts": [], "duration": {"as_written": "two minutes"}}
LASTED = f"On June 2, 2026, Item 1 had a call with {NUM} that lasted two minutes."
OUT = ("call:p1:o", MINE, HIS, "2026-06-02T15:00:00Z", 30)  # the one call on Item 1's own log
MADE: dict[str, Callable[[], Made]] = {
    "possible": lambda: _sent("time", FROM_SPARE),
    "longer": lambda: _sent("time", LONGER),
    "inside": lambda: _sent("sender", LONGER),
    "rejected": lambda: _sent("sender", FROM_SPARE, no=SPARE),
    "no side": lambda: _sent("time", (("msg:p1:1", SPARE, MINE, NOON, WORDS),), no=SPARE),
    "two users": lambda: _sent(
        "sender", (("msg:p1:1", HIS, MINE, NOON, WORDS),), links={HIS: (REYES, ORLOV)}
    ),
    "nobody": lambda: _sent(
        "sender", (("msg:p1:1", MINE, HIS, NOON, WORDS),), owner=None
    ),
    "emoji": lambda: _sent("sender", (("msg:p1:1", HIS, MINE, NOON, "👍 not now"),), "👍"),
    "other app": lambda: _call(
        "caller", (OUT, ("call:p1:a", HIS, MINE, NOON, 125, "WhatsApp"))
    ),
    "other phone": lambda: _call(
        "caller", (OUT, ("call:p2:a", HIS, MINE, NOON, 125)), second_phone=True
    ),
    "a side": lambda: _call(
        "caller", (OUT, ("call:p1:a", None, MINE, NOON, 125, "WhatsApp", "incoming"))
    ),
    "length": lambda: _call("time", (("call:p1:a", MINE, HIS, NOON, 40),), LASTED, TWO),
    "own id": lambda: _handles("marcus_r", "reyes.m"),
    "one account": lambda: _handles("marcus_r", "Marcus_R"),
}  # fmt: skip
PLANTED = [
    ("possible", f"viber {SPARE} to anyone", f"viber {HIS} to anyone"),
    ("possible", "The message msg:p1:1", "The message msg:p1:2"),
    ("longer", "home now'", "home soon'"),
    ("inside", "home now'", "home soon'"),
    ("rejected", f"from viber {SPARE} to {REYES} was", f"from viber {SPARE} to {ORLOV} was"),
    ("rejected", f"from viber {SPARE} to {REYES} was", f"from viber {HIS} to {REYES} was"),
    ("no side", "1 message with the words", "9 messages with the words"),
    ("two users", "has 2 confirmed users", "has 3 confirmed users"),
    ("two users", f"{ORLOV} and {REYES}", f"{DIAZ} and {REYES}"),
    ("two users", f"viber {HIS} has", f"viber {MINE} has"),
    ("nobody", f"viber {MINE} is a phone's", f"viber {HIS} is a phone's"),
    ("emoji", "'👍 not now'", "'👍 now'"),
    ("other app", "on WhatsApp in p1", "on Viber in p1"),
    ("other app", "on WhatsApp in p1", "on the call log in p1"),
    ("other app", "in p1 at", "in p2 at"),
    ("other app", "125 s", "126 s"),
    ("other app", "logged 'incoming'", "logged 'outgoing'"),
    ("other app", f"a:p1:unknown:{HIS} placed it", "the phone placed it"),
    ("other phone", "in p2 at", "in p1 at"),
    ("other phone", "A call in the log of a phone the claim does not name", "A call on another app,"
     " or one that names several people,"),
    ("a side", "names only the phone's own side", "names neither side"),
    ("a side", "names only the phone's own side", "names several people on one side, of whom only"
     " the first is stored"),
    ("length", "outside 120 to 179 s", "outside 30 to 179 s"),
    ("length", "40 s", "41 s"),
    ("own id", "account identifier in p1", "account identifier in p2"),
    ("own id", "-> telegram marcus_r (", "-> telegram reyes.m ("),
    ("one account", "they differ only in capital letters or an @ sign", "they are two addresses,"
     " which one user can hold together"),
]  # fmt: skip


def _read(tmp: Path, conn: sqlite3.Connection, detail: str, r: CheckResult, params: dict) -> list:
    conn.commit()
    with sqlite3.connect(tmp / "case.db") as copy:
        conn.backup(copy)
    copy.close()
    s = Statements(tmp / "case.db")
    s.check(r.check_name, detail, r.searched, list(r.record_ids), params)
    s.close()
    return [x for _, x in s.bad]


@pytest.mark.parametrize("name", MADE)
def test_a_true_line_is_read(tmp_path, name) -> None:
    conn, r, params = MADE[name]()
    assert _read(tmp_path, conn, r.detail, r, params) == [], json.dumps(r.detail)


@pytest.mark.parametrize(("name", "old", "new"), PLANTED)
def test_a_changed_fact_is_named(tmp_path, name, old, new) -> None:
    conn, r, params = MADE[name]()
    assert old in r.detail, r.detail
    assert _read(tmp_path, conn, r.detail.replace(old, new), r, params)


def test_a_length_belongs_to_the_call_it_stands_beside(tmp_path) -> None:
    """Not to the last call of the sentence before."""
    calls = (("call:p1:a", MINE, HIS, NOON, 40), ("call:p1:b", MINE, HIS, LATER, 50))
    conn, r, params = _call("time", calls)
    said = "Calls so far: call:p1:a at 2026-06-02 12:00:00 EDT. Then: call:p1:b at 2026-06-02"
    assert _read(tmp_path, conn, f"{said} 13:00:00 EDT, 50 s.", r, params) == []
    assert _read(tmp_path, conn, f"{said} 13:00:00 EDT, 40 s.", r, params)
