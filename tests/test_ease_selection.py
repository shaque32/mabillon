"""Ease of use on Selection, Exhibits, Request letter and Identities (2026-12-09): the next
action in view, a way to find one card on a long page and a way back from every page."""

from __future__ import annotations

import re

from tests.test_read_more import app, get, visible  # noqa: F401


def test_selection_lists_every_card_at_the_top_each_a_jump_to_its_anchor(app):  # noqa: F811
    page = get(app, "/selection")
    nav = page.split("<nav class='sel-jump'", 1)[1].split("</nav>", 1)[0]
    # the list comes before the first card, after the opening
    assert page.index("<nav class='sel-jump'") < page.index("<section class='sel-unit'")
    targets = re.findall(r"<a href='#([^']+)'>", nav)
    cards = re.findall(r"<section class='sel-unit' id='([^']+)'", page)
    assert cards and set(cards) <= set(targets)  # every card, each one click away
    for t in targets:
        assert f"id='{t}'" in page  # and every jump lands somewhere
    # each paragraph names the words it quotes, its claims and what it left out
    row = next(li for li in nav.split("<li>") if "¶6" in li)
    assert "need 2 more by friday" in row and "C05, C06" in row and "2 not quoted" in row
    assert "Paragraphs with no quote placed" in nav and "#paired-audit" in nav


def test_every_selection_card_ends_with_a_way_back_to_the_list(app):  # noqa: F811
    page = get(app, "/selection")
    opens = page.count(">Open in the conversation</a>")
    assert opens and page.count("<a class='sel-up' href='#sel-jump'>Back to the list</a>") == opens
    # the link to the conversation is unchanged, the way back sits beside it
    assert "<p class='sel-go'><a href='/selection/context?id=" in page


def test_a_one_line_key_says_what_each_kind_of_message_bubble_means(app):  # noqa: F811
    page = get(app, "/selection")
    key = page.split("<p class='sel-legend'>", 1)[1].split("</p>", 1)[0]
    # drawn with the same classes the messages use, so it looks like what it explains
    for cls in ("bub pick", "bub left", "bub dim", "bub out"):
        assert f"<span class='{cls}'>" in key
    assert page.index("sel-legend") < page.index("<section class='sel-unit'")
    assert (
        page.count("<p class='sel-legend'>") == 1
    )  # once, above the first card, not on every card
    assert "sent from this phone" in visible(key)


def test_a_quoted_paragraph_wraps_as_one_paragraph_not_at_the_pdf_line_ends(app):  # noqa: F811
    page = get(app, "/selection")
    assert ".sel-unit > blockquote .q { white-space: normal; }" in page
    # the words themselves are unchanged: the line end is still in the cited text
    assert "The package in\nthe message" in page
