"""The block "What Mabillon picked out of this claim" (eval/fidelity/read_claim_words.py).

The block is written here as the app draws it (ui/pages.py `_claim_words`, #377), for a claim of
the synthetic case01 whose checks are taken away. That the app's own blocks read clean is held on
the pages of three public phones (docs/changelog/)."""

from __future__ import annotations

import dataclasses
import re
import shutil
import sqlite3
from collections import Counter

import pytest

from eval.fidelity import read_claim_words as rw
from eval.fidelity import trace_citations as tc
from eval.fidelity.read_words import PageReader
from tests.test_fidelity_reader import ZONES, _faults, case  # noqa: F401 - the audited case

CLAIM = (
    "PETROV texted “ok works,” to +1 (212) 555-0122 on March 9, 2026, by WhatsApp and PETROV called"
    " it twice."
)
PICKED = (
    "<span class='q'>PETROV</span>; \"<span class='q'>ok works</span>\"; <span class='q'>+1 (212)"
    " 555-0122</span>; <span class='q'>March 9, 2026</span>; <span class='q'>WhatsApp</span>"
)
REST = "<span class='q'>texted</span>; <span class='q'>called</span>; <span class='q'>twice</span>"
NOT_CHECKED = (
    "<p>All of these words are the claim's own, not findings. Mabillon did not check whether any of"
    " them is right or is in the files.</p>"
)
NONE_SEARCHED = "<p>No record was searched for this claim, so none is shown here.</p>"
BLOCK = (
    f"{NONE_SEARCHED}<details class='why-tech claim-words'><summary>What Mabillon picked out of"
    " this claim</summary><p><b>Names, phone numbers, dates, times, apps and quoted words:</b>"
    f" {PICKED}</p><p><b>Other words in the claim, which it did not pick out:</b> {REST}</p>"
    f"{NOT_CHECKED}</details>"
)


@pytest.fixture(scope="module")
def reader(case, tmp_path_factory) -> PageReader:  # noqa: F811
    """The case with C09 untested and in these words."""
    db = tmp_path_factory.mktemp("words") / "case01.db"
    shutil.copy(case[0], db)
    c = sqlite3.connect(db)
    c.execute("UPDATE claims SET text = ? WHERE id = 'C09'", (CLAIM,))
    c.commit()
    c.close()
    r = tc.page_reader(db, ZONES)
    assert r is not None
    claim = r.words.claims["C09"]
    for held in (claim.assumptions, claim.checks, claim.items):
        held.clear()
    return r


def _said(r: PageReader, block: str, page: str = "claim_C09.html") -> Counter:
    return _faults(r, page, f"<html><body><div class='v-blocks'>{block}</div></body></html>")


def test_a_block_as_drawn_reads_clean(reader):
    # a page that is only the block lacks the rest of the page, and the same without the block
    assert _said(reader, BLOCK) == _said(reader, "")


FAULTS = {
    "a word that is not the claim's": ("ok works", "ok, works"),
    "a number that is not the claim's": ("555-0122", "555-0123"),
    "part of a word": (">called<", ">call<"),
    "a part left out": ("; <span class='q'>twice</span>", ""),
    "a part twice": ("twice</span>", "twice</span>; <span class='q'>twice</span>"),
    "two parts turned round": (
        "called</span>; <span class='q'>twice",
        "twice</span>; <span class='q'>called",
    ),
    "quotation marks the claim lacks": (
        "<span class='q'>WhatsApp</span>",
        "\"<span class='q'>WhatsApp</span>\"",
    ),
    "quoted words with no marks": (
        "\"<span class='q'>ok works</span>\"",
        "<span class='q'>ok works</span>",
    ),
    "a word that is no name, number, date or app": (
        PICKED,
        f"{PICKED}; <span class='q'>twice</span>",
    ),
    "the note left out": (NOT_CHECKED, ""),
    "the line above left out": (NONE_SEARCHED, ""),
    "the lists left out": (BLOCK, NONE_SEARCHED),
    "the fold drawn open": ("claim-words'>", "claim-words' open>"),
    "a finding": ("so none is shown here", "and none was found"),
    "a stray sentence": ("</details>", "<p>Not so.</p></details>"),
    "a word of its own in a list": ("twice</span>", "twice</span> (not found)"),
    "the block twice": (BLOCK, BLOCK + BLOCK),
}  # fmt: skip


@pytest.mark.parametrize("what", sorted(FAULTS))
def test_a_change_to_a_block_is_a_fault(reader, what):
    old, new = FAULTS[what]
    assert BLOCK.count(old) == 1, old
    assert _said(reader, BLOCK.replace(old, new)) - _said(reader, BLOCK), what


@pytest.mark.parametrize("part", ["PETROV", "+1 (212) 555-0122", "March 9, 2026", "WhatsApp"])
def test_a_name_number_date_or_app_said_not_to_be_picked_is_a_fault(reader, part):
    span = f"<span class='q'>{part}</span>"
    gone = re.sub(rf"{re.escape(span)}; |; {re.escape(span)}", "", BLOCK, count=1)
    at = gone.index(REST)
    parts = sorted([part, "texted", "called", "twice"], key=CLAIM.index)
    listed = "; ".join(f"<span class='q'>{x}</span>" for x in parts)
    assert _said(reader, gone[:at] + listed + gone[at + len(REST) :]) - _said(reader, BLOCK)


def test_a_claim_with_nothing_to_pick_says_so_only_when_every_word_is_listed(reader):
    nothing = (
        "<p>Mabillon could not pick out any name, phone number, date, time, app or quoted words in"
        " this claim. It may still name some.</p>"
    )
    names = BLOCK[BLOCK.index("<p><b>Names") : BLOCK.index("<p><b>Other")]
    block = BLOCK.replace(names, nothing)
    assert _said(reader, block) - _said(reader, BLOCK)
    claim = reader.words.claims["C09"]
    try:
        object.__setattr__(claim, "text", "He texted, called twice.")
        assert _said(reader, block) - _said(reader, "") == Counter()
    finally:
        object.__setattr__(claim, "text", CLAIM)


def test_a_claim_that_was_tested_has_no_such_block(reader):
    assert _said(reader, BLOCK, "claim_C05.html") - _said(reader, "", "claim_C05.html")


TIMES = [
    "half past nine",
    "half past nine in the morning",
    "ten past eight",
    "a quarter to midnight",
    "ten minutes before noon",
    "half an hour after 11",
    "ten o’clock",
    "midnight",
    "2130 hrs",
    "3/9/2026",
    "27 July",
    "the 1st of May",
    "9 Mar 2026",
]


@pytest.mark.parametrize("time", TIMES)
def test_a_time_said_in_words_belongs_in_the_first_list_only(reader, time):
    """#377 picks these out; the tracer called them no time, and passed them as not picked."""
    span = f"<span class='q'>{time}</span>"
    drawn = BLOCK.replace("<span class='q'>March 9, 2026</span>", span)
    unpicked = BLOCK.replace("; <span class='q'>March 9, 2026</span>", "")
    texted = "<span class='q'>texted</span>"
    unpicked = unpicked.replace(texted, f"{texted}; {span}")
    claim = reader.words.claims["C09"]
    try:
        object.__setattr__(claim, "text", CLAIM.replace("March 9, 2026", time))
        assert _said(reader, drawn) == _said(reader, "")
        assert _said(reader, unpicked) - _said(reader, "")
    finally:
        object.__setattr__(claim, "text", CLAIM)


def test_a_count_beside_to_is_not_a_time(reader):
    for words in ("ten to twelve calls", "hours before two", "minutes after nine calls"):
        assert not rw._WHEN.search(words), words
    assert not rw._TIME.search("one to two")
    assert not rw._WHEN.search("Item 5 may hold it")


def test_a_claim_with_only_side_assumptions_is_untested_too(reader):
    claim, tested = reader.words.claims["C09"], reader.words.claims["C05"]
    side = next(a for c in reader.words.claims.values() for a in c.assumptions if a.core)
    try:
        claim.assumptions.append(dataclasses.replace(side, core=False))
        assert _said(reader, BLOCK) == _said(reader, "")
    finally:
        claim.assumptions.clear()
    assert any(a.core for a in tested.assumptions)
