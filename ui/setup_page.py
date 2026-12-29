"""Set up and run (/setup): the five steps from a new case to an audit.

A case that is being set up shows one step at a time. At the left stand all five, each with the
one fact it holds and the limits its files keep in view; at the right the open step, and under it
the case's own file (encryption, keys, backup). The step the case needs next opens by itself, and
the address opens any other (?open=files). A case that is audited shows the five as rows, with
what to run again after a change.

Each step is a module: ui/setup_files.py, setup_ai.py, setup_claims.py, setup_phones.py and
setup_run.py. What they read of the case, and its file, is in ui/setup_case.py."""

from __future__ import annotations

import sqlite3

from core import pipeline
from core.enrich.local_time import parse_utc
from core.report.fmt import e, q, typed
from ui import parts as k
from ui import (
    setup_ai,
    setup_claims,
    setup_files,
    setup_phones,
    setup_run,
    zone_question,
)
from ui import standing as S
from ui.icons import icon
from ui.pages import (
    VERDICT_GROUPS,
    Page,
    _group_icon,
    _support_mark,
    _verdict_group,
)
from ui.records import UNREAD
from ui.setup_case import (
    OPEN,
    Setup,
    Shown,
    at,
    case_file,
    estimate,
    first,
    recovery,
    were_added,
)

FIVE = tuple(OPEN)
REFRESH = 10  # seconds between two looks at a job at work


def setup_page(conn: sqlite3.Connection, page: Page, s: Setup) -> str:
    if s.shown or not s.audited:
        body, waits = _steps(conn, page, s)
    else:
        body, waits = _audited(conn, page, s), False
    # a key to write down must not vanish mid-copy, nor a name half typed
    if not waits or s.asks_first:
        return page.wrap("Set up and run", body)
    page.notice = ""  # the open step says what is at work, and how far it is
    drawn = page.wrap("Set up and run", body, refresh=REFRESH)
    # the address it was asked for, without the fragment a form came back with, so the page does
    # not jump back to that place each time
    here = f"content='{REFRESH};url={e(at(s.shown) if s.open else '/setup')}'"
    return drawn.replace(f"content='{REFRESH}'", here, 1)


# ---------------------------------------------------------------- one step at a time


def _step(conn: sqlite3.Connection, page: Page, s: Setup, step: int) -> Shown:
    if step == S.FILES:
        return setup_files.step(page, conn, s)
    if step == S.AI:
        return setup_ai.step(page, s)
    if step == S.CLAIMS:
        return setup_claims.step(page, conn, s)
    if step == S.PHONES:
        return setup_phones.step(page, conn, s)
    return setup_run.step(page, conn, s)


def _steps(conn: sqlite3.Connection, page: Page, s: Setup) -> tuple[str, bool]:
    """The page with one step open, and whether a job is at work in it."""
    now = s.shown
    opened = _step(conn, page, s, now) if now else None
    name = _name(page)
    # what comes before every step: the examiner's name, then a new case's recovery key
    if name:
        says, act = "Before anything else: enter your name", ""
    elif s.recovery_key is not None:
        todo = next((n for n in FIVE if not s.done(n)), 0)
        says = (f"Before step {todo}: write down" if todo else "Write down") + " the recovery key"
        act = ""
    elif opened is not None:
        says, act = f"Step {now} of {len(FIVE)}: {opened.says}", opened.act
    else:
        says, act = "", ""
    count = opened.count if opened is not None and not name and s.recovery_key is None else ""
    if count:
        says += f" <small class='su-count'>{count}</small>"
    head = k.head(
        "Set up and run",
        "Five steps to an audit, each saved as you go.",
        k.state(says, act, you=True),
        back=k.back("/setup", "All five steps") if s.audited else "",
    )
    waits = opened is not None and opened.waits
    # the open step's id sits on the page itself, so a link to it lands on the page's top
    root = OPEN[now] if now else "recovery"
    return (
        f"<section class='pg-setup' id='{root}'>{head}{_dots(s, now)}<div class='su-cols'>"
        f"<div class='su-side'>{_side(conn, s, now)}{_stated(s, now)}</div>"
        f"<div class='su-do'>{name}{recovery(page, s)}{opened.body if opened else ''}</div>"
        f"{case_file(page, s, still=waits and not s.asks_first)}</div></section>",
        waits,
    )


def _name(page: Page) -> str:
    """Every step records something under the examiner's name, so it is asked for first."""
    if page.expert:
        return ""
    return (
        "<section class='k-next su-key' id='name'><h2>Enter your name</h2><p>Your name goes with "
        "every decision you make.</p>"
        + page.form(
            "/expert",
            "<div class='row'><input type='text' name='name' required maxlength='60' "
            "placeholder='Your name' aria-label='Your name'> "
            "<button type='submit' class='primary'>Continue</button></div>",
            "box nameform",
            "/setup",
        )
        + "</section>"
    )


def _mark(s: Setup, step: int, now: int) -> str:
    """The step's mark: filled for the open one, a check for one that is done."""
    if step == now:
        return k.mark(step, "now")
    if s.done(step):
        return f"<span class='k-mark done'>{icon('check')}</span>"
    return k.mark(step)


def _dots(s: Setup, now: int) -> str:
    """On a phone, the five marks over the open step, and the way down to all of them."""
    links = "".join(
        f"<a href='{e(at(n))}'{" aria-current='step'" if n == now else ''} aria-label='Step {n}: "
        f"{e(S.STEPS[n])}{', done' if n != now and s.done(n) else ''}'>{_mark(s, n, now)}</a>"
        for n in FIVE
    )
    return (
        f"<nav class='su-dots' aria-label='Steps'>{links}<a class='all' href='#steps'>All steps "
        f"{icon('arrow-down')}</a></nav>"
    )


def _side(conn: sqlite3.Connection, s: Setup, now: int) -> str:
    """The five steps, each with its fact. The files' limits stand here while another is open."""
    held = S.held(conn)
    facts = {
        S.FILES: e(setup_files.held_words(held)),
        S.AI: setup_ai.fact(s, now == S.AI),
        S.CLAIMS: e(setup_claims.fact(conn, s, now == S.CLAIMS)),
        S.PHONES: setup_phones.fact(conn),
        S.AUDIT: e(setup_run.fact(conn, s, now == S.AUDIT)),
    }
    # what a step's facts cannot show, or only rest on, stands by it while another step is open
    beside = {
        S.FILES: setup_files.limits(conn, held),
        S.CLAIMS: [("info", said) for said in setup_claims.missed(s)],
        S.PHONES: [("info", "Your stipulation, not a finding")] if setup_phones.users(conn) else [],
    }
    rows = []
    for n in FIVE:
        done = n != now and s.done(n)
        limits = _limits(beside.get(n, [])) if n != now else ""
        if n == S.FILES and n != now and s.zones:
            limits += _yours(f"No answer yet about {zone_question.whose(s.zones)}")
        # the open step's id is the page's own (setup_page)
        named = " aria-current='step'" if n == now else f" id='{OPEN[n]}'"
        rows.append(
            f"<li{named}>{_mark(s, n, now)}<div><a href='{e(at(n))}'>"
            f"{'<span class=vh>Done: </span>' if done else ''}{e(S.STEPS[n])}</a>"
            f"<small>{facts[n]}</small>{limits}</div></li>"
        )
    return (
        "<nav aria-label='The five steps' id='steps'>"
        f"<ol class='su-steps'>{''.join(rows)}</ol></nav>"
    )


def _limits(each: list[tuple[str, str]], more: str = "") -> str:
    return "".join(
        f"<p class='su-lim'>{icon(mark)}<span>{words}{more if mark == 'info' else ''}</span></p>"
        for mark, words in each
    )


def _stated(s: Setup, now: int) -> str:
    """What the examiner stated about the case and AI, dated, beside every step but its own."""
    if now == S.AI or s.choice.get("chosen") is not True:
        return ""
    if s.on_cloud:
        title, said = "Your statement on AI", f"<h3>{icon('check')}{setup_ai.stated(s)}</h3>"
    elif s.choice.get("csam") is True:
        title = "This case stays on this computer"
        said = (
            "<p>You said it concerns sexual material or conduct involving a minor, or someone "
            "presented as a minor. The cloud is not offered.</p>"
        )
    else:
        return ""
    return (
        f"<section class='su-say' aria-labelledby='say'><h2 id='say'>{title}</h2>{said}"
        f"<p><a href='{e(at(S.AI))}'>Read it in full, or change it, in step 2</a></p></section>"
    )


# ---------------------------------------------------------------- an audited case


def _audited(conn: sqlite3.Connection, page: Page, s: Setup) -> str:
    """The five steps as rows, what to run after a change, and the case's file."""
    st = S.standing(conn, s.ready)
    held = S.held(conn)
    name = _name(page)
    waits = True
    if name:
        says, act = "Before anything else: enter your name", ""
    elif s.recovery_key is not None:
        says, act = "Write down the recovery key", ""
    else:
        says, act = _stands(page, s, st)
        waits = st.next_step != S.SAVE
    rows = "".join(
        (
            _files_row(conn, s, held, st),
            _ai_row(s, st),
            _claims_row(s, st),
            _phones_row(conn, s),
            _audit_row(conn, s, st),
        )
    )
    return (
        "<section class='pg-setup su-all-done'>"
        + k.head(
            "Set up and run",
            "Everything this audit rests on, in five steps. Open a step to change it.",
            k.state(says, act, you=waits),
        )
        + name
        + recovery(page, s)
        + f"<ol class='k-steps su-rows'>{rows}</ol>"
        + _after_a_change(page, s, st)
        + case_file(page, s)
        + "</section>"
    )


def _stands(page: Page, s: Setup, st: S.Standing) -> tuple[str, str]:
    """What the audited case needs now, and the button that does it."""
    now = st.next_step
    says = "This case is audited. "
    if not st.states:
        return f"{says}Every claim was removed", k.button(at(S.CLAIMS), "Go to the claims", True)
    if now == S.AUDIT and st.zones:  # one more audit alone would hold the same results again
        since = f"{first(were_added(s.late))} since. " if s.late else ""
        return f"{says}{since}{st.zones_wait}", k.button(S.ZONES, zone_question.go(st.zones), True)
    if n := _proposed(st):  # no audit can start before they are decided
        return (
            f"{says}{k.count(n, 'proposed claim')} {'needs' if n == 1 else 'need'} your decision",
            k.button(at(S.CLAIMS), "Go to the claims", True),
        )
    if s.late:  # whatever is decided now, the verdicts wait for an audit that searches them
        return (
            f"{says}{first(were_added(s.late))} since",
            k.button(_run_again(s), "Run the full audit again", True),
        )
    if now == S.REVIEW and st.next_claim is not None:
        n = len(st.waiting)
        return (
            f"{says}{k.count(n, 'claim')} {'needs' if n == 1 else 'need'} you",
            k.button(S.claim_href(st.next_claim), "Review the next claim", True),
        )
    if now == S.RERUN:
        return f"{says}The verdicts are out of date", _rerun(page, True)
    if now == S.CONFIRM and st.next_claim is not None:
        n = len(st.to_confirm)
        return (
            f"{says}{k.count(n, 'verdict')} {'waits' if n == 1 else 'wait'} for you to confirm "
            f"{'it' if n == 1 else 'them'}",
            k.button(S.claim_href(st.next_claim), "Confirm the next verdict", True),
        )
    if now == S.AUDIT:
        n = len(st.states) - len(st.judged)
        what = (
            f"{k.count(n, 'claim')} {'has' if n == 1 else 'have'} no verdict yet"
            if n
            else "The verdicts need a new audit"
        )
        return says + what, k.button(_run_again(s), "Run the full audit again", True)
    return f"{says}Every verdict is confirmed", k.button("/report", "Go to the report", True)


def _proposed(st: S.Standing) -> int:
    """The claims of an audited case that nobody has accepted, reworded or removed yet."""
    return sum(1 for x in st.states if x.claim.status.value == "proposed")


def _rerun(page: Page, solid: bool) -> str:
    """The rules, run again over what was decided since. No AI runs."""
    return page.form(
        "/redecide",
        f"<button type='submit'{" class='primary'" if solid else ''}>Re-run verdicts</button>",
        "inline",
        back="/setup",
    )


def _run_again(s: Setup) -> str:
    """A second audit starts at its own step, or where the AI runs when nobody has said yet."""
    return at(S.AUDIT if s.choice.get("chosen") is True else S.AI)


def _row(step: int, done: bool, body: str, go: str, href: str = "") -> str:
    """One step of an audited case: the whole row opens it."""
    mark = f"<span class='k-mark done'>{icon('check')}</span>" if done else k.mark(step)
    word = "<span class='vh'>Done: </span>" if done else ""
    return (
        f"<li id='{OPEN[step]}'>{mark}<b><a href='{e(href or at(step))}'>{word}{e(S.STEPS[step])}"
        f"</a></b><div class='f'>{body}</div><span class='go'>{go}{icon('right')}</span></li>"
    )


def _files_row(conn: sqlite3.Connection, s: Setup, held: S.Held, st: S.Standing) -> str:
    n = sum(s.records.values())
    docs, reports = len(held.documents), held.reports
    said = (
        f"{k.count(docs, 'government document')}, {k.count(reports, 'phone report')}, "
        f"{k.count(n, 'record')}"
    )
    ask = (
        " <a class='su-up' href='/request-letter'>Ask for the full "
        f"{'extraction' if held.curated == 1 else 'extractions'}</a>"
        if held.curated
        else ""
    )
    limits = _limits(setup_files.limits(conn, held, whole=True), ask)
    late = ""
    if s.late:
        them = "it" if len(s.late) == 1 else "them"
        late = _yours(f"{first(were_added(s.late))} after the audit, so no verdict rests on {them}")
    if st.zones:
        late += _yours(st.zones_wait)
    body = f"<p class='d'>{said}</p>{limits}{late}"
    return _row(S.FILES, s.done(S.FILES) and not st.zones, body, "Answer" if st.zones else "Change")


def _yours(said: str) -> str:
    """What a step of an audited case still wants from the examiner."""
    return f"<p class='su-you'>{icon('ring')}<span>{said}</span></p>"


def _ai_row(s: Setup, st: S.Standing) -> str:
    demo = (
        " No model ran in this demo: its labels are scripted."
        if pipeline.scripted_demo(st.run)
        else ""
    )
    if s.choice.get("chosen") is not True:
        return _row(
            S.AI,
            False,
            "<p class='d'>Not chosen yet, so no cloud AI is used</p><p>Choose before you propose "
            f"claims or run the audit again.{demo}</p>",
            "Choose",
        )
    if s.on_cloud:
        more = setup_ai.stated(s)
    elif s.choice.get("csam") is True:
        more = "You said the case concerns a minor, so the cloud is not offered"
    else:
        more = e(s.model.note).rstrip(".")
    return _row(
        S.AI,
        s.done(S.AI),
        f"<p class='d'>{setup_ai.fact(s, False).rstrip('.')}</p><p>{more}.{demo}</p>",
        "Change",
    )


def _claims_row(s: Setup, st: S.Standing) -> str:
    n, new = len(st.states), len(st.states) - len(st.judged)
    if not n:
        return _row(
            S.CLAIMS,
            False,
            "<p class='d'>No claim is left to audit</p><p>Every one was removed. Put one back, or "
            "add one yourself.</p>",
            "Change",
        )
    changed = [x for x in st.judged if x.edited_after_run]
    # a claim changed both ways counts in both
    reworded = sum(x.text_changed for x in changed)
    retyped = sum(x.type_changed for x in changed)
    said = k.count(n, "claim")
    said += f", {new:,} not audited yet" if new else ""
    said += f", {reworded:,} reworded since the audit" if reworded else ""
    its = "its" if retyped == 1 else "their"
    said += f", {retyped:,} with {its} type set back since the audit" if retyped else ""
    if not new and not changed:
        said += ", in the last audit" if n == 1 else ", all in the last audit"
    by = {g: [x for x in st.states if _verdict_group(x) == g] for g, _ in VERDICT_GROUPS}
    tally = "".join(
        f"<span class='t-{g}{_support_mark(list(st.states)) if g == 'sup' else ''}'>"
        f"<span class='m'>{icon(_group_icon(g, rows))}</span>{len(rows):,} {e(name)}</span>"
        for g, name in VERDICT_GROUPS
        if (rows := by[g])
    )
    yours = setup_claims.missed(s)
    if waits := _proposed(st):
        need = "needs" if waits == 1 else "need"
        yours.insert(0, f"{k.count(waits, 'proposed claim')} still {need} your decision")
    body = f"<p class='d'>{said}</p><p class='su-tally'>{tally}</p>{''.join(map(_yours, yours))}"
    return _row(S.CLAIMS, not yours, body, "Change")


def _phones_row(conn: sqlite3.Connection, s: Setup) -> str:
    each = setup_phones.phones(conn)
    said = "".join(
        f"<p class='d'>{typed(p.person)} used the {p.title}</p>"
        if p.used
        else f"<p class='d'>No user stated for the {p.title}</p>"
        for p in each
    )
    by = list(dict.fromkeys(setup_phones.stated_by(p) for p in each if p.used))
    if by:
        said += (
            f"<p>Stipulated by {k.listed(by)}, not a finding. Every report lists it as a "
            "limitation.</p>"
        )
    if names := setup_phones.others(conn):
        one = len(names) == 1
        said += _yours(
            f"<b>{k.count(len(names), 'name')} in the claims {'has' if one else 'have'} no person "
            f"yet:</b> {_in_paragraphs(conn, names)}. <a class='su-up' href='/identities'>Say who "
            f"{'this is' if one else 'they are'}</a>"
        )
    return _row(S.PHONES, s.done(S.PHONES), said, "Change")


def _in_paragraphs(conn: sqlite3.Connection, names: list[setup_phones.UnplacedName]) -> str:
    """ "ALEXANDER SOKOLOV, in paragraph 14": the first few names, and where the document writes
    them."""
    labels = {
        cid: str(label or f"#{no}")
        for cid, label, no in conn.execute(
            "SELECT c.id, p.label, p.para_no FROM claims c JOIN govdoc_paragraphs p"
            " ON p.id = c.paragraph_id ORDER BY p.page, p.para_no"
        )
    }

    def where(n: setup_phones.UnplacedName) -> str:
        ids = set(n.claim_ids)
        at_ = list(dict.fromkeys(label for cid, label in labels.items() if cid in ids))
        few = at_[: setup_phones.SHOWN_CLAIMS]
        more = [f"{len(at_) - len(few):,} more"] if len(at_) > len(few) else []
        return f"paragraph{'s' if len(at_) > 1 else ''} {e(k.listed([*few, *more]))}"

    shown = names[: setup_phones.NAMES]
    said = [f"<b>{q(n.name)}</b>, in {where(n)}" for n in shown]
    if len(names) > len(shown):
        said.append(f"{len(names) - len(shown):,} more")
    return "; ".join(said)


def _audit_row(conn: sqlite3.Connection, s: Setup, st: S.Standing) -> str:
    """When the case was audited, on this computer's clock and in UTC, and whether the verdicts
    hold everything decided and added since."""
    began, again = S.audited_at(conn, st.run)
    current = not (st.stale or st.overtaken)
    answers = "answer" if len(st.zones) == 1 else "answers"
    but = f", except for the results that wait for your {answers}" if st.zones and current else ""
    if again:
        now = "and up to date" if current else "now out of date"
        said = f"Verdicts updated {_later(began, again)}, {now}{but}."
    else:
        said = f"The verdicts are {'up to date' if current else 'out of date'}{but}."
    return _row(
        S.AUDIT,
        not st.again,
        f"<p class='d'>Audited {e(k.clock(began))}</p><p>{e(k.utc(began))}. {said}</p>",
        "See it",
        "/run",
    )


def _later(first: str, again: str) -> str:
    """When the rules last ran, next to the audit's own time: so many seconds or minutes later
    within an hour of it, else the time itself."""
    try:
        past = int((parse_utc(again) - parse_utc(first)).total_seconds())
    except UNREAD:
        past = -1
    if 0 <= past < 60:
        return f"{k.count(past, 'second')} later"
    if 0 <= past < 3600:
        return f"{k.count(past // 60, 'minute')} later"
    return f"{e(k.clock(again))} ({e(k.utc(again))})"


def _after_a_change(page: Page, s: Setup, st: S.Standing) -> str:
    """What to run after which change: the rules alone, or the whole audit."""
    n = len(st.states)
    chosen = s.choice.get("chosen") is True
    there, here = estimate(n, True), estimate(n, False)
    if chosen:
        mine = there if s.on_cloud else here
        takes = mine.takes + ("" if mine.here else ". Not measured on this computer")
    elif here.here:
        takes = (
            f"{there.takes} in the cloud, not measured on this computer; {here.takes} on this "
            "computer"
        )
    else:
        takes = (
            f"{there.takes} in the cloud, {here.takes} on this computer. Not measured on this "
            "computer"
        )
    current = (
        "Only a full audit brings them up to date"
        if st.overtaken
        else _rerun(page, False)
        if st.stale
        else "Up to date now"
    )
    rough = f" <small>Rough estimate for {k.count(n, 'claim')}: {e(takes)}.</small>" if n else ""
    asks = "" if chosen else "<small>Asks first where the AI runs</small>"
    return (
        "<section class='su-again' aria-labelledby='ag'><h2 id='ag'>Changed something since the "
        "audit?</h2><div class='k-list'><div class='su-ch'><p><b>A decision on a record, or who "
        "used a phone</b></p><p>Re-run verdicts, on <a href='/claims'>Claims</a>. Rules only, no "
        f"AI runs.</p><div class='r'>{current}</div></div><div class='su-ch'><p><b>A file, a "
        "claim, a name, a time zone or an event</b></p><p>Run the full audit again. Every claim "
        f"goes through the AI again. Your decisions are kept.{rough}</p><div class='r'>"
        f"{k.button(_run_again(s), 'Run the full audit again')}{asks}</div></div></div></section>"
    )
