"""A count that says "at most" or "exactly" while a number nobody is tied to exchanged a message or
a call with one of the parties: that number may be the other party's too, so the count stays open
until an expert says whose it is. Every number, name and message is invented."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest

from core.audit.assumption_filler import LocalAssumptionFiller
from core.audit.assumptions import TemplateAssumptionBuilder
from core.audit.checks import run_checks
from core.audit.checks._common import apart_from_shared, case_data, reads_kept
from core.audit.checks._elsewhere import untied_rows
from core.audit.rules import decide_verdict
from core.contracts import (
    AssumptionParams,
    CheckResult,
    ClaimType,
    EvidenceItem,
    EvidenceStatus,
    ProvenanceTier,
    SourceRef,
    Stance,
    Verdict,
)
from core.pipeline import counted_records, load_stipulations
from eval.fidelity.check_statements import SENTENCE, Statements, _held
from tests.checks.helpers import check, stipulate, window
from tests.fake_model import FakeModel
from tests.test_affidavit_wording import claim, proposal
from tests.test_loose_time import _window
from tests.test_people_accounts_calls import (
    DIAZ,
    FAIL,
    HIS,
    JUNE_2,
    MINE,
    NAMES,
    OPEN,
    ORLOV,
    PASS,
    REYES,
    SPARE,
    case,
)

NUMBER = {1: "one Viber message", 2: "two Viber messages"}
FIFTH = "+13475550166"
DIAL = "2026-06-02T18:00:00Z"
LINKS = {MINE: (DIAZ,), HIS: (REYES,)}
DAY = window(datetime(2026, 6, 2), datetime(2026, 6, 3))
HIS_ID = f"a:p1:Viber:{HIS}"


def texts(*pairs: tuple[str, str | None], app: str = "Viber") -> tuple[tuple[Any, ...], ...]:
    """Messages on June 2, one an hour, each (from, to)."""
    return tuple(
        (f"msg:p1:{i}", frm, to, f"2026-06-02T{9 + i:02}:00:00Z", f"words {i}", app)
        for i, (frm, to) in enumerate(pairs, 1)
    )


def rings(*pairs: tuple[str, str | None], app: str = "Viber") -> tuple[tuple[Any, ...], ...]:
    """Calls on June 2, one an hour, each (from, to)."""
    return tuple(
        (f"call:p1:{i}", frm, to, f"2026-06-02T{12 + i}:00:00Z", 60, app)
        for i, (frm, to) in enumerate(pairs, 1)
    )


def held(msgs: Any = (), calls: Any = (), links: Any = None, **more: Any) -> sqlite3.Connection:
    """Item 1, whose people are known by confirmed links alone."""
    return case(msgs, calls, links=LINKS | (links or {}), owner=None, **more)


def count(conn: sqlite3.Connection, op: str, n: int, **more: Any) -> CheckResult:
    given = dict(person_ids=[DIAZ, REYES], device_ids=["dev:p1"], channels=["Viber"], window=DAY)
    return check(conn, "message_count", expected_count=n, count_op=op, **(given | more))


def call_count(conn: sqlite3.Connection, op: str, n: int, **more: Any) -> CheckResult:
    return count(conn, op, n, **({"channels": ["call", "Viber"]} | more))


BOTH = texts((SPARE, MINE), (HIS, MINE))  # one from a number nobody is tied to, one from Reyes's


@pytest.mark.parametrize(("op", "n"), [("le", 1), ("eq", 1)])
def test_a_message_with_an_untied_number_holds_the_count_open(op: str, n: int) -> None:
    r = count(held(BOTH), op, n)
    assert r.outcome is OPEN
    assert "Counted 1" in r.detail
    assert SPARE in r.detail and "People and accounts" in r.detail
    assert set(r.record_ids) == {"msg:p1:1", "msg:p1:2"}


@pytest.mark.parametrize("op", ["le", "eq"])
def test_without_such_a_number_the_count_passes(op: str) -> None:
    r = count(held(texts((HIS, MINE))), op, 1)
    assert r.outcome is PASS
    assert "People and accounts" not in r.detail


def test_at_most_stands_when_every_such_message_still_fits() -> None:
    r = count(held(BOTH), "le", 2)
    assert r.outcome is PASS
    # it changes nothing, so it is neither cited nor named
    assert r.record_ids == ("msg:p1:2",) and SPARE not in r.detail


def test_at_least_is_never_touched() -> None:
    assert count(held(BOTH), "ge", 1).outcome is PASS
    r = count(held(BOTH), "ge", 2)
    assert r.outcome is OPEN and SPARE not in r.detail and r.record_ids == ("msg:p1:2",)


@pytest.mark.parametrize("op", ["le", "eq"])
def test_too_many_counted_still_fails(op: str) -> None:
    r = count(held(texts((SPARE, MINE), (HIS, MINE), (MINE, HIS))), op, 1)
    assert r.outcome is FAIL
    assert "msg:p1:1" not in r.record_ids and SPARE not in r.detail


def test_a_message_the_party_sent_to_such_a_number_counts_against_it_too() -> None:
    assert count(held(texts((MINE, SPARE), (HIS, MINE))), "le", 1).outcome is OPEN


def test_the_number_may_be_either_partys() -> None:
    # Reyes's number wrote to it: it may be Diaz's
    assert count(held(texts((HIS, SPARE), (HIS, MINE))), "le", 1).outcome is OPEN


def test_only_the_side_that_is_counted_holds() -> None:
    """ "Reyes sent at most one": a message Diaz sent to such a number is none of Reyes's."""
    by_him = held(texts((SPARE, MINE), (HIS, MINE)))
    to_him = held(texts((MINE, SPARE), (HIS, MINE)))
    assert count(by_him, "le", 1, sent_by=[REYES]).outcome is OPEN
    assert count(to_him, "le", 1, sent_by=[REYES]).outcome is PASS
    assert count(to_him, "le", 0, sent_by=[DIAZ]).outcome is OPEN


@pytest.mark.parametrize(
    "msgs",
    [
        texts((SPARE, MINE), (HIS, MINE), app="Signal")[:1] + texts((HIS, MINE), (HIS, MINE))[1:],
        ((*texts((SPARE, MINE))[0][:3], "2026-06-04T12:00:00Z", "later", "Viber"), BOTH[1]),
    ],
    ids=["another app", "another day"],
)
def test_other_messages_with_such_a_number_hold_nothing(msgs: Any) -> None:
    assert count(held(msgs), "le", 1).outcome is PASS


def test_a_message_between_two_such_numbers_may_be_the_twos() -> None:
    """Each may have another number, as a call's length is read (`_untied_calls`)."""
    r = count(held(texts((SPARE, FIFTH), (HIS, MINE))), "le", 1)
    assert r.outcome is OPEN and SPARE in r.detail and FIFTH in r.detail
    third = held(texts((SPARE, FIFTH), (HIS, MINE)), links={FIFTH: (ORLOV,)})
    assert count(third, "le", 1).outcome is PASS


@pytest.mark.parametrize("third", [False, True])
def test_a_known_receiver_beside_two_such_numbers_takes_nothing_away(third: bool) -> None:
    """A group message from one number nobody is tied to, to another and to a known third person
    (CodeRabbit on #423)."""
    known = "+13475550155"
    msgs = (*texts((HIS, MINE), (SPARE, FIFTH)), (LATER[0], known, *LATER[2:]))
    conn = held(msgs, links={known: (ORLOV,)} if third else {})
    conn.execute(
        "INSERT INTO message_recipients (message_id, account_id) VALUES ('msg:p1:2', ?)",
        (f"a:p1:Viber:{known}",),
    )
    assert count(conn, "le", 1).outcome is OPEN
    assert "msg:p1:2" in count(conn, "le", 1).record_ids
    tied = held(msgs, links={known: (ORLOV,), FIFTH: (ORLOV,)})
    assert count(tied, "le", 1).outcome is PASS


def test_a_doubtful_link_is_read_as_no_link_while_reads_are_kept() -> None:
    """The case is read again without a link on a name two people may share; the rows kept from
    the first read are not that read's (CodeRabbit on #423)."""
    conn = held(texts((HIS, MINE), (SPARE, FIFTH)), links={SPARE: (ORLOV,)})
    given = dict(person_ids=[DIAZ, REYES], device_ids=["dev:p1"], channels=["Viber"], window=DAY)
    p = AssumptionParams(expected_count=1, count_op="le", **given)
    with reads_kept(conn):
        data = case_data(conn)
        ids = tuple(
            {a.id for a in data.accounts.values() if a.identifier == n} for n in (MINE, HIS)
        )
        first = untied_rows(data, p, ids, ["p1"], ["Viber"], DAY, calls=False)
        spare = next(a.key for a in data.accounts.values() if a.identifier == SPARE)
        rest, _ = apart_from_shared(data, set(), {spare})
        again = untied_rows(rest, p, ids, ["p1"], ["Viber"], DAY, calls=False)
    assert ([r.id for r in first], [r.id for r in again]) == ([], ["msg:p1:2"])


def test_a_message_with_no_usable_time_may_be_in_the_window() -> None:
    undated = (*texts((SPARE, MINE))[0][:3], None, "no time", "Viber")
    r = count(held((undated, BOTH[1])), "le", 1)
    assert r.outcome is OPEN and SPARE in r.detail


# ------------------------------------------------------------------ what the expert can do


def test_a_number_confirmed_as_a_third_persons_holds_nothing() -> None:
    assert count(held(BOTH, links={SPARE: (ORLOV,)}), "le", 1).outcome is PASS
    assert count(held(BOTH, links={SPARE: (ORLOV,)}), "eq", 1).outcome is PASS


def test_a_number_confirmed_as_the_other_partys_is_counted() -> None:
    conn = held(BOTH, links={SPARE: (REYES,)})
    assert count(conn, "le", 1).outcome is FAIL
    assert count(conn, "eq", 2).outcome is PASS


def test_a_number_the_expert_said_is_not_his_holds_nothing() -> None:
    conn = held(BOTH)
    conn.execute(
        "INSERT INTO identity_links VALUES ('l:no', ?, ?, 'rejected', 'inferred', 't',"
        " 'expert:test', '2026-12-01T00:00:00Z')",
        (f"a:p1:Viber:{SPARE}", REYES),
    )
    assert count(conn, "le", 1).outcome is PASS


# ------------------------------------------------------------------ who the claim names


def test_a_claim_about_a_number_is_about_that_account_alone() -> None:
    conn = held(BOTH)
    r = count(conn, "le", 1, person_ids=[DIAZ], account_ids=[HIS_ID])
    assert r.outcome is PASS
    assert count(conn, "eq", 1, person_ids=[DIAZ], account_ids=[HIS_ID]).outcome is PASS


@pytest.mark.parametrize(
    ("shown", "outcome"), [("Marcus R", OPEN), ("@marcus_r", PASS), (None, PASS)]
)
def test_a_name_an_account_shows_may_be_on_the_other_number_too(
    shown: str | None, outcome: Any
) -> None:
    conn = held(BOTH)
    conn.execute("UPDATE accounts SET display_name = ? WHERE id = ?", (shown, HIS_ID))
    given = {"handles": [shown]} if shown else {"account_ids": [HIS_ID]}
    assert count(conn, "le", 1, person_ids=[DIAZ], **given).outcome is outcome


# ------------------------------------------------------------------ calls


@pytest.mark.parametrize(("op", "n"), [("le", 1), ("eq", 1)])
def test_a_call_with_an_untied_number_holds_the_count_open(op: str, n: int) -> None:
    r = call_count(held(calls=rings((SPARE, MINE), (HIS, MINE))), op, n)
    assert r.outcome is OPEN
    assert SPARE in r.detail and "People and accounts" in r.detail
    assert set(r.record_ids) == {"call:p1:1", "call:p1:2"}


def test_calls_that_still_fit_or_are_the_other_sides_hold_nothing() -> None:
    conn = held(calls=rings((SPARE, MINE), (HIS, MINE)))
    assert call_count(conn, "le", 2).outcome is PASS
    assert call_count(conn, "ge", 1).outcome is PASS
    assert call_count(conn, "le", 1, called_by=[REYES]).outcome is OPEN
    out = held(calls=rings((MINE, SPARE), (HIS, MINE)))
    assert call_count(out, "le", 1, called_by=[REYES]).outcome is PASS
    tied = held(calls=rings((SPARE, MINE), (HIS, MINE)), links={SPARE: (ORLOV,)})
    assert call_count(tied, "le", 1).outcome is PASS


@pytest.mark.parametrize(("op", "n"), [("le", 1), ("eq", 1)])
@pytest.mark.parametrize(
    ("other", "links"),
    [
        ((SPARE, MINE), {}),  # a number nobody is tied to
        ((None, None), {}),  # no side stored
        ((MINE.lstrip("+"), MINE), {}),  # one line named on both sides
        ((SPARE, MINE), {SPARE: (ORLOV,)}),  # confirmed as a third person's
    ],
)
def test_a_count_that_names_no_app_reads_the_calls_on_other_apps(
    op: str, n: int, other: tuple[str | None, str | None], links: Any
) -> None:
    calls = (
        ("call:p1:1", HIS, MINE, "2026-06-02T13:00:00Z", 60),
        ("call:p1:2", *other, "2026-06-02T14:00:00Z", 60, "Viber", "incoming"),
    )
    conn = held(calls=calls, links=links)
    r = call_count(conn, op, n, channels=["call", "unknown"])
    assert r.outcome is (PASS if links else OPEN), r.detail
    assert ("call:p1:2" in r.record_ids) is not bool(links)
    assert call_count(conn, "ge", 1, channels=["call", "unknown"]).outcome is PASS
    # a claim that names WhatsApp says nothing about a call on Viber
    named = call_count(conn, op, 0, channels=["call", "WhatsApp"])
    assert "call:p1:2" not in named.record_ids


def test_a_call_whose_phone_side_is_blank_is_read_as_that_phones() -> None:
    """A log that leaves the phone's own side out: the phone is Diaz's, so a call with a number
    nobody is tied to may be one with Reyes. On Orlov's phone it is none of theirs."""
    calls = rings((SPARE, None), (HIS, MINE))
    mine = held(calls=calls)
    stipulate(mine, DIAZ, NAMES[DIAZ], "dev:p1")
    assert call_count(mine, "le", 1).outcome is OPEN
    assert "call:p1:1" in call_count(mine, "le", 1).record_ids
    his = ("call:p1:9", FIFTH, MINE, "2026-06-04T12:00:00Z", 60, "Viber")  # another day
    links = {HIS: (REYES,), MINE: (ORLOV,), FIFTH: (DIAZ,)}
    r = call_count(case((), (*calls, his), links=links, owner=ORLOV), "le", 1)
    assert r.detail.startswith("Counted 0 calls") and "call:p1:1" not in r.record_ids


def test_a_call_between_their_confirmed_accounts_on_another_app_is_never_dropped() -> None:
    """Ids nobody is tied to hold the count; once both are confirmed the call still does (CodeRabbit
    on #423). It settles nothing for a claim that names another app."""
    calls = (
        ("call:p1:1", HIS, MINE, "2026-06-02T13:00:00Z", 60),
        ("call:p1:2", "700100", "700200", "2026-06-02T14:00:00Z", 60, "Telegram", "incoming"),
    )
    on = {"channels": ["call", "unknown"]}
    conn = held(calls=calls, links={"700100": (REYES,), "700200": (DIAZ,)})
    for op, n in (("le", 1), ("eq", 1)):
        r = call_count(conn, op, n, **on)
        assert r.outcome is OPEN and set(r.record_ids) == {"call:p1:1", "call:p1:2"}
        assert "1 calls between them are on another app than the phone's own call log" in r.detail
        assert "No confirmed link" not in r.detail
    assert call_count(conn, "ge", 1, **on).outcome is PASS
    assert call_count(conn, "le", 1, **on, called_by=[DIAZ]).outcome is PASS  # Reyes placed it
    assert "call:p1:2" not in call_count(conn, "le", 0, channels=["call", "WhatsApp"]).record_ids
    for owner in (None, DIAZ):  # the phone's own side left out
        blank = ("call:p1:2", "700100", None, "2026-06-02T14:00:00Z", 60, "Telegram", "incoming")
        conn = case((), (calls[0], blank), links=LINKS | {"700100": (REYES,)}, owner=owner)
        r = call_count(conn, "le", 1, **on)
        assert r.outcome is OPEN and "call:p1:2" in r.record_ids
        assert "is with ." not in r.detail


@pytest.mark.parametrize(("kind", "outcome"), [("voice", PASS), ("video", OPEN), (None, OPEN)])
def test_a_sideless_call_of_another_kind_holds_nothing(kind: str | None, outcome: Any) -> None:
    calls = (
        ("call:p1:1", HIS, MINE, "2026-06-02T13:00:00Z", 60),
        ("call:p1:2", None, None, "2026-06-02T14:00:00Z", 60, "Viber", "incoming"),
    )
    conn = held(calls=calls)
    kinds = [("call:p1:1", "video"), *([("call:p1:2", kind)] if kind else [])]
    conn.executemany("INSERT INTO call_kinds VALUES (?, ?, 'x')", kinds)
    r = call_count(conn, "le", 1, channels=["call", "unknown"], call_kinds=["video"])
    assert r.outcome is outcome, r.detail


# ------------------------------------------------------------------ no contact


def absent(conn: sqlite3.Connection, **more: Any) -> CheckResult:
    given = dict(person_ids=[DIAZ, REYES], device_ids=["dev:p1"], channels=["Viber"], window=DAY)
    return check(conn, "no_contact", **(given | more))


LATER = ("msg:p1:9", HIS, MINE, "2026-06-04T12:00:00Z", "x", "Viber")  # Reyes, on another day


def test_no_contact_is_never_found_past_such_a_number() -> None:
    r = absent(held((*texts((SPARE, MINE)), LATER)))
    assert r.outcome is OPEN
    assert "Found none" not in r.detail
    assert SPARE in r.detail and "People and accounts" in r.detail and "msg:p1:1" in r.record_ids
    r = absent(held((LATER,), rings((SPARE, MINE))), channels=["call"])
    assert r.outcome is OPEN and SPARE in r.detail


def test_no_contact_stands_for_a_number_or_once_the_number_is_tied() -> None:
    msgs = (*texts((SPARE, MINE)), LATER)
    assert absent(held(msgs, links={SPARE: (ORLOV,)})).outcome is PASS
    apart = held(msgs)
    r = absent(apart, person_ids=[DIAZ], account_ids=[HIS_ID])
    assert r.outcome is PASS


def test_contact_found_is_still_found() -> None:
    assert absent(held(BOTH)).outcome is FAIL


# ------------------------------------------------------------------ the whole claim


def audit(conn: sqlite3.Connection, n: str, value: int, **decided: str) -> tuple[Verdict, Any]:
    """The claim's verdict and its checks, once an expert decided on the messages named ("m1")."""
    text = f"On June 2, 2026, Item 1 holds {n} {NUMBER[value]} between Luis Diaz and Marcus Reyes."
    row = proposal("message_count", people=[NAMES[DIAZ], NAMES[REYES]], quoted_text="",
                   channels=["Viber"], count={"value": value}, window=JUNE_2)  # fmt: skip
    filler = LocalAssumptionFiller(
        FakeModel(json.dumps({"assumptions": [row.model_dump()]})),
        conn,
        template="{claim} {paragraph} {templates} {channels}",
    )
    c = claim(text, ClaimType.COUNT)
    (a,) = TemplateAssumptionBuilder(filler).build(c)
    got = run_checks(a, conn)
    items = [
        EvidenceItem(
            id=f"ev:{m}",
            assumption_id=a.id,
            record_id=f"msg:p1:{m[1:]}",
            ref=SourceRef(source_id="p1", locator="x"),
            stance=Stance.SUPPORTS,
            quote="words",
            quote_verified=True,
            rationale="r",
            tier=ProvenanceTier.OBSERVED,
            status=EvidenceStatus(status),
            model_run_id=None,
        )
        for m, status in decided.items()
    ]
    out = frozenset(f"ev:{m}" for m, status in decided.items() if status == "dismissed")
    v = decide_verdict(c, [a], items, got, load_stipulations(conn), "run:t",
                       expert_dismissed=out, counted=counted_records(conn, got))  # fmt: skip
    return v.verdict, got


def test_at_most_waits_and_decides_once_the_number_is_tied() -> None:
    assert audit(held(BOTH), "at most", 1)[0] is Verdict.UNPROVEN
    assert audit(held(BOTH, links={SPARE: (ORLOV,)}), "at most", 1)[0] is Verdict.SUPPORTED
    assert audit(held(BOTH, links={SPARE: (REYES,)}), "at most", 1)[0] is Verdict.CONTRADICTED


def test_exactly_decides_once_the_number_is_tied_and_the_count_accepted() -> None:
    """An exact number always needs an expert (rules 0.11.0)."""
    assert audit(held(BOTH), "exactly", 1, m2="accepted")[0] is Verdict.UNPROVEN
    tied = held(BOTH, links={SPARE: (ORLOV,)})
    assert audit(tied, "exactly", 1, m2="accepted")[0] is Verdict.SUPPORTED
    tied = held(BOTH, links={SPARE: (REYES,)})
    assert audit(tied, "exactly", 1)[0] is Verdict.CONTRADICTED


def test_exactly_follows_the_expert_on_the_records_themselves() -> None:
    """Rule 2d: the number stands when the expert accepts as many and dismisses the rest."""
    done = dict(m1="dismissed", m2="accepted")
    assert audit(held(BOTH), "exactly", 1, **done)[0] is Verdict.SUPPORTED
    assert audit(held(BOTH), "exactly", 2, m1="accepted", m2="accepted")[0] is Verdict.SUPPORTED
    # "at most" is settled by whose the number is, never by accepted records
    assert audit(held(BOTH), "at most", 1, **done)[0] is Verdict.UNPROVEN


# ------------------------------------------------------------------ the citation tracer


def test_the_tracer_reads_the_line_and_finds_what_is_untrue_in_it(tmp_path: Path) -> None:
    conn = held(BOTH, rings((FIFTH, MINE)))
    conn.commit()
    with sqlite3.connect(tmp_path / "case.db") as to:
        conn.backup(to)
    s = Statements(tmp_path / "case.db")
    kind = "records with an account nobody is tied to"

    def bad(detail: str, r: CheckResult) -> list[str]:
        s.bad = []
        s.check("C1 x", detail, r.searched, list(r.record_ids))
        return [x for _, x in s.bad]

    r = count(conn, "le", 1)
    assert bad(r.detail, r) == [] and s.read[kind] == 1
    assert "1 message is with viber" in r.detail
    assert [m["n3"] for m in SENTENCE.finditer(r.detail)] == [None, "1"]
    for true, untrue in (
        ("1 message is with", "2 messages are with"),
        (SPARE, HIS),
        (SPARE, FIFTH),
        ("msg:p1:1", "msg:p1:2"),
        ("may be between the two", "are between the two"),
    ):
        assert true in r.detail and bad(r.detail.replace(true, untrue), r), untrue
    # a long list is cut at ten, and the count is still its own records
    many = held(texts((HIS, MINE), *([(SPARE, MINE)] * 11)))
    r = count(many, "eq", 1)
    assert "11 messages are with" in r.detail and "and 1 more. To settle" in r.detail
    assert len(r.record_ids) == 12  # each must be dismissed before an expert's yes counts
    most = count(many, "le", 5)
    assert "11 messages are with" in most.detail and len(most.record_ids) == 11
    with sqlite3.connect(tmp_path / "many.db") as to:
        many.commit()
        many.backup(to)
    s.close()
    s = Statements(tmp_path / "many.db")
    assert bad(r.detail, r) == []
    assert bad(r.detail.replace("Counted 1", "Counted 2"), r)
    assert bad(most.detail, most) == []
    # every number a count gives is of the counted records alone
    many.execute("UPDATE messages SET deleted_flag = 1 WHERE id LIKE 'msg:p1:_%'")
    many.commit()
    with sqlite3.connect(tmp_path / "deleted.db") as to:
        many.backup(to)
    s.close()
    s = Statements(tmp_path / "deleted.db")
    r = count(many, "eq", 1)
    assert "1 of them carry the source's deletion flag" in r.detail and bad(r.detail, r) == []
    assert bad(r.detail.replace("1 of them carry", "2 of them carry"), r)
    s.close()


@pytest.mark.parametrize(
    ("named", "stored", "held"),
    [
        ("tel +19195550103", "sms +1 (919) 555-0103", True),
        ("tel +19195550103", "imessage +19195550103", True),
        ("tel +19195550103", "viber +19195550103", False),
        ("telegram spare", "viber spare", False),
        ("viber spare", "viber spare", True),
        ("skype live:.cid.1a", "skype 8:live:.cid.1a", True),
        ("tel j.smith@icloud.com", "imessage jsmith@icloud.com", False),
        ("native messages +19195550103", "native messages +19195550103", True),
        ("snapchat alex (shown by name only)", "snapchat alex", True),
    ],
)
def test_the_tracer_tells_one_app_s_account_from_another_s(
    named: str, stored: str, held: bool
) -> None:
    assert _held(named, {stored}) is held


def test_the_tracer_reads_the_line_on_calls_on_another_app(tmp_path: Path) -> None:
    calls = (
        ("call:p1:1", HIS, MINE, "2026-06-02T13:00:00Z", 60),
        ("call:p1:2", "700100", "700200", "2026-06-02T14:00:00Z", 60, "Telegram", "incoming"),
    )
    conn = held(calls=calls, links={"700100": (REYES,), "700200": (DIAZ,)})
    conn.commit()
    with sqlite3.connect(tmp_path / "case.db") as to:
        conn.backup(to)
    s = Statements(tmp_path / "case.db")
    r = call_count(conn, "eq", 1, channels=["call", "unknown"])
    s.check("C1 x", r.detail, r.searched, list(r.record_ids))
    assert s.bad == [] and s.read["calls between them on another app"] == 1
    s.check("C1 x", r.detail.replace("read: call:p1:2", "read: call:p1:1"), "", list(r.record_ids))
    assert any("in the phone's own call log" in x for _, x in s.bad)
    s.close()


# ------------------------------------------------------------------ messages that name no side


def in_chat(conn: sqlite3.Connection, *rids: str) -> sqlite3.Connection:
    """Puts these messages in a chat of their own."""
    conn.execute("INSERT INTO threads VALUES ('t:other', 'p1', 'x', NULL, 'Viber', NULL)")
    marks = ",".join("?" * len(rids))
    conn.execute(f"UPDATE messages SET thread_id = 't:other' WHERE id IN ({marks})", rids)
    return conn


# Reyes to Diaz, one from such a number, and the phone's own three in that number's chat, stored
# with no sender and no receiver as LEAPP's chat imports store them
SILENT = texts((HIS, MINE), (SPARE, None), *[(None, None)] * 3)
CHAT = tuple(f"msg:p1:{i}" for i in range(2, 6))
NO_SIDE = "3 messages in a chat with viber +13475550144 store no sender and no receiver"


def silent(links: Any = None, msgs: Any = SILENT, chat: tuple[str, ...] = CHAT) -> Any:
    return in_chat(held(msgs, links=links), *chat)


@pytest.mark.parametrize(("op", "n"), [("le", 2), ("le", 4), ("eq", 1)])
def test_the_phones_own_messages_in_such_a_chat_may_be_with_that_number(op: str, n: int) -> None:
    r = count(silent(), op, n)
    assert r.outcome is OPEN
    assert "1 message is with viber" in r.detail and NO_SIDE in r.detail
    assert set(r.record_ids) == {f"msg:p1:{i}" for i in range(1, 6)}
    assert count(silent(), "le", 5).outcome is PASS


def test_messages_with_no_side_in_the_chat_of_a_third_person_hold_nothing() -> None:
    assert count(silent({SPARE: (ORLOV,)}), "eq", 1).outcome is PASS
    assert count(silent({SPARE: (REYES,)}), "le", 2).outcome is OPEN
    apart = silent()
    apart.execute(
        "INSERT INTO identity_links VALUES ('l:no', ?, ?, 'rejected', 'inferred', 't',"
        " 'expert:test', '2026-12-01T00:00:00Z')",
        (f"a:p1:Viber:{SPARE}", REYES),
    )
    assert count(apart, "eq", 1).outcome is PASS


@pytest.mark.parametrize(
    ("way", "by", "outcome"),
    [
        ("outgoing", REYES, PASS),  # Diaz's phone wrote them, so none is from Reyes
        ("outgoing", DIAZ, OPEN),
        ("incoming", REYES, OPEN),
        ("incoming", DIAZ, PASS),
        ("unknown", REYES, OPEN),
        ("unknown", DIAZ, OPEN),
    ],
)
def test_the_side_that_may_have_sent_such_a_message(way: str, by: str, outcome: Any) -> None:
    msgs = texts((HIS, MINE), (MINE, HIS), (None, None), (SPARE, None))
    conn = silent(msgs=msgs, chat=("msg:p1:3", "msg:p1:4"))
    conn.execute("UPDATE messages SET direction = ? WHERE id = 'msg:p1:3'", (way,))
    conn.execute("UPDATE messages SET ts_utc = '2026-06-04T12:00:00Z' WHERE id = 'msg:p1:4'")
    assert count(conn, "le", 1, sent_by=[by]).outcome is outcome


def test_a_whole_claim_waits_for_such_a_chat() -> None:
    """The number wrote on another day; only the phone's own message there is in the window."""
    msgs = texts((HIS, MINE), (None, None))
    other = (("msg:p1:3", SPARE, None, "2026-06-04T12:00:00Z", "x", "Viber"),)
    conn = silent(msgs=(*msgs, *other), chat=("msg:p1:2", "msg:p1:3"))
    assert audit(conn, "at most", 1)[0] is Verdict.UNPROVEN
    r = absent(silent(msgs=(LATER, *msgs[1:], *other), chat=("msg:p1:2", "msg:p1:3")))
    assert r.outcome is OPEN and "Found none" not in r.detail
    assert "1 message in a chat with viber +13475550144 stores no sender" in r.detail
    assert "msg:p1:2" in r.record_ids


def test_the_tracer_reads_the_line_on_messages_that_name_no_side(tmp_path: Path) -> None:
    kind = "records with no side in a chat with an account nobody is tied to"
    msgs = texts((HIS, MINE), (SPARE, None), *[(None, None)] * 12)
    many = silent(msgs=msgs, chat=tuple(f"msg:p1:{i}" for i in range(2, 15)))
    for name, conn, op, cited in (
        ("few", silent(), "le", 5), ("all", many, "eq", 14), ("ten", many, "le", 12),
    ):  # fmt: skip
        r = count(conn, op, 1)
        assert len(r.record_ids) == cited
        conn.commit()
        with sqlite3.connect(tmp_path / f"{name}.db") as to:
            conn.backup(to)
        s = Statements(tmp_path / f"{name}.db")
        s.check("C1 x", r.detail, r.searched, list(r.record_ids))
        assert s.bad == [] and s.read[kind] == 1, name
        for true, untrue in (
            (f"in a chat with viber {SPARE}", f"in a chat with viber {HIS}"),
            ("receiver. No confirmed link", "receiver. No link"),
            ("the two: msg:p1:1", "the two: msg:p1:9"),
            ("msg:p1:4, ", "msg:p1:2, "),
            ("Counted 1", "Counted 2"),
        ):
            s.bad = []
            s.check("C1 x", r.detail.replace(true, untrue), r.searched, list(r.record_ids))
            assert true not in r.detail or s.bad, untrue
        s.close()


# ------------------------------------------------------------------ a vague time


MIDNIGHT = _window("At midnight on June 2, 2026", "2026-06-02T00:00", "2026-06-02T00:01")
STARTS, ENDS = "2026-06-02T04:00:10Z", "2026-06-03T04:00:10Z"  # the two midnights it can mean


def at_midnight(*rows: tuple[str, str]) -> sqlite3.Connection:
    """Messages to Diaz at one midnight or the other, each (from, when)."""
    return held(
        tuple((f"msg:p1:{i}", frm, MINE, at, f"words {i}", "Viber")
              for i, (frm, at) in enumerate(rows, 1))
    )  # fmt: skip


@pytest.mark.parametrize("op", ["le", "eq"])
def test_such_a_number_at_the_other_midnight_never_makes_a_count_fail(op: str) -> None:
    conn = at_midnight((HIS, STARTS), (HIS, STARTS), (HIS, ENDS), (SPARE, ENDS))
    r = count(conn, op, 1, window=MIDNIGHT)
    assert r.outcome is OPEN and "can mean another time" in r.detail
    conn = at_midnight((HIS, STARTS), (HIS, STARTS), (HIS, ENDS), (HIS, ENDS))
    assert count(conn, op, 1, window=MIDNIGHT).outcome is FAIL


def test_such_a_number_at_the_other_midnight_never_makes_an_absence_fail() -> None:
    r = absent(at_midnight((HIS, STARTS), (SPARE, ENDS)), window=MIDNIGHT)
    assert r.outcome is OPEN and "can mean another time" in r.detail


@pytest.mark.parametrize("op", ["le", "eq"])
def test_such_a_number_at_the_other_midnight_holds_a_pass_open(op: str) -> None:
    conn = at_midnight((HIS, STARTS), (HIS, ENDS), (SPARE, ENDS))
    assert count(conn, op, 1, window=MIDNIGHT).outcome is OPEN
    # fewer at the other midnight takes nothing away
    assert count(at_midnight((HIS, STARTS)), op, 1, window=MIDNIGHT).outcome is PASS


# ------------------------------------------------------------------ the phone's own number

BARE = MINE.removeprefix("+1")  # the phone's own number, as a claim may write it
OWN = {"person_ids": [REYES], "account_ids": [f"a:p1:Viber:{MINE}"]}
WRITTEN = {"person_ids": [REYES], "account_ids": [f"a:p1:Viber:{BARE}"]}


def nobodys_phone(msgs: Any = (), calls: Any = (), links: Any = None) -> sqlite3.Connection:
    """Item 1, where nothing says who used its own number; Reyes's is known."""
    return case(msgs, calls, links={HIS: (REYES,)} | (links or {}), owner=None)


@pytest.mark.parametrize("blank", [(SPARE, None), (None, SPARE)], ids=["receiver", "sender"])
@pytest.mark.parametrize("calls", [False, True])
def test_the_phones_own_number_is_a_side_the_phone_leaves_blank(blank: Any, calls: bool) -> None:
    """ "At most one message between Reyes and +12125550111", the phone's own number that nobody is
    tied to: the side a record leaves blank is that number (CodeRabbit on #423)."""
    rows = (rings if calls else texts)((HIS, MINE), blank)
    conn = nobodys_phone(calls=rows) if calls else nobodys_phone(rows)
    read = call_count if calls else count
    for op in ("le", "eq"):
        r = read(conn, op, 1, **OWN)
        assert (r.outcome, set(r.record_ids)) == (OPEN, {rows[0][0], rows[1][0]})
        assert SPARE in r.detail
    later = ((*rows[0][:3], "2026-06-04T12:00:00Z", *rows[0][4:]), rows[1])
    conn = nobodys_phone(calls=later) if calls else nobodys_phone(later)
    r = absent(conn, channels=["call"] if calls else ["Viber"], **OWN)
    assert r.outcome is OPEN and rows[1][0] in r.record_ids and "Found none" not in r.detail


ROWS = [(SPARE, MINE), (MINE, SPARE), (SPARE, None), (None, SPARE)]


@pytest.mark.parametrize("row", ROWS, ids=["received", "sent", "no receiver", "no sender"])
@pytest.mark.parametrize("calls", [False, True])
@pytest.mark.parametrize("tied", [False, True], ids=["nobody's", "Diaz's"])
def test_a_party_that_may_be_the_phones_own_number_written_another_way(
    row: Any, calls: bool, tied: bool
) -> None:
    """The case holds an account "2125550111" beside the phone's own "+12125550111". Nothing says
    they are one, and nothing tells them apart, so no count is settled past the phone's own."""
    rows = (rings if calls else texts)((HIS, BARE), row)
    links = {MINE: (DIAZ,)} if tied else {}
    conn = nobodys_phone(calls=rows, links=links) if calls else nobodys_phone(rows, links=links)
    read = call_count if calls else count
    for op in ("le", "eq"):
        r = read(conn, op, 1, **WRITTEN)
        assert (r.outcome, set(r.record_ids)) == (OPEN, {rows[0][0], rows[1][0]})
        assert SPARE in r.detail
    assert read(conn, "ge", 1, **WRITTEN).outcome is PASS
    later = ((*rows[0][:3], "2026-06-04T12:00:00Z", *rows[0][4:]), rows[1])
    conn = nobodys_phone(calls=later, links=links) if calls else nobodys_phone(later, links=links)
    r = absent(conn, channels=["call"] if calls else ["Viber"], **WRITTEN)
    assert r.outcome is OPEN and rows[1][0] in r.record_ids and "Found none" not in r.detail


@pytest.mark.parametrize("row", ROWS, ids=["received", "sent", "no receiver", "no sender"])
def test_two_numbers_confirmed_as_two_peoples_are_told_apart(row: Any) -> None:
    conn = nobodys_phone(texts((HIS, BARE), row), links={MINE: (DIAZ,), BARE: (ORLOV,)})
    assert count(conn, "le", 1, **WRITTEN).outcome is PASS


@pytest.mark.parametrize("row", ROWS, ids=["received", "sent", "no receiver", "no sender"])
def test_a_third_persons_number_is_still_passed_over_there(row: Any) -> None:
    conn = nobodys_phone(texts((HIS, BARE), row), links={SPARE: (ORLOV,)})
    assert count(conn, "le", 1, **WRITTEN).outcome is PASS


@pytest.mark.parametrize("row", [*ROWS, (None, None)], ids=["received", "sent", "no receiver",
                                                           "no sender", "no side"])  # fmt: skip
@pytest.mark.parametrize("calls", [False, True])
@pytest.mark.parametrize("who", [REYES, DIAZ])
def test_the_other_partys_own_number_may_be_the_one_written_another_way(
    row: Any, calls: bool, who: str
) -> None:
    """The phone's own number is confirmed as the person's the claim names beside "2125550111". A
    side left blank says no less than the same side written out (Grok on #425)."""
    rows = (rings if calls else texts)((HIS, BARE), row)
    links = {MINE: (who,), HIS: (who,)}
    given = {"person_ids": [who], "account_ids": [f"a:p1:Viber:{BARE}"]}

    def conn(*some: Any) -> sqlite3.Connection:
        if calls:
            return nobodys_phone(calls=some, links=links)
        chat = (LATER[0], SPARE, None, *LATER[3:])
        made = nobodys_phone((*some, chat), links=links)
        return in_chat(made, "msg:p1:2", "msg:p1:9") if row == (None, None) else made

    for op in ("le", "eq"):
        r = (call_count if calls else count)(conn(*rows), op, 1, **given)
        assert r.outcome is OPEN
        # a call with no side at all is told of, not cited, as before
        assert rows[1][0] in r.record_ids or (calls and row == (None, None))
    later = (*rows[0][:3], "2026-06-04T12:00:00Z", *rows[0][4:])
    r = absent(conn(later, rows[1]), channels=["call"] if calls else ["Viber"], **given)
    assert r.outcome is OPEN and rows[1][0] in r.record_ids and "Found none" not in r.detail


def test_it_holds_for_any_partys_number_written_another_way() -> None:
    """Diaz and "2125550199", beside "+12125550199" that exchanged a message with such a number."""
    bare = HIS.removeprefix("+1")
    conn = held(texts((bare, MINE), (HIS, SPARE)), links={HIS: ()})
    given = {"person_ids": [DIAZ], "account_ids": [f"a:p1:Viber:{bare}"]}
    for op in ("le", "eq"):
        r = count(conn, op, 1, **given)
        assert (r.outcome, set(r.record_ids)) == (OPEN, {"msg:p1:1", "msg:p1:2"})
    assert count(conn, "le", 2, **given).outcome is PASS


def test_a_spelling_an_expert_said_is_not_theirs_holds_nothing() -> None:
    """Diaz is on "2125550111"; the phone's own number and the other are not (review of #425)."""
    conn = nobodys_phone(texts((HIS, BARE), (SPARE, MINE)), links={BARE: (DIAZ,)})
    assert count(conn, "le", 1).outcome is OPEN
    for n, number in enumerate((MINE, SPARE)):
        conn.execute(
            "INSERT INTO identity_links VALUES (?, ?, ?, 'rejected', 'inferred', 't',"
            " '2026-12-01T00:00:00Z', NULL)",
            (f"l:no{n}", f"a:p1:Viber:{number}", DIAZ),
        )
        # the other number may be Diaz's until the expert says no to both
        assert count(conn, "le", 1).outcome is (OPEN, PASS)[n]


def traced(tmp_path: Path, conn: sqlite3.Connection, r: CheckResult) -> dict[str, int]:
    """What the citation tracer read in a result, once it found nothing wrong there."""
    conn.commit()
    with sqlite3.connect(tmp_path / "case.db") as to:
        conn.backup(to)
    s = Statements(tmp_path / "case.db")
    s.check("C1 x", r.detail, r.searched, list(r.record_ids))
    assert s.bad == [], r.detail
    s.close()
    return dict(s.read)


@pytest.mark.parametrize("op", ["le", "eq"])
def test_a_line_never_says_no_link_ties_a_spelling_that_one_ties(op: str, tmp_path: Path) -> None:
    """The party is "2125550199", tied to nobody; "+12125550199" is confirmed as Reyes's. A
    message with no side in its chat may be the party's (review of #425)."""
    bare = HIS.removeprefix("+1")
    other = (LATER[0], HIS, None, *LATER[3:])
    conn = in_chat(held((*texts((bare, MINE), (None, None)), other)), "msg:p1:2", "msg:p1:9")
    r = count(conn, op, 1, person_ids=[DIAZ], account_ids=[f"a:p1:Viber:{bare}"])
    assert r.outcome is OPEN and "msg:p1:2" in r.record_ids
    assert "No confirmed link" not in r.detail and "People and accounts" not in r.detail
    assert (
        f"1 messages name no sender or no receiver and are in a chat with viber {HIS}, whose number"
        " may be a party's in another form, so they may be between the two: msg:p1:2." in r.detail
    )
    assert traced(tmp_path, conn, r)["records with a side missing"] == 1


def test_a_call_on_another_app_with_such_a_spelling_is_named_for_what_it_is(
    tmp_path: Path,
) -> None:
    """The count names no app, so it reads the phone's own call log and holds open on the rest."""
    bare = HIS.removeprefix("+1")
    calls = (*rings((bare, MINE), app="unknown"), ("call:p1:2", HIS, MINE, DIAL, 60, "Viber"))
    conn = held(calls=calls)
    given = {"person_ids": [DIAZ], "account_ids": [f"a:p1:unknown:{bare}"]}
    r = call_count(conn, "le", 1, channels=["call", "unknown"], **given)
    assert r.outcome is OPEN and "call:p1:2" in r.record_ids
    assert "No confirmed link" not in r.detail and f"viber {HIS}, which may write" in r.detail
    traced(tmp_path, conn, r)


def test_a_chat_with_no_side_may_be_the_phones_own_numbers() -> None:
    for party, to in ((OWN, MINE), (WRITTEN, BARE)):
        msgs = (*texts((HIS, to), (None, None)), (LATER[0], SPARE, None, *LATER[3:]))
        conn = in_chat(nobodys_phone(msgs), "msg:p1:2", "msg:p1:9")
        r = count(conn, "le", 1, **party)
        assert r.outcome is OPEN and "msg:p1:2" in r.record_ids


@pytest.mark.parametrize("written", [MINE, BARE])
@pytest.mark.parametrize("row", ROWS[:3], ids=["received", "sent", "no receiver"])
def test_no_claim_about_the_phones_own_number_is_supported_past_such_a_message(
    written: str, row: Any
) -> None:
    conn = nobodys_phone(texts((HIS, written), row))
    said = "Item 1 holds at most one Viber message between Marcus Reyes and"
    told = proposal("message_count", people=[NAMES[REYES]], quoted_text="", channels=["Viber"],
                    accounts=[{"as_written": written, "app": "Viber"}], count={"value": 1},
                    window=JUNE_2)  # fmt: skip
    filler = LocalAssumptionFiller(
        FakeModel(json.dumps({"assumptions": [told.model_dump()]})),
        conn,
        template="{claim} {paragraph} {templates} {channels}",
    )
    c = claim(f"On June 2, 2026, {said} {written}.", ClaimType.COUNT)
    (a,) = TemplateAssumptionBuilder(filler).build(c)
    got = run_checks(a, conn)
    v = decide_verdict(c, [a], [], got, load_stipulations(conn), "run:t",
                       counted=counted_records(conn, got))  # fmt: skip
    assert (a.params.account_ids, v.verdict) == ((f"a:p1:Viber:{written}",), Verdict.UNPROVEN)
