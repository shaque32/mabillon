"""Surrounding messages for one record, as the stance labeler and AI reviewer see them.

Each context line shows the sender's account (app and identifier, and whether it is one of the
phone's own accounts), the direction and the device-local time. The reviewer prompt tells the
model to dismiss when "the timing or sender in the context does not match", which it can only do
if those are on the line.

Device-local time is derived from the stored UTC time and the device's zone (devices.timezone),
never from the offset a report printed. Display names are not shown: the accounts table keeps only
the first name seen, so a renamed handle (case01 handle_change) would show the wrong name on later
messages. Once the schema keeps the sender text per message (sender_raw), it is shown as written.

The stance labeler reads the case's names (stance prompt v1.1, core/audit/readable.py): given a
CaseNames, each sender prints as its sender line ("SMS +1 (212) 555-0111 Dan P [Daniel Petrov
(the user of item1)]"), and a message's or attachment's context opens with its chat's members
line. The AI reviewer's prompt does not explain those names yet, so it reads ids as before.
"""

from __future__ import annotations

import re
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass

from core.audit.readable import CaseNames, members_line
from core.enrich.local_time import device_zone, format_local, parse_utc
from core.enrich.records import get_record
from core.usable_time import UsableTimes, usable_or_null, usable_sql

# a message's time, NULL when it is no usable one: an impossible date places nothing in an order
_WHEN = usable_or_null("m.ts_utc", "s.imported_at_utc")
DEFAULT_WINDOW = 20  # messages on either side of the target
MAX_MEMBERS = 20  # members a members line lists; a bigger group's line says how many it leaves out
HEADER = (
    "(One line per record, in time order. '>>' marks the record under review. Times are the"
    " phone's local time. Sender is app and account id; '(this phone)' is the phone's own account.)"
)
NAMED_HEADER = (
    "(One line per record, in time order. '>>' marks the record under review. Times are the"
    " phone's local time. Sender is app and account, then the name the phone saved for it if any;"
    " '(owner)' is the phone's own account; brackets name the people an expert tied to it.)"
)


@dataclass(frozen=True)
class ContextLine:
    record_id: str
    locator: str
    sender: str  # "Telegram 5551234", "SMS +12125550111 (this phone)" or "unknown sender"
    shown_as: str | None  # sender text as the source printed it, unless `sender` holds it
    direction: str
    local_time: str
    body: str
    is_target: bool
    # Who an outgoing message went to, for the screen only: render_context (the stance prompt)
    # does not print it, so a prompt's text is the same with or without it.
    to: str = ""


def _natural(locator: str) -> tuple[object, ...]:
    return tuple(int(p) if p.isdigit() else p for p in re.split(r"(\d+)", locator))


def _order_key(ts_utc: str | None, locator: str, rec_id: str) -> tuple[object, ...]:
    # Usable times first in UTC order; rows with none keep source order after them.
    return (ts_utc is None, ts_utc or "", _natural(locator), rec_id)


def _has_column(conn: sqlite3.Connection, table: str, column: str) -> bool:
    return any(r[1] == column for r in conn.execute(f"PRAGMA table_info({table})"))  # noqa: S608


def _window(ordered: list[str], target: str, window: int, include_target: bool) -> list[str]:
    i = ordered.index(target)
    before = ordered[max(0, i - window) : i]
    after = ordered[i + 1 : i + 1 + window]
    return before + ([target] if include_target else []) + after


def _thread_message_ids(
    conn: sqlite3.Connection, thread_id: str, threads: dict[str, list[str]] | None = None
) -> list[str]:
    """A thread's message ids in time order. threads: a caller's cache, one read per thread."""
    if threads is not None and thread_id in threads:
        return threads[thread_id]
    rows = conn.execute(
        f"SELECT m.id, {_WHEN}, m.locator FROM messages m JOIN sources s ON s.id = m.source_id"  # noqa: S608
        " WHERE m.thread_id = ?",
        (thread_id,),
    ).fetchall()
    rows.sort(key=lambda r: _order_key(r[1], r[2], r[0]))
    ids = [r[0] for r in rows]
    if threads is not None:
        threads[thread_id] = ids
    return ids


def _source_messages_around(
    conn: sqlite3.Connection, source_id: str, ts_utc: str | None, window: int
) -> list[str]:
    """Messages on the same source nearest a call's time: `window` before and `window` after."""
    if ts_utc is None or UsableTimes(conn)(source_id, parse_utc(ts_utc)) is None:
        return []
    timed = usable_sql("ts_utc", "(SELECT imported_at_utc FROM sources WHERE id = source_id)")
    before = conn.execute(
        f"SELECT id FROM messages WHERE source_id = ? AND {timed} AND ts_utc < ?"  # noqa: S608
        " ORDER BY ts_utc DESC, id DESC LIMIT ?",
        (source_id, ts_utc, window),
    ).fetchall()
    after = conn.execute(
        f"SELECT id FROM messages WHERE source_id = ? AND {timed} AND ts_utc >= ?"  # noqa: S608
        " ORDER BY ts_utc, id LIMIT ?",
        (source_id, ts_utc, window),
    ).fetchall()
    return [r[0] for r in reversed(before)] + [r[0] for r in after]


def context_ids(
    conn: sqlite3.Connection,
    record_id: str,
    window: int = DEFAULT_WINDOW,
    include_target: bool = False,
    threads: dict[str, list[str]] | None = None,
) -> tuple[str, ...]:
    """Ids of the surrounding messages, in time order.

    message: up to `window` messages either side in the same thread.
    attachment: the same, around the message it is attached to (that message included).
    call: up to `window` messages either side on the same source, by time.
    contact or anything else: none.
    threads: an optional cache of thread orders, for a caller that reads many records.
    """
    if record_id.startswith("msg:"):
        row = conn.execute("SELECT thread_id FROM messages WHERE id = ?", (record_id,)).fetchone()
        if row is None:
            return ()
        order = _thread_message_ids(conn, row[0], threads)
        return tuple(_window(order, record_id, window, include_target))
    if record_id.startswith("att:"):
        row = conn.execute(
            "SELECT message_id FROM attachments WHERE id = ?", (record_id,)
        ).fetchone()
        if row is None or row[0] is None:
            return ()
        return context_ids(conn, row[0], window, include_target=True, threads=threads)
    if record_id.startswith("call:"):
        row = conn.execute(
            "SELECT source_id, ts_utc FROM calls WHERE id = ?", (record_id,)
        ).fetchone()
        if row is None:
            return ()
        return tuple(_source_messages_around(conn, row[0], row[1], window))
    return ()


def _sender(conn: sqlite3.Connection, account_id: str | None) -> str:
    if account_id is None:
        return "unknown sender"
    row = conn.execute(
        "SELECT app, identifier, device_id FROM accounts WHERE id = ?", (account_id,)
    ).fetchone()
    if row is None:
        return f"account {account_id}"
    app, identifier, device_id = row
    return f"{app} {identifier}" + (" (this phone)" if device_id else "")


def _named_sender(names: CaseNames | None) -> Callable[[sqlite3.Connection, str | None], str]:
    if names is None:
        return _sender
    return lambda _conn, account_id: names.sender(account_id)


def chat_members(conn: sqlite3.Connection, record_id: str) -> list[str] | None:
    """The member accounts of a message's or attachment's chat: every account that sent one of
    its messages or that the source lists as a recipient of one. None for any other record,
    which has no chat."""
    if record_id.startswith("att:"):
        row = conn.execute(
            "SELECT message_id FROM attachments WHERE id = ?", (record_id,)
        ).fetchone()
        if row is None or row[0] is None:
            return None
        record_id = row[0]
    if not record_id.startswith("msg:"):
        return None
    row = conn.execute("SELECT thread_id FROM messages WHERE id = ?", (record_id,)).fetchone()
    if row is None:
        return None
    rows = conn.execute(
        "SELECT sender_account_id FROM messages WHERE thread_id = ?"
        " UNION SELECT r.account_id FROM message_recipients r"
        " JOIN messages m ON m.id = r.message_id WHERE m.thread_id = ?",
        (row[0], row[0]),
    ).fetchall()
    return [r[0] for r in rows if r[0] is not None]


def build_context(
    conn: sqlite3.Connection,
    record_id: str,
    window: int = DEFAULT_WINDOW,
    names: CaseNames | None = None,
    threads: dict[str, list[str]] | None = None,
) -> list[ContextLine]:
    """Context lines around a record, the target marked. Messages only; empty for a contact.
    With names, each sender prints as its sender line, the source's own name for it included.
    threads: an optional cache of thread orders (context_ids)."""
    if record_id.startswith("contact:"):
        return _contact_line(conn, record_id)
    ids = list(context_ids(conn, record_id, window, include_target=True, threads=threads))
    if not ids:
        return []
    target = record_id
    if record_id.startswith("att:"):
        target = conn.execute(
            "SELECT message_id FROM attachments WHERE id = ?", (record_id,)
        ).fetchone()[0]
    shown_col = "m.sender_raw" if _has_column(conn, "messages", "sender_raw") else "NULL"
    marks = ",".join("?" * len(ids))
    rows = conn.execute(
        f"SELECT m.id, m.locator, m.sender_account_id, {shown_col}, m.direction, m.ts_utc,"  # noqa: S608
        f" m.ts_raw, m.body, t.device_id, m.source_id"
        " FROM messages m JOIN threads t ON t.id = m.thread_id"
        f" WHERE m.id IN ({marks})",
        ids,
    ).fetchall()
    by_id = {r[0]: r for r in rows}
    zones: dict[str | None, object] = {}
    lines = []
    sender_of = _named_sender(names)
    usable = UsableTimes(conn)
    for rid in ids:
        _, locator, sender_id, shown, direction, ts_utc, ts_raw, body, device_id, src = by_id[rid]
        at = usable(src, parse_utc(ts_utc))
        to = ""
        if direction == "outgoing":
            to = ", ".join(
                sorted(
                    {
                        sender_of(conn, r[0])
                        for r in conn.execute(
                            "SELECT account_id FROM message_recipients WHERE message_id = ?",
                            (rid,),
                        )
                        if r[0] is not None
                    }
                )
            )
        if device_id not in zones:
            zones[device_id] = device_zone(conn, device_id)
        lines.append(
            ContextLine(
                record_id=rid,
                locator=locator,
                sender=names.sender(sender_id, shown) if names else _sender(conn, sender_id),
                shown_as=None if names else shown,
                direction=direction,
                local_time=format_local(at, zones[device_id], ts_raw),  # type: ignore[arg-type]
                body=body,
                is_target=rid == target,
                to=to,
            )
        )
    if record_id.startswith("call:"):
        lines = _with_call_line(conn, record_id, lines, by_id, _named_sender(names))
    return lines


def _contact_line(conn: sqlite3.Connection, contact_id: str) -> list[ContextLine]:
    rec = get_record(conn, contact_id)
    if rec is None:
        return []
    return [
        ContextLine(
            record_id=contact_id,
            locator=rec.ref.locator,
            sender="contact list",
            shown_as=None,
            direction="none",
            local_time="no time in source",
            body=f"[contact] {rec.text}",
            is_target=True,
        )
    ]


def _with_call_line(
    conn: sqlite3.Connection,
    call_id: str,
    lines: list[ContextLine],
    by_id: dict[str, tuple[object, ...]],
    sender: Callable[[sqlite3.Connection, str | None], str] = _sender,
) -> list[ContextLine]:
    """Put the call itself, marked as the target, at its place in time among the messages."""
    rec = get_record(conn, call_id)
    row = conn.execute(
        "SELECT from_account_id, direction, ts_raw, device_id FROM calls WHERE id = ?", (call_id,)
    ).fetchone()
    if rec is None or row is None:
        return lines
    call_line = ContextLine(
        record_id=call_id,
        locator=rec.ref.locator,
        sender=sender(conn, row[0]),
        shown_as=None,
        direction=row[1],
        local_time=format_local(parse_utc(rec.ts_utc), device_zone(conn, row[3]), row[2]),
        body=f"[call] {rec.text}",
        is_target=True,
    )
    # context_ids put messages strictly before the call first, then those at or after it.
    i = sum(1 for ln in lines if (by_id[ln.record_id][5] or "") < (rec.ts_utc or ""))
    return lines[:i] + [call_line] + lines[i:]


def _one_line(text: str) -> str:
    return text.replace("\r\n", "\n").replace("\r", "\n").replace("\n", " \\n ")


def render_context(
    lines: list[ContextLine], header: str = HEADER, members: str | None = None
) -> str:
    """Plain text for the {context} slot of the prompts. The target line starts with '>>'. A
    members line, when given, comes first."""
    if not lines:
        return "(no surrounding messages)"
    out = ([members] if members else []) + [header]
    for ln in lines:
        mark = ">>" if ln.is_target else "  "
        who = ln.sender + (f' shown as "{ln.shown_as}"' if ln.shown_as else "")
        out.append(f"{mark} [{ln.local_time}] {who}, {ln.direction}: {_one_line(ln.body)}")
    return "\n".join(out)


def render_for(
    conn: sqlite3.Connection,
    record_id: str,
    window: int = DEFAULT_WINDOW,
    names: CaseNames | None = None,
) -> str:
    """The {context} text for one record. With names (the stance labeler, prompt v1.1), senders
    print as sender lines and a chat record's context opens with its members line."""
    lines = build_context(conn, record_id, window, names)
    if names is None:
        return render_context(lines)
    member_ids = chat_members(conn, record_id)
    members = None  # a call or contact has no chat, and an empty member list is never shown
    if member_ids:
        members = _members_text(conn, names, record_id, window, member_ids)
    return render_context(lines, NAMED_HEADER, members)


def _members_text(
    conn: sqlite3.Connection,
    names: CaseNames,
    record_id: str,
    window: int,
    member_ids: list[str],
) -> str:
    """The members line, bounded so a big group cannot crowd the record out of the model's
    context. At most MAX_MEMBERS accounts are kept, chosen in this priority: the record's own
    sender, the other senders on the lines shown, then the rest in sorted order. The kept ones
    print in members_line's sorted order, as every members line does (and the generated stance
    items), and the line then says how many it leaves out, so it never reads as complete."""
    printed = {names.sender(aid) for aid in member_ids}
    if len(printed) <= MAX_MEMBERS:
        return names.members(member_ids)
    ids = list(context_ids(conn, record_id, window, include_target=True))
    target = record_id
    if record_id.startswith("att:"):
        row = conn.execute("SELECT message_id FROM attachments WHERE id = ?", (record_id,))
        target = row.fetchone()[0]
    marks = ",".join("?" * len(ids))
    rows = conn.execute(
        f"SELECT id, sender_account_id FROM messages WHERE id IN ({marks})"  # noqa: S608
        " AND sender_account_id IS NOT NULL",
        ids,
    ).fetchall()
    own = {names.sender(aid) for mid, aid in rows if mid == target}
    shown = {names.sender(aid) for _, aid in rows} - own
    order = sorted(own) + sorted(shown) + sorted(printed - own - shown)
    kept = order[:MAX_MEMBERS]
    return f"{members_line(kept)}; and {len(printed) - len(kept)} more accounts not listed"


class ReviewContext:
    """The pipeline's context builder: the {context} text for one evidence item's record."""

    def __init__(self, window: int = DEFAULT_WINDOW) -> None:
        self.window = window

    def __call__(self, conn: sqlite3.Connection, assumption: object, item: object) -> str:
        return render_for(conn, item.record_id, self.window)  # type: ignore[attr-defined]


def create(conn: sqlite3.Connection) -> ReviewContext:
    """Pipeline entry point (core.pipeline.real_components)."""
    return ReviewContext()
