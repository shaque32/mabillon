"""Add a claim (/claim/new, ui/claim_new_page.py): the document with its claims in the margin, one
paragraph with its form, everything that stops an add, and what is said while nothing can be added.

On the demo case, each test with a copy of its own, and on small made-up documents."""

from __future__ import annotations

import html
import json
import re
import shutil
import sqlite3
import threading
from contextlib import closing
from pathlib import Path
from typing import NamedTuple
from urllib.parse import unquote

import pytest

from core import pipeline
from core.casework import cases, jobs
from core.claims import guard
from core.contracts import ClaimType, Stance
from core.db import connect
from core.review import audit_log
from core.review.status import claim_state
from eval import demo
from tests import test_start_case as start
from tests.deciding import drawn_now
from tests.test_start_case import inputs  # noqa: F401 (fixture)
from ui import claim_new_page
from ui import standing as S
from ui.app import App, Request

ROOT = Path(__file__).resolve().parents[1]
PORT = 8766
HOST = {"host": f"127.0.0.1:{PORT}"}
QUOTED = 'On March 14, 2026, PETROV sent the Telegram message "move it tonight".'
VAGUE = "PETROV sent a Telegram message after that call."


@pytest.fixture(scope="module")
def built(tmp_path_factory) -> Path:
    """The demo: 17 paragraphs, 23 claims taken from 12 of them, one full audit."""
    root = tmp_path_factory.mktemp("demo")
    demo.reset(root)
    return demo.cases_dir(root)


@pytest.fixture
def app(built: Path, tmp_path: Path) -> App:
    home = tmp_path / "cases"
    shutil.copytree(built, home)
    a = App(home=home, port=PORT, expert="Dana Whitfield", model_check=None)
    (case,) = cases.list_cases(home)
    a.open_case(case)
    return a


def papers(tmp_path: Path, *docs: tuple[str, list[tuple]]) -> App:
    """An app on a case that holds these documents and nothing else. A paragraph is its page, its
    printed number or None, its words, then "ocr", or "on" when it runs on from the one before."""
    a = App(home=tmp_path / "cases", port=PORT, expert="Dana Whitfield", model_check=None)
    a.handle(Request("POST", "/case/new", {}, dict(HOST), {"token": a.token, "name": "Papers"}))
    with closing(_conn(a)) as conn, conn:
        conn.execute(
            "INSERT INTO sources (id, kind, fidelity, extraction_type, file_name, sha256,"
            " imported_at_utc) VALUES ('doc', 'govdoc', 'unknown', 'not_applicable', 'a.pdf', '0',"
            " '2026-12-25T00:00:00Z')"
        )
        for d, (title, paragraphs) in enumerate(docs):
            conn.execute(
                "INSERT INTO govdocs VALUES (?, 'doc', ?, 'affidavit')", (f"govdoc:{d}", title)
            )
            n = 0
            for page, label, text, *how in paragraphs:
                n += "on" not in how
                conn.execute(
                    "INSERT INTO govdoc_paragraphs VALUES (?, ?, ?, ?, ?, 0, ?, ?, ?)",
                    (f"para:{d}:{page}:{n}", f"govdoc:{d}", page, n, label, len(text), text)
                    + (int("ocr" in how),),
                )
    return a


def _conn(app: App) -> sqlite3.Connection:
    return connect(app.case.db)  # type: ignore[union-attr]


def _get(app: App, path: str = "/claim/new", **query: str) -> str:
    r = app.handle(Request("GET", path, query, dict(HOST)))
    assert r.status == 200, (r.status, r.body[:300])
    return r.body.decode()


def _add(app: App, para: str, text: str = QUOTED, **fields: str) -> str:
    """Press "Add this claim" on a paragraph's page, and open the page the answer leads to."""
    here = claim_new_page.address(para)
    form = {"token": app.token, "next": here, "paragraph": para, "text": text}
    form |= {"id": "C21", "type": "communication", **fields}
    r = app.handle(Request("POST", "/claim/add", {}, dict(HOST), form))
    assert r.status == 303 and r.header("Location") == here
    return _get(app, paragraph=para)


def _para(app: App, label: str) -> str:
    """The id of the paragraph with this printed number."""
    with closing(_conn(app)) as conn:
        found = conn.execute("SELECT id FROM govdoc_paragraphs WHERE label = ?", (label,))
        return found.fetchone()[0]


def _held(app: App) -> list[tuple]:
    """Every claim of the case and every line of its log but the pages opened."""
    with closing(_conn(app)) as conn:
        return [
            *conn.execute("SELECT * FROM claims ORDER BY id"),
            *conn.execute("SELECT * FROM audit_log WHERE action != 'view' ORDER BY seq"),
        ]


def _words(markup: str) -> str:
    """What a piece of a page says, without its markup."""
    text = re.sub(r"<style>.*?</style>", "", markup, flags=re.S)
    text = re.sub(r"</?(?:span|b|strong|a|i|mark)\b[^>]*>", "", text)
    return " ".join(html.unescape(re.sub(r"<[^>]*>", " ", text)).split())


def _main(page: str) -> str:
    return page.split("<main", 1)[1].split(">", 1)[1]


def _said(page: str) -> str:
    """The answer to the last form."""
    m = re.search(r'<div class="flash toast[^>]*>(.*?)</div>', page, re.S)
    return _words(m[1]) if m else ""


class Row(NamedTuple):
    words: str
    margin: str
    opens: str  # the paragraph its plus sign opens, "" when it has none


def _rows(page: str) -> list[Row]:
    out = []
    for body in re.findall(r"<li class='nc-p[^>]*>(.*?)</li>", page, re.S):
        words, _, rest = body.partition("</div>")
        margin, _, link = rest.partition("<a class='add'")
        opens = re.search(r"paragraph=([^'&]+)", link)
        out.append(Row(_words(words), _words(margin), unquote(opens[1]) if opens else ""))
    return out


def _errors(page: str) -> list[str]:
    """What the form says is in the way, field by field."""
    return [_words(m) for m in re.findall(r"<p class='k-err'[^>]*>(.*?)</p>", page, re.S)]


# ---------------------------------------------------------------- step 1: choose the paragraph


def test_step_1_is_the_whole_document_in_its_order_with_each_paragraphs_claims(app):
    with closing(_conn(app)) as conn:
        stored = conn.execute(
            "SELECT id, label, text FROM govdoc_paragraphs ORDER BY para_no"
        ).fetchall()
        taken: dict[str, list[str]] = {}
        for claim, para in conn.execute("SELECT id, paragraph_id FROM claims ORDER BY id"):
            taken.setdefault(para, []).append(claim)
    page = _get(app)
    rows = _rows(page)
    assert "Step 1 of 2: choose the paragraph it comes from" in _words(page)
    assert [r.opens for r in rows] == [para for para, _, _ in stored]
    for row, (para, label, text) in zip(rows, stored, strict=True):
        name = "" if label else "Unnumbered text 1 "
        assert row.words == name + " ".join(text.split())
        its = taken.get(para, [])
        some = f"Claim{'s' if len(its) > 1 else ''} {', '.join(its)}"
        assert row.margin == (some if its else "No claim yet")
    assert ">All 17</a>" in page and ">No claim yet 5</a>" in page
    assert [_words(h) for h in re.findall(r"<h3.*?</h3>", page)] == ["Page 1", "Page 2", "Page 3"]
    assert 'action="/claim/add"' not in page  # nothing is written before a paragraph is open


def test_no_claim_yet_shows_the_paragraphs_nothing_was_taken_from_and_stays_on(app):
    page = _get(app, show="unclaimed")
    rows = _rows(page)
    assert len(rows) == 5 and {r.margin for r in rows} == {"No claim yet"}
    assert "aria-current=true>No claim yet 5</a>" in page
    find = page.split("role='search'", 1)[1].split("</form>", 1)[0]
    assert "<input type='hidden' name='show' value='unclaimed'>" in find
    # the paragraph leads back to that list, at its own row, and on to the next one of it
    one = _get(app, show="unclaimed", paragraph=rows[3].opens)
    back = one.split("<div class='k-back'>", 1)[1].split("</div>", 1)[0]
    assert "<a href='/claim/new?show=unclaimed#p4'>" in back
    assert _words(back).startswith("Paragraphs with no claim yet")
    steps = [unquote(s) for s in re.findall(r"class='step' href='[^']*paragraph=([^&']+)", back)]
    assert steps == [rows[2].opens, rows[4].opens]


@pytest.mark.parametrize(
    ("typed", "labels", "line"),
    [
        ("9", ["9"], "1 paragraph is numbered 9. Show all 17, or look for 9 in the words."),
        ("¶9", ["9"], "1 paragraph is numbered 9."),
        ("Paragraph 9.", ["9"], "1 paragraph is numbered 9."),
        ('"9"', ["4", "7", "9", "10", "14"], "5 paragraphs have “9”. Show all 17"),  # 14 holds C19
        ("page 3", ["12", "13", "14", "15", "16"], "5 paragraphs are on page 3. Show all 17"),
        ("p. 9", [], "No paragraph is on page 9. Show all 17"),
        ("telegram NORTHSTAR", ["4", "5", "14"], "3 paragraphs have all the words “telegram"),
        ("“Marc Garage”", ["4", "7"], "2 paragraphs have “Marc Garage”. Show all 17"),
        ("D03", ["7"], "1 paragraph has “D03”. Show all 17"),
        ("purple", [], "No paragraph has “purple”. Show all 17"),
        ("unnumbered text 1", [None], "1 paragraph is unnumbered text 1. Show all 17"),
    ],
)
def test_find_reads_a_number_a_page_words_or_a_claims_name(app, typed, labels, line):
    page = _get(app, q=typed)
    with closing(_conn(app)) as conn:
        printed = dict(conn.execute("SELECT id, label FROM govdoc_paragraphs"))
    assert [printed[r.opens] for r in _rows(page)] == labels
    assert line in _words(page)
    assert f"name='q' value='{html.escape(typed)}'" in page  # and it stands in the box


def test_find_within_the_paragraphs_with_no_claim_counts_only_those(app):
    page = _get(app, q="petrov", show="unclaimed")
    assert len(_rows(page)) == 2
    assert "2 paragraphs without a claim have “petrov”. Show all 5" in _words(page)
    assert "<a href='/claim/new?show=unclaimed'>Show all 5</a>" in page
    assert "<a href='/claim/new?q=petrov'>All 17</a>" in page  # the search stays on
    one = _get(app, q="petrov", show="unclaimed", paragraph=_rows(page)[0].opens)
    assert ">Paragraphs found</a>" in one


def test_a_removed_claim_is_named_as_removed_and_its_paragraph_is_not_unclaimed(app):
    """Mabillon proposes nothing from a paragraph that has had a claim, so the paragraph is not
    counted among those it can still read."""
    post = {"token": app.token, "status": "removed"}
    for claim in ("C05", "C16"):
        app.handle(Request("POST", "/claim/edit", {}, dict(HOST), post | {"claim": claim}))
    page = _get(app)
    margins = {r.opens: r.margin for r in _rows(page)}
    assert margins[_para(app, "6")] == "Claim C06 Removed: C05"
    assert margins[_para(app, "12")] == "Removed: C16"
    assert ">No claim yet 5</a>" in page
    one = _words(_get(app, paragraph=_para(app, "12")))
    assert "Claims already taken from it 1 C16 Removed, not audited" in one
    assert "Mabillon proposes no others from a paragraph that has had a claim" in one


def test_when_every_paragraph_has_a_claim_nothing_is_left_to_propose(app):
    left = [r.opens for r in _rows(_get(app, show="unclaimed"))]
    for n, para in enumerate(left, start=21):
        page = _add(app, para, f"Claim number {n} says a thing.", id=f"C{n}", type="event")
        assert _said(page).startswith(f"Added C{n} from page ")
    page = _get(app, show="unclaimed")
    assert not _rows(page) and ">No claim yet 0</a>" in page
    assert "Every paragraph has a claim" in _words(page) and ">Show all 17</a>" in page
    assert "Nothing more. Every paragraph has a claim, so the rest is yours to write." in (
        _words(_get(app))
    )


def test_the_time_a_full_audit_takes_is_the_time_set_up_prints(app):
    """The same numbers and the same words, for the claims there will be with the new one."""
    setup = re.search(
        r"Rough estimate for 23 claims: .*?(about [\w ]+?) on this computer",
        _words(_get(app, "/setup")),
    )
    assert setup is not None
    post = {"token": app.token, "claim": "C01", "status": "removed"}
    app.handle(Request("POST", "/claim/edit", {}, dict(HOST), post))
    words = _words(_get(app))
    assert f"A full audit checks every claim again: {setup[1]} for 23 claims, a rough" in words
    assert "Re-running the verdicts is not enough." in words
    assert "Your decisions on records are kept where the claim is unchanged and the audit" in words


def test_a_case_with_no_document_leads_to_the_import_and_draws_no_list(tmp_path):
    page = _words(_get(papers(tmp_path)))
    assert "Import the government document first" in page and "Import the document" in page
    assert "Step 1 of 2" not in page and "Find" not in page


def test_before_any_claim_the_first_offer_is_to_let_mabillon_propose_them(tmp_path):
    """Once an examiner has added one by hand, Mabillon proposes no others from its paragraph, so
    the page says that first; the document stays below for a claim written by hand."""
    app = papers(
        tmp_path, ("AFFIDAVIT", [(1, "1", "1. ROE called DOE."), (1, "2", "2. DOE left.")])
    )
    page = _get(app)
    words = _words(page)
    assert "Let Mabillon list the claims first Propose claims on Set up and run" in words
    assert (
        "It reads all 2 paragraphs and proposes the claims they make, for you to accept." in words
    )
    assert "Once you add one by hand, it proposes no others from that paragraph." in words
    assert "Or by hand: choose the paragraph it comes from" in words
    assert "No audit has run yet Add every missing claim before you start it" in words
    assert len(_rows(page)) == 2 and "No claim yet" not in words
    after = _add(app, "para:0:1:1", "ROE called DOE at 9:15 a.m. on March 2, 2026.", id="C01")
    assert "It has no verdict until the first audit." in _words(after)
    listed = _words(_get(app))
    assert "Step 1 of 2" in listed and "Let Mabillon list the claims first" not in listed
    assert "Claims from the one paragraph that has none." in listed


# ---------------------------------------------------------------- documents of every shape


def test_a_paragraph_over_a_page_break_is_one_row_and_one_page_with_its_doubt(tmp_path):
    """It is listed once, whole, where it starts. A join that is a guess is said on its own page,
    as the claim's page and the report say it."""
    app = papers(
        tmp_path,
        (
            "AFFIDAVIT",
            [
                (1, "1", "1. ROE sent DOE a message and the next day"),
                (2, "1", "wrote to DOE again.", "on"),
                (2, "2", "2. ROE called DOE."),
                (3, "2", "Officers photographed the lot.", "on"),
                (3, "3", "3. DOE left."),
                (1, None, "1 All dates are in Eastern Time."),
            ],
        ),
    )
    page = _get(app)
    rows = _rows(page)
    assert [r.words for r in rows] == [
        "1. ROE sent DOE a message and the next day wrote to DOE again. Runs on to page 2",
        "2. ROE called DOE. Officers photographed the lot. Runs on to page 3",
        "3. DOE left.",
        "Unnumbered text 4 1 All dates are in Eastern Time.",
    ]
    heads = [_words(h) for h in re.findall(r"<h3.*?</h3>", page)]
    assert heads == ["Page 1", "Page 2", "Page 3", "At the foot of page 1"]
    sure, guess = _words(_get(app, paragraph=rows[0].opens)), _get(app, paragraph=rows[1].opens)
    assert "Pages 1 to 2, paragraph 1, as printed" in sure and "check on the printed" not in sure
    assert "Read as running on from page 2 to page 3; check on the printed pages that it does." in (
        _words(guess)
    )
    # the address of a later part opens the same paragraph, and a claim goes to its first part
    later = _get(app, paragraph="para:0:2:1")
    assert "<input type='hidden' name='paragraph' value='para:0:1:1'>" in later
    assert "2 paragraphs are on page 2" in _words(_get(app, q="page 2"))


def test_words_read_by_ocr_are_marked_in_the_list_and_beside_the_form(tmp_path):
    app = papers(
        tmp_path,
        ("REPORT", [(1, "1", "1. ROE called DOE."), (2, "2", "2. D0E left.", "ocr")]),
        ("LETTER", [(4, "1", "1. ROE wrote.", "ocr"), (5, "2", "2. DOE wrote.", "ocr")]),
    )
    page = _get(app)
    assert "Page 2: read by OCR, so words here may differ from the printed page." in _words(page)
    assert "Pages 4 and 5: read by OCR, so words here may differ" in _words(page)
    one = _words(_get(app, paragraph="para:0:2:2"))
    assert "Page 2, paragraph 2, read by OCR 2. D0E left." in one
    assert "Read by OCR, so the words may differ from the printed page." in one
    assert "OCR" not in _words(_get(app, paragraph="para:0:1:1"))


def test_a_paragraph_that_runs_on_to_a_scanned_page_says_which_page_was_read_by_ocr(tmp_path):
    app = papers(
        tmp_path,
        (
            "REPORT",
            [
                (1, "1", "1. ROE called"),
                (2, "1", "D0E twice.", "on", "ocr"),
                (3, "2", "2. DOE left."),
            ],
        ),
    )
    scan = "Page 2: read by OCR, so words here may differ from the printed page."
    assert scan in _words(_get(app))
    page = _words(_get(app, paragraph="para:0:1:1"))
    assert "Pages 1 to 2, paragraph 1, read by OCR in part 1. ROE called D0E twice." in page
    assert scan in page and "as printed" not in page.split("The claim ", 1)[0]


def test_a_name_from_a_file_shows_as_text_whatever_it_holds(tmp_path):
    """A title and words with markup in them, and with words Mabillon never says itself."""
    title = 'Notes of <b>the group leader</b> & "others"'
    text = (
        "1. The leader deleted <script>alert(1)</script> at 9:15 a.m., the innocent & the guilty."
    )
    app = papers(tmp_path, (title, [(1, "1", text)]), ("", [(1, None, "A note.")]))
    page = _get(app)
    assert "<script" not in page and "<b>the group leader</b>" not in page
    assert title in _words(page) and text in _words(page)
    assert "The document A note." not in _words(page) and '<h2><span class="q">The document' in page
    one = _get(app, paragraph="para:0:1:1")
    assert text in _words(one) and f"From {title}" in _words(one) and "<script" not in one
    assert "From a document with no title" in _words(_get(app, paragraph="para:1:1:1"))
    # typed words too: in Find, in a claim that comes back, in the claims taken from the paragraph
    found = _get(app, q='<img src=x> leader "deleted')
    assert "<img" not in found and 'all the words “<img src=x> leader "deleted”' in _words(found)
    typed = "The leader sent <i>it</i> after that."
    back = _add(app, "para:0:1:1", typed, id="C01")
    assert html.escape(typed) + "</textarea>" in back and "<i>it</i>" not in back
    after = _add(app, "para:0:1:1", typed, id="C01", as_written="1")
    assert _said(after) == "Added C01 from page 1, paragraph 1."
    assert typed in _words(after) and "<i>it</i>" not in after


def test_an_examiner_of_any_name_can_use_the_page(tmp_path):
    app = papers(tmp_path, ("AFFIDAVIT", [(1, "1", "1. ROE called DOE.")]))
    app.expert = "Sam Leader <b>"
    page = _get(app, paragraph="para:0:1:1")
    assert "under your name, Sam Leader <b>" in _words(page) and "Leader <b>" not in page
    assert _said(_add(app, "para:0:1:1", id="C01")) == "Added C01 from page 1, paragraph 1."


def test_a_long_document_is_one_list_read_as_often_as_a_short_one(tmp_path):
    """150 paragraphs on one page, with no more reads of the case than 3 take, and Find to get to
    one of them and back."""

    def reads(app: App) -> int:
        count = 0

        def one(_sql: str) -> None:
            nonlocal count
            count += 1

        with closing(_conn(app)) as conn:
            conn.set_trace_callback(one)
            claim_new_page.new_claim_page(conn, app._page())
        return count

    def pages(n: int) -> list[tuple]:
        return [(i // 9 + 1, str(i), f"{i}. ROE called DOE, call number {i}.") for i in range(1, n)]

    long = papers(tmp_path / "long", ("AFFIDAVIT", pages(151)))
    page = _get(long)
    assert len(_rows(page)) == 150
    assert "It reads all 150 paragraphs" in _words(page)
    assert reads(long) == reads(papers(tmp_path / "short", ("AFFIDAVIT", pages(4))))
    found = _get(long, q="120")
    assert [r.opens for r in _rows(found)] == [_para(long, "120")]
    one = _get(long, q="120", paragraph=_para(long, "120"))
    assert "<a href='/claim/new?q=120#p120'>" in one  # back to its own row of that list


def test_an_unknown_paragraph_is_not_found(app):
    r = app.handle(Request("GET", "/claim/new", {"paragraph": "para:none"}, dict(HOST)))
    assert r.status == 404 and "This link does not open a paragraph" in r.body.decode()


# ---------------------------------------------------------------- step 2: write the claim


def test_step_2_shows_one_paragraph_whole_with_its_claims_and_an_empty_form(app):
    para = _para(app, "9")
    page = _get(app, paragraph=para)
    words = _words(page)
    with closing(_conn(app)) as conn:
        ((text,),) = conn.execute("SELECT text FROM govdoc_paragraphs WHERE id = ?", (para,))
        ((c11,),) = conn.execute("SELECT text FROM claims WHERE id = 'C11'")
    assert "Step 2 of 2: write the claim Page 2, paragraph 9, as printed " in words
    assert " ".join(text.split()) in words
    assert f"Claims already taken from it 1 C11 Contradicted {c11}" in words
    assert "How to write a claim the audit can check One thing per claim." in words
    form = page.split('action="/claim/add"', 1)[1].split("</form>", 1)[0]
    assert "></textarea>" in form and " checked" not in form and not _errors(page)
    assert "name='id' required maxlength='20' size='5' value='C21'" in form
    assert "Saved as under your name, Dana Whitfield" in _words(form)
    assert "It has no verdict until the next full audit." in _words(form)
    # Enter in a field adds nothing: the form's first button is the guard every form has
    assert re.match(r"[^>]*><button type='submit' class='vh' formmethod='dialog'", form)
    # a heading never skips a level
    levels = [int(n) for n in re.findall(r"<h(\d)", _main(page))]
    assert levels[0] == 1 and all(b <= a + 1 for a, b in zip(levels, levels[1:], strict=False))


def test_a_claim_beside_the_form_shows_where_it_stands_now(app):
    """Its verdict with what the short form of it leaves out, and that it is not current once
    something was decided after it."""
    six, seven = _para(app, "6"), _para(app, "7")
    words = _words(_get(app, paragraph=seven))
    assert "C07 Supported expert-confirmed On March 6, 2026," in words
    assert "D03 Unproven not tested, no check settles it At about 7:58 p.m." in words
    assert "C05 Support found: do you agree? On March 12" in _words(_get(app, paragraph=six))
    with closing(_conn(app)) as conn:
        found = claim_state(conn, "C05").evidence  # type: ignore[union-attr]
    one = next(x.id for x in found if x.stance == Stance.SUPPORTS)
    form = {"token": app.token, "id": one, "status": "accepted", "reason": "He wrote it."}
    form = drawn_now(app, "/evidence/decide", form)
    app.handle(Request("POST", "/evidence/decide", {}, dict(HOST), form))
    words = _words(_get(app, paragraph=six))
    assert "C05 Support found: do you agree? not current On March 12" in words


def test_the_kinds_say_what_the_signed_definitions_say(app):
    """The prompt that proposes claims holds the definitions (core/audit/prompts/claims.md, v1.2);
    the page restates them in the same words, but for how a message or a call reads."""
    signed = " ".join((ROOT / "core/audit/prompts/claims.md").read_text(encoding="utf-8").split())
    meant = {
        "communication": "a message or call",
        "count": "how many",
        "timing": "when a record was made, or the time between two",
        "absence": "not found, or did not happen",
        "identity": "who uses or owns an account, number or phone, or the name it is saved under",
        "content_meaning": "what a message meant, or what a picture shows",
        "role": "someone directed, ran, supplied or worked for someone",
        "event": "something off the phone: a meeting, a theft, a seizure, where a phone was",
    }
    for kind, words in meant.items():
        assert f'"{kind}" ({words})' in signed, f"the definition of {kind} has changed"

    first, second = claim_new_page.KINDS
    says = {kind.value: words for _, _, kinds in (first, second) for kind, words in kinds}
    assert says.keys() == meant.keys()
    for kind in ("identity", "content_meaning", "event"):
        assert says[kind].casefold() == meant[kind]
    assert says["communication"] == "Who wrote to or called whom, and what was said"
    assert says["count"] == "How many messages, calls or contacts"
    assert says["timing"] == "When a message, call or record was made, or the time between two"
    assert says["role"] == "Who directed, ran, supplied or worked for whom"
    assert says["absence"] == "Something was not found or did not happen"

    # what checks of the records alone may settle, and what they never may
    assert first[0] == "Nothing more than the phone records show"
    assert {kind for kind, _ in first[2]} == {
        ClaimType.COMMUNICATION,
        ClaimType.TIMING,
        ClaimType.COUNT,
    }
    assert second[0] == "More than the records show"
    assert second[1] == "If two fit, choose one of these."
    page = _words(_get(app, paragraph=_para(app, "9")))
    assert all(words in page for words in says.values())


def test_an_added_claim_leaves_the_paragraph_open_for_the_next_one(app):
    para = _para(app, "9")
    page = _add(app, para)
    words = _words(page)
    assert _said(page) == "Added C21 from page 2, paragraph 9."
    assert "C21 has no verdict until the next full audit. Re-running the verdicts is not" in words
    assert f"<a class='button primary' href='{S.HREF[S.AUDIT]}'>Go to Run the audit</a>" in page
    assert "Claims already taken from it 2 C11 Contradicted" in words
    assert f"C21 Not audited {QUOTED}" in words
    form = page.split('action="/claim/add"', 1)[1].split("</form>", 1)[0]
    assert "></textarea>" in form and " checked" not in form and "value='C22'" in form
    with closing(_conn(app)) as conn:
        row = conn.execute(
            "SELECT paragraph_id, text, claim_type, status FROM claims WHERE id = 'C21'"
        )
        assert row.fetchone() == (para, QUOTED, "communication", "accepted")
        actor, action, payload = conn.execute(
            "SELECT actor, action, payload_json FROM audit_log WHERE action != 'view'"
            " ORDER BY seq DESC LIMIT 1"
        ).fetchone()
        assert (actor, action) == ("expert:Dana Whitfield", "claim.add")
        assert json.loads(payload) == {
            "claim_id": "C21", "paragraph_id": para, "text": QUOTED, "claim_type": "communication",
        }  # fmt: skip
        assert audit_log.verify_chain(conn)
    # the line under the bar stays on both steps until an audit has checked the claim
    assert "C21 has no verdict until the next full audit." in _words(_get(app))


def test_the_line_about_new_claims_names_a_few_and_counts_many(app):
    para = _para(app, "16")
    for n in range(21, 29):
        page = _words(_add(app, para, f"Thing number {n} happened.", id=f"C{n}", type="event"))
        if n == 22:
            assert "C21 and C22 have no verdict until the next full audit." in page
        if n == 26:
            assert "C21, C22, C23, C24, C25 and C26 have no verdict until" in page
    assert "8 claims have no verdict until the next full audit." in page


# ---------------------------------------------------------------- what stops an add


def test_a_claim_that_names_no_message_or_call_is_asked_about_once(app):
    """The app's own check for proposed claims (core/claims/guard.py). The page marks what the
    paragraph offers and says how to put it right; the examiner may add the claim all the same.
    Being asked records nothing."""
    para, before = _para(app, "9"), _held(app)
    page = _add(app, para, VAGUE)
    assert _held(app) == before
    assert _said(page) == "Not added yet: the claim does not say which message or call it means."
    assert _errors(page) == [
        "Read alone, it does not say which message or call it means. Give its exact words in "
        "quotation marks, its file name, or its date with the time, a phone number or an account."
    ]
    assert (
        'The paragraph gives three, marked in it: "move it tonight", March 14, 2026 and 10:05 p.m. '
        "Add what belongs to your claim."
    ) in _words(page)
    marked = [_words(m) for m in re.findall(r"<mark>.*?</mark>", page, re.S)]
    assert marked == ["10:05 p.m.", "March 14, 2026", '"move it tonight"']
    assert f"{VAGUE}</textarea>" in page and "value='communication' required checked" in page
    assert "<button type='submit' name='as_written' value='1'>Add it as written</button>" in page
    after = _add(app, para, VAGUE, as_written="1")
    assert _said(after) == "Added C21 from page 2, paragraph 9."
    assert "<mark>" not in after


@pytest.mark.parametrize(
    ("text", "kind"),
    [
        (QUOTED, "communication"),
        ("REYES received a call at 10:05 p.m. on March 14, 2026.", "timing"),
        ("PETROV wrote to @northstar on March 12, 2026.", "communication"),
        ("PETROV sent IMG_2045.JPG to REYES.", "communication"),
        ("PETROV met REYES after that.", "event"),
        ("The call on March 14, 2026 was a warning.", "content_meaning"),
        (VAGUE, "count"),
    ],
)
def test_a_claim_that_names_its_record_or_is_not_about_one_is_not_asked_about(app, text, kind):
    page = _add(app, _para(app, "9"), text, type=kind)
    assert _said(page) == "Added C21 from page 2, paragraph 9."


@pytest.mark.parametrize(
    ("text", "kind", "needs"),
    [
        # a time or an account stands in many records: it picks one only beside a date
        ("REYES received a call at 10:05 p.m.", "timing", "its date with the time"),
        ("PETROV wrote to @northstar.", "communication", "its date with the time"),
        # a claim of another kind may turn on one message too
        (VAGUE, "event", "its date, its time, its file name, or three or more of its words"),
        (VAGUE, "content_meaning", "its date, its time, its file name, or three or more of its"),
    ],
)
def test_a_claim_of_any_kind_that_does_not_say_which_record_is_asked_about(app, text, kind, needs):
    before = _held(app)
    page = _add(app, _para(app, "9"), text, type=kind)
    assert _said(page) == "Not added yet: the claim does not say which message or call it means."
    assert needs in _errors(page)[0] and _held(app) == before
    after = _add(app, _para(app, "9"), text, type=kind, as_written="1")
    assert _said(after) == "Added C21 from page 2, paragraph 9."


def test_the_answer_add_it_as_written_holds_while_another_field_is_put_right(app):
    para = _para(app, "9")
    both = _add(app, para, VAGUE, id="C05")
    assert len(_errors(both)) == 2 and "name='as_written' value='1'>Add it" in both
    page = _add(app, para, VAGUE, id="C05", as_written="1")
    assert _said(page) == "Not added yet: C05 is taken."
    assert _errors(page) == [
        "C05 is taken (a removed claim keeps its number). C21 is free and filled in."
    ]
    assert "<input type='hidden' name='as_written' value='1'>" in page


@pytest.mark.parametrize(
    ("text", "offered"),
    [
        (
            'ROE wrote "ok then".',
            'gives one, marked in it: "ok then". Add it if it belongs to your claim.',
        ),
        (
            "At 9:15 a.m. ROE called.",
            "gives one, marked in it: 9:15 a.m. It writes no date: look in the paragraphs before "
            "it.",
        ),
        (
            "On March 2 ROE called.",
            "gives one, marked in it: March 2. It writes no time, number, account or quote: look "
            "in the paragraphs before it.",
        ),
        ("ROE saw DOE.", "gives none of these either."),
    ],
)
def test_what_the_paragraph_offers_is_counted_as_it_is(tmp_path, text, offered):
    many = (
        "3. On March 2 ROE called DOE at 9:15 a.m., 10:40 a.m. and 11:05 a.m. from +1 (555) "
        '010-0182, sent photo_1.jpg and wrote "ok then" to @doe.'
    )
    app = papers(tmp_path, ("A", [(1, "1", "1. " + text), (1, "3", many)]))
    page = _words(_add(app, "para:0:1:1", "ROE called DOE.", id="C01"))
    assert f"The paragraph {offered}" in page
    assert "The paragraph gives 8, marked in it. Add what belongs to your claim." in _words(
        _add(app, "para:0:1:2", "ROE called DOE.", id="C01")
    )


def test_what_the_page_marks_is_what_the_check_accepts(app):
    """The marked pieces hold all that the check reads in a paragraph: a claim that holds them is
    asked about only where the paragraph itself would be, whatever its kind. So the page never
    offers details that would be refused again without saying what is missing."""
    with closing(_conn(app)) as conn:
        texts = [t for (t,) in conn.execute("SELECT text FROM govdoc_paragraphs")]
    texts += [
        'He wrote "ok then" and "TARGET PHONE" at 1405 hours, 14h05, or 9 p.m. on 2026-03-13.',
        "Mail a.b@example.org or call (212) 555-0182, not 13.03.2026; see SUBJECT_1, scan_2.PDF.",
        "The TARGET_PHONE was seized on 03 13 2026.",
        "At 9:15 a.m. ROE called DOE at (212) 555-0182.",
        "On 13 March 2026 a message was sent.",
        'The "SEARCH" was on "March 13, 2026".',
        "",
    ]
    for text in texts:
        found = claim_new_page.offers(text)
        spans = sorted(found)
        assert all(b <= c for (_, b), (c, _) in zip(spans, spans[1:], strict=False)), text
        held = " ROE; ".join(["", *(text[a:b] for a, b in spans), "DOE"])
        for kind in guard.ONE_BY_ONE_TYPES:
            assert guard.names_no_record(held, kind) == guard.names_no_record(text, kind), held
        meaning = ClaimType.CONTENT_MEANING
        assert guard.names_no_record(held, meaning) == guard.names_no_record(text, meaning), held


@pytest.mark.parametrize(
    ("text", "whole"),
    [
        (
            'At 9 p.m. ROE sent scan_2.PDF from (212) 555-0182 to @doe and "ok then".',
            ["9 p.m.", "scan_2.PDF", "(212) 555-0182", "@doe", '"ok then"'],
        ),
        # a number inside a name is not a phone number
        ("ROE sent 2125550182.jpg to DOE.", ["2125550182.jpg"]),
        ("roe2125550182@example.com wrote to DOE.", ["roe2125550182@example.com"]),
        ("ROE called DOE @9:05 p.m.", ["9:05 p.m."]),
        # nor is a day inside one a date
        (
            "On March 14, 2026 ROE sent scan-2026-03-13.pdf.",
            ["March 14, 2026", "scan-2026-03-13.pdf"],
        ),
        # four digits after a date are its year, or a time of day
        ("On March 14, 1405 hours, ROE called DOE.", ["March 14", "1405 hours"]),
        ("On March 14 2015 hrs ROE called DOE.", ["March 14", "2015 hrs"]),
        ("2026-03-14 2015h: ROE called DOE.", ["2026-03-14", "2015h"]),
        ("On 14 March 2026 at 1405 hours ROE called DOE.", ["14 March 2026", "1405 hours"]),
        ("2026-03-14 10:05, (212) 555-0182", ["2026-03-14", "10:05", "(212) 555-0182"]),
    ],
)
def test_a_marked_detail_is_marked_whole(text, whole):
    assert [text[a:b] for a, b in sorted(claim_new_page.offers(text))] == whole


def test_the_same_words_twice_are_refused_with_the_way_to_the_claim_that_says_them(app):
    para, before = _para(app, "8"), _held(app)
    c10 = 'At 2:31 a.m. on March 5, 2026, PETROV texted REYES "its done".'
    assert c10 in str(before)
    curly = "  AT 2:31 a.m. on March 5, 2026,\r\nPETROV texted REYES “its done”. "
    page = _add(app, para, curly, type="timing")
    assert _held(app) == before
    says = "Not added yet: a claim from this paragraph already says this, word for word."
    assert _said(page) == f"{says} Open it" and '<a href="/claim?id=C10">Open it</a>' in page
    assert _errors(page) == ["C10 already says this, word for word."]
    assert "To file it under another kind" not in page
    other = _words(_add(app, para, c10, type="content_meaning"))
    assert "It is there as Timing. To file it under another kind, remove C10 on its own" in other
    # which it then takes: a removed claim is in nobody's way
    post = {"token": app.token, "claim": "C10", "status": "removed"}
    app.handle(Request("POST", "/claim/edit", {}, dict(HOST), post))
    page = _add(app, para, c10, type="content_meaning")
    assert _said(page) == "Added C21 from page 2, paragraph 8."
    # the same words from another paragraph are another claim
    assert _said(_add(app, _para(app, "9"), c10, id="C22")).startswith("Added C22 from page 2")


def test_a_proposal_with_the_same_words_waits_to_be_accepted(app):
    para = _para(app, "3")
    with closing(_conn(app)) as conn, conn:
        conn.execute(
            "INSERT INTO claims (id, paragraph_id, text, claim_type, status) VALUES (?, ?, ?,"
            " 'event', 'proposed')",
            (f"claim:{para}:1", para, "Officers seized a package."),
        )
    page = _add(app, para, "Officers seized a package.", type="event")
    assert _errors(page) == ["¶3.1 already says this, word for word."]
    words = _words(page)
    assert "Mabillon proposed it, and it waits for you to accept it." in words
    assert "¶3.1 Proposed, waits for you to check Officers seized a package." in words
    assert "Claim ¶3.1" in [r.margin for r in _rows(_get(app))]
    assert "Check 1 proposed claim on Set up and run" in _words(_get(app))


@pytest.mark.parametrize("number", ["Leader-1", "deleted 2"])
def test_a_number_that_no_page_could_print_is_refused(app, number):
    """Before, such a number was taken, and Claims, the claim's own page, Set up and the report
    were then all withheld, with no way to remove the claim."""
    before = _held(app)
    page = _add(app, _para(app, "9"), id=number)
    assert _held(app) == before
    assert _said(page) == "Not added yet: the claim's number holds a word Mabillon never prints."
    assert _errors(page) == [
        f"{number} holds a word Mabillon never prints. C21 is free and filled in."
    ]
    assert "value='C21'" in page and f"{html.escape(QUOTED, quote=True)}</textarea>" in page


def test_everything_missing_is_said_at_its_own_field_and_nothing_is_recorded(app):
    app.expert = None
    before = _held(app)
    page = _add(app, _para(app, "9"), "  ", id="", type="")
    assert _held(app) == before
    assert _said(page) == "Not added yet: the claim has no words yet."
    assert _errors(page) == [
        "Write the claim first.",
        "Choose one: none is chosen for you.",
        "Enter your name, up to 60 characters.",
        "A claim needs a number. C21 is free and filled in.",
    ]
    # each field has its label, and points at what is wrong with it
    for field in ("words", "num", "your-name"):
        assert page.count(f"<label for='{field}'>") == page.count(f" id='{field}'") == 1
    assert "aria-describedby='help why'" in page
    app.expert = "Dana Whitfield"
    page = _add(app, _para(app, "9"), type="nonsense")
    assert _said(page) == "Not added yet: choose what kind of claim it is."


def test_a_name_given_in_the_form_is_taken_with_the_claim(app):
    app.expert = None
    para = _para(app, "9")
    first = _get(app, paragraph=para)
    assert "Your name, recorded with this claim" in _words(first)
    assert _words(first).count("under your name") == 1 and "under your name," not in _words(first)
    page = _add(app, para)
    assert _said(page) == "Not added yet: enter your name (up to 60 characters)."
    assert f"{html.escape(QUOTED)}</textarea>" in page
    page = _add(app, para, name="Sam Leader")
    assert _said(page) == "Added C21 from page 2, paragraph 9."
    assert "under your name, Sam Leader" in _words(page) and "name='name'" not in page
    with closing(_conn(app)) as conn:
        by = conn.execute("SELECT actor FROM audit_log WHERE action = 'claim.add' ORDER BY seq")
        assert by.fetchall()[-1] == ("expert:Sam Leader",)
    # and one that is too long is refused with the claim kept
    app.expert = None
    page = _add(app, para, VAGUE, id="C22", name="x" * 61, as_written="1")
    assert _said(page) == "Not added yet: enter your name (up to 60 characters)."
    assert _errors(page) == ["Enter your name, up to 60 characters."]
    assert f"{VAGUE}</textarea>" in page and f"value='{'x' * 61}'" in page
    assert app.expert is None


def test_a_claim_kept_for_one_paragraph_is_not_in_the_form_of_another(app):
    app.expert = None  # with a name, opening another paragraph lets the typed claim go
    nine, eight = _para(app, "9"), _para(app, "8")
    _add(app, nine)
    kept = f"{html.escape(QUOTED)}</textarea>"
    assert kept not in _get(app, paragraph=eight)
    listed = _get(app)
    assert "Your claim from page 2, paragraph 9 is not added yet, and it is kept. Open it" in (
        _words(listed)
    )
    assert QUOTED in _words(listed.split("<div class='nc-pick'>", 1)[0])
    assert kept in _get(app, paragraph=nine)


def test_a_claim_that_names_no_paragraph_is_kept_for_the_one_opened_next(app):
    form = {"token": app.token, "text": QUOTED, "id": "C21", "type": "communication"}
    r = app.handle(Request("POST", "/claim/add", {}, dict(HOST), form))
    assert r.header("Location") == "/claim/new"
    page = _get(app)
    assert _said(page) == "Not added yet: choose the paragraph the claim comes from."
    assert "Choose the paragraph it comes from, and it is in the form there." in _words(page)
    # and so is one whose document has left the case since
    app._claim_draft["paragraph"] = "para:of-a-file-that-was-removed"  # type: ignore[index]
    assert "Choose the paragraph it comes from, and it is in the form there." in _words(_get(app))
    assert f"{html.escape(QUOTED)}</textarea>" in _get(app, paragraph=_para(app, "9"))
    assert QUOTED not in _words(_get(app))  # shown in a form, then left


# ---------------------------------------------------------------- while nothing can be added


@pytest.mark.parametrize(
    ("kind", "says", "go"),
    [
        ("audit", "No claim can be added while the audit runs", ("/run", "See its progress")),
        (
            "propose",
            "No claim can be added while Mabillon proposes claims",
            (S.HREF[S.CLAIMS], "See the claims"),
        ),
    ],
)
def test_while_a_job_runs_the_page_says_why_nothing_can_be_added(app, kind, says, go):
    para, before = _para(app, "9"), _held(app)
    app.jobs.current = jobs.Job(kind, app.case.db, done=5, total=23)  # type: ignore[union-attr]
    for page in (_get(app), _get(app, paragraph=para)):
        assert says in _words(page)
        assert f"<a class='button primary' href='{go[0]}'>{go[1]}</a>" in page
        assert 'action="/claim/add"' not in page and "class='add'" not in page
        assert "No verdict until the next full audit" not in page
        assert "Once you add" not in _words(page)
    assert len(_rows(_get(app))) == 17  # the document can still be read and searched
    # a claim sent from a page drawn before the job began is refused and kept, in view
    page = _add(app, para)
    assert _said(page).startswith("Not added yet: wait until ") and _held(app) == before
    assert "Your claim is not added yet, and it is kept. It is in the form here once" in _words(
        page
    )
    assert QUOTED in _words(page)
    assert "Your claim from page 2, paragraph 9 is not added yet, and it is kept." in (
        _words(_get(app))
    )
    app.jobs.current.state = "done"
    page = _get(app, paragraph=para)
    assert f"{html.escape(QUOTED)}</textarea>" in page and says not in page


def test_an_audit_that_stopped_checks_a_claim_added_before_it_is_resumed(tmp_path, inputs):  # noqa: F811
    """What the page promises while an audit has not finished: add what is missing, then resume, and
    the audit checks the new claims too."""
    gate = threading.Event()
    labeler = start.Supports(gate, hold_on="C06")
    app = App(home=tmp_path / "cases", port=start.PORT, model_check=None,
              components_for=start.components_for(labeler))  # fmt: skip
    case = start._make_case(app, inputs)
    with closing(connect(case.db)) as conn:
        start._add_gold_claims(app, conn)
        start._stipulate(app)
        case.save_settings(claim_order=["C05", "C06"])
        start.post(app, "/audit/start", next="/run")
        job = app.jobs.current
        assert job is not None and labeler.waiting.wait(60), job
        try:
            busy = start.get(app, "/claim/new").text
            assert "No claim can be added while the audit runs" in busy
            start.post(app, "/audit/stop", next="/run")
        finally:
            gate.set()
        start.wait(job)
        assert job.state == "stopped", job.message
        words = _words(start.get(app, "/claim/new").text)
        assert "The audit has not finished It stopped after 2 of 20 claims. Nothing it" in words
        assert "then resume it: it checks the new claims too." in words
        para = conn.execute("SELECT paragraph_id FROM claims WHERE id = 'C11'").fetchone()[0]
        form = start.get(app, "/claim/new", paragraph=para).text
        assert "It has no verdict until the audit has finished." in _words(form)
        start.post(app, "/claim/add", id="C21", paragraph=para, type="event", text="ROE met DOE.")
        words = _words(start.get(app, "/claim/new", paragraph=para).text)
        assert "C21 has no verdict until the audit has finished. Add all that is missing" in words
        assert "then resume the audit: it checks the new claims too." in words

        labeler.gate = None
        start.post(app, "/audit/start", next="/run")
        start.wait(app.jobs.current)  # type: ignore[arg-type]
        assert app.jobs.current.state == "done", app.jobs.current.message  # type: ignore[union-attr]
        run = pipeline.last_run(conn)
        assert run is not None and {"C05", "C06", "C21"} < set(run["manifest"])
        assert claim_state(conn, "C21").decision is not None  # type: ignore[union-attr]
        after = _words(start.get(app, "/claim/new", paragraph=para).text)
        assert "C21 has no verdict" not in after


# ---------------------------------------------------------------- the log of pages opened


def test_the_log_keeps_the_paragraph_opened_and_never_a_search(app):
    para = _para(app, "9")
    _get(app, paragraph=para, show="unclaimed", q="secret words")
    _get(app, show="unclaimed")
    _get(app, q="secret words", show="anything")
    app.handle(Request("GET", "/claim/new", {"paragraph": "para:none"}, dict(HOST)))
    with closing(_conn(app)) as conn:
        rows = [p for (p,) in conn.execute("SELECT payload_json FROM audit_log ORDER BY seq")]
        views = [json.loads(p) for p in rows if '"page": "/claim/new"' in p or '"/claim/new"' in p]
    assert [(v.get("query"), v.get("query_left_out", 0)) for v in views[-3:]] == [
        ({"paragraph": para, "show": "unclaimed"}, 1),
        ({"show": "unclaimed"}, 0),
        (None, 2),
    ]
    assert not any("secret" in p for p in rows)
