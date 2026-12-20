"""Two connections appending to the audit log at once never take the same seq."""

from __future__ import annotations

import threading
from datetime import UTC, datetime

from core.db import apply_schema, connect
from core.review import audit_log


def test_concurrent_appends_keep_the_chain(tmp_path):
    db = tmp_path / "case.db"
    conn = connect(db)
    apply_schema(conn)
    conn.execute("PRAGMA journal_mode = WAL")
    conn.commit()
    errors: list[BaseException] = []

    def writer(name: str) -> None:
        c = connect(db)
        try:
            for i in range(40):
                with c:
                    audit_log.append(c, datetime.now(UTC), name, "test.view", {"i": i})
        except BaseException as err:  # noqa: BLE001
            errors.append(err)
        finally:
            c.close()

    threads = [threading.Thread(target=writer, args=(f"expert:{n}",)) for n in "ab"]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert not errors, errors
    assert conn.execute("SELECT COUNT(*) FROM audit_log").fetchone()[0] == 80
    assert audit_log.verify_chain(conn)


def test_an_entry_time_is_always_written_in_utc(tmp_path):
    # an importer's clock in another zone stored "-05:00", which verify-bundle fails as a time
    # Mabillon does not write (review of #299)
    from datetime import timedelta, timezone

    conn = connect(tmp_path / "case.db")
    apply_schema(conn)
    with conn:
        audit_log.append(
            conn, datetime(2026, 1, 1, 7, tzinfo=timezone(timedelta(hours=-5))), "x", "t", {}
        )
        audit_log.append(conn, datetime(2026, 1, 1, 12), "x", "t", {})  # naive: read as UTC
    times = [r[0] for r in conn.execute("SELECT at_utc FROM audit_log ORDER BY seq")]
    assert times == ["2026-01-01T12:00:00Z", "2026-01-01T12:00:00Z"]
    assert audit_log.verify_chain(conn)
