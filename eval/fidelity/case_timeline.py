"""The Timeline's rows, worked out again: each time the document states, the records its own
sentence names, and how each record's time sits against it.

Part of the citation tracer (read_timeline.py uses it); imports nothing from core/ or ui/. The
rules are the ones the page prints: a record is tied to a time by the quoted words or the call
number in the same sentence, a time with no zone is read in the phone's own zone, and the case's
tolerance decides what is at the stated time.
"""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING

from eval.fidelity.case_facts import CALLS, Fact, Facts
from eval.fidelity.case_words import CaseWords
from eval.fidelity.check_counts import Counts
from eval.fidelity.day_phrases import DAYS, is_day
from eval.fidelity.doc_times import Said, read_times, sentences
from eval.fidelity.exact_words import holds, holds_whole, straight
from eval.fidelity.import_lines import zone_words
from eval.fidelity.time_words import after_it, time_said

if TYPE_CHECKING:
    from eval.fidelity.phone_zones import PhoneZones

NEAREST = 4  # records shown for each quote or number
AROUND = 6  # records shown around a time nothing is tied to
_CALLED = re.compile(r"\b(?:call|calls|called|calling|phoned|dialed|dialled|rang)\b", re.I)
_NUMBER = re.compile(
    r"(?:\(\d{3}\)[\s.\-]*\d[\d ().\-]{4,}"
    r"|(?<![\w])(?:(?<=\()(?!\d{3}\))|(?<!\())\+?\d[\d ().\-]{7,})\d(?![\w])"
)
_LATER = re.compile(r"\b(?:after|afterwards?|later|then|following|subsequently|thereafter)\b", re.I)
_EARLIER = re.compile(r"\b(?:before|earlier|prior\s+to|previously)\b", re.I)
# beside a date, these order the record among that day's events; a preposition takes an event
_ADVERB = re.compile(
    r"\b(?:then|later|afterwards?|subsequently|earlier|previously|thereafter)\b", re.I
)
_PREPOSITION = re.compile(r"\b(?:after|before|following|prior\s+to)\b", re.I)
_THIS_TIME = re.compile(r"\s+(?:that|this|those|these|which|it|then)\b", re.I)  # "after that"
_OTHER_EVENT = re.compile(r"\b(?<!after )(?<!before )(?:who|whom|whose|which)\b[^,;]*", re.I)
_RECORD_NOUN = r"(?:calls?|messages?|texts?|chats?|communications?|contacts?|records?)\b"
# the words that deny the record they stand before ("no message", "did not send", "is missing a")
_DENIED = re.compile(
    r"\b(?P<record>(?:no|missing|lacks?|lacked)\s+)(?!other\b|one\b)(?:(?!to\b)[\w'’-]+\s+){0,2}?"
    + _RECORD_NOUN
    + r"|\b(?:(?:did|does|do|has|have|had|was|were|is|are)(?:\s+not|n['’]t)|never)\s+"
    r"(?:[\w'’-]+\s+)?(?:tell|told|send|sent|call|called|text|texted|message|messaged|write|wrote"
    r"|written|say|said|receive|received|log|logged|hold|held|show|shown|contain|contained"
    r"|include|included)\b",
    re.I,
)
# what stands between a denial and the record it denies leaves it open which is denied, when it can
# open a clause ("did not say who he meant when he sent 'x'") or somebody sends in it ("with no
# messages left told him 'x'"; "that Y sent 'x'" and "was sent" are the denied record's own)
_OPENS = re.compile(
    r"\b(?:when|where|why|how|what|if|because|since|once|until|before|after|anyone"
    r"|who(?:m|ever|se)?)\b",
    re.I,
)
_SOMEBODY_SENT = re.compile(
    r"(?<!\bwas )(?<!\bwere )(?<!\bbeen )(?<!\bbe )"
    r"\b(?:told|sent|called|texted|messaged|wrote|said)\b",
    re.I,
)
_THAT = re.compile(r"\bthat\b", re.I)
# any word that denies something: before the record in its sentence, or said of it after
_NOT = re.compile(
    r"\b(?:not|never|no(?!\.)|none|nobody|nothing|nowhere|neither|nor|cannot|without|unable"
    r"|absen(?:t|ce)|missing|lack(?:s|ed|ing)?|fail(?:s|ed|ing|ure)?|refus(?:e|es|ed|ing|al)"
    r"|den(?:y|ies|ied|ying|ial)|\w+n['’]t)\b",
    re.I,
)
# words that turn a denial round, or leave it open what is denied ("no messages except 'x'", "did
# not only tell", "no doubt the message 'x'", "did not send a photo with the message 'x'")
_TURNS = re.compile(
    r"\b(?:but|except(?:ing)?|besides|(?:other\s+than|(?:apart|aside)\s+from)|only|just|merely|simply"
    r"|doubt|question|so|asked|replied|answered|wrote\s+back"
    r"|with\s+(?:an?|the|this|that|his|her|their)\s+(?:message|text|words?|caption|note))\b",
    re.I,
)
_CLAUSE_END = re.compile(r"[.;:,]|\b(?:and|but|while|whereas|although|though)\b", re.I)
NONE_HELD = (
    "The sentence speaks of records that are absent; Mabillon lists the records it names and does"
    " not check an absence."
)
_FOLLOWING = re.compile(r"\bfollowing\s+$", re.I)
_OPEN_END = re.compile(r"(?:on or )?(?:after|before|prior to)\b", re.I)
_SPAN = (
    r"\b(?:\d+|an?|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|several|few|some"
    r"|many)\s+(?:minute|hour|day|week|fortnight|month|year)s?"
)
_MONTHS = (
    r"(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?"
    r"|sept?(?:ember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\b"
)
_FAR = re.compile(
    _SPAN + r"\s+(?:later|earlier|after(?:wards?)?|before|prior|on)\b"
    # one that no number gives: "weeks later", "some time later", "later that month"
    r"|\b(?:(?:minute|hour|day|week|month|year)s|some\s?time|a\s+while|much|long)\s+"
    r"(?:later|earlier|after(?:wards?)?|before)\b"
    r"|\b(?:later|earlier)\s+(?:(?:in\s+|during\s+)?(?:that|this|the)\s+(?:same\s+)?"
    r"(?:weeks?|months?|years?|spring|summer|fall|autumn|winter)\b"
    rf"|(?:in|during)\s+(?:{_MONTHS}|\d{{4}}\b))"
    # nor any word on order: "at a later date", "the same month", "in the days that followed"
    r"|\blater\s+(?:date|day|time|point|occasion)\b"
    r"|\bthe\s+same\s+(?:weeks?|months?|years?|spring|summer|fall|autumn|winter)\b"
    r"|\bthat\s+(?:week|month|year"
    r"|same\s+(?:weeks?|months?|years?|spring|summer|fall|autumn|winter))\b"
    r"|\b(?:minute|hour|day|week|month|year)s\s+(?:that|which)\s+followed\b",
    re.I,
)
_FAR_END = re.compile(_SPAN + r"\s+$", re.I)
_QUOTES = re.compile(r"\"([^\"]+)\"|“([^”]+)”")


def _denies(clause: str) -> bool:
    """Whether the clause before a record plainly says it is not there."""
    said = list(_DENIED.finditer(clause))
    if not said:
        return False
    if _TURNS.search(clause, said[-1].start()):
        return False
    after = clause[said[-1].end() :]
    return not _OPENS.search(after) and (
        _THAT.search(after) is not None or not _SOMEBODY_SENT.search(after)
    )


def _denial(before: str, after: str) -> str:
    """The word of a sentence that denies something by a record: the last one before the record,
    else the first one said of it after."""
    said = [m[0] for m in _NOT.finditer(before)]
    if said:
        return said[-1]
    m = _NOT.search(after_it(after))
    return m[0] if m else ""


def far(seconds: float) -> str:
    """ "5 min", "3 h 5 min", "2 days 4 h"."""
    s = round(abs(seconds))
    if s < 60:
        return f"{s} s"
    d, rest = divmod(s, 86400)
    h, m = rest // 3600, rest % 3600 // 60
    parts = [f"{d} day{'' if d == 1 else 's'}" if d else "", f"{h} h" if h else ""]
    return " ".join(x for x in [*parts, f"{m} min" if m and not d else ""] if x)


def _at(f: Fact) -> str:
    """Where a sentence holds a record's time: each page writes it in its own form."""
    return f"\ufdd6{f.id}\ufdd7"


@dataclass(eq=False)
class Beside:
    """A record beside a stated time: how many seconds before (-) or after it."""

    fact: Fact
    off: float | None  # None when it has no usable time or its phone has no zone
    near: bool = False
    clash: bool = False  # the document puts it on the other side
    printed: tuple[str, ...] = ()  # the note on the clock the source printed


@dataclass(eq=False)
class Tied:
    words: str
    quote: bool  # quoted words, else a call's number
    order: str  # at, after, before, sequence (words of both orders), unclear
    shown: list[Beside]
    total: int
    far: bool = False  # the sentence gives a distance from the time ("two weeks later")
    word: str = ""  # for "unclear", the order word of the sentence
    denied: bool = False  # the clause it stands in says there is no such record
    negation: str = ""  # the word by it that denies something, whatever that is
    times: str = ""  # other words about time beside it

    @property
    def timed(self) -> bool:
        return self.total > 0 and any(x.off is not None for x in self.shown)

    @property
    def ok(self) -> bool:
        return any(x.near for x in self.shown)


@dataclass(eq=False)
class Row:
    said: Said
    status: str = ""
    summary: str = ""
    tied: list[Tied] = field(default_factory=list)
    around: list[Beside] = field(default_factory=list)
    around_total: int = 0
    held: dict[tuple[str, str], int] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)
    printed: set[str] = field(default_factory=set)  # records whose printed clock a note names
    at: datetime | None = None


OFF, AT = "Not at the stated time", "At the stated time"
FLAGGED = (OFF, "Order differs", "Weekday differs")
APART, UNREAD, ABSENT = "Order or distance stated", "Distance not read", "Absence not checked"
NEGATION, TIMES = "Negation not read", "Time words not read"
NOT_READ = (ABSENT, NEGATION, TIMES)  # rows whose record is not checked against the time
STATUSES = (*FLAGGED, APART, UNREAD, *NOT_READ, AT, "No record tied", "Not compared")


def moved(import_: dict) -> bool:
    """Whether the import found that the phone changed zone, or its file states two (find I18)."""
    phone = (import_.get("leapp") or {}).get("device") or {}
    return bool(import_.get("device_zones_stated")) or phone.get("zone_spans") is not None


def unread(facts: Facts, sid: str) -> str:
    """The words a file gives for its phone's zone, where they name none that can be read."""
    return next(iter(zone_words(facts.db, sid)), "")


def _label(facts: Facts, sid: str) -> str:
    phone = facts.phone_of.get(sid)
    return (phone and phone.label) or facts.sources[sid].file


def _unplaced(facts: Facts, words: CaseWords, zones: PhoneZones | None) -> list[str]:
    """The notes that name the phones with no zone, those that changed zone (#336), those the
    examiner said were in another, and those whose zone is not in words the tool reads."""
    none, more, other, words_ = [], [], [], []
    for sid in sorted(k for k, s in facts.sources.items() if s.kind != "govdoc"):
        name = _label(facts, sid)
        if zones is not None and zones.denied(sid):
            other.append(name)
        elif facts.zone_names.get(sid) is None:
            said = words_ if unread(facts, sid) else none
            (more if moved(words.coverage.get(sid, {})) else said).append(name)
    out = []
    if none:
        does, its = ("does", "its") if len(none) == 1 else ("do", "their")
        out.append(
            f"{', '.join(none)} {does} not state {its} time zone, so {its} records are not"
            " compared here."
        )
    if more:
        its = "its" if len(more) == 1 else "their"
        out.append(
            f"{', '.join(more)} recorded more than one time zone or a change of zone, so {its}"
            f" times are not placed in one zone and {its} records are not compared here."
        )
    if other:
        names = ", ".join(other)
        out.append(
            f"The answer about {names} was that the phone was in another time zone than its file"
            " states, so its records are not compared here."
            if len(other) == 1
            else f"The answers about {names} were that the phones were in another time zone than"
            " their files state, so their records are not compared here."
        )
    if words_:
        does, its = ("states", "its") if len(words_) == 1 else ("state", "their")
        out.append(
            f"{', '.join(words_)} {does} {its} time zone in words Mabillon does not read, so {its}"
            " records are not compared here."
        )
    return out


def _file_alone(names: list[str]) -> str:
    """The note on phones compared in a zone only their file states."""
    if len(names) == 1:
        head, kept = f"file of {names[0]} states its time zone", "the phone kept it"
    else:
        head = f"files of {', '.join(names)} state their time zones"
        kept = "the phones kept them"
    return (
        f"Only the {head}, and nobody has confirmed {kept} on this date, so this comparison may be"
        " in the wrong zone."
    )


class CaseTimeline:
    def __init__(
        self,
        facts: Facts,
        words: CaseWords,
        counts: Counts,
        tolerance: int,
        zones: PhoneZones | None = None,
    ) -> None:
        self.facts, self.counts, self.minutes, self.zones = facts, counts, tolerance, zones
        # each phone's zone, less a phone the examiner said was in another: no time is read in it
        self.placed = {
            s: z for s, z in facts.zone_names.items() if zones is None or not zones.denied(s)
        }
        self.pad = timedelta(minutes=tolerance)
        self.said = read_times(words, set(facts.zone_names.values()))
        self.text = {p.id: p.whole for p in words.paragraphs.values()}
        used = {self.placed.get(s.id) for s in facts.sources.values() if s.kind != "govdoc"}
        self.shared = next(iter(used)) if len(used) == 1 else None
        self.names = {
            _name(v)
            for sql in (
                "SELECT name FROM contacts",
                "SELECT display_name FROM accounts",
                "SELECT identifier FROM accounts",
                "SELECT title FROM threads",
                "SELECT name FROM persons",
                "SELECT alias FROM person_aliases",
            )
            for (v,) in facts.db.execute(sql)
            if v
        }
        self.unplaced = _unplaced(facts, words, zones)
        # a time the clocks showed twice, or never, is compared with no record
        every = {z for z in self.placed.values() if z}
        self.judged = [
            replace(s, kind="unread", why=why) if s.compared and (why := s.changed(every)) else s
            for s in self.said
        ]
        tied = self._tie()
        self.rows = [self._row(s, tied.get(s.id, [])) for s in self.judged]
        end = datetime.max.replace(tzinfo=UTC)
        place = {s.id: k for k, s in enumerate(self.said)}
        self.rows.sort(key=lambda r: (r.at is None, r.at or end, place[r.said.id]))

    # ---- one record beside one time

    def zone_of(self, f: Fact) -> str | None:
        return self.placed.get(f.source)

    def beside(self, s: Said, f: Fact, order: str = "at") -> Beside:
        zone = s.zone or self.zone_of(f)
        if f.utc is None or zone is None:
            return Beside(f, None)
        (off, _), (a, b) = min(
            ((abs(x), k), at)
            for k, at in enumerate((s.utc(zone), s.utc(zone, 1)))
            for x in (_off(f.utc, *at),)
        )
        off = _off(f.utc, a, b)
        near = abs(off) <= self.pad.total_seconds()
        out = Beside(f, off, near, printed=self._printed(s, f, near))
        if order == "after":
            out.clash = a is not None and f.utc < a - self.pad
        elif order == "before":
            out.clash = b is not None and f.utc >= b + self.pad
        return out

    def _printed(self, s: Said, f: Fact, near: bool) -> tuple[str, ...]:
        """The note on a record whose source printed another clock than the phone's own."""
        z, minutes = self.facts.zone(f), self.facts.offsets.get(f.id)
        if s.zone or z is None or minutes is None or f.utc is None:
            return ()
        shift = timedelta(minutes=minutes)
        if f.utc.astimezone(z).utcoffset() == shift:
            return ()
        wall = (f.utc + shift).replace(tzinfo=None)
        close = abs(_off(wall, s.start, s.end)) <= self.pad.total_seconds()
        sign = "-" if minutes < 0 else "+"
        h, m = divmod(abs(minutes), 60)
        raw = f"{f.raw}{f.seconds_note}" if f.raw else f"{wall:%Y-%m-%d %H:%M:%S}"
        if not near and close:
            return (
                f"The stated time agrees with the clock the report printed ({raw}, UTC{sign}"
                f"{h:02d}:{m:02d}), not with the phone's own zone ({self.zone_of(f)}).",
            )
        if near and not close:
            return (
                f"The report printed {raw} (UTC{sign}{h:02d}:{m:02d}); in the phone's own zone"
                f" ({self.zone_of(f)}) it is {_at(f)}.",
            )
        return ()

    # ---- the records a sentence names

    def _tie(self) -> dict[str, list[Tied]]:
        out: dict[str, list[Tied]] = defaultdict(list)
        by: dict[tuple[str, int], list[Said]] = defaultdict(list)
        for s in self.judged:
            if s.compared:
                by[s.paragraph, s.sentence[0]].append(s)
        for (pid, a), group in by.items():
            text = self.text[pid]
            plain = _unquoted(text)
            b = group[0].sentence[1]
            quoted = [(m.start(1 if m[1] is not None else 2), m) for m in _QUOTES.finditer(text)]
            for i, m in quoted:
                words = " ".join((m[1] if m[1] is not None else m[2]).split())
                if a <= i < b and len(words.split()) > 1 and _name(words) not in self.names:
                    found = [r.id for r in self.counts.messages if holds(r.text, words)]
                    # the document's own full stop or comma may stand inside its closing mark
                    if not found and re.search(r"\w[.,]$", words):
                        texts = self.counts.messages
                        if found := [r.id for r in texts if holds_whole(r.text, words[:-1])]:
                            words = words[:-1]
                    self._add(out, group, (i, m.end() - 1), plain, words, True, found)
            if not _CALLED.search(text[a:b]):
                continue
            for m in _NUMBER.finditer(text, a, b):
                digits = re.sub(r"\D", "", m[0])
                if len(digits) < 10 or any(i <= m.start() < q.end() - 1 for i, q in quoted):
                    continue
                found = [
                    r.id
                    for r in self.counts.recs.values()
                    if any(p.endswith(digits[-10:]) for p in r.parties)
                ]
                self._add(out, group, m.span(), plain, " ".join(m[0].split()), False, found)
        return out

    def _add(self, out: dict[str, list[Tied]], group: list[Said], span: tuple[int, int],
             text: str, words: str, quote: bool, found: list[str]) -> None:  # fmt: skip
        i, end = span
        part = next((x for x in sentences(text, apart=True) if x[0] <= i < x[1]), (0, 0))
        own = [s for s in group if part[0] <= s.a < part[1]]  # a time of its own part goes first
        s = min(own or group, key=lambda s: min(abs(i - s.a), abs(i - s.b)))
        between = text[s.b : i] if i > s.a else text[end : s.a]
        order, distance, word = _order(s, text[s.sentence[0] : s.a], between, i > s.a)
        near = [self.beside(s, self.facts.recs[x], order) for x in found]
        near.sort(key=lambda x: (x.off is None, abs(x.off or 0), x.fact.source, x.fact.id))
        # its clause, up to it; the comma of a date ends no clause
        a, b = s.sentence
        dateless = marked = text
        for x in group:
            dateless = dateless[: x.a] + " " * (x.b - x.a) + dateless[x.b :]
            marked = marked[: x.a] + "|" * (x.b - x.a) + marked[x.b :]
        times = "" if distance else time_said(marked[a:i], marked[end:b])
        lead = _QUOTES.sub(lambda m: " " * len(m[0]), dateless)[a : i - quote]
        # the "and" of "between A and B" and the comma just before the record end none either
        lead = re.sub(r"(\bbetween\b[^.;:]*?)\band\b", r"\1", lead, flags=re.I)
        lead = re.sub(r",(\s*(?:(?:saying|reading|stating|that\s+said)\s+)?\(?\s*)$", r"\1", lead)
        clause = _CLAUSE_END.split(lead)[-1]
        negation = _denial(text[a : i - quote], marked[end:b])
        out[s.id].append(
            Tied(words, quote, order, near[:NEAREST], len(found), distance, word,
                 _denies(clause), negation, times)
        )  # fmt: skip

    # ---- one row

    def _row(self, s: Said, tied: list[Tied]) -> Row:
        row = Row(s, tied=tied)
        each = [(day, d, DAYS[d.weekday()]) for day, d in dict.fromkeys(s.weekdays)]
        if each:
            row.notes.append(
                " ".join(
                    f"The document calls {d:%B} {d.day}, {d.year} a {day}; "
                    + ("the calendar agrees." if is_day(day, d) else f"it was a {right}.")
                    for day, d, right in each
                )
            )
        if s.on_or_about:
            row.notes.append('The document says "on or about"; it is compared as that day.')
        if s.about:
            row.notes.append(
                "The document gives an approximate time; it is read as 8 minutes either side."
            )
        if not s.compared:
            why = f"Not compared: {s.why}."
            if s.weekday_wrong:  # still a difference, whatever keeps it from the records
                row.status, row.summary = "Weekday differs", row.notes[0]
                row.notes[0] = why
            else:
                row.status, row.summary = "Not compared", why
            return row
        if s.kind == "open":
            row.notes.append("One end of this range is open; only the stated end is compared.")
        a, b = s.utc(self.shared or "UTC")
        row.at = a or b
        absent = bool(tied) and all(t.denied for t in tied)
        if absent and s.weekday_wrong:
            row.status, row.summary = "Weekday differs", row.notes[0]
            row.notes.append(NONE_HELD)
        elif absent:
            row.status, row.summary = ABSENT, NONE_HELD
        else:
            self._judge(row)
        if row.status == "No record tied":
            self._loose(row)
        for x in (x for t in tied for x in t.shown if x.printed):
            row.printed.add(x.fact.id)
            row.notes += [n for n in x.printed if n not in row.notes]
        if s.zone is None:  # else the phones' own zones do not matter
            row.notes += self.unplaced
            seen = {x.fact.source for t in tied for x in t.shown if x.off is not None}
            seen |= {x.fact.source for x in row.around}
            alone = [
                _label(self.facts, i)
                for i in sorted(seen)
                if self.zones is not None and self.zones.file_alone(i, s.utc(self.placed[i]))
            ]
            row.notes += [_file_alone(alone)] if alone else []
        return row

    def _judge(self, row: Row) -> None:
        tol = f"{self.minutes} min"
        # a record beside a word that denies something, or gives another time, is never said to
        # match or differ; the word that denies is named first
        read = [t for t in row.tied if not t.negation and not t.times]
        open_ = [t for t in row.tied if t not in read and t.timed]
        open_.sort(key=lambda t: not t.negation)
        ended = row.said.kind == "open"
        wrong = [
            t for t in read if t.order == "at" and t.timed and not t.ok and (ended or not t.far)
        ]
        apart = [t for t in read if t.timed and (t.far or (t.order != "at" and not t.ok))]
        clash = [(t, x) for t in read for x in t.shown if x.clash]
        if open_ and row.said.weekday_wrong:
            row.notes.append(_not_read(open_[0]))
        if wrong:
            x, t = min(
                ((next(x for x in t.shown if x.off is not None), t) for t in wrong),
                key=lambda at: abs(at[0].off or 0),
            )
            row.status = OFF
            row.summary = (
                f"Of the records the sentence names, {_named(t)} is not within {tol} of the stated"
                f" time: the nearest is {_side(x)} it ({_at(x.fact)})."
                if any(o.ok for o in row.tied)
                else f"No record the sentence names is within {tol} of the stated time. The"
                f" nearest, {_named(t)}, is {_side(x)} it ({_at(x.fact)})."
            )
        elif clash:
            t, x = clash[0]
            row.status = "Order differs"
            row.summary = (
                f"The document places {_named(t)} {'after' if t.order == 'after' else 'before'}"
                f" the stated time; the record is {_side(x)} it ({_at(x.fact)})."
            )
        elif row.said.weekday_wrong:
            row.status, row.summary = "Weekday differs", row.notes[0]
        elif open_:
            row.status = NEGATION if open_[0].negation else TIMES
            row.summary = _not_read(open_[0])
        elif apart:
            t = apart[0]
            row.status, row.summary = UNREAD if t.ok else APART, _apart(row.said, t)
        elif any(t.ok for t in read):
            row.status = AT
            row.summary = f"Records the sentence names are at the stated time (within {tol})."
        else:
            row.status = "No record tied"
            kinds = {t.quote for t in row.tied}
            if not row.tied:
                row.summary = (
                    "The sentence names no quoted words or call number to tie a record to it."
                )
            elif any(t.total for t in row.tied):
                row.summary = "The records the sentence names have no usable time or phone zone."
            else:
                row.summary = {
                    (True,): "No message holds the quoted words verbatim.",
                    (False,): "No call in the case has this number.",
                }.get(
                    tuple(kinds),
                    "No message holds the quoted words verbatim, and no call has the number.",
                )

    def _loose(self, row: Row) -> None:
        """With nothing tied: the records around a moment, or how many a day or a range holds."""
        s = row.said
        zones = {s.zone} if s.zone else set(self.placed.values())
        if s.kind == "moment":
            near = {}
            for z in zones:
                a, b = s.utc(z or "UTC")
                for r in self.counts.between(a and a - self.pad, b and b + self.pad):
                    x = self.beside(s, self.facts.recs[r.id])
                    if x.near:
                        near[r.id] = x
            row.around = sorted(
                near.values(), key=lambda x: (abs(x.off or 0), x.fact.source, x.fact.id)
            )
            k = row.around_total = len(row.around)
            row.around = row.around[:AROUND]
            # only the phones whose zone the time can be read in were searched
            phones = [i for i, x in self.facts.sources.items() if x.kind != "govdoc"]
            on = phones if s.zone else [i for i in phones if self.placed.get(i)]
            if not on:
                return
            which = "phones" if len(on) == len(phones) else "phones compared"
            row.summary += (
                f" The {which} hold {k} record{'' if k == 1 else 's'} within {self.minutes} min of"
                " it."
            )
            return
        held: Counter[tuple[str, str]] = Counter()
        for z in zones:
            a, b = s.utc(z or "UTC")
            for r in self.counts.between(a, b):
                if (s.zone or self.placed.get(r.source)) == z and r.at != b:
                    held[self.phone(r.source), CALLS if r.call else r.app] += 1
        row.held = dict(sorted(held.items()))

    def phone(self, source: str) -> str:
        """A phone as these pages name it: its file, then what the report called it."""
        file, p = self.facts.file(source), self.facts.phone_of.get(source)
        return file if p is None or p.label in ("", file) else f"{file}, {p.label}"

    def read_as(self, s: Said) -> str:
        zone = s.zone or self.shared
        if zone is None or not s.compared:
            return ""
        whose = ", the zone the document states for all its times" if s.of_document else ""

        def span(*ts: datetime | None) -> str:
            return " to ".join(f"{t:%Y-%m-%d %H:%M}" if t else "open" for t in ts)

        return (
            f"Read as {span(s.start, s.end)} {zone}{whose} ({span(*s.utc(zone))} UTC); the end is"
            " exclusive."
        )

    def in_stretch(self, a: datetime, b: datetime, source: str) -> list[Said]:
        """The stated times that overlap a stretch of one phone's clock."""
        return self.within(self.said, a, b, source)

    def within(self, said: list[Said], a: datetime, b: datetime, source: str) -> list[Said]:
        out = []
        for s in said:
            zone = s.zone or self.placed.get(source)
            each = [x.utc(zone) for x in s.each_day if x.compared] if zone else []
            if any((t0 is None or t0 < b) and (t1 is None or t1 > a) for t0, t1 in each):
                out.append(s)
        return out


def _unquoted(text: str) -> str:
    """The text with the words of each quote blanked: a quoted "after work" orders nothing."""
    return _QUOTES.sub(lambda m: m[0][0] + " " * (len(m[0]) - 2) + m[0][-1], text)


def _order(s: Said, lead: str, between: str, record_last: bool) -> tuple[str, bool, str]:
    """How a sentence orders a record against its time: the order, whether it gives a distance
    from the time, and the word that leaves the order open. `lead` holds the sentence's words
    before the time, `between` those between the time and the record."""
    # the clause the record stands in ("the man who two weeks later sent") may be of its event
    of_record = next(
        (
            w[0]
            for m in _OTHER_EVENT.finditer(between)
            if m.end() == len(between)
            for w in [_LATER.search(m[0]) or _EARLIER.search(m[0])]
            if w
        ),
        "",
    )
    lead, between = _OTHER_EVENT.sub(" ", lead), _OTHER_EVENT.sub(" ", between)
    opened, moment = _OPEN_END.match(s.text) is not None, s.kind == "moment"
    if opened and _FAR_END.search(lead):
        return "at", True, ""  # "two days after March 16": the open end is read
    later, earlier = bool(_LATER.search(between)), bool(_EARLIER.search(between))
    if not later and not earlier:
        if _FAR.search(between):  # "two weeks on", "that same month"
            return "at", True, ""
        if _FOLLOWING.search(lead) and not opened:
            return "after", True, ""
        word = _PREPOSITION.search(lead) if record_last else None
        open_ = word[0] if word else of_record
        return ("unclear", False, open_) if open_ else ("at", False, "")
    distance = bool(_FAR.search(between))
    if later and earlier:
        return "sequence", distance, ""
    word = _PREPOSITION.search(between)
    if word and not (moment and _THIS_TIME.match(between, word.end())):
        return "unclear", distance, word[0]
    if record_last and not moment and not distance and _ADVERB.search(between):
        # "On March 1, PETROV then told REYES": still that day
        return ("unclear", False, of_record) if of_record else ("at", False, "")
    return "after" if later == record_last else "before", distance, ""


def _not_read(t: Tied) -> str:
    """What a row says of a record beside a word that denies something, or gives another time:
    where it is."""
    x = next(x for x in t.shown if x.off is not None)
    where = "within the stated time" if x.near else f"{_side(x)} it"
    why = (
        f'uses the word "{t.negation}", and Mabillon does not read what it denies'
        if t.negation
        else f'also says "{t.times}", and Mabillon does not read what time that gives'
    )
    return (
        f"The sentence {why}, so {_named(t)} is not checked against the stated time. The record is"
        f" {where} ({_at(x.fact)})."
    )


def _apart(s: Said, t: Tied) -> str:
    """What a row says of a record the sentence orders, or places at a distance, when it is not
    at the stated time or its distance is not read."""
    x = next(x for x in t.shown if x.off is not None)
    off, at = f"{_side(x)} it", _at(x.fact)
    held = f"the record is {'within the stated time' if x.near else off} ({at})."
    also = " The sentence also gives a distance Mabillon does not read." if t.far else ""
    if t.order == "unclear":
        own, what = "message" if t.quote else "call", "time" if s.kind == "moment" else "date"
        return (
            f'The sentence uses the word "{t.word}" with the {what}, so Mabillon cannot tell'
            f" whether the {what} is the {own}'s own. T{held[1:]}{also}"
        )
    if t.order == "sequence":
        return (
            f"The sentence orders {_named(t)} both before and after the stated time, so Mabillon"
            f" reads no order; {held}{also}"
        )
    if t.order == "at":
        return (
            "The sentence gives a distance from the stated time that Mabillon does not read;"
            f" {held}"
        )
    places = f"The document places {_named(t)} {t.order} the stated time"
    if t.far:
        return f"{places} by a distance Mabillon does not read; {held}"
    return f"{places}, and the record is {off} ({at}): in that order, but not at the stated time."


def _off(t: datetime, a: datetime | None, b: datetime | None) -> float:
    if a is not None and t < a:
        return (t - a).total_seconds()
    if b is not None and t >= b:
        return (t - b).total_seconds()
    return 0.0


def _side(x: Beside) -> str:
    return f"{far(x.off or 0)} {'before' if (x.off or 0) < 0 else 'after'}"


def _named(t: Tied) -> str:
    return f'the message "{t.words}"' if t.quote else f"the call with {t.words}"


def _name(text: str) -> str:
    return straight(text).casefold()
