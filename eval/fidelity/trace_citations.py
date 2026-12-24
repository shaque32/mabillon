"""Independent citation tracer: does what a page shows match the original files?

Validation of citations and report fidelity (plan: baker/plans/validate-fidelity.md, bars F2, F3,
F6, F8). It reads the rendered pages (the report, claim pages, Timeline, Gaps) and the original
inputs with plain readers, and imports nothing from core/ or ui/ on purpose: a tracer that shared
the importer's or the report's code would repeat their mistakes. The case database is read with
sqlite3 only, to learn which original row each record id names (its source id and locator).

Original rows:
- LEAPP output zip (`_lava_artifacts.db` inside): a locator "table/column=value" names the rows of
  that table with that value ("rowid" is SQLite's rowid).
- Cellebrite UFDR (`report.xml` inside): a locator "Type[n]" names the n-th model of that type in
  decodedData, and "Type[n]/Field[k]" the k-th model of that field in it. A row is every field
  value of the model and of the models inside it, except a chat's messages, which are rows of
  their own.
- The government document: its text by `pdftotext` (poppler), and the claims file when given.

Checks (each finding names the page, what was shown and why it does not trace):
1. Cited spans (F2). Every `<span class="q">` is the source's own text: part of one original
   cell, of the document or a claim, an input file name, a phone's zone, or a name the examiner
   gave (the definitions file). A span that holds Mabillon's own words beside source text (an
   app name, "unknown", a call line, a party as "identifier (name)", an audit log entry) is
   "composed": each piece left once Mabillon's words are taken out must still trace exactly.
   A span from the document whose brackets or quote marks do not pair is "cut" (a span quoting
   part of a record, as a label's verified quote does, is counted, not flagged); one that
   traces nowhere, or only with its letter case changed, is "untraced".
2. Shown messages (F3). Each message bubble (body, local time, parties, direction) is one
   original row of the card's own phone: the body is a cell of a row whose timestamp, in the
   phone's zone, is the time shown, to the second. A direction no cell of the row states (the
   importer gave it) is listed as "direction not in source", not judged.
3. Shown records (F3). Every UTC time, local time and "printed" raw value shown with a record
   id, every evidence card's record line and every row of a claim page's record table is that
   record's own: a timestamp cell of its original row, converted here with zoneinfo.
4. Record fields (F3). For every record a claim cites, the stored body, time, raw time, duration
   and the identifiers of its parties are values of its original row (a UFDR chat message's
   parties include its chat's participants).
5. App names: every record of one original table is shown under one app name.

Usage:
    python -I eval/fidelity/trace_citations.py --case CASE.db --package ios17=ios17.zip \
        --zone ios17=America/New_York [--claims claims.jsonl] [--document affidavit.pdf] \
        [--definitions defs.json] --out OUT_DIR PAGE.html [PAGE.html ...]
Writes OUT_DIR/trace.json (every finding) and OUT_DIR/trace.md (counts and the first findings of
each kind). Exit 0 when no finding is a mismatch, 1 otherwise.
"""

from __future__ import annotations

import argparse
import html
import json
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import urllib.parse
import xml.etree.ElementTree as ET
import zipfile
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

VERSION = "0.3.1"
UFDR_NS = "{http://pa.cellebrite.com/report/2.0}"
LAVA_DB = "_lava_artifacts.db"

# Finding kinds. Mismatches fail the run; the others are listed for a human read.
UNTRACED, CUT, WRONG_TIME, WRONG_VALUE, NO_ROW = (
    "untraced",
    "cut",
    "wrong_time",
    "wrong_value",
    "no_row",
)
COMPOSED, WHITESPACE = "composed", "whitespace"
# a direction shown on a row whose own cells state none (the importer gave it): not checkable
UNSTATED = "direction not in source"
MISMATCH = frozenset({UNTRACED, CUT, WRONG_TIME, WRONG_VALUE, NO_ROW})

EPOCH_MIN, EPOCH_MAX = 946684800, 2208988800  # 2000-01-01 to 2040-01-01, in seconds


@dataclass
class Finding:
    kind: str
    page: str
    shown: str
    detail: str


@dataclass
class Report:
    findings: list[Finding] = field(default_factory=list)
    counts: Counter = field(default_factory=Counter)

    def add(self, kind: str, page: str, shown: str, detail: str) -> None:
        self.findings.append(Finding(kind, page, shown, detail))

    def ok(self) -> bool:
        return not any(f.kind in MISMATCH for f in self.findings)


# ------------------------------------------------------------------ original rows


def parse_ts(value: object) -> datetime | None:
    """A timestamp cell as an aware UTC time: epoch seconds or milliseconds, or an ISO 8601
    string with an offset. Anything else, a bare local time included, is no timestamp."""
    if value is None or isinstance(value, bytes):
        return None
    s = str(value).strip()
    if re.fullmatch(r"-?\d+(?:\.\d+)?", s):
        n = float(s)
        for scale in (1, 1000, 1_000_000):
            if EPOCH_MIN <= n / scale <= EPOCH_MAX:
                return datetime.fromtimestamp(n / scale, UTC)
        return None
    m = re.fullmatch(
        r"(\d{4}-\d{2}-\d{2})[T ](\d{2}:\d{2}:\d{2})(\.\d+)?\s*(Z|[+-]\d{2}:?\d{2})", s
    )
    if not m:
        return None
    off = m.group(4).replace("Z", "+00:00")
    if ":" not in off:
        off = off[:3] + ":" + off[3:]
    return datetime.fromisoformat(f"{m.group(1)}T{m.group(2)}{m.group(3) or ''}{off}").astimezone(
        UTC
    )


# a cell whose column names a time ("timestamp", "date_sent", "message_time"), not a zone, a
# length or an update counter ("timezone", "duration_time", "elapsed_time")
_TIME_COLUMN = re.compile(r"^(?!.*(?:zone|dur|elapsed|length|len_|update)).*(?:time|date)", re.I)


@dataclass
class Row:
    """One original row: every cell, as text."""

    where: str
    cells: dict[str, str]
    # the direction the row's own structure states where no cell names one: a UFDR message's
    # parties (the phone's owner as its sender or as a recipient)
    stated: str | None = None

    def texts(self) -> list[str]:
        return [v for v in self.cells.values() if v]

    def times(self) -> list[tuple[str, datetime]]:
        out = []
        for k, v in self.cells.items():
            t = parse_ts(v)
            if t is None and _TIME_COLUMN.search(k) and re.fullmatch(r"\d{1,10}", v.strip()):
                # a time column's whole seconds before the plausible range: the source's own
                # value as epoch seconds (a GroupMe row in v5 holds 64092211, which Mabillon
                # shows as 1972-01-12 19:23:31 UTC), never read at another scale
                t = datetime.fromtimestamp(int(v), UTC)
            if t is not None:
                out.append((k, t))
        return out


def _strings(value: object, out: list[str]) -> None:
    """Every string in a JSON value, keys included."""
    if isinstance(value, str):
        out.append(value)
    elif isinstance(value, dict):
        for k, v in value.items():
            out.append(str(k))
            _strings(v, out)
    elif isinstance(value, list):
        for v in value:
            _strings(v, out)


class Lava:
    def __init__(self, package: Path, work: Path) -> None:
        with zipfile.ZipFile(package) as zf:
            name = next(n for n in zf.namelist() if n.endswith("/" + LAVA_DB) or n == LAVA_DB)
            target = work / (package.stem + ".lava.db")
            target.write_bytes(zf.read(name))
        self.conn = sqlite3.connect(f"file:{target}?mode=ro", uri=True)
        self.tables = {r[0] for r in self.conn.execute("SELECT name FROM sqlite_master")}
        with zipfile.ZipFile(package) as zf:
            manifest = next((n for n in zf.namelist() if n.endswith("_lava_data.lava")), None)
            self.manifest_texts: list[str] = []
            if manifest is not None:
                _strings(json.loads(zf.read(manifest)), self.manifest_texts)

    def rows(self, locator: str) -> list[Row]:
        m = re.fullmatch(r"([^/]+)/([^=]+)=(.*)", locator)
        if not m or m.group(1) not in self.tables:
            return []
        table, col, value = m.groups()
        cols = {r[1] for r in self.conn.execute(f'PRAGMA table_info("{table}")')}
        if col != "rowid" and col not in cols:
            return []
        cur = self.conn.execute(
            # table and column are names the package's own schema lists, checked above
            f'SELECT rowid AS _rowid_, * FROM "{table}" WHERE "{col}" = ?'  # noqa: S608
            if col != "rowid"
            else f'SELECT rowid AS _rowid_, * FROM "{table}" WHERE rowid = ?',  # noqa: S608
            (value,),
        )
        names = [d[0] for d in cur.description]
        return [
            Row(
                f"{table} rowid {r[0]}",
                {n: "" if v is None else str(v) for n, v in zip(names, r, strict=True)},
            )
            for r in cur.fetchall()
        ]

    def close(self) -> None:
        self.conn.close()

    def all_rows(self, table: str) -> list[Row]:
        if table not in self.tables:
            return []
        cur = self.conn.execute(f'SELECT rowid AS _rowid_, * FROM "{table}"')  # noqa: S608
        names = [d[0] for d in cur.description]
        return [
            Row(
                f"{table} rowid {r[0]}",
                {n: "" if v is None else str(v) for n, v in zip(names, r, strict=True)},
            )
            for r in cur.fetchall()
        ]


def reading_text(d: datetime, abbr: str) -> str:
    """A local time as the screen reads it out: 'Jan 15, 2024, 2:13:02 PM EST'."""
    hour = d.hour % 12 or 12
    return f"{d:%b} {d.day}, {d.year}, {hour}:{d:%M:%S} {'AM' if d.hour < 12 else 'PM'} {abbr}"


# nested UFDR lists that are rows of their own, not cells of their parent
NESTED_ROWS = frozenset({"Messages"})


def _tag(el: ET.Element) -> str:
    return el.tag.removeprefix(UFDR_NS)


class Ufdr:
    def __init__(self, package: Path, work: Path) -> None:
        with zipfile.ZipFile(package) as zf:
            name = next(n for n in zf.namelist() if n.rsplit("/", 1)[-1] == "report.xml")
            root = ET.fromstring(zf.read(name))  # noqa: S314 - a public test package
        self.by_type: dict[str, list[ET.Element]] = defaultdict(list)
        # the report's own names for what it holds (model types), which coverage lines show
        self.manifest_texts: list[str] = sorted(
            {m.get("type", "") for m in root.iter(UFDR_NS + "modelType")} - {""}
        )
        for section in root.iter(UFDR_NS + "decodedData"):
            for mtype in section:
                for model in mtype:
                    if _tag(model) == "model":
                        self.by_type[model.get("type", "")].append(model)

    @staticmethod
    def _cells(model: ET.Element, skip: frozenset[str] = frozenset()) -> dict[str, str]:
        """A model's field values, its nested models' (a call's parties) included, except the
        nested lists named in skip (a chat's messages are rows of their own)."""
        out: dict[str, str] = {}

        def walk(el: ET.Element) -> None:
            for child in el:
                tag = _tag(child)
                if tag in ("multiModelField", "modelField") and child.get("name") in skip:
                    continue
                if tag == "field":
                    for v in child:
                        if _tag(v) == "value" and v.text is not None:
                            key = child.get("name", "")
                            n = 1
                            while key in out:
                                n += 1
                                key = f"{child.get('name', '')}#{n}"
                            out[key] = v.text
                walk(child)

        walk(model)
        return out

    @staticmethod
    def _nested(model: ET.Element, name: str) -> list[ET.Element]:
        return [
            c
            for f in model
            if _tag(f) in ("multiModelField", "modelField") and f.get("name") == name
            for c in f
            if _tag(c) == "model"
        ]

    def _message_row(self, locator: str, chat: ET.Element, message: ET.Element) -> Row:
        """A chat message's own fields, with its chat's participants (whom it went to)."""
        cells = self._cells(message)
        for k, v in self._cells(chat, NESTED_ROWS).items():
            if k.split("#", 1)[0] in ("Identifier", "Name"):
                cells[f"chat {k}"] = v
        return Row(locator, cells, self._owner_side(message))

    def _owner_side(self, message: ET.Element) -> str | None:
        """outgoing when the phone's owner is the message's From party, incoming when the owner
        is one of its To parties, else None. Each party is read on its own: a party may lack
        the IsPhoneOwner field."""
        sides = set()
        # a message holds its parties under From and To (a call under Parties)
        parties = [x for f in ("From", "To", "Parties") for x in self._nested(message, f)]
        for party in parties:
            cells = self._cells(party)
            if cells.get("IsPhoneOwner", "").strip() != "True":
                continue
            role = cells.get("Role", "").strip()
            if role == "From":
                sides.add("outgoing")
            elif role == "To":
                sides.add("incoming")
        return sides.pop() if len(sides) == 1 else None

    def rows(self, locator: str) -> list[Row]:
        parts = locator.split("/")
        m = re.fullmatch(r"(\w+)\[(\d+)\]", parts[0])
        if not m:
            return []
        models = self.by_type.get(m.group(1), [])
        i = int(m.group(2)) - 1
        if not 0 <= i < len(models):
            return []
        model = parent = models[i]
        for part in parts[1:]:
            pm = re.fullmatch(r"(\w+)\[(\d+)\]", part)
            if not pm:
                return []
            inner = self._nested(model, pm.group(1))
            k = int(pm.group(2)) - 1
            if not 0 <= k < len(inner):
                return []
            parent, model = model, inner[k]
        if parent is not model and parts[-1].startswith("Messages["):
            return [self._message_row(locator, parent, model)]
        return [Row(locator, self._cells(model, NESTED_ROWS))]

    def all_rows(self, type_name: str) -> list[Row]:
        """Each model of a type as a row; a chat's messages each a row of their own, so a
        message's time and text are checked against that one message, not its whole chat."""
        out = []
        for i, m in enumerate(self.by_type.get(type_name, [])):
            loc = f"{type_name}[{i + 1}]"
            out.append(Row(loc, self._cells(m, NESTED_ROWS)))
            for k, msg in enumerate(self._nested(m, "Messages")):
                out.append(self._message_row(f"{loc}/Messages[{k + 1}]", m, msg))
        return out


def open_package(path: Path, work: Path) -> Lava | Ufdr:
    with zipfile.ZipFile(path) as zf:
        names = zf.namelist()
    if any(n.endswith(LAVA_DB) for n in names):
        return Lava(path, work)
    if any(n.rsplit("/", 1)[-1] == "report.xml" for n in names):
        return Ufdr(path, work)
    raise SystemExit(f"{path}: neither a LEAPP output zip nor a UFDR")


# ------------------------------------------------------------------ the case's records


@dataclass
class Rec:
    id: str
    source: str
    locator: str
    kind: str
    body: str | None
    ts_utc: str | None
    ts_raw: str | None
    duration_s: int | None
    parties: list[str]
    # the app Mabillon stored for it (a message's thread's, a call's own), when the case has it
    app: str | None = None


def case_records(case_db: Path) -> dict[str, Rec]:
    c = sqlite3.connect(f"file:{case_db}?mode=ro", uri=True)
    acct = dict(c.execute("SELECT id, identifier FROM accounts"))
    recs: dict[str, Rec] = {}
    rcpt = defaultdict(list)
    for mid, aid in c.execute("SELECT message_id, account_id FROM message_recipients"):
        rcpt[mid].append(acct.get(aid) or "")
    try:
        thread_app = dict(
            c.execute("SELECT m.id, t.app FROM messages m JOIN threads t ON t.id = m.thread_id")
        )
    except sqlite3.OperationalError:  # a case database without threads (the unit tests')
        thread_app = {}
    for rid, sid, loc, body, ts, raw, snd in c.execute(
        "SELECT id, source_id, locator, body, ts_utc, ts_raw, sender_account_id FROM messages"
    ):
        recs[rid] = Rec(
            rid, sid, loc, "message", body, ts, raw, None, [acct.get(snd) or ""] + rcpt[rid],
            thread_app.get(rid),
        )  # fmt: skip
    for rid, sid, loc, ts, raw, dur, a, b, app in c.execute(
        "SELECT id, source_id, locator, ts_utc, ts_raw, duration_s, from_account_id,"
        " to_account_id, app FROM calls"
    ):
        recs[rid] = Rec(
            rid, sid, loc, "call", None, ts, raw, dur, [acct.get(a) or "", acct.get(b) or ""],
            app,
        )  # fmt: skip
    for rid, sid, loc, name, ident in c.execute(
        "SELECT id, source_id, locator, name, identifier FROM contacts"
    ):
        recs[rid] = Rec(rid, sid, loc, "contact", name, None, None, None, [ident or ""])
    return recs


_ISO_STAMP = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})")


def tool_times(case_db: Path) -> set[str]:
    """Every time the tool itself stored: each column named at_utc or *_at_utc (a run's start, a
    file's import, a decision, a log entry), and each time written inside a log entry's payload
    (a run's end). A record's own time (ts_utc) is not among them."""
    c = sqlite3.connect(f"file:{case_db}?mode=ro", uri=True)
    out: set[str] = set()
    tables = [r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type = 'table'")]
    for t in tables:
        cols = [r[1] for r in c.execute(f"PRAGMA table_info('{t}')")]  # noqa: S608 - names from the db
        for col in cols:
            if col == "at_utc" or col.endswith("_at_utc"):
                out.update(v for (v,) in c.execute(f'SELECT "{col}" FROM "{t}"') if v)  # noqa: S608
        if t == "audit_log" and "payload_json" in cols:
            for (v,) in c.execute("SELECT payload_json FROM audit_log"):
                out.update(_ISO_STAMP.findall(v or ""))
    c.close()
    return out


def cited_record_ids(case_db: Path) -> set[str]:
    c = sqlite3.connect(f"file:{case_db}?mode=ro", uri=True)
    ids = {r[0] for r in c.execute("SELECT record_id FROM evidence_items")}
    for (j,) in c.execute("SELECT record_ids_json FROM check_results"):
        ids.update(json.loads(j or "[]"))
    return ids


# ------------------------------------------------------------------ what counts as traced


def _digits(s: str) -> str:
    return re.sub(r"\D", "", s)


def _fold(s: str) -> str:
    return " ".join(s.split())


class Universe:
    """Every text a cited span may come from, joined with a separator no span holds."""

    SEP = "\x00"

    def __init__(self) -> None:
        self.parts: dict[str, list[str]] = defaultdict(list)
        self._joined: dict[str, str] = {}
        self._folded: dict[str, str] = {}
        self._lower: dict[str, str] = {}

    def add(self, origin: str, text: str) -> None:
        if text:
            self.parts[origin].append(text)

    def freeze(self) -> None:
        for k, v in self.parts.items():
            self._joined[k] = self.SEP.join(v)
            self._folded[k] = self.SEP.join(_fold(x) for x in v)
            self._lower[k] = self._joined[k].casefold()

    def origin_of(self, span: str) -> str | None:
        for k, j in self._joined.items():
            if span in j:
                return k
        f = _fold(span)
        for k, j in self._folded.items():
            if f and f in j:
                return k + " (spacing folded)"
        return None

    def origin_folded_case(self, span: str) -> bool:
        low = span.casefold()
        return any(low in j for j in self._lower.values())

    def token_known(self, token: str) -> bool:
        return any(token in j for j in self._joined.values())


# Words of Mabillon's own record lines and placeholders ("[call] incoming unknown call from X to
# unknown, duration 96 s", "1705345982 (LEAPP UTC epoch)", "(untitled)").
# The report's audit log shows each action's fields ("claim_id: V001; text: ..."). These keys
# quote an input; every other field is an id or an examiner's note.
_PAYLOAD_RE = re.compile(r"^[a-z_]+: ")
_FIELD_SPLIT = re.compile(r"; (?=[a-z_]+: )")
QUOTING_FIELDS = frozenset({"text", "quote", "body"})
# Mabillon's own ids, which a line may print beside source text ("(dev:ios17).")
_CASE_ID_RE = re.compile(r"\(?(?:acct|person|dev|stip|link|para|contact):[^\s()]+\)?\.?")

MABILLON_WORDS = frozenset(
    {
        "[call]", "[contact]", "incoming", "outgoing", "missed", "unknown", "call", "calls",
        "from", "to", "duration", "not given", "s", "LEAPP UTC epoch", "UTC epoch seconds",
        "(untitled)", "(no name)",
        "(no file name)", "this phone", "used", "Phone", "FaceTime", "video", "audio", "Calls",
        "Messages",
    }
)  # fmt: skip

_PAIRS = {"(": ")", "[": "]", "{": "}", "“": "”"}


def unbalanced(span: str) -> bool:
    for o, c in _PAIRS.items():
        if span.count(o) != span.count(c):
            return True
    return span.count('"') % 2 == 1


# ------------------------------------------------------------------ the pages

_Q_RE = re.compile(r'<span class="q">(.*?)</span>', re.S)
_JOIN_RE = re.compile(r'</span>(\s*|(?:</?mark>)+)<span class="q">')
_Q_OPEN = '<span class="q">'


def _join_cited(m: re.Match[str]) -> str:
    """Join two cited spans written side by side: the gap's spacing stays, inline marks go.
    Leaves the text as it is when the closing </span> ends anything but a cited span."""
    opened = m.string.rfind("<span", 0, m.start())
    if not m.string.startswith(_Q_OPEN, opened) or "</span>" in m.string[opened : m.start()]:
        return m.group(0)
    gap = m.group(1)
    return "" if gap.startswith("<") else gap


# A Timeline row's record line on the screen (ui/timeline_rows.compared_line): a lead (the
# local time read out, or UTC and "(phone zone unknown)" for a phone with no zone, or only
# "Printed <raw>" for a record with no usable time; the time as printed when the row needs it;
# how far off), then the record's words and its place in its file
# the lead's own forms: the time read out (with the no-zone note and the printed time when
# the row needs them), or only the printed time, then how far off; or how far off alone
# what Mabillon writes beside a raw time that is a bare number of seconds (epoch_note)
_EPOCH_NOTE = r"(?: \(UTC epoch seconds\))?"
_TL_LEAD = (
    r"(?:(?:<span class='lt' title='[^']*'>[^<]*</span>(?: \((?:phone|device) zone unknown\))?"
    r"(?:, printed <span class=\"q\">[^<]*</span>" + _EPOCH_NOTE + r")?"
    r"|Printed <span class=\"q\">[^<]*</span>" + _EPOCH_NOTE + r"): )?"
    r"(?:<span class='d-(?:ok|flag)'>|not compared: )"
)
_TL_START = re.compile(r"<li>" + _TL_LEAD)
_TL_MARKS = ("<span class='lt'", "<span class='d-ok'>", "<span class='d-flag'>", "Printed <")
_TL_ROW = re.compile(
    r"<li>(?P<lead>" + _TL_LEAD + r"(?:(?!</li>|<li>|<br>).)*)<br>"
    r"(?P<what>(?:(?!</li>|<li>).)*?) <span class='meta'>"
    r"(?P<place>(?:(?!</li>|<li>).)*)</span></li>",
    re.S,
)
_TL_PRINTED = re.compile(r"[Pp]rinted <span class=\"q\">([^<]+)</span>")
_INNER_LI = re.compile(r"<li>(?:(?!<li>|</li>).)*</li>", re.S)
# A call's length at the end of its line, in the screen's reading words ("2 min 3 s",
# "1 h 4 min") or in seconds ("123 s", "duration 123 s")
_READ_LENGTH = re.compile(
    r", (?:duration not given|(?:duration )?"
    r"(?:\d+ h(?: \d+ min)?(?: \d+ s)?|\d+ min(?: \d+ s)?|\d+ s))$"
)


def reading_seconds(length: str) -> int:
    """'2 min 3 s' -> 123; '1 h 4 min' -> 3840; '96 s' -> 96."""
    unit = {"h": 3600, "min": 60, "s": 1}
    return sum(int(n) * unit[u] for n, u in re.findall(r"(\d+) (h|min|s)\b", length))


_MSG_RE = re.compile(r"<div class='msg[^']*'>(.*?)</div></div>(?=<div class='msg|</div>)", re.S)
_LT_RE = re.compile(r"<span class='lt' title='([^']+)'>([^<]+)</span>")
_LOCAL_RE = re.compile(
    r"\b(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}) ([A-Z]{2,5})(?: \(UTC([+-]\d{2}):(\d{2})\))?"
)
# what a time of a phone with no known zone carries after it
_NO_ZONE_RE = re.compile(r" \((?:phone|device) zone unknown\)$")
_UTC_RE = re.compile(r"\bUTC (\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z)")
_RECID = r"(?:msg|call|contact|loc):[A-Za-z0-9_.-]+:[^\s<'\"·|]+"
_LOCAL = r"\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2} [A-Z]{2,5}(?: \(UTC[+-]\d{2}:\d{2}\))?"
_RAW = (
    r"(?:<span class=\"q\">(?P<raw>[^<]+)</span>" + _EPOCH_NOTE + r"|"
    r"(?P<rawb>[^<;:()]+(?: \([^<()]*\))?))"
)
# Where a page shows one record with its time. Each pattern gives the record id and the shown
# UTC time, local time and printed raw value (any may be missing).
_MENTIONS = (
    # claim page card, "As exported" fold: UTC, printed raw, then the record id in mono
    re.compile(
        r"As exported:</span>(?P<body>(?:(?!</p>).)*?UTC (?P<utc>\S+Z), as printed "
        + _RAW
        + r")</p>(?:(?!<div class='item').){0,600}?<span class='mono'>[^<]*· (?P<id>"
        + _RECID
        + r")</span>",
        re.S,
    ),
    # report evidence row: the record line, then the source cell with the record id
    re.compile(
        r"<tr id='ev:[^']+'>(?:(?!</tr>).)*?UTC (?P<utc>\S+Z), as printed "
        + _RAW
        + r"(?:(?!</tr>).)*?<td class='mono'>[^<]*<br>(?P<id>"
        + _RECID
        + r")</td>",
        re.S,
    ),
    # Timeline record line: local time, printed raw, then the record id
    re.compile(
        r"<li>(?P<local>"
        + _LOCAL
        + r"), printed "
        + _RAW
        + r":(?:(?!</li>).)*?· (?P<id>"
        + _RECID
        + r")</span></li>",
        re.S,
    ),
    # Timeline "Exported values" fold (the screen's rows, since #291): local time, the stored
    # UTC value, printed raw, then the file, locator and record id
    re.compile(
        r"<li>(?P<local>"
        + _LOCAL
        + r")(?: \(stored as (?P<utcs>\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}) UTC\))?"
        + r"(?:, printed "
        + _RAW
        + r")? <span class='mono'>(?:(?!</li>).)*?· (?P<id>"
        + _RECID
        + r")</span></li>",
        re.S,
    ),
    # a check line: "<record id> at <local time> (printed <raw>)"
    re.compile(
        r"(?P<id>" + _RECID + r") at (?P<local>" + _LOCAL + r")(?: \(printed " + _RAW + r"\))?"
    ),
)


def _text(fragment: str) -> str:
    return html.unescape(re.sub(r"<[^>]+>", "", fragment))


class Tracer:
    def __init__(
        self,
        case_db: Path,
        packages: dict[str, Path],
        zones: dict[str, str],
        claims: Path | None,
        document: Path | None,
        definitions: Path | None,
    ) -> None:
        # each phone's LAVA database is copied out of its zip (gigabytes): close() removes it
        self.work = Path(tempfile.mkdtemp(prefix="trace-"))
        try:
            self._load(case_db, packages, zones, claims, document, definitions)
        except BaseException:
            self.close()
            raise

    def close(self) -> None:
        for pk in getattr(self, "pk", {}).values():
            if isinstance(pk, Lava):
                pk.close()
        shutil.rmtree(self.work, ignore_errors=True)

    def __enter__(self) -> Tracer:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def _load(
        self,
        case_db: Path,
        packages: dict[str, Path],
        zones: dict[str, str],
        claims: Path | None,
        document: Path | None,
        definitions: Path | None,
    ) -> None:
        self.recs = case_records(case_db)
        self.stored_times = tool_times(case_db)
        self.zones = {k: ZoneInfo(v) for k, v in zones.items()}
        self.pk = {sid: open_package(p, self.work) for sid, p in packages.items()}
        # the case's own name, which the screens show, is its database's file name
        self.files = {p.name for p in packages.values()} | {case_db.stem}
        self._rows: dict[str, list[Row]] = {}
        self.labels: dict[tuple[str, str], list[str]] = defaultdict(list)
        # (page, phone or None, locator, app) of each evidence card, read against the stored app
        self.app_cards: list[tuple[str, str | None, str, str]] = []
        self.u = Universe()
        # every original row behind a record of the case: its cells may be cited
        by_table: dict[tuple[str, str], None] = {}
        for r in self.recs.values():
            if r.source in self.pk:
                head = (
                    r.locator.split("/", 1)[0]
                    if isinstance(self.pk[r.source], Lava)
                    else re.sub(r"\[\d+\]$", "", r.locator.split("/", 1)[0])
                )
                by_table[(r.source, head)] = None
        self.all: list[tuple[str, Row]] = []
        for sid, head in by_table:
            for row in self.pk[sid].all_rows(head):
                self.all.append((sid, row))
                for v in row.texts():
                    self.u.add("source", v)
            if isinstance(self.pk[sid], Ufdr):
                # nested models (chat messages) are their own rows too
                for m in self.pk[sid].by_type.get(head, []):
                    for el in m.iter(UFDR_NS + "model"):
                        if el is not m:
                            row = Row(f"{head} (nested)", Ufdr._cells(el))
                            self.all.append((sid, row))
                            for v in row.texts():
                                self.u.add("source", v)
        for p in self.pk.values():
            for v in getattr(p, "manifest_texts", []):
                self.u.add("source manifest", v)
        if claims is not None:
            for line in claims.read_text(encoding="utf-8").splitlines():
                if line.strip():
                    self.u.add("document", json.loads(line).get("text", ""))
        if document is not None:
            out = subprocess.run(  # noqa: S603 - fixed arguments
                ["pdftotext", "-enc", "UTF-8", str(document), "-"],  # noqa: S607 - poppler on PATH
                capture_output=True,
                check=True,
                text=True,
            ).stdout
            self.u.add("document", out)
            self.u.add("file name", document.name)
        for f in self.files:
            self.u.add("file name", f)
        # each phone's zone by name: given by the examiner or read from the phone's report
        for z in zones.values():
            self.u.add("zone", z)
        if definitions is not None:
            d = json.loads(definitions.read_text(encoding="utf-8"))
            for k, v in d.items():
                self.u.add("examiner", k)
                if isinstance(v, str):
                    self.u.add("examiner", v)
                elif isinstance(v, dict):
                    for spec in v.values():
                        for x in spec.values() if isinstance(spec, dict) else ():
                            self.u.add("examiner", str(x))
        self.u.freeze()
        # every original row by each second it holds, for message bubbles
        self.at_time: dict[datetime, list[tuple[str, Row]]] = defaultdict(list)
        for sid, row in self.all:
            for t in {t.replace(microsecond=0) for _k, t in row.times()}:
                self.at_time[t].append((sid, row))
        self.by_file = {p.name: sid for sid, p in packages.items()}
        self.by_locator = {(r.source, r.locator): r for r in self.recs.values()}
        # Mabillon's own words, which a cited span may hold beside source text (a separate
        # finding): the app and device names the case gives, and the words of its record lines
        c = sqlite3.connect(f"file:{case_db}?mode=ro", uri=True)
        vocab = {
            r[0]
            for q in (
                "SELECT DISTINCT app FROM threads",
                "SELECT DISTINCT app FROM calls",
                "SELECT DISTINCT label FROM devices",
            )
            for r in c.execute(q)
            if r[0]
        } | MABILLON_WORDS
        # whole words only, and the separators Mabillon puts between them ("A / B", "Name: x")
        words = "|".join(re.escape(w) for w in sorted(vocab, key=len, reverse=True))
        self.vocab = re.compile(
            rf"(?<![\w.@])(?:{words})(?![\w@]|\.\w)|\s+/\s+|[;,:]\s+|\s*\((?=this phone\))",
            re.IGNORECASE,
        )

    # ---- rows

    def rows_of(self, rec_id: str) -> list[Row]:
        if rec_id not in self._rows:
            r = self.recs.get(rec_id)
            self._rows[rec_id] = (
                self.pk[r.source].rows(r.locator) if r is not None and r.source in self.pk else []
            )
        return self._rows[rec_id]

    def check_page(self, page: str, text: str, rep: Report) -> None:
        """Every check one page gets. The fault planter runs these same checks, so a check
        added here is tested by it too."""
        self.spans(page, text, rep)
        self.bubbles(page, text, rep)
        self.blocks(page, text, rep)
        self.ev_recs(page, text, rep)
        self.rec_tables(page, text, rep)
        self.tl_rows(page, text, rep)
        self.tool_stamps(page, text, rep)

    # ---- 0. times the tool itself stored (screen_records.stamp, after #310)

    def tool_stamps(self, page: str, text: str, rep: Report) -> None:
        """A time the tool stored (a run's start, a file's import, a decision, a log entry),
        shown in reading words with the stored value as its title. The title must be a value
        the case stores, and the words must read that value in UTC to the second. A record's
        time (a phone-local title) is read by the record checks instead."""
        for lt in _LT_RE.finditer(text):
            title = html.unescape(lt.group(1))
            if _LOCAL_RE.search(title):
                continue
            rep.counts["tool-stored times shown"] += 1
            shown = f"{lt.group(2)} ({title})"
            try:
                t = datetime.fromisoformat(title.replace("Z", "+00:00"))
            except ValueError:
                t = None
            if t is None or t.utcoffset() is None:
                rep.add(UNTRACED, page, shown, "a time that is neither a record's nor a stored one")
                continue
            if title not in self.stored_times:
                rep.add(WRONG_TIME, page, shown, "a time the case does not store")
            words = reading_text(t.astimezone(UTC).replace(tzinfo=None), "UTC")
            if " ".join(html.unescape(lt.group(2)).split()) != words:
                rep.add(WRONG_TIME, page, shown, f"its stored value reads {words!r}")

    # ---- 1. cited spans

    def spans(self, page: str, text: str, rep: Report) -> None:
        # Spans written side by side (a claim printed sentence by sentence) are one citation.
        # Inline marks between them (a quoted message highlighted inside its paragraph) do not
        # end the citation either.
        # Only a cited span joins the next: a label ("Quoted:", "As exported:") or a link arrow
        # closed by the same </span> stays apart, or the span after it is never read
        # (independent re-run of the tracer, 2026-12-15).
        text = _JOIN_RE.sub(_join_cited, text)
        for raw in _Q_RE.findall(text):
            span = html.unescape(raw)
            rep.counts["spans"] += 1
            origin = self.u.origin_of(span)
            if origin is not None:
                if unbalanced(span) and not unbalanced_in_origin(span, self.u):
                    if origin.startswith("source"):
                        # a quote of part of a record (a label's verified quote): its message is
                        # shown whole beside it and checked there
                        rep.counts["spans quoting part of a source text"] += 1
                    else:
                        rep.add(CUT, page, span, f"from the {origin}, but its marks do not pair")
                else:
                    rep.counts[f"spans from {origin}"] += 1
                continue
            stripped = span.strip()
            if stripped != span and self.u.origin_of(stripped):
                rep.add(WHITESPACE, page, span, "traces once spacing at its ends is dropped")
                continue
            if span.startswith("Linked by "):
                rep.add(COMPOSED, page, span[:120], "an examiner's link note shown as cited text")
                continue
            if _PAYLOAD_RE.match(span):
                # an audit log entry's fields: ids, examiner notes and the claim's own text.
                # Only the fields that quote an input must trace, exactly.
                fields = [f.split(": ", 1) for f in _FIELD_SPLIT.split(span)]
                bad = [v for k, v in fields if k in QUOTING_FIELDS and not self.u.origin_of(v)]
                if bad:
                    rep.add(UNTRACED, page, bad[0], "an audit log field that quotes no input")
                else:
                    rep.add(COMPOSED, page, span[:120], "an audit log entry shown as cited text")
                continue
            # Mabillon's words beside source text: every piece left once its own words are
            # taken out must be one source text, exactly
            if self._traces_in_pieces(span) or self._party_list(span):
                rep.add(COMPOSED, page, span, "Mabillon's words inside a cited span")
            elif self.u.origin_folded_case(span):
                rep.add(UNTRACED, page, span, "the source's words with their letter case changed")
            else:
                rep.add(UNTRACED, page, span, "no input holds this text")

    def _piece(self, x: str) -> bool:
        return bool(
            self.u.origin_of(x) or self.u.origin_of(x.strip("()[].")) or _CASE_ID_RE.fullmatch(x)
        )

    def _party(self, x: str) -> bool:
        """One party as Mabillon prints it: "identifier (name)", each part one source text."""
        m = re.fullmatch(r"(.+?) \((.+)\)", x)
        return m is not None and all(self._piece(y) for y in m.groups())

    def _traces_in_pieces(self, span: str) -> bool:
        # a call's length in reading words ("1 min 36 s") is its stored seconds ("96 s")
        length = _READ_LENGTH.search(span)
        if length is not None and re.search(r" (?:h|min)\b", length.group(0)):
            span = f"{span[: length.start()]}, {reading_seconds(length.group(0))} s"
        pieces = [x.strip() for x in self.vocab.split(span) if re.search(r"\w", x)]
        return pieces != [span] and all(self._piece(x) or self._party(x) for x in pieces)

    def _party_list(self, span: str) -> bool:
        """A party, or one party a line: "identifier name" or "identifier (name)", each part
        one source text (a chat's members, a party read from a call)."""
        for line in span.split("\n"):
            line = line.strip()
            if not line or self._piece(line) or self._traces_in_pieces(line):
                continue
            if self._party(line):
                continue
            # "identifier name", split at whichever space makes both parts source texts
            if not any(
                self._piece(line[:i]) and self._piece(line[i + 1 :])
                for i, c in enumerate(line)
                if c == " "
            ):
                return False
        return "\n" in span.strip() or bool(re.search(r"\s", span.strip()))

    # ---- 2. message bubbles

    def bubbles(self, page: str, text: str, rep: Report) -> None:
        starts = [m.start() for m in re.finditer(r"<div class='msg[ '>]", text)]
        cards = [
            (m.start(), self.recs[m.group(1)].source)
            for m in re.finditer(r"<div class='item' id='[^'|]*\|(" + _RECID + r")\|", text)
            if m.group(1) in self.recs
        ]
        for i, at in enumerate(starts):
            card = [sid for pos, sid in cards if pos < at]
            only = card[-1] if card else None
            seg = text[at : starts[i + 1] if i + 1 < len(starts) else at + 4000]
            seg = seg.split("<p class='ev-rec'>", 1)[0]
            bm = re.search(r"<div class='body'><span class=\"q\">(.*?)</span></div>", seg, re.S)
            lt = _LT_RE.search(seg)
            if bm is None or lt is None:
                continue
            body = html.unescape(bm.group(1))
            who = re.search(r"<div class='who2' title='([a-z]+)'>(.*?)</div>", seg, re.S)
            rep.counts["message bubbles"] += 1
            t = self.local_to_utc(lt.group(1))
            if t is None:
                rep.add(WRONG_TIME, page, lt.group(1), "a local time this tracer cannot read")
                continue
            if not self.reading_agrees(lt.group(1), lt.group(2)):
                rep.add(WRONG_TIME, page, f"{lt.group(2)} / {lt.group(1)}", "the two forms differ")
            if body.startswith("[call] ") or body.startswith("[contact] "):
                # Mabillon's line for a call, styled as cited: its words are checked as a span;
                # here its time, its number and its direction
                rep.add(
                    COMPOSED, page, body[:80], "a record line Mabillon wrote, shown as cited text"
                )
                rows = [row for row in self._at(t, only) if self._has_ids(row, body)]
                if body.startswith("[call] "):
                    rows, told = _call_rows(rows, body)
                    if not told and len({_direction(r) for r in rows} - {None}) > 1:
                        rep.add(
                            UNTRACED,
                            page,
                            f"{body[:80]!r} at {lt.group(1)}",
                            "a call whose row cannot be told from the other rows at its second",
                        )
            elif body:
                rows = [row for row in self._at(t, only) if body in row.texts()]
                if not rows:
                    trimmed = [
                        row
                        for row in self._at(t, only)
                        if any(v.strip() == body.strip() for v in row.texts())
                    ]
                    if trimmed:
                        rep.add(
                            WHITESPACE,
                            page,
                            f"{body[:80]!r} at {lt.group(1)}",
                            "its row's text has more spacing at its ends",
                        )
                        rows = trimmed
            else:
                rows = self._at(t, only)
            if not rows:
                same_text = bool(body) and any(body in r.texts() for _s, r in self.all)
                rep.add(
                    WRONG_TIME if same_text else WRONG_VALUE,
                    page,
                    f"{body[:80]!r} at {lt.group(1)}",
                    "no original row has this text at this second"
                    + (" (the text is there at another time)" if same_text else ""),
                )
                continue
            if who is not None:
                shown_ids = _ids_in(html.unescape(re.sub(r"<[^>]+>", " ", who.group(2))))
                if shown_ids and not any(
                    all(self._row_has(row, x) for x in shown_ids) for row in rows
                ):
                    rep.add(
                        WRONG_VALUE,
                        page,
                        f"{', '.join(shown_ids)} on {body[:40]!r} at {lt.group(1)}",
                        "a party shown is not in the message's original row",
                    )
                d = who.group(1)
                if d in ("incoming", "outgoing") and all(_direction(r) is None for r in rows):
                    rep.add(
                        UNSTATED,
                        page,
                        f"{d} on {body[:40]!r} at {lt.group(1)}",
                        "no cell of the original row states a direction",
                    )
                # a copy of the message that states no direction (a UFDR text held twice)
                # neither agrees nor disagrees: only the stated ones are compared
                elif d in ("incoming", "outgoing") and d not in {_direction(r) for r in rows}:
                    rep.add(
                        WRONG_VALUE,
                        page,
                        f"{d} on {body[:40]!r} at {lt.group(1)}",
                        "the original row gives the other direction",
                    )

    def _at(self, t: datetime, source: str | None) -> list[Row]:
        """The original rows at this second; only the card's own phone's, inside a card (the
        other phone holds its own copy of a call between the two)."""
        return [row for sid, row in self.at_time.get(t, []) if source is None or sid == source]

    @staticmethod
    def _row_has(row: Row, ident: str) -> bool:
        d = _digits(ident)
        if len(d) >= 7:
            return any(d[-10:] in _digits(v) for v in row.texts())
        return any(ident in v for v in row.texts())

    def _has_ids(self, row: Row, line: str) -> bool:
        return all(self._row_has(row, x) for x in _ids_in(line))

    def local_to_utc(self, s: str) -> datetime | None:
        m = _LOCAL_RE.fullmatch(_NO_ZONE_RE.sub("", s.strip()))
        if m and m.group(3) is None and m.group(2) == "UTC":
            # a phone with no known zone: the screen shows the UTC value itself
            return datetime.fromisoformat(m.group(1)).replace(tzinfo=UTC)
        if not m or m.group(3) is None:
            return None
        off = timedelta(
            hours=int(m.group(3)), minutes=int(m.group(4)) * (1 if m.group(3)[0] != "-" else -1)
        )
        naive = datetime.fromisoformat(m.group(1))
        return (naive - off).replace(tzinfo=UTC)

    @staticmethod
    def reading_agrees(title: str, reading: str) -> bool:
        m = _LOCAL_RE.fullmatch(_NO_ZONE_RE.sub("", title.strip()))
        if not m:
            return False
        d = datetime.fromisoformat(m.group(1))
        want = reading_text(d, m.group(2))
        return " ".join(reading.split()) == want

    # ---- 3. blocks that show one record

    def blocks(self, page: str, text: str, rep: Report) -> None:
        for pat in _MENTIONS:
            for m in pat.finditer(text):
                rid = m.group("id")
                rec = self.recs.get(rid)
                if rec is None:
                    rep.add(NO_ROW, page, rid, "a record id the case does not hold")
                    continue
                rep.counts["record mentions"] += 1
                rows = self.rows_of(rid)
                if not rows:
                    rep.add(NO_ROW, page, rid, f"no original row at {rec.locator}")
                    continue
                times = {t.replace(microsecond=0) for row in rows for _k, t in row.times()}
                g = m.groupdict()
                utc = g.get("utc") or g.get("utcs")
                if utc:
                    rep.counts["UTC times shown"] += 1
                    t = datetime.fromisoformat(utc.replace("Z", "+00:00"))
                    t = (t if t.tzinfo else t.replace(tzinfo=UTC)).replace(microsecond=0)
                    if t not in times:
                        rep.add(
                            WRONG_TIME,
                            page,
                            f"UTC {utc} for {rid}",
                            "not a timestamp of its original row",
                        )
                if g.get("local"):
                    rep.counts["local times shown"] += 1
                    lm = _LOCAL_RE.fullmatch(g["local"])
                    t = (
                        self.local_to_utc(g["local"])
                        if lm and lm.group(3)
                        else self.abbrev_local(lm.group(1), lm.group(2), rec.source)
                        if lm
                        else None
                    )
                    if t is None or t not in times:
                        rep.add(
                            WRONG_TIME,
                            page,
                            f"{g['local']} for {rid}",
                            "not a timestamp of its original row, in its phone's zone",
                        )
                raw = g.get("raw") or g.get("rawb")
                if raw:
                    rep.counts["raw times shown"] += 1
                    value = html.unescape(raw).split(" (")[0].strip()
                    self._printed(page, value, rec, rows, rep)

    @staticmethod
    def _printed(page: str, value: str, rec: Rec, rows: list[Row], rep: Report) -> None:
        """A printed raw value must be a cell of the record's row, and the one its time was
        read from: another time cell of the same row (a read or delivered time a second
        later, v5 V121) is not the record's printed value."""
        if not any(value == v for row in rows for v in row.texts()):
            rep.add(
                WRONG_VALUE, page, f"printed {value} for {rec.id}", "not a cell of its original row"
            )
        elif not rec.ts_raw:
            # Mabillon prints the raw value it stored; one shown for a record that stores none
            # cannot be tied to the cell its time came from
            rep.add(
                WRONG_VALUE,
                page,
                f"printed {value} for {rec.id}",
                "a printed value for a record that stores none",
            )
        elif value != rec.ts_raw.split(" (")[0].strip():
            rep.add(
                WRONG_VALUE,
                page,
                f"printed {value} for {rec.id}",
                "another cell of its row, not the one its time was read from",
            )

    def abbrev_local(self, local: str, abbr: str, source: str) -> datetime | None:
        zone = self.zones.get(source)
        if zone is None:
            return None
        naive = datetime.fromisoformat(local)
        for fold in (0, 1):
            aware = naive.replace(tzinfo=zone, fold=fold)
            if aware.tzname() == abbr:
                return aware.astimezone(UTC)
        return datetime.min.replace(tzinfo=UTC)  # an abbreviation the zone never uses here

    _EV_REC_LINE = re.compile(r"<p class='ev-rec'>(.*?)</p>", re.S)

    def ev_recs(self, page: str, text: str, rep: Report) -> None:
        """An evidence card's record line: its parties, its local time, its file and locator."""
        for m in self._EV_REC_LINE.finditer(text):
            line = m.group(1)
            loc = re.search(r"<span class='mono'>([^<]+)</span>", line)
            files = [html.unescape(x) for x in re.findall(r'<span class="q">([^<]+)</span>', line)]
            sid = next((self.by_file[f] for f in files if f in self.by_file), None)
            if loc is None or sid is None:
                continue
            rec = self.by_locator.get((sid, html.unescape(loc.group(1))))
            if rec is None:
                rep.add(NO_ROW, page, f"{sid} {loc.group(1)}", "a locator the case does not hold")
                continue
            rows = self.rows_of(rec.id)
            if not rows:
                rep.add(NO_ROW, page, rec.id, f"no original row at {rec.locator}")
                continue
            rep.counts["record lines"] += 1
            times = {t.replace(microsecond=0) for row in rows for _k, t in row.times()}
            for lt in _LT_RE.finditer(line):
                t = self.local_to_utc(lt.group(1))
                if t is None or t not in times or not self.reading_agrees(lt.group(1), lt.group(2)):
                    rep.add(
                        WRONG_TIME,
                        page,
                        f"{lt.group(1)} for {rec.id}",
                        "not a timestamp of its original row, in its phone's zone",
                    )
            before = line.split(" in <span", 1)[0]
            for x in _ids_in(html.unescape(re.sub(r"<[^>]+>", " ", before))):
                if not any(self._row_has(row, x) for row in rows):
                    rep.add(
                        WRONG_VALUE,
                        page,
                        f"{x} for {rec.id}",
                        "a party shown is not in its original row",
                    )

    def _placed(self, place: str) -> tuple[Rec | None, tuple[str, str] | None, str | None]:
        """The record a place names: the one its link opens, else the one at the file and
        locator it shows. Gives (record, (source, locator) shown or None, id for a finding)."""
        ctx = self._RECS_ID.search(place)
        loc = re.search(r"<span class='mono'>([^<]+)</span>", place)
        files = [html.unescape(x) for x in re.findall(r'<span class="q">([^<]+)</span>', place)]
        sid = next((self.by_file[f] for f in files if f in self.by_file), None)
        shown = (sid, html.unescape(loc.group(1))) if loc is not None and sid else None
        if ctx is not None:
            rid = urllib.parse.unquote(html.unescape(ctx.group(1)))
            return self.recs.get(rid), shown, rid
        if shown is None:
            return None, None, None
        return self.by_locator.get(shown), shown, f"{shown[0]} {shown[1]}"

    def tl_rows(self, page: str, text: str, rep: Report) -> None:
        """A Timeline row's record line (the screen's rows, since #291): its time read out
        (local, or UTC for a phone with no zone), the time as printed when shown, a call's
        length in reading words and its parties, or a message's words, against the original
        row of the record its place names. A row with no usable time is checked on its printed
        value, words and place. A record line no pattern reads is a mismatch, so a markup
        change cannot drop rows unseen."""
        read = 0
        for m in _TL_ROW.finditer(text):
            read += 1
            lead = m.group("lead")
            rec, shown, rid = self._placed(m.group("place"))
            if rid is None:
                rep.add(UNTRACED, page, _text(m.group(0))[:120], "a Timeline row names no place")
                continue
            if rec is None:
                rep.add(NO_ROW, page, rid, "a record the case does not hold")
                continue
            if shown is not None and shown != (rec.source, rec.locator):
                rep.add(
                    WRONG_VALUE,
                    page,
                    f"{shown[1]} for {rec.id}",
                    "the place shown is not the place of the record it opens",
                )
            rows = self.rows_of(rec.id)
            if not rows:
                rep.add(NO_ROW, page, rec.id, f"no original row at {rec.locator}")
                continue
            rep.counts["timeline rows"] += 1
            lt = _LT_RE.search(lead)
            if lt is not None:
                times = {t.replace(microsecond=0) for row in rows for _k, t in row.times()}
                t = self.local_to_utc(lt.group(1))
                if t is None or t not in times or not self.reading_agrees(lt.group(1), lt.group(2)):
                    rep.add(
                        WRONG_TIME,
                        page,
                        f"{lt.group(1)} for {rec.id}",
                        "not a timestamp of its original row, in its phone's zone",
                    )
            else:
                rep.counts["timeline rows with no usable time"] += 1
            raw = _TL_PRINTED.search(lead)
            if raw is not None:
                value = html.unescape(raw.group(1)).split(" (")[0].strip()
                self._printed(page, value, rec, rows, rep)
            what = _text(m.group("what")).strip()
            if rec.kind == "call":
                self._call_line(page, what, rec, rows, rep)
            elif rec.kind == "message":
                quoted = re.search(r"\u201c(.*)\u201d", what, re.S)
                body = quoted.group(1) if quoted else what
                if body and not any(body in row.texts() for row in rows):
                    trimmed = any(v.strip() == body.strip() for row in rows for v in row.texts())
                    rep.add(
                        WHITESPACE if trimmed else WRONG_VALUE,
                        page,
                        f"{body[:60]!r} for {rec.id}",
                        "not a cell of its original row",
                    )
        lines = sum(
            1
            for li in _INNER_LI.finditer(text)
            if "<span class='meta'>" in li.group(0)
            and (
                _TL_START.match(li.group(0))
                # a lead form no pattern knows yet still shows a time or a compare mark; the
                # report's own Timeline lines are read as record mentions (blocks)
                or (
                    any(k in li.group(0) for k in _TL_MARKS)
                    and not any(p.match(text, li.start()) for p in _MENTIONS)
                )
            )
        )
        if lines > read:
            rep.add(
                UNTRACED,
                page,
                f"{lines - read} Timeline record lines",
                "Timeline record lines no check reads",
            )

    def _call_line(self, page: str, what: str, rec: Rec, rows: list[Row], rep: Report) -> None:
        """A call's line Mabillon wrote: its length is its record's, and each number or handle
        it shows is in its original row."""
        length = _READ_LENGTH.search(what)
        shown = (
            None
            if length is None or length.group(0) == ", duration not given"
            else reading_seconds(length.group(0))
        )
        if length is None or shown != rec.duration_s:
            rep.add(
                WRONG_VALUE,
                page,
                f"{what[-40:]} for {rec.id}",
                f"a call length that is not its record's ({rec.duration_s} s)",
            )
        elif shown is not None and not _row_holds_length(rows, shown):
            # read against the original row too, not only the stored value: a record no
            # claim cites gets no field check (independent re-run after #300)
            rep.add(
                WRONG_VALUE,
                page,
                f"{what[-40:]} for {rec.id}",
                "a call length its original row does not hold",
            )
        for x in _ids_in(what):
            if not any(self._row_has(row, x) for row in rows):
                rep.add(
                    WRONG_VALUE,
                    page,
                    f"{x} for {rec.id}",
                    "a party shown is not in its original row",
                )

    _RECS_ROW = re.compile(r"<tr><td class='d'>.*?</tr>", re.S)
    _RECS_ID = re.compile(r"/selection/context\?id=([^'&]+)")

    def rec_tables(self, page: str, text: str, rep: Report) -> None:
        """A claim page's table of records: each row's local time, sender and message or call
        line against the original row of its record: the one its link opens, else the one at
        the locator its place cell shows (in the file it names, when it names one). When two
        phones have a record at that locator and the cell names no file, the row must match one
        of them. A row with a place no check reads is a mismatch."""
        last_day = ""
        # the phone each table is from when its cells name no file: the note above it names the
        # one file every row is in (ui/records.py Shared.words, ui/pages.py)
        tables = []
        for t in re.finditer(r"<table class='recs'>", text):
            note = text[max(0, t.start() - 1500) : t.start()].rsplit("</table>", 1)[-1]
            note = (
                note[note.rfind("<p class='muted cited-note'>") :] if "cited-note" in note else ""
            )
            files = {
                self.by_file[f]
                for f in map(html.unescape, re.findall(r"<span class=\"q\">([^<]+)</span>", note))
                if f in self.by_file
            }
            tables.append((t.start(), next(iter(files)) if len(files) == 1 else None))
        for m in self._RECS_ROW.finditer(text):
            row_html = m.group(0)
            # an empty date cell repeats the date above it (same day); a new table starts over
            if "<table class='recs'>" in text[max(0, m.start() - 400) : m.start()]:
                last_day = ""
            got = re.search(r"<td class='d'>([^<]*)</td>", row_html)
            if got is not None and got.group(1).strip():
                last_day = html.unescape(got.group(1))
            rid = self._RECS_ID.search(row_html)
            src = re.search(r"<td class='src'>(.*?)</td>", row_html, re.S)
            if rid is not None:
                rec_id = urllib.parse.unquote(html.unescape(rid.group(1)))
                rec = self.recs.get(rec_id)
                if rec is None:
                    rep.add(NO_ROW, page, rec_id, "a record the case does not hold")
                    continue
                named = [rec]
            elif src is not None and src.group(1).strip():
                cell = src.group(1)
                loc = re.search(r"<span class='mono'>([^<]+)</span>", cell)
                if loc is None:
                    rep.add(
                        UNTRACED, page, _text(row_html)[:120], "a record table row no check reads"
                    )
                    continue
                locator = html.unescape(loc.group(1))
                file = re.match(r"(?:<a [^>]*>)?<span class=\"q\">([^<]+)</span>, ", cell)
                sid = self.by_file.get(html.unescape(file.group(1))) if file else None
                if file is None:
                    above = [s_ for pos, s_ in tables if pos < m.start()]
                    sid = above[-1] if above else None
                if file is not None and sid is None:
                    rep.add(
                        NO_ROW, page, html.unescape(file.group(1)), "a file the case does not hold"
                    )
                    continue
                named = [
                    r
                    for (s_, lc), r in self.by_locator.items()
                    if lc == locator and (sid is None or s_ == sid)
                ]
                if not named:
                    rep.add(NO_ROW, page, locator, "a locator the case does not hold")
                    continue
                if len(named) > 1:
                    # no file named in the cell or above the table: the row cannot be tied to
                    # one phone, and a match to either would let the other phone's values pass
                    rep.add(
                        UNTRACED,
                        page,
                        _text(row_html)[:120],
                        "a record table row at a locator two phones share, with no file named",
                    )
                    continue
            else:
                # an empty place: a cited id the case does not hold (ui/records.py); its row
                # must then show no time, which no check could read
                rep.counts["record table rows with no place"] += 1
                if _LT_RE.search(row_html):
                    rep.add(
                        UNTRACED, page, _text(row_html)[:120], "a record table row no check reads"
                    )
                continue
            self._table_row(page, row_html, last_day, named[0], rep)

    def _table_row(self, page: str, row_html: str, last_day: str, rec: Rec, rep: Report) -> None:
        rows = self.rows_of(rec.id)
        if not rows:
            rep.add(NO_ROW, page, rec.id, f"no original row at {rec.locator}")
            return
        rep.counts["record table rows"] += 1
        times = {t.replace(microsecond=0) for row in rows for _k, t in row.times()}
        # the table prints the date in its own column and the time of day beside it
        for lt in _LT_RE.finditer(row_html):
            t = self.local_to_utc(lt.group(1))
            reading = f"{last_day}, {lt.group(2)}" if last_day else lt.group(2)
            if t is None or t not in times or not self.reading_agrees(lt.group(1), reading):
                rep.add(
                    WRONG_TIME,
                    page,
                    f"{lt.group(1)} for {rec.id}",
                    "not a timestamp of its original row, in its phone's zone",
                )
        frm = re.search(r"<td class='from'>(.*?)</td>", row_html, re.S)
        if frm is not None:
            for x in _ids_in(html.unescape(re.sub(r"<[^>]+>", " ", frm.group(1)))):
                if not any(self._row_has(row, x) for row in rows):
                    rep.add(
                        WRONG_VALUE,
                        page,
                        f"{x} for {rec.id}",
                        "a party shown is not in its original row",
                    )
        what = re.search(r"<td class='what'><span class=\"q\">([^<]*)</span>", row_html)
        if what is not None and rec.kind == "call":
            self._call_line(page, html.unescape(what.group(1)), rec, rows, rep)
        elif what is not None and what.group(1):
            body = html.unescape(what.group(1))
            if not any(body in row.texts() for row in rows):
                trimmed = any(v.strip() == body.strip() for row in rows for v in row.texts())
                rep.add(
                    WHITESPACE if trimmed else WRONG_VALUE,
                    page,
                    f"{body[:80]} for {rec.id}",
                    "the message shown is not a cell of its original row",
                )

    # ---- 3b. app names: one table, one name

    _EV_REC = re.compile(
        r"<p class='ev-rec'>.*? in <span class=\"q\">([^<]+)</span>"
        r".*?<span class='mono'>([^<]+)</span></p>",
        re.S,
    )

    def app_labels(self, page: str, text: str) -> None:
        """The app name each evidence card shows, by the table its record comes from. An app
        name is Mabillon's word for a table, so one table must always show the same name."""
        for m in self._EV_REC.finditer(text):
            table = m.group(2).split("/", 1)[0]
            self.labels[(table, html.unescape(m.group(1)))].append(page)
            files = re.findall(
                r"<span class=\"q\">([^<]+)</span>, at <span class='mono'>", m.group(0)
            )
            sid = self.by_file.get(html.unescape(files[-1])) if files else None
            self.app_cards.append((page, sid, html.unescape(m.group(2)), html.unescape(m.group(1))))

    def app_report(self, rep: Report) -> None:
        by_table: dict[str, Counter] = defaultdict(Counter)
        for (table, app), pages in self.labels.items():
            by_table[table][app] += len(pages)
        for table, apps in sorted(by_table.items()):
            rep.counts["tables with an app name shown"] += 1
            if len(apps) > 1:
                main, _n = apps.most_common(1)[0]
                for app, _k in apps.items():
                    if app != main:
                        pages = sorted(set(self.labels[(table, app)]))
                        rep.add(
                            WRONG_VALUE,
                            ", ".join(pages[:3]),
                            f"{table} shown as {app!r}",
                            f"the same table shows as {main!r} elsewhere",
                        )
        # a table shown on one card only has no other card to agree with (v5 V136): its app
        # must also be the one stored for a record at its place
        # of its own phone, the one the card's file names; two phones at one locator never pool
        stored: dict[tuple[str, str], str] = {
            (r.source, r.locator): r.app for r in self.recs.values() if r.app
        }
        for page, sid, loc, app in self.app_cards:
            if sid is not None:
                want = {stored[(sid, loc)]} if (sid, loc) in stored else set()
            else:
                want = {a for (s_, lc), a in stored.items() if lc == loc}
                if len(want) > 1:
                    rep.add(
                        UNTRACED,
                        page,
                        f"{loc} shown as {app!r}",
                        "an app at a locator two phones share, on a card that names no file",
                    )
                    continue
            if want and app not in want:
                rep.add(
                    WRONG_VALUE,
                    page,
                    f"{loc} shown as {app!r}",
                    f"its record is stored as {' or '.join(sorted(want))!r}",
                )

    # ---- 4. stored fields of cited records

    def fields(self, rec_ids: set[str], rep: Report) -> None:
        for rid in sorted(rec_ids):
            rec = self.recs.get(rid)
            if rec is None or rec.source not in self.pk:
                continue
            rep.counts["cited records"] += 1
            rows = self.rows_of(rid)
            if not rows:
                rep.add(NO_ROW, "records", rid, f"no original row at {rec.locator}")
                continue
            texts = {v for row in rows for v in row.texts()}
            times = {t.replace(microsecond=0) for row in rows for _k, t in row.times()}
            if rec.kind == "contact" and rec.body:
                words = [w for w in rec.body.split() if w]
                if not all(any(w in v for v in texts) for w in words):
                    rep.add(
                        WRONG_VALUE,
                        "records",
                        f"{rid} name {rec.body!r}",
                        "its words are not in its row",
                    )
            elif rec.body and rec.body not in texts:
                kind = WHITESPACE if any(rec.body == v.strip() for v in texts) else WRONG_VALUE
                rep.add(kind, "records", f"{rid} body {rec.body[:60]!r}", "not a cell of its row")
            if rec.ts_utc:
                t = parse_ts(rec.ts_utc)
                if t is None or t.replace(microsecond=0) not in times:
                    rep.add(
                        WRONG_TIME,
                        "records",
                        f"{rid} UTC {rec.ts_utc}",
                        "not a timestamp of its row",
                    )
            if rec.ts_raw:
                value = rec.ts_raw.split(" (")[0].strip()
                if value not in texts:
                    rep.add(
                        WRONG_VALUE, "records", f"{rid} raw {rec.ts_raw}", "not a cell of its row"
                    )
            if rec.duration_s is not None:
                held = _row_holds_length(rows, rec.duration_s)
                if held == "derived":
                    rep.counts["durations derived from start and end"] += 1
                elif not held:
                    rep.add(
                        WRONG_VALUE,
                        "records",
                        f"{rid} duration {rec.duration_s}",
                        "not a cell of its row",
                    )
            cell_digits = [_digits(v) for v in texts]
            for p in rec.parties:
                d = _digits(p)
                if len(d) >= 7 and not any(d[-10:] in cd for cd in cell_digits):
                    if not any(p in v for v in texts):
                        rep.add(WRONG_VALUE, "records", f"{rid} party {p}", "not in its row")


_ID_RE = re.compile(r"\+?\d[\d ()\-]{6,}\d|[\w.+-]+@[\w.-]+")


def _call_rows(rows: list[Row], line: str) -> tuple[list[Row], bool]:
    """The rows a call line is read against: of the rows at its second that hold its parties,
    those that hold its length, else those of a call table. A chat app keeps a message row for
    a call at the same second (A13 Wickr: an outgoing Chat row beside the incoming Call row),
    and that row's direction must not stand in for the call's. False when neither picks any
    row out (all rows are returned)."""
    m = re.search(r"\bduration (\d+) s\b", line)
    if m and int(m.group(1)) > 0:
        held = [r for r in rows if _row_holds_length([r], int(m.group(1))) == "cell"]
        if held:
            return held, True
    calls = [r for r in rows if "call" in r.where.lower()]
    return (calls, True) if calls else (rows, False)


def _row_holds_length(rows: list[Row], seconds: int) -> str:
    """Whether a call's original row holds this length: "cell" (a cell gives it, in seconds or
    h:mm:ss, or "duration N"), "derived" (two of its times are that far apart), or ""."""
    texts = [v for row in rows for v in row.texts()]
    if any(
        _duration(v) == seconds or re.search(rf"\bduration\D{{0,12}}\b{seconds}\b", v)
        for v in texts
    ):
        return "cell"
    ends = [t for row in rows for _k, t in row.times()]
    if any(round((b - a).total_seconds()) == seconds for a in ends for b in ends):
        return "derived"
    return ""


def _ids_in(text: str) -> list[str]:
    """Phone numbers and handles a line shows: the parts of a party a row must hold."""
    return [
        m.group(0)
        for m in _ID_RE.finditer(text)
        if len(_digits(m.group(0))) >= 7 or "@" in m.group(0)
    ]


_DIRECTION_WORDS = {
    "incoming": "incoming",
    "received": "incoming",
    "inbox": "incoming",
    "outgoing": "outgoing",
    "sent": "outgoing",
    "outbox": "outgoing",
}


def _direction(row: Row) -> str | None:
    """The direction a row's own cells give, or None when they give none or disagree."""
    seen = set()
    for k, v in row.cells.items():
        low = v.strip().lower()
        if k.lower() in ("from_me", "is_from_me", "fromme") and low in ("0", "1"):
            seen.add("outgoing" if low == "1" else "incoming")
        elif "direction" in k.lower() or k.lower() in ("type", "message_type", "status"):
            if low in _DIRECTION_WORDS:
                seen.add(_DIRECTION_WORDS[low])
    if row.stated is not None:
        seen.add(row.stated)
    return seen.pop() if len(seen) == 1 else None


def _duration(v: str) -> int | None:
    v = v.strip()
    if re.fullmatch(r"\d+(?:\.0+)?", v):
        return int(float(v))
    m = re.fullmatch(r"(\d+):(\d{2}):(\d{2})(?:\.\d+)?", v)
    if m:
        return int(m.group(1)) * 3600 + int(m.group(2)) * 60 + int(m.group(3))
    return None


def unbalanced_in_origin(span: str, u: Universe) -> bool:
    """A span whose marks do not pair is still whole when the source text itself has the same
    marks unpaired as a whole cell (a message that opens a bracket and never closes it)."""
    return any(span == part for parts in u.parts.values() for part in parts)


def run(tracer: Tracer, pages: list[Path], cited: set[str]) -> Report:
    rep = Report()
    for p in pages:
        text = p.read_text(encoding="utf-8")
        tracer.check_page(p.name, text, rep)
        tracer.app_labels(p.name, text)
    tracer.app_report(rep)
    tracer.fields(cited, rep)
    return rep


def write(rep: Report, out: Path) -> None:
    out.mkdir(parents=True, exist_ok=True)
    (out / "trace.json").write_text(
        json.dumps(
            {
                "version": VERSION,
                "counts": dict(rep.counts),
                "findings": [f.__dict__ for f in rep.findings],
            },
            indent=1,
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    by_kind = defaultdict(list)
    for f in rep.findings:
        by_kind[f.kind].append(f)
    lines = [f"# Citation trace (tracer {VERSION})", ""]
    lines += [f"- {k}: {v}" for k, v in sorted(rep.counts.items())]
    lines += ["", "| Kind | Findings | Unique shown |", "| --- | --- | --- |"]
    for k in sorted(by_kind):
        lines.append(f"| {k} | {len(by_kind[k])} | {len({f.shown for f in by_kind[k]})} |")
    for k in sorted(by_kind):
        lines += ["", f"## {k}", ""]
        seen: set[str] = set()
        for f in by_kind[k]:
            if f.shown in seen:
                continue
            seen.add(f.shown)
            lines.append(f"- {f.page}: `{f.shown[:160]}`: {f.detail}")
            if len(seen) >= 40:
                lines.append(f"- ... {len({x.shown for x in by_kind[k]}) - 40} more unique")
                break
    (out / "trace.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def _pairs(values: list[str] | None, what: str) -> dict[str, str]:
    out = {}
    for v in values or []:
        k, _, p = v.partition("=")
        if not p:
            raise SystemExit(f"--{what} wants SOURCE_ID=VALUE, got {v!r}")
        out[k] = p
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--case", type=Path, required=True)
    ap.add_argument("--package", action="append", required=True)
    ap.add_argument("--zone", action="append", required=True)
    ap.add_argument("--claims", type=Path)
    ap.add_argument("--document", type=Path)
    ap.add_argument("--definitions", type=Path)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("pages", type=Path, nargs="+")
    a = ap.parse_args(argv)
    with Tracer(
        a.case,
        {k: Path(v) for k, v in _pairs(a.package, "package").items()},
        _pairs(a.zone, "zone"),
        a.claims,
        a.document,
        a.definitions,
    ) as tracer:
        rep = run(tracer, a.pages, cited_record_ids(a.case))
    write(rep, a.out)
    print(f"{sum(1 for f in rep.findings if f.kind in MISMATCH)} mismatches; see {a.out}/trace.md")
    return 0 if rep.ok() else 1


if __name__ == "__main__":
    sys.exit(main())
