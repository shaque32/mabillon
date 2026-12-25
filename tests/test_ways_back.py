"""One way back from every page that shows a message, to the page it was opened from: the
messages around a quote (/selection/context), one line of an exhibit (/exhibit/match). And the four
plain pages draw a conversation the same way."""

from __future__ import annotations

import html
import re
from pathlib import Path
from urllib.parse import quote, unquote

from core.report.selection import anchor
from core.selection.audit import Mark, Unit
from tests.test_ease_selection import _links, _rows
from tests.test_read_more import HOST, app, get  # noqa: F401
from ui import around, context_pages, css
from ui.app import Request


def _open(app, path: str, came_from: str, **query: str) -> str:  # noqa: F811
    """A page opened by a link on another page of the app."""
    host = {**HOST, "referer": f"http://{HOST['host']}{came_from}"}
    return app.handle(Request("GET", path, query, host)).body.decode()


def _back(page: str) -> str:
    """Where a page's one way back leads: the link above its title."""
    (href,) = re.findall(r"<p class='pl-back'><a href='([^']*)'>", page)
    return html.unescape(href)


def test_the_way_back_names_only_a_paragraph_that_has_a_row():
    def marks(*units: Unit, placed: bool = True) -> list[Mark]:
        return [Mark(u, None, placed) for u in units]

    placed = Unit("document", "para:x:1:6", "¶6", passages=(object(),))  # type: ignore[arg-type]
    unplaced = Unit("document", "para:x:1:7", "¶7", lookups=(object(),))  # type: ignore[arg-type]
    tags = Unit("tags", "tags", "Examiner tags")
    # a message only such a paragraph or a tag picks goes back to the page, not to a missing row
    assert context_pages._first_mark(marks(unplaced)).href == "/selection"
    assert context_pages._first_mark(marks(tags)) is None  # then context_pages.HOME
    row = f"/selection#{anchor(placed.id)}"
    assert context_pages._first_mark(marks(tags, placed)).href == row
    # an exhibit that prints the message comes before a paragraph that only may quote it
    exhibit = Unit("exhibit", "ex:2", "Exhibit 9", passages=(object(),))  # type: ignore[arg-type]
    way = context_pages._first_mark(marks(placed, placed=False) + marks(exhibit))
    assert (way.href, way.tab) == ("/exhibit?id=ex%3A2", "/exhibits")
    # a paragraph that quotes it comes before an exhibit, and one that may is better than none
    assert context_pages._first_mark(marks(exhibit, placed)).href == row
    assert context_pages._first_mark(marks(placed, placed=False)).href == row


def test_a_paragraph_is_named_with_its_document_when_the_case_has_two():
    one = Unit("document", "para:a:1:6", "¶6", title="Affidavit <A>", passages=())
    assert around.paragraph(one) == 'paragraph 6 of <span class="q">Affidavit &lt;A&gt;</span>'
    assert around.paragraph(Unit("document", "para:a:1:6", "¶6")) == "paragraph 6"


def test_the_paragraph_a_message_was_opened_from_is_not_put_in_the_audit_log(app, monkeypatch):  # noqa: F811
    """A link's `from` is the screen's own; the view entry neither stores it nor counts it as a
    field the page does not read (query_left_out), so the log reads as before."""
    from core.review import activity

    seen: list[dict] = []
    monkeypatch.setattr(activity, "record_view", lambda *a, **kw: seen.append(dict(kw["query"])))
    query = _links(next(iter(_rows(get(app, "/selection")).values())))[0]
    app._last_view = None
    get(app, "/selection/context", **query)
    assert seen[-1] == {"id": query["id"]}


def test_every_page_with_a_message_leads_back_to_the_page_it_was_opened_from(app):  # noqa: F811
    for name, cells in _rows(get(app, "/selection")).items():
        # opened from a paragraph's quote: back to that paragraph's row
        assert _back(get(app, "/selection/context", **_links(cells)[0])) == f"/selection#{name}"
    exhibit = _exhibit(app)
    line = _line(app, exhibit)
    asked = {"id": "msg:item1:Chats!948"}
    ways = (
        (f"/exhibit?id={quote(exhibit, safe='')}",) * 2,
        (f"/exhibit/match?id={quote(line, safe='')}",) * 2,
        ("/claim?id=C05&x=1#ev", "/claim?id=C05"),  # an address made here, not the one sent
        ("/timeline?all=1", "/timeline"),
        ("/gaps", "/gaps"),
        ("/exhibits", "/exhibits"),
        ("/request-letter", "/request-letter"),
        ("/selection", "/selection"),
    )
    for came_from, back in ways:
        assert _back(_open(app, "/selection/context", came_from, **asked)) == back, came_from
    # from an address of no page here, or none: back to the paragraph that quotes the message
    six = next(n for n, c in _rows(get(app, "/selection")).items() if "need 2 more" in c)
    for came_from in ("", "/claim?id=nope", "/exhibit?id=nope", "/report", "//elsewhere.example/x"):
        shown = _open(app, "/selection/context", came_from, **asked)
        assert _back(shown) == f"/selection#{six}", came_from


def _exhibit(app) -> str:  # noqa: F811
    exhibits = get(app, "/exhibits")
    return unquote(html.unescape(re.search(r"href='/exhibit\?id=([^']+)'", exhibits)[1]))


def _line(app, exhibit: str) -> str:  # noqa: F811
    page = get(app, "/exhibit", id=exhibit)
    return unquote(html.unescape(re.search(r"href='/exhibit/match\?id=([^']+)'", page)[1]))


def test_a_line_leads_back_to_its_exhibit_and_on_to_the_next_line(app):  # noqa: F811
    exhibit = _exhibit(app)
    page = get(app, "/exhibit/match", id=_line(app, exhibit))
    assert _back(page) == f"/exhibit?id={quote(exhibit, safe='')}"  # one way back, on top
    # under the rows, where the second one was, the exhibit's next line
    on = page.split("</section>", 1)[1]
    assert re.search(r"Next: <a href='/exhibit/match\?id=[^']+'>line 2, “", on)


def test_a_conversation_stacks_each_row_at_phone_width_so_the_message_shows(app):  # noqa: F811
    from ui.css import parts

    phone = parts.CSS.split(".pl .pl-talk tr { display: grid;", 1)[1]
    # the message gets the whole width, under its time and sender
    assert ".pl-talk .w { grid-row: 2; grid-column: 1 / -1; }" in phone
    # every one of the four pages draws a conversation with that table
    six = next(c for c in _rows(get(app, "/selection")).values() if "need 2 more" in c)
    exhibit = _exhibit(app)
    for page in (
        get(app, "/exhibit", id=exhibit),
        get(app, "/exhibit/match", id=_line(app, exhibit)),
        get(app, "/selection/context", id="msg:item1:Chats!948"),
        get(app, "/selection/context", **_links(six)[0]),
    ):
        assert "<table class='pl-talk'>" in page and "class='recs'" not in page


def test_no_rule_of_the_old_pages_reaches_the_four_plain_ones():
    """They kept their class names, and their old rules sat in ui/css/exhibits.py: one left there
    would still widen or move the new pages."""
    rule = re.compile(r"\.pg-(?:exhibit|match|selection|context)\b")
    for module in Path(css.__file__).parent.glob("*.py"):
        if module.name not in ("exhibit.py", "selection.py"):
            assert not rule.search(module.read_text(encoding="utf-8")), module.name
