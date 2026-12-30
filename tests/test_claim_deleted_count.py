"""A count proves how many messages the file holds, never that someone deleted them. A claim that
says so never keeps a type checks alone may settle (core/claims/safe_type.py; overseer's look at
#383), and even typed as a count the audit leaves it Unproven. Real path on case03 (synthetic data
only), through to the verdict, with exactly the 88 messages the claims count."""

import json

import pytest

from core.claims.safe_type import rests_outside
from core.contracts import CheckOutcome, ClaimType, Verdict
from eval import run_pipeline as rp
from tests.test_call_direction_words import ROOT, _audit, _row

N = 88
WHEN = "on March 3, 2026"
BETWEEN = f"{N} SMS messages between ORLOV and DIAZ {WHEN}"
CONTROL = f"Item 1 holds at least {BETWEEN}."  # rule 3c' never rests on an exact count
DELETED = {
    "PLAIN": f"On March 3, 2026, ORLOV deleted {N} SMS messages with DIAZ from Item 1.",
    "AT_LEAST": f"On March 3, 2026, ORLOV deleted at least {N} SMS messages with DIAZ from Item 1.",
    "PASSIVE": f"At least {BETWEEN} were deleted from Item 1.",
    "ADJECTIVE": f"Item 1 holds at least {BETWEEN.replace('SMS', 'deleted SMS')}.",
    "ERASED": f"At least {BETWEEN} were erased from Item 1.",
    "REMOVED": f"At least {BETWEEN} were removed from Item 1.",
    "WIPED": f"At least {BETWEEN} were wiped from Item 1.",
    "UNSENT": f"At least {BETWEEN} were unsent from Item 1.",
}
COUNT = _row(
    "message_count", people=["ORLOV", "DIAZ"], phones=["Item 1"], channels=["SMS"],
    count={"value": N},
    window={"as_written": WHEN, "start": "2026-03-03T00:00", "end": "2026-03-03T23:59",
            "zone": "phone"},
)  # fmt: skip


@pytest.fixture(scope="module")
def case03(tmp_path_factory):
    out = tmp_path_factory.mktemp("deleted")
    lines = (ROOT / "eval/gold/case03/gold.jsonl").read_text("utf-8").splitlines()
    base = next(g for g in map(json.loads, lines) if g["claim_id"] == "C03")
    rows = [
        {**base, "claim_id": f"{name}_{kind}", "text": text, "claim_type": kind}
        for name, text in {"CONTROL": CONTROL, **DELETED}.items()
        for kind in ("count", "event")
    ]
    path = out / "gold.jsonl"
    path.write_text("".join(json.dumps(r) + "\n" for r in rows), "utf-8")
    saved, rp.gold_path = rp.gold_path, lambda case: path
    try:
        conn = rp.build_case("case03", out / "case03.db")
    finally:
        rp.gold_path = saved
    _fill_up_to_88(conn)
    yield conn
    conn.close()


def _fill_up_to_88(conn) -> None:
    """Copies of one text from DIAZ on Item 1, until the day holds 88 between the two."""
    names = [c[1] for c in conn.execute("PRAGMA table_info(messages)")]
    one = conn.execute(
        "SELECT m.* FROM messages m JOIN accounts a ON a.id = m.sender_account_id WHERE"
        " m.source_id = 'item1' AND a.app = 'SMS' AND a.identifier = '+17185550122'"
        " AND m.ts_utc LIKE '2026-03-03T%' LIMIT 1"
    ).fetchone()
    kept = dict(zip(names, one, strict=True))
    to = conn.execute(
        "SELECT account_id, raw FROM message_recipients WHERE message_id = ?", (kept["id"],)
    ).fetchall()
    (held,) = conn.execute(
        "SELECT COUNT(*) FROM messages WHERE thread_id = ? AND ts_utc LIKE '2026-03-03T%'",
        (kept["thread_id"],),
    ).fetchone()
    for i in range(N - held):
        new = {**kept, "id": f"{kept['id']}-{i}", "locator": f"{kept['locator']}-{i}",
               "body": f"note {i}",
               "ts_utc": f"2026-03-03T{15 + i // 60}:{i % 60:02}:00Z"}  # fmt: skip
        conn.execute(
            f"INSERT INTO messages VALUES ({', '.join('?' * len(names))})", [new[n] for n in names]
        )
        conn.executemany(
            "INSERT INTO message_recipients VALUES (?, ?, ?)",
            [(new["id"], a, raw) for a, raw in to],
        )


def test_the_control_is_supported_by_its_count_alone(case03):
    assert rests_outside(CONTROL, ClaimType.COUNT) is None
    _, checks, decision = _audit(case03, "CONTROL_count", [COUNT])
    assert [c.outcome for c in checks] == [CheckOutcome.PASS]
    assert decision.verdict is Verdict.SUPPORTED


@pytest.mark.parametrize("name", sorted(DELETED))
def test_88_messages_never_support_that_someone_deleted_them(case03, name):
    moved = rests_outside(DELETED[name], ClaimType.COUNT)
    assert moved is not None and moved[0] is ClaimType.EVENT
    for kind in ("event", "count"):  # as stored now, and if the rule had missed it
        made, checks, decision = _audit(case03, f"{name}_{kind}", [COUNT])
        assert decision.verdict is Verdict.UNPROVEN, (kind, [a.text for a in made])
        # never because the number fails (the 88 are there): the audit makes no count of a claim
        # that tells of deleting, and one it made would pass
        assert {c.outcome for c in checks} <= {CheckOutcome.PASS}, kind
