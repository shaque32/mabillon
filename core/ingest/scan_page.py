"""A scanned page: the words of several passes of text recognition put together, and its lines in
the order a reader takes them.

Text recognition loses what stands apart from a page's text, as the number that hangs left of a
paragraph or the row numbers of a table, and garbles the cells of a ruled table; read again as
scattered words, the same page gives them. It also takes a table, or the names beside the answers
of an interview, for columns of text, and gives all the names first. Here the blanks that run down
the page, the blanks across it and its drawn lines tell which words belong together.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from statistics import median
from typing import Any

Box = tuple[float, float, float, float]  # left, top, right, foot, in points from the page's top


# ---------------------------------------------------------------- several passes, one page


@dataclass
class Word:
    line: tuple[str, ...]  # the block, paragraph and line that text recognition puts it in
    box: Box
    sure: float  # 0 to 100
    text: str


BY_COLUMNS, SCATTERED, ONE_BLOCK = 3, 11, 6  # Tesseract's page segmentation modes
SURE = 60  # a word that only the scattered pass finds
QUITE_SURE = 80  # a word that only the pass over one block finds
SURER = 10  # another pass's reading of a word replaces it when it is this much surer
_NUMBER = re.compile(r"\(?\d{1,3}[.):]?")


def _meet(a: Word, b: Word) -> bool:
    across = min(a.box[2], b.box[2]) - max(a.box[0], b.box[0])
    down = min(a.box[3], b.box[3]) - max(a.box[1], b.box[1])
    return across > 0.3 * min(a.box[2] - a.box[0], b.box[2] - b.box[0]) and (
        down > 0.3 * min(a.box[3] - a.box[1], b.box[3] - b.box[1])
    )


def _reach(a: Word, b: Word) -> bool:
    return min(a.box[2], b.box[2]) > max(a.box[0], b.box[0]) - 3 and (
        min(a.box[3], b.box[3]) > max(a.box[1], b.box[1])
    )


def _bare(words: Sequence[Word]) -> str:
    return "".join(c for w in words for c in w.text if c.isalnum())


def together(by_columns: list[Word], scattered: list[Word], one_block: list[Word]) -> list[Word]:
    """The words of the page: those read by columns, with a surer reading of the same place in
    their stead, and those that only another pass finds."""
    upright = {id(w) for w in _across(one_block)}
    one_block = [
        w if id(w) in upright else Word((*w.line, str(k)), w.box, w.sure, w.text)
        for k, w in enumerate(one_block)
    ]
    out = _surer(_across(by_columns), _across(scattered))
    out = _surer(out, [w for w in one_block if w.sure >= QUITE_SURE])
    out = _whole_values(out, [*by_columns, *scattered, *one_block])
    out += _only_in(scattered, out, SURE, "scattered")
    out += _only_in(one_block, out, QUITE_SURE, "one block")
    # '1.' beside a paragraph is read as '1' where it stands by itself
    for w in out:
        if w.text.isdecimal() and len(w.text) <= 3:
            for o in one_block:
                if o.text != w.text and _NUMBER.fullmatch(o.text) and _meet(o, w):
                    if o.text.rstrip(".):") == w.text and o.sure >= SURE:
                        w.text, w.box = o.text, o.box
    return _in_count(out, one_block)


def _across(words: list[Word]) -> list[Word]:
    """Without the lines that run up the page: numbers set one under the other, read as a word
    each on a line that lies on its side ('WN W F&F nN' for 1 to 5)."""
    lines: dict[tuple[str, ...], list[Word]] = {}
    for w in words:
        lines.setdefault(w.line, []).append(w)
    up = set()
    for line, ws in lines.items():
        wide = max(w.box[2] for w in ws) - min(w.box[0] for w in ws)
        high = max(w.box[3] for w in ws) - min(w.box[1] for w in ws)
        if len(ws) >= 3 and high > 3 * wide:
            up.add(line)
    left = [w for w in words if w.line not in up]
    return left if len(left) >= 0.7 * len(words) else words  # else the sheet lies on its side


def numbers_at(words: list[Word]) -> Box | None:
    """The strip of the page that holds the numbers hanging left of its paragraphs, where the
    numbers read there do not count on without a gap."""
    found = sorted((w for w in words if _NUMBER.fullmatch(w.text)), key=lambda w: w.box[0])
    best: list[Word] = []
    for w in found:
        near = [x for x in found if 0 <= x.box[2] - w.box[2] + 6 <= 12]
        # nothing stands left of them, and what they number starts at a place of its own
        best = max(best, near, key=len)
    if len(best) < 2:
        return None
    left, right = min(w.box[0] for w in best) - 6, max(w.box[2] for w in best) + 3
    if any(w.box[0] < right and w.box[2] > right + 2 for w in words):
        return None
    best.sort(key=lambda w: w.box[1])
    count = [int(re.sub(r"\D", "", w.text)) for w in best]
    gaps = any(b != a + 1 for a, b in zip(count, count[1:], strict=False)) or count[0] != 1
    beside = [w for w in words if w.box[0] >= right]
    last = max((w.box[3] for w in beside), default=0.0)
    if not beside or not (gaps or last - best[-1].box[3] > 40):
        return None
    return (left, min(w.box[1] for w in beside) - 4, right, last + 4)


def with_numbers(words: list[Word], strip: list[Word]) -> list[Word]:
    """With the numbers read in the strip that count on from those above or below them."""
    read = [Word(("strip", *w.line), w.box, w.sure, w.text) for w in strip]
    wrong = {id(w) for w in words if not any(c.isdigit() for c in w.text) and any(
        _meet(w, r) and w.box[2] <= r.box[2] + 3 for r in read)}  # fmt: skip
    kept = [w for w in words if id(w) not in wrong]
    out = _in_count(kept, read)
    new = [w for w in out if all(w is not k for k in kept)]
    return [*(w for w in words if id(w) not in wrong or not any(_meet(w, n) for n in new)), *new]


def _only_in(more: list[Word], held: list[Word], least: float, name: str) -> list[Word]:
    found: list[Word] = []
    for w in more:
        if (
            w.sure >= least
            and any(c.isalnum() for c in w.text)
            and not any(_meet(w, h) or (w.text == h.text and _reach(w, h)) for h in held)
        ):
            found.append(Word((name, *w.line), w.box, w.sure, w.text))
    return found


def _meeting(words: list[Word], these: list[Word], but: list[Word]) -> list[Word]:
    """The words that cover the place of one of `these`, but for those already known."""
    known = {id(w) for w in but}
    return [w for w in words if id(w) not in known and any(_meet(w, t) for t in these)]


def _line_at(w: Word, old: list[Word]) -> tuple[str, ...]:
    """The line of the word whose place `w` takes, by height. A word read out of several lines
    (the numbers down a margin, read as one) names no line, and `w` keeps its own."""
    near = min(old, key=lambda o: abs(o.box[1] + o.box[3] - w.box[1] - w.box[3]))
    tall = near.box[3] - near.box[1] > 2 * (w.box[3] - w.box[1])
    return ("own", *w.line) if tall else near.line


def _surer(base: list[Word], more: list[Word]) -> list[Word]:
    out, seen = list(base), set()
    for w in more:
        if id(w) in seen:
            continue
        new, old = [w], []
        while True:  # the words of the two passes that cover one place
            olds = _meeting(out, new, old)
            old += olds
            news = _meeting(more, old, new)
            new += news
            if not olds and not news:
                break
        seen |= {id(a) for a in new}
        lost = old and not _bare(old) and _bare(new) and _mean(new) >= SURE  # '.' for '1.'
        if not lost and (not old or (_bare(old) == _bare(new) and min(b.sure for b in old) >= 30)):
            continue
        if (
            lost
            or _mean(new) > _mean(old) + SURER
            or min(a.sure for a in new) > (min(b.sure for b in old) + SURER)
        ):
            at = next(k for k, b in enumerate(out) if b is old[0])
            put = [Word(_line_at(a, old), a.box, a.sure, a.text) for a in new]
            kept = [b for b in out if all(b is not x for x in old)]
            out = [*kept[:at], *put, *kept[at:]]
    return out


def _whole_values(out: list[Word], read: list[Word]) -> list[Word]:
    """'21:18:33' for '21', '18' and '33', where one pass reads a time or a date as one and
    another reads the same digits in pieces."""
    for w in read:
        if not _TIME_OR_DATE.fullmatch(w.text):
            continue
        old = [o for o in out if _meet(o, w)]
        digits = "".join(c for o in sorted(old, key=lambda o: o.box[0]) for c in o.text)
        if len(old) < 2 or re.sub(r"\D", "", digits) != re.sub(r"\D", "", w.text):
            continue
        if any(c.isalpha() for c in digits):
            continue
        at = next(k for k, o in enumerate(out) if o is old[0])
        kept = [o for o in out if all(o is not x for x in old)]
        out = [*kept[:at], Word(_line_at(w, old), w.box, w.sure, w.text), *kept[at:]]
    return out


HARD = 50  # a number read with less than this is wrong as often as not
HARDER = 20  # and a word is nearly always


def hard_to_read(words: Sequence[Word]) -> str:
    """The numbers and words of a scan that text recognition gave without being sure of them."""
    out = []
    for w in words:
        digits, signs = sum(c.isdigit() for c in w.text), sum(c.isalnum() for c in w.text)
        if signs >= 3 and w.sure < (HARD if digits >= 2 else HARDER):
            out.append(w.text)
    return " ".join(out)


def _mean(words: Sequence[Word]) -> float:
    return sum(w.sure for w in words) / len(words)


def _in_count(words: list[Word], more: list[Word]) -> list[Word]:
    """With the numbers read less surely that count on from the number above or to the one below,
    in one column with them."""
    column = [w for w in words if _NUMBER.fullmatch(w.text)]
    value = lambda w: int(re.sub(r"\D", "", w.text))  # noqa: E731
    waiting = [
        w
        for w in more
        if _NUMBER.fullmatch(w.text) and w.sure >= 25 and not any(_meet(w, h) for h in words)
    ]
    out = list(words)
    found = True
    while found:
        found = False
        for w in list(waiting):
            near = sorted(
                (c for c in column if abs(c.box[0] - w.box[0]) <= 12), key=lambda c: c.box[1]
            )
            over = next((c for c in reversed(near) if c.box[1] < w.box[1]), None)
            under = next((c for c in near if c.box[1] > w.box[1]), None)
            if (over and value(w) == value(over) + 1) or (under and value(w) == value(under) - 1):
                new = Word(("in count", *w.line), w.box, w.sure, w.text)
                out.append(new)
                column.append(new)
                waiting.remove(w)
                found = True
    return out


# ---------------------------------------------------------------- the lines drawn on the page


@dataclass(frozen=True)
class Drawn:
    """The lines drawn on a page, each by its place: across as (height, from, to), and down as
    (place, from, to), in points from the page's top left."""

    across: tuple[tuple[float, float, float], ...] = ()
    down: tuple[tuple[float, float, float], ...] = ()
    bars: tuple[Box, ...] = ()  # black, over words

    def between(self, a: Box, b: Box) -> bool:
        """A line down the page parts two pieces of one line of text."""
        y = (max(a[1], b[1]) + min(a[3], b[3])) / 2
        return any(a[2] - 2 <= x <= b[0] + 2 and y0 <= y <= y1 for x, y0, y1 in self.down)

    def straight(self, falls: float, middle: float) -> Drawn:
        across = ((y - falls * ((a + b) / 2 - middle), a, b) for y, a, b in self.across)
        return Drawn(tuple(sorted(across)), self.down, self.bars)

    def is_line(self, w: Sequence) -> bool:
        """The word is a sign made of a line down the page: '|' between two cells."""
        return not any(c.isalnum() or c in "$#%&@*_" for c in w[4]) and any(
            w[0] - 4 <= x <= w[2] + 4 and a - 2 <= (w[1] + w[3]) / 2 <= b + 2
            for x, a, b in self.down
        )

    def cell(self, box: Box) -> tuple[float, float, float, float] | None:
        """The cell the box stands in: its four lines. None when it is in none."""
        x, y = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
        over = [h for h, a, b in self.across if a - 3 <= x <= b + 3]
        beside = [p for p, a, b in self.down if a - 3 <= y <= b + 3]
        top = max((h for h in over if h <= y), default=None)
        foot = min((h for h in over if h > y), default=None)
        left = max((p for p in beside if p <= x), default=None)
        right = min((p for p in beside if p > x), default=None)
        if top is None or foot is None or left is None or right is None:
            return None
        return (top, left, foot, right)


NO_LINES = Drawn()
STRIP = 36  # dots: a drawn line is dark along strips of this length
DARK = 225  # of 255: this much of a strip is
CELL = 4  # dots: what is dark for three such cells both ways is a surface
_BOX, _NEAREST, _TRANSPOSE = 4, 0, 5  # Pillow's numbers for them


def drawn_lines(image: Any, scale: float) -> Drawn:
    """The lines of a picture of a page (as pdfium's to_pil gives it), at 144 dots to the inch or
    about that. The table that a photographed sheet lies on, and a black bar, are no lines."""
    dark = image.convert("L").point(lambda v: 255 if v < 200 else 0)
    bars: tuple[Box, ...] = ()
    if any(surface := _surfaces(dark)):
        bars = _bars(surface, dark.width // CELL, scale)
        dark = _without(dark, surface)
    across = _strips(dark)
    down = _strips(dark.transpose(_TRANSPOSE))
    place = lambda lines: tuple(  # noqa: E731
        sorted((at / scale, a / scale, b / scale) for at, a, b in lines)
    )
    return Drawn(place(across), place(down), bars)


def _surfaces(dark: Any) -> list[int]:
    """The cells of the picture's black surfaces, a number for each row with a bit for each."""
    wide, high = dark.width // CELL, dark.height // CELL
    small = dark.crop((0, 0, wide * CELL, high * CELL)).resize((wide, high), _BOX)
    dots = small.point(lambda v: 49 if v >= 240 else 48).tobytes()  # '1' or '0'
    rows = [int(dots[y * wide : (y + 1) * wide], 2) for y in range(high)]
    inner = [0, *(a & b & c & (b << 1) & (b >> 1) & (a << 1) & (a >> 1) & (c << 1) & (c >> 1)
                  for a, b, c in zip(rows, rows[1:], rows[2:], strict=False)), 0]  # fmt: skip
    return _wider(inner, wide)


def _wider(rows: list[int], wide: int) -> list[int]:
    """With the cells around them."""
    full = (1 << wide) - 1
    out = [(r | r << 1 | r >> 1) & full for r in rows]
    return [
        r | (out[y - 1] if y else 0) | (out[y + 1] if y + 1 < len(out) else 0)
        for y, r in enumerate(out)
    ]


def _without(dark: Any, surface: list[int]) -> Any:
    wide = dark.width // CELL
    mask = dark.resize((wide, len(surface)), _NEAREST)
    mask.frombytes(
        "".join(f"{r:0{wide}b}" for r in _wider(surface, wide)).encode().translate(_FULL)
    )
    out = dark.copy()
    out.paste(0, (0, 0), mask.resize((wide * CELL, len(surface) * CELL), _NEAREST))
    # what is left of the last cells, narrower than one
    out.paste(0, (wide * CELL, 0, dark.width, dark.height))
    out.paste(0, (0, len(surface) * CELL, dark.width, dark.height))
    return out


_FULL = bytes.maketrans(b"01", b"\x00\xff")


def _bars(surface: list[int], wide: int, scale: float) -> tuple[Box, ...]:
    """The black surfaces as high as a line or a few, and full: what covers words."""
    high = len(surface)
    left = {
        y * wide + x
        for y, r in enumerate(surface)
        if r
        for x, bit in enumerate(f"{r:0{wide}b}")
        if bit == "1"
    }
    out = []
    while left:
        part, edge = 0, [left.pop()]
        x0 = x1 = edge[0] % wide
        y0 = y1 = edge[0] // wide
        while edge:
            k = edge.pop()
            part += 1
            x, y = k % wide, k // wide
            x0, x1, y0, y1 = min(x0, x), max(x1, x), min(y0, y), max(y1, y)
            for n, there in ((k - 1, x > 0), (k + 1, x < wide - 1), (k - wide, 1), (k + wide, 1)):
                if there and n in left:
                    left.remove(n)
                    edge.append(n)
        box = tuple(v * CELL / scale for v in (x0, y0, x1 + 1, y1 + 1))
        full = part >= 0.85 * (x1 - x0 + 1) * (y1 - y0 + 1)
        inside = x0 > 2 and y0 > 2 and x1 < wide - 3 and y1 < high - 3
        if full and inside and box[2] - box[0] >= 12 and 6 <= box[3] - box[1] <= 60:
            out.append(box)
    return tuple(out)  # type: ignore[arg-type]


def _strips(dark: Any) -> list[tuple[float, float, float]]:
    """The lines that run across the picture: strips that are dark from end to end and follow each
    other, a dot higher or lower on a sheet that lies a little crooked."""
    wide, high = dark.size
    n = wide // STRIP
    if n < 2:
        return []
    dots = dark.crop((0, 0, n * STRIP, high)).resize((n, high), _BOX).tobytes()
    at = [
        (x, y)
        for y in range(high)
        if max(row := dots[y * n : (y + 1) * n]) >= DARK
        for x, v in enumerate(row)
        if v >= DARK
    ]
    open_: list[list[tuple[int, int]]] = []
    for x, y in sorted(at):
        run = next((r for r in open_ if 0 <= x - r[-1][0] <= 1 and abs(y - r[-1][1]) <= 2), None)
        if run is None:
            open_.append([(x, y)])
        else:
            run.append((x, y))
    out = []
    for r in open_:
        if r[-1][0] - r[0][0] >= 1:  # two strips or more
            y = sum(y for _, y in r) / len(r)
            if not any(abs(y - o[0]) <= 3 and o[1] <= r[-1][0] * STRIP and o[2] >= r[0][0] * STRIP
                       for o in out):  # fmt: skip
                out.append((y, (r[0][0] - 0.5) * STRIP, (r[-1][0] + 1.5) * STRIP))
    return out


# ---------------------------------------------------------------- lines in reading order


def slope(lines: Sequence[Sequence[Box]]) -> float:
    """How far the lines of a crooked sheet fall for each point they run to the right."""
    falls = []
    for boxes in lines:
        if len(boxes) >= 6 and boxes[-1][2] - boxes[0][0] >= 150:
            a, b = boxes[: len(boxes) // 2], boxes[len(boxes) // 2 :]
            middle = lambda part, i: median((w[i] + w[i + 2]) / 2 for w in part)  # noqa: E731
            falls.append((middle(b, 1) - middle(a, 1)) / (middle(b, 0) - middle(a, 0)))
    return median(falls) if len(falls) >= 3 else 0.0


def straight(box: Sequence, falls: float, middle: float) -> Box:
    """The box where it would stand if the sheet lay straight."""
    by = falls * ((box[0] + box[2]) / 2 - middle)
    return (box[0], box[1] - by, box[2], box[3] - by)


def level(a: Sequence, b: Sequence) -> bool:
    return min(a[3], b[3]) - max(a[1], b[1]) >= 0.4 * min(a[3] - a[1], b[3] - b[1])


Judge = Callable[[str, str], bool]
_LABEL = re.compile(r"[A-Z][\w /#.()&-]{0,30}:(?:\s|$)")
_HANGS = re.compile(
    r"(?:\(?(?:\d{1,3}|[a-zA-Z]|[ivx]+)[.):]?|[•*-]|.{1,30}:"  # '3.', 'b)', 'YOAKUM:'
    r"|[\[(]?\d{1,2}:\d\d(?::\d\d)?[\])]?(?:\s?[AaPp]\.?[Mm]\.?)?|[QA]\.?)"
)
_SIGNS = re.compile(
    r"\b(?:Judge|Attorney|Agent|Officer|Detective|Deputy|Sergeant|Trooper|Affiant|Notary|Clerk"
    r"|Counsel|Magistrate|Investigator|Signature)\b"
)
# a cell that is whole in one line: 03/14/2023, 9:42:07 PM, 17, (555) 555-0182
_VALUE = re.compile(
    r"#?\d{1,4}\.?"
    r"|\d{1,4}[/.-]\d{1,2}[/.-]\d{2,4}(?:,? \d{1,2}:\d\d(?::\d\d)?(?: ?[AaPp]\.?[Mm]\.?)?)?"
    r"|\d{1,2}:\d\d(?::\d\d)?(?: ?[AaPp]\.?[Mm]\.?)?(?: [A-Z]{2,4})?"
    r"|(?:\+?1[ -]?)?\(?\d{3}\)?[ -]?\d{3}-\d{4}"
)
_TIME_OR_DATE = re.compile(r"\d{1,2}:\d\d:\d\d|\d{1,2}/\d{1,2}/\d{2,4}|\d{4}-\d\d-\d\d")
GUTTER = 7.0  # points of blank between two columns
NARROW = 5.0  # between those of a table or a page already found, where a line runs long


def in_order(raw: list[list], goes_on: Judge, drawn: Drawn) -> list[list]:
    """The pieces of a page's lines in reading order. `goes_on(a, b)`: line b goes on with the
    sentence of line a."""
    if numbers := _margin_numbers(raw):
        at = {id(r) for r in numbers}
        return [*in_order([r for r in raw if id(r) not in at], goes_on, drawn), *numbers]
    cells: dict[tuple, list[list]] = {}
    for r in raw:
        cell = drawn.cell(tuple(r[:4]))  # type: ignore[arg-type]
        if cell is not None:
            cells.setdefault(cell, []).append(r)
    if len(cells) < 3 or len({c[1] for c in cells}) < 2:
        return _by_blanks(raw, goes_on)  # the frame around a page or a note is no table
    held = {id(r) for rs in cells.values() for r in rs}
    top, foot = min(c[0] for c in cells), max(c[2] for c in cells)
    tables = []
    for c in sorted(cells, key=lambda c: (round(c[0] / 4), c[1])):
        tables += _by_blanks(cells[c], goes_on)
    middle = lambda r: (r[1] + r[3]) / 2  # noqa: E731
    rest = [r for r in raw if id(r) not in held]
    over = _by_blanks([r for r in rest if middle(r) < top], goes_on)
    under = _by_blanks([r for r in rest if middle(r) > foot], goes_on)
    beside = [r for r in rest if top <= middle(r) <= foot]
    if not beside:
        return [*over, *tables, *under]
    # two tables with text between them, or words beside one: down the page
    out: list[list] = []
    waiting = _by_blanks(beside, goes_on)
    for r in tables:
        cell = drawn.cell(tuple(r[:4]))  # type: ignore[arg-type]
        while waiting and cell and middle(waiting[0]) < cell[0]:
            out.append(waiting.pop(0))
        out.append(r)
    return [*over, *out, *waiting, *under]


def _margin_numbers(raw: list[list]) -> list[list]:
    """What stands left of the text where most of it counts the lines of numbered paper."""
    text = min((r[0] for r in raw if len(r[4].split()) >= 5), default=0.0)
    margin = sorted((r for r in raw if r[2] <= text and r[2] - r[0] <= 24), key=_mid)
    numbers = [int(r[4]) for r in margin if r[4].isdecimal()]
    up = sum(0 < b - a <= 3 for a, b in zip(numbers, numbers[1:], strict=False))
    return margin if up >= 12 and len(numbers) >= 0.6 * len(margin) else []


def _by_blanks(raw: list[list], goes_on: Judge) -> list[list]:
    rows: list[list[list]] = []
    for r in sorted(raw, key=lambda r: r[1] + r[3]):
        for row in reversed(rows[-6:]):
            near = min(row, key=lambda a: max(a[0] - r[2], r[0] - a[2]))
            if max(near[0] - r[2], r[0] - near[2]) > -2 and level(r, near):
                row.append(r)
                row.sort(key=lambda a: a[0])
                break
        else:
            rows.append([r])
    out: list[list] = []
    k = 0
    while k < len(rows):
        end, gutters = _columns(rows, k)
        if end - k < 2:
            out += rows[k]
            k += 1
            continue
        out += _side_by_side(rows[k:end], gutters, goes_on)
        k = end
    return out


def cells_apart(raw: list[list], goes_on: Judge) -> list[list]:
    """The pieces of a page's lines, given in the order the file holds them. Where it holds a table
    line by line, so that a cell's second line comes after the first lines of the cells beside it,
    each cell is one piece after the other."""
    rows: list[list[list]] = []
    for r in raw:
        if rows and level(r, rows[-1][-1]) and r[0] >= rows[-1][-1][2]:
            rows[-1].append(r)
        else:
            rows.append([r])
    out: list[list] = []
    k = 0
    while k < len(rows):
        if len(rows[k]) < 2:
            out += rows[k]
            k += 1
            continue
        end, gutters = _columns(rows, k)
        down = all(_mid(b[0]) > _mid(a[0]) for a, b in zip(rows[k:end], rows[k + 1 : end],
                                                           strict=False))  # fmt: skip
        if end - k >= 2 and down and _tabbed(rows[k:end], gutters):
            now = [r for row in rows[k:end] for r in row]
            new = _side_by_side(rows[k:end], gutters, goes_on)
            place = {id(r): i for i, r in enumerate(now)}
            cut = any(
                goes_on(a[4], b[4]) and place[id(b)] > place[id(a)] + 1
                for a, b in zip(new, new[1:], strict=False)
            )
            out += new if cut else now
            k = end
        else:
            out += rows[k]
            k += 1
    return out


def _tabbed(rows: list[list[list]], gutters: list[tuple[float, float]]) -> bool:
    """Three columns or more, wide blanks between them, and the lines of each start at one place.
    The blanks of a justified line stand where they fall."""
    if len(gutters) < 2 or any(b - a < 12 for a, b in gutters):
        return False
    columns = _by_column([r for row in rows for r in row], gutters)
    return all(
        c and sum(abs(r[0] - median(q[0] for q in c)) <= 2 for r in c) >= 0.8 * len(c)
        for c in columns
    )


def _columns(rows: list[list[list]], k: int) -> tuple[int, list[tuple[float, float]]]:
    """Where the rows that share a blank down the page with row `k` end, and those blanks."""
    row, first = list(rows[k]), k
    while first + 1 < len(rows) and _beside(rows[k], rows[first + 1]):
        first += 1  # '9:42 PM' beside the middle of two lines
        row += rows[first]
    gutters = _blanks(row)
    if not gutters:
        return k + 1, []
    both, last = first, first  # the last row with words on two sides of a blank
    foot = max(r[3] for r in row)
    for j in range(first + 1, len(rows)):
        if min(r[1] for r in rows[j]) - foot > 45:
            break
        foot = max(foot, *(r[3] for r in rows[j]))
        left = []
        for a, b in gutters:
            for r in rows[j]:
                if r[2] > a and r[0] < b:  # it reaches into the blank
                    if r[0] <= a or (r[2] < b and r[0] - a <= b - r[2]):
                        a = r[2]
                    else:
                        b = r[0]
            if b - a >= NARROW:
                left.append((a, b))
        if not left:
            break
        gutters, last = left, j
        near = [*rows[j - 1], *rows[j]] if _beside(rows[j - 1], rows[j]) else rows[j]
        if any(r[2] <= a and q[0] >= b for a, b in left for r in near for q in near):
            both = j
    if last == k:
        return k + 1, []
    kept = _blanks([r for row in rows[k : both + 1] for r in row], NARROW)
    if not kept:
        return k + 1, []
    # the lines under the last such row belong to it while they go on in one of the columns
    held = [r for row in rows[k : both + 1] for r in row]
    columns = _by_column(held, kept)
    text = len(columns) == 2 and all(_wide_lines(c) for c in columns)
    end = both + 1
    while end <= last and len(rows[end]) == 1:
        r = rows[end][0]
        side = _column(r, kept)
        above = [a for a in columns[side] if a[1] < r[1]]
        steps = _steps(columns[side])
        usual = steps[len(steps) // 2] if steps else 1.4 * (r[3] - r[1])
        if not above or min(abs(r[0] - a[0]) for a in above) > 4:
            break
        step = _mid(r) - max(_mid(a) for a in above)
        if step > (2.2 if text else 1.6 if side else 1.1) * usual:
            break
        if not side and not text and not steps:
            break
        columns[side].append(r)
        end += 1
    return end, kept


def _beside(a: list[list], b: list[list]) -> bool:
    """The rows stand at heights of their own that are less than a line apart, side by side."""
    return _overlap(a, b) and all(
        q[0] - r[2] >= GUTTER or r[0] - q[2] >= GUTTER for r in a for q in b
    )


def _blanks(pieces: list[list], least: float = GUTTER) -> list[tuple[float, float]]:
    """The blanks that run down between the pieces from the top one to the last."""
    out, right = [], None
    for r in sorted(pieces, key=lambda r: r[0]):
        if right is not None and r[0] - right >= least:
            out.append((right, r[0]))
        right = max(right or 0.0, r[2])
    return out


def _mid(r: Sequence) -> float:
    return (r[1] + r[3]) / 2


def _column(r: list, gutters: list[tuple[float, float]]) -> int:
    return sum(r[0] >= (a + b) / 2 for a, b in gutters)


def _by_column(pieces: list[list], gutters: list[tuple[float, float]]) -> list[list[list]]:
    out: list[list[list]] = [[] for _ in range(len(gutters) + 1)]
    for r in pieces:
        out[_column(r, gutters)].append(r)
    return out


def _steps(column: list[list]) -> list[float]:
    """From one line of a column to the next, the smallest first. The pieces of one line of it
    are none."""
    at = sorted(_mid(r) for r in column)
    high = median(r[3] - r[1] for r in column) if column else 0.0
    return sorted(b - a for a, b in zip(at, at[1:], strict=False) if b - a > 0.6 * high)


def _wide_lines(column: list[list]) -> bool:
    """Lines of text: most of them have words enough for a sentence."""
    return len(column) >= 4 and sum(len(r[4].split()) >= 4 for r in column) >= 0.6 * len(column)


def _side_by_side(
    rows: list[list[list]], gutters: list[tuple[float, float]], goes_on: Judge
) -> list[list]:
    held = [r for row in rows for r in row]
    columns = _by_column(held, gutters)
    steps = sorted(x for c in columns for x in _steps(c))
    usual = steps[len(steps) // 5] if steps else 0.0
    text = [_line_step(c, goes_on) for c in columns]
    # a blank across all the columns, wider than the one from line to line
    groups: list[list[list[list]]] = [[rows[0]]]
    for row in rows[1:]:
        above = _by_column([r for g in groups[-1] for r in g], gutters)
        below = _by_column(row, gutters)
        foot = max(r[3] for g in groups[-1] for r in g)
        apart = [
            (min(_mid(r) for r in b) - max(_mid(r) for r in a)) / (own or usual or 1.0)
            for a, b, own in zip(above, below, text, strict=True)
            if a and b
        ]
        tall = median(r[3] - r[1] for r in row)
        if min(r[1] for r in row) > foot - 0.3 * tall and (
            min(apart) > 1.25 if apart else min(r[1] for r in row) - foot > 0.8 * tall
        ):
            groups.append([row])
        else:
            groups[-1].append(row)
    if len(columns) == 2:
        if all(_wide_lines(c) and _runs_on(c, goes_on) for c in columns) and (
            4 * (len(groups) - 1) <= len(rows)
        ):
            return [*columns[0], *columns[1]]
        # a column of names in the margin, its lines closer than those of the text beside it
        right, left = text[1], _steps(columns[0])
        hangs = all(_HANGS.fullmatch(r[4].strip()) for r in columns[0])
        alone = sum(not any(level(r, q) for q in columns[1]) for r in columns[0])
        if (
            right
            and len(left) >= 3
            and left[len(left) // 5] < 0.8 * right
            and not hangs
            and alone >= 0.4 * len(columns[0])
        ):
            return [*columns[0], *columns[1]]
    out: list[list] = []
    for group in groups:
        for part in _items(group, gutters, goes_on):
            if len(part) == 1 or _row_by_row(part, gutters, goes_on):
                out += [r for row in part for r in row]
            else:
                out += [r for c in _by_column([r for row in part for r in row], gutters) for r in c]
    return out


def _line_step(column: list[list], goes_on: Judge) -> float | None:
    """From one line of a column's sentences to the next."""
    steps = [
        _mid(b) - _mid(a) for a, b in zip(column, column[1:], strict=False) if goes_on(a[4], b[4])
    ]
    return median(steps) if len(steps) >= 2 else None


def _runs_on(lines: list[list], goes_on: Judge) -> bool:
    pairs = list(zip(lines, lines[1:], strict=False))
    n = sum(goes_on(a[4], b[4]) for a, b in pairs)
    return n >= 2 and n >= 0.25 * len(pairs)


def _items(
    group: list[list[list]], gutters: list[tuple[float, float]], goes_on: Judge
) -> list[list[list[list]]]:
    """The rows parted at each number, name or time that hangs left of the words it opens."""
    firsts = [[r for r in row if _column(r, gutters) == 0] for row in group]
    held = [r for f in firsts for r in f]
    if any(_overlap(a, b) for a, b in zip(group, group[1:], strict=False)):
        return [group]  # a cell of one line stands beside the middle of one of two
    if not held or not all(_HANGS.fullmatch(r[4].strip()) for r in held):
        # some rows go on in the later columns only, between those that a first cell opens
        opens = [k for k, f in enumerate(firsts) if f]
        if len(opens) < 2 or opens[-1] - opens[0] + 1 == len(opens) and len(gutters) == 1:
            return [group]
        if len(opens) == len(group) or any(
            goes_on(a[4], b[4]) for a, b in zip(held, held[1:], strict=False)
        ):
            return [group]
    out: list[list[list[list]]] = []
    for first, row in zip(firsts, group, strict=True):
        if first or not out:
            out.append([row])
        else:
            out[-1].append(row)
    return out


def _overlap(a: list[list], b: list[list]) -> bool:
    """Two rows stand at heights of their own that are less than a line apart."""
    return any(
        0 < _mid(q) - _mid(r) < 0.9 * max(r[3] - r[1], q[3] - q[1])
        and (q[0] >= r[2] or r[0] >= q[2])
        for r in a
        for q in b
    )


def _row_by_row(part: list[list[list]], gutters: list[tuple[float, float]], goes_on: Judge) -> bool:
    """Lines of single cells, each row read across; else each column is one cell of several lines,
    or a block of its own, read before the next."""
    cells = _by_column([r for row in part for r in row], gutters)
    if _a_line_each(part, gutters):
        return True
    if any(goes_on(a[4], b[4]) for c in cells for a, b in zip(c, c[1:], strict=False)):
        return False
    if any(_overlap(a, b) for a, b in zip(part, part[1:], strict=False)):
        return False
    firsts = [any(_column(r, gutters) == 0 for r in row) for row in part]
    if len(cells) > 2:
        return sum(firsts) != 1
    if sum(firsts) == 1 and firsts[0]:
        return False
    labelled = [sum(bool(_LABEL.match(r[4])) for r in c) for c in cells]
    if min(labelled) >= 2:
        return False
    signs = [sum(bool(_SIGNS.search(r[4])) for r in c) for c in cells]
    return not (len(part) <= 5 and min(signs) >= 1)


def _a_line_each(part: list[list[list]], gutters: list[tuple[float, float]]) -> bool:
    """Every row under the heading has its own date, time or number, or one of a few names that
    come again: a log of messages, where 'can u do 300' under 'where u at' is no second line."""
    rows = [_by_column(row, gutters) for row in part]
    for c in range(len(gutters) + 1):
        for body in (rows, rows[1:]):
            held = [" ".join(r[4].strip() for r in row[c]) for row in body]
            if len(held) >= 2 and all(_VALUE.fullmatch(h) for h in held):
                return True
            names = len(held) >= 4 and all(h and len(h.split()) <= 2 for h in held)
            if names and 2 * len(set(held)) <= len(held):
                return True
    return False
