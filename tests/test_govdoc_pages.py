"""What a page shows beside its lines of text (bug hunt of 2026-12-30, R10 to R14 and R17): a scan
under a court's stamp, words typed into a form, the line numbers of pleading paper, a turned page.
What is not read is named by its page. Every document here is drawn in the test."""

from __future__ import annotations

import ctypes
import json
import math
import re
import sqlite3
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

import pypdfium2 as pdfium
import pypdfium2.raw as pdfium_c
import pytest
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas

from core.casework import jobs
from core.casework.cases import _left_out, _left_out_words
from core.claims import extract
from core.claims.left_out import WHOLE, left_out
from core.claims.propose import load_paragraphs, propose_claims
from core.db import apply_schema, connect
from core.ingest import govdoc as g
from core.ingest import pdf_page
from core.ingest.pdf_page import NotRead
from core.llm.runtime import FakeModel
from core.report.html import render_report
from eval.fidelity import read_report
from ui import log_words, setup_claims, setup_files, setup_forms

W, H = 612.0, 792.0
NOW = datetime(2026, 12, 30, tzinfo=UTC)
STAMP = "Case 1:26-cr-00123-ABC   Document 1   Filed 03/12/26   Page {} of 2"
AGENT = "1. I am a Special Agent with the DEA."
SENT = "2. On March 5, 2026, REYES sent DIAZ 14 text messages."
NONE = "3. None of the 14 messages was read by LUNA."
CALLED = "4. On March 9, 2026, REYES called DIAZ at 9:14 p.m."
LAST = "5. DIAZ did not answer the call."


class NoText(g.Tesseract):
    """A computer with no text recognition."""

    def words(self, page) -> list[tuple]:
        raise g.OcrUnavailableError("Tesseract is not installed")


class Reads(g.Tesseract):
    """Text recognition that finds these lines, one under the other."""

    found: Sequence[str] = ()

    def version(self) -> str:
        return "5"

    def words(self, page) -> list[tuple]:
        return [
            ((str(i),), [72.0, 100 + 28.0 * i, 72 + 5.5 * len(t), 112 + 28.0 * i, t])
            for i, t in enumerate(self.found)
        ]


def ocr(monkeypatch, *words: str | None) -> None:
    """A computer whose text recognition finds these lines on a scan; None: it has none."""
    monkeypatch.setattr(g, "Tesseract", NoText if None in words else Reads)
    monkeypatch.setattr(Reads, "found", words)


Draw = Callable[[canvas.Canvas], None]


def write(path: Path, *pages: Draw) -> Path:
    c = canvas.Canvas(str(path), pagesize=(W, H), invariant=1)
    for page in pages:
        c.setFont("Times-Roman", 12)
        page(c)
        c.showPage()
    c.save()
    return path


def typed(*lines: str, top: float = 100, pitch: float = 28, x: float = 72) -> Draw:
    def on(c: canvas.Canvas) -> None:
        for i, t in enumerate(lines):
            c.drawString(x, H - top - pitch * i, t)

    return on


def scan(c: canvas.Canvas, left: float = 0, bottom: float = 0, wide: float = W, high: float = H):
    """A picture with something dark on it."""
    from PIL import Image

    im = Image.new("L", (170, 220), 255)
    im.paste(0, (20, 40, 150, 60))
    c.drawImage(ImageReader(im), left, bottom, wide, high)


def over(*parts: Draw) -> Draw:
    def on(c: canvas.Canvas) -> None:
        for part in parts:
            c.setFont("Times-Roman", 12)
            part(c)

    return on


def stamped(n: int, text: str = STAMP) -> Draw:
    return typed(text.format(n), top=17, x=100)


def parse(path: Path) -> g.GovDocIngestResult:
    return g.PdfGovDocIngester(clock=lambda: NOW).parse(path)


def said(r: g.GovDocIngestResult) -> list[tuple[int, str | None, str]]:
    return [(p.page, p.label, " ".join(p.text.split())) for p in r.paragraphs]


def stored(path: Path) -> tuple[sqlite3.Connection, str]:
    conn = sqlite3.connect(":memory:")
    apply_schema(conn)
    r = g.PdfGovDocIngester(clock=lambda: NOW).ingest_full(path, conn)
    return conn, r.source.id


# ---------------------------------------------------------------- R10: a scan under a stamp


@pytest.mark.parametrize("stamp", ["REYES_0000{}", STAMP, STAMP + "   USDC NORTH CAROLINA"])
def test_a_scan_under_a_stamp_is_read_as_a_scan(tmp_path, monkeypatch, stamp):
    """The stamp's own letters, more than fifty, had made the page pass for a page of text."""
    ocr(monkeypatch, NONE, CALLED)
    r = parse(
        write(tmp_path / "a.pdf", over(typed(AGENT, SENT), stamped(1, stamp)),
              over(scan, stamped(2, stamp)))
    )  # fmt: skip
    got = said(r)
    assert [x for x in got if x[1]] == [
        (1, "1", AGENT), (1, "2", SENT), (2, "3", NONE), (2, "4", CALLED),
    ]  # fmt: skip
    assert r.ocr_pages == (2,) and r.not_read == ()
    kept = " ".join(t for _, _, t in got) + " ".join(t for _, t in r.furniture)
    assert "".join(stamp.format(2).split()) in "".join(kept.split())


def test_a_page_of_text_under_a_stamp_is_not_taken_for_a_scan(tmp_path, monkeypatch):
    ocr(monkeypatch, None)
    r = parse(write(tmp_path / "a.pdf", over(typed(AGENT), stamped(1)), typed(SENT)))
    assert [x[1] for x in said(r) if x[1]] == ["1", "2"] and r.not_read == ()


def test_a_scan_no_one_can_read_here_is_named_and_the_rest_is_read(tmp_path, monkeypatch):
    ocr(monkeypatch, None)
    path = write(
        tmp_path / "a.pdf", typed(AGENT, SENT), over(scan, stamped(2)), typed(CALLED, LAST)
    )
    r = parse(path)
    assert [x[:2] for x in said(r) if x[1]] == [(1, "1"), (1, "2"), (3, "4"), (3, "5")]
    assert r.not_read == (NotRead(2, pdf_page.SCAN),)
    assert r.source.tool_version.endswith("not-read:pages=2")
    conn, sid = stored(path)
    assert pdf_page.logged(conn, sid) == r.not_read
    assert pdf_page.not_read(conn) == r.not_read


def test_a_document_that_is_all_scans_is_refused_with_the_reason(tmp_path, monkeypatch):
    ocr(monkeypatch, None)
    path = write(tmp_path / "a.pdf", over(scan, stamped(1)), over(scan, stamped(2)))
    with pytest.raises(g.GovDocIngestError, match="page 1 of this PDF is a scan"):
        parse(path)


def test_a_sentence_over_an_unread_page_is_not_joined_to_the_page_after(tmp_path, monkeypatch):
    """'None of the' on page 1 and 'calls was answered' on page 3 are no one sentence."""
    ocr(monkeypatch, None)
    path = write(
        tmp_path / "a.pdf", typed(AGENT, "2. Agents found that none of the"), scan,
        typed("calls was answered by LUNA.", CALLED, LAST),
    )  # fmt: skip
    conn, _ = stored(path)
    rows = conn.execute("SELECT id, page, label, text FROM govdoc_paragraphs ORDER BY para_no")
    held = [(pid, page, label) for pid, page, label, _ in rows]
    assert [x[1:] for x in held] == [(1, "1"), (1, "2"), (3, None), (3, "4"), (3, "5")]
    assert "page 2, which was not read" in g.page_break_note(conn, held[1][0])


def test_a_scan_with_no_words_on_it_is_named(tmp_path, monkeypatch):
    ocr(monkeypatch)
    r = parse(write(tmp_path / "a.pdf", typed(AGENT, SENT), over(scan, stamped(2))))
    assert r.not_read == (NotRead(2, pdf_page.NO_WORDS),)


def test_a_picture_in_a_page_of_text_is_named_and_a_blank_page_is_not(tmp_path, monkeypatch):
    ocr(monkeypatch, None)
    text = typed(*[f"The agents wrote line {i} of this page for the record." for i in range(9)])
    r = parse(
        write(tmp_path / "a.pdf", over(text, lambda c: scan(c, 72, 72, 400, 300)), lambda c: None)
    )
    assert r.not_read == (NotRead(1, pdf_page.PICTURE),)


# ---------------------------------------------------------------- R11: words typed into a form


def form(**kinds) -> Draw:
    def on(c: canvas.Canvas) -> None:
        typed("On or about the date(s) of", "in the county of")(c)
        f = c.acroForm
        plain = {"borderStyle": "solid", "borderWidth": 0, "fontSize": 11, "height": 16}
        f.textfield(name="d", value="March 5, 2026", x=210, y=H - 104, width=100, **plain)
        f.textfield(name="c", value="Wake", x=160, y=H - 132, width=80, **plain)
        f.textfield(name="e", value="", x=300, y=H - 132, width=80, **plain)
        if "box" in kinds:
            f.checkbox(name="b", x=72, y=H - 200, checked=True)
        if "hidden" in kinds:
            f.textfield(name="h", value="NOT FOR THE DEFENSE", x=72, y=H - 300, width=200,
                        annotationFlags="hidden", **plain)  # fmt: skip
        if "tall" in kinds:
            f.textfield(name="t", value=SENT[3:], x=72, y=H - 400, width=460, height=60,
                        fieldFlags="multiline", fontSize=11, borderWidth=0)  # fmt: skip

    return on


def test_words_typed_into_a_form_stand_where_they_are_printed(tmp_path):
    conn, sid = stored(write(tmp_path / "a.pdf", form(tall=1)))
    rows = conn.execute("SELECT id, text FROM govdoc_paragraphs ORDER BY para_no").fetchall()
    text = " ".join(" ".join(t.split()) for _, t in rows)
    assert "On or about the date(s) of March 5, 2026 in the county of Wake" in text
    assert SENT[3:] in text
    note = g.page_break_note(conn, rows[0][0])
    assert "typed into the PDF's form or over its page" in note and '"March 5, 2026"' in note
    entry = g.rows_digest.entry(conn, sid)
    assert [x["text"] for x in entry[pdf_page.TYPED]] == ["March 5, 2026", "Wake", SENT[3:]]


def test_check_boxes_and_hidden_fields_are_named_and_not_read(tmp_path):
    r = parse(write(tmp_path / "a.pdf", form(box=1, hidden=1)))
    assert {x.what: x.text for x in r.not_read} == {
        pdf_page.BOXES: "", pdf_page.HIDDEN: "NOT FOR THE DEFENSE",
    }  # fmt: skip
    assert "DEFENSE" not in " ".join(t for _, _, t in said(r))


def test_the_input_file_is_not_changed_by_reading_its_form(tmp_path):
    path = write(tmp_path / "a.pdf", form(tall=1, box=1))
    before = path.read_bytes()
    parse(path)
    assert path.read_bytes() == before


def _text(pdf: pdfium.PdfDocument, words: str, x: float, y: float, size: float, deg: float):
    o = pdfium_c.FPDFPageObj_NewTextObj(pdf.raw, b"Helvetica", size)
    held = ctypes.create_string_buffer((words + "\0").encode("utf-16-le"))
    pdfium_c.FPDFText_SetText(o, ctypes.cast(held, pdfium_c.FPDF_WIDESTRING))
    c, s = math.cos(math.radians(deg)), math.sin(math.radians(deg))
    pdfium_c.FPDFPageObj_Transform(o, c, s, -s, c, x, y)
    return o


def _note(path: Path, out: Path, kind: int, words: str, at: tuple[float, float]) -> Path:
    """The document with a note of this kind laid over its first page."""
    pdf = pdfium.PdfDocument(path)
    page = pdf[0]
    a = pdfium_c.FPDFPage_CreateAnnot(page.raw, kind)
    x, y = at
    pdfium_c.FPDFAnnot_SetRect(a, pdfium_c.FS_RECTF(x - 2, y + 14, x + 9 * len(words), y - 4))
    if kind == pdfium_c.FPDF_ANNOT_STAMP:
        pdfium_c.FPDFAnnot_AppendObject(a, _text(pdf, words, x, y, 12, 0))
    else:
        held = ctypes.create_string_buffer((words + "\0").encode("utf-16-le"))
        wide = ctypes.cast(held, pdfium_c.FPDF_WIDESTRING)
        pdfium_c.FPDFAnnot_SetStringValue(a, b"Contents", wide)
    pdfium_c.FPDFPage_CloseAnnot(a)
    page.gen_content()
    pdf.save(out)
    return out


def test_a_stamp_laid_over_the_page_is_named_with_its_words(tmp_path):
    path = write(tmp_path / "a.pdf", typed(AGENT, SENT))
    r = parse(_note(path, tmp_path / "b.pdf", pdfium_c.FPDF_ANNOT_STAMP, "RECEIVED", (300, 400)))
    assert r.not_read == (NotRead(1, pdf_page.STAMP, "RECEIVED"),)
    assert [x[2] for x in said(r)] == [AGENT, SENT]


def test_a_note_typed_over_the_page_is_read(tmp_path):
    path = write(tmp_path / "a.pdf", typed(AGENT, SENT))
    words = "The phone was DIAZ's."
    r = parse(_note(path, tmp_path / "b.pdf", pdfium_c.FPDF_ANNOT_FREETEXT, words, (72, 500)))
    assert words in " ".join(t for _, _, t in said(r)) and [t for *_, t in r.typed] == [words]


# ---------------------------------------------------------------- R12: pleading paper

PLEADING = [
    "1. I am a Special Agent with the DEA and have been so employed since 2014. I",
    "have taken part in more than 40 investigations of controlled substance offenses in",
    "this district.",
    "2. On March 5, 2026, REYES sent DIAZ 14 text messages from telephone number",
    "(919) 555-0142. None of the messages was answered before March 6, and the",
    "phone was then off until March 9.",
    "3. On March 9, 2026, REYES called DIAZ at 9:14 p.m. and the call lasted 6",
    "minutes. DIAZ then called LUNA, who did not answer, and sent LUNA 3 text",
    "messages about the money that was owed.",
]
WANTED = [
    ("1", " ".join(PLEADING[:3])), ("2", " ".join(PLEADING[3:6])), ("3", " ".join(PLEADING[6:])),
]  # fmt: skip


def beside(lines: Sequence[str], *, one: bool, upto: int = 28) -> Draw:
    """Numbered paper; `one`: each number is drawn in one piece with its line."""

    def on(c: canvas.Canvas) -> None:
        for i in range(upto):
            t = lines[i] if i < len(lines) else ""
            y = H - 80 - 24 * i
            if one:
                c.drawString(60, y, f"{i + 1}  {t}")
            else:
                c.drawString(60, y, str(i + 1))
                c.drawString(90, y, t)

    return on


@pytest.mark.parametrize("one", [True, False])
@pytest.mark.parametrize("upto", [28, 11])
def test_the_line_numbers_of_pleading_paper_are_in_no_sentence(tmp_path, one, upto):
    r = parse(write(tmp_path / "a.pdf", beside(PLEADING, one=one, upto=upto)))
    assert [x[1:] for x in said(r)] == WANTED
    assert [int(n) for _, n in r.line_numbers] == list(range(1, upto + 1))
    assert {x["why"] for x in _left_out(r)} == {"line number"}
    assert _left_out_words(r) == f"; {upto} line numbers left out (listed in the audit log)"


def test_a_last_page_of_one_line_keeps_no_line_number(tmp_path):
    tail = "in the evidence room of the office."
    path = write(tmp_path / "a.pdf",
                 beside([*PLEADING, "4. The phones were kept", "until then"], one=True, upto=11),
                 beside([tail], one=True, upto=1))  # fmt: skip
    assert said(parse(path))[-1][2] == tail


def test_the_row_numbers_of_a_call_table_stay(tmp_path):
    rows = [f"{i}  03/{i:02d}/2026  9:{i + 10} PM  REYES  DIAZ  {i} min" for i in range(1, 13)]
    r = parse(write(tmp_path / "a.pdf", typed("The calls were these:", *rows, pitch=16)))
    text = " ".join(t for _, _, t in said(r))
    assert all(" ".join(row.split()) in text for row in rows) and r.line_numbers == ()


def test_a_proposal_reads_a_paragraph_that_opens_with_a_line_number(tmp_path):
    """The number that opened a line had no sentence of its own, and the proposal crashed."""
    conn, _ = stored(write(tmp_path / "a.pdf", typed("5", "9 p.m. the call ended.", SENT)))
    ex = extract.create(conn, model=FakeModel(respond=lambda p: '{"claims": []}'), reuse=False)
    propose_claims(conn, ex, load_paragraphs(conn), lambda: NOW)


# ---------------------------------------------------------------- R13: lists


@pytest.mark.parametrize("ends", ["at 9:14 p.m.", "by Sgt.", "with Mr."])
def test_an_item_of_a_list_is_not_cut_after_a_short_form(tmp_path, ends):
    def on(c: canvas.Canvas) -> None:
        y = H - 100
        for x, t in (
            (72, "1.  I am a Special Agent with the DEA."),
            (72, "2.  Agents interviewed two people on March 12, 2026."),
            (90, "a.  DIAZ said that he met REYES at the store."),
            (90, f"b.  LUNA said it was not true that on March 9, 2026, {ends}"),
            (108, "REYES called DIAZ from her phone."),
            (72, "3.  On March 14, 2026, the phone was extracted."),
        ):  # fmt: skip
            c.drawString(x, y, t)
            y -= 14.4

    got = said(parse(write(tmp_path / "a.pdf", on)))
    assert f"{ends} REYES called DIAZ from her phone." in next(t for _, n, t in got if n == "2")
    assert [n for _, n, _ in got if n] == ["1", "2", "3"]


# ---------------------------------------------------------------- R14: turned pages


def turned(path: Path, out: Path, deg: int, *, shown_upright: bool) -> Path:
    """Each page drawn turned, counter-clockwise, as a landscape page is often stored."""
    src, pdf = pdfium.PdfDocument(path), pdfium.PdfDocument.new()
    for i in range(len(src)):
        w, h = src[i].get_size()
        m = pdfium.PdfMatrix().rotate(deg, ccw=True)
        m = m.translate(*{0: (0, 0), 90: (h, 0), 180: (w, h), 270: (0, w)}[deg])
        page = pdf.new_page(*((h, w) if deg % 180 else (w, h)))
        held = src.capture_page_as_xobject(i, dest_pdf=pdf) if hasattr(
            src, "capture_page_as_xobject") else src.page_as_xobject(i, dest_pdf=pdf)  # fmt: skip
        drawn = held.as_pageobject()
        drawn.set_matrix(m)
        page.insert_obj(drawn)
        if shown_upright:
            page.set_rotation(deg)
        page.gen_content()
    pdf.save(out)
    return out


def raised(c: canvas.Canvas) -> None:
    """'the 5th floor', its 'th' raised and small."""
    typed("4. The meeting was on the 5")(c)
    at = 72 + c.stringWidth("4. The meeting was on the 5", "Times-Roman", 12)
    c.setFont("Times-Roman", 7)
    c.drawString(at, H - 96, "th")
    c.setFont("Times-Roman", 12)
    c.drawString(at + c.stringWidth("th", "Times-Roman", 7) + 3, H - 100, "floor of the building.")


FLOOR = "4. The meeting was on the 5th floor of the building."
PAGES = (typed(*PLEADING, pitch=14.4), raised)


@pytest.mark.parametrize("deg", [0, 90, 180, 270])
@pytest.mark.parametrize("shown_upright", [True, False])
def test_a_turned_page_reads_as_the_same_page_upright(tmp_path, deg, shown_upright):
    path = write(tmp_path / "a.pdf", *PAGES)
    r = parse(turned(path, tmp_path / "b.pdf", deg, shown_upright=shown_upright))
    assert said(r) == [*((1, n, t) for n, t in WANTED),
                       (2, "4", FLOOR)]  # fmt: skip
    assert r.not_read == ()


@pytest.mark.parametrize("deg", [90, 180, 270])
def test_an_upright_page_that_is_shown_turned_reads_the_same(tmp_path, deg):
    path, out = write(tmp_path / "a.pdf", *PAGES), tmp_path / "b.pdf"
    pdf = pdfium.PdfDocument(path)
    for page in pdf:
        page.set_rotation(deg)
    pdf.save(out)
    assert said(parse(out)) == said(parse(path))


@pytest.mark.parametrize(("deg", "x", "y", "size"), [(90, 18, 250, 9), (45, 180, 300, 60)])
def test_words_up_the_margin_or_across_the_page_are_named_and_change_nothing(
    tmp_path, deg, x, y, size
):
    """A clerk's stamp up the margin, and a 'DRAFT' laid over the text."""
    path, out = write(tmp_path / "a.pdf", *PAGES, typed("EXHIBIT A")), tmp_path / "b.pdf"
    pdf = pdfium.PdfDocument(path)
    words = "FILED UNDER SEAL BY THE CLERK" if deg == 90 else "DRAFT COPY"
    for page in pdf:
        pdfium_c.FPDFPage_InsertObject(page.raw, _text(pdf, words, x, y, size, deg))
        page.gen_content()
    pdf.save(out)
    r = parse(out)
    assert said(r) == said(parse(path))
    assert r.not_read == tuple(NotRead(n, pdf_page.SIDEWAYS, words) for n in (1, 2, 3))


def test_slanted_type_is_not_taken_for_turned(tmp_path):
    """A word processor makes its own italics by slanting the letters, up to some 20 degrees."""

    def on(c: canvas.Canvas) -> None:
        typed("1. The phone was used")(c)
        t = c.beginText()
        t.setFont("Times-Roman", 12)
        t.setTextTransform(1, 0, 0.35, 1, 186, H - 100)
        t.textOut("exclusively")
        c.drawText(t)
        c.drawString(246, H - 100, "by DIAZ.")

    r = parse(write(tmp_path / "a.pdf", on))
    assert said(r) == [(1, "1", "1. The phone was used exclusively by DIAZ.")]


# ---------------------------------------------------------------- what the examiner is told

EVERY = tuple(
    NotRead(n, what, "RECEIVED" if what == pdf_page.STAMP else "")
    for what in pdf_page._SAID
    for n in (2, 3, 4, 9)
)


def test_what_was_not_read_is_said_by_page_number():
    every = pdf_page.sentences(EVERY)
    assert len(every) == len(pdf_page._SAID)
    assert all(s.startswith("Pages 2 to 4 and 9 ") and s.endswith(".") for s in every)
    assert pdf_page.sentences([NotRead(2, pdf_page.PICTURE)]) == [
        "Page 2 holds a picture. Words inside it were not read."
    ]
    assert pdf_page.no_claims_from([]) == ""


def _scan_case(tmp_path, monkeypatch, *pages: Draw) -> tuple[sqlite3.Connection, str, Path]:
    ocr(monkeypatch, None)
    db = tmp_path / "case.db"
    conn = connect(db)
    apply_schema(conn)
    path = write(tmp_path / "a.pdf", *pages)
    r = g.PdfGovDocIngester(clock=lambda: NOW).ingest_full(path, conn)
    return conn, r.source.id, db


def test_the_import_message_and_the_log_name_the_unread_page(tmp_path, monkeypatch):
    from core.casework.cases import Imported

    conn, sid, _ = _scan_case(tmp_path, monkeypatch, typed(AGENT, SENT), scan)
    told = setup_forms._document(conn, Imported(sid, "a.pdf", "0" * 64, tmp_path, ""))
    assert "Page 2 is a scan, and its picture was not read" in told
    entry = g.rows_digest.entry(conn, sid)
    shown = log_words._import_rows(entry, log_words.Ids())
    assert any("Page 2 is a scan" in line for line in shown.more)
    assert setup_files.left_out(conn, sid) == []


def _propose(db: Path, model: FakeModel) -> jobs.Job:
    job = jobs.Job("propose", db)
    jobs.propose_job(extractor_for=lambda c: extract.create(c, model=model, reuse=False))(job)
    return job


def test_a_proposal_says_which_pages_no_claim_can_come_from(tmp_path, monkeypatch):
    _, _, db = _scan_case(tmp_path, monkeypatch, typed(AGENT, SENT), scan)
    model = FakeModel(
        respond=lambda p: json.dumps(
            {"claims": [{"text": SENT[3:], "claim_type": "communication", "span": SENT[3:]}]}
            if SENT in p
            else {"claims": []}
        )
    )
    want = (
        "Page 2 holds something that was not read, so no claim comes from that part: "
        "step 1 says what."
    )
    assert _propose(db, model).message.endswith(want)
    with connect(db) as conn:  # every paragraph has a claim now
        conn.execute("DELETE FROM govdoc_paragraphs WHERE label = '1'")
    again = _propose(db, model).message
    assert again == f"Every paragraph already has claims; nothing to propose. {want}"


def test_a_document_with_no_paragraph_never_reads_as_all_done(tmp_path, monkeypatch):
    conn, _, db = _scan_case(tmp_path, monkeypatch, typed(AGENT))
    conn.execute("DELETE FROM govdoc_paragraphs")
    conn.commit()
    job = _propose(db, FakeModel(respond=lambda p: '{"claims": []}'))
    assert job.message == "The document has no paragraph to read claims from."


# ---------------------------------------------------------------- R17: more than twenty claims


def _table(tmp_path, n: int) -> tuple[sqlite3.Connection, list[dict]]:
    rows = [f"03/{i // 3 + 1:02d}/2026 {i % 12 + 1}:15 PM 555-01{i + 40}" for i in range(n)]
    conn, _ = stored(write(tmp_path / "a.pdf", typed("Calls:", *rows, pitch=13)))
    conn.execute("DELETE FROM govdoc_paragraphs WHERE para_no > 1")
    conn.execute("UPDATE govdoc_paragraphs SET text = ?", ("Calls:\n" + "\n".join(rows),))
    return conn, [{"text": f"There was a call on {r}.", "claim_type": "communication", "span": r}
                  for r in rows]  # fmt: skip


@pytest.mark.parametrize("n", [20, 21, 45])
def test_a_long_table_keeps_a_claim_for_every_row(tmp_path, n):
    conn, claims = _table(tmp_path, n)
    model = FakeModel(respond=lambda p: json.dumps({"claims": claims}))
    ex = extract.create(conn, model=model, reuse=False)
    r = propose_claims(conn, ex, load_paragraphs(conn), lambda: NOW)
    assert len(r.claims) == n and not r.drops


def test_an_answer_lost_whole_is_not_told_as_one_claim(tmp_path):
    conn, _ = _table(tmp_path, 3)
    db = tmp_path / "case.db"
    with connect(db) as held:
        conn.commit()
        conn.backup(held)
    model = FakeModel(respond=lambda p: "not json")
    told = _propose(db, model).message
    assert "The AI's answer for 1 paragraph could not be used, so no claim came from it" in told
    with connect(db) as held:
        lost = left_out(held)
        assert lost.dropped[0].why == (WHOLE,)
        page = setup_claims._left_fold(setup_claims.read(held), lost)
    assert "1 paragraph with no usable answer" in page and "1 proposed claim left out" not in page


# ---------------------------------------------------------------- mixed pages


def _sees(monkeypatch, *lines: str, top: float = 100, wide: float = 6.0) -> None:
    """Text recognition that reads these lines of a scan word by word; '~' is a blank as wide."""

    def words(self, page) -> list[tuple]:
        out = []
        for i, t in enumerate(lines):
            for m in re.finditer(r"[^\s~]+", t):
                y = top + 28 * i
                box = [72 + wide * m.start(), y - 9, 72 + wide * m.end() - 1, y + 2, m.group()]
                out.append(((str(i),), box))
        return out

    monkeypatch.setattr(Reads, "words", words)
    monkeypatch.setattr(g, "Tesseract", Reads)


def _at(column: int, line: int, words: str) -> Draw:
    """The words set in type of one width, over that column and line of what `_sees` reads."""

    def on(c: canvas.Canvas) -> None:
        c.setFont("Courier", 10)
        c.drawString(72 + 6 * column, H - 100 - 28 * line, words)

    return on


def test_words_typed_over_a_scan_stay_in_their_sentence(tmp_path, monkeypatch):
    _sees(monkeypatch, "1. The agents went to the store.", "2. LUNA was nct seen at the store.")
    r = parse(write(tmp_path / "a.pdf", over(scan, _at(12, 1, "not"))))
    assert [x[2] for x in said(r)][-1] == "2. LUNA was not seen at the store."


def test_words_over_a_scan_that_were_not_seen_in_it_stand_in_its_blank(tmp_path, monkeypatch):
    _sees(monkeypatch, "1. The agents went to the store.", "2. LUNA was ~~~~~~~~~~~~~~~~~~")
    r = parse(write(tmp_path / "a.pdf", over(scan, _at(12, 1, "not seen there."))))
    assert [x[2] for x in said(r)][-1] == "2. LUNA was not seen there."


def test_every_number_that_opens_a_line_of_a_scan_is_kept(tmp_path, monkeypatch):
    _sees(monkeypatch, "1. The calls of each week were counted.", "1 14 62 31", "2 9 45 28")
    text = " ".join(x[2] for x in said(parse(write(tmp_path / "a.pdf", scan))))
    assert "1 14 62 31 2 9 45 28" in text


def test_a_field_on_a_scan_is_read_once_inside_its_line(tmp_path, monkeypatch):
    _sees(monkeypatch, "2. LUNA was ~~~~~~ seen at the store.")

    def field_(c: canvas.Canvas) -> None:
        plain = {"borderStyle": "solid", "borderWidth": 0, "fontSize": 9, "height": 14}
        c.acroForm.textfield(name="n", value="not", x=144, y=H - 104, width=34, **plain)

    r = parse(write(tmp_path / "a.pdf", over(scan, field_)))
    assert [x[2] for x in said(r)] == ["2. LUNA was not seen at the store."]
    assert [t for *_, t in r.typed] == ["not"]


def _drawn(monkeypatch) -> dict:
    """Text recognition that finds nothing, and the picture it was given."""
    got: dict = {}

    def run(argv, *, input=b"", **_):  # noqa: A002 - subprocess.run's own word
        got["picture"] = input
        return SimpleNamespace(returncode=0, stdout=b"", stderr=b"")

    monkeypatch.setattr(g.subprocess, "run", run)
    monkeypatch.setattr(g.Tesseract, "_exe", lambda self: "tesseract")
    return got


def test_text_recognition_draws_no_field(tmp_path, monkeypatch):
    """What is typed into a field is read from the file; drawn too, it would be read twice."""
    pdf = pdfium.PdfDocument(write(tmp_path / "a.pdf", form(tall=1)))
    pdf.init_forms()
    seen = {}

    class Page:
        def __init__(self, page):
            self.page = page

        def get_size(self):
            return self.page.get_size()

        def render(self, **how):
            seen.update(how)
            return self.page.render(**how)

    _drawn(monkeypatch)
    assert g.Tesseract().words(Page(pdf[0])) == []  # type: ignore[arg-type]
    assert seen["may_draw_forms"] is False and seen["draw_annots"] is False


def test_a_page_of_dates_set_sideways_under_a_chart_is_not_turned(tmp_path):
    def chart(c: canvas.Canvas) -> None:
        typed("2. REYES did not call her on March 9, the day of the robbery,",
              "and she did not call him.", pitch=14)(c)  # fmt: skip
        c.setFont("Times-Roman", 8)
        for i in range(31):
            c.saveState()
            c.translate(84 + 15 * i, 205)
            c.rotate(90)
            c.drawString(0, 0, f"03/{i + 1:02d}/2026")
            c.restoreState()

    r = parse(write(tmp_path / "a.pdf", typed(AGENT), chart, typed(NONE)))
    assert [x[1] for x in said(r)] == ["1", "2", "3"]
    assert "REYES did not call her on March 9" in said(r)[1][2]
    assert {x.what for x in r.not_read} == {pdf_page.SIDEWAYS} and len(r.not_read) == 31


COUNTS = [
    "1  call from REYES to DIAZ on March 5, 2026",
    "2  calls from DIAZ to LUNA on March 6, 2026",
    "3  calls from LUNA to REYES on March 9, 2026",
]
ITEMS = [
    f"{i}  {what} found in the {place} of the house"
    for i, (what, place) in enumerate(
        [("black phone with a cracked screen", "kitchen"), ("blue notebook of names", "office")]
        * 6,
        start=1,
    )
]


def test_the_counts_on_an_exhibit_behind_pleading_paper_stay(tmp_path):
    exhibit = typed(*COUNTS, top=90, pitch=20, x=60)
    r = parse(write(tmp_path / "a.pdf", beside(PLEADING, one=True), exhibit))
    text = " ".join(t for page, _, t in said(r) if page == 2)
    assert text == " ".join(" ".join(COUNTS).split())
    assert {page for page, _ in r.line_numbers} == {1}


def test_the_numbers_of_a_list_in_small_letters_stay(tmp_path):
    page = over(typed(AGENT), typed(*ITEMS, top=140, pitch=20), typed(NONE, top=600))
    r = parse(write(tmp_path / "a.pdf", page))
    text = " ".join(t for _, _, t in said(r))
    assert " ".join(" ".join(ITEMS).split()) in text and r.line_numbers == ()


def test_the_numbers_of_a_form_with_empty_rows_stay(tmp_path):
    rows = ["1  REYES iPhone, taken from the car", *(str(i) for i in range(2, 13))]
    r = parse(write(tmp_path / "a.pdf", typed("CHAIN OF CUSTODY", *rows, pitch=20)))
    assert r.line_numbers == ()


def test_a_page_number_is_no_line_number(tmp_path):
    pages = [
        over(beside(PLEADING, one=True), typed(str(n), top=770, x=300)) for n in (1, 2, 3)
    ]  # fmt: skip
    r = parse(write(tmp_path / "a.pdf", *pages))
    want = "; 3 header or footer lines and 84 line numbers left out (listed in the audit log)"
    assert _left_out_words(r) == want


def test_a_page_size_set_for_the_whole_file_is_the_pages_size(tmp_path):
    """The top margin of a legal page was measured on a letter page, and took its first lines."""
    path = tmp_path / "a.pdf"
    c = canvas.Canvas(str(path), pagesize=(612, 1008), invariant=1)
    for day in (5, 6, 7):
        c.setFont("Times-Roman", 12)
        c.drawString(72, 1008 - 200, f"REYES called DIAZ on March {day}, 2026.")
        for i in range(20):
            c.drawString(72, 1008 - 300 - 20 * i, f"The car was at the store, wrote agent {i}.")
        c.showPage()
    c.save()
    held = path.read_bytes()
    box = re.search(rb"/MediaBox \[[^\]]*\]", held)[0]  # type: ignore[index]
    held = held.replace(box, b"").replace(b"/Type /Pages", b"/Type /Pages " + box)
    (tmp_path / "b.pdf").write_bytes(held)  # PDFium finds the objects that moved
    text = " ".join(t for _, _, t in said(parse(tmp_path / "b.pdf")))
    assert all(f"REYES called DIAZ on March {day}, 2026." in text for day in (5, 6, 7))


def _field(name: str, value: str, x: float, top: float, width: float) -> Draw:
    def on(c: canvas.Canvas) -> None:
        plain = {"borderStyle": "solid", "borderWidth": 0, "fontSize": 11, "height": 16}
        c.acroForm.textfield(name=name, value=value, x=x, y=H - top - 4, width=width, **plain)

    return on


def test_a_field_in_the_next_column_is_not_put_into_a_sentence(tmp_path):
    left = typed("The agent states that LUNA", "was at home until noon.", pitch=14)
    right = typed("DATE OF THIS REPORT", top=98, x=360)
    path = write(tmp_path / "a.pdf", over(left, right, _field("d", "March 9, 2026", 360, 114, 120)))
    text = " ".join(t for _, _, t in said(parse(path)))
    assert "LUNA was at home until noon." in text and "DATE OF THIS REPORT March 9, 2026" in text


@pytest.mark.parametrize("blank", [" " * 34, "_" * 17])
def test_a_field_over_a_blank_printed_in_one_piece_is_put_in_the_blank(tmp_path, blank):
    line = typed(f"1. On or about {blank} REYES called DIAZ.")
    path = write(tmp_path / "a.pdf", over(line, _field("d", "March 5, 2026", 152, 100, 90)))
    ((_, _, text),) = said(parse(path))
    assert (
        text.replace("_", "").split() == "1. On or about March 5, 2026 REYES called DIAZ.".split()
    )


def test_a_small_number_typed_into_a_field_is_no_footnote_mark(tmp_path):
    def small(c: canvas.Canvas) -> None:
        c.acroForm.textfield(name="n", value="1", x=196, y=H - 99, width=14, height=12,
                             fontSize=7, borderWidth=0)  # fmt: skip
        c.setFont("Times-Roman", 9)
        c.drawString(72, H - 700, "1  The phone was not searched.")

    page = over(typed("1. The number of calls was"), typed("on that day.", x=216), small)
    r = parse(write(tmp_path / "a.pdf", page))
    assert said(r)[0][2].startswith("1. The number of calls was 1 on that day.")
    assert r.marks == ()


def test_a_page_read_from_its_file_is_not_named_as_unread(tmp_path, monkeypatch):
    """A pale picture behind a page of text, and a scan stored in strips with its text over it."""

    def strips(c: canvas.Canvas) -> None:
        for i in range(8):
            scan(c, bottom=99.0 * i, high=99)
        typed(AGENT, SENT, NONE, CALLED, LAST)(c)

    ocr(monkeypatch, None)
    assert parse(write(tmp_path / "a.pdf", strips)).not_read == ()
    top = typed("The phones that were seized from the car of REYES on March 5, 2026",
                "are listed in Attachment B to this Affidavit", top=40, pitch=14)  # fmt: skip
    r = parse(write(tmp_path / "b.pdf", over(scan, top)))
    assert r.not_read == (NotRead(1, pdf_page.PICTURE),) and "Attachment B" in said(r)[0][2]
    ocr(monkeypatch, "ATTACHMENT B: PHONES OF REYES")
    r = parse(write(tmp_path / "c.pdf", typed(AGENT), scan))
    assert r.not_read == () and r.ocr_pages == (2,)


def test_a_scan_that_text_recognition_cannot_read_says_so(tmp_path, monkeypatch):
    def fails(self, page) -> list[tuple]:
        raise g.OcrFailedError("Tesseract failed: Image too large")

    monkeypatch.setattr(g.Tesseract, "words", fails)
    r = parse(write(tmp_path / "a.pdf", typed(AGENT), scan))
    assert r.not_read == (NotRead(2, pdf_page.FAILED),)
    assert "text recognition failed on it" in pdf_page.sentences(r.not_read)[0]
    with pytest.raises(g.OcrUnavailableError, match="text recognition failed on it"):
        parse(write(tmp_path / "b.pdf", scan))


def test_a_very_large_page_is_drawn_small_enough(tmp_path, monkeypatch):
    c = canvas.Canvas(str(tmp_path / "a.pdf"), pagesize=(14400, 14400), invariant=1)
    c.rect(1000, 1000, 9000, 9000, fill=1)
    c.showPage()
    c.save()
    page = pdfium.PdfDocument(tmp_path / "a.pdf")[0]
    assert pdf_page.shows_marks(page)
    got = _drawn(monkeypatch)
    g.Tesseract().words(page)
    assert 0 < int.from_bytes(got["picture"][16:20]) <= g.OCR_MAX_SIDE  # a PNG's width


@pytest.mark.parametrize("rise", [0, 3, 6])
def test_a_field_set_high_on_a_scan_parts_its_line_once(tmp_path, monkeypatch, rise):
    """The box of 'any' hangs lower than that of 'seen', so words were sorted to either side."""

    def words(self, page) -> list[tuple]:
        out = []
        for m in re.finditer(r"[^\s~]+", "1. LUNA was ~~~~~~ seen by any agent that day."):
            low = 104 if set(m.group()) & set("gjpqy") else 101
            out.append((("1",), [72 + 6 * m.start(), 93, 71 + 6 * m.end(), low, m.group()]))
        return out

    monkeypatch.setattr(Reads, "words", words)
    monkeypatch.setattr(g, "Tesseract", Reads)
    path = write(tmp_path / "a.pdf", over(scan, _field("n", "not", 144, 100 - rise, 34)))
    assert [x[2] for x in said(parse(path))] == ["1. LUNA was not seen by any agent that day."]


def test_a_field_set_high_on_a_page_of_text_stays_on_its_line(tmp_path):
    words = over(typed("1. LUNA was"), typed("seen by any agent.", x=180))
    path = write(tmp_path / "a.pdf", over(words, _field("n", "not", 142, 95, 34)))
    assert [x[2] for x in said(parse(path))] == ["1. LUNA was not seen by any agent."]


def test_text_under_the_picture_of_a_scan_is_not_what_the_page_shows(tmp_path, monkeypatch):
    _sees(monkeypatch, "2. REYES sent 11 texts on March 3.")
    r = parse(
        write(tmp_path / "a.pdf", over(_at(0, 0, "2. REYES sent 14 texts on March 8."), scan))
    )
    assert [x[2] for x in said(r)] == ["2. REYES sent 11 texts on March 3."]


def test_the_row_numbers_of_two_tables_of_one_form_stay(tmp_path):
    rows = [f"{i}  9:{i + 10} PM  REYES  DIAZ" for i in range(1, 26)]
    page = typed(*rows, pitch=24)
    r = parse(write(tmp_path / "a.pdf", page, page))
    assert r.line_numbers == ()


def test_the_numbers_of_items_that_open_with_an_article_stay(tmp_path):
    items = [f"{i}  a black phone found in the coat of the owner of car {i}" for i in range(1, 13)]
    assert parse(write(tmp_path / "a.pdf", typed(*items, pitch=20))).line_numbers == ()


def test_the_fields_of_a_table_stay_with_their_rows(tmp_path):
    head = over(
        typed("Name", top=100), typed("Calls", top=100, x=250), typed("Texts", top=100, x=400)
    )
    names = over(typed("REYES", top=124), typed("DIAZ", top=148))
    cells = [
        ("a", "14", 250, 124),
        ("b", "62", 400, 124),
        ("c", "9", 250, 148),
        ("d", "45", 400, 148),
    ]
    fields = [_field(n, v, x, y, 60) for n, v, x, y in cells]
    text = " ".join(
        t for _, _, t in said(parse(write(tmp_path / "a.pdf", over(head, names, *fields))))
    )
    assert "REYES 14 62 DIAZ 9 45" in text


def test_a_field_in_a_wide_blank_under_a_longer_line_stays_in_its_sentence(tmp_path):
    first = over(typed("1. The call was made"), typed("by REYES to DIAZ.", x=200))
    second = over(typed("2. LUNA was", top=128), typed("seen at the store.", top=128, x=300))
    page = over(first, second, _field("n", "not", 230, 128, 40))
    got = said(parse(write(tmp_path / "a.pdf", page)))
    assert got[1][2] == "2. LUNA was not seen at the store."


def test_an_unread_scan_with_a_header_of_two_lines_is_a_scan(tmp_path, monkeypatch):
    ocr(monkeypatch, None)
    header = typed("Case 1:26-cr-00123-ABC Document 1 Filed 03/12/26 Page 2 of 3",
                   "United States District Court, Eastern District of North Carolina",
                   top=20, pitch=12)  # fmt: skip
    r = parse(write(tmp_path / "a.pdf", typed(AGENT), over(scan, header)))
    assert r.not_read == (NotRead(2, pdf_page.SCAN),)


def test_long_labels_set_sideways_do_not_turn_a_page_of_sentences(tmp_path):
    def chart(c: canvas.Canvas) -> None:
        typed("2. REYES did not call her on March 9, the day of the robbery,",
              "and she did not call him in the week after it.", pitch=14)(c)  # fmt: skip
        c.setFont("Times-Roman", 8)
        for i in range(12):
            c.saveState()
            c.translate(84 + 30 * i, 205)
            c.rotate(90)
            c.drawString(0, 0, f"(919) 555-01{i + 10} Raleigh, NC")
            c.restoreState()

    assert "REYES did not call her" in said(parse(write(tmp_path / "a.pdf", chart)))[0][2]


@pytest.mark.parametrize(
    ("sort", "kind"), [("Tx", None), ("Btn", "check boxes"), ("", "form field")]
)
def test_a_field_that_no_form_names_goes_by_its_own_kind(tmp_path, sort, kind):
    path = write(tmp_path / "a.pdf", over(typed(AGENT, SENT), _field("n", "Reset", 72, 300, 90)))
    held = path.read_bytes().replace(b"/AcroForm", b"/AcroGone")
    held = held.replace(b"/FT /Tx", b"/FT /" + sort.encode() if sort else b"/XX /Tx")
    path.write_bytes(held)
    r = parse(path)
    assert [x.what for x in r.not_read] == ([kind] if kind else [])
    assert ("Reset" in " ".join(t for _, _, t in said(r))) is (kind is None)


def test_the_report_and_the_tracer_go_by_the_last_import():
    log = [
        (0, "", "", "import.rows", json.dumps({"source_id": "s", "not_read": x}), "")
        for x in ([{"page": 2, "what": "scan"}], [])
    ]
    r = SimpleNamespace(log_length=2, words=SimpleNamespace(log=log))
    assert read_report._not_read(r, "s") == ""


# ---------------------------------------------------------------- the report


def test_the_report_names_what_was_not_read_and_the_tracer_agrees(tmp_path, monkeypatch):
    conn, sid, _ = _scan_case(tmp_path, monkeypatch, typed(AGENT, SENT), scan)
    pid = conn.execute("SELECT id FROM govdoc_paragraphs WHERE label = '2'").fetchone()[0]
    conn.execute(
        "INSERT INTO claims (id, paragraph_id, text, claim_type, status) VALUES (?, ?, ?, ?, ?)",
        ("claim:t:1", pid, SENT[3:], "communication", "accepted"),
    )
    conn.commit()
    html = " ".join(re.sub(r"<[^>]+>", "", render_report(conn)).split())
    want = "Not read: page 2 (a scan, with no text recognition on the computer that imported it)."
    assert "Mabillon did not read all of a.pdf." in html.replace("“", "").replace("”", "")
    assert want in html
    logged = SimpleNamespace(
        log_length=99,
        words=SimpleNamespace(
            log=[(0, "", "", a, p, "") for a, p in conn.execute(
                "SELECT action, payload_json FROM audit_log ORDER BY seq")]),
    )  # fmt: skip
    assert read_report._not_read(logged, sid) == pdf_page.in_report(pdf_page.logged(conn, sid))


def test_the_tracers_words_are_the_reports():
    payload = json.dumps(
        {"source_id": "s", "not_read": [{"page": x.page, "what": x.what} for x in EVERY]}
    )
    r = SimpleNamespace(
        log_length=1, words=SimpleNamespace(log=[(1, "", "", "import.rows", payload, "")])
    )
    assert read_report._not_read(r, "s") == pdf_page.in_report(EVERY)
    assert "pages 2 to 4 and 9 (a scan" in pdf_page.in_report(EVERY)


def test_a_document_read_whole_has_no_such_line(tmp_path, monkeypatch):
    conn, *_ = _scan_case(tmp_path, monkeypatch, typed(AGENT, SENT))
    assert "did not read all of" not in render_report(conn)
