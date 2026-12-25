"""Enter in a text box presses its form's first submit button. In a decision's reason box that
was Accept, so an expert who typed a reason for a dismissal and pressed Enter recorded an
acceptance. Every form that records something now opens with a button that takes the Enter and
sends nothing; only a click decides (ui/pages.py NO_ENTER).

These tests read the pages' HTML. What a browser does with it is in the changelog entry of
2026-12-25."""

from __future__ import annotations

import re
from collections.abc import Iterator
from html.parser import HTMLParser
from pathlib import Path

from test_review_screen import (  # noqa: F401 - audited_case, db and conn are fixtures
    PORT,
    audited_case,
    conn,
    db,
    get,
    key_items,
    post,
)

from ui.app import App
from ui.pages import ENTER_SENDS, NO_ENTER, Page

UI = Path(__file__).resolve().parents[1] / "ui"
# The only pages that write a <form> themselves instead of calling Page.form, and how many.
OWN_FORMS = {
    "identity_pages.py": 2,  # they only read: a name to look up, an account with a person
    "log_page.py": 1,  # it only reads: the flags download
    "pages.py": 2,  # Page.form, and one that only reads (search)
    "help_pages.py": 1,  # it only reads: the flags download
    "parts.py": 1,  # it only reads: the box that finds
    "setup_files.py": 1,  # the file import
}


class _Forms(HTMLParser):
    """Each form of a page: its action, method, boxes and submit buttons in page order. A box or
    button that names its form (form='cloud-choice') is counted there."""

    def __init__(self, text: str):
        super().__init__()
        self.forms: list[dict] = []
        self.loose: list[tuple[str, str]] = []  # (form id, kind) of boxes outside their form
        self._open: dict | None = None
        self.feed(text)
        for form_id, kind in self.loose:
            next(f for f in self.forms if f["id"] == form_id)["boxes"].append(kind)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        a = dict(attrs)
        if tag == "form":
            self._open = {
                "id": a.get("id"),
                "action": a["action"],
                "method": (a.get("method") or "get").lower(),
                "boxes": [],
                "buttons": [],
            }
            self.forms.append(self._open)
        elif tag == "input" and a.get("type") != "hidden":
            if a.get("form"):
                self.loose.append((a["form"], a.get("type", "text")))
            elif self._open is not None:
                self._open["boxes"].append(a.get("type", "text"))
        elif tag == "button" and self._open is not None:
            assert not a.get("form"), "a button outside its form is not read by this test"
            if a.get("type", "submit") == "submit":
                self._open["buttons"].append(a.get("formmethod") == "dialog")

    def handle_endtag(self, tag: str) -> None:
        if tag == "form":
            self._open = None


def _pages(app: App) -> Iterator[tuple[str, str]]:
    """Every screen reachable by a link from the case page, each once."""
    seen, todo = {"/"}, ["/"]
    while todo:
        path = todo.pop()
        where, _, query = path.partition("?")
        asked = dict(p.split("=", 1) for p in query.replace("&amp;", "&").split("&") if "=" in p)
        resp = get(app, where, **{k: v.replace("%3A", ":") for k, v in asked.items()})
        if resp.status != 200 or "text/html" not in (resp.header("Content-Type") or ""):
            continue
        yield path, resp.text
        for href in re.findall(r"href=['\"](/[^'\"#]*)", resp.text):
            # one page of each kind is enough where a list links hundreds
            if href not in seen and sum(s.split("?")[0] == href.split("?")[0] for s in seen) < 8:
                seen.add(href)
                todo.append(href)


def _check(path: str, text: str) -> list[str]:
    """The forms of one page that take an Enter; fails on one that would act on it."""
    out = []
    for f in _Forms(text).forms:
        if f["method"] != "post" or not f["boxes"]:
            continue
        out.append(f["action"])
        if f["action"] in ENTER_SENDS:
            assert len(f["buttons"]) == 1, f"{path}: {f['action']} has more than one button"
        else:
            assert f["buttons"][0], f"{path}: Enter would press a button of {f['action']}"
    return out


def test_enter_never_records_a_decision_on_any_page(db, conn):  # noqa: F811
    app = App(db, expert="Test Expert", port=PORT)
    eid = key_items(conn, "C05")[0]
    before = {a for path, text in _pages(app) for a in _check(path, text)}
    # a decided item shows other forms: change the decision, re-run
    post(app, "/evidence/decide", id=eid, status="accepted", reason="Read it.")
    after = {a for path, text in _pages(app) for a in _check(path, text)}
    # the walk did reach the forms that decide something
    assert {
        "/evidence/decide",
        "/verdict",
        "/flag/add",
        "/stipulate",
        "/device/names",
        "/person/add",
    } <= before | after


def test_page_form_guards_every_action_but_the_five_named_here():
    """A new form is guarded without being listed. Adding an action to ENTER_SENDS lets Enter
    send it, so that takes a change here too."""
    assert ENTER_SENDS == {
        "/expert",
        "/case/open",
        "/case/new",
        "/cloud/key",
        "/timeline/settings",
    }
    page = Page("t", "Test Expert")
    body = "<input type='text' name='reason'><button type='submit'>Accept</button>"
    new = page.form("/some/new/decision", body)
    assert _Forms(new).forms[0]["buttons"] == [True, False]
    assert _Forms(page.form("/expert", body)).forms[0]["buttons"] == [False]


def test_the_guard_is_one_a_browser_cannot_pass_over():
    """Chrome passes over a disabled button when Enter is pressed on a choice, a tick box or a
    date, and an engine may pass over one it does not draw: the next button would decide."""
    tag = _Forms(f"<form action='/x' method='post'>{NO_ENTER}</form>").forms[0]
    assert tag["buttons"] == [True]
    assert "disabled" not in NO_ENTER and " hidden" not in NO_ENTER and "style" not in NO_ENTER
    assert "class='vh'" in NO_ENTER and "tabindex='-1'" in NO_ENTER
    # or an empty required box would answer the Enter with a message instead of nothing
    assert "formnovalidate" in NO_ENTER


def test_no_form_sits_in_a_dialog():
    """In a <dialog> the guard would close it, so what the examiner typed would go away."""
    assert not [p.name for p in UI.glob("*.py") if "<dialog" in p.read_text(encoding="utf-8")]


def test_no_page_writes_its_own_form_unseen():
    """A form written by hand gets no guard from Page.form, so each one is counted here."""
    found = {
        p.name: n
        for p in sorted(UI.glob("*.py"))
        if (n := len(re.findall(r"<form method=", p.read_text(encoding="utf-8"))))
    }
    assert found == OWN_FORMS
    source = (UI / "setup_files.py").read_text(encoding="utf-8")
    start = source.index("action='/case/import'")
    assert "NO_ENTER" in source[start : start + 120]
