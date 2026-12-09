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

import re
from collections.abc import Iterable
from datetime import UTC

from core.enrich.local_time import format_local
from core.ingest import forwarded
from core.report.fmt import e, q
from core.report.timeline import (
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
from ui.pages import link

# a call as the timeline holds it: "outgoing call from A to B, 123 s"
_CALL = re.compile(r"^(?P<lead>[a-z]+ call from .+), (?P<s>\d+) s$", re.S)
# a time as core/timeline/records.py Record.when writes it into a row's summary
_WHEN = re.compile(
    r"\b(?P<y>\d{4})-(?P<mo>\d\d)-(?P<d>\d\d) (?P<h>\d\d):(?P<mi>\d\d):(?P<s>\d\d) "
    r"(?P<zone>[A-Za-z][A-Za-z0-9+\-]{1,5}|[+-]\d{2,4})\b"
)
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
    value and its UTC offset in the hover title."""
    return screen_records.when(local(r)) if r.ts_utc is not None else e(r.when())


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
        if not 1 <= int(m["mo"]) <= 12:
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
    ids = [r.source_id for r in recs]
    times = screen_records.time_note((local(r) for r in recs), zones(data, ids))
    excel = e(screen_records.EXCEL_ROW_NOTE) if sources.excel(ids) else ""
    return " ".join(x for x in (times, excel) if x)


# ---------------------------------------------------------------- timeline


def _what(r: Record) -> str:
    """The record's words: a message's text in quotes, a call's fields in reading words. Both
    are the source's, so both are cited. A forwarded copy keeps its caution."""
    what = f"&ldquo;{q(r.what)}&rdquo;" if r.kind == "message" else q(call_words(r.what))
    label = forwarded.copy_label(r.locator)
    return what + (f" <strong class='warn'>{e(label)}</strong>" if label else "")


def compared_line(c: Compared, sources: screen_records.Sources) -> str:
    """One record against the stated time: when, how far off (the report's own words), what
    it says and where it sits in its file. The time as the source printed it is in the row's
    fold, except where the line needs it: on a record with no usable time, and on one the
    row's note about a printed clock speaks of."""
    r = c.record
    printed = f"printed {q(r.ts_raw)}" if r.ts_raw else ""
    if r.ts_utc is None:
        # no time was read: the value the source printed is all there is to show for it
        lead = f"P{printed[1:]}: " if printed else ""
    elif c.printed_parts and printed:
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
        c
        for c in lk.shown
        if c.status == "differs" and not c.order_conflict and not c.printed_parts
    ]
    return [c for c in lk.shown if c not in far], far


def _others(n: int) -> str:
    return "1 other is" if n == 1 else f"The other {n} are"


def link_block(row: TimelineRow, lk: Link, sources: screen_records.Sources) -> str:
    if not lk.total:
        return f"<div>{link_head(lk)}</div>"
    shown, folded = _in_view(row, lk)
    unlisted = lk.total - len(lk.shown)
    items = "".join(compared_line(c, sources) for c in shown)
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


def exported(records: Iterable[Record], data: CaseRecords, lead: str = "") -> str:
    """The values the short lines leave out, folded: each record's time as the report prints
    it (the phone's local time), the UTC value Mabillon stores, the time as the source printed
    it, its file and locator, and its record id."""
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
    is in view on a row that is flagged or was not compared, where it explains the result,
    and in the sentence's fold on every other row."""
    how = f"<div class='meta'>{e(read_as(st, data)) or e(row.zone_label)}</div>"
    open_ = row.status in FLAGGED or row.status == "not_compared"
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
    reading words and one status. The column names are said once, above the rows."""
    out = [
        "<div class='tl-head'><span>The document states</span><span>Phone records</span>"
        "<span>Result</span></div><ol class='tl'>"
    ]
    for row in rows:
        st = row.stated
        seen = [c.record for lk in row.links for c in lk.shown] + [c.record for c in row.nearby]
        recs = "".join(link_block(row, lk, sources) for lk in row.links)
        if row.nearby:
            near = "".join(compared_line(c, sources) for c in row.nearby)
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


def gap_card(g: Gap, data: CaseRecords, sources: screen_records.Sources) -> str:
    """One quiet stretch: what the file holds none of and for how long, then from when to
    when. What was searched and the source's coverage stay on every card, in the report's own
    words. The phone is the heading above the cards; the pace caveat and the tier are said
    once per phone; the times as the report prints them, the stored UTC times and the record ids
    of the records on either side are in the card's fold."""
    either = (
        f"<p>Last before: {e(g.before.when())} <span class='mono'>{e(g.before.id)}</span>; "
        f"first after: {e(g.after.when())} <span class='mono'>{e(g.after.id)}</span>.</p>"
    )
    return (
        f"<div class='gap'><div class='stmt'>No {gap_what(g)} for {e(fmt_delta(g.seconds))}"
        f"</div><div class='span'>{clock(g.before)} to {clock(g.after)}</div><dl>"
        f"<dt>Pace</dt><dd>{g.per_day:.1f} a day; about {g.expected:.0f} would fall in this "
        "stretch at that pace.</dd>"
        f"<dt>Either side</dt><dd>Last record before: {place(g.before, sources)}. First after: "
        f"{place(g.after, sources)}.</dd>"
        f"{gap_facts(g, data)}</dl>{exported((g.before, g.after), data, either)}</div>"
    )


def gap_lists(views: Views, sources: screen_records.Sources) -> str:
    """Each phone's day strip and its quiet stretches, widest first, with one note per phone
    on the tier, the pace and how to read the times."""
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
        how = reading_note((r for g in mine for r in (g.before, g.after)), data, sources)
        said = " ".join(x for x in (e(GAP_TIERS), e(PACE_NOTE), how) if x)
        out.append(f"<p class='muted cited-note'>{said}</p>")
        out += [gap_card(g, data, sources) for g in wide]
        if threads:
            out.append(
                f"<details><summary>Quiet stretches inside single threads ({len(threads)})"
                f"</summary>{''.join(gap_card(g, data, sources) for g in threads)}</details>"
            )
    return "".join(out)
