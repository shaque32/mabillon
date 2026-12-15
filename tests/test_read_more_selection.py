"""The demo text trim on the Selection, Exhibits and Request letter pages (2026-12-09): each long
explanation shows as one short line, its limit kept in view, with every word of the earlier
wording in a "Read more" fold on the same page. The report's fragments (core/report/) are not
changed; the screen folds them."""

from __future__ import annotations

import html
import re

from core.report.selection import INTRO
from tests.test_read_more import app, folds, get, visible  # noqa: F401
from ui import selection_pages as sel


def text(fragment: str) -> str:
    """An HTML fragment's words, tags dropped and entities read."""
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", fragment)).split())


def test_the_short_lines_are_the_reports_own_sentences_word_for_word():
    lead = INTRO.partition("</p>")[0]
    for sentence in sel.INTRO_SHORT:
        assert sentence in lead
    assert sel.PAIRED_SHORT in sel.PAIRED_INTRO
    assert "the counts cover what was supplied" in sel.COVERAGE_TITLE


def test_selection_opening_shows_its_limits_and_folds_the_whole_paragraph(app):  # noqa: F811
    page = get(app, "/selection")
    # one fold holds the opening paragraph and the definitions: every word, on the page
    assert any(text(INTRO) in text(f) for f in folds(page))
    assert "<details class='terms'>" not in page  # not a second fold beside the first
    shown = text(visible(page))
    assert " ".join(sel.INTRO_SHORT) in shown
    assert "It is for the expert to weigh" not in shown  # the rest waits in the fold


def test_selection_paired_check_keeps_untested_in_view_and_folds_the_paragraph(app):  # noqa: F811
    page = get(app, "/selection")
    # the report still prints the paragraph the screen folds: else the fold would not happen
    assert any(text(sel.PAIRED_INTRO) in text(f) for f in folds(page))
    shown = text(visible(page))
    assert sel.PAIRED_SHORT in shown
    assert "no model ranks anything" not in shown
    # the paired check's own limit for this case stays in view
    assert "so what it left out cannot be listed" in shown


def test_selection_coverage_notice_names_its_limit_in_its_fold_title(app):  # noqa: F811
    page = get(app, "/selection")
    title = re.search(
        r"<div class='banner'><details><summary>(<strong>What this can show.*?)</summary>"
        r"(.*?)</details>",
        page,
    )
    assert title is not None
    assert text(title.group(1)) == "What this can show: the counts cover what was supplied"
    body = text(title.group(2))
    assert "cannot be shown or counted here: the counts cover what was supplied" in body
