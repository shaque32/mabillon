"""The demo text trim (2026-12-09) on the Audit log, Activity and Identities pages: a long
explanation shows as one short line with the full wording in a native "Read more" fold on the
same page. Nothing is cut: each test holds the full text to a fold, and the limits that must stay
in view to the visible page."""

from __future__ import annotations

from core.review import activity
from tests.test_read_more import app, get, visible  # noqa: F401


def test_the_log_says_its_state_in_view_and_folds_how_the_check_works(app):  # noqa: F811
    for query in ({}, {"all": "1"}):
        page = get(app, "/log", **query)
        shown = visible(page)
        # what the page is and whether the log holds are never folded
        assert "Who did what in this case, when, and the reason given." in shown
        assert "The log is intact" in shown
        assert "no changed, missing or moved entry found among its" in shown
        # how the entries are chained, that a page opened is an entry too, and the check's limits
        # are one fold away, whole
        fold = page.split("<details class='lg-more'>", 1)[1].split("</details>", 1)[0]
        assert "<summary>What this check covers, and what it cannot show</summary>" in fold
        for words in (
            "and from the hash of the entry before it",
            "Change, remove or move an entry, and the hashes after it no longer fit.",
            "Opening a page adds an entry, so this one changes as you look around.",
            "the case closes and cannot be reviewed or reported",
            "<b>What it cannot show:</b>",
            "a change by someone who rewrote both the case and that file",
            "It also says nothing about whether a step was right.",
        ):
            assert words in fold and words not in shown, words


def test_activity_is_one_line_and_the_warning_sits_at_the_switch(app, monkeypatch):  # noqa: F811
    monkeypatch.setattr(app, "expert", "Pat Examiner")  # the choice is made under a name
    page = get(app, "/activity")
    assert "<details class='readmore'>" not in page  # one line, no fold beside it
    shown = visible(page)
    assert shown.count("<h1>") == 1 and shown.count("<p class='pl-say'>") == 1
    assert "<p class='pl-say'>You have not opened a claim yet.</p>" in shown
    switch = shown.split('action="/activity/report"', 1)[1].split("</form>", 1)[0]
    warning = "Once included, anyone who reads the report sees it."
    assert f"This activity is not in the report. {warning}</span>" in switch
    # the switch when on (read only: the demo database is not written)
    monkeypatch.setattr(activity, "in_report", lambda conn: True)
    on = visible(get(app, "/activity"))
    assert "This activity is in the report. Anyone who reads the report sees it.</span>" in on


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
