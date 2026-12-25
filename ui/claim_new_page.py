"""Add a claim (/claim/new)."""

from __future__ import annotations

import sqlite3

from core import pipeline
from core.contracts import (
    ClaimType,
)
from core.report.fmt import e, q, value
from ui.pages import Page, _select, name_form

# ---------------------------------------------------------------- add a claim


# what each claim type covers, in a few words, on the Add a claim form
CLAIM_TYPE_HINT = {
    ClaimType.COMMUNICATION: "someone sent, received or said something",
    ClaimType.IDENTITY: "who is behind an account, number or name",
    ClaimType.TIMING: "when something happened, or in what order",
    ClaimType.CONTENT_MEANING: "what words in a message mean",
    ClaimType.COUNT: "how many messages, calls or contacts",
    ClaimType.ABSENCE: "something did not happen, or no contact took place",
    ClaimType.ROLE: "what part a person played",
    ClaimType.EVENT: "an act or event outside the phone records",
}


def new_claim_page(
    conn: sqlite3.Connection, page: Page, draft: dict[str, str] | None = None
) -> str:
    """Add a claim: each paragraph shown in full to pick from (a short preview hid which
    paragraph was which). `draft` refills the form after a refused add."""
    draft = draft or {}
    paras = list(
        conn.execute(
            "SELECT p.id, p.page, p.para_no, p.label, p.text, g.title FROM govdoc_paragraphs p"
            " JOIN govdocs g ON g.id = p.govdoc_id ORDER BY g.id, p.para_no"
        )
    )
    ids = [c.id for c in pipeline.load_claims(conn, include_removed=True)]
    n = 1
    while f"C{n:02d}" in ids:
        n += 1
    # nothing is picked until the expert picks: the first entry is often the document's title,
    # and a claim filed under it would cite the wrong text (a refused add keeps its pick)
    chosen = draft.get("paragraph", "")
    groups: dict[str, list[str]] = {}
    for pid, pg, no, label, text, title in paras:
        groups.setdefault(title or "", []).append(
            f"<label class='para-pick'><input type='radio' name='paragraph' value='{e(pid)}'"
            + (" checked" if pid == chosen else "")
            + " required><span class='where'>Page "
            + (f"{pg}, paragraph {e(label)}" if label else f"{pg}, unnumbered text {no}")
            + f"</span><span class='text'>{q(text)}</span></label>"
        )
    opts = "".join(
        f"<fieldset class='paras'><legend>{value(title or 'The document')}</legend>"
        f"{''.join(items)}</fieldset>"
        for title, items in groups.items()
    )
    types = "".join(
        f"<option value='{t.value}'"
        + (" selected" if draft.get("type") == t.value else "")
        + f">{e(t.value.replace('_', ' '))}: {e(CLAIM_TYPE_HINT[t])}</option>"
        for t in ClaimType
    )
    # an add without a name is refused, so the name is asked for here, before the typing
    body = "<h1>Add a claim</h1>" + name_form(page, "/claim/new")
    if not paras:
        body += "<p>Import the government document first.</p>"
    else:
        body += page.form(
            "/claim/add",
            "<p>Pick the paragraph the claim comes from.</p>"
            f"<div class='para-list'>{opts}</div>"
            "<p><label>Claim text <textarea name='text' rows='4' required>"
            f"{e(draft.get('text', ''))}</textarea></label></p>"
            "<p><label>Claim id <input type='text' name='id' required maxlength='20' "
            f"value='{e(draft.get('id') or f'C{n:02d}')}'></label>"
            f" <label>Type {_select('type', types)}</label></p>"
            "<p class='act'><button type='submit' class='primary'>Add claim</button></p>",
            "box sheet",
            # a refused add comes back here, to the refilled form; an added one opens its claim
            back="/claim/new",
        )
    return page.wrap("Add a claim", f"<div class='pg-newclaim'>{body}</div>")
