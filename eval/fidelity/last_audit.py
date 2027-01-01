"""The rows of a case its pages rest on, once an audit was made again.

An audit adds rows and removes none: the parts, checks and evidence items of the one before stay
in the case, and the log's entry on each claim lists those the claim rests on since. A count over
all of them would find each part twice.

Part of the citation tracer; read-only, and imports nothing from core/ or ui/ on purpose.
"""

from __future__ import annotations

import json
import sqlite3

TABLES = {"assumptions": "assumptions", "check_results": "checks", "evidence_items": "evidence"}


def only_the_last(c: sqlite3.Connection) -> None:
    """On this connection alone, the three tables hold the rows of each claim's last audit. A claim
    whose entry lists none keeps all it has, and a case audited once is left as it is."""
    held = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    if not held >= {"audit_log", *TABLES}:
        return
    last: dict[str, dict] = {}
    for (p,) in c.execute(
        "SELECT payload_json FROM audit_log WHERE action = 'pipeline.claim' ORDER BY seq"
    ):
        d = json.loads(p)
        if d.get("claim_id") and d.get("manifest"):
            last[d["claim_id"]] = d["manifest"]
    of = {
        "assumptions": "SELECT id, claim_id FROM main.assumptions",
        **{
            t: f"SELECT x.id, a.claim_id FROM main.{t} x JOIN main.assumptions a"  # noqa: S608
            " ON a.id = x.assumption_id"
            for t in ("check_results", "evidence_items")
        },
    }
    for table, name in TABLES.items():
        kept = {i for m in last.values() for i in m.get(name, ())}
        gone = [(i,) for i, claim in c.execute(of[table]) if claim in last and i not in kept]
        if not gone:
            continue
        c.execute(f"CREATE TEMP TABLE {table} AS SELECT * FROM main.{table}")  # noqa: S608
        c.execute(f"CREATE UNIQUE INDEX temp.{table}_by_id ON {table} (id)")
        c.executemany(f"DELETE FROM temp.{table} WHERE id = ?", gone)  # noqa: S608
