"""What else the case holds around a conversation: the pauses beside it, the gaps the Gaps page
lists there, the same phone's other conversations at the time, who else quotes, prints or tags
the same messages, and the same people's other conversations, on any phone of the case.

Facts for the last fold of the pages that draw a conversation (ui/talk.py), each worked out by
code from the stored records and none of them a finding: a gap is stated, never explained, and
no link between two accounts is made here (core/restore/view.py).
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from itertools import islice, pairwise
from typing import Literal

from core.report.fmt import e, q, value
from core.report.restore import NO_RELATED
from core.report.selection import anchor
from core.restore.view import Related, identifier_key, related_threads, thread_info
from core.selection.audit import Mark, Passage, Unit, gap_text
from core.selection.parties import chats, two_conversations
from core.selection.picks import COPY_WINDOW
from core.timeline.gaps import MIN_EXPECTED
from core.timeline.records import parse_utc
from core.timeline.settings import Settings
from core.usable_time import usable_sql
from ui import parts as k
from ui.pages import link
from ui.talk import Files, Talk, clock, day, days, month_day, number, stored, upper


def para(*sentences: str) -> str:
    """Sentences as one paragraph; "" when there is none."""
    words = " ".join(s for s in sentences if s)
    return f"<p>{words}</p>" if words else ""


# ---------------------------------------------------------------- the pauses, and the gaps in them


def pauses(talk: Talk, a: int, b: int) -> str:
    """How long the conversation paused before and after messages a to b, in sentences."""
    these = "this one" if a == b else "these"
    before, after = talk.pause(a - 1), talk.pause(b)
    first, last = a == 0, b == len(talk.ids) - 1
    holds = f"{q(talk.info.file_name)} holds no"
    if first and last:
        return f"{holds} other message in this conversation."
    if before is not None and after is not None:
        return (
            f"The message before {these} came {gap_text(before)} earlier, the next one "
            f"{gap_text(after)} later."
        )
    said = []
    if first:
        said.append(f"{holds} earlier message in this conversation.")
    elif before is not None:
        said.append(f"The message before {these} came {gap_text(before)} earlier.")
    if last:
        said.append(f"{holds} later message in this conversation.")
    elif after is not None:
        said.append(f"The message after {these} came {gap_text(after)} later.")
    return " ".join(said)


Scope = Literal["phone", "app", "thread"]


@dataclass(frozen=True)
class Gap:
    """A gap the Gaps page lists, at the widest level that has it."""

    scope: Scope
    start: datetime
    end: datetime

    @property
    def length(self) -> str:
        return gap_text((self.end - self.start).total_seconds())


def gaps(talk: Talk, lo: datetime | None, hi: datetime | None, s: Settings) -> list[Gap]:
    """The gaps the Gaps page lists between two messages of a conversation that follow each
    other: on this phone as a whole, in this app, in this conversation. None for a message the
    conversation does not have: then only a gap that starts, or ends, at the other one.

    core/timeline/gaps.py find_gaps works out every gap of the case, which takes seconds in a
    large one. This is its rule between these two times alone; a test holds the two equal."""
    least = s.gap_hours * 3600
    if (lo and hi and (hi - lo).total_seconds() < least) or not (lo or hi):
        return []
    found: list[Gap] = []
    for scope, pace, times in _series(talk, lo, hi):
        for x, y in pairwise(times):
            length = (y - x).total_seconds()
            if length < least or pace * length < MIN_EXPECTED:
                continue
            if not any(w.scope != scope and w.start <= x and y <= w.end for w in found):
                found.append(Gap(scope, x, y))
    return sorted(found, key=lambda g: g.start)


_PHONE = (
    "SELECT ts_utc AS t FROM messages WHERE source_id = :source"
    " UNION ALL SELECT ts_utc FROM calls WHERE source_id = :source"
)
_APP = (
    "SELECT ts_utc AS t FROM messages WHERE thread_id IN"
    " (SELECT id FROM threads WHERE source_id = :source AND app = :app)"
)
# the form every importer stores a time in, and a usable one
_IMPORTED = "(SELECT imported_at_utc FROM sources WHERE id = :source)"
_READ = f"t GLOB '[0-9][0-9][0-9][0-9]-*Z' AND {usable_sql('t', _IMPORTED)}"


def _series(
    talk: Talk, lo: datetime | None, hi: datetime | None
) -> Iterator[tuple[Scope, float, list[datetime]]]:
    """The phone, the app and the conversation, widest first: each one's average pace, in records
    a second, and its times from lo to hi (from lo to the next record, or from the one before hi,
    when the other is None)."""
    if lo and hi:
        some = "t >= :lo AND t <= :hi"
    else:
        some = "t >= :lo ORDER BY t" if lo else "t <= :hi ORDER BY t DESC"
    named = {"source": talk.info.source_id, "app": talk.info.app}
    # as text, the whole second of each: a time may be stored with a fraction of it
    named |= {n: _second(t) + end if t else "" for n, t, end in (("lo", lo, ""), ("hi", hi, "~"))}
    ends = {t for t in (lo, hi) if t}
    conn = talk.files.conn
    levels: tuple[tuple[Scope, str], ...] = (("phone", _PHONE), ("app", _APP))
    for scope, series in levels:
        n, first, last = conn.execute(
            f"SELECT count(t), min(t), max(t) FROM ({series}) WHERE {_READ}",  # noqa: S608
            named,
        ).fetchone()
        rows = conn.execute(f"SELECT t FROM ({series}) WHERE {_READ} AND {some}", named)  # noqa: S608
        times = (
            t
            for t in (parse_utc(r[0]) for r in rows)
            if t and (lo is None or lo < t) and (hi is None or t < hi)
        )
        found = set(times if lo and hi else islice(times, 1))  # else the nearest alone
        yield scope, _pace(n, parse_utc(first), parse_utc(last)), sorted(found | ends)
    known = [t for t in talk.times if t]
    yield "thread", _pace(len(known), known[0], known[-1]), sorted(ends)


def _second(t: datetime) -> str:
    return t.replace(tzinfo=None).isoformat(timespec="seconds")


def _pace(n: int, first: datetime | None, last: datetime | None) -> float:
    span = (last - first).total_seconds() if first and last else 0
    return (n - 1) / span if span > 0 else 0


def quiet(talk: Talk, a: int, b: int, s: Settings) -> str:
    """The gaps listed in the pauses before and after messages a to b, a sentence each."""
    out = []
    for side, i in (("before", a - 1), ("after", b)):
        if talk.pause(i) is None:
            continue
        for g in gaps(talk, talk.times[i], talk.times[i + 1], s):
            what = {
                "phone": "no message or call on this phone",
                "app": f"no {q(talk.info.app)} message on this phone",
                "thread": "no message in this conversation",
            }[g.scope]
            ends = [talk.files.local(t, talk.device) or t for t in (g.start, g.end)]
            said = " to ".join(f"{day(t)}, {clock(t)}" for t in ends)
            out.append(
                f"In the pause {side} {'this one' if a == b else 'these'}, "
                f"<a href='/gaps'>Gaps</a> lists {what} from {said} ({g.length})."
            )
    return " ".join(out)


# ---------------------------------------------------------------- the same phone, the same hour


def nearby(files: Files, p: Passage) -> str:
    """The same phone's messages in other conversations within an hour of an exchange, the
    nearest of them with their stored values. The page gives their file's limits with the
    exchange's own rows."""
    total = len(p.nearby) + p.nearby_more
    if not total:
        return ""
    these = "this message" if p.exchange == 1 else "these messages"
    msgs = files.messages([ln.record_id for ln in p.nearby])
    more = f" The {number(len(p.nearby))} nearest are here:" if p.nearby_more else ""
    return (
        f"<p>Within an hour of {these}, {q(p.thread.file_name)} holds "
        f"{k.count(total, 'message')} in other conversations.{more}</p>"
        + stored(files, msgs, named=True, told=p.thread.source_id)
    )


def call_log(talk: Talk) -> str:
    """The phone's calls with the other account of a conversation, counted and dated."""
    if not talk.calls:
        return ""
    known = [c.at for c in talk.calls if c.at]
    n = len(talk.calls)
    this = "number" if identifier_key(talk.others[0]).startswith("tel:") else "account"
    when = ""
    if known and {t.year for t in known} == {known[0].year}:
        on = list(dict.fromkeys(month_day(t) for t in known))
        year = f", {known[0].year}"
        when = f", on {k.listed(on)}{year}" if len(on) < 4 else f", from {on[0]} to {on[-1]}{year}"
    elif known:
        when = f", from {day(known[0])} to {day(known[-1])}"
    return (
        f"<p>The phone's call log also holds {k.count(n, 'call')} with this {this}{when}. A gap "
        "in one app does not show that there was no contact.</p>"
    )


# ---------------------------------------------------------------- who else picks these messages


def numbered(unit: Unit) -> str:
    """A paragraph's number as printed; "#3", its place, when it has none."""
    return unit.label.removeprefix("¶")


def paragraph(unit: Unit) -> str:
    """How a sentence names a paragraph, as HTML: "paragraph 6", with its document's title when
    the case has more than one."""
    name = f"paragraph {value(numbered(unit))}"
    return name + (f" of {q(unit.title)}" if unit.title else "")


def paragraph_link(unit: Unit, record_id: str) -> str:
    """The page of a paragraph's quotes, opened at one of them."""
    return link("/selection/context", id=record_id, **{"from": anchor(unit.id)})


def _which(ids: Sequence[str], run: Sequence[str]) -> str:
    """Which messages of a run are meant: "all four of these messages", "the first two of these
    four messages", or how many."""
    n = len(ids)
    if n == len(run):
        return f"all {number(n)} of these messages"
    of = f"of these {number(len(run))} messages"
    few = "" if n == 1 else f" {number(n)}"
    if list(ids) == list(run[:n]):
        return f"the first{few} {of}"
    if list(ids) == list(run[-n:]):
        return f"the last{few} {of}"
    return f"{number(n)} {of}"


def marked(
    files: Files,
    run: Sequence[str],
    marks: Mapping[str, list[Mark]],
    picks: Sequence[str] = (),
    but: str = "",
) -> str:
    """What else in the case picks the messages of a run: a paragraph that quotes them, an
    exhibit that prints them, a tag in the phone report. picks: the ones the page is about. but:
    the paragraph or exhibit that picked them. A sentence each; for one message, all in one."""
    by: dict[tuple[str, bool], tuple[Unit, list[str]]] = {}
    for rid in run:
        for m in marks.get(rid, []):
            if m.unit.id != but:
                ids = by.setdefault((m.unit.id, m.placed), (m.unit, []))[1]
                if rid not in ids:
                    ids.append(rid)
    clauses: list[str] = []
    if len(run) == 1:  # named once, then "it"
        for (_, placed), (unit, ids) in by.items():
            which = "it" if clauses else "this message"
            clauses.append(_picked(files, unit, placed, ids, which))
        return f"{upper(k.listed(clauses))}." if clauses else ""
    for (_, placed), (unit, ids) in by.items():
        if unit.kind == "tags" and ids == list(picks):  # said first, right after the quotes
            n = len(ids)
            who = "it" if n == 1 else "both" if n == 2 else f"all {number(n)}"
            clauses.insert(0, _picked(files, unit, placed, ids, who))
        else:
            clauses.append(_picked(files, unit, placed, ids, _which(ids, run)))
    return " ".join(f"{upper(c)}." for c in clauses)


def _picked(files: Files, unit: Unit, placed: bool, ids: Sequence[str], which: str) -> str:
    """What one of them does with its messages, as a clause: "paragraph 6 quotes the first two
    of these four messages". which: how the sentence names them."""
    if unit.kind == "tags":
        sources = dict.fromkeys(m.line.source_id for m in files.messages(ids))
        names = k.listed(q(files.all[s].name) for s in sources)
        return f"{which} {'is' if len(ids) == 1 else 'are'} tagged in {names}"
    if unit.kind == "exhibit":
        does = "prints" if placed else "may print"
        return f"<a href='{e(link('/exhibit', id=unit.id))}'>{q(unit.label)}</a> {does} {which}"
    name = paragraph(unit)
    if placed:
        name = f"<a href='{e(paragraph_link(unit, ids[0]))}'>{name}</a>"
    return f"{name} {'quotes' if placed else 'may quote'} {which}"


# ---------------------------------------------------------------- the same people elsewhere


@dataclass(frozen=True)
class Kin:
    """A conversation between the same accounts, elsewhere on the phone or on another phone."""

    related: Related
    talk: Talk
    copy: bool  # another phone's own copy of a conversation this phone holds


def kin(talk: Talk, first: datetime | None, last: datetime | None) -> list[Kin]:
    """The conversations core/restore/view.py relates to this one, with their messages between
    two times."""
    ends = [t.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ") if t else None for t in (first, last)]
    talks = []
    for r in related_threads(talk.files.conn, talk.info.id, ends[0], ends[1]):
        row = talk.files.conn.execute(
            "SELECT id FROM messages WHERE thread_id = ? LIMIT 1", (r.thread.id,)
        ).fetchone()
        if row is not None:
            talks.append((r, talk.files.talk(row[0])))
    phone = talk.info.source_id
    here = [talk, *(t for _, t in talks if t.info.source_id == phone)]
    return [
        Kin(r, t, t.info.source_id != phone and any(_mirrors(t, x) for x in here)) for r, t in talks
    ]


def _mirrors(a: Talk, b: Talk) -> bool:
    """Two phones hold the same conversation: the same app, as many messages, and for each one
    its copy on the other (the same words, at most two minutes apart: core/selection/picks.py),
    and the files do not tell that they are two people's (core/selection/parties.py)."""
    if a.info.app != b.info.app or len(a.ids) != len(b.ids) or None in (*a.times, *b.times):
        return False
    if two_conversations(*chats(a.files.conn, (a.info.id, b.info.id)).values()):
        return False
    kept = []
    for t in (a, b):
        by: dict[str, list[datetime]] = defaultdict(list)
        for rid, body in t.files.conn.execute(
            "SELECT id, body FROM messages WHERE thread_id = ? ORDER BY ts_utc", (t.info.id,)
        ):
            by[" ".join(body.split())].append(t.times[t.pos[rid]])  # type: ignore[arg-type]
        kept.append(by)
    x, y = kept
    return x.keys() == y.keys() and all(
        len(x[w]) == len(y[w])
        and all(abs(s - t) <= COPY_WINDOW for s, t in zip(x[w], y[w], strict=True))
        for w in x
    )


def kin_title(talk: Talk, each: Sequence[Kin]) -> str:
    """ "3 other conversations between the same two numbers", or as much as is true of all of
    them: one may share only some of its accounts with this one."""
    count = k.count(len(each), "other conversation")
    if len(talk.others) > 1:
        return f"{count} with accounts in this group"
    shared = [[s for s in r.related.shared if not s.startswith("person:")] for r in each]
    least = min(map(len, shared))
    if not least:  # related only through accounts an expert linked to one person
        return f"{count} with the same person"
    what = "number" if all(s.startswith("tel:") for one in shared for s in one) else "account"
    if least == 1:
        return f"{count} with the same {what}"
    two = all(len(r.talk.others) == 1 for r in each)
    return f"{count} {'between' if two else 'with'} the same two {what}s"


def kin_body(talk: Talk, each: Sequence[Kin], during: str, table: bool = False) -> str:
    """What the other conversations hold: their messages between the two times (during: how the
    page says them), and the copies another phone keeps, named and not listed again. table: with
    their stored values, for the last fold, in place of the plain rows."""
    out = []
    copies: dict[str, list[Talk]] = defaultdict(list)
    for r in each:
        t, rel = r.talk, r.related
        if r.copy:
            copies[t.info.source_id].append(t)
            continue
        same = t.info.title == talk.info.title
        total = k.count(len(t.ids), "message")
        said = f"{q(t.info.app) if same else t.name} on {t.phone}: "
        said += f"<a href='{e(t.link(len(t.ids) - 1))}'>{total}</a>"
        if rel.nearest:
            said += f", none {during}" + (". The nearest before and after:" if rel.lines else ".")
        else:
            n = len(rel.lines) + rel.more
            said += f", {'all' if n == len(t.ids) else f'{n:,}'} of them {during}."
            said += f" The first {len(rel.lines)} are here:" if rel.more else ""
        msgs = talk.files.messages([ln.record_id for ln in rel.lines])
        rows = (
            stored(talk.files, msgs, told=talk.info.source_id)
            if table
            else days(msgs, beside=t.files.zone(t.device))
        )
        out.append(f"<p>{said}</p>{rows}")
    for talks in copies.values():
        same_ones = k.listed(
            f"<a href='{e(t.link(len(t.ids) - 1))}'>the same {_of_app(len(t.ids), t.info.app)}</a>"
            for t in talks
        )
        t = talks[0]
        out.append(f"<p>{upper(_there(talk, t.device, t.info.file_name))}, holds {same_ones}.</p>")
    return "".join(out) + _shared(each)


def _of_app(n: int, app: str) -> str:
    """ "15 SMS", "10 WhatsApp messages"."""
    if app in ("SMS", "MMS"):
        return f"{n:,} {q(app)}"
    return f"{n:,} {q(app)} message{'' if n == 1 else 's'}"


def _there(talk: Talk, device: str, file: str) -> str:
    """Where another file's conversation is: "the other phone, Samsung Galaxy S22", or "another
    file, item1-full.ufdr" when its phone has the name of this one and may be the same."""
    labels = talk.files.sources.labels
    here, there = (labels.get(d, ("", ""))[0] for d in (talk.device, device))
    if there in ("", here):
        return f"another file, {q(file)}"
    phone = talk.files.phone(device)
    return f"{'the other' if len(labels) < 3 else 'another'} phone, {phone}"


def _shared(each: Sequence[Kin]) -> str:
    """How the conversations were matched: by identifier, never by a guess about people."""
    named = [q(s.partition(":")[2]) for s in sorted({s for r in each for s in r.related.shared})]
    return (
        f"<p>Matched on {k.listed(named)}: phone numbers by their digits, other accounts as the "
        "files write them. A link between people counts only once an expert confirms it.</p>"
    )


def elsewhere(talk: Talk, but: Iterable[str]) -> str:
    """The other account's conversations on other phones that are not between the same two
    accounts, as a sentence. but: the conversations the page already names. Nothing when a phone
    of the case is that account's own: then all its conversations are."""
    if not talk.other:
        return ""
    conn, key = talk.files.conn, identifier_key(talk.others[0], talk.info.app)
    alike = [
        (i, own)
        for i, x, app, own in conn.execute("SELECT id, identifier, app, device_id FROM accounts")
        if x and identifier_key(x, app) == key
    ]
    if any(own for _, own in alike):
        return ""
    accounts = [i for i, _ in alike]
    marks = ",".join("?" * len(accounts))
    seen = {talk.info.id, *but}
    rows = conn.execute(
        "SELECT thread_id, min(id) FROM (SELECT thread_id, id FROM messages"  # noqa: S608
        f" WHERE sender_account_id IN ({marks}) UNION SELECT m.thread_id, m.id"
        " FROM message_recipients r JOIN messages m ON m.id = r.message_id"
        f" WHERE r.account_id IN ({marks})) GROUP BY thread_id",
        [*accounts, *accounts],
    ).fetchall()
    others = [(thread_info(conn, t), rid) for t, rid in rows if t not in seen]
    found = [(t, rid) for t, rid in others if t and t.source_id != talk.info.source_id]
    out = []
    for t, rid in found[:5]:
        (device,) = conn.execute("SELECT device_id FROM threads WHERE id = ?", (t.id,)).fetchone()
        where, file = _there(talk, device or "", t.file_name), q(t.file_name)
        where = f"in {where}" if where.startswith("another file") else f"with {where}"
        out.append(
            f"<a href='{e(link('/selection/context', id=rid))}'>a conversation of "
            f"{k.count(t.messages, 'message')}</a> {where}{'' if file in where else f' ({file})'}"
        )
    if not out:
        return ""
    if len(found) > len(out):
        out.append(f"{number(len(found) - len(out))} more")
    return f"{q(talk.other)} also has {k.listed(out)}."


def related(talk: Talk, first: datetime | None, last: datetime | None) -> str:
    """The same people's other conversations as the last fold gives them: their messages from
    the same days as those drawn, with their stored values, or what was looked for."""
    each = kin(talk, first, last)
    body = kin_body(talk, each, "from the same days", table=True) if each else NO_RELATED
    return body + para(elsewhere(talk, (r.related.thread.id for r in each)))
