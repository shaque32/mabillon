"""What Quoted messages (/selection) says of its own limits. What the count takes in and cannot
show stands in view, in short lines; how the quotes were found, what was searched and what the
files hold is one fold away, on the same page. The report prints the same check at length
(core/report/selection.py), and its fragments are not changed."""

from __future__ import annotations

import html
import re

from core.db import connect
from core.report.selection import totals
from core.selection.audit import selection_audit
from tests.test_read_more import app, get, visible  # noqa: F401


def text(fragment: str) -> str:
    """An HTML fragment's words, tags dropped and entities read."""
    return " ".join(html.unescape(re.sub(r"<[^>]+>", "", fragment)).split())


def record(page: str) -> str:
    """The words of a page's last fold."""
    return text(page.split("<summary>For the record</summary>", 1)[1])


def test_selection_keeps_what_its_count_means_and_cannot_show_in_view(app):  # noqa: F811
    shown = text(visible(get(app, "/selection")))
    assert (
        "Around a quote means in the same conversation, with no pause longer than an hour. The "
        "document may still describe a message it does not quote, and the two phone files may not "
        "hold every message."
    ) in shown
    # how it was done waits in the fold
    assert "found by code" not in shown and "Searched:" not in shown


def test_selection_says_how_the_quotes_were_found_in_its_last_fold(app):  # noqa: F811
    said = record(get(app, "/selection"))
    for sentence in (
        "7 match one message each, found by code, no AI (derived).",
        "A quote is tied to a message only when code can tell which one it is: one message, or "
        "the same one in two files, sent at most 2 minutes apart.",
        "A message counts as not quoted when no quote of the document is found in it, so check "
        "the quotes that need a look before relying on a count.",
        "Nothing here changes a verdict.",
    ):
        assert sentence in said


def test_selection_says_what_was_searched_and_what_the_files_can_show(app):  # noqa: F811
    said = record(get(app, "/selection"))
    assert (
        "Searched: the text of 1,954 messages in item1.xlsx and item2.xlsx. Not searched: "
        "translations, attachments, call logs, contacts and images."
    ) in said
    assert (
        "Both files are curated reports: whoever made them chose which records went in. Their "
        "export format is untested: check results against the source tool."
    ) in said
    # with no larger file in the case, that nothing could be compared, and how far that check
    # was tried
    assert (
        "The case holds no larger file, a UFDR or a full extraction, to compare a curated report "
        "with, so what it left out cannot be listed. That comparison is not yet checked on real "
        "Cellebrite or AXIOM exports: synthetic data only."
    ) in said


def test_selection_gives_the_reports_own_numbers(app):  # noqa: F811
    conn = connect(app.case.db)
    audit = selection_audit(conn)
    report = totals(audit.of("document"), audit.same)
    conn.close()
    page = get(app, "/selection")
    # the finding is the report's count: a message seen on two phones once
    assert f"{report.left_out} messages sent around the government's quotes are not quoted" in page
    said = record(page)
    assert f"{report.between} of the {report.left_out} messages sit between two quoted ones" in said
    # no message of the demo is left out around two paragraphs, so the rows add up to it
    rows = [int(n) for n in re.findall(r"<td class='r'>(\d+)</td>", page)]
    assert sum(rows) == report.left_out == 9
