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

Every visible text of a page is accounted for first (read_words.py, and read_*.py for each part of
a page). It is a field of the record it belongs to, compared as a whole row with its side, direction
and order; or a fixed sentence of Mabillon's (page_sentences.py) with each slot checked; or words of
the document, checked against the document; or a model's or an examiner's words, checked against the
stored label or entry. Text in none of these is "unread text", and text that says something else is
"wrong text". What a page must hold and does not (page_floor.py: its fixed sentences, its rows,
the whole page) is "missing text". A fixed sentence said more often than its place asks for, or on
a claim it is not true of, is "wrong text", and so are words hidden, struck out or written by the
style sheet, a verdict in another's colour, and a button or link about something else
(page_marks.py). Each of the three fails the run, so a page kind, or a part of a
page, that this tracer does not know fails too: it reads the Excel importers' pages, for one, with
faults. A check that an exception ends is "stopped", which fails the run; the others still run.

Then these checks (each finding names the page, what was shown and why it does not trace):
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
   importer gave it) is listed as "direction not in source", not judged. The bubble a card
   marks as its record is that record's own row, and the card's file, place and record id are
   its record's. A bubble or card in a form no pattern reads is untraced: a redesigned page
   must not pass because nothing on it was read.
3. Shown records (F3). Every UTC time, local time and "printed" raw value shown with a record
   id, every evidence card's record line and every row of a claim page's record table is that
   record's own: a timestamp cell of its original row, converted here with zoneinfo.
4. Record fields (F3). For every record of the case, cited or not, the stored body, time, raw
   time, duration, direction, and the identifiers and names of its parties are values of its
   original row (a UFDR chat message's parties include its chat's participants).
   Each time and party is held to the field that states it (original_fields.py): the time a
   message was sent and not the one it was read, a caller and not the person called, a message's
   own conversation. So are the file's hash, how it says it was taken, the phone's model, the
   page of each paragraph of the document, and each verdict to the reasons stored with it.
5. App names: every record of one original table is shown under one app name.
6. What must be there. Every claim, evidence item and screen has its page, each card shows its
   record, each check's words stand on the page as stored, the report's Timeline and the screen's
   hold the same records, and every time on a page was read by one of the checks above. A page a
   check cannot read is a mismatch, never a pass.
7. Check sentences: each account, side, count and window a check's words give is true of the
   records it lists (check_statements.py). One that is not is a "false_sentence".
8. Counts: every other count a page states in Mabillon's words is counted again from the rows it
   stands for (check_counts.py, check_totals.py). One that differs is a "false_count"; a count
   in words no check reads is an "unread_count", which fails the run too.
9. The claim search (read_search.py): each part of a claim, its finding, records, quotes and
   reason are the stored answer's, each quote stands in its record, and each search's count is
   counted again from the case (search_counts.py). A search this tracer cannot count again is
   listed as held to the audit log only. An examiner's decisions on the parts, what each still
   waits for, and the verdict that follows are worked out from the log and the case. A line of the
   search that no rule reads is untraced. Where the page says that an answer no longer counts and
   nothing in the case says why, the claim is listed if other checks than today's took the answer,
   and a mismatch if the same ones did.

Usage:
    python -I eval/fidelity/trace_citations.py --case CASE.db --package ios17=ios17.zip \
        --zone ios17=America/New_York [--claims claims.jsonl] [--document affidavit.pdf] \
        [--definitions defs.json] --out OUT_DIR PAGE.html [PAGE.html ...]
Writes OUT_DIR/trace.json (every finding) and OUT_DIR/trace.md (counts and the first findings of
each kind). Exit 0 when no finding is a mismatch, 1 otherwise.
"""

from __future__ import annotations

import argparse
import bisect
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
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.parse import unquote
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))  # the repository, for eval/
from eval.fidelity import original_fields  # noqa: E402
from eval.fidelity.case_facts import Facts  # noqa: E402  (never core/, as all of these)
from eval.fidelity.case_words import CaseWords  # noqa: E402
from eval.fidelity.check_counts import Counts, without_exhibits, without_search  # noqa: E402
from eval.fidelity.check_statements import SENTENCE, Statements  # noqa: E402
from eval.fidelity.check_totals import Totals  # noqa: E402
from eval.fidelity.claim_state import ClaimStates  # noqa: E402
from eval.fidelity.exact_words import holds, straight  # noqa: E402
from eval.fidelity.import_lines import not_sent, two_lengths  # noqa: E402
from eval.fidelity.last_audit import only_the_last  # noqa: E402
from eval.fidelity.listed_names import ListedNames  # noqa: E402
from eval.fidelity.phone_zones import PhoneZones  # noqa: E402
from eval.fidelity.read_words import PageReader  # noqa: E402
from eval.fidelity.usable import Usable  # noqa: E402

VERSION = "0.22.3"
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
# a check's sentence that its own records do not bear out (check_statements.py)
FALSE_SENTENCE = "false_sentence"
# a count on a page that its rows do not give, and one no check reads (check_totals.py)
FALSE_COUNT, UNREAD_COUNT = "false_count", "unread_count"
# every word of a page accounted for (read_words.py): text that is no field, sentence, document or
# stored words; text that is one of them and says something else; text the page should hold
UNREAD_TEXT, WRONG_TEXT, MISSING_TEXT = "unread text", "wrong text", "missing text"
# a check that stopped on what a page holds (a date no calendar has): nothing after it was read
STOPPED = "stopped"
MISMATCH = frozenset(
    {
        UNTRACED, CUT, WRONG_TIME, WRONG_VALUE, NO_ROW, FALSE_SENTENCE, FALSE_COUNT, UNREAD_COUNT,
        UNREAD_TEXT, WRONG_TEXT, MISSING_TEXT, STOPPED,
    }
)  # fmt: skip
# the pages a case has beside one for each claim and each evidence item
SCREENS = ("claims", "front", "gaps", "home", "identities", "report", "selection", "timeline")
# the pages drawn again from the case word for word, each count, time and link worked out from its
# rows and nothing left to a pattern: the checks that look for counts and times by their shape skip
# these, and the rows themselves are held against the source like any other (Tracer.fields)
WHOLE = frozenset(("evidence", "front", "gaps", "home", "identities", "selection"))
# the words Mabillon never prints (docs/PRODUCT_STATUS.md): a rationale that uses one is withheld
HELD_WORDS = re.compile(r"\b(?:guilty|innocent|leader|deleted)\b", re.IGNORECASE)

EPOCH_MIN, EPOCH_MAX = 946684800, 2208988800  # 2000-01-01 to 2040-01-01, in seconds


def kind_of(page: str) -> str:
    """The kind of page a file holds: "claim_V001.html" is a claim's."""
    return page.removesuffix(".html").partition("_")[0]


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
    # what was held to its row and to no field of it, by phone and table or model: how many
    # records, and what of them. A clean trace says so beside its result
    # the claim search's searches whose counts only the audit log vouches for (search_counts.py)
    log_only: set[str] = field(default_factory=set)
    refused: set[str] = field(default_factory=set)  # claims whose search answer code now refuses
    row_only: dict[tuple[str, str], Counter] = field(default_factory=lambda: defaultdict(Counter))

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


# a UFDR record's text and its time, by the fields that may hold them
_TEXT_FIELDS = frozenset({"body", "text", "message", "content"})
_WHEN_FIELDS = frozenset({"timestamp", "datetime", "starttime"})


@dataclass
class Row:
    """One original row: every cell, as text."""

    where: str
    cells: dict[str, str]
    # the direction the row's own structure states where no cell names one: a UFDR message's
    # parties (the phone's owner as its sender or as a recipient)
    stated: str | None = None
    # the texts that differ in a UFDR record's own fields (not in a message quoted inside it)
    own: frozenset[str] = frozenset()
    # what its named fields state: when it was sent, by whom, to whom (original_fields.py)
    said: original_fields.Said | None = None

    def texts(self) -> list[str]:
        return [v for v in self.cells.values() if v]

    def twice(self, value: str, fields: frozenset[str], sep: str) -> bool:
        """Whether a value is two or more cells of these fields joined by `sep`: a UFDR record that
        writes its text or its time twice is stored with both (docs/ingest/sides.md, "Written
        twice")."""
        held = {v for k, v in self.cells.items() if v and k.split("#", 1)[0].casefold() in fields}
        return any(
            value.startswith(v + sep)
            and (value[len(v + sep) :] in held or self.twice(value[len(v + sep) :], fields, sep))
            for v in held
        )

    def whole(self, body: str) -> bool:
        """Whether a stored text holds each of the texts the record itself writes, and no other."""
        return {x.strip() for x in body.split("\n‖\n")} == self.own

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
            # copied through in pieces: the database can be several gigabytes
            with zf.open(name) as src, target.open("wb") as dst:
                shutil.copyfileobj(src, dst, 1 << 20)
        self.conn = sqlite3.connect(f"file:{target}?mode=ro", uri=True)
        self.tables = {r[0] for r in self.conn.execute("SELECT name FROM sqlite_master")}
        with zipfile.ZipFile(package) as zf:
            manifest = next((n for n in zf.namelist() if n.endswith("_lava_data.lava")), None)
            self.manifest_texts: list[str] = []
            of_itself = json.loads(zf.read(manifest)) if manifest is not None else {}
            _strings(of_itself, self.manifest_texts)
            self.head = original_fields.Head.of_leapp(of_itself)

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
        out = [
            Row(
                f"{table} rowid {r[0]}",
                {n: "" if v is None else str(v) for n, v in zip(names, r, strict=True)},
            )
            for r in cur.fetchall()
        ]
        for row in out:
            row.said = original_fields.of_row(table, row.cells, _direction(row))
        return out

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


def _alone(message: ET.Element) -> original_fields.Said:
    """A message the report holds outside any chat."""
    return original_fields.of_message(message, None)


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
            self.by_type: dict[str, list[ET.Element]] = defaultdict(list)
            types: set[str] = set()
            # Read as a stream, keeping only the decoded records: a report can be 2 GB of XML,
            # most of it a list of files, and the whole tree takes 13 GB of memory
            path: list[ET.Element] = []
            decoded = 0
            taken: list[str] = []
            values: list[str] = []
            with zf.open(name) as f:
                for event, el in ET.iterparse(f, ("start", "end")):  # noqa: S314 - public test package
                    if event == "start":
                        path.append(el)
                        decoded += el.tag == UFDR_NS + "decodedData"
                        continue
                    path.pop()
                    if el.tag == UFDR_NS + "decodedData":
                        decoded -= 1
                        for mtype in el:
                            for model in mtype:
                                if _tag(model) == "model":
                                    self.by_type[model.get("type", "")].append(model)
                    elif el.tag == UFDR_NS + "modelType":
                        types.add(el.get("type", ""))
                    elif el.tag == UFDR_NS + "extractionInfo":
                        taken.append(el.get("type", ""))
                        values += [el.get("fullName", ""), el.get("deviceName", "")]
                    elif el.tag == UFDR_NS + "item" and path[1].tag != UFDR_NS + "taggedFiles":
                        # of the report itself, not of a file it lists
                        values.append(el.text or "")
                    if not decoded:
                        el.clear()
                        if path:
                            path[-1].remove(el)
        # the report's own names for what it holds (model types), which coverage lines show
        self.manifest_texts: list[str] = sorted(types - {""})
        self.head = original_fields.Head.of_report(taken, values)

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

    @staticmethod
    def _own(model: ET.Element) -> frozenset[str]:
        """The texts a record writes in its own fields, spaces at the ends aside."""
        said = {
            (v.text or "").strip()
            for f in model
            if _tag(f) == "field" and (f.get("name") or "").casefold() in _TEXT_FIELDS
            for v in f
            if _tag(v) == "value"
        }
        return frozenset(said - {""})

    def _message_row(self, locator: str, chat: ET.Element, message: ET.Element) -> Row:
        """A chat message's own fields, with its chat's participants (whom it went to)."""
        cells = self._cells(message)
        for k, v in self._cells(chat, NESTED_ROWS).items():
            if k.split("#", 1)[0] in ("Identifier", "Name"):
                cells[f"chat {k}"] = v
        side = self._owner_side(message) or self._sender_side(message, chat)
        said = original_fields.of_message(message, chat, locator.split("/", 1)[0])
        return Row(locator, cells, side, self._own(message), said)

    def _sender_side(self, message: ET.Element, chat: ET.Element) -> str | None:
        """The direction a message with no owner mark of its own takes from its chat, when the
        chat marks one of its participants as the phone's owner: outgoing when the message's
        From party is that participant, incoming when it is another one or is marked as not the
        owner. A From party that is no participant (an app's own notice, "System Message")
        gives none. A party is matched by its identifier, or by its name when it has none."""

        def key(cells: dict[str, str]) -> str:
            return cells.get("Identifier", "").strip() or cells.get("Name", "").strip()

        marks: dict[str, set[str]] = defaultdict(set)
        for party in self._nested(chat, "Participants"):
            cells = self._cells(party)
            marks[key(cells)].add(cells.get("IsPhoneOwner", "").strip())
        if not any("True" in v for v in marks.values()):
            return None
        sides = set()
        for party in self._nested(message, "From"):
            cells = self._cells(party)
            own = cells.get("IsPhoneOwner", "").strip()
            mark = {own} if own else marks.get(key(cells), set()) if key(cells) else set()
            sides |= {"outgoing" if x == "True" else "incoming" for x in mark}
        return sides.pop() if len(sides) == 1 else None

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
        of = {"Call": original_fields.of_call, "InstantMessage": _alone}.get(model.get("type", ""))
        return [
            Row(
                locator,
                self._cells(model, NESTED_ROWS),
                own=self._own(model),
                said=of(model) if of is not None else None,
            )
        ]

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
    ts_utc: str | None  # None too for a date that cannot be the record's own (usable.py)
    ts_raw: str | None
    duration_s: int | None
    parties: list[str]
    # the app Mabillon stored for it (a message's thread's, a call's own), when the case has it
    app: str | None = None
    # an attachment's message, whose time and parties it is shown with
    message: str | None = None
    # the conversation a message is in
    thread: str | None = None
    # what the source wrote for a message's service or a call's kind, and how it was stored
    stored_as: tuple[str, str | None] | None = None
    # which way it went, as stored
    direction: str | None = None
    # the names the case shows beside its parties, by identifier
    names: dict[str, str] = field(default_factory=dict)
    # a call whose record the import lists as writing two different lengths
    two_lengths: bool = False
    stored_utc: str | None = None  # the time as stored, usable or not


def _utc_said(r: Rec) -> str:
    """A record's stored time as a check words it, to the second."""
    t = parse_ts(r.ts_utc)
    return f"{t.astimezone(UTC):%Y-%m-%d %H:%M:%S}" if t is not None else ""


def case_records(case_db: Path) -> dict[str, Rec]:
    c = sqlite3.connect(f"file:{case_db}?mode=ro", uri=True)
    acct = dict(c.execute("SELECT id, identifier FROM accounts"))
    recs: dict[str, Rec] = {}
    usable = Usable(c)
    rcpt = defaultdict(list)
    for mid, aid in c.execute("SELECT message_id, account_id FROM message_recipients"):
        rcpt[mid].append(acct.get(aid) or "")
    try:
        thread_app = dict(
            c.execute("SELECT m.id, t.app FROM messages m JOIN threads t ON t.id = m.thread_id")
        )
        thread_of = dict(c.execute("SELECT id, thread_id FROM messages"))
    except sqlite3.OperationalError:  # a case database without threads (the unit tests')
        thread_app, thread_of = {}, {}
    for rid, sid, loc, body, ts, raw, snd in c.execute(
        "SELECT id, source_id, locator, body, ts_utc, ts_raw, sender_account_id FROM messages"
    ):
        recs[rid] = Rec(
            rid, sid, loc, "message", body, usable(sid, ts), raw, None,
            [acct.get(snd) or ""] + rcpt[rid], thread_app.get(rid), None, thread_of.get(rid),
            stored_utc=ts,
        )  # fmt: skip
    for rid, sid, loc, ts, raw, dur, a, b, app in c.execute(
        "SELECT id, source_id, locator, ts_utc, ts_raw, duration_s, from_account_id,"
        " to_account_id, app FROM calls"
    ):
        recs[rid] = Rec(
            rid, sid, loc, "call", None, usable(sid, ts), raw, dur,
            [acct.get(a) or "", acct.get(b) or ""], app, stored_utc=ts,
        )  # fmt: skip
    for rid, sid, loc, name, ident in c.execute(
        "SELECT id, source_id, locator, name, identifier FROM contacts"
    ):
        recs[rid] = Rec(rid, sid, loc, "contact", name, None, None, None, [ident or ""])
    held = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    for rid in two_lengths(c):
        if rid in recs:
            recs[rid].two_lengths = True
    if "attachments" in held:
        for rid, sid, loc, mid, name in c.execute(
            "SELECT id, source_id, locator, message_id, file_name FROM attachments"
        ):
            msg = recs.get(mid)
            recs[rid] = Rec(
                rid, sid, loc, "attachment", name, msg and msg.ts_utc, msg and msg.ts_raw, None,
                msg.parties if msg else [], msg and msg.app, mid, stored_utc=msg and msg.stored_utc,
            )  # fmt: skip
    named = {
        aid: (ident, name)
        for aid, ident, name in c.execute("SELECT id, identifier, display_name FROM accounts")
        if name and name != ident
    }
    for q in (
        "SELECT id, direction, sender_account_id, NULL FROM messages",
        "SELECT id, direction, from_account_id, to_account_id FROM calls",
    ):
        for rid, way, a, b in c.execute(q):
            recs[rid].direction = way
            recs[rid].names = dict(named[x] for x in (a, b) if x in named)
    for table, key, value in (
        ("message_services", "message_id", "service"),
        ("call_kinds", "call_id", "kind"),
    ):
        if table in held:
            q = f"SELECT {key}, {value}, raw FROM {table}"  # noqa: S608 - the names above
            for rid, stored, raw in c.execute(q):
                if rid in recs:
                    recs[rid].stored_as = (stored, raw)
    return recs


def page_text(path: Path, marks: ListedNames | None = None) -> str:
    """A page's text exactly as written: a line ending inside a cited message is the source's
    own ("\\r\\n" in two v5 texts), so none is translated. Only the labels Mabillon prints
    for some names are read as those names (listed_names.py)."""
    text = path.read_bytes().decode("utf-8")
    return marks.read(text) if marks else text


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


def _tools(case_db: Path) -> list[str]:
    c = sqlite3.connect(f"file:{case_db}?mode=ro", uri=True)
    try:
        rows = c.execute("SELECT tool_name, tool_version FROM sources").fetchall()
    finally:
        c.close()
    return [" ".join(x for x in r if x) for r in rows]


def _accounts(case_db: Path) -> list[tuple[str, str, str, str, str | None]]:
    """Every account the case holds: its id, file, place in the file, identifier and name."""
    c = sqlite3.connect(f"file:{case_db}?mode=ro", uri=True)
    try:
        return c.execute(
            "SELECT id, source_id, locator, identifier, display_name FROM accounts ORDER BY id"
        ).fetchall()
    finally:
        c.close()


def page_reader(case_db: Path, zones: dict[str, str]) -> PageReader | None:
    """What reads a page word for word, or None for a database that holds no audited case."""
    c = sqlite3.connect(f"file:{case_db}?mode=ro", uri=True)
    try:
        held = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        audited = "verdicts" in held and c.execute("SELECT 1 FROM verdicts LIMIT 1").fetchone()
    finally:
        c.close()
    if not audited:
        return None
    facts = Facts(case_db, zones)
    return PageReader(facts, CaseWords(facts.db))


def claim_contents(
    case_db: Path,
) -> tuple[dict[str, dict[str, str]], dict[str, str], dict[str, list[str]], dict[str, str]]:
    """What each claim's page must show, by claim: its evidence items (id to stance), its text,
    what its checks say and say they searched, and its paragraph of the document. Empty for a
    case database that holds no claims (a unit test's)."""
    c = sqlite3.connect(f"file:{case_db}?mode=ro", uri=True)
    items: dict[str, dict[str, str]] = defaultdict(dict)
    details: dict[str, list[str]] = defaultdict(list)
    texts: dict[str, str] = {}
    paragraphs: dict[str, str] = {}
    held = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    if {"claims", "assumptions", "evidence_items", "check_results"} <= held:
        only_the_last(c)
        texts = dict(c.execute("SELECT id, text FROM claims"))
        paragraphs = dict(
            c.execute(
                "SELECT c.id, p.text FROM claims c JOIN govdoc_paragraphs p"
                " ON p.id = c.paragraph_id"
            )
        )
        for cid, eid, stance in c.execute(
            "SELECT a.claim_id, e.id, e.stance FROM evidence_items e"
            " JOIN assumptions a ON a.id = e.assumption_id"
        ):
            items[cid][eid] = stance
        for cid, detail, searched in c.execute(
            "SELECT a.claim_id, r.detail, r.searched FROM check_results r"
            " JOIN assumptions a ON a.id = r.assumption_id"
        ):
            details[cid] += [x for x in (detail, searched) if x]
    c.close()
    return items, texts, details, paragraphs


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
        # where each text was found: a page repeats its spans, and other pages repeat them
        self._known: dict[str, str | None] = {}
        self._whole: set[str] | None = None

    def add(self, origin: str, text: str) -> None:
        if text:
            self.parts[origin].append(text)

    def freeze(self) -> None:
        for k, v in self.parts.items():
            self._joined[k] = self.SEP.join(v)
            self._folded[k] = self.SEP.join(_fold(x) for x in v)
            self._lower[k] = self._joined[k].casefold()

    def origin_of(self, span: str) -> str | None:
        if span not in self._known:
            self._known[span] = self._origin_of(span)
        return self._known[span]

    def _origin_of(self, span: str) -> str | None:
        for k, j in self._joined.items():
            if span in j:
                return k
        f = _fold(span)
        for k, j in self._folded.items():
            if f and f in j:
                return k + " (spacing folded)"
        return None

    def whole(self, x: str) -> bool:
        """Whether a text is one whole value of a source, or one whole line of it."""
        if self._whole is None:
            self._whole = {
                _fold(y)
                for k, v in self.parts.items()
                if k.startswith("source")
                for z in v
                for y in (z, *z.splitlines())
            }
        return bool(x.strip()) and _fold(x) in self._whole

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
        "from", "to", "duration", "not given", "two different lengths", "s",
        "LEAPP UTC epoch", "UTC epoch seconds",
        "(untitled)", "(no name)",
        "(no file name)", "this phone", "used", "Phone", "FaceTime", "video", "audio", "Calls",
        "Messages", "contact list",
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
_OPTION_RE = re.compile(r"<option\b.*?</option>", re.S)
# the evidence item a record's page is about: its link back opens the claim there
_ITEM_RE = re.compile(r"class='k-back'>\s*<a href='[^']*[?;]item=([^'&#]+)")
_WORDS_BLOCK = "<details class='why-tech claim-words'>"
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
    r", (?:duration not given|two different lengths|(?:duration )?"
    r"(?:\d+ h(?: \d+ min)?(?: \d+ s)?|\d+ min(?: \d+ s)?|\d+ s))$"
)


def reading_seconds(length: str) -> int:
    """'2 min 3 s' -> 123; '1 h 4 min' -> 3840; '96 s' -> 96."""
    unit = {"h": 3600, "min": 60, "s": 1}
    return sum(int(n) * unit[u] for n, u in re.findall(r"(\d+) (h|min|s)\b", length))


# A message bubble: a div on an evidence item's own page, a list item in the claim page's viewer
# (ui/pages._bubbles, since #346). A decided record's card also carries the class, but is no bubble.
_BUBBLE = re.compile(r"<(?:div|li) class='msg(?: [^']*)?'>")
_ANY_MSG = re.compile(r"<\w+ [^>]*\bclass=['\"](?:[^'\"]* )?msg(?: [^'\"]*)?['\"]")
_V_APP = re.compile(r"<div class='v-title'>.*?<b><span class=\"q\">([^<]+)</span> thread ", re.S)
_WAY = re.compile(r"<span class='way'>(.*?)</span>", re.S)
_WAY_WORDS = {"Sent": "outgoing", "Received": "incoming"}
# Where one evidence item's card starts: on its own page, in the viewer, or a decided record's
_CARD = re.compile(r"<div class='item'|<article class='v-item'|<div class='d-card'>")
_V_PLACE = re.compile(r"<span class='v-src'>(.*?)<details class='more'>", re.S)
# a record that stands alone (no messages around it): the viewer shows its words as a quote
_SOLO = re.compile(
    r"(?:<div class='v-thread solo'><blockquote class='v-quote'>|</div><blockquote>"
    r"|<div class='d-card'><div class='d-rec(?: msg)?'><p class='ev-q'>"
    r"(?:<span class='muted'>Quoted:</span> )?)"
    r"<span class=\"q\">(.*?)</span></(?:blockquote|p)>",
    re.S,
)
_LT_RE = re.compile(r"<span class='lt' title='([^']+)'>([^<]+)</span>")
_LOCAL_RE = re.compile(
    r"\b(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}) ([A-Z]{2,5})(?: \(UTC([+-]\d{2}):(\d{2})\))?"
)
# what a time of a phone with no known zone carries after it
_NO_ZONE_RE = re.compile(r" \((?:phone|device) zone unknown\)$")
_UTC_RE = re.compile(r"\bUTC (\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z)")
_RECID = r"(?:msg|call|contact|loc|att):[A-Za-z0-9_.-]+:[^\s<'\"·|]+"
# the record an evidence item is of, in the item's id ("ev:<assumption>|<record>|<hash>"),
# written in an element's id or in a link to the item's own page
_EV_ID = re.compile(r"(?:id='(ev:[^']+)'|/evidence\?id=(ev%3A[^'&]+))")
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
        # then what the record was stored as ("; stored service sms, source wrote ...")
        + r"(?P<stored>(?:; stored (?:(?!</p>| · ).)*)?))</p>"
        + r"(?:(?!<div class='item'|<article ).){0,600}?<span class='mono'>[^<]*· (?P<id>"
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
        r"(?P<id>"
        + _RECID
        + r")(?: \((?:message|call) on [^)]*\))? at (?P<local>"
        + _LOCAL
        + r")(?: \(printed (?:<span class=\"q\">(?P<raw>[^<]+)</span>"
        + r"|(?P<rawb>[^<()]+(?: \([^<()]*\))?))\))?"
    ),
    # "Exported values" of a table's records, and the message an attachment is shown with: UTC,
    # printed raw, then the record id straight after
    re.compile(
        r"UTC (?P<utc>\S+Z), as printed "
        + _RAW
        + r"(?P<stored>(?:; stored (?:(?!</p>|</li>| · ).)*)?) · <span class='mono'>(?P<id>"
        + _RECID
        + r")</span>",
        re.S,
    ),
    # a quiet stretch's two ends: "Last before: <local time> <record id>; first after: ..."
    re.compile(r"(?P<local>" + _LOCAL + r") <span class='mono'>(?P<id>" + _RECID + r")</span>"),
)


# A message shown around a quoted one: its sender (left out when the same as above it), its
# words, its time and its place (in a title on the screen, in words in the report)
_CONTEXT = re.compile(
    r"<div class='bub(?: [^']*)?'>(?:<div class='who2'(?P<who>[^>]*>(?:(?!</div>).)*)</div>)?"
    r"<div class='body'>(?P<body>(?:(?!</div>).)*)</div>"
    r"(?P<att>(?:<div class='att'>(?:(?!</div>).)*</div>)*)"
    r"<div class='t'>(?:(?!</div>).)*?"
    r"(?:<span>(?P<local>\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2} [^<]+)</span>)?"
    r"<span(?: title='|>)(?P<place>[^<'>]+)(?:'>[^<]*)?</span></div></div>",
    re.S,
)
_DAY = r"\d{4}-\d{2}-\d{2} \d{2}:\d{2}(?::\d{2})?"
_END = rf"(?:{_DAY}|open)"
_WINDOW = re.compile(
    rf"(?P<a>{_END})(?: to (?P<b>{_END}))? (?P<zone>UTC|[A-Z][A-Za-z_]+(?:/[A-Za-z_+\-\d]+)+)"
    rf" \((?P<c>{_END})(?: to (?P<d>{_END}))? UTC\)"
)
_OWN_ZONE = re.compile(
    r"<span class=\"q\">(?P<raw>[^<]+)</span>" + _EPOCH_NOTE + r" \(UTC[+-]\d{2}:\d{2}\);"
    r" in the phone(?:'|&#x27;)s own"
    r" zone \((?P<zone>[A-Za-z_/+\-]+)\) it is (?P<local>"
    + _LOCAL
    + r"|[A-Z][a-z]{2} \d{1,2}, \d{4}, \d{1,2}:\d{2}:\d{2} [AP]M [A-Z]{2,5})"
)
_READING = r"[A-Z][a-z]{2} \d{1,2}, \d{4}, \d{1,2}:\d{2}:\d{2} [AP]M [A-Z]{2,5}"
# a quiet stretch's own line: its two times in words (the report) or read out (the screen)
_BETWEEN = re.compile(
    rf"between (?P<a>{_LOCAL}) and (?P<b>{_LOCAL})"
    r"|<div class='span'>(?P<a2><span class='lt' title='[^']+'>[^<]+</span>) to"
    r" (?P<b2><span class='lt' title='[^']+'>[^<]+</span>)</div>"
)
_FROM_READING = re.compile(rf" from ({_READING})</span></summary>")
_MINUTE = r"\d{4}-\d{2}-\d{2} \d{2}:\d{2}"
_EXCHANGE = re.compile(
    r"(?:(?:of the (?P<n>\d+) messages|the only message) in this exchange \("
    r"|in this thread from |(?P<wide>on this phone) from )"
    rf"(?P<a>{_MINUTE})(?: [A-Z]{{2,5}})?"
    rf"(?: to (?P<b>(?:{_MINUTE}|\d{{2}}:\d{{2}})))?(?= [A-Z]{{2,5}}|\))"
)
_PRINTED = re.compile(r"\(printed ([^<()]+(?: \([^<()]*\))?)\)")
# "messages on a13 from <time> to <time> UTC; ... for words about using another person's phone"
_SEARCHED = re.compile(
    r"\b(?P<src>[A-Za-z0-9_.-]+)(?:</span>)? from (?P<a>"
    + _MINUTE
    + r") to (?P<b>"
    + _MINUTE
    + r") UTC(?=; | for words about)"
)
_SEARCHED_EACH_SIDE = timedelta(days=2)
# "ios15's dated records (<first> to <last>) do not span the window"
_DATED = re.compile(
    r"\b(?P<src>[A-Za-z0-9_.-]+)(?:</span>)?(?:'|&#x27;)s dated records"
    r" \((?P<a>\S+) to (?P<b>[^\s)]+)\)"
)
# "The nearest, the message "...", is 4 h 59 min before it (<time>)"
_NEAREST = re.compile(
    r"The nearest, the (?P<what>message|call)(?P<words>(?:(?!</li>|<li>|The nearest).){0,1500}?),"
    r" is [^<()]*? (?:before|after) it \((?P<local>" + _LOCAL + "|" + _READING + r")\)",
    re.S,
)
# "The record is within the stated time (<time>)", "the record is 4 h after it (<time>)"
_PLACED = re.compile(
    r"\b[Tt]he record is (?:within the stated time|\d[^<()]*? (?:before|after) it)"
    r" \((?P<local>" + _LOCAL + "|" + _READING + r")\)"
)
# a record under "Other explanations to check": its words, what was read, then its own line
_AS_STORED = re.compile(
    r"Time as stored: (?:<[^>]*>)?(?P<raw>[^<]*?)(?:<[^>]*>)?"
    r" \((?P<utc>\d{4}-\d\d-\d\d \d\d:\d\d:\d\d) UTC\)"
)
_ALTERNATIVE = re.compile(
    r"<li>(?P<said>(?:(?!</li>|<li>).)*?)<span class='meta'>(?P<local>" + _LOCAL + r") \(printed "
    r"(?P<raw>[^<;:()]+(?: \([^<()]*\))?|[^<()]+(?: \([^<()]*\))?)\) · [^<]*?· (?P<id>"
    + _RECID
    + r") ·",
    re.S,
)
_CLOCK = re.compile(rf"\(UTC([+-]\d{{2}}):(\d{{2}})\), this record is at ({_MINUTE})")
_MADE = re.compile(rf"· made ({_MINUTE}) UTC")
# any time with a clock, in every form a page prints one
_ANY_TIME = re.compile(
    r"\b\d{4}-\d\d-\d\d[T ]\d\d:\d\d(?::\d\d(?:\.\d+)?)?(?:Z|[+-]\d\d:\d\d)?"
    r"|\b[A-Z][a-z]{2} \d{1,2}, \d{4}, \d{1,2}:\d\d(?::\d\d)? [AP]M"
)
_NO_PAGE = re.compile(r"<style.*?</style>|<script.*?</script>|<input [^>]*>", re.S)


def _hours(d: timedelta) -> set[int]:
    """A length in whole hours, cut or rounded."""
    h = d.total_seconds() / 3600
    return {int(h), round(h)}


def _same_moment(local: str, zone: str, utc: str | None) -> bool:
    if utc is None or "open" in (local, utc):
        return local == utc
    naive = datetime.fromisoformat(local)
    want = datetime.fromisoformat(utc).replace(tzinfo=UTC)
    return any(naive.replace(tzinfo=ZoneInfo(zone), fold=f).astimezone(UTC) == want for f in (0, 1))


def _with_ids(text: str) -> str:
    """A page's words with each name put back to the id it stands for (its title), as the case
    stores what a check says."""
    text = _NO_PAGE.sub("", text)
    text = re.sub(
        r"<span title='((?:person|acct|dev):[^']*)'><span class=\"q\">[^<]*</span></span>",
        lambda m: m.group(1),
        text,
    )
    return _fold(_text(text))


@dataclass(frozen=True)
class Card:
    """One evidence item's card on a page: where it starts and ends, and its record."""

    start: int
    end: int
    rec: Rec


def _text(fragment: str) -> str:
    return html.unescape(re.sub(r"<[^>]+>", "", fragment))


@contextmanager
def stopping(rep: Report, page: str, check: str) -> Iterator[None]:
    """A check that stops on what a page holds is a finding on that page, never the end of the
    run: a page nobody could read must not leave the other pages unread, nor pass itself."""
    try:
        yield
    except Exception as err:  # noqa: BLE001 - whatever stopped it, the page fails
        rep.add(STOPPED, page, f"{check}: {type(err).__name__}: {err}"[:200], "a check stopped")


class Tracer:
    def __init__(
        self,
        case_db: Path,
        packages: dict[str, Path],
        zones: dict[str, str],
        claims: Path | None,
        document: Path | None,
        definitions: Path | None,
        *,
        word_for_word: bool = True,
    ) -> None:
        """word_for_word: read every word of each page against the case's audit; only a unit test
        of one check, on a database that holds no audit, leaves it out."""
        self.word_for_word = word_for_word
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
        self.given = (case_db, packages, document)
        self.recs = case_records(case_db)
        self.reader = page_reader(case_db, zones)
        self.exact: dict[str, str] = {}  # by page, the lines its word reader held whole
        self.stored_times = tool_times(case_db)
        self.zones = {k: ZoneInfo(v) for k, v in zones.items()}
        self.pk = {sid: open_package(p, self.work) for sid, p in packages.items()}
        # the case's own name, which the screens show, is its database's file name
        self.files = {p.name for p in packages.values()} | {case_db.stem}
        self._rows: dict[str, list[Row]] = {}
        self._beside: dict[tuple[str, str], set[str]] = {}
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
        # an account is read from a row of its own, which may hold no record (an account table)
        self.account_rows = [
            (rid, ident, name, self.pk[sid].rows(locator))
            for rid, sid, locator, ident, name in _accounts(case_db)
            if sid in self.pk
        ]
        for *_, rows in self.account_rows:
            for row in rows:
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
        for f in (*self.files, *packages):  # a file is also shown by the name given to it
            self.u.add("file name", f)
        # the tool each file says made it, or Mabillon's own reader for a document
        for tool in _tools(case_db):
            self.u.add("import", tool)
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
        if self.reader is not None:
            for ex in self.reader.exhibits.all:
                self.u.add("exhibit", ex.label)  # its text only where read_exhibits.py reads it
        # what the claim search cites that no input holds: its word reader holds each in place
        self.searched_words: set[str] = (
            {w for w in self.reader.words.search.cited() if not self.u.whole(w)}
            if self.reader is not None
            else set()
        )
        self.u.freeze()
        # every original row by each second it holds, for message bubbles
        self.at_time: dict[datetime, list[tuple[str, Row]]] = defaultdict(list)
        for sid, row in self.all:
            for t in {t.replace(microsecond=0) for _k, t in row.times()}:
                self.at_time[t].append((sid, row))
        self.by_file = {p.name: sid for sid, p in packages.items()}
        # an attachment is shown at its message's place: the message is the record there
        self.by_locator = {
            (r.source, r.locator): r
            for r in sorted(self.recs.values(), key=lambda r: r.kind != "attachment")
        }
        # the evidence items of each claim, its text and what its checks say, which its page
        # must show
        self._no_words: list[tuple[Rec, datetime]] | None = None
        self.items, self.claim_texts, self.details, self.paragraphs = claim_contents(case_db)
        # each message's attachments by name, and each conversation's messages in time order
        self.attached: dict[str, set[str]] = defaultdict(set)
        self.threads: dict[str, list[datetime]] = defaultdict(list)
        self.phone_times: dict[str, list[datetime]] = defaultdict(list)
        for r in self.recs.values():
            if r.kind == "attachment" and r.message:
                self.attached[r.message].add(r.body or "")
            t = parse_ts(r.ts_utc)
            if r.kind == "message" and r.thread and t is not None:
                self.threads[r.thread].append(t)
            if r.kind in ("message", "call") and t is not None:
                self.phone_times[r.source].append(t)
        # where on the current page each time that a check read stands
        self._read: list[tuple[int, int]] = []
        # Mabillon's own words, which a cited span may hold beside source text (a separate
        # finding): the app and device names the case gives, and the words of its record lines
        c = sqlite3.connect(f"file:{case_db}?mode=ro", uri=True)
        self.titles: dict[str, str | None] = (
            dict(c.execute("SELECT id, title FROM threads")) if self.word_for_word else {}
        )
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
            rf"(?<![\w.@])(?:{words})(?![\w@]|\.\w)|\s+/\s+|[;,:]\s+|\s*\((?=this phone\))"
            r"|\s*\(shown by name only\)",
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
        added here is tested by it too. What a page says of an exhibit is read there word for
        word against the stored rows (read_exhibits.py), which `fields` holds to the originals."""
        self._read = []
        rest = without_exhibits(text)
        for check in (
            self.every_word,
            self.spans,
            self.bubbles,
            self.blocks,
            self.ev_recs,
            self.rec_tables,
            self.tl_rows,
            self.tool_stamps,
            self.context_bubbles,
            self.context_tables,
            self.windows,
            self.quiet_stretches,
            self.exchanges,
            self.searched,
            self.dated_records,
            self.nearest,
            self.placed,
            self.stored_time,
            self.alternatives,
            self.irrelevant,
            self.unanswered,
            self.claim_page,
            self.unread_times,
        ):
            with stopping(rep, page, check.__name__):
                check(page, text if check == self.every_word else rest, rep)

    # ---- every word of the page

    def every_word(self, page: str, text: str, rep: Report) -> None:
        """Every visible word is a field of its record, a sentence of Mabillon's with its slots
        checked, the document's words or stored words (read_words.py)."""
        if not self.word_for_word:
            return
        if self.reader is None:
            rep.add(UNREAD_TEXT, page, page, "the case holds no verdict to read its pages against")
            return
        kind, _, claim = page.removesuffix(".html").partition("_")
        if kind not in (*SCREENS, "claim", "evidence"):
            rep.add(UNREAD_TEXT, page, page, "a page of no kind this tracer reads")
            return
        rep.counts["pages read word for word"] += 1
        found = self.reader.read(kind, page, text, claim if kind == "claim" else None)
        self.exact[page] = "\n".join(self.reader.exact)
        for f in found:
            rep.add(f.kind, page, f.shown or f"nothing, at {f.where}", f.should or f"at {f.where}")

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
            self._read.append(lt.span())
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
        if page == "identities.html" and self.word_for_word:
            # A drop-down's choice is an account's or a person's name, which the word reader
            # compares whole with the one its value names (read_case.py, `_option`).
            text, n = _OPTION_RE.subn("", text)
            rep.counts["drop-down choices"] += n
        text = _JOIN_RE.sub(_join_cited, text)
        for raw in _Q_RE.findall(text):
            span = html.unescape(raw)
            rep.counts["spans"] += 1
            if span in self.searched_words:
                rep.counts["spans of the claim search's own words"] += 1
                continue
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
        one whole value of a source (a chat's members, a party read from a call). A part of a
        value is not enough: "Oo November 11" would pass as a name and the document's words."""
        for line in span.split("\n"):
            line = line.strip()
            if not line or self._piece(line) or self._traces_in_pieces(line):
                continue
            if self._party(line):
                continue
            # "identifier name", split at whichever space makes both parts source texts
            if not any(
                self.u.whole(line[:i]) and self.u.whole(line[i + 1 :])
                for i, c in enumerate(line)
                if c == " "
            ):
                return False
        return "\n" in span.strip() or bool(re.search(r"\s", span.strip()))

    # ---- 2. message bubbles

    def cards(self, page: str, text: str, rep: Report) -> list[Card]:
        """Each evidence item's card: where it starts and ends, and the record it is of, read
        from the item's id. A card whose record cannot be read is reported, never skipped."""
        out: list[Card] = []
        starts = [m.start() for m in _CARD.finditer(text)]
        for i, at in enumerate(starts):
            end = starts[i + 1] if i + 1 < len(starts) else len(text)
            rec = None
            m = _EV_ID.search(text, at, end)
            if m is not None:
                parts = urllib.parse.unquote(html.unescape(m.group(1) or m.group(2))).split("|")
                rec = self.recs.get(parts[1]) if len(parts) == 3 else None
            if rec is None:
                rep.add(
                    UNTRACED, page, _text(text[at : at + 300])[:80], "a card of no known record"
                )
                continue
            rep.counts["evidence cards"] += 1
            out.append(Card(at, end, rec))
        return out

    def bubbles(self, page: str, text: str, rep: Report) -> None:
        cards = self.cards(page, text, rep)
        self.viewer(page, text, cards, rep)
        found = list(_BUBBLE.finditer(text))
        # a bubble in a form no pattern reads is reported: a new page must not pass unread
        unread = sum("d-rec" not in m.group(0) for m in _ANY_MSG.finditer(text)) - len(found)
        if unread:
            rep.add(
                UNTRACED, page, f"{unread} message bubbles", "in a form this tracer cannot read"
            )
        shown: Counter[int] = Counter()  # the card's own record, as this tracer read it
        for i, m in enumerate(found):
            at = m.start()
            card = next((c for c in cards if c.start < at < c.end), None)
            only = card.rec.source if card else None
            seg = text[at : found[i + 1].start() if i + 1 < len(found) else at + 4000]
            seg = seg.split("</li>", 1)[0] if m.group(0).startswith("<li") else seg
            seg = seg.split("<p class='ev-rec'>", 1)[0]
            bm = re.search(r"<div class='body'><span class=\"q\">(.*?)</span></div>", seg, re.S)
            lt = _LT_RE.search(seg)
            target = card is not None and re.search(r"\btarget\b", m.group(0)) is not None
            if bm is not None and lt is None and "no time in source" in seg:
                if target and self._timeless(page, html.unescape(bm.group(1)), card.rec, rep):
                    shown[card.start] += 1
                    continue
            if bm is None or lt is None:
                rep.add(
                    UNTRACED, page, _text(seg)[:80], "a message with no text or no time to check"
                )
                continue
            self._read.append((at + lt.start(), at + lt.end()))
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
                # shown with no words: a message the case holds with none, at that second
                rows = self._at(t, only) if self._wordless(t, card) else []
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
            if target:
                shown[card.start] += 1
                rep.counts["bubbles marked as the card's record"] += 1
                own = [row.cells for row in self.rows_of(card.rec.id)]
                # an attachment is shown in its message's bubble
                held = self.recs.get(card.rec.message or "", card.rec)
                wordless = not body and bool(held.kind != "message" or held.body)
                if wordless or not any(row.cells in own for row in rows):
                    rep.add(
                        WRONG_VALUE,
                        page,
                        f"{body[:60]!r} at {lt.group(1)}",
                        f"marked as the card's record, which is {card.rec.id}",
                    )
            way = _WAY.search(seg)
            if who is not None and way is not None:
                said = _text(way.group(1)).strip()
                if _WAY_WORDS.get(said, said.removeprefix("direction ")) != who.group(1):
                    rep.add(
                        WRONG_VALUE,
                        page,
                        f"{said} on {body[:40]!r} at {lt.group(1)}",
                        f"the bubble's own direction is {who.group(1)}",
                    )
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
        self.card_floor(page, text, cards, shown, rep)

    def _wordless(self, t: datetime, card: Card | None) -> bool:
        """Whether the case holds a message with no text at a second, in the conversation of
        the card that shows it (anywhere, outside a card). A phone's system log can hold a
        wordless twin of a message at its very second, so the time alone would let a message
        lose its words unseen."""
        if self._no_words is None:
            self._no_words = [
                (r, own.replace(microsecond=0))
                for r in self.recs.values()
                if r.kind == "message" and not r.body and (own := parse_ts(r.ts_utc)) is not None
            ]
        t = t.replace(microsecond=0)
        rec = card.rec if card is not None else None
        if rec is not None and rec.message:
            rec = self.recs.get(rec.message, rec)
        return any(
            at == t
            and (rec is None or r.source == rec.source)
            and (rec is None or rec.thread is None or r.thread == rec.thread)
            for r, at in self._no_words
        )

    def _timeless(self, page: str, body: str, rec: Rec, rep: Report) -> bool:
        """A card's record that has no time: a contact entry ("[contact] name: number"), or a
        message or call the source gives none for. True when it was read."""
        if rec.ts_utc:
            rep.add(WRONG_TIME, page, rec.id, f"shown with no time; its record has {rec.ts_utc}")
            return True
        rep.counts["records shown with no time"] += 1
        rows = self.rows_of(rec.id)
        if rec.kind == "contact":
            line = f"[contact] {_fold(rec.body or '') or '(no name)'}: {rec.parties[0]}"
            texts = [v for row in rows for v in row.texts()]
            named = all(any(w in v for v in texts) for w in (rec.body or "").split())
            if _fold(body) != _fold(line):
                rep.add(WRONG_VALUE, page, f"{body[:80]!r} for {rec.id}", "not its contact entry")
            elif not named or not any(self._row_has(row, rec.parties[0]) for row in rows):
                rep.add(WRONG_VALUE, page, f"{body[:80]!r} for {rec.id}", "not in its original row")
        elif rec.kind == "call":
            self._call_line(page, body.removeprefix("[call] "), rec, rows, rep)
        elif body and not any(body in row.texts() for row in rows):
            rep.add(WRONG_VALUE, page, f"{body[:80]!r} for {rec.id}", "not in its original row")
        return True

    def card_floor(
        self, page: str, text: str, cards: list[Card], shown: Counter[int], rep: Report
    ) -> None:
        """Each card must show its record in a form this tracer read: one message marked as the
        record, or, for a record that stands alone, its words in the card's quote and its time
        in the line under it. The exported values must be read too. A card that shows none of
        them passed unread before this floor (the redesigned claim page, 2026-12-20)."""
        for c in cards:
            seg = text[c.start : c.end]
            solo = _SOLO.search(seg)
            if page.startswith("evidence_") and shown[c.start]:
                # an item's own page quotes the record above the conversation that shows it
                line = self._EV_REC_LINE.search(seg)
                quote = html.unescape(solo.group(1)) if solo is not None else ""
                if not self._alone(quote, c.rec, line.group(1) if line else ""):
                    rep.add(
                        WRONG_VALUE,
                        page,
                        f"{quote[:80]!r} for {c.rec.id}",
                        "not its record's words",
                    )
            if solo is not None and not shown[c.start]:
                quote = html.unescape(solo.group(1))
                line = self._EV_REC_LINE.search(seg)
                if self._alone(quote, c.rec, line.group(1) if line else ""):
                    rep.counts["records shown alone"] += 1
                else:
                    rep.add(
                        WRONG_VALUE, page, f"{quote[:80]!r} for {c.rec.id}", "not the card's record"
                    )
                lt = _LT_RE.search(line.group(1)) if line else None
                if c.rec.ts_utc and lt is None:
                    rep.add(UNTRACED, page, c.rec.id, "a card that shows no time for its record")
            elif shown[c.start] != 1:
                rep.add(
                    UNTRACED,
                    page,
                    c.rec.id,
                    f"a card with {shown[c.start]} messages read as its record, not 1",
                )
            if seg.startswith("<div class='d-card'"):
                continue  # a decided record's card shows no exported values
            own = {c.rec.id, c.rec.message}
            values = {
                m.group("id") for k in (0, 5) for m in _MENTIONS[k].finditer(text, c.start, c.end)
            }
            if c.rec.ts_utc and not values & own:
                rep.add(UNTRACED, page, c.rec.id, "a card whose exported time was not read")

    def _alone(self, quote: str, rec: Rec, line: str) -> bool:
        """Whether a card's quote is its record's own words. A call's or a contact's are the
        line Mabillon writes for it, or a part of that line; the whole line stands under the
        quote."""
        whole = next(
            (html.unescape(x) for x in _Q_RE.findall(line) if quote in html.unescape(x)), quote
        )
        if rec.kind == "contact":
            entry = f"{rec.body or '(no name)'}: {rec.parties[0]}"
            return bool(quote.strip()) and _fold(whole) == _fold(entry)
        if rec.kind == "call":
            probe = Report()
            self._call_line("", whole, rec, self.rows_of(rec.id), probe)
            return bool(quote.strip()) and probe.ok()
        return bool(quote.strip()) and quote.strip() in (rec.body or "")

    def viewer(self, page: str, text: str, cards: list[Card], rep: Report) -> None:
        """What a card in the claim page's viewer says of its record apart from the messages:
        its file and place, and the record id under its exported values."""
        for c in cards:
            seg = text[c.start : c.end]
            if not seg.startswith("<article"):
                continue
            place = _V_PLACE.search(seg)
            files = re.findall(r'<span class="q">([^<]+)</span>', place.group(1)) if place else []
            loc = re.search(r"at <span class='mono'>([^<]+)", place.group(1)) if place else None
            shown = (
                (self.by_file.get(html.unescape(files[0])), html.unescape(loc.group(1)))
                if files and loc
                else None
            )
            if shown is None:
                rep.add(UNTRACED, page, c.rec.id, "a card whose place this tracer cannot read")
            else:
                rep.counts["card places shown"] += 1
                if shown != (c.rec.source, c.rec.locator):
                    rep.add(
                        WRONG_VALUE,
                        page,
                        f"{shown[0]} {shown[1]} for {c.rec.id}",
                        f"its record is at {c.rec.source} {c.rec.locator}",
                    )
            ids = {html.unescape(x) for x in re.findall(r"· (" + _RECID + r")</span>", seg)}
            if ids - {c.rec.message} != {c.rec.id}:
                rep.add(
                    WRONG_VALUE,
                    page,
                    f"{', '.join(sorted(ids)) or 'no record id'} on the card of {c.rec.id}",
                    "the exported values name another record",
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
                times = self._times(rec, rows)
                g = m.groupdict()
                for k in ("utc", "utcs", "local", "raw", "rawb"):
                    if g.get(k):
                        self._read.append(m.span(k))
                if g.get("stored"):
                    self._stored(page, g["stored"], rec, rows, rep)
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
    def _times(rec: Rec, rows: list[Row]) -> set[datetime]:
        """The time a record may be shown with: the one stored for it, when its original row
        holds it. Another time of the row (a read or delivered time) is not the record's."""
        times = {t.replace(microsecond=0) for row in rows for _k, t in row.times()}
        own = parse_ts(rec.ts_utc)
        return times & {own.replace(microsecond=0)} if own is not None else times

    def _stored(self, page: str, line: str, rec: Rec, rows: list[Row], rep: Report) -> None:
        """What a message's service or a call's kind was stored as, and what the source wrote."""
        rep.counts["stored services and kinds shown"] += 1
        m = re.fullmatch(
            r"; stored (?:service|kind) (\w+)"
            r"(?:, source wrote <span class=\"q\">([^<]*)</span>)?",
            line,
            re.S,
        )
        if m is None:
            rep.add(UNTRACED, page, _text(line)[:80], "a stored value in a form no check reads")
            return
        stored, raw = m.group(1), html.unescape(m.group(2)) if m.group(2) else None
        if rec.stored_as is None or stored != rec.stored_as[0]:
            rep.add(WRONG_VALUE, page, f"stored {stored} for {rec.id}", f"stored {rec.stored_as}")
        elif raw is not None and not any(raw in v for row in rows for v in row.texts()):
            rep.add(WRONG_VALUE, page, f"{raw} for {rec.id}", "not in its original row")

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
            times = self._times(rec, rows)
            for lt in _LT_RE.finditer(line):
                self._read.append((m.start(1) + lt.start(), m.start(1) + lt.end()))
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
                self._read.append((m.start("lead") + lt.start(), m.start("lead") + lt.end()))
                times = self._times(rec, rows)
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
        none = ", two different lengths" if rec.two_lengths else ", duration not given"
        # a card's quote and a check's table write a missing length as the stored words do
        what = re.sub(r", duration unknown$", none, what)
        length = _READ_LENGTH.search(what)
        shown = None
        if length is not None and length.group(0) != none:
            # the other wording is no length a record can have
            shown = reading_seconds(length.group(0)) if re.search(r"\d", length.group(0)) else -1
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
            self._read += [
                (m.start() + lt.start(), m.start() + lt.end()) for lt in _LT_RE.finditer(row_html)
            ]
            self._table_row(page, row_html, last_day, named[0], rep)

    def _table_row(self, page: str, row_html: str, last_day: str, rec: Rec, rep: Report) -> None:
        rows = self.rows_of(rec.id)
        if not rows:
            rep.add(NO_ROW, page, rec.id, f"no original row at {rec.locator}")
            return
        rep.counts["record table rows"] += 1
        times = self._times(rec, rows)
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
            if rec.kind == "contact" and any(self._contact(body, row) for row in rows):
                return
            if not any(body in row.texts() for row in rows):
                trimmed = any(v.strip() == body.strip() for row in rows for v in row.texts())
                rep.add(
                    WHITESPACE if trimmed else WRONG_VALUE,
                    page,
                    f"{body[:80]} for {rec.id}",
                    "the message shown is not a cell of its original row",
                )

    @staticmethod
    def _contact(shown: str, row: Row) -> bool:
        """A saved contact as Mabillon words one: "name: number", each a cell of its own row. An
        address book may keep a first and a last name in two cells, and a number after its kind
        ("Mobile: (919) 555-0100"), one on each line."""
        cells = {x.strip() for x in row.texts()} | {"(no name)"}
        name, _, ident = shown.rpartition(": ")
        whole = name in cells or any(
            name[:k] in cells and name[k + 1 :] in cells for k, x in enumerate(name) if x == " "
        )
        lines = (x.strip() for c in cells for x in re.split(r"[\n;,]", c))
        kinds = (re.fullmatch(r"[A-Za-z][A-Za-z ]*: (\S.*)", x) for x in lines)
        return whole and (ident in cells or any(m and m[1] == ident for m in kinds))

    # ---- 3b. the context a passage is shown in (selection audit, Context Restore)

    def _shown_record(
        self, page: str, sid: str, locator: str, what: str, rep: Report
    ) -> tuple[Rec, list[Row]] | None:
        rec = self.by_locator.get((sid, locator))
        rows = self.rows_of(rec.id) if rec is not None else []
        if rec is None or not rows:
            rep.add(NO_ROW, page, f"{sid} {locator}", f"{what} at a place the case does not hold")
            return None
        return rec, rows

    def _message_shown(
        self,
        page: str,
        rec: Rec,
        rows: list[Row],
        shown: dict[str, str | None],
        rep: Report,
    ) -> None:
        """One message shown with its place: its times, words, parties and direction are its
        original row's."""
        times = self._times(rec, rows)
        stamps = [shown.get("utc"), shown.get("local")]
        for s in filter(None, stamps):
            if self.local_to_utc(s) not in times:
                rep.add(WRONG_TIME, page, f"{s} for {rec.id}", "not its original row's time")
        if rec.ts_utc and not any(stamps):
            rep.add(UNTRACED, page, rec.id, "a message shown with no time this tracer read")
        body = shown.get("body") or ""
        texts = [v for row in rows for v in row.texts()]
        if body != (rec.body or "") or (body and body not in texts):
            same = body.strip() == (rec.body or "").strip() and any(
                body.strip() == v.strip() for v in texts
            )
            if body.startswith("[call] ") and rec.kind == "call":
                self._call_line(page, body.removeprefix("[call] "), rec, rows, rep)
            else:
                rep.add(
                    WHITESPACE if same else WRONG_VALUE,
                    page,
                    f"{body[:80]!r} for {rec.id}",
                    "not a cell of its original row",
                )
        for x in _ids_in(shown.get("who") or ""):
            if not any(self._row_has(row, x) for row in rows):
                rep.add(
                    WRONG_VALUE,
                    page,
                    f"{x} for {rec.id}",
                    "a party not in its original row",
                )
        way = shown.get("way")
        given = {_direction(row) for row in rows} - {None}
        if way in ("incoming", "outgoing"):
            if not given:
                rep.add(UNSTATED, page, f"{way} for {rec.id}", "no cell of its row states one")
            elif way not in given:
                rep.add(
                    WRONG_VALUE, page, f"{way} for {rec.id}", "its row gives the other direction"
                )

    def context_bubbles(self, page: str, text: str, rep: Report) -> None:
        """The messages around a quoted one (the selection audit, on screen and in the report):
        each names its own place, so each is read against that one row."""
        found = list(_CONTEXT.finditer(text))
        unread = len(re.findall(r"<div class='bub[ ']", text)) - len(found)
        if unread:
            rep.add(
                UNTRACED, page, f"{unread} context messages", "in a form this tracer cannot read"
            )
        for m in found:
            place = m.group("place").split(" ", 1)
            if len(place) != 2:
                rep.add(UNTRACED, page, m.group("place"), "a context message names no place")
                continue
            got = self._shown_record(
                page, html.unescape(place[0]), html.unescape(place[1]), "a message", rep
            )
            if got is None:
                continue
            rep.counts["context messages"] += 1
            for name in map(html.unescape, _Q_RE.findall(m.group("att"))):
                if name not in self.attached.get(got[0].id, ()):
                    rep.add(WRONG_VALUE, page, f"{name} for {got[0].id}", "not its attachment")
            if m.group("local"):
                self._read.append(m.span("local"))
            who = m.group("who")
            said = re.search(r"\b(incoming|outgoing)\b", who or "")
            self._message_shown(
                page,
                *got,
                {
                    "local": m.group("local"),
                    "body": "".join(html.unescape(x) for x in _Q_RE.findall(m.group("body"))),
                    "who": _text(who.split(">", 1)[-1]) if who else None,
                    "way": said.group(1) if said else None,
                },
                rep,
            )

    def context_tables(self, page: str, text: str, rep: Report) -> None:
        """The other conversations near a passage: a table with a row a message."""
        for t in re.finditer(r"<table class='ctx'>(.*?)</table>", text, re.S):
            for r in re.finditer(r"<tr>(<td.*?)</tr>", t.group(1), re.S):
                cells = list(re.finditer(r"<td[^>]*>(.*?)</td>", r.group(1), re.S))
                at = t.start(1) + r.start(1)
                place = _text(cells[-1].group(1)).split(" ", 1)
                if len(cells) != 8 or len(place) != 2:
                    rep.add(UNTRACED, page, _text(r.group(0))[:120], "a context row no check reads")
                    continue
                got = self._shown_record(page, place[0], place[1], "a message", rep)
                if got is None:
                    continue
                rep.counts["context table rows"] += 1
                utc, local, raw, who, way, body = (_text(c.group(1)) for c in cells[:6])
                self._read += [(at + c.start(1), at + c.end(1)) for c in cells[:3]]
                stamp = {k: v for k, v in (("utc", utc), ("local", local)) if _LOCAL_RE.search(v)}
                if raw and got[0].ts_raw:
                    self._printed(page, raw.split(" (")[0].strip(), *got, rep)
                if body in ("(no text)", "no text"):
                    body = ""
                said = {**stamp, "who": who, "way": way, "body": body}
                self._message_shown(page, *got, said, rep)

    # ---- 3c. a stated time read as a window, and a time given again in the phone's zone

    def windows(self, page: str, text: str, rep: Report) -> None:
        """A window or a moment printed in a zone and again in UTC, or as printed and again in
        the phone's zone: both must be the same moment."""
        for m in _WINDOW.finditer(text):
            rep.counts["windows shown in two zones"] += 1
            self._read += [m.span(k) for k in ("a", "b", "c", "d") if m.group(k)]
            for local, utc in ((m.group("a"), m.group("c")), (m.group("b"), m.group("d"))):
                if (local is None) != (utc is None) or (
                    local is not None and not _same_moment(local, m.group("zone"), utc)
                ):
                    rep.add(
                        WRONG_TIME,
                        page,
                        f"{local} {m.group('zone')} as {utc} UTC",
                        "the two are not the same moment",
                    )
        for m in _OWN_ZONE.finditer(text):
            rep.counts["printed times read in the phone's zone"] += 1
            self._read.append(m.span("local"))
            t = parse_ts(html.unescape(m.group("raw")).split(" (")[0])
            zone = ZoneInfo(m.group("zone"))
            want = t.astimezone(zone) if t is not None else None
            if want is None or m.group("local") not in (
                f"{want:%Y-%m-%d %H:%M:%S %Z}",
                reading_text(want.replace(tzinfo=None), want.tzname() or ""),
            ):
                rep.add(
                    WRONG_TIME,
                    page,
                    f"{m.group('raw')} as {m.group('local')}",
                    f"it reads {want:%Y-%m-%d %H:%M:%S %Z}" if want else "not a time",
                )

    # ---- 3d. what a page must hold, so that a page read as empty fails

    def claim_page(self, page: str, text: str, rep: Report) -> None:
        """A claim's page and the report against what the case holds for them: every evidence
        item, the claim's own words and all that its checks say. Read from the database, so a
        page this tracer reads nothing on is a mismatch, not a clean page."""
        one = re.fullmatch(r"claim_(.+)\.html", page)
        if one is None and page != "report.html":
            return
        if one is not None and one.group(1) not in self.claim_texts:
            rep.add(NO_ROW, page, one.group(1), "a claim the case does not hold")
            return
        claims = [one.group(1)] if one is not None else list(self.claim_texts)
        shown = {html.unescape(x) for x in re.findall(r"id='(ev:[^']+)'", text)}
        if one is not None:
            # an item labeled irrelevant is a link to its own page
            shown |= {
                urllib.parse.unquote(html.unescape(x))
                for x in re.findall(r"/evidence\?id=(ev%3A[^'&]+)", text)
            }
        # the report leaves out the items labeled irrelevant; a claim's page shows them
        want = {
            e
            for c in claims
            for e, stance in self.items.get(c, {}).items()
            if one is not None or stance != "irrelevant"
        }
        rep.counts["evidence items expected"] += len(want)
        rep.counts["evidence items found"] += len(want & shown)
        for e in sorted(want - shown):
            rep.add(UNTRACED, page, e, "an evidence item of the case this page does not show")
        for e in sorted(shown - want):
            rep.add(NO_ROW, page, e, "an evidence item the case does not hold here")
        if one is None:
            read = {m.group("id") for m in _MENTIONS[1].finditer(text)}
            for rid in sorted({e.split("|")[1] for e in want & shown} - read):
                rec = self.recs.get(rid)
                if rec is None or (rec.ts_utc and rec.kind != "attachment"):
                    rep.add(UNTRACED, page, rid, "an evidence row whose time was not read")
        plain = _with_ids(without_search(text))
        cited = "\0".join(html.unescape(x) for x in _Q_RE.findall(_JOIN_RE.sub(_join_cited, text)))
        for c in claims:
            rep.counts["claim texts expected"] += 1
            if self.claim_texts[c] not in cited:
                rep.add(UNTRACED, page, self.claim_texts[c][:120], f"{c}'s text is not on its page")
            if one is not None and _fold(self.paragraphs[c]) not in _fold(cited):
                rep.add(UNTRACED, page, self.paragraphs[c][:120], f"{c}'s paragraph is not here")
        # each check's words, as many times as the page's checks say them
        due = Counter(_fold(d) for c in claims for d in self.details.get(c, []))
        for d, n in due.items():
            rep.counts["check statements expected"] += n
            if (k := plain.count(d)) < n:
                rep.add(
                    WRONG_VALUE, page, d[:160], f"{n} checks say this; the page has it {k} times"
                )
        # what the page's top says was searched and found, each the check's own words
        for said, words in re.findall(
            r"<p class=[\"']gap-detail[\"']><b>(Searched|Found)</b>(.*?)</p>", text, re.S
        ):
            words = _with_ids(words)
            if words not in due and f"{said} {words}" not in due:
                rep.add(WRONG_VALUE, page, f"{said} {words}"[:160], "no check says this")
        # the tables of checks repeat both in full, one row for each check
        for table in re.findall(r"<table[^>]*>(?:(?!<table).)*?</table>", text, re.S):
            heads = re.findall(r"<th[^>]*>(.*?)</th>", table, re.S)
            if "What was searched" not in heads:
                continue
            at = [k for k, h in enumerate(heads) if h in ("What was searched", "Detail")]
            for row in re.findall(r"<tr>(<td.*?)</tr>", table, re.S):
                cells = re.findall(r"<td[^>]*>(.*?)</td>", row, re.S)
                for cell in (cells[k] for k in at if k < len(cells)):
                    rep.counts["cells of the checks tables"] += 1
                    if (words := _with_ids(cell)) and words not in due:
                        rep.add(WRONG_VALUE, page, words[:160], "no check says this")
        # a check's words may stand on the page more than once: no other copy may differ
        for d in sorted(due, key=len, reverse=True):
            plain = plain.replace(d, "\1")
        for m in SENTENCE.finditer(plain):
            rep.add(
                WRONG_VALUE,
                page,
                plain[max(0, m.start() - 20) : m.end() + 100],
                "a check's sentence that is not as the check says it",
            )

    def unread_times(self, page: str, text: str, rep: Report) -> None:
        """Every time on the page must have been read by one of the checks above, or stand
        inside a cited span (the source's or the document's own words). One that was not is a
        mismatch: a new way of showing a time must get its own check. Not on the pages of WHOLE."""
        if self.word_for_word and kind_of(page) in WHOLE:
            return
        spans = sorted([*self._read, *(m.span() for m in _Q_RE.finditer(text))])
        spans += [m.span() for m in _NO_PAGE.finditer(text)]
        merged: list[list[int]] = []
        for a, b in sorted(spans):
            if merged and a <= merged[-1][1]:
                merged[-1][1] = max(b, merged[-1][1])
            else:
                merged.append([a, b])
        starts = [a for a, _b in merged]
        # a line the word reader held whole to what the case gives has its time read there
        held = Counter(m.group(0) for m in _ANY_TIME.finditer(self.exact.get(page, "")))
        for m in _ANY_TIME.finditer(text):
            i = bisect.bisect_right(starts, m.start()) - 1
            rep.counts["times on the pages"] += 1
            if i < 0 or merged[i][1] < m.end():
                if _MADE.search(text, max(0, m.start() - 8), m.end() + 4):
                    rep.counts["when the report was made"] += 1
                    continue
                if m.group(0) in self.stored_times:
                    # the report prints a time the tool stored as it is
                    rep.counts["tool-stored times shown"] += 1
                    continue
                if self._rationale_time(page, text, m, rep):
                    continue
                if held[m.group(0)]:
                    held[m.group(0)] -= 1
                    rep.counts["times held with their whole line"] += 1
                    continue
                around = _text(text[max(0, m.start() - 160) : m.end() + 40])[-140:]
                shown = f"{m.group(0)} in {_fold(around)!r}"
                rep.add(UNTRACED, page, shown, "a time no check read")

    def _rationale_time(self, page: str, text: str, m: re.Match[str], rep: Report) -> bool:
        """A time in a model's rationale. It is the model's words, not a record's field, but
        a reader takes it for the record's time, so it must be that. True when it was read."""
        at = text.rfind("Model rationale (inferred)", 0, m.start())
        if at < 0 or re.search(r"</p>|</td>|</li>", text[at : m.start()]):
            return False
        ids = [x for x in _EV_ID.finditer(text, 0, at)]
        rid = (
            urllib.parse.unquote(html.unescape(ids[-1].group(1) or ids[-1].group(2))).split("|")[1]
            if ids
            else ""
        )
        rec = self.recs.get(rid)
        own = parse_ts(rec.ts_utc) if rec is not None else None
        rep.counts["times in a model's rationale"] += 1
        if rec is None or own is None:
            rep.add(WRONG_TIME, page, f"{m.group(0)} for {rid}", "its record has no time")
            return True
        zone = self.zones.get(rec.source, UTC)
        forms = set()
        for t in (own.astimezone(zone), own):
            forms |= {f"{t:%Y-%m-%d %H:%M:%S}", f"{t:%Y-%m-%d %H:%M}", f"{t:%Y-%m-%dT%H:%M:%S}Z"}
        if m.group(0) not in forms and not self._quoted_there(text[at : m.end()], m.group(0), rec):
            rep.add(
                WRONG_TIME,
                page,
                f"{m.group(0)} in the rationale on {rid}",
                f"its record's time is {own.astimezone(zone):%Y-%m-%d %H:%M:%S %Z}",
            )
        return True

    def _quoted_there(self, said: str, shown: str, rec: Rec) -> bool:
        """Whether a rationale's time is that of another message of the same conversation whose
        words it quotes just before (a reply's rationale names the message it answers)."""
        quotes = [_fold(x) for x in re.findall(r"[\"“]([^\"”]+)[\"”]", html.unescape(_text(said)))]
        return any(
            r.thread == rec.thread
            and rec.thread
            and r.source == rec.source
            and _fold(r.body or "") in quotes[-1:]
            and any(shown in f for f in self._forms(r))
            for r in self.recs.values()
        )

    def quiet_stretches(self, page: str, text: str, rep: Report) -> None:
        """Each quiet stretch: the times it runs between and its length are those of the two
        records it names (whose own times the record checks read)."""
        # a claim's missing assumptions use the same card: a stretch's line starts with "No"
        starts = [
            m.start()
            for m in re.finditer(
                r"<div class='gap'>(?:<div class='meta'>[^<]*</div>)?"
                r"<div class='stmt'>No ",
                text,
            )
        ]
        ends = [*starts, len(text)][1:]
        for a, b in zip(starts, ends, strict=True):
            seg = text[a:b]
            rep.counts["quiet stretches"] += 1
            two = re.search(
                rf"Last before: ({_LOCAL}) <span class='mono'>({_RECID})</span>;"
                rf" first after: ({_LOCAL}) <span class='mono'>({_RECID})</span>",
                seg,
            )
            if two is None:
                rep.add(UNTRACED, page, _text(seg)[:120], "a quiet stretch names no two records")
                continue
            said = [
                (m.span(x), m.span(y))
                for m in _BETWEEN.finditer(seg)
                for x, y in (("a", "b"), ("a2", "b2"))
                if m.group(x)
            ]
            forms = []
            for g in (1, 3):
                d = datetime.fromisoformat(two.group(g)[:19])
                abbr = two.group(g)[20:].split(" ")[0]
                forms.append({f"{d:%Y-%m-%d %H:%M:%S} {abbr}", reading_text(d, abbr)})
            for one, two_ in said:
                self._read += [(a + i, a + j) for i, j in (one, two_)]
                x, y = _text(seg[slice(*one)]), _text(seg[slice(*two_)])
                if x not in forms[0] or y not in forms[1]:
                    rep.add(
                        WRONG_TIME,
                        page,
                        f"{x} to {y}",
                        f"the stretch's records are at {two.group(1)} and {two.group(3)}",
                    )
            for m in _FROM_READING.finditer(seg):
                self._read.append((a + m.start(1), a + m.end(1)))
                if m.group(1) not in forms[0]:
                    rep.add(WRONG_TIME, page, m.group(1), f"the stretch starts at {two.group(1)}")
            if not said:
                rep.add(UNTRACED, page, _text(seg)[:120], "a quiet stretch with no times read")
            first, last = (self.recs.get(two.group(k)) for k in (2, 4))
            t0, t1 = (parse_ts(r.ts_utc) if r else None for r in (first, last))
            line = seg.split("<div class='stmt'>", 1)[-1].split("</div>", 1)[0]
            length = re.search(
                r"(?:for|:) (?=\d)(?:(\d+) days?)? ?(?:(\d+) h)?\.?$", _text(line).strip()
            )
            if t0 is None or t1 is None or length is None:
                rep.add(UNTRACED, page, _text(seg)[:120], "a quiet stretch with no length read")
            elif int(length.group(1) or 0) * 24 + int(length.group(2) or 0) not in _hours(t1 - t0):
                rep.add(
                    WRONG_VALUE,
                    page,
                    length.group(0),
                    f"its records are {(t1 - t0).total_seconds() / 3600:.1f} h apart",
                )

    def exchanges(self, page: str, text: str, rep: Report) -> None:
        """An exchange's own line ("quotes 1 of the 13 messages in this exchange (2022-11-14
        20:26 to 20:42 EST)", "no messages in this thread from ... to ..."): its times are
        messages of the conversation shown under it, and it holds that many between them."""
        for m in _EXCHANGE.finditer(text):
            under = _CONTEXT.search(text, m.end())
            place = under.group("place").split(" ", 1) if under else []
            rec = (
                self.by_locator.get((html.unescape(place[0]), html.unescape(place[1])))
                if len(place) == 2
                else None
            )
            zone = self.zones.get(rec.source, UTC) if rec is not None else UTC
            if rec is None:
                held = []
            elif m.group("wide"):
                held = self.phone_times[rec.source]
            else:
                held = self.threads.get(rec.thread or "", [])
            times = [f"{t.astimezone(zone):%Y-%m-%d %H:%M}" for t in sorted(held)]
            rep.counts["exchange lines"] += 1
            self._read.append(m.span("a"))
            a, b = m.group("a"), m.group("b") or m.group("a")
            if m.group("b"):
                self._read.append(m.span("b"))
                b = b if len(b) > 5 else f"{a[:10]} {b}"
            if a not in times or b not in times:
                rep.add(WRONG_TIME, page, _text(m.group(0))[-90:], "not times of this conversation")
            elif m.group("n") and sum(a <= t <= b for t in times) != int(m.group("n")):
                n = sum(a <= t <= b for t in times)
                rep.add(WRONG_VALUE, page, _text(m.group(0))[-90:], f"it holds {n} between them")

    def _forms(self, rec: Rec) -> set[str]:
        """How a record's own time may be printed: its phone's local time, in both forms."""
        t = parse_ts(rec.ts_utc)
        if t is None:
            return set()
        d = t.astimezone(self.zones.get(rec.source, UTC))
        abbr = d.tzname() or "UTC"
        off = f"{d:%z}"
        plain = f"{d:%Y-%m-%d %H:%M:%S} {abbr}"
        return {
            plain,
            f"{plain} (UTC{off[:3]}:{off[3:]})",
            reading_text(d.replace(tzinfo=None), abbr),
        }

    def searched(self, page: str, text: str, rep: Report) -> None:
        """The days searched for words about another person's phone: two days either side of
        a message the page shows, on that message's phone."""
        for m in _SEARCHED.finditer(text):
            rep.counts["searched ranges shown"] += 1
            self._read += [m.span("a"), m.span("b")]
            a, b = (datetime.fromisoformat(m.group(k)).replace(tzinfo=UTC) for k in ("a", "b"))
            mid = a + _SEARCHED_EACH_SIDE
            if b - a != 2 * _SEARCHED_EACH_SIDE or not any(
                r.source == m.group("src")
                and r.kind == "message"
                and (own := parse_ts(r.ts_utc)) is not None
                and own.replace(second=0, microsecond=0) == mid
                and r.id in html.unescape(text)
                for r in self.recs.values()
            ):
                rep.add(WRONG_TIME, page, m.group(0), "not two days either side of a message here")

    def dated_records(self, page: str, text: str, rep: Report) -> None:
        """The first and last time a source's messages and calls have."""
        for m in _DATED.finditer(text):
            rep.counts["spans of dated records shown"] += 1
            self._read += [m.span("a"), m.span("b")]
            at = sorted(
                r.ts_utc
                for r in self.recs.values()
                if r.source == m.group("src") and r.kind in ("message", "call") and r.ts_utc
            )
            if not at or (m.group("a"), m.group("b")) != (at[0], at[-1]):
                rep.add(WRONG_TIME, page, _text(m.group(0)), "not its first and last record")

    def nearest(self, page: str, text: str, rep: Report) -> None:
        """The record nearest to a stated time that none was at: a message with those words, or
        a call with that party, at that time."""
        for m in _NEAREST.finditer(text):
            rep.counts["nearest records named"] += 1
            self._read.append(m.span("local"))
            words = _fold(_text(m.group("words"))).strip(' "')
            ids = _ids_in(words.removeprefix("with "))
            at = [
                r
                for r in self.recs.values()
                if r.kind == m.group("what") and m.group("local") in self._forms(r)
            ]
            held = [
                r
                for r in at
                if (
                    r.kind == "message"
                    and (
                        holds(r.body or "", words)
                        or straight(r.body or "").startswith(straight(words).rstrip("…. "))
                    )
                )
                or (
                    r.kind == "call"
                    and all(self._has_ids(x, " ".join(ids)) for x in self.rows_of(r.id))
                )
            ]
            if not held:
                rep.add(
                    WRONG_TIME if not at else WRONG_VALUE,
                    page,
                    f"{words[:80]!r} at {m.group('local')}",
                    f"no {m.group('what')} of the case is that one",
                )

    def placed(self, page: str, text: str, rep: Report) -> None:
        """Where the Timeline says a record is, beside a time it is not compared with. Which record
        the sentence means is read_timeline.py's to work out."""
        for m in _PLACED.finditer(text):
            rep.counts["records placed beside a stated time"] += 1
            self._read.append(m.span("local"))
            if not any(m["local"] in self._forms(r) for r in self.recs.values()):
                rep.add(WRONG_TIME, page, _text(m[0]), "no record of the case has that time")

    def stored_time(self, page: str, text: str, rep: Report) -> None:
        """The time a near miss gives as its record stores it: as exported, and in UTC."""
        for m in _AS_STORED.finditer(text):
            rep.counts["times given as stored"] += 1
            self._read.append(m.span())
            raw = html.unescape(m["raw"])
            at = {x.ts_raw or "not kept" for x in self.recs.values() if _utc_said(x) == m["utc"]}
            if raw not in at:
                rep.add(WRONG_TIME, page, _text(m[0]), "no record of the case stores that")

    def alternatives(self, page: str, text: str, rep: Report) -> None:
        """A record under "Other explanations to check": its own line, and each time in the
        sentence above it, which reads that record's time on this clock or another."""
        for m in _ALTERNATIVE.finditer(text):
            rep.counts["records under other explanations"] += 1
            rec = self.recs.get(m.group("id"))
            rows = self.rows_of(rec.id) if rec is not None else []
            if rec is None or not rows:
                rep.add(NO_ROW, page, m.group("id"), "a record the case does not hold")
                continue
            forms = self._forms(rec)
            self._read += [m.span("local"), m.span("raw")]
            if m.group("local") not in forms:
                rep.add(WRONG_TIME, page, f"{m.group('local')} for {rec.id}", "not its time")
            self._printed(
                page, html.unescape(m.group("raw")).split(" (")[0].strip(), rec, rows, rep
            )
            at = m.start("said")
            own = parse_ts(rec.ts_utc)
            for c in _CLOCK.finditer(m.group("said")):
                self._read.append((at + c.start(3), at + c.end(3)))
                off = timedelta(hours=int(c.group(1)), minutes=int(c.group(1)[0] + c.group(2)))
                if own is None or f"{own + off:%Y-%m-%d %H:%M}" != c.group(3):
                    rep.add(WRONG_TIME, page, f"{c.group(0)} for {rec.id}", "not its time there")
            for t in re.finditer(_LOCAL, m.group("said")):
                self._read.append((at + t.start(), at + t.end()))
                if t.group(0) not in forms:
                    rep.add(WRONG_TIME, page, f"{t.group(0)} for {rec.id}", "not its time")
            for t in _PRINTED.finditer(m.group("said")):
                self._read.append((at + t.start(1), at + t.end(1)))
                self._printed(page, html.unescape(t.group(1)).split(" (")[0], rec, rows, rep)

    def irrelevant(self, page: str, text: str, rep: Report) -> None:
        """A claim page's list of the records labeled irrelevant: a line a record."""

        def of(line: str) -> Rec | None:
            ev = _EV_ID.search(line)
            rid = urllib.parse.unquote(html.unescape(ev.group(2) or "")).split("|") if ev else []
            return self.recs.get(rid[1]) if len(rid) == 3 else None

        fold = re.search(r"<details class='fold' id='irrelevant'>.*?</ul>", text, re.S)
        if fold is not None:
            self._record_lines(page, fold, of, "an irrelevant record", rep)

    def unanswered(self, page: str, text: str, rep: Report) -> None:
        """A claim page's list of the records the AI gave no usable answer about: a line a record,
        under the same rules as the irrelevant ones."""
        box = re.search(r"<div class='no-answer'>.*?</ul>", text, re.S)
        if box is not None:
            self._record_lines(page, box, lambda x: self._placed(x)[0], "a record to read", rep)

    def _record_lines(
        self,
        page: str,
        block: re.Match[str],
        of: Callable[[str], Rec | None],
        what: str,
        rep: Report,
    ) -> None:
        for li in re.finditer(r"<li>(.*?)</li>", block.group(0), re.S):
            line = li.group(1)
            if line.startswith("And "):
                continue  # how many more there are: read with the page's words
            rec = of(line)
            rows = self.rows_of(rec.id) if rec is not None else []
            if rec is None or not rows:
                rep.add(UNTRACED, page, _text(line)[:120], f"{what} no check reads")
                continue
            rep.counts[f"{what.split(' ', 1)[1]} shown in a list"] += 1
            lt = _LT_RE.search(line)
            if lt is not None:
                at = block.start() + li.start(1)
                self._read.append((at + lt.start(), at + lt.end()))
                if not self.reading_agrees(lt.group(1), lt.group(2)):
                    rep.add(WRONG_TIME, page, lt.group(0), "the two forms differ")
            loc = re.search(r"at <span class='mono'>([^<]+)</span>", line)
            if loc is None or html.unescape(loc.group(1)) != rec.locator:
                rep.add(WRONG_VALUE, page, _text(line)[-80:], f"its place is {rec.locator}")
            body, _, rest = line.partition("</span> · ")
            if body.endswith("(no text)") and not (rec.body or "").strip():
                body = rec.body or ""
            way = re.search(r"\((incoming|outgoing)\)", rest)
            if rec.kind == "contact":
                continue  # its words are read as a cited span
            self._message_shown(
                page,
                rec,
                rows,
                {
                    "local": html.unescape(lt.group(1)) if lt else None,
                    # the line gives the label's quote, which may be part of the message
                    # and a call's line is Mabillon's own, read as one
                    "body": rec.body
                    if _text(body).strip() in (rec.body or "")
                    else f"[call] {_text(body).strip().removeprefix('[call] ')}"
                    if rec.kind == "call"
                    else _text(body),
                    "who": _text(rest.split(" in <span", 1)[0]),
                    "way": way.group(1) if way else None,
                },
                rep,
            )

    # ---- 3e. app names: one table, one name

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
        # the viewer names a message's app in the card's heading ("WhatsApp thread ...")
        for c in self.cards(page, text, Report()):
            head = _V_APP.search(text, c.start, c.end)
            if head is not None:
                app = html.unescape(head.group(1))
                self.labels[(c.rec.locator.split("/", 1)[0], app)].append(page)
                self.app_cards.append((page, c.rec.source, c.rec.locator, app))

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
            elif (
                rec.body
                and rid.startswith("att:")
                and any(
                    # an attachment with no name of its own is shown by its file's name
                    rec.body == re.split(r"[\\/]", v)[-1]
                    for row in rows
                    for k, v in row.cells.items()
                    if "path" in k.casefold()
                )
            ):
                rep.counts["attachments named by their file"] += 1
            elif rid.startswith("msg:") and any(
                len(row.own) > 1 and not row.whole(rec.body or "") for row in rows
            ):
                rep.add(
                    WRONG_VALUE,
                    "records",
                    f"{rid} body {(rec.body or '')[:60]!r}",
                    "its record writes two texts that differ, and not all of them are kept",
                )
            elif rec.body and any(row.twice(rec.body, _TEXT_FIELDS, "\n‖\n") for row in rows):
                rep.counts["texts a record writes twice"] += 1
            elif rec.body and rec.body not in texts and self._joined(rec):
                rep.counts["texts joined from rows of one second"] += 1
            elif rec.body and rec.body not in texts:
                kind = WHITESPACE if any(rec.body == v.strip() for v in texts) else WRONG_VALUE
                rep.add(kind, "records", f"{rid} body {rec.body[:60]!r}", "not a cell of its row")
            if rec.stored_utc:
                t = parse_ts(rec.stored_utc)
                if t is None or t.replace(microsecond=0) not in times:
                    rep.add(
                        WRONG_TIME,
                        "records",
                        f"{rid} UTC {rec.stored_utc}",
                        "not a timestamp of its row",
                    )
            if rec.ts_raw:
                value = rec.ts_raw.split(" (")[0].strip()
                if not rec.stored_utc and any(
                    row.twice(rec.ts_raw, _WHEN_FIELDS, " | ") for row in rows
                ):
                    rep.counts["times a record writes twice"] += 1
                elif value not in texts:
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
            self._way(rec, rows, rep)
            self._roles(rec, rows, rep)
            for ident, name in rec.names.items():
                rep.counts["names beside a party"] += 1
                if not self._named_so(rec, ident, name):
                    rep.add(
                        WRONG_VALUE,
                        "records",
                        f"{rid} {ident} as {name!r}",
                        "no original row of the phone gives this account that name",
                    )
            cell_digits = [_digits(v) for v in texts]
            for p in rec.parties:
                d = _digits(p)
                if len(d) >= 7 and not any(d[-10:] in cd for cd in cell_digits):
                    if not any(p in v for v in texts):
                        rep.add(WRONG_VALUE, "records", f"{rid} party {p}", "not in its row")

    def _roles(self, rec: Rec, rows: list[Row], rep: Report) -> None:
        """Each stored time and party is the one the original names so: the time a message was
        sent and not the one it was read, a call's caller and not the person called."""
        if rec.kind not in ("message", "call"):
            return
        held = [r.said for r in rows if r.said is not None]
        when, (sender, *to) = parse_ts(rec.ts_utc), rec.parties or [""]
        loose = [set(original_fields.row_only(s, rec.kind, when, sender, to)) for s in held]
        unheld = set.intersection(*loose) if loose else {"every value"}
        if unheld:
            at = (rec.source, re.split(r"[/\[]", rec.locator, maxsplit=1)[0])
            rep.row_only[at].update({"records", *unheld})
        if not held:
            rep.counts["records whose fields have no known names"] += 1
            return
        rep.counts["records held to their named fields"] += 1
        of = [
            {*original_fields.wrong(s, rec.kind, when, sender, to, rec.direction, parse_ts)}
            for s in held
        ]
        # a message with attachments is a row for each: right by one of them is right
        for what, shown, why in sorted(set.intersection(*of)):
            kind = WRONG_TIME if what == "time" else WRONG_VALUE
            rep.add(kind, "records", f"{rec.id} {what} {shown}", why)
        if rec.thread:
            title = self.titles.get(rec.thread)
            by = [{*original_fields.wrong_conversation(s, rec.thread, title)} for s in held]
            for shown, why in sorted(set.intersection(*by)):
                rep.add(WRONG_VALUE, "records", f"{rec.id} {shown}", why)

    def originals(self, rep: Report) -> None:
        """What the case says of each file, of its phone and of the document's pages, held to
        the files themselves; and each verdict, to the reasons stored with it."""
        if not self.word_for_word:  # a unit test's database holds no import and no audit
            return
        case_db, packages, document = self.given
        c = sqlite3.connect(f"file:{case_db}?mode=ro", uri=True)
        try:
            found = [
                x
                for sid, p in packages.items()
                for x in original_fields.wrong_file(c, sid, p, self.pk[sid].head)
            ]
            rep.counts["files held to what they say of themselves"] += len(packages)
            if document is not None:
                found += original_fields.wrong_pages(c, document)
            found += original_fields.wrong_verdicts(c)
            found += original_fields.wrong_not_sent(c, not_sent(c), self.rows_of)
        finally:
            c.close()
        for shown, why in found:
            rep.add(WRONG_VALUE, "case", shown, why)

    def _way(self, rec: Rec, rows: list[Row], rep: Report) -> None:
        """A stored direction is the one the record's own row states, when it states one."""
        if rec.kind not in ("message", "call"):
            return
        said = {d for d in (_direction(r) for r in rows) if d is not None}
        if len(said) != 1:
            rep.counts["directions the source does not state"] += 1
        elif rec.direction == "unknown" and rec.parties[0] in ("", "System Message"):
            # who sent it is stored as unknown too: the file contradicts itself (a sender marked
            # as the phone's owner on a record it calls incoming), or it is an app's own notice
            rep.counts["directions stored unknown where a row states one"] += 1
        elif rec.direction == "unknown":
            rep.add(
                WRONG_VALUE,
                "records",
                f"{rec.id} stored with no direction",
                f"its original row says {said.pop()}",
            )
        elif said != {"incoming" if rec.direction == "missed" else rec.direction}:
            rep.add(
                WRONG_VALUE,
                "records",
                f"{rec.id} stored {rec.direction}",
                f"its original row says {said.pop()}",
            )
        else:
            rep.counts["directions checked"] += 1

    def _joined(self, rec: Rec) -> bool:
        """A text whose lines are each a whole cell of the phone's rows at that second: LEAPP
        writes a message's parts as rows of their own."""
        t = parse_ts(rec.ts_utc)
        near = [r for sid, r in self.at_time.get(t, ()) if sid == rec.source] if t else []
        held = {v for r in near for v in r.texts()}
        lines = (rec.body or "").split("\n")
        return len(lines) > 1 and all(x in held for x in lines)

    def accounts(self, rep: Report) -> None:
        """Every account of the case against the row it was read from, which holds its identifier
        (a phone number by its last ten digits) and its name."""
        for rid, ident, name, rows in self.account_rows:
            rep.counts["accounts held against their row"] += 1
            texts = [v for row in rows for v in row.texts()]
            low, d = ident.casefold(), _digits(ident)[-10:]
            if not any(low in v.casefold() or (len(d) == 10 and d in _digits(v)) for v in texts):
                rep.add(WRONG_VALUE, "accounts", f"{rid} {ident!r}", "not in a cell of its row")
            if name and not any(name in v for v in texts):
                rep.add(WRONG_VALUE, "accounts", f"{rid} name {name!r}", "not in a cell of its row")

    def _named_so(self, rec: Rec, ident: str, name: str) -> bool:
        """Whether some original row of the phone holds an identifier and a name together."""
        key = (rec.source, ident)
        if key not in self._beside:
            low, d = ident.casefold(), _digits(ident)[-10:]
            self._beside[key] = {
                v
                for sid, row in self.all
                if sid == rec.source
                for t in [row.texts()]
                if any(low in v.casefold() or (len(d) == 10 and d in _digits(v)) for v in t)
                for v in t
            }
        return any(name in v for v in self._beside[key])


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


# cells that say 1 when the phone's own user sent the row
_OWN_FLAGS = frozenset({"from_me", "is_from_me", "fromme", "viewer_id_equals_sender_pk"})
_DIRECTION_CELLS = frozenset({"type", "message_type", "status", "state", "folder"})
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
        name = k.split("#", 1)[0].lower()
        if name in _OWN_FLAGS and low in ("0", "1"):
            seen.add("outgoing" if low == "1" else "incoming")
        elif "direction" in name or name in _DIRECTION_CELLS:
            # ALEAPP writes a call's direction with an icon after it ("Outgoing <i ...></i>")
            low = low.split(" <i ", 1)[0]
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


def run(
    tracer: Tracer, pages: list[Path], cited: set[str], marks: ListedNames | None = None
) -> Report:
    rep = Report()
    for p in pages:
        text = page_text(p, marks)
        if not text.strip():
            rep.add(MISSING_TEXT, p.name, "nothing", "a page that holds no text")
        tracer.check_page(p.name, text, rep)
        tracer.app_labels(p.name, text)
    if tracer.reader is not None and (tracer.reader.counted or tracer.reader.by_log):
        rep.log_only |= tracer.reader.by_log
        rep.refused |= tracer.reader.refused
        rep.counts["searches counted again from the case"] = len(tracer.reader.counted)
        rep.counts["searches held to the audit log only"] = len(tracer.reader.by_log)
        rep.counts["search answers a later version refuses"] = len(tracer.reader.refused)
    tracer.app_report(rep)
    tracer.fields(cited, rep)
    tracer.accounts(rep)
    tracer.originals(rep)
    return rep


def floor(tracer: Tracer, pages: dict[str, str], rep: Report) -> None:
    """The pages a full trace must be given: every claim's own page, every evidence item's own
    page, the report and the Timeline, which show the same records. A run on some of the pages
    would otherwise read as a run on all."""
    rep.counts["claim pages expected"] = len(tracer.claim_texts)
    for c in sorted(tracer.claim_texts):
        if f"claim_{c}.html" not in pages:
            rep.add(UNTRACED, "pages", f"claim_{c}.html", "a claim whose page was not given")
    own = {
        unquote(html.unescape(m[1]))
        for n, t in pages.items()
        if n.startswith("evidence_") and (m := _ITEM_RE.search(t))
    }
    if tracer.reader is not None:
        # since #377 an untested claim's page lists the claim's own words (read_claim_words.py)
        bare_claims = [c.id for c in tracer.reader.words.claims.values() if ClaimStates.untested(c)]
        shown = [i for i in bare_claims if _WORDS_BLOCK in pages.get(f"claim_{i}.html", "")]
        rep.counts["untested claims whose words are listed"] = len(shown)
        for i in sorted(set(bare_claims) - set(shown)) if shown else []:
            rep.add(MISSING_TEXT, f"claim_{i}.html", "nothing", "the lists of the claim's words")
    items = {e for by in tracer.items.values() for e in by}
    rep.counts["evidence pages expected"] = len(items)
    for e in sorted(items - own):
        rep.add(UNTRACED, "pages", e, "an evidence item whose own page was not given")
    for n in (f"{s}.html" for s in SCREENS):
        if n not in pages:
            rep.add(UNTRACED, "pages", n, "a page that was not given")
    listed = [
        {html.unescape(m["id"]) for k in (2, 3) for m in _MENTIONS[k].finditer(pages.get(n, ""))}
        for n in ("report.html", "timeline.html")
    ]
    rep.counts["records on the Timeline"] = len(listed[1])
    for rid in sorted(listed[0] ^ listed[1]):
        where = "the report" if rid in listed[0] else "the screen"
        rep.add(UNTRACED, "timeline.html", rid, f"on the Timeline of {where} only")
    dated = {r.id for r in tracer.recs.values() if r.ts_utc}
    if not listed[1] and any(e.split("|")[1] in dated for e in items):
        rep.add(UNTRACED, "timeline.html", "no record", "a Timeline that shows none was read")


def statements(case_db: Path, rep: Report, zones: PhoneZones | None = None) -> None:
    """What each check says of its records, read against them (check_statements.py). Its words
    are on the claim's page and the report as stored: claim_page proves that."""
    s = Statements(case_db, zones)
    try:
        s.run()
    finally:
        s.close()
    for k, n in s.read.items():
        rep.counts[f"check sentences read: {k}"] = n
    for where, what in s.bad:
        rep.add(FALSE_SENTENCE, "checks", where, what)


class PageCounts:
    """Every count a page states, counted again from the case (check_counts.py, check_totals.py),
    but for the pages of WHOLE: their reader writes each count itself (read_words.py). So it does
    a claim page's line on what the document quotes (CaseQuotes.noted), which is not read here."""

    def __init__(
        self, case_db: Path, zones: dict[str, str], exact: dict[str, str] | None = None
    ) -> None:
        self.exact = exact or {}
        self.counts = Counts(case_db, zones)
        self.totals = Totals(self.counts, HELD_WORDS)

    def close(self) -> None:
        self.counts.close()

    def check(self, name: str, text: str, rep: Report) -> None:
        if kind_of(name) in WHOLE:
            return
        with stopping(rep, name, "counts"):
            self._check(name, text, rep)

    def _check(self, name: str, text: str, rep: Report) -> None:
        k, text = self.counts, without_search(without_exhibits(text))
        k.bad.clear()
        k.read.clear()
        k.selection(name, text)
        k.timeline(name, text)
        k.gaps(name, text)
        self.totals.exact = self.exact.get(name, "")
        self.totals.page(name, text)
        for kind, n in k.read.items():
            rep.counts[f"counts read: {kind}"] += n
        for where, line, why in k.bad:
            rep.add(FALSE_COUNT if ": says " in why else UNREAD_COUNT, where, line, why)


def page_counts(
    case_db: Path,
    zones: dict[str, str],
    pages: dict[str, str],
    rep: Report,
    exact: dict[str, str] | None = None,
) -> None:
    c = PageCounts(case_db, zones, exact)
    try:
        for name, text in pages.items():
            c.check(name, text, rep)
    finally:
        c.close()


def row_only_lines(rep: Report) -> list[str]:
    """The tables whose values were held to their row only, for a reader of the result: a wrong
    one of these that stands elsewhere in its row would not be seen."""
    return [
        f"{source} {table}: {n['records']} records ("
        + ", ".join(f"{k} of {v}" for k, v in sorted(n.items()) if k != "records")
        + ")"
        for (source, table), n in sorted(rep.row_only.items())
    ]


def write(rep: Report, out: Path) -> None:
    out.mkdir(parents=True, exist_ok=True)
    (out / "trace.json").write_text(
        json.dumps(
            {
                "version": VERSION,
                "counts": dict(rep.counts),
                "held to its row only": row_only_lines(rep),
                "searches held to the log only": sorted(rep.log_only),
                "search answers a later version refuses": sorted(rep.refused),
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
    lines += ["", "## Held to its row only", ""]
    lines += [f"- {x}" for x in row_only_lines(rep)] or ["- nothing"]
    if rep.log_only:
        lines += ["", "## Searches held to the audit log only", ""]
        lines += [f"- {x}" for x in sorted(rep.log_only)]
    if rep.refused:
        lines += ["", "## Search answers a later version refuses, for a reason no record says", ""]
        lines += [f"- {x}" for x in sorted(rep.refused)]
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
        marks = ListedNames(a.case)
        rep = run(tracer, a.pages, set(tracer.recs), marks)
        rep.counts["names read for their labels"] = marks.count
        pages = {p.name: page_text(p, marks) for p in a.pages}
        floor(tracer, pages, rep)
    with stopping(rep, "checks", "statements"):
        statements(a.case, rep, tracer.reader.zones if tracer.reader is not None else None)
    with stopping(rep, "pages", "page_counts"):
        page_counts(a.case, _pairs(a.zone, "zone"), pages, rep, tracer.exact)
    write(rep, a.out)
    print(f"{sum(1 for f in rep.findings if f.kind in MISMATCH)} mismatches; see {a.out}/trace.md")
    for x in row_only_lines(rep):
        print(f"held to its row only: {x}")
    for x in sorted(rep.log_only):
        print(f"search held to the audit log only: {x}")
    for x in sorted(rep.refused):
        print(f"search answer a later version refuses, for a reason no record says: {x}")
    return 0 if rep.ok() else 1


if __name__ == "__main__":
    sys.exit(main())
