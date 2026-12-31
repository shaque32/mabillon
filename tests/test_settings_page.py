"""Settings (/account, ui/account_page.py): the name every decision carries, where the AI runs,
the key for every case on this computer, the cases folder and the version, with or without a case
open. While sign-in is on it also holds the sign-in: against the fake license server of
tests/test_account_screen.py; nothing connects.

Each state is drawn through App.handle. Synthetic names, keys and cases only."""

from __future__ import annotations

import html
import json
import re
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import parse_qsl, urlsplit

import pytest

import account
from account import flow
from account import license as lic
from core import build
from core.audit import rules
from core.casework import cases, jobs
from core.db import connect
from core.llm import cloud
from tests.deciding import drawn_now
from tests.test_account import NOW, make
from tests.test_account_screen import Browser, FakeServer, signin
from tests.test_read_more import app as demo  # noqa: F401 - the scripted demo, one per module
from ui import account_page
from ui import standing as S
from ui.app import NEEDS_NO_JOB, App, Request

PORT = 8765
KEY = "sk-ant-PLANTED-" + "q7Zr" * 10
OTHER_KEY = "sk-ant-SEALED-" + "w3Xy" * 10
PASS = "correct horse battery staple"
STEP_2 = "step 2 of Set up and run"


class Screen:
    """The app as installed: no case, no name, no key, and its own files under one folder."""

    def __init__(self, root: Path) -> None:
        self.config = root / "settings" / "cloud.json"
        self.name_file = root / "settings" / "examiner.json"
        self.app = App(
            home=root / "cases",
            port=PORT,
            model_check=None,
            cloud_config=self.config,
            name_file=self.name_file,
        )

    def open(self, path: str = "/account", **query: str) -> str:
        r = send(self.app, "GET", path, query)
        assert r.status == 200, (path, r.status, r.header("Location"))
        return r.text

    def post(self, path: str, **form: str):  # noqa: ANN202
        return send(self.app, "POST", path, {}, form)

    def name(self, typed: str):  # noqa: ANN202 - as the page's own form sends it
        return self.post("/expert", name=typed, next="/account#name")

    def key(self, pasted: str = KEY):  # noqa: ANN202
        return self.post("/cloud/key", api_key=pasted, next="/account#key")

    def remove_key(self):  # noqa: ANN202
        return self.post("/cloud/key/remove", next="/account#key")

    def case(self, **form: str) -> None:
        """A case the examiner made, named Synthetic settings case."""
        self.post("/expert", name="Dana Reyes")
        self.post("/case/new", name="Synthetic settings case", **form)
        assert self.app.case is not None

    def logged(self, action: str = "%") -> list[tuple[str, dict]]:
        conn = connect(self.app.case.db)  # type: ignore[union-attr]
        try:
            rows = conn.execute(
                "SELECT actor, payload_json FROM audit_log WHERE action LIKE ? ORDER BY seq",
                (action,),
            )
            return [(actor, json.loads(payload)) for actor, payload in rows]
        finally:
            conn.close()


def send(app: App, method: str, path: str, query: dict, form: dict | None = None):  # noqa: ANN201
    form = {"token": app.token, **(form or {})}
    host = {"host": f"127.0.0.1:{app.port}"}
    return app.handle(Request(method, path, query, host, form if method == "POST" else {}))


@pytest.fixture(autouse=True)
def no_key_outside(monkeypatch):
    for name in ("ANTHROPIC_API_KEY", "MABILLON_ANTHROPIC_API_KEY", "BAKER_ANTHROPIC_API_KEY"):
        monkeypatch.delenv(name, raising=False)


@pytest.fixture
def screen(tmp_path) -> Screen:
    return Screen(tmp_path)


def words(markup: str) -> str:
    """What a piece of the page reads as."""
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", markup)).split())


def reads(markup: str) -> str:
    """The same, with no space where a tag is drawn inside a word or before a full stop."""
    return " ".join(html.unescape(re.sub(r"<[^>]+>", "", markup)).split())


def own(page: str) -> str:
    """The page under the bar."""
    return page.split("<main", 1)[1]


def stands(page: str) -> list[tuple[str, bool]]:
    """The lines under the title: how things stand, and whether each waits on the examiner."""
    top = page.split("<header class='k-head'>", 1)[1].split("</header>", 1)[0]
    lines = re.findall(r"<div class='k-state'><p( class=k-you)?>(.*?)</p>(.*?)</div>", top)
    return [
        (reads(line) + (f" {reads(more[1])}" if (more := small(rest)) else ""), bool(you))
        for you, line, rest in lines
    ]


def small(rest: str) -> re.Match[str] | None:
    return re.match(r"<small>(.*?)</small>", rest)


def section(page: str, id: str) -> str:
    return page.split(f"<section id='{id}'", 1)[1].split("</section>", 1)[0]


def solid(page: str) -> list[str]:
    """The page's solid buttons. There is one at most."""
    found = re.findall(r"class='?(?:button )?primary'?[^>]*>([^<]+)<", own(page))
    assert len(found) <= 1
    return found


def toast(page: str) -> tuple[str, bool] | None:
    """The message after a form, and whether it says that nothing was saved."""
    found = re.search(r'<div class="flash toast( err)?" role="status">(.*?)</div>', page)
    return None if found is None else (reads(found[2]), bool(found[1]))


# ---------------------------------------------------------------- the name


def test_before_a_name_the_page_asks_for_it_and_says_what_it_is_for(screen):
    page = screen.open()
    assert stands(page) == [("Enter your name before your first decision.", True)]
    assert solid(page) == ["Save name"]
    name = section(page, "name")
    assert "required autofocus" in name  # ready to type in
    text = reads(name)
    assert "In full, as it should read on the report." in text
    assert "Accepted by an expert: your name" in text and "prepared by your name" in text
    assert "Changing the name later leaves both in the report, so check the spelling now." in text
    assert "Only for the examiner: decisions count as an expert's." in text
    assert "Reading a case needs no name." in text
    # no case is open, so nothing is said about one, and no step to go to
    assert "this case" not in reads(own(page)) and "/setup" not in own(page)
    assert "You make it at step 2 of its Set up and run." in reads(section(page, "where"))


def test_a_saved_name_is_kept_and_shown_as_it_will_read(screen):
    r = screen.name("  Dana   Reyes ")
    assert r.status == 303 and r.header("Location") == "/account#name"
    page = screen.open()
    assert toast(page) == ("Name saved. Decisions from now on are recorded as Dana Reyes.", False)
    assert stands(page) == [("Nothing to do here: your name is saved.", False)]
    assert solid(page) == []
    name = section(page, "name")
    assert "value='Dana Reyes'" in name and "autofocus" not in name
    assert "Accepted by an expert: Dana Reyes" in reads(name)
    assert "prepared by Dana Reyes" in reads(name)
    assert "No case is open, so no audit log records a change made now." in reads(name)
    assert json.loads(screen.name_file.read_text(encoding="utf-8")) == {"name": "Dana Reyes"}
    assert toast(screen.open()) is None  # said once


@pytest.mark.parametrize(
    ("typed", "why", "kept"),
    [
        ("   ", "The name is empty. Type it in full.", ""),
        (
            "Pat\u200b Exam\u00adiner",
            "The name held a hidden character. It is left out here: check the name, then save it "
            "again.",
            "Pat Examiner",
        ),
        (
            "Patricia " * 8 + "Examiner",
            "The name has 80 characters. Use 60 or fewer.",
            "Patricia " * 8 + "Examiner",
        ),
    ],
    ids=["empty", "hidden character", "too long"],
)
def test_a_refused_name_says_why_under_the_field_with_what_was_typed(screen, typed, why, kept):
    screen.name("Dana Reyes")
    assert screen.name(typed).header("Location") == "/account#name"
    page = screen.open()
    said = toast(page)
    assert said is not None and said[1] and said[0] == f"Not saved: t{why.split('. ')[0][1:]}."
    name = section(page, "name")
    assert why in reads(name) and "aria-invalid=true" in name
    assert f"value='{kept}'" in name
    # the name in use is the one saved before, on the page and in the file
    assert screen.app.expert == "Dana Reyes"
    assert "Accepted by an expert: Dana Reyes" in reads(name)
    assert json.loads(screen.name_file.read_text(encoding="utf-8")) == {"name": "Dana Reyes"}
    again = section(screen.open(), "name")  # the refusal is said once
    assert "aria-invalid" not in again and "value='Dana Reyes'" in again


@pytest.mark.parametrize("name", ["Ann Leader", "Deleted Guilty", "<b>Bo</b> & 'Cy' \"Di\""])
def test_any_name_shows_as_it_was_typed_and_refuses_no_page(screen, name):
    """A person may be called a word the app never says, or paste a tag."""
    screen.name(name)
    for page in (screen.open(), screen.open()):  # with the message about it, and without
        assert "<b>Bo" not in page
        field = section(page, "name")
        assert f"value='{html.escape(name)}'" in field
        assert field.count(html.escape(name)) == 3  # the field and the two examples


def test_a_name_changed_with_a_case_open_is_in_its_audit_log(screen):
    screen.case()
    assert "and the open case's audit log records the change." in reads(
        section(screen.open(), "name")
    )
    screen.name("Dana R. Reyes")
    ((actor, entry),) = screen.logged("reviewer.rename")
    assert actor == "expert:Dana R. Reyes"
    assert (entry["from"], entry["to"]) == ("expert:Dana Reyes", "expert:Dana R. Reyes")
    screen.name("Dana R. Reyes")  # the same name again is no change
    assert len(screen.logged("reviewer.rename")) == 1


def test_a_name_the_audit_log_could_not_take_is_not_used(screen, monkeypatch):
    """Decisions under a name whose change is not on record would look like another person's."""
    screen.case()

    def busy(*_: object, **__: object) -> None:
        raise sqlite3.OperationalError("database is locked")

    with monkeypatch.context() as m:
        m.setattr(cases, "_logged", busy)
        screen.name("Someone Else")
    assert screen.app.expert == "Dana Reyes"
    assert json.loads(screen.name_file.read_text(encoding="utf-8")) == {"name": "Dana Reyes"}
    page = screen.open()
    said = toast(page)
    assert said is not None and said[1] and "the case database was busy" in said[0]
    name = section(page, "name")
    assert "value='Someone Else'" in name  # to press Save name again
    assert "The case's audit log could not take the change. Press Save name again." in reads(name)


def test_a_name_this_computer_cannot_keep_holds_until_it_is_closed_and_says_so(screen):
    screen.name_file.parent.write_text("a file where the settings folder goes", encoding="utf-8")
    screen.name("Dana Reyes")
    assert screen.app.expert == "Dana Reyes"
    said = toast(screen.open())
    assert said is not None and not said[1]
    assert said[0].startswith("Name saved until you close Mabillon:")
    assert said[0].endswith("Decisions from now on are recorded as Dana Reyes.")


def test_the_page_says_whether_the_name_is_on_a_decision_here_and_how_one_reads(demo):  # noqa: F811
    """The two examples are the words One claim and the report use for a real decision."""

    def page() -> str:
        return send(demo, "GET", "/account", {}).text

    before, demo.expert = demo.expert, "Ann Reviewer"
    try:
        name = section(page(), "name")
        assert "not on any decision in this case yet" in reads(name)
        examples = re.findall(r"<dd>(.*?)</dd>", name)
        assert [reads(x) for x in examples] == [
            "Accepted by an expert: Ann Reviewer",
            "prepared by Ann Reviewer",
        ]
        conn = connect(demo.case.db)  # type: ignore[union-attr]
        (item,) = conn.execute(  # C05 waits for the examiner in the demo
            "SELECT e.id FROM evidence_items e JOIN assumptions a ON a.id = e.assumption_id"
            " JOIN evidence_status s ON s.evidence_id = e.id"
            " WHERE a.claim_id = 'C05' AND s.status = 'open' LIMIT 1"
        ).fetchone()
        conn.close()
        decision = {"id": item, "status": "accepted", "reason": "Read it."}
        decision = drawn_now(demo, "/evidence/decide", decision)
        assert send(demo, "POST", "/evidence/decide", {}, decision).status == 303
        assert "already on decisions in this case" in reads(section(page(), "name"))
        assert reads(examples[0]) in reads(send(demo, "GET", "/claim", {"id": "C05"}).text)
        assert reads(examples[1]) in reads(send(demo, "GET", "/report.html", {}).text)
        # The next name is on an entry, but on no decision: the report names it among the
        # experts, so the page says neither.
        demo.expert = "Bo Helper"
        added = {"who": "new", "name": "Synthetic Person"}
        assert send(demo, "POST", "/person/add", {}, added).status == 303
        conn = connect(demo.case.db)  # type: ignore[union-attr]
        (entries,) = conn.execute(
            "SELECT COUNT(*) FROM audit_log WHERE actor = 'expert:Bo Helper' AND action <> 'view'"
        ).fetchone()
        conn.close()
        assert entries
        assert "decision in this case" not in reads(section(page(), "name"))
        assert "decisions in this case" not in reads(section(page(), "name"))
    finally:
        demo.expert = before


def test_opening_settings_is_not_recorded_as_a_page_of_the_case(screen):
    screen.case()
    entries = len(screen.logged())
    screen.open()
    assert len(screen.logged()) == entries


# ---------------------------------------------------------------- the key


def test_a_key_needs_no_case_and_no_name_and_is_never_shown_again(screen, capfd):
    r = screen.key()
    assert r.status == 303 and r.header("Location") == "/account#key"
    assert cloud.load_config(screen.config).api_key == KEY
    assert screen.app.expert is None  # nobody was asked
    pages = [screen.open()]
    assert toast(pages[0]) == (
        "AI key saved on this computer. Cases whose AI runs in the cloud use it from now on, "
        "except a case with a key of its own.",
        False,
    )
    key = reads(section(pages[0], "key"))
    assert "AI key saved on this computer, not encrypted" in words(section(pages[0], "key"))
    assert "Every such case uses this one, unless it has a key of its own." in key
    assert "Replace the key" in key and "Save a key" not in key
    pages += [screen.open(p) for p in ("/account", "/cases", "/help", "/help/bug-report.json")]
    assert not any(KEY in page for page in pages)
    streams = capfd.readouterr()
    assert KEY not in streams.out + streams.err


def test_before_a_key_its_two_warnings_stand_beside_the_field(screen):
    key = section(screen.open(), "key")
    fold = key.split("<details class='st-fold'><summary>Save a key</summary>", 1)[1]
    text = reads(fold)
    assert "The key Mabillon gave you, or your firm's own key if its Anthropic account" in text
    assert "has zero data retention in writing. It starts with sk-ant-." in text
    assert "It is saved on this computer, not encrypted, readable by your user account" in text
    assert "never shown again. Every case without a key of its own uses it." in text
    assert "To keep a key inside one encrypted case instead, save it at step 2" in text
    assert (
        "<input type='password' id='ai-key' name='api_key' autocomplete='off' required "
        "aria-describedby='key-help'>" in fold
    )


def test_a_key_removed_leaves_the_cases_that_used_it_waiting(screen):
    screen.case()
    screen.key()
    screen.post("/cloud/case", mode="fast", allowed="1")
    page = screen.open()
    assert stands(page) == [("Nothing to do here: your name is saved.", False)]
    assert "this case: in the cloud" in reads(section(page, "where"))
    key = reads(section(page, "key"))
    assert "Cases set to the cloud then wait until you save a key again." in key
    assert "They do not switch to this computer." in key
    assert "Keep your own copy first: Mabillon cannot show it to you." in key
    entries = len(screen.logged())
    screen.key(OTHER_KEY)
    assert cloud.load_config(screen.config).api_key == OTHER_KEY
    screen.remove_key()
    assert "sk-ant-" not in screen.config.read_text(encoding="utf-8")
    page = screen.open()
    assert toast(page) == (
        "AI key removed from this computer. Cases that used it wait until you save a key again.",
        False,
    )
    waits = "This case waits for an AI key: its AI runs in the cloud."
    assert stands(page) == [(f"{waits} Save one below, or choose this computer at {STEP_2}.", True)]
    assert solid(page) == ["Save key"]
    assert "<details class='st-fold' open><summary>Save a key</summary>" in page
    screen.remove_key()
    assert toast(screen.open()) == ("Not removed: no AI key is saved on this computer.", True)
    # a key is this computer's, not the case's: no audit log has ever recorded one
    assert len(screen.logged()) == entries


def test_a_case_that_waits_for_a_key_waits_for_the_name_first(screen):
    screen.case()
    screen.post("/cloud/case", mode="fast", allowed="1")
    screen.app.expert = None
    page = screen.open()
    assert [line.split(".")[0] for line, _ in stands(page)] == [
        "Enter your name before your first decision",
        "This case waits for an AI key: its AI runs in the cloud",
    ]
    assert solid(page) == ["Save name"]


@pytest.mark.parametrize(
    ("pasted", "why"),
    [
        ("my-synthetic-password", "That is not an Anthropic key: one starts with sk-ant-."),
        ("", "That is not an Anthropic key: one starts with sk-ant-."),
        ("sk-ant-short", "That key is too short, or has a space in it."),
        (f"{KEY} {KEY}", "That key is too short, or has a space in it."),
    ],
)
def test_a_refused_key_says_why_and_is_never_written_back(screen, pasted, why):
    screen.key(pasted)
    assert not screen.config.exists()
    page = screen.open()
    assert toast(page) == (f"Not saved: t{why[1:]}", True)
    key = section(page, "key")
    assert "<details class='st-fold' open><summary>Save a key</summary>" in key
    assert f"{why} Copy the whole key and paste it again." in reads(key)
    assert "aria-invalid=true" in key and "value=" not in key.split("id='ai-key'", 1)[1][:80]
    assert not pasted or pasted not in page
    assert "aria-invalid" not in section(screen.open(), "key")


def part(page: str, id: str) -> str:
    """The words of the one element that carries this id."""
    starts = list(re.finditer(rf"<(\w+) id='{id}'[^>]*>", page))
    assert len(starts) == 1, id
    rest, depth = page[starts[0].end() :], 1
    for tag in re.finditer(rf"<(/?){starts[0][1]}\b[^>]*>", rest):
        depth += -1 if tag[1] else 1
        if not depth:
            return reads(rest[: tag.start()])
    raise AssertionError(f"{id} is never closed")


def heard(page: str, id: str) -> list[str]:
    """What a screen reader says after a field's name: the parts of the page it is tied to."""
    field = re.search(rf"<input[^>]* id='{id}'[^>]*>", page)
    assert field, id
    tied = re.search(r"aria-describedby='([^']+)'", field[0])
    return [part(page, each) for each in tied[1].split()] if tied else []


def test_each_field_is_read_with_its_help_and_first_with_what_was_wrong(screen):
    in_full = "In full, as it should read on the report."
    begins = "It starts with sk-ant-."
    page = screen.open()
    assert heard(page, "your-name") == [in_full]
    (which_key,) = heard(page, "ai-key")
    assert "zero data retention in writing" in which_key and which_key.endswith(begins)

    screen.name("")
    assert heard(screen.open(), "your-name") == ["The name is empty. Type it in full.", in_full]
    screen.key("my-synthetic-password")
    page = screen.open()
    assert heard(page, "ai-key") == [
        "That is not an Anthropic key: one starts with sk-ant-. Copy the whole key and paste it "
        "again.",
        which_key,
    ]
    assert heard(page, "your-name") == [in_full]  # the other field is not called wrong


def test_a_key_kept_inside_the_open_case_is_left_alone(screen):
    """Set up seals it in the case. What is saved or removed here is this computer's."""
    screen.case(encrypt="1", passphrase=PASS, passphrase2=PASS)
    screen.post("/case/recovery/done", next="/setup")
    screen.post("/cloud/key", api_key=OTHER_KEY, scope="case")  # as Set up sends it
    db = screen.app.case.db
    key = section(screen.open(), "key")
    assert "none saved" in reads(key)
    assert f"This case has one, encrypted inside it: change it at {STEP_2}." in reads(key)
    screen.key()
    assert cloud.load_config(screen.config).api_key == KEY
    assert cloud.load_config(screen.config, case_db=db).api_key == OTHER_KEY
    page = screen.open()
    assert "This case has one, encrypted inside it" in reads(section(page, "key"))
    screen.remove_key()
    assert cloud.key_source(screen.config) is None
    assert cloud.load_config(screen.config, case_db=db).api_key == OTHER_KEY
    page += screen.open()
    assert KEY not in page and OTHER_KEY not in page


def test_a_key_set_outside_mabillon_is_changed_there(screen, monkeypatch):
    monkeypatch.setenv(cloud.KEY_ENV, KEY)
    page = screen.open()
    key = section(page, "key")
    assert "set outside Mabillon" in reads(key)
    assert (
        f"The key in use comes from {cloud.KEY_ENV}. Change or unset it there; a key saved here "
        "would not be used."
    ) in reads(key)
    assert "<form" not in key and KEY not in page
    screen.key(OTHER_KEY)
    assert not screen.config.exists()
    said = toast(screen.open())
    assert said is not None and said[1] and cloud.KEY_ENV in said[0]
    screen.remove_key()
    assert toast(screen.open()) == (
        f"Not removed: the key in use comes from {cloud.KEY_ENV}. Unset it there.",
        True,
    )


@pytest.mark.parametrize("held", ["{ not json", "[1]"])
def test_a_damaged_key_file_is_said_first_and_saving_again_mends_it(screen, held):
    screen.name("Dana Reyes")
    screen.config.write_text(held, encoding="utf-8")
    page = screen.open()
    assert stands(page) == [("The saved AI key cannot be read. Save it again below.", True)]
    assert solid(page) == ["Save key"]
    key = reads(section(page, "key"))
    assert "cannot be read" in key and str(screen.config) in key
    assert "Save a key again, and Mabillon writes the file anew." in key
    screen.key()
    assert cloud.load_config(screen.config).api_key == KEY
    assert stands(screen.open()) == [("Nothing to do here: your name is saved.", False)]


def test_a_setting_that_stops_the_cloud_is_named_for_every_case_and_for_this_one(screen):
    screen.case()
    screen.config.write_text(json.dumps({"api_key": KEY, "effort": "enormous"}), encoding="utf-8")
    page = screen.open()
    assert stands(page) == [
        ("No case can use AI in the cloud yet. The reason is below, under AI key.", True)
    ]
    assert "effort must be one of" in reads(section(page, "key"))
    screen.post("/cloud/case", mode="fast", allowed="1")
    page = screen.open()
    ((line, waits),) = stands(page)
    assert waits and line.startswith("This case's AI cannot run in the cloud yet. ")
    assert "effort must be one of" in line
    assert line.endswith(f"Fix that, or choose this computer at {STEP_2}.")
    assert KEY not in page


def test_a_case_with_its_own_key_never_waits_for_this_computers(screen):
    """A damaged settings file stops it all the same, and the line says that, not "no key"."""
    screen.case(encrypt="1", passphrase=PASS, passphrase2=PASS)
    screen.post("/case/recovery/done", next="/setup")
    screen.post("/cloud/key", api_key=OTHER_KEY, scope="case")
    screen.post("/cloud/case", mode="fast", allowed="1")
    assert stands(screen.open()) == [("Nothing to do here: your name is saved.", False)]
    screen.config.write_text("{ not json", encoding="utf-8")
    ((line, _),) = stands(screen.open())
    assert line.startswith("This case's AI cannot run in the cloud yet. ")


@pytest.mark.parametrize("form", [{"mode": "local"}, {"mode": "local", "csam": "1"}])
def test_a_case_kept_on_this_computer_says_so(screen, form):
    screen.case()
    assert "this case: not chosen yet" in reads(section(screen.open(), "where"))
    screen.post("/cloud/case", **form)
    page = screen.open()
    assert "this case: on this computer" in reads(section(page, "where"))
    assert stands(page) == [("Nothing to do here: your name is saved.", False)]  # needs no key


RUNNING = {"audit": "The audit is running", "propose": "The AI is proposing claims"}


def test_every_job_that_holds_the_key_has_its_words_here():
    assert set(NEEDS_NO_JOB["/cloud/key"]) == set(NEEDS_NO_JOB["/cloud/key/remove"]) == set(RUNNING)


@pytest.mark.parametrize(("kind", "running"), RUNNING.items())
def test_while_a_job_runs_the_key_stays_and_the_page_says_when_to_change_it(screen, kind, running):
    screen.case()
    screen.app.jobs.current = jobs.Job(kind, screen.app.case.db)
    key = section(screen.open(), "key")
    assert f"{running}. Save a key when it finishes." in reads(key) and "<form" not in key
    screen.key()  # from a page drawn before it started
    assert not screen.config.exists()
    said = toast(screen.open())
    assert said is not None and said[1] and said[0].startswith("Not saved: wait until ")
    screen.app.jobs.current.end("done", "finished")
    screen.key()
    screen.app.jobs.current = jobs.Job(kind, screen.app.case.db)
    key = section(screen.open(), "key")
    assert (
        f"{running} and keeps the key it started with. Change the key when it finishes."
        in reads(key)
    )
    assert "<form" not in key
    screen.remove_key()
    assert cloud.load_config(screen.config).api_key == KEY
    said = toast(screen.open())
    assert said is not None and said[1] and said[0].startswith("Not removed: wait until ")
    screen.name("Dana R. Reyes")  # the name can change: the run keeps the one it started under
    assert screen.app.expert == "Dana R. Reyes"


def test_a_key_that_could_not_be_written_says_so_and_names_no_key(screen, monkeypatch):
    def full(*_: object, **__: object) -> None:
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(cloud, "_write_owner_only", full)
    screen.key()
    page = screen.open()
    said = toast(page)
    assert said is not None and said[1]
    assert said[0].startswith("Not saved: this computer did not let Mabillon write the file")
    assert "(No space left on device)" in said[0] and KEY not in page
    assert "Then save the key again." in reads(section(page, "key"))


# ---------------------------------------------------------------- what this copy is, and links


def test_the_facts_beside_the_sheet_come_from_the_code(screen, tmp_path):
    side = screen.open().split("<aside class='st-side'", 1)[1].split("</aside>", 1)[0]
    text = words(side)
    assert f"Cases folder {tmp_path / 'cases'} One folder for each case." in text
    assert "To restore a backup, copy its folder whole into this one." in text
    assert f"Version Mabillon {build.label(build.build_info())}" in text
    assert f"Verdict rules {rules.RULE_VERSION}" in text
    assert "Sign-in This version has no accounts, so there is nothing to sign in to." in text
    # both versions really are in the file a bug report saves
    report = screen.open("/help/bug-report.json")
    assert f'"rules": "{rules.RULE_VERSION}"' in report
    assert f'"package": "{build.build_info()["release"]}"' in report


def test_a_screen_started_on_one_case_names_its_database_and_no_folder(screen, tmp_path):
    screen.case()
    one = App(screen.app.case.db, port=PORT, expert="Dana Reyes", model_check=None,
              cloud_config=screen.config)  # fmt: skip
    page = send(one, "GET", "/account", {}).text
    text = words(own(page))
    assert "Your name and the AI key, for every case on this computer." in text
    assert f"Case database {screen.app.case.db}" in text
    assert "To restore a backup" not in text


def test_every_link_of_the_page_leads_to_a_place_that_is_there(screen):
    screen.case()
    screen.post("/cloud/case", mode="fast", allowed="1")
    links = set(re.findall(r"<a [^>]*href='([^']+)'", own(screen.open())))
    assert {html.unescape(x) for x in links} == {S.HREF[S.AI], account_page.HELP}
    for link in links:
        at = urlsplit(html.unescape(link))
        there = screen.open(at.path, **dict(parse_qsl(at.query)))
        assert re.search(rf"id=['\"]?{re.escape(at.fragment)}['\" >]", there), link


def test_a_case_that_went_away_closes_and_settings_still_opens(screen, tmp_path):
    screen.case()
    screen.app.case.folder.rename(tmp_path / "moved")
    page = screen.open()
    said = toast(page)
    assert said is not None and said[1] and said[0].startswith("Case closed: ")
    assert "No case is open" in reads(section(page, "name"))


def test_the_same_forms_sent_from_other_pages_keep_their_own_messages(screen):
    """Set up has the key's form and other pages ask for the name; `next` tells them apart."""
    screen.post("/expert", name="Dana Reyes", next="/")
    assert "Reviewing as Dana Reyes." in screen.open()
    screen.post("/case/new", name="Synthetic settings case")
    screen.post("/cloud/key", api_key="not a key", next="/setup?open=model#model")
    page = screen.open("/setup")
    assert "Not recorded: that does not look like an Anthropic API key" in reads(page)
    # what Set up refused is not said on Settings
    assert "aria-invalid" not in screen.open().split("<main", 1)[1]


# ---------------------------------------------------------------- sign-in


@pytest.fixture
def on(monkeypatch):
    monkeypatch.setattr(account, "SIGNIN_ON", True)


SENDS = (
    "When you sign in, Mabillon opens your browser at account.getmabillon.com, where you enter "
    "your work email. After that it renews the license at most once a day when online, sending "
    "only the license id, a sign-in token and the Mabillon version. Nothing from any case is "
    "ever sent. Each request is written to ~/.mabillon/account/account.log first."
)
NEEDS = (
    "Only starting a new audit. Opening Mabillon, opening a case, review, the report and export "
    "always work, signed in or not. The demo never needs a license."
)


def steps(page: str) -> list[str]:
    """What to do in the browser, in order, while a sign-in waits there."""
    return [reads(x) for x in re.findall(r"<li>(.*?)</li>", section(page, "signin"))]


def test_sign_in_says_what_needs_it_and_what_it_sends_word_for_word(screen, tmp_path, on):
    screen.app.signin = signin(tmp_path)
    page = screen.open()
    assert stands(page) == [
        ("You are not signed in, so a new audit cannot start.", True),
        ("Enter your name before your first decision.", True),
    ]
    assert solid(page) == ["Sign in"]
    part = section(page, "signin")
    assert reads(part).count(SENDS) == 1 and account_page.SENDS == SENDS
    assert "<b>Nothing from any case is ever sent.</b>" in part
    assert NEEDS in reads(part)
    assert (
        "Ask support for a license file, then run mabillon license import <file> in a terminal. "
        "It never connects."
    ) in reads(part)
    assert "This version has no accounts" not in page
    # the sign-in stands above the name, so the page opens at its top, not at the name's field
    assert "autofocus" not in page


def test_a_sign_in_that_was_started_lists_its_steps_until_it_is_finished(screen, tmp_path, on):
    browser = Browser()
    tick = [0.0]
    s = signin(tmp_path, browser=browser, monotonic=lambda: tick[0])
    screen.app.signin = s
    screen.name("Dana Reyes")
    assert steps(screen.open()) == []
    screen.post("/signin/start", next="/account")
    page = screen.open()
    assert toast(page) == ("Your browser opened Mabillon's sign-in page.", False)
    assert stands(page) == [("Not signed in yet: finish in your browser.", True)]
    assert solid(page) == ["Check again"] and "Open the page again</button>" in page
    first, second, third = steps(page)
    assert "enter your work email" in first and "press Check again" in third
    assert "on this computer, not on your phone" in second
    assert f"within {flow.WAIT_SECONDS // 60} minutes" in second
    assert s.finish("code_abc", browser.state())[0]
    page = screen.open()
    assert steps(page) == [] and solid(page) == []
    assert stands(page) == [
        ("Signed in as expert@example.com. License good through 6 November 2027.", False)
    ]
    # a sign-in nobody finished is over after its ten minutes
    screen.post("/signout", next="/account")
    screen.post("/signin/start", next="/account")
    assert len(steps(screen.open())) == 3
    tick[0] += flow.WAIT_SECONDS + 1
    assert steps(screen.open()) == []


def test_a_browser_that_did_not_open_is_said_in_red_and_asks_again(screen, tmp_path, on):
    screen.app.signin = signin(tmp_path, browser=Browser(opens=False))
    screen.name("Dana Reyes")
    screen.post("/signin/start", next="/account")
    page = screen.open()
    assert toast(page) == (
        "Mabillon could not open your browser. Try again, or use a license file.",
        True,
    )
    assert solid(page) == ["Sign in"] and steps(page) == []


OFFLINE = "The license was not renewed: no connection here."


@pytest.mark.parametrize(
    ("stored", "now", "line", "buttons"),
    [
        (
            lic.Stored(make(), "t" * 30),
            NOW + timedelta(days=2),
            f"Signed in as expert@example.com. License good through 6 November 2027. {OFFLINE}",
            ["Sign out"],
        ),
        (
            lic.Stored(make(), "t" * 30),
            NOW + timedelta(days=31),
            "Signed in as expert@example.com, but Mabillon has not reached the license server "
            "since 6 November 2026. Connect to the internet once to keep starting new audits. "
            f"Opening cases, review, the report and export still work. {OFFLINE}",
            ["Sign in again", "Sign out"],
        ),
        (
            lic.Stored(make(), "t" * 30),
            NOW + timedelta(days=4000),
            "The license for expert@example.com ended on 6 November 2027. New audits need a "
            "current license. Opening cases, review, the report and export still work.",
            ["Sign in again", "Sign out"],
        ),
        (
            lic.Stored(lic.Signed("{}", "x"), None),
            NOW,
            "The saved license cannot be used: the license was not signed by a key this Mabillon "
            "knows.",
            ["Sign in again", "Remove the saved license"],
        ),
        (
            lic.Stored(make(offline=True)),
            NOW,
            "Licensed to expert@example.com from a license file, good through 6 November 2027.",
            ["Sign out"],
        ),
    ],
    ids=["renewal failed", "not reached for 30 days", "ended", "not usable", "from a file"],
)
def test_each_way_a_license_stands_is_said_whole_with_what_to_do(
    screen, tmp_path, on, stored: lic.Stored, now: datetime, line: str, buttons: list[str]
):
    server = FakeServer(fail=OSError("no connection here"))
    screen.app.signin = signin(tmp_path, server, clock=lambda: now)
    lic.save(stored, tmp_path)
    screen.name("Dana Reyes")
    page = screen.open()
    held_back = "Sign in again" in buttons
    assert stands(page) == [(line, held_back)]
    top = page.split("<header class='k-head'>", 1)[1].split("</header>", 1)[0]
    assert re.findall(r"<button type='submit'[^>]*>([^<]+)</button>", top) == buttons
    assert solid(page) == (["Sign in again"] if held_back else [])


def test_an_email_that_holds_a_word_the_app_never_says_refuses_no_page(screen, tmp_path, on):
    screen.app.signin = signin(tmp_path)
    lic.save(lic.Stored(make(email="leader@example.com"), "t" * 30), tmp_path)
    assert "Signed in as leader@example.com." in stands(screen.open())[1][0]
