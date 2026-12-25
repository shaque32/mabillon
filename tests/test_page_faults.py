"""Five things the screen, the report or the request letter said that could be untrue (page review,
2026-12-25): an exhibit's count, the letter, related threads, a missing case file, and the page
after an unexpected error. All data is synthetic."""

from __future__ import annotations

import io
import shutil
import sqlite3
from datetime import UTC, datetime
from pathlib import Path

import pytest

from core.audit.invariants import check_report_text
from core.contracts import ExcerptSplit, MatchMethod
from core.db import CaseFileMissing, apply_schema, connect, connect_existing
from core.report.html import render_report
from core.report.letter import letter_body, request_letter
from core.report.restore import NO_RELATED
from core.restore.match import Index, find, find_every, verify
from core.restore.store import add_exhibit, load_excerpts, load_matches, tally
from core.review import audit_log
from core.selection.picks import exhibit_lookups, look_up
from eval import run_pipeline
from tests.test_restore_match import _found, _index
from ui.app import App, Request

EXPERT = "expert:Test Expert"
NOW = datetime(2026, 12, 25, tzinfo=UTC)
HOST = {"host": "127.0.0.1:8765"}


@pytest.fixture(scope="module")
def built(tmp_path_factory) -> Path:
    path = tmp_path_factory.mktemp("faults") / "case01.db"
    run_pipeline.build_case("case01", path).close()
    return path


@pytest.fixture
def db(built, tmp_path) -> Path:
    copy = tmp_path / "case.db"
    shutil.copy(built, copy)
    return copy


@pytest.fixture
def conn(db):
    c = connect(db)
    yield c
    c.close()


def _add(conn: sqlite3.Connection, text: str, split: str = "line", label: str = "Exhibit 4"):
    return add_exhibit(conn, label, text, ExcerptSplit(split), EXPERT, clock=lambda: NOW)


def _app(db: Path) -> App:
    return App(db, expert="Test Expert", port=8765)


def _get(app: App, path: str, **query: str):
    return app.handle(Request("GET", path, query, dict(HOST)))


# ---------------------------------------------------------------- 1. the exhibit's count

ABOVE = "Petrov 8:03 PM\nneed 2 more by friday\n\n5551234 8:09 PM\nfriday hard. saturday"
OWN_LINES = "Petrov\n8:03 PM\nneed 2 more by friday\n5551234\n8:09 PM\nfriday hard. saturday"


@pytest.mark.parametrize(
    "excerpt",
    [
        "Petrov 8:03 PM\nneed 2 more by friday",
        "Petrov, 8:03 PM EDT\nneed 2 more by friday",
        "Petrov\n8:03 PM\nneed 2 more by friday",
        "@northstar 8:03 PM\r\nneed 2 more by friday",
        "Thursday, March 12, 2026 at 8:03 PM\nneed 2 more by friday".replace(" at ", " "),
        "3/12/2026\nneed 2 more by friday",
        "need 2 more by friday 8:03 PM",
        "need 2 more by friday\n8:03 PM",
        "need 2 more by friday (Mar 12, 8:03 PM)",
        '"need 2 more by friday." 20:03',
        "Petrov: need 2 more by friday 8:03 PM",
    ],
)
def test_a_name_and_time_beside_a_message_are_set_aside(excerpt: str) -> None:
    got = _found(excerpt, "hello", "need 2 more by friday")
    assert [(rid, words) for rid, _method, words in got] == [("msg:s:2", ["need 2 more by friday"])]


@pytest.mark.parametrize(
    ("excerpt", "body"),
    [
        ("meet at 8:03 PM\nbring the car", "bring the car"),  # a sentence above, not a label
        ("I said no\nbring the car", "bring the car"),  # no time above
        ("see you at 8:03 PM", "see you at marcs"),  # the message goes on: another message
        ("see you at 8:03", "see you at 9:15"),
        ("ok 8:03 PM", "ok"),  # one word is too common to place
        ("bring the car by 8:03 tomorrow", "bring the car by"),  # words after the time
    ],
)
def test_words_are_not_set_aside_as_a_name_or_time(excerpt: str, body: str) -> None:
    assert _found(excerpt, body) == []


def test_a_message_that_holds_a_time_is_found_whole_first() -> None:
    got = _found("see you at 8:03 PM", "see you at", "see you at 8:03 PM")
    assert got == [("msg:s:2", MatchMethod.EXACT, ["see you at 8:03 PM"])]
    every = find_every("see you at 8:03 PM", _index("see you at", "see you at 8:03 PM"), times=True)
    assert [f.record_id for f in every.found] == ["msg:s:2"]


def test_verify_refuses_words_left_after_the_match() -> None:
    idx = _index("bring the car")
    (f,) = find("bring the car", idx).found
    assert verify("bring the car 8:03 PM", "bring the car", f)
    assert not verify("bring the car tonight", "bring the car", f)
    assert not verify("bring the car 8:03 PM", "bring the car home", f)


def test_words_a_document_quotes_never_lose_a_time(conn) -> None:
    idx = Index.from_db(conn)
    assert look_up(conn, "need 2 more by friday 8:03 PM", 1, idx, whole=True).found == 0
    assert len(look_up(conn, "need 2 more by friday 8:03 PM", 1, idx).places) == 1


@pytest.mark.parametrize(("text", "split", "aside"), [(ABOVE, "block", 0), (OWN_LINES, "line", 4)])
def test_a_screenshot_typed_as_the_phone_shows_it_counts_its_messages(
    conn, text: str, split: str, aside: int
) -> None:
    ex = _add(conn, text, split)
    t = tally(conn, ex.id)
    assert (t.found, t.quoted, len(t.aside)) == (2, 2, aside)
    assert "Exhibit 4:" not in request_letter(conn)
    html = render_report(conn)
    check_report_text(html)
    assert "2 of 2 quoted messages found in the extraction." in html
    assert (f"{aside} lines are not counted" in html) is bool(aside)
    looked = exhibit_lookups(conn, ex.id, Index.from_db(conn))  # the Selection audit agrees
    assert [bool(lk.places) for lk in looked if not lk.skipped] == [True, True]
    assert "2 of 2 quoted messages placed" in html


def test_a_message_not_found_still_counts_and_reaches_the_letter(conn) -> None:
    ex = _add(conn, "Petrov\n8:03 PM\nwe never talked about this\nOkay then")
    t = tally(conn, ex.id)
    assert (t.found, t.quoted, t.missing) == (0, 2, 2)
    assert "Exhibit 4: 2 of 2 quoted messages not located" in request_letter(conn)


def test_a_name_or_time_that_is_a_whole_message_is_a_message(conn) -> None:
    rid = conn.execute("SELECT id FROM messages WHERE body = 'its done' LIMIT 1").fetchone()[0]
    with conn:
        conn.execute("UPDATE messages SET body = '12:31' WHERE id = ?", (rid,))
    ex = _add(conn, "12:31")
    assert (tally(conn, ex.id).found, tally(conn, ex.id).quoted) == (1, 1)


def test_an_exhibit_not_searched_is_not_counted_as_not_found(tmp_path) -> None:
    db = tmp_path / "case.db"
    c = connect(db)
    apply_schema(c)
    ex = _add(c, "need 2 more by friday\nfriday hard. saturday")
    assert not tally(c, ex.id).searched
    html = render_report(c)
    assert "Not searched yet" in html and "0 of 2 quoted messages found" not in html
    c.close()
    app = _app(db)
    for page in (_get(app, "/exhibits"), _get(app, "/exhibit", id=ex.id)):
        assert page.status == 200 and "Not searched yet" in page.text and "0 of 2" not in page.text


# ---------------------------------------------------------------- 2. the request letter


def _fidelity(conn: sqlite3.Connection, **by_source: str) -> str:
    with conn:
        for sid, f in by_source.items():
            conn.execute("UPDATE sources SET fidelity = ? WHERE id = ?", (f, sid))
    text = request_letter(conn)
    check_report_text(text)
    return text


def test_the_letter_says_what_the_files_are_and_no_more(conn) -> None:
    both = _fidelity(conn, item1="curated_report", item2="curated_report")
    assert "so far includes the files listed below. Each is an examiner-generated report." in both
    assert "not state whether" not in both and "consists of" not in both
    assert "except what has already been produced" in both

    mixed = _fidelity(conn, item1="curated_report", item2="unknown")
    assert "Item 1 is an examiner-generated report. A report of this kind" in mixed
    assert "Item 2 does not state whether everything in the extraction is included." in mixed

    unstated = _fidelity(conn, item1="unknown", item2="unknown")
    assert "examiner chose" not in unstated and "examiner-generated" not in unstated
    assert "Each does not state whether" in unstated

    one = _fidelity(conn, item1="full_extraction", item2="curated_report")
    assert "includes the file listed below. It is an examiner-generated report." in one
    assert "A full extraction was already produced for: item1.xlsx." in one
    assert "Reports produced so far" not in one


def test_the_letter_does_not_report_an_unknown_extraction_type_as_stated(conn) -> None:
    with conn:
        conn.execute("UPDATE sources SET extraction_type = 'unknown' WHERE id = 'item1'")
    text = request_letter(conn)
    assert "Extraction type as reported: [not stated in the report]" in text
    assert "as reported: unknown" not in text


def test_an_exhibit_to_search_again_is_named_not_counted(conn) -> None:
    ex = _add(conn, "we never talked about this")
    assert "1 of 1 quoted message not located" in request_letter(conn)
    with conn:
        conn.execute(
            "UPDATE exhibit_excerpts SET matcher_version = '1.0.0' WHERE exhibit_id = ?", (ex.id,)
        )
    text = request_letter(conn)
    assert "not located" not in text
    assert "Search them again on the Exhibits page: Exhibit 4]" in text


def test_a_case_with_no_phone_file_is_not_called_a_full_extraction(tmp_path) -> None:
    db = tmp_path / "case.db"
    c = connect(db)
    apply_schema(c)
    assert request_letter(c) is None and "full extraction" not in letter_body(c)
    c.close()
    page = _get(_app(db), "/request-letter")
    assert "No phone files yet" in page.text
    assert "No request letter needed" not in page.text and "as a full extraction" not in page.text


# ---------------------------------------------------------------- 3. related threads


def test_no_related_thread_says_what_that_leaves_out(conn, db) -> None:
    """5551234 also has a conversation on the other phone, which shares only that account."""
    ex = _add(conn, "need 2 more by friday")
    (m,) = load_matches(conn, load_excerpts(conn, ex.id)[0].id)
    other = conn.execute(
        "SELECT COUNT(*) FROM accounts WHERE identifier = '5551234' AND source_id = 'item2'"
    ).fetchone()[0]
    page = _get(_app(db), "/exhibit/match", id=m.id)
    assert other and NO_RELATED in page.text and NO_RELATED in render_report(conn)
    assert "No other thread shares" not in page.text + render_report(conn)
    assert "A thread elsewhere that shares only one is not listed." in NO_RELATED


# ---------------------------------------------------------------- 4. a missing case file


def test_connect_existing_never_makes_a_file(tmp_path, db) -> None:
    gone = tmp_path / "gone" / "case.db"
    for path in (gone, tmp_path / "other.db"):
        with pytest.raises(CaseFileMissing, match="is not in"):
            connect_existing(path)
        assert not path.exists()
    connect_existing(db).close()
    connect_existing(":memory:").close()


def _requests(app: App) -> dict[str, Request]:
    post = {"token": app.token}
    return {
        "a page": Request("GET", "/claims", {}, dict(HOST)),
        "Cases": Request("GET", "/cases", {}, dict(HOST)),
        "a decision": Request("POST", "/redecide", {}, dict(HOST), dict(post)),
        "a backup": Request("POST", "/case/backup", {}, dict(HOST), dict(post)),
        "opening it": Request("POST", "/case/open", {}, dict(HOST), dict(post)),
    }


@pytest.mark.parametrize("what", ["a page", "Cases", "a decision", "a backup", "opening it"])
def test_a_missing_case_file_closes_the_case_and_is_not_replaced(db, what: str) -> None:
    app = _app(db)
    assert app.case is not None
    moved = db.rename(db.with_name("moved.db"))
    resp = app.handle(_requests(app)[what])
    said = resp.text if resp.status == 200 else _get(app, "/cases").text
    assert app.case is None and not db.exists()
    assert "case.db is not in" in said and "changed outside" not in said
    moved.rename(db)  # put back: it opens, its log whole
    resp = app.handle(_requests(app)["opening it"])
    assert app.case is not None and _get(app, "/").status == 200
    c = connect(db)
    assert audit_log.verify_chain(c)
    c.close()


def test_an_upload_to_a_missing_case_makes_nothing(db) -> None:
    app = _app(db)
    db.unlink()
    before = sorted(db.parent.iterdir())
    resp = app.handle_upload(Request("POST", "/case/import", {}, dict(HOST)), io.BytesIO(b"x"), 1)
    assert resp.status == 303 and app.case is None
    assert sorted(db.parent.iterdir()) == before


# ---------------------------------------------------------------- 5. an unexpected error


def test_the_error_page_does_not_say_nothing_changed() -> None:
    from ui.server import _UNEXPECTED_PAGE

    assert "Nothing in the case changed" not in _UNEXPECTED_PAGE
    assert "check whether it was saved" in _UNEXPECTED_PAGE
