"""The exact counts of the synthetic cases that a number nobody is tied to now holds open (count
1.6.14, `untied_rows`). The drafted keys keep the true answer, so the tests that compare a run with
them name these claims here: each stays unproven until an expert says whose the numbers are."""

import sqlite3

from core.audit.checks import CHECKS
from core.audit.checks._common import case_data, tied_people
from core.contracts import Assumption, CheckResult
from tests.checks.helpers import someone_elses

WAITS = {
    "case03": {"C02"},
    "case04": {"C25", "C26", "C28"},
    "case05": {"C28"},
    "case06": {"C26", "C28"},
}


def once_the_numbers_are_tied(
    claim: str, waits: set[str], result: CheckResult, a: Assumption, conn: sqlite3.Connection
) -> CheckResult:
    """The check's own result. For a count in `waits`: it is open for that one reason, and this is
    its result once an expert has said that the numbers it names are a third person's."""
    if claim not in waits or result.check_name != "count":
        return result
    assert result.outcome.value == "inconclusive", (claim, result.detail)
    assert "No confirmed link says who used" in result.detail, claim
    conn.execute("SAVEPOINT tied")
    try:
        someone_elses(conn, *loose_accounts(result, conn))
        return CHECKS[result.check_name].run(a, conn)
    finally:
        conn.execute("ROLLBACK TO tied")
        conn.execute("RELEASE tied")


def loose_accounts(result: CheckResult, conn: sqlite3.Connection) -> list[str]:
    """The accounts on the messages a result cites that no confirmed fact ties to anyone."""
    data = case_data(conn)
    tied = tied_people(data)
    marks = ",".join("?" * len(result.record_ids))
    rows = conn.execute(
        f"SELECT m.sender_account_id, r.account_id FROM messages m JOIN message_recipients r"
        f" ON r.message_id = m.id WHERE m.id IN ({marks})",
        result.record_ids,
    )
    loose = {x for row in rows for x in row if x and not tied.get(data.accounts[x].key)}
    assert loose, result.detail
    return sorted(loose)
