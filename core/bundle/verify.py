"""Check a reproducibility bundle offline (`mabillon verify-bundle`).

Nothing here touches a case or the network. The bundle's tables are loaded into a database in
memory, built from core/schema.sql, and checked in this order; any failure fails the bundle:

1. Files: every file matches the SHA-256 bundle.json lists, and the files listed are exactly a
   bundle's: nothing added or missing.
2. Versions: the rules and contracts that decided the verdicts are this copy's; otherwise it
   names the Mabillon commit to verify with, since only those rules can reproduce them.
3. Tables: each row has exactly the schema's columns, and every reference resolves.
4. Audit log: the hash chain holds from the first entry and every payload reads, its last hash
   is the one bundle.json names, and every expert evidence decision in the log matches the
   stored review (and the other way round). Nothing after this runs on a log that failed.
5. bundle.json: what it says that follows from the tables (run, models, inputs, contents, the
   timeline settings the log records, log head) is recomputed and must match; METHOD.md must
   be the note it gives.
6. Inputs: each import entry in the log names the file hash stored for that source, and each
   source's rows are the ones its import.rows entry digested (core/ingest/rows_digest.py);
   every stored time is written as Mabillon writes one; with --inputs, files there are hashed
   and compared.
7. Run and rows: the run's row is the one its pipeline.run entry recorded (run_sha256); the
   assumptions, check results, evidence items and AI reviews behind each verdict, the records
   they cite (with the rows shown beside them) and the model runs they name are the ones its
   claim's audit-log entry recorded (pipeline.claim's rows_sha256), and so is each claim's
   progress row (progress_sha256).
8. Labels: each evidence item's id still matches its content and it cites its record's source;
   its label is the model's answer as stored (tables/model_calls.jsonl), exactly or as the
   pipeline rewrites it, and its quote is found word for word in the record. Each AI review
   naming a stored reviewer answer says what that answer said; each expert review is on the
   item, by the expert, at the time its evidence.decide entry names; each claim is the one the
   latest entry recording it logged or what logged claim.status and claim.type changes made of
   it.
9. Model calls: compared with the digests the audit log recorded for them (pipeline.claim's
   and claim_search.round's model_calls; cloud.received's raw_sha256 for the hosted answers
   those digests name).
10. Stipulations and identity links: each is what the logged actions left. The challenge
   step's searches (core/audit/challenge.py), when the run made them: each item one stored is
   a contradicts or complicates item of its claim, and, in a bundle that holds every record,
   each search gives again the records its challenge.query entry recorded, with no model.
   The testability step's tries (core/audit/testability.py), when the run made them: every
   repaired assumption a claim kept was accepted by an expert, every confirm of a failed check
   on one is an expert's, and, in a bundle that holds every record, code's lookups and code's
   checks on each stored answer give again what its testability.repair entry recorded, with no
   model. The claim search's rounds (core/audit/claim_search.py), when the run made them: every
   decision on a part is an expert's, and, in a bundle that holds every record and prompt, each
   search gives again the output its claim_search.round entry recorded, and code's checks on
   each stored reply give the claim_search.answer entry again, with no model.
11. Verdicts: the verdict rules, re-applied to the recorded labels, checks, stipulations and the
   expert decisions as they stood when each verdict was decided (with rules 0.12.0, the parts of
   each claim a re-run logged as claim_search.parts, which a bundle that holds every record gives
   again with no model; with rules 0.4.0, the
   assumptions the testability step proposed and the expert's confirms of their failed checks,
   read as the audit read them), give every verdict exactly
   (verdict, basis, reasons, coverage, citations) at the logged time, and the expert's
   confirmations and overrides in the log replay to the stored outcome. Verdict JSON is stored
   exactly as written, and each pasted exhibit's excerpts and matches are what matching gives
   again. NOT_BOUND lists what no check binds.
12. Report: the report rendered from these tables is byte for byte the report in the bundle.
   A bundle exported with another report version names the commit to verify it with.
"""

from __future__ import annotations

import hashlib
import io
import json
import sqlite3
import zipfile
import zlib
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from core import db, encryption, pipeline
from core.audit import (
    case_events,
    challenge,
    claim_answer,
    claim_search,
    invariants,
    near_miss,
    parts_of_claim,
    quotes,
    rules,
    stance,
    testability,
    zone_hold,
)
from core.audit import review as review_mod
from core.audit._llm_json import BadModelOutput, parse_json_object
from core.audit._local_model import RECEIVED_ACTION
from core.audit.invariants import FORBIDDEN_WORDS
from core.bundle import export, sealed
from core.claims import propose as claims_propose
from core.claims import safe_type
from core.contracts import (
    CONTRACTS_VERSION,
    Claim,
    ClaimPart,
    ClaimStatus,
    ClaimType,
    EvidenceStatus,
    ProvenanceTier,
    SameEvent,
    Stance,
    Stipulation,
    StipulationKind,
    StipulationStatus,
    SupportedBasis,
    Verdict,
    canonical_json,
    evidence_id,
    review_id,
    stipulation_id,
)
from core.db import apply_schema
from core.enrich.records import get_record
from core.hypotheses import explain
from core.identity import aliases, links, phone_users
from core.ingest import forwarded, rows_digest
from core.llm import cloud
from core.report import html as report_html
from core.report.record_names import MISSING_KINDS
from core.restore import match as restore_match
from core.restore import store
from core.review import audit_log

PASS, FAIL, NOTE = "pass", "fail", "note"

# What a bundle holds that no check binds, with the reason. Every other field of every table is
# bound: editing it, even with bundle.json's hashes rewritten, fails a check
# (tests/test_bundle_fields.py edits each one). docs/bundle.md lists these too.
NOT_BOUND: dict[str, str] = {
    "translations": (
        "no released step writes translations (core/audit/translation.py is not wired in); "
        "retrieval reads them, and the evidence it found is bound by each claim's digests"
    ),
    "withheld.jsonl at_utc, actor, action": (
        "a log entry a scoped bundle left out is kept in the hash chain by its hashes; its "
        "payload is not in the bundle, so its time, actor and action are as the export listed "
        "them (verify reports the bundle as partly verified)"
    ),
    "withheld.jsonl why": (
        "which left-out part an evidence item belongs to (dismissed, irrelevant, history) is "
        "checked only to name a part the bundle left out: the item itself is not in the bundle"
    ),
    "withheld.jsonl of, before, name, after": (
        "a name or quote of a record a scoped bundle left out, which holds a word Mabillon never "
        "prints: the report lists it under the check's line that names it, and the record is not "
        "in the bundle to compare it with"
    ),
    "a government document read before documents were logged": (
        "a source that holds only a document and its paragraphs, with no import in the log, "
        "comes from a case made before the reader logged its import; its paragraphs are bound "
        "only where a claim cites them (verify notes the source)"
    ),
    "the start time of a model run no audited row names": (
        "for example the run that filled the assumptions, in a bundle that leaves out its model "
        "calls (the default does); with the calls in the bundle, their log entries bind it. No "
        "verdict reads it (verify names the run)"
    ),
}


@dataclass(frozen=True)
class Finding:
    level: str  # pass, fail or note
    check: str
    detail: str


class _Out:
    def __init__(self) -> None:
        self.items: list[Finding] = []

    def add(self, level: str, check: str, detail: str) -> None:
        self.items.append(Finding(level, check, detail))

    def failed(self, check: str | None = None) -> bool:
        return any(f.level == FAIL and (check is None or f.check == check) for f in self.items)


def failed(findings: list[Finding]) -> bool:
    return any(f.level == FAIL for f in findings)


def outcome(findings: list[Finding]) -> tuple[int, str]:
    """(exit code, one line): 0 only when every check ran and passed; 2 when nothing failed but
    something could not be checked (each NOTE says what and why); 1 when anything failed."""
    fails = sum(f.level == FAIL for f in findings)
    gaps = sum(f.level == NOTE for f in findings)
    if fails:
        return 1, f"bundle FAILED: {fails} problems (and {gaps} things not verified)"
    if gaps:
        return 2, (
            f"bundle partly verified: nothing failed, but {gaps} things were not verified (the "
            "NOT VERIFIED lines say what and why)"
        )
    return 0, "bundle verified: every check ran and passed"


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _dt(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def verify_bundle(
    path: Path, inputs_dir: Path | None = None, passphrase: str | None = None
) -> list[Finding]:
    """Every check's findings. An encrypted bundle (core/bundle/sealed.py) needs `passphrase`."""
    try:
        size = Path(path).stat().st_size
        if size > MAX_BUNDLE_BYTES:
            return [
                Finding(
                    FAIL,
                    "files",
                    f"the bundle is {size:,} bytes, more than the {MAX_BUNDLE_BYTES:,} a verify "
                    "reads",
                )
            ]
        data = Path(path).read_bytes()
    except OSError as e:
        return [Finding(FAIL, "files", f"the bundle cannot be read ({e})")]
    return verify_data(data, inputs_dir, passphrase)


def verify_data(
    data: bytes, inputs_dir: Path | None = None, passphrase: str | None = None
) -> list[Finding]:
    """verify_bundle() on a bundle's bytes (the export checks its own this way)."""
    out = _Out()
    try:
        if sealed.is_sealed(data):
            if not passphrase:
                out.add(FAIL, "files", "the bundle is encrypted; give its passphrase")
                return out.items
            data = sealed.open_sealed(data, passphrase)
            out.add(PASS, "files", "the encrypted bundle opened with its passphrase, unaltered")
        zf = zipfile.ZipFile(io.BytesIO(data))
    except (OSError, zipfile.BadZipFile, encryption.EncryptionError, encryption.WrongSecret) as e:
        out.add(FAIL, "files", f"the bundle cannot be read ({e})")
        return out.items
    with zf:
        try:
            manifest = _files(zf, out)
        except (zipfile.BadZipFile, OSError, EOFError, zlib.error) as e:
            out.add(FAIL, "files", f"a file in the bundle cannot be read ({e})")
            return out.items
        if manifest is None or out.failed():
            return out.items
        if not _versions(manifest, out):
            return out.items
        conn = _tables(zf, manifest, out)
        if conn is None:
            return out.items
        withheld = _withheld(conn, zf, manifest, out)
        if withheld is None:
            conn.close()
            return out.items
        try:
            _checks(conn, zf, manifest, out, inputs_dir, withheld)
        except Exception as e:  # noqa: BLE001 - a malformed row is a failure, never a crash
            out.add(
                FAIL, "tables", f"the bundle's rows cannot be checked ({type(e).__name__}: {e})"
            )
        finally:
            conn.close()
    return out.items


def _checks(
    conn: sqlite3.Connection,
    zf: zipfile.ZipFile,
    manifest: dict[str, Any],
    out: _Out,
    inputs_dir: Path | None,
    withheld: list[dict[str, Any]],
) -> None:
    """Checks 4 to 12, in order."""
    # Every later check reads the log, so nothing runs on a log that failed.
    if not _audit_log(conn, manifest, out, withheld):
        return
    run = _run(conn, manifest, out)
    if run is None:
        return
    known = export.withheld_known(withheld)
    _manifest(conn, zf, manifest, run, out, withheld)
    _inputs(conn, out, inputs_dir)
    _import_rows(conn, out, withheld)
    _times(conn, out)
    _progress(conn, manifest, run, out)
    _rows(conn, run, out, known)
    _labels(conn, run, out, known)
    _ai_reviews(conn, out)
    _expert_reviews(conn, out)
    _claims(conn, run, out)
    _calls(conn, out, known)
    _stipulations(conn, out)
    _identity(conn, out)
    _aliases(conn, out)
    _events(conn, out)
    _challenge(conn, run, manifest, out)
    _testability(conn, run, manifest, out)
    _claim_search(conn, run, manifest, out)
    _verdicts(conn, run, manifest, out)
    _verdict_json(conn, out)
    _exhibits(conn, manifest, out, withheld)
    _report(conn, zf, manifest, out, withheld)


# ---------------------------------------------------------------- 1. files


MAX_UNPACKED = 4 << 30  # 4 GiB: far above a case's tables, far below a zip bomb's
MAX_BUNDLE_BYTES = MAX_UNPACKED  # the file itself, read before anything is unpacked


def _entry_sha256(zf: zipfile.ZipFile, name: str) -> str:
    h = hashlib.sha256()
    with zf.open(name) as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _files(zf: zipfile.ZipFile, out: _Out) -> dict[str, Any] | None:
    names = zf.namelist()
    if len(names) != len(set(names)):
        out.add(FAIL, "files", "the zip holds the same file name twice")
        return None
    if export.MANIFEST not in names:
        out.add(FAIL, "files", f"no {export.MANIFEST}: this is not a Mabillon bundle")
        return None
    unpacked = sum(i.file_size for i in zf.infolist())
    if unpacked > MAX_UNPACKED:
        # Sizes are as the zip declares them; reading stops there, so this bounds memory.
        out.add(
            FAIL,
            "files",
            f"the bundle would unpack to {unpacked:,} bytes, more than the {MAX_UNPACKED:,} a "
            "verify reads; nothing was unpacked",
        )
        return None
    try:
        manifest = json.loads(zf.read(export.MANIFEST).decode("utf-8"))
        listed: dict[str, dict[str, Any]] = manifest["files"]
        if not isinstance(listed, dict) or not all(
            isinstance(m, dict) and isinstance(m.get("sha256"), str) for m in listed.values()
        ):
            raise TypeError("its files list is not a map of names to SHA-256 hashes")
    except (ValueError, KeyError, TypeError, UnicodeDecodeError) as e:
        out.add(FAIL, "files", f"{export.MANIFEST} cannot be read ({e})")
        return None
    if manifest.get("format") != export.FORMAT:
        out.add(FAIL, "files", f"{export.MANIFEST} is not a {export.FORMAT}")
        return None
    major = str(manifest.get("bundle_version", "")).split(".")[0]
    if major != export.BUNDLE_VERSION.split(".")[0]:
        out.add(
            FAIL,
            "files",
            f"bundle format {manifest.get('bundle_version')} is not one this "
            f"Mabillon reads ({export.BUNDLE_VERSION})",
        )
        return None
    expected = {export.METHOD, export.REPORT, export.WITHHELD} | {
        f"{export.TABLES}{t}.jsonl" for t, _cols in export.schema_tables()
    }
    for name in sorted(expected - set(listed)):
        out.add(FAIL, "files", f"{name} is not listed in {export.MANIFEST}")
    for name in sorted(set(listed) - expected):
        out.add(FAIL, "files", f"{name} is listed but is not part of a Mabillon bundle")
    for name in names:
        if name != export.MANIFEST and name not in listed:
            out.add(FAIL, "files", f"{name} is in the zip but not listed in {export.MANIFEST}")
    for name, meta in sorted(listed.items()):
        if name not in names:
            out.add(FAIL, "files", f"{name} is listed but missing from the zip")
        elif _entry_sha256(zf, name) != meta.get("sha256"):
            out.add(FAIL, "files", f"{name} does not match its SHA-256 in {export.MANIFEST}")
    if not out.failed("files"):
        out.add(PASS, "files", f"{len(listed)} files match their SHA-256")
    return manifest


# ---------------------------------------------------------------- 2. versions


def _versions(manifest: dict[str, Any], out: _Out) -> bool:
    run = manifest.get("run") or {}
    commit = ((run.get("build") or {}).get("commit")) or "the one in bundle.json"
    ok = True
    if run.get("rule_version") != rules.RULE_VERSION:
        out.add(
            FAIL,
            "versions",
            f"the verdicts were decided under rules "
            f"{run.get('rule_version')}; this Mabillon has rules {rules.RULE_VERSION}. Verify "
            f"with Mabillon at commit {commit}.",
        )
        ok = False
    if run.get("contracts_version") != CONTRACTS_VERSION:
        out.add(
            FAIL,
            "versions",
            f"the case was made under contracts "
            f"{run.get('contracts_version')}; this Mabillon has {CONTRACTS_VERSION}. Verify "
            f"with Mabillon at commit {commit}.",
        )
        ok = False
    if ok:
        out.add(
            PASS,
            "versions",
            f"rules {rules.RULE_VERSION} and contracts {CONTRACTS_VERSION}, "
            "as recorded for the audit",
        )
    return ok


# ---------------------------------------------------------------- 3. tables


def _tables(zf: zipfile.ZipFile, manifest: dict[str, Any], out: _Out) -> sqlite3.Connection | None:
    conn = sqlite3.connect(":memory:")
    apply_schema(conn)
    conn.execute("PRAGMA foreign_keys = OFF")  # rows load table by table; checked after
    try:
        for table, cols in export.schema_tables():
            name = f"{export.TABLES}{table}.jsonl"
            if name not in manifest["files"]:
                out.add(FAIL, "tables", f"{name} is missing")
                continue
            rows = []
            for n, line in enumerate(export.jsonl_lines(zf.read(name).decode("utf-8")), 1):
                row = json.loads(line)
                if not isinstance(row, dict) or sorted(row) != sorted(cols):
                    out.add(FAIL, "tables", f"{name} line {n} does not have the schema's columns")
                    break
                rows.append(tuple(row[c] for c in cols))
            conn.executemany(
                f"INSERT INTO {table} ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})",  # noqa: S608
                rows,
            )
    except (ValueError, UnicodeDecodeError, zipfile.BadZipFile, zlib.error, *db.DatabaseError) as e:
        out.add(FAIL, "tables", f"the tables cannot be loaded ({e})")
    if not out.failed("tables"):
        broken = conn.execute("PRAGMA foreign_key_check").fetchall()
        if broken:
            t, rowid, parent, _ = broken[0]
            out.add(
                FAIL,
                "tables",
                f"{len(broken)} rows refer to missing rows (first: {t} row {rowid} -> {parent})",
            )
    if out.failed("tables"):
        conn.close()
        return None
    conn.execute("PRAGMA foreign_keys = ON")
    out.add(PASS, "tables", "every row has the schema's columns and every reference resolves")
    return conn


# ---------------------------------------------------------------- scope


_HEX = frozenset("0123456789abcdef")


def _hash(value: Any) -> bool:
    return isinstance(value, str) and len(value) == 64 and set(value) <= _HEX


def _withheld_line(w: Any) -> bool:
    if not isinstance(w, dict):
        return False
    if w.get("kind") in ("evidence", "model_call"):
        return isinstance(w.get("id"), str) and _hash(w.get("sha256"))
    if w.get("kind") == "rows":  # an import's rows left out, by hash (import.rows)
        hashes = w.get("sha256")
        return (
            isinstance(w.get("source_id"), str)
            and w.get("table") in rows_digest.TABLES
            and isinstance(hashes, list)
            and bool(hashes)
            and all(_hash(h) for h in hashes)
        )
    if w.get("kind") == "name":  # what the report calls "[account name 1]" (record_names.py)
        given = [w.get(k) for k in ("of", "before", "name", "after")]
        return (
            all(isinstance(x, str) for x in given)
            and w["of"] in MISSING_KINDS
            and bool(FORBIDDEN_WORDS.search(w["name"]))
        )
    if w.get("kind") == "audit_log":
        return (
            isinstance(w.get("seq"), int)
            and not isinstance(w.get("seq"), bool)
            and all(isinstance(w.get(k), str) for k in ("at_utc", "actor", "action"))
            and _hash(w.get("hash"))
            and (w.get("prev_hash") == "" or _hash(w.get("prev_hash")))
        )
    return False


def _other_format(manifest: dict[str, Any]) -> str:
    """Which Mabillon reads a bundle of another format, for a part this one does not know; empty
    for a bundle of this format."""
    made = manifest.get("bundle_version")
    if made == export.BUNDLE_VERSION:
        return ""
    build = (manifest.get("exported_with") or {}).get("build")
    commit = build.get("commit") if isinstance(build, dict) else None
    return (
        f" this Mabillon knows: the bundle is of format {made}, and this Mabillon writes "
        f"{export.BUNDLE_VERSION}. Verify with Mabillon at commit "
        f"{commit or 'the one in bundle.json'}."
    )


def _withheld(
    conn: sqlite3.Connection, zf: zipfile.ZipFile, manifest: dict[str, Any], out: _Out
) -> list[dict[str, Any]] | None:
    """withheld.jsonl: what a scoped bundle left out that the audit log names. A full bundle's
    is empty; a scoped one's names nothing the bundle also holds."""
    try:
        lines = [
            json.loads(x) for x in export.jsonl_lines(zf.read(export.WITHHELD).decode("utf-8"))
        ]
    except (ValueError, UnicodeDecodeError) as e:
        out.add(FAIL, "scope", f"{export.WITHHELD} cannot be read ({e})")
        return None
    bad = next((n for n, w in enumerate(lines, 1) if not _withheld_line(w)), None)
    if bad is not None:
        out.add(
            FAIL,
            "scope",
            f"{export.WITHHELD} line {bad} is not a withheld item or entry"
            + _other_format(manifest),
        )
        return None
    scope = manifest.get("scope")
    if scope == export.FULL:
        if lines:
            out.add(FAIL, "scope", f"a full bundle's {export.WITHHELD} lists something left out")
            return None
        out.add(PASS, "scope", "the whole case: nothing is left out")
        return lines
    if (
        not isinstance(scope, dict)
        or not isinstance(scope.get("included"), list)
        or not set(scope["included"]) <= set(export.PARTS)
        or not isinstance(scope.get("left_out"), dict)
        or not all(
            isinstance(n, int) and not isinstance(n, bool) and n > 0
            for n in scope["left_out"].values()
        )
    ):
        out.add(FAIL, "scope", "bundle.json's scope is neither full nor a scope Mabillon writes")
        return None
    keys = [
        (w["kind"], w.get("id", w.get("seq")), w.get("source_id"), w.get("table"))
        if w["kind"] != "name"
        else (w["kind"], w["of"], w["before"], w["name"], w["after"])  # a name or quoted words
        for w in lines
    ]
    if len(keys) != len(set(keys)):
        out.add(FAIL, "scope", f"{export.WITHHELD} lists the same item twice")
        return None
    for kind, table, col in (
        ("evidence", "evidence_items", "id"),
        ("model_call", "model_calls", "id"),
        ("audit_log", "audit_log", "seq"),
    ):
        for w in lines:
            key = w.get("id", w.get("seq"))
            if (
                w["kind"] == kind
                and conn.execute(
                    f"SELECT 1 FROM {table} WHERE {col} = ?",  # noqa: S608
                    (key,),
                ).fetchone()
            ):
                out.add(FAIL, "scope", f"{kind} {key} is both left out and in the bundle")
                return None
    left = [p for p in export.PARTS if p not in scope["included"]]
    # Only the records part leaves an import's rows out, and only record rows: a rows line for
    # a phone, the document or a record table while records are included hides an edit.
    if any(
        w["kind"] == "rows" and ("records" not in left or w["table"] not in export.WITHHELD_ROWS)
        for w in lines
    ):
        out.add(FAIL, "scope", f"{export.WITHHELD} leaves out rows this scope ships whole")
        return None
    # An item's reason names a part the bundle left out. Which of those parts cannot be
    # checked from the bundle (the item is not in it): NOT_BOUND lists it.
    why_ok = {p for p in ("dismissed", "irrelevant", "history") if p in left}
    if any(w["kind"] == "evidence" and w.get("why") not in why_ok for w in lines):
        out.add(FAIL, "scope", f"{export.WITHHELD} gives a reason that is not a part left out")
        return None
    n = {k: sum(w["kind"] == k for w in lines) for k in ("evidence", "model_call")}
    out.add(
        NOTE,
        "scope",
        "a scoped bundle: it holds what the verdicts rest on and leaves out "
        + ", ".join(left)
        + f" ({', '.join(f'{t} {c}' for t, c in sorted(scope['left_out'].items()))} rows, as "
        f"the export counted them). {n['evidence']} evidence items and {n['model_call']} model "
        "calls left out are checked only by the hashes the audit log's digests bind; what they "
        "say is not verified",
    )
    return lines


# ---------------------------------------------------------------- 4. audit log


def _log(conn: sqlite3.Connection) -> list[tuple[int, str, str, str, dict[str, Any]]]:
    """The audit log's entries; read only after _audit_log passed (every payload parses)."""
    return [
        (seq, at, actor, action, json.loads(p))
        for seq, at, actor, action, p in conn.execute(
            "SELECT seq, at_utc, actor, action, payload_json FROM audit_log ORDER BY seq"
        )
    ]


def _audit_log(
    conn: sqlite3.Connection, manifest: dict[str, Any], out: _Out, withheld: list[dict[str, Any]]
) -> bool:
    stubs = export.withheld_log(withheld)
    brk = audit_log.first_break(conn, stubs)
    if brk is not None:
        out.add(FAIL, "audit log", f"the hash chain is broken at entry {brk}")
        return False
    for seq, payload in conn.execute("SELECT seq, payload_json FROM audit_log ORDER BY seq"):
        try:
            if not isinstance(json.loads(payload), dict):
                raise ValueError("not a JSON object")
        except ValueError as e:
            out.add(FAIL, "audit log", f"entry {seq}'s payload cannot be read ({e})")
            return False
    heads = conn.execute("SELECT seq, hash FROM audit_log ORDER BY seq DESC LIMIT 1").fetchall()
    seq, h = max(heads + [(s, w["hash"]) for s, w in stubs.items()], default=(0, ""))
    want = manifest.get("audit_log") or {}
    if not isinstance(want, dict) or h != want.get("last_hash") or seq != want.get("last_seq"):
        out.add(
            FAIL,
            "audit log",
            f"the log ends at entry {seq} ({h[:12]}...), not at the entry bundle.json names",
        )
        return False
    problem = audit_log.decision_problem(conn)
    if problem is not None:
        out.add(FAIL, "audit log", problem[1])
        return False
    out.add(PASS, "audit log", f"hash chain holds over {seq} entries; last hash {h}")
    if stubs:
        actions = defaultdict(int)
        for w in stubs.values():
            actions[w["action"]] += 1
        out.add(
            NOTE,
            "audit log",
            f"{len(stubs)} entries are left out by the bundle's scope ("
            + ", ".join(f"{a} {n}" for a, n in sorted(actions.items()))
            + "): the chain holds through their hashes, but what they say, and their time, "
            "actor and action, are not verified",
        )
    return True


# ---------------------------------------------------------------- bundle.json and METHOD.md


def _manifest(
    conn: sqlite3.Connection,
    zf: zipfile.ZipFile,
    manifest: dict[str, Any],
    run: dict[str, Any],
    out: _Out,
    withheld: list[dict[str, Any]],
) -> None:
    """Everything bundle.json says that follows from the tables (contents, run, inputs, models,
    audit-log head) is recomputed and must match exactly; METHOD.md must be the note
    bundle.json gives. The export's time and exporter are as the exporter wrote them: the
    case's own log records the export (bundle.export) with the bundle's SHA-256."""
    try:
        facts = export.derived(conn, run, withheld)
    except (ValueError, KeyError, TypeError, IndexError) as e:
        out.add(FAIL, "bundle.json", f"what it lists cannot be recomputed from the tables ({e})")
        return
    listed_inputs = [
        {k: v for k, v in i.items() if k != "case_copy_matches_at_export"}
        for i in manifest.get("inputs") or []
        if isinstance(i, dict)
    ]
    bad = [
        key
        for key, want in facts.items()
        if (listed_inputs if key == "inputs" else manifest.get(key)) != want
    ]
    for key in bad:
        out.add(FAIL, "bundle.json", f"its {key} are not what the tables give")
    try:
        note = export.method_note(manifest)
    except (KeyError, TypeError, AttributeError) as e:
        out.add(FAIL, "bundle.json", f"it cannot be read as a method note's source ({e})")
        return
    if note.encode("utf-8") != zf.read(export.METHOD):
        if manifest.get("bundle_version") != export.BUNDLE_VERSION:
            commit = ((manifest.get("exported_with") or {}).get("build") or {}).get("commit")
            out.add(
                FAIL,
                "bundle.json",
                f"{export.METHOD} was written by bundle format {manifest.get('bundle_version')}; "
                f"this Mabillon writes {export.BUNDLE_VERSION}. Verify with Mabillon at commit "
                f"{commit or 'the one in bundle.json'}.",
            )
        else:
            out.add(FAIL, "bundle.json", f"{export.METHOD} is not the note bundle.json gives")
        bad.append(export.METHOD)
    if not bad:
        out.add(
            PASS,
            "bundle.json",
            f"its run, models, inputs, contents and log head match the tables, and "
            f"{export.METHOD} is the note they give",
        )


# ---------------------------------------------------------------- 5. inputs


def _inputs(conn: sqlite3.Connection, out: _Out, inputs_dir: Path | None) -> None:
    stored = dict(conn.execute("SELECT id, sha256 FROM sources"))
    logged: dict[str, str] = {}
    payloads: dict[str, dict[str, Any]] = {}
    for _seq, _at, _actor, action, p in _log(conn):
        sid = p.get("source_id")
        if not isinstance(sid, str):
            continue
        if action == "import":  # the importer's own entry, with the coverage record
            logged[sid] = str(p.get("sha256"))
            payloads[sid] = p
        elif action == "case.import" and isinstance(p.get("sha256"), str):
            # The screen's import (any kind, the government document included) logs its hash.
            logged.setdefault(sid, p["sha256"])
        elif action == "case.remove_file":  # taken back out before the first audit
            logged.pop(sid, None)
            payloads.pop(sid, None)
    bad = False
    for sid, sha in sorted(stored.items()):
        if sid in logged and logged[sid] != sha:
            out.add(
                FAIL,
                "inputs",
                f"source {sid}: its stored hash differs from the one logged when it was imported",
            )
            bad = True
    for sid, payload in sorted(payloads.items()):
        row = conn.execute(
            "SELECT s.file_name, s.fidelity, c.payload_json FROM sources s"
            " LEFT JOIN source_coverage c ON c.source_id = s.id WHERE s.id = ?",
            (sid,),
        ).fetchone()
        if row is None:
            continue
        name, fidelity, coverage = row
        if (
            payload.get("file_name", name) != name
            or payload.get("fidelity", fidelity) != fidelity
            or coverage is None
            or json.loads(coverage) != payload
        ):
            out.add(
                FAIL,
                "inputs",
                f"source {sid}: its name, fidelity or coverage record is not the one its import "
                "logged",
            )
            bad = True
    for sid in sorted(set(logged) - set(stored)):
        out.add(FAIL, "inputs", f"source {sid}: its import is logged, but it is missing")
        bad = True
    unlogged = sorted(set(stored) - set(logged))
    if not bad:
        n = len(set(stored) & set(logged))
        out.add(PASS, "inputs", f"{n} input hash{'' if n == 1 else 'es'} match the import log")
    matched: set[str] = set()
    if inputs_dir is None:
        out.add(NOTE, "inputs", "original files not checked (pass --inputs <folder>)")
    elif not Path(inputs_dir).is_dir():
        out.add(FAIL, "inputs", f"{inputs_dir} is not a folder, so no original file was checked")
    else:
        found: dict[str, str] = {}
        for f in sorted(Path(inputs_dir).rglob("*")):
            if f.is_file():
                found[export._file_sha256(f)] = f.name
        for sid, sha in sorted(stored.items()):
            name = conn.execute("SELECT file_name FROM sources WHERE id = ?", (sid,)).fetchone()[0]
            if sha in found:
                matched.add(sid)
                out.add(PASS, "inputs", f"{name}: the original file matches its recorded SHA-256")
            elif any(n == name for n in found.values()):
                out.add(
                    FAIL,
                    "inputs",
                    f"{name}: a file of that name is there, but its SHA-256 "
                    "differs from the one recorded on import",
                )
            else:
                out.add(NOTE, "inputs", f"{name}: not among the files given")
    # A source with no import entry (a case made before imports were logged) is only a note,
    # and none is needed once its original file matched.
    unchecked = [sid for sid in unlogged if sid not in matched]
    if unchecked:
        out.add(
            NOTE,
            "inputs",
            "no import entry in the log for "
            + ", ".join(unchecked)
            + "; compare its hash with the original file (pass --inputs <folder>)",
        )


_DOCUMENT_TABLES = frozenset({"sources", "govdocs", "govdoc_paragraphs"})


def _import_rows(conn: sqlite3.Connection, out: _Out, withheld: list[dict[str, Any]]) -> None:
    """Each source's rows (its own row, devices, accounts, threads, messages and recipients,
    attachments, calls, contacts, locations, the document and its paragraphs) are the ones its
    import logged a digest of (import.rows, core/ingest/rows_digest.py), recomputed from the
    rows the bundle holds and the hashes withheld.jsonl lists for those a scope left out. A
    source imported before the digest is noted, and so is a table or column added since."""
    logged = rows_digest.logged([(act, p) for _s, _a, _c, act, p in _log(conn)])
    left: dict[tuple[str, str], list[str]] = {
        (w["source_id"], w["table"]): w["sha256"] for w in withheld if w["kind"] == "rows"
    }
    stored = [sid for (sid,) in conn.execute("SELECT id FROM sources ORDER BY rowid")]
    bad = checked = 0
    unlisted: set[str] = set()
    for sid in stored:
        if sid not in logged:  # imported before import digests: noted below
            continue
        tables = logged[sid].get("tables")
        if not isinstance(tables, dict):
            out.add(FAIL, "import rows", f"source {sid}: its import digest is malformed")
            bad += 1
            continue
        for table in rows_digest.TABLES:
            have = {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}
            want = tables.get(table)
            if want is None:  # a table added to the digest after this import
                unlisted.add(table)
                continue
            cols = want.get("columns") if isinstance(want, dict) else None
            if not isinstance(cols, list) or not set(cols) <= have:
                out.add(FAIL, "import rows", f"source {sid}: its {table} digest is malformed")
                bad += 1
                continue
            unlisted |= {f"{table}.{c}" for c in have - set(cols)}
            hashes = [
                *rows_digest.row_hashes(conn, table, sid, cols).values(),
                *left.get((sid, table), []),
            ]
            if len(hashes) != want.get("rows") or rows_digest.combine(hashes) != want.get("sha256"):
                out.add(
                    FAIL,
                    "import rows",
                    f"source {sid}: its {table} rows are not the ones its import logged "
                    f"({len(hashes)} rows held or listed, {want.get('rows')} logged)",
                )
                bad += 1
            else:
                checked += 1
    for sid in sorted(set(logged) - set(stored)):
        out.add(FAIL, "import rows", f"source {sid}: its rows are logged, but it is missing")
        bad += 1
    for sid, table in sorted(set(left) - {(s, t) for s in logged for t in rows_digest.TABLES}):
        out.add(
            FAIL,
            "import rows",
            f"{export.WITHHELD} lists {table} rows of source {sid}, which no import digest names",
        )
        bad += 1
    # A source with no digest was imported before this release, so its import is logged
    # ("import", or the screen's "case.import"). One with neither is made up after the fact,
    # unless it is a government document read before documents were logged: a source holding
    # nothing but its document and paragraphs (Grok on #299, rounds 1 and 2).
    imported: set[str] = set()
    for _s, _a, _c, act, p in _log(conn):
        sid = p.get("source_id")
        if act in ("import", "case.import") and isinstance(sid, str):
            imported.add(sid)
        elif act == "case.remove_file" and isinstance(sid, str):
            imported.discard(sid)
    documents = {
        sid
        for (sid,) in conn.execute("SELECT DISTINCT source_id FROM govdocs")
        if not any(
            rows_digest.has_rows(conn, table, sid)
            for table in rows_digest.TABLES
            if table not in _DOCUMENT_TABLES
        )
    }
    for sid in stored:
        if sid not in logged and sid not in imported and sid not in documents:
            out.add(FAIL, "import rows", f"source {sid}: no import of it is in the log")
            bad += 1
    unbound = [sid for sid in stored if sid not in logged and (sid in imported or sid in documents)]
    if unbound:
        out.add(
            NOTE,
            "import rows",
            f"{len(unbound)} sources were imported before import row digests ("
            + ", ".join(unbound[:5])
            + (" ..." if len(unbound) > 5 else "")
            + "), so their devices, records and paragraphs are bound only where a verdict "
            "cites them",
        )
    if unlisted:
        out.add(
            NOTE,
            "import rows",
            "tables or columns added after the import are not bound: "
            + ", ".join(sorted(unlisted)),
        )
    if not bad and checked:
        out.add(PASS, "import rows", f"{checked} source tables are the rows their import logged")


_TIME_COLUMNS_SQL = (
    "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
)


def _times(conn: sqlite3.Connection, out: _Out) -> None:
    """Every stored UTC time is written exactly as Mabillon writes one (core/pipeline.py iso):
    a check that compares parsed times would otherwise let its text change (Python reads any
    character between the date and the time)."""
    bad = 0
    for (table,) in conn.execute(_TIME_COLUMNS_SQL).fetchall():
        cols = [r[1] for r in conn.execute(f"PRAGMA table_info({table})") if r[1].endswith("_utc")]
        for col in cols:
            for (v,) in conn.execute(f"SELECT {col} FROM {table} WHERE {col} IS NOT NULL"):  # noqa: S608
                try:
                    ok = isinstance(v, str) and pipeline.iso(_dt(v)) == v
                except ValueError:
                    ok = False
                if not ok:
                    out.add(
                        FAIL,
                        "times",
                        f"{table}.{col}: {str(v)[:40]!r} is not a time Mabillon writes",
                    )
                    bad += 1
                    break
    if not bad:
        out.add(PASS, "times", "every stored time is written as Mabillon writes it")


def _progress(
    conn: sqlite3.Connection, manifest: dict[str, Any], run: dict[str, Any], out: _Out
) -> None:
    """Each claim's run_claims row (state, counts, new model calls, start and finish) is the one
    its pipeline.claim entry recorded (progress_sha256)."""
    want = {
        (p.get("run_id"), p.get("claim_id")): p["progress_sha256"]
        for _s, _a, _c, act, p in _log(conn)
        if act == pipeline.CLAIM_ACTION and isinstance(p.get("progress_sha256"), str)
    }
    rows = conn.execute(
        "SELECT pipeline_run_id, claim_id FROM run_claims ORDER BY rowid"
    ).fetchall()
    bad = unbound = 0
    for run_id, claim_id in rows:
        sha = want.get((run_id, claim_id))
        if sha is None:
            unbound += 1
        elif pipeline.progress_digest(conn, run_id, claim_id) != sha:
            out.add(
                FAIL,
                "progress",
                f"{claim_id} in {run_id}: its counts or times are not the ones its audit-log "
                "entry recorded",
            )
            bad += 1
    # A bundle without `history` leaves earlier audits' progress rows out; the exported
    # audit's (and the one a verdict re-run took its evidence from) must all be there.
    scope = manifest.get("scope")
    history = not isinstance(scope, dict) or "history" in (scope.get("included") or [])
    runs = {run["run_id"], run.get("evidence_from_run", run["run_id"])}
    missing = {k for k in set(want) - {tuple(r) for r in rows} if history or k[0] in runs}
    for run_id, claim_id in sorted(missing):
        out.add(
            FAIL, "progress", f"{claim_id} in {run_id}: logged, but its progress row is missing"
        )
        bad += 1
    if unbound:
        out.add(
            NOTE,
            "progress",
            f"{unbound} claim progress rows (times, counts) have no logged digest: an audit "
            "before this release, or a claim that failed",
        )
    if not bad and len(rows) > unbound:
        out.add(PASS, "progress", f"{len(rows) - unbound} claim progress rows match the log")


# ---------------------------------------------------------------- the run


def _run(conn: sqlite3.Connection, manifest: dict[str, Any], out: _Out) -> dict[str, Any] | None:
    try:
        run, last = pipeline.view_run(conn), pipeline.last_run(conn)
    except Exception as e:  # noqa: BLE001 - an unreadable manifest is a failure, not a crash
        out.add(FAIL, "run", f"the audit run cannot be read ({e})")
        return None
    want = (manifest.get("run") or {}).get("run_id")
    if (
        run is None
        or last is None
        or run.get("partial")
        or run["run_id"] != want
        or pipeline.latest_attempt(conn) is not None
    ):
        out.add(FAIL, "run", f"the bundle's latest completed audit is not {want}")
        return None
    if run.get("fake"):
        out.add(NOTE, "run", "a test run with stand-in components: nothing in it is a finding")
    _run_rows(conn, run, out)
    return run


def _run_rows(conn: sqlite3.Connection, run: dict[str, Any], out: _Out) -> None:
    """The run's pipeline_runs row (start, versions, configuration with build, cloud decision
    and quote check) is the one its pipeline.run entry recorded (run_sha256), completed at the
    time the entry names; and so is the row of the audit a verdict re-run took its evidence
    from."""
    entries = {
        p.get("run_id"): p for _s, _a, _c, act, p in _log(conn) if act == pipeline.RUN_ACTION
    }
    unbound = 0
    for run_id in dict.fromkeys((run["run_id"], run.get("evidence_from_run", run["run_id"]))):
        entry = entries.get(run_id) or {}
        want = entry.get("run_sha256")
        if not isinstance(want, str):
            unbound += 1
            continue
        row = conn.execute(
            "SELECT status, finished_at_utc, note FROM pipeline_runs WHERE id = ?", (run_id,)
        ).fetchone()
        if (
            pipeline.run_digest(conn, run_id) != want
            or row is None
            or row[0] != "completed"
            or row[1] != entry.get("finished_at_utc")
            or row[2] is not None
        ):
            out.add(
                FAIL,
                "run",
                f"{run_id}: its versions, settings or times are not the ones its audit-log "
                "entry recorded",
            )
    if unbound:
        out.add(
            NOTE,
            "run",
            f"{unbound} audit runs predate run digests, so their versions and settings are "
            "not bound to the log",
        )
    elif not out.failed("run"):
        out.add(PASS, "run", "the audit's versions and settings are the ones its log recorded")


# ---------------------------------------------------------------- 6. labels


def _rows(conn: sqlite3.Connection, run: dict[str, Any], out: _Out, known: dict[str, str]) -> None:
    """The rows each verdict rests on (assumptions, check results, evidence items with their
    source and rationale, AI reviews) are the ones its claim's audit-log entry recorded a
    digest of (core/pipeline.py rows_digest)."""
    changed, unbound = export.changed_rows(conn, run, known)
    missing = sorted(set(run["manifest"]) - set(export.claim_entries(conn, run)))
    for claim_id in changed:
        out.add(
            FAIL,
            "rows",
            f"{claim_id}: an assumption, check result, evidence item or AI review was "
            "changed after the claim's audit-log entry recorded it",
        )
    for claim_id in missing:
        out.add(FAIL, "rows", f"{claim_id}: no audit-log entry records the claim's rows")
    if unbound:
        out.add(
            NOTE,
            "rows",
            f"{unbound} claim entries predate row digests, so their assumptions, checks, "
            "evidence and AI reviews are not bound to the log",
        )
    if not changed and not missing:
        out.add(
            PASS,
            "rows",
            f"the rows behind {len(run['manifest']) - unbound} verdicts are the ones their "
            "audit-log entries recorded, with the records they cite and the model runs they name",
        )
    entries = {
        c: e
        for c, e in export.claim_entries(conn, run).items()
        if isinstance(e.get("rows_sha256"), str)
    }
    ev = [e for c in entries for e in run["manifest"][c]["evidence"]]
    # every logged call, also the claim search's and an earlier or stopped audit's: its entry's
    # digest covers the model run it names, and _calls fails one that changed
    calls = [
        cid
        for _seq, _at, _actor, act, p in _log(conn)
        if act in (pipeline.CLAIM_ACTION, claim_search.ROUND_ACTION)
        for cid in export.entry_calls(p)
    ]
    covered: set[str] = set()
    for sql, ids in (
        ("SELECT model_run_id FROM evidence_items WHERE id = ?", ev),
        ("SELECT model_run_id FROM evidence_reviews WHERE evidence_id = ?", ev),
        ("SELECT model_run_id FROM model_calls WHERE id = ?", calls),
        ("SELECT model_run_id FROM claims WHERE id = ?", list(entries)),
    ):
        for i in ids:
            covered.update(str(m) for (m,) in conn.execute(sql, (i,)) if m)
    other = [mid for (mid,) in conn.execute("SELECT id FROM model_runs ORDER BY rowid")]
    other = [mid for mid in other if mid not in covered]
    if other:
        out.add(
            NOTE,
            "rows",
            f"{len(other)} model runs bundle.json lists are named by no logged row or model call "
            f"(e.g. one this bundle leaves the calls of out), so their model, prompt, "
            f"settings and start time are not bound to the log: {', '.join(other[:5])}"
            + (" ..." if len(other) > 5 else ""),
        )


def _evidence_rows(conn: sqlite3.Connection, ids: list[str]) -> list[tuple]:
    return [
        r
        for eid in ids
        for r in conn.execute(
            "SELECT id, assumption_id, record_id, stance, quote, rationale, model_run_id,"
            " source_id, locator FROM evidence_items WHERE id = ?",
            (eid,),
        )
    ]


def _answers(conn: sqlite3.Connection) -> dict[tuple[str, str], list[Any]]:
    """(model run, subject_json) -> the parsed stance answers stored with outcome ok."""
    out: dict[tuple[str, str], list[Any]] = defaultdict(list)
    for run_id, subject, raw in conn.execute(
        "SELECT model_run_id, subject_json, raw_output FROM model_calls WHERE outcome = 'ok'"
    ):
        try:
            out[(run_id, subject)].append(stance.validate_stance_output(parse_json_object(raw)))
        except BadModelOutput:
            continue  # an ok call of another pass (claims, review), not a stance answer
    return out


def _stand_in(conn: sqlite3.Connection, model_run_id: str | None, test_run: bool) -> bool:
    """A labeler that stored no model answers: the eval's stand-ins, or a test's. A real model
    run stores every call (core/pipeline.py flush_calls), and the claim entries' digests name
    them, so removing a real run's calls fails the model-call check instead. An item naming no
    model run counts as a stand-in's only in a test run."""
    if model_run_id is None:
        return test_run
    r = conn.execute("SELECT params_json FROM model_runs WHERE id = ?", (model_run_id,)).fetchone()
    if r is not None and json.loads(r[0]).get("stand_in"):
        return True
    calls = conn.execute(
        "SELECT 1 FROM model_calls WHERE model_run_id = ? LIMIT 1", (model_run_id,)
    )
    return calls.fetchone() is None


def _same_label(item: tuple, answer: Any) -> bool:
    """The item is the model's answer exactly, or exactly as the pipeline rewrites one it
    records otherwise (core/pipeline.py _Run._label): a "contradicts" or "supports" on a
    record that is not the message the assumption is about (core/audit/stance.py
    subject_label), or a "supports" or "contradicts" on forwarded words
    (core/ingest/forwarded.py)."""
    stance_, quote, rationale = item[3], item[4], item[5]
    if answer.quote != quote:
        return False
    model = Stance(answer.stance)
    if model.value == stance_:
        return rationale == answer.rationale
    if model is Stance.SUPPORTS and stance_ == Stance.IRRELEVANT.value:
        return rationale == stance.NOT_THE_MESSAGE_SUPPORT + answer.rationale
    if stance_ != Stance.COMPLICATES.value or model not in (Stance.SUPPORTS, Stance.CONTRADICTS):
        return False
    subject = stance.NOT_THE_MESSAGE if model is Stance.CONTRADICTS else stance.NEAR_MISS
    return rationale in (
        f"{forwarded.STANCE_NOTE}{model.value}. {answer.rationale}",
        f"{forwarded.BAKER_STANCE_NOTE}{model.value}. {answer.rationale}",
        subject + answer.rationale,
    )


def _labels(
    conn: sqlite3.Connection, run: dict[str, Any], out: _Out, known: dict[str, str]
) -> None:
    ids = sorted({e for items in run["manifest"].values() for e in items["evidence"]} - set(known))
    rows = _evidence_rows(conn, ids)
    if len(rows) != len(ids):
        out.add(FAIL, "labels", f"{len(ids) - len(rows)} evidence items the run names are missing")
        return
    answers = _answers(conn)
    same_quote_check = run["config"].get("quote_check") == quotes.VERSION
    test_run = bool(run.get("fake"))
    stand_ins = 0
    bad = 0
    for item in rows:
        eid, aid, rid, stance_, quote, _rat, mrid, source_id, locator = item
        if evidence_id(aid, rid, Stance(stance_), quote) != eid:
            out.add(FAIL, "labels", f"{eid}: its stance or quote was changed after it was stored")
            bad += 1
            continue
        rec = get_record(conn, rid)
        if rec is None or (rec.ref.source_id, rec.ref.locator) != (source_id, locator):
            out.add(FAIL, "labels", f"{eid}: its source or locator is not that of {rid}")
            bad += 1
            continue
        if _stand_in(conn, mrid, test_run):
            stand_ins += 1
        elif mrid is None:
            out.add(FAIL, "labels", f"{eid}: it names no model run, and this is not a test run")
            bad += 1
            continue
        elif not any(
            _same_label(item, a) for a in answers.get((mrid, canonical_json([aid, rid])), [])
        ):
            out.add(FAIL, "labels", f"{eid}: no stored model answer gives this label")
            bad += 1
            continue
        if same_quote_check and (
            rec.text is None
            or not quotes.verify_quote(quote, rec.text)
            or not quotes.cites_record(quote, rec.text, rec.own)
        ):
            out.add(FAIL, "labels", f"{eid}: its quote is not found word for word in {rid}")
            bad += 1
    if not same_quote_check:
        out.add(
            NOTE,
            "labels",
            f"quotes not re-checked: the audit used quote check "
            f"{run['config'].get('quote_check')}, this Mabillon has {quotes.VERSION}",
        )
    if stand_ins:
        out.add(
            NOTE,
            "labels",
            f"{stand_ins} labels came from a labeler that stored no model answers (a test "
            "stand-in), so there is no answer to compare them with",
        )
    if not bad:
        out.add(
            PASS,
            "labels",
            f"{len(rows)} evidence items match their content and their record's source"
            + ("" if stand_ins == len(rows) else ", and the model's answers as stored"),
        )


def _ai_reviews(conn: sqlite3.Connection, out: _Out) -> None:
    """Each AI review that names a stored, well-formed reviewer answer says what it said: the
    decision and the reason, exactly (core/audit/review.py)."""
    checked = bad = 0
    for rid, status, reason, raw in conn.execute(
        "SELECT r.id, r.status, r.reason, mc.raw_output FROM evidence_reviews r"
        " JOIN model_calls mc ON mc.id = r.model_call_id"
        " WHERE r.reviewer_kind = 'ai' AND mc.outcome = 'ok' ORDER BY r.rowid"
    ):
        try:
            answer = review_mod._validate(parse_json_object(raw))
        except BadModelOutput:
            continue  # not a reviewer answer; the review then says why it failed
        checked += 1
        want = (
            EvidenceStatus.AI_ACCEPTED if answer.decision == "accept" else EvidenceStatus.DISMISSED
        )
        if (status, reason) != (want.value, answer.reason.strip()):
            out.add(FAIL, "ai reviews", f"{rid}: it is not what the reviewer's stored answer says")
            bad += 1
    if checked and not bad:
        out.add(PASS, "ai reviews", f"{checked} AI reviews say exactly what the reviewer answered")


def _expert_reviews(conn: sqlite3.Connection, out: _Out) -> None:
    """Each expert review is the one its evidence.decide entry logged: the same evidence item,
    expert, time and place in the item's reviews (the log's status and reason are compared by
    audit_log.decision_problem)."""
    bad = n = 0
    for _s, at, actor, act, p in _log(conn):
        if act != "evidence.decide":
            continue
        row = conn.execute(
            "SELECT evidence_id, seq, reviewer, decided_at_utc FROM evidence_reviews"
            " WHERE id = ? AND reviewer_kind = 'expert'",
            (p.get("review_id"),),
        ).fetchone()
        if row is None:
            continue  # decision_problem has already failed the log for this
        n += 1
        eid, seq, reviewer, decided = row
        if (
            eid != p.get("evidence_id")
            or p.get("review_id") != review_id(eid, seq)
            or reviewer != actor
            or _dt(decided) != _dt(at)
        ):
            out.add(
                FAIL,
                "expert reviews",
                f"{p.get('review_id')}: not the evidence item, expert or time the log recorded",
            )
            bad += 1
    if n and not bad:
        out.add(PASS, "expert reviews", f"{n} expert reviews are the ones the audit log recorded")


def _claim_origins(log: list) -> tuple[dict[str, tuple[int, str | dict]], set[str]]:
    """(claim id -> (log position, what the latest entry that recorded the whole claim says:
    a SHA-256 of its row, or for a claim the expert wrote, its fields), every claim id the log
    says was stored). Entries that record a claim: pipeline.claim (claim_sha256), the
    proposer's claims.proposed (claim_sha256) and claim.add."""
    origins: dict[str, tuple[int, str | dict]] = {}
    logged: set[str] = set()
    for s, _a, _c, act, p in log:
        if act == pipeline.CLAIM_ACTION and isinstance(p.get("claim_sha256"), str):
            origins[p["claim_id"]] = (s, p["claim_sha256"])
        elif act == claims_propose.PROPOSE_ACTION:
            logged.update(str(c) for c in p.get("claims") or [])
            digests = p.get("claim_sha256")
            for cid, h in (digests if isinstance(digests, dict) else {}).items():
                origins[cid] = (s, str(h))
        elif act == "claim.add":
            logged.add(str(p.get("claim_id")))
            origins[str(p.get("claim_id"))] = (
                s,
                {
                    "id": p.get("claim_id"),
                    "paragraph_id": p.get("paragraph_id"),
                    "text": p.get("text"),
                    "claim_type": p.get("claim_type"),  # not logged by older Mabillon
                    "status": "accepted",
                    "model_run_id": None,
                },
            )
    return origins, logged


def _claims(conn: sqlite3.Connection, run: dict[str, Any], out: _Out) -> None:
    """Each claim, audited or not, is the one the latest entry recording it logged (the audit's
    pipeline.claim, the proposer's claims.proposed or the expert's claim.add), or what the
    expert's logged changes since then (claim.status, claim.type) made of it; and no claim the log
    names is missing."""
    log = _log(conn)
    origins, logged = _claim_origins(log)
    for seq, _a, _c, act, p in log:  # a removed file's proposed claims went with it
        if act == "case.remove_file":
            for cid in p.get("claims_removed") or []:
                if origins.get(cid, (-1,))[0] < seq:
                    origins.pop(cid, None)
                    logged.discard(cid)
    code_types: dict[str, tuple[object, object]] = {}
    for _s, _a, _c, act, p in log:  # what the entry that last stored the claim says
        if act == "case.remove_file":
            for cid in p.get("claims_removed") or []:
                code_types.pop(str(cid), None)
        if act == claims_propose.PROPOSE_ACTION:
            for cid in p.get("claims") or []:
                code_types.pop(str(cid), None)
            for r in p.get("retyped") or []:
                code_types[str(r.get("claim_id"))] = (r.get("to"), r.get("from"))
    bad = unbound = edited = 0
    stored = pipeline._stored(conn, "claims", "1 = 1 ORDER BY id", ())
    for row in (dict(r) for r in stored):
        claim_id = row["id"]
        if claim_id not in origins:
            unbound += 1
            continue
        seq, want = origins[claim_id]
        later = [
            p
            for s, _a, _c, act, p in log
            if act == "claim.status" and s > seq and p.get("claim_id") == claim_id
        ]
        if later:
            texts = [p["text"] for p in later if p.get("text") is not None]
            if row["status"] != later[-1].get("status") or (texts and row["text"] != texts[-1]):
                out.add(FAIL, "claims", f"{claim_id}: not what the expert's logged changes left")
                bad += 1
                continue
            if texts:
                if "was_text" not in later[0]:
                    edited += 1  # its earlier text is not recorded; the logged edit binds it
                    continue
                row["text"] = later[0]["was_text"]  # the text the entry recorded
            row["status"] = later[0].get("was")
        back = [
            (actor, p)
            for s, _a, actor, act, p in log
            if act == safe_type.TYPE_BACK_ACTION and s > seq and p.get("claim_id") == claim_id
        ]
        if back:
            # the expert set a type code changed back to the model's, once: the only logged write
            # to a claim's type (core/review/actions.set_type_back)
            actor, p = back[0]
            told = (p.get("was"), p.get("claim_type"))
            if (
                len(back) > 1
                or not str(actor).startswith("expert:")
                or told != code_types.get(claim_id)
                or row["claim_type"] != told[1]
            ):
                out.add(
                    FAIL,
                    "claims",
                    f"{claim_id}: its type is not what the expert's logged change left",
                )
                bad += 1
                continue
            row["claim_type"] = told[0]  # the type the entry recorded
        if isinstance(want, dict):
            want = {**want, "claim_type": want["claim_type"] or row["claim_type"]}
            same = want == row
        else:
            same = pipeline._sha(canonical_json([row])) == want
        if not same:
            out.add(
                FAIL,
                "claims",
                f"{claim_id}: changed after the log recorded it, and no logged change says so",
            )
            bad += 1
    for claim_id in sorted(logged - {r["id"] for r in stored}):
        out.add(FAIL, "claims", f"{claim_id}: the log records it, but it is missing")
        bad += 1
    if unbound:
        out.add(
            NOTE,
            "claims",
            f"{unbound} claims predate claim digests in the log, so they are not bound to it",
        )
    if edited:
        out.add(
            NOTE,
            "claims",
            f"{edited} claims were edited by an older Mabillon: their current text is the logged "
            "edit, but the text before it is not recorded",
        )
    if not bad:
        out.add(PASS, "claims", "the claims are the ones the audit log recorded")


def _calls(conn: sqlite3.Connection, out: _Out, known: dict[str, str]) -> None:
    calls = {cid: raw for cid, raw in conn.execute("SELECT id, raw_output FROM model_calls")}
    bound: set[str] = set()
    unbound_claims = 0
    bad = False
    log = _log(conn)
    for seq, _at, _actor, action, p in log:
        if action not in (pipeline.CLAIM_ACTION, claim_search.ROUND_ACTION):
            continue
        digest = p.get("model_calls")
        if not isinstance(digest, dict) or not isinstance(digest.get("ids"), list):
            unbound_claims += 1
            continue
        missing = [cid for cid in digest["ids"] if cid not in calls and cid not in known]
        if missing:
            out.add(FAIL, "model calls", f"entry {seq} names model call {missing[0]}, missing")
            bad = True
            continue
        if pipeline.calls_digest(conn, digest["ids"], known)["sha256"] != digest.get("sha256"):
            out.add(
                FAIL,
                "model calls",
                f"a model call recorded by entry {seq} was changed (its prompt, answer, "
                "outcome, subject, model run or time)",
            )
            bad = True
        bound.update(cid for cid in digest["ids"] if cid in calls)
    received = {p.get("raw_sha256") for _s, _a, _c, action, p in log if action == RECEIVED_ACTION}
    hosted = {
        cid
        for (cid,) in conn.execute(
            "SELECT mc.id FROM model_calls mc JOIN model_runs mr ON mr.id = mc.model_run_id"
            " WHERE mr.model_sha256 LIKE ? AND mc.raw_output != ''",
            (cloud.SHA_PREFIX + "%",),
        )
    }
    # A call a claim entry's digest names was stored by a Mabillon that logs each hosted answer
    # (cloud.received, from the same release as the digests); one no digest names may predate
    # both, and is only noted.
    for cid in sorted(hosted & bound):
        if _sha(calls[cid]) not in received:
            out.add(
                FAIL,
                "model calls",
                f"{cid}: this hosted model answer is not the one the API returned (cloud.received)",
            )
            bad = True
    if hosted - bound:
        out.add(
            NOTE,
            "model calls",
            f"{len(hosted - bound)} hosted model answers are named by no claim entry's digest "
            "(they predate digests and cloud.received entries), so only the evidence ids bind "
            "them",
        )
    if unbound_claims:
        out.add(
            NOTE,
            "model calls",
            f"{unbound_claims} claim entries predate model-call "
            "digests, so their calls are not bound to the log",
        )
    unlisted = len(calls) - len(bound)
    if not bad:
        out.add(
            PASS,
            "model calls",
            f"{len(bound)} model calls match the digests in the audit "
            f"log{f'; {unlisted} are not named by one' if unlisted else ''}",
        )


def _stipulations(conn: sqlite3.Connection, out: _Out) -> None:
    """Each stored stipulation's status, decider, time, statement and person are what its latest
    logged expert action (stipulation.confirm or stipulation.withdraw) left them, and the person
    has the last name a logged statement gave them."""
    state: dict[str, tuple[str, str, str, Any, str | None]] = {}
    called: dict[str, Any] = {}  # person id -> the last name a logged statement gives them
    for _s, at, actor, act, p in _log(conn):
        if act == phone_users.STATED:
            said = phone_users.read(p)
            who = said.person_id if said is not None else None
            state[p.get("stipulation_id")] = ("confirmed", actor, at, p.get("statement"), who)
            if who is not None:
                called[who] = p.get("person")
        elif act == "stipulation.withdraw":
            old = state.get(p.get("stipulation_id"), ("", "", "", None, None))
            state[p.get("stipulation_id")] = ("rejected", actor, at, *old[3:])
        elif act == "case.remove_file":  # a withdrawn stipulation goes with its phone's file
            for sid in p.get("stipulations_removed") or []:
                state.pop(sid, None)
    bad = 0
    stored = pipeline.load_stipulations(conn)
    names = dict(conn.execute("SELECT id, name FROM persons"))
    for st in stored:
        logged = state.get(st.id)
        who = logged[4] if logged is not None else phone_users.first_id(st.subject_id)
        if st.id != stipulation_id(st.kind, st.subject_id) or (
            st.kind == StipulationKind.DEVICE_OWNER and st.person_id != who
        ):
            out.add(FAIL, "stipulations", f"{st.id}: not about the device and person it names")
            bad += 1
            continue
        if logged is None:
            if st.status != StipulationStatus.PROPOSED:
                out.add(FAIL, "stipulations", f"{st.id}: decided, but no expert action is logged")
                bad += 1
            continue
        status, actor, at, statement, _who = logged
        if (
            st.status.value != status
            or st.decided_by != actor
            or st.decided_at_utc != _dt(at)
            or (statement is not None and st.statement != statement)
            or (
                called.get(st.person_id) is not None
                and names.get(st.person_id) != called[st.person_id]
            )
        ):
            out.add(FAIL, "stipulations", f"{st.id}: it is not what the logged expert action left")
            bad += 1
    for sid in sorted(set(state) - {st.id for st in stored}):
        out.add(FAIL, "stipulations", f"{sid}: the log records it, but it is missing")
        bad += 1
    if stored and not bad:
        out.add(
            PASS, "stipulations", f"{len(stored)} stipulations match the expert's logged actions"
        )


def _identity(conn: sqlite3.Connection, out: _Out) -> None:
    """Each identity link is what the logged actions left: proposed by the proposer
    (identity.propose) and undecided, or decided by the expert (identity.decide, identity.link)
    with that status, tier, expert and time; and a link the log still holds is not missing.
    Removals are logged too (identity.propose's removed, person.remove, and case.remove_file
    for the links not confirmed on a removed file's accounts)."""
    state: dict[str, tuple[str, str | None, str | None, str | None]] = {}
    basis: dict[str, str] = {}
    person_names: dict[str, Any] = {}  # person id -> the name its logged action gave
    person_by: dict[str, str] = {}  # person id -> the expert whose logged action wrote it
    for _s, at, actor, act, p in _log(conn):
        if act == "person.add":
            person_names[p.get("person_id")] = p.get("name")
            person_by[str(p.get("person_id"))] = actor
        elif act == phone_users.STATED and (said := phone_users.read(p)) is not None:
            person_names[said.person_id] = p.get("person")
            if p.get("person_id") is None:  # before 1.7.0 the last one to state it wrote the row
                person_by[said.person_id] = actor
            else:
                person_by.setdefault(said.person_id, actor)
        if act == links.PROPOSE_ACTION:
            for lid in p.get("added") or []:
                state.setdefault(lid, ("proposed", None, None, None))
            for lid in p.get("removed") or []:
                state.pop(lid, None)
        elif act == "identity.link":
            lid = p.get("link_id")
            state[lid] = ("confirmed", actor, at, None)
            basis.setdefault(lid, f"Linked by {actor}: {str(p.get('note', '')).strip()}")
        elif act == "identity.decide":
            state[p.get("link_id")] = (str(p.get("status")), actor, at, None)
        elif act in ("person.remove", "case.remove_file"):
            for lid in p.get("links_removed") or []:
                state.pop(lid, None)
                basis.pop(lid, None)  # a link made again later has its own basis
            left = [p.get("person_id")] if act == "person.remove" else p.get("persons_removed")
            for pid in left or []:
                person_names.pop(pid, None)
                person_by.pop(pid, None)
    bad = 0
    stored = conn.execute(
        "SELECT id, account_id, person_id, status, tier, basis, decided_by, decided_at_utc"
        " FROM identity_links ORDER BY id"
    ).fetchall()
    names = dict(conn.execute("SELECT id, name FROM persons"))
    for pid, by in conn.execute("SELECT id, created_by FROM persons ORDER BY id"):
        if pid in person_by and by != person_by[pid]:
            out.add(
                FAIL, "identity links", f"{pid}: not added by the expert its logged action names"
            )
            bad += 1
    for pid in sorted({r[2] for r in stored if r[3] == "confirmed"}):
        if pid in person_names and names.get(pid) != person_names[pid]:
            out.add(FAIL, "identity links", f"{pid}: not the name the expert's logged action gave")
            bad += 1
    for lid, aid, pid, status, tier, why, by, at in stored:
        logged = state.get(lid)
        want_tier = "confirmed" if status == "confirmed" else "inferred"
        if (
            logged is None
            or lid != links.link_id(aid, pid)
            or (status, by) != logged[:2]
            or tier != want_tier
            or (at is None) != (logged[2] is None)
            or (at is not None and _dt(at) != _dt(str(logged[2])))
            or (lid in basis and why != basis[lid])
        ):
            out.add(
                FAIL,
                "identity links",
                f"{lid}: not the account, person, status, tier, expert or time the logged "
                "actions left",
            )
            bad += 1
    gone = sorted(set(state) - {r[0] for r in stored})
    for lid in gone:
        out.add(FAIL, "identity links", f"{lid}: removed, and no logged action removed it")
        bad += 1
    if stored and not bad:
        out.add(PASS, "identity links", f"{len(stored)} identity links match the logged actions")


def _aliases(conn: sqlite3.Connection, out: _Out) -> None:
    """Each stored alias is one the expert's logged actions left: added (person.alias.add) and
    not since removed (person.alias.remove, or person.remove's aliases_removed), as written,
    for that person, by that expert, at that time. An alias the log still holds is not
    missing. The report names the expert and the time from these rows (Codex on #181)."""
    state: dict[tuple[str, str], tuple[str, str, str]] = {}  # (person, key) -> alias, by, at
    for _s, at, actor, act, p in _log(conn):
        pid = str(p.get("person_id"))
        if act == aliases.ADD_ACTION:
            state[(pid, aliases.key(str(p.get("alias", ""))))] = (str(p.get("alias")), actor, at)
        elif act == aliases.REMOVE_ACTION:
            state.pop((pid, aliases.key(str(p.get("alias", "")))), None)
        elif act == "person.remove":
            for a in p.get("aliases_removed") or []:
                state.pop((pid, aliases.key(str(a))), None)
    stored = aliases.stored(conn)
    bad = 0
    for a in stored:
        logged = state.get((a.person_id, aliases.key(a.alias)))
        if (
            logged is None
            or (a.alias, a.created_by) != logged[:2]
            or _dt(a.created_at_utc) != _dt(logged[2])
        ):
            out.add(
                FAIL,
                "aliases",
                f"{a.person_id}: the alias {a.alias!r} is not what the expert's logged actions "
                "left (person, expert or time)",
            )
            bad += 1
    held = {(a.person_id, aliases.key(a.alias)) for a in stored}
    for pid, k in sorted(set(state) - held):
        out.add(
            FAIL,
            "aliases",
            f"{pid}: the log records the alias {state[(pid, k)][0]!r}, but it is missing",
        )
        bad += 1
    if stored and not bad:
        out.add(PASS, "aliases", f"{len(stored)} aliases match the expert's logged actions")


def _events(conn: sqlite3.Connection, out: _Out) -> None:
    """Each stored defined event is one the expert's logged actions left: added
    (case.event.add) and not since removed (case.event.remove), with the same days, paragraph
    and defining words, by that expert, at that time; and its defining words are still the
    paragraph's own. An event the log still holds is not missing."""
    state: dict[str, dict[str, Any]] = {}  # event key -> the logged entry, with by and at
    for _s, at, actor, act, p in _log(conn):
        k = case_events.key(str(p.get("name", "")))
        if act == case_events.ADD_ACTION:
            state[k] = {**p, "by": actor, "at": at}
        elif act == case_events.REMOVE_ACTION:
            state.pop(k, None)
    stored = case_events.stored(conn)
    paras = dict(conn.execute("SELECT id, text FROM govdoc_paragraphs"))
    bad = 0
    for ev in stored:
        logged = state.get(case_events.key(ev.name))
        held = (
            ev.name,
            ev.first_day.isoformat(),
            ev.last_day.isoformat(),
            ev.paragraph_id,
            ev.defined_as,
            ev.created_by,
        )
        if (
            logged is None
            or held
            != tuple(
                str(logged.get(f))
                for f in ("name", "first_day", "last_day", "paragraph_id", "defined_as", "by")
            )
            or _dt(ev.created_at_utc) != _dt(str(logged["at"]))
        ):
            out.add(
                FAIL,
                "case events",
                f"the event {ev.name!r} is not what the expert's logged actions left (days, "
                "paragraph, words, expert or time)",
            )
            bad += 1
        elif case_events.plain(ev.defined_as) not in case_events.plain(
            paras.get(ev.paragraph_id, "")
        ):
            out.add(
                FAIL,
                "case events",
                f"the event {ev.name!r}: its defining words are not in paragraph {ev.paragraph_id}",
            )
            bad += 1
    held_keys = {case_events.key(ev.name) for ev in stored}
    for k in sorted(set(state) - held_keys):
        out.add(
            FAIL,
            "case events",
            f"the log records the event {state[k].get('name')!r}, but it is missing",
        )
        bad += 1
    if stored and not bad:
        out.add(
            PASS, "case events", f"{len(stored)} defined events match the expert's logged actions"
        )


# ---------------------------------------------------------------- challenge step

# Logged actions that change what the challenge step's searches read (people, names, links,
# stipulations, phones, sources, clocks). After one, a search can rightly find other records.
_SEARCH_INPUTS = frozenset(
    {
        "person.add",
        "person.remove",
        "stipulation.confirm",
        "stipulation.withdraw",
        "identity.link",
        "identity.decide",
        links.PROPOSE_ACTION,
        "device.names",
        "case.import",
        "import",  # what each phone-report importer logs (cellebrite_common, axiom, ufdr)
        "import.format",
        "timeline.settings",
    }
)
_QUERY_KEYS = ("kind", "assumption_ids", "searched", "record_ids", "total")


def _evidence_run(conn: sqlite3.Connection, log: list, run: dict[str, Any]) -> dict[str, Any]:
    """The audit whose searches and labels the run shows: the run itself, or for a verdict
    re-run the audit it took its evidence from (its own manifest, configuration and start)."""
    source = run.get("evidence_from_run", run["run_id"])
    if source == run["run_id"]:
        return run
    payload = next(
        (
            p
            for _s, _a, _c, act, p in reversed(log)
            if act == pipeline.RUN_ACTION and p.get("run_id") == source
        ),
        {},
    )
    row = conn.execute(
        "SELECT started_at_utc, config_json FROM pipeline_runs WHERE id = ?", (source,)
    ).fetchone()
    if row is None:  # _run_rows has failed it; check nothing against a run that is not there
        return {
            "run_id": source,
            "manifest": {},
            "config": {},
            "started_at_utc": run["started_at_utc"],
        }
    return {
        "run_id": source,
        "manifest": payload.get("manifest") or {},
        "config": json.loads(row[1]),
        "started_at_utc": row[0],
    }


def _challenge(
    conn: sqlite3.Connection, run: dict[str, Any], manifest: dict[str, Any], out: _Out
) -> None:
    """The challenge.query entries of the audit the run's evidence came from (itself, or the
    one a verdict re-run reused): what each search stored is doubt on its own claim, and the
    same searches on these tables give the same records. A search is code, so no model is
    needed; it needs every record it searched, so a scoped bundle is noted, not re-run."""
    log = _log(conn)
    source = _evidence_run(conn, log, run)
    entries = [
        p
        for _s, _a, _c, act, p in log
        if act == challenge.QUERY_ACTION and p.get("run_id") == source["run_id"]
    ]
    if not entries:
        return
    if "challenge" not in source["config"]:
        out.add(FAIL, "challenge", "the log has challenge searches for a run that did not run them")
        return
    bad = 0
    for p in entries:
        items = source["manifest"].get(p.get("claim_id"), {}).get("evidence", [])
        stored = list(p.get("stored") or [])
        rows = dict(
            conn.execute(
                "SELECT id, stance FROM evidence_items"
                " WHERE id IN (SELECT value FROM json_each(?))",
                (json.dumps(stored),),
            ).fetchall()
        )
        for eid in stored:
            if eid not in items or (eid in rows and Stance(rows[eid]) not in challenge.DOUBT):
                out.add(
                    FAIL,
                    "challenge",
                    f"{eid}: the challenge step stored it, but it is not a contradicts or "
                    f"complicates item of {p.get('claim_id')}",
                )
                bad += 1
    scope = manifest.get("scope")
    whole = scope == export.FULL or (
        isinstance(scope, dict) and "records" in (scope.get("included") or [])
    )
    versions = {(p.get("challenge"), p.get("explain")) for p in entries}
    started = _dt(source["started_at_utc"])
    changed = sorted(
        {act for _s, at, _c, act, _p in log if act in _SEARCH_INPUTS and _dt(at) > started}
    )
    if not whole:
        out.add(
            NOTE,
            "challenge",
            f"the challenge step's {len(entries)} searches were not re-run: the bundle leaves out "
            "the phone's other records they searched (include records)",
        )
    elif versions != {(challenge.VERSION, explain.VERSION)}:
        out.add(
            NOTE,
            "challenge",
            f"the challenge step's {len(entries)} searches were not re-run: they were made by "
            f"other versions of its searches ({sorted(map(str, versions))}) than this copy's "
            f"({challenge.VERSION}, {explain.VERSION})",
        )
    elif changed:
        out.add(
            NOTE,
            "challenge",
            f"the challenge step's {len(entries)} searches were not re-run: {', '.join(changed)} "
            "after the run changed what they search",
        )
    else:
        case = explain.load(conn)
        by_claim: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for p in entries:
            by_claim[str(p.get("claim_id"))].append({k: p.get(k) for k in _QUERY_KEYS})
        withheld: list[str] = []
        for claim_id, got in sorted(by_claim.items()):
            ids = source["manifest"].get(claim_id, {}).get("assumptions", [])
            assumptions = pipeline.load_assumptions(conn, ids)
            if claim_id not in run["manifest"] and len(assumptions) != len(ids):
                # A verdict re-run left the claim out (edited or removed after the audit), and
                # a bundle without history leaves out its assumptions (Codex on #154).
                withheld.append(claim_id)
                continue
            want = [q.payload() for q in challenge.queries(case, assumptions)]
            if got != want:
                out.add(
                    FAIL,
                    "challenge",
                    f"{claim_id}: the challenge step's searches, re-run on these tables, do not "
                    "give the records its log entries recorded",
                )
                bad += 1
        if withheld:
            out.add(
                NOTE,
                "challenge",
                f"the challenge step's searches on {len(withheld)} claims the verdict re-run left "
                f"out ({', '.join(withheld)}) were not re-run: the bundle leaves out their "
                "assumptions (include history)",
            )
        rerun = [p for p in entries if str(p.get("claim_id")) not in withheld]
        if not bad and rerun:
            out.add(
                PASS,
                "challenge",
                f"the challenge step's {len(rerun)} searches on {len(by_claim) - len(withheld)} "
                "claims give the same records again, with no model, and stored only contradicts "
                "and complicates items",
            )
            return
    if not bad:
        out.add(
            PASS,
            "challenge",
            f"the challenge step's {len(entries)} searches stored only contradicts and "
            "complicates items of their own claims",
        )


# ---------------------------------------------------------------- testability step

# Logged actions that change what the testability step's lookups and checks read.
_REPAIR_INPUTS = frozenset(
    {
        "person.add",
        "person.remove",
        aliases.ADD_ACTION,
        aliases.REMOVE_ACTION,
        case_events.ADD_ACTION,  # the filler checks each try's window by the events
        case_events.REMOVE_ACTION,
        "stipulation.confirm",
        "stipulation.withdraw",
        "identity.link",  # the filler reads whose call may hold words "told" (told_or_typed)
        "identity.decide",
        "device.names",
        "device.timezone",  # the filler reads a phone's time ranges in the expert's zone
        "account.names",  # the filler reads a claim's number by the expert's names for it
        "case.import",
        "import",
        "import.format",
    }
)


def _repair_answer(conn: sqlite3.Connection, call_id: str | None) -> list[dict[str, Any]] | str:
    """A stored answer as the step read it: its items, or why it was unusable."""
    from core.audit.assumption_filler import _validate_list

    row = conn.execute(
        "SELECT raw_output, outcome, error FROM model_calls WHERE id = ?", (call_id,)
    ).fetchone()
    if row is None:
        return "the model call is not in the bundle"
    if row[1] != "ok":
        return str(row[2] or "")
    try:
        return _validate_list(parse_json_object(row[0]))
    except BadModelOutput as e:
        return e.reason


def _typed_as(claim: Claim, log: list, after: int) -> Claim:
    """The claim with the type it had at seq `after`: a type the expert set back later
    (claim.type) is undone from the entry's own record of it."""
    for seq, _at, _c, act, p in log:
        if act == safe_type.TYPE_BACK_ACTION and p.get("claim_id") == claim.id and seq > after:
            return claim.model_copy(update={"claim_type": ClaimType(p.get("was"))})
    return claim


def _claim_as_tried(claim: Claim, log: list, after: int) -> Claim:
    """The claim as it stood when the testability step tried it, its tries logged up to seq
    after: an expert's later edit or removal (claim.status) and change of type (claim.type), the
    only writes to a claim's row, are undone from the first such entry's own record of the row."""
    claim = _typed_as(claim, log, after)
    for seq, _at, _c, act, p in log:
        if act == "claim.status" and p.get("claim_id") == claim.id and seq > after:
            return claim.model_copy(
                update={"text": p.get("was_text"), "status": ClaimStatus(p.get("was"))}
            )
    return claim


def _testability(
    conn: sqlite3.Connection, run: dict[str, Any], manifest: dict[str, Any], out: _Out
) -> None:
    """The testability.repair and testability.accept entries of the audit the run's evidence
    came from. Every repaired assumption a claim kept was accepted, by an expert, as the repair
    proposed it. Code's lookups and checks, re-run on these tables and the stored answer with no
    model, give each try's outcome again; they read the people, phones and accounts, so a
    scoped bundle is noted, not re-run."""
    from core.audit._llm_json import load_prompt
    from core.audit.assumption_filler import LocalAssumptionFiller

    log = _log(conn)
    source = _evidence_run(conn, log, run)
    rid = source["run_id"]
    repairs = [
        p
        for _s, _a, _c, act, p in log
        if act == testability.REPAIR_ACTION and p.get("run_id") == rid
    ]
    tried = {
        str(p.get("claim_id")): s
        for s, _a, _c, act, p in log
        if act == testability.REPAIR_ACTION and p.get("run_id") == rid
    }
    accepts = [(c, p) for _s, _a, c, act, p in log if act == testability.ACCEPT_ACTION]
    decisions = accepts + [
        (c, p)
        for _s, _a, c, act, p in log
        if act in (testability.REJECT_ACTION, testability.CONFIRM_ACTION)
    ]
    if not repairs and not any(p.get("run_id") == rid for _c, p in accepts):
        return
    if "testability" not in source["config"]:
        out.add(
            FAIL,
            "testability",
            "the log has testability repairs for a run that did not run the step",
        )
        return
    bad = 0
    proposed: dict[str, tuple[list[str], str]] = {}
    for p in repairs:
        if p.get("outcome") == "proposed":
            proposed[str(p.get("claim_id"))] = (
                sorted(p.get("assumption_ids") or []),
                str(p.get("claim_sha256")),
            )
    # The latest expert decision on each proposal when the audit used it, read as the step,
    # the claim page and the report read it: a decision after the audit was not in force then.
    used = testability.in_force(conn, rid)
    for c, p in decisions:
        if not str(c).startswith("expert:"):
            out.add(
                FAIL,
                "testability",
                f"{p.get('claim_id')}: a repair was decided by {c}, not by an expert",
            )
            bad += 1
    for claim_id, (ids, _sha) in sorted(proposed.items()):
        kept = set(source["manifest"].get(claim_id, {}).get("assumptions", []))
        if not kept & set(ids):
            continue
        d = used[claim_id][2]  # an earlier acceptance does not outlive a rejection
        if d is None or d[0] != testability.ACCEPT_ACTION:
            out.add(
                FAIL,
                "testability",
                f"{claim_id}: the claim kept assumptions the testability step proposed, and "
                + (
                    "no expert accepted them"
                    if d is None
                    else "an expert's latest decision on them before the audit used them was a "
                    "rejection"
                ),
            )
            bad += 1
    scope = manifest.get("scope")
    whole = scope == export.FULL or (
        isinstance(scope, dict) and "records" in (scope.get("included") or [])
    )
    started = _dt(source["started_at_utc"])
    changed = sorted(
        {act for _s, at, _c, act, _p in log if act in _REPAIR_INPUTS and _dt(at) > started}
    )
    versions = {p.get("testability") for p in repairs}
    stored = {
        c
        for (c,) in conn.execute(
            "SELECT id FROM model_calls WHERE id IN (SELECT value FROM json_each(?))",
            (json.dumps([p.get("model_call_id") for p in repairs]),),
        )
    }
    if not repairs:
        pass
    elif not whole or any(p.get("model_call_id") not in stored for p in repairs):
        out.add(
            NOTE,
            "testability",
            f"the testability step's {len(repairs)} tries were not re-run: the bundle leaves out "
            "the people, phones and accounts they looked up, or the model answers they rest on "
            "(include records and prompts)",
        )
        repairs = []
    elif versions != {testability.VERSION}:
        out.add(
            NOTE,
            "testability",
            f"the testability step's {len(repairs)} tries were not re-run: they were made by "
            f"another version of the step ({sorted(map(str, versions))}) than this copy's "
            f"({testability.VERSION})",
        )
        repairs = []
    elif changed:
        out.add(
            NOTE,
            "testability",
            f"the testability step's {len(repairs)} tries were not re-run: {', '.join(changed)} "
            "after the run changed what they look up",
        )
        repairs = []
    if repairs:
        claims = {c.id: c for c in pipeline.load_claims(conn, include_removed=True)}
        filler = LocalAssumptionFiller(None, conn, template=load_prompt("assumptions.md"))  # type: ignore[arg-type]
        for p in repairs:
            claim = claims.get(str(p.get("claim_id")))
            if claim is None:
                out.add(
                    FAIL,
                    "testability",
                    f"{p.get('claim_id')}: a repaired claim is not in the bundle",
                )
                bad += 1
                continue
            claim = _claim_as_tried(claim, log, tried[claim.id])
            if testability.row_sha256(claim) != p.get("claim_sha256"):
                out.add(
                    FAIL,
                    "testability",
                    f"{claim.id}: try {p.get('attempt')} of the testability step was made on "
                    "another claim row than this one, and the log's claim edits do not explain it",
                )
                bad += 1
                continue
            para = filler.paragraph_text(claim)
            found = [x.payload() for x in testability.lookups(filler, claim, para)]
            prompt = conn.execute(
                "SELECT prompt FROM model_calls WHERE id = ?", (p.get("model_call_id"),)
            ).fetchone()
            told = [*map(str, p.get("refused_before") or []), *(x["written"] for x in found)]
            answer = _repair_answer(conn, p.get("model_call_id"))
            sheet = p.get("sheet")
            if isinstance(answer, str):
                want = {
                    "outcome": "invalid",
                    "reasons": [answer],
                    "assumption_ids": [],
                    "proposed": [],
                }
            else:
                got, reasons, names, assumptions = testability.check_answer(
                    filler,
                    claim,
                    answer,
                    testability.Named.from_payload(sheet) if sheet else None,
                    str(p.get("check", testability.SHEET_CHECK)),
                )
                want = {
                    "outcome": got,
                    "reasons": reasons,
                    "assumption_ids": [a.id for a in assumptions],
                    "proposed": testability.shown(assumptions),
                }
            if (
                found != p.get("lookups")
                or prompt is None
                or not all(t in prompt[0] for t in told)
                or {k: p.get(k) for k in want} != want
            ):
                out.add(
                    FAIL,
                    "testability",
                    f"{claim.id}: try {p.get('attempt')} of the testability step, re-run on these "
                    "tables with its stored answer, does not give what its log entry recorded",
                )
                bad += 1
    if not bad:
        n = len({p.get("claim_id") for p in repairs})
        out.add(
            PASS,
            "testability",
            (
                f"the testability step's {len(repairs)} tries on {n} claims give the same "
                "lookups and outcomes again, with no model; "
                if repairs
                else ""
            )
            + "every repaired assumption a claim kept was accepted by an expert",
        )


# ---------------------------------------------------------------- claim search


def _claim_search(
    conn: sqlite3.Connection, run: dict[str, Any], manifest: dict[str, Any], out: _Out
) -> None:
    """The claim search's entries of the audit the run's evidence came from. The decisions on
    them are experts', on parts the search proposed; what a verdict re-run read of them is
    checked with the verdicts (_claim_parts). The searches, run
    again on these tables, and the stored replies, put through the step's own code with no
    model, give every round and the answer again; they read all the phone's records, so a
    scoped bundle is noted, not re-run."""
    check = "claim search"
    log = _log(conn)
    source = _evidence_run(conn, log, run)
    rid = source["run_id"]
    rounds: dict[str, list[dict[str, Any]]] = defaultdict(list)
    answers: dict[str, dict[str, Any]] = {}
    first: dict[str, int] = {}
    bad = 0

    def fail(detail: str) -> None:
        nonlocal bad
        out.add(FAIL, check, detail)
        bad += 1

    for seq, _at, _actor, act, p in log:
        if p.get("run_id") != rid or act not in claim_search.PROPOSALS:
            continue
        claim_id = str(p.get("claim_id"))
        first.setdefault(claim_id, seq)
        if claim_id in answers:
            fail(f"{claim_id}: the log goes on searching this claim after its answer")
        if act == claim_search.ROUND_ACTION:
            rounds[claim_id].append(p)
        else:
            answers[claim_id] = p
    decided = [
        (str(actor), p)
        for _s, _a, actor, act, p in log
        if act in parts_of_claim.DECISIONS and p.get("run_id") == rid
    ]
    linked = [
        (str(actor), p)
        for _s, _a, actor, act, p in log
        if act == parts_of_claim.SAME_EVENT_ACTION and p.get("run_id") == rid
    ]
    if not first and not decided and not linked:
        return
    if "claim_search" not in source["config"]:
        fail("the log has claim searches for a run that did not run them")
        return
    scope = manifest.get("scope")
    included = export.PARTS if scope == export.FULL else (scope or {}).get("included") or []
    whole = {"records", "prompts"} <= set(included)
    for actor, p in decided:
        claim_id = str(p.get("claim_id"))
        if not actor.startswith("expert:"):
            fail(f"{claim_id}: a part was decided by {actor}, not by an expert")
        elif "records" in included and p.get("part_sha256") not in (
            answers.get(claim_id, {}).get("part_sha256") or []
        ):
            fail(f"{claim_id}: {actor} decided a part the claim search did not propose")
    for actor, p in linked:
        if not actor.startswith("expert:"):
            fail(f"{p.get('claim_id')}: {actor}, not an expert, said whether records are linked")
    n = sum(map(len, rounds.values()))
    not_run = f"the claim search's {n} rounds on {len(first)} claims were not re-run: "
    changed = sorted(
        {
            act
            for seq, _at, _c, act, _p in log
            if act in _REPAIR_INPUTS | _SEARCH_INPUTS | {"case.remove_file"}
            and seq > min(first.values(), default=0)
        }
    )
    versions = [p.get("versions") for p in (*(p for r in rounds.values() for p in r),
                                            *answers.values())]  # fmt: skip
    if not whole:
        out.add(
            NOTE,
            check,
            "what the claim search asked and proposed was not checked: the bundle leaves out the "
            "records it searched or its prompts (include records and prompts)",
        )
    elif any(v != claim_search.versions() for v in versions):
        out.add(NOTE, check, not_run + "they were made by another version of it than this copy's")
    elif changed:
        out.add(NOTE, check, not_run + f"{', '.join(changed)} after them changed what they search")
    else:
        claims = {c.id: c for c in pipeline.load_claims(conn, include_removed=True)}
        for claim_id, seq in sorted(first.items()):
            claim = claims.get(claim_id)
            if claim is None:
                fail(f"{claim_id}: a searched claim is not in the bundle")
                continue
            why = _claim_search_again(
                conn, _claim_as_tried(claim, log, seq), rounds[claim_id], answers.get(claim_id)
            )
            if why:
                fail(f"{claim_id}: the claim search, re-run with its stored replies, {why}")
        if not bad:
            out.add(
                PASS,
                check,
                f"the claim search's {n} rounds on {len(first)} claims give the same searches, "
                "refusals and answers again, with no model",
            )
            return
    if not bad and (decided or linked):
        out.add(PASS, check, "every decision on a part of the claim search is an expert's")


def _claim_search_again(
    conn: sqlite3.Connection,
    claim: Claim,
    rounds: list[dict[str, Any]],
    answer: dict[str, Any] | None,
) -> str | None:
    """What one claim's logged search does not give again; None when it all does. A search the
    log holds no answer for stopped part way (the model went away) and claims nothing."""
    replies, prompts = [], []
    for p in rounds:
        row = conn.execute(
            "SELECT raw_output, outcome, error, prompt FROM model_calls WHERE id = ?",
            (p.get("model_call_id"),),
        ).fetchone()
        if row is None:
            return "has a round whose model call is not in the bundle"
        replies.append(tuple(row[:3]))
        prompts.append(row[3])
    marker = str(rounds[0].get("marker")) if rounds else ""
    got, ended = claim_search.replay(conn, claim, marker, replies)
    want = [claim_search.round_entry(got, r) for r in got.rounds]
    if [{k: p.get(k) for k in w} for p, w in zip(rounds, want, strict=False)] != want or len(
        want
    ) != len(rounds):
        return "does not give the searches, results or refusals its log entries recorded"
    before: list[claim_search.Asked] = []
    for p, r, prompt in zip(rounds, got.rounds, prompts, strict=True):
        gone = claim_search.missing_from_prompt(conn, prompt, claim, before, p.get("cut") or [])
        if gone:
            return f"does not match round {r.n}'s stored prompt, which lacks {gone[0]}"
        before += r.asked
    if answer is None:
        return None
    if not ended and answer.get("outcome") == "no room":
        got.outcome = "no room"
    entry = claim_search.answer_entry(conn, got)
    if (not ended and got.outcome != "no room") or {k: answer.get(k) for k in entry} != entry:
        return "does not give the answer its log entry recorded"
    return None


# ---------------------------------------------------------------- 7. verdicts


def _positions(log: list, run: dict[str, Any]) -> dict[str, int]:
    """Claim id -> the audit-log entry its verdict was decided at."""
    run_id = run["run_id"]
    if run["config"].get("mode") == "rules_only":
        seq = next(
            s
            for s, _a, _c, act, p in log
            if act == pipeline.RUN_ACTION and p.get("run_id") == run_id
        )
        return dict.fromkeys(run["manifest"], seq)
    return {
        p["claim_id"]: s
        for s, _a, _c, act, p in log
        if act == pipeline.CLAIM_ACTION and p.get("run_id") == run_id
    }


def _statuses_at(
    conn: sqlite3.Connection, log: list, position: int, ids: list[str]
) -> dict[str, tuple[EvidenceStatus, str]]:
    """Each item's status as it stood when a verdict was decided at log entry `position`: the
    latest review recorded before it, and whose review it was. An expert review counts from its
    evidence.decide entry; an AI review from the entry of the claim whose run wrote it."""
    decided = {p.get("review_id"): s for s, _a, _c, act, p in log if act == "evidence.decide"}
    claim_entries = {
        (p.get("run_id"), p.get("claim_id")): s
        for s, _a, _c, act, p in log
        if act == pipeline.CLAIM_ACTION
    }
    out: dict[str, tuple[EvidenceStatus, str]] = {}
    for eid in ids:
        status, by = EvidenceStatus.OPEN, ""
        for rid, kind, st, mrid in conn.execute(
            "SELECT r.id, r.reviewer_kind, r.status, r.model_run_id FROM evidence_reviews r"
            " WHERE r.evidence_id = ? ORDER BY r.seq",
            (eid,),
        ):
            if kind == "expert":
                at = decided.get(rid)
            else:
                prun = conn.execute(
                    "SELECT mr.pipeline_run_id, a.claim_id FROM model_runs mr, evidence_items e"
                    " JOIN assumptions a ON a.id = e.assumption_id WHERE mr.id = ? AND e.id = ?",
                    (mrid, eid),
                ).fetchone()
                at = claim_entries.get(tuple(prun)) if prun else None
            if at is not None and at <= position:
                status, by = EvidenceStatus(st), kind
        out[eid] = (status, by)
    return out


def _stipulations_at(
    conn: sqlite3.Connection, log: list, run: dict[str, Any], position: int
) -> list[Stipulation]:
    """The stipulations as the run read them: a full audit reads them once, when it starts;
    a verdict re-run when it decides."""
    full = run["config"].get("mode") != "rules_only"
    started = _dt(run["started_at_utc"])
    read_at = run.get("stipulations_seq")  # the log position a full audit read them at
    # id -> (status, actor, at, statement, the person it named)
    state: dict[str, tuple[str, str, str, str | None, str | None]] = {}
    for s, at, actor, act, p in log:
        if full and isinstance(read_at, int):
            if s > read_at:
                continue
        elif s >= position or (full and _dt(at) > started):
            continue
        if act == phone_users.STATED:
            said = phone_users.read(p)
            who = said.person_id if said is not None else None
            state[p["stipulation_id"]] = ("confirmed", actor, at, p.get("statement"), who)
        elif act == "stipulation.withdraw":
            old = state.get(p["stipulation_id"], ("", "", "", None, None))
            state[p["stipulation_id"]] = ("rejected", actor, at, *old[3:])
    out = []
    for st in pipeline.load_stipulations(conn):
        if st.id not in state:
            continue
        status, actor, at, statement, who = state[st.id]
        out.append(
            st.model_copy(
                update={
                    "status": StipulationStatus(status),
                    "decided_by": actor,
                    "decided_at_utc": _dt(at),
                    "statement": statement or st.statement,
                    "person_id": who or st.person_id,
                }
            )
        )
    return out


def _claim_parts(
    conn: sqlite3.Connection, run: dict[str, Any], manifest: dict[str, Any], out: _Out
) -> dict[str, tuple[tuple[ClaimPart, ...], tuple[SameEvent, ...]]]:
    """Claim id -> the parts of the claim a verdict re-run gave the rules (rule 5, rules 0.12.0),
    from its claim_search.parts entries, with the decisions on them as they stood then. Every
    claim the audit's claim search answered has an entry, a full audit has none, and each cited
    record holds what the part quotes from it. In a bundle that holds every record, the parts are
    built again from the tables and must be the ones logged."""
    check = "claim parts"
    log = _log(conn)
    mine = [
        (seq, p)
        for seq, _at, _c, act, p in log
        if act == parts_of_claim.PARTS_ACTION and p.get("run_id") == run["run_id"]
    ]
    rules_only = run["config"].get("mode") == "rules_only"
    if mine and not rules_only:
        out.add(FAIL, check, "a full audit logged parts of claims, which only a re-run reads")
        return {}
    before = min((seq for seq, _p in mine), default=None)
    logs = parts_of_claim.logged(conn, run, before=before)
    given: dict[str, tuple[ClaimPart, ...]] = {}
    bad = 0

    def fail(detail: str) -> None:
        nonlocal bad
        out.add(FAIL, check, detail)
        bad += 1

    for _seq, p in mine:
        claim_id = str(p.get("claim_id"))
        found = logs.get(claim_id, parts_of_claim.Logged())
        try:
            parts = parts_of_claim.from_entry(p, found)
        except (ValueError, KeyError, TypeError):
            fail(f"{claim_id}: a part of the claim is not the one its id names")
            continue
        if claim_id in given or not parts or any(x.claim_id != claim_id for x in parts):
            fail(f"{claim_id}: the re-run's entry does not hold the parts of this claim once")
            continue
        given[claim_id] = parts
        for r in (r for x in parts if not x.problems for r in x.records):
            rec = get_record(conn, r.record_id)
            if rec is None or (r.quote and not claim_answer._stands_in(r.quote, rec.text)):
                fail(f"{claim_id}: {r.record_id} does not hold what a part quotes from it")
    if rules_only:
        for claim_id in sorted(set(run["manifest"]) - set(given)):
            if claim_id in logs and logs[claim_id].answered:
                fail(f"{claim_id}: the re-run did not read the claim search's answer")
    if given and not bad:
        _parts_again(conn, log, run, manifest, given, mine[0][0], out)
    return {c: (x, logs[c].same_event if c in logs else ()) for c, x in given.items()}


def _parts_again(
    conn: sqlite3.Connection,
    log: list,
    run: dict[str, Any],
    manifest: dict[str, Any],
    given: dict[str, tuple[ClaimPart, ...]],
    position: int,
    out: _Out,
) -> None:
    """Builds the parts of each claim again, with no model, where the bundle holds what they were
    read from and nothing they read changed since."""
    check = "claim parts"
    not_built = f"the parts of {len(given)} claims are as logged, and were not built again: "
    scope = manifest.get("scope")
    included = export.PARTS if scope == export.FULL else (scope or {}).get("included") or []
    later = _REPAIR_INPUTS | _SEARCH_INPUTS | {"case.remove_file", zone_hold.ANSWER_ACTION}
    changed = sorted({act for seq, _at, _c, act, _p in log if seq > position and act in later})
    entries = {
        str(p["claim_id"]): p
        for _s, _at, _c, act, p in log
        if act == parts_of_claim.PARTS_ACTION and p.get("run_id") == run["run_id"]
    }
    if "records" not in included:
        out.add(NOTE, check, not_built + "the bundle leaves out the records they were read from")
        return
    if any(p.get("versions") != parts_of_claim.versions() for p in entries.values()):
        out.add(NOTE, check, not_built + "another version of the code read them than this copy's")
        return
    if changed:
        out.add(
            NOTE, check, not_built + f"{', '.join(changed)} after the run changed what they read"
        )
        return
    claims = {c.id: c for c in pipeline.load_claims(conn, include_removed=True)}
    logs = parts_of_claim.logged(conn, run, before=position)
    reader = parts_of_claim.Reader(conn)
    bad = 0
    for claim_id, p in sorted(entries.items()):
        claim = _claim_as_tried(claims[claim_id], log, position)
        parts = reader.parts(claim, logs.get(claim_id, parts_of_claim.Logged()))
        if parts_of_claim.entry(run["run_id"], claim_id, parts)["parts"] != p["parts"]:
            out.add(
                FAIL,
                check,
                f"{claim_id}: the claim search's answer, read again on these tables, does not "
                "give the parts the verdict was decided from",
            )
            bad += 1
    if not bad:
        out.add(
            PASS,
            check,
            f"the parts of {len(given)} claims the verdicts read are what the claim search's "
            "answers give again, with no model",
        )


def _verdicts(
    conn: sqlite3.Connection, run: dict[str, Any], manifest: dict[str, Any], out: _Out
) -> None:
    log = _log(conn)
    claim_parts = _claim_parts(conn, run, manifest, out)
    try:
        positions = _positions(log, run)
    except StopIteration:
        out.add(FAIL, "verdicts", f"the audit log has no entry closing run {run['run_id']}")
        return
    claims = {c.id: c for c in pipeline.load_claims(conn, include_removed=True)}
    stip_position = min(positions.values(), default=0)
    stipulations = _stipulations_at(conn, log, run, stip_position)
    actions = defaultdict(list)
    for seq, _a, actor, act, p in log:
        if act in ("verdict.override", "verdict.confirm", "verdict.carry"):
            actions[p.get("verdict_id")].append((actor, act, {**p, "_seq": seq}))
    decided_at = _decided_at(log, run)
    accepted = testability.accepted_in(conn, run)  # rules 0.4.0: the step's proposals it used
    for _s, _a, actor, act, p in log:
        if act in (near_miss.CONFIRM_ACTION, near_miss.OPEN_ACTION) and not str(actor).startswith(
            "expert:"
        ):
            out.add(
                FAIL,
                "verdicts",
                f"{p.get('claim_id')}: a near miss was answered by {actor}, not by an expert",
            )
    n = overridden = untimed = 0
    for claim_id, items in sorted(run["manifest"].items()):
        claim = claims.get(claim_id)
        if claim is None or claim_id not in positions:
            out.add(FAIL, "verdicts", f"{claim_id}: the claim or its log entry is missing")
            continue
        claim = _typed_as(claim, log, positions[claim_id])
        statuses = _statuses_at(conn, log, positions[claim_id], items["evidence"])
        evidence = [
            e.model_copy(update={"status": statuses[e.id][0]})
            for e in pipeline.load_evidence(conn, items["evidence"])
        ]
        checks = pipeline.load_checks(conn, items["checks"])
        assumptions = pipeline.load_assumptions(conn, items["assumptions"])
        parts, same_event = claim_parts.get(claim_id, ((), ()))  # rules 0.12.0, rule 5
        near = near_miss.confirmed(  # rules 0.9.0, rule 1c: as the run read the claim and the log
            conn,
            claim_id,
            assumptions,
            checks,
            claim_sha=near_miss.row_sha256(_claim_as_tried(claim, log, positions[claim_id])),
            before=positions[claim_id],
        )
        decision = rules.decide_verdict(
            _claim_as_tried(claim, log, positions[claim_id]),  # rule 5 reads the claim's words
            assumptions,
            evidence,
            checks,
            stipulations,
            run["run_id"],
            **testability.verdict_inputs(
                conn, accepted, claim_id, checks, before=positions[claim_id]
            ),
            confirmed_near=near,
            counted=pipeline.counted_records(conn, checks),  # rules 0.11.0, rules 2d and 3g
            expert_dismissed=frozenset(
                i for i, s in statuses.items() if s == (EvidenceStatus.DISMISSED, "expert")
            ),
            claim_parts=parts,
            same_event=same_event,
        )
        stored = pipeline.load_verdict(conn, claim_id, run["run_id"])
        if stored is None:
            out.add(FAIL, "verdicts", f"{claim_id}: no stored verdict for the run")
            continue
        problem = _override_support(conn, log, items, actions.get(stored.id, []))
        problem = problem or _compare(decision, stored, actions.get(stored.id, []))
        when = decided_at.get(claim_id)
        if when is None:
            untimed += 1
        elif problem is None and stored.decided_at_utc != _dt(when):
            problem = "its decision time is not the one the audit log recorded"
        if problem:
            out.add(FAIL, "verdicts", f"{claim_id}: {problem}")
            continue
        n += 1
        overridden += any(
            a == "verdict.override" or (a == "verdict.carry" and p.get("note") is not None)
            for _x, a, p in actions.get(stored.id, [])
        )
    if untimed:
        out.add(
            NOTE,
            "verdicts",
            f"{untimed} verdicts predate logged decision times, so their times are not bound to "
            "the log",
        )
    if not out.failed("verdicts"):
        extra = f"; {overridden} then set by the expert, as logged" if overridden else ""
        out.add(PASS, "verdicts", f"the rules give all {n} verdicts exactly{extra}")


def _exhibits(
    conn: sqlite3.Connection, manifest: dict[str, Any], out: _Out, withheld: list[dict[str, Any]]
) -> None:
    """Each pasted exhibit's excerpts and matches are what matching it gives again on the
    bundle's messages (core/restore/store.py derived_rows), searched over the sources and with
    the matcher version its latest exhibit_match entry logged. An exhibit matched before a
    source was added or removed, or by another matcher, is noted; so is a bundle that left
    messages out."""
    if not store.has_restore_tables(conn):
        return
    exhibits = store.load_exhibits(conn)
    if not exhibits:
        return
    # Matching reads every message, so a bundle that left messages out (withheld.jsonl lists
    # them by hash; a source imported before import digests lists none) cannot re-derive them.
    scope = manifest.get("scope")
    undigested = set(r[0] for r in conn.execute("SELECT id FROM sources")) - set(
        rows_digest.logged([(act, p) for _s, _a, _c, act, p in _log(conn)])
    )
    records_left = isinstance(scope, dict) and "records" not in (scope.get("included") or [])
    if records_left and (
        undigested or any(w["kind"] == "rows" and w["table"] == "messages" for w in withheld)
    ):
        out.add(
            NOTE,
            "exhibits",
            f"{len(exhibits)} exhibits' matches are not re-derived: the bundle left messages out",
        )
        return
    logged: dict[str, dict[str, Any]] = {}
    since: dict[str, set[str]] = {}  # exhibit id -> the sources imported after it was matched
    for _s, _a, _c, act, p in _log(conn):
        if act == "exhibit_match" and isinstance(p.get("exhibit_id"), str):
            logged[p["exhibit_id"]] = p
            since[p["exhibit_id"]] = set()
        elif act == "import" and isinstance(p.get("source_id"), str):
            for later in since.values():
                later.add(p["source_id"])
    index = restore_match.Index.from_db(conn)
    _, now_ids = store.searched_statement(conn)
    bad = stale = 0
    for ex in exhibits:
        held_exc = conn.execute(
            "SELECT id, exhibit_id, seq, char_start, char_end, text, searched, source_ids_json,"
            " matcher_version FROM exhibit_excerpts WHERE exhibit_id = ? ORDER BY seq",
            (ex.id,),
        ).fetchall()
        held_m = conn.execute(
            "SELECT m.id, m.excerpt_id, m.record_id, m.source_id, m.locator, m.method,"
            " m.spans_json, m.excerpt_spans_json, m.matcher_version FROM exhibit_matches m"
            " JOIN exhibit_excerpts x ON x.id = m.excerpt_id WHERE x.exhibit_id = ?",
            (ex.id,),
        ).fetchall()
        entry = logged.get(ex.id) or {}
        if any(
            json.loads(e[7]) != entry.get("source_ids") or e[8] != entry.get("matcher_version")
            for e in held_exc
        ):
            out.add(
                FAIL,
                "exhibits",
                f"{ex.label}: its excerpts name other sources or another matcher than its "
                "matching logged",
            )
            bad += 1
            continue
        if (
            entry.get("matcher_version") != restore_match.MATCHER_VERSION
            or set(entry.get("source_ids") or ()) != set(now_ids)
            or since.get(ex.id, set()) & set(now_ids)  # another file of the same name
        ):
            stale += 1
            continue
        excerpts, matches, _ids, _dropped = store.derived_rows(conn, ex, index)
        if [tuple(e) for e in held_exc] != excerpts or sorted(map(tuple, held_m)) != sorted(
            matches
        ):
            out.add(
                FAIL,
                "exhibits",
                f"{ex.label}: its excerpts or matches are not what matching it gives again",
            )
            bad += 1
    if stale:
        out.add(
            NOTE,
            "exhibits",
            f"{stale} exhibits were matched before a source was added or removed, or by another "
            "matcher, so their matches are not re-derived",
        )
    if not bad and len(exhibits) > stale:
        out.add(
            PASS,
            "exhibits",
            f"{len(exhibits) - stale} exhibits' excerpts and matches are what matching gives again",
        )


_CITED_KEYS = {"evidence", "checks", "stipulations"}  # and "parts", where rule 5 cites some


def _verdict_json(conn: sqlite3.Connection, out: _Out) -> None:
    """Every verdict's reasons, coverage and citations are stored exactly as the pipeline
    writes them (canonical JSON, the citations under their three keys only), so an edit that
    keeps their meaning, or adds a key nothing reads, still fails."""
    bad = 0
    for vid, *cols in conn.execute(
        "SELECT id, reasons_json, coverage_json, cited_json FROM verdicts ORDER BY rowid"
    ):
        try:
            parsed = [json.loads(c) for c in cols]
            ok = all(canonical_json(p) == c for p, c in zip(parsed, cols, strict=True))
            ok = ok and isinstance(parsed[2], dict) and set(parsed[2]) - {"parts"} == _CITED_KEYS
            ok = ok and parsed[2].get("parts") != []  # never written empty (pipeline.cited_json)
        except (TypeError, ValueError):
            ok = False
        if not ok:
            out.add(
                FAIL, "verdicts", f"{vid}: its reasons, coverage or citations are not as written"
            )
            bad += 1
    if not bad:
        out.add(PASS, "verdicts", "every verdict's reasons, coverage and citations are as written")


def _decided_at(log: list, run: dict[str, Any]) -> dict[str, str]:
    """Claim id -> the verdict time the audit log recorded: the claim's entry in a full audit,
    the run's entry in a verdict re-run."""
    run_id = run["run_id"]
    out: dict[str, str] = {}
    for _s, _a, _c, act, p in log:
        if p.get("run_id") != run_id or not isinstance(p.get("decided_at_utc"), str):
            continue
        if act == pipeline.CLAIM_ACTION:
            out[p["claim_id"]] = p["decided_at_utc"]
        elif act == pipeline.RUN_ACTION and run["config"].get("mode") == "rules_only":
            out.update(dict.fromkeys(run["manifest"], p["decided_at_utc"]))
    return out


def _override_support(
    conn: sqlite3.Connection, log: list, items: dict, actions: list[tuple[str, str, dict]]
) -> str | None:
    """An override to Supported cites the support the expert had accepted when it was made
    (core/review/actions.py override_verdict): each cited item is one of the claim's items in
    the run, and an expert had accepted it as of the override's log entry."""
    for _actor, act, p in actions:
        if act != "verdict.override" or "cited_evidence_ids" not in p:
            continue
        cited = p["cited_evidence_ids"]
        if not isinstance(cited, list) or not cited or not set(cited) <= set(items["evidence"]):
            return "an override to Supported cites evidence that is not the claim's"
        found = {x.id: x for x in pipeline.load_evidence(conn, cited)}
        if set(found) != set(cited):
            return "an override to Supported cites evidence the bundle does not hold"
        statuses = _statuses_at(conn, log, p["_seq"], cited)
        if any(
            statuses[i][0] is not EvidenceStatus.ACCEPTED
            or found[i].stance is not Stance.SUPPORTS
            or found[i].tier is not ProvenanceTier.OBSERVED
            for i in cited
        ):
            return (
                "an override to Supported cites evidence an expert had not accepted as "
                "observed support when the override was made"
            )
    return None


def _override_basis(decision: Any, verdict: Verdict) -> SupportedBasis | None:
    """The basis an expert's override stores (core/review/actions.py override_verdict): the
    expert, except that a verdict the rules supported by code checks alone keeps that basis."""
    if verdict != Verdict.SUPPORTED:
        return None
    if decision.supported_basis == SupportedBasis.CHECKED:
        return SupportedBasis.CHECKED
    return SupportedBasis.CONFIRMED


def _compare(decision: Any, stored: Any, actions: list[tuple[str, str, dict]]) -> str | None:
    for name in ("id", "rule_version", "reasons", "coverage"):
        if getattr(decision, name) != getattr(stored, name):
            return f"the rules give other {name.replace('_', ' ')} than recorded"
    verdict, basis = decision.verdict, decision.supported_basis
    cited_evidence = decision.cited_evidence_ids
    by: str | None = None
    note: str | None = None
    for actor, act, p in actions:
        if act == "verdict.carry":  # an earlier run's decision, kept by a verdict re-run
            carried = Verdict(p["verdict"])
            if carried != verdict:  # the expert had overridden the rules' verdict
                verdict = carried
                basis = _override_basis(decision, verdict)
            by, note = p.get("confirmed_by"), p.get("note")
        elif act == "verdict.override":
            verdict = Verdict(p["verdict"])
            basis = _override_basis(decision, verdict)
            if (
                verdict == Verdict.SUPPORTED
                and decision.verdict != Verdict.SUPPORTED
                and decision.cited_part_ids
                and "cited_evidence_ids" not in p
            ):
                return "an override to Supported cites only parts of the claim that contradict it"
            if verdict == Verdict.SUPPORTED and "cited_evidence_ids" in p:
                cited_evidence = tuple(p["cited_evidence_ids"])
            by, note = actor, p.get("note")
        else:
            if p.get("verdict") != verdict.value:
                return "a logged confirmation names another verdict than the one it confirmed"
            if "override_by" not in p:  # before bundle 1.7.0 it took an override's name and note
                by, note = actor, None
            elif note is None or p["override_by"] != by:
                return "a logged confirmation names an override that the log does not hold"
    for name, want in (
        ("cited_evidence_ids", cited_evidence),
        ("cited_check_ids", decision.cited_check_ids),
        ("cited_stipulation_ids", decision.cited_stipulation_ids),
        ("cited_part_ids", decision.cited_part_ids),
    ):
        if want != getattr(stored, name):
            return f"the rules give other {name.replace('_', ' ')} than recorded"
    if (verdict, basis) != (stored.verdict, stored.supported_basis):
        return (
            f"the rules and the logged expert actions give {verdict.value}, but the stored "
            f"verdict is {stored.verdict.value}"
        )
    if (by, note) != (stored.confirmed_by, stored.override_note):
        return "the stored confirmation or override does not match the audit log"
    return None


# ---------------------------------------------------------------- 8. report


def _report(
    conn: sqlite3.Connection,
    zf: zipfile.ZipFile,
    manifest: dict[str, Any],
    out: _Out,
    withheld: list[dict[str, Any]],
) -> None:
    # The settings the audit log records, which bundle.json must also name (_manifest); the
    # scope as bundle.json and withheld.jsonl give it (_withheld checked their form).
    scope = manifest["scope"]
    made_with = (manifest.get("exported_with") or {}).get("report")
    if made_with != report_html.REPORT_VERSION:
        # Any report change, the rename from Baker included, changes its bytes: only the report
        # code the bundle was exported with can render it again.
        commit = ((manifest.get("exported_with") or {}).get("build") or {}).get("commit")
        out.add(
            FAIL,
            "report",
            f"the report was rendered by report {made_with}; this Mabillon renders report "
            f"{report_html.REPORT_VERSION}. Verify with Mabillon at commit "
            f"{commit or 'the one in bundle.json'}.",
        )
        return
    try:
        rendered = report_html.render_report(
            conn,
            export.logged_timeline(conn),
            None
            if scope == export.FULL
            else report_html.BundleScope(
                tuple(scope["included"]),
                dict(scope["left_out"]),
                export.withheld_log(withheld),
                export.withheld_names(withheld),
            ),
        )
    except invariants.InvariantViolation as err:  # an export never writes such a report
        out.add(FAIL, "report", f"these tables do not render a report Mabillon prints: {err}")
        return
    if rendered.encode("utf-8") != zf.read(export.REPORT):
        out.add(FAIL, "report", "the report in the bundle is not the one these tables render")
        return
    out.add(PASS, "report", "the report is exactly the one these tables render")
