"""The pages that say something could not be shown or was not saved (ui/error_pages.py): what
happened, what is kept, and one way on. A link that opens nothing never reads as a finding, a
failed button never says that nothing changed, and nothing on them holds an error's own text, a
passphrase, a key or a token. All data is synthetic."""

from __future__ import annotations

import html
import io
import os
import re
import shutil
import sqlite3
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import parse_qsl

import pytest

import ui.app as app_module
from core.audit.invariants import check_report_text
from core.casework import jobs, protect
from core.db import connect
from core.pipeline import StoredVerdictInvalid
from core.review import activity, audit_log
from core.support import errors as support_errors
from tests.test_page_faults import built  # noqa: F401
from tests.test_read_more import app as demo  # noqa: F401
from tests.test_read_more import get as demo_page
from tests.test_screen_key import ask, cookie_of
from ui import error_pages
from ui.app import MAX_BODY, MAX_UPLOAD, App, Request
from ui.server import _UNEXPECTED_PAGE, _Handler, make_server

HOST = {"host": "127.0.0.1:8765"}
PHRASE = "correct horse battery staple"
PERSON = {"name": "Quentin Vale", "who": "new"}
SECRET = "zebra-secret-value"  # never a real one: what a passphrase or key box held


def get(app: App, path: str, /, **query: str):  # noqa: ANN201
    return app.handle(Request("GET", path, query, dict(HOST)))


def post(app: App, path: str, headers: dict | None = None, /, **form: str):  # noqa: ANN201
    form.setdefault("token", app.token)
    return app.handle(Request("POST", path, {}, {**HOST, **(headers or {})}, form))


def words(page: str) -> str:
    """What a page's own part says, folds and boxes included, without the bar and the notices."""
    own = page.split("<div class='pg-errors'>", 1)[1]
    own = re.sub(r"</?(?:span|a|strong)\b[^>]*>", "", own)
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", own)).split())


def solid(page: str) -> list[tuple[str, str]]:
    """The solid buttons of a page: address (or form) and words."""
    own = page.split("<div class='pg-errors'>", 1)[1]
    links = re.findall(r"<a class='button primary' href='([^']*)'>([^<]*)</a>", own)
    forms = re.findall(r"<button type='submit' class='primary'>([^<]*)</button>", own)
    return [(html.unescape(h), w) for h, w in links] + [("form", w) for w in forms]


@pytest.fixture
def home(built, tmp_path) -> Path:  # noqa: F811
    """A cases folder with one case, U.S. v. Petrov, in the folder "one"."""
    folder = tmp_path / "cases" / "one"
    folder.mkdir(parents=True)
    shutil.copy(built, folder / "case.db")
    app_module.cases.Case(folder / "case.db").save_settings(name="U.S. v. Petrov")
    return folder.parent


@pytest.fixture
def app(home, tmp_path) -> App:
    a = App(home=home, port=8765, expert="Test Expert", model_check=None,
            cloud_config=tmp_path / "cloud.json")  # fmt: skip
    post(a, "/case/open", case="one")
    a.flash = None
    return a


@pytest.fixture
def server(home, tmp_path, monkeypatch):  # noqa: ANN201
    """The real server on that case, so a page that fails is answered as in the app."""
    monkeypatch.setenv("HOME", str(tmp_path))
    s = make_server(home=home, port=0, expert="Test Expert")
    s.app.open_case(app_module.cases.list_cases(home)[0])
    support_errors.clear()
    yield s
    s.server_close()


def boom(*_a, **_k):  # noqa: ANN002, ANN003, ANN201
    raise RuntimeError("tangerine-canary: words of a message")


# ---------------------------------------------------------------- an address that opens nothing


def test_an_address_mabillon_does_not_have_says_so_and_how_to_get_there(app) -> None:
    r = get(app, "/nope")
    assert r.status == 404
    said = words(r.text)
    assert said.startswith("Page not found Mabillon has no page at the address /nope.")
    assert "Nothing in your case was changed." in said and "404" not in said
    assert "A link that does not open says nothing about what is on the phones." in said
    assert solid(r.text) == [("/", "Go to Case overview")]
    assert "<form method='get' action='/claims' class='k-find' role='search'>" in r.text
    for way in ("/selection", "/cases", error_pages.BUG_REPORT):
        assert f"href='{way}'" in r.text


@pytest.mark.parametrize(
    ("path", "opens", "way"),
    [
        ("/claim", "a claim", "/claims"),
        ("/evidence", "a record", "/claims"),
        ("/selection/context", "a message", "/selection"),
        ("/exhibit", "an exhibit", "/exhibits"),
        ("/exhibit/match", "a line of an exhibit", "/exhibits"),
    ],
)
def test_a_link_that_opens_nothing_never_reads_as_a_finding(app, path, opens, way) -> None:
    r = get(app, path, id="x")
    said = words(r.text)
    assert r.status == 404 and said.startswith(f"This link does not open {opens} ")
    assert "Nothing in your case was changed." in said and "such" not in said
    assert [href for href, _ in solid(r.text)] == [way]
    if path not in ("/claim", "/exhibit"):  # what stands for a record of a phone
        assert "That is about the link, not the phones. It does not mean a " in said


def test_every_link_the_app_can_refuse_has_its_words() -> None:
    source = Path(app_module.__file__).read_text(encoding="utf-8")
    given = set(re.findall(r'_not_found\([\w.()]+, "([^"]+)"\)', source))
    assert len(given) > 6 and given <= {*error_pages.LINKS, error_pages.NO_LETTER, "no such page"}


def test_every_page_has_the_name_these_pages_call_it() -> None:
    """A page of the case with no name here would read "opening this page", and a form on it would
    have no way back."""
    pages, files = set(error_pages.PAGES), error_pages.FILES
    assert set(activity.PAGES) <= pages | set(files) and not pages & set(files)
    assert set(files.values()) <= pages


def test_with_no_case_open_or_no_name_given_the_page_still_leads_on(app, home) -> None:
    app.case = None
    r = post(app, "/signin/start")  # an address of an account, with accounts off
    said = words(r.text)
    assert r.status == 404 and solid(r.text) == [("/cases", "Go to Cases")]
    assert "Nothing was changed. Go to Cases" in said and "Open the case in Cases first" in said
    r = get(App(home / "one" / "case.db", port=8765), "/nope")
    assert r.status == 404 and solid(r.text) == [("/", "Go to Case overview")]
    assert "This Mabillon was started on one case." in words(r.text)


def test_the_address_is_shown_as_text_and_cut_when_it_is_long(app) -> None:
    page = get(app, "/<b>x</b>&leader").text
    assert "/&lt;b&gt;x&lt;/b&gt;&amp;leader" in page and "<b>x</b>" not in page
    long = get(app, "/" + "a" * 5000).text
    assert "a" * 199 + "…" in long and "a" * 300 not in long


def test_a_letter_that_is_not_drafted_leads_to_the_page_that_says_why(app, monkeypatch) -> None:
    monkeypatch.setattr("core.report.letter.needs_request", lambda conn: [])
    r = get(app, "/request-letter.txt")
    assert r.status == 404 and solid(r.text) == [("/request-letter", "Go to Request letter")]
    assert words(r.text).startswith("There is no letter to save")


# ---------------------------------------------------------------- Mabillon failed


def test_a_page_that_fails_is_named_and_says_what_is_true(server, monkeypatch) -> None:
    monkeypatch.setattr(app_module.gaps_page, "gaps_page", boom)
    status, headers, page = ask(server, "GET", "/gaps?day=2&path=x", cookie_of(server))
    said = words(page)
    assert status == 500 and headers["Referrer-Policy"] == "same-origin"
    assert said.startswith("This page could not be shown Mabillon hit an unexpected error while "
                           "opening Gaps. Nothing you saved was changed.")  # fmt: skip
    assert solid(page) == [("/gaps?day=2&path=x", "Try again")]
    assert "tangerine" not in page and "RuntimeError" not in page and "500" not in said
    assert "Never send case content" in said and "support@getmabillon.com" in said
    assert f"href='{error_pages.BUG_REPORT}'>Read and save it" in page
    assert "class='casename'" in page and "<nav class='tabs'" in page  # in Mabillon's own frame
    assert support_errors.recent()[-1].types == ("RuntimeError",)


def test_a_button_that_fails_never_says_that_nothing_changed(server, monkeypatch) -> None:
    monkeypatch.setattr(App, "_decide", boom)
    form = {"token": server.app.token, "id": "x", "reason": "Matches <the> export.",
            "next": "/claim?id=C05#ev"}  # fmt: skip
    body = "&".join(f"{k}={app_module.pages.urlquote(v, safe='')}" for k, v in form.items())
    status, _, page = ask(server, "POST", "/evidence/decide", cookie_of(server), body)
    said = words(page)
    assert status == 500 and said.startswith("Mabillon could not finish that step")
    assert "cannot tell whether your last step was saved" in said
    assert "Check what is saved before you repeat the step." in said
    assert "Nothing" not in said and "tangerine" not in page
    assert solid(page) == [("/claim?id=C05#ev", "Go back and check")]
    assert "readonly>Matches &lt;the&gt; export.</textarea>" in page


def test_the_plain_page_stays_for_when_the_frame_fails_too(server, monkeypatch) -> None:
    monkeypatch.setattr(app_module.gaps_page, "gaps_page", boom)

    def again(self):  # noqa: ANN001, ANN202
        raise ValueError("the frame")

    monkeypatch.setattr(App, "_page_again", again)
    status, headers, page = ask(server, "GET", "/gaps", cookie_of(server))
    assert status == 500 and page == _UNEXPECTED_PAGE
    assert "default-src 'none'" in headers["Content-Security-Policy"]
    assert support_errors.recent()[-1].types == ("RuntimeError",)  # the first error is kept
    # and for a request that was never read: there is nothing to name
    handler = object.__new__(_Handler)
    assert handler._failed().body.decode() == _UNEXPECTED_PAGE


def test_a_file_that_fails_leads_back_to_its_page_and_never_asks_for_itself(app) -> None:
    """In Mabillon's own window a download returns to the page it was asked from: a "Try again"
    that asked for the file would save it on every return."""
    for asked, page in (
        (Request("GET", "/report", {"download": "1"}), "/report"),
        *((Request("GET", path), page) for path, page in error_pages.FILES.items()),
    ):
        r = app.failed(asked)
        name = error_pages.PAGES[page]
        assert solid(r.text) == [(page, f"Go back to {name}")], asked.path
        assert words(r.text).startswith("This file could not be saved")


def test_what_the_last_form_did_is_still_said_when_the_next_page_fails(app, monkeypatch) -> None:
    assert post(app, "/person/add", next="/identities", **PERSON).status == 303
    said = app.flash[0]
    monkeypatch.setattr(app_module.identity_pages, "identities_page", boom)
    asked = Request("GET", "/identities", {}, dict(HOST))
    with pytest.raises(RuntimeError):
        app.handle(asked)
    assert html.escape(said) in app.failed(asked).text
    assert app.flash is None


def test_a_backup_that_cannot_be_written_is_no_fault_of_mabillons(
    app, tmp_path, monkeypatch
) -> None:
    (tmp_path / "a-file").write_text("x")
    support_errors.clear()
    places = [str(tmp_path / "a-file" / "b")]
    if os.name != "nt":  # Windows reads ~name as a folder beside your own, whoever it names
        places.append("~nobody-has-this-name/b")
    for to in places:
        r = post(app, "/case/backup", next="/setup?open=backup", to=to)
        assert (r.status, r.header("Location")) == (303, "/setup?open=backup")
        assert app.flash == (
            "Not recorded: Mabillon cannot make a folder there. Check that the drive is "
            "connected, or choose another place",
            True,
        )

    def full(*_a, **_k):  # noqa: ANN002, ANN003, ANN202
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(app_module.backup, "back_up", full)
    post(app, "/case/backup", next="/setup?open=backup", to=str(tmp_path))
    assert "the backup did not finish, so nothing of it was kept. Check for free" in app.flash[0]
    assert support_errors.recent() == []


# ---------------------------------------------------------------- a case that is not there


def _files(folder: Path) -> list[str]:
    return sorted(str(p.relative_to(folder)) for p in folder.rglob("*"))


@pytest.mark.parametrize("lost", ["folder", "file"])
def test_a_case_that_is_gone_says_where_mabillon_looked_and_opens_when_it_is_back(
    app, home, lost
) -> None:
    here = home / "one" if lost == "folder" else home / "one" / "case.db"
    away = here.with_name("away") if lost == "folder" else here.with_name("other.db")
    here.rename(away)
    before = _files(home)
    r = get(app, "/claims", q="march", path="x")
    said = words(r.text)
    assert r.status == 404 and said.startswith(f"Case {lost} not found Mabillon looked for ")
    assert "U.S. v. Petrov" in said and str(home / "one") in said
    assert "Nothing was changed. The case is closed until" in said
    assert solid(r.text) == [("/claims?q=march&path=x", "Try again")]
    assert "class='casename'" not in r.text and app.case is None
    assert get(app, "/cases").status == 200 and app.case is None  # Cases works
    assert get(app, "/help").status == 200  # and so does Help
    for path in ("/", "/nope", "/report", "/request-letter.txt"):
        assert "Try again" in get(app, path).text
    assert _files(home) == before  # Mabillon put nothing in its place
    away.rename(here)
    r = get(app, "/claims", q="march")
    assert r.status == 200 and app.case is not None and "Opened U.S. v. Petrov." in r.text
    conn = connect(app.case.db)
    assert audit_log.verify_chain(conn)
    conn.close()


def test_a_button_pressed_while_the_case_is_gone_keeps_what_was_typed(app, home) -> None:
    (home / "one").rename(home / "away")
    r = post(app, "/person/add", next="/identities", for_case="one", **PERSON)
    said = words(r.text)
    assert r.status == 404 and "Your last step was not saved. The case is closed until" in said
    assert "Nothing was changed" not in said and "readonly>Quentin Vale</textarea>" in r.text
    assert solid(r.text) == [("/identities", "Try again")]
    (home / "away").rename(home / "one")  # pressed again when it is back: it is recorded
    r = post(app, "/person/add", next="/identities", for_case="one", **PERSON)
    assert r.status == 303 and app.flash[0].startswith("Added Quentin Vale.")


def test_an_audit_on_a_case_that_goes_is_stopped_and_its_run_is_left_to_it(app, home) -> None:
    conn = connect(app.case.db)
    conn.execute(
        "INSERT INTO pipeline_runs VALUES ('r1', 't', NULL, 'running', '', '', '', '{}', '')"
    )
    conn.commit()
    conn.close()
    job = app.jobs.current = jobs.Job("audit", app.case.db, total=3)
    (home / "one").rename(home / "away")
    said = words(get(app, "/run").text)
    assert "The audit that was running stops. You can resume it" in said and job.stop.is_set()

    def running() -> int:
        c = connect(home / "one" / "case.db")
        n = c.execute("SELECT COUNT(*) FROM pipeline_runs WHERE status = 'running'").fetchone()[0]
        c.close()
        return n

    (home / "away").rename(home / "one")
    assert get(app, "/claims").status == 200 and running()  # it ends its own run
    job.end("stopped", "")
    app.open_case(app.case)
    assert not running()  # nothing runs it now


def test_a_locked_case_that_comes_back_asks_for_its_passphrase(app, home) -> None:
    post(app, "/case/new", name="Sealed", encrypt="1", passphrase=PHRASE, passphrase2=PHRASE)
    app.recovery = None
    db = app.case.db
    db.rename(db.with_name("other.db"))
    assert get(app, "/claims").status == 404 and protect.is_locked(app_module.cases.Case(db))
    db.with_name("other.db").rename(db)
    r = post(app, "/person/add", next="/identities", **PERSON)
    assert (r.status, r.header("Location")) == (303, "/cases") and app.case is None
    assert app.flash[0].startswith("Nothing was saved. Not opened: this case is locked")


def _tamper(db: Path) -> None:
    conn = connect(db)
    conn.execute("DROP TRIGGER IF EXISTS audit_log_no_update")
    conn.execute("UPDATE audit_log SET payload_json = '{}' WHERE seq = 1")
    conn.commit()
    conn.close()


def test_a_case_changed_while_it_was_gone_does_not_open(app, home) -> None:
    (home / "one").rename(home / "away")
    get(app, "/claims")
    _tamper(home / "away" / "case.db")
    (home / "away").rename(home / "one")
    r = get(app, "/claims")
    assert (r.status, r.header("Location")) == (303, "/cases") and app.case is None
    assert "Not opened: the audit log" in app.flash[0]


def test_an_encrypted_case_changed_while_it_was_gone_is_locked(app, home) -> None:
    post(app, "/case/new", name="Sealed", encrypt="1", passphrase=PHRASE, passphrase2=PHRASE)
    app.recovery = None
    case, away = app.case, home.parent / "away"
    _tamper(case.db)
    case.folder.rename(away)
    assert get(app, "/claims").status == 404
    assert not protect.is_locked(case)  # nothing is there to lock
    away.rename(case.folder)
    assert get(app, "/claims").status == 303 and app.case is None and protect.is_locked(case)
    assert "this case is locked" in app.flash[0]  # as any encrypted case that is not open
    post(app, "/case/open", case="sealed", passphrase=PHRASE)
    assert "Not opened: the audit log" in app.flash[0]
    assert app.case is None and protect.is_locked(case)


def test_opening_another_case_ends_the_wait_for_the_one_that_is_gone(app, home) -> None:
    post(app, "/case/new", name="Two")
    post(app, "/case/open", case="one")
    (home / "one").rename(home.parent / "away")
    r = get(app, "/cases")  # noticed on Cases itself: it says so, with the way back
    assert r.status == 200 and "Case closed: case.db is not in" in r.text
    assert '<a href="/">Try again</a>' in r.text
    assert "Case folder not found" in get(app, "/").text
    assert "Case closed" not in get(app, "/cases").text  # said once
    post(app, "/case/open", case="two")
    assert app.case.name == "Two" and get(app, "/setup").status == 200


def test_one_case_database_opens_again_without_a_restart(built, tmp_path) -> None:  # noqa: F811
    db = tmp_path / "some.db"
    shutil.copy(built, db)
    app = App(db, expert="Test Expert", port=8765)
    db.rename(tmp_path / "away.db")
    page = get(app, "/claims").text
    assert "Open another case" not in page and "href='/cases'>All cases" not in page
    assert "start Mabillon on that copy" in words(page)
    for _ in range(2):  # the only way back there, so it stays
        assert '<a href="/">Try again</a>' in get(app, "/cases").text
    (tmp_path / "away.db").rename(db)
    assert get(app, "/cases").status == 200 and app.case is not None


def test_a_file_that_does_not_open_closes_no_case_and_stops_no_audit(app, monkeypatch) -> None:
    """A sync program may hold the file for a moment: the audit has it open and goes on."""
    job = app.jobs.current = jobs.Job("audit", app.case.db, total=3)
    real, db = app_module.connect_existing, app.case.db

    def shut(path):  # noqa: ANN001, ANN202
        if Path(path) == db:
            raise sqlite3.OperationalError("unable to open database file")
        return real(path)

    monkeypatch.setattr(app_module, "connect_existing", shut)
    r = get(app, "/claims")
    said = words(r.text)
    assert r.status == 500 and said.startswith("Case file could not be opened")
    assert "What kept it shut unable to open database file" in said
    assert get(app, "/cases").status == 200  # Cases works
    monkeypatch.undo()
    assert app.case is not None and not job.stop.is_set() and get(app, "/claims").status == 200


def test_a_drive_that_does_not_answer_closes_the_case(app, monkeypatch) -> None:
    folder = app.case.folder
    real = Path.is_file, Path.is_dir

    def dead(which):  # noqa: ANN001, ANN202
        def ask_it(self) -> bool:  # noqa: ANN001
            if self == folder or folder in self.parents:
                raise OSError(5, "Input/output error")
            return real[which](self)

        return ask_it

    monkeypatch.setattr(Path, "is_file", dead(0))
    # a folder that is there and may not be read: the case is not said to be gone, and a page
    # from before a restart does not need it, open or closed
    old = {"token": "old", "for_case": "one", "next": "/claim?id=C05"}
    assert post(app, "/flag/add", **old).status == 403 and app.case is not None
    r = get(app, "/claims")
    assert r.status == 500 and words(r.text).startswith("Case file could not be opened")
    assert "Input/output" not in r.text and app.case is None
    assert post(app, "/flag/add", **old).status == 403
    monkeypatch.setattr(Path, "is_dir", dead(1))
    assert words(get(app, "/claims").text).startswith("Case folder not found")


def test_cases_says_why_a_case_was_closed_only_as_far_as_it_is_known(app, monkeypatch) -> None:
    monkeypatch.setattr(app_module, "_lost", lambda db: "shut")
    said = html.unescape(re.sub(r"<[^>]+>", " ", get(app, "/cases").text))
    assert f"Case closed: Mabillon cannot read the folder {app._gone.case.folder}." in said
    assert "case.db is not in" not in said


def test_an_upload_to_a_case_that_is_gone_ends_on_the_page_that_says_so(app, home) -> None:
    (home / "one").rename(home / "away")
    asked = Request("POST", "/case/import", {}, dict(HOST))
    r = app.handle_upload(asked, io.BytesIO(b"x"), 1)
    assert (r.status, r.header("Location")) == (303, "/setup?open=files#files")
    page = get(app, "/setup", open="files").text
    assert "Not imported: the case was closed." in page and "Case folder not found" in page


# ---------------------------------------------------------------- a step that was not saved


def test_a_button_from_before_a_restart_shows_what_was_typed_and_leads_back(app) -> None:
    why = "Matches the <message> the leader deleted."
    r = post(app, "/evidence/decide", token="an earlier one", for_case="one", reason=why,
             next="/claim?id=C05#ev-1")  # fmt: skip
    said = words(r.text)
    assert r.status == 403 and said.startswith("Your last step was not saved Mabillon was rest")
    assert "Everything you saved before is still in the case." in said and "403" not in said
    assert solid(r.text) == [("/claim?id=C05#ev-1", "Go back to C05")]
    assert f"readonly>{html.escape(why)}</textarea>" in r.text


def test_these_pages_need_nothing_from_a_case_whose_log_is_broken(app) -> None:
    _tamper(app.case.db)
    r = post(app, "/evidence/decide", token="old", for_case="one", next="/claim?id=C05")
    assert r.status == 403 and solid(r.text) == [("/claim?id=C05", "Go back to the claim")]
    assert app.failed(Request("GET", "/gaps", {}, dict(HOST))).status == 500
    r = get(app, "/nope")  # as for every page then: the case closes, and Cases says why
    assert (r.status, r.header("Location")) == (303, "/cases") and app.case is None


@pytest.mark.parametrize(
    ("back", "way"),
    [
        ("/claim?id=C99", ("/claims", "Go to Claims")),  # no such claim in this case
        ("/gaps", ("/gaps", "Go back to Gaps")),
        ("/cases", ("/cases", "Go to All cases")),
        ("//elsewhere.example/claims", ("/", "Go to Case overview")),
        ("https://elsewhere.example/", ("/", "Go to Case overview")),
        ("/nope", ("/", "Go to Case overview")),
        ("", ("/exhibits", "Go back to Exhibits")),  # from the browser's own word for it
    ],
)
def test_the_way_back_is_a_page_of_this_screen(app, back, way) -> None:
    sent = {"referer": "http://127.0.0.1:8765/exhibits"}
    r = post(app, "/flag/add", sent, token="old", for_case="one", next=back)
    assert solid(r.text) == [way]
    r = post(app, "/flag/add", {"referer": "http://elsewhere.example/claims"}, token="old")
    assert solid(r.text) == [("/", "Go to Case overview")]


def test_a_page_of_a_case_that_is_not_open_leads_to_that_case(app) -> None:
    post(app, "/case/new", name="Two")
    form = {"token": "old", "next": "/claim?id=C05", "reason": "Matches."}
    r = post(app, "/evidence/decide", for_case="one", **form)
    assert solid(r.text) == [("/cases", "Go to All cases")]
    assert "That page was for U.S. v. Petrov. Open that case, then do" in words(r.text)
    app.case = None  # after a restart no case is open
    r = post(app, "/evidence/decide", for_case="one", **form)
    assert solid(r.text) == [("/cases", "Go to Cases")]
    assert "still in the case. That page was for U.S. v. Petrov. Open" in words(r.text)
    r = post(app, "/evidence/decide", for_case="gone", **form)
    assert "That page was for another case." in words(r.text)
    r = post(app, "/case/open", for_case="one", **{**form, "next": "/cases"})
    assert "still in your cases." in words(r.text) and "That page was for" not in r.text


SECRET_BOXES = ("passphrase", "passphrase2", "current", "new", "new2", "api_key", "token")


def test_no_page_shows_a_passphrase_a_key_or_a_token(app, home) -> None:
    source = Path(app_module.__file__).read_text(encoding="utf-8")
    actions = re.findall(r'^\s+"(/[a-z/_]+)":', source, re.M)  # App._post, by address
    assert len(actions) > 40 and set(error_pages.TYPED_IN) <= set(actions)
    boxes = {b for form in error_pages.TYPED_IN.values() for b in form}
    assert not (boxes | {"reason", "note"}) & set(SECRET_BOXES)
    form = {b: f"{SECRET}-{b}" for b in SECRET_BOXES} | {"for_case": "one", "status": "edited"}
    asked = [Request("POST", a, {}, dict(HOST), dict(form)) for a in actions]
    for req in asked:
        assert SECRET not in app.handle(req).text and SECRET not in app.failed(req).text, req.path
    (home / "one").rename(home / "away")
    for req in asked:
        if req.path not in app_module.NO_CASE_POST:
            r = app.handle(Request("POST", req.path, {}, dict(HOST), form | {"token": app.token}))
            assert SECRET not in r.text, req.path


class _Boxes(HTMLParser):
    """The boxes a person types in, in the forms of a page that save something."""

    def __init__(self) -> None:
        super().__init__()
        self.form = ""
        self.typed: set[tuple[str, str]] = set()
        self.secret: set[tuple[str, str]] = set()

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        has = dict(attrs)
        if tag == "form":
            self.form = (has.get("action") or "") if has.get("method") == "post" else ""
        if not self.form or tag not in ("input", "textarea"):
            return
        kind = has.get("type", "text") if tag == "input" else tag
        if kind in ("text", "textarea", "date", "number"):
            self.typed.add((self.form, str(has["name"])))
        elif kind == "password":
            self.secret.add((self.form, str(has["name"])))

    def handle_endtag(self, tag: str) -> None:
        if tag == "form":
            self.form = ""


def test_every_box_a_person_types_in_is_shown_back_and_no_secret_is(demo) -> None:  # noqa: F811
    """A box these pages do not know would lose what was typed in it without a word."""
    demo.set_expert("Test Expert")
    boxes = _Boxes()

    def shown(address: str) -> str:
        path, _, query = address.partition("?")
        return demo_page(demo, path, **dict(parse_qsl(query)))

    def first(address: str, link: str) -> str:
        """The first link of that kind on a page: a page that opens one thing at a time."""
        found = re.search(rf"href=['\"]({re.escape(link)}[^'\"#]+)", shown(address))
        assert found, (address, link)
        return html.unescape(found[1])

    paths = [
        "/cases?new=1",
        "/claim?id=C05",
        "/exhibits",
        "/gaps",
        "/timeline",
        "/log",
        "/activity",
    ]
    paths += ["/", "/identities", "/report", "/request-letter", "/account", "/help", "/setup"]
    paths += [f"/setup?open={step}" for step in ("files", "model", "claims", "owners", "run")]
    paths += [
        first("/claim/new", "/claim/new?paragraph="),
        first("/claim?id=C05", "/evidence?id="),
        first("/exhibits", "/exhibit?id="),
        "/identities?account=acct:item1:Telegram:5551234&person=person:dev:item2:owner",
    ]
    for address in paths:
        boxes.feed(shown(address))
    decisions = {("/evidence/decide", "reason"), ("/verdict", "note"), ("/flag/add", "record")}
    assert decisions < boxes.typed and len(boxes.typed) > 15 and boxes.secret
    filled_in = {("/claim/add", "id")}  # by Mabillon, with the next free number
    for form, box in sorted(boxes.typed - filled_in):
        assert error_pages.typed_in(form, {box: "x", "status": "edited"}), (form, box)
    for form, box in sorted(boxes.secret):
        assert not error_pages.typed_in(form, {box: "x", "status": "edited"}), (form, box)


def test_a_form_with_several_boxes_shows_each_under_its_name(app) -> None:
    typed = {"name": "The March meeting", "first_day": "2026-03-03", "defined_as": "on March 3"}
    r = post(app, "/event/add", token="old", next="/setup", **typed)
    labels = re.findall(r"<label for='typed-\d'>([^<]+)</label>", r.text)
    assert labels == ["Event", "First day", "The words that define it"]  # an empty box is not shown
    assert re.findall(r"readonly>([^<]*)</textarea>", r.text) == list(typed.values())
    # one form for several phones names each box after its phone
    r = post(app, "/stipulate", token="old", **{"person.dev:1": "Ann Vale", "person.dev:2": "Bo"})
    assert re.findall(r"readonly>([^<]*)</textarea>", r.text) == ["Ann Vale", "Bo"]
    # a claim accepted as it stands, or removed, had nothing typed in it
    r = post(app, "/claim/edit", token="old", next="/setup", status="accepted", text="PETROV ...")
    assert "<textarea" not in r.text and "What you typed" not in r.text


def test_a_button_this_mabillon_does_not_have_saves_nothing_and_says_so(app) -> None:
    r = post(app, "/claim/hide", next="/claims", reason="Not our phone.")
    said = words(r.text)
    assert r.status == 404 and said.startswith("Your last step was not saved")
    assert solid(r.text) == [("/claims", "Go back to Claims")] and "Not our phone." in said


def test_a_form_the_browser_hides_the_sender_of_is_refused_on_a_page(app) -> None:
    r = post(app, "/person/add", {"origin": "null"}, next="/identities", **PERSON)
    assert r.status == 403 and solid(r.text) == [("/", "Go to Case overview")]
    assert "Nothing was saved." in words(r.text) and "Quentin" not in r.text
    # a request that names another host gets one bare line: another site could read that answer
    r = app.handle(Request("GET", "/nope", {}, {"host": "elsewhere.example"}))
    assert r.status == 400 and "<" not in r.text and app.token not in r.text


def test_more_than_mabillon_takes_is_refused_on_a_page(server) -> None:
    cookie = {**cookie_of(server), "Referer": f"http://127.0.0.1:{server.app.port}/exhibits"}
    status, headers, page = ask(server, "POST", "/exhibit/add", cookie, "text=" + "a" * MAX_BODY)
    assert status == 413 and "Content-Security-Policy" in headers and "aaaa" not in page
    assert words(page).startswith("That is too much text for one form")
    assert solid(page) == [("/exhibits", "Go back to Exhibits")]
    asked = Request("POST", "/case/import", {}, {"host": f"127.0.0.1:{server.app.port}"})
    r = server.app.handle_upload(asked, io.BytesIO(b"x"), MAX_UPLOAD + 1)
    assert r.status == 413 and words(r.text).startswith("This file is too large")
    assert solid(r.text) == [("/setup?open=files#files", "Go back to Set up and run")]


# ---------------------------------------------------------------- a check held it back


def test_a_page_a_check_holds_back_says_what_the_check_found(app, monkeypatch) -> None:
    def says_it(conn, page, *_a):  # noqa: ANN001, ANN002, ANN202
        return page.wrap("Gaps", "<p>The leader sent it.</p>")

    monkeypatch.setattr(app_module.gaps_page, "gaps_page", says_it)
    support_errors.clear()
    r = get(app, "/gaps")
    said = words(r.text)
    assert r.status == 500 and said.startswith("Mabillon held this page back A check found words")
    assert "What the check found report says 'leader':" in said
    assert solid(r.text) == [("/", "Go to Case overview")]
    check_report_text(app_module.TEXTAREA.sub("", r.text))
    assert support_errors.recent()[-1].types[0].endswith("InvariantViolation")


def test_the_letter_is_held_back_the_same_way(app, monkeypatch) -> None:
    monkeypatch.setattr("core.report.letter._what_was_produced", lambda srcs: "The leader did.")
    r = get(app, "/request-letter.txt")
    assert r.status == 500 and words(r.text).startswith("Mabillon held the letter back A check fo")
    assert solid(r.text) == [("/request-letter", "Go back to Request letter")]


def test_a_stored_verdict_no_page_can_show_offers_the_one_repair(app, monkeypatch) -> None:
    def refused(*_a, **_k):  # noqa: ANN002, ANN003, ANN202
        raise StoredVerdictInvalid("the stored verdict on C05 breaks the verdict contract.")

    monkeypatch.setattr(app_module.pages, "claims_queue", refused)
    r = get(app, "/claims", q="march")
    assert r.status == 409 and solid(r.text) == [("form", "Re-run the verdicts")]
    assert "The stored verdict on C05 breaks the verdict contract." in words(r.text)
    assert 'name="next" value="/claims?q=march"' in r.text  # and back to the page asked for


# ---------------------------------------------------------------- names


def test_a_case_named_with_a_word_mabillon_never_says_still_gets_its_pages(app, home) -> None:
    post(app, "/case/new", name="U.S. v. <i>Leader</i>")
    folder = app.case.folder
    assert get(app, "/nope").status == 404
    assert app.failed(Request("GET", "/gaps", {}, dict(HOST))).status == 500
    assert post(app, "/evidence/decide", token="old", for_case=folder.name).status == 403
    folder.rename(home.parent / "away")  # out of the cases folder, so no list has its name
    r = get(app, "/claims")
    assert r.status == 404 and "U.S. v. <i>Leader</i>" in words(r.text)
    app.case = None
    r = post(app, "/evidence/decide", token="old", for_case="one", reason="deleted")
    assert r.status == 403


def test_each_page_has_one_title_one_solid_button_and_no_script(app) -> None:
    page = app._page()
    way = "/claims", "Go to Claims"
    typed = [("Note", "x")]
    db = Path("/cases/one/case.db")
    drawn = [
        *(error_pages.not_found(page, "/x", what) for what in error_pages.LINKS),
        error_pages.not_found(page, "/x", "no such page"),
        error_pages.not_found(page, "/x", error_pages.NO_LETTER),
        *(error_pages.broken(page, path, path) for path in ("/", "/cases", "/gaps", "/help")),
        error_pages.broken_step(page, "/claims", typed),
        error_pages.held_back(page, "/", "this page", "why"),
        error_pages.held_back(page, "/claims", "the letter", "why", way),
        *(error_pages.moved(page, "one", db, lost, "/") for lost in ("folder", "file", "shut")),
        error_pages.old(page, way, typed),
        error_pages.no_such_step(page, way, typed),
        error_pages.not_ours(page),
        *(error_pages.too_large(page, way, file=file) for file in (True, False)),
        error_pages.stored_verdict_page(page, "why", "/claims"),
    ]
    for body in drawn:
        own = body.split("<div class='pg-errors'>", 1)[1]
        assert len(solid(body)) == 1 and own.count("<h1>") == 1, words(body)[:60]
        assert not re.search(r"<script|\sstyle=|\son[a-z]+=", own)


def test_the_server_answers_one_failed_request_and_then_the_next(server, monkeypatch) -> None:
    monkeypatch.setattr(app_module.gaps_page, "gaps_page", boom)
    assert ask(server, "GET", "/gaps", cookie_of(server))[0] == 500
    status, _, page = ask(server, "GET", "/claims", cookie_of(server))
    assert status == 200 and "unexpected error" not in page
