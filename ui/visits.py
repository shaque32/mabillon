"""One examiner's activity counted the way people work, for Examiner activity (/activity).

core/review/activity.py reads the trail from the audit log and says how long each page was open.
Its CSV and the report's table list or count page views, everyone's together. This module adds the
same steps up for one person at a time: pages of one claim opened one after the other are one
visit (a decision reloads the claim, and that is not another visit), and each page's time, each
claim opened and each decision goes to the day it falls on, by this computer's clock.

The time rule is activity's own, so the totals agree with the CSV: a stretch longer than
activity.IDLE and a page whose end is not known are left out of the time, and kept here so the
page can say so. Nothing is stored, and neither the CSV nor the report reads this module.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date, datetime

from core.audit import near_miss, testability
from core.review import activity
from ui.records import UNREAD

CLAIM = "/claim"
RECORD = "/evidence"  # one record of a claim, on a page of its own
HERE = "/activity"
NEAR_MISS = frozenset({near_miss.CONFIRM_ACTION, near_miss.OPEN_ACTION})
# What an examiner decides in a review: a record, a verdict, a near miss, a check the AI proposed,
# or whether an account is a person's. Setting the case up (files, claims, who used each phone) is
# not one.
DECISIONS = frozenset(
    {
        "evidence.decide",
        "verdict.confirm",
        "verdict.override",
        testability.ACCEPT_ACTION,
        testability.REJECT_ACTION,
        testability.CONFIRM_ACTION,
        *NEAR_MISS,
        "identity.decide",
        "identity.link",
    }
)


def local(at_utc: str) -> datetime | None:
    """A stored time on this computer's clock; None when it is not a time."""
    try:
        return datetime.fromisoformat(at_utc.replace("Z", "+00:00")).astimezone()
    except UNREAD:
        return None


def steps(conn: sqlite3.Connection) -> list[activity.Step]:
    """activity.steps(), with one answer on a near miss as one step. The log holds an entry for
    every part of the claim the answer is about, all of one time (core/review/actions.py)."""
    out: list[activity.Step] = []
    for s in activity.steps(conn):
        if s.action in NEAR_MISS and out:
            last = out[-1]
            same = (last.action, last.actor, last.claim_id, last.at_utc)
            if same == (s.action, s.actor, s.claim_id, s.at_utc):
                continue
        out.append(s)
    return out


def is_decision(s: activity.Step) -> bool:
    """A decision the examiner made. An audit that uses an accepted check logs the acceptance
    again in the examiner's name (core/pipeline.py): only the one made on a page counts."""
    if s.action == testability.ACCEPT_ACTION:
        return "via" in s.payload
    return s.action in DECISIONS


@dataclass(frozen=True)
class Stretch:
    """A page open longer than activity.IDLE: it may include time away, so it is not counted."""

    seconds: float
    at: datetime | None
    page: str
    claim_id: str | None


@dataclass
class OnClaim:
    """What one person did on one claim."""

    claim_id: str
    visits: list[datetime] = field(default_factory=list)  # when each visit to its page began
    days: set[date] = field(default_factory=set)  # when any of its pages was opened
    seconds: float = 0.0  # on its page and its records' own pages
    timed: int = 0  # the pages that time adds up
    away: list[Stretch] = field(default_factory=list)
    untimed: int = 0  # pages whose end is not known
    records: dict[str, datetime | None] = field(default_factory=dict)  # opened on their own page
    listed: set[str] = field(default_factory=set)  # evidence its page linked to
    listed_capped: bool = False  # a page listed more than the log keeps: `listed` is a floor
    decisions: list[activity.Step] = field(default_factory=list)
    other: list[activity.Step] = field(default_factory=list)  # added, reworded, flagged, ...


@dataclass
class Day:
    date: date
    claims: set[str] = field(default_factory=set)  # opened that day
    seconds: float = 0.0
    timed: int = 0
    away: int = 0
    untimed: int = 0
    decisions: int = 0


@dataclass
class Work:
    """What one person did in the case."""

    actor: str
    days: list[Day]  # newest first
    claims: dict[str, OnClaim]
    seconds: float  # every page's counted time
    elsewhere: float  # the part of it on pages that are not a claim's
    timed: int
    away: list[Stretch]  # in the order they happened
    untimed: int
    views: int
    sessions: int
    decisions: int
    first: datetime | None  # the first and the last page opened
    last: datetime | None

    @property
    def opened(self) -> set[str]:
        """The claims whose page this person opened."""
        return {cid for cid, on in self.claims.items() if on.visits}


def _on_screen(trail: Sequence[activity.Step]) -> int | None:
    """The entry of the activity page now on screen, which is logged before it is drawn: it is
    still open, so it is neither a page with no known end nor work on any day."""
    last = next((s for s in reversed(trail) if s.is_view), None)
    return last.seq if last is not None and last.payload.get("page") == HERE else None


def people(trail: Sequence[activity.Step]) -> dict[str, int]:
    """Everyone in the trail, in the order they first appear, with how many pages each opened
    (none, for a person who only used the command line or a script)."""
    here = _on_screen(trail)
    out: dict[str, int] = {}
    for s in trail:
        out[s.actor] = out.get(s.actor, 0) + (s.is_view and s.seq != here)
    return out


def work(trail: Sequence[activity.Step], actor: str) -> Work:
    """One person's steps, added up. trail: steps(), all of it, because another person at the
    same screen ends a visit."""
    here = _on_screen(trail)
    days: dict[date, Day] = {}
    claims: dict[str, OnClaim] = {}
    w = Work(actor, [], claims, 0.0, 0.0, 0, [], 0, 0, 0, 0, None, None)
    sessions: set[str] = set()
    # the claim each screen session is on, and whose visit that is
    visiting: dict[str, tuple[str, str]] = {}
    for s in trail:
        at = local(s.at_utc)
        session = str(s.payload.get("session"))
        page = str(s.payload.get("page")) if s.is_view else ""
        cid = s.claim_id if not s.is_view or page in (CLAIM, RECORD) else None
        before = visiting.get(session)
        if s.is_view:
            # a record's own page keeps the claim's visit going, and starts none
            if cid is not None and (page == CLAIM or before == (s.actor, cid)):
                visiting[session] = (s.actor, cid)
            else:
                visiting.pop(session, None)
        if s.actor != actor or s.seq == here:
            continue
        on = claims.setdefault(cid, OnClaim(cid)) if cid is not None else None
        today = days.setdefault(at.date(), Day(at.date())) if at is not None else None
        if not s.is_view:
            decided = is_decision(s)
            if on is not None:
                (on.decisions if decided else on.other).append(s)
            w.decisions += decided
            if today is not None:
                today.decisions += decided
            continue
        w.views += 1
        sessions.add(session)
        w.first, w.last = w.first or at, at or w.last
        if on is not None and at is not None:
            on.days.add(at.date())
        if on is not None and page == CLAIM:
            if before != (s.actor, on.claim_id) and at is not None:
                on.visits.append(at)
            on.listed.update(x for x in s.payload.get("listed", []) if isinstance(x, str))
            on.listed_capped |= bool(s.payload.get("listed_left_out"))
            if today is not None:
                today.claims.add(on.claim_id)
        elif on is not None and s.evidence_id is not None:
            on.records.setdefault(s.evidence_id, at)
        parts = [x for x in (w, today, on) if x is not None]
        if s.away:
            stretch = Stretch(s.seconds or 0.0, at, page, cid)
            w.away.append(stretch)
            if on is not None:
                on.away.append(stretch)
            if today is not None:
                today.away += 1
        elif s.seconds is None:
            for x in parts:
                x.untimed += 1
        else:
            for x in parts:
                x.seconds += s.seconds
                x.timed += 1
            if on is None:
                w.elsewhere += s.seconds
    w.sessions = len(sessions)
    # a day that holds only set-up steps from the command line is no day of review
    w.days = sorted(
        (d for d in days.values() if d.timed or d.away or d.untimed or d.decisions),
        key=lambda d: d.date,
        reverse=True,
    )
    return w


def shares(total: float, parts: Sequence[float]) -> list[tuple[int, int]]:
    """Each part of a total in the unit activity.duration() says that total in (whole minutes
    from an hour on, else seconds), as (how many, seconds in one), so the parts add up to what
    the total says. Each is rounded down, and what that leaves goes to the parts cut the most."""
    whole = int(round(total))
    unit = 60 if whole >= 3600 else 1
    exact = [p / unit for p in parts]
    out = [int(x) for x in exact]
    left = whole // unit - sum(out)
    for i in sorted(range(len(out)), key=lambda i: out[i] - exact[i])[: max(left, 0)]:
        out[i] += 1
    return [(n, unit) for n in out]
