"""A message's service and a call's kind (schema 0.10.0) in a scoped bundle.

They are rows of their own tables beside a message or a call, so a bundle that leaves the
record out leaves them out too, by hash, and verify recomputes the import's digest from the rows
held and those hashes. Before this, export trimmed the two tables and listed none of their
hashes, so every LEAPP case with a service on an uncited message was refused the default bundle
(found on the v5 phones, 2026-12-22). Synthetic data only."""

from __future__ import annotations

import itertools
import json
import sqlite3

import pytest

from core import pipeline
from core.bundle import export
from core.bundle.verify import FAIL, NOT_BOUND, NOTE, verify_data
from core.contracts import Assumption, CheckResult, ClaimType, DocKind
from core.db import apply_schema, connect
from core.ingest import rows_digest
from core.ingest.govdoc import PdfGovDocIngester
from core.ingest.leapp import LeappImporter
from core.review.actions import add_claim
from eval.pipeline_fakes import InconclusiveCheck, fake_components
from eval.run_pipeline import render_affidavit_pdf
from tests.test_bundle import _export
from tests.test_bundle_fields import _files, _rebuilt
from tests.test_leapp import _ios

SIDE = {"message_services": "message_id", "call_kinds": "call_id"}
# every combination of the parts a bundle may include
SCOPES = [
    parts for n in range(len(export.PARTS) + 1) for parts in itertools.combinations(export.PARTS, n)
]


class _RestsOnACall(InconclusiveCheck):
    """A check that rests on the phone's first call, so a scoped bundle ships that call."""

    def run(self, assumption: Assumption, conn: sqlite3.Connection) -> CheckResult:
        call = conn.execute(
            "SELECT id FROM calls WHERE source_id = 'ios' ORDER BY ts_utc LIMIT 1"
        ).fetchone()[0]
        return (
            super()
            .run(assumption, conn)
            .model_copy(update={"record_ids": [call], "source_ids": ["ios"]})
        )


@pytest.fixture(scope="module")
def case(tmp_path_factory):  # noqa: ANN201
    """A synthetic iLEAPP phone, three messages with a service and two calls with a kind, and
    case01's document: one claim, which rests on one message and one call."""
    folder = tmp_path_factory.mktemp("bundle-side-rows")
    conn = connect(folder / "case.db")
    apply_schema(conn)
    LeappImporter(source_id="ios").import_source(_ios().write_zip(folder / "ios.zip"), conn)
    pdf = render_affidavit_pdf("case01", folder / "affidavit.pdf")
    para = PdfGovDocIngester(DocKind.AFFIDAVIT).ingest(pdf, conn)[1][0].id
    text = 'The caller wrote "meet at 6".'
    add_claim(conn, "C90", para, text, ClaimType.CONTENT_MEANING, "expert:Dana Reyes")
    comps = fake_components()
    comps.checks = (_RestsOnACall(),)
    pipeline.run_audit(conn, comps, claim_ids=["C90"])
    counts = [conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in SIDE]  # noqa: S608
    assert counts == [3, 2]
    yield conn
    conn.close()


@pytest.fixture(scope="module")
def bundles(case, tmp_path_factory):  # noqa: ANN001, ANN201
    """The case exported with every combination of parts."""
    folder = tmp_path_factory.mktemp("bundle-every-scope")
    out = {}
    for i, parts in enumerate(SCOPES):
        path = _export(case, folder, f"{i}.zip", include=",".join(parts) or None)
        out[parts] = path.read_bytes()
    return out


def _rows(data: bytes, name: str) -> list[dict]:
    return [json.loads(x) for x in _files(data)[name].decode("utf-8").splitlines()]


def _with(data: bytes, name: str, rows: list[dict]) -> bytes:
    text = "".join(json.dumps(r, ensure_ascii=False, sort_keys=True) + "\n" for r in rows)
    return _rebuilt(_files(data), name, text.encode("utf-8"))


def _fails(data: bytes) -> list[str]:
    return [f"{f.check}: {f.detail}" for f in verify_data(data) if f.level == FAIL]


def test_every_table_a_scope_can_trim_is_one_it_lists_by_hash(case):
    """The class of this fault: a digested table `plan` leaves rows out of, which the bundle then
    does not list, fails verify. A new side table fails here until WITHHELD_ROWS names it."""
    trimmed = {
        table
        for parts in SCOPES
        for table, kept in export.plan(case, pipeline.view_run(case), parts).keep.items()
        if kept is not None and table in rows_digest.TABLES
    }
    assert set(SIDE) <= trimmed
    assert trimmed <= export.WITHHELD_ROWS


def test_a_table_kept_beside_a_record_is_named_with_the_record_tables():
    """Every digested table is either shipped whole in every scope or listed by hash: the
    sources, their phones and the document are the ones shipped whole."""
    whole = {"sources", "devices", "govdocs", "govdoc_paragraphs"}
    assert set(rows_digest.TABLES) - whole == export.WITHHELD_ROWS


def test_a_case_with_services_and_kinds_exports_and_verifies_in_every_scope(bundles):
    assert len(bundles) == 2 ** len(export.PARTS)
    for parts, data in bundles.items():
        assert not _fails(data), parts
        held = {t: len(_rows(data, f"{export.TABLES}{t}.jsonl")) for t in SIDE}
        listed = {
            w["table"]: len(w["sha256"])
            for w in _rows(data, export.WITHHELD)
            if w["kind"] == "rows" and w["table"] in SIDE
        }
        left_out = json.loads(_files(data)[export.MANIFEST])["scope"]
        if "records" in parts:
            assert (held, listed) == ({"message_services": 3, "call_kinds": 2}, {}), parts
        else:
            # one message and one call are cited; the rest are left out, counted and hashed
            assert (held, listed) == (
                {"message_services": 1, "call_kinds": 1},
                {"message_services": 2, "call_kinds": 1},
            ), parts
            assert {t: left_out["left_out"][t] for t in SIDE} == listed, parts


# Tampering is tried with no part, each part alone, all but each, and all: only the records part
# changes which of these rows a bundle holds.
TAMPERED = [p for p in SCOPES if len(p) in (0, 1, len(export.PARTS) - 1, len(export.PARTS))]


@pytest.mark.parametrize("table", SIDE)
@pytest.mark.parametrize("change", ["edited", "added", "dropped", "moved"])
def test_a_changed_side_row_fails_in_every_scope(bundles, table, change):
    name = f"{export.TABLES}{table}.jsonl"
    for parts in TAMPERED:
        data = bundles[parts]
        rows = _rows(data, name)
        if change == "edited":
            rows[0]["raw"] = "SMS"
        elif change == "dropped":
            rows = rows[1:]
        elif change == "added":
            parent = "calls" if table == "call_kinds" else "messages"
            taken = {r[SIDE[table]] for r in rows}
            free = [
                r["id"]
                for r in _rows(data, f"{export.TABLES}{parent}.jsonl")
                if r["id"] not in taken
            ]
            # a scoped bundle ships no record without its row: the second row is then a copy
            # under a record the bundle does not hold
            rows.append({**rows[0], SIDE[table]: free[0] if free else "msg:ios:none"})
        else:
            rows[0][SIDE[table]] = "msg:ios:other"
        fails = _fails(_with(data, name, rows))
        # a row under a record the bundle does not hold is caught as one with no parent
        caught = ("import rows: source ios: its " + table, "tables: ")
        assert any(f.startswith(caught) for f in fails), parts


@pytest.mark.parametrize("table", SIDE)
@pytest.mark.parametrize("change", ["hash changed", "hash dropped", "hash added", "line dropped"])
def test_a_changed_hash_of_a_left_out_side_row_fails(bundles, table, change):
    for parts in TAMPERED:
        data = bundles[parts]
        if "records" in parts:
            continue
        lines = _rows(data, export.WITHHELD)
        line = next(w for w in lines if w["kind"] == "rows" and w["table"] == table)
        if change == "hash changed":
            line["sha256"][0] = "0" * 64
        elif change == "hash dropped":
            line["sha256"] = line["sha256"][1:]
        elif change == "hash added":
            line["sha256"].append("0" * 64)
        else:
            lines.remove(line)
        fails = _fails(_with(data, export.WITHHELD, lines))
        # a line left with no hash is no line a scoped bundle writes
        caught = ("import rows: source ios: its " + table, "scope: ")
        assert any(f.startswith(caught) for f in fails), parts


def test_a_model_run_no_audited_row_names_is_noted_with_its_start_time(case, tmp_path):  # noqa: ANN001
    """The default bundle leaves out the assumption filler's calls, so nothing binds when that run
    started. Verify passes an edit of it, and says so (found on the public phones, 2026-12-22)."""
    conn = connect(tmp_path / "copy.db")
    case.backup(conn)
    run = conn.execute("SELECT id FROM pipeline_runs ORDER BY rowid DESC LIMIT 1").fetchone()[0]
    conn.execute(
        "INSERT INTO model_runs (id, pipeline_run_id, purpose, model_name, model_sha256,"
        " prompt_version, params_json, started_at_utc) VALUES"
        " ('mr:assumptions:test', ?, 'assumptions', 'test', 'test', 'test', '{}',"
        " '2026-12-22T09:41:11.939473Z')",
        (run,),
    )
    conn.commit()
    data = _export(conn, tmp_path, "default.zip").read_bytes()
    conn.close()
    name = f"{export.TABLES}model_runs.jsonl"
    text = _files(data)[name]
    assert text.count(b"2026-12-22T09:41") == 1
    edited = _rebuilt(_files(data), name, text.replace(b"2026-12-22T09:41", b"2025-12-22T09:41"))
    for bundle in (data, edited):
        found = verify_data(bundle)
        assert not [f.detail for f in found if f.level == FAIL]
        (note,) = [f.detail for f in found if f.level == NOTE and "mr:assumptions:test" in f.detail]
        assert "start time are not bound" in note
    assert "the start time of a model run no audited row names" in NOT_BOUND


def test_everyone_a_shipped_group_call_names_is_shipped_with_it(case):
    """The report names them beside the call, whose own columns name the first of a side only."""
    conn = sqlite3.connect(":memory:")
    case.backup(conn)
    kept = export.plan(conn, pipeline.view_run(conn), ()).keep
    ids = dict(conn.execute("SELECT id, rowid FROM accounts").fetchall())
    other = next(i for i, r in ids.items() if r not in kept["accounts"])
    calls = [i for i, r in conn.execute("SELECT id, rowid FROM calls") if r in kept["calls"]]
    left_out = [i for i, r in conn.execute("SELECT id, rowid FROM calls") if r not in kept["calls"]]
    for listed, there in ((calls, True), (left_out, False)):
        conn.execute(
            "UPDATE source_coverage SET payload_json = json_set(payload_json, ?, json(?))",
            (
                "$.calls_naming_several_on_a_side",
                json.dumps({i: {"callers": [other], "callees": []} for i in listed}),
            ),
        )
        kept = export.plan(conn, pipeline.view_run(conn), ()).keep
        assert (ids[other] in kept["accounts"]) is there


def test_everyone_a_shipped_record_with_no_side_names_is_shipped_with_it(case):
    """It stores no sender and no receiver, and the report names them beside it."""
    conn = sqlite3.connect(":memory:")
    case.backup(conn)
    kept = export.plan(conn, pipeline.view_run(conn), ()).keep
    ids = dict(conn.execute("SELECT id, rowid FROM accounts").fetchall())
    other = next(i for i, r in ids.items() if r not in kept["accounts"])
    rows = [(t, i, r) for t in ("messages", "calls")
            for i, r in conn.execute(f"SELECT id, rowid FROM {t}")]  # fmt: skip  # noqa: S608
    for there in (True, False):
        for table in ("messages", "calls"):
            some = [i for t, i, r in rows if t == table and (r in kept[table]) is there]
            assert some
            conn.execute(
                "UPDATE source_coverage SET payload_json = json_set(payload_json, ?, json(?))",
                ("$.records_with_sides_written_twice", json.dumps({i: [other] for i in some})),
            )
            now = export.plan(conn, pipeline.view_run(conn), ()).keep
            assert (ids[other] in now["accounts"]) is there
