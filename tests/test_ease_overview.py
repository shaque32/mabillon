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
    page's one solid button; the claims link stays, drawn plain, with its count."""
    before, app.expert = app.expert, None
    try:
        page = get(app, "/")
    finally:
        app.expert = before
    assert _solid(page) == ["Start reviewing"]
    status = page.split("<div class='casestatus'>", 1)[1].split("</div>", 1)[0]
    assert re.search(r"<a class='button' href='/claims'>\d+ claims need you</a>", status)
    assert "goes with every decision you make" in visible(page)


def test_with_a_name_the_claims_waiting_are_the_one_solid_button(app):  # noqa: F811
    before, app.expert = app.expert, "Test Examiner"
    try:
        page = get(app, "/")
    finally:
        app.expert = before
    assert "name='name' required maxlength='60' placeholder='Your name' aria-label" not in page
    assert len(_solid(page)) == 1 and _solid(page)[0].endswith("need you")
