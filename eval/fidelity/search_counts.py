"""The searches of the claim search: how a page words each, and how many records the case holds
for it, counted again from the stored rows.

Part of the citation tracer; imports nothing from core/ or ui/ on purpose. A search is counted
again where its filters say plainly what they keep: words, a phone, an app, a direction, days, the
kind of a record, a length, a chat's title, and somebody by a name, handle or number. The lists of
people and of a chat's members, and a name an examiner gave an account, are not worked out again:
such a number is held to the log only, and the result of a trace says how many were.
"""

from __future__ import annotations

import json
import re
import unicodedata
from collections import defaultdict
from collections.abc import Callable, Mapping
from datetime import datetime, timedelta
from functools import cached_property
from zoneinfo import ZoneInfo

from eval.fidelity.case_facts import Fact, Facts
from eval.fidelity.case_people import People

# each search's filters, in the order a page names them
FILTERS = {
    "messages": "text with from to app phone direction chat kind after before files newest page",
    "calls": "with from to app phone direction kind after before min_seconds max_seconds newest"
    " page",
    "people": "with app phone after before page",
    "contacts": "text phone page",
    "members": "chat page",
}
PAGE = 40
_WAYS = {"in": "incoming", "received": "incoming", "out": "outgoing", "sent": "outgoing"}
_TEXTS = ("imessage", "sms", "mms", "rcs")
_LINES = {
    "tel", "unknown", "native messages", "messages", "text messages", "phone",
    "sms", "mms", "call", "calls", "imessage", "rcs",
}  # fmt: skip
_DAY = re.compile(r"(\d{4}-\d\d-\d\d)(?:[T ](\d\d:\d\d)(:\d\d)?)?")


def in_words(asked: Mapping[str, object]) -> str:
    """A search as a page says it: "messages: with ORLOV, after 2026-03-05: 12 found"."""
    sought = {
        k: str(v)
        for k, v in dict(asked.get("filters") or {}).items()  # type: ignore[call-overload]
        if str(v)
    }
    kind = str(asked.get("search"))
    if kind == "around":
        return f"the messages around {sought.get('record', '')}"
    if kind not in FILTERS:
        return "a search that code did not run"
    page, order = sought.pop("page", "1"), FILTERS[kind].split()
    known = [k for k in order if k in sought]
    said = []
    for k in [*known, *(k for k in sought if k not in order)]:
        v = sought[k]
        if k == "files":
            said.append("with files")
        elif k == "newest":
            said.append("newest first")
        elif k not in order:
            said.append(f"a filter this search does not have, {k} {v}")
        else:
            said.append(f"{'the words' if k == 'text' else k.replace('_', ' ')} {v}")
    out = f"{kind}: {', '.join(said) or 'all'}"
    if asked.get("ok") is False:
        return f"{out}: code could not run it"
    n = asked.get("total", asked.get("found"))
    out += f": {n} found"
    if isinstance(n, int) and n > PAGE and "ok" in asked:
        out += f", page {page} of {(n + PAGE - 1) // PAGE} read"
    return out


def low(text: str) -> str:
    text = unicodedata.normalize("NFKC", text)
    for a, b in (("’", "'"), ("‘", "'"), ("“", '"'), ("”", '"')):
        text = text.replace(a, b)
    return " ".join(text.casefold().split())


def digits(text: str) -> str:
    return re.sub(r"\D", "", text)


class NotPlain(Exception):
    """A filter whose meaning is the product's own reading: this count is not worked out again."""


class Recount:
    def __init__(self, facts: Facts, people: People) -> None:
        self.f, self.people = facts, people
        self.done: dict[str, int | None] = {}

    def of(self, search: str, filters: Mapping[str, object]) -> int | None:
        """How many different records the case holds for a search; None where this module cannot
        say what the search keeps."""
        want = {k: str(v) for k, v in filters.items() if str(v)}
        want = {k: v for k, v in want.items() if k not in ("page", "newest")}
        key = f"{search} {sorted(want.items())}"
        if key not in self.done:
            try:
                self.done[key] = self._count(search, want)
            except NotPlain:
                self.done[key] = None
        return self.done[key]

    def rows(self, search: str, filters: Mapping[str, object]) -> list[Fact] | None:
        """The messages or calls a search finds, or None where this module cannot say."""
        if search not in ("messages", "calls"):
            return []
        want = {k: str(v) for k, v in filters.items() if str(v) and k not in ("page", "newest")}
        try:
            return self._found(search, want)
        except NotPlain:
            return None

    def _count(self, search: str, want: dict[str, str]) -> int:
        if search == "contacts":
            return self._contacts(want)
        return self._different(self._found(search, want))

    def _found(self, search: str, want: dict[str, str]) -> list[Fact]:
        if search not in ("messages", "calls") or set(want) - set(FILTERS[search].split()):
            raise NotPlain
        rows = self._messages if search == "messages" else self._calls
        for test in [self._test(k, v) for k, v in want.items()]:
            rows = [f for f in rows if test(f)]
        return rows

    def _contacts(self, want: dict[str, str]) -> int:
        """The saved contacts, and with words to look for the accounts, whose name or number holds
        one of them."""
        phone = self._phone(want.pop("phone")) if "phone" in want else None
        words = [low(w) for w in want.pop("text", "").split("|") if w.strip()]
        if want:
            raise NotPlain

        def hit(name: str, ident: str) -> bool:
            return not words or any(
                w in low(name)
                or w in low(ident)
                or (len(digits(w)) >= 4 and digits(w) in digits(ident))
                for w in words
            )

        n = sum(
            f.kind == "contact" and hit(f.name, f.ident) and phone in (None, f.phone)
            for f in self.f.recs.values()
        )
        for aid, (_, ident, name, _) in self.f.accounts.items() if words else ():
            on = self.f.phone_of.get(self.f.account_place[aid][0])
            n += hit(name, ident) and phone in (None, on.id if on else "")
        return n

    @cached_property
    def _messages(self) -> list[Fact]:
        return [f for f in self.f.recs.values() if f.kind == "message"]

    @cached_property
    def _calls(self) -> list[Fact]:
        return [f for f in self.f.recs.values() if f.kind == "call"]

    @cached_property
    def _files(self) -> dict[str, str]:
        """What a text search reads of a message beside its words: its files' names and types."""
        out: dict[str, list[str]] = defaultdict(list)
        if "attachments" in self.f.held:
            for m, name, mime in self.f.db.execute(
                "SELECT message_id, file_name, mime_type FROM attachments WHERE message_id IS NOT"
                " NULL ORDER BY id"
            ):
                typed = f" ({mime})" if mime else ""
                bare = not mime and not (name and "." in name[-6:])
                out[m].append(f"{name or '(no file name)'}{typed}{' (type not given)' * bare}")
        return {m: " ".join(x) for m, x in out.items()}

    @cached_property
    def in_chat(self) -> dict[str, set[str]]:
        """A chat's accounts: whoever sent or got a message of it."""
        out: dict[str, set[str]] = defaultdict(set)
        for f in self._messages:
            out[f.thread or ""] |= {x for x in (f.sender, *f.to) if x}
        return out

    def _test(self, name: str, value: str) -> Callable[[Fact], bool]:
        if name == "text":
            words = [low(w) for w in value.split("|") if w.strip()]
            each = [rf"(?<!\w){re.escape(w)}" if w[0].isalnum() else re.escape(w) for w in words]
            rx = re.compile("|".join(each) or r"(?!)")
            return lambda f: bool(rx.search(low(f"{f.words} {self._files.get(f.id, '')}")))
        if name == "files":
            return lambda f: f.id in self._files
        if name == "phone":
            phone = self._phone(value)
            return lambda f: f.phone == phone
        if name == "app":
            return lambda f: low(value) in low(self._app(f))
        if name == "direction":
            way = _WAYS.get(low(value), low(value))
            return lambda f: f.direction == way
        if name == "kind":
            kinds = {low(w) for w in value.split("|") if w.strip()}
            return lambda f: low(self._kind(f)) in kinds
        if name == "chat":
            if value in self.f.recs:
                chats = {self.f.recs[value].thread}
            else:
                chats = {
                    t
                    for t, (_, title, _, _) in self.f.threads.items()
                    if title and low(value).lstrip("@") in low(title)
                }
            return lambda f: f.thread in chats
        if name in ("after", "before"):
            return self._day(name, value)
        if name in ("min_seconds", "max_seconds"):
            if not value.isdigit():
                raise NotPlain
            least = name == "min_seconds"
            n = int(value)
            return lambda f: f.seconds is not None and (f.seconds >= n if least else f.seconds <= n)
        who = self._who(value)
        if name == "from":
            return lambda f: f.sender in who
        if name == "to":
            return lambda f: not who.isdisjoint(f.to)
        return lambda f: (
            f.sender in who
            or not who.isdisjoint(f.to)
            or (f.thread is not None and not who.isdisjoint(self.in_chat[f.thread]))
        )

    @staticmethod
    def _app(f: Fact) -> str:
        if f.app != "unknown":
            return f.app
        return "unknown the phone's own call log" if f.kind == "call" else "unknown app not named"

    @staticmethod
    def _kind(f: Fact) -> str:
        said = f.side[1] if f.side is not None else ""
        return said or (f.app if low(f.app) in _TEXTS else "")

    def _phone(self, value: str) -> str:
        """The one phone so called: by its id, its file's id or a name of it."""
        named = {
            p.id
            for p in self.f.phones.values()
            if low(value) in {low(x) for x in (p.id, p.source, p.label, p.model, *p.names) if x}
        }
        if len(named) != 1:
            raise NotPlain
        return named.pop()

    def _day(self, end: str, value: str) -> Callable[[Fact], bool]:
        """From the start of a day or a minute, or to its end, on each phone's own clock."""
        at = self.moment(end, value)

        def test(f: Fact) -> bool:
            edge = at.replace(tzinfo=self.f.zone(f) or ZoneInfo("UTC"))
            if f.utc is None:
                return False
            return f.utc >= edge if end == "after" else f.utc < edge

        return test

    @staticmethod
    def moment(end: str, value: str) -> datetime:
        """The first moment a period holds, or the first after it, on a clock not named here."""
        m = _DAY.fullmatch(value.strip())
        if m is None:
            raise NotPlain
        at = datetime.fromisoformat(f"{m[1]}T{m[2] or '00:00'}{m[3] or ''}")
        if end == "before":
            at += timedelta(minutes=1) if m[2] else timedelta(days=1)
        return at

    def users(self, aid: str) -> set[str]:
        """The people an account is confirmed as: its own link, or that of the same phone line
        written another way (+1 919 ..., 1919..., 919...). An app's account is no phone line."""
        return self.people.users(aid) or self._lines.get(self._line(aid), set())

    def _line(self, aid: str) -> str:
        app, ident, _, _ = self.f.accounts[aid]
        n = digits(ident)
        if low(app) not in _LINES or re.search(r"[A-Za-z]", ident) or not 10 <= len(n) <= 15:
            return ""
        return n[1:] if len(n) == 11 and n[0] == "1" else n

    @cached_property
    def _lines(self) -> dict[str, set[str]]:
        out: dict[str, set[str]] = defaultdict(set)
        for aid in self.f.accounts:
            if line := self._line(aid):
                out[line] |= self.people.users(aid)
        return out

    def _who(self, value: str) -> set[str]:
        """The accounts whose whole name, handle or number is this, or that a person so called is
        confirmed to use; where there is none, those whose name holds it."""
        want, number = low(value), digits(value)
        named = [low(n) for given in self._called for n in given]
        if any(want in (n, n.removeprefix("the ")) for n in named):
            raise NotPlain  # the examiner's own name for an account
        people = {i for i, n in self._names if want == n or want in n.split()}
        whole = {a for a in self.f.accounts if people and people & self.users(a)}
        part: set[str] = set()
        by_number = len(number) >= 4 and not re.search(r"[A-Za-z@]", value)
        for aid, (_, ident, shown, _) in self.f.accounts.items():
            if by_number:
                if digits(ident).endswith(number[-10:]):
                    whole.add(aid)
                continue
            forms = (low(ident), low(shown), *self._saved.get(self.key(ident), ()))
            if want in forms:
                whole.add(aid)
            elif any(want in x for x in forms):
                part.add(aid)
        return whole or part

    @cached_property
    def _names(self) -> list[tuple[str, str]]:
        """Each person's name and other names."""
        out = [(i, low(n)) for i, n in self.f.people.items()]
        if "person_aliases" in self.f.held:
            sql = "SELECT person_id, alias FROM person_aliases"
            out += [(i, low(n)) for i, n in self.f.db.execute(sql)]
        return out

    @staticmethod
    def key(ident: str) -> str:
        n = digits(ident)
        return n[-10:] if len(n) >= 10 and not re.search(r"[A-Za-z]{3}", ident) else low(ident)

    @cached_property
    def _saved(self) -> dict[str, set[str]]:
        out: dict[str, set[str]] = defaultdict(set)
        for f in self.f.recs.values():
            if f.kind == "contact" and f.name:
                out[self.key(f.ident)].add(low(f.name))
        return out

    @cached_property
    def _called(self) -> list[list[str]]:
        """The names an examiner recorded for an account."""
        return [
            [str(n) for n in json.loads(p).get("names") or []]
            for (p,) in self.f.db.execute(
                "SELECT payload_json FROM audit_log WHERE action = 'account.names'"
            )
        ]

    def _different(self, rows: list[Fact]) -> int:
        """How many records these are, one that two phones both hold counted once: the same words
        in the same app within a second, or a call of the same sides within five."""
        if len({f.phone for f in rows}) < 2:
            return len(rows)
        first = datetime.min.replace(tzinfo=ZoneInfo("UTC"))
        rows = sorted(rows, key=lambda f: (f.utc is None, f.utc or first, f.id))
        kept: dict[object, list[list[Fact]]] = defaultdict(list)
        n = 0
        for f in rows:
            call = f.kind == "call"
            key = (f.app, f.words) if not call else (f.app, f.ident, f.receiver)
            twin = None
            if f.utc is not None and (call or f.words.strip()):
                near = 5 if call else 1
                twin = next(
                    (
                        g
                        for g in kept[key]
                        if g[0].utc is not None
                        and (f.utc - g[0].utc).total_seconds() <= near
                        and all(x.phone != f.phone for x in g)
                        and len({self.key(x.ident) for x in (*g, f) if x.ident}) <= 1
                    ),
                    None,
                )
            if twin is None:
                kept[key].append([f])
                n += 1
            else:
                twin.append(f)
        return n
