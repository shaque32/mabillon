"""Whether two records of the same words are known to be two messages.

Two phones that wrote to each other each hold a message, so the same words at about the same time
on both are read as one message (same_message, core/selection/picks.py). They can also be two
people's words: sent on two apps, by two senders, or by one sender to two people. What the files
say of a message tells those apart: its app, who wrote it, and who is in the conversation.

Two tools name one app differently ("Messenger", "Facebook Messenger"), and one account too: a
phone's own Snapchat account is a code in its file and a user name in the file of the phone it
wrote to. Some give an outgoing message no sender. So only two ids of one kind (two phone numbers;
two user numbers, codes, addresses or user names of one app) are ever said to be two accounts, two
numbers only where neither can be the other written another way, and what a file does not say
tells nothing apart. One person may use two phones, which then hold their messages twice, each
under its own number: the two phones are one person's where an expert stated so.

Many files list nobody as who a message went to, or in a group the phone's own user alone. Who
wrote in a conversation is then only who happened to answer, so who is in it is known only where a
message sent from the phone lists them. Everyone else its other messages list is in it too:
somebody may join after the phone's user last wrote there.
"""

from __future__ import annotations

import json
import re
import sqlite3
import unicodedata
from collections import defaultdict
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from functools import cache
from typing import NamedTuple

from core.audit.checks._common import (
    WrittenNumber,
    namespace,
    norm_identifier,
    phones_own_app,
    written_number,
)
from core.review.account_names import account_number

OWN = ""  # the app of a phone's own messages and calls
CODE = 20  # an id this long with a digit in it is a code, not a name somebody chose

_WORD_RE = re.compile(r"\w+")
_NAME_RE = re.compile(r"[\w.-]+")  # what a user name is made of


# ---------------------------------------------------------------- apps


def names_an_app(app: str) -> bool:
    """Whether a file says which app a message is of."""
    return app.strip().casefold() not in ("", "unknown")


def app_key(app: str) -> str:
    """The app as compared: OWN for every name tools give a phone's own messages and calls ("SMS",
    "Native Messages", "Phone", none at all), and the name itself for any other."""
    if phones_own_app(app):
        return OWN
    return " ".join(unicodedata.normalize("NFC", app).split()).casefold()


def may_be_one_app(a: str, b: str) -> bool:
    """False where two names are two apps': each names one, they are not both a phone's own
    messages, and neither is the other with more words ("Messenger", "Facebook Messenger")."""
    if not (names_an_app(a) and names_an_app(b)) or app_key(a) == app_key(b):
        return True
    x, y = (set(_WORD_RE.findall(name.casefold())) for name in (a, b))
    return x <= y or y <= x


# ---------------------------------------------------------------- accounts


class Id(NamedTuple):
    """An account's id. Only two of one kind can be told to be two accounts, and only two that
    share one of their parts may be one's."""

    kind: str
    value: str
    # what other marks set apart in a name ("t.me/alex_s"), or a number's `WrittenNumber.parts`
    parts: frozenset[str]
    number: WrittenNumber | None = None  # a phone number, as its digits are compared


type Ids = frozenset[Id]


def _id(app: str, identifier: str) -> Id | None:
    """An account's id, or None where two files may write one account in two ways: a person's
    name, an address on a phone's own messages (one person has several there), and a bare number
    under no app's name, which may be a phone number or an app's user number."""
    own, word = app_key(app) == OWN, identifier.strip()
    if word.isdigit() and not names_an_app(app):
        return None
    if account_number(word, app) is not None:
        number = written_number(word)
        return Id("number", word, frozenset(number.parts), number)
    value = norm_identifier(namespace(app), word).casefold().removeprefix("@")
    names = frozenset(_NAME_RE.findall(value) or [value])
    if word.isdigit():
        return Id("user number", value, names)
    # "Dana Kim", "Dana", "DANA": a user name has no space, and small letters where letters are all
    a_name = " " in value or (word.isalpha() and not (word.isascii() and word.islower()))
    if own or a_name or not value:
        return None
    if "@" in value:
        return Id("address", value, names)
    is_code = len(value) >= CODE and any(ch.isdigit() for ch in value)
    return Id("code" if is_code else "user name", value, names)


def _one(a: Id, b: Id) -> bool:
    """Whether two ids are one account's, or may be: a phone number may be written without its
    country's code ("07911 123456", "+447911123456"), and a name as a link ("t.me/alex_s")."""
    if a.kind != b.kind:
        return False
    if a.number and b.number:
        return a.value == b.value or a.number.may_be(b.number)
    return a.parts <= b.parts or b.parts <= a.parts


def _in(people: Ids) -> Callable[[Id], bool]:
    """Whether an id is, or may be, the account of one of these people. A group can hold a thousand
    people, so only ids that share a part are compared. Of two names one holds every part of the
    other, so they are compared only where the rarest part of one is in the other: all may hold
    "t.me"."""
    by_part: dict[str, list[Id]] = defaultdict(list)
    by_rarest: dict[str, list[Id]] = defaultdict(list)
    for i in people:
        for part in i.parts:
            by_part[part].append(i)

    def rarest(i: Id) -> str:
        return min(i.parts, key=lambda part: len(by_part.get(part, ())))

    for i in people:
        by_rarest[rarest(i)].append(i)

    def is_in(i: Id) -> bool:
        near = by_part if i.number else by_rarest
        return any(_one(i, x) for part in i.parts for x in near.get(part, ())) or any(
            _one(i, x) for x in by_part.get(rarest(i), ())
        )

    return is_in


def _apart(a: Ids, b: Ids) -> bool | None:
    """Whether two people, each by all the ids known of them, are two: they have ids of one kind,
    and share none. None when they have none of one kind, so nothing is known."""
    if not {i.kind for i in a} & {i.kind for i in b}:
        return None
    return not any(_one(x, y) for x in a for y in b)


def _not_among(person: Ids, people: Ids) -> bool:
    """Whether someone, by all the ids known of them, is known to be none of these people, each by
    one id. One of them whose id is of another kind may be anyone."""
    kinds = {i.kind for i in person}
    return bool(people) and all(
        i.kind in kinds and not any(_one(i, x) for x in person) for i in people
    )


def _no_one_shared(a: Ids, b: Ids) -> bool:
    """Whether two groups of people, each by one id, are known to have nobody in both."""
    if not (a and b) or len({i.kind for i in a | b}) > 1:
        return False
    return not any(map(_in(b), a))


# ---------------------------------------------------------------- conversations and messages


@dataclass(frozen=True, eq=False)
class Chat:
    """What a file says of who is in one conversation."""

    app: str
    own: Ids  # the phone's own accounts on this app
    phone: Ids  # its own accounts on every app; each kind but a phone number is one app's
    # own, or none where the messages it received went to an account not known to be the phone's: it
    # may have a second number its file does not name
    user: Ids
    others: Ids  # everyone else in it, one id for each; empty where that is not known
    accounts: dict[str, Ids]  # by account id, everyone who took part
    mine: frozenset[str]  # those of them that are the phone's own user's
    users: frozenset[str]  # who an expert stated used the phone
    _who: dict[tuple[str | None, str], Who] = field(default_factory=dict, repr=False)
    _told: dict[tuple[Who, Who], bool] = field(default_factory=dict, repr=False)

    def who(self, sender: str | None, direction: str) -> Who:
        """Who one of its messages is between. sender: its sender's account, where the file gives
        one."""
        if (sender, direction) not in self._who:
            way = "outgoing" if sender in self.mine else direction
            by = self.own if way == "outgoing" else self.accounts.get(sender or "", frozenset())
            self._who[sender, direction] = Who(self, way, by)
        return self._who[sender, direction]


@dataclass(frozen=True)
class Who:
    """Who one message is between, as its file says."""

    chat: Chat
    way: str  # its direction, "outgoing" for every message of the phone's own accounts
    sender: Ids  # of a message the phone sent, every account it may have sent it from


type _Own = list[tuple[str, Id]]  # a phone's own accounts: app and id
type _Users = dict[str, frozenset[str]]  # by source: who an expert stated used its phone


class Chats:
    """The conversations of a case, each read once, with each phone's own accounts. What an expert
    states can change while the files do not, so it is read again each time."""

    def __init__(self) -> None:
        self._own: dict[str, _Own] | None = None  # by source
        self._kept: tuple[_Users, dict[str, Chat]] = ({}, {})

    def of(self, conn: sqlite3.Connection, thread_ids: Iterable[str]) -> dict[str, Chat]:
        """By thread id, these conversations and those read before."""
        if self._own is None:
            self._own = _own_accounts(conn)
        kept, users = self._kept, stated_users(conn)
        if kept[0] != users:
            kept = self._kept = (users, {})
        if unread := set(thread_ids) - kept[1].keys():
            kept[1].update(_read(conn, unread, self._own, users))
        return kept[1]


def chats(conn: sqlite3.Connection, thread_ids: Iterable[str]) -> dict[str, Chat]:
    """These conversations by thread id."""
    return Chats().of(conn, thread_ids)


def _own_accounts(conn: sqlite3.Connection) -> dict[str, _Own]:
    own: dict[str, _Own] = defaultdict(list)
    for source_id, app, identifier in conn.execute(
        "SELECT source_id, app, identifier FROM accounts WHERE device_id IS NOT NULL"
    ):
        app = app if names_an_app(app) else "Phone"  # the import names no app for a call log
        if i := _id(app, identifier):
            own[source_id].append((app, i))
    return own


def stated_users(conn: sqlite3.Connection) -> _Users:
    out: dict[str, set[str]] = defaultdict(set)
    for source_id, person_id in conn.execute(
        "SELECT d.source_id, s.person_id FROM stipulations s JOIN devices d ON d.id = s.subject_id"
        " WHERE s.kind = 'device_owner' AND s.status = 'confirmed'"
    ):
        out[source_id].add(person_id)
    return {source_id: frozenset(people) for source_id, people in out.items()}


def _read(
    conn: sqlite3.Connection, thread_ids: Iterable[str], own: dict[str, _Own], users: _Users
) -> dict[str, Chat]:
    """These conversations, in as many queries for a hundred as for one. Each is read from every
    message in it."""
    asked = json.dumps(sorted(thread_ids))
    parts: dict[str, list[_Part]] = defaultdict(list)
    id_of = cache(_id)  # one account may be in hundreds of them
    for sql in (
        "SELECT DISTINCT thread_id, 'by' AS part, direction, sender_account_id AS id"
        " FROM messages WHERE thread_id IN (SELECT value FROM json_each(?))",
        "SELECT DISTINCT m.thread_id, 'to' AS part, m.direction, r.account_id AS id"
        " FROM messages m JOIN message_recipients r ON r.message_id = m.id"
        " WHERE m.thread_id IN (SELECT value FROM json_each(?))",
    ):
        for thread_id, *part in conn.execute(
            "SELECT p.thread_id, p.part, p.direction, a.id, a.identifier,"  # noqa: S608
            " a.device_id IS NOT NULL"
            f" FROM ({sql}) p LEFT JOIN accounts a ON a.id = p.id",
            (asked,),
        ):
            parts[thread_id].append(tuple(part))
    return {
        thread_id: _chat(
            app, own.get(source_id, []), parts[thread_id], users.get(source_id, frozenset()), id_of
        )
        for thread_id, source_id, app in conn.execute(
            "SELECT id, source_id, app FROM threads WHERE id IN (SELECT value FROM json_each(?))",
            (asked,),
        ).fetchall()
    }


# Someone who took part in a conversation: "by" or "to", as who sent or received a message of this
# direction, the account's id and identifier (None for a message that names no sender), and whether
# the file says that it is the phone's own.
type _Part = tuple[str, str, str | None, str, int]


def _chat(
    app: str,
    own: _Own,
    parts: list[_Part],
    users: frozenset[str],
    id_of: Callable[[str, str], Id | None],
) -> Chat:
    phone = frozenset(
        i if i.kind == "number" else i._replace(kind=f"{app_key(its_app)} {i.kind}")
        for its_app, i in own
    )
    here = {i for its_app, i in own if names_an_app(app) and may_be_one_app(app, its_app)}
    accounts = {
        account: frozenset([i] if (i := id_of(app, identifier)) else [])
        for _, _, account, identifier, _ in parts
        if account is not None
    }
    took: dict[tuple[str, str], set[str | None]] = defaultdict(set)
    for part, way, account, *_ in parts:
        took[part, way].add(account)
    # the phone's own user: who sent a message from it, and who holds an account of its own
    mine = took["by", "outgoing"] - {None}
    mine |= {account for _, _, account, _, its_own in parts if its_own}
    every = phone | here
    mine |= {account for account, i in accounts.items() if _apart(i, every) is False}
    mine_here = frozenset(here.union(*(accounts[account] for account in mine)))
    received = took["to", "incoming"]
    listed = took["to", "outgoing"] - mine
    if listed:
        listed |= (received | took["to", "unknown"]) - mine
    wrote = (took["by", "incoming"] | took["by", "unknown"]) - mine
    return Chat(
        app,
        mine_here,
        phone,
        mine_here if not received or received & mine else frozenset(),
        _everyone(listed, wrote, accounts),
        accounts,
        frozenset(mine),
        users,
    )


def _everyone(listed: set[str], wrote: set[str | None], accounts: dict[str, Ids]) -> Ids:
    """Everyone in a conversation but the phone's user: who its messages list as who they went to.
    None are known where one of them has no id, or where someone wrote who is not listed: the list
    is then a group's own id, or an old one."""
    others = frozenset().union(*(accounts[account] for account in listed))
    is_listed = _in(others)
    named = all(accounts[account] for account in listed) and all(
        account in listed or any(map(is_listed, accounts.get(account, ()))) for account in wrote
    )
    return others if named else frozenset()


def _users_apart(a: Chat, b: Chat) -> bool | None:
    """Whether two phones are two people's, by their own accounts on the app, or where a file
    gives none of a kind the other gives, on every app; never where an expert stated that one
    person used both. None when nothing is known."""
    if a.users & b.users:
        return False
    here = _apart(a.own, b.own)
    return _apart(a.phone, b.phone) if here is None else here


def _same_end(a: Chat, b: Chat) -> bool:
    """Whether two phones may be one person's that both hold one conversation."""
    return not _users_apart(a, b) and not _no_one_shared(a.others, b.others)


def _two_ends(a: Chat, b: Chat) -> bool:
    """Whether two phones may be two people's that hold one conversation: nothing says that the
    user of one is not in the other's."""
    return not (_not_among(a.user, b.others) or _not_among(b.user, a.others))


def two_conversations(a: Chat, b: Chat) -> bool:
    """Whether two phones are known not to hold one conversation."""
    return not (_same_end(a, b) or _two_ends(a, b))


def told_apart(a: Who | None, b: Who | None) -> bool:
    """Whether two records of the same words are known to be two messages. None: who a record is
    between was not read."""
    if a is None or b is None:
        return False
    told = a.chat._told
    if (a, b) not in told:
        told[a, b] = _told_apart(a, b)
    return told[a, b]


def _told_apart(a: Who, b: Who) -> bool:
    if not may_be_one_app(a.chat.app, b.chat.app):
        return True
    if a.way == b.way == "outgoing":  # one message only where one person has both phones
        return not _same_end(a.chat, b.chat)
    if _apart(a.sender, b.sender):
        return True
    if {a.way, b.way} == {"outgoing", "incoming"}:
        return not _two_ends(a.chat, b.chat)
    return two_conversations(a.chat, b.chat)
