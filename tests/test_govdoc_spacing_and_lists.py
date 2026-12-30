"""What two fresh reviewers found in the paragraph reader (2026-12-25): the space between one-line
paragraphs, scans, lists inside paragraphs, and small type at the foot of a page that is no
footnote. Every document here is drawn in the test; none comes from a real case."""

from __future__ import annotations

import random
import sqlite3
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

import pytest
from reportlab.pdfgen import canvas
from test_govdoc_attack import (
    CALLS,
    CAMERA,
    NIGHT,
    STORE,
    H,
    Page,
    W,
    draw,
    listed,
    numbered,
    read,
)

from core.db import apply_schema
from core.ingest import govdoc as g

TEXT = f"{CALLS} {STORE} {NIGHT}"
WRAPPED = 90.0, 108.0  # where an item's mark stands, and its wrapped lines


def lines(*texts: str, x: float = 72.0, gap: float = 14.4, after: float = 0.0, size: float = 12.0):
    """Each text on one line of its own, `gap` more than the pitch apart."""

    def on(p: Page) -> None:
        for t in texts:
            p.put(x, t, size=size)
            p.y += size * 1.2 + gap
        p.y += after

    return on


def seq(*parts: Callable[[Page], None]) -> Callable[[Page], None]:
    def on(p: Page) -> None:
        for part in parts:
            part(p)

    return on


def texts(result: g.GovDocIngestResult) -> list[str]:
    return [t for _, t in read(result)]


def notes(tmp_path: Path, name: str) -> dict[int, str | None]:
    """para_no -> what the claim page says beside the paragraph."""
    conn = sqlite3.connect(":memory:")
    apply_schema(conn)
    r = g.PdfGovDocIngester(clock=lambda: datetime(2026, 12, 25, tzinfo=UTC)).ingest_full(
        tmp_path / name, conn
    )
    return {p.para_no: g.page_break_note(conn, p.id) for p in r.paragraphs}


# ---------------------------------------------------------------- one-line paragraphs


@pytest.mark.parametrize(
    "ones",
    [
        ("VOSS called QUILL at 9:14 p.m.", "QUILL called VOSS back at 9:20 p.m.", "It was off."),
        ("The search ended at 7:40 a.m.", "The phone was taken to the laboratory.", "It was read."),
        ("Harlan Voss, Jr.", "Mara Quill of Tidewater Supply, Inc.", "Dana Whitlock, an agent."),
        ("The door of Apt. 3.", "The store of Quill & Co.", "Kestrel Forensics, Ltd."),
        ("The first was sent to Det.", "The second was sent by J. R.", "The third was not sent."),
        ("The case is Smith v. U.S.", "No appeal was taken.", "The time then was 4 P.M."),
    ],
)
@pytest.mark.parametrize("gap", [8.0, 14.4])
@pytest.mark.parametrize("x", [72.0, 108.0])
def test_a_blank_line_after_an_abbreviation_is_no_line_pitch(tmp_path, ones, gap, x):
    """'... at 9:14 p.m.' and a blank line: the gap was taken for the paragraph's own line pitch,
    and every paragraph after it went into the same one, with no note."""
    page = seq(
        listed([(None, TEXT)] * 2, gap=gap), lines(*ones, x=x, gap=gap), listed([(None, TEXT)])
    )
    assert texts(draw(tmp_path / "a.pdf", page)) == [TEXT, TEXT, *ones, TEXT]


def test_a_double_spaced_sentence_over_an_abbreviation_stays_whole(tmp_path):
    """A full line that ends in 'by Sgt.' in a double-spaced paragraph, whose sentence goes on over
    the next gap too."""
    sentence = (
        "Investigators asked the store for its records, and the receipts were later read by Sgt.",
        "Ruiz of the county office, who compared each of them with the list of the calls that the",
        "provider had sent, and found the same numbers in both.",
    )
    page = seq(
        listed([(None, TEXT)] * 3, gap=14.4), lines(*sentence, after=28.8), listed([(None, TEXT)])
    )
    got = texts(draw(tmp_path / "a.pdf", page))
    assert got == [TEXT, TEXT, TEXT, " ".join(sentence), TEXT]


# ---------------------------------------------------------------- scans


class Boxes(g.Tesseract):
    """Text recognition as Tesseract gives it: one box per line, around its letters only."""

    noise = 0.0

    def version(self) -> str:
        return "5"

    def words(self, page) -> list[tuple]:
        r = random.Random(1)  # noqa: S311 - the same jitter each time
        return [
            ((str(i),), [*(v + r.uniform(-self.noise, self.noise) for v in raw[:4]), raw[4]])
            for i, raw in enumerate(g._raw_lines(page))
        ]


@pytest.mark.parametrize("last", ["years.", "a man on over.", "one ear or", "(years)", "gypsy"])
@pytest.mark.parametrize("gap", [8.0, 10.0])
@pytest.mark.parametrize("noise", [0.0, 0.5])
def test_a_scans_short_last_line_does_not_widen_the_paragraph(
    tmp_path, monkeypatch, last, gap, noise
):
    """The box of 'years.' has a low top, so the step down to it reads wide."""
    monkeypatch.setattr(g, "Tesseract", Boxes)
    monkeypatch.setattr(g, "_needs_ocr", lambda page, raw: True)
    monkeypatch.setattr(g, "_invisible", lambda tp, i: True)  # the page is a picture here
    monkeypatch.setattr(Boxes, "noise", noise)
    first = lines(
        "The owner then told the agents that a second phone had been sold to the same man, and he",
        "gave them the receipt, which he had kept in the drawer under the till of the store for",
        last,
        gap=0,
        after=gap,
    )
    two = lines("Agents followed the gray car from the dock to a house on Pell Street.", gap=gap)
    r = draw(tmp_path / "a.pdf", seq(listed([(None, TEXT)] * 2, gap=gap), first, two, first, two))
    assert r.ocr_pages == (1,)
    got = texts(r)
    assert len(got) == 6 and got[3] == got[5] and got[2].endswith(last)


# ---------------------------------------------------------------- lists


def items(rows: list[tuple[str, ...]], mark: float, rest: float) -> Callable[[Page], None]:
    """Items whose wrapped lines hang, with no space between them."""

    def on(p: Page) -> None:
        for row in rows:
            for k, t in enumerate(row):
                p.put(rest if k else mark, t)
                p.y += p.pitch
        p.y += p.pitch

    return on


ENDS = [
    ("including lists of customers and of the prices they paid;", "the amounts owed; and keys;"),
    ('answered with a message that read "bring the paperwork to it."', "She did not say when."),
    ("called the number of the store in the evening, at (919)", "555-0142, and then again."),
    ("called a man the agents know (the brother of the clerk)", "Nobody at the store knew it."),
    ("went to the store on Pell Street and stayed there an hour.", "Nobody saw him leave it."),
]


@pytest.mark.parametrize("form", ["a. {}", "• {}", "(b) {}", "2) {}", "ii. {}", "- {}"])
@pytest.mark.parametrize(("end", "rest"), ENDS)
@pytest.mark.parametrize("place", [(90.0, 108.0), (108.0, 126.0), (72.0, 90.0)])
def test_a_list_item_is_not_cut_where_its_first_line_ends(tmp_path, form, end, rest, place):
    first = form.format(f"Records of the sale, which hold what QUILL and VOSS said, and {end}")
    rows = [(form.format("All records of calls;"),), (first, rest), (form.format("Checks."),)]
    page = seq(listed([(None, TEXT)] * 2, gap=14.4), items(rows, *place), listed([(None, TEXT)]))
    got = texts(draw(tmp_path / "a.pdf", page))
    assert [t for t in got if f"{first} {rest}" in t], got
    assert got[-1] == TEXT


def test_a_paragraph_set_in_under_an_item_still_opens_one(tmp_path):
    """The line after the item stands where its wrapped text would, but its next line is back at
    the text's edge."""

    def page(p: Page) -> None:
        listed([(None, TEXT)] * 3, indent=36)(p)
        p.put(
            90, "a. a call on March 4, 2026, of which the agents say that it lasted nine minutes."
        )
        p.y += p.pitch
        listed([(None, TEXT)] * 2, indent=36)(p)

    got = texts(draw(tmp_path / "a.pdf", page))
    assert got[-2:] == [TEXT, TEXT]


GOODS = ("A gray phone.", "A black phone.", "A computer.", "Two cards.", "A ledger.", "A box.")


def nested(
    at: int, count: int, *, form: str, x: float, total: int, indent: float, gap: float = 0.0
):
    """Numbered paragraphs, of which number `at` holds a numbered list of its own."""

    def on(p: Page) -> None:
        for n in range(1, total + 1):
            p.para(f"{n}. {CALLS}" + (" It lists:" if n == at else ""), indent=indent, gap=14.4)
            if n == at:
                for k in range(1, count + 1):
                    p.put(x, form.format(k, GOODS[(k - 1) % len(GOODS)]))
                    p.y += p.pitch + gap
                p.y += 14.4

    return on


@pytest.mark.parametrize("form", ["{}) {}", "{}. {}"])
@pytest.mark.parametrize(("indent", "x"), [(36.0, 144.0), (0.0, 108.0), (0.0, 144.0), (36.0, 72.0)])
@pytest.mark.parametrize(("at", "count"), [(1, 6), (2, 5), (3, 6), (5, 9), (7, 9), (8, 3)])
@pytest.mark.parametrize("gap", [0.0, 8.0])
def test_a_list_inside_a_paragraph_never_takes_the_next_number(
    tmp_path, form, indent, x, at, count, gap
):
    """The '3)' of a list in paragraph 2 was read as paragraph 3, and the real one had no number."""
    page = nested(at, count, form=form, x=x, total=8, indent=indent, gap=gap)
    got = [(n, t) for n, t in read(draw(tmp_path / "a.pdf", page)) if n is not None]
    assert [n for n, _ in got] == [str(n) for n in range(1, 9)]
    assert all(CALLS in t for _, t in got)


@pytest.mark.parametrize("at", [1, 2])
def test_a_list_longer_than_the_documents_own_count(tmp_path, at):
    """Of two paragraphs one holds a list of six: the list's column is not the document's."""
    page = nested(at, 6, form="{}) {}", x=144, total=2, indent=36)
    got = [(n, t) for n, t in read(draw(tmp_path / "a.pdf", page)) if n is not None]
    assert [n for n, _ in got] == ["1", "2"] and all(CALLS in t for _, t in got)


def test_paragraph_numbers_that_move_to_another_column_are_still_read(tmp_path):
    want = numbered(*enumerate((CALLS, STORE, NIGHT, CAMERA, STORE, CALLS), 1))
    page = seq(listed(want[:3], indent=36, gap=8), listed(want[3:], gap=8))
    assert read(draw(tmp_path / "a.pdf", page)) == want


def test_a_number_on_two_paragraphs_is_noted(tmp_path):
    want = numbered((1, CALLS), (2, STORE), (3, NIGHT), (3, CAMERA), (4, STORE))
    assert read(draw(tmp_path / "a.pdf", listed(want, gap=8))) == want
    said = notes(tmp_path, "a.pdf")
    assert [n for n, note in said.items() if note] == [3, 4]
    assert said[3] == ("another paragraph, on page 1, is also paragraph 3; check the printed pages")


# ---------------------------------------------------------------- small type at a page's foot


def foot(*rows: str, gap: float = 0.0, y: float = 640.0) -> Callable[[Page], None]:
    def on(p: Page) -> None:
        listed(numbered((1, TEXT), (2, TEXT), (3, TEXT)), gap=14.4)(p)
        p.y = y
        for t in rows:
            for k, cell in enumerate(t.split("|")):
                p.put(72 + 110 * k, cell, size=10)
            p.y += 11.5 + gap

    return on


@pytest.mark.parametrize(
    "rows",
    [
        [f"{n}|3/{n}/2026|9:{n} p.m.|0142|3 min" for n in range(12, 19)],
        ['1|3/4/2026|9:14 p.m.|VOSS|"bring the', '|||| paperwork"', "2|3/4/2026|9:16 p.m.|QUILL"],
        ["2 more tmrw", "9 pm is good", "4 of them at the store"],
        ["1 more tmrw"],
        ["21 U.S.C. § 846 Conspiracy", "18 U.S.C. § 924(c) Firearm"],
        ["40 boxes of paper", "3 phones"],
        ["12 Alder Avenue, Unit 3", "14 Alder Avenue"],
        ["* a call that was not answered"],
    ],
)
@pytest.mark.parametrize("gap", [0.0, 3.0])
@pytest.mark.parametrize("y", [420.0, 640.0])
def test_small_lines_that_open_with_a_number_stay_where_they_are_printed(tmp_path, rows, gap, y):
    """A table's rows, messages and statutes went to the footnotes at the document's end."""
    after = listed(numbered((4, CALLS), (5, STORE)), gap=8)
    r = draw(tmp_path / "a.pdf", foot(*rows, gap=gap, y=y), after)
    assert read(r)[-2:] == numbered((4, CALLS), (5, STORE))


def notes_at_foot(k: int, *, rule: bool = False) -> Callable[[Page], None]:
    def on(p: Page) -> None:
        listed(numbered((2 * k + 1, CALLS), (2 * k + 2, STORE)), gap=8)(p)
        if rule:
            p.c.line(72, H - 678, 216, H - 678)
        p.y, p.size, p.pitch = 690, 10, 11.5
        p.para(f"{k + 1} See Report No. 12, at 4, for the full list.")

    return on


def test_footnotes_with_no_mark_in_the_text_that_count_on(tmp_path):
    r = draw(tmp_path / "a.pdf", *(notes_at_foot(k) for k in range(3)))
    assert [t[:5] for t in texts(r)[-3:]] == ["1 See", "2 See", "3 See"]


def test_a_footnote_with_no_mark_in_the_text_under_a_drawn_line(tmp_path):
    r = draw(tmp_path / "a.pdf", notes_at_foot(0, rule=True), listed(numbered((3, CALLS))))
    assert read(r)[-1] == (None, "1 See Report No. 12, at 4, for the full list.")


def marked_page(notes_: list[tuple[str, ...]], *, rest: float = 88.0) -> Callable[[Page], None]:
    """Three marks in the text and three footnotes whose wrapped lines hang."""

    def on(p: Page) -> None:
        for n in (1, 2, 3):
            text = f"{n}. {CALLS}"
            p.put(72, text)
            x = 72 + p.c.stringWidth(text, p.font, p.size)
            p.put(x, str(n), size=7, rise=4)
            p.y += 26
        p.c.line(72, H - 640, 216, H - 640)
        p.y = 652
        for row in notes_:
            for k, t in enumerate(row):
                p.put(rest if k else 72, t, size=10)
                p.y += 11.5

    return on


@pytest.mark.parametrize("wrap", ["2 on or about April 12.", "3 minutes later.", "1 of them."])
@pytest.mark.parametrize("rest", [72.0, 88.0])
@pytest.mark.parametrize("last", [0, 1, 2])
def test_a_footnotes_wrapped_line_that_opens_with_a_number(tmp_path, wrap, rest, last):
    """'... SUBJECT ACCOUNT' / '2 on or about April 12': footnotes 1 and 2 were read as one, as the
    line looked like the footnotes' first."""
    body = [
        ("1  The provider keeps such messages for ninety days.",),
        ("2  The store closed in May of that year.",),
        ("3  The clerk was not asked about it.",),
    ]
    body[last] = (body[last][0].rstrip(".") + " and it was met by SUBJECT ACCOUNT", wrap)
    got = texts(draw(tmp_path / "a.pdf", marked_page(body, rest=rest)))
    assert got[3:] == [" ".join(" ".join(row).split()) for row in body]


def test_a_typed_rule_over_a_footnote_is_listed(tmp_path):
    """Under a page mostly of small quotations only the document's type size tells the footnote,
    and the rule above it was in no paragraph and not among the lines left out."""

    def page(p: Page) -> None:
        p.para(f"1. {CALLS} [1]", gap=14.4)
        for _ in range(4):
            for _, t in p.wrap(TEXT, 108):
                p.put(108, t, size=10)
                p.y += 11.5
            p.y += 14.4
        p.y = 690
        p.put(72, "_" * 24)
        p.put(72, "1. The provider keeps such messages for ninety days.", size=10, rise=-14)

    r = draw(tmp_path / "a.pdf", page, listed(numbered((2, TEXT), (3, TEXT), (4, TEXT)), gap=8))
    printed = [(p.page, ln.text) for p in r.pages for ln in p.lines]
    held = {(p.page, t) for p in r.paragraphs for t in p.text.split("\n")}
    assert [x for x in printed if x not in held] == [(1, "_" * 24)]
    assert (1, "_" * 24) in r.furniture


# ---------------------------------------------------------------- long logs


def test_a_long_log_of_one_number_is_read_in_one_pass(tmp_path, monkeypatch):
    """421 pages whose lines all open '12. ' took 48 s: every line read all the others."""

    def looks(pages: int) -> int:
        c = canvas.Canvas(str(tmp_path / "a.pdf"), pagesize=(W, H), invariant=1)
        for _ in range(pages):
            for k in range(40):
                c.drawString(72, H - 90 - 14.4 * k, "12. Call from VOSS to QUILL that week.")
            c.showPage()
        c.save()
        calls = 0
        real = abs

        def counted(x):
            nonlocal calls
            calls += 1
            return real(x)

        monkeypatch.setattr(g, "abs", counted, raising=False)
        g.PdfGovDocIngester().parse(tmp_path / "a.pdf")
        return calls

    few, many = looks(6), looks(24)
    assert many < 6 * few
