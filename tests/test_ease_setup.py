"""Ease of use on the first-run flow and Set up and run (2026-12-09): each test pins one small
change that saves the examiner a hunt, a scroll or a wrong turn. Nothing here changes what a
form does to the case."""

from __future__ import annotations

import re

import pytest

from core.casework import cases
from core.llm import cloud
from eval import demo
from tests.test_read_more import HOST, PORT, app, get, visible  # noqa: F401
from ui import pages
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
    assert "<a " not in "".join(re.findall(r"<li class='ok'>(.*?)</li>", ready))  # done stays plain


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
    cloud_box = get(app, "/setup").split("<div id='cloud'>", 1)[1]
    assert (
        "Not chosen yet. Choose where this case&#x27;s AI runs before proposing claims or "
        "running the audit." in cloud_box
    )


def test_the_local_model_folds_while_the_case_runs_on_fast(own: App, monkeypatch):
    post(own, "/expert", name="Dana Reyes")
    page = get(own, "/setup")
    assert "<h3>The local model</h3>" in page  # no choice yet: it may be needed
    assert "Check the model now" in visible(page)
    post(own, "/cloud/key", api_key=KEY)
    post(own, "/cloud/case", mode="fast", allowed="1")
    page = get(own, "/setup")
    assert "<h3>The local model</h3>" not in page
    fold = page.split("<details class='fold' id='local-model'>", 1)[1].split("</details>", 1)[0]
    # "chosen", not "runs on": Fast can be chosen and unable to run (its key removed)
    assert "The local model: not used while Fast is chosen for this case" in fold
    assert "Check the model now" in fold and "Check the model now" not in visible(page)
    # while a check runs the page reloads itself, so the fold is drawn open to be read
    real = pages.setup_page
    monkeypatch.setattr(
        pages, "setup_page", lambda c, pg, **kw: real(c, pg, **{**kw, "job_kind": "model_check"})
    )
    assert "<details class='fold' id='local-model' open>" in get(own, "/setup")
    monkeypatch.undo()
    post(own, "/cloud/case", mode="local")
    assert "<h3>The local model</h3>" in get(own, "/setup")


# ---------------------------------------------------------------- audit progress


def test_on_a_phone_the_run_table_leads_with_the_finding(app: App):  # noqa: F811
    from ui.css import setup as setup_css

    page = get(app, "/run")
    table = page.split("<table class='runlist'>", 1)[1].split("</table>", 1)[0]
    row = re.findall(r"<tr><td>.*?</tr>", table, re.S)[0]
    # the counts say what they count when the header row is hidden
    assert "<td data-label='Labeled'>" in row and "<td data-label='New model calls'>" in row
    phone = setup_css.CSS.split("@media (max-width: 600px)", 1)[1]
    assert "table.runlist thead" in phone and "clip-path: inset(50%)" in phone
    assert "table.runlist tbody td:nth-child(6) { grid-column: 3 / -1; grid-row: 1; }" in phone
    desktop = setup_css.CSS.split("@media")[0]
    assert "attr(data-label)" in phone and "attr(data-label)" not in desktop
    # a claim not labeled yet has an empty cell: no "Labeled" with nothing after it
    assert "td[data-label]:not(:empty)::before" in phone


def test_a_finished_audit_leads_on_to_the_claims(app: App):  # noqa: F811
    page = get(app, "/run")
    button = "<a class='button primary' href='/claims'>Review the claims</a>"
    assert button in page
    assert page.index(button) < page.index("<table class='runlist'>")  # above the long table


def test_a_start_that_failed_its_model_check_does_not_lead_on_to_the_claims(app: App, monkeypatch):  # noqa: F811
    """An earlier audit finished, a new one did not start: the next step is the model, so the
    solid Review the claims button is not drawn under "The audit did not start"."""
    from types import SimpleNamespace

    failed = SimpleNamespace(
        running=False,
        state="failed",
        check=SimpleNamespace(ok=False, lines=[("fail", "The model file is missing.")]),
    )
    real = pages.run_page
    monkeypatch.setattr(pages, "run_page", lambda c, pg, **kw: real(c, pg, **{**kw, "job": failed}))
    page = get(app, "/run")
    assert "The audit did not start: the model failed its check." in page
    assert "Review the claims" not in page
    # nor under a start that failed for another reason before it wrote a run (missing parts,
    # the model's settings): the run on the page is the earlier audit, the message is new
    failed.check, failed.message = None, "The audit did not start: no API key is set."
    page = get(app, "/run")
    assert "no API key is set" in page and "Review the claims" not in page
    failed.state = "done"
    assert "Review the claims" in get(app, "/run")


# ---------------------------------------------------------------- cases


def test_the_cases_page_makes_its_likely_next_click_the_solid_one(app: App, tmp_path):  # noqa: F811

    page = pages.Page("t", "Dana Reyes")
    one = pages.cases_page(page, tmp_path, [("demo", "Demo", "Audited.", "plain")], None)
    assert one.count("class='primary'") == 1
    assert "<button type='submit' class='primary'>Open</button>" in one  # the demo's first click
    assert "<button type='submit'>Make the case</button>" in one
    none = pages.cases_page(page, tmp_path, [], None)
    assert "<button type='submit' class='primary'>Make the case</button>" in none
    two = [("a", "A", "Audited.", "plain"), ("b", "B", "New.", "plain")]
    assert "class='primary'" not in pages.cases_page(page, tmp_path, two, None)
    locked = pages.cases_page(page, tmp_path, [("a", "A", "Locked.", "locked")], None)
    assert "class='primary'" not in locked  # its button unlocks: the passphrase comes first
    assert "Mabillon cannot recover a lost passphrase" in visible(one)  # the warning stays
    assert get(app, "/cases").count("class='primary'") == 1


# ---------------------------------------------------------------- the step strip


def test_the_step_still_to_do_reads_as_a_link_to_its_section(app: App):  # noqa: F811
    from ui.css import setup as setup_css

    page = get(app, "/setup")
    strip = page.split("<ol class='steps'", 1)[1].split("</ol>", 1)[0]
    todo = re.findall(r"<li class='step todo'><a href='#(\w+)'>", strip)
    assert todo == ["model"] and "<h2 id='model'>" in page
    assert "ol.steps .todo a .name { text-decoration: underline 1px;" in setup_css.CSS
