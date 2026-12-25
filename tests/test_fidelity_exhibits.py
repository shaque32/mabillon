"""The report's exhibits read whole (eval/fidelity/read_exhibits.py, case_exhibits.py).

The case is the synthetic case01 with exhibits pasted into it; its other pages are held in
test_fidelity_reader.py. The counts here are the tracer's own, compared with the app's page.
"""

from __future__ import annotations

import re
import shutil
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

import pytest

from core import pipeline
from core.contracts import ExcerptSplit
from core.db import connect
from core.restore.store import add_exhibit
from eval import run_pipeline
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
    pages = {
        f"{x}.html": app.handle(Request("GET", f"/{x}", {}, dict(HOST))).text
        for x in ("report", "selection")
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


def _new(case, name: str, old: str, new: str) -> Counter:
    """The faults a page has after one change that it did not have before."""
    r, pages, _ = case
    page = pages[name]
    assert old in page, old
    return _faults(r, name, page.replace(old, new, 1)) - _faults(r, name, page)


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
        ("selection.html", both, both.replace("1 message", "2 messages")),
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
        ("selection.html", beside, "Not looked up: only a name"),
        ("selection.html", f"{beside}.", f"{beside}. 1 message holds words from it."),
    ):
        assert _new(case, name, old, new), old


def test_an_exhibit_missing_from_the_page_is_a_fault(case):
    assert _new(case, "report.html", _box(case[1]["report.html"]), "")


def test_a_line_with_another_symbol_is_said_so_in_both_places(audited, tmp_path):
    """#389: a message with the same words but another symbol is not one with other punctuation."""
    a, b = _bodies(audited)[:2]
    text = f"{a} \N{THUMBS DOWN SIGN}\n{b.replace(' ', ', ', 1)}"
    drawn = _drawn(audited, tmp_path / "x.db", [("Exhibit A", text, ExcerptSplit.LINE)])
    here = (*drawn, [])
    for name in ("report.html", "selection.html"):
        for how, other in (
            ("with other symbols or numbers are", "with different punctuation are"),
            ("with different punctuation are", "with other symbols or numbers are"),
        ):
            assert _new(here, name, f"The same words {how}", f"The same words {other}"), name
        said = [f for f in _faults(here[0], name, here[1][name]) if "xhibit" in f[1] + f[2]]
        assert not said, name
