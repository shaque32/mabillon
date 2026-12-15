"""Bars I1, I2 and I6 of the pre-pilot validation (baker/plans/validation-master.md, part 1) on
one public package: does Mabillon's importer store what the package holds?

- I1, counts: for each record type, the records a plain reader finds equal the records the
  importer read, and every one read is either stored or listed by the importer with a reason
  this check can explain: a record repeating an earlier record's model id (found here from the
  plain rows), or a message held twice (each listed copy must say what the message kept says:
  same text byte for byte, times within two seconds). The stored rows also equal the counts the
  import logged in its row digest (`import.rows`, core/ingest/rows_digest.py), and the digest
  recomputed from the rows equals the one logged.
- I2, fields: a seeded sample of N_PER_KIND records of each kind (messages, calls, contacts;
  all when fewer), drawn from the plain reader's rows before any stored row is read, each
  compared field by field (FIELDS) with what the plain row says it should be
  (eval/validation/import_rules.py). 0 wrong passes; a field the rules cannot work out from the
  record alone is counted as not checked, never as right.
- I6, size: the import runs in a process of its own, timed, with its peak memory read from the
  operating system, and the machine's memory recorded.

UFDR only for I2 today. A LEAPP package (iLEAPP, ALEAPP: LAVA output in a zip or folder) gets
I1 through eval/validation/score_leapp.py's bar 8 (each LAVA table's dump_lava count against
the records imported from it) and I6; its field sample (I2) is a later PR. Service and call
kind join FIELDS when contracts 0.10.0 (#289) is on main; the result names the importer and
checker versions so a run says what it measured.

The plain side: report.xml is copied out of the package with zipfile and read by
eval/validation/dump_ufdr.py in a process of its own started with `python -I` by path, so it
cannot import Mabillon; import_rules.py imports nothing from core/ either. Only the import side
(the import itself, reading the case database) uses Mabillon's code.

Usage (a public package only; never a held-out or sealed one):
    python -m eval.validation.import_check ufdr <package.ufdr> <out_dir>
    python -m eval.validation.import_check leapp <lava.zip or folder> <out_dir>
out_dir must be new or empty. It gets result.json (the verdicts), sample.json (the records
drawn, written before any is compared), the plain dump and the case database.

The sample is fixed by N_PER_KIND and SEED; after any importer fix the next scored run takes a
new seed (`--seed`), recorded in the result.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import random
import shutil
import sqlite3
import subprocess
import sys
import time
import zipfile
from collections import Counter
from collections.abc import Callable
from contextlib import closing
from datetime import datetime
from pathlib import Path, PurePosixPath
from typing import Any

from eval.validation import import_rules as rules

VERSION = "1.0.0"
N_PER_KIND = 300
SEED = 20261215
KINDS = ("message", "call", "contact")
# What I2 compares, per kind (main d3acf22; service and call kind join after #289).
FIELDS = {
    "message": ("party", "direction", "time", "text", "app", "source_ref"),
    "call": ("party", "direction", "time", "duration", "app", "source_ref"),
    "contact": ("party", "source_ref"),
}
SOURCE_ID = "checked"
HELD_TWICE_SECONDS = 2
REPO = Path(__file__).resolve().parents[2]
DUMP = Path(__file__).with_name("dump_ufdr.py")
# Top-level model types the UFDR importer reads as records, and the table it counts them in.
UFDR_TYPES = ("Chat", "InstantMessage", "SMS", "MMS", "Call", "Contact")
EMBEDDED = "/Embedded["


# ---------------------------------------------------------------- shared


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def machine_memory_bytes() -> int | None:
    try:
        if sys.platform == "win32":
            import ctypes

            class _Status(ctypes.Structure):
                _fields_ = [
                    ("dwLength", ctypes.c_ulong),
                    ("dwMemoryLoad", ctypes.c_ulong),
                    ("ullTotalPhys", ctypes.c_ulonglong),
                    ("ullAvailPhys", ctypes.c_ulonglong),
                    ("ullTotalPageFile", ctypes.c_ulonglong),
                    ("ullAvailPageFile", ctypes.c_ulonglong),
                    ("ullTotalVirtual", ctypes.c_ulonglong),
                    ("ullAvailVirtual", ctypes.c_ulonglong),
                    ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
                ]

            s = _Status()
            s.dwLength = ctypes.sizeof(_Status)
            ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(s))  # type: ignore[attr-defined]
            return int(s.ullTotalPhys)
        return os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES")
    except (AttributeError, OSError, ValueError):
        return None


def peak_memory_bytes() -> int | None:
    """This process's peak resident memory so far, from the operating system."""
    try:
        if sys.platform == "win32":
            import ctypes
            from ctypes import wintypes

            class _Counters(ctypes.Structure):
                _fields_ = [
                    ("cb", wintypes.DWORD),
                    ("PageFaultCount", wintypes.DWORD),
                    ("PeakWorkingSetSize", ctypes.c_size_t),
                    ("WorkingSetSize", ctypes.c_size_t),
                    ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                    ("PagefileUsage", ctypes.c_size_t),
                    ("PeakPagefileUsage", ctypes.c_size_t),
                ]

            kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
            kernel32.GetCurrentProcess.restype = wintypes.HANDLE
            info = kernel32.K32GetProcessMemoryInfo
            info.argtypes = [wintypes.HANDLE, ctypes.POINTER(_Counters), wintypes.DWORD]
            info.restype = wintypes.BOOL
            c = _Counters()
            c.cb = ctypes.sizeof(_Counters)
            if not info(kernel32.GetCurrentProcess(), ctypes.byref(c), c.cb):
                return None
            return int(c.PeakWorkingSetSize)
        import resource

        peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        return int(peak) if sys.platform == "darwin" else int(peak) * 1024  # macOS: bytes
    except (AttributeError, ImportError, OSError):
        return None


def import_into(fmt: str, package: Path, db: Path) -> float:
    """Import the package into a new case database; the seconds the import took."""
    from core.db import apply_schema
    from core.ingest.leapp import LeappImporter
    from core.ingest.ufdr import UfdrImporter

    importer = UfdrImporter if fmt == "ufdr" else LeappImporter
    with closing(sqlite3.connect(db)) as conn:
        conn.execute("PRAGMA foreign_keys = ON")
        apply_schema(conn)
        t0 = time.perf_counter()
        importer(source_id=SOURCE_ID).import_source(package, conn)
        conn.commit()
        return time.perf_counter() - t0


def _import_child(fmt: str, package: Path, db: Path) -> None:
    """Runs in its own process: the import, then its time and this process's peak memory."""
    seconds = import_into(fmt, package, db)
    print(json.dumps({"seconds": round(seconds, 3), "peak_memory_bytes": peak_memory_bytes()}))


def run_import(fmt: str, package: Path, db: Path) -> dict[str, Any]:
    """I6: the import in a process of its own, timed, with that process's peak memory."""
    env = {**os.environ, "PYTHONPATH": str(REPO)}
    t0 = time.perf_counter()
    done = subprocess.run(  # noqa: S603 - this interpreter, this module, paths we were given
        [sys.executable, "-m", "eval.validation.import_check", "_import", fmt, str(package),
         str(db)],
        cwd=REPO, env=env, capture_output=True, text=True, check=False,
    )  # fmt: skip
    wall = time.perf_counter() - t0
    if done.returncode != 0:
        raise SystemExit(f"import_check: the import failed:\n{done.stderr[-4000:]}")
    child = json.loads(done.stdout.strip().splitlines()[-1])
    total = machine_memory_bytes()
    peak = child.get("peak_memory_bytes")
    return {
        "import_seconds": child["seconds"],
        "process_seconds": round(wall, 3),
        "peak_memory_bytes": peak,
        "peak_memory_measured": peak is not None,
        "machine_memory_bytes": total,
        "platform": platform.platform(),
        "python": platform.python_version(),
        "package_bytes": package.stat().st_size if package.is_file() else None,
    }


def logged_rows(conn: sqlite3.Connection) -> dict[str, Any]:
    """The import's row digest as logged, and as recomputed from the rows now."""
    from core.ingest import rows_digest

    entries = [
        (a, json.loads(p))
        for a, p in conn.execute("SELECT action, payload_json FROM audit_log ORDER BY seq")
    ]
    logged = rows_digest.logged(entries).get(SOURCE_ID)
    now = rows_digest.digest(conn, SOURCE_ID)
    out: dict[str, Any] = {"logged": logged is not None, "tables": {}}
    for t in ("messages", "calls", "contacts"):
        n = conn.execute(
            f"SELECT COUNT(*) FROM {t} WHERE source_id = ?",  # noqa: S608 - fixed names
            (SOURCE_ID,),
        ).fetchone()[0]
        lt = (logged or {}).get("tables", {}).get(t, {})
        out["tables"][t] = {
            "stored": n,
            "logged": lt.get("rows"),
            "digest_matches": lt.get("sha256") == now["tables"][t]["sha256"],
        }
    # every table the import logged (accounts, threads, recipients... too) still hashes the same
    out["tables_differing"] = sorted(
        t
        for t, v in (logged or {}).get("tables", {}).items()
        if t not in now["tables"] or v.get("sha256") != now["tables"][t]["sha256"]
    )
    out["pass"] = (
        logged is not None
        and all(v["stored"] == v["logged"] for v in out["tables"].values())
        and not out["tables_differing"]
    )
    return out


# ---------------------------------------------------------------- UFDR plain side


def _report_member(z: zipfile.ZipFile) -> zipfile.ZipInfo:
    """The package's report.xml: the one member so named (any case) nearest the top."""
    found = [i for i in z.infolist() if PurePosixPath(i.filename).name.lower() == "report.xml"]
    if not found:
        raise SystemExit("import_check: the package holds no report.xml")
    depth = min(len(PurePosixPath(i.filename).parts) for i in found)
    top = [i for i in found if len(PurePosixPath(i.filename).parts) == depth]
    if len(top) > 1:
        raise SystemExit("import_check: the package holds two report.xml at one level")
    return top[0]


def plain_dump(package: Path, out: Path) -> dict[str, list[dict[str, Any]]]:
    """report.xml out of the zip, read by dump_ufdr.py in an isolated process."""
    out.mkdir(parents=True)
    xml = out / "report.xml"
    with zipfile.ZipFile(package) as z, z.open(_report_member(z)) as src, xml.open("wb") as dst:
        shutil.copyfileobj(src, dst, 1 << 20)
    done = subprocess.run(  # noqa: S603 - this interpreter, the reader by path, isolated
        [sys.executable, "-I", str(DUMP), str(xml), str(out)],
        capture_output=True, text=True, check=False,
    )  # fmt: skip
    if done.returncode != 0:
        raise SystemExit(f"import_check: the plain reader failed:\n{done.stderr[-4000:]}")
    rows: dict[str, list[dict[str, Any]]] = {}
    for name in ("messages", "calls", "contacts", "chats"):
        with (out / f"{name}.jsonl").open(encoding="utf-8") as f:
            rows[name] = [json.loads(line) for line in f]
    return rows


def _type_of(locator: str) -> str:
    return locator.split("[", 1)[0]


def repeats(rows: dict[str, list[dict[str, Any]]]) -> set[str]:
    """Messages and calls whose model id an earlier one had, in file order: imported once."""
    recs = [r for r in rows["messages"] + rows["calls"] if r.get("order")]
    seen: set[str] = set()
    out: set[str] = set()
    for r in sorted(recs, key=lambda r: tuple(r["order"])):
        mid = r.get("id")
        if not mid:
            continue
        if mid in seen:
            out.add(r["locator"])
        seen.add(mid)
    return out


def draw(rows: dict[str, list[dict[str, Any]]], seed: int, n: int) -> dict[str, list[str]]:
    """The sample: per kind, n locators (all when fewer), from the plain rows alone."""
    pools = {
        "message": sorted(r["locator"] for r in rows["messages"]),
        "call": sorted(r["locator"] for r in rows["calls"]),
        "contact": sorted(r["locator"] for r in rows["contacts"]),
    }
    out = {}
    for kind in KINDS:
        pool = pools[kind]
        # a fixed, reproducible draw (a str seed is hashed with SHA-512), not a secret
        pick = random.Random(f"{seed}:{kind}").sample(pool, min(n, len(pool)))  # noqa: S311
        out[kind] = sorted(pick)
    return out


# ---------------------------------------------------------------- UFDR I1


def _coverage(conn: sqlite3.Connection) -> dict[str, Any]:
    (payload,) = conn.execute(
        "SELECT payload_json FROM source_coverage WHERE source_id = ?", (SOURCE_ID,)
    ).fetchone()
    return json.loads(payload)


def _stored_per_type(conn: sqlite3.Connection) -> Counter[str]:
    got: Counter[str] = Counter()
    for (loc,) in conn.execute("SELECT locator FROM messages WHERE source_id = ?", (SOURCE_ID,)):
        if EMBEDDED not in loc:
            got[_type_of(loc)] += 1
    for (loc,) in conn.execute("SELECT locator FROM calls WHERE source_id = ?", (SOURCE_ID,)):
        got[_type_of(loc)] += 1
    for (loc,) in conn.execute(
        "SELECT DISTINCT locator FROM contacts WHERE source_id = ?", (SOURCE_ID,)
    ):
        got[_type_of(loc)] += 1
    return got


def _utc(row: dict[str, Any]) -> datetime | None:
    v = rules.time(row.get("fields") or {}, rules.TS)["ts_utc"]
    return v if isinstance(v, datetime) else None


def held_twice_problems(
    held: dict[str, str], by_loc: dict[str, dict[str, Any]], stored: set[str]
) -> list[dict[str, str]]:
    """Each copy the importer lists as held twice, checked from the plain rows."""
    out = []
    for copy, kept in sorted(held.items()):
        c, k = by_loc.get(copy), by_loc.get(kept)
        if c is None or k is None:
            why = "not a message the plain reader found"
        elif copy in stored:
            why = "the copy is stored too"
        elif kept not in stored:
            why = "the message kept is not stored"
        elif rules.raw(c["fields"], *rules.BODY) != rules.raw(k["fields"], *rules.BODY):
            why = "the two texts differ"
        elif (tc := _utc(c)) is None or (tk := _utc(k)) is None:
            why = "a time without an offset cannot be compared"
        elif abs((tc - tk).total_seconds()) > HELD_TWICE_SECONDS:
            why = f"more than {HELD_TWICE_SECONDS} seconds apart"
        else:
            continue
        out.append({"copy": copy, "kept": kept, "why": why})
    return out


def ufdr_counts(
    conn: sqlite3.Connection, rows: dict[str, list[dict[str, Any]]], rep: set[str]
) -> dict[str, Any]:
    cov = _coverage(conn)
    tables = {t["name"]: t for t in cov.get("tables", [])}
    held: dict[str, str] = (cov.get("ufdr") or {}).get("held_twice") or {}
    plain: Counter[str] = Counter()
    for r in rows["messages"] + rows["calls"] + rows["contacts"]:
        plain[_type_of(r["locator"])] += 1
    plain_rep = Counter(_type_of(loc) for loc in rep)
    plain_held = Counter(_type_of(loc) for loc in held)
    stored = _stored_per_type(conn)
    per_type: dict[str, Any] = {}
    every = True
    for t in UFDR_TYPES:
        tc = tables.get(t, {})
        skipped = dict(tc.get("rows_skipped") or {})
        other = {k: v for k, v in skipped.items()
                 if k not in ("same_id_as_an_earlier_record", "held_twice")}  # fmt: skip
        row = {
            "plain": plain[t],
            "read": tc.get("rows_read", 0),
            "imported": tc.get("rows_imported", 0),
            "stored": stored[t],
            "skipped": skipped,
            "repeats_found_here": plain_rep[t],
            "held_twice_listed": plain_held[t],
            "unexplained_skips": other,
        }
        row["pass"] = (
            row["plain"] == row["read"]
            and row["read"] == row["imported"] + sum(skipped.values())
            and row["imported"] == row["stored"]
            and skipped.get("same_id_as_an_earlier_record", 0) == plain_rep[t]
            and skipped.get("held_twice", 0) == plain_held[t]
            and not other
        )
        every = every and row["pass"]
        per_type[t] = row
    extra = sorted(set(plain) - set(UFDR_TYPES))  # read here, not a type the importer reads
    by_loc = {r["locator"]: r for r in rows["messages"]}
    stored_locs = {
        loc for (loc,) in conn.execute(
            "SELECT locator FROM messages WHERE source_id = ?", (SOURCE_ID,))
    }  # fmt: skip
    problems = held_twice_problems(held, by_loc, stored_locs)
    digest = logged_rows(conn)
    return {
        "types": per_type,
        "types_read_here_not_imported": extra,
        "held_twice_problems": problems,
        "row_digest": digest,
        "pass": every and not problems and digest["pass"],
    }


# ---------------------------------------------------------------- UFDR I2


def _instant(v: str | None) -> datetime | None:
    return None if v is None else datetime.fromisoformat(v.replace("Z", "+00:00"))


def _ident(conn: sqlite3.Connection, aid: str | None) -> str | None:
    if aid is None:
        return None
    r = conn.execute("SELECT identifier FROM accounts WHERE id = ?", (aid,)).fetchone()
    return r[0] if r else f"<no account {aid}>"


def _compare(name: str, want: Any, got: Any, out: dict[str, Any]) -> None:
    if want == rules.NOT_CHECKED:
        out["not_checked"].append(name)
    elif want == got:
        out["right"].append(name)
    else:
        out["wrong"].append({"field": name, "want": _show(want), "got": _show(got)})


class _Text:
    """A text compared byte for byte (as UTF-8) and shown in the result only as its length and
    hash, so a result can be passed on without the messages' words."""

    def __init__(self, value: str) -> None:
        self.data = value.encode("utf-8", "surrogatepass")

    def __eq__(self, other: object) -> bool:
        return isinstance(other, _Text) and self.data == other.data

    __hash__ = None  # type: ignore[assignment]

    def shown(self) -> dict[str, Any]:
        return {"bytes": len(self.data), "sha256": hashlib.sha256(self.data).hexdigest()}


def _show(v: Any) -> Any:
    if isinstance(v, _Text):
        return v.shown()
    return v.isoformat() if isinstance(v, datetime) else v


def _time_fields(want: dict[str, Any], got: dict[str, Any], out: dict[str, Any]) -> None:
    """time is right only when ts_raw, ts_utc and ts_offset_min all are."""
    sub: dict[str, Any] = {"right": [], "wrong": [], "not_checked": []}
    _compare("time.ts_raw", want["ts_raw"], got["ts_raw"], sub)
    _compare("time.ts_utc", want["ts_utc"], _instant(got["ts_utc"]), sub)
    _compare("time.ts_offset_min", want["ts_offset_min"], got["ts_offset_min"], sub)
    out["wrong"] += sub["wrong"]
    if sub["wrong"]:
        return
    if sub["not_checked"]:
        out["not_checked"].append("time")
    else:
        out["right"].append("time")


def check_message(
    conn: sqlite3.Connection, row: dict[str, Any], chat: dict[str, Any] | None, sha: tuple
) -> dict[str, Any]:
    out: dict[str, Any] = {"right": [], "wrong": [], "not_checked": []}
    loc = row["locator"]
    got = conn.execute(
        "SELECT m.id, m.source_id, m.sender_account_id, m.direction, m.ts_utc, m.ts_offset_min,"
        " m.ts_raw, m.body, t.app FROM messages m JOIN threads t ON t.id = m.thread_id"
        " WHERE m.source_id = ? AND m.locator = ?",
        (SOURCE_ID, loc),
    ).fetchall()
    if len(got) != 1:
        out["wrong"].append({"field": "source_ref", "want": loc, "got": f"{len(got)} rows"})
        return out
    mid, sid, sender, direction, ts_utc, off, ts_raw, body, app = got[0]
    want = rules.message(row, chat)
    _compare("source_ref", (f"msg:{SOURCE_ID}:{loc}", SOURCE_ID, sha[0]), (mid, sid, sha[1]), out)
    recips = sorted(
        {
            _ident(conn, a)
            for (a,) in conn.execute(
                "SELECT account_id FROM message_recipients WHERE message_id = ?", (mid,)
            )
        }
    )
    _compare("party", want["party"], {"sender": _ident(conn, sender), "recipients": recips}, out)
    _compare("direction", want["direction"], direction, out)
    _time_fields(want, {"ts_raw": ts_raw, "ts_utc": ts_utc, "ts_offset_min": off}, out)
    _compare("text", _Text(want["text"]), _Text(body), out)
    _compare("app", want["app"], app, out)
    return out


def check_call(conn: sqlite3.Connection, row: dict[str, Any], sha: tuple) -> dict[str, Any]:
    out: dict[str, Any] = {"right": [], "wrong": [], "not_checked": []}
    loc = row["locator"]
    got = conn.execute(
        "SELECT id, source_id, app, from_account_id, to_account_id, direction, ts_utc,"
        " ts_offset_min, ts_raw, duration_s FROM calls WHERE source_id = ? AND locator = ?",
        (SOURCE_ID, loc),
    ).fetchall()
    if len(got) != 1:
        out["wrong"].append({"field": "source_ref", "want": loc, "got": f"{len(got)} rows"})
        return out
    cid, sid, app, frm, to, direction, ts_utc, off, ts_raw, dur = got[0]
    want = rules.call(row)
    _compare("source_ref", (f"call:{SOURCE_ID}:{loc}", SOURCE_ID, sha[0]), (cid, sid, sha[1]), out)
    _compare("party", want["party"], {"caller": _ident(conn, frm), "callee": _ident(conn, to)},
             out)  # fmt: skip
    _compare("direction", want["direction"], direction, out)
    _time_fields(want, {"ts_raw": ts_raw, "ts_utc": ts_utc, "ts_offset_min": off}, out)
    # NULL and 0 stay two values: None == 0 is False
    _compare("duration", want["duration"], dur, out)
    _compare("app", want["app"], app, out)
    return out


def check_contact(conn: sqlite3.Connection, row: dict[str, Any], sha: tuple) -> dict[str, Any]:
    out: dict[str, Any] = {"right": [], "wrong": [], "not_checked": []}
    loc = row["locator"]
    got = conn.execute(
        "SELECT id, source_id, name, identifier FROM contacts WHERE source_id = ? AND locator = ?",
        (SOURCE_ID, loc),
    ).fetchall()
    want = rules.contact(row)
    ids = sorted(got, key=lambda r: int(r[0].rsplit("#", 1)[1]) if "#" in r[0] else -1)
    _compare(
        "source_ref",
        ([f"contact:{SOURCE_ID}:{loc}#{n}" for n in range(1, len(want["identifiers"]) + 1)],
         {SOURCE_ID}, sha[0]),
        ([r[0] for r in ids], {r[1] for r in ids}, sha[1]),
        out,
    )  # fmt: skip
    _compare(
        "party",
        {"name": [want["name"]] * len(want["identifiers"]), "identifiers": want["identifiers"]},
        {"name": [r[2] for r in ids], "identifiers": [r[3] for r in ids]},
        out,
    )
    return out


def ufdr_sample(
    conn: sqlite3.Connection,
    rows: dict[str, list[dict[str, Any]]],
    sample: dict[str, list[str]],
    rep: set[str],
    sha: str,
) -> dict[str, Any]:
    cov = _coverage(conn)
    held: dict[str, str] = (cov.get("ufdr") or {}).get("held_twice") or {}
    # source_ref: the stored row's id, its source, and the source's SHA-256 against the file's
    (stored_sha,) = conn.execute("SELECT sha256 FROM sources WHERE id = ?", (SOURCE_ID,)).fetchone()
    shas = (sha, stored_sha)
    by_loc = {r["locator"]: r for k in ("messages", "calls", "contacts") for r in rows[k]}
    chats = {r["locator"]: r for r in rows["chats"]}
    records: list[dict[str, Any]] = []
    tally: dict[str, Counter[str]] = {k: Counter(records=0, wrong_records=0) for k in KINDS}
    for kind in KINDS:
        for loc in sample[kind]:
            row = by_loc[loc]
            rec: dict[str, Any] = {"kind": kind, "locator": loc}
            stored = (
                conn.execute(
                    f"SELECT COUNT(*) FROM {kind}s WHERE source_id = ? AND locator = ?",  # noqa: S608
                    (SOURCE_ID, loc),
                ).fetchone()[0]
                > 0
            )
            if loc in rep or loc in held:
                # imported once, under the earlier record or the message kept: never stored here
                rec["outcome"] = "repeat" if loc in rep else "held_twice"
                rec.update(right=[], wrong=[], not_checked=[])
                _compare("source_ref", "not stored", "stored" if stored else "not stored", rec)
            else:
                if kind == "message":
                    chat = chats.get(loc.split("/", 1)[0]) if "/" in loc else None
                    rec.update(check_message(conn, row, chat, shas))
                elif kind == "call":
                    rec.update(check_call(conn, row, shas))
                else:
                    rec.update(check_contact(conn, row, shas))
                rec["outcome"] = "compared"
            tally[kind]["records"] += 1
            tally[kind]["wrong_records"] += bool(rec["wrong"])
            for f in rec["right"]:
                tally[kind][f"right:{f}"] += 1
            for f in rec["not_checked"]:
                tally[kind][f"not_checked:{f}"] += 1
            for w in rec["wrong"]:
                tally[kind][f"wrong:{w['field']}"] += 1
            records.append(rec)
    wrong = sum(t["wrong_records"] for t in tally.values())
    return {
        "per_kind": {k: dict(sorted(v.items())) for k, v in tally.items()},
        "wrong_records": wrong,
        "records": records,
        "pass": wrong == 0,
    }


def check_ufdr(
    package: Path,
    out: Path,
    seed: int = SEED,
    n: int = N_PER_KIND,
    after_import: Callable[[Path, dict[str, list[str]]], None] | None = None,
) -> dict[str, Any]:
    """I1, I2 and I6 on one UFDR. `after_import` (tests only) changes the case database before
    it is compared, to show a planted fault is caught."""
    sha = sha256(package)
    rows = plain_dump(package, out / "plain")
    rep = repeats(rows)
    sample = draw(rows, seed, n)
    (out / "sample.json").write_text(
        json.dumps({"package_sha256": sha, "seed": seed, "n_per_kind": n, "sample": sample},
                   indent=1) + "\n",
        "utf-8",
    )  # fmt: skip
    db = out / "case.db"
    i6 = run_import("ufdr", package, db)
    if after_import is not None:
        after_import(db, sample)
    with closing(sqlite3.connect(f"{db.resolve().as_uri()}?mode=ro", uri=True)) as conn:
        i1 = ufdr_counts(conn, rows, rep)
        i2 = ufdr_sample(conn, rows, sample, rep, sha)
        version = _coverage(conn).get("importer_version")
    return {"format": "ufdr", "package_sha256": sha, "importer_version": version,
            "i1": i1, "i2": i2, "i6": i6}  # fmt: skip


# ---------------------------------------------------------------- LEAPP


def check_leapp(package: Path, out: Path, kinds_path: Path) -> dict[str, Any]:
    from eval.validation import dump_lava, score_leapp

    sha = sha256(package) if package.is_file() else None
    folder = out / "lava"
    folder.mkdir()
    if package.is_file():
        score_leapp._extract(package, folder)
    else:
        for name in (score_leapp.MANIFEST, score_leapp.DATABASE):
            shutil.copyfile(package / name, folder / name)
    kinds, kinds_sha = score_leapp.load_kinds(kinds_path)
    reader = dump_lava.read(folder, kinds)
    phone = score_leapp.LavaPhone(
        SOURCE_ID, folder, sha or "", reader, {dump_lava.fold(t): s for t, s in kinds.items()},
        kinds_sha,
    )  # fmt: skip
    db = out / "case.db"
    i6 = run_import("leapp", package, db)
    with closing(sqlite3.connect(f"{db.resolve().as_uri()}?mode=ro", uri=True)) as conn:
        skipped = {SOURCE_ID: score_leapp.confirm_skipped(conn, phone)}
        bar8 = score_leapp.import_counts(conn, {SOURCE_ID: phone}, skipped)
        digest = logged_rows(conn)
        (version,) = conn.execute(
            "SELECT importer_version FROM source_coverage WHERE source_id = ?", (SOURCE_ID,)
        ).fetchone()
    i1 = {"tables": bar8["phones"][SOURCE_ID], "row_digest": digest,
          "pass": bar8["pass"] and digest["pass"]}  # fmt: skip
    return {"format": "leapp", "package_sha256": sha, "importer_version": version, "i1": i1,
            "i2": {"pass": None, "note": "LEAPP field sample not built yet (later PR)"},
            "i6": i6}  # fmt: skip


# ---------------------------------------------------------------- main


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if args[:1] == ["_import"]:
        _import_child(args[1], Path(args[2]), Path(args[3]))
        return 0
    ap = argparse.ArgumentParser(prog="import_check", description=__doc__.split("\n\n")[0])
    ap.add_argument("format", choices=("ufdr", "leapp"))
    ap.add_argument("package", type=Path)
    ap.add_argument("out", type=Path)
    ap.add_argument("--seed", type=int, default=SEED)
    ap.add_argument("--kinds", type=Path, default=Path(__file__).with_name("lava_kinds.json"))
    a = ap.parse_args(args)
    if a.out.exists() and any(a.out.iterdir()):
        raise SystemExit(f"import_check: {a.out} must be new or empty")
    a.out.mkdir(parents=True, exist_ok=True)
    package = a.package.resolve()
    if a.format == "ufdr":
        result = check_ufdr(package, a.out, a.seed, N_PER_KIND)
    else:
        result = check_leapp(package, a.out, a.kinds)
    result = {
        "import_check_version": VERSION,
        "seed": a.seed if a.format == "ufdr" else None,
        "seed_is_preregistered": a.seed == SEED,
        "n_per_kind": N_PER_KIND,
        "fields": FIELDS,
        "package_name": package.name,
        **result,
        "pass": bool(result["i1"]["pass"]) and result["i2"]["pass"] is not False,
    }
    (a.out / "result.json").write_text(json.dumps(result, indent=1, sort_keys=True) + "\n", "utf-8")
    print(json.dumps({k: result[k] for k in ("format", "pass")} | {
        "i1": result["i1"]["pass"], "i2": result["i2"]["pass"],
        "import_seconds": result["i6"]["import_seconds"],
        "peak_memory_bytes": result["i6"]["peak_memory_bytes"]}))  # fmt: skip
    return 0 if result["pass"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
