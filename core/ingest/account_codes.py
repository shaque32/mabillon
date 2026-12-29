"""The accounts an import lists by record, written as short codes.

An account id holds the account's identifier, a phone number for one. The import's coverage record
and its copy in the audit log go into every bundle whole, whatever records the bundle ships, so they
name an account by the start of the SHA-256 of its id, just long enough to tell it from the other
accounts of its source, so many numbers share each code. That keeps a number from a reader who has
none in mind; one who suspects a number, or finds it in the bundle, can still see that it fits. The
accounts table turns a code back.
"""

from __future__ import annotations

import sqlite3
from bisect import bisect_left
from collections.abc import Callable, Iterable
from hashlib import sha256


def _digests(conn: sqlite3.Connection, source_id: str) -> list[tuple[str, str]]:
    ids = conn.execute("SELECT id FROM accounts WHERE source_id = ?", (source_id,))
    return sorted((sha256(i.encode()).hexdigest(), i) for (i,) in ids)


def encoder(conn: sqlite3.Connection, source_id: str) -> Callable[[Iterable[str]], list[str]]:
    """Account ids of the source as codes, sorted. For use once its last account is stored."""
    digests = _digests(conn, source_id)

    def code(account_id: str) -> str:
        mine = sha256(account_id.encode()).hexdigest()
        n = bisect_left(digests, (mine, account_id))
        beside = [d for d, i in digests[max(n - 1, 0) : n + 2] if i != account_id]
        return next(
            mine[:size]
            for size in range(1, len(mine) + 1)
            if not any(d.startswith(mine[:size]) for d in beside)
        )

    return lambda ids: sorted(code(i) for i in ids)


def decoder(conn: sqlite3.Connection, source_id: str) -> Callable[[Iterable[str]], set[str]]:
    """The accounts of the source its codes stand for. A code that fits two, one of them stored
    after the import, gives both, and one that fits none (a damaged case) stands as itself, an
    account the case does not hold: whoever reads the list then leaves more open, never less."""
    digests = _digests(conn, source_id)

    def accounts(codes: Iterable[str]) -> set[str]:
        found = set()
        for code in codes:
            n = bisect_left(digests, (code, ""))
            if n == len(digests) or not digests[n][0].startswith(code):
                found.add(code)
            while n < len(digests) and digests[n][0].startswith(code):
                found.add(digests[n][1])
                n += 1
        return found

    return accounts
