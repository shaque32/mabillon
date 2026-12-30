"""The conversations with one account, on People and accounts (ui/identity_pages.py): the messages
that use a name, with the one before and after each, and the rest of the conversation a fold away.

Context for the expert's answer and nothing more. Code marks where a name is used, by its
letters, and labels no message for or against a link. Drawn with the shared conversation classes
(.cv, ui/css/parts.py): each message has its time on the phone's own clock, its sender and its
row in the file, and its UTC time, printed time and record id in the row's fold.
"""

from __future__ import annotations

import json
import re
import unicodedata
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date

from core.enrich.local_time import parse_utc
from core.identity import links as L
from core.ingest.forwarded import copy_label
from core.report.fmt import e, q, value
from core.restore.view import Line
from core.usable_time import usable_sql
from ui import parts as k
from ui.icons import icon
from ui.identity_facts import Facts, names_on
from ui.records import (
    CHUNK,
    UNKNOWN_SENDERS,
    _lines,
    follows,
    local_day,
    reading,
    two_texts,
    way_words,
)

CARDS = 6  # conversations drawn; the page says how many more there are
MARKS = 6  # messages that use a name in view in one conversation; the others are in its folds
FOLDED = 200  # messages drawn in one fold; the fold says how many more there are
PARTIES = 3  # accounts a conversation's head names
_DAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")


@dataclass(frozen=True)
class _Talk:
    """One conversation the account is in."""

    id: str
    source_id: str
    device_id: str
    app: str
    title: str
    messages: int
    first: str


@dataclass(frozen=True)
class _Message:
    id: str
    sender: str | None  # the account's id
    at: str
    mark: str  # HTML: the name it uses; "" for none


def conversations(
    f: Facts, group: L.AccountGroup, gives: dict[str, str], words: set[str]
) -> tuple[list[str], int]:
    """The conversations with an account as HTML, and how many the files hold in all. gives:
    message id -> the name its sender gives themselves there. words: the name words that make a
    message worth reading (core/identity/links.py name_words)."""
    talks = _talks(f, group)
    named = {
        tid
        for (tid,) in f.conn.execute(
            "SELECT DISTINCT thread_id FROM messages WHERE id IN (SELECT value FROM json_each(?))",
            (json.dumps(list(gives)),),
        )
    }
    order = {file.id: i for i, file in enumerate(f.files)}
    drawn = sorted(talks, key=lambda t: (t.id not in named, -t.messages))[:CARDS]
    drawn.sort(key=lambda t: (order.get(t.source_id, len(order)), t.first, t.id))
    cards = [_card(f, t, group, gives, words, f"cv{i}") for i, t in enumerate(drawn, 1)]
    return cards, len(talks)


def _talks(f: Facts, group: L.AccountGroup) -> list[_Talk]:
    # a message that writes its sides twice is stored with none: the import lists who is on it
    own = set(group.account_ids)
    listed = [i for i, named in f.case.data.named_with_no_side.items() if named & own]
    return [
        _Talk(tid, sid, did or "", app, title or "", n, first or "")
        for tid, sid, did, app, title, n, first in f.conn.execute(
            "SELECT t.id, t.source_id, t.device_id, t.app, t.title, COUNT(*),"  # noqa: S608
            f" MIN(CASE WHEN {usable_sql('m.ts_utc', 's.imported_at_utc')} THEN m.ts_utc END)"
            " FROM messages m JOIN threads t ON t.id = m.thread_id"
            " JOIN sources s ON s.id = m.source_id WHERE m.thread_id IN"
            " (SELECT thread_id FROM messages WHERE sender_account_id IN"
            " (SELECT value FROM json_each(:accounts)) UNION"
            " SELECT x.thread_id FROM message_recipients r JOIN messages x ON x.id = r.message_id"
            " WHERE r.account_id IN (SELECT value FROM json_each(:accounts)) UNION"
            " SELECT thread_id FROM messages WHERE id IN (SELECT value FROM json_each(:listed)))"
            " GROUP BY t.id",
            {"accounts": json.dumps(group.account_ids), "listed": json.dumps(listed)},
        )
    ]


def _parties(f: Facts, talk: _Talk) -> list[str]:
    """The ids of the accounts that sent or received a message in it, this phone's own first."""
    ids = [
        a
        for (a,) in f.conn.execute(
            "SELECT sender_account_id FROM messages WHERE thread_id = :t"
            " AND sender_account_id IS NOT NULL UNION"
            " SELECT r.account_id FROM message_recipients r"
            " JOIN messages m ON m.id = r.message_id WHERE m.thread_id = :t",
            {"t": talk.id},
        )
    ]
    return sorted(ids, key=lambda a: (f.case.data.accounts[a].device_id is None, a))


# ---------------------------------------------------------------- one conversation


def _card(
    f: Facts, talk: _Talk, group: L.AccountGroup, gives: dict[str, str], words: set[str], id: str
) -> str:
    parties = _parties(f, talk)
    messages = _messages(f, talk, gives, words)
    marked = [i for i, m in enumerate(messages) if m.mark]
    spans = _in_view(len(messages), marked[:MARKS])
    cut: list[tuple[str, int, int]] = []  # (how it is drawn, first, end), covering every message
    at = 0
    for start, end in spans:
        if start > at:
            cut.append(("before" if at == 0 else "between", at, start))
        cut.append(("open", start, end))
        at = end
    if at < len(messages):
        cut.append(("after", at, len(messages)))
    lines = _drawn(f, messages, cut)
    many = " cv-many" if len(parties) > 2 else ""
    body = "".join(_part(f, talk, messages, lines, *part) for part in cut)
    return (
        f"<section class='cv ids-cv{many}' aria-labelledby='{id}'>"
        + _head(f, talk, group, parties, messages, len(marked), id)
        + body
        + _foot(f, talk, messages)
        + "</section>"
    )


def _head(
    f: Facts,
    talk: _Talk,
    group: L.AccountGroup,
    parties: list[str],
    messages: list[_Message],
    marked: int,
    id: str,
) -> str:
    title = f" {q(talk.title)}" if talk.title.strip() else ""
    phone = f.short.get(talk.device_id)
    on = f", on the {value(phone)}" if phone else ""
    named = [_party(f, talk, a, parties) for a in parties[:PARTIES]]
    rest = len(parties) - PARTIES
    if rest > 0:
        named.append(f"{rest:,} more")
    who = f"{'Between' if len(named) > 1 else 'With'} {k.listed(named)}" if named else ""
    facts = [
        who,
        k.count(len(messages), "message") + _when(f, talk, messages),
        value(f.sources.get(talk.source_id)[0]),
    ]
    more = (
        f"<p>{marked:,} messages here use a name. The first {MARKS} are in view; the others are"
        " marked in the folds.</p>"
        if marked > MARKS
        else ""
    )
    zone = f.sources.zones.get(talk.device_id)
    own = any(f.case.data.accounts[a].device_id for a in parties)
    key = (
        "<span><i class='sw'></i>Dark: sent by this phone's own account</span>" if own else ""
    ) + (
        f"<span>Times: this phone's local time, <b>{e(zone.key)}</b></span>"
        if zone is not None
        else "<span>Times: UTC, because this phone's time zone is unknown</span>"
    )
    return (
        f"<header class='cv-head'><h3 id='{id}'>{value(talk.app)} conversation{title}{on}</h3>"
        f"<p>{' · '.join(x for x in facts if x)}</p>{more}<p class='cv-key'>{key}</p></header>"
    )


def _party(f: Facts, talk: _Talk, account_id: str, parties: list[str]) -> str:
    """ "5551234 (account names @alex92 and @northstar)", with the names this file gives it."""
    group = f.group(account_id)
    if group is None:
        return f"<b>{value(account_id)}</b>"
    said = f"<b>{value(f.case.data.accounts[account_id].identifier)}</b>"
    if f.case.data.accounts[account_id].device_id is not None:
        return f"{said} (this phone)"
    kinds = ("account name", "printed sender", "thread title")
    names = [
        n
        for n in names_on(group)
        if any(s.kind in kinds and s.source_id == talk.source_id for s in n.seen)
    ]
    if not names:
        return said
    shown = [q(n.text) for n in names[:PARTIES]]
    if len(names) > PARTIES:
        shown.append(f"{len(names) - PARTIES} more")
    return f"{said} (account name{'s' if len(names) > 1 else ''} {k.listed(shown)})"


def _messages(f: Facts, talk: _Talk, gives: dict[str, str], words: set[str]) -> list[_Message]:
    near = re.compile("|".join(map(re.escape, sorted(words)))) if words else None
    out = []
    for mid, sender, at, body in f.conn.execute(
        "SELECT id, sender_account_id, ts_utc, body FROM messages WHERE thread_id = ?"
        " ORDER BY ts_utc, id",
        (talk.id,),
    ):
        mark = ""
        if mid in gives:
            mark = f'Gives the name "{q(gives[mid])}"'
        elif near is not None and near.search(_flat(body)):
            used = [w for w in dict.fromkeys(L.tokens(body)) if w in words]
            if used:
                said = k.listed(f'"{q(L.as_written(body, w))}"' for w in used)
                mark = f"Uses the name{'s' if len(used) > 1 else ''} {said}"
        timed = at and f.sources.usable(talk.source_id, parse_utc(at))
        out.append(_Message(mid, sender, at if timed else "", mark))
    return out


def _flat(body: str) -> str:
    return unicodedata.normalize("NFC", body).casefold()


def _in_view(total: int, marked: list[int]) -> list[tuple[int, int]]:
    """The messages that stand in view, as (first, end): each marked one with the one before and
    after it, or the first two when none is marked. One message left over is drawn, not folded."""
    if not marked:
        return [(0, total if total <= 3 else 2)]
    spans: list[tuple[int, int]] = []
    for i in marked:
        start, end = max(0, i - 1), min(total, i + 2)
        if spans and start <= spans[-1][1] + 1:
            spans[-1] = (spans[-1][0], end)
        else:
            spans.append((start if start > 1 else 0, end))
    if total - spans[-1][1] == 1:
        spans[-1] = (spans[-1][0], total)
    return spans


def _kept(how: str, start: int, end: int) -> tuple[int, int]:
    """The messages of a fold that are drawn: those nearest the ones in view."""
    if how == "open" or end - start <= FOLDED:
        return start, end
    return (end - FOLDED, end) if how == "before" else (start, start + FOLDED)


def _drawn(
    f: Facts, messages: list[_Message], cut: list[tuple[str, int, int]]
) -> dict[str, tuple[Line, list[str]]]:
    """message id -> its line, and the names of the files it carries."""
    ids = [m.id for part in cut for m in messages[slice(*_kept(*part))]]
    files: dict[str, list[str]] = defaultdict(list)
    for at in range(0, len(ids), CHUNK):
        for mid, name in f.conn.execute(
            "SELECT message_id, file_name FROM attachments WHERE message_id IN"
            " (SELECT value FROM json_each(?)) ORDER BY id",
            (json.dumps(ids[at : at + CHUNK]),),
        ):
            files[mid].append(name or "")
    return {ln.record_id: (ln, files[ln.record_id]) for ln in _lines(f.conn, ids, f.sources)}


def _part(
    f: Facts,
    talk: _Talk,
    messages: list[_Message],
    lines: dict[str, tuple[Line, list[str]]],
    how: str,
    start: int,
    end: int,
) -> str:
    """A run of messages, in view or folded, under the days they were sent on."""
    first, last = _kept(how, start, end)
    rows, days = [], []
    for m in messages[first:last]:
        line, files = lines[m.id]
        day = _day(line)
        if not days or days[-1] != day:
            rows.append(f"{'</ol>' if days else ''}<h4 class='cv-day'>{day}</h4><ol role='list'>")
            days.append(day)
        rows.append(_row(f, m, line, files))
    body = "".join(rows) + "</ol>"
    if how == "open":
        return f"<div class='ids-pad'>{body}</div>"
    total = end - start
    word = {"before": "earlier", "between": "more", "after": "later"}[how]
    left = total - (last - first)
    note = (
        f"<p class='k-limit ids-cut'>{icon('info')}<span>{left:,} of them are not drawn here, "
        f"the {'earliest' if how == 'before' else 'latest'} ones. They are in the file.</span></p>"
        if left
        else ""
    )
    cls = {"before": "cv-more", "between": "cv-more ids-mid", "after": "cv-more after"}[how]
    return (
        f"<details class='{cls}'><summary>{k.count(total, f'{word} message')}"
        f"{_when(f, talk, messages[start:end])}</summary>"
        + (note + body if how == "before" else body + note)
        + "</details>"
    )


def _day(line: Line) -> str:
    r = reading(line.local)
    if r is None:
        return "No date in the file"
    return e(f"{_DAYS[date.fromisoformat(line.local[:10]).weekday()]}, {r.date}")


def _row(f: Facts, m: _Message, line: Line, files: list[str]) -> str:
    own = m.sender is not None and f.case.data.accounts[m.sender].device_id is not None
    r = reading(line.local)
    known = line.sender not in UNKNOWN_SENDERS
    if own:
        who = "This phone"
    elif m.sender is not None and known:
        who = value(f.case.data.accounts[m.sender].identifier)
    else:
        who = "Unknown sender"
    under = [] if follows(line.sender, line.direction) else [e(way_words(line.direction))]
    if line.shown_as and not own and line.shown_as.strip() not in line.sender:
        under.insert(0, value(line.shown_as.strip()))
    who += f"<small>{', '.join(under)}</small>" if under else ""
    said = (
        f"<div class='x'>{value(line.body)}</div>"
        if line.body.strip()
        else "<div class='x none'>No words in this message</div>"
    )
    for name in files:
        what = q(name) if name else "the file gives no name"
        said += f"<div class='f'>{icon('doc')}<span>Attachment: {what}</span></div>"
    marks = [m.mark] if m.mark else []
    notes = copy_label(line.locator), two_texts(line.body, bool(m.mark))
    marks += [e(x) for x in notes if x]
    if marks:
        said += "<div class='g'>" + "".join(f"<span>{x}</span>" for x in marks) + "</div>"
    return (
        f"<li class='cv-m{' out' if own else ''}'><span class='t'>{e(r.clock) if r else 'no time'}"
        f"</span><span class='w'>{who}</span><div class='b'>{said}</div>{_fold(f, line)}</li>"
    )


def _fold(f: Facts, line: Line) -> str:
    """Where the message is in its file, with the values kept as the file gives them."""
    sheet = f.sources.sheet(line.source_id, line.locator)
    pairs = [("UTC", e(line.utc))]
    if line.raw:
        note = f" ({e(line.raw_note)})" if line.raw_note else ""
        pairs.append(("As printed", q(line.raw) + note))
    if sheet is None:
        pairs.append(("Place in the file", e(line.locator)))
    pairs.append(("Record id", e(line.record_id)))
    title = f"row {e(line.locator.rpartition('!')[2])}" if sheet is not None else "place"
    listed = "".join(f"<dt>{name}</dt><dd>{what}</dd>" for name, what in pairs)
    return f"<details><summary>{title}</summary><dl>{listed}</dl></details>"


def _foot(f: Facts, talk: _Talk, messages: list[_Message]) -> str:
    file = value(f.sources.get(talk.source_id)[0])
    first = f.conn.execute(
        "SELECT locator FROM messages WHERE id = ?", (messages[0].id,)
    ).fetchone()[0]
    sheet = f.sources.sheet(talk.source_id, first)
    where = (
        f"{file}, {value(sheet)} sheet. A row number is the spreadsheet's own."
        if sheet is not None
        else f"{file}."
    )
    return f"<div class='cv-foot k-read'><p><b>observed</b> Read straight from {where}</p></div>"


def _when(f: Facts, talk: _Talk, messages: list[_Message]) -> str:
    """The days some messages were sent over, for the end of a count; "" when none has a time."""

    def day(run: Iterable[_Message]) -> str | None:
        found = (local_day(f.sources, m.at, talk.device_id) for m in run)
        return next(filter(None, found), None)

    first, last = day(messages), day(reversed(messages))
    return f", {e(_range(first, last))}" if first and last else ""


def _range(first: str, last: str) -> str:
    """Two days as one stretch: "Feb 20 to Mar 28, 2026"."""
    utc = " (UTC)" if first.endswith(" (UTC)") else ""
    first, last = first.removesuffix(" (UTC)"), last.removesuffix(" (UTC)")
    if first == last:
        return first + utc
    if first[-4:] == last[-4:]:
        first = first[:-6]
    return f"{first} to {last}{utc}"
