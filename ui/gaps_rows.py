"""One gap on Gaps in the records (ui/gaps_page.py), as a row that opens: what has no records, the
days and how long; then the records on either side, what else the phone holds in that time, the
claims about those dates, the words that ask about it, and the exact values behind it.

View is everything the page is written from, read once: a large case holds 200,000 messages.
"""

from __future__ import annotations

import hashlib
import sqlite3
from bisect import bisect_left, bisect_right
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from core import pipeline
from core.audit import document_zone
from core.enrich.local_time import epoch_note
from core.ingest import forwarded
from core.ingest.govdoc import whole_paragraphs
from core.report.fmt import e, q
from core.review.status import claim_name, claim_sort_key
from core.selection.parties import Who
from core.selection.picks import Facts, facts, folded_texts, same_message
from core.timeline.check import fmt_delta
from core.timeline.gaps import Gap, _stated_in
from core.timeline.records import CaseRecords, Phone, Record, zone
from core.timeline.stated import (
    StatedTime,
    _years,
    each_day,
    in_the_documents_zone,
    phone_zones,
    read_paragraph,
)
from ui import parts as k
from ui import records as screen_records
from ui.gaps_chart import day
from ui.pages import link
from ui.timeline_rows import call_words, clock

# A date is about a gap when it says when to within a week. A claim about a longer time ("from
# March 10 through March 31") is not about the days of one gap, so it is not linked to one; the
# document's own longer periods are named only in the gap's values.
WEEK = timedelta(days=7)
# app names that already say what one message is called: "33 SMS", not "33 SMS messages"
OWN_UNIT = frozenset({"SMS", "MMS", "RCS", "SMS/MMS"})

Dated = tuple[str, str, tuple[StatedTime, ...]]  # a claim's name, its address, its dates


@dataclass(frozen=True)
class Sender:
    short: str  # HTML: the name in the row
    full: str  # HTML: the account, for the values


@dataclass(frozen=True)
class View:
    data: CaseRecords
    sources: screen_records.Sources
    gaps: tuple[Gap, ...]  # longest first
    names: dict[str, str]  # source id: its phone, as the rows name it
    times: dict[str, dict[str, list[datetime]]]  # source id, then app: its records' times, in order
    untimed: Counter[tuple[str, str]]  # source id and app: its records with no usable time
    claims: dict[str, list[tuple[str, str]]]  # gap id: the claims about its days, name and address
    senders: dict[str, Sender]  # by message id
    who: dict[str, Who | None]  # by message id: who it is between, to tell a copy of it
    documents: int  # the government's documents in the case
    years: bool  # the records fall in more than one year, so a date is written with its year

    def phone(self, g: Gap) -> Phone:
        return self.data.phone(g.series.source_id)

    @property
    def listed(self) -> list[Gap]:
        """The gaps of a whole app or phone, which the report prints one by one."""
        return [g for g in self.gaps if g.series.scope != "thread"]

    @property
    def in_conversations(self) -> list[Gap]:
        return [g for g in self.gaps if g.series.scope == "thread"]


def gap_id(g: Gap) -> str:
    """The gap's address on the page, /gaps#<id>: the same for as long as the case holds the two
    records around it, whatever length the page lists."""
    key = "|".join((g.series.scope, g.before.id, g.after.id))
    return "gap-" + hashlib.sha256(key.encode()).hexdigest()[:12]


def on_named_date(g: Gap, v: View) -> bool:
    """The gap covers a date the document names, in its own words or in a claim's."""
    return bool(v.claims[gap_id(g)]) or any(_to_a_week(st) for st in g.stated)


# ---------------------------------------------------------------- reading


def read(conn: sqlite3.Connection, data: CaseRecords, gaps: list[Gap]) -> View:
    times: dict[str, dict[str, list[datetime]]] = {sid: defaultdict(list) for sid in data.phones}
    for r in data.timed:
        times[r.source_id][app_of(r)].append(r.ts_utc)  # type: ignore[arg-type]
    order = {sid: i for i, sid in enumerate(data.phones)}
    dated = _dated_claims(conn)
    ends = {r.id for g in gaps for r in (g.before, g.after) if r.kind == "message"}
    return View(
        data=data,
        sources=screen_records.Sources(conn),
        gaps=tuple(sorted(gaps, key=lambda g: (-g.seconds, order[g.series.source_id], g.start))),
        names=_phone_names(data),
        times=times,
        untimed=Counter((r.source_id, app_of(r)) for r in data.records if r.ts_utc is None),
        claims={gap_id(g): _claims_on(g, dated, data) for g in gaps},
        senders=_senders(conn, ends),
        # only another phone's file holds a copy of a message
        who={i: f.who for i, f in facts(conn, list(ends) if len(data.phones) > 1 else []).items()},
        documents=conn.execute("SELECT COUNT(*) FROM govdocs").fetchone()[0],
        years=bool(data.timed) and local(data.timed[0]).year != local(data.timed[-1]).year,
    )


def app_of(r: Record) -> str:
    """The app a record is counted under: the call log is one of its own."""
    return "Calls" if r.kind == "call" else r.app


def _phone_names(data: CaseRecords) -> dict[str, str]:
    """Each phone as the rows name it: as its file labels it, without the model number in
    brackets ("Apple iPhone 13" for "Apple iPhone 13 (A2482)"). Two phones of one name are told
    apart by their files; a file that names no phone stands by its own name alone."""
    names = {}
    for sid, p in data.phones.items():
        head, bracket, model = p.label.rpartition(" (")
        numbered = bracket and model.endswith(")") and any(ch.isdigit() for ch in model)
        names[sid] = head if numbered else p.label
    seen = Counter(names.values())
    files = {sid: p.file_name for sid, p in data.phones.items()}
    return {
        sid: name if seen[name] == 1 or name == files[sid] else f"{name}, {files[sid]}"
        for sid, name in names.items()
    }


def _to_a_week(st: StatedTime) -> bool:
    """A date, a time or a period of up to a week, read plainly, or a list of days."""
    return any(p.compared and p.start and p.end and p.end - p.start <= WEEK for p in each_day(st))


def _dated_claims(conn: sqlite3.Connection) -> list[Dated]:
    """The claims whose own words name a date, in document order, each with its dates as the
    document's are read (core/timeline/stated.py), in the zone the claim or its document states
    if either does. A date with no year is read as it is in the
    document: with the one year the claim states, else its paragraph, else its document. With
    none, or several, it is not read, and the claim is linked to no gap by it."""
    whole = whole_paragraphs(conn)
    by_document: dict[str, set[int]] = {}
    for w in whole:
        by_document.setdefault(w.first.govdoc_id, set()).update(_years(w.text))
    years = {
        part: _years(w.text) or by_document[w.first.govdoc_id] for w in whole for part in w.part_ids
    }
    said = document_zone.by_document(conn)
    zones = {part: said.get(w.first.govdoc_id, []) for w in whole for part in w.part_ids}
    phones = phone_zones(conn)
    out = []
    for c in sorted(pipeline.load_claims(conn), key=lambda c: claim_sort_key(c.id)):
        found = read_paragraph(c.id, 0, 0, None, c.text, years.get(c.paragraph_id, set()))
        zone = zones.get(c.paragraph_id, [])
        dates = tuple(
            st for st in (in_the_documents_zone(x, zone, phones) for x in found) if _to_a_week(st)
        )
        if dates:
            out.append((claim_name(conn, c.id, c.paragraph_id), link("/claim", id=c.id), dates))
    return out


def _claims_on(g: Gap, dated: list[Dated], data: CaseRecords) -> list[tuple[str, str]]:
    """The claims about the gap's days, by the rule that matches the document's own dates."""
    sid = g.series.source_id
    return [
        (name, href) for name, href, dates in dated if _stated_in(dates, data, g.start, g.end, sid)
    ]


def _senders(conn: sqlite3.Connection, ids: set[str]) -> dict[str, Sender]:
    """Who sent each message. A name is the one printed on the message, else the account's name
    when its conversation carries it too: an account keeps one name for the whole file, which can
    be another one than the message showed, and then the account itself is given."""
    columns = {r[1] for r in conn.execute("PRAGMA table_info(messages)")}
    printed = "m.sender_raw" if "sender_raw" in columns else "NULL"  # an older case has no column
    wanted = sorted(ids)
    out = {}
    for at in range(0, len(wanted), screen_records.CHUNK):
        part = wanted[at : at + screen_records.CHUNK]
        marks = ",".join("?" * len(part))
        for mid, way, shown, account, name, own, title in conn.execute(
            f"SELECT m.id, m.direction, {printed}, a.identifier, a.display_name, a.device_id,"  # noqa: S608
            " t.title FROM messages m JOIN threads t ON t.id = m.thread_id"
            f" LEFT JOIN accounts a ON a.id = m.sender_account_id WHERE m.id IN ({marks})",
            part,
        ):
            mine = bool(own) or (not account and way == "outgoing")
            known = shown or (name if name and name == title else None) or account
            more = [f"shown as {q(shown)}"] if shown else []
            more += [f"account name {q(name)}"] if name else []
            if mine:
                more.append("this phone")
            elif way != "incoming":
                more.append(e(screen_records.way_words(way)))
            out[mid] = Sender(
                "This phone" if mine else q(known) if known else "Sender not known",
                (q(account) if account else "account not known")
                + (f" ({', '.join(more)})" if more else ""),
            )
    return out


# ---------------------------------------------------------------- words


def local(r: Record) -> datetime:
    """A record's time on its phone's clock; in UTC when the phone's zone is not known."""
    at = r.local() or r.ts_utc
    if at is None:  # a gap lies between two records with a time (core/timeline/gaps.py)
        raise ValueError(f"{r.id} has no usable time")
    return at


def _time(t: datetime, seconds: bool = False) -> str:
    """ "10:48 PM", or "10:48:05 PM"."""
    minutes = f"{t:%M:%S}" if seconds else f"{t:%M}"
    return f"{t.hour % 12 or 12}:{minutes} {'AM' if t.hour < 12 else 'PM'}"


def days(a: datetime, b: datetime, years: bool) -> str:
    """The days a gap runs over: "March 19 to 24", "February 26 to March 2, 2026"."""
    if a.date() == b.date():
        return day(a, years)
    if a.year != b.year:
        return f"{day(a, True)} to {day(b, True)}"
    end = str(b.day) if a.month == b.month else day(b)
    return f"{day(a)} to {end}" + (f", {b.year}" if years else "")


def dates(g: Gap, v: View) -> str:
    return days(local(g.before), local(g.after), v.years)


def held(app: str, n: int, other: str = "") -> str:
    """ "33 SMS", "1 Telegram message", "4 calls", as HTML."""
    if app == "Calls":
        return k.count(n, "call")
    if app.upper() in OWN_UNIT:
        return f"{n:,}{other} {q(app)}"
    if app.lower().endswith(("message", "messages")):
        return f"{n:,}{other} from {q(app)}"
    return f"{n:,}{other} {q(app)} message{'' if n == 1 else 's'}"


def _nothing(g: Gap) -> str:
    """What the file has none of while the gap lasts, as HTML."""
    sr = g.series
    if sr.scope == "phone":
        return "messages or calls of any kind"
    if sr.app == "Calls":
        return "calls"
    if sr.scope == "app":
        return f"{q(sr.app)} messages"
    return (
        f"messages in the {q(sr.app)} conversation \u201c{screen_records.titled(sr.thread)}\u201d"
    )


def covers(fidelity: str, n: int = 1, untested: bool = False) -> str:
    """What a file covers, or what n files of one kind do, in the words of the plain pages."""
    form = " in an untested export format" if n == 1 else " in untested export formats"
    form, all_ = form if untested else "", "both" if n == 2 else "all"
    one, many = {
        "curated_report": (
            f"a curated report{form}, which holds only the records its maker chose",
            f"{all_} curated reports{form}, which hold only the records their makers chose",
        ),
        "full_extraction": (
            f"a full extraction{form}, which holds what the tool could read from the phone",
            f"{all_} full extractions{form}, which hold what the tool could read from the phones",
        ),
    }.get(
        fidelity,
        (
            f"a file{form} that does not say whether it holds the full extraction",
            f"{all_} files{form} that do not say whether they hold the full extraction",
        ),
    )
    return one if n == 1 else many


def file_words(p: Phone) -> str:
    """A file and the phone it says it is from: "item1.xlsx from Apple iPhone 13 (A2482)"."""
    return q(p.file_name) + (f" from {q(p.label)}" if p.label != p.file_name else "")


# ---------------------------------------------------------------- the row


def row(g: Gap, v: View) -> str:
    name, *more = (*_names(g, v), dates(g, v))
    said = " ".join(f"<span class='gap-w'>{words}</span>" for words in more)
    return (
        f"<details class='gap-row'><summary><span class='gap-a'>{name}</span> {said} "
        f"<span class='gap-l'>{fmt_delta(g.seconds)}</span></summary>"
        f"<div class='in' id='{gap_id(g)}'>{_opened(g, v)}</div></details>"
    )


def _names(g: Gap, v: View) -> list[str]:
    """What the row is called, as HTML: "WhatsApp, Apple iPhone 13", or a conversation's name and
    then where it is."""
    sr, phone = g.series, q(v.names[g.series.source_id])
    if sr.scope == "thread":
        return [screen_records.titled(sr.thread), f"{q(sr.app)}, {phone}"]
    return [f"{'All messages and calls' if sr.scope == 'phone' else q(sr.app)}, {phone}"]


def _opened(g: Gap, v: View) -> str:
    """What a reader needs to judge the gap, with the exact values at its end."""
    return (
        "<table class='pl-talk'><thead class='vh'><tr><th>Record</th><th>Time</th><th>From</th>"
        f"<th>Message</th></tr></thead><tbody>{_end('Last before', g.before, v)}"
        f"{_end('First after', g.after, v)}</tbody></table>"
        f"<p>{_same_days(g, v)}</p>{_no_time(g)}{_claims(g, v)}{_conversation(g)}{_ask(g, v)}"
        f"{_values(g, v)}"
    )


def _end(which: str, r: Record, v: View) -> str:
    """The record at one end of the gap: when, who and its words."""
    t = local(r)
    when = f"{day(t, v.years)}, {_time(t)}" + ("" if r.local() else " UTC")
    if r.kind == "call":
        who, what = "", q(call_words(r.what))
    else:
        who = v.senders[r.id].short
        what = q(r.what) if r.what.strip() else "<span class='muted'>(no text)</span>"
        copied = forwarded.copy_label(r.locator)
        what += f"<br><small>{e(copied)}</small>" if copied else ""
    return (
        f"<tr><td class='x'>{which}</td><td class='t'>{when}</td><td class='f'>{who}</td>"
        f"<td class='w'>{what}</td></tr>"
    )


def others(g: Gap, v: View) -> dict[str, int]:
    """What the same phone holds while the gap lasts: each app with its records, the most first
    and the call log last."""
    found = {
        app: bisect_left(times, g.end) - bisect_right(times, g.start)
        for app, times in v.times[g.series.source_id].items()
    }
    held_most = sorted(found.items(), key=lambda x: (x[0] == "Calls", -x[1], x[0]))
    return {app: n for app, n in held_most if n > 0}


def _same_days(g: Gap, v: View) -> str:
    """What the phone's file holds of other apps and conversations while the gap lasts; for a
    phone with nothing at all, what the other phones hold."""
    sr = g.series
    when = "In the same days" if g.seconds >= 24 * 3600 else "In the same hours"
    when += " this phone's file holds"
    if sr.scope == "phone":
        return f"{when} no message or call. {_elsewhere(g, v)}".rstrip()
    found = others(g, v)
    if not found:
        return f"{when} no other message or call."
    inside = sr.app if sr.scope == "thread" else None
    each = [held(app, n, " other" if app == inside else "") for app, n in found.items()]
    if inside is not None and inside not in found:
        unit = "" if inside.upper() in OWN_UNIT else " message"
        each.append(f"no other {q(inside)}{unit}")
    return f"{when} {k.listed(each)}."


def _elsewhere(g: Gap, v: View) -> str:
    """What the other phones hold while the gap lasts; "" when they hold nothing."""
    named = {p.name: v.names[sid] for sid, p in v.data.phones.items()}
    each = [
        f"{q(named.get(name, name))} holds {k.count(n, 'message or call', 'messages and calls')}"
        for name, n in g.elsewhere
    ]
    return f"In the same time {k.listed(each)}." if each else ""


def _no_time(g: Gap) -> str:
    """The records of the same app or conversation that could fall in the gap: a limit that stays
    beside it."""
    n = g.series.untimed
    if not n:
        return ""
    where = {"phone": "on this phone", "app": "in this app", "thread": "in this conversation"}
    what = "in the call log" if g.series.app == "Calls" else where[g.series.scope]
    return (
        f"<p>{k.count(n, 'record')} {what} {'has' if n == 1 else 'have'} no usable time and could "
        "fall in this gap.</p>"
    )


def _claims(g: Gap, v: View) -> str:
    """The claims about the gap's days; when there is none, where the document gives them."""
    claims = v.claims[gap_id(g)]
    if claims:
        links = ", ".join(f"<a href='{e(href)}'>{e(name)}</a>" for name, href in claims)
        return f"<p>Claim{'' if len(claims) == 1 else 's'} about these dates: {links}</p>"
    places = {st.location: st for st in reversed(g.stated) if _to_a_week(st)}
    links = "; ".join(_place(st) for st in reversed(places.values()))
    return f"<p>The document names these dates: {links}</p>" if links else ""


def _place(st: StatedTime) -> str:
    """Where the document gives a date, linked to its row on the Timeline."""
    return f"<a href='/timeline#{e(st.id)}'>{e(st.location)}</a>"


def _conversation(g: Gap) -> str:
    """The way to the messages around the gap: one conversation, or one on each side."""
    ends = [r for r in (g.before, g.after) if r.kind == "message"]
    if not ends:
        return ""
    hrefs = [e(link("/selection/context", id=r.id)) for r in ends]
    if len({r.thread_id for r in ends}) == 1:
        return f"<p><a href='{hrefs[0]}'>Read the conversation</a></p>"
    return (
        f"<p><a href='{hrefs[0]}'>Read the conversation before</a> and "
        f"<a href='{hrefs[1]}'>the one after</a></p>"
    )


def _ask(g: Gap, v: View) -> str:
    """The words that ask the government about this gap: a draft to copy, for counsel."""
    phone, nothing = v.phone(g), _nothing(g)
    a, b = (f"{day(local(r), True)}, {_time(local(r), True)}" for r in (g.before, g.after))
    timed = " with a usable time" if g.series.untimed else ""
    clock_ = e(phone.tz) if zone(phone.tz) is not None else "UTC"
    what, asks = {
        "curated_report": (
            "report",
            f"whether the extraction it was made from holds {nothing} for that time, and which "
            "filters, date ranges, tags or categories were used to choose the report's records",
        ),
        "full_extraction": (
            "extraction",
            "whether the tool found data for that time that it could not read, and whether any "
            "record was left out of this file",
        ),
    }.get(
        phone.fidelity,
        (
            "file",
            "whether this file holds everything in the extraction, and whether the extraction "
            f"holds {nothing} for that time",
        ),
    )
    # a page holds one of these folds for each gap: a screen reader hears which gap it is
    which = ", ".join((*_names(g, v), dates(g, v)))
    return (
        "<details class='gap-ask'><summary>Words that ask about this gap"
        f"<span class='vh'>: {which}</span></summary><div class='in'>"
        f"<p class='gap-words'>The {what} {file_words(phone)} holds no {nothing}{timed} between "
        f"{a} and {b} ({clock_}). The defense asks {asks}.</p><p>For the defense lawyer to review "
        "before any of it is sent: the words show which days the defense is looking at. Click "
        "them to select them all, then copy. Mabillon sends nothing.</p></div></details>"
    )


# ---------------------------------------------------------------- the exact values


def _values(g: Gap, v: View) -> str:
    """Where the gap is in the file, to the second, opening to the values it rests on: each
    record's time as stored and as printed, the pace, what was searched, the other phones and the
    document's dates."""
    ends = (g.before, g.after)
    a, b = (local(r) for r in ends)
    za, zb = (t.tzname() if r.local() else "UTC" for t, r in zip((a, b), ends, strict=True))
    start = _time(a, True) + ("" if za == zb else f" {za}")
    rows = [
        ("Place in the file", [_file_row(r, v) for r in ends]),
        ("Phone's time", [clock(r) for r in ends]),
        ("UTC", [f"{t.astimezone(UTC):%Y-%m-%d %H:%M:%S}" for t in (a, b)]),
        ("As printed", [q(r.ts_raw or "") + e(epoch_note(r.ts_raw, r.ts_utc)) for r in ends]),
        ("From", [v.senders[r.id].full if r.kind == "message" else "" for r in ends]),
        ("Record id", [f"<span class='mono'>{e(r.id)}</span>" for r in ends]),
    ]
    body = "".join(
        f"<tr><th scope='row'>{name}</th><td>{one}</td><td>{two}</td></tr>"
        for name, (one, two) in rows
        if one or two
    )
    return (
        f"<details class='gap-src'><summary>{_in_file(g, v)}: {start} to {_time(b, True)} {zb}"
        "</summary><div class='in'><table class='gap-recs'><thead><tr><td></td><th>Last before</th>"
        f"<th>First after</th></tr></thead><tbody>{body}</tbody></table>{k.facts(_facts(g, v))}"
        "</div></details>"
    )


def _in_file(g: Gap, v: View) -> str:
    """The file, with the two rows when it is a spreadsheet: "item1.xlsx, rows 965 and 966"."""
    file = q(v.phone(g).file_name)
    one, two = (v.sources.sheet(r.source_id, r.locator) for r in (g.before, g.after))
    if one is None or two is None:
        return file
    a, b = (e(r.locator.rpartition("!")[2]) for r in (g.before, g.after))
    if one == two:
        return f"{file}, rows {a} and {b}"
    return f"{file}, {q(one)} row {a} and {q(two)} row {b}"


def _file_row(r: Record, v: View) -> str:
    """A record's place in its file, which opens a message in its conversation."""
    where = v.sources.row(r.source_id, r.locator, at=False)
    if r.kind != "message":
        return where
    return f"<a href='{e(link('/selection/context', id=r.id))}'>{where}</a>"


def _facts(g: Gap, v: View) -> list[tuple[str, str]]:
    phone, nothing = v.phone(g), _nothing(g)
    # words that start with source text keep its first letter as it is
    nothing = nothing if nothing.startswith("<") else nothing[:1].upper() + nothing[1:]
    out = [
        (
            "Usual pace",
            f"{g.per_day:.1f} a day between the first and the last record, so about "
            f"{g.expected:.0f} would fall in a stretch this long. That is a rate, not a count of "
            "missing records.",
        ),
        ("Searched", f"{nothing} in {q(phone.file_name)}, {covers(phone.fidelity)}."),
    ]
    if len(v.data.phones) > 1:
        same = "".join(
            f" {q(v.names[x.series.source_id])} has the same gap, between the same two messages."
            for x in v.listed
            if _same_gap(g, x, v)
        )
        none = "No other phone holds a record in the same time."
        out.append(("Other phones", (_elsewhere(g, v) or none) + same))
    if g.stated:
        said: dict[tuple[str, str], list[StatedTime]] = {}
        for st in g.stated:
            said.setdefault((st.location, st.text), []).append(st)
        each = "".join(
            f"<li>{_place(sts[0])}: {q(text)}{_again(len(sts))}</li>"
            for (_, text), sts in said.items()
        )
        out.append(("The document", f"Its dates and times that touch this gap:<ul>{each}</ul>"))
    out.append(
        (
            "How it is known",
            "The two records are read straight from the file (observed). The gap between them is "
            f"worked out by code from their stored times (derived): {fmt_delta(g.seconds)}.",
        )
    )
    return out


def _again(n: int) -> str:
    """How often a paragraph gives the same date, when it is more than once."""
    return "" if n == 1 else " (given twice)" if n == 2 else f" (given {n:,} times)"


def _same_gap(g: Gap, other: Gap, v: View) -> bool:
    """Another phone's file has the same app quiet between copies of the same two messages."""
    return (
        g.series.scope == other.series.scope == "app"
        and g.series.app == other.series.app
        and same_message(_copy(g.before, v), _copy(other.before, v))
        and same_message(_copy(g.after, v), _copy(other.after, v))
    )


def _copy(r: Record, v: View) -> Facts:
    """What decides whether two messages are copies of one message."""
    who = v.who.get(r.id)
    return Facts(r.id, r.thread_id or "", r.source_id, folded_texts(r.what), r.ts_utc, who)
