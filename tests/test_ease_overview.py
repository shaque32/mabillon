"""The ease-of-use pass on the Case page, Claims, Add a claim and the frame every page shares
(2026-12-09): one obvious next step, nothing to hunt for. Layout, order, labels and links only:
no test here changes what a form does to the case."""

from __future__ import annotations

import re

from tests.test_read_more import app, get, visible  # noqa: F401


def _solid(page: str) -> list[str]:
    """The solid (primary) buttons and button links of a page's main column, by their text."""
    main = page.split("<main", 1)[1]
    return re.findall(r"class='(?:button )?primary'[^>]*>([^<]+)<", main)


def test_without_a_name_the_case_page_has_one_solid_button_start_reviewing(app):  # noqa: F811
    """Nothing can be decided before the reviewer gives a name, so the name form's button is the
    page's one solid button; how the case stands is still said, with its count."""
    before, app.expert = app.expert, None
    try:
        page = get(app, "/")
    finally:
        app.expert = before
    assert _solid(page) == ["Start reviewing"]
    assert re.search(r"<p class=k-you>\d+ of \d+ claims need you</p>", page)
    assert "Your name goes with every decision you make" in visible(page)


def test_with_a_name_the_next_claim_is_the_one_solid_button(app):  # noqa: F811
    """The button opens the first claim under "Needs you" on Claims, so the two pages never name
    two different next claims; the page cites that claim's own words."""
    before, app.expert = app.expert, "Test Examiner"
    try:
        page, claims = get(app, "/"), get(app, "/claims")
    finally:
        app.expert = before
    assert "name='name' required maxlength='60' placeholder='Your name' aria-label" not in page
    assert _solid(page) == ["Review the next claim"]
    first = re.search(r"<li class='ncard[^']*' id='need-([^']+)'>", claims)[1]  # type: ignore[index]
    assert f"<a class='button primary' href='/claim?id={first}'>Review the next claim</a>" in page
    words = page.split("<div class='k-doc'>", 1)[1].split("</div>", 1)[0]
    assert words in claims


def test_the_case_pages_notices_are_one_stack_with_both_first_lines_in_view(app):  # noqa: F811
    """The demo's banner and the untested-format notice sit in one stack, a step apart, each
    first line in view, each whole text in its fold; the demo banner shows once."""
    from ui.theme import THEME_CSS

    page = get(app, "/")
    main = page.split("<main", 1)[1]
    assert main.split(">", 1)[1].startswith("<div class='banner'><details>")
    stack = main.split("<div class='pg-overview'>", 1)[0]
    assert stack.index("Demo case: synthetic data") < stack.index("untested export format")
    assert page.count("Demo case: synthetic data") == 1
    assert ".banner:has(+ .banner) { margin-bottom: var(--s1); }" in THEME_CSS
    # every other page keeps the demo banner at its top
    assert "Demo case: synthetic data" in get(app, "/claims").split("<main", 1)[1]


def test_a_refused_add_comes_back_to_the_refilled_form_not_the_case_page(app):  # noqa: F811
    """Before, a refused add (a claim id already used) landed on the Case page, and the refilled
    form was two clicks away. The form now names itself as the way back; an added claim still
    opens its own page (ui/app.py)."""
    from tests.test_read_more import HOST
    from ui.app import Request

    form = get(app, "/claim/new")
    assert '<input type="hidden" name="next" value="/claim/new">' in form
    before, app.expert = app.expert, "Test Examiner"
    try:
        para = re.search(r"name='paragraph' value='([^']+)'", form)[1]  # type: ignore[index]
        fields = {"token": app.token, "next": "/claim/new", "id": "C05", "paragraph": para}
        fields |= {"type": "event", "text": "A claim with a used id."}
        r = app.handle(Request("POST", "/claim/add", {}, dict(HOST), fields))
        assert r.status == 303 and r.header("location") == "/claim/new"
        again = get(app, "/claim/new")
        assert "A claim with a used id.</textarea>" in again and "C05" in again
        assert "A claim with a used id." not in get(app, "/claim/new")  # refilled once
    finally:
        app.expert = before


def test_an_add_refused_for_want_of_a_name_keeps_the_typed_claim(app):  # noqa: F811
    """Without a name an add is refused. The form asks for the name itself, and what was typed
    is still there after the name is saved (saving it reloads the page)."""
    from tests.test_read_more import HOST
    from ui.app import Request

    before, app.expert = app.expert, None
    try:
        form = get(app, "/claim/new")
        name = form.split('action="/expert"', 1)[1].split("</form>", 1)[0]
        assert '<input type="hidden" name="next" value="/claim/new">' in name
        para = re.search(r"name='paragraph' value='([^']+)'", form)[1]  # type: ignore[index]
        fields = {"token": app.token, "next": "/claim/new", "id": "C77", "paragraph": para}
        fields |= {"type": "event", "text": "Typed before the name."}
        r = app.handle(Request("POST", "/claim/add", {}, dict(HOST), fields))
        assert r.status == 303 and r.header("location") == "/claim/new"
        assert "Typed before the name.</textarea>" in get(app, "/claim/new")
        app.expert = "Test Examiner"  # the name form on the page was used
        kept = get(app, "/claim/new")
        assert "Typed before the name.</textarea>" in kept and 'action="/expert"' not in kept
        assert "Typed before the name." not in get(app, "/claim/new")
    finally:
        app.expert, app._claim_draft = before, None


def test_a_typed_claim_is_kept_through_a_running_job_and_never_shown_in_another_case(app):  # noqa: F811
    """A job that is running refuses the add before the claim is read; the typed claim is in
    the form all the same. It belongs to its case: another case's form never shows it."""
    from types import SimpleNamespace

    from tests.test_read_more import HOST
    from ui.app import NEEDS_NO_JOB, Request

    form = get(app, "/claim/new")
    para = re.search(r"name='paragraph' value='([^']+)'", form)[1]  # type: ignore[index]
    fields = {"token": app.token, "next": "/claim/new", "id": "C78", "paragraph": para}
    fields |= {"type": "event", "text": "Typed while a job ran."}
    kind = next(iter(NEEDS_NO_JOB["/claim/add"]))
    before, app.expert = app.expert, "Test Examiner"
    job, app.jobs.current = app.jobs.current, SimpleNamespace(running=True, kind=kind, db=None)
    try:
        r = app.handle(Request("POST", "/claim/add", {}, dict(HOST), fields))
        assert r.status == 303 and r.header("location") == "/claim/new"
        app.jobs.current = job
        assert "Typed while a job ran.</textarea>" in get(app, "/claim/new")
        # typed in one case, then another case is open: the form there starts empty
        r = app.handle(Request("POST", "/claim/add", {}, dict(HOST), fields | {"id": "C05"}))
        assert app._claim_draft is not None
        app._claim_draft["case"] = "another case"
        assert "Typed while a job ran." not in get(app, "/claim/new")
        assert app._claim_draft is None
    finally:
        app.expert, app.jobs.current, app._claim_draft = before, job, None


def test_add_a_claim_picks_no_paragraph_for_the_expert(app):  # noqa: F811
    """Before, the first entry was picked, which in the demo is the document's title line; a claim
    added without a look cited it. Now nothing is picked and the browser asks for one."""
    form = get(app, "/claim/new")
    picks = re.findall(r"<input type='radio' name='paragraph'[^>]*>", form)
    assert len(picks) > 10 and not any(" checked" in p for p in picks)
    assert all(" required" in p for p in picks)


def test_add_a_claim_keeps_its_button_near_the_fields():
    """The form's lines take its whole width, so the claim id and its type share one row, and the
    paragraph list's box is no taller than 0.4 of the window (shorter on a phone). Measured on the
    demo at 1440x780: Add claim's bottom edge at 739 px, in view (it was below the fold)."""
    from ui.css.claims import CSS

    assert ".pg-newclaim form.box p { margin: 0 0 var(--s4); max-width: none; }" in CSS
    assert ".pg-newclaim .para-list { max-height: min(22rem, 40vh);" in CSS
    phone = CSS.rsplit("@media (max-width: 600px) {", 1)[1]  # last, so it wins over the base
    assert ".pg-newclaim .para-list { max-height: 15rem; }" in phone


def test_the_request_letter_sits_beside_the_report_in_the_menu(app):  # noqa: F811
    """Both are what the review hands over, so they sit together in the first group, after the
    review; the tools to look closer follow. No page is added or removed."""
    from ui import pages

    first, closer = pages.TAB_GROUPS[0], pages.TAB_GROUPS[1]
    assert [h for h, _ in first] == ["/", "/claims", "/report", "/request-letter"]
    assert "/request-letter" not in [h for h, _ in closer]
    assert sum(len(g) for g in pages.TAB_GROUPS) == 13
    nav = get(app, "/").split("<nav class='tabs' aria-label='Case'>", 1)[1].split("</nav>", 1)[0]
    assert nav.index(">Report<") < nav.index(">Request letter<") < nav.index("class='sep'")


def test_an_unfinished_audit_is_said_under_the_folded_lines(app, monkeypatch):  # noqa: F811
    """The demo line and the format line stay together at the top; the notice that an audit has
    not finished comes after them, next to the page."""
    from ui import overview_page

    part = "<div class='banner'><strong>Labeling incomplete</strong> marker</div>"
    monkeypatch.setattr(overview_page, "partial_banner", lambda conn, run: part)
    monkeypatch.setattr(overview_page.S.Standing, "partial", True)
    page = get(app, "/")
    stack = page.split("<main", 1)[1].split("<div class='pg-overview'>", 1)[0]
    demo_at, formats_at = stack.index("Demo case"), stack.index("untested export format")
    assert demo_at < formats_at < stack.index("Labeling incomplete")


def test_while_verdicts_are_out_of_date_re_run_is_the_one_solid_button(app, monkeypatch):  # noqa: F811
    """The page says what was decided since, and its one solid button applies it."""
    from ui import standing

    monkeypatch.setattr(standing, "decided_since", lambda conn, run: ["2 evidence decisions"])
    monkeypatch.setattr(app, "expert", "Test Examiner")
    page = get(app, "/")
    assert _solid(page) == ["Re-run verdicts"] and page.count('action="/redecide"') == 1
    assert "You made 2 evidence decisions after the last update." in visible(page)
    assert "<p>Waiting: 2 evidence decisions</p>" in page


def test_without_a_name_re_run_verdicts_is_not_a_second_solid_button(app, monkeypatch):  # noqa: F811
    """Without a name the re-run is refused, so the name form's button is the one solid one."""
    from core.db import connect
    from ui import pages

    real = pages.pipeline.view_run
    # as if every expert decision in the demo came after the last verdict run
    monkeypatch.setattr(
        pages.pipeline,
        "view_run",
        lambda conn: {**real(conn), "started_at_utc": "2000-01-01T00:00:00Z"},
    )
    conn = connect(app.case.db)
    try:
        named = pages.run_banner(conn, pages.Page("t", "Dana Reyes"), "/")
        bare = pages.run_banner(conn, pages.Page("t", None), "/")
    finally:
        conn.close()
    assert "<button type='submit' class='primary'>Re-run verdicts</button>" in named
    assert "<button type='submit'>Re-run verdicts</button>" in bare
