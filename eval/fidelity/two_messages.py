"""Whether two records of the same words, on two files at about one time, are two messages.

The words and the time alone would make "ok" one message whoever wrote it. A page may say "copies
of one message" only while nothing in the files says otherwise: that the two went over two apps,
came from two people, or stand in two conversations with other people in them. Who is in one is
known only where the file lists who a message sent from the phone went to. Tools write
one account in several ways, so two of its ids are held against each other only where they are of
one kind (two phone numbers, two user names of one app). What a file leaves out decides nothing.

Read-only, and imports nothing from Mabillon, like the tracer.
"""

from __future__ import annotations

import re
import sqlite3
import unicodedata
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass

from eval.fidelity.phone_numbers import may_be_one

Named = tuple[str, str]  # the kind of an account's id, and the id

# what tools call a phone's own messages and calls
_PHONES_OWN = frozenset(
    "sms mms rcs phone call calls telephony imessage messages message facetime native text texts"
    " log dialer samsung android ios".split()
)
_NO_APP = ("", "unknown")


def _own_app(app: str) -> bool:
    return bool(w := re.findall(r"\w+", app.casefold())) and all(x in _PHONES_OWN for x in w)


def two_apps(a: str, b: str) -> bool:
    """Two names no one app goes by: neither is the other with words added."""
    x, y = (" ".join(unicodedata.normalize("NFC", s).split()).casefold() for s in (a, b))
    if x in _NO_APP or y in _NO_APP or x == y or (_own_app(x) and _own_app(y)):
        return False
    one, two = set(re.findall(r"\w+", x)), set(re.findall(r"\w+", y))
    return not (one <= two or two <= one)


def named(app: str, ident: str) -> Named | None:
    """The kind of id an account has and the id as compared; None where one person's account may
    be written so in one file and otherwise in the next."""
    x = unicodedata.normalize("NFC", ident).strip()
    own, digits = _own_app(app), re.sub(r"\D", "", x)
    if re.fullmatch(r"\+?(\d{7,15})(?:[:.]\d+)?@(?:s\.whatsapp\.net|c\.us)", x):
        return "number", x
    if x.isdigit() and app.strip().casefold() in _NO_APP:
        return None
    # one of seven digits lacks its area: it is nobody's for certain
    if re.fullmatch(r"\+?[\d\s().\-]+", x) and 8 <= len(digits) <= 15:
        if own or x.startswith("+") or not x.isdigit():
            return "number", x
    if x.isdigit():
        return None if own else ("user number", x)
    x = x.casefold().removeprefix("@")
    plain = ident.strip().removeprefix("@")
    if own or not x or " " in x:
        return None
    if plain.isalpha() and not (plain.isascii() and plain.islower()):
        return None  # "Dana", "DANA": may be a person's name
    if "@" in x:
        return "address", x
    if len(x) >= 20 and re.search(r"\d", x):
        return "code", x
    return "user name", x


def _same(a: Named, b: Named) -> bool:
    """Whether two ids are, or may be, one account's: a name may be written as a link."""
    if a[0] != b[0] or a == b:
        return a == b
    if a[0] == "number":
        return may_be_one(a[1], b[1])
    x, y = (set(re.findall(r"[\w.-]+", n[1])) or {n[1]} for n in (a, b))
    return x <= y or y <= x


def others(a: frozenset[Named], b: frozenset[Named]) -> bool | None:
    """Whether these ids are two people's; None where no two of them can be held together."""
    pairs = [(x, y) for x in a for y in b if x[0] == y[0]]
    return None if not pairs else not any(_same(x, y) for x, y in pairs)


def _is_none_of(person: frozenset[Named], people: frozenset[Named]) -> bool:
    """Whether someone is known to be none of these people; one with another kind of id may be."""
    return bool(people) and all(others(person, frozenset([p])) for p in people)


def _nobody_in_both(a: frozenset[Named], b: frozenset[Named]) -> bool:
    return bool(a and b) and len({x[0] for x in a | b}) == 1 and bool(others(a, b))


@dataclass(frozen=True)
class Talk:
    app: str
    here: frozenset[Named]  # the phone user's own accounts on this app
    phone: frozenset[Named]  # and on every app
    user: frozenset[Named]  # `here`, or none where what it received went to an account not known
    rest: frozenset[Named]  # everyone else in it, where the file lists them
    mine: frozenset[str]  # the accounts of `here`
    used_by: frozenset[str]  # whom an examiner named as the phone's user


class TwoMessages:
    def __init__(self, c: sqlite3.Connection) -> None:
        self.accounts: dict[str, tuple[str, str]] = {}
        self.owned: dict[str, list[tuple[str, Named]]] = defaultdict(list)
        self.phones: set[str] = set()  # accounts a file marks as the phone's own
        for i, source, app, ident, device in c.execute(
            "SELECT id, source_id, app, identifier, device_id FROM accounts"
        ):
            self.accounts[i] = (app, ident)
            if device is None:
                continue
            self.phones.add(i)
            # the phone's own number in a call log stands under no app's name
            its = "phone" if app.strip().casefold() in _NO_APP else app
            if n := named(its, ident):
                self.owned[source].append((its, n))
        self.used_by: dict[str, set[str]] = defaultdict(set)
        for source, person in c.execute(
            "SELECT d.source_id, s.person_id FROM stipulations s JOIN devices d"
            " ON d.id = s.subject_id WHERE s.kind = 'device_owner' AND s.status = 'confirmed'"
        ):
            self.used_by[source].add(person)
        self.threads = {
            r[0]: (r[1], r[2]) for r in c.execute("SELECT id, source_id, app FROM threads")
        }
        self.messages: dict[str, tuple[str, str | None, str]] = {}
        self.wrote: dict[str, set[tuple[str | None, str]]] = defaultdict(set)
        for i, thread, sender, way in c.execute(
            "SELECT id, thread_id, sender_account_id, direction FROM messages"
        ):
            self.messages[i] = (thread, sender, way)
            self.wrote[thread].add((sender, way))
        self.went_to: dict[str, set[tuple[str, str]]] = defaultdict(set)
        for thread, account, way in c.execute(
            "SELECT DISTINCT m.thread_id, r.account_id, m.direction FROM message_recipients r"
            " JOIN messages m ON m.id = r.message_id"
        ):
            self.went_to[thread].add((account, way))
        self._talks: dict[str, Talk] = {}

    def _ids(self, app: str, accounts: Iterable[str | None]) -> frozenset[Named]:
        got = (named(app, self.accounts[a][1]) for a in accounts if a in self.accounts)
        return frozenset(n for n in got if n)

    def talk(self, thread: str) -> Talk:
        if thread not in self._talks:
            source, app = self.threads[thread]
            own = self.owned[source]
            phone = frozenset(
                n if n[0] == "number" else (f"{' '.join(its.casefold().split())} {n[0]}", n[1])
                for its, n in own
            )
            known = app.strip().casefold() not in _NO_APP
            here = frozenset(n for its, n in own if known and not two_apps(app, its))
            wrote, went_to = self.wrote[thread], self.went_to[thread]
            people = {s for s, _ in wrote if s} | {to for to, _ in went_to}
            mine = {s for s, way in wrote if s and way == "outgoing"} | people & self.phones
            mine |= {p for p in people if others(self._ids(app, [p]), phone | here) is False}
            here |= self._ids(app, mine)
            got = {to for to, way in went_to if way == "incoming"}
            self._talks[thread] = Talk(
                app,
                here,
                phone,
                here if not got or got & mine else frozenset(),
                self._rest(app, wrote, went_to, mine),
                frozenset(mine),
                frozenset(self.used_by[source]),
            )
        return self._talks[thread]

    def _rest(
        self,
        app: str,
        wrote: set[tuple[str | None, str]],
        went_to: set[tuple[str, str]],
        mine: set[str],
    ) -> frozenset[Named]:
        """Everyone but the phone's user: known only where a message it sent lists who it went to,
        each by an id, and nobody wrote there whom no message lists."""
        if not any(way == "outgoing" and to not in mine for to, way in went_to):
            return frozenset()
        listed = {to for to, _ in went_to} - mine
        ids = self._ids(app, listed)
        if any(not self._ids(app, [to]) for to in listed):
            return frozenset()
        strangers = {s for s, _ in wrote} - mine - listed
        if any(others(self._ids(app, [s]), ids) is not False for s in strangers if s):
            return frozenset()
        nameless = any(s is None and way != "outgoing" for s, way in wrote)
        return frozenset() if nameless else ids

    def __call__(self, a: str, b: str) -> bool:
        """Whether the files say that these two are two messages."""
        if a not in self.messages or b not in self.messages:
            return False
        (ta, sa, wa), (tb, sb, wb) = self.messages[a], self.messages[b]
        x, y = self.talk(ta), self.talk(tb)
        if two_apps(x.app, y.app):
            return True
        if x.used_by & y.used_by:
            users: bool | None = False
        elif (users := others(x.here, y.here)) is None:
            users = others(x.phone, y.phone)
        # one conversation is held twice by one person's two phones, or by two people in it
        one_persons = not users and not _nobody_in_both(x.rest, y.rest)
        its_two_ends = not (_is_none_of(x.user, y.rest) or _is_none_of(y.user, x.rest))
        ways = ["outgoing" if s in t.mine else w for s, t, w in ((sa, x, wa), (sb, y, wb))]
        if ways == ["outgoing", "outgoing"]:
            return not one_persons
        one, two = (
            t.here if way == "outgoing" else self._ids(t.app, [s])
            for t, way, s in ((x, ways[0], sa), (y, ways[1], sb))
        )
        if others(one, two):
            return True
        if set(ways) == {"outgoing", "incoming"}:
            return not its_two_ends
        return not (one_persons or its_two_ends)


def pairs(copies: list[list[int]]) -> int:
    """The most records of one list that each have a copy of their own in the other; `copies` holds
    for each the places of what may be its copy."""
    taken: dict[int, int] = {}

    def place(k: int, tried: set[int]) -> bool:
        for m in copies[k]:
            if m not in tried:
                tried.add(m)
                if m not in taken or place(taken[m], tried):
                    taken[m] = k
                    return True
        return False

    return sum(place(k, set()) for k in range(len(copies)))
