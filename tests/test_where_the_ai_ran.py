"""What the pages say about where a case's AI ran, and where it will run.

"On this computer" stands in the bar only for a case no question of which was sent to the cloud.
Every test sets the case's choice and the key as the screen does; the sends are entries in the
case's own audit log, written the way core/audit/_local_model.py SentLog writes them. No network.
"""

from __future__ import annotations

import html
import re
from collections import Counter
from datetime import UTC, datetime

import pytest

from core.audit._local_model import SENT_ACTION
from core.casework import cloud as cloud_policy
from core.db import connect
from core.review import audit_log
from eval.fidelity import trace_citations as tc
from tests.test_ai_answers import IRRELEVANT, _audited
from tests.test_cloud import KEY, _screen
from tests.test_fidelity_reader import HOST, ZONES
from ui import help_words, log_words
from ui.app import App, Request

SENT = "Questions from this case were sent to Anthropic."
HERE = ("Every model step runs on this computer", "On this computer")
USED = (SENT, "Cloud AI used")
FAST = ("One question at a time goes to Anthropic", "Fast: Opus")


def _pill(page: str) -> tuple[str, str] | None:
    found = re.search(r"class='pill'[^>]*title='([^']*)'>([^<]*)<", page)
    return (html.unescape(found[1]), html.unescape(found[2])) if found else None


def _words(page: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", page))).strip()


def _send(app) -> None:  # noqa: ANN001
    conn = connect(app.case.db)
    audit_log.append(conn, datetime.now(UTC), "system", SENT_ACTION, {"attempt": 1})
    conn.commit()
    conn.close()


@pytest.fixture
def screen(tmp_path, monkeypatch):
    app, get, post = _screen(tmp_path, monkeypatch)
    return app, get, post, tmp_path / "cloud.json"


def _fast(post) -> None:  # noqa: ANN001
    post("/cloud/case", mode="fast", allowed="1", api_key=KEY)


PAGES = ("/", "/claims", "/setup", "/report", "/log", "/help")


def test_questions_were_sent_and_no_key_is_set_up(screen):
    app, get, post, key = screen
    _fast(post)
    _send(app)
    key.unlink()
    assert {p: _pill(get(p).text) for p in PAGES} == dict.fromkeys(PAGES, USED)


def test_questions_were_sent_and_the_case_moved_to_this_computer(screen):
    app, get, post, _key = screen
    _fast(post)
    _send(app)
    post("/cloud/case", mode="local")
    assert _pill(get("/").text) == USED
    assert f"From now on, on this computer. {SENT}" in _words(get("/setup").text)


def test_a_case_that_never_sent_a_question_runs_on_this_computer(screen):
    _app, get, post, key = screen
    assert _pill(get("/").text) == HERE
    post("/cloud/case", mode="local")
    assert _pill(get("/").text) == HERE
    assert SENT not in _words(get("/setup").text)
    _fast(post)
    assert _pill(get("/").text) == FAST  # none sent yet, and the next one goes there
    key.unlink()
    assert _pill(get("/").text) == HERE


def test_questions_were_sent_and_the_cloud_is_in_use(screen):
    app, get, post, _key = screen
    _fast(post)
    _send(app)
    assert _pill(get("/").text) == FAST
    assert SENT not in _words(get("/").text)


def test_a_case_marked_after_it_used_the_cloud_says_both(screen):
    app, get, post, _key = screen
    _fast(post)
    _send(app)
    post("/cloud/case", mode="local", csam="1")
    page = _words(get("/setup").text)
    assert "so from now on every model step runs on this computer." in page
    assert "This case stays on this computer" in page and SENT in page


def test_a_case_that_cannot_be_read_says_nothing_of_where_it_ran(screen, monkeypatch):
    app, get, post, _key = screen
    monkeypatch.setattr("ui.app.connect_existing", _refuse)
    assert app._where_the_ai_ran() == (False, None)
    assert _pill(app._page().wrap("t", "")) is None


def _refuse(*_a, **_k):  # noqa: ANN002, ANN003, ANN202
    raise OSError("in use")


def test_no_case_is_open_so_no_page_says_where_one_ran(screen):
    app, get, post, _key = screen
    _fast(post)
    _send(app)
    app.case = None
    assert _pill(get("/cases").text) is None


# ---- the bar is on every page, so the log is read once


def test_a_log_already_read_is_not_read_again(screen):
    app, _get, _post, _key = screen
    conn = connect(app.case.db)
    seen = cloud_policy.Sent()
    assert seen.any(conn) is False
    asked: list[str] = []
    conn.set_trace_callback(asked.append)
    assert seen.any(conn) is False
    last = conn.execute("SELECT MAX(seq) FROM audit_log").fetchone()[0]
    assert any(f"seq > {last}" in x for x in asked)
    conn.set_trace_callback(None)
    conn.close()
    _send(app)
    conn = connect(app.case.db)
    assert seen.any(conn) is True
    conn.close()


def test_another_case_file_in_its_place_is_read_anew(screen):
    app, _get, post, _key = screen
    seen = cloud_policy.Sent()
    _send(app)
    conn = connect(app.case.db)
    assert seen.any(conn) is True
    conn.close()
    post("/case/new", name="Another case")
    other = connect(app.case.db)
    assert seen.any(other) is False
    audit_log.append(other, datetime.now(UTC), "system", "view", {})
    assert seen.any(other) is False
    other.close()


# ---- the words beside it


def test_help_explains_each_of_the_three(screen):
    said = {w.name: w.means for g in help_words.GROUPS for w in g.words}
    assert said["On this computer"] == (
        "The AI steps of this case run on this computer. No question from it was sent to the cloud."
    )
    assert said["Cloud AI used"] == (
        f"{SENT} Its next AI step would not go there: the case was moved to this computer, or the "
        "cloud cannot run now. Set up and run says which."
    )
    assert said["Fast: Opus"].startswith("The AI steps of this case now run in the cloud,")


def test_a_choice_is_told_as_one_for_the_steps_to_come(screen):
    app, get, post, _key = screen
    _fast(post)
    post("/cloud/case", mode="local")
    said = "Saved: from now on this case uses the AI on this computer."
    assert said in _words(get("/setup").text)
    log = log_words._set_cloud({"allowed": False}, None)
    assert log.head == "Set this case's AI to run on this computer."


# ---- the citation tracer holds the bar to the log


@pytest.mark.parametrize("sent", [False, True])
def test_the_tracer_reads_the_bar_by_the_log(tmp_path, sent):
    db = tmp_path / "case01.db"
    conn, _result = _audited(tmp_path, lambda _p: IRRELEVANT)
    if sent:
        audit_log.append(conn, datetime.now(UTC), "system", SENT_ACTION, {"attempt": 1})
    conn.commit()
    conn.close()
    app = App(str(db), expert="Dana Reyes", port=8765, cloud_config=tmp_path / "none.json")
    page = app.handle(Request("GET", "/claims", {}, dict(HOST))).text
    reader = tc.page_reader(db, ZONES)

    def faults(text: str) -> Counter:
        found = reader.read("claims", "claims.html", text, None)
        return Counter((f.kind, f.shown, f.should) for f in found)

    here = "title='Every model step runs on this computer'>On this computer<"
    used = f"title='{SENT}'>Cloud AI used<"
    true, untrue = (used, here) if sent else (here, used)
    assert true in page
    clean = faults(page)
    assert not [f for f in clean if "computer" in f[1] + f[2] or "Cloud AI" in f[1] + f[2]]
    assert faults(page.replace(true, untrue)) - clean
    gone = re.sub(r"<(a|span) class='pill'.*?</\1>", "", page)
    assert faults(gone) - clean
