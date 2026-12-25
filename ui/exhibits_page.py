"""Exhibits (/exhibits): the exhibits added to the case and the form that adds one.

Pure functions of the case database, like ui/pages.py. Adding and searching go through
core/restore/store.py, which writes the audit log. One exhibit and one of its messages are in
ui/restore_pages.py; the request letter is in ui/letter_page.py.
"""

from __future__ import annotations

import sqlite3

from core.report.fmt import e, q, typed, value
from core.report.letter import needs_request
from core.restore.store import MAX_EXHIBIT_CHARS, load_exhibits, stale_reason, tally
from ui import records as screen_records
from ui.pages import Page, _select, link


def _found_cell(conn: sqlite3.Connection, ex_id: str) -> str:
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
        rows = [(ex, _found_cell(conn, ex.id), stale_reason(conn, ex.id)) for ex in exhibits]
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
