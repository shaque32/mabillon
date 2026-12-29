"""Claims that count calls by who placed them or by kind, or say one side placed none: the closed
list of sentences code reads (core/audit/call_tally.py) and the rows it makes of them. Every
number, name and call is invented; the model is scripted and answers nothing."""

from __future__ import annotations

import json
import sqlite3

import pytest

from core.audit.assumption_filler import LocalAssumptionFiller
from core.audit.assumptions import TemplateAssumptionBuilder
from core.audit.checks import run_checks
from core.audit.rules import decide_verdict
from core.contracts import CheckOutcome, ClaimType, Verdict
from core.db import apply_schema, connect
from core.pipeline import load_stipulations
from tests.checks.helpers import stipulate
from tests.fake_model import FakeModel
from tests.test_affidavit_wording import claim, proposal

OWNER, REYES = "person:owner", "person:reyes"
NUM = "(212) 555-0199"
THEM, THEM_FT, THEM_V = "a:them", "a:them:ft", "a:them:viber"
PASS, FAIL, OPEN = CheckOutcome.PASS, CheckOutcome.FAIL, CheckOutcome.INCONCLUSIVE

# (id, app, placed by the phone, direction, UTC time, kind). June 1: two out, one in. June 2: the
# number called once. June 3: the phone called once. June 4 and 5: FaceTime and Viber, one each way.
CALLS = [
    ("c1", "unknown", True, "outgoing", "2026-06-01T14:00:00Z", "voice"),
    ("c2", "unknown", True, "outgoing", "2026-06-01T15:00:00Z", "voice"),
    ("c3", "unknown", False, "incoming", "2026-06-01T16:00:00Z", "voice"),
    ("f1", "FaceTime", True, "outgoing", "2026-06-04T18:00:00Z", "video"),
    ("f2", "FaceTime", False, "incoming", "2026-06-04T19:00:00Z", "video"),
    ("c4", "unknown", False, "incoming", "2026-06-02T15:00:00Z", "voice"),
    ("c5", "unknown", True, "outgoing", "2026-06-03T15:00:00Z", "voice"),
    ("v1", "Viber", True, "outgoing", "2026-06-05T15:00:00Z", None),
    ("v2", "Viber", False, "incoming", "2026-06-05T16:00:00Z", None),
]


def build(calls=CALLS) -> sqlite3.Connection:
    conn = connect(":memory:")
    apply_schema(conn)
    conn.execute(
        "INSERT INTO sources VALUES ('p1', 'leapp', 'full_extraction', 'file_system', 'f',"
        " '0', NULL, NULL, NULL, '2026-07-01T00:00:00Z')"
    )
    conn.execute(
        "INSERT INTO devices VALUES ('dev:p1', 'p1', 'x', 'Item 1', NULL, NULL, 'America/New_York')"
    )
    own = {"unknown": "a:own", "FaceTime": "a:own:ft", "Viber": "a:own:viber"}
    them = {"unknown": THEM, "FaceTime": THEM_FT, "Viber": THEM_V}
    for app in own:
        conn.executemany(
            "INSERT INTO accounts VALUES (?, 'p1', 'x', ?, ?, ?, ?)",
            [(own[app], "dev:p1", app, "+12125550111", None),
             (them[app], None, app, "+12125550199", "Kay R" if app == "Viber" else None)],
        )  # fmt: skip
    edge = [(f"edge{i}", "unknown", True, "outgoing", ts, "voice")
            for i, ts in enumerate(("2026-05-01T12:00:00Z", "2026-06-30T12:00:00Z"))]  # fmt: skip
    for cid, app, out, direction, ts, kind in [*edge, *calls]:
        frm, to = (own[app], them[app]) if out else (them[app], own[app])
        conn.execute(
            "INSERT INTO calls (id, source_id, locator, device_id, app, from_account_id,"
            " to_account_id, direction, ts_utc, duration_s)"
            " VALUES (?, 'p1', 'x', 'dev:p1', ?, ?, ?, ?, ?, 60)",
            (cid, app, frm, to, direction, ts),
        )
        if kind:
            conn.execute("INSERT INTO call_kinds VALUES (?, ?, 'raw')", (cid, kind))
    stipulate(conn, OWNER, "Owner", "dev:p1")
    conn.execute("INSERT INTO persons VALUES (?, 'Marcus Reyes', 'expert:test')", (REYES,))
    conn.execute(
        "INSERT INTO identity_links VALUES ('l', ?, ?, 'confirmed', 'confirmed', 't',"
        " 'expert:test', '2026-07-01T00:00:00Z')",
        (THEM_V, REYES),
    )
    return conn


def rows(conn, text: str, kind=ClaimType.COUNT, items=()):
    f = LocalAssumptionFiller(FakeModel(json.dumps({"assumptions": list(items)})), conn,
                              template="{claim} {paragraph} {templates} {channels}")  # fmt: skip
    return TemplateAssumptionBuilder(f).build(claim(text, kind)), f


def shape(made) -> list[tuple]:
    return [(a.params.expected_count, a.params.called_by, tuple(map(str, a.params.call_kinds)))
            for a in made]  # fmt: skip


def outcomes(conn, made) -> list[CheckOutcome]:
    return [r.outcome for a in made for r in run_checks(a, conn)]


THEIRS, OURS = (THEM,), (OWNER,)


@pytest.mark.parametrize(
    ("text", "want"),
    [
        (f"On June 1, 2026, Item 1 logged three calls with {NUM}: two outgoing and one incoming.",
         [(3, (), ()), (2, OURS, ()), (1, THEIRS, ())]),
        (f"Item 1 had 3 calls with {NUM} on June 1, 2026, one incoming and two outgoing.",
         [(3, (), ()), (1, THEIRS, ()), (2, OURS, ())]),
        (f"Item 1's call log shows three calls between Item 1 and {NUM} on June 1, 2026, two of"
         " them placed by Item 1.", [(3, (), ()), (2, OURS, ())]),
        (f"Between June 2, 2026 and June 4, 2026, Item 1's call log recorded two calls from {NUM}.",
         [(2, THEIRS, ())]),
        (f"On June 4, 2026, Item 1 logged two FaceTime video calls with {NUM}, one incoming and"
         " one outgoing.",
         [(2, (), ("video",)), (1, (THEM_FT,), ("video",)), (1, OURS, ("video",))]),
        ('Item 1 recorded two Viber calls with the Viber user "Kay R" on June 5, 2026, one'
         " incoming and one outgoing.", [(2, (), ()), (1, (THEM_V,), ()), (1, OURS, ())]),
        ("Owner and Marcus Reyes had two Viber calls on June 5, 2026, one of them placed by"
         " Marcus Reyes.", [(2, (), ()), (1, (REYES,), ())]),
    ],
)  # fmt: skip
def test_a_plain_sentence_gives_a_row_for_the_total_and_for_each_part(text, want) -> None:
    conn = build()
    made, f = rows(conn, text)
    assert shape(made) == want, [d.reason for d in f.drops]
    assert all(a.is_core and a.template_id == "message_count" for a in made)
    assert all(a.params.count_op == "eq" and a.params.window for a in made)
    if "from" not in text:
        assert outcomes(conn, made) == [PASS] * len(want)


def verdict(conn, text: str, kind=ClaimType.ABSENCE) -> Verdict:
    made, f = rows(conn, text, kind)
    c = claim(text, kind)
    checks = [r for a in made for r in run_checks(a, conn)]
    return decide_verdict(c, made, [], checks, load_stipulations(conn), "run:t").verdict


def test_no_calls_from_one_side_reads_only_the_calls_that_side_placed() -> None:
    conn = build()
    for text, by, want in [
        (f"Item 1 logged no calls from {NUM} on June 2, 2026.", None, FAIL),
        (f"Item 1 logged no calls from {NUM} on June 3, 2026.", None, PASS),
        (f"Owner never called {NUM} from Item 1 on June 3, 2026.", OURS, FAIL),
        (f"Owner never called {NUM} from Item 1 on June 2, 2026.", OURS, PASS),
        (f"Item 1 placed no calls to {NUM} on June 3, 2026.", OURS, FAIL),
        (f"On June 2, 2026, Item 1 never called {NUM}.", OURS, PASS),
    ]:
        made, f = rows(conn, text, ClaimType.ABSENCE)
        (a,) = made
        assert a.template_id == "no_contact" and a.params.channels == ("call",)
        assert a.params.called_by == (by or a.params.account_ids), text
        assert outcomes(conn, made) == [want], text
        # an absence that rests on whose phone it is waits for an expert (rule 3c'')
        assert verdict(conn, text) is (Verdict.CONTRADICTED if want is FAIL else Verdict.UNPROVEN)


def test_a_call_whose_side_or_kind_the_source_did_not_store_holds_the_claim_open() -> None:
    unknown = [("u", "unknown", False, "unknown", "2026-06-03T20:00:00Z", "voice")]
    conn = build([*CALLS, *unknown])
    made, _ = rows(conn, f"Item 1 logged no calls from {NUM} on June 3, 2026.", ClaimType.ABSENCE)
    conn.execute("UPDATE calls SET from_account_id = NULL WHERE id = 'u'")
    assert outcomes(conn, made) == [OPEN]
    text = (f"On June 4, 2026, Item 1 logged two FaceTime video calls with {NUM}, one incoming"
            " and one outgoing.")  # fmt: skip
    conn = build()
    conn.execute("DELETE FROM call_kinds WHERE call_id = 'f2'")
    made, _ = rows(conn, text)
    assert PASS not in outcomes(conn, made)[:2]  # the total and the incoming part


@pytest.mark.parametrize(
    ("out", "way"),
    [(False, "unknown"), (True, "incoming"), (True, "unknown"), (False, "outgoing")],
)
def test_a_direction_the_sides_disagree_with_does_not_say_who_placed_the_call(out, way) -> None:
    conn = build([("u", "unknown", out, way, "2026-06-03T20:00:00Z", "voice")])
    for text in (f"Item 1 logged no calls from {NUM} on June 3, 2026.",
                 f"Item 1 placed no calls to {NUM} on June 3, 2026."):  # fmt: skip
        made, _ = rows(conn, text, ClaimType.ABSENCE)
        assert outcomes(conn, made) == [OPEN], text
    sure = ("s", "unknown", False, "incoming", "2026-06-03T18:00:00Z", "voice")
    conn = build([sure, ("u", "unknown", out, way, "2026-06-03T20:00:00Z", "voice")])
    made, _ = rows(conn, f"On June 3, 2026, Item 1 logged two calls from {NUM}.")
    assert outcomes(conn, made) == [OPEN]


@pytest.mark.parametrize(
    "text",
    [
        f"On June 1, 2026, Item 1 logged three calls with {NUM}: two outgoing and two incoming.",
        f"On June 1, 2026, Item 1 logged three calls with {NUM}: one outgoing and two outgoing.",
        f"On June 1, 2026, Item 1 logged only three calls with {NUM}: two outgoing and one"
        " incoming.",
        f"On June 1, 2026, Item 1 logged at least two calls from {NUM}.",
        f"On June 1, 2026, Item 1 logged about three calls from {NUM}.",
        f"On June 1, 2026, Item 1 logged three missed calls from {NUM}.",
        f"On June 1, 2026, Item 1 logged three connected calls from {NUM}.",
        f"On June 4, 2026, Item 1 logged two FaceTime audio calls with {NUM}, one incoming and one"
        " outgoing.",
        f"On June 1, 2026, Item 1 logged two WhatsApp calls from {NUM}.",
        f"On June 1, 2026, Item 1 logged three calls from {NUM} about the van.",
        f"On June 1, 2026, Item 1 logged three calls from {NUM} and Marcus Reyes.",
        f"On June 1, 2026, Item 1 logged three calls from Marcus Reyes's number, {NUM}.",
        f"On June 1, 2026, Item 1 logged three calls with {NUM}, two of them placed by Marcus"
        " Reyes.",
        f"On June 1, 2026, Item 1 logged three calls with {NUM}: two outgoing and one incoming,"
        " then three more.",
        f"On June 1, 2026, Item 1's call history shows five calls with {NUM}, one of them a"
        " FaceTime video call.",
        f"After the raid on June 1, 2026, Item 1 logged three calls from {NUM}.",
        f"Item 1 logged three calls from {NUM}.",
        f"On June 1 and June 4, 2026, Item 1 logged three calls from {NUM}.",
        f"On June 1, 2026, {NUM} had three calls with Item 1: two outgoing and one incoming.",
        f"On June 1, 2026, Marcus Reyes had three calls with {NUM}, two of them placed by Marcus"
        " Reyes.",
    ],
)
def test_any_other_wording_is_left_unread(text) -> None:
    made, _ = rows(build(), text)
    assert not made


@pytest.mark.parametrize(
    "text",
    [
        f"On June 1, 2026, Item 1 received no calls from {NUM}.",
        f"On June 1, 2026, Item 1 logged no missed calls from {NUM}.",
        f"On June 1, 2026, Item 1 logged no Viber calls from {NUM}.",
        f"On June 1, 2026, Item 1 logged no video calls from {NUM}.",
        f"On June 1, 2026, Item 1 logged no calls from {NUM} or anyone else.",
        f"On June 1, 2026, Item 1 logged no calls from {NUM} after noon.",
        # two days are no range: the calls of June 2 and 3 are not the claim's
        f"On June 1 and June 4, 2026, Item 1 never called {NUM}.",
        f"On June 1 and 4, 2026, Item 1 logged no calls from {NUM}.",
        f"On June 1, 2026, Marcus Reyes never called {NUM} from Item 1.",
        f"On June 1, 2026, Item 1 never called {NUM} back.",
        f"On June 1, 2026, Item 1 never called {NUM} from Marcus Reyes.",
        'On June 1, 2026, Item 1 logged no calls from "Kay R".',
    ],
)
def test_any_other_absence_is_left_unread(text) -> None:
    made, _ = rows(build(), text, ClaimType.ABSENCE)
    assert not made


def test_a_claim_of_another_type_or_with_no_side_or_kind_is_read_as_before() -> None:
    text = f"On June 1, 2026, Item 1 logged three calls with {NUM}: two outgoing and one incoming."
    for kind in (ClaimType.COMMUNICATION, ClaimType.TIMING):
        made, _ = rows(build(), text, kind)
        assert not made
    made, _ = rows(build(), f"On June 1, 2026, Item 1 logged three calls with {NUM}.")
    assert not made


def test_a_kept_row_that_missed_the_count_is_dropped_but_not_a_person_s_identity() -> None:
    """The model gave a time for the calls and no count: the sentence is read whole, so its row
    goes and code's rows stand in."""
    item = proposal(people=[], quoted_text="", channels=["call"], phones=[NUM],
                    window={"as_written": "June 1, 2026", "start": "2026-06-01T00:00",
                            "end": "2026-06-02T00:00", "zone": "phone"}).model_dump()  # fmt: skip
    text = f"On June 1, 2026, Item 1 logged three calls with {NUM}: two outgoing and one incoming."
    made, _ = rows(build(), text, items=[item])
    assert [a.template_id for a in made] == ["message_count"] * 3


def test_a_phone_called_the_second_phone_is_not_a_day() -> None:
    conn = build()
    conn.execute("UPDATE devices SET label = 'SECOND PHONE'")
    text = (f"On June 1, 2026, the SECOND PHONE logged three calls with {NUM}: two outgoing and"
            " one incoming.")  # fmt: skip
    made, f = rows(conn, text)
    assert len(made) == 3, f.drops
