"""Checks on people, accounts and calls: the faults the 2026-12-30 bug hunt found, each beside a
neighbour whose answer must stay decided. Every value is invented."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime
from typing import Any

import pytest

from core.audit.assumption_filler import LocalAssumptionFiller, Reject, count_op
from core.audit.assumptions import TemplateAssumptionBuilder
from core.audit.checks import run_checks
from core.audit.checks._common import account_key, covered_by_name, fmt_key, key
from core.audit.quotes import verify_quote
from core.audit.rules import decide_verdict
from core.contracts import Assumption, CheckOutcome, CheckResult, ClaimType, Verdict
from core.db import apply_schema, connect
from core.enrich.records import TEXTS_APART
from core.hypotheses import explain
from core.pipeline import load_stipulations
from tests.checks.helpers import check, stipulate, window
from tests.fake_model import FakeModel
from tests.test_affidavit_wording import W, claim, proposal

DIAZ, REYES, ORLOV = "person:diaz", "person:reyes", "person:orlov"
NAMES = {DIAZ: "Luis Diaz", REYES: "Marcus Reyes", ORLOV: "Ivan Orlov"}
MINE, HIS, SPARE, THIRD = "+12125550111", "+12125550199", "+13475550144", "+13475550177"
NUM = "(212) 555-0199"
WORDS = "On my way"
JUNE_2 = W("On June 2, 2026", "2026-06-02T00:00:00", "2026-06-03T00:00:00")
OPEN, PASS, FAIL = CheckOutcome.INCONCLUSIVE, CheckOutcome.PASS, CheckOutcome.FAIL
Row = tuple[Any, ...]
DAY = window(datetime(2026, 6, 2), datetime(2026, 6, 3))


def case(
    msgs: tuple[Row, ...] = (),
    calls: tuple[Row, ...] = (),
    links: dict[str, tuple[str, ...]] | None = None,
    owner: str | None = DIAZ,
    label: str = "Item 1",
    second_phone: bool = False,
    owner2: str | None = REYES,
) -> sqlite3.Connection:
    """One full extraction of Diaz's phone (and one of Reyes's). A message is (id, sender, to,
    time, words[, app[, service]]), a call (id, from, to, time, seconds[, app[, direction]]);
    `links` gives each number's confirmed users."""
    conn = connect(":memory:")
    apply_schema(conn)
    phones = {"p1": label, "p2": "Item 2"} if second_phone else {"p1": label}
    own = {"p1": MINE, "p2": HIS}
    for p, name in phones.items():
        conn.execute(
            "INSERT INTO sources VALUES (?, 'synthetic', 'full_extraction', 'file_system', 'f',"
            " ?, NULL, NULL, NULL, '2026-12-01T00:00:00Z')",
            (p, p),
        )
        conn.execute(
            "INSERT INTO devices VALUES (?, ?, 'x', ?, NULL, NULL, 'America/New_York')",
            (f"dev:{p}", p, name),
        )

    def account(p: str, number: str | None, app: str) -> str | None:
        if number is None:
            return None
        aid = f"a:{p}:{app}:{number}"
        conn.execute(
            "INSERT OR IGNORE INTO accounts VALUES (?, ?, 'x', ?, ?, ?, NULL)",
            (aid, p, f"dev:{p}" if number == own[p] else None, app, number),
        )
        return aid

    edges = [
        (f"m:{p}:{w}", own[p], THIRD, f"2026-{w}-01T12:00:00Z", "edge")
        for p in phones
        for w in ("01", "12")
    ]
    for rid, frm, to, ts, body, *rest in [*edges, *msgs]:
        app, service = (*rest, *("Viber", None)[len(rest) :])
        p = "p2" if ":p2:" in rid else "p1"
        thread = f"t:{p}:{app}"
        conn.execute(
            "INSERT OR IGNORE INTO threads VALUES (?, ?, 'x', NULL, ?, NULL)", (thread, p, app)
        )
        conn.execute(
            "INSERT INTO messages (id, source_id, locator, thread_id, sender_account_id,"
            " direction, ts_utc, body) VALUES (?, ?, 'x', ?, ?, ?, ?, ?)",
            (rid, p, thread, account(p, frm, app),
             "outgoing" if frm == own[p] else "incoming", ts, body),
        )  # fmt: skip
        if to is not None:
            conn.execute(
                "INSERT INTO message_recipients (message_id, account_id) VALUES (?, ?)",
                (rid, account(p, to, app)),
            )
        if service:
            conn.execute("INSERT INTO message_services VALUES (?, ?, 'x')", (rid, service))
    ends = [
        (f"c:{p}:{w}", own[p], THIRD, f"2026-{w}-01T12:00:00Z", 60)
        for p in phones
        for w in ("01", "12")
    ]
    for rid, frm, to, ts, seconds, *rest in [*ends, *calls]:
        p = "p2" if ":p2:" in rid else "p1"
        app = rest[0] if rest else "unknown"
        way = rest[1] if len(rest) > 1 else ("outgoing" if frm == own[p] else "incoming")
        conn.execute(
            "INSERT INTO calls (id, source_id, locator, device_id, app, from_account_id,"
            " to_account_id, direction, ts_utc, duration_s) VALUES (?, ?, 'x', ?, ?, ?, ?, ?, ?,"
            " ?)",
            (rid, p, f"dev:{p}", app, account(p, frm, app), account(p, to, app),
             way, ts, seconds),
        )  # fmt: skip
    for pid, name in NAMES.items():
        conn.execute("INSERT INTO persons VALUES (?, ?, 'expert:test')", (pid, name))
    if owner:
        stipulate(conn, owner, NAMES[owner], "dev:p1")
    if second_phone and owner2:
        stipulate(conn, owner2, NAMES[owner2], "dev:p2")
    held = conn.execute("SELECT id, identifier FROM accounts").fetchall()
    for number, people in ({HIS: (REYES,)} if links is None else links).items():
        for aid in [a for a, n in held if n == number]:
            for pid in people:
                conn.execute(
                    "INSERT INTO identity_links VALUES (?, ?, ?, 'confirmed', 'confirmed', 't',"
                    " 'expert:test', '2026-12-01T00:00:00Z')",
                    (f"l:{aid}:{pid}", aid, pid),
                )
    return conn


def audit(
    conn: sqlite3.Connection,
    text: str,
    *rows: Any,
    kind: ClaimType = ClaimType.COMMUNICATION,
) -> tuple[Verdict, list[CheckResult], list[Assumption], list[str]]:
    filler = LocalAssumptionFiller(
        FakeModel(json.dumps({"assumptions": [r.model_dump() for r in rows]})),
        conn,
        template="{claim} {paragraph} {templates} {channels}",
    )
    c = claim(text, kind)
    made = TemplateAssumptionBuilder(filler).build(c)
    got = [r for a in made for r in run_checks(a, conn)]
    v = decide_verdict(c, made, [], got, load_stipulations(conn), "run:t")
    return v.verdict, got, made, [d.reason for d in filler.drops]


def texted(conn: sqlite3.Connection, who: str, to: str, said: str = WORDS, app: str = "Viber"):
    """The claim that `who` sent `to` these words on June 2, 2026."""
    verb = "a text message" if app in ("SMS", "iMessage") else f"a {app} message"
    text = f'On June 2, 2026, {NAMES[who]} sent {NAMES[to]} {verb} that read "{said}".'
    return audit(
        conn,
        text,
        proposal("sender", people=[NAMES[who]], quoted_text=said, channels=[app]),
        proposal("record_time", people=[NAMES[who], NAMES[to]], quoted_text=said, channels=[app],
                 window=JUNE_2),
    )  # fmt: skip


def called(conn: sqlite3.Connection, text: str, **more: Any):
    row = dict(people=[], quoted_text="", channels=["call"], phones=["Item 1"],
               accounts=[{"as_written": NUM, "app": "unknown"}], window=JUNE_2)  # fmt: skip
    return audit(conn, text, proposal("record_time", **(row | more)))


def one(got: list[CheckResult], name: str) -> CheckResult:
    (r,) = [r for r in got if r.check_name == name]
    return r


# ---------------------------------------------------------------- who wrote a message


def test_a_message_from_a_number_nobody_is_tied_to_keeps_a_fail_away() -> None:
    # Reyes's own message with the words is on June 9; on June 2 a number with no confirmed user
    # sent them, and it may be Reyes's second one.
    msgs = (
        ("m:p1:1", SPARE, MINE, "2026-06-02T16:00:00Z", WORDS),
        ("m:p1:2", HIS, MINE, "2026-06-09T16:00:00Z", WORDS),
    )
    verdict, got, *_ = texted(case(msgs), REYES, DIAZ)
    assert verdict is Verdict.UNPROVEN
    assert one(got, "time").outcome is OPEN
    assert "m:p1:1" in one(got, "time").detail
    # sent to a number nobody is tied to: the same, on the other side
    msgs = (
        ("m:p1:1", MINE, SPARE, "2026-06-02T16:00:00Z", WORDS),
        ("m:p1:2", MINE, HIS, "2026-06-09T16:00:00Z", WORDS),
    )
    verdict, got, *_ = texted(case(msgs), DIAZ, REYES)
    assert verdict is Verdict.UNPROVEN
    assert "m:p1:1" in one(got, "time").detail


def test_a_longer_message_from_such_a_number_keeps_the_fail_away_too() -> None:
    msgs = (
        ("m:p1:1", SPARE, MINE, "2026-06-02T16:00:00Z", WORDS + " home now"),
        ("m:p1:2", HIS, MINE, "2026-06-09T16:00:00Z", WORDS),
    )
    conn = case(msgs)
    verdict, got, *_ = texted(conn, REYES, DIAZ)
    assert verdict is Verdict.UNPROVEN
    assert "inside a longer message, 'On my way home now'" in one(got, "time").detail
    # an expert who said the number is not Reyes's has answered that
    conn.execute(
        "INSERT INTO identity_links VALUES ('l:no', ?, ?, 'rejected', 'inferred', 't',"
        " 'expert:test', '2026-12-01T00:00:00Z')",
        (f"a:p1:Viber:{SPARE}", REYES),
    )
    assert one(texted(conn, REYES, DIAZ)[1], "time").outcome is FAIL


def test_a_message_from_someone_elses_confirmed_number_leaves_the_fail() -> None:
    msgs = (
        ("m:p1:1", SPARE, MINE, "2026-06-02T16:00:00Z", WORDS),
        ("m:p1:2", HIS, MINE, "2026-06-09T16:00:00Z", WORDS),
    )
    links = {HIS: (REYES,), SPARE: (ORLOV,)}
    _, got, *_ = texted(case(msgs, links=links), REYES, DIAZ)
    assert one(got, "time").outcome is FAIL


NAME, ON_VIBER = dict(handles=["Rey M"]), {"as_written": "Rey M", "app": "Viber"}


@pytest.mark.parametrize("links", [None, {SPARE: (ORLOV,)}])
@pytest.mark.parametrize("written", [NAME, dict(accounts=[ON_VIBER])])
def test_a_name_an_account_shows_may_be_on_another_number_too(
    written: dict[str, Any], links: dict[str, tuple[str, ...]] | None
) -> None:
    # nobody of the case is "Rey M", the name his Viber account shows: the claim's day holds the
    # words from a number nobody is tied to, which may be another of that person's (V-d's find,
    # 2026-12-30), or from Orlov's, which is not
    msgs = (
        ("m:p1:1", SPARE, MINE, "2026-06-02T16:00:00Z", WORDS),
        ("m:p1:2", HIS, MINE, "2026-06-09T16:00:00Z", WORDS),
    )
    conn = case(msgs, links=links or {})
    conn.execute("UPDATE accounts SET display_name = 'Rey M' WHERE identifier = ?", (HIS,))
    more = dict(people=[], quoted_text=WORDS, channels=["Viber"], **written)
    verdict, got, *_ = audit(
        conn,
        f'On June 2, 2026, Rey M sent a Viber message that read "{WORDS}".',
        proposal("sender", **more),
        proposal("record_time", window=JUNE_2, **more),
    )
    assert verdict is (Verdict.CONTRADICTED if links else Verdict.UNPROVEN)
    assert one(got, "time").outcome is (FAIL if links else OPEN)
    assert ("m:p1:1" in one(got, "time").detail) is (links is None)


def test_an_id_is_that_account_alone() -> None:
    msgs = (
        ("m:p1:1", SPARE, MINE, "2026-06-02T16:00:00Z", WORDS),
        ("m:p1:2", HIS, MINE, "2026-06-09T16:00:00Z", WORDS),
    )
    conn = case(msgs, links={})
    conn.execute("UPDATE accounts SET identifier = 'rey_m' WHERE identifier = ?", (HIS,))
    more = dict(people=[], handles=["@rey_m"], quoted_text=WORDS, channels=["Viber"])
    verdict, got, *_ = audit(
        conn,
        f'On June 2, 2026, @rey_m sent a Viber message that read "{WORDS}".',
        proposal("sender", **more),
        proposal("record_time", window=JUNE_2, **more),
    )
    assert verdict is Verdict.CONTRADICTED
    assert one(got, "time").outcome is FAIL


def test_a_name_two_accounts_show_counts_every_message_the_files_hold() -> None:
    msgs = (
        ("m:p1:1", SPARE, MINE, "2026-06-02T16:00:00Z", WORDS),
        ("m:p1:2", HIS, MINE, "2026-06-09T16:00:00Z", WORDS),
        ("m:p1:3", THIRD, MINE, "2026-06-09T17:00:00Z", "hello"),
    )
    conn = case(msgs, links={})
    conn.execute("UPDATE accounts SET display_name = 'Rey M' WHERE device_id IS NULL"
                 " AND identifier != ?", (SPARE,))  # fmt: skip
    more = dict(people=[], quoted_text=WORDS, channels=["Viber"], **NAME)
    text = f'On June 2, 2026, Rey M sent a Viber message that read "{WORDS}".'
    rows = (proposal("sender", **more), proposal("record_time", window=JUNE_2, **more))
    r = one(audit(conn, text, *rows)[1], "time")
    assert r.outcome is OPEN
    assert "The files hold 2 messages with the words" in r.detail
    assert "The message m:p1:1 at 2026-06-02 12:00:00 EDT holds the words too" in r.detail


@pytest.mark.parametrize(
    ("written", "app", "verdict"),
    [
        (NAME, "unknown", Verdict.UNPROVEN),
        (dict(accounts=[{"as_written": "Rey M", "app": "WhatsApp"}]), "WhatsApp", Verdict.UNPROVEN),
        (dict(accounts=[{"as_written": NUM, "app": "unknown"}]), "unknown", Verdict.CONTRADICTED),
    ],
)
def test_a_call_with_a_name_may_be_on_another_number_too(
    written: dict[str, Any], app: str, verdict: Verdict
) -> None:
    calls = (
        ("c:p1:a", HIS, MINE, "2026-06-02T15:00:00Z", 30, app),
        ("c:p1:b", SPARE, MINE, "2026-06-02T17:00:00Z", 125, app),
    )
    conn = case(calls=calls, links={})
    conn.execute("UPDATE accounts SET display_name = 'Rey M' WHERE identifier = ?", (HIS,))
    by_name = verdict is Verdict.UNPROVEN
    on = [] if app == "unknown" else [app]
    got, results, *_ = audit(
        conn,
        f"On June 2, 2026, the {' '.join([*on, 'call'])} between Luis Diaz and"
        f" {'Rey M' if by_name else NUM} lasted two minutes.",
        proposal(
            "record_time", people=["Luis Diaz"], channels=["call", *on], window=JUNE_2,
            duration={"as_written": "two minutes"}, **written,
        ),
        kind=ClaimType.TIMING,
    )  # fmt: skip
    assert got is verdict
    assert ("c:p1:b" in one(results, "time").detail) is by_name


def test_the_sender_line_does_not_say_a_rejected_number_may_be_theirs() -> None:
    msgs = (
        ("m:p1:1", SPARE, MINE, "2026-06-02T16:00:00Z", WORDS),
        ("m:p1:2", HIS, MINE, "2026-06-09T16:00:00Z", "hello"),
    )
    conn = case(msgs)
    conn.execute(
        "INSERT INTO identity_links VALUES ('l:no', ?, ?, 'rejected', 'inferred', 't',"
        " 'expert:test', '2026-12-01T00:00:00Z')",
        (f"a:p1:Viber:{SPARE}", REYES),
    )
    r = one(texted(conn, REYES, DIAZ)[1], "sender")
    assert r.outcome is OPEN
    assert "was rejected" in r.detail and "may be" not in r.detail


@pytest.mark.parametrize(
    ("said", "app", "service"),
    [
        (WORDS + TEXTS_APART + "see you", "Viber", None),  # its record holds two texts
        (WORDS, "SMS", "mms"),  # it may be the SMS the claim names
        (WORDS, "Messages", None),
    ],
)
def test_a_message_less_sure_than_the_claims_keeps_the_fail_away_too(
    said: str, app: str, service: str | None
) -> None:
    own = ("Viber", None) if app == "Viber" else ("SMS", "sms")
    msgs = (
        ("m:p1:0", MINE, HIS, "2026-06-01T16:00:00Z", "first", *own),
        ("m:p1:1", SPARE, MINE, "2026-06-02T16:00:00Z", said, app, service),
        ("m:p1:2", HIS, MINE, "2026-06-09T16:00:00Z", WORDS, *own),
    )
    conn = case(msgs, links={HIS: (REYES,), MINE: (DIAZ,)}, owner=None)
    verdict, got, *_ = texted(conn, REYES, DIAZ, app=own[0])
    assert verdict is Verdict.UNPROVEN
    assert "m:p1:1" in one(got, "time").detail


def test_a_phone_with_no_confirmed_user_never_shows_who_wrote() -> None:
    msgs = (
        ("m:p1:1", MINE, HIS, "2026-06-02T16:00:00Z", WORDS),
        ("m:p1:2", SPARE, HIS, "2026-06-09T16:00:00Z", "hello"),
    )
    links = {HIS: (REYES,), SPARE: (ORLOV,)}
    verdict, got, *_ = texted(case(msgs, links=links, owner=None), ORLOV, REYES)
    assert verdict is Verdict.UNPROVEN
    assert one(got, "sender").outcome is OPEN
    assert "no confirmed fact says who used that phone" in one(got, "sender").detail
    # once an expert says whose phone it is, the same message contradicts the claim
    verdict, got, *_ = texted(case(msgs, links=links), ORLOV, REYES)
    assert one(got, "sender").outcome is FAIL
    assert verdict is Verdict.CONTRADICTED


@pytest.mark.parametrize("who", [REYES, ORLOV])
def test_an_account_with_two_confirmed_users_never_shows_which_one_wrote(who: str) -> None:
    msgs = (("m:p1:1", HIS, MINE, "2026-06-02T16:00:00Z", WORDS),)
    verdict, got, *_ = texted(case(msgs, links={HIS: (REYES, ORLOV)}), who, DIAZ)
    assert verdict is Verdict.UNPROVEN
    r = one(got, "sender")
    assert r.outcome is OPEN
    assert REYES in r.detail and ORLOV in r.detail


def test_an_account_two_others_share_still_was_not_the_claimed_writers() -> None:
    msgs = (("m:p1:1", MINE, HIS, "2026-06-02T16:00:00Z", WORDS),)
    _, got, *_ = texted(case(msgs, links={HIS: (REYES, ORLOV)}), REYES, DIAZ)
    assert one(got, "sender").outcome is FAIL  # Diaz's own phone sent it, not the shared number


# ---------------------------------------------------------------- one account or two


def test_accounts_shown_by_name_only_are_apart_and_say_so() -> None:
    # the import keeps one account for each chat that shows a name and no identifier
    names = ("Mike", "007", "Mom @ work", "mike@work", "24/7", "1234567", "\U0001f525\U0001f525")
    for name in names:
        a = account_key(f"acct:item1:signal:name:t1:{name}", "Signal", name, name)
        b = account_key(f"acct:item1:signal:name:t2:{name}", "Signal", name, name)
        assert a != b
    for ident in (
        "+12125550111",
        "(212) 555-0111",
        "mike@example.com",
    ):  # an id, whichever column holds it
        a = account_key(f"acct:item1:signal:name:t1:{ident}", "Signal", ident, ident)
        assert a == key("Signal", ident)
    a = account_key("acct:item1:signal:name:t1:Mike", "Signal", "Mike", "Mike")
    assert fmt_key(a).endswith("(shown by name only)")
    # an id beside a different name is that id, on every phone that holds it
    assert account_key("a:3", "Signal", "+12125550111", "Mike") == key("Signal", "+12125550111")


def _same(ids: list[tuple[str, str | None]], handles: list[str], app: str) -> CheckResult:
    conn = case()
    for n, (ident, shown) in enumerate(ids):
        conn.execute(
            "INSERT INTO accounts VALUES (?, 'p1', 'x', NULL, ?, ?, ?)",
            (f"a:{n}", app, ident, shown),
        )
    return check(conn, "same_account", handles=handles, channels=[app])


def test_a_handle_that_is_the_accounts_own_id_names_that_account() -> None:
    r = _same([("7001001", "Ivan"), ("7001002", "Marcus")], ["7001001", "Marcus"], "Telegram")
    assert r.outcome is FAIL, r.detail  # two accounts, both found
    r = _same([("ivan_o", "Ivan")], ["ivan_o", "Ivan"], "Telegram")
    assert r.outcome is PASS, r.detail


def test_calls_shown_by_one_name_and_in_no_chat_are_one_account() -> None:
    # the import gives each such call an account of its own, by its row
    ids = [f"acct:p1:Viber:name:row:Calls!{n}:Kay R" for n in (2, 3, 4)]
    kay = {account_key(i, "Viber", "Kay R", "Kay R") for i in ids}
    assert len(kay) == 1 and fmt_key(kay.pop()) == "viber Kay R (shown by name only)"
    for other in ("acct:p2:Viber:name:row:Calls!2:Kay R", "acct:p1:Viber:name:t1:Kay R"):
        assert account_key(other, "Viber", "Kay R", "Kay R") not in {
            account_key(i, "Viber", "Kay R", "Kay R") for i in ids
        }


KAYS = [f"acct:p1:Viber:name:row:Calls!{n}:Kay R" for n in (2, 3, 4)]


def _kays_calls(whose: str = REYES) -> sqlite3.Connection:
    """Three Viber calls to Item 1 from "Kay R", shown with no identifier; an expert confirmed the
    first one's account as `whose`."""
    calls = tuple(
        (f"c:p1:{n}", i, MINE, f"2026-06-02T1{n}:00:00Z", 30, "Viber")
        for n, i in zip((5, 6, 7), KAYS, strict=True)
    )
    conn = case(calls=calls, links={})
    for i in KAYS:
        _kay(conn, i)
        conn.execute(
            "UPDATE calls SET from_account_id = ? WHERE from_account_id = ?",
            (i, f"a:p1:Viber:{i}"),
        )
    _confirm(conn, KAYS[0], whose)
    return conn


def _kay(conn: sqlite3.Connection, aid: str, ident: str = "Kay R", source: str = "p1") -> None:
    conn.execute(
        "INSERT INTO accounts VALUES (?, ?, 'x', NULL, 'Viber', ?, 'Kay R')", (aid, source, ident)
    )


def _confirm(conn: sqlite3.Connection, aid: str, pid: str) -> None:
    conn.execute(
        "INSERT INTO identity_links VALUES (?, ?, ?, 'confirmed', 'confirmed', 't', 'expert:test',"
        " '2026-12-01T00:00:00Z')",
        (f"l:{aid}", aid, pid),
    )


def _kay_called(conn: sqlite3.Connection, who: str = REYES) -> CheckResult:
    more = dict(channels=["Viber", "call"], people=[NAMES[who]], accounts=[])
    text = f"On June 2, 2026, {NAMES[who]} called Item 1 on Viber."
    return one(called(conn, text, **more)[1], "caller")


def test_one_link_covers_every_call_shown_only_by_that_name() -> None:
    conn = _kays_calls()
    r = _kay_called(conn)
    assert (r.outcome, r.record_ids) == (PASS, ("c:p1:5", "c:p1:6", "c:p1:7")), r.detail
    assert covered_by_name(conn, KAYS[2]) == 'all 3 calls that Viber in f shows only as "Kay R"'
    assert covered_by_name(conn, f"a:p1:Viber:{MINE}") is None


@pytest.mark.parametrize(
    ("aid", "ident", "source"),
    [
        ("acct:p1:Viber:name:t1:Kay R", "Kay R", "p1"),  # a chat with no identifier
        ("acct:p1:Viber:x", SPARE, "p1"),  # an account with one
        ("acct:p3:Viber:name:t1:Kay R", "Kay R", "p3"),  # in a file added after the link
    ],
)
def test_a_second_account_of_that_name_opens_those_calls_again(
    aid: str, ident: str, source: str
) -> None:
    conn = _kays_calls()
    assert _kay_called(conn).outcome is PASS
    conn.execute(
        "INSERT OR IGNORE INTO sources VALUES (?, 'synthetic', 'full_extraction', 'file_system',"
        " 'late', ?, NULL, NULL, NULL, '2026-12-02T00:00:00Z')",
        (source, source),
    )
    _kay(conn, aid, ident, source)
    r = _kay_called(conn)
    assert r.outcome is OPEN
    shown = f"viber {ident}" + (" (shown by name only)" if ident == "Kay R" else "")
    assert f"1 other account on the app shown by it ({shown})" in r.detail
    # confirmed as the same person's, it is no second person; as someone else's, it is
    _confirm(conn, aid, REYES)
    assert _kay_called(conn).outcome is PASS
    conn.execute("UPDATE identity_links SET person_id = ? WHERE account_id = ?", (ORLOV, aid))
    assert _kay_called(conn).outcome is OPEN


def test_calls_two_people_may_have_made_do_not_contradict_either() -> None:
    # Kay R's calls are confirmed as Orlov's, and Reyes's own call was placed by the phone
    conn = _kays_calls(ORLOV)
    conn.execute(
        "INSERT INTO accounts VALUES ('acct:p1:Viber:r', 'p1', 'x', NULL, 'Viber', ?, NULL)", (HIS,)
    )
    _confirm(conn, "acct:p1:Viber:r", REYES)
    conn.execute(
        "INSERT INTO calls (id, source_id, locator, device_id, app, from_account_id, to_account_id,"
        " direction, ts_utc, duration_s) VALUES ('c:p1:out', 'p1', 'x', 'dev:p1', 'Viber', ?,"
        " 'acct:p1:Viber:r', 'outgoing', '2026-06-02T18:00:00Z', 30)",
        (f"a:p1:Viber:{MINE}",),
    )
    assert _kay_called(conn).outcome is FAIL
    _kay(conn, "acct:p1:Viber:name:t1:Kay R")
    r = _kay_called(conn)
    assert r.outcome is OPEN
    assert "does not settle who was on them" in r.detail


@pytest.mark.parametrize(("whose", "outcome"), [(ORLOV, FAIL), (None, OPEN)])
def test_a_name_only_account_confirmed_as_someone_elses_is_theirs(
    whose: str | None, outcome: CheckOutcome
) -> None:
    # Reyes's number is shown as "Mike"; so is an account with no identifier, which wrote on June 2
    conn = case((("m:p1:2", HIS, MINE, "2026-06-09T16:00:00Z", WORDS),))
    conn.execute("UPDATE accounts SET display_name = 'Mike' WHERE identifier = ?", (HIS,))
    conn.execute(
        "INSERT INTO accounts VALUES ('x:name:t9:Mike','p1','x',NULL,'Viber','Mike','Mike')"
    )
    conn.execute(
        "INSERT INTO messages (id, source_id, locator, thread_id, sender_account_id, direction,"
        " ts_utc, body) VALUES ('m:p1:1', 'p1', 'x', 't:p1:Viber', 'x:name:t9:Mike', 'incoming',"
        " '2026-06-02T16:00:00Z', ?)",
        (WORDS,),
    )
    conn.execute("INSERT INTO message_recipients (message_id, account_id) VALUES ('m:p1:1', ?)",
                 (f"a:p1:Viber:{MINE}",))  # fmt: skip
    if whose:
        conn.execute(
            "INSERT INTO identity_links VALUES ('l:mike', 'x:name:t9:Mike', ?, 'confirmed',"
            " 'confirmed', 't', 'expert:test', '2026-12-01T00:00:00Z')",
            (whose,),
        )
    assert one(texted(conn, REYES, DIAZ)[1], "time").outcome is outcome


@pytest.mark.parametrize("other", ["2125550199", "(212) 555-0199"])
def test_one_number_with_and_without_its_country_code_is_never_told_apart(other: str) -> None:
    r = _same([("+12125550199", "Reyes"), (other, "Marc")], ["Reyes", "Marc"], "Signal")
    assert r.outcome is OPEN, r.detail
    r = _same([("+12125550199", "Reyes"), ("3475550144", "Marc")], ["Reyes", "Marc"], "Signal")
    assert r.outcome is FAIL, r.detail  # another number is another account


@pytest.mark.parametrize(
    ("app", "one_id", "other"),
    [
        ("Telegram", "ivan_o", "7001001"),
        ("Telegram", "ivan_o", "+12125550199"),
        ("Telegram", "@ivan_o", "ivan_o"),
        ("Telegram", "12125550199", "7001001"),  # a number without its "+", and an id
        ("iMessage", "mike@example.com", "marcus@example.com"),
        ("Skype", "live:marcus.reyes", "live:.cid.4a5b6c7d8e9f"),
        ("Discord", "rex", "rex#1234"),
        ("Signal", "+12125550199", "0f0e0d0c-1111-4222-8333-444455556666"),
        ("WhatsApp", "+12125550199", "99887766554433@lid"),
    ],
)
def test_two_kinds_of_id_may_be_one_account(app: str, one_id: str, other: str) -> None:
    r = _same([(one_id, "Ivan"), (other, "Marcus")], ["Ivan", "Marcus"], app)
    assert r.outcome is OPEN, r.detail


@pytest.mark.parametrize(
    ("app", "one_id", "other"),
    [
        ("Telegram", "ivan_o", "marcus_r"),
        ("Telegram", "7001001", "7001002"),
        ("WhatsApp", "+12125550199", "13475550144@s.whatsapp.net"),
        ("WhatsApp", "+12125550199", "13475550144"),
    ],
)
def test_two_ids_of_one_kind_are_two_accounts(app: str, one_id: str, other: str) -> None:
    r = _same([(one_id, "Ivan"), (other, "Marcus")], ["Ivan", "Marcus"], app)
    assert r.outcome is FAIL, r.detail


def test_a_username_in_one_file_and_another_in_the_next_may_be_a_changed_one() -> None:
    conn = case(second_phone=True)
    for p, ident, shown in (("p1", "ivan_o", "Ivan"), ("p2", "marcus_r", "Marcus")):
        conn.execute(
            "INSERT INTO accounts VALUES (?, ?, 'x', NULL, 'Instagram', ?, ?)",
            (f"a:{p}", p, ident, shown),
        )
    params = dict(handles=["Ivan", "Marcus"], channels=["Instagram"])
    assert check(conn, "same_account", **params).outcome is OPEN
    conn.execute(
        "INSERT INTO accounts VALUES ('b', 'p1', 'x', NULL, 'Instagram', 'marcus_r', NULL)"
    )
    assert check(conn, "same_account", **params).outcome is FAIL  # one phone holds both


# ---------------------------------------------------------------- calls


def test_a_call_claim_with_no_app_reads_every_app() -> None:
    # the only cellular call that day went out; the number did call, on FaceTime
    calls = (
        ("c:p1:a", MINE, HIS, "2026-06-02T15:00:00Z", 30),
        ("c:p1:b", HIS, MINE, "2026-06-02T20:00:00Z", 125, "FaceTime"),
    )
    verdict, got, *_ = called(case(calls=calls), f"On June 2, 2026, {NUM} called Item 1.")
    assert verdict is not Verdict.CONTRADICTED
    assert "c:p1:b" in one(got, "caller").detail
    # without the FaceTime call, the cellular one answers the claim
    verdict, got, *_ = called(case(calls=calls[:1]), f"On June 2, 2026, {NUM} called Item 1.")
    assert one(got, "caller").outcome is FAIL
    assert verdict is Verdict.CONTRADICTED


def test_a_call_in_the_other_phones_log_keeps_a_fail_away() -> None:
    calls = (
        ("c:p1:a", MINE, HIS, "2026-06-02T20:00:00Z", 30),
        ("c:p2:a", MINE, HIS, "2026-06-02T20:00:00Z", 30),
        ("c:p2:b", HIS, MINE, "2026-06-02T15:00:00Z", 125),
    )
    text = "On June 2, 2026, Marcus Reyes called Item 1."
    more = dict(people=["Marcus Reyes"], accounts=[])
    verdict, got, *_ = called(case(calls=calls, second_phone=True), text, **more)
    assert verdict is Verdict.UNPROVEN
    assert "c:p2:b" in one(got, "caller").detail
    verdict, *_ = called(case(calls=calls[:2], second_phone=True), text, **more)
    assert verdict is Verdict.CONTRADICTED


TWO_MINUTES = f"On June 2, 2026, Item 1 had a call with {NUM} that lasted two minutes."


@pytest.mark.parametrize("day_after", [False, True])
def test_a_call_of_the_wrong_length_that_day_fails_whatever_another_day_holds(
    day_after: bool,
) -> None:
    calls = [("c:p1:a", MINE, HIS, "2026-06-02T15:00:00Z", 30)]
    if day_after:
        calls.append(("c:p1:b", MINE, HIS, "2026-06-10T15:00:00Z", 125))
    verdict, got, *_ = called(
        case(calls=tuple(calls)), TWO_MINUTES, accounts=[], duration={"as_written": "two minutes"}
    )
    r = one(got, "time")
    assert (r.outcome, verdict) == (FAIL, Verdict.CONTRADICTED), r.detail
    assert r.record_ids == ("c:p1:a",)


@pytest.mark.parametrize(
    ("day", "verdict"), [("02", Verdict.UNPROVEN), ("09", Verdict.CONTRADICTED)]
)
def test_a_redial_just_after_the_stated_minute_keeps_the_length_fail_away(
    day: str, verdict: Verdict
) -> None:
    # 5 seconds at 9:00 p.m., then the two-minute call a minute later; the same call a week on is
    # another call
    calls = (
        ("c:p1:a", MINE, HIS, "2026-06-03T01:00:20Z", 5),
        ("c:p1:b", MINE, HIS, f"2026-06-{int(day) + 1:02}T01:01:05Z", 125),
    )
    text = f"On June 2, 2026, at 9:00 p.m., Item 1 had a call with {NUM} that lasted two minutes."
    at = W("On June 2, 2026, at 9:00 p.m.", "2026-06-02T21:00:00", "2026-06-02T21:01:00")
    two = dict(accounts=[], duration={"as_written": "two minutes"}, window=at)
    assert called(case(calls=calls), text, **two)[0] is verdict


def test_a_call_of_the_claims_length_on_another_app_keeps_the_length_fail_away() -> None:
    calls = (
        ("c:p1:a", MINE, HIS, "2026-06-02T15:00:00Z", 30),
        ("c:p1:b", MINE, HIS, "2026-06-02T17:00:00Z", 125, "WhatsApp"),
    )
    verdict, got, *_ = called(
        case(calls=calls), TWO_MINUTES, accounts=[], duration={"as_written": "two minutes"}
    )
    assert verdict is not Verdict.CONTRADICTED
    assert "c:p1:b" in one(got, "time").detail


OUT = ("c:p1:a", MINE, HIS, "2026-06-02T15:00:00Z", 30)  # the one call on Item 1's own log
AT_5 = "2026-06-02T17:00:00Z"


@pytest.mark.parametrize(
    "call",
    [
        ("c:p2:b", None, MINE, AT_5, 125, "unknown", "outgoing"),  # an iPhone's log, its side blank
        ("c:p1:b", None, None, AT_5, 125, "WhatsApp", "incoming"),
        ("c:p1:b", None, MINE, AT_5, 125, "WhatsApp", "incoming"),
        ("c:p1:b", "12125550199@s.whatsapp.net", MINE, AT_5, 125, "WhatsApp", "incoming"),
    ],
)
def test_a_call_whose_record_leaves_a_side_out_keeps_both_fails_away(call: Row) -> None:
    conn = case(calls=(OUT, call), second_phone=True)
    verdict, got, *_ = called(conn, f"On June 2, 2026, {NUM} called Item 1.")
    assert verdict is not Verdict.CONTRADICTED
    assert call[0] in one(got, "caller").detail
    two = dict(accounts=[], duration={"as_written": "two minutes"})
    verdict, *_ = called(conn, TWO_MINUTES, **two)
    assert verdict is not Verdict.CONTRADICTED


@pytest.mark.parametrize(
    ("owner2", "verdict"), [(REYES, Verdict.UNPROVEN), (ORLOV, Verdict.CONTRADICTED)]
)
def test_a_phone_confirmed_as_the_numbers_user_may_be_the_numbers(
    owner2: str, verdict: Verdict
) -> None:
    # the second phone's log leaves its own side blank, and stores its own Viber number, SPARE
    call = ("c:p2:b", None, MINE, AT_5, 125, "unknown", "outgoing")
    conn = case(calls=(OUT, call), second_phone=True, owner2=owner2)
    conn.execute("UPDATE accounts SET device_id = NULL WHERE device_id = 'dev:p2'")
    conn.execute(
        "INSERT INTO accounts VALUES ('own2', 'p2', 'x', 'dev:p2', 'Viber', ?, NULL)", (SPARE,)
    )
    two = dict(accounts=[], duration={"as_written": "two minutes"})
    assert called(conn, TWO_MINUTES, **two)[0] is verdict
    assert called(conn, f"On June 2, 2026, {NUM} called Item 1.")[0] is verdict


def test_two_calls_by_one_caller_on_another_app_are_not_said_to_differ() -> None:
    calls = tuple(
        (f"c:p1:{x}", HIS, MINE, f"2026-06-02T1{x}:00:00Z", 30, "FaceTime") for x in (5, 7)
    )
    earlier = ("c:p1:0", HIS, MINE, "2026-04-02T15:00:00Z", 30)
    _, got, *_ = called(case(calls=(earlier, *calls)), f"On June 2, 2026, {NUM} called Item 1.")
    r = one(got, "caller")
    assert r.outcome is OPEN
    assert "do not all say the same caller" not in r.detail
    assert "These calls do not settle who placed the call the claim means" in r.detail


def test_a_call_a_shared_side_or_another_app_leaves_out_does_not_open_a_pass() -> None:
    calls = (
        ("c:p1:a", HIS, MINE, "2026-06-02T15:00:00Z", 30),
        ("c:p1:b", None, None, AT_5, 125, "WhatsApp", "incoming"),
    )
    _, got, *_ = called(case(calls=calls), f"On June 2, 2026, {NUM} called Item 1.")
    assert one(got, "caller").outcome is PASS


@pytest.mark.parametrize("owner2", [REYES, None])
def test_the_other_phones_copy_of_the_same_call_leaves_the_fail(owner2: str | None) -> None:
    # both logs hold the one call, and each says Item 1 placed it
    copy = ("c:p2:a", MINE, HIS, "2026-06-02T15:00:03Z", 30)
    conn = case(calls=(OUT, copy), second_phone=True, owner2=owner2)
    for text, more in (
        (f"On June 2, 2026, {NUM} called Item 1.", {}),
        ("On June 2, 2026, Marcus Reyes called Item 1.",
         dict(people=["Marcus Reyes"], accounts=[])),
    ):  # fmt: skip
        verdict, got, *_ = called(conn, text, **more)
        assert (one(got, "caller").outcome, verdict) == (FAIL, Verdict.CONTRADICTED), text


@pytest.mark.parametrize(
    "missed",
    [
        ("c:p2:a", MINE, HIS, "2026-06-02T15:00:01Z", 0, "unknown", "missed"),
        ("c:p1:b", HIS, MINE, AT_5, 0, "FaceTime", "missed"),
    ],
)
def test_a_missed_call_of_no_seconds_is_no_two_minute_call(missed: Row) -> None:
    two = dict(accounts=[], duration={"as_written": "two minutes"})
    verdict, *_ = called(case(calls=(OUT, missed), second_phone=True), TWO_MINUTES, **two)
    assert verdict is Verdict.CONTRADICTED
    # and it may be a call of "less than a minute", as one on the searched log is
    less = TWO_MINUTES.replace("two minutes", "less than a minute")
    calls = ((*OUT[:4], 300), missed)
    verdict, *_ = called(case(calls=calls, second_phone=True), less, accounts=[],
                         duration={"as_written": "less than a minute"})  # fmt: skip
    assert verdict is not Verdict.CONTRADICTED


def test_a_call_from_a_look_alike_number_is_not_one_the_phone_placed() -> None:
    calls = (
        ("c:p1:a", HIS, MINE, "2026-06-02T15:00:00Z", 30),
        ("c:p1:b", "2125550199", MINE, AT_5, 125, "WhatsApp", "incoming"),
    )
    _, got, *_ = called(case(calls=calls), f"On June 2, 2026, Item 1 called {NUM}.")
    assert one(got, "caller").outcome is FAIL


def test_a_call_that_names_several_people_keeps_a_caller_fail_away() -> None:
    from core.ingest.account_codes import encoder

    conn = case(calls=(OUT, ("c:p1:h", HIS, MINE, "2026-03-02T15:00:00Z", 30),
                       ("c:p1:g", SPARE, MINE, AT_5, 125)))  # fmt: skip
    code = encoder(conn, "p1")
    named = {"callers": code([f"a:p1:unknown:{n}" for n in (SPARE, HIS)]),
             "callees": code([f"a:p1:unknown:{MINE}"])}  # fmt: skip
    conn.execute(
        "INSERT INTO source_coverage (source_id, importer, importer_version, payload_json)"
        " VALUES ('p1', 'ufdr', '1', ?)",
        (json.dumps({"calls_naming_several_on_a_side": {"c:p1:g": named}}),),
    )
    verdict, got, *_ = called(conn, f"On June 2, 2026, {NUM} called Item 1.")
    assert verdict is not Verdict.CONTRADICTED
    assert "c:p1:g" in one(got, "caller").detail


def test_calls_on_other_apps_alone_are_said() -> None:
    calls = (("c:p1:z", MINE, HIS, "2026-04-02T15:00:00Z", 40), (*OUT, "WhatsApp"))
    two = dict(accounts=[], duration={"as_written": "two minutes"})
    verdict, got, *_ = called(case(calls=calls), TWO_MINUTES, **two)
    assert verdict is Verdict.UNPROVEN
    assert (
        "No call on the phone's own call log is shown to be between them" in one(got, "time").detail
    )
    assert "c:p1:a on WhatsApp" in one(got, "time").detail


# ---------------------------------------------------------------- an account two people use


def test_records_on_a_persons_own_number_settle_what_a_shared_one_leaves_open() -> None:
    links = {HIS: (REYES, ORLOV), SPARE: (REYES,)}
    own = ("c:p1:a", SPARE, MINE, "2026-06-02T15:00:00Z", 300)
    shared = ("c:p1:b", HIS, MINE, AT_5, 125)
    text = "On June 2, 2026, Marcus Reyes called Item 1."
    more = dict(people=["Marcus Reyes"], accounts=[])
    _, got, *_ = called(case(calls=(own, shared), links=links), text, **more)
    r = one(got, "caller")
    assert (r.outcome, r.record_ids) == (PASS, ("c:p1:a",)), r.detail
    assert "are left out, as more than one person is confirmed to use it" in r.detail
    _, got, *_ = called(case(calls=(shared,), links=links), text, **more)
    assert one(got, "caller").outcome is OPEN


def test_an_answer_never_rests_on_another_shared_account() -> None:
    # two numbers, each with two confirmed users: either alone would leave the other's calls in
    links = {HIS: (REYES, ORLOV), SPARE: (REYES, ORLOV)}
    calls = (
        ("c:p1:a", HIS, MINE, "2026-06-02T15:54:10Z", 30),
        ("c:p1:b", SPARE, MINE, "2026-06-02T15:51:00Z", 30),
    )
    more = dict(people=["Marcus Reyes"], accounts=[])
    text = "On June 2, 2026, Marcus Reyes called Item 1."
    _, got, *_ = called(case(calls=calls, links=links), text, **more)
    assert one(got, "caller").outcome is OPEN
    # a call on Reyes's own number, on another app than the shared one's calls that day
    links = {HIS: (REYES, ORLOV), SPARE: (REYES,)}
    calls = (
        ("c:p1:a", MINE, SPARE, "2026-06-02T15:00:00Z", 30),
        ("c:p1:b", MINE, HIS, AT_5, 30),
        ("c:p1:w", MINE, HIS, "2026-05-09T17:00:00Z", 30, "WhatsApp"),
    )
    assert called(case(calls=calls, links=links), text, **more)[0] is Verdict.CONTRADICTED


def test_a_shared_number_stored_on_one_app_is_the_phones_on_its_call_log_too() -> None:
    links = {HIS: (REYES,), MINE: (ORLOV,)}
    conn = case(calls=(("c:p1:a", None, HIS, AT_5, 30, "unknown", "outgoing"),), links=links)
    conn.execute("DELETE FROM calls WHERE id IN ('c:p1:01', 'c:p1:12')")
    conn.execute("DELETE FROM identity_links WHERE account_id = ?", (f"a:p1:unknown:{MINE}",))
    conn.execute("DELETE FROM accounts WHERE id = ?", (f"a:p1:unknown:{MINE}",))
    more = dict(people=["Luis Diaz", "Marcus Reyes"], accounts=[], phones=[])
    verdict, *_ = called(conn, "On June 2, 2026, Marcus Reyes called Luis Diaz.", **more)
    assert verdict is Verdict.UNPROVEN


def test_a_blank_side_on_a_phone_two_people_use_does_not_show_which() -> None:
    links = {HIS: (REYES,), MINE: (ORLOV,)}
    calls = (("c:p1:a", None, HIS, "2026-06-02T15:00:00Z", 30, "unknown", "outgoing"),)
    text = "On June 2, 2026, Marcus Reyes called Luis Diaz."
    more = dict(people=["Luis Diaz", "Marcus Reyes"], accounts=[], phones=[])
    verdict, got, *_ = called(case(calls=calls, links=links), text, **more)
    assert verdict is Verdict.UNPROVEN
    assert "has 2 confirmed users" in one(got, "caller").detail
    verdict, *_ = called(case(calls=calls), text, **more)
    assert verdict is Verdict.CONTRADICTED


# ---------------------------------------------------------------- a claim that names no app


@pytest.mark.parametrize(
    ("app", "seconds", "outcome"),
    [
        ("Viber", None, OPEN),  # its length is not known, so it does not show the claim's call
        ("Viber", 120, PASS),
        ("unknown", None, OPEN),  # the same on the phone's own call log
    ],
)
def test_a_call_with_no_length_on_another_app_does_not_show_who_called(
    app: str, seconds: int | None, outcome: CheckOutcome
) -> None:
    """ "(212) 555-0111 called Marcus Reyes at about 11:54 a.m. for two minutes"."""
    calls = (
        ("c:p1:a", HIS, MINE, "2026-06-02T15:50:00Z", 120),
        ("c:p1:b", MINE, HIS, "2026-06-02T15:54:00Z", seconds, app),
    )
    number = [f"a:p1:unknown:{MINE}"]
    r = check(
        case(calls=calls),
        "caller",
        person_ids=[REYES],
        account_ids=number,
        sent_by=number,
        channels=["call", "unknown"],
        duration_s=(90, 150),
        window=window(
            datetime(2026, 6, 2, 11, 39), datetime(2026, 6, 2, 12, 9), "at about 11:54 a.m."
        ),
    )
    assert r.outcome is outcome, r.detail
    assert "c:p1:b" in r.record_ids


@pytest.mark.parametrize(
    ("app", "others", "outcome"),
    [
        ("Viber", False, OPEN),
        ("unknown", False, OPEN),
        ("Viber", True, FAIL),  # confirmed as a third person's
    ],
)
def test_a_call_with_an_untied_number_on_any_app_keeps_the_length_fail_away(
    app: str, others: bool, outcome: CheckOutcome
) -> None:
    calls = (
        ("c:p1:a", MINE, HIS, "2026-06-02T15:00:00Z", 30),
        ("c:p1:b", MINE, HIS, "2026-06-03T15:00:00Z", 125),
        ("c:p1:c", MINE, SPARE, "2026-06-02T17:00:00Z", 125, app),
    )
    conn = case(calls=calls, links={HIS: (REYES,)} | ({SPARE: (ORLOV,)} if others else {}))
    r = check(
        conn,
        "record_time",
        person_ids=[DIAZ, REYES],
        device_ids=["dev:p1"],
        channels=["call", "unknown"],
        duration_s=(90, 150),
        window=DAY,
    )
    assert r.outcome is outcome, r.detail
    assert ("c:p1:c" in r.record_ids) == (outcome is OPEN)


def test_the_caller_fail_reads_an_untied_number_on_any_app() -> None:
    calls = (
        ("c:p1:a", MINE, HIS, "2026-06-02T15:00:00Z", 30),
        ("c:p1:c", SPARE, MINE, AT_5, 30, "Viber"),
    )
    more = dict(people=["Marcus Reyes"], accounts=[])
    text = "On June 2, 2026, Marcus Reyes called Item 1."
    verdict, got, *_ = called(case(calls=calls), text, **more)
    assert (one(got, "caller").outcome, verdict) == (OPEN, Verdict.UNPROVEN)
    links = {HIS: (REYES,), SPARE: (ORLOV,)}
    verdict, *_ = called(case(calls=calls, links=links), text, **more)
    assert verdict is Verdict.CONTRADICTED


# ---------------------------------------------------------------- a shared account in a group


@pytest.mark.parametrize("shared", [True, False])
@pytest.mark.parametrize("way", [dict(sent_by=[DIAZ]), dict(each_way=True)])
def test_a_shared_senders_message_to_the_persons_own_account_is_not_shown_as_theirs(
    way: dict[str, Any], shared: bool
) -> None:
    msgs = (
        ("m:p1:1", SPARE, HIS, "2026-06-02T15:00:00Z", "one"),
        ("m:p1:2", SPARE, HIS, "2026-06-02T16:00:00Z", "two"),
        ("m:p1:3", HIS, MINE, "2026-06-02T17:00:00Z", "three"),
    )
    links = {HIS: (REYES,), MINE: (DIAZ,), SPARE: (DIAZ, ORLOV) if shared else (DIAZ,)}
    conn = case(msgs, links=links, owner=None)
    conn.executemany(
        "INSERT INTO message_recipients (message_id, account_id) VALUES (?, ?)",
        [(f"m:p1:{n}", f"a:p1:Viber:{MINE}") for n in (1, 2)],
    )
    more = dict(person_ids=[DIAZ, REYES], device_ids=["dev:p1"], channels=["Viber"], window=DAY)
    r = check(conn, "message_count", expected_count=2, count_op="ge", **more, **way)
    assert r.outcome is (OPEN if shared else PASS), r.detail
    assert (ORLOV in r.detail) is shared


# ---------------------------------------------------------------- lines that were untrue


def test_the_time_check_names_the_app_it_searched_and_the_message_it_found() -> None:
    calls = (("c:p1:a", MINE, HIS, "2026-06-02T15:00:00Z", 30),)
    text = "On June 2, 2026, there was a FaceTime call between Luis Diaz and Marcus Reyes."
    conn = case(calls=(*calls, ("c:p1:z", MINE, HIS, "2026-07-02T15:00:00Z", 30, "FaceTime")))
    _, got, *_ = called(conn, text, people=["Luis Diaz", "Marcus Reyes"], accounts=[], phones=[],
                        channels=["call", "FaceTime"])  # fmt: skip
    assert "calls on facetime" in one(got, "time").searched.lower()
    # a message that stores no receiver is not "None found"
    msgs = (("m:p1:1", HIS, None, "2026-06-02T16:00:00Z", WORDS),)
    _, got, *_ = texted(case(msgs), REYES, DIAZ)
    assert "None found" not in one(got, "time").detail
    assert "m:p1:1" in one(got, "time").detail


# ---------------------------------------------------------------- a claim's own words


@pytest.mark.parametrize("name", ["Item 1", "TARGET PHONE 2", "the BURNER"])
def test_a_number_in_the_phones_name_is_no_count(name: str) -> None:
    msgs = tuple(
        (
            f"m:p1:{i}",
            MINE if i % 2 else HIS,
            HIS if i % 2 else MINE,
            f"2026-06-02T1{i}:00:00Z",
            "x",
        )
        for i in range(6)
    )
    text = f"On June 2, 2026, {name} exchanged Viber messages with {NUM}."
    row = dict(people=[], quoted_text="", channels=["Viber"], phones=[name], window=JUNE_2,
               accounts=[{"as_written": NUM, "app": "Viber"}])  # fmt: skip
    _, got, made, drops = audit(case(msgs, label=name), text, proposal("message_count", **row))
    assert [(a.params.count_op, a.params.expected_count) for a in made] == [("ge", 2)], drops
    assert one(got, "count").outcome is PASS
    # a model that reads the "1" of "Item 1" as a count is refused, and nothing is contradicted
    verdict, *_ = audit(
        case(msgs, label=name),
        text,
        proposal("message_count", **row, count={"value": 1}),
    )
    assert verdict is Verdict.UNPROVEN


def test_a_stated_count_beside_a_phones_number_is_still_read() -> None:
    calls = tuple(
        (f"c:p1:{i}", MINE, HIS, f"2026-06-02T1{i}:00:00Z", 60, "Viber") for i in range(3)
    )
    text = f"On June 2, 2026, Item 1 had three Viber calls with {NUM}."
    _, _, made, _ = called(case(calls=calls), text, channels=["call", "Viber"],
                           accounts=[{"as_written": NUM, "app": "Viber"}])  # fmt: skip
    assert [a.params.expected_count for a in made if a.template_id == "message_count"] == [3]


@pytest.mark.parametrize(
    ("words", "op"),
    [
        ("no more than five calls", "le"),
        ("not more than five calls", "le"),
        ("up to five calls", "le"),
        ("a maximum of five calls", "le"),
        ("five calls or less", "le"),
        ("five calls at most", "le"),
        ("no fewer than five calls", "ge"),
        ("no less than five calls", "ge"),
        ("a minimum of five calls", "ge"),
        ("five or more calls", "ge"),
        ("five calls", "eq"),
        ("exactly five calls", "eq"),
        ("a total of five Viber calls", "eq"),
        ("only five calls", "eq"),
        ("five calls to 212-555-0199", "eq"),
        ("five calls to 26266", "eq"),
        ("five calls (or more)", "ge"),
        ("at a minimum five calls", "ge"),
    ],
)
def test_a_counts_bound_is_read_as_written(words: str, op: str) -> None:
    assert count_op(f"On June 2, 2026, PETROV and REYES had {words}.", 5) == op


@pytest.mark.parametrize(
    "words",
    [
        "had three or five calls",
        "had three to five calls",
        "had five or six calls",
        "had five calls or so",
        "had close to five calls",
        "had as many as five calls",
        "had in excess of five calls",
        "had ~5 calls",
        "had five more calls",
        "had five of the calls",
        "did not have five calls",
        "never had five calls",
        "had more than five calls",
    ],
)
def test_a_count_that_is_no_exact_number_is_refused(words: str) -> None:
    with pytest.raises(Reject):
        count_op(f"On June 2, 2026, PETROV and REYES {words}.", 5)


# ---------------------------------------------------------------- "a text message"


@pytest.mark.parametrize("service", ["imessage", "mms", "rcs", "sms", None])
def test_a_text_message_may_be_stored_as_any_phone_message_service(service: str | None) -> None:
    msgs = (
        ("m:p1:0", MINE, HIS, "2026-06-01T16:00:00Z", "first", "SMS", "imessage"),
        ("m:p1:1", HIS, MINE, "2026-06-02T16:00:00Z", WORDS, "SMS", service),
    )
    _, got, made, _ = texted(case(msgs), REYES, DIAZ, app="SMS")
    assert {r.outcome for r in got} == {PASS}, [r.detail for r in got]
    assert all("imessage" not in a.text for a in made)  # the claim's app, not a list of services
    verdict, *_ = texted(case(msgs), DIAZ, REYES, app="SMS")
    assert verdict is Verdict.CONTRADICTED


def test_a_claim_that_says_sms_is_not_answered_by_an_imessage() -> None:
    msgs = (("m:p1:1", HIS, MINE, "2026-06-02T16:00:00Z", WORDS, "SMS", "imessage"),)
    text = f'On June 2, 2026, Marcus Reyes sent Luis Diaz an SMS message that read "{WORDS}".'
    verdict, got, *_ = audit(
        case(msgs),
        text,
        proposal("sender", people=["Marcus Reyes"], quoted_text=WORDS, channels=["SMS"]),
        proposal("record_time", people=["Marcus Reyes", "Luis Diaz"], quoted_text=WORDS,
                 channels=["SMS"], window=JUNE_2),
    )  # fmt: skip
    r = one(got, "sender")
    assert (verdict, r.outcome) == (Verdict.UNPROVEN, OPEN)
    assert "is stored as IMESSAGE, so it may not be the message the claim means" in r.detail
    assert "can be written for each other" not in r.detail


def test_a_case_whose_sms_app_holds_only_sms_keeps_its_rows() -> None:
    msgs = (("m:p1:1", HIS, MINE, "2026-06-02T16:00:00Z", WORDS, "SMS", "sms"),)
    _, _, made, _ = texted(case(msgs), REYES, DIAZ, app="SMS")
    assert {a.params.channels for a in made} == {("SMS",)}


# ---------------------------------------------------------------- other explanations


def test_calls_that_name_only_the_other_side_count_in_the_other_explanations() -> None:
    # an iPhone's call log stores the other side alone
    calls = (
        ("c:p1:a", None, HIS, "2026-06-02T16:00:00Z", 125),
        ("c:p1:b", HIS, None, "2026-06-02T17:00:00Z", 0),
    )
    msgs = (("m:p1:1", MINE, HIS, "2026-05-02T16:00:00Z", "hi"),)
    conn = case(msgs, calls)
    text = "On June 2, 2026, Luis Diaz and Marcus Reyes had no contact on Viber."
    both = ["Luis Diaz", "Marcus Reyes"]
    none = proposal("no_contact", people=both, channels=["Viber"], quoted_text="", window=JUNE_2)
    _, _, made, _ = audit(conn, text, none, kind=ClaimType.ABSENCE)
    (other,) = [x for x in explain.alternatives(explain.load(conn), made) if x.kind == "other_app"]
    assert [f.record_id for f in other.fits] == ["c:p1:a", "c:p1:b"]
    # 4 p.m. on the phone's clock holds no call; 4 p.m. UTC does
    at = W("On June 2, 2026, at 4:00 p.m.", "2026-06-02T16:00:00", "2026-06-02T16:01:00")
    when = proposal("record_time", people=both, channels=["call"], quoted_text="", window=at)
    _, _, made, _ = audit(
        conn, "On June 2, 2026, at 4:00 p.m., Luis Diaz called Marcus Reyes.", when
    )
    assert "clock" in {x.kind for x in explain.alternatives(explain.load(conn), made)}


# ---------------------------------------------------------------- a quote of emoji


@pytest.mark.parametrize(
    ("quote", "text", "found"),
    [
        ("\U0001f44d", "\U0001f44d", True),
        ("\U0001f44d", "ok \U0001f44d", True),
        ("\U0001f44d", "\U0001f44d\U0001f3fd", True),  # the same sign in another skin tone
        ("\U0001f44d\U0001f3fd", "\U0001f44d", False),
        ("\U0001f468", "\U0001f468\u200d\U0001f469", False),  # one of a joined pair
        ("\U0001f469", "\U0001f468\u200d\U0001f469", False),
        ("\U0001f1f8\U0001f1fa", "\U0001f1fa\U0001f1f8\U0001f1fa\U0001f1f8", False),  # half flags
        ("\U0001f1fa\U0001f1f8", "\U0001f1ec\U0001f1e7\U0001f1fa\U0001f1f8", True),
        ("?", "ready?", False),
        ("\ufffc", "\ufffc", False),  # stands for an attachment
    ],
)
def test_a_quote_of_emoji_alone_is_matched_whole(quote: str, text: str, found: bool) -> None:
    assert verify_quote(quote, text) is found


def test_a_message_of_one_emoji_is_found_and_one_of_a_mark_is_said_not_searched() -> None:
    msgs = (("m:p1:1", HIS, MINE, "2026-06-02T16:00:00Z", "\U0001f44d"),
            ("m:p1:2", HIS, MINE, "2026-06-02T17:00:00Z", "?"))  # fmt: skip
    _, got, *_ = texted(case(msgs), REYES, DIAZ, "\U0001f44d")
    assert {r.outcome for r in got} == {PASS}
    verdict, got, *_ = texted(case(msgs), REYES, DIAZ, "?")
    assert verdict is Verdict.UNPROVEN
    assert all("Not searched: the quoted text has no letter" in r.detail for r in got)


@pytest.mark.parametrize("sign", ["\u203c\ufe0f", "\u2194\ufe0f", "\u25fe", "#\ufe0f\u20e3"])
def test_an_emoji_unicode_files_as_a_mark_is_searched(sign: str) -> None:
    assert verify_quote(sign, sign)


@pytest.mark.parametrize(
    "said",
    ["\U0001f44d not coming tonight, call it off", "\U0001f44d\U0001f44e", "\U0001f44d \U0001f44e"],
)
def test_an_emoji_beside_other_words_is_not_the_emoji_alone(said: str) -> None:
    for day in ("02", "09"):
        msgs = (("m:p1:1", HIS, MINE, f"2026-06-{day}T16:00:00Z", said),)
        _, got, *_ = texted(case(msgs), REYES, DIAZ, "\U0001f44d")
        assert {r.outcome for r in got} == {OPEN}
        assert repr(said) in one(got, "time").detail


@pytest.mark.parametrize(
    ("quote", "stored"),
    [
        ("\u2764\ufe0f", "\u2764"),  # one phone stores the style mark, another leaves it out
        ("\u2764", "\u2764\ufe0f"),
        ("love you \u2764\ufe0f", "love you \u2764"),
        ("\U0001f44d \U0001f44d", "\U0001f44d\U0001f44d"),
        ("\U0001f44d\U0001f44d", "\U0001f44d \U0001f44d"),
    ],
)
def test_one_emoji_stored_two_ways_is_one_emoji(quote: str, stored: str) -> None:
    msgs = (
        ("m:p1:1", HIS, MINE, "2026-06-02T16:00:00Z", stored),
        ("m:p1:2", HIS, MINE, "2026-06-09T16:00:00Z", quote),
    )
    _, got, *_ = texted(case(msgs), REYES, DIAZ, quote)
    assert {r.outcome for r in got} == {PASS}, one(got, "time").detail
    assert "an emoji in either style as the same" in one(got, "time").searched


# ---------------------------------------------------------------- where an account is printed


def test_two_accounts_shown_by_one_name_print_apart_and_are_searched_apart() -> None:
    from core.audit.retrieval import same_identifier_accounts
    from ui.identity_facts import account_label

    conn = case()
    ids = [f"acct:p1:snapchat:name:{chat}:Alex" for chat in ("t1", "t2")]
    for aid in ids:
        conn.execute(
            "INSERT INTO accounts VALUES (?, 'p1', 'x', NULL, 'Snapchat', 'Alex', 'Alex')", (aid,)
        )
    assert account_label(conn, ids[1]) == "Snapchat Alex (shown by name only)"
    assert same_identifier_accounts(conn, ids[:1]) == ids[:1]
