"""Layouts found by an attack on the paragraph reader (2026-12-24): affidavits drawn by a
generator that knows its own paragraphs, read, and compared. Each test draws one layout the
reader got wrong. Every document here is drawn in the test; none comes from a real case."""

from __future__ import annotations

import sqlite3
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

import pytest
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.pdfgen import canvas

from core.db import apply_schema
from core.ingest.govdoc import CutEnds, GovDocIngestResult, PdfGovDocIngester, cut_ends

W, H = 612.0, 792.0
LEFT, RIGHT = 72.0, 540.0
ROMAN, BOLD = "Times-Roman", "Times-Bold"

CALLS = "The extraction shows 41 outgoing calls to a number ending in 0122 during that week."
STORE = (
    "Investigators obtained the store's records by subpoena and compared the two lists of calls."
)
NIGHT = "Nobody at the store could say who had carried the phone on the night of March 3, 2026."
CAMERA = "A camera over the loading dock recorded one person at the side door shortly before ten."


@dataclass
class Page:
    """Draws lines down a page and keeps count of where it is."""

    c: canvas.Canvas
    y: float = 90.0
    size: float = 12.0
    pitch: float = 14.4
    font: str = ROMAN
    left: float = LEFT
    right: float = RIGHT
    ends: list[str] = field(default_factory=list)

    def put(self, x: float, text: str, *, size: float | None = None, font: str = "", rise=0.0):
        self.c.setFont(font or self.font, size or self.size)
        self.c.drawString(x, H - self.y + rise, text)

    def wrap(self, text: str, first: float) -> list[tuple[float, str]]:
        lines, x, cur = [], first, ""
        for word in text.split():
            more = f"{cur} {word}".strip()
            if cur and x + stringWidth(more, self.font, self.size) > self.right:
                lines.append((x, cur))
                x, cur = self.left, word
            else:
                cur = more
        return [*lines, (x, cur)]

    def para(self, text: str, *, indent: float = 0.0, gap: float = 0.0) -> None:
        for x, line in self.wrap(text, self.left + indent):
            self.put(x, line)
            self.y += self.pitch
        self.y += gap


def draw(path: Path, *pages: Callable[[Page], None], **style) -> GovDocIngestResult:
    c = canvas.Canvas(str(path), pagesize=(W, H), invariant=1)
    for page in pages:
        page(Page(c, **style))
        c.showPage()
    c.save()
    return PdfGovDocIngester(clock=lambda: datetime(2026, 12, 24, tzinfo=UTC)).parse(path)


def read(result: GovDocIngestResult) -> list[tuple[str | None, str]]:
    """(printed number, text) of each paragraph, a page break inside one folded."""
    out: dict[int, tuple[str | None, str]] = {}
    for p in result.paragraphs:
        label, text = out.get(p.para_no, (p.label, ""))
        out[p.para_no] = (label, f"{text} {' '.join(p.text.split())}".strip())
    return list(out.values())


def numbered(*items: tuple[int, str], form: str = "{}. {}") -> list[tuple[str | None, str]]:
    return [(str(n), form.format(n, text)) for n, text in items]


def listed(want: list[tuple[str | None, str]], *, indent=0.0, gap=0.0) -> Callable[[Page], None]:
    def on(p: Page) -> None:
        for _, text in want:
            p.para(text, indent=indent, gap=gap)

    return on


# ---------------------------------------------------------------- printed numbers


@pytest.mark.parametrize("indent", [0.0, 36.0])
@pytest.mark.parametrize(
    "ns", [(1, 2, 3, 5, 6), (1, 2, 3, 3, 4), (14, 15, 16, 17, 20, 21)], ids=["skip", "twice", "14"]
)
def test_a_skipped_or_repeated_number_with_no_space_between(tmp_path, ns, indent):
    """'3.' then '5.': every later paragraph was read as part of the third, with no note."""
    want = numbered(*zip(ns, (CALLS, STORE, NIGHT, CAMERA, STORE, CALLS), strict=False))
    assert read(draw(tmp_path / "a.pdf", listed(want, indent=indent))) == want


def test_a_pilcrow_before_the_number(tmp_path):
    texts = (f"{CALLS} {STORE}", NIGHT, f"{CAMERA} {CALLS}", STORE)
    want = numbered(*enumerate(texts, 1), form="¶ {}. {}")
    assert read(draw(tmp_path / "a.pdf", listed(want))) == want


def test_numbers_from_14_when_a_footnote_is_numbered_1(tmp_path):
    """A footnote's '1.' made the numbering start at 1, so none of the paragraphs had one."""
    want = numbered(*enumerate((CALLS, STORE, NIGHT, CAMERA), 14))

    def page(p: Page) -> None:
        listed(want, indent=36, gap=8)(p)
        p.y, p.size, p.pitch = 660, 9, 10.8
        p.para("1. See Report No. 12, at 4.")
        p.para("2. All times are given in local time.")

    got = read(draw(tmp_path / "a.pdf", page))
    assert got[:4] == want


def test_a_numbered_paragraph_is_no_footnote(tmp_path):
    """The footnotes' numbers are the paragraphs' too: the block of footnotes starts at the
    footnote numbered 1, never at a paragraph."""
    want = numbered(*enumerate((CALLS, STORE, NIGHT, CAMERA), 1))

    def page(p: Page) -> None:
        for i, (_, text) in enumerate(want, 1):
            p.para(text, indent=36)
            x, line = p.wrap(text, LEFT + 36)[-1]
            p.put(x + stringWidth(line, ROMAN, 12), str(i), size=7, rise=p.pitch + 5)
        p.y, p.size, p.pitch = 640, 10.8, 11.4
        p.c.line(LEFT, H - 628, LEFT + 144, H - 628)
        for i in range(1, 5):
            p.para(f"{i}. See Report No. {i}2, at 4. All times are given in local time.")

    got = read(draw(tmp_path / "a.pdf", page, pitch=16.0))
    assert [n for n, _ in got[:4]] == ["1", "2", "3", "4"]
    assert [t for _, t in got[4:]][0].startswith("1. See Report")


HEAD = "PROBABLE CAUSE"


def _underlined(p: Page, text: str, below: float) -> None:
    p.put(LEFT, text)
    p.c.line(LEFT, H - p.y - below, LEFT + stringWidth(text, ROMAN, p.size), H - p.y - below)
    p.y += p.pitch


@pytest.mark.parametrize("below", [1.5, 3.0, 5.0])
@pytest.mark.parametrize("size", [9.0, 12.0])
@pytest.mark.parametrize("form", ["{}. {}", "{}) {}", "¶ {}. {}"])
def test_paragraphs_under_an_underlined_heading_are_no_footnote(tmp_path, below, size, form):
    """The page before ends in a footnote with no full stop. Everything under the heading's own
    underline was stored as the rest of that footnote."""
    want = numbered(*enumerate((CALLS, STORE, NIGHT), 5), form=form)

    def one(p: Page) -> None:
        listed(numbered(*enumerate((CALLS, STORE, NIGHT), 1), form=form), gap=8)(p)
        p.para(form.format(4, "It rang.¹"))
        p.y, p.size = 660, size
        p.put(LEFT, "¹ Available at https://www.example.org/method")

    def two(p: Page) -> None:
        _underlined(p, HEAD, below)
        p.y += 6
        listed(want, gap=8)(p)

    got = read(draw(tmp_path / "a.pdf", one, two))
    assert got[-5:-1] == [(None, HEAD), *want]
    assert got[-1] == (None, "¹ Available at https://www.example.org/method")


@pytest.mark.parametrize("size", [9.0, 12.0])
def test_a_signature_under_its_line_is_no_footnote(tmp_path, size):
    def one(p: Page) -> None:
        p.para(f"1. {CALLS}¹")
        p.y, p.size = 660, size
        p.put(LEFT, "¹ The times are those the report lists, as shown on")

    def two(p: Page) -> None:
        p.para(f"2. {STORE} {CAMERA} {NIGHT}", gap=40)
        p.c.line(LEFT, H - p.y, LEFT + 180, H - p.y)
        p.y += 14
        p.para("SA John Roe")

    got = read(draw(tmp_path / "a.pdf", one, two))
    assert got[1][0] == "2" and (None, "SA John Roe") in got


@pytest.mark.parametrize("mark", ["40 m²", "raised", "all of them,²"])
@pytest.mark.parametrize("line", ["under the heading", "across the text"])
def test_paragraphs_under_a_drawn_line_are_no_footnotes(tmp_path, mark, line):
    """A 2 in the text above, a drawn line, and a paragraph that opens with '2.'. A footnote so
    numbered is set smaller than the text."""
    want = numbered(*enumerate((STORE, NIGHT, CAMERA), 2))

    def page(p: Page) -> None:
        text = f"1. The room measures {'40 m' if mark == 'raised' else mark}"
        p.put(LEFT, text)
        x = LEFT + stringWidth(text, ROMAN, 12)
        if mark == "raised":
            p.put(x, "2", size=7, rise=5)
        p.put(x + 8, "and was locked.")
        p.y += p.pitch + 8
        if line == "under the heading":
            _underlined(p, HEAD, 1.5)
        else:
            p.put(LEFT, HEAD)
            p.c.line(LEFT, H - p.y - 12, LEFT + 144, H - p.y - 12)
            p.y += p.pitch + 6
        p.y += 6
        listed(want, gap=8)(p)

    got = read(draw(tmp_path / "a.pdf", page))
    assert got[1:] == [(None, HEAD), *want]


def test_a_note_under_a_table_does_not_take_the_text_below_it(tmp_path):
    want = numbered(*enumerate((STORE, NIGHT), 2))

    def page(p: Page) -> None:
        p.para(f"1. {CAMERA} {CALLS} {STORE}¹", gap=12)
        p.put(LEFT, "¹ Times are local.")
        p.y += 28
        listed(want, gap=8)(p)

    got = read(draw(tmp_path / "a.pdf", page))
    assert got == [("1", f"1. {CAMERA} {CALLS} {STORE}¹"), (None, "¹ Times are local."), *want]


@pytest.mark.parametrize(
    ("form", "size"),
    [*((f, 9.0) for f in ("{}. {}", "{}) {}", "({}) {}", "[{}] {}", "{} {}")), ("{} {}", 12.0)],
)
def test_a_footnote_and_its_end_on_the_next_page(tmp_path, form, size):
    """As Writer sets them: a drawn line close under the text, the end of the page before's note
    under it, then the page's own. In the text's own type only a plain number opens one: a
    numbered line of that size is a paragraph for all the reader can tell."""
    times = "Times are as shown on the phone, and the examiner has not verified the clock of"

    def one(p: Page) -> None:
        p.para(f"1. {CALLS}¹ {STORE}")
        p.c.line(LEFT, H - 640, LEFT + 117, H - 640)
        p.y, p.size = 652, size
        p.put(LEFT, form.format(1, times))

    def two(p: Page) -> None:
        p.para(f"2. {NIGHT} It rang.²")
        p.c.line(LEFT, H - 640, LEFT + 117, H - 640)
        p.y, p.size = 652, size
        p.put(LEFT, "any device.")
        p.y += 13
        p.put(LEFT, form.format(2, "Two rang."))

    assert read(draw(tmp_path / "a.pdf", one, two)) == [
        ("1", f"1. {CALLS} {STORE}"),
        ("2", f"2. {NIGHT} It rang."),
        (None, f"{form.format(1, times)} any device."),
        (None, form.format(2, "Two rang.")),
    ]


# ---------------------------------------------------------------- where a paragraph ends


def test_paragraphs_with_no_space_no_indent_and_no_number(tmp_path):
    """Only the short last line shows the end: one page was one paragraph."""
    texts = [f"{CALLS} {NIGHT}", f"{STORE} {CAMERA}", f"{NIGHT} {STORE}", f"{CAMERA} {CALLS}"]
    want = [(None, t) for t in texts]
    assert read(draw(tmp_path / "a.pdf", listed(want))) == want


def test_a_short_line_inside_a_paragraph_where_space_parts_paragraphs(tmp_path):
    """A line the writer broke early is no new paragraph in a document that sets its paragraphs
    apart with space."""

    def page(p: Page) -> None:
        for n in (1, 2, 3, 4):
            p.para(f"{n}. Item {n} holds one contact.")
            p.para(f"{STORE} {CAMERA}", gap=10)

    want = numbered(*((n, f"Item {n} holds one contact. {STORE} {CAMERA}") for n in range(1, 5)))
    assert read(draw(tmp_path / "a.pdf", page)) == want


def test_a_heading_in_bold_capitals_and_small_letters(tmp_path):
    """'The Target Phone' in bold, no space around it, was read into the paragraph above."""
    want = numbered(*enumerate((CALLS, STORE, NIGHT), 1))

    def page(p: Page) -> None:
        for i, (_, text) in enumerate(want):
            p.para(text, indent=36)
            if i == 1:
                p.put(LEFT, "The Target Phone", font=BOLD)
                p.y += p.pitch

    assert read(draw(tmp_path / "a.pdf", page)) == [
        *want[:2], (None, "The Target Phone"), want[2]
    ]  # fmt: skip


def test_a_table_set_tighter_than_the_text(tmp_path):
    """The table's line spacing was taken for the page's, so every line of double-spaced text
    after a full stop opened a paragraph."""
    text = f"4. {CALLS} {STORE} {NIGHT} {CAMERA} {CALLS} {STORE}"

    def page(p: Page) -> None:
        p.para(text, gap=14)
        p.pitch = 13.0
        for i in range(9):
            p.put(LEFT, str(i + 1))
            p.put(LEFT + 60, f"3/{i + 1}/2026")
            p.put(LEFT + 200, f"(212) 555-01{i}0")
            p.y += p.pitch

    got = read(draw(tmp_path / "a.pdf", page, pitch=27.0))
    assert got[0][1] == text


@pytest.mark.parametrize(
    ("before", "after"),
    [("I read Report No.", "593-4459 that day."), ("A call was made to (754)", "555-3125 then.")],
)
def test_a_number_is_never_cut_at_a_page_break(tmp_path, before, after):
    """'Report No.' and 'to (754)' look like the end of a sentence."""

    def one(p: Page) -> None:
        for text in (f"{STORE} {CAMERA}", f"{NIGHT} {CALLS}", before):
            p.para(text, gap=8)

    def two(p: Page) -> None:
        for text in (after, f"{CALLS} {STORE}", f"{CAMERA} {NIGHT}"):
            p.para(text, gap=8)

    got = read(draw(tmp_path / "a.pdf", one, two))
    assert got[2] == (None, f"{before} {after}")


# ---------------------------------------------------------------- page breaks


def _pages(first: list[tuple[str, float]], last: list[tuple[str, float]]):
    def one(items: list[tuple[str, float]]) -> Callable[[Page], None]:
        def on(p: Page) -> None:
            for text, indent in items:
                p.para(text, indent=indent)

        return on

    return one(first), one(last)


def test_a_page_break_between_two_sentences_of_an_indented_paragraph(tmp_path):
    """Paragraphs open with an indent, so a line at the edge after a full line goes on with the
    paragraph before."""
    line = "The clerk kept a list."
    while stringWidth(f"{line} The", ROMAN, 12) < RIGHT - LEFT:
        line = line.replace("a ", "a long ", 1)
    first = [(f"{n}. {STORE} {CAMERA}", 36.0) for n in (1, 2, 3)]
    last = [(CALLS, 0.0), (f"4. {STORE} {CAMERA}", 36.0)]
    got = read(draw(tmp_path / "a.pdf", *_pages([*first, (f"{line}", 0.0)], last)))
    joined = [t for n, t in got if n == "3"][0]
    assert joined == f"3. {STORE} {CAMERA} {line} {CALLS}"


def test_a_header_on_one_page_only_does_not_cut_the_sentence(tmp_path):
    def one(p: Page) -> None:
        for n in (1, 2, 3):
            p.para(f"{n}. {STORE}", gap=8)
        p.para("4. The phone was found on the floor of the car and was", gap=0)

    def two(p: Page) -> None:
        p.y = 52
        p.put(LEFT, "Affidavit, continued", size=9)
        p.y = 90
        p.para("given to the front desk.", gap=8)
        p.para(f"5. {STORE}")

    got = read(draw(tmp_path / "a.pdf", one, two))
    assert got[3][1] == (
        "4. The phone was found on the floor of the car and was given to the front desk."
    )


def test_a_page_number_close_under_the_footnotes(tmp_path):
    """The number is no part of the last note, and does not hide where the notes begin."""

    def page(k: int) -> Callable[[Page], None]:
        def on(p: Page) -> None:
            for n in (2 * k + 1, 2 * k + 2):
                p.para(f"{n}. {STORE} {NIGHT}", gap=8)
            y = p.y
            p.y, p.size, p.pitch = 690, 10.8, 12
            p.para(f"{k + 1} See Report No. 12, at 4, for the full list.")
            p.y, p.size = 715, 12
            p.put(W / 2, str(k + 1))
            p.y = y

        return on

    r = draw(tmp_path / "a.pdf", page(0), page(1), page(2))
    texts = [t for _, t in read(r)]
    assert not any(t in {"1", "2", "3"} or t[-2:] in {" 1", " 2", " 3"} for t in texts)
    assert [n for n, _ in read(r)][:6] == ["1", "2", "3", "4", "5", "6"]


def test_line_numbers_beside_a_footer_that_reaches_further_left(tmp_path):
    """Pleading paper whose last numbers stand beside the footer, which starts left of the text:
    the numbers 1 to 26 were read as a paragraph."""

    def page(k: int) -> Callable[[Page], None]:
        def on(p: Page) -> None:
            for n in range(1, 29):
                p.y = 90 + 23 * (n - 1)
                p.put(64, str(n))
            p.y = 90 + 23 * 27
            p.put(72, f"AFFIDAVIT OF J. DOE - {k}", size=9)
            p.y = 90
            p.para(f"{k}. {STORE} {CAMERA} {NIGHT} {CALLS}")

        return on

    got = read(draw(tmp_path / "a.pdf", page(1), page(2), pitch=23.0, left=90.0))
    assert got == numbered(*((k, f"{STORE} {CAMERA} {NIGHT} {CALLS}") for k in (1, 2)))


def test_the_end_of_a_sentence_that_two_pages_share_is_no_header(tmp_path):
    """Two pages that open with the same last words, a gap below: 'numbers without a saved
    name.' was left out of both paragraphs as a running header."""

    def page(k: int) -> Callable[[Page], None]:
        def on(p: Page) -> None:
            if k:
                p.para("numbers without a saved name.", gap=12)
            p.para(f"{2 * k + 1}. {STORE} {CAMERA}", gap=12)
            p.para(f"{2 * k + 2}. The chat of May {k + 3} had 7 members, two of them", gap=12)

        return on

    texts = [t for _, t in read(draw(tmp_path / "a.pdf", page(0), page(1), page(2)))]
    assert sum(t.endswith("two of them numbers without a saved name.") for t in texts) == 2


def test_table_rows_in_small_type_at_the_top_of_two_pages_stay(tmp_path):
    def page(k: int) -> Callable[[Page], None]:
        def on(p: Page) -> None:
            p.y = 60
            p.put(LEFT, f"3/{k + 1}/2026", size=9)
            p.put(LEFT + 200, f"(212) 555-01{k}0", size=9)
            p.y = 90
            for n in (2 * k + 1, 2 * k + 2):
                p.para(f"{n}. {STORE} {CAMERA}", gap=12)

        return on

    texts = " ".join(t for _, t in read(draw(tmp_path / "a.pdf", page(0), page(1))))
    assert "3/1/2026" in texts and "3/2/2026" in texts


# ---------------------------------------------------------------- text near the page's edge


SEEN = "The phone was seized on March 3, 2026, and was sealed in a bag at the scene."


def _placed(*lines: tuple[float, str, float]) -> Callable[[Page], None]:
    """Lines at (height, words, type size)."""

    def on(p: Page) -> None:
        for y, text, size in lines:
            p.y = y
            p.put(LEFT, text, size=size)

    return on


@pytest.mark.parametrize(
    "lines",
    [
        [
            "2. The records show that each of the calls to ROE, which are on the sheet at",
            "page 2 of the exhibit, was not answered, and that none of the messages there",
            "was sent from the phone.",
        ],
        ["2. The photograph on page 2 of the report was never sent from the phone", "to DOE."],
        ["2. The officer counted the texts that DOE did not answer on May 1 - 2", "and May 3."],
        ["2. None of the photographs was sent to the number that is printed on", "page 2"],
        ["2. The call is listed in the row that the report prints as", "HCSO_0004312"],
        ["2. The calls were made in January and February of", "2026"],
    ],
)
@pytest.mark.parametrize("foot", [False, True])
def test_a_line_of_a_sentence_that_names_its_page_is_no_header(tmp_path, lines, foot):
    """'page 2 of the exhibit, was not answered ...' stands in the margin of page 2: it was left
    out of the sentence as a header, and nothing said so."""
    top = 780 - 13 * len(lines) if foot else 48
    at = _placed(*((top + 13 * i, t, 11.0) for i, t in enumerate(lines)))
    r = draw(tmp_path / "a.pdf", _placed((100, f"1. {SEEN}", 11.0)), at)
    assert r.furniture == ()
    assert " ".join(t for _, t in read(r)[1:]) == " ".join(lines)


def test_a_numbered_line_with_space_below_that_names_its_page_is_no_header(tmp_path):
    item = "2. The photograph is on page 2"
    page = _placed((50, item, 11.0), (80, f"3. {SEEN}", 11.0))
    r = draw(tmp_path / "a.pdf", _placed((100, f"1. {SEEN}", 11.0)), page)
    assert (r.furniture, read(r)[1]) == ((), ("2", item))


@pytest.mark.parametrize(
    "said", ["Do not bring the money tonight", "Page 2 is gone", "The list is on page 2"]
)
@pytest.mark.parametrize("top", [48, 80])
def test_a_quoted_message_at_the_top_of_a_page_is_no_header(tmp_path, said, top):
    """In smaller type, a gap below, after a page that stopped inside its sentence: it was left
    out as a header printed on one page only."""
    first = _placed(
        (top, f"1. {SEEN}", 11.0),
        (top + 14, "2. At 9:14 the user of the phone sent DIAZ a message that reads", 11.0),
    )
    page = _placed(
        (top, said, 9.0), (top + 28, "and DIAZ did not answer it.", 11.0), (200, f"3. {SEEN}", 11.0)
    )
    r = draw(tmp_path / "a.pdf", first, page)
    assert r.furniture == ()
    assert said in " ".join(t for _, t in read(r))


def test_a_one_line_paragraph_in_the_margin_shows_that_the_margin_holds_text(tmp_path):
    """Page 1 opens as high as the message on page 2, with a paragraph of one line."""
    end = "2. At 9:14 the user of the phone sent DIAZ a message that reads"
    first = _placed((40, "1. DOE was home.", 11.0), (74, end, 11.0))
    page = _placed(
        (40, "Do not bring the money", 8.0),
        (74, "and DIAZ did not answer it.", 11.0),
        (108, f"3. {SEEN}", 11.0),
    )
    assert draw(tmp_path / "a.pdf", first, page).furniture == ()


def test_two_quoted_messages_at_the_top_of_two_pages_are_no_headers(tmp_path):
    def page(n: int, said: str) -> Callable[[Page], None]:
        return _placed((80, said, 9.0), (108, f"{n}. {SEEN}", 11.0))

    first = _placed((80, f"1. {SEEN}", 11.0))
    r = draw(tmp_path / "a.pdf", first, page(2, "Do not bring it"), page(3, "Call me"))
    assert r.furniture == ()


def test_numbered_headings_at_the_top_of_two_pages_are_no_headers(tmp_path):
    pages = [_placed((90, f"Count {n}", 11.0), (118, f"{n}. {SEEN}", 11.0)) for n in (1, 2)]
    r = draw(tmp_path / "a.pdf", *pages)
    assert [t for _, t in read(r)][::2] == ["Count 1", "Count 2"]


def test_a_header_that_names_its_page_on_one_page_only_is_still_left_out(tmp_path):
    for i, header in enumerate(["Affidavit of J. Doe, Page 2", "AFFIDAVIT OF J. DOE - 2"]):
        page = _placed((40, header, 9.0), (100, f"2. {SEEN}", 11.0))
        r = draw(tmp_path / f"{i}.pdf", _placed((100, f"1. {SEEN}", 11.0)), page)
        assert r.furniture == ((2, header),)


# ---------------------------------------------------------------- odd marks and numbers


def test_a_raised_number_and_symbol_together_can_be_imported(tmp_path):
    """'2,*' was read as two numbers, and the import stopped with an error."""

    def page(p: Page) -> None:
        a = "1. The log shows four calls"
        p.put(LEFT, a)
        p.put(LEFT + stringWidth(a, ROMAN, 12) + 0.5, "2,*", size=7, rise=4.5)
        p.put(LEFT + stringWidth(a, ROMAN, 12) + 12, " on that day.")

    r = draw(tmp_path / "a.pdf", page)
    assert read(r)[0][1] == "1. The log shows four calls 2,* on that day."
    assert r.raised == ((1, 1, "2,*"),)


@pytest.mark.parametrize(
    "at_the_edge",
    [
        ("Exhibit #", "Exhibit 4"),  # both have the shape 'exhibit #'
        ("# 2 of 3", "1 2 of #"),
        ("\u00b2", "\u00b3"),  # digits to str.isdigit, but no number to int()
        ("1\u00b2", "2"),
        ("9" * 4400, "9" * 4400),
        ("Page " + "9" * 4400, "Page 2"),
    ],
)
@pytest.mark.parametrize("y", [40, 80, 740])
def test_odd_numbers_at_the_edge_of_two_pages_can_be_imported(tmp_path, at_the_edge, y):
    pages = [
        _placed((y, edge, 9.0), (120, f"{n}. {SEEN}", 11.0))
        for n, edge in enumerate(at_the_edge, 1)
    ]
    r = draw(tmp_path / "a.pdf", *pages)
    texts = " ".join(t for _, t in read(r))
    assert all(f"{n}. {SEEN}" in texts for n in (1, 2))


# ---------------------------------------------------------------- the characters themselves


def test_a_word_printed_in_two_pieces_is_one_word(tmp_path):
    """Two runs that touch ('Cl' and 'icked') are one word."""

    def page(p: Page) -> None:
        p.put(LEFT, "The user Cl")
        p.put(LEFT + stringWidth("The user Cl", ROMAN, 12), "icked the link in the message.")

    assert read(draw(tmp_path / "a.pdf", page)) == [
        (None, "The user Clicked the link in the message.")
    ]


def test_an_area_keeps_its_power_when_the_page_has_that_footnote(tmp_path):
    """'76 m' and a raised 2 is an area, though footnote 2, marked '[2]', is on the page: the 2
    was left out as that footnote's mark."""

    def page(p: Page) -> None:
        a = "1. The unit measured 76 m"
        p.put(LEFT, a)
        x = LEFT + stringWidth(a, ROMAN, 12)
        p.put(x, "2", size=7, rise=5)
        p.put(x + 6, "and was rented on May 3, 2026.")
        p.y += p.pitch
        p.put(LEFT, "It was locked.[2]")
        p.y, p.size = 680, 9
        p.put(LEFT, "[2] See Report No. 12, at 4.")

    text = read(draw(tmp_path / "a.pdf", page))[0][1]
    assert text == "1. The unit measured 76 m 2 and was rented on May 3, 2026. It was locked.[2]"


def test_an_area_whose_number_ended_the_line_before_keeps_its_power(tmp_path):
    def page(p: Page) -> None:
        p.para("1. The clerk said that the tower on the ridge covers an area of about 9", gap=0)
        p.put(LEFT, "km")
        p.put(LEFT + stringWidth("km", ROMAN, 12), "2", size=7, rise=5)
        p.put(LEFT + stringWidth("km", ROMAN, 12) + 6, "around the store.")
        p.y, p.size = 680, 9
        p.put(LEFT, "2", size=5, rise=4)
        p.put(LEFT + 6, "See Report No. 12, at 4.")

    assert "about 9 km 2 around the store." in read(draw(tmp_path / "a.pdf", page))[0][1]


def test_a_header_printed_among_the_lines_of_the_text_is_not_in_the_paragraph(tmp_path):
    """The file draws the page's header after the first line: the paragraph, one piece of the
    page's text, held the header as well as its own words."""

    def page(k: int) -> Callable[[Page], None]:
        def on(p: Page) -> None:
            lines = p.wrap(f"{k}. {STORE} {CAMERA} {NIGHT}", LEFT)
            for i, (x, line) in enumerate(lines):
                p.put(x, line)
                if i == 0:
                    y, p.y = p.y, 40
                    p.put(LEFT, "State v. Doe", size=9)
                    p.y = y
                p.y += p.pitch

        return on

    r = draw(tmp_path / "a.pdf", page(1), page(2))
    assert read(r) == numbered(*((k, f"{STORE} {CAMERA} {NIGHT}") for k in (1, 2)))
    assert [t for _, t in r.furniture] == ["State v. Doe"] * 2
    for p in r.paragraphs:
        assert r.pages[p.page - 1].text[p.char_start : p.char_end] == p.text


def test_a_letter_in_reach_of_two_runs_is_read_once(tmp_path):
    """Two runs whose boxes overlap by a point: 'on (  (Message 4)' had its bracket twice."""

    def page(p: Page) -> None:
        a = "The message was sent on "
        p.put(LEFT, a)
        p.put(LEFT + stringWidth(a, ROMAN, 12) - 1, "(Message 4) in July.")

    assert read(draw(tmp_path / "a.pdf", page)) == [
        (None, "The message was sent on (Message 4) in July.")
    ]


# ---------------------------------------------------------------- half sentences


def test_a_sentence_cut_after_a_semicolon_is_seen(tmp_path):
    """'calls; messages;' / 'and photographs ...' went to the model as two sentences with no
    note, as if the second were an item of a list. A list's own items are no cut."""
    conn = sqlite3.connect(tmp_path / "t.db")
    apply_schema(conn)
    rows = [
        ("1", "1. The search covered three kinds of record: calls; messages;"),
        (None, "and photographs dated after June 7, 2023."),
        ("2", "2. The warrant names:"),
        (None, "the phone;"),
        (None, "the tablet; and"),
        (None, "the charger."),
    ]
    conn.execute(
        "INSERT INTO sources (id, kind, fidelity, extraction_type, file_name, sha256, tool_name,"
        " tool_version, imported_at_utc) VALUES ('s', 'govdoc', 'unknown', 'not_applicable',"
        " 'a.pdf', ?, 't', '1', '2026-12-24T00:00:00Z')",
        ("0" * 64,),
    )
    conn.execute(
        "INSERT INTO govdocs (id, source_id, title, doc_kind) VALUES ('g', 's', 'A', 'affidavit')"
    )
    for n, (label, text) in enumerate(rows, 1):
        conn.execute(
            "INSERT INTO govdoc_paragraphs (id, govdoc_id, page, para_no, label, char_start,"
            " char_end, text, ocr) VALUES (?, 'g', 1, ?, ?, 0, ?, ?, 0)",
            (f"p{n}", n, label, len(text), text),
        )
    assert cut_ends(conn, "g") == {1: CutEnds(ends=True), 2: CutEnds(opens=True)}
