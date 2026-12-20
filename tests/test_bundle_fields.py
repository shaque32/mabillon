"""Every field of every bundle table is bound: editing it in a bundle, with bundle.json's hashes
rewritten as a careful tamperer would, fails verify-bundle, unless verify.NOT_BOUND lists it
with its reason (docs/bundle.md lists those too). A column a later schema adds fails here until
a check binds it or NOT_BOUND names it. Synthetic case01 only; case02 is never used here."""

from __future__ import annotations

import hashlib
import io
import json
import sqlite3
import zipfile
from datetime import UTC, datetime
from pathlib import Path

import pytest

from core.audit.case_events import plain
from core.bundle import export
from core.bundle.verify import FAIL, NOT_BOUND, verify_data
from core.contracts import ExcerptSplit
from core.ingest import rows_digest
from core.restore.store import add_exhibit
from core.review import actions, audit_log
from tests.test_bundle import _export, hosted  # noqa: F401 - hosted is a fixture
from tests.test_report_consistency import START, _build

EXPERT = "expert:Dana Reyes"
LATER = datetime(2026, 10, 21, 12, tzinfo=UTC)

# Tables no fixture here fills. Their columns are pinned, so a new one still fails below.
# locations: an importer's rows, bound by its import digest (test_every_source_table_is_digested).
# translations: NOT_BOUND.
# message_services, call_kinds (schema 0.10.0, written by the LEAPP importer; case01 is a UFDR):
# bound by the import digest (rows_digest.TABLES) and, for a cited record, the claim's rows
# digest (pipeline._cited; tests/test_bundle.py).
UNFILLED = {
    "message_services": ["message_id", "service", "raw"],
    "call_kinds": ["call_id", "kind", "raw"],
    "locations": [
        "id",
        "source_id",
        "locator",
        "device_id",
        "ts_utc",
        "ts_offset_min",
        "ts_raw",
        "lat",
        "lon",
        "accuracy_m",
    ],  # fmt: skip
    "translations": ["id", "message_id", "target_lang", "text", "model_run_id"],
}

COLUMNS = [(t, c) for t, cols in export.schema_tables() for c in cols]


@pytest.fixture(scope="module")
def everything(tmp_path_factory):  # noqa: ANN201
    """case01 audited and reviewed (tests/test_report_consistency.py), then an alias, a defined
    event and a pasted exhibit added, so those tables hold rows too; the whole case exported."""
    folder = tmp_path_factory.mktemp("bundle-fields")
    conn = _build(folder / "case01.db", START)
    clock = lambda: LATER  # noqa: E731
    person = conn.execute("SELECT id FROM persons ORDER BY id").fetchone()[0]
    actions.set_aliases(conn, person, ["SUBJECT-9"], EXPERT, clock)
    para_id, text = conn.execute("SELECT id, text FROM govdoc_paragraphs ORDER BY rowid").fetchone()
    words = plain(" ".join(text.split()[:4]))
    actions.add_event(
        conn, "the test day", "2026-03-12", "2026-03-12", para_id, words, EXPERT, clock
    )
    add_exhibit(
        conn,
        "Government Exhibit 4",
        'Telegram chat, Item 1\n3/12/2026 8:11 PM @northstar: "The package will be at Marcs."\n',
        ExcerptSplit.LINE,
        EXPERT,
        clock=clock,
    )
    path = _export(conn, folder)
    yield path.read_bytes()
    conn.close()


def _files(data: bytes) -> dict[str, bytes]:
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        return {n: zf.read(n) for n in zf.namelist()}


def _rebuilt(files: dict[str, bytes], name: str, text: bytes) -> bytes:
    new = dict(files)
    new[name] = text
    manifest = json.loads(new[export.MANIFEST])
    manifest["files"][name]["sha256"] = hashlib.sha256(text).hexdigest()
    new[export.MANIFEST] = json.dumps(manifest).encode()
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for n, d in new.items():
            zf.writestr(n, d)
    return buf.getvalue()


def _changed(v: object) -> object:
    """A different value of the same kind: one character, one unit, or a value for a NULL."""
    if isinstance(v, bool):
        return not v
    if isinstance(v, int | float):
        return v + 1
    if isinstance(v, str) and v:
        i = len(v) // 2
        return v[:i] + ("x" if v[i] != "x" else "y") + v[i + 1 :]
    return "x"


def _edit(data: bytes, table: str, column: str) -> bytes | None:
    """The bundle with `column` changed in one row of `table` (a row where it is set, if any),
    or None when the bundle holds no row of the table."""
    files = _files(data)
    name = f"{export.TABLES}{table}.jsonl"
    lines = files[name].decode("utf-8").splitlines()
    if not lines:
        return None
    rows = [i for i, x in enumerate(lines) if json.loads(x).get(column) is not None] or list(
        range(len(lines))
    )
    i = rows[len(rows) // 2]
    row = json.loads(lines[i])
    row[column] = _changed(row[column])
    lines[i] = json.dumps(row, ensure_ascii=False, sort_keys=True)
    return _rebuilt(files, name, ("\n".join(lines) + "\n").encode("utf-8"))


def test_the_fixture_bundles_verify(everything, hosted):  # noqa: F811
    for data in (everything, hosted[1].read_bytes()):
        assert not [f.detail for f in verify_data(data) if f.level == FAIL]


@pytest.mark.parametrize(("table", "column"), COLUMNS, ids=[f"{t}.{c}" for t, c in COLUMNS])
def test_editing_any_field_fails_verify(everything, hosted, table, column):  # noqa: F811
    if table in NOT_BOUND or f"{table}.{column}" in NOT_BOUND:
        return
    edited = _edit(everything, table, column) or _edit(hosted[1].read_bytes(), table, column)
    if edited is None:
        assert column in UNFILLED.get(table, []), (
            f"no fixture bundle holds a {table} row: fill one, or pin {table}.{column} in "
            "UNFILLED with what binds it"
        )
        return
    fails = [f for f in verify_data(edited) if f.level == FAIL]
    assert fails, f"{table}.{column} can be edited and the bundle still verifies"


def test_every_source_table_is_digested():
    """Every table whose rows belong to an imported source is in the import row digest, so a
    new one is bound from its first import."""
    mem = sqlite3.connect(":memory:")
    try:
        from core.db import apply_schema

        apply_schema(mem)
        by_source = {
            t
            for (t,) in mem.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
            )
            if any(r[1] == "source_id" for r in mem.execute(f"PRAGMA table_info({t})"))
        }
    finally:
        mem.close()
    # source_coverage is the import's own logged record; evidence_items and exhibit_matches
    # name a source they cite, and are bound by the claim digests and by matching again.
    assert by_source - {"source_coverage", "evidence_items", "exhibit_matches"} <= set(
        rows_digest.TABLES
    )


def test_what_is_not_bound_is_documented():
    doc = (Path(__file__).resolve().parents[1] / "docs" / "bundle.md").read_text("utf-8")
    for key in NOT_BOUND:
        assert f"`{key}`" in doc, f"docs/bundle.md does not list {key} as not bound"


def test_a_scope_claim_cannot_turn_an_edited_row_into_a_note(everything):
    """A tamperer edits a message and has bundle.json claim the scope left messages out: the
    import digest is recomputed from the rows held and the hashes withheld.jsonl lists, so the
    edit still fails (review of #299)."""
    files = _files(everything)
    name = f"{export.TABLES}messages.jsonl"
    lines = files[name].decode("utf-8").splitlines()
    row = json.loads(lines[-1])
    row["body"] = f"{row['body']} x"
    lines[-1] = json.dumps(row, ensure_ascii=False, sort_keys=True)
    files[name] = ("\n".join(lines) + "\n").encode("utf-8")
    manifest = json.loads(files[export.MANIFEST])
    manifest["scope"] = {"included": list(export.PARTS), "left_out": {"messages": 1}}
    files[export.MANIFEST] = json.dumps(manifest).encode()
    edited = _rebuilt(files, name, files[name])
    fails = {f.check for f in verify_data(edited) if f.level == FAIL}
    assert "import rows" in fails, fails


@pytest.mark.parametrize(
    ("table", "included"),
    [
        # a part the export always ships whole: the document's paragraphs, a phone
        ("govdoc_paragraphs", [p for p in export.PARTS if p != "prompts"]),
        ("devices", [p for p in export.PARTS if p != "records"]),
        # a record table while the scope includes records
        ("messages", [p for p in export.PARTS if p != "prompts"]),
    ],
)
def test_a_scope_cannot_leave_out_rows_it_ships_whole(everything, table, included):
    """A tamperer drops a row and lists its hash as withheld: only record rows, and only in a
    scope without records, can be left out (review of #299, round 2)."""
    files = _files(everything)
    name = f"{export.TABLES}{table}.jsonl"
    lines = files[name].decode("utf-8").splitlines()
    if table == "govdoc_paragraphs":  # a row no other row names; others keep theirs
        files[name] = ("\n".join(lines[:-1]) + "\n").encode("utf-8")
    sid = json.loads(files[f"{export.TABLES}sources.jsonl"].decode().splitlines()[0])["id"]
    gone = hashlib.sha256(lines[-1].encode("utf-8")).hexdigest()
    withheld = {"kind": "rows", "source_id": sid, "table": table, "sha256": [gone]}
    files[export.WITHHELD] = (json.dumps(withheld) + "\n").encode()
    manifest = json.loads(files[export.MANIFEST])
    manifest["scope"] = {"included": included, "left_out": {table: 1}}
    manifest["files"][export.WITHHELD]["sha256"] = hashlib.sha256(
        files[export.WITHHELD]
    ).hexdigest()
    files[export.MANIFEST] = json.dumps(manifest).encode()
    edited = _rebuilt(files, name, files[name])
    found = [f for f in verify_data(edited) if f.level == FAIL]
    assert any(f.check == "scope" and "ships whole" in f.detail for f in found), found


def _forge(data: bytes, tables: tuple[str, ...]) -> bytes:
    """The bundle with a made-up source added (cloned from the first), with a row of its own in
    each of `tables` cloned from the first source's, and nothing in the audit log."""
    files = _files(data)
    manifest = json.loads(files[export.MANIFEST])
    was = json.loads(files[f"{export.TABLES}sources.jsonl"].decode().splitlines()[0])["id"]
    sid, ids = f"{was}-forged", {}
    for table in ("sources", *tables):
        name = f"{export.TABLES}{table}.jsonl"
        lines = files[name].decode("utf-8").splitlines()
        rows = [json.loads(x) for x in lines]
        mine = [r for r in rows if r.get("source_id") == was]
        row = dict(rows[0] if table == "sources" or not mine else mine[0])
        row["id"] = sid if table == "sources" else f"{row['id']}-forged"
        if table != "sources":
            row["source_id"] = sid
        if table == "threads":
            row["device_id"] = None
        if table == "messages":
            row["thread_id"], row["body"] = ids["threads"], "FORGED MESSAGE"
        ids[table] = row["id"]
        lines.append(json.dumps(row, ensure_ascii=False, sort_keys=True))
        files[name] = ("\n".join(lines) + "\n").encode("utf-8")
        manifest["files"][name]["sha256"] = hashlib.sha256(files[name]).hexdigest()
    files[export.MANIFEST] = json.dumps(manifest).encode()
    name = f"{export.TABLES}sources.jsonl"
    return _rebuilt(files, name, files[name])


_NO_IMPORT = "no import of it is in the log"


@pytest.mark.parametrize(
    "tables",
    [
        ("devices", "threads", "messages"),
        # a document row too, and no device: still a forged phone source (Grok on #299, round 2)
        ("govdocs", "threads", "messages"),
    ],
)
def test_a_forged_source_with_no_import_in_the_log_fails(everything, tables):
    """A tamperer adds a source with records of its own and nothing in the audit log: that is
    no legacy source, so verify fails it, not notes it (Grok on #299)."""
    found = [f for f in verify_data(_forge(everything, tables)) if f.level == FAIL]
    assert any(f.check == "import rows" and _NO_IMPORT in f.detail for f in found), found


def test_a_document_source_with_no_import_in_the_log_is_noted(everything):
    """A source holding only a government document is what a case made before the reader logged
    its import holds: noted, not failed (verify.NOT_BOUND)."""
    findings = verify_data(_forge(everything, ("govdocs",)))
    assert not [f for f in findings if f.check == "import rows" and f.level == FAIL], findings
    assert any(
        f.check == "import rows" and "before import row digests" in f.detail for f in findings
    )


def test_a_source_imported_before_digests_is_noted(tmp_path):
    """A source whose import is logged but whose rows have no digest (a case from before this
    release) is noted, not failed."""
    conn = _build(tmp_path / "case01.db", START)
    entries = conn.execute(
        "SELECT seq, at_utc, actor, action, payload_json FROM audit_log ORDER BY seq"
    ).fetchall()
    assert any(a == rows_digest.ACTION for _s, _t, _c, a, _p in entries)
    # the log as a case from before import digests holds it: the same chain, less those entries
    trigger = conn.execute(
        "SELECT sql FROM sqlite_master WHERE type = 'trigger' AND name = 'audit_log_no_delete'"
    ).fetchone()[0]
    conn.execute("DROP TRIGGER audit_log_no_delete")
    conn.execute("DELETE FROM audit_log")
    conn.execute(trigger)
    prev = ""
    for seq, (_s, at, actor, action, payload) in enumerate(
        (e for e in entries if e[3] != rows_digest.ACTION), 1
    ):
        h = audit_log.entry_hash(prev, at, actor, action, payload)
        conn.execute(
            "INSERT INTO audit_log (seq, at_utc, actor, action, payload_json, prev_hash, hash)"
            " VALUES (?, ?, ?, ?, ?, ?, ?)",
            (seq, at, actor, action, payload, prev, h),
        )
        prev = h
    conn.commit()
    data = _export(conn, tmp_path).read_bytes()
    conn.close()
    findings = verify_data(data)
    assert not [f for f in findings if f.check == "import rows" and f.level == FAIL], findings
    assert any(
        f.check == "import rows" and "before import row digests" in f.detail for f in findings
    )


def test_a_line_separator_inside_a_text_exports_and_verifies(tmp_path):
    """Phone text can hold U+2028: the bundle's JSONL is split only at "\\n", so a text holding
    one exports and verifies clean (export raised JSONDecodeError; Grok on #299)."""
    conn = _build(tmp_path / "case01.db", START)
    add_exhibit(
        conn,
        "Government Exhibit 5",
        'Telegram chat, Item 1\n3/12/2026 8:11 PM @northstar: "one two three\x85"\n',
        ExcerptSplit.LINE,
        EXPERT,
        clock=lambda: LATER,
    )
    data = _export(conn, tmp_path).read_bytes()
    conn.close()
    assert " " in _files(data)[f"{export.TABLES}exhibits.jsonl"].decode("utf-8")
    assert not [f for f in verify_data(data) if f.level == FAIL]
    assert export.jsonl_lines('{"a": "x y"}\n{"b": 1}\n') == ['{"a": "x y"}', '{"b": 1}']
