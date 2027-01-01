"""What a check says of a name that another account, or the contact list alone, has
(eval/fidelity/check_accounts.py `saved_names`), read against the case, true and changed.

The cases and the checks are those of tests/checks/test_saved_names.py."""

from __future__ import annotations

import re
import sqlite3
from pathlib import Path

import pytest

from eval.fidelity.check_statements import Statements
from tests.checks import test_saved_names as saved
from tests.checks.helpers import check


def _read(
    conn: sqlite3.Connection, tmp_path: Path, detail: str, cited: tuple[str, ...] = ()
) -> tuple[list[str], int]:
    """What the tracer finds wrong in a check's words, and how many sentences about names it
    read."""
    path = tmp_path / "case.db"
    path.unlink(missing_ok=True)
    conn.commit()
    out = sqlite3.connect(path)
    # the made-up case's short record ids, written as an import writes them
    out.executescript("\n".join(conn.iterdump()).replace("'m:", "'msg:p1:"))
    out.close()
    detail = re.sub(r"(?<![\w:])m:(?=\w)", "msg:p1:", detail)
    s = Statements(path)
    s.check("C01", detail, "", [re.sub(r"^m:", "msg:p1:", i) for i in cited], {})
    kinds = ("names that another", "records of the other", "names no account")
    kinds += ("records with an account nobody is tied to",)
    said = [x for _, x in s.bad]
    read = sum(n for kind, n in s.read.items() if kind.startswith(kinds))
    s.close()
    return said, read


def _only_the_list(conn: sqlite3.Connection) -> str:
    conn.execute("UPDATE accounts SET display_name = NULL")
    return check(conn, "same_account", handles=[saved.NAME, "Marc"], channels=["WhatsApp"]).detail


def test_a_name_on_a_second_account_reads_clean(tmp_path) -> None:
    conn = saved.case(that_day=("one", "two"))
    r = saved.count(conn)
    assert "-> also tel" in r.detail
    assert _read(conn, tmp_path, r.detail, r.record_ids) == ([], 2)


@pytest.mark.parametrize(
    ("true", "false"),
    [
        ("also tel +19195550103", "also tel +19195550104"),  # no such account
        ("also tel +19195550103", "also tel +12125550100"),  # not the number the contact holds
        (f'"{saved.NAME}" ->', '"Marc Garage" ->'),  # another name
        ("(saved contact contact:p1:7)", "(saved contact contact:p1:8)"),
        ("(saved contact contact:p1:7)", "(account name in p1)"),
        ("m:s1, m:s2", "m:s1, m:in"),  # a record of the account already read
    ],
)
def test_the_same_line_changed_does_not(tmp_path, true, false) -> None:
    conn = saved.case(that_day=("one", "two"))
    r = saved.count(conn)
    assert true in r.detail
    assert _read(conn, tmp_path, r.detail.replace(true, false), r.record_ids)[0]


def test_a_name_only_the_contact_list_has(tmp_path) -> None:
    conn = saved.case("(919) 555-0177")
    detail = _only_the_list(conn)
    line = f'"{saved.NAME}" matched no account, thread or sender. Only the contact list has it: '
    assert f"{line}{saved.CONTACT} ((919) 555-0177)" in detail
    assert _read(conn, tmp_path, detail) == ([], 2)
    for true, false in (("555-0177", "555-0178"), ("contact:p1:7", "contact:p1:8")):
        assert _read(conn, tmp_path, detail.replace(true, false))[0]
    nobody = detail.replace(f"{line}{saved.CONTACT} ((919) 555-0177)", "")
    nobody += f' "{saved.NAME}" matched no account, thread, sender or contact.'
    assert _read(conn, tmp_path, nobody)[0]


def test_a_name_an_account_shows_is_not_said_to_match_none(tmp_path) -> None:
    conn = saved.case("(919) 555-0177")
    line = f'"{saved.NAME}" matched no account, thread or sender. Only the contact list has it: '
    assert _read(conn, tmp_path, f"{line}{saved.CONTACT} ((919) 555-0177).")[0]
