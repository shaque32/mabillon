"""The top bar every page shares (ui/pages.py Page.wrap and _nav, drawn by ui/theme.py): the
pages used most sit on the bar, every page of the case is under More, and it all works with no
script, from the keyboard, on a wide window and a narrow one."""

from __future__ import annotations

import re

from tests.test_read_more import app, get  # noqa: F401
from ui import pages
from ui.theme import THEME_CSS

TABS = [tab for group in pages.TAB_GROUPS for tab in group]


def _bar(page: str) -> str:
    return page.split("<header class='top'>", 1)[1].split("</header>", 1)[0]


def _nav(page: str) -> tuple[str, str]:
    """The links on the bar itself, and the menu under More."""
    nav = _bar(page).split("<nav class='tabs' aria-label='Case'>", 1)[1].split("</nav>", 1)[0]
    bar, menu = nav.split("<details class='navmore'>", 1)
    return bar, menu.split("<div class='navmenu'>", 1)[1].split("</div>", 1)[0]


def test_every_page_of_the_case_is_under_more_and_the_bar_holds_the_three_used_most(app):  # noqa: F811
    bar, menu = _nav(get(app, "/"))
    assert re.findall(r"<a href='([^']*)'[^>]*>([^<]*)</a>", bar) == [
        ("/claims", "Claims"),
        ("/report", "Report"),
        ("/setup", "Set up and run"),
    ]
    # the menu is every page in its groups, so a narrow window, which hides the bar's links,
    # loses none; the bar's own are marked, for the wide window to leave them out of the menu
    assert re.findall(r"<a href='([^']*)'[^>]*>([^<]*)</a>", menu) == TABS
    marked = re.findall(r"<a href='([^']*)' class=(?:pri|'pri on')>", menu)
    assert tuple(marked) == pages.PRIMARY_TABS
    assert menu.count("<span class='sep' aria-hidden='true'></span>") == len(pages.TAB_GROUPS) - 1


def test_more_is_a_details_element_so_it_opens_with_no_script_and_from_the_keyboard(app):  # noqa: F811
    page = get(app, "/timeline")
    top = _bar(page)
    assert "<details class='navmore'><summary" in top
    assert "popover" not in page and "<script" not in page
    assert " open>" not in top and " open " not in top  # shut until asked for
    # nothing in the bar is taken out of the tab order
    assert "tabindex" not in top
    # shut, the menu takes no room; open, it hangs under the button and a click outside shuts it
    assert '.navmore[open] > summary::after { content: ""; position: fixed; inset: 0;' in THEME_CSS
    # the one focus ring is every control's; nothing in the bar takes it away
    assert ":focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }" in THEME_CSS
    chrome = THEME_CSS.split("header.top", 1)[1].split(".banner {", 1)[0]
    assert "outline" not in chrome


def test_the_bar_names_the_open_page_wherever_it_sits(app):  # noqa: F811
    # one of the bar's own pages: lit on the bar; More names it only on a narrow window (here)
    bar, menu = _nav(get(app, "/claims"))
    assert "<a href='/claims' class=on aria-current=page>Claims</a>" in bar
    assert "<a href='/claims' class='pri on'>Claims</a>" in menu
    more = get(app, "/claims").split("<details class='navmore'>", 1)[1].split("</summary>", 1)[0]
    assert more.startswith(
        "<summary class=here><span class='lbl'>More</span><span class='cur'>Claims</span>"
    )
    # a page under More: nothing on the bar is lit, and More's button names the page
    page = get(app, "/timeline")
    bar, menu = _nav(page)
    assert (
        "class=on" not in bar
        and "<a href='/timeline' class=on aria-current=page>Timeline</a>" in menu
    )
    more = page.split("<details class='navmore'>", 1)[1].split("</summary>", 1)[0]
    assert more.startswith(
        "<summary class=on><span class='lbl'>More</span><span class='cur'>Timeline</span>"
    )
    # a page reached from one of them is lit under it
    assert (
        "<a href='/setup' class=on aria-current=page>Set up and run</a>"
        in _nav(get(app, "/run"))[0]
    )


def test_the_bars_right_end_keeps_the_model_the_reviewer_account_and_help(app):  # noqa: F811
    before, app.expert = app.expert, None
    try:
        top = _bar(get(app, "/claims"))
    finally:
        app.expert = before
    right = top.split("<div class='right'>", 1)[1]
    assert "Enter your name" in right
    assert right.index("class='pill'") < right.index("class='who") < right.index("href='/help'")
    assert right.rstrip().endswith("<a href='/help' class='help'>Help</a></div></div>")
    # Help is lit on its own page
    assert "<a href='/help' class='help on'>Help</a>" in _bar(get(app, "/help"))


def test_a_narrow_window_folds_the_bars_links_into_more(app):  # noqa: F811
    """Under 1100px the bar's links go and the menu shows every page, so nothing runs off a
    phone's edge and no page is out of reach."""
    narrow = THEME_CSS.split("@media (max-width: 1100px) {", 1)[1].split("\n}\n", 1)[0]
    assert "nav.tabs:has(> details.navmore) > a { display: none; }" in narrow
    assert ".navmenu a.pri { display: block; }" in narrow
    wide = THEME_CSS.split("@media (max-width: 1100px) {", 1)[0]
    assert ".navmenu a.pri { display: none; }" in wide
