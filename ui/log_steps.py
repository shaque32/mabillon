"""The audit log as steps, for the page that shows it (ui/log_page.py): its entries read once,
the things they hold by id given their names, the entries of one step put together, and a search
over them.

Putting entries together is for reading only. Nothing is stored; every entry is in exactly one
step, in the log's own order, and keeps its number, its words and what it holds.
"""

from __future__ import annotations

import html
import json
import re
import sqlite3
from bisect import bisect_right
from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import NamedTuple, Self

from core import pipeline
from core.audit import challenge, testability
from core.audit._local_model import RECEIVED_ACTION, SENT_ACTION
from core.casework import remove
from core.claims.propose import PROPOSE_ACTION
from core.enrich.local_time import parse_utc
from core.enrich.records import KIND_BY_PREFIX
from core.llm.cloud import is_cloud_sha
from core.report.fmt import e, q, value
from core.report.names import Names
from core.review.activity import IDLE, VIEW
from core.review.redecide import CARRY_ACTION
from core.review.status import claim_name
from ui import log_words as W
from ui.pages import link
from ui.records import UNREAD

CLOUD = (SENT_ACTION, RECEIVED_ACTION)
DECIDE = "evidence.decide"
STATUS = "claim.status"
FILE = ("import", "import.format", "import.rows", "case.import")
CLAIM = ("claim.add", "claim.move", STATUS)
# the steps a person repeats one after another: they join when the same person took them
REPEATED = ("claim.add", "claim.move", "stipulation.confirm", VIEW)
NO_PART = "a part no longer in this case"
_ROW = re.compile(r"(?P<sheet>.+)!(?P<row>\d+)(?:[#:]\d+)?")


class Entry(NamedTuple):
    """One entry of the log, without its hashes. A request to the cloud model, or its answer,
    is read without its data: a case holds thousands, each with a page of text, and only the
    few that are printed are read whole (whole())."""

    seq: int
    at: str
    actor: str
    action: str
    raw: str
    p: dict

    @property
    def view(self) -> bool:
        return self.action == VIEW


def moment(at_utc: str) -> datetime | None:
    """A stored time on this computer's clock; None for text that is no time."""
    try:
        at = parse_utc(at_utc)
    except UNREAD:
        return None
    return at.astimezone() if at is not None else None


def read(raw: str) -> object:
    """An entry's data, from the text the log stores; None for text that is no JSON."""
    try:
        return json.loads(raw)
    except ValueError:
        return None


def _object(raw: str) -> dict:
    p = read(raw)
    return p if isinstance(p, dict) else {}


def entries(conn: sqlite3.Connection) -> list[Entry]:
    """Every entry of the log, oldest first."""
    rows = conn.execute(
        "SELECT seq, at_utc, actor, action,"
        " CASE WHEN action IN (?, ?) THEN '' ELSE payload_json END FROM audit_log ORDER BY seq",
        CLOUD,
    )
    return [Entry(*r, _object(r[4]) if r[4] else {}) for r in rows]


class Stored(NamedTuple):
    """What an entry holds beside its action, actor and time, as the log stores it."""

    raw: str
    before: str  # the hash of the entry before it; "" for the first
    hash: str


def whole(conn: sqlite3.Connection, seqs: Sequence[int]) -> dict[int, Stored]:
    """The stored entries a page prints, by number."""
    out = {}
    for i in range(0, len(seqs), 500):
        some = seqs[i : i + 500]
        marks = ",".join("?" * len(some))
        for seq, *rest in conn.execute(
            "SELECT seq, payload_json, prev_hash, hash FROM audit_log"  # noqa: S608
            f" WHERE seq IN ({marks})",
            some,
        ):
            out[seq] = Stored(*rest)
    return out


# ---------------------------------------------------------------- the jobs the log names


@dataclass
class Job:
    """An audit, or one reading of the document for claims, as the case's tables have it."""

    started: str = ""
    ended: str = ""
    status: str = ""  # an audit's: running, completed, failed or stopped
    # each model it used, once: its name, and "cloud", "local" or "stand-in"
    models: list[tuple[str, str]] = field(default_factory=list)


def jobs(conn: sqlite3.Connection) -> dict[str, Job]:
    """By the id the log's entries carry: a run's, or the model run's of a claim proposal."""
    out: dict[str, Job] = defaultdict(Job)
    for rid, started, ended, status in conn.execute(
        "SELECT id, started_at_utc, finished_at_utc, status FROM pipeline_runs"
    ):
        out[rid] = Job(started, ended or "", status)
    for mid, run, name, sha, params, started in conn.execute(
        "SELECT id, pipeline_run_id, model_name, model_sha256, params_json, started_at_utc"
        " FROM model_runs ORDER BY id"
    ):
        settings = _object(params or "")
        where = "stand-in" if settings.get("stand_in") else "local"
        if is_cloud_sha(sha):
            name, where = str(settings.get("api_model") or name), "cloud"
        job = out[run or mid]
        job.started = job.started or started
        if (name, where) not in job.models:
            job.models.append((name, where))
    return dict(out)


# ---------------------------------------------------------------- names


class CaseNames(W.Ids):
    """What the case calls the things its log holds by id. A thing since taken out of the case
    keeps the name the log itself gives it."""

    seq = 0  # the entry a sentence is about (of())
    reading = False  # it is one an import writes before the entry that names the file

    def __init__(self, conn: sqlite3.Connection, log: Iterable[Entry]) -> None:
        self._conn = conn
        self._names = Names(conn)
        self._claims = {
            cid: (paragraph, text)
            for cid, paragraph, text in conn.execute("SELECT id, paragraph_id, text FROM claims")
        }
        self._called: dict[str, str] = {}  # claim id -> its name, once asked for
        self._items: dict[str, tuple[str, str, str, str]] = {}  # evidence id -> _load()
        self._parts: dict[str, str] = {}
        self._files: dict[str, list[tuple[int, str]]] = defaultdict(list)
        self._said: dict[str, list[tuple[int, str]]] = defaultdict(list)  # stipulations
        self._exhibits: dict[str, str] = {}
        self._persons: dict[str, str] = {}
        self._flags: dict[str, str] = {}
        self._texts: dict[str, str] = {}  # a claim's words as it was added
        for x in log:
            p = x.p
            if x.action == "case.import":
                self._files[str(p.get("source_id"))].append((x.seq, str(p.get("original_name"))))
            elif x.action == "exhibit_add":
                self._exhibits[str(p.get("exhibit_id"))] = str(p.get("label"))
            elif x.action == "person.add":
                self._persons[str(p.get("person_id"))] = str(p.get("name"))
            elif x.action == "stipulation.confirm":
                self._said[str(p.get("stipulation_id"))].append((x.seq, str(p.get("statement"))))
            elif x.action == "flag.add":
                self._flags[str(p.get("flag_id"))] = str(p.get("claim_id"))
            elif x.action == "claim.add":
                self._texts[str(p.get("claim_id"))] = str(p.get("text"))

    def of(self, x: Entry, under: bool = False) -> Self:
        """These names, for one entry. under: it stands under its claim's name."""
        one = self.told(x.at, under)
        one.seq, one.reading = x.seq, x.action in FILE[:3]
        return one

    # ------------------------------------------------ claims

    def called(self, claim_id: str) -> str:
        """The claim's name as plain text: "C16", "¶6.2"; "" for one named only by an id the
        reader has never seen, whose paragraph is no longer in the case."""
        if claim_id not in self._called:
            held = self._claims.get(claim_id)
            name = claim_name(self._conn, claim_id, held[0]) if held else claim_id
            self._called[claim_id] = "" if name.startswith("claim:para:") else name
        return self._called[claim_id]

    def claim(self, claim_id: str) -> str:
        name = self.called(claim_id)
        if claim_id not in self._claims:
            gone = "no longer in this case"
            return f"{q(name)} ({gone})" if name else f"a claim {gone}"
        return f"<a href='{e(link('/claim', id=claim_id))}'>{value(name or 'a claim')}</a>"

    def words(self, claim_id: str) -> str:
        """The claim's words, as plain text; "" when neither the case nor the log has them."""
        held = self._claims.get(claim_id)
        return held[1] if held else self._texts.get(claim_id, "")

    def typed_claim(self, typed: str) -> str:
        """The id of the claim a search names ("C16", "claim c16", "¶6.2", "6.2"); "" when it
        names none."""

        def plain(x: str) -> str:
            return re.sub(r"[\s¶]", "", x.casefold())

        wanted = plain(re.sub(r"^\s*claim\s+", "", typed, flags=re.IGNORECASE))
        if not wanted:
            return ""
        for cid in (*self._claims, *self._texts):
            if wanted in (plain(cid), plain(self.called(cid))):
                return cid
        return ""

    # ------------------------------------------------ files and records

    def file(self, source_id: str) -> str:
        named = self._files.get(source_id)
        if not named:
            row = self._conn.execute(
                "SELECT file_name FROM sources WHERE id = ?", (source_id,)
            ).fetchone()
            return q(row[0] if row else source_id)
        # A file taken out frees its id for a later one. What an import reads comes just before
        # the entry that names the file; anything else speaks of the last one named.
        i = bisect_right([seq for seq, _ in named], self.seq) - 1
        if self.reading or i < 0:
            i = min(i + 1, len(named) - 1)
        return q(named[i][1])

    def _load(self, evidence_ids: Iterable[str]) -> None:
        """Read the evidence items a page names at once: the record, its file, its place there,
        and the part of the claim it was judged for."""
        wanted = [i for i in dict.fromkeys(evidence_ids) if i not in self._items]
        for i in range(0, len(wanted), 500):
            some = wanted[i : i + 500]
            marks = ",".join("?" * len(some))
            for eid, *rest in self._conn.execute(
                "SELECT e.id, e.record_id, e.source_id, e.locator, a.text"  # noqa: S608
                " FROM evidence_items e JOIN assumptions a ON a.id = e.assumption_id"
                f" WHERE e.id IN ({marks})",
                some,
            ):
                self._items[eid] = tuple(rest)  # type: ignore[assignment]

    def decided(self, log: Iterable[Entry]) -> None:
        """Read what these decisions were about, once for the page."""
        self._load(str(x.p.get("evidence_id")) for x in log if x.action == DECIDE)

    def judged(self, evidence_id: str) -> tuple[str, str]:
        """A decision's record, and the part of the claim it was judged for."""
        self._load((evidence_id,))
        held = self._items.get(evidence_id)
        if held is None:  # taken out with its file or its claim: the id still names the record
            _, _, record_id = evidence_id.rpartition("|")[0].rpartition("|")
            return self.record(record_id), NO_PART
        record, source, locator, part = held
        if part not in self._parts:
            self._parts[part] = self._names.html(part)
        return self._recorded(record, source, locator), self._parts[part]

    def record(self, record_id: str) -> str:
        kind, _, rest = record_id.partition(":")
        source, _, locator = rest.partition(":")
        return self._recorded(record_id, source, locator) if kind and locator else "a record"

    def _recorded(self, record_id: str, source: str, locator: str) -> str:
        kind = KIND_BY_PREFIX.get(record_id.partition(":")[0], "record")
        return f"{e(kind.capitalize())}, {self.file(source)}, {_where(locator)}"

    def place(self, record_id: str) -> str:
        source, _, locator = record_id.partition(":")[2].partition(":")
        return f"{self.file(source)}, {_where(locator)}" if locator else "a record"

    # ------------------------------------------------ people, exhibits and flags

    def exhibit(self, exhibit_id: str) -> str:
        label = self._exhibits.get(exhibit_id)
        return q(label) if label else ""

    def pair(self, link_id: str) -> tuple[str, str] | None:
        # link:<account id>|<person id>; an account's id may itself hold a bar
        account, _, person = link_id.removeprefix("link:").rpartition("|")
        if not account:
            return None
        named = self._names.name(person)
        named = self._persons.get(person, "") if named == person else named
        return q(self._names.name(account)), q(named) if named else "a person since removed"

    def stipulation(self, stipulation_id: str) -> str:
        # the words in force when it was withdrawn: the last ones confirmed before
        words = [said for seq, said in self._said.get(stipulation_id, ()) if seq <= self.seq]
        return q(W.without_id(words[-1])) if words else ""

    def flagged(self, flag_id: str) -> str:
        claim = self.flagged_claim(flag_id)
        return self.claim(claim) if claim else ""

    def flagged_claim(self, flag_id: str) -> str:
        return self._flags.get(flag_id, "")

    def clock(self, at_utc: str) -> str:
        at, here = moment(at_utc), moment(self.at)
        if at is None:
            return e(at_utc)
        same = here is None or at.date() == here.date()
        return e(clock(at) if same else f"{day(at)}, {clock(at)}")


def _where(locator: str) -> str:
    """A record's place in its file: "Chats row 948", or as the importer wrote it."""
    m = _ROW.fullmatch(locator)
    return f"{q(m['sheet'])} row {m['row']}" if m else f"at <span class='mono'>{q(locator)}</span>"


def clock(at: datetime) -> str:
    """ "7:00:52 PM"."""
    return f"{at.hour % 12 or 12}:{at:%M:%S} {'AM' if at.hour < 12 else 'PM'}"


def day(at: datetime) -> str:
    """ "Dec 24"."""
    return f"{W.records.MONTHS[at.month - 1]} {at.day}"


# ---------------------------------------------------------------- steps


@dataclass
class Step:
    """Entries that are one step, oldest first. kind: what they are ("audit", "file", ...), or
    "one" for an entry that stands by itself."""

    kind: str
    entries: list[Entry]
    of: str = ""  # the run, the file or the exhibit they share
    key: tuple[str, ...] = ()

    @property
    def last(self) -> int:
        return self.entries[-1].seq


ONE = ("one",)


def _key(x: Entry) -> tuple[str, ...]:
    """What the entries of one step share, after the step's kind; ONE for an entry that is a step
    of its own."""

    def text(name: str) -> str:
        return str(x.p.get(name) or "")

    a, claim = x.action, W.claim_of(x.p)
    if not x.p or (a in CLAIM and not claim):  # it says too little to be told with others
        return ONE
    if a in (pipeline.CLAIM_ACTION, challenge.QUERY_ACTION, testability.REPAIR_ACTION):
        return "audit", text("run_id")
    if a == pipeline.RUN_ACTION:
        return "rerun" if text("mode") == "rules_only" else "audit", text("run_id")
    if a == pipeline.HALT_ACTION:
        if text("error") == W.FOUND_RUNNING:
            return ONE
        return "audit" if "stopped" in x.p else "rerun", text("run_id")
    if a == CARRY_ACTION:
        return "rerun", text("verdict_id").rpartition("@")[2]
    if a == PROPOSE_ACTION:
        return "proposed", text("model_run_id")
    refused = a == remove.ACTION and text("reason").startswith(W.REFUSED_IMPORT)
    if a in FILE or refused:
        return "file", text("source_id")
    if a in ("exhibit_add", "exhibit_match"):
        return "exhibit", text("exhibit_id")
    if a in REPEATED:
        return a, x.actor
    if a == STATUS and x.p.get("text") is None:
        return a, x.actor, text("was"), text("status")
    if a == DECIDE:
        return a, x.actor, claim, text("status"), text("reason")
    return ONE


# a step whose entries may have others between them, and the entry that ends it
APART = {
    "audit": (),
    "proposed": (),
    "rerun": (pipeline.RUN_ACTION, pipeline.HALT_ACTION),
    "file": ("case.import", remove.ACTION),
    "exhibit": ("exhibit_match",),
}


def _goes_on(step: Step, x: Entry) -> bool:
    """Whether an entry with the step's key is part of it, or starts another. An import that
    stopped with Mabillon never wrote its last entry, and its file's id may be used again; an
    exhibit's first search is written with the exhibit."""
    if step.kind == "file":
        return all(y.action != x.action for y in step.entries)
    return step.kind != "exhibit" or x.seq == step.last + 1


def _near(a: Entry, b: Entry) -> bool:
    """Two entries of a person's that one sitting could hold: the same day, half an hour apart
    at most."""
    before, after = moment(a.at), moment(b.at)
    if before is None or after is None:
        return False
    return before.date() == after.date() and abs(after - before) <= IDLE


def steps(log: Iterable[Entry], known: dict[str, Job], apart: bool = False) -> list[Step]:
    """The log's entries as steps, newest first. An audit's entries belong together whatever
    else was done while it ran; a person's only when nothing else stands between them. apart:
    every entry by itself but a claim's decisions, for the few a search finds."""
    out: list[Step] = []
    held: dict[tuple[str, ...], Step] = {}  # steps that may still get an entry (APART)
    newest: Step | None = None  # the last step of a person's, which the next entry may join
    waiting: list[Entry] = []  # cloud requests, until the job they were for writes its entry

    def new(key: tuple[str, ...], x: Entry | None = None) -> Step:
        of = key[1] if key[0] in APART else ""
        step = Step(key[0], [x] if x else [], of, key)
        out.append(step)
        return step

    def requests(started: str) -> list[Entry]:
        """The waiting requests a job made. Any from before it started stand by themselves."""
        nonlocal waiting
        start = moment(started)
        n = 0
        while start and n < len(waiting) and (moment(waiting[n].at) or start) < start:
            n += 1
        if n:
            out.append(Step("cloud", waiting[:n]))
        mine, waiting = waiting[n:], []
        return mine

    def unfinished(run: str) -> None:
        """Put the requests an audit made after the last claim it finished with that audit."""
        if waiting and (mine := requests(known[run].started if run in known else "")):
            audit = ("audit", run)
            (held.get(audit) or new(audit)).entries.extend(mine)

    for x in log:
        if x.action in CLOUD and not apart:
            waiting.append(x)
            continue
        key = _key(x)
        if apart and key[0] != DECIDE:
            new(ONE, x)
            newest = None
            continue
        if key[0] in APART:
            step = held.get(key)
            if step is not None and not _goes_on(step, x):
                step = None
            if step is None and x.action == "exhibit_match":  # looked for again, after a new file
                key = ("matched",)
                if newest is not None and newest.key == key and newest.last == x.seq - 1:
                    newest.entries.append(x)
                else:
                    newest = new(key, x)
                continue
            if step is None:
                step = held[key] = new(key)
            if key[0] in ("audit", "proposed"):
                step.entries += requests(known[key[1]].started if key[1] in known else "")
            step.entries.append(x)
            if x.action in APART[key[0]]:
                del held[key]
            if key[0] != "audit" or x.action in (pipeline.RUN_ACTION, pipeline.HALT_ACTION):
                newest = None  # what a person did before the verdicts changed is not one step
            continue
        if x.p.get("error") == W.FOUND_RUNNING:
            unfinished(str(x.p.get("run_id")))
        if key != ONE and newest is not None and newest.key == key and _near(newest.entries[-1], x):
            newest.entries.append(x)
        else:
            newest = new(key, x)
    if running := next((rid for rid, job in known.items() if job.status == "running"), ""):
        unfinished(running)
    if waiting:  # no job wrote an entry after them: it stopped with Mabillon, or still works
        out.append(Step("cloud", waiting))
    out.sort(key=lambda s: -s.last)
    return out


# ---------------------------------------------------------------- finding


@dataclass
class Found:
    """What a search found and how it was read. kind: "claim", "entry", "range", "hash" (an
    entry's own), "held" (a hash an entry's data holds) or "words"."""

    kind: str
    hits: list[Entry]
    claim: str = ""  # the claim's id
    cloud: int = 0  # requests and answers that hold the words, counted and not listed


_NUMBER = re.compile(r"(?:entry|step)?\s*#?\s*(\d{1,9})", re.IGNORECASE | re.ASCII)
_RANGE = re.compile(
    r"(?:entries|entry|steps)?\s*#?\s*(\d{1,9})\s*(?:-|\N{EN DASH}|to|and)\s*#?\s*(\d{1,9})",
    re.IGNORECASE | re.ASCII,
)
_HASH = re.compile(r"[0-9a-f]{64}", re.IGNORECASE)
_QUOTES = "\"'“”‘’"


def find(conn: sqlite3.Connection, log: list[Entry], names: CaseNames, typed: str) -> Found:
    """What a person typed in the find box, read as a hash, a claim, an entry's number, a range
    of them, or else as words: every one has to be in what an entry says or holds."""
    pasted = re.sub(r"\s", "", typed)
    if _HASH.fullmatch(pasted):
        return _find_hash(conn, log, pasted.lower())
    claim = names.typed_claim(typed)
    if claim:
        return Found("claim", [x for x in log if _about(x, claim, names)], claim)
    m = _NUMBER.fullmatch(typed.strip())
    if m and log and int(m[1]) <= log[-1].seq:
        return Found("entry", [x for x in log if x.seq == int(m[1])])
    m = _RANGE.fullmatch(typed.strip())
    if m:
        low, high = sorted((int(m[1]), int(m[2])))
        return Found("range", [x for x in log if low <= x.seq <= high])
    return _find_words(conn, log, names, typed.strip(_QUOTES + " ").casefold().split())


def _find_hash(conn: sqlite3.Connection, log: list[Entry], sha: str) -> Found:
    own = {seq for (seq,) in conn.execute("SELECT seq FROM audit_log WHERE hash = ?", (sha,))}
    if own:
        return Found("hash", [x for x in log if x.seq in own])
    held = {
        seq
        for (seq,) in conn.execute(
            "SELECT seq FROM audit_log WHERE instr(payload_json, ?) > 0", (sha,)
        )
    }
    return Found("held", [x for x in log if x.seq in held])


def _about(x: Entry, claim: str, names: CaseNames) -> bool:
    """Whether an entry is about a claim: it names it, or it proposed it, left it out of a
    re-run, took it out with its document or withdrew a flag on it."""
    p = x.p
    if W.claim_of(p) == claim:
        return True
    if x.action == "flag.withdraw":
        return names.flagged_claim(str(p.get("flag_id"))) == claim
    listed = {
        PROPOSE_ACTION: "claims",
        remove.ACTION: "claims_removed",
        pipeline.RUN_ACTION: "skipped",
        VIEW: "query",
    }.get(x.action)
    held = p.get(listed) if listed else None
    if x.action == VIEW:
        return isinstance(held, dict) and held.get("claim") == claim
    return isinstance(held, list | dict) and claim in held


def text(markup: str) -> str:
    """HTML as it reads."""
    return html.unescape(re.sub(r"<[^>]+>", "", markup))


def _find_words(
    conn: sqlite3.Connection, log: list[Entry], names: CaseNames, words: list[str]
) -> Found:
    if not words:
        return Found("words", [])
    names.decided(log)
    hits = [
        x
        for x in log
        if x.action not in CLOUD
        # the data alone settles most, before the sentence is made
        and (_all_in(words, x.raw) or _all_in(words, "\n".join((x.raw, *_read(x, names)))))
    ]
    # The requests to the cloud model hold much of the case's text, so a name is in thousands
    # of them. They are listed when the search asks for them by name, else counted.
    cloud = {x.seq: x for x in log if x.action in CLOUD}
    if cloud:
        rows = conn.execute("SELECT seq, payload_json FROM audit_log WHERE action IN (?, ?)", CLOUD)
        held = {seq for seq, raw in rows if _all_in(words, f"{cloud[seq].action}\n{raw}")}
        if any(w in CLOUD for w in words):
            return Found("words", sorted((*hits, *(cloud[seq] for seq in held))))
        return Found("words", hits, cloud=len(held))
    return Found("words", hits)


def _all_in(words: list[str], within: str) -> bool:
    within = within.casefold()
    return all(w in within for w in words)


def _read(x: Entry, names: CaseNames) -> list[str]:
    """What an entry's row says beside its data: its action, who, the sentence, and a decision's
    record and part."""
    said = W.tell(x.action, x.p, names.of(x))
    lines = [x.action, *W.actor(x.actor)]
    if said is not None:
        lines += (said.head, *said.beside, *said.more)
    if x.action == DECIDE:
        lines += names.judged(str(x.p.get("evidence_id")))
    return [text(line) for line in lines]
