"""Which stored times say when a record was made.

A phone or an app writes an impossible date where it has none: year 1, 1970, 9999. A date before
1990, or later than two days after the day its file was imported, is no usable time. The record
is kept and listed with the time as the file writes it, and it counts in no pace, span or
coverage. The checks read it as they read a record with no time: it may belong to any range.

One rule, here, for every part that reads a record's time.
"""

from __future__ import annotations

import sqlite3
from datetime import UTC, datetime, timedelta

FIRST = datetime(1990, 1, 1, tzinfo=UTC)
DAYS_AFTER_IMPORT = 2


def _after_last(imported_at: datetime) -> datetime:
    """The first moment past the last day a record of this import can have."""
    day = imported_at.astimezone(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
    return day + timedelta(days=DAYS_AFTER_IMPORT + 1)


def usable_time(at: datetime | None, imported_at: datetime) -> datetime | None:
    """A record's time, or None when the date is outside 1990 to the day its file was imported
    plus two days. Both are aware."""
    return at if at is not None and FIRST <= at < _after_last(imported_at) else None


class UsableTimes:
    """usable_time for every file of a case, its import times read once."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._after_last = {
            sid: _after_last(datetime.fromisoformat(at))
            for sid, at in conn.execute("SELECT id, imported_at_utc FROM sources")
        }

    def __call__(self, source_id: str, at: datetime | None) -> datetime | None:
        """A record's stored time, or None when it is no usable one."""
        return at if at is not None and FIRST <= at < self._after_last[source_id] else None


def usable_sql(time: str, imported: str) -> str:
    """The same rule in SQL, for a column of stored times and its file's imported_at_utc. Both are
    text with the date first, so they compare as text."""
    after_last = f"date({imported}, '+{DAYS_AFTER_IMPORT + 1} days')"
    return f"({time} >= '{FIRST:%Y-%m-%d}' AND {time} < {after_last})"


def unusable_records(conn: sqlite3.Connection, source_id: str) -> dict[str, list[str]]:
    """Where a file's messages and calls stand whose stored time is no usable one: the locators,
    by table. One with no stored time at all is not among them."""
    return {
        table: [
            where
            for (where,) in conn.execute(
                f"SELECT r.locator FROM {table} r JOIN sources s ON s.id = r.source_id"  # noqa: S608
                " WHERE r.source_id = ? AND r.ts_utc IS NOT NULL"
                f" AND NOT {usable_sql('r.ts_utc', 's.imported_at_utc')} ORDER BY r.rowid",
                (source_id,),
            )
        ]
        for table in ("messages", "calls")
    }


def usable_or_null(time: str, imported: str) -> str:
    """The stored time in SQL, NULL when it is no usable one."""
    return f"CASE WHEN {usable_sql(time, imported)} THEN {time} END"
