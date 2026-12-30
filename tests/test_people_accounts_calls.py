"""Checks on people, accounts and calls: the faults the 2026-12-30 bug hunt found, each beside a
neighbour whose answer must stay decided. Every value is invented."""

from __future__ import annotations

import json
import sqlite3
from typing import Any

import pytest

from core.audit.assumption_filler import LocalAssumptionFiller, Reject, count_op
from core.audit.assumptions import TemplateAssumptionBuilder
from core.audit.checks import run_checks
from core.audit.checks._common import account_key, fmt_key, key
from core.audit.quotes import verify_quote
from core.audit.rules import decide_verdict
from core.contracts import Assumption, CheckOutcome, CheckResult, ClaimType, Verdict
from core.db import apply_schema, connect
from core.hypotheses import explain
from core.pipeline import load_stipulations
from tests.checks.helpers import check, stipulate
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


def case(
    msgs: tuple[Row, ...] = (),
    calls: tuple[Row, ...] = (),
    links: dict[str, tuple[str, ...]] | None = None,
    owner: str | None = DIAZ,
    label: str = "Item 1",
    second_phone: bool = False,
) -> sqlite3.Connection:
    """One full extraction of Diaz's phone (and one of Reyes's). A message is (id, sender, to,
    time, words[, app[, service]]), a call (id, from, to, time, seconds[, app[, phone]]);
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
        conn.execute(
            "INSERT INTO calls (id, source_id, locator, device_id, app, from_account_id,"
            " to_account_id, direction, ts_utc, duration_s) VALUES (?, ?, 'x', ?, ?, ?, ?, ?, ?,"
            " ?)",
            (rid, p, f"dev:{p}", app, account(p, frm, app), account(p, to, app),
             "outgoing" if frm == own[p] else "incoming", ts, seconds),
        )  # fmt: skip
    for pid, name in NAMES.items():
        conn.execute("INSERT INTO persons VALUES (?, ?, 'expert:test')", (pid, name))
    if owner:
        stipulate(conn, owner, NAMES[owner], "dev:p1")
    if second_phone:
        stipulate(conn, REYES, NAMES[REYES], "dev:p2")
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


def test_a_message_from_someone_elses_confirmed_number_leaves_the_fail() -> None:
    msgs = (
        ("m:p1:1", SPARE, MINE, "2026-06-02T16:00:00Z", WORDS),
        ("m:p1:2", HIS, MINE, "2026-06-09T16:00:00Z", WORDS),
    )
    links = {HIS: (REYES,), SPARE: (ORLOV,)}
    _, got, *_ = texted(case(msgs, links=links), REYES, DIAZ)
    assert one(got, "time").outcome is FAIL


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
    a = account_key("acct:item1:signal:name:t1:Mike", "Signal", "Mike", "Mike")
    b = account_key("acct:item1:signal:name:t2:Mike", "Signal", "Mike", "Mike")
    assert a != b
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
    r = _same([("ivan_o", "Ivan"), ("7001001", "Marcus")], ["@ivan_o", "Marcus"], "Telegram")
    assert r.outcome is FAIL, r.detail  # two accounts, both found
    r = _same([("ivan_o", "Ivan")], ["ivan_o", "Ivan"], "Telegram")
    assert r.outcome is PASS, r.detail


@pytest.mark.parametrize("other", ["2125550199", "(212) 555-0199"])
def test_one_number_with_and_without_its_country_code_is_never_told_apart(other: str) -> None:
    r = _same([("+12125550199", "Reyes"), (other, "Marc")], ["Reyes", "Marc"], "Signal")
    assert r.outcome is OPEN, r.detail
    r = _same([("+12125550199", "Reyes"), ("3475550144", "Marc")], ["Reyes", "Marc"], "Signal")
    assert r.outcome is FAIL, r.detail  # another number is another account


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
