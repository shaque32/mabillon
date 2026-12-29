"""Retrieval's search as it was before the records were kept in memory (retriever 0.4.1, #394),
copied unchanged: every query reads and scores every record. tests/test_retrieval_same.py holds
core/audit/retrieval.py to it. Not a test file, and nothing in the product uses it."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from core.audit.context import DEFAULT_WINDOW, context_ids
from core.audit.retrieval import (
    _PREFIX_BY_KIND,
    BETWEEN,
    MAX_QUOTE_EDGES,
    MIRROR_DURATION_S,
    MIRROR_SECONDS,
    PARTY,
    QUOTE_EDGE,
    RetrievalQuery,
    _same_account,
    _same_identifier,
)
from core.contracts import EvidenceCandidate, ProvenanceTier, SourceRef
from core.enrich.records import call_text
from core.enrich.text import normalize, term_matches, tokens


@dataclass(frozen=True)
class _Hit:
    id: str
    ref: SourceRef
    text: str
    ts: str | None
    kw: float  # share of keywords matched
    tier: int  # 0 keyword only, PARTY, BETWEEN
    quote_hit: bool = False


def _ts(ts_utc: str) -> datetime:
    return datetime.fromisoformat(ts_utc.replace("Z", "+00:00"))


def _in_window(q: RetrievalQuery, ts_utc: str | None) -> bool:
    if not q.has_window:
        return True
    if ts_utc is None:
        return False  # an unknown time is never inside a window
    ts = _ts(ts_utc)
    if q.start_utc is not None and ts < q.start_utc:
        return False
    return q.end_utc is None or ts <= q.end_utc


def _matches(term: str, texts: Iterable[str]) -> bool:
    norm = [normalize(t) for t in texts if t]
    return any(term_matches(term, tokens(n), n) for n in norm)


def _kw_score(q: RetrievalQuery, texts: Iterable[str]) -> float:
    if not q.keywords:
        return 0.0
    texts = list(texts)
    return sum(1 for kw in q.keywords if _matches(kw, texts)) / len(q.keywords)


def _tier(q: RetrievalQuery, involved: set[str], party_hit: bool) -> int:
    """BETWEEN when the record joins accounts of two different sides, PARTY when it names a
    filtered party, else 0 (kept only on a keyword hit)."""
    if not party_hit:
        return 0
    touched = [set(side) & involved for side in q.sides]
    touched = [t for t in touched if t]
    if len(touched) >= 2 and len(set().union(*touched)) >= 2:
        return BETWEEN
    return PARTY


def _keep(q: RetrievalQuery, party_hit: bool, kw: float) -> bool:
    if q.has_party_filter:
        return party_hit
    return kw > 0


def _translations(conn: sqlite3.Connection) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for mid, text in conn.execute("SELECT message_id, text FROM translations"):
        out.setdefault(mid, []).append(text)
    return out


def _messages(conn: sqlite3.Connection, q: RetrievalQuery) -> list[_Hit]:
    recips: dict[str, set[str]] = {}
    for mid, aid in conn.execute("SELECT message_id, account_id FROM message_recipients"):
        recips.setdefault(mid, set()).add(aid)
    trans = _translations(conn)
    accs, thrs = set(q.account_ids), set(q.thread_ids)
    out = []
    rows = conn.execute(
        "SELECT m.id, m.source_id, m.locator, m.thread_id, m.sender_account_id, m.ts_utc, m.body,"
        " t.app FROM messages m JOIN threads t ON t.id = m.thread_id"
    )
    for mid, src, loc, thread, sender, ts, body, app in rows:
        if q.source_ids and src not in q.source_ids or not q.channel_ok(app):
            continue
        involved = recips.get(mid, set()) | ({sender} if sender else set())
        party = thread in thrs or bool(involved & accs)
        texts = [body, *trans.get(mid, [])]
        kw = _kw_score(q, texts)
        if _keep(q, party, kw):
            quote_hit = bool(q.quote) and _matches(q.quote, texts)  # type: ignore[arg-type]
            ref = SourceRef(source_id=src, locator=loc)
            out.append(_Hit(mid, ref, body, ts, kw, _tier(q, involved, party), quote_hit))
    return out


def _calls(conn: sqlite3.Connection, q: RetrievalQuery) -> list[_Hit]:
    accs = set(q.account_ids)
    out = []
    rows = conn.execute(
        "SELECT id, source_id, locator, app, direction, from_account_id, to_account_id,"
        " duration_s, ts_utc FROM calls"
    )
    for cid, src, loc, app, direction, frm, to, dur, ts in rows:
        if q.source_ids and src not in q.source_ids or not q.channel_ok(app, is_call=True):
            continue
        text = call_text(conn, app, direction, frm, to, dur)
        involved = {a for a in (frm, to) if a}
        party = bool(involved & accs)
        kw = _kw_score(q, [text])
        if _keep(q, party, kw):
            ref = SourceRef(source_id=src, locator=loc)
            out.append(_Hit(cid, ref, text, ts, kw, _tier(q, involved, party)))
    return out


def _contacts(conn: sqlite3.Connection, q: RetrievalQuery) -> list[_Hit]:
    """Contact entries matched by id, by keyword, or by the identifier of a filtered account.

    A contact card can hold several entries (a number and a messenger id); when one entry
    matches, the whole card is returned.
    """
    if q.has_window or q.apps:
        return []  # contacts carry no time and belong to no channel
    con = set(q.contact_ids)
    idents: list[str] = []
    if q.account_ids:
        marks = ",".join("?" * len(q.account_ids))
        idents = [
            r[0]
            for r in conn.execute(
                f"SELECT identifier FROM accounts WHERE id IN ({marks})",  # noqa: S608
                q.account_ids,
            )
        ]
    rows = conn.execute(
        "SELECT id, source_id, locator, name, identifier FROM contacts ORDER BY id"
    ).fetchall()
    party_cards = {
        (src, loc)
        for cid, src, loc, _, ident in rows
        if cid in con or any(_same_identifier(ident, a) for a in idents)
    }
    out = []
    for cid, src, loc, name, ident in rows:
        if q.source_ids and src not in q.source_ids:
            continue
        text = f"{name or '(no name)'}: {ident}"
        party = (src, loc) in party_cards
        kw = _kw_score(q, [text])
        if _keep(q, party, kw):
            ref = SourceRef(source_id=src, locator=loc)
            out.append(_Hit(cid, ref, text, None, kw, PARTY if party else 0))
    return out


def _attachments(conn: sqlite3.Connection, q: RetrievalQuery) -> list[_Hit]:
    """Attachments found by file name. Any attachment also comes with its message."""
    if not q.keywords:
        return []
    out = []
    rows = conn.execute(
        "SELECT a.id, a.source_id, a.locator, a.file_name, m.ts_utc, t.app FROM attachments a"
        " LEFT JOIN messages m ON m.id = a.message_id LEFT JOIN threads t ON t.id = m.thread_id"
    )
    for aid, src, loc, fname, ts, app in rows:
        if not fname or q.source_ids and src not in q.source_ids or not q.channel_ok(app):
            continue
        kw = _kw_score(q, [fname])
        if kw > 0:
            out.append(_Hit(aid, SourceRef(source_id=src, locator=loc), fname, ts, kw, 0))
    return out


FINDERS = {
    "message": _messages,
    "call": _calls,
    "contact": _contacts,
    "attachment": _attachments,
}


def _rank_key(h: _Hit, q: RetrievalQuery) -> tuple[object, ...]:
    # Between sides, then keyword share; contacts (few, and about the account itself) before
    # timed records; then the day an approximate date writes before the days near it; then time,
    # then id, so ties are stable.
    away = timedelta(0)
    if q.claimed is not None and h.ts is not None:
        at = _ts(h.ts)
        away = max(q.claimed[0] - at, at - q.claimed[1], away)
    contact = h.id.startswith("contact:")
    return (-h.tier, -h.kw, not contact, h.ts is None, away, h.ts or "", h.id)


def _edges(q: RetrievalQuery, outside: list[_Hit]) -> list[_Hit]:
    """Records just outside the window: the nearest before and after, and the quoted text."""
    timed = [h for h in outside if h.ts is not None and not h.id.startswith("att:")]
    out: list[_Hit] = []
    if q.has_party_filter:
        top = BETWEEN if q.sides else PARTY
        pool = [h for h in timed if h.tier >= top]
        before = [h for h in pool if q.start_utc is not None and _ts(h.ts) < q.start_utc]  # type: ignore[arg-type]
        after = [h for h in pool if q.end_utc is not None and _ts(h.ts) > q.end_utc]  # type: ignore[arg-type]
        if before:
            out.append(max(before, key=lambda h: (h.ts, h.id)))
        if after:
            out.append(min(after, key=lambda h: (h.ts, h.id)))
    if q.quote:

        def gap(h: _Hit) -> timedelta:
            ts = _ts(h.ts)  # type: ignore[arg-type]
            if q.start_utc is not None and ts < q.start_utc:
                return q.start_utc - ts
            return ts - q.end_utc if q.end_utc is not None else timedelta(0)

        near = sorted(
            (h for h in timed if h.quote_hit and gap(h) <= QUOTE_EDGE),
            key=lambda h: (gap(h), h.id),
        )
        out += [h for h in near[:MAX_QUOTE_EDGES] if h not in out]
    return out


def _companions(conn: sqlite3.Connection, q: RetrievalQuery, h: _Hit) -> list[_Hit]:
    """Records that come with a hit: its attachments, its copy on another phone, and the
    messages either side of a quoted message."""
    out: list[_Hit] = []
    if h.id.startswith("msg:"):
        if "attachment" in q.kinds:
            for aid, src, loc, fname in conn.execute(
                "SELECT id, source_id, locator, file_name FROM attachments WHERE message_id = ?"
                " ORDER BY id",
                (h.id,),
            ):
                out.append(
                    _Hit(
                        aid, SourceRef(source_id=src, locator=loc), fname or "", h.ts, h.kw, h.tier
                    )
                )
        out += [_message_hit(conn, mid, h) for mid in _message_mirrors(conn, h.id)]
        if h.quote_hit:
            out += [_message_hit(conn, mid, h) for mid in context_ids(conn, h.id, window=1)]
    elif h.id.startswith("call:"):
        out += [_call_hit(conn, cid, h) for cid in _call_mirrors(conn, h.id)]
    return out


def _message_hit(conn: sqlite3.Connection, mid: str, anchor: _Hit) -> _Hit:
    src, loc, body, ts = conn.execute(
        "SELECT source_id, locator, body, ts_utc FROM messages WHERE id = ?", (mid,)
    ).fetchone()
    return _Hit(mid, SourceRef(source_id=src, locator=loc), body, ts, anchor.kw, anchor.tier)


def _call_hit(conn: sqlite3.Connection, cid: str, anchor: _Hit) -> _Hit:
    src, loc, app, direction, frm, to, dur, ts = conn.execute(
        "SELECT source_id, locator, app, direction, from_account_id, to_account_id, duration_s,"
        " ts_utc FROM calls WHERE id = ?",
        (cid,),
    ).fetchone()
    text = call_text(conn, app, direction, frm, to, dur)
    return _Hit(cid, SourceRef(source_id=src, locator=loc), text, ts, anchor.kw, anchor.tier)


def _near(ts_utc: str) -> tuple[str, str]:
    ts = _ts(ts_utc)
    span = timedelta(seconds=MIRROR_SECONDS)
    fmt = "%Y-%m-%dT%H:%M:%SZ"
    return (ts - span).astimezone(UTC).strftime(fmt), (ts + span).astimezone(UTC).strftime(fmt)


def _message_mirrors(conn: sqlite3.Connection, mid: str) -> list[str]:
    """The same message on another phone: same app, same non-empty text, within two minutes."""
    row = conn.execute(
        "SELECT m.source_id, m.ts_utc, m.body, t.app FROM messages m"
        " JOIN threads t ON t.id = m.thread_id WHERE m.id = ?",
        (mid,),
    ).fetchone()
    if row is None or row[1] is None or not (row[2] or "").strip():
        return []
    src, ts, body, app = row
    lo, hi = _near(ts)
    rows = conn.execute(
        "SELECT m.id, t.app FROM messages m JOIN threads t ON t.id = m.thread_id"
        " WHERE m.source_id != ? AND m.body = ? AND m.ts_utc BETWEEN ? AND ? ORDER BY m.id",
        (src, body, lo, hi),
    ).fetchall()
    return [r[0] for r in rows if (r[1] or "").casefold() == (app or "").casefold()]


def _call_mirrors(conn: sqlite3.Connection, cid: str) -> list[str]:
    """The same call on another phone: same app, same two numbers, within two minutes, and
    about the same duration."""
    row = conn.execute(
        "SELECT c.source_id, c.ts_utc, c.app, c.duration_s, f.identifier, t.identifier"
        " FROM calls c LEFT JOIN accounts f ON f.id = c.from_account_id"
        " LEFT JOIN accounts t ON t.id = c.to_account_id WHERE c.id = ?",
        (cid,),
    ).fetchone()
    if row is None or row[1] is None or row[4] is None or row[5] is None:
        return []
    src, ts, app, dur, frm, to = row
    lo, hi = _near(ts)
    rows = conn.execute(
        "SELECT c.id, c.app, c.duration_s, f.identifier, t.identifier FROM calls c"
        " LEFT JOIN accounts f ON f.id = c.from_account_id"
        " LEFT JOIN accounts t ON t.id = c.to_account_id"
        " WHERE c.source_id != ? AND c.ts_utc BETWEEN ? AND ? ORDER BY c.id",
        (src, lo, hi),
    ).fetchall()
    return [
        r[0]
        for r in rows
        if (r[1] or "").casefold() == (app or "").casefold()
        and r[3] is not None
        and r[4] is not None
        and _same_account(app or "", r[3], frm)
        and _same_account(app or "", r[4], to)
        and (dur is None or r[2] is None or abs(r[2] - dur) <= MIRROR_DURATION_S)
    ]


def _score(q: RetrievalQuery, h: _Hit) -> float:
    if not q.has_party_filter:
        return round(h.kw, 6)
    if q.sides:
        return round(0.5 + (0.25 if h.tier == BETWEEN else 0.0) + 0.25 * h.kw, 6)
    return round(0.5 + 0.5 * h.kw, 6)


def search(
    conn: sqlite3.Connection, q: RetrievalQuery, k: int, window: int = DEFAULT_WINDOW
) -> list[EvidenceCandidate]:
    """Top-k candidates: in-window records ranked by side, keyword share, then time and id;
    the window's edge records; and the records that come with each (see the module notes)."""
    if k <= 0 or not (q.has_party_filter or q.keywords):
        return []
    hits = [h for kind in q.kinds for h in FINDERS[kind](conn, q)]
    inside = sorted((h for h in hits if _in_window(q, h.ts)), key=lambda h: _rank_key(h, q))
    edges = _edges(q, [h for h in hits if not _in_window(q, h.ts)]) if q.has_window else []
    allowed = {_PREFIX_BY_KIND[kind] for kind in q.kinds}
    picked: list[_Hit] = []
    seen: set[str] = set()

    def take(h: _Hit, limit: int) -> None:
        for r in [h, *(_companions(conn, q, h) if h.id not in seen else [])]:
            if len(picked) >= limit:
                return
            if r.id not in seen and r.id.split(":", 1)[0] in allowed:
                seen.add(r.id)
                picked.append(r)

    budget = k - min(len(edges), k // 2)
    for h in inside:
        if len(picked) >= budget:
            break
        take(h, budget)
    for h in edges:
        take(h, k)
    return [
        EvidenceCandidate(
            record_id=h.id,
            ref=h.ref,
            text=h.text,
            tier=ProvenanceTier.OBSERVED,
            context_ids=context_ids(conn, h.id, window),
            retrieval_score=_score(q, h),
        )
        for h in picked
    ]
