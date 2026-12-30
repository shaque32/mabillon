"""A case an examiner has reviewed, read whole by the citation tracer: records accepted, dismissed
and opened again, near misses answered, the verdicts run again, some confirmed and some overridden.

The case is the synthetic case01, its labels the scripted ones, the reviewer made up. Each planted
fault changes one thing on a page, and names what kind of fault it is.
"""

from __future__ import annotations

import re
import urllib.parse
from collections import Counter
from html import unescape
from pathlib import Path

import pytest

from core import pipeline
from core.audit import near_miss
from core.contracts import EvidenceStatus, Verdict
from core.db import connect
from core.review import actions
from core.review.redecide import redecide
from eval import run_pipeline
from eval.fidelity import trace_citations as tc
from eval.fidelity.read_words import PageReader
from eval.pipeline_fakes import fake_components
from ui.app import App, Request

ME = "expert:Test Expert"
ZONES = {"item1": "America/New_York", "item2": "America/New_York"}
HOST = {"host": "127.0.0.1:8765"}
YES, NO, OPEN = EvidenceStatus.ACCEPTED, EvidenceStatus.DISMISSED, EvidenceStatus.OPEN
WHY = {YES: "The record says so.", NO: "It is about another matter.", OPEN: "Read it again."}
# what the examiner does with every tenth record, one after the other; nothing with the last
TURNS = [(YES,), (NO,), (YES,), (YES, OPEN), (YES,), (NO, OPEN, YES), (YES,), (YES,), (NO,), ()]


def review(db: Path) -> None:
    """The review itself, through the product's own actions."""
    c = connect(db)
    rows = c.execute("SELECT id FROM evidence_items WHERE stance != 'irrelevant' ORDER BY id")
    for k, (i,) in enumerate(rows.fetchall()):
        for how in TURNS[k % len(TURNS)]:
            actions.decide_evidence(c, i, how, ME, WHY[how])
    run = pipeline.view_run(c)
    answered = 0
    for claim, had in run["manifest"].items():
        checks = pipeline.load_checks(c, had["checks"])
        parts = pipeline.load_assumptions(c, had["assumptions"])
        for group in near_miss.groups(near_miss.shown(c, claim, parts, checks)):
            answered += 1
            seen = near_miss.group_seen(group)
            yes = answered % 2 == 1
            actions.answer_near_miss(c, claim, group[0].check.id, yes, ME, "Read it.", seen=seen)
    redecide(c, ME)
    c.commit()
    last = "(SELECT id FROM pipeline_runs ORDER BY started_at_utc DESC, rowid DESC LIMIT 1)"
    sql = f"SELECT claim_id, verdict FROM verdicts WHERE pipeline_run_id = {last} ORDER BY 1"  # noqa: S608
    by: dict[str, list[str]] = {}
    for claim, verdict in c.execute(sql).fetchall():
        by.setdefault(verdict, []).append(claim)
    for claims in by.values():
        actions.confirm_verdict(c, claims[0], ME, "Agreed.")
    said = "The export may be cut."
    actions.override_verdict(c, by["contradicted"][-1], Verdict.UNPROVEN, ME, said)
    actions.override_verdict(c, by["unproven"][-1], Verdict.CONTRADICTED, ME, "Another number.")
    c.commit()
    c.close()


@pytest.fixture(scope="module")
def case(tmp_path_factory) -> tuple[PageReader, dict[str, str]]:
    """The reviewed case's pages, and the reader of them."""
    db = tmp_path_factory.mktemp("reviewed") / "case01.db"
    run_pipeline.build_case("case01", db).close()
    c = connect(db)
    pipeline.run_audit(c, fake_components(accept=False))
    c.commit()
    c.close()
    review(db)
    app = App(str(db), expert="Test Expert", port=8765)

    def get(path: str, **query: str) -> str:
        return app.handle(Request("GET", path, query, dict(HOST))).text

    paths = {"home": "/", "claims": "/claims", "front": "/report", "report": "/report/read"}
    pages = {f"{name}.html": get(path) for name, path in paths.items()}
    c = connect(db)
    for (i,) in c.execute("SELECT id FROM claims WHERE status != 'removed' ORDER BY id"):
        pages[f"claim_{i}.html"] = get("/claim", id=i)
    c.close()
    held = "".join(page for name, page in pages.items() if name.startswith("claim_"))
    linked = sorted({*re.findall(r"href='/evidence\?id=([^'#]+)", held)})
    for k, i in enumerate(linked):
        pages[f"evidence_{k:03}.html"] = get("/evidence", id=urllib.parse.unquote(unescape(i)))
    r = tc.page_reader(db, ZONES)
    assert r is not None
    return r, pages


def _faults(r: PageReader, name: str, page: str) -> Counter:
    kind, _, claim = name.removesuffix(".html").partition("_")
    found = r.read(kind, name, page, claim if kind == "claim" else None)
    return Counter((f.kind, f.shown, f.should) for f in found)
