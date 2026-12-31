"""What an import stores of the file itself and of its phone, for the import check: the `sources`
row, the `devices` row, what the coverage record repeats of them, and the log an import writes.

The audit reads these beside the records: whether an absence or a count can be shown rests on the
file's `fidelity`, and the day a record falls on rests on the phone's time zone. Each is restated
here from docs/ingest/ufdr.md and docs/ingest/leapp.md, read from the package by dump_ufdr.py and
dump_lava.py. Nothing is imported from core/.
"""

from __future__ import annotations

import hashlib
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

# ({table: {column: the values it may hold, None when this reader cannot work them out}}, notes,
# what the coverage record must say of the phone's zone: a UFDR's stated zones, or a LEAPP phone's
# dated zone records)
Facts = tuple[dict[str, dict[str, set[Any] | None]], list[str], list[Any]]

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
    """From the extractions and the metadata items of the report (dump_ufdr.py)."""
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
    }, notes, zones  # fmt: skip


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
POWERLOG = ("iLEAPP", "powerlogtimezone")  # a row with no time offset is undated
REPORT = ("ALEAPP", "bugreport_device_facts")  # never sets the zone alone
REPORT_ZONE = "Time zone used for UTC values"
CHANGE_LOG = ("ALEAPP", "samsung_wellbeing_timezone")
CHANGE_NAMES = ("Previous Timezone", "New Timezone")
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
        "Fact", "Value", "Origin", "Source File", "Timestamp", "SEGB Timestamp",
        "Time Offset (seconds)", *CHANGE_NAMES}  # fmt: skip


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


def _cell(r: dict[str, Any], column: str) -> str | None:
    return str(r.get(column) if r.get(column) is not None else "").strip() or None


def leapp_zone(rows: dict[tuple[str, str], list[dict[str, Any]]]) -> set[str | None]:
    """What the phone's time zone may be stored as: the zone its tables name when they name one,
    or none. None is always safe (the examiner is asked) and docs/ingest/leapp.md gives reasons
    this reader does not weigh, so it is noted (compare), never failed; a zone the tables do not
    name, or name beside another, is."""

    named: set[str | None] = set()
    for key, column in ZONE_COLUMN.items():
        named |= {_cell(r, column) for r in rows.get(key, ())}
    for key, (prop, name, value) in ZONE_PROPERTY.items():
        named |= {_cell(r, value) for r in rows.get(key, ()) if _cell(r, prop) == name}
    named -= {None}
    logged = {_cell(r, c) for r in rows.get(CHANGE_LOG, ())
              for c in CHANGE_NAMES} - {None}  # fmt: skip
    beside = {_cell(r, "Value") for r in rows.get(REPORT, ())
              if _cell(r, "Fact") == REPORT_ZONE
              and _cell(r, "Origin") == "derived"} - {None}  # fmt: skip
    changed = any(_cell(r, column) == value for key, (column, value) in CHANGED.items()
                  for r in rows.get(key, ()))  # fmt: skip
    reports = {z for z in beside if not str(z).startswith("none:")}
    of = named or logged
    every = {str(z) for z in of | logged | reports}
    zone = min(every, default="")
    if not of or changed or not all(one_clock(zone, z) for z in every):
        return {None}
    return {*every, None}  # several names of one clock (a renamed zone) leave one of them


def leapp_stretches(rows: dict[tuple[str, str], list[dict[str, Any]]]) -> list[list[str]]:
    """When a phone that recorded one zone recorded it: the first and last time of each run of
    dated zone records at most a day apart, those before 2000 left out (docs/ingest/leapp.md). The
    phone-zone hold asks these whether a claim's dates are covered."""
    times: list[datetime] = []

    def add(value: object) -> None:
        if isinstance(value, int | float):
            times.append(datetime.fromtimestamp(value, UTC))

    named: set[str] = set()
    for key, column in ZONE_COLUMN.items():
        for r in rows.get(key, ()):
            if zone := _cell(r, column):
                named.add(zone)
                if key != POWERLOG or _cell(r, "Time Offset (seconds)"):
                    add(r.get("SEGB Timestamp" if "SEGB Timestamp" in r else "Timestamp"))
    for key, (prop, name, value) in ZONE_PROPERTY.items():
        named |= {z for r in rows.get(key, ()) if _cell(r, prop) == name and (z := _cell(r, value))}
    facts = [r for r in rows.get(REPORT, ()) if _cell(r, "Origin") == "derived"]
    for r in facts:
        zone = _cell(r, "Value")
        if _cell(r, "Fact") == REPORT_ZONE and zone and not zone.startswith("none:"):
            named.add(zone)
            of = _cell(r, "Source File")
            at = {_cell(f, "Value") for f in facts
                  if of and _cell(f, "Fact") == "Report time (UTC)"
                  and _cell(f, "Source File") == of}  # fmt: skip
            if len(at) == 1 and re.fullmatch(
                r"\d{4}-\d\d-\d\d \d\d:\d\d:\d\d", when := str(at.pop())
            ):
                times.append(datetime.fromisoformat(when).replace(tzinfo=UTC))
    log = rows.get(CHANGE_LOG, ())
    logged = {z for r in log for c in CHANGE_NAMES if (z := _cell(r, c))}
    if len(logged) == 1 and named in (set(), logged):  # the log is one of that zone's sources
        for r in log:
            add(r.get("Timestamp"))
    out: list[list[datetime]] = []
    for t in sorted(t for t in times if t.year >= 2000):
        if out and t - out[-1][1] <= timedelta(days=1):
            out[-1][1] = t
        else:
            out.append([t, t])
    return [[stamp(a), stamp(b)] for a, b in out]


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
    }, [], leapp_stretches(rows)  # fmt: skip


# ---------------------------------------------------------------- the stored rows

# What an import stores that this check does not compare with the package, and why. The coverage
# record (source_coverage.payload_json) is what the importer says of its own reading; the rest of
# what an import stores is compared, down to the column. A key named neither here nor in COMPARED
# fails the check, and a test walks every table and column of core/schema.sql.
COMPARED = {"source_id", "file_name", "sha256", "fidelity", "importer", "importer_version",
            "device_zones_stated"}  # fmt: skip
_LISTS = "the checks read this list of records; the records are compared, the list is not"
_PAGE = "shown on the coverage page or the report; no check of a claim reads it"
NOT_COMPARED = {
    "apps_read_in_full": "the absence and count checks read it (LEAPP only: a UFDR shows neither)",
    "calls_naming_several_on_a_side": _LISTS,
    "forwarded_records": _LISTS,
    "calls_with_two_lengths": _LISTS,
    "messages_not_shown_as_sent": _LISTS,
    "messages_that_may_have_more_receivers": _LISTS,
    "messages_with_no_direction_that_name_a_sender": _LISTS,
    "numbered_copy_records": _LISTS + " (but two records under one id: bar I1)",
    "records_with_sides_written_twice": _LISTS,
    "leapp": "how LEAPP was run and what it read; of `device`, the zone and when the phone recorded"
    " it are compared, the spans of a phone with several zones are not",
    "ufdr": "what the package holds; its messages held twice are compared by bar I1",
    "format_check": "it must match the log; whether the format is a tested one is not judged",
    **dict.fromkeys(
        ("accounts_with_multiple_display_names", "call_lengths_written", "categories_not_found",
         "categories_read", "counts", "date_order_stated_at_import", "fidelity_reason",
         "format_support", "hidden_sheets", "layout", "not_imported", "notes",
         "report_date_order", "report_offset_min_applied", "report_time_zone_raw",
         "summary_found", "tables", "unmapped_direction_values"), _PAGE),
}  # fmt: skip

# the log entries an import writes, once each, all by the system at the time of the import
LOGGED = ("import", "import.format", "import.rows")


def _row(conn: sqlite3.Connection, table: str, key: str, source_id: str) -> dict[str, Any]:
    cur = conn.execute(f"SELECT * FROM {table} WHERE {key} = ? ORDER BY rowid", (source_id,))  # noqa: S608
    row = cur.fetchone()
    return dict(zip((c[0] for c in cur.description), row, strict=True)) if row else {}


def _read(payload: str) -> dict[str, Any]:
    said = json.loads(payload)
    return said if isinstance(said, dict) else {}


def log_problems(
    conn: sqlite3.Connection, source_id: str, at: str | None, format_check: object
) -> list[str]:
    """Every audit log entry but the three this file's import writes, by its place and action: the
    audit reads the log too (an examiner's answer about the phone's zone, for one). `format_check`
    is what the coverage record says the import logged of the file's format. Each entry follows the
    one before it, and its hash is over that one's and its own words (core/schema.sql)."""
    out, left, before = [], list(LOGGED), ""
    for n, (seq, when, actor, action, payload, prev, own) in enumerate(conn.execute(
        "SELECT seq, at_utc, actor, action, payload_json, prev_hash, hash FROM audit_log"
        " ORDER BY seq"), 1):  # fmt: skip
        said = _read(payload)
        words = json.dumps([before, when, actor, action, payload], ensure_ascii=False)
        good = (
            (seq, actor, when) == (n, "system", at)
            and action in left
            and said.get("source_id") == source_id
            and (action != "import.format" or said == format_check)
            and (action != "import.rows" or set(said) == {"source_id", "tables"})
            and (prev, own) == (before, hashlib.sha256(words.encode("utf-8")).hexdigest())
        )
        before = own
        if good:
            left.remove(action)
        else:
            out.append(f"audit_log {seq} {action}")
    return out + [f"audit_log has no {action}" for action in left]


def zone_record_problems(
    said: dict[str, Any], phone: dict[str, Any], written: list[Any]
) -> list[dict[str, Any]]:
    """What the coverage record says of the phone's zone, which places a claim's dates: of a LEAPP
    phone stored with a zone, that zone and when the phone recorded it; of a UFDR, every zone it
    states when it states several."""
    zone = phone.get("timezone")
    pairs: list[tuple[str, object, object]] = []
    if isinstance(said.get("leapp"), dict):
        device = said["leapp"].get("device") or {}
        system = phone.get("os_version")
        pairs = [("leapp.device.timezone", device.get("timezone"), zone),
                 ("leapp.device.os_version", device.get("os_version"), system)]  # fmt: skip
        if zone is not None:
            pairs += [("leapp.device.zone_stretches", device.get("zone_stretches"), written),
                      ("leapp.device.zone_spans", device.get("zone_spans"), None)]  # fmt: skip
    else:
        several = said.get("device_zones_stated")
        may = [z for z in written if z in (several or ())]  # two texts of one zone are one
        want = may if zone is None and len(may) > 1 else None
        pairs = [("device_zones_stated", several, want)]
        if zone is None and written and several is None:
            pairs = [("device_zones_stated", several, written)]
    return [{"field": f"source_coverage.payload_json {k}", "stored": a, "expected": b}
            for k, a, b in pairs if a != b]  # fmt: skip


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
    wrong += [
        {
            "field": f"source_coverage.payload_json {k}",
            "stored": "a key this check does not know",
            "expected": None,
        }
        for k in sorted(set(said) - COMPARED - set(NOT_COMPARED))
    ]
    wrong += zone_record_problems(said, phone, facts[2])
    first = conn.execute("SELECT payload_json FROM audit_log WHERE action = 'import'").fetchone()
    if first is None or _read(first[0]) != said:
        wrong.append({"field": "source_coverage.payload_json", "stored": "not as the import logged",
                      "expected": "as logged"})  # fmt: skip
    log = log_problems(conn, source_id, imported, said.get("format_check"))
    return {"wrong": wrong, "not_checked": unread, "log_entries_not_the_imports": log,
            "notes": notes, "not_compared": NOT_COMPARED,
            "pass": not wrong and not unread and not log}  # fmt: skip
