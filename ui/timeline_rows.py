"""The Timeline's rows and the Gaps cards in reading words, for the review screen only.

The report prints each stated time and each quiet stretch in full (core/report/timeline.py: the
"Read as" line, every record's time as stored and as the source printed it, its locator and its
record id, a caveat on every card). The screen says the same rows shorter and keeps those values
one fold away, on the same row. Nothing here changes what is compared, stored or reported: each
row is built from the same TimelineRow and Gap the report prints, and every sentence that
states a finding (a status, how far a record is from the stated time, what was searched) is the
report's own, from the helpers that module shares.

Tiers: said once above the rows, as the page's note. What the document states and a record's
stored time are observed; a comparison, a local time and a quiet stretch are derived.
"""

from __future__ import annotations

import html
import re
from collections.abc import Iterable
from datetime import UTC

from core.enrich.local_time import format_local
from core.ingest import forwarded
from core.report.fmt import e, q
from core.report.timeline import (
    FIDELITY,
    Views,
    compared_how,
    gap_facts,
    gap_what,
    link_head,
    read_as,
    status_chip,
    strip_block,
)
from core.timeline.check import (
    FLAGGED,
    Compared,
    Link,
    Parts,
    TimelineRow,
    fmt_delta,
    joined,
    zoneless_note,
)
from core.timeline.gaps import Gap
from core.timeline.records import CaseRecords, Record, zone
from core.timeline.stated import StatedTime
from ui import records as screen_records
from ui.pages import link, read_more

# a call as the timeline holds it: "outgoing call from A to B, 123 s"
_CALL = re.compile(r"^(?P<lead>[a-z]+ call from .+), (?P<s>\d+) s$", re.S)
# a time as core/timeline/records.py Record.when writes it into a row's summary. After the
# seconds comes what a zone's tzname() can be: an upper-case abbreviation ("EST", "UTC"; tzdata
# has one mixed-case name, "ChST") or a signed number ("+04", "-0330"). Any other word is the
# sentence's next word, not a zone, and a clock no day holds (hour 24) is not a time.
_WHEN = re.compile(
    r"\b(?P<y>\d{4})-(?P<mo>\d\d)-(?P<d>\d\d) "
    r"(?P<h>[01]\d|2[0-3]):(?P<mi>[0-5]\d):(?P<s>[0-5]\d) "
    r"(?P<zone>[A-Z]{2,6}|ChST|[+-]\d{2,4})\b"
)
# a phone with no zone: format_local's mark on its time, and the mark the report's own lines
# on these two pages carry (Record.when in a summary, a note and the fold; the day strip).
# The rows' times and the page's note take the report's, so a page says it one way.
_NO_ZONE = ("device zone unknown", "phone zone unknown")
# records further from the stated time than the tolerance, beside ones that are at it
FURTHER = "further from the stated time"
PACE_NOTE = (
    "Pace is a series' average between its first and last record: a rate, not a count of "
    "missing records."
)
TIMELINE_TIERS = (
    "Tier: what the document states and each phone record are observed; each comparison is "
    "derived, computed by code."
)
GAP_TIERS = "Tier: each stretch is derived, computed by code from the records' stored times."


def local(r: Record) -> str:
    """The record's time as the screen's rows read it (format_local's string); "" when the
    record has none."""
    return "" if r.ts_utc is None else format_local(r.ts_utc, zone(r.tz), None)


def clock(r: Record) -> str:
    """A record's time as HTML in reading words, "Mar 4, 2026, 9:31:00 PM EST", with the full
    value and its UTC offset in the hover title. A phone with no zone is marked as the
    report's lines mark it, "UTC (phone zone unknown)"."""
    if r.ts_utc is None:
        return e(r.when())
    return screen_records.when(local(r)).replace(*_NO_ZONE)  # the tool's own words only


def duration(seconds: int) -> str:
    """A call's length in reading words, to the second: "2 min 3 s"."""
    h, rest = divmod(seconds, 3600)
    m, s = divmod(rest, 60)
    parts = [f"{h} h" if h else "", f"{m} min" if m else "", f"{s} s" if s or not (h or m) else ""]
    return " ".join(p for p in parts if p)


def call_words(what: str) -> str:
    """A call's fields in reading words: "Outgoing call from A to B, 2 min 3 s" for the
    timeline's "outgoing call from A to B, 123 s". Any other text is returned as it is."""
    m = _CALL.match(what)
    if m is None:
        return what[:1].upper() + what[1:]
    lead = m["lead"]
    return f"{lead[:1].upper()}{lead[1:]}, {duration(int(m['s']))}"


def reading_times(text: str) -> str:
    """The tool's own sentence with each time it holds ("2026-03-04 21:31:00 EST") in the
    rows' reading words ("Mar 4, 2026, 9:31:00 PM EST"). Text with no such time is unchanged."""

    def words(m: re.Match[str]) -> str:
        if not (1 <= int(m["mo"]) <= 12 and 1 <= int(m["d"]) <= 31):
            return m[0]
        hour = int(m["h"])
        return (
            f"{screen_records.MONTHS[int(m['mo']) - 1]} {int(m['d'])}, {m['y']}, "
            f"{hour % 12 or 12}:{m['mi']}:{m['s']} {'AM' if hour < 12 else 'PM'} {m['zone']}"
        )

    return _WHEN.sub(words, text)


def place(r: Record, sources: screen_records.Sources) -> str:
    """Where the record sits in its file, as HTML ("item1.xlsx, Chats sheet, Excel row 947").
    A message's place opens the message in its conversation."""
    where = sources.place(r.source_id, r.locator)
    if r.kind != "message":
        return where
    href = e(link("/selection/context", id=r.id))
    return f"<a href='{href}' title='Open this message in its conversation'>{where}</a>"


def zones(data: CaseRecords, source_ids: Iterable[str]) -> str:
    """The zones the named phones are read in, by their full names, as HTML: the one zone, or
    each phone (cited) with its zone when they differ; "" when none states one."""
    phones = [data.phone(s) for s in dict.fromkeys(source_ids)]
    named = [p for p in phones if zone(p.tz) is not None]
    names = sorted({p.tz or "" for p in named})
    if len(names) < 2:
        return e("".join(names))
    return "; ".join(f"{q(p.name)}: {e(p.tz or '')}" for p in named)


def reading_note(
    records: Iterable[Record], data: CaseRecords, sources: screen_records.Sources
) -> str:
    """How to read the rows' times and Excel rows, said once above them, as HTML; "" when the
    rows give neither."""
    recs = list(records)
    return " ".join(x for x in (times_note(recs, data), excel_note(recs, sources)) if x)


def times_note(records: Iterable[Record], data: CaseRecords) -> str:
    """How to read the rows' times (the phone's local time, its zone), as HTML; "" when the
    rows give none."""
    recs = list(records)
    ids = [r.source_id for r in recs]
    return screen_records.time_note((local(r) for r in recs), zones(data, ids), _NO_ZONE[1])


def excel_note(records: Iterable[Record], sources: screen_records.Sources) -> str:
    """That an Excel row is the spreadsheet's own row number, as HTML; "" when no row is in a
    spreadsheet."""
    ids = [r.source_id for r in records]
    return e(screen_records.EXCEL_ROW_NOTE) if sources.excel(ids) else ""


def one_zone(records: Iterable[Record], data: CaseRecords) -> bool:
    """Every one of the records' times reads in one known zone, so the rows' short zone names
    (EST, EDT) read one way and the note on how to read them can sit under a Read more. With
    two zones on the page, or a time whose phone states no zone, the note stays in view."""
    recs = [r for r in records if r.ts_utc is not None]
    readings = [screen_records.reading(local(r)) for r in recs]
    names = {data.phone(r.source_id).tz for r in recs}
    return len(names) == 1 and all(x is not None and not x.caveat for x in readings)


# ---------------------------------------------------------------- timeline


def _what(r: Record) -> str:
    """The record's words: a message's text in quotes, a call's fields in reading words. Both
    are the source's, so both are cited. A forwarded copy keeps its caution."""
    what = f"&ldquo;{q(r.what)}&rdquo;" if r.kind == "message" else q(call_words(r.what))
    label = forwarded.copy_label(r.locator)
    return what + (f" <strong class='warn'>{e(label)}</strong>" if label else "")


def _noted(row: TimelineRow, c: Compared) -> bool:
    """Whether the row carries this record's note on its printed clock. The check writes that
    note for a record the document ties to the stated time, not for one that is only near
    it."""
    return bool(c.printed_parts) and c.printed_note in row.notes


def compared_line(c: Compared, sources: screen_records.Sources, noted: bool = False) -> str:
    """One record against the stated time: when, how far off (the report's own words), what
    it says and where it sits in its file. The time as the source printed it is in the row's
    fold, except where the line needs it: on a record with no usable time, and on one the
    row's note about a printed clock speaks of (noted)."""
    r = c.record
    printed = f"printed {q(r.ts_raw)}" if r.ts_raw else ""
    if r.ts_utc is None:
        # no time was read: the value the source printed is all there is to show for it
        lead = f"P{printed[1:]}: " if printed else ""
    elif noted and printed:
        # the row's note speaks of this record's printed clock: keep that value beside it
        lead = f"{clock(r)}, {printed}: "
    else:
        lead = f"{clock(r)}: "
    return (
        f"<li>{lead}{compared_how(c)}<br>{_what(r)} "
        f"<span class='meta'>{place(r, sources)}</span></li>"
    )


def _in_view(row: TimelineRow, lk: Link) -> tuple[list[Compared], list[Compared]]:
    """A link's records, those in view and those folded. In a row that matches, on a link the
    document ties to the stated time itself ("at"), a record further off than the tolerance is
    another message with the same words or another call with the same number, not the one the
    sentence names: it folds away when the link has a record at the stated time. Only such a
    record folds. These stay in view: a record with no usable time or no zone, since it is not
    known to be further off; one the row's note about a printed clock speaks of; every record
    of a link that states an order ("after", "before", a sequence), since closeness is not
    what it tests; and every record of a flagged row."""
    if row.status != "matches" or lk.relation != "at" or not lk.ok:
        return list(lk.shown), []
    far = [
        c for c in lk.shown if c.status == "differs" and not c.order_conflict and not _noted(row, c)
    ]
    return [c for c in lk.shown if c not in far], far


def _others(n: int) -> str:
    return "1 other is" if n == 1 else f"The other {n} are"


def link_block(row: TimelineRow, lk: Link, sources: screen_records.Sources) -> str:
    if not lk.total:
        return f"<div>{link_head(lk)}</div>"
    shown, folded = _in_view(row, lk)
    unlisted = lk.total - len(lk.shown)
    items = "".join(compared_line(c, sources, _noted(row, c)) for c in shown)
    if folded:
        rest = "".join(compared_line(c, sources) for c in folded)
        more = (
            f"<details><summary>{len(folded) + unlisted} more, {FURTHER}</summary>"
            f"<ul>{rest}</ul>"
            + (
                f"<div class='meta'>{_others(unlisted)} not listed, here or in the report.</div>"
                if unlisted
                else ""
            )
            + "</details>"
        )
    else:
        more = f"<div class='meta'>{unlisted} more, {FURTHER}</div>" if unlisted > 0 else ""
    return f"<div>{link_head(lk)}<ul>{items}</ul>{more}</div>"


def stored(r: Record) -> str:
    """The record's time as Mabillon stores it, in UTC: "stored as 2026-03-05 02:31:00 UTC".
    "" when the record has none, or when the report's own line is already that UTC value (a
    phone with no zone)."""
    if r.ts_utc is None or r.local() is None:
        return ""
    return f"stored as {r.ts_utc.astimezone(UTC):%Y-%m-%d %H:%M:%S} UTC"


def exported(
    records: Iterable[Record], data: CaseRecords, lead: str = "", folded: bool = True
) -> str:
    """The values the short lines leave out, folded: each record's time as the report prints
    it (the phone's local time), the UTC value Mabillon stores, the time as the source printed
    it, its file and locator, and its record id. folded=False gives the same values under a
    plain heading, for a place that is already inside a fold (a fold never sits inside a
    fold)."""
    recs = list({r.id: r for r in records}.values())
    if not recs:
        return ""
    items = "".join(
        f"<li>{e(r.when())}"
        + (f" ({e(stored(r))})" if stored(r) else "")
        + (f", printed {q(r.ts_raw)}" if r.ts_raw else "")
        + f" <span class='mono'>{q(data.phone(r.source_id).file_name)} {e(r.locator)} · "
        f"{e(r.id)}</span></li>"
        for r in recs
    )
    n = len(recs)
    of = "this record" if n == 1 else f"these {n} records"
    if not folded:
        return (
            f"<p class='meta'>Exported values for {of}</p>{lead}<ul class='exported'>{items}</ul>"
        )
    return (
        f"<details class='exported'><summary>Exported values for {of}</summary>{lead}"
        f"<ul>{items}</ul></details>"
    )


def _own(text: str) -> str:
    """The tool's own words, with the times they hold in the rows' reading words."""
    return e(reading_times(text))


def _summary(row: TimelineRow) -> str:
    """The row's summary with its times in reading words; the source text it repeats (a tied
    message's words) stays cited."""
    parts: Parts = row.summary_parts or ((row.summary, False),)
    return joined(parts, q, _own)


def _notes(row: TimelineRow) -> str:
    """The row's notes, the same way: the raw time a report printed stays cited as it is."""
    parts = row.note_parts if len(row.note_parts) == len(row.notes) else ()
    return "".join(
        f"<li>{joined(parts[i], q, _own) if parts else _own(n)}</li>"
        for i, n in enumerate(row.notes)
    )


def _stated(st: StatedTime, row: TimelineRow, data: CaseRecords) -> str:
    """What the document states: where, its words, the sentence folded. How the date was read
    is in view where the row needs it: on a flagged row, where it explains the result, and on
    any row whose stated time was not read in the one zone its records are shown in (the
    document states a zone of its own, or the phones do not share one), since the two clocks
    then differ. On every other row it is in the sentence's fold. A date that was not
    compared has no such line."""
    read = read_as(st, data)
    said = read or row.zone_label
    how = f"<div class='meta'>{e(said)}</div>" if said else ""
    own_zone = st.zone is not None and st.zone != data.shared_zone()
    open_ = row.status in FLAGGED or own_zone or not read
    sentence = q(" ".join(st.sentence.split()))
    return (
        f"<div><div class='meta'>{e(st.location)}</div><div class='said'>{q(st.text)}</div>"
        + (how if open_ else "")
        + "<details><summary>The sentence"
        + ("" if open_ else " and how its date was read")
        + f"</summary>{sentence}{'' if open_ else how}</details></div>"
    )


def timeline_rows(
    rows: list[TimelineRow], data: CaseRecords, sources: screen_records.Sources
) -> str:
    """The stated times as the screen's ledger: the document's words, the phone records in
    reading words and one status. The column names are said once, above the rows. A row is
    already short, so nothing in it folds under a Read more: a fold there would hide why the
    row has its status and save no room."""
    out = [
        "<div class='tl-head'><span>The document states</span><span>Phone records</span>"
        "<span>Result</span></div><ol class='tl'>"
    ]
    for row in rows:
        st = row.stated
        seen = [c.record for lk in row.links for c in lk.shown] + [c.record for c in row.nearby]
        recs = "".join(link_block(row, lk, sources) for lk in row.links)
        if row.nearby:
            near = "".join(compared_line(c, sources, _noted(row, c)) for c in row.nearby)
            more = row.nearby_total - len(row.nearby)
            recs += (
                f"<div>Records around it (not tied by the document)<ul>{near}</ul>"
                + (f"<div class='meta'>{more} more</div>" if more > 0 else "")
                + "</div>"
            )
        if row.counts:
            items = "".join(
                f"<li>{q(p)}: {n} {q(a)} record{'s' if n != 1 else ''}</li>"
                for p, a, n in row.counts
            )
            recs += (
                f"<details><summary>Records the phones hold in this time</summary><ul>{items}"
                "</ul></details>"
            )
        notes = _notes(row)
        if row.zoneless:  # each phone label is source text: cited, never the tool's own words
            notes += f"<li>{zoneless_note(row.zoneless, q)}</li>"
        flag = " class='flag'" if row.status in FLAGGED else ""
        out.append(
            f"<li{flag} id='{e(st.id)}'>{_stated(st, row, data)}"
            f"<div class='recs'><div>{_summary(row)}</div>{recs}{exported(seen, data)}</div>"
            f"<div class='st'>{status_chip(row)}</div>"
            + (f"<ul class='notes'>{notes}</ul>" if notes else "")
            + "</li>"
        )
    out.append("</ol>")
    return "".join(out)


def shown_records(rows: Iterable[TimelineRow]) -> list[Record]:
    """Every record the rows print, for the page's one note on how to read their times."""
    return [
        c.record
        for row in rows
        for cs in ([c for lk in row.links for c in lk.shown], row.nearby)
        for c in cs
    ]


# ---------------------------------------------------------------- quiet stretches


# The coverage a card shows in view, in short form; the full wording (FIDELITY) is in the
# card's Read more, in the report's own Searched line. A source not listed here shows FIDELITY.
SHORT_FIDELITY = {
    "curated_report": (
        "an examiner-curated report: a quiet stretch may only reflect the examiner's choice"
    ),
}


def searched(g: Gap, data: CaseRecords) -> str:
    """What was searched and the source's coverage, in one short line, as HTML."""
    phone = data.phone(g.series.source_id)
    cover = SHORT_FIDELITY.get(phone.fidelity) or FIDELITY.get(phone.fidelity, phone.fidelity)
    return f"{gap_what(g)} in {q(phone.file_name)}, {e(cover)}."


def untimed(g: Gap) -> str:
    """The report's row for a series' records with no usable time (core/report/timeline.py
    gap_facts), word for word; "" when the series has none. They could fall in the stretch, so
    a card keeps this row in view."""
    n = g.series.untimed
    if not n:
        return ""
    return (
        f"<dt>No usable time</dt><dd>{n} record{'s' if n != 1 else ''} "
        "in this series have no usable time and could fall in this stretch.</dd>"
    )


def gap_card(
    g: Gap, data: CaseRecords, sources: screen_records.Sources, folded: bool = True
) -> str:
    """One quiet stretch: what the file holds none of and for how long, then from when to
    when, then the limits, in view on every card: what was searched with the source's coverage,
    and the series' records with no usable time. The rest (the pace, the records on either side
    with their stored UTC times, the report's own Searched line, the other phones, the
    document's times in the stretch, and the exported values) is in the card's Read more.
    folded=False: a card already inside a fold (the threads fold) is drawn as it was before the
    trim, every row in view once that fold is open."""
    either = (
        f"<p>Last before: {e(g.before.when())} <span class='mono'>{e(g.before.id)}</span>; "
        f"first after: {e(g.after.when())} <span class='mono'>{e(g.after.id)}</span>.</p>"
    )
    head = (
        f"<div class='gap'><div class='stmt'>No {gap_what(g)} for {e(fmt_delta(g.seconds))}"
        f"</div><div class='span'>{clock(g.before)} to {clock(g.after)}</div>"
    )
    rows = (
        f"<dt>Pace</dt><dd>{g.per_day:.1f} a day; about {g.expected:.0f} would fall in this "
        "stretch at that pace.</dd>"
        f"<dt>Either side</dt><dd>Last record before: {place(g.before, sources)}. First after: "
        f"{place(g.after, sources)}.</dd>"
    )
    facts = gap_facts(g, data)
    if not folded:  # as before the trim: the rows, and the exported values in their own fold
        return f"{head}<dl>{rows}{facts}</dl>{exported((g.before, g.after), data, either)}</div>"
    limit = untimed(g)  # in view; said once, so it leaves the fold's rows
    values = exported((g.before, g.after), data, either, folded=False)  # no fold in a fold
    rest = f"<dl>{rows}{facts.replace(limit, '', 1) if limit else facts}</dl>{values}"
    # the fold is named by the card's own first time, in the rows' reading words
    about = f"about the quiet stretch from {_text_of(clock(g.before))}"
    return (
        f"{head}<dl class='searched'><dt>Searched</dt><dd>{searched(g, data)}</dd>{limit}</dl>"
        + read_more("", rest, about)
        + "</div>"
    )


def _text_of(markup: str) -> str:
    """Markup the tool wrote (a time in reading words) as plain text."""
    return html.unescape(re.sub(r"<[^>]+>", "", markup))


def gap_lists(views: Views, sources: screen_records.Sources) -> str:
    """Each phone's day strip and its quiet stretches, widest first. One note per phone says
    the tier and what a pace is; how to read the times and Excel rows is in its Read more when
    every time reads in one known zone, and in view otherwise."""
    data = views.data
    out = []
    for sid in data.phones:
        mine = [g for g in views.gaps if g.series.source_id == sid]
        sp = next((x for x in views.strips if x.source_id == sid), None)
        out.append(f"<h2>{q(data.phone(sid).name)}</h2>")
        if sp is not None:
            out.append(strip_block(sp, mine, data))
        wide = sorted((g for g in mine if g.series.scope != "thread"), key=lambda g: -g.expected)
        threads = sorted((g for g in mine if g.series.scope == "thread"), key=lambda g: -g.expected)
        if not wide and not threads:
            out.append("<p class='muted'>No quiet stretch meets the settings on this phone.</p>")
            continue
        recs = [r for g in mine for r in (g.before, g.after)]
        how = reading_note(recs, data, sources)
        said = f"{e(GAP_TIERS)} {e(PACE_NOTE)}"
        if how and one_zone(recs, data):
            note = read_more(said, f"<p>{how}</p>", "about how to read this phone's times")
        else:
            note = f"<p class='short'>{said}{' ' + how if how else ''}</p>"
        out.append(f"<div class='cited-note'>{note}</div>")
        out += [gap_card(g, data, sources) for g in wide]
        if threads:
            out.append(
                f"<details><summary>Quiet stretches inside single threads ({len(threads)})"
                f"</summary>"
                f"{''.join(gap_card(g, data, sources, folded=False) for g in threads)}</details>"
            )
    return "".join(out)
