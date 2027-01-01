"""The report's exhibits read whole (eval/fidelity/read_exhibits.py, case_exhibits.py).

The case is the synthetic case01 with exhibits pasted into it; its other pages are held in
test_fidelity_reader.py. The counts here are the tracer's own, compared with the app's page.
"""

from __future__ import annotations

import re
import shutil
from collections import Counter
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

import pytest

from core import pipeline
from core.contracts import ExcerptSplit
from core.db import connect
from core.restore.store import add_exhibit
from core.restore.view import context_view
from eval import run_pipeline
from eval.fidelity import read_overview, signs
from eval.fidelity import trace_citations as tc
from eval.fidelity.listed_names import ListedNames
from eval.fidelity.read_words import PageReader
from eval.pipeline_fakes import fake_components
from ui.app import App, Request

ZONES = {"item1": "America/New_York", "item2": "America/New_York"}
HOST = {"host": "127.0.0.1:8765"}
NOWHERE = "Meet me behind the lighthouse with the tartan suitcase"


def _reworded(a: str, b: str) -> str:
    """Two messages' words with other marks between them, the second after an unknown label."""
    return f"{a.replace(' ', ', ', 1)}\nThe tall one - {b.replace(' ', ', ', 1)}"


def _bodies(db: Path) -> list[str]:
    """Messages of several words that no other message repeats or contains."""
    conn = connect(db)
    held = [b for (b,) in conn.execute("SELECT body FROM messages WHERE body IS NOT NULL")]
    conn.close()
    plain = [b for b in held if re.fullmatch(r"[A-Za-z][A-Za-z ,']{25,80}[.?]?", b)]
    return [b for b in plain if sum(b in x for x in held) == 1]


@pytest.fixture(scope="module")
def audited(tmp_path_factory) -> Path:
    """case01 after its audit, with no exhibit yet."""
    db = tmp_path_factory.mktemp("audited") / "case01.db"
    run_pipeline.build_case("case01", db).close()
    conn = connect(db)
    pipeline.run_audit(conn, fake_components(accept=False))
    conn.close()
    return db


@pytest.fixture(scope="module")
def case(audited, tmp_path_factory) -> tuple[PageReader, dict[str, str], list[str]]:
    a, b, c = _bodies(audited)[:3]
    pasted = [
        ("Exhibit A", f"Marcus:\n{a}\n8:14 PM\n{NOWHERE}\n{b.upper()}", ExcerptSplit.LINE),
        ("Exhibit C", _reworded(a, b), ExcerptSplit.LINE),
        ("Deleted messages", f"{c} 8:03 PM\n{NOWHERE}", ExcerptSplit.LINE),
        ("Exhibit B", f"{c}\n\n{a[: a.rindex(' ')]}", ExcerptSplit.BLOCK),
    ]
    db = tmp_path_factory.mktemp("exhibits") / "case01.db"
    r, pages = _drawn(audited, db, pasted, "[exhibit name 1]: 1)")
    return r, pages, [a, b, c]


def _drawn(
    audited: Path, db: Path, pasted: list, says: str = ""
) -> tuple[PageReader, dict[str, str]]:
    """The case with these exhibits pasted into it, and its pages; the report says this, before
    its names are read."""
    shutil.copy(audited, db)
    conn = connect(db)
    for k, (label, text, split) in enumerate(pasted):
        at = datetime(2026, 12, 25, 0, k, tzinfo=UTC)
        add_exhibit(conn, label, text, split, "expert:Test Expert", clock=lambda at=at: at)
    conn.commit()
    conn.close()
    app = App(str(db), expert="Test Expert", port=8765)
    # the report itself, the page of the document's quotes, and the Case page
    pages = {
        f"{x}.html": app.handle(Request("GET", path, {}, dict(HOST))).text
        for x, path in (("report", "/report/read"), ("selection", "/selection"), ("home", "/"))
    }
    assert says in pages["report.html"]
    names = ListedNames(db)
    pages = {name: names.read(page) for name, page in pages.items()}
    r = tc.page_reader(db, ZONES)
    assert r is not None
    return r, pages


def _faults(r: PageReader, name: str, page: str) -> Counter:
    found = r.read(name.removesuffix(".html"), name, page, None)
    return Counter((f.kind, f.shown, f.should) for f in found)


AUDIT = "the report's Selection audit"


def _new(case, name: str, old: str, new: str) -> Counter:
    """The faults a page has after one change that it did not have before."""
    r, pages, _ = case
    name, after = ("report.html", "Selection audit</h2>") if name == AUDIT else (name, "")
    page = pages[name]
    at = page.index(old, page.index(after))
    changed = page[:at] + new + page[at + len(old) :]
    return _faults(r, name, changed) - _faults(r, name, page)


def _box(page: str) -> str:
    return page[page.index("<div class='exhibit'") : page.index("Exhibit B")]


def test_the_exhibits_as_the_app_draws_them_give_no_fault(case):
    r, pages, _ = case
    for name, page in pages.items():
        about = [f for f in _faults(r, name, page) if "xhibit" in f[1] + f[2] or NOWHERE in f[1]]
        assert not about, name


def test_the_count_is_worked_out_again(case):
    r, pages, _ = case
    said = [r.exhibits.sentence(ex) for ex in r.exhibits.all]
    assert "2 of 3 quoted messages found" in said[0]
    assert said[1] == (
        "0 of 2 quoted messages found in the extraction. For 2 more, a message holds the same words"
        " with different punctuation; they are not counted as found."
    )
    assert "2 of 2 quoted messages found" in said[3]
    assert all(s in pages["report.html"] for s in said)


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ("2 of 3 quoted messages found", "3 of 3 quoted messages found"),
        ("Pasted by ", "Pasted for "),
        (NOWHERE, "Meet me"),
        ("Not found in the messages searched.", "Never sent."),
        ("The exhibit quotes only part of this message.", ""),
        ("Exact match: character for character.", "Tolerant match."),
        ("differ in: letter case", "differ in: spacing"),
        (", not counted</h4>", "</h4>"),
    ],
)
def test_a_wrong_line_of_an_exhibit_is_a_fault(case, old, new):
    assert _new(case, "report.html", old, new)


def test_a_line_left_out_or_added_is_a_fault(case):
    box = _box(case[1]["report.html"])
    lines = re.findall(r"<(?:p|h4|blockquote)\b[^>]*>.*?</(?:p|h4|blockquote)>", box, re.S)
    assert len(lines) > 10
    for line in dict.fromkeys(lines):
        assert _new(case, "report.html", line, ""), line
        assert _new(case, "report.html", line, line + "<p>And more.</p>"), line


def test_a_mark_on_other_words_is_a_fault(case):
    mark = re.search(r"<mark>(.*?)</mark>", _box(case[1]["report.html"]), re.S)
    assert mark is not None
    first, _, rest = mark[1].partition(" ")
    assert _new(case, "report.html", mark[0], f"{first} <mark>{rest}</mark>")


def test_the_draft_request_counts_what_was_not_found(case):
    said = "Exhibit A: 1 of 3 quoted messages not located"
    assert "Exhibit B:" not in case[1]["report.html"]
    assert _new(case, "report.html", said, said.replace("1 of 3", "2 of 3"))
    assert _new(case, "report.html", said, said.replace("Exhibit A", "Exhibit B"))


def test_a_line_with_other_marks_reads_the_same_in_all_three_places(case):
    """The exhibit's section, the draft request and the Selection audit: a line whose words are in
    a message with other punctuation is neither found nor said to be missing."""
    r, pages, _ = case
    ex = r.exhibits.all[1]
    assert [len(r.exhibits.reworded(p)) for p in ex.parts] == [1, 1]
    assert [r.exhibits.in_front(p) for p in ex.parts] == ["", "The tall one -"]
    both = "The same words with different punctuation are in 1 message"
    for name, old, new in (
        ("report.html", f"{both}, so this line is not counted as found.", "Not found."),
        ("report.html", "For 2 more, a message holds", "For 1 more, a message holds"),
        ("report.html", "1 quoted message is not listed as not located. The", "None is. The"),
        (
            "report.html",
            "(Exhibit C: 1; Deleted messages: 1)",
            "(Exhibit C: 1; Deleted messages: 2)",
        ),
        ("report.html", "2 quoted messages are not listed", "3 quoted messages are not listed"),
        ("report.html", "in front of the words was not compared", "in front was read"),
        (AUDIT, both, both.replace("1 message", "2 messages")),
    ):
        assert _new(case, name, old, new), old
    assert "- Exhibit C:" not in pages["report.html"]
    said = "Exhibit A: 1 of 3 quoted messages not located"
    more = f"{said}\n   - Exhibit C: 2 of 2 quoted messages not located"
    assert _new(case, "report.html", said, more)


def test_a_part_that_is_not_counted_is_said_in_the_draft_request_and_the_audit(case):
    """The number of parts, each exhibit's own, and the reason, on both pages."""
    note = (
        "[Before sending: 2 parts of the exhibits are not counted as quoted messages (Exhibit A: 2)"
    )
    beside = "Not counted as a quoted message: only a name, a time, or one word printed beside them"
    for name, old, new in (
        ("report.html", note, note.replace("A: 2", "B: 2")),
        ("report.html", note, note.replace("sending: 2 parts", "sending: 3 parts")),
        ("report.html", "If one is a message itself", "None is a message"),
        (AUDIT, beside, "Not looked up: only a name"),
        (AUDIT, f"{beside}.", f"{beside}. 1 message holds words from it."),
    ):
        assert _new(case, name, old, new), old


COUNTED = (
    "In the 6 exchanges those quotes come from, 4 messages are not quoted anywhere in the document,"
    " 2 of them between two quoted messages.",
    "The government document puts 40 sets of words in quotation marks, in 10 paragraphs. 7 are"
    " placed on a message; 5 not looked up (names, single words, redactions).",
)


@pytest.mark.parametrize("said", COUNTED)
def test_a_count_of_the_document_can_not_stand_in_an_exhibits_part(case, said):
    """The checks that count again what the document quotes do not read an exhibit's own part of
    the Selection audit, so a sentence of theirs is no fixed sentence anywhere in it."""
    name, page = "report.html", case[1]["report.html"]
    parts = [
        m.span()
        for m in re.finditer(r"<section class='sel-unit' id='sel-exh:.*?</section>", page, re.S)
    ]
    assert parts
    for a, b in parts:
        part = page[a:b]
        for end in ("</section>", "</article>", "</h3>"):
            if end in part:
                at = part.rindex(end) + (len(end) if end == "</h3>" else 0)
                more = part[:at] + f"<p>{said}</p>" + part[at:]
                assert _new(case, name, part, more), end


def test_an_exhibit_missing_from_the_page_is_a_fault(case):
    assert _new(case, "report.html", _box(case[1]["report.html"]), "")


def test_a_line_with_another_symbol_is_said_so_in_both_places(audited, tmp_path):
    """#389: a message with the same words but another symbol is not one with other punctuation."""
    a, b = _bodies(audited)[:2]
    text = f"{a} \N{THUMBS DOWN SIGN}\n{b.replace(' ', ', ', 1)}"
    drawn = _drawn(audited, tmp_path / "x.db", [("Exhibit A", text, ExcerptSplit.LINE)])
    here = (*drawn, [])
    for name in ("report.html", AUDIT):
        for how, other in (
            ("with other symbols or numbers are", "with different punctuation are"),
            ("with different punctuation are", "with other symbols or numbers are"),
        ):
            assert _new(here, name, f"The same words {how}", f"The same words {other}"), name
    said = _faults(here[0], "report.html", here[1]["report.html"])
    assert not [f for f in said if "xhibit" in f[1] + f[2]]


@pytest.fixture(scope="module")
def cited(audited, tmp_path_factory) -> tuple[PageReader, dict[str, str], list[str]]:
    """Two exhibits that show a message a claim cites, one with other marks between its words, and
    that record's page."""
    conn = connect(audited)
    plain = set(_bodies(audited))
    item, body = next(
        (i, b)
        for i, b in conn.execute(
            "SELECT e.id, m.body FROM evidence_items e JOIN messages m ON m.id = e.record_id"
            " ORDER BY e.id"
        )
        if b in plain
    )
    conn.close()
    pasted = [
        ("GX-4", f"{body}\n{NOWHERE}", ExcerptSplit.LINE),
        ("Two", body.replace(" ", ", ", 1), ExcerptSplit.LINE),
    ]
    db = tmp_path_factory.mktemp("cited") / "case01.db"
    r, pages = _drawn(audited, db, pasted)
    app = App(str(db), expert="Test Expert", port=8765)
    page = app.handle(Request("GET", "/evidence", {"id": item}, dict(HOST))).text
    pages["evidence_0001.html"] = ListedNames(db).read(page)
    return r, pages, [body]


def _read(r: PageReader, name: str, page: str) -> Counter:
    found = r.read(name.partition("_")[0].removesuffix(".html"), name, page, None)
    return Counter((f.kind, f.shown, f.should) for f in found)


@pytest.mark.parametrize("which", ["case", "cited"])
def test_quoted_messages_ends_with_what_each_exhibit_leaves_out(request, which):
    """More than three exhibits stand in one fold, fewer in a line each."""
    r, pages, _ = request.getfixturevalue(which)
    page = pages["selection.html"]
    assert ("<summary>4 exhibits, " in page) == (which == "case")
    # it has no words for a case made with stand-in parts, nor for a curated report
    said = [f for f in _read(r, "selection.html", page) if "stand-in" not in f[1]]
    assert not [f for f in said if f[0] != "unread text" and "curated report" not in f[2]]


def test_an_exhibit_that_leaves_out_no_message_found_around_it(audited, tmp_path):
    """A question and its answer, with nothing else sent within an hour of them."""
    text = "u around next week\nmaybe. busy w the shop"
    r, pages = _drawn(audited, tmp_path / "case01.db", [("GX-9", text, ExcerptSplit.LINE)])
    page, line = pages["selection.html"], "leaves out no message found around it</a>"
    assert line in page
    assert not [f for f in _read(r, "selection.html", page) if "GX-9" in f[1]]
    wrong = _read(r, "selection.html", page.replace(line, "leaves out 1 message</a>"))
    assert [f for f in wrong if "GX-9 leaves out 1 message" in f[1]]


@pytest.mark.parametrize(
    ("which", "said"),
    [("case", "4 added. Open it for"), ("cited", "GX-4: 1 of 2 messages found in the phones.")],
)
def test_the_case_page_counts_up_to_two_exhibits(request, which, said):
    r, pages, _ = request.getfixturevalue(which)
    row = re.search(r"<b>Exhibits</b><span class='f'>(.*?)</span><a ", pages["home.html"])
    assert row is not None
    want = read_overview._exhibits(r, many=False)
    assert want.startswith(said)
    assert re.sub(r"<[^>]*>", "", row[1]) == want


def test_a_record_names_the_exhibits_that_show_it(cited):
    """Beside the message and in the facts; the tag this case's file puts on it is not known."""
    r, pages, _ = cited
    found = _read(r, "evidence_0001.html", pages["evidence_0001.html"])
    facts = next(f for f in found if f[1].startswith("Phone "))
    tag = " Tagged in item1.xlsx by whoever made that report"
    assert ", and GX-4 May also be in exhibit Two" in facts[2]
    ends = [x.replace(tag, "").replace(" ,", ",")[-190:] for x in facts[1:]]
    assert ends[0] == ends[1]
    assert not [f for f in found if "xhibit" in f[1] + f[2] and f != facts]


@pytest.mark.parametrize(
    ("which", "name", "old", "new"),
    [
        ("case", "selection.html", "<summary>4 exhibits, ", "<summary>5 exhibits, "),
        ("case", "selection.html", " of them leaving out", " of them quoting"),
        ("cited", "selection.html", " leaves out ", " holds "),
        ("cited", "selection.html", "is not tied to one message", "is not found"),
        ("cited", "selection.html", "href='/exhibit?id=", "href='/exhibit?id=exh:none"),
        ("cited", "evidence_0001.html", "href='/exhibit?id=", "href='/exhibit?id=exh:none"),
        ("cited", "evidence_0001.html", ">May be in ", ">In "),
    ],
)
def test_a_wrong_line_on_an_app_page_is_a_fault(request, which, name, old, new):
    r, pages, _ = request.getfixturevalue(which)
    page = pages[name]
    assert old in page, old
    assert _read(r, name, page.replace(old, new, 1)) - _read(r, name, page)


# ---------------------------------------------------------------- a record of two texts (#398)

OTHER = "Bring the blue bag instead"


@pytest.fixture(scope="module")
def two(audited, tmp_path_factory) -> tuple[PageReader, dict[str, str], str]:
    """A message a claim cites, whose record writes a second text: an exhibit quotes all of the
    first text, part of the second, and words of both."""
    folder = tmp_path_factory.mktemp("two")
    db, sql = folder / "made.db", "SELECT id, body FROM messages WHERE bookmarked IS NOT 1"
    conn = connect(audited)
    cited = {i for (i,) in conn.execute("SELECT record_id FROM evidence_items")}
    held = [(i, b) for i, b in conn.execute(sql) if i in cited and len(b.split()) > 3]
    mid, body = held[0]
    conn.close()
    conn = run_pipeline.build_case("case01", db)
    conn.execute("UPDATE messages SET body = ? WHERE id = ?", (f"{body}\n‖\n{OTHER}", mid))
    pipeline.run_audit(conn, fake_components(accept=False))
    conn.commit()
    item, claim = conn.execute(
        "SELECT e.id, a.claim_id FROM evidence_items e JOIN assumptions a ON a.id = e.assumption_id"
        " WHERE e.record_id = ? ORDER BY 1",
        (mid,),
    ).fetchone()
    conn.close()
    text = f"{body}\n{OTHER.rsplit(' ', 1)[0]}\n{body.rsplit(' ', 1)[-1]} {OTHER}"
    r, pages = _drawn(db, folder / "case01.db", [("GX-9", text, ExcerptSplit.LINE)])
    app = App(str(folder / "case01.db"), expert="Test Expert", port=8765)
    asked = (("evidence_0001", "/evidence", item), (f"claim_{claim}", "/claim", claim))
    for name, path, i in asked:
        page = app.handle(Request("GET", path, {"id": i}, dict(HOST))).text
        pages[f"{name}.html"] = ListedNames(folder / "case01.db").read(page)
    return r, pages, mid


def test_a_record_of_two_texts_is_said_so_wherever_it_is_quoted(two):
    r, pages, mid = two
    ex = r.exhibits.all[0]
    assert [bool(p.matches) for p in ex.parts] == [True, True, False]
    lines = {
        "claim": ["This record holds two different texts, apart by a line with ‖"],
        "evidence": ["the words quoted may be in only one of them."],
        "report": ["The exhibit quotes one of them.", " This exhibit quotes holds two different"],
    }
    for name, page in pages.items():
        for said in lines.get(kind := re.split(r"[_.]", name)[0], ()):
            claim = name.removesuffix(".html").partition("_")[2] if kind == "claim" else None

            def faults(text: str, kind=kind, name=name, claim=claim) -> Counter:
                return Counter((f.shown, f.should) for f in r.read(kind, name, text, claim))

            assert said in page, name
            now = faults(page)
            assert faults(page.replace(said, "", 1)) - now, said
            # a row of the report's evidence tables fails on this case's stand-in reviewer alone
            about = [f for f in now if "‖" in f[0] + f[1] and "stand_in" not in f[0] + f[1]]
            assert not [f for f in about if "'Evidence', 'Stance'" not in f[1]], name
    item = next(i for i in r.words.items.values() if i.record == mid)
    assert r.beside(item).startswith(lines["claim"][0])


def test_words_of_two_texts_are_no_quote_of_either():
    both = "his boat is in\n‖\nBring $20 for it"
    assert signs.holds(both, "boat is in") and signs.holds(both, "bring $20")
    assert not signs.holds(both, "is in bring")
    assert signs.same_signs(both, "bring $20") and not signs.same_signs(both, "in Bring $20")
    assert [signs.text_of(both, [x]) for x in ((4, 8), (17, 22), (4, 22))] == [
        (0, 14),
        (17, 33),
        (0, 0),
    ]


# ---------------------------------------------------------------- the last review before v6


def _changed(audited: Path, db: Path, pasted: list, *sql: tuple) -> tuple[PageReader, str]:
    """The report of a case whose rows were changed after its exhibits were pasted."""
    _drawn(audited, db, pasted)
    conn = connect(db)
    conn.execute("PRAGMA foreign_keys = OFF")
    for x in sql:
        conn.execute(*x)
    conn.commit()
    conn.close()
    app = App(str(db), expert="Test Expert", port=8765)
    page = app.handle(Request("GET", "/report/read", {}, dict(HOST))).text
    r = tc.page_reader(db, ZONES)
    assert r is not None
    return r, ListedNames(db).read(page)


def _about(faults: Counter, *said: str) -> list[tuple[str, str, str]]:
    return [f for f in faults if any(x in f[1] + f[2] for x in said)]


@pytest.mark.parametrize(
    ("sql", "why"),
    [
        ("DELETE FROM exhibit_excerpts WHERE seq = 3", "2 parts stored that are not the 3"),
        (
            "UPDATE exhibit_excerpts SET text = replace(text, 'lighthouse', 'greenhouse')",
            "3 parts stored that are not the 3",
        ),
    ],
)
def test_a_part_that_the_pasted_text_does_not_say_is_a_fault(audited, tmp_path, sql, why):
    a, b = _bodies(audited)[:2]
    pasted = [("GX-1", f"{a}\n{b}\n{NOWHERE}", ExcerptSplit.LINE)]
    r, page = _changed(audited, tmp_path / "a.db", pasted)
    assert not _about(_faults(r, "report.html", page), "GX-1")
    r, page = _changed(audited, tmp_path / "b.db", pasted, (sql,))
    assert _about(_faults(r, "report.html", page), why)


def test_an_exhibit_is_split_again_as_it_was_pasted(case):
    x = case[0].exhibits
    assert {ex.split for ex in x.all} == {"line", "block"}
    for ex in x.all:
        assert x.changed(ex) == ""
        assert "SHA-256" in x.changed(replace(ex, text=ex.text + " "))


def test_an_exhibits_line_in_the_audit_stands_there_once(case):
    r, pages, _ = case
    for line in r.quotes.placed:
        items = re.findall(r"<li>(?:(?!</li>).)*</li>", pages["report.html"], re.S)
        item = next(x for x in items if re.sub(r"<[^>]*>", "", x) == line)
        assert _about(_new(case, "report.html", item, ""), f"{line} (0 of 1)")
        assert _about(_new(case, "report.html", item, item * 2), f"{line} (2 of 1)")


def test_an_exhibit_searched_in_a_file_no_longer_in_the_case_is_read(audited, tmp_path):
    """What was searched then is printed, also of words found in too many messages to show."""
    a = _bodies(audited)[0]
    pasted = [("GX-1", f"{NOWHERE}\nu around\n{a}\ncan u\nsee u\npick me", ExcerptSplit.LINE)]
    add = "UPDATE exhibit_excerpts SET source_ids_json = json_insert(source_ids_json, '$[#]', 'x')"
    old = "UPDATE exhibit_excerpts SET searched = 'Searched as it was then.'"
    r, page = _changed(audited, tmp_path / "a.db", pasted, (add,), (old,))
    assert "Sources were imported or removed" in page
    assert "messages holding it are shown" in page
    found = _faults(r, "report.html", page)
    assert not _about(found, "Searched as it was then", "Searched the text of", "GX-1")


@pytest.mark.parametrize(
    "sql",
    [
        "UPDATE exhibits SET label = 'GX-9'",
        "UPDATE exhibits SET added_by = 'expert:Someone Else'",
        "UPDATE exhibits SET added_at_utc = '2020-01-01T00:00:00Z'",
    ],
)
def test_an_exhibit_that_is_not_the_one_the_log_says_was_pasted_is_a_fault(audited, tmp_path, sql):
    pasted = [("GX-1", _bodies(audited)[0], ExcerptSplit.LINE)]
    r, page = _changed(audited, tmp_path / "a.db", pasted, (sql,))
    assert _about(_faults(r, "report.html", page), "not what the log says was pasted")


def test_what_a_search_covered_is_counted_again_when_its_files_are_still_there(audited, tmp_path):
    """Due again because a file was added: the files it did read have not changed."""
    old = "UPDATE exhibit_excerpts SET searched = replace(searched, 'text of ', 'text of 9')"
    new = "UPDATE exhibit_excerpts SET source_ids_json = json_remove(source_ids_json, '$[0]')"
    pasted = [("GX-1", NOWHERE, ExcerptSplit.LINE)]
    r, page = _changed(audited, tmp_path / "a.db", pasted, (new,), (old,))
    assert "Sources were imported or removed" in page
    assert _about(_faults(r, "report.html", page), "Searched the text of 9")


def test_a_character_nobody_sees_inside_a_word_hides_no_match(audited, tmp_path):
    a = _bodies(audited)[0]
    db = tmp_path / "hidden.db"
    shutil.copy(audited, db)
    conn = connect(db)
    conn.execute("UPDATE messages SET body = ? WHERE body = ?", (f"{a[:3]}\u200b{a[3:]}", a))
    conn.commit()
    conn.close()
    r, pages = _drawn(db, tmp_path / "x.db", [("GX-1", a, ExcerptSplit.LINE)])
    assert "1 of 1 quoted message found" in pages["report.html"]
    assert not _about(_faults(r, "report.html", pages["report.html"]), "GX-1")


def test_a_label_before_quotation_marks_is_named_with_the_first_mark(audited, tmp_path):
    a = _bodies(audited)[0].rstrip(".?")
    text = f'The tall one - "{a.replace(" ", ", ", 1)}"'
    drawn = _drawn(audited, tmp_path / "x.db", [("GX-1", text, ExcerptSplit.LINE)])
    r, pages = drawn
    assert r.exhibits.in_front(r.exhibits.all[0].parts[0]) == 'The tall one - "'
    assert "in front of the words was not compared" in pages["report.html"]
    assert not _about(_faults(r, "report.html", pages["report.html"]), "The tall one")


def test_messages_of_one_second_in_a_related_conversation_are_read_in_the_pages_order(
    audited, tmp_path
):
    """The page has them by id, and a conversation of its own by their places in the file."""
    conn = connect(audited)
    held = [b for (b,) in conn.execute("SELECT body FROM messages")]
    many = "SELECT id FROM messages WHERE thread_id = ? AND ts_utc IS NOT NULL ORDER BY id LIMIT 2"
    for i, body, at in conn.execute("SELECT id, body, ts_utc FROM messages ORDER BY id").fetchall():
        long = len(body.split()) > 5 and sum(body in b for b in held) < 4
        related = context_view(conn, i).related if long and at else ()
        pairs = [[x for (x,) in conn.execute(many, (o.thread.id,))] for o in related]
        if pair := next((x for x in pairs if len(x) == 2), None):
            break
    else:
        raise AssertionError("no related conversation in the case")
    conn.close()
    move = "UPDATE messages SET ts_utc = ?, locator = ? WHERE id = ?"
    moved = [(move, (at, f"Chats!{n}", x)) for n, x in zip((1000, 999), pair, strict=True)]
    r, page = _changed(audited, tmp_path / "a.db", [("GX-1", body, ExcerptSplit.LINE)], *moved)
    there = page.index("Related threads between")
    assert page.index("Chats!1000", there) < page.index("Chats!999", there)
    said = r.read("report", "report.html", page, None)
    cells = [(f.shown, f.should) for f in said if f.where.endswith("td.mono")]
    assert not [(x, y) for x, y in cells if re.fullmatch(r"item\d \S+", y)]


def test_people_two_conversations_share_are_named_in_the_order_of_their_names(case):
    from eval.fidelity.read_exhibits import _shared

    r = case[0]
    a, b = list(r.facts.people)[:2]
    was = dict(r.facts.people)
    try:
        r.facts.people.update({min(a, b): "Zed Petrov", max(a, b): "Marcus Reyes"})
        both = {f"person:{a}", f"person:{b}", "tel:1555"}
        assert _shared(r, both) == ["Marcus Reyes", "Zed Petrov", "1555"]
    finally:
        r.facts.people.update(was)


def test_a_message_carried_inside_another_says_so_beside_an_exhibit(audited, tmp_path):
    a = _bodies(audited)[0]
    conn = connect(audited)
    (mid, place) = conn.execute("SELECT id, locator FROM messages WHERE body = ?", (a,)).fetchone()
    conn.close()
    inside = ("UPDATE messages SET locator = ? WHERE id = ?", (f"{place}/Embedded[1]", mid))
    match = (
        "UPDATE exhibit_matches SET locator = ? WHERE record_id = ?",
        (f"{place}/Embedded[1]", mid),
    )
    pasted = [("GX-1", a, ExcerptSplit.LINE)]
    r, page = _changed(audited, tmp_path / "a.db", pasted, inside, match)
    said = "Copy carried inside the message at"
    assert said in page[page.index("<div class='exhibit'") :]
    assert not _about(_faults(r, "report.html", page), said)


def test_a_copy_whose_record_writes_a_second_text_is_one_message_left_out(audited):
    r = tc.page_reader(audited, ZONES)
    assert r is not None
    k = r.quotes.counts
    x, y = next(
        (x, y)
        for x in k.messages
        for y in k.messages
        if x.source < y.source and x.text == y.text and x.at and x.at == y.at
    )
    every = [{"run": [x.id, y.id], "picked": [], "left": [x.id, y.id], "between": []}]
    assert k.totals(every)["left"] == 1
    k.recs[y.id] = replace(y, text=f"{y.text}\n‖\n{OTHER}")
    k.flat[y.id] = " ".join(k.recs[y.id].text.split())
    assert k.totals(every)["left"] == 1


# ---------------------------------------------------------------- a number cut short

SHORT = [  # what a line quotes, what the message says, and how it holds the line, "" for not
    ("grab 2", "grab 2.5 kilos", "near"),
    ("bring me 1", "bring me 1,500", "near"),
    ("be here at 5", "be here at 5:30", "near"),
    ("he took 50", "he took 50 % of it", "near"),
    ("500 to the lot", "bring $500 to the lot", "near"),
    ("he will pay 500", "he will pay 500€ now", "near"),
    ("5 now ok", "\u20135 now ok", "near"),
    ("grab 2", "grab 2. ok", "exact"),
    ("grab 2", "grab 2.5, no: grab 2", "exact"),
    ("$500 to the lot", "bring $500 to the lot", "exact"),
    ("GRAB 2.5", "grab 2.5 kilos", "tolerant"),
    ("6 pm ok yes", "5-6 pm ok yes", "near"),
    ("it cost 5 8:14 PM", "it cost 5 then -5 it cost 5", "exact"),
    ("cost 5 now 8:14 PM", "cost 5 now or -cost 5 now", "exact"),
    ("5 now ok 8:14 PM", "5 now ok then -5 now ok", ""),
]


def _saying(audited: Path, db: Path, texts: list[str]) -> Path:
    """The case with these words as the text of its first messages."""
    shutil.copy(audited, db)
    conn = connect(db)
    ids = [i for (i,) in conn.execute("SELECT id FROM messages ORDER BY id LIMIT ?", (len(texts),))]
    for i, text in zip(ids, texts, strict=True):
        conn.execute("UPDATE messages SET body = ? WHERE id = ?", (text, i))
    conn.commit()
    conn.close()
    return db


@pytest.mark.parametrize(("quoted", "said", "how"), SHORT)
def test_a_number_cut_short_is_read_as_the_app_reads_it(audited, tmp_path, quoted, said, how):
    db = _saying(audited, tmp_path / "said.db", [said])
    r, pages = _drawn(db, tmp_path / "x.db", [("Exhibit A", quoted, ExcerptSplit.LINE)])
    (p,) = r.exhibits.all[0].parts
    held = r.exhibits.held(p.text)[0]
    assert list(held.values()) == [how] * bool(how)
    assert bool(p.matches) == (how in ("exact", "tolerant"))
    for name, page in pages.items():
        assert not [f for f in _faults(r, name, page) if "xhibit" in f[1] + f[2]], name


def test_the_messages_with_another_number_are_listed_and_counted(audited, tmp_path):
    said = [f"bring $500 to the lot {w}" for w in ("today", "now", "at once", "please")]
    db = _saying(audited, tmp_path / "said.db", said)
    drawn = _drawn(db, tmp_path / "x.db", [("Exhibit A", "500 to the lot", ExcerptSplit.LINE)])
    here = (*drawn, [])
    page = drawn[1]["report.html"]
    line = "with other symbols or numbers are in 4 messages. Check this line against the exhibit."
    assert line in page and "<li>1 more.</li>" in page
    assert not [f for f in _faults(drawn[0], "report.html", page) if "500 to the lot" in f[1]]
    for old, new in (
        (line, line.replace("4 messages", "3 messages")),
        (line, line.replace("Check this line against the exhibit.", "")),
        (line, line.replace("other symbols or numbers", "different punctuation")),
        ("<li>1 more.</li>", "<li>2 more.</li>"),
        ("lot today</span></span></li>", "lot tonight</span></span></li>"),
    ):
        assert _new(here, "report.html", old, new), new


def test_a_line_in_front_is_said_beside_a_message_with_another_number(audited, tmp_path):
    """Words after an unknown label, in a message with another amount: the report says what it did
    not compare, and the draft request, which lists the line as not located, says nothing of it."""
    db = _saying(audited, tmp_path / "said.db", ["bring $500 to the lot"])
    line = "The tall one - bring \u20ac500 to the lot"
    here = (*_drawn(db, tmp_path / "x.db", [("Exhibit A", line, ExcerptSplit.LINE)]), [])
    r, pages, _ = here
    (p,) = r.exhibits.all[0].parts
    assert (r.exhibits.other_signs(p), r.exhibits.in_front(p)) != ([], "")
    assert not [f for f in _faults(r, "report.html", pages["report.html"]) if "The tall" in f[1]]
    said = "in front of the words was not compared"
    assert _new(here, "report.html", said, "in front of the words was compared")


def test_a_documents_quote_with_another_number_after_its_label(audited, tmp_path):
    db = tmp_path / "said.db"
    _saying(audited, db, ["$500 to the lot", "ok then"])
    conn = connect(db)
    said = ('saved\nin Item 1 as "Alex"', 'said "Petrov: 500 to the lot"')
    conn.execute("UPDATE govdoc_paragraphs SET text = replace(text, ?, ?)", said)
    conn.commit()
    conn.close()
    for body, state in (
        ("ok then", ", with other symbols or numbers."),
        ("500 to the lot", ", 1 with other symbols or numbers."),
        ("\u20ac500 to the lot", ", all with other symbols or numbers."),
        ("Petrov, 500, to the lot", "all its words, with other punctuation, in 1, and only"),
        # a whole line with another number: "$500 to the lot" is then not marked for its last words
        ("Petrov $500 to the lot", "The phone has other symbols or numbers"),
    ):
        conn = connect(db)
        ids = [i for (i,) in conn.execute("SELECT id FROM messages ORDER BY id LIMIT 2")]
        conn.execute("UPDATE messages SET body = ? WHERE id = ?", (body, ids[1]))
        conn.commit()
        conn.close()
        here = (*_drawn(db, tmp_path / "x.db", []), [])
        page = here[1]["selection.html"]
        assert not [f for f in _faults(here[0], "selection.html", page) if "dash" in f[1] + f[2]]
        assert _new(here, "selection.html", state, ".")
