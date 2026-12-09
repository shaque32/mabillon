"""Selection audit pages of the review screen: every message the government's document quotes,
an exhibit quotes or the examiner tagged, in its own exchange with the messages around it that
were not picked; and one message opened in its conversation.

Pure functions of the case database, like ui/pages.py, and rendered with the same HTML fragments
as the report (core/report/selection.py), so the screen and the report never disagree. Nothing
here writes to the case: the selection audit is derived each time it is shown.

On the screen the long opening explanations, and the paired check's, fold under a disclosure
(every word stays on the page), and each page's body sits in its own wrapper (pg-selection,
pg-context) so its look lives in ui/css/selection.py.
"""

from __future__ import annotations

import sqlite3

from core.report.paired import paired_html
from core.report.selection import INTRO, Links, mark_html, selection_html
from core.restore.view import context_view
from core.review.status import claim_states
from core.selection.audit import selection_audit
from core.selection.paired import paired_check
from core.timeline.settings import Settings
from ui.pages import Page, _folded, e, link, read_more
from ui.restore_pages import conversation

COVERAGE_HEAD = "<div class='banner'><strong>What this can show.</strong>"
# The coverage notice's fold title also carries its limit, a clause of the notice word for word
# (a test holds it to the notice), so the folded notice still says the counts cover only what
# was supplied.
COVERAGE_TITLE = "<strong>What this can show: the counts cover what was supplied.</strong>"

# What shows of the opening paragraph before "Read more": two of its own sentences, word for
# word (a test holds them to core.report.selection.INTRO), so the line says no more and no less
# than the paragraph about models and verdicts.
INTRO_SHORT = (
    "Code places every quote and counts every message; no model is involved.",
    "Nothing here changes a claim's verdict.",
)

# The paired check's opening paragraph as core/report/paired.py prints it, and the sentence of
# it that shows before "Read more": its limit, that real exports are untested. If the report's
# paragraph ever changes, it is shown as it is (a test holds the two to the report).
PAIRED_INTRO = (
    "<p>Each record of an examiner-curated report is looked for in a larger source of the "
    "same phone: found once, found more than once, or not found. Records found more than "
    "once, and records near a report record not found, may be in the report and are never "
    "counted as left out. Code does all of it; no model ranks anything. It never changes a "
    "verdict. Not yet checked on real Cellebrite or AXIOM exports: synthetic data only.</p>"
)
PAIRED_SHORT = "Not yet checked on real Cellebrite or AXIOM exports: synthetic data only."


def _links() -> Links:
    return Links(
        context=lambda rid: link("/selection/context", id=rid),
        claim=lambda cid: link("/claim", id=cid),
        gaps="/gaps",
        plain=True,
    )


def _calmer(html: str) -> str:
    """The selection audit's opening as the screen shows it: two sentences of the first
    paragraph show, and one "Read more" holds that paragraph whole and the paragraph that
    defines exchanges and counts; the coverage notice folds to its bold first sentence and its
    limit. Every word stays on the page. If the report's opening ever changes shape, the text
    is shown as it is."""
    if not html.startswith(INTRO):
        return html
    lead, sep, terms = INTRO.partition("</p>")
    rest = html[len(INTRO) :]
    if all(s in lead for s in INTRO_SHORT):
        # one fold, not two in a row: the opening paragraph, then how exchanges and counts are
        # defined
        out = read_more(e(" ".join(INTRO_SHORT)), lead + sep + terms, "about the selection audit")
    else:
        out = (
            lead
            + sep
            + "<details class='terms'><summary>How exchanges and counts are defined</summary>"
            + terms
            + "</details>"
        )
    if rest.startswith(COVERAGE_HEAD):
        end = rest.index("</div>") + len("</div>")
        banner = rest[:end]
        if "the counts cover what was supplied" in banner:
            banner = banner.replace("<strong>What this can show.</strong>", COVERAGE_TITLE, 1)
        out += _folded(banner)
        rest = rest[end:]
    return out + rest


def _paired_calmer(html: str) -> str:
    """The paired check as the screen shows it: its opening paragraph folds whole under "Read
    more", under its untested-on-real-exports sentence, which stays in view."""
    if PAIRED_INTRO not in html:
        return html
    return html.replace(
        PAIRED_INTRO, read_more(e(PAIRED_SHORT), PAIRED_INTRO, "about the paired check"), 1
    )


def selection_page(conn: sqlite3.Connection, page: Page, timeline: Settings) -> str:
    """timeline: the case's timeline settings, for the quiet stretches the Gaps tab lists."""
    audit = selection_audit(conn, timeline=timeline)
    states = claim_states(conn)
    body = (
        "<div class='pg-selection'><h1>Selection audit</h1>"
        "<p class='lede'>What the government quoted from the phones, each quote in its "
        "conversation, and the messages around it that it left out.</p>"
        + _calmer(selection_html(audit, _links(), states))
        + _paired_calmer(
            paired_html(
                paired_check(conn, states, audit),
                claim_link=lambda cid: link("/claim", id=cid),
                context=lambda rid: link("/selection/context", id=rid),
            )
        )
        + "<p class='letter-link'><a href='/request-letter'>Draft request for the full "
        "extraction</a></p></div>"
    )
    return page.wrap("Selection audit", body)


def context_page(conn: sqlite3.Connection, page: Page, record_id: str) -> str | None:
    """One message in its conversation: 20 messages either side, and related threads."""
    try:
        view = context_view(conn, record_id)
    except LookupError:
        return None
    marks = selection_audit(conn).marks().get(record_id, [])
    picked = (
        "<p class='picked'>This message: " + " ".join(mark_html(m) for m in marks) + "</p>"
        if marks
        else "<p class='muted'>Nothing in the selection picks this message.</p>"
    )
    body = (
        "<div class='pg-context'><p class='back'><a href='/selection'>Back to the selection "
        "audit</a></p><h1>Message in its conversation</h1>"
        + picked
        + conversation(conn, view)
        + "</div>"
    )
    return page.wrap("Message in its conversation", body, wide=True)
