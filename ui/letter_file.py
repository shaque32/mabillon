"""The draft request letter taken apart, for the page that draws it and for the Word document.

core/report/letter.py writes the letter as plain text: the report prints it, and "Save as text"
saves it. `read` takes that one text apart by its lines, so the page (ui/letter_page.py) and the
Word document hold its words and no others. They add how its parts look: a blank for the lawyer
stands out, and each note of Mabillon's is marked, to be taken out before the letter is sent.

The Word document is a small .docx written with the standard library. It names no author and
holds no properties or history, so nothing goes out with the letter that the lawyer cannot see.
"""

from __future__ import annotations

import html
import io
import re
import sqlite3
import zipfile
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass
from typing import Literal

from core.audit.invariants import FORBIDDEN_WORDS
from core.report.letter import request_letter
from core.report.record_names import Labels, RecordNames

NAME = "mabillon-request-draft"  # of either file, before its suffix
REMOVE = "Mabillon's note. Remove it before sending."


def drafted(conn: sqlite3.Connection) -> tuple[str, str] | None:
    """The letter, and the lines that go at its end; None when no letter is needed. Where a file's
    or an exhibit's name holds a word Mabillon never prints, the letter says "[file name 1]", and
    those lines give the name (core/report/record_names.py)."""
    text = request_letter(conn)
    if text is None:
        return None
    if not FORBIDDEN_WORDS.search(text):
        return text, ""
    return Labels(RecordNames(conn)).text(text)


def text_file(text: str, names: str = "") -> bytes:
    return f"{text}\n\n{names}".encode() if names else text.encode()


# ---------------------------------------------------------------- the letter's parts


@dataclass(frozen=True)
class Run:
    """Some words of a line, all of one kind: the letter's own; a blank for the lawyer to fill in,
    with its brackets; what a fact is called; or a value read from a file or typed by a person."""

    text: str
    of: Literal["words", "blank", "label", "value"] = "words"


@dataclass(frozen=True)
class Line:
    runs: tuple[Run, ...]
    lead: str = ""  # its number or its dash, with the spaces around it

    @property
    def text(self) -> str:
        return self.lead + "".join(r.text for r in self.runs)

    @property
    def is_hash(self) -> bool:
        return self.text.startswith("     SHA-256 ")


@dataclass(frozen=True)
class Block:
    """Lines drawn together: a note of Mabillon's; the lines of an address or a signature; the
    subject; a paragraph; a list; the files, each with its facts."""

    kind: Literal["note", "lines", "subject", "text", "list", "files"]
    lines: tuple[Line, ...]


_NOTES = ("DRAFT FOR COUNSEL'S REVIEW.", "[Before sending: ", "(Mabillon request draft ")
_DUE = "[Before sending: this draft does not say whether the messages in "
_FILE = re.compile(r"  \d+\. ")
_FACT = re.compile(r"^ {5}[A-Z][^:\n]*: ", re.M)
_ITEM = re.compile(r"\d+\. |  - ")
_BLANK = re.compile(r"(\[[^\[\]]+\])")
_UNSTATED = ("[not stated in the report]", "[not stated]")
# what stands for a name in the letter, where the name is given at its end
_GIVEN = re.compile(r"^(\[[^\[\]\n]+\]): \u201c", re.M)
# The lines that hold something read from a file or typed by a person, and where in them it stands.
_HOLDS = tuple(
    re.compile(shape, re.S)
    for shape in (
        r"(?P<lead>  \d+\. )(?P<value>.*)(?P<after> \([^()]*\))",  # a file, and its coverage
        r"(?P<lead> {5})(?P<label>[A-Z][^:\n]*:)(?P<before> )(?P<value>.*?)(?P<after> \(UTC\)|)",
        r"(?P<lead>  - )(?P<value>.*)(?P<after>: \d+ of \d+ quoted .*)",  # an exhibit
        # a note that names exhibits, each with its count: "(Exhibit 4: 1; Exhibit 7: 2)"
        r"(?P<before>\[Before sending: \d+ [^()]*\()(?P<value>.*)"
        r"(?P<after>\), (?:but the exhibit prints|because (?:it|each) is only) .*\])",
        r"(?P<before>A full extraction was already produced for: )(?P<value>.*)"
        r"(?P<after>\. This request .*)",
    )
)


def read(text: str, names: str = "") -> list[Block]:
    """The letter's parts, in order. Put together again (`whole`) they are the text, character for
    character: a line of no shape known here is a paragraph like any other, never left out.
    names: the lines `drafted` puts at the end; what stands for a name in the letter is a blank."""
    given = [re.escape(m[1]) for m in _GIVEN.finditer(names)]
    stands = re.compile(f"({'|'.join(given)})") if given else None
    parts = text.split("\n\n")
    # a report can print a phone's name over several lines, with an empty one between them
    files = [i for i, part in enumerate(parts) if _FACT.search(part)]
    if files:
        first, last = files[0], files[-1] + 1
        parts[first:last] = ["\n\n".join(parts[first:last])]
    return [_block(part, stands) for part in parts]


def unsearched(blocks: Iterable[Block]) -> bool:
    """A note says that the letter leaves out exhibits, because they must be searched first."""
    return any(b.kind == "note" and b.lines[0].text.startswith(_DUE) for b in blocks)


def whole(blocks: Iterable[Block]) -> str:
    return "\n\n".join("\n".join(line.text for line in b.lines) for b in blocks)


def _block(part: str, stands: re.Pattern[str] | None) -> Block:
    lines = part.split("\n")
    if part.startswith(_NOTES):
        return Block("note", (_line(part, stands),))
    if _FACT.search(part):
        each: list[str] = []
        for line in lines:
            if each and not (_FILE.match(line) or _FACT.match(line)):
                each[-1] += "\n" + line  # the rest of a value printed over several lines
            else:
                each.append(line)
        return Block("files", tuple(_line(line, stands) for line in each))
    kind: Literal["lines", "subject", "text", "list"] = (
        "list"
        if all(_ITEM.match(line) for line in lines)
        else "lines"
        if all(line.startswith("[") for line in lines)
        else "subject"
        if part.startswith("Re: ")
        else "text"
    )
    return Block(kind, tuple(_line(line, stands) for line in lines))


def _line(text: str, stands: re.Pattern[str] | None) -> Line:
    for shape in _HOLDS:
        if m := shape.fullmatch(text):
            has = m.groupdict("")
            of: Literal["words", "value"] = "words" if has["value"] in _UNSTATED else "value"
            runs = (
                Run(has.get("label", ""), "label"),
                Run(has.get("before", "")),
                *_split(has["value"], stands, of),
                Run(has["after"]),
            )
            return Line(tuple(r for r in runs if r.text), has.get("lead", ""))
    if text.startswith(_NOTES):
        return Line((Run(text),))
    m = _ITEM.match(text)
    lead = m[0] if m else ""
    return Line(tuple(_split(text[len(lead) :], _BLANK, "words")), lead)


def _split(
    text: str, blank: re.Pattern[str] | None, of: Literal["words", "value"]
) -> Iterator[Run]:
    """The text, with each blank in it a run of its own. blank: one group, around the blank."""
    for i, words in enumerate(blank.split(text) if blank else [text]):
        if words:
            yield Run(words, "blank" if i % 2 else of)


# ---------------------------------------------------------------- the Word document

_W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
_PACKAGE = "http://schemas.openxmlformats.org/package/2006"
_OFFICE = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_WORD = "application/vnd.openxmlformats-officedocument.wordprocessingml"
_XML = "<?xml version='1.0' encoding='UTF-8' standalone='yes'?>\n"

_NOT_XML = re.compile("[^\t\n\x20-\ud7ff\ue000-\ufffd\U00010000-\U0010ffff]")


def _indent(left: int, hanging: int) -> str:
    """Lengths are in twentieths of a point: 1,440 make an inch."""
    return f"<w:ind w:left='{left}' w:hanging='{hanging}'/>"


_NUMBER, _FACTS = 360, 2700  # where the words after a number start, and the facts after their names
# Every look is a style, so the lawyer can take the marks off all the blanks at once (select all,
# then clear the character formatting) and the rest of the letter keeps its own.
_STYLES = (
    ("Lines", "Address and signature", "<w:spacing w:line='320' w:lineRule='auto'/>", ""),
    ("Subject", "Subject line", "", "<w:b/>"),
    (
        "Item",
        "Numbered item",
        f"<w:tabs><w:tab w:val='left' w:pos='{_NUMBER}'/></w:tabs><w:spacing w:after='100'/>"
        + _indent(_NUMBER, _NUMBER),
        "",
    ),
    (
        "File",
        "File",
        f"<w:keepNext/><w:tabs><w:tab w:val='left' w:pos='{_NUMBER}'/></w:tabs>"
        f"<w:spacing w:before='160' w:after='40'/>{_indent(_NUMBER, _NUMBER)}",
        "<w:b/>",
    ),
    (
        "Fact",
        "Fact about a file",
        f"<w:keepNext/><w:tabs><w:tab w:val='left' w:pos='{_NUMBER + _FACTS}'/></w:tabs>"
        f"<w:spacing w:after='0'/>{_indent(_NUMBER + _FACTS, _FACTS)}",
        "<w:sz w:val='20'/><w:szCs w:val='20'/>",
    ),
    (
        "Hash",
        "Hash of a file",
        f"<w:keepLines/><w:spacing w:after='200'/>{_indent(_NUMBER, 0)}",
        "<w:sz w:val='20'/><w:szCs w:val='20'/>",
    ),
    (
        "Note",
        "Mabillon's note",
        "<w:keepLines/><w:shd w:val='clear' w:color='auto' w:fill='F3F1ED'/><w:contextualSpacing/>",
        "<w:color w:val='55514A'/><w:sz w:val='20'/><w:szCs w:val='20'/>",
    ),
)
_BLANK_LOOK = (
    "<w:bdr w:val='dashed' w:sz='4' w:space='0' w:color='3336A6'/>"
    "<w:shd w:val='clear' w:color='auto' w:fill='EEEFFB'/>"
)
_MONO = (
    "<w:rFonts w:ascii='Courier New' w:hAnsi='Courier New' w:cs='Courier New'/><w:noProof/>"
    "<w:sz w:val='18'/><w:szCs w:val='18'/>"
)


def _styles() -> str:
    times = " ".join(f"w:{of}='Times New Roman'" for of in ("ascii", "eastAsia", "hAnsi", "cs"))
    paragraphs = "".join(
        f"<w:style w:type='paragraph' w:customStyle='1' w:styleId='{id}'><w:name w:val=\"{name}\"/>"
        f"<w:basedOn w:val='Normal'/><w:qFormat/><w:pPr>{p}</w:pPr><w:rPr>{r}</w:rPr></w:style>"
        for id, name, p, r in _STYLES
    )
    return (
        f"<w:styles xmlns:w='{_W}'><w:docDefaults><w:rPrDefault><w:rPr><w:rFonts {times}/>"
        "<w:sz w:val='24'/><w:szCs w:val='24'/><w:lang w:val='en-US'/></w:rPr></w:rPrDefault>"
        "<w:pPrDefault><w:pPr><w:spacing w:after='200' w:line='264' w:lineRule='auto'/></w:pPr>"
        "</w:pPrDefault></w:docDefaults>"
        "<w:style w:type='paragraph' w:default='1' w:styleId='Normal'><w:name w:val='Normal'/>"
        f"<w:qFormat/></w:style>{paragraphs}"
        "<w:style w:type='character' w:customStyle='1' w:styleId='Blank'>"
        f"<w:name w:val='Blank to fill in'/><w:qFormat/><w:rPr>{_BLANK_LOOK}</w:rPr></w:style>"
        "</w:styles>"
    )


def _words(text: str, look: str = "") -> str:
    """Some words of a paragraph. A line break and a tab are marks of their own in Word, and a
    character its files cannot hold shows as one that could not be read."""
    text = _NOT_XML.sub("\ufffd", text.replace("\r\n", "\n").replace("\r", "\n"))
    marks = {"\n": "<w:br/>", "\t": "<w:tab/>"}
    inside = "".join(
        marks.get(part) or f"<w:t xml:space='preserve'>{html.escape(part)}</w:t>"
        for part in re.split(r"([\n\t])", text)
        if part
    )
    return f"<w:r>{f'<w:rPr>{look}</w:rPr>' if look else ''}{inside}</w:r>"


def _runs(line: Line) -> str:
    """A line's words. What a number or a fact's name leads stands at a tab after it."""
    out = [_words(f"{line.lead.strip()}\t")] if line.lead.strip() else []
    for run in line.runs:
        if run.of == "label":
            out.append(_words(run.text + ("\n" if line.is_hash else "\t")))
        elif run.of == "blank":
            out.append(_words(run.text, "<w:rStyle w:val='Blank'/>"))
        elif run.of == "value":  # a name or a number, which no spelling check should mark
            out.append(_words(run.text, _MONO if line.is_hash else "<w:noProof/>"))
        elif run.text.strip() or line.runs[0].of != "label":
            out.append(_words(run.text))
    return "".join(out)


def _paragraph(inside: str, style: str = "", more: str = "") -> str:
    look = (f"<w:pStyle w:val='{style}'/>" if style else "") + more
    return f"<w:p>{f'<w:pPr>{look}</w:pPr>' if look else ''}{inside}</w:p>"


def _drawn(block: Block) -> str:
    lines = block.lines
    if block.kind == "note":
        tag = _words(REMOVE, "<w:b/><w:color w:val='1B1916'/>") + _words("\n")
        return _paragraph(tag + _runs(lines[0]), "Note")
    if block.kind == "files":
        return "".join(
            _paragraph(_runs(ln), "File" if ln.lead.strip() else "Hash" if ln.is_hash else "Fact")
            for ln in lines
        )
    if block.kind == "list":
        return "".join(
            _paragraph(_runs(ln), "Item", "<w:spacing w:after='200'/>" if ln is lines[-1] else "")
            for ln in lines
        )
    # a line that leads to what is under it is never the last one on a page
    leads = "<w:keepNext/>" if lines[-1].text.endswith((":", ",")) else ""
    style = {"lines": "Lines", "subject": "Subject"}.get(block.kind, "")
    return _paragraph(_words("\n").join(map(_runs, lines)), style, leads)


def word_file(text: str, names: str = "") -> bytes:
    """The letter as a .docx: US Letter, with the notes and the blanks marked as on the page.
    names: the lines `drafted` puts at its end. The same letter is always the same file."""
    body = "".join(map(_drawn, read(text, names)))
    if names:
        body += _paragraph(_words(names, "<w:noProof/>"), "Note")
    sides = " ".join(f"w:{side}='1440'" for side in ("top", "right", "bottom", "left"))
    parts = {
        "[Content_Types].xml": f"<Types xmlns='{_PACKAGE}/content-types'>"
        "<Default Extension='rels' "
        "ContentType='application/vnd.openxmlformats-package.relationships+xml'/>"
        "<Default Extension='xml' ContentType='application/xml'/>"
        + "".join(
            f"<Override PartName='/word/{part}.xml' ContentType='{_WORD}.{of}+xml'/>"
            for part, of in (
                ("document", "document.main"),
                ("styles", "styles"),
                ("settings", "settings"),
            )
        )
        + "</Types>",
        "_rels/.rels": f"<Relationships xmlns='{_PACKAGE}/relationships'><Relationship Id='rId1' "
        f"Type='{_OFFICE}/officeDocument' Target='word/document.xml'/></Relationships>",
        "word/_rels/document.xml.rels": f"<Relationships xmlns='{_PACKAGE}/relationships'>"
        f"<Relationship Id='rId1' Type='{_OFFICE}/styles' Target='styles.xml'/>"
        f"<Relationship Id='rId2' Type='{_OFFICE}/settings' Target='settings.xml'/>"
        "</Relationships>",
        "word/document.xml": f"<w:document xmlns:w='{_W}'><w:body>{body}<w:sectPr>"
        f"<w:pgSz w:w='12240' w:h='15840'/><w:pgMar {sides} w:header='720' w:footer='720' "
        "w:gutter='0'/></w:sectPr></w:body></w:document>",
        # without this Word opens it as a file of an old version ("Compatibility Mode")
        "word/settings.xml": f"<w:settings xmlns:w='{_W}'><w:compat><w:compatSetting "
        "w:name='compatibilityMode' w:uri='http://schemas.microsoft.com/office/word' "
        "w:val='15'/></w:compat></w:settings>",
        "word/styles.xml": _styles(),
    }
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as package:
        for name, xml in parts.items():
            entry = zipfile.ZipInfo(name)  # dated 1980, so the file says nothing of when
            entry.compress_type = zipfile.ZIP_DEFLATED
            package.writestr(entry, f"{_XML}{xml}")
    return out.getvalue()


# What the letter can be saved as: each file's address, its type and what writes it.
FILES: dict[str, tuple[str, Callable[[str, str], bytes]]] = {
    "/request-letter.docx": (f"{_WORD}.document", word_file),
    "/request-letter.txt": ("text/plain; charset=utf-8", text_file),
}
