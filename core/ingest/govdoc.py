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
  paragraphs. So is a line at the edge of the page's text, printed at one height on two or more
  pages, whose words stay the same and whose numbers stay the same or count the pages (a footer
  set higher than the margin, a header on every other page), and the rule drawn in underscores
  above a footnote block. They are listed in GovDocIngestResult.furniture so nothing is dropped
  silently; the case import counts them on screen and lists them in its audit-log entry.
- Footnote marks. A number or symbol set smaller and raised right after text, or a superscript
  digit character (²) after a word or its punctuation, is left out of the line only when a
  footnote block on the same page opens with that mark, in either form; otherwise it stays in the
  line (a raised number joined with a space), since it may be part of a value. A superscript
  character after a digit, a unit or a single letter (10³, m², x²) always stays, and
  so does a raised number there when the page has another mark for that footnote. Left-out marks
  are listed with the furniture (and in GovDocIngestResult.marks).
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

PARSER_VERSION = "govdoc-pdf/6"

OCR_MAX_TEXT_CHARS = 50  # a page with fewer text-layer characters than this may be a scan
OCR_MIN_IMAGE_COVER = 0.5  # ...if images cover at least this share of the page
OCR_DPI = 300
MARGIN_FRAC = 0.08  # top and bottom band where headers, footers and Bates stamps live
EDGE_FRAC = 0.125  # the wider band where a line must also keep its place and words to be one
SAME_PLACE_PT = 3.0  # a running line's height on the page varies by at most this much
REPEAT_FRAC = 0.6  # a margin line on at least this share of pages is furniture
PARA_GAP_RATIO = 1.35  # line pitch above this multiple of the page's usual pitch
FULL_LINE_FRAC = 0.9  # a line this share of the text width shows where the page's lines end
RUN_ON_GAP_RATIO = 2.6  # a full line left mid-sentence runs on over a gap up to this many pitches
INDENT_PT = 12.0  # a first-line indent at least this deep starts a paragraph
MARK_RAISE = 0.2  # a footnote mark's foot sits at least this share of the line's height higher
MARK_RAISE_UNSIZED = 0.4  # the same when font sizes are unknown: clear of the descenders
NOTE_SIZE_RATIO = 0.88  # footnote text is set in a smaller font than the body above it
LINE_NUMBER_RUN = 10  # pleading paper: a left-edge column numbered 1, 2, 3 ... at least this far

_MARKER = re.compile(r"^\s*(\d{1,3})[.)]\s")
_PAGE_NUMBER = re.compile(
    r"^\s*(page\s+\d+(\s+of\s+\d+)?|-?\s*\d{1,4}\s*-?|\d+\s*/\s*\d+)\s*$", re.IGNORECASE
)
_SUPERSCRIPTS = "⁰¹²³⁴⁵⁶⁷⁸⁹"  # all of them, though Unicode keeps ¹ ² ³ apart from the rest
_PLAIN_DIGITS = str.maketrans(_SUPERSCRIPTS, "0123456789")
# a superscript left at the end of a line (a mark whose footnote is not on the page) does not
# hide the full stop before it
_TERMINAL = re.compile(rf"[.!?:;\"'”’)\]][{_SUPERSCRIPTS}]*\s*$")
_SENTENCE_END = re.compile(rf"[.!?][\"'”’)\]]*[{_SUPERSCRIPTS}]*\s*$")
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
# A last word no sentence and no heading stops at, or a comma: 'none of', 'and the', 'was sent to'
_UNFINISHED = re.compile(
    r"(?:,|(?<![\w'’-])(?:a|an|the|this|that|these|those|its|his|her|their|my|our|your|each|every|any"
    r"|no|not|of|to|from|by|with|for|at|on|in|into|between|among|under|during|until|before|after"
    r"|about|approximately|via|than|and|or|but|nor|if|when|while|because|although|whether|which"
    r"|who|whose|where|as|is|are|was|were|be|been|has|have|had|does|did|do|will|would|could"
    r"|should|may|might|only|also))\s*$"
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
_ONE_MARK = rf"(?:\d{{1,3}}|[{_SUPERSCRIPTS}]{{1,3}}|[*†‡§]{{1,3}})"
_MARK = re.compile(rf"^\s*({_ONE_MARK}(?:,\s?{_ONE_MARK})*)\s*$")  # a mark, or '2,3', on its own
# How a footnote opens: '2 Times', '²Times', '*Times'; a plain number needs the space.
_NOTE_START = re.compile(rf"^\s*([{_SUPERSCRIPTS}]{{1,3}}|[*†‡§]{{1,3}}|\d{{1,3}}(?=\s|$))")
# '2. Times', '[2] Times', '(2) Times': also how a list item opens, so read as a footnote only
# in small type under text that holds the mark
_NOTE_START_LIKE_ITEM = re.compile(r"^\s*(?:(\d{1,3})\.|\[(\d{1,3})\]|\((\d{1,3})\))\s")
_SUPERSCRIPT_RUN = re.compile(
    rf"(?<![{_SUPERSCRIPTS}⁺⁻])[{_SUPERSCRIPTS}]{{1,3}}(?:,\s?[{_SUPERSCRIPTS}]{{1,3}})*"
    rf"(?![\w{_SUPERSCRIPTS}⁺⁻])"
)
_SYMBOL_MARK = re.compile(r"(?<=[\w.,;:!?)\"'”’])[*†‡§]{1,3}(?!\w)")
_BRACKET_MARK = re.compile(r"\[(\d{1,3})\]")
_UNITS = frozenset("mm cm dm km in ft yd mi sq".split())  # 'm' and 'x' are single letters
_RULE = re.compile(r"^\s*[_\u2014\u2015\u2500-]{5,}\s*$")  # the line over a footnote block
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
    raised: bool = False  # it opens with a number or symbol set smaller and raised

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
    # a point can fall in a space, so the whole segment is tried before giving up: one line of
    # unknown size would hide the page's footnote block
    across = (left + (right - left) * i / 24 for i in range(1, 24))
    for x in (left + 0.5, (left + right) / 2, right - 0.5, *across):
        idx = tp.get_index(x, mid, 1.0, 1.0)
        if idx is not None and idx >= 0:
            if pdfium_c.FPDFText_IsGenerated(tp.raw, idx) == 1:
                continue  # a space PDFium put in itself, with a size of its own (1.0)
            size = pdfium_c.FPDFText_GetFontSize(tp.raw, idx)
            if size > 0:
                return float(size)
    return None


def _one_line(text: str) -> str:
    return text.replace("\r\n", " ").replace("\r", " ").replace("\n", " ")


def _without_neighbour(
    tp: pdfium.PdfTextPage, height: float, r: list, mark: list, at_end: bool
) -> None:
    """PDFium reads a raised mark set tight against a segment with the segment as well ('4', then
    '4 an iPhone'). It is taken off the segment only when the page's own run of characters shows
    the segment without it beside the mark; 'lasted' with a raised 3, then '3 minutes', keeps
    its 3."""
    text, number = r[4].strip(), mark[4].strip()
    alone = (text[: -len(number)] if at_end else text[len(number) :]).strip()
    if not alone or not (text.endswith(number) if at_end else text.startswith(number)):
        return
    middle = height - (mark[1] + mark[3]) / 2
    x = mark[2] - 0.5 if at_end else mark[0] + 0.5  # its last digit, its first
    i = tp.get_index(x, middle, 0.5, 0.5)
    if i is None or i < 0:
        return
    near = 12  # characters of the segment looked at, white space aside
    if at_end:
        first = i - len(number) + 1
        start = max(0, first - 3 * near)
        run = tp.get_text_range(start, i + 1 - start)
        beside = "".join(run[: first - start].split())
        whole, without = "".join(text.split())[-near:], "".join(alone.split())[-near:]
        same = run.endswith(number) and beside.endswith(without) and not beside.endswith(whole)
    else:
        run = tp.get_text_range(i, 3 * near)
        beside = "".join(run[len(number) :].split())
        whole, without = "".join(text.split())[:near], "".join(alone.split())[:near]
        same = (
            run.startswith(number) and beside.startswith(without) and not beside.startswith(whole)
        )
    if same:
        r[4] = alone


def _raw_lines(page: pdfium.PdfPage) -> list[list]:
    """[x0, y0, x1, y1, text, font size or None] per text segment, top-down coordinates,
    content order."""
    height = page.get_height()
    tp = page.get_textpage()
    out: list[list] = []
    try:
        for i in range(tp.count_rects()):
            left, bottom, right, top = tp.get_rect(i)
            text = _one_line(tp.get_text_bounded(left, bottom, right, top))
            if not text.strip():
                continue
            size = _font_size(tp, left, bottom, right, top)
            r = [left, height - top, right, height - bottom, text, size]
            prev = out[-1] if out else None
            before = out[-2] if len(out) > 1 else None
            if prev is not None and _raised_mark(prev, r):
                _without_neighbour(tp, height, prev, r, at_end=True)
            if before is not None and prev is not None and _raised_mark(before, prev):
                _without_neighbour(tp, height, r, prev, at_end=False)
            out.append(r)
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
    mark: the box of 'page' reaches below the baseline). A superscript character is raised
    within its own type, so only its place tells."""
    if not _MARK.match(r[4]):
        return False
    height = prev[3] - prev[1]
    right_after = prev[2] - 1 <= r[0] <= prev[2] + 8
    if not right_after:
        return False
    if _SUPERSCRIPT_RUN.fullmatch(r[4].strip()):
        return prev[1] < r[3] and r[1] < prev[3]
    if prev[5] and r[5]:
        if r[5] >= NOTE_SIZE_RATIO * prev[5]:
            return False
        return prev[1] < r[3] < prev[3] - MARK_RAISE * height
    return prev[1] < r[3] < prev[3] - MARK_RAISE_UNSIZED * height


def _marks_in(run: str) -> list[str]:
    """The marks of '2', '²' or '²,³' in plain digits, so that '2' and '²' are one mark."""
    return [m.strip().translate(_PLAIN_DIGITS) for m in run.split(",")]


def _value_before(text: str) -> bool:
    """A number, a unit or a single letter right before a superscript: '10³', 'm²', 'x²'."""
    if text[-1:].isdigit():
        return True
    word = re.search(r"[^\W\d_]+$", text)
    return word is not None and (len(word.group()) == 1 or word.group().lower() in _UNITS)


@dataclass(frozen=True)
class _Marks:
    """What is known about a page's footnotes when its lines are put together."""

    opened: frozenset[str]  # the marks its footnotes open with
    clear: frozenset[str]  # the marks that stand in the text after something other than a value


def _merge_baselines(
    raw: list[list], known: _Marks | None = None
) -> tuple[list[list], list[tuple[int, str, bool]]]:
    """Segments on one baseline become one line. A raised footnote mark is left out of the line
    (and returned: its line's index, the mark, and whether it follows a value), so the text on
    its either side stays one line and one sentence. With `known`, only a mark that a footnote
    of the page opens with is left out; any other raised number or symbol stays in the line,
    joined with a space, because it may be part of a printed value ('$25' and a raised '00',
    '10' and a raised '3'). After a value even an opened mark stays when the page has a clearer
    place for that mark."""
    merged: list[list] = []
    marks: list[tuple[int, str, bool]] = []
    for r in raw:
        prev = merged[-1] if merged else None
        if prev is not None and _raised_mark(prev, r):
            mark = r[4].strip()
            each = set(_marks_in(mark))
            superscript = mark[0] in _SUPERSCRIPTS
            value = _value_before(prev[4])
            if known is None or (
                each <= known.opened and not (value and (superscript or each & known.clear))
            ):
                marks.append((len(merged) - 1, mark, value))
                continue
            prev[4] = f"{prev[4]}{'' if superscript else ' '}{mark}"
            prev[2] = max(prev[2], r[2])
            continue
        if prev is not None and _same_baseline(prev, r) and r[0] >= prev[2] - 1:
            raised = prev[6] or bool(
                _MARK.match(prev[4])
                and prev[5]
                and r[5]
                and prev[5] < NOTE_SIZE_RATIO * r[5]
                and prev[3] < r[3]
            )
            prev[4] = f"{prev[4]} {r[4]}"
            sizes = [z for z in (prev[5], *r[5:6]) if z]
            prev[5:] = [max(sizes) if sizes else None, raised]
            prev[2] = max(prev[2], r[2])
            prev[1] = min(prev[1], r[1])
            prev[3] = max(prev[3], r[3])
        else:
            merged.append([*r[:5], r[5] if len(r) > 5 else None, False])
    return merged, marks


def _build_page(
    number: int, height: float, raw: list[list], ocr: bool, width: float = 0.0
) -> PageText:
    merged, raised = _merge_baselines(raw)
    lines, parts = _lines_of(merged)
    marks: list[str] = []
    if raised or any(c in _SUPERSCRIPTS for _, _, _, _, text, *_ in merged for c in text):
        # A mark is left out only when a footnote block on this page opens with it, so the
        # block is looked for first, and then the page is read again.
        found = frozenset(m for _, mark, _ in raised for m in _marks_in(mark))
        opened = frozenset(_opening_marks(_page_notes(lines, height, found)))
        clear = {m for _, mark, value in raised if not value for m in _marks_in(mark)}
        clear |= {m for ln in lines for _, m, value in _superscripts_in(ln.text) if not value}
        merged, raised = _merge_baselines(raw, _Marks(opened, frozenset(clear)))
        lines, _ = _lines_of(merged)
        in_notes = {id(ln) for n in _page_notes(lines, height, found) for ln in n}
        for k, ln in enumerate(lines):
            marks += [mark for at, mark, _ in raised if at == k]
            if id(ln) not in in_notes:
                merged[k][4], left_out = _without_marks(ln.text, opened)
                marks += left_out
        lines, parts = _lines_of(merged)
    return PageText(number, "\n".join(parts), tuple(lines), height, ocr, tuple(marks), width)


def _page_notes(lines: list[Line], height: float, known: frozenset[str]) -> list[list[Line]]:
    """The page's footnotes, before headers and footers are known: lines in the margins, and page
    numbers near them, are passed over."""
    text = [
        ln
        for ln in lines
        if not _in_margin(ln, height)
        and not (_in_margin(ln, height, EDGE_FRAC) and _PAGE_NUMBER.match(ln.text))
    ]
    return _footnotes(text, known)[1]


def _superscripts_in(text: str) -> list[tuple[re.Match[str], str, bool]]:
    """Each superscript number inside a line that could be a footnote mark: the run it stands in,
    the mark in plain digits, and whether it follows a value. A run that opens the line is none."""
    return [
        (m, mark, _value_before(text[: m.start()]))
        for m in _SUPERSCRIPT_RUN.finditer(text)
        if text[: m.start()].strip()
        for mark in _marks_in(m.group())
    ]


def _without_marks(text: str, opened: frozenset[str]) -> tuple[str, list[str]]:
    """The line without the superscript marks that the page's footnotes open with."""
    left_out: list[str] = []
    for m in reversed(list(_SUPERSCRIPT_RUN.finditer(text))):
        before, after = text[: m.start()], text[m.end() :]
        if not before.strip() or not set(_marks_in(m.group())) <= opened:
            continue
        if _value_before(before):
            continue
        if before[-1] == " " and after[:1] in ("", " "):
            before = before[:-1]
        text = before + after
        left_out.insert(0, m.group())
    return text, left_out


def _lines_of(merged: list[list]) -> tuple[list[Line], list[str]]:
    lines: list[Line] = []
    parts: list[str] = []
    pos = 0
    for x0, y0, x1, y1, text, size, raised in merged:
        if parts:
            pos += 1  # the "\n" joining this line to the previous one
        lines.append(Line(text, x0, y0, x1, y1, pos, pos + len(text), size, raised))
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


def _in_margin(line: Line, height: float, share: float = MARGIN_FRAC) -> bool:
    return line.y1 <= height * share or line.y0 >= height * (1 - share)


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


def _is_page_number(text: str, page: int) -> bool:
    """'Page 2', '- 2 -' or '2/7' on page 2: a page number wherever near the edge it stands. A
    bare '2' may be text there."""
    return (
        bool(_PAGE_NUMBER.match(text))
        and not text.strip().isdigit()
        and int(re.findall(r"\d+", text)[0]) == page
    )


def _names_its_page(text: str, page: int, pages: int) -> bool:
    """'Affidavit of J. Doe, Page 2' on page 2, 'Page 2 of 7 (Doe)' of 7 pages."""
    m = re.search(r"\bpage\s+(\d+)(?:\s+of\s+(\d+))?\b", text, re.IGNORECASE)
    return m is not None and (int(m.group(1)) == page or m.group(2) == str(pages))


def _running(a: tuple[int, Line], b: tuple[int, Line]) -> bool:
    """Two pages' lines are one running header or footer: the same place and words, and each
    number either the same or counting the pages (a Bates stamp, a page number). The rows of a
    call log share their words and their place too, but not their numbers."""
    (p1, l1), (p2, l2) = a, b
    if _shape(l1.text) != _shape(l2.text) or abs(l1.y0 - l2.y0) > SAME_PLACE_PT:
        return False
    numbers = zip(re.findall(r"\d+", l1.text), re.findall(r"\d+", l2.text), strict=True)
    return all(x == y or int(y) - int(x) == p2 - p1 for x, y in numbers)


def _set_off(line: Line, rest: list[Line]) -> bool:
    """The line stands apart from the rest of the page's text: in smaller type, or with a gap to
    the nearest line."""
    if not rest:
        return False  # the only text on its page
    if _smaller([line], rest):
        return True
    gap = min(abs(line.y0 - ln.y0) for ln in rest)
    return gap > PARA_GAP_RATIO * _usual_pitch(sorted(rest, key=lambda ln: ln.y0))


def _running_lines(pages: tuple[PageText, ...], out: set[tuple[int, int]]) -> set[tuple[int, int]]:
    """Running lines the margin rule misses, working in from the page's edges: in the margin,
    two pages are enough; further in, most pages must carry the line. Each is set off from the
    text, so a sentence that two pages happen to open with stays."""
    found: set[tuple[int, int]] = set()
    most = max(2, math.ceil(REPEAT_FRAC * len(pages)))
    for top in (True, False):
        while True:
            edge: list[tuple[int, int, Line, bool]] = []
            for p in pages:
                left = [k for k in range(len(p.lines)) if (p.page, k) not in out | found]
                if not left:
                    continue
                k = (min if top else max)(left, key=lambda k: p.lines[k].y0)
                ln = p.lines[k]
                rest = [p.lines[j] for j in left if j != k]
                if (
                    (ln.y0 < p.height / 2) == top
                    and _in_margin(ln, p.height, EDGE_FRAC)
                    and _set_off(ln, rest)
                ):
                    edge.append((p.page, k, ln, _in_margin(ln, p.height)))
            more = set()
            for page, k, ln, margin in edge:
                same = sum(_running((page, ln), (n, other)) for n, _, other, _ in edge)
                if same >= (2 if margin else most):
                    more.add((page, k))
            if not more:
                break
            found |= more
    return found


def find_furniture(pages: tuple[PageText, ...]) -> set[tuple[int, int]]:
    """(page, line index) of headers, footers, page numbers, Bates stamps, pleading-paper line
    numbers and the rule above a footnote block."""
    seen: dict[str, set[int]] = {}
    for p in pages:
        for line in p.lines:
            if _in_margin(line, p.height):
                seen.setdefault(_shape(line.text), set()).add(p.page)
    need = max(2, math.ceil(REPEAT_FRAC * len(pages)))
    out: set[tuple[int, int]] = set()
    for p in pages:
        for k, line in enumerate(p.lines):
            if _in_margin(line, p.height, EDGE_FRAC) and _is_page_number(line.text, p.page):
                out.add((p.page, k))
            if not _in_margin(line, p.height):
                continue
            if (
                _PAGE_NUMBER.match(line.text)
                or len(seen[_shape(line.text)]) >= need
                or _names_its_page(line.text, p.page, len(pages))
            ):
                out.add((p.page, k))
        out.update((p.page, k) for k in _line_numbers(p))
    out |= _running_lines(pages, out)
    for p in pages:
        body = [k for k in range(len(p.lines)) if (p.page, k) not in out]
        above, notes = _footnotes([p.lines[k] for k in body], _known_marks(p))
        if notes:  # what stands between the text and the first note is its rule
            rules = body[len(above) : len(body) - sum(map(len, notes))]
            out.update((p.page, k) for k in rules)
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
    the sentence (a heading ends with no full stop). With no full stop it goes on with that
    sentence only after a full line that stops at a word like 'to' or 'the'. The full stop of an
    abbreviation does not end the line before when the line in capitals is one word that is
    neither a heading word nor a heading's number or letter, and either
    - the abbreviation is a title that only stands before a name ('from Mr.' / 'DIAZ.'; the
      word may have initials, 'J. DIAZ.'), or
    - the line before was `wrapped`: full, with no room for the word ('at 3:03 p.m.' /
      'EDT.')."""
    if not _is_heading(line) or _is_heading(prev):
        return False
    if not _SENTENCE_END.search(line):
        return bool(wrapped and _UNFINISHED.search(prev) and not _NUMBERED_HEADING.match(line))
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


def ends_in_abbreviation(text: str) -> bool:
    """The full stop at the end may be an abbreviation's: 'sent by Det.', 'at 9 p.m.'"""
    return bool(_TITLE_END.search(text) or _ABBREVIATION_END.search(text))


@dataclass
class _Para:
    page: int
    lines: list[Line]
    capitals: bool = False  # it opens with a line in capitals that is a sentence, not a heading

    @property
    def heading(self) -> bool:
        return _is_heading(self.lines[0].text) and not self.capitals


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
    # the line before, in capitals, finished a sentence past an abbreviation (_caps_run_on), so
    # what follows is a paragraph of its own
    ended = opens_run_on and bool(_SENTENCE_END.search(body[0].text))
    for line in body:
        cur = paras[-1] if paras else None
        new = cur is None
        if cur is not None:
            prev = cur.lines[-1]
            pitch = line.y0 - prev.y0
            m = _MARKER.match(line.text)
            expected = 1 if last_marker is None else last_marker + 1
            full = _wrapped(page, body, prev, line)
            runs_on = full and not _terminal(prev.text)
            if (
                cur.heading
                and len(cur.lines) == 1
                and runs_on
                and _opens_lower(line.text)
                and pitch <= PARA_GAP_RATIO * usual
            ):
                cur.capitals = True  # a full line in capitals that runs on in lower case
            if pitch < 0 or (
                pitch > PARA_GAP_RATIO * usual
                # a double-spaced sentence on a page whose usual pitch is single, or a gap left
                # for a note: the words run on over it
                and not (
                    runs_on
                    and pitch <= RUN_ON_GAP_RATIO * usual
                    and prev.size == line.size
                    and (_opens_lower(line.text) or _UNFINISHED.search(prev.text))
                    and not (m and int(m.group(1)) == expected)
                    and not cur.heading
                    and not _is_heading(line.text)
                )
            ):
                new = True  # blank space before the line, or a jump back up (new column)
            elif ended:
                new = True
            elif (
                m
                and int(m.group(1)) == expected
                and (
                    _terminal(prev.text)
                    or (
                        # before the first number, only under a line in type of another size (a
                        # header the furniture rules missed)
                        (last_marker is not None or prev.size != line.size)
                        and _room_left(prev, line, right)
                    )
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
            elif cur.heading != _is_heading(line.text) and not (
                cur.capitals or _caps_run_on(prev.text, line.text, full)
            ):
                new = True  # a heading starts or ends (a body line after a run-on capitals line
                # keeps its paragraph, as the paragraph's first line is body text)
            ended = not new and _is_heading(line.text) and not cur.heading and _terminal(prev.text)
        if new:
            paras.append(_Para(page.page, [line], capitals=cur is None and opens_run_on))
        else:
            paras[-1].lines.append(line)
        m = _MARKER.match(line.text)
        if m and new:
            n = int(m.group(1))
            if n == (1 if last_marker is None else last_marker + 1):
                last_marker = n
    return paras, last_marker


def _smaller(block: list[Line], above: list[Line], marks: bool = False) -> bool:
    """The block's text is set smaller than the body above it, by font size where the PDF gives
    one for every line (never for OCR). `marks`: marks on a line of their own count as well."""
    note = [ln.size for ln in block if marks or not _MARK.match(ln.text)]
    body = [ln.size for ln in above]
    if not note or not body or None in note or None in body:
        return False
    body_size = sorted(body)[len(body) // 2]  # type: ignore[type-var]
    return max(note) < NOTE_SIZE_RATIO * body_size  # type: ignore[operator]


def _opening_mark(text: str) -> str | None:
    """The mark a footnote's first line opens with, in plain digits; None if it opens with none."""
    m = _NOTE_START.match(text)
    return m.group(1).translate(_PLAIN_DIGITS) if m else None


def _opening_marks(notes: list[list[Line]]) -> list[str]:
    out = []
    for n in notes:
        like_item = _NOTE_START_LIKE_ITEM.match(n[0].text)
        mark = _opening_mark(n[0].text) or (like_item and like_item[like_item.lastindex or 0])
        if mark:
            out.append(mark)
    return out


def _known_marks(page: PageText) -> frozenset[str]:
    """The marks left out of the page's text."""
    return frozenset(m for mark in page.marks for m in _marks_in(mark))


def _called(above: list[Line], known: frozenset[str]) -> frozenset[str]:
    """The marks that stand in the text above a line, or were already left out of it."""
    out = set(known)
    for ln in above:
        out.update(m for _, m, _ in _superscripts_in(ln.text))
        out.update(_SYMBOL_MARK.findall(ln.text))
        out.update(_BRACKET_MARK.findall(ln.text))
    return frozenset(out)


def _is_list(notes: list[list[Line]]) -> bool:
    """Three or more lines numbered 1, 2, 3 ...: the rows of a table in small type."""
    marks = [_opening_mark(n[0].text) or "" for n in notes]
    return (
        len(notes) >= 3
        and all(len(n) == 1 for n in notes)
        and all(not n[0].raised and n[0].text.lstrip()[0] not in _SUPERSCRIPTS for n in notes)
        and marks == [str(i) for i in range(1, len(marks) + 1)]
    )


def _split_notes(block: list[Line], called: frozenset[str]) -> list[list[Line]]:
    """One line list per footnote. A wrapped line can open with a number too ('and lasted' / '3
    minutes'), so when the first note's mark stands in the text, every other must as well, and
    after a superscript the others are superscripts."""
    first = _opening_marks([block])
    strict = bool(first) and first[0] in called
    superscript = block[0].text.lstrip()[0] in _SUPERSCRIPTS
    notes: list[list[Line]] = [[block[0]]]
    for ln in block[1:]:
        mark = (_opening_marks([[ln]]) or [None])[0]
        opens = mark is not None and (
            mark in called if strict else _opening_mark(ln.text) is not None
        )
        if superscript and ln.text.lstrip()[0] not in _SUPERSCRIPTS:
            opens = False
        joined_mark = len(notes[-1]) == 1 and _MARK.match(notes[-1][0].text)
        if opens and not joined_mark:
            notes.append([ln])
        else:
            notes[-1].append(ln)
    return notes


def _footnotes(
    body: list[Line], known: frozenset[str] = frozenset()
) -> tuple[list[Line], list[list[Line]]]:
    """Split a trailing footnote block off the page's body lines. It opens with a footnote mark
    and is set below a gap and smaller than the body. When its mark stands in the text above (or
    in `known`, the marks already left out of it), one of the two is enough: small type right
    under a full page, or a gap before a raised mark in type of the body's size. Returns the
    body lines and one line list per note; a rule drawn between them is in neither."""
    usual = _usual_pitch(body)
    # rows of a small table right above the notes can open with the same numbers: of two blocks
    # with one mark, the lower is the footnotes', if it is set off as they are
    blocks: list[tuple[int, int, str, bool]] = []  # first line, end of text, mark, set off
    for k in range(1, len(body)):
        text = body[k].text
        like_item = _NOTE_START_LIKE_ITEM.match(text)
        if not like_item and not _NOTE_START.match(text):
            continue
        end = k
        while end and _RULE.match(body[end - 1].text):
            end -= 1
        above, block = body[:end], body[k:]
        if not above or any(b.y0 < a.y0 for a, b in zip(block, block[1:], strict=False)):
            continue  # the block must run down the page to its foot
        called = _called(above, known)
        mark = _opening_marks([block])[0]
        gap = block[0].y0 - above[-1].y0 > PARA_GAP_RATIO * usual
        small = _smaller(block, above)
        raised = block[0].raised or text.lstrip()[0] in _SUPERSCRIPTS
        if len(block) > 1 and _MARK.match(text):  # a raised mark read as a line of its own
            raised = raised or _smaller(block[:1], block[1:2], marks=True)
        if mark in called:
            if not (small or (gap and raised)):
                continue
        elif like_item or not (gap and small):
            continue
        if mark not in called and _is_list(_split_notes(block, called)):
            continue
        blocks.append((k, end, mark, gap or raised))
    for i, (k, end, mark, _) in enumerate(blocks):
        if not any(m == mark and set_off for _, _, m, set_off in blocks[i + 1 :]):
            return body[:end], _split_notes(body[k:], _called(body[:end], known))
    return body, []


def _note_run_on(body: list[Line]) -> tuple[list[Line], list[Line]]:
    """The end of the page before's last footnote, printed at this page's foot with no mark of
    its own: lines at the end of the body, below a gap and set smaller. Returns the body and
    those lines."""
    usual = _usual_pitch(body)
    for k in range(len(body) - 1, 0, -1):
        if not _smaller(body[k:], body[:k]):
            break
        end = k
        while end and _RULE.match(body[end - 1].text):
            end -= 1
        if end and body[k].y0 - body[end - 1].y0 > PARA_GAP_RATIO * usual:
            return body[:k], body[k:]
    return body, []


# a lettered or roman sub-item: "a. ", "ii) ", or a list drawn with the letter o for a bullet
_ITEM = re.compile(r"^\s*(?:[a-z]{1,4}[.)](?:\s|$)|o\s)")
_BRACKET_ITEM = re.compile(r"^\s*(?:\((?:\d{1,2}|[A-Za-z]{1,4})\)|[•▪◦*–-])\s")  # '(a) ', '• '
_CLOSERS = "\"'”’)]"


def _quote_ran_on(prev: str, first: str) -> bool:
    """A closing quote or bracket only seemed to end the sentence: the next page opens in lower
    case ('asked "This Is DFIR," / and then ...'). Not after a full stop or a colon, and not
    when the page opens with a lettered item ('a. On March 3 ...')."""
    return (
        prev.rstrip()[-1:] in _CLOSERS and first.lstrip()[:1].islower() and not _ITEM.match(first)
    )


def _opens_lower(text: str) -> bool:
    """The text opens in lower case, as no paragraph does: not a lettered item, and not a name
    printed that way ('iPhone', 'lena.ost', 'dave_92')."""
    word = (text.split() or [""])[0].rstrip(".,;:!?)\"'”’")
    return (
        word[:1].islower()
        and word.replace("-", "").isalpha()
        and word.islower()
        and (not _ITEM.match(text))
    )


def _left_open(prev: str, first: str, numbered: bool, full: bool) -> bool:
    """The page before stopped inside a sentence that `first`, the next page's first line, goes
    on with: no full stop, or an ending that only looks like one. A title stands before a name
    ('sent by Mr.' / 'Diaz'). An abbreviation, a semicolon, a colon, a closing quote or bracket
    ends no sentence that goes on in lower case ('at 3:03 p.m.' / 'on March 3'), and neither
    does a colon before a quote ('DIAZ wrote:' / '"need u ..."'). In a numbered paragraph a
    closing quote or bracket with no full stop by it ends nothing at all ('called (919)' /
    '205-9852 ...'), nor does an abbreviation when the page's last line was `full` ('reviewed
    by Det.' / 'Ruiz ...')."""
    if not _terminal(prev) or _TITLE_END.search(prev) or _quote_ran_on(prev, first):
        return True
    last = prev.rstrip()[-1:]
    if last == ":" and first.lstrip()[:1] in '"“':
        return True
    if numbered and last in _CLOSERS and not _SENTENCE_END.search(prev):
        return not _ITEM.match(first) and not _BRACKET_ITEM.match(first)
    if _ABBREVIATION_END.search(prev):
        return _opens_lower(first) or (numbered and full and not _LETTERED_END.search(prev))
    return _opens_lower(first) and last in ":;"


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
    notes: list[list[tuple[PageText, list[Line]]]] = []  # each footnote's part on each page
    for p in pages:
        body = [ln for k, ln in enumerate(p.lines) if (p.page, k) not in furniture]
        body, page_notes = _footnotes(body, _known_marks(p))
        if notes:
            last_page, last_lines = notes[-1][-1]
            if last_page.page == p.page - 1 and not _terminal(last_lines[-1].text):
                body, run_on = _note_run_on(body)
                if run_on:
                    notes[-1].append((p, run_on))
        notes += [[(p, n)] for n in page_notes]
        numbered = sorted((p.lines[k] for k in _line_numbers(p)), key=lambda ln: ln.y0)
        grid = _usual_pitch(numbered) if numbered else None
        m = _MARKER.match(body[0].text) if body else None
        full = bool(body) and before is not None and _wrapped(*before, before[1][-1], body[0])
        opens_run_on = (
            bool(body)
            and prev_text is not None
            and before is not None
            and not (m and int(m.group(1)) == (1 if last_marker is None else last_marker + 1))
            and _caps_run_on(prev_text, body[0].text, full)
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
                    or (
                        _left_open(prev_text, first, label is not None, full)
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
    for parts in notes:
        para_no += 1
        for p, lines in parts:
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
        "SELECT para_no, label, text, page FROM govdoc_paragraphs WHERE govdoc_id = ?"
        " ORDER BY para_no DESC, page, char_start, id",
        (govdoc_id,),
    ).fetchall()
    if not rows:
        return 1
    start = rows[0][0] + 1
    seen: set[int] = set()
    for i, (para_no, label, text, page) in enumerate(rows):
        if para_no in seen:
            continue  # a later part of a paragraph already judged
        seen.add(para_no)
        # '2. Times' opens a list item too: a footnote when the body before it reaches further
        back = any(r[0] < para_no and r[3] > page for r in rows[i + 1 :])
        note = _NOTE_START.match(text) or (back and _NOTE_START_LIKE_ITEM.match(text))
        if label is not None or not note:
            break
        start = para_no
    return start


@dataclass(frozen=True)
class _BodyPara:
    """A stored paragraph as the warnings read it: how it opens and how it ends."""

    para_no: int
    label: str | None
    first_page: int
    last_page: int
    first: str  # the text of its first and its last page part
    last: str


def _body_paragraphs(conn: sqlite3.Connection, govdoc_id: str) -> list[_BodyPara]:
    """The document's paragraphs in order, its footnotes left out."""
    rows = conn.execute(
        "SELECT para_no, label, page, text FROM govdoc_paragraphs"
        " WHERE govdoc_id = ? AND para_no < ? ORDER BY para_no, page, char_start, id",
        (govdoc_id, _footnotes_from(conn, govdoc_id)),
    ).fetchall()
    out = []
    for para_no, group in groupby(rows, key=lambda r: r[0]):
        parts = list(group)
        out.append(
            _BodyPara(para_no, parts[0][1], parts[0][2], parts[-1][2], parts[0][3], parts[-1][3])
        )
    return out


@dataclass(frozen=True)
class CutEnds:
    """Where a paragraph as read holds only part of a sentence."""

    opens: bool = False  # its first sentence began in words that are not in it
    ends: bool = False  # its last sentence goes on in words that are not in it


def _is_open_list(text: str) -> bool:
    """The paragraph ends with a list or a table whose lines have no full stops: an item, or
    lines under words that end in a colon."""
    lines = text.rstrip().split("\n")
    if _ITEM.match(lines[-1]) or _BRACKET_ITEM.match(lines[-1]):
        return True
    for ln in reversed(lines[:-1]):
        if ln.rstrip().endswith(":"):
            return True
        if _SENTENCE_END.search(ln):
            return False
    return False


def _unfinished(text: str) -> bool:
    """The paragraph stops inside a sentence: it is no heading, has no full stop, and is not a
    list, unless it stops at a word like 'of' or at a title ('by Mr.')."""
    if _is_heading(text.rstrip().rsplit("\n", 1)[-1]):
        return False  # also 'JOHN DOE,' in a caption
    if _UNFINISHED.search(text) or _TITLE_END.search(text):
        return True
    return not (_terminal(text) or _is_open_list(text))


def _cut_between(a: _BodyPara, b: _BodyPara) -> CutEnds:
    """Whether a sentence is cut between two paragraphs, one after the other: `ends` is a's last
    sentence and `opens` is b's first."""
    first = b.first.split("\n", 1)[0]
    if first.lstrip().startswith("/s/"):
        return CutEnds()  # a signature
    unfinished = _unfinished(a.last)
    if _opens_lower(first):
        if a.last.rstrip()[-1:] in ("", ":", ";") and a.last_page == b.first_page:
            return CutEnds()  # a list under its opening words, or its next item
        abbreviated = bool(_ABBREVIATION_END.search(a.last))
        return CutEnds(True, unfinished or abbreviated or a.last.rstrip()[-1:] in _CLOSERS)
    if _ITEM.match(first) or _BRACKET_ITEM.match(first):
        return CutEnds()  # '...; and' / 'b. two texts'
    page_turns = a.last_page < b.first_page and a.label is not None
    sure = unfinished and (a.label is not None or bool(_UNFINISHED.search(a.last)))
    if not (sure or (page_turns and b.label is None and _ABBREVIATION_END.search(a.last))):
        return CutEnds()
    # a numbered paragraph and a heading open in words of their own
    apart = b.label is not None or _is_heading(first)
    return CutEnds(opens=not apart, ends=sure or not apart)


def cut_ends(conn: sqlite3.Connection, govdoc_id: str) -> dict[int, CutEnds]:
    """The paragraphs (by para_no) of a document that open or end in the middle of a sentence:
    the reader split it there, or words are missing. Judged from the stored text: a paragraph
    never opens in lower case, and a numbered paragraph never stops without a full stop. A
    sentence that one of the two halves completes by chance is not seen."""
    paras = _body_paragraphs(conn, govdoc_id)
    opens: set[int] = set()
    ends: set[int] = set()
    for a, b in zip(paras, paras[1:], strict=False):
        cut = _cut_between(a, b)
        if cut.ends:
            ends.add(a.para_no)
        if cut.opens:
            opens.add(b.para_no)
    if paras and paras[-1].label is not None and _unfinished(paras[-1].last):
        ends.add(paras[-1].para_no)
    return {n: CutEnds(n in opens, n in ends) for n in sorted(opens | ends)}


def page_break_note(conn: sqlite3.Connection, paragraph_id: str) -> str | None:
    """A warning for a paragraph whose reading is a layout guess: parts joined across a page
    break by anything but a sentence running on in lower case; a paragraph that opens or ends
    mid-sentence (cut short, perhaps, by a page break or a misread line); or one with no number
    at the top of a page, after a numbered paragraph that ended a sentence at the foot of the
    page before, which may be the rest of it. None when none of these."""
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
    body = _body_paragraphs(conn, row[0])
    at = next((i for i, p in enumerate(body) if p.para_no == row[1]), None)
    cut = cut_ends(conn, row[0]).get(row[1], CutEnds())
    if cut.opens:
        notes.append(
            f"opens mid-sentence on page {parts[0][0]}, so words before it may be missing;"
            " check the printed page"
        )
    elif at:
        before, here = body[at - 1], body[at]
        if (
            before.label is not None
            and here.label is None
            and before.last_page < here.first_page
            and not _is_heading(here.first.split("\n", 1)[0])
        ):
            notes.append(
                f"has no number of its own at the top of page {here.first_page} and may be the"
                f" rest of paragraph {before.label}; check the printed pages"
            )
    for (p1, t1), (p2, t2) in zip(parts, parts[1:], strict=False):
        if not _joined_for_sure(t1, t2):
            notes.append(
                f"read as running on from page {p1} to page {p2}; check on the printed pages"
                " that it does"
            )
    text = parts[-1][1].rstrip()
    later = at is not None and at < len(body) - 1  # more of the body follows, not footnotes
    if cut.ends or (later and not _terminal(text) and not _is_heading(text)):
        notes.append(
            f"ends mid-sentence on page {parts[-1][0]} and may be incomplete;"
            " check the printed page"
        )
    return "; ".join(notes) or None
