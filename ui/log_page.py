"""Audit log (/log)."""

from __future__ import annotations

import json
import sqlite3
from collections import Counter
from collections.abc import Iterable

from core.report.fmt import e, q, typed
from core.report.html import (
    audit_log_summary,
)
from core.review import flags as F
from core.review.activity import VIEW
from ui import log_words
from ui import records as screen_records
from ui.icons import icon
from ui.pages import Page, link, read_more


def flags_overview(conn: sqlite3.Connection) -> str:
    """The audit log page's flag count and the redacted summary download."""
    active = F.active_flags(conn)
    by_kind = Counter(f.kind for f in active)
    counts = ", ".join(f"{F.KINDS[k].lower()} {n}" for k, n in sorted(by_kind.items()))
    n = len(active)
    # one quiet panel: the count, how to flag, and the download on one line with its note
    return (
        "<section class='logflags'>"
        "<h2 id='flags'>Flags</h2>"
        + read_more(e(FLAGS_SHORT), f"<p>{e(FLAGS_EXPLAINED)}</p>", "about flags")
        + f"<p><strong>{n} flag{'' if n == 1 else 's'}</strong>{': ' + e(counts) if counts else ''}"
        "</p>"
        "<form method='get' action='/flags/summary.json' class='flagform'>"
        "<input type='text' name='pilot' maxlength='60' "
        "placeholder='Pilot name, if you are in a pilot (optional)' "
        "aria-label='Pilot name, if you are in a pilot (optional)'> "
        "<button type='submit'>Download the redacted summary</button>"
        "<p class='muted'>Counts, labels and versions only: no case text, names or ids. Nothing "
        "is sent.</p></form></section>"
    )


# ---------------------------------------------------------------- audit log


# The log's and the flags' explanations: their first sentences show, the whole text folds
# under them (the demo text trim, 2026-12-09). Nothing is cut.
LOG_SHORT = "Every step taken in this case, by Mabillon and by you, in order."


LOG_EXPLAINED = (
    f"{LOG_SHORT} Each entry is chained to the one before, so a changed or missing entry shows. "
    "Page views are entries too, so the count grows as you look around."
)


FLAGS_SHORT = (
    "A flag is your note that a label or verdict looks wrong. Flags never change a verdict."
)


FLAGS_EXPLAINED = (
    f"{FLAGS_SHORT} The summary below is a download of counts only, for you to share with the "
    "Mabillon team if you choose."
)


def log_page(conn: sqlite3.Connection, page: Page, show_all: bool, show_views: bool = False) -> str:
    """The audit log, newest first. Page views (action `view`) are left out unless asked for;
    the Activity page shows them with the expert's actions. Each entry reads as one sentence
    (ui/log_words.py), its time to the second; the stored entry, which the hash chain covers,
    is in the row's fold with its action id and its time in full."""
    summary = audit_log_summary(conn)
    views = conn.execute("SELECT COUNT(*) FROM audit_log WHERE action = ?", (VIEW,)).fetchone()[0]
    rows: Iterable[tuple] = conn.execute(
        "SELECT seq, at_utc, actor, action, payload_json, hash FROM audit_log"
        " WHERE ? OR action != ? ORDER BY seq DESC LIMIT ?",
        (show_views, VIEW, -1 if show_all else 200),
    )
    n_flags = len(F.active_flags(conn))
    status = (
        f"<p class='chain ok'>{icon('check-ring')}Hash chain verified</p>"
        if summary["chain_ok"]
        else "<div class='flash err chain'><strong>Hash chain failed verification.</strong> The "
        "log was changed outside Mabillon.</div>"
    )

    def seg(label: str, options: list[tuple[str, str, bool]]) -> str:
        """A row of links that read as one control; the current choice is marked, not linked."""
        return (
            f"<span class='seg' role='group' aria-label='{e(label)}'>"
            f"<span class='seglabel'>{e(label)}</span>"
            + "".join(
                f"<span class='on' aria-current='true'>{text}</span>"
                if on
                else f"<a href='{e(href)}'>{text}</a>"
                for text, href, on in options
            )
            + "</span>"
        )

    views_p = {"views": "1"} if show_views else {}
    all_p = {"all": "1"} if show_all else {}
    # Newest 200 or All only when there are more than 200 to choose from: else both are the same
    listed = summary["entries"] - (0 if show_views else views)
    controls = []
    if listed > 200:
        controls.append(
            seg(
                "Show",
                [
                    ("Newest 200", link("/log", **views_p), not show_all),
                    (f"All {listed}", link("/log", all="1", **views_p), show_all),
                ],
            )
        )
    if views or show_views:
        controls.append(
            seg(
                "Page views",
                [
                    ("Hidden", link("/log", **all_p), not show_views),
                    (f"Shown ({views})", link("/log", **all_p, views="1"), show_views),
                ],
            )
        )
    out = [
        "<div class='pg-log'>",
        "<h1>Audit log</h1>",
        read_more(e(LOG_SHORT), f"<p>{e(LOG_EXPLAINED)}</p>", "about the audit log"),
        "<div class='chaincard'>",
        status,
        # the flags tool waits under the entries; its count here links down to it
        f"<p class='chainmeta'>{summary['entries']} entries · <a href='#flags'>{n_flags} flag"
        f"{'' if n_flags == 1 else 's'}</a> · last hash <span class='mono'>"
        f"{e(summary['last_hash'])}</span></p></div>",
        "<h2>Entries</h2>",
        f"<div class='logbar'>{''.join(controls)}</div>",
        "<table class='logtable'><thead><tr><th>#</th><th>When (UTC)</th><th>Actor</th>"
        "<th>What happened</th><th>Stored entry</th></tr></thead>",
    ]
    for seq, at, actor, action, payload, _h in rows:
        kind, sep, name = str(actor).partition(":")
        who = f"<span class='kind'>{e(kind + sep)}</span>{typed(name)}" if sep else e(actor)
        # the sentence; where this screen has none for the action, its id and the start of
        # the stored payload, as the page showed every entry before
        said = log_words.say(action, payload) or (
            f"<span class='mono'>{e(action)}</span> "
            f"<span class='mono short'>{q(_short(payload, 120))}</span>"
        )
        out.append(
            f"<tr><td>{seq}</td><td class='when'>{screen_records.stamp(at)}</td><td>{who}</td>"
            f"<td>{said}</td>"
            "<td class='payload'><details><summary>Full entry</summary>"
            f"<div class='mono'>{e(action)} · {e(at)}</div>"
            f"<div class='mono'>{q(payload)}</div></details></td></tr>"
        )
    out.append("</table>" + flags_overview(conn) + "</div>")
    return page.wrap("Audit log", "".join(out))


def _short(payload_json: str, limit: int = 400) -> str:
    try:
        p = json.loads(payload_json)
    except ValueError:
        return payload_json[:limit]
    if isinstance(p, dict) and "manifest" in p:
        p = {**p, "manifest": f"{len(p['manifest'])} claims"}
    text = json.dumps(p, ensure_ascii=False)
    return text if len(text) <= limit else text[:limit] + " ..."
