"""Bars I1, I2 and I6 of the pre-pilot validation (baker/plans/validation-master.md, part 1) on
one public package: does Mabillon's importer store what the package holds?

- I1, counts: for each record type, the records a plain reader finds equal the records the
  importer read, and every one read is either stored or listed by the importer with a reason
  this check can explain: a record repeating an earlier record's model id (found here from the
  plain rows), or a message held twice (each listed copy must say what the message kept says:
  text byte for byte, app, sender, recipients, direction, attachment names and record state,
  times within two seconds; the copy not stored, the message kept stored). It also checks
  which records, by locator, and the messages embedded in a kept message that the importer
  stores as rows of their own (`/Embedded[n]`), worked out from the plain rows. The phone's own
  UserAccount records are counted the same way (read, imported, skipped only for having no
  identifier); a Chat record is not counted, since it becomes a thread whose app is checked on
  every sampled message in it. The stored rows also equal the counts the import logged in its
  row digest (`import.rows`, core/ingest/rows_digest.py), and every table the digest logged
  still hashes as logged. A record under an earlier one's model id is left out only when it
  says nothing the earlier one does not (rules.says); one that says anything else must be stored
  too, flagged, and listed with the first, or I1 fails (`repeats_that_say_something_else`).
  Record types the importer does not read are counted (`types_read_here_not_imported`), a fact
  and never a failure.
- I2, fields: each kind's records (messages, calls, contacts) in a seeded order drawn from the
  plain reader's rows and written to sample.json before any stored row is read; the check walks
  that order until N_PER_KIND records of the kind are compared field by field (all when fewer),
  each field (FIELDS) against what the plain row says it should be
  (eval/validation/import_rules.py). A repeat or a listed copy met on the way is checked as not
  stored and does not count toward N_PER_KIND. Per kind and field the result gives checked,
  right, wrong and not checked; a field is met only when it was checked on every record compared
  and none was wrong, so a field the rules could not work out never passes quietly.
  Beside the sample, `i2.every_row` compares every stored record on the same fields, and every
  embedded message, thread (its records, app and title) and account (its name, and whether it is
  the phone's own) (eval/validation/import_whole.py), the file's own row and its phone's, and
  that the log holds an import's entries alone (eval/validation/import_file.py); I2 passes only
  when all do. An account
  marked the owner's only where the rules restate no outcome is counted
  (`may_be_the_phones_own`), not judged.
- I6, size: the import runs first, in a process of its own, timed, with its peak memory read
  from the operating system, and the machine's memory recorded.

Common-mode limit (COMMON_MODE_LIMIT): import_rules.py restates the importer's documented
mapping and was written by the importer's author, so one misreading can sit on both sides. The
scored run therefore also has a person read HAND_READ records per package (sample.json's
hand_read) straight from report.xml, every field, without import_rules.py
(eval/validation/IMPORT_CHECK_RUN.md).

A LEAPP package (the zip of iLEAPP or ALEAPP's LAVA output) gets I1 through
eval/validation/score_leapp.py's bar 8 (each LAVA table's dump_lava count against the records
imported from it, each skipped Google Messages copy's pair confirmed) plus the row digest and,
for every covered table, which records by locator; I2 on two samples, each with expected values
from eval/validation/leapp_rules.py, read from the LAVA database with sqlite3 alone: the phone's
own tables (SMS, MMS, iMessage, Google Messages, the call log and contacts;
`i2.phone_tables_pass`) and the app chat and call tables the importer reads (their own seeded
order; `i2.app_tables_pass`); and I6. Its verdict reads LEAPP_SCOPE and lists any other table
that stored records, with their counts; while one is listed, I2's pass is None, never a plain
pass. The result names the importer and checker versions so a run says what it measured.

The plain side: report.xml is copied out of the package with zipfile and read by
eval/validation/dump_ufdr.py in a process of its own started with `python -I` by path (any
interpreter, `--plain-python`), so it cannot import Mabillon; import_rules.py imports nothing
from core/ either. Only the import side (the import itself, reading the case database) uses
Mabillon's code.

Usage (a public package only; never a held-out or sealed one):
    python -m eval.validation.import_check ufdr <package.ufdr> <out_dir> --seed-commit <sha>
    python -m eval.validation.import_check leapp <lava.zip> <out_dir> --seed-commit <sha>
out_dir must be new or empty. It gets result.json (the verdicts), sample.json (the order and
the hand-read records, written before any stored row is read), the plain dump and the case
database. The seed is SEED_RULE: nobody can know it before the checker merges. TEST_SEED is for
tests only.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import random
import re
import shutil
import sqlite3
import subprocess
import sys
import time
import zipfile
from collections import Counter
from collections.abc import Callable, Iterable, Iterator
from contextlib import closing
from datetime import datetime
from pathlib import Path, PurePosixPath
from typing import Any

from eval.validation import import_file, leapp_rules
from eval.validation import import_rules as rules
from eval.validation import import_whole as whole

VERSION = "1.4.6"  # 1.3.0: LEAPP app chat and call tables join I1 by locator and I2
# 1.3.1: import_rules restated from the sides table (docs/ingest/sides.md)
# 1.3.2: LEAPP raw times with nothing added, and texts with the spaces at their ends
# 1.4.0: a message's service and a call's kind join I2, and a listed copy must not state another
# service than the message kept
# 1.4.1: an app's own notice with no stated direction is direction unknown (sides M11')
# 1.4.2: a call's Status "Unknown" says nothing, as a blank one does, and every Direction, Type and
# Status a call writes is read for its direction
# 1.4.3: so is a further Direction or Type with a word not read; only a listed label is skipped
# 1.4.4: a field, From or To written twice is read in full (docs/ingest/sides.md, "Written
# twice"); a sender the record marks not the owner's never makes a Status "Sent" outgoing
# 1.4.5: a message not shown as sent has no direction and no sender (sides MU), in LEAPP's tables
# too; a call LEAPP writes on several rows is one
# 1.4.6: every stored row is compared, not only the sample, and on its thread, record state,
# attachments and marks too; embedded messages, threads and accounts are checked (import_whole.py);
# of two records under one model id that say different things both must be stored and flagged;
# the types not read are counted
N_PER_KIND = 300
TEST_SEED = 20261215  # tests only; a scored run's seed comes from a merge commit
SEED_RULE = (
    "int(first 8 hex digits of the checker's merge commit on main, 16); after an importer fix,"
    " of that fix's merge commit"
)
COMMON_MODE_LIMIT = (
    "import_rules.py restates the importer's documented mapping and was written by the "
    "importer's author, so one misreading can sit on both sides; HAND_READ records per package "
    "(sample.json hand_read) are read by a person straight from report.xml, without it"
)
KINDS = ("message", "call", "contact")
# What I2 compares, per kind, for either format.
FIELDS = {
    "message": (
        "party", "direction", "time", "text", "app", "service", "thread", "state", "attachments",
        "marks", "source_ref",
    ),
    "call": ("party", "direction", "time", "duration", "app", "kind", "state", "source_ref"),
    "contact": ("party", "source_ref"),
}  # fmt: skip
MARKS = ("forwarded", "forwarded_from_raw", "sender_raw", "lang", "bookmarked")
SOURCE_ID = "checked"
HELD_TWICE_SECONDS = 2
OTHER_RECORD = "same_id_says_something_else"  # the importer's flag on the second of two records
MAX_LISTED = 50  # locators the importer lists per flag; its counts are whole
LISTED = 20  # locators listed per problem in the result
# records per package a person reads from report.xml, without import_rules.py: HAND_READ drawn
# from the seeded order, then one more for each app and kind the package holds (hand_read)
HAND_READ = 30
REPO = Path(__file__).resolve().parents[2]
DUMP = Path(__file__).with_name("dump_ufdr.py")
# Top-level model types the UFDR importer reads as records, and the table it counts them in.
UFDR_TYPES = ("Chat", "InstantMessage", "SMS", "MMS", "Call", "Contact")
EMBEDDED = "/Embedded["
# A LEAPP run's I2 covers the phone's own tables and the app tables the importer reads
# (leapp_rules.py); its verdict says so and lists any table it does not cover, and while one is
# listed it never reads as a plain I2 pass.
LEAPP_SCOPE = "LEAPP I2: phone and app tables"
# what the LEAPP plain side may raise; any of them keeps I6 and says I1 and I2 were not run
PLAIN_FAILURES = (
    SystemExit, OSError, ValueError, KeyError, TypeError, sqlite3.Error, zipfile.BadZipFile,
)  # fmt: skip


# ---------------------------------------------------------------- shared


def seed_from_commit(commit: str) -> int:
    return int(commit[:8], 16)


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
    # every table (accounts, threads, recipients... too) still counts and hashes as logged
    said = (logged or {}).get("tables", {})
    out["tables_differing"] = sorted(
        t for t in {*said, *now["tables"]} if said.get(t) != now["tables"].get(t)
    )
    out["pass"] = (
        logged is not None
        and all(v["stored"] == v["logged"] for v in out["tables"].values())
        and not out["tables_differing"]
    )
    return out


# ---------------------------------------------------------------- UFDR plain side


def _member_name(name: str) -> str:
    """A zip member's name with backslashes as slashes and no leading ./ or /."""
    return re.sub(r"^(?:\./|/)+", "", name.replace("\\", "/"))


def _report_member(z: zipfile.ZipFile) -> zipfile.ZipInfo:
    """The package's report.xml, chosen as docs/ingest/ufdr.md says: the one file so named (any
    case) nearest the top, names read with / for \\ and no leading ./ or /."""
    found = [
        i
        for i in z.infolist()
        if not i.is_dir() and PurePosixPath(_member_name(i.filename)).name.lower() == "report.xml"
    ]
    if not found:
        raise PlainReaderFailed("the package holds no report.xml")
    depth = min(_member_name(i.filename).count("/") for i in found)
    top = [i for i in found if _member_name(i.filename).count("/") == depth]
    if len(top) > 1:
        raise PlainReaderFailed("the package holds two report.xml at one level")
    return top[0]


class PlainReaderFailed(Exception):
    """The plain reader could not read the package's report.xml."""


def plain_python(python: str) -> str | None:
    """The version of the interpreter the plain reader runs on (recorded: Python 3.12's expat
    refused the 1.96 GB iOS 15 report.xml in the fidelity trace); None if it does not run."""
    try:
        done = subprocess.run(  # noqa: S603 - an interpreter the person running the check named
            [python, "-I", "-c", "import platform; print(platform.python_version())"],
            capture_output=True, text=True, check=True,
        )  # fmt: skip
    except (OSError, subprocess.CalledProcessError):
        return None
    return done.stdout.strip()


def plain_dump(
    package: Path, out: Path, python: str = sys.executable
) -> dict[str, list[dict[str, Any]]]:
    """report.xml out of the zip, read by dump_ufdr.py in an isolated process. Any failure on
    the way is PlainReaderFailed, so the run still writes its result (I6, and I1 and I2 not
    run)."""
    try:
        out.mkdir(parents=True)
        xml = out / "report.xml"
        with zipfile.ZipFile(package) as z:
            member = _report_member(z)
            with z.open(member) as src, xml.open("wb") as dst:
                shutil.copyfileobj(src, dst, 1 << 20)
        done = subprocess.run(  # noqa: S603 - this interpreter, the reader by path, isolated
            [python, "-I", str(DUMP), str(xml), str(out), "--import-check"],
            capture_output=True, text=True, check=False,
        )  # fmt: skip
        if done.returncode != 0:
            raise PlainReaderFailed(done.stderr[-4000:])
        return Plain(out, member.filename)
    except (OSError, ValueError, zipfile.BadZipFile, RuntimeError, MemoryError) as e:
        raise PlainReaderFailed(f"{type(e).__name__}: {e}") from e


RECORD_FILES = ("messages", "calls", "contacts")


class _Stream:
    """One kind's full plain rows, read from its file again each time it is walked."""

    def __init__(self, path: Path) -> None:
        self.path = path

    def __iter__(self) -> Iterator[dict[str, Any]]:
        with self.path.open(encoding="utf-8") as f:
            for line in f:
                yield json.loads(line)


class _Full:
    """The full rows by kind, as import_rules.owners() reads them: streamed, never all held."""

    def __init__(self, plain: Plain) -> None:
        self.plain = plain

    def __getitem__(self, kind: str) -> Iterable[dict[str, Any]]:
        if kind in self.plain.small:
            return self.plain.small[kind]
        return _Stream(self.plain.folder / f"{kind}.jsonl")

    def get(self, kind: str, default: Any = None) -> Iterable[dict[str, Any]]:
        return self[kind]


class Plain:
    """The plain reader's rows. A public package holds about a million records, so the full
    rows stay in their files: `rows[kind]` is each record's locator, place in the file, model
    id and embedded messages' ids (all the counts need); `full` streams whole rows; `at()`
    reads whole rows for a set of locators in one pass. Chats and accounts are few and held."""

    def __init__(self, folder: Path, member: str) -> None:
        self.folder, self.member = folder, member
        self.slim: dict[str, list[dict[str, Any]]] = {}
        for kind in RECORD_FILES:
            self.slim[kind] = [
                {k: r[k] for k in ("locator", "order", "id", "embedded") if r.get(k)}
                for r in _Stream(folder / f"{kind}.jsonl")
            ]
        self.small = {k: list(_Stream(folder / f"{k}.jsonl")) for k in ("chats", "accounts")}
        self.tagged = {r["id"]: r["path"] for r in _Stream(folder / "files.jsonl")}
        self.types: dict[str, int] = json.loads((folder / "types.json").read_text("utf-8"))
        self.about: dict[str, Any] = json.loads((folder / "about.json").read_text("utf-8"))
        self.full = _Full(self)

    def __getitem__(self, kind: str) -> list[dict[str, Any]]:
        return self.slim[kind] if kind in self.slim else self.small[kind]

    def at(self, locators: set[str]) -> dict[str, dict[str, Any]]:
        out: dict[str, dict[str, Any]] = {}
        for kind in RECORD_FILES:
            for r in self.full[kind]:
                if r["locator"] in locators:
                    out[r["locator"]] = r
        return out


def _type_of(locator: str) -> str:
    return locator.split("[", 1)[0]


def repeats(rows: Plain) -> tuple[set[str], dict[str, str]]:
    """Of the messages and calls whose model id an earlier one had, in file order: those that say
    nothing one kept does not (imported once), and those that say something else, each with the
    first record under its id (both imported, and flagged): docs/ingest/ufdr.md."""
    recs = [r for r in rows["messages"] + rows["calls"] if r.get("order") and r.get("id")]
    many = {i for i, n in Counter(r["id"] for r in recs).items() if n > 1}
    alike = sorted((r for r in recs if r["id"] in many), key=lambda r: tuple(r["order"]))
    if not alike:
        return set(), {}
    full = rows.at({r["locator"] for r in alike})
    chats = {r["locator"]: r for r in rows["chats"]}
    kept: dict[str, list[tuple[str, dict[str, Any]]]] = {}
    again: set[str] = set()
    others: dict[str, str] = {}
    for r in alike:
        loc, first = r["locator"], kept.setdefault(r["id"], [])
        said = rules.says(full[loc], _chat_of(r, chats))
        if first and not all(rules.says_more(f, said) for _loc, f in first):
            again.add(loc)
            continue
        if first:
            others[loc] = first[0][0]
        first.append((loc, said))
    return again, others


def other_record_problems(cov: dict[str, Any], others: dict[str, str]) -> list[dict[str, Any]]:
    """Two records under one model id that say different things are both stored (`want_locs` holds
    both); each second one must be flagged, and both listed as records no count may rest on."""
    listed, flagged = set(cov.get("numbered_copy_records") or []), 0
    named: set[str] = set()
    for t in cov.get("tables", []):
        flagged += (t.get("flag_counts") or {}).get(OTHER_RECORD, 0)
        named |= set((t.get("flagged_locators") or {}).get(OTHER_RECORD, []))

    def rid(loc: str) -> str:
        return f"{'call' if _type_of(loc) == 'Call' else 'msg'}:{SOURCE_ID}:{loc}"

    out: list[dict[str, Any]] = [
        {"locator": loc, "same_id_as": first, "problem": "not listed with the record it repeats"}
        for loc, first in others.items() if not {rid(loc), rid(first)} <= listed
    ]  # fmt: skip
    out += [{"locator": loc, "problem": "flagged, but it says nothing else"}
            for loc in sorted(named - set(others))]  # fmt: skip
    # the import lists the first locators of a flag, and counts them all
    if flagged != len(others) or (flagged <= MAX_LISTED and named != set(others)):
        out.append({"problem": "not each flagged", "flagged": flagged, "found": len(others),
                    "first": sorted(set(others) - named)[:LISTED]})  # fmt: skip
    return out


def draw(rows: Plain, seed: int) -> dict[str, list[str]]:
    """The sample order: per kind, every record's locator in a seeded order, from the plain rows
    alone. The check walks it until N_PER_KIND records are compared field by field (a repeat or
    a listed copy met on the way is checked as not stored and does not count toward them)."""
    return order(
        {
            "message": [r["locator"] for r in rows["messages"]],
            "call": [r["locator"] for r in rows["calls"]],
            "contact": [r["locator"] for r in rows["contacts"]],
        },
        seed,
    )


def order(pools: dict[str, Iterable[str]], seed: int, name: str = "") -> dict[str, list[str]]:
    """Per kind, the locators sorted, then in a seeded order (`name` keeps a second sample of one
    package, the LEAPP app tables', from repeating the first one's draw)."""
    out = {}
    for kind in KINDS:
        pool = sorted(pools[kind])
        # a fixed, reproducible order (a str seed is hashed with SHA-512), not a secret
        out[kind] = random.Random(f"{seed}:{name}{kind}").sample(pool, len(pool))  # noqa: S311
    return out


def hand_read(
    order: dict[str, list[str]], apps: dict[str, str] | None = None, n: int = HAND_READ
) -> list[str]:
    """The records a person reads straight from the package: the first of each kind's order,
    a third each, the rest from messages when a kind has fewer; then, for each app and kind the
    package holds (`apps`: locator -> app) that those do not reach, one record of that app drawn
    by the same seed (the earliest in the kind's seeded order, never a chat's first message as
    such: first messages are often system rows). Every defect found so far was one app's or one
    chat shape's, and one in 50 records has about even odds of escaping 30 drawn at random."""
    per = n // len(KINDS)
    picked = [loc for kind in KINDS for loc in order[kind][:per]]
    extra = [loc for loc in order["message"][per:] if loc not in picked]
    picked += extra[: n - len(picked)]
    seen = {(kind, (apps or {}).get(loc)) for kind in KINDS for loc in order[kind]
            if loc in picked}  # fmt: skip
    for kind in KINDS:
        for loc in order[kind]:
            key = (kind, (apps or {}).get(loc))
            if key not in seen:
                seen.add(key)
                picked.append(loc)
    return picked


def record_apps(rows: Plain) -> dict[str, str]:
    """Each message's and call's app as import_rules.py reads it (contacts have none)."""
    chats = {r["locator"]: r for r in rows["chats"]}
    out: dict[str, str] = {}
    for r in rows.full["messages"]:
        out[r["locator"]] = rules.message_app(r, _chat_of(r, chats))
    for r in rows.full["calls"]:
        out[r["locator"]] = rules.text(r.get("fields") or {}, "source") or "unknown"
    return out


# ---------------------------------------------------------------- UFDR I1


def _holds_the_import(conn: sqlite3.Connection) -> None:
    """The case holds the file under the id it was imported as, or there is nothing to compare."""
    for table, key in (("sources", "id"), ("source_coverage", "source_id")):
        if not conn.execute(f"SELECT 1 FROM {table} WHERE {key} = ?", (SOURCE_ID,)).fetchone():  # noqa: S608
            raise SystemExit(f"import_check: the case's {table} table has no row for the import")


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


def _stored_locators(conn: sqlite3.Connection) -> set[str]:
    """Every stored message (not an embedded copy), call and contact locator."""
    out: set[str] = set()
    for t in ("messages", "calls", "contacts"):
        for (loc,) in conn.execute(
            f"SELECT DISTINCT locator FROM {t} WHERE source_id = ?",  # noqa: S608 - fixed names
            (SOURCE_ID,),
        ):
            if EMBEDDED not in loc:
                out.add(loc)
    return out


def _utc(row: dict[str, Any]) -> datetime | None:
    v = rules.time(row, rules.TS)["ts_utc"]
    return v if isinstance(v, datetime) else None


def _chat_of(row: dict[str, Any], chats: dict[str, dict[str, Any]]) -> dict[str, Any] | None:
    loc = row["locator"]
    return chats.get(loc.split("/", 1)[0]) if "/" in loc else None


def _attachment_names(row: dict[str, Any]) -> list[str | None]:
    return sorted(
        (rules.text(a.get("fields") or {}, "filename", "name") or "")
        for a in rules.model_list(row, "attachments", "attachment")
    )


def _copy_sides(want: dict[str, Any]) -> tuple:
    """A message's sender and recipients as a copy is matched (rules.copy_key)."""
    party = want["party"]
    return (
        rules.copy_key(party["sender"]),
        sorted({rules.copy_key(r) for r in party["recipients"]}, key=str),
    )


def _allowed(want: dict[str, Any]) -> set[str]:
    return {want["direction"], *want.get("alternatives", {})}


def held_twice_problems(
    held: dict[str, str],
    by_loc: dict[str, dict[str, Any]],
    chats: dict[str, dict[str, Any]],
    own: rules.Owners,
    stored: dict[str, str],
) -> list[dict[str, str]]:
    """Each copy the importer lists as held twice, checked from the plain rows: it must say
    what the message kept says (text byte for byte, app, sender, recipients, direction,
    attachment names, record state as written, times within HELD_TWICE_SECONDS). `stored`: each
    stored message's locator and direction."""
    out = []
    for copy, kept in sorted(held.items()):
        c, k = by_loc.get(copy), by_loc.get(kept)
        wc = rules.message(c, _chat_of(c, chats), own) if c is not None else {}
        wk = rules.message(k, _chat_of(k, chats), own) if k is not None else {}
        if c is None or k is None:
            why = "not a message the plain reader found"
        elif copy in stored:
            why = "the copy is stored too"
        elif kept not in stored:
            why = "the message kept is not stored"
        elif wc["text"] != wk["text"]:
            why = "the two texts differ"
        elif wc["app"] != wk["app"]:
            why = "the two apps differ"
        elif rules.NOT_CHECKED in (wc["party"], wk["party"], wc["direction"], wk["direction"]):
            why = "a sender, recipient or direction cannot be worked out"
        elif _copy_sides(wc) != _copy_sides(wk):
            why = "the senders or recipients differ"
        elif stored[kept] not in _allowed(wc) & _allowed(wk):
            # each side's direction, or any it allows when only a mark elsewhere names the
            # owner (file order can let the rules name it for one side only): the one stored
            # for the message kept must suit both
            why = "the two directions differ"
        elif rules.service_said(c) != rules.service_said(k):
            why = "the two do not say the same about their service"
        elif _attachment_names(c) != _attachment_names(k):
            why = "the attachments differ"
        elif rules.record_state(c) != rules.record_state(k):
            why = "the record states differ"
        elif (tc := _utc(c)) is None or (tk := _utc(k)) is None:
            why = "a time without an offset cannot be compared"
        elif abs((tc - tk).total_seconds()) > HELD_TWICE_SECONDS:
            why = f"more than {HELD_TWICE_SECONDS} seconds apart"
        else:
            continue
        out.append({"copy": copy, "kept": kept, "why": why})
    return out


def expected_embedded(rows: Plain, kept: set[str]) -> set[str]:
    """The `/Embedded[n]` rows the importer should store: for each chat message or standalone
    instant message it keeps, each message embedded in it (one level), numbered across all its
    embedded fields, except one whose model id a message or call read by then already had (a
    chat's messages are all read when the chat closes, so up to its own place in the file)."""
    first_at: dict[str, int] = {}  # each model id, the earliest top-level place it is read at
    for r in rows["messages"] + rows["calls"]:
        if r.get("order") and r.get("id"):
            top = r["order"][0]
            first_at[r["id"]] = min(top, first_at.get(r["id"], top))
    out: set[str] = set()
    holders = [
        r for r in rows["messages"]
        if r["locator"] in kept and _type_of(r["locator"]) in ("Chat", "InstantMessage")
        and r.get("embedded")
    ]  # fmt: skip
    for r in holders:
        top = r["order"][0]
        for n, e in enumerate(r["embedded"], 1):
            if e.get("id") and first_at.get(e["id"], top + 1) <= top:
                continue
            out.add(f"{r['locator']}{EMBEDDED}{n}]")
    return out


def _stored_embedded(conn: sqlite3.Connection) -> set[str]:
    return {
        loc for (loc,) in conn.execute(
            "SELECT locator FROM messages WHERE source_id = ?", (SOURCE_ID,))
        if EMBEDDED in loc
    }  # fmt: skip


def account_counts(rows: Plain, tables: dict[str, Any]) -> dict[str, Any]:
    """The phone's own UserAccount records: read, imported, and skipped only when they carry
    no identifier, as the plain rows say. (Chat records are not counted here: each becomes a
    thread, and a thread's app is checked on every sampled message in it.)"""
    tc = tables.get("UserAccount", {})
    accounts = rows["accounts"]
    no_ident = sorted(a["locator"] for a in accounts if rules.account_ident(a) is None)
    skipped = dict(tc.get("rows_skipped") or {})
    listed = sorted((tc.get("skipped_locators") or {}).get("account_without_identifier", []))
    row = {
        "plain": len(accounts),
        "read": tc.get("rows_read", 0),
        "imported": tc.get("rows_imported", 0),
        "without_identifier_here": len(no_ident),
        "skipped": skipped,
    }
    row["pass"] = (
        row["plain"] == row["read"]
        and row["read"] == row["imported"] + sum(skipped.values())
        and skipped.get("account_without_identifier", 0) == len(no_ident)
        and set(skipped) <= {"account_without_identifier"}
        # the importer lists a capped number of locators: each it lists has no identifier here
        and set(listed) <= set(no_ident)
    )
    return row


def ufdr_counts(
    conn: sqlite3.Connection,
    rows: Plain,
    rep: set[str],
    others: dict[str, str],
    own: rules.Owners,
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
    # which records, not only how many: every plain record but repeats and listed copies is
    # stored under its own locator, and nothing else is
    want_locs = {
        r["locator"]
        for r in rows["messages"] + rows["calls"] + rows["contacts"]
        if r["locator"] not in rep and r["locator"] not in held
    }
    got_locs = _stored_locators(conn)
    missing, extra_locs = sorted(want_locs - got_locs), sorted(got_locs - want_locs)
    listed_repeats = set()
    for t in tables.values():
        listed_repeats |= set((t.get("skipped_locators") or {}).get(
            "same_id_as_an_earlier_record", []))  # fmt: skip
    per_type: dict[str, Any] = {}
    every = not missing and not extra_locs and listed_repeats <= rep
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
    # top-level model types the file holds that the importer imports nothing from, with counts:
    # a fact beside the verdict (docs/ingest/ufdr.md lists what is read), Email say
    extra = {t: n for t, n in sorted(rows.types.items()) if t not in (*UFDR_TYPES, "UserAccount")}
    by_loc = rows.at(set(held) | set(held.values()))
    stored_locs = dict(conn.execute(
        "SELECT locator, direction FROM messages WHERE source_id = ?", (SOURCE_ID,)))  # fmt: skip
    chats = {r["locator"]: r for r in rows["chats"]}
    problems = held_twice_problems(held, by_loc, chats, own, stored_locs)
    want_emb, got_emb = expected_embedded(rows, want_locs), _stored_embedded(conn)
    emb = {
        "expected": len(want_emb),
        "stored": len(got_emb),
        "not_stored": sorted(want_emb - got_emb)[:LISTED],
        "stored_not_expected": sorted(got_emb - want_emb)[:LISTED],
        "pass": want_emb == got_emb,
    }
    acc = account_counts(rows, tables)
    unflagged = other_record_problems(cov, others)
    unflagged += [{"locator": loc, "problem": "left out as a message held twice"}
                  for loc in sorted(set(others) & set(held))]  # fmt: skip
    digest = logged_rows(conn)
    return {
        "types": per_type,
        "embedded_messages": emb,
        "accounts": acc,
        "types_read_here_not_imported": extra,
        "records_not_stored": {"count": len(missing), "first": missing[:LISTED]},
        "records_stored_not_expected": {"count": len(extra_locs), "first": extra_locs[:LISTED]},
        "repeats_listed_not_found_here": sorted(listed_repeats - rep)[:LISTED],
        "repeats_that_say_something_else": {"count": len(others), "problems": unflagged[:LISTED]},
        "held_twice_problems": problems,
        "row_digest": digest,
        "pass": every
        and not problems
        and not unflagged
        and emb["pass"]
        and acc["pass"]
        and digest["pass"],
    }


# ---------------------------------------------------------------- shapes no mapping allows


def _hits(found: list[str], explained: set[str]) -> dict[str, Any]:
    """Locators found, counted; those the package writes so counted apart; the rest listed."""
    bad = sorted(loc for loc in found if loc not in explained)
    return {"count": len(found), "written_so": len(found) - len(bad), "not_written_so": len(bad),
            "first": bad[:LISTED]}  # fmt: skip


def sweep(
    conn: sqlite3.Connection,
    written_so: Callable[[dict[str, dict[str, str]]], set[str]],
    in_scope: Callable[[str], bool] | None = None,
) -> dict[str, Any]:
    """Stored rows of a shape no mapping can make right, found from the case database alone,
    every one counted: a message whose sender is among its own recipients (the same account, or
    the same number or address written two ways on the phone's own messaging), and a call whose
    two sides are one party. A hit is explained only when the package itself writes it so
    (`written_so({kind: {locator: the stored identifier}})` gives those: imo writes one
    identifier in From and To). `in_scope` (LEAPP: the tables leapp_rules.py covers) leaves hits
    on other records counted apart, as `outside_scope`, never failing."""
    accounts = {a: (app, ident) for a, app, ident in conn.execute(
        "SELECT id, app, identifier FROM accounts WHERE source_id = ?", (SOURCE_ID,))}  # fmt: skip

    def same(a: str | None, b: str | None) -> bool:
        if a is None or b is None:
            return False
        if a == b:
            return True
        if _name_only(a) or _name_only(b):
            return False  # its identifier column holds a display name: one party only by id
        (app_a, id_a), (app_b, id_b) = accounts.get(a, ("", a)), accounts.get(b, ("", b))
        return app_a == app_b and rules.member_key(id_a, app_a) == rules.member_key(id_b, app_b)

    def ident(a: str) -> str:
        return accounts.get(a, ("", a))[1]

    msgs = {
        loc: ident(sender) for loc, sender, recip in conn.execute(
            "SELECT m.locator, m.sender_account_id, r.account_id FROM messages m"
            " JOIN message_recipients r ON r.message_id = m.id WHERE m.source_id = ?",
            (SOURCE_ID,))
        if same(sender, recip)
    }  # fmt: skip
    calls = {
        loc: ident(frm) for loc, frm, to in conn.execute(
            "SELECT locator, from_account_id, to_account_id FROM calls WHERE source_id = ?",
            (SOURCE_ID,))
        if same(frm, to)
    }  # fmt: skip
    outside = 0
    if in_scope is not None:
        outside = sum(1 for loc in [*msgs, *calls] if not in_scope(loc))
        msgs = {loc: v for loc, v in msgs.items() if in_scope(loc)}
        calls = {loc: v for loc, v in calls.items() if in_scope(loc)}
    explained = written_so({"message": msgs, "call": calls}) if msgs or calls else set()
    out: dict[str, Any] = {
        "messages_sender_among_recipients": _hits(sorted(msgs), explained),
        "calls_both_sides_one_party": _hits(sorted(calls), explained),
    }
    out["pass"] = all(v["not_written_so"] == 0 for v in out.values())
    if in_scope is not None:
        out["outside_scope"] = outside
    return out


def _name_only(account_id: str) -> bool:
    """An account the importer made for a party shown by name only (acct:<source>:<app>:name:
    <scope>:<name>): its identifier column holds the display name, not an identifier."""
    return account_id.split(":", 3)[-1].startswith("name:")


_NUMBER_PUNCT = re.compile(r"[\s().\-]")
_NUMBER = re.compile(r"\+?\d{10,15}")


def number_forms(conn: sqlite3.Connection, first: int = 20) -> dict[str, Any]:
    """A listed fact, never a failure: the phone numbers the import stored under more than one
    written form ('+19195550111' and '9195550111', on any apps), since a party looked up by one
    form misses rows stored under the other. A number is the identifier with spaces, brackets,
    dots and dashes removed, 10 to 15 digits after an optional '+', compared without the '+' and
    without the leading 1 of an 11-digit number."""
    forms: dict[str, dict[str, set[str]]] = {}
    for aid, app, ident in conn.execute(
        "SELECT id, app, identifier FROM accounts WHERE source_id = ? AND identifier IS NOT NULL",
        (SOURCE_ID,),
    ):
        if _name_only(aid):
            continue
        bare = _NUMBER_PUNCT.sub("", ident)
        if not _NUMBER.fullmatch(bare):
            continue
        digits = bare.lstrip("+")
        if len(digits) == 11 and digits.startswith("1"):
            digits = digits[1:]
        forms.setdefault(digits, {}).setdefault(ident, set()).add(app or "unknown")
    split = {n: f for n, f in sorted(forms.items()) if len(f) > 1}
    return {
        "count": len(split),
        "first": [
            {"number": n, "forms": {w: sorted(apps) for w, apps in sorted(f.items())}}
            for n, f in list(split.items())[:first]
        ],
    }


def _message_at(by_loc: dict[str, dict[str, Any]], loc: str) -> dict[str, Any] | None:
    """A message's plain row; for `<holder>/Embedded[n]`, the n-th message embedded in the
    holder (numbered across its embedded fields, as the importer numbers them), with the
    holder's app when it names none."""
    if EMBEDDED not in loc:
        return by_loc.get(loc)
    holder_loc, n = loc.split(EMBEDDED, 1)
    holder = by_loc.get(holder_loc)
    k = n.rstrip("]")
    inner = rules.model_list(holder, "embeddedinstantmessage") if holder else []
    if not k.isdigit() or not 1 <= int(k) <= len(inner):
        return None
    e = inner[int(k) - 1]
    fields = dict(e.get("fields") or {})
    app = rules.text(holder.get("fields") or {}, "source") if holder else None
    if rules.text(fields, "source") is None and app is not None:
        fields["Source"] = app
    return {
        "locator": loc,
        "fields": fields,
        "further": e.get("further") or {},
        "models": e.get("models") or {},
    }


def ufdr_written_so(
    rows: Plain, own: rules.Owners | None = None
) -> Callable[[dict[str, dict[str, str]]], set[str]]:
    """For a UFDR: the hits whose record itself names the stored party twice (a message's own
    To names its sender; a call's own From and To are one party), read from the plain rows of
    those records only (`own`: the phone's accounts, for the call table)."""
    apps = frozenset(a for a, _i in own.accounts) if own is not None else frozenset()
    chats = {r["locator"]: r for r in rows["chats"]}

    def twice(a: dict[str, Any] | None, b: dict[str, Any] | None, stored: str, app: str) -> bool:
        if a is None or b is None or not rules.is_sender(b, a, app):
            return False
        if a["ident"] is None:  # a name-only party: its account holds the name
            return a["name"] == stored
        return rules.member_key(a["ident"], app) == rules.member_key(stored, app)

    def so(hits: dict[str, dict[str, str]]) -> set[str]:
        # an embedded message is read from the message holding it
        by_loc = rows.at({loc.split(EMBEDDED, 1)[0] for locs in hits.values() for loc in locs})
        out: set[str] = set()
        for loc, stored in hits.get("message", {}).items():
            row = _message_at(by_loc, loc)
            if row is None:
                continue
            chat = _chat_of(row, chats)
            sender, recips, counterpart = rules._sides(row, chat)
            app = rules.message_app(row, chat)
            # recipients from the chat's members never include the sender, so any here is one
            # the record's own To names; a top-level SMS's counterpart is a receiver too
            others = recips + [p for p in counterpart if not p["owner"]][:1]
            if any(twice(sender, p, stored, app) for p in others):
                out.add(loc)
        for loc, stored in hits.get("call", {}).items():
            row = by_loc.get(loc)
            if row is None:
                continue
            f = row.get("fields") or {}
            caller, callee = rules._call_sides(row, rules.call_direction(row), apps)
            if twice(caller, callee, stored, rules.text(f, "source") or "unknown"):
                out.add(loc)
        return out

    return so


# ---------------------------------------------------------------- UFDR I2


def _instant(v: str | None) -> datetime | str | None:
    """A stored UTC time as an instant; a value that is none is kept as text (always wrong)."""
    if v is None:
        return None
    try:
        return datetime.fromisoformat(v.replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return f"not a time: {v!r}"


def _stored_at(conn: sqlite3.Connection, table: str, columns: str, loc: str) -> list[tuple]:
    """The rows stored at a locator (import_whole.index_locators)."""
    return conn.execute(
        f"SELECT {columns} FROM temp.at_locator i JOIN {table} m ON m.id = i.id"  # noqa: S608
        " WHERE i.kind = ? AND i.locator = ?",
        (table, loc),
    ).fetchall()


def _side_value(conn: sqlite3.Connection, record: str, rid: str) -> tuple[str | None, str | None]:
    """The stored service of a message or kind of a call, and the source's own word kept beside
    it (the audit reads both), None when none is stored."""
    sql = {
        "message": "SELECT service, raw FROM message_services WHERE message_id = ?",
        "call": "SELECT kind, raw FROM call_kinds WHERE call_id = ?",
    }[record]
    return conn.execute(sql, (rid,)).fetchone() or (None, None)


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
    """A value as JSON can hold it."""
    if isinstance(v, _Text):
        return v.shown()
    if isinstance(v, datetime):
        return v.isoformat()
    if isinstance(v, set | frozenset):
        return sorted((_show(x) for x in v), key=repr)
    if isinstance(v, tuple | list):
        return [_show(x) for x in v]
    if isinstance(v, dict):
        return {k: _show(x) for k, x in v.items()}
    return v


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
    conn: sqlite3.Connection,
    row: dict[str, Any],
    chat: dict[str, Any] | None,
    own: rules.Owners | None,
    sha: tuple,
    want: dict[str, Any] | None = None,
    files: whole.Files | None = None,
) -> dict[str, Any]:
    """One stored message against what the plain row says (import_rules.py), or against `want`
    when the plain side worked it out already (a LEAPP package, leapp_rules.py). `files`: the
    package's own files, for an attachment's hash (a UFDR)."""
    out: dict[str, Any] = {"right": [], "wrong": [], "not_checked": [], "notes": []}
    loc = row["locator"]
    got = _stored_at(
        conn, "messages",
        "m.id, m.source_id, m.sender_account_id, m.direction, m.ts_utc, m.ts_offset_min,"
        " m.ts_raw, m.body, (SELECT t.app FROM threads t WHERE t.id = m.thread_id), m.thread_id,"
        " m.deleted_flag, m.forwarded, m.forwarded_from_raw, m.sender_raw, m.lang, m.bookmarked",
        loc,
    )  # fmt: skip
    if len(got) != 1:
        out["wrong"].append({"field": "source_ref", "want": loc, "got": f"{len(got)} rows"})
        return out
    mid, sid, sender, direction, ts_utc, off, ts_raw, body, app, thread, state, *marks = got[0]
    if want is None:
        if own is None:
            raise ValueError("check_message: a plain row needs the owners (rules.owners)")
        want = rules.message(row, chat, own)
        want["thread"] = rules.thread(row, chat, direction)
        want["state"] = rules.state(row)
        want["marks"] = rules.marks(row, EMBEDDED in loc)
        want["attachments"] = rules.attachments(row, files.tagged if files is not None else {})
    alts = want.get("alternatives")
    if alts and direction in alts:
        # the owner only a mark elsewhere could name: any direction it allows is accepted
        want = {**want, "direction": direction, "party": alts[direction]}
        out["notes"].append("direction_owner_only_named_elsewhere")
    elif alts:
        want = {**want, "direction": set(alts)}
    _compare("source_ref", (f"msg:{SOURCE_ID}:{loc}", SOURCE_ID, sha[0]), (mid, sid, sha[1]), out)

    def shown(aid: str | None) -> str | None:
        return whole.account_shown(conn, SOURCE_ID, aid, want["app"], want["thread"]["scope"])

    recips = sorted(
        {
            # no importer read here writes a receiver's own text: any there came from nowhere
            str(shown(a)) + (f" <raw: {raw}>" if raw is not None else "")
            for a, raw in conn.execute(
                "SELECT account_id, raw FROM message_recipients WHERE message_id = ?", (mid,)
            )
        }
    )
    _compare("party", want["party"], {"sender": shown(sender), "recipients": recips}, out)
    _compare("direction", want["direction"], direction, out)
    _time_fields(want, {"ts_raw": ts_raw, "ts_utc": ts_utc, "ts_offset_min": off}, out)
    _compare("text", _Text(want["text"]), _Text(body), out)
    _compare("app", want["app"], app, out)
    _compare("service", (want["service"], want["service_word"]),
             _side_value(conn, "message", mid), out)  # fmt: skip
    _compare("thread", whole.thread_id(SOURCE_ID, want["thread"]), thread, out)
    _compare("state", want["state"], state, out)
    _compare("attachments", whole.wanted_attachments(SOURCE_ID, loc, files, want["attachments"]),
             whole.attachments_of(conn, mid), out)  # fmt: skip
    _compare("marks", want["marks"], dict(zip(MARKS, marks, strict=True)), out)
    return out


def check_call(
    conn: sqlite3.Connection,
    row: dict[str, Any],
    sha: tuple,
    want: dict[str, Any] | None = None,
    own: rules.Owners | None = None,
) -> dict[str, Any]:
    out: dict[str, Any] = {"right": [], "wrong": [], "not_checked": []}
    loc = row["locator"]
    got = _stored_at(
        conn, "calls",
        "m.id, m.source_id, m.app, m.from_account_id, m.to_account_id, m.direction, m.ts_utc,"
        " m.ts_offset_min, m.ts_raw, m.duration_s, m.deleted_flag",
        loc,
    )  # fmt: skip
    if len(got) != 1:
        out["wrong"].append({"field": "source_ref", "want": loc, "got": f"{len(got)} rows"})
        return out
    cid, sid, app, frm, to, direction, ts_utc, off, ts_raw, dur, state = got[0]
    want = {**rules.call(row, own), "state": rules.state(row)} if want is None else want

    def shown(aid: str | None) -> str | None:
        return whole.account_shown(conn, SOURCE_ID, aid, want["app"], f"row:{loc}")

    _compare("source_ref", (f"call:{SOURCE_ID}:{loc}", SOURCE_ID, sha[0]), (cid, sid, sha[1]), out)
    _compare("party", want["party"], {"caller": shown(frm), "callee": shown(to)},
             out)  # fmt: skip
    _compare("direction", want["direction"], direction, out)
    _time_fields(want, {"ts_raw": ts_raw, "ts_utc": ts_utc, "ts_offset_min": off}, out)
    # NULL and 0 stay two values: None == 0 is False
    _compare("duration", want["duration"], dur, out)
    _compare("app", want["app"], app, out)
    _compare("kind", (want["kind"], want["kind_word"]), _side_value(conn, "call", cid), out)
    _compare("state", want["state"], state, out)
    return out


def check_contact(
    conn: sqlite3.Connection, row: dict[str, Any], sha: tuple, want: dict[str, Any] | None = None
) -> dict[str, Any]:
    out: dict[str, Any] = {"right": [], "wrong": [], "not_checked": []}
    loc = row["locator"]
    got = _stored_at(conn, "contacts", "m.id, m.source_id, m.name, m.identifier", loc)
    want = rules.contact(row) if want is None else want

    def entry(r: tuple) -> tuple[int, str]:
        n = r[0].rsplit("#", 1)[1] if "#" in r[0] else ""
        return (int(n), "") if n.isdigit() else (-1, r[0])

    ids = sorted(got, key=entry)
    _compare(
        "source_ref",
        ([f"contact:{SOURCE_ID}:{loc}#{n}" for n in range(1, len(want["identifiers"]) + 1)],
         [SOURCE_ID] * len(want["identifiers"]), sha[0]),
        ([r[0] for r in ids], [r[1] for r in ids], sha[1]),
        out,
    )  # fmt: skip
    _compare(
        "party",
        {"name": [want["name"]] * len(want["identifiers"]), "identifiers": want["identifiers"]},
        {"name": [r[2] for r in ids], "identifiers": [r[3] for r in ids]},
        out,
    )
    return out


def _field_counts(records: list[dict[str, Any]], kind: str) -> dict[str, Any]:
    """Per field: checked (right or wrong), right, wrong, not checked, and whether I2 is met for
    it: every record compared had the field checked, and none was wrong."""
    compared = [r for r in records if r["outcome"] == "compared"]
    out: dict[str, Any] = {}
    for f in FIELDS[kind]:
        right = sum(f in r["right"] for r in compared)
        wrong = sum(any(w["field"].split(".")[0] == f for w in r["wrong"]) for r in compared)
        not_checked = sum(f in r["not_checked"] for r in compared)
        checked = right + wrong
        out[f] = {
            "checked": checked,
            "right": right,
            "wrong": wrong,
            "not_checked": not_checked,
            "met": wrong == 0 and checked == len(compared),
        }
    return out


def _walked(order: dict[str, list[str]], skip: dict[str, str], n: int) -> set[str]:
    """The locators the walk reaches: per kind, until n records not in `skip` are met."""
    walked: set[str] = set()
    for kind in KINDS:
        compared = 0
        for loc in order[kind]:
            if compared >= n:
                break
            walked.add(loc)
            compared += loc not in skip
    return walked


def walk(
    conn: sqlite3.Connection,
    order: dict[str, list[str]],
    skip: dict[str, str],
    compare: Callable[[str, str], dict[str, Any]],
    n: int,
) -> dict[str, Any]:
    """I2's walk, for either format: per kind, the sample order until n records are compared
    field by field by `compare(kind, locator)`. A record in `skip` (a repeat or a listed copy,
    with its outcome) is checked as not stored and does not count toward n."""
    records: list[dict[str, Any]] = []
    per_kind: dict[str, Any] = {}
    for kind in KINDS:
        mine: list[dict[str, Any]] = []
        compared = 0
        for loc in order[kind]:
            if compared >= n:
                break
            rec: dict[str, Any] = {"kind": kind, "locator": loc}
            if loc in skip:
                # imported once, under the earlier record or the message kept: never stored here
                stored = conn.execute(
                    f"SELECT COUNT(*) FROM {kind}s WHERE source_id = ? AND locator = ?",  # noqa: S608
                    (SOURCE_ID, loc),
                ).fetchone()[0]
                rec["outcome"] = skip[loc]
                rec.update(right=[], wrong=[], not_checked=[])
                _compare("source_ref", "not stored", "stored" if stored else "not stored", rec)
            else:
                rec.update(compare(kind, loc))
                rec["outcome"] = "compared"
                compared += 1
            mine.append(rec)
        fields = _field_counts(mine, kind)
        listed = [r for r in mine if r["outcome"] != "compared"]
        per_kind[kind] = {
            "records_in_package": len(order[kind]),
            "compared": compared,
            "required": n,
            "repeats_and_copies_met": len(listed),
            "repeats_and_copies_wrong": sum(bool(r["wrong"]) for r in listed),
            "notes": dict(Counter(n for r in mine for n in r.get("notes", []))),
            "fields": fields,
            # fewer than n comparable records: all of them were compared
            "met": all(v["met"] for v in fields.values())
            and not any(r["wrong"] for r in listed)
            and (compared == n or compared + len(listed) == len(order[kind])),
        }
        records += mine
    wrong = sum(bool(r["wrong"]) for r in records)
    return {
        "per_kind": per_kind,
        "wrong_records": wrong,
        "not_met": sorted(
            f"{k}.{f}" for k, v in per_kind.items() for f, c in v["fields"].items() if not c["met"]
        ),
        "records": records,
        "pass": all(v["met"] for v in per_kind.values()),
    }


def _shas(conn: sqlite3.Connection, sha: str) -> tuple[str, str]:
    """source_ref's last part: the file's SHA-256 and the one the source row stored."""
    (stored_sha,) = conn.execute("SELECT sha256 FROM sources WHERE id = ?", (SOURCE_ID,)).fetchone()
    return sha, stored_sha


def ufdr_whole(
    conn: sqlite3.Connection,
    rows: Plain,
    skip: set[str],
    own: rules.Owners,
    sha: str,
    files: whole.Files,
    file_name: str,
) -> dict[str, Any]:
    """Every record the import should store, compared on every field, the messages embedded in
    them, every thread and account (import_whole.py), and the file and its phone
    (import_file.py)."""
    shas = _shas(conn, sha)
    chats = {r["locator"]: r for r in rows["chats"]}

    def kept(kind: str) -> Iterator[dict[str, Any]]:
        return (r for r in rows.full[kind] if r["locator"] not in skip)

    def message(row: dict[str, Any], chat: dict[str, Any] | None) -> dict[str, Any]:
        return check_message(conn, row, chat, own, shas, files=files)

    holders = (
        (r, _chat_of(r, chats)) for r in kept("messages")
        if r.get("embedded") and not rules.is_top_sms(r)
    )  # fmt: skip
    out: dict[str, Any] = whole.every_row(
        {
            "message": ((r["locator"], lambda r=r: message(r, _chat_of(r, chats)))
                        for r in kept("messages")),
            "embedded message": ((loc, lambda r=r, c=c: message(r, c)) for loc, r, c in
                                 whole.embedded_rows(holders, _stored_embedded(conn))),
            "call": ((r["locator"], lambda r=r: check_call(conn, r, shas, own=own))
                     for r in kept("calls")),
            "contact": ((r["locator"], lambda r=r: check_contact(conn, r, shas))
                        for r in kept("contacts")),
        }
    )  # fmt: skip
    # what a thread or an account points to, read in one pass
    points = {loc for t in ("threads", "accounts") for (loc,) in conn.execute(
        f"SELECT locator FROM {t} WHERE source_id = ?", (SOURCE_ID,))}  # noqa: S608  # fmt: skip
    at = rows.at({loc.split(EMBEDDED, 1)[0] for loc in points})
    at |= {a["locator"]: a for a in rows["accounts"]}
    # an embedded message can open a thread of its own: another app's, or its holder's parties'
    inside = {loc: (r, c) for loc, r, c in whole.embedded_rows(
        ((at[h], _chat_of(at[h], chats)) for h in sorted(
            {loc.split(EMBEDDED, 1)[0] for loc in points if EMBEDDED in loc} & set(at))),
        points)}  # fmt: skip
    directions = dict(conn.execute(
        "SELECT locator, direction FROM messages WHERE source_id = ?", (SOURCE_ID,)))  # fmt: skip

    def thread(loc: str) -> dict[str, str | None] | None:
        row, chat = inside.get(loc) or (at.get(loc), None)
        if row is None or _type_of(loc) in ("Call", "Contact", "UserAccount"):
            return None
        chat = chat or _chat_of(row, chats)
        # a copy held twice, in a thread it alone made, has no stored direction
        way = directions.get(loc) or rules.message(row, chat, own)["direction"]
        return rules.thread(row, chat, way)

    everywhere: dict[str, set[str]] = {}

    def place(loc: str) -> tuple[str, str] | None:
        """The app of the record at `loc`, and the scope of a party it knows by name alone."""
        row = at.get(loc)
        if row is not None and _type_of(loc) == "UserAccount":
            return rules.text(row.get("fields") or {}, "source") or "unknown", ""
        if row is not None and _type_of(loc) == "Call":
            return rules.call(row, own)["app"], f"row:{loc}"
        held = thread(loc)
        return (str(held["app"]), str(held["scope"])) if held else None

    def names(loc: str, ident: str, alone: bool) -> set[str | None]:
        row = at.get(loc.split(EMBEDDED, 1)[0])
        if row is None:
            return set()
        if alone:
            return {ident} & rules.names_alone(row, _chat_of(row, chats))
        if _type_of(loc) == "UserAccount":
            said = {rules.text(row.get("fields") or {}, "name")}
        else:
            said = rules.names_beside(row, _chat_of(row, chats), ident)
        if None not in said:
            return said
        # written there with no name: none, or the first a later record gives it
        if not everywhere:
            everywhere[""] = set()
            for m in (*rows.full["messages"], *rows.full["calls"], *chats.values()):
                for i, n in rules.named_parties(m):
                    everywhere.setdefault(i, set()).add(n)
        return said | everywhere.get(ident, set())

    def owned(app: str, ident: str) -> bool | None:
        if own.known((rules.slug(app), ident)):
            return True
        return None if ident in own.anywhere else False

    out["threads"] = whole.thread_problems(conn, SOURCE_ID, thread, skip)
    out["accounts"] = whole.account_problems(conn, SOURCE_ID, place, names, owned)
    out["rows of no record"] = whole.orphans(conn, SOURCE_ID)
    facts = import_file.ufdr_facts(rows.about, file_name)
    out["the file and its phone"] = import_file.compare(conn, SOURCE_ID, sha, facts)
    out["pass"] = all(v["pass"] for v in out.values())
    return out


def ufdr_sample(
    conn: sqlite3.Connection,
    rows: Plain,
    order: dict[str, list[str]],
    rep: set[str],
    own: rules.Owners,
    sha: str,
    files: whole.Files,
    n: int = N_PER_KIND,
) -> dict[str, Any]:
    cov = _coverage(conn)
    held: dict[str, str] = (cov.get("ufdr") or {}).get("held_twice") or {}
    skip = {loc: "held_twice" for loc in held} | {loc: "repeat" for loc in rep}
    shas = _shas(conn, sha)
    # the whole rows of the records the walk reaches, read in one pass (rows.at)
    by_loc = rows.at(_walked(order, skip, n))
    chats = {r["locator"]: r for r in rows["chats"]}

    def compare(kind: str, loc: str) -> dict[str, Any]:
        row = by_loc[loc]
        if kind == "message":
            return check_message(conn, row, _chat_of(row, chats), own, shas, files=files)
        if kind == "call":
            return check_call(conn, row, shas, own=own)
        return check_contact(conn, row, shas)

    return walk(conn, order, skip, compare, n)


def check_ufdr(
    package: Path,
    out: Path,
    seed: int,
    n: int = N_PER_KIND,
    after_import: Callable[[Path, dict[str, list[str]]], None] | None = None,
    python: str = sys.executable,
) -> dict[str, Any]:
    """I1, I2 and I6 on one UFDR. `after_import` (tests only) changes the case database before
    it is compared, to show a planted fault is caught."""
    out = out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    sha = sha256(package)
    db = out / "case.db"
    # first, while this process holds nothing large: the child's peak memory can include its
    # parent's on Linux (ru_maxrss survives fork and exec)
    i6 = run_import("ufdr", package, db)
    try:
        rows = plain_dump(package, out / "plain", python)
    except PlainReaderFailed as e:
        # I1 and I2 not run; never measured another way. I6 stands.
        why = {"pass": None, "not_run": f"the plain reader failed: {e}"}
        return {
            "format": "ufdr", "package_sha256": sha, "importer_version": None,
            "plain_python": plain_python(python), "i1": why, "i2": dict(why), "i6": i6,
        }  # fmt: skip
    rep, others = repeats(rows)
    order = draw(rows, seed)
    (out / "sample.json").write_text(
        json.dumps({"package_sha256": sha, "seed": seed, "n_per_kind": n, "order": order,
                    "hand_read": hand_read(order, record_apps(rows))}, indent=1) + "\n",
        "utf-8",
    )  # fmt: skip
    if after_import is not None:
        after_import(db, order)
    with closing(sqlite3.connect(f"{db.as_uri()}?mode=ro", uri=True)) as conn:
        _holds_the_import(conn)
        whole.index_locators(conn, SOURCE_ID)
        held = (_coverage(conn).get("ufdr") or {}).get("held_twice") or {}
        # marks on repeats and listed copies are never the importer's (it takes them back)
        own = rules.owners(rows.full, frozenset(rep) | frozenset(held))
        i1 = ufdr_counts(conn, rows, rep, others, own)
        with closing(whole.Files(package, rows.tagged)) as files:
            i2 = ufdr_sample(conn, rows, order, rep, own, sha, files, n)
            i2["every_row"] = ufdr_whole(conn, rows, rep | set(held), own, sha, files, package.name)
        # shapes no mapping can make right, over every stored row: part of I2, so a sampled
        # field check can never pass with one of them in the case
        i2["sweep"] = sweep(conn, ufdr_written_so(rows, own))
        i2["pass"] = i2["pass"] and i2["sweep"]["pass"] and i2["every_row"]["pass"]
        i2["number_forms"] = number_forms(conn)  # a fact for the reader, not part of the pass
        version = _coverage(conn).get("importer_version")
    return {"format": "ufdr", "package_sha256": sha, "importer_version": version,
            "plain_python": plain_python(python), "i1": i1, "i2": i2, "i6": i6,
            "plain_report_member": rows.member}  # fmt: skip


# ---------------------------------------------------------------- LEAPP


def leapp_copies(conn: sqlite3.Connection, confirmed: dict[str, Any]) -> dict[str, str]:
    """The Google Messages messages the importer skipped as copies of an SMS or MMS and whose
    pair the plain rows confirm (score_leapp.confirm_skipped): locator -> the one kept. A
    skipped one not confirmed fails I1 there, and is compared here like any other record."""
    from eval.validation import score_leapp

    bad = {p.get("locator") for p in confirmed["not_confirmed"]}
    return {
        s["locator"]: str(s.get("same_as"))
        for s in score_leapp.skipped_rows(conn, SOURCE_ID)
        if isinstance(s.get("locator"), str) and s["locator"] not in bad
    }


def _stored_by_table(conn: sqlite3.Connection) -> dict[str, Counter[str]]:
    """Stored records per LEAPP table (a locator's part before its first '/'), per kind."""
    out: dict[str, Counter[str]] = {}
    for kind in KINDS:
        for (loc,) in conn.execute(
            f"SELECT DISTINCT locator FROM {kind}s WHERE source_id = ?",  # noqa: S608
            (SOURCE_ID,),
        ):
            out.setdefault(leapp_rules.covered_table(loc), Counter())[kind] += 1
    return out


def leapp_wants(phone: dict[str, Any]) -> dict[str, dict[str, dict[str, Any]]]:
    """Every covered table's records, phone and app tables alike: kind -> locator -> want."""
    return {k: {**phone["records"][k], **phone["app_records"][k]} for k in KINDS}


def leapp_locators(
    conn: sqlite3.Connection, phone: dict[str, Any], copies: dict[str, str]
) -> dict[str, Any]:
    """I1 by locator and kind for every covered table (the phone's own and the app tables):
    every record leapp_rules.py works out from them is stored under its own locator, as its own
    kind (a Telegram call notice as a call), but a confirmed copy, and nothing else from those
    tables is. A table the importer does not read (lacking a column it needs) stores none."""
    covered = set(phone["tables"])
    want = {(k, loc) for k, recs in leapp_wants(phone).items() for loc in recs
            if loc not in copies}  # fmt: skip
    got = set()
    for kind in KINDS:
        for (loc,) in conn.execute(
            f"SELECT DISTINCT locator FROM {kind}s WHERE source_id = ?",  # noqa: S608
            (SOURCE_ID,),
        ):
            if EMBEDDED not in loc and leapp_rules.covered_table(loc) in covered:
                got.add((kind, loc))
    other_kind = {loc for _k, loc in want - got} & {loc for _k, loc in got - want}
    missing = sorted({loc for _k, loc in want - got} - other_kind)
    extra = sorted({loc for _k, loc in got - want} - other_kind)
    kinds = sorted(other_kind)
    return {
        "tables": phone["tables"],
        "records_not_stored": {"count": len(missing), "first": missing[:LISTED]},
        "records_stored_not_expected": {"count": len(extra), "first": extra[:LISTED]},
        "records_stored_as_another_kind": {"count": len(kinds), "first": kinds[:LISTED]},
        "pass": not missing and not extra and not kinds,
    }


def not_covered(conn: sqlite3.Connection, phone: dict[str, Any]) -> dict[str, dict[str, int]]:
    """The records stored from tables leapp_rules.py does not cover, per table and kind: the
    scope note a LEAPP verdict carries (none while the rules cover every table the importer
    reads)."""
    covered = set(phone["tables"])
    return {t: dict(c) for t, c in sorted(_stored_by_table(conn).items()) if t not in covered}


def leapp_sample(
    conn: sqlite3.Connection,
    phone: dict[str, Any],
    order: dict[str, list[str]],
    copies: dict[str, str],
    sha: str,
    n: int = N_PER_KIND,
) -> dict[str, Any]:
    """One walk of a LEAPP sample order (the phone tables' or the app tables')."""
    shas = _shas(conn, sha)
    want = leapp_wants(phone)

    def compare(kind: str, loc: str) -> dict[str, Any]:
        row = {"locator": loc}
        if kind == "message":
            return check_message(conn, row, None, None, shas, want=want[kind][loc])
        if kind == "call":
            return check_call(conn, row, shas, want=want[kind][loc])
        return check_contact(conn, row, shas, want=want[kind][loc])

    return walk(conn, order, {loc: "copy_skipped" for loc in copies}, compare, n)


def leapp_whole(
    conn: sqlite3.Connection,
    phone: dict[str, Any],
    copies: dict[str, str],
    sha: str,
    facts: import_file.Facts,
) -> dict[str, dict[str, Any]]:
    """The same over a LEAPP package's covered tables, one result per group ("phone", "app");
    threads and accounts by the record they point to; the file and its phone (import_file.py) with
    the phone's own tables. A record of a table the rules do not cover
    is `not_covered`'s to list."""
    shas = _shas(conn, sha)
    out: dict[str, dict[str, Any]] = {}
    for group, recs in GROUPS.items():
        want = {k: {loc: w for loc, w in v.items() if loc not in copies}
                for k, v in phone[recs].items()}  # fmt: skip

        def message(loc: str, w: dict[str, Any]) -> dict[str, Any]:
            return check_message(conn, {"locator": loc}, None, None, shas, want=w)

        out[group] = whole.every_row(
            {
                "message": ((loc, lambda loc=loc, w=w: message(loc, w))
                            for loc, w in want["message"].items()),
                "call": ((loc, lambda loc=loc, w=w: check_call(
                    conn, {"locator": loc}, shas, want=w)) for loc, w in want["call"].items()),
                "contact": ((loc, lambda loc=loc, w=w: check_contact(
                    conn, {"locator": loc}, shas, want=w)) for loc, w in want["contact"].items()),
            }
        )  # fmt: skip
        out[group]["pass"] = all(v["pass"] for v in out[group].values())
    wants = leapp_wants(phone)
    stored = [w for k in ("message", "call") for loc, w in wants[k].items() if loc not in copies]
    own = {(w["app"], w["owner"]) for w in stored if w["owner"]}
    others = {(w["app"], p) for w in stored if w["direction"] in ("incoming", "missed")
              for p in (w["party"].get("sender"), w["party"].get("caller"))}  # fmt: skip
    others |= {(w["app"], p) for w in stored if w["direction"] == "outgoing"
               for p in (*w["party"].get("recipients", ()), w["party"].get("callee"))}  # fmt: skip
    may = {(w["app"], w.get("may_own")) for w in stored} - others - own

    def owned(app: str, ident: str) -> bool | None:
        return True if (app, ident) in own else None if (app, ident) in may else False

    covered = set(phone["tables"])

    def thread(loc: str) -> dict[str, str | None] | None:
        want = wants["message"].get(loc)
        return want["thread"] if want else None

    out["phone"]["threads"] = whole.thread_problems(
        conn, SOURCE_ID, thread, set(copies), lambda loc: leapp_rules.covered_table(loc) in covered
    )

    # only an app chat's table writes a name beside a party's id: any other name stored beside one
    # came from nowhere
    def names(loc: str, ident: str, alone: bool) -> set[str | None]:
        want = wants["message"].get(loc) or wants["call"].get(loc)
        if want is None or alone:  # a party LEAPP writes no id for has no account
            return set()
        party = want["party"]
        sides = {party.get(k) for k in ("sender", "caller", "callee")} | {want["owner"]}
        said = sides | {*party.get("recipients", ()), *want.get("names", ())}
        if want["direction"] == "unknown" or not any(party.values()):
            # one whose side is not stored (a draft's From) is still the record's own word
            said |= phone["mentions"].get(loc, set())
        if ident not in said:
            return set()  # the record it points to does not name it
        return {want.get("names", {}).get(ident)}

    def place(loc: str) -> tuple[str, str] | None:
        want = wants["message"].get(loc) or wants["call"].get(loc)
        return (want["app"], want["thread"]["scope"] if "thread" in want else "") if want else None

    out["phone"]["accounts"] = whole.account_problems(
        conn, SOURCE_ID, place, names, owned,
        lambda loc: leapp_rules.covered_table(loc) in covered,
    )  # fmt: skip
    out["phone"]["rows of no record"] = whole.orphans(conn, SOURCE_ID)
    out["phone"]["the file and its phone"] = import_file.compare(conn, SOURCE_ID, sha, facts)
    out["phone"]["pass"] = all(v["pass"] for k, v in out["phone"].items() if k != "pass")
    return out


def leapp_apps(phone: dict[str, Any]) -> dict[str, str]:
    """Each covered record's app, for the hand read's one record per app and kind."""
    return {loc: str(want.get("app") or "unknown") for recs in leapp_wants(phone).values()
            for loc, want in recs.items()}  # fmt: skip


GROUPS = {"phone": "records", "app": "app_records"}  # a LEAPP package's two samples


def hand_read_reach(to_read: list[str], phone: dict[str, Any]) -> dict[str, Any]:
    """Whether the hand read reaches every app and kind the covered tables hold: it is the only
    guard against leapp_rules.py sharing the importer's reading of a table."""
    chosen = set(to_read)
    held, read = set(), set()
    for kind, recs in leapp_wants(phone).items():
        for loc, want in recs.items():
            pair = (kind, str(want.get("app") or "unknown"))
            held.add(pair)
            if loc in chosen:
                read.add(pair)
    missed = sorted(f"{app} {kind}s" for kind, app in held - read)
    return {"records": len(chosen), "apps_and_kinds": len(held),
            "apps_and_kinds_not_read": missed, "every_app_and_kind": not missed}  # fmt: skip


def leapp_not_imported(payload: dict[str, Any]) -> dict[str, Any]:
    """The LEAPP tables the importer does not import, from its own coverage: a coverage fact
    listed beside the verdict, never part of I2 (I2 checks the records that were imported)."""
    rows = [t for t in payload.get("not_imported") or [] if isinstance(t, dict)]
    holding = [t for t in rows if t.get("may_hold_records")]
    return {"count": len(rows), "may_hold_records": len(holding),
            "first": [{"table": t.get("table") or t.get("name"), "records": t.get("records"),
                       "reason": t.get("reason")} for t in holding[:LISTED]]}  # fmt: skip


def leapp_hand_read(phone_order: dict[str, list[str]], app_order: dict[str, list[str]],
                    apps: dict[str, str]) -> list[str]:  # fmt: skip
    """The hand read over both samples: HAND_READ from the phone tables' order (the app tables'
    when a kind has too few), then one record per app and kind, the earliest in its order, so
    every app table met is read by a person at least once per kind."""
    return hand_read({k: phone_order[k] + app_order[k] for k in KINDS}, apps)


def leapp_written_so(phone: dict[str, Any]) -> Callable[[dict[str, dict[str, str]]], set[str]]:
    """For a LEAPP zip: the sweep's hits the LAVA row itself writes so, as leapp_rules reads it
    (a call whose number is the phone's own on both sides, or an app call whose other party is
    the owner's own id). A message never is: the rules drop a receiver that is the sender, and
    an app chat message names no receiver."""

    def twice(hits: dict[str, dict[str, str]]) -> set[str]:
        calls = leapp_wants(phone)["call"]
        out = set()
        for loc in hits.get("call", {}):
            party = (calls.get(loc) or {}).get("party") or {}
            if party.get("caller") is not None and party.get("caller") == party.get("callee"):
                out.add(loc)
        return out

    return twice


def check_leapp(
    package: Path,
    out: Path,
    kinds_path: Path,
    seed: int,
    n: int = N_PER_KIND,
    after_import: Callable[[Path, dict[str, list[str]]], None] | None = None,
) -> dict[str, Any]:
    """I1, I2 (the phone's own tables and the app tables, two samples: LEAPP_SCOPE) and I6 on
    one LEAPP zip."""
    from eval.validation import dump_lava, score_leapp

    if not package.is_file():
        raise SystemExit("import_check: give the LEAPP output as the zip the importer reads")
    out = out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    sha = sha256(package)
    db = out / "case.db"
    i6 = run_import("leapp", package, db)  # first, as for a UFDR
    folder = out / "lava"
    try:
        # the plain side: any failure keeps the timing and says I1 and I2 were not run
        folder.mkdir()
        score_leapp._extract(package, folder)
        kinds, kinds_sha = score_leapp.load_kinds(kinds_path)
        reader = dump_lava.read(folder, kinds)
        lava_phone = score_leapp.LavaPhone(
            SOURCE_ID, folder, sha, reader, {dump_lava.fold(t): s for t, s in kinds.items()},
            kinds_sha,
        )  # fmt: skip
        phone = leapp_rules.package_records(folder)
        facts = import_file.leapp_facts(import_file.leapp_about(folder, package), package.name)
    except PLAIN_FAILURES as e:
        why = {"pass": None, "not_run": f"the plain reader failed: {type(e).__name__}: {e}"}
        return {"format": "leapp", "package_sha256": sha, "importer_version": None, "i6": i6,
                "i1": why, "i2": {**why, "scope": LEAPP_SCOPE}}  # fmt: skip
    sample_order = order(phone["records"], seed)
    app_order = order(phone["app_records"], seed, "app:")
    apps = leapp_apps(phone)
    to_read = leapp_hand_read(sample_order, app_order, apps)
    (out / "sample.json").write_text(
        json.dumps({"package_sha256": sha, "seed": seed, "n_per_kind": n, "scope": LEAPP_SCOPE,
                    "order": sample_order, "app_order": app_order, "hand_read": to_read},
                   indent=1)
        + "\n",
        "utf-8",
    )  # fmt: skip
    if after_import is not None:
        after_import(db, {k: sample_order[k] + app_order[k] for k in KINDS})
    with closing(sqlite3.connect(f"{db.as_uri()}?mode=ro", uri=True)) as conn:
        _holds_the_import(conn)
        whole.index_locators(conn, SOURCE_ID)
        confirmed = score_leapp.confirm_skipped(conn, lava_phone)
        bar8 = score_leapp.import_counts(conn, {SOURCE_ID: lava_phone}, {SOURCE_ID: confirmed})
        copies = leapp_copies(conn, confirmed)
        by_loc = leapp_locators(conn, phone, copies)
        digest = logged_rows(conn)
        i2 = leapp_sample(conn, phone, sample_order, copies, sha, n)
        apps_i2 = leapp_sample(conn, phone, app_order, {}, sha, n)
        every = leapp_whole(conn, phone, copies, sha, facts)
        uncovered = not_covered(conn, phone)
        wants = leapp_wants(phone)
        written_so = leapp_written_so(phone)
        swept = sweep(conn, written_so, lambda loc: any(loc in wants[k] for k in KINDS))
        # each group's own hits, so a hit in an app table never fails the phone tables
        by_group = {g: sweep(conn, written_so, lambda loc, r=phone[recs]: any(
            loc in r[k] for k in KINDS)) for g, recs in GROUPS.items()}  # fmt: skip
        unread = leapp_not_imported(_coverage(conn))
        forms = number_forms(conn)
        (version,) = conn.execute(
            "SELECT importer_version FROM source_coverage WHERE source_id = ?", (SOURCE_ID,)
        ).fetchone()
    i1 = {
        "tables": bar8["phones"][SOURCE_ID],
        "phone_tables_by_locator": by_loc,
        "row_digest": digest,
        "pass": bar8["pass"] and digest["pass"] and by_loc["pass"],
    }
    phone_pass = i2.pop("pass") and by_group["phone"]["pass"] and every["phone"]["pass"]
    app_pass = apps_i2["pass"] and by_group["app"]["pass"] and every["app"]["pass"]
    read = hand_read_reach(to_read, phone)
    # never a plain I2 pass while a table that stored records is not covered; and a hand read
    # that misses an app and kind the package holds fails, since it is the only guard against
    # leapp_rules.py sharing the importer's reading
    both = bool(phone_pass and app_pass and read["every_app_and_kind"])
    i2 = {**i2, "scope": LEAPP_SCOPE, "phone_tables_pass": phone_pass,
          "app_tables_pass": app_pass, "app_tables": apps_i2,
          # None only for a pass with a table not covered; a failure is False whatever is left
          # out (Claude review on #324)
          "pass": (None if uncovered else True) if both else False, "hand_read": read,
          "not_covered": uncovered, "sweep": swept, "every_row": every,
          "sweep_by_group": {g: {k: v for k, v in r.items() if k != "outside_scope"}
                             for g, r in by_group.items()},
          "number_forms": forms, "not_imported_by_importer": unread}  # fmt: skip
    return {"format": "leapp", "package_sha256": sha, "importer_version": version,
            "tool": phone["tool"], "i1": i1, "i2": i2, "i6": i6}  # fmt: skip


def leapp_verdict(result: dict[str, Any]) -> str:
    """'LEAPP I2: phone and app tables; pass (...)', naming how many app table records the
    second sample compared and every table I2 does not cover, with its records; while one is
    listed the words say the pass is on the covered tables only."""
    i1, i2 = result["i1"], result["i2"]

    def said(ok: object) -> str:
        return "pass" if ok else "fail"

    app = i2["app_tables"]["per_kind"]
    held = sum(v["records_in_package"] for v in app.values())
    compared = sum(v["compared"] for v in app.values())
    words = said(
        i1["pass"]
        and i2["phone_tables_pass"]
        and i2["app_tables_pass"]
        and i2["hand_read"]["every_app_and_kind"]
    )
    if i2["not_covered"]:
        words += " on the covered tables only"
    parts = [
        f"I1 {said(i1['pass'])}",
        f"I2 on the phone's own tables {said(i2['phone_tables_pass'])}",
        f"I2 on the app tables {said(i2['app_tables_pass'])} ({compared} of {held} records"
        " compared)",
    ]
    gaps = ", ".join(
        f"{t} ({', '.join(f'{c} {k}s' for k, c in sorted(kinds.items()))})"
        for t, kinds in i2["not_covered"].items()
    )
    reach = i2["hand_read"]
    if not reach["every_app_and_kind"]:
        parts.append(f"hand read misses {', '.join(reach['apps_and_kinds_not_read'])}")
    unread = i2["not_imported_by_importer"]
    return (f"{LEAPP_SCOPE}; {words} ({'; '.join(parts)}); not covered by I2: "
            f"{gaps or 'none (no other table stored records)'}; beside I2, LEAPP tables the"
            f" importer does not import: {unread['count']} ({unread['may_hold_records']} may"
            " hold records)")  # fmt: skip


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
    seed = ap.add_mutually_exclusive_group()
    seed.add_argument("--seed-commit", help="the merge commit the seed is read from (scored run)")
    seed.add_argument("--seed", type=int, help="a seed given as a number (tests, trials)")
    ap.add_argument("--plain-python", default=sys.executable,
                    help="the interpreter the plain reader runs on")  # fmt: skip
    ap.add_argument("--kinds", type=Path, default=Path(__file__).with_name("lava_kinds.json"))
    a = ap.parse_args(args)
    out = a.out.resolve()
    if out.exists() and any(out.iterdir()):
        raise SystemExit(f"import_check: {out} must be new or empty")
    package = a.package.resolve()
    if a.seed_commit is None and a.seed is None:
        raise SystemExit("import_check: a check needs --seed-commit (or --seed)")
    if a.seed_commit is not None:
        if not re.fullmatch(r"[0-9a-f]{8,40}", a.seed_commit):
            raise SystemExit("import_check: --seed-commit takes a commit's hex id")
        seed_value = seed_from_commit(a.seed_commit)
    else:
        seed_value = a.seed
    out.mkdir(parents=True, exist_ok=True)
    not_run: str | None
    if a.format == "ufdr":
        result = check_ufdr(package, out, seed_value, python=a.plain_python)
        passed = bool(result["i1"]["pass"]) and bool(result["i2"]["pass"])
        not_run = result["i1"].get("not_run")
        verdict = f"I6 only; I1 and I2 not run: {not_run}" if not_run else (
            "pass" if passed else "fail")  # fmt: skip
    else:
        result = check_leapp(package, out, a.kinds, seed_value)
        # on the covered tables: the result's pass is None while any stored table is not
        i2 = result["i2"]
        passed = bool(result["i1"]["pass"]) and bool(
            i2.get("phone_tables_pass")
            and i2.get("app_tables_pass")
            and (i2.get("hand_read") or {}).get("every_app_and_kind")
        )
        not_run = result["i1"].get("not_run")
        verdict = f"I6 only; I1 and I2 not run: {not_run}" if not_run else leapp_verdict(result)
    result = {
        "import_check_version": VERSION,
        "seed": seed_value,
        "seed_commit": a.seed_commit,
        "seed_rule": SEED_RULE,
        "n_per_kind": N_PER_KIND,
        "fields": FIELDS,
        "common_mode_limit": COMMON_MODE_LIMIT,
        "package_name": package.name,
        **result,
        # a LEAPP run that passes while a table that stored records is not covered by I2 has
        # pass None ("pass on the covered tables only"); a failure is False
        "pass": None if not_run or (passed and a.format == "leapp"
                                    and result["i2"]["pass"] is None) else passed,
        "verdict": verdict,
    }  # fmt: skip
    # the checker's own peak (the plain rows are kept slim for the largest packages): not I6
    result["checker_peak_memory_bytes"] = peak_memory_bytes()
    (out / "result.json").write_text(json.dumps(result, indent=1, sort_keys=True) + "\n", "utf-8")
    print(json.dumps({k: result[k] for k in ("format", "verdict")} | {
        "i1": result["i1"]["pass"], "i2": result["i2"]["pass"],
        "import_seconds": result["i6"]["import_seconds"],
        "peak_memory_bytes": result["i6"]["peak_memory_bytes"]}))  # fmt: skip
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
