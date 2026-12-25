"""What an import stored, bound to the audit log (`import.rows`).

Each importer, and the government document reader, logs one entry after its last write, in the
same transaction: for every table it fills, the columns, the row count and one SHA-256 over the
per-row hashes of that source's rows. Nothing changes these rows after an import (a removed
file takes all of them, logged as case.remove_file), so verify-bundle recomputes each digest
from the bundle's tables and an edited, added or dropped row fails. A table a scoped bundle
left rows out of is recomputed from the rows it holds and the hashes withheld.jsonl lists for
the rest (core/bundle/export.py), so an edited row fails in a scoped bundle too.

The entry names its columns, so a column a later schema adds is reported as not bound rather
than failing every older case.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from datetime import datetime
from typing import Any

from core.review import audit_log

ACTION = "import.rows"

# table -> the rows of one source. Every table an importer or the document reader writes.
_ROWS: dict[str, str] = {
    "sources": "id = ?",
    "devices": "source_id = ?",
    "accounts": "source_id = ?",
    "threads": "source_id = ?",
    "messages": "source_id = ?",
    "message_recipients": "message_id IN (SELECT id FROM messages WHERE source_id = ?)",
    "attachments": "source_id = ?",
    "calls": "source_id = ?",
    "contacts": "source_id = ?",
    "locations": "source_id = ?",
    "govdocs": "source_id = ?",
    "govdoc_paragraphs": "govdoc_id IN (SELECT id FROM govdocs WHERE source_id = ?)",
    # a message's service and a call's kind, where the source stated them (schema 0.10.0)
    "message_services": "message_id IN (SELECT id FROM messages WHERE source_id = ?)",
    "call_kinds": "call_id IN (SELECT id FROM calls WHERE source_id = ?)",
}
TABLES = tuple(_ROWS)


def _columns(conn: sqlite3.Connection, table: str) -> list[str]:
    return [r[1] for r in conn.execute(f"PRAGMA table_info({table})")]


def row_hashes(
    conn: sqlite3.Connection, table: str, source_id: str, columns: list[str]
) -> dict[int, str]:
    """rowid -> SHA-256 of each of the source's rows in `table`, reading only `columns`: the
    canonical JSON of {column: value}."""
    cols = ", ".join(f'"{c}"' for c in columns)
    sql = f"SELECT rowid, {cols} FROM {table} WHERE {_ROWS[table]}"  # noqa: S608 - fixed names
    return {
        rowid: hashlib.sha256(
            json.dumps(
                dict(zip(columns, row, strict=True)),
                ensure_ascii=False,
                sort_keys=True,
                separators=(",", ":"),
            ).encode("utf-8")
        ).hexdigest()
        for rowid, *row in conn.execute(sql, (source_id,))
    }


def has_rows(conn: sqlite3.Connection, table: str, source_id: str) -> bool:
    """Whether the source has any row in `table`."""
    sql = f"SELECT 1 FROM {table} WHERE {_ROWS[table]} LIMIT 1"  # noqa: S608 - fixed names
    return conn.execute(sql, (source_id,)).fetchone() is not None


def combine(hashes: list[str]) -> str:
    """One SHA-256 over per-row hashes, in sorted order (so row order does not matter)."""
    return hashlib.sha256("\n".join(sorted(hashes)).encode("ascii")).hexdigest()


def table_digest(
    conn: sqlite3.Connection, table: str, source_id: str, columns: list[str]
) -> tuple[int, str]:
    """(row count, SHA-256 over the sorted per-row hashes) of the source's rows in `table`."""
    hashes = list(row_hashes(conn, table, source_id, columns).values())
    return len(hashes), combine(hashes)


def logged(entries: list[tuple[str, dict[str, Any]]]) -> dict[str, dict[str, Any]]:
    """source id -> its import.rows payload, from (action, payload) pairs in log order; a
    removed file's (case.remove_file) is dropped."""
    out: dict[str, dict[str, Any]] = {}
    for action, p in entries:
        sid = p.get("source_id")
        if action == ACTION and isinstance(sid, str):
            out[sid] = p
        elif action == "case.remove_file" and isinstance(sid, str):
            out.pop(sid, None)
    return out


def digest(conn: sqlite3.Connection, source_id: str) -> dict[str, Any]:
    """The `import.rows` payload for a source, as its rows stand now."""
    tables: dict[str, Any] = {}
    for table in TABLES:
        columns = _columns(conn, table)
        if not columns:
            # a side table a case made before schema 0.10.0 lacks: it holds no rows, and
            # verify notes a table the digest does not name
            continue
        rows, sha = table_digest(conn, table, source_id, columns)
        tables[table] = {"columns": columns, "rows": rows, "sha256": sha}
    return {"source_id": source_id, "tables": tables}


def log(conn: sqlite3.Connection, at_utc: datetime, source_id: str, **also: Any) -> None:
    """Log the source's row digest. Call inside the import's write transaction, after its
    last write. `also`: what the import found that no table has a place for."""
    audit_log.append(conn, at_utc, "system", ACTION, {**also, **digest(conn, source_id)})


def entry(conn: sqlite3.Connection, source_id: str) -> dict[str, Any] | None:
    """The payload of the source's last import, None when none is logged."""
    rows = conn.execute(
        "SELECT payload_json FROM audit_log WHERE action = ? ORDER BY seq DESC", (ACTION,)
    )
    return next((p for (j,) in rows if (p := json.loads(j)).get("source_id") == source_id), None)
