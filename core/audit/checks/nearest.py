"""The nearest record: what an open check on a claim almost matched, for an expert to confirm.

Rule 1c (rules 0.9.0, Arsh, 2026-12-24). When every check on a core assumption stayed open, and
exactly one record says nearly what the claim says, the audit stores an inconclusive
`nearest_record` result that names the record and how the two differ. It decides nothing: the
claim stays unproven until an expert confirms that the claim is about that record and is wrong
about it (core/audit/near_miss.py), and only then is it contradicted.

The shapes are a closed list. Anything else shows nothing:

1. Near words: one message on the claim's phone and in the claim's time range, at most two words
   different from the quoted ones, unless a record or a confirmed fact says it is someone else's.
   Another app, or a side no confirmed link settles, is said.
2. Exact words, sent at another time than the claim gives them or on another app. A side no
   confirmed link settles is said here too.
3. A call between the same two sides that began in the minute the claim states, or the minute
   before or after it, off by 1 hour, 12 hours, 1 day or the zone's UTC offset. Not when any
   other call on the phone fits the claim's own time. When the claim states a length, only a call
   of that length.
4. The one call between the same two sides that began in the minute the claim states, when the
   other side placed it (caller check 1.2.0; rules draft 3, Arsh, 2026-12-24). Another call in
   the claim's time range may be the one it means, so those placed as claimed, and those the log
   leaves something open about, are named beside it.

When the difference is the time, it may be the zone Mabillon reads the claim in and not the
claim's error. So shapes 2 (time) and 3 are given only when the extraction itself records the
phone's zone, that zone is the one the claim is read in, and the result says the zone, where it
came from and the time as stored.

Left out on purpose, because they did badly when measured (rules draft 1, 2026-12-22): a call of
another length, fewer calls than claimed, and exact words from another party or sender.
"""

from __future__ import annotations

import json
import re
import sqlite3
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from difflib import SequenceMatcher
from typing import ClassVar
from zoneinfo import ZoneInfo

from core.audit import about_a_day
from core.audit.assumptions import CLAIM_ONLY_TEMPLATES, template_of
from core.audit.checks._common import (
    _MSG_SQL,
    CALL_CHANNEL,
    NOT_COPY,
    TEXT_MATCH,
    CaseData,
    Row,
    _message_row,
    _ts,
    calls_for_accounts,
    channel_maybe,
    channel_ok,
    fold_text,
    in_window,
    local_str,
    messages_with_text,
    other_form_rows,
    parties,
    result,
    sentences,
    tied_people,
    window_str,
)
from core.audit.checks.caller import CallerCheck
from core.audit.checks.sender import someone_else
from core.contracts import (
    Assumption,
    AssumptionParams,
    CheckOutcome,
    CheckResult,
    TimeWindow,
)
from core.zones import resolve_zone

MOST_WORDS = 2  # words that may differ
LEAST_WORDS = 4  # words a near quote needs, and `LEAST_EXACT` an exact one
LEAST_EXACT = 3
LEAST_SHARE = 0.6  # of the quoted words that must stand in the message
SAME_MESSAGE = timedelta(seconds=60)  # the same words this close are one message stored twice
_WORD = re.compile(r"[\w']+")
_SENTENCE_END = re.compile(r"(?<=[.!?\n])\s+")
_CLOCK = re.compile(r"\b(\d{1,2}):(\d{2})\s*([ap])\.?m\b", re.IGNORECASE)
_ONE = timedelta(minutes=1)
_CURLY = str.maketrans({"\u2018": "'", "\u2019": "'"})


@dataclass(frozen=True)
class _Word:
    folded: str
    start: int  # where it stands in the text it was read from
    end: int


@dataclass(frozen=True)
class _Found:
    row: Row
    searched: str
    said: list[str]
    timed: TimeWindow | None = None  # the difference is the time: the zone goes beside it


def _words(text: str) -> list[_Word]:
    """The words of a text, folded (case, curly apostrophes) to compare, and where each stands."""
    plain = text.translate(_CURLY)  # one character for one, so the spans fit the text
    return [_Word(m.group().casefold(), *m.span()) for m in _WORD.finditer(plain)]


def _written(text: str, words: list[_Word]) -> str:
    """The words in quotation marks exactly as the text has them, with what stands between them.
    Apart when that holds a quotation mark, which would end the quote early."""
    whole = text[words[0].start : words[-1].end]
    if not re.search(r'["\u201c\u201d]', whole):
        return f'"{whole}"'
    return " then ".join(f'"{text[w.start : w.end]}"' for w in words)


type _Change = tuple[list[_Word], list[_Word]]


def _changes(claim: list[_Word], record: list[_Word]) -> list[_Change]:
    """Each run of words that differs, as (the claim's, the record's)."""
    sm = SequenceMatcher(None, [w.folded for w in claim], [w.folded for w in record], False)
    return [(claim[a:b], record[c:d]) for op, a, b, c, d in sm.get_opcodes() if op != "equal"]


def _size(changes: list[_Change]) -> int:
    return sum(max(len(a), len(b)) for a, b in changes)


def _said(changes: list[_Change], quote: str, text: str) -> list[str]:
    """How the message (`text`) differs from the claim's `quote`, each word for word."""
    out = []
    for claim, record in changes:
        ours = _written(text, record) if record else ""
        theirs = _written(quote, claim) if claim else ""
        if ours and theirs:
            out.append(f"It says {ours} where the claim says {theirs}")
        elif ours:
            out.append(f"It also says {ours}, which the claim does not")
        else:
            out.append(f"It does not say {theirs}, which the claim does")
    return out


def _once(data: CaseData, rows: list[Row]) -> list[Row]:
    """One row per message: the same words within a minute of each other, from one sender as far
    as the rows say, are one message the phone or the tool stored twice."""
    tied = tied_people(data)

    def one_sender(a: Row, b: Row) -> bool:
        if a.sender not in data.accounts or b.sender not in data.accounts:
            return True  # one of the two does not say
        x, y = data.accounts[a.sender].key, data.accounts[b.sender].key
        return x == y or bool(tied.get(x, set()) & tied.get(y, set()))

    out: list[Row] = []
    for r in rows:
        words = [w.folded for w in _words(r.text or "")]
        if not any(
            words == [w.folded for w in _words(o.text or "")]
            and r.ts_utc is not None
            and o.ts_utc is not None
            and abs(r.ts_utc - o.ts_utc) <= SAME_MESSAGE
            and one_sender(r, o)
            for o in out
        ):
            out.append(r)
    return out


def _closest_words(quote: list[_Word], text: str) -> list[_Change] | None:
    """The smallest difference between the quote and a run of whole sentences of the message
    (the whole message included), when it is small enough; None otherwise."""
    ends = [m.start() for m in _SENTENCE_END.finditer(text)] + [len(text)]
    words, parts = _words(text), []
    for a, b in zip([0, *ends], ends, strict=False):
        if part := [w for w in words if a <= w.start < b]:
            parts.append(part)
    best: list[_Change] | None = None
    for i in range(len(parts)):
        run: list[_Word] = []
        for part in parts[i:]:
            run = run + part
            if len(run) > len(quote) + MOST_WORDS:
                break
            if len(run) < len(quote) - MOST_WORDS:
                continue
            changes = _changes(quote, run)
            n = _size(changes)
            near = 0 < n <= MOST_WORDS and (len(quote) - n) / len(quote) >= LEAST_SHARE
            if near and (best is None or n < _size(best)):
                best = changes
    return best


def _in_range(row: Row, windows: Sequence[TimeWindow]) -> bool:
    return row.ts_utc is not None and all(in_window(row.ts_utc, w) for w in windows)


def _ranges(
    a: Assumption, claim: Sequence[Assumption]
) -> tuple[list[TimeWindow], list[TimeWindow]] | None:
    """The claim's time range for a message this assumption quotes: its own, or those other core
    assumptions give the same words. Then, when nothing gives these words a time, every range the
    claim's core assumptions name for something else: a message outside one is not named, but
    none of them is the message's own time. Both empty for a claim that states no time; None when
    it writes a date with the wrong weekday, since which day it means is then open."""
    if a.params.window is not None:
        return [a.params.window], []
    if any(x.is_core and x.template_id in CLAIM_ONLY_TEMPLATES for x in claim):
        return None
    core = [(x.params, x.params.window) for x in claim if x.is_core and x.params.window]
    quote = fold_text(a.params.quoted_text or "")
    same = [w for p, w in core if p.quoted_text and fold_text(p.quoted_text) == quote]
    return same, [] if same else [w for _, w in core]


def recorded_zone(data: CaseData, p: AssumptionParams, windows: Iterable[TimeWindow]) -> str | None:
    """The zone the claim's time is read in, when every phone searched records that same zone in
    its own extraction. None when one records none, or only the zone an expert typed in stands
    for it, or the claim is read in another zone."""
    zones = {
        resolve_zone(tz)
        for did, tz in data.conn.execute("SELECT id, timezone FROM devices")
        if not p.device_ids or did in p.device_ids
    }
    read_in = {w.tz for w in windows}
    if len(zones) != 1 or None in zones or read_in != zones:
        return None
    return next(iter(read_in))


def _quoted(data: CaseData, a: Assumption, claim: Sequence[Assumption]) -> _Found | None:
    p = a.params
    quote = _words(p.quoted_text or "")
    sources = data.sources_for(p.device_ids)
    ranges = _ranges(a, claim)
    if ranges is None:
        return None
    windows, borrowed = ranges
    exact = [r for r in messages_with_text(data, p.quoted_text or "") if r.source_id in sources]
    # the same words in other capitals are the claim's words too, so they count beside them
    held = {r.id for r in exact}
    folded = [w.folded for w in quote]
    others = [
        r
        for r in _messages(data, sources)
        if r.id not in held and [w.folded for w in _words(r.text or "")] == folded
    ]
    if exact and not others:
        return _elsewhere(data, a, claim, quote, exact, windows, borrowed)
    if others:
        return None
    if len(quote) < LEAST_WORDS:
        return None
    # "on or about March 13": a close message a day away may be the claim's own, so it counts too
    looked = [about_a_day.reach(w) if about_a_day.words(w.raw) else w for w in windows]
    near: list[tuple[Row, list[_Change]]] = []
    for r in _messages(data, sources):
        # a message with no usable time may be in the range too, so it counts as a candidate;
        # so does one of any time when the claim gives these words none
        if windows and r.ts_utc is not None and not any(in_window(r.ts_utc, w) for w in looked):
            continue
        changes = _closest_words(quote, r.text or "")
        if changes is not None:
            near.append((r, changes))
    if len(_once(data, [r for r, _ in near])) != 1:
        return None
    row, changes = near[0]
    if (windows or borrowed) and not _in_range(row, [*windows, *borrowed]):
        return None
    other = _whose(data, a, claim, row)
    if other is None:
        return None
    when = "; ".join(window_str(w) for w in windows)
    return _Found(
        row,
        f'Messages in {", ".join(sources)} for "{p.quoted_text}" ({TEXT_MATCH}), then for a '
        f"message at most {MOST_WORDS} words different" + _when(when, borrowed),
        [
            "None has these words",
            "One message is close: " + _at(data, row),
            *other,
            *_said(changes, p.quoted_text or "", row.text or ""),
        ],
    )


def _when(when: str, borrowed: list[TimeWindow]) -> str:
    if when:
        return f"; window {when}"
    return f"; the claim states no time{' for these words' if borrowed else ''}"


def _on_app(row: Row, channels: list[str]) -> str:
    stored = f", stored as {row.service.upper()}" if row.service else ""
    if channel_maybe(row, channels):  # a phone's own message may be the iMessage or SMS claimed
        return (
            f"It is on {row.app}{stored}, which does not settle whether it was sent as the claim "
            f"says ({', '.join(channels)})"
        )
    return f"It is on {row.app}{stored}, and the claim says {', '.join(channels)}"


def _whose(
    data: CaseData, a: Assumption, claim: Sequence[Assumption], row: Row
) -> list[str] | None:
    """What a near-words message does not show about who and where: another app, or a side no
    record or confirmed fact settles, each said. None when one says the message is someone
    else's: then the claim is not about it."""
    same = _same_words(a, claim)
    out = []
    for channels in sorted({tuple(x.params.channels) for x in same}):
        named = [c for c in channels if c.strip().lower() != CALL_CHANNEL]
        if named and not channel_ok(row, named):
            out.append(_on_app(row, named))
    who = _who(data, same, row)
    return None if who is None else [*out, *who]


def _same_words(a: Assumption, claim: Sequence[Assumption]) -> list[Assumption]:
    """Every core assumption that quotes these words, so each of them says the same."""
    quote = fold_text(a.params.quoted_text or "")
    others = [
        x
        for x in claim
        if x.is_core and x.id != a.id and fold_text(x.params.quoted_text or "") == quote
    ]
    return sorted([a, *others], key=lambda x: x.id)


def _who(data: CaseData, same: Sequence[Assumption], row: Row) -> list[str] | None:
    """Each side of the claim that no record or confirmed fact puts on this message; None when
    one says the message is someone else's."""
    tied = tied_people(data)
    people = {pid for x in same for pid in x.params.person_ids}
    out = []
    senders = {
        p.label: p for x in same if x.template_id == "sender" for p in parties(data, x.params)
    }
    for party in senders.values():
        if row.sender not in data.accounts:
            out.append("Who sent it is not recorded")
        elif row.sender not in data.account_ids(party.keys):
            if someone_else(data, row, party.keys, tied):
                return None
            out.append(f"No confirmed link ties its sender to {party.label}")
    for party in {p.label: p for x in same for p in parties(data, x.params)}.values():
        ids = data.account_ids(party.keys)
        if party.label in senders or row.accounts & ids:
            continue
        others = [data.accounts[x] for x in row.accounts if x in data.accounts]
        theirs = [x for x in others if not x.is_owner]
        if any(data.accounts[x].is_owner for x in ids) and len(theirs) == len(others):
            continue  # the phone's own side, which its log leaves out
        if any((who := tied.get(x.key, set())) and not who & people for x in theirs):
            return None
        out.append(
            f"No confirmed link ties anyone on it to {party.label}"
            if theirs
            else f"It does not record {party.label} on it"
        )
    return list(dict.fromkeys(out))


def _elsewhere(
    data: CaseData,
    a: Assumption,
    claim: Sequence[Assumption],
    quote: list[_Word],
    exact: list[Row],
    windows: list[TimeWindow],
    borrowed: list[TimeWindow],
) -> _Found | None:
    """Shape 2: the one message with the claim's exact words, at another time than the claim gives
    them (`windows`) or on another app. Nothing when its sender or party is what differs: whose
    account it is may only not be tied to anyone yet, and such a near miss invited wrong confirms
    (rules draft 1). On another app its accounts are other accounts by nature, so a side no
    confirmed link settles is said, and nothing is named only when it is someone else's."""
    p = a.params
    rows = _once(data, exact)
    if len(rows) != 1 or len(quote) < LEAST_EXACT:
        return None
    row = rows[0]
    if [w.folded for w in _words(row.text or "")] != [w.folded for w in quote]:
        return None  # the words stand inside a longer message
    channels = [c for c in p.channels if c.strip().lower() != CALL_CHANNEL]
    # a phone's own message with no service stored may be the iMessage or SMS the claim names
    other_app = (
        bool(channels) and not channel_ok(row, channels) and not channel_maybe(row, channels)
    )
    if windows and row.ts_utc is None:
        return None
    # nor one outside the times the claim gives to its other parts, as for near words
    if borrowed and not _in_range(row, borrowed):
        return None
    # a claim may give the same words two times: a message at either is not at another time
    given = [x.params.window for x in _same_words(a, claim) if x.params.window is not None]
    other_time = bool(windows) and not any(_in_range(row, [w]) for w in given)
    if not other_app and not other_time:
        return None
    found = [data.account_ids(x.keys) for x in parties(data, p)]
    if not other_app and any(ids and not row.accounts & ids for ids in found):
        return None
    who = _who(data, _same_words(a, claim), row)
    if who is None:
        return None
    if other_time and any(about_a_day.words(w.raw) for w in windows):
        return None  # "on or about March 13": a message a day away is no error of the claim's
    if other_time and recorded_zone(data, p, windows) is None:
        return None
    said = ["One message has these exact words: " + _at(data, row)]
    if other_app:
        said.append(_on_app(row, channels))
    if other_time:
        said.append("Its time is outside the claim's time range")
    said += who
    when = "; ".join(window_str(w) for w in windows)
    return _Found(
        row,
        f'Messages in {", ".join(data.sources_for(p.device_ids))} for "{p.quoted_text}" '
        f"({TEXT_MATCH})" + _when(when, borrowed),
        said,
        timed=windows[0] if other_time else None,
    )


def _messages(data: CaseData, sources: list[str]) -> Iterable[Row]:
    """Every message on the sources with words of its own; read once per CaseData."""
    held: dict[str, list[Row]] = data.__dict__.setdefault("_nearest_messages", {})
    for sid in sources:
        if sid not in held:
            sql = f"{_MSG_SQL} WHERE m.source_id = ? AND {NOT_COPY} ORDER BY m.id"  # noqa: S608
            held[sid] = [_message_row(r, data) for r in data.conn.execute(sql, (sid,)) if r[6]]
        yield from held[sid]


def _call(data: CaseData, a: Assumption) -> _Found | None:
    """Shape 3: the one call between the same two sides that is off by a listed step."""
    p = a.params
    w = p.window
    minute = _stated(w) if w is not None else None
    if w is None or minute is None or about_a_day.words(w.raw):
        return None
    zone = recorded_zone(data, p, [w])
    if zone is None:
        return None
    sources = data.sources_for(p.device_ids)
    sides = [data.account_ids(x.keys) for x in parties(data, p)]
    if not sides or not all(sides):
        return None
    apps = {c.strip().lower() for c in p.channels} - {CALL_CHANNEL}
    # The phone's own line may be missing on its own log, so a call between two sides needs the
    # other one on it. With one side named, the other is the one phone searched.
    own = [i for i, s in enumerate(sides) if any(data.accounts[x].is_owner for x in s)]
    if len(sides) == 1:
        if len(p.device_ids) != 1 or own:
            return None
        others = sides
    else:
        others = [s for i, s in enumerate(sides) if i not in own[:1]]
    between = [
        r
        for r in calls_for_accounts(data, set().union(*sides))
        if r.source_id in sources
        and all(r.accounts & s for s in others)
        and (not apps or r.app.strip().lower() in apps | {"unknown"})
    ]
    if any(r.ts_utc is None for r in between):
        return None  # an undated call may be the claim's own
    # Any call at the claim's own time may be the one it means, whoever it is with (the
    # two-people-one-name trap of case04 to case06). So may one that says neither when it began
    # nor who else was on it, unless it is on another app than the one the claim names.
    for sid, app, frm, to, ts in data.conn.execute(
        "SELECT source_id, app, from_account_id, to_account_id, ts_utc FROM calls"
    ):
        began = _ts(ts)
        named = [x for x in (frm, to) if x in data.accounts and not data.accounts[x].is_owner]
        on_app = not apps or app.strip().lower() in apps | {"unknown"}
        if sid in sources and (in_window(began, w) if began else on_app and not named):
            return None
    # So may an undated call on a number that may be one of theirs in another spelling, or that
    # names one line twice: the time check holds it open the same way.
    keys = [x.keys for x in parties(data, p)]
    if len(keys) == 1:  # the other side is the phone's owner
        mine = [x for x in data.accounts.values() if x.is_owner and x.device_id in p.device_ids]
        keys.append({x.key for x in mine})
        sides = [*sides, {x.id for x in mine}]
    held, _ = other_form_rows(
        data,
        (keys[0], keys[1]),
        (sides[0], sides[1]),
        sources,
        sorted(apps) or [CALL_CHANNEL],
        w,
        messages=False,
    )
    if any(r.ts_utc is None for r in held):
        return None
    offset = minute.utcoffset() or timedelta(0)
    steps = {
        timedelta(hours=1): "one hour",
        timedelta(hours=12): "12 hours",
        timedelta(days=1): "one day",
    }
    if offset:
        steps.setdefault(abs(offset), f"{_hours(abs(offset))}, the zone's offset from UTC")
    close: list[tuple[Row, str]] = []
    for r in between:
        for step, said in steps.items():
            for at, way in ((minute - step, "earlier"), (minute + step, "later")):
                if at - _ONE <= r.ts_utc < at + 2 * _ONE:  # type: ignore[operator]
                    close.append((r, f"{said} {way}"))
    # a call of another length is not the claim's; one of no recorded length may be
    if (length := p.duration_s) is not None:
        if any(r.duration_s is None for r, _ in close):
            return None
        close = [(r, s) for r, s in close if length[0] <= (r.duration_s or 0) <= length[1]]
    lasting = f" lasting {length[0]} to {length[1]} s" if length else ""
    # one call logged twice (the phone's log and the app's) begins in one minute
    if len({_minute(r) for r, _ in close}) != 1:
        return None
    row, step = close[0]
    more = list({r.id: r for r, _ in close if r.id != row.id}.values())
    # placed by both sides, or not known by which: two calls, and either may be the claim's
    if more and len({_placed(data, r) for r in (row, *more)}) + (_placed(data, row) is None) > 1:
        return None
    return _Found(
        row,
        f"Calls between the two sides{lasting} in {', '.join(sources)}; window {window_str(w)}",
        [
            "None is in the window",
            f"One call is close: {_at(data, row)}, {step}",
            _logged(data, row),
            *(
                [f"The log does not name its app, and the claim says {', '.join(sorted(apps))}"]
                if apps and row.app.strip().lower() not in apps
                else []
            ),
            *_twice(data, more),
        ],
        timed=w,
    )


def _other_way(data: CaseData, a: Assumption) -> _Found | None:
    """Shape 4: the call that began in the stated minute, placed by the other side."""
    p = a.params
    read = CallerCheck().other_way(p, data)
    if read is None or p.window is None or about_a_day.words(p.window.raw):
        return None  # "on or about March 13": the claim's own call may be on a day near it
    named, as_claimed, unsettled = read
    ids = {x for side in parties(data, p) for x in data.account_ids(side.keys)}
    calls = {r.id: r for r in calls_for_accounts(data, ids)}
    calls |= {r.id: r for r in _calls_by_id(data, set(unsettled) - set(calls))}
    if not set(named) <= set(calls):
        return None
    first, *more = (calls[i] for i in named)
    said = [
        f"One call began in the minute the claim states: {_at(data, first)}",
        "It was placed by the other side",
    ]
    said += _twice(data, more)
    if as_claimed:
        n = len(as_claimed)
        said.append(
            f"{n} other call{'' if n == 1 else 's'} in the claim's time range "
            f"{'was' if n == 1 else 'were'} placed as the claim says, so the claim may mean "
            f"{'that one' if n == 1 else 'one of those'}: "
            + ", ".join(_at(data, calls[i]) for i in as_claimed)
        )
    if unsettled:
        n = len(unsettled)
        if a.params.duration_s is not None:  # the claim gives a length, and a call may have none
            unsettled = {
                i: f"{why} and has no recorded length" if calls[i].duration_s is None else why
                for i, why in unsettled.items()
            }
        said.append(
            f"{n} other call{'' if n == 1 else 's'} in the claim's time range may be the one it "
            "means too, since the log leaves something open: "
            + "; ".join(f"{_at(data, calls[i])} {why}" for i, why in unsettled.items())
        )
    return _Found(
        first,
        f"Calls between the two sides in {', '.join(data.sources_for(p.device_ids))}; "
        f"window {window_str(p.window)}",
        said,
    )


def _calls_by_id(data: CaseData, ids: set[str]) -> list[Row]:
    """Calls that name neither party's accounts, for their time only."""
    return [
        Row(cid, "call", sid, app, None, (), _ts(ts), raw, None, dur)
        for cid, sid, app, ts, raw, dur in data.conn.execute(
            "SELECT id, source_id, app, ts_utc, ts_raw, duration_s FROM calls"
            " WHERE id IN (SELECT value FROM json_each(?))",
            (json.dumps(sorted(ids)),),
        )
    ]


def _placed(data: CaseData, r: Row) -> bool | None:
    """True when the phone placed the call, False when the other side did; None if not known."""
    return data.accounts[r.sender].is_owner if r.sender in data.accounts else None


def _logged(data: CaseData, r: Row) -> str:
    """Which way the log has the call, as it writes it: the claim may say who placed it."""
    (way,) = data.conn.execute("SELECT direction FROM calls WHERE id = ?", (r.id,)).fetchone()
    if way in ("outgoing", "incoming", "missed"):
        return f"The phone logged it as {way}"
    return "The log does not say who placed it"


def _twice(data: CaseData, more: list[Row]) -> list[str]:
    return more and [
        f"{', '.join(_at(data, r) for r in more)} began in the same minute and was placed the "
        "same way, so it may be this call stored twice"
    ]


def _stated(w: TimeWindow) -> datetime | None:
    """The one minute the claim's words state ("at approximately 1:40 p.m."), in the claim's
    zone, when the window holds it; None for a range, several times or a time in words."""
    clocks = list(_CLOCK.finditer(w.raw))
    if len(clocks) != 1:
        return None
    m = clocks[0]
    hour = int(m.group(1)) % 12 + (12 if m.group(3).lower() == "p" else 0)
    middle = (w.start_utc + (w.end_utc - w.start_utc) / 2).astimezone(ZoneInfo(w.tz))
    if int(m.group(2)) > 59:
        return None
    minute = middle.replace(hour=hour, minute=int(m.group(2)), second=0, microsecond=0)
    return minute if in_window(minute, w) else None


def _minute(r: Row) -> datetime | None:
    return r.ts_utc.replace(second=0, microsecond=0) if r.ts_utc else None


def _hours(t: timedelta) -> str:
    h, m = divmod(int(t.total_seconds() // 60), 60)
    return f"{h} hours" + (f" {m} minutes" if m else "")


def _at(data: CaseData, row: Row) -> str:
    return f"{row.id} at {local_str(data, row)}"


def _stored(data: CaseData, row: Row) -> str:
    return f"{row.ts_raw or 'not kept'} ({row.ts_utc:%Y-%m-%d %H:%M:%S} UTC)"


class NearestRecordCheck:
    """Runs after an assumption's own checks (`after`), never as one of them: a result beside a
    passing check would unsettle it, so it exists only where every check stayed open."""

    name: ClassVar[str] = "nearest_record"
    # 1.1.0: shape 4, a call in the stated minute that the other side placed (rules draft 3)
    # 1.1.1: another time is no near miss when the claim's date is approximate (`about_a_day`)
    version: ClassVar[str] = "1.1.1"

    def applies_to(self, assumption: Assumption) -> bool:
        return False

    def run(self, assumption: Assumption, conn: sqlite3.Connection) -> CheckResult:
        return result(
            assumption.id,
            self.name,
            self.version,
            CheckOutcome.INCONCLUSIVE,
            "Nothing: the nearest record is read after an assumption's own checks.",
            "Not checked.",
        )

    def after(
        self,
        claim: Sequence[Assumption],
        checks: Sequence[CheckResult],
        conn: sqlite3.Connection,
    ) -> list[CheckResult]:
        """The nearest record of each core assumption of one claim whose checks all stayed open
        and that one record of the closed list almost matches."""
        out: list[CheckResult] = []
        data: CaseData | None = None
        for a in claim:
            mine = [c for c in checks if c.assumption_id == a.id]
            if (
                not a.is_core
                or not mine
                or any(c.outcome is not CheckOutcome.INCONCLUSIVE for c in mine)
                or template_of(a) is None
            ):
                continue
            data = data or CaseData(conn)
            names = {c.check_name for c in mine}
            if a.params.quoted_text and names & {"sender", "time"}:
                found = _quoted(data, a, claim)
            elif "time" in names:
                found = _call(data, a)
            elif "caller" in names:
                found = _other_way(data, a)
            else:
                found = None
            # who first wrote a forwarded message's words is not recorded, so it is no one's
            if found is None or found.row.id in data.forwarded:
                continue
            zone = ""
            if (w := found.timed) is not None:
                zone = (
                    f"Time zone used: {w.tz}, recorded in the extraction. "
                    f"Time as stored: {_stored(data, found.row)}"
                )
            out.append(
                result(
                    a.id,
                    self.name,
                    self.version,
                    CheckOutcome.INCONCLUSIVE,
                    sentences(found.searched),
                    sentences(found.said, zone),
                    [found.row.id],
                    [found.row.source_id],
                )
            )
        return out
