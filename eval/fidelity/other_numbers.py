"""Whether a message holds a whole line but for its numbers, or for a word cut short: "owe him 500:
call now" beside "owe him 500.50: call now", "3) call me now" beside "4) call me now", "so I can:
call" beside "so I can't: call". What stands in front of the colon is then the message's own words
and no printed label, so the words after it are not found alone.

Two numbers are the same only as they are written: "1,500" is not 1500 here, nor "8.30" 8:30, nor
five 5. Which marks may be set differently in one number is a question with no end, and a line that
is refused is shown as cut, with the message beside it.

A number that opens the line with a mark behind it ("2) call me") is a list's or the line's own. It
stands against a message's number only where that one has the same mark behind it, or opens a line
with any such mark, so not against "after 5 call me" or "5 call me". One as long as a phone number
is the sender's, printed in front, and stands against none.

Part of the citation tracer (check_counts.py and case_exhibits.py use it); imports nothing from
core/ or ui/ on purpose.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass, replace
from functools import lru_cache

from eval.fidelity.levelled import as_compared, level
from eval.fidelity.near_misses import texts_in
from eval.fidelity.numbers import count_digits, numbers
from eval.fidelity.printed_beside import CUT, LABEL_END, only_label, times
from eval.fidelity.word_numbers import ending, spelled

_WORD = re.compile(r"[^\W_]+")
_LINES = re.compile("[\n\r\v\f\x85\u2028\u2029]")
_LIST_END = re.compile(r"\.\s+")
_ANY_END = re.compile(rf"{LABEL_END.pattern}|{_LIST_END.pattern}")
_MARKS = " :)]>|-–—"  # what a printed label ends with


@dataclass(frozen=True)
class _Said:
    """One word of a text with its ending, or the numbers that stand side by side
    in it with all that is theirs."""

    text: str
    at: int  # where it starts
    number: bool
    count: int = 0  # how many numbers stand side by side
    after: int = 0  # and how many of them behind the first mark that may end a label
    marks: tuple[str, ...] = ()  # the mark behind each of them, before the next word
    opens: bool = False  # whether no word stands before them on their line
    sender: bool = False  # whether they are as long as a phone number, up to that mark


def _mark_after(text: str, end: int) -> str:
    """The mark between a number that ends here and the next word, if a label or a list's number
    may end with it, or ""."""
    word = _WORD.search(text, end)
    m = _ANY_END.search(text[: word.start()] if word else text, end)
    return re.sub("[–—]", "-", m[0].strip()) if m else ""


@lru_cache(maxsize=4096)
def _said(text: str, apart: tuple[tuple[int, int], ...] = ()) -> tuple[_Said, ...]:
    """The words and numbers of a text. Numbers with no word between them are one, but for those
    in the stretches to keep apart."""
    spots = [m.span() for m in _WORD.finditer(text)]
    # "½" is no word to a pattern of letters and digits in every form a text may write it in
    spots += [(i, i + 1) for i, c in enumerate(text) if unicodedata.category(c) == "No"]
    counted = [(*x, True) for x in (*numbers(text), *spelled(text))]
    joined: list[tuple[int, int, bool]] = []  # and whether it is a number
    for a, b, number in sorted([(*x, False) for x in spots] + counted):
        number = number or any(c.isdigit() for c in level(text[a:b]))
        if joined and a < joined[-1][1]:
            x, y, was = joined[-1]
            joined[-1] = (x, max(b, y), was or number)
        elif joined and not joined[-1][2] and joined[-1][1] == a - 1 and ending(text, a) == b:
            joined[-1] = (joined[-1][0], b, False)
        else:
            joined.append((a, b, number))

    def held(at: int) -> tuple[int, int] | None:
        return next((x for x in apart if x[0] <= at < x[1]), None)

    out: list[list[tuple[int, int, bool]]] = []  # one word each, or the numbers side by side
    for a, b, number in joined:
        if number and out and out[-1][-1][2] and held(a) is held(out[-1][-1][0]) is None:
            out[-1].append((a, b, True))
        elif any(c.isalnum() for c in level(text[a:b])):
            out.append([(a, b, number)])
    words = []
    for run in out:
        a, b, number = run[0][0], run[-1][1], run[0][2]
        if not number:
            words.append(_Said(level(text[a:b]), a, False))
            continue
        listed = not words and _LIST_END.match(text, run[0][1])  # "1. ", in front
        ends = listed or LABEL_END.search(text, run[0][1], b)
        after = sum(x >= ends.end() for x, _, _ in run) if ends else 0
        marks = tuple(_mark_after(text, y) for _, y, _ in run)
        sender = count_digits(text[a : run[-1 - after][1]], True) >= 7
        opens = not _WORD.search(_LINES.split(text[:a])[-1])
        words.append(_Said(as_compared(text[a:b]), a, True, len(run), after, marks, opens, sender))
    return tuple(words)


def _run(
    pieces: list[list[_Said]],
    held: tuple[_Said, ...],
    loose: bool = False,
    label: Sequence[tuple[int, int]] = (),
) -> bool:
    """Whether the held words have each piece in one run, in order. If loose, "can" may stand
    against "can't", and a number against another one; but not a time or a date of a printed label,
    which is nobody's, nor "3) 437193" against a lone 892734: that one stands where the 437193
    does, with no "3)"."""

    def same(x: _Said, y: _Said) -> bool:
        if loose and x is pieces[0][0] and x.number and (mark := x.marks[-1 - x.after]):
            if x.sender or not y.number or y.count <= x.after:
                return False
            theirs = y.marks[-1 - x.after]
            if not theirs or not (y.opens or theirs == mark != "."):
                return False
        if x.text == y.text:
            return True
        if loose and not x.number and y.text.startswith(f"{x.text}'"):
            return True
        free = loose and x.number and y.number and y.count > x.after
        return free and not any(a <= x.at < b for a, b in label)

    at = 0
    for piece in pieces:
        n = len(piece)
        for k in range(at, len(held) - n + 1):
            if all(same(x, y) for x, y in zip(piece, held[k : k + n], strict=True)):
                at = k + n
                break
        else:
            return False
    return True


def with_another(body: str, said: str, front: int) -> bool:
    """Whether a message, in one of the texts its record writes, holds these words but for their
    numbers, any number for any other, or for the ending of a word ("can't"). `front` is where a
    printed label would end: its time and date are to be the same."""
    label = tuple(times(said[:front].rstrip(_MARKS))) if only_label(said[:front]) else ()
    pieces, at = [], 0
    for cut in [*CUT.finditer(said), None]:
        end = cut.start() if cut else len(said)
        shut = tuple((a - at, b - at) for a, b in label if at <= a < end)
        piece = [replace(x, at=x.at + at) for x in _said(said[at:end], shut)]
        pieces += [piece] if piece else []
        at = cut.end() if cut else end
    plain = {x.text for piece in pieces for x in piece if not x.number}
    if not plain:
        return False  # numbers alone are in no message as its own words
    shown = {level(said[a:b]) for a, b in label}
    for text in texts_in(body):
        held = _said(text, tuple(x for x in times(text) if level(text[slice(*x)]) in shown))
        words = {x.text for x in held}
        if not all(x in words or any(y.startswith(f"{x}'") for y in words) for x in plain):
            continue
        if _run(pieces, held, True, label) and not _run(pieces, held):
            return True
    return False
