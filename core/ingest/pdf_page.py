"""What a PDF page shows beside its own lines of text, for the government document reader.

- Which way its text runs. A landscape page is often stored as a portrait page and turned, so
  its lines run up the paper. `Turn` gives every box as the reader of the page sees it.
- The words typed into its form fields or on top of it (`lay_down`). They are drawn by
  annotations, which the page's own text does not hold.
- What stays unread (`NotRead`): a scan with no text recognition, a picture in a typed page, words
  printed across the lines, a stamp or a signature laid over the page, check boxes. The import logs
  each with its page, and the screens say so (`sentences`).

A page is changed in memory only: the input file is read once and never written.
"""

from __future__ import annotations

import ctypes
import math
import sqlite3
from collections import Counter
from collections.abc import Iterable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass

import pypdfium2 as pdfium
import pypdfium2.raw as pdfium_c

from core.ingest import rows_digest

NOT_READ = "not_read"  # the key of these in the import's audit-log entry (import.rows)
TYPED = "typed_in"  # and of the words typed into form fields or on top of the page

SCAN, NO_WORDS, PICTURE = "scan", "no words", "picture"
SIDEWAYS, STAMP, SIGNATURE = "sideways", "stamp", "signature"
BOXES, HIDDEN = "check boxes", "hidden field"
WHOLE_PAGE = frozenset({SCAN, NO_WORDS})  # nothing of the page but a stamp was read

PICTURE_MIN = 0.05  # a picture this share of the page can hold words; a signature is smaller
PICTURE_READ = 50  # with this many letters of text over it, a picture's own words are read
INK_MIN = 0.003  # this share of a page's dots is dark where it shows more than specks
LINES_TURNED = 4  # a page with words upright is read turned only for this many lines or more
UPRIGHT = 10.0  # letters within this many degrees of the page's lines stand on them

Box = tuple[float, float, float, float]  # left, bottom, right, top


@dataclass(frozen=True)
class NotRead:
    page: int
    what: str
    text: str = ""  # the words, where the file holds them


# ---------------------------------------------------------------- which way a page is turned


@dataclass(frozen=True)
class Turn:
    """The page's own coordinates as its reader sees them, the text's lines running across.
    `ccw`: how far the lines are turned in the file, counter-clockwise."""

    ccw: int
    left: float
    bottom: float
    wide: float  # the size of the page as stored
    high: float

    @property
    def size(self) -> tuple[float, float]:
        return (self.wide, self.high) if self.ccw % 180 == 0 else (self.high, self.wide)

    def point(self, x: float, y: float) -> tuple[float, float]:
        x, y = x - self.left, y - self.bottom
        if self.ccw == 90:
            return y, self.wide - x
        if self.ccw == 180:
            return self.wide - x, self.high - y
        if self.ccw == 270:
            return self.high - y, x
        return x, y

    def box(self, left: float, bottom: float, right: float, top: float) -> Box:
        (x0, y0), (x1, y1) = self.point(left, bottom), self.point(right, top)
        return min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1)


def _stored(page: pdfium.PdfPage) -> Box:
    """The part of the stored page that is shown."""
    m, c = page.get_mediabox(), page.get_cropbox()
    left, bottom = max(m[0], c[0]), max(m[1], c[1])
    right, top = min(m[2], c[2]), min(m[3], c[3])
    if right <= left or top <= bottom:
        left, bottom, right, top = m
    return left, bottom, right, top


def turn_by(page: pdfium.PdfPage, ccw: int) -> Turn:
    left, bottom, right, top = _stored(page)
    return Turn(ccw % 360, left, bottom, right - left, top - bottom)


def letter_angle(tp: pdfium.PdfTextPage, i: int) -> float:
    """How far the letter's line is turned in the file, in degrees counter-clockwise. PDFium's own
    angle counts an italic's slant as a turn, so the way the line runs is read instead."""
    m = pdfium_c.FS_MATRIX()
    if not pdfium_c.FPDFText_GetMatrix(tp.raw, i, m):
        return -math.degrees(pdfium_c.FPDFText_GetCharAngle(tp.raw, i)) % 360
    return math.degrees(math.atan2(m.b, m.a)) % 360


def shown(page: pdfium.PdfPage) -> Turn:
    """The page as a screen shows it, for a scan."""
    return turn_by(page, page.get_rotation())


def turn_of(tp: pdfium.PdfTextPage, page: pdfium.PdfPage) -> Turn:
    """The way most of the page's letters stand; the way it is shown when it has none, or when no
    more than a line or two, such as a stamp up the margin, stands another way."""
    ways: Counter[int] = Counter()
    feet: dict[int, set[int]] = {}  # where the lines that run each way stand
    x, y = ctypes.c_double(), ctypes.c_double()
    for i in range(tp.count_chars()):
        if pdfium_c.FPDFText_IsGenerated(tp.raw, i) != 1:
            angle = letter_angle(tp, i)
            quarter = round(angle / 90) * 90 % 360
            if off_line(angle, quarter) <= UPRIGHT:
                ways[quarter] += 1
                if pdfium_c.FPDFText_GetCharOrigin(tp.raw, i, x, y):
                    foot = x.value if quarter % 180 else y.value
                    feet.setdefault(quarter, set()).add(round(foot / 6))
    as_shown = page.get_rotation()
    if ways[as_shown]:
        for way in [w for w in ways if w != as_shown and len(feet.get(w, ())) < LINES_TURNED]:
            del ways[way]
    if not ways.total():
        return shown(page)
    most = max(ways.values())
    return turn_by(page, as_shown if ways[as_shown] == most else
                   next(way for way, n in ways.items() if n == most))  # fmt: skip


@contextmanager
def held_upright(page: pdfium.PdfPage, turn: Turn) -> Iterator[None]:
    """The page as its lines run across, for as long as its text is read: PDFium puts words in
    order, and spaces between them, by how the page is shown."""
    was = page.get_rotation()
    if was == turn.ccw:
        yield
        return
    page.set_rotation(turn.ccw)
    try:
        yield
    finally:
        page.set_rotation(was)


def off_line(angle: float, ccw: float) -> float:
    """The degrees between a letter and lines turned that far."""
    return abs((angle - ccw + 180) % 360 - 180)


# ---------------------------------------------------------------- pictures and drawn marks


def _on_page(obj: pdfium.PdfObject) -> Box:
    """An object's place on the page: inside a form it is given in the form's own coordinates."""
    left, bottom, right, top = obj.get_bounds()
    corners = [(left, bottom), (left, top), (right, bottom), (right, top)]
    form = obj.container
    while form is not None:
        m = form.get_matrix()
        corners = [(m.a * x + m.c * y + m.e, m.b * x + m.d * y + m.f) for x, y in corners]
        form = form.container
    xs, ys = [x for x, _ in corners], [y for _, y in corners]
    return min(xs), min(ys), max(xs), max(ys)


def pictures(page: pdfium.PdfPage, turn: Turn) -> list[Box]:
    """The place of each picture, inside the page's edges."""
    wide, high = turn.size
    out = []
    for obj in page.get_objects(filter=[pdfium_c.FPDF_PAGEOBJ_IMAGE]):
        try:
            left, bottom, right, top = turn.box(*_on_page(obj))
        except pdfium.PdfiumError:
            continue
        left, right = max(left, 0.0), min(right, wide)
        bottom, top = max(bottom, 0.0), min(top, high)
        if right > left and top > bottom:
            out.append((left, bottom, right, top))
    return out


def area(box: Box) -> float:
    return (box[2] - box[0]) * (box[3] - box[1])


def shows_marks(page: pdfium.PdfPage) -> bool:
    """The page is not blank: more than a few specks are printed on it."""
    drawn = page.render(scale=0.5, grayscale=True, may_draw_forms=False)
    held, dots = bytes(drawn.buffer), Counter[int]()
    for row in range(drawn.height):  # a row can end in bytes that are no dots
        dots.update(held[row * drawn.stride : row * drawn.stride + drawn.width])
    paper = dots.most_common(1)[0][0]
    other = sum(n for shade, n in dots.items() if abs(shade - paper) > 40)
    return other > INK_MIN * dots.total()


# ---------------------------------------------------------------- words typed over the page


@dataclass(frozen=True)
class Typed:
    """A form field or a typed note, by its place in the file's own coordinates."""

    box: Box
    kind: str  # TYPED, or the reason its words stay out of the paragraphs
    value: str = ""  # the words the file keeps for it, beside what it draws


_TEXT_FIELDS = (pdfium_c.FPDF_FORMFIELD_TEXTFIELD, pdfium_c.FPDF_FORMFIELD_COMBOBOX)
_BUTTONS = (pdfium_c.FPDF_FORMFIELD_CHECKBOX, pdfium_c.FPDF_FORMFIELD_RADIOBUTTON)
_NOT_SHOWN = pdfium_c.FPDF_ANNOT_FLAG_HIDDEN | pdfium_c.FPDF_ANNOT_FLAG_NOVIEW


def _words(get) -> str:  # noqa: ANN001 - a PDFium call that fills a buffer
    n = get(None, 0)
    if n <= 2:
        return ""
    buf = ctypes.create_string_buffer(n)
    get(ctypes.cast(buf, ctypes.POINTER(pdfium_c.FPDF_WCHAR)), n)
    text = buf.raw[: n - 2].decode("utf-16-le", "replace")
    return text.replace("\r\n", "\n").replace("\r", "\n").strip("\n\x00 ")


def lay_down(pdf: pdfium.PdfDocument, page: pdfium.PdfPage) -> tuple[list[Typed], bool]:
    """The fields and typed notes of the page, and whether any now stands in the page's own
    content, where its text is read once the page is opened again. A check box draws its mark as a
    letter, and a list all its choices, so neither is laid down."""
    form = pdf.formenv.raw if pdf.formenv else None
    out: list[Typed] = []
    drawn = False
    for i in reversed(range(pdfium_c.FPDFPage_GetAnnotCount(page.raw))):
        a = pdfium_c.FPDFPage_GetAnnot(page.raw, i)
        if not a:
            continue
        kind, value = _annotation(form, a)
        rect = pdfium_c.FS_RECTF()
        placed = pdfium_c.FPDFAnnot_GetRect(a, rect)
        sides = (rect.left, rect.right), (rect.bottom, rect.top)
        pdfium_c.FPDFPage_CloseAnnot(a)
        keep = False
        if kind and placed:
            (x0, x1), (y0, y1) = map(sorted, sides)
            out.append(Typed((x0, y0, x1, y1), kind, value))
            keep = kind in (TYPED, STAMP, SIGNATURE)
        if keep:
            drawn = True
        else:
            pdfium_c.FPDFPage_RemoveAnnot(page.raw, i)
    if drawn:
        drawn = pdfium_c.FPDFPage_Flatten(page.raw, pdfium_c.FLAT_NORMALDISPLAY) == 1
    return out[::-1], drawn


def _annotation(form: object, a: object) -> tuple[str, str]:
    """What the annotation is to the reader, '' for a link, a highlight or a comment, and the
    words the file keeps for it."""
    what = pdfium_c.FPDFAnnot_GetSubtype(a)
    hidden = bool(pdfium_c.FPDFAnnot_GetFlags(a) & _NOT_SHOWN)
    if what == pdfium_c.FPDF_ANNOT_FREETEXT:
        value = _words(lambda buf, n: pdfium_c.FPDFAnnot_GetStringValue(a, b"Contents", buf, n))
        return ("" if hidden else TYPED), value
    if what == pdfium_c.FPDF_ANNOT_STAMP:
        return ("" if hidden else STAMP), ""
    if what != pdfium_c.FPDF_ANNOT_WIDGET or form is None:
        return "", ""
    field = pdfium_c.FPDFAnnot_GetFormFieldType(form, a)
    if field in _BUTTONS:
        return ("" if hidden else BOXES), ""
    if field == pdfium_c.FPDF_FORMFIELD_SIGNATURE:
        return ("" if hidden else SIGNATURE), ""
    value = _words(lambda buf, n: pdfium_c.FPDFAnnot_GetFormFieldValue(form, a, buf, n))
    if hidden:
        return (HIDDEN, value) if value.strip() else ("", "")
    if field in _TEXT_FIELDS:
        return TYPED, value
    if field == pdfium_c.FPDF_FORMFIELD_LISTBOX:
        return (LISTED, value) if value.strip() else ("", "")
    return "", ""


LISTED = "list"  # a list field: only its chosen value is read, never what it draws


# ---------------------------------------------------------------- what is said of it


def logged(conn: sqlite3.Connection, source_id: str) -> tuple[NotRead, ...]:
    """What the document's import logged as not read."""
    return of_entry(rows_digest.entry(conn, source_id) or {})


def not_read(conn: sqlite3.Connection) -> tuple[NotRead, ...]:
    """The same for the case's document."""
    held = conn.execute("SELECT source_id FROM govdocs ORDER BY rowid").fetchall()
    return tuple(x for (sid,) in held for x in logged(conn, sid))


def of_entry(entry: dict) -> tuple[NotRead, ...]:
    items = entry.get(NOT_READ)
    return tuple(
        NotRead(int(x["page"]), str(x["what"]), str(x.get("text") or ""))
        for x in (items if isinstance(items, list) else [])
        if isinstance(x, dict) and isinstance(x.get("page"), int) and "what" in x
    )


def _pages(numbers: Iterable[int]) -> str:
    """'Page 2', 'Pages 2 and 5', 'Pages 2, 5 to 9 and 12'."""
    runs: list[list[int]] = []
    for n in sorted(set(numbers)):
        if runs and n == runs[-1][1] + 1:
            runs[-1][1] = n
        else:
            runs.append([n, n])
    parts: list[str] = []
    for a, b in runs:
        parts += [str(a)] if a == b else [str(a), str(b)] if b == a + 1 else [f"{a} to {b}"]
    named = parts[0] if len(parts) == 1 else f"{', '.join(parts[:-1])} and {parts[-1]}"
    return f"Page{'' if named.isdecimal() else 's'} {named}"


def no_claims_from(items: Sequence[NotRead]) -> str:
    """'Page 2 holds something that was not read, so ...': for a reading of the paragraphs."""
    if not items:
        return ""
    pages = _pages(x.page for x in items)
    hold = "holds" if _one(pages) else "hold"
    return (
        f"{pages} {hold} something that was not read, so no claim comes from it: step 1 says what."
    )


def _one(pages: str) -> bool:
    return pages.startswith("Page ")


def sentences(items: Sequence[NotRead]) -> list[str]:
    """What was not read, by page number, in words for the examiner."""
    at: dict[str, list[NotRead]] = {}
    for x in items:
        at.setdefault(x.what, []).append(x)
    out = []
    for what, say in _SAID.items():
        if what in at:
            pages = _pages(x.page for x in at[what])
            out.append(f"{pages} {say[0] if _one(pages) else say[1]}")
    return out


def in_report(items: Sequence[NotRead]) -> str:
    """'page 2 (a scan, ...); pages 3 and 5 (words inside a picture)', in the report's list."""
    at: dict[str, list[int]] = {}
    for x in items:
        at.setdefault(x.what, []).append(x.page)
    return "; ".join(
        f"{_pages(at[what]).lower()} ({words})" for what, words in _LISTED.items() if what in at
    )


_LISTED = {
    SCAN: "a scan, with no text recognition on the computer that imported it",
    NO_WORDS: "no words found on it",
    PICTURE: "words inside a picture",
    SIDEWAYS: "words printed at an angle",
    STAMP: "a stamp laid over the page",
    SIGNATURE: "a signature field",
    BOXES: "which check boxes are checked",
    HIDDEN: "a form field the page does not show",
}

# what is said of one page, and of more
_SAID: dict[str, tuple[str, str]] = {
    SCAN: (
        "is a scan and was not read: this computer has no text recognition. Read it yourself.",
        "are scans and were not read: this computer has no text recognition. Read them yourself.",
    ),
    NO_WORDS: (
        "shows something, but no words were found on it. Look at the page.",
        "show something, but no words were found on them. Look at the pages.",
    ),
    PICTURE: (
        "holds a picture. Words inside it were not read.",
        "hold pictures. Words inside them were not read.",
    ),
    SIDEWAYS: (
        "has words printed at an angle to its text. They are in no paragraph; the audit log lists"
        " them.",
        "have words printed at an angle to their text. They are in no paragraph; the audit log"
        " lists them.",
    ),
    STAMP: (
        "has a stamp laid over it. Its words are in no paragraph; the audit log lists any the file"
        " holds.",
        "have stamps laid over them. Their words are in no paragraph; the audit log lists any the"
        " file holds.",
    ),
    SIGNATURE: (
        "has a signature field. Its words are in no paragraph; the audit log lists any the file"
        " holds.",
        "have signature fields. Their words are in no paragraph; the audit log lists any the file"
        " holds.",
    ),
    BOXES: (
        "has check boxes. Which of them are checked was not read.",
        "have check boxes. Which of them are checked was not read.",
    ),
    HIDDEN: (
        "has a form field the page does not show. Its words are in no paragraph; the audit log"
        " lists them.",
        "have form fields the pages do not show. Their words are in no paragraph; the audit log"
        " lists them.",
    ),
}
