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
from tests.test_read_more_setup import in_view, step, step_kind
from ui import cases_page, pages, setup_page
from ui.app import App, Request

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


def test_a_step_still_to_do_in_the_run_checklist_links_to_its_step(app: App):  # noqa: F811
    page = get(app, "/setup")
    ready = page.split("<ul class='ready'>", 1)[1].split("</ul>", 1)[0]
    todo = re.findall(r"<li class='todo'>(.*?)</li>", ready)
    assert todo  # the demo case has not chosen where its AI runs
    assert all("<a href='#model'>" in t for t in todo if "where the AI runs" in t)
    for anchor in re.findall(r"href='#(\w+)'", ready):
        assert f"id='{anchor}'" in page  # each link lands on a step that is there
    # what is done is not listed again under Run: each done step is its own row of the rail
    assert "<li class='ok'>" not in ready and "Done:" not in in_view(step(page, "run"))
    for name in ("files", "claims", "owners"):
        assert step_kind(page, name) == "row done"
        assert "aria-label='Done'" in step(page, name).split("</summary>", 1)[0]


# ---------------------------------------------------------------- claims


def _propose(page: str) -> str:
    return page.split('action="/claims/propose"', 1)[1].split("</form>", 1)[0]


def test_propose_names_the_case_s_model_and_waits_for_step_4(own: App):
    post(own, "/expert", name="Dana Reyes")
    form = _propose(get(own, "/setup"))  # the demo has not chosen where its AI runs
    assert "<button type='submit' disabled>Propose claims</button>" in form
    assert "local model" not in form  # it would not run there before a choice
    assert "First, step 4: <a href='#model'>Choose where the AI runs" in form
    post(own, "/cloud/case", mode="local")
    form = _propose(get(own, "/setup"))
    assert "<button type='submit'>Propose claims with the local model</button>" in form
    assert "step 4" not in form
    post(own, "/cloud/key", api_key=KEY)
    post(own, "/cloud/case", mode="fast", allowed="1")
    form = _propose(get(own, "/setup"))
    assert "<button type='submit'>Propose claims with Opus</button>" in form


# ---------------------------------------------------------------- the model


def test_not_chosen_yet_says_the_audit_waits_on_it_too(app: App):  # noqa: F811
    page = get(app, "/setup")
    cloud_box = page.split("<div id='cloud'>", 1)[1]
    # the chip beside the step's heading says "Not chosen yet"; the line says what waits on it
    assert "Choose before proposing claims or running the audit." in cloud_box
    assert "Not chosen yet" in page.split("<div id='cloud'>", 1)[0]


def test_the_local_model_folds_while_the_case_runs_on_fast(own: App, monkeypatch):
    post(own, "/expert", name="Dana Reyes")
    page = get(own, "/setup")
    # no choice yet: the local model may be needed, so its state is in view under the choice
    # that needs it, and its check opens there
    local = page.split("<div class='opt'>")[2]
    assert "value='local'" in local
    fold = local.split("<details class='fold' id='local-model'>", 1)[1].split("</details>", 1)[0]
    assert "not used while Fast is chosen" not in fold
    assert "Needed only for a case that runs on this computer." in fold
    assert "Check the model now" in fold
    assert "The local model" in in_view(step(page, "model"))
    post(own, "/cloud/key", api_key=KEY)
    post(own, "/cloud/case", mode="fast", allowed="1")
    page = get(own, "/setup", open="model")
    fold = page.split("<details class='fold' id='local-model'>", 1)[1].split("</details>", 1)[0]
    # "chosen", not "runs on": Fast can be chosen and unable to run (its key removed)
    assert "The local model: not used while Fast is chosen for this case" in fold
    assert "Needed only for a case that runs on this computer." not in fold
    assert "Check the model now" in fold and "Check the model now" not in visible(page)
    # while a check runs the page reloads itself, so the fold is drawn open to be read
    real = setup_page.setup_page
    monkeypatch.setattr(
        setup_page,
        "setup_page",
        lambda c, pg, **kw: real(c, pg, **{**kw, "job_kind": "model_check"}),
    )
    assert "<details class='fold' id='local-model' open>" in get(own, "/setup")
    monkeypatch.undo()
    post(own, "/cloud/case", mode="local")
    page = get(own, "/setup", open="model")
    assert "not used while Fast is chosen" not in page
    assert "Needed only for a case that runs on this computer." in page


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


def test_the_step_still_to_do_is_the_one_open_card(app: App):  # noqa: F811
    from ui.css import setup as setup_css

    page = get(app, "/setup")
    rail = page.split("<ol class='steps'", 1)[1].split("</ol><h2 class='cf-head'>", 1)[0]
    now = re.findall(
        r"<li class='step now'><div class='panel'><div class='phead'>.*?<h2 id='(\w+)'>", rail
    )
    assert now == ["model"]
    assert "<span class='chip todo'>Not chosen yet</span>" in step(page, "model")
    assert "<button type='submit' class='primary'>Save the choice</button>" in step(page, "model")
    assert page.count("class='primary'") == 1  # the page's one main action
    # the step that waits, and only it, takes the accent edge; no card on the page has a shadow
    assert (
        ".step.now .panel { padding: var(--s5); border-color: var(--accent-line); }"
        in setup_css.CSS
    )
    assert "shadow" not in setup_css.CSS
    # no label or progress dashes over the headline: the rail under it shows how far the case is
    assert "<div class='pg-setup'><header class='hero'><h1>1 step needs you</h1></header>" in page
    assert "class='eyebrow'" not in page and "class='pips'" not in page


def test_the_headline_says_what_the_page_waits_for(app: App, monkeypatch):  # noqa: F811
    real = setup_page.setup_page

    def with_(**over: object) -> str:
        monkeypatch.setattr(
            setup_page, "setup_page", lambda c, pg, **kw: real(c, pg, **{**kw, **over})
        )
        page = get(app, "/setup")
        monkeypatch.undo()
        return page.split("<header class='hero'>", 1)[1].split("</header>", 1)[0]

    assert "<h1>1 step needs you</h1>" in with_()
    assert "<h1>The audit is running</h1>" in with_(job_kind="audit")
    assert "<h1>Checking the model</h1>" in with_(job_kind="model_check")
    # never audited: Run waits too
    assert "<h1>2 steps need you</h1>" in with_(audited=None)


def test_a_new_case_starts_with_the_files_and_walks_the_rail(tmp_path, monkeypatch):
    """A case with nothing in it: Files is the one open card with its upload forms in view;
    the other steps are quiet rows, each with what it waits for, and Run waits, locked. After
    the choice of where the AI runs, that step is a done card, still open, and nothing about it
    is lost."""
    monkeypatch.delenv(cloud.KEY_ENV, raising=False)
    fresh = App(home=tmp_path / "cases", port=PORT, model_check=None,
                cloud_config=tmp_path / "cloud.json")  # fmt: skip
    post(fresh, "/expert", name="Dana Reyes")
    post(fresh, "/case/new", name="Fresh case")
    page = get(fresh, "/setup")
    assert "<h1>Start with the files</h1>" in page
    assert "<ol class='steps' aria-label='Steps: 0 of 5 done'>" in page
    assert step_kind(page, "files") == "now"
    files = in_view(step(page, "files"))
    assert "Import the government document. Import at least one phone report." in files
    assert "No files yet." in files
    # the upload forms are in view, not behind a click
    assert "<details class='add-files' open>" in step(page, "files")
    assert step(page, "files").count("action='/case/import'") == 2
    assert step_kind(page, "claims") == "row todo"
    assert "Add claims: propose them with the model, or add your own." in in_view(
        step(page, "claims")
    )
    assert step_kind(page, "owners") == "row idle"
    # the choice never shuts (its two consent boxes stay in view): a quiet open card, no row
    assert step_kind(page, "model") == "card todo"
    assert "Not chosen yet" in in_view(step(page, "model"))
    assert "<div class='consent'>" in step(page, "model")
    assert "<details class='panel" not in step(page, "model")
    assert page.count(" class='primary'") == 1  # Save the choice is not the page's main action
    assert step_kind(page, "run") == "later"
    run = step(page, "run")
    assert re.search(
        r"<button type='submit' class='primary' disabled>.*Start the audit</button>", run
    )
    assert "sidecard audit" not in page  # nothing audited: no verdict bar is drawn
    assert "<dd>None yet</dd>" in page  # no file, so no hash is claimed

    post(fresh, "/cloud/case", mode="local")
    page = get(fresh, "/setup")
    assert step_kind(page, "model") == "card done"
    assert "On this computer." in in_view(step(page, "model"))
    assert "This case then runs only on this computer. If unsure, tick it." in in_view(
        step(page, "model")
    )
    assert step_kind(page, "files") == "now"
    # a form inside the done card comes back to it
    assert 'name="next" value="/setup?open=model#cloud"' in step(page, "model")
