"""Ease of use on Selection, Exhibits, Request letter and Identities (2026-12-09): the next
action in view, a way to find one card on a long page and a way back from every page."""

from __future__ import annotations

import html
import re
from urllib.parse import unquote

from tests.test_read_more import app, get, visible  # noqa: F401
from ui.icons import icon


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
    # the key holds for all three kinds of card: a tagged message is highlighted too
    assert "quoted by the paragraph, in the exhibit or tagged" in visible(key)


def test_the_list_and_the_way_back_name_only_units_that_have_a_card():
    from types import SimpleNamespace

    from core.selection.audit import Mark, Unit
    from ui import selection_pages

    def marks(*units: Unit, placed: bool = True) -> list[Mark]:
        return [Mark(u, None, placed) for u in units]

    placed = Unit("document", "para:x:1:6", "¶6", passages=(object(),))  # type: ignore[arg-type]
    unplaced = Unit("document", "para:x:1:7", "¶7", lookups=(object(),))  # type: ignore[arg-type]
    looked_up = Unit("exhibit", "ex:1", "Exhibit 4", lookups=(object(),))  # type: ignore[arg-type]
    tags = Unit("tags", "tags", "Examiner tags")
    assert [selection_pages.has_card(u) for u in (placed, unplaced, looked_up, tags)] == [
        True,
        False,
        True,
        False,
    ]
    # a message only a card-less unit picks goes back to the page, not to a missing anchor
    assert selection_pages._back(marks(unplaced, tags), "") == (
        f"<a href='/selection'>{icon('back')}Back to the selection audit</a>"
    )
    back = selection_pages._back(marks(unplaced, placed), "")
    assert "#" + selection_pages.anchor(placed.id) in back
    # the card that placed its quote on the message comes before a paragraph that only may
    # quote it (its words are in the message, the quote was not placed there)
    exhibit = Unit("exhibit", "ex:2", "Exhibit 9", passages=(object(),))  # type: ignore[arg-type]
    mixed = marks(placed, placed=False) + marks(exhibit)
    assert "#" + selection_pages.anchor(exhibit.id) in selection_pages._back(mixed, "")
    # the card it was opened from still wins, and a may-quote card is better than none
    opened = selection_pages._back(mixed, selection_pages.anchor(placed.id))
    assert "#" + selection_pages.anchor(placed.id) in opened
    only_maybe = selection_pages._back(marks(placed, placed=False), "")
    assert "#" + selection_pages.anchor(placed.id) in only_maybe
    # the list names a claim as its card does, and keeps the page's order
    audit = SimpleNamespace(
        units=[placed, unplaced, looked_up],
        of=lambda kind: [u for u in (placed, unplaced, looked_up) if u.kind == kind],
        same=None,
    )
    states = [
        SimpleNamespace(
            claim=SimpleNamespace(paragraph_id="para:x:1:6", id="claim:para:x:1:6:2"), name="¶6.2"
        )
    ]
    import pytest

    mp = pytest.MonkeyPatch()
    mp.setattr(
        selection_pages,
        "totals",
        # the paragraph's exchange was compared; the looked-up exhibit has none to compare
        lambda units, same: SimpleNamespace(left_out=0, exchanges=len(units[0].passages)),
    )
    try:
        jump = selection_pages._jump(audit, states, True, False)  # type: ignore[arg-type]
    finally:
        mp.undo()
    assert "¶6.2" in jump and "claim:para" not in jump
    assert jump.index("¶6") < jump.index("#sel-unplaced") < jump.index("Exhibit 4")
    # a count only where an exchange was compared, as on the card's own heading: "0 not in
    # the exhibit" beside an exhibit whose quotes were not found would read as nothing left out
    rows = jump.split("<li>")
    assert "0 not quoted" in next(r for r in rows if "¶6" in r)
    looked = next(r for r in rows if "Exhibit 4" in r)
    assert "not in the exhibit" not in looked and "class='muted'" not in looked


def test_the_list_names_a_paragraph_with_its_document_when_the_case_has_two():
    from types import SimpleNamespace

    from core.selection.audit import Unit
    from ui import selection_pages

    one = Unit("document", "para:a:1:6", "¶6", title="Affidavit <A>", passages=())
    row = selection_pages._jump_row(one, SimpleNamespace(same=None), [])  # type: ignore[arg-type]
    assert "<strong>¶6 of " in row and "Affidavit &lt;A&gt;" in row


def test_the_card_a_conversation_was_opened_from_is_not_put_in_the_audit_log(app, monkeypatch):  # noqa: F811
    """The way back's `from` is the screen's own; the view entry neither stores it nor counts
    it as a field the page does not read (query_left_out), so the log reads as before."""
    from core.review import activity

    seen: list[dict] = []
    monkeypatch.setattr(activity, "record_view", lambda *a, **kw: seen.append(dict(kw["query"])))
    links = _card_links(get(app, "/selection"))
    path, _, query = links[next(iter(links))].partition("?")
    params = {k: unquote(v) for k, v in (p.split("=", 1) for p in query.split("&"))}
    assert "from" in params
    app._last_view = None
    get(app, path, **params)
    assert seen[-1] == {"id": params["id"]}


def test_a_quoted_paragraph_wraps_as_one_paragraph_not_at_the_pdf_line_ends(app):  # noqa: F811
    page = get(app, "/selection")
    assert ".sel-unit > blockquote .q { white-space: normal; }" in page
    # the words themselves are unchanged: the line end is still in the cited text
    assert "The package in\nthe message" in page


def _card_links(page: str) -> dict[str, str]:
    """Each Selection card's anchor and the href of its Open in the conversation link."""
    out = {}
    for card in page.split("<section class='sel-unit' id='")[1:]:
        m = re.search(r"<a href='([^']*)'>Open in the conversation</a>", card)
        if m:
            out[card.split("'", 1)[0]] = html.unescape(m[1])
    return out


def test_the_conversation_page_leads_back_to_the_card_it_was_opened_from(app):  # noqa: F811
    links = _card_links(get(app, "/selection"))
    exhibit = next(a for a in links if "¶" not in a and a != "sel-tags")
    for card in (next(iter(links)), exhibit):
        path, _, query = links[card].partition("?")
        params = dict(p.split("=", 1) for p in query.split("&"))
        assert unquote(params["from"]) == card
        page = get(app, path, **{k: unquote(v) for k, v in params.items()})
        backs = re.findall(r"<p class='back[^']*'><a href='([^']*)'>([^<]*)", page)
        assert len(backs) == 2  # above the conversation and again under it
        assert all(html.unescape(href) == f"/selection#{card}" for href, _ in backs)
    # opened with no card named, it still goes back to a card that picks the message
    rid = unquote(links[next(iter(links))].split("id=", 1)[1].split("&", 1)[0])
    page = get(app, "/selection/context", id=rid)
    assert "<a href='/selection#sel-" in page and "in the selection audit</a>" in page


def _exhibit(app) -> str:  # noqa: F811
    exhibits = get(app, "/exhibits")
    return html.unescape(re.search(r"href='/exhibit\?id=([^']+)'", exhibits)[1])


def test_the_match_page_repeats_its_way_back_under_the_conversation(app):  # noqa: F811
    exhibit = get(app, "/exhibit", id=unquote(_exhibit(app)))
    match = html.unescape(re.search(r"href='/exhibit/match\?id=([^']+)'", exhibit)[1])
    page = get(app, "/exhibit/match", id=unquote(match))
    backs = re.findall(
        r"<p class='back[^']*'><a href='([^']*)'>(?:<svg[^>]*>.*?</svg>)?Back to ", page
    )
    assert len(backs) == 2 and backs[0] == backs[1]
    assert page.rindex("Back to ") > page.index("<table")  # the second one under the rows


def test_a_conversation_stacks_each_row_at_phone_width_so_the_message_shows(app):  # noqa: F811
    page = get(app, "/exhibits")  # the screen's stylesheet is the same on every page
    rule = page.split(".pg-match table.recs tr, .pg-context table.recs tr {", 1)[1]
    assert '"what what what"' in rule.split("}", 1)[0]  # the message gets the whole width
    # only on these two pages: the claim page's tables are left as they are
    assert ".pg-claim table.recs" not in page.split("A conversation on a phone", 1)[1][:3000]


def test_the_exhibit_list_drops_its_status_column_while_every_exhibit_is_current(app):  # noqa: F811
    page = get(app, "/exhibits")
    table = page.split("<table class='exhibits'>", 1)[1].split("</table>", 1)[0]
    assert "<th>Status</th>" not in table and ">Current<" not in table
    assert "<th>Quoted messages found</th>" in table and "2 of 2" in table


def test_a_stale_exhibit_brings_the_status_column_back(app, monkeypatch):  # noqa: F811
    from ui import exhibits_page

    monkeypatch.setattr(exhibits_page, "stale_reason", lambda conn, ex_id: "Searched before X")
    table = get(app, "/exhibits").split("<table class='exhibits'>", 1)[1]
    assert "<th>Status</th>" in table and ">Searched before X<" in table


def test_identities_with_no_link_says_what_to_do_in_one_line(app):  # noqa: F811
    page = get(app, "/identities")
    bar = page.split("<div class='idbar'>", 1)[1].split("</form>", 1)[0]
    assert "None yet" in bar and "<b>0</b>" not in bar  # not four pills that each say 0
    line = page.split("<p class='idnext'>", 1)[1].split("</p>", 1)[0]
    assert line.startswith("Add the names the claims use as people below, then confirm or reject")
    # when code proposes a link is said once, in the fold above the line, not in it too
    assert "Code proposes a link only where" not in line
    assert "Code proposes a link only where the extraction itself puts" in page
    assert "href='#link-yourself'" in line and "id='link-yourself'" in page
    # the line sits above the names and the add-a-person form it points to
    assert page.index("<p class='idnext'>") < page.index("Names the claims use with no person yet")


def test_the_also_called_field_does_not_look_already_filled_in(app):  # noqa: F811
    page = get(app, "/identities")
    # an empty field whose grey sample read like names already saved for this person
    assert "placeholder='SUBJECT-1, HAL'" not in page
    assert "placeholder='For example SUBJECT-1, HAL'" in page


def test_identities_says_no_link_was_proposed_when_every_name_has_a_person(app, monkeypatch):  # noqa: F811
    """With every claim name already a person, the line does not ask for names to be added
    (adding one again is refused)."""
    from ui import identity_pages

    monkeypatch.setattr(identity_pages.L, "unplaced_names", lambda conn, persons: [])
    page = get(app, "/identities")
    line = page.split("<p class='idnext'>", 1)[1].split("</p>", 1)[0]
    # "none is proposed", not "code found none": it has not looked since the last import
    assert "No link is proposed for the people below." in line and "proposed none" not in line
    assert "Look for links again checks the records as they are now." in line
    assert "add the names" not in line
    # a name two people share cannot be added either (no Add button, the form refuses it)
    shared = identity_pages.L.UnplacedName("SMITH", ("C01",), 2)
    monkeypatch.setattr(identity_pages.L, "unplaced_names", lambda conn, persons: [shared])
    line = get(app, "/identities").split("<p class='idnext'>", 1)[1].split("</p>", 1)[0]
    assert "No link is proposed for the people below." in line and "dd the names" not in line
    # one name with no person at all brings the add guidance back
    new = identity_pages.L.UnplacedName("JONES", ("C01",), 0)
    monkeypatch.setattr(identity_pages.L, "unplaced_names", lambda conn, persons: [shared, new])
    line = get(app, "/identities").split("<p class='idnext'>", 1)[1].split("</p>", 1)[0]
    # beside the shared name, the line says which names can be added, in the list's own words
    assert "Add the names marked no person yet below as people" in line
    monkeypatch.setattr(identity_pages.L, "unplaced_names", lambda conn, persons: [new])
    line = get(app, "/identities").split("<p class='idnext'>", 1)[1].split("</p>", 1)[0]
    assert "Add the names the claims use as people below" in line


def test_a_selection_of_only_examiner_tags_still_gets_the_list_and_the_key():
    from ui import selection_pages

    card = (
        f"{selection_pages.CARD_OPEN}sel-tags'><h3>Examiner tags</h3>"
        "<p><a href='/selection/context?id=r1'>Open in the conversation</a></p></section>"
    )
    out = selection_pages._arranged("<p>intro</p>" + card, "<nav>JUMP</nav>")
    assert out.index("<nav>JUMP</nav>") < out.index("sel-legend") < out.index("id='sel-tags'")
    assert "&amp;from=sel-tags'>Open in the conversation</a>" in out
    assert "Back to the list</a>" in out


def test_long_lists_of_claims_and_long_claim_ids_wrap_at_phone_width():
    from ui.css import run as run_css
    from ui.css import selection as selection_css

    jump = selection_css.CSS.split(".pg-selection nav.sel-jump li > .muted {", 1)[1].split("}")[0]
    assert "nowrap" not in jump and "overflow-wrap: anywhere" in jump
    narrow = run_css.CSS.split("@media (max-width: 960px)", 1)[1]  # half a screen, and a phone
    cell = narrow.split(".pg-run .rn-table tbody :is(td, th) {", 1)[1].split("}")[0]
    assert "min-width: 0" in cell and "overflow-wrap: anywhere" in cell
    assert "white-space: normal" in cell  # the theme keeps a heading cell on one line
