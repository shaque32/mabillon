"""Every record retrieval ranks, read once and kept while the case's records stay as they are.

core/audit/retrieval.py asks the same case hundreds of questions in one audit. Reading every
message for each one made the audit's time grow with claims times messages. This holds what those
questions read: the records in rank order, which accounts and conversation each belongs to, and
which records hold each keyword (worked out once per keyword). It decides nothing: which records
match, how they rank and what comes with them stays in retrieval.py.

Everything here is a copy in memory. It is never written to disk or to the case, and
`Records.current` tells whether it still describes the case: an import, a removed file or a new
translation makes a new one. Identity links and stipulations are not kept here at all; each
query reads them from the case.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import datetime
from functools import cached_property

from core.contracts import SourceRef
from core.enrich.records import TEXTS_APART, call_text
from core.enrich.text import digits, normalize, term_matches, tokens

# Tables whose rows are held here (sources: an import adds a row, a removal takes one away).
_TABLES = (
    "messages",
    "message_recipients",
    "threads",
    "accounts",
    "calls",
    "contacts",
    "attachments",
    "translations",
)


def parse_ts(ts_utc: str) -> datetime:
    return datetime.fromisoformat(ts_utc.replace("Z", "+00:00"))


@dataclass(frozen=True, slots=True)
class Entry:
    """One record as retrieval ranks it."""

    id: str
    kind: str  # 'message', 'call', 'contact' or 'attachment'
    source_id: str
    locator: str
    text: str  # what the labeler is shown, and what keywords are looked for in
    ts: str | None  # the stored UTC time (an attachment's: its message's)
    app: str | None
    thread: str | None  # messages only
    involved: tuple[str, ...]  # the accounts on a message or a call, each once
    identifier: str | None = None  # contacts only: the number or handle the text ends with

    @property
    def ref(self) -> SourceRef:
        return SourceRef(source_id=self.source_id, locator=self.locator)


def _rank(e: Entry) -> tuple[object, ...]:
    """The order of records with the same side and keyword share: contacts (few, and about the
    account itself) before timed records; then time, then id."""
    return (not e.id.startswith("contact:"), e.ts is None, e.ts or "", e.id)


def _changes(conn: sqlite3.Connection) -> tuple[int, int]:
    """Moves when any connection writes anything: another one's commit, or this one's rows."""
    return conn.execute("PRAGMA data_version").fetchone()[0], conn.total_changes


def files_held(conn: sqlite3.Connection) -> tuple[object, ...]:
    """Each file of the case, by its hash and its import. A corrected file can take a removed
    one's place with as many records of the same lengths, so sizes alone never tell the two
    apart: whatever is kept in memory about the records is kept for these files."""
    return tuple(
        conn.execute("SELECT rowid, id, sha256, imported_at_utc FROM sources ORDER BY rowid")
    )


def _contents(conn: sqlite3.Connection) -> tuple[object, ...]:
    """What tells one state of the case's records from another. An imported row is never edited
    after its import, so the files in the case and each table's size say whether it changed."""
    sizes = tuple(
        conn.execute(f"SELECT COUNT(*), MAX(rowid) FROM {t}").fetchone()  # noqa: S608
        for t in _TABLES
    )
    return files_held(conn), sizes


@dataclass
class Records:
    """The case's records in rank order. A position is an index into `entries`; a smaller one
    ranks first."""

    conn: sqlite3.Connection
    contents: tuple[object, ...]
    entries: list[Entry]
    by_account: dict[str, list[int]]  # account -> its messages and calls, in rank order
    by_thread: dict[str, list[int]]  # conversation -> its messages, in rank order
    by_kind: dict[str, list[int]]
    identifiers: dict[str, str]  # account -> its number or handle
    # message id -> its stored translations; keywords are looked for in them too
    translations: dict[str, list[str]]
    threads: dict[str, list[str]] = field(default_factory=dict)  # core.audit.context's cache
    _seen: tuple[int, int] = (0, 0)  # _changes when `contents` was last found right
    _terms: dict[str, frozenset[int]] = field(default_factory=dict)

    @classmethod
    def read(cls, conn: sqlite3.Connection) -> Records:
        seen = _changes(conn)
        contents = _contents(conn)
        translations: dict[str, list[str]] = {}
        for mid, text in conn.execute("SELECT message_id, text FROM translations"):
            translations.setdefault(mid, []).append(text)
        entries = sorted(
            (*_messages(conn), *_calls(conn), *_contacts(conn), *_attachments(conn)), key=_rank
        )
        by_account: dict[str, list[int]] = {}
        by_thread: dict[str, list[int]] = {}
        by_kind: dict[str, list[int]] = {}
        for i, e in enumerate(entries):
            by_kind.setdefault(e.kind, []).append(i)
            for a in e.involved:
                by_account.setdefault(a, []).append(i)
            if e.thread is not None:
                by_thread.setdefault(e.thread, []).append(i)
        return cls(
            conn=conn,
            contents=contents,
            entries=entries,
            by_account=by_account,
            by_thread=by_thread,
            by_kind=by_kind,
            identifiers=dict(conn.execute("SELECT id, identifier FROM accounts")),
            translations=translations,
            _seen=seen,
        )

    def current(self, conn: sqlite3.Connection) -> bool:
        """Whether this still describes the records `conn` reads."""
        if conn is not self.conn:
            return False
        now = _changes(conn)
        if now != self._seen:
            if _contents(conn) != self.contents:
                return False
            self._seen = now
        return True

    @cached_property
    def times(self) -> list[datetime | None]:
        return [None if e.ts is None else parse_ts(e.ts) for e in self.entries]

    @cached_property
    def by_text(self) -> dict[str, list[int]]:
        """Message text -> the messages with exactly that text, as either one of a record that
        writes two."""
        out: dict[str, list[int]] = {}
        for i in self.by_kind.get("message", ()):
            for text in dict.fromkeys(self.entries[i].text.split(TEXTS_APART)):
                out.setdefault(text, []).append(i)
        return out

    @cached_property
    def contact_forms(self) -> list[tuple[int, str, str]]:
        """Each contact entry with its identifier normalized, and its digits."""
        out = []
        for i in self.by_kind.get("contact", ()):
            identifier = self.entries[i].identifier or ""
            out.append((i, normalize(identifier), digits(identifier)))
        return out

    @cached_property
    def _texts(self) -> tuple[list[str], list[int], list[tuple[int, str]]]:
        """The normalized texts keywords are looked for in, the position each belongs to, and
        the few that normalize to something else a second time (as `tokens` reads them)."""
        norms: list[str] = []
        owners: list[int] = []
        again: list[tuple[int, str]] = []
        for i, e in enumerate(self.entries):
            for text in (e.text, *self.translations.get(e.id, ())):
                if text:
                    n = normalize(text)
                    if not n.isascii() and (twice := normalize(n)) != n:
                        again.append((len(norms), twice))
                    norms.append(n)
                    owners.append(i)
        return norms, owners, again

    def holding(self, term: str) -> frozenset[int]:
        """The records whose text, or a stored translation of it, matches a keyword or phrase
        (core.enrich.text.term_matches). A matching text always holds the term's characters in
        a row, so only those are split into words."""
        if term not in self._terms:
            norms, owners, again = self._texts
            may = [j for j, n in enumerate(norms) if term in n]
            may += [j for j, twice in again if term in twice]
            self._terms[term] = frozenset(
                owners[j] for j in may if term_matches(term, tokens(norms[j]), norms[j])
            )
        return self._terms[term]


def _messages(conn: sqlite3.Connection) -> Iterator[Entry]:
    recips: dict[str, list[str]] = {}
    for mid, aid in conn.execute("SELECT message_id, account_id FROM message_recipients"):
        recips.setdefault(mid, []).append(aid)
    for mid, src, loc, thread, sender, ts, body, app in conn.execute(
        "SELECT m.id, m.source_id, m.locator, m.thread_id, m.sender_account_id, m.ts_utc, m.body,"
        " t.app FROM messages m JOIN threads t ON t.id = m.thread_id"
    ):
        involved = dict.fromkeys(a for a in (sender, *recips.get(mid, ())) if a)
        yield Entry(mid, "message", src, loc, body, ts, app, thread, tuple(involved))


def _calls(conn: sqlite3.Connection) -> Iterator[Entry]:
    for cid, src, loc, app, direction, frm, to, dur, ts in conn.execute(
        "SELECT id, source_id, locator, app, direction, from_account_id, to_account_id,"
        " duration_s, ts_utc FROM calls"
    ).fetchall():
        text = call_text(conn, app, direction, frm, to, dur)
        involved = dict.fromkeys(a for a in (frm, to) if a)
        yield Entry(cid, "call", src, loc, text, ts, app, None, tuple(involved))


def _contacts(conn: sqlite3.Connection) -> Iterator[Entry]:
    for cid, src, loc, name, identifier in conn.execute(
        "SELECT id, source_id, locator, name, identifier FROM contacts"
    ):
        text = f"{name or '(no name)'}: {identifier}"
        yield Entry(cid, "contact", src, loc, text, None, None, None, (), identifier)


def _attachments(conn: sqlite3.Connection) -> Iterator[Entry]:
    for aid, src, loc, name, ts, app in conn.execute(
        "SELECT a.id, a.source_id, a.locator, a.file_name, m.ts_utc, t.app FROM attachments a"
        " LEFT JOIN messages m ON m.id = a.message_id LEFT JOIN threads t ON t.id = m.thread_id"
        " WHERE a.file_name IS NOT NULL AND a.file_name != ''"
    ):
        yield Entry(aid, "attachment", src, loc, name, ts, app, None, ())
