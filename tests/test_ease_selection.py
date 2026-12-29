"""Ease of use on Selection, Exhibits, Request letter and Identities (2026-12-09): the next
action in view, and a way to find one paragraph's quotes. The ways back are in
tests/test_ways_back.py."""

from __future__ import annotations

import html
import re
from urllib.parse import unquote

from core.db import connect_existing
from tests.test_read_more import app, get, visible  # noqa: F401


def _rows(page: str) -> dict[str, str]:
    """The list of paragraphs on Quoted messages: each row's anchor and its cells."""
    found = re.findall(r"<tr id='([^']+)'>(.*?)</tr>", page, re.S)
    return {html.unescape(name): cells for name, cells in found}


def _links(cells: str) -> list[dict[str, str]]:
    """Where the quotes of a row lead: each link's id and from."""
    found = re.findall(r"<a href='/selection/context\?id=([^&']+)&amp;from=([^']+)'>", cells)
    return [{"id": unquote(i), "from": unquote(f)} for i, f in found]


def test_selection_lists_every_paragraph_first_each_quote_a_way_to_its_messages(app):  # noqa: F811
    page = get(app, "/selection")
    rows = _rows(page)
    assert len(rows) == 6
    # the list comes first, right after the finding
    assert page.index("<tr id='sel-") < page.index("<div class='pl-end'>")
    for name, cells in rows.items():
        links = _links(cells)
        assert links and all(link["from"] == name for link in links)
        shown = get(app, "/selection/context", **links[0])
        number = re.search(r"<td class='no'>(\d+)</td>", cells)[1]
        assert f"<h1>Paragraph {number}</h1>" in shown  # and every link lands on its quotes
    # each paragraph gives the words it quotes and how many messages around them it leaves out;
    # its claims are named on its own page
    six = next(cells for cells in rows.values() if "need 2 more by friday" in cells)
    assert "the package will be at marcs" in six and "<td class='r'>2</td>" in six
    shown = get(app, "/selection/context", **_links(six)[0])
    assert "Claims about these messages: <a href='/claim?id=C05'>C05</a>, <a " in shown
    # what no quote was looked up for is one fold away, and so is the rest
    assert "<summary>5 quotes not looked up</summary>" in page


def test_a_message_not_quoted_says_so_beside_it_so_nothing_needs_a_key(app):  # noqa: F811
    six = next(c for c in _rows(get(app, "/selection")).values() if "need 2 more" in c)
    page = get(app, "/selection/context", **_links(six)[0])
    card = page.split("<section class='pl-card'", 1)[1].split("</section>", 1)[0]
    # what the paragraph quotes is marked in the message; what it leaves out says it in words
    assert re.findall(r"<mark>(.*?)</mark>", card) == [
        '<span class="q">need 2 more by friday</span>',
        '<span class="q">the package will be at marcs</span>',
    ]
    left = [row for row in card.split("<tr")[1:] if "<b>Not quoted</b>" in row]
    assert len(left) == 2 and "friday hard. saturday" in left[0] and ">fine<" in left[1]
    # no bubble, and no key to say what a colour or a side means
    body = page.split("<div class='pl ", 1)[1]
    assert "class='bub" not in body and "Key:" not in body


def test_a_quoted_paragraph_wraps_as_one_paragraph_not_at_the_pdf_line_ends(app):  # noqa: F811
    six = next(c for c in _rows(get(app, "/selection")).values() if "need 2 more" in c)
    page = get(app, "/selection/context", **_links(six)[0])
    said = html.unescape(re.search(r"<blockquote class='pl-doc'>(.*?)</blockquote>", page, re.S)[1])
    assert "The package in the message" in said and "\n" not in said


def test_the_exhibit_list_asks_for_no_new_search_while_every_exhibit_is_current(app):  # noqa: F811
    page = get(app, "/exhibits")
    row = page.split("<li class='exb-row'>", 1)[1].split("</li>", 1)[0]
    assert "2 of 2 messages found" in row
    assert "last searched" not in row and "/exhibit/rematch" not in page


def test_a_stale_exhibit_says_why_in_place_of_its_count(app):  # noqa: F811
    conn = connect_existing(app.case.db)
    now = conn.execute("SELECT DISTINCT matcher_version FROM exhibit_excerpts").fetchone()
    with conn:
        conn.execute("UPDATE exhibit_excerpts SET matcher_version = '1.0.0'")
    try:
        page = get(app, "/exhibits")
    finally:
        with conn:
            conn.execute("UPDATE exhibit_excerpts SET matcher_version = ?", now)
        conn.close()
    row = page.split("<li class='exb-row'>", 1)[1].split("</li>", 1)[0]
    assert "It was last searched by an older version of Mabillon" in row
    assert "2 of 2" not in row and 'action="/exhibit/rematch"' in page


def test_identities_with_no_link_says_what_to_do_in_one_line(app, monkeypatch):  # noqa: F811
    monkeypatch.setattr(app, "expert", "Test Examiner")
    page = get(app, "/identities")
    line = page.split("<div class='k-state'>", 1)[1].split("</div>", 1)[0]
    assert "1 name to place" in line and "0 " not in line  # never a count that says 0
    # the name the claims use is the question open under that line, with its answers
    assert page.index("k-state") < page.index('Who is <span class="q">ALEXANDER SOKOLOV</span>?')
    assert "A person not listed here yet" in page and ">Save my answer</button>" in page
    # when code proposes an account is said once, in the fold, not beside the question too
    once = "It proposes an account only where the records themselves put a form of the person's"
    assert page.count(once) == 1 and once not in visible(page)
    # the way to tie an account by hand is on the page, under the people
    assert page.index("id='people'") < page.index("id='others'") < page.index("name='account'")
    assert ">Show the records</button>" in visible(page)


def test_the_also_called_field_does_not_look_already_filled_in(app, monkeypatch):  # noqa: F811
    monkeypatch.setattr(app, "expert", "Test Examiner")
    page = get(app, "/identities")
    # an empty field whose grey sample read like names already saved for this person
    assert "placeholder='SUBJECT-1, HAL'" not in page
    assert "placeholder='For example SUBJECT-1, HAL' value=''" in page


def test_identities_says_no_link_was_proposed_when_every_name_has_a_person(app, monkeypatch):  # noqa: F811
    """With every claim name already a person, the page does not ask for names to be added
    (adding one again is refused)."""
    from ui import identity_pages

    monkeypatch.setattr(app, "expert", "Test Examiner")

    def state() -> str:
        page = get(app, "/identities")
        return page.split("<div class='k-state'>", 1)[1].split("</header>", 1)[0]

    links = identity_pages.L
    monkeypatch.setattr(links, "unplaced_names", lambda conn, persons: [])
    line = state()
    # what is true of the accounts now, not "code found none": the page checks as it is drawn
    assert "Nothing to decide here" in line and "to place" not in line
    assert "No account beyond each phone's own carries the name of a person here." in line
    page = get(app, "/identities")
    assert "Who is <span" not in page and "Look for accounts again" in page
    # a name two people share cannot be added either (nothing asks for it, the form refuses it)
    shared = links.UnplacedName("PETROV", ("C01",), 2)
    monkeypatch.setattr(links, "unplaced_names", lambda conn, persons: [shared])
    assert "Nothing to decide here" in state() and "to place" not in state()
    page = get(app, "/identities")
    assert "The audit cannot tell which one this claim means" in page and "Who is" not in page
    # one name with no person at all brings the question back, and only that name is counted
    new = links.UnplacedName("JONES", ("C01",), 0)
    monkeypatch.setattr(links, "unplaced_names", lambda conn, persons: [shared, new])
    assert "1 name to place" in state()
    assert 'Who is <span class="q">JONES</span>?' in get(app, "/identities")
    monkeypatch.setattr(links, "unplaced_names", lambda conn, persons: [new])
    assert "1 name to place" in state()


def test_long_lists_of_claims_and_long_claim_ids_wrap_at_phone_width():
    from ui.css import run as run_css
    from ui.css import selection as selection_css

    jump = selection_css.CSS.split("summary, td.f, td.w) {", 1)[1].split("}")[0]
    assert "nowrap" not in jump and "overflow-wrap: anywhere" in jump
    # a row's other words too: a link the phone holds where the document quotes other words, and
    # the name of a conversation. Only a number and a paragraph's name stay on one line
    row = selection_css.CSS.split(".pl-list td:not(.no, .r) {", 1)[1].split("}")[0]
    assert "overflow-wrap: anywhere" in row and "min-width: 9ch" in row
    narrow = run_css.CSS.split("@media (max-width: 960px)", 1)[1]  # half a screen, and a phone
    cell = narrow.split(".pg-run .rn-table tbody :is(td, th) {", 1)[1].split("}")[0]
    assert "min-width: 0" in cell and "overflow-wrap: anywhere" in cell
    assert "white-space: normal" in cell  # the theme keeps a heading cell on one line
