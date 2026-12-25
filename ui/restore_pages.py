"""Context Restore pages of the review screen: paste an exhibit, see each quoted message found in
the extraction and opened in its own conversation, and the draft request for the full extraction.

Pure functions of the case database, like ui/pages.py, and rendered with the same HTML fragments
as the report (core/report/restore.py), so the screen and the report never disagree. Adding and
removing an exhibit go through core/restore/store.py, which writes the audit log.

Each page's body sits in its own wrapper (pg-exhibits, pg-exhibit, pg-match, pg-letter) so its
look lives in ui/css/exhibits.py, scoped to that page, without restyling the report's fragments
anywhere else.
"""

from __future__ import annotations

import html
import sqlite3

from core.report.fmt import typed, value
from core.report.letter import has_evidence, needs_request, request_letter
from core.report.restore import NO_RELATED, context_table, exhibit_section, match_notes
from core.restore.store import (
    MAX_EXHIBIT_CHARS,
    load_excerpt,
    load_exhibit,
    load_exhibits,
    load_match,
    stale_reason,
    tally,
)
from core.restore.view import ContextView, Line, ThreadInfo, match_view
from ui import records as screen_records
from ui.icons import icon
from ui.pages import Page, _select, e, link, q


def _table(
    conn: sqlite3.Connection,
    lines: tuple[Line, ...],
    app: str,
    sources: screen_records.Sources,
    exported: str = "",
) -> tuple[str, str]:
    """Messages as the screen's table (date, the phone's local time, sender, message, row in
    the file), with the report's own table (core/report/restore.py context_table: UTC, the
    time as printed, direction, tier and source id for every row) folded under it. Returns
    (what to say once above the rows: their tier, how to read the time and what an Excel row
    number is, the table). sources: the page's cache of files and zones.
    exported: HTML that leads the fold, for a value the rows themselves do not carry."""
    rows = screen_records.message_rows(conn, lines, app)
    same = screen_records.shared(rows, sources)
    n = len(lines)
    how = screen_records.note(rows, sources)
    note = (
        (f"Tier: {e(same.tier.value)}, for every message" if same.tier else "Tier in each row")
        + (f"; all in {same.words}" if same.sheet else "")
        + "."
        + (f" {how}" if how else "")
    )
    excel = (
        f"<p class='muted'>{e(screen_records.EXCEL_ROW_NOTE)}</p>"
        if sources.excel(ln.source_id for ln in lines)
        else ""
    )
    return (
        f"<p class='muted conv-note'>{note}</p>",
        screen_records.table(rows, sources)
        + "<details class='exported'><summary>Exported values for "
        + ("this message" if n == 1 else f"these {n:,} messages")
        + " (UTC, as printed, direction, tier, source)"
        f"</summary>{exported}{excel}{context_table(lines)}</details>",
    )


def _span(conn: sqlite3.Connection, t: ThreadInfo, sources: screen_records.Sources) -> str:
    """A thread's first and last day, in words, on the phone's calendar as the rows' date cells
    give it (by the UTC date, and saying so, when the phone's zone is unknown)."""
    row = conn.execute("SELECT device_id FROM threads WHERE id = ?", (t.id,)).fetchone()
    device = row[0] if row else None
    first = screen_records.local_day(sources, t.first_utc, device)
    last = screen_records.local_day(sources, t.last_utc, device)
    if not first or not last:
        return ""
    utc = " (UTC)" if first.endswith(" (UTC)") else ""
    first, last = first.removesuffix(" (UTC)"), last.removesuffix(" (UTC)")
    return f", {first}{utc}" if first == last else f", {first} to {last}{utc}"


def conversation(conn: sqlite3.Connection, view: ContextView) -> str:
    """A message in its conversation, for the screen: what core/report/restore.py view_block
    prints in the report, with each row in reading words and the exported values of every row
    one fold away. The related threads fold under one disclosure so the conversation itself
    leads. Every row stays on the page."""
    t = view.thread
    # the thread's first and last message in UTC, as the report's header gives them: the header
    # here gives the two days on the phone's calendar, and the rows shown may not reach either
    span = (
        f"<p class='muted'>The thread's first and last message: {e(t.first_utc)} to "
        f"{e(t.last_utc)} UTC.</p>"
        if t.first_utc
        else ""
    )
    sources = screen_records.Sources(conn)
    note, table = _table(conn, view.lines, t.app, sources, span)
    out = [
        f"<p class='conv-head'>{q(t.app)} thread {screen_records.titled(t.title)} on {q(t.device)} "
        f"in {q(t.file_name)}. {t.messages:,} message{'' if t.messages == 1 else 's'}"
        + _span(conn, t, sources)
        + f". Showing {len(view.lines)}"
        + (
            f"; {view.before:,} earlier and {view.after:,} later not shown"
            if view.before or view.after
            else ""
        )
        + f".</p>{note}{table}"
    ]
    if not view.related:
        out.append(NO_RELATED)
        return "".join(out)
    out.append(
        f"<details class='related'><summary>Related threads between the same participants "
        f"({len(view.related):,})</summary><p class='muted'>Matched by identifier as the "
        "sources show it (phone numbers by their digits), plus identity links an expert "
        "confirmed. Messages from the same period as the conversation above.</p>"
    )
    for r in view.related:
        rt = r.thread
        out.append(
            f"<p><strong>{q(rt.app)} thread {screen_records.titled(rt.title)}</strong> on "
            f"{q(rt.device)} in {q(rt.file_name)} ({rt.messages:,} "
            f"message{'' if rt.messages == 1 else 's'}). Shares "
            + ", ".join(q(s.split(":", 1)[1]) for s in r.shared)
            + ".</p>"
        )
        if r.nearest:
            out.append(
                "<p class='muted'>No message in this thread falls in the same period. "
                + ("The nearest before and after:" if r.lines else "")
                + "</p>"
            )
        if r.lines:
            out.append("".join(_table(conn, r.lines, rt.app, sources)))
        if r.more:
            out.append(
                f"<p class='muted'>{r.more:,} more message{'' if r.more == 1 else 's'} in the "
                "period.</p>"
            )
    out.append("</details>")
    return "".join(out)


def _found_cell(conn: sqlite3.Connection, ex_id: str, stale: str | None) -> str:
    if stale:
        return "Search again"
    t = tally(conn, ex_id)
    return f"{t.found} of {t.quoted}" if t.searched else "Not searched yet"


def _option_text(text: str, label: str, limit: int = 80) -> str:
    """A paragraph's opening words for a select option: without its own leading number, which
    the option already shows, and cut at a word with an ellipsis."""
    text = " ".join(text.split())
    for lead in (f"{label}.", f"{label})", f"¶{label}"):
        if text.startswith(lead):
            text = text[len(lead) :].lstrip()
            break
    if len(text) <= limit:
        return text
    cut = text[:limit].rsplit(" ", 1)[0]
    return cut.rstrip(" ,;:") + "…"


def exhibits_page(conn: sqlite3.Connection, page: Page) -> str:
    exhibits = load_exhibits(conn)
    out = [
        "<div class='pg-exhibits'><h1>Exhibits</h1>"
        "<p class='lede'>Paste the messages a government exhibit quotes. Mabillon finds each "
        "one in the phone records and shows it in its conversation.</p>"
    ]
    if needs_request(conn):
        out.append(
            "<p class='warn'>Only curated reports (or sources of unknown coverage) are imported, "
            "so an exhibit's message may be missing from them. "
            "<a href='/request-letter'>Draft request for the full extraction</a></p>"
        )
    if exhibits:
        due = [(ex, stale_reason(conn, ex.id)) for ex in exhibits]
        rows = [(ex, _found_cell(conn, ex.id, stale), stale) for ex, stale in due]
        # the Status column shows only when an exhibit needs searching again; when every one
        # is current it would say "Current" on every row
        stale_any = any(stale is not None for _, _, stale in rows)
        out.append(
            "<table class='exhibits'><thead><tr><th>Exhibit</th><th>Quoted messages found</th>"
            "<th>Added</th>" + ("<th>Status</th>" if stale_any else "") + "</tr></thead>"
        )
        for ex, found, stale in rows:
            out.append(
                f"<tr><td><a href='{e(link('/exhibit', id=ex.id))}'>{q(ex.label)}</a></td>"
                f"<td class='n'>{found}</td>"
                f"<td class='meta'>{typed(screen_records.by(ex.added_by))}, "
                f"{e(ex.added_at_utc.strftime('%Y-%m-%d %H:%M UTC'))}</td>"
                + (f"<td class='meta'>{e(stale or 'Current')}</td>" if stale_any else "")
                + "</tr>"
            )
        out.append("</table>")
        if stale_any:
            out.append(
                page.form(
                    "/exhibit/rematch",
                    "Some exhibits were searched before the latest import or matcher change. "
                    "<button type='submit'>Search all exhibits again</button>",
                    back="/exhibits",
                )
            )
    else:
        out.append("<p class='muted'>No exhibits yet.</p>")

    paragraphs = list(
        conn.execute(
            "SELECT p.id, p.page, coalesce(p.label, p.para_no), p.text"
            " FROM govdoc_paragraphs p ORDER BY p.govdoc_id, p.para_no"
        )
    )
    options = "<option value=''>(none)</option>" + "".join(
        f"<option value='{e(pid)}'>Page {pg}, paragraph {value(lbl)}: "
        f"{value(_option_text(txt, str(lbl)))}</option>"
        for pid, pg, lbl, txt in paragraphs
    )
    out.append(
        "<h2 id='add'>Add an exhibit</h2>"
        + page.form(
            "/exhibit/add",
            "<div class='fields'><p><label>Exhibit name <input type='text' name='label' "
            "required maxlength='120' class='wide' placeholder='Government Exhibit 4'></label>"
            f"</p><p><label>Cited in (optional) {_select('paragraph', options)}"
            "</label></p></div><p><label>Quoted messages, as the exhibit prints them"
            f"<textarea name='text' rows='8' required maxlength='{MAX_EXHIBIT_CHARS}'>"
            "</textarea></label></p><fieldset class='msgsplit'><legend>One message per</legend>"
            "<label><input type='radio' name='split' value='line' checked> line</label>"
            "<label><input type='radio' name='split' value='block'> paragraph</label></fieldset>"
            "<button type='submit' class='primary'>Add and search</button>",
            "box sheet",
            back="/exhibits",
        )
        + "</div>"
    )
    return page.wrap("Exhibits", "".join(out))


def exhibit_page(conn: sqlite3.Connection, page: Page, ex_id: str) -> str | None:
    ex = load_exhibit(conn, ex_id)
    if ex is None:
        return None
    back = link("/exhibit", id=ex.id)
    body = [
        f"<div class='pg-exhibit'><p class='back'><a href='/exhibits'>{icon('back')}All exhibits"
        "</a></p>",
        f"<h1>{q(ex.label)}</h1>",
        exhibit_section(conn, ex, match_link=lambda m: link("/exhibit/match", id=m.id)),
        "<details class='pasted'><summary>Exhibit text as pasted</summary>"
        f"<pre class='exhibit-text'>{q(ex.text)}</pre></details>",
        "<div class='actions'>",
        page.form(
            "/exhibit/rematch",
            f"<input type='hidden' name='id' value='{e(ex.id)}'>"
            "<button type='submit'>Search again</button> <span>against the messages imported "
            "now.</span>",
            cls="act",
            back=back,
        ),
        page.form(
            "/exhibit/remove",
            f"<input type='hidden' name='id' value='{e(ex.id)}'>"
            "<button type='submit'>Remove this exhibit</button> <span>The removal is recorded "
            "in the audit log with your name.</span>",
            cls="act remove",
            back="/exhibits",
        ),
        "</div></div>",
    ]
    return page.wrap(ex.label, "".join(body))


def match_page(conn: sqlite3.Connection, page: Page, match_id: str) -> str | None:
    m = load_match(conn, match_id)
    if m is None:
        return None
    excerpt = load_excerpt(conn, m.excerpt_id)
    if excerpt is None:
        return None
    ex = load_exhibit(conn, excerpt.exhibit_id)
    body_row = conn.execute("SELECT body FROM messages WHERE id = ?", (m.record_id,)).fetchone()
    if ex is None or body_row is None:
        return None
    unsure = excerpt.id in tally(conn, ex.id).unsure
    out = [
        f"<div class='pg-match'><p class='back'><a href='{e(link('/exhibit', id=ex.id))}'>"
        f"{icon('back')}Back to {e(ex.label)}</a></p>",
        f"<h1>Quoted message {excerpt.seq} in context</h1>",
        f"<p class='prints'>The exhibit prints:</p><blockquote>{q(excerpt.text)}</blockquote>",
        "<ul class='notes'>"
        + "".join(f"<li>{n}</li>" for n in match_notes(excerpt, m, body_row[0], unsure))
        + "</ul>",
        f"<p class='muted tiers'>Match tier derived: found and verified by code (matcher "
        f"{e(m.matcher_version)}). Messages are observed.</p>",
        conversation(conn, match_view(conn, m)),
        f"<p class='back end'><a href='{e(link('/exhibit', id=ex.id))}'>{icon('back')}Back to "
        f"{e(ex.label)}</a></p></div>",
    ]
    return page.wrap(f"{ex.label}, message {excerpt.seq}", "".join(out), wide=True)


def letter_page(conn: sqlite3.Connection, page: Page) -> str:
    text = request_letter(conn)
    if not has_evidence(conn):
        body = (
            "<div class='pg-letter'><h1>Request for the full extraction</h1><p>No phone file is in "
            "this case yet, so no request is drafted.</p></div>"
        )
    elif text is None:
        body = (
            "<div class='pg-letter'><h1>Request for the full extraction</h1><p>Every evidence "
            "source in this case is recorded as a full extraction, so no request is drafted.</p>"
            "</div>"
        )
    else:
        body = (
            "<div class='pg-letter'><div class='letter-head'><div><h1>Request for the full "
            "extraction (draft)</h1><p>Built from the imported sources for counsel to review "
            "and complete. Not legal advice. Mabillon does not send it anywhere.</p></div>"
            f"<a class='button' href='/request-letter.txt'>{icon('arrow-down')}Download as text"
            "</a></div>"
            f"<pre class='letter'>{html.escape(text)}</pre></div>"
        )
    return page.wrap("Request letter", body)
