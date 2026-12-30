"""Whether two records of the same words are known to be two messages.

Two phones that wrote to each other each hold a message, so the same words at about the same time
on both are read as one message (same_message, core/selection/picks.py). They can also be two
people's words: sent on two apps, by two senders, or by one sender to two people. What the files
say of a message tells those apart: its app, who wrote it, and in a conversation of two, who the
two are.

Two tools name one app differently ("Messenger", "Facebook Messenger"), and one account too: a
phone's own Snapchat account is a code in its file and a user name in the file of the phone it
wrote to. Some give an outgoing message no sender. So only two ids of one kind (two phone numbers;
two user numbers, codes, addresses or user names of one app) are ever said to be two accounts, and
what a file does not say tells nothing apart.
"""

from __future__ import annotations

import json
import re
import sqlite3
import unicodedata
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import NamedTuple

from core.audit.checks._common import (
    namespace,
    never_phone_service_app,
    norm_identifier,
    phone_like_app,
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
    if phone_like_app(app) and not any(map(never_phone_service_app, app.split())):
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


type Ids = frozenset[Id]


def _id(app: str, identifier: str) -> Id | None:
    """An account's id, or None where two files may write one account in two ways: a person's
    name, an address on a phone's own messages (one person has several there), and a bare number
    under no app's name, which may be a phone number or an app's user number."""
    own, word = app_key(app) == OWN, identifier.strip()
    if word.isdigit() and not names_an_app(app):
        return None
    number = account_number(word, "sms" if own else app)
    if number is not None:
        return Id("number", number.lstrip("0"))
    value = norm_identifier(namespace(app), word).casefold()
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
    """Whether two ids are one account's. A phone number may be written without its country code:
    "07911 123456" and "+447911123456"."""
    if a.kind == b.kind == "number":
        return a.value.endswith(b.value) or b.value.endswith(a.value)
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
    accounts: dict[str, Ids]  # by account id, everyone who took part
    _who: dict[tuple[str | None, str], Who] = field(default_factory=dict, repr=False)

    def who(self, sender: str | None, direction: str) -> Who:
        """Who one of its messages is between. sender: its sender's account, where the file gives
        one."""
        if (sender, direction) not in self._who:
            by = self.own if direction == "outgoing" else self.accounts.get(sender or "")
            self._who[sender, direction] = Who(self, direction, by or frozenset())
        return self._who[sender, direction]


@dataclass(frozen=True)
class Who:
    """Who one message is between, as its file says."""

    chat: Chat
    direction: str
    sender: Ids  # of a message the phone sent, every account it may have sent it from


def chats(conn: sqlite3.Connection, thread_ids: Iterable[str]) -> dict[str, Chat]:
    """These conversations by thread id, in as many queries for a hundred as for one. Each is read
    from every message in it: a group's messages often list only the phone's own user as who
    received them."""
    asked = json.dumps(sorted(thread_ids))
    own: dict[str, list[tuple[str, Id]]] = defaultdict(list)  # by source: app and id
    for source_id, app, identifier in conn.execute(
        "SELECT source_id, app, identifier FROM accounts WHERE device_id IS NOT NULL"
    ):
        app = app if names_an_app(app) else "Phone"  # the import names no app for a call log
        if i := _id(app, identifier):
            own[source_id].append((app, i))
    parts: dict[str, list[_Part]] = defaultdict(list)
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
        thread_id: _chat(app, own[source_id], parts[thread_id])
        for thread_id, source_id, app in conn.execute(
            "SELECT id, source_id, app FROM threads WHERE id IN (SELECT value FROM json_each(?))",
            (asked,),
        ).fetchall()
    }


# Someone who took part in a conversation: whether by sending a message from the phone, and the
# account's id and identifier (None for a message that names no sender).
type _Part = tuple[int, str | None, str]


def _chat(app: str, own: list[tuple[str, Id]], parts: list[_Part]) -> Chat:
    phone = frozenset(
        i if i.kind == "number" else Id(f"{app_key(its_app)} {i.kind}", i.value)
        for its_app, i in own
    )
    here = {i for its_app, i in own if names_an_app(app) and may_be_one_app(app, its_app)}
    accounts = {
        account: frozenset([i] if (i := _id(app, identifier)) else [])
        for _, account, identifier in parts
        if account is not None
    }
    # the phone's own user: who sent a message from it, and who holds an account of its own
    mine = {account for sent, account, _ in parts if sent and account is not None}
    mine |= {account for account, i in accounts.items() if _apart(i, phone | here) is False}
    others = accounts.keys() - mine
    nobody = any(account is None and not sent for sent, account, _ in parts)
    return Chat(
        app,
        frozenset(here.union(*(accounts[account] for account in mine))),
        phone,
        accounts[others.pop()] if len(others) == 1 and not nobody else frozenset(),
        accounts,
    )


def _users_apart(a: Chat, b: Chat) -> bool | None:
    """Whether two phones are two people's, by their own accounts on the app, or where a file
    gives none of a kind the other gives, on every app. None when nothing is known."""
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
    if not may_be_one_app(a.chat.app, b.chat.app):
        return True
    both_sent = a.direction == b.direction == "outgoing"
    two_senders = _users_apart(a.chat, b.chat) if both_sent else _apart(a.sender, b.sender)
    return bool(two_senders) or between_others(a.chat, b.chat, (a.direction, b.direction))
