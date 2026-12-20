"""Getting around the case with no script (2026-12-20, Arsh chose to keep the app script-free
through pilot): Find a claim is a plain GET form, each claim page links the claims before and
after it, an evidence page leads back to its card on the claim, and the menu says which page
is open."""

from __future__ import annotations

import html
import re

from tests.test_read_more import app, get, visible  # noqa: F401
from ui import pages


def _rows(page: str) -> list[str]:
    """The claim names listed in the claims overview's groups (not the Next up card)."""
    return re.findall(
        r"<li(?: class=changed)?><div class='row'><span class='cid'><a [^>]*>([^<]+)<", page
    )


def test_find_a_claim_is_a_get_form_with_its_own_address(app):  # noqa: F811
    page = get(app, "/claims")
    form = page.split("<form method='get' action='/claims' role='search' class='find'>", 1)[1]
    form = form.split("</form>", 1)[0]
    assert "type='search' name='q' value=''" in form and "<span class='vh'>" in form
    assert "<script" not in page and "onsubmit" not in page and "token" not in form


def test_find_keeps_only_matching_claims_and_says_how_many(app):  # noqa: F811
    every = get(app, "/claims")
    total = len(set(_rows(every)))
    page = get(app, "/claims", q="c10")
    assert set(_rows(page)) == {"C10"}
    assert f"1 of {total} claims have" in visible(page)
    assert "<a href='/claims'>Show all claims</a>" in page
    assert "value='c10'" in page
    # the whole-case counts give way to the line saying how many matched
    assert (
        "aria-label='Claims by finding'" in every and "aria-label='Claims by finding'" not in page
    )
    # the headline still counts every claim, so it never reads as fewer waiting than there are
    head = re.search(r"<h1>([^<]+)</h1>", page).group(1)
    assert head == re.search(r"<h1>([^<]+)</h1>", every).group(1)


def test_find_with_no_match_says_so_and_escapes_the_words(app):  # noqa: F811
    page = get(app, "/claims", q="<b>zzqx</b>")
    assert _rows(page) == []
    assert "None of the" in page and "&lt;b&gt;zzqx&lt;/b&gt;" in page
    assert "<b>zzqx</b>" not in page


def test_find_words_are_cut_to_the_limit(app):  # noqa: F811
    page = get(app, "/claims", q="a" * 5000)
    assert "a" * (pages.FIND_MAX + 1) not in page


def test_a_claim_page_links_the_claims_before_and_after_it(app):  # noqa: F811
    # the side ledger lists every claim in the order prev/next follow
    ids = re.findall(r"<li id='lg-([^']+)'", get(app, "/claim", id="C10"))
    assert len(ids) > 2
    mid = ids[1]
    page = get(app, "/claim", id=mid)
    nav = page.split("<nav class='prevnext' aria-label='Claims in order'>", 1)[1]
    nav = nav.split("</nav>", 1)[0]
    assert f"rel='prev' class='prev' href='/claim?id={ids[0]}#lg-{ids[0]}'" in nav
    assert f"rel='next' class='next' href='/claim?id={ids[2]}#lg-{ids[2]}'" in nav
    first = get(app, "/claim", id=ids[0]).split("<nav class='prevnext'", 1)[1]
    assert "rel='prev'" not in first.split("</nav>", 1)[0]
    last = get(app, "/claim", id=ids[-1]).split("<nav class='prevnext'", 1)[1]
    assert "rel='next'" not in last.split("</nav>", 1)[0]


def test_an_evidence_page_leads_back_to_its_card_on_the_claim(app):  # noqa: F811
    from urllib.parse import quote

    page = get(app, "/claim", id="C05")
    item = html.unescape(re.search(r"<div class='item' id='([^']+)'>", page).group(1))
    ev = get(app, "/evidence", id=item)
    # the fragment is the card's id, percent-encoded (ids hold spaces, '#' and '!')
    href = f"/claim?id=C05#{quote(item, safe='')}"
    assert f"<p class='ev-of'>Claim <a href='{href}'>C05</a>" in ev


def test_the_menu_marks_the_open_page_for_screen_readers(app):  # noqa: F811
    nav = get(app, "/claims").split("<nav class='tabs' aria-label='Case'>", 1)[1]
    nav = nav.split("</nav>", 1)[0]
    assert nav.count("aria-current=page") == 1
    assert "<a href='/claims' class=on aria-current=page>" in nav
