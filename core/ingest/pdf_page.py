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
import re
import sqlite3
from collections import Counter
from collections.abc import Iterable, Iterator, Sequence
from contextlib import contextmanager, suppress
from dataclasses import dataclass

import pypdfium2 as pdfium
import pypdfium2.raw as pdfium_c

from core.ingest import rows_digest, scan_page

NOT_READ = "not_read"  # the key of these in the import's audit-log entry (import.rows)
TYPED = "typed_in"  # and of the words typed into form fields or on top of the page

SCAN, NO_WORDS, PICTURE = "scan", "no words", "picture"
FAILED = "recognition failed"  # a scan that Tesseract could not read
SIDEWAYS, STAMP, SIGNATURE = "sideways", "stamp", "signature"
BOXES, HIDDEN = "check boxes", "hidden field"
FIELD = "form field"  # one whose kind the file does not say
GARBLED = "poor scan"  # text recognition gave words that are none
UNSEEN = "words not seen"  # in the file, and printed under a bar or in the color of the paper
STRUCK = "struck through"  # words with a line through them, which read as the others do
BEHIND = "text behind a scan"  # read from what a scanner stored with its picture
HARD = "hard to read"  # numbers and words of a scan that text recognition was not sure of
BARS = "black bars"  # over words of a scan
COMMENT = "comment"  # one that opens when its mark on the page is clicked
WHOLE_PAGE = frozenset({SCAN, FAILED, NO_WORDS})  # nothing of the page but a stamp was read

PICTURE_MIN = 0.05  # a picture this share of the page can hold words; a signature is smaller
PICTURE_READ = 50  # with this many letters of text over it, a picture's own words are read
INK_MIN = 0.003  # this share of a page's dots is dark where it shows more than specks
LINES_TURNED = 4  # a page with words upright is read turned only for this many lines or more
SMALL_WORD = (  # of the words a sentence is made of, and a label or a row of a table seldom
    r"(?:the|a|an|of|to|in|on|at|by|for|from|with|and|or|but|that|this|which|who|is|are|was|were|be"
    r"|been|has|have|had|did|not|as|his|her|their|its|he|she|they|it|between|about|after|before)"
)
SMALL_WORDS = re.compile(rf"\b{SMALL_WORD}\b", re.IGNORECASE)
LINE_LETTERS = 20  # a line of words has this many letters or more, a label fewer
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

    def back(self, box: Box) -> Box:
        """A box as the reader sees it, in the file's own coordinates."""
        (x0, y0), (x1, y1) = (self._stored(*box[:2]), self._stored(*box[2:]))
        return min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1)

    def _stored(self, x: float, y: float) -> tuple[float, float]:
        if self.ccw == 90:
            x, y = self.wide - y, x
        elif self.ccw == 180:
            x, y = self.wide - x, self.high - y
        elif self.ccw == 270:
            x, y = y, self.high - x
        return x + self.left, y + self.bottom


def turn_by(page: pdfium.PdfPage, ccw: int) -> Turn:
    left, bottom, right, top = page.get_bbox()  # the part that is shown; it may be inherited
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
    """The way most of the page's lines of words run, or with no such line most of its letters; the
    way it is shown when it has none, or when no more than a line or two, such as a stamp up the
    margin, stands another way. The dates set sideways under a chart are letters, and no lines."""
    ways: Counter[int] = Counter()
    feet: dict[int, dict[int, str]] = {}  # where the lines that run each way stand, and their text
    line: tuple[dict[int, str], int] | None = None  # the line of the letter before
    x, y = ctypes.c_double(), ctypes.c_double()
    for i in range(tp.count_chars()):
        if pdfium_c.FPDFText_IsGenerated(tp.raw, i) == 1:  # a blank PDFium puts between words
            if line:
                line[0][line[1]] += " "
        else:
            angle = letter_angle(tp, i)
            quarter = round(angle / 90) * 90 % 360
            if off_line(angle, quarter) <= UPRIGHT:
                ways[quarter] += 1
                if pdfium_c.FPDFText_GetCharOrigin(tp.raw, i, x, y):
                    foot = x.value if quarter % 180 else y.value
                    line = feet.setdefault(quarter, {}), round(foot / 6)
                    letter = chr(pdfium_c.FPDFText_GetUnicode(tp.raw, i))
                    line[0][line[1]] = line[0].get(line[1], "") + letter
    as_shown = page.get_rotation()
    if ways[as_shown]:
        for way in [w for w in ways if w != as_shown and len(feet.get(w, ())) < LINES_TURNED]:
            del ways[way]
    if not ways.total():
        return shown(page)
    # two lines of sentences, then lines of any words, tell more than labels
    for small, times in ((2, 2), (0, 1)):
        lines = Counter(
            {w: sum(len("".join(t.split())) >= LINE_LETTERS
                    and len(SMALL_WORDS.findall(t)) >= small for t in at.values())
             for w, at in feet.items() if w in ways}
        )  # fmt: skip
        if max(lines.values(), default=0) >= times:
            most = max(lines.values())
            ways = Counter({w: n for w, n in ways.items() if lines[w] == most})
            break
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


def joined(boxes: list[Box]) -> list[Box]:
    """Pictures as wide as each other and set edge to edge are one: a scanner can store a page in
    strips, some of them blank."""
    out: list[Box] = []
    for b in sorted(boxes, key=lambda b: (b[0], b[2], b[1])):
        a = out[-1] if out else None
        if a and abs(a[0] - b[0]) <= 1 and abs(a[2] - b[2]) <= 1 and b[1] <= a[3] + 1:
            out[-1] = (a[0], a[1], a[2], max(a[3], b[3]))
        else:
            out.append(b)
    return out


def covered(page: pdfium.PdfPage) -> frozenset[int]:
    """The pieces of text with a picture drawn over them afterwards, by their address."""
    kinds = [pdfium_c.FPDF_PAGEOBJ_IMAGE, pdfium_c.FPDF_PAGEOBJ_TEXT]
    if not any(True for _ in page.get_objects(filter=kinds[:1])):
        return frozenset()
    text: list[tuple[int, float, float]] = []
    out: set[int] = set()
    for obj in page.get_objects(filter=kinds):
        try:
            left, bottom, right, top = _on_page(obj)
        except pdfium.PdfiumError:
            continue
        if obj.type == pdfium_c.FPDF_PAGEOBJ_TEXT:
            at = ctypes.cast(obj.raw, ctypes.c_void_p).value
            text.append((at or 0, (left + right) / 2, (bottom + top) / 2))
        else:
            out |= {at for at, x, y in text if left <= x <= right and bottom <= y <= top}
    return frozenset(out)


PALE = 235  # a color with each part this high can be lost on white paper
SAME_SHADE = 12  # shades of gray no further apart than this look the same


def doubtful(page: pdfium.PdfPage) -> frozenset[int]:
    """The pieces of text, by their address, that the page may not show: in white, or with a filled
    shape drawn over them afterwards, as a bar over a name is. The page as printed tells
    (Shown)."""
    text: list[tuple[int, Box]] = []
    out: set[int] = set()
    kinds = [pdfium_c.FPDF_PAGEOBJ_TEXT, pdfium_c.FPDF_PAGEOBJ_PATH]
    for obj in page.get_objects(filter=kinds):
        try:
            box = _on_page(obj)
        except pdfium.PdfiumError:
            continue
        r, g, b, a = (ctypes.c_uint() for _ in range(4))
        pdfium_c.FPDFPageObj_GetFillColor(obj.raw, r, g, b, a)
        if obj.type == pdfium_c.FPDF_PAGEOBJ_TEXT:
            at = ctypes.cast(obj.raw, ctypes.c_void_p).value or 0
            text.append((at, box))
            if min(r.value, g.value, b.value) >= PALE or a.value < 40:
                out.add(at)
        elif box[2] - box[0] > 4 and box[3] - box[1] > 4 and a.value > 200 and _filled(obj):
            out |= {
                at
                for at, t in text
                if min(t[2], box[2]) - max(t[0], box[0]) > 2
                and min(t[3], box[3]) - max(t[1], box[1]) > 0.5 * (t[3] - t[1])
            }
    return frozenset(out)


def _filled(path: pdfium.PdfObject) -> bool:
    fill, stroke = ctypes.c_int(), pdfium_c.FPDF_BOOL()
    pdfium_c.FPDFPath_GetDrawMode(path.raw, fill, stroke)
    return fill.value != pdfium_c.FPDF_FILLMODE_NONE


class Shown:
    """The page as it is printed, in shades of gray, to tell whether a letter can be seen. The page
    must be held upright (held_upright)."""

    def __init__(self, page: pdfium.PdfPage) -> None:
        self.scale = min(2.0, 3000 / max(page.get_size()))
        drawn = page.render(
            scale=self.scale, grayscale=True, may_draw_forms=False, draw_annots=False
        )
        self.dots, self.stride = bytes(drawn.buffer), drawn.stride
        self.wide, self.high = drawn.width, drawn.height

    def sees(self, box: Box) -> bool:
        """Something is printed in the box, given from the page's foot: it is not all one shade."""
        left, right = (int(x * self.scale) for x in (box[0], box[2]))
        top, foot = (int(self.high - y * self.scale) for y in (box[3], box[1]))
        left, right = max(left, 0), min(max(right, left + 1), self.wide)
        rows = range(max(top, 0), min(max(foot, top + 1), self.high))
        shades = b"".join(self.dots[y * self.stride + left : y * self.stride + right] for y in rows)
        return bool(shades) and max(shades) - min(shades) > SAME_SHADE


def struck(page: pdfium.PdfPage, turn: Turn, words: Sequence[tuple[Box, str]]) -> str:
    """The words with a line drawn through them, or marked as struck out by hand. An underline
    runs under the letters, and the rule of a table between its rows."""
    lines = []
    for obj in page.get_objects(filter=[pdfium_c.FPDF_PAGEOBJ_PATH]):
        with suppress(pdfium.PdfiumError):
            b = turn.box(*_on_page(obj))
            if b[2] - b[0] >= 8 and b[3] - b[1] <= 2:
                lines.append(b)
    for i in range(pdfium_c.FPDFPage_GetAnnotCount(page.raw)):
        a = pdfium_c.FPDFPage_GetAnnot(page.raw, i)
        if not a:
            continue
        rect = pdfium_c.FS_RECTF()
        if pdfium_c.FPDFAnnot_GetSubtype(a) == pdfium_c.FPDF_ANNOT_STRIKEOUT and (
            pdfium_c.FPDFAnnot_GetRect(a, rect)
        ):
            x0, y0, x1, y1 = turn.box(rect.left, rect.bottom, rect.right, rect.top)
            lines.append((x0, (y0 + y1) / 2, x1, (y0 + y1) / 2))
        pdfium_c.FPDFPage_CloseAnnot(a)
    out = []
    for (left, foot, right, top), text in words:
        for x0, y0, x1, y1 in lines:
            at = ((y0 + y1) / 2 - foot) / max(top - foot, 1.0)
            if x0 >= left - 3 and x1 <= right + 3 and 0.2 <= at <= 0.8:
                per = (right - left) / max(len(text), 1)
                a, b = ((x - left) / per for x in (x0, x1))
                under = [  # half of the word or more: how wide each letter is, is not known
                    m.group()
                    for m in re.finditer(r"\S+", text)
                    if min(b, m.end()) - max(a, m.start()) >= 0.5 * (m.end() - m.start())
                ]
                out.append(" ".join(under))
    return " ... ".join(x for x in out if any(c.isalnum() for c in x))


def ruled(page: pdfium.PdfPage, turn: Turn) -> scan_page.Drawn:
    """The lines and the frames drawn on a page of typed text."""
    high = turn.size[1]
    across, down = [], []
    for obj in page.get_objects(filter=[pdfium_c.FPDF_PAGEOBJ_PATH]):
        with suppress(pdfium.PdfiumError):
            x0, foot, x1, top = turn.box(*_on_page(obj))
            if x1 - x0 >= 12 and top - foot <= 3:
                across.append((high - (top + foot) / 2, x0, x1))
            elif top - foot >= 8 and x1 - x0 <= 3:
                down.append(((x0 + x1) / 2, high - top, high - foot))
            elif x1 - x0 >= 12 and top - foot >= 8 and _outlined(obj):
                across += [(high - top, x0, x1), (high - foot, x0, x1)]
                down += [(x0, high - top, high - foot), (x1, high - top, high - foot)]
    return scan_page.Drawn(tuple(sorted(across)), tuple(sorted(down)))


BOX_SIDE = (5.0, 18.0)  # a check box drawn on a page is about this wide and high


def draws_boxes(page: pdfium.PdfPage, turn: Turn, words: Sequence[Box]) -> bool:
    """The page has check boxes drawn as lines, as a form that is no longer filled in on a computer
    has: small squares, each by itself, with words beside it on its line."""
    drawn = []
    for obj in page.get_objects(filter=[pdfium_c.FPDF_PAGEOBJ_PATH]):
        with suppress(pdfium.PdfiumError):
            drawn.append((turn.box(*_on_page(obj)), _outlined(obj)))
    for i, (b, outlined) in enumerate(drawn):
        wide, high = b[2] - b[0], b[3] - b[1]
        if not outlined or abs(wide - high) > 0.25 * max(wide, high):
            continue
        if not BOX_SIDE[0] <= min(wide, high) <= max(wide, high) <= BOX_SIDE[1]:
            continue
        # the lines and the cells of a table touch it; a mark inside it does not reach out of it
        if any(
            j != i
            and a[0] <= b[2] + 1 and a[2] >= b[0] - 1 and a[1] <= b[3] + 1 and a[3] >= b[1] - 1
            and max(a[2] - a[0], a[3] - a[1]) > 2 * max(wide, high)
            and not (a[0] < b[0] - 3 and a[1] < b[1] - 3 and a[2] > b[2] + 3 and a[3] > b[3] + 3)
            for j, (a, _) in enumerate(drawn)
        ):  # fmt: skip
            continue
        middle = (b[1] + b[3]) / 2
        if any(
            w[1] - 2 <= middle <= w[3] + 2 and (0 <= w[0] - b[2] <= 20 or 0 <= b[0] - w[2] <= 20)
            for w in words
        ):
            return True
    return False


def _outlined(path: pdfium.PdfObject) -> bool:
    """The path is drawn as a line, and it is no single stroke."""
    fill, stroke = ctypes.c_int(), pdfium_c.FPDF_BOOL()
    pdfium_c.FPDFPath_GetDrawMode(path.raw, fill, stroke)
    return bool(stroke.value) and pdfium_c.FPDFPath_CountSegments(path.raw) >= 4


def area(box: Box) -> float:
    return (box[2] - box[0]) * (box[3] - box[1])


def shows_marks(page: pdfium.PdfPage) -> bool:
    """The page is not blank: more than a few specks are printed on it."""
    scale = min(0.5, 1000 / max(page.get_size()))
    drawn = page.render(scale=scale, grayscale=True, may_draw_forms=False)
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
    at: int = -1  # its place among the page's annotations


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


def laid_over(pdf: pdfium.PdfDocument, page: pdfium.PdfPage) -> list[Typed]:
    """The fields, typed notes, stamps and signatures of the page."""
    form = pdf.formenv.raw if pdf.formenv else None
    out: list[Typed] = []
    for i in range(pdfium_c.FPDFPage_GetAnnotCount(page.raw)):
        a = pdfium_c.FPDFPage_GetAnnot(page.raw, i)
        if not a:
            continue
        kind, value = _annotation(form, a)
        rect = pdfium_c.FS_RECTF()
        placed = pdfium_c.FPDFAnnot_GetRect(a, rect)
        pdfium_c.FPDFPage_CloseAnnot(a)
        if kind and placed:
            (x0, x1), (y0, y1) = sorted((rect.left, rect.right)), sorted((rect.bottom, rect.top))
            out.append(Typed((x0, y0, x1, y1), kind, value, i))
    return out


def lay_down(page: pdfium.PdfPage, over: Sequence[Typed]) -> bool:
    """Make the fields, notes, stamps and signatures part of the page's own content, where their
    text is read once the page is opened again; False when there is none. A check box draws its
    mark as a letter, and a list all its choices, so neither is laid down."""
    keep = {x.at for x in over if x.kind in (TYPED, STAMP, SIGNATURE, FIELD)}
    if not keep:
        return False
    for i in reversed(range(pdfium_c.FPDFPage_GetAnnotCount(page.raw))):
        if i not in keep:
            pdfium_c.FPDFPage_RemoveAnnot(page.raw, i)
    return pdfium_c.FPDFPage_Flatten(page.raw, pdfium_c.FLAT_NORMALDISPLAY) == 1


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
    if what != pdfium_c.FPDF_ANNOT_WIDGET:
        return "", ""
    if form is None:  # a field that no form of the file names
        value = _words(lambda buf, n: pdfium_c.FPDFAnnot_GetStringValue(a, b"V", buf, n))
        sort = _words(lambda buf, n: pdfium_c.FPDFAnnot_GetStringValue(a, b"FT", buf, n))
        kind = {"Tx": TYPED, "Ch": TYPED, "Btn": BOXES, "Sig": SIGNATURE}.get(sort, FIELD)
        if hidden and (kind != TYPED or not value.strip()):
            return "", ""
        return (HIDDEN if hidden else kind), (value if kind in (TYPED, FIELD) else "")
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


_COMMENTED = frozenset(
    {
        pdfium_c.FPDF_ANNOT_TEXT, pdfium_c.FPDF_ANNOT_HIGHLIGHT, pdfium_c.FPDF_ANNOT_UNDERLINE,
        pdfium_c.FPDF_ANNOT_SQUIGGLY, pdfium_c.FPDF_ANNOT_STRIKEOUT, pdfium_c.FPDF_ANNOT_CARET,
        pdfium_c.FPDF_ANNOT_SQUARE, pdfium_c.FPDF_ANNOT_CIRCLE, pdfium_c.FPDF_ANNOT_LINE,
        pdfium_c.FPDF_ANNOT_POLYGON, pdfium_c.FPDF_ANNOT_POLYLINE, pdfium_c.FPDF_ANNOT_INK,
    }
)  # fmt: skip


def comments(page: pdfium.PdfPage) -> str:
    """The words of the comments put on the page, which it shows only when they are opened."""
    out = []
    for i in range(pdfium_c.FPDFPage_GetAnnotCount(page.raw)):
        a = pdfium_c.FPDFPage_GetAnnot(page.raw, i)
        if not a:
            continue
        if pdfium_c.FPDFAnnot_GetSubtype(a) in _COMMENTED and not (
            pdfium_c.FPDFAnnot_GetFlags(a) & _NOT_SHOWN
        ):
            out.append(
                _words(
                    lambda buf, n, a=a: pdfium_c.FPDFAnnot_GetStringValue(a, b"Contents", buf, n)
                )
            )
        pdfium_c.FPDFPage_CloseAnnot(a)
    return " ... ".join(" ".join(x.split()) for x in out if x.strip())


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
    """'Page 2 holds something that was not read, so ...': for a reading of the paragraphs, where
    words struck through stand with the others."""
    items = [x for x in items if x.what not in (STRUCK, BEHIND, HARD)]
    if not items:
        return ""
    pages = _pages(x.page for x in items)
    hold = "holds" if _one(pages) else "hold"
    part = "that part" if _one(pages) else "those parts"
    return (
        f"{pages} {hold} something that was not read, so no claim comes from {part}: "
        "step 1 says what."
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
    FAILED: "a scan, on which text recognition failed",
    NO_WORDS: "a picture or drawing in which no words were found",
    GARBLED: "a scan that text recognition could hardly read",
    PICTURE: "words inside a picture",
    SIDEWAYS: "words printed at an angle",
    STAMP: "a stamp laid over the page",
    SIGNATURE: "a signature field",
    BOXES: "which check boxes are checked",
    FIELD: "a form field of a kind the file does not say",
    HIDDEN: "a form field the page does not show",
    UNSEEN: "words the page does not show, under a bar or in the color of the paper",
    STRUCK: "which words are struck through",
    BEHIND: "a scan, read from the text stored behind its picture",
    HARD: "a scan with numbers or words that were hard to read",
    BARS: "words under black bars",
    COMMENT: "a comment that opens with a click",
}

# what is said of one page, and of more
_SAID: dict[str, tuple[str, str]] = {
    SCAN: (
        "is a scan, and its picture was not read: this computer has no text recognition. Read it"
        " yourself.",
        "are scans, and their pictures were not read: this computer has no text recognition. Read"
        " them yourself.",
    ),
    FAILED: (
        "is a scan, and its picture was not read: text recognition failed on it. Read it yourself.",
        "are scans, and their pictures were not read: text recognition failed on them. Read them"
        " yourself.",
    ),
    NO_WORDS: (
        "shows a picture or drawing in which no words were found. Look at the page.",
        "show pictures or drawings in which no words were found. Look at the pages.",
    ),
    GARBLED: (
        "is a scan that text recognition could hardly read. Its paragraphs may be wrong: check them"
        " against the page.",
        "are scans that text recognition could hardly read. Their paragraphs may be wrong: check"
        " them against the pages.",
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
    FIELD: (
        "has a form field of a kind the file does not say. Its words are in no paragraph; the"
        " audit log lists any the file holds.",
        "have form fields of a kind the file does not say. Their words are in no paragraph; the"
        " audit log lists any the file holds.",
    ),
    HIDDEN: (
        "has a form field the page does not show. Its words are in no paragraph; the audit log"
        " lists them.",
        "have form fields the pages do not show. Their words are in no paragraph; the audit log"
        " lists them.",
    ),
    UNSEEN: (
        "holds words that cannot be seen on it: they stand under a bar, or in the color of the"
        " paper. They are in no paragraph, and were not kept.",
        "hold words that cannot be seen on them: they stand under a bar, or in the color of the"
        " paper. They are in no paragraph, and were not kept.",
    ),
    STRUCK: (
        "has words with a line through them. The paragraphs show them as plain text; the audit log"
        " lists them.",
        "have words with a line through them. The paragraphs show them as plain text; the audit log"
        " lists them.",
    ),
    BEHIND: (
        "is a scan. Its words were read from the text stored behind its picture, which can differ"
        " from what the picture shows: check them against the page.",
        "are scans. Their words were read from the text stored behind their pictures, which can"
        " differ from what the pictures show: check them against the pages.",
    ),
    HARD: (
        "is a scan with numbers or words that were hard to read. They may be wrong in its"
        " paragraphs: check them against the page. The audit log lists them.",
        "are scans with numbers or words that were hard to read. They may be wrong in their"
        " paragraphs: check them against the pages. The audit log lists them.",
    ),
    BARS: (
        "is a scan with black bars on it. The words under them cannot be read, and nothing in its"
        " paragraphs shows where they stood.",
        "are scans with black bars on them. The words under them cannot be read, and nothing in"
        " their paragraphs shows where they stood.",
    ),
    COMMENT: (
        "has a comment that opens when its mark is clicked. It is in no paragraph; the audit log"
        " lists it.",
        "have comments that open when their marks are clicked. They are in no paragraph; the audit"
        " log lists them.",
    ),
}
