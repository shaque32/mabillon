"""One record (/evidence): the record a claim cites, the messages around it and its reviews."""

from __future__ import annotations

import sqlite3
from urllib.parse import quote as urlquote

from core import pipeline
from core.audit import challenge
from core.audit.context import ContextLine, build_context
from core.contracts import (
    EvidenceItem,
    EvidenceStatus,
)
from core.ingest import forwarded
from core.report.fmt import e, q, typed
from core.report.html import (
    STANCE_LABEL,
    ai_reason,
    labelled_by,
    rationale_html,
    said,
)
from core.report.names import plain_ids
from core.report.selection import direction_words, sender_words, shows_side
from core.review import flags as F
from core.review import withheld as W
from core.review.status import (
    AGAINST,
    claim_state,
)
from ui import records as screen_records
from ui.pages import (
    Page,
    _acknowledge_form,
    _confirm_form,
    _decide_form,
    _exported,
    _flag_label_form,
    _kind_word,
    _neighbours,
    _tier_badge,
    link,
    review_words,
    run_banner,
)

CONTEXT_WINDOW = 10  # messages either side: about 20 messages of context


def evidence_card(
    conn: sqlite3.Connection,
    page: Page,
    item: EvidenceItem,
    last_kind: str | None,
    back: str,
    found: dict[str, str] | None = None,
    claim_id: str | None = None,
    flagged: bool = False,
    run_id: str | None = None,
    confirm: bool = False,
    around: int = 0,
    threads: dict[str, list[str]] | None = None,
    challenged: frozenset[str] = frozenset(),
    around_link: bool = True,
    same_as: str | None = None,
    sources: screen_records.Sources | None = None,
    row: screen_records.Row | None = None,
    times: list[str] | None = None,
) -> str:
    """One evidence item as a card, on the item's own page (the claim page draws its items in
    the evidence viewer: _viewer_item).
    claim_id: the claim page shows the card; it then carries the optional label flag.
    same_as: the card above on the page for the same record (another assumption's item); this
    card then shows the verified quote and points up, rather than drawing the messages again.
    confirm: a contradiction waiting for the expert (rule 1b), shown with the confirm step.
    around: messages shown either side of the record, as a conversation (0: the quote only).
    threads: the page's cache of thread orders, so many cards read each thread once.
    challenged: the items the challenge step stored in the audit on screen, read once a page.
    around_link: the link to the item's own page (that page leaves it out).
    sources, row: the page's cache of files and zones and the record's row, when the page read
    every card's record in one call. times: gathers the times of the messages the card draws
    around the record, for the page's one note on how to read times.
    Once the expert has decided an item, its conversation and its decision form fold."""
    flag = ""
    if claim_id is not None:
        flag = _flag_label_form(page, claim_id, item, back, run_id)
    withheld = W.for_item(conn, item)
    settled = last_kind == "expert" and item.status != EvidenceStatus.OPEN and not confirm
    form = (
        _confirm_form(page, item, back)
        if confirm
        else _decide_form(page, item, last_kind == "expert", back)
    )
    shown, thread, drawn = _conversation(
        conn, item, 0 if same_as else around, threads, folded=settled, times=times
    )
    if same_as:
        shown += (
            f"<p class='ev-same'>The same {_kind_word(item.record_id)} as "
            f"<a href='#{e(same_as)}'>the item above</a>, "
            "judged here for this assumption.</p>"
        )
    # one line for the record: who, when and where it sits in the file. The messages drawn
    # above it already give the sender and the time. A forwarded copy's caution stays in view.
    sources = sources or screen_records.Sources(conn)
    row = row or screen_records.record_rows(conn, [item.record_id], strip=True, sources=sources)[0]
    rec = screen_records.line(
        conn,
        item.record_id,
        sources,
        place=(item.ref.source_id, item.ref.locator),
        shown=drawn,
        quoted=item.quote,
        row=row,
    )
    caution = screen_records.warning(conn, item.record_id, found)
    if caution:
        rec += f"<br><strong class='warn'>{caution}</strong>"
    folds = ""  # a settled item's disclosures open on the card's last line
    if settled:
        folds = (
            thread
            + f"<details class='ev-change'><summary>Change your decision</summary>{form}</details>"
        )
        form = ""
    around_a = (
        f"<a class='ev-around' href='{e(link('/evidence', id=item.id))}'>Messages around it</a>"
        if around_link
        else ""
    )
    return (
        f"<div class='item' id='{e(item.id)}'>"
        f"<div class='ev-tags'>{_tags(item, last_kind, flagged, withheld, challenged)}</div>"
        + shown
        + f"<p class='ev-rec'>{rec}</p>"
        + (
            f"<p>{rationale_html(item, withheld)}</p>"
            + ("" if withheld.acknowledged else _acknowledge_form(page, item, back))
            if withheld
            else ""
        )
        + f"<p class='ev-review'><strong>Review:</strong> {review_words(conn, item)}</p>"
        + form
        + f"<div class='ev-foot'>{folds}"
        "<details class='more'><summary>Exported values and model note</summary>"
        # the card's time is the phone's local time; this keeps the export's own values, as
        # the report prints them
        + _exported(conn, item, found, row)
        + f"<p class='muted'>{e(labelled_by(conn, item.model_run_id))}."
        + ("" if withheld else f" {rationale_html(item, None)}")
        + "</p></details>"
        + f"{flag}{around_a}</div></div>"
    )


def _tags(item: EvidenceItem, last_kind: str | None, flagged: bool, withheld: W.Withheld | None,
          challenged: frozenset[str], decision: bool = False) -> str:  # fmt: skip
    """The item's stance and tier, and the marks that ask for attention. decision (a decided
    row): an item the expert dismissed says so beside its stance, since its tier does not and
    its review may be said once above the rows; an accepted item's tier already says it."""
    stance_cls = "b-against" if item.stance in AGAINST else "b-open"
    dismissed = decision and item.status == EvidenceStatus.DISMISSED
    return (
        f"<span class='badge {stance_cls}'>{e(STANCE_LABEL[item.stance])}</span>"
        f"{_tier_badge(item, last_kind)}"
        + ("<span class='badge b-dismissed'>dismissed by an expert</span>" if dismissed else "")
        + ("<span class='badge b-flag'>flagged by you</span>" if flagged else "")
        + ("<span class='badge b-withheld'>needs expert review</span>" if withheld else "")
        + (
            f"<span class='badge b-challenge'>{e(challenge.FOUND_MARK)}</span>"
            if item.id in challenged
            else ""
        )
    )


def _conversation(
    conn: sqlite3.Connection,
    item: EvidenceItem,
    around: int,
    threads: dict[str, list[str]] | None = None,
    folded: bool = False,
    times: list[str] | None = None,
) -> tuple[str, str, bool]:
    """The verified quote, and with around > 0 the record among its neighbours: (shown, fold,
    drawn), drawn being True when the neighbours are in view (they give the sender and time).
    folded: the expert has decided the item, so the neighbours come back as a disclosure (fold)
    for the card's last line, and only the quote shows. times: gathers the neighbours' times,
    in view or folded, for the page's note on how to read them."""
    quote = f"<blockquote>{q(item.quote)}</blockquote>"
    lines = build_context(conn, item.record_id, around, threads=threads) if around else []
    if len(lines) < 2:  # no neighbours (a contact, a call): the quote says it all
        return quote, "", False
    if times is not None:
        times.extend(ln.local_time for ln in lines)
    thread = f"<div class='thread mini'>{_msgs(lines)}</div>"
    whole = any(ln.is_target and ln.body.strip() == item.quote.strip() for ln in lines)
    # the quote is the whole highlighted message: the bubble already shows it, word for word
    quoted = (
        "" if whole else f"<p class='quoted'><span class='muted'>Quoted:</span> {q(item.quote)}</p>"
    )
    if folded:
        quoted = quoted or quote  # the neighbours fold away; the quote itself stays in view
        return (
            quoted,
            f"<details class='ev-thread'><summary>The messages around it ({_neighbours(lines)})"
            f"</summary>{thread}</details>",
            False,
        )
    return thread + quoted, "", True


def _msgs(lines: list[ContextLine]) -> str:
    """Messages as chat bubbles. As a chat app does, a sender is named again only when the
    account on that side of the conversation changes, and always on the record under review;
    the bubble's side gives the direction, which also sits in the sender's hover title."""
    others = {ln.sender for ln in lines if ln.direction != "outgoing"}
    out: list[str] = []
    last: dict[str, tuple[str, str | None, str, str]] = {}
    for ln in lines:
        # an outgoing message to the one account seen answering here needs no "to"
        to = "" if others == {ln.to} else ln.to
        key = (ln.sender, ln.shown_as, to, ln.direction)
        side = "out" if ln.direction == "outgoing" else "in"  # as _msg draws it
        same = last.get(side) == key and shows_side(ln.direction) and not ln.is_target
        out.append(_msg(ln, to, same=same))
        last[side] = key
    return "".join(out)


def _msg(ln: ContextLine, to: str, same: bool = False) -> str:
    """One message as a chat bubble; the record under review is highlighted. same: the last
    bubble on this side has the same sender, so this one leaves the sender line off. to: the
    recipients, when the conversation shown does not already make them plain."""
    side = " out" if ln.direction == "outgoing" else ""
    tag = "<span class='cited'>This record</span>" if ln.is_target else ""
    who = (
        ""
        if same
        else f"<div class='who2' title='{e(ln.direction)}'>"
        + sender_words(ln.sender, ln.shown_as)
        + (f" to {q(to)}" if to else "")
        + direction_words(ln.direction)
        + "</div>"
    )
    return (
        f"<div class='msg{side}{' target' if ln.is_target else ''}{' cont' if same else ''}'>"
        + who
        + f"<div class='body'>{q(ln.body)}</div>"
        f"<div class='t'>{tag}{screen_records.when(ln.local_time)}</div></div>"
    )


# ---------------------------------------------------------------- one evidence item


def _reason(kind: str, reason: str | None) -> str:
    """Why an item was accepted or dismissed, by who said so."""
    if kind == "ai":
        return ai_reason(reason)
    return said(reason) if kind == "expert" else typed(reason)


def evidence_page(conn: sqlite3.Connection, page: Page, evidence_id: str) -> str | None:
    items = pipeline.load_evidence(conn, [evidence_id])
    if not items:
        return None
    item = items[0]
    claim_id = conn.execute(
        "SELECT a.claim_id, a.text FROM assumptions a WHERE a.id = ?", (item.assumption_id,)
    ).fetchone()
    back = link("/evidence", id=evidence_id)
    history = list(
        conn.execute(
            "SELECT seq, reviewer_kind, reviewer, status, reason, decided_at_utc"
            " FROM evidence_reviews"
            " WHERE evidence_id = ? ORDER BY seq",
            (evidence_id,),
        )
    )
    last_kind = conn.execute(
        "SELECT reviewer_kind FROM evidence_reviews WHERE evidence_id = ? ORDER BY seq DESC"
        " LIMIT 1",
        (evidence_id,),
    ).fetchone()
    out = ["<div class='pg-evidence'><h1>Evidence item</h1>"]
    if claim_id:
        out.append(
            # back to this item on the claim page, not the top of it: `item` opens it in the
            # evidence viewer when it is still open, and the fragment is the item's own id (its
            # card in the viewer, or its row under "Already decided")
            f"<p class='ev-of'>Claim <a href='{e(link('/claim', id=claim_id[0], item=item.id))}"
            f"#{e(urlquote(item.id, safe=''))}'>{e(claim_id[0])}</a>. Assumption: "
            f"{plain_ids(conn, claim_id[1])}</p>"
        )
    flagged = any(f.evidence_id == item.id for f in F.active_flags(conn))
    # Flag only an item in the audit on screen; one an older run dropped is not counted.
    st = claim_state(conn, claim_id[0]) if claim_id else None
    on_screen = (
        st is not None and st.decision is not None and item.id in {x.id for x in st.evidence}
    )
    sources = screen_records.Sources(conn)
    row = screen_records.record_rows(conn, [item.record_id], strip=True, sources=sources)[0]
    out.append(
        evidence_card(
            conn,
            page,
            item,
            last_kind[0] if last_kind else None,
            back,
            claim_id=claim_id[0] if on_screen else None,
            flagged=flagged,
            run_id=st.run_id if on_screen else None,
            challenged=(
                challenge.found_items(conn, pipeline.view_run(conn)) if on_screen else frozenset()
            ),
            around_link=False,
            found=forwarded.affected(conn),
            sources=sources,
            row=row,
        )
    )
    lines = build_context(conn, item.record_id, CONTEXT_WINDOW)
    # how to read the times of the card and of the messages around it (one thread, one phone)
    # and the card's Excel row; left out when the page shows neither
    how = screen_records.note(
        [row], sources, also=[item.ref.source_id], around=(ln.local_time for ln in lines)
    )
    if how:
        out.append(f"<p class='muted cited-note'>{how}</p>")
    out.append("<h2>Context</h2>")
    if lines:
        out.append("<div class='thread'>")
        out.append(_msgs(lines))
        out.append("</div>")
    else:
        out.append("<p class='muted'>No surrounding messages for this kind of record.</p>")
    out.append("<h2>Review history</h2>")
    if history:
        out.append(
            "<table><thead><tr><th>#</th><th>Reviewer</th><th>Status</th><th>Reason</th>"
            "<th>When (UTC)</th></tr></thead>"
            + "".join(
                f"<tr><td>{s}</td><td>{typed(who)}</td><td>{e(status)}</td>"
                f"<td>{_reason(kind, reason)}</td>"
                f"<td class='when'>{e(at)}</td></tr>"
                for s, kind, who, status, reason, at in history
            )
            + "</table>"
        )
    else:
        out.append("<p class='muted'>Not reviewed yet.</p>")
    out.append("</div>")
    return page.wrap("Evidence", "".join(out), run_banner(conn, page, back))
