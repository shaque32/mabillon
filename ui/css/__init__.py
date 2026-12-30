"""Page-level CSS, one module per page, so a change to one page's look never edits the same
lines as another's. Each module holds a CSS string; PAGE_CSS joins them after the shared theme
(ui/theme.py), and Page.wrap puts it on every page. Rules here are scoped to their page's own
markup, so a page module never restyles another page. Shared controls (buttons, fields,
checkboxes, tables) stay in ui/theme.py.
"""

from __future__ import annotations

from ui.css import (
    account,
    activity,
    cases,
    claim,
    claims,
    errors,
    exhibit,
    exhibits,
    gaps,
    help,
    identities,
    letter,
    log,
    newclaim,
    overview,
    parts,
    record,
    report,
    run,
    selection,
    setup,
    timeline,
    zones,
)

PAGE_CSS = "".join(
    m.CSS
    for m in (
        parts,
        cases,
        overview,
        claims,
        claim,
        identities,
        exhibits,
        selection,
        timeline,
        log,
        activity,
        help,
        setup,
        account,
        errors,
        record,
        newclaim,
        report,
        run,
        exhibit,
        letter,
        gaps,
        zones,
    )
)
