"""Step 2 of Set up and run (ui/setup_page.py): where the case's AI runs.

It asks first whether the case has to stay on this computer, then shows the two places side by side
with what each sends, needs and takes, then what the place picked needs: the examiner's statement
and an AI key, or the check of the model on this computer. The choice, the statement and the key are
one form with one button. The key's Remove and the model's check are forms of their own, and a form
cannot stand inside another, so the choice's fields name theirs (the form attribute).

The texts the examiner states, and what is sent and kept, are signed (core/casework/cloud.py): they
stand whole and word for word. Nothing is picked or ticked that was not saved before,
except the Claude model, which starts on the recommended one."""

from __future__ import annotations

import re

from core.casework.cloud import ATTESTATION, CSAM_NOTE, FAST_EXPLAINED, SENT, models
from core.llm.cloud import (
    DEFAULT_MODEL,
    NEEDS_NO_APPROVAL,
    NO_KEY,
    key_env_in_use,
    model_name,
)
from core.report.fmt import e, typed
from ui import parts as k
from ui import records as screen_records
from ui import standing as S
from ui.icons import icon
from ui.pages import Page
from ui.setup_case import Setup, Shown, at, estimate, first, on

OF = " form='cloud-choice'"
# what each part of the signed explanation answers, in its own order
_EXPLAINS = (
    ("What is sent", 3),
    ("What stays here", 1),
    ("What Anthropic keeps", 1),
    ("The record", 1),
    ("If Claude stops answering", 1),
)
EXAMPLE = 20  # the claims both times are told for while the case has none


def step(page: Page, s: Setup) -> Shown:
    if s.job is not None and s.job.kind == "model_check":
        return _checking(s)
    if s.choice.get("chosen") is not True:
        says = "choose where the AI runs"
    elif not s.on_cloud:
        says = "this case uses the AI on this computer"
        if s.model.ok is False:
            says = "the model on this computer failed its check"
    elif s.cloud.use:
        says = "this case uses Claude, in the cloud"
    elif (s.key_problem or "").startswith(NO_KEY):
        says = "Claude needs an AI key"
    else:
        says = "the cloud is chosen, but it cannot run"
    return Shown(says, _card(page, s))


def fact(s: Setup, now: bool) -> str:
    """The step's one line in the list of steps, as HTML."""
    if s.choice.get("chosen") is not True:
        return "In the cloud, or on this computer"
    if not s.on_cloud:
        checked = {True: " The model passed its check.", False: " The model failed its check."}
        where = f"From now on, on this computer. {SENT}" if s.cloud_used else "On this computer."
        return where + checked.get(s.model.ok, "")
    said = "In the cloud: Claude, by Anthropic"
    if now:
        return said
    if s.key_problem is not None:
        return f"{said}. {_problem(s)}"
    where = {
        "case": "Key saved in this case, encrypted.",
        "environment": f"Key from {e(key_env_in_use())}.",
    }
    return f"{said}. {where.get(s.key_from or '', 'Key saved on this computer.')}"


def still_to_do(s: Setup) -> str:
    """What this step still needs before an audit, in the words the step itself uses. HTML."""
    if s.choice.get("chosen") is not True:
        return "Choose where the AI runs: in the cloud, or on this computer."
    return (
        f"The cloud is chosen, but it cannot run. {_problem(s)} Fix that, or choose this computer."
    )


def stated(s: Setup) -> str:
    """Who stated that this case may use the cloud, and when, on this computer's calendar."""
    by = typed(screen_records.by(str(s.choice.get("attested_by") or "")))
    return f"Stated by {by}, {e(k.day(str(s.choice.get('attested_at') or '')))}"


def _problem(s: Setup) -> str:
    """Why the cloud cannot run although it is chosen."""
    if (s.key_problem or "").startswith(NO_KEY):
        return "It needs an AI key."
    return e(first((s.key_problem or s.cloud.why.partition(", but ")[2]).rstrip(".")) + ".")


# ---------------------------------------------------------------- the card


def _card(page: Page, s: Setup) -> str:
    draft = s.draft if s.draft.get("form") == "/cloud/case" else None
    kept = draft if draft is not None else {}
    said = s.choice.get("chosen") is True
    minor = kept.get("csam") == "1" if draft is not None else s.choice.get("csam") is True
    mode = kept.get("mode", "") if draft is not None else ("fast" if s.on_cloud else "local")
    if draft is None and not said:
        mode = ""
    # a statement stands ticked for the examiner who made it, never for another one
    mine = s.on_cloud and s.choice.get("attested_by") == f"expert:{page.expert}"
    ticked = kept.get("allowed") == "1" if draft is not None else mine
    # while a job runs on the case's AI nothing here can change: the same page, to read, without
    # the form its fields go by
    of = " disabled" if s.job is not None else OF
    wrong = {kept.get("field", ""): e(kept.get("why", ""))} if draft is not None else {}
    return (
        "<section class='k-card su-step su-ai' id='cloud' aria-label='Where the AI runs'>"
        "<p>The AI proposes claims and labels records. It never decides a verdict: fixed rules "
        "do.</p>" + _why_not(s) + "<h2>First, does this apply to the case?</h2>"
        "<label class='su-tick'><input type='checkbox' id='minor' name='csam' value='1'"
        f"{' checked' if minor else ''}{of}><span>{e(CSAM_NOTE)} This case then runs only on "
        "this computer. If unsure, tick it.</span></label>"
        + _places(s, mode, of, wrong.get("mode", ""))
        + f"<p class='su-stays'>{icon('computer')}<span><b>This case stays on this computer.</b> "
        "You ticked the box above, so the cloud is not offered."
        + (f" {SENT}" if s.cloud_used else "")
        + "</span></p>"
        + _here(page, s)
        + _means()
        + _model(s, kept.get("model", ""), of, wrong.get("model", ""))
        + "<div class='su-sign' id='statement'><h2>Your statement, needed for the cloud</h2>"
        "<label class='su-tick'><input type='checkbox' name='allowed' value='1'"
        f"{' checked' if ticked else ''}{of}><span>{e(ATTESTATION)}"
        + (f"<small>{stated(s)}</small>" if s.on_cloud else "")
        + "</span></label>"
        + (k.refused(wrong["allowed"]) if "allowed" in wrong else "")
        + "</div>"
        + _key(page, s, of, wrong.get("api_key", ""), kept.get("scope") == "case")
        + _save(page, s)
        + "</section>"
    )


def _why_not(s: Setup) -> str:
    """The cloud is chosen and something other than a missing key stops it."""
    if not s.on_cloud or s.cloud.use or (s.key_problem or "").startswith(NO_KEY):
        return ""
    return k.note(
        f"<p><b>The cloud is chosen, but it cannot run.</b> {_problem(s)} Fix that, or choose "
        "this computer.</p>",
        "err",
    )


def _places(s: Setup, mode: str, of: str, wrong: str) -> str:
    """The two places, side by side: what each sends, needs and takes."""
    n = len(s.order) or EXAMPLE
    there, here = estimate(n, True), estimate(n, False)
    claims = k.count(n, "claim")
    caveat = (
        "Times are rough estimates. The cloud's was not measured on this computer."
        if here.here
        else "Times are rough estimates, not measured on this computer."
    )

    def way(value: str, cls: str, name: str, small: str, *lines: str) -> str:
        return (
            f"<label class='su-way {cls}'><input type='radio' name='mode' value='{value}'"
            f"{' checked' if mode == value else ''}{of}><b>{name}<small>{small}</small></b>"
            + "".join(f"<span class='r'>{line}</span>" for line in lines)
            + "</label>"
        )

    def how(x: str) -> str:
        return e(x.partition("; not this computer")[0])

    return (
        "<fieldset class='k-choices su-two' id='where'><legend>Where should this case's AI run?"
        "</legend>"
        + way(
            "fast",
            "cloud",
            "In the cloud: Claude, by Anthropic",
            "recommended, if the protective order and your client allow it",
            "<strong>Sends</strong> Anthropic the document's paragraphs and excerpts of the phone "
            "records, one question at a time.",
            "<strong>Needs</strong> your statement below and an AI&nbsp;key.",
            f"<strong>Takes</strong> {e(there.takes)} for {claims}.",
        )
        + way(
            "local",
            "local",
            "On this computer",
            "for every other case",
            "<strong>Sends</strong> nothing from this case.",
            "<strong>Needs</strong> a 9&nbsp;GB model file and about 13&nbsp;GB of memory.",
            f"<strong>Takes</strong> {e(here.takes)} for {claims}.",
        )
        + "</fieldset>"
        + (k.refused(wrong) if wrong else "")
        + f"<p class='su-est'>{caveat}</p><details class='su-more su-how'><summary>How these times "
        f"were estimated</summary><p>In the cloud: {how(there.how)}. On this computer: "
        f"{how(here.how)}.</p></details>"
    )


def _means() -> str:
    """The signed explanation of the cloud choice, whole, each part under what it answers."""
    said = re.split(r"(?<=\.) (?=[A-Z])", FAST_EXPLAINED)
    rows = []
    for n, (name, count) in enumerate(_EXPLAINS):
        take = said if n == len(_EXPLAINS) - 1 else said[:count]
        rows.append((name, e(" ".join(take))))
        said = said[count:]
    return (
        "<div class='su-cloudy'><h2>What the cloud means for this case</h2><p class='muted'>In "
        "these sentences, \u201cFast\u201d is the cloud choice above.</p>"
        f"{k.facts(rows)}</div>"
    )


def _model(s: Setup, asked: str, of: str, wrong: str) -> str:
    """Which Claude model the case uses: the one it has, else the recommended one."""
    has = s.choice.get("model") or s.cloud.record().get("model") or DEFAULT_MODEL
    new = model_name(DEFAULT_MODEL).removeprefix("Claude ")
    small = {
        DEFAULT_MODEL: "recommended",
        NEEDS_NO_APPROVAL: "if Anthropic has not yet approved your key's account for "
        f"{new} with zero data retention",
    }
    return (
        "<div class='su-cloudy' id='claude' role='radiogroup' aria-labelledby='claude-h'>"
        "<h2 id='claude-h'>Which Claude model?</h2>"
        + "".join(
            f"<label class='su-only'><input type='radio' name='model' value='{e(m)}'"
            f"{' checked' if m == (asked or has) else ''}{of}><span>{e(model_name(m))}"
            f"<small>{e(small.get(m, ''))}</small></span></label>"
            for m in models()
        )
        + (k.refused(wrong) if wrong else "")
        + "<p class='su-est'>A case uses one model for all its questions. If you change it after "
        "an audit has started, the next audit asks every question again.</p></div>"
    )


def _save(page: Page, s: Setup) -> str:
    """The one button: it saves the choice, the statement and the key together."""
    if s.job is not None:
        wait = f"You can change this when {e(s.wait)}."
        return f"<p class='su-foot'>{'Locked while the audit runs. ' if s.locked else ''}{wait}</p>"
    href, words, _name = s.after(S.AI)
    solid = "" if s.asks_first else " class='primary'"
    save = "Save" if s.settled else f"Save and {words}"
    return page.form(
        "/cloud/case",
        f"{on(href)}<button type='submit'{solid}>{e(save)}</button>",
        "su-go",
        back=at(S.AI),
    ).replace("<form ", "<form id='cloud-choice' ", 1)


# ---------------------------------------------------------------- the AI key


def _key(page: Page, s: Setup, of: str, wrong: str, only: bool) -> str:
    """The AI key, asked for once: where the one in use is kept, or the field for one."""
    if s.key_problem is None and s.key_from == "environment":
        return (
            f"<div class='su-cloudy'><h2>AI key</h2><div class='su-has'>{icon('key')}<p><b>From "
            f"<span class='mono'>{e(key_env_in_use())}</span></b><small>The Anthropic key in use "
            f"comes from <span class='mono'>{e(key_env_in_use())}</span>. Change or unset it "
            "there; a key saved here would not be used.</small></p></div></div>"
        )
    sealed = s.protection != "plain"
    help_ = (
        "<p class='muted'>The key Mabillon gave you, or your firm's own key if its Anthropic "
        "account has zero data retention in writing. It is never shown again.</p>"
    )
    field = (
        "<div class='su-pick'><input type='password' id='aikey' name='api_key'"
        f" placeholder='sk-ant-...' autocomplete='off'{' aria-invalid=true' if wrong else ''}"
        f"{of}></div>" + (k.refused(wrong) if wrong else "")
    )
    kept_on = "saved on this computer for every case, not encrypted, readable by your user account."
    if sealed:
        # a case that holds a key keeps the next one too, unless its examiner unticks this
        tick = " checked" if only or (not wrong and s.key_from == "case") else ""
        field += (
            f"<label class='su-only'><input type='checkbox' name='scope' value='case'{tick}{of}>"
            "<span>Keep it in this case only, encrypted with the case's key<small>Otherwise "
            f"it is {kept_on}</small></span></label>"
        )
    else:
        field += f"<p class='su-est'>It is {kept_on}</p>"
    if s.key_problem is not None:
        return (
            f"<div class='su-cloudy'><h2><label for='aikey'>AI key</label></h2>{help_}{field}</div>"
        )
    where, more = (
        (
            "Saved in this case, encrypted",
            "With the case's own key, so it can be read only while the case is unlocked.",
        )
        if s.key_from == "case"
        else (
            "Saved on this computer",
            "Not encrypted. Every case without a key of its own uses it.",
        )
    )
    gone = (
        ""
        if s.job is not None
        else page.form(
            "/cloud/key/remove",
            "<button type='submit'>Remove the saved key</button>",
            "inline",
            back=at(S.AI),
        )
    )
    return (
        f"<div class='su-cloudy'><h2>AI key</h2><div class='su-has'>{icon('key')}<p><b>{where}</b>"
        f"<small>{more}</small></p>{gone}</div>"
        f"<details class='su-more'{' open' if wrong else ''}><summary>Use another key</summary>"
        f"<label class='vh' for='aikey'>Another AI key</label>{help_}{field}</details></div>"
    )


# ---------------------------------------------------------------- the model on this computer


def _here(page: Page, s: Setup) -> str:
    """The model on this computer and its check. What failed is in view, never in a fold."""
    m = s.model
    bad = [(kind, words) for kind, words in m.lines if kind != "ok"]
    good = [words for kind, words in m.lines if kind == "ok"]
    lines = "".join(
        k.refused(e(words)) if kind == "fail" else k.limit(e(words)) for kind, words in bad
    )
    if good:
        items = "".join(f"<li>{e(words)}</li>" for words in good)
        lines += (
            f"<details class='su-more'><summary>What {'else ' if bad else ''}was checked</summary>"
            f"<ul>{items}</ul></details>"
        )
    check = (
        ""
        if m.off or s.job is not None
        else page.form(
            "/model/check",
            f"<button type='submit'>Check the model {'again' if m.lines else 'now'}</button>",
            "su-check",
            back=at(S.AI),
        )
    )
    return (
        f"<div class='su-local' id='local-model'><h2>The model on this computer</h2><p>{e(m.note)}"
        f"</p>{lines}{check}</div>"
    )


def _checking(s: Setup) -> Shown:
    """The check at work: it can read a 9 GB file, and the page counts it."""
    done, total = (s.job.hashed if s.job is not None else None) or (0, 0)
    share = done * 100 // total if total else 0
    bar = (
        f"<progress class='su-bar' max='100' value='{share}' aria-label='Model file read'>{share}%"
        "</progress>"
        if total
        else ""
    )
    at_ = f"{share}% of the model file read" if total else "Looking for the model"
    return Shown(
        "checking the model on this computer",
        "<section class='k-card su-step' aria-label='Where the AI runs'><p>Mabillon reads the "
        "whole model file once, to be sure it is the one it was tested with.</p>"
        f"{bar}<p class='su-at'><b>{at_}</b><span class='muted'>This page updates itself.</span>"
        "</p><p class='su-foot'>Until it is done, you cannot add a file, propose claims or start "
        "the audit.</p></section>",
        waits=True,
    )
