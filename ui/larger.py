"""What a curated report leaves out, on Quoted messages (/selection) of a case that also holds a
larger file of the same phone (core/selection/paired.py): in view how much the larger file holds
that the report does not, and under each claim the records near its own; in the page's last fold
how the two were compared, with every count and every record that code could not place.

The exported report prints the same check in full (core/report/paired.py), and each claim's page
links to its list here by the same anchor. The records listed and the numbers are the same.
Records are observed; pairing, states and distances are derived by code, and none of it changes a
verdict.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import datetime
from itertools import islice
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from core.enrich.local_time import format_local
from core.report.fmt import e, q
from core.report.paired import SHOW, SHOW_RECORDS, SHOW_THREADS, anchor, not_found
from core.selection.audit import gap_text
from core.selection.paired import ClaimNearby, Match, Nearby, Pair, PairedCheck, Rec
from ui import parts as k
from ui.around import para
from ui.pages import link
from ui.talk import (
    SIDE,
    Call,
    Files,
    Shown,
    by_day,
    call_length,
    call_row,
    days,
    number,
    stored,
    upper,
)

UNTRIED = "is not yet checked on real Cellebrite or AXIOM exports: synthetic data only."


def section(files: Files, check: PairedCheck) -> str:
    """What each larger file holds that the curated report does not; "" when the case holds no
    such pair."""
    if not check.pairs:
        return ""
    out = []
    for i, p in enumerate(check.pairs):
        named = " id='paired-audit'" if i == 0 else ""
        out.append(f"<h2{named}>Left out of {q(p.report.file_name)}</h2><p>{_holds(p)}</p>")
        out.append(_near_claims(files, p, i, [c for c in check.claims if c.pair is p]))
    note = []
    if any(c.pair.listed for c in check.claims):
        note.append("Near a claim means within an hour of a record it quotes or rests on.")
    note += [
        f"The case holds no larger file of the phone in {q(s.file_name)}, so that report is not "
        "compared."
        for s in check.unpaired
    ]
    note.append(f"This comparison {UNTRIED}")
    return f"{''.join(out)}<p class='pl-note'>{' '.join(note)}</p>"


def _holds(p: Pair) -> str:
    """What the larger file holds that the report does not, for none, one and many."""
    full, report = q(p.full.file_name), q(p.report.file_name)
    same = f"{full} is a larger file of the same phone."
    if not p.listed:
        return f"{same} {e(p.not_listed_why or '')}"
    threads = p.missing_threads()
    msgs, calls = (p.full_count(kind, "not_in_report") for kind in ("message", "call"))
    held = []
    if msgs:
        held.append(f"{k.count(msgs, 'message')} in {k.count(len(threads), 'conversation')}")
    if calls:
        held.append(k.count(calls, "call"))
    if not held:
        return f"{same} It holds no message or call that {report} can be shown to leave out."
    said = f"{same} It holds {k.listed(held)} that {report} does not."
    whole = sum(1 for *_, none in threads if none)
    if not whole:
        return said
    if whole == len(threads):
        which = "The conversation is not" if whole == 1 else "None of the conversations is"
    else:
        which = f"{upper(number(whole))} of the conversations {'is' if whole == 1 else 'are'} not"
    return f"{said} {which} in {report} at all."


def _near_claims(files: Files, p: Pair, i: int, claims: Sequence[ClaimNearby]) -> str:
    """The records left out near each claim's own, a fold a claim, then the claims with none."""
    if not claims:
        return "<p>No claim uses a record of these two files.</p>"

    def name(c: ClaimNearby) -> str:
        return (
            f"<a id='{e(anchor(c.claim_id, i))}' href='{e(link('/claim', id=c.claim_id))}'>"
            f"{e(c.claim_name)}</a>"
        )

    if not p.listed:
        return f"<p>Claims that use records of these two files: {k.listed(map(name, claims))}.</p>"
    found = {m.record.id: m for m in p.matches}
    rows = [
        f"<details id='{e(anchor(c.claim_id, i))}'><summary>Near {e(c.claim_name)}: "
        f"{k.count(c.total, 'record')}</summary>{_near(files, c, found)}</details>"
        for c in claims
        if c.total
    ]
    none = [name(c) for c in claims if not c.total]
    if none:
        rows.append(f"<p>Nothing near {k.listed(none)}.</p>")
    return f"<div class='pl-card'>{''.join(rows)}</div>"


def _near(files: Files, c: ClaimNearby, found: Mapping[str, Match]) -> str:
    """The records near one claim's own that the report lists, by conversation (the claim's own
    first) and in time order."""
    n = len(c.anchors)
    claim = f"<a href='{e(link('/claim', id=c.claim_id))}'>{e(c.claim_name)}</a>"
    said = (
        f"{upper(number(n))} record{'' if n == 1 else 's'} of these two files "
        f"{'is' if n == 1 else 'are'} evidence for {claim} or quoted in its paragraph. The time at "
        f"the right is from {'it' if n == 1 else 'the nearest of them'}."
    )
    if c.untimed:
        few = len(c.untimed)
        said += f" {upper(number(few))} {'has' if few == 1 else 'have'} no time."
    out = [f"<p>{said}</p>"]
    left = SHOW
    for g in c.groups:
        items = sorted(g.items[:left], key=lambda x: (x.record.ts, x.record.id))
        left -= len(items)
        if not items:
            break
        far = {x.record.id: _far(x, _when(c.pair, x.anchor_id, found)) for x in items}
        if g.thread_id is None:
            calls = [_call(x.record, c.pair) for x in items]
            out.append(by_day([call_row(x, far[x.id]) for x in calls], "Calls"))
            continue
        beside = f"{q(g.app)} with {q(g.title)}" if g.title else f"{q(g.app)}, no name"
        if g.has_anchor:
            beside += ", the claim's own conversation"
        if g.whole:
            beside += f", not in {q(c.pair.report.file_name)} at all"
        notes = {
            rid: f"<a href='{e(link('/selection/context', id=rid))}'>{how_far}</a>"
            for rid, how_far in far.items()
        }
        out.append(days(files.messages(list(notes)), Shown(notes), beside))
    more = c.total - SHOW
    are = "is" if more == 1 else "are"
    return "".join(out) + (f"<p>{more:,} more {are} not listed.</p>" if more > 0 else "")


def _when(p: Pair, record_id: str, found: Mapping[str, Match]) -> datetime | None:
    """When a claim's record was, as the larger file has it when the record is found there."""
    m = found.get(record_id)
    if m is None:
        return p.full_records[record_id].ts
    return p.full_records[m.candidates[0]].ts if m.state == "matched" else m.record.ts


def _far(n: Nearby, near: datetime | None) -> str:
    """How long before or after the claim's nearest record: "3 min after"."""
    after = n.record.ts is not None and near is not None and n.record.ts >= near
    return f"{gap_text(n.distance_s)} {'after' if after else 'before'}"


def _call(r: Rec, p: Pair) -> Call:
    """A call of the larger file, as a conversation draws one."""
    zone = _zone(p.full.zone)
    at = r.ts.astimezone(zone) if r.ts and zone else r.ts
    return Call(
        r.id, r.source_id, r.locator, r.app, r.direction, at, r.ts, r.ts_raw, r.duration_s,
        r.party or "an unknown account", named=True, two_lengths=r.two_lengths,
    )  # fmt: skip


def _zone(name: str | None) -> ZoneInfo | None:
    """The time zone a file states for its phone; None for none, and for one not known here."""
    try:
        return ZoneInfo(name) if name else None
    except (ZoneInfoNotFoundError, ValueError):
        return None


# ---------------------------------------------------------------- how they were compared


def record(files: Files, check: PairedCheck) -> str:
    """For the page's last fold: how the two files were compared, or why none was."""
    if not check.pairs:
        return _not_compared(check)
    out = para(
        "A curated report is compared with a larger file of the same phone by code, no AI. A "
        "record of the report found more than once, and a record near one that was not found, may "
        "be in the report and is never counted as left out."
    )
    for p in check.pairs:
        out += _compared(files, p, [c for c in check.claims if c.pair is p])
    out += "".join(
        f"<p>{q(s.file_name)} is not compared: no larger file in the case lists an account of its "
        "phone and states the same model.</p>"
        for s in check.unpaired
    )
    if check.no_records:
        names = k.listed(e(name) for _, name in check.no_records)
        out += (
            f"<p>{names} {'has' if len(check.no_records) == 1 else 'have'} no quoted message or "
            "evidence in a file that was compared, so nothing is near.</p>"
        )
    return out


def _not_compared(check: PairedCheck) -> str:
    if not check.unpaired:
        return (
            "<p>No phone file in the case is marked as a curated report, so there is none to "
            "compare with a larger file of the same phone.</p>"
        )
    if not check.larger:
        return (
            "<p>The case holds no larger file, a UFDR or a full extraction, to compare a curated "
            f"report with, so what it left out cannot be listed. That comparison {UNTRIED}</p>"
        )
    names = k.listed(q(s.file_name) for s in check.unpaired)
    return (
        f"<p>No larger file in the case lists an account of the phone in {names} and states the "
        f"same model, so what the report left out cannot be listed. That comparison {UNTRIED}</p>"
    )


_KINDS = (("message", "Messages"), ("call", "Calls"), ("contact", "Contacts"))


def _compared(files: Files, p: Pair, claims: Sequence[ClaimNearby]) -> str:
    """One pair: why it is one phone, what was found, and what is not counted."""
    report, full = q(p.report.file_name), q(p.full.file_name)
    accounts = k.listed(q(b) for b in p.basis)
    out = (
        f"<p>{report} and {full} are read as one phone (derived): both state the same model and "
        f"list its account{'' if len(p.basis) == 1 else 's'} {accounts}.</p>"
    )
    rows = "".join(
        f"<tr><td>{label}</td><td>{p.total(kind):,}</td><td>{p.count(kind, 'matched'):,}</td>"
        f"<td>{p.count(kind, 'ambiguous'):,}</td><td>{p.count(kind, 'unmatched'):,}</td>"
        f"<td>{f'{p.full_count(kind, "not_in_report"):,}' if p.listed else 'not listed'}</td></tr>"
        for kind, label in _KINDS
    )
    out += _table(
        "What each file holds",
        ("Records", f"In {report}", "Found once", "More than once", "Not found",
         f"Only in {full}"), rows,
    )  # fmt: skip
    out += _not_counted(p) + _odd(p)
    return out + _conversations(p) + _values(files, p, claims)


def _conversations(p: Pair) -> str:
    """The conversations with messages that only the larger file holds."""
    threads = p.missing_threads()
    if not threads:
        return ""
    report, full = q(p.report.file_name), q(p.full.file_name)
    rows = "".join(
        f"<tr><td class='w'>{q(title or tid)}</td><td>{q(app)}</td><td>{n:,}</td>"
        f"<td>{'None of it' if none else 'Part of it'}</td></tr>"
        for tid, title, app, n, none in threads[:SHOW_THREADS]
    )
    more = len(threads) - SHOW_THREADS
    return (
        f"<p>Conversations of {full} with messages that {report} does not hold:</p>"
        + _table(
            "Conversations with messages that only one file holds",
            ("Conversation", "App", "Messages", f"In {report}"),
            rows,
        )
        + (f"<p>{k.count(more, 'more conversation')} not listed.</p>" if more > 0 else "")
    )


def _table(name: str, heads: Sequence[str], rows: str) -> str:
    return k.wide(
        f"<table><thead><tr>{''.join(f'<th>{h}</th>' for h in heads)}</tr></thead>"
        f"<tbody>{rows}</tbody></table>",
        name,
    )


def _not_counted(p: Pair) -> str:
    """The records of the larger file that are not counted as left out, and why."""
    if not p.listed:
        return ""
    later = list(p.full_state.values()).count("not_compared")
    said = []
    if may := p.may_be(other_app=False):
        said.append(
            f"{k.count(may, 'record')} may be in the report in another form: a record of the "
            "report could be one of several, or one not found is near in the same app and "
            "direction."
        )
    if other := p.may_be(other_app=True):
        said.append(
            f"{k.count(other, 'record')} may be in the report under another app name, since two "
            "tools can name one app differently or not name it."
        )
    if later:
        said.append(
            f"{k.count(later, 'record')} {'is' if later == 1 else 'are'} dated after the report "
            f"was made, or {'has' if later == 1 else 'have'} no time (a contact never has one), so "
            "the report may not have been able to hold "
            f"{'it' if later == 1 else 'them'}."
        )
    return para("Not counted as left out:", *said) if said else ""


def _odd(p: Pair) -> str:
    """The records of the report that were not found, or found more than once."""
    odd = [m for m in p.matches if m.state != "matched"]
    report, full = q(p.report.file_name), q(p.full.file_name)
    if not odd:
        return f"<p>Every record of {report} was found exactly once in {full}.</p>"
    more = len(odd) - SHOW_RECORDS
    return (
        f"<p>{k.count(len(odd), 'record')} of {report} {'was' if len(odd) == 1 else 'were'} not "
        f"found in {full}, or found more than once:</p><ul>"
        + "".join(f"<li>{_oddly(m, p)}</li>" for m in odd[:SHOW_RECORDS])
        + "</ul>"
        + (f"<p>{more:,} more not listed.</p>" if more > 0 else "")
    )


def _oddly(m: Match, p: Pair) -> str:
    r = m.record
    if r.kind == "contact":
        what = q(f"{r.text} ({r.party})")
    elif r.kind == "call":
        what = f"{e(r.direction)} call, {call_length(r.duration_s, r.two_lengths)}"
    else:
        what = f"“{q(r.text)}”" if r.text else "no text"
    at = "" if r.kind == "contact" else f", {q(format_local(r.ts, _zone(p.report.zone), r.ts_raw))}"
    state = (
        not_found(m, p)
        if m.state == "unmatched"
        else f"found {len(m.candidates):,} times, or another record of the report could be the "
        "same one, so code does not decide which"
    )
    return f"{e(r.kind.capitalize())} {q(r.locator)}{at}: {what}: {state}."


def _values(files: Files, p: Pair, claims: Sequence[ClaimNearby]) -> str:
    """The stored values of the records listed near the claims, each once."""
    near = dict.fromkeys(x.record.id for c in claims for x in islice(c.ordered(), SHOW))
    if not near:
        return ""
    recs = [p.full_records[rid] for rid in islice(near, SIDE)]
    msgs = files.messages([r.id for r in recs if r.kind == "message"])
    calls = [_call(r, p) for r in recs if r.kind == "call"]
    first = f" The first {len(recs)} are here." if len(recs) < len(near) else ""
    return (
        f"<p>The records near a claim that only {q(p.full.file_name)} holds, as it holds them."
        f"{first}</p>{stored(files, msgs, calls, named=True)}"
    )
