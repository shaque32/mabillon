"""Cases (/cases): the list of cases, a new one, and opening a locked one."""

from __future__ import annotations

from core.report.fmt import e, q, typed
from ui.icons import icon
from ui.pages import Page, name_form

# ---------------------------------------------------------------- cases


PASSPHRASE_HINT = "At least 12 characters. Mabillon cannot recover a lost passphrase."


LOCK_LABEL = {
    "plain": "Not encrypted",
    "locked": "Encrypted, locked",
    "open": "Encrypted",
    "partial": "Encryption not finished: part of this case is still readable on disk",
    "partial-locked": "Encryption not finished: part of this case is still readable on disk",
}


# the drawing beside a case's encryption state: an open padlock while any of it is readable
LOCK_ICON = {"plain": "unlock", "partial": "unlock", "partial-locked": "unlock"}


def _unlock_fields(slug: str) -> str:
    return (
        f"<input type='hidden' name='case' value='{e(slug)}'>"
        "<span class='unlock'><input type='password' name='passphrase' required size='30' "
        "autocomplete='current-password' placeholder='Passphrase or recovery key' "
        "aria-label='Passphrase or recovery key'> "
        "<button type='submit'>Unlock and open</button></span>"
    )


def cases_page(
    page: Page,
    home: object,
    rows: list[tuple[str, str, str, str]],
    single: str | None,
    single_locked: bool = False,
    single_blocked: str | None = None,
) -> str:
    """rows: (folder name, case name, one-line state, lock state: plain | locked | open).
    single: the database path when the screen was started on one case database (`--db`),
    which has no cases folder; single_locked when that database is encrypted and locked;
    single_blocked: why that database cannot be opened for review (a broken audit log).

    The first screen after install: the case list, then one card to make a case. One button is
    primary, the likely next click: "Make the case" while there are no cases, a lone case's
    Open when it opens without a passphrase, and none among several. The cases folder is one
    muted line."""
    out = ["<div class='pg-cases'><h1>Cases</h1>"]
    if single is not None:
        out.append(
            f"<p class='lede'>This screen was started on one case database: <span class='mono'>"
            f"{e(single)}</span>. Start <span class='mono'>mabillon serve</span> without "
            "<span class='mono'>--db</span> to make and open cases in a cases folder.</p>"
        )
        if single_locked:
            out.append(name_form(page, "/cases"))
            out.append(
                "<p>This case is encrypted and locked.</p>"
                + page.form("/case/open", _unlock_fields(""))
            )
        if single_blocked:
            out.append(
                f"<div class='flash err'><strong>Review blocked.</strong> {e(single_blocked)}</div>"
            )
        out.append("</div>")
        return page.wrap("Cases", "".join(out))
    out.append(name_form(page, "/cases"))
    lone = len(rows) == 1  # one case: opening it is the next step, as in the demo
    solid = " class='primary'"
    if rows:
        out.append(
            "<table class='caselist'><thead><tr><th>Case</th><th>State</th><th>Encryption</th>"
            "<th><span class='vh'>Open</span></th></tr></thead><tbody>"
        )
        for slug, name, state, lock in rows:
            fields = (
                _unlock_fields(slug)
                if lock in ("locked", "partial-locked")
                else f"<input type='hidden' name='case' value='{e(slug)}'>"
                f"<button type='submit'{solid if lone else ''}>Open</button>"
            )
            out.append(
                f"<tr><td class='name'>{q(name)}<span class='mono'>{typed(slug)}</span></td>"
                f"<td class='state'>{e(state)}</td>"
                f"<td class='lock lock-{e(lock)}'>{icon(LOCK_ICON.get(lock, 'lock'))}"
                f"{e(LOCK_LABEL.get(lock, lock))}</td>"
                "<td class='go'>" + page.form("/case/open", fields, "inline") + "</td></tr>"
            )
        out.append("</tbody></table>")
    else:
        out.append("<p class='empty'>No cases yet.</p>")
    out.append(f"<p class='where'>Cases folder: <span class='mono'>{e(home)}</span></p>")
    out.append(
        "<section class='newcase'><h2>New case</h2>"
        + page.form(
            "/case/new",
            "<p><label>Case name <input type='text' name='name' required maxlength='80' "
            "class='wide'></label></p>"
            "<p><label><input type='checkbox' name='encrypt' value='1' checked> Encrypt with a "
            "passphrase</label></p>"
            "<div class='pass'><div class='passfields'>"
            "<input type='password' name='passphrase' autocomplete='new-password' minlength='12' "
            "placeholder='Passphrase' aria-label='Passphrase'> "
            "<input type='password' name='passphrase2' autocomplete='new-password' "
            "placeholder='The passphrase again' aria-label='The passphrase again'></div>"
            f"<p class='muted'>{e(PASSPHRASE_HINT)} The case name is not encrypted.</p></div>"
            f"<button type='submit'{'' if rows else solid}>Make the case</button>",
            "box sheet",
        )
        + "</section></div>"
    )
    return page.wrap("Cases", "".join(out))
