"""Each line a check writes about rows it holds open is read back and compared with the rows it
names: every account in it is on one of them, every count is the number of them, and what it says
of their sides, times and kind is what the case stores.

Fidelity check, 2026-12-22: on a real-size phone one line named 16 numbers, 15 of them on none of
its 4 rows, and another said rows that store both sides name no sender or no receiver. No verdict
was wrong; the examiner was told something the records do not show. Every value is invented.
"""

import random
import re
import sqlite3
from collections import Counter
from datetime import datetime as D
from typing import Any

import pytest

from core.contracts import CheckOutcome, CheckResult
from core.db import apply_schema, connect
from tests.checks.helpers import check, stipulate, window

OWNER, Y = "person:owner", "person:y"
OWN, LINKED, PLAIN, LOCAL, INTL, OTHER, FAR = (
    "a:own", "a:y", "a:y:plain", "a:y:local", "a:y:intl", "a:z", "a:far",
)  # fmt: skip
APP = "Native Messages"
ACCOUNTS = [
    (OWN, "dev:p1", "+19195550101"),
    (LINKED, None, "+19195550102"),
    (PLAIN, None, "9195550102"),  # Y's number without "+1"
    (LOCAL, None, "5550102"),  # its seven digits
    (INTL, None, "tel:+19195550102;ext=4"),  # Y's number in another form
    (OTHER, None, "+16175550123"),  # someone else
    (FAR, None, "+449195550102"),  # another country's prefix: on no row of these logs
]
APRIL_5 = window(D(2026, 4, 5), D(2026, 4, 6), "April 5, 2026")
IN, OUT, NO_TIME = "2026-04-05T15:00:00Z", "2026-04-20T15:00:00Z", None
WORDS = "meet me at the dock on Friday"


def case(rows: list[dict[str, Any]]) -> sqlite3.Connection:
    """One full extraction of the owner's phone holding these messages and calls."""
    conn = connect(":memory:")
    apply_schema(conn)
    conn.execute(
        "INSERT INTO sources VALUES ('p1', 'synthetic', 'full_extraction', 'file_system', 'f',"
        " '0', NULL, NULL, NULL, '2026-05-01T00:00:00Z')"
    )
    conn.execute(
        "INSERT INTO devices VALUES ('dev:p1', 'p1', 'x', 'phone', NULL, NULL, 'America/New_York')"
    )
    conn.executemany(f"INSERT INTO accounts VALUES (?, 'p1', 'x', ?, '{APP}', ?, NULL)", ACCOUNTS)
    conn.execute(f"INSERT INTO threads VALUES ('t1', 'p1', 'x', NULL, '{APP}', NULL)")
    ends = [
        {"id": f"{k}:{w}", "kind": k, "from": OWN, "to": LINKED, "ts": ts, "way": "outgoing"}
        for k in ("m", "c")
        for w, ts in (("start", "2026-03-01T12:00:00Z"), ("end", "2026-04-30T12:00:00Z"))
    ]
    for r in ends + rows:
        if r["kind"] == "m":
            conn.execute(
                "INSERT INTO messages (id, source_id, locator, thread_id, sender_account_id,"
                " direction, ts_utc, body) VALUES (?, 'p1', 'x', 't1', ?, ?, ?, ?)",
                (r["id"], r["from"], r["way"], r["ts"], r.get("body", "hello")),
            )
            if r["to"]:
                conn.execute("INSERT INTO message_recipients (message_id, account_id) VALUES"
                             " (?, ?)", (r["id"], r["to"]))  # fmt: skip
            if r.get("service"):
                conn.execute("INSERT INTO message_services VALUES (?, ?, 'x')",
                             (r["id"], r["service"]))  # fmt: skip
        else:
            conn.execute(
                "INSERT INTO calls (id, source_id, locator, device_id, app, from_account_id,"
                " to_account_id, direction, ts_utc, duration_s) VALUES"
                " (?, 'p1', 'x', 'dev:p1', ?, ?, ?, ?, ?, ?)",
                (r["id"], APP, r["from"], r["to"], r["way"], r["ts"], r.get("s", 300)),
            )
            if r.get("call_kind"):
                conn.execute("INSERT INTO call_kinds VALUES (?, ?, 'x')",
                             (r["id"], r["call_kind"]))  # fmt: skip
    stipulate(conn, OWNER, "Owner", "dev:p1")
    conn.execute("INSERT INTO persons VALUES (?, 'Y', 'expert:test')", (Y,))
    conn.execute(
        "INSERT INTO identity_links VALUES ('link:y', ?, ?, 'confirmed', 'confirmed', 'test',"
        " 'expert:test', '2026-10-07T00:00:00Z')",
        (LINKED, Y),
    )
    return conn


def results(conn: sqlite3.Connection) -> dict[str, CheckResult]:
    """Every check that names rows it holds open, on the claims that reach those lines."""
    both: dict[str, Any] = {"person_ids": [OWNER, Y], "window": APRIL_5}
    phone: dict[str, Any] = {**both, "device_ids": ["dev:p1"]}
    calls: dict[str, Any] = {**phone, "channels": ["call"]}
    msgs: dict[str, Any] = {**phone, "channels": [APP]}
    named: dict[str, Any] = {"account_ids": [LINKED], "device_ids": ["dev:p1"], "window": APRIL_5}
    n: dict[str, Any] = {"expected_count": 1, "count_op": "eq"}
    return {
        "absence": check(conn, "no_contact", **phone),
        "absence of calls": check(conn, "no_contact", **calls),
        "absence of voice calls": check(conn, "no_contact", call_kinds=["voice"], **calls),
        "absence of calls Y placed": check(conn, "no_contact", called_by=[Y], **calls),
        "absence of sms": check(conn, "no_contact", **{**phone, "channels": ["sms"]}),
        "count": check(conn, "message_count", **msgs, **n),
        "count of sms": check(conn, "message_count", **{**phone, "channels": ["sms"]}, **n),
        "count sent by Y": check(conn, "message_count", sent_by=[Y], **msgs, **n),
        "count of calls": check(conn, "message_count", **calls, **n),
        "count of voice calls": check(conn, "message_count", call_kinds=["voice"], **calls, **n),
        "count of calls Y placed": check(conn, "message_count", called_by=[Y], **calls, **n),
        "caller": check(conn, "caller", sent_by=[Y], **calls),
        "time": check(conn, "record_time", quoted_text=WORDS, **both),
        "time, one party": check(conn, "record_time", quoted_text=WORDS, **named),
        "time of a call": check(conn, "record_time", **{**both, "channels": ["call"]}),
        "call length": check(conn, "record_time", duration_s=(20, 60), **calls),
        "weekday": check(conn, "weekday_date", quoted_text=WORDS, **both),
        "sender": check(conn, "sender", quoted_text=WORDS, person_ids=[Y]),
    }


def stored(conn: sqlite3.Connection) -> dict[str, dict[str, Any]]:
    """The rows as the case stores them, read with no product code."""
    out: dict[str, dict[str, Any]] = {}
    for i, frm, ts in conn.execute("SELECT id, sender_account_id, ts_utc FROM messages"):
        to = {a for (a,) in conn.execute(
            "SELECT account_id FROM message_recipients WHERE message_id = ?", (i,))}  # fmt: skip
        out[i] = {"noun": "messages", "from": {frm} - {None}, "to": to, "ts": ts}
    for i, frm, to_, ts in conn.execute(
        "SELECT id, from_account_id, to_account_id, ts_utc FROM calls"
    ):
        out[i] = {"noun": "calls", "from": {frm} - {None}, "to": {to_} - {None}, "ts": ts}
    return out


NAMED = {i: f"{APP.lower()} {number}" for i, _, number in ACCOUNTS}
SIDELESS = "name neither side"
# what a line says of its rows' sides: how many of the two sides each row must store
SAYS = {
    "name no sender or no receiver": {0, 1},
    "name no other side": {1},
    "name only one side": {1},
    "name only the phone's own side": {1, 2},
    SIDELESS: {0},
    "one phone line twice": {2},
    "messages between them": {2},
    "calls between them": {1, 2},  # the phone's own side may be blank: its owner's call
}


def read_back(conn: sqlite3.Connection, r: CheckResult) -> Counter[str]:
    """Check every line of the detail that counts rows; returns the kinds of line read."""
    rows, read = stored(conn), Counter[str]()
    for line in re.split(r"\. (?=[A-Z0-9]|person:)", r.detail):
        ids = [i for i in re.findall(r"\b[mc]:\w+", line) if i in rows]
        m = re.match(r"(\d+) (rows|messages|calls)\b", line)
        if m is None:
            continue
        noun = m[2]
        if "have no recorded sender" in line:
            assert ids, line
            assert all(not rows[i]["from"] for i in ids), line
        if not ids:
            continue
        assert int(m[1]) == len(ids) == len(set(ids)), line
        if noun != "rows":
            assert {rows[i]["noun"] for i in ids} == {noun}, line
        if "may write" in line:
            read["numbers"] += 1
            said = {
                a for a, shown in NAMED.items() if re.search(rf"{re.escape(shown)}(?![\w;])", line)
            }  # noqa: E501
            assert said, line
            on = [rows[i]["from"] | rows[i]["to"] for i in ids]
            assert said <= set().union(*on), f"names a number on none of its rows: {line}"
            assert all(said & accounts for accounts in on), f"a row holds none of them: {line}"
            assert not said & {OWN, LINKED, OTHER}, line
        for phrase, sides in SAYS.items():
            if phrase in line:
                read[phrase] += 1
                for i in ids:
                    n = bool(rows[i]["from"]) + bool(rows[i]["to"])
                    assert n in sides, f"{i} stores {n} sides: {line}"
        if "between them in the window" in line:
            assert all(rows[i]["ts"] and rows[i]["ts"] == IN for i in ids), line
        if "could not be placed in the window or tied to both parties" in line:
            read["unplaced"] += 1
            for i in ids:
                sides = rows[i]["from"] | rows[i]["to"]
                assert not (rows[i]["ts"] == IN and sides == {OWN, LINKED}), line
    if "No record inside the window names both parties" in r.detail and " sms " not in r.searched:
        read["none names both"] += 1
        inside = [x["from"] | x["to"] for i, x in rows.items() if x["ts"] == IN
                  and ("Messages" in r.searched or x["noun"] == "calls")]  # fmt: skip
        assert {OWN, LINKED} not in inside, r.detail
    if "has no recorded sender" in r.detail:
        for i in re.findall(r"(\bm:\w+) on [^.]*? has no recorded sender", r.detail):
            assert not rows[i]["from"], r.detail
    return read


SIDES = [
    (LINKED, OWN), (OWN, LINKED), (PLAIN, OWN), (OWN, LOCAL), (INTL, OWN), (LINKED, None),
    (None, LINKED), (PLAIN, None), (None, None), (OWN, None), (None, OWN), (LINKED, PLAIN),
    (PLAIN, LINKED), (OTHER, OWN), (OTHER, None), (PLAIN, INTL),
]  # fmt: skip


def random_rows(rnd: random.Random) -> list[dict[str, Any]]:
    out = []
    for j in range(rnd.randint(1, 6)):
        frm, to = rnd.choice(SIDES)
        kind = rnd.choice("mc")
        row = {"id": f"{kind}:{j}", "kind": kind, "from": frm, "to": to,
               "ts": rnd.choice([IN, IN, IN, OUT, NO_TIME]),
               "way": rnd.choice(["incoming", "outgoing", "unknown"])}  # fmt: skip
        if kind == "m":
            row |= {"body": rnd.choice([WORDS, WORDS, "hello"]),
                    "service": rnd.choice([None, "sms", "mms"])}  # fmt: skip
        else:
            row |= {"s": rnd.choice([None, 0, 40, 300]),
                    "call_kind": rnd.choice([None, "voice", "video"])}  # fmt: skip
        out.append(row)
    return out


@pytest.mark.parametrize("seed", range(6))
def test_every_line_about_held_rows_says_what_the_rows_store(seed: int) -> None:
    rnd = random.Random(seed)  # noqa: S311  (test data)
    read: Counter[str] = Counter()
    for _ in range(40):
        conn = case(random_rows(rnd))
        rows = stored(conn)
        for name, r in results(conn).items():
            read += read_back(conn, r)
            # on the claim page the examiner reads the reason, not a list of ids: each cited row
            # that is not plainly one between the two in the window is named in it
            # (a call naming only Y is the owner's call by the stipulation)
            plain = {
                i
                for i, x in rows.items()
                if x["ts"] == IN
                and (
                    x["from"] | x["to"] == {OWN, LINKED}
                    or (x["noun"] == "calls" and x["from"] | x["to"] == {LINKED})
                )
            }
            if "repeat another one's words and time" in r.detail:
                continue  # its look-alikes are cited, and that line counts repeats, not rows
            unnamed = {i for i in r.record_ids if i in rows and i not in r.detail} - plain
            assert not unnamed, (name, unnamed, r.detail)
    assert all(read[x] for x in ("numbers", "unplaced", "one phone line twice", SIDELESS)), read


def held(kind: str, rid: str, frm: str | None, to: str | None, **more: Any) -> dict[str, Any]:
    way = "outgoing" if frm == OWN else "incoming"
    return {"id": rid, "kind": kind, "from": frm, "to": to, "ts": IN, "way": way, **more}


def test_a_line_names_only_the_numbers_on_its_rows() -> None:
    # The iOS 15 case: every look-alike number of the phone was named, though most are on no row
    # in the window.
    conn = case([held("c", "c:1", PLAIN, OWN), held("m", "m:1", PLAIN, OWN)])
    got = results(conn)
    for name in ("absence", "count", "count of calls", "caller"):
        d = got[name].detail
        assert "9195550102, which may write" in d, (name, d)
        assert "5550102;ext=4" not in d and "+449195550102" not in d, (name, d)
        assert "native messages 5550102" not in d, (name, d)


def test_rows_that_store_both_sides_are_not_said_to_lack_one() -> None:
    rows = [held("m", "m:1", PLAIN, OWN, body=WORDS), held("c", "c:1", PLAIN, OWN),
            held("m", "m:2", LINKED, None, body=WORDS), held("c", "c:2", OWN, None)]  # fmt: skip
    got = results(case(rows))
    assert "1 messages name no sender or no receiver" in got["count"].detail
    assert "m:2" in got["count"].detail and "1 rows name native messages 9195550102" in (
        got["count"].detail
    )
    assert "1 calls with a party on them name no other side" in got["count of calls"].detail
    assert "1 messages with the words name no sender or no receiver" in got["weekday"].detail
    assert "1 messages with the words name native messages 9195550102" in got["weekday"].detail


def test_a_row_that_names_one_line_twice_is_said_to_and_never_to_name_no_sender() -> None:
    twice = [held("m", "m:1", LINKED, PLAIN, body=WORDS), held("c", "c:1", PLAIN, INTL)]
    got = results(case(twice))
    assert "m:1 on Native Messages may name one phone line twice" in got["sender"].detail
    assert "has no recorded sender" not in got["sender"].detail
    assert "may name one phone line twice" in got["weekday"].detail
    # neither spelling is Y's own account: the caller line named no number at all
    assert "name , which" not in got["caller"].detail
    assert "native messages 9195550102, native messages tel:" in got["caller"].detail


def test_call_checks_speak_of_calls_not_of_messages_with_words() -> None:
    rows = [held("c", "c:1", OWN, None), held("c", "c:2", LINKED, OWN) | {"ts": OUT}]
    d = results(case(rows))["time of a call"].detail
    assert "1 calls name only one side, so one may be the call described: c:1" in d, d
    assert "with the words" not in d, d


def test_an_absence_does_not_say_a_row_between_the_two_lacks_a_party() -> None:
    got = results(case([held("c", "c:1", LINKED, OWN)]))  # its kind is not stored
    d = got["absence of voice calls"].detail
    assert got["absence of voice calls"].outcome is CheckOutcome.INCONCLUSIVE
    assert "1 calls between them in the window do not say their kind" in d and "c:1" in d, d
    assert "names both parties" not in d and "could not be placed" not in d, d
