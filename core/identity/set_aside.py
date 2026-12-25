"""Names the claims print that the expert set aside, so they are no longer asked about.

Code finds the names a claim prints by their capitals (core/identity/links.py unplaced_names), so
it also finds words that name nobody ("TARGET PHONE") and people the audit cannot tell from one
already in the case ("VIKTOR PETROV" beside "Daniel Petrov"). The expert says so once. It ties
nothing to anyone and no check reads it: the name only leaves the list of names to place, and
code never looks for its accounts, because it looks for the case's people alone.

The audit log is the record, as it is for the names of a phone (core/review/device_names.py): the
newest entry for a name says whether it is set aside. A name that is given to a person later is
that person's, whatever an entry here says.
"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass

from core.identity import aliases
from core.review import audit_log
from core.review.actions import Clock, ReviewError, _expert, _now

ASIDE_ACTION = "name.set_aside"
BACK_ACTION = "name.take_back"
NOBODY = "not a person"  # words the document capitalizes, such as TARGET PHONE
ALIKE = "someone else the audit could not tell apart"


@dataclass(frozen=True)
class SetAside:
    name: str
    why: str  # NOBODY or ALIKE
    actor: str
    at_utc: str


def names(conn: sqlite3.Connection) -> dict[str, SetAside]:
    """The names set aside now, by aliases.key, the newest entry of each deciding."""
    out: dict[str, SetAside] = {}
    for actor, at, action, payload in conn.execute(
        "SELECT actor, at_utc, action, payload_json FROM audit_log WHERE action IN (?, ?)"
        " ORDER BY seq",
        (ASIDE_ACTION, BACK_ACTION),
    ):
        said = json.loads(payload)
        name = str(said.get("name", ""))
        if action == ASIDE_ACTION:
            out[aliases.key(name)] = SetAside(name, str(said.get("why", NOBODY)), actor, at)
        else:
            out.pop(aliases.key(name), None)
    return out


def set_aside(
    conn: sqlite3.Connection, name: str, why: str, actor: str, clock: Clock | None = None
) -> str:
    """The expert says a name in the claims is nobody to place (NOBODY, ALIKE). Returns the name
    as recorded."""
    from core.identity.links import load_persons, resolves  # links reads this module

    _expert(actor)
    name = " ".join(name.split())
    if not aliases.key(name) or len(name) > aliases.MAX_LEN:
        raise ReviewError(
            f"enter the name as the document writes it (up to {aliases.MAX_LEN} characters)"
        )
    if why not in (NOBODY, ALIKE):
        raise ReviewError("say whether the name is not a person, or someone else")
    if resolves(load_persons(conn), name):
        raise ReviewError(f"{name} is a person on this page already")
    _record(conn, ASIDE_ACTION, {"name": name, "why": why}, actor, clock)
    return name


def take_back(conn: sqlite3.Connection, name: str, actor: str, clock: Clock | None = None) -> str:
    """The expert puts a name back among the names to place. Returns it as it was recorded."""
    _expert(actor)
    was = names(conn).get(aliases.key(name))
    if was is None:
        raise ReviewError(f"{' '.join(name.split())} is not set aside")
    _record(conn, BACK_ACTION, {"name": was.name}, actor, clock)
    return was.name


def _record(
    conn: sqlite3.Connection, action: str, payload: dict, actor: str, clock: Clock | None
) -> None:
    now = _now(clock)
    with conn:
        audit_log.append(conn, now, actor, action, payload)
