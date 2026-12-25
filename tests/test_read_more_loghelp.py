"""The demo text trim (2026-12-09) on the Audit log, Activity and Identities pages: a long
explanation shows as one short line with the full wording in a native "Read more" fold on the
same page. Nothing is cut: each test holds the full text to a fold, and the limits that must stay
in view to the visible page."""

from __future__ import annotations

from core.review import activity
from tests.test_read_more import app, folds, get, visible  # noqa: F401
from ui import log_page

LOG_INTRO = (
    "Every step taken in this case, by Mabillon and by you, in order. Each entry is chained to "
    "the one before, so a changed or missing entry shows. Page views are entries too, so the "
    "count grows as you look around."
)
FLAGS_INTRO = (
    "A flag is your note that a label or verdict looks wrong. Flags never change a verdict. The "
    "summary below is a download of counts only, for you to share with the Mabillon team if you "
    "choose."
)


def test_the_folded_wording_is_the_earlier_text_word_for_word():
    assert log_page.LOG_EXPLAINED == LOG_INTRO
    assert log_page.FLAGS_EXPLAINED == FLAGS_INTRO


def test_the_log_shows_first_sentences_and_folds_both_explanations(app):  # noqa: F811
    for query in ({}, {"all": "1"}):
        page = get(app, "/log", **query)
        held = folds(page)
        assert LOG_INTRO in held[0] and FLAGS_INTRO in held[1]
        shown = visible(page)
        assert "Every step taken in this case, by Mabillon and by you, in order." in shown
        assert "so a changed or missing entry shows" not in shown
        # what a flag is, and that it never changes a verdict, stay in view
        assert "A flag is your note that a label or verdict looks wrong." in shown
        assert "Flags never change a verdict." in shown
        assert "for you to share with the Mabillon team" not in shown
        # the download's privacy note and the chain state are not folded
        assert "Counts, labels and versions only: no case text, names or ids." in shown
        assert "Hash chain verified" in shown


def test_activity_is_one_line_and_the_warning_sits_at_the_switch(app, monkeypatch):  # noqa: F811
    page = get(app, "/activity")
    assert "<details class='readmore'>" not in page  # one line, no second fold beside the first
    shown = visible(page)
    assert "Which claims and evidence you opened, and for how long." in shown
    switch = shown.split('action="/activity/report"', 1)[1].split("</form>", 1)[0]
    warning = "Once included, anyone who reads the report sees it."
    assert f"In the report: left out.</strong> {warning}" in switch
    # the switch when on (read only: the demo database is not written)
    monkeypatch.setattr(activity, "in_report", lambda conn: True)
    on = visible(get(app, "/activity"))
    assert "In the report: included.</strong> Anyone who reads the report sees it." in on


def test_identities_keeps_its_one_fold_and_the_limits_in_view(app, monkeypatch):  # noqa: F811
    monkeypatch.setattr(app, "expert", "Test Examiner")
    page = get(app, "/identities")
    assert "<details class='readmore'>" not in page  # how accounts are found is already the fold
    shown = visible(page)
    assert "A phone's own accounts count as its user's, by stipulation. Any other account" in shown
    assert "counts as a person's only after you confirm it." in shown
    # what was searched for a name, and that finding nothing does not mean there is nothing
    assert "What was searched for these names:" in shown and "curated reports:" in shown
    assert "Not found does not mean there is no such account." in shown
    # what a confirmed account counts for, and that the report lists it, stands at the answer
    pair = {"account": "acct:item1:Telegram:5551234", "person": "person:dev:item2:owner"}
    shown = visible(get(app, "/identities", **pair))
    assert "Every report lists it as a limitation: your decision, not a finding." in shown
    assert "Nothing ties them until you confirm it." in shown
