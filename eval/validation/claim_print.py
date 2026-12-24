"""Print a claim's text so that the affidavit reader gets it back word for word.

The run prints the frozen claims as a PDF and stops when a paragraph does not read back as its
claim (hickman_run.paragraph_mismatch). The page's own fonts hold few characters: an emoji, a
Chinese name or a joiner came back as a box, as another character or not at all. A line that the
standard font cannot hold is drawn here in a font made for that line: every character it uses gets
an empty glyph and an entry in the font's text map (ToUnicode), which is what a reader extracts.
Such a line reads as its text and shows as blank: the PDF carries the claims to the filler and is
never shown to a reviewer as evidence.

A PDF holds right-to-left text in the order it is seen, and the reader turns it back. `drawn`
finds that order with the reader's own library.
"""

from __future__ import annotations

import ctypes
import io
import re
import textwrap

import pypdfium2 as pdfium
import pypdfium2.raw as pdfium_c
from reportlab.pdfbase import pdfdoc, pdfmetrics
from reportlab.pdfgen import canvas

from eval.synthetic import govdocs as g

GLYPH = 500  # a glyph's width in thousandths of the type size: 92 characters fit the margins
LINE_W = g.PAGE_W - 2 * g.LEFT
SPARE = 30  # points a line leaves free at the right margin, see _own_font
CODES = 255  # characters one such font can hold
TURNS = 60  # readings tried to find a right-to-left line's order


def _own_font(x: float, text: str) -> bool:
    """Whether the standard font cannot carry the line: a character it lacks, a soft hyphen
    (the reader takes the standard font's for a line-end mark), or more than fits the page.
    A line that ends in no mark must also leave room at the margin. Where most claims take one
    line, the reader sees a claim that ends so as run on into the next number unless that number
    would have fitted after it."""
    if not g._in_helvetica(text) or "\u00ad" in text:
        return True
    room = _room(x) + (SPARE if text[-1] in ".!?:;\"'\u201d\u2019)]" else 0)
    return pdfmetrics.stringWidth(text, g.FONT, g.SIZE) > room


def _room(x: float) -> float:
    return LINE_W - SPARE - (x - g.LEFT)


_MARKER = re.compile(r"\d{1,3}[.)](\s|$)")


def _alone(line: str) -> bool:
    """Whether a line on its own would be misread: in capitals it is taken for a heading, and
    the filler then reads the claim only up to it; opening with a number and a mark, for the
    next claim; and one with no letter or digit in the standard font, such as a dash, sits so low
    that the reader sees blank space above it and starts a new paragraph."""
    if _MARKER.match(line) or (g._in_helvetica(line) and not any(map(str.isalnum, line))):
        return True
    letters = [ch for ch in line if ch.isalpha()]
    return bool(letters) and all(ch.isupper() for ch in letters)


def wrap(text: str, width: int) -> list[str]:
    """The claim's lines, broken at spaces only. A line in capitals stays on the line before it,
    as does any other that would be misread on its own (_alone), and a line that ends in a hyphen
    keeps its next word (the reader takes the hyphen for a word broken at the line's end). Such a
    line is drawn narrower, however long it is."""
    out: list[str] = []
    for line in textwrap.wrap(text, width, break_long_words=False, break_on_hyphens=False):
        if out and (_alone(line) or _alone(out[-1]) or out[-1][-1] in "-\u00ad"):
            out[-1] = f"{out[-1]} {line}"
        else:
            out.append(line)
    return out


def _stream(c: canvas.Canvas, data: str, name: str) -> pdfdoc.PDFObjectReference:
    s = pdfdoc.PDFStream(content=data)
    s.filters = []
    return c._doc.Reference(s, name)


def _units(text: str) -> list[int]:
    """The line's UTF-16 units, which is how the reader's library holds and reorders text: an
    emoji is two of them, and a right-to-left line turns them round one by one."""
    raw = text.encode("utf-16-le")
    return [int.from_bytes(raw[i : i + 2], "little") for i in range(0, len(raw), 2)]


def _text_map(units: list[int]) -> str:
    out = [
        "/CIDInit /ProcSet findresource begin 12 dict begin begincmap",
        "/CMapName /Claim def /CMapType 2 def",
        "1 begincodespacerange <00> <FF> endcodespacerange",
    ]
    for i in range(0, len(units), 100):
        part = units[i : i + 100]
        out.append(f"{len(part)} beginbfchar")
        out += [f"<{i + k:02X}> <{unit:04X}>" for k, unit in enumerate(part, 1)]
        out.append("endbfchar")
    return "\n".join([*out, "endcmap end end"])


def _font(c: canvas.Canvas, units: list[int], width: int) -> str:
    """Add a font with an empty glyph per unit; returns its name on the page."""
    fonts = c._doc.idToObject["BasicFonts"].dict
    name = f"Claim{len(fonts)}"
    glyph = _stream(c, f"{width} 0 0 -200 {width} 800 d1", f"glyph{name}")
    n, pdf = len(units), pdfdoc.PDFName
    font = pdfdoc.PDFDictionary(
        {
            "Type": pdf("Font"),
            "Subtype": pdf("Type3"),
            "FontBBox": pdfdoc.PDFArray([0, -200, width, 800]),
            "FontMatrix": pdfdoc.PDFArray([0.001, 0, 0, 0.001, 0, 0]),
            "Resources": pdfdoc.PDFDictionary({}),
            "FirstChar": 1,
            "LastChar": n,
            "Widths": pdfdoc.PDFArray([width] * n),
            "Encoding": pdfdoc.PDFDictionary(
                {
                    "Type": pdf("Encoding"),
                    "Differences": pdfdoc.PDFArray([1, *(pdf(f"c{i}") for i in range(n))]),
                }
            ),
            "CharProcs": pdfdoc.PDFDictionary({f"c{i}": glyph for i in range(n)}),
            "ToUnicode": _stream(c, _text_map(units), f"map{name}"),
        }
    )
    fonts[name] = c._doc.Reference(font, f"font{name}")
    return name


def _draw(c: canvas.Canvas, x: float, y: float, line: list[int]) -> None:
    """One line at (x, y from the top), narrowed when it would run past the margin."""
    units = list(dict.fromkeys(line))
    if len(units) > CODES:
        raise SystemExit(f"a claim holds one word of more than {CODES} different characters")
    room = _room(x) / g.SIZE * 1000
    name = _font(c, units, min(GLYPH, int(room / len(line))))
    code = {unit: f"{i:02X}" for i, unit in enumerate(units, 1)}
    c._code.append(
        f"BT /{name} {g.SIZE} Tf 1 0 0 1 {x} {g.PAGE_H - y} Tm"
        f" <{''.join(code[unit] for unit in line)}> Tj ET"
    )


def _read(line: list[int]) -> list[int]:
    """What the reader's PDF library extracts from the line drawn in this order."""
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=(g.PAGE_W, g.PAGE_H), invariant=1)
    _draw(c, g.LEFT, g.TOP, line)
    c.showPage()
    c.save()
    pdf = pdfium.PdfDocument(buf.getvalue())
    try:
        page = pdf[0].get_textpage()
        n = page.count_chars()
        got = (ctypes.c_ushort * (n + 1))()
        size = pdfium_c.FPDFText_GetText(page.raw, 0, n, got)
        return list(got[: max(size - 1, 0)])
    finally:
        pdf.close()


def drawn(text: str) -> list[int]:
    """The order to draw a line's units in so that it reads as `text`. The reader only reorders
    right-to-left lines, one order into one other, so reading on from the text comes back to
    it, and the order just before that is the one to draw."""
    goal = order = _units(re.sub(" +", " ", text))  # the reader keeps one space of several
    for _ in range(TURNS):
        read = _read(order)
        if read == goal:
            return order
        if len(read) != len(goal):
            break
        order = read
    return goal  # paragraph_mismatch stops the run if it then reads as anything else


def draw_lines(c: canvas.Canvas, lines: list[tuple[float, float, str]]) -> None:
    for x, y, text in lines:
        if _own_font(x, text):
            _draw(c, x, y, drawn(text))
        else:
            c.setFont(g.FONT, g.SIZE)
            c.drawString(x, g.PAGE_H - y, text)
