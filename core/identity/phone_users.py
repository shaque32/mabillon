"""Who used each phone, as the audit log holds it, and which person a stated name is.

An expert states who used a phone (core/review/actions.stipulate_device_owner). The accounts they
confirm for that person, the person's other names and the decisions on records about them all hang
on the person's id. So an id stands for one person and is never given to another: not when the
phone's user is corrected, and not once the person has left the case. Two phones of one person
share an id when the examiner says so; a name alone joins nobody (`question` finds whom to ask
about, for the screen and the command line).

The first user stated for a phone gets the phone's own id (`first_id`), and anybody after them one
made from their name. A log entry names the id since bundle 1.7.0. An entry without one is older:
each phone then had a single id, whoever used it."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Collection, Iterable, Iterator, Mapping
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


def new_id(name: str, taken: Iterable[str]) -> str:
    """An id made from the name, which none of `taken` is."""
    from core.identity.links import person_id_for

    taken = set(taken)
    first = person_id_for(name, taken)
    each = (f"{person_id_for(name)}-{n}" for n in range(2, len(taken) + 3))
    return first if first not in taken else next(i for i in each if i not in taken)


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


def _called(conn: sqlite3.Connection) -> dict[str, str]:
    """Everybody the case or its log names, by id."""
    return names_given(conn) | dict(conn.execute("SELECT id, name FROM persons"))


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
    conn: sqlite3.Connection, device_id: str, name: str, apart_from: Collection[str] = ()
) -> str:
    """The id of the person of this name who used this phone, when nobody said they are somebody
    the case already has: their own, if a statement about this phone gave them that name before
    and they are no other phone's user now, else one that never stood for anybody. apart_from:
    people the examiner said it is not."""
    called = _called(conn)
    if before := [p for p in _told(conn, device_id, name, called) if p not in apart_from]:
        return before[0]
    first = first_id(device_id)
    return first if first not in called else new_id(name, called)


# ---------------------------------------------------------------- who a name is

ANOTHER = "new"  # the answer that a name is nobody the examiner was shown


@dataclass(frozen=True)
class Known:
    """Somebody the case already has, whom a stated name could mean."""

    person_id: str
    name: str
    devices: tuple[str, ...] = ()  # the phones they are stated to have used
    here: str = ""  # confirmed | rejected: the phone's own user, as stated or withdrawn
    before: tuple[str, ...] = ()  # the phones a statement named them for that names them no more


@dataclass(frozen=True)
class Answer:
    """What to record of a statement (core/review/actions.stipulate_device_owner)."""

    name: str
    person_id: str | None  # None: the person of this name who used this phone, or a new one
    apart_from: tuple[str, ...] = ()


@dataclass(frozen=True)
class Question:
    """Who a name is that is about to be recorded as a phone's user."""

    name: str
    people: tuple[Known, ...]  # whom it could mean, the phone's own user first
    open: bool  # only the examiner can tell; False when the name tells
    told: tuple[str, ...] = ()  # where nobody is asked about: whom the name tells (_told)

    def answer(self, chosen: str, shown: Collection[str]) -> Answer | None:
        """What to record for the examiner's answer: a person's id, ANOTHER, or "" for none. None
        while the question stands. An answer counts once everybody the name could mean was
        `shown`. The phone's own user takes the name as it was typed, and somebody from
        elsewhere in the case keeps theirs. Where the name tells and nobody is asked about, an
        answer given all the same is about those it tells of."""
        if not chosen:
            return None if self.open else Answer(self.name, None)
        if chosen in self.told:
            return Answer(self.name, None, self.told[: self.told.index(chosen)])
        who = next((k for k in self.people if k.person_id == chosen), None)
        if not self.open and who is not None and who.here:  # the name they have already
            return Answer(self.name, chosen)
        if not {k.person_id for k in self.people} <= set(shown):
            return None
        if chosen == ANOTHER:
            return Answer(self.name, None, tuple(dict.fromkeys((*shown, *self.told))))
        return Answer(self.name if who.here else who.name, chosen) if who is not None else None


def question(conn: sqlite3.Connection, device_id: str, name: str) -> Question:
    """Whom a name stated for this phone could mean. It is open for a phone that has a user of
    another name, since a name put right and somebody else named in their place read the same. It
    is open too when the name could mean somebody in the case, whom the audit could not tell it
    from (`aliases.meant_by`): one person may have two phones, and two people one name. Somebody of
    the same name whom a statement about this phone named before is not asked about, as that is who
    the name means, unless they are another phone's user now: they would then have used both."""
    names = dict(conn.execute("SELECT id, name FROM persons ORDER BY id"))
    used = _used(conn)
    here: dict[str, str] = {}
    if (user := user_of(conn, device_id)) is not None:
        if device_id in used.get(user, ()):
            here[user] = "confirmed"
        elif user not in used:  # else withdrawn here, and somebody from elsewhere now
            here[user] = "rejected"
    own = next((p for p, status in here.items() if status == "confirmed"), None)
    others = {p for p, _name, _other in aliases.meant_by(conn, name)} - {own}
    told = _told(conn, device_id, name, _called(conn))
    if others == set(told[:1]):
        others = set()
    could = ([own] if own is not None else []) + sorted(others, key=lambda p: (p not in here, p))
    before = _before(conn, [p for p in could if p not in used and p not in here])
    return Question(
        name,
        tuple(
            Known(p, names[p], tuple(used.get(p, ())), here.get(p, ""), before.get(p, ()))
            for p in could
        ),
        bool(others) if own is None else not same_name(names[own], name),
        told if own is None and not others else (),
    )


def _before(conn: sqlite3.Connection, people: Collection[str]) -> dict[str, tuple[str, ...]]:
    """For people who are no phone's user now: the phones of this case that were said to be
    theirs, so that the examiner knows them again."""
    out: dict[str, dict[str, None]] = {}
    phones = {d for (d,) in conn.execute("SELECT id FROM devices")} if people else set()
    for s in statements(conn) if people else ():
        if s.person_id in people and s.device_id in phones and not s.of_a_removed_file:
            out.setdefault(s.person_id, {})[s.device_id] = None
    return {person: tuple(sorted(devices)) for person, devices in out.items()}
