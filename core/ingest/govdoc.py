"""Government document ingest: PDF -> paragraphs with page, paragraph number and char span.

Implements GovDocIngester from core/contracts.py.

The definitions below are what an expert would need to reproduce a citation by hand.

- Page text. The text segments of one page in PDFium content order (one per line in ordinary
  documents), joined with "\\n". A header or a margin number that the file prints among the lines of
  the text comes after the text. Type is measured as printed, with the scale the file draws it at,
  and lines by the height they stand on (a scan's by their boxes). Fragments that sit on the same
  baseline (OCR often splits a paragraph number from its text) are joined into one line with a
  single space, or with none where the page prints them as one word. A letter that PDFium reports
  for two neighbouring segments is read once, and its mark for a hyphen at a line's end is read as
  "-". OCR pages use the same rule on the OCR text layer.
- Span. char_start and char_end are offsets into that page text, and
  paragraph.text == page_text[char_start:char_end] exactly. Nothing is cleaned or rewritten.
- Paragraph number. para_no is the paragraph's position in the document, counting from 1.
  The number printed in the document goes in label ("7"), and stays inside the text too.
  A paragraph that runs across a page break is stored once per page under the same para_no
  and label.
- Where a paragraph starts, in the order asked: more space above the line than between the lines
  before it; the next printed number ("7.", "7)", "¶ 7"), or one up to MAX_SKIPPED ahead or the
  last one again, in the column where the document's numbers stand (a list inside a paragraph
  counts in a column of its own; a number that two paragraphs carry is noted); a first-line
  indent, or the text's edge after an indented block; a heading in capitals, in bold or in the
  middle of the page; and, only in a document that has no space between its paragraphs, a
  finished sentence whose line stops well short.
- Page breaks. The paragraph goes on when its sentence was left open. In a document whose
  paragraphs open with an indent it also goes on after a full line that ends a sentence, when the
  next page starts at the text's edge. Elsewhere such a break is not joined. It is noted after a
  numbered paragraph (page_break_note); between two paragraphs with no numbers it is not, as most
  such breaks are real ones. A half sentence the reader sees is named by cut_ends.
- Page furniture. Lines in the top or bottom margin that are page numbers, or that repeat on
  most pages once digits are ignored (running headers, Bates stamps), are left out of
  paragraphs. So is a line at the edge of the page's text, printed at one height on two or more
  pages, whose words stay the same and whose numbers stay the same or count the pages (a footer
  set higher than the margin, a header on every other page), and the rule drawn in underscores
  above a footnote block. So are a Bates stamp and a line that names its page, in the margin where
  no other page has text, a bare page number in one place that counts the pages, and a small line
  there above a gap on a page that goes on with a sentence. A line is left out only when it runs
  on other pages or stands apart from the text; when unsure it stays.
  A page number may be Roman, in brackets or 'Pg. 2', when it is the page's own or counts the
  pages. A footnote or a numbered paragraph is never a header, though pages repeat its words. Up
  to MAX_STRAYS lines above or below the text that the file prints out of their place (a stamp),
  and that are no header, are a paragraph of their own after the page's first.
  They are listed in GovDocIngestResult.furniture so nothing is dropped
  silently; the case import counts them on screen and lists them in its audit-log entry.
- Footnote marks. A number or symbol set smaller and raised right after text, or a superscript
  digit character (²) after a word or its punctuation, is left out of the line only when a
  footnote block on the same page opens with that mark, in either form; otherwise it stays in the
  line (a raised number joined with a space), since it may be part of a value. A superscript
  character after a digit, a unit or a single letter (10³, m², x²) always stays, and
  so does a raised number there when the page has another place for that footnote's mark. A raised
  number whose footnote is printed on the page before or after is left out when it is the next one
  due in the document's count of marks (_far_marks). Left-out marks are listed with the furniture
  (and in GovDocIngestResult.marks). A number that stays, raised or after a value, is listed in
  the import's audit-log entry, and page_break_note says that it stands in a sentence; only the 2
  or 3 of a measure ('76 m²') is not, unless a footnote of the page has no other mark.
- Footnotes. Lines at the foot of the page that open with a mark, set off from the text. A number
  alone is no sign of one, as a table's row or a message opens with one too: its mark stands in the
  text, a line is drawn above it, it is raised, or the document's footnotes count on to it
  (_counted). With none of these the lines stay where they are printed. Lines
  numbered as paragraphs are ('2. ', '2) ', '[2] ', '(2) ') are footnotes only in type smaller
  than the document's text; in any other case they stay in the text, where they can be seen.
- OCR. A page is OCR'd only when its text layer is nearly empty and an image covers most of
  it (a scan, possibly with a Bates stamp on top). OCR text is not verbatim source text; its
  paragraphs carry ocr=True, and the pages are listed in GovDocIngestResult.ocr_pages and in
  the source's tool_version. Three passes of text recognition are put together, and the lines
  drawn on the page tell its columns and cells (scan_page). A page with words that were hard to
  read is read again without the gray of a stamp; what is still hard to read is named.
- Order. The words of a page are read as its reader takes them, where the file holds them in
  another order: what was filled into a form late, in its blank; a cell's lines together, row by
  row; two columns one after the other; the parties of a caption, then its title (_into_blanks,
  _by_cells, _in_reading_order, _caption_halves). A page in order stays as the file holds it.
- Turned pages. A page that is stored turned, or whose lines run up or down the paper, is read as
  its reader turns it (pdf_page.Turn). Words at an angle to the page's lines are not read.
- Words typed into the PDF's form fields, or laid over the page as text boxes, are put on the line
  where the page shows them, and GovDocIngestResult.typed lists each with its page.
- Line numbers. A column of numbers that counts the lines of the page (pleading paper) is left
  out of the text and listed with the furniture and in GovDocIngestResult.line_numbers.
- What is not read. A scan on a computer without Tesseract, a page with no words found, words inside
  a picture, words at an angle, a stamp, a signature field, which check boxes are checked and a
  field the page does not show are each named by page in GovDocIngestResult.not_read, in the
  import's audit-log entry, on the screens and in the report. Ingest fails only when no page has a
  word to read.

The input is opened read-only, hashed with SHA-256 and parsed from the bytes in memory.
No network access: OCR runs the local Tesseract binary with local language data.
Libraries are permissively licensed (pypdfium2: Apache-2.0/BSD-3; Pillow: MIT-CMU).
"""

from __future__ import annotations

import ctypes
import hashlib
import io
import math
import os
import re
import shutil
import sqlite3
import subprocess
from bisect import bisect_left
from collections import Counter
from collections.abc import Callable, Iterable, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from itertools import chain, groupby
from pathlib import Path
from statistics import median
from typing import Any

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
from core.ingest import pdf_page, rows_digest, scan_page
from core.ingest.pdf_page import NotRead, Turn
from core.ingest.source_file import require_sha256

PARSER_VERSION = "govdoc-pdf/7"
# the import's audit-log entry lists these under these names
RAISED = "raised_numbers"
ASIDE = "beside_the_text"  # lines set apart from a page's text, such as a stamp (_in_flow)

OCR_MAX_TEXT_CHARS = 50  # a page with fewer text-layer characters than this may be a scan
OCR_MIN_IMAGE_COVER = 0.5  # ...if images cover at least this share of the page
OCR_FORM_COVER = 0.9  # ...or this share, where its text holds no sentence, only a form's entries
OCR_DPI = 300
OCR_MAX_SIDE = 10_000  # dots on the longer side of a page; a larger sheet is read at fewer DPI
MARGIN_FRAC = 0.08  # top and bottom band where headers, footers and Bates stamps live
SIDE_FRAC = 0.1  # the same at the left and right, where some courts stamp a line sideways
EDGE_FRAC = 0.125  # the wider band where a line must also keep its place and words to be one
SAME_PLACE_PT = 3.0  # a running line's height on the page varies by at most this much
HEADER_GAP_RATIO = 1.8  # a header stands this many times its type size above the text
LONE_GAP_RATIO = 2.6  # the same on a page with one other line, whose line pitch is not known
REPEAT_FRAC = 0.6  # a margin line on at least this share of pages is furniture
PARA_GAP_RATIO = 1.35  # line pitch above this multiple of the page's usual pitch
FULL_LINE_FRAC = 0.9  # a line this share of the text width shows where the page's lines end
RUN_ON_GAP_RATIO = 2.6  # a full line left mid-sentence runs on over a gap up to this many pitches
INDENT_PT = 12.0  # a first-line indent at least this deep starts a paragraph
CAPITAL = 0.7  # a capital's height, as a share of the type size
MARK_RAISE = 0.2  # a footnote mark's foot sits at least this share of the line's height higher
MARK_RAISE_UNSIZED = 0.4  # the same when font sizes are unknown: clear of the descenders
TEXT_SIZE_SHARE = 0.2  # the document's text holds at least this share of its letters
NOTE_SIZE_RATIO = 0.93  # footnote text is set in a smaller font than the body above it
GRID_PT = 4.0  # the numbers of one form of paper stand at one height on each page, this close
LINE_NUMBER_RUN = 10  # pleading paper: a left-edge column numbered 1, 2, 3 ... at least this far

# a printed paragraph number: '12. ', '12) ', '¶ 12. ', '¶ 12 '
_MARKER = re.compile(r"^\s*(?:(\d{1,3})[.)]|¶\s*(\d{1,3})[.)]?)\s")
_PAGE_NUMBER = re.compile(
    r"^\s*(page\s+\d{1,6}(\s+of\s+\d{1,6})?|-?\s*\d{1,4}\s*-?|\d{1,6}\s*/\s*\d{1,6})\s*$",
    re.IGNORECASE,
)
_SUPERSCRIPTS = "⁰¹²³⁴⁵⁶⁷⁸⁹"  # all of them, though Unicode keeps ¹ ² ³ apart from the rest
_PLAIN_DIGITS = str.maketrans(_SUPERSCRIPTS, "0123456789")
# a footnote's mark left at the end of a line ('²', '[2]', '‡') does not hide the full stop before
# it; '§' is none, as in '18 U.S.C. §'
_MARKS_AFTER = rf"(?:[{_SUPERSCRIPTS}]|\[\d{{1,3}}\]|\s?[*†‡]{{1,3}})*"
_TERMINAL = re.compile(rf"[.!?:;\"'”’)\]]{_MARKS_AFTER}\s*$")
_SENTENCE_END = re.compile(rf"[.!?][\"'”’)\]]*{_MARKS_AFTER}\s*$")
# Abbreviations at the end of a line. After a title that only stands before a name (and vs.) the
# sentence goes on with a name. After the others it may have ended, so the layout decides too:
# ranks and professions ('the rank of Det.'), Dr. (also Drive), Jr., No., company forms, dotted
# letters (U.S., a single initial), a.m. and p.m. Cased as printed, so "said no." still ends a
# sentence.
_TITLES = ("Mr", "Mrs", "Ms", "Mx", "vs")
_RANKS = (
    *("Agt", "Capt", "Cmdr", "Col", "Cpl", "Det", "Gen", "Hon", "Insp", "Lt", "Maj", "Ofc"),
    *("Prof", "Rev", "Sgt", "Supt"),
)
_SHORT_FORMS = (*_RANKS, "Dr", "Jr", "Sr", "No", "Nos", "Co", "Corp", "Inc", "Ltd")
_TITLE_END = re.compile(rf"(?<![\w'’])(?:{'|'.join(_TITLES)})\.\s*$")
_RANK_END = re.compile(rf"(?<![\w'’])(?:{'|'.join(_RANKS)})\.\s*$")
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
_ANY_NUMBER = frozenset(str(n) for n in range(1, 1000))
_MARK = re.compile(rf"^\s*({_ONE_MARK}(?:,\s?{_ONE_MARK})*)\s*$")  # a mark, or '2,3', on its own
# How a footnote opens: '2 Times', '²Times', '*Times'; a plain number needs the space.
_NOTE_START = re.compile(
    rf"^\s*([{_SUPERSCRIPTS}]{{1,3}}|[*†‡§]{{1,3}}|\d{{1,3}}(?=\s|$|[A-Z][a-z ]))"
)
# '2. Times', '2) Times', '[2] Times', '(2) Times': also how a paragraph or a list item opens, so
# read as a footnote only in small type under text that holds the mark
_NOTE_START_LIKE_ITEM = re.compile(r"^\s*(?:(\d{1,3})[.)]|\[(\d{1,3})\]|\((\d{1,3})\))\s")
_SUPERSCRIPT_RUN = re.compile(
    rf"(?<![{_SUPERSCRIPTS}⁺⁻])[{_SUPERSCRIPTS}]{{1,3}}(?:,\s?[{_SUPERSCRIPTS}]{{1,3}})*"
    rf"(?![\w{_SUPERSCRIPTS}⁺⁻])"
)
_SYMBOL_MARK = re.compile(r"(?<=[\w.,;:!?)\"'”’])[*†‡§]{1,3}(?!\w)")
_BRACKET_MARK = re.compile(r"\[(\d{1,3})\]")
_UNITS = frozenset("mm cm dm km in ft yd mi sq".split())  # 'm' and 'x' are single letters
# Two halves of one number: 'Report No.' / '593-4459', 'called (754)' / '555-3125', '§' / '1956'
_NUMBER_OPENS = re.compile(r"(?:(?<![\w'’])(?:No|Nos)\.|§|(?P<area>\(\d{3}\)))\s*$")
_NUMBER_ENDS = re.compile(r"^\s*(?P<phone>\d{3}[-.\s]\d{4}\b)|^\s*(?=\S*\d)[\w:-]+(?![\w.)])")
_RULE = re.compile(r"^\s*[_\u2014\u2015\u2500-]{5,}\s*$")  # the line over a footnote block
_COUNT = r"(?:\d{1,6}|[ivxl]{1,7})"
# A page number in another form: 'ii', '- ii -', '[2]', '2 of 7', 'Pg. 2', 'Affidavit Page ii'
_PAGE_COUNT = re.compile(
    rf"^\s*[-\u2013\u2014\[(]?\s*(?P<words>(?:.{{0,80}}\b)?(?:page|pg\.?|p\.)\s*)?(?P<n>{_COUNT})"
    rf"(?:\s*(?P<of>of|/)\s*(?P<all>{_COUNT}))?\s*(?:\|\s*page|[-\u2013\u2014\])])?\s*$",
    re.IGNORECASE,
)
_ROMAN = re.compile(r"(xl|x{0,3}|l)(ix|iv|v?i{0,3})", re.IGNORECASE)
_ROMAN_AT_END = re.compile(r"^\s*[ivxl]{1,7}(?=\s)|(?<=\s)[ivxl]{1,7}(?=\s*$)")
_ROMAN_UNITS = ("", "i", "ii", "iii", "iv", "v", "vi", "vii", "viii", "ix")
_SURE_NUMBER = re.compile(r"\s*(?:-.*-|page.* of )", re.IGNORECASE)  # '- 2 -', 'Page 2 of 7'
_PAGE_NAMED = re.compile(  # but not 'on page 2'
    r"(?<!\b(?:on|at|in|of|to) )(?<!\b(?:see|the|and) )(?<!\b(?:from|this) )"
    r"\bpage\s+(\d{1,6})(?:\s+of\s+(\d{1,6}))?\b",
    re.IGNORECASE,
)
_BATES = re.compile(r"^\s*[A-Z][A-Z&.]*(?:[ _-][A-Z]+)*[ _-]*\d{5,10}\s*$")  # 'HCSO_0004312'
_BARE_NUMBER = re.compile(r"^\s*(\d{1,2})\s*$")
# '12.', '(a)', 'IV.' or a bullet: what stands before the blank at the start of an item
_LABEL_ALONE = re.compile(
    r"^\s*(?:(?:¶\s*)?\(?(?:\d{1,3}|[A-Za-z]|[ivxlcIVXLC]+)[.)]?|[•▪◦*–-])\s*$"
)
_BOLD_NAME = re.compile(r"bold|black|heavy", re.IGNORECASE)
TOUCH = 0.05  # letters of one word stand closer than this share of their height
STAMP_GRAY = 120  # of 255: the ink of the text is darker, that of a stamp mostly lighter
CELL_BLANK = 1.5  # a blank this many type sizes wide between two words parts two columns
ASIDE_FRAC = 0.25  # a line that starts this far into the text's width stands aside from it
MAX_STRAYS = 3  # at most this many lines of a page are printed outside its text
RULE_PT = (60.0, 220.0)  # how long the line drawn over footnotes is
UNDERLINE = 0.26  # a line drawn within this share of the type size below words underlines them
OWN_NOTE_PITCH = 1.35  # the lines of a footnote stand at most this many type sizes apart
FOOT_FRAC = 0.75  # the end of a footnote stands below this share of the page's height
_WEB_ADDRESS_END = re.compile(r"(?:https?://|www\.)\S+\s*$")


class GovDocIngestError(Exception):
    pass


class OcrUnavailableError(GovDocIngestError):
    """A page needs OCR and Tesseract (or its language data) is not available locally."""


class OcrFailedError(GovDocIngestError):
    """Tesseract is there and could not read this page."""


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
    bold: bool = False  # all of it is in bold type (not known from OCR)
    cells: bool = False  # wide blanks part it into columns, as in a row of a table
    base: float | None = None  # the height its letters stand on; None from OCR

    @property
    def height(self) -> float:
        return max(self.y1 - self.y0, 1.0)


@dataclass(frozen=True)
class RaisedNumber:
    """A number set smaller and raised after text, not left out as a footnote's mark though it
    may be one (the 2 of '76 m2' is a power and not listed, unless a footnote of the page opens
    with 2 and has no other mark)."""

    text: str  # as printed: '12', or '2,3'
    line: int  # index in the page's lines
    segment: int  # which of the page's pieces of text it is
    after: int  # how many of the page's left-out marks stand before it
    value: bool  # it stands after a digit, a unit or a single letter
    in_body: bool  # it stands in no footnote, header or footer


@dataclass(frozen=True)
class PageText:
    page: int  # 1-based
    text: str
    lines: tuple[Line, ...]
    height: float
    ocr: bool
    marks: tuple[str, ...] = ()  # footnote marks left out of the body text, in reading order
    width: float = 0.0  # page width in points; 0 when not known
    rules: tuple[float, ...] = ()  # heights of short rules at the left, as over footnotes
    raised: tuple[RaisedNumber, ...] = ()  # raised numbers that stay in the text
    far_marks: frozenset[str] = frozenset()  # the marks whose footnote stands on another page
    text_size: float | None = None  # the type size of the document's text, where known
    counted: frozenset[str] = frozenset()  # the marks the document's count vouches for (_counted)
    # the height and the words of each number of the page's lines (_line_numbers_apart)
    numbered: frozenset[tuple[float, str]] = frozenset()


@dataclass(frozen=True)
class GovDocIngestResult:
    source: Source
    govdoc: GovDoc
    paragraphs: list[GovDocParagraph]
    pages: tuple[PageText, ...]
    ocr_pages: tuple[int, ...]
    furniture: tuple[tuple[int, str], ...]  # (page, text) left out: header/footer, then marks
    marks: tuple[tuple[int, str], ...] = ()  # (page, mark): the footnote marks among them
    # (page, number): the line numbers of pleading paper among them
    line_numbers: tuple[tuple[int, str], ...] = ()
    raised: tuple[tuple[int, int, str], ...] = ()  # (page, para_no, number) that stay in the text
    aside: tuple[int, ...] = ()  # the para_nos of lines set apart from a page's text (_in_flow)
    not_read: tuple[NotRead, ...] = ()  # what the pages show that is in no paragraph
    # (page, para_no, words) typed into a form field or over the page
    typed: tuple[tuple[int, int, str], ...] = ()


# ---------------------------------------------------------------- reading


def read_input(path: Path) -> tuple[bytes, str]:
    """Read the file once, read-only, and return its bytes and SHA-256 (of the plain bytes,
    when it is a copy in an encrypted case)."""
    with open_input(path) as f:
        data = f.read()
    return data, hashlib.sha256(data).hexdigest()


def _is_bold(tp: pdfium.PdfTextPage, idx: int) -> bool:
    name = ctypes.create_string_buffer(256)
    flags = ctypes.c_int()
    pdfium_c.FPDFText_GetFontInfo(tp.raw, idx, name, 256, ctypes.byref(flags))
    return bool(_BOLD_NAME.search(name.value.decode("latin-1")))


def _size_of(tp: pdfium.PdfTextPage, i: int) -> float:
    """The type size of one character as printed: many printers set type of size 1 or 50 and
    scale the page."""
    size, m = pdfium_c.FPDFText_GetFontSize(tp.raw, i), pdfium_c.FS_MATRIX()
    if pdfium_c.FPDFText_GetMatrix(tp.raw, i, m):
        size *= math.hypot(m.c, m.d) or 1.0
    return round(size, 2)


def _font(
    tp: pdfium.PdfTextPage,
    left: float,
    bottom: float,
    right: float,
    top: float,
    turn: Turn,
    own: range | None,
) -> tuple[float | None, bool, float | None, float | None]:
    """The font size of a text segment, from a character inside it (None if none is found),
    whether that character is bold, the height it stands on, from the page's foot, and how far it
    is turned. The size and the height are None when no size is known. `own`: the segment's own
    characters, where known; the letters of a 'DRAFT' printed across the page stand over it too."""
    if turn.ccw % 180:  # the lines run up or down the stored page
        low, high, mid = bottom, top, (left + right) / 2
    else:
        low, high, mid = left, right, (bottom + top) / 2
    if turn.ccw in (180, 270):  # from the end where the lines start
        low, high = high, low
    in_ = math.copysign(0.5, high - low)
    # a point can fall in a space, so the whole segment is tried before giving up: one line of
    # unknown size would hide the page's footnote block
    along = (low + (high - low) * i / 24 for i in range(1, 24))
    points = (low + in_, (low + high) / 2, high - in_, *along)
    at = ((mid, p) if turn.ccw % 180 else (p, mid) for p in points)
    here = (tp.get_index(x, y, 1.0, 1.0) for x, y in at)
    _, foot, _, head = turn.box(left, bottom, right, top)
    for idx in here if own is None else chain((i for i in here if i in own), own):
        if idx is None or idx < 0 or pdfium_c.FPDFText_IsGenerated(tp.raw, idx) == 1:
            continue  # a space PDFium put in itself has a size of its own (1.0)
        size = _size_of(tp, idx)
        if size <= 0:
            continue
        x0, y0 = ctypes.c_double(), ctypes.c_double()
        known = pdfium_c.FPDFText_GetCharOrigin(tp.raw, idx, x0, y0)
        base = turn.point(x0.value, y0.value)[1] if known else None
        if base is not None and not foot - size <= base <= head + size:
            base = None
        return size, _is_bold(tp, idx), base, pdf_page.letter_angle(tp, idx)
    return None, False, None, None


def _one_line(text: str) -> str:
    return text.replace("\r\n", " ").replace("\r", " ").replace("\n", " ")


def _packed(text: str) -> str:
    return "".join(text.split())


def _own_runs(tp: pdfium.PdfTextPage) -> list[tuple[int, int, str]]:
    """The first and last character, and the text, of each piece of text the page draws, in the
    order PDFium's rectangles follow."""
    runs: list[list[int]] = []
    last = None
    for i in range(tp.count_chars()):
        if pdfium_c.FPDFText_IsGenerated(tp.raw, i) == 1:
            continue
        handle = pdfium_c.FPDFText_GetTextObject(tp.raw, i)
        drawn = ctypes.cast(handle, ctypes.c_void_p).value
        if runs and drawn == last:
            runs[-1][1] = i
        else:
            runs.append([i, i])
        last = drawn
    return [(i, k, tp.get_text_range(i, k - i + 1)) for i, k in runs]


def _touch(tp: pdfium.PdfTextPage, i: int, k: int, turn: Turn) -> bool:
    """Character k is set right after character i, as inside a word."""
    if i < 0:
        return False
    a, b = (turn.box(*tp.get_charbox(n, loose=True)) for n in (i, k))
    return b[0] - a[2] < TOUCH * max(a[3] - a[1], 1.0)


def _spaced_word(tp: pdfium.PdfTextPage, i: int, k: int, turn: Turn) -> bool:
    """The two letters are of one type on one line, and no blank stands between them in the file:
    a browser sets the letters of a wide-set word, or the 'fi' of 'first', a little apart, each a
    piece of its own, and PDFium can take each for a line."""
    if i < 0 or not 0 < k - i <= 3:
        return False
    if any(pdfium_c.FPDFText_IsGenerated(tp.raw, n) != 1 for n in range(i + 1, k)):
        return False
    if " " in tp.get_text_range(i + 1, k - i - 1):
        return False
    a, b = _size_of(tp, i), _size_of(tp, k)
    if not a or abs(a - b) > 0.05 * a:
        return False
    before, after = tp.get_text_range(max(i - 1, 0), min(i, 1) + 1), tp.get_text_range(k, 1)
    if not (before[-1:].isalnum() or before[-1:] in "([$#\"“‘'’" or (
        after.isdecimal() and re.search(r"\d[:/.,\u2010-\u2013-]$", before)
    )):  # fmt: skip
        return False  # '(a)' and 'The', a comma and 'so' are two words
    if (before[-1:].isalpha() and after.isdigit()) or (before[-1:].isdigit() and after.islower()):
        return False  # 'page' and '4'
    feet = [ctypes.c_double() for _ in range(4)]
    for n, (x, y) in ((i, feet[:2]), (k, feet[2:])):
        pdfium_c.FPDFText_GetCharOrigin(tp.raw, n, x, y)
    (_, foot), (_, other) = (turn.point(feet[n].value, feet[n + 1].value) for n in (0, 2))
    left, right = (turn.box(*tp.get_charbox(n, loose=True)) for n in (i, k))
    gap = (right[0] - left[2]) / max(left[3] - left[1], 1.0)
    return abs(foot - other) < 0.02 * a + 0.05 and -0.5 < gap < (0.2 if k == i + 1 else 0.13)


def _only_a_break(tp: pdfium.PdfTextPage, i: int, k: int, turn: Turn) -> bool:
    """PDFium can put a line break of its own before or after a raised piece of a word ('82nd',
    '40°F'), above all on a page whose text is drawn turned or has words across it. True when no
    more than that stands between the characters i and k of one line, one in smaller type."""
    if i < 0 or not 0 < k - i <= 3:
        return False
    if any(pdfium_c.FPDFText_IsGenerated(tp.raw, n) != 1 for n in range(i + 1, k)):
        return False
    if " " in tp.get_text_range(i + 1, k - i - 1):
        return False
    a, b = (turn.box(*tp.get_charbox(n, loose=True)) for n in (i, k))
    small, large = sorted(_size_of(tp, n) for n in (i, k))
    return a[0] < b[0] and min(a[3], b[3]) > max(a[1], b[1]) and small < 0.9 * large


def _own_text(text: str, run: str) -> str:
    """The text of a rectangle without what its neighbours print into it: PDFium reads every
    letter that reaches into the box, so 'on ' beside a J reads 'on J', then 'July', and a raised
    4 is read once more in '4 an iPhone'."""
    at = _packed(text).find(_packed(run))
    if at <= 0 and len(_packed(text)) == len(_packed(run)):
        return text
    if at < 0:
        return text
    over = len(_packed(text)) - at - len(_packed(run))
    text = text.lstrip() if at else text
    for _ in range(at):
        text = text[1:].lstrip()
    for _ in range(over):
        text = text.rstrip()[:-1]
    return text if not over or run[-1:].isspace() else text.rstrip()


def _one_run(a: list, b: list) -> bool:
    """Two segments with nothing between them are set in one type on one baseline: some files
    draw every letter by itself, and the two digits of a raised '12' are one mark."""
    return bool(
        a[5]
        and a[5] == b[5]
        and a[8] is not None
        and b[8] is not None
        and abs(a[8] - b[8]) <= 0.05 * a[5]
        and a[0] <= b[0]
        and a[2] - b[0] <= 0.25 * a[5]
    )


def _raw_lines(page: pdfium.PdfPage) -> list[list]:
    """The page's segments of text (_segments)."""
    return _segments(page)[0]


INVISIBLE, TYPED_IN = "invisible", "typed in"
MOVED = "moved"  # printed in a blank of a line that the file drew long before it (_into_blanks)


def _segments(
    page: pdfium.PdfPage,
    turn: Turn | None = None,
    boxes: Sequence[pdf_page.Box] = (),
    cuts: Sequence[pdf_page.Box] = (),
) -> tuple[list[list], Turn, list[str], bool]:
    """[x0, y0, x1, y1, text, font size or None, bold, glued, baseline, where the words after a
    number that opens it start or None, INVISIBLE for text the page holds and does not draw] per
    text segment, top-down coordinates, content order.
    `glued`: nothing parts it from the segment before, not even a blank ('Cl' / 'icked'). With them
    the way the page's lines run (given as `turn`, or found), which the coordinates follow, and the
    segments printed at an angle to those lines, and whether words that cannot be seen on the page
    were left out. `boxes`: the page's form fields and typed notes; no
    segment inside one is joined to one outside it. `cuts`: those among them with words of their
    own; a line printed on both sides of one is parted there ('On ______ REYES')."""
    if turn is None:
        tp = _text_page(page)
        try:
            turn = pdf_page.turn_of(tp, page)
        finally:
            tp.close()
    with pdf_page.held_upright(page, turn):
        out, across, unseen = _segments_across(page, turn, boxes, cuts)
    return out, turn, across, unseen


def _text_page(page: pdfium.PdfPage) -> pdfium.PdfTextPage:
    try:
        return page.get_textpage()
    except pdfium.PdfiumError as e:
        raise GovDocIngestError(f"the text of a page of this PDF cannot be read: {e}") from e


def _segments_across(
    page: pdfium.PdfPage,
    turn: Turn,
    boxes: Sequence[pdf_page.Box],
    cuts: Sequence[pdf_page.Box],
) -> tuple[list[list], list[str], bool]:
    tp = _text_page(page)
    out: list[list] = []
    across: list[str] = []
    shown: pdf_page.Shown | None = None
    unseen = False
    try:
        height = turn.size[1]
        fields = sorted(turn.box(*b) for b in cuts)
        covered, doubtful = pdf_page.covered(page), pdf_page.doubtful(page)
        inside: tuple[int, ...] = ()  # the boxes the segment before stands in
        runs = _own_runs(tp)
        k = 0  # the next run; the few rectangles with no run of their own keep PDFium's text
        end = -1  # the last character of the segment before
        opens = 0  # the first of this one
        for i in range(tp.count_rects()):
            left, bottom, right, top = tp.get_rect(i)
            text = _one_line(tp.get_text_bounded(left, bottom, right, top))
            glued = found = False
            for j in range(k, min(k + 3, len(runs))):
                first, last, run = runs[j]
                run = run.replace("\ufffe", "\x02")
                if _packed(run) in _packed(text) and (_packed(run) or not text.strip()):
                    text = _own_text(text, _one_line(run))
                    next_to = first == end + 1 or _only_a_break(tp, end, first, turn)
                    glued = not run[:1].isspace() and (
                        (next_to and _touch(tp, end, first, turn))
                        or _spaced_word(tp, end, first, turn)
                    )
                    k, end, opens, found = j + 1, last, first, True
                    break
            if not text.strip():
                continue
            glued = glued and bool(out) and not out[-1][4][-1:].isspace()
            # the hyphen that parts a word at a line's end is a control character to PDFium
            text = text.replace("\x02", "-").replace("\ufffe", "-")
            own = range(opens, end + 1) if found else None
            size, bold, base, angle = _font(tp, left, bottom, right, top, turn, own)
            if angle is not None and pdf_page.off_line(angle, turn.ccw) > pdf_page.UPRIGHT:
                across.append(text.strip())
                continue
            middle = ((left + right) / 2, (bottom + top) / 2)
            within = tuple(i for i, b in enumerate(boxes) if _inside(middle, b))
            glued = glued and within == inside
            inside = within
            opened = found and text.lstrip()[:1].isdecimal()
            rest = _after_number(tp, opens, end, turn) if opened else None
            left, bottom, right, top = turn.box(left, bottom, right, top)
            foot = None if base is None else height - base
            r = [left, height - top, right, height - bottom, text, size, bold, glued, foot, rest]
            r.append(INVISIBLE if found and _invisible(tp, opens, covered) else "")
            if found and not r[10] and doubtful and _drawn_by(tp, opens) in doubtful:
                shown = shown or pdf_page.Shown(page)
                seen = _seen(tp, r, opens, end, turn, shown)
                if len(seen) != 1 or seen[0] is not r:
                    unseen = True
                    out += seen
                    continue
            if fields and found and len(text) == end - opens + 1:
                on_line = [b for b in fields if _level((b[1], b[3]), (bottom, top))]
                if on_line and len(pieces := _parted(tp, r, opens, on_line, turn)) > 1:
                    out += pieces
                    continue
            if glued and _one_run(out[-1], r):
                last = out[-1]
                out[-1] = [
                    *(min(last[0], left), min(last[1], r[1]), max(last[2], right)),
                    *(max(last[3], r[3]), last[4] + text, size, bold and last[6], *last[7:]),
                ]
            else:
                out.append(r)
    finally:
        tp.close()
    return out, across, unseen


def _drawn_by(tp: pdfium.PdfTextPage, i: int) -> int | None:
    """The address of the piece of text that holds the letter."""
    return ctypes.cast(pdfium_c.FPDFText_GetTextObject(tp.raw, i), ctypes.c_void_p).value


def _seen(
    tp: pdfium.PdfTextPage, r: list, first: int, last: int, turn: Turn, shown: pdf_page.Shown
) -> list[list]:
    """The segment as the page shows it: itself, the pieces beside a bar, or none."""
    text = r[4]
    at = [turn.box(*tp.get_charbox(first + n)) for n in range(last - first + 1)]
    letter = [not c.isspace() for c in tp.get_text_range(first, last - first + 1)][: len(at)]
    if len(letter) != len(at) or not any(letter):
        return [r]
    hidden = [k and not shown.sees(b) for k, b in zip(letter, at, strict=True)]
    if sum(hidden) < 2 and sum(hidden) < sum(letter):
        return [r]  # a full stop can be too small to tell
    if sum(hidden) > 0.9 * sum(letter):
        return []
    if len(text) != len(at):
        return [r]
    pieces: list[list] = []
    n = 0
    while n < len(text):
        if hidden[n] or not letter[n]:
            n += 1
            continue
        m = n
        while m < len(text) and not hidden[m]:
            m += 1
        words = text[n:m].rstrip()
        right = at[n + len(words) - 1][2]
        pieces.append([at[n][0], r[1], right, r[3], words, *r[5:7], False, r[8], None, r[10]])
        n = m
    return pieces


def _invisible(tp: pdfium.PdfTextPage, i: int, covered: frozenset[int]) -> bool:
    """The letter is in the file and not seen: not drawn, or drawn under a picture, as the text a
    scanner keeps with its picture is."""
    drawn = pdfium_c.FPDFText_GetTextObject(tp.raw, i)
    if _drawn_by(tp, i) in covered:
        return True
    return pdfium_c.FPDFTextObj_GetTextRenderMode(drawn) == pdfium_c.FPDF_TEXTRENDERMODE_INVISIBLE


def _level(a: tuple[float, float], b: tuple[float, float]) -> bool:
    """A field and a line of text, each from its one edge to the other, stand at one height."""
    return min(a[1], b[1]) - max(a[0], b[0]) >= 0.4 * min(a[1] - a[0], b[1] - b[0])


def _parted(
    tp: pdfium.PdfTextPage, r: list, first: int, fields: list[pdf_page.Box], turn: Turn
) -> list[list]:
    """The segment in pieces, parted at each field that stands in a blank of it, printed as spaces
    or as a line of underscores."""
    text = r[4]
    at = [turn.box(*tp.get_charbox(first + n, loose=True)) for n in range(len(text))]
    pieces, start, left = [], 0, r[0]
    for b in fields:
        middle = (b[0] + b[2]) / 2
        words = [n for n in range(start, len(text)) if text[n].strip(" _")]
        before = [n for n in words if (at[n][0] + at[n][2]) / 2 < middle]
        after = words[len(before) :]
        if not before or not after:
            continue
        end, opens = at[before[-1]][2], at[after[0]][0]
        if min(b[2], opens) - max(b[0], end) < 0.5 * (b[2] - b[0]):
            continue  # it is laid over words
        piece = text[start : after[0]].rstrip()
        pieces.append([left, r[1], min(end, b[0]), r[3], piece, *r[5:]])
        start, left = after[0], max(opens, b[0])
    if not pieces:
        return [r]
    pieces.append([left, r[1], r[2], r[3], text[start:], *r[5:]])
    for p in pieces[1:]:
        p[7], p[9] = False, None
    return pieces


def _inside(point: tuple[float, float], box: pdf_page.Box) -> bool:
    return box[0] <= point[0] <= box[2] and box[1] <= point[1] <= box[3]


def _after_number(tp: pdfium.PdfTextPage, first: int, last: int, turn: Turn) -> float | None:
    """Where the words after the number that opens a segment start ('5  2. On March 9'), so that a
    line's number can be parted from its line (_line_numbers_apart). None when nothing follows a
    number and a blank."""
    text = tp.get_text_range(first, last - first + 1)
    m = re.match(r"\s*\d{1,3}\s+(?=\S)", text)
    if m is None or len(text) != last - first + 1:  # a letter of two units: places do not count
        return None
    return turn.box(*tp.get_charbox(first + m.end(), loose=True))[0]


def _same_baseline(a: list, b: list) -> bool:
    """`b`, a segment that starts where `a` ends or further right, is on a's line. The box of a
    comma or of a raised '®' holds only a small part of the line's height, so for a short segment
    the height of its type counts, or that it stands right beside the text and within its type."""
    overlap = min(a[3], b[3]) - max(a[1], b[1])
    if overlap > 0.5 * min(a[3] - a[1], b[3] - b[1]):
        return True
    if not a[5] or not b[5:6] or not b[5]:  # no type size is known, as from OCR
        return False
    top, tall = min(a[1], a[3] - CAPITAL * a[5]), min(b[1], b[3] - CAPITAL * b[5])
    if a[3] - a[1] < 0.5 * CAPITAL * a[5] and b[0] <= a[2] + 0.5 * b[5]:  # '*' opens a footnote
        return tall - 0.3 * b[5] <= a[1] and a[3] <= b[3] + 0.2 * b[5]
    if b[3] - b[1] < 0.5 * CAPITAL * b[5] and b[0] <= a[2] + 0.5 * a[5]:
        return top - 0.2 * a[5] <= b[1] and b[3] <= a[3] + 0.2 * a[5]
    return b[0] <= a[2] + 0.5 * a[5] and min(a[3], b[3]) - max(top, tall) > 0.7 * CAPITAL * b[5]


def _raised_mark(prev: list, r: list) -> bool:
    """A footnote mark printed raised, right after the text it marks ('p.m.,²'). When both font
    sizes are known the mark must be set smaller than the text before it; when they are not,
    it must sit well clear of that text's descenders ('see page' + '4' on the baseline is no
    mark: the box of 'page' reaches below the baseline). A superscript character is raised
    within its own type, so only its place tells."""
    if not _MARK.match(r[4]) or r[10:11] in ([TYPED_IN], [MOVED]):  # what fills a blank is a value
        return False
    # a word of low letters ('owns.') has a lower box than its type
    top = min(prev[1], prev[3] - CAPITAL * (prev[5] or 0.0))
    height = prev[3] - top
    right_after = prev[2] - 1 <= r[0] <= prev[2] + 8
    if not right_after:
        return False
    if _SUPERSCRIPT_RUN.fullmatch(r[4].strip()):
        return top < r[3] and r[1] < prev[3]
    if prev[5] and r[5]:
        if r[5] >= NOTE_SIZE_RATIO * prev[5]:
            return False
        return top < r[3] < prev[3] - MARK_RAISE * height
    return top < r[3] < prev[3] - MARK_RAISE_UNSIZED * height


def _over_a_line(run: list[list]) -> bool:
    """The raised number that opens the run is the top of a fraction: a raised 1 before '/2'."""
    after = "".join(r[4] for r in run[1:]).lstrip()
    return (
        run[0][4].strip().isdecimal()
        and re.match(r"[/\u2044]\s?\d", after) is not None
        and run[1][0] <= run[0][2] + 0.3 * (run[1][3] - run[1][1])
    )


def _marks_in(run: str) -> list[str]:
    """The marks of '2', '²' or '²,³' in plain digits, so that '2' and '²' are one mark."""
    return [m.strip().translate(_PLAIN_DIGITS) for m in run.split(",")]


def _value_before(text: str) -> bool:
    """A number, a unit or a single letter right before a superscript: '10³', 'm²', 'x²'."""
    if text[-1:].isdigit():
        return True
    word = re.search(r"[^\W\d_]+$", text)
    return word is not None and (len(word.group()) == 1 or word.group().lower() in _UNITS)


_TIMES_TEN = re.compile(r"(?:^|\s|\d)[x\u00d7*\u00b7]\s*10$")


def _is_power(text: str, mark: str) -> bool:
    """A raised 2 or 3 after a measured length is part of the value whatever footnotes the page
    has: '76 m' and 2, or 'km' that opens a line whose number ended the one before. So is any
    number after '5 x 10'. One after another '10' is not: '10' and a raised 4 may be a power, or
    March 10 and footnote 4."""
    if _TIMES_TEN.search(text):
        return mark.translate(_PLAIN_DIGITS).isdecimal()
    word = re.search(r"(?:\d\s*|^\s*)([^\W\d_]+)$", text)
    return (
        mark.translate(_PLAIN_DIGITS) in ("2", "3")
        and word is not None
        and (word[1] in _UNITS or word[1] == "m")
    )


@dataclass(frozen=True)
class _Marks:
    """What is known about a page's footnotes when its lines are put together."""

    opened: frozenset[str]  # the marks its footnotes open with
    clear: frozenset[str]  # the marks not to leave out after a value: they have another place
    far: frozenset[int]  # the segments that are marks of a footnote on another page


def _glue(before: str, r: list, size: float | None, base: float | None = None) -> str:
    """What stands between two segments of a line: nothing when the page prints them as one
    word, else a blank. A mark or a power, in type of its own, keeps its blank; the letters of a
    word in small capitals stand on one line, `base`, in two sizes."""
    if not r[7:8] or not r[7]:
        return " "
    text = r[4]
    same = size is None or not r[5] or NOTE_SIZE_RATIO * size < r[5] < size / NOTE_SIZE_RATIO
    ordinal = before[-1:].isdigit() and re.match(r"(?:st|nd|rd|th)\b", text)
    one_word = (
        before[-1:].isalpha() and text[0].isalpha() and base and r[8] and abs(r[8] - base) <= 0.5
    )
    return "" if same or text[0] in ".,;:!?)]\"'”’" or ordinal or one_word else " "


def _filled_in(a: list, b: list) -> bool:
    """One of two segments is a word put in a blank, and the sign beside it belongs to it: the
    comma after 'March 14', the '$' before '417.00'."""
    if not {TYPED_IN, MOVED} & {*a[10:11], *b[10:11]} or (
        b[0] - a[2] > max(a[3] - a[1], b[3] - b[1], 10)
    ):
        return False
    return b[4].lstrip()[:1] in tuple(".,;:)") or a[4].rstrip()[-1:] in ("$", "(", "#")


@dataclass(frozen=True)
class _Raised:
    """A raised number or symbol after text, as _merge_baselines found it."""

    line: int  # its line's index
    mark: str
    segment: int  # its index among the page's segments
    value: bool  # it follows a value
    power: bool  # it is part of a value whatever footnotes there are
    left_out: bool


def _merge_baselines(
    raw: list[list], known: _Marks | None = None
) -> tuple[list[list], list[_Raised]]:
    """Segments on one baseline become one line. A raised footnote mark is left out of the line
    (and returned, as is one that stays), so the text on its either side stays one line and one
    sentence. With `known`, only a mark that a footnote of the page opens with is left out, or
    one of `known.far`; any other raised number or symbol stays in the line,
    joined with a space, because it may be part of a printed value ('$25' and a raised '00',
    '10' and a raised '3'). After a value even an opened mark stays when the page has a clearer
    place for that mark."""
    merged: list[list] = []
    marks: list[_Raised] = []
    for i, r in enumerate(raw):
        prev = merged[-1] if merged else None
        if prev is not None and _raised_mark(prev, r) and not _over_a_line(raw[i : i + 3]):
            mark = r[4].strip()
            each = set(_marks_in(mark))
            superscript = mark[0] in _SUPERSCRIPTS
            value = _value_before(prev[4])
            power = _is_power(prev[4], mark)
            left_out = (
                known is None
                or i in known.far
                or (
                    each <= known.opened
                    and not (value and (superscript or each & known.clear))
                    and not power
                )
            )
            marks.append(_Raised(len(merged) - 1, mark, i, value, power, left_out))
            if left_out:
                continue
            prev[4] = f"{prev[4]}{'' if superscript else ' '}{mark}"
            prev[2] = max(prev[2], r[2])
            continue
        # an italic's last letter leans over the plain letter set right after it
        lean = 0.25 * r[5] if r[7:8] and r[7] and r[5] else 1
        if r[10:11] in ([TYPED_IN], [MOVED]):  # seldom set quite beside the words before
            lean = max(lean, r[3] - r[1])
        if prev is not None and _same_baseline(prev, r) and r[0] >= prev[2] - lean:
            raised = prev[6] or bool(
                _MARK.match(prev[4])
                and prev[5]
                and r[5]
                and prev[5] < NOTE_SIZE_RATIO * r[5]
                and prev[3] < r[3]
            )
            label = _LABEL_ALONE.match(prev[4])
            between = _glue(prev[4], r, prev[5], prev[9])
            if _filled_in(raw[i - 1], r):
                between, prev[4] = "", prev[4].rstrip()
            prev[4] = f"{prev[4]}{between}{r[4]}"
            sizes = [z for z in (prev[5], *r[5:6]) if z]
            size = max(sizes) if sizes else None
            # the blank after a paragraph's number or a heading's is no column
            wide = r[0] - prev[2] > CELL_BLANK * (size or prev[3] - prev[1])
            cells = prev[8] + bool(wide and not label)
            bold = prev[7] and (bool(r[6:7] and r[6]) or not any(c.isalnum() for c in r[4]))
            # a raised mark that opens the line stands higher than the line does
            base = r[8] if r[8:9] and (raised or prev[9] is None) else prev[9]
            prev[5:] = [size, raised, bold, cells, base]
            prev[2] = max(prev[2], r[2])
            prev[1] = min(prev[1], r[1])
            prev[3] = max(prev[3], r[3])
        else:
            size, base = r[5] if len(r) > 5 else None, r[8] if len(r) > 8 else None
            merged.append([*r[:5], size, False, bool(r[6:7] and r[6]), 0, base])
    return merged, marks


def _build_page(
    number: int,
    height: float,
    raw: list[list],
    ocr: bool,
    width: float = 0.0,
    rules: tuple[float, ...] = (),
    margins: frozenset[tuple[float, str]] | None = None,
    far: frozenset[int] = frozenset(),
    text_size: float | None = None,
    numbered: frozenset[tuple[float, str]] = frozenset(),
) -> PageText:
    """`margins`: the place and words of the page's headers and footers, once they are known.
    `far`: the segments that are marks of a footnote on another page (_far_marks).
    `text_size`: the type size of the document's text (_text_size)."""
    merged, raised = _merge_baselines(raw)
    lines, parts = _lines_of(merged)
    # a rule typed in underscores counts too, also once it is known as furniture
    typed = ((ln.y0 + ln.y1) / 2 for ln in lines if _RULE.match(ln.text))
    rules = tuple(sorted({*rules, *typed}))
    marks: list[str] = []
    kept: list[RaisedNumber] = []
    opened: frozenset[str] = frozenset()
    if raised or any(c in _SUPERSCRIPTS for _, _, _, _, text, *_ in merged for c in text):
        # A mark is left out only when a footnote block on this page opens with it, so the
        # block is looked for first, and then the page is read again.
        found = frozenset(m for r in raised if not r.power for m in _marks_in(r.mark))
        page_notes = _page_notes(lines, height, found, rules, margins, text_size)
        opened = frozenset(_opening_marks(page_notes))
        clear = {m for r in raised if not r.value for m in _marks_in(r.mark)}
        clear |= {m for ln in lines for _, m, value in _superscripts_in(ln.text) if not value}
        clear |= {m for ln in lines for m in _BRACKET_MARK.findall(ln.text)}
        # after two values ('March 9' and '10', each with a raised 9) either may be the power
        after = Counter(m for r in raised if r.value and not r.power for m in _marks_in(r.mark))
        clear |= {m for m, times in after.items() if times > 1}
        merged, raised = _merge_baselines(raw, _Marks(opened, frozenset(clear), far))
        lines, _ = _lines_of(merged)
        page_notes = _page_notes(lines, height, found, rules, margins, text_size)
        in_notes = {id(ln) for n in page_notes for ln in n}
        homeless = opened - clear  # its footnote is here, its mark nowhere but after a value
        for k, ln in enumerate(lines):
            body = id(ln) not in in_notes and (ln.y0, ln.text) not in (margins or ())
            for r in (r for r in raised if r.line == k):
                if r.left_out:
                    marks.append(r.mark)
                elif r.mark[0].isdecimal() and (not r.power or r.mark in homeless):
                    kept.append(RaisedNumber(r.mark, k, r.segment, len(marks), r.value, body))
            if body:
                # 'March 10²' reads as a number of its own as much as '10' and a raised 2 does
                runs = {m.start(): m for m, _, value in _superscripts_in(ln.text) if value}
                for at, m in runs.items():
                    run = m.group().translate(_PLAIN_DIGITS)
                    if not _is_power(ln.text[:at], run) or run in homeless:
                        kept.append(RaisedNumber(m.group(), k, -1, len(marks), True, body))
            if id(ln) not in in_notes:
                merged[k][4], left_out = _without_marks(ln.text, opened)
                marks += left_out
        lines, parts = _lines_of(merged)
    if margins:
        # A page whose file prints a header, or the numbers down its margin, among the lines of
        # the text gets them after the text: a paragraph is one piece of the page's text, so it
        # would hold them.
        aside = [(ln.y0, ln.text) in margins and not _RULE.match(ln.text) for ln in lines]
        inside = aside[aside.index(False) :] if False in aside else []
        while inside and inside[-1]:
            inside.pop()
        if any(inside):
            order = sorted(range(len(merged)), key=lambda k: aside[k])
            merged = [merged[k] for k in order]
            lines, parts = _lines_of(merged)
            kept = [replace(n, line=order.index(n.line)) for n in kept]
    text = "\n".join(parts)
    far_marks = frozenset(m for r in raised if r.segment in far for m in _marks_in(r.mark)) - opened
    return PageText(
        number,
        text,
        tuple(lines),
        height,
        ocr,
        tuple(marks),
        width,
        rules,
        tuple(kept),
        far_marks,
        text_size,
        numbered=numbered,
    )


def _page_notes(
    lines: list[Line],
    height: float,
    known: frozenset[str],
    rules: tuple[float, ...] = (),
    margins: frozenset[tuple[float, str]] | None = None,
    text_size: float | None = None,
) -> list[list[Line]]:
    """The page's footnotes, its headers and footers passed over. Before those are known, and
    where one may be left that hides the footnotes, so are the lines in the margins and the page
    numbers near them."""
    text = [ln for ln in lines if margins is None or (ln.y0, ln.text) not in margins]
    if margins is not None:
        notes = _footnotes(_in_flow(text, height)[0], known, rules, text_size)[1]
        if notes:
            return notes
    text = [
        ln
        for ln in text
        if not _in_margin(ln, height)
        and not (_in_margin(ln, height, EDGE_FRAC) and _PAGE_NUMBER.match(ln.text))
    ]
    return _footnotes(_in_flow(text, height)[0], known, rules, text_size)[1]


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
    for x0, y0, x1, y1, text, size, raised, bold, cells, base in merged:
        if parts:
            pos += 1  # the "\n" joining this line to the previous one
        end = pos + len(text)
        lines.append(Line(text, x0, y0, x1, y1, pos, end, size, raised, bold, cells > 0, base))
        parts.append(text)
        pos += len(text)
    return lines, parts


def _off_the_edge(raw: list[list], size: tuple[float, float]) -> list[list]:
    """The segments that are the page's text, not what a court or a printer stamps in the bands
    along its four edges ('Case 1:26-cr-00123  Document 1  Filed 03/12/26'). A numbered paragraph
    or a line of a sentence there is text."""
    wide, high = size
    return [
        r
        for r in raw
        if (
            r[3] > EDGE_FRAC * high
            and r[1] < (1 - EDGE_FRAC) * high
            and r[2] > SIDE_FRAC * wide
            and r[0] < (1 - SIDE_FRAC) * wide
        )
        or _marker(r[4]) is not None
        or _opens_lower(r[4])
        or (_SENTENCE_END.search(r[4]) and not ends_in_abbreviation(r[4]))
    ]


def _needs_ocr(page: pdfium.PdfPage, raw: list[list]) -> bool:
    """`raw`: the page's text but for what is stamped along its edges. With next to none, a page
    under a picture is a scan, and so is one with no letter that shows more than specks (words
    drawn as shapes)."""
    few = sum(len(r[4].strip()) for r in raw) < OCR_MAX_TEXT_CHARS
    if not few and _holds_text(raw):
        return False
    seen = pdf_page.shown(page)
    w, h = seen.size
    if w <= 0 or h <= 0:
        return False
    covered = sum(pdf_page.area(box) for box in pdf_page.pictures(page, seen))
    if not few:  # what was typed into the blanks of a scanned form
        return covered / (w * h) >= OCR_FORM_COVER
    if covered / (w * h) >= OCR_MIN_IMAGE_COVER:
        return True
    return not _letters_drawn(page) and pdf_page.shows_marks(page)


def _letters_drawn(page: pdfium.PdfPage) -> bool:
    return any(True for _ in page.get_objects(filter=[pdfium_c.FPDF_PAGEOBJ_TEXT]))


class Tesseract:
    """Runs the locally installed Tesseract binary. No network, no Python bindings."""

    def __init__(self, cmd: str = "tesseract", tessdata: str | None = None, language: str = "eng"):
        self.cmd = cmd
        self.tessdata = tessdata
        self.language = language

    hard = ""  # the words of the last page read that it was not sure of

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

    def words(self, page: pdfium.PdfPage) -> list[tuple[tuple[str, ...], list]]:
        """OCR one page: the line, and [x0, y0, x1, y1, text], of each word, in PDF points,
        top-down. What is typed into its fields or laid over it is not drawn: the file holds it."""
        scale = min(OCR_DPI / 72, OCR_MAX_SIDE / max(page.get_size()))
        image = page.render(
            scale=scale, grayscale=True, may_draw_forms=False, draw_annots=False
        ).to_pil()
        words = self._read(image, scale)
        if hard := scan_page.hard_to_read(words):
            # a stamp's gray ink over the words, and dirt, without which they may be plain
            again = self._read(image.point(lambda v: 255 if v > STAMP_GRAY else v), scale)
            less = scan_page.hard_to_read(again)
            sure = lambda ws: sum(w.sure >= scan_page.SURE for w in ws)  # noqa: E731
            if len(less.split()) < len(hard.split()) and sure(again) >= 0.97 * sure(words):
                words, hard = again, less
        self.hard = hard
        return [(w.line, [*w.box, w.text]) for w in words]

    def _read(self, image: Any, scale: float) -> list[scan_page.Word]:
        """The words of the picture, from three passes put together."""
        buf = io.BytesIO()
        image.save(buf, format="PNG")
        ways = (scan_page.BY_COLUMNS, scan_page.SCATTERED, scan_page.ONE_BLOCK)
        with ThreadPoolExecutor(len(ways)) as at_once:
            read = list(at_once.map(lambda way: self._pass(buf.getvalue(), scale, way), ways))
        words = scan_page.together(*read)
        if (at := scan_page.numbers_at(words)) is not None:
            buf = io.BytesIO()
            image.crop(tuple(round(v * scale) for v in at)).save(buf, format="PNG")  # type: ignore[arg-type]
            strip = self._pass(buf.getvalue(), scale, scan_page.ONE_BLOCK, only="0123456789.()")
            for w in strip:
                x0, y0, x1, y1 = w.box
                w.box = (x0 + at[0], y0 + at[1], x1 + at[0], y1 + at[1])
            words = scan_page.with_numbers(words, strip)
        return words

    def _pass(self, png: bytes, scale: float, way: int, only: str = "") -> list[scan_page.Word]:
        """The words that one pass of text recognition reads, or the signs in `only`."""
        argv = [self._exe(), "stdin", "stdout", "-l", self.language]
        argv += ["--dpi", str(round(72 * scale)), "--psm", str(way)]
        if self.tessdata:
            argv += ["--tessdata-dir", self.tessdata]
        if only:
            argv += ["-c", f"tessedit_char_whitelist={only}"]
        argv.append("tsv")
        try:
            proc = subprocess.run(  # noqa: S603 - fixed argv, no shell
                argv, input=png, capture_output=True, check=False, timeout=300,
                env={**os.environ, "OMP_THREAD_LIMIT": "1"},
            )  # fmt: skip
        except subprocess.TimeoutExpired as e:
            raise OcrFailedError("Tesseract did not finish a page in 5 minutes") from e
        if proc.returncode != 0:
            err = proc.stderr.decode("utf-8", "replace")
            said = f"Tesseract failed: {(err.strip().splitlines() or [proc.returncode])[-1]}"
            no_data = "tessdata" in err or "load any languages" in err
            raise (OcrUnavailableError if no_data else OcrFailedError)(said)
        out = []
        for row in proc.stdout.decode("utf-8").splitlines()[1:]:
            cols = row.split("\t")
            if len(cols) < 12 or cols[0] != "5" or not cols[11].strip():
                continue
            x, y, w, h = (int(c) / scale for c in cols[6:10])
            line = (cols[2], cols[3], cols[4])
            out.append(scan_page.Word(line, (x, y, x + w, y + h), float(cols[10]), cols[11]))
        return out


_Words = list[tuple[tuple[str, ...], list]]  # as text recognition gives them (Tesseract.words)


def _signs_in_line(words: _Words) -> _Words:
    """The words, with each lone sign read apart from its line, as the brackets of a column of
    numbers are, back in the line it stands in: '(' and '555) 012-9592'."""
    lines: dict[tuple[str, ...], list[list]] = {}
    for line, w in words:
        lines.setdefault(line, []).append(w)
    for line, ws in list(lines.items()):
        if len(ws) > 1 or any(c.isalnum() for c in ws[0][4]) or not ws[0][4].strip("|_—-~.'`"):
            continue
        x, y = (ws[0][0] + ws[0][2]) / 2, (ws[0][1] + ws[0][3]) / 2
        for other, held in lines.items():
            if other != line and held[0][0] < x < held[-1][2]:
                near = min(held, key=lambda w: abs((w[0] + w[2]) / 2 - x))
                if near[1] <= y <= near[3]:
                    sign, at = ws[0], sum(w[0] < x for w in held)
                    if sign[4] in ("(", "[", "$", "#") and at < len(held):
                        w = held[at]
                        held[at] = [sign[0], min(sign[1], w[1]), *w[2:4], sign[4] + w[4]]
                    else:
                        held.insert(at, sign)
                    del lines[line]
                    break
    return [(line, w) for line, held in lines.items() for w in held]


def _scan_lines(
    words: list[tuple[tuple[str, ...], list]],
    known: list[list],
    fields: list[pdf_page.Box],
    drawn: scan_page.Drawn = scan_page.NO_LINES,
) -> tuple[list[list], bool, scan_page.Drawn]:
    """The segments of a scan's text recognition, one per line, whether it read any word that the
    file does not hold itself, and the lines drawn on the page, both as on a sheet that lies
    straight. `known`: the segments of the file's own text. Where the picture shows one, it takes
    the place of the words read there, inside its line ('On or about' and a date typed over the
    scan). A line is parted at each of the page's typed `fields`, at a wide blank and at a line
    drawn down the page."""
    words = _signs_in_line(words)
    if not known and (falls := scan_page.slope(_boxes_by_line(words))):
        middle = median((w[0] + w[2]) / 2 for _, w in words)
        words = [(line, [*scan_page.straight(w, falls, middle), w[4]]) for line, w in words]
        drawn = drawn.straight(falls, middle)
    words = [(line, w) for line, w in words if not drawn.is_line(w)]  # type: ignore[arg-type]
    for (line, w), (after, x) in zip(words, words[1:], strict=False):
        if w[4] == "|" and line == after and x[4].islower():
            w[4] = "I"  # '| asked whether': no line is drawn there
    words = _parts_of_lines(words, drawn)
    extent: dict[tuple, list[list]] = {}
    for line, w in words:
        extent.setdefault(line, []).append(w)
    # by the line's middle word: the box of 'any' hangs lower than that of 'seen'
    tall = {k: tuple(sorted(w[n] for w in ws)[len(ws) // 2] for n in (1, 3)) for k, ws in
            extent.items()}  # fmt: skip
    lines: dict[tuple, list[tuple[list, int | None]]] = {}
    for line, w in words:
        x, y = (w[0] + w[2]) / 2, (w[1] + w[3]) / 2
        at = next((k for k, r in enumerate(known) if _inside((x, y), tuple(r[:4]))), None)  # type: ignore[arg-type]
        part = sum(_level((b[1], b[3]), tall[line]) and x > b[2] for b in fields)  # type: ignore[arg-type]
        key = (*line, part)
        if at is None and _BARE_NUMBER.match(w[4]) and not {key, (*key, "number")} & lines.keys():
            # it may be the line's number: the words after it are a segment of their own
            key = (*key, "number")
        lines.setdefault(key, []).append((w, at))
    out: list[list] = []
    used: set[int] = set()
    for held in lines.values():
        if all(at is not None for _, at in held):
            for at in dict.fromkeys(at for _, at in held):
                if at not in used:
                    used.add(at)  # type: ignore[arg-type]
                    out.append(known[at])  # type: ignore[index]
            continue
        text, boxes = [], []
        for w, at in held:
            if at is None:
                text.append(w[4])
                boxes.append(w)
            elif at not in used:
                used.add(at)
                text.append(known[at][4].strip())
                boxes.append(known[at])
        left, right = min(b[0] for b in boxes), max(b[2] for b in boxes)
        y0, y1 = min(b[1] for b in boxes), max(b[3] for b in boxes)
        for b in fields:  # an underline reaches into the field that stands on it
            if _level((b[1], b[3]), (y0, y1)) and left < b[0] < right <= b[2]:
                right = b[0]
        out.append([left, y0, right, y1, " ".join(text)])
    rest = [r for k, r in enumerate(known) if k not in used]
    read = any(at is None for held in lines.values() for _, at in held)
    return _among(out, rest), read, drawn


def _boxes_by_line(words: _Words) -> list[list[list]]:
    lines: dict[tuple[str, ...], list[list]] = {}
    for line, w in words:
        lines.setdefault(line, []).append(w)
    return list(lines.values())


def _parts_of_lines(words: _Words, drawn: scan_page.Drawn) -> _Words:
    """The words, each line of them parted at a wide blank and at a line drawn down the page."""
    lines: dict[tuple[str, ...], list[list]] = {}
    for line, w in words:
        lines.setdefault(line, []).append(w)
    out: _Words = []
    for line, held in lines.items():
        held.sort(key=lambda w: w[0])
        part = 0
        tall = sorted(w[3] - w[1] for w in held)[len(held) // 2]
        first = 2 if len(held) > 1 and re.fullmatch(r"\W?\w{1,3}\W", held[0][4]) else 1
        blanks = [b[0] - a[2] for a, b in zip(held[first - 1 :], held[first:], strict=False)]
        # a typewriter's line, set to end where the others do: every blank in it is wide
        even = len(blanks) >= 4 and max(blanks) - min(blanks) <= 10 and max(blanks) <= 30
        for k, w in enumerate(held):
            a = held[k - 1]
            wide = w[0] - a[2] > max(CELL_BLANK * tall, 10) and not (even and k >= first)
            if k and (wide or drawn.between(a, w)):  # type: ignore[arg-type]
                part += 1
            out.append(((*line, f"part {part}"), w))
    return out


def _underlines(left: float, y: float, right: float, raw: list[list]) -> bool:
    """A drawn line belongs to a line of text: it runs through it or right under it, or a little
    lower and just as wide as its words."""
    for x0, y0, x1, y1, _, *more in raw:
        size = more[0] if more and more[0] else y1 - y0
        if x0 < right and x1 > left and y0 < y:
            if y < y1 + UNDERLINE * size:
                return True
            if y < y1 + size and abs(x0 - left) < 4 and abs(x1 - right) < 4:
                return True
    return False


def _rules(page: pdfium.PdfPage, raw: list[list], turn: Turn) -> tuple[float, ...]:
    """The heights, from the page's top, of the thin drawn lines that start at its left and are
    as short as the line a word processor puts over footnotes. The line under a heading's words
    is none of them."""
    height, out = turn.size[1], []
    for shape in page.get_objects(filter=[pdfium_c.FPDF_PAGEOBJ_PATH], max_depth=2):
        try:
            left, bottom, right, top = turn.box(*shape.get_bounds())
        except pdfium.PdfiumError:
            continue
        if top - bottom <= 3 and RULE_PT[0] <= right - left <= RULE_PT[1] and left < 150:
            y = height - (top + bottom) / 2
            if not _underlines(left, y, right, raw):
                out.append(y)
    return tuple(sorted(out))


def _text_size(pages: Iterable[list[list]]) -> float | None:
    """The type size of the document's text: at least a fifth of its letters are this large or
    larger. Its headings hold less than that, and its footnotes can hold more than its text. None
    when no size is known (a scan)."""
    sizes = sorted((r[5], len(r[4])) for raw in pages for r in raw if len(r) > 5 and r[5])
    most, seen = TEXT_SIZE_SHARE * sum(n for _, n in sizes), 0
    for size, n in reversed(sizes):
        seen += n
        if seen >= most:
            return size
    return None


@dataclass
class _Read:
    """One page's segments, and what else was seen on it."""

    raw: list[list]
    size: tuple[float, float]
    rules: tuple[float, ...]
    ocr: bool = False
    typed: tuple[list, ...] = ()  # the segments among them typed into a field or over the page
    across: list[str] = field(default_factory=list)  # words printed at an angle to the lines
    not_read: list[NotRead] = field(default_factory=list)


def _read_page(pdf: pdfium.PdfDocument, i: int, ocr: Tesseract) -> tuple[_Read, str | None]:
    """The page, and why it stays unread when it is a scan that cannot be read here."""
    page, why, unread = pdf[i], None, ""
    try:
        over = pdf_page.laid_over(pdf, page)
        boxes = [x.box for x in over]
        cuts = [x.box for x in over if x.kind in _TYPED_KINDS and x.value]
        raw, turn, across, unseen = _segments(page, None, boxes, cuts)
        if late := _drawn_late(raw, turn.size):
            # a line that is blank there may be one piece of text, parted at the words over it
            late = [turn.back(b) for b in late]
            raw, turn, across, unseen = _segments(page, turn, boxes, [*cuts, *late])
            raw = _into_blanks(raw, turn.size)
        raw = _put_in(page, raw, turn)
        raw = _in_reading_order(_by_cells(raw, pdf_page.ruled(page, turn), turn.size), turn.size)
        scanned = _needs_ocr(page, _off_the_edge(raw, turn.size))
        if scanned and (seen := pdf_page.shown(page)) != turn:
            raw, turn, across, unseen = _segments(page, seen, boxes, cuts)
        garbled, found, hard, drawn = False, False, "", scan_page.NO_LINES
        held = raw  # the file's own segments, and whether a picture had words
        # a picture in a page of text; under the words of a scan's own text layer it is read
        shown = [
            box
            for box in pdf_page.joined(pdf_page.pictures(page, turn))
            if pdf_page.area(box) >= pdf_page.PICTURE_MIN * turn.size[0] * turn.size[1]
            and sum(len(_packed(r[4])) for r in raw if _over(r, box, turn)) < pdf_page.PICTURE_READ
        ]
        if scanned:
            try:
                words, best, hard = _recognize(page, turn, ocr)
                if best != turn:
                    raw, turn, across, unseen = _segments(page, best, boxes, cuts)
                    held = raw
                garbled = _garbled(words) >= GARBLED
                with pdf_page.held_upright(page, turn):
                    drawn = _drawn_lines(page)
                raw, found, drawn = _scan_lines(words, _drawn(raw), _fields_at(cuts, turn), drawn)
                raw = scan_page.in_order(raw, _sentence_goes_on, drawn)
            except OcrUnavailableError as e:
                raw, why, unread = _drawn(raw), str(e), pdf_page.SCAN
            except OcrFailedError as e:
                raw, why, unread = _drawn(raw), str(e), pdf_page.FAILED
        read = _Read(raw, turn.size, _rules(page, raw, turn), found)
        read.across = across
        text = _holds_text(raw)
        if scanned and why is not None:
            # with text of its own, the page is no scan, and only its picture stays unread
            read.not_read.append(NotRead(i + 1, pdf_page.PICTURE if text else unread))
            why = None if text else why
        elif scanned:
            if not found and not text:
                read.not_read.append(NotRead(i + 1, pdf_page.NO_WORDS))
        elif shown:
            read.not_read.append(NotRead(i + 1, pdf_page.PICTURE))
        elif not (raw or across or cuts) and pdf_page.shows_marks(page):
            read.not_read.append(NotRead(i + 1, pdf_page.NO_WORDS))
        if garbled:
            read.not_read.append(NotRead(i + 1, pdf_page.GARBLED))
        elif hard:
            read.not_read.append(NotRead(i + 1, pdf_page.HARD, hard))
        if any(not any(_level_in(b, r) for r in raw) for b in drawn.bars):
            read.not_read.append(NotRead(i + 1, pdf_page.BARS))
        if said := pdf_page.comments(page):
            read.not_read.append(NotRead(i + 1, pdf_page.COMMENT, said))
        behind = sum(len(_packed(r[4])) for r in raw if r[10:11] == [INVISIBLE])
        if not scanned and 2 * behind > sum(len(_packed(r[4])) for r in raw):
            read.not_read.append(NotRead(i + 1, pdf_page.BEHIND))
        if unseen:
            read.not_read.append(NotRead(i + 1, pdf_page.UNSEEN))
        high = turn.size[1]
        words = [((r[0], high - r[3], r[2], high - r[1]), r[4]) for r in raw]
        if not any(x.kind == pdf_page.BOXES for x in over):
            if pdf_page.draws_boxes(page, turn, [box for box, _ in words]):
                read.not_read.append(NotRead(i + 1, pdf_page.BOXES))
        if lined := pdf_page.struck(page, turn, words):
            read.not_read.append(NotRead(i + 1, pdf_page.STRUCK, lined))
        on_page = pdf_page.lay_down(page, over)
    finally:
        page.close()
    if over:
        page = pdf[i]
        try:
            _type_in(read, page, turn, over, cuts, held if on_page else None, i + 1)
        finally:
            page.close()
    return read, why


def _drawn_lines(page: pdfium.PdfPage) -> scan_page.Drawn:
    """The lines on the picture of a scanned page."""
    scale = min(2.0, 3000 / max(page.get_size()))
    drawn = page.render(scale=scale, grayscale=True, may_draw_forms=False, draw_annots=False)
    return scan_page.drawn_lines(drawn.to_pil(), scale)


def _drawn(raw: list[list]) -> list[list]:
    """The segments of a scan that are seen: the others are an older recognition of its picture, or
    no part of the page."""
    return [r for r in raw if r[10] != INVISIBLE]


def _fields_at(cuts: list[pdf_page.Box], turn: Turn) -> list[pdf_page.Box]:
    """The places of the filled-in fields, from the page's top."""
    high = turn.size[1]
    fields = (turn.box(*b) for b in cuts)
    return sorted((left, high - top, right, high - foot) for left, foot, right, top in fields)


GARBLED = 0.2  # with this share of words that are none, a scan was not read as it stands
_WORDLIKE = re.compile(
    r"[^\W\d_]?[^\W\d_A-Z]+(?:[-'’][^\W\d_A-Z]+)*"  # 'was', 'Marlow', 'six-digit'
    r"|(?:[A-Z][^\W\d_A-Z]+-?)+|[A-Z]+(?:[-'’&][A-Z]+)*|[$#(]*\d[\d:/.,()-]*(?:%|[a-z]{1,2})?"
)


def _garbled(words: _Words) -> float:
    """The share of the words that no page prints: 'SOSRSSOU 3X9} /Q posuLYyOXS' is a page read
    upside down. All of them, where the lines run up the page."""
    long = [w for _, w in words if len(w[4]) >= 5]
    if len(long) >= 10 and sum(w[3] - w[1] > w[2] - w[0] for w in long) > 0.6 * len(long):
        return 1.0  # a table set sideways: a word or two on each line
    lines: dict[tuple[str, ...], list[list]] = {}
    for line, w in words:
        lines.setdefault(line, []).append(w)
    long = [ws for ws in lines.values() if len(ws) >= 3]
    upright = [abs(ws[-1][0] - ws[0][0]) > abs(ws[-1][1] - ws[0][1]) for ws in long]
    if len(long) >= 3 and 2 * sum(upright) < len(long):
        return 1.0
    bare = [w[4].strip(".,;:!?\"'“”‘’()[]|_—-") for _, w in words]
    bare = [w for w in bare if w]
    if len(bare) < 20:
        return 0.0
    return sum(not _WORDLIKE.fullmatch(w) for w in bare) / len(bare)


def _recognize(page: pdfium.PdfPage, turn: Turn, ocr: Tesseract) -> tuple[_Words, Turn, str]:
    """The words of a scan, the way its lines run (a sheet fed upside down or sideways is turned
    until its words are words), and the words it was not sure of."""
    read = [(ocr.words(page), turn, ocr.hard)]
    if _garbled(read[0][0]) >= GARBLED:
        for more in (180, 90, 270):
            other = pdf_page.turn_by(page, turn.ccw + more)
            with pdf_page.held_upright(page, other):
                read.append((ocr.words(page), other, ocr.hard))
            if _garbled(read[-1][0]) < GARBLED / 2 and len(read[-1][0]) >= 20:
                break
    return min(read, key=lambda x: _garbled(x[0]) if len(x[0]) >= 20 else 1.0)


def _level_in(bar: pdf_page.Box, r: list) -> bool:
    """The segment reads words inside the bar: white on black, as in the heading of a table."""
    return bar[1] <= (r[1] + r[3]) / 2 <= bar[3] and bar[0] - 2 <= r[0] and r[2] <= bar[2] + 2


_TYPED_KINDS = (pdf_page.TYPED, pdf_page.LISTED)


def _holds_text(raw: list[list]) -> bool:
    """The page has text of its own: a line that goes on from another, or that ends a sentence. No
    court, printer or exhibit clerk stamps one."""
    return any(
        len(_packed(r[4])) >= pdf_page.LINE_LETTERS
        and (_opens_lower(r[4]) or (_SENTENCE_END.search(r[4]) and not ends_in_abbreviation(r[4])))
        for r in raw
    )


def _over(r: list, box: pdf_page.Box, turn: Turn) -> bool:
    """The segment's middle stands over the picture."""
    height = turn.size[1]
    return _inside(((r[0] + r[2]) / 2, height - (r[1] + r[3]) / 2), box)


def _type_in(
    read: _Read,
    page: pdfium.PdfPage,
    turn: Turn,
    over: list[pdf_page.Typed],
    cuts: list[pdf_page.Box],
    held: list[list] | None,
    number: int,
) -> None:
    """Put the words typed into the page's fields, and those typed over it, where they are printed
    among its lines. The words of a stamp and of a signature stay out of them. `held`: the segments
    the page had before; None when nothing is drawn over it."""
    laid, slanted = [], []
    if held is not None:
        laid, _, slanted, _ = _segments(page, turn, [x.box for x in over], cuts)
        slanted = list((Counter(slanted) - Counter(read.across)).elements())
    # what the page held before stands in its content first, and once each
    own = Counter((round(r[0], 1), round(r[1], 1), _packed(r[4])) for r in held or ())
    new = []
    for r in laid:
        key = (round(r[0], 1), round(r[1], 1), _packed(r[4]))
        if own[key] > 0:
            own[key] -= 1
        else:
            new.append(r)
    typed: list[list] = []
    for x in over:
        box = turn.box(*x.box)
        words = [r for r in new if _over(r, box, turn)]
        new = [r for r in new if not any(r is w for w in words)]
        if x.kind in (pdf_page.TYPED, pdf_page.LISTED):
            lines = _field_lines(words, x.value, box, turn.size[1])
            high = turn.size[1]
            one = (
                len({round(r[8] or r[3]) for r in lines}) == 1
            )  # its box tells which line it is on
            typed += [
                [*r[:10], TYPED_IN, (high - box[3], high - box[1]) if one else (r[1], r[3])]
                for r in lines
            ]
            continue
        text = " ".join(r[4].strip() for r in words) or x.value
        if not text and x.kind == pdf_page.STAMP and slanted:  # stamps are often set at an angle
            text, slanted = " ".join(slanted), []
        read.not_read.append(NotRead(number, x.kind, _one_line(text)))
    read.raw = _among(read.raw, typed)
    read.typed = tuple(typed)


def _on_a_line_again(raw: list[list], k: int, *, above: bool = False) -> list[list]:
    """The segments on the line of segment `k` that the file drew before it, when it drew a line
    under them (or one `above` them) in between; else none."""
    r = raw[k]
    row = [j for j in range(k) if _level((r[1], r[3]), (raw[j][1], raw[j][3]))]
    if above:
        if not row or not any(b[3] < r[1] - 2 for b in raw[row[-1] + 1 : k]):
            return []
    elif not row or not any(b[1] > r[3] + 2 for b in raw[row[0] + 1 : k]):
        return []
    return [raw[j] for j in row]


def _in_pieces(raw: list[list]) -> list[list[int]]:
    """The segments that follow each other on one line as one piece: a browser draws every word of
    a justified line by itself."""
    out: list[list[int]] = []
    for k, r in enumerate(raw):
        last = raw[k - 1] if out else None
        if (
            last is not None
            and _level((r[1], r[3]), (last[1], last[3]))
            and (-2 <= r[0] - last[2] <= 0.9 * (r[5] or r[3] - r[1]))
        ):
            out[-1].append(k)
        else:
            out.append([k])
    return out


def _one_piece(raw: list[list], at: list[int]) -> list:
    first = raw[at[0]]
    return [
        first[0],
        min(raw[k][1] for k in at),
        max(raw[k][2] for k in at),
        max(raw[k][3] for k in at),
        " ".join(raw[k][4].strip() for k in at),
        *first[5:],
    ]


def _drawn_late(raw: list[list], size: tuple[float, float]) -> list[pdf_page.Box]:
    """The places, from the page's foot, of the short words drawn on a line after a line under
    it."""
    wide, high = size
    lines = [_one_piece(raw, at) for at in _in_pieces(raw)]
    return [
        (r[0], high - r[3], r[2], high - r[1])
        for k, r in enumerate(lines)
        if r[2] - r[0] <= wide / 2 and _on_a_line_again(lines, k)
    ]


def _into_blanks(raw: list[list], size: tuple[float, float]) -> list[list]:
    """A form whose fields were made part of the page, and a page with a word put in later, hold
    those words after all the others, where 'did not' would say nothing of the blank it fills. The
    words that end the page's content go to their places among its lines when each stands in a
    blank of a line, or most of them do, or right after its words."""
    wide, high = size
    held = _in_pieces(raw)
    lines = [_one_piece(raw, at) for at in held]
    start = None
    fills: dict[int, bool] = {}  # a piece -> it stands between two pieces of a line
    for k, r in enumerate(lines):
        row = _on_a_line_again(lines, k) if r[2] - r[0] <= wide / 2 else []
        last = not row and r[2] - r[0] <= wide / 2
        if last:  # a blank of the page's last line, with no line drawn under it
            row = _on_a_line_again(lines, k, above=True)
        if any(min(r[2], a[2]) - max(r[0], a[0]) > 0.3 * (r[2] - r[0]) for a in row):
            continue  # it is printed over words
        if not any(c.isalnum() for a in row for c in a[4]):
            continue
        tall = r[5] or r[3] - r[1]
        left = max((a for a in row if a[0] < r[0]), key=lambda a: a[2], default=None)
        if last and (left is None or not any(a[0] > r[0] for a in row)):
            continue
        if left is None:
            # the blank opens the line: '________, and did not return it'
            after = min(row, key=lambda a: a[0])
            words = after[4].lstrip()
            if _BARE_NUMBER.match(r[4]):
                continue  # the number of a line, in the margin
            if sum(abs(a[0] - after[0]) <= 3 for a in lines) >= 3:
                continue  # the line starts where the others do: no blank opens it
            if (words[:1] in tuple(",;.)") or _opens_lower(words)) and (
                after[0] - r[2] <= 10 * tall and r[2] - r[0] <= wide / 3
            ):
                fills[k] = True
                start = k if start is None else start
            continue
        if _BARE_NUMBER.match(left[4]) and sum(abs(a[0] - r[0]) <= 3 for a in lines) >= 3:
            continue  # a line of the text, beside its number in the margin
        gap = r[0] - left[2]
        between = any(a[0] > r[0] for a in row) and gap <= 6 * tall
        labelled = re.search(r"(?:[:$#_]|\bNo\.)\s*$", left[4]) and gap <= wide / 3
        # a line of a column that goes on in the next line fills no blank
        under = lines[k + 1] if k + 1 < len(lines) else None
        column = under is not None and (
            abs(under[0] - r[0]) <= 3 and 0 < under[1] - r[1] <= 2.2 * tall
        )
        if between or labelled or (
            gap <= 2 * tall and r[2] - r[0] <= wide / 4 and not column
        ):  # fmt: skip
            fills[k] = between
            start = k if start is None else start
    if start is None:
        return raw
    edge = EDGE_FRAC / 2 * high
    tail = [k for k in range(start, len(lines)) if edge < lines[k][1] and lines[k][3] < high - edge]
    if 2 * sum(k in fills for k in tail) > len(tail):
        moved = set(tail)
    else:
        moved = {k for k, between in fills.items() if between}
    if not moved:
        return raw
    at = {j for k in moved for j in held[k]}
    late = [[*raw[k][:7], False, *raw[k][8:10], MOVED] for k in sorted(at)]
    return _among([r for k, r in enumerate(raw) if k not in at], late)


_VERSUS = re.compile(r"v\.?|vs\.?|-?against-?", re.IGNORECASE)
_CAPTION_SIGNS = (")", "§", ":", "|", "}", "*")
_CARET = ("^", "\u2038", "\u2041")


def _put_in(page: pdfium.PdfPage, raw: list[list], turn: Turn) -> list[list]:
    """The words written over a line at a caret, in the line: 'did' ^ 'see' with 'not' above."""
    for mark in [r for r in raw if r[4].strip() in _CARET]:
        x = (mark[0] + mark[2]) / 2
        line = next(
            (r for r in raw if r is not mark and r[0] < x < r[2] and r[1] < mark[3]
             and mark[1] < r[3] + 0.5 * (r[3] - r[1])), None,
        )  # fmt: skip
        if line is None:
            continue
        over = [
            r
            for r in raw
            if r is not line
            and r is not mark
            and r[0] - 15 <= x <= r[2] + 15
            and r[2] - r[0] < 0.5 * (line[2] - line[0])
            and 0 <= line[3] - r[3] <= 2 * (line[3] - line[1])
            and r[1] < line[1]
        ]
        if len(over) != 1:
            continue
        with pdf_page.held_upright(page, turn):
            tp = _text_page(page)
            try:
                at = [turn.box(*tp.get_charbox(n)) for n in range(tp.count_chars())]
                foot, top = turn.size[1] - line[3], turn.size[1] - line[1]
                left = "".join(
                    tp.get_text_range(n, 1)
                    for n, b in enumerate(at)
                    if line[0] - 1 <= b[0]
                    and b[2] <= x + 1
                    and foot - 2 <= b[1]
                    and b[3] <= top + 2
                )
            finally:
                tp.close()
        n, before = len(_packed(left)), 0
        cut = 0
        while cut < len(line[4]) and before < n:
            before += not line[4][cut].isspace()
            cut += 1
        if cut >= len(line[4]):
            continue
        a, b = line[4][:cut].rstrip(), line[4][cut:].lstrip()
        if not a or not b or not (line[4][cut - 1].isspace() or line[4][cut].isspace()):
            continue
        whole = [*line[:4], f"{a} {over[0][4].strip()} {b}", *line[5:]]
        raw = [whole if r is line else r for r in raw if r is not mark and r is not over[0]]
    return raw


def _by_cells(raw: list[list], drawn: scan_page.Drawn, size: tuple[float, float]) -> list[list]:
    """The words of each cell of a form or a table together, where the file holds all the printed
    labels first and then what was filled in, or the lines of a row's cells one across the other
    ('Signed the rental agreement on' / 'Two scales and a ledger')."""
    raw = _caption_halves(_under_labels(raw))
    cells: dict[tuple, list[int]] = {}
    for k, r in enumerate(raw):
        cell = drawn.cell(tuple(r[:4]))  # type: ignore[arg-type]
        if cell is not None and cell[2] - cell[0] < size[1] / 3:
            cells.setdefault(cell, []).append(k)
    split = [at for at in cells.values() if at[-1] - at[0] >= len(at)]
    if len(cells) >= 3 and len(split) >= 2:
        held = {k for at in cells.values() for k in at}
        inside: list[list] = []
        for c in sorted(cells, key=lambda c: (round(c[0] / 4), c[1])):
            lines: list[list[list]] = []
            for r in sorted((raw[k] for k in cells[c]), key=lambda r: r[1] + r[3]):
                if lines and _level((r[1], r[3]), (lines[-1][0][1], lines[-1][0][3])):
                    lines[-1].append(r)
                else:
                    lines.append([r])
            inside += [r for ln in lines for r in sorted(ln, key=lambda r: r[0])]
        first = min(held)
        rest = [r for k, r in enumerate(raw) if k > first and k not in held]
        return [*raw[:first], *inside, *rest]
    at = _in_pieces(raw)
    lines = [_one_piece(raw, x) for x in at]
    where = {id(line): x for line, x in zip(lines, at, strict=True)}
    order = scan_page.cells_apart(lines, _sentence_goes_on)
    return [raw[k] for line in order for k in where[id(line)]]


def _caption_halves(raw: list[list]) -> list[list]:
    """A court caption parted by a column of ')': the parties, then what stands beside them, not
    'GEORGIA, ) AFFIDAVIT FOR SEARCH'."""
    signs = [k for k, r in enumerate(raw) if r[4].strip() in _CAPTION_SIGNS]
    k = 0
    while k < len(signs):
        end, last = k, raw[signs[k]]
        while (
            end + 1 < len(signs)
            and abs(raw[signs[end + 1]][0] - last[0]) <= 2
            and 0 < raw[signs[end + 1]][1] - last[1] <= 40
        ):
            end += 1
            last = raw[signs[end]]
        first = raw[signs[k]]
        inside = [
            j
            for j, r in enumerate(raw)
            if first[1] - 4 <= r[1] and r[3] <= last[3] + 4 and not _BARE_NUMBER.match(r[4])
        ]
        rows = end - k + 1
        k = end + 1
        if rows < 3 or inside[-1] - inside[0] + 1 != len(inside):
            continue
        right = [j for j in inside if raw[j][0] > first[2]]
        left = [j for j in inside if raw[j][0] <= first[2]]
        left.sort(key=lambda j: (round(raw[j][8] or raw[j][3]), raw[j][0]))  # each ')' on its line
        if len(right) >= 2 and len(left) >= rows + 2:
            raw = [*raw[: inside[0]], *(raw[j] for j in [*left, *right]), *raw[inside[-1] + 1 :]]
    for k, versus in enumerate(raw):
        if not _VERSUS.fullmatch(versus[4].strip()):
            continue
        near = range(max(k - 14, 0), min(k + 15, len(raw)))
        starts = [
            raw[j][0]
            for j in near
            if raw[j][0] > versus[2] + 60 and raw[j][4].strip() not in _CAPTION_SIGNS
        ]
        at = next((x for x in starts if sum(abs(x - y) <= 3 for y in starts) >= 3), None)
        if at is None:
            continue
        side = lambda r, at=at: (  # noqa: E731
            1 if abs(r[0] - at) <= 3 else 0 if r[2] <= at - scan_page.GUTTER else None
        )
        i = j = k
        while i > 0 and side(raw[i - 1]) is not None and 0 <= raw[i][1] - raw[i - 1][1] <= 40:
            i -= 1
        while (
            j + 1 < len(raw)
            and side(raw[j + 1]) is not None
            and -4 <= raw[j + 1][1] - raw[j][1] <= 40
        ):
            j += 1
        rows = raw[i : j + 1]
        lefts, rights = ([r for r in rows if side(r) == x] for x in (0, 1))
        if len(rights) >= 3 and len(lefts) >= 3 and rights[-1][1] > versus[1] - 4:
            raw = [*raw[:i], *lefts, *rights, *raw[j + 1 :]]
    return raw


def _under_labels(raw: list[list]) -> list[list]:
    """Small labels that the file holds one after the other, and then the words under each: each
    label followed by its words."""
    out = list(raw)
    k = 0
    while k < len(out) - 3:
        pairs: dict[int, int] = {}  # a label -> what stands under it
        m = k + 1
        while m < len(out) and out[m][5] and out[k][5] and abs(out[m][5] - out[k][5]) < 0.2:
            m += 1
        for j in range(m, min(m + (m - k), len(out))):
            r = out[j]
            label = next(
                (
                    i
                    for i in range(k, m)
                    if i not in pairs
                    and abs(out[i][0] - r[0]) <= 3
                    and -1 <= r[1] - out[i][3] <= 0.9 * (r[3] - r[1])
                ),
                None,
            )
            if label is None or not r[5] or out[label][5] >= NOTE_SIZE_RATIO * r[5]:
                break
            pairs[label] = j
        if len(pairs) >= 3 and len(pairs) >= 0.7 * (m - k) and out[m][1] < out[m - 1][1]:
            both = [[i, pairs[i]] if i in pairs else [i] for i in range(k, m)]
            held = {j for b in both for j in b}
            new = [out[j] for b in both for j in b]
            out = [*out[:k], *new, *(r for j, r in enumerate(out) if j >= k and j not in held)]
            k += len(new)
        else:
            k = m
    return out


def _in_reading_order(raw: list[list], size: tuple[float, float]) -> list[list]:
    """The segments as a reader takes them, where the file holds a page's paragraphs out of order
    or its two columns line by line: a page changed in an editor, or put together from its lines.
    A page in order stays as it is."""
    raw = _columns_apart(raw, size)
    edge = EDGE_FRAC * size[1]
    blocks: list[list[int]] = []  # lines that follow each other down the page
    for k, r in enumerate(raw):
        last = raw[blocks[-1][-1]] if blocks else None
        if last is not None and _level((r[1], r[3]), (last[1], last[3])) and r[0] > last[0]:
            blocks[-1].append(k)
        elif (
            last is not None
            and 0 < r[1] - last[1] <= 3 * max(last[3] - last[1], r[3] - r[1])
            and any(_share(r, raw[j]) for j in blocks[-1][-3:])
        ):
            blocks[-1].append(k)
        else:
            blocks.append([k])
    boxes = [
        (
            min(raw[k][0] for k in b),
            min(raw[k][1] for k in b),
            max(raw[k][2] for k in b),
            max(raw[k][3] for k in b),
        )
        for b in blocks
    ]
    text = [  # not a header, a footer, a page number or a cell of a table
        box[3] > edge
        and box[1] < size[1] - edge
        and max(len(raw[k][4].split()) for k in b) >= 6
        and max(raw[k][2] - raw[k][0] for k in b) >= 0.3 * size[0]
        for b, box in zip(blocks, boxes, strict=True)
    ]

    # a message of one word, drawn before the text over it
    inside = [
        box[3] > edge and box[1] < size[1] - edge and any(_wordy(raw[k][4]) for k in b)
        for b, box in zip(blocks, boxes, strict=True)
    ]

    def before(a: pdf_page.Box, b: pdf_page.Box) -> bool:
        """`a` is read first: it stands over `b`, or is the column left of it."""
        if _share(a, b):
            return a[3] <= b[1] + 0.3 * min(a[3] - a[1], b[3] - b[1], 12) and a[1] < b[1]
        return a[2] <= b[0] and min(a[3], b[3]) - max(a[1], b[1]) > 40

    n = len(blocks)
    if n > 400 or not any(
        text[j] and inside[i] and before(boxes[j], boxes[i]) for j in range(n) for i in range(j)
    ):
        return raw
    left = [i for i in range(n)]
    order: list[int] = []
    while left:
        free = [i for i in left if not any(j != i and before(boxes[j], boxes[i]) for j in left)]
        if not free:
            return raw
        # the block right under the last one, before one that stands elsewhere
        last = boxes[order[-1]] if order else None
        under = [i for i in free if last and _share(boxes[i], last) and boxes[i][1] >= last[1]]
        nxt = min(under or free, key=lambda i: (boxes[i][1], i) if under else (i, 0))
        over = [j for j in free if text[j] and boxes[j][3] <= boxes[nxt][1] + 2]
        if over and not text[nxt] and not _share(boxes[nxt], last or boxes[nxt]):
            nxt = min(over, key=lambda j: boxes[j][1])
        elif over and not text[nxt] and last is None:
            nxt = min(over, key=lambda j: boxes[j][1])
        # the messages of a chat stand left and right in turn, in the order they were written
        after = order[-1] + 1 if order else n
        if after in free and not text[after] and not text[after - 1] and last:
            if boxes[after][1] >= last[3] - 2:
                nxt = after
        order.append(nxt)
        left.remove(nxt)
    return [raw[k] for i in order for k in blocks[i]]


def _wordy(text: str) -> bool:
    return sum(c.isalpha() for c in text) >= 2


def _share(a: Sequence, b: Sequence) -> bool:
    """Two boxes stand one over the other, for a good part of the narrower."""
    return min(a[2], b[2]) - max(a[0], b[0]) > 0.3 * min(a[2] - a[0], b[2] - b[0])


def _columns_apart(raw: list[list], size: tuple[float, float]) -> list[list]:
    """Two columns of running text whose lines the file holds side by side, a line of the left one
    and then one of the right: all of the left column, then the right one."""
    pairs = [
        k
        for k, (a, b) in enumerate(zip(raw, raw[1:], strict=False))
        if _level((a[1], a[3]), (b[1], b[3])) and b[0] - a[2] > 6
    ]
    if len(pairs) < 8:
        return raw
    # the blank that most of the pairs have between them
    starts = Counter(round(raw[k + 1][0]) for k in pairs)
    at = max(starts, key=lambda x: sum(starts[x + d] for d in (-1, 0, 1)))
    rows = [k for k in pairs if abs(raw[k + 1][0] - at) <= 2]
    ends = max(raw[k][2] for k in rows)
    if len(rows) < 8 or ends > at - 6 or not 0.35 <= at / size[0] <= 0.65:
        return raw
    top, foot = min(raw[k][1] for k in rows) - 2, max(raw[k][3] for k in rows) + 2
    body = [k for k, r in enumerate(raw) if top <= r[1] and r[3] <= foot]
    # the last lines of the longer column stand below the last pair
    while True:
        more = [
            k
            for k, r in enumerate(raw)
            if k not in body
            and foot - 2 < r[1] <= foot + 2 * (r[3] - r[1])
            and (r[2] <= ends + 2 or r[0] >= at - 2)
        ]
        if not more:
            break
        body += more
        foot = max(raw[k][3] for k in more) + 2
    sides: list[list[int]] = [[], []]
    for k in sorted(body):
        r = raw[k]
        if r[0] < at - 2 and r[2] > ends + 2:
            return raw  # a line that runs across both
        sides[r[0] >= at - 2].append(k)
    if not all(_runs_on_down([raw[k] for k in side]) for side in sides):
        return raw
    first = min(body)
    held = set(body)
    over = [k for k in range(first) if k not in held]
    rest = [k for k in range(first, len(raw)) if k not in held]
    return [raw[k] for k in (*over, *sides[0], *sides[1], *rest)]


def _runs_on_down(lines: list[list]) -> bool:
    """The lines are running text: a good part of them go on from the line above, some of them at
    a small word."""
    pairs = [(a[4].strip(), b[4].strip()) for a, b in zip(lines, lines[1:], strict=False)]
    goes_on = [(a, b) for a, b in pairs if a and b and not _terminal(a) and _opens_lower(b)]
    small = sum(bool(_SMALL_END.search(a) or _SMALL_START.match(b)) for a, b in goes_on)
    return small >= 3 and len(goes_on) >= 0.3 * len(pairs)


def _field_lines(words: list[list], value: str, box: pdf_page.Box, height: float) -> list[list]:
    """The segments of one field: as it is drawn, unless the file keeps more words for it than it
    draws (a field too small for them) or draws none. A field of one line whose letters are drawn
    in boxes of their own reads as the word it is."""
    drawn, kept = "".join(_packed(r[4]) for r in words), _packed(value)
    if drawn and (not kept or not (kept.startswith(drawn) or drawn in kept)):
        return words  # a date or a sum is drawn in a form of its own
    one_line = words and all(_same_baseline(words[0], r) or words[0] is r for r in words)
    if drawn == kept and not one_line:
        return words
    if drawn == kept:
        first = words[0]
        across = [min(r[0] for r in words), min(r[1] for r in words)]
        across += [max(r[2] for r in words), max(r[3] for r in words)]
        return [[*across, _one_line(value).strip(), first[5], first[6], False, *first[8:]]]
    lines = [ln.strip() for ln in value.split("\n")]
    left, bottom, right, top = box
    pitch = min((top - bottom) / max(len(lines), 1), 14.0)
    out = []
    for k, ln in enumerate(lines):
        if ln:
            foot = height - top + (k + 1) * pitch
            wide = min(right, left + 5.5 * len(ln))
            out.append(
                [left, foot - 0.8 * pitch, wide, foot, ln, None, False, False, None, None, ""]
            )
    return out


def _among(raw: list[list], typed: list[list]) -> list[list]:
    """The typed segments put among the page's own: after the words left of them on their line, or
    before those to their right, or under the nearest line above. A field far from the words left of
    it, right under a label of its own, can be part of another column (_label_of)."""
    out = list(raw)
    for t in sorted(typed, key=lambda r: (r[1], r[0])):
        field_ = t[10:11] == [TYPED_IN]
        high = t[11] if field_ else (t[1], t[3])
        level = [
            k
            for k, r in enumerate(out)
            if _level(high, (r[1], r[3])) and (r[3] - r[1]) <= 2.5 * max(t[3] - t[1], 1.0)
        ]
        # the line it stands on, where its box reaches into two
        best = max(level, key=lambda k: _shared(high, out[k]) - abs(t[3] - out[k][3]), default=None)
        row = []
        if best is not None:
            line = out[best]
            row = [k for k in level if _level((line[1], line[3]), (out[k][1], out[k][3]))]
        left = [k for k in row if out[k][0] <= t[0]]
        above = [k for k, r in enumerate(out) if r[3] <= (t[1] + t[3]) / 2]
        beside = max(left, key=lambda k: (out[k][0], k)) if left else None
        low = max((out[k] for k in above), key=lambda r: r[3]) if above else None
        by = beside if beside is not None else out.index(low) if low is not None else None
        label = None
        if by is not None and not any(out[k][0] > t[0] for k in row):
            label = _label_of(t, out[by], [out[k] for k in above], field_)
        if label is not None:
            at = next(k for k in above if out[k] is label) + 1
        elif beside is not None:
            at = beside + 1
        elif row:
            at = min(row, key=lambda k: (out[k][0], k))
        elif low is not None:
            at = max(k for k in above if out[k][3] >= (low[1] + low[3]) / 2) + 1
        else:
            at = 0
        if t[10:11] in ([TYPED_IN], [MOVED]) and row and label is None:
            # it is read on the line, however high it is set
            line = out[row[0]]
            t[1], t[3], t[8] = line[1], line[3], line[8] if len(line) > 8 else None
        out.insert(at, t)
    return out


def _shared(high: tuple[float, float], r: list) -> float:
    return min(high[1], r[3]) - max(high[0], r[1])


def _label_of(t: list, by: list, above: list[list], field_: bool) -> list | None:
    """The label right above a field in a column right of the words `by`: 'DATE OF THIS REPORT'
    over a date, beside a paragraph. The head of a table's column is none: a value belongs to its
    row, which opens with a word or two under a head of its own."""
    tall = t[3] - t[1]
    if not field_ or t[0] - by[2] <= 3 * tall:
        return None
    labels = [
        r
        for r in above
        if min(r[2], t[2]) > max(r[0], t[0])
        and r[0] > by[2]
        and t[1] - r[3] <= 3 * tall
        and r[10:11] != [TYPED_IN]
    ]
    if not labels:
        return None
    label = max(labels, key=lambda r: r[3])
    headed = any(
        _level((r[1], r[3]), (label[1], label[3])) and min(r[2], by[2]) > max(r[0], by[0])
        for r in above
    )
    return None if headed and len(by[4].split()) < 5 else label


def extract_pages(
    pdf: pdfium.PdfDocument, ocr: Tesseract
) -> tuple[tuple[PageText, ...], list[_Read]]:
    """Each page's text, and what else was seen on it. A scan that cannot be read here is named in
    `not_read`; when no page can be read at all, the import stops."""
    seen: list[_Read] = []
    scans: list[tuple[int, str]] = []
    for i in range(len(pdf)):
        try:
            read, why = _read_page(pdf, i, ocr)
        except pdfium.PdfiumError as e:
            raise GovDocIngestError(
                f"page {i + 1} of this PDF is damaged and cannot be read. Ask for a sound copy of "
                f"the document. (Detail: {e})"
            ) from e
        seen.append(read)
        if why is not None:
            scans.append((i + 1, why))
    unread = {n for n, _ in scans}
    if scans and not any(
        r.typed or (n not in unread and _off_the_edge(r.raw, r.size))
        for n, r in enumerate(seen, start=1)
    ):
        raise OcrUnavailableError(
            f"page {scans[0][0]} of this PDF is a scan, with no text to read, and this "
            "computer has no text recognition for scans. Ask for a text PDF of the "
            "document, or install Tesseract with its English language data and import "
            f"it again. (Detail: {scans[0][1]}.)"
            if any(x.what == pdf_page.SCAN for r in seen for x in r.not_read)
            else f"page {scans[0][0]} of this PDF is a scan, and text recognition failed on it. "
            f"Ask for a text PDF of the document. (Detail: {scans[0][1]}.)"
        )
    parted = _line_numbers_apart([r.raw for r in seen])
    read = [
        (raw, r.ocr, *r.size, r.rules, numbered)
        for r, (raw, numbered) in zip(seen, parted, strict=True)
    ]
    pages = [
        _build_page(i, height, raw, scanned, width, rules, numbered=numbered)
        for i, (raw, scanned, width, height, rules, numbered) in enumerate(read, start=1)
    ]
    # A page's footnotes, and with them its marks, are found for certain only once the document's
    # headers and footers are known: one in reach of the text hides where the notes end.
    furniture = find_furniture(tuple(pages))
    margins = [
        frozenset((ln.y0, ln.text) for k, ln in enumerate(p.lines) if (p.page, k) in furniture)
        for p in pages
    ]
    size = _text_size(raw for raw, *_ in read)
    for i, (raw, scanned, width, height, rules, numbered) in enumerate(read):
        pages[i] = _build_page(
            *(i + 1, height, raw, scanned, width, rules, margins[i]),
            text_size=size,
            numbered=numbered,
        )
    for i, far in _far_marks(pages, margins).items():
        raw, scanned, width, height, rules, numbered = read[i]
        pages[i] = _build_page(
            *(i + 1, height, raw, scanned, width, rules, margins[i], far, size, numbered)
        )
    for i, mark in _counted(pages, margins).items():
        pages[i] = replace(pages[i], counted=frozenset({mark}))
    return tuple(pages), seen


_Numbered = tuple[list[list], frozenset[tuple[float, str]]]  # segments, and the lines' numbers


def _line_numbers_apart(pages: list[list[list]]) -> list[_Numbered]:
    """Pleading paper, a transcript and a word processor number the lines down the left edge, and
    many files print each number with its line ('6  text messages about the money'), where it would
    read as a number of the sentence. The numbers are taken off the lines and put after the text,
    each a line of its own. A call log or a list numbers its rows too, so some page must show
    running text beside the numbers, or numbers with nothing beside them, or two pages the same
    numbers at the same heights beside lines that are no rows of a table (_transcript)."""
    fives = _every_fifth(pages)
    if any(fives):
        return [_numbers_last(raw, at) for raw, at in zip(pages, fives, strict=True)]
    runs = [_number_column(raw) for raw in pages]
    evens = [_transcript(run, raw) for run, raw in zip(runs, pages, strict=True)]
    texts = [
        _beside_text(run, raw)
        or (even and _asks(run, raw))
        or (
            even
            and any(
                j != k and len(r) > 2 and r[0].n == 1 and _same_paper(r, run)
                for j, r in enumerate(runs)
            )
        )
        for k, (run, raw, even) in enumerate(zip(runs, pages, evens, strict=True))
    ]
    papers = [
        (run, _text_edge(run, pages[k]))
        for k, (run, on) in enumerate(zip(runs, texts, strict=True))
        if on and len(run) >= LINE_NUMBER_RUN
    ]
    if not papers and any(sheets := [_side_by_side_counts(raw) for raw in pages]):
        return [_numbers_last(raw, at) for raw, at in zip(pages, sheets, strict=True)]
    out: list[_Numbered] = []
    due = 1
    scanned = _scanned_numbers(pages)
    for run, raw, on, in_scan in zip(runs, pages, texts, scanned, strict=True):
        same = [p for p in papers if run and abs(run[0].x0 - p[0][0].x0) <= SAME_COLUMN_PT]
        edge = _text_edge(run, raw)
        if in_scan:
            out.append(_numbers_last(raw, in_scan))
            continue
        # each page must show it: by its text, by a count that goes on from the page before, by
        # numbers at the very heights where the paper has them, or by both margins, that of the
        # numbers and that of the text. An exhibit bound in has none
        if not same or not (
            on
            or (due > 3 and due <= run[0].n <= due + 2)
            or any(_same_paper(run, p) for p, _ in same)
            or (edge is not None and any(at and abs(edge - at) <= 1 for _, at in same))
        ):
            out.append((raw, frozenset()))
            continue
        due = run[-1].n + 1
        numbers, text = [], list(raw)
        for x in run:
            r = raw[x.at]
            if x.rest is None:
                text[x.at] = None  # type: ignore[call-overload]
                numbers.append(r)
                continue
            digits = r[4].split(None, 1)[0]
            text[x.at] = [x.rest, *r[1:4], r[4].split(None, 1)[1], *r[5:7], False, *r[8:]]
            wide = min(x.rest - 1, r[0] + 0.6 * len(digits) * (r[3] - r[1]))
            numbers.append([r[0], r[1], wide, r[3], digits, *r[5:7], False, *r[8:]])
        kept = [r for r in text if r is not None]
        out.append(([*kept, *numbers], frozenset((r[1], r[4]) for r in numbers)))
    return out


def _side_by_side_counts(raw: list[list]) -> set[int]:
    """The line numbers of a sheet with two pages of a transcript or more on it: each page counts
    its lines from 1, at even steps, right before the words of the line."""
    runs: list[list[int]] = []
    for k, r in enumerate(raw[:-1]):
        beside = raw[k + 1]
        if not r[4].strip().isdecimal() or not (
            _level((r[1], r[3]), (beside[1], beside[3])) and 0 < beside[0] - r[2] <= 40
        ):
            continue
        n = int(r[4])
        if n == 1:
            runs.append([k])
        elif runs and n == len(runs[-1]) + 1 and abs(r[0] - raw[runs[-1][0]][0]) <= SAME_COLUMN_PT:
            runs[-1].append(k)
    whole = []
    for run in runs:
        steps = [raw[b][3] - raw[a][3] for a, b in zip(run, run[1:], strict=False)]
        if len(run) >= LINE_NUMBER_RUN and max(steps) - min(steps) <= 2 * GRID_PT:
            whole.append(run)
    lines = [raw[k + 1][4] for run in whole for k in run]
    asked, said = (sum(bool(re.match(rf"{c}[.:]?\s", ln)) for ln in lines) for c in "QA")
    if len(whole) < 2 or min(asked, said) < 2:
        return set()
    return {k for run in whole for k in run}


def _numbers_last(raw: list[list], at: set[int]) -> _Numbered:
    """The page with the line numbers that stand alone at `at` put after its text."""
    numbers = [raw[k] for k in sorted(at)]
    kept = [r for k, r in enumerate(raw) if k not in at]
    return [*kept, *numbers], frozenset((r[1], r[4]) for r in numbers)


def _asks(run: list[_LineNumber], raw: list[list]) -> bool:
    """The numbers count the lines of questions and answers."""
    lines = []
    for x in run:
        beside = [raw[x.at][4].split(None, 1)[1]] if x.rest is not None else []
        beside += [r[4] for r in raw if r is not raw[x.at] and r[1] <= x.y <= r[3]]
        lines.append(" ".join(beside).strip())
    asked, said = (sum(bool(re.match(rf"{c}[.:]?\s", ln)) for ln in lines) for c in "QA")
    return asked >= 2 and said >= 2


def _transcript(run: list[_LineNumber], raw: list[list]) -> bool:
    """The numbers count from 1 at even steps down the page, beside lines that are not parted in
    columns: a transcript's questions and answers, few of which run on."""
    if len(run) < LINE_NUMBER_RUN or run[0].n != 1:
        return False
    steps = [b.y - a.y for a, b in zip(run, run[1:], strict=False)]
    if max(steps) - min(steps) > 2 * GRID_PT or run[-1].n != len(run):
        return False
    numbers = {x.at for x in run}
    parted = ended = 0
    for x in run:
        row = sorted(
            (r for i, r in enumerate(raw) if i not in numbers and r[1] <= x.y <= r[3]),
            key=lambda r: r[0],
        )
        # the name of the one who speaks, set left of the words, parts them once
        blanks = [b[0] - a[2] for a, b in zip(row, row[1:], strict=False)]
        named = bool(row) and row[0][4].rstrip().endswith(":")
        words = [x.rest and raw[x.at][4].split(None, 1)[1], *(r[4] for r in row)]
        wide = sum(len(re.findall(r"[^\s.?!:] {2,}\S", w)) for w in words if w)
        parted += sum(gap > 10 for gap in blanks) + wide > named
        ended += bool((words[-1] or "").rstrip()[-1:] in tuple(".?!"))
    return 5 * parted <= len(run) <= 5 * ended


def _margin(raw: list[list]) -> list[int]:
    """The segments that stand left of all the page's lines of text."""
    text = [r for r in raw if len(r[4].split()) >= 5]
    left = min((r[0] for r in text), default=0.0)
    return [
        k for k, r in enumerate(raw) if r[2] <= left - 4 and r[2] - r[0] <= 24 and r not in text
    ]


def _every_fifth(pages: list[list[list]]) -> list[set[int]]:
    """The numbers 5, 10, 15 ... in the margin of a document whose every fifth line is numbered:
    the margin holds no other number, and the steps between them are all as high."""
    found: list[list[tuple[int, float, int]]] = []
    for raw in pages:
        lone = [(k, raw[k]) for k in _margin(raw) if _BARE_NUMBER.match(raw[k][4])]
        found.append([(int(r[4]), (r[1] + r[3]) / 2, k) for k, r in lone])
    every = [x for on_page in found for x in sorted(on_page, key=lambda x: x[1])]
    steps = []
    for on_page in found:
        down = sorted(on_page, key=lambda x: x[1])
        steps += [(b[0] - a[0], b[1] - a[1]) for a, b in zip(down, down[1:], strict=False)]
    follow = all(b[0] in (a[0] + 5, 5) for a, b in zip(every, every[1:], strict=False))
    if (
        len(every) < 3
        or every[0][0] != 5
        or not follow
        or any(n % 5 for n, _, _ in every)
        or not steps
        or any(n != 5 for n, _ in steps)
        or min(high for _, high in steps) < 45
    ):
        return [set() for _ in pages]
    return [{k for _, _, k in on_page} for on_page in found]


def _scanned_numbers(pages: list[list[list]]) -> list[set[int]]:
    """The line numbers in the margins of scans, where text recognition misreads some of them ('u'
    for 11) and takes a few of them for one word ('oO wo nN DBD'): most of what the margin holds is
    numbers that count down it, beside running text or at the same heights as on another page."""
    margins, counts = [], []
    for raw in pages:
        scan = all(len(r) <= 5 or r[10:11] == [TYPED_IN] for r in raw)
        margins.append(sorted(_margin(raw), key=lambda k: raw[k][1]) if scan else [])
        # the longest run of numbers that count up, a misread one now and then among them
        ends: list[list[tuple[int, int]]] = [[]]
        for k in margins[-1]:
            if raw[k][4].isdecimal():
                n = int(raw[k][4])
                before = [e for e in ends if not e or 0 < n - e[-1][0] <= 6]
                ends.append([*max(before, key=len), (n, k)])
        counts.append(max(ends, key=len))
    at = [
        {(n, round((raw[k][1] + raw[k][3]) / 2 / 6)) for n, k in run}
        for raw, run in zip(pages, counts, strict=True)
    ]
    found: list[set[int]] = []
    for i, (raw, margin, run) in enumerate(zip(pages, margins, counts, strict=True)):
        text = [r for k, r in enumerate(raw) if k not in set(margin)]
        again = any(
            j != i
            and len(at[j]) >= 6
            and sum((n, y + d) in at[j] for n, y in at[i] for d in (-1, 0, 1)) >= min(6, len(run))
            for j in range(len(pages))
        )
        if (
            len(run) < (6 if not again else 3 if len(run) < len(margin) else 1)
            or 2 * len(run) < len(margin)
            or not (again or _runs_on_down(text))
        ):
            found.append(set())
            continue
        # what stands more than some lines past the last number is no line number
        first, last = raw[run[0][1]], raw[run[-1][1]]
        if len(run) == 1:
            found.append(set(margin))
            continue
        pitch = (last[1] - first[1]) / (run[-1][0] - run[0][0])
        top, foot = first[1] - run[0][0] * 2 * pitch, last[3] + 12 * pitch
        found.append({k for k in margin if top <= raw[k][1] and raw[k][3] <= foot})
    return found


def _sentence_goes_on(a: str, b: str) -> bool:
    """Line b, under line a, goes on with its sentence: no cell of one word above another."""
    return len(a.split()) >= 3 and not _terminal(a) and _opens_lower(b)


@dataclass(frozen=True)
class _LineNumber:
    at: int  # the segment's index
    n: int
    x0: float
    y: float  # the height of its middle
    rest: float | None  # where the words printed with it start; None when it stands alone


def _number_column(raw: list[list]) -> list[_LineNumber]:
    """The numbers that count down the left edge of a page's text, a few of them missing where a
    scan was misread: '4', '5', '7' with room for the 6."""
    found = []
    for i, r in enumerate(raw):
        m = re.match(r"\s*(\d{1,3})(?=\s|$)", r[4])
        if m is None:
            continue
        rest = r[9] if len(r) > 9 else None
        if rest is None and m.end() != len(r[4].rstrip()):
            continue
        found.append(_LineNumber(i, int(m[1]), r[0], (r[1] + r[3]) / 2, rest))
    if len(found) < 3:
        found.sort(key=lambda x: x.y)
        return found if [x.n - found[0].n for x in found] == list(range(len(found))) else []
    taken = {x.at for x in found}
    edge = min((x.x0 for x in found), default=0.0)
    column = sorted((x for x in found if x.x0 <= edge + SAME_COLUMN_PT), key=lambda x: x.y)
    steps = sorted(b.y - a.y for a, b in zip(column, column[1:], strict=False) if b.n == a.n + 1)
    if not steps:
        return []
    pitch = steps[len(steps) // 2]
    run: list[_LineNumber] = []
    for x in column:
        ahead = x.n - run[-1].n if run else 1
        if ahead == 1 or (1 < ahead <= 3 and abs(x.y - run[-1].y - ahead * pitch) <= 0.3 * pitch):
            run.append(x)
        elif len(run) < 3 and ahead != 1:
            run = [x]  # a number above the column, as in a header
    if len(run) < 3:
        return []
    # nothing else stands in the column or left of it, beside the numbers
    right = max(x.x0 for x in run)
    beside = [
        r
        for i, r in enumerate(raw)
        if i not in taken and run[0].y - pitch / 2 <= (r[1] + r[3]) / 2 <= run[-1].y + pitch / 2
    ]
    return run if all(r[0] > right for r in beside) else []


def _text_edge(run: list[_LineNumber], raw: list[list]) -> float | None:
    """The left edge of the text beside numbers that each stand alone in the page's margin."""
    if not run or any(x.rest is not None for x in run):
        return None
    numbers = {x.at for x in run}
    low, high = run[0].y, run[-1].y
    beside = [r[0] for i, r in enumerate(raw) if i not in numbers and r[1] <= high and r[3] >= low]
    return min(beside, default=None)


def _same_paper(run: list[_LineNumber], paper: list[_LineNumber]) -> bool:
    """Each number of `run` stands where the same number stands on a page of numbered paper."""
    at = {x.n: x.y for x in paper}
    return all(x.n in at and abs(x.y - at[x.n]) <= GRID_PT for x in run if x.n <= paper[-1].n) and (
        run[0].n <= paper[-1].n
    )


# a line of a sentence ends or opens with a small word, a row of a list hardly ever
_SMALL_END = re.compile(rf"\b{pdf_page.SMALL_WORD}$", re.IGNORECASE)
_SMALL_START = re.compile(
    rf"(?!(?:the|an?)\b){pdf_page.SMALL_WORD}\b"
)  # an item can open 'the car of'


def _beside_text(run: list[_LineNumber], raw: list[list]) -> bool:
    """The numbers count the lines of running text: two rows in five or more go on from the row
    above, and three places or more part a sentence at a small word ('was in the / car'). The rows
    of a table and the items of a list each open anew, also where they open in small letters."""
    rows: list[tuple[str, float] | None] = []  # the words beside each number, and their end
    numbers = {x.at for x in run}
    for x in run:
        beside = sorted(
            (r for i, r in enumerate(raw) if i not in numbers and r[1] <= x.y <= r[3]),
            key=lambda r: r[0],
        )
        if x.rest is not None:
            r = raw[x.at]
            beside.insert(0, [x.rest, *r[1:4], r[4].split(None, 1)[1]])
        words = " ".join(r[4].strip() for r in beside)
        rows.append((words, max(r[2] for r in beside)) if words else None)
    right = max((row[1] for row in rows if row), default=0.0)
    left = max((x.x0 for x in run), default=0.0)
    pairs = [(a, b) for a, b in zip(rows, rows[1:], strict=False) if a and b]
    goes_on = [
        (a[0], b[0])
        for a, b in pairs
        if a[1] >= left + 0.8 * (right - left) and not _terminal(a[0]) and _opens_lower(b[0])
    ]
    small = sum(bool(_SMALL_END.search(a) or _SMALL_START.match(b)) for a, b in goes_on)
    return small >= 3 and len(goes_on) >= 0.4 * len(pairs)


def _counted(pages: list[PageText], margins: list[frozenset[tuple[float, str]]]) -> dict[int, str]:
    """Footnotes in small type under a gap whose marks the reader finds nowhere in the text, known
    by the count: 2 where the last footnote was 1, or 1 where the next is 2. Page index -> the
    number the first of them opens with. One that no count bears out may be a table's row or a
    message ('2 more tmrw'), and stays in the text."""
    blocks: list[tuple[int, list[int], bool]] = []  # page index, numbers, known without the count
    for i, p in enumerate(pages):
        body = [ln for ln in p.lines if (ln.y0, ln.text) not in margins[i]]
        text, _ = _in_flow(body, p.height)
        for vouched in (frozenset(), _ANY_NUMBER):
            notes = _footnotes(text, _known_marks(p), p.rules, p.text_size, vouched)[1]
            values = [int(m) for m in _opening_marks(notes) if m.isdecimal()]
            if not values:
                continue
            if vouched and (
                notes[-1][-1].y1 < FOOT_FRAC * p.height
                or values != list(range(values[0], values[0] + len(notes)))
            ):
                continue
            blocks.append((i, values, not vouched))
            break
    found: dict[int, str] = {}
    last: int | None = None
    for k, (i, values, known) in enumerate(blocks):
        following = blocks[k + 1][1][0] if k + 1 < len(blocks) else None
        if known or values[0] == (last or 0) + 1 and (last or following == values[-1] + 1):
            last = values[-1]
            if not known:
                found[i] = str(values[0])
    return found


def _far_marks(
    pages: list[PageText], margins: list[frozenset[tuple[float, str]]]
) -> dict[int, frozenset[int]]:
    """The raised numbers still in the text that are marks of a footnote on the page before or
    after, as a typesetter puts a note that does not fit under its mark: page index -> segments.
    A footnote there must open with the number, and have no mark on its own page; and the number
    must be the next one due where the document's marks count 1, 2, 3 ... in reading order. After
    a value it also must be the only raised number of its kind on these pages."""
    if not any(p.raised for p in pages):
        return {}
    own = [frozenset(m for mark in p.marks for m in _marks_in(mark)) for p in pages]
    notes = [
        frozenset(
            _opening_marks(
                _page_notes(list(p.lines), p.height, own[i], p.rules, margins[i], p.text_size)
            )
        )
        for i, p in enumerate(pages)
    ]
    # every mark in reading order: a number left out already, or a raised one that could be a mark
    order: list[tuple[int, RaisedNumber | None, list[int]]] = []
    for i, p in enumerate(pages):
        # '2,*' holds a symbol, which no count of numbers has
        kept = [n for n in p.raised if n.in_body and all(m.isdecimal() for m in _marks_in(n.text))]
        for at in range(len(p.marks) + 1):
            order += [(i, n, [int(m) for m in _marks_in(n.text)]) for n in kept if n.after == at]
            order += [
                (i, None, [int(m)])
                for mark in p.marks[at : at + 1]
                for m in _marks_in(mark)
                if m.isdecimal()
            ]
    found: dict[int, frozenset[int]] = {}
    last = 0
    for k, (i, number, values) in enumerate(order):
        if number is None:
            last = values[-1]
            continue
        beside = [j for j in (i - 1, i + 1) if 0 <= j < len(pages)]
        near = frozenset(m for j in beside for m in notes[j] - own[j])
        following = next((v[0] for _, n, v in order[k + 1 :] if n is None), None)
        again = any(
            n is not None and n is not number and set(v) & set(values) and abs(j - i) <= 2
            for j, n, v in order
        )
        if (
            values == list(range(last + 1, last + 1 + len(values)))
            and any(str(v) in near for v in values)
            and all(str(v) in near | notes[i] for v in values)
            and (following is None or following > values[-1])
            and not (number.value and again)
        ):
            found[i] = found.get(i, frozenset()) | {number.segment}
            last = values[-1]
    return found


# ---------------------------------------------------------------- page furniture


_Edges = dict[int, float]  # page -> how far from the page's edge its text begins


def _in_margin(line: Line, height: float, share: float = MARGIN_FRAC) -> bool:
    return line.y1 <= height * share or line.y0 >= height * (1 - share)


def _shape(text: str) -> str:
    """The words of a running line, its numbers aside. Text recognition can read 'H. RUIZ' as
    'H: RUIZ' on the next page."""
    return " ".join(re.sub(r"[.,:;'’]", "", re.sub(r"\d+", "#", text)).split()).lower()


def _line_numbers(page: PageText) -> set[int]:
    """Line indexes of a pleading-paper line-number column: bare numbers left of all the other
    text on the page that run 1, 2, 3 ... from the top for at least LINE_NUMBER_RUN lines, and those
    that were printed with their lines (_line_numbers_apart)."""
    if page.numbered:
        return {k for k, ln in enumerate(page.lines) if (ln.y0, ln.text) in page.numbered}
    numbers = [k for k, ln in enumerate(page.lines) if _BARE_NUMBER.match(ln.text)]
    if len(numbers) < LINE_NUMBER_RUN:
        return set()
    # a header or a footer may reach further left than the text beside the numbers
    top = min(page.lines[k].y0 for k in numbers)
    foot = max(page.lines[k].y1 for k in numbers)
    others = [
        ln.x0
        for k, ln in enumerate(page.lines)
        if k not in set(numbers) and top - 2 <= ln.y0 and ln.y1 <= foot + 2
    ]
    between = [
        ln.x0
        for k, ln in enumerate(page.lines)
        if k not in set(numbers) and not _in_margin(ln, page.height, EDGE_FRAC)
    ]
    if not others and not between:
        return set()
    left = min(between or others)
    column = sorted(
        (k for k in numbers if page.lines[k].x1 <= left - 2), key=lambda k: page.lines[k].y0
    )
    run: list[int] = []
    for k in column:
        if int(page.lines[k].text) == len(run) + 1:
            run.append(k)
    return set(run) if len(run) >= LINE_NUMBER_RUN else set()


def _count_value(text: str) -> int | None:
    """The number of a page printed '2' or 'ii' (up to 59, 'lix')."""
    if text.isdecimal():
        return int(text)
    m = _ROMAN.fullmatch(text.strip().lower())
    if not m:
        return None
    tens = {"": 0, "x": 1, "xx": 2, "xxx": 3, "xl": 4, "l": 5}[m[1]]
    return 10 * tens + _ROMAN_UNITS.index(m[2]) or None


def _plain_page_numbers(pages: tuple[PageText, ...]) -> tuple[PageText, ...]:
    """The pages as the header rules read them: near the page's edge 'ii', '[2]' and 'Pg. 2' read
    '- 2 -' and 'Page 2', and 'iv Case 5' reads '4 Case 5', where that is the page's own number or
    counts the pages with another page's line at the same place. A Roman number in capitals is a
    heading's at the top."""
    found: list[tuple[int, int, Line, int, str]] = []
    for i, p in enumerate(pages):
        for k, ln in enumerate(p.lines):
            if not _in_margin(ln, p.height, EDGE_FRAC) or _PAGE_NUMBER.match(ln.text):
                continue
            m = _PAGE_COUNT.match(ln.text)
            if m is None:
                at_end = _ROMAN_AT_END.search(ln.text)
                value = _count_value(at_end.group()) if at_end else None
                if at_end and value:
                    text = f"{ln.text[: at_end.start()]}{value}{ln.text[at_end.end() :]}"
                    found.append((i, k, ln, value, text))
                continue
            value, total = _count_value(m["n"]), _count_value(m["all"] or "1")
            if value is None or total is None or (m["n"].isupper() and ln.y0 < p.height / 2):
                continue
            if m["words"]:
                words = re.sub(r"(?:pg\.?|p\.)\s*$", "Page ", m["words"], flags=re.IGNORECASE)
                text = f"{words}{value}{f' of {total}' if m['all'] else ''}"
            elif m["all"]:
                text = f"{value}/{total}"
            else:
                rest = [o for j, o in enumerate(p.lines) if j != k]
                text = f"- {value} -" if _set_aside(ln, rest) else str(value)
            found.append((i, k, ln, value, text))
    lines = [list(p.lines) for p in pages]
    for i, k, ln, value, text in found:
        if value == i + 1 or any(
            j != i and v - value == j - i and abs(o.y0 - ln.y0) <= SAME_PLACE_PT
            for j, _, o, v, _ in found
        ):
            lines[i][k] = replace(ln, text=text)
    return tuple(replace(p, lines=tuple(ls)) for p, ls in zip(pages, lines, strict=True))


def _is_page_number(text: str, page: int, pages: int) -> bool:
    """'Page 2', '- 2 -' or '2/7' on page 2 (of 7 pages): a page number wherever near the edge it
    stands. A bare '2' may be text there, and '2/7' a day."""
    if not _PAGE_NUMBER.match(text) or text.strip().isdecimal():
        return False
    numbers = [int(n) for n in re.findall(r"\d+", text)]
    return numbers[0] == page and ("/" not in text or numbers[1] == pages)


def _names_its_page(text: str, page: int, pages: int) -> bool:
    """'Affidavit of J. Doe, Page 2' or 'AFFIDAVIT OF J. DOE - 2' on page 2, 'Page 2 of 7 (Doe)'
    of 7 pages; or a Bates stamp ('HCSO_0004312') by itself. Not the words of a sentence: 'the list
    on page 2', 'Page 2 is missing'."""
    if _BATES.match(text):
        return True
    m = re.search(r"\w.*\s[-\u2013\u2014]\s*(\d{1,6})\s*$", text)
    if m and int(m[1]) == page:
        return True
    m = _PAGE_NAMED.search(text)
    if m is None or not (m[2] or text[m.end() :].strip(" .)|-\u2013\u2014") == ""):
        return False
    return int(m[1]) == page or m[2] == str(pages)


def _running(a: tuple[int, Line], b: tuple[int, Line]) -> bool:
    """Two pages' lines are one running header or footer: the same place and words, and each
    number either the same or counting the pages (a Bates stamp, a page number). The rows of a
    call log share their words and their place too, but not their numbers."""
    (p1, l1), (p2, l2) = a, b
    if abs(l1.y0 - l2.y0) > SAME_PLACE_PT or _shape(l1.text) != _shape(l2.text):
        return False
    n1, n2 = re.findall(r"\d+", l1.text), re.findall(r"\d+", l2.text)
    if len(n1) != len(n2) or max(map(len, n1 + n2), default=0) > 40:
        return False  # one prints a '#' of its own ('Exhibit #' and 'Exhibit 4'), or no page number
    return all(x == y or int(y) - int(x) == p2 - p1 for x, y in zip(n1, n2, strict=True))


def _page_counters(pages: tuple[PageText, ...], out: set[tuple[int, int]]) -> set[tuple[int, int]]:
    """Bare numbers alone on the first or last line of a page (the headers and footers in `out`
    aside), in one place near the edge, that count the pages up: '1', '2', '3' at the foot,
    however close the footnotes come to them. Two such pages are enough when no page has a line
    of its own at that place that breaks the count."""
    found: set[tuple[int, int]] = set()
    for top in (True, False):
        ends = []
        for p in pages:
            left = [k for k in range(len(p.lines)) if (p.page, k) not in out]
            if left:
                k = (min if top else max)(left, key=lambda i: p.lines[i].y0)
                if _in_margin(p.lines[k], p.height, EDGE_FRAC):
                    ends.append((p.page, k, p.lines[k]))
        bare = [(n, k, ln) for n, k, ln in ends if re.fullmatch(r"\s*\d{1,6}\s*", ln.text)]
        if len(bare) < 2 or len(bare) < REPEAT_FRAC * len(pages):
            continue
        first = bare[0]
        if all(
            int(ln.text) - int(first[2].text) == n - first[0]
            and abs(ln.y0 - first[2].y0) <= SAME_PLACE_PT
            for n, _, ln in bare
        ):
            found.update((n, k) for n, k, _ in bare)
    return found


def _upper(rest: list[Line]) -> list[Line]:
    """The lines nearest the top: what a header's type is measured against, as a page can hold
    more lines of footnotes than of text."""
    return sorted(rest, key=lambda ln: ln.y0)[:9]


def _set_off(line: Line, rest: list[Line], top: bool) -> bool:
    """The line stands apart from the rest of the page's text: in smaller type (at the foot, with
    no line of that type right above it, as a footnote's last line has), or with a gap to the
    nearest line."""
    if not rest:
        return False  # the only text on its page
    nearest = min(rest, key=lambda ln: abs(line.y0 - ln.y0))
    if _smaller([line], _upper(rest) if top else rest) and (
        top
        or not any(
            ln.size == line.size and abs(line.y0 - ln.y0) <= 2 * max(line.height, line.size or 0)
            for ln in rest
        )
    ):
        return True
    gap = abs(_step(line, nearest))
    pitch = _usual_pitch(sorted(rest, key=lambda ln: ln.y0))
    if not pitch:  # one line, so its type size has to tell, and it may be double-spaced
        return gap > LONE_GAP_RATIO * max(nearest.size or nearest.height, line.size or line.height)
    return gap > PARA_GAP_RATIO * pitch


def _set_aside(line: Line, rest: list[Line]) -> bool:
    """The line starts well inside the page's text, as a number in the middle of the foot or a
    stamp at the right does and no line of a sentence."""
    if not rest:
        return False
    left, right = min(ln.x0 for ln in rest), max(ln.x1 for ln in rest)
    return line.x0 > left + ASIDE_FRAC * (right - left)


def _reads_as_text(line: Line) -> bool:
    """The line opens or ends as a line of the page's text does, and no header: with a paragraph's
    or an item's number, in lower case, or with the end of a sentence."""
    text = line.text
    return bool(
        _marker(text) is not None
        or _ITEM.match(text)
        or _BRACKET_ITEM.match(text)
        or _opens_lower(text)
        or _SENTENCE_END.search(text)
    )


def _text_edges(pages: tuple[PageText, ...], out: set[tuple[int, int]], top: bool) -> _Edges:
    """How far from the top (or the foot) of each page its text begins. A line in the margin that
    stands apart and does not read as text is passed over, as it may be a header."""
    edges: _Edges = {}
    for p in pages:
        body = [ln for k, ln in enumerate(p.lines) if (p.page, k) not in out]
        body.sort(key=lambda ln: ln.y0, reverse=not top)
        while (
            len(body) > 1
            and _in_margin(body[0], p.height)
            and not _reads_as_text(body[0])
            and _set_off(body[0], body[1:], top)
        ):
            body.pop(0)
        if body:
            edges[p.page] = body[0].y0 if top else p.height - body[0].y1
    return edges


def _beyond_text(
    line: Line, page: PageText, edges: _Edges, top: bool, but: frozenset[int] = frozenset()
) -> bool:
    """The line stands nearer the page's edge than the text of any other page does, those in `but`
    aside: where the document prints its headers or footers and no text. With no other page to
    tell, it stands in the margin."""
    others = [edge for n, edge in edges.items() if n != page.page and n not in but]
    if not others:
        return _in_margin(line, page.height)
    return (line.y1 if top else page.height - line.y0) <= min(others)


def _running_lines(pages: tuple[PageText, ...], out: set[tuple[int, int]]) -> set[tuple[int, int]]:
    """Running lines the margin rule misses, working in from the page's edges: in the margin,
    or for the same words in smaller type than the text, two pages are enough; else most pages
    must carry the line. Each is set off from the text, so a sentence that two pages happen to
    open with stays. Lines that are not the same to the letter ('Count 1' and 'Count 2') must
    name their pages, run on three pages in smaller type, or stand where no page has text
    (_beyond_text), as two headings at the top of two pages do not. Where such a line stands in
    small type, a line of that type on another page is one too (left and right pages, or a first
    page, with a header of their own)."""
    found: set[tuple[int, int]] = set()
    most = max(2, math.ceil(REPEAT_FRAC * len(pages)))
    for top in (True, False):
        while True:
            edge: list[tuple[int, int, Line, bool, bool]] = []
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
                    and _set_off(ln, rest, top)
                ):
                    less = _smaller([ln], _upper(rest) if top else rest)
                    signs = _opens_lower(ln.text) + bool(_SENTENCE_END.search(ln.text))
                    if signs == 2 or (signs and not less):
                        continue  # the end of a sentence that two pages happen to share
                    edge.append((p.page, k, ln, _in_margin(ln, p.height), less))
            more = set()
            small: list[Line] = []
            edges = _text_edges(pages, out | found, top)
            for page, k, ln, margin, less in edge:
                same = [(n, o) for n, _, o, _, _ in edge if _running((page, ln), (n, o))]
                alike = sum(o.text == ln.text for _, _, o, _, _ in edge) >= 2
                # in small type at the top, and no table row or end of a sentence
                typed = top and 2 <= sum(
                    ln.size == o.size
                    and not any(
                        x.cells or _SENTENCE_END.search(x.text) or _opens_lower(x.text)
                        for x in (ln, o)
                    )
                    for _, o in same
                )
                # a heading that two pages open with: another page's text starts at its place
                sharing = {n for n, _ in same}
                if (
                    top
                    and not (margin or less)
                    and any(
                        n not in sharing and abs(at - ln.y0) <= SAME_PLACE_PT
                        for n, at in edges.items()
                    )
                ):
                    continue
                if len(same) >= (2 if margin or (less and (alike or typed)) else most) and (
                    alike
                    or (less and len(same) >= 3)
                    or _names_its_page(ln.text, page, len(pages))
                    or _beyond_text(ln, pages[page - 1], edges, top, frozenset(n for n, _ in same))
                ):
                    more.add((page, k))
                    small += [ln] if less else []
            for page, k, ln, _, less in edge:
                if less and any(
                    abs(ln.y0 - r.y0) <= SAME_PLACE_PT and ln.size == r.size for r in small
                ):
                    more.add((page, k))
            if not more:
                break
            found |= more
    return found


def find_furniture(pages: tuple[PageText, ...]) -> set[tuple[int, int]]:
    """(page, line index) of headers, footers, page numbers, Bates stamps, pleading-paper line
    numbers and the rule above a footnote block. A line is one only when it runs on other pages or
    stands apart from the text: 'page 2 of the exhibit, was not answered' may be the first line of
    page 2."""
    pages = _plain_page_numbers(pages)
    seen: dict[str, list[tuple[int, Line]]] = {}
    for p in pages:
        for line in p.lines:
            if _in_margin(line, p.height, EDGE_FRAC):
                seen.setdefault(_shape(line.text), []).append((p.page, line))
    need = max(2, math.ceil(REPEAT_FRAC * len(pages)))
    many = {
        shape
        for shape, found in seen.items()
        if len({n for n, ln in found if _in_margin(ln, pages[n - 1].height)}) >= need
    }
    out: set[tuple[int, int]] = set()
    lone: list[tuple[PageText, int]] = []  # lines that name their page, on no other page
    for p in pages:
        for k, line in enumerate(p.lines):
            if not _in_margin(line, p.height, EDGE_FRAC):
                continue
            margin, shape = _in_margin(line, p.height), _shape(line.text)
            itself = _is_page_number(line.text, p.page, len(pages))
            number = itself or (margin and _PAGE_NUMBER.match(line.text) is not None)
            names = margin and _names_its_page(line.text, p.page, len(pages))
            if not (number or names or (margin and shape in many)):
                continue
            if not number and _opens_lower(line.text) and _SENTENCE_END.search(line.text):
                continue  # the end of a sentence that two pages happen to share
            if any(n != p.page and _running((p.page, line), (n, ln)) for n, ln in seen[shape]):
                out.add((p.page, k))
                continue
            top = line.y0 < p.height / 2
            rest = [ln for j, ln in enumerate(p.lines) if j != k]
            apart = not rest or _set_off(line, rest, top)
            # a table row that several pages open with has numbers of its own
            if (margin and shape in many and apart and not line.cells) or (
                number
                and (
                    apart
                    or _set_aside(line, rest)
                    # no words of a sentence, as 'page 2' may be
                    or (
                        itself and (margin or _SURE_NUMBER.match(line.text)) and line.text[0] != "p"
                    )
                )
            ):
                out.add((p.page, k))
            elif (
                names
                and not _reads_as_text(line)
                and (apart or (_BATES.match(line.text) and _set_aside(line, rest)))
            ):
                lone.append((p, k))
        out.update((p.page, k) for k in _line_numbers(p))
    if lone:
        edges = {top: _text_edges(pages, out, top) for top in (True, False)}
        for p, k in lone:
            top = p.lines[k].y0 < p.height / 2
            if _beyond_text(p.lines[k], p, edges[top], top):
                out.add((p.page, k))
    out |= _page_counters(pages, out)
    out |= _running_lines(pages, out)
    out -= _repeated_items(pages, out)
    out |= {(p.page, k) for p in pages for k, ln in enumerate(p.lines) if _mid_foot(ln, p)}
    for p in pages:
        text, _ = _in_flow([ln for k, ln in enumerate(p.lines) if (p.page, k) not in out], p.height)
        flow = {id(ln) for ln in text}
        body = [k for k, ln in enumerate(p.lines) if id(ln) in flow]
        above, notes = _footnotes(text, _known_marks(p), p.rules, p.text_size, p.counted)
        if notes:  # what stands between the text and the first note is its rule
            rules = body[len(above) : len(body) - sum(map(len, notes))]
            out.update((p.page, k) for k in rules)
    return out | _lone_headers(pages, out)


def _mid_foot(line: Line, page: PageText) -> bool:
    """A number by itself in the middle of the page, under all its text: its page number, on any
    page. The attachments glued to an affidavit each start at 1 again, a little higher or lower."""
    rest = [ln for ln in page.lines if ln is not line]
    return bool(
        _PAGE_NUMBER.match(line.text)
        and line.y0 > page.height / 2
        and page.width
        and abs((line.x0 + line.x1) / 2 - page.width / 2) <= 4
        and rest
        and all(ln.y1 < line.y0 for ln in rest)
        and _set_off(line, rest, False)
    )


def _repeated_items(pages: tuple[PageText, ...], out: set[tuple[int, int]]) -> set[tuple[int, int]]:
    """Footnotes and numbered paragraphs among the lines left out: '1 Id. at 4.' and '2 Id. at 4.'
    at the foot of two pages run as a footer does. The lines right below such a line in its own
    type are the rest of it, but for a page number."""
    kept: set[tuple[int, int]] = set()
    for p in pages:
        numbers = _line_numbers(p)
        above: Line | None = None  # the line before, where it belongs to an item
        for k, ln in sorted(enumerate(p.lines), key=lambda x: x[1].y0):
            if (p.page, k) not in out or k in numbers or _PAGE_NUMBER.match(ln.text):
                above = None
                continue
            opens = ln.raised or (
                (_marker(ln.text) is not None or ln.text.lstrip()[0] in _SUPERSCRIPTS)
                and re.search(r"[^\W\d_]", ln.text)
            )
            goes_on = (
                above is not None
                and ln.size == above.size
                and _step(above, ln) <= PARA_GAP_RATIO * (ln.size or ln.height)
                and not _names_its_page(ln.text, p.page, len(pages))
            )
            above = ln if opens or goes_on else None
            if above:
                kept.add((p.page, k))
    return kept


def _lone_headers(pages: tuple[PageText, ...], out: set[tuple[int, int]]) -> set[tuple[int, int]]:
    """A header printed on one page only ('Affidavit, continued'): up to three lines in smaller
    type at the top of a page, set off from the text by a gap, where the page before stops inside
    a sentence that they do not go on with. A quoted message can look the same, so they must stand
    above the text of every other page, with this page's text starting where another's does."""
    found: set[tuple[int, int]] = set()
    edges = _text_edges(pages, out, True)
    before: Line | None = None
    for p in pages:
        body = [k for k in range(len(p.lines)) if (p.page, k) not in out]
        text, _ = _footnotes(
            [p.lines[k] for k in body], _known_marks(p), p.rules, p.text_size, p.counted
        )
        n = 0
        while n < len(text) - 2 and _smaller([text[n]], _upper(text[n + 1 :])):
            n += 1
        head, rest = text[:n], text[n:]
        if (
            before is not None
            and 0 < n <= 3
            and not _finished(before.text)
            and rest[0].size == before.size
            and _step(head[-1], rest[0]) > HEADER_GAP_RATIO * (head[-1].size or head[-1].height)
            and all(
                _in_margin(ln, p.height, EDGE_FRAC)
                and not _terminal(ln.text)
                and not ln.cells
                and ln.text.lstrip()[:1].isupper()
                for ln in head
            )
            and _beyond_text(head[-1], p, edges, True)
            and any(
                abs(rest[0].y0 - edge) <= SAME_PLACE_PT for m, edge in edges.items() if m != p.page
            )
        ):
            found.update((p.page, k) for k in body[:n])
        before = text[-1] if text else before
    return found


# ---------------------------------------------------------------- paragraphs


_CLOCK_WORDS = re.compile(r"[\d\W]*[AP]M[\d\W]*")


def _is_heading(text: str) -> bool:
    letters = [c for c in text if c.isalpha()]
    if letters and _CLOCK_WORDS.fullmatch(text):  # the 'PM' of a time, wrapped in its cell
        return False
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


def _one_number(prev: str, first: str) -> bool:
    """The line break falls inside a number: 'Report No.' / '593-4459 with ...', 'called (754)' /
    '555-3125 at ...'. No paragraph ends or starts there."""
    m, n = _NUMBER_OPENS.search(prev), _NUMBER_ENDS.match(first)
    return bool(m and n and (not m["area"] or n["phone"]))


def ends_in_abbreviation(text: str) -> bool:
    """The full stop at the end may be an abbreviation's: 'sent by Det.', 'at 9 p.m.'"""
    return bool(_TITLE_END.search(text) or _ABBREVIATION_END.search(text))


@dataclass
class _Para:
    page: int
    lines: list[Line]
    capitals: bool = False  # it opens with a line in capitals that is a sentence, not a heading
    label: int | None = None  # its printed number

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


def _step(a: Line, b: Line) -> float:
    """How far down line `b` stands from line `a`, from baseline to baseline where the file gives
    them: a line's box follows its letters."""
    if a.base is None or b.base is None:
        return b.y0 - a.y0
    return b.base - a.base


def _usual_pitch(lines: list[Line]) -> float:
    """The page's plain line pitch: the lower quartile of the steps down from line to line."""
    pitches = sorted(_step(a, b) for a, b in zip(lines, lines[1:], strict=False) if b.y0 > a.y0)
    return pitches[len(pitches) // 4] if pitches else 0.0


def _sentence_steps(lines: list[Line]) -> dict[float | None, list[float]]:
    """The steps down between two lines of one sentence, by the type size of the lines. Rows of a
    table do not count."""
    steps: dict[float | None, list[float]] = {}
    for a, b in zip(lines, lines[1:], strict=False):
        if (
            b.y0 > a.y0
            and a.size == b.size
            and not (a.cells or b.cells)
            and not _terminal(a.text)
            and _opens_lower(b.text)
        ):
            steps.setdefault(a.size, []).append(_step(a, b))
    return steps


def _middle(steps: list[float]) -> float:
    return sorted(steps)[len(steps) // 2]


def _text_pitch(lines: list[Line]) -> float:
    """The pitch of the page's running text: the middle step between two lines of one sentence,
    where the page has enough of them. A table set tighter than the text does not count, as it
    does in _usual_pitch."""
    steps = [step for each in _sentence_steps(lines).values() for step in each]
    return _middle(steps) if len(steps) >= 2 else _usual_pitch(lines)


def _marker(text: str) -> int | None:
    """The paragraph number a line opens with, if it opens with one."""
    m = _MARKER.match(text)
    return int(m.group(1) or m.group(2)) if m else None


def _finished(text: str) -> bool:
    """The text ends a sentence, or ends in the colon before a list, for certain: 'Det.' and
    'at 9 p.m.' do not."""
    if text.rstrip()[-1:] in (":", ";"):
        return True
    return bool(_SENTENCE_END.search(text)) and not ends_in_abbreviation(text)


def _text_left(lines: list[Line]) -> float:
    """The left edge most of the lines share, weighed by how much text they hold. The first lines
    of paragraphs two lines long hold more than the second, so where the numbers are set in, the
    lines without one tell."""
    left = _shared_left(lines)
    rest = [ln for ln in lines if _marker(ln.text) is None]
    further = _shared_left(rest)
    at_it = sum(abs(ln.x0 - further) <= 2 for ln in rest)
    return further if further < left and 5 * at_it >= len(lines) else left


def _shared_left(lines: list[Line]) -> float:
    weight: dict[int, int] = {}
    for ln in lines:
        weight[round(ln.x0)] = weight.get(round(ln.x0), 0) + len(ln.text)
    if not weight:
        return 0.0
    near = {x: sum(weight.get(x + d, 0) for d in (-1, 0, 1)) for x in weight}
    return float(max(near, key=lambda x: (near[x], -x)))


SAME_COLUMN_PT = 8.0  # '9.' and '10.' set to one right edge stand this far apart at most
MAX_SKIPPED = 5  # a printed number may run ahead by this many


_Found = tuple[int, float, int, float]  # a number at a line's start: page, y0, number, x0


def _longest_count(found: list[_Found], lefts: dict[int, float]) -> list[_Found]:
    """The longest run of numbers that count up in one column of the page, or at one distance from
    the text's edge, with a few skipped or printed twice: the document's paragraph numbers, not
    the numbers of its footnotes or of a list."""
    chains: list[tuple[float, int | None]] = []  # the best count that ends here, and its step back
    # number -> each place it stood at -> the best count that ends there: each new number looks at
    # the few before it that it can follow, not at every line of a long log
    in_column: dict[int, dict[float, tuple[float, int]]] = {}
    from_edge: dict[int, dict[float, tuple[float, int]]] = {}
    for i, (page, _, n, x0) in enumerate(found):
        best: tuple[float, int | None] = (1.0, None)
        spots = ((in_column, round(x0, 1)), (from_edge, round(x0 - lefts[page], 1)))
        for m in range(n - 1 - MAX_SKIPPED, n + 1):
            gain = {0: 0.0, 1: 1.0}.get(n - m, 0.5)
            for stood, at in spots:
                for x, (count, k) in stood.get(m, {}).items():
                    more = count + gain
                    if abs(at - x) <= SAME_COLUMN_PT and (
                        more > best[0] or (more == best[0] and best[1] is not None and k < best[1])
                    ):
                        best = (more, k)
        chains.append(best)
        for stood, at in spots:
            here = stood.setdefault(n, {})
            if at not in here or best[0] > here[at][0]:
                here[at] = (best[0], i)
    if not chains:
        return []
    end: int | None = max(range(len(chains)), key=lambda i: chains[i][0])
    run = []
    while end is not None:
        run.append(found[end])
        end = chains[end][1]
    return run[::-1]


_Spot = tuple[int, int]  # where a number stands: from the page's left, and from the text's edge


def _one_column(a: _Spot, b: _Spot) -> bool:
    return min(abs(a[0] - b[0]), abs(a[1] - b[1])) <= SAME_COLUMN_PT


class _Numbers:
    """The printed paragraph numbers of a document as it is read: which number comes next, and
    where on the line its numbers stand."""

    def __init__(self, bodies: list[tuple[int, list[Line]]]) -> None:
        self._ahead = [
            (page, ln.y0, n, ln.x0)
            for page, body in bodies
            for ln in body
            if (n := _marker(ln.text)) is not None
        ]
        # number -> where it stands in _ahead, and page -> its first there, so that a question about
        # the lines further on does not read them all
        self._places: dict[int, list[int]] = {}
        self._first_on: dict[int, int] = {}
        for i, (page, _, n, _) in enumerate(self._ahead):
            self._places.setdefault(n, []).append(i)
            self._first_on.setdefault(page, i)
        lefts = {page: _text_left(body) for page, body in bodies}
        self.left = _text_left([ln for _, body in bodies for ln in body])
        for page, body in bodies:  # a page mostly of items or a quotation has the same edge
            if 5 * sum(abs(ln.x0 - self.left) <= 2 for ln in body) >= len(body):
                lefts[page] = self.left
        # how far the numbers stand from the text's edge: where the longest count stands
        count = _longest_count(self._ahead, lefts)
        offsets = [x0 - lefts[page] for page, _, _, x0 in count]
        # where that count's numbers stand, when it is long enough to tell
        self._own = {(round(x0), round(x0 - lefts[page])) for page, _, _, x0 in count}
        self._own_left = (
            sorted(x0 for *_, x0 in count)[len(count) // 2] if len(count) >= 3 else None
        )
        start = _first_marker([n for _, _, n, _ in count])
        if start is None and len(count) == 2 and all(x >= INDENT_PT for x in offsets):
            # an excerpt of two paragraphs ('18.' and '19.'), each set in as no wrapped line is
            a, b = (n for _, _, n, _ in count)
            start = a if b == a + 1 and a > 1 else None
        self.last: int | None = start - 1 if start is not None else None
        self._read: set[_Spot] = set()  # where the paragraphs' numbers read so far stood
        self._others: dict[int, list[_Spot]] = {}  # the numbers since the last one, of no paragraph
        opens = [
            ln.x0 - lefts[page]
            for page, body in bodies
            for ln, after in zip(body, body[1:], strict=False)
            if ln.x0 - lefts[page] >= INDENT_PT and abs(after.x0 - lefts[page]) <= 2
        ]
        self.offset = sorted(offsets)[len(offsets) // 2] if len(offsets) >= 3 else None
        # paragraphs open with a first-line indent
        self.indented = self.offset >= INDENT_PT if self.offset is not None else len(opens) >= 3
        self.lefts = lefts
        self._steps: dict[float | None, list[float]] = {}
        self._page_steps: dict[int, dict[float | None, list[float]]] = {}
        for page, body in bodies:
            self._page_steps[page] = _sentence_steps(body)
            for size, steps in self._page_steps[page].items():
                self._steps.setdefault(size, []).extend(steps)
        # the document sets its paragraphs apart with space: a third or more of the lines that
        # end a sentence and look like a paragraph's last have a gap below them
        gaps = [
            wide
            for _, body in bodies
            for pitch in (PARA_GAP_RATIO * max(_text_pitch(body), _usual_pitch(body)),)
            for a, b in zip(body, body[1:], strict=False)
            for wide in (_step(a, b) > pitch,)
            if a.size == b.size
            and not (a.cells or b.cells or _is_heading(a.text) or _is_heading(b.text))
            and not (a.bold or b.bold)
            and _finished(a.text)
            and (wide or _stops_short(a, b, max(ln.x1 for ln in body)))
        ]
        self.spaced = 3 * sum(gaps) >= len(gaps)

    def pitch(self, page: int, a: Line, b: Line, least: float) -> float:
        """The pitch of the sentences in these two lines' type, on their page where it has enough
        of them, else in the document: a page of double-spaced text can hold more lines of a
        single-spaced quotation. `least` when that is wider or no sentence tells."""
        pitches = [least]
        for size in (a.size, b.size):
            for steps in (self._page_steps.get(page, {}).get(size, []), self._steps.get(size, [])):
                if size is not None and len(steps) >= 2:
                    pitches.append(_middle(steps))
                    break
        return max(pitches)

    @property
    def expected(self) -> int:
        return 1 if self.last is None else self.last + 1

    def skip_to(self, page: int) -> None:
        """Pages before this one were not read, and with them any number of paragraphs: the count
        goes on from the first number here that stands where the document's do and counts on."""
        start = self._first_on.get(page)
        if start is None or self.last is None:
            return
        for i in range(start, len(self._ahead)):
            _, y, n, x0 = self._ahead[i]
            spot = round(x0), round(x0 - self.lefts.get(page, self.left))
            if self._ahead[i][0] != page:
                return
            if n > self.expected and any(_one_column(spot, own) for own in self._own | self._read):
                following = self._places.get(n + 1, [])
                if any(j > i and abs(self._ahead[j][3] - x0) <= 4 for j in following):
                    self.last = n - 1
                return

    def _spot(self, page: int, line: Line) -> _Spot:
        return round(line.x0), round(line.x0 - self.lefts.get(page, self.left))

    def _further_on(self, n: int, page: int, line: Line, start: int | None = None) -> int | None:
        """Where the number `n` stands next after this line, at the same place on its line.
        `start`: look from there on in the document's numbers, where it is known to be later."""
        places = self._places.get(n, [])
        start = self._first_on.get(page, 0) if start is None else start
        for i in places[bisect_left(places, start) :]:
            m = self._ahead[i]
            if m[:2] > (page, line.y0) and abs(m[3] - line.x0) <= 4:
                return i
        return None

    def next_one(self, page: int, line: Line) -> bool:
        return _marker(line.text) == self.expected and not self._of_a_list(page, line)

    def _of_a_list(self, page: int, line: Line) -> bool:
        """The number belongs to a list inside a paragraph and not to the document's count: it
        stands in a column where no paragraph's number did, and after the last of those the number
        before it stands there too ('2. ...' / '1)' / '2)' / '3)'); or it stands further in than
        the document's numbers, which come to the same number in their own column later."""
        n, spot = _marker(line.text) or 0, self._spot(page, line)
        if any(_one_column(spot, other) for other in self._read):
            return False
        if self._read and any(_one_column(spot, other) for other in self._others.get(n - 1, [])):
            return True
        if self._own_left is None or line.x0 <= self._own_left + SAME_COLUMN_PT:
            return False
        if any(_one_column(spot, own) for own in self._own):
            return False
        later = next(
            (
                i
                for i in self._places.get(n, [])
                if self._ahead[i][:2] > (page, line.y0)
                and abs(self._ahead[i][3] - self._own_left) <= SAME_COLUMN_PT
            ),
            None,
        )
        if later is None:
            return False
        # but where this line's own count goes on after that number, the other is the list
        i: int | None = self._first_on.get(page, 0)
        while i is not None and i < later:
            n += 1
            i = self._further_on(n, page, line, i)
        return i is None

    def read(self, page: int, line: Line, label: int | None) -> None:
        """The line opens with a number that was read as a paragraph's (`label`), or as none."""
        n = _marker(line.text)
        if label is not None:
            self.last, self._others = label, {}
            self._read.add(self._spot(page, line))
        elif n is not None:
            self._others.setdefault(n, []).append(self._spot(page, line))

    def apart(self, page: int, prev: Line, line: Line) -> bool:
        """The line stands where the document's numbers do, set in from the text's edge, and the
        line before it does not, or is an item of a list: no wrapped line stands there."""
        at = self.lefts.get(page, self.left) + (self.offset or 0.0)
        return (
            (self.offset or 0.0) >= INDENT_PT
            and abs(line.x0 - at) <= 4
            and (
                abs(prev.x0 - at) > 4
                or bool(_ITEM.match(prev.text) or _BRACKET_ITEM.match(prev.text))
            )
        )

    def counts_on(self, page: int, line: Line) -> bool:
        """The number after this line's own stands further on, at the same place on its line."""
        return self._further_on((_marker(line.text) or 0) + 1, page, line) is not None

    def due(self, page: int, line: Line) -> bool:
        """The count goes on from this line: further on stands the number after its own, at the
        same place, and its own not again before that ('met on January' / '5. They ...' comes
        before the document's '5.')."""
        n = _marker(line.text) or 0
        following, again = self._further_on(n + 1, page, line), self._further_on(n, page, line)
        return following is not None and (again is None or following < again)

    def jumps(self, page: int, line: Line, before: str) -> bool:
        """The document skips a number or prints one twice: a line that opens with a number a
        little ahead, or the last one again, then a capital, after a finished sentence, where the
        document's numbers stand. A number skipped is nowhere before the numbers go on."""
        n = _marker(line.text)
        if n is None or self.last is None or not self.last <= n <= self.last + 1 + MAX_SKIPPED:
            return False
        rest = line.text[_MARKER.match(line.text).end() :].lstrip()  # type: ignore[union-attr]
        if not rest or not (rest[0].isupper() or rest[0] in "\"“'‘(["):
            return False
        left = self.lefts.get(page, self.left)
        in_place = self.offset is not None and abs(line.x0 - left - self.offset) <= 4
        apart = in_place and abs(self.offset or 0) >= INDENT_PT
        if self.offset is not None and not in_place:
            return False
        if not (_SENTENCE_END.search(before) if apart else _finished(before)):
            return False
        if self._of_a_list(page, line):
            return False
        if n == self.last and self._read:
            # printed twice in its own column; elsewhere it is a list's
            spot = self._spot(page, line)
            return any(_one_column(spot, other) for other in self._read)
        if n <= self.expected:
            return True
        skipped = self._further_on(self.expected, page, line)
        if skipped is None:
            return True
        start = self._first_on.get(page, 0)
        places = self._places.get(n + 1, [])
        following = next(
            (
                i
                for i in places[bisect_left(places, start) :]
                if self._ahead[i][:2] > (page, line.y0)
            ),
            None,
        )
        return following is not None and following < skipped


def _bold_heading(line: Line) -> bool:
    return (
        line.bold
        and not line.cells
        and len(line.text) < 120
        and any(c.isalpha() for c in line.text)
        and not _SENTENCE_END.search(line.text)
    )


def _centred(page: PageText, line: Line, left: float) -> bool:
    """The line stands in the middle of the page, well inside its text."""
    return (
        page.width > 0
        and abs(line.x0 + line.x1 - page.width) <= 6
        and line.x0 > left + ASIDE_FRAC * (page.width - 2 * left)
        and not line.cells
    )


def _set_apart(cur: _Para, line: Line, after: Line | None, usual: float, wide: bool) -> bool:
    """More space above the line than between the lines of the paragraph it follows: that
    paragraph's own pitch when it has one (a table or a quotation set tighter than the text, a
    double-spaced paragraph on a page of single-spaced ones), else the page's. `wide`: the
    sentence before the line runs on."""
    prev = cur.lines[-1]
    pitch = _step(prev, line)
    steps = list(zip(cur.lines, cur.lines[1:], strict=False))
    if all(ln.base is not None for ln in (*cur.lines, line)):
        # the middle step: a sentence that runs on over a gap makes no paragraph wide
        own = sorted(_step(a, b) for a, b in steps)[(len(steps) - 1) // 2] if steps else 0.0
        away = pitch
    else:
        # a line's box follows its letters ('years.' has a low top), so the lesser step of its top
        # and its foot counts, for the paragraph's lines as for this one
        each = sorted(min(b.y0 - a.y0, b.y1 - a.y1) for a, b in steps)
        own = each[(len(each) - 1) // 2] if each else 0.0
        away = min(pitch, line.y1 - prev.y1)
    wider = 1.1 * usual < own <= RUN_ON_GAP_RATIO * usual and not any(ln.cells for ln in cur.lines)
    if wider or 0 < own < usual / PARA_GAP_RATIO:
        return away > PARA_GAP_RATIO * own
    if not own and wide and after is not None:
        if pitch <= 1.15 * _step(line, after) and pitch <= RUN_ON_GAP_RATIO * usual:
            return False
    return pitch > PARA_GAP_RATIO * usual


def _may_run_on(prev: Line, line: Line, after: Line | None, full: bool) -> bool:
    """`prev` ends in an abbreviation, and the lines after it show that the wide space is the
    paragraph's own line pitch: 'by Mr.' goes on with a name, and 'by Sgt.' / 'Doe that the' /
    'phone was ...' has a sentence over the next space as well. After an abbreviation that ends
    sentences too the line must also be `full`: 'at 9:14 p.m.' may be a paragraph of one line,
    with a blank line after it."""
    if _TITLE_END.search(prev.text):
        return True
    rank = bool(_RANK_END.search(prev.text))
    word = (line.text.split() or [""])[0]
    if ends_in_abbreviation(prev.text) and _opens_lower(line.text):
        return True  # 'between 11:02 a.m.' / 'and 11:40 a.m.'
    if rank and re.fullmatch(r"[^\W\d_][\w'’-]+\.", word) and not ends_in_abbreviation(word):
        return True  # 'by Sgt.' / 'Doe. The phone ...'
    return (
        ends_in_abbreviation(prev.text)
        and (full or rank)
        and after is not None
        and prev.size == line.size == after.size
        and not _terminal(line.text)
        and _opens_lower(after.text)
    )


def _is_title(prev: Line, line: Line, after: Line | None, left: float, right: float) -> bool:
    """A short line at the text's edge after a finished sentence, with no full stop of its own and
    a line set in under it, is a heading in the text's own type."""
    return (
        after is not None
        and not (prev.cells or line.cells or after.cells)
        and _finished(prev.text)
        and not (_terminal(line.text) or _finished(line.text))
        and line.text[:1].isupper()
        and abs(line.x0 - left) <= 2
        and after.x0 >= left + INDENT_PT
        and 2 * (line.x1 - left) < right - left
    )


def _under_title(cur: _Para, line: Line, after: Line | None, left: float, right: float) -> bool:
    """A full line set in from the text's edge, with the next one back at that edge, opens a
    paragraph under one short line in the text's own type ('Background on the Accounts')."""
    title = cur.lines[0]
    return (
        len(cur.lines) == 1
        and after is not None
        and not (title.cells or line.cells)
        and abs(title.x0 - left) <= 2
        and abs(after.x0 - left) <= 2
        and line.x0 >= left + INDENT_PT
        and title.text[:1].isupper()
        and line.text[:1].isupper()
        and 2 * (title.x1 - left) < right - left
        and title.text.rstrip()[-1:] not in ("", ",", ";")
        and not _room_left(line, after, right)
    )


def _opens_item(text: str) -> bool:
    """'a. ', 'iv) ', '(2) ', '3) ', '• ': the line opens an item of a list, or a numbered
    paragraph. Not 'week. ', which ends a sentence."""
    if _BRACKET_ITEM.match(text) or _marker(text) is not None:
        return True
    word = (text.split() or [""])[0]
    if not _ITEM.match(text):
        return False
    return len(set(word)) <= 2 or _count_value(word[:-1]) is not None


def _hangs(prev: Line, line: Line, after: Line | None, left: float, right: float) -> bool:
    """The line is the wrapped text of the item that the line before opens: that line is full, and
    this one is set in from the item's mark. A paragraph's first line may stand there too, but its
    next line is back at the text's edge, no further down than a line is."""
    if (
        not _opens_item(prev.text)
        or line.x0 <= prev.x0 + 2
        or _opens_item(line.text)
        # after 'p.m.' or 'Sgt.' the sentence may go on: joined, nothing of it is lost
        or (_stops_short(prev, line, right) and not ends_in_abbreviation(prev.text))
    ):
        return False
    return not (
        after is not None
        and abs(after.x0 - left) <= 2
        and not _opens_item(after.text)
        and _step(line, after) <= PARA_GAP_RATIO * _step(prev, line)
    )


def _first_line(
    cur: _Para, line: Line, after: Line | None, left: float, right: float, indented: bool
) -> bool:
    """After a finished sentence, the line's place shows that it opens a paragraph: it is set in
    from the lines before it, or from the text's edge with the next line back at that edge; or it
    is back at that edge after a block set in as a whole (an item, a quotation)."""
    prev = cur.lines[-1]
    # an item of a list, also of one inside a numbered paragraph, whose own second line may be
    # set in or out from its number in any way
    if (cur.label is None or prev is not cur.lines[0]) and _hangs(prev, line, after, left, right):
        return False
    if (
        len(cur.lines) >= 2
        and line.x0 >= cur.lines[1].x0 + INDENT_PT
        and line.x0 > prev.x0 + 2
        and _terminal(prev.text)
    ):
        return True
    if not _finished(prev.text) or any(ln.cells for ln in cur.lines):
        return False
    if (
        cur.label is None
        and _opens_item(cur.lines[0].text)
        and _opens_item(line.text)
        and line.x0 <= min(ln.x0 for ln in cur.lines) - INDENT_PT
    ):
        return True  # after a list, a number or a letter further out than its items'
    if len(cur.lines) == 1 and line.x0 > prev.x0 + 2 and not indented:
        return False  # the text of a number that hangs in the margin
    block = len(cur.lines) >= 2 and all(ln.x0 >= left + INDENT_PT for ln in cur.lines)
    if line.x0 < left + INDENT_PT:
        return block and abs(line.x0 - left) <= 2 and abs(cur.lines[0].x0 - prev.x0) <= 2
    if after is None or abs(after.x0 - left) > 2 or line.cells:
        return False
    if block and abs(prev.x0 - line.x0) <= 2:
        if cur.lines[0].text.lstrip()[:1] in '"“' and prev.text.rstrip()[-1:] not in '"”':
            return False  # inside a quotation
        return _room_left(prev, line, max(ln.x1 for ln in cur.lines))
    if len(cur.lines) == 1 and (abs(prev.x0 - line.x0) <= 2 or _opens_item(prev.text)):
        return True
    return abs(prev.x0 - left) <= 2


def _stops_short(prev: Line, line: Line, right: float) -> bool:
    """The line before had plain room for the next one's first word, as no wrapped line has."""
    words = line.text.split()
    if not words or not prev.text:
        return False
    word = (line.x1 - line.x0) * len(words[0]) / len(line.text)
    return right - prev.x1 > word + 6 * (prev.x1 - prev.x0) / len(prev.text)


def _next_cell(cur: _Para, line: Line) -> bool:
    """The line stands right of the line before, no higher than the row that line is in: the file
    prints each cell of a table whole, and the cell before had more lines than one. Cells set to
    the middle of their row start a line or so above the end of a taller one."""
    prev = cur.lines[-1]
    left = min(ln.x0 for ln in cur.lines) + 2
    row = next(ln for ln in reversed(cur.lines) if ln.x0 <= left)
    top = min(row.y0 - 2, prev.y0 - 1.6 * (prev.size or prev.height))
    return line.x0 >= prev.x1 - 1 and top <= line.y0 < prev.y1


def _next_column(cur: _Para, line: Line, column: list[Line]) -> bool:
    """The line opens the page's next column, and the sentence at the foot of the last one goes on
    there."""
    prev = cur.lines[-1]
    across = [ln.x1 - ln.x0 for ln in cur.lines if ln.x0 <= prev.x0 + INDENT_PT]
    return bool(
        line.x0 >= max(ln.x1 for ln in cur.lines) - 1
        and prev.size == line.size
        and not (cur.heading or line.cells or any(ln.cells for ln in cur.lines))
        and not (_is_heading(line.text) or _bold_heading(line) or _ITEM.match(line.text))
        and _marker(line.text) is None
        and len(column) > 1
        and (
            _opens_lower(line.text)
            or (
                prev.x1 - prev.x0 >= 0.75 * max(across)
                and _left_open(prev.text, line.text, cur.label is not None, True)
            )
        )
        and not (_finished(prev.text) and not _opens_lower(line.text))
    )


def _stopped_there(body: list[Line], first: Line) -> bool:
    """The page's last line, with no full stop, ends less than two thirds of the way across, and
    the next page opens with a capital: a list's last entry or a total ('Calls that day: 4'), and
    no sentence that the next page goes on with."""
    prev = body[-1]
    left, right = min(ln.x0 for ln in body), max(ln.x1 for ln in body)
    return (
        prev.x1 - left < 2 / 3 * (right - left)
        and first.text.lstrip()[:1].isupper()
        and not _UNFINISHED.search(prev.text)
        and not _TITLE_END.search(prev.text)
        and _stops_short(prev, first, right)
        and len(body) > 2
    )


def _broke_off(cur: _Para, line: Line, right: float, left: float) -> bool:
    """A finished sentence whose line stopped well short, with plain room for the next word: the
    writer ended the paragraph there, though no space and no indent shows it (asked only of a
    document whose paragraphs have no space between them). Not after a numbered paragraph, whose
    next sentence may just start on a line of its own: the cut would not be seen. Text only,
    never lines in columns or in capitals; measured against the lines of its own block when it is
    set in, and against the page's when it is not."""
    prev = cur.lines[-1]
    if (
        cur.heading
        or cur.label is not None
        or line.cells
        or any(ln.cells for ln in cur.lines)
        or not _finished(prev.text)
        or prev.text.rstrip()[-1:] in ":;"
        or _opens_lower(line.text)
        or _is_heading(line.text)
        or prev.size != line.size
        or abs(line.x0 - left) > 2
        or not line.text.strip()
    ):
        return False
    if any(ln.x0 >= left + INDENT_PT for ln in cur.lines[1:]):
        right = max(ln.x1 for ln in cur.lines)
    full = line.x1 - left >= FULL_LINE_FRAC * (right - left)  # the line itself is running text
    return full and _stops_short(prev, line, right)


def _split_page(
    page: PageText,
    body: list[Line],
    numbers: _Numbers,
    grid: float | None = None,
    opens_run_on: bool = False,
    before: str | None = None,
) -> list[_Para]:
    """Group body lines into paragraphs, each with its printed number if it has one; `numbers`
    carries the count from page to page. `grid` is the line pitch of a pleading page's numbered
    lines, which a single-spaced caption must not shrink. `opens_run_on`: the first line finishes
    the page before's last sentence (_caps_run_on), so what follows it is a paragraph of its own.
    `before` is the last line of the page before."""
    paras: list[_Para] = []
    usual = grid if grid else _usual_pitch(body)
    right = _right_edge(page, body)
    left = numbers.lefts.get(page.page, numbers.left)
    # the line before, in capitals, finished a sentence past an abbreviation (_caps_run_on), so
    # what follows is a paragraph of its own
    ended = opens_run_on and bool(_SENTENCE_END.search(body[0].text))
    # lines whose sentence ends before a raised number that stayed at their end ('that date. 3')
    marked_ends = {
        id(ln)
        for ln, n in ((page.lines[n.line], n.text) for n in page.raised)
        if ln.text.endswith(n) and _terminal(ln.text.removesuffix(n))
    }
    for k, line in enumerate(body):
        cur = paras[-1] if paras else None
        after = body[k + 1] if k + 1 < len(body) else None
        new = cur is None
        numbered = numbers.next_one(page.page, line)
        jump = not numbered and numbers.jumps(
            page.page, line, body[k - 1].text if k else before or ""
        )
        if cur is not None:
            prev = cur.lines[-1]
            pitch = _step(prev, line)
            full = _wrapped(page, body, prev, line)
            running = numbers.pitch(page.page, prev, line, usual) if full else usual
            one_number = not numbered and not jump and _one_number(prev.text, line.text)
            runs_on = one_number or (full and not _terminal(prev.text))
            open_end = runs_on or _may_run_on(prev, line, after, full)
            if (
                cur.heading
                and len(cur.lines) == 1
                and runs_on
                and _opens_lower(line.text)
                and pitch <= PARA_GAP_RATIO * usual
            ):
                cur.capitals = True  # a full line in capitals that runs on in lower case
            if pitch < 0:
                # a jump back up: to the next cell of the row, or to the next column, where the
                # sentence may go on
                new = not (_next_cell(cur, line) or _next_column(cur, line, body[k:]))
            elif (
                _set_apart(cur, line, after, running, open_end)
                # a double-spaced sentence on a page whose usual pitch is single, or a gap left
                # for a note: the words run on over it
                and not (
                    runs_on
                    and pitch <= RUN_ON_GAP_RATIO * usual
                    and prev.size == line.size
                    and (one_number or _opens_lower(line.text) or _UNFINISHED.search(prev.text))
                    and not numbered
                    and not cur.heading
                    and not _is_heading(line.text)
                )
            ):
                new = True  # blank space before the line
            elif ended or jump:
                new = True
            elif _ruled(prev, line, page.rules) and (
                _NOTE_START.match(line.text) or _NOTE_START_LIKE_ITEM.match(line.text)
            ):
                new = True  # what looks like a footnote, though read as text, ends the sentence
            elif numbered and (
                _terminal(prev.text)
                or id(prev) in marked_ends
                or numbers.apart(page.page, prev, line)
                or (numbers.last is not None and numbers.due(page.page, line))
                or (
                    # before the first number, only under a line in type of another size (a
                    # header the furniture rules missed) or when the count goes on from it
                    (
                        numbers.last is not None
                        or prev.size != line.size
                        or numbers.counts_on(page.page, line)
                    )
                    and _room_left(prev, line, right)
                )
            ):
                # the next printed paragraph number: after a finished sentence, or, once
                # numbering has started, after a line that stopped short of the margin with
                # room for the number (a paragraph cut short there shows as possibly
                # incomplete, page_break_note). A full line before "5. They ..." is a wrapped
                # sentence ("... met on January / 5. They ..."), not a new paragraph.
                new = True
            elif not one_number and (
                _first_line(cur, line, after, left, right, numbers.indented)
                or _under_title(cur, line, after, left, right)
                or _is_title(prev, line, after, left, right)
                or (not numbers.spaced and _broke_off(cur, line, right, left))
            ):
                new = True
            elif cur.heading != _is_heading(line.text) and not (
                cur.capitals or _caps_run_on(prev.text, line.text, full)
            ):
                new = True  # a heading starts or ends (a body line after a run-on capitals line
                # keeps its paragraph, as the paragraph's first line is body text)
            elif _bold_heading(line) != all(_bold_heading(ln) for ln in cur.lines):
                # a heading in bold type starts or ends, unless the words run on through it
                new = not runs_on and (line.bold or all(ln.bold for ln in cur.lines))
            elif _centred(page, prev, left) != _centred(page, line, left):
                # a heading in plain type, as its place shows
                new = _finished(prev.text) or not (_terminal(prev.text) or _opens_lower(line.text))
            ended = not new and _is_heading(line.text) and not cur.heading and _terminal(prev.text)
        if new:
            label = _marker(line.text) if numbered or jump else None
            paras.append(_Para(page.page, [line], cur is None and opens_run_on, label))
        else:
            label = None
            paras[-1].lines.append(line)
        numbers.read(page.page, line, label)
    return paras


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
    """The marks left out of the page's text, less those whose footnote is on another page, and
    those of two at once that stay ('1,2', where footnote 2 is on the next page)."""
    pairs = [n.text for n in page.raised if n.in_body and not n.value and "," in n.text]
    marks = [m for mark in (*page.marks, *pairs) for m in _marks_in(mark)]
    return frozenset(marks) - page.far_marks


def _called(above: list[Line], known: frozenset[str]) -> frozenset[str]:
    """The marks that stand in the text above a line, or were already left out of it. A
    superscript after a value ('40 m²') is none."""
    out = set(known)
    for ln in above:
        out.update(m for _, m, value in _superscripts_in(ln.text) if not value)
        out.update(_SYMBOL_MARK.findall(ln.text))
        out.update(_BRACKET_MARK.findall(ln.text))
    return frozenset(out)


def _after_values(above: list[Line]) -> frozenset[str]:
    """The superscripts above that follow a value and are no power: 'in 2026²', 'March 10²'."""
    return frozenset(
        mark
        for ln in above
        for m, mark, value in _superscripts_in(ln.text)
        if value and not _is_power(ln.text[: m.start()], mark)
    )


def _is_list(notes: list[list[Line]]) -> bool:
    """Three or more lines numbered 1, 2, 3 ...: the rows of a table in small type."""
    marks = [_opening_mark(n[0].text) or "" for n in notes]
    return (
        len(notes) >= 3
        and all(len(n) == 1 for n in notes)
        and all(not n[0].raised and n[0].text.lstrip()[0] not in _SUPERSCRIPTS for n in notes)
        and marks == [str(i) for i in range(1, len(marks) + 1)]
    )


def _counts_on(last: str | None, mark: str | None) -> bool:
    """The number is the one after the last note's."""
    return bool(
        last and mark and last.isdecimal() and mark.isdecimal() and int(mark) == int(last) + 1
    )


def _split_notes(block: list[Line], called: frozenset[str]) -> list[list[Line]]:
    """One line list per footnote. A wrapped line can open with a number too ('and lasted' / '3
    minutes'), so when the first note's mark stands in the text, every other must as well, and
    after a superscript the others are superscripts or symbols. A raised number that counts on
    from the last note opens one even if its mark is on another page. The numbers of one block
    only go up, and a plain number opens a note only where the first one's stands on its line, and
    not in the middle of a sentence when another line has the better claim to it."""
    first = _opening_marks([block])
    strict = bool(first) and first[0] in called
    superscript = block[0].text.lstrip()[0] in _SUPERSCRIPTS
    marks = [(_opening_marks([[ln]]) or [None])[0] for ln in block]
    # a line shows that it opens a note: it is raised, or stands after the end of a sentence
    shows = [
        ln.raised
        or ln.text.lstrip()[0] in _SUPERSCRIPTS
        or (k > 0 and _terminal(block[k - 1].text))
        for k, ln in enumerate(block)
    ]
    sure = {m for m, show in zip(marks[1:], shows[1:], strict=True) if show}
    notes: list[list[Line]] = [[block[0]]]
    last = marks[0]
    for ln, mark, show in zip(block[1:], marks[1:], shows[1:], strict=True):
        on = _counts_on(last, mark)
        opens = mark is not None and (
            mark in called or (ln.raised and on) if strict else _opening_mark(ln.text) is not None
        )
        if opens and mark is not None and mark.isdecimal():
            ahead = int(mark) - int(last) if last is not None and last.isdecimal() else 1
            if ahead < 1 or (
                ahead > 1 and mark not in called and (not show or ahead > MAX_SKIPPED)
            ):
                opens = False
            elif not ln.raised and abs(ln.x0 - block[0].x0) > SAME_COLUMN_PT:
                opens = False
            elif not show and mark in sure:
                opens = False
        if superscript and ln.text.lstrip()[0] not in _SUPERSCRIPTS + "*†‡§":
            opens = False
        joined_mark = len(notes[-1]) == 1 and _MARK.match(notes[-1][0].text)
        if opens and not joined_mark:
            notes.append([ln])
            last = mark
        else:
            notes[-1].append(ln)
    return notes


def _ruled(above: Line, line: Line, rules: tuple[float, ...]) -> bool:
    """A line is drawn between two lines of text."""
    return any((above.y0 + above.y1) / 2 < y < (line.y0 + line.y1) / 2 for y in rules)


def _under_rule(body: list[Line], k: int, rules: tuple[float, ...]) -> bool:
    """The nearest drawn line above body[k] stands right over it, or over the end of the page
    before's last footnote: small lines, or lines that open in the middle of a sentence."""
    for j in range(k, 0, -1):
        if _ruled(body[j - 1], body[j], rules):
            end = body[j:k]
            return not end or (
                not any(_numbered(ln) for ln in end)
                and (_smaller(end, body[:j]) or _opens_lower(end[0].text))
            )
    return False


def _numbered(line: Line) -> bool:
    """It opens as a numbered paragraph does: '2. ', '2) ', '¶ 2 ', '(2) ', '[2] '."""
    return _marker(line.text) is not None or bool(_NOTE_START_LIKE_ITEM.match(line.text))


def _footnotes(
    body: list[Line],
    known: frozenset[str] = frozenset(),
    rules: tuple[float, ...] = (),
    text_size: float | None = None,
    counted: frozenset[str] = frozenset(),
) -> tuple[list[Line], list[list[Line]]]:
    """Split a trailing footnote block off the page's body lines. It opens with a footnote mark
    and is set below a gap, or a drawn line, and smaller than the body. When its mark stands in
    the text above (or in `known`, the marks already left out of it), one sign is enough: small
    type, a drawn line above it, or a raised mark; for '*' a gap or tighter lines than the
    body's, and for a plain number both. Lines numbered as paragraphs are ('2. Times') are
    footnotes only in type smaller than the page's and than the document's text (`text_size`):
    a footnote read as a paragraph can be seen, a paragraph read as a footnote is lost. Returns
    the body lines and one line list per note; a rule drawn in underscores between them is in
    neither."""
    usual = _usual_pitch(body)
    # the marks in the text above each line, gathered once: a page can open every line with a number
    marked: list[frozenset[str]] = [frozenset(known)]
    valued: list[frozenset[str]] = [frozenset()]
    if any(_NOTE_START.match(ln.text) or _NOTE_START_LIKE_ITEM.match(ln.text) for ln in body):
        for ln in body:
            marked.append(marked[-1] | _called([ln], frozenset()))
            valued.append(valued[-1] | _after_values([ln]))
    # rows of a small table right above the notes can open with the same numbers: of two blocks
    # with one mark, the lower is the footnotes', if it is set off as they are; so is one whose
    # number is lower, as footnotes count up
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
        if _smaller(block[-1:], block[:1]):
            continue  # the page ends in smaller type than this: the footnotes start further down
        called = marked[end]
        maybe = called | valued[end]
        mark = _opening_marks([block])[0]
        if mark not in maybe and above[-1].cells and all(ln.cells for ln in block):
            continue  # the numbered rows of a table, with lines drawn between them
        gap = _step(above[-1], block[0]) > PARA_GAP_RATIO * usual
        small = _smaller(block, above)
        if mark in called and text_size and all(ln.size for ln in block):
            # under a table or a quotation in small type
            small = small or max(ln.size or 0 for ln in block) < NOTE_SIZE_RATIO * text_size
        if any(_numbered(ln) for ln in block):
            size = max((ln.size or 0.0) for ln in block)
            if not small or (text_size and size >= NOTE_SIZE_RATIO * text_size):
                continue
        opening = block[1:2] if len(block) > 1 and _MARK.match(text) else block[:1]
        if not small and (
            any(_smaller(opening, [ln]) for ln in block)
            or any(
                _step(a, b) > PARA_GAP_RATIO * usual and not _NOTE_START.match(b.text)
                for a, b in zip(block, block[1:], strict=False)
            )
        ):
            continue  # the text goes on below, larger or after a gap: a table's note
        raised = block[0].raised or text.lstrip()[0] in _SUPERSCRIPTS
        if len(block) > 1 and _MARK.match(text):  # a raised mark read as a line of its own
            raised = raised or _smaller(block[:1], block[1:2], marks=True)
        ruled = end < k or _under_rule(body, k, rules)
        steps = sorted(_step(a, b) for a, b in zip(block, block[1:], strict=False))
        tight = bool(steps) and (steps[3 * len(steps) // 4] * PARA_GAP_RATIO < _usual_pitch(above))
        if mark in called:
            signs = gap + tight + 2 * (small or ruled or raised) + (text.lstrip()[0] in "*†‡§")
            if signs < 2:
                continue
        elif not (small and (gap or ruled)) or (like_item and mark not in maybe):
            continue
        elif not (mark in maybe or ruled or raised) and (
            mark not in counted or any(ln.cells for ln in block)
        ):
            continue  # a table's row, a statute or a message in small type opens so too
        if mark not in maybe and _is_list(_split_notes(block, maybe)):
            continue
        # a line that goes on with the note above it is no other note under the same drawn line
        over = ruled and (_ruled(above[-1], block[0], rules) or _terminal(above[-1].text))
        blocks.append((k, end, mark, gap or raised or over))
    for i, (k, end, mark, _) in enumerate(blocks):
        if not any(
            set_off and (m == mark or (m.isdecimal() and mark.isdecimal() and int(m) < int(mark)))
            for _, _, m, set_off in blocks[i + 1 :]
        ):
            return body[:end], _split_notes(body[k:], marked[end] | valued[end])
    return body, []


def _note_run_on(
    page: PageText,
    body: list[Line],
    note: list[Line],
    before: list[Line],
    own: list[Line] | None = None,
) -> tuple[list[Line], list[Line]]:
    """The end of `note`, the page before's last footnote, printed at this page's foot with no
    mark of its own: lines in that note's type, none of them numbered as a paragraph. Under a
    drawn line they are smaller than the text (`before`: the page before's), or go on in lower
    case with a sentence the note left open. With no such line they are smaller, stand below a
    gap at the foot of the page, and the note stopped mid-sentence. `own`: the first footnote that
    opens on this page. The run-on ends right above it, as close as the lines of one footnote, and
    no line is drawn between them. Returns the body and those lines."""
    sizes = [ln.size for ln in note if not _MARK.match(ln.text)]
    if not body or not sizes or None in sizes:  # no body: a page of photographs, or a blank one
        return body, []
    size = max(sizes)  # type: ignore[type-var]
    top = len(body)
    while top > 1 and not _numbered(body[top - 1]):
        z = body[top - 1].size
        if z is None or not NOTE_SIZE_RATIO * size < z < size / NOTE_SIZE_RATIO:  # type: ignore[operator]
            break
        top -= 1
    starts = range(len(body) - 1, top - 1, -1)
    small = {k for k in starts if _smaller(body[k:], [*before, *body[:k]])}
    left_open = not _terminal(note[-1].text)
    for k in starts:
        if _ruled(body[k - 1], body[k], page.rules):
            if k in small or (left_open and _opens_lower(body[k].text)):
                return body[:k], body[k:]
            break
    if own:
        if _ruled(body[-1], own[0], page.rules) or any(ln.cells for ln in body[top:]):
            return body, []
        near = OWN_NOTE_PITCH * (own[0].size or 0.0)
        k = len(body)
        # notes may stand a little apart, which a sentence left open runs up to
        if left_open and k > top and _step(body[-1], own[0]) <= 1.5 * near:
            k -= 1
        while k > top and _step(body[k - 1], body[k] if k < len(body) else own[0]) <= near:
            k -= 1
        if k < len(body) and _step(body[-1], own[0]) > near and not _opens_lower(body[k].text):
            return body, []
        if k in small and (
            _step(body[k - 1], body[k]) > PARA_GAP_RATIO * _usual_pitch(body[k:] + own)
        ):
            return body[:k], body[k:]
        return body, []
    at_foot = body[-1].y1 >= FOOT_FRAC * page.height
    if not left_open or not at_foot or _WEB_ADDRESS_END.search(note[-1].text):
        return body, []
    usual = _usual_pitch(body)
    for k in sorted(small, reverse=True):
        end = k
        while end and _RULE.match(body[end - 1].text):
            end -= 1
        if (
            end
            and _step(body[end - 1], body[k]) > PARA_GAP_RATIO * usual
            and body[end - 1].text.rstrip()[-1:] != ":"  # what follows is a quotation
        ):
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
    if _one_number(prev, first):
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
    aside: bool = False  # a line set apart from the page's text (_in_flow)


RUN_TO_START_MID_DOCUMENT = 3  # numbers in a row that let numbering start above 1


def _first_marker(numbers: list[int]) -> int | None:
    """Where printed paragraph numbering starts, when it does not start at 1. An excerpt
    ('paragraphs 1 to 20 omitted') opens at 21; it counts only if the numbers after it run on
    (21, 22, 23), so a wrapped line that happens to start with '2.' never starts numbering.
    `numbers`: the document's own count (_longest_count), so a '1.' elsewhere (a footnote, a
    list) does not make it start at 1."""
    numbers = sorted(set(numbers))
    if not numbers or numbers[0] == 1:
        return None
    for i, n in enumerate(numbers):
        run = list(range(n, n + RUN_TO_START_MID_DOCUMENT))
        if numbers[i : i + RUN_TO_START_MID_DOCUMENT] == run:
            return n
    return None


def _heads_a_page(line: Line) -> bool:
    """A line that opens a page and is no sentence going on: a heading, an item, a table row."""
    text = line.text.strip()
    title = len(text) < 80 and not _terminal(text) and text[:1].isupper()
    return bool(
        _is_heading(text)
        or _bold_heading(line)
        or line.cells
        or _ITEM.match(text)
        or _BRACKET_ITEM.match(text)
        or _marker(text) is not None
        or (title and all(w[:1].isupper() or len(w) <= 3 for w in text.split()))
    )


def _goes_on(
    prev: str, line: Line, label: str | None, full: bool, numbers: _Numbers, left: float
) -> bool:
    """Whether a page's first line goes on with the paragraph at the foot of the page before:
    the sentence was left open (_left_open), or the layout says so. In a document whose
    paragraphs open with an indent, a line at the text's edge after a full last line goes on
    with the paragraph, and an indented line after a finished sentence opens one."""
    ended = bool(_SENTENCE_END.search(prev)) and not _TITLE_END.search(prev)
    set_in = line.x0 >= left + INDENT_PT
    if numbers.indented and ended and set_in and not _opens_lower(line.text):
        return False
    if _left_open(prev, line.text, label is not None, full):
        return True
    return numbers.indented and ended and full and abs(line.x0 - left) <= 2


def _in_flow(body: list[Line], height: float) -> tuple[list[Line], list[Line]]:
    """The page's text, and the few lines near its edge that the file prints out of their place:
    after the text and above all of it, or before the text and below all of it. A stamp or a
    header that is not known as one would part a paragraph that runs over the page's end, and hide
    the footnotes at its foot."""
    for n in range(min(MAX_STRAYS, len(body) - 1), 0, -1):
        text, last = body[:-n], body[-n:]
        if max(ln.y1 for ln in last) <= min(EDGE_FRAC * height, *(ln.y0 for ln in text)):
            return text, last
        first, text = body[:n], body[n:]
        foot = (1 - EDGE_FRAC) * height
        if min(ln.y0 for ln in first) >= max(foot, *(ln.y1 for ln in text)):
            return text, first
    return body, []


def segment(
    pages: tuple[PageText, ...],
    furniture: set[tuple[int, int]],
    unread: frozenset[int] = frozenset(),
) -> list[_Row]:
    """Every paragraph, in reading order. No paragraph runs on past an `unread` page, and the
    printed numbers may go on from any number after one."""
    notes: list[list[tuple[PageText, list[Line]]]] = []  # each footnote's part on each page
    bodies: list[tuple[PageText, list[Line]]] = []
    aside: dict[int, list[Line]] = {}  # each page's lines printed outside its text (_in_flow)
    alone: list[tuple[PageText, Line]] = []  # such lines of a page with footnotes only
    for p in pages:
        body = [ln for k, ln in enumerate(p.lines) if (p.page, k) not in furniture]
        body, strays = _in_flow(body, p.height)
        aside[p.page] = strays
        body, page_notes = _footnotes(body, _known_marks(p), p.rules, p.text_size, p.counted)
        if notes:
            last_page, last_lines = notes[-1][-1]
            if last_page.page == p.page - 1:
                before = bodies[-1][1] if bodies and bodies[-1][0] is last_page else []
                body, run_on = _note_run_on(
                    p, body, last_lines, before, page_notes[0] if page_notes else None
                )
                if run_on:
                    notes[-1].append((p, run_on))
        notes += [[(p, n)] for n in page_notes]
        if body:
            bodies.append((p, body))
        else:
            alone += [(p, ln) for ln in aside.pop(p.page)]
    numbers = _Numbers([(p.page, b) for p, b in bodies])
    out: list[_Row] = []
    para_no = number = 0  # the last number given, and that of the paragraph being read
    label: str | None = None
    prev_text: str | None = None
    before: tuple[PageText, list[Line]] | None = None  # the last page with body lines
    for p, body in bodies:
        if before is not None and any(before[0].page < n < p.page for n in unread):
            before = prev_text = None
            numbers.skip_to(p.page)
        numbered = sorted((p.lines[k] for k in _line_numbers(p)), key=lambda ln: ln.y0)
        grid = _usual_pitch(numbered) if numbered else None
        full = before is not None and _wrapped(*before, before[1][-1], body[0])
        opens_run_on = (
            prev_text is not None
            and before is not None
            and not numbers.next_one(p.page, body[0])
            and _caps_run_on(prev_text, body[0].text, full)
        )
        last = before[1][-1] if before else None
        paras = _split_page(p, body, numbers, grid, opens_run_on, last and last.text)
        for i, para in enumerate(paras):
            first = para.lines[0]
            continues = (
                i == 0
                and prev_text is not None
                and last is not None
                and para.label is None
                and not (before and _stopped_there(before[1], first))
                and (
                    opens_run_on
                    or (
                        _goes_on(prev_text, first, label, full, numbers, numbers.lefts[p.page])
                        and not _is_heading(prev_text)
                        and not _is_heading(first.text)
                        and (not _finished(prev_text) or not _heads_a_page(first))
                        and not (_bold_heading(last) and not first.bold)
                    )
                )
            )
            if not continues:
                para_no = number = para_no + 1
                m = _MARKER.match(first.text) if para.label is not None else None
                label = m and (m.group(1) or m.group(2))
            start, end = first.start, para.lines[-1].end
            text = p.text[start:end]
            out.append(_Row(p.page, number, label, start, end, text, p.ocr))
            prev_text = text
            # a stamp comes after the page's first paragraph, so that it stands neither before
            # the title nor between two parts of one paragraph
            for ln in aside[p.page] if i == 0 else ():
                para_no += 1
                out.append(_Row(p.page, para_no, None, ln.start, ln.end, ln.text, p.ocr, True))
        before = (p, body)
    for p, ln in alone:
        para_no += 1
        out.append(_Row(p.page, para_no, None, ln.start, ln.end, ln.text, p.ocr, True))
    # Footnotes are paragraphs of their own, numbered after the body so a paragraph that runs on
    # past a footnote block keeps one number.
    for parts in notes:
        para_no += 1
        for p, lines in parts:
            start, end = lines[0].start, lines[-1].end
            out.append(_Row(p.page, para_no, None, start, end, p.text[start:end], p.ocr))
    return out


def _all_not_read(seen: list[_Read]) -> tuple[NotRead, ...]:
    """What the pages show and no paragraph holds, in the order of the pages."""
    return tuple(
        x
        for i, r in enumerate(seen, start=1)
        for x in (*r.not_read, *(NotRead(i, pdf_page.SIDEWAYS, t) for t in r.across))
    )


def _typed_in(
    rows: list[_Row], pages: tuple[PageText, ...], seen: list[_Read]
) -> tuple[tuple[int, int, str], ...]:
    """The words of each paragraph that were typed into a form field or over the page: a segment's
    place is that of the line it became part of."""
    out = []
    for r in rows:
        lines = [ln for ln in pages[r.page - 1].lines if r.start <= ln.start < r.end]
        for t in seen[r.page - 1].typed:
            x, y, text = (t[0] + t[2]) / 2, (t[1] + t[3]) / 2, t[4].strip()
            if any(
                ln.x0 - 1 <= x <= ln.x1 + 1 and ln.y0 - 1 <= y <= ln.y1 + 1 and text in ln.text
                for ln in lines
            ):
                out.append((r.page, r.para_no, text))
    return tuple(out)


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
            pdf.init_forms()  # before any page is opened, for the words typed into its fields
            pages, seen = extract_pages(pdf, self.ocr)
            try:
                meta_title = pdf.get_metadata_value("Title")
            except UnicodeDecodeError:  # half a character in the file's own title
                meta_title = ""
        finally:
            pdf.close()

        furniture = find_furniture(pages)
        not_read = _all_not_read(seen)
        unread = tuple(x.page for x in not_read if x.what in pdf_page.WHOLE_PAGE)
        rows = segment(pages, furniture, frozenset(unread))
        if not rows and not_read:
            said = " ".join(pdf_page.sentences(not_read))
            raise GovDocIngestError(f"no paragraph could be read from {path.name}. {said}")
        ocr_pages = tuple(p.page for p in pages if p.ocr)

        key = sha[:16]
        version = f"{PARSER_VERSION} pdfium-{PDFIUM_INFO}"
        if ocr_pages:
            version += f" ocr:tesseract-{self.ocr.version()}:{self.ocr.language}:pages=" + ",".join(
                str(n) for n in ocr_pages
            )
        if unread:
            version += " not-read:pages=" + ",".join(map(str, unread))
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
        held: dict[int, list[_Row]] = {}
        for r in rows:
            held.setdefault(r.page, []).append(r)
        # every line is in a paragraph or in this list
        dropped = (
            tuple(
                (p.page, ln.text)
                for p in pages
                for k, ln in enumerate(p.lines)
                if (p.page, k) in furniture
                or not any(r.start <= ln.start < r.end for r in held.get(p.page, []))
            )
            + marks
        )
        numbers = tuple(
            (p.page, p.lines[k].text)
            for p in pages
            for k in sorted(_line_numbers(p))
            if (p.page, k) in furniture
        )
        raised = tuple(
            (r.page, r.para_no, n.text)
            for r in rows
            for n in pages[r.page - 1].raised
            if r.start <= pages[r.page - 1].lines[n.line].start < r.end
        )
        return GovDocIngestResult(
            source, govdoc, paragraphs, pages, ocr_pages, dropped, marks, numbers, raised,
            tuple(r.para_no for r in rows if r.aside), not_read, _typed_in(rows, pages, seen),
        )  # fmt: skip

    def ingest_full(self, path: Path, conn: sqlite3.Connection) -> GovDocIngestResult:
        """Parse and write sources, govdocs and govdoc_paragraphs in one transaction.

        Re-importing the same file returns what is stored if today's parse matches it,
        and raises AlreadyImportedError if it does not (the parser changed).
        """
        result = self.parse(path)  # refuses bytes other than expected_sha256 before parsing
        stored = load(conn, result.govdoc.id)
        if stored is not None:
            govdoc, paragraphs = stored
            # a footnote or a paragraph that runs over pages is not in the order of the pages
            now = sorted(result.paragraphs, key=lambda p: (p.page, p.para_no))
            if govdoc != result.govdoc or paragraphs != now:
                raise AlreadyImportedError(
                    f"{path.name} was imported before as {govdoc.id} and parses differently "
                    f"now ({PARSER_VERSION}); refusing to overwrite stored paragraphs"
                )
            return GovDocIngestResult(
                result.source,
                govdoc,
                result.paragraphs,
                result.pages,
                result.ocr_pages,
                result.furniture,
                result.marks,
                result.line_numbers,
                result.raised,
                result.aside,
                result.not_read,
                result.typed,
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
            # The document's rows, bound to the audit log, so a bundle can check them, with the
            # raised numbers that stay in the text and the lines set apart from it, which the
            # stored text cannot show.
            raised = [{"page": p, "para_no": n, "number": t} for p, n, t in result.raised]
            typed = [{"page": p, "para_no": n, "text": t[:200]} for p, n, t in result.typed]
            missed = [
                {"page": x.page, "what": x.what, **({"text": x.text[:500]} if x.text else {})}
                for x in result.not_read
            ]
            seen = {
                RAISED: raised,
                ASIDE: list(result.aside),
                pdf_page.TYPED: typed,
                pdf_page.NOT_READ: missed,
            }
            rows_digest.log(conn, s.imported_at_utc, s.id, **{k: v for k, v in seen.items() if v})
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
            return start
        start = para_no
    return rows[0][0] + 1  # every paragraph opens so: numbers, and no footnotes without a text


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


def _row_shape(line: str) -> list[str]:
    """A line's words with every name as one mark and every digit as another; none for a line that
    does not look like a table's row."""
    words = [re.sub(r"[^\W\d_]+", "a", re.sub(r"\d+", "0", w)) for w in line.split()]
    numbers = sum("0" in w for w in words)
    return words if len(words) > 2 and numbers and not _SENTENCE_END.search(line) else []


def _is_open_list(text: str) -> bool:
    """The paragraph ends with a list or a table whose lines have no full stops: an item, or
    lines under words that end in a colon, or the last row of a table."""
    lines = text.rstrip().split("\n")
    if len(re.split(r" {2,}", lines[-1].strip())) > 2:
        return True  # its cells stand apart; a table has no full stops
    if len(lines) > 1 and (row := _row_shape(lines[-1])) and row == _row_shape(lines[-2]):
        return True  # "REYES DIAZ Mar 5 9:05 PM" under another line built like it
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
        last = re.sub(r";\s*(?:and|or)$", ";", a.last.rstrip())[-1:]
        listed = last in ("", ":") or (
            last == ";" and (_opens_lower(a.first) or _is_open_list(a.last))
        )
        if listed and a.last_page == b.first_page:
            return CutEnds()  # a list under its opening words, or its next item
        abbreviated = bool(_ABBREVIATION_END.search(a.last))
        return CutEnds(True, unfinished or abbreviated or last in _CLOSERS or last == ";")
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
    everything = _body_paragraphs(conn, govdoc_id)
    aside = _aside(conn, govdoc_id)
    paras = [p for p in everything if p.para_no not in aside]
    opens: set[int] = set()
    ends: set[int] = set()
    for a, b in zip(paras, paras[1:], strict=False):
        cut = _cut_between(a, b)
        if cut.ends:
            ends.add(a.para_no)
        if cut.opens:
            opens.add(b.para_no)
    ends |= _goes_on_aside(everything, aside)
    if paras and paras[-1].label is not None and _unfinished(paras[-1].last):
        ends.add(paras[-1].para_no)
    for i, p in enumerate(everything):  # such a line is read beside the paragraphs it stands by
        if p.para_no in aside:
            cut = _cut_at(everything, i)
            opens |= {p.para_no} if cut.opens else set()
            ends |= {p.para_no} if cut.ends else set()
    return {n: CutEnds(n in opens, n in ends) for n in sorted(opens | ends)}


def _goes_on_aside(everything: list[_BodyPara], aside: frozenset[int]) -> set[int]:
    """The paragraphs (by para_no) that a line set apart may go on with, in the middle of their
    sentence: what looks like a stamp can be a paragraph's own last line. Such a line opens in
    lower case, and stands at the foot of its page or, at the head, after the page before."""
    out: set[int] = set()
    text = [p for p in everything if p.para_no not in aside]
    for s in everything:
        if s.para_no not in aside or not _opens_lower(s.first):
            continue
        before = [p for p in text if p.first_page < s.first_page][-1:]
        here = [p for p in text if p.first_page == s.first_page][-1:]
        out |= {p.para_no for p in before + here if _cut_between(p, s).ends}
    return out


def _cut_at(paras: list[_BodyPara], i: int) -> CutEnds:
    """`cut_ends` for one paragraph, read from it and its two neighbours only: the screens ask
    for it once a claim, and judging the whole document each time made a claim page slow."""
    opens = i > 0 and _cut_between(paras[i - 1], paras[i]).opens
    if i + 1 < len(paras):
        return CutEnds(opens, _cut_between(paras[i], paras[i + 1]).ends)
    return CutEnds(opens, paras[i].label is not None and _unfinished(paras[i].last))


def in_the_text(conn: sqlite3.Connection, govdoc_id: str) -> list[_BodyPara]:
    """The document's paragraphs in order, without its footnotes and the lines set apart."""
    aside = _aside(conn, govdoc_id)
    return [p for p in _body_paragraphs(conn, govdoc_id) if p.para_no not in aside]


def _logged(conn: sqlite3.Connection, govdoc_id: str) -> dict:
    """What the document's import logged beside its rows."""
    row = conn.execute("SELECT source_id FROM govdocs WHERE id = ?", (govdoc_id,)).fetchone()
    return (rows_digest.entry(conn, row[0]) if row else None) or {}


def _aside(conn: sqlite3.Connection, govdoc_id: str) -> frozenset[int]:
    """The para_nos of the lines set apart from a page's text. A stamp between two paragraphs
    must not hide that the second may be the rest of the first."""
    return frozenset(_logged(conn, govdoc_id).get(ASIDE, ()))


def _raised_numbers(conn: sqlite3.Connection, govdoc_id: str, para_no: int) -> dict[int, list[str]]:
    """page -> the raised numbers in the paragraph's text there, as its import logged them."""
    out: dict[int, list[str]] = {}
    for n in _logged(conn, govdoc_id).get(RAISED, []):
        if n["para_no"] == para_no and n["number"] not in out.setdefault(n["page"], []):
            out[n["page"]].append(n["number"])
    return out


def _typed_words(conn: sqlite3.Connection, govdoc_id: str, para_no: int) -> list[str]:
    """The words in the paragraph that its import logged as typed into a field or over the page."""
    items = _logged(conn, govdoc_id).get(pdf_page.TYPED, [])
    return [x["text"] for x in items if x["para_no"] == para_no]


def _by_label(label: str | None, unknown: str) -> str:
    """The paragraph by its number. A label with no digit in it is not one Mabillon would print in
    a sentence of its own."""
    known = label is not None and len(label) <= 8 and re.search(r"\d", label)
    return f"paragraph {label}" if known else unknown


def page_break_note(conn: sqlite3.Connection, paragraph_id: str) -> str | None:
    """A warning for a paragraph whose reading is a layout guess: parts joined across a page
    break by anything but a sentence running on in lower case; a paragraph that opens or ends
    mid-sentence (cut short, perhaps, by a page break or a misread line); one with no number
    at the top of a page, after a numbered paragraph that ended a sentence at the foot of the
    page before, which may be the rest of it; one whose number another paragraph has too; or one
    that holds a raised number, which reads as a number of the sentence and may be a footnote's
    mark. None when none of these."""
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
    body = in_the_text(conn, row[0])
    if all(p.para_no != row[1] for p in body):  # a stamp, read beside the paragraphs it stands by
        body = _body_paragraphs(conn, row[0])
    at = next((i for i, p in enumerate(body) if p.para_no == row[1]), None)
    cut = CutEnds() if at is None else _cut_at(body, at)
    if row[1] in _goes_on_aside(_body_paragraphs(conn, row[0]), _aside(conn, row[0])):
        cut = CutEnds(cut.opens, True)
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
                f" rest of {_by_label(before.label, 'the one before it')}; check the printed pages"
            )
    twice = [p for p in body if at is not None and p.label and p.label == body[at].label]
    others_at = sorted({p.first_page for p in twice if p.para_no != row[1]})
    if others_at:
        notes.append(
            f"another paragraph, on page {' and '.join(map(str, others_at))}, is also"
            f" {_by_label(body[at or 0].label, 'numbered the same')}; check the printed pages"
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
    missed = {
        x.page for x in pdf_page.of_entry(_logged(conn, row[0])) if x.what in pdf_page.WHOLE_PAGE
    }
    here_ends, next_opens = (
        parts[-1][0],
        body[at + 1].first_page if at is not None and later else None,
    )
    if here_ends + 1 in missed and at is not None and next_opens != here_ends:
        notes.append(
            f"may go on on page {here_ends + 1}, which was not read; check the printed page"
        )
    if typed := _typed_words(conn, *row):
        words = ", ".join(f'"{t[:60]}{"…" if len(t) > 60 else ""}"' for t in typed[:3])
        more = f" and {len(typed) - 3} more" if len(typed) > 3 else ""
        notes.append(
            f"holds words typed into the PDF's form or over its page: {words}{more};"
            " check the printed page"
        )
    for page, numbers in _raised_numbers(conn, *row).items():
        *others, n = numbers
        notes.append(
            f"raised numbers, {', '.join(others)} and {n}, stand in sentences on page {page} and"
            " may be footnotes' marks; check the printed page"
            if others
            else f"a raised number, {n}, stands in a sentence on page {page} and may be a"
            " footnote's mark; check the printed page"
        )
    return "; ".join(notes) or None
