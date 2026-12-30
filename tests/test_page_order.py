"""The order in which a page's words are read, and what is said of those that are not: the faults
that fresh readers found in made-up documents of their own (three review rounds of 2026-12-30).
Every document here is drawn in the test."""

from __future__ import annotations

import re
import sqlite3

import pypdfium2.raw as pdfium_c
import pytest
from PIL import Image, ImageDraw
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas

from core.ingest import govdoc as g
from core.ingest import pdf_page, scan_page
from core.ingest.scan_page import Word
from tests.test_govdoc_pages import (
    AGENT,
    SENT,
    Draw,
    H,
    Reads,
    W,
    _note,
    over,
    parse,
    said,
    scan,
    stored,
    typed,
    write,
)

FULL = "REYES told the agents that he had sold the phone to a man he did not know"


def put(*items: tuple, font: str = "Times-Roman", size: float = 12) -> Draw:
    """Each (from the left, from the top, words), drawn in the order given."""

    def on(c: canvas.Canvas) -> None:
        for x, top, words, *own in items:
            c.setFont(font, own[0] if own else size)
            c.drawString(x, H - top, words)

    return on


def lines(*at: tuple[float, float, float, float]) -> Draw:
    def on(c: canvas.Canvas) -> None:
        for x0, y0, x1, y1 in at:
            c.line(x0, H - y0, x1, H - y1)

    return on


def text(r: g.GovDocIngestResult) -> str:
    return " ".join(t for _, _, t in said(r))


def in_order(whole: str, *parts: str) -> None:
    at = [whole.index(p) for p in parts]
    assert at == sorted(at), whole


def kinds(r: g.GovDocIngestResult) -> list[str]:
    return [x.what for x in r.not_read]


def sees(monkeypatch, *items: tuple, wide: float = 6.0) -> None:
    """Text recognition that reads each (from the left, from the top, words) as one line."""

    def words(self, page) -> list[tuple]:
        out = []
        for i, (x, top, t) in enumerate(items):
            for m in re.finditer(r"\S+", t):
                box = [x + wide * m.start(), top - 9, x + wide * m.end() - 1, top, m.group()]
                out.append(((str(i),), box))
        return out

    monkeypatch.setattr(Reads, "words", words)
    monkeypatch.setattr(g, "Tesseract", Reads)


def picture(im: Image.Image) -> Draw:
    return lambda c: c.drawImage(ImageReader(im), 0, 0, W, H)


# ---------------------------------------------------------------- typed pages


def test_a_short_last_line_beside_its_line_number_stays_the_last(tmp_path):
    """The numbers of the paper are drawn first: '4 pallets.' had been put after number 28."""
    numbers = [(50, 80 + 24 * i, str(i + 1)) for i in range(28)]
    body = [FULL, FULL, FULL]
    rows = [(76, 80 + 24 * i, t) for i, t in enumerate(["1. " + FULL, *body[:2], "4 pallets."])]
    r = parse(write(tmp_path / "a.pdf", put(*numbers, *rows)))
    assert text(r).endswith("4 pallets.") and len(r.line_numbers) >= 4


@pytest.mark.parametrize("first", ["date", "name"])
def test_the_messages_of_a_table_are_read_row_by_row(tmp_path, first):
    said_ = ["where u at", "can u do 300", "2 of them left", "meet at 7 not 6", "who is this"]
    who = ["Trent", "Odessa", "Odessa", "Trent", "Trent"]
    rows = []
    for i, (name, words) in enumerate(zip(who, said_, strict=True)):
        opens = f"07/0{i + 1}/2023" if first == "date" else name
        rows += [(84, 200 + 17 * i, opens), (190, 200 + 17 * i, name if first == "date" else "in")]
        rows += [(343, 200 + 17 * i, words)]
    whole = text(parse(write(tmp_path / "a.pdf", over(typed(AGENT), put(*rows, size=10)))))
    in_order(whole, *said_)
    between = whole[whole.index("where u at") : whole.index("can u do 300")]
    assert "Odessa" in between


def test_the_numbered_rows_of_a_ruled_table_are_no_footnotes(tmp_path):
    """Rows 2 to 9 of the first page had come after those of the second."""

    def table(first: int) -> Draw:
        rows, rules = [(84, 110, "No."), (122, 110, "Date"), (201, 110, "Time")], []
        for i in range(9):
            y = 128 + 16 * i
            rows += [
                (84, y, str(first + i), 9),
                (122, y, f"06/{first + i:02}/2024", 9),
                (201, y, f"19:50:{first + i:02}", 9),
            ]
            rules.append((80, y + 4, 400, y + 4))
        return over(put(*rows, size=10), lines(*rules))

    whole = text(parse(write(tmp_path / "a.pdf", table(1), table(10))))
    in_order(whole, *(f"19:50:{n:02}" for n in range(1, 19)))


@pytest.mark.parametrize("sign", [")", ""])
def test_a_caption_reads_the_parties_and_then_the_title(tmp_path, sign):
    left = ["THE PEOPLE OF THE STATE OF", "GEORGIA,", "Plaintiff,", "v.", "INGRID WINSLOW,"]
    right = ["Case No. 21-26778-CR", "AFFIDAVIT FOR SEARCH", "WARRANT", "Dept. 14", "Sealed"]
    rows = []
    for i, (a, b) in enumerate(zip(left, right, strict=True)):
        rows += [(72, 98 + 16 * i, a), *([(306, 98 + 16 * i, sign)] if sign else [])]
        rows.append((330, 98 + 16 * i, b))
    whole = text(parse(write(tmp_path / "a.pdf", put(*rows, (72, 220, AGENT)))))
    assert "AFFIDAVIT FOR SEARCH WARRANT" in whole
    in_order(whole, "GEORGIA,", "Plaintiff,", "INGRID WINSLOW,", "Case No.", "Dept. 14", AGENT)


def test_the_cells_of_a_wrapped_row_are_read_one_after_the_other(tmp_path):
    rows = [
        (72, 200, "03/02/2023"), (180, 200, "Signed the rental agreement on"),
        (400, 200, "Two scales and a ledger"), (180, 214, "behalf of the tenant"),
        (400, 214, "were in the kitchen"), (72, 242, "03/05/2023"),
        (180, 242, "Returned the keys to the"), (400, 242, "Nothing was found in"),
        (180, 256, "office by mail"), (400, 256, "the second room"),
    ]  # fmt: skip
    whole = text(parse(write(tmp_path / "a.pdf", over(typed(AGENT), put(*rows)))))
    for cell in (
        "agreement on behalf of",
        "ledger were in",
        "to the office by",
        "found in the sec",
    ):
        assert cell in whole


def test_words_filled_in_late_go_to_their_blanks(tmp_path):
    """A form made part of the page holds what was filled in after all its printed words."""
    form = put(
        (72, 100, "1. On March 3, 2026, REYES"), (270, 100, "return the device to the store."),
        (72, 128, "2. The device was held by"), (270, 128, "until March 9, 2026."),
        (225, 100, "did not"), (225, 128, "LUNA"),
    )  # fmt: skip
    whole = text(parse(write(tmp_path / "a.pdf", form)))
    assert "REYES did not return the device" in whole and "held by LUNA until March 9" in whole


def test_a_blank_that_opens_a_line_is_filled_there(tmp_path):
    form = put(
        (72, 100, "1. On March 3, 2026, the phone was in the hands of"),
        (130, 120, ", and he did not return it."),
        (72, 160, "2. " + FULL + "."),
        (72, 120, "LUIS DIAZ"),
    )
    whole = text(parse(write(tmp_path / "a.pdf", form)))
    assert re.search(r"in the hands of LUIS DIAZ ?, and he did not return it", whole)


def test_paragraphs_drawn_out_of_order_are_read_down_the_page(tmp_path):
    """A page changed in an editor holds the changed paragraph last."""
    one = [(72, 100, "1. " + FULL), (72, 114, "and that he had not been paid for it by anyone.")]
    two = [(72, 142, "2. " + FULL), (72, 156, "and that the buyer never gave a name to him.")]
    three = [(72, 184, "3. " + FULL), (72, 198, "and that no one else was in the car with him.")]
    r = parse(write(tmp_path / "a.pdf", put(*one, *three, *two)))
    assert [n for _, n, _ in said(r)] == ["1", "2", "3"]


def test_two_columns_drawn_line_by_line_are_read_one_after_the_other(tmp_path):
    left = [
        "The first witness said that",
        "the van was parked near the",
        "store and that nobody was",
        "seen inside of it that day",
        "until the police came by. He",
        "did not know the driver, and",
        "he had not seen the van in",
        "that street before the day",
        "of the search.",
    ]
    right = [
        "The second witness did not",
        "see any van at the store on",
        "that day, and she had been",
        "there from noon until six in",
        "the evening with her son. She",
        "said that a man had come to",
        "the store and asked for the",
        "phone, but she could not say",
        "who he was.",
    ]
    rows = []
    for i, (a, b) in enumerate(zip(left, right, strict=True)):
        rows += [(72, 100 + 14 * i, a), (320, 100 + 14 * i, b)]
    whole = text(parse(write(tmp_path / "a.pdf", put(*rows))))
    assert " ".join(left) in whole and " ".join(right) in whole


def test_a_word_over_a_caret_stands_in_its_line(tmp_path):
    def on(c: canvas.Canvas) -> None:
        c.setFont("Times-Roman", 12)
        c.drawString(72, H - 100, "2. The witness did see the driver.")
        x = 72 + c.stringWidth("2. The witness did ", "Times-Roman", 12)
        c.drawString(x - 4, H - 106, "^")
        c.setFont("Times-Roman", 9)
        c.drawString(x - 6, H - 89, "not")

    r = parse(write(tmp_path / "a.pdf", over(typed(AGENT, top=60), on)))
    assert "2. The witness did not see the driver." in text(r)


def test_letters_set_one_by_one_are_one_word(tmp_path):
    """A browser sets each letter of a spaced heading, and 'ffi', by itself."""

    def on(c: canvas.Canvas) -> None:
        c.setFont("Helvetica", 12)
        x = 72.0
        for piece in ("The o", "ffi", "cer signed for the package at noon."):
            c.drawString(x, H - 100, piece)
            x += c.stringWidth(piece, "Helvetica", 12)

    assert "The officer signed" in text(parse(write(tmp_path / "a.pdf", on)))


def test_words_struck_through_are_named(tmp_path):
    def on(c: canvas.Canvas) -> None:
        c.setFont("Times-Roman", 12)
        c.drawString(72, H - 100, "2. The witness did not see the driver.")
        a = 72 + c.stringWidth("2. The witness did ", "Times-Roman", 12)
        c.line(a, H - 97, a + c.stringWidth("not", "Times-Roman", 12), H - 97)

    r = parse(write(tmp_path / "a.pdf", on))
    assert [(x.what, x.text) for x in r.not_read] == [(pdf_page.STRUCK, "not")]


@pytest.mark.parametrize("bar", [True, False])
def test_words_nobody_can_see_are_kept_out_and_named(tmp_path, bar):
    def on(c: canvas.Canvas) -> None:
        c.setFont("Times-Roman", 12)
        c.drawString(72, H - 100, "2. The source was")
        if not bar:
            c.setFillGray(1)
        c.drawString(172, H - 100, "HIDDEN NAME")
        c.setFillGray(0)
        if bar:
            c.rect(168, H - 104, 100, 16, stroke=0, fill=1)
        c.drawString(72, H - 128, "3. " + FULL + ".")

    r = parse(write(tmp_path / "a.pdf", on))
    assert "HIDDEN" not in text(r) and kinds(r) == [pdf_page.UNSEEN]
    assert "HIDDEN" not in str(r.not_read)


def test_check_boxes_drawn_as_squares_are_named(tmp_path):
    def on(c: canvas.Canvas) -> None:
        c.setFont("Times-Roman", 12)
        for i, t in enumerate(
            ["evidence of a crime;", "contraband;", "property designed for use."]
        ):
            c.rect(72, H - 102 - 20 * i, 9, 9)
            c.drawString(90, H - 100 - 20 * i, t)
        c.drawString(73.5, H - 100, "X")

    assert pdf_page.BOXES in kinds(parse(write(tmp_path / "a.pdf", over(typed(AGENT, top=60), on))))


@pytest.mark.parametrize("kind", [pdfium_c.FPDF_ANNOT_TEXT, pdfium_c.FPDF_ANNOT_HIGHLIGHT])
def test_a_comment_that_opens_with_a_click_is_named(tmp_path, kind):
    path = write(tmp_path / "a.pdf", typed(AGENT, SENT))
    words = "The call was on June 3, not June 5."
    r = parse(_note(path, tmp_path / "b.pdf", kind, words, (72, 500)))
    assert [(x.page, x.what, x.text) for x in r.not_read] == [(1, pdf_page.COMMENT, words)]
    assert [t for _, _, t in said(r)] == [AGENT, SENT]
    assert "Page 1 has a comment that opens" in pdf_page.sentences(r.not_read)[0]


def test_the_line_numbers_of_a_transcript_are_in_no_answer(tmp_path):
    asked = [
        "Q. Did you see him at the store that day?", "A. No, I did not see him there.",
        "Q. Who told you that he was there?", "A. The clerk told me when I came back.",
        "Q. When was that?", "A. It was about 6 in the evening.",
        "Q. Did you write it down?", "A. I did, in my notebook.",
        "Q. Do you have the notebook?", "A. My partner has it now.",
        "Q. Is there a copy?", "A. Not that I know of.",
    ]  # fmt: skip
    rows = [(72, 90 + 24 * i, f"{i + 1}   {t}") for i, t in enumerate(asked)]
    r = parse(write(tmp_path / "a.pdf", put(*rows, font="Courier", size=11)))
    assert text(r).split() == " ".join(asked).split()


def test_small_labels_drawn_before_all_the_values_stand_by_their_own(tmp_path):
    """A police report's boxes: every label is in the file before the first name."""
    at = [(72, 200), (240, 200), (400, 200), (72, 236), (240, 236), (400, 236)]
    labels = ["Name", "Date of birth", "Phone", "Address", "Vehicle", "Plate"]
    values = ["LUIS DIAZ", "03/04/1990", "(555) 555-0182", "14 Elm Road", "Gray van", "RBZ-4495"]
    form = [(x, y, t, 7) for (x, y), t in zip(at, labels, strict=True)]
    form += [(x, y + 12, t) for (x, y), t in zip(at, values, strict=True)]
    box = [(68, y, 560, y) for y in (192, 228, 264)] + [
        (x, 192, x, 264) for x in (68, 236, 396, 560)
    ]
    whole = text(parse(write(tmp_path / "a.pdf", over(typed(AGENT), put(*form), lines(*box)))))
    for label, value in zip(labels, values, strict=True):
        assert f"{label} {value}" in whole


def test_a_note_whose_number_touches_its_first_word_is_a_note(tmp_path):
    def on(c: canvas.Canvas) -> None:
        c.setFont("Times-Roman", 12)
        for i, t in enumerate(["1. " + FULL + ".", "2. " + FULL + "."]):
            c.drawString(72, H - 100 - 30 * i, t)
        c.setFont("Times-Roman", 7)
        c.drawString(72 + c.stringWidth("1. " + FULL + ".", "Times-Roman", 12), H - 96, "1")
        c.line(72, H - 690, 200, H - 690)
        c.setFont("Times-Roman", 10)
        c.drawString(72, H - 704, "1The source has worked with the agents since 2019.")

    r = parse(write(tmp_path / "a.pdf", on))
    assert [t for _, n, t in said(r) if n] == [f"{n}. {FULL}." for n in (1, 2)]
    assert any("The source has worked" in t and n is None for _, n, t in said(r))


def test_the_messages_of_a_chat_come_after_the_words_over_them(tmp_path):
    """A browser draws the bubbles first."""
    chat = [(330, 200, "u up", 10), (90, 230, "yes come by", 10), (330, 260, "ok 10 min", 10)]
    page = over(put(*chat), typed("1. " + FULL + ".", "2. These messages were found on it."))
    in_order(text(parse(write(tmp_path / "a.pdf", page))), "1. REYES", "2. These", "u up",
             "yes come by", "ok 10 min")  # fmt: skip


# ---------------------------------------------------------------- scans


def test_the_cells_of_a_scanned_table_keep_their_words(tmp_path, monkeypatch):
    """Drawn lines tell the cells: '555-' and '0182' are one number, in two lines of a cell."""
    im = Image.new("L", (1224, 1584), 255)
    draw = ImageDraw.Draw(im)
    for y in (170, 240, 310, 380):
        draw.line((136, y * 2 - 160, 1000, y * 2 - 160), fill=0, width=2)
    for x in (136, 400, 700, 1000):
        draw.line((x, 180, x, 600), fill=0, width=2)
    rows = []
    for i, n in enumerate(("0182", "0144", "0199")):
        y = 106 + 70 * i
        rows += [(76, y, f"0{i + 1}/03/2026"), (210, y, "(555) 555-"), (360, y, f"1{i}:21")]
        rows.append((210, y + 14, n))
    sees(monkeypatch, *rows, (72, 330, "1. The calls were counted."))
    whole = text(parse(write(tmp_path / "a.pdf", picture(im))))
    for i, n in enumerate(("0182", "0144", "0199")):
        assert f"0{i + 1}/03/2026 (555) 555- {n} 1{i}:21" in whole


def test_two_boxes_side_by_side_on_a_scan_are_read_one_after_the_other(tmp_path, monkeypatch):
    left = ["SUSPECT", "Name: Luis Diaz", "Phone: 555-0182", "Address: 14 Elm Road"]
    right = ["VICTIM", "Name: Ana Reyes", "Phone: 555-0144", "Address: 9 Oak Lane"]
    rows = [
        (x, 200 + 14 * i, t) for x, side in ((72, left), (330, right)) for i, t in enumerate(side)
    ]
    sees(monkeypatch, (72, 100, "INCIDENT REPORT"), *sorted(rows, key=lambda r: r[1]))
    whole = text(parse(write(tmp_path / "a.pdf", scan)))
    in_order(whole, *left[1:], *right[1:])


def test_a_sheet_fed_upside_down_is_turned(tmp_path, monkeypatch):
    calls = []

    def words(self, page) -> list[tuple]:
        calls.append(1)
        upright = f"1. {FULL}. It was the only phone he had with him then."
        fed = "SOSRSSOU 3X9} /Q posuLYyOXS uO pUB} 9SeD St}q JO wZ0Z }Pq aq) aX} " * 2
        read = upright if len(calls) == 2 else fed
        at = [(m.start(), m.end(), m.group()) for m in re.finditer(r"\S+", read)]
        return [((str(a // 60),), [72 + 6 * (a % 60), 100 + 14 * (a // 60), 72 + 6 * (a % 60)
                 + 6 * (b - a) - 1, 109 + 14 * (a // 60), t]) for a, b, t in at]  # fmt: skip

    monkeypatch.setattr(Reads, "words", words)
    monkeypatch.setattr(g, "Tesseract", Reads)
    r = parse(write(tmp_path / "a.pdf", scan))
    assert "REYES told the agents" in text(r) and pdf_page.GARBLED not in kinds(r)


def test_a_scan_with_no_way_to_read_it_says_so(tmp_path, monkeypatch):
    sees(
        monkeypatch,
        *((72, 100 + 14 * i, "SOSRSSOU 3X9} /Q posuLYyOXS uO pUB} 9SeD") for i in range(5)),
    )
    r = parse(write(tmp_path / "a.pdf", scan))
    assert kinds(r) == [pdf_page.GARBLED]


def test_the_numbers_beside_the_paragraphs_of_a_scan_open_them(tmp_path, monkeypatch):
    """Text recognition gives the hanging numbers first, as a column of their own."""
    body = [f"{FULL} {i}." for i in (1, 2, 3)]
    rows = [(72, 100 + 30 * i, f"{i + 1}.") for i in range(3)]
    sees(monkeypatch, *rows, *((100, 100 + 30 * i, t) for i, t in enumerate(body)), wide=5.5)
    r = parse(write(tmp_path / "a.pdf", scan))
    assert [t for _, _, t in said(r)] == [f"{i + 1}. {t}" for i, t in enumerate(body)]


def test_the_speakers_of_a_scan_stand_before_their_words(tmp_path, monkeypatch):
    talk = [("QUARLES:", "Where were you on Friday?"), ("REYES:", "I was at home all day."),
            ("QUARLES:", "Was anyone there with you?"), ("REYES:", "No, nobody was.")]  # fmt: skip
    names = [(72, 100 + 28 * i, n) for i, (n, _) in enumerate(talk)]
    sees(monkeypatch, *names, *((170, 100 + 28 * i, t) for i, (_, t) in enumerate(talk)))
    whole = text(parse(write(tmp_path / "a.pdf", scan)))
    assert whole == " ".join(f"{n} {t}" for n, t in talk)


def test_a_typewriters_wide_blanks_are_no_columns(tmp_path, monkeypatch):
    """Every blank of a line set to end where the others do is wide."""
    held = [
        "The  facts  in   this  affidavit  come  from   my  own",
        "observations,  my   training  and  experience,  and  my",
        "talks   with  other   agents  and  other  witnesses.",
    ]
    sees(monkeypatch, *((72, 100 + 27 * i, t) for i, t in enumerate(held)), wide=7.2)
    whole = text(parse(write(tmp_path / "a.pdf", scan)))
    assert whole == " ".join(" ".join(held).split())


def test_a_table_beside_which_a_photographed_sheet_lies_draws_no_lines():
    """A sheet on a dark table, photographed: the dark around it is no line of a table."""
    im = Image.new("L", (1224, 1584), 40)
    im.paste(235, (60, 50, 1160, 1530))
    assert scan_page.drawn_lines(im, 2.0) == scan_page.NO_LINES
    ImageDraw.Draw(im).line((200, 400, 1000, 400), fill=0, width=2)
    assert [round(y) for y, *_ in scan_page.drawn_lines(im, 2.0).across] == [200]


def test_a_black_bar_on_a_scan_is_named(tmp_path, monkeypatch):
    im = Image.new("L", (1224, 1584), 255)
    im.paste(0, (400, 190, 560, 214))
    sees(monkeypatch, (72, 104, "2. The source was"), (290, 104, "on March 3."))
    r = parse(write(tmp_path / "a.pdf", picture(im)))
    assert kinds(r) == [pdf_page.BARS]
    assert "nothing in its paragraphs shows where they stood" in pdf_page.sentences(r.not_read)[0]


def test_the_white_words_of_a_black_heading_are_under_no_bar(tmp_path, monkeypatch):
    im = Image.new("L", (1224, 1584), 255)
    im.paste(0, (140, 190, 600, 214))
    sees(monkeypatch, (76, 104, "PROPERTY SEIZED"), (72, 140, "1. One phone was taken."))
    assert kinds(parse(write(tmp_path / "a.pdf", picture(im)))) == []


def test_numbers_that_were_hard_to_read_are_named(tmp_path, monkeypatch):
    sees(monkeypatch, (72, 100, "2. The call at 215022 lasted 14 seconds."))
    monkeypatch.setattr(Reads, "hard", "215022", raising=False)
    path = write(tmp_path / "a.pdf", scan)
    r = parse(path)
    assert [(x.what, x.text) for x in r.not_read] == [(pdf_page.HARD, "215022")]
    conn, source = stored(path)
    assert isinstance(conn, sqlite3.Connection)
    assert "check them against the page" in pdf_page.sentences(pdf_page.logged(conn, source))[0]
    assert pdf_page.no_claims_from(r.not_read) == ""  # its words are in the paragraphs


def w(line: str, x: float, y: float, t: str, sure: float = 95, wide: float = 6) -> Word:
    return Word((line,), (x, y, x + wide * len(t), y + 9), sure, t)


def test_the_passes_of_text_recognition_are_put_together():
    columns = [w("1", 100, 50, "The"), w("1", 124, 50, "ca11", 40), w("2", 100, 70, "ended.")]
    scattered = [w("7", 124, 50, "call", 93), w("8", 72, 50, "1.", 90)]
    out = scan_page.together(columns, scattered, [])
    assert sorted(x.text for x in out) == ["1.", "The", "call", "ended."]
    assert next(x for x in out if x.text == "call").line == ("1",)  # the line of the word before


def test_a_time_read_whole_by_one_pass_keeps_its_colons():
    columns = [w("1", 80, 50, "21"), w("1", 98, 50, "18"), w("1", 115, 50, "33")]
    whole = Word(("5",), (80, 50, 127, 59), 30, "21:18:33")
    assert [x.text for x in scan_page.together(columns, [], [whole])] == ["21:18:33"]
    other = Word(("5",), (80, 50, 127, 59), 30, "21:19:33")  # it does not read the same digits
    assert [x.text for x in scan_page.together(columns, [], [other])] == ["21", "18", "33"]


def test_what_is_hard_to_read_is_a_number_or_no_word_at_all():
    held = [w("1", 0, 0, "215022", 23), w("1", 0, 0, "1.", 20), w("1", 0, 0, "(“CS-1”)", 30)]
    held += [w("1", 0, 0, "Fain", 12), w("1", 0, 0, "asked", 25), w("1", 0, 0, "14:30", 96)]
    assert scan_page.hard_to_read(held) == "215022 Fain"


def test_a_page_with_a_gray_stamp_is_read_again_without_it(monkeypatch):
    """The second reading is kept when fewer of its words were hard to read."""
    gray = Image.new("L", (100, 100), 160)

    class Page:
        def get_size(self) -> tuple[float, float]:
            return (W, H)

        def render(self, **_):  # noqa: ANN003
            return self

        def to_pil(self) -> Image.Image:
            return gray

    def read(self, image: Image.Image, scale: float) -> list[Word]:
        dark = image.getpixel((0, 0)) == 160
        return [w("1", 0, 0, "Fain" if dark else "Fairhollow", 12 if dark else 95)]

    monkeypatch.setattr(g.Tesseract, "_read", read)
    t = g.Tesseract()
    assert [x[1][4] for x in t.words(Page())] == ["Fairhollow"] and t.hard == ""


def test_a_crooked_sheet_is_read_as_if_it_lay_straight():
    boxes = [
        [(72 + 40 * k, 100 + 20 * n + 0.8 * k, 104 + 40 * k, 109 + 20 * n + 0.8 * k)
         for k in range(10)] for n in range(5)
    ]  # fmt: skip
    falls = scan_page.slope(boxes)
    assert falls == pytest.approx(0.02, abs=0.002)
    assert scan_page.straight(boxes[0][9], falls, 270)[1] == pytest.approx(103.6, abs=0.3)
