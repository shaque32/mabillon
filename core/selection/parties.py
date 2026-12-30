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
    """An account's id. Only two of one kind can be told to be two accounts."""

    kind: str
    value: str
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
        return Id("number", word, written_number(word))
    value = norm_identifier(namespace(app), word).casefold().removeprefix("@")
    if word.isdigit():
        return Id("user number", value)
    # "Dana Kim", "Dana", "DANA": a user name has no space, and small letters where letters are all
    a_name = " " in value or (word.isalpha() and not (word.isascii() and word.islower()))
    if own or a_name or not value:
        return None
    if "@" in value:
        return Id("address", value)
    is_code = len(value) >= CODE and any(ch.isdigit() for ch in value)
    return Id("code" if is_code else "user name", value)


def _one(a: Id, b: Id) -> bool:
    """Whether two ids are one account's, or may be: a phone number may be written without its
    country's code ("07911 123456", "+447911123456")."""
    if a.kind == b.kind and a.number and b.number:
        return a.number.may_be(b.number)
    return a == b


def _apart(a: Ids, b: Ids) -> bool | None:
    """Whether two sets of ids are two people's: they hold ids of one kind, and share none. None
    when they hold none of one kind, so nothing is known."""
    if not {i.kind for i in a} & {i.kind for i in b}:
        return None
    return not any(_one(x, y) for x in a for y in b)


# ---------------------------------------------------------------- conversations and messages


@dataclass(frozen=True, eq=False)
class Chat:
    """What a file says of who is in one conversation."""

    app: str
    own: Ids  # the phone's own accounts on this app
    phone: Ids  # its own accounts on every app; each kind but a phone number is one app's
    # in a conversation of two, the other one's account; empty where more took part or a message
    # names nobody
    other: Ids
    others: Ids  # everyone else's accounts, in a group too; empty where one of them has no id
    accounts: dict[str, Ids]  # by account id, everyone who took part
    mine: frozenset[str]  # those of them that are the phone's own user's
    users: frozenset[str]  # who an expert stated used the phone
    _who: dict[tuple[str | None, str], Who] = field(default_factory=dict, repr=False)
    _told: dict[tuple[Who, Who], bool] = field(default_factory=dict, repr=False)

    def who(self, sender: str | None, direction: str) -> Who:
        """Who one of its messages is between. sender: its sender's account, where the file gives
        one."""
        if (sender, direction) not in self._who:
            sent = direction == "outgoing" or (direction != "incoming" and sender in self.mine)
            by = self.own if sent else self.accounts.get(sender or "", frozenset())
            self._who[sender, direction] = Who(self, direction, sent, by)
        return self._who[sender, direction]


@dataclass(frozen=True)
class Who:
    """Who one message is between, as its file says."""

    chat: Chat
    direction: str
    sent: bool  # by the user of the phone it is on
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
    message in it: a group's messages often list only the phone's own user as who received
    them."""
    asked = json.dumps(sorted(thread_ids))
    parts: dict[str, list[_Part]] = defaultdict(list)
    id_of = cache(_id)  # one account may be in hundreds of them
    for sql in (
        "SELECT DISTINCT thread_id, direction = 'outgoing' AS sent, sender_account_id AS id"
        " FROM messages WHERE thread_id IN (SELECT value FROM json_each(?))",
        "SELECT DISTINCT m.thread_id, 0 AS sent, r.account_id AS id FROM messages m"
        " JOIN message_recipients r ON r.message_id = m.id"
        " WHERE m.thread_id IN (SELECT value FROM json_each(?))",
    ):
        for thread_id, *part in conn.execute(
            "SELECT p.thread_id, p.sent, a.id, a.identifier"  # noqa: S608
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


# Someone who took part in a conversation: whether by sending a message from the phone, and the
# account's id and identifier (None for a message that names no sender).
type _Part = tuple[int, str | None, str]


def _chat(
    app: str,
    own: _Own,
    parts: list[_Part],
    users: frozenset[str],
    id_of: Callable[[str, str], Id | None],
) -> Chat:
    phone = frozenset(
        i if i.kind == "number" else Id(f"{app_key(its_app)} {i.kind}", i.value)
        for its_app, i in own
    )
    here = {i for its_app, i in own if names_an_app(app) and may_be_one_app(app, its_app)}
    accounts = {
        account: frozenset([i] if (i := id_of(app, identifier)) else [])
        for _, account, identifier in parts
        if account is not None
    }
    # the phone's own user: who sent a message from it, and who holds an account of its own
    mine = {account for sent, account, _ in parts if sent and account is not None}
    every = phone | here
    mine |= {account for account, i in accounts.items() if _apart(i, every) is False}
    others = [accounts[account] for account in accounts.keys() - mine]
    nobody = any(account is None and not sent for sent, account, _ in parts)
    named = all(others) and not nobody
    return Chat(
        app,
        frozenset(here.union(*(accounts[account] for account in mine))),
        phone,
        others[0] if named and len(others) == 1 else frozenset(),
        frozenset().union(*others) if named else frozenset(),
        accounts,
        frozenset(mine),
        users,
    )


def _users_apart(a: Chat, b: Chat) -> bool | None:
    """Whether two phones are two people's, by their own accounts on the app, or where a file
    gives none of a kind the other gives, on every app; never where an expert stated that one
    person used both. None when nothing is known."""
    if a.users & b.users:
        return False
    here = _apart(a.own, b.own)
    return _apart(a.phone, b.phone) if here is None else here


def between_others(a: Chat, b: Chat, ways: tuple[str, str] = ("unknown", "unknown")) -> bool:
    """Whether two conversations of two are known not to be between the same two people. ways: the
    directions of the messages compared. Two that both phones sent, or both received, could only
    be one in one person's own conversation; one of each, only in the two ends of one."""
    if not (a.other and b.other):
        return False
    not_one_persons = bool(_users_apart(a, b) or _apart(a.other, b.other))
    not_two_ends = bool(_apart(a.own, b.other) or _apart(a.other, b.own))
    if "unknown" in ways:
        return not_one_persons and not_two_ends
    return not_one_persons if ways[0] == ways[1] else not_two_ends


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
    if a.sent and b.sent:
        # by one person from two phones it is one message only in one conversation
        apart = _users_apart(a.chat, b.chat) or _apart(a.chat.others, b.chat.others)
    else:
        apart = _apart(a.sender, b.sender)
    return bool(apart) or between_others(a.chat, b.chat, (a.direction, b.direction))
