"""The pages that say what went wrong, what is safe, and the way on: an address or a link that opens
nothing, a page or a button that failed, a case whose folder is gone, a page from before a restart,
and a page one of Mabillon's own checks held back.

Each says what happened, then what is kept with the one thing to do, then what else helps. The
response keeps its status code, and no page prints it. No page prints an error's own text: the bug
report holds its kind and its place in the code (core/support/errors.py). A link that opens nothing
never reads as a finding about the phones. What was typed in a form that was not saved is shown to
copy, from the boxes in TYPED_IN only, so never a passphrase, a key or the form's token.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlencode

from core.report.fmt import e, q
from core.support.contact import SUPPORT_EMAIL
from ui import parts as k
from ui.pages import TAB_GROUPS, Page

BUG_REPORT = "/help#bug-report"
LONGEST_ADDRESS = 200

# What each page is called after "while opening" and "Go back to": its name in the menu, else its
# title or what it shows. Only an address in here is linked as the way back.
PAGES = {
    **{href: name for group in TAB_GROUPS for href, name in group},
    "/": "Case overview",
    "/claim": "the claim",
    "/claim/new": "Add a claim",
    "/evidence": "the record",
    "/report/read": "the report",
    "/exhibit": "the exhibit",
    "/exhibit/match": "the line of the exhibit",
    "/selection/context": "the message",
    "/run": "Audit progress",
    "/account": "Settings",
    "/help": "Help",
}
# The addresses that save a file, and the page each file is saved from.
FILES = {
    "/report.html": "/report",
    "/request-letter.docx": "/request-letter",
    "/request-letter.txt": "/request-letter",
    "/activity.csv": "/activity",
    "/flags/summary.json": "/log",
    "/help/bug-report.json": "/help",
}

# The boxes of each form that hold what a person typed, by their names in the form, each with what
# it is called here. A form that is not in the table has the boxes of _ANY_FORM, or nothing to show.
TYPED_IN = {
    "/case/backup": {"to": "Folder"},
    "/case/new": {"expert": "Your name", "name": "Case name"},
    "/claim/add": {"text": "Claim text", "name": "Your name"},
    "/claim/edit": {"text": "Claim text"},
    "/device/names": {"names": "Names"},
    "/device/zone": {"zone": "Time zone"},
    "/event/add": {
        "name": "Event",
        "first_day": "First day",
        "last_day": "Last day",
        "defined_as": "The words that define it",
    },
    "/exhibit/add": {"label": "Exhibit name", "text": "Text of the exhibit"},
    "/expert": {"name": "Your name"},
    "/identity/decide": {"note": "Your reason"},
    "/identity/link": {"note": "Your reason"},
    "/flag/add": {"record": "Where the record is", "note": "Note"},
    "/person/add": {"name": "Person"},
    "/person/aliases": {"aliases": "Other names"},
    "/stipulate": {"person": "Person"},
    "/timeline/settings": {
        "tolerance_min": "Time tolerance, in minutes",
        "gap_hours": "Shortest quiet stretch, in hours",
    },
}
_ANY_FORM = {"name": "Name", "label": "Name", "text": "Text", "reason": "Reason", "note": "Note"}

Way = tuple[str, str]  # a link: its address, and its words as HTML
Typed = Sequence[tuple[str, str]]  # what a form held: the box's name, its text


def typed_in(action: str, form: dict[str, str]) -> list[tuple[str, str]]:
    """The words a person typed in a form, box by box, to show them back. A box for one of several
    phones says which after a dot ("names.dev:1")."""
    if action == "/claim/edit" and form.get("status") != "edited":
        return []  # accepted as it stands, or removed: its text is the document's
    return [
        (name, words.strip())
        for box, name in TYPED_IN.get(action, _ANY_FORM).items()
        for field, words in form.items()
        if field.partition(".")[0] == box and words.strip()
    ]


def address(path: str, asked: dict[str, str]) -> str:
    """The address of a page with the fields it was asked with, whatever they are called."""
    return f"{path}?{urlencode(asked)}" if asked else path


# ---------------------------------------------------------------- the parts of these pages


def _page(page: Page, title: str, head: str, *rest: str, window: str = "") -> str:
    """window: the window's title, where it says more than the page's own."""
    return page.wrap(window or title, f"<div class='pg-errors'>{head}{''.join(rest)}</div>")


def _head(
    title: str, purpose: str, stands: str, *ways: Way, more: str = "", under: str = ""
) -> str:
    """What happened, then what is kept with the one solid button (the first of `ways`) beside it.
    more: a quieter line under what is kept."""
    words = f"{stands}<br><small>{more}</small>" if more else stands
    acts = "".join(
        k.button(href, name, True) if n == 0 else f"<a href='{e(href)}'>{name}</a>"
        for n, (href, name) in enumerate(ways)
    )
    return k.head(e(title), purpose, k.state(words, acts), under=under)


def _rows(title: str, *each: tuple[str, str]) -> str:
    """The situation at the left, what to do in it at the right."""
    return (
        f"<h2 class='er-h'>{title}</h2><ul class='er-rows'>"
        + "".join(f"<li><h3>{name}</h3>{what}</li>" for name, what in each)
        + "</ul>"
    )


def _find(label: str) -> str:
    return f"<div>{k.find('/claims', label, placeholder='Paragraph, page or words')}</div>"


def _other_case(page: Page) -> str:
    """How to open a link of another case."""
    if page.many_cases:
        return (
            "<p>A link opens in whichever case is open now. Open the other case in "
            "<a href='/cases'>All cases</a> first, then use the link again.</p>"
        )
    return (
        "<p>A link opens in whichever case is open now. This Mabillon was started on one case. "
        "Start it on the other one, then use the link again.</p>"
    )


_OURS = (
    "<p class='er-end'>Did a link inside Mabillon bring you here? Then the mistake is ours: "
    f"<a href='{BUG_REPORT}'>report the problem</a> and say which page the link was on.</p>"
)


def kept(typed: Typed) -> str:
    """What a refused form of a page held, to copy, for the top of that page."""
    return f"<div class='pg-errors'>{_kept(typed, 'It was not saved.')}</div>" if typed else ""


def _kept(typed: Typed, how: str = "Paste it into the form when you are back.") -> str:
    """What a form that was not saved held, to copy; nothing when nothing was typed."""
    if not typed:
        return ""
    title = "What you typed, to copy"
    if len(typed) == 1:
        return f"<div class='er-kept'>{_box(0, title, typed[0][1], how)}</div>"
    return (
        f"<div class='er-kept'><h2>{title}</h2><small>{how}</small>"
        + "".join(_box(n, name, text) for n, (name, text) in enumerate(typed))
        + "</div>"
    )


def _box(n: int, name: str, text: str, how: str = "") -> str:
    lines = sum(1 + len(line) // 90 for line in text.splitlines())
    return (
        f"<div class='er-box'><label for='typed-{n}'>{name}</label>"
        + (f"<small>{how}</small>" if how else "")
        + f"<textarea id='typed-{n}' rows='{min(max(lines, 2), 12)}' readonly>{e(text)}</textarea>"
        "</div>"
    )


def _why(title: str, words: str) -> str:
    """What a check or the database said, in full, in a fold; nothing when it said nothing."""
    if not words:
        return ""
    fold = k.fold(title, f"<p class='er-long'>{q(words)}</p>")
    return f"<div class='er-why'>{k.folds(fold)}</div>"


def _if_again(path: str = "") -> str:
    """How to report an error that Mabillon did not expect. path: the page that failed."""
    save = BUG_REPORT, "Read and save it"
    if path == "/help":  # the page that shows the report
        save = "/help/bug-report.json", "Save it"
    steps = (
        (
            "Save a bug report before you close Mabillon",
            "Mabillon remembers the error only while it is open. The report says what kind of "
            "error it was and where in Mabillon's code. It holds no case data, and you can read "
            "all of it first.",
            k.button(*save),
        ),
        (
            f"Email it to <a href='mailto:{e(SUPPORT_EMAIL)}'>{e(SUPPORT_EMAIL)}</a>",
            "Mabillon sends nothing itself. Say what you did, what you saw and what you expected. "
            "<strong>Never send case content</strong>: no case files, no case database, no "
            "screenshots of evidence, no claim or message text.",
            "",
        ),
        (
            "Close Mabillon and open it again",
            "What you saved stays in the case. If the case is encrypted, have its passphrase "
            "ready.",
            "",
        ),
    )
    return (
        "<h2 class='er-h'>If it happens again</h2><ol class='er-steps'>"
        + "".join(
            f"<li>{k.mark(n)}<div><h3>{name}</h3><p>{what}</p></div>{act}</li>"
            for n, (name, what, act) in enumerate(steps, 1)
        )
        + "</ol>"
    )


def home(page: Page) -> Way:
    """The page Mabillon's name in the bar opens."""
    return ("/", "Go to Case overview") if page.case_name is not None else to_cases(page)


def to_cases(page: Page) -> Way:
    return "/cases", "Go to Cases" if page.case_name is None else "Go to All cases"


def _elsewhere(page: Page, path: str) -> Way:
    """home(), unless that is the page that was not shown."""
    way = home(page)
    return ("/claims", "Go to Claims") if way[0] == path else way


# ---------------------------------------------------------------- an address that opens nothing


@dataclass(frozen=True)
class _Link:
    """A link whose id opens nothing: what it was for, and where that is found instead."""

    opens: str
    finds: str
    why: str
    stands: str
    more: str
    ways: tuple[Way, Way]
    here: tuple[str, str]  # the first row under "To find ..."


_OLD_LINK = "The link may be old, or it may belong to another case."
_NOT_THE_PHONES = "That is about the link, not the phones."
_NO_MESSAGE = "It does not mean a message is missing or was never sent."
_BY_CLAIM = "It belongs to a claim", _find("Find the claim")
# by what ui/app.py says of the address (App._not_found)
LINKS = {
    "no such message": _Link(
        "a message",
        "the message",
        _OLD_LINK,
        _NOT_THE_PHONES,
        _NO_MESSAGE,
        (("/selection", "Go to Quoted messages"), ("/claims", "All claims")),
        _BY_CLAIM,
    ),
    "no such evidence item": _Link(
        "a record",
        "the record",
        _OLD_LINK,
        _NOT_THE_PHONES,
        "It does not mean a record is missing from the phones.",
        (("/claims", "Go to Claims"), ("/selection", "Quoted messages")),
        _BY_CLAIM,
    ),
    "no such match": _Link(
        "a line of an exhibit",
        "the line",
        _OLD_LINK,
        _NOT_THE_PHONES,
        _NO_MESSAGE,
        (("/exhibits", "Go to Exhibits"), ("/claims", "All claims")),
        (
            "It belongs to an exhibit",
            "<p>Open the exhibit in <a href='/exhibits'>Exhibits</a>, then the line.</p>",
        ),
    ),
    "no such exhibit": _Link(
        "an exhibit",
        "the exhibit",
        "The exhibit may have been removed, or the link may belong to another case.",
        "Every exhibit in this case is listed in Exhibits.",
        "",
        (("/exhibits", "Go to Exhibits"), ("/claims", "All claims")),
        (
            "It was removed",
            "<p>The <a href='/log'>Audit log</a> says who removed an exhibit, and when.</p>",
        ),
    ),
    "no such claim": _Link(
        "a claim",
        "the claim",
        _OLD_LINK,
        "Every claim in this case is listed in Claims.",
        "",
        (("/claims", "Go to Claims"), ("/", "Go to Case overview")),
        ("It is in this case", _find("Find the claim")),
    ),
    # Add a claim opens on one paragraph of the government's document
    "no such paragraph": _Link(
        "a paragraph",
        "the paragraph",
        _OLD_LINK,
        "Every paragraph of the government's document is listed in Add a claim.",
        "",
        (("/claim/new", "Go to Add a claim"), ("/claims", "All claims")),
        (
            "It is in this case",
            "<p>Find it by its page or its words in <a href='/claim/new'>Add a claim</a>.</p>",
        ),
    ),
}
NO_LETTER = "no request is drafted for this case"


def not_found(page: Page, address: str, what: str) -> str:
    """An address that opens nothing. what: one of LINKS, or NO_LETTER; anything else is a page
    that Mabillon does not have."""
    if what == NO_LETTER:
        title = "There is no letter to save"
        return _page(
            page,
            title,
            _head(
                title,
                "No request is drafted for this case, and Request letter says why.",
                "Nothing in your case was changed.",
                ("/request-letter", "Go to Request letter"),
            ),
        )
    link = LINKS.get(what)
    if link is None:
        return _no_such_page(page, address)
    title = f"This link does not open {link.opens}"
    return _page(
        page,
        title,
        _head(
            title,
            f"{link.why} Nothing in your case was changed.",
            link.stands,
            *link.ways,
            more=link.more,
        ),
        _rows(f"To find {link.finds}", link.here, ("It is in another case", _other_case(page))),
        _OURS,
    )


def _no_such_page(page: Page, address: str) -> str:
    title = "Page not found"
    shown = address if len(address) <= LONGEST_ADDRESS else f"{address[:LONGEST_ADDRESS]}…"
    if page.case_name is not None:
        safe = "Nothing in your case was changed."
        rows = (
            ("A claim", _find("Find a claim")),
            (
                "A message or a call",
                "<p>Open it from its claim, or from <a href='/selection'>Quoted messages</a>. A "
                "link that does not open says nothing about what is on the phones.</p>",
            ),
            ("Something in another case", _other_case(page)),
        )
    else:
        safe = "Nothing was changed."
        rows = (
            (
                "Something in a case",
                "<p>Open the case in <a href='/cases'>Cases</a> first, then use the link again."
                "</p>",
            ),
        )
    return _page(
        page,
        title,
        _head(
            title,
            f"Mabillon has no page at the address <span class='er-long'>{q(shown)}</span>.",
            safe,
            home(page),
        ),
        _rows("What were you looking for?", *rows),
        _OURS,
    )


# ---------------------------------------------------------------- Mabillon failed


def broken(page: Page, path: str, again: str) -> str:
    """A page that failed to open. Opening one changes nothing the examiner saved, so it says so.
    again: the address to try again; for a file, the page it is saved from."""
    if path in FILES:
        name = PAGES[FILES[path]]
        title, doing = "This file could not be saved", f"saving a file from {name}"
        ways = [(again, f"Go back to {name}")]
    else:
        name = PAGES.get(path, "this page")
        if path == "/cases" and page.case_name is None:
            name = "Cases"
        title, doing = "This page could not be shown", f"opening {name}"
        ways = [(again, "Try again")]
    if page.case_name is not None or path != "/cases":
        ways.append(_elsewhere(page, path))
    return _page(
        page,
        title,
        _head(
            title,
            f"Mabillon hit an unexpected error while {doing}.",
            "Nothing you saved was changed.",
            *ways,
        ),
        _if_again(path),
    )


def broken_step(page: Page, back: str, typed: Typed = ()) -> str:
    """A button that failed. Mabillon cannot know how far it got, so this never says that nothing
    changed."""
    title = "Mabillon could not finish that step"
    return _page(
        page,
        title,
        _head(
            title,
            "Mabillon hit an unexpected error, and cannot tell whether your last step was saved.",
            "Check what is saved before you repeat the step.",
            (back, "Go back and check"),
            more="What you saved earlier is still in the case.",
        ),
        _kept(typed),
        _if_again(),
    )


def held_back(page: Page, path: str, what: str, why: str, back: Way | None = None) -> str:
    """A page or the letter that the check of Mabillon's own words stopped before it was shown
    (core/audit/invariants.py check_report_text). what: "this page" or "the letter". why: all that
    the check found."""
    title = f"Mabillon held {what} back"
    return _page(
        page,
        title,
        _head(
            title,
            "A check found words in it that Mabillon must not say in its own voice.",
            "Nothing you saved was changed.",
            back or _elsewhere(page, path),
            (BUG_REPORT, "Save a bug report"),
        ),
        _why("What the check found", why),
    )


# ---------------------------------------------------------------- a case that is not there


_STOPS = {
    "audit": "The audit that was running stops. You can resume it when the case is open again.",
    "propose": "The claim proposal that was running stops. Propose again when the case is open.",
}


def moved(
    page: Page,
    name: str,
    db: Path,
    lost: str,
    again: str,
    *,
    typed: Typed = (),
    step: bool = False,
    job: str = "",
    said: str = "",
) -> str:
    """The open case's database is not where it was, or does not open. lost: "folder", "file" (its
    folder is there without it) or "shut" (it does not open). again: the address that looks for it
    again. step: a button was pressed, and its form was not saved. job: the kind of background
    work that was running on the case. said: what kept it shut, as the database put it."""
    case, file = f"<span class='er-long'>{q(name)}</span>", e(db.name)
    drive = "It is on another drive", "<p>Connect the drive, then press Try again.</p>"
    last = "It is gone"
    if lost == "folder":
        title, until = "Case folder not found", "The case is closed until its folder is back."
        looked = f"Mabillon looked for {case} in this folder:"
        rows = [
            drive,
            (
                "It was moved or renamed",
                "<p>Put the folder back under the same name, then press Try again.</p>",
            ),
        ]
    elif lost == "file":
        title, until = "Case file not found", "The case is closed until the file is back."
        looked = f"Mabillon looked for {file}, the file of {case}, in this folder:"
        rows = [
            (
                "It was moved or renamed",
                f"<p>Put the file back in that folder as {file}, then press Try again.</p>",
            )
        ]
    else:
        title = "Case file could not be opened"
        until = "No page of the case can be shown until the file opens."
        looked = f"Mabillon could not open {file}, the file of {case}, in this folder:"
        last = "It still does not open"
        rows = [
            drive,
            (
                "Another program is using it",
                "<p>Close any backup or sync program that may hold the file, then press Try "
                "again.</p>",
            ),
            (
                "You have no permission to open it",
                "<p>Give yourself permission to read and change the folder, then press Try again."
                "</p>",
            ),
        ]
    ways = [(again, "Try again")]
    if page.many_cases:
        ways.append(("/cases", "Open another case"))
        rebuild = (
            "If you made a backup, copy that whole folder into the cases folder. It opens as a "
            "case. No backup? Make a new case from your original files. Both start in "
            "<a href='/cases'>All cases</a>."
        )
    else:
        rebuild = (
            "If you have a copy of the case, start Mabillon on that copy. No copy? Make a new "
            "case from your original files."
        )
    safe = "Your last step was not saved." if step else "Nothing was changed."
    return _page(
        page,
        title,
        _head(
            title,
            looked,
            f"{safe} {until}",
            *ways,
            more=_STOPS.get(job, ""),
            under=f"<p class='er-at mono'>{q(db.parent)}</p>",
        ),
        _kept(typed),
        _rows("What to do", *rows, (last, f"<p>{rebuild}</p>")),
        _why("What kept it shut", said),
    )


# ---------------------------------------------------------------- a step that was not saved


def old(page: Page, back: Way, typed: Typed = (), case: str | None = None) -> str:
    """A button pressed on a page drawn before Mabillon was restarted: nothing was saved. back: the
    page it was pressed on, or the cases when that page was for a case that is not open. case:
    that case's name then, "" when it is not known."""
    title = "Your last step was not saved"
    where = "your cases" if page.case_name is None and case is None else "the case"
    named = f"<span class='er-long'>{q(case)}</span>" if case else "another case"
    return _page(
        page,
        title,
        _head(
            title,
            "Mabillon was restarted after you opened that page, so the page could no longer save.",
            f"Everything you saved before is still in {where}.",
            back,
            more=f"That page was for {named}. Open that case, then do the step again."
            if case is not None
            else "",
        ),
        _kept(typed),
        window="Not saved: this page was too old",
    )


def no_such_step(page: Page, back: Way, typed: Typed = ()) -> str:
    """A form whose address this Mabillon does not have, on a page it drew. Nothing was saved."""
    title = "Your last step was not saved"
    return _page(
        page,
        title,
        _head(
            title,
            "That page asked for something this Mabillon does not do.",
            "Everything you saved before is still in the case.",
            back,
        ),
        _kept(typed),
        f"<p class='er-end'>The mistake is ours: <a href='{BUG_REPORT}'>report the problem</a> and "
        "say which button you pressed.</p>",
    )


def not_ours(page: Page) -> str:
    """A form that another page sent, or one whose sender the browser hides (ui/app.py
    _origin_ok). Nothing in it was read, so nothing of it is shown."""
    title = "Mabillon did not accept this form"
    return _page(
        page,
        title,
        _head(
            title,
            "Your browser did not say that it came from one of Mabillon's own pages.",
            "Nothing was saved.",
            home(page),
        ),
    )


def too_large(page: Page, back: Way, *, file: bool) -> str:
    """A form, or a file, of more than the screen takes (ui/app.py MAX_BODY, MAX_UPLOAD)."""
    title, most = "That is too much text for one form", "One form can hold up to 1 MB of text."
    if file:
        title, most = "This file is too large", "Mabillon can take a file of up to 16 GB."
    return _page(page, title, _head(title, most, "Nothing was saved.", back))


def stored_verdict_page(page: Page, message: str, back: str) -> str:
    """A stored verdict the contract refuses (core/pipeline.py StoredVerdictInvalid): no page
    of the case can show it, so this says why and offers the one repair, a verdict re-run
    (core/review/redecide.py), which decides every claim again under the rules."""
    title = "A stored verdict cannot be shown"
    again = page.form(
        "/redecide",
        "<button type='submit' class='primary'>Re-run the verdicts</button>",
        "",
        back,
    )
    return _page(
        page,
        title,
        k.head(
            title,
            f"<span class='er-long'>{e(message[:1].upper() + message[1:])}</span>",
            k.state(
                "No model runs. Confirm or override the verdicts again afterwards.",
                f"{again}<a href='/help'>Help</a>",
            ),
        ),
        window="A stored verdict needs a re-run",
    )
