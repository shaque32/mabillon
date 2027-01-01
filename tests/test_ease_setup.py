"""Ease of use on the first-run flow and Set up and run (2026-12-09): each test pins one small
change that saves the examiner a hunt, a scroll or a wrong turn. Nothing here changes what a
form does to the case."""

from __future__ import annotations

import re

import pytest

from core.casework import cases, jobs
from core.casework.model_check import ModelCheck
from core.llm import cloud
from eval import demo
from tests.test_read_more import HOST, PORT, app, get, visible  # noqa: F401
from tests.test_read_more_setup import (
    at_work,
    beside,
    chosen,
    drawn,
    having,
    in_view,
    opened,
    step_row,
)
from ui import cases_page, pages
from ui.app import App, Request
from ui.setup_case import OPEN

KEY = "sk-ant-test-0123456789abcdef"


@pytest.fixture
def own(tmp_path, monkeypatch) -> App:
    """A demo case of the test's own, whose choices may change, with a cloud config of its own."""
    monkeypatch.delenv(cloud.KEY_ENV, raising=False)
    demo.reset(tmp_path)
    (case,) = cases.list_cases(demo.cases_dir(tmp_path))
    a = App(home=demo.cases_dir(tmp_path), port=PORT, model_check=None,
            cloud_config=tmp_path / "cloud.json")  # fmt: skip
    a.open_case(case)
    return a


def post(screen: App, path: str, **form: str) -> None:
    form.setdefault("token", screen.token)
    screen.handle(Request("POST", path, {}, dict(HOST), form))


def _next(form: str) -> str:
    m = re.search(r'name="next" value="([^"]*)"', form)
    return m.group(1) if m else ""


def _name_form(page: str) -> str:
    return page.split('action="/expert"', 1)[1].split("</form>", 1)[0]


def _state(page: str) -> str:
    """Set up's one line on what it waits for, under its title."""
    line = page.split("<div class='k-state", 1)[1].split("</div>", 1)[0].partition(">")[2]
    return " ".join(re.sub(r"<[^>]+>", " ", line).split())


@pytest.fixture
def named(app: App) -> App:  # noqa: F811
    """The shared case with its examiner's name given, for this test only."""
    app.set_expert("Dana Reyes")
    yield app
    app.expert = None


# ---------------------------------------------------------------- the name form


def test_the_name_form_brings_the_expert_back_to_the_page_it_is_on(app: App, tmp_path):  # noqa: F811
    assert app.expert is None
    assert _next(_name_form(get(app, "/setup"))) == "/setup"
    assert _next(_name_form(get(app, "/cases"))) == "/cases"
    # with no case open, the name is saved and the cases page comes back
    fresh = App(home=tmp_path / "cases", port=8766, model_check=None)
    form = {"token": fresh.token, "name": "Dana Reyes", "next": "/cases"}
    resp = fresh.handle(Request("POST", "/expert", {}, dict(HOST), form))
    assert resp.status == 303 and ("Location", "/cases") in resp.headers
    assert fresh.expert == "Dana Reyes"


# ---------------------------------------------------------------- run the audit


def test_a_step_still_to_do_in_the_run_checklist_links_to_its_step(named: App):
    page = get(named, "/setup", open="run")
    assert _state(page) == "Step 5 of 5: not ready yet"
    ready = opened(page)
    todo = re.findall(r"<li><svg.*?</svg><a href='([^']+)'>(.*?)</a></li>", ready)
    # the demo case has not chosen where its AI runs, and that is all it waits for
    assert todo == [
        ("/setup?open=model", "Choose where the AI runs: in the cloud, or on this computer.")
    ]
    assert "<a class='button primary' href='/setup?open=model'>Go to step 2</a>" in ready
    assert "Start the audit" not in ready  # nothing to press that would only be refused
    # what is done is not listed again under Run: each done step says so at the side
    assert "Done:" not in in_view(ready)
    for name in ("files", "claims", "owners"):
        assert "Done: " in _beside(page, name) and "k-mark done" in _beside(page, name)
    assert "Done: " not in _beside(page, "model")


def _beside(page: str, name: str) -> str:
    """One step as the list at the side has it."""
    return beside(page).split(f"<li id='{name}'>", 1)[1].split("</li>", 1)[0]


# ---------------------------------------------------------------- claims


@pytest.fixture
def unproposed(own: App) -> App:
    """The same case with its files and no claim yet."""
    assert own.case is not None
    for table in ("review_actions", "check_results", "assumptions", "verdicts", "evidence_items",
                  "evidence_links", "claims"):  # fmt: skip
        _empty(own, table)
    return own


def _empty(screen: App, table: str) -> None:
    from core.db import connect

    conn = connect(screen.case.db)
    try:
        if conn.execute("SELECT 1 FROM sqlite_master WHERE name = ?", (table,)).fetchone():
            conn.execute("PRAGMA foreign_keys = OFF")
            conn.execute(f"DELETE FROM {table}")
            conn.commit()
    finally:
        conn.close()


def test_propose_names_the_case_s_ai_and_waits_for_step_2(unproposed: App):
    own = unproposed
    post(own, "/expert", name="Dana Reyes")
    step = opened(get(own, "/setup", open="claims"))  # the demo has not chosen where its AI runs
    assert 'action="/claims/propose"' not in step  # nothing to press that would only be refused
    assert (
        "<a class='button primary' href='/setup?open=model'>Go to step 2: where the AI runs</a>"
        in step
    )
    assert "The AI proposes claims, and it is not ready yet." in step
    # it would not run there before a choice
    assert "on this computer" not in step and "Claude" not in step
    assert "The AI reads the document one paragraph at a time" in step
    post(own, "/cloud/case", mode="local")
    step = opened(get(own, "/setup", open="claims"))
    assert (
        "<button type='submit' class='primary'>Propose claims with the AI on this computer</button>"
        in step
    )
    assert "step 2" not in step
    post(own, "/cloud/key", api_key=KEY)
    post(own, "/cloud/case", mode="fast", allowed="1")
    step = opened(get(own, "/setup", open="claims"))
    assert "<button type='submit' class='primary'>Propose claims with Claude</button>" in step


# ---------------------------------------------------------------- the model


def test_not_chosen_yet_says_the_audit_waits_on_it_too(named: App):
    said = in_view(step_row(get(named, "/setup"), "model"))
    assert "Not chosen yet, so no cloud AI is used" in said
    assert "Choose before you propose claims or run the audit again." in said
    assert _state(get(named, "/setup", open="model")) == "Step 2 of 5: choose where the AI runs"


def test_the_model_on_this_computer_shows_only_where_it_is_picked(own: App):
    """Its state and its check stand under "On this computer" once that is picked, and are not in
    the way of a case that runs in the cloud. Both places stand side by side, so the other one is
    one click away; what each needs is on the card itself."""
    from ui.css import setup as setup_css

    rule = ".pg-setup .su-ai:has(input[value=local]:checked) .su-local { display: block; }"
    assert ".pg-setup .su-cloudy, .pg-setup .su-local, .pg-setup .su-stays { display: none; }" in (
        setup_css.CSS
    )
    assert rule in setup_css.CSS.replace(
        ".pg-setup .su-ai:has(input[value=fast]:checked) .su-cloudy,\n", ""
    )
    own.model_check = lambda *a, **k: None  # any check, so the page offers to run it
    post(own, "/expert", name="Dana Reyes")
    for mode in ("", "fast", "local"):
        if mode:
            post(own, "/cloud/key", api_key=KEY)
            post(own, "/cloud/case", mode=mode, allowed="1" if mode == "fast" else "")
        step = opened(get(own, "/setup", open="model"))
        picked = re.findall(r"<input type='radio' name='mode' value='(\w+)' checked", step)
        assert picked == ([mode] if mode else [])
        here = step.split("<div class='su-local' id='local-model'>", 1)[1].split("</div>", 1)[0]
        assert "Not checked yet." in here and "Check the model now</button>" in here
        assert "<strong>Needs</strong> a 9&nbsp;GB model file" in step  # on the card, in view


# ---------------------------------------------------------------- audit progress


def test_on_a_phone_the_audits_list_shows_each_finding_on_a_line_of_its_own(app: App):  # noqa: F811
    from ui.css import run as run_css

    page = get(app, "/run")
    table = page.split("<table class='rn-table'>", 1)[1].split("</table>", 1)[0]
    row = re.findall(r"<tr><td>.*?</tr>", table, re.S)[0]
    # the counts say what they count when the header row is hidden
    assert "<td data-label='Questions asked'>" in row and "<td data-label='New calls'>" in row
    # the finding is the last of the row's six cells, and that cell takes the whole width
    assert re.search(r"<td class='k-plain'><span class='verdict (?:(?!<td).)*</tr>$", row)
    assert len(re.findall(r"<t[dh][ >]", row)) == 6
    # the list stacks as soon as its six columns no longer fit: half a screen, and a phone
    narrow = run_css.CSS.split("@media (max-width: 960px)", 1)[1]
    assert ".rn-table thead" in narrow and "clip-path: inset(50%)" in narrow
    assert ".rn-table :is(td:nth-child(3), td:nth-child(6)) { grid-column: 2 / -1; }" in narrow
    desktop = run_css.CSS.split("@media")[0]
    assert "attr(data-label)" in narrow and "attr(data-label)" not in desktop
    # a claim still to come has an empty cell: no "Questions asked" with nothing after it
    assert "td[data-label]:not(:empty)::before" in narrow


def _solid(page: str) -> list[tuple[str, str]]:
    """Every solid button of the page that is a link: where it leads and what it says."""
    return re.findall(r"<a class='button primary' href='([^']*)'>([^<]*)</a>", page)


def test_a_finished_audit_leads_on_to_the_claims(app: App):  # noqa: F811
    page = get(app, "/run")
    # the next claim that needs the examiner, and beside it the way to all of them
    ((href, words),) = _solid(page)
    assert href.startswith("/claim?id=") and words == "Review D03"
    every = "<a href='/claims'>See all claims</a>"
    assert page.index(words) < page.index(every) < page.index("<table class='rn-table'>")
    # nothing is left to wait for: no bar, no question being asked, no reload
    assert "rn-strip" not in page.split("</style>")[-1] and "<progress" not in page
    assert "http-equiv='refresh'" not in page


def test_a_start_that_failed_its_model_check_does_not_lead_on_to_the_claims(app: App, monkeypatch):  # noqa: F811
    """An earlier audit finished, a new one did not start: the next step is the model, so the
    solid button that reviews a claim is not drawn under "The audit did not start"."""
    failed = jobs.Job("audit", app.case.db, state="failed")
    failed.check = ModelCheck(ok=False, lines=[("fail", "The model file is missing.")])
    monkeypatch.setattr(app.jobs, "current", failed)
    page = get(app, "/run")
    assert "The audit did not start." in page and "failed its check" in page
    assert "The model file is missing." in page
    assert _solid(page) == [("/setup?open=model#model", "Go to step 2, Where the AI runs")]
    # nor under a start that failed for another reason before it wrote a run (missing parts,
    # the model's settings): the run on the page is the earlier audit, the message is new
    failed.check, failed.message = None, "The audit did not start: no API key is set."
    page = get(app, "/run")
    assert "No API key is set" in page
    assert _solid(page) == [("/setup?open=model#model", "Go to step 2, Where the AI runs")]
    assert "The audit before this one" in page  # what is below it belongs to that one
    monkeypatch.setattr(app.jobs, "current", None)
    assert [words for _, words in _solid(get(app, "/run"))] == ["Review D03"]


# ---------------------------------------------------------------- cases


def test_the_cases_page_makes_its_likely_next_click_the_solid_one(app: App, tmp_path):  # noqa: F811
    page = pages.Page("t", "Dana Reyes")

    def solid(*rows: cases_page.Row, **more) -> list[str]:  # noqa: ANN003
        """The cases whose button is solid. "New case", above them, never is."""
        head, *drawn = cases_page.cases_page(page, tmp_path, rows, **more).split("<li class='cs-")
        assert "primary" not in head.split("</style>")[-1]
        return [re.search(r'class="q">(.*?)<', li)[1] for li in drawn if "primary" in li]  # type: ignore[index]

    one, last = cases_page.Row("a", "A", used=1.0), cases_page.Row("b", "B", used=2.0)
    locked = cases_page.Row("c", "C", lock="locked", used=3.0)
    shut = cases_page.Row("d", "D", opens=False, used=4.0)
    assert solid(one) == ["A"]  # the demo's first click
    assert solid(one, last) == ["B"]  # the case used last
    assert solid(one, last, locked) == ["C"]
    assert solid(one, shut) == ["A"] and solid(shut) == []  # nothing opens it: no button
    assert solid(one, last, open_now="a") == ["A"]  # the case that is open
    refused = cases_page.NotOpened("c", "That does not open this case.")
    assert solid(one, last, locked, open_now="a", not_opened=refused) == ["C"]
    first = cases_page.new_case_page(page, tmp_path, first=True)
    assert "<button type='submit' class='primary'><span>Make the case<" in first
    assert first.split("</style>")[-1].count("primary") == 1
    assert "Mabillon cannot recover a lost passphrase" in visible(first)  # the warning stays
    assert get(app, "/cases").split("</style>")[-1].count("primary") == 1


# ---------------------------------------------------------------- the rail


def test_the_step_still_to_do_is_the_one_open_card(named: App):
    from ui.css import setup as setup_css

    page = drawn(named, "", having(audited=False))
    assert "<section class='pg-setup' id='model'>" in page
    now = re.findall(r"<li aria-current='step'><span class='k-mark now'>(\d)</span>", beside(page))
    assert now == ["2"]
    assert opened(page).count("<section class='k-card su-step") == 1
    assert "Step 2 of 5: choose where the AI runs" in _state(page)
    assert "<button type='submit' class='primary'>Save and go to step 5</button>" in opened(page)
    assert _solid_buttons(page) == 1  # the page's one main action
    assert "shadow" not in setup_css.CSS  # no card on the page has one


def _solid_buttons(page: str) -> int:
    main = page.split("<main", 1)[1]
    return main.count("class='primary'") + main.count("class='button primary'")


def test_the_line_under_the_title_says_what_the_page_waits_for(named: App):
    def says(step: str = "", change=None) -> str:
        return _state(drawn(named, step, change))

    # audited, and where a new run's AI would work is not asked for until one is started
    assert "Step" not in says()
    assert says("", having(job=at_work("audit"))) == "Step 5 of 5: the audit is running"
    assert (
        says("", having(job=at_work("model_check")))
        == "Step 2 of 5: checking the model on this computer"
    )
    assert (
        says("", chosen(allowed=True, job=at_work("propose")))
        == "Step 3 of 5: Claude is reading the document"
    )
    # never audited: the first step still to do, then the audit
    assert says("", having(audited=False)) == "Step 2 of 5: choose where the AI runs"
    assert says("", chosen(audited=False)) == "Step 5 of 5: run the audit"
    half = {"manifest": {"c1": 1}, "claim_order": ["c1", "c2"], "note": ""}
    assert says("", chosen(audited=False, attempt=half)) == "Step 5 of 5: go on with the audit"
    assert says("run", chosen()) == "Step 5 of 5: run the full audit again"
    assert says("claims") == "Step 3 of 5: all 23 claims are accepted"
    assert says("owners").startswith("Step 4 of 5: ")
    # what comes before every step
    key = having(audited=False, protection="encrypted", recovery_key="AAAA")
    assert says("", key) == "Before step 2: write down the recovery key"
    named.expert = None
    assert says("claims") == "Before anything else: enter your name"


def test_a_new_case_starts_with_the_files_and_walks_the_steps(tmp_path, monkeypatch):
    """A case with nothing in it: Files is the open step with its upload forms in view; the other
    steps stand at the side, each with what it is for, and the audit says what it waits for. Once
    where the AI runs is chosen, that step is done, still open to change, and nothing about it is
    lost."""
    monkeypatch.delenv(cloud.KEY_ENV, raising=False)
    fresh = App(home=tmp_path / "cases", port=PORT, model_check=None,
                cloud_config=tmp_path / "cloud.json")  # fmt: skip
    post(fresh, "/expert", name="Dana Reyes")
    post(fresh, "/case/new", name="Fresh case")
    page = get(fresh, "/setup")
    assert _state(page) == "Step 1 of 5: add the files"
    assert "<section class='pg-setup' id='files'>" in page
    files = in_view(opened(page))
    assert "Mabillon checks what the document says against the phones' own records." in files
    assert "It needs both." in files
    # the upload forms are in view, not behind a click
    assert opened(page).split("<details", 1)[0].count("action='/case/import'") == 2
    assert _solid_buttons(page) == 1
    sides = {n: " ".join(in_view(_beside(page, n)).split()) for n in OPEN.values() if n != "files"}
    assert "1 " not in sides["claims"].replace("Claims 1", "")
    assert sides["model"].endswith("In the cloud, or on this computer")
    assert sides["claims"].endswith("The AI proposes them, you accept each one")
    assert sides["run"].endswith("Each claim checked against the phone records")
    assert "Done" not in " ".join(sides.values())
    # what the examiner states about AI is on its own step, whole, with nothing ticked
    model = get(fresh, "/setup", open="model")
    assert "Step 2 of 5: choose where the AI runs" in _state(model)
    # but the Claude model, which starts on the recommended one
    ticked = re.findall(r"<input[^>]* checked[^>]*>", opened(model))
    assert len(ticked) == 1 and "name='model' value='claude-opus-5-6'" in ticked[0]
    run = opened(get(fresh, "/setup", open="run"))
    assert "The audit can start when these are done." in run and "Start the audit" not in run
    for address in ("files", "model", "claims"):
        assert "<li><svg" in run and f"href='/setup?open={address}'" in run, address
    assert "class='su-tally'" not in page  # nothing audited: no verdict is counted
    assert "SHA-256" not in in_view(opened(page))  # no file, so no hash is claimed

    post(fresh, "/cloud/case", mode="local")
    page = get(fresh, "/setup")
    assert "k-mark done" in _beside(page, "model")
    assert "On this computer." in in_view(_beside(page, "model"))
    assert "<section class='pg-setup' id='files'>" in page  # the first step still to do
    step = opened(get(fresh, "/setup", open="model"))
    assert "This case then runs only on this computer. If unsure, tick it." in in_view(step)
    # a form inside the done step comes back to it
    assert 'name="next" value="/setup?open=model"' in step
