"""What an import stores of the file itself and of its phone, for the import check: the `sources`
row, the `devices` row, what the coverage record repeats of them, and the log an import writes.

The audit reads these beside the records: whether an absence or a count can be shown rests on the
file's `fidelity`, and the day a record falls on rests on the phone's time zone. Each is restated
here from docs/ingest/ufdr.md and docs/ingest/leapp.md, read from the package by dump_ufdr.py and
dump_lava.py. Nothing is imported from core/.
"""

from __future__ import annotations

import json
import re
import sqlite3
import zipfile
from collections.abc import Iterable
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path, PurePosixPath
from typing import Any
from zoneinfo import ZoneInfo

from eval.validation import dump_lava

Facts = tuple[dict[str, dict[str, set[Any] | None]], list[str]]

# ---------------------------------------------------------------- UFDR

# the names a UFDR's metadata items may have (letters and digits only, any case), the first one
# present read: docs/ingest/ufdr.md, "Metadata items read"
STARTED = ("deviceinfoextractionstartdatetime", "extractionstartdatetime",
           "extractionstartdate", "extractiondate", "deviceinfoextractionenddatetime",
           "extractionenddatetime")  # fmt: skip
MODEL = ("deviceinfoselecteddevicename", "deviceinfodetectedmodel", "deviceinfoselectedmodel",
         "devicename", "devicemodel", "model")  # fmt: skip
MAKER = ("deviceinfoselectedmanufacturer", "deviceinfodetectedmanufacturer")
SYSTEM = ("deviceinfoosversion", "deviceinfodetectedosversion", "osversion", "os")
ANALYZER = ("ufedphysicalanalyzerversion", "physicalanalyzerversion", "deviceinfopaversion",
            "paversion")  # fmt: skip
ANALYZER_NOT_READ = "ufedpaversion"  # how the public packages write it; the importer reads none
ZONE = ("deviceinfotimezone", "devicetimezone", "timezone")


def plain(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", name.lower())


def extraction_type(word: str) -> str:
    said = plain(word)
    return next((stored for part, stored in (
        ("physical", "physical"), ("filesystem", "file_system"), ("logical", "logical"))
        if part in said), "unknown")  # fmt: skip


_DATE = re.compile(r"(\d{1,4})[-/.](\d{1,2})[-/.](\d{1,4})[T ]+(\d{1,2}):(\d{2})(?::(\d{2}))?"
                   r"(?:[.]\d+)?\s*([AP]M)?\s*(Z|\(?(?:UTC)?\s*([+-])(\d{1,2}):?(\d{2})?\)?)?",
                   re.IGNORECASE)  # fmt: skip


def instants(value: str) -> set[str | None]:
    """Every UTC instant the words can mean (a day and a month that could each be the other give
    two); none when they state no offset, or are not a time."""
    m = _DATE.fullmatch(value.strip())
    if m is None:
        return {None}
    a, b, c, hour, minute, second, half, zone, sign, zh, zm = m.groups()
    if zone is None:
        return {None}
    h = int(hour) % 12 + (12 if half.upper() == "PM" else 0) if half else int(hour)
    off = timedelta(hours=int(zh or 0), minutes=int(zm or 0)) * (-1 if sign == "-" else 1)
    out: set[str | None] = set()
    for y, mo, d in [(a, b, c)] if len(a) == 4 else [(c, a, b), (c, b, a)]:
        try:
            at = datetime(int(y), int(mo), int(d), h, int(minute), int(second or 0),
                          tzinfo=timezone(off))  # fmt: skip
        except ValueError:
            continue
        out.add(stamp(at))
    # which of day and month comes first may be undecided: then no time is stored
    return out if len(out) == 1 else out | {None}


def stamp(at: datetime) -> str:
    return at.astimezone(UTC).isoformat().replace("+00:00", "Z")


def ufdr_facts(about: dict[str, Any], file_name: str) -> Facts:
    """({table: {column: the values it may hold, None when this reader cannot work them out}},
    notes), from the extractions and the metadata items of the report (dump_ufdr.py)."""
    said: dict[str, list[tuple[str, str]]] = {}
    for n, (name, value) in enumerate(about["items"], 1):
        if value.strip():
            said.setdefault(plain(name), []).append((value.strip(), f"metadata[{n}]"))

    def first(names: tuple[str, ...]) -> tuple[str | None, str | None]:
        return next((said[n][0] for n in names if n in said), (None, None))

    kinds = {extraction_type(e.get("type") or "") for e in about["extractions"]}
    names = sorted({(e.get("deviceName") or "").strip() for e in about["extractions"]} - {""})
    model, at = first(MODEL)
    model = model or (names[0] if names else None)
    maker, _ = first(MAKER)
    if (
        model
        and maker
        and not " ".join(model.split()).casefold().startswith(" ".join(maker.split()).casefold())
    ):
        model = f"{maker} {model}"
    zones = next((list(dict.fromkeys(v for v, _loc in said[n])) for n in ZONE if n in said), [])
    started, _ = first(STARTED)
    analyzer, _ = first(ANALYZER)
    notes = []
    if analyzer is None and ANALYZER_NOT_READ in said:
        notes.append("the tool's version is written as UFED_PA_Version, which is not read")
    return {
        "sources": {
            "kind": {"ufdr"}, "fidelity": {"unknown"}, "file_name": {file_name},
            "extraction_type": {kinds.pop() if len(kinds) == 1 else "unknown"},
            "tool_name": {"Cellebrite (UFDR package)"},
            "tool_version": {analyzer} | (
                {said[ANALYZER_NOT_READ][0][0]} if notes else set()),
            "extracted_at_utc": instants(started) if started else {None},
        },
        "devices": {
            "locator": {at or "extractionInfo[1]"}, "label": {model or f"Device in {file_name}"},
            "model": {model}, "os_version": {first(SYSTEM)[0]},
            # two zones leave none; two texts of one zone leave the first
            "timezone": {zones[0] if zones else None} | ({None} if len(zones) > 1 else set()),
        },
    }, notes  # fmt: skip


# ---------------------------------------------------------------- LEAPP

WHOLE = {"fs", "tar", "zip", "gz", "tgz"}  # param_type of a file system extraction
TOOL = {"ileapp": "iLEAPP", "aleapp": "ALEAPP"}
# the tables that write the phone's own zone in a column of each row (docs/ingest/leapp.md)
ZONE_COLUMN = {
    ("iLEAPP", "powerlogtimezone"): "Time Zone Name",
    ("iLEAPP", "get_biomedevtimezone"): "Timezone",
    ("ALEAPP", "get_battery_usage_v4"): "Timezone",
    ("ALEAPP", "get_battery_usage_v9"): "Timezone",
    ("ALEAPP", "turbo_battery"): "Timezone",
    ("ALEAPP", "turbo_bluetooth"): "Timezone",
}
# those that write it as one property: the property's column, its name, its value's column
ZONE_PROPERTY = {
    ("iLEAPP", "timezone_info"): ("Property", "Last Bootstrap Timezone", "Property Value"),
}
REPORT = ("ALEAPP", "bugreport_device_facts")  # never sets the zone alone
CHANGE_LOG = ("ALEAPP", "samsung_wellbeing_timezone")
# a row that says the zone changed: (column, value)
CHANGED = {
    ("iLEAPP", "powerlogtimezone"): (
        "Trigger", "kCFTimeZoneSystemTimeZoneDidChangeNotification"),
    ("iLEAPP", "diagnosticlogdevents"): ("Event", "Time zone changed"),
}  # fmt: skip
SYSTEM_PROPERTIES = {
    ("iLEAPP", "last_build"): ("", ("ProductName", "ProductVersion")),
    ("ALEAPP", "usagestatsversion"): ("Android ", ("Android Version",)),
}
DEVICE_TABLES = {*ZONE_COLUMN, *ZONE_PROPERTY, *CHANGED, *SYSTEM_PROPERTIES, REPORT, CHANGE_LOG}
READ = {*ZONE_COLUMN.values(), *(c for c, _v in CHANGED.values()), "Property", "Property Value",
        "Fact", "Value", "Origin", "Previous Timezone", "New Timezone"}  # fmt: skip


def leapp_about(folder: Path, package: Path) -> dict[str, Any]:
    """LEAPP's manifest, where the zip holds it, and the rows of the tables that say something of
    the phone itself, each different row once: {(tool, artifact key in lower case): rows}."""
    with zipfile.ZipFile(package) as z:
        at = next(n for n in z.namelist() if not n.startswith("__MACOSX/")
                  and PurePosixPath(n).stem == PurePosixPath(dump_lava.MANIFEST).stem)  # fmt: skip
    rows: dict[tuple[str, str], list[dict[str, Any]]] = {}
    with dump_lava.connect(folder) as conn:
        raw_tool, arts = dump_lava.artifacts(folder, conn)
        for art in arts:
            key = (TOOL.get(raw_tool.strip().lower(), raw_tool), art["key"].lower())
            if key in DEVICE_TABLES and art["table"]:
                every = dump_lava.table_rows(conn, art["table"], art["column_map"])
                kept = dict.fromkeys(tuple((c, v) for c, v in r.items() if c in READ)
                                     for _n, r in every)  # fmt: skip
                rows.setdefault(key, []).extend(dict(r) for r in kept)
    manifest = json.loads((folder / dump_lava.MANIFEST).read_text("utf-8"))
    return {"manifest": manifest, "manifest_member": at, "device_rows": rows}


def leapp_kind(manifest: dict[str, Any]) -> tuple[str, str]:
    """(fidelity, extraction type), from how LEAPP was run (docs/ingest/leapp.md, "Coverage and
    absence")."""
    how = str(manifest.get("param_type") or "").strip().lower()
    of = "file_system" if how in WHOLE else "logical" if how == "itunes" else "unknown"
    if manifest.get("processing_status") != "Complete":
        return "unknown", "file_system" if how in WHOLE else "unknown"
    if how == "itunes":
        return "unknown", of
    whole = how in WHOLE and not manifest.get("profile_used")
    return "full_extraction" if whole else "curated_report", of


def one_clock(a: str, b: str) -> bool:
    """Whether two zone names keep one offset (a renamed zone), read on the first of every month."""
    try:
        zones = ZoneInfo(a), ZoneInfo(b)
    except (KeyError, ValueError, OSError):
        return False
    days = [datetime(y, m, 1) for y in range(2000, 2038) for m in range(1, 13)]
    return all(d.replace(tzinfo=zones[0]).utcoffset() == d.replace(tzinfo=zones[1]).utcoffset()
               for d in days)  # fmt: skip


def leapp_zone(rows: dict[tuple[str, str], list[dict[str, Any]]]) -> set[str | None]:
    """What the phone's time zone may be stored as: the zone its tables name when they name one,
    or none. None is always safe (the examiner is asked) and docs/ingest/leapp.md gives reasons
    this reader does not weigh, so it is noted (compare), never failed; a zone the tables do not
    name, or name beside another, is."""

    def cell(r: dict[str, Any], column: str) -> str | None:
        return str(r.get(column) if r.get(column) is not None else "").strip() or None

    named: set[str | None] = set()
    for key, column in ZONE_COLUMN.items():
        named |= {cell(r, column) for r in rows.get(key, ())}
    for key, (prop, name, value) in ZONE_PROPERTY.items():
        named |= {cell(r, value) for r in rows.get(key, ()) if cell(r, prop) == name}
    named -= {None}
    logged = {cell(r, c) for r in rows.get(CHANGE_LOG, ())
              for c in ("Previous Timezone", "New Timezone")} - {None}  # fmt: skip
    beside = {cell(r, "Value") for r in rows.get(REPORT, ())
              if cell(r, "Fact") == "Time zone used for UTC values"
              and cell(r, "Origin") == "derived"} - {None}  # fmt: skip
    changed = any(cell(r, column) == value for key, (column, value) in CHANGED.items()
                  for r in rows.get(key, ()))  # fmt: skip
    reports = {z for z in beside if not str(z).startswith("none:")}
    of = named or logged
    every = {str(z) for z in of | logged | reports}
    zone = min(every, default="")
    if not of or changed or not all(one_clock(zone, z) for z in every):
        return {None}
    return {*every, None}  # several names of one clock (a renamed zone) leave one of them


def leapp_facts(about: dict[str, Any], file_name: str) -> Facts:
    """As ufdr_facts, from LEAPP's manifest and its device tables (leapp_about)."""
    manifest, rows = about["manifest"], about["device_rows"]
    info = manifest.get("parser_info") or {}
    version = info.get("leapp_version")
    fidelity, kind = leapp_kind(manifest)
    system: list[str] = []
    before = ""
    for key, (words, props) in SYSTEM_PROPERTIES.items():
        for p in props:
            value = next((v for r in rows.get(key, ()) if str(r.get("Property")).strip() == p
                          and (v := str(r.get("Property Value") or "").strip())), None)  # fmt: skip
            if value:
                before = words
                system.append(value)
    return {
        "sources": {
            "kind": {"leapp"}, "fidelity": {fidelity}, "file_name": {file_name},
            "extraction_type": {kind},
            "tool_name": {TOOL.get(str(info.get("leapp_name") or "").strip().lower())},
            "tool_version": {str(version) if version else None}, "extracted_at_utc": {None},
        },
        "devices": {
            "locator": {about["manifest_member"]}, "label": {f"Device in {file_name}"},
            "model": {None}, "os_version": {before + " ".join(system) if system else None},
            "timezone": leapp_zone(rows),
        },
    }, []  # fmt: skip


# ---------------------------------------------------------------- the stored rows

# the log entries an import writes, once each, all by the system at the time of the import
LOGGED = ("import", "import.format", "import.rows")


def _row(conn: sqlite3.Connection, table: str, key: str, source_id: str) -> dict[str, Any]:
    cur = conn.execute(f"SELECT * FROM {table} WHERE {key} = ? ORDER BY rowid", (source_id,))  # noqa: S608
    row = cur.fetchone()
    return dict(zip((c[0] for c in cur.description), row, strict=True)) if row else {}


def _read(payload: str) -> dict[str, Any]:
    said = json.loads(payload)
    return said if isinstance(said, dict) else {}


def log_problems(conn: sqlite3.Connection, source_id: str, at: str | None) -> list[str]:
    """Every audit log entry but the three this file's import writes, by its place and action: the
    audit reads the log too (an examiner's answer about the phone's zone, for one)."""
    out, left = [], list(LOGGED)
    for seq, when, actor, action, payload in conn.execute(
        "SELECT seq, at_utc, actor, action, payload_json FROM audit_log ORDER BY seq"
    ):
        if (actor, when) != ("system", at) or action not in left or (
            _read(payload).get("source_id") != source_id
        ):  # fmt: skip
            out.append(f"audit_log {seq} {action}")
        else:
            left.remove(action)
    return out + [f"audit_log has no {action}" for action in left]


def compare(
    conn: sqlite3.Connection,
    source_id: str,
    sha: str,
    facts: Facts,
) -> dict[str, Any]:
    """The stored rows of the file and its phone against `facts`, and the import's log."""
    want, notes = facts[0], list(facts[1])
    source = _row(conn, "sources", "id", source_id)
    phone = _row(conn, "devices", "source_id", source_id)
    covered = _row(conn, "source_coverage", "source_id", source_id)
    said = _read(covered.get("payload_json") or "{}")
    wrong: list[dict[str, Any]] = []
    unread: list[str] = []

    def held(name: str, stored: object, may: Iterable[Any] | None) -> None:
        if may is None:
            unread.append(name)
        elif stored not in (allowed := set(may)):
            wrong.append({"field": name, "stored": stored, "expected": sorted(allowed, key=repr)})

    for table, row in (("sources", source), ("devices", phone)):
        for column, may in want[table].items():
            held(f"{table}.{column}", row.get(column), may)
    if phone.get("timezone") is None and (want["devices"]["timezone"] or set()) - {None}:
        notes.append("the file names a time zone and the phone is stored with none")
    held("sources.sha256", source.get("sha256"), {sha})
    held("devices.id", phone.get("id"), {f"dev:{source_id}"})
    held("source_coverage.importer", covered.get("importer"), want["sources"]["kind"])
    imported = source.get("imported_at_utc")
    try:
        now = datetime.now(UTC)
        good = stamp(datetime.fromisoformat(str(imported))) == imported and (
            datetime.fromisoformat(str(imported)) <= now)  # fmt: skip
    except (TypeError, ValueError):
        good = False
    if not good:
        wrong.append({"field": "sources.imported_at_utc", "stored": imported, "expected": "a time"})
    # the coverage record repeats these of the two rows, and the log repeats the coverage record
    for key, stored in (("source_id", source_id), ("file_name", source.get("file_name")),
                        ("sha256", sha), ("fidelity", source.get("fidelity")),
                        ("importer", covered.get("importer")),
                        ("importer_version", covered.get("importer_version"))):  # fmt: skip
        held(f"source_coverage.payload_json {key}", said.get(key), {stored})
    first = conn.execute("SELECT payload_json FROM audit_log WHERE action = 'import'").fetchone()
    if first is None or _read(first[0]) != said:
        wrong.append({"field": "source_coverage.payload_json", "stored": "not as the import logged",
                      "expected": "as logged"})  # fmt: skip
    log = log_problems(conn, source_id, imported)
    return {"wrong": wrong, "not_checked": unread, "log_entries_not_the_imports": log,
            "notes": notes, "pass": not wrong and not unread and not log}  # fmt: skip
