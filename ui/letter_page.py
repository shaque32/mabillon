"""Request letter (/request-letter): the draft request for the full extraction, which counsel
reviews and completes (core/report/letter.py). Mabillon sends it nowhere.
"""

from __future__ import annotations

import html
import sqlite3

from core.report.letter import has_evidence, request_letter
from ui.icons import icon
from ui.pages import Page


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
