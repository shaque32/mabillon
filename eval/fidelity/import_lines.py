"""What an import says it left out or could not read: the fixed line for each thing the import's own
record lists, so the report's list can be compared line for line.

Part of the citation tracer (trace_citations.py); imports nothing from core/ or ui/ on purpose. The
lines were read one by one. A thing listed under a name that is not here has no line to compare, and
fails the run.
"""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from collections.abc import Sequence
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

_WORDS = json.loads(Path(__file__).with_suffix(".json").read_text(encoding="utf-8"))
SKIPPED: dict[str, str] = _WORDS["skipped"]
TIMES: dict[str, str] = _WORDS["times"]
FLAGGED: dict[str, str] = _WORDS["flagged"]
COUNTED: dict[str, str] = _WORDS["counted"]
SECOND: dict = _WORDS["second_column"]  # its line, and the fields whose loss the report lists
INFO_ONLY = frozenset(_WORDS["info_only"])  # on the screen's own list, not in the report

TOOLS = {"ufdr": ("Cellebrite Reader", "package"), "axiom": ("AXIOM Examine", "report")}
TOOLS["leapp"] = ("the LEAPP report", "output")
REASONS = {
    "category not imported": "Mabillon does not import this category",
    "model type not recognised": (
        "Mabillon does not know this record type, so its records were not read"
    ),
}
# the zones a report on Windows names in its own words, and the place each stands for
SHOWN_AS = {
    "eastern time (us & canada)": "America/New_York",
    "central time (us & canada)": "America/Chicago",
    "mountain time (us & canada)": "America/Denver",
    "arizona": "America/Phoenix",
    "pacific time (us & canada)": "America/Los_Angeles",
    "alaska": "America/Anchorage",
    "hawaii": "Pacific/Honolulu",
    "coordinated universal time": "UTC",
}
NO_LINE = "(a line this tracer cannot read: {})"


def two_lengths(c: sqlite3.Connection) -> dict[str, str]:
    """The calls the import lists as writing two different lengths, and whether both are above 0
    ("answered") or not ("open")."""
    if not c.execute("SELECT 1 FROM sqlite_master WHERE name = 'source_coverage'").fetchone():
        return {}  # a case database without the import's record (the unit tests')
    listed = [
        json.loads(p).get("calls_with_two_lengths") or {}
        for (p,) in c.execute("SELECT payload_json FROM source_coverage")
    ]
    return {i: kind for x in listed for kind, ids in x.items() for i in ids}


def several_on_a_side(c: sqlite3.Connection) -> dict[str, dict[str, list[str]]]:
    """The calls the import lists as naming several callers or callees, with everyone they name."""
    if not c.execute("SELECT 1 FROM sqlite_master WHERE name = 'source_coverage'").fetchone():
        return {}
    return {
        i: {side: accounts_of(c, src, codes) for side, codes in sides.items()}
        for src, p in c.execute("SELECT source_id, payload_json FROM source_coverage").fetchall()
        for i, sides in (json.loads(p).get("calls_naming_several_on_a_side") or {}).items()
    }


def no_side(c: sqlite3.Connection) -> dict[str, list[str]]:
    """The records the import stores with no side for what they write twice, with everyone they
    name."""
    if not c.execute("SELECT 1 FROM sqlite_master WHERE name = 'source_coverage'").fetchone():
        return {}
    return {
        i: accounts_of(c, src, codes)
        for src, p in c.execute("SELECT source_id, payload_json FROM source_coverage").fetchall()
        for i, codes in (json.loads(p).get("records_with_sides_written_twice") or {}).items()
    }


def not_sent(c: sqlite3.Connection) -> dict[str, list[list[str | None]]]:
    """The messages the import lists as not shown to have been sent, with each column that says so
    and its value (none where the value is not kept)."""
    return _listed(c, "messages_not_shown_as_sent", dict)


def more_receivers(c: sqlite3.Connection) -> set[str]:
    """The messages the import lists as maybe having gone to more people than they name."""
    return set(_listed(c, "messages_that_may_have_more_receivers", dict.fromkeys))


def _listed(c: sqlite3.Connection, key: str, read) -> dict:
    if not c.execute("SELECT 1 FROM sqlite_master WHERE name = 'source_coverage'").fetchone():
        return {}
    return {
        i: v
        for (p,) in c.execute("SELECT payload_json FROM source_coverage")
        for i, v in read(json.loads(p).get(key) or {}).items()
    }


def accounts_of(c: sqlite3.Connection, source: str, codes: list[str]) -> list[str]:
    """The source's accounts whose id's SHA-256 starts with one of the codes the import writes,
    and each code that fits none as it is."""
    stored = {
        a: hashlib.sha256(a.encode()).hexdigest()
        for (a,) in c.execute("SELECT id FROM accounts WHERE source_id = ?", (source,))
    }
    fits = {a for a, sha in stored.items() if sha.startswith(tuple(codes))}
    return sorted(fits | {x for x in codes if not any(stored[a].startswith(x) for a in fits)})


def lengths_written(c: sqlite3.Connection) -> dict[str, list[str]]:
    """The calls that write two lengths, with each."""
    if not c.execute("SELECT 1 FROM sqlite_master WHERE name = 'source_coverage'").fetchone():
        return {}
    return {
        i: said
        for (p,) in c.execute("SELECT payload_json FROM source_coverage")
        for i, said in (json.loads(p).get("call_lengths_written") or {}).items()
    }


def many(n: int, word: str) -> str:
    return f"{n:,} {word}{'' if n == 1 else 's'}"


def fill(text: str, count: int, **more: str) -> str:
    """A line in the singular or the plural."""
    one = count == 1
    agree = {
        "be": ("is", "are"),
        "have": ("has", "have"),
        "were": ("was", "were"),
        "s0": ("s", ""),
        "they": ("it", "they"),
        "them": ("it", "them"),
        "each": ("", "each "),
        "do": ("does", "do"),
        "a": ("a ", ""),
        "an": ("an ", ""),
        "s": ("", "s"),
    }
    return text.format(**{k: v[0 if one else 1] for k, v in agree.items()}, **more)


def see(places: list[str]) -> str:
    """The first places to open."""
    if not places:
        return ""
    return f" (see {', '.join(places[:5])}{', ...' if len(places) > 5 else ''})"


def zone_words(c: sqlite3.Connection, source: str) -> list[str]:
    """The words the file gives for its phone's zone, where they name none that can be read."""
    if not c.execute("SELECT 1 FROM sqlite_master WHERE name = 'devices'").fetchone():
        return []
    rows = c.execute("SELECT timezone FROM devices WHERE source_id = ? ORDER BY id", (source,))
    return [said for (said,) in rows if said and not _names_a_zone(said)]


def _names_a_zone(said: str) -> bool:
    """A zone's own name, or one of the two forms a Cellebrite report writes: "(UTC-05:00)
    New_York (America)" and "(UTC-05:00) Eastern Time (US & Canada)", at an offset that zone
    keeps."""
    said = " ".join(said.split())
    m = re.fullmatch(r"\((?:UTC|GMT)(?:([+-])(\d\d?):(\d\d))?\) ?(.+)", said)
    if m is None:
        return _offsets(said) is not None
    place = re.fullmatch(r"(\S+) \((\S+)\)", m[4])
    off = timedelta(hours=int(m[2] or 0), minutes=int(m[3] or 0)) * (-1 if m[1] == "-" else 1)
    name = f"{place[2]}/{place[1]}" if place else SHOWN_AS.get(m[4].casefold(), "")
    return off in (_offsets(name) or ())


def _offsets(name: str) -> set[timedelta | None] | None:
    """The offsets of a zone in January and in July; None for no zone's name."""
    try:
        z = ZoneInfo(name)
    except (ValueError, OSError, KeyError):  # KeyError: no such zone; OSError: "America"
        return None
    return {datetime(2026, month, 1, 12, tzinfo=z).utcoffset() for month in (1, 7)}


def lines(p: dict, mms: bool = True, zone: Sequence[str] = ()) -> list[str]:
    """Every line on what one import left out or could not read, in the report's order. `mms`:
    whether the build names MMS among the services it reads (since #364). `zone`: zone_words."""
    out = [
        f'The file states the phone\'s time zone as "{x}", which Mabillon does not read. A claim'
        " with a time window is not tested until the phone's zone is set on the case screen (or"
        " with mabillon set-device-zone)."
        for x in zone
    ]
    if several := p.get("device_zones_stated"):
        out.append(
            f"The file states more than one time zone for the phone: {', '.join(several)}. No one"
            " zone was set, so a claim with a time window is not tested, and no zone can be given"
            " for this phone on the case screen."
        )
    tables = [t for t in p.get("tables") or [] if isinstance(t, dict)]
    left = [x for x in p.get("not_imported") or [] if isinstance(x, dict)]
    leapp = p.get("importer") == "leapp"
    tool, container = TOOLS.get(str(p.get("importer")), TOOLS["ufdr"])
    if leapp:
        device = (p.get("leapp") or {}).get("device") or {}
        zones = device.get("zones_seen") or []
        if not (device.get("timezone") and (len(zones) == 1 or device.get("same_clock"))):
            out.append(NO_LINE.format("the phone's time zone"))
        for x in (x for x in left if x.get("read_failed") and x.get("may_hold_records", True)):
            out.append(
                f"{x['name']} could not be read: {x.get('reason')}. None of its records were"
                " imported, so a claim resting on its app is not tested from this source, and an"
                " absence there is not shown."
            )
        left = [x for x in left if not x.get("read_failed")]
        if stopped := [str(x["name"]) for x in left if x.get("module_stopped")]:
            out.append(
                f"LEAPP says {many(len(stopped), 'module')} did not finish: {', '.join(stopped)}."
                " Anything read there is missing here, and is not shown to be absent from the"
                " phone."
            )
        left = [x for x in left if not x.get("module_stopped")]
        if left:
            held = sorted(
                {
                    str(x["name"])
                    for x in left
                    if x.get("may_hold_records", (x.get("records") or 0) > 0)
                }
            )
            out.append(
                fill(
                    "{n} in the LEAPP output {were} not imported: Mabillon reads only its"
                    " messages, calls and contacts tables, so a claim resting on any other app or"
                    " artifact is not tested from this source, and a record missing from {them} is"
                    " not shown to be absent from the phone.",
                    len(left),
                    n=many(len(left), "other artifact"),
                )
                + (f" Those holding records ({len(held)}): {', '.join(held)}." if held else "")
            )
        left = []
    for x in left:
        reason = str(x.get("reason") or "")
        if reason == "category not imported" or reason.startswith("section '"):
            continue  # left out by design: the screen lists it, the report does not
        n = x.get("records")
        how = f" ({many(n, 'record')})" if isinstance(n, int) else ""
        if not how or x.get("section") or x.get("columns"):
            out.append(NO_LINE.format(x.get("name")))
            continue
        out.append(f"{x['name']} was not imported{how}: {REASONS.get(reason, reason)}.")
    for t in tables:
        out += _table(t, p.get("layout") == "xml", tool, container)
    counts = p.get("counts") or {}
    out += [f"{text}: {counts[k]:,}." for k, text in COUNTED.items() if counts.get(k)]
    if (p.get("ufdr") or {}).get("partial_extractions"):
        out.insert(0, NO_LINE.format("partial extractions"))
    return out if mms else [x.replace("SMS, MMS or RCS)", "SMS or RCS)") for x in out]


def _table(t: dict, xml: bool, tool: str, container: str) -> list[str]:
    out = []
    where = f"In {t['name']}, "
    for k in t.get("missing_key_fields") or []:
        out.append(where + NO_LINE.format(k))
    for k, n in sorted((t.get("rows_skipped") or {}).items()):
        if k in ("empty", "repeated_header"):
            continue
        what = many(n, "record" if xml else "row")
        why = SKIPPED.get(k)
        out.append(
            where
            + (
                fill(f"{what} {{were}} not imported: {{they}} {why}.", n)
                if why
                else NO_LINE.format(k)
            )
            + see((t.get("skipped_locators") or {}).get(k) or [])
        )
    for k, n in sorted((t.get("time_problems") or {}).items()):
        said = f"{many(n, 'time value')} {TIMES[k]}." if k in TIMES else NO_LINE.format(k)
        out.append(where + fill(said, n) + see((t.get("time_problem_locators") or {}).get(k) or []))
    for d in t.get("duplicate_columns") or []:
        # one compared record by record is no item to review (the records that differ are listed),
        # nor is one of a field the report does not rest on: the screen lists both
        if d.get("field") in SECOND["fields"] and d.get("read_for") != "compare":
            known = "read_for" not in d  # a reason that is not here has no line to compare
            said = SECOND["said"] if known else NO_LINE.format("a second column")
            out.append(where + said.format(column=d.get("column"), used=d.get("used")))
    if t.get("merged_columns_not_filled"):
        out.append(where + NO_LINE.format("merged cells"))
    for k, places in sorted((t.get("flagged_locators") or {}).items()):
        if k in INFO_ONLY or k == "no_body_or_attachment":
            continue
        n = int((t.get("flag_counts") or {}).get(k, len(places)))
        text = FLAGGED.get(k, NO_LINE.format(k))
        said = fill(text, n, n=many(n, "record"), tool=tool, container=container)
        out.append(where + said + see(places))
    return out


def headline(p: dict, zone: Sequence[str] = ()) -> str:
    """How much of the file the import read, and how many lines follow to review."""
    tables = [t for t in p.get("tables") or [] if isinstance(t, dict)]
    got, read = (sum(int(t.get(k) or 0) for t in tables) for k in ("rows_imported", "rows_read"))
    row, table = ("record", "record type") if p.get("layout") == "xml" else ("row", "table")
    left = len(p.get("not_imported") or [])
    unread = p.get("format_support") == "unverified"
    items = len(lines(p, zone=zone)) + unread
    how = f"all {many(read, row)}" if got == read != 1 else f"{many(got, row)} of {many(read, row)}"
    return (
        f"{'Unverified format. ' if unread else ''}Imported {how} read from"
        f" {many(len(tables), table)}"
        + (f"; {many(left, 'part')} of the report not imported" if left else "")
        + (f". {many(items, 'item')} to review." if items else ". Nothing needs review.")
    )
