"""The Request letter page (ui/letter_page.py) and the two files it saves (ui/letter_file.py): the
letter's words are one text wherever they go, and what the page says beside them is true of the
case. All data is synthetic (the scripted demo of case01)."""

from __future__ import annotations

import html
import io
import json
import re
import shutil
import sqlite3
import zipfile
from collections.abc import Callable, Iterator
from pathlib import Path
from xml.etree import ElementTree

import pytest

from core import pipeline
from core.casework import cases
from core.casework.jobs import Job
from core.contracts import ClaimStatus, ExcerptSplit, Verdict
from core.db import apply_schema, connect
from core.hypotheses import explain
from core.report.fmt import q
from core.report.letter import request_letter
from core.restore.store import add_exhibit
from core.review import actions, activity
from core.review.status import claim_states
from eval import demo
from tests.test_app_window import ask
from ui import letter_file, letter_page
from ui.app import App, Request, Response
from ui.downloads import downloads_folder
from ui.server import make_server

HOST = {"host": "127.0.0.1:8765"}
W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
BLANKS = [
    "[Date]",
    "[Name]",
    "[Title]",
    "[Office of the prosecuting attorney]",
    "[Address]",
    "[Case caption]",
    "[Case number]",
    "[Name]",
    "[Name]",
    "[Counsel for the defendant]",
]


@pytest.fixture(scope="module")
def built(tmp_path_factory) -> Path:
    """The scripted demo: two curated reports, an exhibit, and 23 claims audited."""
    root = tmp_path_factory.mktemp("letter")
    demo.reset(root)
    (case,) = cases.list_cases(demo.cases_dir(root))
    return case.db


@pytest.fixture
def db(built, tmp_path) -> Path:
    return Path(shutil.copy(built, tmp_path / "case.db"))


@pytest.fixture
def conn(db) -> Iterator[sqlite3.Connection]:
    c = connect(db)
    yield c
    c.close()


@pytest.fixture
def app(db) -> App:
    return App(db, expert="Test Expert", port=8765)


def _fetch(app: App, path: str = "/request-letter") -> Response:
    return app.handle(Request("GET", path, {}, dict(HOST)))


def _get(app: App, path: str = "/request-letter") -> str:
    r = _fetch(app, path)
    assert r.status == 200, r.text[:300]
    return r.text


def _change(conn: sqlite3.Connection, *statements: str) -> None:
    with conn:
        for sql in statements:
            conn.execute(sql)


def _exhibit(conn: sqlite3.Connection, text: str, label: str = "Exhibit 9") -> None:
    add_exhibit(conn, label, text, ExcerptSplit.LINE, "expert:Test Expert")


def _said(part: str) -> str:
    """The words of a part of a page, as read."""
    part = re.sub(r"<svg.*?</svg>", "", part, flags=re.S)
    part = re.sub(r"</?(?:span|a|b)\b[^>]*>", "", part)
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", part)).split())


def _sheet(page: str) -> str:
    """The letter as the page draws it."""
    return re.search(r"<article class='rl-paper'[^>]*>(.*?)</article>", page, re.S)[1]


def _section(page: str, title: str) -> str:
    """What the page says under one of its headings, up to the next."""
    return _said(re.search(rf"<h2[^>]*>{title}</h2>(.*?)(?:<h2|</section>)", page, re.S)[1])


def _claims(page: str) -> dict[str, str]:
    """The claims the page lists, each with its status and why it is there."""
    rows = re.findall(
        r"<p class='rl-id k-plain'><a[^>]*>(.*?)</a>(.*?)</p><p>.*?</p><small>(.*?)</small>",
        page,
        re.S,
    )
    return {html.unescape(name): f"{_said(status)}. {_said(why)}" for name, status, why in rows}


def _words(p: ElementTree.Element) -> str:
    marks = {f"{W}br": "\n", f"{W}tab": "\t"}
    return "".join(marks.get(el.tag, el.text or "") for r in p.iter(f"{W}r") for el in r)


def _opened(docx: bytes) -> dict[str, ElementTree.Element]:
    """Each part of a Word document, read as XML."""
    with zipfile.ZipFile(io.BytesIO(docx)) as package:
        assert package.testzip() is None
        return {
            i.filename: ElementTree.fromstring(package.read(i))  # noqa: S314 - Mabillon wrote it
            for i in package.infolist()
        }


def _paragraphs(docx: bytes) -> list[tuple[str, str]]:
    """Each paragraph of a Word document: its style and its words."""
    out = []
    for p in _opened(docx)["word/document.xml"].iter(f"{W}p"):
        style = p.find(f"{W}pPr/{W}pStyle")
        out.append(("" if style is None else style.get(f"{W}val", ""), _words(p)))
    return out


# ---------------------------------------------------------------- one text


def _as_it_is(conn: sqlite3.Connection) -> None:
    """Two curated reports."""


def _one_full(conn: sqlite3.Connection) -> None:
    _change(conn, "UPDATE sources SET fidelity = 'full_extraction' WHERE id = 'item1'")


def _nothing_stated(conn: sqlite3.Connection) -> None:
    _change(
        conn,
        "UPDATE sources SET fidelity = 'unknown', extraction_type = 'unknown', tool_name = NULL,"
        " tool_version = NULL, extracted_at_utc = NULL WHERE id = 'item2'",
        "UPDATE devices SET label = '' WHERE source_id = 'item2'",
    )


def _not_located(conn: sqlite3.Connection) -> None:
    _exhibit(conn, "we never talked about this\nneed 2 more by friday")


def _to_search_again(conn: sqlite3.Connection) -> None:
    _exhibit(conn, "need 2 more by friday", 'Exhibit 9 [draft]; "A" & <b>')
    _change(conn, "UPDATE exhibit_excerpts SET matcher_version = '1.0.0'")


def _names_like_the_letters_own(conn: sqlite3.Connection) -> None:
    """A file and a phone named with what the letter is made of."""
    with conn:
        conn.execute(
            "UPDATE sources SET file_name = ?, tool_name = ? WHERE id = 'item1'",
            ("1. [Name] (a) <b>&amp; \u201cx\u201d.xlsx", "Tool: 7 (UTC)"),
        )
        conn.execute(
            "UPDATE devices SET label = ? WHERE source_id = 'item1'",
            ("Phone\nDevice: [Date]\n\n  2. second line\tRe: <script>alert(1)</script>",),
        )


def _every_note(conn: sqlite3.Connection) -> None:
    """A line one message holds with other punctuation, one beside initials that were not compared,
    one that is only a name, and an exhibit still to be searched: a note each."""
    _exhibit(conn, "need 2 more, by friday", "Exhibit 6")
    _exhibit(conn, "J.B.: need 2 more by friday", 'Exhibit 7 (texts); "A" [Date]')
    _exhibit(conn, "Petrov\nneed 2 more by friday", "Exhibit 8: 1; 2")
    _exhibit(conn, "need 2 more by friday", "Exhibit 9")
    _change(
        conn,
        "UPDATE exhibit_excerpts SET matcher_version = '1.0.0' WHERE exhibit_id ="
        " (SELECT id FROM exhibits WHERE label = 'Exhibit 9')",
    )


def _names_never_printed(conn: sqlite3.Connection) -> None:
    _exhibit(conn, "we never talked about this", "Exhibit 9: deleted thread")
    _change(conn, "UPDATE sources SET file_name = 'deleted items.xlsx' WHERE id = 'item1'")


def _a_note_on_a_name_never_printed(conn: sqlite3.Connection) -> None:
    _exhibit(conn, "Petrov\nneed 2 more by friday", "Exhibit 9: deleted (texts)")


SHAPES = [
    _as_it_is,
    _one_full,
    _nothing_stated,
    _not_located,
    _to_search_again,
    _every_note,
    _names_like_the_letters_own,
    _names_never_printed,
    _a_note_on_a_name_never_printed,
]
NAMES_AT_THE_END = (_names_never_printed, _a_note_on_a_name_never_printed)


@pytest.mark.parametrize("shape", SHAPES)
def test_the_page_and_both_files_hold_the_same_words(
    app, conn, shape: Callable[[sqlite3.Connection], None]
) -> None:
    shape(conn)
    text, names = letter_file.drafted(conn)
    assert letter_file.whole(letter_file.read(text, names)) == text  # nothing left out
    saved = f"{text}\n\n{names}" if names else text
    assert bool(names) is (shape in NAMES_AT_THE_END)
    if not names:
        assert text == request_letter(conn)  # the text the report prints
    assert _fetch(app, "/request-letter.txt").body.decode() == saved

    page = _get(app)
    tag = html.escape(letter_file.REMOVE)
    notes = len(re.findall(r"^(?:DRAFT FOR|\[Before sending|\(Mabillon request)", text, re.M))
    assert _sheet(page).count(tag) == page.count(tag) == notes
    assert _said(_sheet(page).replace(tag, "")).split() == saved.split()

    written = _paragraphs(_fetch(app, "/request-letter.docx").body)
    drawn = "\n".join(words for _style, words in written)
    assert drawn.count(letter_file.REMOVE) == notes
    assert drawn.replace(letter_file.REMOVE, "").split() == saved.split()


def test_a_note_cites_the_exhibits_it_names_and_the_page_counts_every_note(app, conn) -> None:
    _every_note(conn)
    page = _get(app)
    notes = [
        "".join(run.text for run in line.runs if run.of == "value")
        for block in letter_file.read(letter_file.drafted(conn)[0])
        if block.kind == "note"
        for line in block.lines
    ]
    # the first and the last line, then: other punctuation, beside other words, only a name, due
    assert notes == ["", "", 'Exhibit 7 (texts); "A" [Date]: 1', "Exhibit 8: 1; 2: 1", "", ""]
    for name in filter(None, notes):
        assert q(name) in _sheet(page)
    assert "read and remove Mabillon's six notes" in _said(page)


def test_a_line_of_no_known_shape_is_drawn_as_a_paragraph() -> None:
    text = "New first words.\n\n7) A line\nof its own\n\n\n\n[Date]"
    blocks = letter_file.read(text)
    assert letter_file.whole(blocks) == text
    assert [b.kind for b in blocks] == ["text", "text", "text", "lines"]


def test_html_in_a_name_shows_as_text(app, conn) -> None:
    _names_like_the_letters_own(conn)
    page = _get(app)
    assert "<script>alert(1)" not in page and "&lt;script&gt;alert(1)&lt;/script&gt;" in page


def test_each_blank_is_marked_and_they_are_counted(app, conn) -> None:
    _names_like_the_letters_own(conn)  # "[Name]" in a file's name is not a blank
    _change(conn, "UPDATE sources SET extraction_type = 'unknown'")  # nor is what is not stated
    page = _get(app)
    marked = re.findall(r"<b class='rl-blank'>(.*?)</b>", _sheet(page))
    assert marked == BLANKS
    assert "[not stated in the report]" in _said(_sheet(page))
    assert "A draft with 10 blanks for the lawyer" in _said(page)
    assert "fill in the 10 blanks, remove Mabillon's two notes" in _said(page)

    document = _opened(_fetch(app, "/request-letter.docx").body)["word/document.xml"]
    boxed = [
        "".join(t.text or "" for t in r.iter(f"{W}t"))
        for r in document.iter(f"{W}r")
        if r.find(f"{W}rPr/{W}rStyle") is not None
    ]
    assert boxed == BLANKS


def test_a_name_mabillon_never_prints_is_given_at_the_end(app, conn) -> None:
    """An exhibit's name with such a word used to stop this page and its file."""
    _names_never_printed(conn)
    given = [
        "[file name 1]: \u201cdeleted items.xlsx\u201d",
        "[exhibit name 1]: \u201cExhibit 9: deleted thread\u201d",
    ]
    text = _fetch(app, "/request-letter.txt").body.decode()
    letter, names = text.split("\n\n(Mabillon request draft ")
    assert "deleted" not in letter
    assert "  1. [file name 1] (examiner-curated report)" in letter
    assert "  - [exhibit name 1]: 1 of 1 quoted message not located" in letter
    assert names.split("\n\n")[1].split("\n") == given
    page = _get(app)
    end = re.search(r"<div class='rl-slip end'>.*?</div>", page, re.S)[0]
    assert _said(end).endswith(" ".join(given))
    # what stands for a name is for the lawyer to fill in, like any other blank
    assert "A draft with 12 blanks for the lawyer" in _said(page)
    style, last = _paragraphs(_fetch(app, "/request-letter.docx").body)[-1]
    assert (style, last.split("\n")) == ("Note", given)


# ---------------------------------------------------------------- the files


def test_each_file_goes_out_as_a_download_and_is_noted(app, conn) -> None:
    word = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    for suffix, kind in ((".docx", word), (".txt", "text/plain; charset=utf-8")):
        path = f"/request-letter{suffix}"
        r = _fetch(app, path)
        assert r.status == 200 and r.header("Content-Type") == kind
        name = f'attachment; filename="mabillon-request-draft{suffix}"'
        assert r.header("Content-Disposition") == name
        page = _fetch(app)
        assert f"href='{path}'" in page.text
        for header in ("Cache-Control", "X-Content-Type-Options", "Content-Security-Policy"):
            assert r.header(header) == page.header(header) is not None
        (seen,) = conn.execute(
            "SELECT payload_json FROM audit_log WHERE action = 'view' AND payload_json LIKE ?",
            (f'%"page": "{path}"%',),
        ).fetchall()
        assert activity.PAGES[json.loads(seen[0])["page"]].startswith("Full-extraction request (")


def test_the_word_document_is_plain_and_says_nothing_the_lawyer_cannot_see(conn) -> None:
    text, names = letter_file.drafted(conn)
    made = letter_file.word_file(text, names)
    assert made == letter_file.word_file(text, names)  # the same letter is the same file
    with zipfile.ZipFile(io.BytesIO(made)) as package:
        assert {i.date_time[0] for i in package.infolist()} == {1980}
        whole = b"".join(package.read(i) for i in package.infolist())
    assert not re.search(rb"w:(?:ins|del|comment|rsid|author)\b", whole)
    read = _opened(made)
    assert sorted(read) == [  # no properties: no author, no company, no times
        "[Content_Types].xml",
        "_rels/.rels",
        "word/_rels/document.xml.rels",
        "word/document.xml",
        "word/settings.xml",
        "word/styles.xml",
    ]
    # every part is declared, and every relation leads to a part of this file
    declared = {el.get("PartName", "") for el in read["[Content_Types].xml"]} - {""}
    assert declared == {f"/word/{name}.xml" for name in ("document", "styles", "settings")}
    leads = [el for name, el in read.items() if name.endswith(".rels") for el in el]
    assert sorted(el.get("Target", "") for el in leads) == [
        "settings.xml",
        "styles.xml",
        "word/document.xml",
    ]
    assert not any(el.get("TargetMode") for el in leads)
    defined = {el.get(f"{W}styleId") for el in read["word/styles.xml"].iter(f"{W}style")}
    used = {
        el.get(f"{W}val")
        for tag in ("pStyle", "rStyle")
        for el in read["word/document.xml"].iter(f"{W}{tag}")
    }
    assert used and used <= defined


def test_the_word_document_opens_with_a_character_word_cannot_hold(conn) -> None:
    with conn:
        conn.execute("UPDATE devices SET label = ?", ("Phone \x00\x0b \uffff \U0001f600",))
    text, names = letter_file.drafted(conn)
    drawn = "\n".join(words for _style, words in _paragraphs(letter_file.word_file(text, names)))
    assert "Phone \ufffd\ufffd \ufffd \U0001f600" in drawn


# ---------------------------------------------------------------- beside the letter


@pytest.mark.parametrize(
    ("item1", "item2", "why", "keep"),
    [
        (
            "curated_report",
            "curated_report",
            "Both phone files here are curated reports: whoever made them chose which records went "
            "in. A message missing from them may still be on the phone, and 3 claims depend on "
            "that.",
            "Keep the reports you have: Quoted messages can then list what each one left out.",
        ),
        (
            "full_extraction",
            "curated_report",
            "1 of the 2 phone files here is a curated report: whoever made it chose which records "
            "went in. A message missing from it may still be on the phone, and 2 claims depend on "
            "that.",
            "Keep the report you have: Quoted messages can then list what it left out.",
        ),
        (
            "curated_report",
            "unknown",
            "1 of the 2 phone files here is a curated report: whoever made it chose which records "
            "went in. The other leaves open whether it holds everything the forensic tool copied. "
            "A message missing from them may still be on the phone, and 3 claims depend on that.",
            "Keep the report you have: Quoted messages can then list what it left out.",
        ),
        (
            "unknown",
            "unknown",
            "Both phone files here leave open whether they hold everything the forensic tool "
            "copied. A message missing from them may still be on the phone, and 3 claims depend on "
            "that.",
            "",
        ),
    ],
    ids=["both curated", "one in full", "one not stated", "neither stated"],
)
def test_why_to_ask_says_what_each_file_leaves_open(
    app, conn, item1: str, item2: str, why: str, keep: str
) -> None:
    _change(
        conn,
        f"UPDATE sources SET fidelity = '{item1}' WHERE id = 'item1'",
        f"UPDATE sources SET fidelity = '{item2}' WHERE id = 'item2'",
    )
    page = _get(app)
    assert _section(page, "Why ask") == why
    steps = _section(page, "What happens next")
    assert keep in steps and ("Keep the" in steps) is bool(keep)


def test_the_page_names_the_claims_more_records_could_change_and_why(app, conn) -> None:
    page = _get(app)
    listed = _claims(page)
    assert listed == {
        "D01": "Unproven. The search found none, but a curated report cannot show that something "
        "is absent.",
        "C15": "Unproven. Not established by these reports, which may not hold every record.",
        "C03": "Supported (expert-confirmed). Counted in item1.xlsx, which may leave messages out.",
    }
    assert "3 claims the new files could change" in _said(page)
    # the same claims whose own page says "The report may not hold every record", but for those
    # that a record found contradicts: more records cannot undo that
    case = explain.load(conn)
    states = {st.name: st for st in claim_states(conn, run=pipeline.view_run(conn))}
    rest = {
        name
        for name, st in states.items()
        if any(alt.kind == "curated" for alt in explain.alternatives(case, st.assumptions))
    }
    against = {name for name in rest if states[name].decision.verdict is Verdict.CONTRADICTED}
    assert set(listed) == rest - against and against == {"C04", "C14"}


def test_a_claim_on_a_phone_already_given_in_full_is_not_listed(app, conn) -> None:
    _one_full(conn)
    assert list(_claims(_get(app))) == ["D01", "C15"]  # C03 counts on item1.xlsx alone


def test_a_count_of_at_least_so_many_is_not_listed(app, conn) -> None:
    """More records can only add to it."""
    _change(
        conn,
        "UPDATE assumptions SET params_json = json_set(params_json, '$.count_op', 'ge')"
        " WHERE claim_id = 'C03' AND template_id = 'message_count'",
    )
    assert list(_claims(_get(app))) == ["D01", "C15"]


def test_a_verdict_out_of_date_is_said_to_be(app, conn) -> None:
    late = "Something changed after the audit, so a status here can be out of date."
    actor = "expert:Test Expert"
    actions.set_claim_status(conn, "C05", ClaimStatus.EDITED, actor, "A claim not listed here.")
    assert late not in _said(_get(app))
    actions.set_claim_status(conn, "C03", ClaimStatus.EDITED, actor, "They wrote 13 times.")
    page = _get(app)
    assert late in _said(page) and "They wrote 13 times." in page


def test_a_long_list_folds_and_counts_what_it_folds(app, monkeypatch) -> None:
    real = letter_page._could_change
    for times, more in ((3, 0), (4, 4)):
        monkeypatch.setattr(letter_page, "_could_change", lambda *a, n=times: real(*a) * n)
        page = _get(app)
        view, _, fold = page.partition("<details class='rl-more'>")
        rows = view.count("<li><p class='rl-id"), fold.count("<li><p class='rl-id")
        assert rows == ((8, more) if more else (9, 0))
        assert (f"<summary>{more} more claims</summary>" in page) is bool(more)


def test_with_no_claim_to_name_the_page_says_what_it_would_list(app, conn) -> None:
    _change(conn, "UPDATE assumptions SET is_core = 0")
    page = _get(app)
    assert _section(page, "Claims the new files could change").startswith("None now. ")
    assert "depend on that" not in _said(page)


def test_before_an_audit_the_list_waits_for_it(app, conn, db, monkeypatch) -> None:
    monkeypatch.setattr(pipeline, "view_run", lambda conn: None)
    page = _get(app)
    waits = "the claims that rest on what these reports hold are listed here. You can send the "
    assert _section(page, "Claims the new files could change") == (
        f"After the audit, {waits}letter before that."
    )
    assert _section(page, "What happens next").endswith(
        "3 Run the audit Every claim goes through the model, which can take hours. You can run it "
        "now, and again when the files come: your decisions on records are kept where the claim "
        "is unchanged and the audit asks the same question about the same record and gets the "
        "same answer."
    )
    app.jobs.current = Job("audit", db, done=0, total=23)
    page = _get(app)
    assert f"The audit is running. When it ends, {waits}letter before that." in _said(page)
    assert "Run the audit again" in _said(page)
    app.jobs.current = Job("propose", db)  # the model at another task is no audit
    assert f"After the audit, {waits}" in _said(_get(app))


def test_an_audit_that_has_not_finished_says_the_list_can_grow(app, monkeypatch) -> None:
    grows = "The audit has not finished, so this list can grow."
    assert grows not in _said(_get(app))
    whole = pipeline.view_run
    monkeypatch.setattr(pipeline, "view_run", lambda conn: {**whole(conn), "partial": True})
    assert grows in _said(_get(app))


def test_an_exhibit_to_search_again_is_said_before_the_draft_is_saved(app, conn) -> None:
    says = "This draft says nothing yet of the exhibits that must be searched again."
    page = _get(app)
    assert says not in _said(page) and "remove Mabillon's two notes" in _said(page)
    _to_search_again(conn)
    page = _get(app)
    head = page[: page.index("<div class='rl-cols'>")]
    assert says in _said(head) and "<a href='/exhibits'>Search them on Exhibits</a>" in head
    assert "read and remove Mabillon's three notes" in _said(page)
    app.handle(
        Request("POST", "/exhibit/rematch", {}, dict(HOST), {"token": app.token, "next": "/"})
    )
    assert says not in _said(_get(app))


def test_a_note_about_an_exhibit_that_was_searched_asks_for_no_search(app, conn) -> None:
    _exhibit(conn, "need 2 more, by friday")
    page = _said(_get(app))
    assert "a message holds the same words with different punctuation" in page
    assert "read and remove Mabillon's three notes" in page
    assert "must be searched again" not in page


# ---------------------------------------------------------------- no letter


def test_with_no_phone_file_the_page_offers_to_add_them(tmp_path) -> None:
    c = connect(tmp_path / "case.db")
    apply_schema(c)
    c.close()
    app = App(tmp_path / "case.db", expert="Test Expert", port=8765)
    page = _get(app)
    assert "No phone files yet" in page and "Add phone files" in page
    assert "No request letter needed" not in page and "href='/request-letter." not in page
    for suffix in ("docx", "txt"):
        assert _fetch(app, f"/request-letter.{suffix}").status == 404


def test_with_every_phone_in_full_no_letter_is_drafted(app, conn) -> None:
    _change(conn, "UPDATE sources SET fidelity = 'full_extraction' WHERE kind != 'govdoc'")
    page = _get(app)
    assert "No request letter needed" in page and "No phone files yet" not in page
    assert "href='/request-letter." not in page
    for suffix in ("docx", "txt"):
        assert _fetch(app, f"/request-letter.{suffix}").status == 404


# ---------------------------------------------------------------- what is said once it is saved


@pytest.mark.parametrize("suffix", ["docx", "txt"])
@pytest.mark.parametrize("in_window", [True, False])
def test_only_the_window_which_saves_the_file_itself_says_where_it_went(
    db, tmp_path, monkeypatch, in_window: bool, suffix: str
) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    monkeypatch.setattr("ui.downloads.windows_downloads", lambda: None)
    folder = downloads_folder()
    server = make_server(db, port=0, expert="Test Expert", download_folder=folder)
    if not in_window:
        server.RequestHandlerClass.download_folder = None
    try:
        port, key = server.server_address[1], server.key
        headers = {
            "Cookie": f"{key.cookie_name}={key.value}",
            "Referer": f"http://127.0.0.1:{port}/request-letter",
        }
        status, sent, body = ask(server, f"/request-letter.{suffix}", headers)
        pages = [ask(server, "/request-letter", headers)[2].decode() for _ in range(2)]
    finally:
        server.server_close()
    said = (
        f"Saved mabillon-request-draft.{suffix} in your Downloads folder. Next, give it to the "
        "defense lawyer."
    )
    if in_window:
        assert status == 303 and sent["Location"] == "/request-letter"
        assert (folder / f"mabillon-request-draft.{suffix}").stat().st_size > 1000
        assert [said in page for page in pages] == [True, False]  # said once
    else:
        assert status == 200 and len(body) > 1000 and not folder.exists()
        assert not any("Saved " in page for page in pages)


def test_a_file_that_could_not_be_saved_is_not_said_to_be(app) -> None:
    app.flash = ("Not saved in /home/x/Downloads: [Errno 28] No space left on device", True)
    page = _get(app)
    assert "Not saved in /home/x/Downloads: [Errno 28] No space left on device" in page
    assert "give it to the defense lawyer." not in page.split("<main", 1)[1].split("<h1", 1)[0]


# ---------------------------------------------------------------- on paper


def test_only_the_letter_prints() -> None:
    from ui.css import letter

    paper = letter.CSS.split("@media print {", 1)[1]
    hidden = paper.split("{ display: none; }", 1)[0]
    for part in ("header.top", ".k-head", ".rl-side", ".rl-tag", ".rl-quiet", ".flash"):
        assert part in hidden
    assert ".rl-paper" not in hidden and ".banner" not in hidden  # the demo says so on paper too
