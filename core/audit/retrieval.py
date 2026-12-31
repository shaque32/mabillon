"""Structured and keyword retrieval (the Retriever contract). No model, no index, no network.

An assumption becomes a `RetrievalQuery`. Its typed params (contracts v0.2) set accounts, devices,
channels and the time window; its claim's wording adds keywords, and handles, numbers and quoted
names to search by when the params name nobody. The assumption text itself is never parsed.
Records that pass the structured filters are ranked by the share of keywords they contain. With
no structured filter, a record needs at least one keyword hit. With neither, nothing is
returned: retrieval never dumps the whole case.

Identifiers are matched literally (same identifier, same digits). That is a search aid, not an
identity link: two accounts with the same number on two phones are both returned, each with its
own source_ref, and nothing here says they are one person. The same literal match finds a named
account's other-phone copy (same app, same identifier) and its contact-list entries.

When the params name two or more sides (an account list, and each person), records between two
sides rank above records of one side alone: "PETROV and @northstar" asks for their exchange, not
for everything either of them did.

A record is never shown alone when the evidence around it is part of what it says:
- a time window also returns the nearest record just before and just after it, and any record
  carrying the quoted text within a day of it, because a wrong date, time zone or order is what
  those records contradict;
- a message carrying the quoted text brings the message before and after it in its thread (what it
  answers, and the reply);
- a message brings its attachments;
- a message or call brings its copy on another phone (same app, same text or same numbers, within
  two minutes), even outside a device filter, since the other phone's log corroborates or
  contradicts it.
All of these count within k.

Keyword matching folds case and ё/е and lets words of 4+ letters match as a prefix. It also looks
in stored translations, but a candidate's text is always the original record text.
No FTS5 for the alpha (decided in the Wave 2 plan): the records are read once and kept in memory for
an audit (record_index.py), with nothing written to disk or to the case.
"""

from __future__ import annotations

import sqlite3
import threading
from collections import Counter
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from heapq import merge
from itertools import islice
from pathlib import Path
from weakref import WeakSet

from pydantic import BaseModel, ConfigDict

from core import encryption
from core.audit import about_a_day
from core.audit.checks._common import (
    SERVICE_CHANNELS,
    account_key,
    key,
    name_only,
    phone_message_app,
)
from core.audit.context import DEFAULT_WINDOW, context_ids
from core.audit.record_index import Entry, Records, parse_ts
from core.contracts import Assumption, EvidenceCandidate, ProvenanceTier, SourceRef
from core.enrich.records import TEXTS_APART, call_text
from core.enrich.text import digits, extract_terms, normalize, quoted

# 0.4.1: two spellings the checks read as one account ("live:..." and "8:live:..." on Skype) are one
# account here too, so a check never rests on a record the expert is not shown.
# 0.4.2: a copy on another phone is found by either text of a record that writes two.
# 0.4.3: an account shown by name only is not joined to others shown by that name.
# 0.4.4: a claim's quoted words are found with any shape of quote mark, in the claim or the record.
RETRIEVER_VERSION = "0.4.4"
ALL_KINDS = ("message", "call", "contact", "attachment")
QUOTE_EDGE = timedelta(hours=24)  # quoted text this close outside a window is still returned
MAX_QUOTE_EDGES = 4
MIRROR_SECONDS = 120  # the same message or call logged on two phones
MIRROR_DURATION_S = 5

PARTY = 1
BETWEEN = 2
_PREFIX_BY_KIND = {"message": "msg", "call": "call", "contact": "contact", "attachment": "att"}


class RetrievalQuery(BaseModel):
    """What to search for. Built from an assumption by `query_for`, or directly by a check."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    account_ids: tuple[str, ...] = ()  # records sent by, sent to, or calling these accounts
    thread_ids: tuple[str, ...] = ()  # records in these threads
    contact_ids: tuple[str, ...] = ()  # contact entries matched by number
    # the accounts of each side the params name; with two or more, records between sides rank
    # first. Every account here is also in account_ids.
    sides: tuple[tuple[str, ...], ...] = ()
    source_ids: tuple[str, ...] = ()  # limit to these sources (phones); empty = all
    apps: tuple[str, ...] = ()  # limit to these channels ('Telegram', 'SMS'); empty = all
    start_utc: datetime | None = None  # inclusive
    end_utc: datetime | None = None  # inclusive, as in contracts.TimeWindow
    # "on or about March 13": the claimed range itself, whose records come before the days near it
    claimed: tuple[datetime, datetime] | None = None
    keywords: tuple[str, ...] = ()  # normalized words or phrases
    quote: str | None = None  # normalized params.quoted_text
    kinds: tuple[str, ...] = ALL_KINDS
    unresolved: tuple[str, ...] = ()  # identifiers named in the assumption but not found

    def channel_ok(self, app: str | None, is_call: bool = False) -> bool:
        """Channels match apps case-insensitively; 'call' matches any call record."""
        if not self.apps:
            return True
        wanted = {a.casefold() for a in self.apps}
        return (is_call and "call" in wanted) or (app is not None and app.casefold() in wanted)

    @property
    def has_party_filter(self) -> bool:
        return bool(self.account_ids or self.thread_ids or self.contact_ids)

    @property
    def has_window(self) -> bool:
        return self.start_utc is not None or self.end_utc is not None


# ---------------------------------------------------------------- building a query


def _same_number(a: str, b: str) -> bool:
    if len(a) < 7 or len(b) < 7:
        return False
    if a == b:
        return True
    # "+1 (212) 555-0122" vs "2125550122": compare the last 10 digits when both have them.
    return len(a) >= 10 and len(b) >= 10 and a[-10:] == b[-10:]


def _same_identifier(a: str, b: str) -> bool:
    return normalize(a) == normalize(b) or _same_number(digits(a), digits(b))


def _same_account(app: str, a: str, b: str) -> bool:
    """Two identifiers on one app: the same as written, or one account to the checks (`key`)."""
    return _same_identifier(a, b) or key(app, a) == key(app, b)


def resolve_identifiers(
    conn: sqlite3.Connection,
    handles: Iterable[str],
    numbers: Iterable[str],
    names: Iterable[str] = (),
) -> tuple[tuple[str, ...], tuple[str, ...], tuple[str, ...], tuple[str, ...]]:
    """Map handles, numbers and quoted names to (account_ids, thread_ids, contact_ids, unresolved).

    A handle matches an account identifier or display name, or a thread title. A number matches
    an account identifier, the digits of a phone-style identifier, or a contact entry. A quoted
    name ("Катя") matches a thread title, account display name or contact name exactly; quoted
    text that is not a name is just a keyword, so it is never reported as unresolved.
    """
    accounts = conn.execute("SELECT id, identifier, display_name FROM accounts").fetchall()
    threads = conn.execute("SELECT id, title FROM threads").fetchall()
    contacts = conn.execute("SELECT id, identifier FROM contacts").fetchall()
    contact_names = conn.execute("SELECT id, name FROM contacts").fetchall()
    acc: list[str] = []
    thr: list[str] = []
    con: list[str] = []
    unresolved: list[str] = []
    for h in handles:
        bare = normalize(h).lstrip("@")
        forms = {bare, "@" + bare}
        hit_a = [a for a, ident, name in accounts if normalize(ident) in forms]
        hit_a += [a for a, _, name in accounts if name and normalize(name) in forms]
        hit_t = [t for t, title in threads if title and normalize(title) in forms]
        acc += hit_a
        thr += hit_t
        if not hit_a and not hit_t:
            unresolved.append(h)
    for name in names:
        form = normalize(name)
        acc += [a for a, _, dn in accounts if dn and normalize(dn) == form]
        thr += [t for t, title in threads if title and normalize(title) == form]
        con += [c for c, cname in contact_names if cname and normalize(cname) == form]
    for n in numbers:
        hit_a = [a for a, ident, _ in accounts if ident == n or _same_number(digits(ident), n)]
        hit_c = [c for c, ident in contacts if _same_number(digits(ident), n)]
        acc += hit_a
        con += hit_c
        if not hit_a and not hit_c:
            unresolved.append(n)
    return _uniq(acc), _uniq(thr), _uniq(con), _uniq(unresolved)


def _merge(a: list[str], b: list[str]) -> list[str]:
    return list(dict.fromkeys([*a, *b]))


def _uniq(items: list[str]) -> tuple[str, ...]:
    return tuple(dict.fromkeys(items))


def _accounts_of_persons(conn: sqlite3.Connection, person_ids: tuple[str, ...]) -> list[str]:
    """Accounts a person may use, for searching only: identity links that are not rejected,
    and the phone's own accounts on any device a stipulation (not rejected) ties to the person.
    This finds records to look at. It confirms nothing and raises no tier.
    """
    if not person_ids:
        return []
    marks = ",".join("?" * len(person_ids))
    linked = conn.execute(
        f"SELECT account_id FROM identity_links WHERE person_id IN ({marks})"  # noqa: S608
        " AND status != 'rejected' ORDER BY account_id",
        person_ids,
    ).fetchall()
    owned: list[tuple[str]] = []
    if _has_table(conn, "stipulations"):
        owned = conn.execute(
            "SELECT a.id FROM stipulations s JOIN accounts a ON a.device_id = s.subject_id"  # noqa: S608
            " WHERE s.kind = 'device_owner' AND s.status != 'rejected'"
            f" AND s.person_id IN ({marks}) ORDER BY a.id",
            person_ids,
        ).fetchall()
    return [r[0] for r in [*linked, *owned]]


def same_identifier_accounts(conn: sqlite3.Connection, account_ids: Iterable[str]) -> list[str]:
    """The accounts given, then every account on any phone with the same app and identifier.

    Each phone's report keeps its own account rows, so a person's number on their own phone and
    the same number in the other phone's log are two accounts. This finds both for searching;
    like every identifier match here, it links no identity.
    """
    ids = list(dict.fromkeys(account_ids))
    if not ids:
        return []
    # an account the export shows by a name alone is not every account shown by that name
    held = conn.execute(
        "SELECT id, app, identifier, display_name FROM accounts ORDER BY id"
    ).fetchall()
    keys = {aid: account_key(aid, app, ident, shown) for aid, app, ident, shown in held}
    rows = [(aid, app, ident) for aid, app, ident, _ in held if not name_only(keys[aid])]
    wanted = set(ids)
    named = {aid: (app.casefold(), ident) for aid, app, ident in rows if aid in wanted}
    out = list(ids)
    for aid, app, ident in rows:
        if aid not in named and any(
            app.casefold() == napp and _same_account(app, ident, nident)
            for napp, nident in named.values()
        ):
            out.append(aid)
    by_name = {k for aid in ids if (k := keys.get(aid)) and name_only(k)}
    return out + [aid for aid, k in keys.items() if k in by_name and aid not in wanted]


def _has_table(conn: sqlite3.Connection, name: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type IN ('table', 'view') AND name = ?", (name,)
    ).fetchone()
    return row is not None


def _sources_of_devices(conn: sqlite3.Connection, device_ids: tuple[str, ...]) -> tuple[str, ...]:
    if not device_ids:
        return ()
    marks = ",".join("?" * len(device_ids))
    rows = conn.execute(
        f"SELECT DISTINCT source_id FROM devices WHERE id IN ({marks}) ORDER BY source_id",  # noqa: S608
        device_ids,
    ).fetchall()
    return tuple(r[0] for r in rows) or ("(no such device)",)


def claim_text(conn: sqlite3.Connection, claim_id: str) -> str | None:
    row = conn.execute("SELECT text FROM claims WHERE id = ?", (claim_id,)).fetchone()
    return row[0] if row else None


def _channel_apps(conn: sqlite3.Connection, channels: Iterable[str]) -> tuple[str, ...]:
    """The apps a query searches for these channels. A phone message service ('imessage',
    'sms'; contracts 0.10.0) is no app name: it searches every app of a phone's own messages
    ("Native Messages", "SMS"), whatever service a record there was, so the labeler sees the
    records the checks read and those whose service the source did not give. Retrieval is a
    search aid; the checks decide which service a record was."""
    given = tuple(channels)
    if not {c.strip().casefold() for c in given} & SERVICE_CHANNELS:
        return given
    held = [
        app
        for (app,) in conn.execute("SELECT DISTINCT app FROM threads WHERE app IS NOT NULL")
        if phone_message_app(app)
    ]
    return _uniq([*given, *sorted(held, key=str.casefold)])


def query_for(
    assumption: Assumption, conn: sqlite3.Connection, claim: str | None = None
) -> RetrievalQuery:
    """Build the query from the assumption's typed params and its claim's wording.

    Params set the filters: accounts (plus those of named persons), devices, channels and the
    time window. The named accounts are one side and each named person another; each side also
    covers its accounts' same-identifier copies on other phones. The assumption text is a
    rendering of its template and is never parsed. The claim text (looked up by claim_id when
    `claim` is not given) adds ranking keywords, and, only when the params name no account or
    person, the handles, numbers and quoted names to search by. params.quoted_text is searched
    as a phrase.
    """
    p = assumption.params
    if claim is None:
        claim = claim_text(conn, assumption.claim_id)
    handles, numbers, keywords = extract_terms(claim or "")
    names = quoted(claim or "")
    quote = normalize(p.quoted_text).strip() if p.quoted_text else None
    if quote:
        keywords = _merge([quote], keywords)
    acc: tuple[str, ...] = ()
    thr: tuple[str, ...] = ()
    con: tuple[str, ...] = ()
    unresolved: list[str] = []
    sides: list[tuple[str, ...]] = []
    if p.account_ids:
        sides.append(tuple(same_identifier_accounts(conn, p.account_ids)))
    for person in p.person_ids:
        found = _accounts_of_persons(conn, (person,))
        if found:
            sides.append(tuple(same_identifier_accounts(conn, found)))
        else:
            unresolved.append(person)  # a named person with no account to search by
    if p.handles and p.person_ids and not p.account_ids:
        # "@northstar is ALEXANDER SOKOLOV": the handle's own records are what such a claim is
        # about, whatever links the person has, so the handle is one more side to search.
        h_acc, h_thr, _, h_unresolved = resolve_identifiers(conn, p.handles, ())
        if h_acc:
            sides.append(tuple(same_identifier_accounts(conn, h_acc)))
        thr = _uniq([*thr, *h_thr])
        unresolved += h_unresolved
    if sides:
        acc = _uniq([a for side in sides for a in side])
    elif not p.person_ids:
        acc, thr, con, found_unresolved = resolve_identifiers(conn, handles, numbers, names)
        unresolved += found_unresolved
    window, claimed = p.window, None
    if window is not None and about_a_day.words(window.raw):
        # "on or about March 13": an expert sees the days near it
        claimed = (window.start_utc.astimezone(UTC), window.end_utc.astimezone(UTC))
        window = about_a_day.reach(window)
    return RetrievalQuery(
        account_ids=acc,
        thread_ids=thr,
        contact_ids=con,
        sides=tuple(sides) if len(sides) > 1 else (),
        source_ids=_sources_of_devices(conn, p.device_ids),
        apps=_channel_apps(conn, p.channels),
        start_utc=window.start_utc.astimezone(UTC) if window else None,
        end_utc=window.end_utc.astimezone(UTC) if window else None,
        claimed=claimed,
        keywords=tuple(keywords),
        quote=quote or None,
        unresolved=_uniq(unresolved),
    )


# ---------------------------------------------------------------- searching


@dataclass(frozen=True)
class _Hit:
    id: str
    ref: SourceRef
    text: str
    ts: str | None
    kw: float  # share of keywords matched
    tier: int  # 0 keyword only, PARTY, BETWEEN
    quote_hit: bool = False


def _in_window(q: RetrievalQuery, ts: datetime | None) -> bool:
    if not q.has_window:
        return True
    if ts is None:
        return False  # an unknown time is never inside a window
    if q.start_utc is not None and ts < q.start_utc:
        return False
    return q.end_utc is None or ts <= q.end_utc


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


class _Matches:
    """The records one query keeps, as positions in the case's records (record_index.py), which
    are in rank order. A message, call or contact is kept when it names a filtered party, or,
    when the query filters by none, when it holds a keyword; an attachment, when its file name
    holds one."""

    def __init__(self, records: Records, q: RetrievalQuery) -> None:
        self.records, self.q = records, q
        entries = records.entries
        kinds = set(q.kinds)
        self._accounts, self._threads = frozenset(q.account_ids), frozenset(q.thread_ids)
        if q.has_window or q.apps:
            kinds.discard("contact")  # contacts carry no time and belong to no channel
        self._apps: dict[tuple[str | None, bool], bool] = {}
        # position -> how many of the query's keywords it holds, for each record holding one
        held: Counter[int] = Counter()
        for kw in q.keywords:
            held.update(records.holding(kw))
        self.held = held
        self._cards = self._party_cards() if "contact" in kinds else set()

        def scoped(i: int) -> bool:
            e = entries[i]
            if e.kind not in kinds or (q.source_ids and e.source_id not in q.source_ids):
                return False
            return e.kind == "contact" or self._channel_ok(e)

        self.scoped = scoped
        # Records of the filtered parties, whatever they hold. Most name one side and no keyword,
        # so they are walked in rank order only as far as a search needs.
        self.party = self._party_positions()
        between = self._between() if q.sides else set()
        # The kept records that rank above, or beside, a plain record of one party: those that
        # hold a keyword or join two sides, with the side they are kept on.
        self.tiers: dict[int, int] = {}
        for i in {*held, *between}:
            if scoped(i):
                hit = self._is_party(i)
                if hit or entries[i].kind == "attachment" or not q.has_party_filter:
                    self.tiers[i] = BETWEEN if i in between else PARTY if hit else 0

    def _channel_ok(self, e: Entry) -> bool:
        key = (e.app, e.kind == "call")
        if key not in self._apps:
            self._apps[key] = self.q.channel_ok(*key)
        return self._apps[key]

    def _is_party(self, i: int) -> bool:
        e = self.records.entries[i]
        if e.kind == "contact":
            return (e.source_id, e.locator) in self._cards
        return e.thread in self._threads or not self._accounts.isdisjoint(e.involved)

    def _party_cards(self) -> set[tuple[str, str]]:
        """Contact cards matched by id or by the identifier of a filtered account. A card can
        hold several entries (a number and a messenger id); when one matches, all are kept."""
        records, q = self.records, self.q
        if not (q.contact_ids or q.account_ids):
            return set()
        wanted = [
            (normalize(ident), digits(ident))
            for a in q.account_ids
            if (ident := records.identifiers.get(a)) is not None
        ]
        cards = set()
        for i, form, number in records.contact_forms:
            e = records.entries[i]
            if e.id in q.contact_ids or any(
                form == f or _same_number(number, n) for f, n in wanted
            ):
                cards.add((e.source_id, e.locator))
        return cards

    def _party_positions(self) -> list[int]:
        records, q = self.records, self.q
        lists = [records.by_account.get(a, []) for a in dict.fromkeys(q.account_ids)]
        lists += [records.by_thread.get(t, []) for t in dict.fromkeys(q.thread_ids)]
        if self._cards:
            lists.append([i for i in records.by_kind.get("contact", ()) if self._is_party(i)])
        lists = [x for x in lists if x]
        if len(lists) < 2:
            return lists[0] if lists else []
        return sorted(set().union(*lists))

    def _between(self) -> set[int]:
        """Records that join two sides. Such a record touches a side besides the one with the
        most records (the phone owner's, as a rule), so that side's need no reading."""
        records, q = self.records, self.q
        sizes = [sum(len(records.by_account.get(a, ())) for a in side) for side in q.sides]
        most = sizes.index(max(sizes))
        near = {
            i
            for n, side in enumerate(q.sides)
            if n != most
            for a in side
            for i in records.by_account.get(a, ())
        }
        return {
            i
            for i in near
            if _tier(q, set(records.entries[i].involved), self._is_party(i)) == BETWEEN
        }

    def _plain(self, positions: Iterable[int]) -> Iterator[int]:
        """Those of a party's records that hold no keyword and join no two sides."""
        return (i for i in positions if i not in self.tiers and self.scoped(i))

    def inside(self) -> Iterator[_Hit]:
        """The kept records inside the window, best first: by side, then the share of keywords,
        then rank order. Yielded one at a time, because a search stops at k. For an approximate
        date the records are few (days, not the case), and the day it writes comes before the
        days near it."""
        q, times = self.q, self.records.times if self.q.has_window else None

        def fits(i: int) -> bool:
            return times is None or _in_window(q, times[i])

        ranked = sorted((-t, -self.held[i], i) for i, t in self.tiers.items() if fits(i))
        plain = ((-PARTY, 0, i) for i in self._plain(self.party) if fits(i))
        best = merge(ranked, plain)
        if q.claimed is not None:
            best = iter(sorted(best, key=lambda x: (*x[:2], *self._from_claimed(x[2]), x[2])))
        for _, _, i in best:
            yield self.hit(i)

    def _from_claimed(self, i: int) -> tuple[bool, bool, timedelta]:
        """Contacts first and records with no time last, as in rank order; between them, how far
        a record is from the days an approximate date writes."""
        at, away = self.records.times[i], timedelta(0)
        if at is not None and self.q.claimed is not None:
            away = max(self.q.claimed[0] - at, at - self.q.claimed[1], away)
        return self.records.entries[i].kind != "contact", at is None, away

    def hit(self, i: int) -> _Hit:
        e, q = self.records.entries[i], self.q
        kw = self.held[i] / len(q.keywords) if q.keywords else 0.0
        quote = e.kind == "message" and bool(q.quote) and i in self.records.holding(q.quote or "")
        return _Hit(e.id, e.ref, e.text, e.ts, kw, self.tiers.get(i, PARTY), quote)

    def edges(self) -> list[_Hit]:
        """Records just outside the window: the nearest before and after, and the quoted text."""
        q, records = self.q, self.records
        entries, times = records.entries, records.times
        start, end = q.start_utc, q.end_utc
        out: list[int] = []

        def timed(i: int) -> bool:
            return times[i] is not None and not entries[i].id.startswith("att:")

        if q.has_party_filter:
            # Rank order is time order for the records that have a time, so the nearest before
            # is the last of the pool and the nearest after its first.
            if q.sides:
                pool = sorted(i for i, t in self.tiers.items() if t == BETWEEN)
                scoped = timed
            else:
                pool = self.party

                def scoped(i: int) -> bool:
                    return timed(i) and self.scoped(i)

            if start is not None:
                out += islice((i for i in reversed(pool) if scoped(i) and times[i] < start), 1)
            if end is not None:
                out += islice((i for i in pool if scoped(i) and times[i] > end), 1)
        if q.quote:

            def gap(i: int) -> timedelta:
                ts: datetime = times[i]  # type: ignore[assignment]
                if start is not None and ts < start:
                    return start - ts
                return ts - end if end is not None else timedelta(0)

            near = sorted(
                (gap(i), entries[i].id, i)
                for i in records.holding(q.quote)
                if entries[i].kind == "message"
                and timed(i)
                and not _in_window(q, times[i])
                and gap(i) <= QUOTE_EDGE
                and self.kept(i)
            )
            out += [i for _, _, i in near[:MAX_QUOTE_EDGES] if i not in out]
        return [self.hit(i) for i in out]

    def kept(self, i: int) -> bool:
        return i in self.tiers or (self.q.has_party_filter and self.scoped(i) and self._is_party(i))


def _companions(
    conn: sqlite3.Connection, records: Records, q: RetrievalQuery, h: _Hit
) -> list[_Hit]:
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
        out += [_message_hit(conn, mid, h) for mid in _message_mirrors(records, h.id, h.ts, h.text)]
        if h.quote_hit:
            near = context_ids(conn, h.id, window=1, threads=records.threads)
            out += [_message_hit(conn, mid, h) for mid in near]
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
    ts = parse_ts(ts_utc)
    span = timedelta(seconds=MIRROR_SECONDS)
    fmt = "%Y-%m-%dT%H:%M:%SZ"
    try:
        return (ts - span).astimezone(UTC).strftime(fmt), (ts + span).astimezone(UTC).strftime(fmt)
    except OverflowError:  # a date at the edge of the calendar: that very time alone
        return ts_utc, ts_utc


def _message_mirrors(records: Records, mid: str, ts: str | None, body: str) -> list[str]:
    """The same message on another phone: same app, same non-empty text, within two minutes."""
    texts = [t for t in body.split(TEXTS_APART) if t.strip()]  # two when the record writes two
    same = {i for t in texts for i in records.by_text.get(t, ())}
    if ts is None or len(same) < 2:
        return []
    rows = [records.entries[i] for i in same]
    own = next(e for e in rows if e.id == mid)
    lo, hi = _near(ts)
    return sorted(
        e.id
        for e in rows
        if e.source_id != own.source_id
        and e.ts is not None
        and lo <= e.ts <= hi
        and (e.app or "").casefold() == (own.app or "").casefold()
    )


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
    conn: sqlite3.Connection,
    q: RetrievalQuery,
    k: int,
    window: int = DEFAULT_WINDOW,
    records: Records | None = None,
) -> list[EvidenceCandidate]:
    """Top-k candidates: in-window records ranked by side, keyword share, then time and id;
    the window's edge records; and the records that come with each (see the module notes).
    records: the case's records when the caller already holds them, as an audit does."""
    if k <= 0 or not (q.has_party_filter or q.keywords):
        return []
    if records is None:
        records = Records.read(conn)
    found = _Matches(records, q)
    edges = found.edges() if q.has_window else []
    allowed = {_PREFIX_BY_KIND[kind] for kind in q.kinds}
    picked: list[_Hit] = []
    seen: set[str] = set()

    def take(h: _Hit, limit: int) -> None:
        for r in [h, *(_companions(conn, records, q, h) if h.id not in seen else [])]:
            if len(picked) >= limit:
                return
            if r.id not in seen and r.id.split(":", 1)[0] in allowed:
                seen.add(r.id)
                picked.append(r)

    budget = k - min(len(edges), k // 2)
    for h in found.inside():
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
            context_ids=context_ids(conn, h.id, window, threads=records.threads),
            retrieval_score=_score(q, h),
        )
        for h in picked
    ]


class SqlRetriever:
    """Retriever contract implementation: structured + keyword, no semantic stage yet.

    An audit asks many questions of one case, so the records are read once and kept until they
    change (Records.current: an import, a removed file, another case), the audit is over
    (`release`, called by core.pipeline.run_audit) or a case is locked."""

    version = RETRIEVER_VERSION

    def __init__(self, window: int = DEFAULT_WINDOW) -> None:
        self.window = window
        self._records: Records | None = None
        with _HOLD:
            _LIVE.add(self)

    def retrieve(
        self, assumption: Assumption, conn: sqlite3.Connection, k: int
    ) -> list[EvidenceCandidate]:
        records = self._records  # a lock in another thread may release them meanwhile
        if records is None or not records.current(conn):
            self._records = records = None  # let go of the old ones before reading the new
            records = Records.read(conn)
            with _HOLD:
                if _may_keep(conn):
                    self._records = records
        return search(conn, query_for(assumption, conn), k, self.window, records)

    def release(self) -> None:
        """Let go of the case's text."""
        with _HOLD:
            self._records = None


# A case may be locked from the screen's thread while an audit's thread searches it. A lock forgets
# the key first and runs its hooks after, so with keeping and releasing one at a time, records are
# either not kept (the key is gone) or released by the hook that follows.
_HOLD = threading.Lock()
_LIVE: WeakSet[SqlRetriever] = WeakSet()


def _may_keep(conn: sqlite3.Connection) -> bool:
    """False once the case is locked, or gone: the audit's open connection still reads it until the
    claim in hand is done, and each of those searches then reads the records for itself."""
    path = next((r[2] for r in conn.execute("PRAGMA database_list") if r[1] == "main"), "")
    if not path:
        return True  # a case in memory only
    case = Path(path)
    try:
        if encryption.database_is_plain(case):
            return True
        return encryption.key_path(case).is_file() and encryption.is_unlocked(case)
    except OSError:
        return False  # its drive is gone


def _release_all() -> None:
    with _HOLD:
        live = tuple(_LIVE)
    for r in live:
        r.release()


encryption.on_lock(_release_all)  # no message text stays in memory once a case is locked


def create(conn: sqlite3.Connection) -> SqlRetriever:
    """Pipeline entry point (core.pipeline.real_components)."""
    return SqlRetriever()
