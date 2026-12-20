"""The report's line for an item's latest review (core/report/html.review_label)."""

from __future__ import annotations

import re
import sqlite3
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

from core.contracts import EvidenceItem
from core.report.html import review_label


@pytest.fixture
def conn():
    c = sqlite3.connect(":memory:")
    c.execute(
        "CREATE TABLE evidence_reviews (id TEXT, evidence_id TEXT, seq INTEGER,"
        " reviewer_kind TEXT, reviewer TEXT, status TEXT, reason TEXT, decided_at_utc TEXT)"
    )
    yield c
    c.close()


def _item() -> EvidenceItem:
    # review_label reads only the item's id
    return SimpleNamespace(id="ev:1")  # type: ignore[return-value]


def _review(conn, seq: int, kind: str, who: str, status: str) -> None:
    conn.execute(
        "INSERT INTO evidence_reviews VALUES (?, 'ev:1', ?, ?, ?, ?, 'seen it', ?)",
        (f"rv:ev:1#{seq}", seq, kind, who, status, datetime(2026, 1, 1, tzinfo=UTC).isoformat()),
    )


def test_a_counsel_review_reads_as_counsels_never_as_an_experts(conn):
    # the report raised KeyError on an item counsel accepted (fidelity validation 2026-12-15)
    _review(conn, 1, "counsel", "counsel:Ann Lee", "counsel_accepted")
    line = re.sub(r"<[^>]+>", "", review_label(conn, _item()))
    assert line == (
        "Accepted by counsel:Ann Lee (counsel's work product, not confirmed by an expert):"
        " \u201cseen it\u201d"
    )
    _review(conn, 2, "counsel", "counsel:Ann Lee", "open")
    assert re.sub(r"<[^>]+>", "", review_label(conn, _item())) == (
        "Reopened by counsel:Ann Lee: \u201cseen it\u201d"
    )


def test_the_verdict_trace_names_counsels_review_as_counsels(conn):
    # the trace read "Local AI reviewer dismissed" for a counsel acceptance (review of #299)
    from core.report.html import _expert_step

    decided = datetime(2026, 2, 1, tzinfo=UTC)
    _review(conn, 1, "counsel", "counsel:Ann Lee", "counsel_accepted")
    step = re.sub(r"<[^>]+>", "", _expert_step(conn, _item(), decided))
    assert step == "Counsel accepted: counsel:Ann Lee; not confirmed by an expert"
    _review(conn, 2, "counsel", "counsel:Ann Lee", "open")
    step = re.sub(r"<[^>]+>", "", _expert_step(conn, _item(), decided))
    assert step == "Counsel reopened: counsel:Ann Lee; no expert has decided it"
