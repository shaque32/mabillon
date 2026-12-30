"""The dates that can be a record's own, worked out again from the case (never core/): from 1990
to two days after the day its file was imported. A record with any other date is shown and counted
as one with no time."""

from __future__ import annotations

import sqlite3
from datetime import date, timedelta


class Usable:
    def __init__(self, c: sqlite3.Connection) -> None:
        self.c = c
        cols = {r[1] for r in c.execute("PRAGMA table_info(sources)")}
        self.last: dict[str, str] = {}  # none for a case database without them (the unit tests')
        if "imported_at_utc" in cols:
            for sid, at in c.execute("SELECT id, imported_at_utc FROM sources"):
                self.last[sid] = str(date.fromisoformat(at[:10]) + timedelta(days=2))

    def __call__(self, source: str, ts: str | None) -> str | None:
        """The stored time, None when its day is outside those."""
        return ts if ts and "1990-01-01" <= ts[:10] <= self.last.get(source, "9998") else None

    def of(self, rid: str) -> str | None:
        """A message's or a call's own time."""
        table = "calls" if rid.startswith("call:") else "messages"
        source = "source_id" if self.last else "''"
        sql = f"SELECT {source}, ts_utc FROM {table} WHERE id = ?"  # noqa: S608
        row = self.c.execute(sql, (rid,)).fetchone()
        return self(*row) if row else None
