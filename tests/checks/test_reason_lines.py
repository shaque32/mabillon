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
import time
import unicodedata
from collections import Counter
from dataclasses import replace
from datetime import datetime as D
from typing import Any

import pytest

from core.audit.checks._common import form_lines, messages_for_accounts
from core.contracts import CheckOutcome, CheckResult
from core.db import apply_schema, connect
from core.hypotheses import explain
from core.identity import links
from tests.checks.helpers import check, stipulate, window

OWNER, Y = "person:owner", "person:y"
OWN, LINKED, PLAIN, LOCAL, INTL, OTHER, FAR, THIRD = (
    "a:own", "a:y", "a:y:plain", "a:y:local", "a:y:intl", "a:z", "a:far", "a:third",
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
    (THIRD, None, "+12125550102"),  # Z's, by a confirmed link: ends in the same seven digits
]
APRIL_5 = window(D(2026, 4, 5), D(2026, 4, 6), "April 5, 2026")
IN, OUT, NO_TIME = "2026-04-05T15:00:00Z", "2026-04-20T15:00:00Z", None
WORDS = "meet me at the dock on Friday"


def case(rows: list[dict[str, Any]], own: str = "+19195550101") -> sqlite3.Connection:
    """One full extraction of the owner's phone holding these messages and calls. `own` is the
    owner's number: "+16175550102" ends in the same seven digits as Y's."""
    conn = connect(":memory:")
    apply_schema(conn)
    conn.execute(
        "INSERT INTO sources VALUES ('p1', 'synthetic', 'full_extraction', 'file_system', 'f',"
        " '0', NULL, NULL, NULL, '2026-05-01T00:00:00Z')"
    )
    conn.execute(
        "INSERT INTO devices VALUES ('dev:p1', 'p1', 'x', 'phone', NULL, NULL, 'America/New_York')"
    )
    conn.executemany(
        f"INSERT INTO accounts VALUES (?, 'p1', 'x', ?, '{APP}', ?, NULL)",
        [(i, d, own if i == OWN else n) for i, d, n in ACCOUNTS],
    )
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
    conn.execute("INSERT INTO persons VALUES ('person:z', 'Z', 'expert:test')")
    conn.execute(
        "INSERT INTO identity_links VALUES ('link:z', ?, 'person:z', 'confirmed', 'confirmed',"
        " 'test', 'expert:test', '2026-10-07T00:00:00Z')",
        (THIRD,),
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
    service = dict(conn.execute("SELECT message_id, service FROM message_services"))
    kind = dict(conn.execute("SELECT call_id, kind FROM call_kinds"))
    for i, frm, ts in conn.execute("SELECT id, sender_account_id, ts_utc FROM messages"):
        to = {a for (a,) in conn.execute(
            "SELECT account_id FROM message_recipients WHERE message_id = ?", (i,))}  # fmt: skip
        out[i] = {
            "noun": "messages",
            "from": {frm} - {None},
            "to": to,
            "ts": ts,
            "service": service.get(i),
        }
    for i, frm, to_, ts, way in conn.execute(
        "SELECT id, from_account_id, to_account_id, ts_utc, direction FROM calls"
    ):
        out[i] = {
            "noun": "calls",
            "from": {frm} - {None},
            "to": {to_} - {None},
            "ts": ts,
            "kind": kind.get(i),
            "way": way,
        }
    return out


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


MAY_BE = re.compile(r"may be (?:among them|contact between|this call|the \w+ (?:described|meant)|"
                    r"the claim's call)")  # fmt: skip


def read_back(conn: sqlite3.Connection, r: CheckResult) -> Counter[str]:
    """Check every line of the detail that counts rows; returns the kinds of line read."""
    rows, read = stored(conn), Counter[str]()
    named = dict(conn.execute("SELECT id, lower(app) || ' ' || identifier FROM accounts"))
    for line in re.split(r"\. (?=[A-Z0-9]|person:)", r.detail):
        ids = [i for i in re.findall(r"\b[mc]:\w+", line) if i in rows]
        if "person:owner" in r.detail + r.searched and MAY_BE.search(line):
            # Y and the owner are the claim's two parties: a row stored on Z's number, or on it
            # and the owner's, is on record as someone else's, never maybe theirs
            for i in ids:
                on_row = rows[i]["from"] | rows[i]["to"]
                assert THIRD not in on_row or on_row - {THIRD, OWN}, line
        m = re.match(r"(\d+) (rows|messages|calls?)\b", line)
        if m is None:
            continue
        noun = "calls" if m[2] == "call" else m[2]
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
                a for a, shown in named.items() if re.search(rf"{re.escape(shown)}(?![\w;])", line)
            }  # noqa: E501
            assert said, line
            on = [rows[i]["from"] | rows[i]["to"] for i in ids]
            assert said <= set().union(*on), f"names a number on none of its rows: {line}"
            assert all(said & accounts for accounts in on), f"a row holds none of them: {line}"
            # neither a party's own number nor one a confirmed fact ties to someone else
            assert not said & {LINKED, OTHER, THIRD, OWN}, line
        if "name every party the claim names" in line or "name the party the claim" in line:
            read["beside"] += 1
            assert "may write" not in line and "confirmed as" not in line, line
            for i in ids:
                on_row = rows[i]["from"] | rows[i]["to"]
                assert LINKED in on_row and ("every" not in line or OWN in on_row), line
        if "confirmed as someone else's" in line:
            read["someone else's"] += 1
            said = {a for a, shown in named.items() if shown in line}
            # the owner's number is someone else's to a claim that names only Y
            assert said and said <= {THIRD, OWN}, line
            assert OWN not in said or "person:owner" not in r.detail, line
            on = [rows[i]["from"] | rows[i]["to"] for i in ids]
            assert all(said & accounts for accounts in on), line
            assert not any({PLAIN, LOCAL, INTL, FAR} & accounts for accounts in on), line
            assert "may write" not in line and "may be contact" not in line, line
        for phrase, sides in SAYS.items():
            if phrase in line:
                read[phrase] += 1
                for i in ids:
                    n = bool(rows[i]["from"]) + bool(rows[i]["to"])
                    assert n in sides, f"{i} stores {n} sides: {line}"
        if "have no message service stored" in line:
            read["no service"] += 1
            assert not any(rows[i]["service"] for i in ids), line
        if "are stored as " in line:
            read["stated service"] += 1
            said_as = re.search(r"stored as ([A-Z]+(?: or [A-Z]+)?),", line)
            assert said_as, line
            assert {rows[i]["service"].upper() for i in ids} == set(said_as[1].split(" or ")), line
        if "do not say their kind" in line:
            read["no kind"] += 1
            assert not any(rows[i]["kind"] for i in ids), line
        if "do not say for certain who placed them" in line:
            read["no caller"] += 1
            for i in ids:  # no direction, or one that does not fit the owner's side of the call
                way, x = rows[i]["way"], rows[i]
                mine = OWN in x["from"] if way == "outgoing" else OWN in x["to"] or not x["to"]
                assert way == "unknown" or not mine or not x["from"], line
        if "are on a party's own number (" in line:
            read["own number"] += 1
            said = {a for a, shown in named.items() if shown in line}
            assert said <= {OWN, LINKED}, line
            assert all(said & (rows[i]["from"] | rows[i]["to"]) for i in ids), line
            assert said <= set().union(*(rows[i]["from"] | rows[i]["to"] for i in ids)), line
            assert "may be contact between" not in line, line
        if "no record shows" in line:
            read["unanswered"] += 1
            for i in ids:  # the phone's own side may be blank, so it never says a row names both
                assert LINKED in rows[i]["from"] | rows[i]["to"] and rows[i]["ts"] == IN, line
            assert "both parties" not in line, line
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


SEEN = ("numbers", "unplaced", "one phone line twice", SIDELESS, "no service", "stated service",
        "no kind", "no caller", "someone else's", "unanswered")  # fmt: skip
SIDES = [
    (LINKED, OWN), (OWN, LINKED), (PLAIN, OWN), (OWN, LOCAL), (INTL, OWN), (LINKED, None),
    (None, LINKED), (PLAIN, None), (None, None), (OWN, None), (None, OWN), (LINKED, PLAIN),
    (PLAIN, LINKED), (OTHER, OWN), (OTHER, None), (PLAIN, INTL),
    (THIRD, OWN), (THIRD, None),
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
    for n in range(40):
        conn = case(random_rows(rnd), *(["+16175550102"] if n % 4 == 0 else []))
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
    assert all(read[x] for x in SEEN), read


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


def test_a_party_s_own_number_is_never_named_as_a_spelling_the_checks_cannot_read() -> None:
    # The owner's and Y's numbers end in the same seven digits, so each is in the other's forms.
    conn = case([held("c", "c:1", LOCAL, OWN), held("m", "m:1", LOCAL, OWN)], "+16175550102")
    got = results(conn)
    for name in ("caller", "absence", "count", "count of calls"):
        d = got[name].detail
        assert "name native messages 5550102, which may write" in d, (name, d)
    # a row held on Y's own number alone, beside someone else, says that is why
    d = results(case([held("m", "m:1", LINKED, OTHER)], "+16175550102"))["absence"].detail
    assert "which may write" not in d, d
    assert "1 rows are on a party's own number (native messages +19195550102), and" in d, d


def test_a_message_stored_as_sms_is_not_said_to_have_no_service() -> None:
    rows = [held("m", "m:1", LINKED, OWN, body=WORDS, service="mms"),
            held("m", "m:2", LINKED, OWN, body=WORDS)]  # fmt: skip
    got = results(case(rows))
    for name in ("absence of sms", "count of sms"):
        d = got[name].detail
        assert "are stored as MMS, and SMS and MMS can be written for each other" in d, (name, d)
        assert "have no message service stored, so they may have gone by sms: m:2" in d, (name, d)


def test_a_call_with_a_stored_caller_is_not_said_to_have_none() -> None:
    conn = case([held("c", "c:1", LINKED, OWN)])  # Y placed it; its kind is not stored
    both: dict[str, Any] = {
        "person_ids": [OWNER, Y], "window": APRIL_5, "device_ids": ["dev:p1"],
        "channels": ["call"], "call_kinds": ["voice"], "called_by": [Y],
    }  # fmt: skip
    for r in (
        check(conn, "no_contact", **both),
        check(conn, "message_count", expected_count=1, count_op="eq", **both),
    ):
        assert "1 calls between them" in r.detail and "do not say their kind, so" in r.detail


# Someone names themselves, over mixed case, accents (one character, or a letter and a mark),
# curly quotes and two spaces: every spelling a note quotes must be in the message.
INTROS = [
    ("This Is DFIR Two sent a photo.", "DFIR Two"),
    ("hey it\u2019s ZOË Müller, new phone", "ZOË Müller"),
    (
        "hey it\u2019s " + unicodedata.normalize("NFD", "ZOË Müller") + " \u201chi\u201d",
        "ZOË Müller",
    ),
    ("I\u2019m  Groß  İlker", "Groß  İlker"),
    ("im DaNiEl btw", "DaNiEl"),
    ("caf\u0065\u0301 at 5? \u201cok\u201d. I'm Zoë MÜLLER", "Zoë MÜLLER"),
]


@pytest.mark.parametrize(("body", "name"), INTROS)
@pytest.mark.parametrize("person", ["DFIR Two", "Zoe Other", "Daniel Petrov", "Zoë Smith"])
def test_a_name_an_account_gives_is_quoted_as_the_message_writes_it(
    body: str, name: str, person: str
) -> None:
    conn = case([held("m", "m:1", LINKED, OWN, body=body)])
    conn.execute("UPDATE persons SET name = ? WHERE id = ?", (person, Y))
    for i, known in enumerate(["DFIR Two", "Zoë Müller", "Groß İlker", "Daniel"]):
        conn.execute("INSERT INTO contacts (id, source_id, locator, name, identifier) VALUES"
                     " (?, 'p1', 'x', ?, ?)", (f"k:{i}", known, f"+1212555000{i}"))  # fmt: skip
    conn.execute("UPDATE accounts SET display_name = 'DFIR Two Zoë Müller Groß İlker Daniel'"
                 " WHERE id = ?", (OTHER,))  # fmt: skip
    quoted = re.compile(f"gives the name “?{links.CITE_OPEN}(.*?){links.CITE_CLOSE}")
    loaded = explain.load(conn)
    p = loaded.person(Y)
    assert p is not None
    notes = [n for ps in ([p], []) for _, n in explain._intro_fits(
        loaded, {loaded.data.accounts[LINKED].key}, ps)[0]]  # fmt: skip
    group = loaded.ids.groups[loaded.data.accounts[LINKED].key]
    found = links._intros(loaded.ids, group)
    assert [x[0] for x in found] == ["m:1"]
    if unicodedata.is_normalized("NFC", body):
        assert notes  # `explain` reads no name past a mark of its own (as before)
    given = [found[0][-1]]  # the name People and accounts prints (Signal.given)
    for n in notes:
        said = quoted.search(n)
        assert said, n
        given.append(said[1])
    for text in given:
        assert text in body
        # the first name alone where the case does not know the second word as a name
        assert unicodedata.normalize("NFC", text) in (name, name.split()[0])


def test_the_weekday_is_quoted_as_the_words_write_it() -> None:
    d = results(case([held("m", "m:1", LINKED, OWN, body=WORDS)]))["weekday"].detail
    assert "'Friday' is Friday 2026-04-10" in d, d


def test_a_long_message_is_quoted_in_one_pass() -> None:
    # Reading every place of the message for every name took 25 s at this length (Claude review
    # on #372); 20,000 words now take well under a second.
    body = unicodedata.normalize("NFD", "café " * 20_000) + "I'm Zoë Müller"
    whole = unicodedata.normalize("NFC", body)
    start = whole.index("Zoë")
    began = time.perf_counter()
    assert links._verbatim(body, start, len(whole)) == "Zoë Müller"
    raw = unicodedata.normalize("NFD", body)
    assert links._verbatim(raw, start, start + 3) == unicodedata.normalize("NFD", "Zoë")
    assert time.perf_counter() - began < 5


def test_a_call_between_two_look_alike_numbers_is_not_said_to_be_only_maybe_one() -> None:
    # A video call from Y is no voice call; the look-alike numbers hold the absence open all the
    # same. One that stores only Y is read as the owner's call: the count sets it aside.
    for to, names in ((OWN, ("absence", "count")), (None, ("absence",))):
        conn = case([held("c", "c:1", LINKED, to, call_kind="video")], "+16175550102")
        got = results(conn)
        for name in ("absence", "count"):
            d = got[f"{name} of voice calls"].detail
            assert "may be contact between the two" not in d, (name, d)
            assert ("1 rows are on a party's own number" in d) == (name in names), (name, d)


def test_rows_on_each_party_s_own_number_are_not_said_to_be_on_one_party_s() -> None:
    rows = [held("m", "m:1", LINKED, OTHER), held("m", "m:2", OTHER, OWN)]
    d = results(case(rows, "+16175550102"))["absence"].detail
    assert "(native messages +16175550102, native messages +19195550102), and the two" in d, d


def test_a_message_that_lacks_a_side_and_is_on_a_look_alike_says_both() -> None:
    rows = [held("m", "m:1", PLAIN, None, body=WORDS),
            held("m", "m:2", LINKED, OWN, body=WORDS) | {"ts": OUT}]  # fmt: skip
    got = results(case(rows))
    for name in ("time", "weekday"):
        d = got[name].detail
        assert "1 messages with the words name no sender or no receiver" in d, (name, d)
        assert "1 messages with the words name native messages 9195550102, which may" in d, d


def test_a_call_on_another_phone_is_not_denied_by_the_caller_check() -> None:
    conn = case([held("c", "c:1", LINKED, OWN)], "+16175550102")
    conn.execute(
        "INSERT INTO devices VALUES ('dev:p2', 'p1', 'x', 'phone', NULL, NULL, 'America/New_York')"
    )
    conn.execute("UPDATE calls SET device_id = 'dev:p2' WHERE id = 'c:1'")
    d = results(conn)["caller"].detail
    assert "1 calls between them" in d and "on a phone the claim does not name" in d, d
    assert "On the phone the claim names, no call between them in the window names" in d, d


def test_many_look_alike_rows_are_read_in_one_pass() -> None:
    # 12,000 rows took 14 s when every row was looked up in a list (Claude review on #372).
    data = explain.load(case([])).data
    row = next(r for r in messages_for_accounts(data, {LINKED}))
    many = [replace(row, id=f"m:{i}", sender=PLAIN) for i in range(20_000)]
    many += [replace(row, id=f"n:{i}") for i in range(20_000)]
    began = time.perf_counter()
    said = form_lines(data, many, {PLAIN, LINKED}, ({OWN}, {LINKED}), "rows", "they may be")
    assert [x.split()[0] for x in said] == ["20000", "20000"]
    assert time.perf_counter() - began < 5


def test_a_service_line_names_only_services_the_message_may_have_gone_by() -> None:
    rows = [held("m", "m:1", LINKED, OWN, body=WORDS, service="mms"),
            held("m", "m:2", LINKED, OWN, body=WORDS)]  # fmt: skip
    conn = case(rows)
    both: dict[str, Any] = {"person_ids": [OWNER, Y], "window": APRIL_5,
                            "device_ids": ["dev:p1"], "channels": ["imessage", "sms"]}  # fmt: skip
    for r in (
        check(conn, "no_contact", **both),
        check(conn, "message_count", expected_count=1, count_op="eq", **both),
    ):
        assert "so they may have gone by sms: m:1" in r.detail, r.detail
        assert "so they may have gone by imessage or sms: m:2" in r.detail, r.detail
    d = check(conn, "sender", quoted_text=WORDS, person_ids=[Y], channels=both["channels"]).detail
    assert "for each other, so it may have gone by sms" in d, d
    assert "stored, so it may have gone by imessage or sms" in d, d


def test_a_number_confirmed_as_someone_else_s_is_not_said_to_be_maybe_a_party_s() -> None:
    """Z's number, by a confirmed link, ends in the digits of Y's. Its rows still hold the check,
    but no line says it may write a party's number (Claude review of ea0e86ef on #372)."""
    rows = [held("m", "m:1", THIRD, OWN, body=WORDS), held("c", "c:1", THIRD, OWN),
            held("m", "m:2", LINKED, OWN, body=WORDS, ts=OUT)]  # fmt: skip
    got = results(case(rows))
    shown = "a number confirmed as someone else's (native messages +12125550102)"
    for name in ("absence", "count", "count of calls", "caller", "time", "weekday"):
        d = got[name].detail
        assert shown in d and "may write" not in d, (name, d)
    # a claim that gives Y's number and no person: whose number that is has no confirmed fact
    conn = case(rows)
    conn.execute("DELETE FROM identity_links WHERE id = 'link:y'")
    d = results(conn)["time, one party"].detail
    assert "may write" in d and "someone else's" not in d, d


def test_a_message_between_the_parties_that_also_names_a_look_alike_says_both() -> None:
    """A group message from Y to the owner and to Z, whose number ends in the digits of Y's: the
    line says the parties are on it (Claude review of fe7776f2 on #372)."""
    for beside, shown in ((THIRD, "+12125550102"), (LOCAL, "5550102")):
        conn = case([held("m", "m:1", LINKED, OWN, body=WORDS)])
        conn.execute(
            "INSERT INTO message_recipients (message_id, account_id) VALUES ('m:1', ?)", (beside,)
        )
        d = results(conn)["weekday"].detail
        assert "1 messages with the words name every party the claim names, and also native " in d
        assert f"messages {shown}, written so like a party's number" in d and "m:1" in d, d
        assert "confirmed as someone else's" not in d and "may write" not in d, d
    # a claim that names only Y: Y's own message to the owner, whose number ends like Y's
    rows = [held("m", "m:1", LINKED, OWN, body=WORDS, ts=OUT)]
    d = results(case(rows, own="+16175550102"))["time, one party"].detail
    assert "1 messages with the words name the party the claim names, and also native " in d, d


def test_a_call_with_someone_else_is_not_said_to_be_maybe_the_claim_s_call() -> None:
    """Y's call lasted 300 s; a call of the stated length is Z's, by a confirmed link. It still
    holds the check, and the line says whose number it is (Claude review of a257aed7 on #372)."""
    rows = [held("c", "c:1", LINKED, OWN, s=300), held("c", "c:2", THIRD, OWN, s=40)]
    r = results(case(rows))["call length"]
    assert r.outcome == CheckOutcome.INCONCLUSIVE and "c:2" in r.record_ids
    assert "may be the claim's call" not in r.detail
    assert "confirmed as someone else's (native messages +12125550102)" in r.detail
    assert "c:2 at " in r.detail and "40 s" in r.detail
    # beside a spelling no fact ties to anyone, each call gets its own reason
    r = results(case([*rows, held("c", "c:3", PLAIN, OWN, s=50)]))["call length"]
    maybe, other = r.detail.index("c:3 at "), r.detail.index("c:2 at ")
    assert (
        "may be the claim's call" in r.detail[:maybe] and "someone else's" in r.detail[maybe:other]
    )


def test_a_record_that_holds_two_texts_settles_no_check_on_its_words() -> None:
    """A message may write "I have the money" and "I never had the money": which it said is not
    known, so a claim quoting either stays open, and the line says why."""
    whole = results(case([held("m", "m:1", LINKED, OWN, body=WORDS)]))
    assert whole["time"].outcome is whole["sender"].outcome is CheckOutcome.PASS
    for body in (f"{WORDS}\n‖\nnever meet me", f"never meet me\n‖\n{WORDS}"):
        conn = case([held("m", "m:1", LINKED, OWN, body=body)])
        got = results(conn)
        for name in ("time", "sender", "weekday"):
            assert got[name].outcome is CheckOutcome.INCONCLUSIVE, name
            assert "m:1 holds two different texts, so what it said is open" in got[name].detail
            assert got[name].record_ids == ("m:1",)
        # nor does its time, outside the window, speak against the claim
        june = window(D(2026, 6, 1), D(2026, 6, 2), "June 1, 2026")
        late = check(conn, "record_time", quoted_text=WORDS, person_ids=[OWNER, Y], window=june)
        assert late.outcome is CheckOutcome.INCONCLUSIVE


def test_a_record_of_two_texts_beside_a_whole_one_is_the_only_one_left_open() -> None:
    torn = held("m", "m:2", LINKED, OWN, body=f"{WORDS}\n‖\nnever meet me")
    got = results(case([held("m", "m:1", LINKED, OWN, body=WORDS), torn]))
    assert got["time"].outcome is CheckOutcome.PASS and got["time"].record_ids == ("m:1",)
    # the sender check passes only when every copy came from the person: one is open
    assert got["sender"].outcome is CheckOutcome.INCONCLUSIVE
    assert got["sender"].detail.count("holds two different texts") == 1


def test_a_record_of_two_texts_from_someone_else_contradicts_no_sender() -> None:
    body = f"{WORDS}\n‖\nnever meet me"
    assert results(case([held("m", "m:1", OWN, LINKED, body=WORDS)]))["sender"].outcome is (
        CheckOutcome.FAIL
    )
    got = results(case([held("m", "m:1", OWN, LINKED, body=body)]))
    assert not {n for n, r in got.items() if r.outcome is CheckOutcome.FAIL} & {
        "sender", "time", "time, one party", "weekday"}  # fmt: skip
    assert got["sender"].outcome is CheckOutcome.INCONCLUSIVE
