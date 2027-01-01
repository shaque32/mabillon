"""The counts and times a case shows once an examiner has reviewed it, or once it was audited
again: the count checks (eval/fidelity/check_totals.py) work them out from the rows, and take one
that stands in a line the word reader held whole to the case.

The cases are those of test_fidelity_reviewed.py: synthetic case01, a made-up reviewer, no model.
"""

from __future__ import annotations

import re
import shutil
import sqlite3
from collections import Counter
from pathlib import Path

import pytest

from eval.fidelity import trace_citations as tc
from eval.fidelity.last_audit import TABLES, only_the_last
from tests import test_fidelity_reviewed as reviewed
from tests.test_fidelity_reader import ZONES

case = reviewed.case  # the fixture

# what this made-up case has that no practice phone does: places in an Excel sheet
OTHERWISE = re.compile(r"Excel row|Read in UTC|between these parties instead|the stated time")
PAGES = ("claim", "claims")


def _exact(r, name: str, page: str) -> str:
    kind, _, claim = name.removesuffix(".html").partition("_")
    r.read(kind, name, page, claim if kind == "claim" else None)
    return "\n".join(r.exact)


def _counts(r, name: str, page: str, exact: str | None = None) -> Counter:
    rep = tc.Report()
    held = _exact(r, name, page) if exact is None else exact
    tc.page_counts(r.facts.path, ZONES, {name: page}, rep, {name: held})
    return Counter((f.shown, f.detail) for f in rep.findings if not OTHERWISE.search(f.shown))


def _read(case):
    r, pages = case
    return r, {k: v for k, v in pages.items() if k.split("_")[0].split(".")[0] in PAGES}


def test_every_count_of_a_reviewed_case_is_read(case) -> None:
    r, pages = _read(case)
    assert len(pages) == 21
    for name, page in pages.items():
        assert not _counts(r, name, page), name


@pytest.mark.parametrize(
    ("old", "new"),
    [
        (r"(class='meta'>)\d+( items? on)", r"\g<1>77\2"),
        (r"( on )\d+( records?</span></div><p class='d-part)", r"\g<1>77\2"),
        (r"(<span class='pos'>\d+ of )\d+", r"\g<1>77"),
        (r"(aria-label='Item 1 of )\d+(?='><header)", r"\g<1>77"),
        (r"<li>\d+( records? contradicts? this.*?An expert accepted)", r"<li>77\1"),
        (r"(An expert dismissed )\d+( records? that the count)", r"\g<1>77\2"),
    ],
)
def test_another_count_is_found(case, old: str, new: str) -> None:
    r, pages = _read(case)
    planted = 0
    for name, page in pages.items():
        changed = re.sub(old, new, page, count=1, flags=re.DOTALL)
        if changed != page:
            planted += 1
            assert _counts(r, name, changed) - _counts(r, name, page), name
    assert planted, old


def test_a_time_is_read_only_with_a_line_held_whole(case) -> None:
    """When a verdict was signed stands in no record: the word reader holds the line to the log."""
    r, pages = _read(case)
    name, page = next((k, v) for k, v in pages.items() if "Verdict confirmed by" in v)
    at = re.search(r"Verdict confirmed by .*?(\d{4}-\d\d-\d\d \d\d:\d\d) UTC", page)
    assert at is not None
    assert at[1] in _exact(r, name, page)
    changed = page.replace(at[1], "2031-01-01 10:10")
    assert "2031-01-01 10:10" not in _exact(r, name, changed)


def test_a_part_an_earlier_audit_left_is_not_counted(case, tmp_path: Path) -> None:
    """An audit made again leaves the rows of the one before, and nothing rests on them."""
    r, pages = _read(case)
    name = "claim_C05.html"
    held = _counts(r, name, pages[name])
    old = tmp_path / "again.db"
    shutil.copy(r.facts.path, old)
    c = sqlite3.connect(old)
    before = [c.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in TABLES]  # noqa: S608
    for table, column in (("assumptions", "claim_id"), ("evidence_items", "assumption_id")):
        names = [x[1] for x in c.execute(f"PRAGMA table_info({table})")]
        where = "= 'C05'" if table == "assumptions" else "LIKE 'asm:C05:%'"
        for row in c.execute(f"SELECT * FROM {table} WHERE {column} {where}").fetchall():  # noqa: S608
            new = dict(zip(names, row, strict=True))
            new["id"] += ":before"
            if table == "evidence_items":
                new["assumption_id"] += ":before"
            marks = ", ".join("?" * len(new))
            c.execute(f"INSERT INTO {table} VALUES ({marks})", tuple(new.values()))  # noqa: S608
    c.commit()
    c.close()
    x = sqlite3.connect(f"file:{old}?mode=ro", uri=True)
    assert x.execute("SELECT COUNT(*) FROM evidence_items").fetchone()[0] > before[2]
    only_the_last(x)
    assert before == [x.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in TABLES]  # noqa: S608
    x.close()
    rep = tc.Report()
    tc.page_counts(old, ZONES, {name: pages[name]}, rep, {name: _exact(r, name, pages[name])})
    found = Counter((f.shown, f.detail) for f in rep.findings if not OTHERWISE.search(f.shown))
    assert found == held
