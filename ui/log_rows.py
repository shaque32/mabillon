"""A step of the audit log as one row of its page (ui/log_page.py): when, who, what was done and
why, and the numbers of its entries, which open to each entry as the log stores it.

A step's sentence is made from its entries, and every entry is still told in the row, on a line
of its own or by its number with the way to it.
"""

from __future__ import annotations

import sqlite3
from bisect import bisect_left, bisect_right
from collections.abc import Callable
from datetime import UTC, datetime
from itertools import groupby, pairwise
from typing import NamedTuple

from core import pipeline
from core.audit import challenge, claim_search
from core.audit.testability import ACCEPT_ACTION
from core.casework import remove
from core.claims.propose import PROPOSE_ACTION
from core.report.fmt import e, q, said, value
from core.review import reworded
from core.review.activity import VIEW
from core.review.redecide import CARRY_ACTION
from ui import log_steps as L
from ui import log_words as W
from ui import parts as k
from ui.log_steps import Entry, Step
from ui.pages import link

ROOM = 200  # the entries of one step a page prints before the rest of them is a link
LONG = 1500  # characters of data before they get a frame that scrolls
LINKED = 12  # claims in a sentence that are each a link; more are told by their runs
JOBS = ("audit", "proposed", "search", "cloud")  # the entries of others stand between a job's own


def printed(s: Step) -> list[Entry]:
    """The entries of a step a page prints when it is not asked for all: not the requests to the
    cloud model a job made, which it counts by their numbers, and not more than ROOM."""
    if s.kind == "one":
        return s.entries
    return [x for x in s.entries if x.action not in L.CLOUD][:ROOM]


def numbers(first: int, last: int) -> str:
    """ "Entry 159", "Entries 134 to 136"."""
    if first == last:
        return f"Entry {first}"
    return f"Entries {first} {'and' if last == first + 1 else 'to'} {last}"


# ---------------------------------------------------------------- words for a row


def _quiet(*lines: str) -> str:
    return "".join(f"<p class='lg-why'>{x}</p>" for x in lines if x)


def _why(reason: str) -> str:
    """The reason a person typed, in quotation marks."""
    return f"“{said(reason.strip())}”" if reason.strip() else ""


def _named(actor: str) -> str:
    """A person by the name they entered, with what stands after it set small; or Mabillon."""
    name, note = W.actor(actor)
    return f"{name or 'Mabillon'}{f' <small>{note}</small>' if note else ''}"


def _label(s: Step) -> str:
    """The numbers of a step's entries, on the line that opens them."""
    first, last, n = s.entries[0].seq, s.last, len(s.entries)
    if n > 1 and last - first >= n and s.kind not in JOBS:  # a job's list names those between
        return f"{n:,} entries, {first} to {last}"
    return numbers(first, last)


def _number(first: int, last: int, x: Entry | None = None) -> str:
    """The number of an entry inside a step, with its time under it where a list gives one."""
    at = L.moment(x.at) if x is not None else None
    time = f" <small>{L.clock(at)}</small>" if at else ""
    return f"<p class='lg-t'>{numbers(first, last)}{time}</p>"


def _sub(
    number: str, about: str | None, words: str, same: bool, ident: str = "", stored: str = ""
) -> str:
    """A line inside a step. about: what stands in the column between the number and the words;
    None where the list has none. same: it is the claim of the line before."""
    column = "" if about is None else f"<p class='lg-w'>{about}</p>"
    return (
        f"<li class='lg-sub{' same' if same else ''}'{ident}>{number}{column}"
        f"<p class='lg-x'>{words}</p>{stored}</li>"
    )


def _by_number(find: str) -> str:
    """The address that lists entries by their numbers ("159", "134-136"), for an attribute."""
    return e(link("/log", q=find))


def _others(some: list[Entry], about: str | None, words: str, same: bool = False) -> str:
    """Entries told by their numbers alone, with the way to read each one."""
    first, last = some[0].seq, some[-1].seq
    one = first == last
    if "<a " not in words:
        listed = _by_number(str(first) if one else f"{first}-{last}")
        words += f" <a href='{listed}'>{'Show it' if one else 'List them'}</a>."
    return _sub(_number(first, last, some[0] if one else None), about, words, same)


def _when(start: datetime | None, end: datetime | None, stored: str) -> str:
    """This computer's time, then the same in UTC; both ends when a step took longer than a
    second."""
    if start is None or end is None:
        return f"<p class='lg-t'>{e(stored)}</p>"
    a, b = start.astimezone(UTC), end.astimezone(UTC)
    first, last, utc = L.clock(start), L.clock(end), f"{a:%Y-%m-%d %H:%M:%S}"
    if b < a or a.replace(microsecond=0) == b.replace(microsecond=0):
        here = first
    else:
        if start.date() != end.date():
            here = f"{L.day(start)}, {first} to {L.day(end)}, {last}"
        else:
            here = f"{first[:-3] if first[-2:] == last[-2:] else first} to {last}"
        utc += f" to {b:%H:%M:%S}" if a.date() == b.date() else f" to {b:%Y-%m-%d %H:%M:%S}"
    return f"<p class='lg-t'><span>{here}</span> <small>{utc} UTC</small></p>"


def _read_from_document(rows: dict, added: dict) -> str:
    """What was read from the government's document, and the lines left out of it."""
    tables = rows.get("tables")
    table = tables.get("govdoc_paragraphs") if isinstance(tables, dict) else None
    n = W.number(table, "rows") if isinstance(table, dict) else None
    lines, marks = W.left_out(added)
    cut = [k.count(len(lines), "header or footer line", "header and footer lines")] if lines else []
    cut += [k.count(len(marks), "footnote mark")] if marks else []
    did = [f"read {k.count(n, 'paragraph')} from it"] if n is not None else []
    did += [f"left out {k.listed(cut)}"] if cut else []
    return f"Mabillon {' and '.join(did)}." if did else ""


def _models(job: L.Job | None) -> str:
    """The model a job ran, by name, and where it ran."""
    if job is None or not job.models:
        return "No model run is recorded for it."
    if all(where == "stand-in" for _, where in job.models):
        return "No model ran: the answers came from a stand-in, for testing."
    places = {"cloud": "in the cloud, through Anthropic", "local": "on this computer"}
    named = [f"{q(name)}, {places[where]}" for name, where in job.models if where in places]
    return f"Model: {'; '.join(named)}."


def _asked_and_answered(some: list[Entry], silent: set[int]) -> str:
    """Requests to the cloud model and its answers, counted. silent: those that got no answer."""
    sent = sum(x.action == L.CLOUD[0] for x in some)
    came, none = len(some) - sent, sum(x.seq in silent for x in some)
    said = []
    if sent:
        each = "each " if sent > 1 else ""
        said.append(f"{k.count(sent, 'request')} to the cloud model, {each}stored word for word")
    if came:
        said.append(k.count(came, "answer") + ("" if sent else " from the cloud model"))
    if none and some[0].action == L.CLOUD[1]:  # or as many answers as requests would read as all
        said[-1] += f", {'' if came == 1 else '1 of them '}to an earlier request"
    has = "has" if none == 1 else "have"
    which = "The request" if sent == 1 else k.count(none, "request")
    return f"{', and '.join(said)}.{f' {which} {has} no answer in the log.' if none else ''}"


# ---------------------------------------------------------------- the rows


class Row(NamedTuple):
    day: datetime | None  # the start of the day the step ended, on this computer's clock
    html: str


class _Told(NamedTuple):
    """A step in words (HTML paragraphs) and its entries, a line each; then who and when, where
    they are not its first entry's and its last's."""

    words: str
    inside: str
    actor: str = ""
    start: str = ""
    end: str = ""


class Rows:
    """The steps of one page, drawn. What they need from the case is read once."""

    def __init__(
        self,
        conn: sqlite3.Connection,
        log: list[Entry],
        names: L.CaseNames,
        jobs: dict[str, L.Job],
        shown: list[Step],
        *,
        every: bool = False,
        opened: bool = False,
    ) -> None:
        """every: print each entry of a step, however many. opened: draw the rows open."""
        self.log, self.names, self.jobs, self.every = log, names, jobs, every
        self.seqs = [x.seq for x in log]
        self.open = " open" if opened else ""
        lines = [x for s in shown for x in self.lines(s)]
        self.stored = L.whole(conn, [x.seq for x in lines])
        names.decided(lines)
        # how each kind of step is told; an entry by itself is told by its own sentence
        self.steps: dict[str, Callable[[Step], _Told]] = {
            L.DECIDE: self.decisions,
            "audit": self.audit,
            "cloud": self.requests,
        }
        self.several: dict[str, Callable[[Step], _Told]] = {
            "file": self.file,
            "exhibit": self.exhibit,
            "matched": self.matched,
            "proposed": self.proposed,
            "search": self.searches,
            "rerun": self.rerun,
            "claim.add": self.claims_added,
            "claim.move": self.claims_moved,
            L.STATUS: self.claims_changed,
            "stipulation.confirm": self.stipulations,
            VIEW: self.pages,
        }

    def lines(self, s: Step) -> list[Entry]:
        """The entries of a step that this page prints."""
        return s.entries if self.every else printed(s)

    def row(self, s: Step) -> Row:
        first = s.entries[0]
        draw = self.steps.get(s.kind) or (self.several[s.kind] if len(s.entries) > 1 else None)
        told = draw(s) if draw else self.one(first)
        start = L.moment(told.start or first.at)
        end = L.moment(told.end or s.entries[-1].at)
        # a step of several entries has an address of its own; each entry has one inside it
        ident = f"r{first.seq}" if draw else f"e{first.seq}"
        actor, label = told.actor or first.actor, _label(s)
        # the words beside a long label make more room for it (ui/css/log.py)
        room = " far" if len(label) > 23 else " mid" if len(label) > 18 else ""
        return Row(
            end.replace(hour=0, minute=0, second=0, microsecond=0) if end else None,
            f"<li class='lg-row{room}' id='{ident}'>{_when(start, end, first.at)}"
            f"<p class='lg-w{'' if W.actor(actor)[0] else ' tool'}'>{_named(actor)}</p>"
            f"<div class='lg-x'>{told.words}</div>"
            f"<details{self.open}><summary>{label}</summary>{told.inside}</details></li>",
        )

    # ------------------------------------------------ an entry

    def tell(self, x: Entry, under: bool = False) -> W.Said | None:
        """A printed entry in words, from its data as the log stores it: Entry.p is empty for a
        request to the cloud model, and for data that is no object."""
        return W.tell(x.action, x.p or L.read(self.stored[x.seq].raw), self.names.of(x, under))

    def entry(self, x: Entry) -> str:
        """The entry as it is stored, whole."""
        kept = self.stored[x.seq]
        note, data = "", f"<dd class='mono'>{q(kept.raw)}</dd>"
        if len(kept.raw) > LONG:
            note = (
                f"<small>{len(kept.raw):,} characters: scroll inside the frame to read them all."
                "</small>"
            )
            data = (
                "<dd><div class='mono lg-long' tabindex='0' role='group' "
                f"aria-label='Data of entry {x.seq}'>{q(kept.raw)}</div></dd>"
            )
        before = f"<dd class='mono'>{e(kept.before)}</dd>"
        return (
            f"<dl class='lg-raw'><dt>Action</dt><dd class='mono'>{q(x.action)}</dd>"
            f"<dt>By</dt><dd class='mono'>{q(x.actor)}</dd>"
            f"<dt>Time</dt><dd class='mono'>{e(x.at)}</dd><dt>Data{note}</dt>{data}"
            f"<dt>Hash</dt><dd class='mono'>{e(kept.hash)}</dd><dt>Hash of the entry before</dt>"
            f"{before if kept.before else '<dd>None: this is the first entry.</dd>'}</dl>"
        )

    def unknown(self, x: Entry) -> str:
        """An entry this screen has no sentence for: its action and the start of its data, which
        is whole under it."""
        raw = self.stored[x.seq].raw
        cut = " ..." if len(raw) > 120 else ""
        return f"<span class='mono'>{value(x.action)} {q(raw[:120] + cut)}</span>"

    def model(self, x: Entry) -> str:
        """Which model did the work an entry closes."""
        if x.action == PROPOSE_ACTION:
            return _models(self.jobs.get(x.text("model_run_id")))
        if x.action != pipeline.RUN_ACTION or x.text("mode") == "rules_only":
            return ""  # a re-run says itself that no model ran
        if pipeline.scripted_demo(x.p):
            return "No model ran: this demo's labels were scripted."
        if x.p.get("fake"):
            return "No model ran: the labels came from a stand-in, for testing."
        return _models(self.jobs.get(x.text("run_id")))

    def one(self, x: Entry) -> _Told:
        told = self.tell(x)
        if told is None:
            return _Told(f"<p>{self.unknown(x)}</p>", self.entry(x))
        under = _quiet(*told.beside, *told.more, self.model(x), _why(told.reason))
        return _Told(f"<p>{told.head}</p>{under}", self.entry(x))

    def words(self, x: Entry) -> str:
        """The same on a line inside a step, under the name of its claim."""
        told = self.tell(x, under=True)
        if told is None:
            return self.unknown(x)
        return " ".join(w for w in (told.head, *told.beside, *told.more, _why(told.reason)) if w)

    def line(self, x: Entry, first: str | None, words: str, timed: bool, same: bool = False) -> str:
        """One entry inside a step, with the entry as it is stored."""
        number = _number(x.seq, x.seq, x if timed else None)
        stored = (
            f"<details{self.open}><summary>Stored entry<span class='vh'> {x.seq}</span></summary>"
            f"{self.entry(x)}</details>"
        )
        return _sub(number, first, words, same, f" id='e{x.seq}'", stored)

    def inside(
        self,
        s: Step,
        first: Callable[[Entry], str | None],
        words: Callable[[Entry], str] | None = None,
        *,
        timed: bool = False,
        head: str = "",
    ) -> str:
        """A step's entries, a line each, with the time of each where they are not all of one
        second."""
        lines = self.lines(s)
        timed = timed or len({x.at[:19] for x in lines}) > 1
        body = "".join(self.line(x, first(x), (words or self.words)(x), timed) for x in lines)
        two = first(lines[0]) is None
        if left := s.entries[len(lines) :]:
            told = f"{k.count(len(left), 'more entry', 'more entries')} of this step."
            body += _others(left, None if two else "", told)
        return f"<ol class='lg-in{' lg-two' if two else ''}' role='list'>{head}{body}</ol>"

    # ------------------------------------------------ decisions, and what people do in runs

    def claim(self, x: Entry) -> str:
        return self.names.claim(W.claim_of(x.p))

    def claims(self, some: list[Entry]) -> str:
        """The claims of some entries, in a sentence: each a link, unless they are many."""
        ids = list(dict.fromkeys(W.claim_of(x.p) for x in some))
        return (
            k.listed(map(self.names.claim, ids)) if len(ids) <= LINKED else self.names.claims(ids)
        )

    def decisions(self, s: Step) -> _Told:
        """Decisions on one claim for one reason: how many records, and inside, each record with
        the part of the claim it was judged for."""
        x, n = s.entries[0], len(s.entries)
        items = {y.seq: y.text("evidence_id") for y in s.entries}
        judged = {y.seq: self.names.of(y).judged(items[y.seq]) for y in self.lines(s)}
        # an item's id ends with its record and the hash of what the model saw of it
        records = len({i.rpartition("|")[0].rpartition("|")[2] for i in items.values()})
        more = "" if records == n else f", in {n:,} decisions"
        if records == 1 < n == len({part for _, part in judged.values()}):
            more = f", for {n} parts of the claim"
        status = x.text("status") or "no status"
        verb = W.DECIDED.get(status) or f"Set to {q(status)}"
        why = _why(x.text("reason"))
        if reworded.CHANGED in x.p:
            verb, why = W.ASKED, e(x.text("reason"))
        on = f" on {self.claim(x)}" if W.claim_of(x.p) else ""
        columns = (
            "<li class='lg-sub lg-cols'><p class='lg-t'>Entry</p><p class='lg-w'>Record</p>"
            "<p class='lg-x'>The part of the claim it was judged for</p></li>"
        )
        return _Told(
            f"<p>{verb} {k.count(records, 'record')}{on}{more}.</p>" + _quiet(why),
            self.inside(s, lambda y: judged[y.seq][0], lambda y: judged[y.seq][1], head=columns),
        )

    def claims_added(self, s: Step) -> _Told:
        named = self.names.claims(W.claim_of(x.p) for x in s.entries)
        return _Told(
            f"<p>Added {k.count(len(s.entries), 'claim')}: {named}.</p>",
            self.inside(s, self.claim, lambda x: q(x.text("text"))),
        )

    def claims_moved(self, s: Step) -> _Told:
        ids = dict.fromkeys(W.claim_of(x.p) for x in s.entries)
        words = f"<p>Moved {k.count(len(ids), 'claim')} in the list: {self.names.claims(ids)}.</p>"
        return _Told(words, self.inside(s, self.claim))

    def claims_changed(self, s: Step) -> _Told:
        """Claims accepted, taken out or put back, their words as they were."""
        x, n = s.entries[0], len(s.entries)
        was, now = x.text("was"), x.text("status")
        did = f"Changed {k.count(n, 'claim')} from {q(was)} to {q(now)}"
        if (was, now) == ("proposed", "accepted"):
            did = f"Accepted {k.count(n, 'proposed claim')}"
        elif now == "removed":
            did = f"Took {k.count(n, 'claim')} out of the case"
        named = self.names.claims(W.claim_of(x.p) for x in s.entries)
        return _Told(
            f"<p>{did}: {named}.</p>",
            self.inside(
                s, self.claim, lambda x: q(x.text("was_text") or self.names.words(W.claim_of(x.p)))
            ),
        )

    def stipulations(self, s: Step) -> _Told:
        words = [
            " ".join((q(W.without_id(x.text("statement"))), *W.who_that_is(x.p))) for x in s.entries
        ]
        return _Told(
            f"<p>Confirmed who used each phone, {k.count(len(words), 'stipulation')}.</p>"
            + _quiet(*words),
            self.inside(s, lambda x: q(x.text("person"))),
        )

    def pages(self, s: Step) -> _Told:
        """The pages a person opened one after another, each by its name; claims and records by
        how many of them."""
        opened: dict[str, list[str]] = {}  # a kind of page -> the name of each one opened
        for x in s.entries:
            name = W.page_name(x.p, self.names.of(x))
            kind = {"/claim": "claim", "/evidence": "record"}.get(x.text("page"), name)
            opened.setdefault(kind, []).append(name)
        total, told = len(s.entries), []
        for kind, each in opened.items():
            n, different = len(each), len(set(each))
            again = f" ({n:,} times{' in all' if different > 1 else ''})" if n > different else ""
            told.append((k.count(different, kind) if different > 1 else each[0]) + again)
        alone = next(iter(opened.values()))
        words = f"Opened {k.count(total, 'page')}: {k.listed(told)}."
        if len(opened) == 1 and len(set(alone)) == 1:
            words = f"Opened {alone[0]} {total:,} times."
        return _Told(f"<p>{words}</p>", self.inside(s, lambda x: None, timed=True))

    # ------------------------------------------------ files, claims and exhibits

    def file(self, s: Step) -> _Told:
        """A file's import: who added it, what Mabillon read, and what is said of its format."""
        by = {x.action: x for x in s.entries}
        read, rows, form = by.get("import"), by.get("import.rows"), by.get("import.format")
        added, back = by.get("case.import"), by.get(remove.ACTION)
        name = self.names.of(s.entries[0]).file(s.of)
        counts = f"Mabillon read {k.listed(W.read_from(read.p))} from it." if read else ""
        if back is not None:  # Mabillon could not use it: why is all there is to say of it
            words, counts, form = self.one(back).words, "", None
        elif added is not None and added.text("kind") == "govdoc":
            words = f"<p>Added the government's document, {name}.</p>"
            counts = _read_from_document(rows.p if rows else {}, added.p)
        else:
            words = f"<p>{'Added' if added else 'Read'} the file {name}.</p>"
        words += _quiet(counts)
        if form is not None and (notice := W.format_notice(form.p)):
            words += k.limit(notice)
        by_whom = added or back or s.entries[-1]
        return _Told(words, self.inside(s, lambda x: _named(x.actor)), by_whom.actor)

    def proposed(self, s: Step) -> _Told:
        """One reading of the document for claims, an entry for each part of it."""
        read = [x for x in s.entries if x.action == PROPOSE_ACTION]
        claims = [c for x in read for c in W.strings(x.p, "claims")]
        n = sum(len(W.strings(x.p, "paragraphs")) for x in read)
        made = f"proposed {k.count(len(claims), 'claim')}: " if claims else "proposed no claim"
        return _Told(
            f"<p>Read {k.count(n, 'paragraph')} of the government's document and {made}"
            f"{self.names.claims(claims)}.</p>"
            + _quiet(
                "Nothing is used until a person accepts it." if claims else "", self.model(read[-1])
            ),
            self.job(s, two=True),
        )

    def searches(self, s: Step) -> _Told:
        """The claim search of one audit, an entry for each reply and each claim's answer."""
        ended = [x for x in s.entries if x.action == claim_search.ANSWER_ACTION]
        got = [x for x in ended if x.text("outcome") == "answered"]
        claims = dict.fromkeys(W.claim_of(x.p) for x in s.entries)
        return _Told(
            f"<p>Searched the records for {k.count(len(claims), 'claim')} the rules left Unproven "
            f"and proposed what they show for {len(got)}.</p>"
            + _quiet("It changes no verdict.", _models(self.jobs.get(s.of))),
            self.job(s, two=False),
        )

    def exhibit(self, s: Step) -> _Told:
        added, looked = s.entries[0], s.entries[-1]
        found = W.exhibit_searched(looked.p, self.names.of(looked), "its messages")
        return _Told(
            self.one(added).words + _quiet(f"Mabillon searched {found}"),
            self.inside(s, lambda x: _named(x.actor)),
        )

    def matched(self, s: Step) -> _Told:
        """Exhibits looked for again, after a file was added or taken out."""
        p, names = s.entries[0].p, self.names.of(s.entries[0])
        files = k.listed(map(names.file, W.strings(p, "source_ids")))
        words = f"Searched {files or 'the files'} again for the messages in "
        return _Told(
            f"<p>{words}{k.count(len(s.entries), 'exhibit')}.</p>",
            self.inside(s, lambda x: names.exhibit(x.text("exhibit_id")) or "An exhibit"),
        )

    # ------------------------------------------------ the audit, and the other jobs

    def rerun(self, s: Step) -> _Told:
        """The verdicts re-run by the rules, with the ones a person had set, which it kept."""
        run, kept = s.entries[-1], [x for x in s.entries if x.action == CARRY_ACTION]
        named = self.names.claims(W.claim_of(x.p) for x in kept)
        kept_ = (
            f"Kept {k.count(len(kept), 'verdict')} a person had confirmed or overridden: {named}."
        )
        return _Told(
            self.one(run).words + _quiet(kept_ if kept else ""),
            self.inside(s, lambda x: self.claim(x) if W.claim_of(x.p) else "All claims"),
            run.actor,
        )

    def requests(self, s: Step) -> _Told:
        """Requests to the cloud model that no job's own entry follows."""
        sent = sum(x.action == L.CLOUD[0] for x in s.entries)
        came = len(s.entries) - sent
        return _Told(
            f"<p>Sent {k.count(sent, 'request')} to the cloud model.</p>"
            + _quiet(
                f"{k.count(came, 'answer') if came else 'No answer'} came back. The job behind "
                "this has written no entry of its own: it is still at work, or it stopped with "
                "Mabillon."
            ),
            self.job(s, two=True),
        )

    def audit(self, s: Step) -> _Told:
        """An audit, however it ended: how many claims, which model ran, what was not checked or
        not labeled, and the extra searches."""
        job = self.jobs.get(s.of, L.Job())
        run = next((x for x in s.entries if x.action == pipeline.RUN_ACTION), None)
        halt = next((x for x in s.entries if x.action == pipeline.HALT_ACTION), None)
        done = [x for x in s.entries if x.action == pipeline.CLAIM_ACTION]
        named = f": {self.names.claims(W.claim_of(x.p) for x in done)}" if done else ""
        total = max((W.number(x.p, "total") or 0 for x in done), default=0)
        stopped = ""
        if run is None:
            stopped = "The audit did not finish."
            if halt is not None:
                stopped = W.tell(halt.action, halt.p, self.names).head  # type: ignore[union-attr]
            elif job.status == "running":
                stopped = "The audit is running. Its entries are added as it works."
        what = k.count(len(done), "claim") if done else "no claims"
        if done and run is None and total:
            what = f"{len(done):,} of {k.count(total, 'claim')}"
        words = f"<p>Audited {what}{named}.</p>{_quiet(stopped)}"
        notes = [self.model(run) if run else _models(job), *self.left_undone(s, done)]
        words += f"<ul class='lg-notes'>{''.join(f'<li>{x}</li>' for x in notes)}</ul>"
        # the entry that closes an audit carries the time it started (core/pipeline.py); one that
        # never closed is given, as its end, the time Mabillon next opened the case
        closes = run or halt
        start = closes.at if closes else job.started or s.entries[0].at
        end = run.text("finished_at_utc") if run else job.ended if halt else ""
        return _Told(words, self.job(s), "system", start, end or max(x.at for x in s.entries))

    def left_undone(self, s: Step, done: list[Entry]) -> list[str]:
        """The claims no check settled or nothing labeled, and why; its extra searches."""
        notes = []
        if untested := [x for x in done if x.p.get("not_tested")]:
            notes.append(f"No check settles {self.claims(untested)}.")
        unlabeled = [x for x in done if x.p.get("unlabeled")]
        settled = [x for x in unlabeled if W.contradicted_first(x.p)]
        for some, why in (
            (settled, ": a check of the records had already contradicted "),
            ([x for x in unlabeled if x not in settled], ""),
        ):
            if some:
                was, it = ("was", "it") if len(some) == 1 else ("were", "them")
                notes.append(f"{self.claims(some)} {was} not labeled{f'{why}{it}' if why else ''}.")
        looks = [x for x in s.entries if x.action == challenge.QUERY_ACTION]
        if n := sum(x.p.get("kind") != "none" for x in looks):
            notes.append(
                f"{k.count(n, 'extra search', 'extra searches')} looked for anything that speaks "
                "against a claim. Open the row to read each one."
            )
        return notes

    def job(self, s: Step, two: bool = False) -> str:
        """A job's entries, a line each, under the claim each is about, and between them what
        others wrote while it ran. two: a list with no column for the claim. The requests to the
        cloud model, and what goes past ROOM, are told by their numbers."""
        lines = {x.seq for x in self.lines(s)}
        end = max(lines) if len(lines) >= ROOM else s.last  # after it, a step too long is cut
        # a request comes before the entry of the claim it was made for
        about: dict[int, str] = {}
        cid = ""
        for x in reversed(s.entries):
            cid = W.claim_of(x.p) if x.action not in L.CLOUD else cid
            about[x.seq] = cid

        def told(x: Entry) -> tuple[str, int | str]:
            if x.seq in lines:
                return "line", x.seq
            if x.seq > end:
                return "cut", ""
            return ("cloud", about[x.seq]) if x.seq in about else ("other", "")

        # an answer is the next of them after its request, whatever others wrote in between
        cloud = [x for x in s.entries if x.action in L.CLOUD]
        silent = {
            x.seq
            for x, after in pairwise((*cloud, None))
            if x.action == L.CLOUD[0] and (after is None or after.action == L.CLOUD[0])
        }
        out, last = [], ""
        between = self.log[
            bisect_left(self.seqs, s.entries[0].seq) : bisect_right(self.seqs, s.last)
        ]
        for (kind, _), group in groupby(between, key=told):
            some = list(group)
            x, cid = some[0], about.get(some[0].seq, "")
            same = bool(cid) and cid == last
            first = (
                self.names.claim(cid) if cid else "Whole audit" if x.action not in L.CLOUD else ""
            )
            if same:  # seen once, on the first line about it, and heard on each
                first = f"<span class='vh'>{q(L.text(first))}</span>"
            if kind == "line":
                out.append(self.line(x, None if two else first, self.words(x), True, same))
                last = cid
            elif kind == "cloud":
                words = _asked_and_answered(some, silent)
                out.append(_others(some, None if two else first, words, same))
                last = cid
            elif kind == "cut":
                n = sum(y.seq in about for y in some)
                words = f"{k.count(n, 'more entry', 'more entries')} of this step."
                out.append(_others(some, None if two else "", words))
            else:
                out.append(_others(some, None if two else "", self.not_its_own(some), True))
        return f"<ol class='lg-in{' lg-two' if two else ''}' role='list'>{''.join(out)}</ol>"

    def not_its_own(self, some: list[Entry]) -> str:
        """What others wrote while a job ran: each has a row of its own."""
        x, pages = some[0], sum(y.view for y in some)
        if len(some) == 1 and not x.view:
            here = f"#e{x.seq}" if x.seq in self.stored else _by_number(str(x.seq))
            what = (
                "A person accepted it." if x.action == ACCEPT_ACTION else "Not part of this step."
            )
            return f"{what} <a href='{here}'>This entry has its own row</a>."
        counts = [k.count(pages, "page opened", "pages opened")] if pages else []
        steps = len(some) - pages
        counts += [k.count(steps, "step taken", "steps taken")] if steps else []
        return f"Not part of this step: {k.listed(counts)} while it ran."
