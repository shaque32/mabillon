"""A number cut short, as the citation tracer reads it (eval/fidelity/numbers.py, signs.py,
printed_beside.py), against how the product reads the same words. The tracer shares no code with
core/, so the two are held to each other on every pair of the product's own tests and on random
ones.
"""

from __future__ import annotations

import random
import re
from types import SimpleNamespace

import pytest

from core.restore.match import TEXTS_APART, Body, Index, whole_numbers
from core.selection import picks
from eval.fidelity.case_exhibits import CaseExhibits
from eval.fidelity.check_counts import Counts
from eval.fidelity.levelled import level, placed
from eval.fidelity.near_misses import texts_in
from eval.fidelity.numbers import numbers
from eval.fidelity.other_numbers import with_another
from eval.fidelity.printed_beside import words
from tests import test_page_faults as product
from tests import test_quotes_exhibits_timeline as words_cut

PIECES = (
    "1 2 5 12 20 500 000 8 \u00bd \u00bc 1/2 3/16 12/25 . , : / - ' $ \u20ac % \u2030 + ( ) \u2013 "
    " \u2014 \u2212 \u2019 \u200b \u066a \u066b \u2044 \uff0e \uff04 pm am p.m kg kilos at by "
    "about \u0432 \u043e\u043a\u043e\u043b\u043e of monday \u0665 \u00b2 \u20bd B ok"
).split(" ")
GAPS = ["", "", "", " ", " ", " ", "  ", "\n", "\u00a0", "\u202f", "\t"]
SAID = (
    "bring|ok|call me|to the lot|kilos|now|at|about|we want|he owes|for the car|Petrov|pm|by friday"
).split("|")
WRITTEN = (
    "2|2.5|1/2|\u00bd|2 1/2|2 \u00bd|500|$500|\u20ac500|500\u20ac|50%|50 %|1,500|5-6|5\u20136|-5|"
    "555-1234|8:30|8:30 pm|20\u202f000|5'000|5\u2019000|\u0665|50\u066a|12/25|$ 500|-$5|5pm"
).split("|")
BETWEEN = [
    *[" "] * 12,
    ", ",
    ". ",
    ": ",
    " - ",
    "\n",
    "-",
    " \u2014 ",
    " \N{THUMBS UP SIGN} ",
    " \u00ab ",
    ",",
    " + ",
]
IN_WORDS = (
    "two|two hundred|twenty two|twenty-two|half a dozen|a hundred|five thirty|two and a half|one"
    "|2 dozen|six|sixty|hundred|I can|I can't|can\u2019t|the car|the car's|l'argent|y'all|13|3|-|:"
).split("|")
LABELS = ("Petrov: ", "Bo - ", "$500 for it: ", "8:14 PM: ", "[Bo] ", "Petrov 8:14 PM\n", "a: b: ")


def _message(r: random.Random, written: list[str]) -> str:
    out = r.choice(SAID)
    for _ in range(r.randint(0, 4)):
        out += r.choice(BETWEEN) + r.choice(SAID if r.random() < 0.55 else written)
    return out + r.choice(("", "", ".", "!", " :)", "?"))


def _quote(r: random.Random, message: str) -> str:
    """Some of a message, sometimes changed, and with what is printed beside a quoted message."""
    parts = re.findall(r"\s+|[^\s\w]|\w+", message.split(TEXTS_APART)[0])
    a = r.randint(0, len(parts) // 2)
    parts = parts[a : r.randint(max(a + 1, len(parts) // 2), len(parts))] if a else parts
    if r.random() < 0.35:
        parts[r.randrange(len(parts))] = r.choice(("", ",", " ", "... ", "$", "\u20ac", "5", "-"))
    out = "".join(parts) + r.choice(("", "", "", "", " 8:14 PM", " (8:03 PM)", ".", " ...", "!"))
    out = r.choice(LABELS) + out if r.random() < 0.3 else out
    return f'"{out}"' if r.random() < 0.1 else out


def _differ(monkeypatch, quote: str, messages: list[str]) -> list[tuple[object, object]]:
    """Where the tracer and the product read a line of an exhibit, or a document's quote, apart."""
    monkeypatch.setattr(picks, "place", lambda *a: ())
    index = Index([Body(f"m{i}", "p", str(i), text) for i, text in enumerate(messages)])
    recs = {b.record_id: SimpleNamespace(text=b.text, words=b.text) for b in index._whole}
    counts = object.__new__(Counts)
    counts.recs = recs  # type: ignore[assignment]
    counts.runs = {
        i: [f" {' '.join(words(x))} " for x in texts_in(rec.text)] for i, rec in recs.items()
    }
    pasted = object.__new__(CaseExhibits)
    pasted.facts, pasted.counts, pasted._looks = SimpleNamespace(recs=recs), counts, {}  # type: ignore[assignment]

    lk = picks.look_up(None, quote, 1, index)  # type: ignore[arg-type]
    look = pasted._look(quote)
    by = {how: {i for i, x in look.held.items() if x == how} for how in ("loose", "near")}
    line = (lk.found, set(lk.reworded), lk.near, set(lk.hits), lk.before)
    ours = (
        len(look.held) - len(by["loose"]) - len(by["near"]),
        by["loose"],
        len(by["near"]),
        set(look.held),
        look.before,
    )
    doc = picks.look_up(None, quote, 1, index, whole=True)  # type: ignore[arg-type]
    q = counts.quoted(quote)
    said = (doc.found, doc.loose, doc.near, doc.cut_part, set(doc.hits))
    part = doc.part or bool(doc.cut_part and not doc.found)
    read = (len(q.whole), len(q.loose), len(q.near), len(q.late), q.every)
    return [(x, y) for x, y in ((line, ours), ((*said, part), (*read, q.part))) if x != y]


PAIRS = [
    pair
    for test in (
        product.test_words_that_cut_a_number_short_are_not_found,
        product.test_a_whole_number_at_either_end_is_found,
        product.test_a_document_quote_with_a_label_still_marks_the_message,
        words_cut.test_a_quote_never_cuts_short,
        words_cut.test_a_whole_quote_is_still_found,
    )
    for mark in test.pytestmark
    for pair in mark.args[1]
    if not re.search(r"[\u0400-\u04ff]", pair[1])  # a match between two alphabets is not read here
]


@pytest.mark.parametrize(("quoted", "held"), PAIRS)
def test_the_products_own_pairs_are_read_the_same(monkeypatch, quoted, held) -> None:
    assert len(PAIRS) > 100
    assert _differ(monkeypatch, quoted, [held]) == []


LINES = [
    (x[0], [x[1]] if isinstance(x[1], str) else list(x[1]))
    for test in (
        product.test_another_number_anywhere_in_the_line_refuses_the_last_words,
        words_cut.test_a_line_is_not_found_by_its_last_words_past_a_cut,
    )
    for x in test.pytestmark[0].args[1]
    if not re.search(r"[\u0400-\u04ff]", x[0])
]


@pytest.mark.parametrize(("line", "held"), LINES)
def test_the_products_own_lines_are_read_the_same(monkeypatch, line, held) -> None:
    assert _differ(monkeypatch, line, held) == []


@pytest.mark.parametrize(("seed", "written"), [(12, WRITTEN), (13, IN_WORDS), (14, IN_WORDS)])
def test_random_quotes_are_read_the_same(monkeypatch, seed, written) -> None:
    r = random.Random(seed)  # noqa: S311 - test data
    seen = 0
    for _ in range(6000):
        messages = [_message(r, written) for _ in range(r.randint(1, 3))]
        if r.random() < 0.1:
            messages[0] += TEXTS_APART + _message(r, written)
        if r.random() < 0.3:
            messages.append(re.sub("[$%\u20ac]", "", messages[0]))
        quote = _quote(r, r.choice(messages))
        if r.random() < 0.3:  # another number than the message's
            quote = re.sub(r"\d+", lambda m: r.choice((m[0], "900", "7")), quote)
        if r.random() < 0.3 and written is IN_WORDS:
            quote = re.sub(r"\b(two|one|six)\b", lambda m: r.choice((m[0], "nine", "2")), quote)
        if words(quote):
            seen += 1
            assert _differ(monkeypatch, quote, messages) == [], (quote, messages)
    assert seen > 5000


# a line of an exhibit, a message, and whether it holds the whole line but for its numbers, so that
# the words after the colon are not found alone
OTHER = (
    ("we want 2: call me now", "we want 2 1/2: call me now", True),
    ("$500 for the car: call me now", "\u20ac500 for the car: call me now", True),
    ("he owes 900 - call me now", "he owes 500 - call me now", True),
    # the last words are held too, with a sign of their own: the search meets them first
    ("Petrov: 500 to the lot", "Petrov $500 to the lot", True),
    ("he owes - 900: call me now", "he owes - 500: call me now", True),
    ("Petrov: 900 - call me now", "Petrov: 500 - call me now", True),
    ("he owes 900 ... car: call me now", "he owes 500 for the car: call me now", True),
    ("he owes 900 . . . .5 now: call me", "he owes 500 for .5 now: call me", True),
    ("call him: bring 900 now", "call him: bring 500 now", True),  # the number stands after it
    ("3) call me now", "4) call me now", True),  # a numbered line may be the message's own
    ("8:14 PM 3: call me now", "8:14 PM 4: call me now", True),
    ("come at 8.30: call me now", "come at 8:30: call me now", True),
    ("3, 4: call me now", "3 4: call me now", True),
    ("3 4: call me now", "3 4 5: call me now", True),
    ("ring 919-555-0142: call me now", "ring (919) 555 0142: call me now", True),
    ("Petrov: call me now", "call me now", False),
    ("Petrov 900: call me now", "call me now", False),
    ("Petrov: call me now", "Orlov: call me now", False),
    ("he owes five: call me now", "he owes 5: call me now", True),  # as written, not as counted
    ("he owes two: call me now", "he owes two hundred: call me now", True),
    ("he owes two  hundred: call me now", "he owes Two Hundred: call me now", False),
    ("so I can: call me now", "so I can't: call me now", True),  # a word cut short
    ("so I can't: call me now", "so I can: call me now", False),
    ("he owes 500: call me now", "he owes 500: call me now", False),
    ("he owes 500: call me now", "he owes 500, call me now", False),
    ("he owes \u20ac 5: call me now", "he owes \u20ac5: call me now", False),
    ("he owes 5 - 6: call me now", "he owes 5-6: call me now", False),
    ("he owes 20  000: call me now", "he owes 20\u00a0000: call me now", False),
    ("Petrov 8:14 PM: call me now", "Petrov 9:20 PM: call me now", False),  # a printed label
    ("3/14/2026 8:14: call me now", "3/14/2026 8:15: call me now", False),
    ("3/14/2026 500: call me now", "3/14/2026 900: call me now", True),  # its date is the label's
    ("3/14/2026 500: call me now", "3/15/2026 900: call me now", False),
    ("March 3, 2026 500: call me now", "March 3, 2026 900: call me now", True),
    # a list's number in front of the message's own
    ("3) 437193 is your code", "892734 is your code", False),
    ("3) 437193 is your code", "4) 437193 is your code", True),
    ("3) 437193 is your code", "3) 892734 is your code", True),
    ("he owes 5 - 6: call me now", "he owes 7 - 8: call me now", True),
    ("3: 500 - 600", "4: 500 - 700", False),  # no word that a message could be known by
    # a number inside a message is no list's, unless the same mark stands behind it
    ("500: call me now", "he owes 500.50: call me now", True),
    ("500 - call me now", "he owes 700 \u2014 call me now", True),
    ("3) call me now", "ok\n4) call me now", True),
)


@pytest.mark.parametrize("line", ["2) call me", "Petrov: 2) call me", "2 - call me", "[2] call me"])
@pytest.mark.parametrize(
    "held", ["after 5 call me", "it's 2:30 call me", "at 5, 6 call me", "at 7, call me"]
)
def test_a_lists_number_is_not_one_inside_a_message(monkeypatch, line, held) -> None:
    assert not with_another(held, line, line.index("call"))
    assert _differ(monkeypatch, line, ["call me", held]) == []


@pytest.mark.parametrize(("line", "held", "other"), OTHER)
def test_a_line_held_but_for_a_number_is_not_found_by_its_last_words(
    monkeypatch, line, held, other
) -> None:
    front = max(m.end() for m in re.finditer(r"[:)-] ", line))
    assert with_another(held, line, front) is other
    assert _differ(monkeypatch, line, [held]) == []
    # nor in a message that holds no more than those words, while the first one is in the case
    assert _differ(monkeypatch, line, [held, line[front:]]) == []


# numbers of which none is written as another is
FORMS = (
    "500 500.50 500,50 1500 1,500 1.500 -500 +500 $500 \u20ac500 500\u20ac 50% 50 5.50 5,50 550"
    " 5-50 5/50 500k 500\u043a 500th \u00bd 2\u00bd 2 #2"
).split() + ["2 1/2", "2 500", "1 500", "2 1 2"]
FRONTS = ("{}", "owe him {}", "Petrov {}", "Petrov: {}", "{} for the car", "item {}, lot 7")


@pytest.mark.parametrize("mark", [": ", ") ", "] ", "> ", "| ", " - ", " \u2013 ", " \u2014 "])
def test_no_two_numbers_written_apart_are_one(monkeypatch, mark) -> None:
    """Every pair of forms, in front of the mark and behind it."""
    r = random.Random(mark)  # noqa: S311 - test data
    for front in FRONTS:
        for a in FORMS:
            line = front.format(a) + mark + "call me now"
            at = len(line) - len("call me now")
            assert not with_another(line, line, at), line
            for b in FORMS:
                held = front.format(b) + mark + "call me now"
                same = a.strip("#") == b.strip("#")
                assert with_another(held, line, at) is not same, (line, held)
                behind = [f"{front.format(7)}{mark}bring {x} now" for x in (a, b)]
                assert with_another(behind[1], behind[0], at) is not same, behind
        for a, b in zip(r.sample(FORMS, 6), r.sample(FORMS, 6), strict=True):
            if {a, b} == {"500k", "500\u043a"}:
                continue  # the whole line is found, one alphabet read as the other
            line, held = (front.format(x) + mark + "call me now" for x in (a, b))
            assert _differ(monkeypatch, line, [held, "call me now"]) == [], (line, held)


def test_random_numbers_are_read_whole_the_same() -> None:
    r = random.Random(12)  # noqa: S311 - test data
    for _ in range(40000):
        text = "".join(r.choice(PIECES) + r.choice(GAPS) for _ in range(r.randint(2, 7)))
        assert numbers(text) == whole_numbers(text), text


def test_a_levelled_text_keeps_the_place_of_each_character() -> None:
    text = "  Caf\u00e9  2\u00bd\u200b \u201cOK\u201d\n\u0451 "
    held, first, last = placed(text)
    assert held == level(text) and len(held) == len(first) == len(last)
    for word, there in (
        ("2", "2"),
        ('"ok"', "\u201cOK\u201d"),
        ("\u0435", "\u0451"),
        ("caf", "Caf"),
    ):
        at = held.index(word)
        assert text[first[at] : last[at + len(word) - 1]] == there
