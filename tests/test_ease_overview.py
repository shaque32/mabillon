"""The ease-of-use pass on the Case page, Claims, Add a claim and the frame every page shares
(2026-12-09): one obvious next step, nothing to hunt for. Layout, order, labels and links only:
no test here changes what a form does to the case."""

from __future__ import annotations

import re
from urllib.parse import quote, unquote

from core.db import connect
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


def _add(app, para: str, **fields: str):  # noqa: ANN001, ANN202, F811
    """Send the form of Add a claim from the page of one paragraph, as its button does."""
    from tests.test_read_more import HOST
    from ui.app import Request
    from ui.pages import link

    here = link("/claim/new", paragraph=para)
    form = {"token": app.token, "next": here, "paragraph": para, "type": "event", **fields}
    return app.handle(Request("POST", "/claim/add", {}, dict(HOST), form))


def _first_paragraph(app) -> str:  # noqa: ANN001, F811
    """The first paragraph Add a claim offers, by the address of its own link."""
    row = re.search(r"<a class='add' href='/claim/new\?paragraph=([^'&]+)'", get(app, "/claim/new"))
    return unquote(row[1])  # type: ignore[index]


def test_a_refused_add_comes_back_to_the_filled_in_form_not_the_case_page(app):  # noqa: F811
    """Before, a refused add (a claim number already used) landed on the Case page, and the
    refilled form was two clicks away. The form names the page it stands on as the way back
    (ui/app.py). What was typed waits there for a reload or a way back, and goes once the examiner
    has moved on."""
    before, app.expert = app.expert, "Test Examiner"
    try:
        para = _first_paragraph(app)
        here = f"/claim/new?paragraph={quote(para, safe='')}"
        form = get(app, "/claim/new", paragraph=para)
        assert f'<input type="hidden" name="next" value="{here}">' in form
        r = _add(app, para, id="C05", text="A claim with a used id.")
        assert r.status == 303 and r.header("location") == here
        again = get(app, "/claim/new", paragraph=para)
        assert "A claim with a used id.</textarea>" in again and "C05" in again
        assert "A claim with a used id.</textarea>" in get(app, "/claim/new", paragraph=para)
        assert "A claim with a used id." not in get(app, "/claim/new")
        assert "A claim with a used id." not in get(app, "/claim/new", paragraph=para)
    finally:
        app.expert, app._claim_draft = before, None


def test_an_add_refused_for_want_of_a_name_keeps_the_typed_claim(app):  # noqa: F811
    """Without a name an add is refused. The form asks for the name itself, and what was typed
    is still there, also once the name was given on another page."""
    before, app.expert = app.expert, None
    try:
        para = _first_paragraph(app)
        page = get(app, "/claim/new", paragraph=para)
        form = page.split('action="/claim/add"', 1)[1].split("</form>", 1)[0]
        assert re.search(r"<input type='text' id='your-name' name='name' required", form)
        r = _add(app, para, id="C77", text="Typed before the name.")
        assert r.status == 303 and r.header("location").endswith(quote(para, safe=""))
        assert "Typed before the name.</textarea>" in get(app, "/claim/new", paragraph=para)
        assert "Typed before the name." in get(app, "/claim/new")  # and the list says it waits
        app.expert = "Test Examiner"  # given on another page
        kept = get(app, "/claim/new", paragraph=para)
        assert "Typed before the name.</textarea>" in kept and "name='name'" not in kept
        assert "Typed before the name." not in get(app, "/claim/new")
    finally:
        app.expert, app._claim_draft = before, None


def test_a_typed_claim_is_kept_through_a_running_job_and_never_shown_in_another_case(app):  # noqa: F811
    """A job that is running refuses the add before the claim is read; the typed claim is in
    the form all the same. It belongs to its case: another case's form never shows it."""
    from types import SimpleNamespace

    from ui.app import NEEDS_NO_JOB

    para = _first_paragraph(app)
    kind = next(iter(NEEDS_NO_JOB["/claim/add"]))
    before, app.expert = app.expert, "Test Examiner"
    job, app.jobs.current = app.jobs.current, SimpleNamespace(running=True, kind=kind, db=None)
    try:
        r = _add(app, para, id="C78", text="Typed while a job ran.")
        assert r.status == 303 and r.header("location").endswith(quote(para, safe=""))
        app.jobs.current = job
        assert "Typed while a job ran.</textarea>" in get(app, "/claim/new", paragraph=para)
        # typed in one case, then another case is open: the form there starts empty
        _add(app, para, id="C05", text="Typed while a job ran.")
        assert app._claim_draft is not None
        app._claim_draft["case"] = "another case"
        assert "Typed while a job ran." not in get(app, "/claim/new", paragraph=para)
        assert app._claim_draft is None
    finally:
        app.expert, app.jobs.current, app._claim_draft = before, job, None


def test_add_a_claim_picks_no_paragraph_for_the_expert(app):  # noqa: F811
    """Once, the first entry was picked, which in the demo is the document's title line; a claim
    added without a look cited it. Now a claim is written only on the page of the paragraph the
    examiner opened, with its words beside the form. The list holds no form, and an add that names
    no paragraph is refused."""
    listed = get(app, "/claim/new")
    assert listed.count("<a class='add' href='/claim/new?paragraph=") > 10
    assert 'action="/claim/add"' not in listed
    para = _first_paragraph(app)
    page = get(app, "/claim/new", paragraph=para)
    assert page.count("name='paragraph'") == 1
    assert f"<input type='hidden' name='paragraph' value='{para}'>" in page
    assert "<div class='k-doc'>" in page.split('action="/claim/add"', 1)[0]
    before, app.expert = app.expert, "Test Examiner"
    try:
        conn = connect(app.case.db)
        count = conn.execute("SELECT COUNT(*) FROM claims").fetchone()
        r = _add(app, "", id="C79", text='PETROV wrote "ok".')
        assert r.status == 303
        assert "choose the paragraph the claim comes from" in visible(get(app, "/claim/new"))
        assert conn.execute("SELECT COUNT(*) FROM claims").fetchone() == count
    finally:
        app.expert, app._claim_draft = before, None


def test_add_a_claim_keeps_its_button_near_the_fields(app, monkeypatch):  # noqa: F811
    """The list of paragraphs is a page of its own, so between the claim's words and the button
    stand the eight kinds and nothing else, and the form starts beside the paragraph however long
    that is. Measured at 1440x780: the button's bottom edge at 744 px, in view, and at 804 px
    under the demo's notice, which is as far down as the accepted picture has it."""
    from ui.css.newclaim import CSS

    monkeypatch.setattr(app, "expert", "Test Examiner")
    page = get(app, "/claim/new", paragraph=_first_paragraph(app))
    form = page.split('action="/claim/add"', 1)[1].split("</form>", 1)[0]
    fields = form.split("</textarea>", 1)[1].split("<button type='submit' class='primary'>", 1)[0]
    assert fields.count("<label>") == fields.count("type='radio'") == 8
    assert not re.search(r"<(?:ol|ul|table|textarea|select)\b|type='text'", fields)
    assert ".pg-newclaim .nc-form { grid-column: 2; grid-row: 1 / span 2; }" in CSS
    assert "overflow-y" not in CSS and "max-height" not in CSS  # no box to scroll inside a form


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
    assert "2 evidence decisions were made after the last update." in visible(page)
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
