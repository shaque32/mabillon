"""The demo text trim (2026-12-09) on the notices a case page can show: the unfinished-audit
banner and the withheld-rationale card show one line and fold the rest under Read more. Each
test holds the full text to the fold and the short line to the visible page."""

from __future__ import annotations

import html
import re
from types import SimpleNamespace

from core.db import connect
from core.review import withheld as W
from tests import test_read_more as base
from tests.test_read_more import folds, visible
from ui import pages

app = base.app  # the scripted demo, one per module


def text(fragment: str) -> str:
    """HTML as words: tags dropped, entities read."""
    return html.unescape(re.sub(r"<[^>]+>", "", fragment))


def test_partial_banner_shows_the_count_and_folds_which_run(app):
    conn = connect(app.db_path)
    try:
        older = pages.pipeline.last_run(conn)["run_id"]
        run = {
            "status": "running",
            "run_id": "run:partial",
            "manifest": {"C01": 1, "C02": 1},
            "claim_order": ("C01", "C02", "C04"),
        }
        banner = pages.partial_banner(conn, run)
    finally:
        conn.close()
    shown = visible(banner)
    assert "Labeling incomplete: this audit is still running." in shown
    assert "2 of 3 claims are finished and can be reviewed." in shown
    assert "href='/run'" in banner.split("<details", 1)[0]  # the way to the progress shows
    (fold,) = folds(banner)
    words = text(fold)
    assert (
        "Showing run run:partial: 2 of 3 claims are finished and can be reviewed. Claims marked "
        f'"Labeling incomplete" have no verdict yet. The earlier '
        f"completed run {older} is not shown; every verdict here comes from the run above."
    ) in words


def test_withheld_card_shows_the_count_and_folds_the_reports_sentence():
    rows = [W.Withheld("ev:1", "x", "0"), W.Withheld("ev:2", "x", "0", "expert:A", 3)]
    st = SimpleNamespace(withheld=rows, evidence=[], claim=SimpleNamespace(id="C01"), name="C01")
    card = pages._withheld_overview([st])  # type: ignore[list-item]
    summary = W.summary(rows)
    assert "2 model rationales withheld" in visible(card)
    assert "needs expert review" not in visible(card)
    assert folds(card) == [f"<p>{summary}</p>"]
    assert "not yet acknowledged" in visible(card)  # each item's state stays in view
