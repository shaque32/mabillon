"""Independent count of a LEAPP run's output (json and sqlite3 only, never Mabillon's importer).

Validation v5 reads its held-out phones through the LEAPP importer, so bar 8 compares Mabillon's
import counts with this reader's. Like dump_ufdr.py, it imports nothing from core/ on purpose,
and it was written from the LAVA format, not from the importer's code.

A LEAPP run (iLEAPP, ALEAPP) writes `_lava_data.lava`, a JSON manifest (parser_info,
lava_schema_version, profile_used, and artifacts by category, each with name, tablename, module,
column_map, record_count and source_path), and `_lava_artifacts.db`, one SQLite table per
artifact.

Usage: python3 -I eval/validation/dump_lava.py <lava_dir> <kinds.json> <out.json>
(by path: -I keeps the working directory off sys.path, so `-m eval...` would not be found)
kinds.json maps each table read as a kind to that kind and its dedupe columns, if any:
    {"sms": {"kind": "message", "dedupe": "message_row_id"},
     "get_googlemessages": {"kind": "message",
                            "dedupe": ["conversation_id", "message_timestamp", "direction"]}}
A table with dedupe columns is counted by its distinct values of those columns, over rows where
none is null (iLEAPP's SMS table has one row per attachment); any other table by its rows. A
table may also be listed with "kind": "skip" (one that repeats another, such as ALEAPP's
get_sms_mms_combined): its rows are reported, it is never counted, and its dedupe columns, if
any, are never read. A kinds file that names one table twice, in any spelling, stops the
reader. The manifest's record_count
is reported beside the live count and never used as the count.
"""

import hashlib
import json
import re
import sqlite3
import sys
from pathlib import Path

MANIFEST = "_lava_data.lava"
DATABASE = "_lava_artifacts.db"
KINDS = ("message", "call", "contact")
SKIP = "skip"
# 1.1.0: a table LEAPP filled by reading one database under two names is counted without the
# repeated rows (`read_twice_copies`), as docs/ingest/leapp.md says the importer keeps them.
VERSION = "1.1.0"


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def manifest_tables(manifest: dict) -> dict[str, dict]:
    """Each artifact the manifest lists, by its table name as SQLite compares it (`fold`)."""
    out: dict[str, dict] = {}
    for category, artifacts in (manifest.get("artifacts") or {}).items():
        for art in artifacts if isinstance(artifacts, list) else artifacts.values():
            table = art.get("tablename")
            if not table:
                continue
            if fold(table) in out:
                raise SystemExit(f"dump_lava: the manifest lists table {table!r} twice")
            out[fold(table)] = {**art, "category": category}
    return out


_ASCII_LOWER = str.maketrans("ABCDEFGHIJKLMNOPQRSTUVWXYZ", "abcdefghijklmnopqrstuvwxyz")


def no_duplicate_keys(pairs: list[tuple[str, object]]) -> dict:
    """json.loads keeps only the last of two equal keys; a kinds file that names a table twice
    must stop the reader instead (Claude review on #263)."""
    out: dict = {}
    for k, v in pairs:
        if k in out:
            raise SystemExit(f"dump_lava: kinds names table {k!r} twice")
        out[k] = v
    return out


def fold(name: str) -> str:
    """A table or column name as SQLite compares it: only A-Z fold, so "SMS" is "sms" but "Ä"
    and "ä" stay two names (CodeRabbit on #263)."""
    return name.translate(_ASCII_LOWER)


def quote(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


MAGISK_MIRROR = ".magisk/mirror/"
USER_0 = re.compile(r"(^|/)data/user/0/")


def tidy(path: str) -> str:
    """A listed path with either slash, trimmed, with no leading slash."""
    return path.strip().replace("\\", "/").lstrip("/")


def files_named(source_path: object) -> dict[str, str]:
    """Each different path an artifact lists (one per line, `tidy`) -> one of the listed paths
    naming the same file. Android keeps one app folder at data/data/<app> and data/user/0/<app>,
    so two plain paths name one file when they match with data/user/0/ read as data/data/. A
    rooted phone's Magisk shows every file again under <root>/.magisk/mirror/, so a mirror path
    names the file of a plain path that is, or ends with /, the part after the mirror (whatever
    extraction folder either sits in). No other text is read as a path."""
    if not isinstance(source_path, str):
        return {}
    lines = sorted({tidy(x) for x in source_path.splitlines() if x.strip()})
    spelled: dict[str, tuple[str, bool]] = {}
    for line in lines:
        cut = line.rfind(MAGISK_MIRROR)
        rest = line[cut + len(MAGISK_MIRROR) :].lstrip("/") if cut >= 0 else line
        spelled[line] = (USER_0.sub(r"\1data/data/", rest), cut >= 0)
    same_as = {line: line for line in lines}
    for i, a in enumerate(lines):
        for b in lines[i + 1 :]:
            (pa, ma), (pb, mb) = spelled[a], spelled[b]
            if ma or mb:
                mirror, plain = (pa, pb) if ma else (pb, pa)
                match = plain == mirror or plain.endswith("/" + mirror)
            else:
                match = pa == pb
            if match:
                target = same_as[a]
                for line, to in same_as.items():
                    if to == same_as[b]:
                        same_as[line] = target
    return same_as


def reads_of_one_file(source_path: object) -> int:
    """The most of an artifact's different listed paths (one per line) that name one file."""
    groups: dict[str, int] = {}
    for to in files_named(source_path).values():
        groups[to] = groups.get(to, 0) + 1
    return max(groups.values(), default=1)


def read_twice_kept(conn: sqlite3.Connection, table: str, source_path: object) -> dict[int, int]:
    """Each repeat left when a table was filled from one file read k > 1 times
    (`reads_of_one_file`) -> the row id kept for it: every set of rows equal in every value (a
    value that is one of the listed paths compared as the file it names, `files_named`) keeps its
    lowest row ids, one per k rows; none unless every such set has a multiple of k rows."""
    k = reads_of_one_file(source_path)
    if k < 2:
        return {}
    names = files_named(source_path)
    real = {fold(r[1]) for r in conn.execute(f"PRAGMA table_info({quote(table)})")}
    alias = next((a for a in ("_rowid_", "rowid", "oid") if a not in real), None)
    if alias is None:
        raise SystemExit(f"dump_lava: table {table!r} hides its row ids")
    # each row keyed by a digest of its compared values, so a large table holds only ids
    sets: dict[bytes, list[int]] = {}
    for row in conn.execute(f"SELECT {alias}, * FROM {quote(table)}"):  # noqa: S608 - quoted
        vals = tuple(names.get(tidy(v), v) if isinstance(v, str) else v for v in tuple(row)[1:])
        sets.setdefault(hashlib.sha256(repr(vals).encode()).digest(), []).append(int(row[0]))
    if not sets or any(len(ids) % k for ids in sets.values()):
        return {}
    kept: dict[int, int] = {}
    for ids in sets.values():
        ids.sort()
        keep = len(ids) // k
        for i, copy in enumerate(ids[keep:]):
            kept[copy] = ids[i % keep]
    return kept


def read_twice_copies(conn: sqlite3.Connection, table: str, source_path: object) -> set[int]:
    """The row ids of the repeats `read_twice_kept` finds: rows that make no record."""
    return set(read_twice_kept(conn, table, source_path))


def count(
    conn: sqlite3.Connection,
    table: str,
    dedupe: str | list[str] | None,
    copies: set[int] | frozenset[int] = frozenset(),
) -> dict:
    cols = [r[1] for r in conn.execute(f"PRAGMA table_info({quote(table)})")]
    if not cols:
        raise SystemExit(f"dump_lava: table {table!r} is not in {DATABASE}")
    # Names are quoted, and each is one the database itself lists (sqlite_master, table_info).
    rows = conn.execute(f"SELECT COUNT(*) FROM {quote(table)}").fetchone()[0]  # noqa: S608
    # a repeat left by reading one file twice is no record (`read_twice_copies`); it equals a
    # kept row in every value, so a count by distinct dedupe values already counts it once
    out = {"rows": rows, "count": rows - len(copies), "read_twice_copies": len(copies)}
    if dedupe:
        keys = [dedupe] if isinstance(dedupe, str) else list(dedupe)
        by_case = {fold(c): c for c in cols}  # SQLite column names are case-insensitive
        for k in keys:
            if fold(k) not in by_case:
                raise SystemExit(f"dump_lava: table {table!r} has no column {k!r}")
        keys = [by_case[fold(k)] for k in keys]
        if len(set(keys)) != len(keys):
            raise SystemExit(f"dump_lava: table {table!r} names one dedupe column twice")
        names = ", ".join(quote(k) for k in keys)
        no_null = " AND ".join(f"{quote(k)} IS NOT NULL" for k in keys)
        out["count"] = conn.execute(
            f"SELECT COUNT(*) FROM (SELECT DISTINCT {names} FROM {quote(table)}"  # noqa: S608
            f" WHERE {no_null})"
        ).fetchone()[0]
        out["null_dedupe_rows"] = (
            rows
            - conn.execute(
                f"SELECT COUNT(*) FROM {quote(table)} WHERE {no_null}"  # noqa: S608
            ).fetchone()[0]
        )
    return out


def read(lava_dir: Path, kinds: dict[str, dict]) -> dict:
    manifest_path, db_path = lava_dir / MANIFEST, lava_dir / DATABASE
    manifest = json.loads(manifest_path.read_text("utf-8"))
    listed = manifest_tables(manifest)
    # as_uri() escapes '#', '?' and '%' in the path, so mode=ro always applies (Greptile on #263).
    conn = sqlite3.connect(f"{db_path.resolve().as_uri()}?mode=ro", uri=True)
    try:
        # SQLite table names are case-insensitive, so a kinds entry "SMS" names table "sms".
        in_db = {
            fold(r[0]): r[0]
            for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
            if not fold(r[0]).startswith("sqlite_")
        }
        # Two entries for one table would count it twice (CodeRabbit on #263).
        named: dict[str, str] = {}
        for table in kinds:
            if fold(table) in named:
                raise SystemExit(
                    f"dump_lava: kinds names table {table!r} twice ({named[fold(table)]!r})"
                )
            named[fold(table)] = table
        tables: dict[str, dict] = {}
        totals = {k: 0 for k in KINDS}
        for table, spec in sorted(kinds.items()):
            kind = spec.get("kind")
            if kind not in (*KINDS, SKIP):
                raise SystemExit(f"dump_lava: {table!r} has kind {kind!r}, not one of {KINDS}")
            name = in_db.get(fold(table))
            art = listed.get(fold(table), {})
            if name is None:
                # A table the importer reads but this run did not write: zero, said so, with
                # what the manifest says of it (a listed table with records is flagged below).
                tables[table] = {
                    "kind": kind,
                    "present": False,
                    "count": 0,
                    "manifest_record_count": art.get("record_count"),
                    "in_manifest": fold(table) in listed,
                }
                continue
            # A skipped table is never counted, so its dedupe columns are never checked.
            got = count(
                conn,
                name,
                None if kind == SKIP else spec.get("dedupe"),
                read_twice_copies(conn, name, art.get("source_path")),
            )
            tables[table] = {
                "kind": kind,
                "present": True,
                **got,
                "manifest_record_count": art.get("record_count"),
                "in_manifest": fold(table) in listed,
                "source_path": art.get("source_path"),
            }
            if kind != SKIP:
                totals[kind] += got["count"]
        # Every written table no kind names, listed in the manifest or not: none is left out
        # of the count without being reported.
        unread = sorted(in_db[t] for t in in_db.keys() - named)
        unlisted = sorted(in_db[t] for t in in_db.keys() - listed.keys())
        # Every table the manifest lists that the database does not hold, with its record_count.
        unwritten = {
            listed[t]["tablename"]: listed[t].get("record_count")
            for t in sorted(listed.keys() - in_db.keys())
        }
    finally:
        conn.close()
    parser = manifest.get("parser_info") or {}
    return {
        "dump_lava_version": VERSION,
        "manifest_sha256": sha256(manifest_path),
        "database_sha256": sha256(db_path),
        "leapp_name": parser.get("leapp_name"),
        "leapp_version": parser.get("leapp_version"),
        "lava_schema_version": manifest.get("lava_schema_version"),
        "profile_used": manifest.get("profile_used"),
        "counts": totals,
        "tables": tables,
        "tables_not_counted": unread,  # written, read as no kind
        "tables_not_in_manifest": unlisted,  # written, but the manifest lists no artifact
        "tables_not_in_database": unwritten,  # listed but not written: {name: record_count}
        "manifest_count_differs": sorted(
            t
            for t, v in tables.items()
            if v.get("manifest_record_count") not in (None, v["rows"] if v["present"] else 0)
        ),
    }


def connect(lava_dir: Path) -> sqlite3.Connection:
    """The database, read-only."""
    return sqlite3.connect(f"{(lava_dir / DATABASE).resolve().as_uri()}?mode=ro", uri=True)


def artifacts(lava_dir: Path, conn: sqlite3.Connection) -> tuple[str, list[dict]]:
    """(the tool as the manifest names it, each artifact entry with a table: its category, its
    key (artifact_key, else its table name), its table as the database spells it (None when the
    database does not hold it), its column_map and its data_views), for the import check's field
    sample."""
    manifest = json.loads((lava_dir / MANIFEST).read_text("utf-8"))
    in_db = {
        fold(r[0]): r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
    }
    out = []
    for category, arts in (manifest.get("artifacts") or {}).items():
        for art in arts if isinstance(arts, list) else []:
            if not isinstance(art, dict) or not art.get("tablename"):
                continue
            key = art.get("artifact_key")
            key = key if isinstance(key, str) and key.strip() else str(art["tablename"])
            out.append({
                "category": str(category),
                "key": key,
                "table": in_db.get(fold(str(art["tablename"]))),
                "column_map": {str(k): str(v) for k, v in (art.get("column_map") or {}).items()},
                "record_count": art.get("record_count"),
                # LEAPP's own conversation view of a chat artifact, when the manifest gives one
                "data_views": art["data_views"] if isinstance(art.get("data_views"), dict) else {},
                "source_path": art.get("source_path"),
            })  # fmt: skip
    tool = str((manifest.get("parser_info") or {}).get("leapp_name") or "")
    return tool, out


def table_rows(conn: sqlite3.Connection, table: str, column_map: dict[str, str]):
    """(row id, {column header as LEAPP wrote it: value as stored}) for each row, in the order
    SQLite returns them with no ORDER BY. The row id is read through the first of SQLite's names
    for it that is not a real column of the table."""
    real = {fold(r[1]) for r in conn.execute(f"PRAGMA table_info({quote(table)})")}
    alias = next((a for a in ("_rowid_", "rowid", "oid") if a not in real), None)
    if alias is None:
        raise SystemExit(f"dump_lava: table {table!r} hides its row ids")
    cur = conn.execute(f"SELECT {alias}, * FROM {quote(table)}")  # noqa: S608 - quoted name
    names = [column_map.get(d[0], d[0]) for d in cur.description[1:]]
    for row in cur:
        yield int(row[0]), dict(zip(names, row[1:], strict=True))


def main(argv: list[str] | None = None) -> None:
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 3:
        raise SystemExit(__doc__)
    lava_dir, kinds_path, out = Path(args[0]), Path(args[1]), Path(args[2])
    kinds = json.loads(kinds_path.read_text("utf-8"), object_pairs_hook=no_duplicate_keys)
    result = read(lava_dir, kinds)
    out.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", "utf-8")
    print(json.dumps(result["counts"]))


if __name__ == "__main__":
    main()
