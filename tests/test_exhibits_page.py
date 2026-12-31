"""The Exhibits page (ui/exhibits_page.py): what it says of each exhibit, the form that adds one,
and the reading of what was typed before it is saved. All data is synthetic (case01)."""

from __future__ import annotations

import html
import json
import re
import shutil
import sqlite3
from collections.abc import Iterator
from contextlib import closing
from pathlib import Path
from urllib.parse import unquote

import pytest

from core.contracts import ExcerptSplit
from core.db import apply_schema, connect
from core.restore.match import MATCHER_VERSION
from core.restore.store import load_excerpts, load_exhibits
from core.review.actions import stipulate_device_owner
from core.selection.audit import selection_audit
from eval import run_pipeline
from tests import test_two_senders as two_senders
from ui import exhibits_page as X
from ui.app import App, Request, Response

HOST = {"host": "127.0.0.1:8765"}
FOUR = "need 2 more by friday\nfriday hard. saturday"
SEVEN = """need 2 more by friday
friday hard, saturday
got the tickets
got the money, come get it
need 3 more by friday
dont text me about it, use telegram
ok"""
TYPED = "Petrov\n8:03 PM\nneed 2 more by friday\n5551234\n8:09 PM\nfriday hard. saturday"


@pytest.fixture(scope="module")
def built(tmp_path_factory) -> Path:
    path = tmp_path_factory.mktemp("exhibits") / "case.db"
    run_pipeline.build_case("case01", path).close()
    return path


@pytest.fixture
def db(built, tmp_path) -> Path:
    return Path(shutil.copy(built, tmp_path / "case.db"))


@pytest.fixture
def app(db) -> App:
    return App(db, expert="Test Expert", port=8765)


@pytest.fixture
def conn(db) -> Iterator[sqlite3.Connection]:
    c = connect(db)
    yield c
    c.close()


def _get(app: App, path: str = "/exhibits", **query: str) -> str:
    r = app.handle(Request("GET", path, query, dict(HOST)))
    assert r.status == 200, r.text[:300]
    return r.text


def _post(app: App, path: str, **form: str) -> Response:
    form = {"token": app.token, "next": "/exhibits", **form}
    return app.handle(Request("POST", path, {}, dict(HOST), form))


def _add(app: App, text: str = FOUR, label: str = "Exhibit 4", **form: str) -> Response:
    return _post(app, "/exhibit/add", label=label, text=text, **{"split": "line", **form})


def _said(part: str) -> str:
    """The words of a part of a page, as read."""
    part = re.sub(r"<svg.*?</svg>|<style>.*?</style>", "", part, flags=re.S)
    part = re.sub(r"</?(?:span|a|b|strong|mark)\b[^>]*>", "", part)
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", part)).split())


def _rows(page: str) -> dict[str, str]:
    """What the list says of each exhibit, by name."""
    rows = re.findall(r"<li class='exb-row'><h2>(.*?)</h2>(.*?)</li>", page, re.S)
    said = {_said(name): re.sub(r"<span class='vh'>.*?: </span>", "", row) for name, row in rows}
    return {name: _said(row) for name, row in said.items()}


def _state(page: str) -> str:
    return _said(page.split("<div class='k-state", 1)[1].split("</div>", 1)[0].split(">", 1)[1])


def _toast(page: str) -> str:
    m = re.search(r'<div class="flash toast.*?</div>', page, re.S)
    return _said(m[0]) if m else ""


def _strips(page: str) -> list[str]:
    return [_said(b) for b in re.findall(r"<div class='banner'><strong>(.*?)</strong>", page)]


def _box(page: str) -> str:
    """The text in the form's box, as the browser would send it back."""
    return html.unescape(re.search(r"<textarea id='x-text'[^>]*>\n(.*?)</textarea>", page, re.S)[1])


def _name(page: str) -> str:
    return html.unescape(re.search(r"id='x-name'[^>]* value='([^']*)'", page)[1])


def _labels(conn: sqlite3.Connection) -> list[str]:
    return [ex.label for ex in load_exhibits(conn)]


# ---------------------------------------------------------------- the list


def test_an_exhibit_says_what_was_found_what_it_leaves_out_and_which_claims_it_touches(
    app, conn
) -> None:
    (six,) = conn.execute("SELECT id FROM govdoc_paragraphs WHERE label = '6'").fetchone()
    _add(app, paragraph=six)
    page = _get(app)
    assert _state(page) == "1 exhibit, every message found"
    assert _rows(page)["Exhibit 4"] == (
        "2 of 2 messages found, in the Telegram conversation @northstar on Apple iPhone 13. "
        "It leaves out the next 2 messages "
        "Cited in paragraph 6, page 1: claims C05 and C06"
    )
    assert (
        "Searched: the text of 1,954 messages in item1.xlsx and item2.xlsx. Both are curated "
        "reports: whoever made them chose which records went in, so a message can be missing. "
        "Draft a request for the full extractions"
    ) in _said(page)
    assert "That does not show the message was never sent." in _said(page)


def test_an_exhibit_with_mistakes_says_which_kind_and_comes_first(app) -> None:
    _add(app)
    _add(app, SEVEN, "Exhibit 7", go="another")
    page = _get(app)
    assert _toast(page) == "Added Exhibit 7. Found 4 of its 7 messages. Open it"
    assert _state(page) == "2 exhibits, 1 with typing to check"
    assert list(_rows(page)) == ["Exhibit 7", "Exhibit 4"]
    assert _rows(page)["Exhibit 7"] == (
        "4 of 7 messages found. 1 was not found, 1 has other punctuation than the phone, and 1 is "
        "in 75 messages, so code cannot tell which one is meant. "
        "Check the typing of 2 messages "
        "As typed in, it leaves out 8 messages. No paragraph given."
    )


@pytest.mark.parametrize(
    ("text", "says", "state"),
    [
        (
            "got the tickets",
            "1 of 1 message found, in the SMS conversation Alex on Apple iPhone 13. "
            "It leaves out 5 messages sent around it No paragraph given.",
            "1 exhibit, every message found",
        ),
        (
            "ok",
            "0 of 1 message found. It is in 75 messages, so code cannot tell which one is meant. "
            "Find 1 message by hand No paragraph given.",
            "1 exhibit, with a message to find by hand",
        ),
        (
            "zebra crossing pangolin",
            "0 of 1 message found in the 1,954 messages searched. "
            "Check the typing of 1 message No paragraph given.",
            "1 exhibit, with typing to check",
        ),
        (
            "friday hard, saturday",
            "0 of 1 message found. It has other punctuation than the phone. "
            "Check the typing of 1 message No paragraph given.",
            "1 exhibit, with typing to check",
        ),
        (
            "zebra crossing pangolin\nquokka umbrella harpsichord",
            "0 of 2 messages found in the 1,954 messages searched. "
            "Check the typing of 2 messages No paragraph given.",
            "1 exhibit, with typing to check",
        ),
        (
            "got the tickets\nneed 2 more by friday",
            "2 of 2 messages found, in 2 conversations. "
            "It leaves out 8 messages sent around them No paragraph given.",
            "1 exhibit, every message found",
        ),
        (
            TYPED,
            "2 of 2 messages found, in the Telegram conversation @northstar on Apple iPhone 13. "
            "It leaves out the next 2 messages 4 lines hold only a name, a time or one word "
            "beside them, so they are not counted. No paragraph given.",
            "1 exhibit, every message found",
        ),
        (
            "Petrov\n8:03 PM",
            "Only names and times are typed in, so there is no message to find. "
            "Check the typing No paragraph given.",
            "1 exhibit, with typing to check",
        ),
    ],
)
def test_a_row_is_right_for_none_one_and_many(app, text: str, says: str, state: str) -> None:
    _add(app, text, go="typed")
    page = _get(app)
    assert _rows(page)["Exhibit 4"] == says
    assert _state(page) == state


def test_a_message_that_matches_only_in_part_says_how(app, conn) -> None:
    """Other symbols or numbers are not other punctuation, and what is printed beside words that
    were found is said, since it may be part of the message."""
    with conn:
        conn.execute(
            "UPDATE messages SET body = 'bring €500 to the lot'"
            " WHERE id = (SELECT min(id) FROM messages)"
        )
    _add(app, "bring $500 to the lot", go="typed")
    text = "J.B.: need 2 more by friday\nbring $500 to the lot\nfriday hard, saturday"
    _add(app, text, "Exhibit 5", go="typed")
    page = _get(app)
    assert _rows(page) == {
        "Exhibit 4": "0 of 1 message found. It has other symbols or numbers than the phone. "
        "Check the typing of 1 message No paragraph given.",
        "Exhibit 5": "1 of 3 messages found, in the Telegram conversation @northstar on Apple "
        "iPhone 13. 1 has other punctuation than the phone, and 1 has other symbols or numbers "
        "than the phone. Check the typing of 2 messages As typed in, it leaves out 2 messages. "
        "Beside 1 of the messages found, it prints words or a time that Mabillon did not compare. "
        "No paragraph given.",
    }
    assert _state(page) == "2 exhibits, both with typing to check"


def test_a_message_on_two_phones_is_one_message_in_one_conversation(app) -> None:
    _add(app, "dont text me about it, use telegram")
    row = _rows(_get(app))["Exhibit 4"]
    assert row.startswith("1 of 1 message found, in the SMS conversation Marc Garage on Apple")
    assert "The same message is also on Samsung Galaxy S22." in row
    assert "Nothing left out in the messages searched" in row


def test_the_count_is_the_one_quoted_messages_and_the_report_make(app, conn) -> None:
    for i, text in enumerate((FOUR, SEVEN, TYPED, "ok", "got the tickets")):
        _add(app, text, f"Exhibit {i}", go="typed")
    shown = X.counts(conn, [ex.id for ex in load_exhibits(conn)])
    units = {u.id: u for u in selection_audit(conn).of("exhibit")}
    assert len(units) == 5
    for ex_id, u in units.items():
        assert shown[ex_id].found == sum(bool(lk.places) for lk in u.lookups)
        assert shown[ex_id].left == sum(p.left_out for p in u.primary)


def test_a_count_is_not_kept_past_a_change_to_the_messages(app, conn) -> None:
    _add(app)
    assert "2 of 2 messages found" in _rows(_get(app))["Exhibit 4"]
    with conn:
        conn.execute(
            "UPDATE messages SET body = 'never mind then' WHERE body = 'need 2 more by friday'"
        )
    row = _rows(_get(app))["Exhibit 4"]
    assert row.startswith("1 of 2 messages found, in the Telegram conversation @northstar on")
    assert "1 was not found. Check the typing of 1 message" in row


def test_a_count_is_not_kept_past_a_statement_of_who_used_a_phone(tmp_path) -> None:
    """One message, held on one person's two phones under the number of each."""
    db = tmp_path / "two.db"
    with closing(sqlite3.connect(db)) as conn:
        two_senders.case(*two_senders.IN_STEP, own=two_senders.TWO_PHONES).backup(conn)
        app = App(db, expert="Test Expert", port=8765)
        _add(app, "on my way now")
        two_senders.used(conn, {"p1": "Alex Stone"}).commit()
        row = _rows(_get(app))["Exhibit 4"]
        assert row.startswith("0 of 1 message found. It is in 2 messages"), row
        ((alex,),) = conn.execute("SELECT person_id FROM stipulations")
        stipulate_device_owner(conn, "dev:p2", "Alex Stone", "expert:Test Expert", person_id=alex)
        conn.commit()
    row = _rows(_get(app))["Exhibit 4"]
    assert row.startswith("1 of 1 message found") and "The same message is also on" in row, row


def test_a_long_list_is_counted_over_several_views(app, monkeypatch) -> None:
    for i in range(3):
        _add(app, FOUR + "\nok" * i, f"Exhibit {i}")
    X._COUNTED.clear()
    monkeypatch.setattr(X, "COUNT_FOR", -1.0)  # over after the first, also on a clock of 16 ms
    for left in (2, 1):
        page = _get(app)
        assert _state(page) == f"3 exhibits, {left} still to count Count the rest"
        assert sum("Not counted yet" in row for row in _rows(page).values()) == left
    assert "still to count" not in _get(app)


def test_a_phone_is_named_with_its_file_when_two_have_one_name(app, conn) -> None:
    with conn:
        conn.execute("UPDATE devices SET label = 'Apple iPhone 13'")
    _add(app)
    assert "on Apple iPhone 13 (item1.xlsx)." in _rows(_get(app))["Exhibit 4"]


# ---------------------------------------------------------------- searching again


def _last_searched(conn: sqlite3.Connection, version: str, *sources: str) -> None:
    with conn:
        conn.execute(
            "UPDATE exhibit_excerpts SET matcher_version = ?, source_ids_json = ?",
            (version, json.dumps(sources)),
        )


@pytest.mark.parametrize(
    ("version", "sources", "why", "state"),
    [
        (
            MATCHER_VERSION,
            ("item1",),
            "It was last searched before item2.xlsx was added, so what was found may have changed.",
            "The exhibit needs searching again Search again",
        ),
        (
            MATCHER_VERSION,
            ("item1", "item2", "item3"),
            "It was last searched before a phone file was removed, so what was found may have "
            "changed.",
            "The exhibit needs searching again Search again",
        ),
        (
            "1.0.0",
            ("item1", "item2"),
            "It was last searched by an older version of Mabillon, so what was found may have "
            "changed.",
            "The exhibit needs searching again Search again",
        ),
        (
            MATCHER_VERSION,
            (),
            "Not searched yet: it was typed in before item1.xlsx and item2.xlsx were added.",
            "The exhibit needs searching Search now",
        ),
    ],
)
def test_an_exhibit_to_search_again_says_why_and_shows_no_count(
    app, conn, version: str, sources: tuple[str, ...], why: str, state: str
) -> None:
    _add(app)
    assert {r[0] for r in conn.execute("SELECT id FROM sources WHERE kind != 'govdoc'")} == {
        "item1",
        "item2",
    }
    _last_searched(conn, version, *sources)
    page = _get(app)
    assert _state(page) == state
    row = _rows(page)["Exhibit 4"]
    assert row.startswith(why) and "found," not in row and "leaves out" not in row
    assert "Mabillon searches the text of 1,954 messages" in _said(page)  # not "Searched:"
    r = _post(app, "/exhibit/rematch")
    assert r.status == 303 and r.header("Location") == "/exhibits"
    page = _get(app)
    assert _toast(page) == "Searched again. Found 2 of its 2 messages."
    assert "2 of 2 messages found" in _rows(page)["Exhibit 4"]


def test_the_state_counts_the_exhibits_to_search_again(app, conn) -> None:
    for i in range(3):
        _add(app, FOUR + "\nok" * i, f"Exhibit {i}")
    ids = [ex.id for ex in load_exhibits(conn)]
    _last_searched(conn, "1.0.0", "item1", "item2")
    assert _state(_get(app)) == "All 3 exhibits need searching again Search again"
    _post(app, "/exhibit/rematch", id=ids[0])
    assert _state(_get(app)) == "2 of 3 exhibits need searching again Search again"
    _post(app, "/exhibit/rematch", id=ids[1])
    assert _state(_get(app)) == "1 of 3 exhibits needs searching again Search again"
    _post(app, "/exhibit/rematch")
    assert _toast(_get(app)) == "Searched 3 exhibits again."


# ---------------------------------------------------------------- an empty case, what is searched


def test_with_no_exhibit_the_page_shows_how_to_type_one(app) -> None:
    page = _get(app)
    assert _state(page) == "No exhibits yet"
    said = _said(page)
    assert "Type the words, not the names or times" in said and "What you get" in said
    assert "Mabillon searches the text of 1,954 messages in item1.xlsx and item2.xlsx." in said
    assert "Not found: its words are not in the messages searched. That does not show" in said
    # nothing to add another to, and the example is in view, so neither is offered
    assert "then add another" not in said and "Show an example" not in said
    # the form comes first in the page, so first on a phone
    assert page.index("id='add'") < page.index("What you get")


def test_a_case_with_no_phone_file_saves_an_exhibit_to_search_later(tmp_path) -> None:
    db = tmp_path / "new.db"
    c = connect(db)
    apply_schema(c)
    app = App(db, expert="Test Expert", port=8765)
    said = _said(_get(app))
    assert "No phone file is in this case yet, so there is nothing to search." in said
    assert "Add a phone file" in said and "Save it" in said and "Find these" not in said
    assert "Where the government's document cites it" not in said  # there is no document
    _add(app, go="another")
    page = _get(app)
    assert _toast(page) == (
        "Added Exhibit 4. It is not searched yet: the case holds no phone messages. Open it"
    )
    assert _state(page) == "1 exhibit, not searched yet"
    assert _rows(page)["Exhibit 4"].startswith("Not searched yet: the case holds no phone messages")
    assert "0 of 2" not in page
    c.close()


def _source(name: str, coverage: str) -> tuple:
    return (name, f"{name}.xlsx", coverage, "logical", 10, None, None)


@pytest.mark.parametrize(
    ("files", "says"),
    [
        (
            [("a", "curated_report")],
            "It is a curated report: whoever made it chose which records went in, so a message can "
            "be missing.",
        ),
        (
            [("a", "curated_report"), ("b", "full_extraction")],
            "a.xlsx is a curated report: whoever made it chose which records went in, so a message "
            "can be missing.",
        ),
        (
            [("a", "curated_report"), ("b", "unknown")],
            "a.xlsx is a curated report: whoever made it chose which records went in, so a message "
            "can be missing. b.xlsx does not say how much of the phone it holds, so a message can "
            "be missing.",
        ),
        (
            [(n, "unknown") for n in "abc"],
            "All 3 do not say how much of the phone they hold, so a message can be missing.",
        ),
        (
            [*((n, "curated_report") for n in "abc"), ("d", "unknown")],
            "3 of them are curated reports: whoever made them chose which records went in, so a "
            "message can be missing. d.xlsx does not say how much of the phone it holds, so a "
            "message can be missing.",
        ),
        (
            [("a", "full_extraction")],
            "It is a full extraction: everything the forensic tool copied from the phone.",
        ),
        (
            [("a", "full_extraction"), ("b", "full_extraction")],
            "Both are full extractions: everything the forensic tool copied from the phone.",
        ),
    ],
)
def test_the_page_says_what_the_files_searched_can_hold(
    files: list[tuple[str, str]], says: str
) -> None:
    assert _said(X._coverage([_source(*f) for f in files])) == says


# ---------------------------------------------------------------- the form


def test_find_opens_the_exhibit_and_find_then_add_another_stays(app, conn) -> None:
    r = _add(app)
    (ex,) = load_exhibits(conn)
    assert r.status == 303 and unquote(r.header("Location")) == f"/exhibit?id={ex.id}"
    assert ex.text == FOUR and ex.split is ExcerptSplit.LINE and ex.added_by == "expert:Test Expert"
    assert _toast(_get(app, "/exhibit", id=ex.id)) == "Added Exhibit 4. Found 2 of its 2 messages."
    assert "then add another" in _said(_get(app))

    r = _add(app, "got the tickets", "Exhibit 5", go="another")
    assert r.header("Location") == "/exhibits"
    page = _get(app)
    five = load_exhibits(conn)[1]
    assert _toast(page) == "Added Exhibit 5. Found its one message. Open it"
    toast = re.search(r'<div class="flash toast.*?</div>', page, re.S)[0]
    assert unquote(re.search(r"""href=["']([^"']+)""", toast)[1]) == f"/exhibit?id={five.id}"
    assert _name(page) == "" and _box(page) == ""  # a saved form is empty again


def test_a_message_over_several_lines_is_kept_whole(app, conn) -> None:
    text = "need 2 more\nby friday\n\nfriday hard. saturday"
    _add(app, text.replace("\n", "\r\n"), split="block")
    (ex,) = load_exhibits(conn)
    assert ex.text == text and ex.split is ExcerptSplit.BLOCK
    assert len(load_excerpts(conn, ex.id)) == 2


REFUSED = [
    ({"label": " "}, "the exhibit needs a name.", "Give the exhibit a name."),
    (
        {"label": "x" * 121},
        "the exhibit name is over 120 characters.",
        "The name is over 120 characters. Shorten it.",
    ),
    ({"text": " \n"}, "no message is typed in.", "Type at least one message."),
    (
        {"text": "... !!"},
        "there are no words to search for.",
        "Type the words of at least one message.",
    ),
    (
        {"text": "word " * 20_001},
        "the text is over 100,000 characters.",
        "The text is over 100,000 characters. Make it two exhibits.",
    ),
    (
        {"text": "got the tickets", "label": " Exhibit  4 "},
        "Exhibit 4 is already here with the same messages.",
        "It is already in the list, with the same messages. Open it",
    ),
]


@pytest.mark.parametrize(("form", "top", "by"), REFUSED)
def test_a_refused_exhibit_says_why_at_the_field_and_keeps_what_was_typed(
    app, conn, form: dict[str, str], top: str, by: str
) -> None:
    _add(app, "got the tickets")
    six = conn.execute("SELECT id FROM govdoc_paragraphs WHERE label = '6'").fetchone()[0]
    sent = {"label": "Exhibit 9", "text": FOUR, "split": "block", "paragraph": six, **form}
    r = _post(app, "/exhibit/add", **sent)
    assert r.header("Location") == "/exhibits" and _labels(conn) == ["Exhibit 4"]
    page = _get(app)
    assert _strips(page) == [f"Not saved yet: {top}"]
    field = "x-name" if "name" in top or "already" in top else "x-text"
    error = page.split(f"id='{field}'", 1)[1].split("<p class='k-err' role='alert'>", 1)
    assert "aria-invalid='true'" in error[0].split(">", 1)[0]
    assert _said(error[1].split("</p>", 1)[0]) == by
    assert page.count("class='k-err'") == 1
    assert _toast(page) == ""  # the page says it, so the corner does not
    assert _name(page) == sent["label"] and _box(page) == sent["text"]
    assert "value='block' checked" in page and f"value='{six}' selected" in page
    # the form comes first on a phone, and is shown once more only
    assert page.index("id='add'") < page.index("<li class='exb-row'>")
    again = _get(app)
    assert _name(again) == "" and _box(again) == "" and _strips(again) == []


def test_without_a_name_the_exhibit_waits_until_one_is_given(app, conn) -> None:
    app.expert = None
    assert "name='name'" in _get(app)  # the name is asked for beside the form
    _add(app, "got the tickets", "Exhibit 9")
    assert load_exhibits(conn) == []
    for _ in range(2):  # and it is still there on the next look
        page = _get(app)
        assert _strips(page) == ["Not saved yet: enter your name first."]
        assert "Your name goes with every exhibit you add." in _said(page)
        assert (_name(page), _box(page)) == ("Exhibit 9", "got the tickets")
    _post(app, "/expert", name="Test Expert")
    page = _get(app)
    assert _toast(page).startswith("Reviewing as Test Expert.") and _strips(page) == []
    assert (_name(page), _box(page)) == ("Exhibit 9", "got the tickets")
    assert _box(_get(app)) == ""


def test_what_was_typed_is_never_shown_in_another_case(app, db, tmp_path) -> None:
    _add(app, "got the tickets", "")
    other = Path(shutil.copy(db, tmp_path / "other.db"))
    app.case = App(other).case
    page = _get(app)
    assert _box(page) == "" and _strips(page) == []


def test_an_exhibit_is_kept_when_the_case_is_busy(app, conn, monkeypatch) -> None:
    from core.db import OperationalError
    from ui import app as screen

    def busy(*_a, **_k):
        raise OperationalError[0]("database is locked")

    monkeypatch.setattr(screen, "add_exhibit", busy)
    _add(app, "got the tickets", "Exhibit 9")
    page = _get(app)
    assert "the case database was busy" in _toast(page)
    assert (_name(page), _box(page)) == ("Exhibit 9", "got the tickets")


@pytest.mark.parametrize("name", ["Deleted chats", "The leader's phone", "<b>Chats</b> & co"])
def test_an_exhibits_name_is_cited_and_shown_as_text(app, conn, name: str) -> None:
    _add(app, "got the tickets", name, go="another")
    page = _get(app)
    assert _toast(page).endswith("Found its one message. Open it")
    assert list(_rows(page)) == [name] and "<b>Chats" not in page
    _add(app, "got the tickets", name)  # already there: the name stands in the strip and the field
    page = _get(app)
    assert _strips(page) == [f"Not saved yet: {name} is already here with the same messages."]
    assert _name(page) == name
    _add(app, f"Petrov, 8:03 PM\n{name}", "Exhibit 5")
    assert name in _box(_get(app))


def test_a_file_named_with_a_forbidden_word_is_cited(app, conn) -> None:
    with conn:
        conn.execute("UPDATE sources SET file_name = 'deleted <i> 1.xlsx' WHERE id = 'item1'")
    assert 'messages in <span class="q">deleted &lt;i&gt; 1.xlsx</span> and' in _get(app)


def _copy_row(conn: sqlite3.Connection, table: str, where: str, **changed: object) -> None:
    cur = conn.execute(f"SELECT * FROM {table} WHERE {where} LIMIT 1")  # noqa: S608
    row = {**dict(zip((c[0] for c in cur.description), cur.fetchone(), strict=True)), **changed}
    marks = ", ".join("?" * len(row))
    with conn:
        conn.execute(
            f"INSERT INTO {table} ({', '.join(row)}) VALUES ({marks})",  # noqa: S608
            list(row.values()),
        )


def test_the_paragraph_list_names_the_document_when_there_are_two(app, conn) -> None:
    options = _get(app).split("<select name='paragraph'", 1)[1].split("</select>", 1)[0]
    assert "<optgroup" not in options and "Not cited, or not sure" in options
    # the title has no number, so it does not read as paragraph 1
    assert "Page 1, unnumbered text 1: AFFIDAVIT" in options
    assert options.count("paragraph 1:") == 1
    _copy_row(conn, "govdocs", "1", id="doc2", title="Reply <brief>")
    _copy_row(conn, "govdoc_paragraphs", "label = '1'", id="p2", govdoc_id="doc2", page=3)
    options = _get(app).split("<select name='paragraph'", 1)[1].split("</select>", 1)[0]
    assert "<optgroup label='Reply &lt;brief&gt;'>" in options
    _add(app, paragraph="p2")
    said = _rows(_get(app))["Exhibit 4"]
    assert "Cited in paragraph 1, page 3 of Reply <brief>. No claim is from that" in said


# ---------------------------------------------------------------- the typing check


def test_names_and_times_are_asked_about_before_anything_is_saved(app, conn) -> None:
    _add(app, TYPED)
    assert load_exhibits(conn) == []
    page = _get(app)
    assert _strips(page) == ["Not saved yet: 4 of your 6 lines do not look like messages."]
    assert _said(page.split("<div class='exb-note'", 1)[1].split(">", 1)[1]).startswith(
        "4 of these 6 lines do not look like messages. Petrov, 8:03 PM, 5551234 and 8:09 PM look "
        "like who sent a message and when. Only the words of messages are searched, so these "
        "would likely come back as not found. Leave these 4 out and search Search all 6 as typed"
    )
    assert _box(page) == TYPED and _toast(page) == ""
    # what the examiner is asked is the page's one solid button
    assert re.findall(r"class='primary'[^>]*>([^<]+)<", page) == ["Leave these 4 out and search"]


def _shown(page: str) -> dict[str, str]:
    """What the browser sends back with the form as it stands: the lines it showed."""
    return {"odd": re.search(r"name='odd' value='([^']*)'", page)[1]}


def test_the_lines_shown_are_left_out_on_request(app, conn) -> None:
    _add(app, TYPED)
    r = _add(app, TYPED, go="leave", **_shown(_get(app)))
    (ex,) = load_exhibits(conn)
    assert ex.text == FOUR and unquote(r.header("Location")).endswith(ex.id)
    page = _get(app, "/exhibit", id=ex.id)
    assert _toast(page) == "Added Exhibit 4 without 4 lines. Found 2 of its 2 messages."


def test_parts_with_an_empty_line_between_them_are_called_parts(app, conn) -> None:
    text = "Petrov\n8:03 PM\n\nneed 2 more\nby friday\n\n5551234\n8:09 PM\n\nfriday hard. saturday"
    _add(app, text, split="block")
    _add(app, text, split="block", go="leave", **_shown(_get(app)))
    (ex,) = load_exhibits(conn)
    assert len(load_excerpts(conn, ex.id)) == 2
    page = _get(app, "/exhibit", id=ex.id)
    assert _toast(page) == "Added Exhibit 4 without 2 parts. Found 2 of its 2 messages."
    _add(app, text, "Exhibit 5", split="block", go="typed")
    assert "2 parts hold only a name, a time or one word" in _rows(_get(app))["Exhibit 5"]


def test_everything_is_searched_as_typed_on_request(app, conn) -> None:
    _add(app, TYPED)
    _add(app, TYPED, go="typed", **_shown(_get(app)))
    (ex,) = load_exhibits(conn)
    assert ex.text == TYPED
    assert _box(_get(app)) == ""


def test_a_line_that_was_not_shown_is_never_left_out(app, conn) -> None:
    _add(app, TYPED)
    seen = _shown(_get(app))
    more = f"{TYPED}\nReyes, 9:15 PM\nok then"
    _add(app, more, go="leave", **seen)  # typed in after the note was drawn
    assert load_exhibits(conn) == []
    page = _get(app)
    assert _strips(page) == ["Not saved yet: 5 of your 8 lines do not look like messages."]
    _add(app, more, go="leave", **_shown(page))
    assert load_exhibits(conn)[0].text == f"{FOUR}\nok then"


def test_leaving_lines_out_keeps_the_way_on_that_was_chosen_first(app, conn) -> None:
    _add(app)
    _add(app, TYPED, "Exhibit 5", go="another")
    page = _get(app)
    assert "name='then' value='another'" in page
    r = _add(app, TYPED, "Exhibit 5", go="leave", then="another", **_shown(page))
    assert r.header("Location") == "/exhibits"
    assert (
        _toast(_get(app)) == "Added Exhibit 5 without 4 lines. Found 2 of its 2 messages. Open it"
    )


@pytest.mark.parametrize(
    ("text", "split", "strip", "note"),
    [
        (
            "Petrov, 3/12/2026 8:03 PM\nneed 2 more by friday",
            "line",
            "1 of your 2 lines does not look like a message.",
            "1 of these 2 lines does not look like a message. Petrov, 3/12/2026 8:03 PM looks like "
            "who sent a message and when. Only the words of messages are searched, so it would "
            "likely come back as not found. Leave it out and search Search both as typed",
        ),
        (
            "8:03 PM",
            "line",
            "your one line does not look like a message.",
            "This line does not look like a message. 8:03 PM looks like when a message was sent. "
            "Only the words of messages are searched, so it would likely come back as not found. "
            "Search it as typed",
        ),
        (
            "Petrov\n8:03 PM",
            "line",
            "neither of your 2 lines looks like a message.",
            "Neither of these 2 lines looks like a message. Petrov and 8:03 PM look like who sent "
            "a message and when. Only the words of messages are searched, so these would likely "
            "come back as not found. Search both as typed",
        ),
        (
            "Petrov, 8:03 PM\n\nneed 2 more\nby friday\n\n5551234\n8:09 PM\n\nfriday hard",
            "block",
            "2 of your 4 parts do not look like messages.",
            "2 of these 4 parts do not look like messages. Petrov, 8:03 PM; and 5551234 8:09 PM "
            "look like who sent a message and when. Only the words of messages are searched, so "
            "these would likely come back as not found. Leave these 2 out and search Search all 4 "
            "as typed",
        ),
    ],
)
def test_the_note_is_right_for_one_two_and_all(
    app, text: str, split: str, strip: str, note: str
) -> None:
    _add(app, text, split=split)
    page = _get(app)
    assert _strips(page) == [f"Not saved yet: {strip}"]
    said = _said(page.split("<div class='exb-note'", 1)[1].split(">", 1)[1].split("<textarea")[0])
    assert said == note


def test_many_lines_are_named_in_a_fold(app) -> None:
    text = "\n".join(f"Petrov, 8:0{i} PM\nneed {i} more by friday" for i in range(9))
    _add(app, text)
    page = _get(app)
    assert "Petrov, 8:05 PM; and 3 more look like who sent" in _said(page)
    fold = page.split("Show all 9", 1)[1].split("</details>", 1)[0]
    assert all(f"Petrov, 8:0{i} PM" in fold for i in range(9))


# Texts as people type them from a printed exhibit, and texts people send. The rule may miss one
# of the first kind: such a line is set aside when the exhibit is counted, or comes back as not
# found. It must seldom ask about the second.
PRINTED = [
    TYPED,
    "Petrov, 8:03 PM\nneed 2 more by friday\nReyes, 8:09 PM\nfriday hard. saturday",
    "Petrov, 3/12/2026 8:03 PM\nneed 2 more by friday",
    "John Smith\n8:03 PM\nneed 2 more by friday\nJane McDoe\n8:09 PM\nfriday hard. saturday",
    "John Smith 8:03 PM\nneed 2 more by friday\nJane Doe 8:09 PM\nfriday hard. saturday",
    "From: Petrov\nTo: Reyes\n03/12/2026 20:03:11 (UTC-4)\nneed 2 more by friday",
    "Thursday, March 12, 2026\nneed 2 more by friday\nfriday hard. saturday",
    "Thu, Mar 12 at 8:03 PM\nneed 2 more by friday\nfriday hard. saturday",
    "8:03 PM\nneed 2 more by friday\n8:09 PM\nfriday hard. saturday",
    "need 2 more by friday\n8:03 PM\nfriday hard. saturday\n8:09 PM",
    "Petrov\nneed 2 more by friday\nReyes\nfriday hard. saturday",
    "Petrov\nneed 2 more\nfriday\nok\nReyes\nsaturday\nsure\ndone",
    "petrov\nneed 2 more by friday\npetrov\nfriday hard. saturday",
    "+1 (212) 555-0142\nneed 2 more by friday\n+1 (212) 555-0142\nfriday hard. saturday",
    "[3/12/26, 8:03:11 PM] Petrov\nneed 2 more\n[3/12/26, 8:09:40 PM] Reyes\nfriday hard",
    "3/12/2026 8:03:11 PM(UTC-4)\nneed 2 more\n3/12/2026 8:09:40 PM(UTC-4)\nfriday hard",
    "2026-03-12 20:03:11\nneed 2 more by friday",
]
SENT = [
    FOUR,
    SEVEN,
    "what time\n8:30\nok see u then",
    "what time are we meeting\n8pm\nok",
    "what time are we meeting\n8:00 PM\nok",
    "u free\nwhen\n7:00 PM\ncant\n8:30 PM\nok\nbring it",
    "friday 8:30\nok",
    "Friday\nSaturday\nok",
    "march 12\nthe 14th\nok",
    "Petrov said 8:03 PM\nneed 2 more by friday",
    "call Reyes\nat 8:30 PM\nok",
    "sorry\nrunning late\n8:45",
    "who told you\nPetrov\nsays who",
    "who told you\nPetrov",
    "who is coming\nAlex\nMarc\nreyes too",
    "where r u\nHome\nOk\nMom\nwhat",
    "who is it\nMom\noh ok",
    "Jenna\nare you up\nhello",
    "call this\n5551234",
    "+1 212 555 0142",
    "2500\n3000\nok 2750",
    "4471\nthats the gate code",
    "118 Mercer\nwhen\n7:15",
    "Happy New Year\n12:00",
    "Happy Birthday\nthx\n8:03 PM works",
    "ok\nyes\nno",
    "ok",
    "привет\nкогда\n20:30\nок",
    "... !!",
    "",
]


@pytest.mark.parametrize("text", PRINTED)
def test_names_and_times_typed_from_an_exhibit_are_noticed(conn, text: str) -> None:
    odd = X.not_messages(conn, text, ExcerptSplit.LINE)
    assert odd
    left = X.without(text, odd)  # and nothing a person said is among them
    assert "need 2 more" in left and not re.search(r"\d:\d\d|petrov|reyes|smith", left, re.I)


@pytest.mark.parametrize("text", SENT)
def test_short_messages_people_send_are_not_asked_about(conn, text: str) -> None:
    assert X.not_messages(conn, text, ExcerptSplit.LINE) == []


def test_a_name_and_time_over_each_message_are_no_line_of_their_own(conn) -> None:
    """With an empty line between messages, the search reads past what is printed over one."""
    text = "Petrov 8:03 PM\nneed 2 more by friday\n\n5551234 8:09 PM\nfriday hard. saturday"
    assert X.not_messages(conn, text, ExcerptSplit.BLOCK) == []


# ---------------------------------------------------------------- on a phone, while an audit runs


def test_the_way_to_the_form_and_its_errors(app) -> None:
    _add(app)
    page = _get(app)
    assert "href='#add'" in page and "<section class='k-card exb-form stay' id='add'" in page
    assert page.count("<h1>") == 1
    for field in ("x-name", "x-text", "x-cite"):
        assert f"for='{field}'" in page and f"id='{field}'" in page


def test_an_exhibit_can_be_added_while_an_audit_runs(app, conn) -> None:
    from core.casework.jobs import Job

    app.jobs.current = Job("audit", app.case.db, done=5, total=23)
    assert "The audit is running: 5 of 23 claims finished." in _said(_get(app))
    _add(app)
    assert _labels(conn) == ["Exhibit 4"]
