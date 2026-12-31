"""Who used each phone, as the audit log holds it, and which person a stated name is.

An expert states who used a phone (core/review/actions.stipulate_device_owner). The accounts they
confirm for that person, the person's other names and the decisions on records about them all hang
on the person's id. So an id stands for one person and is never given to another: not when the
phone's user is corrected, and not once the person has left the case. Whoever is new to the case
gets one nobody ever had (`somebody_new`). Two phones of one person share an id when the examiner
says so; a name alone joins nobody (`question` finds whom to ask about, for the screen and the
command line).

The first user stated for a phone gets the phone's own id (`first_id`), and anybody after them one
made from their name. A log entry names the id since bundle 1.7.0. An entry without one is older:
each phone then had a single id, whoever used it."""

from __future__ import annotations

import itertools
import json
import sqlite3
from collections.abc import Collection, Iterator, Mapping
from dataclasses import dataclass, replace
from typing import Any

from core.identity import aliases

STATED = "stipulation.confirm"
ADDED, REMOVED = "person.add", "person.remove"
FILE_REMOVED = "case.remove_file"  # core/casework/remove.py
_OF_A_PHONE = "stip:device_owner:"


def first_id(device_id: str) -> str:
    return f"person:{device_id}:owner"


@dataclass(frozen=True)
class Statement:
    """One logged statement of who used a phone."""

    device_id: str
    person_id: str
    name: str
    of_a_removed_file: bool = False  # another file of its name gives another phone the same id


def read(payload: Mapping[str, Any]) -> Statement | None:
    """What a logged stipulation says; None when it is not about a phone's user."""
    of = str(payload.get("stipulation_id") or "")
    if not of.startswith(_OF_A_PHONE):
        return None
    device = of.removeprefix(_OF_A_PHONE)
    person = payload.get("person_id") or first_id(device)
    return Statement(device, str(person), str(payload.get("person") or ""))


def _logged(conn: sqlite3.Connection, *actions: str) -> Iterator[tuple[str, dict[str, Any]]]:
    if not conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'audit_log'"
    ).fetchone():
        return
    marks = ",".join("?" * len(actions))
    for action, payload in conn.execute(
        f"SELECT action, payload_json FROM audit_log WHERE action IN ({marks}) ORDER BY seq",  # noqa: S608
        actions,
    ):
        said = json.loads(payload)
        if isinstance(said, dict):
            yield action, said


def statements(conn: sqlite3.Connection) -> list[Statement]:
    """Every statement of who used a phone, oldest first, withdrawn and replaced ones included."""
    out: list[Statement] = []
    for action, p in _logged(conn, STATED, FILE_REMOVED):
        if action == STATED:
            if (s := read(p)) is not None:
                out.append(s)
        elif gone := set(p.get("stipulations_removed") or ()):
            out = [
                replace(s, of_a_removed_file=True) if _OF_A_PHONE + s.device_id in gone else s
                for s in out
            ]
    return out


def names_given(conn: sqlite3.Connection) -> dict[str, str]:
    """Person id -> the last name the log gives them, for the people who left the case too."""
    out: dict[str, str] = {}
    for action, p in _logged(conn, STATED, ADDED):
        said = read(p) if action == STATED else None
        if said is not None:
            out[said.person_id] = said.name
        elif action == ADDED:
            out[str(p.get("person_id"))] = str(p.get("name") or "")
    return out


def added(conn: sqlite3.Connection) -> set[str]:
    """The people an expert added by the name the document gives, and nobody removed since."""
    out: set[str] = set()
    for action, p in _logged(conn, ADDED, REMOVED):
        (out.add if action == ADDED else out.discard)(str(p.get("person_id")))
    return out


def only_of(conn: sqlite3.Connection, device_ids: Collection[str]) -> list[str]:
    """The people who are in the case as these phones' users alone: no other phone's statement
    names them, and no expert added them by the name the document gives."""
    used: dict[str, set[str]] = {}
    for person, device in conn.execute("SELECT person_id, subject_id FROM stipulations"):
        used.setdefault(person, set()).add(device)
    out = sorted(p for p, devices in used.items() if devices <= set(device_ids))
    named = added(conn) if out else set()
    return [p for p in out if p not in named]


def holds(conn: sqlite3.Connection, person_id: str) -> bool:
    """Whether an expert confirmed an account, or gave another name, for this person."""
    tied = conn.execute(
        "SELECT 1 FROM identity_links WHERE person_id = ? AND status = 'confirmed'", (person_id,)
    ).fetchone()
    return tied is not None or any(a.person_id == person_id for a in aliases.stored(conn))


def same_name(one: str, other: str) -> bool:
    """Two spellings of one name: case, spacing and punctuation apart."""
    return (aliases.key(one) or one) == (aliases.key(other) or other)


def everybody(conn: sqlite3.Connection) -> dict[str, str]:
    """Whoever is in the case or was, as its log has it: each one's id, and the last name they
    had."""
    return names_given(conn) | dict(conn.execute("SELECT id, name FROM persons"))


def somebody_new(conn: sqlite3.Connection, name: str, device_id: str | None = None) -> str:
    """The id of a person the case does not have yet: one that nobody in it or in its log ever had,
    so that nothing confirmed or decided for anybody else is theirs. Every new person gets theirs
    here. device_id: the phone they used, whose own id goes to its first user."""
    from core.identity.links import person_id_for

    ever = everybody(conn)
    each = itertools.chain(
        [first_id(device_id)] if device_id is not None else [],
        [person_id_for(name, ever)],
        (f"{person_id_for(name)}-{n}" for n in itertools.count(2)),
    )
    return next(i for i in each if i not in ever)


def user_of(conn: sqlite3.Connection, device_id: str) -> str | None:
    """The person the phone's statement names, confirmed or withdrawn; None when there is none."""
    row = conn.execute(
        "SELECT person_id FROM stipulations WHERE subject_id = ?", (device_id,)
    ).fetchone()
    return row[0] if row is not None else None


def _used(conn: sqlite3.Connection) -> dict[str, list[str]]:
    """Person id -> the phones whose user they stand confirmed as."""
    out: dict[str, list[str]] = {}
    for person, device in conn.execute(
        "SELECT person_id, subject_id FROM stipulations WHERE status = 'confirmed'"
        " ORDER BY subject_id"
    ):
        out.setdefault(person, []).append(device)
    return out


def _told(
    conn: sqlite3.Connection, device_id: str, name: str, called: Mapping[str, str]
) -> tuple[str, ...]:
    """Whom statements about this phone named so, the last one first, but nobody who is another
    phone's user now."""
    elsewhere = {p for p, devices in _used(conn).items() if device_id not in devices}
    said = [
        s.person_id
        for s in statements(conn)
        if s.device_id == device_id and not s.of_a_removed_file
    ]
    each = dict.fromkeys((user_of(conn, device_id), *reversed(said)))
    return tuple(
        p for p in each if p in called and p not in elsewhere and same_name(called[p], name)
    )


def id_for(
    conn: sqlite3.Connection, device_id: str, name: str, apart_from: Collection[str] | None = None
) -> str:
    """The id of the person of this name who used this phone, when nobody said they are somebody
    the case already has: the last one a statement about this phone named so, unless they are
    another phone's user now, else somebody new. apart_from: the people the examiner said it is
    not. Given, even with nobody in it, it is another person, who is always somebody new."""
    told = _told(conn, device_id, name, everybody(conn)) if apart_from is None else ()
    return told[0] if told else somebody_new(conn, name, device_id)


# ---------------------------------------------------------------- who a name is

ANOTHER = "new"  # the answer that a name is nobody the case has or had


@dataclass(frozen=True)
class Known:
    """Somebody the case has or had, whom a stated name could mean."""

    person_id: str
    name: str
    devices: tuple[str, ...] = ()  # the phones they are stated to have used
    here: str = ""  # confirmed | rejected: the phone's own user, as stated or withdrawn
    before: tuple[str, ...] = ()  # the phones a statement named them for that names them no more
    nth: tuple[int, int] = (1, 1)  # the second of 2, in the order named, who used the same before


def which(one: Known) -> str:
    """ ", the first of 2 of that name": what tells somebody from the others who had their name and
    used the same phone before. "" when there are none."""
    n, of = one.nth
    words = {1: "first", 2: "second", 3: "third"}
    return f", the {words.get(n, f'{n}th')} of {of} of that name" if of > 1 else ""


@dataclass(frozen=True)
class Answer:
    """What to record of a statement (core/review/actions.stipulate_device_owner)."""

    name: str
    person_id: str | None  # None: the person of this name who used this phone, or a new one
    apart_from: tuple[str, ...] | None = None  # another person: whom the examiner was shown


@dataclass(frozen=True)
class Question:
    """Who a name is that is about to be recorded as a phone's user."""

    name: str
    people: tuple[Known, ...]  # whom it could mean, the phone's own user first
    open: bool  # only the examiner can tell; False when the name tells

    def answer(self, chosen: str, shown: Collection[str]) -> Answer | None:
        """What to record for the examiner's answer: a person's id, ANOTHER, or "" for none. None
        while the question stands. An answer counts once everybody the name could mean was
        `shown`. The phone's own user takes the name as it was typed, and anybody else keeps
        theirs."""
        if not chosen:
            return None if self.open else Answer(self.name, None)
        who = next((k for k in self.people if k.person_id == chosen), None)
        if not self.open and who is not None and who.here:  # the name they have already
            return Answer(self.name, chosen)
        if not {k.person_id for k in self.people} <= set(shown):
            return None
        if chosen == ANOTHER:
            return Answer(self.name, None, tuple(shown))
        return Answer(self.name if who.here else who.name, chosen) if who is not None else None


def question(conn: sqlite3.Connection, device_id: str, name: str) -> Question:
    """Whom a name stated for this phone could mean: its user, whoever a statement about it named
    so before, also when they left the case since, and whoever in the case the audit could not tell
    the name from (`aliases.meant_by`). One person may have two phones, and two people one name.

    It is open for a phone that has a user of another name, since a name put right and somebody
    else named in their place read the same. For a phone that has no user it is open when the name
    could mean anybody in the case but the last one it had by that name: that is who the name
    means, unless they are another phone's user now, as they would then have used both."""
    names, used = everybody(conn), _used(conn)
    here: dict[str, str] = {}
    if (user := user_of(conn, device_id)) is not None:
        if device_id in used.get(user, ()):
            here[user] = "confirmed"
        elif user not in used:  # else withdrawn here, and somebody from elsewhere now
            here[user] = "rejected"
    own = next((p for p, status in here.items() if status == "confirmed"), None)
    told = _told(conn, device_id, name, names)
    meant = sorted({p for p, _name, _other in aliases.meant_by(conn, name)})
    could = dict.fromkeys((own, *sorted((*told, *meant), key=lambda p: p not in here)))
    people = [p for p in could if p is not None]
    before = _before(conn, [p for p in people if p not in used and p not in here])

    def known(p: str) -> Known:
        alike = [o for o in before if before[o] == before.get(p) and same_name(names[o], names[p])]
        nth = (alike.index(p) + 1, len(alike)) if alike else (1, 1)
        return Known(p, names[p], tuple(used.get(p, ())), here.get(p, ""), before.get(p, ()), nth)

    return Question(
        name,
        tuple(map(known, people)),
        not (set(meant) <= set(told[:1]) if own is None else same_name(names[own], name)),
    )


def _before(conn: sqlite3.Connection, people: Collection[str]) -> dict[str, tuple[str, ...]]:
    """For people who are no phone's user now, in the order they were named: the phones of this
    case that were said to be theirs, so that the examiner knows them again."""
    out: dict[str, dict[str, None]] = {}
    phones = {d for (d,) in conn.execute("SELECT id FROM devices")} if people else set()
    for s in statements(conn) if people else ():
        if s.person_id in people and s.device_id in phones and not s.of_a_removed_file:
            out.setdefault(s.person_id, {})[s.device_id] = None
    return {person: tuple(sorted(devices)) for person, devices in out.items()}
