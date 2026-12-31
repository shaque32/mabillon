"""What a removed file leaves: nothing kept in memory about it is read for the file that takes its
place, and its rows are wiped. All data is synthetic."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

import core.db
from core import pipeline
from core.bundle.verify import failed, verify_bundle
from core.casework import backup, cases, remove
from core.casework.remove import ACTION, WIPED
from core.contracts import GoldClaim
from core.db import connect
from core.ingest.cellebrite_excel import CellebriteExcelImporter
from core.report.fmt import e
from core.review import audit_log
from core.review.audit_log import append as log
from core.selection.audit import _index
from eval import run_pipeline as rp
from eval.run_eval import load_jsonl
from tests.test_bundle import _export
from tests.test_import_dead_ends import HOST, post, send
from tests.test_report_consistency import START
from ui.app import App, Request

OWNER, ALEX = "+15550000001 Dana (owner)", "+15550000002 Alex"
TEXTS = (
    ("got the tickets for friday", 5),
    ("meet me at the pier tonight", 16),
    ("nothing to see here folks", 27),
)


@pytest.fixture
def app(tmp_path) -> App:
    a = App(home=tmp_path / "cases", port=8765, model_check=None)
    post(a, "/expert", name="Test Expert")
    post(a, "/case/new", name="Removed file")
    return a


@pytest.fixture
def plain_sqlite(monkeypatch) -> None:
    """SQLite as some Python builds ship it."""
    real = sqlite3.connect

    def connected(*args, **kwargs):  # noqa: ANN002, ANN003, ANN202
        conn = real(*args, **kwargs)
        conn.execute("PRAGMA secure_delete = OFF")
        return conn

    monkeypatch.setattr(sqlite3, "connect", connected)


def report(make_xlsx, order: tuple[int, ...], name: str = "phone.xlsx") -> Path:
    head = ["#", "Chat #", "Source", "Participants", "From", "To", "Body", "Timestamp", "Direction"]
    rows = [
        [i, "c1", "WhatsApp", f"{OWNER}\n{ALEX}", ALEX, OWNER, TEXTS[k][0],
         f"3/{TEXTS[k][1]}/2026 9:31:00 PM(UTC-5)", "Incoming"]
        for i, k in enumerate(order, 1)
    ]  # fmt: skip
    summary = [["Extraction Summary"], ["Extraction type", "Advanced Logical"], ["Device", "X1"]]
    return make_xlsx({"Summary": summary, "Chats": [[f"Chats ({len(rows)})"], head, *rows]}, name)


def rows(app: App, sql: str, *args: object) -> list[tuple]:
    conn = connect(app.case.db)
    try:
        return conn.execute(sql, args).fetchall()
    finally:
        conn.close()


def held(folder: Path) -> int:
    """How many of the texts any file of the folder holds."""
    data = b"".join(f.read_bytes() for f in folder.rglob("*") if f.is_file())
    return sum(text.encode() in data for text, _day in TEXTS)


def test_a_corrected_file_of_the_same_size_is_indexed_again(app, make_xlsx):
    """As many messages of the same lengths, in another order: the words of one were read as
    another's, with its date."""
    send(app, report(make_xlsx, (0, 1, 2)), "report")
    conn = connect(app.case.db)
    first = {b.record_id: b.text for b in _index(conn).bodies}
    conn.close()
    post(app, "/case/remove_file", source="phone", reason="Exported again.")
    send(app, report(make_xlsx, (1, 0, 2)), "report")
    conn = connect(app.case.db)
    try:
        index = _index(conn)
        now = {b.record_id: b.text for b in index.bodies}
        assert set(now) == set(first) and now != first
        assert now == dict(conn.execute("SELECT id, body FROM messages"))
        assert _index(conn) is index  # and kept while the files stay as they are
    finally:
        conn.close()


@pytest.mark.usefixtures("plain_sqlite")
def test_a_removed_files_rows_are_wiped(app, make_xlsx):
    send(app, report(make_xlsx, (0, 1, 2)), "report")
    post(app, "/case/remove_file", source="phone", reason="Wrong phone.")
    assert "Removed phone.xlsx" in app.flash[0]
    assert held(app.case.folder) == 0
    logged = rows(app, "SELECT action, actor FROM audit_log ORDER BY seq")
    assert (WIPED, "system") in logged[[a for a, _by in logged].index(ACTION) :]
    page = app.handle(Request("GET", "/log", {"show": "all"}, dict(HOST))).text
    assert "Wiped the removed file" in page


@pytest.mark.usefixtures("plain_sqlite")
def test_a_file_removed_before_is_wiped_when_the_case_opens(app, make_xlsx, monkeypatch, tmp_path):
    send(app, report(make_xlsx, (0, 1, 2)), "report")
    with monkeypatch.context() as earlier:
        earlier.setattr(core.db, "WIPE_FREED", "PRAGMA foreign_keys = ON")
        earlier.setattr(remove, "wipe_removed", lambda conn, clock=None: False)
        post(app, "/case/remove_file", source="phone", reason="Wrong phone.")
    case = app.case
    assert held(case.folder) == 3 and not rows(app, "SELECT id FROM messages")
    # a backup made before the case is opened again holds none of them
    done = backup.back_up(case, "expert:Test Expert", root=tmp_path / "backups")
    assert held(done.folder) == 0
    app.open_case(case)
    assert held(case.folder) == 0
    count = "SELECT COUNT(*) FROM audit_log WHERE action = ?"
    assert rows(app, count, WIPED) == [(1,)]
    app.open_case(cases.Case(case.db))  # once: the next opening has nothing to do
    assert rows(app, count, WIPED) == [(1,)]


def test_a_case_in_use_is_wiped_the_next_time_it_opens(app, make_xlsx, monkeypatch):
    send(app, report(make_xlsx, (0, 1, 2)), "report")
    case = app.case
    with monkeypatch.context() as earlier:
        earlier.setattr(remove, "wipe_removed", lambda conn, clock=None: False)
        post(app, "/case/remove_file", source="phone", reason="Wrong phone.")
    reader, conn = connect(case.db), connect(case.db)
    try:
        conn.execute("PRAGMA busy_timeout = 0")
        reader.execute("BEGIN")
        reader.execute("SELECT COUNT(*) FROM audit_log").fetchone()
        assert not remove.wipe_removed(conn) and remove.to_wipe(conn)
        reader.rollback()
        assert remove.wipe_removed(conn) and not remove.to_wipe(conn)
    finally:
        reader.close()
        conn.close()


@pytest.mark.usefixtures("plain_sqlite")
def test_the_examiner_is_told_while_a_full_disk_keeps_a_file_from_being_wiped(
    app, make_xlsx, monkeypatch
):
    def pages() -> list[bool]:
        shown = (("/", {}), ("/setup", {"open": "files"}))
        texts = [app.handle(Request("GET", at, asked, dict(HOST))).text for at, asked in shown]
        assert all("<h1" in t for t in texts)
        return [e(remove.NOT_CLEARED) in t for t in texts]

    send(app, report(make_xlsx, (0, 1, 2)), "report")
    assert pages() == [False, False]

    class Full(sqlite3.Connection):
        def execute(self, sql, *args):  # noqa: ANN001, ANN002, ANN202
            if sql == "VACUUM":
                raise sqlite3.OperationalError("database or disk is full")
            return super().execute(sql, *args)

    real = sqlite3.connect  # plain_sqlite's
    with monkeypatch.context() as full:
        full.setattr(sqlite3, "connect", lambda *a, **kw: real(*a, **{**kw, "factory": Full}))
        post(app, "/case/remove_file", source="phone", reason="Wrong phone.")
        assert "Removed phone.xlsx" in app.flash[0]
        assert pages() == [True, True]
        app.open_case(app.case)  # still full
        assert pages() == [True, True]
    app.open_case(app.case)  # there is room again
    assert pages() == [False, False] and held(app.case.folder) == 0


def test_a_file_leaves_only_together_with_its_log_entry(app, make_xlsx, monkeypatch):
    """The rows went in one write and the entry in the next: with no room for the entry the file
    was gone and the log did not say so."""
    send(app, report(make_xlsx, (0, 1, 2)), "report")
    (copy,) = [f for f in app.case.inputs.iterdir() if f.is_file()]
    before = rows(app, "SELECT id, body FROM messages"), rows(app, "SELECT * FROM audit_log")
    log_as_ever = audit_log.append

    def full(conn, at, actor, action, payload):  # noqa: ANN001, ANN202
        if action == ACTION:
            raise sqlite3.OperationalError("database or disk is full")
        return log_as_ever(conn, at, actor, action, payload)

    with monkeypatch.context() as m:
        m.setattr(audit_log, "append", full)
        post(app, "/case/remove_file", source="phone", reason="Wrong phone.")
    assert "Not recorded" in app.flash[0]
    after = rows(app, "SELECT id, body FROM messages"), rows(app, "SELECT * FROM audit_log")
    assert len(after[0]) == 3 and after == before
    assert copy.is_file()
    post(app, "/case/remove_file", source="phone", reason="Wrong phone.")
    assert not rows(app, "SELECT id FROM messages") and not copy.exists()
    assert len(rows(app, "SELECT seq FROM audit_log WHERE action = ?", ACTION)) == 1


def test_a_refused_import_that_cannot_be_taken_back_says_so_and_stops_the_audit(
    app, make_xlsx, monkeypatch
):
    """The page said "Not added" of a report that was in the case, its dates read in the order
    Mabillon had just refused."""
    log_as_ever = audit_log.append

    def full(conn, at, actor, action, payload):  # noqa: ANN001, ANN202
        if action == ACTION:
            raise sqlite3.OperationalError("database or disk is full")
        return log_as_ever(conn, at, actor, action, payload)

    def said() -> list[bool]:
        shown = (("/", {}), ("/setup", {"open": "files"}))
        return [
            e(line) in app.handle(Request("GET", at, asked, dict(HOST))).text for at, asked in shown
        ]

    def waits() -> bool:
        post(app, "/audit/start", owners_ok="1")
        return line in app.flash[0]

    line = (
        "phone.xlsx is still in this case, though its dates contradict the date order chosen for "
        "it: Mabillon could not take it out. No audit can start until it is out. Free some disk "
        "space, close other programs and open the case again."
    )
    path = report(make_xlsx, (0, 1, 2))  # 3/16 and 3/27 can only be read month first
    with monkeypatch.context() as m:
        m.setattr(audit_log, "append", full)
        send(app, path, "report", date_order="dmy")
        assert app.flash == (line, True)  # and not "Not added"
        # the rows and the log agree: both hold the file
        assert rows(app, "SELECT id FROM sources") == [("phone",)]
        assert not rows(app, "SELECT seq FROM audit_log WHERE action = ?", ACTION)
        assert said() == [True, True] and waits()
        app.open_case(app.case)  # still full
        assert said() == [True, True]
    app.open_case(app.case)  # there is room again
    assert not rows(app, "SELECT id FROM sources") and not list(app.case.inputs.iterdir())
    ((logged,),) = rows(app, "SELECT payload_json FROM audit_log WHERE action = ?", ACTION)
    assert "refused on import: its dates contradict the date order" in logged
    assert held(app.case.folder) == 0
    assert said() == [False, False] and not waits()
    assert "Imported" in send(app, path, "report", date_order="mdy")
    assert rows(app, "SELECT id FROM sources") == [("phone",)] and said() == [False, False]


def test_a_report_the_command_line_imported_is_not_taken_out(app, make_xlsx):
    """It has no copy in the case folder and no examiner's entry; its import kept it on purpose."""
    path = report(make_xlsx, (0, 1, 2))
    conn = connect(app.case.db)
    CellebriteExcelImporter(source_id="phone", date_order="dmy").import_source(path, conn)
    ready = cases.readiness(app.case, conn)
    conn.close()
    assert not any(r.held for r in ready)
    app.open_case(app.case)
    assert rows(app, "SELECT id FROM sources") == [("phone",)]


def test_the_form_that_removes_a_file_says_what_a_backup_holds(app, make_xlsx):
    send(app, report(make_xlsx, (0, 1, 2)), "report")
    page = app.handle(Request("GET", "/setup", {"open": "files"}, dict(HOST))).text
    assert "A backup made before the removal still holds the file." in page


def test_a_bundle_of_a_wiped_case_verifies(tmp_path):
    """The wipe is Mabillon's own log entry; the case's rows and its log check out after it."""
    gone = {"source_id": "gone", "sha256": "0" * 64}
    conn = rp.build_case("case01", tmp_path / "case01.db")
    with conn:
        log(conn, START, "expert:D", "case.import", {"kind": "cellebrite_excel", **gone})
        log(conn, START, "expert:D", ACTION, {"reason": "Wrong file.", **gone})
    before = sorted(conn.iterdump())
    assert remove.wipe_removed(conn, lambda: START)
    after = sorted(line for line in conn.iterdump() if WIPED not in line)
    assert [line for line in before if "sqlite_sequence" not in line] == [
        line for line in after if "sqlite_sequence" not in line
    ]
    gold = load_jsonl(rp.gold_path("case01"), GoldClaim)[:2]
    comps = rp.model_free_components(conn, rp.assumption_sheet("case01"), gold)
    pipeline.run_audit(conn, comps, claim_ids=[g.claim_id for g in gold])
    findings = verify_bundle(_export(conn, tmp_path))
    conn.close()
    assert not failed(findings), [f.detail for f in findings if f.level == "FAIL"]


def test_a_case_too_large_to_rewrite_in_memory_still_opens(monkeypatch):
    class Full:
        in_transaction = False

        def execute(self, sql: str) -> None:
            raise MemoryError

    monkeypatch.setattr(remove, "to_wipe", lambda conn: True)
    assert not remove.wipe_removed(Full())
