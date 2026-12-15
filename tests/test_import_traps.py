"""Known import traps found on the three public Cellebrite Reader 7.48 test-phone packages
(Hickman Android 12, Android 13, iOS 15.3.1; Digital Corpora), each rebuilt here as a synthetic
package with the same shape. Each test failed before its fix (plan: baker/plans/
ingestion-solid.md in project files).

1. A call the package writes as Direction 'Incoming' with Status 'Missed', 'Rejected' or
   'NotEstablishedUnknownReason' imported as an answered incoming call (Android 13: 63 of its
   101 phone calls).
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from core.contracts import CallDirection
from core.db import apply_schema
from core.ingest import ufdr_check
from core.ingest.cellebrite_common import stated_call_direction
from core.ingest.ufdr import UfdrImporter, _row
from eval.synthetic.ufdr import field, many, model, party, report_xml, ts_field, write_package

OWNER = ("+15550100001", None, True)
SAM = ("+15550100003", "Sam", False)
T = "2026-03-05T21:31:00.000-05:00"


def _db() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    conn.execute("PRAGMA foreign_keys = ON")
    apply_schema(conn)
    return conn


def _call(direction: str | None, status: str | None, kind: str | None = None) -> str:
    """A phone call as a Reader 7.48 package writes it: Direction, then Status."""
    caller, callee = (OWNER, SAM) if direction == "Outgoing" else (SAM, OWNER)
    return model(
        "Call",
        field("Direction", direction),
        field("Type", kind),
        field("Status", status),
        ts_field("TimeStamp", T),
        field("Duration", "00:00:00", "TimeSpan"),
        many("Parties", [party(*caller, role="From"), party(*callee, role="To")]),
    )


# (Direction, Status, Type) as written -> direction Mabillon stores
CALLS = [
    (("Incoming", "Missed", None), "missed"),
    (("Incoming", "Rejected", None), "missed"),
    (("Incoming", "NotEstablishedUnknownReason", None), "missed"),
    (("Incoming", "Established", None), "incoming"),
    (("Incoming", None, None), "incoming"),
    (("Incoming", None, "Missed"), "missed"),
    (("Outgoing", "NotEstablishedUnknownReason", None), "outgoing"),
    (("Outgoing", "Missed", None), "outgoing"),  # the phone placed it
    (("Outgoing", "Established", None), "outgoing"),
    (("Unknown", "Voicemail", None), "unknown"),
    (("Unknown", "Rejected", None), "missed"),
]


@pytest.fixture
def calls_package(tmp_path: Path) -> Path:
    xml = report_xml({"Call": [_call(d, s, k) for (d, s, k), _want in CALLS]})
    return write_package(tmp_path / "calls.ufdr", xml)


def test_an_unanswered_incoming_call_imports_as_missed(calls_package):
    conn = _db()
    UfdrImporter(source_id="u1").import_source(calls_package, conn)
    got = dict(conn.execute("SELECT locator, direction FROM calls"))
    want = {f"Call[{i}]": w for i, (_written, w) in enumerate(CALLS, start=1)}
    assert got == want
    # the caller of a missed call is the other side, never the phone
    (frm,) = conn.execute("SELECT from_account_id FROM calls WHERE locator = 'Call[1]'").fetchone()
    assert frm == "acct:u1:unknown:+15550100003"


def test_ufdr_check_reads_the_status_on_its_own_and_agrees(calls_package):
    d = ufdr_check.run(calls_package).shareable
    assert d["imported"] and d["differences"] == 0
    (check,) = [c for c in d["checks"] if c["record"] == "calls" and c["check"] == "direction"]
    # 'Unknown' is not a stated direction, so those two are not compared
    assert check["compared"] == len(CALLS) - 2 and check["differ"] == 0


@pytest.mark.parametrize(
    ("values", "want"),
    [
        ({"direction": "Incoming", "status": "Not Established"}, CallDirection.MISSED),
        ({"direction": "Incoming", "status": "not_answered"}, CallDirection.MISSED),
        ({"direction": "Incoming", "status": "Declined"}, CallDirection.MISSED),
        ({"direction": "Incoming", "status": "Connected"}, CallDirection.INCOMING),
        ({"type": "Rejected"}, CallDirection.MISSED),
        ({"type": "Incoming", "status": "Missed"}, CallDirection.MISSED),
        ({"direction": "Dialed", "status": "Missed"}, CallDirection.OUTGOING),
        ({"status": "Established"}, None),
    ],
)
def test_the_shared_mapper_reads_an_unanswered_status(values, want):
    """Excel and AXIOM imports use the same mapper (core/ingest/cellebrite_common.py)."""
    direction, _unmapped = stated_call_direction(_row("Call[1]", values, {}))
    assert direction == want
