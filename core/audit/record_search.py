"""Read-only searches of a case's records, for the step that looks for the records a claim is
about (core/audit/claim_search.py).

Every answer is plain text: how many records matched in all, what was searched, then the records
one line each with their ids. A record prints as the stance labeler reads it (CaseNames sender
lines, the phone's local time), so nobody's name is guessed: brackets hold only the people the
expert tied to an account. A search that finds nothing says what it searched and never that the
thing did not happen. Nothing here writes.
"""

from __future__ import annotations

import json
import re
import sqlite3
import unicodedata
from bisect import bisect_left
from collections import Counter
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, timedelta
from functools import cached_property
from itertools import groupby
from typing import Any, NamedTuple
from zoneinfo import ZoneInfo

from core.audit.checks._common import namespace
from core.audit.context import _natural, context_ids
from core.audit.readable import CaseNames, case_names
from core.enrich.local_time import device_zone, format_local, parse_utc
from core.enrich.records import get_record
from core.identity.aliases import person_names
from core.review import account_names, device_names
from core.usable_time import UsableTimes
from core.zones import device_zones, given_zones

# 0.11.0: a date outside 1990 to the import day plus two days is no usable time (V-e, #407)
VERSION = "0.11.0"
FILTERS: dict[str, tuple[str, ...]] = {
    "messages": (
        "text",
        "with",
        "from",
        "to",
        "app",
        "phone",
        "direction",
        "chat",
        "kind",
        "after",
        "before",
        "files",
        "newest",
        "page",
    ),
    "calls": (
        "with",
        "from",
        "to",
        "app",
        "phone",
        "direction",
        "kind",
        "after",
        "before",
        "min_seconds",
        "max_seconds",
        "newest",
        "page",
    ),
    "people": ("with", "app", "phone", "after", "before", "page"),
    "contacts": ("text", "phone", "page"),
    "members": ("chat", "page"),
}
PAGE = 40  # records one answer prints; the total is always printed
MAX_EITHER = 100  # choices one "a|b" may hold: each is looked for in every record
MAX_BODY = 600  # characters of one message a list prints; `around` prints it whole


# A line an app itself writes in a chat about a call: "Outgoing Call", "You started an audio call".
_CALL_NOTICE = re.compile(
    r"^\W*(?:incoming|outgoing|missed|unanswered|cancell?ed|declined|rejected)"
    r"(?: (?:audio|video|voice|group))? call\b"
    r"|^.{1,60}? (?:has )?started an? (?:audio |video |voice |group )?(?:call|chat)\b"
    r"|^\W*(?:audio|video|voice) (?:call|chat)(?: ended|\s*\n|$)"
    r"|^call \d\dh|^you called\.?$|^\S+(?: \S+){0,3} called\.?$",
    re.I,
)


# A writer who gives a name ("its kemal from the shop") or speaks of using a phone or an account.
_GIVES_NAME = re.compile(
    r"\b(?:th?is is|dis(?: is)?|it['’]?s|i['’]?m|soy|это)(?: me)?,? ([^\W\d_]{3,})", re.I
)
_USES_PHONE = re.compile(
    r"\b(?:us(?:e|ing|in|ed)|borrow\w*)\b[^.?!]{0,25}"
    r"\b(?:phone|fone|cell|handset|ipad|tablet|laptop|account|acct|insta)\b",
    re.I,
)
# Somebody else on the phone, whether or not it saves their name: "its Jo on Kofis phone",
# "this is Marta, vera is driving", "vera forgot her phone". `@` is the owner's name.
_ON_PHONE = re.compile(
    r"\b(?:th?is is|it['’]?s|i['’]?m) (?P<who>[^\W\d_]{2,}) (?:here )?(?:on|from|using|with)"
    r" (?P<whose>[^\W\d_]+)(?:['’]?s)? (?:phone|fone|cell|handset)\b",
    re.I,
)
_OWNER_AWAY = (
    r"^\W*(?:(?i:hi|hey|hello|yo)\W+(?:\w+\W+)?)?(?i:this is|it['’]?s) (?P<who>[A-Z][a-z]+)\b"
    r"[^?]*\b(?i:@)(?:['’]?s)? (?:is|was|left|forgot|has|had|ca|went|asked|said|told|will|wo|phone)"
    r"|\b(?i:@) (?:left|forgot|gave me|lent me|handed me)\b[^.?!]{0,20}\bphone\b"
)
_NOT_NAMES = frozenset(
    "the not all just one that what this your you her his our for from and but too out only very"
    " good bad fine here there about been going".split()
)
_A_NUMBER = re.compile(r"(?<![\w.])(?:\+?1[ .-]?)?\(?\d{3}\)?[ .-]{0,2}\d{3}[ .-]?\d{4}(?![\d@])")
_CHAT_DOMAIN = re.compile(r"(?<=\d)@(?:s\.whatsapp\.net|c\.us)$")
_NEVER_USED = re.compile(r"\b(?:never|not|don['’]?t|didn['’]?t|doesn['’]?t|cant|can['’]?t)\b", re.I)
_A_HANDSET = re.compile(r"\b(?:phone|fone|cell|handset)\b", re.I)
_UNTIL = re.compile(
    r"\b(?:un)?til?l? (?:(mon|tue|wed|thu|fri|sat|sun)[a-z]*|(tomorrow|tmrw))\b"
    r"|\bthis (weekend)\b",
    re.I,
)
_WEEKDAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
_NEAR_WRITER = timedelta(days=3)  # how long such a message counts when it gives no end itself
_FOR_A_DAY = timedelta(days=1)  # and one of somebody who only picked the owner's phone up


@dataclass(frozen=True)
class Found:
    """What one search returned: the text a reader sees, and what code compares when it runs the
    search again."""

    text: str
    total: int = 0
    ids: frozenset[str] = frozenset()
    # Why an empty answer cannot show that these files would hold such a record; empty = it can.
    absence_gaps: tuple[str, ...] = ()
    # The total less the records that may be a second entry of another, or an app's call note.
    least: int = 0
    # Records of the same phone, app and days that name no other side, when one was asked for.
    unnamed: int = 0


class SearchError(ValueError):
    """A search that cannot be run as asked; the text says why."""


def _fold(s: str) -> str:
    s = unicodedata.normalize("NFKC", s).replace("’", "'").replace("‘", "'")
    s = s.replace("“", '"').replace("”", '"')
    return " ".join(s.casefold().split())


def _digits(s: str) -> str:
    return re.sub(r"\D", "", s)


class _Row(NamedTuple):  # not a dataclass: a big phone makes 200,000 of them
    id: str
    device_id: str | None
    source_id: str
    app: str
    ts: datetime | None
    ts_raw: str | None
    locator: str
    sides: tuple[str | None, tuple[str, ...]]  # sender or caller, then the others
    direction: str
    text: str  # what a text search reads
    group: str  # the chat; empty for a call
    duration_s: int | None = None


class _Held(NamedTuple):
    """What one phone holds of one app: the apps' names, the first and last times, and whether
    some have none."""

    apps: list[str]
    times: list[datetime]
    no_time: bool


class _Lines:
    """The lines of an answer, each written only when it is printed: a search may find 100,000."""

    def __init__(self, rows: Sequence[Any], line: Callable[[Any], str]) -> None:
        self.rows, self.line = rows, line

    def __len__(self) -> int:
        return len(self.rows)

    def __getitem__(self, page: slice) -> list[str]:
        return [self.line(r) for r in self.rows[page]]


_KEPT = 32  # answers kept: the checks on one claim ask for the same few searches again and again


class RecordSearch:
    """The searches over one open case database, as it stands when this is made."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self.conn = conn
        self._ran: dict[str, Found] = {}
        self._who: dict[str, tuple[frozenset[str], list[str]]] = {}
        self._sides: dict[tuple[str | None, str | None], str] = {}
        self._held: dict[tuple[str, str, str], dict[str | None, _Held]] = {}
        self._named: dict[tuple[Any, ...], bool] = {}
        self.names: CaseNames = case_names(conn)
        self._zones = {
            d: device_zone(conn, d) for (d,) in conn.execute("SELECT id FROM devices ORDER BY id")
        }

    # ------------------------------------------------------------------ what the case holds

    @cached_property
    def _devices(self) -> list[tuple[str, str, str | None, str | None, str | None, str]]:
        return self.conn.execute(
            "SELECT id, label, model, os_version, timezone, source_id FROM devices ORDER BY id"
        ).fetchall()

    def phone_models(self) -> list[str]:
        """The names the files give their phones, "Galaxy S23"."""
        return [x for _, label, model, *_ in self._devices for x in (label, model) if x]

    @cached_property
    def _usable_time(self) -> UsableTimes:
        """A stored time, or None for one no phone can have written ("1970-01-01", or a day after
        the import): such a record prints what its file wrote and belongs to no period."""
        return UsableTimes(self.conn)

    @cached_property
    def _removed(self) -> set[str]:
        """Records the source itself marks as removed (its own deleted or trash mark)."""
        out: set[str] = set()
        for table in ("messages", "calls"):
            rows = self.conn.execute(f"SELECT id FROM {table} WHERE deleted_flag = 1")  # noqa: S608
            out.update(i for (i,) in rows)
        return out

    @cached_property
    def _messages(self) -> list[_Row]:
        to: dict[str, list[str]] = {}
        for m, a in self.conn.execute("SELECT message_id, account_id FROM message_recipients"):
            to.setdefault(m, []).append(a)
        files: dict[str, list[str]] = {}
        for m, f, mime in self.conn.execute(
            "SELECT message_id, file_name, mime_type FROM attachments WHERE message_id IS NOT NULL"
            " ORDER BY id"
        ):
            kind = f" ({mime})" if mime else "" if f and "." in f[-6:] else " (type not given)"
            files.setdefault(m, []).append((f or "(no file name)") + kind)
        self._files = files
        self._titles = dict(self.conn.execute("SELECT id, title FROM threads"))
        usable = self._usable_time
        rows = self.conn.execute(
            "SELECT m.id, t.device_id, m.source_id, t.app, m.ts_utc, m.ts_raw, m.locator,"
            " m.sender_account_id, m.direction, m.body, m.thread_id FROM messages m"
            " JOIN threads t ON t.id = m.thread_id"
        )
        out = [
            _Row(
                i,
                d,
                s,
                app,
                usable(s, _time(ts)),
                raw,
                loc,
                (a, tuple(to.get(i, ()))),
                way,
                body,
                th,
            )
            for i, d, s, app, ts, raw, loc, a, way, body, th in rows
        ]
        return _in_order(out)

    @cached_property
    def _calls(self) -> list[_Row]:
        usable = self._usable_time
        rows = self.conn.execute(
            "SELECT id, device_id, source_id, app, ts_utc, ts_raw, locator, from_account_id,"
            " to_account_id, direction, duration_s FROM calls"
        )
        out = [
            _Row(
                i,
                d,
                s,
                app,
                usable(s, _time(ts)),
                raw,
                loc,
                (a, (b,) if b else ()),
                way,
                "",
                "",
                length,
            )
            for i, d, s, app, ts, raw, loc, a, b, way, length in rows
        ]
        return _in_order(out)

    def overview(self) -> str:
        """The phones, people, accounts and apps, and what each file covers."""
        out = ["Phones:"]
        logged = device_names.logged_names(self.conn)
        zones, given = device_zones(self.conn), given_zones(self.conn)
        for did, label, model, osv, _tz, sid in self._devices:
            tz = zones.get(did)
            called = "; ".join(logged.get(did, []))
            out.append(
                f"- {self.names.phone(did)} (id {did}): {model or label}"
                + (f", {osv}" if osv else "")
                + (f", the document calls it {called}" if called else "")
                + f", phone time zone {tz or 'unknown'}"
                + (" (stated by the examiner, not by the file)" if tz and did in given else "")
            )
            payload = self._payload(sid)
            whole = self._read_in_full(sid) or set()
            if not tz:
                out.append("  Its times print in UTC, because its time zone is not known.")
            out.append(f"  File {payload.get('file_name') or sid}: {self._fidelity(sid)[1]}.")
            for what, rows in (("messages", self._messages), ("calls", self._calls)):
                apps: dict[str, list[_Row]] = {}
                for r in rows:
                    if r.device_id == did:
                        apps.setdefault(r.app, []).append(r)
                for app, rs in sorted(apps.items(), key=lambda x: -len(x[1])):
                    ts = [r.ts for r in rs if r.ts]
                    span = (
                        f", {self._local(min(ts), did)[:16]} to {self._local(max(ts), did)[:16]}"
                        if ts
                        else ", no times"
                    )
                    marked = sum(r.id in self._removed for r in rs)
                    out.append(
                        f"  {_app(app, what)}: {len(rs)} {what}{span}"
                        + (", read in full" if app in whole else "")
                        + (f", {marked} with the source's own removed mark" if marked else "")
                    )
        out.append("People (as the case names them) and the accounts an expert tied to them:")
        for pid, (full, aliases) in person_names(self.conn).items():
            theirs = self.names.accounts(
                a for a, n in self.names.account_names.items() if pid in self._people_of_key(n.key)
            )
            also = [x for x in aliases if x and x != full]
            out.append(
                f"- {self.names.person(pid)}"
                + (f", also {', '.join(also)}" if also else "")
                + f": {'; '.join(theirs) or 'no account tied to this person'}"
            )
        if self._writers:
            out.append(
                "Messages sent from these phones in which the writer gives a name or speaks of"
                " using a phone or an account, so its owner may not have been the one writing:"
            )
            out += [f"- {self._line(r)}" for r in self._writers[:12]]
        named = account_names.logged_names(self.conn)
        if named:
            out.append("Numbers and accounts the examiner entered under the document's names:")
            out += [f"- {ident}: {'; '.join(n)}" for ident, n in named.items()]
        events = self.conn.execute(
            "SELECT name, first_day, last_day FROM case_events ORDER BY name"
        ).fetchall()
        for name, first, last in events:
            out.append(f"Event {name}: {first}" + (f" to {last}" if last != first else ""))
        return "\n".join(out)

    _for_a_day: set[str]  # those of `_writers` that only answer the phone for its owner

    @cached_property
    def _writers(self) -> list[_Row]:
        """Outgoing messages whose words say that somebody other than the owner may be writing:
        a saved contact's first name that is not the owner's, or somebody's use of a phone."""
        saved = {
            w
            for rows in self._saved.values()
            for _, n in rows
            for w in re.findall(r"[^\W\d_]{3,}", _fold(n))
        }
        own: dict[str | None, set[str]] = {}
        people = person_names(self.conn)
        for did, pid in self.conn.execute(
            "SELECT subject_id, person_id FROM stipulations WHERE kind = 'device_owner'"
            " AND status = 'confirmed'"
        ):
            full, aliases = people.get(pid, ("", []))
            own[did] = set(re.findall(r"[^\W\d_]{3,}", _fold(" ".join((full, *aliases)))))
        out, self._for_a_day = [], set()
        for r in self._messages:
            if r.direction != "outgoing" or len(r.text) > MAX_BODY:
                continue
            names = {_fold(x) for x in _GIVES_NAME.findall(r.text)} - _NOT_NAMES
            uses = _USES_PHONE.search(r.text)
            if uses and _NEVER_USED.search(r.text[: uses.start()]):
                uses = None
            given = any(n in saved and n not in own.get(r.device_id, ()) for n in names)
            if not (given or uses):
                uses = self._owner_away(r.text, own.get(r.device_id, set()), saved)
                self._for_a_day |= {r.id} if uses else set()
            if (given or uses) and not _CALL_NOTICE.search(r.text):
                out.append(r)
        return out

    @staticmethod
    def _owner_away(text: str, own: set[str], saved: set[str]) -> re.Match[str] | None:
        """Where a message names somebody else as being on the phone of its owner."""
        m = _ON_PHONE.search(text)
        if m and (who := _fold(m["who"])) not in own | _NOT_NAMES | {"me", "my"}:
            whose = _fold(m["whose"])
            if whose in own or whose.removesuffix("s") in own:
                return m
            if whose not in ("my", "ur", "your", "the", "this", "a") and (
                who in saved or m["who"][0].isupper()
            ):
                return m
        if not own:
            return None
        names = "|".join(sorted(re.escape(n) for n in own))
        m = re.search(_OWNER_AWAY.replace("@", names), text)
        return None if m and m["who"] and _fold(m["who"]) in own | _NOT_NAMES else m

    def _writer_until(self, w: _Row) -> datetime:
        """Until when a message of `_writers` counts: the end it states ("til sunday", "today",
        "this weekend"), else a few days."""
        assert w.ts is not None  # noqa: S101  only rows with a time are asked about
        m = _UNTIL.search(w.text)
        zone = self._zones.get(w.device_id) if w.device_id else None
        if not m or zone is None:
            return w.ts + (_FOR_A_DAY if w.id in self._for_a_day else _NEAR_WRITER)
        sent = w.ts.astimezone(zone)
        day = "sun" if m[3] else (m[1] or "").lower()
        ahead = (_WEEKDAYS.index(day) - sent.weekday()) % 7 if day else 1 if m[2] else 0
        end = datetime(sent.year, sent.month, sent.day, tzinfo=zone) + timedelta(days=ahead + 1)
        return end.astimezone(w.ts.tzinfo)

    def another_writer(self, record_id: str) -> str:
        """The message that says somebody else may have written or placed a record; "" if none."""
        r = self.row(record_id)
        if r is None or r.ts is None:
            return ""
        for w in self._writers:
            if w.ts and w.id != r.id and w.ts <= r.ts < self._writer_until(w):
                if self._same_writer(w, r):
                    return w.id
        return ""

    def _same_writer(self, w: _Row, r: _Row) -> bool:
        """Whether a record went out from the phone of `w`, or from the account it was sent with
        when it speaks of no phone: a login used elsewhere says nothing of the phone's calls."""
        w_acc = self.names.account_names.get(w.sides[0] or "")
        r_acc = self.names.account_names.get(r.sides[0] or "")
        if w_acc and r_acc and _ident_key(w_acc.identifier) == _ident_key(r_acc.identifier):
            return True  # the same number or account, also as the other phone holds it
        here = r.device_id == w.device_id and r.direction == "outgoing"
        phone = _A_HANDSET.search(w.text) or namespace(w.app) in _LINE_APPS
        return here and (bool(phone) or _fold(w.app) in _TEXT_KINDS or r.app == w.app)

    def _maybe_another(self, rows: Iterable[_Row]) -> list[str]:
        """Notes for results sent or placed from a phone soon after one of `_writers`."""
        out = []
        timed = [r for r in rows if r.ts]  # in the order of their times, as every search keeps them
        times = [r.ts for r in timed if r.ts]
        for w in self._writers:
            if w.ts is None:
                continue
            until = self._writer_until(w)
            hit = [
                r
                for r in timed[bisect_left(times, w.ts) : bisect_left(times, until)]
                if r.id != w.id and self._same_writer(w, r)
            ]
            if hit:
                out.append(
                    f"before {len(hit)} of these (the first is {hit[0].id}), this was sent from"
                    f" {self._phone(w.device_id)} ({w.id}, {self._day(w)}, {w.app}):"
                    f" {json.dumps(w.text[:120], ensure_ascii=False)}"
                )
        return out[:4]

    def _fidelity(self, sid: str) -> tuple[bool, str]:
        """Whether a file is a full extraction, and what that means for a reader."""
        row = self.conn.execute("SELECT fidelity FROM sources WHERE id = ?", (sid,)).fetchone()
        value = row[0] if row else None
        return value == "full_extraction", {
            "curated_report": "a report whose maker chose what it holds, so records may be"
            " missing from it",
            "full_extraction": "a full extraction of the apps it parsed",
        }.get(value, "how complete it is, is not known")

    def _read_in_full(self, sid: str) -> set[str] | None:
        """The apps the importer says it read whole; None when it does not say."""
        apps = self._payload(sid).get("apps_read_in_full")
        return None if apps is None else set(apps)

    def _payload(self, sid: str) -> dict[str, Any]:
        row = self.conn.execute(
            "SELECT payload_json FROM source_coverage WHERE source_id = ?", (sid,)
        ).fetchone()
        out: dict[str, Any] = json.loads(row[0]) if row else {}
        return out

    def _people_of_key(self, k: Any) -> tuple[str, ...]:
        return self.names.confirmed.get(k, ())

    # ------------------------------------------------------------------ filters

    def _device(self, phone: str | None) -> str | None:
        if not phone:
            return None
        want = device_names.keys(phone)
        logged = device_names.logged_names(self.conn)
        for did, label, model, _os, _tz, sid in self._devices:
            forms = {did, sid, label, model or "", self.names.phone(did), *logged.get(did, [])}
            if any(want & device_names.keys(f) for f in forms if f):
                return did
        known = ", ".join(self.names.phone(d[0]) for d in self._devices)
        raise SearchError(f"no phone called {phone!r}; the phones are: {known}")

    @cached_property
    def _called(self) -> dict[str, list[str]]:
        """A number or account id the examiner entered -> the document's names for it."""
        return account_names.logged_names(self.conn)

    @cached_property
    def _saved(self) -> dict[str, list[tuple[str | None, str]]]:
        """Digits or id of a contact -> (phone, the name that phone saved for it)."""
        out: dict[str, list[tuple[str | None, str]]] = {}
        rows = self.conn.execute("SELECT device_id, name, identifier FROM contacts ORDER BY id")
        for did, name, ident in rows:
            if name:
                out.setdefault(_ident_key(ident), []).append((did, name))
        return out

    def saved_for(self, name: str, beside: str) -> bool:
        """Whether a phone saved a name for a full number that stands in the words beside it."""
        ends = {re.sub(r"\D", "", x)[-10:] for x in re.findall(r"\+?\d[\d() .-]{8,}\d", beside)}
        return any(
            _fold(n) == _fold(name)
            for ident, names in self._saved.items()
            if ident.isdigit() and len(ident) > 9 and ident[-10:] in ends
            for _, n in names
        )

    def _matches_who(self, who: str) -> frozenset[str]:
        """The accounts `who` may mean: a person's name (accounts an expert tied to them), a
        number or part of one, a handle, a display name or a saved contact's name."""
        if who not in self._who:
            before = self._asides
            self._asides = []
            hits = self._accounts_of(who)
            self._who[who] = hits, self._asides
            self._asides = before
        hits, notes = self._who[who]
        self._asides += notes
        return hits

    def _accounts_of(self, who: str) -> frozenset[str]:
        want = _fold(who)
        num = _digits(who)
        by_number = len(num) >= 4 and not re.search(r"[A-Za-z@]", who)
        people = {
            pid
            for pid, (full, aliases) in person_names(self.conn).items()
            for n in (full, *aliases, self.names.person(pid))
            if n and (_fold(n) == want or want in _fold(n).split())
        }
        named = {
            ident
            for ident, names in self._called.items()
            if any(want in (_fold(n), _fold(n).removeprefix("the ")) for n in names)
        }
        exact: set[str] = set()  # accounts whose whole name or handle is the one asked for
        part: set[str] = set()
        for aid, acc in self.names.account_names.items():
            if people & set(self.tied(aid)[0]) or any(
                account_names.holds(ident, acc.identifier, acc.app) for ident in named
            ):
                exact.add(aid)
                part.add(aid)
            elif by_number:
                if _digits(acc.identifier).endswith(num[-10:]):
                    exact.add(aid)
            else:
                saved = [n for _, n in self._saved.get(_ident_key(acc.identifier), [])]
                forms = [_fold(x) for x in (acc.identifier, self._shown.get(aid) or "", *saved)]
                if want in forms:
                    exact.add(aid)
                if any(want in f for f in forms):
                    part.add(aid)
        hits = exact or part
        if not hits:
            titled = [
                " ".join(t.split())[:60]
                for (t,) in self.conn.execute(
                    "SELECT DISTINCT title FROM threads WHERE title IS NOT NULL ORDER BY title"
                )
                if want and want.lstrip("@") in _fold(t)
            ]
            self._asides.append(
                f"no account is known here as {who!r}"
                + (f"; a chat has it in its title: chat {titled[0]!r}" if titled else "")
            )
        if exact and part - exact:
            others = sorted({self._side(x, None) for x in part - exact})
            self._asides.append(
                f"{who!r} is taken as that whole name; names that only contain it were left out:"
                f" {', '.join(others[:4])}"
            )
        if people:
            nums = {_ident_key(self.names.account_names[x].identifier) for x in hits}
            nums = {n for n in nums if n.isdigit()}
            loose = {
                x
                for x, acc in self.names.account_names.items()
                if x not in hits and _ident_key(acc.identifier) in nums
            }
            untied = sorted({self._side(x, None) for x in loose})
            if untied:
                self._asides.append(
                    f"accounts that hold the same number as {who} but that no expert tied to"
                    f" anyone were left out: {'; '.join(untied[:4])}"
                )
        return frozenset(hits)

    _asides: list[str] = []  # noqa: RUF012  replaced by every search: what a reader must know about how the last search read its filters

    def _when(self, value: str, zone: ZoneInfo | None, end: bool) -> datetime:
        m = re.fullmatch(r"(\d{4})-(\d\d)-(\d\d)(?:[T ](\d\d):(\d\d)(?::(\d\d))?)?", value.strip())
        if not m:
            raise SearchError(f"{value!r} is not YYYY-MM-DD or YYYY-MM-DD HH:MM")
        y, mo, d, h, mi, s = (int(x) if x else 0 for x in m.groups())
        try:
            t = datetime(y, mo, d, h, mi, s, tzinfo=zone or ZoneInfo("UTC"))
        except ValueError as e:
            raise SearchError(f"{value!r}: {e}") from e
        if end:  # a day is whole, a minute is whole
            try:
                t += timedelta(days=1) if m.group(4) is None else timedelta(minutes=1)
            except OverflowError as e:
                raise SearchError(f"{value!r} is past the last day a date can hold") from e
        return t

    @cached_property
    def _message_places(self) -> tuple[list[datetime], dict[str, list[int]]]:
        """The times of the messages, in order, and where each account's chats stand among them."""
        chats: dict[str, list[int]] = {}
        for n, r in enumerate(self._messages):
            chats.setdefault(r.group, []).append(n)
        places: dict[str, list[int]] = {}
        for chat, members in self._members.items():
            for x in members:
                places.setdefault(x, []).extend(chats[chat])
        return [r.ts for r in self._messages if r.ts], places

    @cached_property
    def _call_places(self) -> tuple[list[datetime], dict[str, list[int]]]:
        """The same of the calls: where each account's calls stand."""
        places: dict[str, list[int]] = {}
        for n, r in enumerate(self._calls):
            for x in {r.sides[0], *r.sides[1]} - {None}:
                places.setdefault(str(x), []).append(n)
        return [r.ts for r in self._calls if r.ts], places

    def _worth_reading(
        self,
        rows: list[_Row],
        who: Iterable[frozenset[str]],
        bounds: Iterable[tuple[datetime | None, datetime | None]],
    ) -> list[_Row]:
        """The rows of the period and the accounts asked for, in order: no other can fit. The
        rows with a time stand first, in the order of their times. A shorter list is read whole."""
        if rows is not self._messages and rows is not self._calls:
            return rows
        times, places = self._message_places if rows is self._messages else self._call_places
        lows = [lo for lo, _ in bounds if lo]
        highs = [hi for _, hi in bounds if hi]
        first = bisect_left(times, min(lows)) if lows else 0
        end = bisect_left(times, max(highs)) if highs else len(times) if lows else len(rows)
        fit: set[int] | None = None
        for hits in who:
            here = {n for x in hits for n in places.get(x, ()) if first <= n < end}
            fit = here if fit is None else fit & here
        return rows[first:end] if fit is None else [rows[n] for n in sorted(fit)]

    def _filter(self, rows: list[_Row], a: Mapping[str, Any]) -> list[_Row]:
        self._asides = []
        did = self._device(a.get("phone"))
        app = _fold(a["app"]) if a.get("app") else None
        way = _fold(a["direction"]) if a.get("direction") else None
        way = _WAYS.get(way, way) if way else None
        if way and way not in ("incoming", "outgoing", "missed", "unknown"):
            raise SearchError("direction is incoming, outgoing, missed or unknown")
        chat = self._chat(a["chat"]) if a.get("chat") else None
        kinds = _either(a["kind"]) if a.get("kind") else []
        tests = {k: self._matches_who(a[k]) for k in ("with", "from", "to") if a.get(k)}
        bounds: dict[str | None, tuple[datetime | None, datetime | None]] = {}
        for d in (None, *self._zones):
            z = self._zones.get(d) if d else None
            bounds[d] = (
                self._when(a["after"], z, False) if a.get("after") else None,
                self._when(a["before"], z, True) if a.get("before") else None,
            )
        kept = self._worth_reading(rows, tests.values(), bounds.values())
        if did:
            kept = [r for r in kept if r.device_id == did]
        if app:
            what = {(r.app, bool(r.group)) for r in kept}
            fits = {
                (x, chatted)
                for x, chatted in what
                if app in _fold(f"{x} {_app(x, 'messages' if chatted else 'calls')}")
            }
            kept = [r for r in kept if (r.app, bool(r.group)) in fits]
        if way:
            kept = [r for r in kept if r.direction == way]
        if chat is not None:
            kept = [r for r in kept if r.group in chat]
        if kinds:
            kept = [r for r in kept if _fold(self._kinds.get(r.id) or "") in kinds]
        if "with" in tests:
            who = tests["with"]
            kept = [
                r
                for r in kept
                if r.sides[0] in who
                or not who.isdisjoint(r.sides[1])
                or (r.group and not who.isdisjoint(self._chat_sides(r.group)))
            ]
        if "from" in tests:
            kept = [r for r in kept if r.sides[0] in tests["from"]]
        if "to" in tests:
            kept = [r for r in kept if not tests["to"].isdisjoint(r.sides[1])]
        if a.get("after") or a.get("before"):
            out = []
            for r in kept:
                lo, hi = bounds[r.device_id if r.device_id in bounds else None]
                if r.ts and (lo is None or r.ts >= lo) and (hi is None or r.ts < hi):
                    out.append(r)
            return out
        return list(kept)

    @cached_property
    def _kinds(self) -> dict[str, str]:
        """What the source says a message went by (iMessage, SMS) or a call was (video, voicemail);
        a record it says nothing about is not here."""
        said: dict[str, str | None] = {}
        for table, cols in (
            ("message_services", "message_id, service"),
            ("call_kinds", "call_id, kind"),
        ):
            if self.conn.execute(  # a case made before these tables has none
                "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (table,)
            ).fetchone():
                said.update(self.conn.execute(f"SELECT {cols} FROM {table}"))  # noqa: S608
        out: dict[str, str] = {}
        for rows in (self._messages, self._calls):
            for r in rows:
                if value := said.get(r.id):
                    out[r.id] = str(value)
                elif _fold(r.app) in _TEXT_KINDS:
                    out[r.id] = _fold(r.app)
        return out

    @cached_property
    def _members(self) -> dict[str, set[str]]:
        out: dict[str, set[str]] = {}
        for r in self._messages:
            first, others = r.sides
            out.setdefault(r.group, set()).update(x for x in (first, *others) if x)
        return out

    def _chat_sides(self, thread: str) -> set[str]:
        return self._members.get(thread, set())

    def _chat(self, value: str) -> set[str]:
        """Chats by a message's id, or by words of their title."""
        row = self.conn.execute("SELECT thread_id FROM messages WHERE id = ?", (value,)).fetchone()
        if row:
            return {row[0]}
        want = _fold(value).lstrip("@")
        rows = self.conn.execute("SELECT id, title FROM threads WHERE title IS NOT NULL")
        out = {t for t, title in rows if want and want in _fold(title)}
        if not out:
            self._asides.append(f"no chat has {value!r} in its title")
        return out

    # ------------------------------------------------------------------ searches

    def run(self, search: str, filters: Mapping[str, Any]) -> Found:
        """One search by name, as the model asks for it and as code repeats it."""
        if search not in FILTERS:
            raise SearchError(f"no search called {search!r}; the searches are {', '.join(FILTERS)}")
        unknown = sorted(set(filters) - set(FILTERS[search]))
        if unknown:
            raise SearchError(
                f"{search} has no filter {', '.join(unknown)};"
                f" it takes {', '.join(FILTERS[search])}"
            )
        asked = f"{search} {list(filters.items())!r}"  # in their order: the answer prints them
        if asked not in self._ran:
            if len(self._ran) >= _KEPT:
                self._ran.pop(next(iter(self._ran)))
            self._asides = []  # never the notes of the search before
            self._ran[asked] = getattr(self, search)(**filters)
        return self._ran[asked]

    def messages(self, **a: Any) -> Found:
        rows = self._filter(self._messages, a)
        if a.get("text"):
            words, marks = [], []
            for w in _either(a["text"]):
                (words if w[0].isalnum() else marks).append(re.escape(w))
            if words:  # each at the start of a word: "van" is not in "advance"
                marks.append(rf"(?<!\w)(?:{'|'.join(words)})")
            rx = re.compile("|".join(marks) or r"(?!)")
            rows = [r for r in rows if rx.search(self._words_of[r.id])]
        if a.get("files"):
            rows = [r for r in rows if r.id in self._files]
        return self._print("messages", rows, a)

    @cached_property
    def _words_of(self) -> dict[str, str]:
        """What a text search reads of each message: its text and its files' names, folded."""
        return {r.id: _fold(" ".join((r.text, *self._names_in(r)))) for r in self._messages}

    def _names_in(self, r: _Row) -> list[str]:
        return self._files.get(r.id, [])

    def members(self, **a: Any) -> Found:
        """The accounts seen on either side of a chat."""
        out = []
        for t in sorted(self._chat(a.get("chat") or "")):
            row = self.conn.execute("SELECT device_id, app, title FROM threads WHERE id = ?", (t,))
            did, app, title = row.fetchone()
            for x in sorted(self._chat_sides(t)):
                out.append(
                    f"{self._phone(did)} | {app} chat {title or '(no title)'} |"
                    f" {self._side(x, did)}"
                )
        return self._list(f"Accounts seen in the chat {a.get('chat')!r}", out, a)

    def people(self, **a: Any) -> Found:
        """Who each phone's messages and calls are with, most first."""
        out: list[str] = []
        for what, rows in (("messages", self._messages), ("calls", self._calls)):
            kept = [r for r in self._filter(rows, a) if not r.group or not self._is_group(r)]
            per: Counter[tuple[str | None, str, str]] = Counter()
            for g in self._joined(kept):
                r = g[0]
                first, others = r.sides
                far = [x for x in (first, *others) if x and not self._own(x, r.device_id)]
                if not far and r.group:
                    far = [x for x in self._chat_sides(r.group) if not self._own(x, r.device_id)]
                    far = far if len(far) == 1 else []  # which of two it was is not said
                who = self._side(far[0], r.device_id) if far else "(other side not in the record)"
                per[(r.device_id, r.app, who)] += 1
            for (d, app, who), n in per.most_common():
                out.append(f"{self._phone(d)} | {n} {app} {what} with {who}")
        self._asides.append(
            "group chats are not counted here, and copies of one message on two phones count once"
        )
        head = "One-to-one messages and calls by phone, app and other side"
        return self._list(head, out, a)

    def _is_group(self, r: _Row) -> bool:
        return len(self._chat_sides(r.group)) > 2

    def _own(self, aid: str, did: str | None) -> bool:
        acc = self.names.account_names.get(aid)
        return bool(acc and acc.own and self._home.get(aid) == did)

    @cached_property
    def _home(self) -> dict[str, str | None]:
        return dict(self.conn.execute("SELECT id, device_id FROM accounts"))

    def calls(self, **a: Any) -> Found:
        rows = self._filter(self._calls, a)
        for name, keep in (("min_seconds", 1), ("max_seconds", -1)):
            if a.get(name) is not None:
                if not str(a[name]).isdigit():
                    raise SearchError(f"{name} is a whole number of seconds")
                n = int(a[name])
                rows = [
                    r for r in rows if r.duration_s is not None and keep * (r.duration_s - n) >= 0
                ]
        return self._print("calls", rows, a)

    def contacts(self, **a: Any) -> Found:
        did = self._device(a.get("phone"))
        wants = [(w, _digits(w)) for w in _either(a.get("text") or "")] or [("", "")]

        def hit(name: str | None, ident: str) -> bool:
            return any(
                w in _fold(name or "")
                or w in _fold(ident)
                or (len(num) >= 4 and num in _digits(ident))
                for w, num in wants
            )

        self._asides = []
        out = []
        ids = []
        for i, d, name, ident in self.conn.execute(
            "SELECT id, device_id, name, identifier FROM contacts ORDER BY id"
        ):
            if hit(name, ident) and (not did or d == did):
                ids.append(i)
                out.append(f"{i} | on {self._phone(d)} | {name or '(no name)'}: {ident}")
        on = {s: d for d, *_, s in self._devices}
        for i, name, ident, app, d, src in self.conn.execute(
            "SELECT id, display_name, identifier, app, device_id, source_id FROM accounts"
            " ORDER BY id"
        ):
            if a.get("text") and hit(name, ident) and (not did or on.get(src) == did):
                own = ", the phone's own account" if d else ""
                people = ", ".join(self.names.person(x) for x in self.tied(i)[0])
                out.append(
                    f"account {app} {ident}, shown on {self._phone(on.get(src))} as"
                    f" {name or '(no name)'}{own}"
                    + (f", tied by an expert to {people}" if people else ", tied to nobody")
                )
        return self._list(
            f"Saved contacts and accounts matching {a.get('text')!r}", out, a, ids=ids
        )

    @cached_property
    def _by_id(self) -> dict[str, _Row]:
        return {r.id: r for r in (*self._messages, *self._calls)}

    def row(self, record_id: str) -> _Row | None:
        """A message's or a call's stored row."""
        return self._by_id.get(record_id)

    def over(self, first: datetime, last: datetime) -> list[_Row]:
        """Every message and call from one moment to another, in every app and on every phone."""
        return [r for r in (*self._messages, *self._calls) if r.ts and first <= r.ts <= last]

    def zone(self, device_id: str | None) -> ZoneInfo | None:
        return self._zones.get(device_id) if device_id else None

    def line(self, record_id: str) -> str:
        """One record as a list prints it, its text whole."""
        r = self.row(record_id)
        if r is not None:
            return self._line(r, whole=True)
        rec = get_record(self.conn, record_id)
        return f"{record_id} | {rec.text}" if rec else ""

    def around(self, record_id: str, n: int = 10) -> str:
        """A record whole, with the messages around it in its chat (a call: on its phone)."""
        rec = get_record(self.conn, record_id)
        if rec is None:
            raise SearchError(f"no record {record_id!r}")
        by_id = self._by_id
        ids = list(context_ids(self.conn, record_id, min(int(n), 40), include_target=True))
        rows = sorted(
            {by_id[i] for i in ids if i in by_id}
            | ({by_id[record_id]} if record_id in by_id else set()),
            key=_order,
        )
        out = [("> " if r.id == record_id else "  ") + self._line(r, whole=True) for r in rows]
        return "\n".join(out or [f"{record_id} | {rec.text}"])

    def record(self, record_id: str) -> str:
        return self.around(record_id, 0)

    # ------------------------------------------------------------------ copies

    def _joined(self, rows: Iterable[_Row]) -> list[list[_Row]]:
        """Rows in order, each with the copies of it: one message (same app, words, second and,
        where both name one, sender) or one call (same app, sides, start within five seconds)
        that another phone holds too. A blank message is never joined, and neither are two rows
        of one phone: they may be two messages (`_twins` points them out)."""
        rows = list(rows)
        if len({r.device_id for r in rows}) < 2:
            return [[r] for r in rows]
        out: list[list[_Row]] = []
        near: dict[tuple[Any, ...], list[list[_Row]]] = {}
        for r in rows:
            first, others = r.sides
            if r.group:
                k: tuple[Any, ...] = (r.app, r.text)
            else:
                keys = [self.names.account_names.get(x) for x in (first, *others) if x]
                k = (r.app, tuple(str(x.key) for x in keys if x))
            most = 1 if r.group else 5  # seconds between two phones' copies
            open_ = [
                g
                for g in near.get(k, [])
                if r.ts and g[0].ts and (r.ts - g[0].ts).total_seconds() <= most
            ]
            near[k] = open_
            for g in open_ if r.text.strip() or not r.group else ():
                if any(x.device_id == r.device_id for x in g):
                    continue
                if len({self._sender_key(x) for x in (*g, r)} - {None}) <= 1:
                    g.append(r)
                    break
            else:
                open_.append([r])
                out.append(open_[-1])
        return out

    @cached_property
    def _lines(self) -> dict[str, dict[str, str]]:
        """A phone line's digits -> people an expert tied to it -> the spelling they tied. A
        phone writes one number as +1 919..., 1919... and 919...: that is one line, not two
        accounts. An app's account that holds a number is not a line and is not here."""
        out: dict[str, dict[str, str]] = {}
        for acc in self.names.account_names.values():
            num = _line_number(acc.app, acc.identifier)
            for pid in self._people_of_key(acc.key) if num else ():
                out.setdefault(num, {}).setdefault(pid, acc.identifier)
        return out

    def names_of(self, aid: str | None) -> list[str]:
        """Every name the case has for the people an expert tied to an account."""
        people = self.tied(aid)[0] if aid else ()
        known = person_names(self.conn)
        out: list[str] = []
        for x in people:
            full, aliases = known.get(x, ("", []))
            out += [self.names.person(x), full, *aliases, *full.split()[-1:]]
        return [n for n in dict.fromkeys(out) if n]

    def users_of(self, did: str | None) -> list[str]:
        """Every name the case has for the person an expert says uses a phone."""
        known = person_names(self.conn)
        out: list[str] = []
        for d, pid in self.conn.execute(
            "SELECT subject_id, person_id FROM stipulations WHERE kind = 'device_owner'"
            " AND status = 'confirmed' ORDER BY id"
        ):
            if d == did:
                full, aliases = known.get(pid, ("", []))
                out += [self.names.person(pid), full, *aliases, *full.split()[-1:]]
        return [n for n in dict.fromkeys(out) if n]

    def holds_number(self, aid: str, number: str) -> bool:
        """Whether an account is written with this number. A WhatsApp "@lid" is an id, no number."""
        acc = self.names.account_names.get(aid)
        if acc and acc.identifier.endswith("@lid"):
            return False
        return bool(acc and _digits(_CHAT_DOMAIN.sub("", acc.identifier)).endswith(number))

    def own_numbers(self, dids: Iterable[str | None]) -> set[str]:
        """The digits of the phones' own accounts."""
        on = set(dids)
        return {n for d, n in self._own_lines if d in on}

    @cached_property
    def _own_lines(self) -> list[tuple[str | None, str]]:
        return [
            (self._home.get(aid), _digits(acc.identifier))
            for aid, acc in self.names.account_names.items()
            if acc.own and not re.search(r"[a-z]{3}", acc.identifier)
        ]

    @cached_property
    def case_names(self) -> set[str]:
        """The names the case has for its phones and its people, as plain words."""
        logged = device_names.logged_names(self.conn)
        phones = [n for d, *_ in self._devices for n in (self.names.phone(d), *logged.get(d, []))]
        people = [n for full, also in person_names(self.conn).values() for n in (full, *also)]
        said = [n for names in self._called.values() for n in names]
        words = (" ".join(re.findall(r"[^\W_]+", _fold(n))) for n in (*phones, *people, *said) if n)
        return {w.removeprefix("the ") for w in words}

    # ------------------------------------------------------------------ what the case calls a side

    @cached_property
    def _phone_called(self) -> dict[str, set[str]]:
        """What the case calls each phone and the person an expert says uses it."""
        logged, out = device_names.logged_names(self.conn), {}
        for did, *_rest in self._devices:
            phone = self.names.phone(did)
            out[did] = _called(
                {phone, re.sub(r"(?<=[a-z])(?=\d)", " ", phone), *logged.get(did, [])}
            )
            for pid, dids in self.names.users.items():
                out[did] |= self._person_called(pid) if did in dids else set()
        return out

    @cached_property
    def phones(self) -> set[str]:
        """The names of the phones alone."""
        logged = device_names.logged_names(self.conn)
        called = {self.names.phone(d) for d, *_ in self._devices}
        return _called(
            called
            | {re.sub(r"(?<=[a-z])(?=\d)", " ", n) for n in called}  # "item3" is also "Item 3"
            | {n for x in logged.values() for n in x}
        )

    def _person_called(self, pid: str) -> set[str]:
        full, aliases = person_names(self.conn).get(pid, ("", []))
        return _called({full, *aliases, *full.split()[-1:]})

    def aliases_of(self, name: str) -> list[str]:
        """The other names that an expert entered for whoever a name is of, and of nobody else."""
        said = set(_fold(name).split())
        return [
            x
            for full, aliases in person_names(self.conn).values()
            if any(said <= set(_fold(n).split()) for n in (full, *aliases))
            for x in aliases
        ]

    @cached_property
    def also_called(self) -> frozenset[str]:
        """Every other name an expert recorded for a person, without its "the": "defendant"."""
        also = (x for _, xs in person_names(self.conn).values() for x in xs)
        return frozenset(_fold(x).removeprefix("the ") for x in also)

    @cached_property
    def first_names(self) -> frozenset[str]:
        """The first name of everybody the case names in full."""
        full = (name.split() for name, _ in person_names(self.conn).values())
        return frozenset(_fold(n[0]) for n in full if len(n) > 1 and len(n[0]) > 2)

    @cached_property
    def known(self) -> set[str]:
        """Every name the case gives a person, a phone or a number."""
        people = [self._person_called(x) for x in person_names(self.conn)]
        named = [_called(set(x)) for x in self._called.values()]
        return set().union(*self._phone_called.values(), *people, *named)

    def _account_called(self, aid: str) -> set[str]:
        acc, people = self.names.account_names[aid], self.tied(aid)[0]
        out = {_ident_key(_CHAT_DOMAIN.sub("", acc.identifier))}
        for x in people:
            out |= self._person_called(x)
        for did in (d for x in people for d in self.names.users.get(x, ())):
            out |= self._phone_called[did]
        for ident, names in self._called.items():
            if account_names.holds(ident, acc.identifier, acc.app):
                out |= _called(set(names))
        return out

    def called(self, aid: str) -> set[str]:
        """Every name and number the case has for an account."""
        if aid not in self._names_of:
            self._names_of[aid] = self._account_called(aid)
        return self._names_of[aid]

    @cached_property
    def _names_of(self) -> dict[str, set[str]]:
        return {}

    def shown_as(self, aid: str) -> set[str]:
        """What a phone or an app shows for an account: its saved names and its display name. They
        say which account a claim means, and never who used it."""
        acc = self.names.account_names.get(aid)
        saved = self._saved.get(_ident_key(acc.identifier), []) if acc else []
        return _called({n for _, n in saved} | {self._shown.get(aid) or ""}) - {""}

    @cached_property
    def _any_name(self) -> re.Pattern[str]:
        """Every name the case, a phone or an app has for anybody, the longest first."""
        saved = {n for rows in self._saved.values() for _, n in rows}
        names = self.known | _called(saved | {n for n in self._shown.values() if n})
        one = sorted((n for n in names if len(n) > 1), key=len, reverse=True)
        rx = "|".join(re.escape(n).replace(r"\ ", r"\s+") for n in one) or r"(?!)"
        return re.compile(rf"(?<![\w.@-])(?:{rx})(?![\w-]|\.\w)", re.I)

    def named_in(self, text: str) -> list[tuple[int, int, str]]:
        """Where a text names somebody: the place of each name or number, and the name as
        `called` and `shown_as` write it. A count asks it of the same few words for each record."""
        if text not in self._named_at:
            if len(self._named_at) > 256:
                self._named_at.clear()
            self._named_at[text] = self._find_names(text)
        return self._named_at[text]

    @cached_property
    def _named_at(self) -> dict[str, list[tuple[int, int, str]]]:
        return {}

    def _find_names(self, text: str) -> list[tuple[int, int, str]]:
        plain = text.replace("’", "'").replace("‘", "'")
        out = []
        for m in _A_NUMBER.finditer(plain):
            if len(d := _digits(m[0])) >= 10:
                out.append((m.start(), m.end(), d[-10:]))
        for m in self._any_name.finditer(plain):
            if not any(a < m.end() and m.start() < b for a, b, _ in out):
                out.append((m.start(), m.end(), _fold(m[0]).removeprefix("the ")))
        return sorted(out)

    def without_names(self, text: str) -> str:
        """The text with every name blanked, each other character in its place: the "TWO" of a
        name counts nothing."""
        for a, b, n in self.named_in(text):
            if n in self.known or not text[a].islower():
                text = text[:a] + " " * (b - a) + text[b:]
        return text

    def kind_of(self, r: _Row) -> str:
        """What the source says a message went by or a call was; "" when it says nothing."""
        return _fold(self._kinds.get(r.id) or "")

    @cached_property
    def _services(self) -> set[str]:
        """The messages whose source itself says which service each went by; of any other the store
        only says that it is one of the phone's own, under the name "SMS"."""
        if "message_services" not in _tables(self.conn):
            return set()
        return {i for (i,) in self.conn.execute("SELECT message_id FROM message_services")}

    def service_of(self, r: _Row) -> str:
        """What the source says a message of the phone's own went by; "" when it does not say."""
        return self.kind_of(r) if r.id in self._services or _fold(r.app) != "sms" else ""

    def different(self, rows: Iterable[_Row]) -> tuple[list[list[_Row]], int, int]:
        """The different events among some records, each with its copies; how many of them may be a
        second entry of another; and how many are an app's own note of a call."""
        groups = self._joined(_in_order(list(rows)))
        notes = sum(1 for g in groups if g[0].group and _CALL_NOTICE.search(g[0].text))
        return groups, len(self._twins(groups)), notes

    def second_entries(self, rows: Iterable[_Row]) -> set[str]:
        """The records among some that may be a second entry of another of them."""
        return set(self._twins(self._joined(_in_order(list(rows)))))

    def chat_account(self, r: _Row) -> str | None:
        """The account a sent message went to, where the row names no recipient and the source keeps
        its chat under the id of that account. Never a sender. Only where the source is one whose
        importer reads the direction from the row itself, the app keeps a chat of two so
        (`_PEER_KEYED`), and the id is one person's: a WhatsApp user id, or elsewhere an id that is
        also stored as a side of another message of that chat. Never a group, a channel, a bot, a
        chat with oneself, or a chat where a third account stands."""
        app, key = namespace(r.app), r.group.partition(":chat:")[2]
        if r.direction != "outgoing" or r.sides[1] or not key or r.source_id not in self._read_ways:
            return None
        if app not in _PEER_KEYED or _GROUP_ID.search(key):
            return None
        aid = self._chat_accounts.get((r.source_id, app, key))
        if aid is None or self._own(aid, r.device_id):
            return None
        sides = self._chat_sides(r.group)
        if not _WHATSAPP_USER.fullmatch(key) if app == "whatsapp" else aid not in sides:
            return None
        shown = (self._titles.get(r.group) or "", self._shown.get(aid) or "", key.split("@")[0])
        if any(_NOT_A_PERSON.search(x) for x in shown) or self.a_notice(aid):
            return None
        return aid if {x for x in sides if not self._own(x, r.device_id)} <= {aid} else None

    @cached_property
    def _read_ways(self) -> set[str]:
        """The sources whose importer takes a message's direction from the row, and never works it
        out from who the owner is."""
        return {i for (i,) in self.conn.execute("SELECT id FROM sources WHERE kind = 'leapp'")}

    def kept_under(self, record_ids: Iterable[str]) -> list[tuple[str, str]]:
        """The messages among these that name no recipient, each with the account their chat is
        stored under."""
        rows = [r for i in record_ids if (r := self.row(i)) and r.group]
        return [(r.id, self._side(a, r.device_id)) for r in rows if (a := self.chat_account(r))]

    @cached_property
    def _chat_accounts(self) -> dict[tuple[str, str, str], str]:
        rows = self.conn.execute("SELECT id, source_id, app, identifier FROM accounts")
        return {(s, namespace(app), ident): aid for aid, s, app, ident in rows}

    @cached_property
    def apps(self) -> set[str]:
        """The apps whose messages or calls these files hold."""
        return {r.app for r in (*self._messages, *self._calls)}

    def gaps(self, search: str, filters: Mapping[str, Any]) -> tuple[str, ...]:
        """Why a search over messages or calls would not have found every record of its kind;
        empty when it would."""
        return self._absence_gaps(search, filters)

    def joined(self, rows: Iterable[_Row]) -> list[list[_Row]]:
        """Rows in order, each with the copies of it that other phones hold."""
        return self._joined(rows)

    def names_for(self, who: str) -> set[str]:
        """Every name and number the case has for the accounts a filter's value may mean."""
        before = self._asides
        self._asides = []
        hits = self._matches_who(who)
        self._asides = before
        return set().union(*(self._account_called(x) for x in hits))

    def phones_of(self, said: str) -> list[str]:
        """The phones some words speak of: those they name, else those of the people they name,
        else every phone."""
        plain = _fold(said)

        def named(names: Iterable[str]) -> bool:
            return any(
                re.search(rf"(?<![\w.@-]){re.escape(_fold(n))}(?![\w-]|\.\w)", plain) for n in names
            )

        called = self._phone_called
        return (
            [d for d, names in called.items() if named(names & self.phones)]
            or [d for d, names in called.items() if named(names)]
            or list(called)
        )

    def who(self, r: _Row) -> tuple[set[str], set[str]]:
        """Every name and number the case has for who sent a record, and for who got it: empty
        when the record does not say. A phone's name stands for its user, and the other way."""
        first, others = r.sides
        far = set(others) | (self._chat_sides(r.group) - {first} if r.group else set())
        sent = self._account_called(first) if first else set()
        got = set().union(*(self._account_called(x) for x in far))
        own = self._phone_called.get(r.device_id or "", set())
        if r.direction == "outgoing":
            sent = sent | own
        elif r.direction in ("incoming", "missed"):
            got = got | own
        return sent, got

    def printed(self, aid: str, did: str | None) -> tuple[str, ...]:
        """How the files write an account: its id, the name it shows, and the names a phone saves
        it under."""
        acc = self.names.account_names[aid]
        key, shown = _ident_key(acc.identifier), self._shown.get(aid)
        saved = (n for d, n in self._saved.get(key, []) if d == did)
        return (acc.identifier, *([shown] if shown else []), *saved, *self._handles.get(key, ()))

    @cached_property
    def _handles(self) -> dict[str, set[str]]:
        """An account's id -> the usernames that stand beside it in one saved contact."""
        entries: dict[str, set[str]] = {}
        for cid, ident in self.conn.execute("SELECT id, identifier FROM contacts"):
            entries.setdefault(cid.partition("#")[0], set()).add(ident)
        out: dict[str, set[str]] = {}
        for idents in entries.values():
            names = {x for x in idents if re.search(r"[^\W\d_]", x)}
            for x in idents if names else ():
                out.setdefault(_ident_key(x), set()).update(names)
        return out

    @cached_property
    def printed_names(self) -> set[str]:
        """Every name the files or the case print for somebody, its letters and digits alone."""
        saved = (n for rows in self._saved.values() for _, n in rows)
        names = (*self._shown.values(), *saved, *self.known)
        return {"".join(re.findall(r"[^\W_]+", _fold(n))) for n in names if n} - {""}

    @cached_property
    def printed_ids(self) -> set[str]:
        """Every account's own id in the files, its letters and digits alone."""
        ids = (acc.identifier.partition("@")[0] for acc in self.names.account_names.values())
        return {"".join(re.findall(r"[^\W_]+", _fold(i))) for i in ids} - {""}

    def chat(self, r: _Row) -> list[_Row]:
        """The messages of the chat that a message stands in, in the order of their times."""
        return [self._messages[n] for n in self._chats.get(r.group, ())]

    @cached_property
    def _chats(self) -> dict[str, list[int]]:
        out: dict[str, list[int]] = {}
        for n, r in enumerate(self._messages):
            out.setdefault(r.group, []).append(n)
        return out

    def title(self, r: _Row) -> str:
        """What the phone calls the chat a message stands in."""
        return self._titles.get(r.group) or ""

    def is_own(self, aid: str, did: str | None) -> bool:
        """Whether an account is the phone's own."""
        return self._own(aid, did)

    def is_group(self, r: _Row) -> bool:
        """Whether a message's chat holds more than one side beside the phone's own. A number
        written in two ways is one side, and so are two accounts tied to one person; the app's
        own notices are none."""
        if not r.group:
            return False
        if _GROUP_ID.search(r.group.partition(":chat:")[2]):
            return True
        own, others = False, set()
        for aid in self._chat_sides(r.group):
            who = self.tied(aid)[0]
            if self._own(aid, r.device_id) or any(
                r.device_id in self.names.users.get(x, ()) for x in who
            ):
                own = True
            elif not self.a_notice(aid):
                ident = self.names.account_names[aid].identifier
                line = re.sub(r"\D", "", ident)[-10:] if _NUMBER_ONLY.fullmatch(ident) else ident
                others.add(who or line)
        return len(others) > (1 if own or r.direction != "unknown" else 2)

    def a_notice(self, aid: str) -> bool:
        """Whether an account is not anybody's but the app's own, which writes its notices."""
        said = _CHAT_DOMAIN.sub("", self.names.account_names[aid].identifier).strip().casefold()
        return bool(_NOTICE.fullmatch(said))

    @cached_property
    def _forwarded(self) -> dict[str, str]:
        has = {r[1] for r in self.conn.execute("PRAGMA table_info(messages)")}
        if "forwarded" not in has:  # a case made before the column
            return {}
        rows = self.conn.execute("SELECT id, forwarded_from_raw FROM messages WHERE forwarded = 1")
        return {i: raw or "" for i, raw in rows}

    def forwarded(self, record_id: str) -> bool:
        """Whether the source marks a message as forwarded: its words are then another's."""
        return record_id in self._forwarded

    def same_event(self, a: _Row, b: _Row) -> bool:
        """Whether two rows may be one message or call: the same row, another phone's copy of it,
        or a second entry of it on one phone."""
        if a.id == b.id:
            return True
        if a.ts is None or b.ts is None or bool(a.group) != bool(b.group):
            return False
        x, y = (a, b) if a.ts <= b.ts else (b, a)
        if x.device_id == y.device_id:
            return _same(x, y, self._keys)
        near = (y.ts - x.ts).total_seconds() <= 5  # type: ignore[operator]
        return near and x.app == y.app and x.text == y.text

    def by_text(self, r: _Row) -> bool:
        """Whether a message is one of the phone's own (SMS, MMS, iMessage, RCS), not an app's."""
        return namespace(r.app) in _LINE_APPS or _fold(r.app) in _TEXT_KINDS

    def in_group(self, r: _Row) -> bool:
        """Whether a message may stand in a group chat: it does not when it names its two sides
        and nobody else wrote or got a message there."""
        return self._is_group(r) or not r.sides[0] or not r.sides[1]

    def members_of(self, r: _Row) -> set[str]:
        """The accounts seen on either side of a message's chat."""
        return self._chat_sides(r.group)

    def contacts_on(self, did: str | None) -> list[str]:
        """The ids of the contacts a phone saves."""
        rows = self.conn.execute("SELECT id FROM contacts WHERE device_id = ?", (did,))
        return [i for (i,) in rows]

    def files_of(self, r: _Row) -> list[str]:
        return self._names_in(r)

    def held_by(self, record_id: str) -> set[str]:
        """What the case calls the phone whose file holds a record, a contact included."""
        r = self.row(record_id)
        did = r.device_id if r else None
        if not r:
            row = self.conn.execute(
                "SELECT device_id FROM contacts WHERE id = ?", (record_id,)
            ).fetchone()
            did = row[0] if row else None
        return self._phone_called.get(did or "", set())

    def between_same(self, r: _Row) -> list[_Row]:
        """The records of the same kind and phone between the same two sides as this one."""
        keys = frozenset(self._keys(r))
        at = r.device_id, bool(r.group), keys
        if at not in self._between:
            rows = self._messages if r.group else self._calls
            self._between[at] = [
                o for o in rows if o.device_id == r.device_id and keys and self._keys(o) & keys
            ]
        return self._between[at]

    def between_all(self, rows: Iterable[_Row]) -> Iterable[_Row]:
        """The records between the same two sides as any of these, looked up once for each pair."""
        pairs = {(r.device_id, bool(r.group), frozenset(self._keys(r))): r for r in rows}
        return (o for r in pairs.values() for o in self.between_same(r))

    def during(
        self, messages: bool, first: date | None, last: date | None, filters: Mapping[str, Any]
    ) -> list[_Row]:
        """Every message, or every call, that may stand in some days, and within the times that
        filters named 'after' and 'before' give; a zone moves a day by less than two."""
        rows = self._messages if messages else self._calls
        times = (self._message_places if messages else self._call_places)[0]
        day = timedelta(days=2)
        a = bisect_left(times, _midnight(first) - day) if first else 0
        b = bisect_left(times, _midnight(last) + day) if last else len(rows)
        if when := {k: filters[k] for k in ("after", "before") if filters.get(k)}:
            here = {r.id for r in rows[a:b]} if first or last else None
            return [r for r in self._filter(rows, when) if here is None or r.id in here]
        return rows[a:b]

    @cached_property
    def _between(self) -> dict[tuple[str | None, bool, frozenset[Any]], list[_Row]]:
        return {}

    def tied(self, aid: str) -> tuple[tuple[str, ...], str | None]:
        """The people an expert tied to an account, and the spelling of the number they tied when
        it is another one than this account's."""
        acc = self.names.account_names.get(aid)
        if acc is None:
            return (), None
        if own := self._people_of_key(acc.key):
            return own, None
        line = self._lines.get(_line_number(acc.app, acc.identifier), {})
        return tuple(sorted(line)), next(iter(line.values()), None)

    def untied(self, r: _Row) -> int:
        """How many of a row's sides no expert tied to anyone: the copy with fewest prints."""
        first, others = r.sides
        return sum(1 for x in (first, *others) if x is None or not self.tied(x)[0])

    def _sender_key(self, r: _Row) -> str | None:
        acc = self.names.account_names.get(r.sides[0]) if r.sides[0] else None
        return str(acc.key) if acc else None

    # ------------------------------------------------------------------ printing

    def _phone(self, did: str | None) -> str:
        return self.names.phone(did) if did else "no phone"

    def _local(self, ts: datetime | None, did: str | None, raw: str | None = None) -> str:
        return format_local(ts, self._zones.get(did) if did else None, raw)

    def _side(self, aid: str | None, did: str | None) -> str:
        k = aid, did
        if k not in self._sides:
            self._sides[k] = self._name_side(aid, did)
        return self._sides[k]

    def _name_side(self, aid: str | None, did: str | None) -> str:
        if aid is None:
            return "(not in the record)"
        out = self.names.sender(aid)
        people, spelled = self.tied(aid)
        if people and spelled:
            who = ", ".join(self.names.person(x) for x in people)
            out += f" [{who}: an expert tied the same number, written {spelled}]"
        acc = self.names.account_names.get(aid)
        rows = self._saved.get(_ident_key(acc.identifier), []) if acc else []
        saved = list(dict.fromkeys(n for d, n in rows if d == did))
        shown = self._shown.get(aid)
        if saved:
            return f"{out} (saved on {self._phone(did)} as {', '.join(saved[:3])})"
        return out + (f" (shown as {shown})" if shown and shown not in out else "")

    def _owner_side(self, aid: str | None, did: str | None) -> str:
        """The phone's own side of a record, with whose phone it is."""
        out = self._side(aid, did)
        if did is None or "(the user of " in out or (aid and not self._own(aid, did)):
            return out
        return f"{out} [the phone's own side: {self._user_of(did)}]"

    def _user_of(self, did: str) -> str:
        """Who an expert says uses a phone, as the case writes it."""
        return self._users.get(did) or self._phone(did)

    @cached_property
    def _users(self) -> dict[str, str]:
        rows = self.conn.execute(
            "SELECT subject_id, person_id FROM stipulations WHERE kind = 'device_owner'"
            " AND status = 'confirmed' ORDER BY id"
        )
        return {d: self.names.person(p) for d, p in rows}

    @cached_property
    def _shown(self) -> dict[str, str | None]:
        return dict(self.conn.execute("SELECT id, display_name FROM accounts"))

    def _line(self, r: _Row, whole: bool = False) -> str:
        first, others = r.sides
        head = f"{r.id} | {self._phone(r.device_id)} | {self._day(r)}"
        said = self._kinds.get(r.id)
        what = "messages" if r.group else "calls"
        kind = _app(r.app, what)
        if said:
            kind += f" ({said})" if _fold(said) != _fold(r.app) else ""
        elif not r.group:
            kind += " (voice, video or voicemail not said)"
        elif _fold(r.app) in ("native messages", "messages"):
            kind += " (iMessage, SMS or MMS not said)"
        mark = " | the source marks this record as removed" if r.id in self._removed else ""
        if r.id in self._forwarded:
            by = self._forwarded[r.id]
            mark += " | the source marks this message as forwarded" + (f" from {by}" if by else "")
        if not r.group:
            length = "length not in the record" if r.duration_s is None else f"{r.duration_s} s"
            near = self._owner_side if r.direction in ("incoming", "missed") else self._side
            far = self._owner_side if r.direction == "outgoing" else self._side
            to = ", ".join(near(x, r.device_id) for x in others or (None,))
            return (
                f"{head} | {kind} | {r.direction} call | from"
                f" {far(first, r.device_id)} to {to}"
                f" | {length}{mark}"
            )
        sent = r.direction == "outgoing"
        to = [self._side(x, r.device_id) for x in others]
        if r.direction == "incoming" and len(others) < 2 and not self._is_group(r):
            to = [self._owner_side(others[0] if others else None, r.device_id)]
        sender = (self._owner_side if sent else self._side)(first, r.device_id)
        shown = ", ".join(to) if len(to) < 3 else f"{len(to)} members of the chat"
        if peer := self.chat_account(r):  # the record's own chat id is the other side's account
            shown = f"(not in the record; its chat is kept under {self._side(peer, r.device_id)})"
        title = " ".join((self._titles.get(r.group) or "").split())
        title = title if len(title) <= 80 else title[:80] + "..."
        body = r.text if whole or len(r.text) <= MAX_BODY else r.text[:MAX_BODY] + " [cut here]"
        files = self._files.get(r.id)
        return (
            f"{head} | {kind} | {r.direction} message"
            + (f' in chat "{title}"' if title else "")
            + f" | from {sender} to {shown or '(not in the record)'}"
            f" | text: {json.dumps(body, ensure_ascii=False)}"
            + ("" if body.strip() or files else " (no text or file here: what it was is not said)")
            + (f" | files: {', '.join(files)}" if files else "")
            + mark
        )

    def _day(self, r: _Row) -> str:
        """The local time, with its weekday."""
        when = self._local(r.ts, r.device_id, r.ts_raw)
        if r.ts is None:
            return when
        zone = self._zones.get(r.device_id) if r.device_id else None
        return f"{(r.ts.astimezone(zone) if zone else r.ts):%a} {when}"

    # ------------------------------------------------------------------ what a search can carry

    def _twins(self, groups: list[list[_Row]]) -> dict[str, str]:
        """Records that may be a second entry of the one before them on the same phone: a call an
        app and the phone's log each keep (one stamped at its start, one at its end), or one text
        that two apps hold. Never joined, only pointed out."""
        out: dict[str, str] = {}
        near: list[_Row] = []
        for r, *_ in groups:
            if r.ts is None:
                continue
            near = [x for x in near if (r.ts - x.ts).total_seconds() <= 1200]  # type: ignore[operator]
            for x in reversed(near):
                if x.device_id == r.device_id and x.id not in out and _same(x, r, self._keys):
                    out[r.id] = x.id
                    break
            near.append(r)
        return out

    def _keys(self, r: _Row) -> set[str]:
        first, others = r.sides
        accs = (self.names.account_names.get(x) for x in (first, *others) if x)
        return {  # WhatsApp writes one number as 1919...@s.whatsapp.net and as (919) ...
            _ident_key(_CHAT_DOMAIN.sub("", acc.identifier))
            for acc in accs
            if acc and not (acc.own and acc.identifier)
        }

    def _absence_gaps(self, what: str, a: Mapping[str, Any]) -> tuple[str, ...]:
        """Why an empty search cannot show that these files would hold such a record. The same
        bar as the absence check (core/audit/checks/absence.py): a full extraction, with records
        of the same kind on both sides of the period."""
        gaps: list[str] = []
        if not a.get("after") or not a.get("before"):
            gaps.append("no period with both a start and an end was searched")
        if not a.get("app"):
            gaps.append(f"no app was named, and an app these files do not hold could hold {what}")
        rows = self._messages if what == "messages" else self._calls
        scope = {k: v for k, v in a.items() if k in ("phone", "app") and v}
        asides = self._asides
        kind = what, _fold(scope.get("phone", "")), _fold(scope.get("app", ""))
        if kind not in self._held:
            per: dict[str | None, list[_Row]] = {}
            for r in self._filter(rows, scope):
                per.setdefault(r.device_id, []).append(r)
            self._held[kind] = {
                d: _Held(sorted({r.app for r in rs}), [r.ts for r in rs if r.ts], rs[-1].ts is None)
                for d, rs in per.items()  # in the order of their times, those with none last
            }
        did = self._device(a.get("phone"))
        for d, *_rest, sid in self._devices:
            if did and d != did:
                continue
            here = self._held[kind].get(d)
            name = self._phone(d)
            if not self._fidelity(sid)[0]:
                gaps.append(f"the file of {name} is not a full extraction")
            full = self._read_in_full(sid)
            loose = [x for x in here.apps if full is not None and x not in full] if here else []
            if loose:
                named = ", ".join(_app(x, what) for x in loose[:4])
                gaps.append(f"on {name} these were not read in full: {named}")
            if not here:
                gaps.append(f"{name} has no {what} of that kind in these files at all")
                continue
            zone = self._zones.get(d)
            if here.no_time:
                gaps.append(f"{name} holds {what} of that kind with no usable time")
            ts = here.times
            if a.get("after") and not (ts and ts[0] < self._when(a["after"], zone, False)):
                gaps.append(f"{name} holds no {what} of that kind from before the period")
            if a.get("before") and not (ts and ts[-1] >= self._when(a["before"], zone, True)):
                gaps.append(f"{name} holds no {what} of that kind from after the period")
        window = {k: v for k, v in a.items() if k in ("phone", "app", "after", "before") and v}
        if a.get("kind"):
            mute = [r for r in self._filter(rows, window) if r.id not in self._kinds]
            if mute:
                gaps.append(
                    f"{len(mute)} {what} in the period do not say which kind they are (such as"
                    f" {mute[0].id})"
                )
        if any(a.get(k) for k in ("with", "from", "to")):
            blank = self._filter(self._nameless[what], window)
            if blank:
                gaps.append(
                    f"{len(blank)} {what} in the period do not name the other side (such as"
                    f" {blank[0].id})"
                )
        if what == "calls":
            wide = {k: v for k, v in window.items() if k != "app"}
            wide |= {k: a[k] for k in ("with",) if a.get(k)}
            told = [r for r in self._filter(self._messages, wide) if _CALL_NOTICE.search(r.text)]
            if told:
                gaps.append(
                    f"{len(told)} chat entries in the period are an app's own note of a call (such"
                    f" as {told[0].id}: {json.dumps(told[0].text[:60], ensure_ascii=False)})"
                )
        self._asides = asides
        return tuple(gaps)

    def _print(self, what: str, rows: list[_Row], a: Mapping[str, Any]) -> Found:
        asked = ", ".join(f"{k} {v!r}" for k, v in a.items() if v and k not in ("page", "newest"))
        groups = self._joined(rows)
        per = Counter(self._phone(r.device_id) for r in rows)
        note = ""
        if len(rows) != len(groups):
            note = f"{len(rows)} records, copies of one {what[:-1]} on one line; "
        if len(per) > 1:
            note += "records on " + ", ".join(f"{p}: {n}" for p, n in sorted(per.items()))
        note = note.rstrip("; ")
        head = f"{what[:1].upper()}{what[1:]} with {asked or 'no filter'}"
        if a.get("newest"):
            groups = groups[::-1]
        twins = self._twins(groups[::-1] if a.get("newest") else groups)
        if twins:
            self._asides.append(
                f"{len(twins)} of these may be a second entry of another one on the same phone, so"
                f" there may be only {len(groups) - len(twins)} different {what}"
            )
        least = len(groups) - len(twins)
        if what == "messages":
            notes = sum(1 for g in groups if _CALL_NOTICE.search(g[0].text))
            least -= notes
            if notes:
                self._asides.append(
                    f"{notes} of these are an app's own note of a call, not a person's words,"
                    f" which leaves {len(groups) - notes}"
                )
        elif not a.get("kind"):
            mails = sum(1 for g in groups if self._kinds.get(g[0].id) == "voicemail")
            if mails and mails < len(groups):
                self._asides.append(f"{mails} of these entries are voicemails")
        self._asides += self._left_out(what, a, groups) + self._maybe_another(rows)
        self._asides += self._no_time(what, a) if groups else []

        def line(g: list[_Row]) -> str:
            g.sort(key=self.untied)
            twin = f" | may be a second entry of {twins[g[0].id]}" if g[0].id in twins else ""
            also = f" | copy: {', '.join(f'{x.id} ({self._phone(x.device_id)})' for x in g[1:4])}"
            return self._line(g[0]) + (also if len(g) > 1 else "") + twin

        unnamed = self._unnamed(what, a)
        if unnamed:
            mails = sum(1 for r in unnamed if self._kinds.get(r.id) == "voicemail")
            self._asides.append(
                f"{len(unnamed)} other {what} of the same phone, app and days"
                + (f" ({mails} of them voicemails)" if mails else "")
                + f" do not name the other side (such as {unnamed[0].id}), so whether they fit this"
                " search is not known"
            )
        gaps = () if groups else self._absence_gaps(what, a)
        if groups and a.get("after") and a.get("before") and not self._absence_gaps(what, a):
            self._asides.append(
                f"these files hold every such record of the period, so a first, a last or an only"
                f" one of these {what} can rest on this search"
            )
        out = self._list(head, _Lines(groups, line), a, note, [r.id for r in rows], gaps)
        return replace(out, least=max(0, least), unnamed=len(unnamed))

    def _unnamed(self, what: str, a: Mapping[str, Any]) -> list[_Row]:
        """The records a search for a person or a number would miss because they name no other
        side: voicemails and withheld numbers. A chat's title or other messages do name it."""
        if not any(a.get(k) for k in ("with", "from", "to")):
            return []
        asides = self._asides
        keep = {k: v for k, v in a.items() if v and k in FILTERS[what]}
        for k in ("with", "from", "to", "newest", "page", "text", "files", "chat"):
            keep.pop(k, None)
        out = self._filter(self._nameless[what], keep)
        self._asides = asides
        return out

    @cached_property
    def _nameless(self) -> dict[str, list[_Row]]:
        """The messages and the calls that do not say who the other side is."""
        tables = {"messages": self._messages, "calls": self._calls}
        return {k: [r for r in rows if not self._names_other(r)] for k, rows in tables.items()}

    def _names_other(self, r: _Row) -> bool:
        """Whether a record, or for a message its chat, says who the other side is."""
        k = r.sides, r.group, r.direction == "outgoing"
        if k not in self._named:
            self._named[k] = self._find_other(r)
        return self._named[k]

    def _find_other(self, r: _Row) -> bool:
        if self._keys(r) or (r.group and r.direction == "outgoing"):
            return True
        if not r.group:
            return False
        if (self._titles.get(r.group) or "").strip():
            return True
        sides = (self.names.account_names.get(x) for x in self._chat_sides(r.group))
        return any(acc and acc.identifier and not acc.own for acc in sides)

    @cached_property
    def undated(self) -> list[Any]:
        """The messages and the calls with no usable time."""
        return [r for r in (*self._messages, *self._calls) if r.ts is None]

    def _no_time(self, what: str, a: Mapping[str, Any]) -> list[str]:
        """What a search over a period leaves out because it has no usable time."""
        if not (a.get("after") or a.get("before")) or not self.undated:
            return []
        asides = self._asides
        keep = {k: v for k, v in a.items() if v and k in FILTERS[what]}
        for k in ("after", "before", "newest", "page"):
            keep.pop(k, None)
        rows = [r for r in self.undated if bool(r.group) == (what == "messages")]
        rows = self._filter(rows, keep)
        for k in ("with", "from", "to"):
            keep.pop(k, None)
        blank = [r for r in self._nameless[what] if r.ts is None]
        rows = [*rows, *(r for r in self._filter(blank, keep) if r not in rows)]
        self._asides = asides
        if not rows:
            return []
        n = f"1 of the {what} has" if len(rows) == 1 else f"{len(rows)} of the {what} have"
        return [
            f"{n} no usable time (such as {rows[0].id}) and may belong to this period, so a count,"
            f" a first, a last, a longest or an only one of these {what} is open"
        ]

    def _left_out(self, what: str, a: Mapping[str, Any], groups: list[list[_Row]]) -> list[str]:
        """What a reader of these results could miss: calls no one took that the direction filter
        leaves out, entries of the same search under another app, and a "missed" that stands for
        more than one word of the source."""
        out: list[str] = []
        asides = self._asides
        rows = self._messages if what == "messages" else self._calls
        base = {k: v for k, v in a.items() if v and k in FILTERS[what]}
        if what == "calls" and _WAYS.get(_fold(a.get("direction") or ""), a.get("direction")) == (
            "incoming"
        ):
            n = len(self._filter(rows, {**base, "direction": "missed"}))
            if n:
                out.append(f"{n} missed calls fit the rest of this search and are not in it")
        if a.get("app") and any(a.get(k) for k in ("with", "from", "to")):
            wide = {k: v for k, v in base.items() if k not in ("app", "min_seconds", "max_seconds")}
            own = {r.id for r in self._filter(rows, base)}
            per = Counter(_app(r.app, what) for r in self._filter(rows, wide) if r.id not in own)
            if per:
                named = ", ".join(f"{x}: {n}" for x, n in per.most_common(5))
                out.append(f"with the same people and days, other apps hold more {what} ({named})")
        lumped = sum(1 for g in groups if self.lumps_missed(g[0].id))
        if what == "calls" and lumped:
            out.append(
                f"for {lumped} of these, missed means only that the call was not put through: one"
                " that was declined or cut off counts as missed too, and which it was is not kept"
            )
        self._asides = asides
        return out

    def missed_with_length(self, device_id: str, app: str) -> bool:
        """Whether a phone's log of one app gives a length to calls it marks as missed: then a
        length there may be ringing."""
        return (device_id, app) in self._rings_with_length

    @cached_property
    def _rings_with_length(self) -> set[tuple[str, str]]:
        return {
            (r.device_id, r.app)
            for r in self._calls
            if r.direction == "missed" and r.duration_s and self.kind_of(r) != "voicemail"
        }

    def lumps_missed(self, record_id: str) -> bool:
        """Whether a call stands as missed from a report that has several words for it (Missed,
        Rejected, Not Established), which the import reads as one."""
        r = self.row(record_id)
        return bool(
            r and not r.group and r.direction == "missed" and r.source_id in self._cellebrite
        )

    @cached_property
    def _cellebrite(self) -> set[str]:
        rows = self.conn.execute(
            "SELECT id FROM sources WHERE kind = 'ufdr' OR kind LIKE 'cellebrite%'"
        )
        return {i for (i,) in rows}

    def curated(self, record_id: str) -> bool:
        """Whether a record's file is a report whose maker chose what it holds."""
        for table in ("messages", "calls", "contacts"):
            row = self.conn.execute(
                f"SELECT s.fidelity FROM {table} t JOIN sources s ON s.id = t.source_id"  # noqa: S608
                " WHERE t.id = ?",
                (record_id,),
            ).fetchone()
            if row:
                return row[0] == "curated_report"
        return False

    def _list(
        self,
        head: str,
        lines: list[str] | _Lines,
        a: Mapping[str, Any],
        note: str = "",
        ids: Iterable[str] = (),
        gaps: tuple[str, ...] = (),
    ) -> Found:
        if not str(a.get("page") or 1).isdigit():
            raise SearchError("page is a whole number")
        page = max(1, int(a.get("page") or 1))
        part = lines[(page - 1) * PAGE : page * PAGE]
        asides = [f"Note: {x}." for x in dict.fromkeys(self._asides)]
        if not lines:
            out = [
                f"{head}: 0 found in these files. That does not show it did not happen.",
                *asides,
            ]
            if gaps:
                out.append(
                    f"These files cannot carry a statement that there was none: {'; '.join(gaps)}."
                )
            elif a.get("after") and a.get("before"):
                out.append(
                    "The files are full extractions and hold records of this kind from before and"
                    " after the period, so they can carry a statement that none is in them."
                )
            return Found("\n".join(out), 0, frozenset(), gaps)
        out = [f"{head}: {len(lines)} found" + (f" ({note})" if note else "") + "."]
        if len(lines) > PAGE:
            out[0] += f" Page {page} of {-(-len(lines) // PAGE)}."
        return Found(
            "\n".join((*out, *asides, *part)), len(lines), frozenset(ids), least=len(lines)
        )


def _same(x: _Row, r: _Row, keys: Callable[[_Row], set[str]]) -> bool:
    """Whether two rows of one phone may be two entries of one message or one call."""
    if x.ts is None or r.ts is None or bool(x.group) != bool(r.group):
        return False
    gap = (r.ts - x.ts).total_seconds()
    if r.group:
        way = x.direction == r.direction or "unknown" in (x.direction, r.direction)
        return way and bool(r.text.strip()) and x.text == r.text and gap <= 2
    a, b = keys(x), keys(r)
    if {x.direction, r.direction} == {"incoming", "outgoing"}:
        return False
    long = (x.duration_s or 0, r.duration_s or 0)
    if gap <= (3 if x.app != r.app else 10 if max(long) else 0) and (
        min(long) == 0 or abs(long[0] - long[1]) <= 15
    ):
        return not (a and b) or bool(a & b)
    if not x.duration_s or not r.duration_s or abs(x.duration_s - r.duration_s) > 15:
        return False
    if gap < x.duration_s - 1 and gap <= 15:  # it starts before the other one could have ended
        return not (a and b) or bool(a & b) or x.app != r.app
    other = abs(gap - x.duration_s) <= 5 and abs(x.duration_s - r.duration_s) <= 3
    return other and (x.app == r.app or "unknown" in (x.app, r.app) or bool(a & b))


def _called(names: set[str]) -> set[str]:
    return {x for n in names if (x := _fold(n).removeprefix("the ").strip())}


# Sources whose report names a text's kind as its app.
def _tables(conn: sqlite3.Connection) -> set[str]:
    return {n for (n,) in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}


_TEXT_KINDS = frozenset({"imessage", "sms", "mms", "rcs"})
_WAYS = {"in": "incoming", "received": "incoming", "out": "outgoing", "sent": "outgoing"}


def _midnight(d: date) -> datetime:
    """The start of a day in UTC, kept two days from the ends of what a date can hold."""
    near = min(max(d, date(3, 1, 1)), date(9990, 1, 1))
    return datetime(near.year, near.month, near.day, tzinfo=UTC)


def _app(app: str, what: str) -> str:
    if app != "unknown":
        return app
    return "the phone's own call log" if what == "calls" else "app not named"


def _either(text: str) -> list[str]:
    """ "a|b": the folded choices of a search."""
    out = list(dict.fromkeys(_fold(w) for w in text.split("|") if w.strip()))
    if len(out) > MAX_EITHER:
        raise SearchError(f"{len(out)} choices in one filter; it takes at most {MAX_EITHER}")
    return out


# Apps whose importer keeps a chat of two under the other side's account (core/ingest/leapp.py): a
# WhatsApp or Kik JID, a Telegram or Messenger user id. Every other app's chat id is a row number,
# a title or an id of the chat itself.
_PEER_KEYED = frozenset({"whatsapp", "telegram", "kik", "kik messenger", "facebook messenger"})
_WHATSAPP_USER = re.compile(r"\d+@(?:s\.whatsapp\.net|lid)")
# What a chat's title or an account's name says of one that is no single person's.
_NOT_A_PERSON = re.compile(
    r"^saved messages$|^telegram$|^777000$|bot$|\b(?:bot|channel|group|broadcast|community"
    r"|newsletter|announcements?|service|support|official|news|system)\b",
    re.I,
)
_NUMBER_ONLY = re.compile(r"\+?[\d ().-]{7,20}")
_NOTICE = re.compile(r"(?:\w+ )?system(?: message)?")
_GROUP_ID = re.compile(r"^-\d|@g\.us$|_g@|@groups\.")
# The names importers give a phone's own calls and texts ("unknown" is its call log).
_LINE_APPS = frozenset({"tel", "unknown", "native messages", "messages", "text messages", "phone"})


def _line_number(app: str, ident: str) -> str:
    """The digits of a phone number in the phone's own calls and texts, without a leading 1;
    empty for an app's account and for a short code."""
    num = _digits(ident)
    if (
        namespace(app) not in _LINE_APPS
        or re.search(r"[A-Za-z]", ident)
        or not 10 <= len(num) <= 15
    ):
        return ""
    return num[1:] if len(num) == 11 and num[0] == "1" else num


def _ident_key(ident: str) -> str:
    num = _digits(ident)
    return num[-10:] if len(num) >= 10 and not re.search(r"[A-Za-z]{3}", ident) else _fold(ident)


def _in_order(rows: list[_Row]) -> list[_Row]:
    """The rows by `_order`, which is slow, so it is asked only about rows of one same time."""
    out: list[_Row] = []
    rows = sorted(rows, key=lambda r: (r.ts is None, r.ts or _NO_TIME))
    for _, same in groupby(rows, key=lambda r: r.ts):
        here = list(same)
        out += sorted(here, key=_order) if len(here) > 1 else here
    return out


_NO_TIME = datetime(1, 1, 1, tzinfo=UTC)


def _time(value: str | None) -> datetime | None:
    """A stored time; none for one at the calendar's edge ("0001-01-01", an empty field in some
    files), which no phone's time zone can hold. The line then prints what the source wrote."""
    t = parse_utc(value)
    return t if t and 1 < t.year < 9999 else None


def _order(r: _Row) -> tuple[Any, ...]:
    return (r.ts is None, r.ts.isoformat() if r.ts else "", str(_natural(r.locator)), r.id)
