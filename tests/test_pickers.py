# ruff: noqa: F811  (the screen fixtures, imported from test_review_screen)
"""The app's pickers, on synthetic case01: a short pick is one segmented bar of radios, and a long
pick is a dropdown drawn like the app's fields (ui/pages.py _choice_bar and _select).

The override bar starts with nothing picked, so an override is never sent as Supported because a
dropdown happened to open on it."""

from __future__ import annotations

import re

from core.contracts import ClaimType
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


def test_the_kind_of_a_new_claim_starts_unpicked_with_all_eight_in_view(db, conn):
    """A claim's kind sets what the audit checks and cannot be changed later, so none is sent
    because a picker happened to open on it. It was a dropdown that opened on the first kind."""
    app = App(db, port=PORT)
    para = conn.execute("SELECT paragraph_id FROM claims WHERE id = 'C05'").fetchone()[0]
    page = get(app, "/claim/new", paragraph=para).text.split("<main", 1)[1]
    kinds = re.search(r"<fieldset class='nc-kinds'>.*?</fieldset>", page, re.S)[0]
    radios = re.findall(r"<input type='radio' name='type'[^>]*>", page)
    assert radios == re.findall(r"<input[^>]*>", kinds)  # the one place to choose it
    values = [re.search(r"value='(\w+)'", r).group(1) for r in radios]
    assert sorted(values) == sorted(ClaimType) and len(values) == 8
    assert not any("checked" in r for r in radios)
    assert all("required" in r for r in radios)
    assert "<details" not in kinds and "<select" not in page


def test_every_dropdown_sits_in_the_drawn_wrapper(db, conn):
    app = App(db, port=PORT)
    pages = [get(app, path).text for path in ("/identities", "/case", "/exhibits")]
    selects = [s for p in pages for s in re.findall(r"(.{0,40})<select ", p)]
    assert selects  # the pages still have dropdowns
    assert all(s.endswith("<span class='select'>") for s in selects), selects
