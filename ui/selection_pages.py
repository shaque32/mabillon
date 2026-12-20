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

import html as html_mod
import re
import sqlite3
from urllib.parse import quote as urlquote

from core.report.paired import paired_html
from core.report.selection import (
    INTRO,
    Links,
    anchor,
    exhibit_name,
    mark_html,
    paragraph_name,
    selection_html,
    totals,
)
from core.restore.view import context_view
from core.review.status import ClaimState, claim_states
from core.selection.audit import Mark, SelectionAudit, Unit, selection_audit
from core.selection.paired import paired_check
from core.timeline.settings import Settings
from ui.icons import icon
from ui.pages import Page, _folded, e, link, q, read_more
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


# The table of paragraphs with no quote placed: the report prints it without an anchor, so the
# screen gives it one for the list at the top to jump to.
UNPLACED_HEAD = "<h4>Paragraphs with no quote placed on a message</h4>"
JUMP_ID = "sel-jump"

_LEFT_WORD = {"document": "not quoted", "exhibit": "not in the exhibit", "tags": "not tagged"}


def _jump_row(unit: Unit, audit: SelectionAudit, claims: list[str]) -> str:
    """One line of the list at the top: the paragraph or exhibit, the words it quotes (cited),
    its claims, and how many messages of its exchanges it left out (not said for an exhibit
    whose quotes were only looked up: nothing was compared), linking to its card."""
    if unit.kind == "document":
        # with its document's title when the case has more than one, as the cards say it
        name = f"<strong>{paragraph_name(unit)}</strong>"
        words = ", ".join(f'"{q(lk.text)}"' for lk in unit.lookups if lk.places)
        if words:
            name += f" <span class='w'>{words}</span>"
    elif unit.kind == "exhibit":
        name = f"<strong>{q(unit.label)}</strong>"
    else:
        name = "<strong>Examiner tags</strong>"
    t = totals([unit], audit.same)
    meta = [", ".join(e(c) for c in claims)] if claims else []
    if t.exchanges:  # as the card's own count: none where no exchange was compared
        meta.append(f"{t.left_out:,} {_LEFT_WORD[unit.kind]}")
    tail = f"<span class='muted'>{' · '.join(meta)}</span>" if meta else ""
    return f"<li><a href='#{e(anchor(unit.id))}'>{name}</a>{tail}</li>"


def has_card(u: Unit) -> bool:
    """Whether the Selection page draws a card for this unit, by the report's own rule
    (core/report/selection.py selection_html): one with a placed passage, and an exhibit also
    when its quotes were only looked up."""
    return bool(u.passages) or (u.kind == "exhibit" and bool(u.lookups))


def _jump(audit: SelectionAudit, states: list[ClaimState], unplaced: bool, paired: bool) -> str:
    """The list at the top of a long page: every paragraph, exhibit and tag set shown below,
    each one click away. Only links: the cards themselves say everything."""
    by_para: dict[str, list[str]] = {}
    for st in states:  # the claim's name as the cards say it ("¶6.2"), never its raw id
        by_para.setdefault(st.claim.paragraph_id, []).append(st.name)

    def rows_of(kind: str) -> list[str]:
        return [
            _jump_row(u, audit, [c for pid in (u.ids or (u.id,)) for c in by_para.get(pid, [])])
            for u in audit.of(kind)
            if has_card(u)
        ]

    # in the page's own order: paragraphs, the table of paragraphs with no quote placed,
    # exhibits, examiner tags (core/report/selection.py selection_html)
    rows = rows_of("document")
    if unplaced:
        rows.append("<li><a href='#sel-unplaced'>Paragraphs with no quote placed</a></li>")
    rows += rows_of("exhibit") + rows_of("tags")
    if not rows:
        return ""
    if paired:
        rows.append("<li><a href='#paired-audit'>Curated report against a larger source</a></li>")
    return (
        f"<nav class='sel-jump' id='{JUMP_ID}' aria-label='On this page'>"
        "<h3>On this page</h3><ul>" + "".join(rows) + "</ul></nav>"
    )


# What the message bubbles mean, in one line above the first card, drawn with the bubbles' own
# classes so the key looks exactly like what it explains. Each state also says its own words
# on the message itself ("Quoted in ¶6", "In this exhibit", "Tagged"; "Not quoted", "Not
# tagged"), so the key names all three kinds of card and only saves reading them.
LEGEND = (
    "<p class='sel-legend'><span class='muted'>Key:</span>"
    "<span><span class='bub pick'>Picked</span> quoted by the paragraph, in the exhibit or "
    "tagged</span>"
    "<span><span class='bub left'>Not picked</span> same exchange, left out</span>"
    "<span><span class='bub dim'><span class='body'>Grey text</span></span> outside the "
    "exchange</span>"
    "<span><span class='bub out'>On the right</span> sent from this phone</span></p>"
)


# Each card's last line: open the message in its whole conversation. The screen sets a way
# back to the list beside it, so a card read at the bottom of the page is not a dead end.
CARD_OPEN = "<section class='sel-unit' id='"
OPEN_LINK = re.compile(r"<p><a href='([^']*)'>Open in the conversation</a></p>")


def _arranged(html: str, jump: str) -> str:
    """The selection audit with the list of paragraphs and the key to the messages above the
    first card, each card ending with a way back to it, and the table of paragraphs with no
    quote placed given an anchor."""
    html = html.replace(UNPLACED_HEAD, UNPLACED_HEAD.replace("<h4>", "<h4 id='sel-unplaced'>"), 1)
    head, sep, rest = html.partition("<h3 class='eyebrow'>")
    if not sep:
        # only examiner tags: their card has a plain heading, so the first card is the place
        head, first, rest = html.partition(CARD_OPEN)
        rest = first + rest
    if not rest or not jump:
        return html
    cards = rest.split(CARD_OPEN)
    for i in range(1, len(cards)):
        # the conversation page's way back returns to this card, not the top of the page
        here = urlquote(html_mod.unescape(cards[i].split("'", 1)[0]), safe="")
        cards[i] = OPEN_LINK.sub(
            lambda m, here=here: (
                f"<p class='sel-go'><a href='{m[1]}&amp;from={here}'>Open in the conversation</a>"
                f"<a class='sel-up' href='#{JUMP_ID}'>Back to the list</a></p>"
            ),
            cards[i],
        )
    rest = CARD_OPEN.join(cards)
    return head + jump + LEGEND + sep + rest


def selection_page(conn: sqlite3.Connection, page: Page, timeline: Settings) -> str:
    """timeline: the case's timeline settings, for the quiet stretches the Gaps tab lists."""
    audit = selection_audit(conn, timeline=timeline)
    states = claim_states(conn)
    sel = selection_html(audit, _links(), states)
    paired = paired_html(
        paired_check(conn, states, audit),
        claim_link=lambda cid: link("/claim", id=cid),
        context=lambda rid: link("/selection/context", id=rid),
    )
    jump = _jump(audit, states, UNPLACED_HEAD in sel, "id='paired-audit'" in paired)
    body = (
        "<div class='pg-selection'><h1>Selection audit</h1>"
        "<p class='lede'>What the government quoted from the phones, each quote in its "
        "conversation, and the messages around it that it left out.</p>"
        + _calmer(_arranged(sel, jump))
        + _paired_calmer(paired)
        + "<p class='letter-link'><a href='/request-letter'>Draft request for the full "
        "extraction</a></p></div>"
    )
    return page.wrap("Selection audit", body)


def _back(marks: list[Mark], came_from: str) -> str:
    """The way back from a message's conversation: to the card the examiner opened it from
    (came_from, that card's anchor, when it is one of the cards that mark this message), else
    to the first card that placed a quote on it (a paragraph's before an exhibit's or the
    tags'), else to a card that only may quote it, else to the top of the selection audit."""
    marks = [m for m in marks if has_card(m.unit)]  # a unit with no card has no anchor
    units = [m.unit for m in marks]
    placed = [m.unit for m in marks if m.placed]
    unit = next((u for u in units if anchor(u.id) == came_from), None)
    unit = unit or next((u for u in placed if u.kind == "document"), None)
    unit = unit or next(iter(placed), None)
    unit = unit or next((u for u in units if u.kind == "document"), None)
    unit = unit or next(iter(units), None)
    if unit is None:
        return f"<a href='/selection'>{icon('back')}Back to the selection audit</a>"
    name = {
        "document": paragraph_name(unit),
        "exhibit": exhibit_name(unit.label, True),
        "tags": "Examiner tags",
    }[unit.kind]
    return (
        f"<a href='/selection#{e(anchor(unit.id))}'>{icon('back')}Back to {name} in the "
        "selection audit</a>"
    )


def context_page(
    conn: sqlite3.Connection, page: Page, record_id: str, came_from: str = ""
) -> str | None:
    """One message in its conversation: 20 messages either side, and related threads.
    came_from: the anchor of the Selection card it was opened from, for the way back."""
    try:
        view = context_view(conn, record_id)
    except LookupError:
        return None
    marks = selection_audit(conn).marks().get(record_id, [])
    back = _back(marks, came_from)
    picked = (
        "<p class='picked'>This message: " + " ".join(mark_html(m) for m in marks) + "</p>"
        if marks
        else "<p class='muted'>Nothing in the selection picks this message.</p>"
    )
    body = (
        f"<div class='pg-context'><p class='back'>{back}</p><h1>Message in its conversation</h1>"
        + picked
        + conversation(conn, view)
        + f"<p class='back end'>{back}</p></div>"
    )
    return page.wrap("Message in its conversation", body, wide=True)
