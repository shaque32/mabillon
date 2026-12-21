# ruff: noqa: F811  (the screen fixtures, imported from test_review_screen)
"""The app's pickers, on synthetic case01: a short pick is one segmented bar of radios, and a long
pick is a dropdown drawn like the app's fields (ui/pages.py _choice_bar and _select).

The override bar starts with nothing picked, so an override is never sent as Supported because a
dropdown happened to open on it."""

from __future__ import annotations

import re

from tests.test_review_screen import (  # noqa: F401 (fixtures)
    PORT,
    audited_case,
    conn,
    db,
    get,
    key_items,
)
from ui.app import App


def _bar(page: str, name: str) -> list[str]:
    """The radios of the first choice bar whose radios carry this name."""
    for bar in re.findall(r"<fieldset class='choice'>.*?</fieldset>", page, re.S):
        radios = re.findall(rf"<input type='radio' name='{name}'[^>]*>", bar)
        if radios:
            return radios
    raise AssertionError(f"no choice bar for {name}")


def test_override_bar_starts_unpicked_and_flag_bars_start_on_not_sure(db, conn):
    app = App(db, port=PORT)
    assert key_items(conn, "C05")
    page = get(app, "/claim", id="C05").text
    verdict = _bar(page, "verdict")
    assert [re.search(r"value='(\w+)'", r).group(1) for r in verdict] == [
        "supported",
        "contradicted",
        "unproven",
    ]
    assert not any("checked" in r for r in verdict)
    assert all("required" in r for r in verdict)
    flag = _bar(page, "should_be")
    assert "value='not_sure' checked" in flag[0]
    assert sum("checked" in r for r in flag) == 1


def test_every_dropdown_sits_in_the_drawn_wrapper(db, conn):
    app = App(db, port=PORT)
    pages = [get(app, path).text for path in ("/claim/new", "/identities", "/case", "/exhibits")]
    selects = [s for p in pages for s in re.findall(r"(.{0,40})<select ", p)]
    assert selects  # the pages still have dropdowns
    assert all(s.endswith("<span class='select'>") for s in selects), selects
