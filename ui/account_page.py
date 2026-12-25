"""Settings (/account): the name every decision carries, where the AI runs, the key for AI in the
cloud, the cases folder and the version. While sign-in is on (account.SIGNIN_ON) it also says who
this computer is signed in as, and holds sign in and sign out. It is the same page with or
without a case open.

The key saved here is for every case on this computer; one kept inside a case is Set up's. The
sign-in part says plainly what it sends, and that a license never stops a case being opened,
reviewed or exported.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass

from account import license as lic
from core import build
from core.audit import rules
from core.casework import cloud as cloud_policy
from core.report.fmt import e, typed
from core.review import activity
from ui import parts as k
from ui import standing as S
from ui.pages import Page

HERE = "/account"  # every form of this page comes back to it
HELP = "/help#bug-report"  # where Help gives the support address and the bug report
STEP_2 = f"<a href='{e(S.HREF[S.AI])}'>step {S.AI} of Set up and run</a>"  # of the open case

SENDS = (
    "When you sign in, Mabillon opens your browser at account.getmabillon.com, where you enter "
    "your work email. After that it renews the license at most once a day when online, sending "
    "only the license id, a sign-in token and the Mabillon version. Nothing from any case is "
    "ever sent. Each request is written to ~/.mabillon/account/account.log first."
)
NOTHING_SENT = "Nothing from any case is ever sent."  # the sentence of it in bold
BEGINS = "<span class='st-whole'>sk-ant-.</span>"  # how a key begins, never cut at a line's end

# What this page calls a decision, as the audit log names it: an expert's answer on a record, a
# verdict, a person's account or a proposed check.
DECISIONS = frozenset(
    {
        "evidence.decide",
        "verdict.confirm",
        "verdict.override",
        "identity.decide",
        "identity.link",
        "testability.accept",
        "testability.confirm",
        "testability.reject",
    }
)
# The entries that say only who was at the screen.
PRESENT = frozenset({activity.VIEW, "reviewer.rename"})


@dataclass(frozen=True)
class SignIn:
    """The license on this computer, while sign-in is on."""

    status: lic.Status
    waiting: bool = False  # a sign-in started here and is not finished in the browser yet
    note: str | None = None  # why the license was not renewed just now


@dataclass(frozen=True)
class Key:
    """The key for every case on this computer: where it is, never the key."""

    source: str | None  # core/llm/cloud.py key_source: "environment", "file" or None
    variable: str = ""  # the environment variable it comes from
    problem: str = ""  # why the file it is saved in cannot be used
    job: str = ""  # "audit" or "propose": it runs, and keeps the key it started with


@dataclass(frozen=True)
class OpenCase:
    """What the page says about the open case."""

    decided: bool | None  # is the name on a decision here? None: only on other entries
    ai: str  # where its AI runs: "cloud", "local", or "" while nobody has chosen
    needs_key: bool = False  # it runs in the cloud and has no key to use
    cannot: str = ""  # why it cannot run in the cloud, when that is not for want of a key
    own_key: bool = False  # a key is kept inside it, so it does not use this computer's


@dataclass(frozen=True)
class Refused:
    """What this page refused last: which field, and how to put it right."""

    field: str  # "name" or "key"
    fix: str
    typed: str = ""  # the name as typed. A key is never kept


def open_case(
    conn: sqlite3.Connection,
    name: str | None,
    choice: cloud_policy.CloudChoice,
    *,
    no_key: bool,
    own_key: bool,
) -> OpenCase:
    """choice: where the case's AI runs (core/casework/cloud.py). no_key: neither the case nor
    this computer has a key it could use. own_key: one is kept inside the case."""
    saved = cloud_policy.case_cloud(conn)
    if saved.get("chosen") is not True:
        ai = ""
    else:
        ai = "cloud" if saved.get("allowed") is True else "local"
    stuck = ai == "cloud" and not choice.use
    return OpenCase(
        _decided(conn, name),
        ai,
        needs_key=stuck and no_key,
        cannot=choice.why.removeprefix("Local model: ") if stuck and not no_key else "",
        own_key=own_key,
    )


def _decided(conn: sqlite3.Connection, name: str | None) -> bool | None:
    """Whether the name is on a decision in this case. None when it is on other entries only (a
    file added, a claim accepted, a stipulation). The report then names it among its experts, so
    neither answer would be the whole truth, and the page gives none."""
    if not name:
        return None
    done = {
        action
        for (action,) in conn.execute(
            "SELECT DISTINCT action FROM audit_log WHERE actor = ?", (f"expert:{name}",)
        )
    }
    if done & DECISIONS:
        return True
    return None if done - PRESENT else False


# ---------------------------------------------------------------- the page


def settings_page(
    page: Page,
    place: str,
    key: Key,
    case: OpenCase | None = None,
    signin: SignIn | None = None,
    refused: Refused | None = None,
) -> str:
    """place: the cases folder, or the one case database the screen was started on
    (page.many_cases says which). signin: None while sign-in is off."""
    stands, solid = _stands(page, key, case, signin)
    held = ["Your name", "sign-in" if signin else "", "the AI key"]
    held.append("the cases folder" if page.many_cases else "")
    sheet = (
        (_signin(signin) if signin else "")
        + _name(page, case, refused, solid == "name", first=not signin)
        + _where(case)
        + _key(page, key, case, refused, solid == "key")
    )
    return page.wrap(
        "Settings",
        "<div class='pg-settings'>"
        + k.head(
            "Settings",
            f"{k.listed(x for x in held if x)}, for every case on this computer.",
            stands,
        )
        + f"<div class='k-aside'><div class='st-sheet'>{sheet}</div>"
        + _side(page, place, signin is not None)
        + "</div></div>",
    )


def _stands(page: Page, key: Key, case: OpenCase | None, signin: SignIn | None) -> tuple[str, str]:
    """How things stand: a line for each thing that waits on the examiner, in the order of the
    sheet, then what is settled; and which of them has the page's one solid button."""
    lines, solid = [], ""
    signed_in = signin is not None and signin.status.may_start_audit
    if signin is not None and not signed_in:
        lines.append(_license(page, signin))
        solid = "signin"
    if not page.expert:
        lines.append(k.state("Enter your name before your first decision.", you=True))
        solid = solid or "name"
    if case is not None and case.needs_key:
        lines.append(
            k.state(
                "This case waits for an AI key: its AI runs in the cloud.",
                more=f"Save one below, or choose this computer at {STEP_2}.",
                you=True,
            )
        )
        solid = solid or "key"
    elif case is not None and case.cannot:
        lines.append(
            k.state(
                "This case's AI cannot run in the cloud yet.",
                more=f"{_sentence(case.cannot)} Fix that, or choose this computer at {STEP_2}.",
                you=True,
            )
        )
    elif key.problem and key.source:
        lines.append(
            k.state(
                "No case can use AI in the cloud yet.",
                more="The reason is below, under AI key.",
                you=True,
            )
        )
    elif key.problem:
        again = "" if key.job else "Save it again below."
        lines.append(k.state("The saved AI key cannot be read.", more=again, you=True))
        solid = solid or "key"
    if signin is not None and signed_in:
        lines.append(_license(page, signin))
    return "".join(lines) or k.state("Nothing to do here: your name is saved."), solid


def _sentence(words: str) -> str:
    """A reason from the code, which may name a folder of the examiner's, as a sentence."""
    return typed(words[:1].upper() + words[1:])


def _section(id: str, title: str, stands: str, body: str) -> str:
    """One subject of the sheet: its name, how it stands beside it, then the rest."""
    return (
        f"<section id='{id}' aria-labelledby='h-{id}'><div class='st-h'><h2 id='h-{id}'>{title}"
        f"</h2>{f'<span>{stands}</span>' if stands else ''}</div>{body}</section>"
    )


# ---------------------------------------------------------------- sign-in, while it is on


def _license(page: Page, signin: SignIn) -> str:
    """Whether this computer is signed in, in the app's own sentences, with what to do about it.
    The first sentence says how it stands; the rest follow it, quieter."""
    status = signin.status
    out, waits = status.state == "signed_out", not status.may_start_audit
    first, _, rest = status.message.partition(". ")
    words = "You are not signed in, so a new audit cannot start."
    if not out:
        words = _address(f"{first}." if rest else first, status)
    again = "Sign in" if out else "Sign in again"
    if rest == f"{again}.":  # the button beside it says so
        rest = ""
    note = signin.note or ""
    if note and not note.endswith("."):  # a computer's own error has no period
        note += "."
    more = " ".join(x for x in (_address(rest, status), typed(note)) if x)
    gone = "Remove the saved license" if status.state == "invalid" else "Sign out"
    leave = "" if out else _press(page, "/signout", gone)
    if waits and signin.waiting:
        now = k.state(
            f"Not signed in {'' if out else 'again '}yet: finish in your browser.",
            k.button(HERE, "Check again", primary=True)
            + _press(page, "/signin/start", "Open the page again"),
            you=True,
        )
        return now if out else now + k.state(words, leave, more=more)
    start = _press(page, "/signin/start", again, primary=True) if waits else ""
    return k.state(words, start + leave, more=more, you=waits)


def _address(words: str, status: lic.Status) -> str:
    """The app's own sentence, with the email address in it marked as a person's own text."""
    at = status.license.email if status.license else ""
    before, found, after = words.partition(at) if at else (words, "", "")
    return e(before) + (typed(found) if found else "") + e(after)


def _press(page: Page, action: str, words: str, primary: bool = False) -> str:
    """A button that does one thing and comes back here."""
    solid = " class='primary'" if primary else ""
    return page.form(action, f"<button type='submit'{solid}>{words}</button>", "st-form", HERE)


def _signin(signin: SignIn) -> str:
    steps = (
        "<ol class='st-steps'><li>On the page that opened, enter your work email.</li>"
        "<li>Open the email on this computer, not on your phone, and click its link within 10 "
        "minutes.</li><li>Come back to this window and press Check again.</li></ol>"
        if signin.waiting and not signin.status.may_start_audit
        else ""
    )
    sends = e(SENDS).replace(NOTHING_SENT, f"<b>{NOTHING_SENT}</b>")
    return _section(
        "signin",
        "Sign-in",
        "",
        steps
        + "<dl class='st-facts long'><dt>What needs it</dt><dd>Only starting a new audit. Opening "
        "Mabillon, opening a case, review, the report and export always work, signed in or not. "
        f"The demo never needs a license.</dd><dt>What it sends</dt><dd>{sends}</dd>"
        f"<dt>No internet in your lab?</dt><dd>Ask <a href='{HELP}'>support</a> for a license "
        "file, then run <code>mabillon license import &lt;file&gt;</code> in a terminal. It never "
        "connects.</dd></dl>",
    )


def _tied(field: str, wrong: bool) -> str:
    """Ties a field's box to the words about it (ids `<field>-wrong` and `<field>-help`), so a
    screen reader says them after its name: what was wrong first, then the help."""
    if wrong:
        return f" aria-invalid=true aria-describedby='{field}-wrong {field}-help'"
    return f" aria-describedby='{field}-help'"


# ---------------------------------------------------------------- the name


def _name(
    page: Page, case: OpenCase | None, refused: Refused | None, solid: bool, first: bool
) -> str:
    """first: nothing stands above it on the sheet, so the page may open with the field ready to
    type in and still show its top."""
    wrong = refused if refused is not None and refused.field == "name" else None
    stands = ""
    if case is not None and case.decided is not None:
        stands = (
            "already on decisions in this case"
            if case.decided
            else "not on any decision in this case yet"
        )
    filled = wrong.typed if wrong else page.expert or ""
    field = (
        "<div class='k-field'><small id='name-help'>In full, as it should read on the report."
        "</small><div class='st-line'><input type='text' id='your-name' name='name' "
        f"value='{e(filled)}' maxlength='60' autocomplete='name' "
        f"required{' autofocus' if solid and first else ''}{_tied('name', bool(wrong))}>"
        f"<button type='submit'{' class=primary' if solid else ''}>Save name</button></div>"
        + (k.refused(f"<span id='name-wrong'>{e(wrong.fix)}</span>") if wrong else "")
        + "</div>"
    )
    who = f"<span class='st-who'>{typed(page.expert) if page.expert else 'your name'}</span>"
    if not page.expert:
        later = "leaves both in the report, so check the spelling now."
    elif case is None:
        later = (
            "leaves both in the report. No case is open, so no audit log records a change made now."
        )
    else:
        later = "leaves both in the report, and the open case's audit log records the change."
    return _section(
        "name",
        "<label for='your-name'>Your name</label>",
        stands,
        page.form("/expert", field, "st-form", HERE, "name")
        + f"<dl class='st-facts reads'><dt>A decision reads</dt><dd>Accepted by an expert: {who}"
        f"</dd><dt>The report reads</dt><dd>prepared by {who}</dd></dl>"
        f"<p>A decision keeps the name it was recorded under. Changing the name later {later}</p>"
        "<p>Only for the examiner: decisions count as an expert's. Reading a case needs no name."
        "</p>",
    )


# ---------------------------------------------------------------- the AI and its key


def _where(case: OpenCase | None) -> str:
    stands, step = "", f"step {S.AI} of its Set up and run"
    if case is not None:
        here = {"cloud": "in the cloud", "local": "on this computer"}.get(case.ai, "not chosen yet")
        stands, step = f"this case: {here}", STEP_2
    return _section(
        "where",
        "Where the AI runs",
        stands,
        "<p>Each case has its own choice: on this computer, or in the cloud (Claude, by "
        f"Anthropic). You make it at {step}.</p>",
    )


def _key(page: Page, key: Key, case: OpenCase | None, refused: Refused | None, solid: bool) -> str:
    lets = "The code that lets a case use AI in the cloud."
    own = (
        f" This case has one, encrypted inside it: change it at {STEP_2}."
        if case is not None and case.own_key
        else ""
    )
    if key.source == "environment":
        return _section(
            "key",
            "AI key",
            "set outside Mabillon",
            f"<p>{lets}</p><p>The key in use comes from <code>{e(key.variable)}</code>. Change or "
            f"unset it there; a key saved here would not be used.</p>{_unusable(key)}",
        )
    if key.source == "file":
        stands = "saved on this computer, not encrypted"
        said = f"{lets} Every such case uses this one, unless it has a key of its own.{own}"
    else:
        stands = "cannot be read" if key.problem else "none saved"
        said = lets + (own or " Other cases need none.")
    wrong = refused.fix if refused is not None and refused.field == "key" else ""
    return _section(
        "key",
        "AI key",
        stands,
        f"<p>{said}</p>{_unusable(key)}"
        + (
            _running(key)
            if key.job
            else _paste(page, key, wrong, solid) + (_remove(page) if key.source else "")
        ),
    )


def _unusable(key: Key) -> str:
    """Why the file the key is saved in cannot be used, and what mends it."""
    if not key.problem:
        return ""
    what = (
        "No case can use AI in the cloud until this is put right."
        if key.source
        else "Save a key again, and Mabillon writes the file anew."
    )
    return f"<div class='st-wrong'>{k.refused(f'{_sentence(key.problem)}. {what}')}</div>"


def _running(key: Key) -> str:
    """In place of the forms: a running job keeps the key it started with (ui/app.py
    NEEDS_NO_JOB refuses a change)."""
    job = {"audit": "The audit is running", "propose": "The AI is proposing claims"}[key.job]
    if not key.source:
        return f"<p>{job}. Save a key when it finishes.</p>"
    return f"<p>{job} and keeps the key it started with. Change the key when it finishes.</p>"


def _paste(page: Page, key: Key, wrong: str, solid: bool) -> str:
    """The key's one field, folded away until someone needs it. A pasted key is never shown."""
    line = (
        "<div class='st-line'><input type='password' id='ai-key' name='api_key' "
        f"autocomplete='off' required{_tied('key', bool(wrong))}>"
        f"<button type='submit'{' class=primary' if solid else ''}>Save key</button></div>"
    )
    form = page.form(
        "/cloud/key",
        k.field(
            "ai-key",
            "The key",
            line,
            help="<span id='key-help'>The key Mabillon gave you, or your firm's own key if its "
            f"Anthropic account has zero data retention in writing. It starts with {BEGINS}</span>",
            error=f"<span id='key-wrong'>{e(wrong).replace('sk-ant-.', BEGINS)}</span>"
            if wrong
            else "",
        ),
        "st-form",
        HERE,
        "key",
    )
    uses = "" if key.source else " Every case without a key of its own uses it."
    return (
        f"<details class='st-fold'{' open' if wrong or solid or key.problem else ''}>"
        f"<summary>{'Replace the key' if key.source else 'Save a key'}</summary>{form}"
        "<p>It is saved on this computer, not encrypted, readable by your user account, and never "
        f"shown again.{uses}</p><p>To keep a key inside one encrypted case instead, save it at "
        f"step {S.AI} of that case's Set up and run.</p></details>"
    )


def _remove(page: Page) -> str:
    return (
        "<details class='st-fold'><summary>Remove the key</summary><p>Cases set to the cloud then "
        "wait until you save a key again. They do not switch to this computer. Keep your own copy "
        "first: Mabillon cannot show it to you.</p>"
        + page.form(
            "/cloud/key/remove",
            "<button type='submit'>Remove the key</button>",
            "st-form",
            HERE,
            "key",
        )
        + "</details>"
    )


# ---------------------------------------------------------------- what this copy is


def _side(page: Page, place: str, signin_on: bool) -> str:
    """Looked up, never pressed: where the cases are, and which Mabillon this is."""
    what, use = (
        (
            "Cases folder",
            "One folder for each case. To restore a backup, copy its folder whole into this one.",
        )
        if page.many_cases
        else ("Case database", "Mabillon was started on this one case, so it has no cases folder.")
    )
    accounts = (
        ""
        if signin_on
        else "<dt>Sign-in</dt><dd>This version has no accounts, so there is nothing to sign in to."
        "</dd>"
    )
    return (
        "<aside class='st-side' aria-label='This copy of Mabillon'><dl>"
        f"<dt>{what}</dt><dd><b class='st-path'>{typed(place)}</b>{use}</dd>"
        f"<dt>Version</dt><dd><b>Mabillon {e(build.label(build.build_info()))}</b>"
        f"<b>Verdict rules {e(rules.RULE_VERSION)}</b>Both go into the file you save when you "
        f"<a href='{HELP}'>report a problem</a>.</dd>{accounts}</dl></aside>"
    )


# ---------------------------------------------------------------- the browser's tab


def done_page(signed_in: bool, message: str) -> str:
    """The browser tab the sign-in link comes back to. It is not the review screen: it holds no
    form token and nothing from a case."""
    title = "Signed in" if signed_in else "Not signed in"
    return (
        "<!doctype html><html lang='en'><head><meta charset='utf-8'>"
        "<meta name='viewport' content='width=device-width, initial-scale=1'>"
        f"<title>{e(title)} · Mabillon</title>"
        "<style>body{font:16px/1.5 system-ui,sans-serif;max-width:32rem;margin:15vh auto;"
        "padding:0 16px;color:#1d1d1f;background:#fbfaf7}h1{font-size:1.4rem}</style>"
        f"</head><body><h1>{e(title)}</h1><p>{e(message)}</p>"
        "<p>You can close this tab.</p></body></html>"
    )
