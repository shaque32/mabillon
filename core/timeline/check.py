"""The Timeline check: each time the government document states, beside the phone records'
own timestamps. Derived by code; it never sets or changes a verdict.

A stated time is tied to records only by what the document's own sentence names, found by code:
- quoted words (two or more words, not a contact, account or thread name), found verbatim and
  word-aligned in a message body (line breaks in the document are read as spaces);
- a phone number in a sentence about a call, matched to calls with that number (last ten
  digits).
Each quote or number goes with the stated time nearest to it in the same sentence. When the
sentence puts the record before or after the stated time ("after that call PETROV sent ..."),
the check tests that order instead of closeness.

Comparison. A stated time with no zone beside it is read in the zone the document states for all
its times, else in the record's phone's own zone (the importer's devices.timezone), never in the
offset a report printed. A phone the examiner said was in another zone is not compared. A record
inside the stated time, or within the case's tolerance of it, matches; otherwise the difference
is shown. Where the report printed a different offset than the phone's zone, the check also says
whether the stated time agrees with the printed clock instead: that is how a report's display
setting turns into a wrong time in a government document. A time
of day the clocks showed twice or never, on the day they changed, is compared with nothing, and
the row says why (clock_change).

A statement with no tied record shows the records the phones hold around it. Nothing here
says a record is or is not the one the document means; the expert decides that.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from typing import Literal

from core.audit.checks._common import fold_text, holds_quote, sentence_aligned
from core.enrich.local_time import epoch_note
from core.identity.aliases import KEY_MARK as ALIAS_MARK
from core.identity.aliases import key as alias_key
from core.identity.aliases import stored as stored_aliases
from core.ingest.govdoc import whole_paragraphs
from core.timeline.records import CaseRecords, Phone, Record, zone
from core.timeline.settings import Settings
from core.timeline.stated import StatedTime, quotes, sentences
from core.zones import stretches_cover

MAX_SHOWN = 4  # records shown per quote or number, nearest first
MAX_NEARBY = 6

# "unclear": a date (no clock time) with "after", "before", "following" or "prior" and its
# object beside it: the record may be inside that day or after it.
Relation = Literal["at", "after", "before", "sequence", "unclear"]
Status = Literal["inside", "within", "differs", "no_time", "no_zone"]
RowStatus = Literal[
    "differs", "order", "weekday", "apart", "unread", "absent", "denial", "times",
    "matches", "not_tied",
    "not_compared",
]  # fmt: skip

_CALL_WORDS = re.compile(r"\b(?:call|calls|called|calling|phoned|dialed|dialled|rang)\b", re.I)
# A number as the document wrote it, its area code's brackets included only when they close
# round three digits: the screen cites these words, so "(919) 928-2177" never shows as
# "919) 928-2177", and "(919-477-3625)" or "(+1 919...)" never takes in a stray bracket. Any
# spacing or dash after the bracket ("(919)-928-2177", "tel(919) 928-2177") is read as before.
_NUMBER = re.compile(
    r"(?:\(\d{3}\)[\s.\-]*\d[\d ().\-]{4,}"
    r"|(?<![\w])(?:(?<=\()(?!\d{3}\))|(?<!\())\+?\d[\d ().\-]{7,})\d(?![\w])"
)
_AFTER = re.compile(r"\b(?:after|afterwards?|later|then|following|subsequently|thereafter)\b", re.I)
# "prior" alone is an adjective ("the phone's prior user"); "prior to" orders
_BEFORE = re.compile(r"\b(?:before|earlier|prior\s+to|previously)\b", re.I)
# Order words that take no object ("PETROV then told REYES"): beside a date, they order the
# record among that day's events and leave its date as stated. "after", "before", "following"
# and "prior" take one ("after that call") and order the record against that event instead.
_BARE = re.compile(
    r"\b(?:then|later|afterwards?|subsequently|earlier|previously|thereafter)\b", re.I
)
_PREPOSITION = re.compile(r"\b(?:after|before|following|prior\s+to)\b", re.I)
# An object that points back at the stated time's own event ("after that call", "before this",
# "after which"): beside a clock time, the order is against that time.
_BACK = re.compile(r"\s+(?:that|this|those|these|which|it|then)\b", re.I)
# A relative clause speaks of another event ("the same person who had texted SUBJECT-2 a song
# two weeks earlier tried to call"): its words, to the next comma, are not read for order.
_RELATIVE = re.compile(r"\b(?<!after )(?<!before )(?:who|whom|whose|which)\b[^,;]*", re.I)
# A sentence about an absent record: the negation governs the named record itself, before it in
# its own clause ("no message saying 'x'", "did not send 'x'", "logged no calls from N"). A "no"
# after the record, in another clause, or in "no other" changes nothing (overseer, 2026-12-25).
_NOUN = r"(?:calls?|messages?|texts?|chats?|communications?|contacts?|records?)\b"
_NEGATION = re.compile(
    r"(?P<noun>\b(?:no|missing|lacks?|lacked)\s+(?!other\b|one\b)(?:(?!to\b)[\w'’-]+\s+){0,2}?"
    + _NOUN + ")"
    + r"|\b(?:(?:did|does|do|has|have|had|was|were|is|are)(?:\s+not|n['’]t)|never)\s+"
    r"(?:[\w'’-]+\s+)?(?:tell|told|send|sent|call|called|text|texted|message|messaged|write|"
    r"wrote|written|say|said|receive|received|log|logged|hold|held|show|shown|contain|"
    r"contained|include|included)\b",
    re.I,
)  # fmt: skip
# where a clause ends, going back from the record
_CLAUSE = re.compile(r"[.;:,]|\b(?:and|but|while|whereas|although|though)\b", re.I)
# Words after the negation that may open a clause of their own ("did not say who the money was
# for when he texted REYES 'x'") or a second verb ("with no messages left told REYES 'x'"): what
# the negation denies is then not read.
_LOOSE = re.compile(
    r"\b(?:when|after|before|until|once|because|since|if|who|whom|whoever|whose|what|where|why|how|"
    r"anyone)\b"
    r"|^(?!.*\bthat\b).*\b(?<!was )(?<!were )(?<!been )(?<!be )"
    r"(?:told|sent|called|texted|messaged|wrote|said)\b", re.I
)  # fmt: skip
# Words that turn a denial round or leave it open ("no messages except 'x'", "did not only tell",
# "no doubt the message 'x'", "did not send a photo with the message 'x'").
_TURNED = re.compile(
    r"\b(?:except|excepting|other\s+than|besides|apart\s+from|aside\s+from|but|only|just|merely|"
    r"simply|doubt|question|so|asked|replied|answered|wrote\s+back|"
    r"with\s+(?:the|a|an|his|her|their|this|that)\s+(?:message|text|words?|caption|note))\b", re.I
)  # fmt: skip
# Any other negation word in the sentence up to the record, or after it in the same part ("'x'
# was never sent", "'x', but the phone does not hold it"): the row says it holds one that is not
# read, and neither matches nor differs (overseer, 2026-12-25: word lists read 13 of 18 denials as
# "Matches").
_NOT_READ = re.compile(
    r"\b(?:no(?!\.)|not|cannot|never|none|nobody|nothing|nowhere|neither|nor|without|unable|"
    r"fail(?:s|ed|ing|ure)?|den(?:y|ies|ied|ying|ial)|refus(?:e|es|ed|ing|al)|lack(?:s|ed|ing)?|"
    r"missing|absent|absence)\b|\b\w+n['’]t\b", re.I
)  # fmt: skip
# where the part of the sentence that follows a record ends, for a denial and for a time word
_ENGLISH = re.compile(r"\(in English\b[^)]*\)", re.I)  # a message's words again, translated
_AFTER_IT = re.compile(r"[;]|[.](?=\s|$)|\band\b", re.I)


def _negated(plain: str, s0: int, pos: int, end: int, stop: int) -> tuple[bool, str]:
    """Whether the sentence plainly says the record at `pos` to `end` is absent (a negation before
    it, in its own clause, that governs it), and the negation word nearest before it, or after
    it, whether read or not. The "and" of
    "between A and B", and a comma just before the record ("SUBJECT-2's number, (919)
    888-7386", "no message from REYES, saying 'x'"), end no clause (fidelity thread, A13
    ¶15)."""
    seg = plain[s0:pos]
    seg = re.sub(r"(\bbetween\b[^.;:]*?)\band\b", lambda m: m.group(1) + "   ", seg, flags=re.I)
    seg = re.sub(
        r",(\s*(?:(?:saying|reading|stating|that\s+said)\s+)?[\"“”'‘’(]?\s*)$",
        r" \1",
        seg,
        flags=re.I,
    )
    ends = [m.end() for m in _CLAUSE.finditer(seg)]
    clause = seg[ends[-1] if ends else 0 :]
    denials = list(_NEGATION.finditer(clause))
    absent = (
        bool(denials)
        and not _LOOSE.search(clause[denials[-1].end() :])
        and not _TURNED.search(clause[denials[-1].start() :])
    )
    before = list(_NOT_READ.finditer(plain, s0, pos))
    if before:
        return absent, before[-1].group(0)
    after = _NOT_READ.search(_tail(plain, end, stop))
    return absent, after.group(0) if after else ""


def _tail(plain: str, end: int, stop: int) -> str:
    """The rest of the sentence after a record, up to an "and" or a semicolon."""
    rest = _ENGLISH.sub("|", plain[end:stop])
    cut = _AFTER_IT.search(rest)
    return rest[: cut.start()] if cut else rest


# The order word whose object is the date itself, where the date does not take it into an
# open end ("following March 1, 2026"; "after", "before" and "prior to" are read as open ends).
_OF_DATE = re.compile(r"\bfollowing\s+$", re.I)
_OPEN_WORD = re.compile(r"^(?:on or )?(after|before|prior to)\b", re.I)
# A distance the sentence gives ("two weeks later", "3 days before"): Mabillon does not read it.
_SPAN = (
    r"\b(?:\d+|an?|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|several|"
    r"few|some|many)\s+(?:minutes?|hours?|days?|weeks?|fortnights?|months?|years?)"
)
# "later that month", "earlier in March", "weeks later" and "some time later" give one too.
_LONG = r"(?:weeks?|months?|years?|spring|summer|fall|autumn|winter)"
_MONTH = (
    r"(?:january|february|march|april|may|june|july|august|september|october|november|december|"
    r"(?:jan|feb|mar|apr|jun|jul|aug|sept?|oct|nov|dec)\b\.?)"
)
_DISTANCE = re.compile(
    _SPAN + r"\s+(?:later|earlier|after(?:wards?)?|before|prior)\b"
    r"|\b(?:minutes|hours|days|weeks|months|years|some\s?time|a\s+while|much|long)\s+"
    r"(?:later|earlier|after(?:wards?)?|before)\b"
    r"|\b(?:later|earlier)\s+(?:(?:in|during)\s+)?(?:(?:that|this|the)\s+(?:same\s+)?" + _LONG
    + r"|(?:in|during)\s+(?:" + _MONTH + r"|\d{4}))\b"
    r"|\blater\s+(?:date|time|day|point|occasion)\b"
    r"|\b(?:that|the)\s+same\s+" + _LONG + r"\b|\bthat\s+(?:week|month|year)\b"
    r"|\b(?:minutes|hours|days|weeks|months|years)\s+(?:that|which)\s+followed\b"
    r"|" + _SPAN + r"\s+on\b", re.I
)  # fmt: skip
# Any other words about time beside a record ("later the next day", "17 nights later", "two hours
# after his arrest at 5:40 p.m.", "'x' two days later"): they may move the record off the stated
# time, so the row says it does not read them and neither matches nor differs. A list of the
# distances it does read cannot be whole (review of #394, 2026-12-25).
_PART = r"(?:day|morning|afternoon|evening|night)"
_WEEKDAY = r"(?:(?:Mon|Tues|Wednes|Thurs|Fri|Satur|Sun)day)"
_TIME_WORDS = re.compile(
    r"\b(?i:(?:[\w-]+\s+)?(?:seconds|minutes?|mins?|hours?|hrs?|days|mornings|afternoons|evenings|"
    r"nights|weeks?|wks?|weekends?|fortnights?|months?|years?|yrs?))\b"
    r"|\b(?i:(?:next|following|previous|prior|preceding|other|another|an?|one|each|every|last|"
    r"later)\s+" + _PART + r"|" + _PART + r"\s+(?:after|before|later|earlier|prior|following))\b"
    r"|\b(?i:tomorrow|yesterday|ago|since|eventually|ultimately|finally|soon|sometime|recently|meanwhile|in\s+due\s+course|in\s+the\s+end|"
    r"(?:later|earlier),?\s+(?:in|during|on|at)\s+\w+(?:\s+\w+)?)\b"
    r"|\b" + _WEEKDAY + r"s?\b"
    r"|\b(?:January|February|March|April|May|June|July|August|September|October|November|"
    r"December)\b"
)  # fmt: skip
# Words about time that leave a record where the date puts it: that day, a part of it, a length.
_SAME_TIME = re.compile(
    r"\b(?:that|the\s+same|this)\s+(?:same\s+)?(?:day|date|morning|afternoon|evening|night|hour|"
    r"minute|time)\b(?!\s+(?:after|before))"
    r"|\b(?:in|during)\s+the\s+(?:[\w-]+\s+)?(?:morning|afternoon|evening|night(?:time)?)"
    r"(?:\s+hours)?\s+(?:of|on)\b"
    r"|\b(?:early|late|small)(?:\s+(?:morning|evening|night))?\s+hours\b"
    r"|\b(?:last(?:ing|ed)|of|for)\s+(?:about\s+|approximately\s+|over\s+|"
    r"under\s+|nearly\s+)?[\w.]+\s+(?:seconds?|minutes?|hours?)"
    r"(?:(?:\s+and|,)?\s+[\w.]+\s+(?:seconds?|minutes?))?\b"
    r"|\b[\w.]+-(?:second|minute|hour)\b(?:-long)?", re.I
)  # fmt: skip


def _time_words(cut: str, s0: int, pos: int, end: int, stop: int) -> str:
    """The first words about time beside the record that are not read, or "". `cut` has the
    quotes blanked and each stated time as "|", so words that a date or the record parts are
    never printed as one phrase."""
    # the stated time may stand after the record: every word up to the part's end is read
    region = _SAME_TIME.sub(
        lambda m: "," * len(m.group(0)), cut[s0:pos] + "|" + _tail(cut, end, stop)
    )
    m = _TIME_WORDS.search(region)
    return " ".join(m.group(0).split()) if m else ""


# A distance just before a date that leaves one end open ("Two days after March 16, 2026"):
# the open end is read, the distance is not.
_SPAN_END = re.compile(_SPAN + r"\s+$", re.I)


# A text the tool prints, as segments: (text, True) is source text (a message's words, a call's
# party, a raw time the report printed) that the renderer cites; (text, False) is the tool's own.
Parts = tuple[tuple[str, bool], ...]


def joined(parts: Parts, cite: Callable[[str], str] = str, own: Callable[[str], str] = str) -> str:
    """The text, with each source segment passed through `cite` and the rest through `own`."""
    return "".join(cite(t) if src else own(t) for t, src in parts)


@dataclass(frozen=True)
class Compared:
    record: Record
    status: Status
    delta_s: float | None  # signed: negative = before the stated time; 0 = inside
    zone: str | None  # the zone the stated time was read in for this record
    printed_parts: Parts = ()  # the note on the report's printed clock, when there is one
    order_conflict: bool = False

    @property
    def printed_note(self) -> str | None:
        return joined(self.printed_parts) or None


@dataclass(frozen=True)
class Link:
    how: Literal["quote", "number"]
    words: str  # the quoted words, or the number as the document wrote it
    relation: Relation
    shown: tuple[Compared, ...]  # nearest first
    total: int  # records found
    # the sentence gives a distance from the stated time ("two weeks later") that is not read
    distance: bool = False
    word: str = ""  # with "unclear": the order word as the document wrote it (cited)
    times: str = ""  # words about time beside it that are not read (cited)
    negated: bool = False  # the sentence says this record is absent ("no message saying 'x'")
    denial: str = ""  # a negation word by the record, as the document wrote it (cited)

    @property
    def ok(self) -> bool:
        return any(c.status in ("inside", "within") for c in self.shown)


@dataclass(frozen=True)
class TimelineRow:
    stated: StatedTime
    status: RowStatus
    summary: str  # one plain sentence in the tool's own words
    zone_label: str  # how the stated time was read
    start_utc: datetime | None  # for ordering; None when not compared
    links: tuple[Link, ...] = ()
    nearby: tuple[Compared, ...] = ()  # moments with no tied record: records around it
    nearby_total: int = 0
    counts: tuple[tuple[str, str, int], ...] = ()  # days and ranges: (phone, app, records)
    notes: tuple[str, ...] = field(default_factory=tuple)
    note_parts: tuple[Parts, ...] = ()  # each note in `notes`, as segments (same order)
    # phones whose own zone is missing or unusable, by label: source text, so the renderer cites
    # each one (zoneless_note) rather than printing it inside a note in the tool's own words
    zoneless: tuple[str, ...] = ()
    # the summary as segments: the tied record it names (`label_parts`) is source text, so the
    # renderer cites it rather than printing a message's words as the tool's own
    summary_parts: Parts = ()
    # phones that recorded more than one zone or a change, by label (cited, as `zoneless`):
    # they state zones, so `zoneless_note` would not be true of them (fidelity thread on #336)
    zone_changed: tuple[str, ...] = ()
    # what else is known of the phones' zones, by label: (Phone.zone_state, labels), for zone_note
    zone_states: tuple[tuple[str, tuple[str, ...]], ...] = ()

    def __post_init__(self) -> None:
        # The segments are the text the renderer prints: any drift from `summary` or `notes`
        # would print other words than the row holds, so a mismatch stops here (Claude review).
        if self.summary_parts and joined(self.summary_parts) != self.summary:
            raise ValueError("TimelineRow: summary_parts do not spell the summary")
        if self.note_parts and tuple(joined(p) for p in self.note_parts) != self.notes:
            raise ValueError("TimelineRow: note_parts do not spell the notes")


def changed_zone_note(labels: tuple[str, ...], cite: Callable[[str], str]) -> str:
    """The note for phones that recorded more than one time zone or a change of zone (core.zones
    recorded_spans), each label passed through `cite`."""
    one = len(labels) == 1
    their = "its" if one else "their"
    return (
        f"{', '.join(cite(x) for x in labels)} recorded more than one time zone or a change of "
        f"zone, so {their} times are not placed in one zone and {their} records are not compared "
        "here."
    )


def zoneless_note(labels: tuple[str, ...], cite: Callable[[str], str]) -> str:
    """The note for phones that state no usable zone, each label passed through `cite`."""
    one = len(labels) == 1
    return (
        f"{', '.join(cite(x) for x in labels)} {'does' if one else 'do'} not state "
        f"{'its' if one else 'their'} time zone, so {'its' if one else 'their'} records are not "
        "compared here."
    )


def zone_note(state: str, labels: tuple[str, ...], cite: Callable[[str], str]) -> str:
    """The note for phones with one Phone.zone_state, each label passed through `cite`."""
    one = len(labels) == 1
    who, its = ", ".join(cite(x) for x in labels), "its" if one else "their"
    if state == "denied":
        head = (
            f"The answer about {who} was that the phone was in another time zone than its file"
            " states"
            if one
            else f"The answers about {who} were that the phones were in another time zone than"
            " their files state"
        )
        return f"{head}, so {its} records are not compared here."
    if state == "unread":
        return (
            f"{who} {'states' if one else 'state'} {its} time zone in words Mabillon does not"
            f" read, so {its} records are not compared here."
        )
    files, kept = ("file", "the phone kept it") if one else ("files", "the phones kept them")
    return (
        f"Only the {files} of {who} {'states its time zone' if one else 'state their time zones'},"
        f" and nobody has confirmed {kept} on this date, so this comparison may be in the wrong"
        " zone."
    )


# ---------------------------------------------------------------- arithmetic


def fmt_delta(seconds: float) -> str:
    s = int(round(abs(seconds)))
    if s < 60:
        return f"{s} s"
    d, rem = divmod(s, 86400)
    h, rem = divmod(rem, 3600)
    m = rem // 60
    parts = [f"{d} day{'s' if d != 1 else ''}" if d else "", f"{h} h" if h else "",
             f"{m} min" if m and not d else ""]  # fmt: skip
    return " ".join(p for p in parts if p) or "under a minute"


def window_utc(st: StatedTime, tz: str) -> tuple[datetime | None, datetime | None]:
    """The stated wall-clock range [start, end) in tz, as UTC. An open side is None."""
    z = zone(tz)
    if z is None:
        raise ValueError(f"unknown time zone {tz!r}")
    conv = [None if t is None else t.replace(tzinfo=z).astimezone(UTC) for t in (st.start, st.end)]
    return conv[0], conv[1]


def _came(t: datetime, tz: str) -> int:
    """How often the clocks in tz showed this wall-clock time: once, twice when they were set back
    over it, never when they were set forward over it."""
    z = zone(tz)
    each = {t.replace(tzinfo=z, fold=f).astimezone(UTC) for f in (0, 1)}
    return sum(x.astimezone(z).replace(tzinfo=None) == t for x in each)


def clock_change(st: StatedTime, zones: Iterable[str]) -> str:
    """Why a stated time of day is no one time: the clocks changed over it in the zone it is read
    in, or in one of the phones' own zones when the document names none. "" when it is one time.
    A day is never in doubt: it runs from its first midnight to the next day's."""
    for tz in [st.zone] if st.zone else sorted(zones):
        came = {_came(t, tz) for t in st.clock} - {1}
        if came:
            return (
                f"the clocks in {tz} were set back that day, so this time came twice and the "
                "document does not say which one it means"
                if max(came) == 2
                else f"the clocks in {tz} were set forward that day and never showed this time"
            )
    return ""


def _distance(t: datetime, start: datetime | None, end: datetime | None) -> float:
    """Signed seconds from the range [start, end): 0 inside, negative before, positive after."""
    if start is not None and t < start:
        return -(start - t).total_seconds()
    if end is not None and t >= end:
        return (t - end).total_seconds()  # end is exclusive
    return 0.0


def _naive_distance(t: datetime, st: StatedTime) -> float:
    if st.start is not None and t < st.start:
        return -(st.start - t).total_seconds()
    if st.end is not None and t >= st.end:
        return (t - st.end).total_seconds()
    return 0.0


def compare(st: StatedTime, rec: Record, tol_s: float, relation: Relation = "at") -> Compared:
    tz = st.zone or rec.placing
    if rec.ts_utc is None:
        return Compared(rec, "no_time", None, tz)
    if tz is None or zone(tz) is None:
        return Compared(rec, "no_zone", None, None)
    start, end = window_utc(st, tz)
    d = _distance(rec.ts_utc, start, end)
    status: Status = "inside" if d == 0 else "within" if abs(d) <= tol_s else "differs"
    note: Parts = ()
    loc = rec.local()
    if st.zone is None and rec.offset_min is not None and loc is not None:
        own = loc.utcoffset()
        printed = timedelta(minutes=rec.offset_min)
        if own is not None and own != printed:
            wall = (rec.ts_utc + printed).replace(tzinfo=None)
            pd = _naive_distance(wall, st)
            off = _offset_str(rec.offset_min)
            # the source's own printed value, cited; with none kept, the tool's reading of it
            raw = (str(rec.ts_raw), True) if rec.ts_raw else (f"{wall:%Y-%m-%d %H:%M:%S}", False)
            said = epoch_note(rec.ts_raw, rec.ts_utc)
            if status == "differs" and abs(pd) <= tol_s:
                note = (
                    ("The stated time agrees with the clock the report printed (", False), raw,
                    (f"{said}, UTC{off}), not with the phone's own zone ({rec.tz}).", False),
                )  # fmt: skip
            elif status != "differs" and abs(pd) > tol_s:
                note = (
                    ("The report printed ", False), raw,
                    (f"{said} (UTC{off}); in the phone's own zone ({rec.tz}) it is"
                     f" {rec.when()}.", False),
                )  # fmt: skip
    conflict = False
    if relation == "after":
        conflict = start is not None and rec.ts_utc < start - timedelta(seconds=tol_s)
    elif relation == "before":
        conflict = end is not None and rec.ts_utc >= end + timedelta(seconds=tol_s)
    return Compared(rec, status, d, tz, note, conflict)


def _offset_str(minutes: int) -> str:
    sign = "-" if minutes < 0 else "+"
    h, m = divmod(abs(minutes), 60)
    return f"{sign}{h:02d}:{m:02d}"


# ---------------------------------------------------------------- tying records to a statement


def _names(data: CaseRecords) -> set[str]:
    """Names a quote may just be (a contact, an account's display name, a thread title, a
    person or another name the expert gave them)."""
    out: set[str] = set()
    for sql in (
        "SELECT name FROM contacts WHERE name IS NOT NULL",
        "SELECT display_name FROM accounts WHERE display_name IS NOT NULL",
        "SELECT identifier FROM accounts",
        "SELECT title FROM threads WHERE title IS NOT NULL",
        "SELECT name FROM persons",
    ):
        out |= {_name(r[0]) for r in data.conn.execute(sql) if r[0]}
    for a in stored_aliases(data.conn):  # a person's other names (#181), also by alias key
        out |= {_name(a.alias), ALIAS_MARK + alias_key(a.alias)}
    return out


def _name(text: str) -> str:
    return fold_text(text).strip().casefold()


def _is_name(words: str, names: set[str]) -> bool:
    """True when the quoted words are one of `names`, or an alias in another spelling the alias
    matcher reads alike ("Big Owen" for "Big-Owen"; Codex on #186)."""
    return _name(words) in names or ALIAS_MARK + alias_key(words) in names


def _relation(
    between: str, lead: str, raw: str, quote_after: bool, moment: bool = True
) -> tuple[Relation, bool, str]:
    """How the sentence places the record against its stated time, and whether it gives a
    distance Mabillon does not read. `between` holds the words between the stated time and the
    record's quote or number, `lead` the sentence's words before the stated time, `raw` the
    stated time as written. Words in quotes are blanked by the caller; words of a relative
    clause are not read.

    A date with only an order word that takes no object ("On March 1, 2026, PETROV then told
    REYES") still dates the record: it reads as "at" (page review, 2026-12-25). "after",
    "before", "following" or "prior to" with an object of its own ("before he drove home"),
    beside a date or a clock time, or before a date ("After his arrest on March 1, 2026"), may
    order the record against another event: "unclear", which the row neither matches by order
    nor flags (overseer, 2026-12-25). Beside a clock time, an object that points back at the
    time's event ("after that call") orders the record against the time, as does a word that
    takes no object."""
    # a relative clause that runs on to the record may be the record's own ("the man who two
    # weeks later sent 'x'") or not ("the same person who had texted SUBJECT-2 a song two weeks
    # earlier tried to call"): its order words leave the record's time unclear
    own_clause = None
    for m in _RELATIVE.finditer(between):
        if m.end() == len(between):
            own_clause = _AFTER.search(m.group(0)) or _BEFORE.search(m.group(0))
    between, lead = _RELATIVE.sub(" ", between), _RELATIVE.sub(" ", lead)
    rel, far, said = _order(between, lead, raw, quote_after, moment)
    if rel == "at" and not far and own_clause:
        return "unclear", False, own_clause.group(0)
    return rel, far, said


def _order(
    between: str, lead: str, raw: str, quote_after: bool, moment: bool
) -> tuple[Relation, bool, str]:
    """`_relation` once relative clauses are taken out."""
    distance = bool(_DISTANCE.search(between))
    after, before = bool(_AFTER.search(between)), bool(_BEFORE.search(between))
    opened = _OPEN_WORD.match(raw)
    if opened and _SPAN_END.search(lead):  # "Two days after March 16, 2026": the open end is read
        return "at", True, ""
    if not after and not before:
        if distance:  # "the same month", "two weeks on"
            return "at", True, ""
        if not opened and _OF_DATE.search(
            lead
        ):  # "following March 1, 2026": after it, by how much?
            return "after", True, ""
        prep = _PREPOSITION.search(lead) if quote_after else None
        if prep:
            return "unclear", False, prep.group(0)
        return "at", False, ""
    if after and before:
        return "sequence", distance, ""
    prep = _PREPOSITION.search(between)
    if prep and not (moment and _BACK.match(between, prep.end())):
        return "unclear", distance, prep.group(0)
    if not moment and not distance and quote_after and _BARE.search(between):
        return "at", False, ""
    # "At 10:05 p.m. ... after that call PETROV sent 'x'": the record comes after the time.
    return ("after" if after == quote_after else "before"), distance, ""


def _digits(s: str) -> str:
    return re.sub(r"\D", "", s)


def _nearest(stated: list[StatedTime], pos: int, text: str) -> StatedTime | None:
    """The stated time nearest to a quote or a number. Where the sentence may be two ("met JONES in
    Tenn. SMITH wrote ..."), one stated in the same part goes first."""
    s, e = next((x for x in sentences(text, cut_in_doubt=True) if x[0] <= pos < x[1]), (0, 0))
    stated = [st for st in stated if s <= st.start_i < e] or stated
    best = None
    for st in stated:
        d = min(abs(pos - st.start_i), abs(pos - st.end_i))
        if best is None or d < best[0]:
            best = (d, st)
    return None if best is None else best[1]


def _rank(found: list[Record], st: StatedTime, tol_s: float, rel: Relation) -> list[Compared]:
    comps = [compare(st, r, tol_s, rel) for r in found]
    return sorted(
        comps,
        key=lambda c: (c.delta_s is None, abs(c.delta_s or 0), c.record.source_id, c.record.id),
    )


def tie_records(
    data: CaseRecords, stated: list[StatedTime], texts: dict[str, str], tol_s: float
) -> dict[str, list[Link]]:
    """Links for each stated time id, from the quotes and phone numbers of its sentence."""
    names = _names(data)
    links: dict[str, list[Link]] = {}
    by_sentence: dict[tuple[str, int], list[StatedTime]] = {}
    for st in stated:
        if st.compared:
            by_sentence.setdefault((st.paragraph_id, st.sentence_start), []).append(st)
    messages = [r for r in data.records if r.kind == "message"]
    folded = [fold_text(r.what) for r in messages]  # the marks as the audit's checks read them
    calls = [r for r in data.records if r.kind == "call"]

    def holding(words: str, holds: Callable[[str, str], bool]) -> list[Record]:
        want = fold_text(words)
        return [
            r
            for r, text in zip(messages, folded, strict=True)
            if want in text and holds(words, r.what)
        ]

    for (pid, s0), group in by_sentence.items():
        text = texts[pid]
        # the words of every quote blanked, so a quoted "see you after work" is no order word
        plain = text
        for q in quotes(text):
            plain = plain[: q.start] + " " * (q.end - q.start) + plain[q.end :]
        sentence = group[0].sentence
        # for the absence check, a date's comma ends no clause ("logged no calls on July 26,
        # 2024 from N")
        flat = cut = plain
        for x in group:
            flat = flat[: x.start_i] + " " * (x.end_i - x.start_i) + flat[x.end_i :]
            cut = cut[: x.start_i] + "|" * (x.end_i - x.start_i) + cut[x.end_i :]
        s1 = s0 + len(sentence)
        for q in quotes(text):
            if not (s0 <= q.start < s1):
                continue
            words = q.text
            if len(words.split()) < 2 or _is_name(words, names):
                continue
            st = _nearest(group, q.start, text)
            if st is None:
                continue
            found = holding(words, holds_quote)
            if not found and re.search(r"\w[.,]$", words):
                # a sentence's own full stop or comma goes inside the closing mark: the words
                # without it, where they end a sentence or a clause of the message too
                found = holding(words[:-1], sentence_aligned)
                words = words[:-1] if found else words
            gap = plain[st.end_i : q.start] if q.start > st.start_i else plain[q.end : st.start_i]
            rel, far, said = _relation(
                gap, plain[s0 : st.start_i], st.raw, q.start > st.start_i, st.kind == "moment"
            )
            ranked = _rank(found, st, tol_s, rel)
            links.setdefault(st.id, []).append(
                Link(
                    "quote",
                    words,
                    rel,
                    tuple(ranked[:MAX_SHOWN]),
                    len(found),
                    far,
                    said,
                    "" if far else _time_words(cut, s0, q.start, q.end, s1),
                    *_negated(flat, s0, q.start, q.end, s1),
                )  # fmt: skip
            )
        if not _CALL_WORDS.search(sentence):
            continue
        quoted = [(q.start, q.end) for q in quotes(text)]
        for m in _NUMBER.finditer(text, s0, s1):
            if any(a <= m.start() < b for a, b in quoted):
                continue
            digits = _digits(m.group(0))
            if len(digits) < 10:
                continue
            tail = digits[-10:]
            found = [r for r in calls if _call_has(r, tail)]
            st = _nearest(group, m.start(), text)
            if st is None:
                continue
            gap = (
                plain[st.end_i : m.start()]
                if m.start() > st.start_i
                else plain[m.end() : st.start_i]
            )
            rel, far, said = _relation(
                gap, plain[s0 : st.start_i], st.raw, m.start() > st.start_i, st.kind == "moment"
            )
            ranked = _rank(found, st, tol_s, rel)
            links.setdefault(st.id, []).append(
                Link(
                    "number",
                    " ".join(m.group(0).split()),
                    rel,
                    tuple(ranked[:MAX_SHOWN]),
                    len(found),
                    far,
                    said,
                    "" if far else _time_words(cut, s0, m.start(), m.end(), s1),
                    *_negated(flat, s0, m.start(), m.end(), s1),
                )  # fmt: skip
            )
    return links


def _call_has(rec: Record, tail: str) -> bool:
    return any(_digits(x).endswith(tail) for x in rec.parties)


# ---------------------------------------------------------------- rows


def _zone_label(st: StatedTime, data: CaseRecords) -> str:
    if st.zone is not None:
        every = " for all its times" if st.zone_of_document else ""
        return f"{st.zone_words}, as the document states{every}"
    shared = data.shared_zone()
    if shared:
        return f"{shared}, the phones' own zone (the document names none)"
    return "each phone's own zone (the document names none)"


def _sort_key(st: StatedTime, data: CaseRecords) -> datetime | None:
    if not st.compared:
        return None
    tz = st.zone or data.shared_zone() or "UTC"
    start, end = window_utc(st, tz)
    return start or end


def _candidates(data: CaseRecords, st: StatedTime, tol_s: float) -> list[Record]:
    """Timed records that could be within tol_s of the stated time, in any phone's zone."""
    pad = timedelta(seconds=tol_s)
    seen: dict[str, Record] = {}
    for tz in {st.zone} if st.zone else data.zones():
        start, end = window_utc(st, tz)
        for r in data.between(None if start is None else start - pad,
                              None if end is None else end + pad):  # fmt: skip
            seen[r.id] = r
    return list(seen.values())


def _around(data: CaseRecords, st: StatedTime, tol_s: float) -> tuple[list[Compared], int]:
    comps = []
    for r in _candidates(data, st, tol_s):
        c = compare(st, r, tol_s)
        if c.status in ("inside", "within"):
            comps.append(c)
    comps.sort(key=lambda c: (abs(c.delta_s or 0), c.record.source_id, c.record.id))
    return comps[:MAX_NEARBY], len(comps)


def _counts(data: CaseRecords, st: StatedTime) -> list[tuple[str, str, int]]:
    """Records inside the stated days on each phone and app, each phone in its own zone."""
    tally: dict[tuple[str, str], int] = {}
    for tz in {st.zone} if st.zone else data.zones():
        start, end = window_utc(st, tz)
        for r in data.between(start, end):
            if (st.zone or r.placing) != tz or (end is not None and r.ts_utc == end):
                continue  # another phone's zone, or exactly at the exclusive end
            k = (data.phone(r.source_id).name, "Calls" if r.kind == "call" else r.app)
            tally[k] = tally.get(k, 0) + 1
    return [(p, a, n) for (p, a), n in sorted(tally.items())]


def _row(st: StatedTime, data: CaseRecords, links: list[Link], s: Settings) -> TimelineRow:
    tol_s = s.tolerance_min * 60
    zone_label = _zone_label(st, data)
    notes: list[str] = []
    cited_notes: dict[str, Parts] = {}  # a note that holds the document's own word
    if st.weekday_note:
        notes.append(st.weekday_note)
    if st.on_or_about:
        notes.append('The document says "on or about"; it is compared as that day.')
    if st.approx:
        notes.append("The document gives an approximate time; it is read as 8 minutes either side.")
    if not st.compared:
        what = st.note or "not read"
        if st.readings:
            what += " (" + " or ".join(f"{d:%B} {d.day}, {d.year}" for d in st.readings) + ")"
        if st.weekday_ok is False:  # the weekday stays flagged; why it is not compared is a note
            notes = [f"Not compared: {what}.", *(n for n in notes if n != st.weekday_note)]
            return TimelineRow(st, "weekday", st.weekday_note or "", "", None,
                               notes=tuple(notes),
                               note_parts=tuple(((n, False),) for n in notes))  # fmt: skip
        return TimelineRow(st, "not_compared", f"Not compared: {what}.", "", None,
                           notes=tuple(notes),
                           note_parts=tuple(((n, False),) for n in notes))  # fmt: skip
    if st.kind == "open":
        notes.append("One end of this range is open; only the stated end is compared.")
    # a phone whose own zone is missing or unusable: name it (comparing the number of distinct
    # zones with the number of phones said this of two phones that share one zone)
    unplaced = [p for p in data.phones.values() if not p.placing or zone(p.placing) is None]
    zoneless = tuple(p.label for p in unplaced if not p.changed_zone and not p.zone_state)
    zone_changed = tuple(p.label for p in unplaced if p.changed_zone)
    if st.zone is not None:  # the stated zone is used; the phones' own zones do not matter
        zoneless = zone_changed = ()
    states = [] if st.zone is not None else [
        (state, tuple(p.label for p in unplaced if p.zone_state == state))
        for state in ("denied", "unread")
    ]  # fmt: skip

    key = _sort_key(st, data)
    tol = f"{s.tolerance_min} min"
    # a record beside a negation, or words about time, not read is never said to match or differ
    plain = [lk for lk in links if not lk.denial and not lk.times]
    flagged = [c for lk in plain for c in lk.shown if c.order_conflict]
    at_links = [lk for lk in plain if lk.relation == "at"]
    differs = [
        lk
        for lk in at_links
        if lk.total and not lk.ok and _timed(lk) and (st.kind == "open" or not lk.distance)
    ]
    # an order the records keep, but none of them at the stated time: never "matches" (page
    # review, 2026-12-25: a message 16 days off read "in the order it states")
    # nor where the sentence gives a distance from that time ("two weeks later"): it is not read
    apart = [
        lk
        for lk in plain
        if (lk.relation != "at" or lk.distance)
        and lk.total
        and _timed(lk)
        and (lk.distance or not lk.ok)
    ]
    weekday_bad = st.weekday_ok is False
    # a sentence about absent records ("logged no calls from (919) 916-3476 on July 26, 2024"):
    # a record it names neither matches nor contradicts it; the records stay listed
    absent = bool(links) and all(lk.negated for lk in links)
    held = [] if absent else [lk for lk in links if lk not in plain and lk.total and _timed(lk)]
    held.sort(key=lambda lk: not lk.denial)  # a negation is named first
    not_read = _not_read_parts(held[0]) if held else ()
    if not_read and weekday_bad:
        notes.append(joined(not_read))
        cited_notes[notes[-1]] = not_read
    if absent:
        if weekday_bad:  # the weekday stays flagged; the absence is said in a note
            notes.append(
                "The sentence speaks of records that are absent; Mabillon lists the records it"
                " names and does not check an absence."
            )

    parts: Parts = ()
    if differs:
        lk = min(
            differs, key=lambda x: min(abs(c.delta_s) for c in x.shown if c.delta_s is not None)
        )
        best = next(c for c in lk.shown if c.delta_s is not None)
        side = "before" if (best.delta_s or 0) < 0 else "after"
        if any(x.ok for x in links):  # another record the sentence names is at the time
            parts = (
                ("Of the records the sentence names, ", False), *label_parts(lk),
                (f" is not within {tol} of the stated time: the nearest is"
                 f" {fmt_delta(best.delta_s or 0)} {side} it ({best.record.when()}).", False),
            )  # fmt: skip
        else:
            parts = (
                (f"No record the sentence names is within {tol} of the stated time. The nearest, ",
                 False),
                *label_parts(lk),
                (f", is {fmt_delta(best.delta_s or 0)} {side} it ({best.record.when()}).", False),
            )  # fmt: skip
        summary = joined(parts)
        status: RowStatus = "differs"
    elif flagged:
        c = flagged[0]
        lk = next(x for x in links if c in x.shown)
        want = "after" if lk.relation == "after" else "before"
        side = "before" if (c.delta_s or 0) < 0 else "after"
        parts = (
            ("The document places ", False),
            *label_parts(lk),
            (f" {want} the stated time; the record is {fmt_delta(c.delta_s or 0)} {side} it"
             f" ({c.record.when()}).", False),
        )  # fmt: skip
        summary = joined(parts)
        status = "order"
    elif weekday_bad:
        summary = st.weekday_note or "The weekday does not match the date."
        status = "weekday"
    elif not_read:
        parts = not_read
        summary = joined(parts)
        status = "denial" if held[0].denial else "times"
    elif apart:
        lk = apart[0]
        best = next(c for c in lk.shown if c.delta_s is not None)
        side = "before" if (best.delta_s or 0) < 0 else "after"
        off = f"{fmt_delta(best.delta_s or 0)} {side} it"
        where = "within the stated time" if best.status in ("inside", "within") else off
        when = best.record.when()
        unread = (
            " The sentence also gives a distance Mabillon does not read." if lk.distance else ""
        )
        if lk.relation == "unclear":
            thing = "message" if lk.how == "quote" else "call"
            what = "time" if st.kind == "moment" else "date"
            parts = (
                ('The sentence uses the word "', False), (lk.word, True),
                (f'" with the {what}, so Mabillon cannot tell whether the {what} is the {thing}\'s'
                 f" own. The record is {where} ({when}).{unread}", False),
            )  # fmt: skip
        elif lk.relation == "sequence":  # words of both orders: no order is read
            parts = (
                ("The sentence orders ", False), *label_parts(lk),
                (" both before and after the stated time, so Mabillon reads no order; the record"
                 f" is {where} ({when}).{unread}", False),
            )  # fmt: skip
        elif lk.relation == "at":  # a distance before an open end
            parts = (
                ("The sentence gives a distance from the stated time that Mabillon does not read;"
                 f" the record is {where} ({when}).", False),
            )  # fmt: skip
        elif lk.distance:
            parts = (
                ("The document places ", False), *label_parts(lk),
                (f" {lk.relation} the stated time by a distance Mabillon does not read; the record"
                 f" is {where} ({when}).", False),
            )  # fmt: skip
        else:
            parts = (
                ("The document places ", False), *label_parts(lk),
                (f" {lk.relation} the stated time, and the record is {off} ({when}): in that"
                 " order, but not at the stated time.", False),
            )  # fmt: skip
        summary = joined(parts)
        status = "unread" if where == "within the stated time" else "apart"
    elif absent:
        summary = (
            "The sentence speaks of records that are absent; Mabillon lists the records it names"
            " and does not check an absence."
        )
        status = "absent"
    elif any(lk.ok for lk in plain):
        # no word on order: the order is against events the records do not time
        summary = "Records the sentence names are at the stated time (within " + tol + ")."
        status = "matches"
    else:
        status = "not_tied"
        if links and not any(lk.total for lk in links):
            summary = "No message holds the quoted words verbatim, and no call has the number."
            if all(lk.how == "quote" for lk in links):
                summary = "No message holds the quoted words verbatim."
            elif all(lk.how == "number" for lk in links):
                summary = "No call in the case has this number."
        elif links:
            summary = "The records the sentence names have no usable time or phone zone."
        else:
            summary = "The sentence names no quoted words or call number to tie a record to it."

    nearby: list[Compared] = []
    nearby_total = 0
    counts: list[tuple[str, str, int]] = []
    if status == "not_tied":
        if st.kind == "moment":
            nearby, nearby_total = _around(data, st, tol_s)
            # a phone with no zone to read the time in was not searched: no count speaks for it
            left_out = len(unplaced) if st.zone is None else 0
            if left_out < len(data.phones):
                phones = "phones compared" if left_out else "phones"
                summary += (
                    f" The {phones} hold {nearby_total} record{'s' if nearby_total != 1 else ''} "
                    f"within {tol} of it."
                )
        else:
            counts = _counts(data, st)
    # the notes so far are the tool's own; each keeps its place beside the printed-time ones
    note_parts: list[Parts] = [cited_notes.get(n, ((n, False),)) for n in notes]
    for lk in links:
        for c in lk.shown:
            if c.printed_note and c.printed_note not in notes:
                notes.append(c.printed_note)
                note_parts.append(c.printed_parts)
    if st.zone is None:  # said only where a record of such a phone was compared
        used = {c.record.source_id for lk in links for c in lk.shown if c.delta_s is not None}
        used |= {c.record.source_id for c in nearby}
        open_ = tuple(
            p.label
            for p in data.phones.values()
            if p.source_id in used and p.zone_state == "open" and not _own_records_cover(p, st)
        )
        states.append(("open", open_))
    return TimelineRow(
        st, status, summary, zone_label, key, tuple(links), tuple(nearby), nearby_total,
        tuple(counts), tuple(notes), tuple(note_parts), zoneless, parts, zone_changed,
        tuple((state, labels) for state, labels in states if labels),
    )  # fmt: skip


def _own_records_cover(p: Phone, st: StatedTime) -> bool:
    """Whether the phone's own dated zone records cover the stated time (as for the phone-zone
    hold): then more than its file's one word stands for the zone."""
    start, end = window_utc(st, p.placing or "UTC")
    return start is not None and end is not None and stretches_cover(p.covered, start, end)


def _timed(lk: Link) -> bool:
    return any(c.delta_s is not None for c in lk.shown)


def _not_read_parts(lk: Link) -> Parts:
    """What a row says of a record beside a negation, or words about time, Mabillon does not
    read: where the record is."""
    best = next(c for c in lk.shown if c.delta_s is not None)
    side = "before" if (best.delta_s or 0) < 0 else "after"
    inside = best.status in ("inside", "within")
    where = "within the stated time" if inside else f"{fmt_delta(best.delta_s or 0)} {side} it"
    if lk.denial:
        why: Parts = (
            ('The sentence uses the word "', False), (lk.denial, True),
            ('", and Mabillon does not read what it denies, so ', False),
        )  # fmt: skip
    else:
        why = (
            ('The sentence also says "', False), (lk.times, True),
            ('", and Mabillon does not read what time that gives, so ', False),
        )  # fmt: skip
    return (
        *why, *label_parts(lk),
        (" is not checked against the stated time. The record is"
         f" {where} ({best.record.when()}).", False),
    )  # fmt: skip


def label_parts(lk: Link) -> Parts:
    """How a row's summary names a tied record. Its words (a message's text, a call's party)
    are source text, cited by the renderer, never the tool's own (a message "I deleted it."
    stopped a report)."""
    if lk.how == "quote":
        return (('the message "', False), (lk.words, True), ('"', False))
    return (("the call with ", False), (lk.words, True))


def timeline(data: CaseRecords, stated: list[StatedTime], s: Settings) -> list[TimelineRow]:
    """One row per stated time: compared rows in time order, then the ones not compared."""
    texts = dict(data.conn.execute("SELECT id, text FROM govdoc_paragraphs"))
    texts.update((w.first.id, w.text) for w in whole_paragraphs(data.conn))  # as stated.py reads
    stated = [
        replace(st, kind="unread", note=why)
        if st.compared and (why := clock_change(st, data.zones()))
        else st
        for st in stated
    ]
    links = tie_records(data, stated, texts, s.tolerance_min * 60)
    rows = [_row(st, data, links.get(st.id, []), s) for st in stated]
    far = datetime.max.replace(tzinfo=UTC)
    return sorted(
        rows,
        key=lambda r: (r.start_utc is None, r.start_utc or far, r.stated.para_no, r.stated.start_i),
    )


FLAGGED: frozenset[RowStatus] = frozenset({"differs", "order", "weekday"})
# The chips say where the record is, not whether the sentence is right: the date may belong to
# another event ("arrested on March 1, and at trial PETROV said 'x'"), which no list of words
# closes (overseer, 2026-12-25; DATES_AS_WRITTEN says so under the summary).
STATUS_TEXT: dict[RowStatus, str] = {
    "differs": "Not at the stated time",
    "order": "Order differs",
    "weekday": "Weekday differs",
    "apart": "Order or distance stated",
    "unread": "Distance not read",
    "absent": "Absence not checked",
    "denial": "Negation not read",
    "times": "Time words not read",
    "matches": "At the stated time",
    "not_tied": "No record tied",
    "not_compared": "Not compared",
}
