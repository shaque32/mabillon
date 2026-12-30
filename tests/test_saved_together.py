"""What one press of a button records is recorded whole or not at all (core/db.py together).

Each form here records more than one thing: who used two phones, what the document calls them, a
paragraph's claims, a corrected exhibit in place of the old one, a new person with the accounts
that carry the name, and where the AI runs with its key. Each is refused at every one of its writes
in turn, as a busy case database refuses one, and has to leave the case as it was: the screen says
that nothing was recorded. Sent again, all of it is there. Synthetic case01."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest

from core import db
from core.casework.cases import _logged
from core.contracts import ExcerptSplit
from core.db import connect, together
from core.llm import cloud
from core.restore.store import add_exhibit, load_exhibits
from core.review import audit_log
from core.review.device_names import logged_names
from tests.test_setup_page import (  # noqa: F401 - fixtures
    KEY,
    _three,
    app,
    conn,
    inputs,
    made,
    paragraph,
    statuses,
)
from tests.test_start_case import post
from ui.app import App

BUSY = "the case database was busy (database is locked). Try again."


class Busy:
    """The audit log, which refuses one of the entries it is asked to write."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.refuses = self.written = 0
        append = audit_log.append

        def one(*args, **kwargs):  # noqa: ANN002, ANN003, ANN202
            self.written += 1
            if self.written == self.refuses:
                raise sqlite3.OperationalError("database is locked")
            return append(*args, **kwargs)

        monkeypatch.setattr(audit_log, "append", one)


def whole(app: App, conn: sqlite3.Connection, busy: Busy, path: str, form: dict[str, str]) -> int:  # noqa: F811
    """Send a form until nothing refuses it: once per entry it writes, each time one entry later.
    Returns how many entries it wrote when it went through."""
    before = list(conn.iterdump())
    for busy.refuses in range(1, 20):
        busy.written = 0
        app.flash = None
        assert post(app, path, **form).status == 303
        assert app.flash is not None
        said, wrong = app.flash
        if not wrong:
            busy.refuses = 0
            assert list(conn.iterdump()) != before
            return busy.written
        assert said.endswith(BUSY), said
        assert list(conn.iterdump()) == before, f"half recorded at entry {busy.refuses}"
    raise AssertionError("it was refused every time")


@pytest.fixture
def busy(monkeypatch) -> Busy:
    return Busy(monkeypatch)


def test_who_used_two_phones(app, conn, busy):  # noqa: F811
    form = {"person.dev:item1": "Daniel Petrov", "person.dev:item2": "Marcus Reyes"}
    assert whole(app, conn, busy, "/stipulate", form) >= 2
    used = conn.execute("SELECT subject_id, statement FROM stipulations ORDER BY id").fetchall()
    assert [device for device, _ in used] == ["dev:item1", "dev:item2"]
    assert used[0][1].startswith("Daniel Petrov") and used[1][1].startswith("Marcus Reyes")


def test_a_name_taken_by_one_phone_leaves_the_other_as_it_was(app, conn, busy):  # noqa: F811
    form = {"names.dev:item1": "the RED PHONE", "names.dev:item2": "the BLUE PHONE"}
    assert whole(app, conn, busy, "/device/names", form) == 2
    assert logged_names(conn) == {"dev:item1": ["the RED PHONE"], "dev:item2": ["the BLUE PHONE"]}
    # refused for the second phone, the first keeps the name it had
    clash = {"names.dev:item1": "the GREEN PHONE", "names.dev:item2": "the green phone"}
    post(app, "/device/names", **clash)
    said, wrong = app.flash
    assert wrong and "already names" in said and said.endswith("Nothing was saved")
    assert logged_names(conn) == {"dev:item1": ["the RED PHONE"], "dev:item2": ["the BLUE PHONE"]}


def test_a_paragraphs_claims(app, conn, busy):  # noqa: F811
    (one, two, three), first, _ = _three(conn)
    form = {"paragraph": paragraph(conn, first), "claims": f"{one},{two}"}
    assert whole(app, conn, busy, "/claims/accept", form) == 2
    assert statuses(conn) == {one: "accepted", two: "accepted", three: "proposed"}


def test_a_corrected_exhibit_takes_the_place_of_the_old_one(app, conn, busy):  # noqa: F811
    old = add_exhibit(
        conn, "Exhibit 6", "need 2 moar by friday", ExcerptSplit.LINE, "expert:Test Expert"
    )
    form = {"id": old.id, "label": "Exhibit 6", "text": "need 2 more by friday"}
    assert whole(app, conn, busy, "/exhibit/correct", form) == 3  # added, searched, removed
    assert [x.text for x in load_exhibits(conn)] == ["need 2 more by friday"]


def test_a_new_person_comes_with_the_accounts_that_carry_the_name(app, conn, busy):  # noqa: F811
    name = conn.execute(
        "SELECT name FROM contacts WHERE name LIKE '% %' ORDER BY id LIMIT 1"
    ).fetchone()[0]
    assert whole(app, conn, busy, "/person/add", {"name": name, "who": "new"}) == 2
    assert conn.execute("SELECT COUNT(*) FROM identity_links").fetchone()[0] >= 1


# ---------------------------------------------------------------- where the AI runs, with its key


def test_a_case_that_cannot_take_the_choice_leaves_no_key_behind(app, conn, busy):  # noqa: F811
    form = {"mode": "fast", "allowed": "1", "api_key": KEY, "scope": "computer"}
    before = list(conn.iterdump())
    busy.refuses = 1
    post(app, "/cloud/case", **form)
    assert app.flash[1] and app.flash[0].endswith(BUSY)
    assert list(conn.iterdump()) == before and not Path(app.cloud_config).exists()
    busy.refuses = 0
    post(app, "/cloud/case", **form)
    assert not app.flash[1], app.flash
    assert json.loads(Path(app.cloud_config).read_text(encoding="utf-8"))["api_key"] == KEY


def test_a_key_that_cannot_be_saved_leaves_the_choice_as_it_was(app, conn, monkeypatch):  # noqa: F811
    def full(*_a: object, **_k: object) -> None:
        raise cloud.CloudConfigError("could not save the key")

    monkeypatch.setattr(cloud, "save_key", full)
    before = list(conn.iterdump())
    post(app, "/cloud/case", mode="fast", allowed="1", api_key=KEY)
    assert app.flash[1] and "could not save the key" in app.flash[0]
    assert list(conn.iterdump()) == before


# ---------------------------------------------------------------- the transaction itself


@pytest.fixture
def small(tmp_path) -> Path:
    path = tmp_path / "small.db"
    with connect(path) as c:
        c.execute("CREATE TABLE t (n INTEGER)")
    c.close()
    return path


def _add(conn: sqlite3.Connection, n: int) -> None:  # noqa: F811
    with conn:
        conn.execute("INSERT INTO t VALUES (?)", (n,))


def _all(path: Path) -> list[int]:
    c = connect(path)
    try:
        return [n for (n,) in c.execute("SELECT n FROM t ORDER BY n")]
    finally:
        c.close()


def test_writes_made_together_are_seen_together(small):
    c = connect(small)
    with together(c) as one:
        _add(one, 1)
        one.commit()  # nor does this end it
        with together(one) as inner:
            _add(inner, 2)
        assert _all(small) == []
    assert _all(small) == [1, 2]
    with pytest.raises(ValueError, match="stop"), together(c) as one:
        _add(one, 3)
        raise ValueError("stop")
    assert _all(small) == [1, 2] and not c.in_transaction
    c.close()


def test_a_busy_case_is_refused_before_anything_is_done(small):
    first, second = connect(small), connect(small)
    second.execute("PRAGMA busy_timeout = 0")
    first.execute("BEGIN IMMEDIATE")
    with pytest.raises(db.OperationalError), together(second):
        raise AssertionError("nothing inside may run")
    first.rollback()
    first.close()
    second.close()


def test_an_entry_of_its_own_is_part_of_what_is_recorded_together(conn):  # noqa: F811
    """core/casework/cases.py `_logged` commits what came before it, except inside this."""
    from datetime import UTC, datetime

    n = "SELECT COUNT(*) FROM audit_log"
    before = conn.execute(n).fetchone()[0]
    with pytest.raises(ValueError, match="stop"), together(conn) as one:
        _logged(one, datetime.now(UTC), "expert:Test Expert", "test.entry", {})
        raise ValueError("stop")
    assert conn.execute(n).fetchone()[0] == before
    _logged(conn, datetime.now(UTC), "expert:Test Expert", "test.entry", {})
    assert conn.execute(n).fetchone()[0] == before + 1 and not conn.in_transaction
