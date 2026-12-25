"""Getting around the case with no script (2026-12-20, Arsh chose to keep the app script-free
through pilot): Find a claim is a plain GET form, each claim page links the claims before and
after it, an evidence page leads back to its card on the claim, and the menu says which page
is open."""

from __future__ import annotations

import html
import re

from core.db import connect
from tests.test_read_more import app, get, visible  # noqa: F401
from ui import pages


def _rows(page: str) -> list[str]:
    """The claim names the Claims list shows: each claim once, as a card under Needs you or a
    row under its verdict."""
    return re.findall(r"<span class='idtag'>([^<]+)<", page) + re.findall(
        r"<li(?: class=changed)?><div class='row'><span class='cid'><a [^>]*>([^<]+)<", page
    )


def test_find_a_claim_is_a_get_form_with_its_own_address(app):  # noqa: F811
    page = get(app, "/claims")
    form = page.split("<form method='get' action='/claims' role='search' class='find'>", 1)[1]
    form = form.split("</form>", 1)[0]
    assert "type='search' name='q' value=''" in form and "<span class='vh'>" in form
    # it sits in the page's header, with the page's other actions
    assert "<span class='head-acts'><form method='get' action='/claims' role='search'" in page
    assert "<script" not in page and "onsubmit" not in page and "token" not in form


def test_find_keeps_only_matching_claims_and_says_how_many(app):  # noqa: F811
    every = get(app, "/claims")
    assert len(_rows(every)) == len(set(_rows(every)))  # each claim is listed once
    total = len(set(_rows(every)))
    page = get(app, "/claims", q="c10")
    assert set(_rows(page)) == {"C10"}
    assert f"1 of {total} claims have" in visible(page)
    assert "<a href='/claims'>Show all claims</a>" in page
    assert "value='c10'" in page
    # the whole-case counts give way to the line saying how many matched
    assert "aria-label='Claims by verdict'" in every and "class='vbar'" in every
    assert "aria-label='Claims by verdict'" not in page and "class='vbar'" not in page
    # the headline still counts every claim, so it never reads as fewer waiting than there are
    head = re.search(r"<h1>([^<]+)</h1>", page).group(1)
    assert head == re.search(r"<h1>([^<]+)</h1>", every).group(1)


def test_a_find_never_leaves_a_match_in_a_shut_fold_or_counts_claims_it_hides(app):  # noqa: F811
    every = get(app, "/claims")
    # Supported is shut while claims wait on the expert
    shut = every.split("<section class='group' id='sup'><details class='grp'>", 1)[1]
    name = re.search(r"<span class='cid'><a [^>]*>([^<]+)<", shut).group(1)
    page = get(app, "/claims", q=name)
    assert name in _rows(page)
    assert "<section class='group' id='sup'><details class='grp' open>" in page
    assert name in visible(page)
    # Needs you counts the cards it shows; the headline keeps the whole case's count
    waiting = len(re.findall(r"<span class='idtag'>", every))
    assert f"<span class='count you'>{waiting}</span>" in every
    for words in (name, "the"):
        page = get(app, "/claims", q=words)
        cards = len(re.findall(r"<span class='idtag'>", page))
        assert cards <= waiting
        assert (f"<span class='count you'>{cards}</span>" in page) is bool(cards)


def test_find_with_no_match_says_so_and_escapes_the_words(app):  # noqa: F811
    page = get(app, "/claims", q="<b>zzqx</b>")
    assert _rows(page) == []
    assert "None of the" in page and "&lt;b&gt;zzqx&lt;/b&gt;" in page
    assert "<b>zzqx</b>" not in page


def test_find_words_are_cut_to_the_limit(app):  # noqa: F811
    page = get(app, "/claims", q="a" * 5000)
    assert "a" * (pages.FIND_MAX + 1) not in page


def _pager(page: str) -> str:
    """The claim page's top row: All claims, the claim before, this claim's place, the claim
    after, and the next claim that needs the expert."""
    nav = page.split("<nav class='crumbs' aria-label='Claims, one at a time'>", 1)[1]
    return nav.split("</nav>", 1)[0]


def test_a_claim_page_links_the_claims_before_and_after_it(app):  # noqa: F811
    # prev/next follow the order of the claims, the one "C10 of N" counts in
    conn = connect(app.case.db)
    try:
        ids = [st.claim.id for st in pages.claim_states(conn)]
    finally:
        conn.close()
    assert len(ids) > 2
    mid = ids[1]
    page = get(app, "/claim", id=mid)
    nav = _pager(page)
    assert f"<a rel='prev' class='arr' href='/claim?id={ids[0]}' aria-label='Previous" in nav
    assert f"<a rel='next' class='arr' href='/claim?id={ids[2]}' aria-label='Next claim, " in nav
    assert f"aria-current='page'>{mid} of {len(ids)}</span>" in nav
    # one pair on the page, in its top row: no second bar repeats them
    assert page.count("rel='prev'") == 1 and page.count("rel='next'") == 1
    first = _pager(get(app, "/claim", id=ids[0]))
    assert "rel='prev'" not in first and "rel='next'" in first
    last = _pager(get(app, "/claim", id=ids[-1]))
    assert "rel='next'" not in last and "rel='prev'" in last


def test_an_evidence_page_leads_back_to_its_card_on_the_claim(app):  # noqa: F811
    from urllib.parse import quote

    page = get(app, "/claim", id="C05")
    # C05's open items, in the viewer's order: the second is not the one the page opens on
    cards = re.findall(r"<article class='v-item' id='([^']+)' aria-label='Item (\d+) of", page)
    assert len(cards) > 1
    item, n = html.unescape(cards[1][0]), cards[1][1]
    assert f"id='pick-{n}' aria-label=" in page  # not picked until asked for
    ev = get(app, "/evidence", id=item)
    # `item` opens the item in the claim's viewer, and the fragment is the card's id,
    # percent-encoded (ids hold spaces, '#' and '!')
    href = f"/claim?id=C05&amp;item={quote(item, safe='')}#{quote(item, safe='')}"
    assert re.search(rf"<a [^>]*href='{re.escape(href)}'>.*?Back to C05</a>", ev)
    back = get(app, "/claim", id="C05", item=item)
    assert f"id='pick-{n}' checked aria-label=" in back
    assert back.count(" checked aria-label='Show item") == 1


def test_the_menu_marks_the_open_page_for_screen_readers(app):  # noqa: F811
    nav = get(app, "/claims").split("<nav class='tabs' aria-label='Case'>", 1)[1]
    nav = nav.split("</nav>", 1)[0]
    assert nav.count("aria-current=page") == 1
    assert "<a href='/claims' class=on aria-current=page>" in nav


def test_changing_a_decided_item_comes_back_with_that_item_open(app):  # noqa: F811
    from urllib.parse import unquote

    for cid in ("C16", "C05", "C01", "C02"):
        page = get(app, "/claim", id=cid)
        if "<section class='decided' id='decided'>" not in page:
            continue
        decided = page.split("<section class='decided' id='decided'>", 1)[1]
        decided = decided.split("</section>", 1)[0]
        nexts = [html.unescape(n) for n in re.findall(r'name="next" value="([^"]+)"', decided)]
        assert nexts, cid
        # every form on a decided row comes back to /claim with that very item opened
        for n in nexts:
            assert n.startswith(f"/claim?id={cid}&item="), n
            item = unquote(n.split("&item=", 1)[1].split("#", 1)[0])
            assert item and item in html.unescape(page)
        return
    raise AssertionError("no demo claim has a decided item")
