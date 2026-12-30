"""Server-rendered pages of the expert review screen. Pure functions of the case database.

No JavaScript, no external fonts, styles or images: every page is one HTML document with an
inline style block (the look is in ui/theme.py; its fonts are vendored and served locally).
Cited text (government document, claim text, evidence quotes, record text) goes through q()
so the forbidden-word check can tell it from the tool's own words.

Every form carries the server's per-session token. Labels come from core/review/status.py, the
same module the report uses, so the screen and the report never disagree. An AI-accepted item
shows its tier as ai_reviewed with "AI-reviewed, not confirmed"; only an expert's acceptance
shows as confirmed.
"""

from __future__ import annotations

import json
import re
import sqlite3
from collections import Counter
from collections.abc import Collection, Iterable
from urllib.parse import quote as urlquote

from core import pipeline
from core.audit import case_events, challenge, near_miss, testability, zone_hold
from core.audit.context import ContextLine, build_context
from core.claims.left_out import (
    Alone,
    LeftOut,
    Proposals,
    Retyped,
    left_out,
    retyped,
    why_alone,
)
from core.claims.pointers import Dates, Pointer, pointers
from core.claims.propose import load_paragraphs
from core.contracts import (
    Assumption,
    AssumptionKind,
    CheckOutcome,
    Claim,
    ClaimType,
    EvidenceItem,
    EvidenceStatus,
    ProvenanceTier,
    Stance,
    StipulationStatus,
    Verdict,
    VerdictDecision,
    display_tier,
)
from core.enrich.records import KIND_BY_PREFIX
from core.hypotheses import explain
from core.ingest import coverage as import_coverage
from core.ingest import forwarded, tested
from core.report import why
from core.report.fmt import e, q, typed, value
from core.report.html import (
    COVERAGE,
    EXTRACTION,
    SOURCE_KIND,
    STANCE_LABEL,
    ai_reason,
    audit_log_summary,
    build_label,
    claim_format_notices,
    format_notice,
    forwarded_warning,
    item_note,
    labelled_by,
    mixed_app_note,
    quote_check_label,
    rationale_html,
    record_line,
    review_label,
    said,
    sources,
    stand_in_banner,
)
from core.report.hypotheses import alternatives_html
from core.report.names import Names, plain_ids
from core.report.paired import claim_line
from core.report.selection import anchor as selection_anchor
from core.report.selection import claim_note, direction_words, sender_words, shows_side
from core.review import activity, device_names
from core.review import flags as F
from core.review import withheld as W
from core.review.activity import VIEW
from core.review.status import (
    AGAINST,
    AGENT_STEP,
    CONTRADICTION_FOUND,
    GAP_TOPICS,
    NOT_TESTED,
    OWNER_ONLY,
    STALE,
    SUPPORTED_CHECKED,
    SUPPORTED_EXPERT,
    ClaimState,
    _agent,
    _where,
    agent_fail_step,
    case_holdings,
    claim_name,
    claim_sort_key,
    claim_state,
    claim_states,
    queue,
    signoff,
)
from core.selection.audit import selection_audit
from core.selection.paired import paired_check
from core.zones import ZONE_CHANGED, given_zones, recorded_spans, set_aside_zones
from ui import log_words
from ui import records as screen_records
from ui.css import PAGE_CSS
from ui.icons import icon
from ui.theme import FONT_CSS, MARK, THEME_CSS

CONTEXT_WINDOW = 10  # messages either side: about 20 messages of context


def link(path: str, **params: str) -> str:
    if not params:
        return path
    return path + "?" + "&".join(f"{k}={urlquote(v, safe='')}" for k, v in params.items())


# Enter in a text box, on a choice or on a tick box presses its form's first submit button, so
# Enter in a decision's reason box used to press Accept. This button comes first and takes the
# Enter. Its method, "dialog", closes the dialog a form is in; no form here is in one, so nothing
# is sent and what was typed stays (HTML standard, form submission). It is enabled and drawn
# (.vh, ui/theme.py): a browser may pass over a disabled button, or one that is not drawn, and
# press the next one, which decides.
NO_ENTER = (
    "<button type='submit' class='vh' formmethod='dialog' formnovalidate tabindex='-1'"
    " aria-hidden='true'></button>"
)
# The forms Enter still sends: each has one button, and none records anything about the evidence.
ENTER_SENDS = frozenset({"/expert", "/case/open", "/case/new", "/cloud/key", "/timeline/settings"})


class Page:
    """Shared page furniture: token for forms, the reviewing expert, a flash message, the open
    case's name, and a line about background work (an audit or claim proposal running)."""

    def __init__(
        self,
        token: str,
        expert: str | None,
        flash: tuple[str, bool] | None = None,
        case_name: str | None = None,
        notice: str = "",
        busy: bool = False,
        many_cases: bool = False,
        path: str = "",
        cloud: bool = False,
        case_key: str = "",
        stand_in: str = "",
        account: bool = False,
        changed: frozenset[str] = frozenset(),
    ):
        self.token = token
        # claims whose verdict the re-run just before this page changed: their rows are marked
        # once (ui/theme.py, .changed)
        self.changed = changed
        self.account = account  # sign-in is on: the header links the Account page
        self.case_key = case_key  # names the open case in every form, so a stale tab's post
        # for another case is refused (ui/app.py, App._stale_case)
        self.expert = expert
        self.flash = flash
        self.case_name = case_name
        self.notice = notice  # HTML from the app, shown on every page while a job runs
        self.busy = busy  # an audit is running: no re-run of the verdicts
        self.many_cases = many_cases  # the screen was started on a cases folder
        self.path = path  # the page's own path, to mark its tab
        self.cloud = cloud  # the open case runs its model steps on the cloud model
        # the folded demo or test-run banner (stand_in_note), on every page of the case
        self.stand_in = stand_in

    def form(
        self, action: str, body: str, cls: str = "box", back: str = "", anchor: str = ""
    ) -> str:
        """anchor: the id of the element to come back to after the post, so a click does not
        land the expert at the top of a long page. The Enter key sends only the forms in
        ENTER_SENDS; every other form opens with NO_ENTER."""
        if back and anchor:
            back = f"{back}#{urlquote(anchor, safe='')}"
        return (
            f'<form method="post" action="{e(action)}" class="{cls}">'
            + ("" if action in ENTER_SENDS else NO_ENTER)
            + f'<input type="hidden" name="token" value="{e(self.token)}">'
            + self.case_field()
            + (f'<input type="hidden" name="next" value="{e(back)}">' if back else "")
            + body
            + "</form>"
        )

    def case_field(self) -> str:
        """The hidden field naming the case this page was drawn for, or nothing with no case."""
        if not self.case_key:
            return ""
        return f'<input type="hidden" name="for_case" value="{e(self.case_key)}">'

    def wrap(
        self,
        title: str,
        body: str,
        banner: str = "",
        refresh: int | None = None,
        wide: bool = False,
    ) -> str:
        who = (
            "<span class='who' title='Your name goes with every decision'>"
            f"{icon('user')}{typed(self.expert)}</span>"
            if self.expert
            else f"<a class='who' href='/'>{icon('user')}Enter your name</a>"
        )
        flash = ""
        if self.flash:
            msg, err = self.flash
            # A toast: the page may open part-way down, at the item acted on.
            flash = f'<div class="flash toast{" err" if err else ""}" role="status">{e(msg)}</div>'
        meta = f"<meta http-equiv='refresh' content='{int(refresh)}'>" if refresh else ""
        groups = TAB_GROUPS if self.case_name is not None else []
        if self.many_cases and self.case_name is None:
            groups = [[("/cases", "Cases")]]
        case = ""
        if self.case_name is not None:  # the case's name; with a cases folder, a way back to it
            tag, href = (
                ("a", " href='/cases' title='All cases'") if self.many_cases else ("div", "")
            )
            on = " on" if self.path == "/cases" else ""
            case = f"<{tag} class='casename{on}'{href}>{q(self.case_name)}</{tag}>"
        notice = f"<div class='flash'>{self.notice}</div>" if self.notice else ""
        return (
            "<!doctype html><html lang='en'><head><meta charset='utf-8'>"
            f"<meta name='viewport' content='width=device-width, initial-scale=1'>{meta}"
            f"<title>{e(title)} · Mabillon</title>"
            f"<style>{FONT_CSS}{THEME_CSS}{PAGE_CSS}</style>"
            "</head><body>"
            "<header class='top'><div class='bar'>"
            f"<a class='brand' href='{'/' if self.case_name is not None else '/cases'}'>"
            f"{MARK}<span>Mabillon</span></a>{case}"
            f"<nav class='tabs' aria-label='Case'>{_nav(groups, _tab(self.path))}</nav>"
            "<div class='right'>"
            + (
                "<a class='pill' href='/setup?open=model#cloud' title='One question at a time "
                "goes to Anthropic'>Fast: Opus</a>"
                if self.cloud
                else "<span class='pill' title='Every model step runs on this computer'>"
                "On this computer</span>"
            )
            + who
            + (
                f"<a href='/account' class='help{' on' if self.path == '/account' else ''}'>"
                "Account</a>"
                if self.account
                else ""
            )
            + f"<a href='/help' class='help{' on' if self.path == '/help' else ''}'>Help</a>"
            "</div></div></header>"
            f"<main{' class=wide' if wide else ''}>"
            f"{notice}{flash}{self.stand_in}{banner}{body}</main>"
            "</body></html>"
        )


# the top tabs in three groups: the review itself and what it hands over (the report, the
# request letter), tools to look closer, and the case's set-up
TAB_GROUPS = [
    [
        ("/", "Case"),
        ("/claims", "Claims"),
        ("/report", "Report"),
        ("/request-letter", "Request letter"),
    ],
    [
        ("/identities", "Identities"),
        ("/exhibits", "Exhibits"),
        ("/selection", "Selection"),
        ("/timeline", "Timeline"),
        ("/gaps", "Gaps"),
    ],
    [
        ("/setup", "Set up and run"),
        ("/log", "Audit log"),
        ("/activity", "Activity"),
    ],
    [("/cases", "All cases")],  # switching case is the most common move between sessions
]
# the pages on the top bar itself; every page, these included, is under More
PRIMARY_TABS = ("/claims", "/report", "/setup")


def _tab(path: str) -> str:
    """The tab a page sits under: a claim and its evidence under the queue."""
    if path in ("/claim", "/evidence", "/claim/new"):
        return "/claims"
    if path in ("/exhibit", "/exhibit/match"):
        return "/exhibits"
    if path == "/selection/context":
        return "/selection"
    if path == "/run":
        return "/setup"
    return path


def _on(yes: bool) -> str:
    """The open page's link: lit, and named as the current page for a screen reader."""
    return " class=on aria-current=page" if yes else ""


def _nav(groups: list[list[tuple[str, str]]], current: str) -> str:
    """The top bar's page links. The pages used most (PRIMARY_TABS) sit on the bar; More holds
    every page of the case, in its groups, so nothing is reachable only from the bar. More is a
    <details> element: it opens with no script and from the keyboard, and the Mac window's
    WebKit, which may not know the popover attribute, never shows it open by mistake.

    The stylesheet (ui/theme.py) shows each page once: on a wide window the menu leaves out the
    bar's own links (class pri); on a narrow one the bar keeps only More, and the menu shows them
    all. More's button names the open page when that page is in the menu only (class on), and
    on a narrow window when it is one of the bar's (class here)."""
    tabs = [tab for group in groups for tab in group]
    if len(tabs) < 2:  # no case is open: at most the one link to the cases
        return "".join(
            f"<a href='{href}'{_on(current == href)}>{label}</a>" for href, label in tabs
        )
    bar = "".join(
        f"<a href='{href}'{_on(current == href)}>{label}</a>"
        for href, label in tabs
        if href in PRIMARY_TABS
    )

    def item(href: str, label: str) -> str:
        cls = [c for c, yes in (("pri", href in PRIMARY_TABS), ("on", current == href)) if yes]
        attr = (
            "" if not cls else f" class={cls[0]}" if len(cls) == 1 else f" class='{' '.join(cls)}'"
        )
        # the open page is named once for a screen reader: on the bar when it is one of the
        # bar's links, else here in the menu
        cur = " aria-current=page" if current == href and href not in PRIMARY_TABS else ""
        return f"<a href='{href}'{attr}{cur}>{label}</a>"

    menu = "<span class='sep' aria-hidden='true'></span>".join(
        "".join(item(href, label) for href, label in group) for group in groups
    )
    here = next((label for href, label in tabs if href == current), "")
    state = "" if not here else " class=here" if current in PRIMARY_TABS else " class=on"
    return (
        f"{bar}<details class='navmore'><summary{state}><span class='lbl'>More</span>"
        + (f"<span class='cur'>{here}</span>" if here else "")
        + f"{icon('down')}</summary><div class='navmenu'>{menu}</div></details>"
    )


# ---------------------------------------------------------------- banners


def run_banner(conn: sqlite3.Connection, page: Page, back: str) -> str:
    run = pipeline.view_run(conn)
    if run is None:
        return (
            "<div class='banner'><strong>No audit has run on this case.</strong> "
            "<a href='/setup'>Set up and run the audit</a>.</div>"
        )
    out = []
    if run.get("partial"):
        out.append(partial_banner(conn, run))
    # a stand-in run's banner (demo or test run) is on every page: Page.stand_in
    later = conn.execute(
        "SELECT COUNT(*) FROM evidence_reviews WHERE reviewer_kind = 'expert'"
        " AND decided_at_utc > ?",
        (run["started_at_utc"],),
    ).fetchone()[0]
    stips = conn.execute(
        "SELECT COUNT(*) FROM stipulations WHERE decided_at_utc > ?", (run["started_at_utc"],)
    ).fetchone()[0]
    # a confirmed failed check, or a rejection that undoes one, the claim page marks stale
    answered = _agent(conn, run)
    agent, near = len(answered.confirmed_after), len(answered.near_after)
    if (later or stips or agent or near) and not run.get("partial") and not page.busy:
        what = []
        if later:
            what.append(f"{later} evidence decision{'' if later == 1 else 's'}")
        if stips:
            what.append(f"{stips} stipulation change{'' if stips == 1 else 's'}")
        if agent:
            what.append(f"a failed-check decision on {agent} claim{'' if agent == 1 else 's'}")
        if near:
            what.append(f"an answer on a near miss on {near} claim{'' if near == 1 else 's'}")
        primary = " class='primary'" if page.expert else ""
        out.append(
            "<div class='banner'><strong>Verdicts are out of date.</strong> You made "
            f"{' and '.join(what)} after the last verdict run. Re-run the verdicts to apply them. "
            "This runs the verdict rules only; no model is called."
            + page.form(
                "/redecide",
                # without a name the re-run is refused, so the name form's button leads
                f"<button type='submit'{primary}>Re-run verdicts</button>",
                "",
                back,
                "verdict" if back.startswith("/claim?") else "audit" if back == "/" else "",
            )
            + "</div>"
        )
    return "".join(out)


def stand_in_note(conn: sqlite3.Connection) -> str:
    """The demo's or a test run's banner, folded to its first sentence, for every page of the
    case (Page.stand_in), so no page shows scripted decisions without saying so."""
    run = pipeline.view_run(conn)
    if run is None or not run.get("fake"):
        return ""
    return _folded(stand_in_banner(run))  # every word stays, under its first sentence


def _folded(banner: str) -> str:
    """A notice banner folded to its bold first sentence; the rest opens under it. Every word
    stays on the page. The first sentence reads as the fold's title, so it drops its period."""
    head, rest = banner.split("</strong>", 1)
    head = head.replace("<div class='banner'>", "", 1).removesuffix(".")
    rest = rest.removesuffix("</div>")
    return (
        f"<div class='banner'><details><summary>{head}</strong></summary>"
        f"<p>{rest.strip()}</p></details></div>"
    )


def read_more(
    short: str, full: str, about: str = "", label: str = "Read more", cited: str = ""
) -> str:
    """One short line on the page, and the full wording in a native fold under it (the screen
    runs no scripts). `short` is the HTML of the line, "" when a line already on the page says
    it; `full` is whole elements (<p>, <ul>), already escaped. `about` names what the fold
    holds, in the tool's own words, for a screen reader, so the page's folds do not all read
    "Read more". `cited` ends that name with source text (a file or an app name), as HTML
    already through q(), where the tool's own words alone would give two folds one name. A trim
    that uses this cuts nothing: every word the page showed before stays in the fold, on the
    same page."""
    line = f"<p class='short'>{short}</p>" if short else ""
    named = e(about) + cited
    what = f"<span class='vh'>: {named}</span>" if named else ""
    return f"{line}<details class='readmore'><summary>{e(label)}{what}</summary>{full}</details>"


_FOLD = re.compile(
    r"(?:<p class='short'>(?P<short>(?:(?!</p>).)*)</p>)?<details class='readmore'>", re.S
)


def _drawn_open(m: re.Match[str]) -> str:
    """A Read more fold drawn open, for a page that reloads itself (the reload would snap an
    opened fold shut). The short line above it is left out when the open text says the same
    words, so the page does not say a sentence twice; a short line that adds something stays."""
    short = m["short"]
    if short is None:
        return "<details class='readmore' open>"
    end = m.string.find("</details>", m.end())
    full = m.string[m.end() : end if end >= 0 else None]
    said = [part.rstrip(".") for part in re.split(r"(?<=\.)\s+", short) if part]
    line = "" if all(part in full for part in said) else f"<p class='short'>{short}</p>"
    return f"{line}<details class='readmore' open>"


def partial_banner(conn: sqlite3.Connection, run: dict) -> str:
    """Says plainly that the run shown has not finished, and which run each claim comes from."""
    order = run.get("claim_order") or ()
    state = {
        "running": "is still running",
        "stopped": "was stopped",
        "failed": "stopped on an error",
    }
    older = pipeline.last_run(conn)
    hidden = (
        f" The earlier completed run <span class='mono'>{e(older['run_id'])}</span> is not "
        "shown; every verdict here comes from the run above."
        if older
        else ""
    )
    return (
        f"<div class='banner'><strong>Labeling incomplete: this audit "
        f"{state.get(run['status'], 'has not finished')}.</strong> Showing run "
        f"<span class='mono'>{e(run['run_id'])}</span>: {len(run['manifest'])} of {len(order)} "
        'claims are finished and can be reviewed. Claims marked "Labeling incomplete" have no '
        f"verdict yet. <a href='/run'>See the audit's progress</a>.{hidden}</div>"
    )


# ---------------------------------------------------------------- case overview


def overview(conn: sqlite3.Connection, page: Page) -> str:
    """The case at a glance: what waits on the expert first, then how the case is set up, then
    the record of runs, versions and the audit log, kept quiet."""
    run = pipeline.view_run(conn)
    summary = audit_log_summary(conn)
    banners = run_banner(conn, page, "/")
    # the case name is the expert's own text, so it is cited, not Mabillon's words
    out = [f"<h1>{q(page.case_name) if page.case_name else 'Case overview'}</h1>"]
    if not summary["chain_ok"]:
        out.append(
            "<div class='flash err'><strong>Audit log hash chain FAILED VERIFICATION.</strong> "
            "The log was changed outside Mabillon. <a href='/log'>Open the log</a>.</div>"
        )
    if not page.expert:
        out.append(
            page.form(
                "/expert",
                "<p><strong>Your name</strong> <span class='muted'>goes with every decision you "
                "make</span></p><div class='row'><input type='text' name='name' "
                "required maxlength='60' placeholder='Your name' aria-label='Your name'> "
                "<button type='submit' class='primary'>Start reviewing</button></div>",
                "box nameform",
            )
        )
    out.append("<section id='audit'>")
    if run is None:
        out.append("<p>No audit has run yet. <a href='/setup'>Set up and run the audit</a>.</p>")
        states: list[ClaimState] = []
    else:
        states = claim_states(conn, run=run)
        # the page's one solid button is its next step: the name form's without a name, Re-run
        # verdicts while they are out of date, else the claims waiting on the expert
        out.append(_case_status(states, primary=bool(page.expert) and "/redecide" not in banners))
        out.append(_withheld_overview(states))
    out.append("</section>")
    out.append(_case_setup(conn))
    # the phone-zone question stays on the Case page after case setup (signed 2026-12-25)
    out.append(_zone_question(conn, page, "/"))
    out.append(_record(conn, page, run, summary))
    # the notices sit together above the title, as the other pages show their banners, in one
    # quiet panel (ui/css/overview.py) rather than a box each; the demo's banner joins them, so
    # the two first lines read as one stack under one hairline (ui/theme.py). The folded lines
    # come first and together; a banner with something to do (re-run the verdicts) comes last,
    # next to the page it acts on
    notices = page.stand_in + _format_notices(conn) + banners
    page.stand_in = ""
    if notices:
        notices = f"<div class='ov-notices'>{notices}</div>"
    return page.wrap("Case", f"<div class='pg-overview'>{''.join(out)}</div>", notices)


def _case_status(states: list[ClaimState], primary: bool = True) -> str:
    """One action (the claims waiting on the expert), then the counts grouped as the Claims
    screen groups them, each linking to its section there. primary=False (no reviewer's name
    yet, or verdicts to re-run first) draws the action as a plain button, so the page's next
    step keeps the one solid one."""
    by = Counter(_verdict_group(st) for st in states)
    waiting = sum(1 for st in states if needs_you(st))
    action = (
        f"{waiting} {'claim needs' if waiting == 1 else 'claims need'} you"
        if waiting
        else "Open the claims"
    )
    counts = "".join(
        f"<li><a href='/claims#{g}'><span class='name t-{g}'>{e(name)}</span> "
        f"<b>{by[g]}</b></a></li>"
        for g, name in GROUPS
        if g != "you" and (by[g] or g != "not")
    )
    # how the Supported count is marked: green only when every supported claim earned it
    # (_support_mark; the rules that read the class are in ui/css/overview.py)
    return (
        "<div class='casestatus'>"
        f"<a class='button{' primary' if primary else ''}' href='/claims'>{e(action)}</a>"
        f"<ul class='findings{_support_mark(states)}'>{counts}</ul></div>"
    )


def _case_setup(conn: sqlite3.Connection) -> str:
    """The devices, who used each one and the document's names for it, read-only: they change on
    Set up and run. Then the government documents."""
    devices = list(conn.execute("SELECT id, label, model, source_id FROM devices ORDER BY id"))
    stips = {s.subject_id: s for s in pipeline.load_stipulations(conn)}
    named = device_names.logged_names(conn)
    rows = []
    for dev_id, label, _model, source_id in devices:
        st = stips.get(dev_id)
        # the stipulation in words: the device's id is in its name's hover title, not the text
        who = (
            f"<span title='{e(dev_id)}'>Stipulated: "
            f"{q(st.statement.replace(f' ({dev_id})', ''))}</span>"
            if st is not None and st.status == StipulationStatus.CONFIRMED
            else "<span class='ov-none'>no stipulated user</span>"
        )
        names = named.get(dev_id, [])
        called = f" · the document calls it {q(', '.join(names))}" if names else ""
        # the device on the left, with its source id under it; who used it on the right
        rows.append(
            f"<li id='dev-{e(dev_id)}'><span class='ov-dev'><b>{q(label)}</b> "
            f"<span class='src'>From {e(source_id)}</span></span>"
            f"<span class='ov-who'>{who}{called}</span></li>"
        )
    if not rows:
        rows.append("<li class='muted'>No devices imported.</li>")
    govdocs = list(conn.execute("SELECT title, doc_kind FROM govdocs ORDER BY id"))
    docs = (
        "; ".join(f"{q(t)} ({e(k)})" for t, k in govdocs)
        if govdocs
        else "<span class='muted'>none imported</span>"
    )
    return (
        "<div class='ov-head'><h2 id='setup'>Case setup</h2><a href='/setup'>Change</a></div>"
        "<ul class='setuplist'>"
        + "".join(rows)
        + "<li><span class='ov-dev'>Government documents</span>"
        f"<span class='ov-who'>{docs}</span></li></ul>"
    )


def _record(conn: sqlite3.Connection, page: Page, run: dict | None, summary: dict) -> str:
    """The record behind the verdicts, kept quiet: one line (when the audit ran and how, the
    rule version, the audit log's state, the flags), then the run id, the stored start time and
    every version in a fold, and the files' hashes in another."""
    rows: list[tuple[str, str]] = []
    line: list[str] = []
    if run is not None:
        rerun = run.get("mode") == "rules_only"
        how = (
            "verdict rules re-run after expert review"
            if rerun
            else "audit not finished, labeling incomplete"
            if run.get("partial")
            else "full audit"
        )
        mode = f"{how}, from {e(run['from_run'])}" if rerun else how
        started = screen_records.stamp(run["started_at_utc"])
        ran = f"Audit run {started} ({how})"
        if rerun:
            # a re-run of the rules reuses an earlier audit's evidence: its own start is not
            # when the case was audited (cases.audited_on), so the line gives both times
            source = conn.execute(
                "SELECT started_at_utc FROM pipeline_runs WHERE id = ?",
                (run.get("evidence_from_run"),),
            ).fetchone()
            ran = f"Verdict rules re-run {started} after expert review"
            if source is not None:
                ran = (
                    f"Audit run {screen_records.stamp(source[0])}, verdict rules re-run "
                    f"{started} after expert review"
                )
        rows += [
            (
                "Latest run",
                f"<span class='mono'>{e(run['run_id'])}</span> ({mode}) · "
                "<a href='/run'>its claims, one by one</a>",
            ),
            ("Started (UTC)", e(run["started_at_utc"])),
            (
                "Versions",
                f"Mabillon {e(build_label(run))}, rule version {e(run['rule_version'])}, quote "
                f"check {e(quote_check_label(run))}, contracts {e(run['contracts_version'])}",
            ),
        ]
        line += [ran, f"rule version {e(run['rule_version'])}"]
    chain = "verified" if summary["chain_ok"] else "<strong>FAILED VERIFICATION</strong>"
    rows.append(
        ("Audit log", f"<a href='/log'>{summary['entries']} entries</a>, hash chain {chain}")
    )
    active = F.active_flags(conn)
    rows.append(("Flags", f"<a href='/log#flags'>{len(active)}</a>"))
    line += [
        f"<a href='/log'>audit log</a> {chain}, {summary['entries']} entries",
        f"<a href='/log#flags'>{len(active)} flag{'' if len(active) == 1 else 's'}</a>",
    ]
    out = [
        f"<section class='ov-record'><h2 id='record'>Record</h2><p class='rec-line'>"
        f"{' · '.join(line)}</p><details class='custody'><summary>Record details (run, "
        "versions)</summary><dl class='record'>"
        + "".join(f"<dt>{k}</dt><dd>{v}</dd>" for k, v in rows)
        + "</dl></details>"
    ]
    srcs = sources(conn)
    out.append(
        "<details class='custody'><summary>Files and their SHA-256 hashes (chain of custody)"
        "</summary><h2>Sources</h2><table><thead><tr><th>File</th><th>Kind</th><th>Coverage</th>"
        "<th>Extraction</th><th>SHA-256</th><th>Tool</th><th>Imported (UTC)</th></tr></thead>"
    )
    for s in srcs:
        # kind, coverage and extraction in the report's words, not the stored ids
        out.append(
            f"<tr><td>{q(s[4])}<br><span class='mono'>{e(s[0])}</span></td>"
            f"<td>{e(SOURCE_KIND.get(s[1], s[1]))}</td><td>{e(COVERAGE.get(s[2], s[2]))}</td>"
            f"<td>{e(EXTRACTION.get(s[3], s[3]))}</td><td class='mono'>{e(s[5])}</td>"
            f"<td>{e(s[6])} {e(s[7])}</td><td>{screen_records.stamp(s[8])}</td></tr>"
        )
    out.append("</table></details>")
    if page.expert:
        out.append(
            "<details class='custody'><summary>Change reviewer</summary>"
            + page.form(
                "/expert",
                "<input type='text' name='name' required maxlength='60' placeholder='Your name'>"
                " <button type='submit'>Change</button>",
            )
            + "</details>"
        )
    out.append("</section>")
    return "".join(out)


def _format_notices(conn: sqlite3.Connection) -> str:
    """Each evidence source's format notice (core/ingest/tested.py), as the report's Limitations
    print it, folded under one line that counts the untested ones."""
    checks = tested.all_sources(conn)
    if not checks:
        return ""
    untested = sum(1 for c in checks if not c.tested)
    n = len(checks)
    head = (
        f"{untested} of {n} file{'' if n == 1 else 's'} come from an untested export format. "
        "Check results against the source tool."
        if untested
        else f"Format notices for {n} file{'' if n == 1 else 's'}"
    )
    notices = "".join(format_notice(c) for c in checks)
    return (
        f"<div class='banner' id='formats'><details><summary><strong>{e(head)}</strong>"
        f"</summary>{notices}</details></div>"
    )


def _withheld_overview(states: list[ClaimState]) -> str:
    """The withheld rationales on the case, with the report's count (core/review/withheld.py)."""
    rows = [(st, w) for st in states for w in st.withheld]
    if not rows:
        return ""
    irrelevant = {x.id for st in states for x in st.evidence if x.stance == Stance.IRRELEVANT}
    items = "".join(
        "<li><a href='"
        + e(
            link("/evidence", id=w.evidence_id)
            if w.evidence_id in irrelevant  # listed on the claim page without its card
            else f"{link('/claim', id=st.claim.id)}#{w.evidence_id}"
        )
        + f"'>{e(st.name)}</a> <span class='mono'>{e(w.evidence_id)}</span>: "
        + ("acknowledged" if w.acknowledged else "<strong>not yet acknowledged</strong>")
        + "</li>"
        for st, w in rows
    )
    return (
        f"<div class='card' id='withheld'><div class='in'><p><strong>"
        f"{e(W.summary([w for _st, w in rows]))}</strong></p><ul>{items}</ul></div></div>"
    )


def _identities_step(conn: sqlite3.Connection) -> str:
    """One line on the set-up page: the people the document names, beyond the phone owners."""
    added = conn.execute(
        "SELECT COUNT(*) FROM persons WHERE id NOT IN (SELECT person_id FROM stipulations)"
    ).fetchone()[0]
    by = dict(conn.execute("SELECT status, COUNT(*) FROM identity_links GROUP BY status"))
    return (
        f"<p><strong>Other people the document names:</strong> {added} added; "
        f"{by.get('confirmed', 0)} link(s) confirmed, {by.get('proposed', 0)} proposed. "
        "<a href='/identities'>Open Identities</a></p>"
    )


def _devices(conn: sqlite3.Connection, page: Page, back: str, heading: bool = True) -> str:
    devices = list(conn.execute("SELECT id, label, model, source_id FROM devices ORDER BY id"))
    stips = {s.subject_id: s for s in pipeline.load_stipulations(conn)}
    named = device_names.logged_names(conn)
    given = given_zones(conn)
    changed_zone = recorded_spans(conn)
    set_aside = set_aside_zones(conn)
    no_zone = {
        did for (did,) in conn.execute("SELECT id FROM devices WHERE coalesce(timezone, '') = ''")
    }
    out = [
        ("<h2>Devices and stipulations</h2>" if heading else "")
        + "<p class='muted'>A stipulation you make, not a finding. Every report lists it as a "
        "limitation.</p>"
        "<table class='tidy'><thead><tr><th>Device</th><th>Source</th><th>Stipulated user</th>"
        "<th>Change</th><th>Document names</th></tr></thead>"
    ]
    for dev_id, label, model, source_id in devices:
        st = stips.get(dev_id)
        if st is not None and st.status == StipulationStatus.CONFIRMED:
            by = typed(screen_records.by(st.decided_by))
            who = f"{q(st.statement)}<br><span class='muted'>Stipulated by {by}</span>"
            withdraw = page.form(
                "/stipulation/withdraw",
                f"<input type='hidden' name='id' value='{e(st.id)}'>"
                "<button type='submit'>Withdraw</button>",
                "inline",
                back,
                f"dev-{dev_id}",
            )
        else:
            who = "<span class='muted'>none</span>" + (
                " (withdrawn)" if st is not None and st.status == StipulationStatus.REJECTED else ""
            )
            withdraw = ""
        stipulate = page.form(
            "/stipulate",
            f"<input type='hidden' name='device' value='{e(dev_id)}'>"
            "<input type='text' name='person' required maxlength='120' placeholder='Person'>"
            "<button type='submit'>Stipulate</button>",
            "inline",
            back,
            f"dev-{dev_id}",
        )
        # With a stipulation in place, Withdraw comes first and naming someone else folds away.
        change = (
            f"<div class='row-actions'>{withdraw}</div>"
            f"<details><summary>Name someone else</summary>"
            f"<div class='row-actions'>{stipulate}</div></details>"
            if withdraw
            else f"<div class='row-actions'>{stipulate}</div>"
        )
        names = page.form(
            "/device/names",
            f"<input type='hidden' name='device' value='{e(dev_id)}'>"
            f"<input type='text' name='names' maxlength='400' placeholder='TARGET PHONE'"
            f" value='{e(', '.join(named.get(dev_id, [])))}'>"
            "<button type='submit'>Save names</button>",
            "inline",
            back,
            f"dev-{dev_id}",
        )
        if dev_id in changed_zone:
            # The import found the phone changed zone: no one zone may be given (core.zones).
            why = ZONE_CHANGED[0].upper() + ZONE_CHANGED[1:]
            names += f"<p class='muted'>No time zone can be given. {e(why)}.</p>"
            if dev_id in set_aside:
                zone, by, at = set_aside[dev_id]
                names += (
                    f"<p class='muted'>The zone {e(zone)} that {e(by)} gave on {e(at)} is set "
                    "aside and not read.</p>"
                )
        elif dev_id in no_zone:
            # The extraction records no zone: the expert may give one, or no time range on
            # the phone can be read.
            names += page.form(
                "/device/zone",
                f"<input type='hidden' name='device' value='{e(dev_id)}'>"
                "<input type='text' name='zone' maxlength='60' placeholder='America/New_York'"
                f" value='{e(given.get(dev_id, ('',))[0])}'>"
                "<button type='submit'>Save time zone</button>",
                "inline",
                back,
                f"dev-{dev_id}",
            )
        # The model line is left out when the label already is the model.
        shown_model = "" if not model or model == label else f"<br>{q(model)}"
        out.append(
            f"<tr id='dev-{e(dev_id)}'><td class='dev'>{q(label)}{shown_model}<br>"
            f"<span class='mono muted'>{e(dev_id)}</span></td>"
            f"<td class='mono' data-label='Source'>{e(source_id)}</td>"
            f"<td data-label='Stipulated user'>{who}</td>"
            f"<td class='controls'>{change}</td>"
            "<td class='controls' data-label='Document names'>"
            f"<div class='row-actions'>{names}</div></td></tr>"
        )
    out.append("</table>")
    if not devices:
        out.append("<p class='muted'>No devices imported.</p>")
    out.append(_device_notes(conn))
    return "".join(out)


# The phone-zone question (core/audit/zone_hold.py, signed 2026-12-25): its anchor on the Case
# page, where the claim page links to it.
ZONE_QUESTION = "zone-question"
# What a saved answer other than "Yes" means, one plain line each (signed rule 4), said of the
# results it concerns, never of a claim's verdict, which other evidence can still decide
# (fidelity reading, overseer's ruling 2026-12-29).
ZONE_ANSWER_MEANS = {
    zone_hold.OTHER: "Results that another zone would change are not used: Mabillon cannot read "
    "another zone for this phone yet.",
    zone_hold.UNKNOWN: "Results that another zone would change are not used, and the report "
    "lists this phone in its Limitations.",
}


def zone_question_pending(conn: sqlite3.Connection) -> bool:
    """A phone whose zone only its file states has no answer yet."""
    given = zone_hold.answers(conn)
    return any(did not in given for did, _label, _zone in zone_hold.asked(conn))


def _zone_question(conn: sqlite3.Connection, page: Page, back: str, heading: str = "h2") -> str:
    """The one question per phone whose zone only its file states (zone_hold.asked), with its
    three signed answers as three plain choices of one markup, in their fixed order, none
    chosen in advance (not even a saved answer: that one is written out above the form), and
    one Save button. A saved answer shows who gave it and when, and what it means for the
    claims; it can be changed, and a change applies on the next audit. "" when no phone is
    asked."""
    asked = zone_hold.asked(conn)
    if not asked:
        return ""
    given = zone_hold.answers(conn)
    words = dict(zone_hold.CHOICES)
    ran = conn.execute("SELECT 1 FROM pipeline_runs LIMIT 1").fetchone() is not None
    applies = (
        "You can change it. A change applies when you run the audit again."
        if ran
        else "You can change it. It applies when you run the audit."
    )
    out = [
        f"<section class='zone-question' id='{ZONE_QUESTION}'>"
        f"<{heading}>Each phone's time zone</{heading}>"
    ]
    for did, label, zone in asked:
        a = given.get(did)
        said_ = ""
        if a is not None:
            said_ = (
                f"<p class='zone-answer'><strong>{e(words.get(a.answer, a.answer))}</strong>, "
                f"answered by {typed(screen_records.by(a.actor))} on "
                f"{screen_records.stamp(a.at_utc)}.</p>"
                + (
                    f"<p class='muted'>{e(ZONE_ANSWER_MEANS[a.answer])}</p>"
                    if a.answer in ZONE_ANSWER_MEANS
                    else ""
                )
                + f"<p class='muted'>{e(applies)}</p>"
            )
        form = page.form(
            "/device/zone-answer",
            f"<input type='hidden' name='device' value='{e(did)}'>"
            + _choice_bar("answer", zone_hold.QUESTION.format(zone=zone), zone_hold.CHOICES)
            + "<button type='submit'>Save</button>",
            "plain",
            back,
            f"zone-{did}",
        )
        out.append(
            f"<div class='zone-phone' id='zone-{e(did)}'><p><strong>{q(label)}</strong> "
            f"<span class='mono muted'>{e(did)}</span></p>{said_}{form}</div>"
        )
    out.append("</section>")
    return "".join(out)


def _zone_waits(conn: sqlite3.Connection, st: ClaimState, a: Assumption, shown: set[str]) -> str:
    """Beside a window of the claim page, for each of the assumption's results held on a phone's
    zone (zone_hold.zone_lines), each line once on the page: while the question is unanswered,
    the signed line with a link to the question on the Case page; once answered "No" or "I don't
    know", the line that says the result is not used; nothing once answered "Yes"."""
    lines = [(x, w) for x, w in zone_hold.zone_lines(conn, [a], st.checks) if x not in shown]
    if not lines:
        return ""
    shown.update(x for x, _w in lines)
    return "".join(
        f"<p class='zone-waits'>{e(x)} <a href='/#{ZONE_QUESTION}'>The question is on the Case "
        "page</a></p>"
        if waits
        else f"<p class='zone-waits'>{e(x)}</p>"
        for x, waits in lines
    )


def _digits(number: str) -> str:
    """A phone number compared by its last ten digits (+1 212 555 0111 and 2125550111 match)."""
    d = re.sub(r"\D", "", number)
    return d[-10:] if len(d) >= 10 else ""


def _device_notes(conn: sqlite3.Connection) -> str:
    """Two cheap checks on the phones, as notes, never merges: two reports that list the same
    number as the phone's own (the same handset in two formats, or two handsets that shared a
    SIM), and a document whose phone numbers match none of the phones' own numbers."""
    own: dict[str, set[str]] = {}
    files = dict(
        conn.execute("SELECT d.id, s.file_name FROM devices d JOIN sources s ON s.id = d.source_id")
    )
    for dev, ident in conn.execute(
        "SELECT device_id, identifier FROM accounts WHERE device_id IS NOT NULL"
    ):
        d = _digits(ident or "")
        if d:
            own.setdefault(dev, set()).add(d)
    notes = []
    devs = sorted(own)
    for i, a in enumerate(devs):
        for b in devs[i + 1 :]:
            if own[a] & own[b]:
                notes.append(
                    f"The phones in {q(files.get(a, a))} and {q(files.get(b, b))} list the same "
                    "number as their own. They may be one handset in two report formats (or two "
                    "handsets that shared a SIM). Mabillon keeps them apart: stipulate each, "
                    "the same way if they are one phone."
                )
    numbers = {
        _digits(m)
        for (text,) in conn.execute("SELECT text FROM govdoc_paragraphs")
        for m in re.findall(r"\+?\(?\d[\d\s().-]{8,}\d", text or "")
    } - {""}
    mine = set().union(*own.values()) if own else set()
    if numbers and mine and not numbers & mine:
        notes.append(
            "The government document gives phone numbers, and none of them is a number these "
            "phones list as their own. Check that the reports belong to this case (a number "
            "can also be missing from a report's own accounts)."
        )
    return "".join(f"<p class='note device-note'>{n}</p>" for n in notes)


# ---------------------------------------------------------------- queue


# the Supported verdicts someone or the code checks stand behind: an expert, the deterministic
# checks, counsel. Never v-supai (the AI reviewer).
EARNED_CSS = ("v-sup", "v-supchk", "v-supcou")


def _earned(st: ClaimState) -> bool:
    """The claim's Supported verdict has earned the support green: an expert, counsel or the
    code checks stand behind it, and nothing it rests on changed after the run (ClaimState.stale:
    an expert's decision on one of its items or on an agent's failed check, an edit to the claim
    text, or any case-wide change core/review/status.py case_changed_after counts: a
    stipulation, person, identity link, proposed links included, device name, device time zone,
    account name or defined event). An expert's override is held to the same test, because the
    "What has to be true" lines under it read "Not current" after such a change. A re-run makes
    the verdict current again."""
    return st.css in EARNED_CSS and not st.stale


def _vcls(st: ClaimState) -> str:
    """The pill's classes: the verdict's, plus its own style for a claim nothing tested, plus
    v-earned for a Supported verdict that has earned the green. The stylesheet gives a verdict
    the support green only through v-earned (ui/theme.py), and this is the one place that
    writes it, so a pill built anywhere else stays ink."""
    cls = f"{st.css} v-nt" if st.untested else st.css
    return f"{cls} v-earned" if _earned(st) else cls


def _support_mark(states: list[ClaimState]) -> str:
    """The class (with its leading space) that lets the Supported count and heading take the
    support green, on Claims and on the case page. They stand for every supported claim, so
    they follow the weakest one: " sup-confirmed" (solid green mark) only when an expert
    confirmed every one and each is current; " sup-earned" (green ring) when every one rests on
    an expert, counsel or the code checks and each is current; "" (ink ring, ink count) when
    there is none, or when one rests on the AI reviewer or is not current (_earned). No class
    means no green, so a page that forgets to ask stays ink."""
    sup = [st for st in states if _verdict_group(st) == "sup"]
    if not sup or not all(_earned(st) for st in sup):
        return ""
    return " sup-confirmed" if all(st.css == "v-sup" for st in sup) else " sup-earned"


# where a claim sits on the overview: what waits on the expert first, then the findings
GROUPS = (
    ("you", "Needs you"),
    ("con", "Contradicted"),
    ("unp", "Unproven"),
    ("sup", "Supported"),
    ("not", "Not audited"),
)
NEEDS_YOU = 4  # needs() priority at or below this waits on the expert


def needs_you(st: ClaimState) -> bool:
    """The claim waits on the expert: an urgent need, a supported verdict that rests on the AI
    reviewer rather than an expert, support the AI reviewer dismissed that no expert has seen, or
    a verdict made stale by a later change.
    The overview and the case page count the same claims."""
    if st.decision is None or st.incomplete or pipeline.RULES_PENDING_REASON in st.decision.reasons:
        return False  # no verdict was decided: Not audited, like _group()
    return (
        st.priority <= NEEDS_YOU
        or st.css == "v-supai"
        or st.ai_dismissed > 0
        or st.explain_lines() == [STALE]  # its verdict waits on a re-run
    )


def _group(st: ClaimState) -> str:
    """Where the claim's row sits: waiting on the expert first, else under its verdict."""
    if needs_you(st):
        return "you"
    return _verdict_group(st)


def _verdict_group(st: ClaimState) -> str:
    """The claim's verdict group, whether or not it waits on the expert. The counts use this,
    so the verdict counts add up to every claim and "Needs you" is a count across them."""
    if st.decision is None or st.incomplete or pipeline.RULES_PENDING_REASON in st.decision.reasons:
        return "not"  # no verdict was decided: not a gap in the data
    if st.css == "v-con":
        return "con"
    if st.css in ("v-sup", "v-supai", "v-supchk", "v-supcou"):
        return "sup"
    return "unp"


# what the pill and the words beside it say for the three labels the queue shortens: the verdict
# word in the pill, what it rests on beside it. Every other label stays whole in the pill.
SHORT_LABEL: dict[str, tuple[str, tuple[str, ...]]] = {
    SUPPORTED_EXPERT: ("Supported", ("expert-confirmed",)),
    SUPPORTED_CHECKED: ("Supported", ("code checks", "not confirmed")),
    NOT_TESTED: ("Unproven", ("not tested", "no check settles it")),
}
# how the Supported count splits, in the legend and the group's heading: the words for each
# kind of Supported verdict, keyed by its class. Only the first is an expert's confirmation.
SUPPORT_BASIS = {
    "v-sup": "expert-confirmed",
    "v-supchk": "code checks",
    "v-supcou": "reviewed by counsel",
    "v-supai": "AI-reviewed",
}
BAR_STEPS = 60  # the verdict bar's widths are classes fx1..fx60 (ui/css/claims.py)


def short_label(label: str) -> tuple[str, tuple[str, ...]]:
    """A status label as the queue shows it: the pill's words, then the words beside the pill."""
    return SHORT_LABEL.get(label, (label, ()))


def _verdict_icon(st: ClaimState) -> str:
    """The pill's icon. A tick in a ring only for an expert-confirmed Supported; brackets for
    support by the code checks; a cross in a ring for Contradicted; a ring for everything else,
    support that rests on counsel or the AI reviewer included."""
    group = _verdict_group(st)
    if group == "con":
        return "x-ring"
    if group == "sup" and st.css == "v-sup" and _earned(st):
        return "check-ring"
    if group == "sup" and st.css == "v-supchk":
        return "code"
    return "ring"


def _pill(st: ClaimState) -> str:
    """The claim's verdict as a pill: its icon and its words (short_label)."""
    return (
        f"<span class='verdict {_vcls(st)}'>{icon(_verdict_icon(st))}"
        f"<span class='w'>{e(short_label(st.label)[0])}</span></span>"
    )


def _basis(st: ClaimState) -> list[str]:
    """The words beside the pill: what a shortened label left out, what a Contradicted verdict
    rests on (a failed check on the records, or contradicting records an expert accepted), then
    the topics that leave a claim unproven or say its verdict is not current."""
    out = list(short_label(st.label)[1])
    d = st.decision
    if d is not None and d.verdict == Verdict.CONTRADICTED and d.override_note is None:
        # a failed check the verdict does not cite is not its reason (rule 3g sets a count aside)
        if any(c.outcome is CheckOutcome.FAIL and c.id in d.cited_check_ids for c in st.checks):
            out.append("records check failed")
        if any(n.check.id in d.cited_check_ids for n in st.near):
            out.append("near miss confirmed by an expert")
        if any(
            x.stance == Stance.CONTRADICTS
            and x.status == EvidenceStatus.ACCEPTED
            and st.last_reviewer.get(x.id) == "expert"
            for x in st.evidence
        ):
            out.append("expert-accepted records")
    out += [topic for topic, _ in st.explain_lines()]
    return out


def _verdict_words(st: ClaimState) -> str:
    """The pill, then its basis words. The basis element is written even when empty."""
    words = "".join(f"<span>{e(w)}</span>" for w in _basis(st))
    return f"{_pill(st)}<span class='basis'>{words}</span>"


def _place(where: str) -> str:
    """Where the claim sits in the document, short for a row ("p. 2 ¶ 7"); the full words stay
    for a screen reader. A place that is not a plain page and paragraph is shown whole."""
    m = re.fullmatch(r"page (\d+), paragraph (\S+)", where)
    if m is None:
        return e(where)
    short = f"p. {e(m[1])} ¶ {e(m[2])}"
    return f"<span aria-hidden='true'>{short}</span><span class='vh'>{e(where)}</span>"


def _claim_row(st: ClaimState, group: str, changed: bool = False) -> str:
    """One claim in its group's card: its name, the claim, its verdict pill and the words it
    rests on, where it sits in the document, and a chevron. The whole row is the link to the
    claim. The standing "verdict not yet confirmed" reminder is left out here; the claim page
    shows it."""
    return (
        f"<li{' class=changed' if changed else ''}><div class='row'><span class='cid'>"
        f"<a href='{e(link('/claim', id=st.claim.id))}'>{e(st.name)}</a></span>"
        f"<div class='text'>{q(st.claim.text)}</div>"
        f"<span class='v'>{_verdict_words(st)}</span>"
        f"<span class='pg'>{_place(st.where)}</span>{icon('right')}</div></li>"
    )


def _gap_lines(st: ClaimState) -> str:
    """Why the claim is unproven apart from what waits on the expert (same words as the report)."""
    return "".join(
        f"<div class='gap'><b>{e(topic)}</b> {e(text)}</div>" for topic, text in st.explain_lines()
    )


def _you_lines(st: ClaimState) -> list[str]:
    """What the claim needs from the expert, without the standing "verdict not yet confirmed"
    reminder (priority 6) that every unreviewed verdict carries."""
    lines = [t for p, t in st.needs() if p < 6]
    if st.css == "v-supai":
        lines.insert(0, "Part of its support rests on AI review, not an expert's acceptance.")
    return lines


def _n(n: int, one: str, many: str = "") -> str:
    """A count with its noun: "1 claim", "3 claims". `many`: the plural, when it is not the
    singular with an s ("rationales withheld")."""
    return f"{n} {one if n == 1 else many or one + 's'}"


def _need_chips(st: ClaimState) -> str:
    """What waits on the expert for this claim, as short chips: counts of the claim's items and
    the one-line names of its other needs. The full sentences (needs() in core/review/status.py)
    are in the card's "What to do" fold, and on the claim page."""
    todo: list[str] = []
    note = ""
    if st.edited_after_run:
        todo.append(f"Claim {st.changed} changed: run the full audit again")
    if st.css == "v-supai":
        todo.append("Rests on AI review, not an expert's acceptance")
    if st.untested and st.agent_waiting:
        todo.append("Assumptions proposed by agent")
        note = "<span class='note'>Nothing is used until you accept</span>"
    elif st.untested:
        todo.append("Check this claim yourself")
    if st.withheld_waiting:
        todo.append(_n(st.withheld_waiting, "rationale withheld", "rationales withheld"))
    if st.contradiction_found:
        waiting = st.open_contradicts + len(st.agent_fails)
        todo.append(f"{waiting} to confirm")
    if st.near_waiting:
        waiting = len(near_miss.groups(st.near_waiting))
        todo.append(_n(waiting, "near miss to answer", "near misses to answer"))
    open_items = st.open_support + st.open_against
    if not st.contradiction_found:
        open_items += st.open_contradicts
    if open_items:
        todo.append(_n(open_items, "item not reviewed", "items not reviewed"))
    if st.ai_accepted:
        todo.append(f"{st.ai_accepted} accepted by the AI reviewer, not by you")
    if st.ai_dismissed:
        todo.append(f"{st.ai_dismissed} dismissed by the AI reviewer, not by you")
    if st.owner_only and any(text == OWNER_ONLY[1] for _, text in st.needs()):
        todo.append("Check who used the phone")
    if not st.edited_after_run and (st.decided_after_run or st.explain_lines() == [STALE]):
        todo.append("Waits on a re-run")
    dismissed = sum(
        1
        for x in st.evidence
        if x.stance != Stance.IRRELEVANT
        and x.status == EvidenceStatus.DISMISSED
        and st.last_reviewer.get(x.id) == "expert"
    )
    chips = "".join(f"<span class='chip todo'>{t}</span>" for t in dict.fromkeys(todo))
    if dismissed:
        chips += f"<span class='chip plain'>{dismissed} dismissed</span>"
    return chips + note


def _need_card(st: ClaimState, changed: bool = False) -> str:
    """A claim that waits on the expert, as a card: its name and place, the claim, its verdict
    and what it rests on, then what waits (short chips, with the full sentences in a fold under
    them) and the one main action, Review, which opens the claim."""
    href = e(link("/claim", id=st.claim.id))
    lines = "".join(f"<p>{e(t)}</p>" for t in _you_lines(st)) + _gap_lines(st)
    more = (
        "<details class='readmore'><summary>What to do"
        f"<span class='vh'>: {e(st.name)}</span></summary>{lines}</details>"
        if lines
        else ""
    )
    return (
        f"<li class='ncard{' changed' if changed else ''}' "
        f"id='need-{e(urlquote(st.claim.id, safe=''))}'>"
        # the whole card opens the claim for a pointer; the keyboard and a screen reader use
        # Review
        f"<a class='cover' href='{href}' tabindex='-1' aria-hidden='true'></a>"
        f"<div class='meta'><span class='idtag'>{e(st.name)}</span>"
        f"<span class='loc'>{icon('doc')}{e(st.where)}</span></div>"
        f"<p class='cq'>{q(st.claim.text)}</p>"
        f"<div class='vrow'>{_verdict_words(st)}</div>"
        f"<div class='foot'><div class='waits'><div class='chips'>{_need_chips(st)}</div>{more}"
        f"</div><a class='button primary' href='{href}' aria-label='Review {e(st.name)}'>"
        f"Review{icon('forward')}</a></div></li>"
    )


def _names(names: list[str]) -> str:
    """'C16', 'C16 and D03', 'C05, C16 and D03'."""
    if len(names) < 2:
        return "".join(names)
    return f"{', '.join(names[:-1])} and {names[-1]}"


def _splits(rows: list[ClaimState], named: bool = False) -> list[str]:
    """How a verdict group's count splits, in words: for Supported, how many rest on an expert's
    confirmation, the code checks, counsel or the AI reviewer; for any group, how many an expert
    overrode, were not tested, or are not current. named: every Supported kind that is not an
    expert's confirmation says so and names its claims (the folded group's heading)."""
    out: list[str] = []
    plain = [st for st in rows if st.decision is None or st.decision.override_note is None]
    for css, words in SUPPORT_BASIS.items():
        of = [st for st in plain if _verdict_group(st) == "sup" and st.css == css]
        if css == "v-sup":  # an expert's confirmation counts as one only while it is current
            later = [st for st in of if st.stale]
            of = [st for st in of if not st.stale]
            if later:
                out.append(f"{len(later)} expert-confirmed before a later change, not current")
        if not of:
            continue
        line = f"{len(of)} {words}"
        if named and css != "v-sup":
            line += ", not confirmed" + (
                f": {', '.join(st.name for st in of)}" if len(of) <= 6 else ""
            )
        out.append(line)
    for n, words in (
        (len(rows) - len(plain), "expert override"),
        (sum(1 for st in rows if st.untested), "not tested"),
        (sum(1 for st in rows if st.explain_lines() == [STALE]), "not current"),
    ):
        if n:
            out.append(f"{n} {words}")
    return out


def _share(n: int, total: int) -> int:
    """A group's width step in the verdict bar: its count, scaled down when the case has more
    claims than the bar has steps. A group with a claim never gets no width."""
    return n if total <= BAR_STEPS else max(1, round(n * BAR_STEPS / total))


# the diagonal strokes of a "not tested" segment, drawn inline (the page allows no image)
_HATCH = (
    "<svg class='hatch' viewBox='0 0 48 16' preserveAspectRatio='xMidYMid slice' "
    "aria-hidden='true'><path d='"
    + "".join(f"M{x} 18L{x + 14} -2" for x in range(-12, 52, 6))
    + "'/></svg>"
)
VERDICT_GROUPS = tuple((g, name) for g, name in GROUPS if g != "you")
_GROUP_ICON = {"con": "x-ring", "unp": "ring", "sup": "ring", "not": "ring"}


def _group_icon(g: str, rows: list[ClaimState]) -> str:
    """A verdict group's icon in a legend or heading. Supported takes the tick in a ring only
    when every claim in it is expert-confirmed and current (the pill's own test, _verdict_icon);
    a group that holds support by the code checks, counsel or the AI reviewer, or a verdict that
    is not current, keeps a plain ring, so it never reads as confirmed."""
    if g == "sup" and rows and all(_verdict_icon(st) == "check-ring" for st in rows):
        return "check-ring"
    return _GROUP_ICON[g]


def _segment(st: ClaimState, group: str) -> str:
    """One claim in the verdict bar. Its look comes from its verdict's classes (_vcls), so only
    an earned Supported is green; a claim that waits on the expert is outlined, one nothing
    tested is hatched. Its words are the bar's label and the legend; this adds a hover title."""
    words = ", ".join([short_label(st.label)[0], *_basis(st)])
    cls = f"s s-{group} {_vcls(st)}" + (" you" if needs_you(st) else "")
    title = f"{st.name} · {words}" + (", needs you" if needs_you(st) else "")
    return f"<span class='{cls}' title='{e(title)}'>{_HATCH if st.untested else ''}</span>"


def _tally(by: dict[str, list[ClaimState]], total: int) -> str:
    """The verdict bar and its legend: one segment per claim, grouped Contradicted, Unproven,
    Supported (then Not audited), and under each group its count, its icon, its name and how the
    count splits. The legend's words carry the meaning; the bar is one image with a label that
    says the same counts."""
    shown = [(g, name) for g, name in VERDICT_GROUPS if by[g]]
    bar, legend, said_words = [], [], []
    for g, name in shown:
        rows = sorted(by[g], key=lambda st: (not needs_you(st), _earned(st) and st.css == "v-sup"))
        fx = f"fx{_share(len(rows), total)}"
        bar.append(f"<span class='g {fx}'>{''.join(_segment(st, g) for st in rows)}</span>")
        splits = _splits(by[g])
        sub = "".join(f"<span>{e(s)}</span>" for s in splits)
        legend.append(
            f"<a class='tile t-{g} {fx}' href='#{g}'><span class='n'>{len(rows)}</span>"
            f"<span class='name'>{icon(_group_icon(g, rows))}<span>{e(name)}</span></span>"
            + (f"<span class='sub'>{sub}</span>" if sub else "")
            + "</a>"
        )
        said_words.append(f"{len(rows)} {name}" + (f" ({', '.join(splits)})" if splits else ""))
    for g, name in VERDICT_GROUPS:
        if not by[g] and g != "not":  # a verdict no claim has: its count, with no bar above it
            legend.append(
                f"<div class='tile t-{g} empty'><span class='n'>0</span>"
                f"<span class='name'>{icon(_GROUP_ICON[g])}<span>{e(name)}</span></span></div>"
            )
    label = f"{_n(total, 'claim', 'claims')} by verdict: {'; '.join(said_words)}"
    return (
        "<section class='tally' aria-label='Verdicts'>"
        f"<div class='vbar' role='img' aria-label='{e(label)}'>{''.join(bar)}</div>"
        f"<nav class='legend' aria-label='Claims by verdict'>{''.join(legend)}</nav></section>"
    )


def _group_section(
    g: str,
    name: str,
    states: list[ClaimState],
    folded: bool,
    changed: frozenset[str] = frozenset(),
) -> str:
    """A verdict's claims: a heading (icon, name, count, and for Supported how the count
    splits), then a card of rows. A claim that waits on the expert is a card under "Needs you"
    and is not listed again; the heading says which those are. Supported is a fold whose heading
    keeps its count and its basis split in view; it is shut while claims wait on the expert,
    unless the re-run just changed one of its verdicts."""
    above = [st for st in states if needs_you(st)]
    rows = [st for st in states if not needs_you(st)]
    head = (
        f"<h2>{icon(_group_icon(g, states))}<span>{e(name)}</span></h2>"
        f"<span class='count'>{len(states)}</span>"
    )
    if g == "sup":
        head += (
            "<span class='basis'>"
            + "".join(f"<span>{e(s)}</span>" for s in _splits(states, named=True))
            + "</span>"
        )
    tail = ""
    if above:
        tail = f"{_names([st.name for st in above])} {'is' if len(above) == 1 else 'are'} above"
    ul = (
        "<ul class='ledger'>"
        + "".join(_claim_row(st, g, st.claim.id in changed) for st in rows)
        + "</ul>"
        if rows
        else ""
    )
    if g != "sup" or not rows:
        tail = f"<span class='tail'>{e(tail)}</span>" if tail else ""
        return (
            f"<section class='group' id='{g}'><div class='ghead'>{head}{tail}</div>{ul}</section>"
        )
    opened = " open" if not folded or any(st.claim.id in changed for st in rows) else ""
    show = f"Show {_n(len(rows), 'claim', 'claims')}"
    return (
        f"<section class='group' id='{g}'><details class='grp'{opened}><summary class='ghead'>"
        f"{head}<span class='tail'>"
        + (f"<span class='above'>{e(tail)}</span>" if tail else "")
        + f"<span class='c'>{show}</span><span class='o'>Hide</span></span>{icon('down')}"
        f"</summary>{ul}</details></section>"
    )


def _finds(st: ClaimState, words: str) -> bool:
    """Whether a claim's name, id, place or wording contains every word typed, in any case."""
    hay = " ".join((st.name, st.claim.id, st.where, st.claim.text)).casefold()
    return all(w in hay for w in words.casefold().split())


def _find_form(words: str) -> str:
    """Find a claim: a plain GET form, so the result has its own address (Back, reload and a
    copied link all keep it) and the page still runs no script. It sits in the page's header:
    one field behind a magnifier, and its button."""
    return (
        "<form method='get' action='/claims' role='search' class='find'>"
        f"<label>{icon('search')}<span class='vh'>Find a claim by its name or wording</span>"
        f"<input type='search' name='q' value='{e(words)}' maxlength='{FIND_MAX}' "
        "placeholder='Find a claim' autocomplete='off' spellcheck='false'></label>"
        "<button type='submit'>Find</button></form>"
    )


FIND_MAX = 200  # characters kept from a Find a claim search


def claims_queue(
    conn: sqlite3.Connection, page: Page, next_step: str | None = None, find: str = ""
) -> str:
    """next_step: before the first audit, the setup step that comes next (the overview then
    says so instead of "Nothing waits on you"). find: words typed in Find a claim; the groups
    then hold only the claims that match, the counts give way to a line saying how many
    matched, and the headline still counts every claim."""
    every = queue(conn)
    find = " ".join(find.split())[:FIND_MAX]
    states = [st for st in every if _finds(st, find)] if find else every
    by: dict[str, list[ClaimState]] = {g: [] for g, _ in GROUPS}
    for st in states:  # each claim under its verdict; one that waits on you is also under "you"
        if needs_you(st):
            by["you"].append(st)
        by[_verdict_group(st)].append(st)
    you = sum(1 for st in every if needs_you(st))
    total = len(every)
    proposed = conn.execute("SELECT COUNT(*) FROM claims WHERE status = 'proposed'").fetchone()[0]
    if not total:
        head = "No claims yet"
    elif you:
        head = f"{you} claim{'s' if you > 1 else ''} need{'' if you > 1 else 's'} you"
    elif proposed:
        head = f"{proposed} proposed claim{'s' if proposed != 1 else ''} wait for your decision"
    elif next_step:
        head = "Not audited yet"
    else:
        head = "Nothing waits on you"
    lede = ""
    if proposed:
        lede = (
            f"<p class='lede'>{proposed} claim{'s' if proposed != 1 else ''} the local model "
            "proposed wait for you to accept, edit or remove them. Nothing is audited until you "
            "accept it. <a href='/setup#claims'>Decide on Set up and run</a>.</p>"
        )
    elif next_step and not you:
        lede = f"<p class='lede'>Next: {e(next_step)} <a href='/setup'>Set up and run</a>.</p>"
    out = [
        f"<div class='pg-claims{_support_mark(states)}'>"
        f"<header class='hero'><h1>{e(head)}</h1>"
        "<span class='head-acts'>"
        + (_find_form(find) if total else "")
        + f"<a class='words' href='/help#words'>{icon('book')}What the words mean</a> "
        f"<a class='button' href='/claim/new'>{icon('plus')}Add a claim</a></span></header>" + lede
    ]
    if find:
        n = len(states)
        shown = f"{n} of {total} claims have" if n else f"None of the {total} claims has"
        out.append(
            f"<p class='found' role='status'>{shown} “{said(find)}” in the name or wording. "
            "<a href='/claims'>Show all claims</a></p>"
        )
    elif total:
        # the bar and its counts sum up the whole case, so a Find hides them rather than show
        # partial ones; the line above says how many matched
        out.append(_tally(by, total))
    if by["you"]:
        out.append(
            "<section class='group' id='you'><div class='ghead'><h2><span>Needs you</span></h2>"
            f"<span class='count you'>{len(by['you'])}</span></div><ul class='needcards'>"
            + "".join(_need_card(st, st.claim.id in page.changed) for st in by["you"])
            + "</ul></section>"
        )
    for g, name in VERDICT_GROUPS:
        if by[g]:
            # contradicted stays open: the key findings
            # (a Find opens Supported: a claim that matched is never left in a shut fold)
            folded = bool(by["you"]) and not find
            out.append(_group_section(g, name, by[g], folded, page.changed))
    removed = [c for c in pipeline.load_claims(conn, include_removed=True) if c.status == "removed"]
    if removed:
        out.append(
            "<p class='muted removed'>Removed claims: "
            + ", ".join(
                f"<a href='{e(link('/claim', id=c.id))}'>"
                f"{e(claim_name(conn, c.id, c.paragraph_id))}</a>"
                for c in removed
            )
            + "</p>"
        )
    out.append("</div>")
    return page.wrap("Claims queue", "".join(out), run_banner(conn, page, "/claims"))


# ---------------------------------------------------------------- claim


def _tier_badge(item: EvidenceItem, last_kind: str | None) -> str:
    tier = display_tier(item)
    if tier == ProvenanceTier.AI_REVIEWED:
        return "<span class='badge b-ai'>ai_reviewed: AI-reviewed, not confirmed</span>"
    if tier == ProvenanceTier.CONFIRMED and last_kind == "expert":
        return "<span class='badge b-conf'>confirmed: accepted by an expert</span>"
    return f"<span class='badge b-open'>{e(tier.value)}</span>"


def _decide_form(page: Page, item: EvidenceItem, decided: bool, back: str) -> str:
    reopen = "<button type='submit' name='status' value='open'>Reopen</button>" if decided else ""
    return page.form(
        "/evidence/decide",
        f"<input type='hidden' name='id' value='{e(item.id)}'>"
        "<input type='text' class='wide' name='reason' required maxlength='500' "
        "placeholder='Reason' aria-label='Reason'><br>"
        "<button type='submit' name='status' value='accepted'>Accept</button>"
        "<button type='submit' name='status' value='dismissed'>Dismiss</button>" + reopen,
        back=back,
        anchor=item.id,
    )


def _confirm_form(page: Page, item: EvidenceItem, back: str) -> str:
    """Rule 1b's finalizing step: one click accepts the contradiction with the expert's reason
    and re-runs the verdicts, so the claim becomes contradicted at once."""
    return page.form(
        "/evidence/confirm",
        f"<input type='hidden' name='id' value='{e(item.id)}'>"
        "<input type='text' class='wide' name='reason' required maxlength='500' "
        "placeholder='Reason' aria-label='Reason'><br>"
        "<button type='submit' name='status' value='accepted'>Confirm contradiction</button>"
        "<button type='submit' name='status' value='dismissed'>Dismiss</button>",
        back=back,
        anchor=item.id,
    )


def _acknowledge_form(page: Page, item: EvidenceItem, back: str) -> str:
    """The expert's acknowledgment of a withheld rationale (core/review/withheld.py)."""
    return page.form(
        "/rationale/acknowledge",
        f"<input type='hidden' name='id' value='{e(item.id)}'>"
        "<button type='submit'>Acknowledge the withheld rationale</button> <span class='muted'>"
        "Recorded in the audit log with this item, the word and the rationale's SHA-256. Needed "
        "before you confirm or override the claim's verdict.</span>",
        back=back,
        anchor=item.id,
    )


def review_words(conn: sqlite3.Connection, item: EvidenceItem) -> str:
    """The latest review of an item for the screen, as HTML: "Accepted by Dana: "agreed"". The
    report's review_label says the same with the stored reviewer id ("expert:Dana"); the screen
    names the expert as they entered their name and quotes their reason as theirs."""
    r = conn.execute(
        "SELECT reviewer_kind, reviewer, status, reason FROM evidence_reviews"
        " WHERE evidence_id = ? ORDER BY seq DESC LIMIT 1",
        (item.id,),
    ).fetchone()
    if r is None or r[0] == "ai":
        return review_label(conn, item)  # not reviewed, or the AI reviewer: as the report says
    kind, who, status, reason = r
    words = f": \u201c{said(reason)}\u201d" if reason and reason.strip() else ""
    if kind == "counsel":
        # work product for the lawyer, never an expert's acceptance
        what = {"counsel_accepted": "Accepted", "open": "Reopened"}[status]
        name = typed(str(who).removeprefix("counsel:"))
        return f"{what} by counsel {name}, not an expert{words}"
    what = {"accepted": "Accepted", "dismissed": "Dismissed", "open": "Reopened"}[status]
    return f"{what} by {typed(str(who).removeprefix('expert:'))}{words}"


def _neighbours(lines: list[ContextLine]) -> int:
    """The messages drawn around a record: its thread's lines other than the record's own."""
    return sum(1 for ln in lines if not ln.is_target)


def _kind_word(record_id: str) -> str:
    """What a row calls its record when it points at another item for the same one: a call or
    an attachment is never called a message."""
    return KIND_BY_PREFIX.get(record_id.split(":", 1)[0], "record")


def evidence_card(
    conn: sqlite3.Connection,
    page: Page,
    item: EvidenceItem,
    last_kind: str | None,
    back: str,
    found: dict[str, str] | None = None,
    claim_id: str | None = None,
    flagged: bool = False,
    run_id: str | None = None,
    confirm: bool = False,
    around: int = 0,
    threads: dict[str, list[str]] | None = None,
    challenged: frozenset[str] = frozenset(),
    around_link: bool = True,
    same_as: str | None = None,
    sources: screen_records.Sources | None = None,
    row: screen_records.Row | None = None,
    times: list[str] | None = None,
) -> str:
    """One evidence item as a card, on the item's own page (the claim page draws its items in
    the evidence viewer: _viewer_item).
    claim_id: the claim page shows the card; it then carries the optional label flag.
    same_as: the card above on the page for the same record (another assumption's item); this
    card then shows the verified quote and points up, rather than drawing the messages again.
    confirm: a contradiction waiting for the expert (rule 1b), shown with the confirm step.
    around: messages shown either side of the record, as a conversation (0: the quote only).
    threads: the page's cache of thread orders, so many cards read each thread once.
    challenged: the items the challenge step stored in the audit on screen, read once a page.
    around_link: the link to the item's own page (that page leaves it out).
    sources, row: the page's cache of files and zones and the record's row, when the page read
    every card's record in one call. times: gathers the times of the messages the card draws
    around the record, for the page's one note on how to read times.
    Once the expert has decided an item, its conversation and its decision form fold."""
    flag = ""
    if claim_id is not None:
        flag = _flag_label_form(page, claim_id, item, back, run_id)
    withheld = W.for_item(conn, item)
    settled = last_kind == "expert" and item.status != EvidenceStatus.OPEN and not confirm
    form = (
        _confirm_form(page, item, back)
        if confirm
        else _decide_form(page, item, last_kind == "expert", back)
    )
    shown, thread, drawn = _conversation(
        conn, item, 0 if same_as else around, threads, folded=settled, times=times
    )
    if same_as:
        shown += (
            f"<p class='ev-same'>The same {_kind_word(item.record_id)} as "
            f"<a href='#{e(same_as)}'>the item above</a>, "
            "judged here for this assumption.</p>"
        )
    # one line for the record: who, when and where it sits in the file. The messages drawn
    # above it already give the sender and the time. A forwarded copy's caution stays in view.
    sources = sources or screen_records.Sources(conn)
    row = row or screen_records.record_rows(conn, [item.record_id], strip=True, sources=sources)[0]
    rec = screen_records.line(
        conn,
        item.record_id,
        sources,
        place=(item.ref.source_id, item.ref.locator),
        shown=drawn,
        quoted=item.quote,
        row=row,
    )
    caution = screen_records.warning(conn, item.record_id, found)
    if caution:
        rec += f"<br><strong class='warn'>{caution}</strong>"
    if near := item_note(conn, item):
        rec += f"<br><strong>{near}</strong>"
    folds = ""  # a settled item's disclosures open on the card's last line
    if settled:
        folds = (
            thread
            + f"<details class='ev-change'><summary>Change your decision</summary>{form}</details>"
        )
        form = ""
    around_a = (
        f"<a class='ev-around' href='{e(link('/evidence', id=item.id))}'>Messages around it</a>"
        if around_link
        else ""
    )
    return (
        f"<div class='item' id='{e(item.id)}'>"
        f"<div class='ev-tags'>{_tags(item, last_kind, flagged, withheld, challenged)}</div>"
        + shown
        + f"<p class='ev-rec'>{rec}</p>"
        + (
            f"<p>{rationale_html(item, withheld)}</p>"
            + ("" if withheld.acknowledged else _acknowledge_form(page, item, back))
            if withheld
            else ""
        )
        + f"<p class='ev-review'><strong>Review:</strong> {review_words(conn, item)}</p>"
        + form
        + f"<div class='ev-foot'>{folds}"
        "<details class='more'><summary>Exported values and model note</summary>"
        # the card's time is the phone's local time; this keeps the export's own values, as
        # the report prints them
        + _exported(conn, item, found, row)
        + f"<p class='muted'>{e(labelled_by(conn, item.model_run_id))}."
        + ("" if withheld else f" {rationale_html(item, None)}")
        + "</p></details>"
        + f"{flag}{around_a}</div></div>"
    )


def _tags(item: EvidenceItem, last_kind: str | None, flagged: bool, withheld: W.Withheld | None,
          challenged: frozenset[str], decision: bool = False) -> str:  # fmt: skip
    """The item's stance and tier, and the marks that ask for attention. decision (a decided
    row): an item the expert dismissed says so beside its stance, since its tier does not and
    its review may be said once above the rows; an accepted item's tier already says it."""
    stance_cls = "b-against" if item.stance in AGAINST else "b-open"
    dismissed = decision and item.status == EvidenceStatus.DISMISSED
    return (
        f"<span class='badge {stance_cls}'>{e(STANCE_LABEL[item.stance])}</span>"
        f"{_tier_badge(item, last_kind)}"
        + ("<span class='badge b-dismissed'>dismissed by an expert</span>" if dismissed else "")
        + ("<span class='badge b-flag'>flagged by you</span>" if flagged else "")
        + ("<span class='badge b-withheld'>needs expert review</span>" if withheld else "")
        + (
            f"<span class='badge b-challenge'>{e(challenge.FOUND_MARK)}</span>"
            if item.id in challenged
            else ""
        )
    )


def _exported(
    conn: sqlite3.Connection,
    item: EvidenceItem,
    found: dict[str, str] | None,
    row: screen_records.Row | None = None,
) -> str:
    """The record's values as exported, as the report prints them, its place in the file in
    full and its ids: what the card's short line leaves out. row: the record's row, so an
    attachment's fold gives its message's exported line too."""
    return (
        f"<p><span class='ev-asx'>As exported:</span> "
        f"{record_line(conn, item.record_id, found)}{_carrier_line(conn, row)}</p>"
        f"<p class='muted'>{source_line(conn, item.ref.source_id, item.ref.locator)}</p>"
        f"<p><span class='mono'>{e(item.ref.source_id)} {e(item.ref.locator)} · "
        f"{e(item.record_id)}</span></p>"
    )


def _records_note(conn: sqlite3.Connection, source_id: str, records: int) -> str:
    """Why Records differs from the rows the coverage line says were imported: rows kept as
    accounts are not records, and one row can hold several records (a contact's two numbers).
    Escaped text, "" when they match; Set up shows it in the file row's Read more."""
    row = conn.execute(
        "SELECT payload_json FROM source_coverage WHERE source_id = ?", (source_id,)
    ).fetchone()
    try:
        tables = json.loads(row[0]).get("tables", []) if row else []
    except (ValueError, AttributeError):
        return ""
    imported = sum(int(t.get("rows_imported") or 0) for t in tables)
    if not imported or imported == records:
        return ""
    accounts = sum(int(t.get("rows_imported") or 0) for t in tables if t.get("kind") == "accounts")
    parts = []
    if accounts:
        parts.append(f"{accounts} account row{'s' if accounts != 1 else ''} kept as accounts")
    extra = records - (imported - accounts)
    if extra > 0:
        parts.append(f"{extra} more from rows that hold two or more records (a contact's numbers)")
    elif extra < 0:
        parts.append(f"{-extra} row{'s' if extra != -1 else ''} not stored as records")
    return e("; ".join(parts))


_EXCEL_ROW = re.compile(r"^(?P<sheet>.+)!(?P<row>\d+)$")


def source_line(conn: sqlite3.Connection, source_id: str, locator: str) -> str:
    """Where a record is in the original file, in full, in each card's fold (the card's own line
    says it shortly: ui/records.py): the file, then the sheet and spreadsheet row for an Excel
    report. The row is the spreadsheet's own row number, which is not the report's "#" column
    (a header row and title rows come before the first record)."""
    row = conn.execute("SELECT file_name, kind FROM sources WHERE id = ?", (source_id,)).fetchone()
    name, kind = (row[0], row[1]) if row else (source_id, "")
    m = _EXCEL_ROW.match(locator)
    if kind == "cellebrite_excel" and m:
        return (
            f"From {q(name)}, {q(m['sheet'])} sheet, spreadsheet row {e(m['row'])} "
            "(Excel's row number, not the report's # column)"
        )
    return f"From {q(name)}, at {e(locator)}"


def _conversation(
    conn: sqlite3.Connection,
    item: EvidenceItem,
    around: int,
    threads: dict[str, list[str]] | None = None,
    folded: bool = False,
    times: list[str] | None = None,
) -> tuple[str, str, bool]:
    """The verified quote, and with around > 0 the record among its neighbours: (shown, fold,
    drawn), drawn being True when the neighbours are in view (they give the sender and time).
    folded: the expert has decided the item, so the neighbours come back as a disclosure (fold)
    for the card's last line, and only the quote shows. times: gathers the neighbours' times,
    in view or folded, for the page's note on how to read them."""
    quote = f"<blockquote>{q(item.quote)}</blockquote>"
    lines = build_context(conn, item.record_id, around, threads=threads) if around else []
    if len(lines) < 2:  # no neighbours (a contact, a call): the quote says it all
        return quote, "", False
    if times is not None:
        times.extend(ln.local_time for ln in lines)
    thread = f"<div class='thread mini'>{_msgs(lines)}</div>"
    whole = any(ln.is_target and ln.body.strip() == item.quote.strip() for ln in lines)
    # the quote is the whole highlighted message: the bubble already shows it, word for word
    quoted = (
        "" if whole else f"<p class='quoted'><span class='muted'>Quoted:</span> {q(item.quote)}</p>"
    )
    if folded:
        quoted = quoted or quote  # the neighbours fold away; the quote itself stays in view
        return (
            quoted,
            f"<details class='ev-thread'><summary>The messages around it ({_neighbours(lines)})"
            f"</summary>{thread}</details>",
            False,
        )
    return thread + quoted, "", True


def _msgs(lines: list[ContextLine]) -> str:
    """Messages as chat bubbles. As a chat app does, a sender is named again only when the
    account on that side of the conversation changes, and always on the record under review;
    the bubble's side gives the direction, which also sits in the sender's hover title."""
    others = {ln.sender for ln in lines if ln.direction != "outgoing"}
    out: list[str] = []
    last: dict[str, tuple[str, str | None, str, str]] = {}
    for ln in lines:
        # an outgoing message to the one account seen answering here needs no "to"
        to = "" if others == {ln.to} else ln.to
        key = (ln.sender, ln.shown_as, to, ln.direction)
        side = "out" if ln.direction == "outgoing" else "in"  # as _msg draws it
        same = last.get(side) == key and shows_side(ln.direction) and not ln.is_target
        out.append(_msg(ln, to, same=same))
        last[side] = key
    return "".join(out)


def _msg(ln: ContextLine, to: str, same: bool = False) -> str:
    """One message as a chat bubble; the record under review is highlighted. same: the last
    bubble on this side has the same sender, so this one leaves the sender line off. to: the
    recipients, when the conversation shown does not already make them plain."""
    side = " out" if ln.direction == "outgoing" else ""
    tag = "<span class='cited'>This record</span>" if ln.is_target else ""
    who = (
        ""
        if same
        else f"<div class='who2' title='{e(ln.direction)}'>"
        + sender_words(ln.sender, ln.shown_as)
        + (f" to {q(to)}" if to else "")
        + direction_words(ln.direction)
        + "</div>"
    )
    return (
        f"<div class='msg{side}{' target' if ln.is_target else ''}{' cont' if same else ''}'>"
        + who
        + f"<div class='body'>{q(ln.body)}</div>"
        f"<div class='t'>{tag}{screen_records.when(ln.local_time)}</div></div>"
    )


# ---------------------------------------------------------------- flags (optional feedback)

FLAG_HELP = (
    "Optional. A flag goes into your flag summary for Mabillon's error log. It changes no "
    "verdict and nothing is sent."
)


def _choice_bar(
    name: str, legend: str, choices: Iterable[tuple[str, str]], checked: str | None = None
) -> str:
    """A short pick (a few words each) as one segmented bar of radios instead of a dropdown:
    every choice stays in view and the picked one is the white tab (ui/theme.py). checked=None:
    nothing is picked until the expert picks, and the form will not send without a pick."""
    need = "" if checked is not None else " required"
    opts = "".join(
        f"<label><input type='radio' name='{e(name)}' value='{e(v)}'"
        + (" checked" if v == checked else need)
        + f"><span>{e(text)}</span></label>"
        for v, text in choices
    )
    return (
        f"<fieldset class='choice'><legend>{e(legend)}</legend>"
        f"<span class='choice-bar'>{opts}</span></fieldset>"
    )


def _select(name: str, options: str, attrs: str = "") -> str:
    """A long pick stays a dropdown, drawn like the app's fields: the wrapper carries the
    chevron the page draws in place of the system's arrows (ui/theme.py)."""
    return f"<span class='select'><select name='{e(name)}'{attrs}>{options}</select></span>"


def _flag_fields(claim_id: str, kind: str, run_id: str | None) -> str:
    """run_id: the audit this page shows; a flag sent after it changed is refused."""
    return (
        f"<input type='hidden' name='claim' value='{e(claim_id)}'>"
        f"<input type='hidden' name='kind' value='{e(kind)}'>"
        f"<input type='hidden' name='seen_run' value='{e(run_id or '')}'>"
    )


def _note_field() -> str:
    return (
        f"<input type='text' class='wide' name='note' maxlength='{F.NOTE_MAX}' "
        "placeholder='Note (optional)'><br>"
    )


def _flag_label_form(
    page: Page,
    claim_id: str,
    item: EvidenceItem,
    back: str,
    run_id: str | None,
    folded: bool = True,
) -> str:
    """folded=False: the form sits inside a fold already (a decided row's), under a heading."""
    labels = {**{s.value: STANCE_LABEL[s] for s in Stance}, F.NOT_SURE: "Not sure"}
    form = page.form(
        "/flag/add",
        _flag_fields(claim_id, F.WRONG_LABEL, run_id)
        + f"<input type='hidden' name='evidence' value='{e(item.id)}'>"
        + _choice_bar(
            "should_be",
            "It should be",
            (
                (v, labels[v].capitalize())
                for v in (
                    F.NOT_SURE,
                    *(v for v in F.STANCE_CHOICES if v not in (item.stance.value, F.NOT_SURE)),
                )
            ),
            checked=F.NOT_SURE,
        )
        + _note_field()
        + "<button type='submit'>Save flag</button>",
        back=back,
        anchor=item.id,
    )
    if not folded:
        return f"<p class='ev-sub'>Flag this label</p>{form}"
    return f"<details class='flag'><summary>Flag this label</summary>{form}</details>"


def _flag_verdict_form(conn: sqlite3.Connection, page: Page, st: ClaimState, back: str) -> str:
    labels = {v.value: v.value.capitalize() for v in Verdict} | {F.NOT_SURE: "Not sure"}
    d = st.decision
    gave = F.baker_verdict(conn, st.claim.id, st.run_id, d.verdict.value) if d else None
    return "<p class='ev-sub'>Flag this verdict</p>" + page.form(
        "/flag/add",
        _flag_fields(st.claim.id, F.VERDICT, st.run_id)
        + _choice_bar(
            "should_be",
            "It should be",
            (
                (v, labels[v])
                for v in (
                    F.NOT_SURE,
                    *(v for v in F.VERDICT_CHOICES if v not in (F.NOT_SURE, gave)),
                )
            ),
            checked=F.NOT_SURE,
        )
        + _note_field()
        + "<button type='submit'>Save flag</button>",
        back=back,
        anchor="verdict",
    )


def _flag_missed_form(page: Page, st: ClaimState, back: str) -> str:
    return "<p class='ev-sub'>Flag a record Mabillon missed</p>" + page.form(
        "/flag/add",
        _flag_fields(st.claim.id, F.MISSED_RECORD, st.run_id)
        + f"<input type='text' class='wide' name='record' maxlength='{F.RECORD_MAX}' "
        "placeholder='Where it is, for example the file and row (optional)'><br>"
        + _note_field()
        + "<button type='submit'>Save flag</button>",
        back=back,
        anchor="flag-missed",
    )


def _irrelevant_list(
    conn: sqlite3.Connection,
    items: list[EvidenceItem],
    flagged: set,
    withheld: set,
    sources: screen_records.Sources,
    of: dict[str, screen_records.Row],
) -> str:
    """Records the model labeled irrelevant, folded away; each opens on its own page, where a
    wrong 'irrelevant' can be flagged and a withheld rationale acknowledged. The list opens by
    itself while one of its rationales is withheld. of: each record's row, read once a page."""
    # in short: the exported values are on the item's own page, one click away
    # every item shows its tier: once above the list when they share it, else on each row
    tiers = {display_tier(x) for x in items}
    one = next(iter(tiers)) if len(tiers) == 1 else None
    rows = "".join(
        f"<li>{q(x.quote)} · "
        + screen_records.line(conn, x.record_id, sources, quoted=x.quote, row=of.get(x.record_id))
        + ("" if one else f" · tier {e(display_tier(x).value)}")
        + " · "
        f"<a href='{e(link('/evidence', id=x.id))}'>Open, or flag this label</a>"
        + (" <span class='badge b-flag'>flagged by you</span>" if x.id in flagged else "")
        + (" <span class='badge b-withheld'>needs expert review</span>" if x.id in withheld else "")
        + "</li>"
        for x in items
    )
    # how to read the lines' times and Excel rows; left out when no line gives either
    how = screen_records.note((of[x.record_id] for x in items if x.record_id in of), sources)
    tier = f"Tier: {e(one.value)}, for every record." if one else ""
    how = " ".join(x for x in (tier, how) if x)
    return _fold(
        "list",
        f"{len(items)} retrieved records were labeled irrelevant",
        (f"<p class='muted cited-note'>{how}</p>" if how else "") + f"<ul>{rows}</ul>",
        "irrelevant",
        opened=any(x.id in withheld for x in items),
    )


def _flag_target(f: F.Flag) -> str:
    if f.kind == F.WRONG_LABEL:
        was = e(f.at_flag.get("stance") or "?")
        # the viewer shows one item at a time: the link opens the page on this one
        here = e(link("/claim", id=f.claim_id, item=f.evidence_id or ""))
        return (
            f"label {was} on <a href='{here}#{e(f.evidence_id)}'>this item</a>, should be "
            f"{e(f.should_be)}"
        )
    if f.kind == F.VERDICT:
        return f"verdict {e(f.at_flag.get('verdict') or 'none')}, should be {e(f.should_be)}"
    return f"record: {said(f.record)}" if f.record else "a record (place not given)"


def _flags_section(page: Page, items: list[F.Flag], back: str, run_id: str | None) -> str:
    if not items:
        return ""
    rows = []
    for f in items:
        note = f" Note: {said(f.note)}" if f.note else ""
        rows.append(
            f"<li><strong>{e(F.KINDS[f.kind])}</strong>: "
            + _flag_target(f)
            + f".{note} <span class='muted'>{typed(screen_records.by(f.actor))}, "
            + screen_records.stamp(f.at_utc)
            + (", made on an earlier run" if f.at_flag.get("run_id") != run_id else "")
            + "</span>"
            + page.form(
                "/flag/withdraw",
                f"<input type='hidden' name='flag' value='{e(f.id)}'>"
                "<button type='submit'>Withdraw</button>",
                cls="inline",
                back=back,
                anchor="flags",
            )
            + "</li>"
        )
    return (
        f"<h2 id='flags'>Your flags on this claim ({len(items)})</h2>"
        f"<p class='muted'>{e(FLAG_HELP)}</p><ul class='flags'>{''.join(rows)}</ul>"
    )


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


COUNSEL_GROUP = "Accepted by counsel, awaiting your decision"
DECIDED_GROUP = "Evidence the expert already decided"


def _groups(st: ClaimState) -> list[tuple[str, list[EvidenceItem]]]:
    groups: dict[str, list[EvidenceItem]] = {
        CONTRADICTION_FOUND: [],
        "AI-accepted, awaiting your decision": [],
        COUNSEL_GROUP: [],
        "Supporting, not reviewed": [],
        "Contradicting or complicating": [],
        "Dismissed by the AI reviewer, not reviewed by you": [],
        DECIDED_GROUP: [],
    }
    for x in st.evidence:
        if x.stance == Stance.IRRELEVANT:
            continue
        by_expert = st.last_reviewer.get(x.id) == "expert" and x.status != EvidenceStatus.OPEN
        if by_expert:
            groups[DECIDED_GROUP].append(x)
        elif st.contradiction_found and st.to_confirm(x):
            groups[CONTRADICTION_FOUND].append(x)
        elif x.stance in AGAINST:
            groups["Contradicting or complicating"].append(x)
        elif x.status == EvidenceStatus.AI_ACCEPTED:
            groups["AI-accepted, awaiting your decision"].append(x)
        elif x.status == EvidenceStatus.COUNSEL_ACCEPTED:
            # counsel's acceptance is work product, never an expert's: it waits for the expert
            groups[COUNSEL_GROUP].append(x)
        elif x.status == EvidenceStatus.DISMISSED:
            groups["Dismissed by the AI reviewer, not reviewed by you"].append(x)
        else:
            groups["Supporting, not reviewed"].append(x)
    return [(k, v) for k, v in groups.items() if v]


def _selection_note(conn: sqlite3.Connection, st: ClaimState) -> str:
    """What the selection audit found around the quotes of the claim's paragraph, and what a
    larger source of the same phone holds near the claim's records that a curated report does
    not, if anything."""
    audit = selection_audit(conn, paragraph_id=st.claim.paragraph_id)
    # The Selection tab lists the claims that are not removed, so a removed claim has no list
    # to link to.
    paired = (
        ""
        if st.claim.status.value == "removed"
        else claim_line(
            paired_check(conn, [st], audit),
            st.claim.id,
            "/selection",
        )
    )
    units = audit.of("document")
    if not units:
        return paired
    note = claim_note(units[0], f"/selection#{selection_anchor(units[0].id)}", audit.same)
    return (note or "") + paired


def _fold(lead: str, label: str, body: str, id_: str = "", opened: bool = False) -> str:
    """One labeled fold of the claim page's "More about this claim" card: an icon, the label
    (HTML), and the chevron at the right edge. "" when it has nothing to hold."""
    if not body:
        return ""
    return (
        f"<details class='fold'{f' id={id_!r}' if id_ else ''}{' open' if opened else ''}>"
        f"<summary>{icon(lead)}<span>{label}</span>{icon('down')}</summary>"
        f"<div class='body'>{body}</div></details>"
    )


def _claim_nav(conn: sqlite3.Connection, st: ClaimState) -> tuple[str, str]:
    """The claim page's top row: back to every claim, the claim before and after this one in the
    document's order with its place ("C16 of 23"), and the next claim that waits on the expert
    (needs_you, in the Claims page's order: most urgent first, wrapping after this one). Also
    that next claim's link on its own, for the foot of the page. No list of claims: that is
    the Claims page."""
    states = claim_states(conn)
    ids = [s.claim.id for s in states]
    here = ids.index(st.claim.id) if st.claim.id in ids else None

    def arrow(s: ClaimState | None, word: str, name: str) -> str:
        if s is None:
            return f"<span class='arr off' aria-hidden='true'>{icon(name)}</span>"
        rel = "prev" if word == "Previous" else "next"  # the claims in order, with no script
        return (
            f"<a rel='{rel}' class='arr' href='{e(link('/claim', id=s.claim.id))}' "
            f"aria-label='{word} claim, {e(s.name)}' title='{word}: {e(s.name)}'>{icon(name)}</a>"
        )

    if here is None:  # a removed claim: it has no place among the claims
        pager = (
            f"<span class='pager'><span class='pos' aria-current='page'>{e(st.name)}</span></span>"
        )
    else:
        before = states[here - 1] if here else None
        after = states[here + 1] if here + 1 < len(states) else None
        pager = (
            "<span class='pager'>"
            + arrow(before, "Previous", "left")
            + f"<span class='pos' aria-current='page'>{e(st.name)} of {len(states)}</span>"
            + arrow(after, "Next", "right")
            + "</span>"
        )
    waiting = [
        s
        for s in sorted(states, key=lambda s: (s.priority, claim_sort_key(s.claim.id)))
        if needs_you(s)
    ]
    at = next((i for i, s in enumerate(waiting) if s.claim.id == st.claim.id), None)
    if at is not None:
        waiting = waiting[at + 1 :] + waiting[:at]
    nextup = ""
    if waiting:
        nextup = (
            f"<a class='nextup' href='{e(link('/claim', id=waiting[0].claim.id))}'>"
            f"Next needing you: {e(waiting[0].name)}{icon('forward')}</a>"
        )
    return (
        "<nav class='crumbs' aria-label='Claims, one at a time'>"
        f"<a class='back' href='/claims'>{icon('back')}All claims</a>{pager}{nextup}</nav>",
        nextup,
    )


def _limit_chip(conn: sqlite3.Connection, st: ClaimState) -> tuple[str, str]:
    """The claim's format notices (the report's: claim_format_notices) as (chip, in view).
    An untested export format is a chip beside the verdict that opens every notice in full,
    word for word; notices that name no untested format stay in view as they were."""
    notices = claim_format_notices(conn, st)
    n = notices.count("<p class='format-notice")
    untested = notices.count("<p class='format-notice warn'")
    if not untested:
        return "", _claim_notices(conn, st)
    head = (
        f"<p><strong>{untested} of {n} files come from an untested export format</strong></p>"
        if n > 1
        else ""
    )
    return (
        f"<details class='limit'><summary>{icon('flask')}Limit: untested export format"
        f"{icon('down')}</summary><div class='limit-body'>{head}{notices}</div></details>",
        "",
    )


def _src_crumbs(sources: screen_records.Sources, source_id: str, locator: str) -> str:
    """Where a record sits in its file, as steps: the file, then the sheet and the Excel row
    for an Excel report, else the place as the importer wrote it."""
    name = q(sources.get(source_id)[0])
    m = _EXCEL_ROW.match(locator)
    if sources.sheet(source_id, locator) is not None and m:
        steps = [name, f"{q(m['sheet'])} sheet", f"Excel row {e(m['row'])}"]
    else:
        steps = [name, f"at <span class='mono'>{e(locator)}</span>"]
    return (
        f"<span class='v-src'>{icon('table')}"
        + "".join(f"<span>{step}</span>" for step in steps)
        + "</span>"
    )


def _bubbles(lines: list[ContextLine], target_who: str = "", app: str = "") -> str:
    """The evidence viewer's conversation: every message carries its sender, its direction in
    words and its full time, and the record under review is marked "This record". target_who:
    the record's own sender line with the account's display name from the source ("+1212...
    (account name Ilya)"), as the record's row gives it. app: the thread's app, named in the
    viewer's header, so the senders leave it off."""
    others = {ln.sender for ln in lines if ln.direction != "outgoing"}
    out: list[str] = []
    for ln in lines:
        # an outgoing message to the one account seen answering here needs no "to"
        to = "" if others == {ln.to} else ln.to
        who = (
            target_who
            if ln.is_target and target_who
            else sender_words(ln.sender, ln.shown_as, app or None)
        )
        own = ""
        if who.endswith(" (this phone)"):
            who = who.removesuffix(" (this phone)")
            own = "<span class='own'>this phone</span>"
        if ln.direction == "outgoing":
            way = f"{icon('sent')}Sent"
        elif ln.direction == "incoming":
            way = f"{icon('received')}Received"
        else:
            way = f"direction {e(ln.direction)}"
        pin = f"<span class='cited'>{icon('pin')}This record</span>" if ln.is_target else ""
        side = " out" if ln.direction == "outgoing" else ""
        out.append(
            f"<li class='msg{side}{' target' if ln.is_target else ''}'>"
            f"<div class='who2' title='{e(ln.direction)}'>{pin}<span>{who}"
            + (f" to {q(to)}" if to else "")
            + f"</span>{own}<span class='way'>{way}</span></div>"
            f"<div class='body'>{q(ln.body)}</div>"
            f"<div class='t'>{screen_records.when(ln.local_time)}</div></li>"
        )
    return f"<ol class='msgs'>{''.join(out)}</ol>"


RECORD_ICON = {"msg": "chat", "call": "phone", "contact": "user", "att": "doc"}
NO_PART = "No part listed above"  # an item whose assumption is not on the claim's list


def _decided_by(conn: sqlite3.Connection, item: EvidenceItem) -> tuple[str, str]:
    """Who last decided an item, with their role, and their reason, both as HTML: ("Dismissed
    by an expert: Dana", the reason as typed). Counsel's acceptance keeps its own words: work
    product, never an expert's. An item nobody but the AI reviewer has touched reads as the
    report says it (review_label), with no reason apart."""
    r = conn.execute(
        "SELECT reviewer_kind, reviewer, status, reason FROM evidence_reviews"
        " WHERE evidence_id = ? ORDER BY seq DESC LIMIT 1",
        (item.id,),
    ).fetchone()
    if r is None or r[0] == "ai":
        return review_label(conn, item), ""
    kind, who, status, reason = r
    words = f"\u201c{said(reason)}\u201d" if reason and reason.strip() else ""
    if kind == "counsel":
        what = {"counsel_accepted": "Accepted", "open": "Reopened"}[status]
        return f"{what} by counsel {typed(str(who).removeprefix('counsel:'))}, not an expert", words
    what = {"accepted": "Accepted", "dismissed": "Dismissed", "open": "Reopened"}[status]
    return f"{what} by an expert: {typed(str(who).removeprefix('expert:'))}", words


def _review_state(conn: sqlite3.Connection, item: EvidenceItem, confirm: bool) -> str:
    """An open item's review state as a chip, in the words its group carried: what waits on the
    expert is the accent chip; the AI reviewer's and counsel's sorting keep their own look and
    never the confirmed one."""
    if confirm:
        return f"<span class='badge b-todo'>{e(CONTRADICTION_FOUND)}</span>"
    if item.status == EvidenceStatus.AI_ACCEPTED:
        return "<span class='badge b-ai'>AI-accepted, awaiting your decision</span>"
    if item.status == EvidenceStatus.COUNSEL_ACCEPTED:
        return f"<span class='badge b-counsel'>{e(COUNSEL_GROUP)}</span>"
    if item.status == EvidenceStatus.DISMISSED:
        return "<span class='badge b-ai'>Dismissed by the AI reviewer, not reviewed by you</span>"
    if review_label(conn, item) != "Not reviewed":
        return "<span class='badge b-todo'>Reopened</span>"
    return "<span class='badge b-todo'>Not reviewed</span>"


def _rec_line(
    conn: sqlite3.Connection,
    item: EvidenceItem,
    sources: screen_records.Sources,
    row: screen_records.Row,
) -> str:
    """The record's one line of facts (who, when, where in the file), as the rows give it."""
    return screen_records.line(
        conn,
        item.record_id,
        sources,
        place=(item.ref.source_id, item.ref.locator),
        quoted=item.quote,
        row=row,
    )


def _viewer_item(
    conn: sqlite3.Connection,
    page: Page,
    st: ClaimState,
    item: EvidenceItem,
    n: int,
    total: int,
    part: str,
    part_n: int,
    picked: bool,
    found: dict[str, str] | None,
    flagged: bool,
    threads: dict[str, list[str]],
    challenged: frozenset[str],
    sources: screen_records.Sources,
    row: screen_records.Row | None,
    times: list[str],
    confirm: bool = False,
    decided: bool = False,
) -> str:
    """One evidence item in the claim page's viewer: a radio input, then the item's card. Every
    item is in the page, so each form works; the stylesheet shows only the one whose radio is
    checked, and with no stylesheet they stack. The card names the record's thread and file,
    its place among the items ("1 of 2", with labels that pick the item before and after), its
    stance and review state; then the record in its conversation, pinned and marked; the
    record's tier and place in the file with the values as exported folded; and the docked
    review bar: the part the item is judged for, in full, the instruction, and the reason field
    with Accept and Dismiss. n, total: its place. part: that part's wording (HTML), part_n
    its row in "What has to be true" (0: none). picked: this item's radio starts checked.
    decided: an item an expert accepted, shown when nothing waits on the expert: read only,
    with a link to its row under "Already decided", where the decision can be changed."""
    cid = st.claim.id
    back = link("/claim", id=cid)
    # a form that leaves the item open (a flag, an acknowledgment) comes back to this item
    back_here = link("/claim", id=cid, item=item.id)
    withheld = W.for_item(conn, item)
    row = row or screen_records.record_rows(conn, [item.record_id], strip=True, sources=sources)[0]
    prefix = item.record_id.split(":", 1)[0]
    is_msg = prefix == "msg"
    lines = build_context(conn, item.record_id, AROUND, threads=threads)
    drawn = len(lines) >= 2
    file_name = q(sources.get(item.ref.source_id)[0])
    if row.thread:
        title = f"{q(row.app)} thread {screen_records.titled(row.title)}"
    else:
        title = e(_kind_word(item.record_id).capitalize())
    sub = f"<span>{file_name}</span>" + (
        f"<span>{e(challenge.FOUND_MARK)}</span>" if item.id in challenged else ""
    )
    stance_cls = "b-against" if item.stance in AGAINST else "b-open"
    state = (
        "<span class='badge b-decided'>Accepted by an expert</span>"
        if decided
        else _review_state(conn, item, confirm)
    )
    labels = (
        f"<span class='badge {stance_cls}'>{e(STANCE_LABEL[item.stance])}</span>{state}"
        + ("<span class='badge b-flag'>flagged by you</span>" if flagged else "")
        + ("<span class='badge b-withheld'>needs expert review</span>" if withheld else "")
    )
    before, after = (n - 1 or total), (n % total + 1)

    def step(to: int, word: str, name: str, off: bool) -> str:
        if off:
            return f"<span class='arr off' aria-hidden='true'>{icon(name)}</span>"
        return (
            f"<label class='arr' for='pick-{to}' title='{word} item'>"
            f"<span class='vh'>{word} item</span>{icon(name)}</label>"
        )

    pager = (
        ""
        if total == 1
        else (
            f"<span class='pager' role='group' aria-label='Item {n} of {total}'>"
            + step(before, "Previous", "left", n == 1)
            + f"<span class='pos'>{n} of {total}</span>"
            + step(after, "Next", "right", n == total)
            + "</span>"
        )
    )
    head = (
        "<header class='v-head'>"
        f"<div class='v-title'><span class='app'>{icon(RECORD_ICON.get(prefix, 'doc'))}</span>"
        f"<div><b>{title}</b><span class='sub'>{sub}</span></div></div>"
        f"<span class='v-lab'>{labels}</span>{pager}</header>"
    )
    own_page = e(link("/evidence", id=item.id))
    if drawn:
        times.extend(ln.local_time for ln in lines)
        # the quote is the whole pinned message unless it says otherwise. A call's or an
        # attachment's bubble is its text after a mark ("[call] ..."): the quote is in it whole
        whole = any(
            ln.is_target
            and (
                ln.body.strip() == item.quote.strip()
                or (not is_msg and ln.body.strip().endswith(item.quote.strip()))
            )
            for ln in lines
        )
        quoted = (
            ""
            if whole
            else f"<p class='quoted'><span class='muted'>Quoted:</span> {q(item.quote)}</p>"
        )
        thread = (
            f"<div class='v-thread'><a class='earlier' href='{own_page}'>{icon('arrow-up')}"
            "More of this conversation</a>"
            + _bubbles(lines, row.who.removesuffix(f" · {e(row.way)}") if is_msg else "", row.app)
            + quoted
            # a call or an attachment among the messages near it keeps its own line of facts
            + ("" if is_msg else f"<p class='ev-rec'>{_rec_line(conn, item, sources, row)}</p>")
            + "</div>"
        )
    else:
        # no neighbours (a contact, a call, a lone message): the quote and the record's line
        rec = _rec_line(conn, item, sources, row)
        thread = (
            f"<div class='v-thread solo'><blockquote class='v-quote'>{q(item.quote)}</blockquote>"
            f"<p class='ev-rec'>{rec}</p>"
            f"<p class='ev-own'><a href='{own_page}'>Open this item on its own page</a></p></div>"
        )
    caution = screen_records.warning(conn, item.record_id, found)
    facts = (
        f"<div class='v-facts'>{_tier_badge(item, st.last_reviewer.get(item.id))}"
        + _src_crumbs(sources, item.ref.source_id, item.ref.locator)
        + (f"<strong class='warn'>{caution}</strong>" if caution else "")
        + (f"<strong>{near}</strong>" if (near := item_note(conn, item)) else "")
        + "<details class='more'><summary>Exported values and model note</summary>"
        # the card's time is the phone's local time; this keeps the export's own values, as
        # the report prints them
        + _exported(conn, item, found, row)
        + f"<p class='muted'>{e(labelled_by(conn, item.model_run_id))}."
        + ("" if withheld else f" {rationale_html(item, None)}")
        + "</p></details>"
        + ("" if decided else _flag_label_form(page, cid, item, back_here, st.run_id))
        + "</div>"
    )
    held = ""
    if withheld:  # a withheld rationale stays in view, with its acknowledgment
        held = (
            f"<div class='v-held'><p>{rationale_html(item, withheld)}</p>"
            + ("" if withheld.acknowledged else _acknowledge_form(page, item, back_here))
            + "</div>"
        )
    judged = f"<p class='for'><span class='lbl'>Judged for</span> <b>{part}</b></p>"
    if decided:
        review = (
            f"<div class='v-review'>{judged}"
            f"<p class='ev-review'><strong>Review:</strong> {review_words(conn, item)}</p>"
            f"<p class='hint'><a href='#{e(item.id)}'>Change your decision</a>, under Already "
            "decided.</p></div>"
        )
    else:
        stance = e(STANCE_LABEL[item.stance])
        verb = "Confirm contradiction" if confirm else "Accept"
        said_ = review_words(conn, item)
        # a count reads a dismissed record as one that does not belong to it (rule 3g)
        counts = any(
            a.id == item.assumption_id and a.params.count_op is not None for a in st.assumptions
        )
        how = (
            f"{verb} if this record is one of those the part above counts; Dismiss if it is not."
            if counts and item.stance is Stance.SUPPORTS
            else f"{verb} if this record {stance} the part above; Dismiss if it does not."
        )
        form = (
            _confirm_form(page, item, back)
            if confirm
            else _decide_form(page, item, st.last_reviewer.get(item.id) == "expert", back)
        )
        review = (
            f"<div class='v-review'>{judged}"
            + (
                f"<p class='ev-review'><strong>Review:</strong> {said_}</p>"
                if said_ != "Not reviewed"
                else ""
            )
            + f"<p class='hint'>{how}</p>"
            f"<div class='row'>{form}"
            + (
                f"<label class='nextitem' for='pick-{after}'>Next item{icon('right')}</label>"
                if total > 1
                else ""
            )
            + "</div></div>"
        )
    # an accepted item's id stays on its row under "Already decided"
    anchor = "" if decided else f" id='{e(item.id)}'"
    return (
        f"<input type='radio' class='vpick i{n} p{part_n}' name='vpick' id='pick-{n}'"
        f"{' checked' if picked else ''} aria-label='Show item {n} of {total}'>"
        f"<article class='v-item'{anchor} aria-label='Item {n} of {total}'>"
        f"{head}{thread}{facts}{held}{review}</article>"
    )


def _decided_rows(
    conn: sqlite3.Connection,
    page: Page,
    st: ClaimState,
    items: list[EvidenceItem],
    parts: dict[str, str],
    found: dict[str, str] | None,
    flagged: set[str | None],
    threads: dict[str, list[str]],
    challenged: frozenset[str],
    sources: screen_records.Sources,
    of: dict[str, screen_records.Row],
    times: list[str],
) -> str:
    """The items an expert has decided, under "Already decided": one card per record, the record
    shown once (its words, who sent it when, where it sits in the file), then one row per part
    it was judged for, with that part's full wording, the item's stance and tier, and who
    decided it, with their role. When every item was judged for the same part, its wording is
    said once above the cards and not on each row. The reason, the form to change the decision,
    the values as exported, the model's note and the label flag fold under the row. Nothing is
    dropped. A withheld rationale or a forwarded copy's caution stays in view."""
    if not items:
        return ""
    back = link("/claim", id=st.claim.id)
    order = {aid: i for i, aid in enumerate(parts)}  # the rows follow the checklist's order
    # every item judged for the same part: its wording is said once under the heading, not on
    # each row. Two parts or more, and each row names its own in full.
    one_part = len(items) > 1 and len({x.assumption_id for x in items}) == 1
    by_record: dict[str, list[EvidenceItem]] = {}
    for x in items:
        by_record.setdefault(x.record_id, []).append(x)
    cards: list[str] = []
    for rid, group in by_record.items():
        first = group[0]
        row = of.get(rid) or screen_records.record_rows(conn, [rid], strip=True, sources=sources)[0]
        is_msg = rid.startswith("msg:")
        lines = build_context(conn, rid, AROUND, threads=threads)
        times.extend(ln.local_time for ln in lines)
        around = (
            "<details class='ev-thread'><summary>The messages around it "
            f"({_neighbours(lines)})</summary>"
            + _bubbles(lines, row.who.removesuffix(f" · {e(row.way)}") if is_msg else "", row.app)
            + "</details>"
            if len(lines) >= 2
            else ""
        )
        # a quote that is part of its message says so: beside the sender and the time it would
        # otherwise read as the whole message
        body = next((ln.body for ln in lines if ln.is_target), None)
        rows: list[str] = []
        said_quotes = {x.quote.strip() for x in group}
        one_quote = len(said_quotes) == 1
        group.sort(key=lambda x: order.get(x.assumption_id or "", len(order)))
        for i, x in enumerate(group, 1):
            back = link("/claim", id=st.claim.id, item=x.id)  # Reopen opens this item
            withheld = W.for_item(conn, x)
            who, reason = _decided_by(conn, x)
            stance_cls = "b-against" if x.stance in AGAINST else "b-open"
            tags = (
                f"<span class='badge {stance_cls}'>{e(STANCE_LABEL[x.stance])}</span>"
                f"{_tier_badge(x, 'expert')}"
                + ("<span class='badge b-flag'>flagged by you</span>" if x.id in flagged else "")
                + ("<span class='badge b-withheld'>needs expert review</span>" if withheld else "")
                + (
                    f"<span class='badge b-challenge'>{e(challenge.FOUND_MARK)}</span>"
                    if x.id in challenged
                    else ""
                )
            )
            dismissed = x.status == EvidenceStatus.DISMISSED
            rec = screen_records.line(
                conn, rid, sources, place=(x.ref.source_id, x.ref.locator), quoted=x.quote, row=row
            )
            rows.append(
                f"<li id='{e(x.id)}'><span class='n'>{i}</span>"
                + (
                    ""
                    if one_part
                    else f"<span class='nm'>{parts.get(x.assumption_id or '', NO_PART)}</span>"
                )
                + f"<span class='tags'>{tags}</span>"
                # each row says its own quote when the record's rows do not all quote the same
                + ("" if one_quote else f"<p class='ev-q'>Quoted: {q(x.quote)}</p>")
                + (
                    f"<p class='ev-rec'><strong>{near}</strong></p>"
                    if (near := item_note(conn, x))
                    else ""
                )
                + (
                    f"<div class='v-held'><p>{rationale_html(x, withheld)}</p>"
                    + ("" if withheld.acknowledged else _acknowledge_form(page, x, back))
                    + "</div>"
                    if withheld
                    else ""
                )
                + f"<details class='why'><summary>{icon('x-ring' if dismissed else 'check-ring')}"
                f"<span class='by'>{who}</span><span class='tog'>Reason and details"
                f"{icon('down')}</span></summary>"
                + (f"<p class='reason'>{reason}</p>" if reason else "")
                + f"<p class='ev-sub'>Change your decision</p>{_decide_form(page, x, True, back)}"
                + "<p class='ev-sub'>Exported values and model note</p>"
                + f"<p>{rec}</p>"
                + _exported(conn, x, found, row)
                + f"<p class='muted'>{e(labelled_by(conn, x.model_run_id))}."
                + ("" if withheld else f" {rationale_html(x, None)}")
                + "</p>"
                + f"<p><a href='{e(link('/evidence', id=x.id))}'>Open this item on its own page, "
                "with more of the conversation</a></p>"
                + _flag_label_form(page, st.claim.id, x, back, st.run_id, folded=False)
                + "</details></li>"
            )
        part_quote = (
            rid.startswith("msg:") and body is not None and body.strip() != first.quote.strip()
        )
        mark = "<span class='muted'>Quoted:</span> " if part_quote else ""
        caution = screen_records.warning(conn, rid, found)
        rec = screen_records.line(
            conn,
            rid,
            sources,
            place=(first.ref.source_id, first.ref.locator),
            quoted=first.quote,
            row=row,
        )
        out_ = " out" if row.thread and "this phone" in row.who else ""
        cards.append(
            f"<div class='d-card'><div class='d-rec{out_}{' msg' if row.thread else ''}'>"
            + (f"<p class='ev-q'>{mark}{q(first.quote)}</p>" if one_quote else "")
            + f"<p class='ev-rec'>{rec}</p>"
            + (f"<p class='ev-rec'><strong class='warn'>{caution}</strong></p>" if caution else "")
            + around
            + f"</div><ol class='d-rows'>{''.join(rows)}</ol></div>"
        )
    n, recs = len(items), len(by_record)
    shared = (
        f"<p class='d-part'>All {n} judged for: "
        f"{parts.get(items[0].assumption_id or '', NO_PART)}</p>"
        if one_part
        else ""
    )
    return (
        "<section class='decided' id='decided'><div class='h2row'><h2>Already decided</h2>"
        f"<span class='meta'>{n} item{'' if n == 1 else 's'} on {recs} "
        f"record{'' if recs == 1 else 's'}</span></div>{shared}{''.join(cards)}</section>"
    )


def claim_page(conn: sqlite3.Connection, page: Page, claim_id: str, item: str = "") -> str | None:
    """One claim, as an argument beside its evidence. Left: where the claim is in the document,
    the claim as the headline, the verdict with its reason and limits, then "What has to be
    true", one row per assumption. Right: the evidence viewer, one open item at a time, with
    the reason field, Accept and Dismiss docked under the record. Under the checklist: the
    items already decided, then every other section of the claim as one card of labeled folds.
    item: the evidence item the viewer opens on (a form that leaves an item open comes back to
    it); the first open item otherwise."""
    st = claim_state(conn, claim_id)
    if st is None:
        return None
    back = link("/claim", id=claim_id)
    c, d = st.claim, st.decision
    crumbs, nextup = _claim_nav(conn, st)
    wording = f"wording {e(c.status.value)}" + (
        " by the expert" if c.model_run_id is None else " (model-proposed)"
    )
    settled = c.status.value == "accepted" and c.model_run_id is None
    head = [
        crumbs,
        f"<p class='loc'>{icon('doc')}<span>{e(st.where)}</span>"
        f"<span>{e(c.claim_type.value.replace('_', ' '))}</span>"
        # a wording the expert has not accepted says so beside the claim; an accepted one keeps
        # its state on the Edit fold
        + (f"<span>{wording}</span>" if settled is False else "")
        + "</p>",
        f"<h1 class='claimtext'>{q(c.text)}</h1>",
    ]
    # ---- the verdict: the stamp with its signed name, the reason, and every limit
    chip, notices = _limit_chip(conn, st)
    verdict = [
        "<section class='vcard' id='verdict' aria-label='Verdict'><div class='vhead'>"
        f"<h2 class='vh'>Verdict</h2><span class='verdict {_vcls(st)}'>{e(st.label)}</span>"
        f"{chip}</div>"
    ]
    # the standing "not yet confirmed" reminder is the Confirm fold's job; an untested claim's
    # why and the agent's proposal each show in full beside the claim
    needs = [
        t
        for t in _you_lines(st)
        if not (st.untested and (t.startswith("Not tested:") or t == AGENT_STEP))
    ]
    if needs:
        verdict.append("<ul class='needs'>" + "".join(f"<li>{e(t)}</li>" for t in needs) + "</ul>")
    gaps = _gap_lines(st)  # the same lines as the report
    verdict.append(gaps)
    verdict += [f"<div class='gap'>{e(step)}</div>" for step in st.open_steps()]
    verdict.append(_coverage_lines(conn, st))  # an absence claim: what was searched, in view
    verdict.append(notices)
    verdict.append(forwarded_warning(conn, st))
    verdict.append(mixed_app_note(conn, st))
    tech = ""
    if d is not None:
        # the plain reasons answer "why": they are the verdict's reason when no line above
        # gives one, and fold under it when one does
        why_html = _why(conn, st, d)
        if needs or gaps:
            n_why = why_html.split("<details", 1)[0].count("<li>")
            verdict.append(
                f"<details class='why-tech why-all'><summary>Why ({n_why})</summary>"
                f"{why_html}</details>"
            )
        else:
            verdict.append(why_html)
        tech = _why_tech(conn, st, d)
        signed = signoff(conn, d)
        if signed:
            note = f" Note: {said(d.override_note)}" if d.override_note else ""
            verdict.append(f"<p class='signoff'><strong>{e(signed)}</strong>{note}</p>")
    verdict.append("</section>")
    head.append("".join(verdict))

    # ---- the evidence: open items go to the viewer, decided ones under the checklist
    lead: list[str] = []
    ev: list[str] = []  # what is neither an item nor under a line
    under: dict[str, list[str]] = {}
    claim_flags = F.active_flags(conn, c.id)
    flagged = {f.evidence_id for f in claim_flags if f.evidence_id}
    groups = _groups(st)
    decided_items = dict(groups).get(DECIDED_GROUP, [])
    by_assumption = {a.id: a for a in st.assumptions}
    # the lines as "What has to be true" lists them: core ones first, and among those the
    # ones with items that wait for the expert
    waits = {x.assumption_id for t, g in groups if t != DECIDED_GROUP for x in g}
    in_order = sorted(st.assumptions, key=lambda a: (not a.is_core, a.id not in waits))
    # the viewer's items, in the page's order: line by line, each line's groups in their
    # usual order; then the items that name no listed line
    open_items: list[tuple[EvidenceItem, str]] = []
    for a in in_order:
        for title, group in groups:
            if title != DECIDED_GROUP:
                open_items.extend((x, title) for x in group if x.assumption_id == a.id)
    for title, group in groups:
        if title != DECIDED_GROUP:
            open_items.extend((x, title) for x in group if x.assumption_id not in by_assumption)
    beside = not open_items  # nothing to review: the viewer's column shows what fits instead
    if st.agent_fails:
        proposed = testability.proposals(conn, pipeline.view_run(conn)).get(c.id)
        ev.append(_agent_fail_card(page, conn, st, proposed, back))
    if st.near:
        ev.append(_near_miss_card(page, conn, st, back))
    contradicted = d is not None and d.verdict is Verdict.CONTRADICTED and not st.stale
    # a failed count is labeled like any claim (rules 0.11.0), so its records can be missing
    # among the items: then they are listed, or the page would say there is nothing. Only a count
    # the verdict cites: one rule 3g set aside, or an expert's own verdict, does not rest on it
    counts = (
        {
            ch.id
            for ch in st.checks
            if ch.check_name == "count"
            and ch.outcome is CheckOutcome.FAIL
            and ch.id in d.cited_check_ids
        }
        if d is not None and contradicted and d.override_note is None
        else set()
    )
    have = {x.record_id for x in st.evidence if x.stance is not Stance.IRRELEVANT}
    count_records = not st.unlabeled and any(
        ch.id in counts and not have.issuperset(ch.record_ids) for ch in st.checks
    )
    if st.unlabeled and contradicted:
        # The run's own note (pipeline.unlabeled_reason) stays in the report; here, plainly,
        # and only while the verdict the rules gave is the contradiction that note leads to.
        failed_checks = [
            ch for ch in st.checks if ch.outcome is CheckOutcome.FAIL and ch.record_ids
        ]
        cited_ids = [rid for ch in failed_checks for rid in ch.record_ids]
        # a check can cite accounts or threads alone (same_account): those are not records
        ids_only = bool(cited_ids) and all(screen_records.not_a_record(r) for r in cited_ids)
        what = "What that check cites" if ids_only else "The records that check cites"
        if len(failed_checks) > 1:
            what = "What each failed check cites"
        # beside the claim the records sit right under this sentence, each with its
        # assumption; with items to review they are drawn under the line the check failed on
        # (_failed_check_records), or below where it has none
        listed = {a.id for a in st.assumptions}
        on_line = [ch.assumption_id in listed for ch in failed_checks]
        if not failed_checks:  # no failed check cites anything: no evidence to point to
            pointer = "The model was not asked to label any evidence."
        else:
            if beside or not any(on_line):
                where = "below"
            elif all(on_line):
                where = "under the line it failed on" if len(on_line) == 1 else "under its line"
            else:
                where = "under its line, or below where it has none"
            verb = "are" if what == "The records that check cites" else "is"
            pointer = f"{what}, {where}, {verb} the evidence; the model was not asked to label any."
        ev.append(
            "<p class='muted'>A check on the phone records failed on a core part of this claim, "
            f"so the verdict rules contradict it whatever the evidence says. {pointer}</p>"
        )
        ev.append(_failed_check_records(conn, st, nested=None if beside else under))
    elif st.unlabeled:
        ev.append(f"<p class='muted'>{e(st.unlabeled)}</p>")
    elif count_records:
        ev.append(
            "<p class='muted'>The count of the phone's records does not match the number the claim "
            "states, so the verdict rules contradict it. These are the records that were counted. "
            "The items to review do not show them all.</p>"
        )
        ev.append(_failed_check_records(conn, st, None if beside else under, counts))
    if st.untested:
        ev.append(_not_tested_block(conn, st))
        if "matches no person" in (st.not_tested or ""):
            ev.append(
                "<p><a href='/identities'>Add the name on Identities</a>; the next audit can then "
                "test the claim.</p>"
            )
        ev.append(_holdings(conn))
        ev.append(
            _agent_card(
                page, conn, testability.proposals(conn, pipeline.view_run(conn)).get(c.id), back
            )
        )
    failed_cited = any(ch.outcome is CheckOutcome.FAIL and ch.record_ids for ch in st.checks)
    none_found = (
        not groups and not st.untested and not (st.unlabeled and failed_cited) and not count_records
    )
    # every card's and irrelevant line's record, read in one call for the page
    sources = screen_records.Sources(conn)
    of = {
        r.record_id: r
        for r in screen_records.record_rows(
            conn, dict.fromkeys(x.record_id for x in st.evidence), strip=True, sources=sources
        )
    }
    around: list[str] = []
    found = forwarded.affected(conn)
    threads: dict[str, list[str]] = {}  # each thread read once for the page's cards
    challenged = challenge.found_items(conn, pipeline.view_run(conn))
    part_n = {a.id: i for i, a in enumerate(in_order, 1)}
    part_text = {a.id: plain_ids(conn, a.text) for a in in_order}

    def cards(shown: list[tuple[EvidenceItem, str]], decided: bool = False) -> str:
        first = next((i for i, (x, _) in enumerate(shown, 1) if x.id == item), 1)
        return "".join(
            _viewer_item(
                conn,
                page,
                st,
                x,
                i,
                len(shown),
                part_text.get(x.assumption_id or "", NO_PART),
                part_n.get(x.assumption_id or "", 0),
                i == first,
                found,
                x.id in flagged,
                threads,
                challenged,
                sources,
                of.get(x.record_id),
                around,
                confirm=title == CONTRADICTION_FOUND,
                decided=decided,
            )
            for i, (x, title) in enumerate(shown, 1)
        )

    if open_items:
        viewer = f"<div class='v-card'>{cards(open_items)}</div>"
        fill = " fill"
    else:
        accepted = [
            (x, DECIDED_GROUP) for x in decided_items if x.status == EvidenceStatus.ACCEPTED
        ]
        blocks = "".join(ev)
        ev = []
        n_dec = len(decided_items)
        empty = (
            f"<div class='v-empty'>{icon('info')}<div>"
            "<p><strong>No evidence item to decide.</strong></p>"
            + ("<p class='muted'>No relevant evidence items.</p>" if none_found else "")
            + (
                f"<p class='muted'>{n_dec} item{' is' if n_dec == 1 else 's are'} listed under "
                "<a href='#decided'>Already decided</a>.</p>"
                if n_dec
                else ""
            )
            + "</div></div>"
        )
        # an untested claim's proposal and an agent's failed check wait on the expert in
        # the blocks below: the line would read as if nothing did
        viewer = (
            ("" if st.untested or st.agent_fails or st.near else empty)
            + (f"<div class='v-blocks'>{blocks}</div>" if blocks else "")
            + (
                f"<h2 class='v-h'>Accepted by an expert <span>({len(accepted)})</span></h2>"
                f"<div class='v-card'>{cards(accepted, decided=True)}</div>"
                if accepted
                else ""
            )
        )
        fill = ""
    # a contradiction waiting for the expert's confirmation (rule 1b): the lead picks the first
    waiting = [i for i, (_, title) in enumerate(open_items, 1) if title == CONTRADICTION_FOUND]
    if waiting:
        lead.append(
            f"<p class='ev-review'><strong>{e(CONTRADICTION_FOUND)} ({len(waiting)}):</strong> "
            f"<label class='golabel' for='pick-{waiting[0]}'>go to the first</label>.</p>"
        )
    elif none_found and open_items:
        ev.append("<p class='muted'>No relevant evidence items.</p>")
    decided_html = _decided_rows(
        conn, page, st, decided_items, part_text, found, flagged, threads, challenged,
        sources, of, around,
    )  # fmt: skip
    note = ""
    if groups:
        # the cards give times and Excel rows in reading words: say once how to read them, the
        # messages drawn around each record included
        carded = [x for _, group in groups for x in group]
        how = screen_records.note(
            (of[x.record_id] for x in carded if x.record_id in of),
            sources,
            also=(x.ref.source_id for x in carded),
            around=around,
        )
        note = f"<p class='muted cited-note'>{how}</p>" if how else ""
    picks = {
        a.id: [i for i, (x, _) in enumerate(open_items, 1) if x.assumption_id == a.id]
        for a in in_order
    }
    counts = {a.id: sum(1 for x in decided_items if x.assumption_id == a.id) for a in in_order}
    truths = _must_be_true(
        conn,
        st,
        testability.used_repairs(conn, pipeline.view_run(conn)),
        under=under,
        lead="".join(lead),
        picks=picks,
        decided=counts,
    )
    head.append(truths if truths else "".join(lead))

    # ---- under the checklist: the decided items, then the rest of the claim as labeled folds
    rest = [decided_html, note]
    if any(ev):
        rest.append("<h2 id='evidence'>Evidence</h2>")
        rest.extend(ev)
    alts = _alternatives(conn, st)
    if alts and not alts.startswith("<details"):  # a note that they wait for a re-run
        rest.append(alts)
        alts = ""
    hidden = [x for x in st.evidence if x.stance == Stance.IRRELEVANT]
    selection = _selection_note(conn, st) if st.paragraph_text else ""
    folds = [
        _fold("check-ring", "Confirm or override the verdict", _verdict_forms(page, st, back),
              "confirm") if d is not None else "",
        _fold(
            "doc",
            f"Paragraph as printed ({e(st.where)})",
            f"<blockquote>{q(st.paragraph_text)}</blockquote>" if st.paragraph_text else "",
        ),
        # what the selection audit found stays in view unless it found nothing left out
        _fold("eye", "Selection audit", selection, "selection",
              opened="is quoted in the document" not in selection or selection.count("<p") > 1),
        alts,
        _irrelevant_list(conn, hidden, flagged, {w.evidence_id for w in st.withheld}, sources, of)
        if hidden
        else "",
        _working(st, _case_names(conn, st)),
        # a flag is about an audited claim
        _fold(
            "flag",
            "Flag this verdict, or a record Mabillon missed",
            _flag_verdict_form(conn, page, st, back) + _flag_missed_form(page, st, back),
            "flag-missed",
        )
        if d is not None
        else "",
        _fold(
            "hash",
            "Technical details: rules applied, run, claim id",
            tech + f"<p class='muted'>Claim id <span class='mono'>{e(c.id)}</span></p>",
            "technical",
        ),
        _fold("pen", f"Edit this claim ({wording})", _edit_claim_form(page, st, back), "edit"),
    ]  # fmt: skip
    rest.append(
        "<section class='more-about'><h2>More about this claim</h2>"
        f"<div class='folds'>{''.join(folds)}</div></section>"
    )
    rest.append(_flags_section(page, claim_flags, back, st.run_id))
    if nextup:
        rest.append(f"<p class='next'>{nextup}</p>")
    body = (
        f"<div class='pg-claim'><div class='c-head'>{''.join(head)}</div>"
        f"<aside class='viewer{fill}' aria-label='Evidence'>{viewer}</aside>"
        f"<div class='c-rest'>{''.join(rest)}</div></div>"
    )
    return page.wrap(st.name, body, run_banner(conn, page, back), wide=True)


AROUND = 1  # messages either side of each evidence record on the claim page


def _found_line(detail: str) -> str:
    """What an absence check found, under a bold "Found". The check's own words often open with
    that word ("Found none. ..."): it is then the label, said once, and the sentence is whole."""
    if detail.startswith("Found "):
        return f"<b>Found</b> {detail.removeprefix('Found ')}"
    return f"<b>Found</b> {detail}"


def _coverage_lines(conn: sqlite3.Connection, st: ClaimState) -> str:
    """For a records-coverage gap (an absence claim), what the check searched and what each
    source's coverage allows, in the verdict box: "not found" never reads as "did not happen".
    The same text stays in Rules' working."""
    if AssumptionKind.COMPLETENESS not in st.gaps():
        return ""
    kinds = {a.id: a.kind for a in st.assumptions}
    out = [
        f"<p class='gap-detail'><b>Searched</b> {plain_ids(conn, ch.searched)}</p>"
        f"<p class='gap-detail'>{_found_line(plain_ids(conn, ch.detail))}</p>"
        for ch in st.checks
        if kinds.get(ch.assumption_id) is AssumptionKind.COMPLETENESS
        and ch.outcome is not CheckOutcome.PASS
    ]
    return "".join(out)


def _not_tested_block(conn: sqlite3.Connection, st: ClaimState) -> str:
    """An untested claim: the plain sentence first, code's refusals folded under it as written,
    and the other claims read from the same paragraph, which may have been tested."""
    text = st.not_tested or ""
    head, sep, refused = text.partition(" Refused: ")
    out = [f"<p class='warn'><strong>{e(head)}</strong></p>"]
    if sep:
        out.append(
            "<details class='why-tech'><summary>Why it was not tested</summary>"
            f"<p class='muted'>Refused: {_case_names(conn, st).html(refused)}</p>"
            "</details>"
        )
    para = st.claim.paragraph_id
    same = [
        o
        for o in claim_states(conn)
        if o.claim.id != st.claim.id and o.claim.paragraph_id == para and not o.untested
    ]
    if same:
        out.append(
            "<p>Other claims from the same paragraph: "
            + ", ".join(
                f"<a href='{e(link('/claim', id=o.claim.id))}'>{e(o.name)}</a> ({e(o.label)})"
                for o in same
            )
            + ". Their records may answer this one.</p>"
        )
    return "".join(out)


FAILED_CITED_SHOWN = 12  # records listed per failed check; the rest are counted


def _carrier_line(conn: sqlite3.Connection, row: screen_records.Row | None) -> str:
    """For an attachment, whose row shows its message's time: that message as exported (UTC and
    the time as printed), so the time in view can be checked; "" for any other record."""
    if row is None or not row.carrier:
        return ""
    # as on the row: when the source gives its message no time, nothing in view needs explaining
    lead = (
        f"{e(screen_records.CARRIED_TIME_NOTE)} That message, as exported:"
        if screen_records.carried(row)
        else "The message it is attached to, as exported:"
    )
    return (
        f"<br><span class='muted'>{lead}</span> {record_line(conn, row.carrier)} · "
        f"<span class='mono'>{e(row.carrier)}</span>"
    )


def _failed_check_records(
    conn: sqlite3.Connection,
    st: ClaimState,
    nested: dict[str, list[str]] | None = None,
    only: Collection[str] | None = None,
) -> str:
    """The records each failed check cites, as the evidence of a claim the rules contradict on
    that check, so the page never says "no evidence" beside a contradiction. Display only: the
    check, its records and the verdict are as stored. One row a record, in reading words; the
    values as exported (UTC, the time as printed, the record id) fold under the table.
    nested: a check whose assumption is in st.assumptions puts its block there, under that
    assumption's key, without repeating the assumption (the page draws it under that line);
    the rest are returned.
    only: the checks to show, when the page speaks of some of them."""
    by_assumption = {a.id: a for a in st.assumptions}
    sources = screen_records.Sources(conn)
    out = []
    for ch in st.checks:
        if ch.outcome is not CheckOutcome.FAIL or not ch.record_ids:
            continue
        if only is not None and ch.id not in only:
            continue
        a = by_assumption.get(ch.assumption_id)
        n = len(ch.record_ids)
        here = nested is not None and a is not None
        # the line above the table speaks for every record the heading counts, so it is taken
        # over all of them; the table draws the first few
        cited = screen_records.record_rows(conn, ch.record_ids, sources=sources)
        rows = cited[:FAILED_CITED_SHOWN]
        assumed = (
            f"<p class='muted cited-note'>Assumption: {plain_ids(conn, a.text)}</p>"
            if a is not None and not here
            else ""
        )
        same = screen_records.shared(cited, sources)
        # a cited id with no record behind it has no file, tier or thread: the line then
        # claims none of them for the list, and each row found gives its own. Such an id is a
        # record's that is not among the case's records, or an account's or a thread's (the
        # same_account check cites those), which is in the case but is not a record.
        unplaced = [r for r in cited if not r.source_id]
        others = sum(1 for r in unplaced if screen_records.not_a_record(r.record_id))
        gone = len(unplaced) - others
        if unplaced:
            same = screen_records.Shared(None, None, None, same.app, None)
        # the senders leave their app off when every message is from one app, and the rows
        # leave the thread off when every message is from one thread: name both here
        only_messages = all(r.record_id.startswith("msg:") for r in cited)
        one = len(cited) - others == 1  # the records among them; an account is not one
        n_msgs = sum(1 for r in cited if r.record_id.startswith("msg:") and r.source_id)
        tier = e(same.tier.value).capitalize() if same.tier else ""
        of = (q(same.app) if same.app else "") + (
            f" thread {screen_records.titled(same.thread)}" if same.thread else ""
        )
        if same.app and only_messages:
            kind = f"{q(same.app)} message{'' if one else 's'}"
            what = (f"{tier} {kind}" if tier else kind) + (
                f" in thread {screen_records.titled(same.thread)}" if same.thread else ""
            )
        else:
            kind = f"record{'' if one else 's'}"
            what = f"{tier} {kind}" if tier else kind.capitalize()
        if not same.words:
            place = ""
        elif same.thread and same.app and only_messages:
            place = f", {same.words}"  # "... in thread @northstar, item1.xlsx, Chats sheet"
        else:
            place = f" in {same.words}"
        how = screen_records.note(cited, sources)  # the times, and what an Excel row is
        if others == len(cited):
            # nothing cited is a record, so the line says only what the ids are
            said = (
                "The cited id is an account or a thread, not a record."
                if others == 1
                else f"The {others} cited ids are accounts or threads, not records."
            )
        else:
            said = ""
        note = said or (
            what
            + place
            + (
                f"; the message{' is' if n_msgs == 1 else 's are'} from {of.strip()}"
                if same.app and not only_messages
                else ""
            )
            + "."
            + (
                f" {gone} of the {len(cited)} {'is' if gone == 1 else 'are'} not among the case's "
                "records."
                if gone
                else ""
            )
            + (
                f" {others} of the {len(cited)} {'is' if others == 1 else 'are'} an account or a "
                "thread, not a record."
                if others
                else ""
            )
        )
        note += f" {how}" if how else ""
        # an account's or a thread's id has no exported line: its line says what it is, as
        # its row does, and the fold counts only the records
        exported = "".join(
            f"<li>{screen_records.not_a_record(r.record_id)}</li>"
            if screen_records.not_a_record(r.record_id)
            else f"<li>{record_line(conn, r.record_id)} · "
            f"<span class='mono'>{e(r.record_id)}</span>" + _carrier_line(conn, r) + "</li>"
            for r in rows
        )
        n_recs = sum(1 for r in rows if not screen_records.not_a_record(r.record_id))
        if others == len(cited):
            heading = "Account or thread" if others == 1 else "Accounts or threads"
        else:
            heading = "Records"
        excel = (
            f"<p class='muted'>{e(screen_records.EXCEL_ROW_NOTE)}</p>"
            if sources.excel(r.source_id for r in rows if r.source_id)
            else ""
        )
        more = n - FAILED_CITED_SHOWN
        block = (
            f"<h3 class='ev-group'>{heading} the failed check cites ({n})</h3>"
            f"{assumed}<p class='muted cited-note'>{note}</p>"
            + screen_records.table(
                rows,
                sources,
                href=_conversation_link,
                same=same,
                href_title="Open this message in its conversation",
            )
            + (
                f"<p class='muted cited-more'>and {more} more, listed under Rules' working</p>"
                if more > 0
                else ""
            )
            + (
                "<details class='exported'><summary>Exported values for "
                + ("this record" if n_recs == 1 else f"these {n_recs} records")
                + " (UTC, as printed, record id)</summary>"
                f"{excel}<ol class='cited'>{exported}</ol></details>"
                if n_recs
                else ""
            )
        )
        if here:
            nested.setdefault(ch.assumption_id, []).append(block)
        else:
            out.append(block)
    return "".join(out)


def _conversation_link(row: screen_records.Row) -> str | None:
    """A message row's place in the file opens the message in its conversation."""
    if not row.record_id.startswith("msg:"):
        return None
    return link("/selection/context", id=row.record_id)


BACKED_TIERS = frozenset({"observed", "derived", "confirmed"})  # parts the "Why" lines fold


def _why(conn: sqlite3.Connection, st: ClaimState, d: VerdictDecision) -> str:
    """Why the verdict: one plain line per reason (core/report/why.py). The reasons exactly as
    the rules stored them are the page's Technical details fold (_why_tech)."""

    def href(rid: str, assumption: str | None, stance: Stance | None) -> str | None:
        """A record's link: its evidence item on this claim for the line's assumption (the one
        read with the line's stance first), else the message in its thread."""
        items = [
            x for x in st.evidence if x.record_id == rid and assumption in (None, x.assumption_id)
        ]
        items.sort(key=lambda x: x.stance is not stance)
        if items:
            return link("/evidence", id=items[0].id)
        return link("/selection/context", id=rid) if rid.startswith("msg:") else None

    names = _case_names(conn, st)
    plain = why.lines(
        conn, d.reasons, st.assumptions, st.checks, st.evidence, names=names, href=href
    )

    # the plain lines are the answer to "why", so they show under the verdict. A line that only
    # says a part is backed, and by what, repeats that part's line under "What has to be true"
    # ("Records found"): those fold, and the reasons as the rules stored them stay one click away
    coverage = {cv.assumption_id: cv for cv in d.coverage}

    def backed_reason(r: str) -> bool:
        """A Rule 2 reason whose one assumption the stored coverage backs by the records or an
        expert. The tier comes from the stored coverage, never from the reason's words: an
        assumption's text can quote anything, "covered at tier derived by" included."""
        mine = [a for a in st.assumptions if r.startswith(f"Rule 2: '{a.text}' covered at tier ")]
        if len(mine) != 1:  # none, or two assumptions whose texts both fit: keep it in view
            return False
        cv = coverage.get(mine[0].id)
        if why.open_checks(mine[0], st.checks):  # the lines above it send the reader to this one
            return False
        return bool(cv and cv.covered and cv.tier and cv.tier.value in BACKED_TIERS)

    def backed(ln: why.Line) -> bool:
        # only parts backed by the records or by an expert, and only while the checklist shows
        # that coverage (it does while the decision is current); a part the AI reviewer or
        # counsel covered, or one only inferred, stays in view: that is what the reader weighs
        return not st.stale and bool(ln.reasons) and all(backed_reason(r) for r in ln.reasons)

    shown = [ln for ln in plain if not backed(ln)] or plain
    folded = [ln for ln in plain if ln not in shown]
    return (
        "<div class='why'><h3 class='vh'>Why</h3><ul class='why-lines'>"
        + "".join(f"<li>{ln.html}</li>" for ln in shown)
        + "</ul>"
        + (
            f"<details class='why-tech why-parts'><summary>How each part is shown "
            f"({len(folded)})</summary><ul class='why-lines'>"
            + "".join(f"<li>{ln.html}</li>" for ln in folded)
            + "</ul></details>"
            if folded
            else ""
        )
        + "</div>"
    )


def _why_tech(conn: sqlite3.Connection, st: ClaimState, d: VerdictDecision) -> str:
    """The reasons exactly as the rules stored them, with the rule version and the run: the
    claim page's Technical details fold."""
    names = _case_names(conn, st)
    return (
        "<ul>"
        + "".join(f"<li>{names.cite(r)}</li>" for r in d.reasons)
        + f"</ul><p class='muted'>Rule version {e(d.rule_version)}, run "
        f"{e(d.pipeline_run_id)}.</p>"
    )


def _claim_notices(conn: sqlite3.Connection, st: ClaimState) -> str:
    """The report's format notices for the claim's sources (claim_format_notices); two or more
    fold under one line that counts the untested ones, as the case page does. Every word stays."""
    notices = claim_format_notices(conn, st)
    n = notices.count("<p class='format-notice")
    if n < 2:
        return notices
    untested = notices.count("<p class='format-notice warn'")
    head = (
        f"{untested} of {n} files come from an untested export format"
        if untested
        else f"Format notices for {n} files"
    )
    return f"<details class='fmt'><summary><strong>{e(head)}</strong></summary>{notices}</details>"


AGENT_CHECKED = (
    "Code checked this answer before showing it to you, with no model: every value is written "
    "in the claim or its paragraph, and each name, phone and account resolves to exactly one in "
    "the case (the assumption filler's own checks); every person, phone and account is one the "
    "claim's own words name, not only its paragraph; apps, quoted words and time ranges are read "
    "from the claim's text. It did not decide whether the claim is true."
)


def _agent_card(
    page: Page, conn: sqlite3.Connection, x: testability.Proposed | None, back: str
) -> str:
    """The testability step's proposal for a claim the filler left untested, for the examiner
    to accept or reject. Nothing in it is used until accepted, and then only from the next
    audit on. One card per claim; there is no accept-all."""
    if x is None:
        return ""
    rows = "".join(f"<li>{plain_ids(conn, str(a.get('text', '')))}</li>" for a in x.assumptions)
    found = "".join(
        f"<li>&ldquo;{e(str(f.get('written', '')))}&rdquo;: {e(str(f.get('means', '')))}</li>"
        for f in x.lookups
    )
    sheet = {
        testability.SHEET_CHECK: (
            " The case's signed assumption sheet names the same people, phones and time ranges."
        ),
        testability.SHEET_CHECK_PARTIES: (
            " The case's signed assumption sheet names the same people, phones and time ranges,"
            " apart from parties to the record that the claim itself names."
        ),
    }.get(x.check, "")
    fields = (
        f"<input type='hidden' name='claim' value='{e(x.claim_id)}'>"
        f"<input type='hidden' name='run' value='{e(x.run_id)}'>"
        f"<input type='hidden' name='attempt' value='{x.attempt}'>"
        "<input type='text' class='wide' name='reason' required maxlength='500' "
        "placeholder='Reason' aria-label='Reason'><br>"
    )
    accept = (
        "<button type='submit' name='decision' value='accept'>Accept these assumptions</button>"
    )
    reject = "<button type='submit' name='decision' value='reject'>Reject</button>"
    if x.decided is None:
        state = "<p><strong>Waiting for you.</strong> Nothing here is used until you accept it.</p>"
        form = page.form("/testability/decide", fields + accept + reject, back=back, anchor="agent")
    else:
        action, actor = x.decided
        who = typed(screen_records.by(actor))
        if action == testability.ACCEPT_ACTION:
            state = (
                f"<p><strong>Accepted by {who}.</strong> The next audit tests the claim with "
                "these assumptions, if the agent gives them again for this claim's text.</p>"
            )
            other = reject
        else:
            state = f"<p><strong>Rejected by {who}.</strong> No audit uses them.</p>"
            other = accept
        form = (
            "<details><summary>Change this decision</summary>"
            + page.form("/testability/decide", fields + other, back=back, anchor="agent")
            + "</details>"
        )
    return (
        "<section class='agent' id='agent'>"
        f"<h2><span class='badge b-agent'>{e(testability.PROPOSED_MARK)}</span> Assumptions that "
        "would make this claim testable</h2>"
        f"<ul class='proposed'>{rows}</ul>"
        f"<details class='more'><summary>What code checked</summary><p>{e(AGENT_CHECKED)}{sheet}"
        "</p><p>What the claim and its paragraph name in the case, by code's lookups (the "
        "agent was shown these; only those in the claim's own words count):</p>"
        f"<ul>{found or '<li>nothing</li>'}</ul></details>{state}{form}</section>"
    )


def _case_names(conn: sqlite3.Connection, st: ClaimState) -> Names:
    """The case's names for one claim's lines, citing the claim's words and those of the
    messages its near misses quote."""
    return Names(conn).for_claim(st.claim.text, near_miss.record_texts(conn, st.checks))


NEAR_ASKS = {
    True: (
        "Is the claim's date wrong as written?",
        "Yes, the claim's date is wrong as written",
        "Leave open",
    ),
    False: ("Is the claim about this {kind}?", "Yes, and the claim is wrong about it", "No"),
}


def _near_miss_card(page: Page, conn: sqlite3.Connection, st: ClaimState, back: str) -> str:
    """Rules 0.9.0, rule 1c: what the checks almost matched, with what was searched and how it
    differs. An expert says whether the claim is about it and wrong about it; a yes contradicts
    the claim (the verdicts re-run at once), and a later no takes it back."""
    names = _case_names(conn, st)
    rows = []
    for group in near_miss.groups(st.near):
        n = group[0]
        c = n.check
        searched = "".join(
            f"<div class='muted'>Searched: {names.html(s)}</div>"
            for s in dict.fromkeys(x.check.searched for x in group)
        )
        ask, yes, no = NEAR_ASKS[n.is_date]
        link_, kind = "", "record"
        for rid in c.record_ids:
            kind = "message" if rid.startswith("msg:") else "call"
            if kind == "message":
                link_ = f" <a href='{e(link('/selection/context', id=rid))}'>Open it</a>"
        said_ = ""
        if n.answer is not None:
            who = typed(n.answer.by.removeprefix("expert:"))
            word = yes if n.answer.confirmed else no
            said_ = f"<p><strong>{who} answered: {e(word)}.</strong> {said(n.answer.reason)}</p>"
        fields = (
            f"<input type='hidden' name='claim' value='{e(st.claim.id)}'>"
            f"<input type='hidden' name='check' value='{e(c.id)}'>"
            f"<input type='hidden' name='seen' value='{e(near_miss.group_seen(group))}'>"
            "<input type='text' class='wide' name='reason' required maxlength='500' "
            "placeholder='Reason' aria-label='Reason'><br>"
            f"<button type='submit' name='answer' value='yes'>{e(yes)}</button> "
            f"<button type='submit' name='answer' value='no'>{e(no)}</button>"
        )
        form = page.form("/near-miss/answer", fields, back=back, anchor="near-miss")
        if n.answer is not None:
            form = f"<details><summary>Change the answer</summary>{form}</details>"
        title = "The claim's date" if n.is_date else "Nearest record"
        rows.append(
            f"<li><div><strong>{e(title)}</strong></div>"
            + ("" if n.is_date else searched)
            + f"<div>{names.html(c.detail)}{link_}</div>"
            f"<p>{e(ask.format(kind=kind))}</p>{said_}{form}</li>"
        )
    return (
        "<section class='agent' id='near-miss'><h2>Close, but not the same</h2>"
        f"<ul class='proposed'>{''.join(rows)}</ul></section>"
    )


def _agent_fail_card(
    page: Page,
    conn: sqlite3.Connection,
    st: ClaimState,
    x: testability.Proposed | None,
    back: str,
) -> str:
    """Rules 0.4.0: each failed check on an assumption the testability agent proposed and an
    examiner accepted, waiting for the expert. A confirmed failure counts (the verdicts re-run at
    once), or the expert rejects the proposal and the next audit does not use it. One form per
    failure; there is no confirm-all."""
    texts = {a.id: a.text for a in st.assumptions}
    reason = (
        "<input type='text' class='wide' name='reason' required maxlength='500' "
        "placeholder='Reason' aria-label='Reason'><br>"
    )
    rows = []
    for c in st.agent_fails:
        fields = (
            f"<input type='hidden' name='claim' value='{e(st.claim.id)}'>"
            f"<input type='hidden' name='check' value='{e(c.id)}'>"
            # the failure as shown, with its claim text and proposal: a later audit's other
            # failure, or the same failure after a claim edit, is not confirmed with it
            f"<input type='hidden' name='seen' value='{st.agent_seen[c.id]}'>{reason}"
        )
        rows.append(
            f"<li><div><strong>{plain_ids(conn, texts.get(c.assumption_id, c.assumption_id))}"
            f"</strong></div><div class='muted'>Check {e(c.check_name)} failed: "
            f"{plain_ids(conn, c.detail)}</div>"
            f"<div class='muted'>Searched: {plain_ids(conn, c.searched)}</div>"
            + page.form(
                "/testability/confirm",
                fields + "<button type='submit'>Confirm this failure</button>",
                back=back,
                anchor="agent-fail",
            )
            + "</li>"
        )
    reject = ""
    if x is not None:
        fields = (
            f"<input type='hidden' name='claim' value='{e(x.claim_id)}'>"
            f"<input type='hidden' name='run' value='{e(x.run_id)}'>"
            f"<input type='hidden' name='attempt' value='{x.attempt}'>{reason}"
        )
        reject = (
            "<details><summary>Or reject the agent's proposal</summary>"
            + page.form(
                "/testability/decide",
                fields + "<button type='submit' name='decision' value='reject'>Reject</button>",
                back=back,
                anchor="agent-fail",
            )
            + "</details>"
        )
    return (
        "<section class='agent' id='agent-fail'>"
        f"<h2><span class='badge b-agent'>{e(testability.PROPOSED_MARK)}</span> "
        f"{e(CONTRADICTION_FOUND)}</h2>"
        f"<p>{e(agent_fail_step(len(st.agent_fails)))}</p>"
        f"<ul class='proposed'>{''.join(rows)}</ul>{reject}</section>"
    )


def _opposed(st: ClaimState) -> set[str]:
    """The assumptions something stands against: a failed check on it (cited by the verdict or
    not, an agent's that waits on the expert included), or a contradicting or complicating item
    no expert has dismissed (accepted, open, or sorted by the AI reviewer alone). Rule 2 covers
    an assumption on its passing checks or an accepted supporting item whatever stands against
    it, so a covered assumption can be one of these; its "Records found" then stays ink. No
    exception for the open "complicates" label rule 3d' lets a code-checked Supported
    verdict carry: the label stays on the claim for the expert, and so does the ink row."""
    out = {r.assumption_id for r in st.checks if r.outcome is CheckOutcome.FAIL}
    out |= {c.assumption_id for c in st.agent_fails}
    out |= {
        x.assumption_id
        for x in st.evidence
        if x.stance in AGAINST
        and not (x.status == EvidenceStatus.DISMISSED and st.last_reviewer.get(x.id) == "expert")
    }
    return out


# the mark beside each line of "What has to be true", by its state. A tick only where an expert
# accepted the evidence (the confirmed tier): a part the records, counsel or the AI reviewer
# cover is a plain list mark, so "Records found (derived)" never reads as a finding.
PART_ICON = {"ok": "list", "con": "x-ring", "no": "ring", "na": "ring"}


def _must_be_true(
    conn: sqlite3.Connection,
    st: ClaimState,
    repaired: dict[str, testability.Used] | None = None,
    under: dict[str, list[str]] | None = None,
    lead: str = "",
    picks: dict[str, list[int]] | None = None,
    decided: dict[str, int] | None = None,
) -> str:
    """What has to be true for the claim, one row per assumption, core ones first, with what the
    verdict rules found. Read from the stored coverage; it decides nothing. `repaired`: the
    assumptions the shown audit took from the testability step under an examiner's acceptance
    (testability.used_repairs, as the report reads it). `under`: what the claim page draws
    under a line (the records a failed check cites, while items wait in the viewer). `lead`:
    what the page says once above the lines. `picks`: each assumption's open items by their
    number in the evidence viewer; the row counts them ("2 to review") and carries a label per
    item that shows it there. `decided`: how many of each assumption's items an expert has
    decided. The row whose item is on display in the viewer takes the accent bar (span.own:
    ui/css/claim.py pairs it with the checked item's radio)."""
    under = under or {}
    repaired = repaired or {}
    picks = picks or {}
    decided = decided or {}
    if not st.assumptions:
        return ""
    d = st.decision
    coverage = {cv.assumption_id: cv for cv in (d.coverage if d else ())}
    current = d is not None and not st.stale
    # a failed check marks its assumption contradicted only when the verdict cites it, so the
    # mark follows what the rules decided (a check the rules leave to the expert is not cited)
    cited = set(d.cited_check_ids) if d is not None else set()
    failed = {
        r.assumption_id for r in st.checks if r.outcome is CheckOutcome.FAIL and r.id in cited
    }
    # rules 0.9.0, rule 1c: a near miss counts only once an expert confirms it
    # (an override keeps the rules' cited checks, and the verdict is then the expert's own)
    rules_said = d is not None and d.verdict is Verdict.CONTRADICTED and d.override_note is None
    near = {n.assumption.id for n in st.near if rules_said and n.check.id in cited}
    # rules 0.4.0: a failed check on an agent's assumption counts only once an expert confirms it
    awaiting = {c.assumption_id for c in st.agent_fails}
    opposed = _opposed(st)
    rows = []
    tally: Counter[str] = Counter()
    # core lines first, and among those the ones with items that wait for the expert
    order = sorted(st.assumptions, key=lambda a: (not a.is_core, not picks.get(a.id)))
    waits_shown: set[str] = set()  # each signed waits line once on the page
    for n, a in enumerate(order, 1):
        cv = coverage.get(a.id) if current else None
        tier_attr = ""
        mark_icon = ""
        if cv is None:
            mark, said_ = "na", "Not current" if d is not None and st.stale else "Not computed"
        elif a.id in near:  # before the coverage: rule 2 keeps it, and the verdict rests on this
            mark, said_ = "con", "Wrong, as an expert confirmed"
        elif cv.covered:
            tier = cv.tier.value if cv.tier else "?"
            mark, said_ = "ok", f"Records found ({tier.replace('_', ' ')})"
            tier_attr = f" data-tier='{e(tier)}'"  # an ai_reviewed tier never tags as confirmed
            # the support green is opt-in here too (ui/css/claim.py): only a covered assumption
            # nothing stands against carries the class its rule hangs on
            if a.id not in opposed:
                mark = "ok unopposed"
                if cv.tier is ProvenanceTier.CONFIRMED:  # an expert accepted its evidence
                    mark_icon = "check-ring"
        elif a.id in failed:
            mark, said_ = "con", "Contradicted by the records"
        elif a.id in awaiting:
            mark, said_ = "no", "A check failed: waiting for you to confirm"
        else:
            mark, said_ = "no", "Not established"
        tally[said_.split(" (")[0]] += 1
        role = "core" if a.is_core else "context, not needed for the verdict"
        if a.id in repaired:
            role += f" · {repaired[a.id].mark()}"
        mine = picks.get(a.id, [])
        done = decided.get(a.id, 0)
        state = (f"<span class='badge b-todo'>{len(mine)} to review</span>" if mine else "") + (
            f"<a class='done' href='#decided'>{done} decided</a>" if done else ""
        )
        labels = "".join(
            f"<label class='pick i{i}' for='pick-{i}'>Item {i}{icon('forward')}</label>"
            for i in mine
        )
        rows.append(
            f"<li class='{mark}'{tier_attr}><span class='own p{n}'></span>"
            f"<span class='st'>{icon(mark_icon or PART_ICON[mark.split()[0]])}</span>"
            f"<div class='ttl'>{plain_ids(conn, a.text)}</div>"
            # beside the window: the signed line when a result read in it waits on a phone's zone
            + _zone_waits(conn, st, a, waits_shown)
            + f"<span class='said'>{e(said_)}</span>"
            + (f"<span class='counts'>{state}</span>" if state else "")
            + f"<div class='meta'>{e(GAP_TOPICS[a.kind])} · {e(role)}</div>"
            + (f"<div class='picks'>{labels}</div>" if labels else "")
            + (f"<div class='asm-ev'>{''.join(under[a.id])}</div>" if under.get(a.id) else "")
            + "</li>"
        )
    # the header counts the lines by state, in words: never pips that could read as "done"
    counts = (
        "".join(f"<span>{e(word)} {n}</span>" for word, n in tally.items()) if len(rows) > 1 else ""
    )
    return (
        "<section class='truths'><div class='h2row'><h2>What has to be true</h2>"
        f"<span class='tally'>{counts}</span></div>{lead}"
        f"<ul class='checklist'>{''.join(rows)}</ul></section>"
    )


def _working(st: ClaimState, names: Names) -> str:
    """The rules' working: the assumption and check tables, folded, as stored (ids stay ids),
    with the claim's own quoted words marked as cited."""
    d = st.decision
    out: list[str] = []
    coverage = {cv.assumption_id: cv for cv in (d.coverage if d else ())}
    if st.assumptions:
        out.append(
            "<h3>Assumptions</h3><table><thead><tr><th>Assumption</th><th>Kind</th><th>Core</th>"
            "<th>Covered (computed by the rules)</th></tr></thead>"
        )
        for a in st.assumptions:
            cv = coverage.get(a.id)
            cov = (
                "not computed"
                if cv is None
                else f"yes, at {cv.tier.value if cv.tier else '?'}"
                if cv.covered
                else "no"
            )
            out.append(
                f"<tr><td>{names.cite(a.text)}</td><td>{e(a.kind.value)}</td>"
                f"<td>{'yes' if a.is_core else 'no'}</td><td>{e(cov)}</td></tr>"
            )
        out.append("</table>")
    if st.checks:
        out.append(
            "<h3>Checks</h3><table><thead><tr><th>Check</th><th>Outcome</th>"
            "<th>What was searched</th><th>Detail</th></tr></thead>"
        )
        for ch in st.checks:
            out.append(
                f"<tr><td>{e(ch.check_name)} {e(ch.check_version)}</td>"
                f"<td>{e(ch.outcome.value)}</td><td>{names.cite(ch.searched)}</td>"
                f"<td>{names.cite(ch.detail)}</td>"
                "</tr>"
            )
        out.append("</table>")

    return _fold("table", "Rules' working", "".join(out), "working")


def _context_link(f: explain.Fit) -> str | None:
    return link("/selection/context", id=f.record_id) if f.record_id.startswith("msg:") else None


def _alternatives(conn: sqlite3.Connection, st: ClaimState) -> str:
    """Other explanations the records raise (core/hypotheses/); never part of the verdict."""
    if st.incomplete or not st.assumptions:
        return ""
    if st.edited_after_run:
        return (
            "<p class='muted'>Other explanations are worked out from the audited claim. The claim "
            f"{st.changed} changed after this audit, so they show again after a re-run.</p>"
        )
    alts = explain.alternatives(explain.load(conn), st.assumptions)
    if not alts:
        return ""
    # One fold, labeled with each lead's title; the report's fragment is shown whole when
    # opened, its headings one level under this section's.
    titles = "; ".join(e(a.title) for a in alts)
    full = alternatives_html(alts, _context_link).replace("<h4>", "<h3>").replace("</h4>", "</h3>")
    return _fold(
        "help", f"Other explanations to check ({len(alts)}): {titles}", full, "alternatives"
    )


def _verdict_forms(page: Page, st: ClaimState, back: str) -> str:
    """The expert's sign-off, inside the claim page's "Confirm or override the verdict" fold:
    how it works first, then the two forms."""
    cid = e(st.claim.id)
    return (
        "<p class='muted'>A confirmation or override applies to this run's verdict. After "
        "re-running the verdicts, confirm again. Supported needs supporting evidence you "
        "accepted on this claim, which the verdict then cites.</p>"
        + page.form(
            "/verdict",
            f"<input type='hidden' name='claim' value='{cid}'>"
            "<input type='hidden' name='action' value='confirm'>"
            "<input type='text' class='wide' name='note' maxlength='500' "
            "placeholder='Note (optional)'><br><button type='submit'>Confirm this verdict</button>",
            back=back,
            anchor="verdict",
        )
        + page.form(
            "/verdict",
            f"<input type='hidden' name='claim' value='{cid}'>"
            "<input type='hidden' name='action' value='override'>"
            # nothing is picked until the expert picks: a dropdown opened on Supported
            + _choice_bar(
                "verdict", "Your own verdict", ((v.value, v.value.capitalize()) for v in Verdict)
            )
            + "<input type='text' class='wide' name='note' required maxlength='1000' "
            "placeholder='Why (required; the report prints it as an expert override)'><br>"
            "<button type='submit'>Override the verdict</button>",
            back=back,
            anchor="verdict",
        )
    )


def _holdings(conn: sqlite3.Connection) -> str:
    held = case_holdings(conn)
    items = "".join(f"<li>{e(h)}</li>" for h in held) or "<li>No extraction imported.</li>"
    return f"<div class='holdings'><p>Sources in this case</p><ul>{items}</ul></div>"


def _edit_claim_form(page: Page, st: ClaimState, back: str) -> str:
    """The claim's wording, inside the claim page's "Edit this claim" fold: accept or remove it
    on one line, then the new wording. Once the wording is accepted, Accept as written stays as
    a quiet button, not the page's main one."""
    cid = e(st.claim.id)
    done = " done" if st.claim.status.value == "accepted" else ""
    return (
        page.form(
            "/claim/edit",
            f"<input type='hidden' name='claim' value='{cid}'>"
            "<button type='submit' name='status' value='accepted'>Accept as written</button>"
            "<button type='submit' name='status' value='removed'>Remove this claim</button>",
            cls=f"box wording-acts{done}",
            back=back,
            anchor="edit",
        )
        + "<p class='ev-sub'>Change the wording</p>"
        + page.form(
            "/claim/edit",
            f"<input type='hidden' name='claim' value='{cid}'>"
            "<input type='hidden' name='status' value='edited'>"
            f"<textarea name='text' rows='3' required>{e(st.claim.text)}</textarea><br>"
            "<button type='submit'>Save new wording</button>",
            back=back,
            anchor="edit",
        )
    )


# ---------------------------------------------------------------- one evidence item


def _reason(kind: str, reason: str | None) -> str:
    """Why an item was accepted or dismissed, by who said so."""
    if kind == "ai":
        return ai_reason(reason)
    return said(reason) if kind == "expert" else typed(reason)


def evidence_page(conn: sqlite3.Connection, page: Page, evidence_id: str) -> str | None:
    items = pipeline.load_evidence(conn, [evidence_id])
    if not items:
        return None
    item = items[0]
    claim_id = conn.execute(
        "SELECT a.claim_id, a.text FROM assumptions a WHERE a.id = ?", (item.assumption_id,)
    ).fetchone()
    back = link("/evidence", id=evidence_id)
    history = list(
        conn.execute(
            "SELECT seq, reviewer_kind, reviewer, status, reason, decided_at_utc"
            " FROM evidence_reviews"
            " WHERE evidence_id = ? ORDER BY seq",
            (evidence_id,),
        )
    )
    last_kind = conn.execute(
        "SELECT reviewer_kind FROM evidence_reviews WHERE evidence_id = ? ORDER BY seq DESC"
        " LIMIT 1",
        (evidence_id,),
    ).fetchone()
    out = ["<div class='pg-evidence'><h1>Evidence item</h1>"]
    if claim_id:
        out.append(
            # back to this item on the claim page, not the top of it: `item` opens it in the
            # evidence viewer when it is still open, and the fragment is the item's own id (its
            # card in the viewer, or its row under "Already decided")
            f"<p class='ev-of'>Claim <a href='{e(link('/claim', id=claim_id[0], item=item.id))}"
            f"#{e(urlquote(item.id, safe=''))}'>{e(claim_id[0])}</a>. Assumption: "
            f"{plain_ids(conn, claim_id[1])}</p>"
        )
    flagged = any(f.evidence_id == item.id for f in F.active_flags(conn))
    # Flag only an item in the audit on screen; one an older run dropped is not counted.
    st = claim_state(conn, claim_id[0]) if claim_id else None
    on_screen = (
        st is not None and st.decision is not None and item.id in {x.id for x in st.evidence}
    )
    sources = screen_records.Sources(conn)
    row = screen_records.record_rows(conn, [item.record_id], strip=True, sources=sources)[0]
    out.append(
        evidence_card(
            conn,
            page,
            item,
            last_kind[0] if last_kind else None,
            back,
            claim_id=claim_id[0] if on_screen else None,
            flagged=flagged,
            run_id=st.run_id if on_screen else None,
            challenged=(
                challenge.found_items(conn, pipeline.view_run(conn)) if on_screen else frozenset()
            ),
            around_link=False,
            found=forwarded.affected(conn),
            sources=sources,
            row=row,
        )
    )
    lines = build_context(conn, item.record_id, CONTEXT_WINDOW)
    # how to read the times of the card and of the messages around it (one thread, one phone)
    # and the card's Excel row; left out when the page shows neither
    how = screen_records.note(
        [row], sources, also=[item.ref.source_id], around=(ln.local_time for ln in lines)
    )
    if how:
        out.append(f"<p class='muted cited-note'>{how}</p>")
    out.append("<h2>Context</h2>")
    if lines:
        out.append("<div class='thread'>")
        out.append(_msgs(lines))
        out.append("</div>")
    else:
        out.append("<p class='muted'>No surrounding messages for this kind of record.</p>")
    out.append("<h2>Review history</h2>")
    if history:
        out.append(
            "<table><thead><tr><th>#</th><th>Reviewer</th><th>Status</th><th>Reason</th>"
            "<th>When (UTC)</th></tr></thead>"
            + "".join(
                f"<tr><td>{s}</td><td>{typed(who)}</td><td>{e(status)}</td>"
                f"<td>{_reason(kind, reason)}</td>"
                f"<td class='when'>{e(at)}</td></tr>"
                for s, kind, who, status, reason, at in history
            )
            + "</table>"
        )
    else:
        out.append("<p class='muted'>Not reviewed yet.</p>")
    out.append("</div>")
    return page.wrap("Evidence", "".join(out), run_banner(conn, page, back))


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


# ---------------------------------------------------------------- activity

ACTIVITY_NEWEST = 500
# The intro is one line. What it used to add (the trail stays out of the report unless included,
# and once included anyone who reads the report sees it) is said beside the report switch, where
# the choice is made.
ACTIVITY_LEDE = "Which claims and evidence you opened, and for how long."


def _step_item(s: activity.Step) -> str:
    p = s.payload
    if not s.is_view:
        item = s.evidence_id or s.claim_id
        return f"<span class='mono'>{e(item)}</span>" if item else ""
    bits = []
    ident = p.get("id")
    # ids, locators and query values come from the address or the case, not Mabillon's own words,
    # so they are shown as cited text (q), which the forbidden-word check leaves alone
    if p.get("page") == "/claim" and ident:
        bits.append(f"<a href='{e(link('/claim', id=str(ident)))}'>{q(str(ident))}</a>")
    elif p.get("page") == "/evidence" and ident:
        bits.append(f"<a href='{e(link('/evidence', id=str(ident)))}'>{q(str(ident))}</a>")
        if p.get("record_id"):
            bits.append(
                f"record {q(str(p['record_id']))} at {q(str(p.get('source_id', '')))} "
                f"{q(str(p.get('locator', '')))}"
            )
    elif ident:
        bits.append(q(str(ident)))
    listed = len(p.get("listed", [])) + int(p.get("listed_left_out", 0) or 0)
    if listed:
        bits.append(f"listed {listed} evidence item{'s' if listed != 1 else ''}")
    for k, v in (p.get("query") or {}).items():
        bits.append(f"{e(k)}={q(str(v))}")
    return "; ".join(bits)


def _report_switch(conn: sqlite3.Connection, page: Page) -> str:
    """The per-case switch for the report's Examiner activity table (off by default)."""
    on = activity.in_report(conn)
    # the warning sits where the choice is made
    state = (
        "<strong>In the report: included.</strong> Anyone who reads the report sees it."
        if on
        else "<strong>In the report: left out.</strong> Once included, anyone who reads the "
        "report sees it."
    )
    return page.form(
        "/activity/report",
        f"<p>{state}</p>"
        f"<input type='hidden' name='include' value='{'0' if on else '1'}'>"
        "<button type='submit'>"
        + ("Leave activity out of the report" if on else "Include activity in the report")
        + "</button>",
        "reportswitch",
        back="/activity",
    )


def activity_page(conn: sqlite3.Connection, page: Page, claim: str, show_all: bool) -> str:
    """The examiner's activity trail: page views and logged actions, per claim and in order."""
    trail = activity.steps(conn)
    total = activity.summary(trail)
    per = activity.by_claim(trail)
    claims = [
        cid
        for (cid,) in conn.execute("SELECT id FROM claims WHERE status != 'removed' ORDER BY id")
    ]
    idle = int(activity.IDLE.total_seconds() // 60)
    if total["views"]:
        seen = (
            f"{total['views']} page views in {total['sessions']} screen session"
            f"{'s' if total['sessions'] != 1 else ''}, by {typed(', '.join(total['examiners']))}, "
            f"from {screen_records.stamp(total['first_at'])} to "
            f"{screen_records.stamp(total['last_at'])}."
        )
    else:
        seen = "No page views are recorded for this case yet."
    out = [
        "<div class='pg-activity'>",
        "<h1>Activity</h1>",
        f"<p class='lede'>{e(ACTIVITY_LEDE)}</p>",
        "<details class='howcounted'><summary>How time on page is counted</summary>"
        "<p class='muted'>Time on page runs from opening a page to the next page opened. "
        "The screen runs no scripts, so Mabillon cannot tell what was on screen or read; a "
        f"stretch over {idle} minutes may include time away, and a page whose end was not "
        "recorded (the screen closed, or the next step came from elsewhere) is not timed; both "
        "are counted apart from totals. "
        "\u201cListed\u201d means the page linked to the item, not that it was opened.</p>"
        "</details>",
        # what was seen and the download on one line; the report switch under it
        f"<div class='actbar'><p>{seen}</p>"
        "<a class='dl' href='/activity.csv'>Download the trail (CSV)</a></div>",
        _report_switch(conn, page),
    ]
    out.append(
        "<h2>By claim</h2><table class='byclaim'><thead><tr><th>Claim</th>"
        "<th class='n'>Times opened</th><th>First opened (UTC)</th><th>Last opened (UTC)</th>"
        "<th class='n'>Time on its pages</th><th class='n'>Evidence items opened</th>"
        "<th class='n'>Evidence items listed</th><th class='n'>Actions</th></tr></thead>"
    )
    for cid in claims:
        a = per.get(cid)
        if a is None or not (a.opened or a.evidence_opened):
            out.append(
                f"<tr class='unopened'><td><a href='{e(link('/activity', claim=cid))}'>"
                f"{e(cid)}</a></td>"
                "<td>0</td><td colspan='5' class='muted'>not opened</td>"
                f"<td>{a.actions if a else 0}</td></tr>"
            )
            continue
        out.append(
            f"<tr><td><a href='{e(link('/activity', claim=cid))}'>{e(cid)}</a></td>"
            f"<td>{a.opened}</td><td class='when'>{screen_records.stamp(a.first_at)}</td>"
            f"<td class='when'>{screen_records.stamp(a.last_at)}</td>"
            f"<td>{e(activity.time_on_pages(a))}</td>"
            f"<td>{len(a.evidence_opened)}</td><td>{e(activity.listed_count(a))}</td>"
            f"<td>{a.actions}</td></tr>"
        )
    out.append("</table>")
    shown = [s for s in trail if not claim or s.claim_id == claim]
    cut = 0 if show_all else max(0, len(shown) - ACTIVITY_NEWEST)
    known = claim in claims  # an id typed into the address is shown as cited text, never linked
    head = f"Trail for claim {e(claim) if known else q(claim)}" if claim else "Trail"
    out.append(f"<h2>{head}</h2>")
    bar = []  # the trail's filter and paging links, as one row of controls
    if claim:
        bar.append("<a href='/activity'>Show every claim</a>")
        if known:
            bar.append(f"<a href='{e(link('/claim', id=claim))}'>Open claim {e(claim)}</a>")
        else:
            bar.append("<span class='muted'>No such claim in this case.</span>")
    if cut:
        more = {"claim": claim} if known else {}
        bar.append(
            f"<span class='muted'>Newest {ACTIVITY_NEWEST} of {len(shown)} shown.</span>"
            f"<a href='{e(link('/activity', all='1', **more))}'>Show all</a>"
        )
    if bar:
        out.append(f"<div class='trailbar'>{''.join(bar)}</div>")
    out.append(
        "<table class='trail'><thead><tr><th>#</th><th>When (UTC)</th><th>Examiner</th>"
        "<th>Page or action</th><th>Item</th><th class='n'>Time on page</th></tr></thead>"
    )
    for s in shown[cut:]:
        when = activity.duration(s.seconds, s.away) if s.is_view else ""
        # a page by its name; an action as the Audit log says it, without the reason given
        # (the log has it), or its id where it has no sentence
        said = "" if s.is_view else log_words.sentence(s.action, s.payload, brief=True)
        what = said or e(s.where)
        # only a page view has a time on the page: an action's item takes that cell's room too
        last = f"<td>{_step_item(s)}</td><td class='dur'>{e(when)}</td>"
        if not s.is_view:
            last = f"<td colspan='2'>{_step_item(s)}</td>"
        out.append(
            f"<tr><td>{s.seq}</td><td class='when'>{screen_records.stamp(s.at_utc)}</td>"
            f"<td>{typed(s.examiner)}</td><td>{what}</td>{last}</tr>"
        )
    out.append("</table></div>")
    return page.wrap("Activity", "".join(out), wide=True)


def _short(payload_json: str, limit: int = 400) -> str:
    try:
        p = json.loads(payload_json)
    except ValueError:
        return payload_json[:limit]
    if isinstance(p, dict) and "manifest" in p:
        p = {**p, "manifest": f"{len(p['manifest'])} claims"}
    text = json.dumps(p, ensure_ascii=False)
    return text if len(text) <= limit else text[:limit] + " ..."


def error_page(page: Page, status: int, message: str) -> str:
    back = (
        "<a class='button' href='/'>Go to the case</a>"
        if page.case_name is not None
        else "<a class='button' href='/cases'>Go to the case list</a>"
    )
    return page.wrap(
        "Error",
        f"<div class='pg-error'><h1>{status}</h1><p class='lede'>{e(message)}</p>"
        f"<p class='actions'>{back}<a href='/help'>Help</a></p></div>",
    )


def stored_verdict_page(page: Page, message: str, back: str) -> str:
    """A stored verdict the contract refuses (core/pipeline.py StoredVerdictInvalid): no page
    of the case can show it, so this says why and offers the one repair, a verdict re-run
    (core/review/redecide.py), which decides every claim again under the rules."""
    return page.wrap(
        "A stored verdict needs a re-run",
        "<div class='pg-error'><h1>A stored verdict cannot be shown</h1>"
        f"<p class='lede'>{e(message[:1].upper() + message[1:])}</p>"
        + page.form(
            "/redecide",
            "<button type='submit'>Re-run the verdicts</button> <span class='muted'>No model "
            "runs. Confirm or override the verdicts again afterwards.</span>",
            back=back,
        )
        + "<p class='actions'><a href='/help'>Help</a></p></div>",
    )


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


def name_form(page: Page, back: str = "") -> str:
    """The enter-your-name form; `back` is the page it sits on, so saving the name leaves the
    expert where they were instead of on the case page."""
    if page.expert:
        return ""
    return page.form(
        "/expert",
        "<p><strong>Your name</strong></p><div class='row'><input type='text' name='name' required "
        "maxlength='60' placeholder='Your name' aria-label='Your name'> "
        "<button type='submit'>Continue</button></div>",
        "box nameform",
        back,
    )


# ---------------------------------------------------------------- set up and run


def _import_coverage(conn: sqlite3.Connection, source_id: str) -> tuple[str, str]:
    """What the import read and what it did not (core/ingest/coverage.py): the headline, then
    the items to review. Text from the report goes through q(). Returns (shown, folded): a clean
    import's headline ("Imported all ... Nothing needs review.") waits in the row's Read more;
    a headline that says the format is unverified, that rows or parts were not imported or that
    items wait for review stays in view, with its items."""
    s = import_coverage.summary(conn, source_id)
    if s is None:
        return "", ""
    clean = (
        not s.attention
        and not s.format_unverified
        and s.headline.startswith("Imported all ")
        and not s.headline.startswith("Imported all 0 ")  # nothing read is worth saying
        and "not imported" not in s.headline
    )
    if clean:
        return "", f"<p>{e(s.headline)}</p>"
    out = f"<br>{e(s.headline)}"
    if s.attention:
        lis = "".join(f"<li>{import_coverage.render(i, q, e)}</li>" for i in s.attention)
        out += f"<ul>{lis}</ul>"
    return out, ""


# The short form of an untested format notice that stays in view on a file's row: the
# notice's own opening words and its check step (core/ingest/tested.py), so it cannot drift
# from them. The whole notice, with the stated version and the file name, is in the row's fold.
UNTESTED_SHORT = (
    tested.NOT_TESTED.split(":", 1)[0] + ". " + tested.CHECK_STEP.strip()
)  # "Untested export format. Check results against the source tool."
# The model note's first sentence, which stays in view when the model has not been checked
# (ui/app.py writes the note); the rest of the note folds under it.
NOT_CHECKED = "Not checked yet."


def _date_order_choice(off: str) -> str:
    return (
        "<p><label>Date order "
        + _select(
            "date_order",
            "<option value=''>let Mabillon work it out</option>"
            "<option value='mdy'>month first (3/4 is 4 March)</option>"
            "<option value='dmy'>day first (3/4 is 3 April)</option>",
            off,
        )
        + "</label></p>"
    )


def _upload_form(
    page: Page, kind: str, label: str, accept: str, disabled: bool, hint: str = ""
) -> str:
    """multipart form; the token comes before the file so the server checks it first."""
    off = " disabled" if disabled else ""
    return (
        "<form method='post' action='/case/import' enctype='multipart/form-data' class='box'>"
        + NO_ENTER
        + f"<input type='hidden' name='token' value='{e(page.token)}'>"
        + page.case_field()
        + f"<input type='hidden' name='kind' value='{e(kind)}'>"
        f"<p><strong>{e(label)}</strong>"
        + (f"<br><span class='muted'>{e(hint)}</span>" if hint else "")
        + "</p>"
        + (_date_order_choice(off) if kind == "report" else "")
        + f"<input type='file' name='file' accept='{e(accept)}' required{off}> "
        f"<button type='submit'{off}>Import</button></form>"
    )


STEPS = (
    ("files", "Files"),
    ("claims", "Claims"),
    ("owners", "Who used each phone"),
    ("model", "The model"),
    ("run", "Run the audit"),
)
# A file's limit, as the chip a closed Files row keeps in view: the untested notice's own opening
# words (core/ingest/tested.py), so the chip cannot drift from the notice.
_UNTESTED_HEAD = tested.NOT_TESTED.split(":", 1)[0]  # "Untested export format"
UNTESTED_CHIP = "Limit: " + _UNTESTED_HEAD[0].lower() + _UNTESTED_HEAD[1:]
# The coverage limit's own words (core/report/html.py COVERAGE), as its chip
NO_ABSENCE = "cannot show absence"
NO_ABSENCE_CHIP = NO_ABSENCE[0].upper() + NO_ABSENCE[1:]
IMPORT_CHIP = "Import needs review"
# A stipulation's standing limit: the words of the sentence that opens the step
# ("A stipulation you make, not a finding."), short
STIPULATED_CHIP = "Stipulated, not a finding"


def _step_states(
    ready: list, model_ok: bool | None = None, local: bool = True
) -> dict[str, bool | None]:
    """Each set-up step as done (True), to do (False) or with nothing to say yet (None), from
    the readiness checks (core.casework.cases.readiness, by each check's step). `local`: the
    case runs on this computer (or has not chosen), so the local model's check counts for the
    model step."""

    def step(name: str) -> bool | None:
        oks = [r.ok for r in ready if getattr(r, "step", "") == name]
        return all(oks) if oks else None

    chosen = step("model")
    return {
        "files": step("files") or False,
        "claims": step("claims") or False,
        "owners": step("owners"),
        "model": model_ok if chosen is None else chosen and (model_ok is not False or not local),
    }


def _chips(*chips: str) -> str:
    """Limit chips for a step's closed row. Each chip is (text) or already markup."""
    return "".join(c for c in chips if c)


def _chip(text: str, mark: str = "", title: str = "") -> str:
    tip = f" title='{e(title)}'" if title else ""
    return f"<span class='chip'{tip}>{icon(mark) if mark else ''}{e(text)}</span>"


def _step(
    name: str,
    title: str,
    state: str,
    fact: str,
    body: str,
    chips: str = "",
    is_open: bool = False,
    fold: bool = True,
) -> str:
    """One step of the rail. `state`: "now" is the step that needs the examiner, drawn as the
    one raised card, always open. Every other step is one row that opens in place (a native
    fold): "done", "todo" (still to do, after the one that needs you) or "idle" (nothing to do
    yet). `fact` and `chips` are HTML: the row's key fact and the limits it keeps in view.
    `fold` False: the step never shuts. Outside its turn it is a quiet open card, not a row:
    the model step, whose two consent boxes stay in view in every state."""
    head = f"<h2 id='{e(name)}'>{e(title)}</h2>"
    if state == "now":
        return (
            f"<li class='step now'><div class='panel'><div class='phead'>"
            "<span class='node cur' role='img' aria-label='To do'></span>"
            f"{head}"
            + (f"<p class='fact'>{fact}</p>" if fact else "")
            + (f"<span class='chips'>{chips}</span>" if chips else "")
            + f"</div>{body}</div></li>"
        )
    node = {
        "done": f"<span class='node ok' role='img' aria-label='Done'>{icon('check')}</span>",
        "todo": "<span class='node wait' role='img' aria-label='To do'></span>",
    }.get(state, "<span class='node wait' role='img' aria-label='Not yet'></span>")
    if not fold:
        return (
            f"<li class='step card {state}'><div class='panel'><div class='phead'>{node}{head}"
            + (f"<p class='fact'>{fact}</p>" if fact else "")
            + (f"<span class='chips'>{chips}</span>" if chips else "")
            + f"</div>{body}</div></li>"
        )
    return (
        f"<li class='step row {state}'><details class='panel srow'{' open' if is_open else ''}>"
        f"<summary>{node}{head}<span class='fact'>{fact}</span>"
        + (f"<span class='chips'>{chips}</span>" if chips else "")
        + f"<span class='chev'>{icon('down')}</span></summary>"
        f"<div class='body'>{body}</div></details></li>"
    )


def _file_rows(
    conn: sqlite3.Connection, srcs: list, govdocs: dict, counts: dict[str, int]
) -> tuple[list[str], list[str], str]:
    """The Files step's rows, the hash table's rows, and the limit chips its closed row keeps
    in view: an untested export format, a report that cannot show absence, an import with
    something to review."""
    rows: list[str] = []
    hashes: list[str] = []
    untested = review = False
    absence: list[str] = []
    for nth, (sid, kind, fidelity, extraction, fname, sha, tool, tver, at) in enumerate(srcs, 1):
        when = f"<span class='when' title='{e(at)}'>Imported {e(at[:19].replace('T', ' '))} UTC"
        when += "</span>"
        if sid in govdocs:
            n = conn.execute(
                "SELECT COUNT(*) FROM govdoc_paragraphs p JOIN govdocs g ON g.id = p.govdoc_id"
                " WHERE g.source_id = ?",
                (sid,),
            ).fetchone()[0]
            rows.append(
                f"<li>{icon('doc')}<b>{q(fname)}</b><span class='num'>{_n(n, 'paragraph')}</span>"
                f"<div class='more'><span class='mono'>{e(sid)}</span>"
                f"<div>government document: {q(govdocs[sid][1])} ({e(govdocs[sid][2])})</div>"
                f"{when}</div></li>"
            )
        else:
            ext = {"unknown": ", extraction type not known", "not_applicable": ""}.get(
                extraction, f", {EXTRACTION.get(extraction, extraction).lower()} extraction"
            )
            what = (
                f"<div>{e(SOURCE_KIND.get(kind, kind))}{e(ext)}</div>"
                f"<div class='coverage made-by' title='{e(kind)}, {e(extraction)}'>Made by "
                f"{e(tool)} {e(tver or '')}</div>"
            )
            # One short line per limit stays in view (an untested format, a report that
            # cannot show absence, an import with something to review); the full notice,
            # a clean import's headline and the records note wait in the row's Read more.
            folded = []
            fc = tested.for_source(conn, sid)
            if fc is not None and not fc.tested:
                untested = True
                what += f"<p class='format-short'><strong>{e(UNTESTED_SHORT)}</strong></p>"
                folded.append(format_notice(fc))
            elif fc is not None:
                what += format_notice(fc)
            shown, quiet = _import_coverage(conn, sid)
            said = COVERAGE.get(fidelity, fidelity)
            if NO_ABSENCE in said.lower() and said not in absence:
                absence.append(said)
            cov = e(said) + shown
            folded.append(quiet)
            note = _records_note(conn, sid, counts.get(sid, 0))
            beside = ""
            if note and ("not stored as records" in note or shown):
                # rows the import dropped stay in view beside the count they explain, and
                # so does any note whose import headline is in view (it explains why the
                # count differs from that headline's)
                beside = f"<span class='muted rec-note'>{note}</span>"
            else:  # a clean import: rows kept as accounts, or a row holding two records
                folded.append(f"<p>{note}.</p>" if note else "")
            review = review or bool(shown) or "not stored as records" in (note or "")
            if any(folded):
                # numbered, so no two folds on the page read the same to a screen reader
                cov += read_more("", "".join(folded), f"about file {nth}")
            rows.append(
                f"<li>{icon('table')}<b>{q(fname)}</b>"
                f"<span class='num'>{_n(counts.get(sid, 0), 'record')}</span>"
                f"<div class='more'><span class='mono'>{e(sid)}</span>{beside}{what}"
                f"<div class='coverage'>{cov}</div>{when}</div></li>"
            )
        hashes.append(f"<tr><td>{q(fname)}</td><td class='mono hash'>{e(sha)}</td></tr>")
    chips = _chips(
        _chip(UNTESTED_CHIP, "flask", UNTESTED_SHORT) if untested else "",
        _chip(NO_ABSENCE_CHIP, title="; ".join(absence)) if absence else "",
        _chip(IMPORT_CHIP) if review else "",
    )
    return rows, hashes, chips


def _audit_card(conn: sqlite3.Connection, audited: str) -> str:
    """The last finished audit, beside the steps: its date and one mark per claim, by verdict,
    as a link to Claims. A Supported mark is green only where its verdict earned it (_vcls), so
    support that rests on the AI reviewer, or is not current, stays ink here too."""
    states = queue(conn)
    by: dict[str, list[ClaimState]] = {g: [] for g, _ in GROUPS}
    for st in states:
        by[_verdict_group(st)].append(st)
    if not states:
        return ""
    marks, said = [], []
    for g, name in GROUPS:
        if g == "you" or not by[g]:
            continue
        said.append(f"{len(by[g])} {name}")
        for i, st in enumerate(by[g]):
            cls = _vcls(st) if g == "sup" else ("v-nt" if g == "not" or st.untested else "")
            marks.append(f"<i class='s {g}{' first' if i == 0 else ''} {cls}'></i>")
    legend = "".join(
        f"<li class='{g}'><span class='n'>{len(by[g])}</span>{icon(_group_icon(g, by[g]))}"
        f"<span>{e(name)}</span></li>"
        for g, name in GROUPS
        if g != "you" and by[g]
    )
    return (
        f"<a class='sidecard audit' href='/claims' aria-label='Audited {e(audited)}: "
        f"{e(', '.join(said))}. Open Claims'><span class='hd'><span class='lbl'>Audited</span>"
        f"<span>{e(audited)}</span></span><span class='tally' aria-hidden='true'>"
        f"{''.join(marks)}</span><ul class='legend'>{legend}</ul></a>"
    )


def setup_page(
    conn: sqlite3.Connection,
    page: Page,
    *,
    inputs_folder: str,
    order: list[str],
    ready: list,  # core.casework.cases.Ready
    counts: dict[str, int],
    model_lines: list[tuple[str, str]] | None,
    model_note: str,
    estimate: str,
    job_kind: str | None,
    resumable: str | None,
    protection: str = "plain",  # core.casework.protect.state
    recovery_key: str | None = None,
    recovery_unconfirmed: bool = False,
    cloud: object | None = None,  # core.casework.cloud.CloudChoice
    cloud_case: dict | None = None,  # the case's saved cloud settings
    cloud_key: str | None = "",  # None: a key is set up; else why not
    cloud_key_from: str | None = None,  # core.llm.cloud.key_source
    model_ok: bool | None = None,  # the last model check passed, failed, or none ran
    audited: str | None = None,  # the date of the last finished audit, if one finished
    backup_root: str | None = None,  # where a backup goes by default; None: no backup here
    open_claims: bool = False,  # the request asked for the folded claims table open
    open_step: str = "",  # the request asked for this step's (or fold's) row open
) -> str:
    """Set up and run as a rail of five steps. A done step is one row (its name, its key fact
    and the limits it keeps in view) that opens in place; the step that needs the examiner is
    the one raised card, open; a step still to do after it is a quiet row. Beside the rail, the
    case's facts and the last audit; under it, the case file's housekeeping (name, encryption,
    backup)."""
    busy = job_kind is not None
    audit_busy = job_kind == "audit"
    saved = cloud_case or {}
    local = not saved.get("allowed")
    # No refresh while the recovery key is on screen: it must not vanish mid-copy.
    refresh = 10 if busy and recovery_key is None else None
    state = _step_states(ready, model_ok, local)
    where = [r for r in ready if getattr(r, "step", "") == "model"]
    unready = [r for r in where if not r.ok]
    blocking = [r for r in ready if not r.ok and r.blocks and r.acknowledge is None]

    # which step needs the examiner: the first still to do. Claims are proposed on the case's
    # model, so with no claim yet and no choice of where the AI runs, that choice comes first.
    todo = [name for name, _ in STEPS[:4] if state[name] is False]
    now = todo[0] if todo else None
    if now == "claims" and not order and unready and state["model"] is False:
        now = "model"
    run_waits = audited is None or bool(resumable)
    if now is None and (run_waits or audit_busy) and not blocking:
        now = "run"

    def kind(name: str) -> str:
        if name == now:
            return "now"
        return {True: "done", False: "todo"}.get(state[name], "idle")  # type: ignore[arg-type]

    def shown(name: str) -> bool:
        """The step's row is drawn open: it was asked for, or the page reloads itself (a reload
        would snap shut a row opened by hand)."""
        return bool(refresh) or open_step == name or (name == "claims" and open_claims)

    def back(name: str) -> str:
        """Where a form in the step comes back to. The screen runs no scripts and the server
        never sees a fragment, so a form in a row that opens in place says which row to draw
        open again."""
        return "/setup" if name == now else f"/setup?open={name}"

    steps: list[str] = []

    # 1. files
    srcs = sources(conn)
    govdocs = {r[0]: r for r in conn.execute("SELECT source_id, title, doc_kind FROM govdocs")}
    rows, hashes, file_chips = _file_rows(conn, srcs, govdocs, counts)
    n_gov = sum(1 for s in srcs if s[0] in govdocs)
    n_rep = len(srcs) - n_gov
    if state["files"]:
        files_fact = e(f"{_n(n_rep, 'phone report')}, {_n(n_gov, 'government document')}")
    else:
        files_fact = e(
            " ".join(r.text for r in ready if getattr(r, "step", "") == "files" and not r.ok)
        )
    out = [
        f"<ul class='files'>{''.join(rows)}</ul>" if rows else "<p class='muted'>No files yet.</p>"
    ]
    # right after the import, before the first audit: the phone-zone question, once per phone
    # whose zone only its file states (signed 2026-12-25). Until each is answered the row stays
    # open before the first audit, so the question is asked, not folded away.
    out.append(_zone_question(conn, page, back("files"), heading="h3"))
    zone_open = zone_question_pending(conn) and (
        conn.execute("SELECT 1 FROM pipeline_runs LIMIT 1").fetchone() is None
    )
    out.append(
        "<details class='fold'><summary>Hashes and where the copies are kept</summary>"
        "<p class='muted'>Read-only copies in "
        f"<span class='mono'>{e(inputs_folder)}</span>. Your original files are not changed."
        "</p>"
        + (
            "<table class='tidy hashes'><thead><tr><th>File</th><th>SHA-256</th></tr></thead>"
            + "".join(hashes)
            + "</table>"
            if hashes
            else ""
        )
        + "</details>"
    )
    has_run = conn.execute("SELECT 1 FROM pipeline_runs LIMIT 1").fetchone() is not None
    if srcs and not has_run:
        options = "".join(
            f"<option value='{e(s[0])}'>{value(s[4])}</option>" for s in srcs
        )  # s = (id, kind, fidelity, extraction, file name, ...)
        out.append(
            "<details class='fold' id='remove-file'><summary>Remove a wrongly imported file"
            "</summary><p class='muted'>Only before the first audit. Mabillon's copy and its "
            "records go; your original file is not touched, and the audit log keeps the "
            "removal with the file's SHA-256.</p>"
            + page.form(
                "/case/remove_file",
                f"<label>File {_select('source', options)}</label> "
                "<input type='text' name='reason' required maxlength='500' size='40' "
                "placeholder='Why, in one sentence' aria-label='Why the file is removed'> "
                f"<button type='submit'{' disabled' if busy else ''}>Remove the file</button>",
                back=back("files"),
                anchor="files",
            )
            + "</details>"
        )
    out.append(
        f"<details class='add-files'{'' if n_rep else ' open'}><summary>Add a file"
        "</summary><div class='uploads'>"
        + _upload_form(page, "govdoc", "Government document (PDF)", ".pdf", busy)
        + _upload_form(
            page,
            "report",
            "Phone report",
            ".xlsx,.pdf,.ufdr,.zip,.xml",
            busy,
            hint="Cellebrite or Magnet AXIOM. Tested: UFDR report version 7.48 only.",
        )
        + "</div></details>"
    )
    steps.append(
        _step(
            "files",
            "Files",
            kind("files"),
            files_fact,
            "".join(out),
            file_chips + (_chip("Time zone question") if zone_open else ""),
            shown("files") or zone_open,
        )
    )

    # 2. claims
    out = []
    claims = {c.id: c for c in pipeline.load_claims(conn, include_removed=True)}
    has_paras = conn.execute("SELECT 1 FROM govdoc_paragraphs LIMIT 1").fetchone() is not None
    if not has_paras:
        out.append("<p class='muted'>Import the government document first.</p>")
    else:
        # Claims are proposed on the case's model, so the button names it, and waits (with a
        # link to step 4) until where the AI runs is chosen and can run: the app refuses then.
        on = (
            ""
            if unready or saved.get("chosen") is not True
            else " with Opus"
            if saved.get("allowed") is True
            else " with the local model"
        )
        if not where:  # no choice to make on this screen: the local model, as before
            on = " with the local model"
        wait = (
            f"<p class='muted'>First, step 4: <a href='#model'>{e(unready[0].text)}</a></p>"
            if unready
            else ""
        )
        # the step's one main action, while the case has no claim and the step needs you
        lead = " class='primary'" if now == "claims" and not order else ""
        out.append(
            page.form(
                "/claims/propose",
                f"<div class='inline-actions'><button type='submit'{lead}"
                + (" disabled" if busy or unready else "")
                + f">Propose claims{on}</button>"
                "<a class='button' href='/claim/new'>Add a claim yourself</a></div>"
                + wait
                + "<p class='muted'>Nothing is audited until you accept it.</p>",
                "plain",
                back="/setup",
                anchor="claims",
            )
        )
    removed = [c for c in claims.values() if c.status.value == "removed"]
    waiting = [cid for cid in order if claims[cid].status.value == "proposed"]
    if order or removed:
        # After an audit with nothing left to decide, the table is reference: it folds. The
        # screen runs no scripts and the server never sees a fragment, so a form in the table
        # comes back with ?claims=1 and the table (and its step's row) is drawn open again.
        # That holds while a claim still waits too: deciding the last one folds the table, and
        # the row must stay in view. While any job runs the page reloads itself, which would
        # close a fold opened by hand, so the table stays in view then.
        folded = audited is not None and not waiting and not busy
        cback = "/setup?claims=1" if audited is not None and not audit_busy else back("claims")
        if folded:
            n_c, n_r = len(order), len(removed)
            said = f"{n_c} claim{'' if n_c == 1 else 's'}" + (f" and {n_r} removed" if n_r else "")
            out.append(
                f"<details class='fold' id='claims-table'{' open' if open_claims else ''}>"
                f"<summary>{said}: reword, reorder or remove one</summary>"
            )
        # why each proposed claim waits for the examiner on its own, worked out once for the page
        log = Proposals(conn) if waiting else None
        why = {
            cid: why_alone(
                conn, claims[cid].paragraph_id, claims[cid].text, claims[cid].claim_type, log
            )
            for cid in waiting
        }
        moved = retyped(conn)
        out.append(
            "<table class='tidy claim-order'><thead><tr><th>#</th><th>Claim</th>"
            "<th>Status</th><th>Text</th><th>Decide</th></tr></thead>"
        )
        doc = load_paragraphs(conn)
        entered = [ev.name for ev in case_events.stored(conn)]
        dates: Dates = {}
        for n, cid in enumerate(order, 1):
            c = claims[cid]
            place = _where_short(conn, c.paragraph_id)
            sent = {x.paragraph_id for x in a.places} if (a := why.get(cid)) else set()
            points = _points(
                conn,
                tuple(
                    p
                    for p in pointers(c.text, c.paragraph_id, doc, entered, dates)
                    if p.paragraph_id not in sent  # shown already
                ),
            )
            out.append(
                f"<tr id='claim-{e(cid)}'><td class='brief'>{n}</td><td class='brief'>"
                f"<a href='{e(link('/claim', id=cid))}'>"
                f"{e(claim_name(conn, cid, c.paragraph_id))}</a>"
                f"<span class='where'>{e(place)}</span>"
                f"<span class='kind'>{e(c.claim_type.value.replace('_', ' '))}</span></td>"
                f"<td class='brief'>{e(c.status.value)}"
                f"{' (added by the expert)' if c.model_run_id is None else ' (model)'}</td>"
                f"<td>{q(c.text)}{_claim_marks(why.get(cid))}{points}"
                f"{_claim_type_note(page, c, moved.get(cid), audit_busy, cback)}"
                f"{_claim_paragraph(conn, c, bool(why.get(cid)))}</td>"
                f"<td class='decide'>"
                f"{_claim_buttons(page, cid, c.status.value, c.text, audit_busy, cback)}"
                "</td></tr>"
            )
        out.append("</table>")
        if waiting and not audit_busy:
            alone = [a for cid in waiting if (a := why[cid])]
            n_w = len(waiting) - len(alone)
            # a claim can wait for several reasons; it is counted once, under the first
            unclear = sum(a.unclear for a in alone)
            limited = sum(bool(a.limits) and not a.unclear for a in alone)
            other = sum(bool(a.elsewhere) and not (a.unclear or a.limits) for a in alone)
            alone = [a for a in alone if not (a.unclear or a.limits or a.elsewhere)]
            named = sum(bool(a.names) for a in alone)
            placed = sum(bool(a.places) and not a.names for a in alone)
            broken = sum(bool(a.broken) and not (a.names or a.places) for a in alone)
            held_note = "".join(
                f" {n} {(one if n == 1 else many)} and wait{'s' if n == 1 else ''} for you one by"
                " one."
                for n, one, many in (
                    (
                        unclear,
                        "does not say which record it means",
                        "do not say which record they mean",
                    ),
                    (
                        limited,
                        "leaves out or changes a limit its paragraph gives",
                        "leave out or change a limit their paragraph gives",
                    ),
                    (
                        other,
                        "gives a date, time or count that may be another record's",
                        "give a date, time or count that may be another record's",
                    ),
                    (
                        named,
                        "writes a name or number its paragraph does not",
                        "write a name or number their paragraph does not",
                    ),
                    (
                        placed,
                        "takes a detail from an earlier paragraph or a table",
                        "take a detail from an earlier paragraph or a table",
                    ),
                    (
                        broken,
                        "uses a word the document breaks across a line",
                        "use a word the document breaks across a line",
                    ),
                    (
                        len(alone) - named - placed - broken,
                        "had a full stop or comma taken out of its quote",
                        "had a full stop or comma taken out of their quote",
                    ),
                )
                if n
            )
            out.append(
                page.form(
                    "/claims/accept_all",
                    f"<input type='hidden' name='claims' value='{e(','.join(waiting))}'>"
                    "<div class='inline-actions'>"
                    + (
                        "<button type='submit'>Accept all "
                        f"{n_w} proposed claim{'s' if n_w != 1 else ''} as written</button>"
                        if n_w
                        else ""
                    )
                    + "<span class='muted'>"
                    + ("Read them first. Each acceptance is logged under your name." if n_w else "")
                    + f"{held_note if n_w else held_note.lstrip()}</span></div>",
                    "plain",
                    back=cback,
                    anchor="claims",
                )
            )
        if removed:
            out.append(
                "<div class='removed'><p class='muted'>Removed, not audited.</p><ul>"
                + "".join(
                    f"<li><a href='{e(link('/claim', id=c.id))}'>"
                    f"{e(claim_name(conn, c.id, c.paragraph_id))}</a>"
                    + (
                        ""
                        if audit_busy
                        else page.form(
                            "/claim/edit",
                            f"<input type='hidden' name='claim' value='{e(c.id)}'>"
                            "<button type='submit' name='status' value='accepted'>Put back"
                            "</button>",
                            "inline",
                            cback,
                            "claims",
                        )
                    )
                    + "</li>"
                    for c in removed
                )
                + "</ul></div>"
            )
        if folded:
            out.append("</details>")
    if has_paras and job_kind != "propose":  # half a proposal would list what is not read yet
        out.append(_left_out_box(conn, left_out(conn)))
    if has_paras:
        out.append(_events_box(conn, page, audit_busy, back("claims")))
    if state["claims"]:
        claims_fact = e(f"{_n(len(order), 'claim')} to audit")
    else:
        claims_fact = e(
            " ".join(r.text for r in ready if getattr(r, "step", "") == "claims" and not r.ok)
        )
    steps.append(
        _step("claims", "Claims", kind("claims"), claims_fact, "".join(out), "", shown("claims"))
    )

    # 3. owners, then the other people the document names
    people = [
        name
        for (name,) in conn.execute(
            "SELECT p.name FROM stipulations s JOIN persons p ON p.id = s.person_id"
            " WHERE s.kind = 'device_owner' AND s.status = 'confirmed' ORDER BY s.subject_id"
        )
    ]
    if state["owners"]:
        owners_fact = q(", ".join(dict.fromkeys(people)))
    elif state["owners"] is False:
        owners_fact = e(
            " ".join(r.text for r in ready if getattr(r, "step", "") == "owners" and not r.ok)
        )
    else:
        owners_fact = "No devices imported."
    steps.append(
        _step(
            "owners",
            "Who used each phone",
            kind("owners"),
            owners_fact,
            _devices(conn, page, back("owners"), heading=False) + _identities_step(conn),
            _chip(STIPULATED_CHIP) if people else "",
            shown("owners"),
        )
    )

    # 4. where the AI runs (chosen first: claims are proposed on it), then the local model
    out = []
    check_form = page.form(
        "/model/check",
        "<div class='inline-actions'><button type='submit'"
        + (" disabled" if busy else "")
        + ">Check the model now</button></div>",
        "plain",
        back=back("model"),
        anchor="model",
    )
    lines = (
        "<ul>"
        + "".join(
            f"<li>{'' if lvl == 'ok' else '<strong>'}{e(msg)}"
            f"{'' if lvl == 'ok' else '</strong>'}</li>"
            for lvl, msg in model_lines
        )
        + "</ul>"
        if model_lines
        else ""
    )
    model_fold = True
    unchecked = model_note.startswith(NOT_CHECKED + " ")
    if model_ok is False:
        local_said = "Local model failed its check"
    elif model_ok:
        local_said = "Local model passed its check"
    elif unchecked:
        local_said = "Local model not checked yet"
    else:
        local_said = "The local model"
    if cloud is not None:
        # The check of the local model sits under the choice that needs it. With Fast chosen
        # the local model is not used, and the line says so. It says chosen, not runs: Fast may
        # be chosen and unable to run (no key). Open while a check runs or has a result to
        # read: the page reloads itself during a check, and a reload would close a fold the
        # expert opened; a failed check's lines are never left folded.
        opened = " open" if model_lines or job_kind == "model_check" or model_ok is False else ""
        local_fold = (
            f"<details class='fold' id='local-model'{opened}><summary>"
            + (
                f"{icon('computer')}{e(local_said)}"
                if local
                else "The local model: not used while Fast is chosen for this case"
            )
            + "</summary>"
            + (
                "<p class='muted'>Needed only for a case that runs on this computer.</p>"
                if local
                else ""
            )
            + lines
            + f"<p class='muted'>{e(model_note)}</p>"
            + check_form
            + "</details>"
        )
        out.append(
            cloud_section(
                page,
                cloud,
                saved,
                cloud_key,
                job_kind in ("audit", "propose"),
                key_from=cloud_key_from,
                encrypted=protection != "plain",
                local_model=local_fold,
                back=back("model"),
                lead=now == "model",
            )
        )
        model_title = "Where this case's AI runs" if now == "model" else "The model"
        # The choice never shuts: the consent box and the box about sexual material involving
        # a minor stay in view in every state, also once the choice is saved. Outside its turn
        # the step is a quiet open card, not a row, and the card's own first line says where
        # the AI runs, so the step's head carries no fact of its own.
        model_fold = False
        model_fact = ""
        model_chip = ""
        if saved.get("chosen") is not True:
            model_chip = "Not chosen yet"
        elif unready:
            model_chip = "Cannot run yet"
        elif model_ok is False and local:
            model_chip = "The model failed its check"
    else:  # no choice to make on this screen: the local model, as before
        out.append(lines)
        if unchecked:
            # "Not checked yet." shows; how the check runs and how long the first takes fold.
            out.append(
                read_more(e(NOT_CHECKED), f"<p>{e(model_note)}</p>", "about the model check")
            )
        else:
            out.append(f"<p class='muted'>{e(model_note)}</p>")
        out.append(check_form)
        model_title = "The model"
        model_fact = e(local_said)
        model_chip = "The model failed its check" if model_ok is False else ""
    steps.append(
        _step(
            "model",
            model_title,
            kind("model"),
            model_fact,
            "".join(out),
            f"<span class='chip todo'>{e(model_chip)}</span>" if model_chip else "",
            shown("model"),
            model_fold,
        )
    )

    # 5. run
    out = []
    # A line still to do links to its step above, so the list is also the way there. The done
    # lines are the rows of the rail, each with its fact.
    anchors = {"files": "files", "claims": "claims", "owners": "owners", "model": "model"}

    def todo_line(text: str, step: str) -> str:
        anchor = anchors.get(step)
        return f"<a href='#{anchor}'>{text}</a>" if anchor else text

    waits = [
        "<li class='todo'><strong>To do</strong>: "
        f"{todo_line(e(r.text), getattr(r, 'step', ''))}</li>"
        for r in ready
        if not r.ok
    ]
    if model_ok is False and local:
        waits.append(
            "<li class='todo'><strong>To do</strong>: the model failed its check. "
            "<a href='#model'>See step 4.</a></li>"
        )
    if waits:
        out.append(f"<ul class='ready'>{''.join(waits)}</ul>")
    if resumable:
        out.append(f"<p><strong>{e(resumable)}</strong></p>")
    # "Rough estimate for 23 claims: about 6 h 52 min." shows; how it was worked out (calls per
    # claim, seconds per call, the computer it was measured on) folds. A case audited before
    # has a second note to fold, and the two share one Read more (below), not one each.
    head, how = estimate.partition(" (")[::2]
    # a time measured on another computer says so in view, not only in the fold
    head += ", not measured on this computer." if "not this computer" in how else "."
    again_too = bool(audited) and not resumable and not audit_busy
    if how and again_too:
        out.append(f"<p class='short'>{e(head)}</p>")
    elif how:
        out.append(read_more(e(head), f"<p>{e(estimate)}</p>", "about the estimate"))
    else:
        out.append(f"<p>{e(estimate)}</p>")
    acks = "".join(
        f"<p><label><input type='checkbox' name='{e(r.acknowledge)}' value='1'> Run without it: "
        "I accept that checks on who sent a message may come back inconclusive.</label></p>"
        for r in ready
        if not r.ok and r.acknowledge
    )
    if audit_busy:
        out.append("<p><a href='/run'>The audit is running. See its progress.</a></p>")
    else:
        start = "Resume the audit" if resumable else "Start the audit"
        again = ""
        if audited and not resumable:
            start = "Run the full audit again"
            again = read_more(
                f"This case was audited on {e(audited)}. To apply decisions you made since, use "
                "Re-run verdicts instead.",
                (f"<p>{e(estimate)}</p>" if how else "")
                + f"<p>This case was audited on {e(audited)}. Running it again "
                "sends every claim through the model again, for hours; your evidence decisions "
                "are kept. To apply decisions you made since, use Re-run verdicts in the "
                "Verdicts are out of date banner instead (rules only, no model).</p>",
                "about running the audit again",
            )
        off = " disabled" if (busy or blocking) else ""
        # the page's main action while the audit is what waits; running a finished audit
        # again is not, so that button is a plain one
        lead = " class='primary'" if run_waits else ""
        out.append(
            page.form(
                "/audit/start",
                acks + again + "<details class='options'><summary>More options</summary>"
                "<div class='checks'><label><input type='checkbox' name='ai_review' value='1'> "
                "Also run the AI reviewer. It sorts evidence and decides nothing.</label>"
                "<label><input type='checkbox' name='label_all' value='1'> Also label claims a "
                "failed check already decides. Their verdict cannot change.</label><label><input "
                "type='checkbox' name='no_challenge' value='1'> Skip the challenge step, code's "
                "search for what undercuts a claim close to supported.</label></div></details>"
                "<div class='inline-actions'>"
                f"<button type='submit'{lead}{off}>"
                f"{icon('lock') if blocking else ''}{start}</button>"
                "</div>",
                back="/run",
            )
        )
    run_done = bool(audited) and not resumable and not audit_busy
    if now == "run":
        node = "<span class='node cur' role='img' aria-label='To do'></span>"
    elif run_done and not todo:
        node = f"<span class='node ok' role='img' aria-label='Done'>{icon('check')}</span>"
    else:
        node = (
            "<span class='node wait' role='img' aria-label='Not yet'>"
            f"{icon('lock') if blocking else ''}</span>"
        )
    steps.append(
        f"<li class='step {'now' if now == 'run' else 'later'}'><div class='panel'>"
        f"<div class='phead'>{node}<h2 id='run'>Run the audit</h2></div>{''.join(out)}</div></li>"
    )

    # the headline: what the page waits for
    needs = len(todo) + (1 if run_waits and not audit_busy else 0)
    if busy:
        headline = {
            "audit": "The audit is running",
            "propose": "Proposing claims",
            "model_check": "Checking the model",
        }.get(job_kind or "", "Working in the background")
    elif not srcs:
        headline = "Start with the files"
    elif needs:
        headline = f"{needs} step{'s' if needs > 1 else ''} need{'' if needs > 1 else 's'} you"
    else:
        headline = "Every step is done"
    done = sum(
        1
        for name, _ in STEPS
        if name != now and (state.get(name) or (name == "run" and run_done and not todo))
    )
    hero = f"<header class='hero'><h1>{e(headline)}</h1></header>"

    # the case file: housekeeping that is not a step
    name_row = name_form(page, "/setup")
    casefile = (
        (f"<div class='cfrow' id='name'>{icon('user')}{name_row}</div>" if name_row else "")
        + encryption_section(page, protection, busy, recovery_key is not None, shown("encryption"))
        + (
            backup_section(page, busy, backup_root, protection, shown("backup"))
            if backup_root is not None
            else ""
        )
    )
    locked = {"plain": "Not encrypted", "partial": "Not finished"}.get(protection, "Encrypted")
    side = (
        "<aside class='side' aria-label='This case'><div class='sidecard'><h2>This case</h2>"
        "<dl class='kv'>"
        f"<div><dt>Files</dt><dd>{len(srcs)}</dd></div>"
        f"<div><dt>Hashes</dt><dd>{'SHA-256' if srcs else 'None yet'}</dd></div>"
        f"<div><dt>Claims</dt><dd>{len(order)}</dd></div>"
        f"<div><dt>Encryption</dt><dd>{locked}</dd></div></dl></div>"
        + (_audit_card(conn, audited) if audited else "")
        + "</aside>"
    )
    body = (
        "<div class='pg-setup'>"
        + hero
        + recovery_box(page, recovery_key, recovery_unconfirmed)
        + "<div class='cols'><div class='rail'>"
        f"<ol class='steps' aria-label='Steps: {done} of {len(STEPS)} done'>"
        f"{''.join(steps)}</ol>"
        f"<h2 class='cf-head'>Case file</h2><div class='casefile'>{casefile}</div></div>"
        f"{side}</div></div>"
    )
    if refresh:
        # A page that reloads itself every few seconds would snap an opened fold shut each
        # time, so while a job runs the folds are drawn open: the long text shows, as before.
        body = _FOLD.sub(_drawn_open, body)
    return page.wrap("Set up and run", body, refresh=refresh)


# What shows of the Fast explanation before "Read more": its first sentence, word for word from
# core.casework.cloud.FAST_EXPLAINED (a test holds it to that), so the short line cannot drift
# from the signed text. Only the sentence that says something is sent: "never leave this
# computer" without the list of what is sent beside it would read as if nothing from the phones
# goes out, so that sentence stays with the list, in the fold. The consent box under it, always
# in view, says that excerpts of the evidence are sent.
FAST_SHORT = ("With Fast, Mabillon sends one question at a time to Anthropic.",)


def _cloud_now(choice: object, saved: dict) -> str:
    """Where the case's AI runs now, in one line: not chosen, Fast, Fast that cannot run yet, or
    this computer, each with the choice's own reason."""
    from core.casework.cloud import FAST, LOCAL

    why = str(getattr(choice, "why", ""))
    if saved.get("chosen") is not True:
        return "Choose before proposing claims or running the audit."
    if getattr(choice, "use", False):
        return f"{FAST}. {why}"
    if saved.get("allowed") is True:
        return f"{FAST} is chosen, but it cannot run yet. {why.removeprefix('Local model: ')}"
    return f"{LOCAL}. {why.removeprefix('Local model: ')}"


def cloud_section(
    page: Page,
    choice: object,
    saved: dict,
    key_problem: str | None,
    busy: bool,
    key_from: str | None = None,
    encrypted: bool = False,
    local_model: str = "",
    back: str = "/setup",
    lead: bool = False,
) -> str:
    """The model step's choice of where the case's AI runs: Fast (Opus through Anthropic,
    recommended) or on this computer, as two cards, each with what it needs under it (the key;
    the local model's check, `local_model`). Nothing is pre-chosen and the attestation is never
    pre-ticked: it is the expert's own statement, made each time Fast is chosen. The two consent
    boxes sit under the cards, whole and never folded. The cards hold forms of their own (the
    key, the model check), and a form cannot sit inside a form, so the choice's fields name
    their form (the form attribute) and the form itself is the row with the Save button.
    `lead`: this step is the one that needs the examiner, so Save is the page's main action."""
    from core.casework.cloud import ATTESTATION, CSAM_NOTE, FAST, FAST_EXPLAINED, LOCAL
    from core.llm.cloud import NO_KEY, key_env_in_use, key_from_environment

    off = " disabled" if busy else ""
    chosen = saved.get("chosen") is True
    allowed = saved.get("allowed") is True
    csam = saved.get("csam") is True
    fast_pick = " checked" if chosen and allowed else ""
    local_pick = " checked" if chosen and not allowed else ""
    of = " form='cloud-choice'"
    main = " class='primary'" if lead else ""

    # the key, under the choice that needs it
    if key_problem is None and key_from_environment():
        key = (
            "<p class='keynote'>The Anthropic key in use comes from "
            f"<span class='mono'>{e(key_env_in_use())}</span>. "
            "Change or unset it there; a key saved here would not be used.</p>"
        )
    else:
        # The key form folds away until the case opts in: a local-only case does not need it.
        key = f"<details class='fold keyfold'{' open' if allowed else ''}><summary>{icon('key')}"
        if key_problem is None and key_from == "case":
            key += (
                "An Anthropic key is saved in this case, encrypted with the case's key.</summary>"
            )
        elif key_problem is None:
            key += (
                "An Anthropic key is saved on this computer, not encrypted.</summary><p "
                "class='muted'>Every case without a key of its own uses it."
                + (
                    " To seal a key in this case instead, save it below for this case only."
                    if encrypted
                    else ""
                )
                + "</p>"
            )
        elif key_problem.startswith(NO_KEY):
            key += (
                "No cloud key yet</summary><p class='muted'>Paste the key Mabillon gave you "
                "below.</p>"
            )
        else:
            key += f"No usable cloud key</summary><p class='muted'>{e(key_problem)}.</p>"
        key += page.form(
            "/cloud/key",
            (
                "<fieldset class='checks'><legend>Use it for</legend>"
                "<label><input type='radio' name='scope' value='computer'"
                f"{'' if key_from == 'case' else ' checked'}> Every case on this computer</label>"
                "<label><input type='radio' name='scope' value='case'"
                f"{' checked' if key_from == 'case' else ''}> Only this case, encrypted with the "
                "case's key</label></fieldset>"
                if encrypted
                else ""
            )
            + "<div class='inline-actions'><input type='password' name='api_key' required "
            "autocomplete='off' placeholder='sk-ant-...' aria-label='Cloud key'>"
            f"<button type='submit'{off}>Save the key</button></div>"
            "<p class='muted'>The key Mabillon gave you, or your firm's own key if its "
            "Anthropic account has zero data retention in writing. For every case it is saved "
            "on this computer, readable by your user account; for one encrypted case, inside "
            "that case, encrypted. It is never shown again.</p>",
            back=back,
            anchor="cloud",
        )
        if key_problem is None and key_from in ("case", "file"):
            key += page.form(
                "/cloud/key/remove",
                f"<button type='submit'{off}>Remove the saved key</button>",
                "inline",
                back=back,
                anchor="cloud",
            )
        key += "</details>"

    return (
        "<div id='cloud'>"
        # the card's own headline asks the question when this step is the one that needs you
        + ("" if lead else "<h3>Where this case's AI runs</h3>")
        + f"<p class='now'><strong>{e(_cloud_now(choice, saved))}</strong></p>"
        "<fieldset class='opts'><legend class='vh'>Choose one</legend>"
        "<div class='opt'><label><input type='radio' name='mode' value='fast' required"
        f"{fast_pick}{of}><span class='name'>{e(FAST)}</span>"
        "<span class='desc'>Every model step runs on Opus.</span></label>"
        f"<div class='foot'><span class='chip plain'>recommended</span>{key}</div></div>"
        "<div class='opt'><label><input type='radio' name='mode' value='local' required"
        f"{local_pick}{of}><span class='name'>{e(LOCAL)}</span>"
        "<span class='desc'>Every model step runs on the local model; slower.</span></label>"
        f"<div class='foot'>{local_model}</div></div></fieldset>"
        # The whole signed explanation stays on the page, in the fold. The line above it is
        # its own first sentence, word for word, so nothing new is said about privacy.
        + read_more(
            e(" ".join(FAST_SHORT)),
            f"<p>{e(FAST_EXPLAINED)}</p>",
            "what Fast sends and what is kept",
        )
        + "<div class='consent'>"
        f"<label class='tick'><input type='checkbox' name='allowed' value='1'{of}>"
        f"<span>For Fast: {e(ATTESTATION)}</span></label>"
        "<label class='tick'><input type='checkbox' name='csam' value='1'"
        f"{' checked' if csam else ''}{of}><span>{e(CSAM_NOTE)} This case then runs only on this "
        "computer. If unsure, tick it.</span></label></div>"
        + page.form(
            "/cloud/case",
            f"<div class='pfoot'><button type='submit'{main}{off}>Save the choice</button></div>",
            "choice",
            back=back,
            anchor="cloud",
        ).replace("<form ", "<form id='cloud-choice' ", 1)
        + "</div>"
    )


def recovery_box(page: Page, key: str | None, unconfirmed: bool = False) -> str:
    if key is None:
        if not unconfirmed:
            return ""
        return (
            "<div class='flash err recovery' id='recovery' role='alert'><p><strong>This case "
            "may have no usable recovery key.</strong> One was made, but Mabillon stopped or the "
            "case was locked before anyone said it was written down. If you did not write it "
            "down, make a new one now: without it, a lost passphrase loses the case. "
            "<a href='/setup?open=encryption#encryption'>Make a new recovery key</a></p></div>"
        )
    return (
        "<div class='flash recovery' id='recovery' role='alert'><h2>Recovery key</h2>"
        "<p><strong>Write down this case's recovery key now.</strong> It opens the case if the "
        "passphrase is lost. Mabillon keeps no copy anywhere: once you press the button below, "
        "it cannot be shown again. Keep it away from this computer (on paper, or in your "
        "password manager). Until then, this case cannot be locked.</p>"
        f"<p class='mono recovery-key'>{e(key)}</p>"
        + page.form(
            "/case/recovery/done",
            "<button type='submit'>I have written it down</button>",
            "inline",
            back="/setup",
        )
        + "</div>"
    )


def _cfold(name: str, mark: str, title: str, said: str, body: str, is_open: bool) -> str:
    """One row of the case file that opens in place: its name and, in view while it is closed,
    the one line that must not be missed (`said`, HTML)."""
    return (
        f"<details class='cfold'{' open' if is_open else ''}><summary>{icon(mark)}"
        f"<h2 id='{e(name)}'>{e(title)}</h2><span class='said'>{said}</span>"
        f"<span class='chev'>{icon('down')}</span></summary><div class='body'>{body}</div>"
        "</details>"
    )


def backup_section(
    page: Page, busy: bool, root: str, protection: str, is_open: bool = False
) -> str:
    """Back up this case (core/casework/backup.py): a verified copy of the whole folder."""
    off = " disabled" if busy else ""
    wait = "<p class='muted'>Wait until the background work finishes.</p>" if busy else ""
    kept = {
        "plain": "This case is not encrypted, so neither is its backup.",
        # a key file exists but the database or a copied input is still plain (protect.state)
        "partial": "Encryption of this case did not finish, so part of its backup is not "
        "encrypted either.",
    }.get(
        protection, "The backup stays encrypted and opens with the same passphrase or recovery key."
    )
    # The row's line keeps the warning that a backup is not (or not all) encrypted in view;
    # what is copied, where to keep it and how to restore open with the row.
    short = "A verified copy of this case in a new folder." + (
        f" {kept}" if protection in ("plain", "partial") else ""
    )
    return _cfold(
        "backup",
        "book",
        "Back up this case",
        e(short),
        "<p>Makes a new folder with a verified copy of this case: its database, audit log, "
        f"settings and file copies. {e(kept)} Copy that folder to a drive kept off this "
        "computer. To restore, copy the backup folder whole into the cases folder; it opens "
        "as a case.</p>"
        + wait
        + page.form(
            "/case/backup",
            "<label>Folder to make the backup in <input type='text' name='to' size='40' "
            f"placeholder='{e(root)}' aria-label='Folder to make the backup in'></label> "
            f"<button type='submit'{off}>Back up this case</button>",
            back="/setup?open=backup",
            anchor="backup",
        ),
        is_open,
    )


def encryption_section(
    page: Page, protection: str, busy: bool, key_shown: bool = False, is_open: bool = False
) -> str:
    off = " disabled" if busy else ""
    wait = "<p class='muted'>Wait until the background work finishes.</p>" if busy else ""
    back = "/setup?open=encryption"
    if protection == "plain":
        # the lost-passphrase warning is in view on the closed row, and again by the button
        return _cfold(
            "encryption",
            "unlock",
            "Encrypt this case",
            f"This case is <strong>not encrypted</strong>. {e(PASSPHRASE_HINT.split('. ', 1)[1])}",
            "<p class='muted'>Locks the database and the file copies with a passphrase "
            "(AES-256). One way; it can take a few minutes, so keep this page open.</p>"
            + wait
            + page.form(
                "/case/encrypt",
                "<input type='password' name='passphrase' required minlength='12' "
                "autocomplete='new-password' placeholder='Passphrase' aria-label='Passphrase'> "
                "<input type='password' name='passphrase2' required autocomplete='new-password' "
                "placeholder='The passphrase again' aria-label='The passphrase again'>"
                f"<p class='muted'>{e(PASSPHRASE_HINT)}</p>"
                f"<button type='submit'{off}>Encrypt this case</button>",
                back=back,
                anchor="encryption",
            ),
            is_open,
        )
    if protection == "partial":
        # a warning at the moment of acting: whole and in view, never a row that opens
        return (
            f"<div class='cfrow open'>{icon('unlock')}<h2 id='encryption'>Encryption</h2>"
            "<div class='body'>"
            "<p><strong>Encryption did not finish.</strong> Part of this case is still not "
            "encrypted. Enter the passphrase chosen when it started (or the recovery key) to "
            "finish; nothing is lost either way.</p>"
            + wait
            + page.form(
                "/case/encrypt",
                "<input type='password' name='passphrase' required size='30' "
                "autocomplete='current-password' placeholder='Passphrase or recovery key' "
                "aria-label='Passphrase or recovery key'> "
                f"<button type='submit'{off}>Finish encrypting</button>",
                back="/setup",
                anchor="encryption",
            )
            + "</div></div>"
        )
    return (
        f"<div class='cfrow'>{icon('lock')}<h2 id='encryption'>Encryption</h2>"
        "<span class='said'>This case is <strong>encrypted</strong>. It stays unlocked until you "
        "lock it or stop Mabillon.</span>"
        + (
            "<p class='muted'>Write down the recovery key at the top of this page before you "
            "lock the case.</p>"
            if key_shown
            else page.form(
                "/case/lock",
                f"<button type='submit'{off}>Lock this case now</button>",
                back="/cases",
            )
        )
        + "</div>"
        + _cfold(
            "passphrase",
            "key",
            "Passphrase and recovery key",
            "Change the passphrase, or make a new recovery key.",
            wait
            + "<h3>Change the passphrase</h3>"
            + page.form(
                "/case/passphrase",
                "<input type='password' name='current' required size='34' "
                "autocomplete='current-password' "
                "placeholder='Current passphrase or recovery key' "
                "aria-label='Current passphrase or recovery key'><br>"
                "<input type='password' name='new' required minlength='12' "
                "autocomplete='new-password' placeholder='New passphrase' "
                "aria-label='New passphrase'> "
                "<input type='password' name='new2' required autocomplete='new-password' "
                "placeholder='The new passphrase again' aria-label='The new passphrase again'><br>"
                "<button type='submit'>Change the passphrase</button> <span class='muted'>The "
                "recovery key stays the same.</span>",
                back=back,
                anchor="encryption",
            )
            + "<h3>Make a new recovery key</h3>"
            + page.form(
                "/case/recovery/new",
                "<p class='muted'>For a lost or never written down recovery key. The new key is "
                "shown once at the top of this page; the old one stops opening the case.</p>"
                "<input type='password' name='passphrase' required size='34' "
                "autocomplete='current-password' placeholder='Passphrase' aria-label='Passphrase'> "
                f"<button type='submit'{off}>Make a new recovery key</button>",
                back="/setup",
                anchor="recovery",
            ),
            is_open,
        )
    )


def _events_box(conn: sqlite3.Connection, page: Page, locked: bool, back: str = "/setup") -> str:
    """The events the document defines and claims are dated by ("the SEARCH"), as the expert
    entered them, with a form to add one (core/review/actions.add_event)."""
    events = case_events.stored(conn)
    out = [
        # folded, as the page's other optional steps are: most cases need no events
        "<details class='fold' id='events'><summary>Events the document defines"
        f"{f' ({len(events)})' if events else ''}</summary>",
        "<p class='muted'>When the document defines an event and dates later claims by it "
        "(\u201ctwo days before the SEARCH\u201d), enter the event, its day and the words that "
        "define it. The audit reads only a whole day tied to a one-day event: the day of, the "
        "day before or after, or a number of days before or after. Every report lists the "
        "events you entered.</p>",
    ]
    if events:
        out.append(
            "<table><thead><tr><th>Event</th><th>Days</th><th>Where</th><th>Defined as</th>"
            "<th></th></tr></thead>"
        )
        for ev in events:
            days = ev.first_day.isoformat() + (
                "" if ev.one_day else f" to {ev.last_day.isoformat()}"
            )
            remove = (
                "<span class='muted'>Locked while the audit runs.</span>"
                if locked
                else page.form(
                    "/event/remove",
                    f"<input type='hidden' name='name' value='{e(ev.name)}'>"
                    "<button type='submit'>Remove</button>",
                    "inline",
                    back,
                    anchor="events",
                )
            )
            out.append(
                f"<tr><td>{q(ev.name)}</td><td>{e(days)}</td>"
                f"<td>{e(_where_short(conn, ev.paragraph_id))}</td><td>{q(ev.defined_as)}</td>"
                f"<td>{remove}</td></tr>"
            )
        out.append("</table>")
    if locked:
        return "".join(out) + "</details>"
    opts = "".join(
        f"<option value='{e(pid)}'>{e(_where_short(conn, pid))}</option>"
        for (pid,) in conn.execute("SELECT id FROM govdoc_paragraphs ORDER BY page, para_no")
    )
    out.append(
        page.form(
            "/event/add",
            "<label>Event, as the document writes it <input type='text' name='name' "
            "maxlength='120' placeholder='SEARCH' required></label> "
            "<label>First day <input type='date' name='first_day' required></label> "
            "<label>Last day <input type='date' name='last_day'></label> "
            f"<label>Paragraph {_select('paragraph', opts)}</label> "
            "<label>Words that define it, as the paragraph writes them "
            "<textarea name='defined_as' maxlength='2000' rows='2' required></textarea></label> "
            "<button type='submit'>Add event</button>",
            "box",
            back,
            anchor="events",
        )
    )
    return "".join(out) + "</details>"


def _claim_type_note(
    page: Page, c: Claim, moved: Retyped | None, locked: bool, back: str = "/setup"
) -> str:
    """Under a claim whose type code changed (core/claims/safe_type.py): both types, the words
    behind the change, and one button that gives the claim the model's type again."""
    if moved is None:
        return ""
    was, now = (t.replace("_", " ") for t in (moved.model, moved.code))
    if moved.back_by:
        return (
            f"<p class='muted'>Listed as {e(was)}, the type the model gave it."
            f" {typed(moved.back_by.removeprefix('expert:'))} set it back from {e(now)}.</p>"
        )
    folded = (" ".join(x.split()).casefold() for x in (moved.words, c.text))
    edited = c.status.value == "edited" and next(folded) not in next(folded)
    note = (
        f"<p class='muted'>Listed as {e(now)}, not {e(was)} as the model had it:"
        f" {'before you edited it, it said' if edited else 'it says'}"
        f" \u201c{q(moved.words)}\u201d, which the phone's records alone cannot settle. As"
        f" {e(now)}, it needs a person to accept its evidence before it can be supported."
        + (" If nothing left in it needs a person, set the type back." if edited else "")
        + "</p>"
    )
    if locked:
        return note
    return note + page.form(
        "/claim/type",
        f"<input type='hidden' name='claim' value='{e(c.id)}'>"
        f"<button type='submit'>List it as {e(was)} again</button>",
        "inline",
        back,
        f"claim-{c.id}",
    )


def _claim_marks(why: Alone | None) -> str:
    """Under a proposed claim, each thing code found that the examiner should see before
    deciding (core/claims/left_out.py, why_alone). A mark is not a finding: the claim may be
    right."""
    if why is None:
        return ""

    def said(words: Iterable[str]) -> str:
        return ", ".join(f"\u201c{q(w)}\u201d" for w in words)

    marks = []
    if lost := [x.words for x in why.limits if x.kind == "lost"]:
        marks.append(f"Its paragraph says {said(lost)}, and this claim does not.")
    if added := [x.words for x in why.limits if x.kind == "added"]:
        marks.append(f"This claim says {said(added)}, and its paragraph does not.")
    if cut := [x.words for x in why.limits if x.kind == "cut"]:
        marks.append(
            f"Its paragraph starts in the middle of a sentence ({said(cut)} \u2026). Read the"
            " printed page: the missing words can change what it says."
        )
    if quote := [x.words for x in why.limits if x.kind == "quote"]:
        marks.append(
            f"This claim quotes part of {said(quote)}. The words it leaves out can change what the"
            " message says."
        )
    if told := [x.words for x in why.limits if x.kind == "reworded"]:
        marks.append(f"This claim puts {said(told)} in its own words. Check that it says the same.")
    if inside := [x.words for x in why.limits if x.kind == "quoted"]:
        them = "it" if len(inside) == 1 else "them"
        marks.append(
            f"Its paragraph writes {said(inside)} only inside quoted words. Check that this claim"
            f" does not give {them} as the record's own."
        )
    if other := why.elsewhere:
        belongs = "it belongs" if len(other) == 1 else "they belong"
        marks.append(
            f"This claim says {said(other)}, which its paragraph may say of another record. Check"
            f" that {belongs} to this one."
        )
    if ends := why.quote_ends:
        marks.append(
            f"The model ended the quote{'s' if len(ends) > 1 else ''} {said(ends)} with a full stop"
            " or comma that is not there in the paragraph, so Mabillon took it out of the quote."
            " Check that the quote is the whole message."
        )
    if why.points:
        marks.append(
            f"{said(why.points)} point{'s' if len(why.points) == 1 else ''} to something this"
            " claim does not say."
        )
    if why.names:
        marks.append(
            f"{said(why.names)} {'is' if len(why.names) == 1 else 'are'} not in this paragraph"
            " as written."
        )
    if why.broken:
        them = "this word" if len(why.broken) == 1 else "these words"
        marks.append(
            f"{said(why.broken)}: the document breaks {them}"
            " across a line, so it may or may not have a hyphen. Check the page."
        )
    if why.unclear and not why.points:
        marks.append(
            "It does not say which message, call or other record it means. Find it in the"
            " paragraph, or edit the claim to give the date with the time, number, account or"
            " exact words."
        )
    lines = [(m, "") for m in marks]
    for p in why.places:  # last, each with its words right under it
        what = {"date": "Date", "row": "Row"}.get(p.kind, "Detail")
        words = f"<blockquote class='points'>{'<br>'.join(map(q, p.parts))}</blockquote>"
        lines.append((f"{what} taken from {q(p.name)}:", words))
    if len(lines) < 2:
        return "".join(f"<p class='unwritten'>{m}</p>{words}" for m, words in lines)
    return (
        f"<p class='unwritten'>Check {len(lines)} things against the paragraph:</p>"
        f"<ul class='unwritten'>{''.join(f'<li>{m}{words}</li>' for m, words in lines)}</ul>"
    )


def _points(conn: sqlite3.Connection, found: tuple[Pointer, ...]) -> str:
    """Where the document gives what a claim leaves open (core/claims/pointers.py), under the
    claim until it is reworded. A date is shown only as the document's words, never as the
    claim's date: the examiner reads the place and decides."""
    reword = "then edit the wording."
    out = []
    for p in found:
        said = f"\u201c{q(p.said)}\u201d"
        place = e(_where_short(conn, p.paragraph_id)) if p.paragraph_id else ""
        line, fold, words = "", "", p.words
        if p.kind == "date_here":
            dates = ", ".join(f"\u201c{q(w)}\u201d" for w in p.words)
            line = f"This claim has no date. Its paragraph writes {dates}. Check the day, {reword}"
        elif p.kind == "date_before":
            line = (
                "This claim has no date, and neither has its paragraph. The last date before it "
                f"may be another day. Check, {reword}"
            )
            fold = f"Last date before it ({place})"
        elif p.kind == "may_before":
            line = (
                "This claim has no date, and neither has its paragraph. Before it stands a number "
                f"that may be a date. Check, {reword}"
            )
            fold = f"Dates and numbers before it (up to {place})"
        elif p.kind == "event":
            line = (
                f"This claim has no date. Its paragraph gives the day only as {said}. Find that "
                f"day in the document, {reword}"
            )
        elif p.kind == "no_date":
            line = "This claim has no date, and the document writes none before it."
        elif p.kind == "defined":
            line = (
                f"This claim is dated only by {said}. Add it under \u201cEvents the document "
                "defines\u201d, or edit the wording."
            )
            fold = f"Where the document defines it ({place})"
        elif p.kind == "table":
            fold = f"{q(p.said)} ({place})"
            if not p.words:
                line = f"{said} was not found in the table at {place}."
                fold = ""
        else:  # a cited paragraph, or "the same records"
            fold = f"{q(p.said)} ({place})"
            words = (_where(conn, p.paragraph_id or "")[1],)
        if line:
            out.append(f"<p class='points'>{line}</p>")
        if fold:
            out.append(
                f"<details class='claim-para points'><summary>{fold}</summary><blockquote>"
                + "<br>".join(q(w) for w in words)
                + "</blockquote></details>"
            )
    return "".join(out)


def _left_out_box(conn: sqlite3.Connection, left: LeftOut) -> str:
    """What the claim proposal left out (core/claims/left_out.py), folded under the claims: the
    paragraphs where a proposal was dropped, the paragraphs never read, each half sentence the
    model was not sent, the words of a claim that stand for something said earlier, each sentence
    no proposed claim came from, and each sentence whose claims leave part of it out. The dropped
    proposals' own words are not shown: they failed their check against the document."""
    if left == LeftOut():
        return ""
    n_drop = sum(len(d.why) for d in left.dropped)
    n_said = sum(len(u.sentences) for u in left.unclaimed)
    n_part = sum(len(p.sentences) for p in left.partly)
    n_half = sum(len(w.sentences) for w in left.withheld)
    counts = [
        *([f"{_n(n_drop, 'proposed claim')} left out"] if n_drop else []),
        *([f"{_n(len(left.unread), 'paragraph')} not read"] if left.unread else []),
        *([f"{_n(n_half, 'half sentence')} not sent to the model"] if n_half else []),
        *([f"{_n(len(left.back), 'paragraph')} pointing back"] if left.back else []),
        *([f"{_n(n_said, 'sentence')} with no proposed claim"] if n_said else []),
        *([f"{_n(n_part, 'sentence')} claimed in part"] if n_part else []),
    ]
    out = [
        f"<details class='fold' id='left-out'><summary>Not covered: {e(', '.join(counts))}"
        "</summary>"
    ]
    if left.dropped:
        out.append(
            "<h3>Proposed claims left out</h3><p class='muted'>Each failed a check against the "
            "document. Read the paragraph, and add the claim yourself if there is one.</p><ul>"
            + "".join(
                f"<li>{e(_where_short(conn, d.paragraph_id))}: "
                + e("; ".join(f"{n} left out because {why}" for why, n in Counter(d.why).items()))
                + ".</li>"
                for d in left.dropped
            )
            + "</ul>"
        )
    if left.unread:
        out.append(
            "<h3>Paragraphs not read</h3><ul>"
            + "".join(
                f"<li>{e(_where_short(conn, u.paragraph_id))}: "
                + (
                    "it already had a claim, so none was proposed."
                    if u.has_claim
                    else "the proposal did not reach it. Propose claims again to read it."
                )
                + "</li>"
                for u in left.unread
            )
            + "</ul>"
        )
    if left.withheld:
        out.append(
            "<h3>Half sentences not sent to the model</h3><p class='muted'>Each one starts or "
            "ends in its paragraph as if words are missing. The page's layout or a page break can "
            "do that, or the document leaves out a full stop. "
            "Half a sentence can say what the whole one does not, so the model was not given it. "
            "Read the whole sentence in the document, and add the claim yourself if there is "
            "one.</p><ul>"
            + "".join(
                f"<li>{e(_where_short(conn, w.paragraph_id))}"
                + "".join(f"<blockquote>{q(s)}</blockquote>" for s in w.sentences)
                + "</li>"
                for w in left.withheld
            )
            + "</ul>"
        )
    if left.back:
        out.append(
            "<h3>Claims that point back without a name</h3><p class='muted'>A proposed claim uses "
            "these words, and the number, day or message they stand for is not in it. The document "
            "may give it earlier. Look there, and add it to the claim.</p><ul>"
            + "".join(
                f"<li>{e(_where_short(conn, b.paragraph_id))}: "
                + ", ".join(f"\u201c{q(w)}\u201d" for w in b.words)
                + "</li>"
                for b in left.back
            )
            + "</ul>"
        )
    if left.unclaimed:
        out.append(
            "<h3>Sentences with no proposed claim</h3><p class='muted'>Many of these make no "
            "claim about the phones. If one does, add it yourself.</p><ul>"
            + "".join(
                f"<li>{e(_where_short(conn, u.paragraph_id))}"
                + "".join(f"<blockquote>{q(s)}</blockquote>" for s in u.sentences)
                + "</li>"
                for u in left.unclaimed
            )
            + "</ul>"
        )
    if left.partly:
        out.append(
            "<h3>Sentences claimed in part</h3><p class='muted'>These gave a proposed claim, but "
            "no claim from them says the words below each one. The comparison is of words, so a "
            "claim that says them wrongly is not listed.</p><ul>"
            + "".join(
                f"<li>{e(_where_short(conn, p.paragraph_id))}"
                + "".join(
                    f"<blockquote>{q(s)}</blockquote><p class='unsaid'>Not in a proposed claim: "
                    + "; ".join(f"\u201c{q(part)}\u201d" for part in parts)
                    + "</p>"
                    for s, parts in p.sentences
                )
                + "</li>"
                for p in left.partly
            )
            + "</ul>"
        )
    return "".join(out) + "</details>"


def _claim_paragraph(conn: sqlite3.Connection, c: Claim, held: bool) -> str:
    """The paragraph a proposed claim was read from, folded under the claim's text, so the
    examiner can see what the claim left out before accepting it (claim extraction check X6:
    a claim right for its own words can be narrower than its paragraph). The text and place
    are the claim page's own (`_where`). Open for a claim Accept all leaves to be decided one
    by one; closed otherwise."""
    if c.status.value != "proposed":
        return ""
    where, text = _where(conn, c.paragraph_id)
    if not text:
        return ""
    return (
        f"<details class='claim-para'{' open' if held else ''}>"
        f"<summary>Paragraph as printed ({e(where)})</summary>"
        f"<blockquote>{q(text)}</blockquote></details>"
    )


def _where_short(conn: sqlite3.Connection, paragraph_id: str) -> str:
    r = conn.execute(
        "SELECT page, para_no, label FROM govdoc_paragraphs WHERE id = ?", (paragraph_id,)
    ).fetchone()
    if r is None:
        return "paragraph not found"
    return f"p. {r[0]}, para {r[2] if r[2] else '#' + str(r[1])}"


def _claim_buttons(
    page: Page, cid: str, status: str, text: str, locked: bool, back: str = "/setup"
) -> str:
    """Accept, move up, move down and Remove sit on one row; Edit the wording opens below."""
    if locked:
        return "<span class='muted'>Locked while the audit runs.</span>"
    hidden = f"<input type='hidden' name='claim' value='{e(cid)}'>"
    accept = (
        ""
        if status in ("accepted", "edited")
        else "<button type='submit' name='status' value='accepted'>Accept</button>"
    )
    return (
        "<div class='claim-actions'>"
        + (
            page.form("/claim/edit", hidden + accept, "inline", back, f"claim-{cid}")
            if accept
            else ""
        )
        + page.form(
            "/claims/move",
            hidden + "<button type='submit' name='delta' value='-1' aria-label='Move up' "
            "title='Move up'>↑</button>"
            "<button type='submit' name='delta' value='1' aria-label='Move down' "
            "title='Move down'>↓</button>",
            "inline",
            back,
            f"claim-{cid}",
        )
        # A removed claim leaves the table, so its form comes back to the section instead.
        + page.form(
            "/claim/edit",
            hidden + "<button type='submit' name='status' value='removed'>Remove</button>",
            "inline",
            back,
            "claims",
        )
        + "</div><details><summary>Edit the wording</summary>"
        + page.form(
            "/claim/edit",
            hidden + "<input type='hidden' name='status' value='edited'>"
            f"<textarea name='text' rows='3' required>{e(text)}</textarea><br>"
            "<button type='submit'>Save</button>",
            back=back,
            anchor=f"claim-{cid}",
        )
        + "</details>"
    )


# ---------------------------------------------------------------- audit progress

STATE_TEXT = {
    "queued": "Waiting",
    "labeling": "Labeling now",
    "done": "Finished",
    "failed": "Stopped here; its work was rolled back",
}


def run_page(
    conn: sqlite3.Connection,
    page: Page,
    *,
    run: dict | None,  # pipeline_runs row of the latest full audit, as a dict
    rows: list[tuple],  # run_claims rows: position, claim_id, state, total, labeled, calls
    job: object | None,  # core.casework.jobs.Job of kind audit, if this screen started one
    left: str,
) -> str:
    running = job is not None and getattr(job, "running", False)
    check_failed = False  # the job's model check failed: its lines already say what to do
    out = ["<h1>Audit progress</h1>"]  # under Set up and run
    if job is not None:
        if running:
            out.append(
                f"<p><strong>Running: {getattr(job, 'done', 0)} of {getattr(job, 'total', 0)} "
                f"claims finished.</strong> {e(getattr(job, 'message', ''))} {e(left)}</p>"
            )
            total = int(getattr(job, "total", 0) or 0)
            if total > 0:  # the same count as a bar; it moves on each refresh of this page
                done = min(int(getattr(job, "done", 0) or 0), total)
                out.append(
                    f"<progress class='run' max='{total}' value='{done}' "
                    f"aria-label='Claims finished'>{done} of {total}</progress>"
                )
            hashed = getattr(job, "hashed", None)
            if hashed and getattr(job, "components", None) is None:
                out.append(
                    f"<p>Checking the model file's SHA-256: {hashed[0] * 100 // max(hashed[1], 1)}"
                    "%.</p>"
                )
            if getattr(job, "awake", ""):
                out.append(f"<p class='muted'>{e(job.awake)}</p>")  # type: ignore[attr-defined]
            out.append(
                page.form(
                    "/audit/stop",
                    "<button type='submit'>Stop after the current claim</button>",
                    back="/run",
                )
            )
        else:
            cls = "flash" if getattr(job, "state", "") == "done" else "flash err"
            check = getattr(job, "check", None)
            if check is not None and not check.ok:
                # One message: the check's own lines say what failed and what to do.
                check_failed = True
                out.append(
                    f"<div class='{cls}'>The audit did not start: the model failed its check. "
                    "Nothing was labeled.</div><ul>"
                    + "".join(
                        f"<li>{'<strong>' if lvl == 'fail' else ''}{e(m)}"
                        f"{'</strong>' if lvl == 'fail' else ''}</li>"
                        for lvl, m in check.lines
                    )
                    + "</ul><p><a href='/setup?open=model#model'>Check the model again on Set up"
                    "</a> once it is fixed, then start the audit.</p>"
                )
            else:
                out.append(f"<div class='{cls}'>{e(getattr(job, 'message', ''))}</div>")
    if run is None:
        if not running and not check_failed:
            out.append("<p>No audit has run on this case. <a href='/setup'>Set up and run</a>.</p>")
        return page.wrap(
            "Audit progress",
            f"<div class='pg-run'>{''.join(out)}</div>",
            refresh=5 if running else None,
        )
    out.append(
        f"<p>Audit started {screen_records.stamp(run['started_at_utc'])}, status "
        f"<strong>{e(run['status'])}</strong>. <span class='muted'>Run "
        f"<span class='mono'>{e(run['id'])}</span></span>"
        + (f" <span class='muted'>Note: {e(run['note'])}.</span>" if run.get("note") else "")
        + "</p>"
    )
    if not running and run["status"] != "completed":
        out.append(
            "<p>This audit did not finish. Finished claims are kept. "
            "<a href='/setup'>Resume it</a></p>"
        )
    elif not running and (job is None or getattr(job, "state", "") == "done"):
        # A finished audit's next step is the review: one way forward, above the long table.
        # Not under a job that failed or was stopped before it wrote a run (the model check,
        # missing parts, the model's settings): the run shown is then an earlier audit, and
        # the next step is what the message above says, not the claims.
        out.append(
            "<div class='inline-actions'><a class='button primary' href='/claims'>Review the claims"
            "</a></div>"
        )
    view = pipeline.view_run(conn)
    labels = {}
    # the verdicts on screen come from this audit, or from a verdict re-run on its labels
    if view is not None and run["id"] in (view["run_id"], view.get("from_run")):
        labels = {st.claim.id: st for st in claim_states(conn, run=view)}
        if view["run_id"] != run["id"]:
            out.append(
                "<p class='muted'>Findings are from the verdicts re-run after expert review "
                f"(<span class='mono'>{e(view['run_id'])}</span>) on this audit's labels.</p>"
            )
    if not labels:
        out.append(
            "<p class='muted'>Findings show here and on Claims once this run is the one on "
            "screen.</p>"
        )
    # On a phone each row stacks (ui/css/setup.py): the claim and its finding on one line, the
    # counts under it, each named by its data-label since the header row is hidden there.
    out.append(
        "<table class='runlist'><thead><tr><th>#</th><th>Claim</th><th>State</th>"
        "<th>Candidates labeled</th><th>New model calls</th><th>Finding</th></tr></thead>"
    )
    paragraphs = dict(conn.execute("SELECT id, paragraph_id FROM claims"))
    for pos, cid, state, total, labeled, calls in rows:
        st = labels.get(cid)
        if state == "done" and st is not None and not st.incomplete:
            finding = (
                f"<span class='verdict {_vcls(st)}'>{icon(_verdict_icon(st))}"
                f"<span class='w'>{e(st.label)}</span></span>"
            )
        elif state == "done":
            finding = ""
        else:
            finding = "<span class='verdict v-unp'>Labeling incomplete</span>"
        cands = "" if total is None else f"{labeled} of {total}"
        out.append(
            f"<tr><td>{pos}</td><td><a href='{e(link('/claim', id=cid))}'>"
            f"{e(claim_name(conn, cid, paragraphs.get(cid, '')))}</a></td>"
            f"<td>{e(STATE_TEXT.get(state, state))}</td>"
            f"<td data-label='Labeled'>{cands}</td><td data-label='New model calls'>{calls}</td>"
            f"<td>{finding}</td></tr>"
        )
    out.append("</table>")
    return page.wrap(
        "Audit progress",
        f"<div class='pg-run'>{''.join(out)}</div>",
        refresh=10 if running else None,
    )
