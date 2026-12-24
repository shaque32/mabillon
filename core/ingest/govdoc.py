"""Government document ingest: PDF -> paragraphs with page, paragraph number and char span.

Implements GovDocIngester from core/contracts.py.

The definitions below are what an expert would need to reproduce a citation by hand.

- Page text. The text segments of one page in PDFium content order (one per line in
  ordinary documents), joined with "\\n". Fragments that sit on the same baseline (OCR often splits
  a paragraph number from its text) are joined into one line with a single space.
  OCR pages use the same rule on the OCR text layer.
- Span. char_start and char_end are offsets into that page text, and
  paragraph.text == page_text[char_start:char_end] exactly. Nothing is cleaned or rewritten.
- Paragraph number. para_no is the paragraph's position in the document, counting from 1.
  The number printed in the document goes in label ("7"), and stays inside the text too.
  A paragraph that runs across a page break is stored once per page under the same para_no
  and label.
- Page furniture. Lines in the top or bottom margin that are page numbers, or that repeat on
  most pages once digits are ignored (running headers, Bates stamps), are left out of
  paragraphs. They are listed in GovDocIngestResult.furniture so nothing is dropped silently;
  the case import counts them on screen and lists them in its audit-log entry.
- Footnote marks. A number or symbol set smaller and raised right after text is left out of
  the line only when a footnote block on the same page opens with that mark; otherwise it
  stays in the line, joined with a space, since it may be part of a value. Left-out marks are
  listed with the furniture (and in GovDocIngestResult.marks).
- OCR. A page is OCR'd only when its text layer is nearly empty and an image covers most of
  it (a scan, possibly with a Bates stamp on top). OCR text is not verbatim source text; its
  paragraphs carry ocr=True, and the pages are listed in GovDocIngestResult.ocr_pages and in
  the source's tool_version. If OCR
  is needed but Tesseract is not installed, ingest fails instead of returning empty pages.

The input is opened read-only, hashed with SHA-256 and parsed from the bytes in memory.
No network access: OCR runs the local Tesseract binary with local language data.
Libraries are permissively licensed (pypdfium2: Apache-2.0/BSD-3; Pillow: MIT-CMU).
"""

from __future__ import annotations

import hashlib
import io
import math
import re
import shutil
import sqlite3
import subprocess
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from itertools import groupby
from pathlib import Path

import pypdfium2 as pdfium
import pypdfium2.raw as pdfium_c
from pypdfium2.version import PDFIUM_INFO

from core.contracts import (
    DocKind,
    ExtractionType,
    Fidelity,
    GovDoc,
    GovDocParagraph,
    Source,
    SourceKind,
)
from core.encryption import open_input
from core.ingest import rows_digest
from core.ingest.source_file import require_sha256

PARSER_VERSION = "govdoc-pdf/5"

OCR_MAX_TEXT_CHARS = 50  # a page with fewer text-layer characters than this may be a scan
OCR_MIN_IMAGE_COVER = 0.5  # ...if images cover at least this share of the page
OCR_DPI = 300
MARGIN_FRAC = 0.08  # top and bottom band where headers, footers and Bates stamps live
REPEAT_FRAC = 0.6  # a margin line on at least this share of pages is furniture
PARA_GAP_RATIO = 1.35  # line pitch above this multiple of the page's usual pitch
FULL_LINE_FRAC = 0.9  # a line this share of the text width shows where the page's lines end
INDENT_PT = 12.0  # a first-line indent at least this deep starts a paragraph
MARK_RAISE = 0.2  # a footnote mark's foot sits at least this share of the line's height higher
MARK_RAISE_UNSIZED = 0.4  # the same when font sizes are unknown: clear of the descenders
NOTE_SIZE_RATIO = 0.88  # footnote text is set in a smaller font than the body above it
LINE_NUMBER_RUN = 10  # pleading paper: a left-edge column numbered 1, 2, 3 ... at least this far

_MARKER = re.compile(r"^\s*(\d{1,3})[.)]\s")
_PAGE_NUMBER = re.compile(
    r"^\s*(page\s+\d+(\s+of\s+\d+)?|-?\s*\d{1,4}\s*-?|\d+\s*/\s*\d+)\s*$", re.IGNORECASE
)
_TERMINAL = re.compile(r"[.!?:;\"'”’)\]]\s*$")
_SENTENCE_END = re.compile(r"[.!?][\"'”’)\]]*\s*$")
# Abbreviations at the end of a line. After a title that only stands before a name (and vs.) the
# sentence goes on with a name. After the others it may have ended, so the layout decides too:
# ranks and professions ('the rank of Det.'), Dr. (also Drive), Jr., No., company forms, dotted
# letters (U.S., a single initial), a.m. and p.m. Cased as printed, so "said no." still ends a
# sentence.
_TITLES = ("Mr", "Mrs", "Ms", "Mx", "vs")
_SHORT_FORMS = (
    *("Agt", "Capt", "Cmdr", "Col", "Cpl", "Det", "Dr", "Gen", "Hon", "Insp", "Lt", "Maj", "Ofc"),
    *("Prof", "Rev", "Sgt", "Supt", "Jr", "Sr", "No", "Nos", "Co", "Corp", "Inc", "Ltd"),
)
_TITLE_END = re.compile(rf"(?<![\w'’])(?:{'|'.join(_TITLES)})\.\s*$")
_ABBREVIATION_END = re.compile(
    r"(?:(?<![\w'’])(?:[^\W\d_]\.)+|(?<![^\W\d_])[AaPp]\.\s?[Mm]\."
    rf"|(?<![\w'’])(?:{'|'.join(_SHORT_FORMS)})\.)\s*$"
)
# 'Attachment A.', 'Phone C.': a letter that names a thing, not an initial
_LETTERED_END = re.compile(
    r"\b(?:Addendum|Annex|Apartment|Apt|Appendix|Area|Attachment|Block|Building|Count|Device"
    r"|Exhibit|Figure|Floor|Gate|Group|Item|Level|Lot|Part|Phone|Room|Schedule|Section|Subject"
    r"|Suite|Table|Tab|Unit|Victim|Wing|Witness|Zone)\s+[A-Z]\.\s*$",
    re.IGNORECASE,
)
# '14. ...', 'II. ...', 'C) ...'
_NUMBERED_HEADING = re.compile(r"^\s*(?:(?:\d{1,3}|[IVXLC]{2,})[.)]|[A-Z]\))\s")
# A heading's number or letter on its own, without its punctuation: 'V', 'XII', '3A', 'II.B'
_HEADING_LABEL = re.compile(
    r"(?:X{0,3}(?:IX|IV|V?I{0,3})|[A-Z]|\d{1,3}[A-Z]?)(?:\.(?:[IVX]+|[A-Z]|\d{1,2}))?"
)
_INITIALS = re.compile(r"[(\"'“‘]*(?:[^\W\d_]\.)+")  # 'J.', 'J.R.'
# One-word headings: read as a heading, not as the last word of a wrapped sentence
_HEADING_WORDS = frozenset(
    "ACCOUNTS ACRONYMS ACTIVITY ADDENDUM AFFIANT AFFIDAVIT AGENCY AGENTS ALLEGATIONS ANALYSIS"
    " ANNEX APPENDIX ARGUMENT ARGUMENTS ARREST ARRESTS ASSUMPTIONS ATTACHMENT ATTACHMENTS"
    " AUTHENTICATION AUTHORITIES AUTHORITY AUTHORIZATION BACKGROUND BASIS CALLS CASE CAUSE CAVEATS"
    " CERTIFICATION CHARGES CHRONOLOGY CLAIMS COMMUNICATIONS COMPLAINT CONCLUSION CONCLUSIONS"
    " CONSPIRACY CONTENTS COUNTS CREDENTIALS CRIMES CUSTODY DATA DECLARATION DEFENDANT DEFENDANTS"
    " DEFINITIONS DESCRIPTION DETAILS DEVICES DISCLOSURE DISCLOSURES DISCUSSION DOCUMENTS"
    " EDUCATION EMPLOYMENT EVENTS EVIDENCE EXAMINATION EXHIBIT EXHIBITS EXPERIENCE EXTRACTION"
    " FACTS FINDINGS FORFEITURE GLOSSARY HISTORY IDENTIFICATION IDENTITY INCIDENT INFORMANTS"
    " INTERVIEW INTERVIEWS INTRODUCTION INVENTORY INVESTIGATION ITEMS JURAT JURISDICTION"
    " LIMITATIONS LOCATION LOCATIONS MATERIALS MESSAGES METHOD METHODOLOGY METHODS NARRATIVE NOTES"
    " NOTICE OATH OBJECTIVE OBSERVATIONS OFFENSE OFFENSES OPINION OPINIONS ORDER OVERVIEW PARTIES"
    " PENALTIES PERSONNEL PERSONS PHONES PHOTOGRAPHS PLACES PRAYER PREAMBLE PREFACE PREMISES"
    " PROCEDURE PROCEDURES PROCESS PROPERTY PROVISIONS PURPOSE QUALIFICATIONS RECOMMENDATION"
    " RECOMMENDATIONS RECORDS REFERENCES RELIEF REPORT REQUEST REQUESTS RESULTS RETURN REVIEW"
    " SCHEDULE SCHEDULES SCOPE SEALING SEARCH SEARCHES SEIZURE SEIZURES SIGNATURE SOURCES"
    " STATEMENT STATEMENTS STATUTE STATUTES SUBJECT SUBJECTS SUMMARY SURVEILLANCE SUSPECT SUSPECTS"
    " TARGET TARGETS TECHNOLOGY TERMS TIMELINE TOOLS TRAINING VEHICLE VEHICLES VENUE VERIFICATION"
    " VICTIM VICTIMS VIOLATIONS WARRANT WARRANTS WITNESS WITNESSES".split()
)
_MARK = re.compile(r"^\s*(\d{1,3}|[*†‡§]{1,3})\s*$")  # a footnote mark on its own
_NOTE_START = re.compile(r"^\s*(\d{1,3}|[*†‡§]{1,3})(\s|$)")
_BARE_NUMBER = re.compile(r"^\s*(\d{1,2})\s*$")


class GovDocIngestError(Exception):
    pass


class OcrUnavailableError(GovDocIngestError):
    """A page needs OCR and Tesseract (or its language data) is not available locally."""


class AlreadyImportedError(GovDocIngestError):
    """The same file was imported before and today's parse differs from what is stored."""


@dataclass(frozen=True)
class Line:
    text: str
    x0: float
    y0: float
    x1: float
    y1: float
    start: int  # offset of the line in the page text
    end: int
    size: float | None = None  # font size of the line's text; None from OCR

    @property
    def height(self) -> float:
        return max(self.y1 - self.y0, 1.0)


@dataclass(frozen=True)
class PageText:
    page: int  # 1-based
    text: str
    lines: tuple[Line, ...]
    height: float
    ocr: bool
    marks: tuple[str, ...] = ()  # footnote marks left out of the body text, in reading order
    width: float = 0.0  # page width in points; 0 when not known


@dataclass(frozen=True)
class GovDocIngestResult:
    source: Source
    govdoc: GovDoc
    paragraphs: list[GovDocParagraph]
    pages: tuple[PageText, ...]
    ocr_pages: tuple[int, ...]
    furniture: tuple[tuple[int, str], ...]  # (page, text) left out: header/footer, then marks
    marks: tuple[tuple[int, str], ...] = ()  # (page, mark): the footnote marks among them


# ---------------------------------------------------------------- reading


def read_input(path: Path) -> tuple[bytes, str]:
    """Read the file once, read-only, and return its bytes and SHA-256 (of the plain bytes,
    when it is a copy in an encrypted case)."""
    with open_input(path) as f:
        data = f.read()
    return data, hashlib.sha256(data).hexdigest()


def _font_size(
    tp: pdfium.PdfTextPage, left: float, bottom: float, right: float, top: float
) -> float | None:
    """The font size of a text segment, from a character inside it; None if none is found."""
    mid = (bottom + top) / 2
    for x in (left + 0.5, (left + right) / 2, right - 0.5):
        idx = tp.get_index(x, mid, 1.0, 1.0)
        if idx is not None and idx >= 0:
            size = pdfium_c.FPDFText_GetFontSize(tp.raw, idx)
            if size > 0:
                return float(size)
    return None


def _raw_lines(page: pdfium.PdfPage) -> list[list]:
    """[x0, y0, x1, y1, text, font size or None] per text segment, top-down coordinates,
    content order."""
    height = page.get_height()
    tp = page.get_textpage()
    out: list[list] = []
    try:
        for i in range(tp.count_rects()):
            left, bottom, right, top = tp.get_rect(i)
            text = tp.get_text_bounded(left, bottom, right, top)
            text = text.replace("\r\n", " ").replace("\r", " ").replace("\n", " ")
            if text.strip():
                size = _font_size(tp, left, bottom, right, top)
                out.append([left, height - top, right, height - bottom, text, size])
    finally:
        tp.close()
    return out


def _same_baseline(a: list, b: list) -> bool:
    overlap = min(a[3], b[3]) - max(a[1], b[1])
    return overlap > 0.5 * min(a[3] - a[1], b[3] - b[1])


def _raised_mark(prev: list, r: list) -> bool:
    """A footnote mark printed raised, right after the text it marks ('p.m.,²'). When both font
    sizes are known the mark must be set smaller than the text before it; when they are not,
    it must sit well clear of that text's descenders ('see page' + '4' on the baseline is no
    mark: the box of 'page' reaches below the baseline)."""
    if not _MARK.match(r[4]):
        return False
    height = prev[3] - prev[1]
    right_after = prev[2] - 1 <= r[0] <= prev[2] + 8
    if not right_after:
        return False
    if prev[5] and r[5]:
        if r[5] >= NOTE_SIZE_RATIO * prev[5]:
            return False
        return prev[1] < r[3] < prev[3] - MARK_RAISE * height
    return prev[1] < r[3] < prev[3] - MARK_RAISE_UNSIZED * height


def _merge_baselines(
    raw: list[list], notes: frozenset[str] | None = None
) -> tuple[list[list], list[str]]:
    """Segments on one baseline become one line. A raised footnote mark is left out of the line
    (and returned), so the text on its either side stays one line and one sentence. With
    `notes` (the marks the page's footnote block opens with), only a mark found there is left
    out; any other raised number or symbol stays in the line, joined with a space, because it
    may be part of a printed value ('$25' and a raised '00', '10' and a raised '3')."""
    merged: list[list] = []
    marks: list[str] = []
    for r in raw:
        prev = merged[-1] if merged else None
        if prev is not None and _raised_mark(prev, r):
            mark = r[4].strip()
            if notes is None or mark in notes:
                marks.append(mark)
                continue
            prev[4] = f"{prev[4]} {mark}"
            prev[2] = max(prev[2], r[2])
            continue
        if prev is not None and _same_baseline(prev, r) and r[0] >= prev[2] - 1:
            prev[4] = f"{prev[4]} {r[4]}"
            sizes = [z for z in (*prev[5:6], *r[5:6]) if z]
            prev[5:] = [max(sizes) if sizes else None]
            prev[2] = max(prev[2], r[2])
            prev[1] = min(prev[1], r[1])
            prev[3] = max(prev[3], r[3])
        else:
            merged.append(list(r))
    return merged, marks


def _build_page(
    number: int, height: float, raw: list[list], ocr: bool, width: float = 0.0
) -> PageText:
    merged, marks = _merge_baselines([list(r) for r in raw])
    lines, parts = _lines_of(merged)
    if marks:
        # A raised mark is left out only when a footnote block on this page opens with it;
        # otherwise it is read again with the mark kept in its line.
        _, notes = _footnotes(list(lines))
        opened = frozenset(
            m.group(1) for n in notes if (m := _NOTE_START.match(n[0].text)) is not None
        )
        if not set(marks) <= opened:
            merged, marks = _merge_baselines([list(r) for r in raw], opened)
            lines, parts = _lines_of(merged)
    return PageText(number, "\n".join(parts), tuple(lines), height, ocr, tuple(marks), width)


def _lines_of(merged: list[list]) -> tuple[list[Line], list[str]]:
    lines: list[Line] = []
    parts: list[str] = []
    pos = 0
    for x0, y0, x1, y1, text, *rest in merged:
        if parts:
            pos += 1  # the "\n" joining this line to the previous one
        size = rest[0] if rest else None
        lines.append(Line(text, x0, y0, x1, y1, pos, pos + len(text), size))
        parts.append(text)
        pos += len(text)
    return lines, parts


def _needs_ocr(page: pdfium.PdfPage, raw: list[list]) -> bool:
    chars = sum(len(r[4].strip()) for r in raw)
    if chars >= OCR_MAX_TEXT_CHARS:
        return False
    w, h = page.get_size()
    if w <= 0 or h <= 0:
        return False
    covered = 0.0
    for obj in page.get_objects(filter=[pdfium_c.FPDF_PAGEOBJ_IMAGE]):
        left, bottom, right, top = obj.get_bounds()
        cw = min(right, w) - max(left, 0.0)
        ch = min(top, h) - max(bottom, 0.0)
        if cw > 0 and ch > 0:
            covered += cw * ch
    return covered / (w * h) >= OCR_MIN_IMAGE_COVER


class Tesseract:
    """Runs the locally installed Tesseract binary. No network, no Python bindings."""

    def __init__(self, cmd: str = "tesseract", tessdata: str | None = None, language: str = "eng"):
        self.cmd = cmd
        self.tessdata = tessdata
        self.language = language

    def version(self) -> str:
        exe = self._exe()
        out = subprocess.run(  # noqa: S603 - fixed argv, no shell
            [exe, "--version"], capture_output=True, text=True, check=False, timeout=30
        )
        first = (out.stdout or out.stderr).splitlines()
        return first[0].split()[-1] if first else "unknown"

    def _exe(self) -> str:
        exe = shutil.which(self.cmd)
        if exe is None:
            raise OcrUnavailableError(f"Tesseract not found ({self.cmd!r} is not on PATH)")
        return exe

    def lines(self, page: pdfium.PdfPage) -> list[list]:
        """OCR one page. [x0, y0, x1, y1, text] per OCR line, in PDF points, top-down."""
        scale = OCR_DPI / 72
        image = page.render(scale=scale, grayscale=True).to_pil()
        buf = io.BytesIO()
        image.save(buf, format="PNG")
        argv = [self._exe(), "stdin", "stdout", "-l", self.language, "--dpi", str(OCR_DPI)]
        if self.tessdata:
            argv += ["--tessdata-dir", self.tessdata]
        argv.append("tsv")
        proc = subprocess.run(  # noqa: S603 - fixed argv, no shell
            argv, input=buf.getvalue(), capture_output=True, check=False, timeout=300
        )
        if proc.returncode != 0:
            err = proc.stderr.decode("utf-8", "replace").strip().splitlines()
            raise OcrUnavailableError(f"Tesseract failed: {err[-1] if err else proc.returncode}")
        grouped: dict[tuple[str, str, str], list] = {}
        for row in proc.stdout.decode("utf-8").splitlines()[1:]:
            cols = row.split("\t")
            if len(cols) < 12 or cols[0] != "5" or not cols[11].strip():
                continue
            x, y, w, h = (int(c) / scale for c in cols[6:10])
            key = (cols[2], cols[3], cols[4])  # block, paragraph, line
            if key not in grouped:
                grouped[key] = [x, y, x + w, y + h, cols[11]]
            else:
                g = grouped[key]
                g[0], g[1] = min(g[0], x), min(g[1], y)
                g[2], g[3] = max(g[2], x + w), max(g[3], y + h)
                g[4] = f"{g[4]} {cols[11]}"
        return list(grouped.values())


def extract_pages(pdf: pdfium.PdfDocument, ocr: Tesseract) -> tuple[PageText, ...]:
    pages: list[PageText] = []
    for i in range(len(pdf)):
        page = pdf[i]
        try:
            raw = _raw_lines(page)
            scanned = _needs_ocr(page, raw)
            if scanned:
                try:
                    raw = ocr.lines(page)
                except OcrUnavailableError as e:
                    raise OcrUnavailableError(
                        f"page {i + 1} of this PDF is a scan, with no text to read, and this "
                        "computer has no text recognition for scans. Ask for a text PDF of the "
                        "document, or install Tesseract with its English language data and import "
                        f"it again. (Detail: {e}.)"
                    ) from e
            pages.append(_build_page(i + 1, page.get_height(), raw, scanned, page.get_width()))
        finally:
            page.close()
    return tuple(pages)


# ---------------------------------------------------------------- page furniture


def _in_margin(line: Line, height: float) -> bool:
    return line.y1 <= height * MARGIN_FRAC or line.y0 >= height * (1 - MARGIN_FRAC)


def _shape(text: str) -> str:
    return re.sub(r"\d+", "#", " ".join(text.split())).lower()


def _line_numbers(page: PageText) -> set[int]:
    """Line indexes of a pleading-paper line-number column: bare numbers left of all the other
    text on the page that run 1, 2, 3 ... from the top for at least LINE_NUMBER_RUN lines."""
    numbers = [k for k, ln in enumerate(page.lines) if _BARE_NUMBER.match(ln.text)]
    others = [ln.x0 for k, ln in enumerate(page.lines) if k not in set(numbers)]
    if len(numbers) < LINE_NUMBER_RUN or not others:
        return set()
    left = min(others)
    column = sorted(
        (k for k in numbers if page.lines[k].x1 <= left - 2), key=lambda k: page.lines[k].y0
    )
    run: list[int] = []
    for k in column:
        if int(page.lines[k].text) == len(run) + 1:
            run.append(k)
    return set(run) if len(run) >= LINE_NUMBER_RUN else set()


def find_furniture(pages: tuple[PageText, ...]) -> set[tuple[int, int]]:
    """(page, line index) of headers, footers, page numbers, Bates stamps and pleading-paper
    line numbers."""
    seen: dict[str, set[int]] = {}
    for p in pages:
        for line in p.lines:
            if _in_margin(line, p.height):
                seen.setdefault(_shape(line.text), set()).add(p.page)
    need = max(2, math.ceil(REPEAT_FRAC * len(pages)))
    out: set[tuple[int, int]] = set()
    for p in pages:
        for k, line in enumerate(p.lines):
            if not _in_margin(line, p.height):
                continue
            if _PAGE_NUMBER.match(line.text) or len(seen[_shape(line.text)]) >= need:
                out.add((p.page, k))
        out.update((p.page, k) for k in _line_numbers(p))
    return out


# ---------------------------------------------------------------- paragraphs


def _is_heading(text: str) -> bool:
    letters = [c for c in text if c.isalpha()]
    return bool(letters) and len(text) < 120 and all(c.isupper() for c in letters)


def _terminal(text: str) -> bool:
    return bool(_TERMINAL.search(text))


def _caps_run_on(prev: str, line: str, wrapped: bool) -> bool:
    """An all-capitals line that finishes the sentence before it ('... the name "ThisIs' /
    'DFIR."'), not a heading: the line before is body text left mid-sentence, and the line ends
    the sentence (a heading ends with no full stop). The full stop of an abbreviation does not
    end the line before when the line in capitals is one word that is neither a heading word
    nor a heading's number or letter, and either
    - the abbreviation is a title that only stands before a name ('from Mr.' / 'DIAZ.'; the
      word may have initials, 'J. DIAZ.'), or
    - the line before was `wrapped`: full, with no room for the word ('at 3:03 p.m.' /
      'EDT.')."""
    if not _is_heading(line) or not _SENTENCE_END.search(line) or _is_heading(prev):
        return False
    if not _terminal(prev):
        return True
    if _NUMBERED_HEADING.match(line):
        return False
    *initials, last = line.split()
    word = last.strip("().,;:!?\"'“”‘’")
    if word in _HEADING_WORDS or _HEADING_LABEL.fullmatch(word):
        return False
    if _TITLE_END.search(prev):
        return all(_INITIALS.fullmatch(i) for i in initials)
    return (
        wrapped
        and not initials
        and bool(_ABBREVIATION_END.search(prev))
        and not _LETTERED_END.search(prev)
    )


@dataclass
class _Para:
    page: int
    lines: list[Line]
    continues_previous: bool = False


def _right_edge(page: PageText, body: list[Line]) -> float:
    """Where the page's text lines end: the furthest line end, or the left margin mirrored on
    the page's width when that is further (a page whose lines are all short)."""
    if not body:
        return 0.0
    furthest = max(ln.x1 for ln in body)
    mirrored = page.width - min(ln.x0 for ln in body) if page.width else 0.0
    return max(furthest, mirrored)


def _room_left(prev: Line, line: Line, right: float) -> bool:
    """The line before stopped short: the next line's first word would have fitted after it,
    so the break was the writer's, not a wrap."""
    words = line.text.split()
    if not words or not prev.text:
        return False
    char = (prev.x1 - prev.x0) / max(len(prev.text), 1)
    return right - prev.x1 > char * (len(words[0]) + 1)


def _wrapped(page: PageText, body: list[Line], prev: Line, line: Line) -> bool:
    """`prev`, a line of `body`, was full: the first word of the line after it, at that line's
    own letter width (capitals are wide), would not have fitted. The page's lines are taken to
    end where its other lines do, if those fill most of the page (some printers wrap short of the
    margin), else at the left margin mirrored. False when the page's width is not known."""
    words = line.text.split()
    if not words or not prev.text or not page.width:
        return False
    left = min(ln.x0 for ln in body)
    margin = page.width - left
    furthest = max((ln.x1 for ln in body if ln is not prev), default=0.0)
    full = furthest >= left + FULL_LINE_FRAC * (margin - left)
    right = max(furthest, prev.x1) if full else margin
    word = (line.x1 - line.x0) * len(words[0]) / len(line.text)
    char = (prev.x1 - prev.x0) / len(prev.text)
    return right - prev.x1 < word + 2 * char  # a space, and the blank sides of the end letters


def _usual_pitch(lines: list[Line]) -> float:
    """The page's plain line pitch: the lower quartile of the steps down from line to line."""
    pitches = sorted(b.y0 - a.y0 for a, b in zip(lines, lines[1:], strict=False) if b.y0 > a.y0)
    return pitches[len(pitches) // 4] if pitches else 0.0


def _split_page(
    page: PageText,
    body: list[Line],
    last_marker: int | None,
    grid: float | None = None,
    opens_run_on: bool = False,
) -> tuple[list[_Para], int | None]:
    """Group body lines into paragraphs. Returns the paragraphs and the last printed
    paragraph number seen, so numbering can carry across pages. `grid` is the line pitch of a
    pleading page's numbered lines, which a single-spaced caption must not shrink.
    `opens_run_on`: the first line finishes the page before's last sentence (_caps_run_on), so
    what follows it is a paragraph of its own."""
    paras: list[_Para] = []
    usual = grid if grid else _usual_pitch(body)
    right = _right_edge(page, body)
    ended = opens_run_on  # the line before, in capitals, finished a sentence past an
    # abbreviation (_caps_run_on), so what follows is a paragraph of its own
    for line in body:
        cur = paras[-1] if paras else None
        new = cur is None
        if cur is not None:
            prev = cur.lines[-1]
            pitch = line.y0 - prev.y0
            m = _MARKER.match(line.text)
            expected = 1 if last_marker is None else last_marker + 1
            if pitch > PARA_GAP_RATIO * usual or pitch < 0:
                new = True  # blank space before the line, or a jump back up (new column)
            elif ended:
                new = True
            elif (
                m
                and int(m.group(1)) == expected
                and (
                    _terminal(prev.text)
                    or (last_marker is not None and _room_left(prev, line, right))
                )
            ):
                # the next printed paragraph number: after a finished sentence, or, once
                # numbering has started, after a line that stopped short of the margin with
                # room for the number (a paragraph cut short there shows as possibly
                # incomplete, page_break_note). A full line before "5. They ..." is a wrapped
                # sentence ("... met on January / 5. They ..."), not a new paragraph.
                new = True
            elif (
                len(cur.lines) >= 2
                and line.x0 >= cur.lines[1].x0 + INDENT_PT
                and _terminal(prev.text)
            ):
                new = True  # first-line indent
            elif _is_heading(cur.lines[0].text) != _is_heading(line.text) and not (
                _caps_run_on(prev.text, line.text, _wrapped(page, body, prev, line))
            ):
                new = True  # a heading starts or ends (a body line after a run-on capitals line
                # keeps its paragraph, as the paragraph's first line is body text)
            ended = (
                not new
                and _is_heading(line.text)
                and not _is_heading(cur.lines[0].text)
                and _terminal(prev.text)
            )
        if new:
            paras.append(_Para(page.page, [line]))
        else:
            paras[-1].lines.append(line)
        m = _MARKER.match(line.text)
        if m and new:
            n = int(m.group(1))
            if n == (1 if last_marker is None else last_marker + 1):
                last_marker = n
    return paras, last_marker


def _smaller(block: list[Line], above: list[Line]) -> bool:
    """The block's text is set smaller than the body above it, by font size where the PDF gives
    one for every line (never for OCR)."""
    note = [ln.size for ln in block if not _MARK.match(ln.text)]
    body = [ln.size for ln in above]
    if not note or not body or None in note or None in body:
        return False
    body_size = sorted(body)[len(body) // 2]  # type: ignore[type-var]
    return max(note) < NOTE_SIZE_RATIO * body_size  # type: ignore[operator]


def _footnotes(body: list[Line]) -> tuple[list[Line], list[list[Line]]]:
    """Split a trailing footnote block off the page's body lines: below a gap, set smaller than
    the body, opening with a footnote mark. Returns the body lines and one line list per note."""
    if len(body) < 3:
        return body, []
    usual = _usual_pitch(body)
    for k in range(1, len(body)):
        if not _NOTE_START.match(body[k].text):
            continue
        if body[k].y0 - body[k - 1].y0 <= PARA_GAP_RATIO * usual:
            continue
        above, block = body[:k], body[k:]
        if any(b.y0 < a.y0 for a, b in zip(block, block[1:], strict=False)):
            continue  # the block must run down the page to its foot
        if not _smaller(block, above):
            continue
        notes: list[list[Line]] = []
        for ln in block:
            mark_line = bool(_NOTE_START.match(ln.text))
            joined_mark = bool(notes) and len(notes[-1]) == 1 and _MARK.match(notes[-1][0].text)
            if mark_line and not joined_mark:
                notes.append([ln])
            else:
                notes[-1].append(ln)
        return above, notes
    return body, []


_ITEM = re.compile(r"^\s*[a-z]{1,4}[.)]\s")  # a lettered or roman sub-item: "a. ", "ii) "
_CLOSERS = "\"'”’)]"


def _quote_ran_on(prev: str, first: str) -> bool:
    """A closing quote or bracket only seemed to end the sentence: the next page opens in lower
    case ('asked "This Is DFIR," / and then ...'). Not after a full stop or a colon, and not
    when the page opens with a lettered item ('a. On March 3 ...')."""
    return (
        prev.rstrip()[-1:] in _CLOSERS and first.lstrip()[:1].islower() and not _ITEM.match(first)
    )


@dataclass(frozen=True)
class _Row:
    page: int
    para_no: int
    label: str | None
    start: int
    end: int
    text: str
    ocr: bool


RUN_TO_START_MID_DOCUMENT = 3  # numbers in a row that let numbering start above 1


def _first_marker(pages: tuple[PageText, ...], furniture: set[tuple[int, int]]) -> int | None:
    """Where printed paragraph numbering starts, when it does not start at 1. An excerpt
    ('paragraphs 1 to 20 omitted') opens at 21; it counts only if the numbers after it run on
    (21, 22, 23), so a wrapped line that happens to start with '2.' never starts numbering."""
    markers = [
        int(m.group(1))
        for p in pages
        for k, ln in enumerate(p.lines)
        if (p.page, k) not in furniture and (m := _MARKER.match(ln.text))
    ]
    if 1 in markers:
        return None  # numbered from 1: the usual rule applies
    for i, n in enumerate(markers):
        want = n + 1
        for later in markers[i + 1 :]:
            if later == want:
                want += 1
                if want - n >= RUN_TO_START_MID_DOCUMENT:
                    return n
    return None


def segment(pages: tuple[PageText, ...], furniture: set[tuple[int, int]]) -> list[_Row]:
    """Every paragraph, in reading order."""
    out: list[_Row] = []
    para_no = 0
    label: str | None = None
    start_at = _first_marker(pages, furniture)
    last_marker: int | None = start_at - 1 if start_at is not None else None
    prev_text: str | None = None
    before: tuple[PageText, list[Line]] | None = None  # the last page with body lines
    notes: list[tuple[PageText, list[Line]]] = []
    for p in pages:
        body = [ln for k, ln in enumerate(p.lines) if (p.page, k) not in furniture]
        body, page_notes = _footnotes(body)
        notes += [(p, n) for n in page_notes]
        numbered = sorted((p.lines[k] for k in _line_numbers(p)), key=lambda ln: ln.y0)
        grid = _usual_pitch(numbered) if numbered else None
        m = _MARKER.match(body[0].text) if body else None
        opens_run_on = (
            bool(body)
            and prev_text is not None
            and before is not None
            and not (m and int(m.group(1)) == (1 if last_marker is None else last_marker + 1))
            and _caps_run_on(prev_text, body[0].text, _wrapped(*before, before[1][-1], body[0]))
        )
        paras, marker_after = _split_page(p, body, last_marker, grid, opens_run_on)
        for i, para in enumerate(paras):
            first = para.lines[0].text
            m = _MARKER.match(first)
            starts_numbered = bool(m) and int(m.group(1)) == (
                1 if last_marker is None else last_marker + 1
            )
            continues = (
                i == 0
                and prev_text is not None
                and (
                    opens_run_on
                    # a sentence left open, or one a closing quote only seemed to end: a paragraph
                    # never opens in lower case ('the user "DFIR Two"' / 'asked "This Is DFIR,"')
                    or (
                        (not _terminal(prev_text) or _quote_ran_on(prev_text, first))
                        and not _is_heading(prev_text)
                        and not _is_heading(first)
                    )
                )
                and not starts_numbered
            )
            if not continues:
                para_no += 1
                label = m.group(1) if m and starts_numbered else None
            start, end = para.lines[0].start, para.lines[-1].end
            text = p.text[start:end]
            out.append(_Row(p.page, para_no, label, start, end, text, p.ocr))
            prev_text = text
            if m and starts_numbered:
                last_marker = int(m.group(1))
        last_marker = marker_after if marker_after is not None else last_marker
        if body:
            before = (p, body)
    # Footnotes are paragraphs of their own, numbered after the body so a paragraph that runs on
    # past a footnote block keeps one number.
    for p, lines in notes:
        para_no += 1
        start, end = lines[0].start, lines[-1].end
        out.append(_Row(p.page, para_no, None, start, end, p.text[start:end], p.ocr))
    return out


# ---------------------------------------------------------------- document kind


_KIND_WORDS: tuple[tuple[DocKind, tuple[str, ...]], ...] = (
    (DocKind.AFFIDAVIT, ("AFFIDAVIT", "SWORN STATEMENT")),
    (DocKind.FORENSIC_REPORT, ("FORENSIC", "EXTRACTION REPORT", "EXAMINATION REPORT")),
    (DocKind.POLICE_REPORT, ("INCIDENT REPORT", "POLICE", "OFFENSE REPORT", "ARREST REPORT")),
)


def classify(title: str, opening: str) -> DocKind:
    """Keyword match on the title, then on the opening text. OTHER when nothing matches."""
    for text in (title.upper(), opening.upper()):
        for kind, words in _KIND_WORDS:
            if any(w in text for w in words):
                return kind
    return DocKind.OTHER


# ---------------------------------------------------------------- ingester


class PdfGovDocIngester:
    """GovDocIngester for PDF affidavits, police reports and forensic reports."""

    def __init__(
        self,
        doc_kind: DocKind | None = None,
        *,
        tessdata: str | None = None,
        ocr_language: str = "eng",
        tesseract_cmd: str = "tesseract",
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        expected_sha256: str | None = None,
    ) -> None:
        self.doc_kind = doc_kind  # None: classify from the title and opening text
        self.ocr = Tesseract(tesseract_cmd, tessdata, ocr_language)  # None: Tesseract's default
        self.clock = clock
        self.expected_sha256 = expected_sha256  # refuse other bytes (source_file.require_sha256)

    def ingest(self, path: Path, conn: sqlite3.Connection) -> tuple[GovDoc, list[GovDocParagraph]]:
        result = self.ingest_full(path, conn)
        return result.govdoc, result.paragraphs

    def parse(self, path: Path) -> GovDocIngestResult:
        """Parse without touching a database."""
        data, sha = read_input(path)
        require_sha256(path.name, self.expected_sha256, sha)  # before parsing or OCR
        try:
            pdf = pdfium.PdfDocument(data)
        except pdfium.PdfiumError as e:
            if "password" in str(e).lower():
                raise GovDocIngestError(f"{path.name} is password protected") from e
            raise GovDocIngestError(f"{path.name} is not a readable PDF: {e}") from e
        try:
            pages = extract_pages(pdf, self.ocr)
            meta_title = pdf.get_metadata_dict().get("Title") or ""
        finally:
            pdf.close()

        furniture = find_furniture(pages)
        rows = segment(pages, furniture)
        ocr_pages = tuple(p.page for p in pages if p.ocr)

        key = sha[:16]
        version = f"{PARSER_VERSION} pdfium-{PDFIUM_INFO}"
        if ocr_pages:
            version += f" ocr:tesseract-{self.ocr.version()}:{self.ocr.language}:pages=" + ",".join(
                str(n) for n in ocr_pages
            )
        source = Source(
            id=f"src:{key}",
            kind=SourceKind.GOVDOC,
            fidelity=Fidelity.UNKNOWN,
            extraction_type=ExtractionType.NOT_APPLICABLE,
            file_name=path.name,
            sha256=sha,
            tool_name="baker-govdoc",
            tool_version=version,
            imported_at_utc=self.clock(),
        )
        first_line = rows[0].text.split("\n", 1)[0].strip() if rows else ""
        title = " ".join(meta_title.split()) or first_line or path.stem
        opening = " ".join(r.text for r in rows[:3])
        govdoc = GovDoc(
            id=f"govdoc:{key}",
            source_id=source.id,
            title=title,
            doc_kind=self.doc_kind or classify(title, opening),
        )
        paragraphs = [
            GovDocParagraph(
                id=f"para:{key}:{r.page}:{r.para_no}",
                govdoc_id=govdoc.id,
                page=r.page,
                para_no=r.para_no,
                label=r.label,
                char_start=r.start,
                char_end=r.end,
                text=r.text,
                ocr=r.ocr,
            )
            for r in rows
        ]
        marks = tuple((p.page, m) for p in pages for m in p.marks)
        dropped = (
            tuple(
                (p.page, p.lines[k].text)
                for p in pages
                for k in range(len(p.lines))
                if (p.page, k) in furniture
            )
            + marks
        )
        return GovDocIngestResult(source, govdoc, paragraphs, pages, ocr_pages, dropped, marks)

    def ingest_full(self, path: Path, conn: sqlite3.Connection) -> GovDocIngestResult:
        """Parse and write sources, govdocs and govdoc_paragraphs in one transaction.

        Re-importing the same file returns what is stored if today's parse matches it,
        and raises AlreadyImportedError if it does not (the parser changed).
        """
        result = self.parse(path)  # refuses bytes other than expected_sha256 before parsing
        stored = load(conn, result.govdoc.id)
        if stored is not None:
            govdoc, paragraphs = stored
            if govdoc != result.govdoc or paragraphs != result.paragraphs:
                raise AlreadyImportedError(
                    f"{path.name} was imported before as {govdoc.id} and parses differently "
                    f"now ({PARSER_VERSION}); refusing to overwrite stored paragraphs"
                )
            return GovDocIngestResult(
                result.source,
                govdoc,
                paragraphs,
                result.pages,
                result.ocr_pages,
                result.furniture,
                result.marks,
            )
        s = result.source
        with conn:
            conn.execute(
                "INSERT INTO sources (id, kind, fidelity, extraction_type, file_name, sha256,"
                " tool_name, tool_version, extracted_at_utc, imported_at_utc)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    s.id,
                    s.kind.value,
                    s.fidelity.value,
                    s.extraction_type.value,
                    s.file_name,
                    s.sha256,
                    s.tool_name,
                    s.tool_version,
                    None,
                    s.imported_at_utc.astimezone(UTC).isoformat().replace("+00:00", "Z"),
                ),
            )
            g = result.govdoc
            conn.execute(
                "INSERT INTO govdocs (id, source_id, title, doc_kind) VALUES (?, ?, ?, ?)",
                (g.id, g.source_id, g.title, g.doc_kind.value),
            )
            conn.executemany(
                "INSERT INTO govdoc_paragraphs"
                " (id, govdoc_id, page, para_no, label, char_start, char_end, text, ocr)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                [
                    (
                        p.id,
                        p.govdoc_id,
                        p.page,
                        p.para_no,
                        p.label,
                        p.char_start,
                        p.char_end,
                        p.text,
                        int(p.ocr),
                    )
                    for p in result.paragraphs
                ],
            )
            # The document's rows, bound to the audit log, so a bundle can check them.
            rows_digest.log(conn, s.imported_at_utc, s.id)
        return result


def load(conn: sqlite3.Connection, govdoc_id: str) -> tuple[GovDoc, list[GovDocParagraph]] | None:
    row = conn.execute(
        "SELECT id, source_id, title, doc_kind FROM govdocs WHERE id = ?", (govdoc_id,)
    ).fetchone()
    if row is None:
        return None
    govdoc = GovDoc(id=row[0], source_id=row[1], title=row[2], doc_kind=DocKind(row[3]))
    paragraphs = [
        GovDocParagraph(
            id=r[0],
            govdoc_id=r[1],
            page=r[2],
            para_no=r[3],
            label=r[4],
            char_start=r[5],
            char_end=r[6],
            text=r[7],
            ocr=bool(r[8]),
        )
        for r in conn.execute(
            "SELECT id, govdoc_id, page, para_no, label, char_start, char_end, text, ocr"
            " FROM govdoc_paragraphs WHERE govdoc_id = ? ORDER BY page, para_no",
            (govdoc_id,),
        )
    ]
    return govdoc, paragraphs


# ---------------------------------------------------------------- whole paragraphs


@dataclass(frozen=True)
class WholeParagraph:
    """A paragraph read whole: a paragraph that runs across a page break is stored as one row
    per page (same para_no), and every reader of its words needs all of them."""

    first: GovDocParagraph  # the part on the page where it starts; its id names the paragraph
    text: str  # every part's text, in page order, joined by a line break
    part_ids: tuple[str, ...]
    part_pages: tuple[int, ...] = ()  # each part's page, in the same order
    part_starts: tuple[int, ...] = ()  # where each part's text starts in `text`

    def page_at(self, i: int) -> int:
        """The printed page that holds character i of the whole text."""
        page = self.first.page
        for start, p in zip(self.part_starts, self.part_pages, strict=False):
            if start <= i:
                page = p
        return page


def whole_paragraphs(conn: sqlite3.Connection) -> list[WholeParagraph]:
    """Every paragraph of every government document, read whole, in document order."""
    rows = conn.execute(
        "SELECT id, govdoc_id, page, para_no, label, char_start, char_end, text, ocr"
        " FROM govdoc_paragraphs ORDER BY govdoc_id, para_no, page, char_start, id"
    ).fetchall()
    out: list[WholeParagraph] = []
    for _, group in groupby(rows, key=lambda r: (r[1], r[3])):
        parts = list(group)
        r = parts[0]
        first = GovDocParagraph(
            id=r[0],
            govdoc_id=r[1],
            page=r[2],
            para_no=r[3],
            label=r[4],
            char_start=r[5],
            char_end=r[6],
            text=r[7],
            ocr=any(bool(p[8]) for p in parts),
        )
        text = "\n".join(p[7] for p in parts)
        starts, at = [], 0
        for p in parts:
            starts.append(at)
            at += len(p[7]) + 1
        out.append(
            WholeParagraph(
                first,
                text,
                tuple(p[0] for p in parts),
                tuple(p[2] for p in parts),
                tuple(starts),
            )
        )
    return out


def whole_text(conn: sqlite3.Connection, paragraph_id: str) -> str | None:
    """The whole text of the paragraph a stored row belongs to, or None if there is no such row."""
    rows = conn.execute(
        "SELECT b.text FROM govdoc_paragraphs a JOIN govdoc_paragraphs b"
        " ON b.govdoc_id = a.govdoc_id AND b.para_no = a.para_no"
        " WHERE a.id = ? ORDER BY b.page, b.char_start, b.id",
        (paragraph_id,),
    ).fetchall()
    return "\n".join(r[0] for r in rows) if rows else None


def _joined_for_sure(before: str, after: str) -> bool:
    """A page-break join that needs no layout guess: the first part stops mid-sentence and the
    next opens in lower case."""
    return not _terminal(before) and after.lstrip()[:1].islower()


def _footnotes_from(conn: sqlite3.Connection, govdoc_id: str) -> int:
    """The first para_no of the document's footnotes (segment numbers them after the body: the
    trailing run of unnumbered paragraphs that open with a note mark), or one past the last
    paragraph when there are none."""
    rows = conn.execute(
        "SELECT para_no, label, text FROM govdoc_paragraphs WHERE govdoc_id = ?"
        " ORDER BY para_no DESC, page, char_start, id",
        (govdoc_id,),
    ).fetchall()
    if not rows:
        return 1
    start = rows[0][0] + 1
    seen: set[int] = set()
    for para_no, label, text in rows:
        if para_no in seen:
            continue  # a later part of a paragraph already judged
        seen.add(para_no)
        if label is not None or not _NOTE_START.match(text):
            break
        start = para_no
    return start


def page_break_note(conn: sqlite3.Connection, paragraph_id: str) -> str | None:
    """A warning for a paragraph whose reading is a layout guess: parts joined across a page
    break by anything but a sentence running on in lower case, or a paragraph that ends
    mid-sentence (cut short, perhaps, by a page break or a misread line). None when neither."""
    row = conn.execute(
        "SELECT govdoc_id, para_no FROM govdoc_paragraphs WHERE id = ?", (paragraph_id,)
    ).fetchone()
    if row is None:
        return None
    parts = conn.execute(
        "SELECT page, text FROM govdoc_paragraphs WHERE govdoc_id = ? AND para_no = ?"
        " ORDER BY page, char_start, id",
        row,
    ).fetchall()
    notes: list[str] = []
    for (p1, t1), (p2, t2) in zip(parts, parts[1:], strict=False):
        if not _joined_for_sure(t1, t2):
            notes.append(
                f"read as running on from page {p1} to page {p2}; check on the printed pages"
                " that it does"
            )
    text = parts[-1][1].rstrip()
    notes_from = _footnotes_from(conn, row[0])
    later = row[1] < notes_from - 1  # more of the body follows (footnotes do not count)
    if row[1] < notes_from and later and not _terminal(text) and not _is_heading(text):
        notes.append(
            f"ends mid-sentence on page {parts[-1][0]} and may be incomplete;"
            " check the printed page"
        )
    return "; ".join(notes) or None
