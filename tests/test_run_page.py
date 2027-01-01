"""Audit progress (ui/run_page.py, /run) in every state an audit can be in: started, running, asked
to stop, stopped, paused because Claude stopped answering, ended on an error, not started, and
finished with each next step.

A real audit runs in the background on synthetic case01, with a labeler that stands in for the
AI and can be held between two questions, so the page is read while the audit is half way. The
finished pages with decisions are the demo case's. No model, no network."""

from __future__ import annotations

import html
import json
import re
import shutil
import sqlite3
import threading
from collections.abc import Callable, Iterator
from contextlib import closing, contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from core import pipeline
from core.audit import testability
from core.audit._llm_json import CloudPaused, ModelUnavailable
from core.audit._local_model import ModelConfigError
from core.casework import awake, cases, jobs
from core.casework.model_check import ModelCheck
from core.contracts import ClaimStatus, EvidenceStatus, Stance
from core.db import connect
from core.llm import cloud
from core.review import actions, status
from core.review.redecide import redecide
from core.review.status import claim_states
from eval import demo
from tests.test_start_case import (
    PORT,
    Supports,
    _add_gold_claims,
    _make_case,
    _stipulate,
    answer_zones,
    components_for,
    extractor_for,
    get,
    inputs,  # noqa: F401
    post,
    wait,
)
from ui import run_page
from ui import standing as S
from ui.app import AUDIT_STARTED, AUDIT_STOPPING, App
from ui.css import run as run_css

KEY = "sk-ant-api03-a-dummy-that-is-not-a-real-key"
LOST = (
    "the cloud model stopped answering: Mabillon could not reach Anthropic; check the internet "
    "connection, then resume (APIConnectionError)"
)
CLAIMS = 20  # case01's signed claims, C01 to C20
PROGRESS = "aria-label='Progress'"  # the card that counts the claims done


class Held(Supports):
    """The AI's stand-in at one claim: after a few answers it waits there for the test, or fails.
    `misquotes`: how many answers quote words their record does not hold, for each claim."""

    def __init__(
        self,
        claim: str = "",
        after: int = 2,
        fails: Exception | None = None,
        misquotes: dict[str, int] | None = None,
    ) -> None:
        super().__init__()
        self.claim, self.after, self.fails = claim, after, fails
        self.bad = dict(misquotes or {})
        self.go = threading.Event()
        self.seen = 0

    def label(self, assumption, candidate):  # noqa: ANN001, ANN201
        if assumption.claim_id == self.claim:
            if self.seen == self.after:
                if self.fails is not None:
                    raise self.fails
                self.waiting.set()
                assert self.go.wait(60)
            self.seen += 1
        out = super().label(assumption, candidate)
        if self.bad.get(assumption.claim_id):
            self.bad[assumption.claim_id] -= 1
            return out.model_copy(update={"quote": "words that no record holds"})
        return out


@pytest.fixture(scope="module")
def ready(tmp_path_factory, inputs) -> Path:  # noqa: F811
    """The cases folder of a case ready for its first audit. Every test works on a copy."""
    home = tmp_path_factory.mktemp("ready") / "cases"
    app = App(home=home, port=PORT, model_check=None)
    case = _make_case(app, inputs)
    with closing(connect(case.db)) as conn:
        _add_gold_claims(app, conn)
    _stipulate(app)
    answer_zones(app)
    return home


Open = Callable[..., App]


def reads(app: App, labeler: Supports) -> Callable[..., pipeline.Components]:
    """An audit's parts with that labeler. The run records which AI the case uses, as a real
    audit's does (core/pipeline.py real_components); this one never asks it."""
    build = components_for(labeler)

    def made(conn, ai_review):  # noqa: ANN001, ANN202
        comps = build(conn, ai_review)
        comps.cloud = app._cloud_choice(conn).record()
        return comps

    return made


@pytest.fixture
def screen(ready, tmp_path, monkeypatch) -> Open:
    """Opens the screen on a new copy of that case, or on `home` again as after a restart."""
    monkeypatch.delenv(cloud.KEY_ENV, raising=False)
    # what a computer without a measured speed says, whatever this one has measured
    rate = jobs.DEFAULT_SECONDS_PER_CALL, "measured on a 24 GB Mac; not this computer"
    monkeypatch.setattr(jobs, "seconds_per_call", lambda: rate)

    def open_on(labeler: Supports | None = None, home: Path | None = None, **kw) -> App:  # noqa: ANN003
        if home is None:
            home = tmp_path / f"case{len(list(tmp_path.glob('case*')))}"
            shutil.copytree(ready, home)
        given = {"expert": "Dana Reyes", "model_check": None, "extractor_for": extractor_for}
        app = App(home=home, port=PORT, cloud_config=tmp_path / "cloud.json", **{**given, **kw})
        app.components_for = reads(app, labeler or Supports())
        (case,) = cases.list_cases(home)
        app.open_case(case)
        app.flash = None
        return app

    return open_on


def on_claude(app: App) -> None:
    post(app, "/cloud/key", api_key=KEY)
    post(app, "/cloud/case", mode="fast", allowed="1")
    app.flash = None


@contextmanager
def held(  # noqa: ANN201
    screen: Open,
    claim: str = "C05",
    after: int = 2,
    *,
    claude: bool = False,
    app: App | None = None,
    finish: bool = False,
):
    """An audit that waits before one question of one claim, every question counted at once. When
    the block ends it finishes that claim and stops there, or goes on to its last (`finish`)."""
    labeler = Held(claim, after)
    if app is None:
        app = screen(labeler)
    else:  # another audit of the same case
        app.components_for = reads(app, labeler)
    if claude:
        on_claude(app)
    often, pipeline.PROGRESS_EVERY_S = pipeline.PROGRESS_EVERY_S, 0
    try:
        post(app, "/audit/start", next="/run")
        assert labeler.waiting.wait(60), app.jobs.current.message
        yield app
    finally:
        pipeline.PROGRESS_EVERY_S = often
        if not finish:
            app.jobs.current.stop.set()
        labeler.go.set()
        wait(app.jobs.current)


def ended(screen: Open, labeler: Supports, *, claude: bool = False) -> App:
    """The screen after an audit that ended by itself."""
    app = screen(labeler)
    if claude:
        on_claude(app)
    post(app, "/audit/start", next="/run")
    wait(app.jobs.current)
    return app


def stopped(screen: Open, claim: str = "C05") -> App:
    """The screen after Stop was pressed while the audit read one claim."""
    with held(screen, claim, finish=True) as app:
        post(app, "/audit/stop", next="/run")
    return app


def run(app: App, **query: str) -> str:
    """The page's own part, as HTML."""
    r = get(app, "/run", **query)
    assert r.status == 200
    return r.text.split("<div class='pg-run'>", 1)[1]


def words(part: str) -> str:
    """What a reader sees, tags out: one space between words."""
    part = re.sub(r"<svg.*?</svg>|<button type='submit' class='vh'.*?</button>", "", part)
    out = re.sub(r"<[^>]*>", " ", re.sub(r"</?(?:b|a|small|span)\b[^>]*>", "", part))
    return " ".join(html.unescape(out).split())


def state(page: str) -> str:
    """The state line over the page."""
    return words(re.search(r"<div class='k-state.*?</p>", page, re.S).group(0))


def strip(page: str) -> dict[str, str]:
    """Each claim of the bar, with what is said of it."""
    ol = page.split("<ol class='rn-strip", 1)[1].split("</ol>", 1)[0]
    each = re.findall(r"title='([^']+)'>[^<]*<span class='vh'> ([^<]+)</span>", ol)
    return dict(each)


def fold(page: str, key: str) -> str:
    """What one of the two lists at the end holds."""
    return re.split(rf"id='{key}'", page, maxsplit=1)[1].split("id='facts'", 1)[0]


def table(page: str) -> dict[str, list[str]]:
    """The rows of the list of claims, by the claim's name."""
    body = page.split("<table class='rn-table'>", 1)[1].split("<tbody>", 1)[1]
    rows = [
        [words(c) for c in re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", tr, re.S)]
        for tr in re.findall(r"<tr>(.*?)</tr>", body.split("</tbody>", 1)[0], re.S)
    ]
    return {r[1]: r for r in rows}


def form(page: str, action: str) -> dict[str, str]:
    """The hidden fields of the page's one form of that address."""
    ((_, body),) = re.findall(rf"(<form[^>]*action=\"{action}\"[^>]*>)(.*?)</form>", page, re.S)
    tags = re.findall(r"<input type=[\"']hidden[\"'][^>]*>", body)
    pairs = [re.search(r"name=[\"']([^\"']+)[\"'] value=[\"']([^\"']*)[\"']", t) for t in tags]
    return {m.group(1): m.group(2) for m in pairs if m}


def one(app: App, sql: str, *args: object):  # noqa: ANN201
    with closing(connect(app.case.db)) as conn:
        return conn.execute(sql, args).fetchone()


def change(app: App, sql: str, *args: object) -> None:
    with closing(connect(app.case.db)) as conn, conn:
        conn.execute(sql, args)


def at(when: datetime) -> str:
    """A time of day as the page writes it, on this computer's clock."""
    return when.astimezone().strftime("%I:%M %p").lstrip("0")


# ---------------------------------------------------------------- no audit yet


def test_a_case_without_an_audit_leads_to_the_next_step(tmp_path):
    app = App(home=tmp_path / "cases", port=PORT, model_check=None, expert="Dana Reyes")
    post(app, "/case/new", name="Nothing in it")
    app.flash = None
    page = run(app)
    assert "No audit has run on this case" in page
    assert f"href='{S.HREF[S.FILES]}'>Go to Set up</a>" in page
    assert PROGRESS not in page and "<details" not in page  # nothing to count, nothing to list
    assert "http-equiv='refresh'" not in get(app, "/run").text
    # a start that is refused says why over the same page
    post(app, "/audit/start", next="/run")
    refused = get(app, "/run").text
    assert "not ready" in refused and "No audit has run on this case" in refused


# ---------------------------------------------------------------- while it runs


def test_the_first_minute_says_that_nothing_is_done_yet(screen):
    with held(screen, "C01", 0) as app:
        page = run(app)
        assert state(page) == "The audit has started. Nothing needs you yet."
        assert PROGRESS in page and f"0 of {CLAIMS} claims done" in page
        assert set(strip(page).values()) == {"being read now", "to come"}
        assert "No claim is done yet" in page and "Done so far" not in words(page)
        assert "<a class='button' href='/exhibits'>Add an exhibit</a>" in page


def test_a_running_audit_shows_where_it_is_and_what_each_finished_claim_asks(screen):
    with held(screen, "C05", 2) as app:
        whole = get(app, "/run").text
        page = run(app)
        asked, total = one(
            app,
            "SELECT candidates_labeled, candidates_total FROM run_claims WHERE claim_id = 'C05'",
        )
        with closing(connect(app.case.db)) as conn:
            done = [st for st in claim_states(conn) if st.decision is not None]
            text = conn.execute("SELECT text FROM claims WHERE id = 'C05'").fetchone()[0]
        assert asked == 2 < total and [st.claim.id for st in done] == ["C01", "C02", "C03", "C04"]
        need = sum(S.to_review(st) for st in done)
        assert state(page) == f"The audit is running. {need} claims already need you."
        assert f"4 of {CLAIMS} claims done" in page
        assert f"<b>Now on C05</b>, 2 of {total} questions asked" in page
        assert f"<progress max='{total}' value='2' aria-label='Questions asked for C05'>" in page
        assert html.escape(text) in page.split("rn-now", 1)[1]
        # one piece a claim, in the order they are read; only a finished one is a link
        pieces = strip(page)
        assert list(pieces) == [f"C{n:02}" for n in range(1, CLAIMS + 1)]
        assert [c for c, said in pieces.items() if said == "done"] == ["C01", "C02", "C03", "C04"]
        assert pieces["C05"] == "being read now" and pieces["C06"] == "to come"
        bar = page.split("<ol class='rn-strip", 1)[1].split("</ol>", 1)[0]
        assert re.findall(r"href='/claim\?id=(C\d+)'", bar) == ["C01", "C02", "C03", "C04"]
        # each finished claim has its status, by the name it carries everywhere
        so_far = page.split("aria-labelledby='done'", 1)[1].split("</section>", 1)[0]
        for st in done:
            assert f"<span class='w'>{html.escape(st.label)}</span>" in so_far
            assert html.escape(st.claim.text) in so_far
        assert f"{need} need you." in words(so_far)
        # the page comes again by itself, and says so
        assert "<meta http-equiv='refresh' content='10'>" in whole
        assert "again every 10 seconds" in page


def test_a_running_audit_says_what_closing_and_sleep_do(screen):
    with held(screen, "C02") as app:
        job = app.jobs.current
        job.awake = awake.NOT_HELD
        page = words(run(app))
        assert "Turn off sleep on this computer until the audit ends." in page
        assert "This computer stays awake." not in page
        assert "Keep Mabillon and the laptop open. Closing either one stops the audit." in page
        assert "Lock your screen if you walk away." in page
        assert "Files, claims, and who used each phone or account are locked until it ends." in page
        job.awake = "Kept awake: macOS will not sleep while the audit runs (caffeinate)."
        page = words(run(app))
        assert "This computer stays awake. Mabillon keeps it from going to sleep" in page
        assert "Turn off sleep" not in page
        job.awake = ""  # not known yet: neither is said
        page = words(run(app))
        assert "stays awake" not in page and "Turn off sleep" not in page


@pytest.mark.parametrize(
    ("claude", "minutes", "said", "source"),
    [
        (False, 358, "About 5 h 58 min left", "a rough estimate from another computer"),
        (True, 27, "About 27 min left", "a rough estimate"),
    ],
)
def test_the_time_left_is_at_the_speed_of_the_ai_this_case_uses(
    screen, claude, minutes, said, source
):
    now = datetime(2026, 12, 1, 15, 0, tzinfo=UTC)
    with held(screen, "C01", 0, claude=claude) as app:
        app.clock = lambda: now
        left = words(run(app).split("<p class='rn-left'>", 1)[1].split("</p>", 1)[0])
        end = at(now + timedelta(minutes=minutes))
        day = " tomorrow" if (now + timedelta(minutes=minutes)).astimezone().date() > (
            now.astimezone().date()
        ) else ""  # fmt: skip
        assert left.replace("\xa0", " ") == f"{said}, until around {end}{day} {source}"
        rate = jobs.CLOUD_SECONDS_PER_CALL if claude else jobs.DEFAULT_SECONDS_PER_CALL
        facts = words(fold(run(app, open="facts"), "facts"))
        assert f"counts 25 questions for each claim left, at {rate:g} seconds a question" in facts
        # once this audit has timed enough questions, its own speed is the better estimate
        app.jobs.current.seconds_per_call = lambda: 2.0
        assert "About 17 min left" in words(run(app))
        assert "at 2 seconds a question, measured in this audit" in words(
            fold(run(app, open="facts"), "facts")
        )


def test_the_page_names_the_ai_that_reads_the_claims(screen):
    with held(screen, "C02", claude=True) as app:
        page = words(run(app))
        assert f"Each question asks Claude ({cloud.DEFAULT_MODEL}, in the cloud)" in page
        assert "If Claude stops answering, the audit pauses: no other AI fills in." in page
        assert f"in the cloud: {cloud.DEFAULT_MODEL}" in words(run(app, open="facts"))
    with held(screen, "C02") as app:
        page = words(run(app))
        # the model is the one the run recorded for its labels
        assert "Each question asks the AI on this computer (test-stance) whether" in page
        assert "Claude" not in page
        assert "On this computer: test-stance" in words(run(app, open="facts"))
        assert "Fixed rules, not the AI, then set the claim's status." in page


def test_the_model_check_shows_how_far_it_is_before_the_first_claim(screen):
    reached, go = threading.Event(), threading.Event()

    def check(progress=None):  # noqa: ANN001, ANN202
        progress(1_620_000_000, 9_000_000_000)
        reached.set()
        assert go.wait(60)
        return ModelCheck(ok=False, lines=[("fail", "Wrong SHA-256.")])

    app = screen(model_check=check)
    post(app, "/audit/start", next="/run")
    try:
        assert reached.wait(60)
        page = words(run(app))
        assert "Checking that the AI model file is the right one: 18%" in page
        assert f"0 of {CLAIMS} claims done" in page
    finally:
        go.set()
    wait(app.jobs.current)


def test_nothing_is_said_twice_while_it_runs(screen):
    """The page is about the audit, so neither the notice other pages show nor the answer of
    its two buttons is drawn over it. On another page both are."""
    notice = "The audit is running: 4 of 20 claims finished. <a href='/run'>See its progress</a>."
    with held(screen, "C05") as app:
        first = get(app, "/run").text
        assert AUDIT_STARTED not in first.split("<div class='pg-run'>")[0]
        assert "claims finished" not in first and "flash toast" not in first
        assert notice in get(app, "/claims").text
        post(app, "/audit/stop", next="/claims")
        assert AUDIT_STOPPING in get(app, "/claims").text
        assert AUDIT_STOPPING not in get(app, "/run").text
    app = screen()
    post(app, "/audit/start", next="/claims")
    app.jobs.current.stop.set()
    assert AUDIT_STARTED in get(app, "/claims").text
    wait(app.jobs.current)


def test_an_open_list_holds_the_page_still_at_an_address_of_its_own(screen):
    with held(screen, "C05") as app:
        page = run(app)
        assert "<details" not in page  # a refresh would shut it
        assert "href='/run?open=claims#claims' aria-expanded='false'" in page
        assert "href='/run?open=facts#facts' aria-expanded='false'" in page
        whole = get(app, "/run", open="claims").text
        page = run(app, open="claims")
        assert "http-equiv='refresh'" not in whole
        assert "It holds still while a list below is open." in page
        assert "href='/run' aria-expanded='true'" in page  # the same link shuts it
        assert "href='/run?open=claims%2Cfacts#facts' aria-expanded='false'" in page
        rows = table(page)
        assert len(rows) == CLAIMS
        assert rows["C01"][-1] == "Support found: do you agree?"
        assert rows["C05"][-1] == "Being read now" and rows["C05"][3].startswith("2 of ")
        assert rows["C06"][3:] == ["", "", "Waiting"]
        assert "<th scope='row'>C06</th>" in page  # nothing to open yet, so no link
        both = run(app, open="claims,facts")
        assert "<table class='rn-table'>" in both and "Status in the log" in both
        # what the address may not name is left out
        assert "http-equiv='refresh'" in get(app, "/run", open="deleted,<b>").text
        with closing(connect(app.case.db)) as conn:
            views = [
                json.loads(p)
                for (p,) in conn.execute("SELECT payload_json FROM audit_log WHERE action = 'view'")
            ]
        seen = [v for v in views if v["page"] == "/run"]
        assert seen and all("query" not in v and "query_left_out" not in v for v in seen)
    # over: ordinary folds, with the one the address names open
    page = run(app, open="claims")
    assert "<details id='claims' open>" in page and "<details id='facts'>" in page


def test_stop_says_that_the_claim_being_read_is_finished_first(screen):
    with held(screen, "C05", 2, finish=True) as app:  # nothing but the button stops it
        page = run(app)
        assert "<button type='submit'>Stop after C05</button>" in page
        assert "It finishes C05 first, about" in words(page)
        post(app, "/audit/stop", next="/run")
        page = run(app)
        assert state(page).startswith("The audit stops after C05. ")
        said = words(page)
        assert "Stop is pressed. It finishes C05 first" in said and "It stops in about" in said
        assert 'action="/audit/stop"' not in page  # pressed once is enough
    page = run(app)
    assert state(page) == f"You stopped the audit after 5 of {CLAIMS} claims."
    assert one(app, "SELECT COUNT(*) FROM run_claims WHERE state = 'done'")[0] == 5


def test_there_is_nothing_to_stop_on_the_last_claim(screen):
    with held(screen, "C20", 0, finish=True) as app:
        page = run(app)
        assert "C20 is the last claim. The audit ends when it is done" in words(page)
        assert 'action="/audit/stop"' not in page
        # a Stop pressed a moment before has nothing left to stop
        app.jobs.current.stop.set()
        assert state(run(app)).startswith("The audit is running.")
    assert "The audit is finished" in state(run(app))


def test_a_resumed_audit_does_not_count_the_answers_it_has_saved(screen):
    app = stopped(screen)  # C01 to C05 are done
    with held(screen, "C03", 1, app=app) as app:
        page = words(run(app, open="facts"))
        assert "Its answers are saved, so it takes seconds." in page
        # 15 claims left to ask about, not 18: 15 x 25 questions x 43 seconds
        assert "About 4 h 29 min left" in page
        assert "It leaves out 3 claims with saved answers" in page
        assert "It finishes C03 first. Finished claims are kept" in page  # and no time beside it


# ---------------------------------------------------------------- stopped, and how it goes on


def test_a_stopped_audit_resumes_from_here(screen):
    app = stopped(screen)
    page = run(app)
    done = sum(st.decision is not None for st in _states(app))
    assert done == 5
    assert "<button type='submit' class='primary'>Resume the audit</button>" in page
    assert f"5 of {CLAIMS} claims done" in page and "15 left, about 4 h 29 min" in words(page)
    assert "of the 5 finished claims need you. You can review them now" in words(page)
    assert "http-equiv='refresh'" not in get(app, "/run").text
    assert "k-note err" not in page  # the examiner stopped it: that is no fault
    facts = words(fold(page, "facts"))
    assert "Status in the log stopped" in facts and "by Dana Reyes" in facts
    # another examiner reads whose decision it was
    app.expert = "Lee Ortiz"
    assert state(run(app)) == f"Dana Reyes stopped the audit after 5 of {CLAIMS} claims."
    sent = form(run(app), "/audit/start")
    assert sent["next"] == "/run" and not {"ai_review", "label_all", "no_challenge"} & set(sent)
    app.components_for = reads(app, Supports())
    post(app, "/audit/start", **sent)
    wait(app.jobs.current)
    assert "The audit is finished" in state(run(app))


def test_a_resumed_audit_keeps_the_options_it_was_started_with(screen):
    labeler = Held("C02")
    app = screen(labeler)
    post(app, "/audit/start", next="/run", label_all="1", no_challenge="1")
    assert labeler.waiting.wait(60)
    post(app, "/audit/stop", next="/run")
    labeler.go.set()
    wait(app.jobs.current)
    page = run(app)
    facts = words(fold(page, "facts"))
    assert run_page.OPTIONS["label_all"] in facts and run_page.OPTIONS["no_challenge"] in facts
    assert run_page.OPTIONS["ai_review"] not in facts
    sent = form(page, "/audit/start")
    assert sent["label_all"] == sent["no_challenge"] == "1" and "ai_review" not in sent
    post(app, "/audit/start", **sent)
    wait(app.jobs.current)
    config = json.loads(one(app, "SELECT config_json FROM pipeline_runs ORDER BY id DESC")[0])
    assert config["label_settled"] and "challenge" not in config
    # the AI reviewer is on when the run names one that is no stand-in
    app = stopped(screen, "C02")
    config = json.loads(one(app, "SELECT config_json FROM pipeline_runs")[0])
    config["components"]["reviewer"] = "core.audit.review.EvidenceReviewer"
    change(app, "UPDATE pipeline_runs SET config_json = ?", json.dumps(config))
    page = run(app)
    assert form(page, "/audit/start")["ai_review"] == "1"
    assert run_page.OPTIONS["ai_review"] in words(fold(page, "facts"))


def test_an_audit_that_cannot_resume_yet_says_what_is_missing(screen):
    app = stopped(screen)
    app.expert = None
    page = run(app)
    assert 'action="/audit/start"' not in page
    assert "<a class='button primary' href='/'>Enter your name</a>" in page
    assert "The audit cannot resume yet. Enter your name." in words(page)
    app.expert = "Dana Reyes"
    # a claim nobody has checked
    change(app, "UPDATE claims SET status = 'proposed' WHERE id = 'C20'")
    page = run(app)
    assert 'action="/audit/start"' not in page
    assert "1 proposed claim waits for you to check." in words(page)
    assert f"href='{S.HREF[S.CLAIMS]}'>Go to step 3, Claims</a>" in page
    # the other pages say so too, and none leads to an audit that cannot go on
    for path in ("/", "/help", "/report"):
        there = get(app, path).text.split("<main", 1)[1]
        assert re.findall(r"<a class='button primary' href='([^']+)'>([^<]+)<", there) == [
            (S.HREF[S.CLAIMS], "Check the claims")
        ], path
    assert "After this: finish the audit." in words(get(app, "/").text)
    assert "Check the claims and finish the audit first." in words(get(app, "/report").text)
    said = "Next: check 1 proposed claim, then resume it on Set up and run."
    assert said in words(get(app, "/cases").text)
    change(app, "UPDATE claims SET status = 'accepted' WHERE id = 'C20'")
    assert "Finish the audit first." in words(get(app, "/report").text)
    # a phone nobody has said who used: the examiner may go on, and says so
    change(app, "DELETE FROM stipulations")
    page = run(app)
    tick = "<input type='checkbox' name='owners_ok' value='1' required>"
    assert tick in page and f"href='{S.HREF[S.PHONES]}'>Say who used it</a>" in page
    sent = form(page, "/audit/start")
    post(app, "/audit/start", **sent)
    refused = get(app, "/run").text  # not ticked: nothing starts, the reason shows
    assert "not ready" in refused and state(refused).startswith("You stopped the audit")
    before = app.jobs.current
    post(app, "/audit/start", **sent, owners_ok="1")
    assert app.jobs.current is not before
    app.jobs.current.stop.set()
    wait(app.jobs.current)


def test_a_case_moved_to_the_other_claude_model_says_so(screen):
    with held(screen, "C05", claude=True) as app:
        post(app, "/audit/stop", next="/run")
    post(app, "/cloud/case", mode="fast", allowed="1", model=cloud.NEEDS_NO_APPROVAL)
    page = run(app)
    assert "This case uses another Claude model now." in page and "has moved" not in page
    assert f"The audit reads all {CLAIMS} claims again" in words(page)


def test_a_refused_opus_5_5_is_not_offered_again(screen):
    app = ended(screen, Held("C02", 1, fails=CloudPaused(LOST)), claude=True)
    refusal = Refused(400, "your organization or workspace must have data retention enabled.")
    why = cloud.plain_failure(refusal, cloud.NEEDS_NO_APPROVAL)
    note = f"{run_page.STOPPED_ANSWERING}: {why}"
    change(app, "UPDATE pipeline_runs SET note = ?", note)
    said = words(run(app))
    assert "Anthropic's approval of this account for this model" in said
    assert "or choose Claude Opus 5.5" not in said


def test_a_case_moved_to_another_ai_reads_every_claim_again(screen):
    app = stopped(screen)
    assert "has moved" not in run(app)
    on_claude(app)
    page = run(app)
    assert "This case has moved to Claude since." in page
    assert f"The audit reads all {CLAIMS} claims again, about 27 min" in words(page)
    assert "class='primary'>Start again with Claude</button>" in page
    assert f"{CLAIMS} to read again" in page and "one case never mixes two AIs" in page
    # back on the AI that read them: it goes on where it stopped
    post(app, "/cloud/case", mode="local")
    page = run(app)
    assert "has moved" not in page and "class='primary'>Resume the audit</button>" in page
    # the other way round
    with held(screen, "C05", claude=True) as app:
        post(app, "/audit/stop", next="/run")
    post(app, "/cloud/case", mode="local")
    page = run(app)
    assert "This case has moved to this computer since." in page and "about 5 h 58 min" in page
    assert "class='primary'>Start again on this computer</button>" in page
    # Claude is chosen but cannot run: that is a step to finish, not a move
    on_claude(app)
    post(app, "/cloud/key/remove")
    page = run(app)
    assert "has moved" not in page and "The audit cannot resume yet." in page
    assert f"href='{S.HREF[S.AI]}'>Go to step 2, Where the AI runs</a>" in page


def test_a_claim_taken_out_since_stays_in_the_audits_list(screen):
    app = stopped(screen)
    with closing(connect(app.case.db)) as conn:
        actions.set_claim_status(conn, "C02", ClaimStatus.REMOVED, "expert:Dana Reyes")
    page = run(app)
    rows = table(page)
    assert len(rows) == CLAIMS and rows["C02"][-1] == "No longer one of the case's claims"
    assert rows["C01"][-1] == "Support found: do you agree?"


# ---------------------------------------------------------------- paused, and ended on an error


def test_a_paused_audit_lays_two_ways_on_side_by_side(screen):
    app = ended(screen, Held("C05", 2, fails=CloudPaused(LOST)), claude=True)
    first = run(app)
    # the same after Mabillon was closed and opened again: it comes from what the audit stored
    again = screen(home=app.home)
    for page in (first, run(again)):
        assert (
            state(page) == f"The audit is paused after 4 of {CLAIMS} claims. Choose how to go on."
        )
        said = words(page)
        assert "Claude stopped answering: Mabillon could not reach Anthropic." in said
        assert "Check the internet connection. No other AI filled in" in said
        assert "failed" not in said.split("Times, AI, rules and run number")[0]
        assert "Status in the log failed (how a pause is stored)" in said
        assert LOST in said  # its own words, whole
        ask, switch = page.split("<div class='rn-ways'>", 1)[1].split("</section>")[:2]
        assert "The 16 claims left. C05 starts over." in words(ask)
        assert "About 21 min, a rough estimate" in words(ask)
        assert "Questions to Anthropic, as before" in ask and "An internet connection" in ask
        assert "Resume the audit</button>" in ask
        assert f"All {CLAIMS} claims again. One case never mixes two AIs." in words(switch)
        assert "About 5 h 58 min, a rough estimate from another computer" in words(switch)
        assert "Nothing more to Anthropic" in switch
        assert f"<a class='button' href='{S.HREF[S.AI]}'>Switch to this computer</a>" in switch
    assert strip(first)["C05"] == "stopped here, starts over"
    assert page.count('action="/audit/start"') == 1  # nothing starts on its own, or twice
    # moved to this computer: the choice is made, and one button goes on
    post(again, "/cloud/case", mode="local")
    again.flash = None
    page = run(again)
    assert "rn-ways" not in page.split("</style>")[-1]
    assert "This case has moved to this computer since." in page


class Refused(Exception):
    def __init__(self, status: int | None, text: str = "") -> None:
        super().__init__(text)
        self.status_code = status
        self.request_id = "req_123"


@pytest.mark.parametrize(
    ("why", "head", "needs"),
    [
        (Refused(401), "Anthropic did not accept the cloud key.", "A cloud key that works."),
        (Refused(403), "Anthropic refused this key for this model.", "A cloud key that works."),
        (
            Refused(400, "Your credit balance is too low"),
            "the cloud key reached its spending limit.",
            "A cloud key that works.",
        ),
        (
            Refused(
                400,
                "In order to access this model, your organization or workspace must "
                "have data retention enabled.",
            ),
            "this Anthropic account cannot use Claude Opus 5.6 with zero data retention until "
            "Anthropic approves it. Choose Claude Opus 5.5 or this computer in step 2 of Set up "
            "and run.",
            "Anthropic's approval of this account for this model, or choose Claude Opus 5.5",
        ),  # fmt: skip
        (Refused(429), "Anthropic is limiting how fast this key can send.", "An internet"),
        (Refused(529), "Anthropic's service is busy or down.", "An internet"),
        (Refused(418, "<b>odd</b> leader"), "the cloud call failed.", "An internet"),
    ],
)
def test_every_pause_says_what_happened_and_what_it_needs(screen, why, head, needs):
    app = ended(screen, Held("C02", 1, fails=CloudPaused(LOST)), claude=True)
    note = f"{run_page.STOPPED_ANSWERING}: {cloud.plain_failure(why)}"
    change(app, "UPDATE pipeline_runs SET note = ?", note)
    page = run(app)
    said = words(page.split("<div class='rn-ways'>")[0])
    assert f"Claude stopped answering: {head}" in said
    assert "req_123" not in said and "HTTP" not in said  # what support needs is in the last fold
    assert note in words(fold(page, "facts"))
    assert needs in words(page.split("<div class='rn-ways'>")[1].split("</section>")[0])
    if why.status_code == 418:  # the service's own words are quoted, as text
        assert "The answer was: <b>odd</b> leader." in said and "<b>odd</b>" not in page


def test_a_case_moved_to_the_other_claude_model_starts_its_audit_again(screen):
    app = ended(screen, Held("C02", 1, fails=CloudPaused(LOST)), claude=True)
    assert "Resume the audit</button>" in run(app)
    post(app, "/cloud/case", mode="fast", allowed="1", model="claude-opus-5-5")
    app.flash = None
    page = run(app)
    assert "Start again with Claude</button>" in page and "Resume the audit</button>" not in page
    assert f"{CLAIMS} to read again" in words(page)


@pytest.mark.parametrize("start", [run_page.NOT_SENT, run_page.NOT_USED])
def test_a_pause_because_the_log_could_not_be_written_says_that(screen, start):
    fails = CloudPaused(f"{start}database is locked)")
    app = ended(screen, Held("C02", 1, fails=fails), claude=True)
    said = words(run(app).split("<div class='rn-ways'>")[0])
    assert "Mabillon could not write" in said and "Check that the disk is not full" in said
    assert "Claude stopped answering" not in said


def test_the_notes_of_a_pause_are_still_the_ones_the_code_writes():
    """The page tells a pause from an error by how the stored note begins."""
    root = Path(__file__).resolve().parents[1]
    # each is one string in the code, or two on neighboring lines: compared without the quotes
    written = "".join(
        re.sub(r"\"\s*f?\"", "", (root / f).read_text(encoding="utf-8"))
        for f in ("core/audit/_local_model.py", "core/llm/cloud.py", "core/pipeline.py")
    )
    for start in (
        run_page.STOPPED_ANSWERING,
        run_page.NOT_SENT,
        run_page.NOT_USED,
        run_page.CUT_OFF,
        run_page.NO_MODEL,
    ):
        assert start in written, start
    job = (root / "core/casework/jobs.py").read_text(encoding="utf-8")
    assert run_page.NOT_STARTED in job
    assert run_page._STOPPED_BY.fullmatch("stopped by expert:Dana Reyes after 6 of 20 claims")


def test_an_audit_ended_by_an_error_says_so_and_can_resume(screen):
    broke = ModelUnavailable("the local model returned an error 3 times in a row")
    app = ended(screen, Held("C05", 2, fails=broke))
    page = run(app)
    assert state(page) == f"The audit stopped after 4 of {CLAIMS} claims."
    said = words(page)
    assert "An error ended the audit. The 4 finished claims are kept. C05 starts over" in said
    assert "href='/help#bug-report'>send a bug report</a>" in page
    assert str(broke) in words(fold(page, "facts")) and str(broke) not in page.split("rn-more")[0]
    assert "Resume the audit</button>" in page
    # its model file: the step where it is set up is one press away
    change(app, "UPDATE pipeline_runs SET note = 'could not load the model (no file)'")
    page = run(app)
    assert "could not load the AI model file" in page and f"href='{S.HREF[S.AI]}'" in page


def test_an_audit_that_stopped_because_its_case_closed_is_no_error(screen):
    """Its drive went away, or its audit log or key file failed (ui/app.py `_shut`): nobody
    pressed Stop, and there is nothing to report to anyone."""
    with held(screen, "C05") as app:
        case, job = app.case, app.jobs.current
        app._shut(case)
    assert job.state == "stopped"
    app.open_case(case)
    page = run(app)
    assert state(page) == f"The audit stopped after 5 of {CLAIMS} claims."
    said = words(page)
    assert "The case closed while the audit ran. The 5 finished claims are kept." in said
    assert "An error ended" not in said and "bug report" not in page.split("rn-more")[0]
    assert "Resume the audit</button>" in page


def test_an_audit_that_ends_while_the_page_is_drawn_did_not_fail(screen, monkeypatch):
    """The page asks whether the audit runs before it reads the case. The other way round, one
    that finished in between was said to have ended on an error, on a page that stays as it is
    (the Windows walk of a first case, 2026-12-25)."""
    real = run_page._runs
    with held(screen, "C20", finish=True) as app:
        job = app.jobs.current

        def runs(conn: sqlite3.Connection) -> list[tuple]:
            rows = real(conn)
            job.components.labeler.go.set()  # the last answer comes in after the case was read
            wait(job)
            return rows

        monkeypatch.setattr(run_page, "_runs", runs)
        r = get(app, "/run")
    assert job.state == "done"
    assert "An error ended" not in r.text and "The audit stopped" not in r.text
    assert state(r.text).startswith("The audit is running.") and "http-equiv='refresh'" in r.text
    monkeypatch.undo()
    assert state(run(app)).startswith("The audit is finished.")


def test_an_audit_stored_as_finished_is_over_while_its_job_still_winds_up(screen):
    app = ended(screen, Supports())
    app.jobs.current.state = "running"  # between the audit's last entry and the job's own end
    page = run(app)
    assert state(page).startswith("The audit is finished.") and "has started" not in page


def test_an_audit_cut_off_by_closing_mabillon_says_that(screen):
    with held(screen, "C05") as app:
        # the case as it is on disk when Mabillon closes now, opened again
        copy = Path(app.home).with_name("closed")
        with closing(connect(app.case.db)) as conn:
            shutil.copytree(app.home, copy, ignore=shutil.ignore_patterns("case.db*"))
            to = next(copy.glob("*/case.json")).with_name("case.db")
            with closing(sqlite3.connect(to)) as target:
                conn.backup(target)
    page = run(screen(home=copy))
    assert state(page) == f"The audit stopped after 4 of {CLAIMS} claims."
    said = words(page)
    assert "Mabillon closed, or this computer shut down, while the audit ran." in said
    assert "The 4 finished claims are kept." in said and "Resume the audit</button>" in page


# ---------------------------------------------------------------- it did not start


def test_a_failed_model_check_stops_the_start_and_says_what_to_fix(screen):
    bad = ModelCheck(ok=False, lines=[("ok", "The config is valid."), ("fail", "Wrong SHA-256.")])
    app = screen(model_check=lambda progress=None: bad)
    post(app, "/audit/start", next="/run")
    wait(app.jobs.current)
    page = run(app)
    assert state(page) == "The audit did not start."
    assert f"href='{S.HREF[S.AI]}'>Go to step 2, Where the AI runs</a>" in page
    assert "failed its check, so no claim was read." in page
    assert page.count("Wrong SHA-256.") == 1 and "<li>The config is valid.</li>" in page
    assert "The audit before this one" not in page and "claims done" not in page


def test_a_start_that_failed_leaves_the_audit_before_it_as_it_was(screen):
    app = stopped(screen)

    def no_model(conn, ai_review, **kw):  # noqa: ANN001, ANN003, ANN202
        raise ModelConfigError("No usable model: model.json is missing")

    app.components_for = no_model
    post(app, "/audit/start", next="/run")
    wait(app.jobs.current)
    page = run(app)
    assert state(page) == "The audit did not start."
    said = words(page)
    assert "No usable model: model.json is missing." in said and "No claim was read." in said
    assert "The audit before this one" in said and f"5 of {CLAIMS} claims done." in said
    assert "5 of 5" in table(page)["C01"][3]  # the list below is that audit's

    def broken(conn, ai_review, **kw):  # noqa: ANN001, ANN003, ANN202
        raise ValueError("something <b>odd</b>")

    app.components_for = broken  # nothing Mabillon expects: back to the step that starts it
    post(app, "/audit/start", next="/run")
    wait(app.jobs.current)
    page = run(app)
    assert f"href='{S.HREF[S.AUDIT]}'>Go to step 5, Run the audit</a>" in page
    assert "something &lt;b&gt;odd&lt;/b&gt;" in page


# ---------------------------------------------------------------- finished


def _states(app: App) -> list:
    with closing(connect(app.case.db)) as conn:
        return claim_states(conn)


def _rows(page: str) -> dict[str, tuple[int, list[str]]]:
    """Where the claims stand: each status with its number and its claims."""
    ul = page.split("rn-stand'>", 1)[1].split("</ul>", 1)[0]
    out = {}
    for li in re.findall(r"<li.*?</li>", ul, re.S):
        n = int(re.search(r"<b class='n'>(\d+)</b>", li).group(1))
        label = html.unescape(re.search(r"<span class='w'>([^<]*)</span>", li).group(1))
        out[label] = n, re.findall(r"<a href='/claim\?id=[^']*'>([^<]*)</a>", li)
    return out


def test_a_finished_audit_counts_every_claim_by_the_status_it_carries(screen):
    app = ended(screen, Held(misquotes={"C02": 2, "C05": 1}))
    page = run(app)
    states = _states(app)
    rows = _rows(page)
    by_label: dict[str, list[str]] = {}
    for st in states:
        by_label.setdefault(st.label, []).append(st.name)
    named = {label: (len(c), sorted(c)) for label, c in by_label.items()}
    assert {k: (n, sorted(c)) for k, (n, c) in rows.items() if n} == named
    assert sum(n for n, _ in rows.values()) == CLAIMS == len(states)
    # nobody has accepted anything: no claim is Supported, and the page says why
    if not any(st.decision.verdict.value == "supported" for st in states):
        assert rows["Supported"] == (0, [])
        assert "The AI's word alone never makes a claim Supported." in page
    # what the AI said and Mabillon could not use, by claim, as the audit log has it: there each
    # claim's entry holds the total so far
    with closing(connect(app.case.db)) as conn:
        entries = [
            json.loads(p)
            for (p,) in conn.execute(
                "SELECT payload_json FROM audit_log WHERE action = 'pipeline.claim' ORDER BY seq"
            )
        ]
    before, bad = 0, {}
    for x in entries:
        if x["dropped_labels"] > before:
            bad[x["claim_id"]] = x["dropped_labels"] - before
        before = x["dropped_labels"]
    assert bad["C02"] >= 2 and bad["C05"] >= 1  # the two the stand-in misquoted for
    asked = entries[-1]["questions_asked"]  # the challenge step's own questions too
    assert asked >= one(app, "SELECT SUM(candidates_total) FROM run_claims")[0]
    said = words(page)
    assert (
        f"{sum(bad.values())} of the {asked:,} questions put to the AI got no usable answer."
        in said
    )
    listed = said.split("failed Mabillon's checks: ", 1)[1].split(".", 1)[0]
    assert re.findall(r"(\d+) for (C\d+)", listed) == [(str(n), c) for c, n in bad.items()]
    for c, row in table(page).items():
        assert (f"{bad[c]} not usable" in row[3]) if c in bad else ("usable" not in row[3])
    # the button opens the claim every page calls the next one
    with closing(connect(app.case.db)) as conn:
        st = S.standing(conn)
    need = len(st.to_review)
    assert state(page) == f"The audit is finished. {need} claims need you."
    assert f"href='{html.escape(S.claim_href(st.next_claim))}'>Review {st.next_claim.name}</a>" in (
        page
    )
    steps = [int(n) for n in re.findall(r"<span class='k-mark[^']*'[^>]*>(\d)", page)]
    assert steps == [S.REVIEW, S.RERUN, S.CONFIRM]
    n = sum(len({x.record_id for x in S.open_items(x)}) for x in st.to_review)
    assert f"{n:,} to read, counted claim by claim." in said
    assert "http-equiv='refresh'" not in get(app, "/run").text and PROGRESS not in page


@pytest.fixture(scope="module")
def reviewed(tmp_path_factory) -> Path:
    """The demo case after its audit and most of its review: 3 claims need the examiner."""
    root = tmp_path_factory.mktemp("demo")
    demo.reset(root)
    (case,) = cases.list_cases(demo.cases_dir(root))
    return case.db


@pytest.fixture
def decided(reviewed, tmp_path) -> Iterator[tuple[App, sqlite3.Connection]]:
    """A copy of it that a test may decide in, and the screen on it."""
    copy = tmp_path / "case.db"
    with closing(connect(reviewed)) as source, closing(sqlite3.connect(copy)) as target:
        source.backup(target)
    app = App(copy, "Test Examiner", port=PORT, model_check=None)
    with closing(connect(copy)) as conn:
        yield app, conn


def test_a_finished_audit_leads_through_every_step_to_the_report(decided):
    app, conn = decided
    who = "expert:Test Examiner"
    st = S.standing(conn)
    assert state(run(app)) == "The audit is finished. 3 claims need you."
    for x in st.to_review:
        for item in S.open_items(x):
            actions.decide_evidence(conn, item.id, EvidenceStatus.ACCEPTED, who, "Read it.")
        if x.agent_waiting:
            p = testability.proposals(conn, st.run)[x.claim.id]
            actions.decide_repair(conn, x.claim.id, p.run_id, p.attempt, False, who, "No.")
    page = run(app)
    assert (
        state(page) == "The audit is finished. Your latest decisions are not in the verdicts yet."
    )
    assert "class='primary'>Re-run verdicts</button>" in page
    r = post(app, "/redecide", **form(page, "/redecide"))
    assert r.status == 303 and r.header("Location") == "/run"
    page = run(app)
    assert "With the decisions made before the verdicts were re-run on" in page
    shown = S.standing(conn).run  # the re-run, on the evidence of the audit
    facts = words(fold(page, "facts"))
    assert f"Run {shown['evidence_from_run']}" in facts
    assert "Verdicts re-run" in facts and f"UTC, {shown['run_id']}" in facts
    # one claim nothing could test is left: it is checked by hand
    assert state(page) == "The audit is finished. 1 claim needs you."
    (last,) = S.standing(conn).to_review
    assert f"{last.name} needs you: check it yourself." in words(page)
    actions.confirm_verdict(conn, last.claim.id, who, "Checked by hand.")
    st = S.standing(conn)
    page = run(app)
    assert state(page) == (
        f"The audit is finished and every record is decided. {len(st.to_confirm)} verdicts wait "
        "for you to confirm them."
    )
    assert f"href='{html.escape(S.claim_href(st.next_claim))}#verdict'>Confirm the next" in page
    for x in st.to_confirm:
        actions.confirm_verdict(conn, x.claim.id, who, "Read it.")
    page = run(app)
    assert state(page) == "The audit is finished and every verdict is confirmed."
    assert f"href='{S.HREF[S.SAVE]}'>Go to the report</a>" in page


class Against(Supports):
    """The AI's stand-in, reading every record as going against its claim."""

    def label(self, assumption, candidate):  # noqa: ANN001, ANN201
        out = super().label(assumption, candidate)
        return out.model_copy(update={"stance": Stance.CONTRADICTS})


def counsel_accepts(conn: sqlite3.Connection, *items: str) -> None:
    """A lawyer's review of these items. No screen records one yet, so its rows are written here."""
    conn.executemany(
        "INSERT INTO evidence_reviews (id, evidence_id, seq, reviewer_kind, reviewer, status,"
        " reason, decided_at_utc) VALUES (?, ?, 1, 'counsel', 'counsel:Ann Lee',"
        " 'counsel_accepted', 'I read it.', '2026-12-24T00:00:00Z')",
        [(f"rv:c{i}", item) for i, item in enumerate(items)],
    )


def test_a_verdict_that_rests_on_what_counsel_accepted_says_so(screen):
    """It is neither a check of the records nor an expert's decision (rule 1b)."""
    app = ended(screen, Against())
    with closing(connect(app.case.db)) as conn, conn:
        states = claim_states(conn)
        checked = sum(st.label == "Contradicted" for st in states)
        items = [
            next(x.id for x in st.evidence if st.to_confirm(x))  # one record of two claims
            for st in states
            if any(map(st.to_confirm, st.evidence))
        ][:2]
        counsel_accepts(conn, *items)
        redecide(conn, "expert:Dana Reyes")
    assert checked > 1

    def tally() -> str:
        """Case overview's line on the claims it counts as Contradicted."""
        said = words(get(app, "/").text).split("What the words mean ", 1)[1]
        return said.split("Unproven", 1)[0].strip()

    ground = (
        "A check of the phone records, or records counsel accepted, goes against a key part of "
        "each claim."
    )
    assert ground in words(run(app))
    assert tally() == f"Contradicted{ground} {checked + 2}"
    assert f"{checked} by a check of the phone records, 2 by records counsel accepted" in words(
        get(app, "/report").text
    )

    # an expert dismissed what one of them rests on since: until the verdicts are run again, that
    # claim still counts here, and no check of the records went against it
    def dismiss(item: str) -> None:
        with closing(connect(app.case.db)) as conn:
            actions.decide_evidence(
                conn, item, EvidenceStatus.DISMISSED, "expert:Dana Reyes", "Another deal."
            )

    dismiss(items[0])
    ground = "The phone records, or records counsel accepted, go against a key part of each claim."
    assert ground in words(run(app))
    assert tally() == f"Contradicted{ground} {checked + 2}"
    dismiss(items[1])
    page = words(run(app))
    assert "The phone records go against a key part of each claim." in page
    assert "A check of the phone records goes against" not in page
    assert "counsel" not in tally()


def test_what_counsel_accepted_is_never_lent_an_experts_word(screen):
    """An expert accepted a record against a part that is not key. The verdict does not rest on it
    (rule 1), so the pages name counsel alone."""
    app = ended(screen, Against())
    with closing(connect(app.case.db)) as conn, conn:
        st = next(x for x in claim_states(conn) if x.claim.id == "C13")
        (part,) = (a.id for a in st.assumptions if not a.is_core)
        item = next(x.id for x in st.evidence if x.assumption_id == part)
        actions.decide_evidence(
            conn, item, EvidenceStatus.ACCEPTED, "expert:Dana Reyes", "Not what it means."
        )
        counsel_accepts(conn, next(x.id for x in st.evidence if st.to_confirm(x)))
        redecide(conn, "expert:Dana Reyes")
    pages = {path: words(get(app, path).text) for path in ("/", "/run", "/report")}
    ground = (
        "A check of the phone records, or records counsel accepted, goes against a key part of "
        "each claim."
    )
    assert ground in pages["/"] and ground in pages["/run"]
    assert "1 by records counsel accepted" in pages["/report"]
    assert not any("records an expert accepted" in said for said in pages.values())


def test_a_change_after_the_audit_asks_for_a_new_one(decided):
    app, conn = decided
    actions.add_person(conn, "Someone New", "expert:Test Examiner")
    page = run(app)
    assert state(page) == (
        "The audit is finished. A claim, a name, an account or what you said about a phone "
        "changed after the last audit. Run it again."
    )
    assert f"href='{S.HREF[S.AUDIT]}'>Go to Run the audit</a>" in page


def test_a_finished_page_without_a_name_asks_for_it_first(decided):
    app, conn = decided
    item = next(i for x in S.standing(conn).to_review for i in S.open_items(x))
    actions.decide_evidence(conn, item.id, EvidenceStatus.ACCEPTED, "expert:Pat", "Read it.")
    app.expert = None
    page = run(app)
    assert 'action="/redecide"' not in page
    assert "<a class='button primary' href='/'>Enter your name</a>" in page


def test_the_demos_scripted_labels_are_never_called_the_ais(decided):
    app, _ = decided
    page = words(run(app))
    assert "The demo's scripted labels read" in page and "The AI read" not in page
    assert "No AI ran in this demo: its labels are scripted" in page
    assert "of the 516 questions put to the demo's script got no usable answer." in page


# ---------------------------------------------------------------- names, long lists, no writes


def test_names_and_claims_show_as_the_text_they_are(screen):
    rude = '<img src=x onerror=alert(1)> the leader deleted it & is "guilty"'
    who = 'Dana <b>Leader</b> "Guilty" O\'Neil'
    labeler = Held("C05")
    app = screen(labeler, expert=who)
    change(app, "UPDATE claims SET text = ? || text WHERE id IN ('C02', 'C05')", rude)
    post(app, "/audit/start", next="/run")
    try:
        assert labeler.waiting.wait(60)
        pages = [run(app, open="claims,facts")]
        post(app, "/audit/stop", next="/run")
    finally:
        labeler.go.set()
    wait(app.jobs.current)
    app.expert = "Lee Ortiz"
    pages.append(run(app))
    assert state(pages[1]).startswith(f"{who} stopped the audit after ")
    for page in pages:
        assert "<img" not in page and "<b>Leader</b>" not in page
        assert rude in words(page)


def test_a_long_claim_name_breaks_and_leaves_the_room_to_the_claim(screen, monkeypatch):
    """The examiner numbers the claims. A long name takes its own lines, never the width of what
    the claim says or of a button."""
    name = "count-2-conspiracy-to-distribute"
    monkeypatch.setattr(status, "claim_name", lambda conn, c, para: name if c == "C05" else c)
    with held(screen, "C05", 1) as app:
        page = run(app, open="claims")
    for part in ("rn-strip", "k-claims rn-done", "rn-table"):
        assert f"class='{part} long'" in page
    assert "<button type='submit'>Stop after this claim</button>" in page
    assert f"Now on {name}, 1 of " in words(page)
    assert table(page.replace("rn-table long", "rn-table"))[name][-1] == "Being read now"
    cell = run_css.CSS.split(".pg-run .rn-table.long tbody th {", 1)[1].split("}")[0]
    assert "white-space: normal" in cell and "overflow-wrap: anywhere" in cell
    # hidden words after a name that is cut off would make the phone's page scroll sideways
    assert ".pg-run .rn-strip .vh { left: 0; }" in run_css.CSS


def test_a_long_audit_keeps_its_bar_and_its_list_short(screen, monkeypatch):
    monkeypatch.setattr(run_page, "MANY", 3)
    with held(screen, "C06", finish=True) as app:
        page = run(app, open="claims")
        assert "rn-strip" not in page
        marks = page.split("<div class='rn-marks'", 1)[1].split("</div>", 1)[0]
        assert marks.count("<span") == CLAIMS
        assert marks.count("class=done") == 5 and marks.count("class=now") == 1
        # one line for a screen reader, and every name under the pointer
        assert f"{CLAIMS} claims: 5 done, C06 being read now and 14 to come" in marks
        assert "title='C20: to come'" in marks
        so_far = page.split("aria-labelledby='done'", 1)[1].split("</section>", 1)[0]
        assert so_far.count("<li>") == 3 and "These are the first 3" in so_far
        assert len(table(page)) == CLAIMS  # nothing is left out of the list below
    page = run(app)
    assert re.search(r"<a href='/claims'>and \d+ more</a>", page)
    assert sum(n for n, _ in _rows(page).values()) == CLAIMS


def test_the_page_writes_nothing(screen, decided):
    """Drawn in every state on a connection that cannot write."""
    drawn = []

    def draw(app: App) -> None:
        with closing(sqlite3.connect(f"file:{app.case.db}?mode=ro", uri=True)) as conn:
            page = run_page.run_page(
                conn,
                app._page(),
                job=app._job("audit"),
                order=[r[0] for r in conn.execute("SELECT id FROM claims ORDER BY id")],
                cloud=app._cloud_choice(conn),
                ready=cases.readiness(app.case, conn, app._cloud_choice(conn)),
            )
        drawn.append(re.search(r"<title>([^<]*)", page).group(1).split(" · ")[0])

    draw(screen())
    with held(screen, "C03") as app:
        draw(app)
    draw(app)
    draw(ended(screen, Held("C02", 1, fails=CloudPaused(LOST)), claude=True))
    draw(decided[0])
    assert drawn == [
        "Audit progress",
        f"2 of {CLAIMS} done",
        "Audit stopped",
        "Audit paused",
        "Audit finished",
    ]
