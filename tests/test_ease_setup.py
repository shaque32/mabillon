"""Ease of use on the first-run flow and Set up and run (2026-12-09): each test pins one small
change that saves the examiner a hunt, a scroll or a wrong turn. Nothing here changes what a
form does to the case."""

from __future__ import annotations

import re

from tests.test_read_more import HOST, app, get, visible  # noqa: F401
from ui.app import App, Request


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
